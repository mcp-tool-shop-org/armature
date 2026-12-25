# SPDX-License-Identifier: MIT
"""Split-Expert Local ComfyUI Wan 2.2 A14B FP8 + 4-Step LightX2V Driver (Apache-2.0).

Pure Python stdlib (zero third-party runtime dependencies, zero hardcoded workstation
paths). Builds and drives watchdog-safe Split-Expert workflows:

- High-Noise 14B expert (steps 0 -> split_step) -> ``SaveLatent`` -> ``POST /free``
  (explicitly unloads the 14B high-noise expert from host RAM and VRAM).
- ``LoadLatent`` -> Low-Noise 14B expert (steps split_step -> steps) ->
  ``VAEDecodeTiled`` -> ``SaveImage`` -> ``POST /free``.
- Seamless 10.06 s clips (161 frames at 16 fps) via Pass 1 (81f T2V or I2V) -> Pass 2
  (81f I2V bridged from the last frame, dropping the duplicate seam frame).
- Default ``ModelSamplingSD3`` shift is ``8.0`` for T2V and ``5.0`` for I2V.
- Note: with 4-step LightX2V distillation at ``CFG = 1.0``, classifier-free guidance
  mathematically ignores the negative prompt (weight ``cfg - 1.0 == 0``), so framing
  and anti-cut constraints belong positively in the main prompt.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import request
from urllib.parse import urlparse

from .errors import ArmatureError

DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
VALID_MODES: tuple[str, ...] = ("t2v", "t2v_10s", "i2v", "i2v_10s")
DEFAULT_T2V_SHIFT = 8.0
DEFAULT_I2V_SHIFT = 5.0

DEFAULT_NEG_PROMPT = (
    "blurry, jitter, leg swap, extra limbs, cropped feet, cropped head, "
    "shaky camera, static pose, slow motion, distorted ankles, overexposed, "
    "low quality, malformed limbs, text, watermark, logo"
)


class Wan22DriverError(ArmatureError):
    """Configuration or local ComfyUI execution refusal in ``wan22_local_driver``."""


@dataclass(frozen=True)
class Wan22ModelSpec:
    """Apache-2.0 Wan 2.2 A14B FP8 + LightX2V 4-step LoRA checkpoint names."""

    clip_name: str = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
    vae_name: str = "wan_2.1_vae.safetensors"
    t2v_high_unet: str = "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors"
    t2v_low_unet: str = "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"
    t2v_high_lora: str = "wan2.2_t2v_lightx2v_4steps_lora_v1.1_high_noise.safetensors"
    t2v_low_lora: str = "wan2.2_t2v_lightx2v_4steps_lora_v1.1_low_noise.safetensors"
    i2v_high_unet: str = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
    i2v_low_unet: str = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"
    i2v_high_lora: str = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
    i2v_low_lora: str = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"


DEFAULT_MODELS = Wan22ModelSpec()


def validate_wan22_frame_spec(
    width: int,
    height: int,
    length: int,
    *,
    steps: int = 4,
    split_step: int = 2,
) -> dict[str, int]:
    """Validate Wan 2.2 spatial/temporal frame legality and split-expert step bounds."""
    problems: list[str] = []
    if isinstance(width, bool) or not isinstance(width, int) or width <= 0 or width % 16 != 0:
        problems.append(f"width={width!r} must be a positive multiple of 16")
    if isinstance(height, bool) or not isinstance(height, int) or height <= 0 or height % 16 != 0:
        problems.append(f"height={height!r} must be a positive multiple of 16")
    if (
        isinstance(length, bool)
        or not isinstance(length, int)
        or length < 5
        or (length - 1) % 4 != 0
    ):
        problems.append(f"length={length!r} must satisfy 4n+1 with length >= 5")
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 2:
        problems.append(f"steps={steps!r} must be an integer >= 2")
    if (
        isinstance(split_step, bool)
        or not isinstance(split_step, int)
        or split_step <= 0
        or (isinstance(steps, int) and not isinstance(steps, bool) and split_step >= steps)
    ):
        problems.append(f"split_step={split_step!r} must satisfy 0 < split_step < steps")

    if problems:
        raise Wan22DriverError(
            "invalid Wan 2.2 frame/step specification: " + "; ".join(problems),
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_invalid_frame_spec",
                "width": width,
                "height": height,
                "length": length,
                "steps": steps,
                "split_step": split_step,
                "problems": problems,
            },
        )
    return {
        "width": int(width),
        "height": int(height),
        "length": int(length),
        "steps": int(steps),
        "split_step": int(split_step),
    }


def build_t2v_high_graph(
    prompt_text: str,
    *,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    latent_prefix: str = "latents/wan22_t2v_hi",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_T2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
) -> dict[str, Any]:
    """Build ComfyUI API graph for T2V High-Noise expert (steps 0 -> split_step -> SaveLatent)."""
    validate_wan22_frame_spec(width, height, length, steps=steps, split_step=split_step)
    return {
        "1": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": models.clip_name, "type": "wan", "device": "default"},
        },
        "3": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models.t2v_high_unet, "weight_dtype": "default"},
        },
        "5": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["3", 0],
                "lora_name": models.t2v_high_lora,
                "strength_model": 1.0,
            },
        },
        "7": {
            "class_type": "ModelSamplingSD3",
            "inputs": {"model": ["5", 0], "shift": float(shift)},
        },
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt_text}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg_text}},
        "11": {
            "class_type": "EmptyHunyuanLatentVideo",
            "inputs": {
                "width": int(width),
                "height": int(height),
                "length": int(length),
                "batch_size": 1,
            },
        },
        "12": {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["7", 0],
                "add_noise": "enable",
                "noise_seed": int(seed),
                "steps": int(steps),
                "cfg": float(cfg),
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["9", 0],
                "negative": ["10", 0],
                "latent_image": ["11", 0],
                "start_at_step": 0,
                "end_at_step": int(split_step),
                "return_with_leftover_noise": "enable",
            },
        },
        "13": {
            "class_type": "SaveLatent",
            "inputs": {"samples": ["12", 0], "filename_prefix": latent_prefix},
        },
    }


def build_t2v_low_graph(
    prompt_text: str,
    latent_input_name: str,
    *,
    img_prefix: str = "wan22_t2v_frames",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_T2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
) -> dict[str, Any]:
    """Build ComfyUI API graph for T2V Low-Noise expert (LoadLatent -> VAEDecodeTiled -> SaveImage)."""
    validate_wan22_frame_spec(832, 480, 81, steps=steps, split_step=split_step)
    return {
        "1": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": models.clip_name, "type": "wan", "device": "default"},
        },
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": models.vae_name}},
        "4": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models.t2v_low_unet, "weight_dtype": "default"},
        },
        "6": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["4", 0],
                "lora_name": models.t2v_low_lora,
                "strength_model": 1.0,
            },
        },
        "8": {
            "class_type": "ModelSamplingSD3",
            "inputs": {"model": ["6", 0], "shift": float(shift)},
        },
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt_text}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg_text}},
        "11": {"class_type": "LoadLatent", "inputs": {"latent": latent_input_name}},
        "13": {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["8", 0],
                "add_noise": "disable",
                "noise_seed": 0,
                "steps": int(steps),
                "cfg": float(cfg),
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["9", 0],
                "negative": ["10", 0],
                "latent_image": ["11", 0],
                "start_at_step": int(split_step),
                "end_at_step": int(steps),
                "return_with_leftover_noise": "disable",
            },
        },
        "14": {
            "class_type": "VAEDecodeTiled",
            "inputs": {
                "samples": ["13", 0],
                "vae": ["2", 0],
                "tile_size": 512,
                "overlap": 64,
                "temporal_size": 64,
                "temporal_overlap": 8,
            },
        },
        "15": {
            "class_type": "SaveImage",
            "inputs": {"images": ["14", 0], "filename_prefix": img_prefix},
        },
    }


def build_i2v_high_graph(
    start_image_name: str,
    prompt_text: str,
    *,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    latent_prefix: str = "latents/wan22_i2v_hi",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_I2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
) -> dict[str, Any]:
    """Build ComfyUI API graph for I2V High-Noise expert (LoadImage -> WanImageToVideo -> SaveLatent)."""
    validate_wan22_frame_spec(width, height, length, steps=steps, split_step=split_step)
    return {
        "1": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": models.clip_name, "type": "wan", "device": "default"},
        },
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": models.vae_name}},
        "3": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models.i2v_high_unet, "weight_dtype": "default"},
        },
        "5": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["3", 0],
                "lora_name": models.i2v_high_lora,
                "strength_model": 1.0,
            },
        },
        "7": {
            "class_type": "ModelSamplingSD3",
            "inputs": {"model": ["5", 0], "shift": float(shift)},
        },
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt_text}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg_text}},
        "11": {"class_type": "LoadImage", "inputs": {"image": start_image_name}},
        "12": {
            "class_type": "WanImageToVideo",
            "inputs": {
                "positive": ["9", 0],
                "negative": ["10", 0],
                "vae": ["2", 0],
                "start_image": ["11", 0],
                "width": int(width),
                "height": int(height),
                "length": int(length),
                "batch_size": 1,
            },
        },
        "13": {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["7", 0],
                "add_noise": "enable",
                "noise_seed": int(seed),
                "steps": int(steps),
                "cfg": float(cfg),
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["12", 0],
                "negative": ["12", 1],
                "latent_image": ["12", 2],
                "start_at_step": 0,
                "end_at_step": int(split_step),
                "return_with_leftover_noise": "enable",
            },
        },
        "14": {
            "class_type": "SaveLatent",
            "inputs": {"samples": ["13", 0], "filename_prefix": latent_prefix},
        },
    }


def build_i2v_low_graph(
    start_image_name: str,
    prompt_text: str,
    latent_input_name: str,
    *,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    img_prefix: str = "wan22_i2v_frames",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_I2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
) -> dict[str, Any]:
    """Build ComfyUI API graph for I2V Low-Noise expert (LoadLatent -> VAEDecodeTiled -> SaveImage)."""
    validate_wan22_frame_spec(width, height, length, steps=steps, split_step=split_step)
    return {
        "1": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": models.clip_name, "type": "wan", "device": "default"},
        },
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": models.vae_name}},
        "4": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models.i2v_low_unet, "weight_dtype": "default"},
        },
        "6": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["4", 0],
                "lora_name": models.i2v_low_lora,
                "strength_model": 1.0,
            },
        },
        "8": {
            "class_type": "ModelSamplingSD3",
            "inputs": {"model": ["6", 0], "shift": float(shift)},
        },
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt_text}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg_text}},
        "11": {"class_type": "LoadImage", "inputs": {"image": start_image_name}},
        "12": {
            "class_type": "WanImageToVideo",
            "inputs": {
                "positive": ["9", 0],
                "negative": ["10", 0],
                "vae": ["2", 0],
                "start_image": ["11", 0],
                "width": int(width),
                "height": int(height),
                "length": int(length),
                "batch_size": 1,
            },
        },
        "13": {"class_type": "LoadLatent", "inputs": {"latent": latent_input_name}},
        "14": {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["8", 0],
                "add_noise": "disable",
                "noise_seed": 0,
                "steps": int(steps),
                "cfg": float(cfg),
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["12", 0],
                "negative": ["12", 1],
                "latent_image": ["13", 0],
                "start_at_step": int(split_step),
                "end_at_step": int(steps),
                "return_with_leftover_noise": "disable",
            },
        },
        "15": {
            "class_type": "VAEDecodeTiled",
            "inputs": {
                "samples": ["14", 0],
                "vae": ["2", 0],
                "tile_size": 512,
                "overlap": 64,
                "temporal_size": 64,
                "temporal_overlap": 8,
            },
        },
        "16": {
            "class_type": "SaveImage",
            "inputs": {"images": ["15", 0], "filename_prefix": img_prefix},
        },
    }


def emit_split_expert_bundle(
    mode: str,
    prompt_text: str,
    *,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    start_image: str = "start.png",
    tag: str = "wan22",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float | None = None,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
) -> dict[str, Any]:
    """Emit validated Split-Expert ComfyUI workflow JSON bundle without touching a GPU.

    When ``shift`` is ``None``, defaults to ``8.0`` for T2V passes and ``5.0`` for I2V
    passes. Note that LightX2V 4-step ``CFG = 1.0`` mathematically ignores negative
    prompts, so framing and anti-cut rules belong positively in ``prompt_text``.
    """
    if mode not in VALID_MODES:
        raise Wan22DriverError(
            f"unknown Wan 2.2 mode {mode!r}; expected one of {list(VALID_MODES)}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_invalid_mode",
                "mode": mode,
                "valid_modes": list(VALID_MODES),
            },
        )
    frame_spec = validate_wan22_frame_spec(
        width, height, length, steps=steps, split_step=split_step
    )
    is_i2v = mode in ("i2v", "i2v_10s")
    is_10s = mode in ("t2v_10s", "i2v_10s")
    p1_shift = float(shift) if shift is not None else (DEFAULT_I2V_SHIFT if is_i2v else DEFAULT_T2V_SHIFT)
    p2_shift = float(shift) if shift is not None else DEFAULT_I2V_SHIFT
    if is_i2v and not str(start_image).strip():
        raise Wan22DriverError(
            f"mode {mode!r} requires a non-empty start_image filename",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_missing_start_image",
                "mode": mode,
            },
        )

    lat_p1 = f"{tag}_p1_hi.latent"
    if is_i2v:
        pass1_high = build_i2v_high_graph(
            start_image,
            prompt_text,
            width=width,
            height=height,
            length=length,
            seed=seed,
            latent_prefix=f"latents/{tag}_p1_hi",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=p1_shift,
            neg_text=neg_text,
            models=models,
        )
        pass1_low = build_i2v_low_graph(
            start_image,
            prompt_text,
            lat_p1,
            width=width,
            height=height,
            length=length,
            img_prefix=f"{tag}_p1_frames",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=p1_shift,
            neg_text=neg_text,
            models=models,
        )
    else:
        pass1_high = build_t2v_high_graph(
            prompt_text,
            width=width,
            height=height,
            length=length,
            seed=seed,
            latent_prefix=f"latents/{tag}_p1_hi",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=p1_shift,
            neg_text=neg_text,
            models=models,
        )
        pass1_low = build_t2v_low_graph(
            prompt_text,
            lat_p1,
            img_prefix=f"{tag}_p1_frames",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=p1_shift,
            neg_text=neg_text,
            models=models,
        )

    passes: list[dict[str, Any]] = [
        {
            "pass_index": 1,
            "kind": "i2v" if is_i2v else "t2v",
            "seed": int(seed),
            "shift": p1_shift,
            "latent_handoff_name": lat_p1,
            "high_noise_graph": pass1_high,
            "low_noise_graph": pass1_low,
        }
    ]
    if is_10s:
        bridge_name = f"{tag}_bridge.png"
        lat_p2 = f"{tag}_p2_hi.latent"
        passes.append(
            {
                "pass_index": 2,
                "kind": "i2v",
                "seed": int(seed) + 1,
                "shift": p2_shift,
                "bridge_start_image": bridge_name,
                "latent_handoff_name": lat_p2,
                "high_noise_graph": build_i2v_high_graph(
                    bridge_name,
                    prompt_text,
                    width=width,
                    height=height,
                    length=length,
                    seed=int(seed) + 1,
                    latent_prefix=f"latents/{tag}_p2_hi",
                    steps=steps,
                    split_step=split_step,
                    cfg=cfg,
                    shift=p2_shift,
                    neg_text=neg_text,
                    models=models,
                ),
                "low_noise_graph": build_i2v_low_graph(
                    bridge_name,
                    prompt_text,
                    lat_p2,
                    width=width,
                    height=height,
                    length=length,
                    img_prefix=f"{tag}_p2_frames",
                    steps=steps,
                    split_step=split_step,
                    cfg=cfg,
                    shift=p2_shift,
                    neg_text=neg_text,
                    models=models,
                ),
            }
        )

    total_frames = (2 * length - 1) if is_10s else length
    return {
        "schema": "armature.wan22_split_expert.v1",
        "mode": mode,
        "frame_spec": frame_spec,
        "fps": 16,
        "cfg": float(cfg),
        "cfg1_ignores_negative_prompt": bool(abs(float(cfg) - 1.0) < 1e-6),
        "expected_frames": total_frames,
        "expected_duration_s": round(total_frames / 16.0, 2),
        "handoff_protocol": [
            "high_noise_expert -> SaveLatent",
            "POST /free {unload_models: true, free_memory: true}",
            "LoadLatent -> low_noise_expert -> VAEDecodeTiled -> SaveImage",
            "POST /free {unload_models: true, free_memory: true}",
        ],
        "models": asdict(models),
        "passes": passes,
    }


HttpJsonFn = Callable[[str, str, dict[str, Any] | None, float], Any]


def http_json(
    comfy_url: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    """Issue a JSON HTTP request against a local ComfyUI endpoint."""
    parsed = urlparse(comfy_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise Wan22DriverError(
            f"invalid ComfyUI URL {comfy_url!r}: only http/https URLs with a hostname are allowed",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_invalid_url_scheme",
                "comfy_url": comfy_url,
                "scheme": parsed.scheme,
                "hostname": parsed.hostname,
            },
        )
    url = f"{comfy_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib_error.HTTPError as exc:
        raise Wan22DriverError(
            f"ComfyUI HTTP {exc.code} on {method} {url}: {exc.reason}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "comfy_url": comfy_url,
                "path": path,
                "status": int(exc.code),
                "error": str(exc),
            },
        ) from None
    except (urllib_error.URLError, TimeoutError, OSError) as exc:
        raise Wan22DriverError(
            f"unable to reach ComfyUI at {url} (verify local ComfyUI is running or pass a reachable --comfy-url): {exc}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "comfy_url": comfy_url,
                "path": path,
                "error": str(exc),
            },
        ) from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Wan22DriverError(
            f"invalid JSON response from ComfyUI at {url}: {exc}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "comfy_url": comfy_url,
                "path": path,
                "error": str(exc),
            },
        ) from None


def free_comfy_memory(
    comfy_url: str = DEFAULT_COMFY_URL,
    *,
    settle_s: float = 2.5,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Ask ComfyUI to unload models and free VRAM/RAM between split-expert passes."""
    fn = http_fn or (lambda m, p, pay, t: http_json(comfy_url, m, p, pay, t))
    fn("POST", "/free", {"unload_models": True, "free_memory": True}, 30.0)
    if settle_s > 0.0:
        sleep_fn(float(settle_s))


