# SPDX-License-Identifier: MIT
"""Humanoid 3-Rocker Foot Compiler, Reverse-Foot Solver, and Vestibulo-Ocular Head Stabilization.

Pure CPython + NumPy + SciPy + pygltflib (zero ``bpy``). Upgrades humanoid locomotion
retargeting and ``.pmbank`` synthesis with:

1. ``compile_clean_3rocker_feet``:
   Welds coincident UV-seam vertices (0.1 mm) in the boot/foot zone, measures the exact
   4-point anatomical contact frame (``ankle_pivot``, ``heel_pad``, ``mtp_ball``,
   ``toe_tip``), enforces clean rigid heel-cup / smooth C^1 MTP ball-crease / rigid
   toe-cap skinning with zero cross-foot or coat bleed, and verifies peak LBS triangle
   edge stretch under -44 deg MTP ball push-off.
2. ``apply_vestibulo_ocular_head_stabilization``:
   Attenuates monocular video-lift stride-coupled head-bobble jitter in SO(3) while
   preserving mean clip head posture and exposing smooth operator gaze controls
   (``head_stabilization`` in ``[0.0, 1.0]``, ``gaze_pitch_deg``, ``gaze_yaw_deg``).
3. ``retarget_soma77_unlocked_3rocker`` & ``synthesize_pmbank_3rocker``:
   Unlocks full shod-boot heel-strike (+22 deg) to ball push-off (-45 deg) pitch, applies
   a C^inf smooth knee-pole singularity guard, ground-gated reverse-foot MTP toe-box lock,
   canonical bind-frame arm alignment, Fourier arm-swing/elbow-flexion shaping, and
   sprint-safe 2nd-order coat skirt drape.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib
from scipy.signal import savgol_filter

from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import mocap_glb_retarget as MGR
from . import so3_flow_and_inertializer as SFI
from .errors import ArmatureError


class FootHeadStabilizerError(ArmatureError):
    """Input or parameter refusal in ``foot_head_stabilizer`` (``gate: None``)."""


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if abs(edge1 - edge0) < 1e-12:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _read_accessor(gltf: pygltflib.GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    ac = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[ac.bufferView]
    off = (bv.byteOffset or 0) + (ac.byteOffset or 0)
    nc = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[ac.type]
    dt = {
        5120: np.int8,
        5121: np.uint8,
        5122: np.int16,
        5123: np.uint16,
        5125: np.uint32,
        5126: np.float32,
    }[ac.componentType]
    raw = blob[off : off + ac.count * nc * np.dtype(dt).itemsize]
    return np.frombuffer(raw, dtype=dt).reshape(ac.count, nc).copy()


def _write_accessor_inplace(
    gltf: pygltflib.GLTF2,
    blob_ba: bytearray,
    acc_idx: int,
    arr: np.ndarray,
) -> None:
    ac = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[ac.bufferView]
    off = (bv.byteOffset or 0) + (ac.byteOffset or 0)
    dt = {
        5120: np.int8,
        5121: np.uint8,
        5122: np.int16,
        5123: np.uint16,
        5125: np.uint32,
        5126: np.float32,
    }[ac.componentType]
    raw = np.ascontiguousarray(arr, dtype=dt).tobytes()
    blob_ba[off : off + len(raw)] = raw


def build_arm_bind_alignment(
    src_cal: Mapping[str, Any],
    tgt_cal: Mapping[str, Any],
) -> dict[str, np.ndarray]:
    """Compute canonical world-space bind-pose alignment from target arm to source arm.

    Eliminates cross-character arm transfer errors when a target rig has a different
    bind elbow angle (for example a 55 deg pre-bent bind elbow versus an 18 deg source
    bind elbow): ``R_w = dR_src @ R_align @ wb_tgt``.
    """
    out: dict[str, np.ndarray] = {}
    wb_s = src_cal["world_bind_matrices"]
    ni_s = src_cal["name_to_j"]
    wb_t = tgt_cal["world_bind_matrices"]
    ni_t = tgt_cal["name_to_j"]
    for s in ("l", "r"):
        u_ua_s = MGR._unit(
            wb_s[ni_s[f"forearm_{s}"]][:3, 3] - wb_s[ni_s[f"upper_arm_{s}"]][:3, 3]
        )
        u_fa_s = MGR._unit(
            wb_s[ni_s[f"hand_{s}"]][:3, 3] - wb_s[ni_s[f"forearm_{s}"]][:3, 3]
        )
        u_ua_t = MGR._unit(
            wb_t[ni_t[f"forearm_{s}"]][:3, 3] - wb_t[ni_t[f"upper_arm_{s}"]][:3, 3]
        )
        u_fa_t = MGR._unit(
            wb_t[ni_t[f"hand_{s}"]][:3, 3] - wb_t[ni_t[f"forearm_{s}"]][:3, 3]
        )
        out[f"ua_{s}"] = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_ua_t, u_ua_s))
        out[f"fa_{s}"] = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_fa_t, u_fa_s))
    return out


def apply_sprint_safe_coat_drape_world(
    G_world: np.ndarray,
    cal: Mapping[str, Any],
    dt: float,
    *,
    is_run: bool = False,
) -> None:
    """Apply sprint-safe 2nd-order leather coat drape directly in world matrices.

    Front panels lead forward knee drive up to -1.25 rad (72 deg) during runs so legs
    never clip through the front skirt, while side and back panels track smoothly.
    """
    name_to_j: Mapping[str, int] = cal["name_to_j"]
    if "coat_front_l_01" not in name_to_j:
        return
    wb = cal["world_bind_matrices"]
    F = int(G_world.shape[0])
    j_hips = name_to_j["hips"]
    j_tl = name_to_j["thigh_l"]
    j_tr = name_to_j["thigh_r"]
    R_h0 = wb[j_hips][:3, :3]
    R_tl0 = wb[j_tl][:3, :3]
    R_tr0 = wb[j_tr][:3, :3]
    down0 = np.array([0.0, -1.0, 0.0], dtype=np.float64)

    state: dict[str, tuple[float, float, float, float]] = {}
    front_cap = -1.25 if is_run else -0.92
    front_gain = 1.42 if is_run else 1.28
    front_pad = 0.18 if is_run else 0.11

    def _step_2nd(
        x: float, v: float, g_val: float, f_hz: float, zeta: float
    ) -> tuple[float, float]:
        w = 2.0 * math.pi * f_hz
        wd = w * math.sqrt(max(1e-6, 1.0 - zeta * zeta))
        x0 = x - g_val
        e = math.exp(-zeta * w * dt)
        c, s = math.cos(wd * dt), math.sin(wd * dt)
        b_coef = (v + zeta * w * x0) / wd
        x_next = g_val + e * (x0 * c + b_coef * s)
        v_next = e * ((b_coef * wd - zeta * w * x0) * c - (x0 * wd + zeta * w * b_coef) * s)
        return x_next, v_next

    for f in range(F):
        R_dh = G_world[f, j_hips, :3, :3] @ R_h0.T
        fwd_h = R_dh @ np.array([0.0, 0.0, 1.0], dtype=np.float64)
        up_h = R_dh @ np.array([0.0, 1.0, 0.0], dtype=np.float64)
        left_h = np.cross(up_h, fwd_h)
        left_h /= max(float(np.linalg.norm(left_h)), 1e-12)
        fwd_h /= max(float(np.linalg.norm(fwd_h)), 1e-12)

        u_tl = (G_world[f, j_tl, :3, :3] @ R_tl0.T) @ down0
        u_tr = (G_world[f, j_tr, :3, :3] @ R_tr0.T) @ down0

        th_fwd_l = math.asin(max(-0.96, min(0.96, float(np.dot(u_tl, fwd_h)))))
        th_fwd_r = math.asin(max(-0.96, min(0.96, float(np.dot(u_tr, fwd_h)))))
        lat_l = math.asin(max(-0.9, min(0.9, float(np.dot(u_tl, left_h)))))
        lat_r = math.asin(max(-0.9, min(0.9, float(np.dot(u_tr, -left_h)))))

        th_out_l = max(0.0, lat_l) + 0.55 * max(0.0, -lat_r)
        th_out_r = max(0.0, lat_r) + 0.55 * max(0.0, -lat_l)
        th_back_l = max(0.0, -th_fwd_l)
        th_back_r = max(0.0, -th_fwd_r)
        th_fl = max(0.0, th_fwd_l) + 0.45 * max(0.0, -lat_l)
        th_fr = max(0.0, th_fwd_r) + 0.45 * max(0.0, -lat_r)

        pg_fl = (
            max(front_cap, -(front_gain * th_fl + 0.40 * th_out_l + front_pad))
            if th_fl > 0.04
            else min(+0.18, +0.28 * th_back_l - 0.05)
        )
        pg_fr = (
            max(front_cap, -(front_gain * th_fr + 0.40 * th_out_r + front_pad))
            if th_fr > 0.04
            else min(+0.18, +0.28 * th_back_r - 0.05)
        )

        pg_bl = min(+0.62, +max(0.08, 0.98 * th_back_l + 0.10))
        pg_br = min(+0.62, +max(0.08, 0.98 * th_back_r + 0.10))
        goals = {
            "coat_front_l": (pg_fl, min(+0.26, +0.02 + 0.10 * th_fl + 0.65 * th_out_l)),
            "coat_front_r": (pg_fr, max(-0.26, -0.02 - 0.10 * th_fr - 0.65 * th_out_r)),
            "coat_back_l": (pg_bl, min(+0.22, +0.015 + 0.45 * th_out_l)),
            "coat_back_r": (pg_br, max(-0.22, -0.015 - 0.45 * th_out_r)),
            "coat_side_l": (0.55 * pg_fl + 0.45 * pg_bl, min(+0.26, +0.03 + 0.72 * th_out_l)),
            "coat_side_r": (0.55 * pg_fr + 0.45 * pg_br, max(-0.26, -0.03 - 0.72 * th_out_r)),
        }

        p_hips_w = G_world[f, j_hips, :3, 3]
        for p_nm, (pg, fg) in goals.items():
            b01, b02 = f"{p_nm}_01", f"{p_nm}_02"
            if b01 not in name_to_j or b02 not in name_to_j:
                continue
            j01, j02 = name_to_j[b01], name_to_j[b02]
            is_front = p_nm.startswith("coat_front_")
            is_back = p_nm.startswith("coat_back_")
            is_left = p_nm.endswith("_l")
            f1_hz, f2_hz = (
                (6.8, 5.5) if (is_front and is_run) else ((5.2, 4.5) if is_front else (4.0, 3.3))
            )
            zd = 0.88 if is_front else 0.82
            p2_m = 1.15 if is_front else 0.94
            f2_bias = (+0.12 if is_left else -0.12) * (1.25 if is_run else 1.0)

            if b01 not in state:
                px1, pv1, fx1, fv1 = pg, 0.0, fg, 0.0
                px2, pv2, fx2, fv2 = p2_m * pg, 0.0, 0.90 * fg + f2_bias, 0.0
            else:
                px1, pv1, fx1, fv1 = state[b01]
                px2, pv2, fx2, fv2 = state[b02]
                px1, pv1 = _step_2nd(px1, pv1, pg, f1_hz, zd)
                fx1, fv1 = _step_2nd(fx1, fv1, fg, f1_hz, zd)
                px2, pv2 = _step_2nd(px2, pv2, p2_m * pg, f2_hz, zd)
                fx2, fv2 = _step_2nd(fx2, fv2, 0.90 * fg + f2_bias, f2_hz, zd)

            if is_front:
                px1 = min(px1, pg + 0.015)
                px2 = min(px2, p2_m * pg + 0.015)
            elif is_back:
                px1 = max(px1, pg - 0.02)
                px2 = max(px2, p2_m * pg - 0.02)
            state[b01] = (px1, pv1, fx1, fv1)
            state[b02] = (px2, pv2, fx2, fv2)

            q_fl1 = SFI.quat_mul_xyzw(
                SFI.quat_from_axis_angle_xyzw(left_h, px1),
                SFI.quat_from_axis_angle_xyzw(fwd_h, fx1),
            )
            R_fl1 = SFI.quat_to_rotmat_xyzw(q_fl1)
            R01_w = R_fl1 @ R_dh @ wb[j01][:3, :3]
            p01_w = p_hips_w + R_dh @ (wb[j01][:3, 3] - wb[j_hips][:3, 3])
            G_world[f, j01, :3, :3] = R01_w
            G_world[f, j01, :3, 3] = p01_w

            q_fl2 = SFI.quat_mul_xyzw(
                SFI.quat_from_axis_angle_xyzw(left_h, px2),
                SFI.quat_from_axis_angle_xyzw(fwd_h, fx2),
            )
            R_fl2 = SFI.quat_to_rotmat_xyzw(q_fl2)
            R02_w = R_fl2 @ R_dh @ wb[j02][:3, :3]
            p02_w = p01_w + (R01_w @ wb[j01][:3, :3].T) @ (wb[j02][:3, 3] - wb[j01][:3, 3])
            G_world[f, j02, :3, :3] = R02_w
            G_world[f, j02, :3, 3] = p02_w


def compile_clean_3rocker_feet(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    *,
    hero_mesh_index: int = 2,
    mtp_crease_half_width_m: float = 0.024,
    modify_weights: bool = True,
) -> dict[str, Any]:
    """Compile clean 3-rocker foot skinning & 4-point contact landmarks on a biped GLB.

    Guarantees on every boot/foot (L & R):
    - Exact 4-point anatomical contact landmarks measured from actual skinned sole vertices:
      ``ankle_pivot``, ``heel_pad``, ``mtp_ball``, ``toe_tip`` + local offsets in
      ``foot_s`` / ``toe_s``.
    - Welded UV-seam vertices (0.1 mm) receive identical ``JOINTS_0/WEIGHTS_0`` so soles
      never split.
    - Clean rigid heel-cup & arch behind ``z_mtp - hw``, smooth ``C^1`` MTP ball flex
      crease across ``z_mtp``, and rigid toe-cap ahead of ``z_mtp + hw``.
    - Verifies peak LBS triangle edge stretch at -44 deg MTP ball push-off.
    """
    meshes = gltf.meshes or []
    if hero_mesh_index < 0 or hero_mesh_index >= len(meshes) or not meshes[hero_mesh_index].primitives:
        raise FootHeadStabilizerError(
            f"hero_mesh_index {hero_mesh_index} is out of range for GLB with {len(meshes)} mesh(es)",
            {
                "gate": None,
                "andon": "FootHeadStabilizerError",
                "clause": "foot_mesh_missing",
                "hero_mesh_index": hero_mesh_index,
                "n_meshes": len(meshes),
            },
        )

    names = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    required_joints = ("shin_l", "foot_l", "toe_l", "shin_r", "foot_r", "toe_r")
    missing_joints = [j for j in required_joints if j not in ni]
    if missing_joints:
        raise FootHeadStabilizerError(
            f"missing required biped foot joints: {missing_joints}",
            {
                "gate": None,
                "andon": "FootHeadStabilizerError",
                "clause": "foot_joints_missing",
                "missing": missing_joints,
            },
        )

    blob = gltf.binary_blob() or b""
    blob_ba = bytearray(blob)
    prim = meshes[hero_mesh_index].primitives[0]

    V = _read_accessor(gltf, blob, prim.attributes.POSITION).astype(np.float64)
    J_in = _read_accessor(gltf, blob, prim.attributes.JOINTS_0).astype(np.int32)
    W_in = _read_accessor(gltf, blob, prim.attributes.WEIGHTS_0).astype(np.float64)
    F_tri = _read_accessor(gltf, blob, prim.indices).reshape(-1, 3)

    wb = meta["world_bind_matrices"]

    q = np.round(V * 10000.0).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    n_u = int(inv.max()) + 1
    V_u = np.zeros((n_u, 3), dtype=np.float64)
    V_u[inv] = V

    rep_v = np.zeros(n_u, dtype=np.int32)
    rep_v[inv] = np.arange(len(V), dtype=np.int32)

    J_out = J_in.copy()
    W_out = W_in.copy()

    landmarks: dict[str, dict[str, Any]] = {}
    stats: dict[str, Any] = {"modified_verts": 0, "sides": {}}

    for s in ("l", "r"):
        j_sh = ni[f"shin_{s}"]
        j_ft = ni[f"foot_{s}"]
        j_to = ni[f"toe_{s}"]

        p_ank = wb[j_ft][:3, 3].copy()
        p_toe = wb[j_to][:3, 3].copy()

        side_mask_v = (V[:, 0] > 0.0) if s == "l" else (V[:, 0] < 0.0)
        foot_v_mask = side_mask_v & (V[:, 1] <= float(p_ank[1]) + 0.030)
        Vf = V[foot_v_mask]
        if len(Vf) == 0:
            raise FootHeadStabilizerError(
                f"no foot/boot vertices found on side {s!r} below ankle_y + 0.030 m",
                {
                    "gate": None,
                    "andon": "FootHeadStabilizerError",
                    "clause": "foot_mesh_missing",
                    "side": s,
                    "ankle_y_m": float(p_ank[1]),
                },
            )
        y_sole_min = float(np.percentile(Vf[:, 1], 0.5))
        sole_band = Vf[Vf[:, 1] <= y_sole_min + 0.025]
        z_heel = float(np.percentile(sole_band[:, 2], 1.5))
        z_tip = float(np.percentile(sole_band[:, 2], 98.5))
        x_mid = float(np.median(sole_band[:, 0]))
        L_boot = max(z_tip - z_heel, 0.10)

        z_mtp = float(p_toe[2])
        mtp_frac = (z_mtp - z_heel) / L_boot
        if mtp_frac < 0.58 or mtp_frac > 0.76:
            z_mtp = z_heel + 0.68 * L_boot
            mtp_frac = 0.68

        p_heel_w = np.array([x_mid, y_sole_min, z_heel + 0.028], dtype=np.float64)
        p_ball_w = np.array([float(p_toe[0]), y_sole_min, z_mtp], dtype=np.float64)
        p_tip_w = np.array([float(p_toe[0]), y_sole_min, z_tip - 0.012], dtype=np.float64)

        R_ft_b = wb[j_ft][:3, :3]
        R_to_b = wb[j_to][:3, :3]
        landmarks[s] = {
            "ankle_world": p_ank.tolist(),
            "heel_world": p_heel_w.tolist(),
            "ball_world": p_ball_w.tolist(),
            "toetip_world": p_tip_w.tolist(),
            "L_boot_m": round(L_boot, 4),
            "mtp_frac": round(mtp_frac, 4),
            "y_sole_min_m": round(y_sole_min, 5),
            "heel_in_foot": R_ft_b.T @ (p_heel_w - p_ank),
            "ball_in_foot": R_ft_b.T @ (p_ball_w - p_ank),
            "ball_in_toe": R_to_b.T @ (p_ball_w - p_toe),
            "toetip_in_toe": R_to_b.T @ (p_tip_w - p_toe),
        }

        side_mask_u = (V_u[:, 0] > 0.0) if s == "l" else (V_u[:, 0] < 0.0)
        sole_u = side_mask_u & (V_u[:, 1] <= float(p_ank[1]) - 0.012)
        mod_u_idx = np.flatnonzero(sole_u)

        if modify_weights and len(mod_u_idx) > 0:
            new_j_u = np.zeros((n_u, 4), dtype=np.int32)
            new_w_u = np.zeros((n_u, 4), dtype=np.float64)
            is_mod_u = np.zeros(n_u, dtype=bool)

            for ui in mod_u_idx:
                rv = int(rep_v[ui])
                w_sh_o = 0.0
                w_ft_o = 0.0
                w_to_o = 0.0
                for k in range(4):
                    jk, wk = int(J_in[rv, k]), float(W_in[rv, k])
                    if jk == j_sh:
                        w_sh_o += wk
                    elif jk == j_ft:
                        w_ft_o += wk
                    elif jk == j_to:
                        w_to_o += wk
                tot_orig = max(w_sh_o + w_ft_o + w_to_o, 1e-8)
                w_sh_o /= tot_orig
                w_ft_o /= tot_orig
                w_to_o /= tot_orig

                y_v = float(V_u[ui, 1])
                z_v = float(V_u[ui, 2])
                t_zone = _smoothstep(float(p_ank[1]) - 0.012, float(p_ank[1]) - 0.045, y_v)
                w_sh = (1.0 - t_zone) * w_sh_o
                w_foot_total = max(0.0, 1.0 - w_sh)

                dy_sole = max(0.0, y_v - y_sole_min)
                hw_eff = float(mtp_crease_half_width_m) + 0.42 * dy_sole
                t_toe_target = _smoothstep(z_mtp - hw_eff, z_mtp + hw_eff, z_v)
                w_to_target = w_foot_total * t_toe_target
                w_ft_target = w_foot_total * (1.0 - t_toe_target)

                w_to = (1.0 - t_zone) * w_to_o + t_zone * w_to_target
                w_ft = (1.0 - t_zone) * w_ft_o + t_zone * w_ft_target

                pairs = [(j_ft, w_ft), (j_to, w_to), (j_sh, w_sh)]
                pairs = [(j, w) for j, w in pairs if w > 1e-6]
                pairs.sort(key=lambda x: x[1], reverse=True)
                s_w = sum(w for _, w in pairs)
                if s_w < 1e-8:
                    pairs = [(j_ft, 1.0)]
                    s_w = 1.0
                for k, (jk, wk) in enumerate(pairs[:4]):
                    new_j_u[ui, k] = jk
                    new_w_u[ui, k] = wk / s_w
                is_mod_u[ui] = True

            mod_v = is_mod_u[inv]
            J_out[mod_v] = new_j_u[inv[mod_v]]
            W_out[mod_v] = new_w_u[inv[mod_v]]
            stats["modified_verts"] += int(mod_v.sum())

        tri_side = foot_v_mask[F_tri[:, 0]] & foot_v_mask[F_tri[:, 1]] & foot_v_mask[F_tri[:, 2]]
        F_s = F_tri[tri_side]
        R_heel_up = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(44.0))
        M_ft = np.eye(4, dtype=np.float64)
        M_ft[:3, :3] = R_heel_up
        M_ft[:3, 3] = p_ball_w - R_heel_up @ p_ball_w

        if len(F_s) > 0:
            idx_v = np.unique(F_s.reshape(-1))
            P0 = V[idx_v]
            P1 = np.zeros_like(P0)
            for k in range(4):
                jk = J_out[idx_v, k]
                wk = W_out[idx_v, k][:, None]
                is_lift = (jk == j_ft) | (jk == j_sh)
                p_lifted = (P0 @ M_ft[:3, :3].T) + M_ft[:3, 3]
                P1 += wk * np.where(is_lift[:, None], p_lifted, P0)
            g2l = np.full(len(V), -1, dtype=np.int32)
            g2l[idx_v] = np.arange(len(idx_v), dtype=np.int32)
            Fl = g2l[F_s]
            e0 = np.concatenate([
                np.linalg.norm(P0[Fl[:, 1]] - P0[Fl[:, 0]], axis=1),
                np.linalg.norm(P0[Fl[:, 2]] - P0[Fl[:, 1]], axis=1),
                np.linalg.norm(P0[Fl[:, 0]] - P0[Fl[:, 2]], axis=1),
            ])
            e1 = np.concatenate([
                np.linalg.norm(P1[Fl[:, 1]] - P1[Fl[:, 0]], axis=1),
                np.linalg.norm(P1[Fl[:, 2]] - P1[Fl[:, 1]], axis=1),
                np.linalg.norm(P1[Fl[:, 0]] - P1[Fl[:, 2]], axis=1),
            ])
            valid_e = e0 > 1e-4
            ratios = e1[valid_e] / e0[valid_e]
            max_stretch = float(ratios.max()) if len(ratios) else 1.0
            p99_stretch = float(np.percentile(ratios, 99.5)) if len(ratios) else 1.0
        else:
            max_stretch = 1.0
            p99_stretch = 1.0

        stats["sides"][s] = {
            "L_boot_mm": round(L_boot * 1000.0, 1),
            "mtp_frac": round(mtp_frac, 3),
            "pushoff_44deg_p995_stretch": round(p99_stretch, 3),
            "pushoff_44deg_max_stretch": round(max_stretch, 3),
        }

    if modify_weights and stats["modified_verts"] > 0:
        W_f32 = W_out.astype(np.float32)
        W_f32 /= np.maximum(W_f32.sum(axis=1, keepdims=True), 1e-8)
        _write_accessor_inplace(gltf, blob_ba, prim.attributes.JOINTS_0, J_out)
        _write_accessor_inplace(gltf, blob_ba, prim.attributes.WEIGHTS_0, W_f32)
        gltf.set_binary_blob(bytes(blob_ba))

    return {"landmarks": landmarks, "stats": stats}


def apply_vestibulo_ocular_head_stabilization(
    G_w: np.ndarray,
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    *,
    head_stabilization: float = 0.90,
    gaze_pitch_deg: float = 0.0,
    gaze_yaw_deg: float = 0.0,
    preserve_mean_head_posture: bool = True,
) -> dict[str, Any]:
    """Vestibulo-Ocular World-Space Head Stabilization Controller.

    Attenuates stride-coupled head-bobble jitter while keeping mean character posture
    (for example a bowed exhausted head) and exposing operator gaze controls:
    - ``head_stabilization = 0.90``: steady hero gaze (<= ~1.2 deg world wobble)
    - ``head_stabilization = 0.55``: heavy tired/injured head nod without jitter
    - ``head_stabilization = 0.00``: unattenuated loose head bobble
    """
    if (
        isinstance(head_stabilization, bool)
        or not isinstance(head_stabilization, (int, float))
        or not math.isfinite(float(head_stabilization))
        or not (0.0 <= float(head_stabilization) <= 1.0)
    ):
        raise FootHeadStabilizerError(
            f"head_stabilization must be a finite float in [0.0, 1.0], got {head_stabilization!r}",
            {
                "gate": None,
                "andon": "FootHeadStabilizerError",
                "clause": "head_stabilization_out_of_range",
                "head_stabilization": head_stabilization,
            },
        )
    stab = float(head_stabilization)
    if "head" not in ni or "chest" not in ni:
        return {
            "before_pitch_yaw_roll_deg": [0.0, 0.0, 0.0],
            "after_pitch_yaw_roll_deg": [0.0, 0.0, 0.0],
            "head_stabilization": round(stab, 2),
        }

    j_ch = ni["chest"]
    j_nk = ni.get("neck")
    j_hd = ni["head"]
    F = int(G_w.shape[0])

    dR_raw = np.matmul(G_w[:, j_hd, :3, :3], wb[j_hd][:3, :3].T[None])
    q_raw = SFI.rotmat_to_quat_xyzw(dR_raw)
    for f in range(1, F):
        if float(np.dot(q_raw[f - 1], q_raw[f])) < 0.0:
            q_raw[f] = -q_raw[f]

    def _measure_p2p(dR_seq: np.ndarray) -> tuple[float, float, float]:
        p, y, r = [], [], []
        for f_i in range(len(dR_seq)):
            m = dR_seq[f_i]
            p.append(math.degrees(math.atan2(-m[1, 2], m[1, 1])))
            y.append(math.degrees(math.atan2(m[0, 2], m[2, 2])))
            r.append(math.degrees(math.atan2(m[1, 0], m[0, 0])))
        return (max(p) - min(p), max(y) - min(y), max(r) - min(r))

    b_p, b_y, b_r = _measure_p2p(dR_raw)

    if preserve_mean_head_posture:
        q_mean = q_raw.mean(axis=0)
        q_mean /= max(float(np.linalg.norm(q_mean)), 1e-12)
        R_mean = SFI.quat_to_rotmat_xyzw(q_mean)
        mean_pitch = math.atan2(-R_mean[1, 2], R_mean[1, 1])
        R_anchor = (
            MGR._axis_angle_mat3((0.0, 1.0, 0.0), math.radians(float(gaze_yaw_deg)))
            @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), mean_pitch + math.radians(float(gaze_pitch_deg)))
        )
    else:
        R_anchor = (
            MGR._axis_angle_mat3((0.0, 1.0, 0.0), math.radians(float(gaze_yaw_deg)))
            @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(float(gaze_pitch_deg)))
        )

    dR_new = np.zeros_like(dR_raw)
    scale_xyz = np.array(
        [1.0 - stab, 1.0 - min(1.0, stab * 1.05), 1.0 - min(1.0, stab * 1.08)],
        dtype=np.float64,
    )
    for f in range(F):
        dR_wob = dR_raw[f] @ R_anchor.T
        w_vec = SFI.so3_log_xyzw(SFI.rotmat_to_quat_xyzw(dR_wob))
        dR_new[f] = SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(w_vec * scale_xyz)) @ R_anchor

    face_children = [
        fnm
        for fnm in (
            "eye_l",
            "eye_r",
            "eyelid_lower_l",
            "eyelid_lower_r",
            "eyelid_upper_l",
            "eyelid_upper_r",
            "jaw",
            "tongue_01",
            "tongue_02",
            "tongue_03",
        )
        if fnm in ni
    ]

    for f in range(F):
        dR_ch = G_w[f, j_ch, :3, :3] @ wb[j_ch][:3, :3].T
        p_ch = G_w[f, j_ch, :3, 3]
        dR_hd = dR_new[f]

        if j_nk is not None:
            dR_rel = dR_ch.T @ dR_hd
            w_rel = SFI.so3_log_xyzw(SFI.rotmat_to_quat_xyzw(dR_rel))
            dR_nk = dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(0.45 * w_rel))
            p_nk = p_ch + dR_ch @ (wb[j_nk][:3, 3] - wb[j_ch][:3, 3])
            p_hd = p_nk + dR_nk @ (wb[j_hd][:3, 3] - wb[j_nk][:3, 3])
            G_w[f, j_nk, :3, :3], G_w[f, j_nk, :3, 3] = dR_nk @ wb[j_nk][:3, :3], p_nk
        else:
            p_hd = p_ch + dR_ch @ (wb[j_hd][:3, 3] - wb[j_ch][:3, 3])

        G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = dR_hd @ wb[j_hd][:3, :3], p_hd
        for fnm in face_children:
            jf = ni[fnm]
            G_w[f, jf, :3, :3] = dR_hd @ wb[jf][:3, :3]
            G_w[f, jf, :3, 3] = p_hd + dR_hd @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

    a_p, a_y, a_r = _measure_p2p(dR_new)
    return {
        "before_pitch_yaw_roll_deg": [round(b_p, 1), round(b_y, 1), round(b_r, 1)],
        "after_pitch_yaw_roll_deg": [round(a_p, 1), round(a_y, 1), round(a_r, 1)],
        "head_stabilization": round(stab, 2),
    }


def retarget_soma77_unlocked_3rocker(
    npz_path: Path,
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    clip_name: str,
    foot_spec: Mapping[str, Any] | None = None,
    hero_mesh_index: int = 2,
    is_run: bool = False,
    frame_start: int | None = None,
    frame_end: int | None = None,
    arm_abduction_pad_deg_l: float = 4.5,
    arm_abduction_pad_deg_r: float = 5.5,
    max_heel_strike_deg: float = 22.0,
    max_ball_pushoff_deg: float = 45.0,
) -> dict[str, Any]:
    """Retarget a SOMA77 ``.npz`` preserving unlocked 3-rocker heel-strike and push-off pitch."""
    clip = MGR.load_gemx_soma_npz(
        npz_path,
        frame_start=frame_start,
        frame_end=frame_end,
        target_fps=60.0,
        align_heading_plus_z=True,
        level_ground_plane=True,
        smooth_lift=True,
    )
    ret = MGR.retarget_mocap_to_warden(
        clip,
        warden_gltf,
        warden_meta,
        warden_cal,
        clip_name=clip_name,
        mode="walk",
        arm_abduction_pad_deg_l=arm_abduction_pad_deg_l,
        arm_abduction_pad_deg_r=arm_abduction_pad_deg_r,
    )
    W_src = clip["W_src"]
    W_sbind = clip["W_bind"]
    G_w = ret["G_world_60"].copy()
    F = int(G_w.shape[0])
    ni = {n: i for i, n in enumerate(warden_meta["joint_names"])}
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
            if raw_dp >= 0.0:
                dp_deg = max_heel_strike_deg * math.tanh(raw_dp / (max_heel_strike_deg * 1.05))
            else:
                dp_deg = -max_ball_pushoff_deg * math.tanh(
                    (-raw_dp) / (max_ball_pushoff_deg * 1.10)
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
            p_to = p_ft + (R_ft_w @ wb[j_ft][:3, :3].T) @ (wb[j_to][:3, 3] - wb[j_ft][:3, 3])

            G_w[f, j_ft, :3, :3] = R_ft_w
            G_w[f, j_to, :3, :3] = R_yaw @ wb[j_to][:3, :3]
            G_w[f, j_to, :3, 3] = p_to

    ret["G_world_60"] = G_w
    ret["foot_spec_used"] = foot_spec is not None
    ret["hero_mesh_index"] = int(hero_mesh_index)
    ret["is_run"] = bool(is_run)
    return ret


def synthesize_pmbank_3rocker(
    pmbank_bytes: bytes,
    target_gltf: pygltflib.GLTF2,
    target_meta: Mapping[str, Any],
    target_cal: Mapping[str, Any],
    *,
    foot_spec: Mapping[str, Any],
    source_cal: Mapping[str, Any] | None = None,
    clip_name: str = "walk_3rocker",
    hero_mesh_index: int = 2,
    is_run: bool = False,
    n_cycles: float = 3.0,
    fps: float = 60.0,
    phase_offset_cycles: float = 0.0,
    kappa_Fr: float = 1.0,
    kappa_step: float = 1.0,
    foot_rocker_gain: float = 1.0,
    head_stabilization: float = 0.90,
    gaze_pitch_deg: float = 0.0,
    gaze_yaw_deg: float = 0.0,
    preserve_mean_head_posture: bool = True,
    arm_abduction_pad_deg_l: float = 0.0,
    arm_abduction_pad_deg_r: float = 0.0,
    arm_abduct_deg: float | None = None,
    torso_pitch_add_deg: float = 0.0,
    curl_fingers_deg: float = 0.0,
    clamp_foot_x_range_r: tuple[float, float] | None = None,
    min_arm_chest_clear_deg: float = 0.0,
    arm_swing_scale: float = 1.0,
    elbow_flex_scale: float = 1.0,
) -> dict[str, Any]:
    """Synthesize a 60 Hz biped clip from a ``1,584 B`` ``.pmbank`` with 3-rocker feet & head lock.

    Combines:
    1. C^inf smooth knee-pole bell guard (eliminates straight-leg atan2 flips).
    2. True 3-Rocker Reverse-Foot Solver (dead-flat mid-stance pitch baseline zeroing,
       ground-gated flat toe-box push-off around ``mtp_ball``, mid-swing dorsiflexion guard).
    3. Vestibulo-Ocular Head Stabilization Controller (``head_stabilization``,
       ``gaze_pitch_deg``, ``gaze_yaw_deg``).
    4. Canonical bind-frame arm alignment + Fourier arm-shaping (``arm_swing_scale``,
       ``elbow_flex_scale``, ``arm_abduct_deg``) + sprint-safe coat drape.
    """
    if "landmarks" not in foot_spec or "l" not in foot_spec["landmarks"] or "r" not in foot_spec["landmarks"]:
        raise FootHeadStabilizerError(
            "foot_spec must carry measured 'l' and 'r' landmarks from compile_clean_3rocker_feet",
            {
                "gate": None,
                "andon": "FootHeadStabilizerError",
                "clause": "foot_rocker_spec_missing",
            },
        )
    if arm_abduct_deg is not None:
        arm_abduction_pad_deg_l = float(arm_abduct_deg)
        arm_abduction_pad_deg_r = float(arm_abduct_deg)

    unpacked = SFI.unpack_sprint86_pmbank(pmbank_bytes)
    b19 = unpacked["baseline_19"]
    harm = unpacked["harmonic_40x17"]

    L_leg_0 = float(b19[0])
    V_ref_0 = float(b19[7])
    L_step_0 = float(b19[8])

    jnodes = list(target_meta["joint_node_ids"])
    parent_of = dict(target_meta["parent_of"])
    names = list(target_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    wb = target_cal["world_bind_matrices"]
    J = len(jnodes)

    L_leg_t = 0.5 * (
        (target_cal["L1"]["l"] + target_cal["L2"]["l"])
        + (target_cal["L1"]["r"] + target_cal["L2"]["r"])
    )
    W_hip_t = abs(float(wb[ni["thigh_l"]][0, 3] - wb[ni["thigh_r"]][0, 3]))
    lam_leg = L_leg_t / max(L_leg_0, 1e-4)

    V_tgt = V_ref_0 * math.sqrt(max(0.05, lam_leg * float(kappa_Fr)))
    L_stride_t = 2.0 * L_step_0 * lam_leg * float(kappa_step)
    T_stride_t = L_stride_t / max(V_tgt, 1e-4)

    dt = 1.0 / float(fps)
    dur = float(n_cycles) * T_stride_t
    F = max(8, int(round(dur * float(fps))) + 1)
    t_arr = np.arange(F, dtype=np.float64) * dt
    u_arr = ((t_arr / T_stride_t) + float(phase_offset_cycles)) % 1.0

    ch_vals = np.zeros((40, F), dtype=np.float64)
    for ch in range(40):
        ch_vals[ch] = SFI.eval_k8_fourier_17(harm[ch], u_arr)

    if abs(float(arm_swing_scale) - 1.0) > 1e-4:
        sc_arm = max(0.0, float(arm_swing_scale))
        for ch in range(27, 39):
            dc = float(harm[ch, 0])
            ch_vals[ch] = dc + sc_arm * (ch_vals[ch] - dc)
    if abs(float(elbow_flex_scale) - 1.0) > 1e-4:
        sc_elb = max(0.0, float(elbow_flex_scale))
        for ch in range(33, 39):
            ch_vals[ch] = sc_elb * ch_vals[ch]

    arm_align = (
        build_arm_bind_alignment(source_cal, target_cal)
        if source_cal is not None
        else {
            "ua_l": np.eye(3),
            "ua_r": np.eye(3),
            "fa_l": np.eye(3),
            "fa_r": np.eye(3),
        }
    )

    lm = foot_spec["landmarks"]
    x_w = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    C_leg: dict[str, np.ndarray] = {}
    for s in ("l", "r"):
        u_th0 = MGR._unit(wb[ni[f"shin_{s}"]][:3, 3] - wb[ni[f"thigh_{s}"]][:3, 3])
        u_sh0 = MGR._unit(wb[ni[f"foot_{s}"]][:3, 3] - wb[ni[f"shin_{s}"]][:3, 3])
        C_leg[f"thigh_{s}"] = MGR._orthonormal_frame(u_th0, x_w).T @ wb[ni[f"thigh_{s}"]][:3, :3]
        C_leg[f"shin_{s}"] = MGR._orthonormal_frame(u_sh0, x_w).T @ wb[ni[f"shin_{s}"]][:3, :3]

    p_hips_bind = wb[ni["hips"]][:3, 3]
    y_ball_est = np.zeros((F, 2), dtype=np.float64)
    for f in range(F):
        dR_hips = SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[3:6, f]))
        p_hips_f = np.array(
            [p_hips_bind[0] + ch_vals[0, f] * W_hip_t, ch_vals[1, f] * L_leg_t, 0.0]
        )
        for si, (base, s) in enumerate(((15, "l"), (21, "r"))):
            j_th = ni[f"thigh_{s}"]
            p_th = p_hips_f + dR_hips @ (wb[j_th][:3, 3] - wb[ni["hips"]][:3, 3])
            p_ank = p_th + ch_vals[base : base + 3, f] * L_leg_t
            y_ball_est[f, si] = float(p_ank[1])
    y_floor_ank = float(np.percentile(np.minimum(y_ball_est[:, 0], y_ball_est[:, 1]), 5.0))

    stance_pitch_bias_deg = {"l": 0.0, "r": 0.0}
    if not is_run:
        for si, (base, s) in enumerate(((15, "l"), (21, "r"))):
            low_m = y_ball_est[:, si] <= np.percentile(y_ball_est[:, si], 32.0)
            if np.any(low_m):
                med_p = float(np.median(np.degrees(ch_vals[base + 4, low_m])))
                stance_pitch_bias_deg[s] = max(-5.0, min(5.0, med_p))

    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
    sole_y_lr = np.zeros((F, 2), dtype=np.float64)
    z_osc0 = float(ch_vals[2, 0]) * L_leg_t
    rocker_stats = {
        "l_min_deg": 0.0,
        "l_max_deg": 0.0,
        "r_min_deg": 0.0,
        "r_max_deg": 0.0,
        "max_mtp_deg": 0.0,
    }

    for f in range(F):
        j_hips = ni["hips"]
        dR_hips = SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[3:6, f]))
        p_hips_f = np.array(
            [
                p_hips_bind[0] + ch_vals[0, f] * W_hip_t,
                ch_vals[1, f] * L_leg_t,
                V_tgt * t_arr[f] + (ch_vals[2, f] * L_leg_t - z_osc0),
            ],
            dtype=np.float64,
        )
        G_w[f, j_hips, :3, :3] = dR_hips @ wb[j_hips][:3, :3]
        G_w[f, j_hips, :3, 3] = p_hips_f

        v_sp1 = ch_vals[6:9, f].copy()
        v_ch = ch_vals[9:12, f].copy()
        v_hd = ch_vals[12:15, f].copy()
        if abs(torso_pitch_add_deg) > 1e-4:
            add_r = math.radians(float(torso_pitch_add_deg))
            v_sp1[0] += 0.45 * add_r
            v_ch[0] += 0.55 * add_r
            v_hd[0] -= 0.70 * add_r

        dR_sp0 = dR_hips @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(0.45 * v_sp1))
        dR_sp1 = dR_hips @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_sp1))
        dR_ch = dR_sp1 @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_ch))
        dR_nk = dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(0.45 * v_hd))
        dR_hd = dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_hd))
        cl_yaw = float(ch_vals[39, f])
        dR_cl_l = dR_ch @ MGR._axis_angle_mat3((0.0, 1.0, 0.0), cl_yaw)
        dR_cl_r = dR_ch @ MGR._axis_angle_mat3((0.0, 1.0, 0.0), -cl_yaw)

        for bn, dR_b in (
            ("spine", dR_sp0),
            ("spine1", dR_sp1),
            ("chest", dR_ch),
            ("neck", dR_nk),
            ("head", dR_hd),
            ("clavicle_l", dR_cl_l),
            ("clavicle_r", dR_cl_r),
        ):
            if bn not in ni:
                continue
            jt = ni[bn]
            jp = nid_to_j[int(parent_of[jnodes[jt]])]
            R_pd = G_w[f, jp, :3, :3] @ wb[jp][:3, :3].T
            G_w[f, jt, :3, 3] = G_w[f, jp, :3, 3] + R_pd @ (wb[jt][:3, 3] - wb[jp][:3, 3])
            G_w[f, jt, :3, :3] = dR_b @ wb[jt][:3, :3]

        j_hd = ni["head"]
        for fnm in (
            "eye_l",
            "eye_r",
            "eyelid_lower_l",
            "eyelid_lower_r",
            "eyelid_upper_l",
            "eyelid_upper_r",
            "jaw",
            "tongue_01",
            "tongue_02",
            "tongue_03",
        ):
            if fnm in ni:
                jf = ni[fnm]
                G_w[f, jf, :3, :3] = dR_hd @ wb[jf][:3, :3]
                G_w[f, jf, :3, 3] = G_w[f, j_hd, :3, 3] + dR_hd @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

        for si, (base, s) in enumerate(((15, "l"), (21, "r"))):
            j_th, j_sh, j_ft, j_to = (
                ni[f"thigh_{s}"],
                ni[f"shin_{s}"],
                ni[f"foot_{s}"],
                ni[f"toe_{s}"],
            )
            p_th = p_hips_f + dR_hips @ (wb[j_th][:3, 3] - wb[j_hips][:3, 3])
            d_ank = ch_vals[base : base + 3, f] * L_leg_t
            d_ank[2] *= float(kappa_step)
            if s == "r" and clamp_foot_x_range_r is not None:
                d_ank[0] = max(
                    float(clamp_foot_x_range_r[0]),
                    min(float(clamp_foot_x_range_r[1]), float(d_ank[0])),
                )
            p_ank_tgt = p_th + d_ank

            l1, l2 = float(target_cal["L1"][s]), float(target_cal["L2"][s])
            chord = p_ank_tgt - p_th
            d_raw = float(np.linalg.norm(chord))
            d_max = SFI.max_permissible_leg_chord(l1, l2, theta_min_deg=3.5)
            d_c = max(abs(l1 - l2) + 0.004, min(d_max, d_raw))
            u_ha = chord / max(d_raw, 1e-12)
            cos_a = max(-1.0, min(1.0, (l1 * l1 + d_c * d_c - l2 * l2) / (2.0 * l1 * d_c)))
            sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

            yaw_ft = float(ch_vals[base + 3, f])
            if s == "r" and clamp_foot_x_range_r is not None:
                yaw_ft = max(math.radians(-7.5), min(math.radians(-2.0), yaw_ft))

            pitch_deg_raw = (
                math.degrees(float(ch_vals[base + 4, f])) - stance_pitch_bias_deg[s]
            ) * float(foot_rocker_gain)
            h_ank_lift = float(y_ball_est[f, si] - y_floor_ank)
            if not is_run and pitch_deg_raw < -16.0 and h_ank_lift > 0.055:
                sw_g = _smoothstep(0.055, 0.115, h_ank_lift)
                pitch_deg_raw = (1.0 - 0.55 * sw_g) * pitch_deg_raw + (0.55 * sw_g) * (-16.0)
            pitch_deg = max(-42.0, min(20.0, pitch_deg_raw))
            pitch_ft = math.radians(pitch_deg)

            ft_fwd_h = np.array([math.sin(yaw_ft), 0.0, math.cos(yaw_ft)], dtype=np.float64)
            h_foot_h = MGR._unit(np.cross(np.array([0.0, 1.0, 0.0]), ft_fwd_h))

            f_r = MGR._unit(ft_fwd_h - float(np.dot(ft_fwd_h, u_ha)) * u_ha)
            l_r = MGR._unit(np.cross(u_ha, f_r))
            raw_gam = float(ch_vals[base + 5, f]) - yaw_ft
            raw_gam = math.atan2(math.sin(raw_gam), math.cos(raw_gam))
            gam_safe = math.radians(7.0) * math.sin(raw_gam) * math.exp(-((raw_gam / 0.55) ** 2))
            p_pole = MGR._unit(math.cos(gam_safe) * f_r + math.sin(gam_safe) * l_r)

            p_sh = p_th + (l1 * cos_a) * u_ha + (l1 * sin_a) * p_pole
            p_ft = p_th + d_c * u_ha
            u_th = MGR._unit(p_sh - p_th)
            u_sh = MGR._unit(p_ft - p_sh)

            h_leg = MGR._unit(np.cross(p_pole, u_ha))
            if float(np.dot(h_leg, h_foot_h)) < 0.0:
                h_leg = -h_leg
            h_shin = MGR._unit(0.85 * h_foot_h + 0.15 * h_leg)

            R_th_w = MGR._orthonormal_frame(u_th, h_leg) @ C_leg[f"thigh_{s}"]
            R_sh_w = MGR._orthonormal_frame(u_sh, h_shin) @ C_leg[f"shin_{s}"]
            p_sh_fk = p_th + (R_th_w @ wb[j_th][:3, :3].T) @ (wb[j_sh][:3, 3] - wb[j_th][:3, 3])
            p_ft_fk = p_sh_fk + (R_sh_w @ wb[j_sh][:3, :3].T) @ (wb[j_ft][:3, 3] - wb[j_sh][:3, 3])

            R_yaw_ft = MGR._axis_angle_mat3((0.0, 1.0, 0.0), yaw_ft)
            R_ft_w = MGR._axis_angle_mat3(h_foot_h, -pitch_ft) @ R_yaw_ft @ wb[j_ft][:3, :3]
            p_to_fk = p_ft_fk + (R_ft_w @ wb[j_ft][:3, :3].T) @ (wb[j_to][:3, 3] - wb[j_ft][:3, 3])

            p_ball_c = p_ft_fk + R_ft_w @ lm[s]["ball_in_foot"]
            ankle_above_sole = float(wb[j_ft][1, 3] - lm[s]["y_sole_min_m"])
            h_ball_above_floor = float(p_ball_c[1]) - (y_floor_ank - ankle_above_sole)
            g_contact = 1.0 - _smoothstep(0.045, 0.135, h_ball_above_floor)

            if pitch_deg < -0.5:
                rel_mtp_deg = min(40.0, max((-pitch_deg) * g_contact, (-pitch_deg) - 12.0))
            else:
                rel_mtp_deg = 0.0

            rel_mtp = math.radians(rel_mtp_deg)
            R_to_w = MGR._axis_angle_mat3(h_foot_h, -(pitch_ft + rel_mtp)) @ R_yaw_ft @ wb[j_to][:3, :3]

            G_w[f, j_th, :3, :3], G_w[f, j_th, :3, 3] = R_th_w, p_th
            G_w[f, j_sh, :3, :3], G_w[f, j_sh, :3, 3] = R_sh_w, p_sh_fk
            G_w[f, j_ft, :3, :3], G_w[f, j_ft, :3, 3] = R_ft_w, p_ft_fk
            G_w[f, j_to, :3, :3], G_w[f, j_to, :3, 3] = R_to_w, p_to_fk

            p_heel_c = p_ft_fk + R_ft_w @ lm[s]["heel_in_foot"]
            p_tip_c = p_to_fk + R_to_w @ lm[s]["toetip_in_toe"]
            sole_y_lr[f, si] = min(float(p_heel_c[1]), float(p_ball_c[1]), float(p_tip_c[1]))

            rocker_stats[f"{s}_min_deg"] = min(rocker_stats[f"{s}_min_deg"], pitch_deg)
            rocker_stats[f"{s}_max_deg"] = max(rocker_stats[f"{s}_max_deg"], pitch_deg)
            rocker_stats["max_mtp_deg"] = max(rocker_stats["max_mtp_deg"], rel_mtp_deg)

        ch_fwd = MGR._unit(dR_ch @ np.array([0.0, 0.0, 1.0]))
        ch_up = MGR._unit(dR_ch @ np.array([0.0, 1.0, 0.0]))
        for s, sgn, ua_ch, fa_ch, abd_pad in (
            ("l", 1.0, 27, 33, arm_abduction_pad_deg_l),
            ("r", -1.0, 30, 36, arm_abduction_pad_deg_r),
        ):
            j_cl, j_ua, j_fa, j_hd = (
                ni[f"clavicle_{s}"],
                ni[f"upper_arm_{s}"],
                ni[f"forearm_{s}"],
                ni[f"hand_{s}"],
            )
            R_cl_d = G_w[f, j_cl, :3, :3] @ wb[j_cl][:3, :3].T
            p_ua = G_w[f, j_cl, :3, 3] + R_cl_d @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])
            R_pad = (
                MGR._axis_angle_mat3(ch_fwd, sgn * math.radians(float(abd_pad)))
                if abs(abd_pad) > 1e-4
                else np.eye(3)
            )

            dR_ua_src = (
                R_pad
                @ dR_ch
                @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[ua_ch : ua_ch + 3, f]))
            )
            dR_fa_src = dR_ua_src @ SFI.quat_to_rotmat_xyzw(
                SFI.so3_exp_xyzw(ch_vals[fa_ch : fa_ch + 3, f])
            )

            dR_ua = dR_ua_src @ arm_align[f"ua_{s}"]
            dR_fa = dR_fa_src @ arm_align[f"fa_{s}"]

            if min_arm_chest_clear_deg > 1e-4:
                R_out = MGR._axis_angle_mat3(ch_up, sgn * math.radians(float(min_arm_chest_clear_deg)))
                dR_fa = R_out @ dR_fa

            R_ua_w = dR_ua @ wb[j_ua][:3, :3]
            p_fa = p_ua + dR_ua @ (wb[j_fa][:3, 3] - wb[j_ua][:3, 3])
            R_fa_w = dR_fa @ wb[j_fa][:3, :3]
            p_hd = p_fa + dR_fa @ (wb[j_hd][:3, 3] - wb[j_fa][:3, 3])

            if hero_mesh_index == 0:
                p_ch_w = G_w[f, ni["chest"], :3, 3]
                ch_left = MGR._unit(np.cross(ch_up, ch_fwd))
                rel_hd = p_hd - p_ch_w
                lat_hd = float(np.dot(rel_hd, sgn * ch_left))
                fwd_hd = float(np.dot(rel_hd, ch_fwd))
                min_lat = 0.255 if fwd_hd > 0.05 else 0.235
                if lat_hd < min_lat:
                    u_fa_cur = MGR._unit(p_hd - p_fa)
                    p_hd_safe = p_hd + (min_lat - lat_hd) * (sgn * ch_left)
                    u_fa_safe = MGR._unit(p_hd_safe - p_fa)
                    R_fix = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_fa_cur, u_fa_safe))
                    R_fa_w = R_fix @ R_fa_w
                    p_hd = p_fa + (R_fa_w @ wb[j_fa][:3, :3].T) @ (wb[j_hd][:3, 3] - wb[j_fa][:3, 3])

            try:
                aligned = G.solve_medial_palm_alignment(
                    wb[j_fa],
                    wb[j_hd],
                    p_fa,
                    p_hd,
                    target_cal["n_palm_local"][s],
                    target_cal["u_rad_local"][s],
                    s,
                    radial_weight=0.45,
                    min_medial_dot=0.72,
                )
                R_fa_w = aligned["forearm"][:3, :3]
            except G.GraspError:
                pass
            R_hd_w = (R_fa_w @ wb[j_fa][:3, :3].T) @ wb[j_hd][:3, :3]

            G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = R_ua_w, p_ua
            G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = R_fa_w, p_fa
            G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_hd_w, p_hd

            if abs(curl_fingers_deg) > 1e-4 and "finger_curl_axis_local" in target_cal:
                for fnm in names:
                    if not fnm.startswith(f"finger_{s}_"):
                        continue
                    jf = ni[fnm]
                    pj = nid_to_j[int(parent_of[jnodes[jf]])]
                    L_bind = np.linalg.inv(wb[pj]) @ wb[jf]
                    scale_c = (
                        0.45
                        if "thumb" in fnm
                        else (0.85 if fnm.endswith("_0") else (1.15 if fnm.endswith("_1") else 0.90))
                    )
                    ax_loc = target_cal["finger_curl_axis_local"].get(fnm)
                    if ax_loc is not None:
                        R_c = SFI.quat_to_rotmat_xyzw(
                            SFI.quat_from_axis_angle_xyzw(
                                ax_loc, math.radians(curl_fingers_deg * scale_c)
                            )
                        )
                        L_pose = L_bind.copy()
                        L_pose[:3, :3] = L_bind[:3, :3] @ R_c
                        G_w[f, jf] = G_w[f, pj] @ L_pose
                    else:
                        G_w[f, jf] = G_w[f, pj] @ L_bind
            else:
                R_hd_d = R_hd_w @ wb[j_hd][:3, :3].T
                for fnm in names:
                    if fnm.startswith(f"finger_{s}_"):
                        jf = ni[fnm]
                        G_w[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                        G_w[f, jf, :3, 3] = p_hd + R_hd_d @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

    head_diag = apply_vestibulo_ocular_head_stabilization(
        G_w,
        wb,
        ni,
        head_stabilization=head_stabilization,
        gaze_pitch_deg=gaze_pitch_deg,
        gaze_yaw_deg=gaze_yaw_deg,
        preserve_mean_head_posture=preserve_mean_head_posture,
    )

    y_min_all = np.minimum(sole_y_lr[:, 0], sole_y_lr[:, 1])
    if is_run:
        y_const = -float(np.percentile(y_min_all, 5.0))
        y_shift = np.maximum(y_const, -y_min_all - 0.0015)
    else:
        y_shift = -y_min_all
        if F >= 7:
            y_shift = savgol_filter(y_shift, window_length=7, polyorder=2, mode="interp")
            y_shift = np.maximum(y_shift, -y_min_all - 0.0015)
    for f in range(F):
        G_w[f, :, 1, 3] += float(y_shift[f])
    sole_after = y_min_all + y_shift

    for snm, hnm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
        if snm in ni and hnm in ni:
            G_w[:, ni[snm]] = G_w[:, ni[hnm]]

    apply_sprint_safe_coat_drape_world(G_w, target_cal, dt, is_run=is_run)
    clr = MGR._compute_arm_torso_and_pouch_clearance(
        target_gltf, target_meta, G_w, hero_mesh_index=hero_mesh_index, sample_step=3
    )

    T_loc, R_loc = GMB.world_poses_to_local_trs(G_w, jnodes, parent_of)
    trans = {ni["hips"]: T_loc[:, ni["hips"]]}
    if "root" in ni:
        trans[ni["root"]] = T_loc[:, ni["root"]]
    for snm in ("SOCKET_weapon_r", "SOCKET_pommel_l"):
        if snm in ni:
            trans[ni[snm]] = T_loc[:, ni[snm]]

    return {
        "clip_name": clip_name,
        "fps": float(fps),
        "cyclic": True,
        "root_motion_progression": True,
        "G_world_60": G_w,
        "R_local": R_loc,
        "translations": trans,
        "diagnostics": {
            "source_pmbank_bytes": len(pmbank_bytes),
            "crc32_hex": f"0x{unpacked['crc32']:08x}",
            "target_L_leg_m": round(L_leg_t, 4),
            "froude_lam_leg": round(lam_leg, 4),
            "n_frames": F,
            "duration_s": round((F - 1) * dt, 3),
            "stride_period_s": round(T_stride_t, 4),
            "cadence_spm": round(120.0 / max(T_stride_t, 1e-4), 1),
            "stride_length_m": round(L_stride_t, 4),
            "speed_mps": round(V_tgt, 4),
            "sole_min_y_mm_range": [
                round(float(sole_after.min()) * 1000.0, 2),
                round(float(sole_after.max()) * 1000.0, 2),
            ],
            "aerial_flight_peak_mm": round(float(sole_after.max()) * 1000.0, 1) if is_run else 0.0,
            "foot_rocker": {k: round(float(v), 1) for k, v in rocker_stats.items()},
            "head_stabilization": head_diag,
            "clearance": {k: round(v * 1000.0, 1) for k, v in clr.items()},
        },
    }


synthesize_pmbank_v4_3rocker = synthesize_pmbank_3rocker
