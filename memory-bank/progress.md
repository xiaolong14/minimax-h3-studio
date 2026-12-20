# 项目现状

## Tela × MiniMax H3

2026-12-20，武戏档位默认启用 LiteCa 步间缓存并收敛推理方案元数据（本地已提交，未推送）：`inference_profiles.py` 新增 `MARTIAL_STEP_CACHE="liteca"`、`PROFILE_SAMPLING`（各方案默认采样与 `step_cache` 推荐）、`PROFILE_LABELS`、`PROFILE_ALIASES`、`profile_sampling()` 与 `profile_metadata()`；原版 H3（`base`）与四个社区武戏档位（`wushu`/`combat`/`realism`/`camera`）留空 `step_cache` 时由服务端 `effective_step_cache()` 默认按 `liteca` 下发，文戏快速档（`pika`/`anyflow`）保持关闭，显式 `off` 仍下发 `step-cache=off`，显式 `tea`/`taylor` 优先；`run_render` 日志 `步缓存 <模式>` 与结果 `result.step_cache` 同步；`/api/inference-profiles` 返回别名、文戏快速/武戏分组、下拉文案与各方案默认采样；`studio.js` 删除硬编码 `PROFILE_SAMPLING_DEFAULTS`，改为读取该端点重建推理下拉与占位提示（保留首屏兜底），`#step_cache` 新增「关闭」选项并区分「方案默认（LiteCa）」「默认（关闭）」；`preflight.py` 的 `PROFILE_LABELS` 改为从 `profile_sampling` 派生；次元创作设置面板、内置调用脚本参数文档、CHANGELOG、pending-test、README 与《Tela v0.5.25升级验证清单》同步（P1-1 显式关闭步缓存单独测 `res_2s`，P1-3/P1-4 增加显式 `off` 基线与留空默认检查，P2 文案更新）。本地 `py_compile`、`node --check 代码/studio.js` 与 72 项模拟检查全部通过；次元创作按规范未做语法/构建检查。云端 GPU 实测（尤其 P1-3/P1-4 的 LiteCa 耗时与画质、P0-8/P0-9 默认路径、P2-1/P2-3 界面）仍待按验证清单执行。

2026-12-20，Tela 从 v0.5.8 升级到 v0.5.25（cu134）。配套代码：`bootstrap.py` 默认版本与内置摘要改为 v0.5.25，并保留 v0.5.8 回滚摘要；`server.py` 启动 Tela 时固定加 `--allow-legacy-render`（v0.5.23 起 `/render` 默认关闭），采样器增加 `res_2s`，视频 VAE 解码支持 `int8`/`int8:bf16`/`int4`/`fp16`，新增请求级 `step_cache`（off/liteca/tea/taylor）并写入 `/render` 的 `options`，`/api/free` 改为优先调用 Tela `/free` 原地释放显存（进程保留、状态 parked、`health` 映射 idle，失败才回退卸载）；`video_api.py` 的推理字段加入 `step_cache`；`index.html`、`studio.js` 同步新选项与方案切换清空；次元创作设置面板、共享字段映射、内置调用脚本文档与测试同步新增 `res_2s`、FP16 解码和「步间缓存」。README、DSW/仙宫云部署文档、AutoDL 镜像说明、分镜技能、社区模型指南和画质研究文档已更新为 v0.5.25，并新增《Tela v0.5.25升级验证清单》。本地 `py_compile`、`node --check` 与 46 项模拟检查全部通过；本地安装包为 501,399,596 字节、SHA-256 `62d5e86b78e9e5e2c40c1a6c0acdfcefac2e2d70e2834cec06b63f621abf3a59`。次元创作按规范未做语法/构建检查，真实 GPU 出片与云端验收待按验证清单执行。

