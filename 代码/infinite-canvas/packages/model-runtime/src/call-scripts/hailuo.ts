import { createVideoProtocolScript } from "./video-template.js";
import { H3_INFERENCE_FIELDS, H3_VIDEO_MODES, H3_VIDEO_SCRIPT_ID } from "@infinite-canvas/shared/model-execution";
import { createCallScriptSource } from "./template.js";

const hailuoV2Script = {
    id: H3_VIDEO_SCRIPT_ID,
    name: "MiniMax H3 V2 视频（Studio 扩展）",
    description: "POST /v2/video_generation\nGET /v2/query/video_generation/{task_id}\n原生素材上传到 /v1/files/upload；Studio 扩展参数放入 extensions。",
    logo: "/icons/hailuo.svg",
    capability: "video" as const,
    source: createCallScriptSource("video", String.raw`const { model, prompt, images, videos, audios, taskId, baseUrl, apiKey, options, utils } = params;
const base = baseUrl.replace(/\/+$/, "").replace(/\/v[12]$/, "");
const root = base + "/v2";
const filesRoot = base + "/v1";
const headers = { Authorization: "Bearer " + apiKey };
function invalid(message) {
    throw new Error(message, { cause: { data: { message } } });
}
if (taskId) {
    const response = await utils.request({
        method: "get",
        url: root + "/query/video_generation/" + encodeURIComponent(taskId),
        headers,
    });
    const task = response.task || response;
    if (task.status === "queued" || task.status === "running") {
        return { status: "pending" };
    }
    if (task.status === "succeeded") {
        const resultUrl = task.content?.url;
        if (!resultUrl) {
            return { status: "failed" };
        }
        const url = new URL(resultUrl, baseUrl);
        const apiBasePath = new URL(root).pathname.replace(/\/v2$/, "");
        if (url.origin === new URL(root).origin && url.pathname.startsWith("/v1/videos/")) {
            url.pathname = apiBasePath + url.pathname;
            return {
                status: "completed",
                result: await utils.request({ method: "get", url: url.href, headers, responseType: "blob" }),
            };
        }
        return { status: "completed", result: { url: url.href } };
    }
    return { status: "failed", ...(task.error ? { error: task.error } : {}) };
}
const studioMode = ${JSON.stringify(H3_VIDEO_MODES)}[model];
const mode = studioMode || (options.mode === "reference" || videos.length || images.length > 2
    ? "reference"
    : images.length ? "frames" : "text");
if (mode === "frames" && (!images.length || images.length > 2 || videos.length)) {
    invalid("H3 首尾帧需要一到两张图片。视频素材请使用 H3 多参考模型。");
}
if (mode === "text" && (images.length || videos.length)) {
    invalid("H3 文生模型仅支持可选的音频。请切换到 H3 首尾帧或多参考模型。");
}
if (mode === "reference" && !images.length && !videos.length) {
    invalid("H3 多参考至少需要一张图片或一段视频。");
}
if (mode === "reference" && (images.length > 9 || videos.length > 16 || audios.length > 4)) {
    invalid("H3 多参考最多支持 9 张图片、16 段视频和 4 条外部音频。");
}
if (!studioMode && mode === "reference" && (videos.length > 3 || audios.length > 3)) {
    invalid("MiniMax H3 V2 原生接口最多支持 9 张参考图、3 段参考视频和 3 条参考音频。");
}
if (mode !== "reference" && audios.length > 1) {
    invalid("H3 文生和首尾帧可添加一条音频。多条音频请使用 H3 多参考模型。");
}
if (!studioMode && mode !== "reference" && audios.length) {
    invalid("MiniMax H3 V2 仅允许在多模态参考模式中提交音频。");
}
const audioMode = options.h3Audio || (options.generateAudio === false ? "none" : "generate");
if (audioMode === "forced" && !audios.length && videos.length !== 1) {
    invalid("沿用输入音轨需要一条外部音频或一段带原声的参考视频。");
}
const resolutionName = String(options.resolution || "720p").toLowerCase();
const resolution = resolutionName === "480p" ? "480P" : resolutionName === "1080p" ? "2K" : "768P";
if (!studioMode) {
    const duration = Number(options.seconds);
    const minimum = model === "MiniMax-H3-Max" ? 5 : 4;
    if (!Number.isInteger(duration) || duration < minimum || duration > 15) {
        invalid(model === "MiniMax-H3-Max" ? "MiniMax-H3-Max 支持 5–15 秒整数时长。" : "MiniMax H3 V2 支持 4–15 秒整数时长。");
    }
    const unsupportedResolution = model === "MiniMax-H3" ? resolution === "480P" : resolution === "2K";
    if (unsupportedResolution) {
        invalid(model === "MiniMax-H3" ? "MiniMax-H3 支持 768P 或 2K。" : "该 MiniMax H3 V2 型号支持 480P 或 768P。");
    }
}
const sources = { image: images, video: videos, audio: audios };
const order = options.referenceOrder ?? Object.entries(sources).flatMap(([kind, urls]) => urls.map(() => ({ kind })));
const indices = { image: 0, video: 0, audio: 0 };
const extensions = {
    "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/bmp": "bmp",
    "video/mp4": "mp4", "video/quicktime": "mov", "video/x-matroska": "mkv", "video/webm": "webm", "video/x-msvideo": "avi",
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3", "audio/flac": "flac",
    "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/x-m4a": "m4a",
};
const accepted = {
    image: /\.(png|jpe?g|webp|bmp)$/i,
    video: /\.(mp4|mov|mkv|webm|avi)$/i,
    audio: /\.(wav|mp3|flac|ogg|m4a)$/i,
};
const content = [{ type: "text", text: prompt }];
const custom = {};
let sourceAudio;
for (const { kind, name } of order) {
    const index = indices[kind]++;
    const source = sources[kind]?.[index];
    if (!source) {
        invalid("H3 参考素材顺序与已选择的素材不一致，请重新选择素材。");
    }
    const blob = await utils.toBlob(source);
    const extension = extensions[blob.type];
    const filename = name && accepted[kind].test(name)
        ? name
        : extension ? kind + "-" + (index + 1) + "." + extension : null;
    if (!filename) {
        invalid("MiniMax H3 不支持该参考文件格式：" + (name || blob.type || kind));
    }
    const upload = new FormData();
    upload.set("purpose", "video_generation_input");
    upload.set("file", blob, filename);
    const asset = await utils.request({
        method: "post",
        url: filesRoot + "/files/upload",
        headers,
        data: upload,
    });
    const fileId = asset.file?.file_id || asset.id || asset.file_id;
    if (!fileId) {
        invalid("MiniMax H3 上传素材后未返回文件 ID。");
    }
    const url = "mm_file://" + fileId;
    if (mode === "frames") {
        content.push({
            type: "image_url",
            image_url: { url },
            role: index === 0 ? "first_frame" : "last_frame",
        });
    } else if (mode === "reference") {
        content.push({
            type: kind + "_url",
            [kind + "_url"]: { url },
            role: "reference_" + kind,
        });
    }
    if (kind === "audio" && !sourceAudio) {
        sourceAudio = url;
    }
}
const inferenceFields = ${JSON.stringify(H3_INFERENCE_FIELDS)};
if (studioMode) {
    const stagedProfile = options.h3Inference === "combat" || options.h3Inference === "combat_fast";
    const fixedFields = stagedProfile ? ["steps", "sampler", "knots", "step_cache"] : [];
    for (const [key, field] of Object.entries(inferenceFields)) {
        if ((field === "checkpoint" && mode !== "text") ||
            (field === "lora_strength" && options.h3Inference === "base") ||
            fixedFields.includes(field)) {
            continue;
        }
        const value = typeof options[key] === "string" ? options[key].trim() : "";
        if (value) {
            custom[field] = value;
        }
    }
    if (!options.h3Inference && options.h3Quality) {
        custom.quality = options.h3Quality;
    }
    if (options.h3Seed !== undefined && options.h3Seed !== "") {
        const seed = Number(options.h3Seed);
        custom.seed = Number.isInteger(seed) ? seed : options.h3Seed;
    }
    if (options.h3Spark !== undefined && options.h3Spark !== "") {
        custom.spark = options.h3Spark === "true";
    }
    if (options.h3VramBudget) {
        custom.vram_budget = options.h3VramBudget;
    }
    if (options.size) {
        custom.size = options.size;
    }
    if (options.h3Audio) {
        custom.audio = audioMode;
    }
    if (sourceAudio && mode !== "reference") {
        custom.source_audio = sourceAudio;
    }
}
const data = {
    model: studioMode ? "MiniMax-H3" : model,
    content,
    resolution,
    duration: Number(options.seconds),
    ratio: mode === "frames" ? "adaptive" : (options.ratio && options.ratio !== "auto" ? options.ratio : "16:9"),
    generate_audio: audioMode !== "none",
    aigc_watermark: Boolean(options.watermark),
    response_format: "task",
    ...(Object.keys(custom).length ? { extensions: custom } : {}),
};
const created = await utils.request({
    method: "post",
    url: root + "/video_generation",
    headers,
    data,
});
if (created.error || !created.task_id) {
    throw new Error(created.error?.message || "video creation failed", { cause: { data: created } });
}
return { id: created.task_id };`),
};

