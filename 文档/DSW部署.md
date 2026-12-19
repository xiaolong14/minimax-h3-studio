# DSW 部署

本页只记录阿里云 DSW 环境相关操作；共用功能与 API 接入见 [README](../README.md)。

以下命令在 DSW 的 Linux 终端执行。每个代码块对应一个操作，按说明整块复制即可执行。每个下载代码块均包含目录创建和完整下载参数。

## 1. 先创建目录

在 Notebook 中打开 Terminal，从任意目录执行下面整块命令。目录不存在时会自动创建，已有目录会直接复用。

```bash
mkdir -p /mnt/workspace/minimax/studio /tmp/tela-h3-runtime/downloads /tmp/tela-h3-runtime/models && \
cd /mnt/workspace/minimax && \
pwd && \
df -h /tmp
```

执行后当前目录应显示 `/mnt/workspace/minimax`。`df` 的 `Avail` 列是临时盘可用空间，八个模型文件合计约 **76 GiB**，首次安装前至少准备 **90 GiB 可用空间**。

| 内容 | 服务器路径 |
|---|---|
| 你上传的 Tela 安装包、操作文档 | `/mnt/workspace/minimax/` |
| H3 Studio 配套文件，共十二个 | `/mnt/workspace/minimax/studio/` |
| 次元创作代码（主入口） | `/mnt/workspace/minimax/studio/infinite-canvas/` |
| 次元创作工作区数据 | `/mnt/workspace/minimax/canvas-data/` |
| 校验清单、模型、依赖环境、缓存、生成视频 | `/tmp/tela-h3-runtime/` |

`/tmp` 是临时目录，实例停止或切换后要重新确认文件是否还在。

## 2. 放好安装包和配套代码

服务器已有 **Tela v0.5.25** 的解压程序或安装包时，直接复用，只上传有改动的 Studio 文件。启动器先找运行目录内已安装的同版本程序，再查安装缓存、`/mnt/workspace/minimax/studio/resource/`、`/mnt/workspace/minimax/resource/` 和 `/mnt/workspace/minimax/`。支持官方文件名、带 CUDA 构建的 `tela-linux-x86_64-cu134.tar.gz`、带版本的 `tela-linux-x86_64-v0.5.25-cu134.tar.gz` / `tela-linux-x86_64-v0.5.25.tar.gz` 和本地备用包的 `tela-linux-x86_64 .tar.gz`。放在其他目录时可设置 `TELA_ASSET_PATH` 为服务器上的绝对文件路径。

