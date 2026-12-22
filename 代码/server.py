#!/usr/bin/env python3
"""为 Tela H3 推理服务提供同源网页、上传接口和临时视频预览。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import deque
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import applog
import preflight
from inference_profiles import (
    COMMUNITY_PROFILES,
    MAX_COMMUNITY_LORA_STRENGTH,
    community_stack,
    community_total_strength,
    is_staged_profile,
    profile_metadata,
    profile_sampling,
)
from video_jobs import FINISHED_JOB_STATES, RenderJob, VideoJobs
from video_api import (
    ASSET_SUFFIXES as ALLOWED_EXTENSIONS,
    AUDIO_SUFFIXES as AUDIO_EXTENSIONS,
    IMAGE_SUFFIXES as IMAGE_EXTENSIONS,
    get_api_key,
    INFERENCE_OPTIONS,
    MAX_FRAME_PIXELS,
    MODEL_MODES,
    PREVIEW_SLOTS,
    VIDEO_SUFFIXES as VIDEO_EXTENSIONS,
    VideoAPI,
    VideoAPIError,
    extension_keyframe,
    ffmpeg_command,
    normalize_video,
    set_api_key,
)


ROOT = Path(__file__).resolve().parent
DATA_ROOT = Path(os.environ.get("TELA_UI_DATA", "/tmp/tela-h3-ui")).expanduser().resolve()
UPLOAD_DIR = DATA_ROOT / "input"
OUTPUT_DIR = DATA_ROOT / "output"
TELA_URL = os.environ.get("TELA_API_URL", "http://127.0.0.1:8765").rstrip("/")
TELA_BIN = Path(os.environ.get("TELA_BIN", "tela")).expanduser()
TELA_LOG_PATH = Path(os.environ.get("TELA_LOG_PATH", DATA_ROOT / "logs" / "tela.log"))
API_KEY_PATH = DATA_ROOT / ".tela-video-api-key.json"
DEFAULT_API_KEY = "sky-defaultjshdakl23456"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_JSON_BYTES = 128 * 1024
API_KEY_LOCK = threading.Lock()
FILE_ID_PATTERN = re.compile(r"^[a-f0-9]{20}\.[a-z0-9]+$")
MAX_REFERENCE_IMAGES = 9
MAX_REFERENCE_VIDEOS = 16
MAX_REFERENCE_AUDIOS = 4
SAFE_OUTPUT_PATTERN = re.compile(r"^(?:h3_[a-f0-9]{16}|video_[a-f0-9]{32})\.mp4$")
JOB_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
BATCH_LIMIT = 12
BATCH_SLOTS = threading.BoundedSemaphore(2)
PAGE_FILES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/studio.css": ("studio.css", "text/css"),
    "/studio.js": ("studio.js", "text/javascript"),
}
VENDOR_DIR = ROOT / "vendor"
VENDOR_TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

# 日志：控制台和文件同写；旧代码里的 print 也通过 tee 落进同一个文件。
LOG = applog.Log("studio")
STUDIO_LOG_PATH = Path(os.environ.get("TELA_STUDIO_LOG") or DATA_ROOT / "logs" / "studio.log")
applog.configure(level=os.environ.get("TELA_LOG_LEVEL", "info"))
applog.attach_file(STUDIO_LOG_PATH)
applog.attach_console()

PREFLIGHT_LOCK = threading.Lock()
PREFLIGHT_LAST_RUN = 0.0
PREFLIGHT_MIN_INTERVAL = 3.0


def refresh_preflight(*, force: bool = False, quiet: bool = False) -> dict:
    """跑一次环境自检并返回结论；自检本身出错也不会影响服务。"""
    global PREFLIGHT_LAST_RUN
    with PREFLIGHT_LOCK:
        if not force and PREFLIGHT_LAST_RUN and time.monotonic() - PREFLIGHT_LAST_RUN < PREFLIGHT_MIN_INTERVAL:
            return preflight.snapshot()
        PREFLIGHT_LAST_RUN = time.monotonic()
    try:
        result = preflight.run_checks(DATA_ROOT, ROOT, TELA_BIN)
    except Exception as error:  # noqa: BLE001 - 自检失败只记录，不影响页面
        LOG.exception("环境自检执行失败", error)
        result = preflight.snapshot()
        result = {**result, "fail_open": True}
    if not quiet:
        for item in result.get("items", []):
            if item["level"] == "ok":
                continue
            line = f"{item['title']}｜{item['detail']}｜处理：{item['fix']}"
            if item["level"] == "error":
                LOG.warn(line, check=item["id"])
            else:
                LOG.info(line, check=item["id"])
        usable = result.get("usable_modes") or []
        LOG.info("可用模式", modes=",".join(usable) if usable else "暂无（页面可正常打开）")
    return result


def start_preflight_check() -> None:
    """后台跑一次自检，不拖慢页面启动。"""
    def runner() -> None:
        try:
            refresh_preflight(force=True)
        except Exception as error:  # noqa: BLE001
            LOG.exception("后台自检线程异常", error)

    threading.Thread(target=runner, name="preflight", daemon=True).start()


def save_api_key(api_key: str, instance_id: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".tela-video-api-key-", suffix=".tmp", dir=DATA_ROOT
    )
    temporary_path = Path(temporary_name)
    try:
        if os.name == "posix":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"instance_id": instance_id, "key": api_key}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, API_KEY_PATH)
        if os.name == "posix":
            API_KEY_PATH.chmod(0o600)
    finally:
        temporary_path.unlink(missing_ok=True)


def platform_instance_id() -> str:
    instance_id = os.environ.get("XGC_INSTANCE_ID", "").strip()
    if instance_id:
        return instance_id

    try:
        process_environment = Path("/proc/1/environ").read_bytes()
    except OSError:
        return ""
    for item in process_environment.split(b"\0"):
        name, separator, value = item.partition(b"=")
        if separator and name == b"XGC_INSTANCE_ID":
            return value.decode("utf-8", errors="replace").strip()
    return ""


def initialize_api_key() -> str:
    instance_id = platform_instance_id()
    configured_key = os.environ.get("TELA_VIDEO_API_KEY", "").strip()
    with API_KEY_LOCK:
        saved = None
        try:
            saved = json.loads(API_KEY_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass

        saved_key = saved.get("key") if isinstance(saved, dict) else None
        saved_instance_id = saved.get("instance_id") if isinstance(saved, dict) else None
        if configured_key:
            api_key = configured_key
        elif isinstance(saved_key, str) and saved_key and saved_instance_id == instance_id:
            api_key = saved_key
        else:
            api_key = DEFAULT_API_KEY

        save_api_key(api_key, instance_id)
        os.environ["TELA_VIDEO_API_KEY"] = api_key
        set_api_key(api_key)
        return api_key


def regenerate_api_key() -> str:
    with API_KEY_LOCK:
        api_key = secrets.token_urlsafe(32)
        instance_id = platform_instance_id()
        save_api_key(api_key, instance_id)
        os.environ["TELA_VIDEO_API_KEY"] = api_key
        set_api_key(api_key)
        return api_key
MAX_PENDING_JOBS = int(os.environ.get("TELA_MAX_PENDING_JOBS", "1000"))
if not 1 <= MAX_PENDING_JOBS <= 100_000:
    raise RuntimeError("TELA_MAX_PENDING_JOBS 必须在 1 至 100000 之间。")
ALLOWED_FRAME_COUNTS = {73, 124, 209, 243, 362}
PIKA_STEPS = {"default": 6, "high": 8, "anyflow": 4, "base": 32}
# quality 字段也接受社区档位名，步数默认 25。
QUALITY_CHOICES = {*PIKA_STEPS, *COMMUNITY_PROFILES}
# Pika H3 Flex 的默认六步使用 Tela 官方 default 预设中的固定 sigma 表。
# FL2VA 没有单独随包提供 preset，因此启动 FL2VA 服务时复用这张官方表。
PIKA_DEFAULT_KNOTS = "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0"
ALLOWED_VRAM_BUDGETS = {"auto", "6gb", "8gb", "12gb", "16gb"}
DEFAULT_VRAM_BUDGET = os.environ.get("TELA_VRAM_BUDGET", "auto").strip().lower()
if DEFAULT_VRAM_BUDGET not in ALLOWED_VRAM_BUDGETS:
    raise RuntimeError("TELA_VRAM_BUDGET 必须为 auto、6gb、8gb、12gb 或 16gb。")
MODE_CONFIG = {
    "text": {
        "checkpoint": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "lora": "pika_h3_flex_fl2va_v1_bf16.safetensors",
        "label": "文生视频 · FL2VA",
    },
    "image": {
        "checkpoint": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "lora": "pika_h3_flex_fl2va_v1_bf16.safetensors",
        "label": "图生视频 · FL2VA",
    },
    "references": {
        "checkpoint": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "lora": "pika_h3_flex_ref2va_v1_bf16.safetensors",
        "label": "多参考生成 · Ref2VA",
    },
}
CHECKPOINT_MODES = {"fl2va": "image", "ref2va": "references"}
SAMPLERS = {
    "lcm", "euler", "piflow", "euler_ancestral", "res_multistep", "res_2s",
    "dpmpp_2m", "dpmpp_2m_sde", "er_sde", "dpmpp_3m_sde",
}
TELA_MANAGER = None
JOBS: VideoJobs
JOBS_PATH = DATA_ROOT / "jobs.sqlite3"
JOBS_LOCK_PATH = DATA_ROOT / "jobs.lock"
JOBS_LOCK = threading.Condition()
ACTIVE_JOB: RenderJob | None = None
SHUTTING_DOWN = False


def gpu_status() -> dict:
    """读取整张显卡的显存，模型未加载时页面也能显示资源状态。"""
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return {}
    try:
        result = subprocess.run(
            [executable, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=5,
        )
        name, total, free = result.stdout.splitlines()[0].rsplit(",", 2)
        return {"gpu": name.strip(), "vram_total_mb": float(total), "vram_free_mb": float(free)}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as error:
        return {"vram_query_error": str(error)}


def cgroup_memory(total_bytes: int) -> dict | None:
    """找到约束当前进程的最小内存限额，并读取同一层的使用量。"""
    membership = {}
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        _, controllers, group = line.split(":", 2)
        if not controllers or "memory" in controllers.split(","):
            membership["cgroup" if controllers else "cgroup2"] = PurePosixPath(group)

    memory = None
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, _, fs = line.partition(" - ")
        fs_type, _, options = fs.split()
        group = membership.get(fs_type)
        if group is None or (fs_type == "cgroup" and "memory" not in options.split(",")):
            continue
        _, _, _, root, mount, *_ = fields.split()
        root, mount = (re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), item)
                       for item in (root, mount))
        mount = Path(mount)
        # 容器的 cgroup 命名空间可能将自身路径显示为 /。
        relative = group.relative_to(root) if group.is_relative_to(root) else group.relative_to("/")
        directory = mount / relative
        v2 = fs_type == "cgroup2"
        limit_file, usage_file = (
            ("memory.max", "memory.current") if v2 else ("memory.limit_in_bytes", "memory.usage_in_bytes")
        )
        for level in (directory, *directory.parents):
            try:
                limit = int((level / limit_file).read_text().strip())
                if 0 < limit < total_bytes:
                    usage = int((level / usage_file).read_text().strip())
                    try:
                        stats = dict(line.split() for line in (level / "memory.stat").read_text().splitlines())
                        usage -= int(stats.get("inactive_file" if v2 else "total_inactive_file", 0))
                    except (OSError, ValueError):
                        pass
                    total_bytes = limit
                    memory = {"used_bytes": max(0, usage), "total_bytes": limit, "scope": "cgroup"}
            except (OSError, ValueError):
                pass
            if level == mount:
                break
    return memory


def memory_status() -> dict | None:
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        total, available = (int(fields[key].split()[0]) * 1024 for key in ("MemTotal", "MemAvailable"))
    except (OSError, KeyError, ValueError, IndexError):
        return None
    try:
        memory = cgroup_memory(total)
        if memory is not None:
            return memory
    except (OSError, ValueError):
        pass
    return {"used_bytes": max(0, total - available), "total_bytes": total, "scope": "system"}


def ensure_temp_paths() -> None:
    """创建页面目录，并拒绝持久化盘或目录外的链接路径。"""
    protected_roots = [
        Path("/mnt/workspace").resolve(),
        Path("/mnt/systemDisk").resolve(),
        Path("/mnt/data").resolve(),
    ]
    protected_roots.extend(
        Path(item).expanduser().resolve()
        for item in os.environ.get("TELA_PERSISTENT_ROOTS", "").split(os.pathsep)
        if item.strip()
    )
    data_root = DATA_ROOT.resolve()
    for protected in protected_roots:
        if data_root.is_relative_to(protected) or protected.is_relative_to(data_root):
            raise RuntimeError("页面数据目录与已保护的持久化或数据盘重叠，请使用 /tmp 下的临时目录。")
    for path in (UPLOAD_DIR, OUTPUT_DIR):
        resolved = path.resolve()
        if not resolved.is_relative_to(data_root):
            raise RuntimeError(f"临时数据目录 {path} 指向安装目录之外，已停止写入。")
    for path in (JOBS_PATH, JOBS_PATH.with_suffix(".sqlite3-wal"), JOBS_PATH.with_suffix(".sqlite3-shm"),
                 JOBS_PATH.with_suffix(".sqlite3-journal"), JOBS_LOCK_PATH):
        if path.is_symlink():
            raise RuntimeError(f"任务队列文件 {path} 不可使用符号链接。")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def inference_number(value, field: str, *, integer=False, minimum=None, maximum=None):
    try:
        if integer:
            if type(value) is not int and not (isinstance(value, str) and re.fullmatch(r"[0-9]+", value)):
                raise ValueError
            number = int(value)
        else:
            if type(value) not in (int, float, str):
                raise ValueError
            number = float(value)
        if not math.isfinite(number) or (minimum is not None and number < minimum) or (
            maximum is not None and number > maximum
        ):
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError(f"{field} 的数值无效。") from None
    return number


def read_inference_options(data: dict, mode: str, quality: str) -> dict:
    options = {key: data[key] for key in sorted(INFERENCE_OPTIONS) if key in data}
    if not options:
        return {}
    choices = {
        "inference": {"pika", "anyflow", "base", *COMMUNITY_PROFILES},
        "checkpoint": {"auto", *CHECKPOINT_MODES},
        "sampler": SAMPLERS,
        "vae_video_enc": {"int8", "fp16"},
        "vae_video_dec": {"int8", "int8:bf16", "int4", "fp16"},
        "step_cache": {"off", "liteca", "tea", "taylor"},
        "pix_fmt": {"yuv420p", "yuv444p"},
    }
    for field, allowed in choices.items():
        if field in options and (not isinstance(options[field], str) or options[field] not in allowed):
            raise ValueError(f"{field} 可选值为 {'、'.join(sorted(allowed))}。")
    checkpoint = options.get("checkpoint", "auto")
    if mode != "text" and checkpoint != "auto" and CHECKPOINT_MODES[checkpoint] != mode:
        raise ValueError("首尾帧使用 FL2VA，多参考使用 Ref2VA。请选择与素材模式匹配的主模型。")
    options.setdefault("inference", inference_profile_for_quality(quality))
    profile = options["inference"]
    staged = is_staged_profile(profile)
    if staged:
        # 两段式档位的 sigma 表、拆分点与两段采样器由档位固定，避免传错导致两段接不上。
        for field, message in (
            ("steps", "两段式武戏档位的分段与总步数由档位固定，不能单独设置 steps。"),
            ("sampler", "两段式武戏档位的采样器固定为 er_sde 与 lcm 两段，不能单独设置 sampler。"),
            ("knots", "两段式武戏档位的噪声表由档位固定，不能自定义 knots。"),
        ):
            if field in options:
                raise ValueError(message)
        if options.get("step_cache") not in (None, "off"):
            raise ValueError("两段式武戏档位不支持步间缓存，step_cache 只能留空或选 off。")
    if options["inference"] == "base" and "lora_strength" in options:
        raise ValueError("原版 H3 方案不加载 LoRA。")
    for field, minimum, maximum in (("steps", 1, 2_147_483_647), ("crf", 0, 51)):
        if field in options:
            options[field] = inference_number(options[field], field, integer=True, minimum=minimum, maximum=maximum)
    for field in ("cfg", "lora_strength"):
        if field in options:
            options[field] = inference_number(options[field], field, minimum=0 if field == "cfg" else None)
    if options["inference"] in COMMUNITY_PROFILES and "lora_strength" in options:
        if options["lora_strength"] < 0:
            raise ValueError("lora_strength 不能小于 0。")
        if not staged:
            # 两段式档位默认配比本身超过 1.65（一采 5.85），倍率不受该上限约束。
            base_total = community_total_strength(options["inference"], 1.0)
            total = community_total_strength(options["inference"], options["lora_strength"])
            if total > MAX_COMMUNITY_LORA_STRENGTH:
                raise ValueError(
                    f"lora_strength 过高：该档位默认总权重 {base_total:g}，倍率 {options['lora_strength']:g} "
                    f"后为 {total:g}，不能超过 {MAX_COMMUNITY_LORA_STRENGTH:g}。"
                )
    if "shift" in options:
        shift = options["shift"].split("/") if isinstance(options["shift"], str) else []
        if len(shift) != 2:
            raise ValueError("shift 须为视频/音频两个正数，例如 12/3。")
        values = [inference_number(value, "shift", minimum=0) for value in shift]
        if 0 in values:
            raise ValueError("shift 的两个值都须大于 0。")
        options["shift"] = "/".join(f"{value:g}" for value in values)
    if "knots" in options:
        raw = options["knots"]
        knots = [inference_number(value, "knots", minimum=0, maximum=1) for value in raw.split(",")] if isinstance(raw, str) else []
        if len(knots) < 2 or knots[-1] != 0 or any(a <= b for a, b in zip(knots, knots[1:])):
            raise ValueError("knots 须为递减的 0 到 1 数值列表，以 0 结尾。")
        if "steps" in options and options["steps"] != len(knots) - 1:
            raise ValueError("自定义噪声表的步数须与 steps 一致（数值个数减 1）。")
        options["knots"] = ",".join(str(value) for value in knots)
    return options


def inference_steps(options: dict, quality: str) -> int:
    if "knots" in options:
        return options["knots"].count(",")
    profile = options.get("inference", inference_profile_for_quality(quality))
    if "steps" in options:
        return options["steps"]
    if profile == "pika" and quality == "high":
        return PIKA_STEPS["high"]
    return profile_sampling(profile).get("steps", PIKA_STEPS["default"])


def effective_step_cache(options: dict, profile: str) -> str:
    """本次生成使用的步间缓存：显式填写优先，留空按方案推荐；空字符串表示不发送。"""
    if is_staged_profile(profile):
        # 两段式档位固定关闭：LiteCa 在 stop-after-step 下会自动停用，且两段缓存状态不一致。
        return ""
    if options.get("step_cache"):
        return options["step_cache"]
    recommended = profile_sampling(profile).get("step_cache", "off")
    return "" if recommended == "off" else recommended


def inference_profile_for_quality(quality: str) -> str:
    if quality in COMMUNITY_PROFILES:
        return quality
    return {"anyflow": "anyflow", "base": "base"}.get(quality, "pika")


def request_quality(request: dict) -> str:
    if "quality" in request:
        return request["quality"]
    payload = request.get("payload", {})
    preset = payload.get("preset")
    if isinstance(preset, str) and preset.startswith("anyflow2-"):
        return "anyflow"
    return "high" if payload.get("steps") == PIKA_STEPS["high"] else "default"


def has_inference_overrides(options: dict) -> bool:
    """判断请求是否改写了官方 preset 的采样配置。"""
    return any(key in {"steps", "sampler", "cfg", "shift", "knots", "lora_strength"} for key in options)


def request_preset(mode: str, profile: str, options: dict, quality: str) -> str | None:
    if has_inference_overrides(options):
        return None
    checkpoint = options.get("checkpoint", "auto")
    uses_ref2va = checkpoint == "ref2va" or (checkpoint == "auto" and mode == "references")
    if profile == "anyflow":
        return "anyflow2-ref2va" if uses_ref2va else "anyflow2-t2va"
    if profile == "pika" and uses_ref2va and quality == "default":
        return "default"
    return None


def format_lora_strength(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".") or "0"


def with_trigger(prompt: str, trigger: str) -> str:
    """社区 LoRA 要求触发词位于提示词开头；已经有时不重复补。"""
    if not trigger or prompt.lstrip().lower().startswith(trigger.lower()):
        return prompt
    return f"{trigger}, {prompt.lstrip()}"


def tela_model_args(mode: str, options: dict, quality: str, preset: str | None = None,
                    stage: int | None = None) -> tuple[str, ...]:
    model_mode = CHECKPOINT_MODES.get(options.get("checkpoint"), mode)
    config = MODE_CONFIG[model_mode]
    profile = options.get("inference", inference_profile_for_quality(quality))
    stack = community_stack(profile, model_mode)
    staged = stack.get("staged") if stack else None
    # 功夫 V7 要求全量主模型，其余档位沿用剪枝主模型。
    checkpoint = (stack["checkpoint"] if stack else None) or config["checkpoint"]
    # preset 是 /render 的请求级配置。使用官方 preset 时，serve 不传
    # LoRA、采样器、CFG、shift 或步数，避免常驻值改变预设的音画调度。
    args = [
        "--checkpoint", checkpoint,
        "--quant", "dit=int8",
        "--quant", f"vae-video-dec={options.get('vae_video_dec', 'int8')}",
    ]
    if preset is None and staged is not None:
        # 两段式武戏档位：一采 CLI 显式传 stage=1，serve 第二段不传 stage（默认按第二段）。
        pass_index = 0 if stage == 1 else 1
        multiplier = options.get("lora_strength", 1.0)
        for name, weight in staged["passes"][pass_index]:
            args.extend(("--lora", f"{name}:{format_lora_strength(weight * multiplier)}:fold"))
        args.extend(("--knots", staged["sigmas"]))
        args.extend(("--sampler", staged["samplers"][pass_index]))
        defaults = profile_sampling(profile)
        for field in ("cfg", "shift"):
            value = options.get(field, defaults.get(field))
            if value is not None:
                args.extend(("--" + field, str(value)))
    elif preset is None:
        if profile == "pika":
            # FL2VA 没有独立随包 preset，使用 Tela 官方 Pika LoRA 和
            # 默认六步噪声表。显式填入六步也保留固定表，避免改用通用排程。
            args.extend(("--lora", f"{config['lora']}:{options.get('lora_strength', 1.0)}"))
            if "knots" in options:
                args.extend(("--knots", options["knots"]))
            elif options.get("steps") == PIKA_STEPS["default"]:
                args.extend(("--knots", PIKA_DEFAULT_KNOTS))
            elif "steps" not in options and quality != "high":
                args.extend(("--knots", PIKA_DEFAULT_KNOTS))
            elif "steps" in options:
                args.extend(("--steps", str(inference_steps(options, quality))))
            elif quality == "high":
                args.extend(("--steps", str(PIKA_STEPS[quality])))
        elif profile == "anyflow":
            # 覆盖 AnyFlow 采样参数时展开与官方 preset 相同的适配器和默认值。
            variant = "ref2va" if model_mode == "references" else "t2va"
            args.extend((
                "--lora", f"anyflow2_h3_{variant}_33b_4step_bf16.safetensors:{options.get('lora_strength', 1.0)}:fold",
            ))
            if "knots" in options:
                args.extend(("--knots", options["knots"]))
            else:
                args.extend(("--steps", str(inference_steps(options, quality))))
        elif stack is not None:
            # 社区档位：按模型卡片堆叠 LoRA，加载时融合（fold）；lora_strength 作为整组倍率。
            multiplier = options.get("lora_strength", 1.0)
            for name, weight in stack["loras"]:
                args.extend(("--lora", f"{name}:{format_lora_strength(weight * multiplier)}:fold"))
            if "knots" in options:
                args.extend(("--knots", options["knots"]))
            else:
                args.extend(("--steps", str(inference_steps(options, quality))))
        else:
            # 原版 H3 使用无 LoRA 的 32 步 Euler 配置。
            if "knots" in options:
                args.extend(("--knots", options["knots"]))
            else:
                args.extend(("--steps", str(inference_steps(options, quality))))
    if "vae_video_enc" in options:
        args.extend(("--quant", f"vae-video-enc={options['vae_video_enc']}"))
    # 采样参数仅在当前请求没有交由官方 preset 托管时传给 serve。
    # 皮卡没有自定义覆盖时沿用 Tela 默认与官方噪声表，不重复传采样器。
    # 两段式档位的采样器已在上面按段选好，不再走通用默认。
    if preset is None and staged is None:
        defaults = {} if profile == "pika" else profile_sampling(profile)
        for field in ("sampler", "cfg", "shift"):
            value = options.get(field)
            if value is None:
                value = defaults.get(field)
            if value is not None:
                args.extend(("--" + field.replace("_", "-"), str(value)))
    return tuple(args)


def staged_profile_plan(mode: str, options: dict, quality: str) -> dict | None:
    """返回两段式武戏档位的执行计划；普通档位返回 None。"""
    model_mode = CHECKPOINT_MODES.get(options.get("checkpoint"), mode)
    profile = options.get("inference", inference_profile_for_quality(quality))
    stack = community_stack(profile, model_mode)
    staged = stack.get("staged") if stack else None
    if staged is None:
        return None
    return {"profile": profile, "model_mode": model_mode, **staged}


def resolve_render_seed(value) -> int:
    """两段式要求两段共用同一个具体种子；-1 或 0 由 Studio 先解析成非 0 值。"""
    if isinstance(value, int) and value > 0:
        return value
    return secrets.randbelow(2_147_483_647) + 1


class TelaProcessManager:
    """同一时刻只运行一套权重，并在任务类型切换时重启 Tela。"""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.process: subprocess.Popen[bytes] | None = None
        self.spark: bool | None = None
        self.vram_budget: str | None = None
        self.model_args: tuple[str, ...] = ()
        self.state = "idle"
        self.renders = 0

    def _tail_log(self, line_count: int = 60) -> str:
        try:
            with TELA_LOG_PATH.open(encoding="utf-8", errors="replace") as log_file:
                return "".join(deque(log_file, maxlen=line_count)).rstrip()
        except OSError:
            return "（暂无日志）"

    def describe_failure(self, headline: str, job: RenderJob | None = None) -> RuntimeError:
        """把启动失败翻成一句人话，同时把原始日志落盘，便于事后定位。"""
        tail = self._tail_log()
        exit_code = self.process.returncode if self.process is not None else None
        LOG.error(headline, job=job.job_id if job else None, exit_code=exit_code, log=str(TELA_LOG_PATH))
        for line in tail.splitlines()[-25:]:
            LOG.warn("tela | " + line.strip(), job=job.job_id if job else None)
        advice = preflight.explain_failure(tail)
        detail = (advice or "推理服务没有正常启动。").replace("\n", "。")
        # 页面气泡只放一行重点，完整日志留在文件里，供开发定位。
        return RuntimeError(f"{headline}。{detail} 完整日志：{TELA_LOG_PATH}")

    def _stop(self) -> None:
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        self.process = None
        self.spark = None
        self.vram_budget = None
        self.model_args = ()
        self.state = "idle"

    def free_vram(self) -> bool:
        """优先让 Tela 原地释放显存并保留进程；旧版无 /free 时回退到卸载进程。"""
        process = self.process
        if process is None or process.poll() is not None:
            self._stop()
            return False
        if self.state == "parked":
            return True
        request = Request(
            f"{TELA_URL}/free", data=b"{}",
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urlopen(request, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not isinstance(result, dict) or result.get("ok") is False:
                raise ValueError("Tela /free 未返回有效结果")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as error:
            print(f"[推理服务] Tela /free 不可用，改为卸载进程：{error}", flush=True)
            self._stop()
            return False
        self.state = "parked"
        print(f"[推理服务] Tela 已原地释放显存（可用 {result.get('vram_free_mb', '—')} MB），下次生成快速恢复。", flush=True)
        return True

    def interrupt(self) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        # SIGTERM 会等当前采样结束。终止 Tela 独立进程组，编码子进程也会退出。
        try:
            if os.name == "posix":
                if os.getpgid(process.pid) == process.pid:
                    os.killpg(process.pid, signal.SIGKILL)
                elif process.poll() is None:
                    raise OSError("Tela 子进程不在独立进程组。")
            else:
                process.kill()
        except ProcessLookupError:
            pass

    def _start(self, spark: bool, vram_budget: str, job: RenderJob, model_args: tuple[str, ...]) -> None:
        self.state = "loading"
        TELA_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(TELA_BIN), "serve",
            *model_args,
            "--spark", "on" if spark else "off",
            "--vram-budget", vram_budget,
            # v0.5.23 起 /render 默认关闭，Studio 仍使用这套同源本地接口。
            "--allow-legacy-render",
            "--listen", "127.0.0.1:8765",
        ]
        LOG.info("启动推理服务", job=job.job_id, vram_budget=vram_budget, spark=spark,
                 args=" ".join(command[1:]))
        with TELA_LOG_PATH.open("ab") as log_file:
            with JOBS_LOCK:
                job.check_cancellation()
                try:
                    self.process = subprocess.Popen(
                        command,
                        env=os.environ.copy(),
                        cwd=DATA_ROOT,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                except OSError as error:
                    LOG.exception("Tela 推理程序无法执行", error, job=job.job_id, binary=str(TELA_BIN))
                    raise RuntimeError(
                        f"无法执行 Tela 推理程序：{TELA_BIN}\n"
                        "Tela 可能没装好或没有执行权限。用 start.sh 启动会自动安装，"
                        "手工部署可设置 TELA_BIN 指向已解压的 tela。"
                    ) from error
        LOG.info("推理服务进程已创建", job=job.job_id, pid=self.process.pid)
        self.spark = spark
        self.vram_budget = vram_budget
        self.model_args = model_args
        health_url = f"{TELA_URL}/health"
        for _ in range(300):
            with JOBS_LOCK:
                job.check_cancellation()
            if self.process.poll() is not None:
                failure = self.describe_failure("Tela 推理服务启动失败", job)
                self._stop()
                raise failure
            try:
                with urlopen(health_url, timeout=3) as response:
                    health = json.loads(response.read().decode("utf-8"))
                if health.get("ready"):
                    self.state = "ready"
                    LOG.info("推理服务就绪", job=job.job_id, gpu=health.get("gpu"), model=model_args[1],
                             vram_budget=vram_budget)
                    print(f"[推理服务] Tela 已就绪：{health.get('gpu', 'CUDA GPU')} · {model_args[1]} · 显存预算 {vram_budget}", flush=True)
                    return
            except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError):
                pass
            time.sleep(2)
        failure = self.describe_failure("等待 Tela 就绪超时", job)
        self._stop()
        raise failure

    def ensure_mode(self, mode: str, spark: bool, vram_budget: str, job: RenderJob) -> None:
        options = job.request.get("inference_options", {})
        quality = job.request.get("quality", "default")
        profile = options.get("inference", inference_profile_for_quality(quality))
        preset = job.request.get("payload", {}).get("preset") or request_preset(mode, profile, options, quality)
        model_args = tela_model_args(mode, options, quality, preset)
        if (
            self.process and self.process.poll() is None and self.model_args == model_args
            and self.spark == spark and self.vram_budget == vram_budget
        ):
            return
        self._stop()
        try:
            self._start(spark, vram_budget, job, model_args)
        except BaseException:
            self._stop()
            raise

    def encode_audio_refs(self, job: RenderJob, paths: list[str], bundle: Path) -> None:
        # 先释放常驻推理权重，让音频 VAE 单独使用 GPU。
        self._stop()
        command = [str(TELA_BIN), "refmod", "--dtype", "f16", "-o", str(bundle)]
        for path in paths:
            command.extend(("--ref", path))
        TELA_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        print(f"[音频预编码] {job.job_id} · {len(paths)} 条 · {bundle.name}", flush=True)
        try:
            with TELA_LOG_PATH.open("ab") as log_file, JOBS_LOCK:
                job.check_cancellation()
                self.process = subprocess.Popen(
                    command, cwd=DATA_ROOT, stdout=log_file,
                    stderr=subprocess.STDOUT, start_new_session=(os.name == "posix"),
                )
            deadline = time.monotonic() + 180
            while self.process.poll() is None:
                with JOBS_LOCK:
                    job.check_cancellation()
                if time.monotonic() >= deadline:
                    self.interrupt()
                    raise RuntimeError("参考音频预编码超时，请缩短音频后重试。")
                time.sleep(0.2)
            with JOBS_LOCK:
                job.check_cancellation()
            if self.process.returncode or not bundle.is_file() or not bundle.stat().st_size:
                raise RuntimeError(f"参考音频预编码失败。最近 Tela 日志如下：\n{self._tail_log(20)}")
        finally:
            if self.process is not None:
                self.interrupt()
                self.process.wait(timeout=10)
                self.process = None

    def run_staged_pass1(self, job: RenderJob, command: list[str], latent_path: Path) -> int:
        """两段式第一段：独立 CLI 跑高噪声段并写出 latent，返回耗时毫秒。

        第一段必须走 Tela CLI（/render 只写视频）；进程挂在 self.process 上便于取消时终止，
        成功后清空进程引用，后续由 ensure_mode 拉起二采 serve。
        """
        TELA_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        print(f"[两段式] 第一段开始 · {job.job_id} · 输出 {latent_path.name}", flush=True)
        LOG.info("启动两段式第一段", job=job.job_id, args=" ".join(command[1:]))
        started = time.monotonic()
        with TELA_LOG_PATH.open("ab") as log_file:
            with JOBS_LOCK:
                job.check_cancellation()
                try:
                    self.process = subprocess.Popen(
                        command,
                        env=os.environ.copy(),
                        cwd=DATA_ROOT,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                except OSError as error:
                    LOG.exception("Tela 推理程序无法执行", error, job=job.job_id, binary=str(TELA_BIN))
                    raise RuntimeError(
                        f"无法执行 Tela 推理程序：{TELA_BIN}\n"
                        "Tela 可能没装好或没有执行权限。用 start.sh 启动会自动安装，"
                        "手工部署可设置 TELA_BIN 指向已解压的 tela。"
                    ) from error
        process = self.process
        deadline = time.monotonic() + 3600
        try:
            while process.poll() is None:
                with JOBS_LOCK:
                    job.check_cancellation()
                if time.monotonic() >= deadline:
                    self.interrupt()
                    process.wait(timeout=10)
                    raise RuntimeError("两段式第一段推理超时，请缩短时长或降低分辨率后重试。")
                time.sleep(0.2)
            if process.returncode:
                raise self.describe_failure("两段式第一段推理失败", job)
            if not latent_path.is_file() or latent_path.stat().st_size == 0:
                raise RuntimeError(f"两段式第一段没有写出有效 latent。最近 Tela 日志如下：\n{self._tail_log(20)}")
        finally:
            # 取消时进程还在跑，保留 self.process 交给 run_render 的取消分支停止。
            if process.poll() is not None:
                self.process = None
                self.state = "idle"
        elapsed_ms = int((time.monotonic() - started) * 1000)
        print(f"[两段式] 第一段完成 · {job.job_id} · {elapsed_ms} ms · {latent_path.name}", flush=True)
        return elapsed_ms

    def health(self) -> dict:
        running = self.process is not None and self.process.poll() is None
        state = self.state if running else "idle"
        return {
            "ok": True,
            "ready": running and state in {"ready", "generating"},
            "state": "idle" if state == "parked" else state,
            "renders": self.renders,
            "vram_budget": self.vram_budget if running else None,
            "default_vram_budget": DEFAULT_VRAM_BUDGET,
            **gpu_status(),
        }


def json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def request_tela_render(payload: dict) -> dict:
    request = Request(
        f"{TELA_URL}/render", data=json_bytes(payload),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(request, timeout=3600) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        with error:
            try:
                details = json.load(error)
            except (UnicodeDecodeError, json.JSONDecodeError):
                details = None
        message = details.get("error") if isinstance(details, dict) else None
        raise RuntimeError(message or f"Tela 返回 HTTP {error.code}") from error
    except (TimeoutError, OSError) as error:
        raise RuntimeError(f"无法获取 Tela 的推理结果：{error}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Tela 返回了无法解析的推理结果。") from error
    if not isinstance(result, dict):
        raise RuntimeError("Tela 返回了无效的推理结果。")
    if result.get("ok") is False:
        raise RuntimeError(result.get("error") or "Tela 推理失败。")
    return result


def staged_pass1_command(mode: str, options: dict, quality: str, staged: dict, payload: dict,
                         seed: int, prompt_path: Path, latent_path: Path, spark: bool,
                         vram_budget: str) -> list[str]:
    """构造两段式第一段 CLI 命令：一采只跑前 split 步，输出 latent 给二采续跑。"""
    command = [
        str(TELA_BIN), "render",
        *tela_model_args(mode, options, quality, preset=None, stage=1),
        "--size", str(payload["size"]),
        "--frames", str(payload["frames"]),
        "--seed", str(seed),
        "--prompt", f"@{prompt_path.as_posix()}",
        "--spark", "on" if spark else "off",
        "--vram-budget", vram_budget,
        "--stop-after-step", str(staged["split"]),
        "-o", str(latent_path),
    ]
    for ref in payload.get("refs", []):
        command.extend(("--ref", str(ref)))
    for field, flag in (("first_frame", "--first-frame"), ("last_frame", "--last-frame")):
        if payload.get(field):
            command.extend((flag, str(payload[field])))
    if payload.get("audio"):
        command.extend(("--audio", str(payload["audio"])))
    # 多音频预编码的 RefMod 与第二段保持一致；步间缓存等只在 /render 生效的选项不传给第一段。
    for option in payload.get("options", []):
        key, separator, value = option.partition("=")
        if separator and key == "refmod":
            command.extend(("--refmod", value))
    return command


def run_render(job: RenderJob, manager: TelaProcessManager, mode: str, spark: bool,
               vram_budget: str, payload: dict) -> None:
    output_path = Path(payload["out"])
    output_name = output_path.name
    width, height = map(int, payload["size"].split("x"))
    options = job.request.get("inference_options", {})
    checkpoint_mode = CHECKPOINT_MODES.get(options.get("checkpoint"), mode)
    checkpoint = "Ref2VA" if checkpoint_mode == "references" or payload.get("preset") == "anyflow2-ref2va" else "FL2VA"
    label = MODE_CONFIG[mode]["label"].split(" · ")[0] + f" · {checkpoint}"
    keyframe = output_path.with_suffix(".tail.png") if job.request.get("extension") else None
    audio_bundle = None
    prompt_path = None
    latent_path = None
    with manager.lock:
        try:
            quality = request_quality(job.request)
            profile = options.get("inference", inference_profile_for_quality(quality))
            staged = staged_profile_plan(mode, options, quality)
            render_seed = resolve_render_seed(payload.get("seed")) if staged else None
            steps = payload.get("steps", inference_steps(options, quality))
            step_cache = effective_step_cache(options, profile)
            if not job.video:
                # 从任务设置填入本次请求，也兼容升级前已排队的任务快照。
                payload = {
                    **payload,
                    **{field: options[field] for field in ("crf", "pix_fmt") if field in options},
                }
            if staged:
                steps_label = (
                    f"{profile} · {steps} 步（{staged['split']}+{staged['steps'] - staged['split']}）"
                    f" · 采样 {staged['samplers'][0]} → {staged['samplers'][1]}"
                    f" · 视频解码 {options.get('vae_video_dec', 'int8')} · 两段式 · 种子 {render_seed}"
                )
            else:
                steps_label = f"{profile} · {steps} 步 · 视频解码 {options.get('vae_video_dec', 'int8')}"
                if step_cache:
                    steps_label += f" · 步缓存 {step_cache}"
            print(f"[生成开始] {job.job_id} · {label} · {output_name} · {width}x{height} · {payload['frames']} 帧 · {steps_label} · 显存预算 {vram_budget}", flush=True)
            if keyframe:
                extension_keyframe(job, keyframe, JOBS_LOCK)
                payload = {**payload, "first_frame": keyframe.as_posix()}
            audio_refs = [ref for ref in payload.get("refs", []) if Path(ref).suffix in AUDIO_EXTENSIONS]
            if len(audio_refs) > 1:
                render_refs = [ref for ref in payload["refs"] if ref not in audio_refs]
                if payload["audio"] == "forced":
                    track = job.request.get("forced_audio") or audio_refs[0]
                    audio_refs.remove(track)
                    render_refs.append(track)
                payload = {**payload, "refs": render_refs}
                if payload["audio"] != "none":
                    audio_bundle = output_path.with_suffix(".audio-refmod.safetensors")
                    audio_bundle.unlink(missing_ok=True)
                    manager.encode_audio_refs(job, audio_refs, audio_bundle)
                    payload["options"] = [*payload.get("options", []), f"refmod={audio_bundle.as_posix()}"]
            if step_cache:
                payload["options"] = [*payload.get("options", []), f"step-cache={step_cache}"]
            # 社区 LoRA 要求触发词位于提示词开头；只在真正发给 Tela 的副本里补，配方和标题保持原文。
            stack = community_stack(profile, checkpoint_mode)
            if stack and stack["trigger"]:
                payload = {**payload, "prompt": with_trigger(payload["prompt"], stack["trigger"])}
            pass1_command = None
            pass2_payload = None
            if staged:
                # 两段必须共用同一个具体 seed、同一张完整 sigma 表和同一份 prompt/素材/音频设置。
                prompt_path = output_path.with_suffix(".pass1.prompt.txt")
                latent_path = output_path.with_suffix(".pass1.safetensors")
                prompt_path.unlink(missing_ok=True)
                latent_path.unlink(missing_ok=True)
                prompt_path.write_text(payload["prompt"], encoding="utf-8")
                pass1_command = staged_pass1_command(
                    mode, options, quality, staged, payload, render_seed,
                    prompt_path, latent_path, spark, vram_budget,
                )
                pass2_payload = {
                    **payload,
                    "seed": render_seed,
                    "options": [
                        *payload.get("options", []),
                        f"canvas={latent_path.as_posix()}",
                        f"resume-step={staged['split']}",
                    ],
                }
                # 第一段 CLI 要独占显存，先停下常驻 serve。
                manager._stop()
                with JOBS_LOCK:
                    job.check_cancellation()
                    manager.state = "generating"
                    job.state = "generating"
                    job.request["phase_started_at"] = time.time()
                    JOBS.save(job)
            else:
                manager.ensure_mode(mode, spark, vram_budget, job)
                with JOBS_LOCK:
                    job.check_cancellation()
                    manager.state = "generating"
                    job.state = "generating"
                    job.request["phase_started_at"] = time.time()
                    JOBS.save(job)
            try:
                if staged:
                    pass1_ms = manager.run_staged_pass1(job, pass1_command, latent_path)
                    with JOBS_LOCK:
                        job.check_cancellation()
                    manager.ensure_mode(mode, spark, vram_budget, job)
                    LOG.info("启动两段式第二段", job=job.job_id, canvas=latent_path.name,
                             resume_step=staged["split"])
                    result = request_tela_render(pass2_payload)
                else:
                    result = request_tela_render(payload)
                    pass1_ms = 0
                if not output_path.is_file() or output_path.stat().st_size == 0:
                    raise RuntimeError("Tela 已返回完成，但临时输出目录中没有有效视频文件。")
                if job.video:
                    normalize_video(job, output_path, JOBS_LOCK)
            finally:
                manager.state = "ready"
            response = {
                "ok": True,
                "filename": output_name,
                "media_url": f"/media/{output_name}",
                "mode_name": label,
                "wall_ms": int(result.get("wall_ms", 0)) + pass1_ms,
                "dit_ms": result.get("dit_ms", 0),
                "frames": result.get("frames", payload["frames"]),
                "width": result.get("width", width),
                "height": result.get("height", height),
                "cache_hit": result.get("cache_hit", False),
                "vram_budget": vram_budget,
                "steps": steps,
                "step_cache": step_cache or "off",
            }
            if staged:
                response.update({
                    "seed": render_seed,
                    "staged": True,
                    "handover_sigma": staged["handover_sigma"],
                    "pass1_wall_ms": pass1_ms,
                })
            with JOBS_LOCK:
                job.check_cancellation()
                manager.renders += 1
                job.result = response
                job.state = "completed"
                JOBS.save(job)
            print(f"[生成完成] {job.job_id} · {output_name} · {response['wall_ms']} ms", flush=True)
        except Exception as error:
            detail = str(error)
            if not any("\u4e00" <= char <= "\u9fff" for char in detail):
                # 底层英文报错翻成人话，原样保留在日志里。
                friendly = preflight.explain_failure(detail)
                if friendly:
                    detail = f"{friendly}\n原始信息：{detail}"
            LOG.error("生成失败", job=job.job_id, mode=mode, output=output_name, error=detail)
            with JOBS_LOCK:
                if job.state != "cancelling":
                    job.error = detail
                    job.state = "failed"
                    job.error_code = "generation_failed"
                    JOBS.save(job)
                    try:
                        output_path.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        print(f"[清理失败] {job.job_id} · {cleanup_error}", flush=True)
                    print(f"[生成失败] {job.job_id} · {output_name} · {error}", flush=True)
                    return

            try:
                manager._stop()
            except (OSError, subprocess.SubprocessError) as error:
                print(f"[停止失败] {job.job_id} · {error}", flush=True)
                with JOBS_LOCK:
                    job.error = "未能停止 Tela 推理进程，请检查服务日志。"
                    job.state = "failed"
                    job.error_code = "cancel_failed"
                    JOBS.save(job)
                return
            try:
                output_path.unlink(missing_ok=True)
            except OSError as error:
                print(f"[清理失败] {job.job_id} · {output_name} · {error}", flush=True)
            with JOBS_LOCK:
                if job.error_code == "server_restarted":
                    job.state = "failed"
                    job.error = "Studio 在生成期间退出，请重新提交这条任务。"
                else:
                    job.state = "cancelled"
                    job.error_code = "cancelled"
                JOBS.save(job)
            print(f"[任务已停止] {job.job_id} · {output_name} · {job.error_code}", flush=True)
        finally:
            if keyframe:
                cleanup_job_file(job.job_id, keyframe)
            if audio_bundle:
                cleanup_job_file(job.job_id, audio_bundle)
            if prompt_path:
                cleanup_job_file(job.job_id, prompt_path)
            if latent_path:
                cleanup_job_file(job.job_id, latent_path)


def cleanup_job_file(job_id: str, path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".meta.json").unlink(missing_ok=True)
    except OSError as error:
        print(f"[清理失败] {job_id} · {error}", flush=True)


def work_queue() -> None:
    global ACTIVE_JOB
    while True:
        with JOBS_LOCK:
            while not SHUTTING_DOWN and (job := JOBS.next()) is None:
                JOBS_LOCK.wait()
            if SHUTTING_DOWN:
                return
            job.state = "loading"
            job.started_at = time.time()
            JOBS.save(job)
            ACTIVE_JOB = job
        try:
            request = job.request
            run_render(job, TELA_MANAGER, request["mode"], request["spark"],
                       request["vram_budget"], request["payload"])
        except Exception as error:
            print(f"[队列任务异常] {job.job_id} · {error}", flush=True)
            with JOBS_LOCK:
                if job.state not in FINISHED_JOB_STATES:
                    job.state = "failed"
                    job.error = str(error)
                    job.error_code = "generation_failed"
                JOBS.save(job)
        finally:
            for upload in job.owned_uploads:
                cleanup_job_file(job.job_id, Path(upload))
            with JOBS_LOCK:
                ACTIVE_JOB = None


def cancel_job(job: RenderJob, *, restarting=False) -> None:
    if job.state == "queued":
        job.state = "cancelled"
        job.error_code = "cancelled"
    elif job is ACTIVE_JOB and job.state in {"loading", "generating"}:
        TELA_MANAGER.interrupt()
        job.state = "cancelling"
        job.request["phase_started_at"] = time.time()
        if restarting:
            job.error_code = "server_restarted"
    else:
        return
    JOBS.save(job)
    if job.state == "cancelled":
        for upload in job.owned_uploads:
            cleanup_job_file(job.job_id, Path(upload))
    print(f"[停止任务] {job.job_id} · {job.state}", flush=True)


def studio_output(job: RenderJob) -> Path | None:
    filename = (job.result or {}).get("filename", "")
    if job.state == "completed" and SAFE_OUTPUT_PATTERN.fullmatch(filename):
        path = OUTPUT_DIR / filename
        if path.is_file() and not path.is_symlink():
            return path
    return None


def studio_summary(job: RenderJob) -> dict:
    summary = job.snapshot()
    request = job.request
    payload = request["payload"]
    created_at = request.get("created_at") or (job.video or {}).get("created_at")
    target_seconds = float(job.video["seconds"]) if job.video else payload["frames"] / 24
    summary.update(
        mode=request["mode"], size=payload["size"], created_at=created_at,
        completed_at=job.completed_at, started_at=job.started_at,
        title=payload["prompt"][:180], available=studio_output(job) is not None,
        target_seconds=target_seconds, origin="API Key" if job.video else "Studio",
    )
    if job.state not in FINISHED_JOB_STATES:
        summary["phase_started_at"] = (
            request.get("phase_started_at") or job.started_at or request.get("created_at")
        )
    return summary


def studio_recipe(job: RenderJob) -> dict:
    # 旧网页任务也能从 Tela 请求恢复槽位与顺序。
    request = job.request
    payload = request["payload"]
    mode = request["mode"]
    names = request.get("asset_names", {})

    def asset(raw_path, label):
        path = Path(str(raw_path).removesuffix(":0.92mp"))
        kind = ("image" if path.suffix in IMAGE_EXTENSIONS else
                "video" if path.suffix in VIDEO_EXTENSIONS else "audio")
        in_uploads = path.parent in (UPLOAD_DIR, UPLOAD_DIR.resolve()) and FILE_ID_PATTERN.fullmatch(path.name)
        is_api_output = path.parent in (OUTPUT_DIR, OUTPUT_DIR.resolve()) and re.fullmatch(
            r"video_[a-f0-9]{32}\.mp4", path.name
        )
        if not (in_uploads or is_api_output):
            return {"name": label, "kind": kind, "available": False}
        display_name = names.get(path.name)
        if not display_name and in_uploads:
            try:
                metadata = json.loads(path.with_name(path.name + ".meta.json").read_text(encoding="utf-8"))
                display_name = metadata.get("name") if isinstance(metadata, dict) else None
            except (OSError, ValueError):
                pass
        return {"id": path.name, "name": display_name or path.name, "kind": kind,
                "available": path.is_file() and not path.is_symlink()}

    assets = {}
    for key, label in (("first_frame", "首帧图片"), ("last_frame", "尾帧图片")):
        if payload.get(key):
            assets[key] = asset(payload[key], label)
    refs = payload.get("refs", [])
    if mode == "references":
        assets["references"] = []
        kind_counts = {"image": 0, "video": 0, "audio": 0}
        for index, path in enumerate(refs, 1):
            reference = asset(path, f"参考素材 {index}")
            kind_counts[reference["kind"]] = kind_counts.get(reference["kind"], 0) + 1
            reference["order"] = index
            reference["prompt_label"] = {
                "image": f"Picture {kind_counts['image']}",
                "video": f"Video {kind_counts['video']}",
                "audio": f"外部音频 {kind_counts['audio']}",
            }.get(reference["kind"], f"参考素材 {index}")
            assets["references"].append(reference)
    elif refs:
        assets["source_audio"] = asset(refs[0], "输入音频")
    source_video = request.get("extension", {}).get("source_path")
    source_id = request.get("source_id")
    if source_video:
        assets["source_video"] = asset(source_video, "续片源视频")
    elif source_id:
        assets["source_video"] = asset(OUTPUT_DIR / f"video_{source_id}.mp4", "源视频")
    width, height = map(int, payload["size"].split("x"))
    return {
        "mode": mode, "prompt": payload["prompt"], "width": width, "height": height,
        "frames": payload["frames"], "seed": payload.get("seed", -1), "spark": request.get("spark", True),
        "quality": request_quality(request),
        "inference_options": request.get("inference_options", {}),
        "vram_budget": request.get("vram_budget", DEFAULT_VRAM_BUDGET),
        "audio": payload.get("audio", "generate"), "assets": assets,
        "origin": "API Key" if job.video else "Studio",
    }


class TelaPageHandler(BaseHTTPRequestHandler):
    server_version = "TelaH3Page/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[页面服务] {self.address_string()} - {fmt % args}", flush=True)

    def send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status: int, value: object) -> None:
        self.send_bytes(status, json_bytes(value), "application/json; charset=utf-8")

    def send_vendor(self, relative: str) -> None:
        """发送 vendor 目录下的前端依赖，限制在工作区内并校验扩展名。"""
        parts = PurePosixPath(relative).parts
        if not parts or ".." in parts:
            self.send_json(404, {"ok": False, "error": "找不到请求的静态资源。"})
            return
        target = (VENDOR_DIR.joinpath(*parts)).resolve()
        try:
            target.relative_to(VENDOR_DIR.resolve())
        except ValueError:
            self.send_json(404, {"ok": False, "error": "找不到请求的静态资源。"})
            return
        mime = VENDOR_TYPES.get(target.suffix.lower())
        if mime is None:
            self.send_json(404, {"ok": False, "error": "找不到请求的静态资源。"})
            return
        try:
            self.send_bytes(200, target.read_bytes(), mime)
        except OSError:
            self.send_json(404, {"ok": False, "error": "找不到请求的静态资源。"})

    def read_body(self, limit: int) -> bytes:
        raw_length = self.headers.get("Content-Length", "")
        if not raw_length.isdigit():
            raise ValueError("请求缺少有效的 Content-Length。")
        length = int(raw_length)
        if length > limit:
            raise ValueError("请求内容超过大小限制。")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("请求体未完整到达。")
        return body

    def do_GET(self) -> None:
        route = urlsplit(self.path)
        path = route.path
        if path.startswith(("/v1/", "/v2/")):
            self.handle_video_api("GET")
            return
        if path in PAGE_FILES:
            filename, mime = PAGE_FILES[path]
            try:
                self.send_bytes(200, (ROOT / filename).read_bytes(), f"{mime}; charset=utf-8")
            except OSError as error:
                self.send_json(500, {"ok": False, "error": f"无法读取页面文件：{error}"})
            return
        if path.startswith("/vendor/"):
            self.send_vendor(path.removeprefix("/vendor/"))
            return
        if self.path == "/api/health":
            # 页面在线但推理服务没起来是常态（按需加载），这里始终返回 200，
            # 用 state 区分状态，避免前端误报“服务未连接”。
            if TELA_MANAGER is None:
                payload = {"ok": True, "ready": False, "state": "starting", "renders": 0}
            else:
                payload = TELA_MANAGER.health()
            payload["data_root"] = str(DATA_ROOT)
            payload["memory"] = memory_status()
            jobs = globals().get("JOBS")
            if jobs is not None:
                with JOBS_LOCK:
                    payload["pending_jobs"] = jobs.pending()
            try:
                payload["disk_free_gib"] = shutil.disk_usage(DATA_ROOT).free / (1024**3)
            except OSError:
                payload["disk_free_gib"] = None
            payload["preflight"] = preflight.snapshot()
            payload["log_path"] = str(STUDIO_LOG_PATH)
            self.send_json(200, payload)
            return
        if self.path == "/api/preflight":
            self.send_json(200, refresh_preflight(force=True))
            return
            return
        if self.path == "/api/video-config":
            self.send_json(200, {
                "models": list(MODEL_MODES),
                "key": get_api_key(),
                "cookies": self.headers.get("Cookie", ""),
            })
            return
        if self.path == "/api/inference-profiles":
            self.send_json(200, profile_metadata())
            return
        if path.startswith("/media/"):
            self.send_media(path.removeprefix("/media/"), parse_qs(route.query))
            return
        if path == "/api/jobs":
            self.handle_studio_list(parse_qs(route.query))
            return
        if path == "/api/works/download":
            self.handle_batch_download(parse_qs(route.query))
            return
        if path.startswith("/api/jobs/"):
            job_id = path.removeprefix("/api/jobs/")
            with JOBS_LOCK:
                job = JOBS.get(job_id, api=None) if JOB_ID_PATTERN.fullmatch(job_id) else None
            snapshot = {**studio_summary(job), "recipe": studio_recipe(job)} if job else None
            if snapshot is None:
                self.send_json(404, {"ok": False, "error": "任务记录已失效或不存在。"})
            else:
                self.send_json(200, snapshot)
            return
        self.send_json(404, {"ok": False, "error": "找不到请求的页面或资源。"})

    def do_HEAD(self) -> None:
        route = urlsplit(self.path)
        if route.path.startswith(("/v1/", "/v2/")):
            self.handle_video_api("HEAD")
        elif route.path == "/api/works/download":
            self.handle_batch_download(parse_qs(route.query))
        elif route.path.startswith("/media/"):
            self.send_media(route.path.removeprefix("/media/"), parse_qs(route.query))
        else:
            self.send_response(404)
            self.end_headers()

    def do_DELETE(self) -> None:
        if urlsplit(self.path).path.startswith(("/v1/", "/v2/")):
            self.handle_video_api("DELETE")
            return
        prefix = "/api/jobs/"
        job_id = self.path.removeprefix(prefix)
        if not self.path.startswith(prefix) or not JOB_ID_PATTERN.fullmatch(job_id):
            self.send_json(404, {"ok": False, "error": "任务记录已失效或不存在。"})
            return

        try:
            with JOBS_LOCK:
                job = JOBS.get(job_id, api=None)
                if job is None:
                    status, payload = 404, {"ok": False, "error": "任务记录已失效或不存在。"}
                else:
                    cancel_job(job if not ACTIVE_JOB or ACTIVE_JOB.job_id != job_id else ACTIVE_JOB)
                    job = JOBS.get(job_id, api=None)
                    status = 202 if job.state == "cancelling" else 200
                    payload = job.snapshot()
            self.send_json(status, payload)
        except (BrokenPipeError, ConnectionResetError):
            print(f"[连接断开] {self.path}", flush=True)
        except OSError as error:
            print(f"[停止失败] {job_id} · {error}", flush=True)
            self.send_json(500, {"ok": False, "error": "未能停止 Tela 推理进程，请检查服务日志。"})

    def do_POST(self) -> None:
        if urlsplit(self.path).path.startswith(("/v1/", "/v2/")):
            self.handle_video_api("POST")
            return
        try:
            if self.path == "/api/upload":
                self.handle_upload()
            elif self.path == "/api/render":
                self.handle_render()
            elif self.path == "/api/video-config":
                self.handle_api_key_regenerate()
            elif self.path == "/api/free":
                if TELA_MANAGER is None:
                    raise RuntimeError("Tela 服务管理器尚未启动。")
                if not TELA_MANAGER.lock.acquire(blocking=False):
                    self.send_json(409, {"ok": False, "error": "正在加载模型或生成视频，任务完成后可释放显存。"})
                    return
                try:
                    freed_in_place = TELA_MANAGER.free_vram()
                finally:
                    TELA_MANAGER.lock.release()
                if not freed_in_place:
                    print("[推理服务] 已卸载 Tela 模型进程，下次生成时按需加载。", flush=True)
                self.send_json(200, {**TELA_MANAGER.health(), "freed_in_place": freed_in_place})
            else:
                self.send_json(404, {"ok": False, "error": "找不到请求的接口。"})
        except (BrokenPipeError, ConnectionResetError):
            print(f"[连接断开] {self.path}", flush=True)
        except ValueError as error:
            self.send_json(400, {"ok": False, "error": str(error)})
        except Exception as error:
            print(f"[请求失败] {self.path}: {error}", flush=True)
            self.send_json(500, {"ok": False, "error": f"处理请求失败：{error}"})

    def handle_api_key_regenerate(self) -> None:
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"ok": False, "error": "请求须使用 application/json。"})
            return
        payload = json.loads(self.read_body(4096))
        if not isinstance(payload, dict) or payload.get("action") != "regenerate":
            self.send_json(400, {"ok": False, "error": "不支持的 API Key 操作。"})
            return
        self.send_json(200, {
            "key": regenerate_api_key(),
            "cookies": self.headers.get("Cookie", ""),
        })

    def handle_upload(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            raise ValueError("请使用表单上传素材。")
        body = self.read_body(MAX_UPLOAD_BYTES + 64 * 1024)
        envelope = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body
        message = BytesParser(policy=policy.default).parsebytes(envelope)
        if not message.is_multipart():
            raise ValueError("上传表单格式无效。")

        for part in message.iter_parts():
            if part.get_param("name", header="content-disposition") != "file":
                continue
            original_name = Path(part.get_filename() or "").name
            extension = Path(original_name).suffix.lower()
            content = part.get_payload(decode=True) or b""
            if extension not in ALLOWED_EXTENSIONS:
                raise ValueError("不支持此素材格式，请检查文件扩展名。")
            if not content or len(content) > MAX_UPLOAD_BYTES:
                raise ValueError("素材为空或超过 20 MiB。")
            file_id = f"{secrets.token_hex(10)}{extension}"
            upload_path = UPLOAD_DIR / file_id
            upload_path.write_bytes(content)
            (UPLOAD_DIR / f"{file_id}.meta.json").write_text(
                json.dumps({"name": original_name[:200]}, ensure_ascii=False), encoding="utf-8"
            )
            self.send_json(200, {"ok": True, "file_id": file_id, "filename": original_name})
            return
        raise ValueError("上传表单中没有找到素材文件。")

    def resolve_upload(self, file_id: object, label: str, extensions: set[str]) -> Path:
        if not isinstance(file_id, str) or not FILE_ID_PATTERN.fullmatch(file_id):
            raise ValueError(f"{label}文件标识无效，请重新上传。")
        path = UPLOAD_DIR / file_id
        if path.suffix not in extensions:
            raise ValueError(f"{label}文件格式无效。")
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"{label}文件已过期，请重新上传。")
        return path

    def handle_video_api(self, method: str) -> None:
        self.connection.settimeout(30)
        api = VideoAPI(self, JOBS, JOBS_LOCK, UPLOAD_DIR, OUTPUT_DIR, cancel_job, lambda: ACTIVE_JOB)
        try:
            try:
                api.dispatch(method)
            except VideoAPIError as error:
                api.send_error(error.status, str(error), error.code, error.param)
            except ValueError as error:
                api.send_error(400, str(error), "invalid_request")
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                raise
            except Exception as error:
                print(f"[视频 API 请求失败] {urlsplit(self.path).path}: {error}", flush=True)
                api.send_error(500, "服务器无法处理请求。", "internal_error")
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            print(f"[连接断开] {urlsplit(self.path).path}", flush=True)

    def handle_render(self) -> None:
        raw = self.read_body(MAX_JSON_BYTES)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"生成参数不是有效 JSON：{error}") from error
        if not isinstance(data, dict):
            raise ValueError("生成参数必须是对象。")
        status, response = self.submit_render(data)
        self.send_json(status, response)

    def handle_studio_list(self, query: dict) -> None:
        scope = query.get("scope", ["active"])[0]
        order = query.get("order", ["asc" if scope == "active" else "desc"])[0]
        after = query.get("after", [None])[0]
        mode = query.get("mode", [""])[0]
        search = query.get("q", [""])[0].strip()
        if (scope not in {"active", "history", "works"} or order not in {"asc", "desc"}
                or (after and not JOB_ID_PATTERN.fullmatch(after)) or (mode and mode not in MODE_CONFIG)
                or len(search) > 120):
            self.send_json(400, {"ok": False, "error": "列表筛选条件无效。"})
            return
        try:
            with JOBS_LOCK:
                jobs, next_cursor = JOBS.list_studio(scope, order, 20, after, mode, search)
                pending = JOBS.pending()
                latest = JOBS.latest_studio_work()
        except ValueError as error:
            self.send_json(400, {"ok": False, "error": str(error)})
            return
        self.send_json(200, {"ok": True, "jobs": [studio_summary(job) for job in jobs],
                             "next": next_cursor, "pending_jobs": pending, "latest_work_id": latest})

    def handle_batch_download(self, query: dict) -> None:
        ids = list(dict.fromkeys(query.get("id", [])))
        if not 1 <= len(ids) <= BATCH_LIMIT or any(not JOB_ID_PATTERN.fullmatch(item) for item in ids):
            self.send_json(400, {"ok": False, "error": f"每次请选择 1 至 {BATCH_LIMIT} 条作品。"})
            return
        with JOBS_LOCK:
            jobs = [JOBS.get(item, api=None) for item in ids]
        paths = [studio_output(job) if job else None for job in jobs]
        if None in paths:
            self.send_json(404, {"ok": False, "error": "有作品已从临时目录清理，请刷新后重新选择。"})
            return
        if self.command == "HEAD":
            self.send_bytes(200, b"", "application/zip")
            return
        if not BATCH_SLOTS.acquire(blocking=False):
            self.send_json(429, {"ok": False, "error": "批量下载繁忙，请稍后重试。"})
            return
        headers_sent = False
        try:
            self.connection.settimeout(30)
            with ExitStack() as files:
                sources = [files.enter_context(path.open("rb")) for path in paths]
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="minimax-h3-works.zip"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                headers_sent = True
                with ZipFile(self.wfile, "w") as archive:
                    for path, source in zip(paths, sources):
                        with archive.open(path.name, "w", force_zip64=True) as entry:
                            shutil.copyfileobj(source, entry, 1024 * 1024)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            print("[批量下载断开]", flush=True)
        except OSError as error:
            print(f"[批量下载失败] {error}", flush=True)
            if not headers_sent:
                self.send_json(404, {"ok": False, "error": "无法读取所选作品，请刷新后重新选择。"})
        finally:
            BATCH_SLOTS.release()

    def submit_render(self, data: dict, video=None, fingerprint=None, source=None,
                      owned_uploads=(), extension=None, h3_v2_metadata=None) -> tuple[int, dict]:

        job_id = data.pop("job_id", secrets.token_hex(16))
        if not isinstance(job_id, str) or not JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("任务编号格式无效。")
        fingerprint = fingerprint or hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

        prompt = data.get("prompt", "")
        prompt_limit = 32000 if video else 12000
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > prompt_limit:
            raise ValueError(f"画面描述不能为空，且长度不能超过 {prompt_limit} 个字符。")
        mode = data.get("mode")
        if not isinstance(mode, str) or mode not in MODE_CONFIG:
            raise ValueError("请选择文生视频、图生视频或多参考生成模式。")
        frames = data.get("frames")
        if type(frames) is not int or (not video and frames not in ALLOWED_FRAME_COUNTS):
            raise ValueError("时长帧数无效，请从页面提供的时长选项中选择。")
        width, height = data.get("width"), data.get("height")
        if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
            raise ValueError("画幅尺寸无效。")
        if width % 32 or height % 32:
            raise ValueError("宽度和高度都须为 32 的倍数。")
        if width * height > MAX_FRAME_PIXELS:
            raise ValueError(f"画幅总像素不能超过 {MAX_FRAME_PIXELS:,}（1920×1088）。")
        seed = data.get("seed", -1)
        if not isinstance(seed, int) or seed < -1 or seed > 4_294_967_295:
            raise ValueError("随机种子须为 -1 或 0 到 4294967295。")

        first_frame, last_frame = data.get("first_frame"), data.get("last_frame")
        has_keyframe = first_frame not in (None, "") or last_frame not in (None, "")
        if mode == "image" and not has_keyframe and not extension:
            raise ValueError("图生视频至少需要一张首帧或尾帧图片。")
        if mode != "image" and has_keyframe:
            raise ValueError("首帧和尾帧仅用于图生视频。")

        raw_references = data.get("references", [])
        if not isinstance(raw_references, list):
            raise ValueError("参考素材列表格式无效。")
        if mode != "references" and raw_references:
            raise ValueError("参考素材仅用于多参考生成。")
        if len(raw_references) > MAX_REFERENCE_IMAGES + MAX_REFERENCE_VIDEOS + MAX_REFERENCE_AUDIOS:
            raise ValueError("最多可用 9 张参考图片、16 段引导视频和 4 条外部音频。")
        references = [self.resolve_upload(file_id, "参考素材", ALLOWED_EXTENSIONS)
                      for file_id in raw_references]
        source_audio = data.get("source_audio")
        forced_audio = None
        if source_audio not in (None, ""):
            audio_path = self.resolve_upload(source_audio, "外部音频", AUDIO_EXTENSIONS)
            forced_audio = audio_path.as_posix()
            if audio_path not in references:
                references.append(audio_path)
        image_count = sum(path.suffix in IMAGE_EXTENSIONS for path in references)
        video_count = sum(path.suffix in VIDEO_EXTENSIONS for path in references)
        if source is not None and mode == "references":
            video_count += 1
        if mode == "references" and not (image_count or video_count):
            raise ValueError("多参考生成至少需要一张参考图或一段引导视频。仅用音频时请选择文生视频。")
        if image_count > MAX_REFERENCE_IMAGES:
            raise ValueError("最多可用 9 张参考图片。")
        if video_count > MAX_REFERENCE_VIDEOS:
            raise ValueError("每次生成最多可使用 16 段引导视频。")
        audio_count = sum(path.suffix in AUDIO_EXTENSIONS for path in references)
        if audio_count > MAX_REFERENCE_AUDIOS:
            raise ValueError("每次生成最多可使用 4 条外部音频。")
        audio = data.get("audio", "generate")
        if audio not in ("generate", "forced", "none"):
            raise ValueError("音频模式无效，请选择生成、沿用输入音轨或静音。")
        if audio == "forced" and not audio_count:
            if video_count > 1:
                raise ValueError("使用多段引导视频时，沿用输入音轨需要上传一条外部音频。")
            if video_count == 0:
                raise ValueError("沿用输入音轨需要上传外部音频或带音轨的引导视频。")
        spark = data.get("spark", True)
        if not isinstance(spark, bool):
            raise ValueError("Spark 开关参数无效。")
        quality = data.get("quality", "default")
        if not isinstance(quality, str) or quality not in QUALITY_CHOICES:
            raise ValueError(
                "quality 须为 default（Pika 6 步）、high（Pika 8 步）、anyflow（AnyFlow 官方预设）、base（原版 H3 32 步），"
                f"或社区档位名 {'、'.join(COMMUNITY_PROFILES)}。"
            )
        inference_options = read_inference_options(data, mode, quality)
        profile = inference_options.get("inference", inference_profile_for_quality(quality))
        # 生成前先核对依赖：缺东西当场说清楚，不让用户排到队尾才发现白等。
        blockers = preflight.blockers_for(mode, profile, inference_options.get("checkpoint", "auto"))
        if blockers:
            primary = next((item for item in blockers if item["level"] == "error"), blockers[0])
            LOG.warn("提交被依赖检查拦下", mode=mode, profile=profile,
                     blockers="; ".join(item["title"] for item in blockers))
            return 409, {
                "ok": False,
                "code": "missing_dependency",
                "error": f"{primary['title']}。{primary['detail']}。处理：{primary['fix']}",
                "blockers": blockers,
            }
        vram_budget = data.get("vram_budget", DEFAULT_VRAM_BUDGET)
        if not isinstance(vram_budget, str) or vram_budget not in ALLOWED_VRAM_BUDGETS:
            raise ValueError("显存预算须为 auto、6gb、8gb、12gb 或 16gb。")
        output_name = f"video_{job_id}.mp4" if video else f"h3_{secrets.token_hex(8)}.mp4"
        output_path = OUTPUT_DIR / output_name
        request_payload = {
            "prompt": prompt.strip(),
            "out": str(output_path),
            "size": f"{width}x{height}",
            "frames": frames,
            "seed": seed,
            "audio": audio,
        }
        preset = request_preset(mode, profile, inference_options, quality)
        if preset is not None:
            # 官方 preset 同时负责适配器、采样器、CFG、shift 和步数。
            # 这里不再把同一组参数重复写到 payload，避免 Tela 改用通用调度。
            request_payload["preset"] = preset
        if profile == "base" and not inference_options and quality == "base":
            request_payload["steps"] = PIKA_STEPS[quality]
        elif profile == "pika" and quality == "high" and not inference_options:
            request_payload["steps"] = PIKA_STEPS[quality]
        if first_frame not in (None, ""):
            request_payload["first_frame"] = self.resolve_upload(first_frame, "首帧", IMAGE_EXTENSIONS).as_posix()
        if last_frame not in (None, ""):
            request_payload["last_frame"] = self.resolve_upload(last_frame, "尾帧", IMAGE_EXTENSIONS).as_posix()
        if references:
            request_payload["refs"] = [
                f"{path.as_posix()}:0.92mp" if path.suffix in IMAGE_EXTENSIONS else path.as_posix()
                for path in references
            ]
        if source is not None and mode == "references":
            request_payload.setdefault("refs", []).append(source.request["payload"]["out"])

        manager = TELA_MANAGER
        if manager is None:
            raise RuntimeError("Tela 服务管理器尚未启动。")
        with JOBS_LOCK:
            job = JOBS.get(job_id, api=None, removed=True)
            if job is not None:
                if bool(job.video) == bool(video) and job.fingerprint == fingerprint:
                    status, response = 202, job.snapshot()
                else:
                    status, response = 409, {"ok": False, "error": "任务编号已用于另一组生成参数。"}
            else:
                if SHUTTING_DOWN:
                    status, response = 503, {"ok": False, "error": "Studio 正在重启。"}
                elif JOBS.pending() >= MAX_PENDING_JOBS:
                    status, response = 429, {"ok": False, "error": "生成队列已满，请稍后提交。"}
                elif source is not None and JOBS.get(source.job_id, api=True) is None:
                    status, response = 409, {"ok": False, "error": "源视频已删除。"}
                else:
                    request = {"mode": mode, "spark": spark, "vram_budget": vram_budget, "quality": quality,
                               "payload": request_payload, "source_id": source.job_id if source else None,
                               "owned_uploads": list(owned_uploads)}
                    if h3_v2_metadata:
                        request.update(h3_v2_metadata)
                    if inference_options:
                        request["inference_options"] = inference_options
                    if forced_audio and audio == "forced":
                        request["forced_audio"] = forced_audio
                    request["created_at"] = time.time() if not video else video["created_at"]
                    asset_paths = {path.name: path for path in references}
                    asset_paths.update(
                        (Path(request_payload[key]).name, Path(request_payload[key]))
                        for key in ("first_frame", "last_frame") if key in request_payload
                    )
                    names = data.get("asset_names")
                    saved_names = {
                        key: name[:200] for key, name in names.items()
                        if key in asset_paths and isinstance(name, str) and name
                    } if isinstance(names, dict) else {}
                    for name, path in asset_paths.items():
                        if name in saved_names or path.parent not in (UPLOAD_DIR, UPLOAD_DIR.resolve()):
                            continue
                        try:
                            metadata = json.loads(
                                path.with_name(path.name + ".meta.json").read_text(encoding="utf-8")
                            )
                            display_name = metadata.get("name") if isinstance(metadata, dict) else None
                        except (OSError, ValueError):
                            display_name = None
                        if isinstance(display_name, str) and display_name:
                            saved_names[name] = display_name[:200]
                    if saved_names:
                        request["asset_names"] = saved_names
                    if extension:
                        request["extension"] = extension
                    job = RenderJob(job_id, fingerprint, request, video)
                    JOBS.insert(job)
                    JOBS_LOCK.notify_all()
                    status, response = 202, job.snapshot()
        return status, response

    def send_media(self, filename: str, query: dict) -> None:
        if not SAFE_OUTPUT_PATTERN.fullmatch(filename):
            self.send_json(404, {"ok": False, "error": "找不到视频文件。"})
            return
        path = OUTPUT_DIR / filename
        self.connection.settimeout(30)
        try:
            if not path.is_file() or path.is_symlink():
                raise VideoAPIError(404, "视频已从临时目录清理。")
            if query.get("variant") == ["thumbnail"]:
                self.send_thumbnail(path)
                return
            media = VideoAPI(self, JOBS, JOBS_LOCK, UPLOAD_DIR, OUTPUT_DIR, cancel_job, lambda: ACTIVE_JOB)
            media.stream_video(path, self.command, filename if query.get("download") == ["1"] else None)
        except VideoAPIError as error:
            self.send_json(error.status, {"ok": False, "error": str(error)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def send_thumbnail(self, video: Path) -> None:
        cache = video.with_suffix(".webp")
        try:
            thumbnail = cache.read_bytes()
        except FileNotFoundError:
            if not PREVIEW_SLOTS.acquire(timeout=5):
                raise VideoAPIError(429, "缩略图生成繁忙，请稍后重试。")
            try:
                result = subprocess.run(ffmpeg_command() + [
                    "-v", "error", "-threads", "1", "-i", str(video), "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
                    "-an", "-frames:v", "1", "-c:v", "libwebp", "-f", "webp", "pipe:1",
                ], capture_output=True, timeout=15)
                if result.returncode or not result.stdout:
                    raise VideoAPIError(404, "无法读取视频缩略图。")
                thumbnail = result.stdout
                temporary = cache.with_suffix(f".{secrets.token_hex(6)}.tmp")
                try:
                    temporary.write_bytes(thumbnail)
                    temporary.replace(cache)
                except OSError as error:
                    print(f"[缩略图缓存失败] {video.name} · {error}", flush=True)
                finally:
                    temporary.unlink(missing_ok=True)
            except subprocess.TimeoutExpired as error:
                raise VideoAPIError(503, "生成缩略图超时。") from error
            finally:
                PREVIEW_SLOTS.release()
        self.send_response(200)
        self.send_header("Content-Type", "image/webp")
        self.send_header("Content-Length", str(len(thumbnail)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(thumbnail)


def rebind_data_root(root: Path) -> None:
    """运行目录不可用时切到备用目录，同步所有派生的路径。"""
    global DATA_ROOT, UPLOAD_DIR, OUTPUT_DIR, JOBS_PATH, JOBS_LOCK_PATH, API_KEY_PATH
    global TELA_LOG_PATH, STUDIO_LOG_PATH
    DATA_ROOT = root.resolve()
    UPLOAD_DIR = DATA_ROOT / "input"
    OUTPUT_DIR = DATA_ROOT / "output"
    JOBS_PATH = DATA_ROOT / "jobs.sqlite3"
    JOBS_LOCK_PATH = DATA_ROOT / "jobs.lock"
    API_KEY_PATH = DATA_ROOT / ".tela-video-api-key.json"
    if not os.environ.get("TELA_LOG_PATH"):
        TELA_LOG_PATH = DATA_ROOT / "logs" / "tela.log"
    if not os.environ.get("TELA_STUDIO_LOG"):
        STUDIO_LOG_PATH = DATA_ROOT / "logs" / "studio.log"
        applog.attach_file(STUDIO_LOG_PATH)
    LOG.warn("已切换运行目录", path=str(DATA_ROOT))


def open_jobs(path: Path):
    """打开任务库；失败时逐级降级，最终保证页面还有库可用。"""
    try:
        return VideoJobs(path)
    except Exception as error:  # noqa: BLE001 - 队列失败不该拦住页面
        LOG.exception("任务库打开失败，改用临时库", error, path=str(path))
    try:
        fallback = Path(tempfile.mkdtemp(prefix="tela-jobs-")) / "jobs.sqlite3"
        LOG.warn("任务库降级到临时目录", path=str(fallback))
        return VideoJobs(fallback)
    except Exception as error:  # noqa: BLE001
        LOG.exception("临时任务库仍不可用，改用内存库", error)
    return VideoJobs(":memory:")


def bind_server(host: str, port: int) -> tuple[ThreadingHTTPServer, int]:
    """端口被占时顺延，实在不行交给系统分配，保证页面能打开。"""
    for offset in range(10):
        candidate = port + offset
        try:
            return ThreadingHTTPServer((host, candidate), TelaPageHandler), candidate
        except OSError as error:
            LOG.warn("端口不可用，尝试下一个", port=candidate, error=str(error))
    server = ThreadingHTTPServer((host, 0), TelaPageHandler)
    LOG.warn("端口全部被占，交由系统分配", port=server.server_address[1])
    return server, server.server_address[1]


def main() -> None:
    global TELA_MANAGER, JOBS, SHUTTING_DOWN
    print(f"[页面服务] 日志文件：{STUDIO_LOG_PATH}", flush=True)
    LOG.info("Studio 启动", data_root=str(DATA_ROOT), code_root=str(ROOT))

    # 目录、密钥、队列、端口逐项兜底：任何一项坏掉都只降级，不退出。
    try:
        ensure_temp_paths()
    except Exception as error:  # noqa: BLE001
        LOG.exception("运行目录校验失败，改用临时目录继续", error, path=str(DATA_ROOT))
        rebind_data_root(Path(tempfile.mkdtemp(prefix="tela-h3-ui-")))
        try:
            ensure_temp_paths()
        except Exception as inner:  # noqa: BLE001
            LOG.exception("临时目录也没准备好，继续以只读方式提供页面", inner)
    try:
        initialize_api_key()
    except Exception as error:  # noqa: BLE001
        LOG.exception("API Key 初始化失败，沿用默认值", error)

    TELA_MANAGER = TelaProcessManager()
    host = os.environ.get("TELA_UI_HOST", "0.0.0.0")
    try:
        port = int(os.environ.get("TELA_UI_PORT", "7860"))
    except ValueError:
        LOG.warn("TELA_UI_PORT 不是数字，改用 7860")
        port = 7860
    server = None
    worker = None
    queue_lock = None
    queue = None

    def stop_on_signal(_signal, _frame):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, stop_on_signal)
    signal.signal(signal.SIGINT, stop_on_signal)
    try:
        server, port = bind_server(host, port)
        if os.name == "posix":
            import fcntl

            try:
                queue_lock = JOBS_LOCK_PATH.open("a")
                fcntl.flock(queue_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                LOG.warn("同一运行目录已有另一个 Studio 在跑，本实例仍会启动，但请避免同时使用",
                         path=str(JOBS_LOCK_PATH))
            except OSError as error:
                LOG.exception("任务锁不可用，跳过互斥保护", error, path=str(JOBS_LOCK_PATH))
        JOBS = queue = open_jobs(JOBS_PATH)
        try:
            for job in JOBS.restart():
                output = Path(job.request["payload"]["out"])
                for path in (output, output.with_suffix(".part.mp4"), output.with_suffix(".tail.png"),
                             output.with_suffix(".audio-refmod.safetensors")):
                    cleanup_job_file(job.job_id, path)
                for upload in job.owned_uploads:
                    cleanup_job_file(job.job_id, Path(upload))
        except Exception as error:  # noqa: BLE001 - 中断恢复失败不影响新任务
            LOG.exception("中断任务恢复失败，跳过清理", error)
        worker = threading.Thread(target=work_queue, name="tela-render", daemon=True)
        worker.start()
        start_preflight_check()
        print(f"[页面服务] http://{host}:{port}", flush=True)
        print(f"[页面服务] 输入与视频临时目录：{DATA_ROOT}", flush=True)
        print(f"[页面服务] Tela API：{TELA_URL}", flush=True)
        LOG.info("页面服务已监听", url=f"http://{host}:{port}")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[页面服务] 收到停止信号。", flush=True)
    except Exception as error:  # noqa: BLE001 - 兜底：记录后正常退出，不留半死进程
        LOG.exception("页面服务异常退出", error)
        raise
    finally:
        LOG.info("Studio 停止")
        if server is not None:
            try:
                server.server_close()
            except OSError:
                pass
        if worker is not None and JOBS is not None:
            with JOBS_LOCK:
                SHUTTING_DOWN = True
                if ACTIVE_JOB is not None:
                    try:
                        cancel_job(ACTIVE_JOB, restarting=True)
                    except (OSError, subprocess.SubprocessError) as error:
                        LOG.exception("停止当前任务失败", error, job=ACTIVE_JOB.job_id)
                JOBS_LOCK.notify_all()
            worker.join(timeout=30)
        if TELA_MANAGER is not None:
            with TELA_MANAGER.lock:
                TELA_MANAGER._stop()
        if queue is not None:
            try:
                queue.db.close()
            except Exception:  # noqa: BLE001
                pass
        if queue_lock is not None:
            try:
                queue_lock.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
