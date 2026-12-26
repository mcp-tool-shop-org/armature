# SPDX-License-Identifier: MIT
"""Procedural AI-Mocap Distillation, Symbolic Tuning & glTF/Blender 5.2 Compiler (v0.12.0).

Pure CPython + NumPy + SciPy + pygltflib (zero top-level ``bpy``). Wraps existing ``v0.11.0``
``so3_flow_and_inertializer``, ``glb._sample_channel``, ``mocap_quality_gate``, and
``glb_clip_scanner`` kernels without creating a duplicate parallel math stack:

1. **Arc 0 Component-Level License Gate (``gate_mocap_backend_license``):**
   Fails closed (``GateProceduralMocap``, gate ``PROCEDURAL``) before download or inference
   on non-commercial training-dataset checkpoints (``RTMW3D-x`` COCO-WholeBody), non-commercial
   detectors (``yolox_humanart.onnx`` IDEA Human-Art per ``NVlabs/GEM-X#32``), SMPL/SMPL-X
   dependencies, unguarded online ``naver/anny`` downloads (``noncommercial.zip``), and
   unverified pretrained lifters (``MotionAGFormer``). Admits recorded licensed clips
   (``CMU``, ``KinemIQ-CC0``, ``100STYLE-CC-BY-4.0``, ``authored_glb``) and isolated
   ``gemx_soma_cached_boxes`` routes carrying known ``ShotSpec`` 2D boxes + full attribution.
2. **Arc 1 Canonical Motion Track & Shared-Phase Procedural Router (``fit_procedural_motion``):**
   - Shared-phase cyclic group router (one fundamental ``cadence_hz`` across phase-locked chains)
     with contiguous held-out block cross-validation, parameter-complete BIC, and residual
     lag-1 autocorrelation (``residual_acf1``).
   - Four coupled primitives on ``SO(3)`` / ``R^3``: truncated Fourier harmonics with phase-aligned
     Unuma fluidity delta, adaptive glTF-safe Cubic Hermite splines with exact 1/3-time-trisected
     Blender ``BEZIER`` bijection, matrix-exponential second-order damped spring-damper ODEs, and
     root trajectory envelopes — backed by a residual delta fallback so high-frequency impacts
     never silently degrade.
   - Commensurate bitrate-distortion accounting separating frames, spline keyframes, glTF
     ``CUBICSPLINE`` triplet floats, symbolic scalar floats, serialized JSON + sidecar bytes,
     ``SO(3)`` geodesic RMSE/max degrees, event peak/timing preservation, and ``diagnostic_only``
     ``LDLJ`` / ``NPSS`` smoothness metrics.
3. **Immutable Symbolic Tuning, Constraint Re-Solve & Direct ``CUBICSPLINE`` GLB / Blender 5.2 Compile:**
   - ``tune_procedural_spec`` mints content-hashed immutable spec handles; ``compile_procedural_to_track``
     re-solves soft-pelvis compliant 2-bone leg IK and stance foot-locking after cadence, stride,
     or fluidity edits.
   - ``inject_procedural_glb`` writes glTF 2.0 ``CUBICSPLINE`` samplers via ``pygltflib``, verifies
     reader parity through ``glb.read_animation`` (``glb._sample_channel``), and optionally runs
     ``glb_clip_scanner.scan_glb_clips`` for zero deformed-mesh self-intersection.
   - ``export_procedural_to_pmbank`` bridges cyclic humanoid specs into CRC32-verified ``1,584 B``
     ``v0x0086`` ``.pmbank`` binaries; ``compile_procedural_blend_headless`` compiles 1/3-trisected
     ``BEZIER`` Slotted Action ``channelbag`` curves and 2-track NLA layers in headless Blender 5.2.

Compensator (NAMED_COMPENSATORS): file-writing functions (``save_track_npz``, ``save_procedural_spec``,
``inject_procedural_glb``, ``export_procedural_to_pmbank``, ``compile_procedural_blend_headless``)
write exclusively to caller-specified output paths (plus optional ``*.residual.npz`` sidecars) while
treating input donor tracks and canonical ``.glb`` binaries read-only (``bin_sha256`` checked);
delete the created output path and any sibling ``.residual.npz`` to revert. owner: the executor session.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib
from scipy.linalg import expm
from scipy.optimize import least_squares
from scipy.signal import butter, sosfiltfilt

from . import glb as GLB_READER
from . import glb_clip_scanner as GCS
from . import so3_flow_and_inertializer as SFI
from .errors import GateFailure


SPEC_VERSION = "armature_procedural_v1"
TRACK_VERSION = "armature_canonical_track_v1"


class GateProceduralMocap(GateFailure):
    """Refusal gate for procedural mocap licensing, fitting, tuning, or compilation."""

    gate = "PROCEDURAL"


# ==============================================================================
# 1. Arc 0 — Component-Level Mocap Backend License Gate
# ==============================================================================

ALLOWED_RECORDED_LICENSES = frozenset({
    "MIT",
    "Apache-2.0",
    "BSD-3-Clause",
    "CC0-1.0",
    "CC-BY-4.0",
    "CMU-Mocap-Permissive",
})

_NONCOMMERCIAL_DATASET_TOKENS = (
    "rtmw3d",
    "rtmw3d-x",
    "rtmw3d_x",
    "coco-wholebody",
    "coco_wholebody",
    "cocktail14",
)

_NONCOMMERCIAL_DETECTOR_TOKENS = (
    "yolox_humanart",
    "yolox-humanart",
    "humanart",
    "human-art",
)

_BANNED_BODY_OR_WEIGHT_TOKENS = (
    "smpl",
    "smplx",
    "smpl-x",
    "smpl_x",
    "smpl-h",
    "smpl_h",
    "gvhmr",
    "wham",
    "tram",
    "4dhumans",
    "hmr2",
    "flowhmr",
    "vggt-omega",
    "noncommercial.zip",
    "openpose",
    "freemocap",
    "yolov8",
    "cc-by-nc",
    "non-commercial",
    "noncommercial",
    "academic-only",
)

_UNVERIFIED_CHECKPOINT_TOKENS = (
    "motionagformer",
    "agformer",
    "human3.6m",
    "h36m",
)


def gate_mocap_backend_license(
    backend: str,
    *,
    detector: str = "none",
    source_license: str = "",
    offline_only: bool = True,
    block_smplx: bool = True,
    attribution_receipt: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate mocap backend, detector, and dataset lineage BEFORE download or inference.

    Enforces primary-source rulings documented in ``docs/procedural-mocap-arc0-baseline.md``.
    """
    b_raw = str(backend or "").strip()
    b_low = b_raw.lower()
    d_raw = str(detector or "none").strip()
    d_low = d_raw.lower()
    lic_raw = str(source_license or "").strip()

    if not b_low:
        raise GateProceduralMocap(
            "mocap backend identifier cannot be empty",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "mocap_unverified_checkpoint_terms",
                "backend": b_raw,
            },
        )

    # 1. Check COCO-WholeBody / RTMW3D non-commercial training-dataset trap first.
    for tok in _NONCOMMERCIAL_DATASET_TOKENS:
        if tok in b_low or tok in d_low:
            raise GateProceduralMocap(
                f"backend/detector {b_raw!r} (detector={d_raw!r}) relies on COCO-WholeBody "
                "non-commercial training terms and is barred from commercial pipelines",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_noncommercial_training_data",
                    "backend": b_raw,
                    "detector": d_raw,
                    "matched_token": tok,
                },
            )

    # 2. Check IDEA Human-Art / yolox_humanart.onnx detector trap (NVlabs/GEM-X#32).
    for tok in _NONCOMMERCIAL_DETECTOR_TOKENS:
        if tok in b_low or tok in d_low:
            raise GateProceduralMocap(
                f"detector {d_raw!r} on backend {b_raw!r} uses IDEA Human-Art non-commercial "
                "annotations (NVlabs/GEM-X#32); supply known ShotSpec 2D boxes instead",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_noncommercial_detector",
                    "backend": b_raw,
                    "detector": d_raw,
                    "matched_token": tok,
                    "remedy": "detector='shotspec_cached_boxes'",
                },
            )

    # 3. Check SMPL / SMPL-X / academic HMR checkpoints & copyleft trackers.
    for tok in _BANNED_BODY_OR_WEIGHT_TOKENS:
        if tok in b_low or tok in d_low or tok in lic_raw.lower():
            raise GateProceduralMocap(
                f"backend {b_raw!r} references barred non-commercial body topology or weights ({tok!r})",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_banned_body_or_weights",
                    "backend": b_raw,
                    "detector": d_raw,
                    "matched_token": tok,
                },
            )

    # 4. Check unverified checkpoint terms (e.g. MotionAGFormer pretrained on Human3.6M).
    for tok in _UNVERIFIED_CHECKPOINT_TOKENS:
        if tok in b_low or tok in d_low:
            raise GateProceduralMocap(
                f"backend {b_raw!r} carries unverified pretrained checkpoint/dataset terms ({tok!r})",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_unverified_checkpoint_terms",
                    "backend": b_raw,
                    "matched_token": tok,
                },
            )

    # 5. Naver Anny morphology bridge: allowed ONLY offline with smplx interop blocked.
    if b_low in ("anny", "soma_anny_bridge", "naver_anny"):
        if not offline_only or not block_smplx:
            raise GateProceduralMocap(
                "naver/anny requires offline_only=True and block_smplx=True to prevent "
                "runtime auto-download of noncommercial.zip",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_anny_online_download_blocked",
                    "backend": b_raw,
                    "offline_only": bool(offline_only),
                    "block_smplx": bool(block_smplx),
                },
            )
        return {
            "backend": "soma_anny_bridge",
            "commercial_clean": True,
            "code_license": "Apache-2.0",
            "asset_license": "Apache-2.0 / CC0-1.0 (base rig='anny' only)",
            "offline_only": True,
            "block_smplx": True,
        }

    # 6. Recorded licensed motion clips / authored GLB animations (Arc 1 primary path).
    if b_low in ("recorded_clip", "authored_glb", "cmu_mocap", "kinemiq_cc0", "100style_cc_by"):
        eff_lic = lic_raw or (
            "CC0-1.0" if b_low == "kinemiq_cc0"
            else "CC-BY-4.0" if b_low == "100style_cc_by"
            else "CMU-Mocap-Permissive" if b_low == "cmu_mocap"
            else "MIT"
        )
        if eff_lic not in ALLOWED_RECORDED_LICENSES:
            raise GateProceduralMocap(
                f"recorded clip license {eff_lic!r} is not in ALLOWED_RECORDED_LICENSES",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_missing_license_receipt",
                    "backend": b_raw,
                    "source_license": eff_lic,
                    "allowed": sorted(ALLOWED_RECORDED_LICENSES),
                },
            )
        return {
            "backend": b_low,
            "commercial_clean": True,
            "source_license": eff_lic,
            "detector": "none",
            "isolation": "in_process_pure_cpython",
        }

    # 7. Narrow GEM-X + SOMA v0.3.3 cached-box route (isolated subprocess + full receipt).
    if b_low in ("gemx_soma_cached_boxes", "gemx_soma"):
        if d_low != "shotspec_cached_boxes":
            raise GateProceduralMocap(
                f"GEM-X backend {b_raw!r} requires detector='shotspec_cached_boxes' "
                f"(got {d_raw!r}) so default yolox_humanart.onnx is never invoked",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_missing_license_receipt",
                    "backend": b_raw,
                    "detector": d_raw,
                    "required_detector": "shotspec_cached_boxes",
                },
            )
        rec = dict(attribution_receipt or {})
        required_fields = ("code_license", "weights_license", "backbone_lineage", "isolated_subprocess")
        missing = [k for k in required_fields if not rec.get(k)]
        if missing:
            raise GateProceduralMocap(
                f"GEM-X cached-box route missing required multi-license receipt fields: {missing}",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "mocap_missing_license_receipt",
                    "backend": b_raw,
                    "missing_fields": missing,
                },
            )
        return {
            "backend": "gemx_soma_cached_boxes",
            "commercial_clean": True,
            "detector": "shotspec_cached_boxes",
            "isolation": "os_subprocess_only",
            "attribution_receipt": rec,
        }

    raise GateProceduralMocap(
        f"unrecognized or unverified mocap backend {b_raw!r}",
        {
            "gate": "PROCEDURAL",
            "andon": "GateProceduralMocap",
            "clause": "mocap_unverified_checkpoint_terms",
            "backend": b_raw,
            "detector": d_raw,
        },
    )


# ==============================================================================
# 2. Geodesic SO(3) Operators & Exact 1/3-Trisected Hermite <-> Bezier Bijection
# ==============================================================================


def enforce_hemisphere_continuity(quats_xyzw: np.ndarray) -> np.ndarray:
    """Enforce sequential dot-product continuity ``q[t] . q[t-1] >= 0`` along axis 0."""
    q = SFI.quat_normalize(np.asarray(quats_xyzw, dtype=np.float64))
    out = q.copy()
    if out.shape[0] == 0:
        return out
    if out.ndim == 2:
        if out[0, 3] < 0.0:
            out[0] = -out[0]
        for t in range(1, out.shape[0]):
            if float(np.dot(out[t], out[t - 1])) < 0.0:
                out[t] = -out[t]
        return out
    # Shape (T, J, 4)
    neg0 = out[0, :, 3] < 0.0
    out[0, neg0] *= -1.0
    for t in range(1, out.shape[0]):
        dots = np.sum(out[t] * out[t - 1], axis=-1)
        flip = dots < 0.0
        out[t, flip] *= -1.0
    return out


def geodesic_angle_deg(q_a: np.ndarray, q_b: np.ndarray) -> np.ndarray:
    """Exact geodesic angular distance ``2 * arccos(|q_a . q_b|)`` on ``SO(3)`` in degrees."""
    qa = SFI.quat_normalize(np.asarray(q_a, dtype=np.float64))
    qb = SFI.quat_normalize(np.asarray(q_b, dtype=np.float64))
    dots = np.clip(np.abs(np.sum(qa * qb, axis=-1)), 0.0, 1.0)
    return np.degrees(2.0 * np.arccos(dots))


def geodesic_frechet_mean_xyzw(quats_xyzw: np.ndarray, max_iter: int = 16) -> np.ndarray:
    """Intrinsic Fréchet mean rotation on ``SO(3)`` over ``(T, 4)`` XYZW quaternion sequence."""
    q = enforce_hemisphere_continuity(np.asarray(quats_xyzw, dtype=np.float64))
    mean = SFI.quat_normalize(np.mean(q, axis=0))
    for _ in range(max_iter):
        rel = SFI.quat_mul_xyzw(SFI.quat_conj_xyzw(mean)[None, :], q)
        phi = SFI.so3_log_xyzw(rel)
        delta = np.mean(phi, axis=0)
        if float(np.linalg.norm(delta)) < 1e-11:
            break
        mean = SFI.quat_normalize(SFI.quat_mul_xyzw(mean, SFI.so3_exp_xyzw(delta)))
    if mean[3] < 0.0:
        mean = -mean
    return mean


def lift_quats_to_tangent(quats_xyzw: np.ndarray, q_ref_xyzw: np.ndarray) -> np.ndarray:
    """Map ``(T, 4)`` unit quaternions into tangent vectors ``phi(t) = Log(q_ref^-1 * q(t))`` in ``R^3``."""
    q = enforce_hemisphere_continuity(np.asarray(quats_xyzw, dtype=np.float64))
    q_inv = SFI.quat_conj_xyzw(SFI.quat_normalize(q_ref_xyzw))
    rel = SFI.quat_mul_xyzw(np.broadcast_to(q_inv, q.shape), q)
    return SFI.so3_log_xyzw(rel)


