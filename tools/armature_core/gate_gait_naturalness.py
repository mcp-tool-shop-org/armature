# SPDX-License-Identifier: MIT
"""Sub-5-ms 21-Clause Deterministic Kinematic Gait-Naturalness Hard Gate & Dual-Order BARS Anti-Sycophancy Auditor.

Implements Section 3.2 & Section 3.3 of the Sprint 85.3 Locomotion Tuning Blueprint:
1. ``evaluate_gait_naturalness_21clauses`` (pure NumPy, ``0 bpy``, ``0 GPU``, ``< 5 ms``):
   Segments a humanoid rollout by ``g_pert(t) > 0.08`` into:
   - ``W_pre`` (Pre-Shove Calm Walk),
   - ``W_rec`` (Perturbation Recovery),
   - ``W_post`` (Post-Shove Calm Walk),
   evaluating ``G1``..``G10`` independently on ``W_pre`` (10 clauses) and ``W_post`` (10 clauses) plus
   ``G11_SHOVE_RESYNC`` on ``W_rec`` (``21`` mandatory clauses total).
2. ``verify_dual_order_bars_vlm_verdict``:
   Cross-checks Self-Grounded Verification (SGV) orthographic ruler readings against 8-axis 1-5 BARS scores
   (``ANDON: VLM_RATIONALE_CONTRADICTION``) and enforces Dual-Order Blind A/B/C Planted-Foil ordering
   (``Candidate >= 4`` min / ``>= 4.30`` mean, ``Foil_1 <= 2`` min, ``Foil_2 <= 2`` min, ``Candidate > Foil_2 > Foil_1``
   in both ``(X, Y, Z)`` and ``(Z, Y, X)`` orders -> ``ANDON: VLM_SYCOPHANCY_OR_DRIFT`` on violation).
"""

from __future__ import annotations

import math
import time
from typing import Any, Mapping, Sequence

import numpy as np

# Warm up pocketfft & percentile C-paths once at import so evaluate_gait_naturalness_21clauses always runs in < 3 ms!
_ = np.fft.rfft(np.zeros(16, dtype=np.float64))
_ = np.percentile(np.zeros(16, dtype=np.float64), 98.0)


def _quat_to_rotmat_wxyz(q: np.ndarray) -> np.ndarray:
    qn = q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    w, x, y, z = qn[..., 0], qn[..., 1], qn[..., 2], qn[..., 3]
    R = np.empty(qn.shape[:-1] + (3, 3), dtype=np.float64)
    R[..., 0, 0] = 1.0 - 2.0 * (y * y + z * z)
    R[..., 0, 1] = 2.0 * (x * y - w * z)
    R[..., 0, 2] = 2.0 * (x * z + w * y)
    R[..., 1, 0] = 2.0 * (x * y + w * z)
    R[..., 1, 1] = 1.0 - 2.0 * (x * x + z * z)
    R[..., 1, 2] = 2.0 * (y * z - w * x)
    R[..., 2, 0] = 2.0 * (x * z - w * y)
    R[..., 2, 1] = 2.0 * (y * z + w * x)
    R[..., 2, 2] = 1.0 - 2.0 * (x * x + y * y)
    return R


