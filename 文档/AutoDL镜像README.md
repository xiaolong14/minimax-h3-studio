# MiniMax H3 视频工作台

**打开网页就能生成视频，AI 也能直接接入。**

三步出片：开机 → 打开链接 → 写一句话。全网页版 UI，不用装环境、不用配依赖、不用敲命令，没接触过 AI 视频也能直接上手。

| 入口 | 端口 | 你看到什么 |
|---|---|---|
| 次元创作 | 6006 | 主入口，可视化画布，多协议渠道 |
| H3 Studio | 6008 | H3 原生工作台、任务与作品库 |

## 为什么选它

### 1. 简单到不需要教程

所有操作都在浏览器里点几下完成，模型、权重、推理引擎全部预装好，开机即用。

- **三条路径都在网页上**：文生视频、首尾帧、多参考，选模式、写描述、点生成即可
- **状态一眼可见**：GPU、模型、磁盘是否就绪，页面状态卡片直接告诉你
- **出片即得**：生成完直接预览、下载，不用去文件系统里翻

### 2. AI 可以直接接入

两种接法，都不用写对接代码。

**A. 把本地 H3 当成一个视频生成工具**（OpenAI / Sora 兼容）

| 接入项 | 值 |
|---|---|
| 接口地址 | `http://实例地址:6008/v1` |
| API Key | 页面「设置 → API 接入」查看或轮换 |
| 模型名 | `minimax-h3-t2v`（文生）、`minimax-h3-i2v`（图生）、`minimax-h3-r2v`（多参考） |

任何支持这套协议的 AI 客户端、Agent、自动化工具，填地址和 Key 就能直接调用，把它当成工作流里的一个「视频生成工具」。

**B. 在次元创作里直接挂官方视频模型**

「设置 → 渠道 → 选择调用方式」内置多家协议，填官方 Key 就能用，切换模型不用改代码：

| 协议 | 适用 |
|---|---|
| MiniMax 协议视频 | 海螺 01 / 02 / 2.3，文生与首尾帧（`/v1/video_generation`） |
| Videos 协议视频 / 扩展协议 | Sora 风格 `POST /v1/videos`，扩展版支持首尾帧与素材上传 |
| Seedance / Kling / Vidu / Wan | 各家官方视频接口 |
| Gemini / Grok2API / Agnes | 对应平台的视频生成接口 |

同一个画布里可以混用本地 H3 和云端官方模型：本地出片零成本，云端接口补能力，切换只改渠道。

### 3. 快，而且省显存

| 优化点 | 效果 |
|---|---|
| Tela 推理引擎 | 专为 H3 优化，出片速度显著快于通用框架 |
| INT8 权重 | 模型体积和显存占用大幅下降 |
| Pika H3 Flex 少步 LoRA | 少步数出片，速度快 |
| AnyFlow 2.0 四步蒸馏 | 四步生成，进一步提速 |
| Tela Spark 稀疏注意力 | 显存预算最低可压到 **6 GB** |

6 GB 显卡就能跑 480P 短片，24 GB 显卡可以开高质量档和多参考。

## 能做什么

| 能力 | 说明 |
|---|---|
| 文生视频 | 一句话描述出片 |
| 首尾帧图生视频 | 给首帧图，或首尾两张图，生成过渡视频 |
| 多参考生成 | 最多 9 图 + 16 段视频 + 4 条音频混合参考 |
| 多协议渠道 | 本地 H3 与海螺、Seedance、Kling、Vidu、Wan 等官方接口混用 |
| 分辨率 | 横屏 480P（864×480）默认；可选 720P、原生 1080P、自定义尺寸 |
| 时长 | 3–15 秒 |
| 默认规格 | 73 帧约 3 秒，横屏 480P |

## 硬件与磁盘

| 项 | 要求 |
|---|---|
| GPU | 显存 ≥ 6 GiB；4090 / A10 等 24 GiB 卡体验最佳 |
| 驱动 | 支持 CUDA 12.8 以上 |
| 系统 | Ubuntu 22.04（glibc ≥ 2.35），x86_64 |
| 系统盘 | 30G 起（代码 + 依赖 + Tela 约 3G） |
| 模型 | 走公共模型库挂载，不占实例盘；8 个文件合计 76 GiB |

**使用前必读**：模型权重不打包进镜像。首次使用需在控制台「公共模型库」挂载 8 个 MiniMax-H3 模型并重启实例，否则页面会提示模型缺失。

## 三种使用方式

### 方式一：网页直接生成（推荐新手）

打开 WebUI 链接 → 在「视频创作」里写描述 → 选规格 → 点生成 → 等进度条走完即可预览下载。

### 方式二：让 AI 客户端接入

在 AI 客户端里新增一个视频模型，填入上面的接口地址和 Key，之后直接用自然语言让 AI 帮你生成视频。

### 方式三：API 批量调用

