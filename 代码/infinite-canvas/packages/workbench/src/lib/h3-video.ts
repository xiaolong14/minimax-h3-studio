import { H3_INFERENCE_KEYS, H3_VIDEO_SCRIPT_ID, type H3InferenceKey } from "@infinite-canvas/shared/model-execution";
import { findGroupModel, type AiConfig } from "@workbench/stores/use-config-store";

/** H3 视频默认推理方案：皮卡快速 6 步。 */
export const H3_DEFAULT_PROFILE = "pika";

export type H3ModelSwitchPatch = Record<H3InferenceKey, string>;

/** 切到 H3 海螺视频模型时清空旧推理参数并回到默认方案，时长、画质、尺寸等设置保持不变。 */
export function h3ModelSwitchPatch(config: AiConfig, previous: string, next: string): H3ModelSwitchPatch | null {
    if (!next || next === previous) return null;
    const model = findGroupModel(config, next)?.model;
    if (model?.capability !== "video" || model.scriptId !== H3_VIDEO_SCRIPT_ID) return null;
    return Object.fromEntries(H3_INFERENCE_KEYS.map((key) => [key, key === "h3Inference" ? H3_DEFAULT_PROFILE : ""])) as H3ModelSwitchPatch;
}
