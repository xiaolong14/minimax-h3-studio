# 项目决策

## Tela × MiniMax H3

Studio 前端以用户提供的 AURA（`E:\ceshi\测试trae\ai-studio`）为唯一视觉基线，完全采用其顶栏 + 左创作记录 + 中对话创作 + 右画布的布局、深色暖棕与朱红语言及组件形态；Bootstrap 与 Bootstrap Icons 本地化到 `代码/vendor/`，不依赖 CDN。右侧画布替换 AURA 的本地假渲染舞台，直接播放 H3 生成的 MP4。创作会话、草稿、收藏与消息保存在 localStorage，服务端任务队列与作品仍是唯一事实来源。浅色主题与窄屏折叠继续保留。

次元创作（原无限画布）作为主入口：本地由 CLI 在启动时拉起 H3 Studio，并在渠道设置中预置本地渠道。渠道地址与 H3 页面服务默认端口 7860 对齐，默认 Key `sky-defaultjshdakl23456` 由启动器通过 `TELA_VIDEO_API_KEY` 注入，保证渠道首次即可用。已有工作区在加载渠道配置时补一条 H3 渠道，不覆盖用户已有渠道；画布退出时结束 H3 子进程，避免残留。自动启动可用 `H3_STUDIO_AUTOSTART=0` 关闭。服务器部署以次元创作为主入口（7861），H3 Studio 继续用 7860 作为视频渲染渠道；两者都通过端口服务暴露，次元创作设置 `H3_STUDIO_AUTOSTART=0` 复用已由 `start.sh` 准备的 Studio，避免绕过 Tela 安装、venv 和模型检查。Tela v0.5.25 cu134 本地备用包位于 `代码/resource/`（v0.5.8 包保留用于回滚），服务器解压到运行根目录的 `software/tela-v0.5.25/`，权重、venv、成片和日志都在同一运行根目录。

Studio 网页初始选项及 API 未指定显存预算时都使用 `auto`，由 Tela 按显卡与可用显存规划；仍可手动选择 6/8/12/16GB。该默认适用于新建任务，不覆盖用户明确传入的预算。

