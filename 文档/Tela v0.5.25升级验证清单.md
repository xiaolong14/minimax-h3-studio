# Tela v0.5.25 升级验证清单

本清单用于把升级后的项目部署到云端 GPU 实例后逐项验收。本地环境没有 GPU，只完成了 Python 语法编译、`node --check` 和 148 项模拟逻辑检查（含两段式武戏第一段命令构造、两段交接参数、种子解析、失败与取消处理）；真实出片、显存释放、采样器、步间缓存和两段式武戏效果必须在云端确认。

- 适用版本：Tela v0.5.25（cu134 预编译包）、Studio 配套代码（含 `--allow-legacy-render`、`res_2s`、FP16 视频 VAE 解码、`step_cache`、`/free` 原地释放、普通武戏档位默认 LiteCa 步间缓存、两段式武戏档位 `combat` 8+6 步与 `combat_fast` 6+6 步）、次元创作新增的视频设置项。
- 建议顺序：先完成第一至五节的部署与启动检查，再按 P0 → P1 → P2 跑用例；P0 全部通过才算升级可用。
- 每条用例都要记录：任务 `job_id`、最终 `state`、`result.wall_ms`/`result.dit_ms`、控制台观察（或截图）、异常时 `logs/studio.log` 与 `logs/tela.log` 末尾。

## 一、云端终端变量

下面命令默认在 GPU 实例的 Linux 终端执行。开始前先按部署环境设置变量（二选一），后续代码块直接复用：

```bash
# DSW
STUDIO=/mnt/workspace/minimax/studio
DATA=/tmp/tela-h3-runtime
BASE=http://127.0.0.1:7860
TELA=http://127.0.0.1:8765

# 仙宫云（切到这一组，注释掉上一组）
# STUDIO=/root/tela-h3/studio
# DATA=/root/tela-h3/runtime
# BASE=http://127.0.0.1:7860
# TELA=http://127.0.0.1:8765
```

`8765` 只监听 `127.0.0.1`，只在实例终端内访问。次元创作在仙宫云使用 `7861`，DSW 按部署文档的次元创作端口访问。

## 二、升级前准备

### 2.1 等待队列清空并备份

1. 在 Studio 页面等待所有生成任务结束，更新期间先不要提交新任务。
2. 备份当前代码（沙盒回滚用，二选一即可）：

```bash
cp -a "$STUDIO" "$STUDIO.bak-v0.5.8"
ls -l "$STUDIO.bak-v0.5.8/bootstrap.py" "$STUDIO.bak-v0.5.8/server.py"
```

如果实例仍运行 Tela v0.5.8，建议先跑一遍基线并记录（第三步的可选用例）：一条「皮卡文戏快速（6 步）」文生 73 帧 864×480，记录 `result.wall_ms`、`result.dit_ms` 和成片；升级后同参数对比画质与耗时。

### 2.2 准备并校验 v0.5.25 安装包

本地备用包为 `代码/resource/tela-linux-x86_64-v0.5.25-cu134.tar.gz`，完整大小与摘要：

- 字节数：`501399596`
- SHA-256：`62d5e86b78e9e5e2c40c1a6c0acdfcefac2e2d70e2834cec06b63f621abf3a59`

把本地包上传到服务器（DSW 放 `/mnt/workspace/minimax/`，仙宫云放 `/root/tela-h3/`，启动器会在这些位置查找），然后在服务器复核：

```bash
PKG=/mnt/workspace/minimax/tela-linux-x86_64-v0.5.25-cu134.tar.gz   # 仙宫云改为 /root/tela-h3/tela-linux-x86_64-v0.5.25-cu134.tar.gz
stat -c '%s %n' "$PKG"       # 期望 501399596
sha256sum "$PKG"             # 期望 62d5e86b78e9e5e2c40c1a6c0acdfcefac2e2d70e2834cec06b63f621abf3a59
```

如果不方便上传，也可以让启动器直接从 GitHub 下载。需要手动下载时先打印地址、目标路径和已有字节，再断点续传：

```bash
URL=https://github.com/sfumato-ai/tela/releases/download/v0.5.25/tela-linux-x86_64-cu134.tar.gz
OUT=/mnt/workspace/minimax/tela-linux-x86_64-v0.5.25-cu134.tar.gz   # 仙宫云改为 /root/tela-h3/
echo "地址: $URL"
echo "目标: $OUT"
echo "已有字节: $(stat -c %s "$OUT" 2>/dev/null || echo 0)"
wget --progress=dot:giga -c -O "$OUT" "$URL"
stat -c '%s %n' "$OUT" && sha256sum "$OUT"
```

下载中断会保留已有字节，重复执行同一条命令即可续传。包放在其他目录时，启动时用 `TELA_ASSET_PATH` 指向它。

### 2.3 同步代码

1. 同步 Studio 改动的 7 个文件到 `$STUDIO`：`bootstrap.py`、`server.py`、`preflight.py`、`inference_profiles.py`、`video_api.py`、`index.html`、`studio.js`。其余 5 个配套文件（`applog.py`、`video_jobs.py`、`start.sh`、`doctor.sh`、`studio.css`）本次未改，确认仍在同一层即可。
   - `inference_profiles.py` 含两段式武戏档位的两段 LoRA 链、噪声表和拆分点，必须与 `server.py` 一起同步；两段式第一段依赖 Tela v0.5.25 CLI 的 `--stop-after-step`，旧版 Tela 不支持。
   - `server.py` 与 Tela v0.5.25 必须一起更新：v0.5.23 起 `/render` 默认关闭，新版 `server.py` 启动 Tela 时会加 `--allow-legacy-render` 显式开启。
2. 同步 `代码/infinite-canvas/`（不含 `node_modules`）并重新构建：

```bash
cd "$STUDIO/infinite-canvas"
pnpm build:cli
```

本次没有改动 `package.json`，不需要重新装依赖。如果备份过旧的 `infinite-canvas`，构建完成后按部署文档重启次元创作服务。

## 三、启动与版本确认

按部署文档重启 Studio：

- DSW：执行 [DSW部署.md](DSW部署.md)「已部署实例更新代码」的重启代码块。
- 仙宫云：重启实例执行开机脚本，或按 [仙宫云部署.md](仙宫云部署.md) 重新拉起 `start.sh`。

### 3.1 安装日志与版本

```bash
grep -E '复用已校验的 Tela|Tela 准备失败|Tela 版本|checkpoint 已对齐|获取 Tela' "$DATA/logs/studio.log" | tail -n 30
```

预期：

- [ ] 出现 `[依赖] 复用已校验的 Tela v0.5.25 安装包：...` 或 `[依赖] 获取 Tela v0.5.25 Linux 预编译包：...`，随后有包含 `0.5.25` 的版本输出。
- [ ] 没有 `Tela 准备失败`、`Tela 版本与 v0.5.25 不符`。
- [ ] 首次安装或重新解压时出现 `default.txt checkpoint 已对齐为：minimax_h3_ref2va_pruned_int8_convrot.safetensors`，以及 `anyflow2-ref2va.txt checkpoint 已对齐为：...`（已有同版本目录且已修正过时不会重复打印）。

直接核对 preset：

```bash
grep -H '^checkpoint=' "$DATA/software/tela-v0.5.25/presets/default.txt" "$DATA/software/tela-v0.5.25/presets/anyflow2-ref2va.txt"
"$DATA/software/tela-v0.5.25/bin/tela" --version
```

