# AutoDL 部署

本页记录 AutoDL（含 AutoDL Pro / 西部区）部署次元创作 + H3 Studio 的完整流程，与 DSW、仙宫云、魔搭的差异在于**模型走平台公共模型库软链**、**端口只能通过平台网关访问**、**无卡模式内存偏小**。共用功能与 API 接入见 [README](../README.md)。

## 0. 这套部署和别的平台差在哪

| 差异点 | AutoDL 做法 | 其他平台做法 |
|---|---|---|
| 模型来源 | 平台公共模型库，点「使用模型」后挂载到 `/.autodl/`，项目里建软链 | 上传或从 ModelScope 下载到本地磁盘 |
| 磁盘 | 模型不占实例磁盘，系统盘 30G 就够 | 需要 90G 以上空闲 |
| 端口 | 只开放平台网关（WebUI-6006 / WebUI-6008） | 直接访问实例端口 |
| 来源校验 | 网关会注入 `X-Forwarded-*`，应用会返回 403，需要 `portal.py` 代理 | 一般不需要 |
| CLI 构建 | 无卡实例内存小，构建会 OOM，需本地构建后上传 | 可在服务器直接构建 |

## 1. 实例配置

| 项 | 建议值 |
|---|---|
| 镜像 | 社区镜像或基础镜像，Ubuntu 22.04（glibc ≥ 2.35） |
| 系统盘 | 30G（代码 + 依赖 + Tela 约 3G，够用） |
| 数据盘 | 可选。模型走公共库时不装数据盘也能跑 |
| GPU | 显存 ≥ 6 GiB。传数据阶段用无卡模式即可，出片时再切 GPU |
| 磁盘门槛 | 模型软链就绪后，启动器只要求 8 GiB 空闲 |

## 2. 挂载公共模型（关键步骤）

### 2.1 在控制台逐个点「使用模型」

搜索下面 8 个文件名，找到后点「使用模型」。**不要选拷贝到实例目录**，那会把模型复制进系统盘。

| # | 搜索关键词 | 大小 |
|---|---|---:|
| 1 | `minimax_h3_fl2va_pruned_int8_convrot` | 19.53 GB |
| 2 | `minimax_h3_ref2va_pruned_int8_convrot` | 19.53 GB |
| 3 | `qwen3vl_32b_minimax_h3_int8_convrot` | 25.28 GB |
| 4 | `minimax_h3_video_vae_fp16` | 4.85 GB |
| 5 | `minimax_h3_video_vae_int8_convrot` | 2.62 GB |
| 6 | `minimax_h3_audio_vae_fp32` | 0.58 GB |
| 7 | `pika_h3_flex_fl2va_v1_bf16` | 1.82 GB |
| 8 | `pika_h3_flex_ref2va_v1_bf16` | 1.82 GB |

变体不要选：带 `_kj` 的社区转换版、`turbo_4step`、`hybrid`、`fp8_scaled`、`768p` 都不匹配项目的权重清单。

### 2.2 重启实例让挂载生效

点完「使用模型」后必须关机再开机，实例里才会出现 `/.autodl`（指向 `/.autodl-model/data`）。