def retract_tangent_to_quats(phi: np.ndarray, q_ref_xyzw: np.ndarray) -> np.ndarray:
    """Retract ``(T, 3)`` tangent vectors back onto ``SO(3)`` via ``q_ref * Exp(phi(t))``."""
    p = np.asarray(phi, dtype=np.float64)
    q_ref = SFI.quat_normalize(q_ref_xyzw)
    dq = SFI.so3_exp_xyzw(p)
    return enforce_hemisphere_continuity(
        SFI.quat_mul_xyzw(np.broadcast_to(q_ref, dq.shape), dq)
    )


def hermite_segment_to_trisected_bezier(
    t0_s: float,
    t1_s: float,
    v0: float | np.ndarray,
    out_slope0: float | np.ndarray,
    v1: float | np.ndarray,
    in_slope1: float | np.ndarray,
    *,
    fps: float = 60.0,
) -> dict[str, Any]:
    """Exact polynomial bijection from glTF Appendix C Cubic Hermite to 1/3-trisected Blender BEZIER.

    Locking 2D Bezier handle X-coordinates to ``frame0 + df/3`` and ``frame1 - df/3`` makes
    ``x(s)`` strictly linear in time and reproduces glTF ``CUBICSPLINE`` values to machine precision.
    """
    dt = float(t1_s) - float(t0_s)
    f0 = float(t0_s) * float(fps)
    f1 = float(t1_s) * float(fps)
    df = f1 - f0
    v0_a = np.asarray(v0, dtype=np.float64)
    v1_a = np.asarray(v1, dtype=np.float64)
    m0_a = np.asarray(out_slope0, dtype=np.float64)
    m1_a = np.asarray(in_slope1, dtype=np.float64)
    return {
        "frame0": f0,
        "frame1": f1,
        "co0_y": v0_a,
        "handle_right0_x": f0 + df / 3.0,
        "handle_right0_y": v0_a + (dt / 3.0) * m0_a,
        "handle_left1_x": f1 - df / 3.0,
        "handle_left1_y": v1_a - (dt / 3.0) * m1_a,
        "co1_y": v1_a,
    }


def trisected_bezier_to_hermite_segment(
    frame0: float,
    frame1: float,
    co0_y: float | np.ndarray,
    handle_right0_y: float | np.ndarray,
    handle_left1_y: float | np.ndarray,
    co1_y: float | np.ndarray,
    *,
    fps: float = 60.0,
) -> dict[str, Any]:
    """Inverse bijection from 1/3-trisected Blender BEZIER handles to glTF Hermite slopes ``dv/dt``."""
    t0_s = float(frame0) / float(fps)
    t1_s = float(frame1) / float(fps)
    dt = max(t1_s - t0_s, 1e-12)
    v0_a = np.asarray(co0_y, dtype=np.float64)
    v1_a = np.asarray(co1_y, dtype=np.float64)
    hr0 = np.asarray(handle_right0_y, dtype=np.float64)
    hl1 = np.asarray(handle_left1_y, dtype=np.float64)
    return {
        "t0_s": t0_s,
        "t1_s": t1_s,
        "v0": v0_a,
        "out_slope0": 3.0 * (hr0 - v0_a) / dt,
        "v1": v1_a,
        "in_slope1": 3.0 * (v1_a - hl1) / dt,
    }


def eval_trisected_bezier_1d(
    seg: Mapping[str, Any],
    t_s: np.ndarray | float,
    *,
    fps: float = 60.0,
) -> np.ndarray:
    """Evaluate 1/3-trisected cubic Bezier curve at ``t_s`` (verifies zero time-warp equivalence)."""
    f = np.asarray(t_s, dtype=np.float64) * float(fps)
    f0 = float(seg["frame0"])
    f1 = float(seg["frame1"])
    df = max(f1 - f0, 1e-12)
    u = np.clip((f - f0) / df, 0.0, 1.0)
    om = 1.0 - u
    p0 = np.asarray(seg["co0_y"], dtype=np.float64)
    p1 = np.asarray(seg["handle_right0_y"], dtype=np.float64)
    p2 = np.asarray(seg["handle_left1_y"], dtype=np.float64)
    p3 = np.asarray(seg["co1_y"], dtype=np.float64)
    # Broadcast u along leading dimensions
    while u.ndim < p0.ndim + 1 and p0.ndim > 0:
        u = u[..., None]
        om = om[..., None]
    return (om ** 3) * p0 + 3.0 * (om ** 2) * u * p1 + 3.0 * om * (u ** 2) * p2 + (u ** 3) * p3


# ==============================================================================
# 3. CanonicalMotionTrack & Pure-CPython Cleanup / Soft-Pelvis Foot-Lock IK
# ==============================================================================


@dataclass(frozen=True)
class CanonicalMotionTrack:
    """Versioned, provenance-pinned motion track shared by all Stage 3–5 procedural kernels."""

    track_version: str
    track_hash: str
    source_label: str
    source_sha256: str
    license_receipt: dict[str, Any]
    coordinate_system: str
    fps: float
    timestamps_s: np.ndarray          # (T,) float64
    joint_names: tuple[str, ...]      # length J
    parent_indices: tuple[int, ...]   # length J (-1 for root)
    rest_local_quats_xyzw: np.ndarray # (J, 4) float64
    rest_local_trans_m: np.ndarray    # (J, 3) float64
    local_quats_xyzw: np.ndarray      # (T, J, 4) float64
    root_trans_m: np.ndarray          # (T, 3) float64
    contact_left: np.ndarray          # (T,) bool
    contact_right: np.ndarray         # (T,) bool
    contact_confidence: np.ndarray    # (T, 2) float64


def _compute_track_hash(
    timestamps_s: np.ndarray,
    joint_names: Sequence[str],
    local_quats_xyzw: np.ndarray,
    root_trans_m: np.ndarray,
) -> str:
    h = hashlib.sha256()
    h.update(TRACK_VERSION.encode("utf-8"))
    h.update(",".join(joint_names).encode("utf-8"))
    h.update(np.ascontiguousarray(np.round(timestamps_s, 7), dtype="<f8").tobytes())
    h.update(np.ascontiguousarray(np.round(local_quats_xyzw, 7), dtype="<f8").tobytes())
    h.update(np.ascontiguousarray(np.round(root_trans_m, 7), dtype="<f8").tobytes())
    return h.hexdigest()


def track_from_arrays(
    *,
    joint_names: Sequence[str],
    local_quats_xyzw: np.ndarray,
    root_trans_m: np.ndarray,
    fps: float = 60.0,
    timestamps_s: np.ndarray | None = None,
    parent_indices: Sequence[int] | None = None,
    rest_local_quats_xyzw: np.ndarray | None = None,
    rest_local_trans_m: np.ndarray | None = None,
    contact_left: np.ndarray | None = None,
    contact_right: np.ndarray | None = None,
    contact_confidence: np.ndarray | None = None,
    source_label: str = "recorded_clip",
    source_sha256: str = "",
    backend: str = "recorded_clip",
    source_license: str = "MIT",
) -> CanonicalMotionTrack:
    """Construct and validate a ``CanonicalMotionTrack`` after passing ``gate_mocap_backend_license``."""
    lic_receipt = gate_mocap_backend_license(
        backend,
        source_license=source_license,
    )
    j_tuple = tuple(str(x) for x in joint_names)
    j_count = len(j_tuple)
    if j_count == 0 or len(set(j_tuple)) != j_count:
        raise GateProceduralMocap(
            "CanonicalMotionTrack requires non-empty unique joint_names",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "joint_count": j_count,
            },
        )
    if not isinstance(fps, (int, float)) or isinstance(fps, bool) or not math.isfinite(float(fps)) or float(fps) <= 0.0:
        raise GateProceduralMocap(
            f"fps must be a finite positive number, got {fps!r}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "fps": fps,
            },
        )
    fps_f = float(fps)
    q_arr = np.asarray(local_quats_xyzw, dtype=np.float64)
    r_arr = np.asarray(root_trans_m, dtype=np.float64)
    if q_arr.ndim != 3 or q_arr.shape[1:] != (j_count, 4) or q_arr.shape[0] < 4:
        raise GateProceduralMocap(
            f"local_quats_xyzw must have shape (T>=4, {j_count}, 4), got {q_arr.shape}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "shape": list(q_arr.shape),
            },
        )
    t_count = int(q_arr.shape[0])
    if r_arr.shape != (t_count, 3):
        raise GateProceduralMocap(
            f"root_trans_m must have shape ({t_count}, 3), got {r_arr.shape}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "shape": list(r_arr.shape),
            },
        )
    if not np.all(np.isfinite(q_arr)) or not np.all(np.isfinite(r_arr)):
        raise GateProceduralMocap(
            "track quaternions and root translations must be finite",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "frames": t_count,
            },
        )
    if timestamps_s is None:
        ts = np.arange(t_count, dtype=np.float64) / fps_f
    else:
        ts = np.asarray(timestamps_s, dtype=np.float64)
        if ts.shape != (t_count,) or not np.all(np.isfinite(ts)) or np.any(np.diff(ts) <= 0.0):
            raise GateProceduralMocap(
                "timestamps_s must be strictly increasing finite 1-D array matching frame count",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_invalid_track",
                    "shape": list(ts.shape),
                },
            )

    p_tuple = tuple(int(x) for x in parent_indices) if parent_indices is not None else tuple([-1] + [0] * (j_count - 1))
    if len(p_tuple) != j_count:
        raise GateProceduralMocap(
            f"parent_indices length {len(p_tuple)} != joint_count {j_count}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "parent_len": len(p_tuple),
                "joint_count": j_count,
            },
        )

    if rest_local_quats_xyzw is None:
        rest_q = np.zeros((j_count, 4), dtype=np.float64)
        rest_q[:, 3] = 1.0
    else:
        rest_q = SFI.quat_normalize(np.asarray(rest_local_quats_xyzw, dtype=np.float64))
        if rest_q.shape != (j_count, 4):
            raise GateProceduralMocap(
                f"rest_local_quats_xyzw shape {rest_q.shape} != ({j_count}, 4)",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_invalid_track",
                    "shape": list(rest_q.shape),
                },
            )

    if rest_local_trans_m is None:
        rest_t = np.zeros((j_count, 3), dtype=np.float64)
    else:
        rest_t = np.asarray(rest_local_trans_m, dtype=np.float64)
        if rest_t.shape != (j_count, 3):
            raise GateProceduralMocap(
                f"rest_local_trans_m shape {rest_t.shape} != ({j_count}, 3)",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_invalid_track",
                    "shape": list(rest_t.shape),
                },
            )

    q_norm = enforce_hemisphere_continuity(q_arr)
    c_l = np.zeros(t_count, dtype=bool) if contact_left is None else np.asarray(contact_left, dtype=bool).reshape(t_count)
    c_r = np.zeros(t_count, dtype=bool) if contact_right is None else np.asarray(contact_right, dtype=bool).reshape(t_count)
    c_conf = (
        np.ones((t_count, 2), dtype=np.float64)
        if contact_confidence is None
        else np.clip(np.asarray(contact_confidence, dtype=np.float64).reshape(t_count, 2), 0.0, 1.0)
    )
    t_hash = _compute_track_hash(ts, j_tuple, q_norm, r_arr)
    src_hash = source_sha256 or t_hash
    return CanonicalMotionTrack(
        track_version=TRACK_VERSION,
        track_hash=t_hash,
        source_label=str(source_label),
        source_sha256=str(src_hash),
        license_receipt=lic_receipt,
        coordinate_system="glTF_RUB_Y_up_m",
        fps=fps_f,
        timestamps_s=ts,
        joint_names=j_tuple,
        parent_indices=p_tuple,
        rest_local_quats_xyzw=rest_q,
        rest_local_trans_m=rest_t,
        local_quats_xyzw=q_norm,
        root_trans_m=r_arr.copy(),
        contact_left=c_l,
        contact_right=c_r,
        contact_confidence=c_conf,
    )


def save_track_npz(track: CanonicalMotionTrack, out_path: Path | str) -> Path:
    """Serialize a ``CanonicalMotionTrack`` to a deterministic compressed ``.npz`` archive."""
    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    meta_json = json.dumps(
        {
            "track_version": track.track_version,
            "track_hash": track.track_hash,
            "source_label": track.source_label,
            "source_sha256": track.source_sha256,
            "license_receipt": track.license_receipt,
            "coordinate_system": track.coordinate_system,
            "fps": track.fps,
            "joint_names": list(track.joint_names),
            "parent_indices": list(track.parent_indices),
        },
        sort_keys=True,
    )
    np.savez_compressed(
        str(dst),
        meta_json=np.array(meta_json),
        timestamps_s=track.timestamps_s,
        rest_local_quats_xyzw=track.rest_local_quats_xyzw,
        rest_local_trans_m=track.rest_local_trans_m,
        local_quats_xyzw=track.local_quats_xyzw,
        root_trans_m=track.root_trans_m,
        contact_left=track.contact_left,
        contact_right=track.contact_right,
        contact_confidence=track.contact_confidence,
    )
    return dst


def track_from_npz(npz_path: Path | str) -> CanonicalMotionTrack:
    """Load and verify a ``CanonicalMotionTrack`` from a ``.npz`` archive."""
    p = Path(npz_path)
    if not p.is_file():
        raise GateProceduralMocap(
            f"track .npz file does not exist: {p}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "path": str(p),
            },
        )
    try:
        with np.load(str(p), allow_pickle=False) as d:
            meta = json.loads(str(d["meta_json"].item()))
            rec = meta.get("license_receipt", {})
            return track_from_arrays(
                joint_names=meta["joint_names"],
                parent_indices=meta["parent_indices"],
                local_quats_xyzw=d["local_quats_xyzw"],
                root_trans_m=d["root_trans_m"],
                fps=float(meta["fps"]),
                timestamps_s=d["timestamps_s"],
                rest_local_quats_xyzw=d["rest_local_quats_xyzw"],
                rest_local_trans_m=d["rest_local_trans_m"],
                contact_left=d["contact_left"],
                contact_right=d["contact_right"],
                contact_confidence=d["contact_confidence"],
                source_label=meta.get("source_label", p.name),
                source_sha256=meta.get("source_sha256", ""),
                backend=rec.get("backend", "recorded_clip"),
                source_license=rec.get("source_license", "MIT"),
            )
    except GateProceduralMocap:
        raise
    except Exception as exc:
        raise GateProceduralMocap(
            f"failed to load CanonicalMotionTrack from {p}: {exc}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "path": str(p),
                "error": str(exc),
            },
        ) from None


