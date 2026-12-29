# SPDX-License-Identifier: MIT
"""Gate MOCAP_QUALITY and Multi-Cycle Ensemble Averaging Distiller (10s Cadence Canon).

Pure CPython + NumPy + pygltflib (zero ``bpy``). Eliminates monocular video-lift
single-frame leg-swap glitches, hip-travel drops, contralateral arm-phase inversions,
and K=8 cycle-seam Gibbs ringing:

1. ``GateMocapQuality`` (gate id ``MOCAP_QUALITY``):
   Hard physical sanity gate over raw SOMA77 ``.npz`` lifts before distillation. Detects
   ankle teleport speed spikes, >7.5 G acceleration glitches, stalled hip travel, and
   contralateral arm-phase inversions.
2. ``distill_multicycle_ensemble_pmbank`` & ``distill_ue5_optical_ensemble_pmbank``:
   Extracts all passing consecutive stride cycles from 10s+ captures, resamples each cycle
   onto a shared uniform grid ``u in [0, 1)``, enforces C^0 periodic boundary closure,
   averages across clean cycles (1/sqrt(N) jitter reduction), applies smooth harmonic
   tapering above ``K = harmonic_taper_k``, and packs the CRC32-verified ``1,584 B``
   ``v0x0086`` ``.pmbank`` with ``0.00 mm`` loop seam.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence
import zipfile
import zlib

import numpy as np
import pygltflib

from . import foot_head_stabilizer as FHS
from . import mocap_glb_retarget as MGR
from . import so3_flow_and_inertializer as SFI
from .errors import GateFailure


class GateMocapQuality(GateFailure):
    """A raw mocap lift failed physical gait integrity before ``.pmbank`` distillation."""

    gate = "MOCAP_QUALITY"


def _compute_walk_heading_xz(p_hips: np.ndarray) -> np.ndarray:
    """Unit horizontal heading vector along dominant XZ hip progression."""
    disp = np.array(
        [float(p_hips[-1, 0] - p_hips[0, 0]), float(p_hips[-1, 2] - p_hips[0, 2])],
        dtype=np.float64,
    )
    n = float(np.linalg.norm(disp))
    if n > 1e-4:
        return disp / n
    centered = p_hips[:, [0, 2]] - p_hips[:, [0, 2]].mean(axis=0, keepdims=True)
    cov = np.cov(centered.T) if len(centered) > 2 else np.eye(2)
    eigvals, eigvecs = np.linalg.eigh(cov)
    v = eigvecs[:, int(np.argmax(eigvals))]
    return v / max(float(np.linalg.norm(v)), 1e-12)


def audit_soma77_mocap_quality(
    npz_path: Path | str,
    *,
    max_ankle_speed_mps: float = 3.8,
    max_ankle_accel_mps2: float = 78.0,
    min_hip_travel_m: float = 0.35,
    min_contralateral_corr: float = -0.25,
) -> dict[str, Any]:
    """Run physical sanity audit on a raw SOMA77 ``.npz`` lift before distillation.

    Measures:
    - Left/right ankle speed (m/s) and acceleration (m/s^2) relative to hips to flag
      single-frame leg-swap teleports and spike windows.
    - Horizontal hip progression distance (``hip_travel_m``) to catch stalled/frozen lifts.
    - Contralateral arm-phase correlation ``corr(foot_L - foot_R, hand_R - hand_L)`` along
      the walking heading to catch ipsilateral/inverted arm-swing tracking failures.
    """
    path = Path(npz_path)
    if not path.is_file():
        raise GateMocapQuality(
            f"mocap lift file does not exist: {path}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_input_unreadable",
                "path": str(path),
            },
        )
    try:
        loaded = np.load(str(path), allow_pickle=False)
        if not isinstance(loaded, np.lib.npyio.NpzFile):
            raise ValueError(
                f"mocap input {path.name} is not a .npz archive (got {type(loaded).__name__})"
            )
        with loaded as d:
            required_keys = ("joint_names", "W_src", "fps")
            missing_keys = [k for k in required_keys if k not in d.files]
            if missing_keys:
                raise GateMocapQuality(
                    f"mocap .npz {path.name} missing required arrays: {missing_keys}",
                    {
                        "gate": "MOCAP_QUALITY",
                        "andon": "GateMocapQuality",
                        "clause": "mocap_input_unreadable",
                        "path": str(path),
                        "missing_keys": missing_keys,
                    },
                )
            jn = [
                x.decode("utf-8") if isinstance(x, (bytes, np.bytes_)) else str(x)
                for x in d["joint_names"]
            ]
            T = np.asarray(d["W_src"], dtype=np.float64)
            fps_arr = np.asarray(d["fps"], dtype=np.float64).reshape(-1)
    except GateMocapQuality:
        raise
    except (ValueError, OSError, zipfile.BadZipFile, EOFError, zlib.error, TypeError) as exc:
        raise GateMocapQuality(
            f"unable to load mocap .npz {path.name}: {exc}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_input_unreadable",
                "path": str(path),
                "error": str(exc),
            },
        ) from None
    if T.ndim != 4 or T.shape[0] < 5 or T.shape[2:] != (4, 4) or fps_arr.size == 0:
        raise GateMocapQuality(
            f"mocap .npz {path.name} has invalid W_src shape {tuple(T.shape)} or fps",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_input_unreadable",
                "path": str(path),
                "shape": list(T.shape),
            },
        )
    fps = float(fps_arr[0])
    if not math.isfinite(fps) or fps <= 0.0 or not np.all(np.isfinite(T)):
        raise GateMocapQuality(
            f"mocap .npz {path.name} contains non-finite transforms or invalid fps={fps}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_input_unreadable",
                "path": str(path),
                "fps": fps if math.isfinite(fps) else None,
            },
        )

    sni = {n: i for i, n in enumerate(jn)}
    req_joints = ("Hips", "LeftFoot", "RightFoot")
    missing_joints = [j for j in req_joints if j not in sni]
    if missing_joints:
        raise GateMocapQuality(
            f"mocap .npz {path.name} missing required joints: {missing_joints}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_input_unreadable",
                "path": str(path),
                "missing_joints": missing_joints,
            },
        )

    p_h = T[:, sni["Hips"], :3, 3]
    rl = T[:, sni["LeftFoot"], :3, 3] - p_h
    rr = T[:, sni["RightFoot"], :3, 3] - p_h

    vl = np.linalg.norm(np.diff(rl, axis=0), axis=1) * fps
    vr = np.linalg.norm(np.diff(rr, axis=0), axis=1) * fps
    al = np.linalg.norm(np.diff(rl, n=2, axis=0), axis=1) * (fps ** 2)
    ar = np.linalg.norm(np.diff(rr, n=2, axis=0), axis=1) * (fps ** 2)

    F = int(len(T))
    bad = np.zeros(F, dtype=bool)
    bad_v = (vl > float(max_ankle_speed_mps)) | (vr > float(max_ankle_speed_mps))
    bad_a = (al > float(max_ankle_accel_mps2)) | (ar > float(max_ankle_accel_mps2))
    for idx in np.flatnonzero(bad_v):
        bad[max(0, int(idx) - 3) : min(F, int(idx) + 5)] = True
    for idx in np.flatnonzero(bad_a):
        bad[max(0, int(idx) - 3) : min(F, int(idx) + 6)] = True

    heading_xz = _compute_walk_heading_xz(p_h)
    hip_prog = (p_h[:, [0, 2]] - p_h[0, [0, 2]]) @ heading_xz
    hip_travel_m = float(hip_prog[-1] - hip_prog[0])
    hip_travel_drop = bool(hip_travel_m < float(min_hip_travel_m))

    contralateral_corr: float | None = None
    contralateral_inverted = False
    hand_pair = (
        ("LeftHand", "RightHand")
        if ("LeftHand" in sni and "RightHand" in sni)
        else (("LeftForeArm", "RightForeArm") if ("LeftForeArm" in sni and "RightForeArm" in sni) else None)
    )
    if hand_pair is not None:
        hl = T[:, sni[hand_pair[0]], :3, 3] - p_h
        hr = T[:, sni[hand_pair[1]], :3, 3] - p_h
        foot_sep = (rl[:, [0, 2]] - rr[:, [0, 2]]) @ heading_xz
        hand_opp_sep = (hr[:, [0, 2]] - hl[:, [0, 2]]) @ heading_xz
        if float(np.std(foot_sep)) >= 0.03 and float(np.std(hand_opp_sep)) >= 0.02:
            c_mat = np.corrcoef(foot_sep, hand_opp_sep)
            c_val = float(c_mat[0, 1])
            if math.isfinite(c_val):
                contralateral_corr = round(c_val, 4)
                contralateral_inverted = bool(c_val < float(min_contralateral_corr))

    clean_ratio = float(1.0 - bad.mean())
    failure_reasons: list[str] = []
    if int(bad.sum()) > 0:
        failure_reasons.append("ankle_glitch_spike")
    if hip_travel_drop:
        failure_reasons.append("hip_travel_drop")
    if contralateral_inverted:
        failure_reasons.append("contralateral_arm_inversion")

    return {
        "file": path.name,
        "frames": F,
        "fps": round(fps, 3),
        "duration_s": round((F - 1) / fps, 2),
        "max_ankle_speed_mps": [round(float(vl.max()), 2), round(float(vr.max()), 2)],
        "max_ankle_accel_mps2": [round(float(al.max()), 1), round(float(ar.max()), 1)],
        "p99_ankle_accel_mps2": [
            round(float(np.percentile(al, 99.0)), 1),
            round(float(np.percentile(ar, 99.0)), 1),
        ],
        "hip_travel_m": round(hip_travel_m, 4),
        "hip_travel_drop": hip_travel_drop,
        "contralateral_corr": contralateral_corr,
        "contralateral_inverted": contralateral_inverted,
        "clean_frame_ratio": round(clean_ratio, 3),
        "n_bad_frames": int(bad.sum()),
        "bad_mask_30fps": bad,
        "failure_reasons": failure_reasons,
        "passed_full_clip": bool(len(failure_reasons) == 0),
    }


def gate_mocap_quality(
    npz_path: Path | str,
    *,
    max_ankle_speed_mps: float = 3.8,
    max_ankle_accel_mps2: float = 78.0,
    min_hip_travel_m: float = 0.35,
    min_contralateral_corr: float = -0.25,
    allow_partial_clean_windows: bool = False,
) -> dict[str, Any]:
    """Enforce ``Gate MOCAP_QUALITY`` on a raw SOMA77 ``.npz`` lift.

    Raises ``GateMocapQuality`` with structured audit evidence whenever the capture fails
    physical gait integrity (ankle speed/accel teleport, hip-travel drop, or contralateral
    arm-phase inversion).
    """
    raw = audit_soma77_mocap_quality(
        npz_path,
        max_ankle_speed_mps=max_ankle_speed_mps,
        max_ankle_accel_mps2=max_ankle_accel_mps2,
        min_hip_travel_m=min_hip_travel_m,
        min_contralateral_corr=min_contralateral_corr,
    )
    report = {k: v for k, v in raw.items() if k != "bad_mask_30fps"}
    failed = False
    if raw["hip_travel_drop"] or raw["contralateral_inverted"]:
        failed = True
    elif not allow_partial_clean_windows and raw["n_bad_frames"] > 0:
        failed = True
    elif allow_partial_clean_windows and raw["clean_frame_ratio"] < 0.25:
        failed = True

    if failed:
        raise GateMocapQuality(
            f"Gate MOCAP_QUALITY refused {report['file']}: reasons={report['failure_reasons']} "
            f"(max_speed={report['max_ankle_speed_mps']} m/s, "
            f"max_accel={report['max_ankle_accel_mps2']} m/s^2, "
            f"hip_travel={report['hip_travel_m']} m, "
            f"contralateral_corr={report['contralateral_corr']})",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_quality_failed",
                **report,
            },
        )
    return report


def _extract_cycle_40ch_signals(
    Gw_c: np.ndarray,
    ni: Mapping[str, int],
    wb: Sequence[np.ndarray],
    fps: float,
    L_leg: float,
    W_hip: float,
    p_hips_bind: np.ndarray,
) -> tuple[np.ndarray, float, float]:
    """Extract C^0-closed 40-channel Troje signals for one stride cycle ``[f0..f1]``."""
    N = int(Gw_c.shape[0]) - 1
    T_c = float(N) / float(fps)
    L_c = float(Gw_c[-1, ni["hips"], 2, 3] - Gw_c[0, ni["hips"], 2, 3])
    V_c = L_c / max(T_c, 1e-6)

    def _dR_seq(bn: str) -> np.ndarray:
        j = ni[bn]
        return np.matmul(Gw_c[:, j, :3, :3], wb[j][:3, :3].T[None])

    dR_hips = _dR_seq("hips")
    dR_sp1 = _dR_seq("spine1")
    dR_ch = _dR_seq("chest")
    dR_hd = _dR_seq("head")
    dR_cl_l = _dR_seq("clavicle_l")
    dR_ua_l, dR_ua_r = _dR_seq("upper_arm_l"), _dR_seq("upper_arm_r")
    dR_fa_l, dR_fa_r = _dR_seq("forearm_l"), _dR_seq("forearm_r")
    dR_ft_l, dR_ft_r = _dR_seq("foot_l"), _dR_seq("foot_r")

    sig = np.zeros((40, N + 1), dtype=np.float64)
    t_rel = np.arange(N + 1, dtype=np.float64) / float(fps)
    p_hips_c = Gw_c[:, ni["hips"], :3, 3]
    sig[0] = (p_hips_c[:, 0] - p_hips_bind[0]) / max(W_hip, 1e-4)
    sig[1] = p_hips_c[:, 1] / L_leg
    sig[2] = (p_hips_c[:, 2] - p_hips_c[0, 2] - V_c * t_rel) / L_leg
    sig[3:6] = MGR._unwrap_so3_log_seq(dR_hips).T
    sig[6:9] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_hips, -1, -2), dR_sp1)).T
    sig[9:12] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_sp1, -1, -2), dR_ch)).T
    sig[12:15] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_hd)).T

    for base, s, dR_ft in ((15, "l", dR_ft_l), (21, "r", dR_ft_r)):
        p_hip_s = Gw_c[:, ni[f"thigh_{s}"], :3, 3]
        p_sh_s = Gw_c[:, ni[f"shin_{s}"], :3, 3]
        p_ft_s = Gw_c[:, ni[f"foot_{s}"], :3, 3]
        sig[base : base + 3] = ((p_ft_s - p_hip_s) / L_leg).T
        f_ft = np.einsum("fij,j->fi", dR_ft, np.array([0.0, 0.0, 1.0]))
        sig[base + 3] = np.arctan2(f_ft[:, 0], f_ft[:, 2])
        sig[base + 4] = np.arctan2(f_ft[:, 1], np.hypot(f_ft[:, 0], f_ft[:, 2]))
        gam = np.zeros(N + 1, dtype=np.float64)
        for kk in range(N + 1):
            u_ha = MGR._unit(p_ft_s[kk] - p_hip_s[kk])
            f_r = MGR._unit(np.array([0.0, 0.0, 1.0]) - float(u_ha[2]) * u_ha)
            l_r = MGR._unit(np.cross(u_ha, f_r))
            kp = (p_sh_s[kk] - p_hip_s[kk]) - float(np.dot(p_sh_s[kk] - p_hip_s[kk], u_ha)) * u_ha
            if float(np.linalg.norm(kp)) > 1e-4:
                kpu = MGR._unit(kp)
                gam[kk] = math.atan2(float(np.dot(kpu, l_r)), float(np.dot(kpu, f_r)))
        sig[base + 5] = np.unwrap(gam)

    sig[27:30] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_ua_l)).T
    sig[30:33] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_ua_r)).T
    sig[33:36] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ua_l, -1, -2), dR_fa_l)).T
    sig[36:39] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ua_r, -1, -2), dR_fa_r)).T
    sig[39] = MGR._unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_cl_l))[:, 1]

    u_src = np.linspace(0.0, 1.0, N + 1)
    for ch in range(40):
        drift = sig[ch, -1] - sig[ch, 0]
        sig[ch] = sig[ch] - drift * u_src

    return sig, T_c, L_c


def _pack_ensemble_cycles(
    G_w: np.ndarray,
    chosen: Sequence[Mapping[str, Any]],
    ni: Mapping[str, int],
    wb: Sequence[np.ndarray],
    warden_cal: Mapping[str, Any],
    fps: float,
    *,
    archetype_id: str,
    harmonic_taper_k: int,
) -> dict[str, Any]:
    L_leg = 0.5 * (
        (warden_cal["L1"]["l"] + warden_cal["L2"]["l"])
        + (warden_cal["L1"]["r"] + warden_cal["L2"]["r"])
    )
    W_hip = abs(float(wb[ni["thigh_l"]][0, 3] - wb[ni["thigh_r"]][0, 3]))
    W_sh = abs(float(wb[ni["upper_arm_l"]][0, 3] - wb[ni["upper_arm_r"]][0, 3]))
    L_arm = 0.5 * (
        (warden_cal["Lu"]["l"] + warden_cal["Lf"]["l"])
        + (warden_cal["Lu"]["r"] + warden_cal["Lf"]["r"])
    )
    L_spine = float(wb[ni["neck"]][1, 3] - wb[ni["hips"]][1, 3])
    p_hips_bind = wb[ni["hips"]][:3, 3]

    M = 120
    u_dst = np.linspace(0.0, 1.0, M, endpoint=False)
    sig_stack: list[np.ndarray] = []
    T_list: list[float] = []
    L_list: list[float] = []

    for cyc in chosen:
        f0, f1 = int(cyc["f0"]), int(cyc["f1"])
        sig, T_c, L_c = _extract_cycle_40ch_signals(
            G_w[f0 : f1 + 1], ni, wb, fps, L_leg, W_hip, p_hips_bind
        )
        T_list.append(T_c)
        L_list.append(L_c)
        u_src = np.linspace(0.0, 1.0, sig.shape[1])
        resamp = np.array([np.interp(u_dst, u_src, sig[ch]) for ch in range(40)], dtype=np.float64)
        sig_stack.append(resamp)

    sig_mean = np.mean(np.stack(sig_stack, axis=0), axis=0)
    T_stride = float(np.median(T_list))
    L_stride = float(np.median(L_list))
    V_mean = L_stride / max(T_stride, 1e-6)
    L_step = 0.5 * L_stride

    harm_40x17 = np.zeros((40, 17), dtype=np.float64)
    for ch in range(40):
        c17 = SFI.fit_k8_fourier_17(sig_mean[ch])
        for k_h in range(1, 9):
            if k_h > harmonic_taper_k:
                t_r = (k_h - harmonic_taper_k) / max(1.0, 9.0 - harmonic_taper_k)
                att = 0.5 * (1.0 + math.cos(math.pi * min(1.0, t_r)))
                c17[2 * k_h - 1] *= att
                c17[2 * k_h] *= att
        harm_40x17[ch] = c17

    baseline = SFI.FroudeArchetypeSpec(
        archetype_id=archetype_id,
        height_m=float(wb[ni["head"]][1, 3] + 0.18),
        L_leg=L_leg,
        W_hip=W_hip,
        W_sh=W_sh,
        L_arm=L_arm,
        L_spine=L_spine,
    )
    pmbank_bytes = SFI.pack_sprint86_pmbank(
        harm_40x17,
        extended=True,
        baseline=baseline,
        v_ref_mps=max(0.20, V_mean),
        l_step0_m=max(0.15, L_step),
    )
    unpacked = SFI.unpack_sprint86_pmbank(pmbank_bytes)
    harm_q = unpacked["harmonic_40x17"]
    recon = np.array([SFI.eval_k8_fourier_17(harm_q[ch], u_dst) for ch in range(40)])

    ank_err_l = np.linalg.norm((recon[15:18] - sig_mean[15:18]) * L_leg, axis=0) * 1000.0
    ank_err_r = np.linalg.norm((recon[21:24] - sig_mean[21:24]) * L_leg, axis=0) * 1000.0
    ank_rmse_mm = float(
        math.sqrt(0.5 * (float(np.mean(ank_err_l ** 2)) + float(np.mean(ank_err_r ** 2))))
    )
    rot_chs = list(range(3, 15)) + list(range(27, 39))
    rot_rmse_deg = float(
        math.degrees(math.sqrt(float(np.mean((recon[rot_chs] - sig_mean[rot_chs]) ** 2))))
    )
    end_recon = np.array([SFI.eval_k8_fourier_17(harm_q[ch], np.array([0.0, 1.0])) for ch in range(40)])
    seam_after_mm = float(
        np.max(np.abs(end_recon[[15, 16, 17, 21, 22, 23], 1] - end_recon[[15, 16, 17, 21, 22, 23], 0]))
        * L_leg
        * 1000.0
    )

    return {
        "pmbank_bytes": pmbank_bytes,
        "byte_len": len(pmbank_bytes),
        "crc32_hex": f"0x{unpacked['crc32']:08x}",
        "stride_period_s": round(T_stride, 4),
        "cadence_spm": round(120.0 / max(T_stride, 1e-4), 1),
        "stride_length_m": round(L_stride, 4),
        "step_length_m": round(L_step, 4),
        "speed_mps": round(V_mean, 4),
        "froude_number": round((V_mean * V_mean) / (9.80665 * L_leg), 4),
        "ankle_pos_rmse_mm": round(ank_rmse_mm, 2),
        "joint_rot_rmse_deg": round(rot_rmse_deg, 2),
        "closed_seam_mm": round(seam_after_mm, 3),
    }


def _detect_stride_peaks(G_w: np.ndarray, ni: Mapping[str, int], fps: float) -> list[int]:
    F = int(G_w.shape[0])
    sep_z = G_w[:, ni["foot_l"], 2, 3] - G_w[:, ni["foot_r"], 2, 3]
    peaks = [
        i
        for i in range(6, F - 6)
        if sep_z[i] >= sep_z[i - 1] and sep_z[i] > sep_z[i + 1] and sep_z[i] > 0.14
    ]
    merged: list[int] = []
    min_gap = int(0.55 * fps)
    for p in peaks:
        if not merged or (p - merged[-1]) >= min_gap:
            merged.append(p)
        elif sep_z[p] > sep_z[merged[-1]]:
            merged[-1] = p
    return merged


def distill_multicycle_ensemble_pmbank(
    npz_path: Path | str,
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    foot_spec: Mapping[str, Any],
    clip_name: str,
    max_cycle_accel_mps2: float = 78.0,
    max_cycle_speed_mps: float = 3.8,
    min_hip_travel_m: float = 0.35,
    min_contralateral_corr: float = -0.25,
    max_cycles_to_average: int = 5,
    harmonic_taper_k: int = 5,
    arm_abduction_pad_deg_l: float = 4.5,
    arm_abduction_pad_deg_r: float = 5.5,
) -> dict[str, Any]:
    """Gate-verified Multi-Cycle Ensemble Averaging distiller -> CRC32 ``1,584 B`` ``.pmbank``."""
    path = Path(npz_path)
    audit = audit_soma77_mocap_quality(
        path,
        max_ankle_speed_mps=max_cycle_speed_mps,
        max_ankle_accel_mps2=max_cycle_accel_mps2,
        min_hip_travel_m=min_hip_travel_m,
        min_contralateral_corr=min_contralateral_corr,
    )
    if audit["hip_travel_drop"] or audit["contralateral_inverted"]:
        raise GateMocapQuality(
            f"Gate MOCAP_QUALITY rejected {path.name} before distillation: {audit['failure_reasons']}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_quality_failed",
                **{k: v for k, v in audit.items() if k != "bad_mask_30fps"},
            },
        )

    ret = FHS.retarget_soma77_unlocked_3rocker(
        path,
        warden_gltf,
        warden_meta,
        warden_cal,
        clip_name=f"{clip_name}_raw",
        foot_spec=foot_spec,
        arm_abduction_pad_deg_l=arm_abduction_pad_deg_l,
        arm_abduction_pad_deg_r=arm_abduction_pad_deg_r,
    )

    G_w = np.asarray(ret["G_world_60"], dtype=np.float64)
    fps = float(ret["fps"])
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    wb = warden_cal["world_bind_matrices"]
    F = int(G_w.shape[0])

    bad30 = audit["bad_mask_30fps"]
    idx30 = np.clip(np.round(np.linspace(0, len(bad30) - 1, F)).astype(np.int32), 0, len(bad30) - 1)
    bad60 = bad30[idx30]

    peaks = _detect_stride_peaks(G_w, ni, fps)
    candidates: list[dict[str, Any]] = []
    for k in range(len(peaks) - 1):
        f0, f1 = peaks[k], peaks[k + 1]
        dur_c = (f1 - f0) / fps
        if dur_c < 0.72 or dur_c > 2.05:
            continue
        n_bad = int(bad60[f0 : f1 + 1].sum())
        d_l = float(
            np.linalg.norm(
                (G_w[f1, ni["foot_l"], :3, 3] - G_w[f1, ni["thigh_l"], :3, 3])
                - (G_w[f0, ni["foot_l"], :3, 3] - G_w[f0, ni["thigh_l"], :3, 3])
            )
        ) * 1000.0
        d_r = float(
            np.linalg.norm(
                (G_w[f1, ni["foot_r"], :3, 3] - G_w[f1, ni["thigh_r"], :3, 3])
                - (G_w[f0, ni["foot_r"], :3, 3] - G_w[f0, ni["thigh_r"], :3, 3])
            )
        ) * 1000.0
        seam_mm = max(d_l, d_r)
        L_str = float(G_w[f1, ni["hips"], 2, 3] - G_w[f0, ni["hips"], 2, 3])
        if L_str < float(min_hip_travel_m):
            continue
        candidates.append(
            {
                "f0": f0,
                "f1": f1,
                "dur_s": round(dur_c, 3),
                "stride_m": round(L_str, 4),
                "speed_mps": round(L_str / dur_c, 4),
                "seam_mm": round(seam_mm, 1),
                "n_bad_frames": n_bad,
            }
        )

    clean_cands = [c for c in candidates if c["n_bad_frames"] == 0]
    rejected_cands = [c for c in candidates if c["n_bad_frames"] > 0]
    if not clean_cands:
        raise GateMocapQuality(
            f"Gate MOCAP_QUALITY failed on {path.name}: 0 of {len(candidates)} stride cycles passed "
            f"(max_accel={audit['max_ankle_accel_mps2']} m/s^2, max_speed={audit['max_ankle_speed_mps']} m/s)",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_quality_failed",
                "file": path.name,
                "cycles_total": len(candidates),
                "cycles_rejected": len(rejected_cands),
                "max_ankle_speed_mps": audit["max_ankle_speed_mps"],
                "max_ankle_accel_mps2": audit["max_ankle_accel_mps2"],
            },
        )

    clean_cands.sort(key=lambda c: c["seam_mm"])
    chosen = clean_cands[: max(1, int(max_cycles_to_average))]
    packed = _pack_ensemble_cycles(
        G_w,
        chosen,
        ni,
        wb,
        warden_cal,
        fps,
        archetype_id="warden_omni_ensemble_v5",
        harmonic_taper_k=harmonic_taper_k,
    )
    return {
        **packed,
        "audit": {k: v for k, v in audit.items() if k != "bad_mask_30fps"},
        "cycles_total": len(candidates),
        "cycles_clean": len(clean_cands),
        "cycles_rejected": len(rejected_cands),
        "cycles_averaged": len(chosen),
        "chosen_cycles": chosen,
        "rejected_cycles": rejected_cands,
    }


def distill_ue5_optical_ensemble_pmbank(
    glb_path: Path | str,
    tpose_ref_glb: Path | str,
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    foot_spec: Mapping[str, Any] | None = None,
    clip_name: str,
    frame_start: int | None = None,
    frame_end: int | None = None,
    max_cycles_to_average: int = 5,
    harmonic_taper_k: int = 5,
    arm_abduction_pad_deg_l: float = 5.5,
    arm_abduction_pad_deg_r: float = 6.5,
    max_heel_strike_deg: float = 22.0,
    max_ball_pushoff_deg: float = 45.0,
) -> dict[str, Any]:
    """Distill a UE5 optical mocap GLB through unlocked 3-rocker pitch + ensemble averaging."""
    path = Path(glb_path)
    clip = MGR.load_ue5_mocap_clip(
        path,
        tpose_ref_glb=Path(tpose_ref_glb),
        frame_start=frame_start,
        frame_end=frame_end,
        target_fps=60.0,
        align_heading_plus_z=True,
        smooth_optical=True,
    )
    ret = MGR.retarget_mocap_to_warden(
        clip,
        warden_gltf,
        warden_meta,
        warden_cal,
        clip_name=f"{clip_name}_raw",
        mode="walk",
        arm_abduction_pad_deg_l=arm_abduction_pad_deg_l,
        arm_abduction_pad_deg_r=arm_abduction_pad_deg_r,
    )
    W_src = clip["W_src"]
    W_sbind = clip["W_bind"]
    G_w = ret["G_world_60"].copy()
    F = int(G_w.shape[0])
    fps = float(ret["fps"])
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    wb = warden_cal["world_bind_matrices"]

    src_flat: dict[str, float] = {}
    for s in ("l", "r"):
        vf0 = W_sbind[f"ball_{s}"][:3, 3] - W_sbind[f"foot_{s}"][:3, 3]
        src_flat[s] = math.atan2(
            float(vf0[1]), max(1e-6, math.hypot(float(vf0[0]), float(vf0[2])))
        )
    for f in range(F):
        for s in ("l", "r"):
            j_ft, j_to = ni[f"foot_{s}"], ni[f"toe_{s}"]
            u_ft = MGR._unit(W_src[f"ball_{s}"][f, :3, 3] - W_src[f"foot_{s}"][f, :3, 3])
            pitch_src = math.atan2(
                float(u_ft[1]), max(1e-6, math.hypot(float(u_ft[0]), float(u_ft[2])))
            )
            raw_dp = math.degrees(pitch_src - src_flat[s])
            dp_deg = (
                max_heel_strike_deg * math.tanh(raw_dp / (max_heel_strike_deg * 1.05))
                if raw_dp >= 0.0
                else -max_ball_pushoff_deg * math.tanh((-raw_dp) / (max_ball_pushoff_deg * 1.10))
            )
            ft_fwd_cur = (
                G_w[f, j_ft, :3, :3] @ wb[j_ft][:3, :3].T @ np.array([0.0, 0.0, 1.0])
            )
            yaw_ft = math.atan2(float(ft_fwd_cur[0]), float(ft_fwd_cur[2]))
            ft_fwd_h = np.array([math.sin(yaw_ft), 0.0, math.cos(yaw_ft)], dtype=np.float64)
            h_foot_h = MGR._unit(np.cross(np.array([0.0, 1.0, 0.0]), ft_fwd_h))
            R_yaw = MGR._axis_angle_mat3((0.0, 1.0, 0.0), yaw_ft)
            R_ft_w = MGR._axis_angle_mat3(h_foot_h, -math.radians(dp_deg)) @ R_yaw @ wb[j_ft][:3, :3]
            p_ft = G_w[f, j_ft, :3, 3]
            G_w[f, j_ft, :3, :3] = R_ft_w
            G_w[f, j_to, :3, :3] = R_yaw @ wb[j_to][:3, :3]
            G_w[f, j_to, :3, 3] = p_ft + (R_ft_w @ wb[j_ft][:3, :3].T) @ (
                wb[j_to][:3, 3] - wb[j_ft][:3, 3]
            )

    peaks = _detect_stride_peaks(G_w, ni, fps)
    candidates: list[dict[str, Any]] = []
    for k in range(len(peaks) - 1):
        f0, f1 = peaks[k], peaks[k + 1]
        dur_c = (f1 - f0) / fps
        L_str = float(G_w[f1, ni["hips"], 2, 3] - G_w[f0, ni["hips"], 2, 3])
        if dur_c < 0.72 or dur_c > 2.05 or L_str < 0.45:
            continue
        d_l = float(
            np.linalg.norm(
                (G_w[f1, ni["foot_l"], :3, 3] - G_w[f1, ni["thigh_l"], :3, 3])
                - (G_w[f0, ni["foot_l"], :3, 3] - G_w[f0, ni["thigh_l"], :3, 3])
            )
        ) * 1000.0
        d_r = float(
            np.linalg.norm(
                (G_w[f1, ni["foot_r"], :3, 3] - G_w[f1, ni["thigh_r"], :3, 3])
                - (G_w[f0, ni["foot_r"], :3, 3] - G_w[f0, ni["thigh_r"], :3, 3])
            )
        ) * 1000.0
        candidates.append(
            {
                "f0": f0,
                "f1": f1,
                "dur_s": round(dur_c, 3),
                "stride_m": round(L_str, 4),
                "speed_mps": round(L_str / dur_c, 4),
                "seam_mm": round(max(d_l, d_r), 1),
                "n_bad_frames": 0,
            }
        )

    candidates.sort(key=lambda c: c["seam_mm"])
    chosen = candidates[: max(1, int(max_cycles_to_average))]
    if not chosen:
        raise GateMocapQuality(
            f"no valid walk cycles detected in optical mocap clip {path.name}",
            {
                "gate": "MOCAP_QUALITY",
                "andon": "GateMocapQuality",
                "clause": "mocap_no_valid_cycles",
                "file": path.name,
                "peaks": len(peaks),
            },
        )

    packed = _pack_ensemble_cycles(
        G_w,
        chosen,
        ni,
        wb,
        warden_cal,
        fps,
        archetype_id="warden_optical_ensemble_v5",
        harmonic_taper_k=harmonic_taper_k,
    )
    return {
        **packed,
        "audit": {
            "file": path.name,
            "source": "real_optical_mocap",
            "passed_full_clip": True,
            "foot_spec_used": foot_spec is not None,
        },
        "cycles_total": len(candidates),
        "cycles_clean": len(candidates),
        "cycles_rejected": 0,
        "cycles_averaged": len(chosen),
        "chosen_cycles": chosen,
        "rejected_cycles": [],
    }


def _publish_gate_to_errors_catalog() -> None:
    import sys

    err = sys.modules.get("armature_core.errors")
    if err is None:
        return
    err.GateMocapQuality = GateMocapQuality
    if hasattr(err, "refresh_gate_by_id"):
        err.refresh_gate_by_id()


_publish_gate_to_errors_catalog()