### 2.3 在模型目录建软链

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
ls -L /root/tela-h3/studio/models/*/
```

第 5、7、8 个在公共库里可能显示为 hash 路径（如 `/.autodl/15/22/fc/...`），用控制台显示的「实例路径」替换即可，软链名保持不变。

> 启动器通过 `is_public_model_link()` 识别指向公共库的只读软链，识别范围默认包含 `/.autodl-model/data`，其他平台可用 `TELA_PUBLIC_MODEL_ROOTS` 追加路径（`:` 分隔）。软链不满足条件时会自动回退到下载逻辑，不影响 DSW、仙宫云等原有部署。

### 2.4 验证挂载

```bash
python3 - <<'EOF'
from pathlib import Path
import importlib.util
spec = importlib.util.spec_from_file_location("bs", "/root/tela-h3/studio/bootstrap.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
root = Path("/root/tela-h3/studio")
print("ready:", m.model_files_ready(root))
print("min_free:", m.required_free_gib(root))
EOF
```

输出 `ready: True`、`min_free: 8` 表示 8 个软链全部被识别。

### 2.5 可选：补装 AnyFlow 2.0 适配器

上面 8 个公共模型只覆盖主模型、文本编码器、VAE 和两个 Pika LoRA，**不包含 AnyFlow 的两个四步适配器**。只用默认 Pika 时无需下载；要在推理方案中切换到 AnyFlow，需先补齐对应文件，否则提交时会报缺适配器。

先下载 FL2VA 文生和首尾帧使用的 t2va 文件：

```bash
mkdir -p /root/tela-h3/studio/models/loras
url="https://hf-mirror.com/sfumato-ai/AnyFlow2-H3-safetensors/resolve/main/anyflow2_h3_t2va_33b_4step_bf16.safetensors"
target="/root/tela-h3/studio/models/loras/anyflow2_h3_t2va_33b_4step_bf16.safetensors"
printf '下载地址：%s\n目标路径：%s\n已有字节：' "$url" "$target"
if [ -f "$target" ]; then stat -c %s "$target"; else echo 0; fi
curl -L -# -C - -o "$target" "$url"
stat -c '最终大小：%s 字节' "$target"
```

再下载 Ref2VA 多参考使用的 ref2va 文件：

```bash
mkdir -p /root/tela-h3/studio/models/loras
url="https://hf-mirror.com/sfumato-ai/AnyFlow2-H3-safetensors/resolve/main/anyflow2_h3_ref2va_33b_4step_bf16.safetensors"
target="/root/tela-h3/studio/models/loras/anyflow2_h3_ref2va_33b_4step_bf16.safetensors"
printf '下载地址：%s\n目标路径：%s\n已有字节：' "$url" "$target"
if [ -f "$target" ]; then stat -c %s "$target"; else echo 0; fi
curl -L -# -C - -o "$target" "$url"
stat -c '最终大小：%s 字节' "$target"
```

两个文件完整时均为 **2,781,163,424 字节**。下载后解析 safetensors 头，确认没有截断：

```bash
python3 - <<'PY'
import json, struct
from pathlib import Path
base = Path('/root/tela-h3/studio/models/loras')
for name in ('anyflow2_h3_t2va_33b_4step_bf16.safetensors',
             'anyflow2_h3_ref2va_33b_4step_bf16.safetensors'):
    path = base / name
    size = path.stat().st_size
    with path.open('rb') as handle:
        header_size = struct.unpack('<Q', handle.read(8))[0]
        header = json.loads(handle.read(header_size))
    bad = [key for key, value in header.items()
           if key != '__metadata__' and value.get('data_offsets')
           and 8 + header_size + value['data_offsets'][1] > size]
    print(f'{name}: {size} 字节, {len(header)} 个张量, 越界 {len(bad)}')
PY
```

应显示每个文件 629 个张量、越界 0。直连 HuggingFace 更快时，可把 URL 域名换成 `huggingface.co`；下载参数保持不变。

## 3. 准备运行时

```bash
ln -sf /root/miniconda3/bin/python3 /usr/local/bin/python3
python3 --version

cd /root/tela-h3/pkg
curl -L -# -C - -o node.tar.gz https://npmmirror.com/mirrors/node/v22.12.0/node-v22.12.0-linux-x64.tar.gz
mkdir -p /usr/local/lib/nodejs && tar -xzf node.tar.gz -C /usr/local/lib/nodejs
for b in node npm npx; do ln -sf /usr/local/lib/nodejs/node-v22.12.0-linux-x64/bin/$b /usr/local/bin/$b; done
npm config set registry https://registry.npmmirror.com
npm install -g pnpm@12.6.0 --registry=https://registry.npmmirror.com
for b in pnpm pnpx; do ln -sf /usr/local/lib/nodejs/node-v22.12.0-linux-x64/bin/$b /usr/local/bin/$b; done
node -v && pnpm -v
```

## 4. 上传代码并安装依赖

```bash
mkdir -p /root/tela-h3/studio
# 把本地打包的更新包上传到 /root/tela-h3/update.zip 后执行：
cd /root/tela-h3 && rm -rf pkg/unpack && mkdir -p pkg/unpack
/root/miniconda3/bin/python -c "import zipfile;zipfile.ZipFile('/root/tela-h3/update.zip').extractall('/root/tela-h3/pkg/unpack')"
cp -r /root/tela-h3/pkg/unpack/代码/. /root/tela-h3/studio/
cd /root/tela-h3/studio/infinite-canvas
CI=1 pnpm install --frozen-lockfile --registry=https://registry.npmmirror.com
```

## 5. 构建 CLI（本机构建后上传）

无卡实例内存小，`pnpm build:cli` 会被系统杀掉（exit 137）。改为本地构建后上传：

```bash
# 本地 Windows 执行
cd 代码/infinite-canvas
pnpm build:cli
cd apps/cli
tar -czf dist.tar.gz dist
```

上传后解压：

```bash
cd /root/tela-h3/studio/infinite-canvas/apps/cli
rm -rf dist && tar -xzf /root/tela-h3/pkg/dist.tar.gz
ls -lh dist/index.js   # 约 470K
```

## 6. 启动服务

创建三个脚本。次元创作 CLI 只监听 `127.0.0.1`，且会校验 Host、Origin，所以对外访问必须经过 `portal.py` 改写请求头。

`/root/tela-h3/canvas.sh`：

```bash
#!/bin/bash
cd /root/tela-h3/studio/infinite-canvas
export TELA_DATA_ROOT=/root/tela-h3/studio
export H3_STUDIO_AUTOSTART=1
# 使用海螺原生协议时，改成 6008 的实际公网根地址，不要带末尾 / 或 /v1。
# portal.py 会改写 Host 并丢弃 X-Forwarded-*，不设置时下载链接可能变成 localhost。
# export TELA_PUBLIC_BASE_URL="https://<6008 对外地址>"
exec node apps/cli/dist/index.js serve --port 6016
```

`/root/tela-h3/portal-6006.sh`（次元创作对外入口）：

```bash
#!/bin/bash
exec python3 /root/tela-h3/studio/portal.py --listen-port 6006 --upstream-port 6016
```

`/root/tela-h3/portal-6008.sh`（H3 Studio 对外入口，H3 Studio 本身监听 0.0.0.0:7860）：

```bash
#!/bin/bash
exec python3 /root/tela-h3/studio/portal.py --listen-port 6008 --upstream-port 7860
```

`/root/start.sh`（镜像发布用总入口）：

```bash
#!/bin/bash
setsid nohup bash /root/tela-h3/portal-6006.sh > /root/tela-h3/portal6006.log 2>&1 < /dev/null &
setsid nohup bash /root/tela-h3/portal-6008.sh > /root/tela-h3/portal.log 2>&1 < /dev/null &
sleep 2
exec bash /root/tela-h3/canvas.sh
```

```bash
chmod +x /root/start.sh /root/tela-h3/*.sh
bash /root/start.sh
```

验证：

```bash
ip=$(hostname -I | awk '{print $1}')
for port in 6006 6016 6008 7860; do
  curl -s -o /dev/null -w "$ip:$port -> %{http_code}\n" http://$ip:$port/
done
```

`6006`、`6008`、`7860` 应返回 200；`6016` 返回 000 是正常的（只监听 127.0.0.1）。

## 7. 403 Forbidden 排查

如果浏览器打开 WebUI 显示 403，按这个顺序查：

| 现象 | 原因 | 处理 |
|---|---|---|
| 返回 9 字节 `Forbidden` | 应用校验 Host，只允许 localhost | `portal.py` 已改写 Host |
| 加了 Host 仍 403 | 网关注入 `X-Forwarded-Host` / `Forwarded` | `portal.py` 已丢弃这类头 |
| 带登录态仍 403 | 浏览器带 `Origin` / `Referer` | `portal.py` 已改写为 localhost |
| 页面 200 但白屏 | WebSocket / SSE 被代理断开 | `portal.py` 对 WebSocket 走双向隧道，SSE 流式转发，不追加 `Connection: close` |
| 端口直连 000 | AutoDL 不暴露实例端口 | 只能用控制台的 WebUI-6006 / 6008 链接 |

判断请求是否到了容器内，看代理日志：

```bash
tail -20 /root/tela-h3/portal6006.log
```

有 `REQ GET / ...` 说明请求已达代理；没有则问题在平台网关或端口映射。

## 8. 保存镜像与发布

1. 清理缓存，控制镜像体积：

```bash
pip cache purge 2>/dev/null; pnpm store prune 2>/dev/null
rm -rf /root/.cache/* /root/.npm/_cacache /tmp/tela-h3-runtime* 2>/dev/null
du -sh /root/tela-h3 /root/.local
df -h /
```

2. 发布前检查密钥：`/root/.infinite-canvas/workspace` 会进镜像，里面如果配过 API Key 要先清理。

3. 关机 → 更多操作 → 保存镜像。

4. 在 autodl.art 发布：

| 字段 | 值 |
|---|---|
| 启动命令 | `bash /root/start.sh` |
| 端口 | `6006` |
| 说明 | 必须写明：使用前先在公共模型库挂载 8 个 MiniMax-H3 模型，否则提示模型缺失 |

5. 自测：用自己发布的应用开一台新实例，挂载 8 个模型后直接打开 WebUI 验证。

## 9. 磁盘占用参考

| 内容 | 大小 |
|---|---:|
| 次元创作 node_modules | 约 957M |
| Tela 程序（解压后） | 约 759M |
| Tela 安装包（压缩包） | 约 460M |
| Python 环境 + FFmpeg | 约 181M |
| pip / npm 缓存（可清） | 约 490M |
| 合计新增 | 约 3G |

模型不占实例磁盘，全部在公共库。

## 10. 常见问题

| 问题 | 原因 | 处理 |
|---|---|---|
| 启动提示「缺 8 项」模型 | 软链名不对，或没重启实例挂载 | 用第 2.4 节脚本验证，注意两个 LoRA 文件名含 `flex` |
| `build:cli` 被 Killed | 无卡实例内存不足 | 本地构建后上传 dist |
| `pnpm install` 中途退出 | 输出管道截断或网络抖动 | 日志重定向到文件后重跑 |
| 启动器用了 `/tmp/tela-h3-runtime-*` | 没设置 `TELA_DATA_ROOT`，或磁盘低于阈值 | 设置 `TELA_DATA_ROOT=/root/tela-h3/studio`，模型就绪后阈值自动降为 8 GiB |
| 模型判定失败但软链正常 | 软链名与权重清单不一致 | 对照 `MODEL_FILES`，两个 LoRA 是 `pika_h3_flex_*` |
| 页面能开但生成失败 | 当前是无卡模式 | 切到 GPU 实例 |