```bash
curl -s -X POST "http://127.0.0.1:6008/v1/videos" \
  -H "Authorization: Bearer <你的Key>" -H "Content-Type: application/json" \
  -d '{"model":"minimax-h3-t2v","prompt":"一只橘猫坐在窗边，镜头缓慢拉近","size":"864x480","seconds":"3"}'
```

返回任务 ID 后轮询状态，完成后拿到成片地址。

---

# 以下为部署与构建说明

面向镜像维护者，普通用户可跳过。

## 基本环境

| 项 | 版本 / 配置 |
|---|---|
| 操作系统 | Ubuntu 22.04（glibc ≥ 2.35） |
| 推理框架 | Tela v0.5.25，Linux x86_64 cu134 预编译包 |
| CUDA 版本 | 13.4（Tela cu134 构建自带运行时），宿主机驱动需 ≥ CUDA 12.8 |
| Python | 3.10+（镜像内 `/root/miniconda3`） |
| Node / pnpm | Node 22.12.0 / pnpm 12.6.0 |
| 主模型 | MiniMax H3 INT8：FL2VA 19.53 GB、Ref2VA 19.53 GB |
| 文本编码器 | Qwen3-VL 32B INT8，25.28 GB |
| VAE | 视频 FP16 4.85 GB / INT8 2.62 GB；音频 FP32 0.58 GB |
| 适配权重 | Pika H3 Flex LoRA（FL2VA / Ref2VA 各 1.82 GB）；AnyFlow 2.0 两个四步适配器不随 8 个公共模型挂载，镜像未内置时按 [AutoDL部署.md 第 2.5 节](AutoDL部署.md#25-可选补装-anyflow-20-适配器) 下载 |

## 构建过程

### 代码 Clone

```bash
cd /root
git clone https://github.com/xiaolong14/minimax-h3-studio.git
mkdir -p /root/tela-h3/studio
cp -r /root/minimax-h3-studio/代码/. /root/tela-h3/studio/
```

### 模型软链

在控制台逐个点「使用模型」挂载后重启实例，再建只读软链（不要选「拷贝到实例目录」）：

```bash
mkdir -p /root/tela-h3/studio/models/{diffusion_models,text_encoders,vae,loras}
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors /root/tela-h3/studio/models/diffusion_models/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors /root/tela-h3/studio/models/diffusion_models/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors /root/tela-h3/studio/models/text_encoders/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/vae/minimax_h3_video_vae_fp16.safetensors /root/tela-h3/studio/models/vae/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/vae/minimax_h3_video_vae_int8_convrot.safetensors /root/tela-h3/studio/models/vae/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/vae/minimax_h3_audio_vae_fp32.safetensors /root/tela-h3/studio/models/vae/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/loras/pika_h3_flex_fl2va_v1_bf16.safetensors /root/tela-h3/studio/models/loras/
ln -sfn /.autodl/Comfy-Org/MiniMax-H3/loras/pika_h3_flex_ref2va_v1_bf16.safetensors /root/tela-h3/studio/models/loras/
```

第 5、7、8 个在公共库可能显示为 hash 路径，按控制台给的「实例路径」替换，软链名保持不变。

### 依赖安装

```bash
# Python 依赖与 FFmpeg（页面服务 + 成片编码）
python3 -m pip install --no-cache-dir imageio-ffmpeg

# Node 运行时与包管理（npmmirror 直连不稳时改用阿里云镜像）
cd /root/tela-h3/pkg
curl -L -# -C - -o node.tar.gz https://mirrors.aliyun.com/nodejs-release/v22.12.0/node-v22.12.0-linux-x64.tar.gz
mkdir -p /usr/local/lib/nodejs && tar -xzf node.tar.gz -C /usr/local/lib/nodejs
for b in node npm npx; do ln -sf /usr/local/lib/nodejs/node-v22.12.0-linux-x64/bin/$b /usr/local/bin/$b; done

# 次元创作前端依赖
cd /root/tela-h3/studio/infinite-canvas
CI=1 pnpm install --frozen-lockfile --registry=https://registry.npmmirror.com
pnpm build:cli
```

**CLI 产物注意**：无卡实例内存不足会 OOM（exit 137），建议本地 `pnpm build:cli` 后上传整个 `apps/cli/dist`（约 358 个文件 / 17 MB，含界面静态资源），只传 `index.js` 会提示「找不到启动所需文件」。

### 更新已有实例

更新包只带源码，**不含 `dist/` 构建产物**，所以覆盖代码后必须重建前端，否则页面仍是旧版、新协议看不到：

```bash
# 1. 先解压到临时目录，再把「代码」里的内容复制到运行目录。
# 不能直接解压到 /root/tela-h3/studio/，否则会变成 studio/代码/server.py，
# 服务仍加载旧的 studio/server.py，后续重建也还是旧源码。
rm -rf /root/tela-h3/pkg/update
mkdir -p /root/tela-h3/pkg/update
unzip -o 次元创作-H3-代码更新-*.zip -d /root/tela-h3/pkg/update/
cp -a /root/tela-h3/pkg/update/代码/. /root/tela-h3/studio/

# 2. 重建前端（约 20 秒，先备份便于回滚）
cd /root/tela-h3/studio/infinite-canvas
cp -a apps/cli/dist apps/cli/dist.bak-$(date +%m%d)
pnpm build:cli

# 3. 确认没有正在执行的生成任务后，按端口停止旧进程，再启动：
for port in 6006 6008 6016 7860; do
  pid=$(ss -Hltnp "sport = :$port" | grep -oP 'pid=\K[0-9]+' | head -1)
  if [ -n "$pid" ]; then kill "$pid"; fi
done
sleep 3
bash /root/start.sh
```

`ss` 查不到 PID 时先确认服务是否本来就没有运行；不要用 `pkill -f` 匹配脚本路径，以免误杀当前 SSH 会话。

无卡实例执行第 2 步若被 `Killed`（exit 137），改为本地构建并上传完整的 `apps/cli/dist`，不要只传 `index.js`。

判断是否构建过：`ls -l apps/cli/dist/index.js` 的时间应晚于源码，或用 `grep -c hailuo apps/cli/dist/index.js` 确认新协议已打进产物。

### 启动

```bash
chmod +x /root/start.sh /root/tela-h3/*.sh
bash /root/start.sh
```

## 环境验证

```bash
# 环境自检：Python、Tela、GPU、磁盘、端口、Node、pnpm 与 CLI 构建产物
bash /root/tela-h3/studio/doctor.sh

# 模型软链识别（8 个全部就绪时输出 ready: True、min_free: 8）
python3 - <<'EOF'
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("bs", "/root/tela-h3/studio/bootstrap.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
root = Path("/root/tela-h3/studio")
print("ready:", m.model_files_ready(root))
print("min_free:", m.required_free_gib(root))
EOF

# 端口自检（6006 / 6008 应为 200）
bash /root/start.sh & sleep 5
for port in 6006 6008; do curl -s -o /dev/null -w ":$port -> %{http_code}\n" http://127.0.0.1:$port/; done
```

## 最新部署经验（2026-12）

本轮在多家云平台实际部署验证，记录关键坑位：

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面 403 Forbidden | 次元创作 CLI 只监听 127.0.0.1 且校验 Host，网关转发的请求被判非本机 | 用 `portal.py` 代理：改写 Host/Origin/Referer，丢弃 `X-Forwarded-*` |
| 403 且响应体是纯文本 `Forbidden`（`Etag: W/"9-..."`） | 手动重启时漏了 `INFINITE_CANVAS_HOST=0.0.0.0`、`INFINITE_CANVAS_ALLOWED_HOSTS='*'`，回落默认白名单 | 用启动脚本或带全变量的命令重启；`pkill -f` 会误杀 SSH 会话，改用 `pgrep -f "[d]ist/index.js serve"` |
| 页面功能停在旧版、新协议看不到 | 更新包排除 `dist/`，`apps/cli/dist` 还是旧构建 | 覆盖代码后执行 `pnpm build:cli` 再重启 |
| 提示「找不到启动所需文件」 | 只上传了 `dist/index.js`，缺界面静态资源 | 上传完整 `apps/cli/dist` 目录 |
| 启动即 core dump | `fs-native-extensions` 的 Linux 预编译在这台机器段错误 | 换成纯 JS 占位实现（只用到 `tryLock`，单进程无并发写） |
| 新实例模型全部缺失 | 镜像只保存系统盘，公共库挂载是实例级 | 新实例需重新「使用模型」并重启 |
| 权重就绪显示「否」但文件都在 | 启动器的软链判定只认默认根目录 | 设置 `TELA_PUBLIC_MODEL_ROOTS` 指向额外模型根，或在服务器侧补判定 |
| GitHub 下载 Tela 很慢 | 跨境链路不稳 | 本地 `代码/resource/` 自带官方包，上传后校验 SHA-256 |
| npmmirror 频繁 TLS reset | 带宽被模型下载占满 | 先暂停下载装依赖，再恢复（下载支持断点续传） |

## 使用说明

- 端口 6006 / 6008 只能通过控制台的 WebUI 链接访问，实例端口不对外暴露。
- 无卡模式可打开页面但无法出片，生成前切回 GPU 实例。
- 默认 API Key 为 `sky-defaultjshdakl23456`，对外发布端口前请到「设置 → API 接入」轮换。
- 运行数据、任务队列（SQLite）、上传素材与成片默认在 `TELA_DATA_ROOT`（镜像设为 `/root/tela-h3/studio`），需要长期保留时请挂数据盘。
- 容器内没有 systemd / cron，开机自启通过 `/root/.bashrc` 与 `/etc/profile.d/tela-autostart.sh` 实现：打开终端即自动拉起。发布镜像时把启动命令设为 `bash /root/start.sh` 可实现开机无感启动。
