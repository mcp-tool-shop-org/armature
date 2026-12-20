"""Pure-Python creature motion arc generator and validated shot-spec builder (no bpy).

Provides smooth C1-continuous cosine/phase-shifted quaternion trajectories for
semantic creature and vessel chains (spine, neck, tail, front_legs, wings,
hind_legs, legs, arms, tentacles, hull) and integrates with
``armature_core.shotspec.normalise_spec`` so invalid dimensions/frame counts
fail closed immediately via ``CreatureArcError(ArmatureError)`` (never bare ``assert``).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .errors import ArmatureError
from .shotspec import normalise_spec

PRESETS = (
    "idle_breathe",
    "head_look_greet",
    "creature_roar_tail_sweep",
    "wing_flare_hover",
    "serpentine_slither",
    "arachnid_skitter",
    "multi_arm_guard",
    "ship_gentle_roll",
)

CHAIN_KEYS = (
    "spine",
    "neck",
    "tail",
    "front_legs",
    "wings",
    "hind_legs",
    "legs",
    "arms",
    "tentacles",
    "hull",
)


class CreatureArcError(ArmatureError):
    """Refusal raised when creature arc parameters or shot spec inputs are invalid."""

    @property
    def clause(self) -> str | None:
        return self.evidence.get("clause") if isinstance(self.evidence, dict) else None


def _axis_angle_quat(axis: np.ndarray, angle_rad: float) -> list[float]:
    """Return unit quaternion [x, y, z, w] for a rotation around axis by angle_rad."""
    half = 0.5 * float(angle_rad)
    s = math.sin(half)
    c = math.cos(half)
    norm_a = float(np.linalg.norm(axis))
    if norm_a < 1e-12 or abs(s) < 1e-15:
        return [0.0, 0.0, 0.0, 1.0]
    u = axis / norm_a
    q = np.array([u[0] * s, u[1] * s, u[2] * s, c], dtype=np.float64)
    q /= float(np.linalg.norm(q))
    return [float(q[0]), float(q[1]), float(q[2]), float(q[3])]


def _compose_quat(q1: list[float], q2: list[float]) -> list[float]:
    """Return normalized Hamilton product q1 * q2 in [x, y, z, w] order."""
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    q = np.array(
        [
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        ],
        dtype=np.float64,
    )
    norm_q = float(np.linalg.norm(q))
    if norm_q < 1e-12:
        return [0.0, 0.0, 0.0, 1.0]
    q /= norm_q
    return [float(q[0]), float(q[1]), float(q[2]), float(q[3])]


def _envelope_c1(t: float) -> float:
    """Smooth C1 envelope starting at 0.0 with zero slope at t=0 and t=1."""
    return 0.5 * (1.0 - math.cos(2.0 * math.pi * t))


def evaluate_creature_arc(
    chains: dict[str, list[str]],
    preset: str,
    frame_count: int,
    fps: int = 16,
    amplitude: float = 1.0,
) -> dict[str, Any]:
    """Generate smooth C1-continuous quaternion trajectories [x, y, z, w] per joint.

    Guarantees exact rest identity ``[0.0, 0.0, 0.0, 1.0]`` at frame 0 and unit norm
    across every joint and frame.
    """
    if preset not in PRESETS:
        raise CreatureArcError(
            f"unknown preset {preset!r}; expected one of {list(PRESETS)}",
            {
                "gate": None,
                "andon": "CreatureArcError",
                "clause": "unknown_preset",
                "preset": preset,
                "known_presets": list(PRESETS),
            },
        )
    if not isinstance(chains, dict):
        raise CreatureArcError(
            f"chains must be a dict mapping chain names to joint lists, got {type(chains).__name__}",
            {
                "gate": None,
                "andon": "CreatureArcError",
                "clause": "invalid_chains",
                "got": type(chains).__name__,
            },
        )
    if isinstance(frame_count, bool) or not isinstance(frame_count, int) or frame_count < 2:
        raise CreatureArcError(
            f"frame_count must be an int >= 2, got {frame_count!r}",
            {
                "gate": None,
                "andon": "CreatureArcError",
                "clause": "invalid_frame_count",
                "frame_count": frame_count,
            },
        )
    if isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0:
        raise CreatureArcError(
            f"fps must be a positive int, got {fps!r}",
            {
                "gate": None,
                "andon": "CreatureArcError",
                "clause": "invalid_fps",
                "fps": fps,
            },
        )
    if (
        isinstance(amplitude, bool)
        or not isinstance(amplitude, (int, float))
        or not math.isfinite(float(amplitude))
        or float(amplitude) < 0.0
    ):
        raise CreatureArcError(
            f"amplitude must be a finite number >= 0, got {amplitude!r}",
            {
                "gate": None,
                "andon": "CreatureArcError",
                "clause": "invalid_amplitude",
                "amplitude": repr(amplitude),
            },
        )

    amp = float(amplitude)
    axis_x = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    axis_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    axis_z = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    has_hull = bool(chains.get("hull"))

    trajectories: dict[str, list[list[float]]] = {}

    for chain_name in CHAIN_KEYS:
        joints = list(chains.get(chain_name) or [])
        n_seg = len(joints)
        for idx, joint_name in enumerate(joints):
            # Phase offset increases down multi-segment chains for travelling wave feel
            phase = idx * 0.65
            seg_weight = 1.0 + 0.15 * (idx / max(1, n_seg))
            side_sign = -1.0 if ("_r" in joint_name.lower() or joint_name.lower().endswith(".r")) else 1.0
            frames: list[list[float]] = []

            for f in range(frame_count):
                if f == 0 or (preset in ("serpentine_slither", "arachnid_skitter", "multi_arm_guard", "ship_gentle_roll") and f == frame_count - 1):
                    frames.append([0.0, 0.0, 0.0, 1.0])
                    continue
                t = f / float(frame_count - 1)
                env = _envelope_c1(t)

                if preset == "idle_breathe":
                    if chain_name == "spine":
                        axis, ang = axis_x, math.radians(3.5) * amp * env * seg_weight
                    elif chain_name == "neck":
                        axis, ang = axis_x, math.radians(-2.0) * amp * env
                    elif chain_name == "tail":
                        axis, ang = axis_y, math.radians(4.0) * amp * env * math.sin(2.0 * math.pi * t - phase)
                    elif chain_name == "wings":
                        axis, ang = axis_z, math.radians(2.5) * amp * env * side_sign
                    else:
                        axis, ang = axis_x, 0.0
                    frames.append(_axis_angle_quat(axis, ang))

                elif preset == "head_look_greet":
                    if chain_name == "neck":
                        axis, ang = axis_y, math.radians(18.0) * amp * env * seg_weight
                    elif chain_name == "spine":
                        axis, ang = axis_y, math.radians(6.0) * amp * env
                    elif chain_name == "tail":
                        axis, ang = axis_y, math.radians(10.0) * amp * env * math.sin(2.0 * math.pi * t - phase)
                    elif chain_name == "front_legs":
                        axis, ang = axis_x, math.radians(4.0) * amp * env * side_sign
                    else:
                        axis, ang = axis_z, math.radians(3.0) * amp * env * side_sign
                    frames.append(_axis_angle_quat(axis, ang))

                elif preset == "creature_roar_tail_sweep":
                    if chain_name == "spine":
                        axis, ang = axis_x, math.radians(-12.0) * amp * env * seg_weight
                    elif chain_name == "neck":
                        axis, ang = axis_x, math.radians(-16.0) * amp * env * seg_weight
                    elif chain_name == "tail":
                        # Travelling wave across tail segments
                        wave = math.sin(2.0 * math.pi * t - phase)
                        axis, ang = axis_y, math.radians(24.0) * amp * env * wave * seg_weight
                    elif chain_name == "wings":
                        axis, ang = axis_z, math.radians(18.0) * amp * env * side_sign
                    else:
                        axis, ang = axis_x, math.radians(8.0) * amp * env * side_sign
                    frames.append(_axis_angle_quat(axis, ang))

                elif preset == "wing_flare_hover":
                    if chain_name == "wings":
                        flap = math.sin(4.0 * math.pi * t - 0.35 * idx)
                        axis, ang = axis_z, math.radians(32.0) * amp * env * flap * side_sign
                    elif chain_name == "spine":
                        axis, ang = axis_x, math.radians(5.0) * amp * env * math.sin(4.0 * math.pi * t)
                    elif chain_name == "tail":
                        axis, ang = axis_x, math.radians(12.0) * amp * env * math.sin(4.0 * math.pi * t - phase)
                    elif chain_name == "neck":
                        axis, ang = axis_x, math.radians(-6.0) * amp * env
                    else:
                        axis, ang = axis_x, math.radians(10.0) * amp * env
                    frames.append(_axis_angle_quat(axis, ang))

                elif preset == "serpentine_slither":
                    if chain_name in ("spine", "tail"):
                        wave = math.sin(4.0 * math.pi * t - phase)
                        axis, ang = axis_y, math.radians(18.0) * amp * env * wave * seg_weight
                        frames.append(_axis_angle_quat(axis, ang))
                    elif chain_name == "neck":
                        sway = math.sin(4.0 * math.pi * t - 0.5 * phase)
                        q_sway = _axis_angle_quat(axis_y, math.radians(8.0) * amp * env * sway)
                        q_roll = _axis_angle_quat(axis_z, math.radians(4.0) * amp * env * math.cos(2.0 * math.pi * t))
                        frames.append(_compose_quat(q_sway, q_roll))
                    else:
                        frames.append([0.0, 0.0, 0.0, 1.0])

                elif preset == "arachnid_skitter":
                    if chain_name in ("legs", "front_legs", "hind_legs"):
                        parity_phase = (math.pi if (idx % 2 == 1) else 0.0) + (0.5 * math.pi if side_sign < 0 else 0.0)
                        stride = math.sin(6.0 * math.pi * t + parity_phase + 0.25 * idx)
                        frames.append(_axis_angle_quat(axis_x, math.radians(16.0) * amp * env * stride))
                    elif chain_name == "spine":
                        bob = math.sin(6.0 * math.pi * t)
                        frames.append(_axis_angle_quat(axis_x, math.radians(3.5) * amp * env * bob))
                    elif chain_name == "tentacles":
                        sway = math.sin(4.0 * math.pi * t - phase)
                        frames.append(_axis_angle_quat(axis_y, math.radians(10.0) * amp * env * sway * side_sign))
                    else:
                        frames.append([0.0, 0.0, 0.0, 1.0])

                elif preset == "multi_arm_guard":
                    if chain_name == "arms":
                        arm_phase = 0.55 * idx
                        sweep = math.sin(2.0 * math.pi * t - arm_phase)
                        q_sweep = _axis_angle_quat(axis_z, math.radians(22.0) * amp * env * sweep * side_sign)
                        q_guard = _axis_angle_quat(axis_x, math.radians(-12.0) * amp * env * seg_weight)
                        frames.append(_compose_quat(q_sweep, q_guard))
                    elif chain_name == "spine":
                        frames.append(_axis_angle_quat(axis_x, math.radians(5.0) * amp * env * seg_weight))
                    elif chain_name == "neck":
                        frames.append(_axis_angle_quat(axis_x, math.radians(-4.0) * amp * env))
                    else:
                        frames.append([0.0, 0.0, 0.0, 1.0])

                else:  # ship_gentle_roll
                    if chain_name == "hull" or (chain_name == "spine" and not has_hull):
                        roll_ang = math.radians(7.0) * amp * env * math.sin(2.0 * math.pi * t - 0.15 * idx)
                        pitch_ang = math.radians(2.5) * amp * env * math.sin(4.0 * math.pi * t - 0.15 * idx)
                        q_roll = _axis_angle_quat(axis_z, roll_ang)
                        q_pitch = _axis_angle_quat(axis_x, pitch_ang)
                        frames.append(_compose_quat(q_roll, q_pitch))
                    else:
                        frames.append([0.0, 0.0, 0.0, 1.0])

            trajectories[joint_name] = frames

    return {
        "preset": preset,
        "frame_count": frame_count,
        "fps": fps,
        "amplitude": amp,
        "joint_count": len(trajectories),
        "trajectories": trajectories,
    }


def build_creature_shot_spec(
    name: str,
    asset_path: str,
    asset_sha256: str,
    frame_count: int = 17,
    fps: int = 16,
    width: int = 640,
    height: int = 480,
    azimuth_start_deg: float = 225.0,
    azimuth_sweep_deg: float = 45.0,
    channels: tuple[str, ...] = ("depth", "normal", "mask", "edge"),
    generator: str = "wan-vace",
) -> dict[str, Any]:
    """Build and validate a per-frame creature shot spec through shotspec.normalise_spec."""
    raw_spec = {
        "spec_version": 1,
        "name": name,
        "generator": generator,
        "asset": {
            "path": asset_path,
            "sha256": asset_sha256,
        },
        "resolution": {
            "width": width,
            "height": height,
        },
        "frames": {
            "count": frame_count,
            "fps": fps,
        },
        "channels": list(channels),
        "subject": {
            "animation": "per_frame",
        },
        "camera": {
            "type": "orbit",
            "azimuth_start_deg": azimuth_start_deg,
            "azimuth_sweep_deg": azimuth_sweep_deg,
        },
    }
    return normalise_spec(raw_spec)
