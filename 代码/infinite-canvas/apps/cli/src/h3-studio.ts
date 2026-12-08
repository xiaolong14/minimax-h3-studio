import { spawn, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** H3 Studio 页面服务默认端口，与工作台预置渠道地址保持一致。 */
const H3_DEFAULT_PORT = 7860;
/** 预置渠道使用的固定 Key，启动时通过环境变量同步给 H3 Studio。 */
const H3_DEFAULT_API_KEY = "sky-defaultjshdakl23456";

export type H3StudioHandle = {
    url: string;
    reused: boolean;
    stop: () => Promise<void>;
};

/**
 * 定位 H3 Studio 的 server.py：优先使用环境变量，其次按开发目录和 CLI 包位置推断。
 */
function resolveServerScript(): string | null {
    const configured = process.env.H3_STUDIO_SERVER;
    if (configured) return existsSync(configured) ? path.resolve(configured) : null;

    const candidates = [
        path.resolve(process.cwd(), "..", "server.py"),
        path.resolve(process.cwd(), "server.py"),
        // src/h3-studio.ts 与 dist/index.js 都位于 apps/cli/<dir>，向上四级即“代码”目录。
        fileURLToPath(new URL("../../../../server.py", import.meta.url)),
    ];
    return candidates.find((candidate) => existsSync(candidate)) ?? null;
}

/**
 * 定位 bootstrap.py：正常部署应走它，由它安装 Tela、设置 TELA_BIN、模型目录和 PATH。
 */
function resolveBootstrapScript(server: string | null): string | null {
    const configured = process.env.H3_STUDIO_BOOTSTRAP;
    if (configured) return existsSync(configured) ? path.resolve(configured) : null;

    const candidates = [
        server ? path.join(path.dirname(server), "bootstrap.py") : null,
        path.resolve(process.cwd(), "..", "bootstrap.py"),
        path.resolve(process.cwd(), "bootstrap.py"),
        fileURLToPath(new URL("../../../../bootstrap.py", import.meta.url)),
    ].filter((candidate): candidate is string => Boolean(candidate));
    return candidates.find((candidate) => existsSync(candidate)) ?? null;
}

/** 探测 H3 Studio 是否已经在运行。 */
async function probeHealth(url: string, timeout = 800): Promise<boolean> {
    try {
        const response = await fetch(`${url}/api/health`, { signal: AbortSignal.timeout(timeout) });
        return response.ok;
    } catch {
        return false;
    }
}

/** 简单等待，避免轮询阻塞事件循环。 */
function wait(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * 启动本地 H3 Studio Python 服务；已在运行时直接复用，不重复拉起。
 * 返回的 stop 负责在次元创作退出时关闭子进程。
 */
export async function startH3Studio({ dataDirectory }: { dataDirectory: string }): Promise<H3StudioHandle | null> {
    if (process.env.H3_STUDIO_AUTOSTART === "0") return null;

    const port = Number(process.env.H3_STUDIO_PORT || H3_DEFAULT_PORT);
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
        console.warn(`[H3 Studio] 端口配置无效：${process.env.H3_STUDIO_PORT}`);
        return null;
    }
    const baseUrl = `http://127.0.0.1:${port}`;
    if (await probeHealth(baseUrl)) {
        console.log(`[H3 Studio] 检测到本地服务已在运行：${baseUrl}`);
        return { url: baseUrl, reused: true, stop: async () => undefined };
    }

    const server = resolveServerScript();
    const bootstrap = resolveBootstrapScript(server);
    // Linux 服务器必须走 bootstrap.py，由它设置 TELA_BIN、TELA_MODELS、TELA_UI_DATA 和 PATH。
    // Windows 本地开发保留直接跑 server.py 的旧路径，避免下载 Linux 版 Tela。
    const useBootstrap = bootstrap !== null && (process.platform !== "win32" || Boolean(process.env.H3_STUDIO_BOOTSTRAP));
    if (process.platform !== "win32" && !bootstrap) {
        console.warn("[H3 Studio] 未找到 bootstrap.py，直接启动 server.py 可能缺少 TELA_BIN 和 PATH；建议设置 H3_STUDIO_BOOTSTRAP。");
    }
    const script = useBootstrap ? bootstrap : server;
    if (!script) {
        console.warn("[H3 Studio] 未找到 bootstrap.py 或 server.py，跳过自动启动；可用 H3_STUDIO_BOOTSTRAP 指定路径。");
        return null;
    }

    const python = process.env.H3_STUDIO_PYTHON || (process.platform === "win32" ? "python" : "python3");
    const dataRoot = process.env.TELA_DATA_ROOT?.trim() || (process.platform === "win32" ? undefined : "/tmp/tela-h3-runtime");
    const env: NodeJS.ProcessEnv = {
        ...process.env,
        // Linux 上跟随 start.sh 的默认值；Windows 本地只监听回环地址。
        TELA_UI_HOST: process.env.TELA_UI_HOST || (process.platform === "win32" ? "127.0.0.1" : "0.0.0.0"),
        TELA_UI_PORT: String(port),
        TELA_VIDEO_API_KEY: process.env.TELA_VIDEO_API_KEY || H3_DEFAULT_API_KEY,
        PYTHONUNBUFFERED: "1",
    };

    if (dataRoot) {
        env.TELA_DATA_ROOT = dataRoot;
    }
    if (!useBootstrap && !process.env.TELA_UI_DATA) {
        // 没有 bootstrap 时至少让页面数据目录与数据根一致；Windows 无数据根则沿用旧目录。
        env.TELA_UI_DATA = dataRoot || path.join(dataDirectory, "h3-studio");
    }

    const child: ChildProcess = spawn(python, [script], {
        cwd: path.dirname(script),
        env,
        stdio: ["ignore", "inherit", "inherit"],
        windowsHide: true,
    });

    let exited = false;
    child.once("exit", (code, signal) => {
        exited = true;
        if (code && code !== 0) {
            console.warn(`[H3 Studio] 进程退出：code=${code} signal=${signal ?? "-"}`);
        }
    });
    child.once("error", (error) => {
        exited = true;
        console.warn(`[H3 Studio] 无法启动 ${python}：${error.message}。可用 H3_STUDIO_PYTHON 指定解释器。`);
    });

    console.log(`[H3 Studio] 正在启动本地服务：${baseUrl}（${useBootstrap ? "bootstrap.py" : "server.py"}）`);
    if (dataRoot) console.log(`[H3 Studio] 数据根目录：${dataRoot}`);
    // 后台等待就绪，只用于日志提示，不阻塞画布启动。
    void (async () => {
        for (let attempt = 0; attempt < 120; attempt++) {
            if (exited) return;
            if (await probeHealth(baseUrl)) {
                console.log(`[H3 Studio] 服务已就绪：${baseUrl}`);
                return;
            }
            await wait(500);
        }
        console.warn("[H3 Studio] 服务在 60 秒内未就绪；首次启动可能在下载模型，请查看上方 H3 日志。");
    })();

    let stopped = false;
    const stop = async () => {
        if (stopped || exited) return;
        stopped = true;
        child.kill("SIGTERM");
        for (let attempt = 0; attempt < 12; attempt++) {
            if (exited) return;
            await wait(250);
        }
        if (!exited) child.kill("SIGKILL");
    };

    // 进程被强制结束时兜底清理，避免留下 Python 子进程。
    process.once("exit", () => {
        if (!exited) child.kill();
    });

    return { url: baseUrl, reused: false, stop };
}