- [ ] 两个 preset 的 `checkpoint=` 都是 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`。
- [ ] `tela --version` 输出包含 `0.5.25`（若可执行文件不在 `bin/`，用 `find "$DATA/software/tela-v0.5.25" -name tela -type f` 找路径）。

### 3.2 自检与接口存活

```bash
curl -fsS "$BASE/api/health" | python3 -m json.tool | head -n 60
curl -fsS "$BASE/api/preflight" | python3 -m json.tool | head -n 100
```

- [ ] `/api/health` 返回 `ok: true`，`state` 为 `idle`（尚未加载推理）或 `ready`；`preflight` 中 Tela 项为 ok，缺权重/缺社区 LoRA 的提示符合预期。
- [ ] 页面可打开，状态栏显示「待命 · 点击生成时加载」。

首次生成后再核对子进程参数：

```bash
ps -eo pid,args | grep '[t]ela serve'
curl -fsS "$TELA/health"
```

- [ ] 进程参数包含 `serve ... --allow-legacy-render --listen 127.0.0.1:8765`。
- [ ] Tela `/health` 的 `ready` 为 `true`。

再探测 `/render` 是否已开启（此时尚无模型加载也能确认路由存在）：

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$TELA/render" -H 'Content-Type: application/json' -d '{}'
```

- [ ] 返回不是 `404`（通常是 `400`，提示缺少 `out` 等参数）。返回 `404` 说明 `--allow-legacy-render` 未生效或运行的仍是旧 `server.py`，先不要继续出片。

## 四、测试辅助

### 4.1 提交并等待任务完成的脚本

把下面内容保存为 `/tmp/h3_check.py`，后面用例直接传 JSON：

```bash
cat >/tmp/h3_check.py <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:7860"


def main():
    payload = json.loads(sys.argv[1])
    request = urllib.request.Request(
        f"{BASE}/api/render",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        print("提交失败 HTTP", error.code)
        print(error.read().decode("utf-8", "replace"))
        raise SystemExit(1)
    job_id = result["job_id"]
    print("job_id:", job_id, "state:", result.get("state"), flush=True)
    while True:
        time.sleep(3)
        with urllib.request.urlopen(f"{BASE}/api/jobs/{job_id}", timeout=30) as response:
            job = json.load(response)
        state = job.get("state")
        if state in ("completed", "failed", "cancelled"):
            print(json.dumps(job, ensure_ascii=False, indent=2))
            raise SystemExit(0 if state == "completed" else 1)
        print("state:", state, flush=True)


if __name__ == "__main__":
    main()
PY
```

用法：`python3 /tmp/h3_check.py '<JSON>'`。提交失败会打印服务器返回的中文原因；成功时最后打印任务快照，其中 `result.wall_ms`、`result.dit_ms`、`result.filename` 用来填记录表。若 Studio 端口不是 7860，改脚本里的 `BASE`。

### 4.2 上传参考素材与测试样本

上传接口返回 `file_id`，后续填进请求 JSON：

```bash
curl -fsS -X POST "$BASE/api/upload" -F "file=@/path/ref.png"
# 返回示例：{"ok": true, "file_id": "<20位十六进制>.png", "filename": "ref.png"}
```

没有现成素材时，可以在有系统 `ffmpeg` 的实例上快速生成最小测试文件：

```bash
mkdir -p /tmp/h3-test-media
ffmpeg -y -f lavfi -i "testsrc2=size=864x480:rate=24" -frames:v 1 /tmp/h3-test-media/ref.png
ffmpeg -y -f lavfi -i "sine=frequency=440:duration=3" /tmp/h3-test-media/a1.wav
ffmpeg -y -f lavfi -i "sine=frequency=660:duration=2" /tmp/h3-test-media/a2.wav
```

### 4.3 日志观察

另开一个终端持续看日志（或每跑几条后回看）：

```bash
tail -n 60 -f "$DATA/logs/studio.log"
tail -n 60 -f "$DATA/logs/tela.log"
```

保留三条约定：

- 所有用例先用 `frames: 73`（约 3 秒）、`width: 864`、`height: 480`、固定 `seed: 20261220`，方便横向比较耗时与画面；需要更长片段时再单独确认。
- 每条任务完成后再提交下一条，避免排队和显存切换干扰判断。
- 测试统一用 `audio: "generate"`，除非该用例另有说明。

## 五、用例总表

优先级说明：

- **P0**：升级阻断级，必须全部通过。社区档位用例在未准备对应权重时跳过并记录「未测试」；`combat` 为两段式武戏档位，需要 7 个 LoRA（公开来源与校验值见《武戏社区模型下载指南》，其中 DMAD 4 步 LoRA 在 AutoDL 公共库使用按权重比对确认的 rank 39 压缩版），未备齐时 P0-9 可只验证已备齐的普通社区档位（如 `wushu`、`realism`），两段式用例移到 P1-10 并记录「未测试」。
- **P1**：本次新增能力验证（`res_2s`、FP16 VAE 解码、步间缓存、两段式武戏），至少完成 P1-1、P1-2、P1-3、P1-4；备齐 7 个 LoRA 时完成 P1-10。

| 编号 | 用例 | 优先级 |
|---|---|---|
| P0-1 | 启动与版本（第三节） | P0 |
| P0-2 | Pika 文生 6 步（默认方案，首次加载） | P0 |
| P0-3 | Pika 文生 8 步（high） | P0 |
| P0-4 | Pika 图生 6 步（FL2VA 首帧） | P0 |
| P0-5 | Pika 多参考 6 步（default preset） | P0 |
| P0-6 | AnyFlow 多参考 4 步（ref2va preset） | P0 |
| P0-7 | AnyFlow 文生 4 步（t2va preset） | P0 |
| P0-8 | 原版 H3 32 步（base）文生 | P0 |
| P0-9 | 普通社区档位（LoRA fold、全量主干、AdaLN 告警） | P0（权重未备齐则记录未测试） |
| P0-10 | 多条外部音频 RefMod | P0 |
| P0-11 | 停止生成与后续恢复 | P0 |
| P0-12 | 显存释放 `/api/free` 原地释放与快速恢复 | P0 |
| P1-1 | `res_2s` 采样器 | P1 |
| P1-2 | `vae_video_dec=fp16` 视频解码 | P1 |
| P1-3 | `step_cache=liteca`（原版 32 步 Euler） | P1 |
| P1-4 | `step_cache=liteca`（普通社区 25 步 Euler） | P1 |
| P1-5 | `step_cache=tea` / `taylor` | P1（可选） |
| P1-6 | 少步/蒸馏方案上的 `step_cache` 行为 | P1 |
| P1-7 | Pika 多参考 preset + `step_cache` | P1 |
| P1-8 | `res_2s` 与 `step_cache` 组合 | P1（可选） |
| P1-9 | `crf` / `pix_fmt` 回归 | P1 |
| P1-10 | 两段式武戏档位（`combat` / `combat_fast`） | P1（7 个 LoRA 未备齐则记录未测试） |
| P2-1 | 次元创作 / Studio 新增控件 | P2 |
| P2-2 | 从次元创作提交 `step_cache` 任务 | P2 |
| P2-3 | 切换推理方案清空步间缓存 | P2 |
| P2-4 | API Key `/v1/videos` 冒烟（可选） | P2 |