缺包时启动器从 GitHub 下载。服务器访问 GitHub 较慢时，可以从本地 `代码/resource/` 上传一次到 `/mnt/workspace/minimax/`。校验、解压和运行都在 GPU 服务器上完成。启动器使用内置的官方 SHA-256 校验 v0.5.25 cu134 安装包并保留原包。[官方 cu134 安装包](https://github.com/sfumato-ai/tela/releases/download/v0.5.25/tela-linux-x86_64-cu134.tar.gz)

把本地 `代码/` 中的十二个配套文件上传到 Notebook 的 `/mnt/workspace/minimax/studio/`，使 `start.sh`、`bootstrap.py`、`doctor.sh`、`server.py`、`applog.py`、`preflight.py`、`inference_profiles.py`、`index.html`、`studio.css`、`studio.js`、`video_api.py` 和 `video_jobs.py` 都在同一层。`portal.py` 仅在需要把监听在 127.0.0.1 的服务包装成对外端口时使用（见 [AutoDL部署.md](AutoDL部署.md)），DSW 直连不需要。

### Tela 放在哪里

Tela 不随 Studio 代码提交，本地备用包和服务器上的安装位置分开记录：

| 内容 | 位置 |
|---|---|
| 本地备用安装包（当前） | `MimaxH3-Studio/代码/resource/tela-linux-x86_64-v0.5.25-cu134.tar.gz`（约 478 MiB，SHA-256 `62d5e86b...`） |
| 本地备用安装包（回滚） | `MimaxH3-Studio/代码/resource/tela-linux-x86_64-v0.5.8-cu134.tar.gz`（约 460 MiB，SHA-256 `ab84b671...`） |
| 服务器安装包缓存 | `/tmp/tela-h3-runtime/downloads/tela-linux-x86_64-v0.5.25.tar.gz`（cu134 包） |
| 解压后的 Tela | `/tmp/tela-h3-runtime/software/tela-v0.5.25/` 下的 `tela` 可执行文件 |
| Python 运行环境 | `/tmp/tela-h3-runtime/venv/` |
| 模型权重 | `/tmp/tela-h3-runtime/models/` |
| 生成成片 | `/tmp/tela-h3-runtime/output/` |
| 启动与 Tela 日志 | `/tmp/tela-h3-runtime/logs/` |

启动器按校验和复用安装包，校验不通过的文件会跳过。服务器已有同版本 Tela 时只同步代码，不再上传安装包。

### 上传次元创作

把本地 `代码/infinite-canvas/` 整个目录（不含 `node_modules`）上传到 `/mnt/workspace/minimax/studio/infinite-canvas/`。它和 `server.py` 同级，启动时才能自动找到 H3 Studio。

## 3. 一次下载全部模型权重

完成第 2 步的代码准备后，从任意目录复制执行下面整块命令。CPU、GPU 实例均可使用，一次提交全部八个权重，使用 **8 路并行下载**，总大小约 **76 GiB**。

以下模型大小按 2026-12-05 的 ModelScope 公开文件清单记录。下载时会按预期字节数确认文件完整，不读取已有权重做 SHA-256。

| 模型文件 | 字节数 | 大小 |
|---|---:|---:|
| `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | 20,970,379,616 | 19.53 GiB |
| `minimax_h3_ref2va_pruned_int8_convrot.safetensors` | 20,970,379,616 | 19.53 GiB |
| `qwen3vl_32b_minimax_h3_int8_convrot.safetensors` | 27,141,342,152 | 25.28 GiB |
| `minimax_h3_video_vae_fp16.safetensors` | 5,207,808,496 | 4.85 GiB |
| `minimax_h3_video_vae_int8_convrot.safetensors` | 2,811,065,184 | 2.62 GiB |
| `minimax_h3_audio_vae_fp32.safetensors` | 605,254,808 | 577.22 MiB |
| `pika_h3_flex_fl2va_v1_bf16.safetensors` | 1,956,172,304 | 1.82 GiB |
| `pika_h3_flex_ref2va_v1_bf16.safetensors` | 1,956,172,304 | 1.82 GiB |
| **合计** | **81,618,574,480** | **76.01 GiB** |

- 自动创建目录，模型保存到 `/tmp/tela-h3-runtime/models/`。
- 已有模型文件按存在状态复用。缺少的文件会下载，未完成的 `.part` 文件会续传；下载未达到预期大小时直接报错，Studio 不会启动。
- 终端显示总进度、已接收/总大小（MiB）和速度（MiB/s）。收到预期字节数后才会将下载文件改为正式权重文件名。
- 已有正式文件与 ModelScope 记录的预期大小不符时会报错并保留文件，具体原因写入 `/tmp/tela-h3-runtime/logs/models-download.log`。

```bash
(
  set -e
  mkdir -p /mnt/workspace/minimax/studio /tmp/tela-h3-runtime/models /tmp/tela-h3-runtime/logs
  cd /mnt/workspace/minimax/studio
  if [ ! -s bootstrap.py ]; then
    echo "请先上传 bootstrap.py 到 /mnt/workspace/minimax/studio/，然后重新执行。"
    exit 1
  fi

  TELA_DATA_ROOT="/tmp/tela-h3-runtime" \
  TELA_DOWNLOAD_WORKERS=8 \
  MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION="${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  python3 -u - <<'PY'
import os
import signal
import subprocess
import sys
import time
import bootstrap

root = bootstrap.choose_data_root()
metadata = bootstrap.fetch_model_metadata()
total = sum(int(item["Size"]) for item in metadata.values())
log_path = root / "logs/models-download.log"

def size(path):
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0

def received_bytes():
    return sum(min(int(item["Size"]), max(size(root / "models" / name),
        size(root / "models" / (name + ".part")))) for name, item in metadata.items())

print(f"共 {len(metadata)} 个权重，{total / 1024**3:.2f} GiB，8 路并行。正在检查已有文件。")
command = "from pathlib import Path; import bootstrap; bootstrap.download_models(Path('/tmp/tela-h3-runtime'))"
previous, sampled_at = received_bytes(), time.monotonic()
with log_path.open("w", encoding="utf-8") as log:
    process = subprocess.Popen([sys.executable, "-u", "-c", command], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        while process.poll() is None:
            time.sleep(1)
            current, now = received_bytes(), time.monotonic()
            speed = max(0, current - previous) / (now - sampled_at) / 1024**2
            percent = current / total * 100
            bar = "#" * int(percent / 5) + "-" * (20 - int(percent / 5))
            print(f"\r[{bar}] {percent:6.2f}%  {current / 1024**2:,.1f}/{total / 1024**2:,.1f} MiB  {speed:,.1f} MiB/s", end="", flush=True)
            previous, sampled_at = current, now
    except KeyboardInterrupt:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        process.wait()
        raise SystemExit("\n已中断，可重新执行本代码块续传。")
print()
if process.returncode:
    print(log_path.read_text(encoding="utf-8")[-6000:])
    raise SystemExit(f"下载未完成，请检查日志 {log_path}，修复后重新执行。")
print("全部模型文件已就绪。")
PY
)
```

这块命令复用本项目 `bootstrap.py` 的模型清单和下载逻辑。它会准备文生、图生、多参考所需的主模型、文本编码器、VAE 和 Pika LoRA。Tela 和 Python 环境由第 4 节的启动命令准备。

其他已核实文件的大小如下。Tela 安装包的大小及 SHA-256 已和官方发布文件核对。

| 文件 | 字节数 | 大小 |
|---|---:|---:|
| `tela-linux-x86_64-cu134.tar.gz`（v0.5.25） | 501,399,596 | 478.17 MiB |
| `SHA256SUMS.txt` | 随 release 附带 | — |

## 4. 下载完成后启动页面

全部权重下载完成后，确认 GPU 实例正在运行，从任意目录执行下面整块命令。它会创建并进入代码目录，检查十二个配套文件和安装包，然后检查模型文件并启动。缺少文件时会显示具体路径并下载所需权重。旧命令若还在运行，先按 Ctrl+C 停止，再执行新命令。Studio 在这里是次元创作的视频渲染服务；日常主入口按第 5 节部署次元创作。需要启用第三方 API 时，先在同一个终端执行第 9 节的密钥配置块。

```bash
(
  set -e
  mkdir -p /mnt/workspace/minimax/studio /tmp/tela-h3-runtime/downloads
  cd /mnt/workspace/minimax/studio

  for file in start.sh bootstrap.py doctor.sh server.py applog.py preflight.py inference_profiles.py index.html studio.css studio.js video_api.py video_jobs.py; do
    if [ ! -s "$file" ]; then
      echo "缺少代码文件 /mnt/workspace/minimax/studio/$file，请先同步配套代码。"
      exit 1
    fi
  done

  TELA_DATA_ROOT="/tmp/tela-h3-runtime" \
  TELA_DOWNLOAD_WORKERS=8 \
  TELA_VRAM_BUDGET="${TELA_VRAM_BUDGET:-auto}" \
  MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION="${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  bash ./start.sh
)
```

看到「复用已校验的 Tela v0.5.25 安装包」时，启动器正在从服务器本地文件解压。已安装的同版本可执行文件会直接复用。

之后启动器安装缺少的运行依赖。八个模型文件都存在时直接复用并启动，跳过 ModelScope 清单请求和权重读取。缺少模型时只获取下载所需的文件大小，并行下载缺失文件。下载中断会保留 `.part` 供下次续传；文件未达到完整字节数时会报错停止，不启动 Studio。准备完成后，从 Notebook 的 **7860 端口代理**打开页面，状态显示“待命 · 点击生成时加载”。首次点击生成才启动 Tela 并加载模型。更改预算、Spark 或主模型时会重启推理进程。文生与图生可复用同一 FL2VA 进程。

第 3 节批量下载会把详细进度写入 `logs/models-download.log`。终端总进度显示 100% 后，启动器还会核对本次新下载文件的预期字节数，并以正式文件名保存。已有文件采用快速复用，不逐字节读取或计算 SHA-256。

运行需要 Linux x86_64、glibc 2.35 或更新版本、Tela 支持的 NVIDIA GPU，以及支持 CUDA 12.8 或更高版本的驱动。可用 `getconf GNU_LIBC_VERSION` 检查运行库。启动器允许 6GB 级及以上显卡进入低显存流程。主机内存、具体画幅和时长以实际生成验证为准。

### 已部署实例更新代码

1. 等页面上的生成任务全部完成，更新期间暂停提交新任务。
2. 在 Notebook 文件浏览器打开 `/mnt/workspace/minimax/studio/`，同步本次改动的代码。升级到 v0.5.25 时需要同步 `bootstrap.py`、`server.py`、`preflight.py`、`video_api.py`、`index.html`、`studio.js`；`inference_profiles.py` 本次未改动但需保持原有版本。使用 AnyFlow 四步时还要准备两个适配器到 `models/loras/`，使用社区武戏档位时按 [武戏社区模型下载指南](武戏社区模型下载指南.md) 准备权重。Tela v0.5.23 起 `tela serve` 默认关闭 `/render`，新版 `server.py` 启动时会加 `--allow-legacy-render` 显式开启，因此 `server.py` 与 Tela 版本要一起更新。升级步骤与验收用例见 [Tela v0.5.25 升级验证清单](<Tela v0.5.25升级验证清单.md>)。大包已有就直接复用。服务会沿用临时盘现有任务记录、素材和成片。
3. Studio 仍在 7860 运行时，从任意目录执行下面整块命令。它会先准备当前版本的 Tela，再复用现有 Python 环境、权重与任务库重启。首次启动或临时环境已清空时，使用本节上方的完整启动命令。

```bash
TELA_VRAM_BUDGET="${TELA_VRAM_BUDGET:-auto}" python3 - <<'PY'
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

studio = Path("/mnt/workspace/minimax/studio")
runtime = Path("/tmp/tela-h3-runtime")
server = studio / "server.py"
python = runtime / "venv/bin/python"
modules = (server, studio / "applog.py", studio / "preflight.py", studio / "inference_profiles.py", studio / "bootstrap.py", studio / "video_api.py", studio / "video_jobs.py")
frontend = tuple(studio / name for name in ("index.html", "studio.css", "studio.js"))
if not all(path.is_file() for path in (*modules, *frontend, python)):
    raise SystemExit("缺少配套代码或虚拟环境，请检查上传文件和临时盘。")
for module in modules:
    compile(module.read_bytes(), str(module), "exec")

listener = subprocess.check_output(["ss", "-Hltnp", "sport = :7860"], text=True)
pids = set(re.findall(r"pid=(\d+)", listener))
if len(pids) != 1:
    raise SystemExit("无法确认唯一的 7860 服务进程，请检查监听状态。")
pid = int(pids.pop())
proc = Path(f"/proc/{pid}")
argv = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
command = [os.fsencode(python), os.fsencode(server)]
if argv not in (command, [command[0], b"-u", command[1]]):
    raise SystemExit("7860 当前进程与本文的 Studio 启动配置不符。")
env = dict(entry.split(b"=", 1) for entry in (proc / "environ").read_bytes().split(b"\0") if b"=" in entry)
if env.get(b"TELA_UI_DATA") != os.fsencode(runtime):
    raise SystemExit("当前 Studio 使用了其他数据目录，请先核对启动配置。")
budget = os.environb[b"TELA_VRAM_BUDGET"].strip().lower()
if budget not in {b"6gb", b"8gb", b"12gb", b"16gb", b"auto"}:
    raise SystemExit("显存预算须为 6gb、8gb、12gb、16gb 或 auto。")
env[b"TELA_VRAM_BUDGET"] = budget
for name in (b"TELA_VIDEO_API_KEY", b"TELA_API_EXPORT_TOKEN", b"TELA_MAX_PENDING_JOBS"):
    if name in os.environb:
        env[name] = os.environb[name]
capacity = env.get(b"TELA_MAX_PENDING_JOBS", b"1000")
if not capacity.isdigit() or not 1 <= int(capacity) <= 100000:
    raise SystemExit("TELA_MAX_PENDING_JOBS 须为 1–100000 的整数。")

health_url = "http://127.0.0.1:7860/api/health"

sys.path.insert(0, str(studio))
from bootstrap import check_tela_binary, install_tela

binary = install_tela(runtime)
previous_binary = env.get(b"TELA_BIN")
env[b"TELA_BIN"] = os.fsencode(binary)
if previous_binary != env[b"TELA_BIN"]:
    check_tela_binary(binary)
    env[b"PATH"] = os.fsencode(binary.parent) + b":" + env.get(b"PATH", b"/usr/bin:/bin")
    subprocess.run([str(binary), "doctor", "--json"], cwd=runtime, env=env, check=True)

with urlopen(health_url, timeout=5) as response:
    health = json.load(response)
    if health["state"] not in {"idle", "ready"} or health.get("pending_jobs", 0):
        raise SystemExit("还有排队或执行中的任务，请等任务结束后再重启。")

log_path = runtime / "logs/studio-restart.log"
log_path.parent.mkdir(parents=True, exist_ok=True)
os.kill(pid, signal.SIGINT)
for _ in range(80):
    if not subprocess.check_output(["ss", "-Hltn", "( sport = :7860 or sport = :8765 )"]).strip():
        break
    time.sleep(0.5)
else:
    raise SystemExit("旧服务端口尚未释放，请检查 Studio 和 Tela 日志。")

with log_path.open("ab") as log:
    process = subprocess.Popen(
        [str(python), "-u", str(server)], cwd=studio, env=env,
        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
for _ in range(20):
    if process.poll() is not None:
        raise SystemExit(f"Studio 进程退出，请查看 {log_path}")
    try:
        with urlopen(health_url, timeout=2) as response:
            health = json.load(response)
        if health.get("ok") and health.get("data_root") == str(runtime):
            print(f"Studio 已启动，状态 {health['state']}，日志 {log_path}")
            break
    except OSError:
        pass
    time.sleep(0.5)
else:
    raise SystemExit(f"未收到预期健康响应，请查看 {log_path}")
PY
```

看到 `Studio 已启动，状态 idle` 后刷新 7860 页面。先用默认的横屏 480P、约 3 秒、自动显存预算生成一条文生视频，确认能看到成片预览。启动和快速重启命令都接受终端中显式设置的 `TELA_VRAM_BUDGET`。

## 5. 部署次元创作（主入口）

次元创作是日常主入口，H3 Studio 只作为它的本地视频渠道。DSW 上保留两个端口：Studio 用 7860，次元创作用 7861。7861 为主入口，7860 仅用于 H3 生成与排查。

### 安装 Node 与 pnpm

DSW 镜像已提供 Node 22 时跳过安装。`node -v` 低于 v22 或命令不存在时，在终端执行：

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
apt-get install -y nodejs
```

然后启用项目使用的 pnpm 版本：

```bash
corepack enable
corepack prepare pnpm@12.6.0 --activate
node -v && pnpm -v
```

需要 `node -v` 显示 v22 或更新版本，`pnpm -v` 显示 12.6.0。npm 访问慢时，可先执行 `npm config set registry https://registry.npmmirror.com`。

### 安装依赖并构建

```bash
cd /mnt/workspace/minimax/studio/infinite-canvas
pnpm install
pnpm build:cli
```

构建完成后生成 `apps/cli/dist/index.js`。以后修改工作台界面或服务代码，都要重新执行 `pnpm build:cli`。

### 启动前自检

`代码/doctor.sh` 会检查 Python、Tela、GPU、磁盘，以及次元创作需要的 Node 22、pnpm、`node_modules` 和 `apps/cli/dist/index.js`。构建完成后先执行：

```bash
bash /mnt/workspace/minimax/studio/doctor.sh
```

「次元创作」一段必须全部通过；首次启动前 Tela、7860 和 7861 显示警告是正常的。只想确认次元创作能否启动时，用：

```bash
bash /mnt/workspace/minimax/studio/doctor.sh --check-canvas
```

该模式只检查 Node、pnpm、依赖目录和 CLI 构建产物，失败时会返回非零退出码，可直接放进启动脚本。

### 启动

先按第 4 节启动 Studio，确认 `http://127.0.0.1:7860/api/health` 正常，再启动次元创作。`H3_STUDIO_AUTOSTART=0` 让次元创作复用已运行的 Studio，避免重复启动；即使设为 `1`，CLI 也会走 `bootstrap.py`，不会再用裸 `server.py` 拉起缺少 Tela 环境的实例。

次元创作默认只监听 `127.0.0.1`。DSW 的 `/proxy/7861/` 是外部代理，必须用 `INFINITE_CANVAS_HOST=0.0.0.0` 才能连上；`INFINITE_CANVAS_ALLOWED_HOSTS` 控制 Host 白名单和同源校验，调试可设为 `*`，固定域名时改成实际域名（逗号分隔）。`*` 会同时放开 CSRF 同源保护，只适合受控环境。

```bash
cd /mnt/workspace/minimax/studio/infinite-canvas
INFINITE_CANVAS_HOST=0.0.0.0 \
INFINITE_CANVAS_ALLOWED_HOSTS='*' \
H3_STUDIO_AUTOSTART=0 \
node apps/cli/dist/index.js serve \
  --port 7861 \
  --data-dir /mnt/workspace/minimax/canvas-data
```

终端出现「次元创作」和「打开地址：http://127.0.0.1:7861」即启动成功。需要后台常驻时：

```bash
cd /mnt/workspace/minimax/studio/infinite-canvas
nohup env INFINITE_CANVAS_HOST=0.0.0.0 INFINITE_CANVAS_ALLOWED_HOSTS='*' H3_STUDIO_AUTOSTART=0 node apps/cli/dist/index.js serve \
  --port 7861 --data-dir /mnt/workspace/minimax/canvas-data \
  > /mnt/workspace/minimax/canvas.log 2>&1 &
```

### 打开与渠道

- 主入口：Notebook 的 **7861 端口代理**，即 `https://<实例地址>/proxy/7861/`。
- H3 Studio：`https://<实例地址>/proxy/7860/`，只在排查或单独使用时打开。
- 首次进入次元创作，打开「设置 → 渠道」，确认已有「MiniMax H3 Studio（本地）」、地址 `http://127.0.0.1:7860/v1`，以及 `minimax-h3-t2v`、`minimax-h3-i2v`、`minimax-h3-r2v` 三个模型。本地模式由服务端转发模型请求，保留回环地址即可，不要改成需要 DSW 登录态的代理地址。
- 在首页选「视频创作」，用 `minimax-h3-t2v` 提交一条 480P、约 3 秒的测试任务，确认任务、预览和下载正常。

### 更新

```bash
cd /mnt/workspace/minimax/studio/infinite-canvas
# 同步改动的代码后
pnpm install
pnpm build:cli
# 停止旧进程，再重新执行上面的启动命令
```

## 6. 单独下载文件，显示进度条

CPU 或 GPU 实例均可执行。以下代码块使用绝对路径，从任意目录复制执行即可，所需目录会自动创建。每个文件一个代码块，进度条显示 **百分比、已下载大小、速度、剩余时间**，中断后重新执行同一块即可续传。

**文生、图生主模型 FL2VA INT8**

```bash
mkdir -p /tmp/tela-h3-runtime/models/diffusion_models && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=diffusion_models%2Fminimax_h3_fl2va_pruned_int8_convrot.safetensors"
```

**多参考图主模型 Ref2VA INT8**

```bash
mkdir -p /tmp/tela-h3-runtime/models/diffusion_models && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=diffusion_models%2Fminimax_h3_ref2va_pruned_int8_convrot.safetensors"
```

**共用文本编码器 Qwen3-VL INT8**

```bash
mkdir -p /tmp/tela-h3-runtime/models/text_encoders && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=text_encoders%2Fqwen3vl_32b_minimax_h3_int8_convrot.safetensors"
```

**视频 VAE FP16**

```bash
mkdir -p /tmp/tela-h3-runtime/models/vae && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/vae/minimax_h3_video_vae_fp16.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=vae%2Fminimax_h3_video_vae_fp16.safetensors"
```

**视频 VAE INT8**

```bash
mkdir -p /tmp/tela-h3-runtime/models/vae && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/vae/minimax_h3_video_vae_int8_convrot.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=vae%2Fminimax_h3_video_vae_int8_convrot.safetensors"
```

**音频 VAE FP32**

```bash
mkdir -p /tmp/tela-h3-runtime/models/vae && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/vae/minimax_h3_audio_vae_fp32.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=vae%2Fminimax_h3_audio_vae_fp32.safetensors"
```

**FL2VA 对应的 Pika 加速 LoRA**

```bash
mkdir -p /tmp/tela-h3-runtime/models/loras && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/loras/pika_h3_flex_fl2va_v1_bf16.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=loras%2Fpika_h3_flex_fl2va_v1_bf16.safetensors"
```

**Ref2VA 对应的 Pika 加速 LoRA**

```bash
mkdir -p /tmp/tela-h3-runtime/models/loras && \
wget --continue --tries=5 --timeout=30 --no-verbose --show-progress \
  --progress=bar:force:noscroll \
  --header="X-Aliyun-Region-Id: ${MODELSCOPE_DOWNLOAD_INTRA_CLOUD_REGION:-${INTRA_CLOUD_ACCELERATION_REGION:-cn-hangzhou}}" \
  --output-document="/tmp/tela-h3-runtime/models/loras/pika_h3_flex_ref2va_v1_bf16.safetensors" \
  "https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo?Revision=master&FilePath=loras%2Fpika_h3_flex_ref2va_v1_bf16.safetensors"
```

上面的地域默认值适用于本次杭州 DSW，其他地域应按实例配置调整。正式启动时，`bootstrap.py` 按文件存在状态复用已有模型，缺失模型才下载，并按预期字节数确认新下载完整。CPU 实例使用这组命令下载，启动页面的脚本会先检查 GPU。

## 7. 已验证的经验

| 遇到的问题 | 原因与处理 |
|---|---|
| ModelScope 下载慢 | 请求缺少地域头时曾走公网 CDN。加入 `X-Aliyun-Region-Id: cn-hangzhou` 后，同一文件实测从约 **0.9 MB/s** 提升到 **18.2 MB/s**。速度随实例和时段变化。 |
| Tela 安装包下载慢 | GitHub 直连曾遇到慢速、SSL 和超时，代理曾测得约 **0.4 MB/s**。服务器缺包时可从本地 `代码/resource/` 上传一次。 |
| 自动启动 H3 报 `[Errno 2] ... 'tela'` | 画布 CLI 曾直接执行 `server.py`，没有经过 `bootstrap.py`，所以 `TELA_BIN`、模型目录和 `PATH` 都没设置。新版已改为自动执行 `bootstrap.py`；手动启动时用 `bash 代码/start.sh`，并保持 `TELA_DATA_ROOT=/tmp/tela-h3-runtime`。 |
| 已有安装包，启动器仍从 GitHub 获取 | 检查服务器路径是否在第 2 节的查找范围，或设置 `TELA_ASSET_PATH`。日志出现 SHA-256 不匹配时，核对已有包的版本与完整性。 |
| curl 一直显示 `0%` | 下载不足 1% 时取整。第 3 节提供全部权重的总进度，第 6 节提供单个文件的 Wget 进度条。 |
| 终端出现 `>` 等待补充输入 | 先按 Ctrl+C 回到正常命令提示符，再复制完整代码块执行。 |
| CPU 下载后切回 GPU | 两个实例的 `/tmp` 是否共享尚未确认，切换后先检查文件。 |
| 想节省 GPU 使用时间 | 先用 CPU 处理下载，确认文件可用后再进行 GPU 推理测试。 |
| 旧版生成返回 504 | 同步请求等待生成完成时，DSW 网关先关闭连接。实例上一次横屏 480P 测试仍生成了 864×480、3.04 秒的 MP4，后台记录生成耗时约 101.8 秒，返回结果时因连接已断报 `BrokenPipeError`。遇到该现象，先查 Studio 日志和临时输出目录，再决定是否重试。 |
| 次元创作 7861 打不开 | 先运行 `bash /mnt/workspace/minimax/studio/doctor.sh`，确认 Node 22、`node_modules` 和 `apps/cli/dist/index.js`；再查 `/mnt/workspace/minimax/canvas.log`。DSW 的入口地址要使用 `/proxy/7861/`。 |
| 次元创作拉取模型失败 | 先确认 Studio 的 `http://127.0.0.1:7860/api/health` 和 `/v1/models` 正常；渠道地址保留 `http://127.0.0.1:7860/v1`，由实例内服务端转发请求。 |

此前 GPU 实例中的八个权重已全部下载并通过 SHA-256 校验，共 **81,618,574,480 字节**。切换实例后需重新确认临时目录中的文件。

DSW `dsw-2467243`（NVIDIA A10）复用临时盘权重和 Python 环境重启 Studio。新版云端默认横屏 480P、约 3 秒、自动显存预算，已检查横竖 1080P 选项及自定义宽高控件。1080P 成片仍待 GPU 实测。

| 横屏 480P 文生实测 | 冷启动总耗时（含加载） | 采样 | 成片 |
|---|---:|---:|---|
| 新版默认 6GB | 103.4 秒 | 31.1 秒 | 864×480、73 帧、3.04 秒 |
| 此前 16GB | 102.4 秒 | 25.1 秒 | 864×480、73 帧、3.04 秒 |

两次均使用 FL2VA INT8、Pika 和 Spark。6GB 实测成功预览，视频位于 `/tmp/tela-h3-runtime/output/h3_6b1bf9a82f16c448.mp4`。此前 16GB 实测也验证了刷新同一标签后恢复任务，待命和生成结束时整卡显存快照分别约 0.2 GiB、15.5 GiB，总量为 22.5 GiB。

## DSW A10 部署验证

- 2026-12-05 在 `dsw-2469176` 启动新版 Studio。杭州 OSS 内网八路下载并校验 8 个权重，合计 81,618,574,480 字节，用时 431.7 秒。权重在 `/tmp/tela-h3-runtime/models/`。
- 文生 API 使用 Pika 8 步和 6GB 预算，H.264 成片 864×480、3.000 秒、72 帧。提交到成片约 173 秒，Tela 渲染 114.3 秒，其中采样 41.8 秒。验证了模型列表、Bearer 鉴权、排队取消和 MP4 Range 下载。长片和续片仍需 GPU 实测。
- Notebook 页面入口：次元创作在实例地址下的 `/proxy/7861/`，H3 Studio 在 `/proxy/7860/`。无 DSW 登录会话时，即使提供 Studio API Key，网关也会返回 302。实例内调用 Base URL 为 `http://127.0.0.1:7860/v1`。本次 API Key 保存于 `/tmp/tela-h3-runtime/studio-api.key`，权限为 600。启动日志和测试日志在同一运行目录的 `logs/`。
- 2026-12-05 验证任务计时和内存面板。A10 默认六步和 6GB 预算生成 864×480、73 帧、3.04 秒视频，冷启动总耗时 167 秒，Tela 渲染 103.3 秒。刷新页面后计时继续更新，完成后冻结。生成期间观测到系统内存 18.6 / 28.0 GiB。
