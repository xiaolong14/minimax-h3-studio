#!/usr/bin/env python3
"""社区武戏推理档位的权重组合与默认参数。

文戏快速档（皮卡文戏快速、AnyFlow 2.0）和原版 H3 的参数沿用 Tela 官方值，
社区档位的组合集中放在这里，供推理启动参数、提交前自检和文档共同引用。
"""

from __future__ import annotations

from pathlib import Path

# 社区组合的总 LoRA 权重上限，与功夫 V7 作者工作流的配比合计一致
# （0.75 + 0.30 + 0.30 + 0.30 = 1.65）。
MAX_COMMUNITY_LORA_STRENGTH = 1.65

# 社区 LoRA 统一使用 Euler 25 步、CFG 1.0、shift 12/3：各模型卡片的推荐采样，
# shift 12/3 也是 wushu LoRA 训练元数据里记录的数值。
COMMUNITY_SAMPLING = {"sampler": "euler", "steps": 25, "cfg": 1.0, "shift": "12/3"}

# 社区权重文件的中文说明，自检和报错提示共用。
COMMUNITY_FILE_LABELS = {
    "minimax_h3_fl2va_int8_convrot.safetensors": "全量 FL2VA 主干",
    "minimax_h3_ref2va_int8_convrot.safetensors": "全量 Ref2VA 主干",
    "wushu_action_v7_fl2va_aitoolkit_adaln_full-int8convrot_bf16te_2000step.safetensors": "功夫 V7 FL2VA LoRA",
    "wushu_h3_r2v_v7_2000.safetensors": "功夫 V7 Ref2VA LoRA",
    "H3_Combat_V2.safetensors": "打斗 V2 LoRA",
    "Motion_Repair_V2.safetensors": "动作连贯修复 V2 LoRA",
    "wushu_spatial_physics_clean_3000_pruned.safetensors": "空间物理 LoRA",
    "h3-realism-people-t2v-i2v-r2v.safetensors": "写实人像 LoRA",
    "camera_motion_h3_lora_v1_3000_pruned.safetensors": "运镜强化 LoRA",
}

# checkpoint 不写的档位沿用 Studio 现有剪枝主模型；功夫 V7 按作者要求使用全量主干。
COMMUNITY_PROFILES = {
    "wushu": {
        "label": "功夫 V7 组合",
        "trigger": "wushu_action",
        "checkpoint": {
            "fl2va": "minimax_h3_fl2va_int8_convrot.safetensors",
            "ref2va": "minimax_h3_ref2va_int8_convrot.safetensors",
        },
        "loras": {
            "fl2va": (
                ("wushu_action_v7_fl2va_aitoolkit_adaln_full-int8convrot_bf16te_2000step.safetensors", 0.75),
                ("H3_Combat_V2.safetensors", 0.30),
                ("Motion_Repair_V2.safetensors", 0.30),
                ("wushu_spatial_physics_clean_3000_pruned.safetensors", 0.30),
            ),
            "ref2va": (
                ("wushu_h3_r2v_v7_2000.safetensors", 0.75),
                ("H3_Combat_V2.safetensors", 0.30),
                ("Motion_Repair_V2.safetensors", 0.30),
                ("wushu_spatial_physics_clean_3000_pruned.safetensors", 0.30),
            ),
        },
    },
    "combat": {
        "label": "打斗 V2 组合",
        "trigger": "prfight2",
        "loras": {
            "fl2va": (
                ("H3_Combat_V2.safetensors", 0.55),
                ("Motion_Repair_V2.safetensors", 0.55),
                ("h3-realism-people-t2v-i2v-r2v.safetensors", 0.45),
            ),
            "ref2va": (
                ("H3_Combat_V2.safetensors", 0.55),
                ("Motion_Repair_V2.safetensors", 0.55),
                ("h3-realism-people-t2v-i2v-r2v.safetensors", 0.45),
            ),
        },
    },
    "realism": {
        "label": "写实人像",
        "trigger": "r34l1sm",
        "loras": {
            "fl2va": (("h3-realism-people-t2v-i2v-r2v.safetensors", 1.0),),
            "ref2va": (("h3-realism-people-t2v-i2v-r2v.safetensors", 1.0),),
        },
    },
    "camera": {
        "label": "运镜强化",
        "trigger": "camera motion",
        "loras": {
            "fl2va": (("camera_motion_h3_lora_v1_3000_pruned.safetensors", 0.8),),
            "ref2va": (("camera_motion_h3_lora_v1_3000_pruned.safetensors", 0.8),),
        },
    },
}


def community_stack(profile: str, model_mode: str) -> dict | None:
    """返回社区档位在指定主模型下的底模、LoRA 配比和触发词；非社区档位返回 None。"""
    spec = COMMUNITY_PROFILES.get(profile)
    if spec is None:
        return None
    variant = "ref2va" if model_mode == "references" else "fl2va"
    return {
        "checkpoint": spec.get("checkpoint", {}).get(variant),
        "loras": spec["loras"][variant],
        "trigger": spec.get("trigger", ""),
    }


def community_total_strength(profile: str, multiplier: float) -> float:
    """按整组倍率换算后的总 LoRA 权重。"""
    stacks = COMMUNITY_PROFILES[profile]["loras"].values()
    total = max(sum(weight for _, weight in stack) for stack in stacks)
    return round(total * multiplier, 4)


def community_required_files(profile: str, model_mode: str) -> tuple[str, ...]:
    """社区档位在指定主模型下需要的权重文件（相对模型目录）。"""
    spec = COMMUNITY_PROFILES[profile]
    variant = "ref2va" if model_mode == "references" else "fl2va"
    paths = []
    checkpoint = spec.get("checkpoint", {}).get(variant)
    if checkpoint:
        paths.append(f"diffusion_models/{checkpoint}")
    paths.extend(f"loras/{name}" for name, _ in spec["loras"][variant])
    return tuple(paths)


def missing_community_files(models_dir: Path, profile: str | None = None,
                            model_mode: str | None = None) -> list[tuple[str, str]]:
    """返回缺失的社区权重（中文说明、相对路径）；不指定档位时检查全部社区权重。"""
    if profile:
        paths = community_required_files(profile, model_mode or "text")
    else:
        paths = []
        for name in COMMUNITY_PROFILES:
            for mode in ("text", "references"):
                for path in community_required_files(name, mode):
                    if path not in paths:
                        paths.append(path)
    absent = []
    for path in paths:
        if not (Path(models_dir) / path).is_file():
            label = COMMUNITY_FILE_LABELS.get(Path(path).name, Path(path).name)
            absent.append((label, path))
    return absent


def community_missing_by_profile(models_dir: Path) -> dict[str, dict[str, list[str]]]:
    """按档位和底模变体列出缺失文件的中文说明，供网页在提交前做精确拦截。"""
    return {
        name: {
            "fl2va": [label for label, _ in missing_community_files(models_dir, name, "text")],
            "ref2va": [label for label, _ in missing_community_files(models_dir, name, "references")],
        }
        for name in COMMUNITY_PROFILES
    }
