# 经验与纠正

## ModelScope DSW 下载

Tela × MiniMax H3 在 DSW 使用 `X-Aliyun-Region-Id` 请求对应地域的 OSS 内网下载地址。未带地域头时曾走公网 CDN，速度明显下降。模型下载命令、测速和排障经验记录在 [DSW 部署文档](../文档/DSW部署.md)。模型、缓存和输出使用 `/tmp`，切换 CPU/GPU 实例时需核实临时目录是否共享。

Tela 安装包的官方文件名不含版本，复用前靠该版本官方 SHA-256 核对。本地备用包统一改为带版本号命名：当前 `tela-linux-x86_64-v0.5.25-cu134.tar.gz`，回滚 `tela-linux-x86_64-v0.5.8-cu134.tar.gz`；启动器仍兼容旧的带空格文件名 `tela-linux-x86_64 .tar.gz`。已有包的复用规则见 [DSW 部署文档](../文档/DSW部署.md#2-放好安装包和配套代码)。

官方 v0.5.1 Linux 包内的 FFmpeg 动态库依赖 glibc 2.35。服务器报 `GLIBC_2.35 not found` 时先用 `getconf GNU_LIBC_VERSION` 检查基础镜像。启动器在模型下载前执行 `tela --version`，可以尽早定位运行库问题。

DSW 的 `/proxy/7860/` 路径使用阿里云登录会话。无登录会话的客户端只带 Studio API Key 请求，网关实测返回 302。Studio 网页的 API 和视频地址应相对于页面路径解析，才能保留 Notebook 代理前缀。实例内可通过 `http://127.0.0.1:7860/v1` 使用 Studio Bearer 鉴权，见 [配套资产 README 的 API 接入](../README.md#接入-openai--sora-视频-api)。

## 仙宫云部署和镜像

2026-12-07 新实例缺少 Tela v0.5.1 时，完整 GitHub Release 下载以 TLS EOF 失败。将本地官方校验通过的压缩包上传到运行目录后，SHA-256 校验和安装均成功；压缩包在安装完成后删除。

仙宫云曾实测 ModelScope 公网八路下载并校验 76.01 GiB 权重，用时 935.1 秒。该实例的 GitHub Release 直连短测约 0.15 MiB/s，并出现 TLS 超时，安装包续传上传实测 3.99 MiB/s。实例卡片的自定义服务通过私有镜像配置，操作见 [仙宫云部署文档](../文档/仙宫云部署.md)。

从镜像部署的实例可能将大模型和 Tela 二进制映射到 `/.xgcos/.links` 的只读文件。保存源实例时的启动验证覆盖不到这个变化。原启动脚本因此拒绝模型路径，端口 7860 返回 502。仙宫云开机脚本启用 `TELA_XGC_IMAGE=1` 后，可读取指定只读链接并恢复 Tela 可执行文件。首次启动根据 ModelScope 文件大小生成 `models-manifest.json`，已验证同一实例重启后可根据清单复用只读权重，网页随开机自动恢复。

已发布镜像从旧系统快照部署时仍会运行旧启动脚本，实例中的修复需要重新储存并更新镜像才能发给后续用户。已在旧快照新部署的实例上复现 502，替换启动文件后验证公网主页和实际出片。验收镜像时从更新后的快照新建实例，通过实例卡片入口检查主页与生成流程。

仙宫云平台 API 提供实例启停与异步储存私有镜像，作者更新社区镜像需从公共或私有镜像部署用于储存的源实例。操作入口见 [仙宫云部署文档](../文档/仙宫云部署.md)。

通过 SSH 非交互会话重启 Studio 时，直接 `nohup` 的后台进程会随会话关闭收到停止信号，日志显示「收到停止信号」。用 `setsid /scripts/start.d/tela-h3.sh </dev/null >/dev/null 2>&1 &` 让服务进入独立会话，再另开会话轮询 `/api/health`。`pkill -f` 匹配 `server.py` 时会连执行命令的 shell 一起匹配，模式写成 `[s]tudio/server.py` 可避免误杀自身。

## H3 模型启动

`download_models()` 对已存在的八个模型文件直接复用，不读取权重或计算 SHA-256。缺少文件时才获取 ModelScope 清单并下载缺失项；下载和断点续传以预期文件大小作为完整条件，未收齐时保留 `.part` 并停止启动。旧版脚本会对已有权重完整计算哈希，升级 `bootstrap.py` 后避免约 76 GiB 的启动读取。操作与日志说明见 [DSW 部署文档第 4 节](../文档/DSW部署.md#4-下载完成后启动页面)。

基础 `MODEL_FILES` 的八个文件不含两个 AnyFlow 2.0 适配器。AutoDL 公共库挂载流程只覆盖这八个文件，因此默认 Pika 可直接使用，切 AnyFlow 前必须另下 t2va / ref2va 两个约 2.78 GB 文件；2026-12-12 已在 AutoDL 部署文档第 2.5 节补齐下载和 safetensors 头校验。

网页作品库原先只筛选 `api=0` 任务，且只接受 `h3_*.mp4`，所以 API Key 任务完成后不会出现。现在网页任务、作品库、作品详情和批量下载共用两类任务，API 作品使用 `video_<job_id>.mp4`。API 上传和页面上传都保存原始文件名元数据，详情按 `payload.refs` 保留混合参考素材的提交顺序。

## Tela 显存预算

UI 只读验收可以使用静态 `index.html` 加无头浏览器，不需要加载 GPU 服务。检查页面时要同时验证脚本引用的 ID 是否都存在，避免仅凭截图确认视觉结果。重构样式时保留原基础重置与布局规则，再在文件末尾覆盖主题变量和组件样式，否则静态页面会退回浏览器默认布局。

旧页面启动前主动加载 FL2VA，且只指定 INT8，没有传 `--vram-budget`，走 auto 不能代表 6GB 预算模式。官方 v0.4.3 的内存规划器按可用显存与预算选择常驻块，其他权重通过主机内存和 PCIe 流式加载；低显存不等于 INT8 文件变小，也不能只凭静态空闲显存判断推理一定成功或失败。A10 截图的 96% 是整卡当前显存占用，不是 GPU 运算利用率，MB/1024 的显示应使用 GiB。

本地实现已改为按需加载、预算可选及进程级卸载；入口、作者 6GB 案例来源、更新步骤与真实 GPU 验证边界统一记在配套资产 README 的共用功能与 [DSW 部署文档](../文档/DSW部署.md)。启动检查不能继续硬性要求 24GB，否则会拦截已经提供的低显存预算入口。480P 降低像素相关工作区开销，不能代替权重驻留预算。

Tela v0.5.25 的 `auto` 不是固定 24G：`libtela.so` 的 `tela::vram::usable_bytes` 实时读 `cudaMemGetInfo` 并与 NVML 取较小值、加回自身占用，按可用显存留安全余量（≤8 GiB 留 1/16，更大留 512 MiB，低于 128 MiB 返回 0），`assuming 24 GiB` 只在 CUDA/NVML 查询失败时兜底。日志里的 `peak_vram=24.22GiB` 是单次渲染的实测峰值，不代表预算上限；同一台 31.4 GiB 的 RTX 5090 D 上打斗 V2 任务峰值到 28.92 GiB（29,516 MiB），`resident=50/50`。排查 `--vram-budget auto` 是否被限制时看 `tela.log` 的 `peak_vram`/`vram_plan` 与 `nvidia-smi` 实占，不要拿空闲常驻约 24.8 GB 或单次峰值当上限。Studio 与次元创作界面目前只有自动/6/8/12/16gb 选项，没有 24gb/32gb 档。

## DSW 视频生成超时

旧版同步生成请求曾被 DSW 网关以 504 关闭，后台约 101.8 秒后仍生成 864×480、3.04 秒视频，写回响应时日志报 `BrokenPipeError`。排查先对照 Studio 日志与临时输出，再决定是否重试。后台任务版改为提交返回 202、后续请求查询进度，同一浏览器标签页刷新后可继续跟踪。现版将任务落 SQLite，临时盘保留时，排队任务可跨 Studio 服务重启恢复。用法见配套资产 README 的共用功能与 API 接入。

## Tela 输入与停止

MiniMax H3 V2 原生协议使用 `/v2/video_generation` 创建任务，通过 `/v2/query/video_generation/{task_id}` 查询；素材需经 `/v1/files/upload` 上传，`purpose=video_generation_input`，再以 `mm_file://{file_id}` 引用。首尾帧用 `first_frame` / `last_frame` role，多参考用 `reference_image` / `reference_video` / `reference_audio` role。Studio 的 LoRA、推理方案和解码等专属设置放进 `extensions`。本地模型执行器会比对服务端保存的脚本 ID，切换协议时必须迁移已保存的预置渠道脚本 ID。详见[次元创作内置视频协议说明](../代码/infinite-canvas/apps/docs/content/docs/development/builtin-call-scripts.mdx#视频协议)。

预置渠道的三个 H3 模型均显示「Videos 协议视频」且提交两张图立即报素材组合不支持时，先检查运行中的 CLI 构建产物是否包含 `h3-studio-hailuo-v2-video`。更新包只含源码，旧 `dist` 不会执行渠道升级。更新步骤与渠道验收见 [配套资产 README 的环境部署](../README.md#环境部署)。

Tela v0.5.1 的 HTTP 层接受多段引导视频，但只保留一个原始音频路径。Studio 用 RefMod 给额外的独立音频提供生成参考。配套资产 README 的[图生与多参考](../README.md#图生与多参考)记录了上限、提示词标签和上游出处。

2026-12-11 经第三方 HTTP 代理实测海螺原生协议首尾帧可用：上传两张 1920×1080 图，`model=minimax-h3-i2v`，content 里两张 `image_url` 分别标 `first_frame` / `last_frame`，4 秒 768P 任务排队约 75 秒、生成约 3 分钟。成片 `content.url` 是相对路径（`/v1/videos/video_<id>/content`），需拼接服务根地址下载；实测成片 1376×768、24fps、AAC 32kHz 双声道。注意：不传 `extensions.size` 时按 `resolution=768P` + `ratio=16:9` 推导宽度为 round(768×16/9)=1365，是奇数，被 `clip_size` 拒为「size 须为正偶数」，调用方需显式传 32 对齐的偶数尺寸（如 `extensions.size=1376x768`）绕过；本地已修 `h3_resolution_size`，宽度改为向上对齐 32 的倍数后再返回（768P+16:9 得 1376x768，本地逐比例验证通过），但尚未部署到云端实例，线上仍会遇到该错误。2K+21:9 本身超 2,088,960 像素上限，修复后仍被拒，属既有硬限制。

停止正在执行的任务时，Tela v0.4.3 的普通退出信号会等待渲染结束。Studio 直接停止自己启动的 Tela 进程组，回收后清理该任务的未完成输出。后续任务按需加载模型。

Tela v0.4.3 的 HTTP `/render` 在整段推理完成后才写出成片。生成期间可从 Studio 任务记录获得已耗时及目标时长，实际成片时长从输出视频读取。上游实现见 [serve.cpp](https://github.com/sfumato-ai/tela/blob/v0.4.3/native/apps/h3/serve.cpp#L244-L253)。

## Tela v0.5.8 部署

从镜像部署的实例手动执行 `bash start.sh` 时，必须同时导出 `TELA_XGC_IMAGE=1`、`TELA_DATA_ROOT=/root/tela-h3/runtime` 和 `TELA_PERSISTENT_ROOTS=/mnt/workspace:/mnt/systemDisk:/mnt/data`。缺少 `TELA_XGC_IMAGE=1` 时，启动器把 `/.xgcos/.links` 的只读权重判为「模型路径指向安装目录之外」并停止。

镜像自带的 venv 可能只有 python 软链接、没有 pip，bootstrap 重建时报 `No module named pip`。先 `apt-get install -y python3-venv`，再删除 `runtime/venv` 重新执行 `python3 -m venv`，最后确认 `venv/bin/python -m pip --version` 可用。

重启 Studio 时不要用 `pkill -f '.../server.py'`：通过 SSH 执行时，命令字符串本身也包含该路径，pkill 会把执行脚本的 shell 一起杀掉，表现为 SSH 会话中断。改成从端口反查 PID：`ss -Hltnp '( sport = :7860 )' | grep -oP 'pid=\K[0-9]+'`。停止后要等端口完全释放再启动，否则新进程报 `BlockingIOError: 此运行目录已有一个 Studio 在处理任务`。

AnyFlow 适配器下载中断会得到截断的 safetensors，Tela 报 `tensor ... data_offsets run past the file`。不能只看文件大小或扩展名，要用 Python 解析头部，逐个检查 `8 + header_len + data_offsets[1] <= file_size`；两个 AnyFlow 文件正常均为 2,781,163,424 字节、629 个张量、0 越界。

hf-mirror 单线程大文件会跌到 1–3 MiB/s 并出现 SSL unexpected EOF，改用 aria2 `-x16 -s16 -k1M --continue=true` 续传可到 26 MiB/s。Note 环境若同时有本机下载，先停掉云端慢速连接再比较，避免两边抢带宽。

服务器安装 Node 22 时，corepack 内置签名 key 可能过期，`corepack prepare pnpm@12.6.0` 失败；直接删掉 corepack 生成的 `pnpm`、`pnpx`、`yarn` shim，再用 `npm install -g pnpm@12.6.0 --registry=https://registry.npmmirror.com` 安装。

Tela v0.5.8 的 `presets/anyflow2-ref2va.txt` 写死 `checkpoint=Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors`，而镜像里是 Comfy-Org 的 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`，选择 AnyFlow 图生会报 `checkpoint ... not found`。`bootstrap.py` 的 `patch_presets()` 已在安装后自动改成实际模型名；手动修复改 preset 后要重启 Studio。`anyflow2-t2va.txt` 不写 checkpoint，所以文生视频不受影响。

使用 Tela 官方 preset 时，先按实际主模型选择 preset：FL2VA 文生和首尾帧用 AnyFlow T2VA，Ref2VA 多参考用 AnyFlow Ref2VA，Pika Ref2VA 用 `default`。preset 已包含步数、采样器和 LoRA 等设置时，不能再从常驻 `serve` 传一套参数覆盖。首尾帧模式虽然传入图片，但其主模型仍是 FL2VA，不能按“非文生”误选 Ref2VA preset。启动安装的 preset 修补测试要覆盖已有 checkpoint 替换、缺少 checkpoint 时插入和重复运行幂等；模型清单变量名为 `MODEL_FILES`。

部署 Studio 时不能只同步固定文件清单：2026-12-09 版本新增 `applog.py`、`preflight.py`，`server.py` 直接 import，漏传会让服务启动报 `ModuleNotFoundError: No module named 'applog'`，且 start.d 无提示。上传前先用 `Get-ChildItem 代码\*.py` 对照服务器 `ls /root/tela-h3/studio/*.py`，或直接按目录整体打包。

仙宫云实例内置 HuggingFace 专属镜像 `http://hf.x-gpu.com`，官方推荐用法是单文件替换域名后 `wget`，仓库设 `HF_ENDPOINT` + `hf download`。实测它有明确上限：19.53 GiB 的模型前 16.8 GB 能达到 130–228 MB/s，但连接会在约 16.8 GB 处被服务器主动断开，且 Range 请求一律返回 200、不支持断点续传，反复重试都停在 80% 左右。超过约 16 GB 的单文件改用 `hf-mirror.com` + `aria2c -x16 -s16 --continue=true`，实测 40–58 MiB/s、可断点续传，20 GiB 约 6–10 分钟。小文件优先用 hf.x-gpu.com。

## 配套资产更新包

部署更新必须运行 `脚本/package-update.ps1`，不要用临时压缩命令替代。脚本会收集 H3 Studio、次元创作源码和文档，排除依赖、模型、构建产物与运行数据，并检查必需文件和 ZIP 内容。生成结果位于 `dist-update/`，交付前核对清单中的 SHA-256。

脚本的 `$StudioFiles` 是固定白名单，新增 `代码/*.py` 运行模块时必须同步加入，否则打包能成功但服务器启动会缺模块。2026-12-11 已补齐此前漏掉的 `applog.py`、`preflight.py`；对照方式为 `Get-ChildItem 代码 -File` 与白名单逐项比对。

更新包根目录带 `代码/`、`文档/`，不能直接解压到 `/root/tela-h3/studio/`，否则新代码落到 `studio/代码/`，服务和 `infinite-canvas` 构建仍使用旧文件。正确做法是先解压到临时目录，再执行 `cp -a <临时目录>/代码/. /root/tela-h3/studio/`，随后重建 CLI。2026-12-12 已修正 AutoDL 镜像更新文档。

## 运行环境自检与日志

H3 Studio 的"缺依赖就要退出"做法会让用户连页面都看不到，排查成本高。现行约定：服务永远启动，缺依赖只提示。自检实现放在 `代码/preflight.py`，只读、不下载、不写业务数据，每个检查用 `_guard` 包裹，自身异常降级成 warn；结论挂在 `/api/health.preflight`，`/api/preflight` 供页面"重新检查"，`blockers_for(mode, profile)` 供提交前拦截。自检未跑过时按 fail-open 放行，避免误拦正常生成。

`bootstrap.py` 的自动下载只在 GPU 检查通过后执行，其余步骤（磁盘选择、Tela 安装、权重下载、`tela doctor`）失败都只警告。运行目录不可写时 `rebind_data_root()` 切到临时目录并同步 `UPLOAD_DIR`、`OUTPUT_DIR`、`JOBS_PATH`、日志路径等派生全局；任务库逐级降级到临时库再到 `:memory:`。端口被占自动顺延最多 10 个，最后交给系统分配。

日志统一走 `代码/applog.py`：控制台与 `logs/studio.log` 同写，5 MiB 轮转保留 3 份；`attach_console()` 用 tee 接管 stdout/stderr，让遗留的 `print` 也进文件，这是不做全量 print 改造还能保证可定位的折中。生成失败的对话气泡只放一句人话（`preflight.explain_failure` 归类显存、权重、FFmpeg、驱动等常见原因）加一句建议，完整原始日志留在 `tela.log`，不要把几十行日志塞进气泡。

## H3 批量下载交付

同时提供一个可独立执行的批量下载代码块，一次提交全部八个模型权重，使用八路并行，复用 `bootstrap.py` 的文件清单和断点续传逻辑，并显示 MiB 进度和 MiB/s 速度。本地代码和文档更新不会自动同步 Notebook，服务器操作按当次授权执行。

次元创作（7861）必须带环境变量启动：`INFINITE_CANVAS_HOST=0.0.0.0` 与 `INFINITE_CANVAS_ALLOWED_HOSTS='*'` 缺一不可。裸 `node apps/cli/dist/index.js serve --port 7861` 会退回默认白名单（只认 127.0.0.1）并只监听回环地址，公网访问得到 Express 的纯文本 `403 Forbidden`（`Etag: W/"9-..."`、`Server: nginx` 只是外层转发），看起来像平台网关拦截，实际是应用层 Host 校验。排查用 `tr '\0' '\n' < /proc/<pid>/environ | grep INFINITE_CANVAS` 和 `ss -ltnp | grep :7861`，正常应监听 `0.0.0.0:7861`。数据目录固定 `/root/tela-h3/runtime/canvas-workspace`（已有画布与素材），换成 `runtime/canvas` 会像作品全部丢失。

更新仙宫云实例代码后必须重建次元创作前端：`脚本/package-update.ps1` 的排除规则包含 `dist/`，更新包只带源码，`apps/cli/dist` 会保留旧构建。表现是页面和「选择调用方式」协议列表停留在旧版本（例如新加的海螺协议看不到），而源码其实已经同步。判断用 `ls -l apps/cli/dist/index.js` 对比源码时间，或 `grep -c hailuo apps/cli/dist/index.js`。处理：`cd /root/tela-h3/studio/infinite-canvas && pnpm build:cli`（约 18 秒，需 Node 22 与已装依赖），完成后重启 7861。构建前先 `cp -a apps/cli/dist apps/cli/dist.bak-<日期>` 便于回滚。

## 仙宫云重启与公网探测

重启 H3 Studio 不能按"几秒内就绪"判断。`/scripts/start.d/tela-h3.sh` 会先 `exec 9>service.lock` 再 `flock install.lock`，旧进程被杀后锁与 Tela 自检需要时间，实测从 09:02:47 收到停止信号到新进程重新监听 7860 约 5 分 24 秒。重启后应轮询 `/api/health` 直到 `ok:true`，不要在 `sleep 10` 后就判定启动失败，否则会把正在启动的服务再拉一遍，两个 bootstrap 争抢同一个锁。

公网探测 7860 要用 GET，不能用 HEAD。`server.py` 只实现 GET，HEAD 请求得到 `404`，容易被误判成部署失败；`/api/health` 返回 `ok:true` 且 `ready:true` 才是真正可用。7861 的 HEAD 正常，两个端口的探测方式不一致属预期。

海螺原生协议上线后的自检顺序：先测无鉴权（应 HTTP 200 + `base_resp.status_code=1004`）、再测缺参（200 + 2013）、再提交真实任务，最后用返回的 `download_url` 走一遍签名下载（不带 Bearer，MP4 头 `ftypisom`），并确认篡改 `token` 返回 401。

本地 CLI 的 `/api/network` 代理会把上游 >=400 的响应正文统一替换为通用 `NETWORK_REQUEST_FAILED`，只保留原状态码；次元创作调用 H3 Studio 时，`/api/free` 的忙碌 409 等业务提示要按 `response.status` 映射，不能依赖上游错误正文。代理请求头白名单不含 `Cookie`，所以经代理请求 Studio `/api/video-config` 得到的 `cookies` 为空属正常现象。

## 模型瘦身与平台只读层

仙宫云实例的模型不在根分区，而是 `/.xgcos/.links/<UUID>` 下的只读挂载层（每个文件一个 zfs 或 ext4 dataset，`ro` 挂载），`runtime/models` 里只有软链。`du -sh /.xgcos/.links` 会显示双份（带 `.safetensors` 后缀与纯 UUID 各一份），真实体积要按单份算，别把 210G 当成模型总量。

容器内 root 没有 `CAP_SYS_ADMIN`，`umount /.xgcos/.links/<UUID>` 会报 `must be superuser to unmount`，卸不掉平台层。删软链之后层仍在实例上，镜像体积是否下降只能保存新镜像后从控制台对比；已经保存的旧镜像体积固定，不会跟着改。

`bootstrap.py` 的下载和缺失检测都只遍历 `MODEL_FILES`（8 个 convrot 版权重），ModelScope 清单里多出来的文件不会被下载，`models-manifest.json` 也只记录这 8 个。所以删除清单外的模型（例如 Singularity 版 ref2va）不会触发重新下载，preflight 也不会报错。

判断一个模型能不能删，先看三处：`MODEL_FILES` 清单、`models-manifest.json`、`presets/*.txt` 的 `checkpoint=`。三处都不出现，才是真正闲置。

## Tela v0.5.25 升级

v0.5.23 起 `/render` 默认返回 404，必须在 `tela serve` 启动参数里加 `--allow-legacy-render`。验证是否生效：`curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8765/render -H 'Content-Type: application/json' -d '{}'` 应为 400 而不是 404。v0.5.8 的 `serve` 只识别 `--port`、`--listen`、`--device` 和视频编码参数，未知参数会转发给引擎，所以不能给 v0.5.8 传这个开关；回滚时安装包和 Studio 代码必须一起退。

`bootstrap.py` 的 `patch_presets()` 仍只修 `default.txt` 与 `anyflow2-ref2va.txt`，v0.5.25 的默认 checkpoint 名未变；`anyflow2-t2va.txt` 不写 checkpoint，保持不动。模型目录和文件名在 v0.5.23 起校验更严，社区 LoRA 不要放在非标准子目录；曲线形式 checkpoint 上的全角 AdaLN LoRA 键改为告警跳过，加载功夫 V7 等 bf16te LoRA 后要回看 `tela.log` 是否有 skip/ignored，效果异常先查这里。

`step_cache` 是 `/render` 请求级参数，Studio 以 `step-cache=<模式>` 追加到 `options`，不会重启 Tela；服务端判断采样覆盖时不含它，所以 Pika Ref2VA 仍走 `default` preset。它只对 10 步以上确定性采样有效，`lcm`、`er_sde` 自动绕过，`res_2s` 会自动绕过 tea/taylor；`res_2s` 每步 2 次 NFE，耗时约为 `euler` 两倍属正常。`vae_video_dec=fp16` 需要 `models/vae/minimax_h3_video_vae_fp16.safetensors`，已在 `MODEL_FILES` 清单内。

把「留空套用方案默认」扩展到请求级选项时，要区分三态：留空按方案推荐、显式 `off` 关闭、显式其他值优先。服务端用 `effective_step_cache()` 返回空字符串表示不发送 `step-cache=`，否则 `off` 会被当成真值发送；同时把实际生效值写入 `[生成开始]` 日志的 `步缓存 <模式>` 与结果 `result.step_cache`（未发送时记为 `off`），云端验收时 `recipe.inference_options` 里没有 `step_cache` 而 `result.step_cache=liteca` 正是留空默认生效的证据。原版 H3 与社区武戏档位留空时默认 `liteca`，文戏快速档留空不发送；显式 `off` 才发 `step-cache=off`。单独验证 `res_2s` 等采样器时要显式写 `"step_cache":"off"`，否则原版 H3 默认带的 LiteCa 会混进对比。

Tela `/free` 成功后进程保留、显存释放，Studio 把状态置为 `parked`，`health()` 对外映射为 `idle`；下次生成约 0.5 秒恢复，重复释放幂等。只有 `/free` 不可用或进程不存在时才回退为卸载进程，此时页面提示「已卸载 Tela 模型」。生成中调用 `/api/free` 应返回 409。

Tela v0.5.25 两段式原生用法（2026-12-20 复核源码确认）：第一段 `tela render ... --stop-after-step N -o pass1.safetensors` 只跑前 N 步，`-o` 指向 `.safetensors` 时自动按 latent 输出（追加 one-shot 并关闭解码），文件内是含 audio latent 的 `tela_av_latent_v1`；第二段走 `tela serve --allow-legacy-render` 的 `POST /render`，`options` 是 `key=value` 数组，追加 `canvas=<pass1.safetensors>` 与 `resume-step=N`，serve 会重新做 conditioning，再按 `knots[N:]` 从 latent 续跑。`resume-step` 要求 canvas 是 latent 文件、denoise 不小于 1、`resume-step < 总步数`，且两段必须传同一张完整 `--knots` 表和同一个非 0 seed（CLI 未给 seed 会随机）。CLI 参数顺序上 `--knots` 必须排在会清空 knots 的 `--shift`/`--sampler` 之前（`tela_model_args` 现有顺序满足）。社区 LoRA 文件必须平铺在 `models/loras/` 根目录并用裸文件名引用，带子目录的相对路径 Tela 不会自动到 loras 下找；`受击反应(1).safetensors` 这类含中文括号的文件名要原样传入。两段式档位不要发送 `step-cache`：LiteCa 在 stop-after-step 与随机采样器下本来会自动停用，且两段缓存状态无法连续。

H3 V2 `/v2/video_generation` 的 `extensions.seed` 由 `server.py::submit_render` 严格校验整数类型（`isinstance(seed, int)`），次元创作输入框得到的种子是字符串，`hailuo.ts` 原样放进 `extensions.seed` 必然 400「随机种子须为 -1 或 0 到 4294967295」，看起来像“发不出去”且复用参数后会一直复现。修复：`video_api.py::create_h3_v2` 把纯整数文本（`re.fullmatch(r"\s*-?\d+\s*")`）转成 int，`hailuo.ts` 发送 `Number.isInteger(seed) ? seed : options.h3Seed`；`call-scripts.test.ts` 的期望类型同步改为数字。新增 H3 扩展字段时注意次元创作选项值一律为字符串，协议测试只比对请求体、不经过 `server.py` 校验，服务端类型或范围问题要在两端都核对。

## 社区武戏档位

社区权重（功夫 V7、打斗 V2、动作连贯修复 V2、空间物理、写实人像、运镜强化及 Comfy-Org 全量主干）均来自 HuggingFace 社区仓库，原作者只在 ComfyUI 工作流里验证过，没有 Tela v0.5.8 的适配结论。接入时先跑 480P 短片段验证 `--lora <文件>:<强度>:fold` 和全量主干能否正常加载出片，再谈效果对比。功夫 V7 的 FL2VA LoRA 是 bf16 文本编码器训练的（文件名带 `bf16te`），Studio 默认 int8 编码器，效果可能有差异；多参考 LoRA 0.75 是按 FL2VA 比例暂定的初始值。

34 GB 的全量主干用 `hf-mirror.com` + `aria2c -x16 -s16 -k1M --continue=true` 下载，后台跑时用 `setsid --wait aria2c ... > /tmp/<名>.log 2>&1 &` 再 `tail -f --pid=<pid> <日志>`，这样即使 `setsid` 在作业控制下 fork 出子进程，`tail -f` 也会等到 aria2 结束；不用 `--wait` 时 `$!` 可能立刻退出导致看不到进度。

## AutoDL 部署与公共模型库

AutoDL 公共模型库位于 `/.autodl`（符号链接到 `/.autodl-model/data`，只读挂载），是实例级按需挂载：控制台点「使用模型」并重启后才会出现，只能查当前实例已挂载的内容。实例盘 `/root/autodl-tmp` 重启会被清空，原先指向 `/root/autodl-tmp/models/...` 的 `models/` 软链重启后全部悬空 → `model_files_ready()` 返回 False → `required_free_gib()` 从 8 抬到 90（`90 - installed_gib`），系统盘不足 90 GiB 时 `choose_data_root()` 失败并回退 `/tmp/tela-h3-runtime-*`，页面呈现「缺 8 项」。修复：把 `models/` 软链改指 `/.autodl-model/data/...`（或保留实例盘真实文件），再用 `bootstrap.model_files_ready(Path("/root/tela-h3/studio"))` 与 `required_free_gib` 复核，并删除启动脚本里过时的 `TELA_PUBLIC_MODEL_ROOTS=/root/autodl-tmp/models`。

挂载区部分文件只有 hash 路径（`/.autodl/<a>/<b>/<c>/<32位hex>`），hash 是文件内容 md5（已验证 `c704669…` 的 md5 等于其文件名），不是原文件名的 md5。判定归属靠文件字节数 + safetensors 头/元数据（`__metadata__` 的 `name`、`source_file`、`ss_base_model_version` 等）：体积唯一的（如 video VAE int8 2,811,065,184 字节）按体积即可；同体积的（两个 Pika LoRA 均 1,956,172,304 字节）拿头哈希与实例已有的同名文件逐个比对，剩下的同尺寸文件互相对应，任取其一。同尺寸有多个候选且内容不同时（155,110,272 字节的 5 个 LoRA 候选、310,167,928 字节的 2 个候选，头哈希相同但 `cmp` 不同），不能任取，必须靠元数据或外部仓库哈希区分；本地无法判定时先不挂并说明。挂载区还有大量名字相近但尺寸不同的社区/量化变体，不能只按名字相似就认。本次未查任何外部接口（ModelScope 等），用户明确要求只基于挂载区/实例本地判断。

2026-12-21 补充：空 metadata 且同尺寸的候选不能靠猜，也不要停在“无法判定”：用上游 HuggingFace API 的 LFS SHA-256 直接对比（`wushu_h3_r2v_v7_2000.safetensors` 的 `98/75/56/...` 匹配、`b7/22/07/...` 不匹配），或读取少量 `lora_A`/`lora_B` 行做余弦比对（AutoDL 公共库 DMAD rank 39 压缩版与官方 `dmad_minimax_h3_4step_full_critic.safetensors` 小切片余弦 0.9605，平均 rank 39.40、metadata `sv_fro: 0.95 from 384`）。公网无同名文件时，在文档中明确写出映射依据和未逐字节比对的边界，不要把它写成原文件。

通过 Windows 上 Git Bash 跑 Python(paramiko) 或 OpenSSH 连接实例时，远端路径参数会被 MSYS 改写为 `C:/Program Files/Git/...`，设 `MSYS_NO_PATHCONV=1`（及 `MSYS2_ARG_CONV_EXCL='*'`）。paramiko SFTP 默认单流约 0.6 MiB/s，开 `SFTPFile.set_pipelined(True)` 后 4–5 MiB/s（501 MB 包约 2 分钟）；上传后远端 `sha256sum` 与本地比对再使用。PowerShell 打包脚本在受限策略下用 `-ExecutionPolicy RemoteSigned -File` 即可，避开 `Bypass`。

实例内存以 cgroup 限额为准（`/sys/fs/cgroup/memory.max`，无卡实例仅 2 GiB，宿主 `free` 可能显示数百 GB）。这种实例上跑 `pnpm build:cli` 会被 OOM 杀（exit 137），要本地构建后上传完整 `apps/cli/dist`（约 358 文件，不能只传 `index.js`），先备份旧 `dist` 再解压覆盖。`/usr/local/bin/pnpm` 是指向 `/usr/local/lib/pnpm/package/bin/pnpm.cjs` 的软链，非登录 shell 可能报 command not found。

通过 SSH 非交互重启 Studio：不要用 `pkill -f`，远程命令字符串本身会被匹配导致杀掉会话；用 Python 读 `/proc/*/cmdline`，跳过自身与祖先进程，只对 argv 中含独立脚本参数（如 `*/server.py`、`*/bootstrap.py`、`*/portal.py`、`*/apps/cli/dist/index.js`）的进程发 SIGTERM，确认端口释放后 `setsid nohup bash /root/start.sh > /root/tela-h3/start.log 2>&1 < /dev/null &`，再轮询 `http://127.0.0.1:7860/api/health`（有 Tela 安装/解压时约 20 秒以上才 ok）；无 GPU 实例正常表现是 `ok:true`、`ready:false`、`gpu` 自检 warn。
