"""OpenAI Videos 与 MiniMax H3 V2 视频接口，共用 Studio 推理队列。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryFile
from urllib.parse import parse_qs, urljoin, urlsplit

from video_jobs import FINISHED_JOB_STATES


MODEL_BY_MODE = {"text": "minimax-h3-t2v", "image": "minimax-h3-i2v", "references": "minimax-h3-r2v"}
MODEL_MODES = {model: mode for mode, model in MODEL_BY_MODE.items()}
# 海螺 V2 官方模型：分辨率与最小时长逐个模型声明，不能拿一套标准套所有模型。
H3_V2_MODELS = {
    "MiniMax-H3": {"resolutions": ("480P", "768P", "2K"), "min_duration": 4, "reference_needs_ratio": False},
    "MiniMax-H3-Highspeed": {"resolutions": ("480P", "768P"), "min_duration": 4, "reference_needs_ratio": False},
    "MiniMax-H3-Lite": {"resolutions": ("480P", "768P"), "min_duration": 4, "reference_needs_ratio": True},
    "MiniMax-H3-Max": {"resolutions": ("480P", "768P"), "min_duration": 5, "reference_needs_ratio": False},
}
DEFAULT_SIZE = "864x480"
MIN_SECONDS, MAX_SECONDS, MAX_EXTENSION_SECONDS = 3, 15, 20
MAX_FRAME_PIXELS = 1920 * 1088
VIDEO_ID = re.compile(r"video_([0-9a-f]{32})")
MAX_REFERENCE = 20 * 1024 * 1024
MAX_IMAGE_URL = 20_971_520
API_KEY = os.environ.get("TELA_VIDEO_API_KEY", "")
API_KEY_LOCK = threading.RLock()
INGEST_SLOTS = threading.BoundedSemaphore(4)
PREVIEW_SLOTS = threading.BoundedSemaphore(2)
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
ASSET_SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES | AUDIO_SUFFIXES
DATA_MEDIA_SUFFIXES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/bmp": ".bmp",
    "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm",
    "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3", "audio/mp3": ".mp3",
    "audio/flac": ".flac", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
}
KEYFRAMES = {"input_reference": "first_frame", "last_frame": "last_frame"}
INFERENCE_OPTIONS = {
    "inference", "checkpoint", "steps", "sampler", "cfg", "shift", "knots", "lora_strength",
    "vae_video_enc", "vae_video_dec", "step_cache", "crf", "pix_fmt",
}
RENDER_OPTIONS = {"audio", "seed", "spark", "vram_budget", "source_audio", "quality"} | INFERENCE_OPTIONS
H3_EXTENSION_FIELDS = RENDER_OPTIONS | {"size"}
H3_RESOLUTION_HEIGHTS = {"480P": 480, "768P": 768, "2K": 1080}
H3_RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
# 海螺原生协议：官方状态名、分辨率档位、错误码与本地 H3 都不同名，这里做一层映射。
# 海螺 V1 原生协议：官方每个模型的模式、首尾帧、分辨率与时长都不同，逐项对齐 platform.minimax 文档。
HAILUO_NATIVE_MODELS = {
    # 01 系列固定 720P、6 秒：文生模型不收图片，图生模型只收首帧。
    "T2V-01-Director": {"modes": {"text"}, "last_frame": False, "multi_image": False,
                        "resolutions": ("720P",), "durations": (6,)},
    "T2V-01": {"modes": {"text"}, "last_frame": False, "multi_image": False,
               "resolutions": ("720P",), "durations": (6,)},
    "I2V-01-Director": {"modes": {"frame"}, "last_frame": False, "multi_image": False,
                        "resolutions": ("720P",), "durations": (6,)},
    "I2V-01-live": {"modes": {"frame"}, "last_frame": False, "multi_image": False,
                    "resolutions": ("720P",), "durations": (6,)},
    "I2V-01": {"modes": {"frame"}, "last_frame": False, "multi_image": False,
               "resolutions": ("720P",), "durations": (6,)},
    # S2V-01 只接受主体参考（subject_reference），不收普通首帧。
    "S2V-01": {"modes": {"subject"}, "last_frame": False, "multi_image": True,
               "resolutions": ("720P",), "durations": (6,)},
    # 2.3 支持文生与首帧图生，没有尾帧；2.3-Fast 只支持首帧图生。
    "MiniMax-Hailuo-2.3": {"modes": {"text", "frame"}, "last_frame": False, "multi_image": False,
                           "resolutions": ("768P", "1080P"), "durations": (6, 10)},
    "MiniMax-Hailuo-2.3-Fast": {"modes": {"frame"}, "last_frame": False, "multi_image": False,
                                "resolutions": ("768P", "1080P"), "durations": (6, 10)},
    # 02 是唯一支持首尾帧的 V1 模型，也是唯一支持 512P 的模型（首尾帧时不可用 512P）。
    "MiniMax-Hailuo-02": {"modes": {"text", "frame"}, "last_frame": True, "multi_image": True,
                          "resolutions": ("512P", "768P", "1080P"), "durations": (6, 10)},
}
# 官方分辨率档位换算成本地可推理尺寸：宽度向上对齐 32 的倍数。
HAILUO_NATIVE_SIZES = {"512P": "864x480", "720P": "1280x704", "768P": "1376x768", "1080P": "1920x1088"}
# 查询响应的 video_width/video_height 按档位返回规范宽高：New API 以宽高字符串包含的
# 分辨率数字反推结算档位，本地 32 对齐后的 512P/1080P 会被反推成 720P。
HAILUO_NATIVE_VIDEO_SIZES = {"512P": (910, 512), "720P": (1280, 720), "768P": (1366, 768), "1080P": (1920, 1080)}
HAILUO_NATIVE_PATHS = {
    "/v1/video_generation", "/v1/query/video_generation", "/v1/files/retrieve", "/v1/files/upload",
}
HAILUO_NATIVE_STATUS = {
    "queued": "Queueing", "loading": "Preparing", "generating": "Processing",
    "cancelling": "Processing", "completed": "Success", "failed": "Fail", "cancelled": "Fail",
}
HAILUO_NATIVE_ERROR_CODES = {
    400: 2013, 401: 1004, 403: 1004, 404: 2013, 409: 2013,
    413: 2013, 415: 2013, 429: 1002, 500: 1000, 503: 1000,
}


def get_api_key():
    with API_KEY_LOCK:
        return API_KEY


def set_api_key(value):
    global API_KEY
    with API_KEY_LOCK:
        API_KEY = value


class VideoAPIError(Exception):
    def __init__(self, status, message, code="invalid_request", param=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.param = param


def video_resource(job):
    status, progress = {
        "queued": ("queued", 0), "loading": ("in_progress", 5),
        "generating": ("in_progress", 10), "cancelling": ("in_progress", 10),
        "completed": ("completed", 100), "failed": ("failed", 0), "cancelled": ("failed", 0),
    }[job.state]
    error = None
    if status == "failed":
        code = job.error_code or "generation_failed"
        message = {
            "cancelled": "生成任务已取消。",
            "server_restarted": "Studio 在任务执行期间重启。",
            "cancel_failed": "无法停止推理进程，请检查 Studio 日志。",
        }.get(code, "视频生成失败，请使用视频 ID 查询 Studio 日志。")
        error = {"code": code, "message": message}
    return {
        "id": f"video_{job.job_id}", "object": "video", "status": status, "progress": progress,
        "completed_at": job.completed_at if status == "completed" else None,
        "expires_at": None, "error": error, **job.video, "model": MODEL_BY_MODE[job.request["mode"]],
    }


def clip_seconds(value, maximum):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,2}", value):
        value = int(value)
    if type(value) is not int or not MIN_SECONDS <= value <= maximum:
        raise VideoAPIError(400, f"seconds 须为 {MIN_SECONDS}–{maximum} 之间的整数。", param="seconds")
    return value


def clip_size(size):
    match = re.fullmatch(r"([1-9][0-9]{0,5})x([1-9][0-9]{0,5})", size) if isinstance(size, str) else None
    if not match or any(int(side) % 2 for side in match.groups()):
        raise VideoAPIError(400, "size 须为 宽x高，宽高均为正偶数。", param="size")
    width, height = ((int(side) + 31) // 32 * 32 for side in match.groups())
    if width * height > MAX_FRAME_PIXELS:
        raise VideoAPIError(400, f"尺寸按 32 对齐后须在 {MAX_FRAME_PIXELS:,} 像素以内。", param="size")
    return width, height


def h3_resolution_size(resolution, ratio):
    if resolution not in H3_RESOLUTION_HEIGHTS:
        raise VideoAPIError(400, "resolution 须为 480P、768P 或 2K。", param="resolution")
    if ratio not in H3_RATIOS:
        raise VideoAPIError(400, "ratio 须为 21:9、16:9、4:3、1:1、3:4 或 9:16。", param="ratio")
    width_ratio, height_ratio = (int(value) for value in ratio.split(":"))
    height = H3_RESOLUTION_HEIGHTS[resolution]
    # 宽度向上对齐到 32 的倍数：避免 round 出奇数被 clip_size 拒收（如 768P+16:9 的 1365），并与渲染分块规则一致
    width = (round(height * width_ratio / height_ratio) + 31) // 32 * 32
    return f"{width}x{height}"


def upload_id(value):
    return value.removeprefix("file-") if isinstance(value, str) else value


def video_suffix(filename, content):
    suffix = Path(filename).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise VideoAPIError(400, "请上传 MP4、MOV、MKV、WebM 或 AVI。", param="video")
    if not (content[4:8] == b"ftyp" or content.startswith(b"\x1a\x45\xdf\xa3")
            or (content.startswith(b"RIFF") and content[8:12] == b"AVI ")):
        raise VideoAPIError(400, "无法识别上传的视频容器。", "invalid_video", "video")
    return suffix


def ffmpeg_command():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise VideoAPIError(503, "服务器缺少 FFmpeg，请先完成 Studio 运行环境安装。", "ffmpeg_missing")
    return [executable, "-nostdin", "-protocol_whitelist", "file,pipe"]


def run_ffmpeg(args, lock, job, timeout=180):
    # stderr 落入临时文件，避免子进程写满管道，又能在失败时记录原因。
    with TemporaryFile() as errors:
        with lock:
            job.check_cancellation()
            process = subprocess.Popen(ffmpeg_command() + ["-v", "error", *args],
                                       stdout=subprocess.DEVNULL, stderr=errors)
        try:
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                with lock:
                    job.check_cancellation()
                if time.monotonic() >= deadline:
                    raise RuntimeError("视频处理超时。")
                time.sleep(0.2)
            if process.returncode:
                errors.seek(max(0, errors.tell() - 2048))
                detail = errors.read().decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"FFmpeg 退出码 {process.returncode}：{detail}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def inspect_clip(path):
    # 部署包自带 FFmpeg，兼容未另外安装 ffprobe 的实例。
    try:
        result = subprocess.run(
            ffmpeg_command() + ["-hide_banner", "-i", str(path), "-t", "0",
                               "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
            capture_output=True, timeout=15, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired as error:
        raise VideoAPIError(400, "读取输入视频超时。", "invalid_video", "video") from error
    metadata = result.stderr.split("Output #", 1)[0]
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", metadata)
    geometry = re.search(r"Stream #0:.*?Video:.*?\b(\d{2,5})x(\d{2,5})\b", metadata)
    if result.returncode or not duration or not geometry:
        raise VideoAPIError(400, "无法读取输入视频的时长或尺寸。", "invalid_video", "video")
    hours, minutes, seconds = map(float, duration.groups())
    return (hours * 3600 + minutes * 60 + seconds, int(geometry[1]), int(geometry[2]),
            bool(re.search(r"Stream #0:.*?Audio:", metadata)))


def extension_keyframe(job, path, lock):
    run_ffmpeg(["-y", "-sseof", "-0.5", "-i", job.request["extension"]["source_path"],
                "-map", "0:v:0", "-t", "1", "-vf", "reverse", "-frames:v", "1",
                "-update", "1", str(path)], lock, job)


def normalize_video(job, path, lock):
    width, height = map(int, job.video["size"].split("x"))
    extension = job.request.get("extension")
    options = job.request.get("inference_options", {})
    pixel_format = options.get("pix_fmt", "yuv420p")
    temporary = path.with_suffix(".part.mp4")
    scale = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"
    args = ["-y", "-i", str(path)]
    if extension:
        # 统一两个片段的画幅、帧率与音频格式后拼接。缺失的音轨补静音。
        args = ["-y", "-i", extension["source_path"], "-protocol_whitelist", "file,pipe",
                "-i", str(path)]
        durations = (extension["source_seconds"], extension["seconds"])
        audio_tracks = (extension["source_audio"], inspect_clip(path)[3])
        filters = []
        for index, (seconds, has_audio) in enumerate(zip(durations, audio_tracks)):
            filters.append(f"[{index}:v]{scale},fps=24,format={pixel_format},trim=duration={seconds},"
                           f"setpts=PTS-STARTPTS[v{index}]")
            audio = (f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo,apad"
                     if has_audio else "anullsrc=r=48000:cl=stereo")
            filters.append(f"{audio},atrim=duration={seconds},asetpts=PTS-STARTPTS[a{index}]")
        filters.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
        args.extend(["-filter_complex_threads", "2", "-filter_complex", ";".join(filters),
                     "-map", "[v]", "-map", "[a]"])
    else:
        args.extend(["-map", "0:v:0", "-map", "0:a:0?", "-vf", scale])
    args.extend(["-t", job.video["seconds"], "-c:v", "libx264", "-pix_fmt", pixel_format,
                 "-preset", "fast", "-crf", str(options.get("crf", 18)), "-threads", "2",
                 "-c:a", "aac", "-movflags", "+faststart", str(temporary)])
    try:
        run_ffmpeg(args, lock, job)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def download_reference(url):
    """解析并固定公网 IP。每次跳转重新检查，TLS 仍验证原域名。"""
    deadline = time.monotonic() + 25
    for _ in range(4):
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            break
        port = 443 if parsed.scheme == "https" else 80
        if parsed.port not in (None, port):
            break
        try:
            addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
            addresses = [item[4][0] for item in addresses]
            if not addresses or any(not ipaddress.ip_address(ip).is_global
                                    or ipaddress.ip_address(ip).is_multicast for ip in addresses):
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            connection_class = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
            connection = connection_class(parsed.hostname, port, timeout=min(8, remaining))
            pinned_ip = addresses[0]
            connection._create_connection = lambda _address, timeout, source: socket.create_connection(
                (pinned_ip, port), timeout, source
            )
            try:
                path = parsed.path or "/"
                if parsed.query:
                    path += "?" + parsed.query
                connection.request("GET", path)
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        break
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    break
                buffer = bytearray()
                while time.monotonic() < deadline:
                    chunk = response.read1(min(65536, MAX_REFERENCE + 1 - len(buffer)))
                    if not chunk:
                        if response.length not in (0, None):
                            break
                        return bytes(buffer)
                    buffer.extend(chunk)
                    if len(buffer) > MAX_REFERENCE:
                        raise VideoAPIError(413, "参考素材超过 20 MiB。", param="input_reference")
                break
            finally:
                connection.close()
        except (OSError, ssl.SSLError, http.client.HTTPException, UnicodeError):
            break
    raise VideoAPIError(400, "无法读取公网参考素材。", "invalid_media_url", "input_reference")


def image_suffix(content):
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return ".webp"
    if content.startswith(b"BM"):
        return ".bmp"
    raise VideoAPIError(400, "参考图须为 PNG、JPEG、WebP 或 BMP。", "invalid_image", "input_reference")


class VideoAPI:
    def __init__(self, handler, jobs, lock, upload_dir, output_dir, cancel, active_job):
        self.handler = handler
        self.jobs = jobs
        self.lock = lock
        self.upload_dir = upload_dir
        self.output_dir = output_dir
        self.cancel = cancel
        self.active_job = active_job

    def send_error(self, status, message, code, param=None):
        if urlsplit(self.handler.path).path in HAILUO_NATIVE_PATHS:
            # 海螺原生协议把业务错误放进 base_resp，HTTP 固定 200，客户端按 status_code 判断。
            status_code = HAILUO_NATIVE_ERROR_CODES.get(status, 1000)
            self.handler.send_json(200, {"base_resp": {"status_code": status_code, "status_msg": message}})
            return
        if urlsplit(self.handler.path).path.startswith("/v2/"):
            error_type = {401: "authorized_error", 429: "rate_limit_error"}.get(status, "bad_request_error")
            if status >= 500:
                error_type = "server_error"
            self.handler.send_json(status, {"type": "error", "error": {
                "type": error_type, "message": message, "http_code": str(status),
                "code": code, "param": param,
            }})
            return
        error_type = {401: "authentication_error", 429: "rate_limit_error"}.get(status)
        if not error_type:
            error_type = "server_error" if status >= 500 else "invalid_request_error"
        self.handler.send_json(status, {"error": {
            "message": message, "type": error_type, "param": param, "code": code,
        }})

    def dispatch(self, method):
        parsed = urlsplit(self.handler.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        path = parsed.path
        # 海螺客户端拿到的下载链接不会带请求头，这条路径改用签名校验，其余 /v1 路径仍走 Bearer。
        if path == "/v1/files/content" and method in ("GET", "HEAD"):
            self.native_file_content(query, method)
            return
        api_key = get_api_key()
        if not api_key:
            raise VideoAPIError(503, "实例 API Key 尚未初始化。", "api_not_configured")
        auth = self.handler.headers.get("Authorization", "").split()
        if len(auth) != 2 or auth[0].lower() != "bearer" or not hmac.compare_digest(auth[1].encode(), api_key.encode()):
            raise VideoAPIError(401, "需要有效的 Bearer API Key。", "invalid_api_key")
        if path == "/v2/video_generation" and method == "POST":
            self.create_h3_v2()
        elif path == "/v2/video_generation":
            raise VideoAPIError(405, "此路径只支持 POST。", "method_not_allowed")
        elif path.startswith("/v2/query/video_generation/") and method == "GET":
            self.query_h3_v2(path.removeprefix("/v2/query/video_generation/"))
        elif path.startswith("/v2/query/video_generation/"):
            raise VideoAPIError(405, "此路径只支持 GET。", "method_not_allowed")
        elif path == "/v1/video_generation" and method == "POST":
            self.create_native()
        elif path == "/v1/video_generation":
            raise VideoAPIError(405, "此路径只支持 POST。", "method_not_allowed")
        elif path == "/v1/query/video_generation" and method == "GET":
            self.query_native(query)
        elif path == "/v1/query/video_generation":
            raise VideoAPIError(405, "此路径只支持 GET。", "method_not_allowed")
        elif path == "/v1/files/retrieve" and method == "GET":
            self.retrieve_native(query)
        elif path == "/v1/files/retrieve":
            raise VideoAPIError(405, "此路径只支持 GET。", "method_not_allowed")
        elif path == "/v1/models" and method == "GET":
            self.handler.send_json(200, {"object": "list", "data": [
                {"id": name, "object": "model", "created": 0, "owned_by": "tela-minimax-h3"}
                for name in MODEL_MODES
            ]})
        elif path == "/v1/files/upload" and method == "POST":
            self.upload_asset(minimax=True)
        elif path == "/v1/files" and method == "POST":
            self.upload_asset()
        elif path == "/v1/videos":
            if method == "GET":
                self.list_videos(query)
            elif method == "POST":
                self.create()
            else:
                raise VideoAPIError(405, "此路径支持 GET 和 POST。", "method_not_allowed")
        elif path == "/v1/videos/edits" and method == "POST":
            self.create(edit=True)
        elif path == "/v1/videos/extensions" and method == "POST":
            self.create(extend=True)
        elif path == "/v1/videos/characters" and method == "POST":
            raise VideoAPIError(501, "当前 Tela 后端未实现此能力。", "unsupported_operation")
        else:
            match = re.fullmatch(r"/v1/videos/(video_[0-9a-f]{32})(?:/(content|cancel|remix))?", path)
            if not match:
                raise VideoAPIError(404, "找不到请求的接口。", "not_found")
            video_id, action = match.groups()
            if action == "remix" and method == "POST":
                self.create(source_id=video_id)
            elif action == "content" and method in ("GET", "HEAD"):
                self.content(video_id, query, method)
            elif (action is None and method == "DELETE") or (action == "cancel" and method == "POST"):
                self.change(video_id, delete=action is None)
            elif action is None and method == "GET":
                with self.lock:
                    resource = video_resource(self.find(video_id))
                self.handler.send_json(200, resource)
            else:
                raise VideoAPIError(405, "此路径不支持该请求方法。", "method_not_allowed")

    def find(self, video_id, *, removed=False):
        match = VIDEO_ID.fullmatch(video_id) if isinstance(video_id, str) else None
        job = self.jobs.get(match[1], api=True, removed=removed) if match else None
        if not job:
            raise VideoAPIError(404, "找不到该视频任务。", "video_not_found", "video_id")
        return job

    def h3_v2_media_url(self, item, kind):
        key = f"{kind}_url"
        value = item.get(key)
        if isinstance(value, dict) and set(value) == {"url"}:
            value = value["url"]
        if not isinstance(value, str) or not value:
            raise VideoAPIError(400, f"{key} 须包含素材 URL。", param=key)
        return value

    def h3_v2_materialize(self, url, kind, owned_uploads):
        suffixes = {"image": IMAGE_SUFFIXES, "video": VIDEO_SUFFIXES, "audio": AUDIO_SUFFIXES}[kind]
        label = {"image": "参考图", "video": "参考视频", "audio": "参考音频"}[kind]
        if url.startswith("mm_file://"):
            file_id = upload_id(url.removeprefix("mm_file://"))
            self.handler.resolve_upload(file_id, label, suffixes)
            return file_id
        if url.startswith("data:"):
            header, separator, encoded = url.partition(",")
            mime = header[5:].split(";", 1)[0].lower()
            if not separator or not header.endswith(";base64") or not mime.startswith(kind + "/"):
                raise VideoAPIError(400, f"{label} data URL 格式无效。", "invalid_media", f"{kind}_url")
            suffix = DATA_MEDIA_SUFFIXES.get(mime)
            if suffix is None:
                raise VideoAPIError(400, f"{label} 格式不受支持。", "invalid_media", f"{kind}_url")
            try:
                content = base64.b64decode(encoded, validate=True)
            except binascii.Error as error:
                raise VideoAPIError(400, f"{label} Base64 格式无效。", "invalid_media", f"{kind}_url") from error
        else:
            if len(url) > 8192:
                raise VideoAPIError(400, f"{label} URL 过长。", "invalid_media", f"{kind}_url")
            content = download_reference(url)
            suffix = Path(urlsplit(url).path).suffix.lower()
        if not 0 < len(content) <= MAX_REFERENCE:
            raise VideoAPIError(413, f"{label} 为空或超过 20 MiB。", "reference_too_large", f"{kind}_url")
        if kind == "image":
            suffix = image_suffix(content)
        elif kind == "video":
            suffix = video_suffix("reference" + suffix, content)
        elif suffix not in suffixes:
            raise VideoAPIError(400, "参考音频须为 WAV、MP3、FLAC、OGG 或 M4A。", "invalid_audio", f"{kind}_url")
        file_id, path = self.store_upload(content, suffix, f"参考{kind}")
        owned_uploads.append(str(path))
        return file_id

    def create_h3_v2(self):
        """海螺 V2 原生视频生成：按官方 content 规则解析多模态素材，再转成本地 H3 任务。"""
        if self.handler.headers.get_content_type() != "application/json":
            raise VideoAPIError(415, "H3 V2 创建接口仅接受 application/json。", "unsupported_media_type")
        data, files = self.body()
        if files:
            raise VideoAPIError(400, "H3 V2 素材请通过 mm_file:// 文件 ID 或素材 URL 引用。")
        allowed = {
            "model", "content", "resolution", "duration", "ratio", "generate_audio",
            "aigc_watermark", "response_format", "callback_url", "extensions", "extra",
        }
        unknown = data.keys() - allowed
        if unknown:
            field = min(unknown)
            raise VideoAPIError(400, f"不支持字段 {field}。", param=field)
        model = data.get("model")
        official = H3_V2_MODELS.get(model) if isinstance(model, str) else None
        if official is None and not (isinstance(model, str) and model in MODEL_MODES):
            raise VideoAPIError(400, "model 须为 MiniMax-H3 系列模型。", param="model")
        extensions = data.get("extensions", {})
        if not isinstance(extensions, dict):
            raise VideoAPIError(400, "extensions 须为对象。", param="extensions")
        unknown_extensions = extensions.keys() - H3_EXTENSION_FIELDS
        if unknown_extensions:
            field = min(unknown_extensions)
            raise VideoAPIError(400, f"不支持 H3 Studio 扩展字段 {field}。", param=f"extensions.{field}")
        content = data.get("content")
        if not isinstance(content, list) or not content:
            raise VideoAPIError(400, "content 须为非空的多模态输入数组。", param="content")
        text_items = [item.get("text") for item in content
                      if isinstance(item, dict) and item.get("type") == "text"]
        if len(text_items) != 1 or not isinstance(text_items[0], str) or not text_items[0].strip():
            raise VideoAPIError(400, "content 须包含一个非空 text 项。", param="content")
        prompt = text_items[0]
        all_images, bare_images, reference_items, frame_items = [], [], [], {}
        for item in content:
            if not isinstance(item, dict) or item.get("type") == "text":
                continue
            kind = {"image_url": "image", "video_url": "video", "audio_url": "audio"}.get(item.get("type"))
            if kind is None:
                raise VideoAPIError(400, "content 含有不支持的素材类型。", param="content")
            role = item.get("role")
            if kind == "image":
                all_images.append(item)
            if role is None and kind == "image":
                bare_images.append(item)
            elif role in ("first_frame", "last_frame") and kind == "image":
                if role in frame_items:
                    raise VideoAPIError(400, "首帧和尾帧各最多一张。", param="content")
                frame_items[role] = item
            elif role == "reference_image" and kind == "image":
                reference_items.append((kind, item))
            elif role == "reference_video" and kind == "video":
                reference_items.append((kind, item))
            elif role == "reference_audio" and kind == "audio":
                reference_items.append((kind, item))
            else:
                raise VideoAPIError(400, f"素材 role 与类型不匹配：{role or '未设置'}。", param="content")
        if frame_items and reference_items:
            raise VideoAPIError(400, "首尾帧与多模态参考素材不能混用。", param="content")
        if not reference_items and len(all_images) > 2:
            # 首尾帧最多两张图：多出来的图片自动改走全能参考，不再直接拒绝多图请求。
            reference_items = [("image", item) for item in all_images]
            frame_items, bare_images = {}, []
        if reference_items and bare_images:
            # 已有参考素材时，未标 role 的图片按参考图处理。
            reference_items = [("image", item) for item in bare_images] + reference_items
            bare_images = []
        if not reference_items:
            for item in bare_images:
                if "first_frame" not in frame_items:
                    frame_items["first_frame"] = item
                elif "last_frame" not in frame_items:
                    frame_items["last_frame"] = item
        mode = "references" if reference_items else "image" if frame_items else "text"
        if model in MODEL_MODES and MODEL_MODES[model] != mode:
            raise VideoAPIError(400, "所选模型与 content 素材组合不匹配。", param="content")
        if mode == "references":
            counts = {kind: sum(item_kind == kind for item_kind, _ in reference_items)
                      for kind in ("image", "video", "audio")}
            if not (counts["image"] or counts["video"]):
                raise VideoAPIError(400, "多参考生成至少需要一张图片或一段视频。", param="content")
            if counts["image"] > 9:
                raise VideoAPIError(400, "多参考生成最多支持 9 张参考图片。", param="content")
            if official is not None and "size" not in extensions:
                # 未显式指定 Studio 尺寸时按官方上限校验参考视频和参考音频。
                if counts["video"] > 3 or counts["audio"] > 3:
                    raise VideoAPIError(400, "MiniMax H3 V2 原生接口最多支持 3 段参考视频和 3 条参考音频。",
                                        param="content")
        resolution = data.get("resolution", "768P")
        if not isinstance(resolution, str):
            raise VideoAPIError(400, "resolution 须为字符串。", param="resolution")
        if official is not None:
            if resolution not in official["resolutions"]:
                raise VideoAPIError(400, f"{model} 支持的分辨率为 {'、'.join(official['resolutions'])}。",
                                    param="resolution")
        elif resolution not in H3_RESOLUTION_HEIGHTS:
            raise VideoAPIError(400, "resolution 须为 480P、768P 或 2K。", param="resolution")
        duration = data.get("duration")
        if type(duration) is not int:
            raise VideoAPIError(400, "duration 为必填整数。", param="duration")
        minimum_duration = official["min_duration"] if official is not None else MIN_SECONDS
        if not minimum_duration <= duration <= MAX_SECONDS:
            raise VideoAPIError(400, f"{model or '本地 H3'} 时长须为 {minimum_duration}–{MAX_SECONDS} 秒整数。",
                                param="duration")
        ratio = data.get("ratio")
        if ratio is not None and ratio != "adaptive" and ratio not in H3_RATIOS:
            raise VideoAPIError(400, "ratio 须为 adaptive 或受支持的宽高比。", param="ratio")
        if mode == "text":
            # 官方：文生视频必须给具体比例，adaptive 不适用于纯文本输入。
            if ratio is None or ratio == "adaptive":
                raise VideoAPIError(400, "文生视频必须指定具体 ratio，不能使用 adaptive。", param="ratio")
        elif mode == "image":
            # 官方：首尾帧的画幅由输入图片决定，ratio 恒为 adaptive，其他合法值会被忽略。
            ratio = "adaptive"
        else:
            ratio = ratio or "adaptive"
            if ratio == "adaptive" and official is not None and official["reference_needs_ratio"]:
                raise VideoAPIError(400, f"{model} 的多参考生成需要显式指定 ratio，不能使用 adaptive。",
                                    param="ratio")
        generate_audio = data.get("generate_audio", True)
        if not isinstance(generate_audio, bool):
            raise VideoAPIError(400, "generate_audio 须为布尔值。", param="generate_audio")
        if type(data.get("aigc_watermark", False)) is not bool:
            raise VideoAPIError(400, "aigc_watermark 须为布尔值。", param="aigc_watermark")
        if data.get("response_format", "task") not in ("task", "flat"):
            raise VideoAPIError(400, "response_format 须为 task 或 flat。", param="response_format")
        if data.get("callback_url"):
            raise VideoAPIError(400, "Studio 暂不支持 callback_url。", "unsupported_operation", "callback_url")
        extra = data.get("extra")
        if extra not in (None, {}):
            if not isinstance(extra, dict):
                raise VideoAPIError(400, "extra 须为对象。", param="extra")
            unknown_extra = extra.keys() - {"prompt_expansion_mode"}
            if unknown_extra:
                field = "extra." + min(unknown_extra)
                raise VideoAPIError(400, f"不支持字段 {field}。", param=field)
            expansion = extra.get("prompt_expansion_mode")
            if expansion is not None and expansion not in ("disabled", "balanced", "quality"):
                raise VideoAPIError(400, "extra.prompt_expansion_mode 须为 disabled、balanced 或 quality。",
                                    param="extra.prompt_expansion_mode")
            # 官方只有 Max 系列支持提示词扩写；Studio 本地引擎不做扩写，按合法值接受即可。
        source_audio = extensions.get("source_audio")
        if "source_audio" in extensions and (
            not isinstance(source_audio, str) or not source_audio.startswith("mm_file://")
        ):
            raise VideoAPIError(400, "extensions.source_audio 须为 mm_file:// 文件引用。", param="extensions.source_audio")
        ratio_for_size = "16:9" if ratio == "adaptive" else ratio
        size = extensions.get("size") or h3_resolution_size(resolution, ratio_for_size)
        clip_size(size)
        audio_mode = extensions.get("audio", "generate" if generate_audio else "none")
        if audio_mode not in ("generate", "forced", "none"):
            raise VideoAPIError(400, "extensions.audio 须为 generate、forced 或 none。", param="extensions.audio")
        internal = {
            "model": MODEL_BY_MODE[mode],
            "prompt": prompt,
            "size": size,
            "seconds": duration,
            "audio": audio_mode,
            "h3_model": model,
            "h3_resolution": resolution,
            "h3_ratio": ratio,
            "h3_response_format": data.get("response_format", "task"),
            "h3_input_image_count": len(all_images),
            "h3_input_seconds": 0,
        }
        for field, value in extensions.items():
            if field in RENDER_OPTIONS:
                if field == "seed" and isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
                    # 次元创作等调用脚本会把输入框里的种子按文本提交，这里转成整数再交给任务校验。
                    value = int(value)
                internal[field] = value
        internal["audio"] = audio_mode
        if audio_mode == "none":
            internal["audio"] = "none"
        elif audio_mode == "generate" and not generate_audio:
            internal["audio"] = "none"
        owned_uploads = []
        first_audio = None
        input_seconds = 0.0
        if mode == "image":
            for role, item in frame_items.items():
                url = self.h3_v2_media_url(item, "image")
                reference = {"file_id": upload_id(url.removeprefix("mm_file://"))} if url.startswith("mm_file://") else {"image_url": url}
                internal["input_reference" if role == "first_frame" else "last_frame"] = reference
        elif mode == "references":
            references = []
            try:
                for kind, item in reference_items:
                    url = self.h3_v2_media_url(item, kind)
                    file_id = self.h3_v2_materialize(url, kind, owned_uploads)
                    references.append(file_id)
                    if kind == "audio" and first_audio is None:
                        first_audio = file_id
                    elif kind == "video":
                        # 参考视频时长参与海螺的输入计费，读不到时按 0 处理。
                        input_seconds += self.reference_seconds(self.upload_dir / file_id)
            except Exception:
                for path in owned_uploads:
                    Path(path).unlink(missing_ok=True)
                raise
            internal["references"] = references
            internal["h3_input_seconds"] = round(input_seconds, 2)
        if source_audio is not None:
            internal["source_audio"] = upload_id(source_audio.removeprefix("mm_file://"))
        if audio_mode == "forced" and first_audio:
            internal["source_audio"] = first_audio
        try:
            self.create(data_override=internal, owned_uploads=owned_uploads, h3_v2=True)
        except Exception:
            for path in owned_uploads:
                Path(path).unlink(missing_ok=True)
            raise

    def query_h3_v2(self, task_id):
        match = re.fullmatch(r"(?:video_)?([0-9a-f]{32})", task_id)
        job = self.jobs.get(match[1], api=True) if match else None
        if not job or not job.video:
            raise VideoAPIError(404, "找不到该视频任务。", "video_not_found", "task_id")
        status = {
            "queued": "queued", "loading": "running", "generating": "running", "cancelling": "running",
            "completed": "succeeded", "failed": "failed", "cancelled": "cancelled",
        }[job.state]
        seconds = int(float(job.video["seconds"]))
        task = {
            "id": job.job_id,
            "model": job.request.get("h3_model", "MiniMax-H3"),
            "status": status,
            "created_at": job.video["created_at"],
            "updated_at": int(job.completed_at or job.started_at or job.video["created_at"]),
            "resolution": job.request.get("h3_resolution", "768P"),
            "duration": seconds,
            "ratio": job.request.get("h3_ratio", "adaptive"),
            "task_type": "generation",
            "modality": "video",
        }
        if status == "succeeded":
            # 海螺 V2 的成片地址必须可直接 GET（调用方通常不带鉴权头），所以给绝对签名地址。
            task["content"] = {"url": self.native_download_url(job.job_id)}
            task["usage"] = {
                "total_seconds": seconds,
                "output_seconds": seconds,
                "input_image_count": int(job.request.get("h3_input_image_count", 0)),
                "input_seconds": job.request.get("h3_input_seconds", 0),
            }
        elif status in ("failed", "cancelled"):
            task["error"] = {
                "code": job.error_code or "generation_failed",
                "message": job.error or ("视频生成任务已取消。" if status == "cancelled" else "视频生成失败。"),
            }
        if job.request.get("h3_response_format", "task") == "flat":
            self.handler.send_json(200, task)
        else:
            self.handler.send_json(200, {"task": task})

    def native_image_refs(self, value, field):
        """展开海螺图片字段：官方为单值，数组按多图请求处理，逐项校验。"""
        if value is None:
            return []
        if isinstance(value, dict):
            value = value.get("file_id") or value.get("image_file_id") or value.get("image") or value.get("url")
        if isinstance(value, list):
            refs = []
            for item in value:
                refs.extend(self.native_image_refs(item, field))
            return refs
        if not isinstance(value, str) or not value:
            raise VideoAPIError(400, f"{field} 须提供图片地址、Base64 或文件 ID。", param=field)
        return [value]

    def native_media_ref(self, value, field):
        """把单个海螺图片字段转成本地首尾帧引用，支持文件 ID、公网 URL、Base64 与 mm_file。"""
        if isinstance(value, dict):
            value = value.get("file_id") or value.get("image_file_id") or value.get("image") or value.get("url")
        if isinstance(value, list):
            value = value[0] if value else None
        if not isinstance(value, str) or not value:
            raise VideoAPIError(400, "素材须提供文件 ID 或图片地址。", param=field)
        if value.startswith(("http://", "https://", "data:")):
            return {"image_url": value}
        if value.startswith("mm_file://"):
            return {"file_id": upload_id(value.removeprefix("mm_file://"))}
        return {"file_id": value if value.startswith("file-") else f"file-{value}"}

    def native_local_image_id(self, value, owned_uploads):
        """把海螺图片引用落成本地素材文件 ID；公网地址与 Base64 会先下载保存。"""
        if value.startswith(("http://", "https://", "data:", "mm_file://")):
            return self.h3_v2_materialize(value, "image", owned_uploads)
        file_id = upload_id(value)
        self.handler.resolve_upload(file_id, "参考图", IMAGE_SUFFIXES)
        return file_id

    def reference_seconds(self, path):
        """尽力读取参考视频时长，供海螺 V2 的输入用量结算使用；读不到按 0 处理。"""
        try:
            return inspect_clip(path)[0]
        except Exception:
            return 0.0

    def native_reference_ids(self, subjects, owned_uploads):
        """把海螺 subject_reference 里的角色参考图转成本地多参考文件 ID。"""
        if subjects is None:
            return []
        if not isinstance(subjects, list) or not subjects:
            raise VideoAPIError(400, "subject_reference 须为非空数组。", param="subject_reference")
        if len(subjects) > 1:
            raise VideoAPIError(400, "subject_reference 目前只支持一个主体。", param="subject_reference")
        ids = []
        for item in subjects:
            if not isinstance(item, dict):
                raise VideoAPIError(400, "subject_reference 每项须为对象。", param="subject_reference")
            if item.get("type") not in (None, "character"):
                raise VideoAPIError(400, "subject_reference.type 仅支持 character。", param="subject_reference")
            images = item.get("image")
            if images is None:
                images = item.get("image_file_id") or item.get("file_id")
            if isinstance(images, str):
                images = [images]
            if not isinstance(images, list) or not images:
                raise VideoAPIError(400, "subject_reference 须提供 image 图片数组。", param="subject_reference")
            for value in images:
                if isinstance(value, dict):
                    value = value.get("url") or value.get("file_id")
                if not isinstance(value, str) or not value:
                    raise VideoAPIError(400, "subject_reference.image 须为图片地址或文件 ID。",
                                        param="subject_reference")
                ids.append(self.native_local_image_id(value, owned_uploads))
        return ids

    def create_native(self):
        """海螺 V1 原生视频生成：按模型能力表校验字段，再转成本地 H3 任务。"""
        if self.handler.headers.get_content_type() != "application/json":
            raise VideoAPIError(415, "海螺接口仅接受 application/json。", "unsupported_media_type")
        data, files = self.body()
        if files:
            raise VideoAPIError(400, "海螺接口请用 JSON 传图片地址或文件 ID。")
        allowed = {
            "model", "prompt", "prompt_optimizer", "fast_pretreatment", "first_frame_image",
            "last_frame_image", "subject_reference", "duration", "resolution", "callback_url",
            "aigc_watermark", "watermark_info",
        }
        unknown = data.keys() - allowed
        if unknown:
            field = min(unknown)
            raise VideoAPIError(400, f"不支持字段 {field}。", param=field)
        model = data.get("model")
        capability = HAILUO_NATIVE_MODELS.get(model) if isinstance(model, str) else None
        if capability is None:
            hint = "；H3 系列请改用 /v2/video_generation" if isinstance(model, str) and model.startswith("MiniMax-H3") else ""
            raise VideoAPIError(400, f"model 须为海螺视频模型：{'、'.join(HAILUO_NATIVE_MODELS)}{hint}。",
                                param="model")
        prompt = data.get("prompt")
        if prompt is not None and not isinstance(prompt, str):
            raise VideoAPIError(400, "prompt 须为字符串。", param="prompt")
        prompt = (prompt or "").strip()
        if len(prompt) > 2000:
            raise VideoAPIError(400, "prompt 最多 2000 个字符。", param="prompt")
        if data.get("callback_url"):
            raise VideoAPIError(400, "Studio 暂不支持 callback_url。", "unsupported_operation", "callback_url")
        for field in ("aigc_watermark", "prompt_optimizer", "fast_pretreatment"):
            if field in data and type(data[field]) is not bool:
                raise VideoAPIError(400, f"{field} 须为布尔值。", param=field)
        first_refs = self.native_image_refs(data.get("first_frame_image"), "first_frame_image")
        last_refs = self.native_image_refs(data.get("last_frame_image"), "last_frame_image")
        subjects = data.get("subject_reference")
        images = first_refs + last_refs
        if subjects and images:
            raise VideoAPIError(400, "首尾帧图片与 subject_reference 不能同时使用。", param="subject_reference")
        if subjects and "subject" not in capability["modes"]:
            raise VideoAPIError(400, f"{model} 不支持 subject_reference；角色参考请使用 S2V-01。",
                                param="subject_reference")
        if images and "frame" not in capability["modes"]:
            raise VideoAPIError(400, f"{model} 不接受首尾帧图片；图生请使用支持图生的模型。",
                                param="first_frame_image")
        if last_refs and not capability["last_frame"]:
            raise VideoAPIError(400, f"{model} 只支持首帧图片，尾帧请使用 MiniMax-Hailuo-02。",
                                param="last_frame_image")
        multiple = len(first_refs) > 1 or len(last_refs) > 1
        if images and (multiple or len(images) > 2) and not capability["multi_image"]:
            raise VideoAPIError(400, f"{model} 最多接收一张首帧和一张尾帧；多图请使用 MiniMax-Hailuo-02。",
                                param="first_frame_image")
        mode = "frame" if images else "subject" if subjects else "text"
        # 图片多于首尾帧的两张时，自动改走多参考（全能参考）生成。
        reference_mode = bool(images) and (multiple or len(images) > 2)
        if mode == "text" and not prompt:
            raise VideoAPIError(400, "文生视频须提供 prompt。", param="prompt")
        default_resolution = "768P" if "768P" in capability["resolutions"] else capability["resolutions"][0]
        resolution = data.get("resolution", default_resolution)
        if resolution not in capability["resolutions"]:
            raise VideoAPIError(400, f"{model} 支持的分辨率为 {'、'.join(capability['resolutions'])}。",
                                param="resolution")
        duration = data.get("duration", 6)
        if type(duration) is not int or duration not in capability["durations"]:
            supported = "、".join(str(value) for value in capability["durations"])
            raise VideoAPIError(400, f"{model} 的 duration 只支持 {supported} 秒。", param="duration")
        if resolution == "1080P" and duration != 6:
            raise VideoAPIError(400, f"{model} 的 1080P 只支持 6 秒。", param="resolution")
        if resolution == "512P" and (reference_mode or (mode == "frame" and last_refs)):
            raise VideoAPIError(400, "首尾帧生成不支持 512P。", param="resolution")
        internal = {
            "prompt": prompt or "让画面自然运动，镜头保持稳定。",
            "size": HAILUO_NATIVE_SIZES[resolution],
            "seconds": duration,
            "audio": "generate",
            "h3_model": model,
            "h3_resolution": resolution,
            "h3_ratio": "adaptive",
            "h3_response_format": "task",
        }
        owned_uploads = []
        try:
            if reference_mode:
                internal["model"] = MODEL_BY_MODE["references"]
                internal["references"] = [self.native_local_image_id(value, owned_uploads) for value in images]
            elif subjects:
                internal["model"] = MODEL_BY_MODE["references"]
                internal["references"] = self.native_reference_ids(subjects, owned_uploads)
            elif images:
                internal["model"] = MODEL_BY_MODE["image"]
                if first_refs:
                    internal["input_reference"] = self.native_media_ref(first_refs[0], "first_frame_image")
                if last_refs:
                    internal["last_frame"] = self.native_media_ref(last_refs[0], "last_frame_image")
            else:
                internal["model"] = MODEL_BY_MODE["text"]
            self.create(data_override=internal, owned_uploads=owned_uploads, h3_v2=True, native=True)
        except Exception:
            for path in owned_uploads:
                Path(path).unlink(missing_ok=True)
            raise

    def query_native(self, query):
        """海螺原生任务查询：返回官方状态名，成功时带成片 file_id 与请求档位对应的规范宽高。"""
        task_id = (query.get("task_id") or [""])[0]
        match = re.fullmatch(r"(?:video_)?([0-9a-f]{32})", task_id)
        job = self.jobs.get(match[1], api=True) if match else None
        if not job:
            self.handler.send_json(200, {"task_id": task_id, "status": "Fail", "base_resp": {
                "status_code": 2013, "status_msg": "task not found"}})
            return
        status = HAILUO_NATIVE_STATUS.get(job.state, "Processing")
        payload = {"task_id": job.job_id, "status": status,
                   "base_resp": {"status_code": 0, "status_msg": "success"}}
        if status == "Success":
            payload["file_id"] = f"file-{job.job_id}"
            # 接入方（例如 New API）用宽高反推结算档位，按请求的分辨率档位返回规范宽高。
            size = HAILUO_NATIVE_VIDEO_SIZES.get(job.request.get("h3_resolution"))
            if size is None:
                width, height = job.video["size"].split("x")
                size = (int(width), int(height))
            payload["video_width"], payload["video_height"] = size
        elif status == "Fail":
            payload["base_resp"] = {"status_code": 2013, "status_msg": job.error or "视频生成失败。"}
        self.handler.send_json(200, payload)

    def retrieve_native(self, query):
        """海螺原生文件检索：file_id 兼容带前缀与裸任务号，返回可直接下载的签名地址。"""
        file_id = (query.get("file_id") or query.get("task_id") or [""])[0]
        job_id = file_id.removeprefix("file-")
        match = re.fullmatch(r"(?:video_)?([0-9a-f]{32})", job_id)
        job = self.jobs.get(match[1], api=True) if match else None
        path = self.output_dir / f"video_{match[1]}.mp4" if match else None
        if not job or job.state != "completed" or path is None or not path.is_file():
            self.handler.send_json(200, {"file": {}, "base_resp": {
                "status_code": 2013, "status_msg": "file not found"}})
            return
        self.handler.send_json(200, {"file": {
            "file_id": f"file-{job.job_id}",
            "bytes": path.stat().st_size,
            "created_at": int(job.completed_at or job.video["created_at"]),
            "filename": f"{job.job_id}.mp4",
            "purpose": "video_generation",
            "download_url": self.native_download_url(job.job_id),
        }, "base_resp": {"status_code": 0, "status_msg": "success"}})

    def native_download_url(self, job_id):
        """生成带签名的成片下载地址，海螺客户端不带请求头也能直接下载。"""
        key = get_api_key() or ""
        token = hmac.new(key.encode(), job_id.encode(), hashlib.sha256).hexdigest()[:32]
        base = os.environ.get("TELA_PUBLIC_BASE_URL", "").rstrip("/")
        if not base:
            host = self.handler.headers.get("X-Forwarded-Host") or self.handler.headers.get("Host", "")
            scheme = self.handler.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
            base = f"{scheme}://{host}" if host else f"http://127.0.0.1:{self.handler.server.server_port}"
        return f"{base}/v1/files/content?file_id=file-{job_id}&token={token}"

    def native_file_content(self, query, method):
        """校验下载签名并输出成片，供海螺客户端直接 GET download_url。"""
        file_id = (query.get("file_id") or [""])[0]
        token = (query.get("token") or [""])[0]
        job_id = file_id.removeprefix("file-")
        key = get_api_key() or ""
        expected = hmac.new(key.encode(), job_id.encode(), hashlib.sha256).hexdigest()[:32]
        if not key or not hmac.compare_digest(token.encode(), expected.encode()):
            raise VideoAPIError(401, "下载签名无效。", "invalid_signature")
        match = re.fullmatch(r"(?:video_)?([0-9a-f]{32})", job_id)
        job = self.jobs.get(match[1], api=True) if match else None
        if not job:
            raise VideoAPIError(404, "视频已从临时磁盘清理。", "video_content_missing")
        self.stream_video(self.completed_path(job), method)

    def list_videos(self, query):
        limit = int(query.get("limit", ["20"])[0])
        order = query.get("order", ["desc"])[0]
        if not 0 <= limit <= 100 or order not in ("asc", "desc"):
            raise VideoAPIError(400, "limit 必须为 0–100，order 必须为 asc 或 desc。")
        after = query.get("after", [None])[0]
        if after is not None:
            match = VIDEO_ID.fullmatch(after)
            if not match:
                raise VideoAPIError(400, "after 必须是列表中的视频 ID。", param="after")
            after = match[1]
        with self.lock:
            jobs, more = self.jobs.list(limit, order, after)
        data = [video_resource(job) for job in jobs]
        self.handler.send_json(200, {"object": "list", "data": data, "has_more": more,
                                     "first_id": data[0]["id"] if data else None,
                                     "last_id": data[-1]["id"] if data else None})

    def body(self):
        content_type = self.handler.headers.get("Content-Type", "")
        mime = content_type.split(";", 1)[0].strip().lower()
        if mime not in ("application/json", "multipart/form-data"):
            raise VideoAPIError(415, "请发送 JSON 或 multipart/form-data。", "unsupported_media_type")
        limit = 2 * MAX_REFERENCE + 512 * 1024
        size = self.handler.headers.get("Content-Length", "")
        if size.isdecimal() and int(size) > limit:
            raise VideoAPIError(413, "请求体超过允许大小。", "request_too_large")
        raw = self.handler.read_body(limit)
        if mime == "application/json":
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise VideoAPIError(400, "JSON 请求体须为对象。")
            return data, {}
        envelope = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + raw
        form = BytesParser(policy=policy.default).parsebytes(envelope)
        if not form.is_multipart() or form.defects:
            raise VideoAPIError(400, "上传表单格式无效。")
        data, files, references = {}, {}, []
        for part in form.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name or name in data or name in files:
                raise VideoAPIError(400, "上传表单包含无名或重复字段。")
            content = part.get_payload(decode=True)
            if content is None:
                raise VideoAPIError(400, "上传表单字段内容无效。")
            filename = part.get_filename()
            if name == "references[]" and filename is None:
                references.append(content.decode("utf-8"))
                continue
            if filename is None:
                data[name] = content.decode("utf-8")
            else:
                if not 0 < len(content) <= MAX_REFERENCE:
                    raise VideoAPIError(413, "参考文件为空或超过 20 MiB。", param=name)
                files[name] = (filename, content)
        for field in KEYFRAMES:
            nested = {key: data.pop(f"{field}[{key}]") for key in ("image_url", "file_id")
                      if f"{field}[{key}]" in data}
            if sum((bool(nested), field in data, field in files)) > 1:
                raise VideoAPIError(400, f"{field} 只能填写一次。", param=field)
            if nested:
                data[field] = nested
            elif field in data:
                data[field] = json.loads(data[field])
        if "video[id]" in data:
            if "video" in data or "video" in files:
                raise VideoAPIError(400, "video 只能填写一次。", param="video")
            data["video"] = {"id": data.pop("video[id]")}
        elif "video" in data:
            data["video"] = json.loads(data["video"])
        if references:
            if "references" in data:
                raise VideoAPIError(400, "references 只能填写一次。", param="references")
            data["references"] = references
        elif "references" in data:
            data["references"] = json.loads(data["references"])
        for field in ("seed", "spark"):
            if field in data:
                data[field] = json.loads(data[field])
        return data, files

    def materialize_image(self, reference, field, filename=None):
        if isinstance(reference, bytes):
            content = reference
        else:
            if not isinstance(reference, dict) or set(reference) not in ({"file_id"}, {"image_url"}):
                raise VideoAPIError(400, f"{field} 须提供 file_id 或 image_url。", param=field)
            if "file_id" in reference:
                value = upload_id(reference["file_id"])
                self.handler.resolve_upload(value, "参考图", IMAGE_SUFFIXES)
                return value, None
            url = reference["image_url"]
            if not isinstance(url, str) or not 0 < len(url) <= MAX_IMAGE_URL:
                raise VideoAPIError(400, "image_url 长度无效。", param="input_reference")
            if url.startswith("data:"):
                header, separator, encoded = url.partition(",")
                if not separator or not header.startswith("data:image/") or not header.endswith(";base64"):
                    raise VideoAPIError(400, "参考图 data URL 须使用图片 MIME 和 Base64。")
                try:
                    content = base64.b64decode(encoded, validate=True)
                except binascii.Error as error:
                    raise VideoAPIError(400, "参考图 Base64 格式无效。") from error
            else:
                if len(url) > 8192:
                    raise VideoAPIError(400, "公网参考图 URL 过长。")
                content = download_reference(url)
        return self.store_upload(content, image_suffix(content), filename or "公网参考图")

    def store_upload(self, content, suffix, filename=None):
        file_id = secrets.token_hex(10) + suffix
        path = self.upload_dir / file_id
        try:
            with path.open("xb") as upload:
                upload.write(content)
            if filename:
                display_name = str(filename).replace("\\", "/").rsplit("/", 1)[-1][:200]
                metadata = path.with_name(path.name + ".meta.json")
                metadata.write_text(json.dumps({"name": display_name}, ensure_ascii=False), encoding="utf-8")
        except FileExistsError:
            path.unlink(missing_ok=True)
            raise
        except OSError:
            path.unlink(missing_ok=True)
            path.with_name(path.name + ".meta.json").unlink(missing_ok=True)
            raise
        return file_id, path

    def upload_asset(self, *, minimax=False):
        if not INGEST_SLOTS.acquire(blocking=False):
            raise VideoAPIError(429, "同时上传的请求较多，请重试。", "ingest_busy")
        try:
            data, files = self.body()
            accepted_purposes = ("video_generation_input",) if minimax else ("vision", "user_data", "video_generation")
            if set(data) != {"purpose"} or data["purpose"] not in accepted_purposes or set(files) != {"file"}:
                purpose = "video_generation_input" if minimax else "vision、user_data 或 video_generation"
                raise VideoAPIError(400, f"请上传 file 素材，并设置 purpose 为 {purpose}。")
            filename, content = files["file"]
            suffix = Path(filename).suffix.lower()
            if suffix in IMAGE_SUFFIXES:
                suffix = image_suffix(content)
            elif suffix in VIDEO_SUFFIXES:
                suffix = video_suffix(filename, content)
            elif suffix not in AUDIO_SUFFIXES:
                raise VideoAPIError(400, "请上传 Studio 支持的图片、视频或音频。", param="file")
            file_id, _ = self.store_upload(content, suffix, filename)
            if minimax:
                self.handler.send_json(200, {"file": {
                    "file_id": f"file-{file_id}", "bytes": len(content), "created_at": int(time.time()),
                    "filename": Path(filename).name, "purpose": data["purpose"],
                }, "base_resp": {"status_code": 0, "status_msg": "success"}})
            else:
                self.handler.send_json(200, {"id": f"file-{file_id}", "object": "file", "bytes": len(content),
                                             "created_at": int(time.time()), "filename": Path(filename).name,
                                             "purpose": data["purpose"], "status": "processed"})
        finally:
            INGEST_SLOTS.release()

    def create(self, *, source_id=None, edit=False, extend=False, data_override=None,
               owned_uploads=(), h3_v2=False, native=False):
        if not INGEST_SLOTS.acquire(blocking=False):
            raise VideoAPIError(429, "同时上传的请求较多，请重试。", "ingest_busy")
        uploads = list(owned_uploads)
        accepted = ()
        try:
            data, files = (data_override, {}) if data_override is not None else self.body()
            for field in KEYFRAMES:
                if data.get(field) is None:
                    data.pop(field, None)
            prompt = data.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000:
                raise VideoAPIError(400, "prompt 须包含 1–32000 个字符。", param="prompt")
            source = None
            source_path = None
            references = []
            operation = "extend" if extend else "edit" if edit else "remix" if source_id else "create"
            if operation != "create":
                allowed = {"prompt", "quality"} | INFERENCE_OPTIONS
                if edit or extend:
                    allowed.add("video")
                if extend:
                    allowed.add("seconds")
                if (set(data) | set(files)) - allowed:
                    raise VideoAPIError(400, "编辑或重混请求含有不支持的字段。")
                if (edit or extend) and "video" in data:
                    ref = data["video"]
                    if not isinstance(ref, dict) or set(ref) != {"id"}:
                        raise VideoAPIError(400, "video 须提供 {id} 或上传视频文件。", param="video")
                    source_id = ref["id"]
                if source_id is None and "video" not in files:
                    raise VideoAPIError(400, "请选择源视频。", param="video")
                mode = "image" if extend else "references"
            else:
                allowed = {"prompt", "model", "size", "seconds", "references", *KEYFRAMES, *RENDER_OPTIONS}
                if h3_v2:
                    allowed.update({"h3_model", "h3_resolution", "h3_ratio", "h3_response_format",
                                    "h3_input_image_count", "h3_input_seconds"})
                unknown = (data.keys() - allowed) | (files.keys() - KEYFRAMES.keys())
                if unknown:
                    field = min(unknown)
                    raise VideoAPIError(400, f"不支持字段 {field}。", param=field)
                has_keyframes = bool(KEYFRAMES.keys() & (data.keys() | files.keys()))
                references = data.get("references", [])
                if not isinstance(references, list):
                    raise VideoAPIError(400, "references 须为文件 ID 数组。", param="references")
                default_mode = "references" if references else "image" if has_keyframes else "text"
                model = data.setdefault("model", MODEL_BY_MODE[default_mode])
                mode = MODEL_MODES.get(model) if isinstance(model, str) else None
                if mode is None:
                    raise VideoAPIError(400, f"model 可选值：{'、'.join(MODEL_MODES)}。", param="model")
                if has_keyframes != (mode == "image"):
                    raise VideoAPIError(400, "图生模型须提供 input_reference 或 last_frame，首尾帧仅用于图生。",
                                        param="input_reference")
                if bool(references) != (mode == "references"):
                    raise VideoAPIError(400, "多参考模型须提供 references，references 仅用于多参考生成。",
                                        param="references")
                data.setdefault("size", DEFAULT_SIZE)
                clip_size(data["size"])
            if operation == "create" or extend:
                maximum = MAX_EXTENSION_SECONDS if extend else MAX_SECONDS
                data["seconds"] = clip_seconds(data.get("seconds", MIN_SECONDS), maximum)
            data.setdefault("quality", "default")
            fields = {**data, "source": source_id, "operation": operation}
            for name, (filename, content) in files.items():
                fields[name] = [Path(filename).suffix.lower(), hashlib.sha256(content).hexdigest()]
            fingerprint = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
            key = self.handler.headers.get("Idempotency-Key", "")
            if len(key) > 255:
                raise VideoAPIError(400, "Idempotency-Key 最多 255 个字符。")
            api_key = get_api_key()
            job_id = (hmac.new(api_key.encode(), key.encode(), hashlib.sha256).hexdigest()[:32]
                      if key else secrets.token_hex(16))
            if key:
                with self.lock:
                    existing = self.jobs.get(job_id, api=True, removed=True)
                    if existing:
                        if not existing.video or existing.fingerprint != fingerprint:
                            raise VideoAPIError(409, "同一 Idempotency-Key 已用于其他请求。", "idempotency_conflict")
                        resource = video_resource(self.find(f"video_{job_id}"))
                    else:
                        resource = None
                if resource is not None:
                    if native:
                        self.handler.send_json(200, {"task_id": resource["id"].removeprefix("video_"),
                                                     "base_resp": {"status_code": 0, "status_msg": "success"}})
                    else:
                        response = {"task_id": resource["id"].removeprefix("video_")} if h3_v2 else resource
                        self.handler.send_json(200, response)
                    return
            if source_id is not None:
                with self.lock:
                    source = self.find(source_id)
                    source_path = self.completed_path(source)
            size = data.get("size", source.video["size"] if source else DEFAULT_SIZE)
            seconds = data.get("seconds", MIN_SECONDS)
            if source and not extend:
                # 已拼接的视频可超过单段上限。编辑和重混最多生成一个片段。
                seconds = max(MIN_SECONDS, min(MAX_SECONDS, round(float(source.video["seconds"]))))
            video = {"model": MODEL_BY_MODE[mode], "size": size, "seconds": str(seconds), "prompt": prompt,
                     "created_at": int(time.time()), "remixed_from_video_id": source_id}
            uploaded_video = None
            if "video" in files:
                filename, content = files["video"]
                uploaded_video, upload = self.store_upload(content, video_suffix(filename, content), filename)
                uploads.append(str(upload))
                source_path = upload
            extension = None
            if extend:
                source_seconds, source_width, source_height, has_audio = inspect_clip(source_path)
                if not 0.5 <= source_seconds <= 120:
                    raise VideoAPIError(400, "续片的源视频须为 0.5–120 秒。", "invalid_video_duration", "video")
                if not source:
                    size = DEFAULT_SIZE if source_width >= source_height else "480x864"
                duration = round(source_seconds + seconds, 2)
                video.update(size=size, seconds=f"{duration:g}")
                extension = {"source_path": str(source_path), "source_seconds": source_seconds,
                             "source_audio": has_audio, "seconds": seconds}
            width, height = clip_size(size)
            # Tela 以 24 fps 生成，帧数向上对齐 17n+5 后再裁剪到请求时长。
            frames = ((seconds * 24 - 5 + 16) // 17) * 17 + 5
            request = {field: data[field] for field in RENDER_OPTIONS if field in data}
            request.update(job_id=job_id, prompt=prompt, mode=mode, width=width, height=height, frames=frames)
            if "source_audio" in request:
                request["source_audio"] = upload_id(request["source_audio"])
            if not extend and uploaded_video:
                request["references"] = [uploaded_video]
            if operation == "create":
                if references:
                    request["references"] = [upload_id(value) for value in references]
                for field, target in KEYFRAMES.items():
                    if field in files or field in data:
                        reference = files[field][1] if field in files else data[field]
                        filename = files[field][0] if field in files else None
                        request[target], upload = self.materialize_image(reference, field, filename)
                        if upload is not None:
                            uploads.append(str(upload))
            status, response = self.handler.submit_render(request, video, fingerprint, source,
                                                          owned_uploads=uploads, extension=extension,
                                                          h3_v2_metadata={field: data[field] for field in (
                                                              "h3_model", "h3_resolution", "h3_ratio", "h3_response_format",
                                                              "h3_input_image_count", "h3_input_seconds",
                                                          ) if h3_v2 and field in data})
            if status != 202:
                code = "queue_full" if status == 429 else "submission_failed"
                with self.lock:
                    if key and status == 409 and self.jobs.get(job_id, api=True, removed=True):
                        code = "idempotency_conflict"
                raise VideoAPIError(status, response["error"], code)
            with self.lock:
                job = self.find(f"video_{job_id}")
                accepted = job.owned_uploads
                resource = video_resource(job)
            if native:
                response = {"task_id": job.job_id, "base_resp": {"status_code": 0, "status_msg": "success"}}
            else:
                response = {"task_id": job.job_id} if h3_v2 else resource
            self.handler.send_json(200, response)
        finally:
            INGEST_SLOTS.release()
            for upload in uploads:
                if upload not in accepted:
                    Path(upload).unlink(missing_ok=True)

    def change(self, video_id, *, delete):
        with self.lock:
            job = self.find(video_id, removed=delete)
            if delete and self.jobs.source_in_use(job.job_id):
                raise VideoAPIError(409, "源视频仍被队列中的任务引用。", "video_in_use")
            active = self.active_job()
            if active is not None and job.job_id == active.job_id:
                job = active
            self.cancel(job)
            if delete:
                if job.state in FINISHED_JOB_STATES:
                    Path(job.request["payload"]["out"]).unlink(missing_ok=True)
                self.jobs.remove(job.job_id)
                response = {"id": video_id, "object": "video.deleted", "deleted": True}
            else:
                response = video_resource(job)
        self.handler.send_json(200, response)

    def completed_path(self, job):
        if job.state != "completed":
            raise VideoAPIError(409, "视频尚未生成完成。", "video_not_ready")
        path = self.output_dir / f"video_{job.job_id}.mp4"
        if not path.is_file():
            raise VideoAPIError(404, "视频已从临时磁盘清理。", "video_content_missing")
        return path

    def content(self, video_id, query, method):
        variant = query.get("variant", ["video"])[0]
        if variant not in ("video", "thumbnail", "spritesheet"):
            raise VideoAPIError(400, "variant 须为 video、thumbnail 或 spritesheet。", param="variant")
        with self.lock:
            job = self.find(video_id)
            path = self.completed_path(job)
        if variant == "video":
            self.stream_video(path, method)
            return
        if not PREVIEW_SLOTS.acquire(blocking=False):
            raise VideoAPIError(429, "预览生成繁忙，请稍后重试。", "preview_busy")
        try:
            args = "scale=320:-2"
            if variant == "spritesheet":
                args = f"fps=12/{job.video['seconds']},scale=160:-2,tile=4x3"
            result = subprocess.run(
                ffmpeg_command() + ["-v", "error", "-i", str(path), "-vf", args, "-an", "-frames:v", "1",
                                    "-c:v", "libwebp", "-f", "webp", "pipe:1"],
                capture_output=True, timeout=45,
            )
            if result.returncode or not result.stdout:
                raise VideoAPIError(500, "无法生成视频预览。", "preview_failed")
            if method == "HEAD":
                self.headers(200, "image/webp", len(result.stdout))
            else:
                self.handler.send_bytes(200, result.stdout, "image/webp")
        finally:
            PREVIEW_SLOTS.release()

    def headers(self, status, mime, length, content_range=None, attachment=None):
        self.handler.send_response(status)
        self.handler.send_header("Content-Type", mime)
        self.handler.send_header("Content-Length", str(length))
        self.handler.send_header("Cache-Control", "no-store")
        if mime == "video/mp4":
            self.handler.send_header("Accept-Ranges", "bytes")
        if content_range:
            self.handler.send_header("Content-Range", content_range)
        if attachment:
            self.handler.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.handler.end_headers()

    def stream_video(self, path, method, attachment=None):
        try:
            media = path.open("rb")
        except FileNotFoundError as error:
            raise VideoAPIError(404, "视频已从临时磁盘清理。", "video_content_missing") from error
        with media:
            total = os.fstat(media.fileno()).st_size
            start, end = 0, total - 1
            range_header = self.handler.headers.get("Range")
            if range_header:
                match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", range_header)
                if match and match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2])) if match[2] else end
                elif match and match[2] and int(match[2]) > 0:
                    start = max(0, total - int(match[2]))
                else:
                    start = total
                if start > end:
                    self.headers(416, "video/mp4", 0, f"bytes */{total}")
                    return
            remaining = end - start + 1
            content_range = f"bytes {start}-{end}/{total}" if range_header else None
            self.headers(206 if content_range else 200, "video/mp4", remaining, content_range, attachment)
            if method == "HEAD":
                return
            media.seek(start)
            while remaining:
                chunk = media.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.handler.wfile.write(chunk)
                remaining -= len(chunk)