2026-12-20，次元创作设置与创作流程增强（本地提交 `b87f8a8`、`18975cc`、`039afb2`、`cca3772`，未推送）：设置新增「系统状态」页，经 NetworkAdapter 读取 H3 Studio `/api/health` 与 `/api/video-config`，展示推理状态、显存、内存、磁盘、排队任务与启动预检，可刷新、在就绪时释放显存（`/api/free`）并复制与 Studio 同格式的 API 配置（含 Cookies 选项）；纯 Web 模式不放开 Studio CORS，只提示跨域限制并按渠道配置复制。设置「本地存储」新增分类占用浏览，通过 StorageInspectionAdapter 查看明细、使用位置并按需播放或下载原文件，列表只读已有预览；新增浏览器提示词缓存查看与确认清除，清除后刷新提示词查询。创作页「复用提示词」改为下拉选择「只复用提示词和素材」或「复用参数 + 提示词 + 素材」，后者按图片/视频/音频恢复模型与生成参数。切换 H3 视频模型时清空 `H3_INFERENCE_FIELDS` 全部推理参数并默认选中皮卡快速（`pika`），保留时长、分辨率、尺寸、声音、随机种子与显存预算，覆盖创作页、画布视频节点和 Agent 生成卡片。次元创作按规范未做语法/构建检查，未在浏览器实测；已同步 CHANGELOG 与 pending-test。

2026-12-20，Studio 网页和次元创作视频设置面板改为切换推理方案时自动清空已填的步数、采样器、CFG、shift、自定义噪声表和 LoRA 强度，输入框占位提示按方案显示推荐值（皮卡 LCM 6 步、AnyFlow Euler 4 步、原版 H3 Euler 32 步/CFG 4.5/shift 6/3、社区档位 Euler 25 步/CFG 1.0/shift 12/3）；留空提交由服务端按方案套用默认值，主模型、VAE 编解码、CRF、像素格式等通用设置不变。次元创作画布视频节点通过批量更新单次提交画布事务，创作页与 Agent 生成卡片走原有逐项更新。本地 `node --check 代码/studio.js` 通过；次元创作按规范未做语法/构建检查，未在浏览器实测。已本地提交，未推送。

2026-12-17，Studio 推理方案按用途分为「文戏快速」（皮卡文戏快速 6 步、AnyFlow 2.0 4 步）与「武戏」（原版 H3 32 步、功夫 V7 组合、打斗 V2 组合、写实人像、运镜强化，后四个为 25 步社区档位），定义集中在 `代码/inference_profiles.py`。社区档位默认 `euler`、25 步、`cfg 1.0`、`shift 12/3`，LoRA 以 `--lora <文件>:<强度>:fold` 加载，`lora_strength` 是整组倍率，总权重上限 1.65；触发词只在发给 Tela 的请求副本里自动补到提示词开头，作品配方保持原文。功夫 V7 组合使用全量 FL2VA/Ref2VA 主模型，其余档位沿用剪枝主模型。社区权重不随项目下载，文件清单、字节数、许可证和带进度/断点的下载命令在《武戏社区模型下载指南》；自检新增 `models_community`（silent warn），提交前仅当所选档位缺文件时拦截。Studio 页面、次元创作、README、DSW/仙宫云部署文档已同步，`脚本/package-update.ps1` 白名单加入 `inference_profiles.py`。本地 `py_compile`、`node --check` 与 Python 模拟测试（参数解析、Tela 启动参数、触发词、自检与拦截）通过；社区权重只经作者在 ComfyUI 验证，尚未在真实 GPU 用 Tela v0.5.8 加载出片，次元创作改动按规范未做语法/构建检查。已提交 `add99a6` 并推送到 origin/main，尚未部署到云端实例。

2026-12-17，用本地协议测试服务按 GitHub New API（QuantumNous/new-api）`plugins/tasks/hailuo/plugin.js` 的上下游钩子复核 Studio 海螺协议：V1 九个模型与 V2 `MiniMax-H3`、`MiniMax-H3-Max` 的提交、轮询、成功结算、取片/无鉴权下载和错误路径全部通过。修正 V1 查询成功返回的 `video_width`/`video_height`：New API 以宽高字符串包含的分辨率数字反推结算档位，原先返回 32 对齐的成片尺寸会把 512P（864×480）与 1080P（1920×1088）都算成 720P；现按请求档位返回规范宽高（512P 910×512、720P 1280×720、768P 1366×768、1080P 1920×1080），实际成片尺寸不变。真实 New API 进程调用与 GPU 成片仍需部署后验收。

