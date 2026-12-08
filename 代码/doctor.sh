#!/usr/bin/env bash
# 次元创作 / H3 Studio 启动环境自检。
# 默认检查整套环境；--check-canvas 只检查次元创作的运行前置条件。
set -uo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STUDIO_DIR="${STUDIO_DIR:-$SCRIPT_DIR}"
CANVAS_DIR="${CANVAS_DIR:-$STUDIO_DIR/infinite-canvas}"

# 数据目录优先使用显式配置，其次按 DSW / 仙宫云的默认位置查找。
DATA_ROOT="${TELA_DATA_ROOT:-}"
if [ -z "$DATA_ROOT" ]; then
    for candidate in /tmp/tela-h3-runtime /root/tela-h3/runtime; do
        if [ -d "$candidate" ]; then
            DATA_ROOT="$candidate"
            break
        fi
    done
fi
DATA_ROOT="${DATA_ROOT:-$STUDIO_DIR}"

MODE="full"
case "${1:-}" in
    --check-canvas)
        MODE="canvas"
        ;;
    --help|-h)
        cat <<'EOF'
用法：bash doctor.sh [--check-canvas]

  不带参数        检查系统、Tela、GPU、磁盘、端口和次元创作环境
  --check-canvas  只检查 Node、pnpm、依赖与 CLI 构建产物，供启动脚本使用
EOF
        exit 0
        ;;
    "")
        ;;
    *)
        echo "未知参数：$1（使用 --help 查看用法）" >&2
        exit 2
        ;;
esac

PASS=0
WARN=0
FAIL=0

section() {
    if [ "$MODE" = "full" ]; then
        printf '\n%s\n' "$*"
    fi
}

ok() {
    printf '  [通过] %s\n' "$*"
    PASS=$((PASS + 1))
}

warn() {
    printf '  [警告] %s\n' "$*"
    WARN=$((WARN + 1))
}

fail() {
    printf '  [失败] %s\n' "$*"
    FAIL=$((FAIL + 1))
}

# 用 sort -V 判断版本号是否达到最低要求。
version_ge() {
    local current="$1"
    local required="$2"
    [ "$(printf '%s\n%s\n' "$current" "$required" | sort -V | head -n 1)" = "$required" ]
}

if [ "$MODE" = "full" ]; then
    section "系统"
    arch="$(uname -m)"
    case "$arch" in
        x86_64|amd64)
            ok "架构 $arch"
            ;;
        *)
            fail "需要 x86_64，当前是 $arch"
            ;;
    esac

    if command -v ldd >/dev/null 2>&1; then
        glibc_version="$(ldd --version 2>/dev/null | head -n 1 | awk '{print $NF}')"
        if version_ge "$glibc_version" "2.35"; then
            ok "glibc $glibc_version"
        else
            fail "glibc $glibc_version，Tela 需要 2.35 或更新版本"
        fi
    else
        warn "无法检测 glibc 版本"
    fi

    if command -v python3 >/dev/null 2>&1; then
        python_version="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || true)"
        if version_ge "$python_version" "3.10"; then
            ok "Python $python_version"
        else
            fail "Python $python_version，需要 3.10 或更新版本"
        fi
    else
        fail "未找到 python3"
    fi

    section "推理环境"
    tela_bin="${TELA_BIN:-}"
    if [ -z "$tela_bin" ] && [ -d "$DATA_ROOT/software" ]; then
        tela_bin="$(find "$DATA_ROOT/software" -maxdepth 3 -type f -name tela 2>/dev/null | head -n 1)"
    fi
    if [ -n "$tela_bin" ] && [ -x "$tela_bin" ]; then
        ok "Tela $tela_bin"
    else
        warn "未找到 Tela 可执行文件；首次启动会自动安装"
    fi

    ffmpeg_bin="${TELA_FFMPEG:-}"
    if [ -z "$ffmpeg_bin" ]; then
        ffmpeg_bin="$(command -v ffmpeg 2>/dev/null || true)"
    fi
    if [ -n "$ffmpeg_bin" ] && [ -x "$ffmpeg_bin" ]; then
        ok "FFmpeg $ffmpeg_bin"
    else
        warn "未找到 FFmpeg；可设置 TELA_FFMPEG 指向系统程序"
    fi

    if command -v nvidia-smi >/dev/null 2>&1; then
        gpu_name="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n 1 || true)"
        if [ -n "$gpu_name" ]; then
            ok "GPU $gpu_name"
        else
            warn "nvidia-smi 存在，但读取不到 GPU"
        fi
    else
        warn "未检测到 NVIDIA GPU；CPU 实例无法生成视频"
    fi

    probe_dir="$DATA_ROOT"
    [ -d "$probe_dir" ] || probe_dir="$STUDIO_DIR"
    avail_kb="$(df -Pk "$probe_dir" 2>/dev/null | awk 'NR == 2 {print $4}')"
    if [ -n "$avail_kb" ]; then
        avail_gb=$((avail_kb / 1024 / 1024))
        if [ "$avail_gb" -ge 90 ]; then
            ok "可用空间 ${avail_gb} GiB"
        elif [ "$avail_gb" -ge 20 ]; then
            warn "可用空间 ${avail_gb} GiB；首次安装模型需要 90 GiB"
        else
            fail "可用空间仅 ${avail_gb} GiB"
        fi
    fi

    if command -v curl >/dev/null 2>&1; then
        if curl -fsS --max-time 3 http://127.0.0.1:7860/api/health >/dev/null 2>&1; then
            ok "H3 Studio 7860 健康"
        else
            warn "H3 Studio 7860 尚未响应；启动后再检查"
        fi
    else
        warn "未找到 curl，跳过 H3 健康检查"
    fi
