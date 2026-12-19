import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { Activity, CircleAlert, Copy, Cpu, HardDrive, LoaderCircle, MemoryStick, PowerOff, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { workbenchMessageOptions } from "@workbench/components/ui/sonner";
import { useCopyText } from "@workbench/hooks/use-copy-text";
import { formatStorageBytes } from "@workbench/lib/local-storage-utils";
import {
    fallbackH3StudioApiConfig,
    fetchH3StudioApiConfig,
    fetchH3StudioHealth,
    formatH3StudioApiConfig,
    freeH3StudioVram,
    H3_STUDIO_BROWSER_HINT,
    resolveH3StudioTarget,
    type H3StudioApiConfig,
    type H3StudioHealth,
} from "@workbench/services/h3-studio";
import { network } from "@workbench/services/network/runtime";
import { useConfigStore } from "@workbench/stores/use-config-store";
import { ChannelRemoveConfirmation } from "./channel-remove-confirmation";
import "./config-local-storage.css";

const stateLabels: Record<string, string> = {
    idle: "空闲（未加载模型）",
    starting: "启动中",
    loading: "加载模型中",
    ready: "就绪",
    generating: "生成中",
};

export function ConfigH3Studio({ signal }: { signal: AbortSignal }) {
    const copyText = useCopyText();
    const config = useConfigStore((state) => state.config);
    const browserMode = network.kind === "browser";
    const target = useMemo(() => resolveH3StudioTarget(config), [config]);
    const [health, setHealth] = useState<H3StudioHealth | null>(null);
    const [apiConfig, setApiConfig] = useState<H3StudioApiConfig | null>(null);
    const [apiFallback, setApiFallback] = useState(false);
    const [loading, setLoading] = useState(false);
    const [freeing, setFreeing] = useState(false);
    const [error, setError] = useState("");

    const refresh = useCallback(async () => {
        if (signal.aborted) return;
        setLoading(true);
        setError("");
        const [healthResult, apiResult] = await Promise.allSettled([fetchH3StudioHealth(target, signal), fetchH3StudioApiConfig(target, signal)]);
        if (signal.aborted) return;
        if (healthResult.status === "fulfilled") {
            setHealth(healthResult.value);
        } else {
            setHealth(null);
            setError(healthResult.reason instanceof Error ? healthResult.reason.message : "暂时无法读取 H3 Studio 状态。");
        }
        if (apiResult.status === "fulfilled") {
            setApiConfig(apiResult.value);
            setApiFallback(false);
        } else {
            setApiConfig(fallbackH3StudioApiConfig(target));
            setApiFallback(true);
        }
        setLoading(false);
    }, [signal, target]);

    useEffect(() => {
        if (browserMode) {
            setApiConfig(fallbackH3StudioApiConfig(target));
            setApiFallback(true);
            return;
        }
        void refresh();
    }, [browserMode, refresh, target]);

    async function releaseVram() {
        if (signal.aborted || freeing) return;
        setFreeing(true);
        try {
            await freeH3StudioVram(target, signal);
            if (signal.aborted) return;
            toast.success("已释放 H3 Studio 显存，模型进程已卸载。", workbenchMessageOptions.success);
            await refresh();
        } catch (reason) {
            if (!signal.aborted) toast.error(reason instanceof Error ? reason.message : "释放显存失败，请稍后重试。", workbenchMessageOptions.error);
        } finally {
            if (!signal.aborted) setFreeing(false);
        }
    }

    const effectiveApi = apiConfig ?? fallbackH3StudioApiConfig(target);
    const canCopy = Boolean(apiConfig?.key.trim());
    const stateText = health?.state ? stateLabels[health.state] ?? health.state : "未知";
    const releaseHint = !health ? "" : health.state === "idle" ? "当前未加载模型" : health.state === "ready" ? "释放后下次生成需要重新加载模型" : "模型加载或生成中，完成后可释放";
    const canRelease = health?.state === "ready" && !freeing && !loading;

    const vramTotal = health?.vram_total_mb;
    const vramFree = health?.vram_free_mb;
    const hasVram = typeof vramTotal === "number" && typeof vramFree === "number" && vramTotal > 0;
    const vramUsed = hasVram ? Math.max(0, vramTotal - vramFree) : 0;
    const vramPercent = hasVram ? (vramUsed / vramTotal) * 100 : 0;

    const memory = health?.memory;
    const hasMemory = Boolean(memory && memory.total_bytes > 0);
    const memoryUsed = hasMemory ? Math.min(memory!.used_bytes, memory!.total_bytes) : 0;
    const memoryPercent = hasMemory ? (memoryUsed / memory!.total_bytes) * 100 : 0;

    const preflight = health?.preflight;
    const preflightCounts = preflight?.counts;
    const preflightText = preflightCounts ? `通过 ${preflightCounts.ok ?? 0} · 警告 ${preflightCounts.warn ?? 0} · 错误 ${preflightCounts.error ?? 0}` : "—";
    const usableModes = preflight?.usable_modes?.length ? preflight.usable_modes.join(" / ") : "";

    return (
        <div className="storage-contents space-y-4" aria-busy={loading || freeing}>
            <section className="rounded-xl border border-(--channel-line) p-5 sm:p-6" aria-labelledby="h3-studio-status-title">
                <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                        <h3 id="h3-studio-status-title" className="m-0 flex items-center gap-2 text-sm font-semibold"><Activity aria-hidden className="size-4" />H3 Studio 状态</h3>
                        <p className="m-0 mt-1 text-xs text-(--storage-secondary)">本机 H3 Studio 地址：<code className="break-all">{target.root}</code></p>
                    </div>
                    {!browserMode && <div className="flex items-center gap-1">
                        <ChannelRemoveConfirmation question="释放 H3 显存？" description="会停止已加载的 Tela 推理进程，下次生成视频时需要重新加载模型。" onConfirm={releaseVram}>
                            <Button type="button" variant="ghost" disabled={!canRelease} title={releaseHint || undefined}><PowerOff aria-hidden className="size-3.5" />{freeing ? "释放中…" : "释放显存"}</Button>
                        </ChannelRemoveConfirmation>
                        <Button type="button" variant="ghost" disabled={loading} aria-busy={loading} onClick={() => void refresh()}>
                            {loading ? <LoaderCircle aria-hidden className="size-3.5 animate-spin" /> : <RefreshCw aria-hidden className="size-3.5" />}刷新状态
                        </Button>
                    </div>}
                </div>

                {browserMode ? (
                    <p role="status" className="m-0 mt-4 rounded-lg border border-(--channel-line) px-3 py-2 text-sm text-(--storage-secondary)">{H3_STUDIO_BROWSER_HINT}</p>
                ) : error ? (
                    <div role="alert" className="storage-usage-error mt-4 flex items-center gap-2 rounded-lg border px-3 py-2 text-sm"><CircleAlert aria-hidden className="size-4 shrink-0" />{error}</div>
                ) : !health ? (
                    <div role="status" className="flex min-h-24 items-center justify-center gap-2 text-sm text-(--storage-secondary)"><LoaderCircle aria-hidden className="size-4 animate-spin" />正在读取 H3 Studio 状态</div>
                ) : <>
                    <div className="mt-4 grid gap-3 md:grid-cols-3">
                        <ResourceCard
                            icon={<Cpu aria-hidden className="size-4" />}
                            title="显存"
                            summary={hasVram ? `${formatStorageBytes(vramUsed * 1024 * 1024)} / ${formatStorageBytes(vramTotal * 1024 * 1024)}` : "未获取到显存信息"}
                            percent={hasVram ? vramPercent : null}
                            detail={hasVram ? health.gpu || `剩余 ${formatStorageBytes(vramFree * 1024 * 1024)}` : health.vram_query_error || health.gpu || ""}
                        />
                        <ResourceCard
                            icon={<MemoryStick aria-hidden className="size-4" />}
                            title={memory?.scope === "cgroup" ? "容器内存" : "系统内存"}
                            summary={hasMemory ? `${formatStorageBytes(memoryUsed)} / ${formatStorageBytes(memory!.total_bytes)}` : "未获取到内存信息"}
                            percent={hasMemory ? memoryPercent : null}
                            detail={hasMemory ? `剩余 ${formatStorageBytes(Math.max(0, memory!.total_bytes - memoryUsed))}` : ""}
                        />
                        <ResourceCard
                            icon={<HardDrive aria-hidden className="size-4" />}
                            title="可用磁盘空间"
                            summary={typeof health.disk_free_gib === "number" ? formatStorageBytes(health.disk_free_gib * 1024 * 1024 * 1024) : "未获取到磁盘信息"}
                            detail={health.data_root ? `数据目录：${health.data_root}` : ""}
                        />
                    </div>
                    <dl className="m-0 mt-4 grid gap-x-6 gap-y-2 border-t border-(--channel-line) pt-4 text-sm sm:grid-cols-2">
                        <StatusItem label="推理服务">{stateText}{health.ready ? " · 可直接生成" : ""}</StatusItem>
                        <StatusItem label="显存预算">{health.vram_budget || `自动（默认 ${health.default_vram_budget || "auto"}）`}</StatusItem>
                        <StatusItem label="排队任务">{health.pending_jobs ?? 0}</StatusItem>
                        <StatusItem label="累计生成">{health.renders ?? 0}</StatusItem>
                        <StatusItem label="启动预检">{preflightText}</StatusItem>
                        {usableModes && <StatusItem label="可用模式">{usableModes}</StatusItem>}
                        {health.log_path && <StatusItem label="日志文件" wide>{health.log_path}</StatusItem>}
                    </dl>
                    {releaseHint && <p className="m-0 mt-3 text-xs text-(--storage-tertiary)">{releaseHint}</p>}
                </>}
            </section>

            <section className="rounded-xl border border-(--channel-line) p-5 sm:p-6" aria-labelledby="h3-studio-api-title">
                <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                        <h3 id="h3-studio-api-title" className="m-0 text-sm font-semibold">API 配置</h3>
                        <p className="m-0 mt-1 text-xs text-(--storage-secondary)">复制内容与 H3 Studio 页面「复制配置」格式一致，含密钥，请妥善保管。</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                        <Button type="button" variant="ghost" disabled={!canCopy} onClick={() => void copyText(formatH3StudioApiConfig(effectiveApi, false), "已复制 API 配置，含密钥请妥善保管", signal)}>
                            <Copy aria-hidden className="size-3.5" />复制 API 配置
                        </Button>
                        <Button type="button" variant="ghost" disabled={!canCopy || !effectiveApi.cookies.trim()} onClick={() => void copyText(formatH3StudioApiConfig(effectiveApi, true), "已复制含 Cookies 的 API 配置，请妥善保管", signal)}>
                            <Copy aria-hidden className="size-3.5" />复制含 Cookies
                        </Button>
                    </div>
                </div>
                {apiFallback && (
                    <p className="m-0 mt-3 rounded-lg border border-(--channel-line) px-3 py-2 text-xs text-(--storage-secondary)">
                        {browserMode ? "已按当前渠道配置生成 API 配置；Cookie 需要通过 H3 Studio 页面获取。" : "暂未连接到 H3 Studio，已使用渠道配置生成 API 配置；连接后刷新即可获取最新 Key 与 Cookies。"}
                    </p>
                )}
                <dl className="m-0 mt-4 grid gap-x-6 gap-y-3 text-sm">
                    <div className="min-w-0">
                        <dt className="text-xs text-(--storage-secondary)">API 地址</dt>
                        <dd className="m-0 mt-0.5"><code className="break-all">{effectiveApi.baseUrl}</code></dd>
                    </div>
                    <div className="min-w-0">
                        <dt className="text-xs text-(--storage-secondary)">Key</dt>
                        <dd className="m-0 mt-0.5">{effectiveApi.key ? `已获取（尾号 ${effectiveApi.key.slice(-4)}）` : "未获取"}</dd>
                    </div>
                    <div className="min-w-0">
                        <dt className="text-xs text-(--storage-secondary)">Cookies</dt>
                        <dd className="m-0 mt-0.5">{effectiveApi.cookies.trim() ? "已获取" : "无"}</dd>
                    </div>
                    <div className="min-w-0">
                        <dt className="text-xs text-(--storage-secondary)">模型 ID 列表</dt>
                        <dd className="m-0 mt-1 flex flex-wrap gap-1.5">
                            {effectiveApi.models.map((model) => <code key={model} className="rounded border border-(--channel-line) px-1.5 py-0.5 text-xs">{model}</code>)}
                        </dd>
                    </div>
                </dl>
            </section>
        </div>
    );
}

function ResourceCard({ icon, title, summary, percent, detail }: { icon: ReactNode; title: string; summary: string; percent?: number | null; detail?: string }) {
    return (
        <div className="min-w-0 rounded-lg border border-(--channel-line) p-3">
            <div className="flex items-center gap-1.5 text-xs text-(--storage-secondary)">{icon}{title}</div>
            <div className="mt-1.5 text-base font-semibold tracking-tight tabular-nums">{summary}</div>
            {typeof percent === "number" && (
                <div className="mt-2 flex items-center gap-2">
                    <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-(--channel-line)" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(percent)} aria-label={`${title}使用率`}>
                        <div className="h-full rounded-full bg-[light-dark(#1677ff,#3b82f6)]" style={{ width: `${Math.min(100, Math.max(0, percent))}%` }} />
                    </div>
                    <span className="shrink-0 text-xs text-(--storage-secondary) tabular-nums">{formatPercent(percent)}</span>
                </div>
            )}
            {detail && <div className="mt-2 truncate text-xs text-(--storage-tertiary)" title={detail}>{detail}</div>}
        </div>
    );
}

function StatusItem({ label, wide, children }: { label: string; wide?: boolean; children: ReactNode }) {
    return (
        <div className={`flex min-w-0 gap-2 ${wide ? "sm:col-span-2" : ""}`}>
            <dt className="shrink-0 text-(--storage-secondary)">{label}</dt>
            <dd className="m-0 min-w-0 break-words [overflow-wrap:anywhere]">{children}</dd>
        </div>
    );
}

function formatPercent(percent: number) {
    if (percent > 0 && percent < 1) return "< 1%";
    return `${Math.round(percent)}%`;
}