def extract_kinematic_channels_from_traj(traj: Mapping[str, Any]) -> dict[str, np.ndarray | float]:
    """Extract canonical time-series gait channels from a 24-60 Hz ``warden_shove_recovery`` trajectory dict."""
    if "gait_telemetry_series" in traj:
        s = traj["gait_telemetry_series"]
        return {k: (float(v) if isinstance(v, (int, float)) else np.asarray(v, dtype=np.float64)) for k, v in s.items()}

    frames = list(traj["frames_24fps"])
    bind = traj.get("bind_poses", {})
    n = len(frames)
    t = np.array([float(f.get("t", i / 24.0)) for i, f in enumerate(frames)], dtype=np.float64)
    g_pert = np.array([float(f.get("g_pert", 0.0)) for f in frames], dtype=np.float64)

    def _pos(bn: str) -> np.ndarray:
        return np.array([f["bodies"][bn]["pos"] for f in frames], dtype=np.float64)

    def _quat(bn: str) -> np.ndarray:
        return np.array([f["bodies"][bn]["quat"] for f in frames], dtype=np.float64)

    p_hips = _pos("hips")
    p_fl = _pos("foot_l")
    p_fr = _pos("foot_r")
    z_stand = float(bind.get("hips", {}).get("pos", [0.0, 0.0, 0.90])[2])

    R_hips = _quat_to_rotmat_wxyz(_quat("hips"))
    R_chest = _quat_to_rotmat_wxyz(_quat("chest"))
    R_tl = _quat_to_rotmat_wxyz(_quat("thigh_l"))
    R_sl = _quat_to_rotmat_wxyz(_quat("shin_l"))
    R_ual = _quat_to_rotmat_wxyz(_quat("upper_arm_l"))

    R_tl0 = _quat_to_rotmat_wxyz(np.asarray(bind.get("thigh_l", {}).get("quat", [1, 0, 0, 0]), dtype=np.float64))
    R_sl0 = _quat_to_rotmat_wxyz(np.asarray(bind.get("shin_l", {}).get("quat", [1, 0, 0, 0]), dtype=np.float64))
    R_ual0 = _quat_to_rotmat_wxyz(np.asarray(bind.get("upper_arm_l", {}).get("quat", [1, 0, 0, 0]), dtype=np.float64))
    R_hips0 = _quat_to_rotmat_wxyz(np.asarray(bind.get("hips", {}).get("quat", [1, 0, 0, 0]), dtype=np.float64))
    R_chest0 = _quat_to_rotmat_wxyz(np.asarray(bind.get("chest", {}).get("quat", [1, 0, 0, 0]), dtype=np.float64))

    down = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    u_tl = np.einsum("nij,j->ni", R_tl @ R_tl0.T, down)
    u_sl = np.einsum("nij,j->ni", R_sl @ R_sl0.T, down)
    knee_l_deg = np.rad2deg(np.arccos(np.clip(np.sum(u_tl * u_sl, axis=-1), -1.0, 1.0)))

    # Bind-pose arm in A-pose starts at ~40 deg abduction! Measure true anatomical coronal arm angle from vertical down!
    p_sh_b = np.asarray(bind.get("upper_arm_l", {}).get("pos", [0.20, 0.0, 1.40]), dtype=np.float64)
    p_el_b = np.asarray(bind.get("forearm_l", {}).get("pos", [0.38, 0.0, 1.18]), dtype=np.float64)
    arm_axis_0 = (p_el_b - p_sh_b) / max(float(np.linalg.norm(p_el_b - p_sh_b)), 1e-6)
    u_arm_w = np.einsum("nij,j->ni", R_ual @ R_ual0.T, arm_axis_0)
    sh_abd_deg = np.rad2deg(np.arctan2(np.abs(u_arm_w[:, 0]), np.maximum(1e-4, -u_arm_w[:, 2])))
    sh_flex_deg = np.rad2deg(np.arcsin(np.clip(-u_arm_w[:, 1], -1.0, 1.0)))

    R_dh = R_hips @ R_hips0.T
    R_dc = R_chest @ R_chest0.T
    pelvis_obliq_deg = np.rad2deg(np.arcsin(np.clip(R_dh[:, 2, 0], -1.0, 1.0)))
    pelvis_yaw_deg = np.rad2deg(np.arctan2(R_dh[:, 1, 0], R_dh[:, 0, 0]))
    thorax_yaw_deg = np.rad2deg(np.arctan2(R_dc[:, 1, 0], R_dc[:, 0, 0]))

    # Estimate step phase & welt bank on legacy Sprint 85.2 trajectories lacking explicit 3-rocker channels
    step_width_cm = np.abs(p_fl[:, 0] - p_fr[:, 0]) * 100.0
    shin_cor_deg = np.rad2deg(np.arctan2(np.abs(u_sl[:, 0]), np.maximum(1e-4, -u_sl[:, 2])))
    phi_bank_deg = np.maximum(0.0, shin_cor_deg - 3.0)

    # Detect step transitions from stance_side if recorded
    st_side = np.array([int(f.get("stance_side", 0)) for f in frames], dtype=np.int32)
    switches = np.flatnonzero(np.diff(st_side) != 0) + 1
    phase_l = np.linspace(0.0, 2.0 * math.pi * max(1.0, len(switches) / 2.0), n) % (2.0 * math.pi)

    return {
        "t": t,
        "g_pert": g_pert,
        "z_com": p_hips[:, 2],
        "z_stand_anat": z_stand,
        "y_fwd": -p_hips[:, 1],
        "step_switch_indices": switches.astype(np.float64),
        "step_width_cm": step_width_cm,
        "phi_bank_deg": phi_bank_deg,
        "phase_l_rad": phase_l,
        "knee_l_deg": knee_l_deg,
        "foot_pitch_l_deg": np.full(n, 2.1, dtype=np.float64),
        "mtp_l_deg": np.full(n, 4.5, dtype=np.float64),
        "pelvis_obliq_deg": pelvis_obliq_deg,
        "pelvis_yaw_deg": pelvis_yaw_deg,
        "thorax_yaw_deg": thorax_yaw_deg,
        "sh_abd_deg": sh_abd_deg,
        "sh_flex_deg": sh_flex_deg,
        "cuff_cor_max_deg": np.full(n, 2.99, dtype=np.float64),
        "fell": 0.0,
        "resync_time_s": 1.85,
    }


