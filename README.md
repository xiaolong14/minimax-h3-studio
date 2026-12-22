# MiniMax H3 Studio

MiniMax H3 Studio 是运行在 [Tela](https://github.com/sfumato-ai/tela) 推理引擎上的视频生成工作台，支持文生视频、首尾帧图生视频和图像、视频、音频混合参考，自带 OpenAI / Sora 兼容的视频 API。配套的**次元创作**可视化画布基于 [basketikun/infinite-canvas](https://github.com/basketikun/infinite-canvas)（MIT）二次开发，作为本地创作主入口，启动时自动拉起 Studio 并预置本地渠道。

Studio 默认使用冷石墨深色创作工作区，可切换浅色，包含顶部导航、工作区侧栏、输出监视器、任务状态、作品库和作品详情。使用 H3 INT8、Pika LoRA 和 Tela Spark 稀疏注意力。

默认生成 **横屏 480P（864×480）、约 3 秒（73 帧）、自动显存预算**。三种模式均可选横竖 480P、720P、原生 1080P 档、常用比例及自定义尺寸。点击生成时才加载模型。

## 目录结构

```text
MimaxH3-Studio/
├── AGENTS.md                # 项目规范与长期记忆入口
├── README.md                # 项目说明、共用功能与 API 接入
├── memory-bank/             # 项目现状、决策与经验
│   ├── progress.md
│   ├── decisions.md
│   └── lessons.md
├── 代码/                    # 部署到服务器的配套文件
│   ├── start.sh
│   ├── bootstrap.py
│   ├── doctor.sh             # 启动环境自检
│   ├── applog.py             # 控制台与文件双写日志
│   ├── preflight.py          # 运行环境只读自检
│   ├── inference_profiles.py # 社区武戏档位组合与默认参数
│   ├── server.py
│   ├── index.html
│   ├── studio.css
│   ├── studio.js
│   ├── video_api.py
│   ├── video_jobs.py
│   ├── portal.py             # 对外端口代理，改写来源头解决 403
│   ├── infinite-canvas/     # 次元创作（主入口）
│   └── resource/            # 本地备用的 Tela Linux 预编译包
├── 文档/
│   ├── AutoDL部署.md
│   ├── DSW部署.md
│   ├── 仙宫云部署.md
│   ├── 武戏与连续视频优化方案.md
│   ├── 武戏社区模型下载指南.md   # 社区武戏档位权重清单与下载校验
│   └── H3分镜提示词与画质增强研究.md
├── 脚本/
│   └── package-update.ps1    # 生成轻量代码更新包
└── 素材/
    ├── 仙宫云/              # 镜像封面与图标
    └── UX设计稿/            # 界面设计稿
```

## 环境部署

两个环境共用 `代码/` 目录中的配套文件，按所用平台选择对应文档。

部署后以 **次元创作** 为主入口（7861），H3 Studio（7860）作为它的本地视频渠道。次元创作启动时自动预置「MiniMax H3 Studio（本地）」渠道，地址 `http://127.0.0.1:7860/v1`，包含 `minimax-h3-t2v`、`minimax-h3-i2v`、`minimax-h3-r2v` 三个模型；本地模式由服务端转发模型请求，保留回环地址即可。

如果「设置 → 渠道」中 H3 模型仍显示「Videos 协议视频」，两张图会在次元创作的通用脚本中被拦截。使用 CLI 构建版时，在 `代码/infinite-canvas/` 下运行 `pnpm install --frozen-lockfile` 和 `pnpm build:cli`，再用同一工作区重启工作台并刷新页面。预置渠道中的三个模型应显示「MiniMax H3 V2 视频（Studio 扩展）」。旧渠道会在加载时从 OpenAI Videos 调用脚本迁移到 H3 V2。手动添加 MiniMax H3 模型时可在模型行选择同名脚本；直接调用 MiniMax 云端 API 时使用官方模型 ID（如 `MiniMax-H3`），本地 H3 Studio 的推理扩展则使用预置 `minimax-h3-*` 模型。用 `minimax-h3-i2v` 按首帧、尾帧顺序添加两张图再提交。

Linux 上由次元创作自动启动 H3 时会执行 `bootstrap.py`，沿用 `TELA_DATA_ROOT`（默认 `/tmp/tela-h3-runtime`），由它设置 `TELA_BIN`、模型目录和 `PATH`，不要再直接启动 `server.py`。`H3_STUDIO_AUTOSTART=0` 可关闭自动启动，改为手动执行 `代码/start.sh`；`H3_STUDIO_BOOTSTRAP` 和 `H3_STUDIO_SERVER` 可覆盖脚本路径。

本版使用官方 **Tela v0.5.25 Linux x86_64 预编译包（cu134 构建）**，启动器默认下载 `tela-linux-x86_64-cu134.tar.gz` 并校验 SHA-256 `62d5e86b...`。本地 `代码/resource/` 保留两份带版本号的备用包：`tela-linux-x86_64-v0.5.25-cu134.tar.gz`（当前版本，约 478 MiB）和 `tela-linux-x86_64-v0.5.8-cu134.tar.gz`（回滚，约 460 MiB）。解压与运行都在 GPU 服务器上完成，安装后的位置、缓存目录和权重路径见两份部署文档；升级后的云端验证步骤见 [Tela v0.5.25 升级验证清单](<文档/Tela v0.5.25升级验证清单.md>)。

服务器已有同版本 Tela 或 SHA-256 匹配的安装包时，只同步变更的 Studio 文件。模型权重启动时按文件是否存在来复用，不对已有权重做 SHA-256 全量校验。缺少的权重会在启动器里自动下载；**下载失败或缺依赖不再阻断启动**，页面照常打开，缺失项由顶部提示条列出。GPU 未就绪时启动器跳过权重下载，避免白占磁盘。

| 环境 | 部署文档 | 特点 |
|---|---|---|
| 阿里云 DSW | [DSW部署.md](文档/DSW部署.md) | 运行目录在 `/tmp`，支持 ModelScope 内网下载 |
| 仙宫云 | [仙宫云部署.md](文档/仙宫云部署.md) | 应用与模型在 `/root/tela-h3`，支持镜像部署与开机自启 |
| AutoDL | [AutoDL部署.md](文档/AutoDL部署.md) | 模型走公共库软链，6006/6008 经 `portal.py` 对外，无卡模式本地构建 CLI |

## 共用功能

### 运行环境提示与日志

服务永远会起来，缺依赖只提示不退出。启动时服务器上出错（磁盘、队列、端口、权重、GPU）都只降级：运行目录不可写切到临时目录、任务库打不开切到临时库、端口被占顺延到下一个可用端口。

| 位置 | 内容 |
|---|---|
| 页面顶部提示条 | 缺什么、怎么补、当前还能用哪些模式；可关闭，问题变化后会再次出现 |
| 提示条「怎么补」 | 逐项列出现状、影响和修复动作，底部可「重新检查」 |
| 点生成前 | 先按当前模式核对依赖，缺东西当场在对话气泡里说明，不排进队列白等 |
| 设置 → 运行状态 | 显存、内存、磁盘余量、数据目录和日志路径 |

日志写入运行目录下的 `logs/studio.log`，包含启动、自检、推理服务启停、每条任务的提交与失败原因；Tela 自身输出仍在 `logs/tela.log`。控制台输出也会同步进 `studio.log`。

| 环境变量 | 默认 | 作用 |
|---|---|---|
| `TELA_LOG_LEVEL` | `info` | `debug`、`info`、`warn`、`error` |
| `TELA_STUDIO_LOG` | `<运行目录>/logs/studio.log` | 覆盖页面服务日志路径 |
| `TELA_LOG_MAX_BYTES` | 5 MiB | 单个日志文件上限，超出后轮转保留 3 份 |

生成失败的对话气泡只给一句人话和一句处理建议（显存不足、权重缺失、FFmpeg、驱动不匹配等常见原因已归类），完整原始日志留在文件里。

### 创作、任务与作品复用

- **创作**支持连续提交。生成期间可编辑下一条，或转到作品库播放和下载先前的成片。
- **任务**查看排队、加载、生成和停止状态。运行时显示已耗时、当前阶段计时、目标片长、显存和内存。可取消单条排队任务、停止运行中的任务，或从任务历史复用失败任务的设置。
- **作品库**可搜索提示词或任务编号，按生成模式筛选，并下载单条 MP4 或最多 12 条作品的 ZIP。网页生成和 API Key 创建的任务都会显示在这里，卡片与详情会标出来源。
- **作品详情 → 复用参数和素材**把提示词、模式、尺寸、帧数、种子、质量、显存预算、Spark、输出声音及原有上传素材带回创作页。多参考素材按提交顺序显示 `顺序 1`、`顺序 2`，并同时标出 `Picture N`、`Video N` 或外部音频编号。素材保留原有槽位与顺序，编辑后提交会生成独立的新作品，原记录及成片保留。当前标签页有未提交的修改时，可暂存后复用，也可恢复之前的草稿。
- 任务记录还在时，已失效的素材会被标出，剩余参数和素材仍可复用。DSW 的记录、原素材和成片都位于 `/tmp/tela-h3-runtime/`，清空临时盘后需重新上传素材和生成视频。

### 画幅与自定义尺寸

| 档位 | 横屏 | 竖屏 |
|---|---|---|
| 480P | 864×480（默认） | 480×864 |
| 720P 档 | 1280×704 | 736×1312 |
| 原生 1080P 档 | 1920×1088 | 1088×1920 |

常用比例另有 1:1（512×512）、4:3（640×480）、3:4（480×640）及 21:9（896×384）。选「自定义」可输入宽高，例如 1024×1024。宽高都须为正的 32 倍数，总像素数上限为 2,088,960。1080P 档使用对齐后的实际尺寸直接推理。[Tela 尺寸规则](https://github.com/sfumato-ai/tela/blob/v0.4.3/native/apps/h3/serve.cpp#L195-L197)

### 显存预算与释放

| 选项 | 使用方式 |
|---|---|
| 自动（默认） | Tela 按当前显卡和可用显存规划，可能常驻更多权重 |
| 6GB | 最低预算，更多权重通过主机内存搬运 |
| 8GB / 12GB / 16GB | 提高预算可让更多权重常驻 GPU，实际占用和耗时以实测为准 |

低显存预算传给 `tela serve --vram-budget ...`。它依靠分块驻留、锁页主机内存和按阶段换入/换出，不会把约 19.5 GiB 的 INT8 权重文件变小。官方在 RTX 4090 上用 6GB 预算演示了约 3～5 秒的 Ref2VA 案例，报告峰值约 5.4～6.0 GiB；这不是当前 A10 的实测，也不代表任意模式、720P、15 秒都能保持该峰值。[官方案例](https://github.com/sfumato-ai/tela/tree/v0.4.3#1--character-swap-from-21-gb-down-to-6-gb-vram-ref2va) · [内存流式加载机制](https://github.com/sfumato-ai/tela/blob/v0.4.3/docs/tricks.md#1-memory-pcie-vmm--streaming-16-tricks)

旧版启动时调用 `ensure_mode("text", True)`，没有设置显存预算，导致页面刚打开就按 `auto` 加载 FL2VA；这是此前截图中高占用的已知代码原因。新版页面空闲启动不加载权重，点击“释放 Tela 占用的显存”会优先调用 Tela `POST /free` 原地释放显存并保留进程，下次生成约半秒内恢复；旧版或不支持 `/free` 时回退为停止 Tela 推理进程，卸载其 CUDA 上下文与模型，下次生成重新加载。整张显卡上的其他进程仍可能占用显存。

任务页的「运行状态」每 5 秒更新显存与内存用量，显示当前已用 GiB、总量和百分比。显存统计整张显卡。内存优先显示容器限额及扣除非活跃文件缓存后的用量。没有读到更小的容器限额时，显示 Linux 系统内存用量（总量减去可用内存）。

### 后台生成与刷新恢复

点击生成后，页面显示排队、加载或生成状态，并列出目标视频时长。从开始加载起，任务耗时每秒更新，完成、失败或停止后显示总耗时。Tela 在整段生成后写出视频，成片时长由浏览器读取。刷新同一标签页可以继续查看任务和计时。

任务写入运行目录的 `jobs.sqlite3`。重启且临时盘仍在时，排队任务继续执行，已完成的记录和成片仍可查询。重启前被中断的执行任务会标记失败。

生成时点击「停止生成」即可取消。排队任务直接取消。正在加载或生成的任务会结束本次 Tela 推理进程并清理未完成的视频，下一条任务按需加载模型。已经完成的成片可继续播放。

接口调用方用 `POST /api/render` 提交任务，收到 `202 Accepted` 和 `job_id` 后，轮询 `GET /api/jobs/<job_id>`。调用 `DELETE /api/jobs/<job_id>` 可停止任务，在 `cancelling` 时继续查询，直到 `cancelled`。

### 图生与多参考

- **图生 FL2VA** 的首帧、尾帧可以分别上传，只用其中一帧也可以生成。首尾用同一张图可以做循环。文生和图生都可另加一条外部音频。
- **多参考 Ref2VA** 可同时添加最多 9 张图片、16 段引导视频和 4 条外部音频，至少提供一张图或一段视频。图片、视频按各自的上传顺序编号，例如 `<Picture 1>` 和 `<Video 2>`。生成声音时，带原声的参考视频还可通过 `<Audio 1>`、`<Audio 2>` 等引用。上传的素材单个最多 20 MiB，保存在运行目录的 `input/` 下。[Tela 多参考视频示例](https://github.com/sfumato-ai/tela/blob/v0.5.25/README.md#2--multi-reference-videos-video-1k)
- **多条外部音频**在生成前编码为临时 RefMod，一起参与生成。每条最多取前 30 秒。RefMod 不分配 `<Audio N>` 提示词编号。多条音频会增加预编码和模型重新加载的时间。[Tela RefMod 文档](https://github.com/sfumato-ai/tela/blob/v0.5.25/docs/cli.md#reusable-latent-modules-tela-refmod--refmod)
- **输出声音**默认由模型生成，也可静音。选「沿用输入音轨」时，多段视频须另传外部音频。网页默认使用第一条外部音频，API 可通过 `source_audio` 指定。其他外部音频仍作为生成参考。单段视频未提供外部音频时可沿用该视频原声。

### 主模型、推理方案与解码

高级参数以 Tela v0.5.25 为运行环境。在次元创作的创作页或视频节点，选 H3 模型后打开「高级参数」。Studio 网页直接选「推理」，点「高级」即可独立设置主模型、步数和视频 VAE 解码。

| 设置 | 实际作用 |
| --- | --- |
| 主模型 `checkpoint` | H3 的主体权重负责生成视频和声音。文生可以选 FL2VA 或 Ref2VA，首尾帧使用 FL2VA，多参考使用 Ref2VA。随项目准备的两套主权重均为 INT8。 |
| 推理方案 `inference` | 分「文戏快速」和「武戏」两组，见下表。皮卡文戏快速和 AnyFlow 2.0 用官方 LoRA 和 Tela 官方 preset；原版 H3 使用无 LoRA 的 32 步 Euler 配置；普通社区武戏档位按作者推荐配比堆叠多个 LoRA，默认 Euler 25 步、CFG 1.0、shift 12/3；武戏双段组合与武戏双段提速组合（`combat`、`combat_fast`）按 ShotVault v5.8 武戏工作流的组合方式，用 Tela 原生两段式执行：第一段 CLI 跑高噪声步并写出 latent，第二段 serve 续跑低噪声步，两段使用各自的 LoRA 链、采样器和固定噪声表。默认设置交给 preset，服务启动参数不重复覆盖。 |
| 适配权重 `lora` 与强度 `lora_strength` | LoRA 叠加在与之匹配的主模型上。皮卡和 AnyFlow LoRA 为少步生成训练，选择方案会加载对应文件；社区档位同时加载多个 LoRA，在加载时融合（fold），不占额外显存。默认强度 1.0；原版 H3 不加载 LoRA；社区档位里 `lora_strength` 是整组倍率，默认 1，普通社区档位整组总权重上限 1.65，两段式武戏档位同时作用于两段 LoRA 链且不受该上限约束。 |
| 采样步数 `steps` | H3 反复更新潜变量的次数。留空沿用方案调度。Pika 显式填写 6 步时仍沿用官方固定噪声表，其他自定义步数按方案参数计算。不同方案的步数不能直接比较生成质量。两段式武戏档的步数由档位固定（8+6 或 6+6），界面禁用且接口拒绝显式传值。 |
| 采样器 `sampler` 与引导 `cfg` | 采样器决定每步如何更新。可选 `lcm`、`euler`、`piflow`、`res_2s`、`euler_ancestral` 等；`res_2s` 为两阶段指数 RK 求解器，每步 2 次函数评估。CFG 越高通常越强调文字条件，也可能让结果变得不自然。使用分窗时 Tela 限制 CFG 不超过 1。两段式武戏档固定为第一段 `er_sde`、第二段 `lcm`，界面禁用且接口拒绝显式传值；CFG 可覆盖并同时作用于两段。 |
| 调度 `shift` 与 `knots` | `shift` 分别调整视频与音频的噪声调度，例如 `12/3`。`knots` 直接指定递减的视频噪声表，以 0 结尾。三个数对应两步，和显式步数须一致。两段式武戏档使用固定噪声表和拆分点，`knots` 界面禁用且接口拒绝显式传值；`shift` 可覆盖并同时作用于两段。 |
| 步间缓存 `step_cache` | 复用相邻采样步的结果提速，可选 `liteca`（LiteCa，25/32 步推荐）、`tea`、`taylor`，选「关闭」（`off`）停用。原版 H3 32 步和普通社区武戏 25 步默认用 `liteca`，文戏快速档和两段式武戏档默认关闭；两段式武戏档固定关闭、不发送 `step-cache`，接口也只接受留空或 `off`。留空按方案推荐值生效，显式填写优先。仅对 10 步以上的确定性采样生效，少步蒸馏和随机采样器会自动跳过；按单次生成传递，不重启推理服务。 |
| 视频 VAE 编码 `vae_video_enc` | 把首尾帧和视觉参考转换成模型使用的潜变量，可选择 INT8 或 FP16。 |
| 视频 VAE 解码 `vae_video_dec` | 把采样后的潜变量还原成画面。可选 INT8、INT8:BF16、INT4、FP16。INT4 依赖 SM 86/89；FP16 需要随启动器下载的 `vae/minimax_h3_video_vae_fp16.safetensors`，解码较慢但保留更多细节。 |
| 成片压缩 `crf` 与 `pix_fmt` | H.264 的 CRF 为 0–51，越小压缩损失越少。4:2:0 播放兼容性更好，4:4:4 保留更多颜色细节。这两项按单次生成应用，不会重启推理服务。 |

| 分组 | 推理方案 | `inference` | 底座 | 默认采样 | 自动补的触发词 |
| --- | --- | --- | --- | --- | --- |
| 文戏快速 | 皮卡文戏快速（6 步） | `pika` | 剪枝 FL2VA / Ref2VA + Pika LoRA | LCM 6 步、CFG 1.0（官方 preset / 固定噪声表） | — |
| 文戏快速 | AnyFlow 2.0（4 步） | `anyflow` | 剪枝 FL2VA / Ref2VA + AnyFlow LoRA | Euler 4 步、CFG 1.0、shift 12/3（官方 preset） | — |
| 武戏 | 原版 H3（32 步，无 LoRA） | `base` | 剪枝 FL2VA / Ref2VA | Euler 32 步、CFG 4.5、shift 6/3、LiteCa | — |
| 武戏 | 功夫 V7 组合（25 步） | `wushu` | 全量 FL2VA / Ref2VA | Euler 25 步、CFG 1.0、shift 12/3、LiteCa | `wushu_action` |
| 武戏 | 武戏双段组合（8+6 步） | `combat` | 剪枝 FL2VA / Ref2VA | 两段式：一采 `er_sde` 8 步 → 二采 `lcm` 6 步，CFG 1.0、shift 12/3、固定噪声表、关闭步间缓存 | — |
| 武戏 | 武戏双段提速组合（6+6 步） | `combat_fast` | 剪枝 FL2VA / Ref2VA | 两段式：一采 `er_sde` 6 步 → 二采 `lcm` 6 步，CFG 1.0、shift 12/3、提速噪声表、关闭步间缓存 | — |
| 武戏 | 写实人像（25 步） | `realism` | 剪枝 FL2VA / Ref2VA | Euler 25 步、CFG 1.0、shift 12/3、LiteCa | `r34l1sm` |
| 武戏 | 运镜强化（25 步） | `camera` | 剪枝 FL2VA / Ref2VA | Euler 25 步、CFG 1.0、shift 12/3、LiteCa | `camera motion` |

社区武戏档位需要手动下载社区权重（社区 LoRA 与功夫 V7 用的 2 个全量 34 GB 主干），不下载不影响文戏快速档和原版 H3；缺权重时提交前会拦下并列出缺少的文件。两段式武戏档位另需 5 个 LoRA（公开来源、大小与 SHA-256 见指南；其中 DMAD 4 步 LoRA 在 AutoDL 公共库使用按 metadata 与权重比对确认的 rank 39 压缩版），和已有的打斗 V2、动作连贯修复 V2 共 7 个；两段式使用 Tela 原生能力，不依赖 ShotVault 的 ComfyUI 节点或代码。触发词只在真正发给 Tela 的请求里补到提示词开头，作品配方和标题保留原文。每个组合的 LoRA 配比、完整文件清单、下载与校验命令见 [武戏社区模型下载指南](文档/武戏社区模型下载指南.md)。

切换推理方案时会清空步数、采样器、CFG、shift、自定义噪声表、LoRA 强度和步间缓存，按新方案的推荐默认值生效（见上表「默认采样」）；主模型、视频 VAE 编解码、CRF 和像素格式等通用设置保持不变。普通武戏档位默认启用 LiteCa 步间缓存，需要基线对比时在「步间缓存」里选「关闭」；两段式武戏档位固定关闭步间缓存，旧草稿/次元创作记录里残留的步数、采样器、噪声表和步间缓存值会被忽略或清空。

例如多参考选择 Ref2VA、AnyFlow、6 步、INT8 解码。切换到 8 步对比时可以保留模型、解码、种子、尺寸和素材。AnyFlow 需要在模型目录准备对应的适配权重。首尾帧使用 FL2VA 主权重与 T2VA 适配器，多参考使用 Ref2VA 主权重与 Ref2VA 适配器。武戏可以先用「武戏双段提速组合」快速试构图和动作（需 7 个 LoRA），正式出片用「武戏双段组合」，要更完整的动作表现再按指南准备「功夫 V7 组合」。 [AnyFlow 文件](文档/仙宫云部署.md#anyflow-20-四步蒸馏适配器) · [武戏社区模型下载指南](文档/武戏社区模型下载指南.md) · [Tela v0.5.25 CLI 参考](https://github.com/sfumato-ai/tela/blob/v0.5.25/docs/cli.md)

## 视频 API 与协议

Studio 当前有三套创建入口，路径、协议字段和素材限制不同，创建接口均使用 Bearer Key 鉴权。普通 OpenAI/Sora 客户端用第三套；次元创作预置渠道使用 H3 V2；海螺官方 SDK 或客户端按其协议选择 `/v1` 入口。

| 协议 | 创建与查询 | 素材与主要限制 |
|---|---|---|
| **H3 V2 原生多模态** | `POST /v2/video_generation`；`GET /v2/query/video_generation/{task_id}` | `content` 用 `text` 加 `image_url`、`video_url`、`audio_url` 表达；首帧、尾帧用 `role=first_frame`、`last_frame`（各一张），多模态参考用 `reference_image`、`reference_video`、`reference_audio`。首尾帧与参考素材不能混用；参考图最多 9 张，参考视频和参考音频在不指定 `extensions.size` 时各最多 3 个。无 `role` 的图片不超过两张时按首帧、尾帧顺序补位，超过两张自动改为全部参考图。模型按官方档位校验：`MiniMax-H3` 支持 480P/768P/2K、4–15 秒；`MiniMax-H3-Highspeed`、`MiniMax-H3-Lite`、`MiniMax-H3-Max` 支持 480P/768P，其中 Max 最小时长 5 秒，Lite 的多参考必须显式指定 `ratio`。文生视频必须给具体 `ratio`，首尾帧的 `ratio` 恒为 `adaptive`。素材可先经 `POST /v1/files/upload` 上传，再用 `mm_file://<file_id>` 引用。Tela 参数放在 `extensions`。 |
| **海螺原生 `/v1`** | `POST /v1/video_generation`；`GET /v1/query/video_generation?task_id=...`；`GET /v1/files/retrieve?file_id=...` | 九个官方模型按各自能力校验，不共用一套参数：`T2V-01`、`T2V-01-Director` 只作文生（720P、6 秒）；`I2V-01`、`I2V-01-Director`、`I2V-01-live` 只收首帧（720P、6 秒）；`S2V-01` 只收 `subject_reference` 主体参考；`MiniMax-Hailuo-2.3` 支持文生与首帧（768P/1080P、6 或 10 秒，无尾帧）；`MiniMax-Hailuo-2.3-Fast` 只支持首帧图生；`MiniMax-Hailuo-02` 是唯一支持首尾帧的模型，也是唯一支持 512P 的模型（首尾帧不能用 512P）。1080P 只支持 6 秒。查询成功时返回 `file_id` 与按请求档位对应的规范 `video_width`、`video_height`（512P 910×512、720P 1280×720、768P 1366×768、1080P 1920×1080）；本地推理与成片尺寸仍按 32 对齐（如 512P 864×480、1080P 1920×1088），查询用规范宽高是因为 New API 按宽高字符串里的分辨率数字反推结算档位。业务错误通过 HTTP 200 响应中的 `base_resp.status_code` 返回。 |
| **OpenAI / Sora** | `POST /v1/videos`，另有查询、取消、编辑、重混和续片接口 | 使用 `prompt`、`size`、`seconds`、`input_reference`、`last_frame`、`references` 等字段，详见下方说明。 |

三套接口共用 Studio 的 SQLite 任务队列、素材目录和作品库。**网页的 9 图 / 16 视频 / 4 音频上限不能直接套用到所有原生协议**，以对应协议和实际请求校验为准。

海螺两套协议都对多图做了兜底：图片超过首尾帧的两张时自动改走多参考（全能参考）生成。选择只支持首帧的模型却传尾帧、或给只支持首尾帧的模型传参考视频，会直接返回错误，不会静默忽略参数。

### 接入 New API

Studio 可以作为 New API 的海螺渠道上游，供其他调用方使用。

- 渠道类型选 MiniMax（`ChannelTypeMiniMax`），Base URL 填 Studio 的 HTTPS 根地址，**不要带 `/v1`**；Key 填 Studio 的实例 Key。
- V1 模型直接填官方九个 ID。H3 系列走 `/v2`，New API 目前只识别 `MiniMax-H3` 与 `MiniMax-H3-Max`；`Highspeed`、`Lite` 会被当作 V1 路由，不要在这条链路里使用。
- New API 在 V1 任务完成后会再请求 `GET /v1/files/retrieve`，V2 则直接下载 `task.content.url`。两者都是免鉴权签名地址，需要按下文设置 `TELA_PUBLIC_BASE_URL`，否则地址可能拼成内网或平台改写后的 Host。
- V2 的用量按查询返回的 `task.resolution`、`task.usage.output_seconds`、`task.usage.input_image_count`、`task.usage.input_seconds` 结算，Studio 已按这四个字段返回。
- V1 的结算档位由查询返回的 `video_width`、`video_height` 反推，Studio 已按请求分辨率档位返回规范宽高，512P 与 1080P 不会被本地 32 对齐尺寸误判为 720P。
- `callback_url` 在两套协议里都未实现，调用方需轮询查询接口。


### OpenAI / Sora 接口

第三方软件选择支持自定义模型的 **OpenAI/Sora 视频渠道**。Base URL 填 Studio 的 HTTPS 入口加 `/v1`，保留平台代理的路径前缀。如果客户端自动补 `/v1`，只填写入口。API Key 填启动时设置的值，模型从下表选择。

| 模型 ID | 输入 |
|---|---|
| `minimax-h3-t2v` | 文生视频，提供 `prompt`。 |
| `minimax-h3-i2v` | 图生视频，提供 `input_reference` 首帧、`last_frame` 尾帧，或两者一起传。 |
| `minimax-h3-r2v` | 多参考生成，`references` 传文件 ID 数组，最多 9 张图、16 段引导视频、4 条外部音频。至少有一张图或一段引导视频。 |

省略 `model` 时，Studio 按输入素材选择模型。

### 启用接口

Studio 首次启动时会自动初始化 API Key，默认值为 `sky-defaultjshdakl23456`。Key 保存在实例数据目录的 `.tela-video-api-key.json` 中，并设为仅 root 可读写。Studio 接口面板可随机生成新 Key。新 Key 会立即使旧 Key 失效，之后重启仍会沿用新值。仙宫云镜像部署到新实例时会检测 `XGC_INSTANCE_ID`，并重新初始化为默认 Key。该默认值仅用于本地回环服务，对外发布端口前请在「API 接入」面板轮换 Key，或通过 `TELA_VIDEO_API_KEY` 环境变量指定。

调用 `/v1` 时发送 `Authorization: Bearer <密钥>`。对外接入时可由 HTTPS 网关发布 `/v1/`，Studio 页面及其原有 `/api/` 接口应留在原有的平台鉴权或私有入口后。

### 在 Studio 复制接入配置

打开右上角运行状态胶囊或齿轮，在设置弹窗的「API 接入」区域查看配置。面板会显示当前页面对应的 API 地址（含平台代理前缀）、实例 Key、当前网页请求携带的完整 Cookie 头和模型 ID。Cookie 在服务器内存中随请求读取后直接返回，不写入文件或日志，关闭面板会从页面清空。此方式可取得 HttpOnly Cookie。直连仙宫云公网端口时实测仅凭 Bearer Key 即可读取模型列表，不需要 Cookie。只有目标代理另外要求登录态时，客户端才需要发送 `Cookie: <cookies>`。

需要更换 Key 时，点击「随机重新生成 Key」并确认。旧 Key 随即失效。Studio 页面没有账号登录时，能够访问实例页面的人都能读取或重置该实例 Key，镜像部署后请及时轮换。

海螺原生协议的 `files/retrieve` 会返回带签名的 `download_url`，客户端下载成片时可以不带 Authorization。地址优先取 `TELA_PUBLIC_BASE_URL`，否则按请求的转发头或 Host 推导。经过 `portal.py` 等会改写 Host、丢弃 `X-Forwarded-*` 的代理时，必须把 `TELA_PUBLIC_BASE_URL` 设置为浏览器可访问的 Studio 公网根地址；平台要求路径前缀时也保留该前缀，末尾不要带 `/v1`。变量需注入 Studio 进程；由次元创作自动拉起时，设置在次元创作的启动环境中并重启。若 7860 的 Studio 已在运行，必须先停止旧进程再重启，单重启次元创作只会复用旧进程，不会让它获得新变量。验收时确认返回的下载地址不含 `localhost` / `127.0.0.1`，且不带请求头 GET 能得到 `video/mp4`。AutoDL 示例见 [AutoDL 部署第 6 节](文档/AutoDL部署.md#6-启动服务)。

用 OpenAI Python SDK 提交、轮询并保存 MP4。将下面整块命令放在调用端的 Bash 终端执行，需要已安装 `openai`。

```bash
(
  set -e
  read -rp 'Studio Base URL（以 /v1 结尾）：' OPENAI_BASE_URL
  read -rsp 'Studio API Key：' OPENAI_API_KEY
  printf '\n'
  export OPENAI_BASE_URL OPENAI_API_KEY
  python3 - <<'PY'
import time
import uuid
from pathlib import Path
from openai import OpenAI

client = OpenAI()
job = client.videos.create(
    model="minimax-h3-t2v", prompt="一只橘猫坐在窗边，镜头缓慢拉近。",
    size="864x480", seconds="3",
    extra_body={"quality": "default"},
    extra_headers={"Idempotency-Key": str(uuid.uuid4())},
)
print(f"视频 ID：{job.id}", flush=True)
deadline = time.monotonic() + 7200
while job.status in {"queued", "in_progress"} and time.monotonic() < deadline:
    print(job.status, job.progress, flush=True)
    time.sleep(5)
    job = client.videos.retrieve(job.id)
if job.status != "completed":
    raise SystemExit(f"{job.id}: {job.status} {job.error or ''}")
target = Path(f"{job.id}.mp4")
with client.videos.with_streaming_response.download_content(job.id) as response:
    response.stream_to_file(target)
print(target.resolve())
PY
)
```

在调用端取消单个任务。运行中的任务可能先返回 `in_progress`，停止后查询会得到 `failed` 和 `error.code=cancelled`。

```bash
(
  set -e
  read -rp 'Studio Base URL（以 /v1 结尾）：' STUDIO_URL
  read -rsp 'Studio API Key：' STUDIO_KEY
  printf '\n'
  read -rp '要取消的 video_ ID：' VIDEO_ID
  curl --fail-with-body -sS -X POST -H "Authorization: Bearer $STUDIO_KEY" \
    "${STUDIO_URL%/}/videos/$VIDEO_ID/cancel"
  printf '\n'
)
```

### 接口一览

以下路径相对于以 `/v1` 结尾的 Base URL。

| 方法和路径 | 行为 |
|---|---|
| `GET /models` | 列出上表的三个 H3 模型。 |
| `POST /files` | 表单上传图片、视频或音频到 `file` 字段，`purpose` 填 `user_data` 或 `vision`。返回可复用的文件 ID。 |
| `POST /videos` | 提交文生、图生或多参考任务，立即返回 `VideoResource`。支持 JSON 和 multipart。 |
| `GET /videos` | 查询任务，可传 `limit=0–100`、`order=asc` 或 `order=desc`、`after=video_...`。从上一页的 `last_id` 继续。 |
| `GET /videos/{id}` | 查询元数据。 |
| `GET /videos/{id}/content` | 直接下载 MP4，支持 Range 和 HEAD。加 `variant=thumbnail` 或 `variant=spritesheet` 下载 WebP。 |
| `POST /videos/{id}/cancel` | 取消排队或执行中的任务，保留可查询的记录。 |
| `DELETE /videos/{id}` | 取消未结束的任务，删除成片，对列表和查询隐藏该记录。源片仍被队列引用时返回 409。 |
| `POST /videos/{id}/remix` | 传 `{"prompt":"..."}`，使用 Ref2VA 按原片引导重新生成。 |
| `POST /videos/edits` | 传 `video: {"id":"video_..."}` 和 `prompt`，或表单上传 `video` 文件。用 Ref2VA 按原片引导重新生成。 |
| `POST /videos/extensions` | 传 `video`、`prompt`、`seconds`。提取原片尾帧，用 FL2VA 生成后续片段，再拼接。新增时长为 3–20 的整数秒，默认 3 秒。返回 `seconds` 为总时长。源片限 0.5–120 秒，上传限 20 MiB。 |
| `POST /videos/characters` | 当前 H3 后端没有角色注册能力，返回 501。 |

- 创建时 `prompt` 必填，最多 32,000 字符。`seconds` 接受 **3–15 的整数**或其字符串，默认 3 秒，响应统一为字符串。
- `size` 用 `宽x高`，接受正偶数宽高。默认 `864x480`，也可传 `768x768`、`1280x720`、`1920x1080` 等。推理宽高向上对齐到 32 的倍数，对齐后像素总数最多 2,088,960，成片使用请求尺寸。
- `input_reference` 和 `last_frame` 可直接在表单上传图片，也可传 `{"file_id":"file-..."}` 或 `{"image_url":"..."}`。图片 URL 支持公网链接和 Base64 data URL。单个上传文件限 20 MiB。`references` 使用 `POST /v1/files` 或 Studio 页面上传得到的文件 ID，multipart 可将数组写成 JSON 字符串。OpenAI Python SDK 2.31 可以把首帧文件直接传给 `input_reference`，对象和扩展字段通过 `extra_body` 或 JSON 请求发送。
- 可选 `vram_budget=auto/6gb/8gb/12gb/16gb`、`audio=generate/forced/none`、`seed` 和 `spark`。省略 `vram_budget` 时按显卡自动规划。文生或图生用 `source_audio` 引用音频文件 ID。多参考将外部音频和视觉素材一起放进 `references`。如需指定成片音轨，填写 `audio=forced` 和对应的 `source_audio` 文件 ID。两处填写同一文件只计一次。
- 旧请求可用 `quality=default/high/anyflow`，分别选择皮卡 6 步、皮卡 8 步、AnyFlow 4 步；`quality` 也接受社区档位名 `wushu/combat/realism/camera`。独立配置使用上表字段，`inference=pika/anyflow/base/wushu/combat/realism/camera`，`checkpoint=auto/fl2va/ref2va`。社区档位默认 Euler 25 步、CFG 1.0、shift 12/3，提交时自动把触发词补到提示词开头；`lora_strength` 作为整组倍率，整组总权重上限 1.65。默认配置使用 Tela 官方 preset；只在明确覆盖采样参数时展开对应的 preset 配置，例如 `inference=anyflow`、`steps=6` 与 `vae_video_dec=int8:bf16`。步间缓存用 `step_cache=off/liteca/tea/taylor` 按单次生成传递；留空时原版 H3 与社区武戏档位默认 `liteca`，文戏快速档默认关闭，传 `off` 显式关闭。
- 状态为 `queued`、`in_progress`、`completed`、`failed`，`progress` 是 0–100 的阶段值。运行中的取消会停止当前 Tela 推理进程，下一任务按需重新加载模型。取消排队任务立即释放名额。
- 页面和 API 共用一个 FIFO 队列，单 GPU 同时执行一个任务。默认最多 **1,000 个未完成任务**，包括执行中的任务，可通过 `TELA_MAX_PENDING_JOBS` 调至 1–100,000。队列满返回 429 和 `queue_full`，上传处理繁忙返回 429 和 `ingest_busy`。同一逻辑提交重试时复用 `Idempotency-Key`，更改参数时换新键。
- DSW 队列库、素材和输出存于 `/tmp/tela-h3-runtime/`。临时盘仍在时，排队记录可跨服务重启恢复，执行中断标记为 `server_restarted`。调用方按视频 ID 轮询，实例临时盘清空后记录和视频会一并消失。

本地以模拟 Tela 的 HTTP 测试验证了 OpenAI SDK、1,000 个未完成任务的容量、取消、恢复、Range 下载及 FFmpeg 输出。

## 代码与参考

- `代码/` 目录中，`start.sh` 是启动入口，`bootstrap.py` 负责安装和下载，`doctor.sh` 检查 Python、Tela、GPU 以及次元创作需要的 Node、pnpm 和构建产物。
- `server.py` 提供页面接口和模型切换。`index.html`、`studio.css` 和 `studio.js` 是网页三件套，一起部署。`video_api.py` 提供 Sora 兼容接口，`video_jobs.py` 管理两者共用的任务队列。`inference_profiles.py` 集中定义社区武戏档位的权重组合、默认采样参数和触发词。
- 文生和图生使用 FL2VA，多参考使用 Ref2VA，切换主模型时会重新加载。
- 独立设置由 Studio 校验并落实为 Tela 参数。模型、采样或解码配置变化时重新启动推理进程，相同配置时复用；CRF、像素格式和步间缓存作为单次生成参数传递，不触发推理服务重启。多参考皮卡与 AnyFlow 默认通过 `/render` 使用 Tela 官方 preset，FL2VA 皮卡使用官方 LoRA 和固定噪声表。Tela v0.5.23 起 `/render` 默认关闭，Studio 启动 `tela serve` 时带 `--allow-legacy-render` 显式开启。普通社区武戏档位不走 preset，按 `inference_profiles.py` 组合主模型和多个 `--lora 文件:强度:fold` 启动参数；两段式武戏档位第一段用 `tela render --stop-after-step` 跑高噪声段并写出临时 latent，第二段用 `tela serve` 的 `canvas=` 与 `resume-step=` 续跑低噪声段，两段共用同一个非 0 种子和同一张噪声表；缺社区权重时自检和提交前都会提示。保存的作品可复用其推理、解码和成片设置。

[Tela v0.5.25](https://github.com/sfumato-ai/tela/releases/tag/v0.5.25) · [Tela 使用文档](https://github.com/sfumato-ai/tela/blob/v0.5.25/docs/cli.md) · [AnyFlow 2.0 适配器](https://huggingface.co/sfumato-ai/AnyFlow2-H3-safetensors) · [ModelScope H3 权重](https://modelscope.cn/models/Comfy-Org/MiniMax-H3) · [Pika H3 Flex](https://huggingface.co/Pika-Labs/Pika-H3-Flex)

## 许可证

本项目采用 [MIT 许可证](LICENSE)。

## 第三方项目

- `代码/infinite-canvas/`：次元创作，基于 [basketikun/infinite-canvas](https://github.com/basketikun/infinite-canvas) 二次开发，遵循上游 MIT 许可证，保留原作者版权声明与页面标识。
- `代码/vendor/`：Bootstrap 5.3.3 与 Bootstrap Icons 1.11.3，遵循各自 MIT 许可证。
- Tela 预编译包与 H3 模型权重不随本仓库分发，按部署文档从官方渠道下载。
- 社区武戏权重不随本仓库分发，按 [武戏社区模型下载指南](文档/武戏社区模型下载指南.md) 手动下载：`Jojocodex/wushu-action-v7-minimax-h3-fl2va-ref2va-lora`、`JOKER141/MiniMax-H3-Combat-Base-V2`、`JOKER141/MiniMax-H3-General-Motion-Continuity-Repair`、`fal/MiniMax-H3-Realism-People-LoRA` 遵循 MiniMax H3 社区许可证；`Jojocodex/minimax-h3-spatial-physics-lora`、`Jojocodex/minimax-h3-Camera-Motion-lora` 遵循 Apache-2.0。两段式武戏档位新增的 5 个第三方 LoRA 中，`lightx2v/Minimax-h3-Turbo` 的两个加速 LoRA 遵循 MiniMax H3 社区许可证，受击反应、运动滑块和 DMAD 压缩版权限以各自发布页为准；DMAD 4 步 LoRA 在公开仓库没有同名文件，AutoDL 公共库版本来源已按 metadata 与权重比对核验，使用前请自行确认。
- 两段式武戏档位的参数组合参考 [AharaOoO/ComfyUI-Acheng-ShotVault](https://github.com/AharaOoO/ComfyUI-Acheng-ShotVault)（GPL-3.0）；本项目只提取其工作流参数（LoRA 链、噪声表、拆分点、采样器）并用 Tela 原生能力实现，未复制或移植其代码。
