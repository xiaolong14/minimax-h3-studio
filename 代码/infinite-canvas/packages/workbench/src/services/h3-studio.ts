import { H3_VIDEO_MODES, H3_VIDEO_SCRIPT_ID } from "@infinite-canvas/shared/model-execution";
import { H3_STUDIO_API_KEY, H3_STUDIO_BASE_URL, type AiConfig } from "@workbench/stores/use-config-store";
import { network } from "./network/runtime";

export type H3StudioHealth = {
    ok: boolean;
    ready?: boolean;
    state?: string;
    renders?: number;
    vram_budget?: string | null;
    default_vram_budget?: string;
    gpu?: string;
    vram_total_mb?: number;
    vram_free_mb?: number;
    vram_query_error?: string;
    data_root?: string;
    memory?: { used_bytes: number; total_bytes: number; scope: "cgroup" | "system" } | null;
    pending_jobs?: number;
    disk_free_gib?: number | null;
    preflight?: { counts?: { error?: number; warn?: number; ok?: number }; usable_modes?: string[]; render_ready?: boolean };
    log_path?: string;
};

export type H3StudioApiConfig = {
    baseUrl: string;
    key: string;
    cookies: string;
    models: string[];
};

export type H3StudioTarget = {
    root: string;
    baseUrl: string;
    fallbackKey: string;
    fallbackModels: string[];
};

export const H3_STUDIO_BROWSER_HINT = "纯 Web 版受浏览器跨域限制，无法读取 H3 Studio 运行状态或释放显存，请使用本地工作台（CLI / 桌面版）。";

/** 根据渠道配置定位本机 H3 Studio 服务；未配置时回退到预置的本地地址。 */
export function resolveH3StudioTarget(config: AiConfig): H3StudioTarget {
    const normalizedDefault = H3_STUDIO_BASE_URL.replace(/\/+$/, "");
    const channel = config.channels.find((item) => item.baseUrl.trim().replace(/\/+$/, "") === normalizedDefault)
        ?? config.channels.find((item) => item.groups.some((group) => group.models.some((model) => model.scriptId === H3_VIDEO_SCRIPT_ID)));
    const baseUrl = (channel?.baseUrl || H3_STUDIO_BASE_URL).trim().replace(/\/+$/, "");
    const root = baseUrl.replace(/\/v1$/i, "");
    const group = channel?.groups[0];
    const fallbackKey = group?.apiKey || (baseUrl === normalizedDefault ? H3_STUDIO_API_KEY : "");
    const channelModels = channel
        ? channel.groups.flatMap((item) => item.models.filter((model) => model.capability === "video" && model.scriptId === H3_VIDEO_SCRIPT_ID).map((model) => model.name))
        : [];
    const fallbackModels = channelModels.length ? Array.from(new Set(channelModels)) : Object.keys(H3_VIDEO_MODES);
    return { root, baseUrl: `${root}/v1`, fallbackKey, fallbackModels };
}

async function requestStudio<T>(target: H3StudioTarget, path: string, init?: RequestInit): Promise<T> {
    if (network.kind === "browser") throw new Error(H3_STUDIO_BROWSER_HINT);
    let response: Response;
    try {
        response = await fetch(network.url(`${target.root}${path}`), init);
    } catch {
        throw new Error("无法连接 H3 Studio，请确认服务已启动后重试。");
    }
    if (!response.ok) {
        if (response.status === 409) throw new Error("正在加载模型或生成视频，任务完成后可释放显存。");
        const body = await response.json().catch(() => null) as { error?: unknown } | null;
        const raw = body?.error;
        const generic = Boolean(raw && typeof raw === "object" && "code" in raw && raw.code === "NETWORK_REQUEST_FAILED");
        const message = typeof raw === "string"
            ? raw
            : raw && typeof raw === "object" && "message" in raw && !generic && typeof raw.message === "string" ? raw.message : "";
        throw new Error(message || `H3 Studio 请求失败（HTTP ${response.status}）。`);
    }
    return await response.json() as T;
}

export function fetchH3StudioHealth(target: H3StudioTarget, signal?: AbortSignal) {
    return requestStudio<H3StudioHealth>(target, "/api/health", { signal });
}

export async function fetchH3StudioApiConfig(target: H3StudioTarget, signal?: AbortSignal): Promise<H3StudioApiConfig> {
    const config = await requestStudio<{ models?: string[]; key?: string; cookies?: string }>(target, "/api/video-config", { signal });
    return {
        baseUrl: target.baseUrl,
        key: config.key || target.fallbackKey,
        cookies: config.cookies || "",
        models: config.models?.length ? config.models : target.fallbackModels,
    };
}

export function freeH3StudioVram(target: H3StudioTarget, signal?: AbortSignal) {
    return requestStudio<H3StudioHealth>(target, "/api/free", { method: "POST", signal });
}

/** 与 H3 Studio 页面「复制配置」保持相同文本格式。 */
export function formatH3StudioApiConfig(config: H3StudioApiConfig, includeCookies: boolean) {
    const lines = [`API地址：${config.baseUrl}`, `key：${config.key.trim()}`];
    if (includeCookies) lines.push(`cookies：${config.cookies.trim()}`);
    return [...lines, "", "模型ID列表", ...config.models].join("\n");
}

export function fallbackH3StudioApiConfig(target: H3StudioTarget): H3StudioApiConfig {
    return { baseUrl: target.baseUrl, key: target.fallbackKey, cookies: "", models: target.fallbackModels };
}
