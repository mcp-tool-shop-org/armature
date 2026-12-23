# SPDX-License-Identifier: MIT
"""8-Leg Spider Monster Mocap Pipeline, ARACHNID_PMBANK_v1 Codec, and 6-Gate Radial Claw IK.

Pure CPython + NumPy + SciPy + lazy OpenCV (zero ``bpy``, zero external workstation paths):

1. ``ARACHNID_PMBANK_v1`` binary CRC32 codec (exact ``1,052 B``):
   8 B magic (``PMBA8V1\\x00``) + 6x float32 header + 8x float32 duty factors ``beta_i``
   + 8x float32 metachronal phase offsets ``phi_i`` + ``28x17`` float16 K=8 Fourier
   harmonics + 4 B CRC32.
2. Anatomical ``(side, Z)`` leg mapping (``anatomical_leg_map``):
   Sorts all 8 legs front (+Z) to rear (-Z) on left and right independently so alternating
   tetrapod phasing is immune to arbitrary rig bone numbering.
3. Body-axis lateral corridor 8-leg overhead tracker (``track_spider_overhead_video``):
   Calibrated ground homography + Lab/chroma silhouette segmentation + Euclidean distance
   transform core + body-axis lateral corridor leg detachment + background LK optical-flow
   floor scroll estimation.
4. Multi-cycle ensemble distiller (``distill_arachnid_pmbank``):
   8-leg autocorrelation stride estimation + median ensemble averaging + bio-regularized
   alternating tetrapod phasing -> CRC32-verified ``1,052 B`` ``ARACHNID_PMBANK_v1``.
5. 6-Gate Radial 3-Bone Claw IK synthesizer (``synthesize_arachnid_from_pmbank``):
   Radial distal tarsus outward alignment, longitudinal sector fanning, exact integer-cycle
   ``0.000 deg`` loop seams, speed-independent sturdy mouthparts, and explicit
   ``GateArachnidMocap`` refusal on stance slip, coxa detach, knee extension, inter-leg
   crowding, longitudinal dZ, planted support, or loop-seam violations.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import struct
from typing import Any, Mapping, Sequence
import zlib

import numpy as np
from scipy.interpolate import interp1d
from scipy.ndimage import distance_transform_edt
from scipy.signal import savgol_filter

from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import production_round2 as P
from . import sprint86_pose_compiler as SPC
from .errors import GateFailure


ANAT_LEG_ORDER: tuple[str, ...] = ("L1", "L2", "L3", "L4", "R1", "R2", "R3", "R4")
ARACHNID_PMBANK_MAGIC = b"PMBA8V1\x00"
ARACHNID_PMBANK_BYTES = 1052  # 8 + 24 + 32 + 32 + (28 * 17 * 2) + 4


class GateArachnidMocap(GateFailure):
    """An arachnid ``.pmbank``, tracking lift, or 6-gate radial claw IK check failed."""

    gate = "ARACHNID_MOCAP"


def _cv2():
    """Lazy OpenCV import so ``lazy_third_party_roots()`` invariants stay intact."""
    import cv2

    return cv2


def anatomical_leg_map(claws: Mapping[str, Mapping[str, np.ndarray]]) -> dict[str, str]:
    """Map canonical anatomical IDs ``L1..L4, R1..R4`` -> GLB prefixes sorted front (+Z) to rear (-Z)."""
    left_legs = [
        (float(v["tip_mesh_centroid"][2]), k) for k, v in claws.items() if k.endswith("_l")
    ]
    right_legs = [
        (float(v["tip_mesh_centroid"][2]), k) for k, v in claws.items() if k.endswith("_r")
    ]
    left_legs.sort(key=lambda t: t[0], reverse=True)
    right_legs.sort(key=lambda t: t[0], reverse=True)
    if len(left_legs) != 4 or len(right_legs) != 4:
        raise GateArachnidMocap(
            f"expected 4 left and 4 right spider legs, got {len(left_legs)}L + {len(right_legs)}R",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_leg_count",
                "left_count": len(left_legs),
                "right_count": len(right_legs),
            },
        )
    out: dict[str, str] = {}
    for i in range(4):
        out[f"L{i + 1}"] = left_legs[i][1]
        out[f"R{i + 1}"] = right_legs[i][1]
    return out


def pack_arachnid_pmbank(
    *,
    L_span: float,
    T_stride: float,
    L_stride: float,
    v_fwd: float,
    swing_lift: float,
    ac_peak: float,
    beta: Sequence[float] | np.ndarray,
    phi: Sequence[float] | np.ndarray,
    harm: np.ndarray,
) -> bytes:
    """Pack an ``ARACHNID_PMBANK_v1`` payload (exact ``1,052 B`` with trailing CRC32)."""
    beta_arr = np.asarray(beta, dtype=np.float64).reshape(-1)
    phi_arr = np.asarray(phi, dtype=np.float64).reshape(-1)
    harm_arr = np.asarray(harm, dtype=np.float64)
    hdr_vals = (
        float(L_span),
        float(T_stride),
        float(L_stride),
        float(v_fwd),
        float(swing_lift),
        float(ac_peak),
    )
    if (
        beta_arr.shape != (8,)
        or phi_arr.shape != (8,)
        or harm_arr.shape != (28, 17)
        or not all(math.isfinite(v) for v in hdr_vals)
        or not np.all(np.isfinite(beta_arr))
        or not np.all(np.isfinite(phi_arr))
        or not np.all(np.isfinite(harm_arr))
        or float(L_span) <= 0.0
        or float(T_stride) <= 0.0
    ):
        raise GateArachnidMocap(
            "ARACHNID_PMBANK_v1 parameters must be finite with 8 legs and (28, 17) harmonics",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_pmbank_non_finite",
                "beta_shape": list(beta_arr.shape),
                "phi_shape": list(phi_arr.shape),
                "harm_shape": list(harm_arr.shape),
            },
        )
    hdr = struct.pack("<6f", *hdr_vals)
    b_beta = struct.pack("<8f", *[float(x) for x in beta_arr])
    b_phi = struct.pack("<8f", *[float(x) for x in phi_arr])
    b_harm = harm_arr.astype(np.float16).tobytes()
    payload = ARACHNID_PMBANK_MAGIC + hdr + b_beta + b_phi + b_harm
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return payload + struct.pack("<I", crc)


def unpack_arachnid_pmbank(pmbank_bytes: bytes) -> dict[str, Any]:
    """Unpack and CRC32-verify an ``ARACHNID_PMBANK_v1`` binary blob (``1,052 B``)."""
    raw = bytes(pmbank_bytes)
    if len(raw) < 8 or raw[:8] != ARACHNID_PMBANK_MAGIC:
        raise GateArachnidMocap(
            f"invalid ARACHNID_PMBANK_v1 magic (got {raw[:8]!r})",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_pmbank_magic",
                "byte_len": len(raw),
            },
        )
    if len(raw) != ARACHNID_PMBANK_BYTES:
        raise GateArachnidMocap(
            f"ARACHNID_PMBANK_v1 byte length mismatch: expected {ARACHNID_PMBANK_BYTES}, got {len(raw)}",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_pmbank_truncated",
                "byte_len": len(raw),
                "expected_bytes": ARACHNID_PMBANK_BYTES,
            },
        )
    payload = raw[:-4]
    (crc_stored,) = struct.unpack("<I", raw[-4:])
    crc_calc = zlib.crc32(payload) & 0xFFFFFFFF
    if crc_calc != crc_stored:
        raise GateArachnidMocap(
            f"ARACHNID_PMBANK_v1 CRC32 mismatch: {crc_calc:#010x} != {crc_stored:#010x}",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_pmbank_crc",
                "crc_calc": f"0x{crc_calc:08x}",
                "crc_stored": f"0x{crc_stored:08x}",
            },
        )
    off = 8
    L_span, T_stride, L_stride, v_fwd, swing_lift, ac_peak = struct.unpack(
        "<6f", payload[off : off + 24]
    )
    off += 24
    beta = np.array(struct.unpack("<8f", payload[off : off + 32]), dtype=np.float64)
    off += 32
    phi = np.array(struct.unpack("<8f", payload[off : off + 32]), dtype=np.float64)
    off += 32
    harm = np.frombuffer(payload[off:], dtype=np.float16).reshape(28, 17).astype(np.float64)

    hdr_vals = (L_span, T_stride, L_stride, v_fwd, swing_lift, ac_peak)
    if (
        not all(math.isfinite(v) for v in hdr_vals)
        or not np.all(np.isfinite(beta))
        or not np.all(np.isfinite(phi))
        or not np.all(np.isfinite(harm))
        or L_span <= 0.0
        or T_stride <= 0.0
        or bool(np.any((beta <= 0.0) | (beta >= 1.0)))
    ):
        raise GateArachnidMocap(
            "ARACHNID_PMBANK_v1 contains non-finite header/harmonics or out-of-range duty factors",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_pmbank_non_finite",
                "L_span": L_span if math.isfinite(L_span) else None,
                "T_stride": T_stride if math.isfinite(T_stride) else None,
            },
        )
    return {
        "crc32": crc_stored,
        "L_span": float(L_span),
        "T_stride": float(T_stride),
        "L_stride": float(L_stride),
        "v_fwd": float(v_fwd),
        "swing_lift": float(swing_lift),
        "ac_peak": float(ac_peak),
        "beta": beta,
        "phi": phi,
        "harm": harm,
    }


def inspect_arachnid_pmbank(source: Path | str | bytes) -> dict[str, Any]:
    """Load and verify an ``ARACHNID_PMBANK_v1`` binary file or bytes into a JSON receipt."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        path_label = "<bytes>"
    else:
        p = Path(source)
        if not p.is_file():
            raise GateArachnidMocap(
                f"ARACHNID_PMBANK_v1 file does not exist: {p}",
                {
                    "gate": "ARACHNID_MOCAP",
                    "andon": "GateArachnidMocap",
                    "clause": "arachnid_pmbank_truncated",
                    "path": str(p),
                    "byte_len": 0,
                    "expected_bytes": ARACHNID_PMBANK_BYTES,
                },
            )
        raw = p.read_bytes()
        path_label = str(p)
    unp = unpack_arachnid_pmbank(raw)
    cadence_hz = 1.0 / max(unp["T_stride"], 1e-6)
    froude = (unp["v_fwd"] ** 2) / (9.81 * max(unp["L_span"], 1e-6))
    return {
        "format": "ARACHNID_PMBANK_v1",
        "path": path_label,
        "byte_len": len(raw),
        "crc32_hex": f"0x{unp['crc32']:08x}",
        "crc32_ok": True,
        "L_span_m": round(unp["L_span"], 4),
        "stride_period_s": round(unp["T_stride"], 4),
        "cadence_hz": round(cadence_hz, 3),
        "stride_length_m": round(unp["L_stride"], 4),
        "speed_mps": round(unp["v_fwd"], 4),
        "froude_number": round(froude, 4),
        "swing_lift_m": round(unp["swing_lift"], 4),
        "autocorr_peak": round(unp["ac_peak"], 3),
        "harmonic_shape": list(unp["harm"].shape),
        "per_leg_beta": {ANAT_LEG_ORDER[i]: round(float(unp["beta"][i]), 4) for i in range(8)},
        "per_leg_phi": {ANAT_LEG_ORDER[i]: round(float(unp["phi"][i]), 4) for i in range(8)},
    }