def _summarize_comfy_status_error(status: Any) -> str:
    """Extract a concise node/exception summary from ComfyUI ``status['messages']``."""
    if not isinstance(status, dict):
        return ""
    messages = status.get("messages")
    if not isinstance(messages, list):
        return ""
    parts: list[str] = []
    for entry in messages:
        if isinstance(entry, (list, tuple)) and len(entry) >= 2:
            ev_type, detail = entry[0], entry[1]
            if isinstance(detail, dict):
                node_type = detail.get("node_type") or detail.get("node_id")
                exc_msg = detail.get("exception_message") or detail.get("message")
                exc_type = detail.get("exception_type")
                if exc_msg or exc_type or node_type:
                    head = f"{node_type}: " if node_type else ""
                    body = f"{exc_type}: {exc_msg}" if (exc_type and exc_msg) else str(exc_msg or exc_type or ev_type)
                    parts.append(f"{head}{body}".strip())
                    continue
            if str(ev_type) == "execution_error":
                parts.append(str(detail).strip())
        elif isinstance(entry, str) and entry.strip():
            parts.append(entry.strip())
    summary = "; ".join(p for p in parts if p)
    return summary[:400] if len(summary) > 400 else summary


def wait_for_comfy(
    comfy_url: str = DEFAULT_COMFY_URL,
    *,
    max_attempts: int = 45,
    poll_s: float = 2.0,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Poll ``GET /system_stats`` until ComfyUI answers or raise ``Wan22DriverError``."""
    fn = http_fn or (lambda m, p, pay, t: http_json(comfy_url, m, p, pay, t))
    attempts = max(1, int(max_attempts))
    last_err = ""
    for attempt in range(1, attempts + 1):
        try:
            st = fn("GET", "/system_stats", None, 3.0)
            if isinstance(st, dict):
                if progress_fn is not None:
                    progress_fn(f"ComfyUI ready at {comfy_url} (attempt {attempt}/{attempts})")
                return st
        except (
            Wan22DriverError,
            urllib_error.URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            last_err = str(exc)
            if progress_fn is not None:
                progress_fn(
                    f"waiting for ComfyUI at {comfy_url} (attempt {attempt}/{attempts}): {last_err}"
                )
        if poll_s > 0.0:
            sleep_fn(float(poll_s))
    raise Wan22DriverError(
        f"timed out waiting for ComfyUI at {comfy_url} "
        f"(verify local ComfyUI is running on {comfy_url} or pass a reachable --comfy-url): {last_err}",
        {
            "gate": None,
            "andon": "Wan22DriverError",
            "clause": "wan22_comfy_error",
            "comfy_url": comfy_url,
            "attempts": attempts,
            "last_error": last_err,
        },
    )


def run_prompt(
    workflow: dict[str, Any],
    label: str,
    *,
    comfy_url: str = DEFAULT_COMFY_URL,
    poll_s: float = 1.5,
    max_wait_s: float = 1800.0,
    max_poll_retries: int = 3,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] | None = None,
) -> tuple[dict[str, Any], float]:
    """Submit a ComfyUI API graph and poll ``/history/<prompt_id>`` until completion."""
    fn = http_fn or (lambda m, p, pay, t: http_json(comfy_url, m, p, pay, t))
    t0 = time.monotonic()
    resp = fn("POST", "/prompt", {"prompt": workflow}, 30.0)
    pid = resp.get("prompt_id") if isinstance(resp, dict) else None
    if not pid:
        raise Wan22DriverError(
            f"ComfyUI /prompt returned no prompt_id for {label}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "label": label,
                "response": resp,
            },
        )
    if progress_fn is not None:
        progress_fn(f"{label}: queued prompt_id={pid}")
    retry_limit = max(0, int(max_poll_retries))
    consecutive_poll_errors = 0
    while True:
        if poll_s > 0.0:
            sleep_fn(float(poll_s))
        poll_err_msg: str | None = None
        poll_err_detail: str | None = None
        try:
            hist = fn("GET", f"/history/{pid}", None, 30.0)
            consecutive_poll_errors = 0
        except (
            Wan22DriverError,
            urllib_error.URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            consecutive_poll_errors += 1
            elapsed = time.monotonic() - t0
            if consecutive_poll_errors <= retry_limit:
                if progress_fn is not None:
                    progress_fn(
                        f"{label}: transient poll error ({consecutive_poll_errors}/{retry_limit}) "
                        f"for prompt_id={pid} ({elapsed:.1f}s): {exc}"
                    )
                if poll_s > 0.0:
                    sleep_fn(float(poll_s) * consecutive_poll_errors)
                hist = None
            else:
                poll_err_detail = str(exc)
                poll_err_msg = (
                    f"failed polling ComfyUI /history/{pid} ({label}) after "
                    f"{retry_limit} retries (prompt may still be queued/running on {comfy_url}): "
                    f"{poll_err_detail}"
                )
                hist = None
        if isinstance(hist, dict) and pid in hist:
            entry = hist[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                detail = _summarize_comfy_status_error(status)
                err_text = (
                    f"ComfyUI execution failed for {label} (prompt_id={pid}): {detail}"
                    if detail
                    else f"ComfyUI execution failed for {label} (prompt_id={pid})"
                )
                raise Wan22DriverError(
                    err_text,
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_comfy_error",
                        "label": label,
                        "prompt_id": pid,
                        "status": status,
                    },
                )
            elapsed = time.monotonic() - t0
            if progress_fn is not None:
                progress_fn(f"{label}: completed prompt_id={pid} in {elapsed:.1f}s")
            return entry.get("outputs", {}), elapsed
        elapsed = time.monotonic() - t0
        if poll_err_msg is None and progress_fn is not None and hist is not None:
            progress_fn(f"{label}: polling prompt_id={pid} ({elapsed:.1f}s)")
        if poll_err_msg is not None or (float(max_wait_s) > 0.0 and elapsed >= float(max_wait_s)):
            msg = (
                poll_err_msg
                if poll_err_msg is not None
                else f"timed out after {elapsed:.1f}s waiting for ComfyUI prompt {pid} ({label})"
            )
            raise Wan22DriverError(
                msg,
                {
                    "gate": None,
                    "andon": "Wan22DriverError",
                    "clause": "wan22_comfy_error",
                    "label": label,
                    "prompt_id": pid,
                    "max_wait_s": float(max_wait_s),
                    "last_error": poll_err_detail,
                    "poll_retries": retry_limit if poll_err_detail is not None else 0,
                },
            )


def extract_outputs(outputs: dict[str, Any], key: str, comfy_output_dir: Path) -> list[Path]:
    """Resolve ComfyUI output filenames strictly contained under ``comfy_output_dir``."""
    root = Path(comfy_output_dir).resolve()
    paths: list[Path] = []
    if not isinstance(outputs, dict):
        raise Wan22DriverError(
            f"ComfyUI outputs must be a mapping, got {type(outputs).__name__}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_invalid_output",
                "key": key,
            },
        )
    for node_out in outputs.values():
        if not isinstance(node_out, dict):
            continue
        for item in node_out.get(key, []):
            if not isinstance(item, dict):
                raise Wan22DriverError(
                    f"ComfyUI output entry for {key!r} must be a mapping",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_invalid_output",
                        "key": key,
                    },
                )
            fn = item.get("filename")
            if not isinstance(fn, str) or not fn.strip():
                raise Wan22DriverError(
                    f"ComfyUI output entry for {key!r} is missing a non-empty string 'filename'",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_invalid_output",
                        "key": key,
                    },
                )
            sub = item.get("subfolder", "")
            if sub is None:
                sub = ""
            if not isinstance(sub, str):
                raise Wan22DriverError(
                    f"ComfyUI output entry for {key!r} has non-string 'subfolder'",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_invalid_output",
                        "key": key,
                    },
                )
            if Path(fn).is_absolute() or (sub and Path(sub).is_absolute()):
                raise Wan22DriverError(
                    f"ComfyUI output path escapes output directory: {sub!r}/{fn!r}",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_output_path_traversal",
                        "key": key,
                        "subfolder": sub,
                        "filename": fn,
                    },
                )
            cand = (root / sub / fn if sub else root / fn).resolve()
            if root not in cand.parents:
                raise Wan22DriverError(
                    f"ComfyUI output path escapes output directory: {sub!r}/{fn!r}",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_output_path_traversal",
                        "key": key,
                        "subfolder": sub,
                        "filename": fn,
                    },
                )
            paths.append(cand)
    return paths


def run_split_t2v(
    prompt_text: str,
    *,
    comfy_root: Path,
    comfy_url: str = DEFAULT_COMFY_URL,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    tag: str = "wan22_t2v",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_T2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] | None = None,
    poll_s: float = 1.5,
    settle_s: float = 2.5,
) -> tuple[list[Path], float]:
    """Execute one Split-Expert T2V pass with intermediate latent handoff and ``/free``."""
    comfy_in = Path(comfy_root) / "input"
    comfy_out = Path(comfy_root) / "output"
    comfy_in.mkdir(parents=True, exist_ok=True)

    out_h, t_h = run_prompt(
        build_t2v_high_graph(
            prompt_text,
            width=width,
            height=height,
            length=length,
            seed=seed,
            latent_prefix=f"latents/{tag}_hi",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=shift,
            neg_text=neg_text,
            models=models,
        ),
        f"{tag}_t2v_high",
        comfy_url=comfy_url,
        poll_s=poll_s,
        http_fn=http_fn,
        sleep_fn=sleep_fn,
        progress_fn=progress_fn,
    )
    lat_files = extract_outputs(out_h, "latents", comfy_out)
    if not lat_files:
        raise Wan22DriverError(
            f"SaveLatent returned no latent files for {tag}_t2v_high",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "label": f"{tag}_t2v_high",
                "outputs": out_h,
            },
        )
    lat_src = lat_files[0]
    lat_in_name = f"{tag}_hi.latent"
    lat_in_path = comfy_in / lat_in_name
    shutil.copy2(lat_src, lat_in_path)
    free_comfy_memory(comfy_url, settle_s=settle_s, http_fn=http_fn, sleep_fn=sleep_fn)

    primary_exc = False
    try:
        out_l, t_l = run_prompt(
            build_t2v_low_graph(
                prompt_text,
                lat_in_name,
                img_prefix=f"{tag}_frames",
                steps=steps,
                split_step=split_step,
                cfg=cfg,
                shift=shift,
                neg_text=neg_text,
                models=models,
            ),
            f"{tag}_t2v_low",
            comfy_url=comfy_url,
            poll_s=poll_s,
            http_fn=http_fn,
            sleep_fn=sleep_fn,
            progress_fn=progress_fn,
        )
        frames = extract_outputs(out_l, "images", comfy_out)
    except BaseException:
        primary_exc = True
        raise
    finally:
        lat_in_path.unlink(missing_ok=True)
        lat_src.unlink(missing_ok=True)
        try:
            free_comfy_memory(comfy_url, settle_s=settle_s, http_fn=http_fn, sleep_fn=sleep_fn)
        except (Wan22DriverError, urllib_error.URLError, TimeoutError, OSError):
            if not primary_exc:
                raise
    return frames, t_h + t_l


def run_split_i2v(
    start_img_name: str,
    prompt_text: str,
    *,
    comfy_root: Path,
    comfy_url: str = DEFAULT_COMFY_URL,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    tag: str = "wan22_i2v",
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float = DEFAULT_I2V_SHIFT,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] | None = None,
    poll_s: float = 1.5,
    settle_s: float = 2.5,
) -> tuple[list[Path], float]:
    """Execute one Split-Expert I2V pass with intermediate latent handoff and ``/free``."""
    comfy_in = Path(comfy_root) / "input"
    comfy_out = Path(comfy_root) / "output"
    comfy_in.mkdir(parents=True, exist_ok=True)

    out_h, t_h = run_prompt(
        build_i2v_high_graph(
            start_img_name,
            prompt_text,
            width=width,
            height=height,
            length=length,
            seed=seed,
            latent_prefix=f"latents/{tag}_hi",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=shift,
            neg_text=neg_text,
            models=models,
        ),
        f"{tag}_i2v_high",
        comfy_url=comfy_url,
        poll_s=poll_s,
        http_fn=http_fn,
        sleep_fn=sleep_fn,
        progress_fn=progress_fn,
    )
    lat_files = extract_outputs(out_h, "latents", comfy_out)
    if not lat_files:
        raise Wan22DriverError(
            f"SaveLatent returned no latent files for {tag}_i2v_high",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_comfy_error",
                "label": f"{tag}_i2v_high",
                "outputs": out_h,
            },
        )
    lat_src = lat_files[0]
    lat_in_name = f"{tag}_hi.latent"
    lat_in_path = comfy_in / lat_in_name
    shutil.copy2(lat_src, lat_in_path)
    free_comfy_memory(comfy_url, settle_s=settle_s, http_fn=http_fn, sleep_fn=sleep_fn)

    primary_exc = False
    try:
        out_l, t_l = run_prompt(
            build_i2v_low_graph(
                start_img_name,
                prompt_text,
                lat_in_name,
                width=width,
                height=height,
                length=length,
                img_prefix=f"{tag}_frames",
                steps=steps,
                split_step=split_step,
                cfg=cfg,
                shift=shift,
                neg_text=neg_text,
                models=models,
            ),
            f"{tag}_i2v_low",
            comfy_url=comfy_url,
            poll_s=poll_s,
            http_fn=http_fn,
            sleep_fn=sleep_fn,
            progress_fn=progress_fn,
        )
        frames = extract_outputs(out_l, "images", comfy_out)
    except BaseException:
        primary_exc = True
        raise
    finally:
        lat_in_path.unlink(missing_ok=True)
        lat_src.unlink(missing_ok=True)
        try:
            free_comfy_memory(comfy_url, settle_s=settle_s, http_fn=http_fn, sleep_fn=sleep_fn)
        except (Wan22DriverError, urllib_error.URLError, TimeoutError, OSError):
            if not primary_exc:
                raise
    return frames, t_h + t_l


def encode_frames_to_mp4(
    frames: list[Path],
    out_mp4: Path,
    *,
    src_fps: int = 16,
    ffmpeg_bin: str | None = None,
) -> Path:
    """Encode sequential PNG frames into a faststart H.264 MP4 at native 16 fps."""
    ffmpeg = ffmpeg_bin or os.environ.get("ARMATURE_FFMPEG") or shutil.which("ffmpeg")
    if not ffmpeg:
        raise Wan22DriverError(
            "ffmpeg executable not found (set ARMATURE_FFMPEG or install ffmpeg on PATH)",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_ffmpeg_missing",
                "out_mp4": str(out_mp4),
            },
        )
    if not frames:
        raise Wan22DriverError(
            "encode_frames_to_mp4 received an empty frame list",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_empty_frames",
                "out_mp4": str(out_mp4),
            },
        )
    out_path = Path(out_mp4)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f"_tmp_enc_{out_path.stem}_", dir=out_path.parent
    ) as tmp_str:
        tmp_dir = Path(tmp_str)
        try:
            for i, fp in enumerate(frames):
                shutil.copy2(fp, tmp_dir / f"f_{i:04d}.png")
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-framerate",
                    str(int(src_fps)),
                    "-i",
                    str(tmp_dir / "f_%04d.png"),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "16",
                    "-preset",
                    "medium",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=180,
            )
        except subprocess.CalledProcessError as exc:
            stderr_raw = exc.stderr or b""
            stderr_text = (
                stderr_raw.decode("utf-8", errors="replace")
                if isinstance(stderr_raw, bytes)
                else str(stderr_raw)
            )
            tail = "\n".join(stderr_text.strip().splitlines()[-8:])
            raise Wan22DriverError(
                f"ffmpeg exited with code {exc.returncode} while encoding {out_path}: {tail}",
                {
                    "gate": None,
                    "andon": "Wan22DriverError",
                    "clause": "wan22_ffmpeg_failed",
                    "out_mp4": str(out_path),
                    "returncode": int(exc.returncode),
                    "stderr_tail": tail,
                },
            ) from None
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise Wan22DriverError(
                f"ffmpeg failed while encoding {out_path}: {exc}",
                {
                    "gate": None,
                    "andon": "Wan22DriverError",
                    "clause": "wan22_ffmpeg_failed",
                    "out_mp4": str(out_path),
                    "error": str(exc),
                },
            ) from None
    return out_path


def run_wan22_generation(
    mode: str,
    prompt_text: str,
    *,
    output_mp4: Path,
    comfy_root: Path,
    comfy_url: str = DEFAULT_COMFY_URL,
    start_image: Path | None = None,
    width: int = 832,
    height: int = 480,
    length: int = 81,
    seed: int = 880501,
    steps: int = 4,
    split_step: int = 2,
    cfg: float = 1.0,
    shift: float | None = None,
    neg_text: str = DEFAULT_NEG_PROMPT,
    models: Wan22ModelSpec = DEFAULT_MODELS,
    cleanup_raw_frames: bool = False,
    encode_fn: Callable[[list[Path], Path, int], Path] | None = None,
    http_fn: HttpJsonFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] | None = None,
    poll_s: float = 1.5,
    settle_s: float = 2.5,
) -> dict[str, Any]:
    """Run full local Split-Expert Wan 2.2 T2V / I2V / 10s chained generation -> MP4."""
    if mode not in VALID_MODES:
        raise Wan22DriverError(
            f"unknown Wan 2.2 mode {mode!r}; expected one of {list(VALID_MODES)}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_invalid_mode",
                "mode": mode,
                "valid_modes": list(VALID_MODES),
            },
        )
    validate_wan22_frame_spec(width, height, length, steps=steps, split_step=split_step)
    if mode in ("i2v", "i2v_10s") and (start_image is None or not Path(start_image).is_file()):
        raise Wan22DriverError(
            f"mode {mode!r} requires an existing start_image file: {start_image!r}",
            {
                "gate": None,
                "andon": "Wan22DriverError",
                "clause": "wan22_missing_start_image",
                "mode": mode,
                "start_image": str(start_image) if start_image is not None else None,
            },
        )
    out_mp4 = Path(output_mp4)
    comfy_in = Path(comfy_root) / "input"
    comfy_in.mkdir(parents=True, exist_ok=True)
    wait_for_comfy(
        comfy_url,
        max_attempts=3,
        poll_s=min(poll_s, 0.5),
        http_fn=http_fn,
        sleep_fn=sleep_fn,
        progress_fn=progress_fn,
    )

    run_tag = f"wan22_{out_mp4.stem}_{int(time.time())}"
    all_frames: list[Path] = []
    total_s = 0.0

    t2v_shift = float(shift) if shift is not None else DEFAULT_T2V_SHIFT
    i2v_shift = float(shift) if shift is not None else DEFAULT_I2V_SHIFT
    if mode in ("t2v", "t2v_10s"):
        f1, t1 = run_split_t2v(
            prompt_text,
            comfy_root=comfy_root,
            comfy_url=comfy_url,
            width=width,
            height=height,
            length=length,
            seed=seed,
            tag=f"{run_tag}_p1",
            steps=steps,
            split_step=split_step,
            cfg=cfg,
            shift=t2v_shift,
            neg_text=neg_text,
            models=models,
            http_fn=http_fn,
            sleep_fn=sleep_fn,
            progress_fn=progress_fn,
            poll_s=poll_s,
            settle_s=settle_s,
        )
        if not f1:
            raise Wan22DriverError(
                f"ComfyUI produced zero image frames for {run_tag}_p1",
                {
                    "gate": None,
                    "andon": "Wan22DriverError",
                    "clause": "wan22_comfy_error",
                    "mode": mode,
                    "pass": 1,
                },
            )
        all_frames.extend(f1)
        total_s += t1
        if mode == "t2v_10s":
            b_name = f"{run_tag}_bridge.png"
            b_path = comfy_in / b_name
            shutil.copy2(f1[-1], b_path)
            try:
                f2, t2 = run_split_i2v(
                    b_name,
                    prompt_text,
                    comfy_root=comfy_root,
                    comfy_url=comfy_url,
                    width=width,
                    height=height,
                    length=length,
                    seed=seed + 1,
                    tag=f"{run_tag}_p2",
                    steps=steps,
                    split_step=split_step,
                    cfg=cfg,
                    shift=i2v_shift,
                    neg_text=neg_text,
                    models=models,
                    http_fn=http_fn,
                    sleep_fn=sleep_fn,
                    poll_s=poll_s,
                    settle_s=settle_s,
                )
            finally:
                b_path.unlink(missing_ok=True)
            if not f2:
                raise Wan22DriverError(
                    f"ComfyUI produced zero image frames for {run_tag}_p2",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_comfy_error",
                        "mode": mode,
                        "pass": 2,
                    },
                )
            all_frames.extend(f2[1:])
            total_s += t2
    else:
        src = Path(start_image)  # validated non-None & is_file above
        inp_name = f"{run_tag}_{src.name}"
        inp_path = comfy_in / inp_name
        shutil.copy2(src, inp_path)
        try:
            f1, t1 = run_split_i2v(
                inp_name,
                prompt_text,
                comfy_root=comfy_root,
                comfy_url=comfy_url,
                width=width,
                height=height,
                length=length,
                seed=seed,
                tag=f"{run_tag}_i2v",
                steps=steps,
                split_step=split_step,
                cfg=cfg,
                shift=i2v_shift,
                neg_text=neg_text,
                models=models,
                http_fn=http_fn,
                sleep_fn=sleep_fn,
                poll_s=poll_s,
                settle_s=settle_s,
            )
        finally:
            inp_path.unlink(missing_ok=True)
        if not f1:
            raise Wan22DriverError(
                f"ComfyUI produced zero image frames for {run_tag}_i2v",
                {
                    "gate": None,
                    "andon": "Wan22DriverError",
                    "clause": "wan22_comfy_error",
                    "mode": mode,
                    "pass": 1,
                },
            )
        all_frames.extend(f1)
        total_s += t1
        if mode == "i2v_10s":
            b_name = f"{run_tag}_bridge.png"
            b_path = comfy_in / b_name
            shutil.copy2(f1[-1], b_path)
            try:
                f2, t2 = run_split_i2v(
                    b_name,
                    prompt_text,
                    comfy_root=comfy_root,
                    comfy_url=comfy_url,
                    width=width,
                    height=height,
                    length=length,
                    seed=seed + 1,
                    tag=f"{run_tag}_p2",
                    steps=steps,
                    split_step=split_step,
                    cfg=cfg,
                    shift=i2v_shift,
                    neg_text=neg_text,
                    models=models,
                    http_fn=http_fn,
                    sleep_fn=sleep_fn,
                    poll_s=poll_s,
                    settle_s=settle_s,
                )
            finally:
                b_path.unlink(missing_ok=True)
            if not f2:
                raise Wan22DriverError(
                    f"ComfyUI produced zero image frames for {run_tag}_p2",
                    {
                        "gate": None,
                        "andon": "Wan22DriverError",
                        "clause": "wan22_comfy_error",
                        "mode": mode,
                        "pass": 2,
                    },
                )
            all_frames.extend(f2[1:])
            total_s += t2

    if encode_fn is not None:
        encode_fn(all_frames, out_mp4, 16)
    else:
        encode_frames_to_mp4(all_frames, out_mp4, src_fps=16)

    if cleanup_raw_frames:
        for fp in all_frames:
            fp.unlink(missing_ok=True)

    return {
        "mode": mode,
        "output_mp4": str(out_mp4),
        "raw_frames": len(all_frames),
        "duration_s": round(len(all_frames) / 16.0, 2),
        "gen_sec": round(total_s, 2),
    }
