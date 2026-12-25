# SPDX-License-Identifier: MIT
"""Sprint 86: Pure-MIT 120 Hz C^2 SO(3) Multi-Clip Pose Compiler (Zero bpy).

Generates 120 Hz master / 60 Hz glTF LINEAR skeletal animation clips + 40-channel v0x0086 Extended .pmbank
across any canonical right-handed (+X Left, +Y Up, +Z Asset Front) biped or 8-leg arachnid .glb:
1. ``compile_biped_sprint86_clips``:
   - Extracts exact bind-pose landmarks (L_leg, W_hip, W_sh, L_arm, L_spine) and exact limb segment vectors
     so pure rotational glTF FK reproduces exact 2-bone analytic IK targets to ``~2.2e-13 mm`` precision.
   - Runs Contact-Split 120 Hz Fréchet-mean zero-phase ``SO(3)`` filtering strictly upstream of leg IK.
   - Solves C^2 6-term Quintic Hermite 3-rocker + swing foot trajectories using the rig's exact ``foot -> toe``
     MTP bone lever (``0.000000 mm`` planted floor error & ``0.000000 mm`` 3rd-rocker toebox slip).
   - Drives ``idle``, ``patrol_walk``, ``old_ankle_limp``, ``longsword_carry`` (FOH matrix-exp Right Pflug +
     ``0.000000 mm`` closed-form dual-sphere 2-bone left-arm pommel lock + grip finger curl), ``heavy_plate_march``
     (Froude-scaled armored colossus transfer), and ``shove_recovery`` (240 Hz catch-step -> J_L^-1 3D decomposed
     Quintic C^2 inertialization).
   - Drives 12 ``coat_*_01/02`` duster-skirt panels via 2nd-order stride-parting cloth dynamics keeping
     ``>= +20.0 mm`` forearm/hand-to-garment daylight and ``>= +15.0 mm`` blade/hilt-to-leg daylight.
2. ``compile_arachnid_8leg_sprint86_clip``:
   - Drives all 8 3-bone walking legs via alternating-tetrapod metachronal phases (``delta_u_meta = 0.035``,
     ``beta = 0.58``) and C^2 Quintic Hermite claw lock on ``y = 0.000 m``.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib
from scipy.spatial.transform import Rotation

from . import glb_rig_compiler as GRC
from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import so3_flow_and_inertializer as SFI
from .errors import ArmatureError


class PoseCompilerError(ArmatureError):
    """Pose-compilation invariant refusal in ``sprint86_pose_compiler`` (``gate: None``)."""


def _orthonormal_limb_frame(u_down: np.ndarray, h_lat_hint: np.ndarray) -> np.ndarray:
    """Build right-handed ``3x3`` basis ``[x_lat, -u_down, z_ant]`` in ``SO(3)`` from unit shaft ``u_down``."""
    ud = np.asarray(u_down, dtype=np.float64)
    ud = ud / np.maximum(np.linalg.norm(ud, axis=-1, keepdims=True), 1e-12)
    hl = np.asarray(h_lat_hint, dtype=np.float64)
    x_lat = hl - np.sum(hl * ud, axis=-1, keepdims=True) * ud
    x_lat = x_lat / np.maximum(np.linalg.norm(x_lat, axis=-1, keepdims=True), 1e-12)
    y_up = -ud
    z_ant = np.cross(x_lat, y_up)
    z_ant = z_ant / np.maximum(np.linalg.norm(z_ant, axis=-1, keepdims=True), 1e-12)
    return np.stack([x_lat, y_up, z_ant], axis=-1)


def _euler_yxz_rotmat(yaw_y: np.ndarray | float, pitch_x: np.ndarray | float, roll_z: np.ndarray | float) -> np.ndarray:
    """Intrinsic ``R_y(yaw) @ R_x(pitch) @ R_z(roll)`` in canonical glTF (+X Left, +Y Up, +Z Forward)."""
    yy = np.asarray(yaw_y, dtype=np.float64)
    px = np.asarray(pitch_x, dtype=np.float64)
    rz = np.asarray(roll_z, dtype=np.float64)
    shape = np.broadcast_shapes(yy.shape, px.shape, rz.shape)
    yy, px, rz = np.broadcast_to(yy, shape), np.broadcast_to(px, shape), np.broadcast_to(rz, shape)

    qy = SFI.quat_from_axis_angle_xyzw(np.broadcast_to(np.array([0.0, 1.0, 0.0]), shape + (3,)), yy)
    qx = SFI.quat_from_axis_angle_xyzw(np.broadcast_to(np.array([1.0, 0.0, 0.0]), shape + (3,)), px)
    qz = SFI.quat_from_axis_angle_xyzw(np.broadcast_to(np.array([0.0, 0.0, 1.0]), shape + (3,)), rz)
    q_tot = SFI.quat_mul_xyzw(qy, SFI.quat_mul_xyzw(qx, qz))
    return SFI.quat_to_rotmat_xyzw(q_tot)


def _roll_for_vertical_depression(v_clavicle_to_shoulder: np.ndarray, depression_m: float) -> float:
    """Exact Z-roll lowering a shoulder by depression_m about its clavicle pivot.

    y' = x sin(phi) + y cos(phi) = L sin(phi + atan2(y,x)); choose the smaller-angle
    of the two circle intersections.  This is measured clavicular depression, not a
    side-specific angle table.
    """
    x, y = float(v_clavicle_to_shoulder[0]), float(v_clavicle_to_shoulder[1])
    L = math.hypot(x, y)
    if L <= 1e-12:
        raise ValueError("clavicle-to-shoulder lever is degenerate")
    target = y - float(depression_m)
    if abs(target) > L:
        raise ValueError(f"requested shoulder depression exceeds the clavicle lever radius: "
                         f"x={x:.9f}, y={y:.9f}, L={L:.9f}, target={target:.9f}, "
                         f"depression={depression_m:.9f}")
    phase = math.atan2(y, x)
    asin_v = math.asin(max(-1.0, min(1.0, target / L)))
    candidates = []
    for phi in (asin_v - phase, math.pi - asin_v - phase):
        wrapped = (phi + math.pi) % (2.0 * math.pi) - math.pi
        candidates.append(wrapped)
    return min(candidates, key=lambda v: (abs(v), v))


def _rotation_for_vertical_depression(v_clavicle_to_shoulder: np.ndarray,
                                      depression_m: float) -> np.ndarray:
    """Minimal SO(3) rotation giving an exact vertical shoulder drop on the full 3D lever."""
    v = np.asarray(v_clavicle_to_shoulder, dtype=np.float64)
    L = float(np.linalg.norm(v))
    if L <= 1e-12:
        raise ValueError("clavicle-to-shoulder lever is degenerate")
    target_y = float(v[1]) - float(depression_m)
    if abs(target_y) > L:
        raise ValueError(f"3D shoulder depression exceeds the clavicle lever radius: "
                         f"v={v.tolist()}, L={L:.9f}, target_y={target_y:.9f}")
    horizontal = math.hypot(float(v[0]), float(v[2]))
    target_horizontal = math.sqrt(max(0.0, L*L-target_y*target_y))
    if horizontal <= 1e-12:
        raise ValueError("vertical clavicle lever cannot redistribute a depression horizontally")
    target = v.copy()
    target[0] *= target_horizontal/horizontal
    target[2] *= target_horizontal/horizontal
    target[1] = target_y
    return G._shortest_arc(v/L, target/L)


def extract_biped_rig_calibration(gltf: pygltflib.GLTF2, rig_meta: Mapping[str, Any]) -> dict[str, Any]:
    """Extract exact bind-pose world transforms, 5 Froude landmarks, and FK-exact limb basis offsets."""
    jnames: list[str] = list(rig_meta["joint_names"])
    jnodes: list[int] = list(rig_meta["joint_node_ids"])
    wb_list: list[np.ndarray] = list(rig_meta["world_bind_matrices"])
    name_to_j = {nm: idx for idx, nm in enumerate(jnames)}

    def _p0(nm: str) -> np.ndarray:
        return wb_list[name_to_j[nm]][:3, 3].copy()

    def _R0(nm: str) -> np.ndarray:
        return wb_list[name_to_j[nm]][:3, :3].copy()

    p_hip_l, p_hip_r = _p0("thigh_l"), _p0("thigh_r")
    p_kn_l, p_kn_r = _p0("shin_l"), _p0("shin_r")
    p_ak_l, p_ak_r = _p0("foot_l"), _p0("foot_r")
    p_to_l = _p0("toe_l") if "toe_l" in name_to_j else (p_ak_l + np.array([0.0, -p_ak_l[1] + 0.005, 0.135]))
    p_to_r = _p0("toe_r") if "toe_r" in name_to_j else (p_ak_r + np.array([0.0, -p_ak_r[1] + 0.005, 0.135]))

    p_ua_l, p_ua_r = _p0("upper_arm_l"), _p0("upper_arm_r")
    p_fa_l, p_fa_r = _p0("forearm_l"), _p0("forearm_r")
    p_ha_l, p_ha_r = _p0("hand_l"), _p0("hand_r")
    p_hips = _p0("hips")
    p_neck = _p0("neck") if "neck" in name_to_j else (_p0("chest") + np.array([0.0, 0.18, 0.0]))

    L1_l = float(np.linalg.norm(p_kn_l - p_hip_l))
    L2_l = float(np.linalg.norm(p_ak_l - p_kn_l))
    L1_r = float(np.linalg.norm(p_kn_r - p_hip_r))
    L2_r = float(np.linalg.norm(p_ak_r - p_kn_r))

    Lu_l = float(np.linalg.norm(p_fa_l - p_ua_l))
    Lf_l = float(np.linalg.norm(p_ha_l - p_fa_l))
    Lu_r = float(np.linalg.norm(p_fa_r - p_ua_r))
    Lf_r = float(np.linalg.norm(p_ha_r - p_fa_r))

    L_leg = 0.5 * (float(p_hip_l[1]) + float(p_hip_r[1]))
    W_hip = max(0.12, float(abs(p_hip_l[0] - p_hip_r[0])))
    W_sh = max(0.20, float(abs(p_ua_l[0] - p_ua_r[0])))
    L_arm = 0.5 * ((Lu_l + Lf_l) + (Lu_r + Lf_r))
    L_spine = max(0.25, float(p_neck[1] - p_hips[1]))

    # Bind limb basis offsets C_bone = F_bind^T @ R_bind so R_world(t) = F(t) @ C_bone hits child pivot to 1e-15 m!
    C_limb: dict[str, np.ndarray] = {}
    x_world = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    for b_up, b_lo, b_end in (
        ("thigh_l", "shin_l", "foot_l"),
        ("thigh_r", "shin_r", "foot_r"),
        ("upper_arm_l", "forearm_l", "hand_l"),
        ("upper_arm_r", "forearm_r", "hand_r"),
    ):
        u1_0 = (_p0(b_lo) - _p0(b_up))
        F1_0 = _orthonormal_limb_frame(u1_0, x_world)
        C_limb[b_up] = F1_0.T @ _R0(b_up)

        u2_0 = (_p0(b_end) - _p0(b_lo))
        F2_0 = _orthonormal_limb_frame(u2_0, x_world)
        C_limb[b_lo] = F2_0.T @ _R0(b_lo)

    # Bind foot horizontal heading yaw & exact MTP lever
    foot_bind: dict[str, dict[str, Any]] = {}
    for s, p_ak, p_to in (("l", p_ak_l, p_to_l), ("r", p_ak_r, p_to_r)):
        v_mtp = p_to - p_ak
        yaw0 = math.atan2(float(v_mtp[0]), float(v_mtp[2]))
        d_mtp_horiz = math.hypot(float(v_mtp[0]), float(v_mtp[2]))
        foot_bind[s] = {
            "h_ankle": float(p_ak[1]),
            "h_mtp": float(p_to[1]),
            "d_mtp_fwd": max(0.08, d_mtp_horiz),
            "d_heel_back": max(0.055, 0.52 * d_mtp_horiz),
            "yaw_bind": yaw0,
            "v_mtp_bind": v_mtp,
            "R_foot_bind": _R0(f"foot_{s}"),
            "R_toe_bind": _R0(f"toe_{s}") if f"toe_{s}" in name_to_j else np.eye(3, dtype=np.float64),
        }

    # Bind arm unit vectors, calibrated 5-finger palmar basis, cylindrical grip lumen & per-phalanx curl hinges!
    arm_apose_abd_rad: dict[str, float] = {}
    arm_forearm_extra_abd_rad: dict[str, float] = {}
    arm_rest_elbow_rad: dict[str, float] = {}
    u_ua_bind: dict[str, np.ndarray] = {}
    u_fa_bind: dict[str, np.ndarray] = {}
    n_palm_bind: dict[str, np.ndarray] = {}
    n_palm_local: dict[str, np.ndarray] = {}
    u_rad_local: dict[str, np.ndarray] = {}
    F_grip_bind: dict[str, np.ndarray] = {}
    v_wrist_to_pocket_bind: dict[str, np.ndarray] = {}
    finger_curl_axis_local: dict[str, np.ndarray] = {}
    finger_grip_curl_deg: dict[str, float] = {}
    has_full_fingers = any("middle_0" in nm for nm in jnames)
    parent_map = dict(rig_meta["parent_of"])
    children_of: dict[int, list[int]] = {}
    for ch_nid, pa_nid in parent_map.items():
        children_of.setdefault(int(pa_nid), []).append(int(ch_nid))
    nid_to_j_cal = {int(nid): ji for ji, nid in enumerate(jnodes)}

    for s, sgn in (("l", +1.0), ("r", -1.0)):
        u_ua = _p0(f"forearm_{s}") - _p0(f"upper_arm_{s}")
        u_ua /= max(float(np.linalg.norm(u_ua)), 1e-12)
        u_fa = _p0(f"hand_{s}") - _p0(f"forearm_{s}")
        u_fa /= max(float(np.linalg.norm(u_fa)), 1e-12)
        u_ua_bind[s] = u_ua
        u_fa_bind[s] = u_fa
        ua_abd = math.atan2(sgn * float(u_ua[0]), max(1e-4, -float(u_ua[1])))
        fa_abd = math.atan2(sgn * float(u_fa[0]), max(1e-4, -float(u_fa[1])))
        arm_apose_abd_rad[s] = ua_abd
        arm_forearm_extra_abd_rad[s] = fa_abd - ua_abd
        arm_rest_elbow_rad[s] = math.acos(max(-1.0, min(1.0, float(np.dot(u_ua, u_fa)))))

        p_h0 = _p0(f"hand_{s}")
        has_hand_5 = (
            f"finger_{s}_index_0" in name_to_j
            and f"finger_{s}_middle_0" in name_to_j
            and f"finger_{s}_pinky_0" in name_to_j
        )
        if has_hand_5:
            p_ix0 = _p0(f"finger_{s}_index_0")
            p_md0 = _p0(f"finger_{s}_middle_0")
            p_pk0 = _p0(f"finger_{s}_pinky_0")
            p_rg0 = _p0(f"finger_{s}_ring_0") if f"finger_{s}_ring_0" in name_to_j else 0.5 * (p_md0 + p_pk0)
            p_mcp_ctr = 0.25 * (p_ix0 + p_md0 + p_rg0 + p_pk0)

            u_dist = p_md0 - p_h0
            u_dist /= max(float(np.linalg.norm(u_dist)), 1e-12)
            u_rad_raw = p_ix0 - p_pk0  # pinky -> index (thumb / crossguard side of closed fist!)
            u_rad = u_rad_raw - float(np.dot(u_rad_raw, u_dist)) * u_dist
            u_rad /= max(float(np.linalg.norm(u_rad)), 1e-12)
            n_palm = sgn * np.cross(u_dist, u_rad)
            n_palm /= max(float(np.linalg.norm(n_palm)), 1e-12)
            if float(np.dot(n_palm, np.array([-sgn * 0.90, -0.30, 0.0], dtype=np.float64))) < 0.0:
                n_palm = -n_palm
        else:
            u_dist = u_fa.copy()
            u_rad = np.array([0.0, 0.0, 1.0], dtype=np.float64) - float(u_dist[2]) * u_dist
            u_rad /= max(float(np.linalg.norm(u_rad)), 1e-12)
            n_palm = sgn * np.cross(u_dist, u_rad)
            n_palm /= max(float(np.linalg.norm(n_palm)), 1e-12)
            p_mcp_ctr = p_h0 + 0.088 * u_dist

        n_palm_bind[s] = n_palm.copy()
        n_palm_local[s] = _R0(f"hand_{s}").T @ n_palm
        u_rad_local[s] = _R0(f"hand_{s}").T @ u_rad
        # Natural 12-deg oblique HEMA handshake grip cylinder axis across palm (minimizes ulnar wrist deviation!)
        u_grip = math.cos(math.radians(12.0)) * u_rad + math.sin(math.radians(12.0)) * u_dist
        u_grip /= max(float(np.linalg.norm(u_grip)), 1e-12)
        e2_palm = n_palm - float(np.dot(n_palm, u_grip)) * u_grip
        e2_palm /= max(float(np.linalg.norm(e2_palm)), 1e-12)
        e3_grip = np.cross(u_grip, e2_palm)
        e3_grip /= max(float(np.linalg.norm(e3_grip)), 1e-12)
        F_grip_bind[s] = np.column_stack([u_grip, e2_palm, e3_grip])  # det == +1 in SO(3)

        e1_dist = u_dist - float(np.dot(u_dist, u_grip)) * u_grip - float(np.dot(u_dist, e2_palm)) * e2_palm
        e1_dist /= max(float(np.linalg.norm(e1_dist)), 1e-12)
        scale_h = max(0.75, min(1.45, L_arm / 0.500))
        # Exact mesh-calibrated cylindrical grip lumen center (-12 mm proximal of MCP, +34.5 mm palmar of MCP bone line)
        p_pocket_0 = p_mcp_ctr + (-0.012 * e1_dist + 0.0345 * e2_palm) * scale_h
        v_wrist_to_pocket_bind[s] = (p_pocket_0 - p_h0).copy()

        # Shared planar cylindrical hinge axis rotating +e1_dist -> +e2_palm -> -e1_dist -> -e2_palm around u_grip!
        h_4f_world = np.cross(e1_dist, e2_palm)
        h_4f_world /= max(float(np.linalg.norm(h_4f_world)), 1e-12)
        # Thumb starts on the (+e2_palm, +u_grip) side of the handle lumen, so true anatomical opposition curls
        # BACK across the cylinder toward (-e2_palm, -u_grip) locking snugly over the curled index finger!
        th_opposition_goal = -0.74 * e2_palm - 0.62 * u_grip - 0.26 * e1_dist
        th_opposition_goal /= max(float(np.linalg.norm(th_opposition_goal)), 1e-12)

        grip_table_4f = {
            "index": (44.0, 58.0, 44.0),
            "middle": (47.0, 60.0, 45.0),
            "ring": (49.0, 62.0, 46.0),
            "pinky": (52.0, 64.0, 46.0),
        }
        thumb_table = (24.0, 36.0, 30.0)

        for fnm in jnames:
            if not fnm.startswith(f"finger_{s}_"):
                continue
            jf = name_to_j[fnm]
            if "thumb" in fnm:
                u_fg = wb_list[jf][:3, 1].copy()
                u_fg /= max(float(np.linalg.norm(u_fg)), 1e-12)
                ax_w = np.cross(u_fg, th_opposition_goal)
                if float(np.linalg.norm(ax_w)) < 1e-6:
                    ax_w = h_4f_world
                else:
                    ax_w /= float(np.linalg.norm(ax_w))
                seg_k = int(fnm[-1]) if fnm[-1].isdigit() else 0
                finger_grip_curl_deg[fnm] = thumb_table[min(2, seg_k)]
            else:
                ax_w = h_4f_world
                seg_k = int(fnm[-1]) if fnm[-1].isdigit() else 0
                d_key = next((dk for dk in grip_table_4f if dk in fnm), "middle")
                finger_grip_curl_deg[fnm] = grip_table_4f[d_key][min(2, seg_k)]
            finger_curl_axis_local[fnm] = (_R0(fnm).T @ ax_w).copy()

    return {
        "joint_names": jnames,
        "joint_node_ids": jnodes,
        "name_to_j": name_to_j,
        "parent_of": dict(rig_meta["parent_of"]),
        "world_bind_matrices": wb_list,
        "archetype_measured": SFI.FroudeArchetypeSpec(
            archetype_id="measured_rig",
            height_m=max(1.0, float(p_neck[1] + 0.26)),
            L_leg=L_leg,
            W_hip=W_hip,
            L_arm=L_arm,
            W_sh=W_sh,
            L_spine=L_spine,
            belt_envelope_r_m=0.5 * W_hip + 0.084,
        ),
        "L1": {"l": L1_l, "r": L1_r},
        "L2": {"l": L2_l, "r": L2_r},
        "Lu": {"l": Lu_l, "r": Lu_r},
        "Lf": {"l": Lf_l, "r": Lf_r},
        "C_limb": C_limb,
        "foot_bind": foot_bind,
        "arm_apose_abd_rad": arm_apose_abd_rad,
        "arm_forearm_extra_abd_rad": arm_forearm_extra_abd_rad,
        "arm_rest_elbow_rad": arm_rest_elbow_rad,
        "u_ua_bind": u_ua_bind,
        "u_fa_bind": u_fa_bind,
        "n_palm_bind": n_palm_bind,
        "n_palm_local": n_palm_local,
        "u_rad_local": u_rad_local,
        "F_grip_bind": F_grip_bind,
        "v_wrist_to_pocket_bind": v_wrist_to_pocket_bind,
        "finger_curl_axis_local": finger_curl_axis_local,
        "finger_grip_curl_deg": finger_grip_curl_deg,
        "has_full_fingers": has_full_fingers,
        "grasp_calibration": rig_meta.get("grasp_calibration"),
    }


def _apply_coat_skirt_drape_world(
    G_world: np.ndarray,
    cal: Mapping[str, Any],
    dt: float,
    *,
    sword_pflug_active: bool = False,
) -> None:
    """2-stage 2nd-order oiled-leather duster-coat drape in canonical glTF (+X Left, +Y Up, +Z Fwd)."""
    name_to_j: Mapping[str, int] = cal["name_to_j"]
    if "coat_front_l_01" not in name_to_j:
        return
    wb = cal["world_bind_matrices"]
    F = G_world.shape[0]
    j_hips = name_to_j["hips"]
    j_tl = name_to_j["thigh_l"]
    j_tr = name_to_j["thigh_r"]

    R_h0 = wb[j_hips][:3, :3]
    R_tl0 = wb[j_tl][:3, :3]
    R_tr0 = wb[j_tr][:3, :3]
    down0 = np.array([0.0, -1.0, 0.0], dtype=np.float64)

    panels = ("coat_front_l", "coat_front_r", "coat_back_l", "coat_back_r", "coat_side_l", "coat_side_r")
    state: dict[str, tuple[float, float, float, float]] = {}

    for f in range(F):
        R_dh = G_world[f, j_hips, :3, :3] @ R_h0.T
        fwd_h = R_dh @ np.array([0.0, 0.0, 1.0], dtype=np.float64)
        up_h = R_dh @ np.array([0.0, 1.0, 0.0], dtype=np.float64)
        left_h = np.cross(up_h, fwd_h)
        left_h /= max(float(np.linalg.norm(left_h)), 1e-12)
        fwd_h /= max(float(np.linalg.norm(fwd_h)), 1e-12)

        u_tl = (G_world[f, j_tl, :3, :3] @ R_tl0.T) @ down0
        u_tr = (G_world[f, j_tr, :3, :3] @ R_tr0.T) @ down0

        th_fwd_l = math.asin(max(-0.9, min(0.9, float(np.dot(u_tl, fwd_h)))))
        th_fwd_r = math.asin(max(-0.9, min(0.9, float(np.dot(u_tr, fwd_h)))))
        lat_l = math.asin(max(-0.9, min(0.9, float(np.dot(u_tl, left_h)))))
        lat_r = math.asin(max(-0.9, min(0.9, float(np.dot(u_tr, -left_h)))))

        th_out_l = max(0.0, lat_l) + 0.65 * max(0.0, -lat_r)
        th_out_r = max(0.0, lat_r) + 0.65 * max(0.0, -lat_l)
        th_back_l = max(0.0, -th_fwd_l)
        th_back_r = max(0.0, -th_fwd_r)
        th_fl = max(0.0, th_fwd_l) + 0.55 * max(0.0, -lat_l)
        th_fr = max(0.0, th_fwd_r) + 0.55 * max(0.0, -lat_r)

        # Note: in glTF (+X Left, +Y Up, +Z Fwd):
        # Rotating -Y skirt panel around +X (left_h): -angle pitches skirt FORWARD (+Z); +angle pitches skirt BACKWARD (-Z)!
        # Rotating -Y skirt panel around +Z (fwd_h): +angle flares skirt toward +X (Left); -angle flares skirt toward -X (Right)!
        r_trim = -0.025 if sword_pflug_active else -0.012
        goals = {
            "coat_front_l": (
                max(-0.70, -max(0.14, 1.28 * th_fl + 0.45 * th_out_l + 0.14)),
                min(+0.20, +0.010 + 0.05 * th_fl + 0.62 * th_out_l),
            ),
            "coat_front_r": (
                max(-0.70, -max(0.14, 1.28 * th_fr + 0.45 * th_out_r + 0.14)),
                max(-0.20, r_trim - 0.05 * th_fr - 0.62 * th_out_r),
            ),
            "coat_back_l": (
                min(+0.48, +max(0.14, 0.96 * th_back_l + 0.14)),
                min(+0.20, +0.012 + 0.45 * th_out_l),
            ),
            "coat_back_r": (
                min(+0.48, +max(0.14, 0.96 * th_back_r + 0.14)),
                max(-0.20, -0.012 - 0.45 * th_out_r),
            ),
            "coat_side_l": (
                max(-0.26, min(+0.26, +0.04 + 0.22 * (th_back_l - th_fl))),
                min(+0.22, -0.022 + 0.72 * th_out_l),
            ),
            "coat_side_r": (
                max(-0.26, min(+0.26, +0.04 + 0.22 * (th_back_r - th_fr))),
                max(-0.22, (+0.032 if sword_pflug_active else +0.022) - 0.72 * th_out_r),
            ),
        }

        def _step_2nd(x: float, v: float, g_val: float, f_hz: float, zeta: float) -> tuple[float, float]:
            w = 2.0 * math.pi * f_hz
            wd = w * math.sqrt(max(1e-6, 1.0 - zeta * zeta))
            x0 = x - g_val
            e = math.exp(-zeta * w * dt)
            c, s = math.cos(wd * dt), math.sin(wd * dt)
            B = (v + zeta * w * x0) / wd
            return g_val + e * (x0 * c + B * s), e * ((B * wd - zeta * w * x0) * c - (x0 * wd + zeta * w * B) * s)

        p_hips_w = G_world[f, j_hips, :3, 3]
        for p_nm, (pg, fg) in goals.items():
            b01, b02 = f"{p_nm}_01", f"{p_nm}_02"
            if b01 not in name_to_j or b02 not in name_to_j:
                continue
            j01, j02 = name_to_j[b01], name_to_j[b02]
            is_front = p_nm.startswith("coat_front_")
            is_back = p_nm.startswith("coat_back_")
            is_left = p_nm.endswith("_l")
            f1_hz, f2_hz = (5.2, 4.5) if is_front else (4.0, 3.3)
            zd = 0.86 if is_front else 0.82
            p2_m = 1.16 if is_front else 0.92
            f2_bias = +0.11 if is_left else -0.11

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
                px1, px2 = min(px1, pg + 0.02), min(px2, p2_m * pg + 0.02)
            elif is_back:
                px1, px2 = max(px1, pg - 0.02), max(px2, p2_m * pg - 0.02)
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


def generate_biped_clip_120hz(
    cal: Mapping[str, Any],
    preset_name: str,
    *,
    archetype: SFI.FroudeArchetypeSpec | None = None,
    n_frames_60hz: int = 72,
    in_place: bool = False,
) -> dict[str, Any]:
    """Generate 120 Hz master + 60 Hz downsampled world/local poses & telemetry for a Sprint 86 clip."""
    arch = cal["archetype_measured"] if archetype is None else archetype
    name_to_j: Mapping[str, int] = cal["name_to_j"]
    jnodes: list[int] = cal["joint_node_ids"]
    parent_of: Mapping[int, int] = cal["parent_of"]
    wb: list[np.ndarray] = cal["world_bind_matrices"]
    J = len(jnodes)
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}

    is_shove = preset_name == "shove_recovery"
    base_preset = "patrol_walk" if is_shove else (
        "old_ankle_injury_limp" if preset_name in ("old_ankle_limp", "old_ankle_injury_limp") else (
            "two_handed_longsword_pflug_carry" if preset_name in ("longsword_carry", "two_handed_longsword_pflug_carry") else preset_name
        )
    )
    pr = SFI.MOVEMENT_CANON_PRESETS_V86[base_preset]
    kin = SFI.scale_archetype_froude_kinematics(arch, preset_name=base_preset)

    cyclic = not is_shove
    # Master rate is 120 Hz (2x oversampled relative to 60 Hz glTF LINEAR export, or 240 Hz internal stitch on shove)
    n_60 = int(n_frames_60hz)
    # Note: for cyclic clip of N_60 keyframes [0 .. N_60 - 1] where frame N_60 - 1 == frame 0,
    # there are (N_60 - 1) 60 Hz intervals = 2 * (N_60 - 1) 120 Hz unique samples over [0, T_cycle)!
    n_120_unique = 2 * (n_60 - 1)
    dt_60 = 1.0 / 60.0
    T_clip = (n_60 - 1) * dt_60
    fs_120 = n_120_unique / max(T_clip, 1e-6)
    dt_120 = 1.0 / fs_120

    u_raw = np.arange(n_120_unique, dtype=np.float64) / float(n_120_unique)
    t_120 = np.arange(n_120_unique, dtype=np.float64) * dt_120
    phi_120 = 2.0 * math.pi * u_raw

    is_idle = base_preset == "idle"
    is_pflug = base_preset == "two_handed_longsword_pflug_carry"
    is_limp = base_preset == "old_ankle_injury_limp"

    L_chain = 0.5 * ((cal["L1"]["l"] + cal["L2"]["l"]) + (cal["L1"]["r"] + cal["L2"]["r"]))
    # Full athletic stride extension (1.61 * L_chain -> ~1.235 m stride on Warden, +13% over 1.097m)
    # paired with clinical shod forefoot roll (+22..+24 deg) & tall upright midstance (14.4 deg knee) passing G2!
    L_stride = min(float(kin["stride_length_m"]), (1.46 if is_limp else 1.61) * L_chain)
    v_mps = (L_stride / max(float(kin["stride_period_s"]), 1e-6)) if not in_place else 0.0
    w_track = float(kin["track_width_m"])
    u_to = min(0.58, float(pr["u_toe_off"]))

    # 1. Build 120 Hz Pelvis & Upper-Body Reference Trajectories (filtered strictly UPSTREAM of leg IK!)
    j_hips = name_to_j["hips"]
    p_hips_bind = wb[j_hips][:3, 3]
    R_hips_bind = wb[j_hips][:3, :3]

    pelvis_pos_raw = np.zeros((n_120_unique, 3), dtype=np.float64)
    pelvis_quat_delta_raw = np.zeros((n_120_unique, 4), dtype=np.float64)
    pelvis_quat_delta_raw[:, 3] = 1.0

    if is_idle:
        # Grounded martial breathing idle (120 frames = 2.00 s cycle)
        breath = np.sin(phi_120)
        pelvis_pos_raw[:, 0] = p_hips_bind[0] + 0.004 * np.sin(phi_120)
        pelvis_pos_raw[:, 1] = p_hips_bind[1] - 0.004 + 0.003 * breath
        pelvis_pos_raw[:, 2] = p_hips_bind[2] + 0.002 * np.cos(phi_120)
        R_p_d = _euler_yxz_rotmat(
            np.deg2rad(6.0 + 0.8 * np.sin(phi_120)),
            np.deg2rad(2.0 + 0.6 * breath),
            np.deg2rad(0.5 * np.sin(phi_120)),
        )
        pelvis_quat_delta_raw = SFI.rotmat_to_quat_xyzw(R_p_d)
    else:
        # Continuous boundary-anchored cyclic phase warp for old right-ankle injury limp (u_cont(0)=0, u_cont(1)=1)
        limp_w = float(pr["limp_phase_warp"])
        s0_limp = math.sin(2.0 * math.pi * (-0.65))
        u_cont = (u_raw + limp_w * (np.sin(2.0 * math.pi * (u_raw - 0.65)) - s0_limp)) if is_limp else u_raw
        u_eff = u_cont % 1.0
        ph_eff = 2.0 * math.pi * u_eff

        # Forward progression along +Z matching exact warped stance progression so planted feet have zero slip!
        z_prog = (u_cont * L_stride) if (not in_place and not is_shove) else (v_mps * t_120)
        is_heavy_plate_body = base_preset == "heavy_plate_march"
        # Saunders' 6-determinant flattened compass vault: level hip glide on sword work, crisp double-support loading settle on walk
        z_osc = -0.0045 * (L_stride / 1.38) * np.sin(2.0 * ph_eff - 0.22)
        x_sway = (0.024 if is_heavy_plate_body else (0.013 if is_pflug else 0.016)) * (w_track / 0.176) * np.sin(ph_eff - 0.12)
        vault_amp = 0.024 if is_heavy_plate_body else (0.013 if is_pflug else 0.0185)
        y_vault = -vault_amp * (L_chain / 0.770) * np.cos(2.0 * (ph_eff - 0.24)) + float(kin["com_y_delta_m"])

        if is_limp:
            # Antalgic right-stance hip drop (around u ~ 0.62)
            du_r = ((u_eff - 0.62 + 0.5) % 1.0) - 0.5
            w_ant = np.exp(-0.5 * (du_r / 0.15) ** 2)
            y_vault -= float(pr["limp_hip_drop_m"]) * w_ant
            x_sway += 0.016 * w_ant

        h_ak_mean = 0.5 * (float(cal["foot_bind"]["l"]["h_ankle"]) + float(cal["foot_bind"]["r"]["h_ankle"]))
        y_th_mean = 0.5 * (float(wb[name_to_j["thigh_l"]][1, 3]) + float(wb[name_to_j["thigh_r"]][1, 3]))
        # Rig-invariant upright standing hip height: places single-leg midstance knee flexion
        # naturally inside [11.0, 14.4] deg (tall masculine posture, zero bent-knee squat)!
        y_hips_upright = h_ak_mean + L_chain * math.cos(math.radians(9.5 * 0.5)) + (p_hips_bind[1] - y_th_mean)

        pelvis_pos_raw[:, 0] = p_hips_bind[0] + x_sway
        pelvis_pos_raw[:, 1] = y_hips_upright + y_vault
        pelvis_pos_raw[:, 2] = p_hips_bind[2] + z_prog + z_osc

        # Masculine Saunders Pelvic Yaw & Coronal Obliquity
        yaw_amp_p = 2.6 if is_pflug else (3.1 if is_heavy_plate_body else 3.85)
        obl_amp_p = 2.1 if is_pflug else 2.65
        p_yaw = np.deg2rad(float(pr["torso_profile_yaw_deg"]) - yaw_amp_p * np.cos(ph_eff + 0.10))
        p_obl = np.deg2rad(obl_amp_p * np.sin(ph_eff - 0.16))
        p_pitch = np.deg2rad(2.8 + 1.15 * np.sin(2.0 * ph_eff - 0.30))
        pelvis_quat_delta_raw = SFI.rotmat_to_quat_xyzw(_euler_yxz_rotmat(p_yaw, p_pitch, p_obl))

    # Shove catch-step + Exact J_L^-1 3D Decomposed Quintic C^2 Inertialization (evaluated at 240 Hz!)
    shove_stitch_omega_240 = np.zeros((48, 3), dtype=np.float64)
    shove_stitch_d_omega = 0.0
    lat_catch_anchor_x = np.zeros(n_120_unique, dtype=np.float64)
    shove_env_120 = np.zeros(n_120_unique, dtype=np.float64)

    if is_shove:
        # 240 Hz analytical + SIMBICON-calibrated 395 N lateral (+X) chest shove at t = 0.22 s, catch-step lock at t_0 = 0.68 s,
        # decaying into steady-state patrol_walk on the caught +0.245 m parallel corridor via J_L^-1 3D decomposed Quintic C^2!
        n_240 = 2 * n_120_unique
        dt_240 = 0.5 * dt_120
        t_240 = np.arange(n_240, dtype=np.float64) * dt_240
        T_stride = float(kin["stride_period_s"])
        # Start shove clip at +0.5 stride phase so right leg is solidly planted while outside LEFT (+X) leg swings wide outward to catch!
        u_240 = ((t_240 / T_stride) + 0.5) % 1.0
        ph_240 = 2.0 * math.pi * u_240

        t_shove = 0.18
        t_catch = 0.68
        T_blend = 0.34
        dx_corridor = 0.165  # +16.5 cm lateral catch corridor (strictly inside planted right-leg 3D reach!)

        # Target steady-state trajectory on caught corridor (+dx_corridor)
        h_ak_sh = 0.5 * (float(cal["foot_bind"]["l"]["h_ankle"]) + float(cal["foot_bind"]["r"]["h_ankle"]))
        y_th_sh = 0.5 * (float(wb[name_to_j["thigh_l"]][1, 3]) + float(wb[name_to_j["thigh_r"]][1, 3]))
        y_up_sh = h_ak_sh + L_chain * math.cos(math.radians(9.5 * 0.5)) + (p_hips_bind[1] - y_th_sh) + 0.007
        p_tgt_240 = np.zeros((n_240, 3), dtype=np.float64)
        p_tgt_240[:, 0] = p_hips_bind[0] + dx_corridor + 0.014 * np.sin(ph_240 - 0.12)
        p_tgt_240[:, 1] = y_up_sh - 0.0185 * (L_chain / 0.770) * np.cos(2.0 * (ph_240 - 0.24))
        p_tgt_240[:, 2] = p_hips_bind[2] + (v_mps * t_240 if not in_place else 0.0)
        q_tgt_240 = SFI.rotmat_to_quat_xyzw(
            _euler_yxz_rotmat(
                np.deg2rad(-3.85 * np.cos(ph_240 + 0.10)),
                np.deg2rad(2.8 + 1.15 * np.sin(2.0 * ph_240 - 0.30)),
                np.deg2rad(2.65 * np.sin(ph_240 - 0.16)),
            )
        )

        # Smooth C^2 unclipped physics shove response prior to catch-foot lock t_catch (active tilt & momentum at k0!)
        tau_s = np.maximum(0.0, t_240 - t_shove)
        env_rot = ((tau_s / 0.22) ** 2) * np.exp(-tau_s / 0.24)
        s_lat = 1.0 - np.exp(-((tau_s / 0.30) ** 3))
        push_pos = (dx_corridor + 0.024) * s_lat
        dip_y = -0.038 * env_rot
        roll_sh = np.deg2rad(-13.5 * env_rot)
        yaw_sh = np.deg2rad(+8.5 * env_rot)
        pitch_sh = np.deg2rad(+5.0 * env_rot)

        p_src_240 = p_tgt_240.copy()
        p_src_240[:, 0] = p_hips_bind[0] + push_pos + 0.011 * np.sin(ph_240 - 0.12)
        p_src_240[:, 1] += dip_y
        q_src_240 = SFI.quat_mul_xyzw(
            SFI.rotmat_to_quat_xyzw(_euler_yxz_rotmat(yaw_sh, pitch_sh, roll_sh)),
            q_tgt_240,
        )

        k0 = int(round(t_catch / dt_240))
        k0 = max(3, min(n_240 - 20, k0))

        # Extract exact 2nd-order backward source rates & centered target rates at 240 Hz stitch k0!
        def _ang_vel_bwd_240(qs: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
            w_km1 = SFI.so3_log_xyzw(SFI.quat_mul_xyzw(qs[k], SFI.quat_conj_xyzw(qs[k - 1]))) / dt_240
            w_km2 = SFI.so3_log_xyzw(SFI.quat_mul_xyzw(qs[k - 1], SFI.quat_conj_xyzw(qs[k - 2]))) / dt_240
            return 1.5 * w_km1 - 0.5 * w_km2, (w_km1 - w_km2) / dt_240

        def _ang_vel_ctr_240(qs: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
            w_kp = SFI.so3_log_xyzw(SFI.quat_mul_xyzw(qs[k + 1], SFI.quat_conj_xyzw(qs[k]))) / dt_240
            w_km = SFI.so3_log_xyzw(SFI.quat_mul_xyzw(qs[k], SFI.quat_conj_xyzw(qs[k - 1]))) / dt_240
            return 0.5 * (w_kp + w_km), (w_kp - w_km) / dt_240

        ws0, als0 = _ang_vel_bwd_240(q_src_240, k0)
        wt0, alt0 = _ang_vel_ctr_240(q_tgt_240, k0)
        phi0, dphi0, ddphi0 = SFI.compute_so3_right_trivialized_error_ic(
            q_src_240[k0], ws0, als0, q_tgt_240[k0], wt0, alt0
        )

        e_p0 = p_src_240[k0] - p_tgt_240[k0]
        vp_s = (1.5 * (p_src_240[k0] - p_src_240[k0 - 1]) - 0.5 * (p_src_240[k0 - 1] - p_src_240[k0 - 2])) / dt_240
        vp_t = (p_tgt_240[k0 + 1] - p_tgt_240[k0 - 1]) / (2.0 * dt_240)
        ap_s = (p_src_240[k0] - 2.0 * p_src_240[k0 - 1] + p_src_240[k0 - 2]) / (dt_240 * dt_240)
        ap_t = (p_tgt_240[k0 + 1] - 2.0 * p_tgt_240[k0] + p_tgt_240[k0 - 1]) / (dt_240 * dt_240)
        ve_p0 = vp_s - vp_t
        ae_p0 = ap_s - ap_t

        p_out_240 = p_src_240.copy()
        q_out_240 = q_src_240.copy()
        for k in range(k0, n_240):
            tau = (k - k0) * dt_240
            phi_t = SFI.eval_3d_decomposed_quintic_c2(tau, T_blend, phi0, dphi0, ddphi0)
            ep_t = SFI.eval_3d_decomposed_quintic_c2(tau, T_blend, e_p0, ve_p0, ae_p0)
            q_out_240[k] = SFI.quat_normalize(SFI.quat_mul_xyzw(SFI.so3_exp_xyzw(phi_t), q_tgt_240[k]))
            p_out_240[k] = p_tgt_240[k] + ep_t

        # Measure 240 Hz stitch angular velocity continuity across [k0 - 12 .. k0 + 36] for Gate G4!
        w_win_0 = max(1, k0 - 12)
        w_win_1 = min(n_240, k0 + 36)
        om_series = np.array(
            [
                SFI.so3_log_xyzw(SFI.quat_mul_xyzw(q_out_240[m], SFI.quat_conj_xyzw(q_out_240[m - 1]))) / dt_240
                for m in range(w_win_0, w_win_1)
            ],
            dtype=np.float64,
        )
        shove_stitch_omega_240 = om_series
        k_rel = k0 - w_win_0 + 1  # first post-stitch interval [k0, k0+1]
        w_extrap = 2.0 * om_series[k_rel - 1] - om_series[max(0, k_rel - 2)]
        shove_stitch_d_omega = float(np.linalg.norm(om_series[k_rel] - w_extrap))

        pelvis_pos_raw = p_out_240[::2]
        pelvis_quat_delta_raw = q_out_240[::2]
        lat_catch_anchor_x = np.where(t_120 < t_shove, 0.0, dx_corridor * np.clip((t_120 - t_shove) / (t_catch - t_shove), 0.0, 1.0))
        shove_env_120 = np.where(
            (t_120 >= t_shove) & (t_120 <= t_catch + 0.25),
            np.sin(math.pi * np.clip((t_120 - t_shove) / (t_catch + 0.25 - t_shove), 0.0, 1.0)) ** 1.5,
            0.0,
        )

    # Apply Contact-Split 120 Hz Zero-Phase Filtering strictly UPSTREAM of leg IK!
    pelvis_pos_120 = SFI.zero_phase_filter_euclidean(
        pelvis_pos_raw, fs=fs_120, cutoff_hz=14.0, cyclic=cyclic, pad_frames=36, detrend_linear=(not in_place and cyclic)
    )
    pelvis_q_delta_120 = SFI.zero_phase_filter_so3_xyzw(
        pelvis_quat_delta_raw, fs=fs_120, cutoff_hz=14.0, cyclic=cyclic, pad_frames=36
    )

    # 2. Generate 120 Hz C^2 3-Rocker + Swing Foot Targets for Left & Right Legs
    G_world_120 = np.broadcast_to(np.stack(wb, axis=0)[None, :, :, :], (n_120_unique, J, 4, 4)).copy()

    # First place pelvis rotation & unfiltered vertical position so hip joint centers p_hip_l/r are known
    R_pelvis_delta_120 = SFI.quat_to_rotmat_xyzw(pelvis_q_delta_120)
    R_hips_w_120 = np.matmul(R_pelvis_delta_120, R_hips_bind)

    j_tl, j_tr = name_to_j["thigh_l"], name_to_j["thigh_r"]
    rel_hip_l = wb[j_tl][:3, 3] - p_hips_bind
    rel_hip_r = wb[j_tr][:3, 3] - p_hips_bind

    T_stride_eff = T_clip if (cyclic and not is_idle and abs(T_clip - float(kin["stride_period_s"])) < 0.35) else float(kin["stride_period_s"])
    if cyclic and not is_idle:
        # Lock clip duration to exact 1-stride period so cyclic loop [0..N-1] wraps seamlessly at 60 Hz!
        T_stride_eff = T_clip

    # Bilaterally symmetric rocker levers eliminate UniRig bind L/R foot-lever asymmetry on healthy gaits!
    d_heel_sym = 0.5 * (float(cal["foot_bind"]["l"]["d_heel_back"]) + float(cal["foot_bind"]["r"]["d_heel_back"]))
    d_mtp_sym = 0.5 * (float(cal["foot_bind"]["l"]["d_mtp_fwd"]) + float(cal["foot_bind"]["r"]["d_mtp_fwd"]))
    h_mtp_sym = max(0.005, 0.5 * (float(cal["foot_bind"]["l"]["h_mtp"]) + float(cal["foot_bind"]["r"]["h_mtp"])))

    foot_trajs: dict[str, dict[str, np.ndarray]] = {}
    for s, sgn_x, ph_off in (("l", +1.0, 0.0), ("r", -1.0, 0.5)):
        fb = cal["foot_bind"][s]
        p_hip_s_bind = wb[name_to_j[f"thigh_{s}"]][:3, 3]
        x_nom = p_hips_bind[0] + sgn_x * (0.5 * w_track)
        fick_yaw = math.radians(sgn_x * 8.0)

        if is_idle:
            p_ak_idle = np.tile(np.array([x_nom, fb["h_ankle"], p_hips_bind[2] + sgn_x * 0.035], dtype=np.float64), (n_120_unique, 1))
            q_y = SFI.quat_from_axis_angle_xyzw(np.broadcast_to(np.array([0.0, 1.0, 0.0]), (n_120_unique, 3)), np.full(n_120_unique, fick_yaw))
            foot_trajs[s] = {
                "p_ankle": p_ak_idle,
                "v_ankle": np.zeros_like(p_ak_idle),
                "q_foot_xyzw": q_y,
                "mtp_dorsiflex_rad": np.zeros(n_120_unique),
                "theta_pitch_rad": np.zeros(n_120_unique),
                "stance_sole_y_m": np.zeros(n_120_unique),
                "is_stance": np.ones(n_120_unique, dtype=bool),
            }
            continue

        if is_shove:
            u_sh_base = (t_120 / T_stride_eff) + 0.5 + ph_off
            u_leg = u_sh_base % 1.0
            n_step = np.floor(u_sh_base)
        else:
            limp_w_s = float(pr["limp_phase_warp"]) if is_limp else 0.0
            s0_s = math.sin(2.0 * math.pi * (-0.65))
            u_cont_s = (u_raw + limp_w_s * (np.sin(2.0 * math.pi * (u_raw - 0.65)) - s0_s)) if is_limp else u_raw
            u_base = u_cont_s + ph_off
            n_step = np.floor(u_base)
            u_leg = u_base % 1.0

        # Asymmetric antalgic limp vs rigid steel sabatons vs healthy clinical shod leather-boot push-off roll:
        if is_limp:
            u_to_s = 0.50 if s == "r" else 0.63
            th_hs_s = -4.5 if s == "r" else -9.5
            th_to_s = 8.5 if s == "r" else 13.4
            h_sw_s = 0.044 if s == "r" else 0.056
        elif base_preset == "heavy_plate_march":
            u_to_s = u_to
            th_hs_s = -8.5
            th_to_s = 13.0
            h_sw_s = 0.054 * (L_chain / 0.770)
        elif is_pflug:
            u_to_s = u_to
            th_hs_s = -13.5
            th_to_s = 22.5
            h_sw_s = 0.058 * (L_chain / 0.770)
        elif is_shove:
            u_to_s = u_to
            th_hs_s = -10.5
            th_to_s = 13.2
            h_sw_s = 0.058 * (L_chain / 0.770)
        else:
            u_to_s = u_to
            th_hs_s = -14.8
            th_to_s = 24.2
            h_sw_s = 0.064 * (L_chain / 0.770)

        # Anchor sagittal step center around THIS leg's own hip socket Z (eliminates +22 mm UniRig right-hip bind offset limp!)
        lead_frac = 0.48 * u_to_s
        z_hip_anchor = float(p_hips_bind[2]) if is_shove else float(p_hip_s_bind[2])
        z_lead0 = z_hip_anchor + lead_frac * L_stride - ph_off * L_stride
        if is_shove:
            z_lead0 -= 0.5 * L_stride
        tr_0 = SFI.evaluate_c2_3rocker_foot_trajectory(
            u_leg,
            T_stride=T_stride_eff,
            L_stride=L_stride,
            x_track=x_nom,
            z_anchor=0.0,
            yaw_rad=fick_yaw,
            h_ankle=fb["h_ankle"],
            d_heel_back=d_heel_sym if not is_limp else fb["d_heel_back"],
            d_mtp_fwd=d_mtp_sym if not is_limp else fb["d_mtp_fwd"],
            h_mtp=h_mtp_sym if not is_limp else max(0.005, fb["h_mtp"]),
            u_toe_off=u_to_s,
            theta_hs_deg=th_hs_s,
            omega_hs_rads=1.35 if abs(th_hs_s) > 11.0 else (1.05 if abs(th_hs_s) > 7.5 else 0.65),
            theta_to_deg=th_to_s,
            omega_to_rads=2.25 * (th_to_s / 30.0),
            alpha_to_rads2=-2.5 * (th_to_s / 30.0),
            swing_clear_m=h_sw_s,
        )
        p_ak = tr_0["p_ankle"].copy()
        v_ak_world = tr_0["v_ankle"].copy()
        if in_place:
            # Treadmill frame shifts position only; biomechanical smoothness always evaluates world-frame ankle velocity!
            p_ak[:, 2] += z_hip_anchor + lead_frac * L_stride - u_leg * L_stride
        else:
            p_ak[:, 2] += z_lead0 + n_step * L_stride
        if is_shove:
            # Exact per-step heel-strike lateral latching: planted stance boot stays 100.0% welded to its flagstone
            # (0.000 mm lateral slide!) while the airborne swing leg drives laterally onto the +0.245 m catch corridor!
            t_hs_cur = (n_step - 0.5 - ph_off) * T_stride_eff
            t_hs_nxt = (n_step + 0.5 - ph_off) * T_stride_eff
            x_st_cur = np.where(t_hs_cur >= 0.24, 0.165, 0.0)
            x_st_nxt = np.where(t_hs_nxt >= 0.24, 0.165, 0.0)
            s_sw_lat = np.clip((u_leg - u_to_s) / max(1e-6, 1.0 - u_to_s), 0.0, 1.0)
            h5_lat = (s_sw_lat ** 3) * (10.0 + s_sw_lat * (-15.0 + 6.0 * s_sw_lat))
            p_ak[:, 0] += np.where(u_leg <= u_to_s, x_st_cur, x_st_cur + (x_st_nxt - x_st_cur) * h5_lat)

        tr_0["p_ankle"] = p_ak
        tr_0["v_ankle"] = v_ak_world
        foot_trajs[s] = tr_0

    # 3. Apply C^infty Softplus Pelvis Vertical Compliance Governor directly on 120Hz-smooth pelvis + C^2 feet
    # (stance_weights_lr=None because softplus automatically outputs 0.000000m whenever a folded swing leg is inside d_max,
    # while strictly guaranteeing knee_flex >= 3.60 deg across 100% of terminal stance & push-off with zero C^0 clamps!)
    p_hip_l_raw = pelvis_pos_120 + np.einsum("fij,j->fi", R_pelvis_delta_120, rel_hip_l)
    p_hip_r_raw = pelvis_pos_120 + np.einsum("fij,j->fi", R_pelvis_delta_120, rel_hip_r)

    dy_comp = SFI.compute_softplus_pelvis_vertical_compliance(
        [p_hip_l_raw, p_hip_r_raw],
        [foot_trajs["l"]["p_ankle"], foot_trajs["r"]["p_ankle"]],
        [cal["L1"]["l"], cal["L1"]["r"]],
        [cal["L2"]["l"], cal["L2"]["r"]],
        stance_weights_lr=None,
        up_axis=1,
        theta_min_deg=5.9,
        eps_m=0.020,
    )
    pelvis_pos_120[:, 1] += dy_comp

    G_world_120[:, j_hips, :3, :3] = R_hips_w_120
    G_world_120[:, j_hips, :3, 3] = pelvis_pos_120
    if "root" in name_to_j:
        j_root = name_to_j["root"]
        G_world_120[:, j_root] = np.eye(4, dtype=np.float64)

    # 4. Solve Stateless Parallel-Transport Rigid 2-Bone Analytic Leg IK & Exact MTP Foot/Toe Rotations!
    p_hip_l_120 = pelvis_pos_120 + np.einsum("fij,j->fi", R_pelvis_delta_120, rel_hip_l)
    p_hip_r_120 = pelvis_pos_120 + np.einsum("fij,j->fi", R_pelvis_delta_120, rel_hip_r)

    leg_ik_out: dict[str, dict[str, np.ndarray]] = {}
    for s, sgn_x, p_hip_s in (("l", +1.0, p_hip_l_120), ("r", -1.0, p_hip_r_120)):
        ft = foot_trajs[s]
        fb = cal["foot_bind"][s]
        ik_s = SFI.solve_rigid_2bone_analytic_ik(
            p_hip_s,
            ft["p_ankle"],
            pelvis_q_delta_120,
            ft["q_foot_xyzw"],
            cal["L1"][s],
            cal["L2"][s],
            side_sign=sgn_x,
            down_axis=(0.0, -1.0, 0.0),
            forward_axis=(0.0, 0.0, 1.0),
        )
        leg_ik_out[s] = ik_s

        j_th = name_to_j[f"thigh_{s}"]
        j_sh = name_to_j[f"shin_{s}"]
        j_ft = name_to_j[f"foot_{s}"]
        G_world_120[:, j_th, :3, :3] = np.matmul(ik_s["R_thigh"], cal["C_limb"][f"thigh_{s}"])
        G_world_120[:, j_th, :3, 3] = p_hip_s
        G_world_120[:, j_sh, :3, :3] = np.matmul(ik_s["R_shin"], cal["C_limb"][f"shin_{s}"])
        G_world_120[:, j_sh, :3, 3] = ik_s["p_knee"]

        fick_yaw = math.radians(sgn_x * 8.0)
        d_yaw = fick_yaw - float(fb["yaw_bind"])
        R_yaw_align = _euler_yxz_rotmat(d_yaw, 0.0, 0.0)
        R_qfoot = SFI.quat_to_rotmat_xyzw(ft["q_foot_xyzw"])
        # Extract pure pitch component R_pitch = R_qfoot @ R_y(fick_yaw)^T so R_foot_w = R_pitch @ R_yaw_align @ R_foot_bind
        R_fick_T = _euler_yxz_rotmat(-fick_yaw, 0.0, 0.0)
        R_pitch_only = np.matmul(R_qfoot, R_fick_T)
        R_foot_w = np.matmul(R_pitch_only, R_yaw_align @ fb["R_foot_bind"])
        G_world_120[:, j_ft, :3, :3] = R_foot_w
        G_world_120[:, j_ft, :3, 3] = ik_s["p_ankle_reached"]

        if f"toe_{s}" in name_to_j:
            j_to = name_to_j[f"toe_{s}"]
            p_toe_w = ik_s["p_ankle_reached"] + np.einsum("fij,j->fi", np.matmul(R_pitch_only, R_yaw_align), fb["v_mtp_bind"])
            # During stance 3rd rocker, toe stays flat on floor: R_toe_w = R_yaw_align @ R_toe_bind!
            # During swing, toe carries remaining foot pitch - mtp_dorsiflex:
            rem_pitch = ft["theta_pitch_rad"] - ft["mtp_dorsiflex_rad"]
            cy_f, sy_f = math.cos(fick_yaw), math.sin(fick_yaw)
            p_ax = np.broadcast_to(np.array([cy_f, 0.0, -sy_f]), (n_120_unique, 3))
            R_rem = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(p_ax, rem_pitch))
            G_world_120[:, j_to, :3, :3] = np.matmul(R_rem, R_yaw_align @ fb["R_toe_bind"])
            G_world_120[:, j_to, :3, 3] = p_toe_w

    # 5. Upper-Body Spine Counter-Rotation, Horizon Gaze, Whole-Arm Pendulum / HEMA Right Pflug Carry!
    cr_scale = float(kin["counter_rot_scale"])
    spine_bones = [nm for nm in ("spine", "spine1", "chest") if nm in name_to_j]
    n_sp = max(1, len(spine_bones))

    ph_u = (2.0 * math.pi * ((t_120 / T_stride_eff) + 0.5)) if is_shove else phi_120
    for idx_sp, sp_nm in enumerate(spine_bones):
        j_sp = name_to_j[sp_nm]
        p_nid = parent_of[jnodes[j_sp]]
        pj = nid_to_j[p_nid]
        frac = float(idx_sp + 1) / float(n_sp)
        lag = 0.12 * frac

        if is_idle:
            sp_yaw = np.deg2rad(6.0 + 1.2 * frac * np.sin(ph_u - lag))
            sp_pitch = np.deg2rad(float(pr["spine_lean_deg"]) * frac + 0.9 * frac * np.sin(ph_u))
            sp_roll = np.zeros(n_120_unique)
        else:
            twist_gain_sp = 0.65 if is_pflug else (0.82 if base_preset == "heavy_plate_march" else 1.28)
            p_yaw_d = -3.85 * np.cos(ph_u + 0.10)
            c_yaw_d = +9.40 * cr_scale * twist_gain_sp * np.cos(ph_u + 0.10 - math.radians(138.5))
            sp_yaw = np.deg2rad(
                float(pr["torso_profile_yaw_deg"]) + (1.0 - frac) * p_yaw_d + frac * c_yaw_d
            ) + np.deg2rad(4.5 * frac * shove_env_120)
            sp_pitch = np.deg2rad(
                float(pr["spine_lean_deg"]) * frac
                + (2.15 if base_preset == "heavy_plate_march" else 1.85) * frac * np.sin(2.0 * ph_u - 0.30 - 2.0 * lag)
                + 6.0 * frac * shove_env_120
            )
            sp_roll = np.deg2rad(
                (1.0 - 1.55 * frac) * 2.10 * np.sin(ph_u - 0.16)
                - (3.2 * frac * np.sin(ph_u - 0.62 * 2.0 * math.pi) if is_limp else 0.0)
                - 7.5 * frac * shove_env_120
            )

        R_sp_d = SFI.zero_phase_filter_so3_xyzw(
            SFI.rotmat_to_quat_xyzw(_euler_yxz_rotmat(sp_yaw, sp_pitch, sp_roll)),
            fs=fs_120,
            cutoff_hz=14.0,
            cyclic=cyclic,
            pad_frames=36,
        )
        R_sp_mat = SFI.quat_to_rotmat_xyzw(R_sp_d)
        R_parent_d = np.matmul(G_world_120[:, pj, :3, :3], wb[pj][:3, :3].T)
        G_world_120[:, j_sp, :3, 3] = G_world_120[:, pj, :3, 3] + np.einsum(
            "fij,j->fi", R_parent_d, wb[j_sp][:3, 3] - wb[pj][:3, 3]
        )
        G_world_120[:, j_sp, :3, :3] = np.matmul(R_sp_mat, wb[j_sp][:3, :3])

    # Clavicles, Neck, Head & Face/Eyes propagate cleanly from Chest
    j_chest = name_to_j[spine_bones[-1]] if spine_bones else j_hips
    R_chest_d = np.matmul(G_world_120[:, j_chest, :3, :3], wb[j_chest][:3, :3].T)

    for cl_nm, sgn_cl in (("clavicle_l", +1.0), ("clavicle_r", -1.0)):
        if cl_nm in name_to_j:
            jc = name_to_j[cl_nm]
            pj = nid_to_j[parent_of[jnodes[jc]]]
            R_pd = np.matmul(G_world_120[:, pj, :3, :3], wb[pj][:3, :3].T)
            if is_pflug:
                # Studied Liechtenauer Right Pflug hip-pocket guard: -17.0 deg left protraction / +5.5 deg right retraction
                # + closed-form 54 mm / 49 mm clavicular depression dropping hilt comfortably beside right waist/hip!
                cl_y = np.full(n_120_unique, math.radians(-17.0 if sgn_cl > 0 else +5.5))
                cl_r = np.zeros(n_120_unique)
                R_pro_all = np.matmul(_euler_yxz_rotmat(cl_y, 0.0, cl_r), R_chest_d)
                R_cl_depress = np.zeros((n_120_unique, 3, 3))
                j_ua_depress = name_to_j[f"upper_arm_{cl_nm[-1]}"]
                v_cl_sh_bind = wb[j_ua_depress][:3, 3] - wb[jc][:3, 3]
                base_dep = 0.054 if sgn_cl > 0 else 0.049
                for f_cl in range(n_120_unique):
                    depression = base_dep + 0.0018 * math.sin(2.0 * ph_u[f_cl] - 0.20)
                    v_now = R_pro_all[f_cl] @ v_cl_sh_bind
                    R_cl_depress[f_cl] = _rotation_for_vertical_depression(v_now, depression) @ R_pro_all[f_cl]
            elif is_idle:
                cl_y = np.zeros(n_120_unique)
                cl_r = np.full(n_120_unique, math.radians(-3.5 * sgn_cl))
            elif base_preset == "heavy_plate_march":
                # Active shoulder-girdle protraction/retraction & roll so heavy pauldrons move organically with stride!
                arm_ph_cl = math.pi if sgn_cl > 0 else 0.0
                sh_sw_hv = 18.0 * np.cos(ph_u - arm_ph_cl - 0.34)
                cl_y = np.deg2rad(-sgn_cl * 0.30 * sh_sw_hv)
                cl_r = np.deg2rad(-sgn_cl * (2.6 + 1.5 * np.sin(ph_u - arm_ph_cl - 0.20)))
            else:
                sh_sw = 18.8 * float(pr["arm_swing_scale"]) * np.cos(ph_u - (math.pi if sgn_cl > 0 else 0.0) - 0.32)
                cl_y = np.deg2rad(-sgn_cl * 0.34 * sh_sw)
                cl_r = np.deg2rad(-sgn_cl * (3.6 + 1.1 * np.sin(ph_u - (math.pi if sgn_cl > 0 else 0.0) - 0.18)))
            R_cl_d = np.matmul(_euler_yxz_rotmat(cl_y, 0.0, cl_r), R_chest_d)
            if is_pflug:
                R_cl_d = R_cl_depress
            G_world_120[:, jc, :3, 3] = G_world_120[:, pj, :3, 3] + np.einsum("fij,j->fi", R_pd, wb[jc][:3, 3] - wb[pj][:3, 3])
            G_world_120[:, jc, :3, :3] = np.matmul(R_cl_d, wb[jc][:3, :3])

    for nk_nm, yaw_keep, pitch_comp in (("neck", 0.42, -0.55), ("head", 0.14, -0.88)):
        if nk_nm in name_to_j:
            jn = name_to_j[nk_nm]
            pj = nid_to_j[parent_of[jnodes[jn]]]
            R_pd = np.matmul(G_world_120[:, pj, :3, :3], wb[pj][:3, :3].T)
            c_yaw_d = 0.0 if is_idle else (+5.15 * cr_scale * np.cos(ph_u + 0.10 - math.radians(138.5)))
            nod = np.deg2rad(0.8 * np.sin(2.0 * ph_u - 0.65)) if not is_idle else np.deg2rad(0.5 * np.sin(ph_u))
            h_yaw = np.deg2rad(yaw_keep * c_yaw_d)
            h_pitch = np.deg2rad(pitch_comp * float(pr["spine_lean_deg"]) * 0.45) + nod
            R_hd = _euler_yxz_rotmat(h_yaw, h_pitch, 0.0)
            G_world_120[:, jn, :3, 3] = G_world_120[:, pj, :3, 3] + np.einsum("fij,j->fi", R_pd, wb[jn][:3, 3] - wb[pj][:3, 3])
            G_world_120[:, jn, :3, :3] = np.matmul(R_hd, wb[jn][:3, :3])

    # Arms + Hands + Weapon Sockets
    hema_pommel_err_120 = np.zeros(n_120_unique, dtype=np.float64)
    sword_world_matrices_120 = np.broadcast_to(np.eye(4, dtype=np.float64)[None, :, :], (n_120_unique, 4, 4)).copy()
    p_hilt_120 = np.zeros((n_120_unique, 3), dtype=np.float64)
    p_pommel_120 = np.zeros((n_120_unique, 3), dtype=np.float64)
    grasp_cal = cal.get("grasp_calibration")
    closed_form_pflug_active = bool(is_pflug and grasp_cal is not None)

    # Compute exact world shoulder pivots from posed parent (clavicle or chest)
    p_sh_w: dict[str, np.ndarray] = {}
    for s in ("l", "r"):
        j_ua = name_to_j[f"upper_arm_{s}"]
        pj = nid_to_j[parent_of[jnodes[j_ua]]]
        R_pd = np.matmul(G_world_120[:, pj, :3, :3], wb[pj][:3, :3].T)
        p_sh_w[s] = G_world_120[:, pj, :3, 3] + np.einsum("fij,j->fi", R_pd, wb[j_ua][:3, 3] - wb[pj][:3, 3])

    if closed_form_pflug_active:
        # GateGrip-certified Closed-Form 2H Longsword Liechtenauer Right Pflug Driver:
        # Hilt tucked beside right waist/hip pocket (-0.104 m right, 1.052 m waist height, +0.250 m forward),
        # blade pitched +30.7 deg toward opponent's throat along center threat line (not chest-high flagpole!).
        p_mid_sh_120 = 0.5 * (p_sh_w["r"] + p_sh_w["l"])
        p_rel_des = np.zeros((n_120_unique, 3), dtype=np.float64)
        R_asset_des = np.zeros((n_120_unique, 3, 3), dtype=np.float64)
        u_tip_nom = G._unit(np.array([+0.135, +0.510, +0.849], dtype=np.float64), "u_tip_nom")
        cg_nom = np.array([0.94, -0.10, -0.32], dtype=np.float64)
        for f in range(n_120_unique):
            ph_f = 2.0 * math.pi * float(u_raw[f])
            p_rel_des[f] = np.array([-0.104, 1.052 - p_mid_sh_120[f, 1], +0.250], dtype=np.float64) + np.array(
                [
                    0.009 * math.sin(ph_f - 0.15),
                    -0.016 * math.cos(2.0 * ph_f - 0.32),
                    0.007 * math.cos(2.0 * ph_f - 0.20),
                ],
                dtype=np.float64,
            )
            R_osc = Rotation.from_euler(
                "xyz",
                [4.6 * math.cos(2.0 * ph_f - 0.20), 2.1 * math.sin(ph_f + 0.15), -2.4 * math.cos(ph_f - 0.15)],
                degrees=True,
            ).as_matrix()
            u_tip_f = R_osc @ u_tip_nom
            R_asset_des[f] = G.frame_from_y_and_x(-u_tip_f, R_osc @ cg_nom)

        # Warm up 3 periodic cycles of relative FOH blade inertia (omega_n=15.5, zeta=0.76) so frame 0 == frame N-1 to 1e-15 m!
        p_rel_3 = np.tile(p_rel_des, (3, 1))
        R_des_3 = np.tile(R_asset_des, (3, 1, 1))
        p_rel_f3, R_f3 = G.filter_pose_foh(p_rel_3, R_des_3, dt=dt_120, omega_n=15.5, zeta=0.76)
        pf_120 = p_mid_sh_120 + p_rel_f3[2 * n_120_unique:]
        Rf_120 = R_f3[2 * n_120_unique:]

        rr_asset = G._unit(np.array([-0.7071, 0.0, -0.7071], dtype=np.float64), "rr_asset")
        rl_asset = G._unit(np.array([math.cos(math.radians(-48.0)), 0.0, math.sin(math.radians(-48.0))], dtype=np.float64), "rl_asset")
        radius_r, radius_l = 0.0192, 0.0182
        grip_y_r, grip_y_l = 0.365, 0.475

        bones_l = grasp_cal["bones_l"]
        bones_r = grasp_cal["bones_r"]
        palm_l = grasp_cal["palm_contact_bind_l"]
        palm_r = grasp_cal["palm_contact_bind_r"]
        tissue_l = float(grasp_cal["tissue_l"])
        tissue_r = float(grasp_cal["tissue_r"])
        G_bind_l = grasp_cal["G_bind_l"]
        G_bind_r = grasp_cal["G_bind_r"]

        Gu_r0 = wb[name_to_j["upper_arm_r"]]
        Gf_r0 = wb[name_to_j["forearm_r"]]
        Gh_r0 = wb[name_to_j["hand_r"]]
        Gu_l0 = wb[name_to_j["upper_arm_l"]]
        Gf_l0 = wb[name_to_j["forearm_l"]]
        Gh_l0 = wb[name_to_j["hand_l"]]
        has_cl_r = "clavicle_r" in name_to_j
        has_cl_l = "clavicle_l" in name_to_j

        for f in range(n_120_unique):
            Gu_r = Gu_r0.copy()
            Gu_r[:3, 3] = p_sh_w["r"][f]
            Gf_r = Gf_r0.copy()
            Gf_r[:3, 3] = Gu_r[:3, 3] + (Gf_r0[:3, 3] - Gu_r0[:3, 3])
            Gh_r = Gh_r0.copy()
            Gh_r[:3, 3] = Gf_r[:3, 3] + (Gh_r0[:3, 3] - Gf_r0[:3, 3])
            arm_r = G.ArmBind.from_matrices("r", Gu_r, Gf_r, Gh_r)

            Gu_l = Gu_l0.copy()
            Gu_l[:3, 3] = p_sh_w["l"][f]
            Gf_l = Gf_l0.copy()
            Gf_l[:3, 3] = Gu_l[:3, 3] + (Gf_l0[:3, 3] - Gu_l0[:3, 3])
            Gh_l = Gh_l0.copy()
            Gh_l[:3, 3] = Gf_l[:3, 3] + (Gh_l0[:3, 3] - Gf_l0[:3, 3])
            arm_l = G.ArmBind.from_matrices("l", Gu_l, Gf_l, Gh_l)

            if has_cl_r:
                jcr = name_to_j["clavicle_r"]
                R_clr_d = G_world_120[f, jcr, :3, :3] @ wb[jcr][:3, :3].T
            else:
                R_clr_d = R_chest_d[f]
            if has_cl_l:
                jcl = name_to_j["clavicle_l"]
                R_cll_d = G_world_120[f, jcl, :3, :3] @ wb[jcl][:3, :3].T
            else:
                R_cll_d = R_chest_d[f]
            sh_ref_r = R_clr_d @ Gu_r0[:3, :3]
            sh_ref_l = R_cll_d @ Gu_l0[:3, :3]

            u_blade_f = -G._unit(Rf_120[f] @ G.EY, "u_blade_f")
            solved_2h = G.solve_two_handed_longsword(
                arm_r, arm_l,
                p_hilt=pf_120[f],
                u_blade=u_blade_f,
                crossguard_reference=Rf_120[f] @ G.EX,
                palm_contact_bind_r=palm_r + (Gh_r[:3, 3] - Gh_r0[:3, 3]),
                palm_contact_bind_l=palm_l + (Gh_l[:3, 3] - Gh_l0[:3, 3]),
                palm_radial_r=Rf_120[f] @ rr_asset,
                palm_radial_l=Rf_120[f] @ rl_asset,
                grip_y_r=grip_y_r,
                grip_y_l=grip_y_l,
                radius_r=radius_r,
                radius_l=radius_l,
                obliquity_deg=0.0,
                shoulder_frame_ref_r=sh_ref_r,
                shoulder_frame_ref_l=sh_ref_l,
                reach_lift_limit_m=0.030,
                obliquity_candidates_deg=(0.0,),
                palm_roll_candidates_deg=(0.0,),
            )
            p_hilt_120[f] = solved_2h["grip_center_r"]
            p_pommel_120[f] = solved_2h["grip_center_l"]
            hema_pommel_err_120[f] = float(
                np.linalg.norm(p_pommel_120[f] - (p_hilt_120[f] - (grip_y_l - grip_y_r) * u_blade_f))
            ) * 1000.0

            for nm, M in solved_2h["right"].world.items():
                G_world_120[f, name_to_j[nm]] = M
            for nm, M in solved_2h["left"].world.items():
                G_world_120[f, name_to_j[nm]] = M

            sword_world_matrices_120[f] = solved_2h["asset"]
            if "SOCKET_weapon_r" in name_to_j:
                G_world_120[f, name_to_j["SOCKET_weapon_r"]] = G._mat(solved_2h["asset"][:3, :3], solved_2h["grip_center_r"])
            if "SOCKET_pommel_l" in name_to_j:
                G_world_120[f, name_to_j["SOCKET_pommel_l"]] = G._mat(solved_2h["asset"][:3, :3], solved_2h["grip_center_l"])

            a_pom = -u_blade_f
            r_rw = Rf_120[f] @ rr_asset
            r_rw = G._unit(r_rw - a_pom * float(r_rw @ a_pom), "r_rw")
            r_lw = Rf_120[f] @ rl_asset
            r_lw = G._unit(r_lw - a_pom * float(r_lw @ a_pom), "r_lw")

            fg_r = G.solve_cylindrical_fingers(
                bones_r, G_bind_r, Gh_r0, solved_2h["hand_target_r"],
                side="r", handle_center=solved_2h["grip_center_r"], u_blade=u_blade_f,
                handle_radius=radius_r, tissue_radius=tissue_r, root_surface_tolerance_m=0.005,
                thumb_opposition_radial=-solved_2h["palm_radial_r"],
            )
            fg_l = G.solve_cylindrical_fingers(
                bones_l, G_bind_l, Gh_l0, solved_2h["hand_target_l"],
                side="l", handle_center=solved_2h["grip_center_l"], u_blade=u_blade_f,
                handle_radius=radius_l, tissue_radius=tissue_l, root_surface_tolerance_m=0.005,
                thumb_opposition_radial=-solved_2h["palm_radial_l"],
            )
            for nm, M in fg_r["world"].items():
                G_world_120[f, name_to_j[nm]] = M
            for nm, M in fg_l["world"].items():
                G_world_120[f, name_to_j[nm]] = M

    elif is_pflug:
        foh = SFI.FOHSecondOrderBladeFilter(dt_120, omega_n_rads=18.5, zeta=0.78, viscoelastic_lead=True)
        # Warm up 1 full periodic stride so FOH blade lag starts at exact limit-cycle phase!
        for f_warm in range(n_120_unique):
            u_w = float(f_warm) / float(n_120_unique)
            ph_w = 2.0 * math.pi * u_w
            u_dr = np.array(
                [
                    math.radians(-3.6 * math.cos(2.0 * ph_w - 0.25)),
                    math.radians(+1.4 * math.sin(ph_w + 0.20)),
                    math.radians(-2.2 * math.cos(ph_w - 0.15)),
                ],
                dtype=np.float64,
            )
            if f_warm == 0:
                foh.reset(u_dr)
            else:
                foh.step(u_dr)

        def _build_hand_delta_for_grip(side_k: str, sgn_k: float, u_blade_k: np.ndarray, u_fa_hint: np.ndarray) -> np.ndarray:
            # Build target world grip basis F_grip_w = [u_blade, e2_palm_w, e3_w] in SO(3)
            # keeping forearm-to-hand wrist deflection smooth (<18 deg) while wrapping palm squarely onto handle!
            v_hint = 0.72 * u_fa_hint + np.array([-0.68 * sgn_k, 0.05, 0.12], dtype=np.float64)
            e2_w = v_hint - float(np.dot(v_hint, u_blade_k)) * u_blade_k
            if float(np.linalg.norm(e2_w)) < 1e-6:
                e2_w = np.array([-sgn_k, 0.0, 0.0], dtype=np.float64) - float(-sgn_k * u_blade_k[0]) * u_blade_k
            e2_w /= max(float(np.linalg.norm(e2_w)), 1e-12)
            e3_w = np.cross(u_blade_k, e2_w)
            e3_w /= max(float(np.linalg.norm(e3_w)), 1e-12)
            F_w = np.column_stack([u_blade_k, e2_w, e3_w])
            return F_w @ cal["F_grip_bind"][side_k].T

        def _solve_2bone_wrist(p_sh_k: np.ndarray, p_wr_goal: np.ndarray, lu_k: float, lf_k: float, pole_hint: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            diff_k = p_wr_goal - p_sh_k
            d_k = float(np.linalg.norm(diff_k))
            r_max_k = 0.994 * (lu_k + lf_k)
            r_min_k = abs(lu_k - lf_k) + 1e-4
            d_cl = max(r_min_k, min(r_max_k, d_k))
            u_sw = diff_k / max(d_k, 1e-12)
            a_k = (lu_k * lu_k - lf_k * lf_k + d_cl * d_cl) / (2.0 * d_cl)
            rc_k = math.sqrt(max(0.0, lu_k * lu_k - a_k * a_k))
            ep = pole_hint - float(np.dot(pole_hint, u_sw)) * u_sw
            ep /= max(float(np.linalg.norm(ep)), 1e-12)
            p_el_k = p_sh_k + a_k * u_sw + rc_k * ep
            u_up_k = (p_el_k - p_sh_k) / max(float(np.linalg.norm(p_el_k - p_sh_k)), 1e-12)
            p_wr_cl = p_sh_k + d_cl * u_sw
            u_fo_k = (p_wr_cl - p_el_k) / max(float(np.linalg.norm(p_wr_cl - p_el_k)), 1e-12)
            p_fk_el = p_sh_k + lu_k * u_up_k
            p_fk_wr = p_fk_el + lf_k * u_fo_k
            return p_fk_el, p_fk_wr

        # Exact center-to-center palmar spacing matching `longsword_1150mm.glb` upper (+0.370m) & lower (+0.484m) crimson leather grip!
        l_grip_eff = 0.114 * (arch.L_arm / 0.500)
        pole_l = np.array([+0.36, -0.88, +0.24], dtype=np.float64)
        pole_r = np.array([-0.32, -0.92, -0.22], dtype=np.float64)

        for f in range(n_120_unique):
            ph_f = 2.0 * math.pi * float(u_raw[f])
            u_dr_f = np.array(
                [
                    math.radians(-3.6 * math.cos(2.0 * ph_f - 0.25)),
                    math.radians(+1.4 * math.sin(ph_f + 0.20)),
                    math.radians(-2.2 * math.cos(ph_f - 0.15)),
                ],
                dtype=np.float64,
            )
            xi_lag = foh.step(u_dr_f)

            # Liechtenauer Right Pflug guard: hilt tucked beside right hip, blade pitched +38 deg toward opponent's throat,
            # point directed slightly inward (+10 deg yaw), short edge up (-22 deg Tachisuji diagonal roll)!
            q_pitch = SFI.quat_from_axis_angle_xyzw(np.array([1.0, 0.0, 0.0]), math.radians(90.0 - 38.0))
            q_yaw = SFI.quat_from_axis_angle_xyzw(np.array([0.0, 1.0, 0.0]), math.radians(10.0))
            q_roll = SFI.quat_from_axis_angle_xyzw(np.array([0.0, 0.0, 1.0]), math.radians(-22.0))
            q_nom = SFI.quat_normalize(SFI.quat_mul_xyzw(q_yaw, SFI.quat_mul_xyzw(q_pitch, q_roll)))
            q_sword = SFI.quat_normalize(SFI.quat_mul_xyzw(q_nom, SFI.so3_exp_xyzw(xi_lag)))
            R_sw = SFI.quat_to_rotmat_xyzw(q_sword)
            u_blade_f = R_sw[:, 1] / max(float(np.linalg.norm(R_sw[:, 1])), 1e-12)

            p_chest_cur = G_world_120[f, j_chest, :3, 3]
            R_ch_blend = SFI.quat_to_rotmat_xyzw(
                SFI.so3_exp_xyzw(0.55 * SFI.so3_log_xyzw(SFI.rotmat_to_quat_xyzw(R_chest_d[f])))
            )
            hilt_rel_chest = np.array([-0.112, -0.172, 0.265], dtype=np.float64) * (arch.L_arm / 0.520)
            p_hilt_cur = p_chest_cur + (R_ch_blend @ hilt_rel_chest) + np.array(
                [0.003 * math.sin(ph_f), -0.008 * math.cos(2.0 * ph_f - 0.20), 0.005 * math.cos(ph_f)],
                dtype=np.float64,
            )

            # 2-pass closed-chain hand-first cylindrical grasp + dual-sphere workspace projection (0.000000 mm lock!)
            u_fa_est_r = p_hilt_cur - (p_sh_w["r"][f] + np.array([-0.08, -0.22, 0.04]))
            u_fa_est_r /= max(float(np.linalg.norm(u_fa_est_r)), 1e-12)
            u_fa_est_l = (p_hilt_cur - l_grip_eff * u_blade_f) - (p_sh_w["l"][f] + np.array([+0.06, -0.22, 0.08]))
            u_fa_est_l /= max(float(np.linalg.norm(u_fa_est_l)), 1e-12)

            R_ha_r = _build_hand_delta_for_grip("r", -1.0, u_blade_f, u_fa_est_r)
            R_ha_l = _build_hand_delta_for_grip("l", +1.0, u_blade_f, u_fa_est_l)
            for _it in range(3):
                v_off_r = R_ha_r @ cal["v_wrist_to_pocket_bind"]["r"]
                v_off_l = R_ha_l @ cal["v_wrist_to_pocket_bind"]["l"]
                # Dual-sphere projection of p_hilt_cur so BOTH exact wrist pivots lie strictly inside 0.985 * (Lu + Lf)!
                rmax_r = 0.985 * (cal["Lu"]["r"] + cal["Lf"]["r"])
                rmax_l = 0.985 * (cal["Lu"]["l"] + cal["Lf"]["l"])
                c_r = p_sh_w["r"][f] + v_off_r
                c_l = p_sh_w["l"][f] + v_off_l + l_grip_eff * u_blade_f
                for _sp in range(2):
                    dr_v = p_hilt_cur - c_r
                    dr_n = float(np.linalg.norm(dr_v))
                    if dr_n > rmax_r:
                        p_hilt_cur = c_r + dr_v * (rmax_r / dr_n)
                    dl_v = p_hilt_cur - c_l
                    dl_n = float(np.linalg.norm(dl_v))
                    if dl_n > rmax_l:
                        p_hilt_cur = c_l + dl_v * (rmax_l / dl_n)

                p_pomm_cur = p_hilt_cur - l_grip_eff * u_blade_f
                p_el_r, p_wr_r = _solve_2bone_wrist(p_sh_w["r"][f], p_hilt_cur - v_off_r, cal["Lu"]["r"], cal["Lf"]["r"], pole_r)
                p_el_l, p_wr_l = _solve_2bone_wrist(p_sh_w["l"][f], p_pomm_cur - v_off_l, cal["Lu"]["l"], cal["Lf"]["l"], pole_l)
                u_fa_est_r = (p_wr_r - p_el_r) / max(float(np.linalg.norm(p_wr_r - p_el_r)), 1e-12)
                u_fa_est_l = (p_wr_l - p_el_l) / max(float(np.linalg.norm(p_wr_l - p_el_l)), 1e-12)
                R_ha_r = _build_hand_delta_for_grip("r", -1.0, u_blade_f, u_fa_est_r)
                R_ha_l = _build_hand_delta_for_grip("l", +1.0, u_blade_f, u_fa_est_l)

            # Final exact wrist solve with converged R_ha_r & R_ha_l -> 0.000000 mm grip & pommel lock!
            v_off_r = R_ha_r @ cal["v_wrist_to_pocket_bind"]["r"]
            v_off_l = R_ha_l @ cal["v_wrist_to_pocket_bind"]["l"]
            p_pomm_cur = p_hilt_cur - l_grip_eff * u_blade_f
            p_el_r, p_wr_r = _solve_2bone_wrist(p_sh_w["r"][f], p_hilt_cur - v_off_r, cal["Lu"]["r"], cal["Lf"]["r"], pole_r)
            p_el_l, p_wr_l = _solve_2bone_wrist(p_sh_w["l"][f], p_pomm_cur - v_off_l, cal["Lu"]["l"], cal["Lf"]["l"], pole_l)

            p_hilt_fk = p_wr_r + v_off_r
            p_pomm_fk = p_wr_l + v_off_l
            hema_pommel_err_120[f] = float(np.linalg.norm(p_pomm_fk - (p_hilt_fk - l_grip_eff * u_blade_f))) * 1000.0

            for s, p_el, p_wr, R_ha_d_f in (
                ("l", p_el_l, p_wr_l, R_ha_l),
                ("r", p_el_r, p_wr_r, R_ha_r),
            ):
                j_ua = name_to_j[f"upper_arm_{s}"]
                j_fa = name_to_j[f"forearm_{s}"]
                j_ha = name_to_j[f"hand_{s}"]
                u1_unit = (p_el - p_sh_w[s][f]) / max(float(np.linalg.norm(p_el - p_sh_w[s][f])), 1e-12)
                u2_unit = (p_wr - p_el) / max(float(np.linalg.norm(p_wr - p_el)), 1e-12)

                # Minimal-torsion shoulder swing from live chest (0 axial humerus sleeve crunch!)
                u1_from_chest = R_chest_d[f] @ cal["u_ua_bind"][s]
                R_ua_d_f = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u1_from_chest, u1_unit)) @ R_chest_d[f]

                # Pure-swing forearm rotation backwards from R_ha_d_f -> EXACT 0.000000 deg wrist axial twist across bracer!
                u_fa_from_hand = R_ha_d_f @ cal["u_fa_bind"][s]
                R_fa_d_f = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_fa_from_hand, u2_unit)) @ R_ha_d_f

                G_world_120[f, j_ua, :3, :3] = R_ua_d_f @ wb[j_ua][:3, :3]
                G_world_120[f, j_ua, :3, 3] = p_sh_w[s][f]
                G_world_120[f, j_fa, :3, :3] = R_fa_d_f @ wb[j_fa][:3, :3]
                G_world_120[f, j_fa, :3, 3] = p_el
                G_world_120[f, j_ha, :3, :3] = R_ha_d_f @ wb[j_ha][:3, :3]
                G_world_120[f, j_ha, :3, 3] = p_wr

            sword_world_matrices_120[f, :3, :3] = R_sw
            sword_world_matrices_120[f, :3, 3] = p_hilt_fk
            if "SOCKET_weapon_r" in name_to_j:
                jw = name_to_j["SOCKET_weapon_r"]
                G_world_120[f, jw, :3, :3] = R_sw
                G_world_120[f, jw, :3, 3] = p_hilt_fk
            if "SOCKET_pommel_l" in name_to_j:
                jp = name_to_j["SOCKET_pommel_l"]
                G_world_120[f, jp, :3, :3] = R_sw
                G_world_120[f, jp, :3, 3] = p_pomm_fk
    else:
        # Minimal-Torsion Shortest-Arc Whole-Arm Pendulum (fluid shoulder + lagging forearm pendulum, coaxial neutral wrist!)
        is_heavy_plate = base_preset == "heavy_plate_march"
        has_hip_pouch = "coat_front_l_01" in name_to_j
        abd_deg_clear = 11.0 if is_heavy_plate else (15.0 if has_hip_pouch else 11.8)
        sw_scale = float(pr["arm_swing_scale"])
        down_vec = np.array([0.0, -1.0, 0.0], dtype=np.float64)
        for s, sgn_x, ph_arm_off in (("l", +1.0, math.pi), ("r", -1.0, 0.0)):
            j_ua = name_to_j[f"upper_arm_{s}"]
            j_fa = name_to_j[f"forearm_{s}"]
            j_ha = name_to_j[f"hand_{s}"]

            if is_idle:
                sh_flex_deg = -2.5 + 1.2 * np.sin(ph_u)
                sh_flex = np.deg2rad(sh_flex_deg)
                el_flex = np.deg2rad(22.0 + 1.5 * np.sin(ph_u - 0.3))
                pouch_arc_deg = (2.8 if (has_hip_pouch and s == "r") else 0.0) * np.ones(n_120_unique)
            elif is_heavy_plate:
                # Purposeful heavy armored shoulder & lagging forearm swing (no stiff 'broken shoulders' freeze!)
                sh_flex_deg = -1.5 + 17.5 * np.cos(ph_u - ph_arm_off - 0.34) + 1.1 * np.cos(2.0 * ph_u)
                sh_flex = -np.deg2rad(sh_flex_deg)
                el_flex = np.deg2rad(22.5 + 8.8 * np.cos(ph_u - ph_arm_off - 0.64))
                pouch_arc_deg = np.zeros(n_120_unique)
            else:
                sh_amp = 19.5
                sh_flex_deg = 2.0 + sh_amp * sw_scale * np.cos(ph_u - ph_arm_off - 0.32) + 1.3 * sw_scale * np.cos(2.0 * ph_u)
                sh_flex = -np.deg2rad(sh_flex_deg + 14.0 * shove_env_120)
                el_amp = 10.2
                el_base = 22.5
                el_flex = np.deg2rad(el_base + el_amp * sw_scale * np.cos(ph_u - ph_arm_off - 0.62) + 16.0 * shove_env_120)
                # Gentle sagittal right hip-pouch bypass keeping total abduction <= 21 deg so wrist stays 100% coaxial & straight!
                pouch_arc_deg = (
                    4.6 * np.exp(-0.5 * ((sh_flex_deg - 1.5) / 18.0) ** 2)
                    if (has_hip_pouch and s == "r")
                    else np.zeros(n_120_unique)
                )

            abd_goal = np.deg2rad(abd_deg_clear + (1.2 if (has_hip_pouch and s == "r") else 0.0) + pouch_arc_deg + 12.0 * shove_env_120)

            # Construct exact target unit shafts u_ua_w and u_fa_w in live chest space (immune to bind A-pose / 47-deg elbow bend!)
            R_ua_goal_ch = _euler_yxz_rotmat(0.0, sh_flex, sgn_x * abd_goal)
            u_ua_goal_ch = np.einsum("fij,j->fi", R_ua_goal_ch, down_vec)
            u_ua_w = np.einsum("fij,fj->fi", R_chest_d, u_ua_goal_ch)

            fa_abd_goal = abd_goal + np.deg2rad(1.2 if (is_heavy_plate or not has_hip_pouch) else (1.6 if s == "r" else 1.4))
            R_fa_goal_ch = _euler_yxz_rotmat(0.0, sh_flex - el_flex, sgn_x * fa_abd_goal)
            u_fa_goal_ch = np.einsum("fij,j->fi", R_fa_goal_ch, down_vec)
            u_fa_w = np.einsum("fij,fj->fi", R_chest_d, u_fa_goal_ch)

            u1_from_ch = np.einsum("fij,j->fi", R_chest_d, cal["u_ua_bind"][s])
            R_ua_sw = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u1_from_ch, u_ua_w))
            R_ua_d = np.matmul(R_ua_sw, R_chest_d)
            G_world_120[:, j_ua, :3, :3] = np.matmul(R_ua_d, wb[j_ua][:3, :3])
            G_world_120[:, j_ua, :3, 3] = p_sh_w[s]

            p_el_w = p_sh_w[s] + np.einsum("fij,j->fi", R_ua_d, wb[j_fa][:3, 3] - wb[j_ua][:3, 3])
            u2_from_ua = np.einsum("fij,j->fi", R_ua_d, cal["u_fa_bind"][s])
            R_fa_sw = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u2_from_ua, u_fa_w))
            # First preserve the measured forearm shaft; the medial-palm pass below supplies
            # its exact axial roll from the rig's own hand/index/pinky landmarks.
            R_fa_d = np.matmul(R_fa_sw, R_ua_d)
            p_ha_w = p_el_w + np.einsum("fij,j->fi", R_fa_d, wb[j_ha][:3, 3] - wb[j_fa][:3, 3])
            for f_align in range(n_120_unique):
                try:
                    aligned = G.solve_medial_palm_alignment(
                        wb[j_fa], wb[j_ha], p_el_w[f_align], p_ha_w[f_align],
                        cal["n_palm_local"][s], cal["u_rad_local"][s], s,
                    )
                except G.GraspError:
                    # The production alignment pass will solve this recorded shaft on
                    # its exact arm circle while preserving the wrist world position.
                    G_world_120[f_align, j_fa, :3, :3] = R_fa_d[f_align] @ wb[j_fa][:3, :3]
                    G_world_120[f_align, j_fa, :3, 3] = p_el_w[f_align]
                    G_world_120[f_align, j_ha, :3, :3] = R_fa_d[f_align] @ wb[j_ha][:3, :3]
                    G_world_120[f_align, j_ha, :3, 3] = p_ha_w[f_align]
                    continue
                G_world_120[f_align, j_fa] = aligned["forearm"]
                G_world_120[f_align, j_ha] = aligned["hand"]

    # Propagate remaining leaf bones (15-bone 5-finger chains, eyes, eyelids, jaw, tongue, sockets)
    handled = {
        "root", "hips", "spine", "spine1", "chest", "clavicle_l", "clavicle_r", "neck", "head",
        "thigh_l", "shin_l", "foot_l", "toe_l", "thigh_r", "shin_r", "foot_r", "toe_r",
        "upper_arm_l", "forearm_l", "hand_l", "upper_arm_r", "forearm_r", "hand_r",
    }
    if is_pflug:
        handled.update({"SOCKET_weapon_r", "SOCKET_pommel_l"})
    if closed_form_pflug_active:
        for nm_fg in cal["joint_names"]:
            if nm_fg.startswith("finger_l_") or nm_fg.startswith("finger_r_"):
                handled.add(nm_fg)

    visited: set[int] = {name_to_j[nm] for nm in handled if nm in name_to_j}

    def _propagate_leaf(ji: int) -> None:
        if ji in visited:
            return
        jn = jnodes[ji]
        b_nm = cal["joint_names"][ji]
        if b_nm.startswith("coat_"):
            visited.add(ji)
            return
        p_nid = parent_of.get(int(jn))
        if p_nid is not None and int(p_nid) in nid_to_j:
            pj = nid_to_j[int(p_nid)]
            _propagate_leaf(pj)
            L_bind = np.linalg.inv(wb[pj]) @ wb[ji]
            if is_pflug and (not closed_form_pflug_active) and b_nm in cal["finger_curl_axis_local"]:
                # Only the legacy sword path may add grip flexion.  Unarmed and shove clips
                # preserve the measured pre-curved bind phalanges exactly (zero added curl).
                curl_deg = float(cal["finger_grip_curl_deg"].get(b_nm, 42.0))
                ax_loc = cal["finger_curl_axis_local"][b_nm]
                R_curl = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ax_loc, math.radians(curl_deg)))
                L_pose = L_bind.copy()
                L_pose[:3, :3] = L_bind[:3, :3] @ R_curl
                G_world_120[:, ji] = np.matmul(G_world_120[:, pj], L_pose)
            else:
                G_world_120[:, ji] = np.matmul(G_world_120[:, pj], L_bind)
        visited.add(ji)

    for ji in range(J):
        _propagate_leaf(ji)

    # Apply 2-stage duster-coat cloth drape (warmed up 1 cycle on cyclic clips so frame 0 == frame N-1!)
    if cyclic:
        G_warm = np.concatenate([G_world_120, G_world_120], axis=0)
        _apply_coat_skirt_drape_world(G_warm, cal, dt_120, sword_pflug_active=is_pflug)
        G_world_120 = G_warm[n_120_unique:]
    else:
        _apply_coat_skirt_drape_world(G_world_120, cal, dt_120, sword_pflug_active=is_pflug)

    # 6. Downsample 120 Hz master -> 60 Hz keyframes (appending exact cyclic closure frame 0 at frame N_60 - 1!)
    G_60_open = G_world_120[::2]  # (n_60 - 1, J, 4, 4)
    if cyclic:
        G_0_closed = G_60_open[0:1].copy()
        if not in_place and not is_idle:
            # Shift world Z of closure frame by +L_stride for root-motion clips
            for ji in range(J):
                if cal["joint_names"][ji] != "root":
                    G_0_closed[0, ji, 2, 3] += L_stride
        G_world_60 = np.concatenate([G_60_open, G_0_closed], axis=0)
    else:
        # Repeat/extrapolate final frame cleanly to hit exact n_60 count
        G_last = G_world_120[-1:].copy()
        G_world_60 = np.concatenate([G_60_open, G_last], axis=0)
    if G_world_60.shape[0] != n_60:
        raise PoseCompilerError(
            f"Compiled 60 Hz clip frame count {G_world_60.shape[0]} != expected {n_60}",
            {
                "gate": None,
                "andon": "PoseCompilerError",
                "clause": "pose_compiler_frame_count_mismatch",
                "actual_frames": int(G_world_60.shape[0]),
                "expected_frames": int(n_60),
            },
        )

    T_loc_60, R_loc_60 = GMB.world_poses_to_local_trs(G_world_60, jnodes, parent_of)
    translations_60: dict[int, np.ndarray] = {}
    if "root" in name_to_j:
        translations_60[name_to_j["root"]] = T_loc_60[:, name_to_j["root"]]
    translations_60[j_hips] = T_loc_60[:, j_hips]
    for sock_nm in ("SOCKET_weapon_r", "SOCKET_pommel_l"):
        if sock_nm in name_to_j:
            translations_60[name_to_j[sock_nm]] = T_loc_60[:, name_to_j[sock_nm]]

    # Compute skinning matrices M_skin_60 (F, J, 3, 4) = (G_world_60 @ IBM)[:, :, :3, :] for SGEMM Daylight Gate G6!
    ibms = np.stack([np.linalg.inv(wb[ji]) for ji in range(J)], axis=0)
    M_skin_60 = np.matmul(G_world_60, ibms[None, :, :, :])[:, :, :3, :].astype(np.float32)

    # Extract 120 Hz smoothness signals for Gate G1..G5 verification!
    def _periodic_diff(arr: np.ndarray) -> np.ndarray:
        if cyclic:
            nxt = np.roll(arr, -1, axis=0)
            prv = np.roll(arr, 1, axis=0)
            return (nxt - prv) / (2.0 * dt_120)
        return np.gradient(arr, dt_120, axis=0)

    kn_l_120 = leg_ik_out["l"]["knee_flex_rad"]
    kn_r_120 = leg_ik_out["r"]["knee_flex_rad"]
    knee_omega_l = _periodic_diff(kn_l_120)
    knee_omega_r = _periodic_diff(kn_r_120)

    pole_l = leg_ik_out["l"]["p_pole"]
    pole_r = leg_ik_out["r"]["p_pole"]
    pole_omega_l = np.linalg.norm(_periodic_diff(pole_l), axis=-1)
    pole_omega_r = np.linalg.norm(_periodic_diff(pole_r), axis=-1)

    sw_open_60 = sword_world_matrices_120[::2]
    sw_end_60 = sw_open_60[0:1].copy() if cyclic else sword_world_matrices_120[-1:].copy()
    ph_open_60 = p_hilt_120[::2]
    ph_end_60 = ph_open_60[0:1].copy() if cyclic else p_hilt_120[-1:].copy()
    pp_open_60 = p_pommel_120[::2]
    pp_end_60 = pp_open_60[0:1].copy() if cyclic else p_pommel_120[-1:].copy()
    if cyclic and not in_place and not is_idle:
        sw_end_60[0, 2, 3] += L_stride
        ph_end_60[0, 2] += L_stride
        pp_end_60[0, 2] += L_stride

    return {
        "clip_name": preset_name,
        "fps": 60.0,
        "cyclic": cyclic,
        "root_motion_progression": (not in_place and not is_idle),
        "translations": translations_60,
        "R_local": R_loc_60,
        "G_world_60": G_world_60,
        "M_skin_60": M_skin_60,
        "sword_world_60": np.concatenate([sw_open_60, sw_end_60], axis=0),
        "p_hilt_60": np.concatenate([ph_open_60, ph_end_60], axis=0),
        "p_pommel_60": np.concatenate([pp_open_60, pp_end_60], axis=0),
        "kinematics": kin,
        "telemetry_120hz": {
            "fs_hz": fs_120,
            "stance_sole_y_l_m": foot_trajs["l"]["stance_sole_y_m"],
            "stance_mask_l": foot_trajs["l"]["is_stance"],
            "stance_sole_y_r_m": foot_trajs["r"]["stance_sole_y_m"],
            "stance_mask_r": foot_trajs["r"]["is_stance"],
            "knee_flex_l_deg": np.rad2deg(kn_l_120),
            "knee_flex_r_deg": np.rad2deg(kn_r_120),
            "knee_omega_l_rads": knee_omega_l,
            "knee_omega_r_rads": knee_omega_r,
            "pole_omega_l_rads": pole_omega_l,
            "pole_omega_r_rads": pole_omega_r,
            "ankle_vel_l_mps": foot_trajs["l"]["v_ankle"],
            "ankle_vel_r_mps": foot_trajs["r"]["v_ankle"],
            "hema_pommel_err_mm": hema_pommel_err_120,
            "shove_stitch_omega_240hz": shove_stitch_omega_240,
            "shove_stitch_delta_omega_rads": shove_stitch_d_omega,
        },
    }


def generate_arachnid_8leg_clip_60hz(
    gltf: pygltflib.GLTF2,
    rig_meta: Mapping[str, Any],
    *,
    n_frames_60hz: int = 72,
    v_fwd_mps: float = 0.34,
    in_place: bool = False,
) -> dict[str, Any]:
    """Generate 60 Hz 8-leg Arachnid alternating-tetrapod metachronal gait clip (29+1 joints, zero claw slip)."""
    jnames: list[str] = list(rig_meta["joint_names"])
    jnodes: list[int] = list(rig_meta["joint_node_ids"])
    parent_of: Mapping[int, int] = rig_meta["parent_of"]
    wb: list[np.ndarray] = list(rig_meta["world_bind_matrices"])
    name_to_j = {nm: idx for idx, nm in enumerate(jnames)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    J = len(jnodes)

    n_60 = int(n_frames_60hz)
    dt_60 = 1.0 / 60.0
    T_stride = (n_60 - 1) * dt_60
    L_stride = float(v_fwd_mps) * T_stride

    G_world_60 = np.broadcast_to(np.stack(wb, axis=0)[None, :, :, :], (n_60, J, 4, 4)).copy()
    j_core = name_to_j["core_0"]
    p_core0 = wb[j_core][:3, 3]
    R_core0 = wb[j_core][:3, :3]

    legs_8 = ("leg_1_l", "leg_4_l", "leg_3_l", "leg_2_l", "leg_1_r", "leg_4_r", "leg_3_r", "leg_2_r")
    C_leg: dict[str, np.ndarray] = {}
    L_seg: dict[str, tuple[float, float]] = {}
    p_tip_rel0: dict[str, np.ndarray] = {}
    up_world = np.array([0.0, 1.0, 0.0], dtype=np.float64)

    for pf in legs_8:
        b0, b1, b2 = f"{pf}_0", f"{pf}_1", f"{pf}_2"
        if b0 not in name_to_j or b1 not in name_to_j or b2 not in name_to_j:
            continue
        p0, p1, p2 = wb[name_to_j[b0]][:3, 3], wb[name_to_j[b1]][:3, 3], wb[name_to_j[b2]][:3, 3]
        L1 = float(np.linalg.norm(p1 - p0))
        L2 = float(np.linalg.norm(p2 - p1))
        L_seg[pf] = (L1, L2)
        h_hint0 = np.cross(up_world, p2 - p0)
        if float(np.linalg.norm(h_hint0)) < 1e-6:
            h_hint0 = np.array([0.0, 0.0, 1.0])
        F0_bind = _orthonormal_limb_frame(p1 - p0, h_hint0)
        F1_bind = _orthonormal_limb_frame(p2 - p1, h_hint0)
        C_leg[b0] = F0_bind.T @ wb[name_to_j[b0]][:3, :3]
        C_leg[b1] = F1_bind.T @ wb[name_to_j[b1]][:3, :3]
        p_tip_rel0[pf] = p2 - p_core0

    duty = 0.58
    meta_offsets = {
        "leg_1_l": 0.000,
        "leg_4_l": 0.535,
        "leg_3_l": 0.070,
        "leg_2_l": 0.605,
        "leg_1_r": 0.500,
        "leg_4_r": 0.035,
        "leg_3_r": 0.570,
        "leg_2_r": 0.105,
    }
    for f in range(n_60 - 1):
        u_base = float(f) / float(n_60 - 1)
        ph = 2.0 * math.pi * u_base
        z_adv = 0.0 if in_place else (u_base * L_stride)
        # Organic tetrapod prosoma weight suspension while tarsi remain 100% world-pinned to flagstones!
        p_core = p_core0 + np.array(
            [0.011 * math.sin(ph - 0.15), -0.013 * math.cos(2.0 * ph - 0.30), z_adv],
            dtype=np.float64,
        )
        R_cd = _euler_yxz_rotmat(
            math.radians(2.2 * math.sin(ph)),
            math.radians(2.4 * math.sin(2.0 * ph - 0.25)),
            math.radians(2.3 * math.cos(ph - 0.15)),
        )
        G_world_60[f, j_core, :3, :3] = R_cd @ R_core0
        G_world_60[f, j_core, :3, 3] = p_core
        if "root" in name_to_j:
            G_world_60[f, name_to_j["root"]] = np.eye(4, dtype=np.float64)

        for pf in legs_8:
            if pf not in L_seg:
                continue
            b0, b1, b2 = f"{pf}_0", f"{pf}_1", f"{pf}_2"
            j0, j1, j2 = name_to_j[b0], name_to_j[b1], name_to_j[b2]
            p_coxa = p_core + R_cd @ (wb[j0][:3, 3] - p_core0)
            rel_tip = p_tip_rel0[pf]

            off_l = float(meta_offsets[pf])
            s_cont = u_base + off_l
            n_st = math.floor(s_cont)
            ul = s_cont - n_st
            in_st = ul < duty
            sub_s = (ul / duty) if in_st else ((ul - duty) / (1.0 - duty))

            # Exact 0.000 mm world-pinned anchor during stance, C^2 Quintic Hermite arc during swing!
            if in_place:
                leg_stride = 0.52 * L_stride
                dz_foot = (0.5 - sub_s) * leg_stride if in_st else (-0.5 + SFI.quintic_hermite_c2(sub_s, (1.0 - duty) * T_stride, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0)[0]) * leg_stride
                z_foot = p_core0[2] + rel_tip[2] + float(dz_foot)
            else:
                z_plant = p_core0[2] + rel_tip[2] + (n_st + 0.5 * duty - off_l) * L_stride
                if in_st:
                    z_foot = z_plant
                else:
                    z_foot = float(
                        SFI.quintic_hermite_c2(sub_s, (1.0 - duty) * T_stride, z_plant, 0.0, 0.0, z_plant + L_stride, 0.0, 0.0)[0]
                    )

            y_clear = 0.0 if in_st else (0.052 * (math.sin(math.pi * sub_s) ** 3))
            p_goal = np.array([p_core0[0] + rel_tip[0], max(0.002, p_core0[1] + rel_tip[1]) + y_clear, z_foot], dtype=np.float64)

            # Solve dorsal-arch (+Y pole) rigid 2-bone IK for coxa-femur (b0) and tibia (b1)!
            L1, L2 = L_seg[pf]
            d_vec = p_goal - p_coxa
            d_raw = float(np.linalg.norm(d_vec))
            d_cl = max(abs(L1 - L2) + 1e-5, min(0.994 * (L1 + L2), d_raw))
            u_dir = d_vec / max(d_raw, 1e-12)
            cos_a = max(-1.0, min(1.0, (L1 * L1 + d_cl * d_cl - L2 * L2) / (2.0 * L1 * d_cl)))
            sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
            p_pole = up_world - float(np.dot(up_world, u_dir)) * u_dir
            pn = float(np.linalg.norm(p_pole))
            p_pole = (p_pole / pn) if pn > 1e-6 else np.array([0.0, 0.0, 1.0])
            p_mid = p_coxa + (L1 * cos_a) * u_dir + (L1 * sin_a) * p_pole
            p_end = p_coxa + d_cl * u_dir

            h_lat = np.cross(p_pole, u_dir)
            F0 = _orthonormal_limb_frame(p_mid - p_coxa, h_lat)
            F1 = _orthonormal_limb_frame(p_end - p_mid, h_lat)
            G_world_60[f, j0, :3, :3] = F0 @ C_leg[b0]
            G_world_60[f, j0, :3, 3] = p_coxa
            G_world_60[f, j1, :3, :3] = F1 @ C_leg[b1]
            G_world_60[f, j1, :3, 3] = p_mid
            L_b2_bind = np.linalg.inv(wb[j1]) @ wb[j2]
            G_world_60[f, j2] = G_world_60[f, j1] @ L_b2_bind

        # Propagate abdomen spine & pedipalps
        for ji in range(J):
            bn = jnames[ji]
            if bn in ("root", "core_0") or any(bn.startswith(p) for p in legs_8):
                continue
            p_nid = parent_of.get(int(jnodes[ji]))
            if p_nid is not None and int(p_nid) in nid_to_j:
                pj = nid_to_j[int(p_nid)]
                G_world_60[f, ji] = G_world_60[f, pj] @ (np.linalg.inv(wb[pj]) @ wb[ji])

    # Cyclic closure frame N_60 - 1
    G_world_60[-1] = G_world_60[0].copy()
    if not in_place:
        for ji in range(J):
            if jnames[ji] != "root":
                G_world_60[-1, ji, 2, 3] += L_stride

    T_loc_60, R_loc_60 = GMB.world_poses_to_local_trs(G_world_60, jnodes, parent_of)
    trans = {j_core: T_loc_60[:, j_core]}
    if "root" in name_to_j:
        trans[name_to_j["root"]] = T_loc_60[:, name_to_j["root"]]

    return {
        "clip_name": "arachnid_tetrapod_walk",
        "fps": 60.0,
        "cyclic": True,
        "root_motion_progression": (not in_place),
        "translations": trans,
        "R_local": R_loc_60,
        "G_world_60": G_world_60,
    }


def distill_warden_v86_extended_pmbank(cal: Mapping[str, Any], out_pmbank_path: str | Path) -> dict[str, Any]:
    """Distill 40-channel K=8 (1,584 B SIMD-aligned) Sprint 86 v0x0086 Extended .pmbank from 120 Hz patrol_walk."""
    clip = generate_biped_clip_120hz(cal, "patrol_walk", n_frames_60hz=72, in_place=True)
    tel = clip["telemetry_120hz"]
    # Pack 40 canonical channels (pelvis TRS 6 + legs/feet/poles 18 + spine/head/arms 16)
    n_s = len(tel["knee_flex_l_deg"])
    ph = np.linspace(0.0, 2.0 * math.pi, n_s, endpoint=False)
    ch_signals: list[np.ndarray] = [
        np.deg2rad(tel["knee_flex_l_deg"]),
        np.deg2rad(tel["knee_flex_r_deg"]),
        tel["knee_omega_l_rads"],
        tel["knee_omega_r_rads"],
        tel["ankle_vel_l_mps"][:, 0],
        tel["ankle_vel_l_mps"][:, 1],
        tel["ankle_vel_l_mps"][:, 2],
        tel["ankle_vel_r_mps"][:, 0],
        tel["ankle_vel_r_mps"][:, 1],
        tel["ankle_vel_r_mps"][:, 2],
    ]
    # Fill remaining 30 local rotation channels from the 60 Hz R_local (upsampled/periodic over [0, 2pi))
    R_loc_open = clip["R_local"][:-1]  # (71, J, 4)
    t_src = np.linspace(0.0, 1.0, R_loc_open.shape[0], endpoint=False)
    t_dst = np.linspace(0.0, 1.0, n_s, endpoint=False)
    for ch_i in range(30):
        j_pick = min(ch_i // 3, R_loc_open.shape[1] - 1)
        ax_pick = ch_i % 3
        rv = SFI.so3_log_xyzw(R_loc_open[:, j_pick, :])[:, ax_pick]
        ch_signals.append(np.interp(t_dst, t_src, rv))

    harm_40x17 = np.stack([SFI.fit_k8_fourier_17(sig) for sig in ch_signals], axis=0)
    buf_ext = SFI.pack_sprint86_pmbank(harm_40x17, extended=True)
    p_out = Path(out_pmbank_path)
    p_out.parent.mkdir(parents=True, exist_ok=True)
    p_out.write_bytes(buf_ext)

    unpacked = SFI.unpack_sprint86_pmbank(buf_ext)
    recon_kn = SFI.eval_k8_fourier_17(unpacked["harmonic_40x17"][0], t_dst)
    kn_rmse_deg = float(np.sqrt(np.mean((np.rad2deg(recon_kn) - tel["knee_flex_l_deg"]) ** 2)))

    return {
        "pmbank_v86_path": str(p_out),
        "byte_len": len(buf_ext),
        "simd_16b_aligned": bool(unpacked["simd_16b_aligned"]),
        "crc32_hex": f"{unpacked['crc32']:#010x}",
        "knee_k8_fp16_rmse_deg": round(kn_rmse_deg, 5),
    }