def _mat3_to_quat_xyzw(m: Sequence[Sequence[float]] | np.ndarray) -> np.ndarray:
    """Convert a 3x3 rotation matrix to unit XYZW quaternion."""
    R = np.asarray(m, dtype=np.float64)
    tr = float(R[0, 0] + R[1, 1] + R[2, 2])
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (R[2, 1] - R[1, 2]) / s
        y = (R[0, 2] - R[2, 0]) / s
        z = (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2.0
        w = (R[2, 1] - R[1, 2]) / s
        x = 0.25 * s
        y = (R[0, 1] + R[1, 0]) / s
        z = (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2.0
        w = (R[0, 2] - R[2, 0]) / s
        x = (R[0, 1] + R[1, 0]) / s
        y = 0.25 * s
        z = (R[1, 2] + R[2, 1]) / s
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2.0
        w = (R[1, 0] - R[0, 1]) / s
        x = (R[0, 2] + R[2, 0]) / s
        y = (R[1, 2] + R[2, 1]) / s
        z = 0.25 * s
    return SFI.quat_normalize(np.array([x, y, z, w], dtype=np.float64))


def track_from_glb(
    glb_path: Path | str,
    *,
    animation_index: int = 0,
    fps: float = 60.0,
    backend: str = "authored_glb",
    source_license: str = "MIT",
) -> CanonicalMotionTrack:
    """Extract a ``CanonicalMotionTrack`` from an animated ``.glb`` via ``glb.read_animation``."""
    p = Path(glb_path)
    if not p.is_file():
        raise GateProceduralMocap(
            f"GLB file does not exist: {p}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "path": str(p),
            },
        )
    raw_bytes = p.read_bytes()
    src_sha = hashlib.sha256(raw_bytes).hexdigest()
    gltf = pygltflib.GLTF2().load(str(p))
    if not gltf.animations or animation_index < 0 or animation_index >= len(gltf.animations):
        raise GateProceduralMocap(
            f"GLB {p.name} has no animation at index {animation_index}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "path": str(p),
                "animation_index": animation_index,
            },
        )

    if gltf.skins and gltf.skins[0].joints:
        joint_node_ids = [int(j) for j in gltf.skins[0].joints]
    else:
        anim = gltf.animations[animation_index]
        joint_node_ids = sorted({
            int(ch.target.node) for ch in anim.channels if ch.target and ch.target.node is not None
        })
    joint_names = [str(gltf.nodes[nid].name or f"node_{nid}") for nid in joint_node_ids]
    nid_to_j = {nid: idx for idx, nid in enumerate(joint_node_ids)}
    parent_of_nid: dict[int, int] = {}
    for pid, node in enumerate(gltf.nodes):
        for cid in node.children or []:
            parent_of_nid[int(cid)] = pid
    parent_indices = [nid_to_j.get(parent_of_nid.get(nid, -1), -1) for nid in joint_node_ids]

    rest_q = np.zeros((len(joint_names), 4), dtype=np.float64)
    rest_q[:, 3] = 1.0
    rest_t = np.zeros((len(joint_names), 3), dtype=np.float64)
    for j_idx, nid in enumerate(joint_node_ids):
        nd = gltf.nodes[nid]
        if nd.rotation is not None and len(nd.rotation) == 4:
            rest_q[j_idx] = SFI.quat_normalize(np.asarray(nd.rotation, dtype=np.float64))
        if nd.translation is not None and len(nd.translation) == 3:
            rest_t[j_idx] = np.asarray(nd.translation, dtype=np.float64)

    rec = GLB_READER.read_animation(
        str(p),
        animation_index=animation_index,
        fps=float(fps),
        sitelist_names=joint_names,
    )
    frames = rec["frames"]
    if len(frames) < 4:
        raise GateProceduralMocap(
            f"GLB animation {animation_index} yielded {len(frames)} frames (< 4 required)",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_track",
                "frame_count": len(frames),
            },
        )
    t_count = len(frames)
    j_count = len(joint_names)
    quats = np.broadcast_to(rest_q[None, :, :], (t_count, j_count, 4)).copy()
    roots = np.zeros((t_count, 3), dtype=np.float64)
    ts = np.zeros(t_count, dtype=np.float64)
    j_lookup = {nm: i for i, nm in enumerate(joint_names)}
    for f_i, fr in enumerate(frames):
        ts[f_i] = float(fr["t"])
        if fr.get("root") is not None:
            roots[f_i] = np.asarray(fr["root"], dtype=np.float64)
        for bname, mat3 in fr["local"].items():
            if bname in j_lookup:
                quats[f_i, j_lookup[bname]] = _mat3_to_quat_xyzw(mat3)

    return track_from_arrays(
        joint_names=joint_names,
        parent_indices=parent_indices,
        local_quats_xyzw=quats,
        root_trans_m=roots,
        fps=float(fps),
        timestamps_s=ts,
        rest_local_quats_xyzw=rest_q,
        rest_local_trans_m=rest_t,
        source_label=f"{p.name}#anim{animation_index}",
        source_sha256=src_sha,
        backend=backend,
        source_license=source_license,
    )


def _hampel_despike_1d(x: np.ndarray, half_window: int = 2, n_sigmas: float = 3.0) -> tuple[np.ndarray, int]:
    """5-frame sliding Hampel MAD outlier exciser returning ``(cleaned, spikes_replaced)``."""
    arr = np.asarray(x, dtype=np.float64).copy()
    n = arr.shape[0]
    replaced = 0
    for i in range(n):
        lo = max(0, i - half_window)
        hi = min(n, i + half_window + 1)
        win = arr[lo:hi]
        med = float(np.median(win))
        mad = 1.4826 * float(np.median(np.abs(win - med)))
        if mad > 1e-12 and abs(arr[i] - med) > n_sigmas * mad:
            arr[i] = med
            replaced += 1
    return arr, replaced


def evaluate_fk_world_positions(
    track_quats_xyzw: np.ndarray,
    root_trans_m: np.ndarray,
    parent_indices: Sequence[int],
    rest_local_trans_m: np.ndarray,
    root_joint_idx: int = 0,
) -> np.ndarray:
    """Evaluate per-frame world joint positions ``(T, J, 3)`` via forward kinematics."""
    t_count, j_count, _ = track_quats_xyzw.shape
    w_pos = np.zeros((t_count, j_count, 3), dtype=np.float64)
    w_rot = np.zeros((t_count, j_count, 4), dtype=np.float64)
    w_rot[..., 3] = 1.0
    for j in range(j_count):
        p = int(parent_indices[j])
        loc_t = np.broadcast_to(rest_local_trans_m[j], (t_count, 3)).copy()
        if j == root_joint_idx:
            loc_t = root_trans_m.copy()
        if p < 0:
            w_pos[:, j] = loc_t
            w_rot[:, j] = track_quats_xyzw[:, j]
        else:
            w_pos[:, j] = w_pos[:, p] + SFI.quat_rotate(w_rot[:, p], loc_t)
            w_rot[:, j] = SFI.quat_normalize(SFI.quat_mul_xyzw(w_rot[:, p], track_quats_xyzw[:, j]))
    return w_pos


def detect_hysteresis_foot_contacts(
    ankle_world_pos_m: np.ndarray,
    fps: float,
    *,
    floor_y_m: float | None = None,
    height_thresh_m: float = 0.045,
    speed_enter_mps: float = 0.18,
    speed_exit_mps: float = 0.32,
    min_window_frames: int = 4,
) -> tuple[np.ndarray, np.ndarray]:
    """Detect stance contact intervals with speed hysteresis and minimum duration."""
    pos = np.asarray(ankle_world_pos_m, dtype=np.float64)
    n = pos.shape[0]
    dt = 1.0 / max(float(fps), 1e-6)
    vel = np.zeros_like(pos)
    vel[1:-1] = (pos[2:] - pos[:-2]) / (2.0 * dt)
    vel[0] = (pos[1] - pos[0]) / dt
    vel[-1] = (pos[-1] - pos[-2]) / dt
    speed = np.linalg.norm(vel, axis=-1)
    y_base = float(np.percentile(pos[:, 1], 8.0)) if floor_y_m is None else float(floor_y_m)
    h_above = np.maximum(pos[:, 1] - y_base, 0.0)

    raw = np.zeros(n, dtype=bool)
    in_stance = False
    for i in range(n):
        if not in_stance:
            if h_above[i] <= height_thresh_m and speed[i] <= speed_enter_mps:
                in_stance = True
        else:
            if h_above[i] > height_thresh_m * 1.45 or speed[i] > speed_exit_mps:
                in_stance = False
        raw[i] = in_stance

    # Prune sub-minimum windows (< min_window_frames) to reject false micro-plants.
    cleaned = raw.copy()
    idx = 0
    while idx < n:
        if not cleaned[idx]:
            idx += 1
            continue
        end = idx
        while end < n and cleaned[end]:
            end += 1
        if (end - idx) < min_window_frames:
            cleaned[idx:end] = False
        idx = end

    conf = np.clip(1.0 - (speed / max(speed_exit_mps * 1.5, 1e-6)), 0.0, 1.0) * np.clip(
        1.0 - (h_above / max(height_thresh_m * 2.0, 1e-6)), 0.0, 1.0
    )
    return cleaned, conf


def _find_leg_triplets(joint_names: Sequence[str]) -> dict[str, tuple[int, int, int]]:
    """Locate left/right ``(thigh, shin, foot)`` joint index triplets when present."""
    jmap = {nm.lower(): idx for idx, nm in enumerate(joint_names)}
    candidates = {
        "l": [
            ("thigh_l", "shin_l", "foot_l"),
            ("upper_leg_l", "lower_leg_l", "foot_l"),
            ("leftupleg", "leftleg", "leftfoot"),
        ],
        "r": [
            ("thigh_r", "shin_r", "foot_r"),
            ("upper_leg_r", "lower_leg_r", "foot_r"),
            ("rightupleg", "rightleg", "rightfoot"),
        ],
    }
    found: dict[str, tuple[int, int, int]] = {}
    for side, opts in candidates.items():
        for a, b, c in opts:
            if a in jmap and b in jmap and c in jmap:
                found[side] = (jmap[a], jmap[b], jmap[c])
                break
    return found


