#!/usr/bin/env python3
"""启动前环境自检与失败归因。

边界：
- 只读探测，不下载、不安装、不写业务数据。
- 任何检查自身抛异常都降级成一条 warn，绝不让调用方失败。
- 结论只用于提示和"生成前拦截"，服务本身永远照常启动。
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import applog
from inference_profiles import (
    COMMUNITY_PROFILES,
    community_missing_by_profile,
    missing_community_files,
    profile_sampling,
    profile_steps_text,
)

LOG = applog.Log("preflight")

# 与 bootstrap.py 的 MODEL_FILES 保持一致：缺一个，对应模式必然失败。
MODEL_SPECS = (
    {
        "path": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "label": "FL2VA 主干",
        "roles": ("text", "image"),
    },
    {
        "path": "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "label": "Ref2VA 主干",
        "roles": ("references",),
    },
    {
        "path": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "label": "文本编码器",
        "roles": ("text", "image", "references"),
    },
    {
        "path": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "label": "视频 VAE（int8 解码）",
        "roles": ("text", "image", "references"),
    },
    {
        "path": "vae/minimax_h3_video_vae_fp16.safetensors",
        "label": "视频 VAE（fp16）",
        "roles": ("text", "image", "references"),
    },
    {
        "path": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "label": "音频 VAE",
        "roles": ("text", "image", "references"),
    },
    {
        "path": "loras/pika_h3_flex_fl2va_v1_bf16.safetensors",
        "label": "Pika LoRA（FL2VA）",
        "roles": ("text", "image"),
    },
    {
        "path": "loras/pika_h3_flex_ref2va_v1_bf16.safetensors",
        "label": "Pika LoRA（Ref2VA）",
        "roles": ("references",),
    },
)

# bootstrap.py 不下这两个文件，AnyFlow 档位只有在用户自行放置后可用。
OPTIONAL_MODEL_SPECS = (
    {"path": "loras/anyflow2_h3_t2va_33b_4step_bf16.safetensors", "label": "AnyFlow LoRA（T2VA）"},
    {"path": "loras/anyflow2_h3_ref2va_33b_4step_bf16.safetensors", "label": "AnyFlow LoRA（Ref2VA）"},
)

MODE_LABELS = {"text": "文生视频", "image": "图生视频", "references": "多参考生成"}
PROFILE_LABELS = {
    "default": f"皮卡文戏快速（{profile_sampling('pika')['steps']} 步）",
    "high": "Pika 8 步",
    "anyflow": f"AnyFlow 2.0（{profile_sampling('anyflow')['steps']} 步）",
    "base": f"原版 H3（{profile_sampling('base')['steps']} 步）",
    **{name: f"{spec['label']}（{profile_steps_text(name)} 步）" for name, spec in COMMUNITY_PROFILES.items()},
}

REQUIRED_VENDOR = (
    ("bootstrap/bootstrap.min.css", "页面基础样式"),
    ("bootstrap/bootstrap.bundle.min.js", "页面弹窗与下拉交互"),
    ("bootstrap-icons/bootstrap-icons.min.css", "图标样式"),
    ("bootstrap-icons/fonts/bootstrap-icons.woff2", "图标字体"),
)

BROKEN_SIZE_BYTES = 1024 * 1024
MIN_VRAM_GIB = 5.4
MIN_FREE_RUNTIME_GIB = 8.0

_lock = threading.Lock()
_last: dict | None = None


def _item(check_id: str, level: str, title: str, detail: str = "", fix: str = "") -> dict:
    return {"id": check_id, "level": level, "title": title, "detail": detail, "fix": fix}


def _guard(check_id: str, func, *args) -> list[dict]:
    """跑一项检查；检查自己出错时降级成 warn，绝不向上抛。"""
    try:
        return func(*args)
    except Exception as error:  # noqa: BLE001 - 自检失败不应影响服务
        LOG.exception(f"自检项 {check_id} 执行失败", error)
        return [_item(check_id, "warn", "这一项没能检查", f"自检本身出错：{type(error).__name__}: {error}",
                      "重新点“重新检查”；仍失败就查看 logs/studio.log")]


def _run(command: list[str], timeout: float = 6) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def _is_below(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def check_platform() -> list[dict]:
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"} and os.name == "posix":
        return [_item("arch", "ok", f"运行平台 {machine}")]
    return [_item(
        "arch", "error", f"运行平台不受支持（{machine}）",
        "Tela 只发布 Linux x86_64 版本，当前环境无法执行推理。",
        "换到 Linux x86_64 实例；页面本身仍可打开。",
    )]


def check_python() -> list[dict]:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info >= (3, 10):
        return [_item("python", "ok", f"Python {version}")]
    return [_item("python", "warn", f"Python {version} 偏低",
                  "运行脚本按 3.10+ 编写，旧版本可能在语法或标准库上缺能力。",
                  "升级到 Python 3.10 或更新版本。")]


def check_tela_binary(tela_bin: Path) -> list[dict]:
    candidate = tela_bin
    if not candidate.is_absolute():
        found = shutil.which(str(candidate))
        candidate = Path(found) if found else candidate
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return [_item("tela", "ok", "Tela 推理程序已就位", str(candidate))]
    return [_item(
        "tela", "error", "缺少 Tela 推理程序（tela）",
        f"找不到可执行的 Tela：{candidate}。生成时会在启动推理服务这一步失败。",
        "用 start.sh 启动会自动安装；手工部署时把 Tela 预编译包解压好，或设置 TELA_BIN 指向已解压的 tela。",
    )]


def _manifest_sizes(models_dir: Path) -> dict:
    try:
        data = json.loads((models_dir.parent / "models-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def check_models(models_dir: Path) -> tuple[list[dict], dict[str, list[str]]]:
    """返回检查项和每个模式缺失的文件名清单。"""
    manifests = _manifest_sizes(models_dir)
    ready, missing, broken = [], [], []
    for spec in MODEL_SPECS:
        path = models_dir / spec["path"]
        if not path.is_file():
            missing.append(spec)
            continue
        try:
            size = path.stat().st_size
        except OSError:
            broken.append({**spec, "reason": "无法读取文件大小"})
            continue
        expected = manifests.get(spec["path"])
        if size < BROKEN_SIZE_BYTES:
            broken.append({**spec, "reason": f"文件只有 {size} 字节，疑似未下载完整"})
        elif isinstance(expected, int) and expected > 0 and size != expected:
            broken.append({**spec, "reason": f"大小 {size:,} 字节与清单 {expected:,} 字节不一致"})
        else:
            ready.append(spec)

    partials = []
    try:
        for part in models_dir.rglob("*.part"):
            partials.append(str(part.relative_to(models_dir.parent)))
    except OSError:
        pass

    blocked: dict[str, list[str]] = {}
    for spec in (*missing, *broken):
        for role in spec["roles"]:
            blocked.setdefault(role, []).append(spec["label"])

    items: list[dict] = []
    if not missing and not broken:
        items.append(_item("models", "ok", f"{len(MODEL_SPECS)} 个模型权重齐全", str(models_dir)))
    else:
        detail_lines = [f"缺 {len(missing)} 个、异常 {len(broken)} 个（共需 {len(MODEL_SPECS)} 个）"]
        detail_lines.extend(f"{spec['label']}：未找到 {spec['path']}" for spec in missing)
        detail_lines.extend(f"{spec['label']}：{spec['reason']}" for spec in broken)
        if blocked:
            affected = "、".join(MODE_LABELS.get(role, role) for role in blocked)
            detail_lines.append(f"受影响功能：{affected}")
        items.append(_item(
            "models", "error", f"模型权重不完整（缺 {len(missing) + len(broken)} 项）",
            "；".join(detail_lines),
            "运行 start.sh 会自动补下缺失权重；也可手动把文件放进模型目录后点“重新检查”。",
        ))
    if partials:
        items.append(_item(
            "models_partial", "warn", "存在未完成下载的断点文件",
            "、".join(partials[:6]) + ("……" if len(partials) > 6 else ""),
            "删除这些 .part 文件后重新下载，否则启动器会拒绝覆盖。",
        ))
    return items, blocked


def check_optional_models(models_dir: Path) -> list[dict]:
    absent = [spec for spec in OPTIONAL_MODEL_SPECS if not (models_dir / spec["path"]).is_file()]
    if not absent:
        return [_item("models_anyflow", "ok", "AnyFlow 适配器齐全")]
    return [_item(
        "models_anyflow", "warn", "AnyFlow 加速档位缺少适配器",
        "、".join(f"{spec['label']}" for spec in absent) + " 不在自动下载清单内。",
        "不选 AnyFlow 档位即可正常生成；需要该档位时手动下载放进 loras/ 目录。",
    ) | {"silent": True}]


def check_community_models(models_dir: Path) -> list[dict]:
    absent = missing_community_files(models_dir)
    if not absent:
        return [_item("models_community", "ok", "社区武戏档位权重齐全")]
    labels = "、".join(dict.fromkeys(label for label, _ in absent))
    return [_item(
        "models_community", "warn", "社区武戏档位尚未准备权重",
        f"缺少 {labels}（共 {len(absent)} 个文件），这些文件不在自动下载清单内。",
        "不用社区武戏档位时无需处理；需要时按《武戏社区模型下载指南》下载，"
        "放进 models/ 下的 diffusion_models 或 loras 目录后点“重新检查”。",
    ) | {"silent": True, "profile_missing": community_missing_by_profile(models_dir)}]


def check_ffmpeg() -> list[dict]:
    explicit = os.environ.get("TELA_FFMPEG", "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return [_item("ffmpeg", "ok", "FFmpeg 可用", str(path))]
    found = shutil.which("ffmpeg")
    if found:
        return [_item("ffmpeg", "ok", "FFmpeg 可用", found)]
    return [_item(
        "ffmpeg", "warn", "缺少 FFmpeg",
        "上传视频或图片素材、生成缩略图会失败，纯文生视频不受影响。",
        "用 start.sh 启动会自动装好；或设置 TELA_FFMPEG 指向系统 ffmpeg。",
    )]


def check_gpu() -> list[dict]:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return [_item(
            "gpu", "error", "没有检测到 NVIDIA GPU",
            "nvidia-smi 不存在，推理无法在 CPU 上运行。",
            "给实例挂载 GPU；页面仍可打开，但生成一定失败。",
        )]
    probe = _run([executable, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    if probe is None or probe.returncode or not probe.stdout.strip():
        return [_item("gpu", "warn", "GPU 信息读取失败",
                      (probe.stderr or "nvidia-smi 没有输出").strip()[:200],
                      "稍后点“重新检查”；持续失败说明驱动或显卡挂载异常。")]
    first = probe.stdout.splitlines()[0].split(",")
    if len(first) < 3:
        return [_item("gpu", "warn", "GPU 信息不完整", probe.stdout.strip()[:200], "检查驱动安装。")]
    name, total_mib, driver = first[0].strip(), float(first[1].strip() or 0), first[2].strip()
    items: list[dict] = []
    if total_mib / 1024 < MIN_VRAM_GIB:
        items.append(_item(
            "vram", "error", f"显存不足：{name} {total_mib / 1024:.1f} GiB",
            "低于 Tela 低显存模式要求的 6GB 级显卡范围。",
            "换 6GB 以上显存的显卡；或降低画幅与帧数后重试。",
        ))
    else:
        items.append(_item("gpu", "ok", f"{name} · {total_mib / 1024:.1f} GiB · 驱动 {driver}"))
    full = _run([executable])
    if full is not None and full.stdout:
        match = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", full.stdout)
        if match:
            version = match.group(1)
            if tuple(int(part) for part in version.split(".")) < (12, 8):
                items.append(_item(
                    "cuda", "warn", f"CUDA {version} 偏低",
                    "发布的 Tela 包按 CUDA 12.8+ 构建，驱动过旧可能出现运行库报错。",
                    "升级 NVIDIA 驱动到支持 CUDA 12.8 的版本。",
                ))
            else:
                items.append(_item("cuda", "ok", f"CUDA {version}"))
    return items


def check_storage(data_root: Path, models_missing: bool) -> list[dict]:
    items: list[dict] = []
    writable = True
    try:
        data_root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_root, prefix=".probe-", suffix=".tmp", delete=True):
            pass
    except OSError as error:
        writable = False
        items.append(_item("data_root", "error", "运行目录不可写",
                           f"{data_root}：{error}",
                           "换一个可写目录，用 TELA_DATA_ROOT 指定后重启。"))
    if writable:
        items.append(_item("data_root", "ok", "运行目录可写", str(data_root)))
    try:
        free_gib = shutil.disk_usage(data_root).free / (1024 ** 3)
    except OSError:
        return items
    if free_gib < MIN_FREE_RUNTIME_GIB:
        items.append(_item("disk", "error", f"磁盘剩余空间不足（{free_gib:.1f} GiB）",
                           "低于运行所需的 8 GiB，生成中途可能写不出成片。",
                           "清理临时目录或换更大磁盘。"))
    elif models_missing and free_gib < 90:
        items.append(_item("disk", "warn", f"磁盘剩余 {free_gib:.1f} GiB",
                           "补齐全部权重还需要约 90 GiB。",
                           "确认磁盘够大再下载，否则会下到一半失败。"))
    else:
        items.append(_item("disk", "ok", f"磁盘剩余 {free_gib:.1f} GiB"))
    return items


def check_vendor(code_root: Path) -> list[dict]:
    missing = [
        f"{relative}（{label}）"
        for relative, label in REQUIRED_VENDOR
        if not (code_root / "vendor" / relative).is_file()
    ]
    if not missing:
        return [_item("vendor", "ok", "页面静态资源齐全")]
    return [_item(
        "vendor", "warn", "页面静态资源缺失",
        "、".join(missing) + " 缺失，页面样式或图标会显示异常。",
        "从安装包重新解压 vendor 目录，注意保持相对路径。",
    )]


def run_checks(data_root: Path, code_root: Path, tela_bin: Path) -> dict:
    """跑完整自检并记下最新结论。永远返回结构，不抛异常。"""
    started = time.monotonic()
    models_dir = Path(os.environ.get("TELA_MODELS") or (data_root / "models"))
    items: list[dict] = []
    items += _guard("platform", check_platform)
    items += _guard("python", check_python)
    items += _guard("tela", check_tela_binary, Path(tela_bin))
    models_items, blocked = [], {}
    try:
        models_items, blocked = check_models(models_dir)
    except Exception as error:  # noqa: BLE001
        LOG.exception("模型权重检查失败", error)
        models_items = [_guard("models", lambda: [_item("models", "warn", "模型权重未能检查",
                                                        f"{error}", "查看 logs/studio.log")])[0]]
    items += models_items
    items += _guard("models_anyflow", check_optional_models, models_dir)
    items += _guard("models_community", check_community_models, models_dir)
    items += _guard("ffmpeg", check_ffmpeg)
    items += _guard("gpu", check_gpu)
    items += _guard("storage", check_storage, data_root, bool(blocked))
    items += _guard("vendor", check_vendor, code_root)

    levels = {item["level"] for item in items}
    tela_ok = any(item["id"] == "tela" and item["level"] == "ok" for item in items)
    gpu_ok = any(item["id"] == "gpu" and item["level"] == "ok" for item in items)

    usable = [
        mode for mode in MODE_LABELS
        if tela_ok and gpu_ok and not blocked.get(mode)
    ]
    unusable = {
        mode: {
            "reason": "缺少 " + "、".join(reasons) if reasons else "运行环境未就绪",
            "fix": "补齐模型权重后重试；运行 start.sh 会自动下载缺失文件。",
        }
        for mode, reasons in blocked.items()
    }
    if not tela_ok:
        for mode in MODE_LABELS:
            unusable.setdefault(mode, {
                "reason": "缺少 Tela 推理程序",
                "fix": "用 start.sh 启动会自动安装 Tela。",
            })
    if not gpu_ok:
        for mode in MODE_LABELS:
            unusable.setdefault(mode, {
                "reason": "GPU 不可用",
                "fix": "给实例挂载 NVIDIA GPU 后重启。",
            })

    items.sort(key=lambda item: {"error": 0, "warn": 1, "ok": 2}[item["level"]])
    counts = {level: sum(1 for item in items if item["level"] == level) for level in ("error", "warn", "ok")}
    result = {
        "checked_at": time.time(),
        "checked_at_text": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration_ms": int((time.monotonic() - started) * 1000),
        "counts": counts,
        "items": items,
        "usable_modes": usable,
        "unusable": unusable,
        "render_ready": bool(usable),
        "models_dir": str(models_dir),
        "fail_open": False,
    }
    global _last
    with _lock:
        _last = result
    LOG.info("自检完成", errors=counts["error"], warns=counts["warn"], ok=counts["ok"],
             usable=",".join(usable) or "none", ms=result["duration_ms"])
    return result


def snapshot() -> dict:
    with _lock:
        cached = _last
    if cached is not None:
        return cached
    return {
        "checked_at": None,
        "checked_at_text": "",
        "counts": {"error": 0, "warn": 0, "ok": 0},
        "items": [],
        "usable_modes": [],
        "unusable": {},
        "render_ready": False,
        "fail_open": True,
    }


def blockers_for(mode: str, profile: str = "default", checkpoint: str = "auto") -> list[dict]:
    """生成前的拦截依据。自检未跑过时放行，避免误拦。"""
    data = snapshot()
    if data.get("fail_open"):
        return []
    if mode in data.get("usable_modes", []):
        if profile == "anyflow":
            return _anyflow_blockers()
        if profile in COMMUNITY_PROFILES:
            return _community_blockers(profile, mode, checkpoint)
        return []
    unusable = data.get("unusable", {}).get(mode)
    if unusable:
        return [{
            "id": f"mode_{mode}",
            "level": "error",
            "title": f"{MODE_LABELS.get(mode, mode)}当前不可用",
            "detail": unusable.get("reason", ""),
            "fix": unusable.get("fix", ""),
        }]
    return []


def _anyflow_blockers() -> list[dict]:
    models_dir = snapshot().get("models_dir")
    if not models_dir or not Path(models_dir).is_dir():
        return []
    directory = Path(models_dir)
    absent = [spec["label"] for spec in OPTIONAL_MODEL_SPECS if not (directory / spec["path"]).is_file()]
    if not absent:
        return []
    return [{
        "id": "anyflow_lora",
        "level": "warn",
        "title": "AnyFlow 档位缺少适配器",
        "detail": "缺少 " + "、".join(absent) + "，该档位会在推理时失败。",
        "fix": "改用皮卡文戏快速或原版 H3 档位；或把 AnyFlow LoRA 放进 loras/ 目录。",
    }]


def _community_blockers(profile: str, mode: str, checkpoint: str = "auto") -> list[dict]:
    models_dir = snapshot().get("models_dir")
    if not models_dir or not Path(models_dir).is_dir():
        return []
    model_mode = {"fl2va": "image", "ref2va": "references"}.get(checkpoint, mode)
    absent = missing_community_files(Path(models_dir), profile, model_mode)
    if not absent:
        return []
    label = COMMUNITY_PROFILES[profile]["label"]
    labels = "、".join(dict.fromkeys(item[0] for item in absent))
    return [{
        "id": f"{profile}_models",
        "level": "warn",
        "title": f"{label}缺少社区权重",
        "detail": f"缺少 {labels}，该档位会在推理时失败。",
        "fix": "改用文戏快速档或原版 H3；或按《武戏社区模型下载指南》下载对应文件，"
               "放进 models/ 下的 diffusion_models 或 loras 目录后点“重新检查”。",
    }]


# 常见失败与对应的人话说明。命中第一条即返回。
_FAILURE_PATTERNS = (
    (
        ("cuda out of memory", "out of memory", "cublas_status_alloc_failed", "内存不足"),
        "显存不足，模型没能装下。",
        "把显存预算调低一档、降低画幅或帧数后重试；也可以先点“释放显存”再生成。",
    ),
    (
        ("no such file or directory", "not found", "cannot find", "failed to load"),
        "权重或模型文件没找到。",
        "确认模型权重齐全（顶部提示条会列出缺的文件），补齐后再试。",
    ),
    (
        ("ffmpeg", "libwebp", "encoder not found"),
        "FFmpeg 处理失败。",
        "确认服务器上是完整版 FFmpeg，或设置 TELA_FFMPEG 指向可执行文件。",
    ),
    (
        ("connection refused", "failed to connect", "health"),
        "推理服务没能启动。",
        "查看 logs/tela.log 末尾几十行；常见原因是 Tela 缺运行库或端口被占。",
    ),
    (
        ("glibc", "libc.so", "version `glibc_"),
        "Tela 需要的运行库版本比服务器新。",
        "换 glibc 2.35 以上的镜像，或改用匹配的 Tela 发布包。",
    ),
    (
        ("cuda driver", "driver version", "cuda error", "no cuda-capable device"),
        "CUDA 驱动与推理包不匹配。",
        "升级 NVIDIA 驱动到支持 CUDA 12.8 的版本，确认实例确实挂了 GPU。",
    ),
    (
        ("timeout", "timed out", "超时"),
        "推理超时。",
        "缩短时长或降低分辨率后重试；若反复超时，检查显存是否被别的进程占用。",
    ),
)


def explain_failure(text: str) -> str | None:
    """把底层报错翻成一句人话加一句建议；没命中就返回 None，保留原文。"""
    if not text:
        return None
    lowered = text.lower()
    for patterns, summary, advice in _FAILURE_PATTERNS:
        if any(pattern in lowered for pattern in patterns):
            return f"{summary}\n{advice}"
    return None
