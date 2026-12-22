import { type ComponentProps, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode, useRef, useState } from "react";
import { H3_VIDEO_SECONDS, type H3InferenceKey, type H3VideoSettings } from "@infinite-canvas/shared/model-execution";
import { Input } from "@infinite-canvas/plugin-sdk/ui/input";
import { Slider } from "radix-ui";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@infinite-canvas/plugin-sdk/ui/tooltip";

import { type CanvasTheme } from "@workbench/lib/canvas-theme";
import { normalizeGenerationOptions, visibleOptions } from "@workbench/lib/generation-options";
import { clampVideoSeconds, computeVideoSize, inferVideoRatio, normalizeH3VideoSize, parseAspectRatio, parseVideoResolution, readVideoDimensions, VIDEO_SECONDS_MAX, VIDEO_SECONDS_MIN, videoRatioOptions } from "@workbench/lib/media-size";
import { ArrowLeftRight } from "lucide-react";
import { boolConfig, getH3VideoMode, type AiConfig } from "@workbench/stores/use-config-store";

const videoModeOptions = [
    { value: "frames", label: "首尾帧模式" },
    { value: "reference", label: "全能参考模式" },
];
const resolutionOptions = [
    { value: "480", label: "480p" },
    { value: "720", label: "720p" },
    { value: "1080", label: "1080p" },
];
const h3Samplers: [string, string][] = [["", "方案默认"], ...[
    "lcm", "euler", "piflow", "euler_ancestral", "res_multistep", "res_2s",
    "dpmpp_2m", "dpmpp_2m_sde", "er_sde", "dpmpp_3m_sde",
].map((name): [string, string] => [name, name])];
// 各推理方案的推荐采样默认值，仅用于界面占位提示，留空时由 Studio 按方案套用
// 原版 H3 与社区武戏档位默认开启 LiteCa 步间缓存，选「关闭」（off）可停用
// 两段式武戏档位（combat / combat_fast）固定分段、采样器、噪声表并关闭步间缓存
const h3ProfileDefaults: Record<string, { steps: number; sampler: string; cfg: string; shift: string; stepCache?: string }> = {
    pika: { steps: 6, sampler: "lcm", cfg: "1.0", shift: "12/3" },
    anyflow: { steps: 4, sampler: "euler", cfg: "1.0", shift: "12/3" },
    base: { steps: 32, sampler: "euler", cfg: "4.5", shift: "6/3", stepCache: "liteca" },
    wushu: { steps: 25, sampler: "euler", cfg: "1.0", shift: "12/3", stepCache: "liteca" },
    combat: { steps: 14, sampler: "er_sde → lcm", cfg: "1.0", shift: "12/3" },
    combat_fast: { steps: 12, sampler: "er_sde → lcm", cfg: "1.0", shift: "12/3" },
    realism: { steps: 25, sampler: "euler", cfg: "1.0", shift: "12/3", stepCache: "liteca" },
    camera: { steps: 25, sampler: "euler", cfg: "1.0", shift: "12/3", stepCache: "liteca" },
};
const h3StepCacheNames: Record<string, string> = { liteca: "LiteCa", tea: "Tea", taylor: "Taylor" };
// 切换推理方案时清空的采样参数，让新方案的推荐默认值生效
const h3ProfileResetKeys = ["h3Steps", "h3Sampler", "h3Cfg", "h3Shift", "h3Knots", "h3LoraStrength", "h3StepCache"] as const;

export const videoResolutionOptions = resolutionOptions.map((item) => ({ value: item.value, label: item.label }));
export const videoSizeOptions = videoRatioOptions.map((item) => ({ value: item.value, label: item.value === "auto" ? "自动" : item.value }));
export const videoSecondsRange = { min: VIDEO_SECONDS_MIN, max: VIDEO_SECONDS_MAX };