### P0-2 Pika 文生 6 步（默认方案）

请求（不传 `quality`，默认即「皮卡文戏快速（6 步）」）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate"}'
```

预期与检查点：

- [ ] 任务 `completed`，页面可预览、下载，音频正常。
- [ ] `studio.log` 出现 `[生成开始] ... · 文生视频 · FL2VA · ... · pika · 6 步 · 视频解码 int8`。
- [ ] 首次加载的 `启动推理服务 ... args=` 包含 `--allow-legacy-render`、`--lora pika_h3_flex_fl2va_v1_bf16.safetensors:1.0`、`--knots 1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0`。
- [ ] `tela.log` 末尾无错误；`curl -fsS "$TELA/health"` 返回 `ready: true`。
- 记录：`job_id`、`wall_ms`、`dit_ms`；若做了升级前基线，对比画质与耗时。

### P0-3 Pika 文生 8 步（high）

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"high"}'
```

- [ ] 任务完成；`studio.log` 有 `pika · 8 步`，最新一条 `启动推理服务` 的 args 含 `--steps 8` 且不含 `--knots`。
- [ ] 从 6 步切到 8 步时 Tela 进程重启（日志出现新的 `启动推理服务`），完成后状态回到 `ready`。

### P0-4 Pika 图生 6 步（FL2VA 首帧）

先上传一张测试图得到 `file_id`：

```bash
curl -fsS -X POST "$BASE/api/upload" -F "file=@/tmp/h3-test-media/ref.png"
```

将返回的 `file_id` 填入 `first_frame`：

```bash
python3 /tmp/h3_check.py '{"mode":"image","prompt":"The craftsperson in the first frame slowly looks up and smiles, warm window light, gentle camera push-in","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","first_frame":"<替换为 PNG file_id>"}'
```

- [ ] 任务完成；`studio.log` 可见 `图生视频 · FL2VA`，且从 8 步切回 6 步时使用 `--knots` 六步表。
- [ ] 成片首帧与参考图一致，无花屏或黑帧。

### P0-5 Pika 多参考 6 步（default preset）

复用 P0-4 上传的图片 `file_id`：

```bash
python3 /tmp/h3_check.py '{"mode":"references","prompt":"<Picture 1> is the subject. A gentle breeze moves the hair, the camera slowly pushes in, natural ambient sound.","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","references":["<替换为 PNG file_id>"]}'
```

- [ ] 任务完成，没有 `checkpoint ... not found`。
- [ ] 最新一条 `启动推理服务` 的 args 只有 `--checkpoint minimax_h3_ref2va_pruned_int8_convrot.safetensors --quant dit=int8 --quant vae-video-dec=int8 --spark ... --vram-budget ... --allow-legacy-render --listen ...`，**不包含** `--lora`、`--knots`、`--steps`、`--sampler`、`--cfg`、`--shift`（说明走了请求级 `preset=default`）。
- [ ] `tela.log` 无错误。

### P0-6 AnyFlow 多参考 4 步（ref2va preset）

需要 `models/loras/anyflow2_h3_ref2va_33b_4step_bf16.safetensors` 已就绪；缺失时提交会被 preflight 拦下（HTTP 409 `missing_dependency`），记录为未测试。

```bash
python3 /tmp/h3_check.py '{"mode":"references","prompt":"<Picture 1> is the subject. The camera orbits slowly, soft daylight, natural ambient sound.","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","references":["<替换为 PNG file_id>"],"quality":"anyflow"}'
```

- [ ] 任务完成；最新 `启动推理服务` args 不含 `--lora/--steps/--sampler/--cfg/--shift`。
- [ ] 没有 `checkpoint ... not found`，`tela.log` 无适配器相关报错。

### P0-7 AnyFlow 文生 4 步（t2va preset）

需要 `models/loras/anyflow2_h3_t2va_33b_4step_bf16.safetensors` 已就绪。

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"anyflow"}'
```

- [ ] 任务完成；最新 `启动推理服务` args 不含 `--lora/--steps/--sampler/--cfg/--shift`。
- [ ] 成片正常，`tela.log` 无报错。

### P0-8 原版 H3 32 步（base）文生

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base"}'
```

- [ ] 任务完成；`studio.log` 有 `base · 32 步` 和 `步缓存 liteca`（原版 H3 默认启用 LiteCa 步间缓存）；`GET /api/jobs/<job_id>` 的 `result.step_cache` 为 `liteca`，`recipe.inference_options` 中没有 `step_cache`（默认值由服务端套用）。
- [ ] 最新 `启动推理服务` args 含 `--steps 32 --sampler euler --cfg 4.5 --shift 6/3`，且不含任何 `--lora`，也不含 `step-cache` 相关参数（步间缓存按请求下发，不重启 Tela）。
- 再跑一条显式关闭步缓存的纯 32 步基线（供 P1-1、P1-3、P1-5 对比耗时）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base","step_cache":"off"}'
```

- [ ] 基线 `studio.log` 有 `步缓存 off`，`result.step_cache` 为 `off`；记录这条的 `wall_ms`、`dit_ms`，作为 P1-1、P1-3、P1-5 的基线。

### P0-9 普通社区档位（LoRA fold / 全量主干 / AdaLN 告警）

至少对已准备权重的普通社区档位各跑一条；建议覆盖 `wushu`（需要全量主干预备）与 `realism`（只需要一个社区 LoRA）。两段式武戏档位（`combat`、`combat_fast`）已改为两段执行，不在这里测，见 P1-10。

功夫 V7 组合（FL2VA 文生，多参考把 `mode` 改为 `references` 并带 `references` 即可）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A wushu practitioner performs a flowing sword form in a bamboo grove, low-angle tracking shot, wind and fabric sounds","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"wushu"}'
```

```bash
python3 /tmp/h3_check.py '{"mode":"references","prompt":"<Picture 1> performs a flowing sword form in a bamboo grove, low-angle tracking shot, wind and fabric sounds","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","references":["<替换为 PNG file_id>"],"quality":"wushu"}'
```