export const hailuoScripts = [createVideoProtocolScript(
    "hailuo-video",
    "MiniMax 协议视频",
    "/v1",
    "POST {root}/video_generation\n海螺 01 / 02 / 2.3；文生、首尾帧。",
    { logo: "/icons/hailuo.svg" },
    {
        query: String.raw`if (taskId) {
    const state = await utils.request({
        method: "get",
        url: root + "/query/video_generation?task_id=" + encodeURIComponent(taskId),
        headers,
    });
    if (state.base_resp?.status_code !== 0) {
        return { status: "failed" };
    }
    if (state.status === "Success") {
        const file = await utils.request({
            method: "get",
            url: root + "/files/retrieve",
            headers,
            params: { file_id: state.file_id },
        });
        if (file.base_resp.status_code !== 0) {
            return { status: "failed" };
        }
        return {
            status: "completed",
            result: { url: file.file.download_url },
        };
    }
    if (["Preparing", "Queueing", "Processing"].includes(state.status)) {
        return { status: "pending" };
    }
    return { status: "failed" };
}`,
        create: String.raw`if (videos.length || audios.length || images.length > 2) {
    throw new Error("SCRIPT_VIDEO_REFERENCES_UNSUPPORTED");
}
const data = {
    model,
    prompt,
    duration: Number(options.seconds),
    resolution: options.resolution.toUpperCase(),
};
if (images[0]) {
    data.first_frame_image = await utils.toPublicUrl(images[0]);
}
if (images[1]) {
    data.last_frame_image = await utils.toPublicUrl(images[1]);
}
const created = await utils.request({
    method: "post",
    url: root + "/video_generation",
    headers,
    data,
});
if (created.base_resp.status_code !== 0) {
    throw new Error("video creation failed");
}
return { id: created.task_id };`,
    },
), hailuoV2Script];
