import type { ModelMediaInput } from "./model-http.js";

export type TextAgentProtocol = "responses" | "chat-completions" | "anthropic" | "gemini";

export type ReasoningEffort = "auto" | "low" | "medium" | "high" | "xhigh";
export type AgentModelSettings = {
    /**
     * 模型的上下文窗口大小。
     */
    contextWindow?: number;
    /**
     * 聊天单独指定的推理强度。
     */
    reasoningEffort?: ReasoningEffort;
    /**
     * 是否自动总结较早的聊天内容。
     */
    autoCompact?: boolean;
};

/**
 * 单次执行使用的模型配置，不包含渠道列表、页面状态或生成表单。
 */
export type ModelExecutionConfig = {
    groupId?: string;
    /**
     * 服务使用的模型名称，不含渠道分组标识。
     */
    model: string;
    /**
     * 此次调用的服务地址。
     */
    baseUrl: string;
    /**
     * 此次调用使用的凭据，不随任务结果保存。
     */
    apiKey: string;
    /**
     * 配置的系统提示词，保留给调用脚本使用。
     */
    systemPrompt: string;
    /**
     * 当前生成流程选择的推理强度。
     */
    reasoningEffort: ReasoningEffort;
    /**
     * 所选模型的聊天设置，工具执行函数仍由宿主提供。
     */
    agentSettings?: AgentModelSettings;
};

export type ModelCall = ModelExecutionConfig & { groupId: string; scriptId: string; script: string };

export type AiTextMessage = {
    role: "system" | "user" | "assistant";
    content: string | Array<{ type: "text"; text: string } | { type: "image_url"; image_url: ModelMediaInput }>;
};

/**
 * text 为截至当前的完整文本，调用方直接替换展示内容。
 */
export type ModelTextEvent = { type: "text"; text: string };

export type ImageModelRequest = {
    call: ModelCall;
    prompt: string;
    images: ModelMediaInput[];
    options: { size?: string; ratio?: string; resolution?: string; quality?: string; count: number; background?: string };
};

export type TextModelRequest = { call: ModelCall; messages: AiTextMessage[] };

export type AudioModelRequest = {
    call: ModelCall;
    prompt: string;
    options: { voice: string; format: string; speed: string; instructions: string };
};

export const H3_VIDEO_SCRIPT_ID = "h3-studio-hailuo-v2-video";
export const H3_VIDEO_SECONDS = { min: 3, max: 15 };
export type H3VideoMode = "text" | "frames" | "reference";
export const H3_VIDEO_MODES: Readonly<Record<string, H3VideoMode>> = {
    "minimax-h3-t2v": "text",
    "minimax-h3-i2v": "frames",
    "minimax-h3-r2v": "reference",
};

export type VideoReferenceKind = "image" | "video" | "audio";
export type VideoReferenceOrder = { kind: VideoReferenceKind; name?: string }[];
export const H3_INFERENCE_FIELDS = {
    h3Inference: "inference",
    h3Checkpoint: "checkpoint",
    h3Steps: "steps",
    h3Sampler: "sampler",
    h3Cfg: "cfg",
    h3Shift: "shift",
    h3Knots: "knots",
    h3LoraStrength: "lora_strength",
    h3VaeVideoEnc: "vae_video_enc",
    h3VaeVideoDec: "vae_video_dec",
    h3StepCache: "step_cache",
    h3Crf: "crf",
    h3PixFmt: "pix_fmt",
} as const;
export type H3InferenceKey = keyof typeof H3_INFERENCE_FIELDS;
export const H3_INFERENCE_KEYS = Object.keys(H3_INFERENCE_FIELDS) as H3InferenceKey[];
export const H3_VIDEO_KEYS = ["h3Quality", "h3Seed", "h3Spark", "h3VramBudget", "h3Audio", ...H3_INFERENCE_KEYS] as const;
export type H3VideoSettings = Partial<Record<(typeof H3_VIDEO_KEYS)[number], string>>;

export function h3VideoSettings(settings: H3VideoSettings, fallback?: H3VideoSettings): H3VideoSettings {
    return Object.fromEntries(H3_VIDEO_KEYS.map((key) => [key, settings[key] ?? fallback?.[key]]));
}

export type VideoModelRequest = {
    call: ModelCall;
    prompt: string;
    images: ModelMediaInput[];
    videos?: ModelMediaInput[];
    audios?: ModelMediaInput[];
    options: H3VideoSettings & { seconds: string; size: string | null; resolution: string; ratio: string; generateAudio: boolean; watermark: boolean; mode: "frames" | "reference"; referenceOrder?: VideoReferenceOrder };
};

export type VideoTaskQuery = { call: ModelCall; taskId: string };

/**
 * model 保存用户选择的模型标识，scriptId 和 script 保存提交时的脚本身份与源码，供恢复查询使用。
 */
export type VideoTaskIdentity = { id: string; model: string; scriptId: string; script: string };

