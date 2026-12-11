# 魔搭免费 CPU 部署 h3-ncnn-vulkan

本页只讲 **h3-ncnn-vulkan 在魔搭 Notebook 免费 CPU 实例（8 核 32G）上的部署**。DSW GPU 环境见 [DSW部署](DSW部署.md)。

先看第 0 节的判定，再决定是否往下做。

---

## 0. 一句话结论

**能启动，但大概率放不下权重，也跑不出成品片。**

- 启动靠 Mesa 的软件 Vulkan（lavapipe），这一步可行。
- 卡点是 **磁盘**：能跑起来的最小权重集实测 **118.7 GiB**，而免费实例的持久盘 100 GB，临时盘通常更小。
- 其次是 **算力**：8 核 CPU 走 lavapipe，比 RTX 3060 慢 1～2 个数量级，单次 10 小时上限内只够出几秒小样。

---

## 1. 免费 CPU 实例的环境事实

| 项目 | 实际情况 |
|---|---|
| CPU / 内存 | 8 核 / 32 GB，长期免费 |
| 持久盘 | 100 GB，挂载在 `/mnt/workspace`，**只有这个目录关机保留** |
| 其他路径 | `/tmp`、`/root` 等关机或换实例后清空 |
| 单次运行 | 最长 10 小时，空闲约 1 小时自动关机 |
| 权限 | 默认 root，可 `apt-get` |
| 外网 | 受限，HuggingFace 等站点在实例内通常打不开 |
| 图形加速 | 无 GPU、无硬件 Vulkan 驱动 |

---

## 2. 三个硬约束（决定能不能跑）

### 2.1 必须有一个 Vulkan 设备

源码里是硬性判断，没有 CPU 回退路径：

- `src/models.cpp:86` — `ncnn::create_gpu_instance() != 0` 直接报 `failed to initialize Vulkan`
- `src/models.cpp:93` — `get_gpu_count()` 为 0 时报 `requested Vulkan device is unavailable`

免费实例没有显卡，只能装 Mesa 的 **lavapipe**（纯 CPU 的 Vulkan 实现，随 `mesa-vulkan-drivers` 发布）。装上之后 `vulkaninfo` 会显示 `deviceType = CPU`，ncnn 能把它当普通设备枚举出来。

### 2.2 磁盘：最小权重集 118.7 GiB

按 ModelScope `nihuisyzl/h3-ncnn` 仓库实际字节数统计（2026-12-09），文生视频+音频（T2VA）必需文件如下：

| 文件 | 大小 |
|---|---:|
| `h3/transformer/fl2va/transformer-core.ncnn.bin` | 37.38 GiB |
| `h3/transformer/fl2va/fixed-build/modulations.ncnn.bin` | 24.35 GiB |
| `h3/text_encoder/text_encoder.ncnn.bin` | 45.41 GiB |
| `h3/vae/decoder.ncnn.bin` | 9.03 GiB |
| `h3/text_encoder/embedding.bin` | 1.45 GiB |
| `h3/transformer/fl2va/fixed-modulations-bf16-steps50-none.bin` | 0.88 GiB |
| `h3/audio_vae/decoder.ncnn.bin` | 0.24 GiB |
| 参数、分词器、LICENSE 等 | < 0.01 GiB |
| **合计** | **118.7 GiB（约 127.5 GB）** |

再加下载余量和权重分页缓冲，**建议可用空间 ≥ 135 GiB**。

> 完整模型包 191.9 GiB；Ref2VA 再加 66 GiB。这里只列最小可跑集合。

**实测磁盘（2026-12-09，CPU 免费实例 8 核 32 GB）：**

| 挂载点 | 容量 | 可用 | 说明 |
|---|---:|---:|---|
| `/` | 98 G | 98 G | 容器根目录，关机清空 |
| `/tmp` | 197 G | **127 G** | 本地盘，关机清空，够放权重但余量仅约 8 G |
| `/mnt/workspace` | NAS 1.0 P | 986 T | 显示的是 NAS 总容量，平台按 100 G 配额计算，不代表可用 |

内存 30 GiB（可用 29 GiB），CPU 8 核，glibc 2.35。

### 2.3 算力：比独显慢 1～2 个数量级

参考 README 的实测（RTX 3060，832×480 / 124 帧 / 50 调度点，82.57 秒每步）。按计算量线性外推，lavapipe 在 8 核 CPU 上的大致量级：

| 规格 | 步数 | 预计耗时 | 用途 |
|---|---:|---|---|
| 256×160 / 22 帧 | 3 | 10～40 分钟 | 冒烟测试 |
| 384×256 / 56 帧 | 10 | 1.5～5 小时 | 小样 |
| 832×480 / 124 帧 | 50 | 数天 | 不可行 |

以上是估算，不是实测值。真实数字取决于 CPU 型号、内存带宽和 lavapipe 版本。

---

## 3. 可行性判定

