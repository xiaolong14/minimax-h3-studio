import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { Input } from "@infinite-canvas/plugin-sdk/ui/input";
import { saveAs } from "file-saver";
import { ChevronLeft, ChevronRight, CircleAlert, Download, Eye, FileJson, Film, Image as ImageIcon, LoaderCircle, Music, Play, X } from "lucide-react";
import mime from "mime";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import type { StorageReference } from "@infinite-canvas/shared/resource-references";
import type { StorageCategoryUsage, StorageEntry } from "@infinite-canvas/shared/storage-inspection";
import { workbenchMessageOptions } from "@workbench/components/ui/sonner";
import { formatStorageBytes } from "@workbench/lib/local-storage-utils";
import { storageInspection } from "@workbench/services/storage-inspection/runtime";

const PAGE_SIZE = 10;
const referenceKindLabels: Record<StorageReference["kind"], string> = {
    project: "画布项目",
    work: "独立作品",
    chat: "助手消息",
    asset: "资产",
    "image-record": "生图记录",
    "video-record": "视频记录",
    "audio-record": "音频记录",
    "plugin-data": "插件数据",
};

type Inspector = {
    mode: "entry" | "references";
    entry: StorageEntry;
    loading: boolean;
    error?: string;
    url?: string;
    mediaKind?: "image" | "video" | "audio";
    text?: string;
    references?: StorageReference[];
};