写实人像（剪枝主干 + 单个社区 LoRA，需要 `h3-realism-people-t2v-i2v-r2v.safetensors`）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"realism"}'
```

- [ ] 任务完成；`studio.log` 有社区档位标记、`25 步` 和 `步缓存 liteca`（普通社区武戏档位默认启用 LiteCa）；`GET /api/jobs/<job_id>` 的 `result.step_cache` 为 `liteca`。
- [ ] 启动 args 含 `--lora <文件>:<权重>:fold`；`wushu` 的 `--checkpoint` 为全量主干 `minimax_h3_fl2va_int8_convrot.safetensors`（文生/图生）或 `minimax_h3_ref2va_int8_convrot.safetensors`（多参考）；`realism` 的 `--checkpoint` 为剪枝主干。
- [ ] 成片没有明显崩坏或全黑；任务 recipe 的 `prompt` 保持原文（触发词只在发给 Tela 的副本里追加，`GET /api/jobs/<job_id>` 可核对 `recipe.prompt` 未被改写；`realism` 会追加 `r34l1sm`）。
- [ ] **重点观察 `tela.log`**：Tela v0.5.23 起对曲线形式 checkpoint 上的全角 AdaLN LoRA 键改为告警跳过。若出现 `AdaLN`、`skip`、`ignored` 等告警，把完整日志行记录下来；如果某条 LoRA 全部键被跳过或加载报错，停止该档位后续用例并回传日志。
- 若还准备了 `camera` 档位，补一条文生即可，检查方式相同。

### P0-10 多条外部音频 RefMod

先上传 1 张图片和 2 条音频（`a1.wav`、`a2.wav`），记录三个 `file_id`：

```bash
curl -fsS -X POST "$BASE/api/upload" -F "file=@/tmp/h3-test-media/ref.png"
curl -fsS -X POST "$BASE/api/upload" -F "file=@/tmp/h3-test-media/a1.wav"
curl -fsS -X POST "$BASE/api/upload" -F "file=@/tmp/h3-test-media/a2.wav"
```

```bash
python3 /tmp/h3_check.py '{"mode":"references","prompt":"<Picture 1> is the subject. The scene plays with soft ambient music and a gentle voice in the background.","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","references":["<图片 file_id>","<a1.wav file_id>","<a2.wav file_id>"]}'
```

- [ ] `studio.log` 出现 `[音频预编码] <job_id> · 2 条 · ...`，随后恢复渲染并完成。
- [ ] `tela.log` 中 `tela refmod --dtype f16 -o ... --ref ... --ref ...` 成功，没有编码报错。
- [ ] 成片包含生成音频，任务 `state` 为 `completed`。
- 备注：本次升级只在请求体追加步间缓存选项，RefMod 流程本身未改；若失败先核对音频文件是否可解码、是否超过 30 秒。

### P0-11 停止生成与后续恢复

1. 提交一条耗时较长的任务（选原版 H3 32 步，或社区 25 步）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A long slow dolly shot through a rainy neon street, reflections on wet asphalt","width":864,"height":480,"frames":209,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base"}'
```

2. 看到日志进入 `[生成开始]` 或任务 `state` 变为 `generating` 后，在生成期间验证 `/api/free` 被拒绝：

```bash
curl -s -o /tmp/free-busy.json -w '%{http_code}\n' -X POST "$BASE/api/free"
cat /tmp/free-busy.json
```

3. 停止该任务（把 `<job_id>` 换成上一步打印的值）：

```bash
curl -fsS -X DELETE "$BASE/api/jobs/<job_id>"
sleep 8
curl -fsS "$BASE/api/jobs/<job_id>" | python3 -m json.tool
ps -eo pid,args | grep '[t]ela serve' || echo "no tela process"
```

4. 再提交一条 P0-2 的 Pika 6 步文生任务，确认恢复。

检查点：

- [ ] 生成中 `POST /api/free` 返回 `409`（「正在加载模型或生成视频，任务完成后可释放显存」）。
- [ ] `DELETE` 返回 `202` 或 `200`，随后任务 `state` 为 `cancelled`，`studio.log` 出现 `[停止任务]`/`[任务已停止]`。
- [ ] Tela 进程已退出（`no tela process`）。
- [ ] 后续 Pika 任务正常完成，`/api/health` 状态恢复。

### P0-12 显存释放 `/api/free` 原地释放与快速恢复

前置：P0-2 这类任务刚完成、Tela 进程仍在运行时执行。

```bash
echo "== 释放前 =="
nvidia-smi --query-gpu=memory.used,memory.free --format=csv
pgrep -af 'tela serve'
curl -fsS -X POST "$BASE/api/free" | python3 -m json.tool
echo "== 释放后 =="
sleep 2
nvidia-smi --query-gpu=memory.used,memory.free --format=csv
pgrep -af 'tela serve'
curl -fsS "$BASE/api/health" | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k: d.get(k) for k in ("ready","state","vram_budget")})'
```

然后再提交一条与 P0-2 相同的 Pika 6 步任务：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate"}'
echo "== 恢复后 =="
pgrep -af 'tela serve'
grep -E 'Tela 已原地释放显存|Tela /free 不可用|启动推理服务' "$DATA/logs/studio.log" | tail -n 5
```

检查点：

- [ ] `/api/free` 返回 `freed_in_place: true`、`ready: false`、`state: "idle"`，含 `vram_free_mb`。
- [ ] 释放后 `nvidia-smi` 显示显存明显下降（约 12 GiB 量级，允许有残留），且 `tela serve` 进程 **PID 不变、仍然存活**。
- [ ] `studio.log` 出现 `[推理服务] Tela 已原地释放显存（可用 ... MB），下次生成快速恢复。`
- [ ] 再次生成时不再出现新的 `启动推理服务` 日志，PID 不变，任务很快开始并完成（约 0.5 秒级恢复，明显快于冷启动）。
- [ ] 在 `parked` 状态下再点一次释放：`/api/free` 仍返回 `200` 且 `freed_in_place: true`，无报错。
- [ ] 页面上的「释放 Tela 占用的显存」按钮提示「已释放 Tela 占用的显存，下次生成快速恢复。」（可在 P2 一起看）。
- 说明：`freed_in_place: false`（回退为卸载进程）只在 Tela 进程不存在或 `/free` 异常时发生，v0.5.25 正常路径不应出现；若出现，记录 `studio.log` 里 `/free` 失败原因。

### P1-1 `res_2s` 采样器

在原版 H3 32 步基础上加 `"sampler":"res_2s"`。为单独验证采样器，显式关闭步间缓存（原版 H3 默认会带 LiteCa；`res_2s` 与 LiteCa 的组合见 P1-8）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base","sampler":"res_2s","step_cache":"off"}'
```

- [ ] 任务完成；最新 `启动推理服务` args 含 `--sampler res_2s --cfg 4.5 --shift 6/3 --steps 32`。
- [ ] 与 P0-8 的显式关闭基线（`euler` + `step_cache=off`）比较：记录 `wall_ms`/`dit_ms` 和成片；`res_2s` 每步 2 次 NFE，耗时约为 `euler` 的 2 倍属正常，重点看画面无 NaN 花屏、无节奏异常。
- [ ] `tela.log` 无未知采样器报错。

### P1-2 `vae_video_dec=fp16` 视频解码

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","vae_video_dec":"fp16"}'
```

- [ ] 任务完成；最新 `启动推理服务` args 含 `--quant vae-video-dec=fp16`，同时保留 `--quant dit=int8`。
- [ ] 依赖 `models/vae/minimax_h3_video_vae_fp16.safetensors` 存在且大小正确（八件套模型清单内，正常都已下载）。
- [ ] 与 P0-2（int8 解码）比较耗时和画质；FP16 预期更慢、细节略好。若出现显存不足，记录报错并改用 `"vram_budget":"16gb"` 重试，把两种结果都记下。

### P1-3 `step_cache=liteca`（原版 32 步 Euler）

原版 H3 现在默认启用 LiteCa：留空 `step_cache` 时服务端自动按 `liteca` 下发（P0-8 的默认请求已覆盖）。这里再显式指定一次，核对与默认路径一致，并与 P0-8 的显式关闭基线对比：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base","step_cache":"liteca"}'
```

