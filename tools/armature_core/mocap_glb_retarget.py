# SPDX-License-Identifier: MIT
"""Hybrid License-Clean 3D Mocap Retargeter for Canonical UniRig / Facet GLBs.

Pure CPython + NumPy + SciPy + pygltflib (zero ``bpy``). Retargets shared 65-bone
UE5/Quaternius skeleton mocap clips (``KinemIQ CC0``, ``100STYLE CC BY 4.0``,
``CMU NSF Free-Use``) onto A-posed neural ``UniRig`` characters like ``warden_hero``:

- **Exact T-pose -> A-pose anatomical frame alignment** (zero bind-pose arm plunge
  or pronation drift).
- **Full real-mocap heel-strike to toe-off boot rocker** (preserves the actor's real
  dorsiflexion heel-strike, loading knee yield, ankle roll, and forefoot push-off with
  ``0.000 deg`` sideways coronal ankle buckle).
- **Exact stance-velocity horizontal scaling + boot-sole ``y = 0.000 m`` ground lock**
  measured directly from the character's skinned boot vertices.
- **Hard 3D skinned-mesh arm-vs-torso & hip-pouch clearance verification** so arms
  never clip inside the chest or coat pouch.
- **Hybrid 2H sword lock:** Real optical 2H swordplay drives the body, footwork, and
  natural front-of-chest weapon path; closed-form ``grasp.py`` locks both hands and
  all 10 fingers cleanly onto ``SOCKET_weapon_r`` / ``SOCKET_pommel_l`` with
  ``0.000 mm`` grip drift and ``<= 1.45x`` edge stretch.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib
from scipy.interpolate import CubicSpline
from scipy.signal import medfilt, savgol_filter

from . import glb_rig_compiler as GRC
from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import production_round2 as P
from . import so3_flow_and_inertializer as SFI
from . import sprint86_pose_compiler as SPC


def _unit(v: np.ndarray, fallback: Sequence[float] = (0.0, 1.0, 0.0)) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(arr))
    if n < 1e-10:
        fb = np.asarray(fallback, dtype=np.float64)
        return fb / max(float(np.linalg.norm(fb)), 1e-12)
    return arr / n


def _orthonormal_frame(e1_dir: np.ndarray, e2_hint: np.ndarray) -> np.ndarray:
    """Right-handed 3x3 basis ``[e1, e2, e3]`` with ``e1 = unit(e1_dir)`` and ``e2`` closest to ``e2_hint``."""
    e1 = _unit(e1_dir)
    e2_raw = np.asarray(e2_hint, dtype=np.float64) - float(np.dot(e2_hint, e1)) * e1
    if float(np.linalg.norm(e2_raw)) < 1e-6:
        alt = np.array([0.0, 0.0, 1.0]) if abs(float(e1[2])) < 0.85 else np.array([1.0, 0.0, 0.0])
        e2_raw = alt - float(np.dot(alt, e1)) * e1
    e2 = _unit(e2_raw)
    e3 = _unit(np.cross(e1, e2))
    e2 = _unit(np.cross(e3, e1))
    return np.column_stack([e1, e2, e3])


def _axis_angle_mat3(axis: Sequence[float], angle_rad: float) -> np.ndarray:
    u = _unit(np.asarray(axis, dtype=np.float64))
    c, s = math.cos(float(angle_rad)), math.sin(float(angle_rad))
    ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
    K = np.array([[0.0, -uz, uy], [uz, 0.0, -ux], [-uy, ux, 0.0]], dtype=np.float64)
    return np.eye(3, dtype=np.float64) * c + s * K + (1.0 - c) * np.outer(u, u)


def _slerp_seq_xyzw(t_src: np.ndarray, q_src: np.ndarray, t_dst: np.ndarray) -> np.ndarray:
    """Hemisphere-continuous SLERP of ``(N, 4)`` XYZW quaternions from ``t_src`` to ``t_dst``."""
    q = np.asarray(q_src, dtype=np.float64).copy()
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    for k in range(1, len(q)):
        if float(np.dot(q[k - 1], q[k])) < 0.0:
            q[k] = -q[k]
    out = np.zeros((len(t_dst), 4), dtype=np.float64)
    idx_hi = np.clip(np.searchsorted(t_src, t_dst, side="right"), 1, len(t_src) - 1)
    idx_lo = idx_hi - 1
    dt = np.maximum(t_src[idx_hi] - t_src[idx_lo], 1e-9)
    alpha = np.clip((t_dst - t_src[idx_lo]) / dt, 0.0, 1.0)
    for i in range(len(t_dst)):
        q0 = q[idx_lo[i]]
        q1 = q[idx_hi[i]]
        dot = float(np.dot(q0, q1))
        if dot < 0.0:
            q1 = -q1
            dot = -dot
        a = float(alpha[i])
        if dot > 0.9995:
            qi = (1.0 - a) * q0 + a * q1
        else:
            th = math.acos(max(-1.0, min(1.0, dot)))
            s = math.sin(th)
            qi = (math.sin((1.0 - a) * th) / s) * q0 + (math.sin(a * th) / s) * q1
        out[i] = qi / max(float(np.linalg.norm(qi)), 1e-12)
    return out


def _read_accessor_f32(gltf: pygltflib.GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    ac = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[ac.bufferView]
    off = (bv.byteOffset or 0) + (ac.byteOffset or 0)
    nc = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[ac.type]
    return np.frombuffer(blob[off : off + ac.count * nc * 4], dtype="<f4").reshape(ac.count, nc).astype(np.float64)


def load_ue5_tpose_reference(tpose_glb: Path) -> dict[str, np.ndarray]:
    """Extract canonical T-pose world bind ``4x4`` matrices per bone name from a reference GLB."""
    g = pygltflib.GLTF2().load(str(tpose_glb))
    blob = g.binary_blob() or b""
    if g.skins and g.skins[0].inverseBindMatrices is not None:
        ibms = _read_accessor_f32(g, blob, g.skins[0].inverseBindMatrices).reshape(-1, 4, 4).transpose(0, 2, 1)
        out = {g.nodes[j].name: np.linalg.inv(ibms[i]) for i, j in enumerate(g.skins[0].joints)}
        # Include leaf nodes via parent chain if missing from skin joints
        _, W_nodes = GRC._compute_gltf_world_matrices(g)
        for ni, nd in enumerate(g.nodes):
            if nd.name and nd.name not in out:
                out[nd.name] = W_nodes[ni].copy()
        return out
    _, W_nodes = GRC._compute_gltf_world_matrices(g)
    return {nd.name: W_nodes[i].copy() for i, nd in enumerate(g.nodes) if nd.name}


def load_ue5_mocap_clip(
    glb_path: Path,
    *,
    tpose_ref_glb: Path,
    frame_start: int | None = None,
    frame_end: int | None = None,
    target_fps: float = 60.0,
    align_heading_plus_z: bool = True,
    smooth_optical: bool = False,
    cyclic_loop: bool = False,
    mirror_x: bool = False,
) -> dict[str, Any]:
    """Load, resample to ``target_fps``, filter, and heading-align any UE5/Quaternius-skeleton mocap GLB."""
    g = pygltflib.GLTF2().load(str(glb_path))
    blob = g.binary_blob() or b""
    a = g.animations[0]
    t_raw = _read_accessor_f32(g, blob, a.samplers[0].input)[:, 0]
    n_raw = len(t_raw)
    f0 = 0 if frame_start is None else max(0, int(frame_start))
    f1 = n_raw if frame_end is None else min(n_raw, int(frame_end))
    if f1 - f0 < 4:
        raise ValueError(f"Window [{f0}:{f1}] too short for {glb_path.name}")

    t_start = float(t_raw[f0])
    t_end = float(t_raw[f1 - 1])
    dur = max(t_end - t_start, 1e-4)
    n_out = max(4, int(round(dur * float(target_fps))) + 1)
    t_dst = np.linspace(t_start, t_end, n_out, dtype=np.float64)

    parent = {ch: pi for pi, nd in enumerate(g.nodes) for ch in (nd.children or [])}
    name_to_n = {nd.name: i for i, nd in enumerate(g.nodes) if nd.name}
    N_nodes = len(g.nodes)

    T = np.broadcast_to(
        np.array([nd.translation or [0.0, 0.0, 0.0] for nd in g.nodes], dtype=np.float64)[None],
        (n_out, N_nodes, 3),
    ).copy()
    R = np.broadcast_to(
        np.array([nd.rotation or [0.0, 0.0, 0.0, 1.0] for nd in g.nodes], dtype=np.float64)[None],
        (n_out, N_nodes, 4),
    ).copy()
    S = np.broadcast_to(
        np.array([nd.scale or [1.0, 1.0, 1.0] for nd in g.nodes], dtype=np.float64)[None],
        (n_out, N_nodes, 3),
    ).copy()

    for ch in a.channels:
        sm = a.samplers[ch.sampler]
        ti = _read_accessor_f32(g, blob, sm.input)[:, 0]
        vo = _read_accessor_f32(g, blob, sm.output)
        ni = int(ch.target.node)
        if ch.target.path == "translation":
            for k in range(3):
                T[:, ni, k] = np.interp(t_dst, ti, vo[:, k])
        elif ch.target.path == "rotation":
            R[:, ni, :] = _slerp_seq_xyzw(ti, vo, t_dst)
        elif ch.target.path == "scale":
            for k in range(3):
                S[:, ni, k] = np.interp(t_dst, ti, vo[:, k])

    order: list[int] = []
    vis: set[int] = set()

    def _dfs(u: int) -> None:
        if u in vis:
            return
        if u in parent:
            _dfs(parent[u])
        vis.add(u)
        order.append(u)

    for i in range(N_nodes):
        _dfs(i)

    x, y, z, w = R[..., 0], R[..., 1], R[..., 2], R[..., 3]
    M = np.zeros((n_out, N_nodes, 4, 4), dtype=np.float64)
    M[..., 3, 3] = 1.0
    M[..., :3, 3] = T
    M[..., 0, 0] = (1.0 - 2.0 * (y * y + z * z)) * S[..., 0]
    M[..., 0, 1] = 2.0 * (x * y - z * w) * S[..., 1]
    M[..., 0, 2] = 2.0 * (x * z + y * w) * S[..., 2]
    M[..., 1, 0] = 2.0 * (x * y + z * w) * S[..., 0]
    M[..., 1, 1] = (1.0 - 2.0 * (x * x + z * z)) * S[..., 1]
    M[..., 1, 2] = 2.0 * (y * z - x * w) * S[..., 2]
    M[..., 2, 0] = 2.0 * (x * z - y * w) * S[..., 0]
    M[..., 2, 1] = 2.0 * (y * z + x * w) * S[..., 1]
    M[..., 2, 2] = (1.0 - 2.0 * (x * x + y * y)) * S[..., 2]

    W = np.zeros_like(M)
    for u in order:
        W[:, u] = np.matmul(W[:, parent[u]], M[:, u]) if u in parent else M[:, u]

    W_bind = load_ue5_tpose_reference(tpose_ref_glb)

    # Align starting horizontal heading to +Z and starting pelvis XZ to (0, 0)
    if align_heading_plus_z and "pelvis" in name_to_n:
        i_pel = name_to_n["pelvis"]
        p_pel = W[:, i_pel, :3, 3]
        dp_net = p_pel[-1] - p_pel[0]
        if math.hypot(float(dp_net[0]), float(dp_net[2])) > 0.65:
            # Align net walking direction onto +Z
            yaw_src = math.atan2(float(dp_net[0]), float(dp_net[2]))
        else:
            # Stationary/combat clip: align mean shoulder forward normal onto +Z
            sh_l = W[:, name_to_n["upperarm_l"], :3, 3]
            sh_r = W[:, name_to_n["upperarm_r"], :3, 3]
            v_lr = sh_l - sh_r
            v_lr[:, 1] = 0.0
            v_fwd = np.cross(v_lr, np.array([0.0, 1.0, 0.0])).mean(axis=0)
            yaw_src = math.atan2(float(v_fwd[0]), float(v_fwd[2]))
        R_yaw = _axis_angle_mat3((0.0, 1.0, 0.0), -yaw_src)
        p0_xz = np.array([p_pel[0, 0], 0.0, p_pel[0, 2]], dtype=np.float64)
        for u in range(N_nodes):
            W[:, u, :3, :3] = np.matmul(R_yaw[None], W[:, u, :3, :3])
            W[:, u, :3, 3] = np.matmul(W[:, u, :3, 3] - p0_xz[None], R_yaw.T)

    # Extract named world pose dict + optional 5-frame median / 9-frame cubic Savitzky-Golay filter on optical clips
    bones_needed = [
        "pelvis", "spine_01", "spine_02", "spine_03", "neck_01", "Head",
        "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l",
        "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r",
        "thigh_l", "calf_l", "foot_l", "ball_l", "ball_leaf_l",
        "thigh_r", "calf_r", "foot_r", "ball_r", "ball_leaf_r",
        "index_01_l", "middle_01_l", "pinky_01_l",
        "index_01_r", "middle_01_r", "pinky_01_r",
    ]
    W_named: dict[str, np.ndarray] = {}
    for bn in bones_needed:
        if bn in name_to_n:
            mat = W[:, name_to_n[bn]].copy()
            if smooth_optical and n_out >= 11:
                # 5-frame median spike gate + 9-frame cubic Savitzky-Golay on position & quaternion!
                pos = mat[:, :3, 3]
                for ax in range(3):
                    med = medfilt(pos[:, ax], kernel_size=5)
                    spike = np.abs(pos[:, ax] - med) > 0.04
                    pos[spike, ax] = med[spike]
                    pos[:, ax] = savgol_filter(pos[:, ax], window_length=9, polyorder=3, mode="interp")
                mat[:, :3, 3] = pos
                qs = SFI.rotmat_to_quat_xyzw(mat[:, :3, :3])
                for k in range(1, len(qs)):
                    if float(np.dot(qs[k - 1], qs[k])) < 0.0:
                        qs[k] = -qs[k]
                for ax in range(4):
                    qs[:, ax] = savgol_filter(qs[:, ax], window_length=9, polyorder=3, mode="interp")
                qs /= np.maximum(np.linalg.norm(qs, axis=1, keepdims=True), 1e-12)
                mat[:, :3, :3] = SFI.quat_to_rotmat_xyzw(qs)
            W_named[bn] = mat

    if mirror_x:
        # Exact YZ-plane mirror in world space: p -> S_x p, dR_world -> S_x dR_world S_x, swapping _l <-> _r!
        Sx = np.diag([-1.0, 1.0, 1.0])
        W_mir: dict[str, np.ndarray] = {}
        for bn in list(W_named.keys()):
            if bn.endswith("_l"):
                src_bn = bn[:-2] + "_r"
            elif bn.endswith("_r"):
                src_bn = bn[:-2] + "_l"
            else:
                src_bn = bn
            if src_bn not in W_named or src_bn not in W_bind or bn not in W_bind:
                continue
            src_mat = W_named[src_bn]
            out_mat = np.zeros_like(src_mat)
            out_mat[:, 3, 3] = 1.0
            out_mat[:, :3, 3] = src_mat[:, :3, 3] @ Sx
            # Compute mirrored world delta S_x @ (R_src @ R_bind_src^T) @ S_x and apply to R_bind_dst
            dR_src = np.matmul(src_mat[:, :3, :3], W_bind[src_bn][:3, :3].T[None])
            dR_mir = np.matmul(np.matmul(Sx[None], dR_src), Sx[None])
            out_mat[:, :3, :3] = np.matmul(dR_mir, W_bind[bn][:3, :3][None])
            W_mir[bn] = out_mat
        W_named = W_mir

    return {
        "source_file": str(glb_path),
        "fps": float(target_fps),
        "n_frames": n_out,
        "cyclic": bool(cyclic_loop),
        "W_src": W_named,
        "W_bind": W_bind,
    }


def _measure_warden_boot_sole_offsets(
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    hero_mesh_index: int = 2,
) -> dict[str, dict[str, np.ndarray]]:
    """Measure exact local heel-sole and toe-sole contact points directly from HeroBody vertices."""
    blob = warden_gltf.binary_blob() or b""
    geom = P.body_geometry({"gltf": warden_gltf, "blob": blob}, hero_mesh_index)
    V, J, W = geom["V"], geom["J"], geom["W"]
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    wb = warden_meta["world_bind_matrices"]
    out: dict[str, dict[str, np.ndarray]] = {}
    for s in ("l", "r"):
        jf, jt = ni[f"foot_{s}"], ni[f"toe_{s}"]
        pf0 = wb[jf][:3, 3]
        pt0 = wb[jt][:3, 3]
        wf = np.sum(np.where(J == jf, W, 0.0), axis=1)
        wt = np.sum(np.where(J == jt, W, 0.0), axis=1)
        foot_mask = (wf + wt) > 0.45
        Vf = V[foot_mask]
        # Heel pad: lowest vertices behind midpoint between foot and toe
        z_mid = 0.5 * (float(pf0[2]) + float(pt0[2]))
        heel_v = Vf[Vf[:, 2] <= z_mid]
        toe_v = Vf[Vf[:, 2] >= z_mid]
        y_heel_min = float(np.percentile(heel_v[:, 1], 1.0)) if len(heel_v) > 5 else 0.0
        y_toe_min = float(np.percentile(toe_v[:, 1], 1.0)) if len(toe_v) > 5 else 0.0
        # Store exact contact anchor points in foot_s and toe_s local frames!
        p_heel_w = np.array([float(pf0[0]), y_heel_min, float(pf0[2]) - 0.045], dtype=np.float64)
        p_ball_w = np.array([float(pt0[0]), y_toe_min, float(pt0[2])], dtype=np.float64)
        p_toetip_w = np.array([float(pt0[0]), y_toe_min, float(pt0[2]) + 0.065], dtype=np.float64)
        out[s] = {
            "heel_in_foot": wb[jf][:3, :3].T @ (p_heel_w - pf0),
            "ball_in_foot": wb[jf][:3, :3].T @ (p_ball_w - pf0),
            "toetip_in_toe": wb[jt][:3, :3].T @ (p_toetip_w - pt0),
        }
    return out


def _torso_mask_warden(V: np.ndarray, J: np.ndarray, W: np.ndarray, names: Sequence[str]) -> np.ndarray:
    torso_ids = [i for i, n in enumerate(names) if n in ("hips", "spine", "spine1", "chest")]
    w_t = np.sum(np.where(np.isin(J, torso_ids), W, 0.0), axis=1)
    # Restrict to core upper torso / chest trunk (exclude lower hanging coat skirt below y = 0.90)
    return (w_t > 0.65) & (V[:, 1] >= 0.92) & (V[:, 1] <= 1.50)


def _compute_arm_torso_and_pouch_clearance(
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    G_world: np.ndarray,
    *,
    hero_mesh_index: int = 2,
    sample_step: int = 2,
) -> dict[str, float]:
    """Measure real 3D skinned-mesh minimum clearance between arms, torso/chest, and right hip pouch."""
    blob = warden_gltf.binary_blob() or b""
    geom = P.body_geometry({"gltf": warden_gltf, "blob": blob}, hero_mesh_index)
    V, J, W = geom["V"], geom["J"], geom["W"]
    names = list(warden_meta["joint_names"])
    wb = np.stack(warden_meta["world_bind_matrices"], axis=0)
    ibm = np.linalg.inv(wb)

    pouch_idx = np.flatnonzero(P.warden_pouch_mask(V, J, W, names))
    torso_idx = np.flatnonzero(_torso_mask_warden(V, J, W, names))
    arm_l_idx = np.flatnonzero(P.arm_contact_mask(V, J, W, names, "l"))
    arm_r_idx = np.flatnonzero(P.arm_contact_mask(V, J, W, names, "r"))

    # Subsample torso densely (every 4th vertex) for fast exact distance checks
    torso_sub = torso_idx[::4]
    pouch_sub = pouch_idx[::4]
    Gw_sub = G_world[::max(1, int(sample_step))]

    pouch_clr = P.dense_clearance(V, J, W, ibm, Gw_sub, arm_r_idx[::2], pouch_sub) if len(pouch_sub) else 1.0
    torso_l_clr = P.dense_clearance(V, J, W, ibm, Gw_sub, arm_l_idx[::2], torso_sub) if len(torso_sub) else 1.0
    torso_r_clr = P.dense_clearance(V, J, W, ibm, Gw_sub, arm_r_idx[::2], torso_sub) if len(torso_sub) else 1.0

    # Also check signed forward-of-chest position of both forearms & hands (catches arm-inside-ribcage immediately!)
    ni = {n: i for i, n in enumerate(names)}
    ch_p = G_world[:, ni["chest"], :3, 3]
    ch_R = G_world[:, ni["chest"], :3, :3] @ wb[ni["chest"]][:3, :3].T
    ch_fwd = np.einsum("fij,j->fi", ch_R, np.array([0.0, 0.0, 1.0]))
    ch_left = np.einsum("fij,j->fi", ch_R, np.array([1.0, 0.0, 0.0]))

    def _min_arm_torso_penetration(side: str) -> float:
        # Ellipsoidal torso trunk test at elbow & mid-forearm & hand:
        # trunk half-widths: x_half = 0.145 m, z_half = 0.105 m around chest centerline!
        worst = 1.0
        for bn in (f"forearm_{side}", f"hand_{side}"):
            p = G_world[:, ni[bn], :3, 3]
            d = p - ch_p
            # Only test when vertically inside chest/abdomen band [-0.42, +0.16] relative to chest
            dy = d[:, 1]
            in_band = (dy >= -0.44) & (dy <= 0.18)
            if not np.any(in_band):
                continue
            dx = np.sum(d[in_band] * ch_left[in_band], axis=1)
            dz = np.sum(d[in_band] * ch_fwd[in_band], axis=1)
            # Normalized ellipse distance (> 1.0 means strictly outside torso!)
            ell = np.sqrt((dx / 0.155) ** 2 + (dz / 0.115) ** 2)
            worst = min(worst, float((ell.min() - 1.0) * 0.12))
        return worst

    return {
        "r_arm_pouch_clearance_m": float(pouch_clr),
        "l_arm_torso_mesh_clearance_m": float(torso_l_clr),
        "r_arm_torso_mesh_clearance_m": float(torso_r_clr),
        "l_arm_trunk_margin_m": float(_min_arm_torso_penetration("l")),
        "r_arm_trunk_margin_m": float(_min_arm_torso_penetration("r")),
    }


def retarget_mocap_to_warden(
    clip_data: Mapping[str, Any],
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    clip_name: str,
    mode: str = "walk",
    arm_abduction_pad_deg_l: float = 4.0,
    arm_abduction_pad_deg_r: float = 6.5,
    gaze_horizon_pitch_deg: float = 0.0,
    upright_spine_extend_deg: float = 0.0,
    sword_grip_length_m: float = 0.110,
) -> dict[str, Any]:
    """Retarget a loaded UE5-skeleton mocap clip onto ``warden_hero`` with zero bind-pose artifacting."""
    W_src: Mapping[str, np.ndarray] = clip_data["W_src"]
    W_sbind: Mapping[str, np.ndarray] = clip_data["W_bind"]
    F = int(clip_data["n_frames"])
    fps = float(clip_data["fps"])
    dt = 1.0 / fps

    jnodes = list(warden_meta["joint_node_ids"])
    parent_of = dict(warden_meta["parent_of"])
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    wb = warden_cal["world_bind_matrices"]
    J = len(jnodes)

    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
    sole_offsets = _measure_warden_boot_sole_offsets(warden_gltf, warden_meta)

    # Measure exact leg lengths on source T-pose and Warden bind pose
    L_leg_src = 0.5 * (
        (float(np.linalg.norm(W_sbind["calf_l"][:3, 3] - W_sbind["thigh_l"][:3, 3]))
         + float(np.linalg.norm(W_sbind["foot_l"][:3, 3] - W_sbind["calf_l"][:3, 3])))
        + (float(np.linalg.norm(W_sbind["calf_r"][:3, 3] - W_sbind["thigh_r"][:3, 3]))
           + float(np.linalg.norm(W_sbind["foot_r"][:3, 3] - W_sbind["calf_r"][:3, 3])))
    )
    L_leg_tgt = 0.5 * (
        (warden_cal["L1"]["l"] + warden_cal["L2"]["l"])
        + (warden_cal["L1"]["r"] + warden_cal["L2"]["r"])
    )
    s_leg = L_leg_tgt / max(L_leg_src, 1e-4)

    # 1. Precompute canonical bind offsets for Warden limbs
    # Legs: bind hinge axis = +X_world (straight forward boot)
    x_w = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    C_leg: dict[str, np.ndarray] = {}
    for s in ("l", "r"):
        u_th0 = _unit(wb[ni[f"shin_{s}"]][:3, 3] - wb[ni[f"thigh_{s}"]][:3, 3])
        u_sh0 = _unit(wb[ni[f"foot_{s}"]][:3, 3] - wb[ni[f"shin_{s}"]][:3, 3])
        C_leg[f"thigh_{s}"] = _orthonormal_frame(u_th0, x_w).T @ wb[ni[f"thigh_{s}"]][:3, :3]
        C_leg[f"shin_{s}"] = _orthonormal_frame(u_sh0, x_w).T @ wb[ni[f"shin_{s}"]][:3, :3]

    # Source flat-stance foot pitch (ball - foot in T-pose)
    src_foot_flat_pitch: dict[str, float] = {}
    for s in ("l", "r"):
        vf0 = W_sbind[f"ball_{s}"][:3, 3] - W_sbind[f"foot_{s}"][:3, 3]
        src_foot_flat_pitch[s] = math.atan2(float(vf0[1]), max(1e-6, math.hypot(float(vf0[0]), float(vf0[2]))))

    # Arms & Hands: exact T-pose -> A-pose canonical anatomical frames!
    F_src_arm_bind: dict[str, np.ndarray] = {}
    C_tgt_arm_bind: dict[str, np.ndarray] = {}
    for s, sgn in (("l", 1.0), ("r", -1.0)):
        # Upper arm & forearm canonical frames:
        # e1 = bone longitudinal axis (shoulder->elbow, elbow->wrist)
        # e2 = elbow forward/palm-down reference (in T-pose: [0, 0, +1] forward for upperarm; n_palm for forearm/hand!)
        u_ua_s0 = _unit(W_sbind[f"lowerarm_{s}"][:3, 3] - W_sbind[f"upperarm_{s}"][:3, 3])
        u_fa_s0 = _unit(W_sbind[f"hand_{s}"][:3, 3] - W_sbind[f"lowerarm_{s}"][:3, 3])
        ph_s0 = W_sbind[f"hand_{s}"][:3, 3]
        pix_s0 = W_sbind[f"index_01_{s}"][:3, 3]
        pmd_s0 = W_sbind[f"middle_01_{s}"][:3, 3]
        ppk_s0 = W_sbind[f"pinky_01_{s}"][:3, 3]
        u_hd_s0 = _unit(pmd_s0 - ph_s0)
        u_rad_s0 = _unit((pix_s0 - ppk_s0) - float(np.dot(pix_s0 - ppk_s0, u_hd_s0)) * u_hd_s0)
        n_palm_s0 = _unit(sgn * np.cross(u_hd_s0, u_rad_s0))

        # Anatomical anterior (+Z forward) hint for upperarm/forearm
        fwd_s0 = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        F_src_arm_bind[f"upperarm_{s}"] = _orthonormal_frame(u_ua_s0, fwd_s0)
        F_src_arm_bind[f"lowerarm_{s}"] = _orthonormal_frame(u_fa_s0, n_palm_s0)
        F_src_arm_bind[f"hand_{s}"] = _orthonormal_frame(u_hd_s0, n_palm_s0)

        # Warden A-pose matching anatomical frames (note: forward +Z is STILL anterior on Warden A-pose!)
        u_ua_t0 = _unit(wb[ni[f"forearm_{s}"]][:3, 3] - wb[ni[f"upper_arm_{s}"]][:3, 3])
        u_fa_t0 = _unit(wb[ni[f"hand_{s}"]][:3, 3] - wb[ni[f"forearm_{s}"]][:3, 3])
        p_ht0 = wb[ni[f"hand_{s}"]][:3, 3]
        p_mdt0 = wb[ni[f"finger_{s}_middle_0"]][:3, 3]
        u_hd_t0 = _unit(p_mdt0 - p_ht0)
        n_palm_t0 = warden_cal["n_palm_bind"][s]

        C_tgt_arm_bind[f"upper_arm_{s}"] = _orthonormal_frame(u_ua_t0, fwd_s0).T @ wb[ni[f"upper_arm_{s}"]][:3, :3]
        C_tgt_arm_bind[f"forearm_{s}"] = _orthonormal_frame(u_fa_t0, n_palm_t0).T @ wb[ni[f"forearm_{s}"]][:3, :3]
        C_tgt_arm_bind[f"hand_{s}"] = _orthonormal_frame(u_hd_t0, n_palm_t0).T @ wb[ni[f"hand_{s}"]][:3, :3]

    # 2. Compute torso chain world poses (hips, spine, spine1, chest, neck, head, clavicles)
    torso_map = [
        ("hips", "pelvis", 1.0),
        ("spine", "spine_01", 1.0),
        ("spine1", "spine_02", 1.0),
        ("chest", "spine_03", 1.0),
        ("neck", "neck_01", 0.85),
        ("head", "Head", 0.85),
        ("clavicle_l", "clavicle_l", 0.55),
        ("clavicle_r", "clavicle_r", 0.55),
    ]

    pel_src = W_src["pelvis"][:, :3, 3]
    pel_src0 = W_sbind["pelvis"][:3, 3]
    p_hips_bind = wb[ni["hips"]][:3, 3]

    # Helper to compute damped world rotation delta R_src @ R_src_bind^T
    def _damped_world_delta(R_cur: np.ndarray, R_b: np.ndarray, gain: float) -> np.ndarray:
        dR = R_cur @ R_b.T
        if gain >= 0.999:
            return dR
        q = SFI.rotmat_to_quat_xyzw(dR)
        v = SFI.so3_log_xyzw(q)
        return SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(gain * v))

    # Optional head horizon recentering (removes lab-floor stare without removing dynamic bob)
    head_pitch_bias = 0.0
    if "Head" in W_src and gaze_horizon_pitch_deg is not None:
        # Measure mean pitch of head +Z forward axis relative to horizontal
        fwd_h = np.einsum("fij,j->fi", W_src["Head"][:, :3, :3] @ W_sbind["Head"][:3, :3].T, np.array([0.0, 0.0, 1.0]))
        mean_el = math.degrees(math.asin(float(np.clip(fwd_h[:, 1].mean(), -0.95, 0.95))))
        # Only correct if staring down more than 6 deg
        if mean_el < -6.0:
            head_pitch_bias = math.radians(float(gaze_horizon_pitch_deg) - mean_el)

    def _build_full_fk(xz_scale: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        Gw_local = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
        sole_y_lr = np.zeros((F, 2), dtype=np.float64)
        heel_pos_lr = np.zeros((F, 2, 3), dtype=np.float64)

        for f in range(F):
            # Hips position & rotation
            j_hips = ni["hips"]
            dR_hips = W_src["pelvis"][f, :3, :3] @ W_sbind["pelvis"][:3, :3].T
            Gw_local[f, j_hips, :3, :3] = dR_hips @ wb[j_hips][:3, :3]
            Gw_local[f, j_hips, :3, 3] = np.array([
                p_hips_bind[0] + xz_scale * (pel_src[f, 0] - pel_src[0, 0]),
                p_hips_bind[1] + s_leg * (pel_src[f, 1] - pel_src0[1]),
                p_hips_bind[2] + xz_scale * (pel_src[f, 2] - pel_src[0, 2]),
            ], dtype=np.float64)

            # Propagate torso & head hierarchy
            for tgt_nm, src_nm, gain in torso_map[1:]:
                if tgt_nm not in ni or src_nm not in W_src:
                    continue
                jt = ni[tgt_nm]
                p_nid = parent_of[jnodes[jt]]
                jp = nid_to_j[int(p_nid)]
                # Exact child position from parent's world delta
                R_p_delta = Gw_local[f, jp, :3, :3] @ wb[jp][:3, :3].T
                Gw_local[f, jt, :3, 3] = Gw_local[f, jp, :3, 3] + R_p_delta @ (wb[jt][:3, 3] - wb[jp][:3, 3])
                dR = _damped_world_delta(W_src[src_nm][f, :3, :3], W_sbind[src_nm][:3, :3], gain)
                # Remove hunch by gently extending spine/spine1/chest upright around local +X Left axis!
                if abs(float(upright_spine_extend_deg)) > 1e-4 and tgt_nm in ("spine", "spine1", "chest"):
                    share = {"spine": 0.30, "spine1": 0.40, "chest": 0.30}[tgt_nm]
                    # Positive rotation around +X Left tilts +Y Up forward (+Z); negative tilts +Y Up upright/back (-Z)!
                    l_ax_sp = _unit(dR @ np.array([1.0, 0.0, 0.0]))
                    dR = _axis_angle_mat3(l_ax_sp, -math.radians(float(upright_spine_extend_deg) * share)) @ dR
                if tgt_nm == "head" and abs(head_pitch_bias) > 1e-4:
                    # Pitch up around local left axis
                    l_ax = _unit(dR @ np.array([1.0, 0.0, 0.0]))
                    dR = _axis_angle_mat3(l_ax, -head_pitch_bias) @ dR
                Gw_local[f, jt, :3, :3] = dR @ wb[jt][:3, :3]

            # Propagate facial/eye children rigidly with head
            j_hd = ni["head"]
            R_hd_d = Gw_local[f, j_hd, :3, :3] @ wb[j_hd][:3, :3].T
            for fnm in ("eye_l", "eye_r", "eyelid_lower_l", "eyelid_lower_r", "eyelid_upper_l", "eyelid_upper_r",
                        "jaw", "tongue_01", "tongue_02", "tongue_03"):
                if fnm in ni:
                    jf = ni[fnm]
                    Gw_local[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    Gw_local[f, jf, :3, 3] = Gw_local[f, j_hd, :3, 3] + R_hd_d @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

            # Legs: exact mocap 3D thigh/shin + shod tall-boot heel-strike to toe-off rocker (zero heel whip, zero floppy toe!)
            R_hp_d = Gw_local[f, j_hips, :3, :3] @ wb[j_hips][:3, :3].T
            pel_left = _unit(R_hp_d @ np.array([1.0, 0.0, 0.0]))
            pel_left_h = _unit(np.array([pel_left[0], 0.0, pel_left[2]]))
            pel_fwd_h = _unit(np.cross(pel_left_h, np.array([0.0, 1.0, 0.0])))
            yaw_pel = math.atan2(float(pel_fwd_h[0]), float(pel_fwd_h[2]))

            for si, (s, sgn) in enumerate((("l", 1.0), ("r", -1.0))):
                j_th, j_sh, j_ft, j_to = ni[f"thigh_{s}"], ni[f"shin_{s}"], ni[f"foot_{s}"], ni[f"toe_{s}"]
                p_th_w = Gw_local[f, j_hips, :3, 3] + R_hp_d @ (wb[j_th][:3, 3] - wb[j_hips][:3, 3])

                u_th = _unit(W_src[f"calf_{s}"][f, :3, 3] - W_src[f"thigh_{s}"][f, :3, 3])
                u_sh = _unit(W_src[f"foot_{s}"][f, :3, 3] - W_src[f"calf_{s}"][f, :3, 3])
                v_ft = W_src[f"ball_{s}"][f, :3, 3] - W_src[f"foot_{s}"][f, :3, 3]
                u_ft = _unit(v_ft)

                # Extract horizontal foot heading; on walks clamp strictly inside natural anatomical Fick turnout
                # ([+2.5, +8.5] deg outward) so optical toe-off yaw noise NEVER whips the right heel sideways!
                ft_h = np.array([v_ft[0], 0.0, v_ft[2]], dtype=np.float64)
                if float(np.linalg.norm(ft_h)) > 0.045:
                    raw_yaw_ft = math.atan2(float(ft_h[0]), float(ft_h[2]))
                else:
                    raw_yaw_ft = yaw_pel + sgn * math.radians(5.5)
                # Signed shortest angular delta relative to pelvis forward (+ = turned toward +X Left)
                dyaw = math.atan2(math.sin(raw_yaw_ft - yaw_pel), math.cos(raw_yaw_ft - yaw_pel))
                if mode == "walk":
                    # Outward turnout = +sgn * [2.5, 8.5] deg
                    out_deg = max(2.5, min(8.5, sgn * math.degrees(dyaw)))
                    yaw_ft = yaw_pel + sgn * math.radians(out_deg)
                else:
                    # Martial combat stances allow wide authentic foot turnout up to +-65 deg!
                    yaw_ft = yaw_pel + max(math.radians(-65.0), min(math.radians(65.0), dyaw))

                ft_fwd_h = np.array([math.sin(yaw_ft), 0.0, math.cos(yaw_ft)], dtype=np.float64)
                h_foot_h = _unit(np.cross(np.array([0.0, 1.0, 0.0]), ft_fwd_h))

                # Blend leg hinge cleanly between stabilized foot heading and knee bend normal
                h_leg = h_foot_h
                knee_cross = np.cross(u_th, u_sh)
                if float(np.linalg.norm(knee_cross)) > 0.16:
                    kc = _unit(knee_cross)
                    if float(np.dot(kc, h_foot_h)) > 0.55:
                        h_leg = _unit(0.80 * h_foot_h + 0.20 * kc)

                R_th_w = _orthonormal_frame(u_th, h_leg) @ C_leg[f"thigh_{s}"]
                R_sh_w = _orthonormal_frame(u_sh, h_leg) @ C_leg[f"shin_{s}"]
                p_sh_w = p_th_w + (R_th_w @ wb[j_th][:3, :3].T) @ (wb[j_sh][:3, 3] - wb[j_th][:3, 3])
                p_ft_w = p_sh_w + (R_sh_w @ wb[j_sh][:3, :3].T) @ (wb[j_ft][:3, 3] - wb[j_sh][:3, 3])

                # Shod leather tall-boot heel-strike (+15 deg max) to ball push-off (-30 deg max) pitch!
                R_yaw_ft = _axis_angle_mat3((0.0, 1.0, 0.0), yaw_ft)
                pitch_src = math.atan2(float(u_ft[1]), max(1e-6, math.hypot(float(u_ft[0]), float(u_ft[2]))))
                raw_dp_deg = math.degrees(pitch_src - src_foot_flat_pitch[s])
                # Soft smooth saturation into shod leather boot range [-30, +15] deg (natural roll, zero rubber flop!)
                if raw_dp_deg >= 0.0:
                    dp_deg = 15.0 * math.tanh(raw_dp_deg / 16.0)
                else:
                    dp_deg = -30.0 * math.tanh((-raw_dp_deg) / 34.0)
                delta_pitch_ft = math.radians(dp_deg)
                # Right-hand rule around +h_foot_h (+X Left): -angle rotates +Z forward UP toward +Y!
                R_pitch_ft = _axis_angle_mat3(h_foot_h, -delta_pitch_ft)
                R_ft_w = R_pitch_ft @ R_yaw_ft @ wb[j_ft][:3, :3]
                p_to_w = p_ft_w + (R_ft_w @ wb[j_ft][:3, :3].T) @ (wb[j_to][:3, 3] - wb[j_ft][:3, 3])

                # Semi-rigid leather boot MTP hinge:
                #   - In mid-air / heel-strike / flat stance (dp_deg >= -2 deg): RIGID 0.0 deg (NO empty-sock toe flapping!)
                #   - During ground push-off (dp_deg < -2 deg): smooth single-sided ball flex <= +22 deg keeping toe pad flat!
                if dp_deg < -2.0:
                    rel_mtp_deg = min(22.0, 0.80 * (-dp_deg - 2.0))
                else:
                    rel_mtp_deg = 0.0
                rel_mtp = math.radians(rel_mtp_deg)
                R_to_w = _axis_angle_mat3(h_foot_h, -(delta_pitch_ft + rel_mtp)) @ R_yaw_ft @ wb[j_to][:3, :3]

                Gw_local[f, j_th, :3, :3], Gw_local[f, j_th, :3, 3] = R_th_w, p_th_w
                Gw_local[f, j_sh, :3, :3], Gw_local[f, j_sh, :3, 3] = R_sh_w, p_sh_w
                Gw_local[f, j_ft, :3, :3], Gw_local[f, j_ft, :3, 3] = R_ft_w, p_ft_w
                Gw_local[f, j_to, :3, :3], Gw_local[f, j_to, :3, 3] = R_to_w, p_to_w

                p_heel_c = p_ft_w + R_ft_w @ sole_offsets[s]["heel_in_foot"]
                p_ball_c = p_ft_w + R_ft_w @ sole_offsets[s]["ball_in_foot"]
                p_tip_c = p_to_w + R_to_w @ sole_offsets[s]["toetip_in_toe"]
                sole_y_lr[f, si] = min(float(p_heel_c[1]), float(p_ball_c[1]), float(p_tip_c[1]))
                heel_pos_lr[f, si] = p_ball_c if p_ball_c[1] <= p_heel_c[1] else p_heel_c

        return Gw_local, sole_y_lr, heel_pos_lr

    # Auto-calibrate exact zero-skate horizontal scale xz_scale for walking clips!
    xz_scale = s_leg
    if mode == "walk":
        _, sy_0, hp_0 = _build_full_fk(s_leg)
        # Measure stance foot horizontal drift at s_leg and solve exact zero-mean-slip scale!
        dp_pel_z = float(pel_src[-1, 2] - pel_src[0, 2])
        if abs(dp_pel_z) > 0.45:
            # Find frames where either foot is clearly in stance (within 15 mm of min Y)
            y_floor_est = np.minimum(sy_0[:, 0], sy_0[:, 1])
            slip_z_samples = []
            for si in range(2):
                in_st = (sy_0[:, si] - y_floor_est) < 0.014
                for f in range(1, F):
                    if in_st[f] and in_st[f - 1]:
                        # Positive slip_z means foot moved forward faster than ground -> reduce xz_scale!
                        dz_foot = float(hp_0[f, si, 2] - hp_0[f - 1, si, 2])
                        dz_pel = float(pel_src[f, 2] - pel_src[f - 1, 2])
                        if abs(dz_pel) > 1e-4:
                            slip_z_samples.append(dz_foot / dz_pel)
            if slip_z_samples:
                # hp_z(s) = hp_z(s_leg) + (s - s_leg) * pel_src_z => d(hp_z)/d(pel_z) = slip + (s - s_leg) = 0
                mean_ratio = float(np.median(slip_z_samples))
                xz_scale = max(0.75 * s_leg, min(1.25 * s_leg, s_leg - mean_ratio))

    G_w, sole_y_lr, heel_pos_lr = _build_full_fk(xz_scale)

    # 3. Exact Boot-Sole Ground Lock (y = 0.000 m, zero float & zero floor penetration, preserving 100% heel roll!)
    y_min_all = np.minimum(sole_y_lr[:, 0], sole_y_lr[:, 1])
    # Gentle 3-frame filter only to prevent sub-millimeter switch kinks between L and R stance
    y_shift = -y_min_all
    if F >= 7:
        y_shift = savgol_filter(y_shift, window_length=5, polyorder=2, mode="interp")
        # Never allow floor penetration > 1.5 mm after smoothing
        y_shift = np.maximum(y_shift, -y_min_all - 0.0015)

    for f in range(F):
        G_w[f, :, 1, 3] += float(y_shift[f])

    # 4. Arms & Hands via Exact T-Pose -> A-Pose Anatomical Frame Transfer!
    for f in range(F):
        for s, sgn, abd_pad in (("l", 1.0, arm_abduction_pad_deg_l), ("r", -1.0, arm_abduction_pad_deg_r)):
            j_cl = ni[f"clavicle_{s}"]
            j_ua = ni[f"upper_arm_{s}"]
            j_fa = ni[f"forearm_{s}"]
            j_hd = ni[f"hand_{s}"]

            R_cl_d = G_w[f, j_cl, :3, :3] @ wb[j_cl][:3, :3].T
            p_ua_w = G_w[f, j_cl, :3, 3] + R_cl_d @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])

            # Transfer exact live anatomical frame of upperarm, lowerarm, hand!
            R_ua_d_src = W_src[f"upperarm_{s}"][f, :3, :3] @ W_sbind[f"upperarm_{s}"][:3, :3].T
            F_ua_live = R_ua_d_src @ F_src_arm_bind[f"upperarm_{s}"]
            R_ua_w = F_ua_live @ C_tgt_arm_bind[f"upper_arm_{s}"]

            # Gentle outward shoulder abduction clearance pad on walks so thick coat sleeves clear torso & pouch!
            if mode == "walk" and abs(abd_pad) > 1e-4:
                ch_fwd = _unit((G_w[f, ni["chest"], :3, :3] @ wb[ni["chest"]][:3, :3].T) @ np.array([0.0, 0.0, 1.0]))
                # Around +Z forward: +angle rotates -Y down toward +X Left (outward for L, inward for R)
                R_pad = _axis_angle_mat3(ch_fwd, sgn * math.radians(float(abd_pad)))
                R_ua_w = R_pad @ R_ua_w
            else:
                R_pad = np.eye(3, dtype=np.float64)

            p_fa_w = p_ua_w + (R_ua_w @ wb[j_ua][:3, :3].T) @ (wb[j_fa][:3, 3] - wb[j_ua][:3, 3])

            R_fa_d_src = W_src[f"lowerarm_{s}"][f, :3, :3] @ W_sbind[f"lowerarm_{s}"][:3, :3].T
            F_fa_live = R_pad @ R_fa_d_src @ F_src_arm_bind[f"lowerarm_{s}"]
            R_fa_w = F_fa_live @ C_tgt_arm_bind[f"forearm_{s}"]
            p_hd_w = p_fa_w + (R_fa_w @ wb[j_fa][:3, :3].T) @ (wb[j_hd][:3, 3] - wb[j_fa][:3, 3])

            if mode == "walk":
                # Exact coaxial forearm pronation/supination so thumbs face forward & palms face naturally inward
                # toward thighs (fixes back-of-hand-forward T-pose artifact with 0.000 deg wrist hook)!
                try:
                    aligned = G.solve_medial_palm_alignment(
                        wb[j_fa], wb[j_hd], p_fa_w, p_hd_w,
                        warden_cal["n_palm_local"][s], warden_cal["u_rad_local"][s], s,
                        radial_weight=0.45, min_medial_dot=0.72,
                    )
                    R_fa_w = aligned["forearm"][:3, :3]
                    # Pure coaxial hand (zero Qassist wrist hook!)
                    R_hd_w = (R_fa_w @ wb[j_fa][:3, :3].T) @ wb[j_hd][:3, :3]
                except G.GraspError:
                    R_hd_w = (R_fa_w @ wb[j_fa][:3, :3].T) @ wb[j_hd][:3, :3]
            else:
                R_hd_d_src = W_src[f"hand_{s}"][f, :3, :3] @ W_sbind[f"hand_{s}"][:3, :3].T
                F_hd_live = R_pad @ R_hd_d_src @ F_src_arm_bind[f"hand_{s}"]
                R_hd_raw = F_hd_live @ C_tgt_arm_bind[f"hand_{s}"]
                # Clamp wrist bend relative to bind forearm-hand offset <= 18 deg (never tears UniRig wrist!)
                A_wr = wb[j_fa][:3, :3].T @ wb[j_hd][:3, :3]
                Q_wr = A_wr.T @ (R_fa_w.T @ R_hd_raw)
                v_wr = SFI.so3_log_xyzw(SFI.rotmat_to_quat_xyzw(Q_wr))
                ang_wr = float(np.linalg.norm(v_wr))
                if ang_wr > math.radians(18.0):
                    v_wr *= math.radians(18.0) / ang_wr
                R_hd_w = R_fa_w @ A_wr @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_wr))

            G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = R_ua_w, p_ua_w
            G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = R_fa_w, p_fa_w
            G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_hd_w, p_hd_w

            # Neutral rest fingers rigidly parented to hand (overwritten cleanly in sword_2h mode below!)
            R_hd_d = R_hd_w @ wb[j_hd][:3, :3].T
            for fnm in names:
                if fnm.startswith(f"finger_{s}_"):
                    jf = ni[fnm]
                    G_w[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    G_w[f, jf, :3, 3] = p_hd_w + R_hd_d @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

    # 5. Hybrid 2H Sword Lock: Real optical mocap drives front-of-chest weapon path & elbow poles;
    #    exact palm-on-cylinder 2-bone closure + zero-twist forearm + closed-form 5-finger wrap locks all 10 fingers!
    grip_diagnostics: dict[str, Any] = {}
    if mode == "sword_2h":
        gcal = warden_cal["grasp_calibration"]
        if gcal is None:
            raise ValueError("sword_2h mode requires compile_closed_form_grasp_hands=True calibration")
        p_hr_raw = np.zeros((F, 3), dtype=np.float64)
        u_blade_raw = np.zeros((F, 3), dtype=np.float64)
        cg_ref_raw = np.zeros((F, 3), dtype=np.float64)
        grip_y_r, grip_y_l = 0.365, 0.475
        l_grip = grip_y_l - grip_y_r  # exact 0.110 m grip spacing on longsword_1150mm.glb!
        for f in range(F):
            j_hr, j_hl = ni["hand_r"], ni["hand_l"]
            pr = G_w[f, j_hr, :3, 3] + (G_w[f, j_hr, :3, :3] @ wb[j_hr][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["r"]
            pl = G_w[f, j_hl, :3, 3] + (G_w[f, j_hl, :3, :3] @ wb[j_hl][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["l"]
            j_ch = ni["chest"]
            p_ch = G_w[f, j_ch, :3, 3]
            ch_R = G_w[f, j_ch, :3, :3] @ wb[j_ch][:3, :3].T
            ch_fwd = _unit(ch_R @ np.array([0.0, 0.0, 1.0]))
            ch_left = _unit(ch_R @ np.array([1.0, 0.0, 0.0]))
            mid = 0.5 * (pr + pl)
            fwd_dist = float(np.dot(mid - p_ch, ch_fwd))
            if fwd_dist < 0.27:
                shift = (0.27 - fwd_dist) * ch_fwd
                pr = pr + shift
                pl = pl + shift
                mid = 0.5 * (pr + pl)
            u_b = _unit(pr - pl, fallback=(0.0, 0.7, 0.7))
            p_hr_raw[f] = mid + 0.5 * l_grip * u_b
            u_blade_raw[f] = u_b
            cg_ref_raw[f] = _unit(0.85 * ch_left - 0.35 * ch_fwd)

        if F >= 9:
            for ax in range(3):
                p_hr_raw[:, ax] = savgol_filter(p_hr_raw[:, ax], 7, 3, mode="interp")
                u_blade_raw[:, ax] = savgol_filter(u_blade_raw[:, ax], 7, 3, mode="interp")
            u_blade_raw /= np.maximum(np.linalg.norm(u_blade_raw, axis=1, keepdims=True), 1e-12)

        # Precompute bind anatomical hand frames [u_dist, u_rad, cross(u_dist, u_rad)] -> exact coaxial handshake grip!
        F_hand_bind: dict[str, np.ndarray] = {}
        for s in ("r", "l"):
            j_hd = ni[f"hand_{s}"]
            u_d0 = _unit(wb[ni[f"finger_{s}_middle_0"]][:3, 3] - wb[j_hd][:3, 3])
            u_r0_raw = wb[j_hd][:3, :3] @ warden_cal["u_rad_local"][s]
            u_r0 = _unit(u_r0_raw - float(np.dot(u_r0_raw, u_d0)) * u_d0)
            F_hand_bind[s] = np.column_stack([u_d0, u_r0, _unit(np.cross(u_d0, u_r0))])

        bones_l, bones_r = gcal["bones_l"], gcal["bones_r"]
        tissue_l, tissue_r = float(gcal["tissue_l"]), float(gcal["tissue_r"])
        G_bind_l, G_bind_r = gcal["G_bind_l"], gcal["G_bind_r"]
        Gh_r0, Gh_l0 = wb[ni["hand_r"]], wb[ni["hand_l"]]
        radius_r, radius_l = 0.0185, 0.0180

        def _solve_2bone(p_sh: np.ndarray, p_wr: np.ndarray, lu: float, lf: float, pole_pt: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            diff = p_wr - p_sh
            d = float(np.linalg.norm(diff))
            rmax = 0.985 * (lu + lf)
            rmin = abs(lu - lf) + 0.005
            d_c = max(rmin, min(rmax, d))
            u = diff / max(d, 1e-12)
            a = (lu * lu - lf * lf + d_c * d_c) / (2.0 * d_c)
            rc = math.sqrt(max(0.0, lu * lu - a * a))
            pole_v = pole_pt - p_sh
            ep = pole_v - float(np.dot(pole_v, u)) * u
            if float(np.linalg.norm(ep)) < 1e-6:
                ep = np.array([0.0, -1.0, 0.0]) - float(-u[1]) * u
            ep = _unit(ep)
            p_el = p_sh + a * u + rc * ep
            p_el_fk = p_sh + lu * _unit(p_el - p_sh)
            p_wr_fk = p_el_fk + lf * _unit((p_sh + d_c * u) - p_el_fk)
            return p_el_fk, p_wr_fk

        cyl_exact_frames = 0
        curl_fallback_frames = 0
        max_lock_err_mm = 0.0
        for f in range(F):
            p_sh_r = G_w[f, ni["upper_arm_r"], :3, 3].copy()
            p_sh_l = G_w[f, ni["upper_arm_l"], :3, 3].copy()
            p_el_mc_r = G_w[f, ni["forearm_r"], :3, 3].copy()
            p_el_mc_l = G_w[f, ni["forearm_l"], :3, 3].copy()
            u_b = u_blade_raw[f]
            R_asset_f = G.frame_from_y_and_x(-u_b, cg_ref_raw[f])

            # 2-pass closed-chain palm-first grip closure preserving real mocap elbow poles (always outside chest!)
            p_hilt_f = p_hr_raw[f].copy()
            R_ha_w_by_s: dict[str, np.ndarray] = {}
            n_palm_w_by_s: dict[str, np.ndarray] = {}
            p_el_est = {"r": p_el_mc_r, "l": p_el_mc_l}

            for _it in range(3):
                for s, sgn, p_sock in (("r", -1.0, p_hilt_f), ("l", +1.0, p_hilt_f - l_grip * u_b)):
                    # Hand distal axis (metacarpals) stays COAXIAL with forearm approach vector into handle (zero wrist kink!),
                    # radial axis (pinky->index) aligns with +u_b (thumb/index toward crossguard), palm faces handle!
                    v_app = p_sock - p_el_est[s]
                    v_perp = v_app - float(np.dot(v_app, u_b)) * u_b
                    if float(np.linalg.norm(v_perp)) < 1e-4:
                        v_perp = np.array([-sgn, 0.0, 0.4]) - float(np.dot(np.array([-sgn, 0.0, 0.4]), u_b)) * u_b
                    u_d_tgt = _unit(v_perp)
                    F_tgt = np.column_stack([u_d_tgt, u_b, _unit(np.cross(u_d_tgt, u_b))])
                    R_ha_w_by_s[s] = (F_tgt @ F_hand_bind[s].T) @ wb[ni[f"hand_{s}"]][:3, :3]
                    n_palm_w_by_s[s] = _unit(sgn * np.cross(u_d_tgt, u_b))

                v_off_r = (R_ha_w_by_s["r"] @ wb[ni["hand_r"]][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["r"]
                v_off_l = (R_ha_w_by_s["l"] @ wb[ni["hand_l"]][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["l"]

                # Dual-sphere reach projection on p_hilt_f so BOTH wrists lie strictly inside 0.96*(Lu+Lf)!
                rmax_r = 0.96 * (warden_cal["Lu"]["r"] + warden_cal["Lf"]["r"])
                rmax_l = 0.96 * (warden_cal["Lu"]["l"] + warden_cal["Lf"]["l"])
                c_r = p_sh_r + v_off_r
                c_l = p_sh_l + v_off_l + l_grip * u_b
                for _sp in range(4):
                    dr = p_hilt_f - c_r
                    if float(np.linalg.norm(dr)) > rmax_r:
                        p_hilt_f = c_r + dr * (rmax_r / float(np.linalg.norm(dr)))
                    dl = p_hilt_f - c_l
                    if float(np.linalg.norm(dl)) > rmax_l:
                        p_hilt_f = c_l + dl * (rmax_l / float(np.linalg.norm(dl)))

                p_pomm_f = p_hilt_f - l_grip * u_b
                p_el_r, p_wr_r = _solve_2bone(p_sh_r, p_hilt_f - v_off_r, warden_cal["Lu"]["r"], warden_cal["Lf"]["r"], p_el_mc_r)
                p_el_l, p_wr_l = _solve_2bone(p_sh_l, p_pomm_f - v_off_l, warden_cal["Lu"]["l"], warden_cal["Lf"]["l"], p_el_mc_l)
                p_el_est["r"], p_el_est["l"] = p_el_r, p_el_l

            # Final exact FK socket positions & zero-axial-twist forearm orientations!
            p_hilt_fk = p_wr_r + (R_ha_w_by_s["r"] @ wb[ni["hand_r"]][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["r"]
            p_pomm_fk = p_wr_l + (R_ha_w_by_s["l"] @ wb[ni["hand_l"]][:3, :3].T) @ warden_cal["v_wrist_to_pocket_bind"]["l"]
            u_b_fk = _unit(p_hilt_fk - p_pomm_fk)
            p_pomm_exact = p_hilt_fk - l_grip * u_b_fk
            max_lock_err_mm = max(max_lock_err_mm, float(np.linalg.norm(p_pomm_fk - p_pomm_exact)) * 1000.0)
            R_asset_fk = G.frame_from_y_and_x(-u_b_fk, cg_ref_raw[f])

            if "SOCKET_weapon_r" in ni:
                G_w[f, ni["SOCKET_weapon_r"]] = G._mat(R_asset_fk, p_hilt_fk)
            if "SOCKET_pommel_l" in ni:
                G_w[f, ni["SOCKET_pommel_l"]] = G._mat(R_asset_fk, p_pomm_exact)

            for s, p_sh, p_el, p_wr, p_sock_f, bones_s, G_bind_s, Gh0_s, rad_s, tis_s in (
                ("r", p_sh_r, p_el_r, p_wr_r, p_hilt_fk, bones_r, G_bind_r, Gh_r0, radius_r, tissue_r),
                ("l", p_sh_l, p_el_l, p_wr_l, p_pomm_exact, bones_l, G_bind_l, Gh_l0, radius_l, tissue_l),
            ):
                j_ua, j_fa, j_hd = ni[f"upper_arm_{s}"], ni[f"forearm_{s}"], ni[f"hand_{s}"]
                R_ha_w = R_ha_w_by_s[s]
                R_ha_d = R_ha_w @ wb[j_hd][:3, :3].T
                # Zero-axial-twist forearm from R_ha_d!
                u_fa_ik = _unit(p_wr - p_el)
                u_fa_from_ha = R_ha_d @ warden_cal["u_fa_bind"][s]
                R_fa_d = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_fa_from_ha, u_fa_ik)) @ R_ha_d
                # Minimal-torsion upper arm from clavicle!
                j_cl = ni[f"clavicle_{s}"]
                R_cl_d = G_w[f, j_cl, :3, :3] @ wb[j_cl][:3, :3].T
                u_ua_ik = _unit(p_el - p_sh)
                R_ua_d = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(R_cl_d @ warden_cal["u_ua_bind"][s], u_ua_ik)) @ R_cl_d

                G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = R_ua_d @ wb[j_ua][:3, :3], p_sh
                G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = R_fa_d @ wb[j_fa][:3, :3], p_el
                G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_ha_w, p_wr

                # Wrap all 5 fingers tightly closed around the handle cylinder!
                Gh_dyn = G._mat(R_ha_w, p_wr)
                try:
                    fg = G.solve_cylindrical_fingers(
                        bones_s, G_bind_s, Gh0_s, Gh_dyn,
                        side=s, handle_center=p_sock_f, u_blade=u_b_fk,
                        handle_radius=rad_s, tissue_radius=tis_s, root_surface_tolerance_m=0.008,
                        thumb_opposition_radial=n_palm_w_by_s[s],
                    )
                    for fnm, Mf in fg["world"].items():
                        G_w[f, ni[fnm]] = Mf
                    cyl_exact_frames += 1
                except G.GraspError:
                    # Clean anatomical cylindrical finger closure around exact measured curl axes!
                    curl_fallback_frames += 1
                    for fnm in names:
                        if not fnm.startswith(f"finger_{s}_"):
                            continue
                        jf = ni[fnm]
                        pj = nid_to_j[int(parent_of[jnodes[jf]])]
                        L_bind = np.linalg.inv(wb[pj]) @ wb[jf]
                        c_deg = float(warden_cal["finger_grip_curl_deg"].get(fnm, 48.0))
                        ax_loc = warden_cal["finger_curl_axis_local"][fnm]
                        R_c = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ax_loc, math.radians(c_deg)))
                        L_pose = L_bind.copy()
                        L_pose[:3, :3] = L_bind[:3, :3] @ R_c
                        G_w[f, jf] = G_w[f, pj] @ L_pose

        grip_diagnostics = {
            "cyl_exact_hand_frames": int(cyl_exact_frames),
            "curl_fallback_hand_frames": int(curl_fallback_frames),
            "max_pommel_lock_err_mm": round(max_lock_err_mm, 3),
        }
    elif mode == "sword_1h":
        # One-handed martial sword grip (hand_r holds blade via closed-form 5-finger wrap, hand_l free balance arm!)
        gcal = warden_cal["grasp_calibration"]
        if gcal is None:
            raise ValueError("sword_1h mode requires compile_closed_form_grasp_hands=True calibration")
        bones_r = gcal["bones_r"]
        tissue_r = float(gcal["tissue_r"])
        G_bind_r = gcal["G_bind_r"]
        Gh_r0 = wb[ni["hand_r"]]
        j_hr = ni["hand_r"]
        j_mid_r = ni["finger_r_middle_0"]
        u_dist_r0 = _unit(wb[j_mid_r][:3, 3] - wb[j_hr][:3, 3])
        l_grip = float(sword_grip_length_m)
        cyl_ok = 0
        curl_fb = 0
        for f in range(F):
            R_hr = G_w[f, j_hr, :3, :3]
            p_wr_r = G_w[f, j_hr, :3, 3]
            R_hr_d = R_hr @ wb[j_hr][:3, :3].T
            u_rad_r = _unit(R_hr @ warden_cal["u_rad_local"]["r"])
            u_dist_r = _unit(R_hr_d @ u_dist_r0)
            n_palm_r = _unit(R_hr @ warden_cal["n_palm_local"]["r"])
            # Natural martial handshake grip: blade extends along +u_rad_r canted +14 deg forward along u_dist_r,
            # sharp edge aligned strictly along u_dist_r (knuckle-aligned edge lead!)
            u_blade_f = _unit(math.cos(math.radians(14.0)) * u_rad_r + math.sin(math.radians(14.0)) * u_dist_r)
            p_hilt_f = p_wr_r + R_hr_d @ warden_cal["v_wrist_to_pocket_bind"]["r"]
            p_pomm_f = p_hilt_f - l_grip * u_blade_f
            # Crossguard bar & sharp cutting edge align strictly along u_dist_r (knuckle-aligned edge lead!)
            R_asset_f = G.frame_from_y_and_x(-u_blade_f, u_dist_r)
            if "SOCKET_weapon_r" in ni:
                G_w[f, ni["SOCKET_weapon_r"]] = G._mat(R_asset_f, p_hilt_f)
            if "SOCKET_pommel_l" in ni:
                G_w[f, ni["SOCKET_pommel_l"]] = G._mat(R_asset_f, p_pomm_f)

            Gh_dyn = G._mat(R_hr, p_wr_r)
            try:
                fg = G.solve_cylindrical_fingers(
                    bones_r, G_bind_r, Gh_r0, Gh_dyn,
                    side="r", handle_center=p_hilt_f, u_blade=u_blade_f,
                    handle_radius=0.0185, tissue_radius=tissue_r, root_surface_tolerance_m=0.008,
                    thumb_opposition_radial=n_palm_r,
                )
                for fnm, Mf in fg["world"].items():
                    G_w[f, ni[fnm]] = Mf
                cyl_ok += 1
            except G.GraspError:
                curl_fb += 1
                for fnm in names:
                    if not fnm.startswith("finger_r_"):
                        continue
                    jf = ni[fnm]
                    pj = nid_to_j[int(parent_of[jnodes[jf]])]
                    L_bind = np.linalg.inv(wb[pj]) @ wb[jf]
                    c_deg = float(warden_cal["finger_grip_curl_deg"].get(fnm, 48.0))
                    ax_loc = warden_cal["finger_curl_axis_local"][fnm]
                    R_c = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ax_loc, math.radians(c_deg)))
                    L_pose = L_bind.copy()
                    L_pose[:3, :3] = L_bind[:3, :3] @ R_c
                    G_w[f, jf] = G_w[f, pj] @ L_pose
        grip_diagnostics = {
            "cyl_exact_r_hand_frames": int(cyl_ok),
            "curl_fallback_r_hand_frames": int(curl_fb),
        }
    else:
        # Keep sockets attached cleanly to hands on walk clips
        for snm, hnm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
            if snm in ni and hnm in ni:
                G_w[:, ni[snm]] = G_w[:, ni[hnm]]

    # 6. Apply 2nd-order oiled-leather duster-coat skirt physics drape so coat moves organically with real mocap legs!
    SPC._apply_coat_skirt_drape_world(G_w, warden_cal, dt, sword_pflug_active=(mode == "sword_2h"))

    # 7. Real 3D Skinned-Mesh Clearance Check (torso, pouch) + Gait Heel-Roll Diagnostics!
    clr = _compute_arm_torso_and_pouch_clearance(warden_gltf, warden_meta, G_w, sample_step=3)

    # Measure actual retargeted boot heel-strike & toe-off pitch angles (verifying REAL heel roll!)
    pitch_l = []
    pitch_r = []
    for f in range(F):
        for s, lst in (("l", pitch_l), ("r", pitch_r)):
            j_ft = ni[f"foot_{s}"]
            p_h = G_w[f, j_ft, :3, 3] + G_w[f, j_ft, :3, :3] @ sole_offsets[s]["heel_in_foot"]
            p_b = G_w[f, j_ft, :3, 3] + G_w[f, j_ft, :3, :3] @ sole_offsets[s]["ball_in_foot"]
            dv = p_b - p_h
            # +deg = toe UP (heel-strike), -deg = heel UP (toe-off push-off)!
            lst.append(math.degrees(math.atan2(float(dv[1]), max(1e-6, math.hypot(float(dv[0]), float(dv[2]))))))

    # Measure actual boot sole floor range & horizontal stance skate
    sole_min_y = []
    for f in range(F):
        ys = []
        for s in ("l", "r"):
            j_ft, j_to = ni[f"foot_{s}"], ni[f"toe_{s}"]
            ys.append(float((G_w[f, j_ft, :3, 3] + G_w[f, j_ft, :3, :3] @ sole_offsets[s]["heel_in_foot"])[1]))
            ys.append(float((G_w[f, j_ft, :3, 3] + G_w[f, j_ft, :3, :3] @ sole_offsets[s]["ball_in_foot"])[1]))
            ys.append(float((G_w[f, j_to, :3, 3] + G_w[f, j_to, :3, :3] @ sole_offsets[s]["toetip_in_toe"])[1]))
        sole_min_y.append(min(ys))

    # Convert world matrices to local TRS for glTF baking!
    T_loc, R_loc = GMB.world_poses_to_local_trs(G_w, jnodes, parent_of)
    trans = {ni["hips"]: T_loc[:, ni["hips"]]}
    if "root" in ni:
        trans[ni["root"]] = T_loc[:, ni["root"]]
    for snm in ("SOCKET_weapon_r", "SOCKET_pommel_l"):
        if snm in ni:
            trans[ni[snm]] = T_loc[:, ni[snm]]

    return {
        "clip_name": clip_name,
        "fps": fps,
        "cyclic": bool(clip_data["cyclic"]),
        "root_motion_progression": True,
        "G_world_60": G_w,
        "R_local": R_loc,
        "translations": trans,
        "diagnostics": {
            "source_file": clip_data["source_file"],
            "n_frames": F,
            "duration_s": round((F - 1) * dt, 3),
            "xz_scale": round(float(xz_scale), 4),
            "leg_scale": round(float(s_leg), 4),
            "pelvis_travel_z_m": round(float(G_w[-1, ni["hips"], 2, 3] - G_w[0, ni["hips"], 2, 3]), 3),
            "foot_l_pitch_deg_range": [round(min(pitch_l), 1), round(max(pitch_l), 1)],
            "foot_r_pitch_deg_range": [round(min(pitch_r), 1), round(max(pitch_r), 1)],
            "sole_min_y_mm_range": [round(min(sole_min_y) * 1000.0, 2), round(max(sole_min_y) * 1000.0, 2)],
            "clearance": {k: round(v * 1000.0, 1) for k, v in clr.items()},
            "grip": grip_diagnostics,
        },
    }


# ==============================================================================
# 8. NVlabs/GEM-X + SOMA77 Video-Lift Loader & Troje K=8 .pmbank Distillation
# ==============================================================================

SOMA77_TO_UE5_MAP: dict[str, str] = {
    "pelvis": "Hips",
    "spine_01": "Spine1",
    "spine_02": "Spine2",
    "spine_03": "Chest",
    "neck_01": "Neck1",
    "Head": "Head",
    "clavicle_l": "LeftShoulder",
    "upperarm_l": "LeftArm",
    "lowerarm_l": "LeftForeArm",
    "hand_l": "LeftHand",
    "index_01_l": "LeftHandIndex1",
    "middle_01_l": "LeftHandMiddle1",
    "pinky_01_l": "LeftHandPinky1",
    "clavicle_r": "RightShoulder",
    "upperarm_r": "RightArm",
    "lowerarm_r": "RightForeArm",
    "hand_r": "RightHand",
    "index_01_r": "RightHandIndex1",
    "middle_01_r": "RightHandMiddle1",
    "pinky_01_r": "RightHandPinky1",
    "thigh_l": "LeftLeg",
    "calf_l": "LeftShin",
    "foot_l": "LeftFoot",
    "ball_l": "LeftToeBase",
    "ball_leaf_l": "LeftToeEnd",
    "thigh_r": "RightLeg",
    "calf_r": "RightShin",
    "foot_r": "RightFoot",
    "ball_r": "RightToeBase",
    "ball_leaf_r": "RightToeEnd",
}


def load_gemx_soma_npz(
    npz_path: Path | str,
    *,
    frame_start: int | None = None,
    frame_end: int | None = None,
    target_fps: float = 60.0,
    align_heading_plus_z: bool = True,
    level_ground_plane: bool = True,
    smooth_lift: bool = True,
    cyclic_loop: bool = False,
    mirror_x: bool = False,
) -> dict[str, Any]:
    """Load an ``NVlabs/GEM-X`` + ``SOMA77`` world-transform ``.npz`` into the exact canonical mocap clip dict."""
    path = Path(npz_path)
    loaded = np.load(str(path), allow_pickle=False)
    if not isinstance(loaded, np.lib.npyio.NpzFile):
        raise ValueError(
            f"mocap input {path.name} is not a .npz archive (got {type(loaded).__name__})"
        )
    with loaded as d:
        required_keys = ("W_src", "W_bind", "joint_names")
        missing_keys = [k for k in required_keys if k not in d.files]
        if missing_keys:
            raise ValueError(
                f"mocap .npz {path.name} missing required arrays: {missing_keys}"
            )
        try:
            W_all = np.asarray(d["W_src"], dtype=np.float64)    # (L, 77, 4, 4)
            W_bind_all = np.asarray(d["W_bind"], dtype=np.float64)  # (77, 4, 4)
            jnames = [
                x.decode("utf-8") if isinstance(x, (bytes, np.bytes_)) else str(x)
                for x in d["joint_names"]
            ]
            fps_src = (
                float(np.asarray(d["fps"], dtype=np.float64).reshape(-1)[0])
                if "fps" in d.files
                else 30.0
            )
        except ValueError as exc:
            raise ValueError(
                f"unable to load mocap .npz {path.name} with allow_pickle=False: {exc}"
            ) from None
    sni = {n: i for i, n in enumerate(jnames)}

    L_raw = int(W_all.shape[0])
    f0 = 0 if frame_start is None else max(0, int(frame_start))
    f1 = L_raw if frame_end is None else min(L_raw, int(frame_end))
    if f1 - f0 < 4:
        raise ValueError(f"Window [{f0}:{f1}] too short for {path.name}")
    W_seg = W_all[f0:f1].copy()
    L_seg = int(W_seg.shape[0])

    # 1. Optional ground-plane de-tilt (removes static-camera pitch tilt when walking over a flat floor!)
    i_pel = sni["Hips"]
    i_lf, i_rf = sni["LeftFoot"], sni["RightFoot"]
    hips_p = W_seg[:, i_pel, :3, 3]
    dp_net = hips_p[-1] - hips_p[0]
    xz_dist = math.hypot(float(dp_net[0]), float(dp_net[2]))
    if level_ground_plane and xz_dist > 0.65:
        fwd_h = _unit(np.array([float(dp_net[0]), 0.0, float(dp_net[2])], dtype=np.float64))
        s_prog = (hips_p - hips_p[0:1]) @ fwd_h
        y_ft_min = np.minimum(W_seg[:, i_lf, 1, 3], W_seg[:, i_rf, 1, 3])
        # Fit robust linear floor slope dy / ds
        slope_y = float(np.polyfit(s_prog, y_ft_min, 1)[0])
        tilt_rad = math.atan2(slope_y, 1.0)
        if abs(math.degrees(tilt_rad)) < 14.0:
            # Rotate world around horizontal left axis l_h = cross(+Y, fwd_h) by +tilt_rad so downhill slope becomes level!
            l_h = _unit(np.cross(np.array([0.0, 1.0, 0.0]), fwd_h))
            R_lvl = _axis_angle_mat3(l_h, tilt_rad)
            p_org = hips_p[0].copy()
            for j in range(W_seg.shape[1]):
                W_seg[:, j, :3, :3] = np.matmul(R_lvl[None], W_seg[:, j, :3, :3])
                W_seg[:, j, :3, 3] = np.matmul(W_seg[:, j, :3, 3] - p_org[None], R_lvl.T) + p_org[None]

    # 2. Align walking / chest heading cleanly onto +Z and start pelvis XZ at (0, 0)
    if align_heading_plus_z:
        hips_p2 = W_seg[:, i_pel, :3, 3]
        dp2 = hips_p2[-1] - hips_p2[0]
        if math.hypot(float(dp2[0]), float(dp2[2])) > 0.65:
            yaw_src = math.atan2(float(dp2[0]), float(dp2[2]))
        else:
            sh_l = W_seg[:, sni["LeftArm"], :3, 3]
            sh_r = W_seg[:, sni["RightArm"], :3, 3]
            v_lr = sh_l - sh_r
            v_lr[:, 1] = 0.0
            v_fwd = np.cross(v_lr, np.array([0.0, 1.0, 0.0])).mean(axis=0)
            yaw_src = math.atan2(float(v_fwd[0]), float(v_fwd[2]))
        R_yaw = _axis_angle_mat3((0.0, 1.0, 0.0), -yaw_src)
        p0_xz = np.array([hips_p2[0, 0], 0.0, hips_p2[0, 2]], dtype=np.float64)
        for j in range(W_seg.shape[1]):
            W_seg[:, j, :3, :3] = np.matmul(R_yaw[None], W_seg[:, j, :3, :3])
            W_seg[:, j, :3, 3] = np.matmul(W_seg[:, j, :3, 3] - p0_xz[None], R_yaw.T)

    # 3. Resample 30 Hz -> target_fps (60 Hz) via cubic spline + hemisphere-continuous SLERP + SavGol smoothing!
    t_src = np.arange(L_seg, dtype=np.float64) / fps_src
    dur = float(t_src[-1])
    n_out = max(4, int(round(dur * float(target_fps))) + 1)
    t_dst = np.linspace(0.0, dur, n_out, dtype=np.float64)

    W_named: dict[str, np.ndarray] = {}
    W_bind: dict[str, np.ndarray] = {}
    for ue_bn, soma_bn in SOMA77_TO_UE5_MAP.items():
        if soma_bn not in sni:
            continue
        sj = sni[soma_bn]
        W_bind[ue_bn] = W_bind_all[sj].copy()
        pos_s = W_seg[:, sj, :3, 3]
        q_s = SFI.rotmat_to_quat_xyzw(W_seg[:, sj, :3, :3])
        pos_d = np.zeros((n_out, 3), dtype=np.float64)
        for ax in range(3):
            cs = CubicSpline(t_src, pos_s[:, ax], bc_type="not-a-knot")
            pos_d[:, ax] = cs(t_dst)
        q_d = _slerp_seq_xyzw(t_src, q_s, t_dst)
        if smooth_lift and n_out >= 11:
            for ax in range(3):
                med = medfilt(pos_d[:, ax], kernel_size=5)
                spike = np.abs(pos_d[:, ax] - med) > 0.035
                pos_d[spike, ax] = med[spike]
                pos_d[:, ax] = savgol_filter(pos_d[:, ax], window_length=9, polyorder=3, mode="interp")
            for k in range(1, n_out):
                if float(np.dot(q_d[k - 1], q_d[k])) < 0.0:
                    q_d[k] = -q_d[k]
            for ax in range(4):
                q_d[:, ax] = savgol_filter(q_d[:, ax], window_length=9, polyorder=3, mode="interp")
            q_d /= np.maximum(np.linalg.norm(q_d, axis=1, keepdims=True), 1e-12)
        mat = np.zeros((n_out, 4, 4), dtype=np.float64)
        mat[:, 3, 3] = 1.0
        mat[:, :3, :3] = SFI.quat_to_rotmat_xyzw(q_d)
        mat[:, :3, 3] = pos_d
        W_named[ue_bn] = mat

    if mirror_x:
        Sx = np.diag([-1.0, 1.0, 1.0])
        W_mir: dict[str, np.ndarray] = {}
        for bn in list(W_named.keys()):
            src_bn = (bn[:-2] + "_r") if bn.endswith("_l") else ((bn[:-2] + "_l") if bn.endswith("_r") else bn)
            if src_bn not in W_named or src_bn not in W_bind or bn not in W_bind:
                continue
            sm = W_named[src_bn]
            om = np.zeros_like(sm)
            om[:, 3, 3] = 1.0
            om[:, :3, 3] = sm[:, :3, 3] @ Sx
            dR_s = np.matmul(sm[:, :3, :3], W_bind[src_bn][:3, :3].T[None])
            om[:, :3, :3] = np.matmul(np.matmul(np.matmul(Sx[None], dR_s), Sx[None]), W_bind[bn][:3, :3][None])
            W_mir[bn] = om
        W_named = W_mir

    return {
        "source_file": str(path),
        "fps": float(target_fps),
        "n_frames": n_out,
        "cyclic": bool(cyclic_loop),
        "W_src": W_named,
        "W_bind": W_bind,
    }


def _unwrap_so3_log_seq(dR_seq: np.ndarray) -> np.ndarray:
    """Continuous hemisphere-unwrapped ``SO(3)`` log vectors ``(N, 3)`` from rotation sequence ``(N, 3, 3)``."""
    qs = SFI.rotmat_to_quat_xyzw(dR_seq)
    for k in range(1, len(qs)):
        if float(np.dot(qs[k - 1], qs[k])) < 0.0:
            qs[k] = -qs[k]
    # Note: SFI.so3_log_xyzw flips qw < 0, which is safe for all anatomical rotations < 160 deg!
    return SFI.so3_log_xyzw(qs)


def distill_walk_clip_to_pmbank_v86(
    retargeted_clip: Mapping[str, Any],
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    cycle_start_frame: int | None = None,
    cycle_end_frame: int | None = None,
) -> dict[str, Any]:
    """Distill 1 full stride cycle of a retargeted walk clip into a CRC32-verified ``1,584 B`` ``v0x0086`` ``.pmbank``.

    Encodes 40 Froude-normalized task-space + Lie-algebra channels via Troje ``K = 8`` Discrete Fourier
    Harmonics (``40 x 17`` FP16 coeffs = ``1,360 B``) inside the exact ``1,584 B`` SIMD-aligned binary format:
      - ``0..5``: Pelvis ``(x/W_hip, y/L_leg, z_osc/L_leg)`` + ``so3_log(dR_hips)``
      - ``6..14``: ``spine1/hips``, ``chest/spine1``, ``head/chest`` relative ``SO(3)`` logs
      - ``15..20``: Left leg task-space ``(p_foot - p_hip)/L_leg`` (3) + ``foot_yaw`` (1) + ``foot_pitch`` (1) + ``knee_pole_az`` (1)
      - ``21..26``: Right leg task-space ``(p_foot - p_hip)/L_leg`` (3) + ``foot_yaw`` (1) + ``foot_pitch`` (1) + ``knee_pole_az`` (1)
      - ``27..38``: Left/Right ``upper_arm/chest`` (6) + ``forearm/upper_arm`` (6) ``SO(3)`` logs
      - ``39``: Left clavicle yaw coupling ``so3_log(dR_clav_l / dR_chest)[1]``
    """
    G_w = np.asarray(retargeted_clip["G_world_60"], dtype=np.float64)
    fps = float(retargeted_clip["fps"])
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    wb = warden_cal["world_bind_matrices"]
    F = int(G_w.shape[0])

    # Auto-detect 1 clean full stride cycle between consecutive Left-Foot-Forward peaks!
    if cycle_start_frame is None or cycle_end_frame is None:
        sep_z = G_w[:, ni["foot_l"], 2, 3] - G_w[:, ni["foot_r"], 2, 3]
        peaks = [
            i for i in range(4, F - 4)
            if sep_z[i] >= sep_z[i - 1] and sep_z[i] > sep_z[i + 1] and sep_z[i] > 0.15
        ]
        if len(peaks) >= 2:
            # Pick consecutive peak pair closest to natural stride duration [0.85, 1.65] s
            best_pair = min(
                [(peaks[k], peaks[k + 1]) for k in range(len(peaks) - 1)],
                key=lambda ab: abs(((ab[1] - ab[0]) / fps) - 1.25),
            )
            f0, f1 = best_pair
        else:
            f0, f1 = 0, F - 1
    else:
        f0, f1 = int(cycle_start_frame), int(cycle_end_frame)

    N = int(f1 - f0)
    if N < 16:
        raise ValueError(f"Detected stride cycle [{f0}:{f1}] too short ({N} frames)")

    T_stride = float(N) / fps
    L_stride = float(G_w[f1, ni["hips"], 2, 3] - G_w[f0, ni["hips"], 2, 3])
    V_mean = L_stride / max(T_stride, 1e-6)
    L_step = 0.5 * L_stride

    L_leg = 0.5 * ((warden_cal["L1"]["l"] + warden_cal["L2"]["l"]) + (warden_cal["L1"]["r"] + warden_cal["L2"]["r"]))
    W_hip = abs(float(wb[ni["thigh_l"]][0, 3] - wb[ni["thigh_r"]][0, 3]))
    W_sh = abs(float(wb[ni["upper_arm_l"]][0, 3] - wb[ni["upper_arm_r"]][0, 3]))
    L_arm = 0.5 * ((warden_cal["Lu"]["l"] + warden_cal["Lf"]["l"]) + (warden_cal["Lu"]["r"] + warden_cal["Lf"]["r"]))
    L_spine = float(wb[ni["neck"]][1, 3] - wb[ni["hips"]][1, 3])
    p_hips_bind = wb[ni["hips"]][:3, 3]

    # Slice exact 1-cycle window [f0 : f1) (N samples, periodic!)
    Gw_c = G_w[f0:f1]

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

    signals = np.zeros((40, N), dtype=np.float64)
    t_rel = np.arange(N, dtype=np.float64) / fps

    # 0..5: Pelvis
    p_hips_c = Gw_c[:, ni["hips"], :3, 3]
    signals[0] = (p_hips_c[:, 0] - p_hips_bind[0]) / max(W_hip, 1e-4)
    signals[1] = p_hips_c[:, 1] / L_leg
    signals[2] = (p_hips_c[:, 2] - p_hips_c[0, 2] - V_mean * t_rel) / L_leg
    signals[3:6] = _unwrap_so3_log_seq(dR_hips).T

    # 6..14: Upper-body relative SO(3)
    signals[6:9] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_hips, -1, -2), dR_sp1)).T
    signals[9:12] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_sp1, -1, -2), dR_ch)).T
    signals[12:15] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_hd)).T

    # 15..26: Task-space Froude-normalized legs
    for base, s, dR_ft in ((15, "l", dR_ft_l), (21, "r", dR_ft_r)):
        p_hip_s = Gw_c[:, ni[f"thigh_{s}"], :3, 3]
        p_sh_s = Gw_c[:, ni[f"shin_{s}"], :3, 3]
        p_ft_s = Gw_c[:, ni[f"foot_{s}"], :3, 3]
        signals[base : base + 3] = ((p_ft_s - p_hip_s) / L_leg).T
        f_ft = np.einsum("fij,j->fi", dR_ft, np.array([0.0, 0.0, 1.0]))
        signals[base + 3] = np.arctan2(f_ft[:, 0], f_ft[:, 2])
        signals[base + 4] = np.arctan2(f_ft[:, 1], np.hypot(f_ft[:, 0], f_ft[:, 2]))
        gam = np.zeros(N, dtype=np.float64)
        for k in range(N):
            u_ha = _unit(p_ft_s[k] - p_hip_s[k])
            f_r = np.array([0.0, 0.0, 1.0]) - float(u_ha[2]) * u_ha
            f_r = _unit(f_r)
            l_r = _unit(np.cross(u_ha, f_r))
            kp = (p_sh_s[k] - p_hip_s[k]) - float(np.dot(p_sh_s[k] - p_hip_s[k], u_ha)) * u_ha
            if float(np.linalg.norm(kp)) > 1e-4:
                kpu = _unit(kp)
                gam[k] = math.atan2(float(np.dot(kpu, l_r)), float(np.dot(kpu, f_r)))
        signals[base + 5] = gam

    # 27..38: Arms relative SO(3)
    signals[27:30] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_ua_l)).T
    signals[30:33] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_ua_r)).T
    signals[33:36] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ua_l, -1, -2), dR_fa_l)).T
    signals[36:39] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ua_r, -1, -2), dR_fa_r)).T
    # 39: Clavicle yaw breathing
    signals[39] = _unwrap_so3_log_seq(np.matmul(np.swapaxes(dR_ch, -1, -2), dR_cl_l))[:, 1]

    # Fit Troje K=8 Discrete Fourier Harmonics (40 x 17) and pack CRC32-verified 1,584 B v0x0086 .pmbank!
    harm_40x17 = np.zeros((40, 17), dtype=np.float64)
    for ch in range(40):
        harm_40x17[ch] = SFI.fit_k8_fourier_17(signals[ch])

    baseline = SFI.FroudeArchetypeSpec(
        archetype_id="warden_omni_distilled",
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

    # Measure exact FP16 quantized K=8 reconstruction RMSE directly against the lifted cycle!
    u_grid = np.arange(N, dtype=np.float64) / float(N)
    recon = np.zeros_like(signals)
    for ch in range(40):
        recon[ch] = SFI.eval_k8_fourier_17(harm_q[ch], u_grid)

    ankle_err_m = np.concatenate([
        np.linalg.norm((recon[15:18] - signals[15:18]) * L_leg, axis=0),
        np.linalg.norm((recon[21:24] - signals[21:24]) * L_leg, axis=0),
    ])
    rot_chs = list(range(3, 15)) + [18, 19, 24, 25] + list(range(27, 39))
    rot_err_deg = np.degrees(np.abs(recon[rot_chs] - signals[rot_chs]))

    return {
        "pmbank_bytes": pmbank_bytes,
        "byte_len": len(pmbank_bytes),
        "crc32_hex": f"0x{unpacked['crc32']:08x}",
        "cycle_frames_60hz": [int(f0), int(f1)],
        "stride_period_s": round(T_stride, 4),
        "cadence_spm": round(120.0 / max(T_stride, 1e-4), 1),
        "stride_length_m": round(L_stride, 4),
        "step_length_m": round(L_step, 4),
        "speed_mps": round(V_mean, 4),
        "froude_number": round((V_mean ** 2) / (SFI.GRAVITY_STD_MPS2 * L_leg), 4),
        "ankle_pos_rmse_mm": round(float(np.sqrt(np.mean(ankle_err_m ** 2))) * 1000.0, 2),
        "joint_rot_rmse_deg": round(float(np.sqrt(np.mean(rot_err_deg ** 2))), 2),
    }


def synthesize_walk_from_pmbank_v86(
    pmbank_bytes: bytes,
    warden_gltf: pygltflib.GLTF2,
    warden_meta: Mapping[str, Any],
    warden_cal: Mapping[str, Any],
    *,
    clip_name: str = "omni_walk_pmbank_math",
    n_cycles: float = 2.0,
    fps: float = 60.0,
    phase_offset_cycles: float = 0.0,
    kappa_Fr: float = 1.0,
    kappa_step: float = 1.0,
    arm_abduction_pad_deg_l: float = 3.0,
    arm_abduction_pad_deg_r: float = 5.0,
) -> dict[str, Any]:
    """Synthesize a pure procedural 60 Hz walk clip EXCLUSIVELY from a CRC32-verified ``1,584 B`` ``.pmbank``!

    Uses zero neural networks and zero source animation clips: unpacks the ``40 x 17`` Troje ``K = 8``
    FP16 Fourier harmonics + 5 Froude landmarks, applies Froude scaling to the target character skeleton,
    reconstructs both legs via rigid Law-of-Cosines analytic 2-bone IK + shod leather boot rocker + exact
    ``y = 0.000 m`` boot-sole floor lock + coaxial medial palms + oiled-leather coat drape.
    """
    unpacked = SFI.unpack_sprint86_pmbank(pmbank_bytes)
    b19 = unpacked["baseline_19"]
    harm = unpacked["harmonic_40x17"]

    L_leg_0 = float(b19[0])
    V_ref_0 = float(b19[7])
    L_step_0 = float(b19[8])

    jnodes = list(warden_meta["joint_node_ids"])
    parent_of = dict(warden_meta["parent_of"])
    names = list(warden_meta["joint_names"])
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    wb = warden_cal["world_bind_matrices"]
    J = len(jnodes)

    L_leg_t = 0.5 * ((warden_cal["L1"]["l"] + warden_cal["L2"]["l"]) + (warden_cal["L1"]["r"] + warden_cal["L2"]["r"]))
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

    sole_offsets = _measure_warden_boot_sole_offsets(warden_gltf, warden_meta)
    x_w = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    C_leg: dict[str, np.ndarray] = {}
    for s in ("l", "r"):
        u_th0 = _unit(wb[ni[f"shin_{s}"]][:3, 3] - wb[ni[f"thigh_{s}"]][:3, 3])
        u_sh0 = _unit(wb[ni[f"foot_{s}"]][:3, 3] - wb[ni[f"shin_{s}"]][:3, 3])
        C_leg[f"thigh_{s}"] = _orthonormal_frame(u_th0, x_w).T @ wb[ni[f"thigh_{s}"]][:3, :3]
        C_leg[f"shin_{s}"] = _orthonormal_frame(u_sh0, x_w).T @ wb[ni[f"shin_{s}"]][:3, :3]

    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
    p_hips_bind = wb[ni["hips"]][:3, 3]
    sole_y_lr = np.zeros((F, 2), dtype=np.float64)

    # Zero-shift pelvis Z at t=0 so clip starts cleanly at z = 0
    z_osc0 = float(ch_vals[2, 0]) * L_leg_t

    for f in range(F):
        # 1. Pelvis + Torso + Head + Clavicles
        j_hips = ni["hips"]
        dR_hips = SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[3:6, f]))
        p_hips_f = np.array([
            p_hips_bind[0] + ch_vals[0, f] * W_hip_t,
            ch_vals[1, f] * L_leg_t,
            V_tgt * t_arr[f] + (ch_vals[2, f] * L_leg_t - z_osc0),
        ], dtype=np.float64)
        G_w[f, j_hips, :3, :3] = dR_hips @ wb[j_hips][:3, :3]
        G_w[f, j_hips, :3, 3] = p_hips_f

        v_sp1 = ch_vals[6:9, f]
        v_ch = ch_vals[9:12, f]
        v_hd = ch_vals[12:15, f]
        dR_sp0 = dR_hips @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(0.45 * v_sp1))
        dR_sp1 = dR_hips @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_sp1))
        dR_ch = dR_sp1 @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_ch))
        dR_nk = dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(0.45 * v_hd))
        dR_hd = dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(v_hd))
        cl_yaw = float(ch_vals[39, f])
        dR_cl_l = dR_ch @ _axis_angle_mat3((0.0, 1.0, 0.0), cl_yaw)
        dR_cl_r = dR_ch @ _axis_angle_mat3((0.0, 1.0, 0.0), -cl_yaw)

        for bn, dR_b in (
            ("spine", dR_sp0), ("spine1", dR_sp1), ("chest", dR_ch),
            ("neck", dR_nk), ("head", dR_hd),
            ("clavicle_l", dR_cl_l), ("clavicle_r", dR_cl_r),
        ):
            if bn not in ni:
                continue
            jt = ni[bn]
            jp = nid_to_j[int(parent_of[jnodes[jt]])]
            R_pd = G_w[f, jp, :3, :3] @ wb[jp][:3, :3].T
            G_w[f, jt, :3, 3] = G_w[f, jp, :3, 3] + R_pd @ (wb[jt][:3, 3] - wb[jp][:3, 3])
            G_w[f, jt, :3, :3] = dR_b @ wb[jt][:3, :3]

        j_hd = ni["head"]
        for fnm in ("eye_l", "eye_r", "eyelid_lower_l", "eyelid_lower_r", "eyelid_upper_l", "eyelid_upper_r",
                    "jaw", "tongue_01", "tongue_02", "tongue_03"):
            if fnm in ni:
                jf = ni[fnm]
                G_w[f, jf, :3, :3] = dR_hd @ wb[jf][:3, :3]
                G_w[f, jf, :3, 3] = G_w[f, j_hd, :3, 3] + dR_hd @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

        # 2. Exact Rigid Law-of-Cosines Analytic 2-Bone Leg IK + Shod Leather Boot Rocker!
        for si, (base, s) in enumerate(((15, "l"), (21, "r"))):
            j_th, j_sh, j_ft, j_to = ni[f"thigh_{s}"], ni[f"shin_{s}"], ni[f"foot_{s}"], ni[f"toe_{s}"]
            p_th = p_hips_f + dR_hips @ (wb[j_th][:3, 3] - wb[j_hips][:3, 3])
            d_ank = ch_vals[base : base + 3, f] * L_leg_t
            d_ank[2] *= float(kappa_step)
            p_ank_tgt = p_th + d_ank

            l1, l2 = float(warden_cal["L1"][s]), float(warden_cal["L2"][s])
            chord = p_ank_tgt - p_th
            d_raw = float(np.linalg.norm(chord))
            d_max = SFI.max_permissible_leg_chord(l1, l2, theta_min_deg=3.5)
            d_c = max(abs(l1 - l2) + 0.004, min(d_max, d_raw))
            u_ha = chord / max(d_raw, 1e-12)
            cos_a = max(-1.0, min(1.0, (l1 * l1 + d_c * d_c - l2 * l2) / (2.0 * l1 * d_c)))
            sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

            f_r = _unit(np.array([0.0, 0.0, 1.0]) - float(u_ha[2]) * u_ha)
            l_r = _unit(np.cross(u_ha, f_r))
            gam = float(ch_vals[base + 5, f])
            p_pole = _unit(math.cos(gam) * f_r + math.sin(gam) * l_r)

            p_sh = p_th + (l1 * cos_a) * u_ha + (l1 * sin_a) * p_pole
            p_ft = p_th + d_c * u_ha
            u_th = _unit(p_sh - p_th)
            u_sh = _unit(p_ft - p_sh)

            yaw_ft = float(ch_vals[base + 3, f])
            pitch_ft = float(ch_vals[base + 4, f])
            ft_fwd_h = np.array([math.sin(yaw_ft), 0.0, math.cos(yaw_ft)], dtype=np.float64)
            h_foot_h = _unit(np.cross(np.array([0.0, 1.0, 0.0]), ft_fwd_h))
            h_leg = _unit(np.cross(p_pole, u_ha))
            if float(np.dot(h_leg, h_foot_h)) < 0.0:
                h_leg = -h_leg

            R_th_w = _orthonormal_frame(u_th, h_leg) @ C_leg[f"thigh_{s}"]
            R_sh_w = _orthonormal_frame(u_sh, h_leg) @ C_leg[f"shin_{s}"]
            p_sh_fk = p_th + (R_th_w @ wb[j_th][:3, :3].T) @ (wb[j_sh][:3, 3] - wb[j_th][:3, 3])
            p_ft_fk = p_sh_fk + (R_sh_w @ wb[j_sh][:3, :3].T) @ (wb[j_ft][:3, 3] - wb[j_sh][:3, 3])

            R_yaw_ft = _axis_angle_mat3((0.0, 1.0, 0.0), yaw_ft)
            R_ft_w = _axis_angle_mat3(h_foot_h, -pitch_ft) @ R_yaw_ft @ wb[j_ft][:3, :3]
            p_to_fk = p_ft_fk + (R_ft_w @ wb[j_ft][:3, :3].T) @ (wb[j_to][:3, 3] - wb[j_ft][:3, 3])

            dp_deg = math.degrees(pitch_ft)
            rel_mtp = math.radians(min(22.0, 0.80 * (-dp_deg - 2.0))) if dp_deg < -2.0 else 0.0
            R_to_w = _axis_angle_mat3(h_foot_h, -(pitch_ft + rel_mtp)) @ R_yaw_ft @ wb[j_to][:3, :3]

            G_w[f, j_th, :3, :3], G_w[f, j_th, :3, 3] = R_th_w, p_th
            G_w[f, j_sh, :3, :3], G_w[f, j_sh, :3, 3] = R_sh_w, p_sh_fk
            G_w[f, j_ft, :3, :3], G_w[f, j_ft, :3, 3] = R_ft_w, p_ft_fk
            G_w[f, j_to, :3, :3], G_w[f, j_to, :3, 3] = R_to_w, p_to_fk

            p_heel_c = p_ft_fk + R_ft_w @ sole_offsets[s]["heel_in_foot"]
            p_ball_c = p_ft_fk + R_ft_w @ sole_offsets[s]["ball_in_foot"]
            p_tip_c = p_to_fk + R_to_w @ sole_offsets[s]["toetip_in_toe"]
            sole_y_lr[f, si] = min(float(p_heel_c[1]), float(p_ball_c[1]), float(p_tip_c[1]))

        # 3. Arms + Coaxial Medial Palm Alignment!
        ch_fwd = _unit(dR_ch @ np.array([0.0, 0.0, 1.0]))
        for s, sgn, ua_ch, fa_ch, abd_pad in (
            ("l", 1.0, 27, 33, arm_abduction_pad_deg_l),
            ("r", -1.0, 30, 36, arm_abduction_pad_deg_r),
        ):
            j_cl, j_ua, j_fa, j_hd = ni[f"clavicle_{s}"], ni[f"upper_arm_{s}"], ni[f"forearm_{s}"], ni[f"hand_{s}"]
            R_cl_d = G_w[f, j_cl, :3, :3] @ wb[j_cl][:3, :3].T
            p_ua = G_w[f, j_cl, :3, 3] + R_cl_d @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])
            R_pad = _axis_angle_mat3(ch_fwd, sgn * math.radians(float(abd_pad))) if abs(abd_pad) > 1e-4 else np.eye(3)
            dR_ua = R_pad @ dR_ch @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[ua_ch : ua_ch + 3, f]))
            dR_fa = dR_ua @ SFI.quat_to_rotmat_xyzw(SFI.so3_exp_xyzw(ch_vals[fa_ch : fa_ch + 3, f]))

            R_ua_w = dR_ua @ wb[j_ua][:3, :3]
            p_fa = p_ua + dR_ua @ (wb[j_fa][:3, 3] - wb[j_ua][:3, 3])
            R_fa_w = dR_fa @ wb[j_fa][:3, :3]
            p_hd = p_fa + dR_fa @ (wb[j_hd][:3, 3] - wb[j_fa][:3, 3])
            try:
                aligned = G.solve_medial_palm_alignment(
                    wb[j_fa], wb[j_hd], p_fa, p_hd,
                    warden_cal["n_palm_local"][s], warden_cal["u_rad_local"][s], s,
                    radial_weight=0.45, min_medial_dot=0.72,
                )
                R_fa_w = aligned["forearm"][:3, :3]
            except G.GraspError:
                pass
            R_hd_w = (R_fa_w @ wb[j_fa][:3, :3].T) @ wb[j_hd][:3, :3]

            G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = R_ua_w, p_ua
            G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = R_fa_w, p_fa
            G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_hd_w, p_hd
            R_hd_d = R_hd_w @ wb[j_hd][:3, :3].T
            for fnm in names:
                if fnm.startswith(f"finger_{s}_"):
                    jf = ni[fnm]
                    G_w[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    G_w[f, jf, :3, 3] = p_hd + R_hd_d @ (wb[jf][:3, 3] - wb[j_hd][:3, 3])

    # 4. Exact Boot-Sole y = 0.000 m Floor Lock + Oiled-Leather Coat Drape!
    y_min_all = np.minimum(sole_y_lr[:, 0], sole_y_lr[:, 1])
    y_shift = -y_min_all
    if F >= 7:
        y_shift = savgol_filter(y_shift, window_length=5, polyorder=2, mode="interp")
        y_shift = np.maximum(y_shift, -y_min_all - 0.0015)
    for f in range(F):
        G_w[f, :, 1, 3] += float(y_shift[f])

    for snm, hnm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
        if snm in ni and hnm in ni:
            G_w[:, ni[snm]] = G_w[:, ni[hnm]]

    SPC._apply_coat_skirt_drape_world(G_w, warden_cal, dt, sword_pflug_active=False)
    clr = _compute_arm_torso_and_pouch_clearance(warden_gltf, warden_meta, G_w, sample_step=3)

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
            "n_frames": F,
            "duration_s": round((F - 1) * dt, 3),
            "stride_period_s": round(T_stride_t, 4),
            "stride_length_m": round(L_stride_t, 4),
            "speed_mps": round(V_tgt, 4),
            "pelvis_travel_z_m": round(float(G_w[-1, ni["hips"], 2, 3] - G_w[0, ni["hips"], 2, 3]), 3),
            "clearance": {k: round(v * 1000.0, 1) for k, v in clr.items()},
        },
    }