2026-12-16，海螺 V1 `/v1/video_generation` 与 V2 `/v2/video_generation` 按官方逐模型能力重写校验。V1 九个模型分别声明模式、分辨率与时长：01 系列固定 720P、6 秒（`T2V-01*` 只文生，`I2V-01*` 只首帧，`S2V-01` 只收 `subject_reference`）；`MiniMax-Hailuo-2.3` 文生与首帧、768P/1080P、6 或 10 秒；`2.3-Fast` 只首帧图生；`MiniMax-Hailuo-02` 额外支持 512P 且是唯一支持首尾帧的模型（首尾帧不能用 512P）；1080P 只允许 6 秒。查询成功补 `video_width`/`video_height`，`loading` 映射为 `Preparing`，`retrieve` 同时接受带前缀与裸任务号。V2 按官方 content 规则：首尾帧与参考素材互斥，无 `role` 图片不超过两张按首尾帧补位、超过两张自动改全能参考，文生必须给具体 `ratio`，首尾帧 `ratio` 恒为 `adaptive`，Lite 多参考必须显式 `ratio`，Max 最小时长 5 秒，`extra.prompt_expansion_mode` 校验取值；成片地址改为免鉴权签名绝对地址，查询补 `task.usage` 的 `output_seconds`、`input_image_count`、`input_seconds`。按 New API 上游契约核对（V1 需 `base_resp.status_code=0` + `task_id` + `file_id` + 实际分辨率，V2 `content.url` 会被无鉴权下载）。本地 34 项定向脚本测试通过；New API 真实调用与 GPU 成片仍需部署后验收。

2026-12-11，项目以 MIT 许可证开源发布到 GitHub：https://github.com/xiaolong14/minimax-h3-studio ，默认分支 `main`，公开仓库。发布前隐去 memory-bank 中的实例 ID、SSH 端口和实例域名，`.gitignore` 排除 `._tela_inspect*` 与未入库的 Logo 设计稿；README 改为项目介绍并补充次元创作来源（basketikun/infinite-canvas，MIT）与第三方声明。