- [ ] `studio.log` 出现 `[生成开始] ... · base · 32 步 · 视频解码 int8 · 步缓存 liteca`。
- [ ] `GET /api/jobs/<job_id>` 的 `result.step_cache` 为 `liteca`，`recipe.inference_options.step_cache` 为 `liteca`；与 P0-8 默认请求的结果一致。
- [ ] 请求参数走 `step-cache=liteca`，不会为此重启 Tela：若紧接 P0-8（同为 base 32 步 Euler）执行，`启动推理服务` 不新增日志，PID 不变。
- [ ] 与 P0-8 的显式关闭基线（`step_cache=off`）同种子、同尺寸对比：记录 `wall_ms`/`dit_ms` 的下降幅度（预期明显提速），并目视对比画面细节、运动、音画同步是否可接受。
- [ ] `tela.log` 无 `step-cache` 相关报错。

### P1-4 `step_cache=liteca`（普通社区 25 步 Euler）

普通社区武戏档位默认启用 LiteCa：留空 `step_cache` 会自动按 `liteca` 下发。两段式武戏档位（`combat`、`combat_fast`）固定关闭步间缓存，不适用本条。下面用 `realism`（剪枝主干 + 单个社区 LoRA，需要 `h3-realism-people-t2v-i2v-r2v.safetensors`）验证；已准备 `wushu` 时可同样替换 `quality`。先跑显式关闭的基线，再跑留空默认与显式 `liteca`。

基线（显式关闭）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"realism","step_cache":"off"}'
```

留空默认（请求不带 `step_cache`）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"realism"}'
```

显式 `liteca`：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"realism","step_cache":"liteca"}'
```

- [ ] 基线：`studio.log` 出现 `步缓存 off`，`result.step_cache` 为 `off`。
- [ ] 留空默认：`studio.log` 出现 `步缓存 liteca`，`result.step_cache` 为 `liteca`，`recipe.inference_options` 中没有 `step_cache` 字段（默认值由服务端套用）。
- [ ] 显式 `liteca`：`studio.log` 出现 `步缓存 liteca`，`result.step_cache` 为 `liteca`，`recipe.inference_options.step_cache` 为 `liteca`。
- [ ] 三条之间 Tela 进程不重启（PID 不变）。
- [ ] 与基线对比耗时与画面；记录 `wall_ms`/`dit_ms`。
- 普通社区 25 步 Euler 是官方文档推荐的 LiteCa 场景之一；如果耗时没有下降，记录 `tela.log` 是否提示跳过。两段式武戏档位的步间缓存行为在 P1-10 验证（应完全不发送 `step-cache`）。

### P1-5 `step_cache=tea` / `taylor`（可选）

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base","step_cache":"tea"}'
```

把 `"step_cache":"tea"` 改成 `"taylor"` 再跑一次。

- [ ] 两次都能完成或至少不崩溃；`studio.log` 出现对应 `步缓存 tea` / `步缓存 taylor`，`result.step_cache` 为 `tea` / `taylor`。
- [ ] 记录 `wall_ms`/`dit_ms` 与画面，并与 P0-8 的显式关闭基线对比；若 Tela 报参数不支持，保留完整报错（Studio 验证过参数在白名单内，报错说明 Tela 侧有额外约束，需要回传）。

### P1-6 少步/蒸馏方案上的 `step_cache` 行为

Pika 6 步（默认方案）加 `step_cache`：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","step_cache":"liteca"}'
```

AnyFlow 4 步加 `step_cache`（需要 t2va 适配器）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"anyflow","step_cache":"liteca"}'
```

- [ ] 两条任务都正常完成，没有报错或画质突变；`studio.log` 有 `步缓存 liteca`。
- [ ] 记录 `wall_ms`/`dit_ms` 与 `tela.log` 中是否有自动跳过（bypass）提示。按文档，步间缓存只对 10 步以上的确定性采样有效，少步蒸馏方案自动跳过属于预期，不算失败。

### P1-7 Pika 多参考 preset + `step_cache`

```bash
python3 /tmp/h3_check.py '{"mode":"references","prompt":"<Picture 1> is the subject. A gentle breeze moves the hair, the camera slowly pushes in, natural ambient sound.","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","references":["<替换为 PNG file_id>"],"step_cache":"liteca"}'
```

- [ ] 任务完成；最新 `启动推理服务` args 仍 **不含** `--lora/--knots/--steps/--sampler/--cfg/--shift`（`step_cache` 不应被当成采样覆盖而破坏官方 `default` preset）。
- [ ] `GET /api/jobs/<job_id>` 的 `recipe.inference_options` 中 `step_cache` 为 `liteca`。
- [ ] 记录 `tela.log` 是否提示 6 步 preset 跳过步缓存；若 Tela 报 preset 不能和 `step-cache` 同时使用，记录完整报错并回传（这属于需要修代码的情况）。

### P1-8 `res_2s` 与 `step_cache` 组合（可选）

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"base","sampler":"res_2s","step_cache":"liteca"}'
```

- [ ] 不报错并完成，或清晰报出可解释的拒绝信息（记录）。
- [ ] 与 P1-1（`res_2s` + `step_cache=off`）对比耗时；记录 `tela.log` 是否有跳过提示。按文档 `res_2s` 会自动绕过 tea/taylor 的步跳过，LiteCa 与 `res_2s` 的实际组合效果以本次云端结果为准，记录下来即可，不预设通过阈值。原版 H3 默认已带 LiteCa，所以 P1-1 显式关闭步缓存单独验证采样器；本条显式指定 `liteca` 验证组合效果。

### P1-9 `crf` / `pix_fmt` 回归

连续提交两条 Pika 6 步文生任务，第一条带 `"crf":18,"pix_fmt":"yuv444p"`，第二条带 `"crf":23,"pix_fmt":"yuv420p"`：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","crf":18,"pix_fmt":"yuv444p"}'
python3 /tmp/h3_check.py '{"mode":"text","prompt":"A craftsperson shapes a wooden bowl on a workbench, warm window light, gentle camera push-in, natural sound of wood shavings","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","crf":23,"pix_fmt":"yuv420p"}'
```

- [ ] 两条都完成；两条之间没有新的 `启动推理服务` 日志（PID 不变，说明 `crf`/`pix_fmt` 仍按请求下发）。
- [ ] 第一条文件体积大于第二条；若实例有 `ffprobe`，可核对像素格式分别为 `yuv444p` 与 `yuv420p`。

### P1-10 两段式武戏档位（`combat` / `combat_fast`）

前置：

- 按 [武戏社区模型下载指南](武戏社区模型下载指南.md) 备齐 7 个 LoRA，直接平铺放在 `$DATA/models/loras/` 根目录并保持文件名原样（含 `受击反应(1).safetensors` 的中文括号）。缺任意一个时提交前会被拦下并列出缺少的文件，记录「未测试」。
- 确认方案元数据：`curl -fsS "$BASE/api/inference-profiles"` 中 `profiles.combat` 有 `"staged": true`、`sampling.steps` 为 14、`stages` 为 8 步 `er_sde` + 6 步 `lcm`、`step_cache` 为 `"off"`；`profiles.combat_fast` 为 12 步 6+6。`GET /api/preflight` 或页面「重新检查」显示社区武戏档位权重齐全。
- 首次上机重点观察 `tela.log` 里 7 个 LoRA 是否都加载成功，尤其是二采的 `minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors`（ShotVault 用 legacy 加载方式，Tela 加载器是否等价未实测）和中文括号文件名 `受击反应(1).safetensors`。