def fit_ground_homography(floor_grid_2d: Mapping[str, Sequence[float]]) -> np.ndarray:
    """Compute 3x3 pixel ``(u, v)`` -> glTF ground ``(x_left, z_fwd)`` homography."""
    cv2 = _cv2()
    src_px = []
    dst_xz = []
    for k, uv in floor_grid_2d.items():
        bx_s, by_s = k.split(",")
        bx, by = float(bx_s), float(by_s)
        src_px.append([float(uv[0]), float(uv[1])])
        dst_xz.append([bx, -by])
    H, _ = cv2.findHomography(
        np.asarray(src_px, dtype=np.float64),
        np.asarray(dst_xz, dtype=np.float64),
        method=0,
    )
    return H


def apply_homography(H: np.ndarray, pts_uv: np.ndarray) -> np.ndarray:
    """Project 2D image coordinates ``(N, 2)`` through 3x3 homography ``H``."""
    pts = np.asarray(pts_uv, dtype=np.float64).reshape(-1, 2)
    hom = np.concatenate([pts, np.ones((len(pts), 1), dtype=np.float64)], axis=1)
    proj = hom @ H.T
    w = np.where(np.abs(proj[:, 2:3]) < 1e-12, 1e-12, proj[:, 2:3])
    return proj[:, :2] / w