2026-12-08，已将开源无限画布 [basketikun/infinite-canvas](https://github.com/basketikun/infinite-canvas)（MIT，约 10.8k Star）浅克隆到 `代码/infinite-canvas/`，随后作为次元创作的二次开发副本并入主仓库跟踪（当前跟踪 910 个文件，不再保留独立 `.git` 历史）。本机 Node 22.23.2 + pnpm 12.6.0 下 `pnpm install --frozen-lockfile` 成功，`pnpm dev` 启动于 `http://127.0.0.1:17371`，数据目录为 `~/.infinite-canvas/workspace`。浏览器验证主页标题「无限画布 · 本地工作台」，侧栏、创作面板、画布入口和主题切换均正常渲染；控制台仅一条外部提示词源 502，不影响使用。首次启动曾报通用启动错误，原样重试后恢复正常。

2026-12-08，先完成 API Key 任务与网页任务共用展示修复，再在 `MimaxH3-Studio` 内建立独立 Git 仓库。基线提交为 `e45eb43`，没有提交本地 608 MB Tela 安装包，`代码/resource/SHA256SUMS.txt` 保留在仓库。API/Studio 共用任务回归覆盖两类任务列表、默认网页任务过滤、API 输出白名单、参考素材顺序、原始文件名和 `API Key` 来源标记。

2026-12-08，UI 重构完成。`代码/index.html` 与 `代码/studio.css` 对齐 Google Flow 的创作工作区方向，采用深色工作区、顶部主导航、左侧工作区导航、中央创作表单、右侧输出监视器、任务状态面板、作品卡片和详情检视器。保留原有 DOM ID 与 `studio.js` 入口，因此未改变视频生成、上传、任务轮询、作品复用、API 接入和 GPU/内存状态接口。桌面 1440×900 和移动 390×844 无头浏览器检查通过，页面无运行时异常。未在本地启动 Tela 或执行视频生成。

配套代码默认使用 Tela v0.5.1。网页与视频 API 的 Ref2VA 接收最多 16 段引导视频和 4 条外部音频，后者超过单条时使用临时 RefMod。启动器在八个权重文件均存在时跳过 ModelScope 清单请求与权重读取；缺失文件才下载，按完整字节数保存，未完成下载时不启动 Studio。模拟 HTTP 验证覆盖提交、数量上限、指定音轨、静音、临时文件清理和旧单音频请求。GPU 推理与多音色效果以部署后的实际成片为准。[多参考说明](../README.md#图生与多参考) · [DSW 部署](../文档/DSW部署.md#4-下载完成后启动页面)

本地配套资产默认横屏 480P（864×480）、73 帧（约 3 秒）、自动显存预算。三种模式均可选横竖 480P、720P、原生 1080P 档、常用比例及自定义尺寸。宽高按 Tela 规则对齐到 32 的倍数，总像素数上限为 2,088,960。点击生成时启动 Tela，显存预算传给 `tela serve --vram-budget`，可选 6/8/12/16gb 或 auto。

2026-12-10，Studio 的 CRF 和 `pix_fmt` 不再进入 Tela 常驻服务配置，而是对每条网页生成请求单独生效，切换编码参数不会重启模型。API 成片仍在最终 FFmpeg 编码阶段应用这些选项。任务执行时从保存的 `inference_options` 构造 render 请求，兼容升级前已排队任务。说明见 [主模型、推理方案与解码](../README.md#主模型推理方案与解码)。

本地已支持停止任务、FL2VA 首帧和尾帧、Ref2VA 图像和视频与音频混用，以及生成声音、沿用输入音轨和静音。HTTP 和模拟推理测试覆盖了这些路径，使用方式见 [DSW 部署文档第 4 节](../文档/DSW部署.md#4-下载完成后启动页面)。

Studio 从加载起按秒显示任务耗时，刷新后由 SQLite 任务快照恢复计时。预览读取视频元数据以显示成片时长。运行状态并列显示显存和主机内存用量，有更小的 cgroup 限额时显示容器内存用量。DSW A10 的 `dsw-2469176` 已部署并验证，用默认六步和 6GB 预算生成 3.04 秒视频，冷启动总耗时 167 秒。见 [DSW 部署文档第 4 节](../文档/DSW部署.md#4-下载完成后启动页面)。

Sora 风格的 `/v1/videos` 提供 H3 文生、首尾帧图生、多参考三个模型 ID，支持自定义尺寸、3–15 秒创建、查询、分页、取消、删除、二进制下载、Ref2VA 重混与编辑及 FL2VA 尾帧续片。SQLite 队列供页面和 API 共用，默认 1,000 个未完成任务。OpenAI Python SDK、容量、取消、重启恢复及 FFmpeg 成片通过本地模拟测试。角色注册接口返回 501。见 [配套资产 README 的 API 接入](../README.md#接入-openai--sora-视频-api)。

页面和 API 共用 Pika 质量档，默认六步，高质量八步。DSW A10 的 `dsw-2469176` 已部署此版，验证三个模型列表、排队取消和 MP4 下载。文生 API 以 6GB 预算、8 步生成了 864×480、3.000 秒的 H.264 视频，冷启动约 173 秒。6 步与 8 步的同条件画质对比、长片和续片仍待实测。

本地 HTTP 模拟也覆盖横竖 1080P 档、自定义尺寸、6GB 默认值及尺寸校验。DSW A10 当前版在默认 6GB 预算下已实测横屏 480P、约 3 秒的文生视频，冷启动总耗时 103.4 秒。此前 16GB 实测验证了后台任务与同标签刷新恢复。1080P 成片仍待 GPU 实测，已有数据和部署入口见 [DSW 部署文档](../文档/DSW部署.md)。

仙宫云 RTX 4090 D 24 GiB 实例已用 Tela v0.4.3、Spark 和 6GB 显存预算跑通默认文生视频。`ffprobe` 验证 H.264 和 AAC、864×480、73 帧、3.042 秒，Tela 生成约 28.7 秒，推理服务冷启动约 33.5 秒。实例端口 7860 已通过 HTTPS 验证。应用和 8 个已校验权重在 `/root/tela-h3`，开机脚本和桌面快捷方式见 [仙宫云部署文档](../文档/仙宫云部署.md)。

仙宫云 MiniMax H3 Studio 社区镜像已使用修复版快照替换原镜像文件。原社区链接、封面、描述和 `7860` 自定义端口服务已复核。源实例在储存后自动恢复运行，启动脚本使用已有模型清单，公网健康检查返回 HTTP 200。

仙宫云 RTX 4090 D 24 GiB 实例已部署带任务计时、内存状态、Pika 质量选择和 SQLite 任务队列的 Studio。公网主页与本地页面哈希一致，默认六步、6GB 显存预算实测生成 864×480、3.042 秒的 H.264/AAC 视频，Tela 生成约 33.2 秒，从任务启动到完成约 57.2 秒。该实例未配置第三方视频 API 密钥。

本地 Studio 已实现「暗色放映室」的创作、任务、作品库与作品详情。网页生成和 API Key 创建的任务都会进入网页任务与作品列表，详情显示来源、提示词、参数、素材名称及多参考提交顺序。网页历史作品可以播放、搜索、筛选及批量下载，也可将参数和素材按原槽位与顺序带回创作，并提交一条独立的新任务。本地浏览器连接实际 Studio HTTP 服务和模拟 Tela，已验证首尾帧、多参考复用、旧记录兼容、后台下载、停止、失败重试及 Sora API 鉴权回归。更新流程见 [DSW 部署文档](../文档/DSW部署.md#已部署实例更新代码)。

Studio API Key 首次启动默认初始化为 `sky-defaultjshdakl23456`，实例 ID 从环境或 `/proc/1/environ` 读取并保存到运行目录中 0600 权限的密钥文件。API 接入面板自动读取当前网页请求携带的完整 Cookies，包括 HttpOnly，并允许随机轮换 Key。Playwright 验证 Cookie 读取、复制和面板关闭后清空；公网 `/v1/models` 使用 Bearer Key 且不带 Cookie 返回 HTTP 200。仙宫云 RTX 4090 实例已部署并通过公网页面检查。Tela v0.5.1 在 6GB 预算下生成 864×480、73 帧、3.042 秒 H.264/AAC 视频，推理约 31 秒，总耗时约 51 秒。

2026-12-07，新仙宫云实例（实例 ID 与 SSH 端口已隐去）已部署当前 Studio 和 Tela v0.5.1。实例缺少 v0.5.1 时，服务器直连 GitHub 出现 TLS EOF；改用本地 `代码/resource/tela-linux-x86_64 .tar.gz` 上传，远端 SHA-256 与官方值一致，平均 1.26 MiB/s。已删除旧 Tela v0.4.3 安装目录及压缩包，无旧版备份；模型权重保留在 `/root/tela-h3/runtime`。公网主页、`/api/health` 和 Bearer Key 鉴权的 `/v1/models` 均返回 HTTP 200，三个 H3 模型均列出，任务队列为空。实例卡片地址为 `https://<实例ID>-7860.container.x-gpu.com`。本次没有重新执行 GPU 视频生成。
2026-12-07，Studio 网页和 API 未指定显存预算的默认值从 6GB 改为 auto；页面初始选项、服务端回退值和 DSW 启动示例已同步。

2026-12-07，新仙宫云实例（实例 ID 与 SSH 端口已隐去）完成部署复核：Studio 八个文件与本地最新版 SHA-256 全部一致，Tela 使用 v0.5.1（`sfumato tela 0.5.1`，安装包 SHA-256 `7bc1b9b8...`）。模型为镜像只读链接，保留在 `/root/tela-h3/runtime/models`。服务以独立会话重启，公网主页、`/api/health` 和 Bearer Key 的 `/v1/models` 均返回 HTTP 200，三个 H3 模型列出，任务队列为空。实例卡片地址为 `https://<实例ID>-7860.container.x-gpu.com`。本次未重新执行 GPU 视频生成。

2026-12-08，Studio 前端改为完全采用 AURA（灵光）的对话式三栏结构：左创作记录、中对话创作、右画布；素材库与任务队列为右侧 offcanvas，设置弹窗含运行状态与 API 接入，保留浅深主题。Bootstrap 5.3.3 与 Bootstrap Icons 1.11.3 已复制到 `代码/vendor/`，`server.py` 增加只读 `/vendor/` 白名单路由。创作会话、草稿、收藏和消息保存在 localStorage；上传、提交、轮询、停止、作品搜索/筛选/排序/分页/批量 ZIP/详情/复用与参数回填全部走既有 HTTP 接口，函数级中文注释。浏览器验证 7860 页面：AURA 三栏布局、主题切换、三种模式的上传入口、高级面板、空提示词校验、任务面板与作品库 offcanvas 均正常，无控制台错误；`/api/upload` 和 Bearer Key 的 `/v1/models`、`/v1/videos` 均返回正常。本机未安装 Tela，未执行 GPU 生成。2026-12-08 追加修正：灵感卡改用 4 张本地实拍照片（`代码/vendor/images/idea-*.jpg`，来源 Unsplash），品牌标识恢复为五柱 logo；画幅、时长、质量、显存、声音及作品库筛选改为 Bootstrap 下拉菜单并统一向上展开；隐藏对话区滚动条，模式按钮不再换行，输入区改为两列栅格。浏览器验证图片加载、下拉选择与页面不滚动均通过。

2026-12-08，无限画布预置本地 H3 渠道并联动启动。`use-config-store.ts` 新增「MiniMax H3 Studio（本地）」渠道：`http://127.0.0.1:7860/v1`，分组「本地推理」，模型 `minimax-h3-t2v/i2v/r2v` 均使用 Videos 协议，默认 Key 为 `sky-defaultjshdakl23456`。新工作区直接带此渠道，旧工作区在加载渠道时补齐并持久化，不覆盖已有渠道。`apps/cli/src/h3-studio.ts` 在画布启动时探测 7860，未运行则拉起 `server.py`，数据目录为 `<工作区>/h3-studio`，画布退出时结束子进程；`H3_STUDIO_AUTOSTART=0` 可关闭，`H3_STUDIO_SERVER`、`H3_STUDIO_PYTHON`、`H3_STUDIO_PORT` 可覆盖默认值。浏览器验证渠道及三个模型刷新后保留；CLI 日志确认 H3 页面服务在 7860 就绪，`/v1/models` 返回三个模型。

2026-12-08，按用户截图清理入口：无限画布渠道新增页移除赞助商渠道推荐整块及不再使用的常量，状态栏 GitHub 图标改为问题反馈弹层（点击显示「问题反馈：wx: lw26math」，不再跳转）；H3 输入区下拉取消 300px 限高并改为按视口收缩的 420px，实测画幅 11 个选项完整展开、无内部滚动，对话区与下拉均无可见滚动条，页面不产生额外滚动。

2026-12-08，产品名称由「无限画布」改为「次元创作」：侧栏品牌、本地工作台标签页标题、网页版首页、画布库标题、新建画布与导出文件名、桌面窗口标题与 productName、Agent 与插件提示词、MCP 操作说明均已更新；包名、数据目录、存储键和全局运行时标识保持不变，以免破坏已有数据与插件。浏览器验证标签页标题为「次元创作 · 本地工作台」，首页与画布页均不再出现「无限画布」，控制台无新增报错。

2026-12-11，次元创作预置 H3 渠道改用 MiniMax H3 V2 原生多模态协议。素材经 `/v1/files/upload` 上传并以 `mm_file://` 引用，首尾帧和多参考通过 `content` 的 `role` 表达；Tela 推理方案、LoRA、采样、解码和本地显存等设置放入 `extensions`，Studio 再映射进原有推理队列。旧渠道脚本 ID 在加载时迁移。通用 OpenAI `/v1/videos` API 与调用脚本保留给其他服务使用。内置模型调用脚本测试 195 项通过。协议和人工验收项见 [内置调用脚本文档](../代码/infinite-canvas/apps/docs/content/docs/development/builtin-call-scripts.mdx#视频协议) 与 [待验收](../代码/infinite-canvas/apps/docs/content/docs/progress/pending-test.mdx)。真实 Studio 请求和 GPU 成片仍需部署后验收。

次元创作的「视频创作」可在同一对话连续提交。输入框等待当前草稿的参考素材存入工作区，各条任务独立向渠道上传素材和查询结果。本地工作台连接模拟 H3 渠道验证了首条上传期间第二条可入队，以及两条任务分别失败、完成时的草稿隔离。人工复验入口见 [待测试](../代码/infinite-canvas/apps/docs/content/docs/progress/pending-test.mdx)。

2026-12-08，部署手册改为以次元创作为主入口：DSW 与仙宫云均保留双端口（次元创作 7861、H3 Studio 7860），补充 Node 22 / pnpm、上传、`pnpm build:cli`、启动参数、端口服务与入口地址；仙宫云开机脚本先后台启动次元创作再前台启动 Studio。两份文档和 README 新增 Tela 存储位置表：本地备用包 `代码/resource/tela-linux-x86_64 .tar.gz`，服务器缓存 `downloads/tela-linux-x86_64-v0.5.1.tar.gz`，解压到 `software/tela-v0.5.1/`，权重、venv、成片和日志位于同一运行根目录。部署内容尚未在云端实例实测。

2026-12-08，仙宫云实例（实例 ID 与 SSH 端口已隐去）完成 Tela v0.5.8 与 AnyFlow 2.0 部署。Tela 使用 cu134 构建（`sfumato tela 0.5.8`，abi v5，SHA-256 `ab84b671...`），旧 v0.5.1 安装目录在升级验证后删除。Studio 九个文件、`doctor.sh` 与 `vendor/` 已同步，`infinite-canvas/` 源码部署在服务器并安装 Node 22.12.0 + pnpm 12.6.0，Linux 依赖 593 MB，`pnpm build:cli` 重新构建。新增 `/scripts/start.d/canvas-7861.sh` 开机自启：先等 7860 健康，再以 `INFINITE_CANVAS_HOST=0.0.0.0` 启动 7861；删除残留的 `comfyui.sh`。服务器原有 venv 缺 pip，安装 `python3-venv` 后重建。AnyFlow 两个四步适配器（各 2,781,163,424 字节）经 hf-mirror 下载，safetensors 头校验均 629 个张量、0 越界。网页质量下拉新增「AnyFlow 2.0 · 4 步」，后端按模式传 `preset=anyflow2-t2va` 或 `anyflow2-ref2va` 并传 `steps=4`。公网 7860 与 7861 均返回 200，Studio 健康 `idle`、队列为空；AnyFlow 四步实际出片尚未实测，用户中断了自动测试。

2026-12-08 晚，次元创作同步到最新提交 `859248e`（feat: 在次元创作接入 H3 混合素材和高级参数，30 个文件）。打包时 `tar --exclude "infinite-canvas/node_modules"` 不会排除嵌套目录，改用 `--exclude=*/node_modules --exclude=*/.git --exclude=*/dist` 后包体从 221.67 MiB 降到 6.77 MiB。服务器保留现有 Linux `node_modules`，解压覆盖后执行 `pnpm build:cli`（16.26 秒，dist/index.js 465K），重启 7861 后公网 200。

2026-12-08，AnyFlow 图生任务报 `checkpoint 'Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors' not found`。原因是 Tela v0.5.8 的 `presets/anyflow2-ref2va.txt` 写死 Singularity v1.3，而镜像模型为 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`；文生 preset 不写 checkpoint 所以正常。已修正服务器预设并重启 Studio，同时给 `bootstrap.py` 增加 `patch_presets()`，安装后自动同步为实际 ref2va 文件名。

2026-12-08，Singularity v1.3 int8 模型（20,967,647,456 字节）已下载到 `runtime/models/diffusion_models/`，safetensors 校验 933 个张量、0 越界；`anyflow2-ref2va.txt` 已恢复官方 checkpoint。下载过程：`hf.x-gpu.com` 前 16.8 GB 可达 130–228 MB/s，但在 16.8 GB 处被服务器断开且不支持 Range；最终用 hf-mirror + aria2 16 连接续传完成。重启时中断了正在执行的任务 `31b5bdd87...`，Studio 已重新拉起（7860 健康、idle），任务需重新提交。

2026-12-09 03:43，已部署最新 Studio 代码与 infinite-canvas 提交 `27e59a8`（启动不因缺依赖退出、新增环境自检、顶部提示、生成前拦截）。本轮新增 `applog.py`、`preflight.py` 两个模块，`server.py` 已接入 `/api/preflight`。服务器 preflight 自检 10 项全部 ok（error 0 / warn 0），可用模式 text、image、references，7860 与 7861 公网均 200。部署时曾因漏传 `applog.py` 导致 `ModuleNotFoundError`，补传后恢复。

次元创作与 H3 Studio 已拆分推理方案、主模型、采样和视频 VAE 编解码设置。高级参数经 H3 兼容 API 转为 Tela 启动参数，旧 `quality` 请求继续使用旧档位。192 项模型调用协议测试通过，Studio 无头浏览器和模拟 Tela 验证了提交、刷新保留、作品复用和配置相同时进程复用，FFmpeg 确认了 API 的 4:4:4 输出。新组合仍需实际 GPU 成片验证。参数含义、兼容条件和入口见 [主模型、推理方案与解码](../README.md#主模型推理方案与解码)。

2026-12-09，H3 Studio 改为"服务永远能起来，缺依赖只提示"。新增 `代码/applog.py`（控制台与 `logs/studio.log` 同写，5 MiB 轮转保留 3 份，`TELA_LOG_LEVEL` 调级别，旧 `print` 经 tee 一并落盘）和 `代码/preflight.py`（只读自检：架构、Python、Tela 可执行、8 个权重与 `.part` 残留、AnyFlow 适配器、FFmpeg、GPU/显存/CUDA、运行目录可写、磁盘余量、vendor 静态资源；任何检查自身异常都降级为 warn，不阻断）。`server.py` 启动链逐项兜底：`DATA_ROOT` 不可写切临时目录、任务库打不开降级临时库再到内存库、端口被占顺延最多 10 个、缺锁只警告；`/api/health` 改为始终 200 并用 `state=starting` 表示推理服务未起、附带 `preflight` 与 `log_path`，新增 `/api/preflight` 支持重新检查；`/api/render` 提交前按模式核对依赖，缺东西返回 409 带 `blockers`，不让用户排到队尾白等。`bootstrap.py` 的平台、磁盘、GPU、Tela 安装、权重下载、`tela doctor` 全部改为警告后继续，GPU 未就绪时跳过权重下载；页面顶栏提示条写清"缺什么、怎么补、当前可用模式"，生成失败气泡只给一句人话加一句处理建议，完整日志留文件。已在 Windows 上只读跑通 `preflight.run_checks`（4 error / 2 warn / 4 ok，JSON 可序列化，拦截返回 `mode_text`）；未在 GPU 实例验证真实出片与启动流程。

2026-12-12，仙宫云 RTX 4090 D 实例（实例 ID 与 SSH 端口已隐去）完成海螺原生协议部署并实测通过。上传更新包覆盖 Studio 十三个文件（含新增 `portal.py`）与次元创作源码，`pnpm build:cli` 重建 `apps/cli/dist/index.js`（481,218 字节，12-12 08:57），重启 7860 与 7861 后公网均返回 200，preflight `errors=0 warns=0 ok=10`，可用模式 text/image/references。海螺原生三条接口全链路验证：`POST /v1/video_generation` 返回 `task_id` 与 `base_resp.status_code=0`；`GET /v1/query/video_generation` 经 Processing 到 Success（生成 70.5 秒）并给出 `file_id`；`GET /v1/files/retrieve` 返回 3,760,603 字节与签名 `download_url`；该链接不带 Bearer 可下载，MP4 头 `ftypisom`，篡改 token 返回 401。鉴权缺失返回 HTTP 200 + 1004，参数缺失返回 200 + 2013。旧协议回归正常：`/v1/videos` 200，`/v2/query` 对不存在任务返回标准 404 JSON。磁盘方面根分区 113 GiB 仅用 13 GiB（12%），模型 210 GiB 全部经软链指向平台 `/.xgcos/.links` 共享层，不占实例磁盘。

2026-12-12，为缩小仙宫云镜像体积，删除了闲置的 `Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors`（软链，约 19.5 GiB）。删除前核对：`bootstrap.py` 的 `MODEL_FILES` 与运行目录 `models-manifest.json` 都只含 8 个 convrot 版权重，`presets/default.txt` 与 `presets/anyflow2-ref2va.txt` 的 checkpoint 均已指向 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`，全盘无其他引用。删除后 preflight 仍为 `error=0 warn=0 ok=10`，服务 `ok:true`，扩散模型目录只剩 `fl2va` 与 `ref2va` 两个。模型实际所在的 `/.xgcos/.links/7ec2c1f0-...` 是平台只读挂载层，容器内 root 无 `CAP_SYS_ADMIN`，`umount` 返回 `must be superuser to unmount`，该层仍留在实例上；已保存的 121.24 GB 镜像不会因删除而变小，需重新保存镜像后再对比体积。镜像 121.24 GB 的构成为模型权重 100.7 GiB 加系统盘 12.9 GiB（ZFS dataset `112.6G`，已用 12.9G）。
