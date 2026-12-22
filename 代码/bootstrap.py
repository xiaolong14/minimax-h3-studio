#!/usr/bin/env python3
"""自动选择大容量临时盘，安装 Tela 运行依赖并下载 H3 模型。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Lock


PACKAGE_DIR = Path(__file__).resolve().parent
GIB = 1024**3
HASH_LOG_LOCK = Lock()
DEFAULT_MIN_FREE_GIB = max(90, int(os.environ.get("TELA_MIN_FREE_GIB", "90")))
TELA_VERSION = os.environ.get("TELA_VERSION", "v0.5.25")
TELA_ARCHIVE_NAME = "tela-linux-x86_64-cu134.tar.gz"
TELA_RELEASE_DIGESTS = {
    "v0.5.1": "7bc1b9b867c69da75e1ee7537f43bc279816f87f3cc8e76def5c0985e9bd0b7b",
    "v0.5.8": "ab84b6710b3d9aa44eea64bbae48359defa85a2e14bf0a6ed428a0d4b47b66b1",
    "v0.5.25": "62d5e86b78e9e5e2c40c1a6c0acdfcefac2e2d70e2834cec06b63f621abf3a59",
}
TELA_ASSET = os.environ.get(
    "TELA_ASSET_URL",
    f"https://github.com/sfumato-ai/tela/releases/download/{TELA_VERSION}/{TELA_ARCHIVE_NAME}",
)
TELA_CHECKSUMS = os.environ.get(
    "TELA_CHECKSUMS_URL",
    f"https://github.com/sfumato-ai/tela/releases/download/{TELA_VERSION}/SHA256SUMS.txt",
)
MODELSCOPE_BASE_URL = os.environ.get("MODELSCOPE_ENDPOINT", "https://modelscope.cn").rstrip("/")
MODEL_REPO_ID = "Comfy-Org/MiniMax-H3"
MODEL_REVISION = "master"
XGC_IMAGE = os.environ.get("TELA_XGC_IMAGE") == "1"
XGC_IMAGE_LINKS = Path("/.xgcos/.links")
PUBLIC_MODEL_ROOTS = [
    Path("/.autodl-model/data"),  # AutoDL 公共模型库挂载点
]
PUBLIC_MODEL_ROOTS.extend(
    Path(item).expanduser().resolve()
    for item in os.environ.get("TELA_PUBLIC_MODEL_ROOTS", "").split(os.pathsep)
    if item.strip()
)
# 待执行计划（暂不实现）：之后可在启动时自动扫描公共模型库并建立 models/ 软链，
# 包括 AutoDL 里 hash 命名的挂载文件（按文件大小与 safetensors 头匹配，同尺寸的两个 Pika LoRA 可任取其一）。
# 目前由部署者手动搜索挂载区并写死软链，步骤与实测路径见文档《AutoDL 部署》第 2.3 节。
PERSISTENT_ROOTS = [
    Path("/mnt/workspace").resolve(),
    Path("/mnt/systemDisk").resolve(),
    Path("/mnt/data").resolve(),
]
PERSISTENT_ROOTS.extend(
    Path(item).expanduser().resolve()
    for item in os.environ.get("TELA_PERSISTENT_ROOTS", "").split(os.pathsep)
    if item.strip()
)

MODEL_FILES = [
    ("diffusion_models", "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
    ("diffusion_models", "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
    ("text_encoders", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
    ("vae", "vae/minimax_h3_video_vae_fp16.safetensors"),
    ("vae", "vae/minimax_h3_video_vae_int8_convrot.safetensors"),
    ("vae", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ("loras", "loras/pika_h3_flex_fl2va_v1_bf16.safetensors"),
    ("loras", "loras/pika_h3_flex_ref2va_v1_bf16.safetensors"),
]
PSEUDO_FILESYSTEMS = {
    "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "ramfs", "cgroup", "cgroup2",
    "pstore", "securityfs", "debugfs", "tracefs", "configfs", "mqueue", "hugetlbfs",
}
PERSISTENT_OR_REMOTE_FILESYSTEMS = {"nfs", "nfs4", "ceph", "glusterfs", "s3fs"}


def is_below(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def is_xgc_image_link(path: Path) -> bool:
    if not XGC_IMAGE or not path.is_symlink():
        return False
    target = path.resolve()
    return (
        target.parent == XGC_IMAGE_LINKS
        and target.is_file()
        and bool(os.statvfs(target).f_flag & os.ST_RDONLY)
    )


def is_public_model_link(path: Path) -> bool:
    """判断模型文件是否为公共模型库的只读软链；没有对应挂载的平台返回 False，原有判定不受影响。"""
    if not path.is_symlink():
        return False
    try:
        target = path.resolve(strict=True)
    except OSError:
        return False
    if not target.is_file():
        return False
    for root in PUBLIC_MODEL_ROOTS:
        try:
            target.relative_to(root)
        except ValueError:
            continue
        return True
    return False


def model_files_ready(root: Path) -> bool:
    return all(
        path.is_file()
        and (is_below(path, root) or is_xgc_image_link(path) or is_public_model_link(path))
        for _, relative in MODEL_FILES
        for path in (root / "models" / relative,)
    )


def is_protected_path(path: Path) -> bool:
    resolved = path.resolve()
    return any(
        is_below(resolved, protected) or is_below(protected, resolved)
        for protected in PERSISTENT_ROOTS
    )


def existing_install_bytes(root: Path) -> int:
    """统计已下载或安装的内容，允许安全地续跑安装。"""
    data_dirs = (
        root / "models",
        root / ".cache",
        root / "cache",
        root / "software",
        root / "venv",
        root / "downloads",
    )
    seen_files: set[tuple[int, int]] = set()
    total_bytes = 0
    for data_dir in data_dirs:
        if not data_dir.is_dir() or data_dir.is_symlink():
            continue
        for current_dir, child_dirs, filenames in os.walk(data_dir, followlinks=False):
            child_dirs[:] = [
                name for name in child_dirs
                if not (Path(current_dir) / name).is_symlink()
            ]
            for filename in filenames:
                path = Path(current_dir) / filename
                try:
                    file_stat = path.stat(follow_symlinks=False)
                except OSError:
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                identity = (file_stat.st_dev, file_stat.st_ino)
                if identity in seen_files:
                    continue
                seen_files.add(identity)
                total_bytes += file_stat.st_size
    return total_bytes


def required_free_gib(root: Path) -> float:
    if model_files_ready(root):
        return 8
    installed_gib = existing_install_bytes(root) / GIB
    return max(8, DEFAULT_MIN_FREE_GIB - installed_gib)


def decode_mount_path(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)


def mount_candidates() -> list[tuple[Path, str]]:
    mounts: dict[str, str] = {"/": "unknown"}
    try:
        for line in Path("/proc/mounts").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 3:
                mount_path = decode_mount_path(parts[1])
                mounts[mount_path] = parts[2]
    except OSError:
        pass

    candidates: list[tuple[Path, str, float]] = []
    seen_devices: set[tuple[int, int]] = set()
    for raw_mount, filesystem in mounts.items():
        mount = Path(raw_mount).resolve()
        contains_persistent_mount = mount != Path("/") and any(
            is_below(protected, mount) for protected in PERSISTENT_ROOTS
        )
        if (
            any(is_below(mount, protected) for protected in PERSISTENT_ROOTS)
            or contains_persistent_mount
            or filesystem in PSEUDO_FILESYSTEMS
            or filesystem.startswith("fuse")
        ):
            continue
        if filesystem in PERSISTENT_OR_REMOTE_FILESYSTEMS:
            continue
        try:
            usage = shutil.disk_usage(mount)
            device = mount.stat().st_dev
        except OSError:
            continue
        if device in seen_devices:
            continue
        seen_devices.add(device)
        if mount == Path("/"):
            target = Path("/tmp/tela-h3-runtime")
        else:
            target = mount / "tela-h3-runtime"
        if is_protected_path(target.resolve()):
            continue
        candidates.append((target, filesystem, usage.free / GIB))
    return sorted(
        candidates,
        key=lambda item: (existing_install_bytes(item[0]) > 0, item[2]),
        reverse=True,
    )


def choose_data_root() -> Path:
    explicit = os.environ.get("TELA_DATA_ROOT")
    if explicit:
        root = Path(explicit).expanduser().resolve()
        if is_protected_path(root):
            raise RuntimeError("TELA_DATA_ROOT 指向已保护的持久化或数据盘，已停止以保护模型文件。")
        minimum = required_free_gib(root)
        parent = root if root.exists() else root.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        free_gib = shutil.disk_usage(parent).free / GIB
        if free_gib < minimum:
            raise RuntimeError(f"指定磁盘仅剩 {free_gib:.1f} GiB，低于安全阈值 {minimum} GiB，未开始安装或下载。")
        root.mkdir(parents=True, exist_ok=True)
        return root

    candidates = mount_candidates()
    for root, filesystem, free_gib in candidates:
        minimum = required_free_gib(root)
        if free_gib < minimum or not os.access(root.parent, os.W_OK):
            continue
        root.mkdir(parents=True, exist_ok=True)
        if is_protected_path(root.resolve()):
            continue
        print(f"[磁盘选择] {root} · 文件系统 {filesystem} · 可用 {free_gib:.1f} GiB · 门槛 {minimum} GiB", flush=True)
        return root

    options = "\n".join(f"  {root} ({filesystem})：{free:.1f} GiB 可用" for root, filesystem, free in candidates[:8])
    raise RuntimeError(
        f"没有找到至少 {DEFAULT_MIN_FREE_GIB} GiB 的可写非持久化磁盘。未下载任何模型。\n"
        "请在服务器上先确认大容量临时盘路径，再设置 TELA_DATA_ROOT。\n" + (options or "未发现可用的本地磁盘挂载点。")
    )


def run(command: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    subprocess.run(command, check=True, env=env, cwd=cwd)


def download_file(url: str, destination: Path, *, expected_size: int | None = None) -> None:
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError("找不到 curl，无法下载安装文件。")
    partial = destination.with_suffix(destination.suffix + ".part")
    destination.parent.mkdir(parents=True, exist_ok=True)
    offset = partial.stat().st_size if partial.exists() else 0
    if expected_size is not None and offset > expected_size:
        partial.unlink()
        offset = 0
    if expected_size is not None and offset == expected_size:
        partial.replace(destination)
        return
    def transfer(resume: bool) -> subprocess.CompletedProcess[str]:
        command = [
            curl, "--fail", "--location", "--retry", "5", "--retry-delay", "2",
            "--connect-timeout", "15", "--speed-time", "60", "--speed-limit", "1024",
            "--silent", "--show-error", "--progress-bar", "--output", str(partial),
        ]
        if resume:
            command.extend(["--continue-at", "-"])
        command.append(url)
        return subprocess.run(command, check=False, text=True)

    result = transfer(offset > 0)
    if result.returncode == 33 and offset > 0:
        print(f"[断点续传] 服务端不接受续传，重新下载 {destination.name}", flush=True)
        partial.unlink(missing_ok=True)
        result = transfer(False)
    if result.returncode:
        raise RuntimeError(f"下载失败：{destination.name}，curl 退出码 {result.returncode}。可重新运行以续传。")
    downloaded = partial.stat().st_size if partial.exists() else 0
    if expected_size is not None and downloaded != expected_size:
        raise RuntimeError(
            f"下载不完整：{destination.name} 已收到 {downloaded} 字节，预期 {expected_size} 字节。"
        )
    partial.replace(destination)


def release_checksum(root: Path) -> str:
    if TELA_VERSION in TELA_RELEASE_DIGESTS:
        return TELA_RELEASE_DIGESTS[TELA_VERSION]
    checksum_file = root / "downloads" / f"SHA256SUMS-{TELA_VERSION}.txt"
    if not checksum_file.is_file():
        download_file(TELA_CHECKSUMS, checksum_file)
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == TELA_ARCHIVE_NAME and re.fullmatch(r"[a-fA-F0-9]{64}", parts[0]):
            return parts[0].lower()
    raise RuntimeError(f"未在 {TELA_VERSION} 发布校验清单中找到 {TELA_ARCHIVE_NAME}。")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    total = path.stat().st_size
    processed = 0
    started = time.monotonic()
    last_report = started

    def report(now: float) -> None:
        elapsed = max(now - started, 0.001)
        percent = processed / total * 100 if total else 100
        with HASH_LOG_LOCK:
            print(
                f"[校验读取] {path.name} · {percent:.1f}% · "
                f"{processed / 1024**2:,.1f}/{total / 1024**2:,.1f} MiB · "
                f"{processed / elapsed / 1024**2:.1f} MiB/s · 已用 {now - started:.1f}s",
                flush=True,
            )

    report(started)
    with path.open("rb") as source:
        while block := source.read(4 * 1024 * 1024):
            digest.update(block)
            processed += len(block)
            now = time.monotonic()
            if now - last_report >= 5 and processed < total:
                report(now)
                last_report = now
    report(time.monotonic())
    return digest.hexdigest()


def safe_extract_tar(archive_path: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            destination = (target / member.name).resolve()
            if not is_below(destination, target):
                raise RuntimeError(f"安装包包含越界路径，停止解压：{member.name}")
            if member.issym() or member.islnk():
                link_target = (destination.parent / member.linkname).resolve()
                if not is_below(link_target, target):
                    raise RuntimeError(f"安装包包含越界链接，停止解压：{member.name}")
        archive.extractall(target)


def tela_archive(root: Path) -> Path:
    expected = release_checksum(root)
    versioned_name = f"tela-linux-x86_64-{TELA_VERSION}.tar.gz"
    versioned_cuda_name = f"tela-linux-x86_64-{TELA_VERSION}-cu134.tar.gz"
    cache_path = root / "downloads" / versioned_name
    explicit = os.environ.get("TELA_ASSET_PATH")
    if explicit:
        candidates = [Path(explicit).expanduser()]
    else:
        candidates = [cache_path]
        for directory in (PACKAGE_DIR / "resource", PACKAGE_DIR.parent / "resource", PACKAGE_DIR.parent):
            candidates.extend(directory / name for name in (
                versioned_name, versioned_cuda_name, TELA_ARCHIVE_NAME, "tela-linux-x86_64 .tar.gz",
            ))
    for archive in candidates:
        if archive.is_file() and sha256_file(archive) == expected:
            print(f"[依赖] 复用已校验的 Tela {TELA_VERSION} 安装包：{archive}", flush=True)
            return archive
        if archive.is_file():
            print(f"[校验] 跳过 SHA-256 不匹配的安装包：{archive}", flush=True)
    if explicit:
        raise RuntimeError(f"指定的安装包不存在或不匹配 Tela {TELA_VERSION}：{explicit}")

    print(f"[依赖] 获取 Tela {TELA_VERSION} Linux 预编译包：{TELA_ASSET}", flush=True)
    download_file(TELA_ASSET, cache_path)
    if sha256_file(cache_path) != expected:
        cache_path.unlink(missing_ok=True)
        raise RuntimeError(f"取得的安装包与 Tela {TELA_VERSION} 官方 SHA-256 不匹配。")
    print("[校验] Tela 安装包 SHA-256 通过", flush=True)
    return cache_path


def install_tela(root: Path) -> Path:
    install_dir = root / "software" / f"tela-{TELA_VERSION}"
    binaries = list(install_dir.rglob("tela")) if install_dir.exists() else []
    binary = next((path for path in binaries if path.is_file()), None)
    if binary:
        if is_xgc_image_link(binary):
            # 镜像将大文件挂载为只读文件。复制可执行文件以恢复执行位和原目录布局。
            with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
                staged = Path(temp) / binary.name
                shutil.copyfile(binary, staged)
                staged.chmod(0o755)
                staged.replace(binary)
            print("[镜像] 已恢复 Tela 可执行文件", flush=True)
        return binary

    archive_path = tela_archive(root)
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tela-", dir=install_dir.parent) as temp:
        staged = Path(temp) / "release"
        safe_extract_tar(archive_path, staged)
        binary = next((path for path in staged.rglob("tela") if path.is_file()), None)
        if binary is None:
            raise RuntimeError("Tela 安装包中未找到 tela 可执行文件。")
        binary.chmod(binary.stat().st_mode | 0o111)
        relative_binary = binary.relative_to(staged)
        if install_dir.is_dir() and not any(install_dir.iterdir()):
            install_dir.rmdir()
        staged.replace(install_dir)
    return install_dir / relative_binary


def check_tela_binary(binary: Path) -> None:
    probe = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=20)
    if probe.returncode:
        raise RuntimeError(f"Tela 无法启动，请检查 Linux 运行库。\n{probe.stderr.strip()}")
    version = TELA_VERSION.removeprefix("v")
    if not re.search(rf"\bv?{re.escape(version)}\b", probe.stdout):
        raise RuntimeError(f"Tela 版本与 {TELA_VERSION} 不符：{probe.stdout.strip()}")
    print(f"[依赖] {probe.stdout.strip()}", flush=True)


def patch_presets(binary: Path) -> None:
    """让官方 Ref2VA 预设使用当前部署实际存在的 checkpoint 文件名。"""
    ref2va = next(
        (Path(relative).name for family, relative in MODEL_FILES if family == "diffusion_models" and "ref2va" in relative),
        "",
    )
    if not ref2va:
        return
    preset_dir = binary.parent.parent / "presets"
    for preset_name in ("default.txt", "anyflow2-ref2va.txt"):
        preset = preset_dir / preset_name
        if not preset.is_file():
            continue
        text = preset.read_text(encoding="utf-8")
        hardcoded = next(
            (line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith("checkpoint=")),
            "",
        )
        if hardcoded == ref2va:
            continue
        lines = [f"checkpoint={ref2va}" if line.startswith("checkpoint=") else line for line in text.splitlines()]
        if not any(line.startswith("checkpoint=") for line in lines):
            lines.insert(0, f"checkpoint={ref2va}")
        preset.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[依赖] {preset_name} checkpoint 已对齐为：{ref2va}", flush=True)


def install_python_dependencies(root: Path) -> tuple[Path, Path]:
    system_ffmpeg = os.environ.get("TELA_FFMPEG")
    if system_ffmpeg:
        ffmpeg_path = Path(system_ffmpeg).expanduser().resolve()
        if not ffmpeg_path.is_file() or not os.access(ffmpeg_path, os.X_OK):
            raise RuntimeError(f"TELA_FFMPEG 指定的 FFmpeg 不可执行：{ffmpeg_path}")
        print(f"[依赖] 使用已有 FFmpeg：{ffmpeg_path}", flush=True)
        python_bin = Path(sys.executable)
    else:
        venv_dir = root / "venv"
        python_bin = venv_dir / "bin" / "python"
        if not python_bin.is_file():
            print("[依赖] 创建隔离 Python 环境", flush=True)
            run([sys.executable, "-m", "venv", str(venv_dir)])
        check = subprocess.run(
            [str(python_bin), "-c", "import imageio_ffmpeg"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if check.returncode:
            print("[依赖] 安装预编译 FFmpeg", flush=True)
            run([
                str(python_bin), "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                "imageio-ffmpeg",
            ], env=os.environ.copy())
        ffmpeg_exe = subprocess.check_output(
            [str(python_bin), "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], text=True
        ).strip()
        ffmpeg_path = Path(ffmpeg_exe).resolve()

    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_link = bin_dir / "ffmpeg"
    ffmpeg_link.unlink(missing_ok=True)
    ffmpeg_link.symlink_to(ffmpeg_path)
    return python_bin, bin_dir


def fetch_model_metadata() -> dict[str, dict[str, object]]:
    """仅在需要下载模型时读取版本和预期文件大小。"""
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError("找不到 curl，无法从 ModelScope 获取权重元数据。")

    metadata: dict[str, dict[str, object]] = {}
    categories = sorted({category for category, _ in MODEL_FILES})
    repo_path = urllib.parse.quote(MODEL_REPO_ID, safe="/")
    for category in categories:
        query = urllib.parse.urlencode({
            "Revision": MODEL_REVISION,
            "Recursive": "true",
            "Root": category,
        })
        url = f"{MODELSCOPE_BASE_URL}/api/v1/models/{repo_path}/repo/files?{query}"
        try:
            response = subprocess.run(
                [
                    curl, "--fail", "--silent", "--show-error", "--location",
                    "--retry", "3", "--connect-timeout", "15", "--max-time", "120", url,
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            payload = json.loads(response.stdout)
        except (subprocess.CalledProcessError, json.JSONDecodeError) as error:
            raise RuntimeError(f"读取 ModelScope {category} 文件清单失败：{error}") from error

        if payload.get("Code") != 200 or payload.get("Success") is False:
            raise RuntimeError(f"ModelScope {category} 文件清单返回异常：{payload.get('Message', '未知错误')}")
        wanted = {path for item_category, path in MODEL_FILES if item_category == category}
        for item in payload.get("Data", {}).get("Files", []):
            path = item.get("Path")
            if path in wanted:
                metadata[path] = item

    missing = [path for _, path in MODEL_FILES if path not in metadata]
    if missing:
        raise RuntimeError("ModelScope 文件清单缺少这些必需权重：" + ", ".join(missing))
    for path, item in metadata.items():
        size = item.get("Size")
        if not isinstance(size, int) or size <= 0:
            raise RuntimeError(f"ModelScope 没有提供有效的文件大小：{path}")
    return metadata


def download_model_file(root: Path, relative_path: str, metadata: dict[str, object]) -> None:
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError("找不到 curl，无法从 ModelScope 下载权重。")

    expected_size = int(metadata["Size"])
    revision = str(metadata.get("Revision") or MODEL_REVISION)
    region = (
        os.environ.get("MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION")
        or os.environ.get("INTRA_CLOUD_ACCELERATION_REGION", "")
    ).strip()
    intra_cloud_enabled = os.environ.get("MODELSCOPE_DOWNLOAD_INTRA_CLOUD", "true").strip().lower() not in {
        "0", "false", "no", "off"
    }
    destination = root / "models" / relative_path
    partial = destination.with_suffix(destination.suffix + ".part")
    if not is_below(destination.parent, root) or not (is_below(destination, root) or is_xgc_image_link(destination)):
        raise RuntimeError(f"模型路径指向安装目录之外，已停止：{destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    if destination.is_file():
        if destination.stat().st_size == expected_size:
            print(f"[模型已存在] {destination.name} · 大小符合预期", flush=True)
            return
        raise RuntimeError(f"已有模型文件大小不完整或不匹配，未覆盖：{destination}")
    if destination.exists() or destination.is_symlink():
        raise RuntimeError(f"模型目标路径不是普通文件，未覆盖：{destination}")
    if partial.exists() and partial.stat().st_size > expected_size:
        partial.unlink()
    if partial.exists() and partial.stat().st_size == expected_size:
        partial.replace(destination)
        print(f"[模型完成] {destination.name} · 文件大小符合预期", flush=True)
        return

    repo_path = urllib.parse.quote(MODEL_REPO_ID, safe="/")
    query = urllib.parse.urlencode({"Revision": revision, "FilePath": relative_path})
    url = f"{MODELSCOPE_BASE_URL}/api/v1/models/{repo_path}/repo?{query}"

    def transfer(resume: bool) -> subprocess.CompletedProcess[str]:
        command = [
            curl, "--fail", "--location", "--retry", "5", "--retry-delay", "2",
            "--connect-timeout", "15", "--speed-time", "60", "--speed-limit", "1024",
            "--silent", "--show-error", "--progress-bar", "--output", str(partial),
        ]
        if region and intra_cloud_enabled:
            command.extend(["--header", f"X-Aliyun-Region-Id: {region}"])
        if resume:
            command.extend(["--continue-at", "-"])
        command.append(url)
        return subprocess.run(command, check=False, text=True)

    resume = partial.exists() and partial.stat().st_size > 0
    source = f" · OSS 区域 {region}" if region and intra_cloud_enabled else ""
    print(f"[模型下载] {relative_path} · 预期 {expected_size / GIB:.2f} GiB{source}", flush=True)
    result = transfer(resume)
    if result.returncode == 33 and resume:
        print(f"[断点续传] 服务端不接受续传，重新下载 {destination.name}", flush=True)
        partial.unlink(missing_ok=True)
        result = transfer(False)
    if result.returncode:
        raise RuntimeError(f"ModelScope 下载失败：{relative_path}，curl 退出码 {result.returncode}。可重新运行以续传。")

    actual_size = partial.stat().st_size if partial.exists() else 0
    if actual_size != expected_size:
        raise RuntimeError(f"权重大小不符：{relative_path} 收到 {actual_size} 字节，预期 {expected_size} 字节。")
    partial.replace(destination)
    print(f"[模型完成] {destination.name} · 文件大小符合预期", flush=True)


def download_models(root: Path) -> None:
    manifest = root / "models-manifest.json"
    if XGC_IMAGE and manifest.is_file():
        try:
            sizes = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sizes = {}
        if isinstance(sizes, dict) and all(
            is_below(path.parent, root)
            and is_xgc_image_link(path)
            and path.stat().st_size == sizes.get(relative)
            for _, relative in MODEL_FILES
            for path in (root / "models" / relative,)
        ):
            print("[镜像] 已确认 8 个预装只读权重，复用镜像内文件", flush=True)
            return

    destinations = [root / "models" / relative for _, relative in MODEL_FILES]
    conflicting_partials = [
        destination.with_suffix(destination.suffix + ".part")
        for destination in destinations
        if destination.is_file()
        and destination.with_suffix(destination.suffix + ".part").exists()
    ]
    if conflicting_partials:
        paths = ", ".join(str(path) for path in conflicting_partials)
        raise RuntimeError(f"模型文件旁存在未完成的断点文件，无法确认状态，已停止启动：{paths}")

    missing = [
        (category, relative)
        for category, relative in MODEL_FILES
        if not (root / "models" / relative).is_file()
        or not (
            is_below(root / "models" / relative, root)
            or is_xgc_image_link(root / "models" / relative)
            or is_public_model_link(root / "models" / relative)
        )
    ]
    if model_files_ready(root) and not XGC_IMAGE:
        print("[模型就绪] 8 个模型文件均已存在，跳过清单请求和权重校验", flush=True)
        return
    files_to_prepare = MODEL_FILES if XGC_IMAGE else missing

    workers = int(os.environ.get("TELA_DOWNLOAD_WORKERS", "8"))
    if not 1 <= workers <= 8:
        raise RuntimeError("TELA_DOWNLOAD_WORKERS 必须在 1 到 8 之间。")
    print(f"[模型准备] {len(missing)} 个模型文件缺失，读取下载所需的文件大小", flush=True)
    metadata = fetch_model_metadata()
    print(f"[模型准备] 检查或下载 {len(files_to_prepare)} 个模型文件 · 最多 {workers} 路并发", flush=True)
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(download_model_file, root, relative_path, metadata[relative_path])
            for _, relative_path in files_to_prepare
        ]
        for future in as_completed(futures):
            future.result()
    if XGC_IMAGE:
        sizes = {path: item["Size"] for path, item in metadata.items()}
        with tempfile.TemporaryDirectory(dir=root) as temp:
            staged = Path(temp) / manifest.name
            staged.write_text(json.dumps(sizes), encoding="utf-8")
            staged.replace(manifest)
    print(f"[模型就绪] 所需模型文件均已完整 · 用时 {time.monotonic() - started:.1f}s", flush=True)


def check_gpu_before_large_downloads() -> None:
    if shutil.which("nvidia-smi") is None:
        raise RuntimeError("找不到 nvidia-smi，GPU 当前未就绪。未开始下载大型权重。")
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
        check=True,
        capture_output=True,
        text=True,
    )
    first_gpu = result.stdout.splitlines()[0].split(",")
    if len(first_gpu) < 3:
        raise RuntimeError("无法读取 GPU 型号、显存和驱动信息。未开始下载大型权重。")
    name = first_gpu[0].strip()
    total_mib = float(first_gpu[1].strip())
    driver = first_gpu[2].strip()
    if total_mib < 5_500:
        raise RuntimeError(f"检测到 {name}，显存 {total_mib / 1024:.1f} GiB，低于 Tela 低显存模式的 6GB 级显卡范围。未下载权重。")
    full_info = subprocess.run(["nvidia-smi"], check=True, capture_output=True, text=True).stdout
    cuda_match = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", full_info)
    if cuda_match and tuple(map(int, cuda_match.group(1).split("."))) < (12, 8):
        raise RuntimeError(f"NVIDIA 驱动报告 CUDA {cuda_match.group(1)}，Tela 发布包要求 CUDA 12.8 或更高。未下载权重。")
    print(f"[GPU 检查] {name} · {total_mib / 1024:.1f} GiB · 驱动 {driver}", flush=True)


def ensure_data_paths(root: Path, relative_paths: list[str]) -> None:
    resolved_root = root.resolve()
    for relative in relative_paths:
        path = root / relative
        resolved_path = path.resolve()
        if not is_below(resolved_path, resolved_root) or is_protected_path(resolved_path):
            raise RuntimeError(f"数据目录 {path} 解析到受保护路径或安装目录之外，已停止执行。")


def warn(message: str) -> None:
    """缺依赖只记录并提示，不打断启动流程。"""
    print(f"[警告] {message}", flush=True)


def fallback_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="tela-h3-runtime-"))
    warn(f"没有可用的数据盘，改用临时目录 {root}；重启后需要重新下载权重。")
    return root


def start_server(env: dict[str, str], python_bin: Path) -> int:
    """启动页面服务并转发停止信号，这是唯一必须成功的步骤。"""
    print(f"[网页] 启动 7860 端口页面，模型数据目录：{env['TELA_DATA_ROOT']}", flush=True)
    print("[推理服务] 点击生成时按需加载模型；释放显存会卸载当前推理服务。", flush=True)
    child = subprocess.Popen(
        [str(python_bin), str(PACKAGE_DIR / "server.py")],
        env=env,
        cwd=PACKAGE_DIR,
    )

    def stop_child(signum: int, _frame: object) -> None:
        # 画布退出时会向 bootstrap 发送 SIGTERM，需要把停止信号转发给 server.py，避免留下孤儿进程。
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop_child)
    signal.signal(signal.SIGINT, stop_child)
    return child.wait()


def main() -> int:
    if not sys.platform.startswith("linux") or not Path("/proc/mounts").exists():
        warn("当前不是 Linux 服务器环境，自动安装会跳过；页面仍会尝试启动。")
    else:
        try:
            machine = os.uname().machine.lower()
            if machine not in {"x86_64", "amd64"}:
                warn(f"当前架构 {machine} 不在 Tela Linux x86_64 发布包支持范围，页面仍会启动。")
        except (AttributeError, OSError) as error:
            warn(f"无法读取 CPU 架构：{error}")

    try:
        root = choose_data_root()
    except Exception as error:  # noqa: BLE001 - 磁盘问题不该拦住页面
        warn(f"磁盘选择失败：{error}")
        root = fallback_root()

    env = os.environ.copy()
    env.update({
        "TELA_DATA_ROOT": str(root),
        "TELA_MODELS": str(root / "models"),
        "TELA_CACHE": str(root / "cache"),
        "TELA_OUTPUT_DIR": str(root / "output"),
        "TELA_UI_DATA": str(root),
        "TELA_UI_HOST": env.get("TELA_UI_HOST", "0.0.0.0"),
        "TELA_UI_PORT": env.get("TELA_UI_PORT", "7860"),
        "TELA_API_URL": env.get("TELA_API_URL", "http://127.0.0.1:8765"),
        "MODELSCOPE_CACHE": str(root / ".cache" / "modelscope"),
        "MODELSCOPE_ENDPOINT": MODELSCOPE_BASE_URL,
        "HF_HOME": str(root / ".cache" / "huggingface"),
        "HF_HUB_CACHE": str(root / ".cache" / "huggingface" / "hub"),
        "HUGGINGFACE_HUB_CACHE": str(root / ".cache" / "huggingface" / "hub"),
        "TRANSFORMERS_CACHE": str(root / ".cache" / "transformers"),
        "XDG_CACHE_HOME": str(root / ".cache"),
    })
    if is_protected_path(Path(env["TELA_DATA_ROOT"]).resolve()):
        warn("最终数据路径落在已保护的持久化或数据盘，改用临时目录继续。")
        root = fallback_root()
        env["TELA_DATA_ROOT"] = str(root)
        env["TELA_MODELS"] = str(root / "models")
        env["TELA_UI_DATA"] = str(root)
    try:
        ensure_data_paths(root, [
            "models", "cache", "output", ".cache", ".cache/modelscope",
            ".cache/huggingface", ".cache/transformers", "venv", "software", "downloads", "logs",
        ])
        for key in (
            "TELA_MODELS", "TELA_CACHE", "TELA_OUTPUT_DIR", "MODELSCOPE_CACHE",
            "HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE", "XDG_CACHE_HOME",
        ):
            Path(env[key]).mkdir(parents=True, exist_ok=True)
    except Exception as error:  # noqa: BLE001
        warn(f"创建运行目录失败：{error}，页面仍会启动。")

    # 以下每一步失败都只警告：页面先起来，缺什么由页面顶部提示条告诉用户。
    tela_bin: Path | None = None
    download_allowed = True
    try:
        check_gpu_before_large_downloads()
    except Exception as error:  # noqa: BLE001
        download_allowed = False
        warn(f"GPU 检查未通过，先不下载权重（页面照常启动）：{error}")

    try:
        tela_bin = install_tela(root)
        check_tela_binary(tela_bin)
        patch_presets(tela_bin)
    except Exception as error:  # noqa: BLE001
        warn(f"Tela 准备失败：{error}")
        tela_bin = None

    python_bin = Path(sys.executable)
    bin_dir: Path | None = None
    try:
        python_bin, bin_dir = install_python_dependencies(root)
    except Exception as error:  # noqa: BLE001
        warn(f"Python 依赖准备失败，改用系统解释器：{error}")

    if tela_bin is not None and download_allowed:
        try:
            download_models(root)
        except Exception as error:  # noqa: BLE001
            warn(f"权重下载未完成：{error}")
    elif tela_bin is None:
        warn("未安装 Tela，跳过权重下载。页面仍会启动，顶部提示条会列出缺失项。")
    else:
        warn("GPU 未就绪，跳过权重下载；环境就绪后重启即可自动补齐。")

    log_dir = root / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        warn(f"日志目录创建失败：{error}")
    if tela_bin is not None:
        env["TELA_BIN"] = str(tela_bin)
    env["TELA_LOG_PATH"] = str(log_dir / "tela.log")
    if bin_dir is not None:
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    if tela_bin is not None:
        env["PATH"] = f"{tela_bin.parent}:{env['PATH']}"
        try:
            run([str(tela_bin), "doctor", "--json"], env=env, cwd=root)
        except Exception as error:  # noqa: BLE001
            warn(f"Tela 自检未通过，仍继续启动页面：{error}")

    return start_server(env, python_bin)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - 兜底：把原因说清楚，不再静默退出
        print(f"\n[启动失败] {error}", file=sys.stderr, flush=True)
        raise SystemExit(1)
