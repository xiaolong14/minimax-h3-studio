#!/usr/bin/env python3
"""社区武戏推理档位的权重组合与默认参数。

文戏快速档（皮卡文戏快速、AnyFlow 2.0）和原版 H3 的参数沿用 Tela 官方值，
社区档位的组合集中放在这里，供推理启动参数、提交前自检和文档共同引用。

两段式武戏档位（combat / combat_fast）沿用 ShotVault v5.8 武戏工作流的组合方式：
一采高噪声段用 er_sde 加一套 Turbo 链，二采低噪声段换另一套 LoRA 链和 lcm，
两段共用同一张 sigma 表、拆分点与 seed。这里只记录参数与组合，没有复制 ShotVault 代码。
"""

from __future__ import annotations

from pathlib import Path

# 社区组合的总 LoRA 权重上限，与功夫 V7 作者工作流的配比合计一致
# （0.75 + 0.30 + 0.30 + 0.30 = 1.65）。两段式武戏档位默认配比本身就超过该值
#（一采 5.85、二采 5.15），不受这个上限约束。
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
    "minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors": "武戏一采 Ref2V 加速 LoRA",
    "minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors": "武戏一采 FL2V 加速 LoRA",
    "受击反应(1).safetensors": "受击反应 LoRA",
    "H3_speed_slider_1.1_r.safetensors": "运动滑块 LoRA",
    "minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors": "武戏二采 DMAD 4 步 LoRA",
}

# 两段式武戏档位的 sigma 表：武戏默认 14 步（8+6）与武戏提速 12 步（6+6），
# 取自 ShotVault v5.8 武戏工作流的 SplitSigmas 节点。两段必须传同一张完整表，
# 第一段跑前 split 步输出 latent，第二段用 resume-step=split 接着跑，交接值即 knots[split]。
WUSHU_STAGED_SIGMAS = {
    "default": "1.0,0.992,0.978,0.960,0.938,0.912,0.882,0.850,0.815,0.770,0.690,0.560,0.380,0.160,0",
    "fast": "1.0,0.996,0.980,0.966,0.942,0.926,0.885,0.825,0.752,0.650,0.480,0.158,0",
}

# 两段式武戏的两套 LoRA 链（一采高噪声段 → 二采低噪声段），权重与顺序按 ShotVault
# 武戏工作流 1:1 抄录；运动滑块在该工作流里由全局滑块驱动，默认强度 3。
WUSHU_STAGED_PASSES = (
    (
        ("minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors", 0.85),
        ("minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors", 0.50),
        ("H3_Combat_V2.safetensors", 0.65),
        ("Motion_Repair_V2.safetensors", 0.50),
        ("受击反应(1).safetensors", 0.35),
        ("H3_speed_slider_1.1_r.safetensors", 3.0),
    ),
    (
        ("minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors", 0.8),
        ("H3_Combat_V2.safetensors", 0.65),
        ("Motion_Repair_V2.safetensors", 0.35),
        ("受击反应(1).safetensors", 0.35),
        ("H3_speed_slider_1.1_r.safetensors", 3.0),
    ),
)