export function StorageContents({ category, signal, revision, onClose }: { category: StorageCategoryUsage; signal: AbortSignal; revision: number; onClose: () => void }) {
    const [entries, setEntries] = useState<StorageEntry[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const [retry, setRetry] = useState(0);
    const [query, setQuery] = useState("");
    const [page, setPage] = useState(1);
    const [thumbs, setThumbs] = useState<Record<string, string>>({});
    const [inspector, setInspector] = useState<Inspector | null>(null);
    const [downloadingKey, setDownloadingKey] = useState("");
    const previewUrl = useRef("");
    const entryToken = useRef(0);
    const referenceToken = useRef(0);
    const supportsReferences = category.id === "images" || category.id === "media";

    useEffect(() => {
        if (signal.aborted) return;
        let active = true;
        setLoading(true);
        setError("");
        storageInspection.entries(category.id).then((list) => {
            if (!active || signal.aborted) return;
            setEntries([...list].sort((a, b) => a.name.localeCompare(b.name)));
            setLoading(false);
        }).catch((reason) => {
            console.error("读取存储分类内容失败", reason);
            if (!active || signal.aborted) return;
            setEntries([]);
            setError("该分类暂时无法浏览，请稍后重试。");
            setLoading(false);
        });
        return () => { active = false; };
    }, [category.id, signal, revision, retry]);

    useEffect(() => {
        entryToken.current += 1;
        referenceToken.current += 1;
        if (previewUrl.current) {
            URL.revokeObjectURL(previewUrl.current);
            previewUrl.current = "";
        }
        setInspector(null);
    }, [category.id, revision]);

    useEffect(() => () => {
        entryToken.current += 1;
        referenceToken.current += 1;
        if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
    }, []);

    const normalizedQuery = query.trim().toLowerCase();
    const filtered = useMemo(() => entries.filter((entry) => !normalizedQuery || `${entry.name} ${entry.key} ${entry.mimeType ?? ""}`.toLowerCase().includes(normalizedQuery)), [entries, normalizedQuery]);
    const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    const currentPage = Math.min(page, pageCount);
    const pageEntries = useMemo(() => filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE), [filtered, currentPage]);

    useEffect(() => {
        setThumbs({});
        if (category.kind === "records" || signal.aborted) return;
        let active = true;
        const urls: string[] = [];
        const next: Record<string, string> = {};
        void Promise.all(pageEntries.map(async (entry) => {
            try {
                const blob = await storageInspection.preview(entry.key);
                if (!blob || !active || signal.aborted) return;
                const url = URL.createObjectURL(blob);
                urls.push(url);
                next[entry.key] = url;
            } catch (reason) {
                console.error("读取已有缩略图失败", reason);
            }
        })).then(() => {
            if (active && !signal.aborted) setThumbs(next);
        });
        return () => {
            active = false;
            for (const url of urls) URL.revokeObjectURL(url);
        };
    }, [pageEntries, category.kind, signal]);

    function dropPreviewUrl() {
        if (!previewUrl.current) return;
        URL.revokeObjectURL(previewUrl.current);
        previewUrl.current = "";
    }

    function closeInspector() {
        entryToken.current += 1;
        referenceToken.current += 1;
        dropPreviewUrl();
        setInspector(null);
    }

    async function viewEntry(entry: StorageEntry) {
        if (signal.aborted) return;
        const token = ++entryToken.current;
        referenceToken.current += 1;
        dropPreviewUrl();
        setInspector({ mode: "entry", entry, loading: true });
        try {
            if (category.id === "previews") {
                const blob = await storageInspection.preview(entry.key);
                if (!blob) throw new Error("missing preview");
                if (token !== entryToken.current || signal.aborted) return;
                const url = URL.createObjectURL(blob);
                previewUrl.current = url;
                setInspector({ mode: "entry", entry, loading: false, url, mediaKind: "image" });
            } else if (category.kind === "images" || category.kind === "media") {
                const value = await storageInspection.read(category.id, entry.key);
                if (!(value instanceof Blob)) throw new Error("invalid file");
                if (token !== entryToken.current || signal.aborted) return;
                const url = URL.createObjectURL(value);
                previewUrl.current = url;
                const type = value.type || entry.mimeType || "";
                const mediaKind = category.kind === "images" ? "image" : type.startsWith("audio/") ? "audio" : "video";
                setInspector({ mode: "entry", entry, loading: false, url, mediaKind });
            } else {
                const value = await storageInspection.read(category.id, entry.key);
                if (token !== entryToken.current || signal.aborted) return;
                const text = value === undefined ? "（空）" : typeof value === "string" ? value : JSON.stringify(value, null, 2) ?? String(value);
                setInspector({ mode: "entry", entry, loading: false, text });
            }
        } catch (reason) {
            console.error("读取存储内容失败", reason);
            if (token !== entryToken.current || signal.aborted) return;
            setInspector({ mode: "entry", entry, loading: false, error: "内容读取失败，文件可能已被清理。" });
        }
    }

    async function viewReferences(entry: StorageEntry) {
        if (signal.aborted || !supportsReferences) return;
        const token = ++referenceToken.current;
        entryToken.current += 1;
        dropPreviewUrl();
        setInspector({ mode: "references", entry, loading: true });
        try {
            const references = await storageInspection.references({ collection: category.id as "images" | "media", key: entry.key }, signal);
            if (token !== referenceToken.current || signal.aborted) return;
            setInspector({ mode: "references", entry, loading: false, references });
        } catch (reason) {
            console.error("读取文件使用位置失败", reason);
            if (token !== referenceToken.current || signal.aborted) return;
            setInspector({ mode: "references", entry, loading: false, error: "使用位置读取失败，相关记录可能已损坏。" });
        }
    }

    async function downloadEntry(entry: StorageEntry) {
        if (signal.aborted || downloadingKey) return;
        setDownloadingKey(entry.key);
        try {
            const blob = category.id === "previews" ? await storageInspection.preview(entry.key) : await storageInspection.read(category.id, entry.key);
            if (!(blob instanceof Blob)) throw new Error("invalid file");
            if (signal.aborted) return;
            saveAs(blob, storageFileName(entry, blob.type));
        } catch (reason) {
            console.error("下载存储文件失败", reason);
            if (!signal.aborted) toast.error("文件暂时无法下载，请稍后重试。", workbenchMessageOptions.error);
        } finally {
            if (!signal.aborted) setDownloadingKey("");
        }
    }

    return (
        <section className="storage-contents rounded-xl border border-(--storage-line) p-5 sm:p-6" aria-label={`${category.label}内容`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <h3 className="m-0 text-sm font-semibold">{category.label}</h3>
                    <p className="m-0 mt-1 text-xs text-(--storage-secondary)">
                        {category.kind === "records" ? "浏览已保存的记录，查看内容。" : "列表只使用已有缩略图，按需查看、播放或下载原文件。"}
                    </p>
                </div>
                <Button type="button" variant="ghost" onClick={onClose}><X aria-hidden className="size-3.5" />关闭</Button>
            </div>

            {error ? (
                <div role="alert" className="storage-usage-error mt-4 flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
                    <CircleAlert aria-hidden className="size-4 shrink-0" />{error}
                    <Button type="button" variant="ghost" size="xs" className="ml-auto" onClick={() => setRetry((value) => value + 1)}>重试</Button>
                </div>
            ) : loading ? (
                <div role="status" className="flex min-h-24 items-center justify-center gap-2 text-sm text-(--storage-secondary)"><LoaderCircle aria-hidden className="size-4 animate-spin" />正在读取内容</div>
            ) : <>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                    <Input type="search" className="h-8 max-w-xs" placeholder="搜索名称或标识" aria-label={`搜索${category.label}`} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} />
                    <span className="text-xs text-(--storage-secondary)">{normalizedQuery ? `筛选出 ${filtered.length} / ${entries.length} 项` : `共 ${entries.length} 项`}</span>
                </div>
                {pageEntries.length ? (
                    <div className="mt-3">
                        {pageEntries.map((entry) => {
                            const audio = (entry.mimeType ?? "").startsWith("audio/");
                            return (
                                <div key={entry.key} className="flex items-center gap-3 border-t border-(--storage-line) py-2 first:border-t-0">
                                    <div className="grid size-10 shrink-0 place-items-center overflow-hidden rounded border border-(--storage-line) bg-(--storage-track) text-(--storage-tertiary)">
                                        {thumbs[entry.key] ? <img src={thumbs[entry.key]} alt="" className="size-full object-cover" loading="lazy" /> : category.kind === "records" ? <FileJson aria-hidden className="size-4" /> : category.id === "media" ? (audio ? <Music aria-hidden className="size-4" /> : <Film aria-hidden className="size-4" />) : <ImageIcon aria-hidden className="size-4" />}
                                    </div>
                                    <div className="min-w-0 flex-1">
                                        <div className="truncate text-sm" title={entry.name}>{entry.name}</div>
                                        <div className="mt-0.5 flex flex-wrap gap-x-2 text-xs text-(--storage-secondary)">
                                            <span className="tabular-nums">{formatStorageBytes(entry.bytes)}</span>
                                            {entry.mimeType && <span>{entry.mimeType}</span>}
                                            {entry.key !== entry.name && <span className="min-w-0 truncate" title={entry.key}>{entry.key}</span>}
                                        </div>
                                    </div>
                                    <div className="flex shrink-0 items-center gap-0.5">
                                        <Button type="button" variant="ghost" size="xs" onClick={() => void viewEntry(entry)}>
                                            {category.id === "media" ? <Play aria-hidden className="size-3.5" /> : <Eye aria-hidden className="size-3.5" />}
                                            {category.id === "media" ? "播放" : "查看"}
                                        </Button>
                                        {supportsReferences && <Button type="button" variant="ghost" size="xs" onClick={() => void viewReferences(entry)}>使用位置</Button>}
                                        {category.kind !== "records" && (
                                            <Button type="button" variant="ghost" size="xs" disabled={downloadingKey === entry.key} aria-label={`下载 ${entry.name}`} title="下载原文件" onClick={() => void downloadEntry(entry)}>
                                                {downloadingKey === entry.key ? <LoaderCircle aria-hidden className="size-3.5 animate-spin" /> : <Download aria-hidden className="size-3.5" />}
                                            </Button>
                                        )}
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                ) : <p className="m-0 mt-4 text-sm text-(--storage-secondary)">{entries.length ? "没有匹配的内容。" : "该分类暂无内容。"}</p>}

                {pageCount > 1 && (
                    <div className="mt-3 flex items-center justify-end gap-2 text-xs text-(--storage-secondary)">
                        <Button type="button" variant="ghost" size="xs" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}><ChevronLeft aria-hidden className="size-3.5" />上一页</Button>
                        <span className="tabular-nums">第 {currentPage} / {pageCount} 页</span>
                        <Button type="button" variant="ghost" size="xs" disabled={currentPage >= pageCount} onClick={() => setPage(currentPage + 1)}>下一页<ChevronRight aria-hidden className="size-3.5" /></Button>
                    </div>
                )}

                {inspector && (
                    <div className="mt-4 rounded-lg border border-(--storage-line) p-3">
                        <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                                <div className="truncate text-sm font-medium" title={inspector.entry.key}>{inspector.entry.name}</div>
                                <div className="mt-0.5 text-xs text-(--storage-secondary)">
                                    {inspector.mode === "references" ? "使用位置" : formatStorageBytes(inspector.entry.bytes)}
                                    {inspector.mode === "entry" && inspector.entry.mimeType ? ` · ${inspector.entry.mimeType}` : ""}
                                </div>
                            </div>
                            <Button type="button" variant="ghost" size="xs" aria-label="关闭内容面板" onClick={closeInspector}><X aria-hidden className="size-3.5" /></Button>
                        </div>
                        {inspector.mode === "references" ? (
                            inspector.loading ? (
                                <div role="status" className="mt-2 flex items-center gap-2 text-xs text-(--storage-secondary)"><LoaderCircle aria-hidden className="size-3.5 animate-spin" />正在读取使用位置</div>
                            ) : inspector.error ? (
                                <p className="m-0 mt-2 text-xs text-(--workbench-message-error)">{inspector.error}</p>
                            ) : inspector.references?.length ? (
                                <ul className="m-0 mt-2 list-none space-y-1.5 p-0 text-sm">
                                    {inspector.references.map((reference, index) => (
                                        <li key={`${reference.kind}-${reference.id}-${index}`} className="flex flex-wrap gap-x-2">
                                            <span className="text-(--storage-secondary)">{referenceKindLabels[reference.kind] ?? reference.kind}</span>
                                            <span className="min-w-0 break-all">{reference.title || reference.id}</span>
                                            {reference.title && <span className="text-xs text-(--storage-tertiary)">{reference.id}</span>}
                                        </li>
                                    ))}
                                </ul>
                            ) : <p className="m-0 mt-2 text-sm text-(--storage-secondary)">没有被画布、资产、生成记录、聊天或插件引用，可通过「清理未使用文件」释放。</p>
                        ) : inspector.loading ? (
                            <div role="status" className="mt-2 flex items-center gap-2 text-xs text-(--storage-secondary)"><LoaderCircle aria-hidden className="size-3.5 animate-spin" />正在读取内容</div>
                        ) : inspector.error ? (
                            <p className="m-0 mt-2 text-xs text-(--workbench-message-error)">{inspector.error}</p>
                        ) : inspector.url ? (
                            <div className="mt-2 flex justify-center rounded bg-(--storage-track) p-2">
                                {inspector.mediaKind === "image" ? <img src={inspector.url} alt={inspector.entry.name} className="max-h-80 max-w-full rounded object-contain" />
                                    : inspector.mediaKind === "audio" ? <audio controls src={inspector.url} className="w-full" />
                                        : <video controls playsInline src={inspector.url} className="max-h-80 max-w-full rounded" />}
                            </div>
                        ) : <pre className="m-0 mt-2 max-h-72 overflow-auto rounded bg-(--storage-track) p-2 text-xs whitespace-pre-wrap break-all">{inspector.text}</pre>}
                    </div>
                )}
            </>}
        </section>
    );
}

function storageFileName(entry: StorageEntry, blobType: string) {
    const extension = mime.getExtension(blobType || entry.mimeType || "");
    const base = entry.name.replace(/[\\/:*?"<>|]+/g, "_").trim() || "file";
    return extension && !base.toLowerCase().endsWith(`.${extension}`) ? `${base}.${extension}` : base;
}