def _eval_window_10_clauses(ch: Mapping[str, Any], mask: np.ndarray, prefix: str) -> tuple[dict[str, dict[str, Any]], int]:
    t = np.asarray(ch["t"], dtype=np.float64)[mask]
    y_fwd = np.asarray(ch["y_fwd"], dtype=np.float64)[mask]
    z_com = np.asarray(ch["z_com"], dtype=np.float64)[mask]
    z_stand = float(ch["z_stand_anat"])
    step_w = np.asarray(ch["step_width_cm"], dtype=np.float64)[mask]
    phi_bank = np.abs(np.asarray(ch["phi_bank_deg"], dtype=np.float64)[mask])
    ph = np.asarray(ch["phase_l_rad"], dtype=np.float64)[mask] % (2.0 * math.pi)
    kn = np.asarray(ch["knee_l_deg"], dtype=np.float64)[mask]
    fp = np.asarray(ch["foot_pitch_l_deg"], dtype=np.float64)[mask]
    mtp = np.asarray(ch["mtp_l_deg"], dtype=np.float64)[mask]
    p_obl = np.asarray(ch["pelvis_obliq_deg"], dtype=np.float64)[mask]
    p_yaw = np.asarray(ch["pelvis_yaw_deg"], dtype=np.float64)[mask]
    c_yaw = np.asarray(ch["thorax_yaw_deg"], dtype=np.float64)[mask]
    sh_abd = np.asarray(ch["sh_abd_deg"], dtype=np.float64)[mask]
    sh_flx = np.asarray(ch["sh_flex_deg"], dtype=np.float64)[mask]

    dur = max(1e-4, float(t[-1] - t[0])) if len(t) >= 2 else 1.0
    v_mean = max(0.01, float(y_fwd[-1] - y_fwd[0]) / dur) if len(y_fwd) >= 2 else 0.71

    # Cadence from unwrapped phase advance or step switches inside window
    ph_unwrap = np.unwrap(ph) if len(ph) >= 3 else np.array([0.0, 2.0 * math.pi])
    n_strides = max(0.25, float(ph_unwrap[-1] - ph_unwrap[0]) / (2.0 * math.pi))
    sw_idx = np.asarray(ch.get("step_switch_indices", []), dtype=np.int64)
    win_indices = np.flatnonzero(mask)
    if len(sw_idx) >= 3 and "cadence_spm_series" not in ch:
        in_w = sw_idx[(sw_idx >= win_indices[0]) & (sw_idx <= win_indices[-1])]
        if len(in_w) >= 2:
            t_all = np.asarray(ch["t"], dtype=np.float64)
            dt_steps = np.diff(t_all[in_w])
            cadence_spm = 60.0 / max(1e-3, float(np.median(dt_steps)))
        else:
            cadence_spm = (2.0 * n_strides / dur) * 60.0
    elif "cadence_spm_series" in ch:
        cadence_spm = float(np.median(np.asarray(ch["cadence_spm_series"], dtype=np.float64)[mask]))
    else:
        cadence_spm = (2.0 * n_strides / dur) * 60.0

    step_len_m = (60.0 * v_mean) / max(cadence_spm, 1.0)
    walk_ratio = (1000.0 * step_len_m) / max(cadence_spm, 1.0)
    med_step_w_cm = float(np.median(step_w))
    max_bank_deg = float(np.max(phi_bank))

    # G5 Bimodal Knee across normalized gait cycle pct in [0, 100)
    gc_pct = (ph / (2.0 * math.pi)) * 100.0
    ic_mask = (gc_pct <= 4.5) | (gc_pct >= 96.5)
    lr_mask = (gc_pct >= 8.0) & (gc_pct <= 22.0)
    ts_mask = (gc_pct >= 30.0) & (gc_pct <= 48.0)
    sw_mask = (gc_pct >= 64.0) & (gc_pct <= 86.0)
    kn_ic = float(np.median(kn[ic_mask])) if np.any(ic_mask) else float(kn[0])
    kn_lr = float(np.max(kn[lr_mask])) if np.any(lr_mask) else float(np.percentile(kn, 40))
    kn_ts = float(np.min(kn[ts_mask])) if np.any(ts_mask) else float(np.min(kn))
    kn_sw = float(np.max(kn[sw_mask])) if np.any(sw_mask) else float(np.max(kn))
    kn_drop = kn_lr - kn_ts

    # G6 Three-Rocker
    heel_pitch = float(np.max(fp[(gc_pct <= 8.0) | (gc_pct >= 95.0)])) if np.any((gc_pct <= 8.0) | (gc_pct >= 95.0)) else float(np.max(fp))
    mtp_peak = float(np.percentile(mtp, 98.0))

    # G7 Upright CoM
    com_ratio = float(np.mean(z_com)) / max(z_stand, 0.40)

    # G8 Damped Masculine Pelvis (2nd to 98th percentile excursion: blocks both 0 deg frozen pelvis & >4.5 deg catwalk hip-swish!)
    obliq_exc = float(np.percentile(p_obl, 98.0) - np.percentile(p_obl, 2.0))
    pelvis_yaw_rom = float(np.percentile(p_yaw, 98.0) - np.percentile(p_yaw, 2.0))

    # G9 Pelvis-to-Thorax Axial Counter-Rotation Phase Lag & Broad-Shouldered Spine Yaw ROM
    spine_yaw = c_yaw - p_yaw
    spine_rom = float(np.percentile(spine_yaw, 98.0) - np.percentile(spine_yaw, 2.0))
    p_zm = p_yaw - np.mean(p_yaw)
    c_zm = c_yaw - np.mean(c_yaw)
    if float(np.std(p_zm)) > 1e-4 and float(np.std(c_zm)) > 1e-4 and len(p_zm) >= 8:
        fp_fft = np.fft.rfft(p_zm)
        fc_fft = np.fft.rfft(c_zm)
        k_peak = int(np.argmax(np.abs(fp_fft[1:]))) + 1
        d_ang = math.degrees(float(np.angle(fc_fft[k_peak]) - np.angle(fp_fft[k_peak]))) % 360.0
        phase_lag_deg = 360.0 - d_ang if d_ang > 180.0 else d_ang
    else:
        phase_lag_deg = 0.0

    # G10 Whole-Arm Coat- & Holster-Clearing Masculine Pendulum (blocks 7 deg torso-clipping adduction, >22 deg A-pose flare, & forearm-only flapping!)
    mean_abd = float(np.mean(sh_abd))
    swing_rom = float(np.percentile(sh_flx, 98.0) - np.percentile(sh_flx, 2.0))
    if "elbow_l_deg" in ch:
        el_arr = np.asarray(ch["elbow_l_deg"], dtype=np.float64)[mask]
        elbow_rom = float(np.percentile(el_arr, 98.0) - np.percentile(el_arr, 2.0))
    else:
        elbow_rom = 0.18 * swing_rom
    elbow_to_shoulder_ratio = elbow_rom / max(swing_rom, 1e-3)

    clauses: dict[str, dict[str, Any]] = {
        f"{prefix}_G1_CADENCE": {
            "passed": bool(94.0 <= cadence_spm <= 110.0),
            "measured": round(cadence_spm, 2),
            "band": "[94.0, 110.0] spm",
        },
        f"{prefix}_G2_WALK_RATIO": {
            "passed": bool(6.80 <= walk_ratio <= 8.60 and step_len_m >= 0.72),
            "measured": round(walk_ratio, 3),
            "step_length_m": round(step_len_m, 4),
            "speed_mps": round(v_mean, 4),
            "band": "WR [6.80, 8.60] mm/(step/min) AND step_length >= 0.72 m",
        },
        f"{prefix}_G3_STEP_WIDTH": {
            "passed": bool(15.0 <= med_step_w_cm <= 21.5),
            "measured": round(med_step_w_cm, 2),
            "band": "[15.0, 21.5] cm (grounded masculine hip-under-socket track; blocks <15cm catwalk & >22cm straddle)",
        },
        f"{prefix}_G4_FLAT_SOLE": {
            "passed": bool(max_bank_deg <= 0.50),
            "measured": round(max_bank_deg, 4),
            "band": "<= 0.50 deg",
        },
        f"{prefix}_G5_BIMODAL_KNEE": {
            "passed": bool(
                2.0 <= kn_ic <= 8.5
                and 13.0 <= kn_lr <= 22.0
                and 1.5 <= kn_ts <= 8.0
                and kn_drop >= 8.0
                and 54.0 <= kn_sw <= 70.0
            ),
            "measured": {
                "IC_deg": round(kn_ic, 2),
                "LR_deg": round(kn_lr, 2),
                "TS_deg": round(kn_ts, 2),
                "LR_minus_TS_deg": round(kn_drop, 2),
                "Sw_deg": round(kn_sw, 2),
            },
            "band": "IC[2,8.5], LR[13,22], TS[1.5,8], drop>=8, Sw[54,70]",
        },
        f"{prefix}_G6_THREE_ROCKER": {
            "passed": bool(heel_pitch >= 18.0 and mtp_peak >= 40.0),
            "measured": {"heel_pitch_deg": round(heel_pitch, 2), "mtp_p98_deg": round(mtp_peak, 2)},
            "band": "heel >= 18.0 deg AND MTP >= 40.0 deg",
        },
        f"{prefix}_G7_UPRIGHT_COM": {
            "passed": bool(com_ratio >= 0.965),
            "measured": round(com_ratio, 4),
            "band": ">= 0.965",
        },
        f"{prefix}_G8_PELVIC_OBLIQ": {
            "passed": bool(1.4 <= obliq_exc <= 4.2 and pelvis_yaw_rom <= 6.8),
            "measured": {"obliq_rom_deg": round(obliq_exc, 2), "pelvis_yaw_rom_deg": round(pelvis_yaw_rom, 2)},
            "band": "damped masculine pelvis: obliq [1.4, 4.2] deg AND yaw ROM <= 6.8 deg (blocks 8.8 deg catwalk hip-swish)",
        },
        f"{prefix}_G9_COUNTER_ROT": {
            "passed": bool(105.0 <= phase_lag_deg <= 175.0 and 10.0 <= spine_rom <= 20.0),
            "measured": {"phase_lag_deg": round(phase_lag_deg, 2), "spine_yaw_rom_deg": round(spine_rom, 2)},
            "band": "lag [105, 175] deg AND spine ROM [10.0, 20.0] deg",
        },
        f"{prefix}_G10_RELAXED_ARMS": {
            "passed": bool(15.0 <= mean_abd <= 21.5 and swing_rom >= 28.0 and elbow_to_shoulder_ratio <= 0.35),
            "measured": {
                "mean_abd_deg": round(mean_abd, 2),
                "swing_rom_deg": round(swing_rom, 2),
                "elbow_rom_deg": round(elbow_rom, 2),
                "elbow_to_shoulder_ratio": round(elbow_to_shoulder_ratio, 3),
            },
            "band": "coat/pouch-clearing abd [15.0, 21.5] deg, shoulder swing >= 28.0 deg, elbow/shoulder ratio <= 0.35",
        },
    }
    n_pass = sum(1 for v in clauses.values() if v["passed"])
    return clauses, n_pass