type VideoSettingsPanelProps = {
    config: AiConfig;
    model?: string;
    onConfigChange: (key: keyof H3VideoSettings | "vquality" | "videoSize" | "videoSeconds" | "videoGenerateAudio" | "videoWatermark" | "videoMode", value: string) => void;
    /** 一次写回多个 H3 参数；画布节点用它保证切换方案只提交一次画布事务 */
    onConfigBatchChange?: (changes: Partial<Record<keyof H3VideoSettings, string>>) => void;
    theme: CanvasTheme;
    showTitle?: boolean;
    className?: string;
};

export function VideoSettingsPanel({ config, model, onConfigChange, onConfigBatchChange, theme, showTitle = true, className = "w-[320px] space-y-4 rounded-2xl px-1 py-0.5" }: VideoSettingsPanelProps) {
    const h3Mode = getH3VideoMode(config, model);
    const h3Profile = config.h3Inference || (config.h3Quality === "anyflow" ? "anyflow" : "pika");
    const communityProfile = ["wushu", "combat", "combat_fast", "realism", "camera"].includes(h3Profile);
    const stagedProfile = h3Profile === "combat" || h3Profile === "combat_fast";
    const profileDefaults = h3ProfileDefaults[h3Profile] ?? h3ProfileDefaults.pika;
    const recommendedStepCache = profileDefaults.stepCache;
    const defaultH3Steps = h3Profile === "pika" && !config.h3Inference && config.h3Quality === "high" ? 8 : profileDefaults.steps;
    const samplerOptions: [string, string][] = [["", stagedProfile ? `固定（${profileDefaults.sampler}）` : `方案默认（${profileDefaults.sampler}）`], ...h3Samplers.slice(1)];
    const h3Value = (key: H3InferenceKey) => config[key] ?? "";
    const updateH3Value = (key: H3InferenceKey) => (value: string) => onConfigChange(key, value);
    const changeH3Profile = (value: string) => {
        const changes: Partial<Record<keyof H3VideoSettings, string>> = { h3Inference: value };
        for (const key of h3ProfileResetKeys) changes[key] = "";
        if (onConfigBatchChange) {
            onConfigBatchChange(changes);
            return;
        }
        for (const [key, changed] of Object.entries(changes)) onConfigChange(key as keyof H3VideoSettings, changed ?? "");
    };
    const range = h3Mode ? H3_VIDEO_SECONDS : videoSecondsRange;
    const seconds = Number(clampVideoSeconds(config.videoSeconds || "6", range));
    const videoMode = normalizeVideoModeValue(config.videoMode);
    const resolution = parseVideoResolution(config.vquality);
    const selectedRatio = inferVideoRatio(config.videoSize || "auto");
    const dimensions = readVideoDimensions(config.videoSize || "auto", resolution, selectedRatio);
    const options = normalizeGenerationOptions(config.generationOptions);
    const resolutionList = visibleOptions(options.videoResolution.filter((option) => option.enabled), resolution);
    const ratioEntries = options.videoRatio.map((option) => ({ ...option, ...(parseAspectRatio(option.value) ?? { width: 0, height: 0 }) }));
    const ratioList = visibleOptions(ratioEntries.filter((option) => option.enabled), selectedRatio)
        .map((option) => ({ ...option, ...(parseAspectRatio(option.value) ?? { width: 0, height: 0 }) }));
    const applySize = (nextResolution: string, ratio: string) => {
        onConfigChange("vquality", nextResolution);
        const size = computeVideoSize(nextResolution, ratio);
        onConfigChange("videoSize", h3Mode ? normalizeH3VideoSize(size) : size);
    };
    const selectResolution = (nextResolution: string) => {
        if (selectedRatio === "auto") onConfigChange("vquality", nextResolution);
        else applySize(nextResolution, selectedRatio);
    };

    return (
        <div className={className} style={{ color: theme.node.text }} onMouseDown={(event) => event.stopPropagation()}>
            {showTitle ? <div className="text-lg font-semibold">视频设置</div> : null}
            <SettingGroup title="清晰度" color={theme.node.muted}>
                <div className="grid grid-cols-4 gap-2.5">
                    {resolutionList.map((item) => (
                        <OptionPill key={item.value} selected={resolution === item.value} theme={theme} onClick={() => selectResolution(item.value)}>
                            {item.label}
                        </OptionPill>
                    ))}
                    <ResolutionInput value={resolution} theme={theme} onChange={selectResolution} />
                </div>
            </SettingGroup>
            <SettingGroup title="尺寸" color={theme.node.muted}>
                <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2.5">
                    <DimensionInput prefix="W" value={dimensions.width} disabled={selectedRatio === "auto"} theme={theme} onChange={(value) => updateDimension("width", value, dimensions, onConfigChange)} />
                    <ArrowLeftRight className="size-4 opacity-45" aria-hidden="true" />
                    <DimensionInput prefix="H" value={dimensions.height} disabled={selectedRatio === "auto"} theme={theme} onChange={(value) => updateDimension("height", value, dimensions, onConfigChange)} />
                </div>
            </SettingGroup>
            <SettingGroup title="比例" color={theme.node.muted}>
                <div className="grid grid-cols-4 gap-2.5">
                    {ratioList.map((item) => (
                        <button
                            key={item.value}
                            type="button"
                            className="flex h-[72px] cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border bg-transparent text-sm transition hover:opacity-80"
                            style={{ borderColor: selectedRatio === item.value ? theme.node.text : theme.node.stroke, color: theme.node.text }}
                            onMouseDown={(event) => event.stopPropagation()}
                            onClick={() => applySize(resolution, item.value)}
                        >
                            <SizePreview width={item.width} height={item.height} color={theme.node.text} />
                            <span>{item.value === "auto" ? "自动" : item.value}</span>
                        </button>
                    ))}
                </div>
            </SettingGroup>
            <SettingGroup title="秒数" color={theme.node.muted}>
                <div className="flex items-center gap-3" onMouseDown={(event) => event.stopPropagation()}>
                    <DurationSlider seconds={seconds} range={range} theme={theme} onChange={(value) => onConfigChange("videoSeconds", String(value))} />
                    <SecondsInput value={seconds} range={range} theme={theme} onCommit={(value) => onConfigChange("videoSeconds", String(value))} />
                    <span className="shrink-0 text-sm" style={{ color: theme.node.muted }}>s</span>
                </div>
            </SettingGroup>
            {h3Mode ? (
                <>
                    <SettingGroup title={h3VideoModeLabel(h3Mode)} color={theme.node.muted}>
                        <p className="text-xs leading-relaxed text-muted-foreground">
                            {h3Mode === "frames" ? "按添加顺序使用第一张图作为首帧、第二张图作为尾帧。可另加一条音频。"
                                : h3Mode === "reference" ? "可一起添加图片、视频和音频。图片和视频按各自顺序编号，例如 <Picture 1>、<Video 1>。"
                                : "输入提示词，可另加一条音频。"}
                        </p>
                    </SettingGroup>
                    <details className="border-t pt-3" style={{ borderColor: theme.node.stroke }}>
                        <summary className="cursor-pointer text-sm font-medium">高级参数</summary>
                        <div className="mt-3 grid grid-cols-2 gap-3">
                            <H3Select label="推理方案" value={h3Profile}
                                options={[
                                    ["pika", "皮卡快速 6 步"], ["anyflow", "AnyFlow 4 步"],
                                    ["base", "原版 H3 32 步"], ["wushu", "功夫 V7 25 步"], ["combat", "武戏双段 8+6 步"],
                                    ["combat_fast", "武戏双段提速 6+6 步"], ["realism", "写实人像 25 步"], ["camera", "运镜强化 25 步"],
                                ]}
                                help="文戏快速档用较少步数出片：皮卡快速、AnyFlow；武戏档包括原版 H3 和社区组合（功夫 V7、武戏双段 8+6 步、武戏双段提速 6+6 步、写实人像、运镜强化），社区权重需在 Studio 按《武戏社区模型下载指南》下载。切换推理方案会清空已填的采样参数，改用新方案推荐默认值。"
                                onChange={changeH3Profile} />
                            <H3Input label="采样步数" value={stagedProfile ? "" : h3Value("h3Steps")} type="number" min={1} disabled={stagedProfile}
                                placeholder={stagedProfile ? `固定 ${defaultH3Steps} 步（两段）` : `默认 ${defaultH3Steps}`}
                                help={stagedProfile ? "两段式武戏档位的分段与总步数由档位固定。" : "主模型更新潜变量的次数。留空使用方案默认调度。"}
                                onChange={updateH3Value("h3Steps")} />
                            <H3Select label="主模型" value={h3Mode === "text" ? h3Value("h3Checkpoint") || "auto" : "auto"}
                                options={h3Mode === "text" ? [["auto", "自动（FL2VA）"], ["fl2va", "FL2VA INT8"], ["ref2va", "Ref2VA INT8"]]
                                    : [["auto", h3Mode === "frames" ? "FL2VA INT8" : "Ref2VA INT8"]]}
                                help="加载的 H3 主权重决定可用的素材模式。选择原版 H3 则使用主权重直接推理。"
                                onChange={updateH3Value("h3Checkpoint")} />
                            <H3Select label="视频 VAE 解码" value={h3Value("h3VaeVideoDec")}
                                options={[["", "默认（INT8）"], ["int8", "INT8"], ["int8:bf16", "INT8:BF16"], ["int4", "INT4（SM 86/89）"], ["fp16", "FP16"]]}
                                help="把采样后的潜变量还原成画面。INT4 需要受支持的 Ampere 或 Ada GPU；FP16 需已安装 FP16 视频 VAE 文件，较慢但画质更好。"
                                onChange={updateH3Value("h3VaeVideoDec")} />
                            <H3Select label="显存预算" value={config.h3VramBudget || "auto"} options={[["auto", "自动"], ...["6", "8", "12", "16"].map((gb): [string, string] => [gb + "gb", gb + " GB"])]} onChange={(value) => onConfigChange("h3VramBudget", value)} />
                            <label className="grid min-w-0 gap-1.5 text-xs text-muted-foreground">
                                随机种子
                                <Input type="number" min={-1} max={4294967295} placeholder="-1（随机）" value={config.h3Seed ?? ""} onChange={(event) => onConfigChange("h3Seed", event.target.value)} />
                            </label>
                            <H3Select label="输出声音" value={config.h3Audio || (boolConfig(config.videoGenerateAudio, true) ? "generate" : "none")} options={[["generate", "生成声音"], ["forced", "沿用输入音轨"], ["none", "静音"]]} onChange={(value) => onConfigChange("h3Audio", value)} />
                            <label className="col-span-full flex items-center gap-2 text-sm">
                                <input type="checkbox" checked={boolConfig(config.h3Spark, true)} onChange={(event) => onConfigChange("h3Spark", String(event.target.checked))} />
                                Spark 稀疏注意力
                            </label>
                        </div>
                        <details className="mt-3 border-t pt-2">
                            <summary className="cursor-pointer text-xs">采样、编码与输出</summary>
                            <div className="mt-2 grid grid-cols-2 gap-3">
                                <H3Select label="采样器" value={stagedProfile ? "" : h3Value("h3Sampler")} options={samplerOptions} disabled={stagedProfile}
                                    help={stagedProfile ? "两段式武戏档位固定为 er_sde → lcm。" : "决定每一步如何用主模型的预测更新潜变量。"} onChange={updateH3Value("h3Sampler")} />
                                <H3Select label="步间缓存" value={stagedProfile ? "" : h3Value("h3StepCache")} disabled={stagedProfile}
                                    options={[["", stagedProfile ? "固定（关闭）" : recommendedStepCache ? `方案默认（${h3StepCacheNames[recommendedStepCache] ?? recommendedStepCache}）` : "默认（关闭）"], ["off", "关闭"], ["liteca", "LiteCa（25/32 步推荐）"], ["tea", "Tea"], ["taylor", "Taylor"]]}
                                    help={stagedProfile ? "两段式武戏档位固定关闭步间缓存。" : recommendedStepCache ? "复用相邻采样步的结果提速。原版 H3 与社区武戏档位默认用 LiteCa，选「关闭」可停用；仅对 10 步以上的确定性采样生效。" : "复用相邻采样步的结果提速。仅对 10 步以上的确定性采样生效，如原版 H3 32 步和社区 25 步 Euler；少步蒸馏方案会自动跳过。"} onChange={updateH3Value("h3StepCache")} />
                                <H3Input label="提示词引导 CFG" type="number" min={0} step="any" value={h3Value("h3Cfg")} placeholder={`默认 ${profileDefaults.cfg}`}
                                    help="提高数值会加强提示词引导，过高也可能损伤自然度。" onChange={updateH3Value("h3Cfg")} />
                                <H3Input label="调度偏移（视频/音频）" value={h3Value("h3Shift")} placeholder={`默认 ${profileDefaults.shift}`}
                                    help="分别改变视频和音频在采样各步的噪声分布。" onChange={updateH3Value("h3Shift")} />
                                {h3Profile !== "base" && <H3Input label="LoRA 强度" type="number" step="any" value={h3Value("h3LoraStrength")} placeholder={communityProfile ? "组合倍率 1" : "默认 1"}
                                    help={stagedProfile ? "作为两段 LoRA 链的整组倍率，默认 1 就是武戏工作流配比；两段式档位不设 1.65 上限。" : communityProfile ? "作为整组 LoRA 权重的倍率，默认 1 就是作者推荐配比，调高后总权重最多 1.65。" : "控制适配权重对主模型的影响，通常保持训练时使用的 1.0。"} onChange={updateH3Value("h3LoraStrength")} />}
                                <H3Input label="自定义噪声表" value={stagedProfile ? "" : h3Value("h3Knots")} disabled={stagedProfile} placeholder={stagedProfile ? "档位固定" : "例如 1,0.5,0"}
                                    help={stagedProfile ? "两段式武戏档位使用档位自带的固定噪声表。" : "数值在 0 到 1 间递减，以 0 结尾。三个数表示两步。"} onChange={updateH3Value("h3Knots")} />
                                <H3Select label="视频 VAE 编码" value={h3Value("h3VaeVideoEnc")}
                                    options={[["", "Tela 默认"], ["int8", "INT8"], ["fp16", "FP16"]]}
                                    help="把输入的首尾帧和视觉参考编码成潜变量。" onChange={updateH3Value("h3VaeVideoEnc")} />
                                <H3Input label="MP4 压缩 CRF" type="number" min={0} max={51} value={h3Value("h3Crf")} placeholder="服务默认"
                                    help="数值越小，压缩损失越少，文件通常越大。" onChange={updateH3Value("h3Crf")} />
                                <H3Select label="MP4 像素格式" value={h3Value("h3PixFmt")}
                                    options={[["", "默认（4:2:0）"], ["yuv420p", "4:2:0"], ["yuv444p", "4:4:4"]]}
                                    help="4:2:0 播放兼容性更好，4:4:4 保留更多颜色细节。" onChange={updateH3Value("h3PixFmt")} />
                            </div>
                        </details>
                        <details className="mt-3 text-xs text-muted-foreground">
                            <summary className="cursor-pointer">LoRA 和预设说明</summary>
                            <p className="mt-2">LoRA 是叠加到 H3 主模型上的适配权重。文戏快速档用较少步数出片：皮卡快速 6 步、AnyFlow 4 步；原版 H3 直接用主模型。</p>
                            <p className="mt-2">武戏档位用社区模型：功夫 V7 组合、武戏双段组合（8+6 步）、武戏双段提速组合（6+6 步）、写实人像、运镜强化；25 步档位默认 Euler、CFG 1.0、shift 12/3，提交时自动把触发词补到提示词开头。两段式武戏档位按 ShotVault 武戏工作流组合：一采 er_sde 跑高噪声段，二采 lcm 跑低噪声段，共用同一张噪声表与种子，固定关闭步间缓存。社区权重需按《武戏社区模型下载指南》在 Studio 手动下载。</p>
                            <p className="mt-2">原版 H3 与 25 步社区武戏档位默认启用 LiteCa 步间缓存，可在「步间缓存」里选「关闭」停用；文戏快速档与两段式武戏档位默认关闭。</p>
                            <p className="mt-2">预设会一起选定适配权重和采样默认值。你可以覆盖步数或解码精度。例如，多参考用 Ref2VA，选 AnyFlow、6 步和 INT8 解码。</p>
                        </details>
                    </details>
                </>
            ) : (
                <SettingGroup title="模式" color={theme.node.muted}>
                    <div className="grid grid-cols-2 gap-2.5">
                        {videoModeOptions.map((item) => (
                            <OptionPill key={item.value} selected={videoMode === item.value} theme={theme} onClick={() => onConfigChange("videoMode", item.value)}>
                                {item.label}
                            </OptionPill>
                        ))}
                    </div>
                </SettingGroup>
            )}
        </div>
    );
}

