"""OpenAI Videos 兼容接口。推理由 Studio 的同一条队列负责。"""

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
KEYFRAMES = {"input_reference": "first_frame", "last_frame": "last_frame"}
INFERENCE_OPTIONS = {
    "inference", "checkpoint", "steps", "sampler", "cfg", "shift", "knots", "lora_strength",
    "vae_video_enc", "vae_video_dec", "crf", "pix_fmt",
}
RENDER_OPTIONS = {"audio", "seed", "spark", "vram_budget", "source_audio", "quality"} | INFERENCE_OPTIONS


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
                        raise VideoAPIError(413, "参考图片超过 20 MiB。", param="input_reference")
                break
            finally:
                connection.close()
        except (OSError, ssl.SSLError, http.client.HTTPException, UnicodeError):
            break
    raise VideoAPIError(400, "无法读取公网参考图片。", "invalid_image_url", "input_reference")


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
        error_type = {401: "authentication_error", 429: "rate_limit_error"}.get(status)
        if not error_type:
            error_type = "server_error" if status >= 500 else "invalid_request_error"
        self.handler.send_json(status, {"error": {
            "message": message, "type": error_type, "param": param, "code": code,
        }})

    def dispatch(self, method):
        api_key = get_api_key()
        if not api_key:
            raise VideoAPIError(503, "实例 API Key 尚未初始化。", "api_not_configured")
        auth = self.handler.headers.get("Authorization", "").split()
        if len(auth) != 2 or auth[0].lower() != "bearer" or not hmac.compare_digest(auth[1].encode(), api_key.encode()):
            raise VideoAPIError(401, "需要有效的 Bearer API Key。", "invalid_api_key")
        parsed = urlsplit(self.handler.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        path = parsed.path
        if path == "/v1/models" and method == "GET":
            self.handler.send_json(200, {"object": "list", "data": [
                {"id": name, "object": "model", "created": 0, "owned_by": "tela-minimax-h3"}
                for name in MODEL_MODES
            ]})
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

    def upload_asset(self):
        if not INGEST_SLOTS.acquire(blocking=False):
            raise VideoAPIError(429, "同时上传的请求较多，请重试。", "ingest_busy")
        try:
            data, files = self.body()
            if set(data) != {"purpose"} or data["purpose"] not in ("vision", "user_data") or set(files) != {"file"}:
                raise VideoAPIError(400, "请上传 file 素材，并设置 purpose 为 vision 或 user_data。")
            filename, content = files["file"]
            suffix = Path(filename).suffix.lower()
            if suffix in IMAGE_SUFFIXES:
                suffix = image_suffix(content)
            elif suffix in VIDEO_SUFFIXES:
                suffix = video_suffix(filename, content)
            elif suffix not in AUDIO_SUFFIXES:
                raise VideoAPIError(400, "请上传 Studio 支持的图片、视频或音频。", param="file")
            file_id, _ = self.store_upload(content, suffix, filename)
            self.handler.send_json(200, {"id": f"file-{file_id}", "object": "file", "bytes": len(content),
                                         "created_at": int(time.time()), "filename": Path(filename).name,
                                         "purpose": data["purpose"], "status": "processed"})
        finally:
            INGEST_SLOTS.release()

    def create(self, *, source_id=None, edit=False, extend=False):
        if not INGEST_SLOTS.acquire(blocking=False):
            raise VideoAPIError(429, "同时上传的请求较多，请重试。", "ingest_busy")
        uploads = []
        accepted = ()
        try:
            data, files = self.body()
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
                    self.handler.send_json(200, resource)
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
                                                          owned_uploads=uploads, extension=extension)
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
            self.handler.send_json(200, resource)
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