使用官方 Linux x86_64 预编译包。本地 `代码/resource/` 只放备用压缩包。解压和运行在 GPU 服务器上完成。更新时，服务器已有同版本程序或校验匹配的安装包，仅同步改动的代码。查找路径和更新步骤见 [DSW 部署](../文档/DSW部署.md#2-放好安装包和配套代码) 和 [仙宫云部署](../文档/仙宫云部署.md)。

启动时八个模型文件均存在便直接复用，不请求 ModelScope 清单，也不全量读取权重计算 SHA-256。缺失文件才下载，按 ModelScope 文件大小确认下载完整；断点未完成时保留 `.part`，启动器报错并停止 Studio。仙宫云镜像的只读权重按清单中的文件大小复用。

第三方接口采用 Sora `/v1/videos` 的路径、资源结构和四状态。模型 ID 使用 `minimax-h3-t2v`、`minimax-h3-i2v`、`minimax-h3-r2v`，请求支持 H3 的自定义画幅和 3–15 秒单段时长。取消任务通过 `failed` 和 `error.code=cancelled` 表示，以便客户端复用现有轮询逻辑。共享 SQLite 队列和成片保存在实例运行目录，在 DSW 使用 `/tmp`。单 GPU 按 FIFO 串行执行。协议与部署选项见 [配套资产 README 的 API 接入](../README.md#接入-openai--sora-视频-api)。

次元创作预置 H3 模型使用 MiniMax H3 V2 原生视频协议：创建 `/v2/video_generation`，查询 `/v2/query/video_generation/{task_id}`，素材通过 `/v1/files/upload` 和 `purpose=video_generation_input` 上传后以 `mm_file://` 引用。首尾帧与多参考素材使用原生 `content` 和 `role`。Tela 专属推理参数通过 `extensions` 交给本地 Studio 映射；OpenAI `/v1/videos` 通用接口仍供其他客户端使用。实现与依据见[内置视频协议说明](../代码/infinite-canvas/apps/docs/content/docs/development/builtin-call-scripts.mdx#视频协议)。

Studio 与视频 API 共用推理方案和参数校验。默认 Pika FL2VA 使用官方六步噪声表；Ref2VA Pika 和 AnyFlow 在 `/render` 选用与主模型匹配的 Tela 官方 preset。preset 管理适配器、采样器、CFG、shift 和步数时，常驻 `serve` 不重复传这些参数；视频解码精度可独立覆盖。自定义采样参数才展开为 serve 配置。AnyFlow 使用官方 T2VA 与 Ref2VA preset：FL2VA 文生和首尾帧用 T2VA，Ref2VA 多参考用 Ref2VA。

Studio 首次启动以用户指定的 `sky-defaultjshdakl23456` 初始化该仙宫云实例的 API Key，并按当前实例 ID 持久保存。用户可在 API 接入面板随机轮换，旧 Key 即刻失效，后续重启沿用新值。面板通过同源请求读取完整 Cookie 请求头，支持 HttpOnly Cookie，只在响应和当前页面内展示，不写入文件和日志。参考 `qwen3-tts-service` 的 `/api/credentials`。访问页面的人可查看和轮换实例 Key，因此面板需位于受控实例入口之后。见 [配套资产 README 的 API 接入](../README.md#在-studio-复制接入配置)。

次元创作读取 H3 Studio 运行状态和释放显存统一走现有 NetworkAdapter，不给 Studio 增加宽松 CORS；纯 Web 模式只说明跨域限制，并按当前渠道配置提供 API 参数复制。复制 API 配置与 Studio「复制配置」格式一致，界面只显示 Key 尾号并提示含密钥请妥善保管；通过本地代理读取 `/api/video-config` 拿不到浏览器 Cookie 时显示「无」，不伪造 Cookie。设置「本地存储」浏览分类内容只通过 StorageInspectionAdapter 与已有预览，提示词缓存位于浏览器本地存储，由设置页单独统计和清除，清除后刷新提示词查询缓存。

切换 H3 海螺视频模型（文生、图生、多参考）时清空 `H3_INFERENCE_FIELDS` 中的全部方案参数（含推理方案、步数、采样器、CFG、shift、噪声表、LoRA、主模型、VAE、CRF、像素格式），推理方案默认选中皮卡快速；用户选定的时长、分辨率、尺寸、声音、随机种子和显存预算保持不变。

「暗色放映室」的作品库读取网页和 API Key 任务。复用把旧任务的提示词、生成参数和仍存在的素材载入创作页，随后提交会分配新的任务编号和输出文件。API 输出使用 `video_<job_id>.mp4`，网页媒体接口、单条下载和批量下载均允许该文件名。多参考详情按 `payload.refs` 的原始顺序展示素材，并给出 `Picture N`、`Video N` 和外部音频标签。历史记录缺少显示名称时回退到文件标识。记录保留时，页面会明确标出已清理的素材或成片。参见 [配套资产 README](../README.md#创作任务与作品复用)。

## 海螺协议与 New API 对接

Studio 要作为 New API 的海螺渠道上游，协议按官方标准而不是一套标准套所有模型。V1 与 V2 各自维护模型能力表（`HAILUO_NATIVE_MODELS`、`H3_V2_MODELS`），模式、分辨率、时长、比例限制都从表里取：`T2V-01` 不能收图，`MiniMax-Hailuo-2.3` 没有尾帧，`MiniMax-Hailuo-02` 才有首尾帧，`S2V-01` 只收 `subject_reference`；V2 的文生必须给具体 `ratio`，首尾帧 `ratio` 恒为 `adaptive`。用户按模型 ID 选错时直接返回业务错误，不做静默降级；图片超过首尾帧两张时自动改走多参考（全能参考）生成。

New API 对上游的硬性要求决定了响应结构，改动查询接口时不能退回去：V1 创建要 `base_resp.status_code=0` 加 `task_id`，查询的 `status` 只能是 `Preparing/Queueing/Processing/Success/Fail`，成功要带 `file_id` 与 `video_width`/`video_height`（New API 按宽高字符串里的分辨率数字反推结算档位，必须返回请求档位的规范宽高，不能返回 32 对齐的本地成片尺寸，否则 512P 与 1080P 会被算成 720P），`GET /v1/files/retrieve` 的 `download_url` 必须绝对并免鉴权可 GET。V2 查询必须是 `{task:{...}}`，`status` 用 `queued/running/succeeded/failed/cancelled`，失败的 `task.error.message` 作为任务失败原因，成功时 `task.content.url` 会被调用方无鉴权下载，所以必须是签名绝对地址；结算读取 `task.resolution` 与 `task.usage` 的 `output_seconds`、`input_image_count`、`input_seconds`。两套协议都不实现 `callback_url`，调用方轮询。New API 只把 `MiniMax-H3`、`MiniMax-H3-Max` 当 V2 模型，`Highspeed`、`Lite` 会被路由到 V1。
## Tela 升级与 AnyFlow

2026-12-20，Tela 默认版本从 v0.5.8 升级到 v0.5.25（cu134，501,399,596 字节，SHA-256 `62d5e86b...`）。升级收益是 `/free` 原地释放显存、LiteCa/Tea/Taylor 步间缓存、`res_2s` 采样器、FP16 视频 VAE 解码，以及 `/livez`、`/readyz`、`/metrics`、`--ram-budget`、`--spill-dir` 等运维能力；本地同时保留 v0.5.8 回滚包（`ab84b671...`）。v0.5.23 起 `/render` 默认关闭，Studio 仍使用这套同源本地接口，所以 `server.py` 启动 Tela 时固定带 `--allow-legacy-render`，`server.py` 与 Tela 必须一起升级；v0.5.8 的 `tela serve` 不认识该参数，回滚必须连 Studio 旧代码一起恢复，不能只换安装包。步间缓存按请求级 `step-cache=` 下发，不进入常驻 `serve` 参数，不触发重启，也不属于采样覆盖，因此不会取消 Pika/AnyFlow 的官方 preset；`res_2s` 与 `fp16` 解码则分别按采样器和 serve 参数生效。

Tela 默认版本升级到 v0.5.8，选择 cu134 构建：驱动 610.43.03 满足 R580+，包体 482 MB 比 cu128 的 611 MB 小，且包含 L2 cache hint 优化。官方无后缀包名继续等同于 cu128，保留兼容；本地 `代码/resource/` 的 v0.5.1 备用包只用于回滚，不再作为默认安装源。

AnyFlow 2.0 四步蒸馏采用请求级集成，不单独启动推理服务：Tela 的 `/render` 原生接受顶层 `preset` 字段。FL2VA 文生和首尾帧使用 `anyflow2-t2va`，Ref2VA 使用 `anyflow2-ref2va`；preset 自带 `steps=4`，Studio 不再重复传步数。显式改步数等采样参数时展开同一套 preset 配置。适配器放 `runtime/models/loras/`，两个文件均约 2.78 GB。preset 必须随 FL2VA/Ref2VA 主模型匹配，不能仅按素材是否带图片选择。

下载策略固定为「先测速、再选路径」：HuggingFace 文件优先用仙宫云官方镜像 `http://hf.x-gpu.com`（单文件替换域名 + `wget -nc -P`，仓库用 `HF_ENDPOINT` + `hf download`），实测 300–440 MB/s；GitHub Release 直连也可先测速（本实例约 24.5 MiB/s）。只有在专属镜像不可用时才用通用 hf-mirror 加 aria2 16 连接（约 15 MiB/s，且可能 TLS 中断），最后才本机下载后 SFTP 上传。注意该镜像对 16 GB 以上单文件会在 16.8 GB 处断开且不支持续传，34 GB 的全量社区主干不走它。

## 社区武戏档位

推理下拉分「文戏快速」与「武戏」两组，档位定义统一放在 `代码/inference_profiles.py`，服务端校验、Tela 启动参数、自检以它为准；网页、次元创作和文档按它同步档位名称与默认步数。新增社区档位时改这一处，再同步界面选项和文档。社区档位不用 Tela 官方 preset，由常驻 `serve` 传全量启动参数，LoRA 以 `--lora 文件:强度:fold` 在加载时融合，不占运行时显存；`lora_strength` 对社区档位表示整组倍率，默认 1 即作者推荐配比，服务端按默认总权重乘以倍率后不得超过 1.65（这个上限是本次档位设计的边界，调整前需确认）。社区 LoRA 要求触发词在提示词开头，只在 `run_render` 发给 Tela 的请求副本里补，重复提交不叠加，保存的配方和标题保持原文。社区权重不纳入 `bootstrap.py` 自动下载清单（`MODEL_FILES` 仍只有 8 个 convrot 文件），需按《武戏社区模型下载指南》手动下载；自检的 `models_community` 只作静默提示，并在 `profile_missing` 中按档位与 FL2VA/Ref2VA 列出缺失文件，前端和提交拦截只拦当前所选档位缺文件的请求。功夫 V7 组合按作者要求绑定全量 FL2VA/Ref2VA 主干，其余档位沿用剪枝主干。切换推理方案时前端清空已填的步数、采样器、CFG、shift、自定义噪声表和 LoRA 强度，让新方案的推荐默认值生效；界面占位提示按档位显示推荐采样参数，主模型、VAE 编解码、CRF、像素格式等通用设置保持不变。

武戏档位（原版 H3 32 步与四个社区 25 步档位）默认启用 LiteCa 步间缓存，文戏快速档（皮卡 6 步、AnyFlow 4 步）默认关闭。默认采样与步间缓存推荐统一收在 `inference_profiles.py` 的 `PROFILE_SAMPLING`：界面占位提示、提交留空时的服务端默认值（`effective_step_cache`、`inference_steps`、`tela_model_args`）和 `preflight.py` 的方案标签共用这一份；Studio 网页通过 `GET /api/inference-profiles` 读取分组、名称、默认采样与 `step_cache` 重建推理下拉，`studio.js` 只保留首屏兜底，不再硬编码方案默认表；次元创作面板目前仍按同一默认值同步静态表。用户显式选择 `off` 表示关闭，显式 `tea`/`taylor` 优先于推荐值；`step_cache` 仍是请求级参数，不影响官方 preset 判定，也不触发 Tela 重启。留空默认不等于用户显式选择：界面在武戏档位显示「方案默认（LiteCa）」，切换方案清空后回到方案默认。云端实测确认 LiteCa 在 25/32 步上的耗时与画质前，调整默认值只改 `inference_profiles.py` 这一处（及次元创作静态表）。

2026-12-20，武戏档位升级采用 Tela 原生两段式复现 ShotVault v5.8 武戏工作流，不移植 GPL-3.0 的 ComfyUI 节点或代码，只提取两段 LoRA 链与权重、噪声表、拆分点和采样器（一采 `er_sde` → 二采 `lcm`）；原 25 步单段 `combat` 由两段式 `combat`（8+6，交接 0.815）和 `combat_fast`（6+6，交接 0.885）取代，`wushu`、`realism`、`camera` 等普通社区档位不变。两段式档位固定分段、采样器、噪声表并关闭步间缓存（不发送 `step-cache`），服务端拒绝显式 `steps`/`sampler`/`knots` 与 `step_cache` 非 `off`；`lora_strength` 是两段共同倍率且不受普通档位 1.65 上限约束，`cfg`/`shift` 可覆盖并同时作用于两段。两段必须共用同一张完整噪声表与同一个非 0 种子，Studio 将 -1/0 解析为非 0 随机值并以 `result.seed` 返回。第一段用 Tela CLI 独立进程（`--stop-after-step N -o pass1.safetensors`，用 `--prompt @文件` 避免命令行长度问题），第二段由 serve 的 `/render` 带 `canvas=` 与 `resume-step=N` 续跑；第一段先停常驻 serve 独占显存，结束后再拉起。新增 5 个 LoRA 的来源于 2026-12-21 核实并写入指南：turbo 两个来自 `lightx2v/Minimax-h3-Turbo`，受击反应来自 `RunningHubAI/rh-bunny-h3-impact-response-slider-lora`，运动滑块来自 `RunningHubAI/rh-h3-speed-slider-1.1-lora`；DMAD rank 39 在公开仓库没有同名文件，采用 AutoDL 公共库中 metadata 为 `sv_fro: 0.95 from 384`、平均 rank 39.40 且与官方 DMAD 4step full critic 权重余弦 0.9605 的压缩版（`5e/89/b7/...`），明确这是基于元数据与权重的映射、未与 ShotVault 原文件逐字节比对；两段式档位没有触发词。

## AutoDL 公共模型库软链

2026-12-20 用户决定：公共模型库的软链由部署者手动搜索挂载区后写死（`models/` 直接指向 `/.autodl-model/data/...` 或实例已有真实文件），暂不实现「启动时自动扫描公共库并建软链」；两个文件确认一模一样（同尺寸且内容一致）时随便挑一个即可；同尺寸但内容/元数据不同、本地无法区分时先不挂并说明，待确认归属后再写死。该待执行计划只写在 `代码/bootstrap.py` 的 `PUBLIC_MODEL_ROOTS` 旁注释与《AutoDL 部署》第 2.3 节，后续排期再实现自动识别。判断挂载区文件归属只查实例挂载区和实例本地文件，不查 ModelScope 等外部接口。