export function videoResolutionLabel(value: string) {
    return `${parseVideoResolution(value)}p`;
}

export function videoSizeLabel(value: string) {
    const ratio = inferVideoRatio(value);
    return ratio === "auto" ? "自适应" : ratio;
}

export function h3VideoModeLabel(mode: NonNullable<ReturnType<typeof getH3VideoMode>>) {
    return { text: "文生视频", frames: "首尾帧", reference: "多参考" }[mode];
}

function H3Select({ label, value, options, help, disabled, onChange }: { label: string; value: string; options: [string, string][]; help?: string; disabled?: boolean; onChange: (value: string) => void }) {
    return (
        <label title={help} className="grid min-w-0 gap-1.5 text-xs text-muted-foreground">
            {label}
            <select disabled={disabled} className="h-9 min-w-0 rounded-md border bg-popover px-2 text-sm text-popover-foreground disabled:opacity-60" value={value} onChange={(event) => onChange(event.target.value)}>
                {options.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
            </select>
        </label>
    );
}

function H3Input({ label, help, onChange, ...input }: Omit<ComponentProps<typeof Input>, "onChange"> & {
    label: string;
    help: string;
    onChange: (value: string) => void;
}) {
    return (
        <label title={help} className="grid min-w-0 gap-1.5 text-xs text-muted-foreground">
            {label}
            <Input {...input} onChange={(event) => onChange(event.target.value)} />
        </label>
    );
}

export function videoSecondsLabel(value: string) {
    if (String(value).trim() === "-1") return "智能";
    return `${value || "6"}s`;
}

export function videoModeLabel(value: string) {
    return ({ "frames": "首尾帧模式", "reference": "全能参考模式" } as Record<string, string>)[normalizeVideoModeValue(value)];
}

export function normalizeVideoModeValue(value: string | undefined) {
    return value === "reference" ? "reference" : "frames";
}

export function normalizeVideoSizeValue(value: string, resolution = "720") {
    if (value === "auto") return "auto";
    if (/^\d+x\d+$/.test(value || "")) return value;
    const ratio = inferVideoRatio(value);
    return ratio === "auto" ? "auto" : computeVideoSize(resolution, ratio);
}

export function normalizeVideoResolutionValue(value: string) {
    return parseVideoResolution(value);
}

function updateDimension(key: "width" | "height", value: number | null, dimensions: { width: number; height: number }, onConfigChange: VideoSettingsPanelProps["onConfigChange"]) {
    const next = Math.max(1, Math.floor(value || dimensions[key] || 720));
    onConfigChange("videoSize", `${key === "width" ? next : dimensions.width}x${key === "height" ? next : dimensions.height}`);
}

function OptionPill({ selected, disabled = false, theme, onClick, children }: { selected: boolean; disabled?: boolean; theme: CanvasTheme; onClick: () => void; children: ReactNode }) {
    return (
        <button type="button" disabled={disabled} className="h-9 cursor-pointer rounded-full border px-2 text-sm transition hover:opacity-80 disabled:cursor-not-allowed disabled:opacity-35" style={{ background: "transparent", borderColor: selected ? theme.node.text : theme.node.stroke, color: theme.node.text }} onMouseDown={(event) => event.stopPropagation()} onClick={onClick}>
            {children}
        </button>
    );
}

function SettingGroup({ title, color, children }: { title: string; color: string; children: ReactNode }) {
    return (
        <div className="space-y-2.5">
            <div className="text-xs font-medium" style={{ color }}>
                {title}
            </div>
            {children}
        </div>
    );
}

function ResolutionInput({ value, theme, onChange }: { value: string; theme: CanvasTheme; onChange: (value: string) => void }) {
    return (
        <label className="flex h-9 overflow-hidden rounded-full border text-sm" style={{ borderColor: theme.node.stroke, color: theme.node.text }}>
            <input type="number" min={1} className="min-w-0 flex-1 bg-transparent px-3 text-center outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none" value={value} onChange={(event) => onChange(event.target.value)} onMouseDown={(event) => event.stopPropagation()} />
            <span className="grid w-7 place-items-center pr-1" style={{ color: theme.node.muted }}>
                p
            </span>
        </label>
    );
}

function DurationSlider({ seconds, range, theme, onChange }: { seconds: number; range: typeof videoSecondsRange; theme: CanvasTheme; onChange: (value: number) => void }) {
    const [tipOpen, setTipOpen] = useState(false);
    const [tipInteraction, setTipInteraction] = useState<"keyboard" | "drag" | null>(null);
    const drag = useRef<{ pointerId: number; seconds: number; x: number } | null>(null);
    const span = range.max - range.min;
    // MouseEvent 使用整数页面坐标，触摸使用实际触点坐标。
    const pointerX = (event: PointerEvent) => event.pointerType === "mouse" ? Math.floor(event.pageX) : event.pageX;

    function moveThumb(event: PointerEvent<HTMLSpanElement>) {
        const start = drag.current;
        if (!start || event.pointerId !== start.pointerId) return;
        event.preventDefault();
        const delta = (pointerX(event) - start.x) / event.currentTarget.getBoundingClientRect().width * span;
        const value = Math.max(range.min, Math.min(range.max, start.seconds + delta));
        // 等距时沿用原滑块的取整顺序：端点、按下时的值、最近的整秒。
        const next = [range.min, range.max, start.seconds, Math.round(value)].reduce((best, candidate) =>
            Math.abs(candidate - value) < Math.abs(best - value) ? candidate : best);
        if (next !== seconds) onChange(next);
    }

    function handleKey(event: KeyboardEvent<HTMLSpanElement>) {
        let delta: number;
        switch (event.key) {
            case "Home": case "End": setTipInteraction("keyboard"); return;
            case "PageUp": delta = 2; break;
            case "PageDown": delta = -2; break;
            case "ArrowUp": case "ArrowRight": delta = 1; break;
            case "ArrowDown": case "ArrowLeft": delta = -1; break;
            default: return;
        }
        setTipInteraction("keyboard");
        if (event.key.startsWith("Arrow") && !event.shiftKey) return;
        // 翻页两秒，Shift+方向键一秒，普通方向键和端点仍由 Radix 处理。
        event.preventDefault();
        const next = Number(clampVideoSeconds(String(seconds + delta), range));
        if (next !== seconds) onChange(next);
    }

    return <TooltipProvider>
        <Slider.Root className="group relative mx-[5px] my-[11px] flex h-3 min-w-0 flex-1 touch-none items-center py-1 select-none"
            style={{ "--duration-active": theme.node.activeStroke, "--duration-handle": theme.toolbar.panel, color: theme.node.text } as CSSProperties}
            min={range.min} max={range.max} step={1} value={[seconds]} onValueChange={([value]) => onChange(value)}
            onKeyDown={handleKey} onPointerMove={moveThumb}
            onPointerDown={(event) => { if (event.button === 0) setTipInteraction("drag"); else event.preventDefault(); }}
            onLostPointerCapture={() => { drag.current = null; setTipInteraction(null); }}>
            <Slider.Track className="relative h-1 w-full rounded-full" style={{ background: theme.node.stroke }}>
                <Slider.Range className="absolute h-full rounded-full bg-(--duration-active) group-hover:bg-[light-dark(#1a1a1a,var(--duration-active))]" />
            </Slider.Track>
            <Tooltip open={tipOpen || tipInteraction !== null} onOpenChange={setTipOpen}>
                <TooltipTrigger asChild>
                    <Slider.Thumb aria-label="视频秒数" aria-valuetext={`${seconds} 秒`}
                        style={{ translate: `${(seconds - range.min) / span * 100 - 50}%` }}
                        onPointerDown={(event) => { if (event.button === 0) drag.current = { pointerId: event.pointerId, seconds, x: pointerX(event) }; }}
                        onFocus={(event) => { if (event.currentTarget.matches(":focus-visible")) setTipInteraction("keyboard"); }} onBlur={() => setTipInteraction(null)}
                        className="relative block size-2.5 cursor-pointer rounded-full outline-none before:absolute before:-inset-0.5 after:absolute after:inset-0 after:rounded-full after:bg-(--duration-handle) after:shadow-[0_0_0_2px_currentColor] hover:after:scale-120 focus:after:scale-120 hover:after:outline-5 focus:after:outline-5 after:outline-current/20" />
                </TooltipTrigger>
                <TooltipContent side="top" sideOffset={6} onEscapeKeyDown={() => setTipInteraction(null)} style={{ color: `light-dark(${theme.node.panel}, white)` }}
                    className="pointer-events-none z-[1300] rounded-md bg-[light-dark(rgb(0_0_0_/_85%),#424242)] px-2 py-1.5 text-sm leading-5 shadow-lg [&_svg]:bg-[light-dark(rgb(0_0_0_/_85%),#424242)] [&_svg]:fill-[light-dark(rgb(0_0_0_/_85%),#424242)]">{seconds}</TooltipContent>
            </Tooltip>
        </Slider.Root>
    </TooltipProvider>;
}

function SecondsInput({ value, range, theme, onCommit }: { value: number; range: typeof videoSecondsRange; theme: CanvasTheme; onCommit: (value: number) => void }) {
    const commit = (input: HTMLInputElement) => {
        const next = Number(clampVideoSeconds(input.value, range));
        input.value = String(next);
        onCommit(next);
    };

    return (
        <label className="flex h-9 w-[68px] shrink-0 overflow-hidden rounded-xl text-sm" style={{ background: theme.node.fill, color: theme.node.text }}>
            <input
                type="number"
                min={range.min}
                max={range.max}
                className="min-w-0 flex-1 bg-transparent px-2 text-center outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                defaultValue={value}
                key={value}
                onBlur={(event) => commit(event.currentTarget)}
                onKeyDown={(event) => {
                    if (event.key === "Enter") event.currentTarget.blur();
                }}
                onMouseDown={(event) => event.stopPropagation()}
            />
        </label>
    );
}

function DimensionInput({ prefix, value, disabled, theme, onChange }: { prefix: string; value: number; disabled: boolean; theme: CanvasTheme; onChange: (value: number | null) => void }) {
    return (
        <label className="flex h-9 overflow-hidden rounded-xl text-sm" style={{ background: theme.node.fill, color: theme.node.text, opacity: disabled ? 0.55 : 1 }}>
            <span className="grid w-9 place-items-center" style={{ color: theme.node.muted }}>
                {prefix}
            </span>
            <input type="number" min={1} disabled={disabled} className="min-w-0 flex-1 bg-transparent px-2 outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none" value={value || ""} onChange={(event) => onChange(Number(event.target.value) || null)} onMouseDown={(event) => event.stopPropagation()} />
        </label>
    );
}

function SizePreview({ width, height, color }: { width: number; height: number; color: string }) {
    if (!width || !height) return null;
    const longSide = Math.max(width, height);
    const previewWidth = Math.max(10, Math.round((width / longSide) * 26));
    const previewHeight = Math.max(10, Math.round((height / longSide) * 26));
    return <span className="rounded-[3px] border-2" style={{ width: previewWidth, height: previewHeight, borderColor: color }} />;
}