def _wushu_staged(sigmas: str, split: int) -> dict:
    return {"sigmas": sigmas, "split": split, "samplers": ("er_sde", "lcm"), "passes": WUSHU_STAGED_PASSES}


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
        # 升级为 ShotVault 武戏默认 14 步（8+6，0.815 交接，er_sde → lcm）。
        "label": "武戏双段组合",
        "trigger": "",
        "staged": _wushu_staged(WUSHU_STAGED_SIGMAS["default"], 8),
    },
    "combat_fast": {
        # 武戏提速 12 步（6+6，0.885 交接），与默认档共用两套 LoRA 链，只换 sigma 表与拆分点。
        "label": "武戏双段提速组合",
        "trigger": "",
        "staged": _wushu_staged(WUSHU_STAGED_SIGMAS["fast"], 6),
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

# 武戏档位（原版 H3 32 步、社区 25 步 Euler）的默认步间缓存。两者都在 10 步以上且是
# 确定性采样，可用 LiteCa 复用相邻采样步提速；文戏快速档默认关闭。按请求级下发，不重启服务。
# 两段式武戏档位固定关闭：Tela 的 LiteCa 在 stop-after-step 与随机采样器下会自动停用，
# 为避免两段缓存状态不一致，两段式档位直接不发送 step-cache。
MARTIAL_STEP_CACHE = "liteca"


def _staged_sampling(staged: dict) -> dict:
    """两段式档位的展示与默认采样：总步数、分段步数和两段采样器。"""
    steps = staged["sigmas"].count(",")
    split = staged["split"]
    samplers = staged["samplers"]
    return {
        "sampler": " → ".join(samplers),
        "steps": steps,
        "cfg": 1.0,
        "shift": "12/3",
        "step_cache": "off",
        "stages": (
            {"sampler": samplers[0], "steps": split},
            {"sampler": samplers[1], "steps": steps - split},
        ),
    }


# 所有推理方案的默认采样与步间缓存推荐：界面占位提示、提交留空时的服务端默认值共用这一份。
# step_cache 为 off 表示默认关闭；用户显式选择 off 时保持关闭。
PROFILE_SAMPLING = {
    "pika": {"sampler": "lcm", "steps": 6, "cfg": 1.0, "shift": "12/3", "step_cache": "off"},
    "anyflow": {"sampler": "euler", "steps": 4, "cfg": 1.0, "shift": "12/3", "step_cache": "off"},
    "base": {"sampler": "euler", "steps": 32, "cfg": 4.5, "shift": "6/3", "step_cache": MARTIAL_STEP_CACHE},
    **{
        name: (
            _staged_sampling(spec["staged"])
            if spec.get("staged")
            else {**COMMUNITY_SAMPLING, "step_cache": MARTIAL_STEP_CACHE}
        )
        for name, spec in COMMUNITY_PROFILES.items()
    },
}

# 推理方案的显示名称（作品详情、报错提示与网页下拉共用）。
PROFILE_LABELS = {
    "pika": "皮卡文戏快速",
    "anyflow": "AnyFlow 2.0",
    "base": "原版 H3",
    **{name: spec["label"] for name, spec in COMMUNITY_PROFILES.items()},
}

# 旧 quality 值与方案名的对应：default 是皮卡方案沿用的旧名。
PROFILE_ALIASES = {"default": "pika"}


def profile_sampling(profile: str) -> dict:
    """返回方案的默认采样（含推荐步间缓存）；未知方案返回空字典。"""
    return dict(PROFILE_SAMPLING.get(profile, {}))


def is_staged_profile(profile: str) -> bool:
    """是否为两段式（一采高噪声段 + 二采低噪声段）武戏档位。"""
    return bool(COMMUNITY_PROFILES.get(profile, {}).get("staged"))


def profile_steps_text(profile: str) -> str:
    """方案步数文案：两段式显示分段步数（如 8+6），普通方案显示总步数。"""
    sampling = PROFILE_SAMPLING.get(profile, {})
    stages = sampling.get("stages")
    if stages:
        return "+".join(str(stage["steps"]) for stage in stages)
    return str(sampling.get("steps", ""))


def profile_metadata() -> dict:
    """网页推理下拉、显示名称和占位提示所需的方案元数据（/api/inference-profiles）。"""
    groups = [
        {
            "label": "文戏快速",
            "options": [
                {"value": "default", "profile": "pika",
                 "label": f"皮卡文戏快速（{PROFILE_SAMPLING['pika']['steps']} 步）"},
                {"value": "anyflow", "profile": "anyflow",
                 "label": f"AnyFlow 2.0（{PROFILE_SAMPLING['anyflow']['steps']} 步）"},
            ],
        },
        {
            "label": "武戏",
            "options": [
                {"value": "base", "profile": "base",
                 "label": f"原版 H3（{PROFILE_SAMPLING['base']['steps']} 步，无 LoRA）"},
                *[
                    {"value": name, "profile": name,
                     "label": f"{spec['label']}（{profile_steps_text(name)} 步）"}
                    for name, spec in COMMUNITY_PROFILES.items()
                ],
            ],
        },
    ]
    return {
        "aliases": PROFILE_ALIASES,
        "groups": groups,
        "profiles": {
            name: {
                "label": PROFILE_LABELS[name],
                "community": name in COMMUNITY_PROFILES,
                "staged": is_staged_profile(name),
                "sampling": profile_sampling(name),
            }
            for name in PROFILE_SAMPLING
        },
    }


def community_stack(profile: str, model_mode: str) -> dict | None:
    """返回社区档位在指定主模型下的底模、LoRA 配比和触发词；非社区档位返回 None。

    两段式档位额外带 staged：sigma 表、拆分步数、交接值、两段采样器与两段 LoRA 链。
    """
    spec = COMMUNITY_PROFILES.get(profile)
    if spec is None:
        return None
    variant = "ref2va" if model_mode == "references" else "fl2va"
    staged = spec.get("staged")
    stack = {
        "checkpoint": spec.get("checkpoint", {}).get(variant),
        "loras": staged["passes"][0] if staged is not None else spec["loras"][variant],
        "trigger": spec.get("trigger", ""),
    }
    if staged is not None:
        knots = tuple(float(part) for part in staged["sigmas"].split(","))
        split = staged["split"]
        stack["staged"] = {
            "sigmas": staged["sigmas"],
            "knots": knots,
            "steps": len(knots) - 1,
            "split": split,
            "handover_sigma": knots[split],
            "samplers": staged["samplers"],
            "passes": staged["passes"],
        }
    return stack


def community_total_strength(profile: str, multiplier: float) -> float:
    """按整组倍率换算后的总 LoRA 权重；两段式档位取两段中较大的一段。"""
    spec = COMMUNITY_PROFILES[profile]
    staged = spec.get("staged")
    if staged is not None:
        total = max(sum(weight for _, weight in chain) for chain in staged["passes"])
    else:
        stacks = spec["loras"].values()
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
    staged = spec.get("staged")
    if staged is not None:
        for chain in staged["passes"]:
            for name, _ in chain:
                relative = f"loras/{name}"
                if relative not in paths:
                    paths.append(relative)
    else:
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