fi

section "次元创作"
if command -v node >/dev/null 2>&1; then
    node_version="$(node -v 2>/dev/null || true)"
    node_major="${node_version#v}"
    node_major="${node_major%%.*}"
    case "$node_major" in
        ""|*[!0-9]*)
            fail "无法识别 Node 版本：$node_version"
            ;;
        *)
            if [ "$node_major" -ge 22 ]; then
                ok "Node $node_version"
            else
                fail "Node $node_version，需要 22 或更新版本"
            fi
            ;;
    esac
else
    fail "未找到 node；次元创作需要 Node 22 或更新版本"
fi

if command -v pnpm >/dev/null 2>&1; then
    pnpm_version="$(pnpm -v 2>/dev/null || true)"
    if [ -n "$pnpm_version" ] && [ "$pnpm_version" = "12.6.0" ]; then
        ok "pnpm $pnpm_version"
    elif [ -n "$pnpm_version" ]; then
        warn "pnpm $pnpm_version；项目使用 12.6.0，仅构建时需要"
    else
        warn "pnpm 已安装，但读取不到版本"
    fi
else
    warn "未找到 pnpm；运行不需要，构建时需要"
fi

if [ -f "$CANVAS_DIR/apps/cli/dist/index.js" ]; then
    ok "CLI 构建产物存在"
else
    fail "缺少 apps/cli/dist/index.js，请先执行 pnpm build:cli"
fi

if [ -d "$CANVAS_DIR/node_modules" ]; then
    ok "Node 依赖目录存在"
else
    fail "缺少 node_modules，请先执行 pnpm install"
fi

if [ "$MODE" = "full" ]; then
    if command -v curl >/dev/null 2>&1; then
        if curl -fsS --max-time 3 http://127.0.0.1:7861/ >/dev/null 2>&1; then
            ok "次元创作 7861 健康"
        else
            warn "次元创作 7861 尚未响应；启动后再检查"
        fi
    fi
fi

printf '\n通过 %d 项，警告 %d 项，失败 %d 项\n' "$PASS" "$WARN" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
    if [ "$MODE" = "canvas" ]; then
        printf '次元创作运行环境不完整。\n'
    else
        printf '存在未满足的依赖，请按提示处理。\n'
    fi
    exit 1
fi

printf '环境检查通过。\n'
exit 0