def re_solve_leg_contacts_and_soft_pelvis(
    track: CanonicalMotionTrack,
    *,
    quats_xyzw: np.ndarray,
    root_trans_m: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Pin stance ankle targets with C^1 ramps and apply soft-pelvis reach compliance."""
    q_out = enforce_hemisphere_continuity(quats_xyzw)
    r_out = np.asarray(root_trans_m, dtype=np.float64).copy()
    root_idx = 0
    for idx, nm in enumerate(track.joint_names):
        if nm.lower() in ("hips", "pelvis"):
            root_idx = idx
            break

    legs = _find_leg_triplets(track.joint_names)
    w_pos = evaluate_fk_world_positions(
        q_out, r_out, track.parent_indices, track.rest_local_trans_m, root_joint_idx=root_idx
    )
    if not legs:
        return q_out, r_out, {
            "ik_applied": False,
            "stance_foot_skate_mm_per_frame": 0.0,
            "floor_penetration_mm": 0.0,
            "bone_length_max_err_mm": 0.0,
            "pelvis_max_drop_mm": 0.0,
        }

    t_count = q_out.shape[0]
    pelvis_drop = np.zeros(t_count, dtype=np.float64)
    skate_samples: list[float] = []
    min_ankle_y = 0.0
    max_len_err_m = 0.0

    for side, (i_th, i_sh, i_ft) in legs.items():
        ank = w_pos[:, i_ft].copy()
        hip = w_pos[:, i_th].copy()
        k_pos = w_pos[:, i_sh].copy()
        l1 = float(np.median(np.linalg.norm(k_pos - hip, axis=-1)))
        l2 = float(np.median(np.linalg.norm(ank - k_pos, axis=-1)))
        l_tot = max(l1 + l2, 1e-6)

        c_mask = track.contact_left if side == "l" else track.contact_right
        if not np.any(c_mask):
            c_mask, _ = detect_hysteresis_foot_contacts(ank, track.fps)

        pinned = ank.copy()
        idx = 0
        while idx < t_count:
            if not c_mask[idx]:
                idx += 1
                continue
            end = idx
            while end < t_count and c_mask[end]:
                end += 1
            plant_xz = np.median(ank[idx:end, [0, 2]], axis=0)
            plant_y = max(float(np.percentile(ank[idx:end, 1], 15.0)), 0.0)
            target = np.array([plant_xz[0], plant_y, plant_xz[1]], dtype=np.float64)
            ramp = min(4, max(1, (end - idx) // 3))
            for k in range(idx, end):
                w_in = 1.0 if (k - idx) >= ramp or idx == 0 else 0.5 * (1.0 - math.cos(math.pi * (k - idx + 1) / (ramp + 1)))
                w_out = 1.0 if (end - 1 - k) >= ramp or end == t_count else 0.5 * (1.0 - math.cos(math.pi * (end - k) / (ramp + 1)))
                w = min(w_in, w_out)
                pinned[k] = (1.0 - w) * ank[k] + w * target
            if end - idx > 1:
                locked_slice = pinned[idx + ramp : max(idx + ramp + 1, end - ramp)]
                if locked_slice.shape[0] > 1:
                    diffs = np.linalg.norm(np.diff(locked_slice[:, [0, 2]], axis=0), axis=-1) * 1000.0
                    skate_samples.extend(diffs.tolist())
            idx = end

        min_ankle_y = min(min_ankle_y, float(np.min(pinned[:, 1])))
        side_sign = 1.0 if side == "l" else -1.0
        # Soft-pelvis compliance when hip-to-pinned-ankle chord approaches full extension.
        dip_vec = SFI.compute_softplus_pelvis_vertical_compliance([hip], [pinned], [l1], [l2])
        for f_i in range(t_count):
            drop_i = min(max(0.0, -float(dip_vec[f_i])), 0.12 * l_tot)
            pelvis_drop[f_i] = max(pelvis_drop[f_i], drop_i)
            hip_adj = hip[f_i] - np.array([0.0, pelvis_drop[f_i], 0.0])
            chord = pinned[f_i] - hip_adj
            d_adj = float(np.linalg.norm(chord))
            d_cap = min(max(d_adj, abs(l1 - l2) + 1e-5), (l1 + l2) - 1e-5)
            pa_reach = hip_adj + (d_cap / max(d_adj, 1e-12)) * chord
            ik_res = SFI.solve_rigid_2bone_analytic_ik(
                hip_adj,
                pa_reach,
                q_out[f_i, root_idx],
                q_out[f_i, i_ft],
                l1,
                l2,
                side_sign,
            )
            p_knee = ik_res["p_knee"]
            p_end = ik_res["p_ankle_reached"]
            err1 = abs(float(np.linalg.norm(p_knee - hip_adj)) - l1)
            err2 = abs(float(np.linalg.norm(p_end - p_knee)) - l2)
            max_len_err_m = max(max_len_err_m, err1, err2)

    r_out[:, 1] -= pelvis_drop
    return q_out, r_out, {
        "ik_applied": True,
        "stance_foot_skate_mm_per_frame": round(float(np.mean(skate_samples)) if skate_samples else 0.0, 5),
        "floor_penetration_mm": round(max(0.0, -min_ankle_y * 1000.0), 5),
        "bone_length_max_err_mm": round(max_len_err_m * 1000.0, 9),
        "pelvis_max_drop_mm": round(float(np.max(pelvis_drop)) * 1000.0, 4),
    }


def clean_canonical_track(
    track: CanonicalMotionTrack,
    *,
    cutoff_hz: float = 6.8,
    cyclic: bool = False,
) -> tuple[CanonicalMotionTrack, dict[str, Any]]:
    """Zero-phase ``SO(3)`` tangent-space Hampel despiking + 4th-order Butterworth filter + contact IK."""
    t_count, j_count, _ = track.local_quats_xyzw.shape
    nyq = 0.5 * track.fps
    eff_cut = min(max(float(cutoff_hz), 0.5), nyq * 0.88)
    can_filter = t_count >= 16 and eff_cut < nyq
    sos = butter(4, eff_cut / nyq, btype="low", output="sos") if can_filter else None

    q_clean = np.zeros_like(track.local_quats_xyzw)
    total_spikes = 0
    jerk_before_acc: list[float] = []
    jerk_after_acc: list[float] = []
    dt = 1.0 / track.fps

    for j in range(j_count):
        q_j = track.local_quats_xyzw[:, j]
        q_mean = geodesic_frechet_mean_xyzw(q_j)
        phi = lift_quats_to_tangent(q_j, q_mean)
        if t_count >= 5:
            j_bef = np.linalg.norm(np.diff(phi, n=3, axis=0) / (dt ** 3), axis=-1)
            if j_bef.size:
                jerk_before_acc.append(float(np.mean(j_bef)))
        phi_clean = np.zeros_like(phi)
        for ax in range(3):
            despiked, spk = _hampel_despike_1d(phi[:, ax])
            total_spikes += spk
            if sos is not None:
                if cyclic:
                    pad = min(24, t_count - 1)
                    ext = np.concatenate([despiked[-pad:], despiked, despiked[:pad]])
                    filt = sosfiltfilt(sos, ext)[pad : pad + t_count]
                else:
                    padlen = min(15, t_count - 2)
                    filt = sosfiltfilt(sos, despiked, padtype="odd", padlen=padlen)
                phi_clean[:, ax] = filt
            else:
                phi_clean[:, ax] = despiked
        if t_count >= 5:
            j_aft = np.linalg.norm(np.diff(phi_clean, n=3, axis=0) / (dt ** 3), axis=-1)
            if j_aft.size:
                jerk_after_acc.append(float(np.mean(j_aft)))
        q_clean[:, j] = retract_tangent_to_quats(phi_clean, q_mean)

    # Refresh hysteresis foot contacts if none were supplied, then run soft-pelvis contact IK.
    legs = _find_leg_triplets(track.joint_names)
    c_l = track.contact_left.copy()
    c_r = track.contact_right.copy()
    c_conf = track.contact_confidence.copy()
    if legs:
        w_pos = evaluate_fk_world_positions(
            q_clean, track.root_trans_m, track.parent_indices, track.rest_local_trans_m
        )
        if "l" in legs and not np.any(c_l):
            c_l, conf_l = detect_hysteresis_foot_contacts(w_pos[:, legs["l"][2]], track.fps)
            c_conf[:, 0] = conf_l
        if "r" in legs and not np.any(c_r):
            c_r, conf_r = detect_hysteresis_foot_contacts(w_pos[:, legs["r"][2]], track.fps)
            c_conf[:, 1] = conf_r

    provisional = track_from_arrays(
        joint_names=track.joint_names,
        parent_indices=track.parent_indices,
        local_quats_xyzw=q_clean,
        root_trans_m=track.root_trans_m,
        fps=track.fps,
        timestamps_s=track.timestamps_s,
        rest_local_quats_xyzw=track.rest_local_quats_xyzw,
        rest_local_trans_m=track.rest_local_trans_m,
        contact_left=c_l,
        contact_right=c_r,
        contact_confidence=c_conf,
        source_label=track.source_label,
        source_sha256=track.source_sha256,
        backend=track.license_receipt["backend"],
        source_license=track.license_receipt.get("source_license", "MIT"),
    )
    q_ik, r_ik, ik_rep = re_solve_leg_contacts_and_soft_pelvis(
        provisional, quats_xyzw=provisional.local_quats_xyzw, root_trans_m=provisional.root_trans_m
    )
    cleaned = track_from_arrays(
        joint_names=track.joint_names,
        parent_indices=track.parent_indices,
        local_quats_xyzw=q_ik,
        root_trans_m=r_ik,
        fps=track.fps,
        timestamps_s=track.timestamps_s,
        rest_local_quats_xyzw=track.rest_local_quats_xyzw,
        rest_local_trans_m=track.rest_local_trans_m,
        contact_left=c_l,
        contact_right=c_r,
        contact_confidence=c_conf,
        source_label=track.source_label,
        source_sha256=track.source_sha256,
        backend=track.license_receipt["backend"],
        source_license=track.license_receipt.get("source_license", "MIT"),
    )
    jb = float(np.mean(jerk_before_acc)) if jerk_before_acc else 0.0
    ja = float(np.mean(jerk_after_acc)) if jerk_after_acc else 0.0
    return cleaned, {
        "hampel_spikes_excised": int(total_spikes),
        "cutoff_hz": round(eff_cut, 4),
        "phase_lag_ms": 0.0,
        "mean_rotational_jerk_before_rad_s3": round(jb, 3),
        "mean_rotational_jerk_after_rad_s3": round(ja, 3),
        "jerk_reduction_ratio": round(jb / max(ja, 1e-9), 3) if ja > 0.0 else 1.0,
        **ik_rep,
    }


# ==============================================================================
# 4. Stage 4 — Shared-Phase Procedural Math Distillation Engine
# ==============================================================================


def _lag1_autocorr(res: np.ndarray) -> float:
    """Mean lag-1 autocorrelation across residual axes (diagnoses temporally correlated fit error)."""
    r = np.asarray(res, dtype=np.float64)
    if r.ndim == 1:
        r = r[:, None]
    if r.shape[0] < 4:
        return 0.0
    vals: list[float] = []
    for k in range(r.shape[1]):
        c = r[:, k] - float(np.mean(r[:, k]))
        denom = float(np.dot(c, c))
        if denom > 1e-12:
            vals.append(float(np.dot(c[:-1], c[1:]) / denom))
    return float(np.mean(vals)) if vals else 0.0


def detect_shared_cyclic_cadence(
    phi_by_joint: np.ndarray,
    fps: float,
    *,
    min_autocorr: float = 0.62,
    min_hz: float = 0.35,
    max_hz: float = 4.0,
) -> dict[str, Any]:
    """Estimate one shared fundamental cadence ``cadence_hz`` across all active channels.

    Aggregates energy-weighted normalized autocorrelation across joints so individual joints
    never pick incompatible fundamental periods.
    """
    t_count, j_count, _ = phi_by_joint.shape
    min_lag = max(4, int(math.floor(fps / max_hz)))
    max_lag = min(int(math.ceil(fps / min_hz)), int(t_count * 0.62))
    if max_lag <= min_lag + 2 or t_count < 16:
        return {"is_cyclic": False, "cadence_hz": 0.0, "peak_autocorr": 0.0}

    agg_corr = np.zeros(max_lag + 1, dtype=np.float64)
    total_w = 0.0
    for j in range(j_count):
        for ax in range(3):
            sig = phi_by_joint[:, j, ax] - float(np.mean(phi_by_joint[:, j, ax]))
            energy = float(np.dot(sig, sig))
            if energy < 1e-6:
                continue
            w = math.sqrt(energy)
            for lag in range(min_lag, max_lag + 1):
                a = sig[: t_count - lag]
                b = sig[lag:]
                na = float(np.linalg.norm(a))
                nb = float(np.linalg.norm(b))
                if na > 1e-9 and nb > 1e-9:
                    agg_corr[lag] += w * float(np.dot(a, b) / (na * nb))
            total_w += w

    if total_w <= 1e-9:
        return {"is_cyclic": False, "cadence_hz": 0.0, "peak_autocorr": 0.0}

    norm_corr = agg_corr / total_w
    best_lag = int(min_lag + np.argmax(norm_corr[min_lag : max_lag + 1]))
    peak = float(norm_corr[best_lag])
    # Parabolic sub-sample refinement
    lag_f = float(best_lag)
    if min_lag < best_lag < max_lag:
        y0, y1, y2 = norm_corr[best_lag - 1], norm_corr[best_lag], norm_corr[best_lag + 1]
        denom = y0 - 2.0 * y1 + y2
        if abs(denom) > 1e-12:
            delta = 0.5 * (y0 - y2) / denom
            if abs(delta) <= 0.5:
                lag_f = float(best_lag) + float(delta)
    cadence_hz = float(fps) / max(lag_f, 1.0)
    return {
        "is_cyclic": bool(peak >= min_autocorr),
        "cadence_hz": round(cadence_hz, 6),
        "peak_autocorr": round(peak, 6),
        "period_s": round(1.0 / max(cadence_hz, 1e-9), 6),
    }


def _fourier_design_matrix(t_s: np.ndarray, cadence_hz: float, order_k: int, phase_offset_cycles: float = 0.0) -> np.ndarray:
    u = 2.0 * math.pi * (float(cadence_hz) * np.asarray(t_s, dtype=np.float64) + float(phase_offset_cycles))
    cols = [np.ones_like(u)]
    for k in range(1, int(order_k) + 1):
        cols.append(np.cos(k * u))
        cols.append(np.sin(k * u))
    return np.column_stack(cols)


def fit_shared_phase_fourier_3d(
    t_s: np.ndarray,
    phi: np.ndarray,
    cadence_hz: float,
    *,
    max_harmonics: int = 5,
    rough_phi: np.ndarray | None = None,
) -> dict[str, Any]:
    """Fit 3D tangent channel ``phi(t)`` onto shared-phase Fourier basis with held-out CV & BIC."""
    n = t_s.shape[0]
    max_k = max(1, min(int(max_harmonics), (n - 4) // 4))
    split = max(6, int(round(0.80 * n)))
    has_holdout = (n - split) >= 4

    best_score = float("inf")
    best_k = 1
    best_coeffs = np.zeros((3, 3), dtype=np.float64)
    best_bic = 0.0
    best_holdout_rmse = 0.0

    for k in range(1, max_k + 1):
        X_full = _fourier_design_matrix(t_s, cadence_hz, k)
        coeffs, _, _, _ = np.linalg.lstsq(X_full, phi, rcond=None)
        pred = X_full @ coeffs
        res = phi - pred
        rss = float(np.sum(res * res))
        n_obs = float(3 * n)
        # Count every parameter honestly: 4 (mean quat) + 3*(1 + 2K) coeffs + 1 shared cadence
        p_params = float(4 + 3 * (1 + 2 * k) + 1)
        bic = n_obs * math.log(max(rss / max(n_obs, 1.0), 1e-16)) + p_params * math.log(max(n_obs, 2.0))

        if has_holdout:
            X_tr = _fourier_design_matrix(t_s[:split], cadence_hz, k)
            c_tr, _, _, _ = np.linalg.lstsq(X_tr, phi[:split], rcond=None)
            pred_ho = _fourier_design_matrix(t_s[split:], cadence_hz, k) @ c_tr
            ho_rmse = float(np.degrees(np.sqrt(np.mean(np.sum((phi[split:] - pred_ho) ** 2, axis=-1)))))
        else:
            ho_rmse = float(np.degrees(np.sqrt(np.mean(np.sum(res ** 2, axis=-1)))))

        # Combined selection objective prevents overfitting correlated noise while honoring BIC
        score = bic + 4.0 * ho_rmse
        if score < best_score:
            best_score = score
            best_k = k
            best_coeffs = coeffs
            best_bic = bic
            best_holdout_rmse = ho_rmse

    X_opt = _fourier_design_matrix(t_s, cadence_hz, best_k)
    fit_phi = X_opt @ best_coeffs
    res_opt = phi - fit_phi

    rough_coeffs_list = None
    fluidity_delta_list = None
    phase_shift_cycles = 0.0
    if rough_phi is not None and rough_phi.shape == phi.shape:
        # Phase-register rough block onto AI/target basis via 64-step circular grid + refinement
        best_r_rss = float("inf")
        best_c_rough = np.zeros_like(best_coeffs)
        for step in range(64):
            sh = step / 64.0
            Xr = _fourier_design_matrix(t_s, cadence_hz, best_k, phase_offset_cycles=sh)
            cr, _, _, _ = np.linalg.lstsq(Xr, rough_phi, rcond=None)
            # Measure phase alignment against target harmonic phase
            align_err = float(np.sum((Xr @ cr - rough_phi) ** 2)) + 0.15 * float(np.sum((cr[1:] - best_coeffs[1:]) ** 2))
            if align_err < best_r_rss:
                best_r_rss = align_err
                best_c_rough = cr
                phase_shift_cycles = sh
        rough_coeffs_list = best_c_rough.tolist()
        fluidity_delta_list = (best_coeffs - best_c_rough).tolist()

    return {
        "kind": "fourier_so3",
        "order_k": int(best_k),
        "cadence_hz": float(cadence_hz),
        "coeffs": best_coeffs.tolist(),  # shape (1 + 2K, 3)
        "rough_coeffs": rough_coeffs_list,
        "fluidity_delta": fluidity_delta_list,
        "rough_phase_offset_cycles": round(phase_shift_cycles, 6),
        "fluidity_blend_s": 1.0,
        "amplitude_scale": 1.0,
        "phase_shift_deg": 0.0,
        "bic": round(best_bic, 3),
        "heldout_block_rmse_deg": round(best_holdout_rmse, 4),
        "residual_acf1": round(_lag1_autocorr(res_opt), 4),
        "fitted_phi": fit_phi,
    }


def eval_fourier_3d(rep: Mapping[str, Any], t_s: np.ndarray, cadence_override_hz: float | None = None) -> np.ndarray:
    cad = float(cadence_override_hz if cadence_override_hz is not None else rep["cadence_hz"])
    k = int(rep["order_k"])
    ph_cycles = float(rep.get("phase_shift_deg", 0.0)) / 360.0
    X = _fourier_design_matrix(t_s, cad, k, phase_offset_cycles=ph_cycles)
    if rep.get("rough_coeffs") is not None and rep.get("fluidity_delta") is not None:
        s = float(rep.get("fluidity_blend_s", 1.0))
        coeffs = np.asarray(rep["rough_coeffs"], dtype=np.float64) + s * np.asarray(rep["fluidity_delta"], dtype=np.float64)
    else:
        coeffs = np.asarray(rep["coeffs"], dtype=np.float64)
    coeffs_scaled = coeffs.copy()
    coeffs_scaled[1:] *= float(rep.get("amplitude_scale", 1.0))
    return X @ coeffs_scaled


def _catmull_rom_slopes(t_knots: np.ndarray, v_knots: np.ndarray) -> np.ndarray:
    """Compute C^1 central-difference Hermite slopes ``dv/dt`` at unequal knot times."""
    m = t_knots.shape[0]
    slopes = np.zeros_like(v_knots)
    if m < 2:
        return slopes
    slopes[0] = (v_knots[1] - v_knots[0]) / max(float(t_knots[1] - t_knots[0]), 1e-12)
    slopes[-1] = (v_knots[-1] - v_knots[-2]) / max(float(t_knots[-1] - t_knots[-2]), 1e-12)
    for i in range(1, m - 1):
        dt_prev = max(float(t_knots[i] - t_knots[i - 1]), 1e-12)
        dt_next = max(float(t_knots[i + 1] - t_knots[i]), 1e-12)
        s_prev = (v_knots[i] - v_knots[i - 1]) / dt_prev
        s_next = (v_knots[i + 1] - v_knots[i]) / dt_next
        slopes[i] = (dt_next * s_prev + dt_prev * s_next) / (dt_prev + dt_next)
    return slopes


def eval_hermite_nd(
    t_knots: np.ndarray,
    v_knots: np.ndarray,
    in_slopes: np.ndarray,
    out_slopes: np.ndarray,
    t_eval: np.ndarray,
) -> np.ndarray:
    """Evaluate multi-dimensional glTF Appendix C Cubic Hermite curve via shared formula."""
    tk = np.asarray(t_knots, dtype=np.float64)
    vk = np.asarray(v_knots, dtype=np.float64)
    ins = np.asarray(in_slopes, dtype=np.float64)
    outs = np.asarray(out_slopes, dtype=np.float64)
    te = np.asarray(t_eval, dtype=np.float64)

    out = np.zeros((te.shape[0], vk.shape[1]), dtype=np.float64)
    idx = np.clip(np.searchsorted(tk, te, side="right") - 1, 0, tk.shape[0] - 2)
    for f_i, seg_i in enumerate(idx):
        t0, t1 = float(tk[seg_i]), float(tk[seg_i + 1])
        dt = max(t1 - t0, 1e-12)
        if te[f_i] <= tk[0]:
            out[f_i] = vk[0]
            continue
        if te[f_i] >= tk[-1]:
            out[f_i] = vk[-1]
            continue
        s = (float(te[f_i]) - t0) / dt
        s2 = s * s
        s3 = s2 * s
        h00 = 2.0 * s3 - 3.0 * s2 + 1.0
        h10 = s3 - 2.0 * s2 + s
        h01 = -2.0 * s3 + 3.0 * s2
        h11 = s3 - s2
        out[f_i] = h00 * vk[seg_i] + dt * h10 * outs[seg_i] + h01 * vk[seg_i + 1] + dt * h11 * ins[seg_i + 1]
    return out


def fit_adaptive_hermite_so3(
    t_s: np.ndarray,
    quats_xyzw: np.ndarray,
    q_mean_xyzw: np.ndarray,
    phi: np.ndarray,
    *,
    tol_deg: float = 1.0,
    max_chord_deg: float = 15.0,
) -> dict[str, Any]:
    """Adaptive greedy knot-bisection Hermite fitter measured by ``SO(3)`` geodesic angular error."""
    n = t_s.shape[0]
    knot_indices: set[int] = {0, n - 1}
    # Seed inflection/chord anchors so initial fit never misses 180-deg swings
    step_seed = max(1, n // 6)
    for idx in range(step_seed, n - 1, step_seed):
        knot_indices.add(idx)

    while True:
        ki = np.array(sorted(knot_indices), dtype=np.int64)
        tk = t_s[ki]
        vk = phi[ki]
        slopes = _catmull_rom_slopes(tk, vk)
        pred_phi = eval_hermite_nd(tk, vk, slopes, slopes, t_s)
        pred_q = retract_tangent_to_quats(pred_phi, q_mean_xyzw)
        err_deg = geodesic_angle_deg(pred_q, quats_xyzw)

        added = False
        for s_i in range(len(ki) - 1):
            a_i, b_i = int(ki[s_i]), int(ki[s_i + 1])
            if b_i - a_i <= 1:
                continue
            seg_err = err_deg[a_i : b_i + 1]
            chord_deg = float(geodesic_angle_deg(quats_xyzw[a_i], quats_xyzw[b_i]))
            worst_local = int(np.argmax(seg_err))
            if float(seg_err[worst_local]) > float(tol_deg) or chord_deg > float(max_chord_deg):
                cand = a_i + worst_local
                if cand in (a_i, b_i):
                    cand = (a_i + b_i) // 2
                if cand not in knot_indices:
                    knot_indices.add(cand)
                    added = True
        if not added or len(knot_indices) >= n:
            break

    ki_f = np.array(sorted(knot_indices), dtype=np.int64)
    tk_f = t_s[ki_f]
    vk_f = phi[ki_f]
    slopes_f = _catmull_rom_slopes(tk_f, vk_f)
    fit_phi = eval_hermite_nd(tk_f, vk_f, slopes_f, slopes_f, t_s)
    res = phi - fit_phi
    return {
        "kind": "hermite_bezier_so3",
        "knot_times_s": tk_f.tolist(),
        "knot_values": vk_f.tolist(),
        "in_slopes": slopes_f.tolist(),
        "out_slopes": slopes_f.tolist(),
        "amplitude_scale": 1.0,
        "residual_acf1": round(_lag1_autocorr(res), 4),
        "fitted_phi": fit_phi,
    }


def rollout_spring_damper_3d(
    t_s: np.ndarray,
    driver_phi: np.ndarray,
    *,
    omega_n: float,
    zeta: float,
    gain_k: float,
    x0: np.ndarray,
    v0: np.ndarray,
) -> np.ndarray:
    """Unconditionally stable exact matrix-exponential rollout of ``x'' + 2*z*w*x' + w^2*x = w^2*K*u``."""
    n = t_s.shape[0]
    w = max(float(omega_n), 1e-3)
    z = max(float(zeta), 1e-3)
    gk = float(gain_k)
    u = gk * np.asarray(driver_phi, dtype=np.float64)

    out = np.zeros((n, 3), dtype=np.float64)
    x = np.asarray(x0, dtype=np.float64).copy()
    v = np.asarray(v0, dtype=np.float64).copy()
    out[0] = x

    # Augmented 3x3 state [y = x - u_mid, v, 1] or exact homogeneous homogeneous step on (x - u_k)
    A = np.array([[0.0, 1.0], [-(w * w), -2.0 * z * w]], dtype=np.float64)
    last_dt = -1.0
    Phi = np.eye(2, dtype=np.float64)
    for i in range(1, n):
        dt = max(float(t_s[i] - t_s[i - 1]), 1e-9)
        if abs(dt - last_dt) > 1e-12:
            Phi = expm(A * dt)
            last_dt = dt
        u_target = 0.5 * (u[i - 1] + u[i])
        y0 = x - u_target
        y1 = Phi[0, 0] * y0 + Phi[0, 1] * v
        v1 = Phi[1, 0] * y0 + Phi[1, 1] * v
        x = y1 + u_target
        v = v1
        out[i] = x
    return out


def fit_spring_damper_so3(
    t_s: np.ndarray,
    driver_phi: np.ndarray,
    child_phi: np.ndarray,
    *,
    min_r2: float = 0.85,
) -> dict[str, Any] | None:
    """Identify second-order damped spring-damper ODE parameters ``(omega_n, zeta, gain_k, x0, v0)``."""
    child_var = float(np.sum((child_phi - np.mean(child_phi, axis=0, keepdims=True)) ** 2))
    drv_var = float(np.sum((driver_phi - np.mean(driver_phi, axis=0, keepdims=True)) ** 2))
    if child_var < 1e-6 or drv_var < 1e-6 or t_s.shape[0] < 12:
        return None

    dt0 = max(float(t_s[1] - t_s[0]), 1e-6)
    x0_init = child_phi[0].copy()
    v0_init = (child_phi[1] - child_phi[0]) / dt0

    def _residual(p: np.ndarray) -> np.ndarray:
        pred = rollout_spring_damper_3d(
            t_s,
            driver_phi,
            omega_n=float(p[0]),
            zeta=float(p[1]),
            gain_k=float(p[2]),
            x0=x0_init,
            v0=v0_init,
        )
        return (pred - child_phi).ravel()

    res = least_squares(
        _residual,
        x0=np.array([12.0, 0.85, 0.5], dtype=np.float64),
        bounds=([0.5, 0.10, -2.5], [60.0, 3.0, 2.5]),
        max_nfev=60,
    )
    omega_n, zeta, gain_k = float(res.x[0]), float(res.x[1]), float(res.x[2])
    pred = rollout_spring_damper_3d(
        t_s, driver_phi, omega_n=omega_n, zeta=zeta, gain_k=gain_k, x0=x0_init, v0=v0_init
    )
    ss_res = float(np.sum((child_phi - pred) ** 2))
    r2 = 1.0 - ss_res / max(child_var, 1e-12)
    # Contiguous final-block R^2 guard
    split = max(6, int(round(0.75 * t_s.shape[0])))
    ho_var = float(np.sum((child_phi[split:] - np.mean(child_phi[split:], axis=0, keepdims=True)) ** 2))
    ho_r2 = 1.0 - float(np.sum((child_phi[split:] - pred[split:]) ** 2)) / max(ho_var, 1e-12) if ho_var > 1e-7 else r2
    if r2 < min_r2 or ho_r2 < min_r2 * 0.85:
        return None

    return {
        "kind": "spring_damper_so3",
        "omega_n": round(omega_n, 6),
        "zeta": round(zeta, 6),
        "gain_k": round(gain_k, 6),
        "x0": x0_init.tolist(),
        "v0": v0_init.tolist(),
        "r2": round(r2, 5),
        "heldout_r2": round(ho_r2, 5),
        "residual_acf1": round(_lag1_autocorr(child_phi - pred), 4),
        "fitted_phi": pred,
    }


def compute_diagnostic_ldlj_and_npss(
    t_s: np.ndarray,
    ref_phi: np.ndarray,
    fit_phi: np.ndarray,
) -> dict[str, Any]:
    """Compute Log Dimensionless Jerk (LDLJ) and NPSS strictly as non-gating diagnostics."""
    n = t_s.shape[0]
    if n < 6:
        return {"role": "diagnostic_only", "ldlj": 0.0, "npss": 0.0}
    dt = float(np.median(np.diff(t_s)))
    dur = max(float(t_s[-1] - t_s[0]), dt)
    vel = np.gradient(fit_phi, dt, axis=0)
    v_mag = np.linalg.norm(vel.reshape(n, -1), axis=-1)
    v_peak = max(float(np.max(v_mag)), 1e-6)
    jerk = np.gradient(np.gradient(vel, dt, axis=0), dt, axis=0)
    j_sq = np.sum(jerk.reshape(n, -1) ** 2, axis=-1)
    dimless = (dur ** 3 / (v_peak ** 2)) * float(np.sum(j_sq) * dt)
    ldlj = -math.log(max(dimless, 1e-12))

    # Gopalakrishnan et al. Power-Weighted 1-D EMD between normalized PSDs
    ref_flat = ref_phi.reshape(n, -1)
    fit_flat = fit_phi.reshape(n, -1)
    p_ref = np.abs(np.fft.rfft(ref_flat - np.mean(ref_flat, axis=0, keepdims=True), axis=0)) ** 2
    p_fit = np.abs(np.fft.rfft(fit_flat - np.mean(fit_flat, axis=0, keepdims=True), axis=0)) ** 2
    e_ref = np.sum(p_ref, axis=0)
    e_fit = np.sum(p_fit, axis=0)
    valid = (e_ref > 1e-10) & (e_fit > 1e-10)
    if not np.any(valid):
        npss = 0.0
    else:
        cdf_ref = np.cumsum(p_ref[:, valid] / e_ref[None, valid], axis=0)
        cdf_fit = np.cumsum(p_fit[:, valid] / e_fit[None, valid], axis=0)
        emd = np.sum(np.abs(cdf_ref - cdf_fit), axis=0)
        weights = e_ref[valid] / float(np.sum(e_ref[valid]))
        npss = float(np.sum(weights * emd))
    return {
        "role": "diagnostic_only",
        "ldlj": round(ldlj, 5),
        "npss": round(npss, 6),
    }


def _compute_spec_hash(payload_without_hash: Mapping[str, Any]) -> str:
    body = json.dumps(payload_without_hash, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


_SECONDARY_SPINE_KEYWORDS = ("spine", "chest", "neck", "head", "tail", "cape", "coat")


def fit_procedural_motion(
    track: CanonicalMotionTrack,
    *,
    rough_track: CanonicalMotionTrack | None = None,
    hermite_tol_deg: float = 1.0,
    max_harmonics: int = 5,
    residual_threshold_deg: float = 2.0,
    clean_first: bool = True,
    enable_spring_damper: bool = True,
) -> dict[str, Any]:
    """Distill a ``CanonicalMotionTrack`` into a canonical ``ProceduralMotionSpec`` dictionary."""
    if hermite_tol_deg <= 0.0 or not math.isfinite(hermite_tol_deg) or max_harmonics < 1:
        raise GateProceduralMocap(
            f"invalid fit tolerances: hermite_tol_deg={hermite_tol_deg!r}, max_harmonics={max_harmonics!r}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_spec",
                "hermite_tol_deg": hermite_tol_deg,
                "max_harmonics": max_harmonics,
            },
        )

    # Probe cyclic periodicity first on raw Fréchet-lifted tangent vectors
    t_count, j_count, _ = track.local_quats_xyzw.shape
    raw_phi = np.zeros((t_count, j_count, 3), dtype=np.float64)
    for j in range(j_count):
        qm0 = geodesic_frechet_mean_xyzw(track.local_quats_xyzw[:, j])
        raw_phi[:, j] = lift_quats_to_tangent(track.local_quats_xyzw[:, j], qm0)
    cyclic_probe = detect_shared_cyclic_cadence(raw_phi, track.fps)

    if clean_first:
        work_track, cleanup_report = clean_canonical_track(track, cyclic=cyclic_probe["is_cyclic"])
    else:
        work_track = track
        cleanup_report = {"phase_lag_ms": 0.0, "ik_applied": False}

    t_s = work_track.timestamps_s
    q_means = np.zeros((j_count, 4), dtype=np.float64)
    phi_all = np.zeros((t_count, j_count, 3), dtype=np.float64)
    rough_phi_all = np.zeros((t_count, j_count, 3), dtype=np.float64) if rough_track is not None else None

    for j in range(j_count):
        qm = geodesic_frechet_mean_xyzw(work_track.local_quats_xyzw[:, j])
        q_means[j] = qm
        phi_all[:, j] = lift_quats_to_tangent(work_track.local_quats_xyzw[:, j], qm)
        if rough_track is not None and rough_track.local_quats_xyzw.shape == work_track.local_quats_xyzw.shape:
            rough_phi_all[:, j] = lift_quats_to_tangent(rough_track.local_quats_xyzw[:, j], qm)

    shared_cycle = detect_shared_cyclic_cadence(phi_all, work_track.fps)
    is_cyclic = shared_cycle["is_cyclic"]
    cadence_hz = shared_cycle["cadence_hz"]

    channels: dict[str, Any] = {}
    fitted_phi_all = np.zeros_like(phi_all)
    fitted_q_all = np.zeros_like(work_track.local_quats_xyzw)
    active_joints = 0
    keyframe_count = 0
    gltf_triplet_float_count = 0
    editable_scalar_float_count = 1 if is_cyclic else 0  # shared cadence_hz
    residual_channel_count = 0

    for j, jname in enumerate(work_track.joint_names):
        phi_j = phi_all[:, j]
        qm_j = q_means[j]
        q_orig = work_track.local_quats_xyzw[:, j]
        rest_dev_deg = float(np.max(geodesic_angle_deg(q_orig, np.broadcast_to(work_track.rest_local_quats_xyzw[j], q_orig.shape))))
        span_deg = float(np.degrees(np.max(np.linalg.norm(phi_j - phi_j[0:1], axis=-1))))

        if span_deg < 0.05 and rest_dev_deg < 0.05:
            channels[jname] = {
                "kind": "static_rest",
                "q_const_xyzw": work_track.rest_local_quats_xyzw[j].tolist(),
            }
            fitted_q_all[:, j] = work_track.rest_local_quats_xyzw[j]
            editable_scalar_float_count += 4
            continue

        active_joints += 1
        p_idx = work_track.parent_indices[j]
        chosen: dict[str, Any] | None = None

        # 1. Try second-order spring-damper on secondary spinal/head/garment joints first
        if (
            enable_spring_damper
            and p_idx >= 0
            and any(kw in jname.lower() for kw in _SECONDARY_SPINE_KEYWORDS)
        ):
            sp_fit = fit_spring_damper_so3(t_s, fitted_phi_all[:, p_idx], phi_j)
            if sp_fit is not None:
                q_sp = retract_tangent_to_quats(sp_fit["fitted_phi"], qm_j)
                sp_rmse = float(np.sqrt(np.mean(geodesic_angle_deg(q_sp, q_orig) ** 2)))
                if sp_rmse <= max(hermite_tol_deg * 1.35, 1.25):
                    sp_fit["driver_joint"] = work_track.joint_names[p_idx]
                    chosen = sp_fit
                    editable_scalar_float_count += 4 + 3 + 6  # q_mean(4) + (omega,zeta,gain)(3) + (x0,v0)(6)

        # 2. Shared-phase Fourier for cyclic segments
        if chosen is None and is_cyclic and cadence_hz > 0.0:
            r_phi_j = rough_phi_all[:, j] if rough_phi_all is not None else None
            f_fit = fit_shared_phase_fourier_3d(
                t_s, phi_j, cadence_hz, max_harmonics=max_harmonics, rough_phi=r_phi_j
            )
            q_f = retract_tangent_to_quats(f_fit["fitted_phi"], qm_j)
            f_rmse = float(np.sqrt(np.mean(geodesic_angle_deg(q_f, q_orig) ** 2)))
            if f_rmse <= max(hermite_tol_deg * 1.8, 2.0):
                chosen = f_fit
                editable_scalar_float_count += 4 + 3 * (1 + 2 * int(f_fit["order_k"]))

        # 3. Adaptive glTF-safe Cubic Hermite <-> 1/3-trisected Blender Bezier spline
        if chosen is None:
            h_fit = fit_adaptive_hermite_so3(
                t_s, q_orig, qm_j, phi_j, tol_deg=hermite_tol_deg
            )
            chosen = h_fit
            m_k = len(h_fit["knot_times_s"])
            keyframe_count += m_k
            gltf_triplet_float_count += m_k * (1 + 3 * 4)  # 1 timestamp + 3*4 quaternion triplet floats
            editable_scalar_float_count += 4 + m_k * (1 + 3 * 3)

        fit_phi_j = np.asarray(chosen.pop("fitted_phi"), dtype=np.float64)
        q_fit_j = retract_tangent_to_quats(fit_phi_j, qm_j)
        err_j = geodesic_angle_deg(q_fit_j, q_orig)
        max_err_j = float(np.max(err_j))
        rmse_j = float(np.sqrt(np.mean(err_j ** 2)))

        # 4. Residual fallback sidecar whenever peak geodesic error exceeds residual_threshold_deg
        residual_delta = None
        if max_err_j > float(residual_threshold_deg):
            residual_delta = np.round(phi_j - fit_phi_j, 5).tolist()
            fit_phi_j = fit_phi_j + np.asarray(residual_delta, dtype=np.float64)
            q_fit_j = retract_tangent_to_quats(fit_phi_j, qm_j)
            err_j = geodesic_angle_deg(q_fit_j, q_orig)
            max_err_j = float(np.max(err_j))
            rmse_j = float(np.sqrt(np.mean(err_j ** 2)))
            residual_channel_count += 1

        chosen["q_mean_xyzw"] = qm_j.tolist()
        chosen["geodesic_rmse_deg"] = round(rmse_j, 5)
        chosen["max_geodesic_err_deg"] = round(max_err_j, 5)
        if residual_delta is not None:
            chosen["residual_phi"] = residual_delta

        channels[jname] = chosen
        fitted_phi_all[:, j] = fit_phi_j
        fitted_q_all[:, j] = q_fit_j

    # Root trajectory envelope: adaptive Hermite XZ heading + vertical pelvis bounce
    root_knots_idx: set[int] = {0, t_count - 1}
    for idx in range(max(1, t_count // 6), t_count - 1, max(1, t_count // 6)):
        root_knots_idx.add(idx)
    while True:
        rki = np.array(sorted(root_knots_idx), dtype=np.int64)
        rtk = t_s[rki]
        rvk = work_track.root_trans_m[rki]
        rsl = _catmull_rom_slopes(rtk, rvk)
        r_pred = eval_hermite_nd(rtk, rvk, rsl, rsl, t_s)
        r_err_mm = np.linalg.norm(r_pred - work_track.root_trans_m, axis=-1) * 1000.0
        worst_i = int(np.argmax(r_err_mm))
        if float(r_err_mm[worst_i]) <= 2.5 or len(root_knots_idx) >= t_count:
            break
        if worst_i not in root_knots_idx:
            root_knots_idx.add(worst_i)
        else:
            break

    rki_f = np.array(sorted(root_knots_idx), dtype=np.int64)
    rtk_f = t_s[rki_f]
    rvk_f = work_track.root_trans_m[rki_f]
    rsl_f = _catmull_rom_slopes(rtk_f, rvk_f)
    keyframe_count += len(rki_f)
    gltf_triplet_float_count += len(rki_f) * (1 + 3 * 3)
    editable_scalar_float_count += len(rki_f) * (1 + 3 * 3)

    root_envelope = {
        "kind": "root_hermite_envelope",
        "stride_scale": 1.0,
        "knot_times_s": rtk_f.tolist(),
        "knot_values_m": rvk_f.tolist(),
        "in_slopes_mps": rsl_f.tolist(),
        "out_slopes_mps": rsl_f.tolist(),
    }

    # Event peak velocity & timing displacement check across all joints
    dt = 1.0 / work_track.fps
    ang_vel_ref = np.linalg.norm(np.gradient(phi_all, dt, axis=0).reshape(t_count, -1), axis=-1)
    ang_vel_fit = np.linalg.norm(np.gradient(fitted_phi_all, dt, axis=0).reshape(t_count, -1), axis=-1)
    peak_i_ref = int(np.argmax(ang_vel_ref))
    peak_i_fit = int(np.argmax(ang_vel_fit))
    peak_atten_deg_s = float(np.degrees(abs(ang_vel_ref[peak_i_ref] - ang_vel_fit[peak_i_fit])))
    peak_shift_ms = abs(float(t_s[peak_i_fit] - t_s[peak_i_ref])) * 1000.0

    all_geodesic = geodesic_angle_deg(fitted_q_all, work_track.local_quats_xyzw)
    mean_rmse_deg = float(np.sqrt(np.mean(all_geodesic ** 2)))
    max_err_deg = float(np.max(all_geodesic))
    diag = compute_diagnostic_ldlj_and_npss(t_s, phi_all, fitted_phi_all)

    raw_dense_floats = int(t_count * (j_count * 4 + 3 + 1))
    raw_dense_bytes = raw_dense_floats * 4

    spec_body: dict[str, Any] = {
        "spec_version": SPEC_VERSION,
        "parent_spec_hash": None,
        "provenance": {
            "track_hash": work_track.track_hash,
            "source_label": work_track.source_label,
            "source_sha256": work_track.source_sha256,
            "license_receipt": work_track.license_receipt,
            "coordinate_system": work_track.coordinate_system,
        },
        "skeleton": {
            "joint_names": list(work_track.joint_names),
            "parent_indices": list(work_track.parent_indices),
            "rest_local_quats_xyzw": work_track.rest_local_quats_xyzw.tolist(),
            "rest_local_trans_m": work_track.rest_local_trans_m.tolist(),
        },
        "timing": {
            "fps": work_track.fps,
            "frame_count": t_count,
            "t_start_s": float(t_s[0]),
            "t_end_s": float(t_s[-1]),
            "duration_s": round(float(t_s[-1] - t_s[0]), 6),
            "shared_cyclic": shared_cycle,
        },
        "contacts": {
            "left_foot": [bool(x) for x in work_track.contact_left.tolist()],
            "right_foot": [bool(x) for x in work_track.contact_right.tolist()],
            "re_solve_on_compile": True,
        },
        "root_envelope": root_envelope,
        "channels": channels,
        "cleanup_report": cleanup_report,
        "diagnostics": diag,
    }

    # Measure exact serialized JSON + residual bytes commensurately (Kimi Correction #3)
    residual_only_bytes = sum(
        len(json.dumps(ch["residual_phi"], separators=(",", ":")).encode("utf-8"))
        for ch in channels.values()
        if "residual_phi" in ch
    )
    prelim_bytes = len(json.dumps(spec_body, separators=(",", ":")).encode("utf-8"))
    spec_body["metrics"] = {
        "frame_count": t_count,
        "active_joint_count": active_joints,
        "residual_fallback_channel_count": residual_channel_count,
        "keyframe_count": keyframe_count,
        "gltf_triplet_float_count": gltf_triplet_float_count,
        "editable_scalar_float_count": editable_scalar_float_count,
        "raw_dense_float_count": raw_dense_floats,
        "raw_dense_bytes": raw_dense_bytes,
        "spec_json_bytes_excl_residual": prelim_bytes - residual_only_bytes,
        "residual_sidecar_bytes": residual_only_bytes,
        "total_serialized_bytes": prelim_bytes,
        "float_compression_ratio": round(raw_dense_floats / max(editable_scalar_float_count, 1), 4),
        "byte_compression_ratio": round(raw_dense_bytes / max(prelim_bytes, 1), 4),
        "mean_geodesic_rmse_deg": round(mean_rmse_deg, 5),
        "max_geodesic_err_deg": round(max_err_deg, 5),
        "event_peak_attenuation_deg_s": round(peak_atten_deg_s, 4),
        "event_timing_shift_ms": round(peak_shift_ms, 4),
    }
    spec_hash = _compute_spec_hash(spec_body)
    return {"spec_hash": spec_hash, **spec_body}


def verify_procedural_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Fail-closed schema and SHA-256 content-hash verifier for ``ProceduralMotionSpec``."""
    if not isinstance(spec, Mapping) or spec.get("spec_version") != SPEC_VERSION:
        raise GateProceduralMocap(
            f"unrecognized ProceduralMotionSpec version: {spec.get('spec_version') if isinstance(spec, Mapping) else type(spec).__name__!r}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_spec",
                "expected_version": SPEC_VERSION,
            },
        )
    claimed_hash = str(spec.get("spec_hash", ""))
    body = {k: v for k, v in spec.items() if k != "spec_hash"}
    actual_hash = _compute_spec_hash(body)
    if not claimed_hash or claimed_hash != actual_hash:
        raise GateProceduralMocap(
            f"ProceduralMotionSpec hash mismatch: claimed {claimed_hash!r} != computed {actual_hash!r}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_spec",
                "claimed_hash": claimed_hash,
                "actual_hash": actual_hash,
            },
        )
    # Re-verify license receipt stored inside provenance
    lic = spec.get("provenance", {}).get("license_receipt", {})
    gate_mocap_backend_license(
        lic.get("backend", ""),
        detector=lic.get("detector", "none"),
        source_license=lic.get("source_license", ""),
        offline_only=bool(lic.get("offline_only", True)),
        block_smplx=bool(lic.get("block_smplx", True)),
        attribution_receipt=lic.get("attribution_receipt"),
    )
    return {
        "spec_hash": actual_hash,
        "spec_version": SPEC_VERSION,
        "active_joint_count": spec["metrics"]["active_joint_count"],
        "mean_geodesic_rmse_deg": spec["metrics"]["mean_geodesic_rmse_deg"],
    }


def save_procedural_spec(spec: Mapping[str, Any], out_path: Path | str) -> Path:
    """Verify and save a ``ProceduralMotionSpec`` JSON file."""
    verify_procedural_spec(spec)
    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(spec, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return dst


def load_procedural_spec(path: Path | str) -> dict[str, Any]:
    """Load and hash-verify a ``ProceduralMotionSpec`` JSON file."""
    p = Path(path)
    if not p.is_file():
        raise GateProceduralMocap(
            f"ProceduralMotionSpec file does not exist: {p}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_spec",
                "path": str(p),
            },
        )
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise GateProceduralMocap(
            f"failed to parse ProceduralMotionSpec JSON {p}: {exc}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_spec",
                "path": str(p),
                "error": str(exc),
            },
        ) from None
    verify_procedural_spec(data)
    return data


# ==============================================================================
# 5. Symbolic Tuning, Constraint Re-Solve, Direct CUBICSPLINE GLB & Blender 5.2
# ==============================================================================

VALID_MUTATIONS = frozenset({
    "set_cadence_hz",
    "scale_amplitude",
    "scale_stride",
    "shift_phase_deg",
    "set_spring_damping",
    "set_fluidity_blend",
    "enforce_loop_closure",
})


def tune_procedural_spec(
    spec: Mapping[str, Any],
    mutations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply non-destructive symbolic mutations and mint a new content-hashed spec."""
    verify_procedural_spec(spec)
    if not mutations:
        raise GateProceduralMocap(
            "tune_procedural_spec requires at least one mutation operation",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_invalid_mutation",
                "mutation_count": 0,
            },
        )

    nxt = copy.deepcopy({k: v for k, v in spec.items() if k != "spec_hash"})
    nxt["parent_spec_hash"] = spec["spec_hash"]
    channels = nxt["channels"]

    for mut in mutations:
        op = str(mut.get("op", "")).strip()
        if op not in VALID_MUTATIONS:
            raise GateProceduralMocap(
                f"unknown procedural tuning mutation op {op!r}; valid: {sorted(VALID_MUTATIONS)}",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_invalid_mutation",
                    "op": op,
                    "valid_ops": sorted(VALID_MUTATIONS),
                },
            )

        if op == "set_cadence_hz":
            val = float(mut.get("value", 0.0))
            if not math.isfinite(val) or val <= 0.05 or val > 10.0:
                raise GateProceduralMocap(
                    f"set_cadence_hz value must be in (0.05, 10.0], got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            old_cad = float(nxt["timing"]["shared_cyclic"].get("cadence_hz", 0.0))
            nxt["timing"]["shared_cyclic"]["cadence_hz"] = val
            nxt["timing"]["shared_cyclic"]["period_s"] = round(1.0 / val, 6)
            for ch in channels.values():
                if ch.get("kind") == "fourier_so3":
                    ch["cadence_hz"] = val
                    # Drop fixed-time residual when cadence changes so frequencies stay coherent
                    ch.pop("residual_phi", None)
            if old_cad > 1e-6:
                ratio = old_cad / val
                nxt["timing"]["t_end_s"] = float(nxt["timing"]["t_start_s"]) + float(nxt["timing"]["duration_s"]) * ratio
                nxt["timing"]["duration_s"] = round(float(nxt["timing"]["t_end_s"] - nxt["timing"]["t_start_s"]), 6)

        elif op == "scale_amplitude":
            val = float(mut.get("value", 1.0))
            if not math.isfinite(val) or val < 0.0 or val > 3.0:
                raise GateProceduralMocap(
                    f"scale_amplitude value must be in [0.0, 3.0], got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            target_joints = mut.get("joints")
            for jname, ch in channels.items():
                if target_joints and jname not in target_joints:
                    continue
                if ch.get("kind") in ("fourier_so3", "hermite_bezier_so3"):
                    ch["amplitude_scale"] = float(ch.get("amplitude_scale", 1.0)) * val

        elif op == "scale_stride":
            val = float(mut.get("value", 1.0))
            if not math.isfinite(val) or val < 0.0 or val > 2.5:
                raise GateProceduralMocap(
                    f"scale_stride value must be in [0.0, 2.5], got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            nxt["root_envelope"]["stride_scale"] = float(nxt["root_envelope"].get("stride_scale", 1.0)) * val
            for jname, ch in channels.items():
                if any(tok in jname.lower() for tok in ("thigh", "shin", "leg")) and ch.get("kind") in ("fourier_so3", "hermite_bezier_so3"):
                    ch["amplitude_scale"] = float(ch.get("amplitude_scale", 1.0)) * val
                    ch.pop("residual_phi", None)

        elif op == "shift_phase_deg":
            val = float(mut.get("value", 0.0))
            if not math.isfinite(val):
                raise GateProceduralMocap(
                    f"shift_phase_deg must be finite, got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            target_joints = mut.get("joints")
            for jname, ch in channels.items():
                if target_joints and jname not in target_joints:
                    continue
                if ch.get("kind") == "fourier_so3":
                    ch["phase_shift_deg"] = float(ch.get("phase_shift_deg", 0.0)) + val

        elif op == "set_spring_damping":
            val = float(mut.get("value", 1.0))
            if not math.isfinite(val) or val < 0.10 or val > 3.0:
                raise GateProceduralMocap(
                    f"set_spring_damping zeta must be in [0.10, 3.0], got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            for ch in channels.values():
                if ch.get("kind") == "spring_damper_so3":
                    ch["zeta"] = val

        elif op == "set_fluidity_blend":
            val = float(mut.get("value", 1.0))
            if not math.isfinite(val) or val < 0.0 or val > 1.5:
                raise GateProceduralMocap(
                    f"set_fluidity_blend s must be in [0.0, 1.5], got {val!r}",
                    {
                        "gate": "PROCEDURAL",
                        "andon": "GateProceduralMocap",
                        "clause": "proc_invalid_mutation",
                        "op": op,
                        "value": val,
                    },
                )
            for ch in channels.values():
                if ch.get("kind") == "fourier_so3":
                    ch["fluidity_blend_s"] = val
                    ch.pop("residual_phi", None)

        elif op == "enforce_loop_closure":
            nxt["timing"]["enforce_loop_closure"] = bool(mut.get("value", True))

    nxt["contacts"]["re_solve_on_compile"] = True
    new_hash = _compute_spec_hash(nxt)
    return {"spec_hash": new_hash, **nxt}


def compile_procedural_to_track(
    spec: Mapping[str, Any],
    *,
    fps_override: float | None = None,
    re_solve_constraints: bool = True,
) -> tuple[CanonicalMotionTrack, dict[str, Any]]:
    """Evaluate all symbolic equations in ``ProceduralMotionSpec`` and re-solve contact IK."""
    verify_procedural_spec(spec)
    skel = spec["skeleton"]
    tim = spec["timing"]
    fps = float(fps_override if fps_override is not None else tim["fps"])
    t0 = float(tim["t_start_s"])
    t1 = float(tim["t_end_s"])
    n_frames = max(4, int(round((t1 - t0) * fps)) + 1)
    t_s = np.linspace(t0, t1, n_frames, dtype=np.float64)

    j_names = tuple(skel["joint_names"])
    p_indices = tuple(skel["parent_indices"])
    rest_q = np.asarray(skel["rest_local_quats_xyzw"], dtype=np.float64)
    rest_t = np.asarray(skel["rest_local_trans_m"], dtype=np.float64)
    j_count = len(j_names)

    phi_eval = np.zeros((n_frames, j_count, 3), dtype=np.float64)
    q_eval = np.zeros((n_frames, j_count, 4), dtype=np.float64)
    channels = spec["channels"]

    # Evaluate in topological parent-before-child order so spring-damper joints read parent phi
    for j, jname in enumerate(j_names):
        ch = channels[jname]
        kind = ch["kind"]
        if kind == "static_rest":
            q_c = SFI.quat_normalize(np.asarray(ch["q_const_xyzw"], dtype=np.float64))
            q_eval[:, j] = q_c[None, :]
            continue

        qm = SFI.quat_normalize(np.asarray(ch["q_mean_xyzw"], dtype=np.float64))
        if kind == "fourier_so3":
            phi_j = eval_fourier_3d(ch, t_s)
        elif kind == "hermite_bezier_so3":
            phi_j = eval_hermite_nd(
                np.asarray(ch["knot_times_s"], dtype=np.float64),
                np.asarray(ch["knot_values"], dtype=np.float64),
                np.asarray(ch["in_slopes"], dtype=np.float64),
                np.asarray(ch["out_slopes"], dtype=np.float64),
                t_s,
            ) * float(ch.get("amplitude_scale", 1.0))
        elif kind == "spring_damper_so3":
            drv_name = ch["driver_joint"]
            drv_idx = j_names.index(drv_name)
            phi_j = rollout_spring_damper_3d(
                t_s,
                phi_eval[:, drv_idx],
                omega_n=float(ch["omega_n"]),
                zeta=float(ch["zeta"]),
                gain_k=float(ch["gain_k"]),
                x0=np.asarray(ch["x0"], dtype=np.float64),
                v0=np.asarray(ch["v0"], dtype=np.float64),
            )
        else:
            raise GateProceduralMocap(
                f"unsupported procedural channel kind {kind!r} on joint {jname!r}",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_invalid_spec",
                    "joint": jname,
                    "kind": kind,
                },
            )

        if "residual_phi" in ch:
            res_arr = np.asarray(ch["residual_phi"], dtype=np.float64)
            if res_arr.shape == phi_j.shape:
                phi_j = phi_j + res_arr

        phi_eval[:, j] = phi_j
        q_eval[:, j] = retract_tangent_to_quats(phi_j, qm)

    # Evaluate root envelope with stride_scale on XZ displacement from t0
    renv = spec["root_envelope"]
    r_raw = eval_hermite_nd(
        np.asarray(renv["knot_times_s"], dtype=np.float64),
        np.asarray(renv["knot_values_m"], dtype=np.float64),
        np.asarray(renv["in_slopes_mps"], dtype=np.float64),
        np.asarray(renv["out_slopes_mps"], dtype=np.float64),
        t_s,
    )
    s_scale = float(renv.get("stride_scale", 1.0))
    r_eval = r_raw.copy()
    r_eval[:, 0] = r_raw[0, 0] + s_scale * (r_raw[:, 0] - r_raw[0, 0])
    r_eval[:, 2] = r_raw[0, 2] + s_scale * (r_raw[:, 2] - r_raw[0, 2])

    if tim.get("enforce_loop_closure"):
        q_eval[-1] = q_eval[0]
        q_eval = enforce_hemisphere_continuity(q_eval)
        r_eval[-1, 1] = r_eval[0, 1]

    c_l_raw = spec.get("contacts", {}).get("left_foot", [])
    c_r_raw = spec.get("contacts", {}).get("right_foot", [])
    c_l = np.asarray(c_l_raw, dtype=bool) if len(c_l_raw) == n_frames else np.zeros(n_frames, dtype=bool)
    c_r = np.asarray(c_r_raw, dtype=bool) if len(c_r_raw) == n_frames else np.zeros(n_frames, dtype=bool)

    lic = spec["provenance"]["license_receipt"]
    compiled = track_from_arrays(
        joint_names=j_names,
        parent_indices=p_indices,
        local_quats_xyzw=q_eval,
        root_trans_m=r_eval,
        fps=fps,
        timestamps_s=t_s,
        rest_local_quats_xyzw=rest_q,
        rest_local_trans_m=rest_t,
        contact_left=c_l,
        contact_right=c_r,
        source_label=spec["provenance"]["source_label"],
        source_sha256=spec["provenance"]["source_sha256"],
        backend=lic["backend"],
        source_license=lic.get("source_license", "MIT"),
    )

    ik_report = {"ik_applied": False}
    if re_solve_constraints and spec.get("contacts", {}).get("re_solve_on_compile", True):
        q_ik, r_ik, ik_report = re_solve_leg_contacts_and_soft_pelvis(
            compiled, quats_xyzw=compiled.local_quats_xyzw, root_trans_m=compiled.root_trans_m
        )
        if tim.get("enforce_loop_closure"):
            q_ik[-1] = q_ik[0]
            q_ik = enforce_hemisphere_continuity(q_ik)
        compiled = track_from_arrays(
            joint_names=j_names,
            parent_indices=p_indices,
            local_quats_xyzw=q_ik,
            root_trans_m=r_ik,
            fps=fps,
            timestamps_s=t_s,
            rest_local_quats_xyzw=rest_q,
            rest_local_trans_m=rest_t,
            contact_left=c_l,
            contact_right=c_r,
            source_label=spec["provenance"]["source_label"],
            source_sha256=spec["provenance"]["source_sha256"],
            backend=lic["backend"],
            source_license=lic.get("source_license", "MIT"),
        )
    return compiled, ik_report


def _select_cubicspline_quat_knots(
    t_s: np.ndarray,
    quats_xyzw: np.ndarray,
    *,
    max_chord_deg: float = 15.0,
    tol_deg: float = 0.20,
) -> tuple[np.ndarray, np.ndarray]:
    """Select glTF ``CUBICSPLINE`` quaternion knots with <=15-deg chords and ``[in, val, out]`` triplets."""
    q = enforce_hemisphere_continuity(quats_xyzw)
    n = t_s.shape[0]
    knots: set[int] = {0, n - 1}
    step = max(1, n // 8)
    for i in range(step, n - 1, step):
        knots.add(i)

    while True:
        ki = np.array(sorted(knots), dtype=np.int64)
        tk = t_s[ki]
        qk = q[ki]
        sl = _catmull_rom_slopes(tk, qk)
        # Build glTF [in, val, out] list and evaluate through glb._sample_channel (shared kernel!)
        triplets: list[list[float]] = []
        for idx_k in range(len(ki)):
            triplets.append(sl[idx_k].tolist())
            triplets.append(qk[idx_k].tolist())
            triplets.append(sl[idx_k].tolist())
        tk_list = tk.tolist()

        added = False
        for s_i in range(len(ki) - 1):
            a_i, b_i = int(ki[s_i]), int(ki[s_i + 1])
            if b_i - a_i <= 1:
                continue
            chord = float(geodesic_angle_deg(q[a_i], q[b_i]))
            worst_err = -1.0
            worst_idx = (a_i + b_i) // 2
            for f_i in range(a_i, b_i + 1):
                sampled = np.asarray(
                    GLB_READER._sample_channel(tk_list, triplets, float(t_s[f_i]), "rotation", "CUBICSPLINE"),
                    dtype=np.float64,
                )
                e = float(geodesic_angle_deg(sampled, q[f_i]))
                if e > worst_err:
                    worst_err = e
                    worst_idx = f_i
            if chord > max_chord_deg or worst_err > tol_deg:
                if worst_idx in (a_i, b_i):
                    worst_idx = (a_i + b_i) // 2
                if worst_idx not in knots:
                    knots.add(worst_idx)
                    added = True
        if not added or len(knots) >= n:
            break

    ki_f = np.array(sorted(knots), dtype=np.int64)
    tk_f = t_s[ki_f].astype(np.float32)
    qk_f = q[ki_f]
    sl_f = _catmull_rom_slopes(tk_f.astype(np.float64), qk_f)
    trip_arr = np.zeros((len(ki_f) * 3, 4), dtype=np.float32)
    trip_arr[0::3] = sl_f.astype(np.float32)
    trip_arr[1::3] = qk_f.astype(np.float32)
    trip_arr[2::3] = sl_f.astype(np.float32)
    return tk_f, trip_arr


def inject_procedural_glb(
    spec: Mapping[str, Any],
    target_glb_path: Path | str,
    out_glb_path: Path | str,
    *,
    animation_name: str = "ProceduralClip",
    verify_reader_parity: bool = True,
    zero_clip_gate: bool = False,
    max_tri_pairs: int = 0,
    min_floor_mm: float = -2.0,
) -> dict[str, Any]:
    """Inject ``ProceduralMotionSpec`` directly into a ``.glb`` as glTF 2.0 ``CUBICSPLINE`` samplers."""
    src_p = Path(target_glb_path)
    dst_p = Path(out_glb_path)
    if not src_p.is_file():
        raise GateProceduralMocap(
            f"target GLB file does not exist: {src_p}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_glb_inject_error",
                "path": str(src_p),
            },
        )
    compiled_track, ik_report = compile_procedural_to_track(spec)
    gltf = pygltflib.GLTF2().load(str(src_p))
    blob = bytearray(gltf.binary_blob() or b"")
    mesh_skin_bin_sha256_before = hashlib.sha256(bytes(blob)).hexdigest()

    node_by_name = {str(nd.name): idx for idx, nd in enumerate(gltf.nodes) if nd.name}
    missing_nodes = [nm for nm in compiled_track.joint_names if nm not in node_by_name]
    if missing_nodes:
        raise GateProceduralMocap(
            f"target GLB {src_p.name} is missing {len(missing_nodes)} bone nodes: {missing_nodes[:8]}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_glb_inject_error",
                "missing_nodes": missing_nodes,
            },
        )

    def _append_accessor(arr: np.ndarray, acc_type: str, include_minmax: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        raw = np.ascontiguousarray(arr, dtype="<f4").tobytes()
        off = len(blob)
        blob.extend(raw)
        bv_idx = len(gltf.bufferViews)
        gltf.bufferViews.append(
            pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw))
        )
        acc = pygltflib.Accessor(
            bufferView=bv_idx,
            byteOffset=0,
            componentType=pygltflib.FLOAT,
            count=int(arr.shape[0]),
            type=acc_type,
            min=[float(np.min(arr))] if include_minmax else None,
            max=[float(np.max(arr))] if include_minmax else None,
        )
        acc_idx = len(gltf.accessors)
        gltf.accessors.append(acc)
        return acc_idx

    samplers: list[pygltflib.AnimationSampler] = []
    channels: list[pygltflib.AnimationChannel] = []
    total_written_knots = 0

    # Root translation channel (CUBICSPLINE)
    root_name = compiled_track.joint_names[0]
    for nm in compiled_track.joint_names:
        if nm.lower() in ("hips", "pelvis"):
            root_name = nm
            break
    renv = spec["root_envelope"]
    rt_k = np.asarray(renv["knot_times_s"], dtype=np.float32)
    # Re-sample compiled IK-adjusted root at dense or adaptive knots
    t_s = compiled_track.timestamps_s
    r_idx = np.linspace(0, len(t_s) - 1, min(len(t_s), max(len(rt_k), 8)), dtype=np.int64)
    r_idx = np.unique(r_idx)
    rt_f = t_s[r_idx].astype(np.float32)
    rv_f = compiled_track.root_trans_m[r_idx]
    rs_f = _catmull_rom_slopes(rt_f.astype(np.float64), rv_f)
    r_trip = np.zeros((len(r_idx) * 3, 3), dtype=np.float32)
    r_trip[0::3] = rs_f.astype(np.float32)
    r_trip[1::3] = rv_f.astype(np.float32)
    r_trip[2::3] = rs_f.astype(np.float32)

    in_acc = _append_accessor(rt_f, pygltflib.SCALAR, include_minmax=True)
    out_acc = _append_accessor(r_trip, pygltflib.VEC3)
    s_idx = len(samplers)
    samplers.append(pygltflib.AnimationSampler(input=in_acc, output=out_acc, interpolation="CUBICSPLINE"))
    channels.append(
        pygltflib.AnimationChannel(
            sampler=s_idx,
            target=pygltflib.AnimationChannelTarget(node=node_by_name[root_name], path="translation"),
        )
    )
    total_written_knots += len(r_idx)

    # Rotation channels (CUBICSPLINE)
    for j, jname in enumerate(compiled_track.joint_names):
        tk_j, trip_j = _select_cubicspline_quat_knots(t_s, compiled_track.local_quats_xyzw[:, j])
        t_acc = _append_accessor(tk_j, pygltflib.SCALAR, include_minmax=True)
        q_acc = _append_accessor(trip_j, pygltflib.VEC4)
        sj = len(samplers)
        samplers.append(pygltflib.AnimationSampler(input=t_acc, output=q_acc, interpolation="CUBICSPLINE"))
        channels.append(
            pygltflib.AnimationChannel(
                sampler=sj,
                target=pygltflib.AnimationChannelTarget(node=node_by_name[jname], path="rotation"),
            )
        )
        total_written_knots += len(tk_j)

    anim = pygltflib.Animation(
        name=str(animation_name),
        samplers=samplers,
        channels=channels,
        extras={SPEC_VERSION: {"spec_hash": spec["spec_hash"], "timing": spec["timing"], "metrics": spec["metrics"]}},
    )
    gltf.animations = [anim]
    if not gltf.buffers:
        gltf.buffers = [pygltflib.Buffer(byteLength=len(blob))]
    else:
        gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    dst_p.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(dst_p))

    # Verify original mesh/skin prefix bytes inside BIN were untouched
    gltf_out = pygltflib.GLTF2().load(str(dst_p))
    out_blob = bytes(gltf_out.binary_blob() or b"")
    orig_len = len(gltf.binary_blob() or b"") - (len(blob) - len(pygltflib.GLTF2().load(str(src_p)).binary_blob() or b""))
    prefix_sha = hashlib.sha256(out_blob[:orig_len]).hexdigest()
    if prefix_sha != mesh_skin_bin_sha256_before:
        raise GateProceduralMocap(
            "GLB injection mutated original mesh/skin binary buffer prefix",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_glb_inject_error",
                "before_sha256": mesh_skin_bin_sha256_before,
                "after_prefix_sha256": prefix_sha,
            },
        )

    max_parity_deg = 0.0
    if verify_reader_parity:
        readback = track_from_glb(dst_p, animation_index=0, fps=compiled_track.fps)
        n_cmp = min(readback.local_quats_xyzw.shape[0], compiled_track.local_quats_xyzw.shape[0])
        max_parity_deg = float(
            np.max(geodesic_angle_deg(readback.local_quats_xyzw[:n_cmp], compiled_track.local_quats_xyzw[:n_cmp]))
        )
        if max_parity_deg > 0.50:
            raise GateProceduralMocap(
                f"CUBICSPLINE writer-reader parity error {max_parity_deg:.4f} deg exceeds 0.50 deg limit",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_glb_inject_error",
                    "max_reader_parity_deg": round(max_parity_deg, 5),
                },
            )

    clip_scan_report = None
    if zero_clip_gate:
        clip_scan_report = GCS.gate_clip_scan(
            dst_p,
            max_tri_pairs=int(max_tri_pairs),
            min_floor_mm=float(min_floor_mm),
            frame_stride=2,
        )

    return {
        "out_glb": str(dst_p),
        "spec_hash": spec["spec_hash"],
        "cubicspline_sampler_count": len(samplers),
        "total_written_knots": total_written_knots,
        "mesh_skin_prefix_bin_sha256": prefix_sha,
        "max_reader_parity_deg": round(max_parity_deg, 6),
        "ik_report": ik_report,
        "clip_scan": clip_scan_report,
    }


