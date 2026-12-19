import { BookOpen, FolderPlus, LoaderCircle, Music2, Plus, Send, SlidersHorizontal, Square, Video, X } from "lucide-react";
import { useId, useRef, type ReactNode } from "react";
import { motion } from "motion/react";
import { H3_INFERENCE_KEYS } from "@infinite-canvas/shared/model-execution";
import { Button } from "@infinite-canvas/plugin-sdk/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@infinite-canvas/plugin-sdk/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@infinite-canvas/plugin-sdk/ui/select";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@infinite-canvas/plugin-sdk/ui/tooltip";
import { cn } from "@infinite-canvas/plugin-sdk/ui/utils";
import { AudioSettingsPanel } from "@workbench/components/audio-settings-panel";
import { CreateAgentSettings } from "./create-agent-settings";
import { ImageSettingsPanel, imageSizeLabel } from "@workbench/components/image-settings-panel";
import { ImageThumbnail } from "@workbench/components/image-thumbnail";
import { ModelPicker } from "@workbench/components/model-picker";
import { VideoSettingsPanel, videoResolutionLabel, videoSecondsLabel, videoSizeLabel } from "@workbench/components/video-settings-panel";
import { audioFormatLabel, audioSpeedLabel, audioVoiceLabel } from "@workbench/lib/audio-generation";
import { canvasThemes } from "@workbench/lib/canvas-theme";
import { h3ModelSwitchPatch } from "@workbench/lib/h3-video";
import { useThemeStore } from "@workbench/stores/use-theme-store";
import { getH3VideoMode, type AiConfig } from "@workbench/stores/use-config-store";
import type { CreateReference } from "@workbench/types/media";
import type { CreateMode } from "@workbench/services/create/logs";
import { CreationPromptEditor } from "./create-prompt-editor";

const createTypes = [["agent", "Agent 模式", "Agent"], ["image", "图片创作", "图片"], ["video", "视频创作", "视频"], ["audio", "音频创作", "音频"]] as const;

type UpdateAiConfig = <K extends Exclude<keyof AiConfig, "channels">>(key: K, value: AiConfig[K]) => unknown;