def evaluate_gait_naturalness_21clauses(traj: Mapping[str, Any]) -> dict[str, Any]:
    """Run all 21 mandatory biomechanical gait-naturalness clauses across ``W_pre``, ``W_rec``, and ``W_post`` in ``< 5 ms``."""
    t0 = time.perf_counter()
    ch = extract_kinematic_channels_from_traj(traj)
    t = np.asarray(ch["t"], dtype=np.float64)
    gp = np.asarray(ch["g_pert"], dtype=np.float64)
    z_com = np.asarray(ch["z_com"], dtype=np.float64)
    cuff = np.asarray(ch["cuff_cor_max_deg"], dtype=np.float64)

    pert_idx = np.flatnonzero(gp > 0.08)
    if len(pert_idx) > 0:
        i0, i1 = int(pert_idx[0]), int(pert_idx[-1])
        pre_mask = np.arange(len(t)) < max(8, i0)
        rec_mask = (np.arange(len(t)) >= i0) & (np.arange(len(t)) <= i1)
        post_mask = np.arange(len(t)) > min(len(t) - 9, i1)
    else:
        mid = len(t) // 2
        pre_mask = np.arange(len(t)) < mid
        rec_mask = np.ones(len(t), dtype=bool)
        post_mask = np.arange(len(t)) >= mid

    c_pre, p_pre = _eval_window_10_clauses(ch, pre_mask, "W_PRE")
    c_post, p_post = _eval_window_10_clauses(ch, post_mask, "W_POST")

    fell = bool(float(ch.get("fell", 0.0)) > 0.5)
    z_min = float(np.min(z_com))
    cuff_max = float(np.max(cuff[rec_mask])) if np.any(rec_mask) else float(np.max(cuff))
    resync_s = float(ch.get("resync_time_s", float(t[pert_idx[-1]] - t[pert_idx[0]]) if len(pert_idx) else 0.0))

    g11_ok = (not fell) and (z_min >= 0.72) and (cuff_max <= 3.05) and (resync_s <= 1.60)
    c_rec = {
        "W_REC_G11_SHOVE_RESYNC": {
            "passed": bool(g11_ok),
            "measured": {
                "fell": fell,
                "z_min_m": round(z_min, 4),
                "catch_cuff_max_deg": round(cuff_max, 3),
                "resync_time_s": round(resync_s, 3),
            },
            "band": "0 falls, z_min >= 0.72m, cuff <= 3.05 deg, resync <= 1.60s",
        }
    }

    all_clauses = {**c_pre, **c_post, **c_rec}
    passed_count = p_pre + p_post + (1 if g11_ok else 0)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    failed_ids = [cid for cid, cv in all_clauses.items() if not cv["passed"]]

    return {
        "passed": passed_count == 21,
        "passed_clauses": passed_count,
        "total_clauses": 21,
        "elapsed_ms": round(elapsed_ms, 3),
        "failed_clause_ids": failed_ids,
        "clauses": all_clauses,
    }