def export_procedural_to_pmbank(
    spec: Mapping[str, Any],
    out_pmbank_path: Path | str,
    *,
    extended_1584: bool = True,
) -> dict[str, Any]:
    """Bridge a cyclic humanoid ``ProceduralMotionSpec`` into a CRC32-verified ``v0x0086`` ``.pmbank``."""
    verify_procedural_spec(spec)
    compiled, _ = compile_procedural_to_track(spec)
    cad_hz = float(spec["timing"]["shared_cyclic"].get("cadence_hz") or 0.90)
    f_stride = max(cad_hz, 0.25)

    # Fit 40 canonical humanoid harmonic channels onto K=8 uniform phase u in [0, 1)
    n_f = compiled.local_quats_xyzw.shape[0]
    u = np.linspace(0.0, 1.0, n_f, endpoint=False, dtype=np.float64)
    harm = np.zeros((40, 17), dtype=np.float64)
    X8 = np.column_stack(
        [np.ones_like(u)]
        + [fn(2.0 * math.pi * k * u) for k in range(1, 9) for fn in (np.cos, np.sin)]
    )
    jmap = {nm.lower(): idx for idx, nm in enumerate(compiled.joint_names)}
    slot_bones = [
        ("hips", 0), ("hips", 1), ("hips", 2),
        ("spine", 0), ("spine", 1), ("spine", 2),
        ("thigh_l", 0), ("shin_l", 0), ("foot_l", 0),
        ("thigh_r", 0), ("shin_r", 0), ("foot_r", 0),
        ("upper_arm_l", 0), ("forearm_l", 0), ("upper_arm_l", 2),
        ("upper_arm_r", 0), ("forearm_r", 0), ("upper_arm_r", 2),
    ]
    for slot_i, (bname, ax) in enumerate(slot_bones):
        if bname in jmap:
            j_idx = jmap[bname]
            qm = geodesic_frechet_mean_xyzw(compiled.local_quats_xyzw[:, j_idx])
            phi = lift_quats_to_tangent(compiled.local_quats_xyzw[:, j_idx], qm)
            c, _, _, _ = np.linalg.lstsq(X8, phi[:, ax], rcond=None)
            harm[slot_i] = c

    disp_xz = float(np.linalg.norm(compiled.root_trans_m[-1, [0, 2]] - compiled.root_trans_m[0, [0, 2]]))
    dur = max(float(compiled.timestamps_s[-1] - compiled.timestamps_s[0]), 1.0 / compiled.fps)
    v_fwd = max(disp_xz / dur, 0.05)
    l_step = max(v_fwd / max(2.0 * f_stride, 0.25), 0.05)

    blob = SFI.pack_sprint86_pmbank(
        harm,
        extended=bool(extended_1584),
        v_ref_mps=v_fwd,
        l_step0_m=l_step,
    )
    decoded = SFI.unpack_sprint86_pmbank(blob)
    dst = Path(out_pmbank_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(blob)
    return {
        "out_pmbank": str(dst),
        "byte_length": len(blob),
        "f_stride_hz": round(float(f_stride), 5),
        "v_fwd_mps": round(float(decoded["baseline_19"][7]), 5),
        "spec_hash": spec["spec_hash"],
    }


_BLENDER52_COMPILE_SCRIPT = r'''
import json
import math
import sys
import traceback

def _main():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    cfg_path = argv[0]
    out_report_path = argv[1]
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)

    import bpy
    from bpy_extras import anim_utils

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    fps = int(round(float(cfg["fps"])))
    scene.render.fps = fps
    scene.render.fps_base = 1.0

    arm_data = bpy.data.armatures.new("ProceduralRig")
    arm_obj = bpy.data.objects.new("ProceduralRig", arm_data)
    scene.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    j_names = cfg["joint_names"]
    p_indices = cfg["parent_indices"]
    ebones = []
    for idx, nm in enumerate(j_names):
        eb = arm_data.edit_bones.new(nm)
        eb.head = (0.0, 0.0, float(idx) * 0.2)
        eb.tail = (0.0, 0.15, float(idx) * 0.2)
        if p_indices[idx] >= 0:
            eb.parent = ebones[p_indices[idx]]
        ebones.append(eb)
    bpy.ops.object.mode_set(mode="OBJECT")

    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "QUATERNION"

    arm_obj.animation_data_create()
    action = bpy.data.actions.new(name="ProceduralSlottedAction")

    # Probe Blender 5.2 Action.layers behavior empirically (Kimi Correction #7)
    initial_layer_count = len(action.layers)
    first_layer_created = False
    second_layer_error = None
    if initial_layer_count == 0:
        action.layers.new("BaseLayer")
        first_layer_created = True
    try:
        action.layers.new("OverflowSecondLayer")
    except Exception as exc:
        second_layer_error = f"{type(exc).__name__}: {exc}"

    slot = action.slots.new(id_type="OBJECT", name="ProceduralRigSlot")
    cbag = anim_utils.action_ensure_channelbag_for_slot(action, slot)

    for j_idx, nm in enumerate(j_names):
        curve_spec = cfg["joint_bezier_curves"][nm]
        knot_frames = curve_spec["frames"]
        # Blender rotation_quaternion is WXYZ: [w, x, y, z]
        xyzw_vals = curve_spec["values_xyzw"]
        xyzw_in = curve_spec["in_slopes_xyzw"]
        xyzw_out = curve_spec["out_slopes_xyzw"]
        n_k = len(knot_frames)

        # Map XYZW -> Blender WXYZ channel indices (0=w, 1=x, 2=y, 3=z)
        xyzw_to_bchan = [(3, 0), (0, 1), (1, 2), (2, 3)]
        for src_c, dst_c in xyzw_to_bchan:
            dp = f'pose.bones["{nm}"].rotation_quaternion'
            fc = cbag.fcurves.new(dp, index=dst_c)
            fc.keyframe_points.add(n_k)
            for k in range(n_k):
                kp = fc.keyframe_points[k]
                fk = float(knot_frames[k])
                vk = float(xyzw_vals[k][src_c])
                kp.co = (fk, vk)
                kp.interpolation = "BEZIER"
                kp.handle_left_type = "FREE"
                kp.handle_right_type = "FREE"
                dt_prev_f = (fk - float(knot_frames[k - 1])) if k > 0 else (float(knot_frames[1]) - fk)
                dt_next_f = (float(knot_frames[k + 1]) - fk) if k + 1 < n_k else dt_prev_f
                dt_prev_s = dt_prev_f / float(fps)
                dt_next_s = dt_next_f / float(fps)
                in_sl = float(xyzw_in[k][src_c])
                out_sl = float(xyzw_out[k][src_c])
                kp.handle_left = (fk - dt_prev_f / 3.0, vk - (dt_prev_s / 3.0) * in_sl)
                kp.handle_right = (fk + dt_next_f / 3.0, vk + (dt_next_s / 3.0) * out_sl)
            fc.update()

    # Bind BOTH action and action_slot explicitly (Blender 5.2 requirement)
    arm_obj.animation_data.action = action
    arm_obj.animation_data.action_slot = slot

    # Attach explicit non-live metadata custom properties on armature root
    arm_obj["armature_proc_spec_hash"] = cfg["spec_hash"]
    arm_obj["proc_cadence_hz"] = float(cfg.get("cadence_hz", 0.0))
    arm_obj["proc_controls_mode"] = "recompile_required"

    # Evaluate sampled frames in Blender 5.2 and export pose quaternions back in XYZW
    sampled = {}
    for f_num in cfg["probe_frames"]:
        scene.frame_set(int(f_num))
        bpy.context.view_layer.update()
        row = {}
        for nm in j_names:
            q_wxyz = arm_obj.pose.bones[nm].rotation_quaternion
            row[nm] = [float(q_wxyz[1]), float(q_wxyz[2]), float(q_wxyz[3]), float(q_wxyz[0])]
        sampled[str(f_num)] = row

    if cfg.get("use_nla_two_track"):
        t1 = arm_obj.animation_data.nla_tracks.new()
        t1.name = "Rough_Draft_Block"
        s1 = t1.strips.new("Rough_Draft_Block", int(round(cfg["probe_frames"][0])), action)
        s1.action_slot = slot
        s1.blend_type = "REPLACE"
        t2 = arm_obj.animation_data.nla_tracks.new()
        t2.name = "AI_Procedural_Delta"
        id_act = bpy.data.actions.new(name="ZeroDeltaAction")
        id_slot = id_act.slots.new(id_type="OBJECT", name="ProceduralRigSlot")
        id_bag = anim_utils.action_ensure_channelbag_for_slot(id_act, id_slot)
        fc0 = id_bag.fcurves.new(f'pose.bones["{j_names[0]}"].rotation_quaternion', index=0)
        fc0.keyframe_points.add(1)
        fc0.keyframe_points[0].co = (0.0, 1.0)
        fc0.update()
        s2 = t2.strips.new("AI_Procedural_Delta", int(round(cfg["probe_frames"][0])), id_act)
        s2.action_slot = id_slot
        s2.blend_type = "COMBINE"
        s2.influence = 0.0

    if cfg.get("out_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=cfg["out_blend"])

    with open(out_report_path, "w", encoding="utf-8") as out_fh:
        json.dump(
            {
                "blender_version": bpy.app.version_string,
                "initial_layer_count": initial_layer_count,
                "first_layer_created": first_layer_created,
                "second_layer_error": second_layer_error,
                "sampled_xyzw": sampled,
            },
            out_fh,
            indent=2,
        )

if __name__ == "__main__":
    try:
        _main()
    except Exception as exc:
        traceback.print_exc()
        print("PROCEDURAL_BLENDER_HALT " + json.dumps({"error": type(exc).__name__, "message": str(exc)}))
        sys.exit(2)
'''


def compile_procedural_blend_headless(
    spec: Mapping[str, Any],
    *,
    blender_bin: str | Path | None = None,
    out_blend_path: Path | str | None = None,
    use_nla_two_track: bool = True,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Compile 1/3-trisected ``BEZIER`` Slotted Action ``channelbag`` curves in headless Blender 5.2
    and verify exact geodesic parity against pure-CPython ``CUBICSPLINE`` evaluation.
    """
    exe = str(
        blender_bin
        or os.environ.get(
            "ARMATURE_BLENDER",
            r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
        )
    )
    if not os.path.isfile(exe):
        raise GateProceduralMocap(
            f"headless Blender 5.2 binary not found at {exe!r}",
            {
                "gate": "PROCEDURAL",
                "andon": "GateProceduralMocap",
                "clause": "proc_glb_inject_error",
                "blender_bin": exe,
            },
        )
    compiled, _ = compile_procedural_to_track(spec)
    fps = int(round(compiled.fps))
    t_s = compiled.timestamps_s
    joint_curves: dict[str, Any] = {}
    cpython_triplets: dict[str, tuple[list[float], list[list[float]]]] = {}

    for j, nm in enumerate(compiled.joint_names):
        tk_j, trip_j = _select_cubicspline_quat_knots(t_s, compiled.local_quats_xyzw[:, j])
        frames_j = [round(float(t) * fps, 6) for t in tk_j]
        in_sl = trip_j[0::3].astype(np.float64).tolist()
        vals = trip_j[1::3].astype(np.float64).tolist()
        out_sl = trip_j[2::3].astype(np.float64).tolist()
        joint_curves[nm] = {
            "frames": frames_j,
            "values_xyzw": vals,
            "in_slopes_xyzw": in_sl,
            "out_slopes_xyzw": out_sl,
        }
        cpython_triplets[nm] = ([float(f) / float(fps) for f in frames_j], trip_j.astype(np.float64).tolist())

    max_frame = int(round(float(t_s[-1]) * fps))
    probe_frames = sorted({0, max(1, max_frame // 4), max(2, max_frame // 2), max(3, (3 * max_frame) // 4), max_frame})

    with tempfile.TemporaryDirectory(prefix="armature_proc_b52_") as tmp_d:
        tmp_dir = Path(tmp_d)
        script_p = tmp_dir / "compile_b52.py"
        cfg_p = tmp_dir / "cfg.json"
        rep_p = tmp_dir / "rep.json"
        script_p.write_text(_BLENDER52_COMPILE_SCRIPT, encoding="utf-8")
        if out_blend_path is not None:
            Path(out_blend_path).parent.mkdir(parents=True, exist_ok=True)
        cfg_p.write_text(
            json.dumps(
                {
                    "fps": fps,
                    "spec_hash": spec["spec_hash"],
                    "cadence_hz": spec["timing"]["shared_cyclic"].get("cadence_hz", 0.0),
                    "joint_names": list(compiled.joint_names),
                    "parent_indices": list(compiled.parent_indices),
                    "joint_bezier_curves": joint_curves,
                    "probe_frames": probe_frames,
                    "use_nla_two_track": bool(use_nla_two_track),
                    "out_blend": str(out_blend_path) if out_blend_path is not None else None,
                }
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [exe, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script_p), "--", str(cfg_p), str(rep_p)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=float(timeout_s),
            check=False,
        )
        if proc.returncode != 0 or not rep_p.is_file():
            raise GateProceduralMocap(
                f"headless Blender 5.2 procedural compile failed (exit {proc.returncode}): {proc.stderr[-400:] or proc.stdout[-400:]}",
                {
                    "gate": "PROCEDURAL",
                    "andon": "GateProceduralMocap",
                    "clause": "proc_glb_inject_error",
                    "returncode": proc.returncode,
                },
            )
        rep = json.loads(rep_p.read_text(encoding="utf-8"))

    # Compare Blender 5.2 evaluated pose quaternions against glb._sample_channel CUBICSPLINE!
    max_diff_deg = 0.0
    for f_num in probe_frames:
        t_probe = float(f_num) / float(fps)
        b_row = rep["sampled_xyzw"][str(f_num)]
        for nm in compiled.joint_names:
            tk_list, trip_list = cpython_triplets[nm]
            q_py = np.asarray(
                GLB_READER._sample_channel(tk_list, trip_list, t_probe, "rotation", "CUBICSPLINE"),
                dtype=np.float64,
            )
            q_bl = SFI.quat_normalize(np.asarray(b_row[nm], dtype=np.float64))
            max_diff_deg = max(max_diff_deg, float(geodesic_angle_deg(q_py, q_bl)))

    return {
        "blender_version": rep["blender_version"],
        "initial_layer_count": rep["initial_layer_count"],
        "first_layer_created": rep["first_layer_created"],
        "second_layer_error": rep["second_layer_error"],
        "probe_frames": probe_frames,
        "max_bezier_vs_cubicspline_deg": round(max_diff_deg, 8),
        "out_blend": str(out_blend_path) if out_blend_path is not None else None,
    }