用例 1：`combat` 文生（显式种子，864×480、73 帧、3 秒）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"Two martial artists exchange quick punches and blocks in a sunlit training hall, handheld camera follows the motion, crisp impact sounds","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"combat"}'
```

- [ ] 任务 `completed`，成片可预览，音画正常，无黑帧/花屏。
- [ ] `GET /api/jobs/<job_id>`：`result.steps` 为 14、`result.step_cache` 为 `"off"`、`result.staged` 为 `true`、`result.seed` 为 `20261220`、`result.handover_sigma` 为 `0.815`、`result.pass1_wall_ms` 大于 0、`result.wall_ms` 大于 `result.pass1_wall_ms`（`wall_ms` 含第一段、重启 serve 与第二段全部耗时；`dit_ms` 只是第二段 Tela 返回的统计）。
- [ ] `studio.log` 的 `[生成开始]` 含 `combat · 14 步（8+6） · 采样 er_sde → lcm`、`两段式`、`种子 20261220`，不含 `步缓存`。
- [ ] `studio.log` 依次出现 `[两段式] 第一段开始`、`启动两段式第一段`、`[两段式] 第一段完成`、`启动两段式第二段`。
- [ ] `启动两段式第一段` 的 args：`--checkpoint minimax_h3_fl2va_pruned_int8_convrot.safetensors`（剪枝主干）；6 条 `--lora` 按顺序为 `minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors:0.85:fold`、`minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors:0.5:fold`、`H3_Combat_V2.safetensors:0.65:fold`、`Motion_Repair_V2.safetensors:0.5:fold`、`受击反应(1).safetensors:0.35:fold`、`H3_speed_slider_1.1_r.safetensors:3:fold`；`--knots 1.0,0.992,0.978,0.960,0.938,0.912,0.882,0.850,0.815,0.770,0.690,0.560,0.380,0.160,0`；`--sampler er_sde`、`--cfg 1.0`、`--shift 12/3`、`--seed 20261220`、`--prompt @…pass1.prompt.txt`、`--stop-after-step 8`、`-o …pass1.safetensors`；不含 `resume-step`、`canvas`、`step-cache`。
- [ ] `启动两段式第二段` 带 `canvas=…pass1.safetensors`（文件名）和 `resume_step=8`；最新一条 `启动推理服务` 的 args 为同一剪枝主干、5 条二采 `--lora`（`minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors:0.8:fold`、`H3_Combat_V2.safetensors:0.65:fold`、`Motion_Repair_V2.safetensors:0.35:fold`、`受击反应(1).safetensors:0.35:fold`、`H3_speed_slider_1.1_r.safetensors:3:fold`）、同一张 `--knots`、`--sampler lcm --cfg 1.0 --shift 12/3`，且不含 `step-cache`。
- [ ] `tela.log` 无 LoRA 加载报错或 AdaLN 跳过告警，无 `resume-step` / `canvas` 校验错误；记录日志中的 LoRA 加载行和两段耗时。
- [ ] 任务结束后输出目录没有残留 `<输出名>.pass1.safetensors` 和 `<输出名>.pass1.prompt.txt`。

用例 2：`combat_fast` 文生（显式种子）：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"Two martial artists exchange quick punches and blocks in a sunlit training hall, handheld camera follows the motion, crisp impact sounds","width":864,"height":480,"frames":73,"seed":20261220,"spark":true,"vram_budget":"auto","audio":"generate","quality":"combat_fast"}'
```

- [ ] 任务 `completed`；`result.steps` 为 12、`result.staged` 为 `true`、`result.seed` 为 `20261220`、`result.handover_sigma` 为 `0.885`、`result.pass1_wall_ms` 大于 0。
- [ ] `studio.log` 含 `12 步（6+6）`、`种子 20261220`；第一段 args 含 `--stop-after-step 6` 和 12 步 `--knots`，`启动两段式第二段` 的 `resume_step=6`；两段 LoRA 链与用例 1 相同。
- [ ] 记录本条与用例 1 的 `wall_ms`、`pass1_wall_ms`，并目视对比画质与动作。

用例 3：未指定种子（`"seed": -1` 或不传）时由 Studio 解析非 0 种子：

```bash
python3 /tmp/h3_check.py '{"mode":"text","prompt":"Two martial artists exchange quick punches and blocks in a sunlit training hall, handheld camera follows the motion, crisp impact sounds","width":864,"height":480,"frames":73,"seed":-1,"spark":true,"vram_budget":"auto","audio":"generate","quality":"combat_fast"}'
```

- [ ] `result.seed` 是 1–2147483647 之间的非 0 整数，与 `studio.log` 的 `种子 <值>`、第一段 args 的 `--seed <值>` 一致。
- [ ] 任务完成，`tela.log` 无种子相关报错（两段必须使用同一个非 0 种子）。

用例 4：参数校验（不生成，提交即返回或立即取消）：

- [ ] 对 `quality: "combat"` 分别显式传 `steps: 10`、`sampler: "euler"`、`knots: "1,0"`、`step_cache: "liteca"`，Studio 都应拒绝并给出中文原因，任务不进入队列、不启动第一段。
- [ ] 传 `step_cache: "off"` 应被接受并正常进入两段流程；`step_cache` 留空也行。
- [ ] 传 `lora_strength: 2` 应被接受（两段式不受普通档位 1.65 上限约束）；第一段和第二段的 `--lora` 权重都是默认配比 ×2（例如一采加速 LoRA 0.85 变 1.7、滑块 3 变 6，二采 DMAD 0.8 变 1.6）；确认后可取消任务，避免等待完整出片。

用例 5：首尾帧、多参考与多音频（按现有素材选做）：

- [ ] 图生（`mode: "image"` + `first_frame`，可再加 `last_frame`，`quality: "combat"`）：第一段 args 含 `--first-frame`（和 `--last-frame`），主干仍为剪枝 FL2VA；成片首尾帧与参考图一致，`tela.log` 无报错。
- [ ] 多参考加多条音频（`mode: "references"` + 图片和 2 条音频，`audio: "generate"`，`quality: "combat_fast"`）：`studio.log` 先出现 `[音频预编码]`，第一段 args 含 `--ref` 和 `--refmod <临时音频包>`；第二段同样带上这些素材；任务完成，无音频或 RefMod 报错。
- [ ] 可选：`audio: "none"` 跑一条，确认两段都不生成音轨；`audio: "forced"` 带 `forced_audio` 跑一条，确认两段使用同一音频。
- [ ] 取消（建议用 10 秒片段）：看到 `[两段式] 第一段开始` 后执行 `curl -fsS -X DELETE "$BASE/api/jobs/<job_id>"`，任务变为 `cancelled`，`tela render` 与 `tela serve` 进程都结束（`ps -eo pid,args | grep '[t]ela '` 无残留），输出目录没有 `.pass1.safetensors` / `.pass1.prompt.txt`，之后再提交一条普通 Pika 任务能正常恢复。
- [ ] 第一段失败（可选）：临时移走一个一采专用 LoRA（如 `H3_speed_slider_1.1_r.safetensors`）后提交 `combat`，任务应失败并在错误信息中出现 `两段式第一段推理失败` 和 Tela 日志线索，临时文件被清理，恢复文件后重新提交成功。

### P2-1 次元创作与 Studio 新增控件

完成 2.3 的 `pnpm build:cli` 并重启次元创作后：