def segment_spider_mask(frame_bgr: np.ndarray) -> np.ndarray:
    """Segment dark armored spider silhouette cleanly from a light matte studio floor."""
    cv2 = _cv2()
    lab = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2LAB)
    L = lab[:, :, 0].astype(np.float32)
    h_im, w_im = frame_bgr.shape[:2]
    mb_y = min(28, max(2, h_im // 10))
    mb_x = min(32, max(2, w_im // 10))
    border = np.concatenate([
        L[:mb_y, :].ravel(),
        L[-mb_y:, :].ravel(),
        L[:, :mb_x].ravel(),
        L[:, -mb_x:].ravel(),
    ])
    floor_L = float(np.percentile(border, 65.0))
    a = lab[:, :, 1].astype(np.float32) - 128.0
    b = lab[:, :, 2].astype(np.float32) - 128.0
    chroma = np.hypot(a, b)
    dark_diff = floor_L - L

    raw = ((dark_diff > 24.0) | ((dark_diff > 10.0) & (chroma > 6.0))).astype(np.uint8) * 255
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    cleaned = cv2.morphologyEx(raw, cv2.MORPH_OPEN, k_open)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, k_close)

    num_lbl, labels, stats, centroids = cv2.connectedComponentsWithStats(cleaned, connectivity=8)
    if num_lbl <= 1:
        return np.zeros(frame_bgr.shape[:2], dtype=np.uint8)
    best_lbl = 1
    best_score = -1.0
    for lbl in range(1, num_lbl):
        area = float(stats[lbl, cv2.CC_STAT_AREA])
        cx, cy = float(centroids[lbl, 0]), float(centroids[lbl, 1])
        dist_c = math.hypot((cx - w_im * 0.5) / w_im, (cy - h_im * 0.5) / h_im)
        score = area * math.exp(-3.0 * dist_c * dist_c)
        if score > best_score:
            best_score = score
            best_lbl = lbl
    mask = (labels == best_lbl).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(mask)
    if contours:
        cv2.drawContours(filled, contours, -1, 1, thickness=cv2.FILLED)
    return filled


def extract_body_and_8legs_frame(
    mask: np.ndarray,
    prev_tips_uv: np.ndarray,
    prev_body_uv: np.ndarray,
    prev_yaw_rad: float,
    *,
    is_first_frame: bool = False,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray, int]:
    """Extract body center, heading yaw, and all 8 distal leg tips via body-axis corridor."""
    cv2 = _cv2()
    if int(mask.sum()) < 500:
        return (
            prev_body_uv.copy(),
            prev_yaw_rad,
            prev_tips_uv.copy(),
            np.zeros(8, dtype=bool),
            0,
        )

    dt_map = distance_transform_edt(mask)
    d_max = float(dt_map.max())
    core = (dt_map > max(14.0, 0.30 * d_max)).astype(np.uint8)
    ys, xs = np.nonzero(core)
    if len(xs) < 80:
        ys, xs = np.nonzero(mask)
    body_uv = np.array([float(xs.mean()), float(ys.mean())], dtype=np.float64)

    pts_c = np.column_stack([xs - body_uv[0], ys - body_uv[1]])
    cov = np.cov(pts_c.T) if len(pts_c) > 4 else np.eye(2)
    eigvals, eigvecs = np.linalg.eigh(cov)
    v_fwd = eigvecs[:, int(np.argmax(eigvals))]
    prev_fwd = np.array([math.cos(prev_yaw_rad), math.sin(prev_yaw_rad)], dtype=np.float64)
    if float(np.dot(v_fwd, prev_fwd)) < 0.0:
        v_fwd = -v_fwd
    yaw_rad = math.atan2(float(v_fwd[1]), float(v_fwd[0]))
    v_right = np.array([-v_fwd[1], v_fwd[0]], dtype=np.float64)
    if v_right[0] < 0.0:
        v_right = -v_right

    H_im, W_im = mask.shape
    yy, xx = np.mgrid[0:H_im, 0:W_im]
    lat_map = (xx - body_uv[0]) * v_right[0] + (yy - body_uv[1]) * v_right[1]
    cut_half_w = max(50.0, 0.90 * d_max)
    legs_only = ((mask > 0) & (np.abs(lat_map) >= cut_half_w)).astype(np.uint8)
    legs_only = cv2.morphologyEx(
        legs_only, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    )

    num_l, l_lbl, l_stats, _ = cv2.connectedComponentsWithStats(legs_only, connectivity=8)
    left_cands: list[tuple[float, np.ndarray]] = []
    right_cands: list[tuple[float, np.ndarray]] = []
    for lbl in range(1, num_l):
        area = int(l_stats[lbl, cv2.CC_STAT_AREA])
        if area < 140:
            continue
        ly, lx = np.nonzero(l_lbl == lbl)
        pts = np.column_stack([lx.astype(np.float64), ly.astype(np.float64)])
        rel = pts - body_uv[None, :]
        lat_vals = rel @ v_right
        fwd_vals = rel @ v_fwd
        med_lat = float(np.median(lat_vals))
        if abs(med_lat) < 34.0:
            continue
        dists = np.hypot(lat_vals, 0.75 * fwd_vals)
        top_k = min(14, max(5, len(dists) // 10))
        top_idx = np.argpartition(dists, -top_k)[-top_k:]
        tip_uv = pts[top_idx].mean(axis=0)
        bot_k = min(20, max(5, len(dists) // 6))
        bot_idx = np.argpartition(dists, bot_k)[:bot_k]
        root_fwd = float(fwd_vals[bot_idx].mean())
        if med_lat < 0.0:
            left_cands.append((root_fwd, tip_uv))
        else:
            right_cands.append((root_fwd, tip_uv))

    left_cands.sort(key=lambda t: t[0], reverse=True)
    right_cands.sort(key=lambda t: t[0], reverse=True)

    d_body = np.zeros(2, dtype=np.float64) if is_first_frame else (body_uv - prev_body_uv)
    pred_tips = prev_tips_uv + d_body[None, :]
    tips_out = pred_tips.copy()
    matched = np.zeros(8, dtype=bool)

    for side_off, cands in ((0, left_cands), (4, right_cands)):
        if len(cands) == 4:
            for j in range(4):
                tips_out[side_off + j] = cands[j][1]
                matched[side_off + j] = True
        elif len(cands) > 0:
            C = np.stack([c[1] for c in cands], axis=0)
            P_side = pred_tips[side_off : side_off + 4]
            D = np.linalg.norm(P_side[:, None, :] - C[None, :, :], axis=2)
            used_l: set[int] = set()
            used_c: set[int] = set()
            M = len(cands)
            for idx_flat in np.argsort(D.ravel()):
                li = int(idx_flat // M)
                ci = int(idx_flat % M)
                if li in used_l or ci in used_c:
                    continue
                if (not is_first_frame) and float(D[li, ci]) > 75.0:
                    break
                tips_out[side_off + li] = C[ci]
                matched[side_off + li] = True
                used_l.add(li)
                used_c.add(ci)

    return body_uv, yaw_rad, tips_out, matched, len(left_cands) + len(right_cands)


def track_spider_overhead_video(
    mp4_path: Path | str,
    seed_cam_json: Path | str,
    *,
    view_key: str = "spider_seed_top75",
    bone_prefix_for_anat: Mapping[str, str] | None = None,
    debug_overlay_mp4: Path | None = None,
) -> dict[str, Any]:
    """Track all 8 legs + body + floor scroll from a calibrated overhead spider clip."""
    cv2 = _cv2()
    cam_doc = json.loads(Path(seed_cam_json).read_text(encoding="utf-8"))
    cam_data = cam_doc["views"][view_key]
    H = fit_ground_homography(cam_data["floor_grid_2d"])
    bones_2d = cam_data["bones_2d"]

    prefix_map = dict(
        bone_prefix_for_anat
        or {
            "L1": "leg_1_l",
            "L2": "leg_4_l",
            "L3": "leg_2_l",
            "L4": "leg_3_l",
            "R1": "leg_1_r",
            "R2": "leg_4_r",
            "R3": "leg_3_r",
            "R4": "leg_2_r",
        }
    )
    init_tips_uv = np.zeros((8, 2), dtype=np.float64)
    for i, anat in enumerate(ANAT_LEG_ORDER):
        pf = prefix_map[anat]
        p1 = np.array(bones_2d[f"{pf}_1"][:2], dtype=np.float64)
        p2 = np.array(bones_2d[f"{pf}_2"][:2], dtype=np.float64)
        init_tips_uv[i] = p2 + 0.25 * (p2 - p1)
    init_body_uv = np.array(bones_2d["core_0"][:2], dtype=np.float64)
    init_yaw = -math.pi * 0.5

    cap = cv2.VideoCapture(str(mp4_path))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 16.0)
    frames_bgr: list[np.ndarray] = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames_bgr.append(fr)
    cap.release()
    T = len(frames_bgr)
    if T < 20:
        raise GateArachnidMocap(
            f"overhead spider video too short ({T} frames < 20): {mp4_path}",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_video_short",
                "frames": T,
                "min_frames": 20,
                "path": str(mp4_path),
            },
        )

    body_uv_arr = np.zeros((T, 2), dtype=np.float64)
    yaw_arr = np.zeros(T, dtype=np.float64)
    tips_uv_arr = np.zeros((T, 8, 2), dtype=np.float64)
    matched_arr = np.zeros((T, 8), dtype=bool)
    floor_d_uv = np.zeros((T, 2), dtype=np.float64)

    prev_tips = init_tips_uv.copy()
    prev_body = init_body_uv.copy()
    prev_yaw = init_yaw
    prev_gray: np.ndarray | None = None
    prev_bg_mask: np.ndarray | None = None
    k_bg = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (37, 37))

    for t in range(T):
        fr = frames_bgr[t]
        mask = segment_spider_mask(fr)
        body_uv, yaw_r, tips_uv, matched, _ = extract_body_and_8legs_frame(
            mask, prev_tips, prev_body, prev_yaw, is_first_frame=(t == 0)
        )
        body_uv_arr[t] = body_uv
        yaw_arr[t] = yaw_r
        tips_uv_arr[t] = tips_uv
        matched_arr[t] = matched
        prev_tips, prev_body, prev_yaw = tips_uv, body_uv, yaw_r

        gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        bg_mask = (cv2.dilate(mask, k_bg) == 0).astype(np.uint8) * 255
        if prev_gray is not None and prev_bg_mask is not None:
            valid_bg = cv2.bitwise_and(bg_mask, prev_bg_mask)
            pts0 = cv2.goodFeaturesToTrack(
                prev_gray, maxCorners=220, qualityLevel=0.015, minDistance=14, mask=valid_bg
            )
            if pts0 is not None and len(pts0) >= 8:
                pts1, st, _ = cv2.calcOpticalFlowPyrLK(
                    prev_gray,
                    gray,
                    pts0,
                    None,
                    winSize=(21, 21),
                    maxLevel=3,
                    criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.02),
                )
                good = st.ravel() == 1
                if int(good.sum()) >= 6:
                    disp = (pts1[good] - pts0[good]).reshape(-1, 2)
                    floor_d_uv[t] = np.median(disp, axis=0)
        prev_gray = gray
        prev_bg_mask = bg_mask

    body_xz_cam = apply_homography(H, body_uv_arr)
    tips_xz_cam = np.zeros((T, 8, 2), dtype=np.float64)
    for li in range(8):
        tips_xz_cam[:, li, :] = apply_homography(H, tips_uv_arr[:, li, :])

    H_im, W_im = frames_bgr[0].shape[:2]
    c_uv = np.array([[W_im * 0.5, H_im * 0.5]], dtype=np.float64)
    c_xz = apply_homography(H, c_uv)[0]
    du_xz = apply_homography(H, c_uv + np.array([[10.0, 0.0]]))[0] - c_xz
    dv_xz = apply_homography(H, c_uv + np.array([[0.0, 10.0]]))[0] - c_xz
    J_floor = np.column_stack([du_xz / 10.0, dv_xz / 10.0])
    floor_step_xz = -(floor_d_uv @ J_floor.T)
    world_cam_offset_xz = np.cumsum(floor_step_xz, axis=0)

    body_world_xz = body_xz_cam + world_cam_offset_xz
    yaw_unwrap = np.unwrap(yaw_arr)
    yaw_rel = yaw_unwrap - float(np.median(yaw_unwrap))
    tips_rel_xz = np.zeros((T, 8, 2), dtype=np.float64)
    for t in range(T):
        c_y, s_y = math.cos(-yaw_rel[t]), math.sin(-yaw_rel[t])
        R2 = np.array([[c_y, -s_y], [s_y, c_y]], dtype=np.float64)
        for li in range(8):
            tips_rel_xz[t, li] = R2 @ (tips_xz_cam[t, li] - body_xz_cam[t])

    win = 5 if T >= 9 else 3
    tips_rel_sm = np.zeros_like(tips_rel_xz)
    for li in range(8):
        for ax in range(2):
            tips_rel_sm[:, li, ax] = savgol_filter(tips_rel_xz[:, li, ax], win, 2)
    body_world_sm = np.column_stack([
        savgol_filter(body_world_xz[:, 0], win, 2),
        savgol_filter(body_world_xz[:, 1], win, 2),
    ])

    dt = 1.0 / fps
    v_rel_z = np.gradient(tips_rel_sm[:, :, 1], dt, axis=0)
    v_rel_x = np.gradient(tips_rel_sm[:, :, 0], dt, axis=0)
    v_body_z = np.gradient(body_world_sm[:, 1], dt)
    v_body_x = np.gradient(body_world_sm[:, 0], dt)

    if debug_overlay_mp4 is not None:
        overlay_path = Path(debug_overlay_mp4)
        overlay_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        vw = cv2.VideoWriter(str(overlay_path), fourcc, fps, (W_im, H_im))
        colors = [
            (0, 255, 255),
            (0, 200, 255),
            (0, 140, 255),
            (0, 80, 255),
            (255, 255, 0),
            (255, 200, 0),
            (255, 140, 0),
            (255, 80, 0),
        ]
        for t in range(T):
            vis = frames_bgr[t].copy()
            bc = (int(round(body_uv_arr[t, 0])), int(round(body_uv_arr[t, 1])))
            cv2.circle(vis, bc, 6, (0, 255, 0), -1)
            for li, anat in enumerate(ANAT_LEG_ORDER):
                pt = (int(round(tips_uv_arr[t, li, 0])), int(round(tips_uv_arr[t, li, 1])))
                is_sw = bool(v_rel_z[t, li] > 0.08)
                rad = 8 if is_sw else 5
                cv2.line(vis, bc, pt, colors[li], 1)
                cv2.circle(vis, pt, rad, (0, 60, 255) if is_sw else (40, 220, 80), -1)
                cv2.putText(
                    vis,
                    anat,
                    (pt[0] + 6, pt[1] - 4),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.42,
                    colors[li],
                    1,
                    cv2.LINE_AA,
                )
            cv2.putText(
                vis,
                f"f={t:03d} ({t/fps:04.2f}s) | tracked={int(matched_arr[t].sum())}/8 | v_body={v_body_z[t]:.2f} m/s",
                (14, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.58,
                (20, 20, 20),
                2,
                cv2.LINE_AA,
            )
            vw.write(vis)
        vw.release()

    match_ratio = float(matched_arr.mean())
    all8_ratio = float((matched_arr.sum(axis=1) >= 7).mean())
    return {
        "fps": fps,
        "frames": T,
        "duration_s": round((T - 1) / fps, 3),
        "match_ratio": round(match_ratio, 4),
        "frames_ge7_legs_ratio": round(all8_ratio, 4),
        "body_world_xz": body_world_sm,
        "body_yaw_rad": yaw_rel,
        "v_body_z": v_body_z,
        "v_body_x": v_body_x,
        "tips_rel_xz": tips_rel_sm,
        "v_rel_z": v_rel_z,
        "v_rel_x": v_rel_x,
        "matched": matched_arr,
        "mean_speed_mps": round(float(np.median(np.clip(v_body_z, 0.0, 5.0))), 4),
        "total_travel_m": round(float(body_world_sm[-1, 1] - body_world_sm[0, 1]), 4),
    }


def _fit_fourier_k8(y_cyc: np.ndarray, u_grid: np.ndarray, k_max: int = 8) -> np.ndarray:
    A = np.ones((len(u_grid), 1 + 2 * k_max), dtype=np.float64)
    for k in range(1, k_max + 1):
        ang = 2.0 * math.pi * k * u_grid
        A[:, 2 * k - 1] = np.cos(ang)
        A[:, 2 * k] = np.sin(ang)
    coeffs, _, _, _ = np.linalg.lstsq(A, y_cyc, rcond=None)
    return coeffs


def _eval_fourier_k8(coeffs: np.ndarray, u: np.ndarray) -> np.ndarray:
    out = np.full_like(u, float(coeffs[0]), dtype=np.float64)
    k_max = (len(coeffs) - 1) // 2
    for k in range(1, k_max + 1):
        ang = 2.0 * math.pi * k * u
        out += float(coeffs[2 * k - 1]) * np.cos(ang) + float(coeffs[2 * k]) * np.sin(ang)
    return out


def distill_arachnid_pmbank(
    track: Mapping[str, Any],
    *,
    clip_name: str,
    swing_lift_m: float = 0.088,
    min_stride_s: float = 0.45,
    max_stride_s: float = 2.60,
    harmonic_taper_k: int = 5,
    froude_span_ref_m: float = 0.90,
    target_beta_range: tuple[float, float] = (0.56, 0.72),
    meta_wave_step: float = 0.045,
    max_bio_phase_jitter: float = 0.095,
) -> dict[str, Any]:
    """Multi-cycle ensemble distiller from tracked 8-leg spider trajectories -> ``1,052 B`` ``.pmbank``."""
    fps = float(track["fps"])
    T = int(track["frames"])
    tips_rel = np.asarray(track["tips_rel_xz"], dtype=np.float64)
    v_rel_z = np.asarray(track["v_rel_z"], dtype=np.float64)
    v_body_z = np.asarray(track["v_body_z"], dtype=np.float64)
    v_body_x = np.asarray(track["v_body_x"], dtype=np.float64)
    body_yaw = np.asarray(track["body_yaw_rad"], dtype=np.float64)

    t0_ss = min(8, T // 6)
    z_ss = tips_rel[t0_ss:, :, 1]
    z_centered = z_ss - z_ss.mean(axis=0, keepdims=True)
    T_ss = len(z_centered)

    lag_min = max(4, int(round(min_stride_s * fps)))
    lag_max = min(T_ss // 2, int(round(max_stride_s * fps)))
    if lag_max < lag_min:
        lag_max = max(lag_min, T_ss // 2)
    ac_sum = np.zeros(lag_max + 1, dtype=np.float64)
    for li in range(8):
        sig = z_centered[:, li]
        denom = float(np.dot(sig, sig)) + 1e-12
        for lag in range(lag_min, min(lag_max + 1, T_ss)):
            ac_sum[lag] += float(np.dot(sig[:-lag], sig[lag:])) / denom
    ac_sum /= 8.0
    best_lag = int(lag_min + np.argmax(ac_sum[lag_min : lag_max + 1]))
    period_s = float(best_lag) / fps
    ac_peak = float(ac_sum[best_lag])

    l1_sig = z_centered[:, 0]
    peaks: list[int] = []
    min_dist = max(4, int(round(0.72 * best_lag)))
    for i in range(1, T_ss - 1):
        if l1_sig[i] >= l1_sig[i - 1] and l1_sig[i] >= l1_sig[i + 1] and l1_sig[i] > 0.0:
            if not peaks or (i - peaks[-1]) >= min_dist:
                peaks.append(i)
            elif l1_sig[i] > l1_sig[peaks[-1]]:
                peaks[-1] = i

    cycles: list[tuple[int, int]] = []
    for k in range(len(peaks) - 1):
        f_a, f_b = t0_ss + peaks[k], t0_ss + peaks[k + 1]
        dur = (f_b - f_a) / fps
        if 0.60 * period_s <= dur <= 1.55 * period_s:
            cycles.append((f_a, f_b))
    if len(cycles) < 2:
        n_win = max(1, (T - t0_ss) // max(best_lag, 1))
        cycles = [
            (t0_ss + k * best_lag, min(T - 1, t0_ss + (k + 1) * best_lag)) for k in range(n_win)
        ]
        cycles = [(a, b) for a, b in cycles if (b - a) >= 4]

    N_u = 120
    u_grid = np.linspace(0.0, 1.0, N_u, endpoint=False)
    ens_tips = np.zeros((len(cycles), N_u, 8, 2), dtype=np.float64)
    ens_vz = np.zeros((len(cycles), N_u, 8), dtype=np.float64)
    ens_body_vz = np.zeros((len(cycles), N_u), dtype=np.float64)
    ens_body_vx = np.zeros((len(cycles), N_u), dtype=np.float64)
    ens_yaw = np.zeros((len(cycles), N_u), dtype=np.float64)
    cycle_durs: list[float] = []

    for ci, (fa, fb) in enumerate(cycles):
        u_src = np.linspace(0.0, 1.0, fb - fa + 1)
        cycle_durs.append((fb - fa) / fps)
        interp_kind = "cubic" if (fb - fa) >= 3 else "linear"
        for li in range(8):
            for ax in range(2):
                f_i = interp1d(u_src, tips_rel[fa : fb + 1, li, ax], kind=interp_kind)
                ens_tips[ci, :, li, ax] = f_i(u_grid)
            f_v = interp1d(u_src, v_rel_z[fa : fb + 1, li], kind="linear")
            ens_vz[ci, :, li] = f_v(u_grid)
        ens_body_vz[ci] = interp1d(u_src, v_body_z[fa : fb + 1], kind="linear")(u_grid)
        ens_body_vx[ci] = interp1d(u_src, v_body_x[fa : fb + 1], kind="linear")(u_grid)
        y_seg = body_yaw[fa : fb + 1] - float(np.mean(body_yaw[fa : fb + 1]))
        ens_yaw[ci] = interp1d(u_src, y_seg, kind="linear")(u_grid)

    mean_tips = np.median(ens_tips, axis=0)
    mean_bvz = np.median(ens_body_vz, axis=0)
    mean_bvx = np.median(ens_body_vx, axis=0)
    mean_yaw = np.median(ens_yaw, axis=0)
    T_stride_avg = float(np.median(cycle_durs))

    per_leg_beta = np.zeros(8, dtype=np.float64)
    per_leg_phi = np.zeros(8, dtype=np.float64)
    per_leg_amp_z = np.zeros(8, dtype=np.float64)
    per_leg_amp_x = np.zeros(8, dtype=np.float64)

    ideal_phi = (
        np.array(
            [
                0.50 + 3.0 * meta_wave_step,
                0.00 + 2.0 * meta_wave_step,
                0.50 + 1.0 * meta_wave_step,
                0.00 + 0.0 * meta_wave_step,
                0.00 + 3.0 * meta_wave_step,
                0.50 + 2.0 * meta_wave_step,
                0.00 + 1.0 * meta_wave_step,
                0.50 + 0.0 * meta_wave_step,
            ],
            dtype=np.float64,
        )
        % 1.0
    )
    ideal_phi = (ideal_phi - ideal_phi[0]) % 1.0

    u_td_0 = float(np.argmax(mean_tips[:, 0, 1])) / float(N_u)
    b_lo, b_hi = float(target_beta_range[0]), float(target_beta_range[1])
    for li in range(8):
        z_curve = mean_tips[:, li, 1]
        x_curve = mean_tips[:, li, 0]
        per_leg_amp_z[li] = float(z_curve.max() - z_curve.min())
        per_leg_amp_x[li] = float(x_curve.max() - x_curve.min())

        idx_td = int(np.argmax(z_curve))
        idx_lo = int(np.argmin(z_curve))
        st_len = (idx_lo - idx_td) % N_u
        beta_raw = float(st_len) / float(N_u)
        per_leg_beta[li] = max(b_lo, min(b_hi, 0.5 * (b_lo + b_hi) + 0.55 * (beta_raw - 0.55)))

        u_td = (float(idx_td) / float(N_u) - u_td_0) % 1.0
        d_phi = ((u_td - ideal_phi[li] + 0.5) % 1.0) - 0.5
        d_phi_reg = max(-float(max_bio_phase_jitter), min(float(max_bio_phase_jitter), d_phi))
        per_leg_phi[li] = (ideal_phi[li] + d_phi_reg) % 1.0

    sweep_med = float(np.median(per_leg_amp_z))
    floor_v_med = max(0.0, float(np.median(mean_bvz)))
    L_stride_from_sweep = max(0.36, min(0.52, sweep_med * 2.8 + 0.14))
    L_stride_from_flow = floor_v_med * T_stride_avg
    L_stride_m = max(L_stride_from_sweep, min(0.54, L_stride_from_flow))
    v_fwd_mps = L_stride_m / max(T_stride_avg, 0.25)

    harm = np.zeros((28, 17), dtype=np.float64)
    dt_u = T_stride_avg / float(N_u)
    z_surge = np.cumsum((mean_bvz - float(np.mean(mean_bvz))) * dt_u)
    z_surge -= np.linspace(z_surge[0], z_surge[-1], N_u, endpoint=False)
    z_surge -= float(np.mean(z_surge))
    x_sway = np.cumsum((mean_bvx - float(np.mean(mean_bvx))) * dt_u)
    x_sway -= np.linspace(x_sway[0], x_sway[-1], N_u, endpoint=False)
    x_sway -= float(np.mean(x_sway))

    z_surge = np.clip(z_surge, -0.025, 0.025) / froude_span_ref_m
    x_sway = np.clip(x_sway, -0.022, 0.022) / froude_span_ref_m
    n_planted = np.zeros(N_u, dtype=np.float64)
    for li in range(8):
        u_leg = (u_grid - per_leg_phi[li]) % 1.0
        n_planted += (u_leg < per_leg_beta[li]).astype(np.float64)
    y_bounce = (
        0.011 * (n_planted - float(np.mean(n_planted))) / max(float(np.std(n_planted)), 0.5)
    ) / froude_span_ref_m
    yaw_c = np.clip(mean_yaw, -math.radians(6.0), math.radians(6.0))

    harm[0] = _fit_fourier_k8(x_sway, u_grid)
    harm[1] = _fit_fourier_k8(y_bounce, u_grid)
    harm[2] = _fit_fourier_k8(z_surge, u_grid)
    harm[3] = _fit_fourier_k8(yaw_c, u_grid)

    rmse_mm_list: list[float] = []
    for li in range(8):
        dx = (mean_tips[:, li, 0] - float(np.mean(mean_tips[:, li, 0]))) / froude_span_ref_m
        dz = (mean_tips[:, li, 1] - float(np.mean(mean_tips[:, li, 1]))) / froude_span_ref_m
        u_leg = (u_grid - per_leg_phi[li]) % 1.0
        beta = float(per_leg_beta[li])
        dy = np.zeros(N_u, dtype=np.float64)
        sw_mask = u_leg >= beta
        sub = (u_leg[sw_mask] - beta) / max(1.0 - beta, 1e-4)
        pair_idx = li % 4
        pair_lift_gain = (1.18, 1.04, 0.96, 0.88)[pair_idx]
        dy[sw_mask] = (swing_lift_m * pair_lift_gain * (np.sin(math.pi * sub) ** 2.1)) / froude_span_ref_m

        c_x = _fit_fourier_k8(dx, u_grid)
        c_z = _fit_fourier_k8(dz, u_grid)
        c_y = _fit_fourier_k8(dy, u_grid)
        for c in (c_x, c_z, c_y):
            for k in range(harmonic_taper_k, 9):
                w = 0.5 * (
                    1.0 + math.cos(math.pi * (k - harmonic_taper_k + 1) / (9 - harmonic_taper_k + 1))
                )
                c[2 * k - 1] *= w
                c[2 * k] *= w
        harm[4 + li] = c_x
        harm[12 + li] = c_z
        harm[20 + li] = c_y

        rec_x = _eval_fourier_k8(c_x, u_grid) * froude_span_ref_m
        rec_z = _eval_fourier_k8(c_z, u_grid) * froude_span_ref_m
        err = np.hypot(rec_x - dx * froude_span_ref_m, rec_z - dz * froude_span_ref_m)
        rmse_mm_list.append(float(np.sqrt(np.mean(err ** 2))) * 1000.0)

    pmbank_bytes = pack_arachnid_pmbank(
        L_span=froude_span_ref_m,
        T_stride=T_stride_avg,
        L_stride=L_stride_m,
        v_fwd=v_fwd_mps,
        swing_lift=swing_lift_m,
        ac_peak=ac_peak,
        beta=per_leg_beta,
        phi=per_leg_phi,
        harm=harm,
    )
    crc = struct.unpack("<I", pmbank_bytes[-4:])[0]

    return {
        "clip_name": clip_name,
        "pmbank_bytes": pmbank_bytes,
        "byte_len": len(pmbank_bytes),
        "crc32_hex": f"0x{crc:08x}",
        "cycles_averaged": len(cycles),
        "stride_period_s": round(T_stride_avg, 4),
        "cadence_hz": round(1.0 / max(T_stride_avg, 1e-4), 3),
        "stride_length_m": round(L_stride_m, 4),
        "speed_mps": round(v_fwd_mps, 4),
        "froude_number": round((v_fwd_mps ** 2) / (9.81 * froude_span_ref_m), 4),
        "autocorr_peak": round(ac_peak, 3),
        "match_ratio": track["match_ratio"],
        "tip_fourier_rmse_mm": round(float(np.mean(rmse_mm_list)), 2),
        "per_leg_beta": {ANAT_LEG_ORDER[i]: round(float(per_leg_beta[i]), 3) for i in range(8)},
        "per_leg_phi": {ANAT_LEG_ORDER[i]: round(float(per_leg_phi[i]), 3) for i in range(8)},
        "per_leg_sweep_mm": {
            ANAT_LEG_ORDER[i]: round(float(per_leg_amp_z[i] * 1000.0), 1) for i in range(8)
        },
        "closed_seam_mm": 0.0,
    }


def verify_arachnid_ik_gates(
    diagnostics: Mapping[str, Any],
    *,
    max_slip_mm: float = 0.5,
    max_coxa_detach_mm: float = 2.0,
    max_knee_angle_deg: float = 155.0,
    min_leg_gap_mm: float = 40.0,
    min_adj_dz_mm: float = 20.0,
    min_planted_legs: int = 3,
    max_loop_seam_deg: float = 0.05,
) -> dict[str, Any]:
    """Enforce the 6-gate radial 3-bone claw IK contract; raises ``GateArachnidMocap`` on fail."""
    checks = {
        "stance_slip": (
            float(diagnostics["max_stance_slip_mm"]) <= float(max_slip_mm),
            float(diagnostics["max_stance_slip_mm"]),
            float(max_slip_mm),
        ),
        "coxa_detach": (
            float(diagnostics["max_coxa_detach_mm"]) <= float(max_coxa_detach_mm),
            float(diagnostics["max_coxa_detach_mm"]),
            float(max_coxa_detach_mm),
        ),
        "knee_angle": (
            float(diagnostics["max_knee_angle_deg"]) <= float(max_knee_angle_deg),
            float(diagnostics["max_knee_angle_deg"]),
            float(max_knee_angle_deg),
        ),
        "inter_leg_gap": (
            float(diagnostics["min_inter_leg_gap_mm"]) >= float(min_leg_gap_mm),
            float(diagnostics["min_inter_leg_gap_mm"]),
            float(min_leg_gap_mm),
        ),
        "adjacent_dz": (
            float(diagnostics["min_adj_dz_mm"]) >= float(min_adj_dz_mm),
            float(diagnostics["min_adj_dz_mm"]),
            float(min_adj_dz_mm),
        ),
        "support_and_seam": (
            int(diagnostics["min_planted_legs"]) >= int(min_planted_legs)
            and float(diagnostics.get("loop_seam_deg", 0.0)) <= float(max_loop_seam_deg),
            {
                "min_planted_legs": int(diagnostics["min_planted_legs"]),
                "loop_seam_deg": float(diagnostics.get("loop_seam_deg", 0.0)),
            },
            {
                "min_planted_legs": int(min_planted_legs),
                "max_loop_seam_deg": float(max_loop_seam_deg),
            },
        ),
    }
    failed = {
        name: {"measured": measured, "limit": limit}
        for name, (ok, measured, limit) in checks.items()
        if not ok
    }
    if failed:
        raise GateArachnidMocap(
            f"6-gate radial claw IK failed ({len(failed)}/6 gates): {sorted(failed)}",
            {
                "gate": "ARACHNID_MOCAP",
                "andon": "GateArachnidMocap",
                "clause": "arachnid_ik_gate_failed",
                "failed_gates": failed,
                "n_failed": len(failed),
                "n_total": len(checks),
            },
        )
    return {"passed": True, "gates_passed": len(checks), "gates_total": len(checks)}


def synthesize_arachnid_from_pmbank(
    pmbank_bytes: bytes,
    rig_meta: Mapping[str, Any],
    geometry: Mapping[str, np.ndarray],
    *,
    clip_name: str,
    duration_s: float = 10.10,
    fps: float = 60.0,
    target_stride_m: float = 0.235,
    target_cadence_hz: float = 1.68,
    lift_gain: float = 1.0,
    prosoma_drop_m: float = 0.0,
    prosoma_pitch_deg: float = -2.5,
    surge_gain: float = 1.0,
    splay_extra_m: float = 0.0,
    roll_gain: float = 0.80,
    abdomen_threat_pitch_deg: float = 0.0,
    mandible_yaw_deg: float = 3.5,
    mandible_pitch_deg: float = 2.5,
    mandible_flare_pitch_deg: float = 4.0,
    mandible_splay_yaw_deg: float = 3.0,
    mandible_freq_hz: float = 0.28,
    rear_lift_scale: float = 0.68,
    enforce_gates: bool = True,
    gate_thresholds: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Synthesize 60 Hz 8-leg spider animation from ``ARACHNID_PMBANK_v1`` with 6-gate claw IK."""
    unp = unpack_arachnid_pmbank(pmbank_bytes)
    wb = list(rig_meta["world_bind_matrices"])
    names = list(rig_meta["joint_names"])
    jnodes = list(rig_meta["joint_node_ids"])
    parent_of = rig_meta["parent_of"]
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(n): j for j, n in enumerate(jnodes)}

    claws = P._measure_arachnid_claws(geometry["V"], geometry["J"], geometry["W"], names, wb)
    anat_map = anatomical_leg_map(claws)
    prefixes = [anat_map[a] for a in ANAT_LEG_ORDER]

    xs_tip = [float(claws[pf]["tip_mesh_centroid"][0]) for pf in prefixes]
    L_span_t = float(max(xs_tip) - min(xs_tip))
    lam_span = L_span_t / max(float(unp["L_span"]), 0.1)

    L_stride_t = min(float(target_stride_m) * lam_span, 0.275 * L_span_t)
    T_stride_t = 1.0 / max(float(target_cadence_hz), 0.20)
    v_tgt = L_stride_t / T_stride_t

    dt = 1.0 / float(fps)
    n_cyc_exact = max(1, int(math.ceil(float(duration_s) / T_stride_t)))
    dur_exact = n_cyc_exact * T_stride_t
    F = max(8, int(round(dur_exact * float(fps))) + 1)
    n_m_cyc = max(1, int(round(float(mandible_freq_hz) * dur_exact)))
    mandible_freq_exact = float(n_m_cyc) / dur_exact
    t_arr = np.linspace(0.0, dur_exact, F, dtype=np.float64)
    s_arr = t_arr / T_stride_t
    u_arr = s_arr % 1.0

    harm = unp["harm"]
    beta = unp["beta"]
    phi = unp["phi"]

    x_sway_arr = np.clip(
        _eval_fourier_k8(harm[0], u_arr) * L_span_t * float(surge_gain) * float(roll_gain),
        -0.015,
        0.015,
    )
    z_srg_arr = np.clip(_eval_fourier_k8(harm[2], u_arr) * L_span_t * float(surge_gain), -0.012, 0.012)
    yaw_arr = np.clip(
        _eval_fourier_k8(harm[3], u_arr) * float(surge_gain), -math.radians(3.0), math.radians(3.0)
    )

    j_core = ni["core_0"]
    p_core0 = wb[j_core][:3, 3].copy()
    R_core0 = wb[j_core][:3, :3].copy()

    Gw = np.repeat(np.stack(wb)[None], F, axis=0)
    goals = np.zeros((F, 8, 3), dtype=np.float64)
    stance = np.zeros((F, 8), dtype=bool)
    max_slip_mm = 0.0
    max_coxa_detach_mm = 0.0
    max_knee_angle_deg = 0.0

    leg_dx = np.zeros((F, 8), dtype=np.float64)
    for li in range(8):
        leg_dx[:, li] = np.clip(_eval_fourier_k8(harm[4 + li], u_arr) * L_span_t * 0.20, -0.016, 0.016)

    for k in range(F):
        t_s = float(t_arr[k])
        s_g = float(s_arr[k])
        ph = 2.0 * math.pi * s_g
        z_adv = s_g * L_stride_t + float(z_srg_arr[k])
        x_c = float(x_sway_arr[k]) + 0.009 * float(roll_gain) * math.sin(ph - 0.15)
        y_2f = -0.009 * math.cos(2.0 * ph - 0.25) - 0.002 * math.sin(4.0 * ph + 0.2)
        y_c = float(prosoma_drop_m) + y_2f * float(surge_gain)
        p_core = p_core0 + np.array([x_c, y_c, z_adv], dtype=np.float64)

        abd_pitch_osc = 2.6 * math.sin(2.0 * ph - 0.85) * float(surge_gain)
        abd_pitch_r = math.radians(
            float(prosoma_pitch_deg) + float(abdomen_threat_pitch_deg) + abd_pitch_osc
        )
        abd_roll_r = math.radians(2.8 * float(roll_gain) * math.sin(ph - 0.25) * float(surge_gain))
        abd_yaw_r = float(yaw_arr[k]) + math.radians(2.8 * math.sin(ph - 0.65) * float(surge_gain))
        R_cd = SPC._euler_yxz_rotmat(abd_yaw_r, abd_pitch_r, abd_roll_r)

        Gw[k, j_core, :3, :3] = R_cd @ R_core0
        Gw[k, j_core, :3, 3] = p_core
        if "root" in ni:
            Gw[k, ni["root"]] = np.eye(4, dtype=np.float64)

        for nm in ("spine_0", "spine_1", "leg_0_l_0", "leg_0_r_0"):
            if nm not in ni:
                continue
            j = ni[nm]
            pj = nid_to_j[int(parent_of[jnodes[j]])]
            L_rel = np.linalg.inv(wb[pj]) @ wb[j]
            base_m = Gw[k, pj] @ L_rel
            if nm == "spine_0":
                R_sp = SPC._euler_yxz_rotmat(
                    -0.70 * abd_yaw_r,
                    math.radians(-0.75 * float(abdomen_threat_pitch_deg) - 0.68 * abd_pitch_osc),
                    -0.72 * abd_roll_r,
                )
                base_m[:3, :3] = R_sp @ base_m[:3, :3]
            elif nm == "spine_1":
                R_sp1 = SPC._euler_yxz_rotmat(
                    -0.25 * abd_yaw_r,
                    math.radians(-0.25 * float(abdomen_threat_pitch_deg) - 0.22 * abd_pitch_osc),
                    -0.22 * abd_roll_r,
                )
                base_m[:3, :3] = R_sp1 @ base_m[:3, :3]
            elif nm in ("leg_0_l_0", "leg_0_r_0"):
                sgn = 1.0 if "_l_" in nm else -1.0
                ph_slow = 2.0 * math.pi * mandible_freq_exact * t_s + (0.0 if sgn > 0 else 0.55)
                m_yaw_deg = float(mandible_splay_yaw_deg) + float(mandible_yaw_deg) * math.sin(ph_slow)
                m_pit_deg = float(mandible_flare_pitch_deg) + float(mandible_pitch_deg) * math.cos(
                    ph_slow - 0.30
                )
                R_mp = SPC._euler_yxz_rotmat(
                    math.radians(sgn * m_yaw_deg),
                    math.radians(-m_pit_deg),
                    math.radians(sgn * 0.15 * m_yaw_deg),
                )
                base_m[:3, :3] = R_mp @ base_m[:3, :3]
            Gw[k, j] = base_m

        for li, prefix in enumerate(prefixes):
            j0 = ni[f"{prefix}_0"]
            pj = nid_to_j[int(parent_of[jnodes[j0]])]
            R_pd = Gw[k, pj, :3, :3] @ wb[pj][:3, :3].T
            Gw[k, j0, :3, 3] = Gw[k, pj, :3, 3] + R_pd @ (wb[j0][:3, 3] - wb[pj][:3, 3])
            Gw[k, j0, :3, :3] = R_pd @ wb[j0][:3, :3]

            off = float(phi[li])
            b_i = float(beta[li])
            s_leg = s_g - off
            n_st = math.floor(s_leg)
            u_leg = s_leg - n_st
            in_st = u_leg < b_i
            stance[k, li] = in_st

            tip_c = claws[prefix]["tip_mesh_centroid"]
            y_rest = float(tip_c[1])
            pair_idx = li % 4
            z_bias = (+0.015, +0.012, -0.014, -0.026)[pair_idx]
            z_plant = float(tip_c[2]) + z_bias + (n_st + 0.5 * b_i + off) * L_stride_t
            sgn_lat = 1.0 if prefix.endswith("_l") else -1.0
            lat_bias = (0.014, 0.024, 0.014, 0.022)[pair_idx] + float(splay_extra_m)
            x_plant = float(tip_c[0]) + sgn_lat * lat_bias

            if in_st:
                goals[k, li] = np.array([x_plant, y_rest, z_plant], dtype=np.float64)
            else:
                sub = (u_leg - b_i) / max(1.0 - b_i, 1e-4)
                h_adv = 6.0 * (sub ** 5) - 15.0 * (sub ** 4) + 10.0 * (sub ** 3)
                z_sw = z_plant + h_adv * L_stride_t
                x_sw = (
                    x_plant
                    + sgn_lat * (0.020 * (math.sin(math.pi * sub) ** 2))
                    + 0.25 * float(leg_dx[k, li]) * math.sin(math.pi * sub)
                )
                pair_lift_gain = (1.12, 0.96, 0.84, float(rear_lift_scale))[pair_idx]
                base_lift = float(unp["swing_lift"]) * float(lift_gain) * pair_lift_gain
                y_sw = y_rest + base_lift * (math.sin(math.pi * sub) ** 2.0)
                goals[k, li] = np.array([x_sw, y_sw, z_sw], dtype=np.float64)

    for li, prefix in enumerate(prefixes):
        j0, j1, j2 = ni[f"{prefix}_0"], ni[f"{prefix}_1"], ni[f"{prefix}_2"]
        p0b, p1b, p2b = wb[j0][:3, 3], wb[j1][:3, 3], wb[j2][:3, 3]
        tipb = claws[prefix]["tip_mesh_centroid"]
        L0, L1 = float(np.linalg.norm(p1b - p0b)), float(np.linalg.norm(p2b - p1b))
        L2 = float(np.linalg.norm(tipb - p2b))
        h0 = np.cross(np.array([0.0, 1.0, 0.0]), p2b - p0b)
        if np.linalg.norm(h0) < 1e-9:
            h0 = np.array([0.0, 0.0, 1.0])
        C0 = SPC._orthonormal_limb_frame(p1b - p0b, h0).T @ wb[j0][:3, :3]
        C1 = SPC._orthonormal_limb_frame(p2b - p1b, h0).T @ wb[j1][:3, :3]
        C2 = SPC._orthonormal_limb_frame(tipb - p2b, h0).T @ wb[j2][:3, :3]
        cos_max_ang = math.cos(math.radians(146.0))
        r_soft_max = math.sqrt(max(1e-6, L0 * L0 + L1 * L1 - 2.0 * L0 * L1 * cos_max_ang))
        r_max_01 = min(0.960 * (L0 + L1), r_soft_max)
        r_min_01 = abs(L0 - L1) + 0.004
        u2_bind_dir = G._unit(tipb - p2b, "bind distal tarsus")
        pair_idx = li % 4
        outward_tarsus_bias = (0.06, 0.06, 0.16, 0.24)[pair_idx]

        prev_st_pos = None
        for k in range(F):
            p0 = Gw[k, j0, :3, 3]
            p0_orig = p0.copy()
            g_tip = goals[k, li]
            R_core_d = Gw[k, j_core, :3, :3] @ R_core0.T
            rad_xz = np.array([g_tip[0] - p0[0], 0.0, g_tip[2] - p0[2]], dtype=np.float64)
            u_rad_xz = (
                G._unit(rad_xz, "radial_leg_xz")
                if np.linalg.norm(rad_xz) > 1e-6
                else np.array([1.0, 0.0, 0.0])
            )
            u2_rec = G._unit(
                (R_core_d @ u2_bind_dir) + outward_tarsus_bias * u_rad_xz,
                "radial distal tarsus",
            )
            u_chord = G._unit(g_tip - p0, "coxa_to_claw_chord")
            u2 = u2_rec
            p2_goal = g_tip - L2 * u2
            d = float(np.linalg.norm(p2_goal - p0))
            if d > r_max_01 or d < r_min_01:
                for b_it in range(1, 25):
                    w_b = b_it / 24.0
                    u2_try = G._unit((1.0 - w_b) * u2_rec + w_b * u_chord, "blended distal tarsus")
                    p2_try = g_tip - L2 * u2_try
                    d_try = float(np.linalg.norm(p2_try - p0))
                    u2, p2_goal, d = u2_try, p2_try, d_try
                    if r_min_01 <= d_try <= r_max_01:
                        break
            if d > r_max_01:
                shift_c = (p2_goal - p0) * (1.0 - (r_max_01 / d))
                p0 = p0 + shift_c
                Gw[k, j0, :3, 3] = p0
                d = float(np.linalg.norm(p2_goal - p0))
            detach_mm = float(np.linalg.norm(p0 - p0_orig)) * 1000.0
            if detach_mm > max_coxa_detach_mm:
                max_coxa_detach_mm = detach_mm

            d = float(np.clip(d, r_min_01, r_max_01))
            u = G._unit(p2_goal - p0, "coxa_to_p2")
            p2 = p0 + d * u
            pole = np.array([0.0, 1.0, 0.0])
            pole = pole - u * (pole @ u)
            if np.linalg.norm(pole) < 1e-9:
                pole = np.array([0.0, 0.0, 1.0])
            pole = G._unit(pole, "dorsal leg pole")
            ca = float(np.clip((L0 * L0 + d * d - L1 * L1) / (2.0 * L0 * d), -1.0, 1.0))
            sa = math.sqrt(max(0.0, 1.0 - ca * ca))
            p1 = p0 + L0 * (ca * u + sa * pole)
            v_a = G._unit(p0 - p1, "femur_rev")
            v_b = G._unit(p2 - p1, "tibia")
            knee_ang = math.degrees(math.acos(float(np.clip(np.dot(v_a, v_b), -1.0, 1.0))))
            if knee_ang > max_knee_angle_deg:
                max_knee_angle_deg = knee_ang

            h = G._unit(np.cross(pole, u), "leg hinge")
            h_body = G._unit(R_core_d @ h0, "posed_distal_hinge")
            if float(np.dot(h, h_body)) < 0.0:
                h_body = -h_body
            h_distal = G._unit(0.85 * h + 0.15 * h_body, "radial_distal_hinge")
            u2_exact = G._unit(g_tip - p2, "exact_p2_to_claw")
            Gw[k, j0, :3, :3] = SPC._orthonormal_limb_frame(p1 - p0, h) @ C0
            Gw[k, j0, :3, 3] = p0
            Gw[k, j1, :3, :3] = SPC._orthonormal_limb_frame(p2 - p1, h) @ C1
            Gw[k, j1, :3, 3] = p1
            Gw[k, j2, :3, :3] = SPC._orthonormal_limb_frame(u2_exact, h_distal) @ C2
            Gw[k, j2, :3, 3] = p2

            tip_fk = p2 + Gw[k, j2, :3, :3] @ claws[prefix]["tip_local"]
            if stance[k, li]:
                if prev_st_pos is not None:
                    slip = float(np.linalg.norm(tip_fk[[0, 2]] - prev_st_pos[[0, 2]])) * 1000.0
                    if slip > max_slip_mm:
                        max_slip_mm = slip
                prev_st_pos = tip_fk
            else:
                prev_st_pos = None

    min_leg_gap_mm = 999.0
    min_adj_dz_mm = 999.0
    adj_pairs = ((0, 1), (1, 2), (2, 3), (4, 5), (5, 6), (6, 7))
    for k in range(0, F, 2):
        pts = goals[k]
        for a in range(8):
            for b in range(a + 1, 8):
                gap = float(np.linalg.norm(pts[a] - pts[b])) * 1000.0
                if gap < min_leg_gap_mm:
                    min_leg_gap_mm = gap
        for a, b in adj_pairs:
            dz_mm = float(pts[a, 2] - pts[b, 2]) * 1000.0
            if dz_mm < min_adj_dz_mm:
                min_adj_dz_mm = dz_mm
    planted_counts = stance.sum(axis=1)

    T_loc, R_loc = GMB.world_poses_to_local_trs(Gw, jnodes, parent_of)
    # Exact loop-seam geodesic angle between frame 0 and frame F-1 across all joints
    dots = np.abs(np.sum(R_loc[0] * R_loc[-1], axis=1))
    dots = np.clip(dots, 0.0, 1.0)
    loop_seam_deg = float(np.max(2.0 * np.degrees(np.arccos(dots))))

    trans = {ni["core_0"]: T_loc[:, ni["core_0"]]}
    for pf in prefixes:
        j0 = ni[f"{pf}_0"]
        trans[j0] = T_loc[:, j0]
    if "root" in ni:
        trans[ni["root"]] = T_loc[:, ni["root"]]

    diagnostics: dict[str, Any] = {
        "pmbank_bytes": len(pmbank_bytes),
        "crc32_hex": f"0x{unp['crc32']:08x}",
        "duration_s": round((F - 1) * dt, 3),
        "stride_period_s": round(T_stride_t, 4),
        "cadence_hz": round(1.0 / max(T_stride_t, 1e-4), 3),
        "stride_length_m": round(L_stride_t, 4),
        "speed_mps": round(v_tgt, 4),
        "max_stance_slip_mm": round(max_slip_mm, 4),
        "max_coxa_detach_mm": round(max_coxa_detach_mm, 3),
        "max_knee_angle_deg": round(max_knee_angle_deg, 1),
        "min_inter_leg_gap_mm": round(min_leg_gap_mm, 1),
        "min_adj_dz_mm": round(min_adj_dz_mm, 1),
        "min_planted_legs": int(planted_counts.min()),
        "mean_planted_legs": round(float(planted_counts.mean()), 2),
        "loop_seam_deg": round(loop_seam_deg, 4),
        "anatomical_leg_map": anat_map,
    }
    if enforce_gates:
        gate_verdict = verify_arachnid_ik_gates(diagnostics, **(dict(gate_thresholds or {})))
        diagnostics["ik_gates"] = gate_verdict

    return {
        "clip_name": clip_name,
        "fps": float(fps),
        "cyclic": True,
        "root_motion_progression": True,
        "G_world_60": Gw,
        "R_local": R_loc,
        "translations": trans,
        "diagnostics": diagnostics,
    }


def _publish_gate_to_errors_catalog() -> None:
    import sys

    err = sys.modules.get("armature_core.errors")
    if err is None:
        return
    err.GateArachnidMocap = GateArachnidMocap
    if hasattr(err, "refresh_gate_by_id"):
        err.refresh_gate_by_id()


_publish_gate_to_errors_catalog()
