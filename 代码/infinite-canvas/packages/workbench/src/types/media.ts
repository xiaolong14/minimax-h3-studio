import type { ReferenceImage } from "./image";

export type ReferenceVideo = {
    id: string;
    name: string;
    type: string;
    url?: string;
    storageKey?: string;
    bytes?: number;
    width?: number;
    height?: number;
    durationMs?: number;
};

export type ReferenceAudio = {
    id: string;
    name: string;
    type: string;
    url?: string;
    storageKey?: string;
    durationMs?: number;
};

/** 创作记录中的参考素材沿用图片引用字段，音视频额外标记其存储类型。 */
export type CreateReference = ReferenceImage & { kind?: "video" | "audio" };