export function CreateComposer({ type, onTypeChange, prompt, onPromptChange, references, running, preparingReferences, config, updateConfig, onGenerate, onAddFiles, onRemoveReference, onPreviewReference, onOpenPrompts, onOpenAssets, openConfigDialog, onStop, inline = false }: {
    type: CreateMode;
    onTypeChange: (type: CreateMode) => void;
    prompt: string;
    onPromptChange: (prompt: string) => void;
    references: CreateReference[];
    running: boolean;
    preparingReferences?: boolean;
    config: AiConfig;
    updateConfig: UpdateAiConfig;
    onGenerate: () => void;
    onAddFiles: (files: File[]) => void;
    onRemoveReference: (id: string) => void;
    onPreviewReference: (reference: CreateReference, references?: CreateReference[]) => void;
    onOpenPrompts: () => void;
    onOpenAssets: () => void;
    openConfigDialog: (shouldPromptContinue?: boolean) => void;
    onStop?: () => void;
    inline?: boolean;
}) {
    const fileInput = useRef<HTMLInputElement>(null);
    // 输入框会在空白页和底部之间换位，按实例区分滑动指示条，避免跨位置飞入。
    const typeIndicatorId = useId();
    const theme = canvasThemes[useThemeStore((state) => state.theme)];
    const h3Mode = type === "video" ? getH3VideoMode(config, config.videoModel) : undefined;
    const stop = running ? onStop : undefined;
    const busy = running || preparingReferences;
    const actionLabel = stop ? "停止" : preparingReferences ? "正在添加参考素材" : "生成";
    const summary = type === "agent" ? "" : type === "image"
        ? `${imageSizeLabel(config.size).replace(/^(\d+)k/i, "$1K")} · ${Math.max(1, Math.min(10, Number(config.count) || 1))} 张`
        : type === "video"
            ? `${videoResolutionLabel(config.vquality)} · ${videoSizeLabel(config.videoSize)} · ${videoSecondsLabel(config.videoSeconds)}`
            : `${audioVoiceLabel(config.audioVoice)} · ${audioFormatLabel(config.audioFormat)} · ${audioSpeedLabel(config.audioSpeed)}`;
    const modelKey = type === "agent" ? "textModel" : type === "image" ? "imageModel" : type === "video" ? "videoModel" : "audioModel";
    return (
        <div className={inline ? "relative w-full" : "pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-background via-background to-transparent px-3 pb-3 pt-12 sm:px-6 sm:pb-5"}>
            <div className="pointer-events-auto mx-auto max-w-[1000px] rounded-[24px] border bg-card px-3 pb-3 pt-3 sm:px-4 shadow-[0_16px_50px_rgba(0,0,0,0.09)]">
                <div
                    className="flex min-h-[84px] items-center gap-3 overflow-x-auto px-1 py-2"
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={(event) => {
                        event.preventDefault();
                        onAddFiles(Array.from(event.dataTransfer.files));
                    }}
                >
                    <button
                        type="button"
                        className="grid h-[72px] w-14 shrink-0 -rotate-6 place-items-center rounded-sm border border-dashed bg-muted/60 text-muted-foreground transition hover:rotate-0 hover:bg-muted hover:text-foreground"
                        onClick={() => fileInput.current?.click()}
                    >
                        <Plus className="size-5" />
                        <span className="sr-only">{h3Mode ? "添加参考素材" : "添加参考图"}</span>
                    </button>
                    <TooltipProvider delayDuration={120}>
                        {references.map((item, index) => {
                            const Icon = item.kind === "video" ? Video : item.kind === "audio" ? Music2 : undefined;
                            const kindIndex = references.slice(0, index).filter(({ kind }) => kind === item.kind).length + 1;
                            const label = h3Mode === "reference"
                                ? item.kind === "audio" ? `外部音频 ${kindIndex}` : `<${item.kind === "video" ? "Video" : "Picture"} ${kindIndex}>`
                                : h3Mode === "frames" && !item.kind ? ["首帧", "尾帧"][kindIndex - 1] ?? `图片 ${kindIndex}`
                                    : item.kind === "audio" ? "外部音频" : item.kind === "video" ? "视频" : `图片 ${kindIndex}`;
                            return (
                                <Tooltip key={item.id}>
                                    <TooltipTrigger asChild>
                                        <div className="group relative h-[72px] w-14 shrink-0 overflow-hidden rounded-sm border">
                                            <button type="button" className="grid size-full cursor-zoom-in place-items-center" aria-label={`查看${item.name}`} onClick={() => onPreviewReference(item, references)}>
                                                {Icon ? <Icon className="size-5 text-muted-foreground" /> : item.storageKey
                                                    ? <ImageThumbnail storageKey={item.storageKey} alt={item.name} className="size-full" />
                                                    : item.url || item.dataUrl ? <img src={item.url || item.dataUrl} alt={item.name} className="size-full object-cover" /> : null}
                                            </button>
                                            <button type="button" className="absolute right-1 top-1 rounded-full bg-background/90 p-1 text-foreground opacity-0 shadow-sm transition group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100" onClick={() => onRemoveReference(item.id)}>
                                                <X className="size-3" />
                                                <span className="sr-only">移除参考素材</span>
                                            </button>
                                        </div>
                                    </TooltipTrigger>
                                    <TooltipContent side="top" sideOffset={8} className="border-0 bg-transparent p-0 text-inherit shadow-none [&>svg]:hidden">
                                        <div className="overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-xl">
                                            {Icon ? null : item.storageKey
                                                ? <ImageThumbnail storageKey={item.storageKey} alt={item.name} className="size-32" />
                                                : item.url || item.dataUrl ? <img src={item.url || item.dataUrl} alt={item.name} className="size-32 object-cover" /> : null}
                                            <div className="max-w-32 truncate border-t px-2 py-1 text-[11px]">{label} · {item.name}</div>
                                        </div>
                                    </TooltipContent>
                                </Tooltip>
                            );
                        })}
                    </TooltipProvider>
                </div>
                <CreationPromptEditor
                    value={prompt}
                    references={references}
                    h3References={h3Mode === "reference"}
                    placeholder={type === "agent" ? "描述你想完成的任务，Agent 会先给出生成卡片，确认后再生成…" : type === "image" ? "描述画面主体、风格、构图、光线和用途，输入 @ 引用参考图…" : type === "video" ? "描述镜头运动、主体动作、场景氛围和画面风格，输入 @ 引用参考图…" : "描述要生成的声音内容、语气和用途，例如温暖自然的中文旁白…"}
                    onChange={onPromptChange}
                    onSubmit={onGenerate}
                />
                <div className="mt-1.5 flex items-center gap-1.5 sm:flex-wrap sm:gap-2">
                    <Select value={type} onValueChange={(value) => onTypeChange(value as CreateMode)}>
                        <SelectTrigger size="sm" aria-label="创作类型" className="shrink-0 rounded-full sm:hidden"><SelectValue /></SelectTrigger>
                        <SelectContent>{createTypes.map(([value, , short]) => <SelectItem key={value} value={value}>{short}</SelectItem>)}</SelectContent>
                    </Select>
                    <div className="relative hidden shrink-0 sm:flex items-center rounded-full border bg-muted/60 p-0.5" role="tablist" aria-label="创作类型">
                        {createTypes.map(([value, label]) => (
                            <button
                                key={value}
                                type="button"
                                role="tab"
                                aria-selected={type === value}
                                className={cn(
                                    "relative h-7 rounded-full px-3 text-sm transition-colors",
                                    type === value ? "text-foreground" : "text-muted-foreground hover:text-foreground",
                                )}
                                onClick={() => onTypeChange(value)}
                            >
                                {type === value ? <motion.span layoutId={typeIndicatorId} className="absolute inset-0 rounded-full bg-background shadow-sm dark:bg-input/80" transition={{ type: "spring", stiffness: 500, damping: 34 }} /> : null}
                                <span className="relative">{label}</span>
                            </button>
                        ))}
                    </div>
                    <ModelPicker
                        config={config}
                        value={type === "agent" ? config.textModel : config[modelKey] || config.model}
                        capability={type === "agent" ? "text" : type}
                        onChange={(model) => {
                            if (type !== "video") return updateConfig(modelKey, model);
                            updateConfig("videoModel", model);
                            const patch = h3ModelSwitchPatch(config, config.videoModel || config.model, model);
                            if (patch) for (const key of H3_INFERENCE_KEYS) updateConfig(key, patch[key]);
                        }}
                        className="min-w-0 flex-1 sm:max-w-[220px] sm:min-w-[9rem] sm:flex-none"
                        onMissingConfig={() => openConfigDialog(false)}
                    />
                    {type === "agent" ? <CreateAgentSettings /> : <Popover>
                        <PopoverTrigger asChild>
                            <Button type="button" variant="outline" aria-label="生成参数" className="h-8 shrink-0 rounded-full px-2.5 font-normal sm:px-3">
                                <SlidersHorizontal data-icon="inline-start" />
                                <span className="hidden truncate sm:inline">{summary}</span>
                            </Button>
                        </PopoverTrigger>
                        <PopoverContent align="start" side="top" collisionPadding={12} onOpenAutoFocus={(event) => event.preventDefault()}
                            className={cn("thin-scrollbar overflow-y-auto overscroll-contain p-4", type === "image" ? "max-h-[min(680px,var(--radix-popover-content-available-height,70dvh))] w-[min(520px,calc(100vw-24px))]" : "max-h-[min(560px,var(--radix-popover-content-available-height,70dvh))] w-[min(340px,calc(100vw-24px))]")}>
                            {type === "image"
                                ? <ImageSettingsPanel config={config} onConfigChange={(key, value) => updateConfig(key, value)} theme={theme} showTitle={false} className="w-full space-y-4" />
                                : type === "video"
                                    ? <VideoSettingsPanel config={config} model={config.videoModel} onConfigChange={(key, value) => updateConfig(key, value)} theme={theme} showTitle={false} className="w-full space-y-4" />
                                    : <AudioSettingsPanel config={config} onConfigChange={(key, value) => updateConfig(key, value)} theme={theme} showTitle={false} className="w-full space-y-4" />}
                        </PopoverContent>
                    </Popover>}
                    <TooltipProvider>
                        <ComposerTool label="提示词库" icon={<BookOpen className="size-4" />} onClick={onOpenPrompts} />
                        <ComposerTool label="我的资产" icon={<FolderPlus className="size-4" />} onClick={onOpenAssets} />
                    </TooltipProvider>
                    <Button type="button" size="icon" className="ml-auto shrink-0 rounded-full" disabled={!stop && (busy || !prompt.trim())} aria-busy={busy} title={actionLabel} onClick={stop ?? onGenerate}>
                        {stop ? <Square className="size-4 fill-current" /> : busy ? <LoaderCircle className="animate-spin" /> : <Send />}
                        <span className="sr-only">{actionLabel}</span>
                    </Button>
                </div>
            </div>
            <input
                ref={fileInput}
                type="file"
                accept={h3Mode === "reference" ? "image/*,video/*,audio/*,.mkv,.avi,.m4a" : h3Mode === "frames" ? "image/*,audio/*,.m4a" : h3Mode === "text" ? "audio/*,.m4a" : "image/*"}
                multiple
                className="hidden"
                onChange={(event) => {
                    if (event.target.files) onAddFiles(Array.from(event.target.files));
                    event.target.value = "";
                }}
            />
        </div>
    );
}

function ComposerTool({ label, icon, onClick }: { label: string; icon: ReactNode; onClick: () => void }) {
    return (
        <Tooltip>
            <TooltipTrigger asChild>
                <Button type="button" variant="ghost" size="icon-sm" aria-label={label} onClick={onClick}>{icon}</Button>
            </TooltipTrigger>
            <TooltipContent>{label}</TooltipContent>
        </Tooltip>
    );
}