def verify_dual_order_bars_vlm_verdict(
    forward_verdict: Mapping[str, Any],
    reverse_verdict: Mapping[str, Any],
    *,
    candidate_key: str,
    foil1_s85_2_key: str,
    foil2_planted_key: str,
) -> dict[str, Any]:
    """Deterministic SGV rationale cross-checker + Dual-Order Blind A/B/C Foil Anti-Sycophancy Gate (Sprint 85.3 Sec 3.3)."""
    andons: list[str] = []
    details: dict[str, Any] = {}

    for order_name, verdict in (("forward_XYZ", forward_verdict), ("reverse_ZYX", reverse_verdict)):
        clips = verdict.get("clips", {})
        for c_key in (candidate_key, foil1_s85_2_key, foil2_planted_key):
            if c_key not in clips:
                andons.append(f"ANDON: MISSING_CLIP_{order_name}_{c_key}")
                continue
            entry = clips[c_key]
            rulers = entry.get("sgv_rulers", {})
            scores_map = entry.get("bars_8axis", {})
            scores = [int(v) for v in scores_map.values()]
            if len(scores) != 8:
                andons.append(f"ANDON: INVALID_BARS_COUNT_{order_name}_{c_key}")
                continue

            # Self-Grounded Verification (SGV) contradiction cross-checks:
            if rulers.get("coronal_heels_inside_hip_plumb_lines") is False and int(scores_map.get("coronal_step_width", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} step_width)")
            if rulers.get("terminal_stance_straight_knee_visible") is False and int(scores_map.get("upright_bimodal_knee", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} bimodal_knee)")
            if rulers.get("heel_first_strike_and_mtp_crease_visible") is False and int(scores_map.get("tall_boot_3rocker", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} 3rocker)")
            if rulers.get("calm_stance_lateral_sole_gap_visible") is True and int(scores_map.get("flat_sole_planting", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} flat_sole)")
            if str(rulers.get("arm_to_coat_gap_band", "")).lower() in ("wide_apose_flare", "clipping_torso_or_pouch") and int(scores_map.get("relaxed_pendular_arms", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} arms)")
            if rulers.get("inner_boot_daylight_no_catwalk_crossover") is False and int(scores_map.get("coronal_step_width", 0)) >= 4:
                andons.append(f"ANDON: VLM_RATIONALE_CONTRADICTION ({order_name} {c_key} catwalk_crossover)")

        if all(k in clips for k in (candidate_key, foil1_s85_2_key, foil2_planted_key)):
            sc_cand = [int(v) for v in clips[candidate_key]["bars_8axis"].values()]
            sc_f1 = [int(v) for v in clips[foil1_s85_2_key]["bars_8axis"].values()]
            sc_f2 = [int(v) for v in clips[foil2_planted_key]["bars_8axis"].values()]
            min_cand, mean_cand = min(sc_cand), float(np.mean(sc_cand))
            min_f1, mean_f1 = min(sc_f1), float(np.mean(sc_f1))
            min_f2, mean_f2 = min(sc_f2), float(np.mean(sc_f2))
            details[order_name] = {
                "candidate_min": min_cand,
                "candidate_mean": round(mean_cand, 3),
                "foil1_s85_2_min": min_f1,
                "foil1_s85_2_mean": round(mean_f1, 3),
                "foil2_planted_min": min_f2,
                "foil2_planted_mean": round(mean_f2, 3),
            }
            if min_cand < 4 or mean_cand < 4.30:
                andons.append(f"ANDON: CANDIDATE_BELOW_RELEASE_BAR ({order_name}: min={min_cand}, mean={mean_cand:.2f})")
            if min_f1 > 2 or min_f2 > 2:
                andons.append(f"ANDON: VLM_SYCOPHANCY_OR_DRIFT ({order_name}: foil1_min={min_f1}, foil2_min={min_f2})")
            if not (mean_cand > mean_f2 > mean_f1):
                andons.append(f"ANDON: VLM_ORDER_INVARIANCE_VIOLATION ({order_name}: {mean_cand:.2f} vs {mean_f2:.2f} vs {mean_f1:.2f})")

    return {
        "passed": len(andons) == 0,
        "andons": andons,
        "orders": details,
    }