先在实例里执行第 4 节的 Step 0，拿到 `/tmp` 可用空间，再对照：

```text
/tmp 可用 ≥ 135 GiB ?
├─ 是 → 可走完整流程（冒烟 / 小样）
└─ 否 → 放不下 118.7 GiB 权重
        ├─ 方案 A：改用图片版 h3image-ncnn-vulkan（体积小得多）
        ├─ 方案 B：把 text_encoder（46.9 GiB）放持久盘，其余放临时盘，用软链接拼装
        │          —— 违反「权重不进持久盘」，仅在明确接受时使用
        └─ 方案 C：免费 CPU 只做代码托管与下载中转，推理回 GPU
```

| 目标 | 免费 CPU 可行性 |
|---|---|
| 托管代码、编译、跑 `-h` | 可以 |
| 冒烟测试（出 1 秒片） | 磁盘够就行 |
| 480P / 3 秒成品 | 不行（超 10 小时上限） |
| 批量出片 | 不行 |

---

## 4. 部署步骤

### Step 0 环境自检（先跑这个）

```bash
echo "== 磁盘 =="; df -h / /tmp /mnt/workspace
echo "== CPU/内存 =="; nproc; free -h
echo "== glibc =="; getconf GNU_LIBC_VERSION
echo "== Vulkan =="; command -v vulkaninfo >/dev/null && vulkaninfo --summary | head -30 || echo "vulkan-tools 未安装"
```

记录 `/tmp` 的 `Avail`，对照第 3 节。glibc 需 ≥ 2.28，PAI-DSW 镜像一般满足。

### Step 1 安装软件 Vulkan

```bash
apt-get update
apt-get install -y mesa-vulkan-drivers vulkan-tools libvulkan1
ls /usr/share/vulkan/icd.d/
vulkaninfo --summary | grep -E "deviceName|deviceType|apiVersion"
```

预期看到 `llvmpipe` 和 `deviceType = PHYSICAL_DEVICE_TYPE_CPU`。

没有输出时，显式指定 ICD：

```bash
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json
vulkaninfo --summary | grep deviceName
```

### Step 2 准备可执行文件

实例内直连 GitHub 常失败，**建议本地下载后上传**：

- 本地下载 `h3-ncnn-vulkan-20261205-linux.zip`（12.7 MiB）
  `https://github.com/nihui/h3-ncnn-vulkan/releases/download/20261205/h3-ncnn-vulkan-20261205-linux.zip`
- 上传到 `/mnt/workspace/h3/`

实例内解压并赋权：

```bash
mkdir -p /mnt/workspace/h3/bin
cd /mnt/workspace/h3/bin
python3 -m zipfile -e /mnt/workspace/h3/h3-ncnn-vulkan-20261205-linux.zip .
chmod +x h3-ncnn-vulkan
./h3-ncnn-vulkan -h | head -5
```

能打印 Usage 就说明二进制和 glibc 没问题。

### Step 3 下载权重到临时盘

目录约定：**代码和成片放持久盘，权重只放 `/tmp`**。

```bash
mkdir -p /tmp/h3-runtime/models /tmp/h3-runtime/weights /mnt/workspace/h3/output
```

用镜像预装的 ModelScope 下载（可续传，跳过已存在文件）：

```bash
python3 - <<'PY'
from modelscope import snapshot_download

patterns = [
    "h3/LICENSE", "h3/NOTICE",
    "h3/processor/*",
    "h3/text_encoder/*",
    "h3/vae/decoder.ncnn.*",
    "h3/audio_vae/decoder.ncnn.*",
    "h3/transformer/fl2va/transformer-core.ncnn.*",
    "h3/transformer/fl2va/fixed-build/modulations.ncnn.*",
    "h3/transformer/fl2va/fixed-modulations-bf16-steps50-none.bin",
]
snapshot_download("nihuisyzl/h3-ncnn", local_dir="/tmp/h3-runtime/models", allow_patterns=patterns)
print("done")
PY
```

下载完成后核对体积（应约 118.7 GiB）：

```bash
du -sh /tmp/h3-runtime/models/h3
df -h /tmp
```

单文件下载慢时，可加地域头提速（DSW 上实测 0.9 → 18.2 MB/s，速度随实例和时段变化）：

```bash
wget --continue --tries=5 --timeout=30 \
  --header="X-Aliyun-Region-Id: cn-hangzhou" \
  -O /tmp/h3-runtime/models/h3/vae/decoder.ncnn.bin \
  "https://modelscope.cn/api/v1/models/nihuisyzl/h3-ncnn/repo?Revision=master&FilePath=h3%2Fvae%2Fdecoder.ncnn.bin"
```

### Step 4 先估算，再冒烟

估算内存规划，不加载权重：