- [ ] 打开 Studio 网页（7860）→「高级」→ 展开「采样、编码与输出」：采样器下拉有 `res_2s`；视频 VAE 解码有 `FP16（较慢，画质更好）`；「步间缓存」下拉含 `方案默认`、`关闭`、`LiteCa（25/32 步推荐）`、`Tea`、`Taylor`，悬停提示为中文。选「原版 H3」或普通社区档位时第一项显示 `方案默认（LiteCa）`，选「皮卡文戏快速」或「AnyFlow 2.0」时显示 `默认（关闭）`；`GET /api/inference-profiles` 返回 `aliases`、`groups`、`profiles`（含各方案 `sampling.step_cache`）。
- [ ] 打开次元创作（仙宫云 7861）→ 视频创作 → 选 H3 模型 →「高级参数」：采样器含 `res_2s`，VAE 解码含 `FP16`，出现「步间缓存」下拉（同样含「关闭」选项，原版 H3 / 普通社区档位默认项显示 `方案默认（LiteCa）`）。
- [ ] 两个入口刷新/重开后，已选的高级参数仍能回填（浏览器草稿恢复）。
- [ ] 两个入口的推理方案下拉都有「武戏双段组合（8+6 步）」和「武戏双段提速组合（6+6 步）」；选中后步数、采样器、自定义噪声表、步间缓存输入禁用并显示固定提示（总步数 14/12、`er_sde → lcm`、步间缓存固定关闭），LoRA 强度悬停提示两段式不设 1.65 上限；切回普通档位后恢复可编辑。旧草稿/配方里残留的步数、采样器、噪声表、步间缓存值在选中两段式档位时被清空（次元创作提交时由 `hailuo.ts` 跳过这些字段）。

### P2-2 从次元创作提交 `step_cache` 任务

- [ ] 在次元创作选择 H3 视频、推理方案选「原版 H3（32 步，无 LoRA）」、步间缓存选 `LiteCa（25/32 步推荐）`，提交一条 3 秒 480P 的测试任务。
- [ ] 任务完成后，在 `studio.log` 看到 `步缓存 liteca`；在 `GET /api/jobs/<job_id>` 的 `recipe.inference_options.step_cache` 为 `liteca`；成片在画布节点可预览。
- [ ] 再把步间缓存改回 `方案默认（LiteCa）` 提交一条：`recipe.inference_options` 不含 `step_cache`，`studio.log` 仍显示 `步缓存 liteca`，`result.step_cache` 为 `liteca`。

### P2-3 切换推理方案清空步间缓存

- [ ] Studio 网页：先把步间缓存选为 `LiteCa`，再把推理方案从「皮卡文戏快速（6 步）」切到任意其他方案（如原版 H3），步间缓存自动回到 `方案默认（LiteCa）`（提交时由服务端按 liteca 下发，不等于用户显式选择）；再切回「皮卡文戏快速」，步间缓存显示 `默认（关闭）` 且不保留之前的选择。
- [ ] 次元创作：同样操作，步间缓存被清空（回到方案默认）。

### P2-4 API Key `/v1/videos` 冒烟（可选）

若线上使用 API Key 渠道，验证一条最小任务仍可走通：

```bash
KEY=$(curl -fsS "$BASE/api/video-config" | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"])')
curl -fsS -X POST "$BASE/v1/videos" -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d '{"model":"minimax-h3-t2v","prompt":"A calm lake at sunrise, slow push-in","seconds":3,"size":"864x480","quality":"default"}'
```

- [ ] 返回包含 `id`（`video_...`）的任务对象；轮询 `GET /v1/videos/<id>` 能到 `completed` 并取到内容。
- [ ] 若携带 `"quality":"base","step_cache":"liteca"`，确认同样被接受且 `studio.log` 出现 `步缓存 liteca`。

## 六、证据记录表

把关键结果填进下表（或直接整理同样字段的文本），验收时一目了然：

| 用例 | job_id | 结果 | wall_ms / dit_ms | 关键日志或现象 | 结论 |
|---|---|---|---|---|---|
| P0-2 Pika 6 步 | | | | | |
| P0-3 Pika 8 步 | | | | | |
| P0-4 Pika 图生 | | | | | |
| P0-5 Pika 多参考 preset | | | | | |
| P0-6 AnyFlow 多参考 | | | | | |
| P0-7 AnyFlow 文生 | | | | | |
| P0-8 base 32 步 | | | | | |
| P0-9 社区档位 | | | | | |
| P0-10 多音频 RefMod | | | | | |
| P0-11 停止/恢复 | | | | | |
| P0-12 `/api/free` | | | | | |
| P1-1 `res_2s` | | | | | |
| P1-2 FP16 解码 | | | | | |
| P1-3 LiteCa 32 步 | | | | | |
| P1-4 LiteCa 25 步 | | | | | |
| P1-5 Tea / Taylor | | | | | |
| P1-6 少步方案 | | | | | |
| P1-7 preset + cache | | | | | |
| P1-8 `res_2s` + cache | | | | | |
| P1-9 crf / pix_fmt | | | | | |
| P1-10 两段式武戏 | | | | | |
| P2-1 界面控件 | — | | — | | |
| P2-2 次元创作提交 | | | | | |
| P2-3 方案切换清空 | — | | — | | |
| P2-4 API 冒烟 | | | | | |

## 七、通过标准

1. 第三节全部勾选：版本为 v0.5.25、preset checkpoint 正确、`/render` 非 404、子进程带 `--allow-legacy-render`。
2. P0 全部完成且无失败（未准备权重的社区用例明确记录「未测试」，其余 P0 不得跳过）。
3. P1-1 至 P1-4 有明确结果：新选项不报错、成片可用，步间缓存/采样器耗时有记录；如出现 Tela 拒绝或异常，保留完整日志作为待修复项。备齐两段式武戏所需的 7 个 LoRA 时完成 P1-10，并记录两段日志与耗时。
4. P2 控件与提交流程正常。
5. 与升级前 v0.5.8 基线相比，默认方案画质无明显退化（如仍保留旧版输出，可并排对比）。

时间有限时至少跑：P0-1、P0-2、P0-5、P0-6 或 P0-7、P0-8、P0-10、P0-12，以及 P1-2、P1-3。

## 八、失败排查与回滚

### 8.1 常见现象