```bash
cd /tmp/h3-runtime
H3_WEIGHT_TMPDIR=/tmp/h3-runtime/weights \
/mnt/workspace/h3/bin/h3-ncnn-vulkan \
  -m /tmp/h3-runtime/models/h3 \
  -p "A red ceramic teapot slowly rotates on a table." \
  -s 256,160 -f 22 -l 3 \
  --ram-budget 24000 --vram-budget 8192 \
  --estimate-memory
```

估算通过后跑冒烟测试：

```bash
cd /tmp/h3-runtime
NCNN_LOG=1 H3_WEIGHT_TMPDIR=/tmp/h3-runtime/weights \
nohup /mnt/workspace/h3/bin/h3-ncnn-vulkan \
  -m /tmp/h3-runtime/models/h3 \
  -p "A red ceramic teapot slowly rotates on a table." \
  -s 256,160 -f 22 -l 3 -r 42 -g 0 \
  --ram-budget 24000 --vram-budget 8192 \
  -o /mnt/workspace/h3/output/smoke.webm \
  > /mnt/workspace/h3/logs/smoke.log 2>&1 &
tail -f /mnt/workspace/h3/logs/smoke.log
```

- `-f 22` 是允许的最小帧数（`17n+5` 下限），`-l 3` 只跑 2 次 DiT。
- 成片写到持久盘，避免关机丢失。
- `NCNN_LOG=1` 会打印枚举到的 Vulkan 设备和能力，便于排查。

### Step 5 收尾

```bash
ls -lh /mnt/workspace/h3/output/
du -sh /mnt/workspace/h3
```

- 权重在 `/tmp`，关机自动清空，**下次启动要重新下载**（约 2 小时 @ 18 MB/s）。
- 持久盘只留代码、脚本、日志和成片，占用通常在百 MB 级。

---

## 5. 参数建议

| 参数 | 建议值 | 原因 |
|---|---|---|
| `-m` | `/tmp/h3-runtime/models/h3` | 权重放临时盘 |
| `-s` | 256,160 起 | 32 的倍数；先小后大 |
| `-f` | 22 起 | 最小 22，最大 345 |
| `-l` | 3～10 | 默认 50 在 CPU 上不现实 |
| `-g` | 0 | 只有 lavapipe 一个设备 |
| `--ram-budget` | 24000 | 32 G 内存留 8 G 给系统 |
| `--vram-budget` | 8192 | lavapipe 的显存就是内存，别让它全占 |
| `H3_WEIGHT_TMPDIR` | `/tmp/h3-runtime/weights` | 权重分页目录 |

---

## 6. 报错对照

| 现象 | 原因 | 处理 |
|---|---|---|
| `failed to initialize Vulkan` | 没装 lavapipe 或 ICD 未加载 | 重做 Step 1，检查 `/usr/share/vulkan/icd.d/` |
| `requested Vulkan device is unavailable` | `get_gpu_count()` 为 0 | 同上；用 `vulkaninfo --summary` 确认设备存在 |
| `vkCreateDevice failed -8` | ncnn 请求了 lavapipe 不支持的扩展 | 升级 Mesa；用 `-g 0` 显式指定；仍失败则此路不通 |
| 进程被杀 / `Killed` | 内存不足 | 降 `--ram-budget`、降分辨率、降帧数 |
| `No space left on device` | 临时盘不足 | 按第 3 节分支处理，不要往持久盘塞权重 |
| 生成中途实例被关 | 10 小时上限或空闲 1 小时 | 缩短任务；保持页面活动；成片写持久盘 |
| 下载速度只有 1 MB/s 以下 | 走了公网 CDN | 加 `X-Aliyun-Region-Id` 头 |
| `-h` 正常但一加载模型就崩 | lavapipe 能力不足 | 看 `NCNN_LOG=1` 输出的设备能力，确认 bf16/subgroup 支持 |

---

## 7. 与 DSW GPU 方案对比

| 项目 | 免费 CPU（8C32G） | DSW A10（24G 显存） |
|---|---|---|
| Vulkan | lavapipe 软件实现 | 硬件驱动 |
| 480P / 3 秒耗时 | 数小时以上 | 约 100～170 秒（Tela 方案实测） |
| 磁盘 | 持久 100 G + 临时盘 | 持久 100 G + `/tmp` 约 90 G |
| 119 GiB 权重 | 大概率放不下 | 也放不下（需分盘拼装） |
| 适用场景 | 代码托管、冒烟验证 | 实际出片 |

---

## 8. 待验证项

1. ~~免费 CPU 实例 `/tmp` 的真实容量~~ → 已实测：197 G 总容量，127 G 可用。
2. lavapipe 上 ncnn 是否完整支持本项目所需的 Vulkan 扩展；`vkCreateDevice failed -8` 是否出现。
3. 256×160 / 22 帧 / 3 步的真实耗时（本文为外推估算）。
4. 若临时盘不足，图片版 `h3image-ncnn-vulkan` 的模型体积是否落在 100 GB 内。
5. 127 G 可用空间在权重分页时是否够用（权重 118.7 G，余量约 8 G）。