| 现象 | 可能原因 | 处理 |
|---|---|---|
| 启动 Tela 报 unknown option / 参数错误 | `server.py` 与 Tela 版本不配套，或装了旧版 Tela | 核对第三节版本、`ps` 参数与 `bootstrap.py` 的 `TELA_VERSION`；确认安装目录是 `tela-v0.5.25` |
| `/render` 返回 404 | 子进程没带 `--allow-legacy-render` | 确认同步了新版 `server.py` 并重启 Studio；查看最新 `启动推理服务` 日志的 args |
| `checkpoint ... not found` | preset 未对齐（`patch_presets` 没跑或手动改错） | 检查 3.1 的 preset 内容；重启 Studio 或按仙宫云部署文档手动 `sed` 后重启 |
| 提交返回 409 `missing_dependency` | 缺模型/LoRA/适配器 | 按响应里的 `blockers` 明细补齐文件；社区档位按社区模型指南准备 |
| `res_2s` / `step_cache` 报不支持 | 实际运行的仍是 v0.5.8 二进制或旧代码 | 核对 `tela --version`、`logs/tela.log` 启动横幅与 `ps` |
| 社区 LoRA 出现 AdaLN skip 告警或效果变差 | v0.5.23 起对曲线形式 checkpoint 的 AdaLN 键告警跳过 | 保留 `tela.log` 原文，记录档位与 LoRA 文件名，待评估是否调整权重或加载方式 |
| 两段式第一段报 unknown option `--stop-after-step` 或没有写出有效 latent | Tela 不是 v0.5.25，或第一段 CLI 参数/模型加载失败 | 核对 `tela --version` 与 `启动两段式第一段` 的 args，保留 `tela.log` 末尾 |
| 两段式第二段报 `resume-step: requires a latent --canvas` 或 `resume-step=N must be < total steps` | 第一段 latent 未生成或被清理，或两段 knots/拆分点不一致 | 保留 `启动两段式第一段`、`启动两段式第二段` 与 `tela.log`；不要手工改档位噪声表 |
| 两段式报找不到 `受击反应(1).safetensors`、DMAD LoRA 或加载告警 | 文件名/中文括号不一致、放进子目录，或 Tela 加载器与该 LoRA 不兼容 | 按指南核对文件名并平铺 `models/loras/` 根目录；把 `tela.log` 的 LoRA 加载行完整回传 |
| `/api/free` 返回 `freed_in_place: false` | Tela 进程不存在，或 `/free` 调用失败 | 看 `studio.log` 中 `Tela /free 不可用` 的具体报错；若页面功能可用但进程被卸载，记录复现步骤 |

收集现场信息：

```bash
tail -n 120 "$DATA/logs/studio.log"
tail -n 120 "$DATA/logs/tela.log"
curl -fsS "$BASE/api/health" | python3 -m json.tool
ps -eo pid,args | grep '[t]ela ' | head
nvidia-smi
```

### 8.2 回滚到 v0.5.8

注意：**不能只换回 v0.5.8 安装包而保留新版 Studio 代码**。v0.5.8 的 `tela serve` 不认识 `--allow-legacy-render`，会把它当未知引擎参数导致启动失败；同时新版界面的 `res_2s` / `fp16` / `step_cache` 在 v0.5.8 也不可用。回滚必须代码与安装包一起退。

1. 停止 Studio 与次元创作，等待当前任务结束或停止任务。
2. 恢复升级前的 Studio 代码与 `infinite-canvas/`（用 2.1 的 `$STUDIO.bak-v0.5.8` 覆盖回 `$STUDIO`，或切回升级前的 Git 提交并重新同步）。
3. 确认 `$DATA/downloads/tela-linux-x86_64-v0.5.8.tar.gz` 存在且 SHA-256 为 `ab84b6710b3d9aa44eea64bbae48359defa85a2e14bf0a6ed428a0d4b47b66b1`（或把本地 `tela-linux-x86_64-v0.5.8-cu134.tar.gz` 上传到部署文档规定的位置，启动器会自动识别）。
4. 旧版 `infinite-canvas` 恢复后重新执行 `pnpm build:cli`。
5. 重启 Studio，确认日志显示使用 v0.5.8、子进程参数中**没有** `--allow-legacy-render`，并跑一条 Pika 6 步文生确认出片。

v0.5.8 的 `bootstrap.py` 内置默认版本为 v0.5.8，会自动解压或查找 `software/tela-v0.5.8/`；已有模型、任务库和成片目录不需要清理。

## 九、需要回传给开发的信息

如果任何用例失败或有异常观察，请回传：

1. 用例编号、提交的完整 JSON、`job_id`。
2. `GET /api/jobs/<job_id>` 的最终快照（`state`、`error`、`result`）。
3. `logs/studio.log` 与 `logs/tela.log` 中对应时间段的完整内容（至少包含进入 `[生成开始]` 前后的 120 行）。
4. 第三节的版本输出、`ps -eo pid,args | grep '[t]ela serve'` 输出、`/api/health` 的 JSON。
5. 涉及 AdaLN / 画质 / 显存问题时，附成片文件或首帧截图，以及 `nvidia-smi` 结果。

## 十、本地已完成的静态检查（无需在云端重复）

本地没有 GPU，只做了以下非视频验证，云端重点按第五、六节做真实出片验收：

- `python -m py_compile`：`bootstrap.py`、`server.py`、`preflight.py`、`video_api.py`、`video_jobs.py`、`applog.py`、`inference_profiles.py`、`portal.py` 全部通过。
- `node --check 代码/studio.js` 通过。
- Python 模拟检查 72 项全部通过，覆盖：
  - `bootstrap.py` 默认 `TELA_VERSION=v0.5.25`、内置 SHA-256、备用包文件名识别（`tela-linux-x86_64-v0.5.25-cu134.tar.gz`）。
  - `patch_presets()` 在 v0.5.25 形态的 `default.txt` / `anyflow2-ref2va.txt` 上替换 checkpoint、保留注释、不改动 `anyflow2-t2va.txt`、重复执行幂等。
  - `read_inference_options()` 接受 `res_2s`、`vae_video_dec=fp16`（及 `int8` / `int8:bf16` / `int4`）、`step_cache=off/liteca/tea/taylor` 并拒绝非法值；base 档位拒绝 `lora_strength`。
  - `request_preset()` / `tela_model_args()`：Pika 多参考默认仍走 `default` preset（`step_cache` 不算采样覆盖）、AnyFlow preset、preset 请求不传常驻 LoRA/采样参数、功夫 V7 组合参数（全量主干 + 4 条 `:fold` LoRA + 25 步 Euler）、AnyFlow 覆盖采样时仍带默认 4 步 Euler。
  - `TelaProcessManager._start()` 启动命令在 `--listen 127.0.0.1:8765` 前带 `--allow-legacy-render`。
  - `free_vram()`：`/free` 成功时进程保留并置为 `parked`、`health()` 映射为 `idle` 且保留 `vram_budget`；`/free` 失败或无进程时回退卸载；重复释放幂等。
  - `run_render()`：显式 `step_cache` 时请求体追加 `step-cache=<模式>`；原版 H3 与社区档位留空默认追加 `step-cache=liteca`，文戏快速档留空不追加；显式 `off` 追加 `step-cache=off`；日志 `步缓存 <模式>` 与结果 `result.step_cache` 同步；多条音频 `refmod=` 与 `step-cache=` 可同时出现。
  - 推理方案元数据（`inference_profiles.py`）：`profile_metadata()` 与 `GET /api/inference-profiles` 返回别名、文戏快速/武戏分组、下拉文案、各方案默认采样与 `step_cache`（武戏 `liteca`、文戏 `off`）；`effective_step_cache()` 与 `inference_steps()` 按方案默认值工作，显式值优先。
  - 前端静态核对：`studio.js` 已改为读取 `/api/inference-profiles`（无硬编码方案默认表，保留首屏兜底），`index.html` 的步间缓存含「方案默认」与「关闭」。
- 本地安装包复核：`代码/resource/tela-linux-x86_64-v0.5.25-cu134.tar.gz` 为 501,399,596 字节，SHA-256 `62d5e86b78e9e5e2c40c1a6c0acdfcefac2e2d70e2834cec06b63f621abf3a59`。
- 未在本地执行：次元创作 `pnpm build:cli`、TypeScript 检查与前端测试（按仓库约定由用户侧执行，云端部署时请完成 `pnpm build:cli` 并核对 P2-1）。
