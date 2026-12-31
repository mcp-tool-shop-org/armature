"""Fast deterministic unit and integration tests covering Sprint 86/87 core modules.

Pure NumPy / SciPy / pygltflib with synthetic in-memory / tmp_path fixtures only.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pygltflib
import pytest
from scipy.spatial.transform import Rotation

from armature_core import gate_gait_naturalness as GGN
from armature_core import gate_smoothness_sparc_ldlj as GSS
from armature_core import glb_rig_compiler as GRC
from armature_core import gltf_multiclip_baker as GMB
from armature_core import grasp as G
from armature_core import mesh_extremity_gate as MEG
from armature_core import mocap_glb_retarget as MGR
from armature_core import production_round2 as P
from armature_core import production_round2_driver as PRD
from armature_core import so3_flow_and_inertializer as SFI
from armature_core import sprint86_pose_compiler as SPC


# ---------------------------------------------------------------------------
# Reusable synthetic GLB & mesh fixture builders
# ---------------------------------------------------------------------------


def _add_gltf_accessor(
    blob: bytearray,
    bvs: list[pygltflib.BufferView],
    accs: list[pygltflib.Accessor],
    arr: np.ndarray,
    ctype: int,
    atype: str,
    *,
    bounds: bool = False,
) -> int:
    while len(blob) % 4 != 0:
        blob.append(0)
    off = len(blob)
    raw = np.ascontiguousarray(arr).tobytes()
    blob.extend(raw)
    bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
    ac = pygltflib.Accessor(
        bufferView=len(bvs) - 1,
        byteOffset=0,
        componentType=ctype,
        count=int(len(arr)),
        type=atype,
    )
    if bounds:
        if arr.ndim == 1:
            ac.min = [float(np.min(arr))]
            ac.max = [float(np.max(arr))]
        else:
            ac.min = [float(v) for v in np.min(arr, axis=0)]
            ac.max = [float(v) for v in np.max(arr, axis=0)]
    accs.append(ac)
    return len(accs) - 1


def _grid_patch(xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, j_id: int) -> tuple[list[list[float]], list[list[int]], list[list[int]], list[list[float]]]:
    """Create a connected 2D triangulated strip over (xs, ys, zs) grid arrays of shape (R, C)."""
    rows, cols = xs.shape
    verts: list[list[float]] = []
    faces: list[list[int]] = []
    j0s: list[list[int]] = []
    w0s: list[list[float]] = []
    for r in range(rows):
        for c in range(cols):
            verts.append([float(xs[r, c]), float(ys[r, c]), float(zs[r, c])])
            j0s.append([j_id, 0, 0, 0])
            w0s.append([1.0, 0.0, 0.0, 0.0])
    for r in range(rows - 1):
        for c in range(cols - 1):
            a = r * cols + c
            b = a + 1
            d = (r + 1) * cols + c
            e = d + 1
            faces.append([a, b, e])
            faces.append([a, e, d])
    return verts, faces, j0s, w0s


def _build_synthetic_biped_for_compilers(
    out_path: Path,
    *,
    include_toes: bool = True,
    include_fingers: bool = False,
    finger_bleed: bool = False,
    include_coat: bool = True,
    include_armor: bool = False,
    include_normals: bool = True,
    include_face: bool = False,
    mesh_at_index_2: bool = True,
    uv_seam_dups: bool = False,
    container_scale: float = 1.0,
    use_node_matrix: bool = False,
    align_driver_palm: bool = False,
) -> Path:
    """Build a compact canonical biped GLB with dense boots, hands, coat, and optional armor."""
    if align_driver_palm:
        arm_l = [
            ("clavicle_l", "chest", [+0.06, +0.16, 0.0]),
            ("upper_arm_l", "clavicle_l", [+0.13, +0.02, 0.0]),
            ("forearm_l", "upper_arm_l", [+0.08, -0.26, -0.01]),
            ("hand_l", "forearm_l", [+0.08, -0.236, -0.004]),
            ("clavicle_r", "chest", [-0.06, +0.16, 0.0]),
            ("upper_arm_r", "clavicle_r", [-0.13, +0.02, 0.0]),
            ("forearm_r", "upper_arm_r", [-0.08, -0.26, -0.01]),
            ("hand_r", "forearm_r", [-0.08, -0.236, -0.004]),
        ]
    else:
        arm_l = [
            ("clavicle_l", "chest", [+0.06, +0.12, 0.0]),
            ("upper_arm_l", "clavicle_l", [+0.14, +0.00, 0.0]),
            ("forearm_l", "upper_arm_l", [+0.07, -0.24, 0.0]),
            ("hand_l", "forearm_l", [+0.06, -0.22, +0.02]),
            ("clavicle_r", "chest", [-0.06, +0.12, 0.0]),
            ("upper_arm_r", "clavicle_r", [-0.14, +0.00, 0.0]),
            ("forearm_r", "upper_arm_r", [-0.07, -0.24, 0.0]),
            ("hand_r", "forearm_r", [-0.06, -0.22, +0.02]),
        ]
    joint_specs: list[tuple[str, str | None, list[float]]] = [
        ("hips", None, [0.0, 0.92, 0.0]),
        ("spine", "hips", [0.0, 0.11, 0.0]),
        ("spine1", "spine", [0.0, 0.11, 0.0]),
        ("chest", "spine1", [0.0, 0.14, 0.0]),
        ("neck", "chest", [0.0, 0.18, 0.0]),
        ("head", "neck", [0.0, 0.12, 0.0]),
        *arm_l,
        ("thigh_l", "hips", [+0.09, -0.02, 0.0]),
        ("shin_l", "thigh_l", [0.0, -0.39, 0.0]),
        ("foot_l", "shin_l", [0.0, -0.39, 0.0]),
        ("thigh_r", "hips", [-0.09, -0.02, 0.0]),
        ("shin_r", "thigh_r", [0.0, -0.39, 0.0]),
        ("foot_r", "shin_r", [0.0, -0.39, 0.0]),
    ]
    if include_toes:
        joint_specs.append(("toe_l", "foot_l", [0.0, -0.115, +0.135]))
        joint_specs.append(("toe_r", "foot_r", [0.0, -0.115, +0.135]))
    if include_coat:
        for side, sx in (("l", +0.10), ("r", -0.10)):
            for part, zoff in (("front", +0.08), ("back", -0.08), ("side", 0.0)):
                xoff = sx * (1.25 if part == "side" else 0.9)
                joint_specs.append((f"coat_{part}_{side}_01", "hips", [xoff, -0.08, zoff]))
                joint_specs.append((f"coat_{part}_{side}_02", f"coat_{part}_{side}_01", [0.0, -0.22, 0.0]))
    if include_face:
        joint_specs.append(("eye_l", "head", [+0.03, +0.06, +0.08]))
        joint_specs.append(("eye_r", "head", [-0.03, +0.06, +0.08]))
        joint_specs.append(("jaw", "head", [0.0, -0.02, +0.04]))
    if include_fingers:
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            for d_nm, zoff in (("pinky", -0.026), ("ring", -0.008), ("middle", +0.010), ("index", +0.028)):
                joint_specs.append((f"finger_{side}_{d_nm}_0", f"hand_{side}", [0.0, -0.086, zoff]))
                joint_specs.append((f"finger_{side}_{d_nm}_1", f"finger_{side}_{d_nm}_0", [0.0, -0.036, 0.0]))
                joint_specs.append((f"finger_{side}_{d_nm}_2", f"finger_{side}_{d_nm}_1", [0.0, -0.028, 0.0]))
            joint_specs.append((f"finger_{side}_thumb_0", f"hand_{side}", [-sgn * 0.020, -0.044, +0.048]))
            joint_specs.append((f"finger_{side}_thumb_1", f"finger_{side}_thumb_0", [-sgn * 0.006, -0.034, 0.0]))
            joint_specs.append((f"finger_{side}_thumb_2", f"finger_{side}_thumb_1", [-sgn * 0.006, -0.030, 0.0]))

    nodes: list[pygltflib.Node] = []
    name_to_idx: dict[str, int] = {}
    world_pos: dict[int, np.ndarray] = {}
    for nm, par, t_loc in joint_specs:
        idx = len(nodes)
        name_to_idx[nm] = idx
        if use_node_matrix and par is None:
            M = np.eye(4, dtype=np.float64)
            M[:3, 3] = t_loc
            nd = pygltflib.Node(name=nm, matrix=M.reshape(16, order="F").tolist(), children=[])
        else:
            nd = pygltflib.Node(
                name=nm,
                translation=t_loc,
                rotation=[0.0, 0.0, 0.0, 1.0],
                scale=[1.0, 1.0, 1.0],
                children=[],
            )
        nodes.append(nd)
        if par is not None:
            p_idx = name_to_idx[par]
            nodes[p_idx].children.append(idx)
            world_pos[idx] = world_pos[p_idx] + np.asarray(t_loc, dtype=np.float64)
        else:
            world_pos[idx] = np.asarray(t_loc, dtype=np.float64)

    verts: list[list[float]] = []
    faces: list[list[int]] = []
    j0s: list[list[int]] = []
    w0s: list[list[float]] = []

    def _append_patch(pv, pf, pj, pw) -> int:
        base = len(verts)
        verts.extend(pv)
        faces.extend([[a + base, b + base, c + base] for a, b, c in pf])
        j0s.extend(pj)
        w0s.extend(pw)
        return base

    # 1. Connected torso trunk (y in [0.82, 1.56], x in [-0.14, +0.14], z in [-0.08, +0.08])
    ys_t = np.linspace(0.84, 1.56, 8)
    xs_t = np.linspace(-0.14, +0.14, 7)
    Xt, Yt = np.meshgrid(xs_t, ys_t)
    Zt = np.full_like(Xt, 0.04)
    pv, pf, pj, pw = _grid_patch(Xt, Yt, Zt, name_to_idx["chest"])
    # Mix hips/spine/spine1/chest weights & inject stray arm weight on ribcage to exercise cleanup!
    for i_loc, pt in enumerate(pv):
        y_v = pt[1]
        if y_v < 0.96:
            pj[i_loc] = [name_to_idx["hips"], name_to_idx["spine"], 0, 0]
            pw[i_loc] = [0.7, 0.3, 0.0, 0.0]
        elif y_v < 1.15:
            pj[i_loc] = [name_to_idx["spine"], name_to_idx["spine1"], name_to_idx["upper_arm_l"], 0]
            pw[i_loc] = [0.5, 0.4, 0.1, 0.0]
        elif y_v < 1.32:
            pj[i_loc] = [name_to_idx["spine1"], name_to_idx["chest"], name_to_idx["upper_arm_r"], 0]
            pw[i_loc] = [0.4, 0.5, 0.1, 0.0]
        else:
            pj[i_loc] = [name_to_idx["chest"], name_to_idx["neck"], 0, 0]
            pw[i_loc] = [0.85, 0.15, 0.0, 0.0]
    torso_base = _append_patch(pv, pf, pj, pw)

    # Crown & pouch vertices welded onto torso (+ back-hem counter-point when align_driver_palm so z_ctr == 0.0!)
    crown_idx = len(verts)
    back_z = -0.195 if align_driver_palm else 0.03
    verts.extend([[0.0, 1.83, 0.0], [-0.03, 1.70, back_z], [0.03, 1.70, 0.03]])
    j0s.extend([[name_to_idx["head"], 0, 0, 0]] * 3)
    w0s.extend([[1.0, 0.0, 0.0, 0.0]] * 3)
    faces.append([crown_idx, crown_idx + 1, crown_idx + 2])
    faces.append([torso_base + len(pv) - 1, crown_idx + 1, crown_idx + 2])

    # Pouch region vertices on right hip (x in [-0.23, -0.15], y in [0.82, 1.04], z in [-0.08, 0.06])
    xp_g, yp_g = np.meshgrid(np.linspace(-0.22, -0.15, 3), np.linspace(0.84, 1.02, 3))
    pv_p, pf_p, pj_p, pw_p = _grid_patch(xp_g, yp_g, np.full_like(xp_g, -0.02), name_to_idx["hips"])
    pouch_base = _append_patch(pv_p, pf_p, pj_p, pw_p)
    faces.append([torso_base, pouch_base, pouch_base + 1])

    # 2. Legs & Boots (both sides) connected to torso
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        sx = sgn * 0.09
        sh_i = name_to_idx[f"shin_{side}"]
        ft_i = name_to_idx[f"foot_{side}"]
        th_i = name_to_idx[f"thigh_{side}"]
        to_i = name_to_idx[f"toe_{side}"] if include_toes else ft_i

        # Boot shaft + foot sole + dorsal vamp with curvature peak around z=0.135
        # Dense grid so dorsal_h bins and sole_seeds_v are well-populated
        zs_f = np.linspace(-0.055, 0.195, 16)
        xs_f = np.linspace(sx - 0.042, sx + 0.042, 4)
        Xf, Zf = np.meshgrid(xs_f, zs_f)
        Yf_sole = np.zeros_like(Xf)
        pv_s, pf_s, pj_s, pw_s = _grid_patch(Xf, Yf_sole, Zf, ft_i)
        for ii, pt in enumerate(pv_s):
            if pt[2] > 0.11:
                pj_s[ii] = [to_i, ft_i, 0, 0]
                pw_s[ii] = [0.8, 0.2, 0.0, 0.0]
        sole_b = _append_patch(pv_s, pf_s, pj_s, pw_s)

        # Dorsal vamp profile (steep drop across z in [0.06, 0.14] then flat toebox)
        Yf_dors = 0.042 + 0.065 * np.exp(-np.maximum(0.0, Zf - 0.03) / 0.05)
        pv_d, pf_d, pj_d, pw_d = _grid_patch(Xf, Yf_dors, Zf, ft_i)
        dors_b = _append_patch(pv_d, pf_d, pj_d, pw_d)
        faces.append([sole_b, dors_b, sole_b + 1])

        # Shin / thigh shaft connecting sole up to hips
        ys_leg = np.linspace(0.06, 0.88, 10)
        xs_leg = np.linspace(sx - 0.035, sx + 0.035, 3)
        Xl, Yl = np.meshgrid(xs_leg, ys_leg)
        Zl = np.full_like(Xl, 0.0)
        pv_l, pf_l, pj_l, pw_l = _grid_patch(Xl, Yl, Zl, sh_i)
        for ii, pt in enumerate(pv_l):
            if pt[1] > 0.52:
                pj_l[ii] = [th_i, sh_i, 0, 0]
                pw_l[ii] = [0.85, 0.15, 0.0, 0.0]
            elif pt[1] < 0.16:
                pj_l[ii] = [ft_i, sh_i, 0, 0]
                pw_l[ii] = [0.6, 0.4, 0.0, 0.0]
        leg_b = _append_patch(pv_l, pf_l, pj_l, pw_l)
        faces.append([dors_b, leg_b, leg_b + 1])
        faces.append([torso_base, leg_b + len(pv_l) - 1, leg_b + len(pv_l) - 2])

        if include_coat:
            # Coat-to-trouser bridge triangle on left/right front coat
            c_idx = name_to_idx[f"coat_front_{side}_01"]
            cb = len(verts)
            verts.extend([[sx, 0.72, 0.08], [sx + sgn * 0.03, 0.65, 0.08], [sx, 0.60, 0.06]])
            j0s.extend([[c_idx, 0, 0, 0], [c_idx, th_i, 0, 0], [th_i, 0, 0, 0]])
            w0s.extend([[1.0, 0.0, 0.0, 0.0], [0.6, 0.4, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]])
            faces.append([cb, cb + 1, cb + 2])
            faces.append([leg_b + len(pv_l) - 3, cb, cb + 2])

        # 3. Arms + Dense Hands + Separated 4-Finger & Thumb Tubes (<= 4.5 mm spacing for cKDTree r=5.8mm!)
        ua_i = name_to_idx[f"upper_arm_{side}"]
        fa_i = name_to_idx[f"forearm_{side}"]
        hd_i = name_to_idx[f"hand_{side}"]
        p_ua = world_pos[ua_i]
        p_fa = world_pos[fa_i]
        p_hd = world_pos[hd_i]

        # Upper arm -> forearm -> wrist bridge connected to torso
        ts_arm = np.linspace(0.0, 1.0, 12)
        zs_arm = np.array([-0.015, 0.0, 0.015])
        Xa = np.zeros((len(ts_arm), 3))
        Ya = np.zeros((len(ts_arm), 3))
        Za = np.zeros((len(ts_arm), 3))
        for r_i, tv in enumerate(ts_arm):
            pt_c = (1.0 - tv) * p_ua + tv * p_hd if tv < 0.5 else (1.0 - (tv - 0.5) * 2.0) * p_fa + (tv - 0.5) * 2.0 * p_hd
            if tv < 0.5:
                pt_c = (1.0 - tv * 2.0) * p_ua + (tv * 2.0) * p_fa
            Xa[r_i, :] = pt_c[0]
            Ya[r_i, :] = pt_c[1]
            Za[r_i, :] = pt_c[2] + zs_arm
        pv_a, pf_a, pj_a, pw_a = _grid_patch(Xa, Ya, Za, fa_i)
        for ii, pt in enumerate(pv_a):
            if pt[1] > p_fa[1]:
                # Inject small stray chest weight on distal upper arm to hit torso cleanup!
                pj_a[ii] = [ua_i, name_to_idx["chest"], 0, 0]
                pw_a[ii] = [0.85, 0.15, 0.0, 0.0]
            elif pt[1] > p_hd[1] + 0.015:
                pj_a[ii] = [fa_i, hd_i, 0, 0]
                pw_a[ii] = [0.80, 0.20, 0.0, 0.0]
            else:
                pj_a[ii] = [hd_i, fa_i, 0, 0]
                pw_a[ii] = [0.85, 0.15, 0.0, 0.0]
        arm_b = _append_patch(pv_a, pf_a, pj_a, pw_a)
        faces.append([torso_base + len(pv) - 1, arm_b, arm_b + 1])

        # Palm patch from y = p_hd[1] down to p_hd[1] - 0.105 (dense <=4.5mm for cKDTree; compact for driver test)
        n_py, n_pz = (8, 8) if align_driver_palm else (22, 22)
        ys_palm = np.linspace(p_hd[1] - 0.005, p_hd[1] - 0.105, n_py)
        zs_palm = np.linspace(p_hd[2] - 0.040, p_hd[2] + 0.056, n_pz)
        Zp, Yp = np.meshgrid(zs_palm, ys_palm)
        Xp = np.full_like(Yp, p_hd[0])
        pv_pm, pf_pm, pj_pm, pw_pm = _grid_patch(Xp, Yp, Zp, hd_i)
        if include_fingers and finger_bleed:
            th0 = name_to_idx[f"finger_{side}_thumb_0"]
            ix0 = name_to_idx[f"finger_{side}_index_0"]
            for ii in range(len(pv_pm)):
                pj_pm[ii] = [hd_i, th0, ix0, 0]
                pw_pm[ii] = [0.5, 0.25, 0.25, 0.0]
        palm_b = _append_patch(pv_pm, pf_pm, pj_pm, pw_pm)
        faces.append([arm_b + len(pv_a) - 2, palm_b, palm_b + 1])

        # 4-finger 3D volume below y = p_hd[1] - 0.105 down to p_hd[1] - 0.185 (78 mm Z-width -> >= 18 mm interdigit pitch)
        n_4y, n_4z = (8, 10) if align_driver_palm else (19, 19)
        dx_layers = (+0.0045, -0.0058) if align_driver_palm else (+0.0045, -0.0005, -0.0058)
        ys_4f = np.linspace(p_hd[1] - 0.105, p_hd[1] - 0.185, n_4y)
        zs_4f = np.linspace(p_hd[2] - 0.040, p_hd[2] + 0.038, n_4z)
        Z4, Y4 = np.meshgrid(zs_4f, ys_4f)
        prev_layer_b = None
        f4_b = -1
        for dx_layer in dx_layers:
            X4 = np.full_like(Y4, p_hd[0] + sgn * dx_layer)
            pv_4f, pf_4f, pj_4f, pw_4f = _grid_patch(X4, Y4, Z4, hd_i)
            if include_fingers and finger_bleed:
                th0 = name_to_idx[f"finger_{side}_thumb_0"]
                ix0 = name_to_idx[f"finger_{side}_index_0"]
                for ii in range(len(pv_4f)):
                    pj_4f[ii] = [ix0, th0, hd_i, 0]
                    pw_4f[ii] = [0.5, 0.3, 0.2, 0.0]
            cur_b = _append_patch(pv_4f, pf_4f, pj_4f, pw_4f)
            if f4_b < 0:
                f4_b = cur_b
            if prev_layer_b is not None:
                # Stitch adjacent sheets along top and bottom rows so all sheets form 1 connected component
                faces.append([prev_layer_b, cur_b, cur_b + 1])
                faces.append([prev_layer_b + len(pv_4f) - 1, cur_b + len(pv_4f) - 1, cur_b + len(pv_4f) - 2])
            prev_layer_b = cur_b
        # Stitch top row of 4-finger volume to bottom row of palm
        faces.append([palm_b + (len(ys_palm) - 1) * len(zs_palm), f4_b, f4_b + 1])

        # Thumb tube branching from palm at y = p_hd[1] - 0.065 -> down to y = p_hd[1] - 0.155
        n_ty = 15 if align_driver_palm else 22
        ys_th = np.linspace(p_hd[1] - 0.065, p_hd[1] - 0.155, n_ty)
        zs_th = np.linspace(p_hd[2] + 0.056, p_hd[2] + 0.072, 4)
        Zt_th, Yt_th = np.meshgrid(zs_th, ys_th)
        # Slope x smoothly from p_hd[0] at top (palm weld) to p_hd[0] - sgn*0.034 at bottom
        t_th_frac = np.linspace(0.0, 1.0, len(ys_th))[:, None]
        Xt_th = p_hd[0] - sgn * (0.004 + 0.032 * t_th_frac) * np.ones_like(Zt_th)
        pv_th, pf_th, pj_th, pw_th = _grid_patch(Xt_th, Yt_th, Zt_th, hd_i)
        th_b = _append_patch(pv_th, pf_th, pj_th, pw_th)
        # Connect top of thumb tube to upper-anterior corner of palm (above y = p_hd[1] - 0.114!)
        palm_th_row = (len(ys_palm) // 2)
        palm_th_anchor = palm_b + palm_th_row * len(zs_palm) + (len(zs_palm) - 1)
        faces.append([palm_th_anchor, th_b, th_b + 1])

        # Tiny disconnected micro-island near hand (hits micro-island healing in _compile_anatomical_5finger_hands_canonical)
        if not include_armor:
            ib = len(verts)
            verts.extend([
                [p_hd[0] + sgn * 0.025, p_hd[1] - 0.050, p_hd[2]],
                [p_hd[0] + sgn * 0.028, p_hd[1] - 0.052, p_hd[2] + 0.002],
                [p_hd[0] + sgn * 0.025, p_hd[1] - 0.054, p_hd[2] - 0.002],
            ])
            j0s.extend([[hd_i, 0, 0, 0]] * 3)
            w0s.extend([[1.0, 0.0, 0.0, 0.0]] * 3)
            faces.append([ib, ib + 1, ib + 2])

        if include_armor:
            # Disconnected pauldron (sgn * x > 0.10, y_min >= 1.37)
            pb = len(verts)
            verts.extend([
                [sgn * 0.18, 1.40, -0.02],
                [sgn * 0.22, 1.42, +0.02],
                [sgn * 0.20, 1.45, 0.00],
            ])
            j0s.extend([[ua_i, 0, 0, 0]] * 3)
            w0s.extend([[1.0, 0.0, 0.0, 0.0]] * 3)
            faces.append([pb, pb + 1, pb + 2])
            # Disconnected bracer (sgn * x > 0.22, y_min >= 0.96, y_max <= 1.22)
            bb = len(verts)
            verts.extend([
                [sgn * 0.29, 1.05, -0.01],
                [sgn * 0.31, 1.08, +0.02],
                [sgn * 0.30, 1.12, 0.00],
            ])
            j0s.extend([[fa_i, 0, 0, 0]] * 3)
            w0s.extend([[1.0, 0.0, 0.0, 0.0]] * 3)
            faces.append([bb, bb + 1, bb + 2])

    if uv_seam_dups:
        # Duplicate the first 3 vertices at exact same 3D coordinates (r=0 <= 2e-5) to exercise UV-seam welding
        db = len(verts)
        for k in range(3):
            verts.append(list(verts[k]))
            j0s.append(list(j0s[k]))
            w0s.append(list(w0s[k]))
        faces.append([db, db + 1, db + 2])

    V_arr = np.asarray(verts, dtype="<f4")
    F_arr = np.asarray(faces, dtype="<u4").reshape(-1)
    J_arr = np.asarray(j0s, dtype="<u2")
    W_arr = np.asarray(w0s, dtype="<f4")
    N_arr = np.broadcast_to(np.array([[0.0, 0.0, 1.0]], dtype="<f4"), V_arr.shape).copy()

    ibms = np.zeros((len(joint_specs), 16), dtype="<f4")
    for ji in range(len(joint_specs)):
        G_m = np.eye(4, dtype=np.float64)
        G_m[:3, 3] = world_pos[ji]
        ibms[ji] = np.linalg.inv(G_m).astype(np.float32).reshape(16, order="F")

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    meshes: list[pygltflib.Mesh] = []
    mesh_nids: list[int] = []
    if mesh_at_index_2:
        dv = np.array([[0.0, 1.55, 0.0], [0.01, 1.55, 0.0], [0.0, 1.56, 0.0]], dtype="<f4")
        di = np.array([0, 1, 2], dtype="<u4")
        dj = np.zeros((3, 4), dtype="<u2")
        dw = np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype="<f4")
        dp = _add_gltf_accessor(blob, bvs, accs, dv, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
        dx = _add_gltf_accessor(blob, bvs, accs, di, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
        dja = _add_gltf_accessor(blob, bvs, accs, dj, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
        dwa = _add_gltf_accessor(blob, bvs, accs, dw, pygltflib.FLOAT, pygltflib.VEC4)
        dummy_pr = pygltflib.Primitive(
            attributes=pygltflib.Attributes(POSITION=dp, JOINTS_0=dja, WEIGHTS_0=dwa),
            indices=dx,
        )
        for dnm in ("EyeL", "EyeR"):
            mi = len(meshes)
            meshes.append(pygltflib.Mesh(name=dnm, primitives=[dummy_pr]))
            nid = len(nodes)
            nodes.append(pygltflib.Node(name=dnm, mesh=mi, skin=0, children=[]))
            mesh_nids.append(nid)

    pos_acc = _add_gltf_accessor(blob, bvs, accs, V_arr, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    idx_acc = _add_gltf_accessor(blob, bvs, accs, F_arr, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    j0_acc = _add_gltf_accessor(blob, bvs, accs, J_arr, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w0_acc = _add_gltf_accessor(blob, bvs, accs, W_arr, pygltflib.FLOAT, pygltflib.VEC4)
    attrs = pygltflib.Attributes(POSITION=pos_acc, JOINTS_0=j0_acc, WEIGHTS_0=w0_acc)
    if include_normals:
        attrs.NORMAL = _add_gltf_accessor(blob, bvs, accs, N_arr, pygltflib.FLOAT, pygltflib.VEC3)
    ibm_acc = _add_gltf_accessor(blob, bvs, accs, ibms, pygltflib.FLOAT, pygltflib.MAT4)

    body_mi = len(meshes)
    meshes.append(pygltflib.Mesh(name="HeroBody", primitives=[pygltflib.Primitive(attributes=attrs, indices=idx_acc)]))
    body_nid = len(nodes)
    nodes.append(pygltflib.Node(name="HeroBody", mesh=body_mi, skin=0, children=[]))
    mesh_nids.append(body_nid)

    root_container = len(nodes)
    nodes.append(
        pygltflib.Node(
            name="HeroContainer",
            translation=[0.0, 0.0, 0.0],
            rotation=[0.0, 0.0, 0.0, 1.0],
            scale=[container_scale, container_scale, container_scale],
            children=[0, *mesh_nids],
        )
    )

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[root_container])],
        nodes=nodes,
        skins=[pygltflib.Skin(joints=list(range(len(joint_specs))), inverseBindMatrices=ibm_acc)],
        meshes=meshes,
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


def _build_synthetic_arachnid_glb(out_path: Path, *, include_pair4_bones: bool = False) -> Path:
    """Build a synthetic 8-leg arachnid GLB with 8 dense floor-reaching leg chains."""
    nodes: list[pygltflib.Node] = []
    name_to_idx: dict[str, int] = {}
    world_pos: dict[int, np.ndarray] = {}

    def _add_joint(nm: str, par: str | None, wpos: list[float]) -> int:
        idx = len(nodes)
        name_to_idx[nm] = idx
        wp = np.asarray(wpos, dtype=np.float64)
        world_pos[idx] = wp
        if par is None:
            t_loc = wp.tolist()
        else:
            p_idx = name_to_idx[par]
            t_loc = (wp - world_pos[p_idx]).tolist()
            nodes[p_idx].children.append(idx)
        nodes.append(pygltflib.Node(name=nm, translation=t_loc, rotation=[0.0, 0.0, 0.0, 1.0], scale=[1.0, 1.0, 1.0], children=[]))
        return idx

    _add_joint("core_0", None, [0.0, 0.16, 0.0])
    _add_joint("abdomen_0", "core_0", [0.0, 0.18, -0.22])
    _add_joint("palp_l", "core_0", [+0.06, 0.10, +0.20])

    leg_z = {1: +0.26, 2: +0.08, 3: -0.09, 4: -0.26}
    leg_geom: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    pairs_to_rig = (1, 2, 3, 4) if include_pair4_bones else (1, 2, 3)

    for pair in (1, 2, 3, 4):
        z_base = leg_z[pair]
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            pref = f"leg_{pair}_{side}"
            p0 = np.array([sgn * 0.13, 0.14, z_base], dtype=np.float64)
            p1 = np.array([sgn * 0.26, 0.26, z_base + 0.01], dtype=np.float64)
            p2 = np.array([sgn * 0.37, -0.01, z_base + 0.02], dtype=np.float64)
            p_claw = np.array([sgn * 0.42, -0.18, z_base + 0.025], dtype=np.float64)
            leg_geom[pref] = (p0, p1, p2, p_claw)
            if pair in pairs_to_rig:
                _add_joint(f"{pref}_0", "core_0", p0.tolist())
                _add_joint(f"{pref}_1", f"{pref}_0", p1.tolist())
                _add_joint(f"{pref}_2", f"{pref}_1", p2.tolist())

    n_joints = len(nodes)
    verts: list[list[float]] = []
    faces: list[list[int]] = []
    j0s: list[list[int]] = []
    w0s: list[list[float]] = []

    # Core thorax prism
    core_pts = [
        [-0.08, 0.16, +0.16], [+0.08, 0.16, +0.16], [0.0, 0.24, 0.0],
        [-0.08, 0.16, -0.16], [+0.08, 0.16, -0.16], [0.0, 0.06, 0.0],
    ]
    for pt in core_pts:
        verts.append(pt)
        j0s.append([0, 0, 0, 0])
        w0s.append([1.0, 0.0, 0.0, 0.0])
    faces.extend([[0, 1, 2], [2, 3, 4], [0, 3, 5], [1, 4, 5]])

    # Build dense polyline vertex chains along all 8 legs (<= 4.5 mm step -> bridges cKDTree r=7mm!)
    for pair in (1, 2, 3, 4):
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            pref = f"leg_{pair}_{side}"
            p0, p1, p2, p_claw = leg_geom[pref]
            rigged = pair in pairs_to_rig
            segments = [
                (p0, p1, 45, name_to_idx[f"{pref}_0"] if rigged else 0),
                (p1, p2, 65, name_to_idx[f"{pref}_1"] if rigged else 0),
                (p2, p_claw, 48, name_to_idx[f"{pref}_2"] if rigged else 0),
            ]
            leg_start = len(verts)
            for a_pt, b_pt, n_seg, j_assign in segments:
                for t_v in np.linspace(0.0, 1.0, n_seg, endpoint=False):
                    pt = (1.0 - t_v) * a_pt + t_v * b_pt
                    verts.append(pt.tolist())
                    j0s.append([j_assign, 0, 0, 0])
                    w0s.append([1.0, 0.0, 0.0, 0.0])
            # Add a 10-vertex floor claw cluster right at p_claw (y in [0.000, 0.012])
            j_tip = name_to_idx[f"{pref}_2"] if rigged else 0
            for dx, dy, dz in (
                (0.0, -0.002, 0.0), (0.003, 0.0, 0.002), (-0.003, 0.0, -0.002),
                (0.002, 0.002, -0.002), (-0.002, 0.002, 0.002), (0.0, 0.004, 0.003),
                (0.003, 0.005, 0.0), (-0.003, 0.005, 0.0), (0.0, 0.006, -0.003),
                (0.002, 0.008, 0.002),
            ):
                verts.append((p_claw + np.array([dx, dy, dz])).tolist())
                j0s.append([j_tip, 0, 0, 0])
                w0s.append([1.0, 0.0, 0.0, 0.0])
            leg_end = len(verts)
            for vi in range(leg_start, leg_end - 2):
                faces.append([vi, vi + 1, vi + 2])

    V_arr = np.asarray(verts, dtype="<f4")
    F_arr = np.asarray(faces, dtype="<u4").reshape(-1)
    J_arr = np.asarray(j0s, dtype="<u2")
    W_arr = np.asarray(w0s, dtype="<f4")
    ibms = np.zeros((n_joints, 16), dtype="<f4")
    for ji in range(n_joints):
        Gm = np.eye(4, dtype=np.float64)
        Gm[:3, 3] = world_pos[ji]
        ibms[ji] = np.linalg.inv(Gm).astype(np.float32).reshape(16, order="F")

    mesh_nid = len(nodes)
    nodes.append(pygltflib.Node(name="SpiderMesh", mesh=0, skin=0, children=[]))
    root_c = len(nodes)
    nodes.append(pygltflib.Node(name="SpiderContainer", children=[0, mesh_nid]))

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []
    pos_acc = _add_gltf_accessor(blob, bvs, accs, V_arr, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    idx_acc = _add_gltf_accessor(blob, bvs, accs, F_arr, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    j0_acc = _add_gltf_accessor(blob, bvs, accs, J_arr, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w0_acc = _add_gltf_accessor(blob, bvs, accs, W_arr, pygltflib.FLOAT, pygltflib.VEC4)
    ibm_acc = _add_gltf_accessor(blob, bvs, accs, ibms, pygltflib.FLOAT, pygltflib.MAT4)

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[root_c])],
        nodes=nodes,
        skins=[pygltflib.Skin(joints=list(range(n_joints)), inverseBindMatrices=ibm_acc)],
        meshes=[
            pygltflib.Mesh(
                name="SpiderBody",
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=pos_acc, JOINTS_0=j0_acc, WEIGHTS_0=w0_acc),
                        indices=idx_acc,
                    )
                ],
            )
        ],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# 1. gate_smoothness_sparc_ldlj.py
# ---------------------------------------------------------------------------


def test_smoothness_sparc_ldlj_edge_cases_sgemm_daylight_and_spdx_violations() -> None:
    """Exercise all edge branches of SPARC, LDLJ-V, SGEMM daylight gate, and SPDX violation checks."""
    # SPARC edge branches: short signal, zero signal, amp_th above 1.0, zero-frequency cutoff
    assert GSS.sparc_metric(np.array([1.0, 2.0, 3.0]), 60.0) == 0.0
    assert GSS.sparc_metric(np.zeros(32), 60.0) == 0.0
    assert GSS.sparc_metric(np.sin(np.linspace(0.0, 6.0, 64)), 60.0, amp_th=1.5) == 0.0
    assert GSS.sparc_metric(np.ones(32), 60.0, fc=0.0) == 0.0

    # LDLJ-V edge branches: short signal and zero-peak signal (1D and 3D)
    assert GSS.ldlj_v_metric(np.array([1.0, 2.0]), 60.0) == 0.0
    assert GSS.ldlj_v_metric(np.zeros(16), 60.0) == 0.0
    assert GSS.ldlj_v_metric(np.zeros((16, 3)), 60.0) == 0.0

    # SGEMM LBS operand + verify_sgemm_mesh_daylight: overlapping, non-overlapping, empty, extra_world_zones
    pos_bind = np.array(
        [
            [0.00, 0.00, 0.00],
            [0.00, 0.05, 0.00],
            [0.04, 0.00, 0.00],
            [0.04, 0.05, 0.00],
            [0.50, 0.00, 0.00],
            [0.50, 0.05, 0.00],
        ],
        dtype=np.float32,
    )
    j0 = np.array([[0, 1, 0, 0]] * 6, dtype=np.int32)
    w0 = np.array([[0.8, 0.2, 0.0, 0.0]] * 5 + [[0.0, 0.0, 0.0, 0.0]], dtype=np.float32)
    W_sg = GSS.prebake_sgemm_skin_operand(pos_bind, j0, w0, n_joints=2)
    assert W_sg.shape == (8, 6)

    F_frames = 10
    M_skin = np.zeros((F_frames, 2, 3, 4), dtype=np.float32)
    M_skin[:, :, 0, 0] = 1.0
    M_skin[:, :, 1, 1] = 1.0
    M_skin[:, :, 2, 2] = 1.0
    blade_pts = np.broadcast_to(np.array([[[0.02, 0.02, 0.0]]], dtype=np.float32), (F_frames, 1, 3)).copy()
    far_pts = np.broadcast_to(np.array([[[0.80, 0.02, 0.0]]], dtype=np.float32), (F_frames, 1, 3)).copy()

    res_pass = GSS.verify_sgemm_mesh_daylight(
        M_skin,
        W_sg,
        [
            ("close_pair", np.array([0, 1]), np.array([2, 3]), 20.0),
            ("far_pair", np.array([0, 1]), np.array([4, 5]), 15.0),
            ("empty_pair", np.array([], dtype=np.int32), np.array([0, 1]), 10.0),
            ("extra_a", "blade", np.array([4, 5]), 20.0),
            ("extra_b", np.array([0, 1]), "far_zone", 20.0),
        ],
        extra_world_zones={"blade": blade_pts, "far_zone": far_pts},
        broadphase_margin_m=0.10,
        frame_chunk=4,
    )
    assert res_pass["passed"] is True
    assert res_pass["zones"]["close_pair"]["min_mm"] >= 39.0
    assert res_pass["zones"]["empty_pair"]["min_mm"] == 999.0

    # Fail daylight check when blade penetrates close zone
    res_fail = GSS.verify_sgemm_mesh_daylight(
        M_skin,
        W_sg,
        [("blade_hit", "blade", np.array([0, 1]), 30.0)],
        extra_world_zones={"blade": blade_pts},
        broadphase_margin_m=0.10,
    )
    assert res_fail["passed"] is False
    assert res_fail["zones"]["blade_hit"]["passed"] is False

    # SPDX violations: barred token, unapproved license, CMU missing NSF notice
    bad_spdx = GSS.verify_spdx_permissive_stack(
        {
            "BadGPL": {"spdx": "GPL-3.0", "attribution": "someone"},
            "BadCMU": {"spdx": "CMU-Permissive", "attribution": "missing grant code"},
            "BadCustom": {"spdx": "Proprietary", "attribution": "AMASS"},
        }
    )
    assert bad_spdx["passed"] is False
    assert len(bad_spdx["violations"]) >= 4


# ---------------------------------------------------------------------------
# 2. gate_gait_naturalness.py
# ---------------------------------------------------------------------------


def _make_passing_gait_series(*, with_pert: bool = True, use_cadence_series: bool = False, include_elbow: bool = True) -> dict[str, object]:
    """Build a synthetic biomechanical time series that cleanly passes all 21 naturalness clauses."""
    n = 360
    t = np.linspace(0.0, 6.0, n)
    # Cadence = 100 spm => stride freq = 100 / 120 = 5/6 Hz (period 1.2 s)
    f_stride = 100.0 / 120.0
    phase = (2.0 * math.pi * f_stride * t) % (2.0 * math.pi)
    gc_pct = (phase / (2.0 * math.pi)) * 100.0

    # Speed 1.25 m/s => step_len = 60*1.25/100 = 0.75 m >= 0.72, WR = 750/100 = 7.5 in [6.8, 8.6]
    y_fwd = 1.25 * t
    z_stand = 0.92
    z_com = np.full(n, 0.90)  # 0.90 / 0.92 = 0.978 >= 0.965

    # Bimodal knee curve: IC~5 deg, LR~17 deg, TS~4 deg, Sw~62 deg
    knee = (
        5.0
        + 12.0 * np.exp(-0.5 * ((gc_pct - 15.0) / 4.5) ** 2)
        - 1.0 * np.exp(-0.5 * ((gc_pct - 40.0) / 5.0) ** 2)
        + 57.0 * np.exp(-0.5 * ((gc_pct - 75.0) / 6.5) ** 2)
    )
    foot_pitch = np.where((gc_pct <= 8.0) | (gc_pct >= 95.0), 21.0, 2.0)
    mtp = 44.0 * np.exp(-0.5 * ((gc_pct - 55.0) / 6.0) ** 2)
    pelvis_obliq = 1.5 * np.sin(phase)  # p98-p2 ~ 3.0 in [1.4, 4.2]
    pelvis_yaw = 2.5 * np.sin(phase)    # p98-p2 ~ 5.0 <= 6.8
    # Thorax counter-rotated by 145 deg relative to pelvis, spine_yaw = thorax - pelvis ROM ~ 14 deg in [10, 20]
    thorax_yaw = 5.0 * np.sin(phase + math.radians(145.0))
    sh_abd = np.full(n, 18.0)           # in [15.0, 21.5]
    sh_flex = 16.5 * np.sin(phase)      # p98-p2 ~ 33 >= 28

    g_pert = np.zeros(n)
    if with_pert:
        g_pert[150:210] = 0.5

    series: dict[str, object] = {
        "t": t,
        "g_pert": g_pert,
        "z_com": z_com,
        "z_stand_anat": z_stand,
        "y_fwd": y_fwd,
        "step_width_cm": np.full(n, 18.0),
        "phi_bank_deg": np.full(n, 0.15),
        "phase_l_rad": phase,
        "knee_l_deg": knee,
        "foot_pitch_l_deg": foot_pitch,
        "mtp_l_deg": mtp,
        "pelvis_obliq_deg": pelvis_obliq,
        "pelvis_yaw_deg": pelvis_yaw,
        "thorax_yaw_deg": thorax_yaw,
        "sh_abd_deg": sh_abd,
        "sh_flex_deg": sh_flex,
        "cuff_cor_max_deg": np.full(n, 2.1),
        "fell": 0.0,
        "resync_time_s": 1.10,
    }
    if use_cadence_series:
        series["cadence_spm_series"] = np.full(n, 100.0)
    else:
        # Step switches every 0.6 s (36 samples) -> median dt_step = 0.6 s -> 100 spm
        series["step_switch_indices"] = np.arange(10, n, 36, dtype=np.float64)
    if include_elbow:
        series["elbow_l_deg"] = 4.0 * np.sin(phase)  # ROM ~ 8 deg -> ratio ~ 0.24 <= 0.35
    return {"gait_telemetry_series": series}


def test_gait_naturalness_21clauses_and_frames_extraction() -> None:
    """Test 21/21 passing gait gate, step-switch / cadence-series / fallback / no-pert branches, and frames_24fps extraction."""
    res_pass = GGN.evaluate_gait_naturalness_21clauses(_make_passing_gait_series(with_pert=True, use_cadence_series=False, include_elbow=True))
    assert res_pass["passed"] is True, res_pass["failed_clause_ids"]
    assert res_pass["passed_clauses"] == 21
    assert res_pass["total_clauses"] == 21

    # No-perturbation split + cadence_spm_series + no elbow_l_deg fallback
    res_nopert = GGN.evaluate_gait_naturalness_21clauses(_make_passing_gait_series(with_pert=False, use_cadence_series=True, include_elbow=False))
    assert res_nopert["passed"] is True, res_nopert["failed_clause_ids"]

    # Sparse step_switch_indices (<2 in post window) + constant yaw (hits phase_lag_deg = 0.0 branch) + fell=1
    traj_fail = _make_passing_gait_series(with_pert=True)
    s = dict(traj_fail["gait_telemetry_series"])
    s["step_switch_indices"] = np.array([5.0, 15.0, 25.0])  # none in W_post
    s["pelvis_yaw_deg"] = np.zeros(360)
    s["thorax_yaw_deg"] = np.zeros(360)
    s["fell"] = 1.0
    res_fail = GGN.evaluate_gait_naturalness_21clauses({"gait_telemetry_series": s})
    assert res_fail["passed"] is False
    assert "W_REC_G11_SHOVE_RESYNC" in res_fail["failed_clause_ids"]
    assert "W_PRE_G9_COUNTER_ROT" in res_fail["failed_clause_ids"]

    # Raw frames_24fps + bind_poses extraction path
    bind_poses = {
        "hips": {"pos": [0.0, 0.0, 0.92], "quat": [1.0, 0.0, 0.0, 0.0]},
        "chest": {"pos": [0.0, 0.0, 1.32], "quat": [1.0, 0.0, 0.0, 0.0]},
        "thigh_l": {"pos": [0.09, 0.0, 0.88], "quat": [1.0, 0.0, 0.0, 0.0]},
        "shin_l": {"pos": [0.09, 0.0, 0.48], "quat": [1.0, 0.0, 0.0, 0.0]},
        "upper_arm_l": {"pos": [0.20, 0.0, 1.40], "quat": [1.0, 0.0, 0.0, 0.0]},
        "forearm_l": {"pos": [0.36, 0.0, 1.16], "quat": [1.0, 0.0, 0.0, 0.0]},
        "foot_l": {"pos": [0.09, 0.0, 0.08], "quat": [1.0, 0.0, 0.0, 0.0]},
        "foot_r": {"pos": [-0.09, 0.0, 0.08], "quat": [1.0, 0.0, 0.0, 0.0]},
    }
    frames = []
    for i in range(48):
        t_i = i / 24.0
        q_rot = Rotation.from_euler("z", 0.05 * math.sin(2.0 * math.pi * t_i)).as_quat()  # xyzw
        q_wxyz = [float(q_rot[3]), float(q_rot[0]), float(q_rot[1]), float(q_rot[2])]
        bodies = {
            bn: {"pos": [p[0], p[1] - 1.0 * t_i, p[2]], "quat": q_wxyz}
            for bn, p in ((k, v["pos"]) for k, v in bind_poses.items())
        }
        frames.append({"t": t_i, "g_pert": 0.4 if 16 <= i <= 24 else 0.0, "stance_side": (i // 8) % 2, "bodies": bodies})
    ch = GGN.extract_kinematic_channels_from_traj({"frames_24fps": frames, "bind_poses": bind_poses})
    assert ch["t"].shape == (48,)
    assert ch["knee_l_deg"].shape == (48,)
    res_raw = GGN.evaluate_gait_naturalness_21clauses({"frames_24fps": frames, "bind_poses": bind_poses})
    assert res_raw["total_clauses"] == 21


def test_dual_order_bars_vlm_verdict_pass_and_all_andons() -> None:
    """Exercise passing Dual-Order BARS verdict plus every SGV contradiction and anti-sycophancy ANDON."""
    good_rulers = {
        "coronal_heels_inside_hip_plumb_lines": True,
        "terminal_stance_straight_knee_visible": True,
        "heel_first_strike_and_mtp_crease_visible": True,
        "calm_stance_lateral_sole_gap_visible": False,
        "arm_to_coat_gap_band": "clear_neutral",
        "inner_boot_daylight_no_catwalk_crossover": True,
    }
    axes = [
        "coronal_step_width", "upright_bimodal_knee", "tall_boot_3rocker",
        "flat_sole_planting", "relaxed_pendular_arms", "pelvis_counter_rot",
        "cadence_rhythm", "overall_naturalness",
    ]
    cand_scores = {ax: 5 if i < 4 else 4 for i, ax in enumerate(axes)}
    f2_scores = {ax: 2 if i < 4 else 3 for i, ax in enumerate(axes)}
    f1_scores = {ax: 1 if i < 4 else 2 for i, ax in enumerate(axes)}

    verdict_ok = {
        "clips": {
            "cand": {"sgv_rulers": good_rulers, "bars_8axis": cand_scores},
            "f2": {"sgv_rulers": good_rulers, "bars_8axis": f2_scores},
            "f1": {"sgv_rulers": good_rulers, "bars_8axis": f1_scores},
        }
    }
    r_ok = GGN.verify_dual_order_bars_vlm_verdict(
        verdict_ok, verdict_ok, candidate_key="cand", foil1_s85_2_key="f1", foil2_planted_key="f2"
    )
    assert r_ok["passed"] is True
    assert r_ok["andons"] == []

    # Trigger all 6 SGV contradictions + low candidate + sycophancy + order violation
    bad_rulers = {
        "coronal_heels_inside_hip_plumb_lines": False,
        "terminal_stance_straight_knee_visible": False,
        "heel_first_strike_and_mtp_crease_visible": False,
        "calm_stance_lateral_sole_gap_visible": True,
        "arm_to_coat_gap_band": "wide_apose_flare",
        "inner_boot_daylight_no_catwalk_crossover": False,
    }
    verdict_contradict = {
        "clips": {
            "cand": {"sgv_rulers": bad_rulers, "bars_8axis": {ax: 4 for ax in axes}},
            "f2": {"sgv_rulers": good_rulers, "bars_8axis": {ax: 3 for ax in axes}},
            "f1": {"sgv_rulers": good_rulers, "bars_8axis": {ax: 4 for ax in axes}},
        }
    }
    verdict_missing = {
        "clips": {
            "cand": {"sgv_rulers": good_rulers, "bars_8axis": {"a": 5}},  # invalid count != 8
        }
    }
    r_bad = GGN.verify_dual_order_bars_vlm_verdict(
        verdict_contradict, verdict_missing, candidate_key="cand", foil1_s85_2_key="f1", foil2_planted_key="f2"
    )
    assert r_bad["passed"] is False
    joined = "\n".join(r_bad["andons"])
    for needle in (
        "VLM_RATIONALE_CONTRADICTION",
        "CANDIDATE_BELOW_RELEASE_BAR",
        "VLM_SYCOPHANCY_OR_DRIFT",
        "VLM_ORDER_INVARIANCE_VIOLATION",
        "MISSING_CLIP",
        "INVALID_BARS_COUNT",
    ):
        assert needle in joined


# ---------------------------------------------------------------------------
# 3. mesh_extremity_gate.py
# ---------------------------------------------------------------------------


def test_mesh_extremity_gate_adjacency_and_full_hard_gate() -> None:
    """Exercise build_adjacent_face_pairs (empty, welded seams, non-manifold) and all 6 hard gate blocks."""
    # Empty faces
    fa, fb, e0, e1 = MEG.build_adjacent_face_pairs(np.zeros((0, 3), dtype=np.int32), np.zeros((0, 3), dtype=np.float32))
    assert len(fa) == 0

    # Mesh with interior manifold edge, UV-seam duplicate edge, degenerate edge, and 3-face non-manifold edge
    v_rest = np.array(
        [
            [0.0, 0.0, 0.0],
            [0.1, 0.0, 0.0],
            [0.0, 0.1, 0.0],
            [0.1, 0.1, 0.0],
            [0.1, 0.0, 0.0],  # UV seam duplicate of 1
            [0.0, 0.1, 0.0],  # UV seam duplicate of 2
            [0.05, 0.05, 0.1],
            # Sole vertices on floor z=0 (up_axis=2)
            [-0.08, 0.0, 0.001],
            [-0.06, 0.0, 0.001],
            # Coat vertices around capsule
            [0.05, 0.0, 0.50],
            [0.06, 0.0, 0.55],
            # Arm & torso vertices for lateral clearance
            [0.25, 0.0, 0.80],
            [0.12, 0.0, 0.80],
        ],
        dtype=np.float32,
    )
    faces = np.array(
        [
            [0, 1, 2],
            [4, 3, 5],  # welded across UV seam (1,2)==(4,5) -> manifold pair
            [1, 2, 6],  # 3rd face on edge (1,2) -> exercises prev_fi == -1 branch
            [1, 4, 0],  # degenerate edge ua==ub on (1,4)
        ],
        dtype=np.int32,
    )
    fa, fb, e0, e1 = MEG.build_adjacent_face_pairs(faces, v_rest)
    assert len(fa) >= 1

    T, n_b = 6, 2
    j_idx = np.zeros((len(v_rest), 4), dtype=np.int32)
    w_val = np.zeros((len(v_rest), 4), dtype=np.float32)
    w_val[:, 0] = 1.0
    m_skin = np.zeros((T, n_b, 3, 4), dtype=np.float32)
    m_skin[:, :, 0, 0] = 1.0
    m_skin[:, :, 1, 1] = 1.0
    m_skin[:, :, 2, 2] = 1.0

    # Identity distal quaternions (wxyz) -> ROM passes
    q_distal = np.broadcast_to(np.array([[[1.0, 0.0, 0.0, 0.0]] * 4], dtype=np.float32), (T, 4, 4)).copy()
    sole_groups = [(np.array([7, 8], dtype=np.int32), np.ones(T, dtype=bool))]
    coat_verts = np.array([9, 10], dtype=np.int32)
    cap_p0 = np.broadcast_to(np.array([[[0.0, 0.0, 0.45]]], dtype=np.float32), (T, 1, 3)).copy()
    cap_seg = np.broadcast_to(np.array([[[0.0, 0.0, 0.15]]], dtype=np.float32), (T, 1, 3)).copy()
    cap_radii = np.array([0.04], dtype=np.float32)
    arm_groups = [(np.array([11], dtype=np.int32), np.array([12], dtype=np.int32), +1.0)]

    res = MEG.run_hard_extremity_and_garment_gate(
        v_rest, j_idx, w_val, m_skin, q_distal,
        faces[:2], fa[:1], fb[:1], e0[:1], e1[:1],
        sole_groups,
        up_axis=2,
        coat_verts=coat_verts,
        cap_p0=cap_p0,
        cap_seg=cap_seg,
        cap_radii=cap_radii,
        arm_body_clearance_groups=arm_groups,
    )
    assert res["passed"] is True
    assert res["rom_ok"] is True
    assert res["max_sole_slip_mm_per_frame"] == 0.0
    assert res["min_arm_body_clearance_mm"] >= 100.0

    # Exercise explicit distal_axes, failing ROM + sole slip + empty/non-overlapping arm clearance + downsampling caps
    n_big = 2200
    v_big = np.zeros((n_big, 3), dtype=np.float32)
    v_big[:, 0] = np.linspace(0.0, 1.0, n_big)
    v_big[:, 1] = np.sin(np.linspace(0.0, 20.0, n_big)) * 0.05
    j_big = np.zeros((n_big, 4), dtype=np.int32)
    w_big = np.zeros((n_big, 4), dtype=np.float32)
    w_big[:, 0] = 1.0
    # 2100 adjacent pairs triggers len(adj_fa) > 2048 branch; >1024 sole, >2048 coat, >256 av, >384 bv
    rf_big = np.stack([np.arange(0, 2100), np.arange(1, 2101), np.arange(2, 2102)], axis=1).astype(np.int32)
    fa_big = np.arange(0, 2099, dtype=np.int32)
    fb_big = np.arange(1, 2100, dtype=np.int32)
    e0_big = np.arange(1, 2100, dtype=np.int32)
    e1_big = np.arange(2, 2101, dtype=np.int32)
    m_slip = m_skin[:3].copy()
    m_slip[1, 0, 0, 3] = 0.01  # 10 mm horizontal slip -> fails sole slip gate
    q_bad = q_distal[:3].copy()
    # 45 deg twist about Y -> exceeds tw_l
    q_bad[:, 0, :] = [math.cos(math.radians(22.5)), 0.0, math.sin(math.radians(22.5)), 0.0]
    axes_d = (
        np.broadcast_to(np.array([0.0, 1.0, 0.0], dtype=np.float32), (4, 3)),
        np.broadcast_to(np.array([1.0, 0.0, 0.0], dtype=np.float32), (4, 3)),
        np.broadcast_to(np.array([0.0, 0.0, 1.0], dtype=np.float32), (4, 3)),
    )
    res_big = MEG.run_hard_extremity_and_garment_gate(
        v_big, j_big, w_big, m_slip, q_bad,
        rf_big, fa_big, fb_big, e0_big, e1_big,
        [(np.arange(1100, dtype=np.int32), np.ones(3, dtype=bool)), (np.zeros(0, dtype=np.int32), np.ones(3, dtype=bool))],
        up_axis=2,
        coat_verts=np.arange(2100, dtype=np.int32),
        arm_body_clearance_groups=[(np.arange(300, dtype=np.int32), np.arange(400, 820, dtype=np.int32), +1.0)],
        distal_axes=axes_d,
    )
    assert res_big["passed"] is False
    assert res_big["rom_ok"] is False

    # Empty rigid_faces & empty q_rel_distal & no arm_body_clearance_groups + >4096 faces with empty adj_fa
    res_min = MEG.run_hard_extremity_and_garment_gate(
        v_big[:20], j_big[:20], w_big[:20], m_skin[:2], np.zeros((2, 0, 4), dtype=np.float32),
        np.zeros((0, 3), dtype=np.int32), np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32),
        np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32), [],
    )
    assert res_min["passed"] is True
    rf_4100 = np.tile(np.array([[0, 1, 2]], dtype=np.int32), (4100, 1))
    res_4100 = MEG.run_hard_extremity_and_garment_gate(
        v_rest[:3], j_idx[:3], w_val[:3], m_skin[:2], np.zeros((2, 0, 4), dtype=np.float32),
        rf_4100, np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32),
        np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32), [],
    )
    assert res_4100["passed"] is True


# ---------------------------------------------------------------------------
# 4. glb_rig_compiler.py
# ---------------------------------------------------------------------------


def test_glb_rig_compiler_math_ik_cones_and_biped_arachnid_compilers(tmp_path: Path) -> None:
    """Exercise all math helpers, banked boot IK, swing-twist cones, and biped + arachnid GLB compilers."""
    # Quaternion / smoothstep / ramp / welt bank gate helpers
    q1 = GRC.quat_normalize(np.array([-2.0, 0.0, 0.0, 0.0]))
    assert q1[0] > 0.0
    q_x = np.array([math.cos(0.3), math.sin(0.3), 0.0, 0.0])
    assert np.allclose(GRC.quat_mul(q_x, GRC.quat_conj(q_x)), [1.0, 0.0, 0.0, 0.0], atol=1e-12)
    v_rot = GRC.quat_rot_vec(q_x, np.array([0.0, 1.0, 0.0]))
    assert abs(float(np.linalg.norm(v_rot)) - 1.0) < 1e-12
    assert float(GRC.cubic_smoothstep(0.5)) == pytest.approx(0.5)
    assert float(GRC.quintic_smoothstep(0.5)) == pytest.approx(0.5)
    ramp = GRC.filleted_c1_ramp(np.array([0.0, 0.05, 0.5, 0.95, 1.0]), eps=0.15)
    assert ramp[0] == 0.0 and ramp[-1] == 1.0
    assert GRC.compute_welt_bank_gate(0.05, 0.09, 0.0) == 0.0
    assert GRC.compute_welt_bank_gate(0.30, 0.09, 0.5) == 1.0

    # All 4 branches of _rotmat_to_quat_xyzw (tr>0, R00 max, R11 max, R22 max)
    for rot_mat in (
        np.eye(3),
        np.diag([1.0, -1.0, -1.0]),
        np.diag([-1.0, 1.0, -1.0]),
        np.diag([-1.0, -1.0, 1.0]),
    ):
        q_xyzw = GRC._rotmat_to_quat_xyzw(rot_mat)
        assert abs(float(np.linalg.norm(q_xyzw)) - 1.0) < 1e-12

    # Banked boot 2-bone IK: both medial (+theta_cor) and lateral (-theta_cor) roll + vertical edge case
    p_kn1, p_ak1, phi1 = GRC.solve_banked_boot_2bone_ik(
        np.array([0.09, 0.0, 0.90]), np.array([0.30, 0.0, 0.0]),
        np.array([0.0, -1.0, 0.0]), np.array([-1.0, 0.0, 0.0]),
        0.42, 0.40, bank_gate=1.0,
    )
    assert phi1 > 0.0 and np.all(np.isfinite(p_kn1)) and np.all(np.isfinite(p_ak1))
    p_kn2, p_ak2, phi2 = GRC.solve_banked_boot_2bone_ik(
        np.array([0.09, 0.0, 0.90]), np.array([-0.15, 0.0, 0.0]),
        np.array([0.0, -1.0, 0.0]), np.array([-1.0, 0.0, 0.0]),
        0.42, 0.40, bank_gate=1.0,
    )
    assert phi2 < 0.0 and np.all(np.isfinite(p_kn2))

    # Swing-twist cone projection & topological post-IK clamp with wrist velocity lag
    q_big = Rotation.from_euler("xyz", [0.8, 0.6, 0.7]).as_quat()  # xyzw -> wxyz
    q_big_wxyz = np.array([q_big[3], q_big[0], q_big[1], q_big[2]])
    q_proj = GRC.project_swing_twist_cone(
        q_big_wxyz,
        np.array([0.0, 1.0, 0.0]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]),
        (-0.2, 0.2), (-0.3, 0.3), (-0.25, 0.25),
        eq_bias_s12=(0.05, -0.05), bias_blend=0.3,
    )
    assert abs(float(np.linalg.norm(q_proj)) - 1.0) < 1e-12

    parents = [-1, 0, 1]
    q_bind_loc = np.broadcast_to(np.array([[1.0, 0.0, 0.0, 0.0]]), (3, 4)).copy()
    q_pose_loc = q_bind_loc.copy()
    q_pose_loc[2] = q_big_wxyz
    specs = {
        2: {
            "e_twist": [0.0, 1.0, 0.0],
            "e1": [1.0, 0.0, 0.0],
            "e2": [0.0, 0.0, 1.0],
            "twist_lim": (-0.15, 0.15),
            "swing1_lim": (-0.25, 0.25),
            "swing2_lim": (-0.20, 0.20),
            "lag_blend": 0.5,
        }
    }
    q_loc_c, q_w_c = GRC.topological_post_ik_clamp_pass(
        parents, q_bind_loc, q_pose_loc, specs, wrist_world_vel={2: np.array([0.8, -0.2, 0.6])}
    )
    assert q_loc_c.shape == (3, 4) and q_w_c.shape == (3, 4)

    # Biped GLB compiler (without pre-existing toe_l/toe_r -> creates toes, reweights boots/bracers, smooths coat seam!)
    biped_src = _build_synthetic_biped_for_compilers(
        tmp_path / "biped_notoe.glb", include_toes=False, include_coat=True, use_node_matrix=True
    )
    biped_dst = tmp_path / "biped_toe_compiled.glb"
    res_b = GRC.compile_biped_boots_bracers_and_toes_glb(biped_src, biped_dst)
    assert biped_dst.is_file()
    assert res_b["boot_reweighted_verts"] > 0
    assert res_b["bracer_reweighted_verts"] > 0
    assert res_b["coat_seam_smoothed_verts"] > 0
    assert "l" in res_b["boots"] and "r" in res_b["boots"]

    # calibrate_anatomical_neutral_glb
    cal_nat = GRC.calibrate_anatomical_neutral_glb(biped_dst)
    assert cal_nat["rest_bind_ibm_identity_ok"] is True
    assert cal_nat["L_leg_m"] > 0.5

    # Arachnid 8-leg compiler: 6-leg input -> rigs 2 unrigged legs; second call hits already-rigged early return
    spider_6 = _build_synthetic_arachnid_glb(tmp_path / "spider_6leg.glb", include_pair4_bones=False)
    spider_8 = tmp_path / "spider_8leg.glb"
    res_sp = GRC.compile_arachnid_8leg_glb(spider_6, spider_8)
    assert spider_8.is_file()
    assert len(res_sp["added_legs"]) == 2
    assert res_sp["total_walking_legs"] == 8

    spider_8_noop = tmp_path / "spider_8leg_noop.glb"
    res_sp2 = GRC.compile_arachnid_8leg_glb(spider_8, spider_8_noop)
    assert res_sp2["added_legs"] == []

    # _overwrite_or_append_accessor with acc_idx=None and mismatched count (append branch)
    g_tmp = pygltflib.GLTF2().load(str(biped_dst))
    ba = bytearray(g_tmp.binary_blob())
    new_idx = GRC._overwrite_or_append_accessor(g_tmp, ba, None, np.zeros((3, 3), dtype="<f4"), 5126, "VEC3")
    assert new_idx == len(g_tmp.accessors) - 1
    upd_idx = GRC._overwrite_or_append_accessor(g_tmp, ba, new_idx, np.ones((5, 3), dtype="<f4"), 5126, "VEC3")
    assert upd_idx == new_idx and g_tmp.accessors[upd_idx].count == 5


# ---------------------------------------------------------------------------
# 5. grasp.py — deep coverage of relaxer, 5-finger compiler, IK, & refusal paths
# ---------------------------------------------------------------------------


def _make_mini_hand_with_seams_and_inner():
    """Construct a hand mesh with outer + inner DC shell, proximal cuff, and UV-seam duplicates."""
    names = ["forearm_l", "hand_l"] + [f"finger_l_{d}_{k}" for d in G.FINGERS for k in range(3)]
    bones: dict[str, G.Bone] = {
        "forearm_l": G.Bone("forearm_l", None, [0.24, 1.18, 0.0], [0.30, 0.96, 0.0], 0.015),
        "hand_l": G.Bone("hand_l", "forearm_l", [0.30, 0.96, 0.0], [0.30, 0.87, 0.0], 0.015),
    }
    digit_zs = {"pinky": -0.030, "ring": -0.010, "middle": +0.010, "index": +0.030}
    for d_nm, zc in digit_zs.items():
        y0 = 0.87
        for k, seg in enumerate((0.032, 0.024, 0.018)):
            bones[f"finger_l_{d_nm}_{k}"] = G.Bone(
                f"finger_l_{d_nm}_{k}",
                "hand_l" if k == 0 else f"finger_l_{d_nm}_{k - 1}",
                [0.30, y0, zc],
                [0.30, y0 - seg, zc],
                0.008,
            )
            y0 -= seg
    bones["finger_l_thumb_0"] = G.Bone("finger_l_thumb_0", "hand_l", [0.27, 0.91, 0.048], [0.26, 0.88, 0.056], 0.009)
    bones["finger_l_thumb_1"] = G.Bone("finger_l_thumb_1", "finger_l_thumb_0", [0.26, 0.88, 0.056], [0.25, 0.85, 0.062], 0.008)
    bones["finger_l_thumb_2"] = G.Bone("finger_l_thumb_2", "finger_l_thumb_1", [0.25, 0.85, 0.062], [0.245, 0.825, 0.066], 0.007)

    verts: list[list[float]] = []
    faces: list[list[int]] = []

    def _add_grid(X, Y, Z) -> int:
        base = len(verts)
        R, C = X.shape
        for r in range(R):
            for c in range(C):
                verts.append([float(X[r, c]), float(Y[r, c]), float(Z[r, c])])
        for r in range(R - 1):
            for c in range(C - 1):
                a = base + r * C + c
                faces.append([a, a + 1, a + C + 1])
                faces.append([a, a + C + 1, a + C])
        return base

    # Main outer hand + fingers connected grid
    ys_o = np.linspace(1.02, 0.79, 20)
    zs_o = np.linspace(-0.036, 0.068, 16)
    Zo, Yo = np.meshgrid(zs_o, ys_o)
    Xo = np.where(Zo > 0.044, 0.265, 0.305)
    outer_b = _add_grid(Xo, Yo, Zo)

    # Enclosed inner DC cavity (smaller component extending distally into fingers, 4 mm offset from outer!)
    ys_i = np.linspace(0.95, 0.81, 10)
    zs_i = np.linspace(-0.025, 0.025, 6)
    Zi, Yi = np.meshgrid(zs_i, ys_i)
    Xi = np.full_like(Yi, 0.301)  # 4 mm from outer X=0.305 -> bridged by shell_max_m=0.006!
    _add_grid(Xi, Yi, Zi)

    # Proximal cuff strap component (stays proximal of knuckles)
    ys_c = np.linspace(1.01, 0.97, 3)
    zs_c = np.linspace(-0.02, 0.02, 3)
    Zc, Yc = np.meshgrid(zs_c, ys_c)
    Xc = np.full_like(Yc, 0.285)
    _add_grid(Xc, Yc, Zc)

    # UV-seam duplicate triangle on outer shell
    sb = len(verts)
    for k in range(3):
        verts.append(list(verts[outer_b + k]))
    faces.append([sb, sb + 1, sb + 2])

    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    J0 = np.zeros((len(V), 4), dtype=np.int64)
    W0 = np.zeros((len(V), 4), dtype=np.float64)
    W0[:, 0] = 1.0
    return V, F, J0, W0, names, bones


def test_grasp_compile_hands_advanced_modes_and_relax_edge_stretch() -> None:
    """Exercise interfinger groove blend, R^3 Lipschitz coaxial smooth field, inner/cuff pairing, and Polyak top-4 relaxer."""
    V, F, J0, W0, names, bones = _make_mini_hand_with_seams_and_inner()
    roi = np.ones(len(V), dtype=bool)

    # 1. strict_shell=False, interfinger_groove_blend_m > 0, outer_smooth_iters=0 (inner_to_outer + cuff + seam groups)
    res_inner = G.compile_clean_5finger_hands(
        V, F, J0, W0, names, bones, "l",
        roi_mask=roi, wrist_band_m=(-0.025, 0.035),
        shell_max_m=0.006, strict_shell=False,
        interfinger_groove_blend_m=0.018, outer_smooth_iters=0,
    )
    assert res_inner.diagnostics["top4"] is True

    # 2. strict_shell=False, outer_smooth_iters=10 (R^3 Lipschitz coaxial closed-form field!)
    res_lip = G.compile_clean_5finger_hands(
        V, F, J0, W0, names, bones, "l",
        roi_mask=roi, wrist_band_m=(-0.025, 0.035),
        shell_max_m=0.006, strict_shell=False,
        interfinger_groove_blend_m=0.016, outer_smooth_iters=10,
    )
    assert res_lip.diagnostics["cross_digit_candidate_bleed"] == 0

    # 3. relax_skin_edge_stretch_top4: induce sharp edge stretch > 1.55 across finger bend + UV seam twins
    #    and run both Phase 1 (subspace expansion) and Phase 2 (pure_fixed_j_polish)
    n_j = len(names)
    G_bind_arr = np.stack([res_lip.G_bind[nm] for nm in names], axis=0)
    ibm = G.inverse_bind_matrices(G_bind_arr)
    # Build 6 pose frames flexing fingers progressively (creates high stretch at knuckle seam)
    T_frames = 6
    world_s = np.broadcast_to(G_bind_arr[None], (T_frames, n_j, 4, 4)).copy()
    idx = {nm: i for i, nm in enumerate(names)}
    for f in range(T_frames):
        ang = math.radians(15.0 * f)
        R_bend = Rotation.from_euler("x", ang).as_matrix()
        for dn in G.FINGERS:
            j0_i = idx[f"finger_l_{dn}_0"]
            j1_i = idx[f"finger_l_{dn}_1"]
            j2_i = idx[f"finger_l_{dn}_2"]
            p0 = G_bind_arr[j0_i, :3, 3]
            world_s[f, j0_i, :3, :3] = R_bend @ G_bind_arr[j0_i, :3, :3]
            world_s[f, j1_i, :3, :3] = R_bend @ R_bend @ G_bind_arr[j1_i, :3, :3]
            world_s[f, j1_i, :3, 3] = p0 + R_bend @ (G_bind_arr[j1_i, :3, 3] - p0)
            world_s[f, j2_i, :3, :3] = R_bend @ R_bend @ G_bind_arr[j2_i, :3, :3]
            world_s[f, j2_i, :3, 3] = world_s[f, j1_i, :3, 3] + (R_bend @ R_bend) @ (
                G_bind_arr[j2_i, :3, 3] - G_bind_arr[j1_i, :3, 3]
            )
    # Create sharp 1-bone boundary jump between hand_l and finger_l_index_1 plus mixed thumb/index seam twin
    J_sharp = res_lip.J0.copy().astype(np.int64)
    W_sharp = res_lip.W0.copy().astype(np.float32)
    J_sharp[0] = [idx["finger_l_thumb_0"], 0, 0, 0]
    W_sharp[0] = [1.0, 0.0, 0.0, 0.0]
    J_sharp[-3] = [idx["finger_l_index_1"], 0, 0, 0]  # UV seam twin of vertex 0!
    W_sharp[-3] = [1.0, 0.0, 0.0, 0.0]
    # Sharp jump across adjacent vertices near knuckle
    mid_v = np.flatnonzero((V[:, 1] < 0.87) & (V[:, 1] > 0.83) & (V[:, 2] < 0.04))
    J_sharp[mid_v] = [idx["finger_l_middle_2"], 0, 0, 0]
    W_sharp[mid_v] = [1.0, 0.0, 0.0, 0.0]

    J_rel, W_rel, diag = G.relax_skin_edge_stretch_top4(
        V, F, J_sharp, W_sharp, ibm, world_s, names,
        target_stretch_max=1.35, max_iters=18, uv_seam_tol_m=2e-5,
    )
    assert J_rel.shape == J_sharp.shape
    assert np.max(np.abs(W_rel.sum(axis=1, dtype=np.float64) - 1.0)) <= 1e-6
    assert diag["iterations"] >= 1

    # Degenerate zero-length edges fast exit in relax_skin_edge_stretch_top4
    V_deg = np.zeros((3, 3), dtype=np.float64)
    F_deg = np.array([[0, 1, 2]], dtype=np.int64)
    J_d, W_d, diag_d = G.relax_skin_edge_stretch_top4(
        V_deg, F_deg, np.zeros((3, 4), dtype=np.int64),
        np.tile([1.0, 0.0, 0.0, 0.0], (3, 1)), ibm, world_s[:1], names,
    )
    assert diag_d["iterations"] == 0 and diag_d["edge_stretch_max"] == 1.0


def test_grasp_validation_clauses_and_two_handed_reach_and_obliquity_search() -> None:
    """Exercise all geometric validation clauses, medial-palm swing assist, reach lift, and obliquity/roll search."""
    # _array / _unit / _shortest_arc / frame_from_y_and_x / anatomical_bone_frame / inverse_bind / hemisphere / Bone
    with pytest.raises(G.GraspError) as e:
        G._array("bad", (3,), "x")
    assert e.value.evidence["clause"] == "numeric_array_invalid"
    with pytest.raises(G.GraspError) as e:
        G._array([1.0, 2.0], (3,), "x")
    assert e.value.evidence["clause"] == "numeric_array_shape"
    with pytest.raises(G.GraspError) as e:
        G._array([1.0, float("nan"), 0.0], (3,), "x")
    assert e.value.evidence["clause"] == "numeric_array_not_finite"
    with pytest.raises(G.GraspError) as e:
        G._unit([0.0, 0.0, 0.0], "z")
    assert e.value.evidence["clause"] == "zero_direction"

    # _shortest_arc: same and antipodal (both |a[0]| < 0.8 and >= 0.8)
    assert np.allclose(G._shortest_arc([1, 0, 0], [1, 0, 0]), np.eye(3))
    R_anti1 = G._shortest_arc([1, 0, 0], [-1, 0, 0])
    assert np.allclose(R_anti1 @ np.array([1, 0, 0]), [-1, 0, 0], atol=1e-12)
    R_anti2 = G._shortest_arc([0, 1, 0], [0, -1, 0])
    assert np.allclose(R_anti2 @ np.array([0, 1, 0]), [0, -1, 0], atol=1e-12)

    with pytest.raises(G.GraspError) as e:
        G.frame_from_y_and_x([0, 1, 0], [0, 2, 0])
    assert e.value.evidence["clause"] == "degenerate_bone_frame"
    with pytest.raises(G.GraspError) as e:
        G.anatomical_bone_frame([0, 0, 0], [0, 0, 0], [1, 0, 0])
    assert e.value.evidence["clause"] == "zero_length_bone"
    with pytest.raises(G.GraspError) as e:
        G.inverse_bind_matrices([])
    assert e.value.evidence["clause"] == "empty_bind"
    with pytest.raises(G.GraspError) as e:
        G.hemisphere_continuous(np.zeros((0, 4)))
    assert e.value.evidence["clause"] == "empty_quaternion_track"
    with pytest.raises(G.GraspError) as e:
        G.hemisphere_continuous(np.zeros((1, 4)))
    assert e.value.evidence["clause"] == "zero_quaternion"

    with pytest.raises(G.GraspError) as e:
        G.Bone("b", None, [0, 0, 0], [0, 1, 0], -0.1)
    assert e.value.evidence["clause"] == "bone_radius_invalid"
    with pytest.raises(G.GraspError) as e:
        G.Bone("b", None, [0, 0, 0], [0, 0, 0], 0.01)
    assert e.value.evidence["clause"] == "zero_length_bone"
    with pytest.raises(G.GraspError) as e:
        G.build_anatomical_hand_bind({}, "x")
    assert e.value.evidence["clause"] == "side_invalid"
    with pytest.raises(G.GraspError) as e:
        G.build_anatomical_hand_bind({}, "l")
    assert e.value.evidence["clause"] == "hand_bones_missing"

    # segment_segment_distance branches: parallel, t < 0, t > 1
    assert G.segment_segment_distance([0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]) == pytest.approx(1.0)
    assert G.segment_segment_distance([0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 1, 0]) == pytest.approx(1.0)
    assert G.segment_segment_distance([2, 0, 0], [3, 0, 0], [0, 0, 0], [1, 0, 0]) == pytest.approx(1.0)

    # solve_medial_palm_alignment: onset_dot swing assist & infeasible branch
    Gf = G.anatomical_bone_frame([0.20, 1.20, 0.0], [0.20, 0.96, 0.0], [0, 0, 1])
    Gh = Gf.copy()
    Gh[:3, 3] = [0.20, 0.96, 0.0]
    n_loc = np.array([-1.0, 0.0, 0.0])
    r_loc = np.array([0.0, 0.0, 1.0])
    # Tilted shaft along +X makes coaxial medial_dot ~ 0.85 -> triggers swing assist!
    out_assist = G.solve_medial_palm_alignment(
        Gf, Gh, [0.20, 1.20, 0.0], [0.32, 1.00, 0.0], n_loc, r_loc, "l", min_medial_dot=0.80
    )
    assert out_assist["medial_dot"] >= 0.80
    with pytest.raises(G.GraspError) as e:
        G.solve_medial_palm_alignment(Gf, Gh, [0.20, 1.20, 0.0], [0.45, 1.20, 0.0], n_loc, r_loc, "l", min_medial_dot=0.95)
    assert e.value.evidence["clause"] == "medial_palm_alignment_infeasible"

    # ArmBind + two_bone_ik zero reach + _pure_swing_between singular + solve_arm_bounded with shoulder_frame_ref & explicit swivel
    def _mk_arm(side: str, sh: tuple[float, float, float]) -> G.ArmBind:
        s = np.asarray(sh, dtype=np.float64)
        e_p = s + [0.0, -0.26, 0.0]
        w_p = e_p + [0.0, -0.24, 0.0]
        return G.ArmBind.from_matrices(
            side,
            G.anatomical_bone_frame(s, e_p, [1, 0, 0]),
            G.anatomical_bone_frame(e_p, w_p, [1, 0, 0]),
            G.anatomical_bone_frame(w_p, w_p + [0, -0.06, 0], [1, 0, 0]),
        )

    arm_r = _mk_arm("r", (-0.18, 1.40, 0.0))
    arm_l = _mk_arm("l", (+0.18, 1.40, 0.0))
    with pytest.raises(G.GraspError) as e:
        G.two_bone_ik(arm_r, arm_r.shoulder, 0.0)
    assert e.value.evidence["clause"] == "ik_zero_reach"
    assert np.allclose(G._pure_swing_between([1, 0, 0], [1, 0, 0]), np.eye(3))
    with pytest.raises(G.GraspError) as e:
        G._pure_swing_between([0, 1, 0], [0, -1, 0])
    assert e.value.evidence["clause"] == "wrist_swing_singular"

    H_ok = arm_r.G_hand.copy()
    H_ok[:3, 3] = [-0.14, 1.05, 0.14]
    sol_ref = G.solve_arm_bounded(arm_r, H_ok, shoulder_frame_ref=arm_r.R_upper)
    assert sol_ref.wrist_twist_deg < 1e-7
    sol_exp = G.solve_arm_bounded(arm_r, H_ok, swivel_rad=sol_ref.swivel_rad)
    assert abs(sol_exp.swivel_rad - sol_ref.swivel_rad) < 1e-12
    # Infeasible wrist limit
    with pytest.raises(G.GraspError) as e:
        G.solve_arm_bounded(arm_r, H_ok, limits=G.WristLimits(elbow_min_deg=85.0, elbow_max_deg=90.0))
    assert e.value.evidence["clause"] == "bounded_arm_pose_infeasible"

    # solve_two_handed_longsword: invalid spacing, reach_lift, horizontal reach fail, lift exceeded, obliquity/roll search
    with pytest.raises(G.GraspError) as e:
        G.solve_two_handed_longsword(
            arm_r, arm_l, p_hilt=[0, 1.05, 0.15], u_blade=[0, 0, 1], crossguard_reference=[1, 0, 0],
            palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
            palm_radial_r=[1, 0, 0], palm_radial_l=[1, 0, 0], grip_y_r=0.30, grip_y_l=0.50,
        )
    assert e.value.evidence["clause"] == "grip_spacing_invalid"

    # Horizontal reach exceeded
    with pytest.raises(G.GraspError) as e:
        G.solve_two_handed_longsword(
            arm_r, arm_l, p_hilt=[0, 1.05, 1.50], u_blade=[0, 0, 1], crossguard_reference=[1, 0, 0],
            palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
            palm_radial_r=[1, 0, 0], palm_radial_l=[1, 0, 0], reach_lift_limit_m=0.50,
        )
    assert e.value.evidence["clause"] == "dual_hilt_horizontal_reach"

    # Low hilt needing vertical lift: fails if reach_lift_limit_m=0, succeeds when reach_lift_limit_m allows lift
    with pytest.raises(G.GraspError) as e:
        G.solve_two_handed_longsword(
            arm_r, arm_l, p_hilt=[0.0, 0.88, 0.12], u_blade=[-1, 0, 0], crossguard_reference=[0, 0, 1],
            palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
            palm_radial_r=[0, 0, 1], palm_radial_l=[0, 0, 1], reach_lift_limit_m=0.0,
        )
    assert e.value.evidence["clause"] == "dual_hilt_reach_projection_exceeded"

    solved_lift = G.solve_two_handed_longsword(
        arm_r, arm_l, p_hilt=[0.0, 0.89, 0.12], u_blade=[-1, 0, 0], crossguard_reference=[0, 0, 1],
        palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
        palm_radial_r=[0, 0, 1], palm_radial_l=[0, 0, 1],
        reach_lift_limit_m=0.20, obliquity_deg=0.0,
        limits=G.WristLimits(elbow_min_deg=0.0, bend_deg=45.0, flexion_deg=45.0, deviation_deg=45.0),
    )
    assert solved_lift["reach_projection_lift_m"] > 0.0

    # Direct obliquity=55 deg fails wrist bend, alternate candidate obliquity=0 deg succeeds!
    solved_alt = G.solve_two_handed_longsword(
        arm_r, arm_l, p_hilt=[0.0, 1.05, 0.15], u_blade=[-1, 0, 0], crossguard_reference=[0, 0, 1],
        palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
        palm_radial_r=[0, 0, 1], palm_radial_l=[0, 0, 1],
        obliquity_deg=55.0, obliquity_candidates_deg=(0.0,), palm_roll_candidates_deg=(0.0,),
        limits=G.WristLimits(bend_deg=35.0, flexion_deg=35.0, deviation_deg=35.0),
    )
    assert solved_alt["obliquity_r_deg"] == 0.0 or solved_alt["obliquity_l_deg"] == 0.0

    # Force direct obliquity failure so search loops over candidates and fails cleanly when limits impossible
    with pytest.raises(G.GraspError) as e:
        G.solve_two_handed_longsword(
            arm_r, arm_l, p_hilt=[0.0, 1.05, 0.15], u_blade=[-1, 0, 0], crossguard_reference=[0, 0, 1],
            palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
            palm_radial_r=[0, 0, 1], palm_radial_l=[0, 0, 1],
            obliquity_deg=0.0, obliquity_candidates_deg=(5.0,), palm_roll_candidates_deg=(5.0,),
            limits=G.WristLimits(bend_deg=0.01, flexion_deg=0.01, deviation_deg=0.01),
        )
    assert e.value.evidence["clause"] == "bounded_arm_pose_infeasible"

    # right_pflug_profile, solve_pflug_sequence bad fps, FOH bad params/empty, local_matrices_from_world, linear_quaternion_tracks
    hips_p = np.array([[0.0, 0.92, 0.0], [0.0, 0.92, 0.05]])
    pp_s, RR_s = G.right_pflug_profile(hips_p, torso_yaw_deg=10.0)
    assert pp_s.shape == (2, 3) and RR_s.shape == (2, 3, 3)
    with pytest.raises(G.GraspError) as e:
        G.right_pflug_profile(hips_p, torso_yaw_deg=[1.0, 2.0, 3.0])
    assert e.value.evidence["clause"] == "pflug_yaw_shape"
    with pytest.raises(G.GraspError) as e:
        G.solve_pflug_sequence(
            arm_r, arm_l, pp_s, RR_s,
            palm_contact_bind_r=arm_r.wrist, palm_contact_bind_l=arm_l.wrist,
            palm_radial_asset_r=[1, 0, 0], palm_radial_asset_l=[1, 0, 0], fps=30.0,
        )
    assert e.value.evidence["clause"] == "pflug_fps_not_60"
    with pytest.raises(G.GraspError) as e:
        G.second_order_foh_matrices(-0.01)
    assert e.value.evidence["clause"] == "foh_parameters_invalid"
    with pytest.raises(G.GraspError) as e:
        G.filter_pose_foh(np.zeros((0, 3)), np.zeros((0, 3, 3)))
    assert e.value.evidence["clause"] == "empty_pose_sequence"

    w_tr = np.broadcast_to(np.eye(4)[None, None], (3, 2, 4, 4)).copy()
    l_tr = G.local_matrices_from_world(w_tr, [-1, 0])
    q_tr = G.linear_quaternion_tracks(l_tr)
    assert q_tr.shape == (3, 2, 4)
    with pytest.raises(G.GraspError) as e:
        G.linear_quaternion_tracks(np.zeros((3,)))
    assert e.value.evidence["clause"] == "local_matrix_shape"


# ---------------------------------------------------------------------------
# 6. gltf_multiclip_baker.py & sprint86_pose_compiler.py
# ---------------------------------------------------------------------------


def test_baker_5finger_upgrade_closed_form_grasp_and_skeleton_only_bake(tmp_path: Path) -> None:
    """Exercise canonical 5-finger upgrade, closed-form grasp rig compiler, weight overwrite, and multi-clip baking."""
    # A. Canonical 5-finger upgrade from scratch (no existing finger joints, scaled container, normals, out_path)
    src_nofg = _build_synthetic_biped_for_compilers(
        tmp_path / "biped_nofg.glb",
        include_toes=True,
        include_fingers=False,
        include_coat=True,
        include_normals=True,
        container_scale=1.1,
    )
    can_path = tmp_path / "biped_canonical.glb"
    g_can, meta_can = GMB.prepare_canonical_identity_rig_glb(
        src_nofg, can_path, target_height_m=1.83, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    assert can_path.is_file()
    assert meta_can["hand_upgrade"]["upgraded_hands"] == ["l", "r"]
    assert "SOCKET_weapon_r" in meta_can["joint_names"]
    assert "SOCKET_pommel_l" in meta_can["joint_names"]
    assert meta_can["rest_bind_ibm_max_err"] <= 8.6e-7

    # B. Re-running on clean 5-finger rig hits the <=120 cross-bleed skip branch!
    g_clean2, meta_clean2 = GMB.prepare_canonical_identity_rig_glb(
        can_path, target_height_m=None, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    assert meta_clean2["hand_upgrade"]["upgraded_hands"] == []

    # C. Pre-existing 5-finger rig with heavy cross-bleed (>120 verts) triggers re-upgrade of existing nodes!
    src_bleed = _build_synthetic_biped_for_compilers(
        tmp_path / "biped_bleed.glb", include_toes=True, include_fingers=True, finger_bleed=True
    )
    _, meta_bleed = GMB.prepare_canonical_identity_rig_glb(
        src_bleed, compile_closed_form_grasp_hands=False
    )
    assert meta_bleed["hand_upgrade"]["upgraded_hands"] == ["l", "r"]

    # D. Closed-form GateGrip 5-finger + armor + M-matrix CG + 3D KDE smoothing compiler!
    src_grasp = _build_synthetic_biped_for_compilers(
        tmp_path / "biped_grasp.glb",
        include_toes=True,
        include_fingers=False,
        include_coat=True,
        include_armor=True,
        include_face=True,
        uv_seam_dups=True,
    )
    g_grasp, meta_grasp = GMB.prepare_canonical_identity_rig_glb(
        src_grasp, target_height_m=1.83, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    assert meta_grasp["grasp_calibration"] is not None
    assert meta_grasp["grasp_calibration"]["enabled"] is True

    # overwrite_body_skin_weights_in_gltf
    body_mi = int(meta_grasp["grasp_calibration"]["body_mesh_index"])
    pr0 = g_grasp.meshes[body_mi].primitives[0]
    bl0 = g_grasp.binary_blob() or b""
    J_cur = GRC._read_accessor(g_grasp, bl0, pr0.attributes.JOINTS_0).astype(np.int64)
    W_cur = GRC._read_accessor(g_grasp, bl0, pr0.attributes.WEIGHTS_0).astype(np.float32)
    GMB.overwrite_body_skin_weights_in_gltf(g_grasp, J_cur, W_cur, body_mesh_index=body_mi)

    # enforce_hemisphere_continuity antipodal flip on frame 0 and interior frame
    q_in = np.array([[0.0, 0.0, 0.0, -1.0], [0.0, 0.0, 0.0, -1.0], [0.0, 0.0, 0.0, +1.0], [0.0, 0.0, 0.0, -1.0]])
    q_out = GMB.enforce_hemisphere_continuity(q_in, np.array([0.0, 0.0, 0.0, 1.0]), cyclic=True)
    assert np.all(q_out[:, 3] > 0.0)

    # Generate clips across ALL presets (idle, patrol_walk, old_ankle_limp, heavy_plate_march, longsword_carry legacy & closed-form, shove_recovery)
    cal_can = SPC.extract_biped_rig_calibration(g_can, meta_can)
    c_idle = SPC.generate_biped_clip_120hz(cal_can, "idle", n_frames_60hz=20, in_place=True)
    c_walk = SPC.generate_biped_clip_120hz(cal_can, "patrol_walk", n_frames_60hz=24, in_place=False)
    c_limp = SPC.generate_biped_clip_120hz(cal_can, "old_ankle_limp", n_frames_60hz=24, in_place=False)
    c_plate = SPC.generate_biped_clip_120hz(
        cal_can,
        "heavy_plate_march",
        archetype=SFI.SPRINT86_ARCHETYPE_ROSTER["colossus_plate"],
        n_frames_60hz=24,
        in_place=False,
    )
    c_pflug_legacy = SPC.generate_biped_clip_120hz(cal_can, "longsword_carry", n_frames_60hz=20, in_place=False)
    c_shove = SPC.generate_biped_clip_120hz(cal_can, "shove_recovery", n_frames_60hz=36, in_place=False)

    for clp in (c_idle, c_walk, c_limp, c_plate, c_pflug_legacy, c_shove):
        assert np.all(np.isfinite(clp["G_world_60"]))
        assert np.all(np.isfinite(clp["R_local"]))

    # Bake both from Path and with strip_meshes_skeleton_only=True
    baked_full = tmp_path / "baked_full.glb"
    res_full = GMB.bake_multiclip_glb(can_path, baked_full, meta_can["joint_node_ids"], {"patrol_walk": c_walk, "idle": c_idle})
    assert res_full["clip_count"] == 2 and baked_full.is_file()

    baked_skel = tmp_path / "baked_skel.glb"
    res_skel = GMB.bake_multiclip_glb(
        g_can, baked_skel, meta_can["joint_node_ids"], {"patrol_walk": c_walk}, strip_meshes_skeleton_only=True
    )
    assert res_skel["clip_count"] == 1
    g_sk_re = pygltflib.GLTF2().load(str(baked_skel))
    assert len(g_sk_re.meshes) == 0


def test_sprint86_pose_compiler_depression_closed_form_pflug_and_arachnid_clip(tmp_path: Path) -> None:
    """Exercise clavicular depression math, closed-form Right Pflug clip, and 8-leg arachnid 60 Hz clip."""
    # _roll_for_vertical_depression & _rotation_for_vertical_depression (valid + all ValueError branches)
    phi = SPC._roll_for_vertical_depression(np.array([0.14, 0.02, 0.0]), 0.04)
    assert math.isfinite(phi)
    with pytest.raises(ValueError, match="degenerate"):
        SPC._roll_for_vertical_depression(np.array([0.0, 0.0, 0.0]), 0.01)
    with pytest.raises(ValueError, match="exceeds"):
        SPC._roll_for_vertical_depression(np.array([0.05, 0.0, 0.0]), 0.10)

    R_dep = SPC._rotation_for_vertical_depression(np.array([0.14, 0.02, 0.01]), 0.04)
    assert abs(float((R_dep @ np.array([0.14, 0.02, 0.01]))[1]) - (-0.02)) < 1e-12
    with pytest.raises(ValueError, match="degenerate"):
        SPC._rotation_for_vertical_depression(np.array([0.0, 0.0, 0.0]), 0.01)
    with pytest.raises(ValueError, match="exceeds"):
        SPC._rotation_for_vertical_depression(np.array([0.05, 0.0, 0.0]), 0.10)
    with pytest.raises(ValueError, match="vertical clavicle lever"):
        SPC._rotation_for_vertical_depression(np.array([0.0, 0.10, 0.0]), 0.02)

    # Closed-form Right Pflug clip on closed-form-grasp compiled rig
    src_g = _build_synthetic_biped_for_compilers(tmp_path / "biped_cf.glb", include_toes=True, include_coat=True)
    g_cf, m_cf = GMB.prepare_canonical_identity_rig_glb(
        src_g, target_height_m=1.83, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    cal_cf = SPC.extract_biped_rig_calibration(g_cf, m_cf)
    # Use a compact frame count (16 frames) for fast closed-form 2H grasp execution!
    c_cf_pflug = SPC.generate_biped_clip_120hz(cal_cf, "longsword_carry", n_frames_60hz=16, in_place=False)
    assert c_cf_pflug["G_world_60"].shape[0] == 16
    assert float(np.max(c_cf_pflug["telemetry_120hz"]["hema_pommel_err_mm"])) < 1e-6

    # Arachnid 8-leg 60 Hz generator (both root-motion in_place=False and treadmill in_place=True)
    sp8 = _build_synthetic_arachnid_glb(tmp_path / "sp8.glb", include_pair4_bones=True)
    g_sp, m_sp = GMB.prepare_canonical_identity_rig_glb(sp8, target_height_m=None, add_weapon_sockets=False)
    c_sp_rm = SPC.generate_arachnid_8leg_clip_60hz(g_sp, m_sp, n_frames_60hz=24, in_place=False)
    c_sp_ip = SPC.generate_arachnid_8leg_clip_60hz(g_sp, m_sp, n_frames_60hz=24, in_place=True)
    assert c_sp_rm["G_world_60"].shape[0] == 24
    assert c_sp_ip["G_world_60"].shape[0] == 24
    assert float(c_sp_rm["G_world_60"][-1, m_sp["joint_names"].index("core_0"), 2, 3]) > 0.05


# ---------------------------------------------------------------------------
# 7. mocap_glb_retarget.py
# ---------------------------------------------------------------------------


def _build_synthetic_ue5_tpose_and_mocap(
    out_dir: Path,
    *,
    stationary_combat: bool = False,
    with_ibms: bool = True,
) -> tuple[Path, Path]:
    """Build synthetic 30-bone UE5 T-pose GLB + animated UE5 mocap GLB."""
    bone_specs: list[tuple[str, str | None, list[float]]] = [
        ("pelvis", None, [0.0, 0.94, 0.0]),
        ("spine_01", "pelvis", [0.0, 0.12, 0.0]),
        ("spine_02", "spine_01", [0.0, 0.12, 0.0]),
        ("spine_03", "spine_02", [0.0, 0.14, 0.0]),
        ("neck_01", "spine_03", [0.0, 0.18, 0.0]),
        ("Head", "neck_01", [0.0, 0.12, 0.0]),
        ("clavicle_l", "spine_03", [+0.06, +0.12, 0.0]),
        ("upperarm_l", "clavicle_l", [+0.13, 0.0, 0.0]),
        ("lowerarm_l", "upperarm_l", [+0.27, 0.0, 0.0]),
        ("hand_l", "lowerarm_l", [+0.25, 0.0, 0.0]),
        ("index_01_l", "hand_l", [+0.08, 0.0, +0.03]),
        ("middle_01_l", "hand_l", [+0.09, 0.0, 0.0]),
        ("pinky_01_l", "hand_l", [+0.08, 0.0, -0.03]),
        ("clavicle_r", "spine_03", [-0.06, +0.12, 0.0]),
        ("upperarm_r", "clavicle_r", [-0.13, 0.0, 0.0]),
        ("lowerarm_r", "upperarm_r", [-0.27, 0.0, 0.0]),
        ("hand_r", "lowerarm_r", [-0.25, 0.0, 0.0]),
        ("index_01_r", "hand_r", [-0.08, 0.0, +0.03]),
        ("middle_01_r", "hand_r", [-0.09, 0.0, 0.0]),
        ("pinky_01_r", "hand_r", [-0.08, 0.0, -0.03]),
        ("thigh_l", "pelvis", [+0.09, -0.03, 0.0]),
        ("calf_l", "thigh_l", [0.0, -0.42, 0.0]),
        ("foot_l", "calf_l", [0.0, -0.40, 0.0]),
        ("ball_l", "foot_l", [0.0, -0.07, +0.14]),
        ("ball_leaf_l", "ball_l", [0.0, 0.0, +0.07]),
        ("thigh_r", "pelvis", [-0.09, -0.03, 0.0]),
        ("calf_r", "thigh_r", [0.0, -0.42, 0.0]),
        ("foot_r", "calf_r", [0.0, -0.40, 0.0]),
        ("ball_r", "foot_r", [0.0, -0.07, +0.14]),
        ("ball_leaf_r", "ball_r", [0.0, 0.0, +0.07]),
    ]
    nodes: list[pygltflib.Node] = []
    ni: dict[str, int] = {}
    wpos: dict[int, np.ndarray] = {}
    for nm, par, t_loc in bone_specs:
        idx = len(nodes)
        ni[nm] = idx
        nodes.append(pygltflib.Node(name=nm, translation=t_loc, rotation=[0.0, 0.0, 0.0, 1.0], scale=[1.0, 1.0, 1.0], children=[]))
        if par is not None:
            p = ni[par]
            nodes[p].children.append(idx)
            wpos[idx] = wpos[p] + np.asarray(t_loc, dtype=np.float64)
        else:
            wpos[idx] = np.asarray(t_loc, dtype=np.float64)

    # Save T-pose reference GLB
    blob_t = bytearray()
    bvs_t: list[pygltflib.BufferView] = []
    accs_t: list[pygltflib.Accessor] = []
    skins_t: list[pygltflib.Skin] = []
    if with_ibms:
        # Leave out last leaf node from skin.joints to hit the missing-leaf world fallback!
        skin_joints = list(range(len(nodes) - 1))
        ibms = np.zeros((len(skin_joints), 16), dtype="<f4")
        for ji, jn in enumerate(skin_joints):
            G_m = np.eye(4, dtype=np.float64)
            G_m[:3, 3] = wpos[jn]
            ibms[ji] = np.linalg.inv(G_m).astype(np.float32).reshape(16, order="F")
        ibm_acc = _add_gltf_accessor(blob_t, bvs_t, accs_t, ibms, pygltflib.FLOAT, pygltflib.MAT4)
        skins_t = [pygltflib.Skin(joints=skin_joints, inverseBindMatrices=ibm_acc)]
    else:
        blob_t.extend(b"\x00" * 4)

    tpose_path = out_dir / f"ue5_tpose_{'ibm' if with_ibms else 'noibm'}.glb"
    g_tp = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=nodes,
        skins=skins_t,
        buffers=[pygltflib.Buffer(byteLength=len(blob_t))],
        bufferViews=bvs_t,
        accessors=accs_t,
    )
    g_tp.set_binary_blob(bytes(blob_t))
    g_tp.save_binary(str(tpose_path))

    # Build animated UE5 mocap GLB (18 frames @ 30 Hz = 0.567 s -> 35 frames @ 60 Hz)
    n_f = 18
    times = (np.arange(n_f, dtype=np.float64) / 30.0).astype("<f4")
    blob_m = bytearray()
    bvs_m: list[pygltflib.BufferView] = []
    accs_m: list[pygltflib.Accessor] = []
    t_acc = _add_gltf_accessor(blob_m, bvs_m, accs_m, times, pygltflib.FLOAT, pygltflib.SCALAR, bounds=True)
    samplers: list[pygltflib.AnimationSampler] = []
    channels: list[pygltflib.AnimationChannel] = []

    def _add_track(node_name: str, path_str: str, arr: np.ndarray, atype: str) -> None:
        acc_i = _add_gltf_accessor(blob_m, bvs_m, accs_m, arr.astype("<f4"), pygltflib.FLOAT, atype)
        s_i = len(samplers)
        samplers.append(pygltflib.AnimationSampler(input=t_acc, output=acc_i, interpolation="LINEAR"))
        channels.append(
            pygltflib.AnimationChannel(
                sampler=s_i,
                target=pygltflib.AnimationChannelTarget(node=ni[node_name], path=path_str),
            )
        )

    ph = np.linspace(0.0, 2.0 * math.pi, n_f)
    pel_t = np.zeros((n_f, 3), dtype=np.float64)
    pel_t[:, 1] = 0.94 + 0.015 * np.sin(2.0 * ph)
    pel_t[:, 2] = 0.05 * np.sin(ph) if stationary_combat else np.linspace(0.0, 1.40, n_f)
    _add_track("pelvis", "translation", pel_t, pygltflib.VEC3)
    _add_track("pelvis", "scale", np.ones((n_f, 3), dtype=np.float64), pygltflib.VEC3)

    # Head pitched 12 deg downward to exercise gaze_horizon_pitch_deg recentering!
    q_head = np.tile(Rotation.from_euler("x", 12.0, degrees=True).as_quat(), (n_f, 1))
    _add_track("Head", "rotation", q_head, pygltflib.VEC4)

    # Alternating legs + foot rocker pitch (+10 deg heel strike to -18 deg toe off)
    for side, sgn, off in (("l", +1.0, 0.0), ("r", -1.0, math.pi)):
        q_th = np.array([Rotation.from_euler("x", -22.0 * math.sin(p + off), degrees=True).as_quat() for p in ph])
        q_cf = np.array([Rotation.from_euler("x", max(0.0, 42.0 * math.sin(p + off + 0.6)), degrees=True).as_quat() for p in ph])
        q_ft = np.array([Rotation.from_euler("x", 14.0 * math.cos(p + off), degrees=True).as_quat() for p in ph])
        _add_track(f"thigh_{side}", "rotation", q_th, pygltflib.VEC4)
        _add_track(f"calf_{side}", "rotation", q_cf, pygltflib.VEC4)
        _add_track(f"foot_{side}", "rotation", q_ft, pygltflib.VEC4)

        if stationary_combat:
            # Lower arms forward in front of chest for 2H/1H sword guard
            q_ua = np.array([
                Rotation.from_euler("zyx", [sgn * (-55.0), sgn * (28.0 + 5.0 * math.sin(p)), 25.0], degrees=True).as_quat()
                for p in ph
            ])
            q_la = np.array([Rotation.from_euler("y", sgn * (48.0 + 6.0 * math.cos(p)), degrees=True).as_quat() for p in ph])
            # Twist wrist 35 deg to also exercise the 18-deg wrist clamp in non-walk mode!
            q_hd = np.array([Rotation.from_euler("z", 35.0, degrees=True).as_quat() for _ in ph])
            _add_track(f"hand_{side}", "rotation", q_hd, pygltflib.VEC4)
        else:
            q_ua = np.array([
                Rotation.from_euler("zyx", [sgn * (-72.0), 0.0, 14.0 * math.cos(p + off)], degrees=True).as_quat()
                for p in ph
            ])
            q_la = np.array([Rotation.from_euler("z", sgn * 18.0, degrees=True).as_quat() for _ in ph])
        _add_track(f"upperarm_{side}", "rotation", q_ua, pygltflib.VEC4)
        _add_track(f"lowerarm_{side}", "rotation", q_la, pygltflib.VEC4)

    mocap_path = out_dir / f"ue5_mocap_{'combat' if stationary_combat else 'walk'}.glb"
    g_mc = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=[pygltflib.Node(name=n.name, translation=n.translation, rotation=n.rotation, scale=n.scale, children=list(n.children)) for n in nodes],
        animations=[pygltflib.Animation(name="mocap_clip", samplers=samplers, channels=channels)],
        buffers=[pygltflib.Buffer(byteLength=len(blob_m))],
        bufferViews=bvs_m,
        accessors=accs_m,
    )
    g_mc.set_binary_blob(bytes(blob_m))
    g_mc.save_binary(str(mocap_path))
    return tpose_path, mocap_path


def test_mocap_glb_retarget_all_modes_and_soma_edge_cases(tmp_path: Path) -> None:
    """Exercise UE5 T-pose/mocap loading, walk/sword_2h/sword_1h retargeting, and SOMA/pmbank edge paths."""
    # Helper edge branches: _unit fallback, _orthonormal_frame parallel fallback, _slerp_seq_xyzw antipodal + wide angle
    assert np.allclose(MGR._unit(np.zeros(3), fallback=(0, 0, 1)), [0, 0, 1])
    F_par = MGR._orthonormal_frame(np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, 1.0]))
    assert abs(float(np.linalg.det(F_par)) - 1.0) < 1e-12
    q_slerp = MGR._slerp_seq_xyzw(
        np.array([0.0, 1.0]),
        np.array([[0.0, 0.0, 0.0, 1.0], [0.0, -math.sin(0.6), 0.0, -math.cos(0.6)]]),
        np.array([0.0, 0.5, 1.0]),
    )
    assert q_slerp.shape == (3, 4)

    # T-pose loader without IBMs and with IBMs
    tp_noibm, _ = _build_synthetic_ue5_tpose_and_mocap(tmp_path, with_ibms=False)
    ref_noibm = MGR.load_ue5_tpose_reference(tp_noibm)
    assert "pelvis" in ref_noibm

    tp_walk, mc_walk = _build_synthetic_ue5_tpose_and_mocap(tmp_path, stationary_combat=False, with_ibms=True)
    _, mc_combat = _build_synthetic_ue5_tpose_and_mocap(tmp_path, stationary_combat=True, with_ibms=True)

    # Short window error
    with pytest.raises(ValueError, match="too short"):
        MGR.load_ue5_mocap_clip(mc_walk, tpose_ref_glb=tp_walk, frame_start=0, frame_end=2)

    clip_walk = MGR.load_ue5_mocap_clip(
        mc_walk, tpose_ref_glb=tp_walk, target_fps=30.0,
        align_heading_plus_z=True, smooth_optical=True, mirror_x=True,
    )
    clip_combat = MGR.load_ue5_mocap_clip(
        mc_combat, tpose_ref_glb=tp_walk, target_fps=30.0,
        align_heading_plus_z=True, smooth_optical=False, mirror_x=False,
    )
    assert clip_walk["n_frames"] >= 10
    assert clip_combat["n_frames"] >= 10

    # Prepare closed-form grasp Warden rig for walk, sword_2h, and sword_1h retargeting
    w_src = _build_synthetic_biped_for_compilers(
        tmp_path / "warden_mgr.glb", include_toes=True, include_coat=True, include_face=True
    )
    g_w, m_w = GMB.prepare_canonical_identity_rig_glb(
        w_src, target_height_m=1.83, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    cal_w = SPC.extract_biped_rig_calibration(g_w, m_w)

    ret_walk = MGR.retarget_mocap_to_warden(
        clip_walk, g_w, m_w, cal_w,
        clip_name="mocap_walk", mode="walk",
        upright_spine_extend_deg=4.0, gaze_horizon_pitch_deg=0.0,
    )
    assert ret_walk["clip_name"] == "mocap_walk"
    assert ret_walk["diagnostics"]["pelvis_travel_z_m"] > 0.5

    ret_s2 = MGR.retarget_mocap_to_warden(
        clip_combat, g_w, m_w, cal_w, clip_name="mocap_s2h", mode="sword_2h",
    )
    assert "max_pommel_lock_err_mm" in ret_s2["diagnostics"]["grip"]

    ret_s1 = MGR.retarget_mocap_to_warden(
        clip_combat, g_w, m_w, cal_w, clip_name="mocap_s1h", mode="sword_1h",
    )
    assert "cyl_exact_r_hand_frames" in ret_s1["diagnostics"]["grip"]

    # Missing grasp_calibration errors in sword_2h and sword_1h
    cal_nog = dict(cal_w, grasp_calibration=None)
    with pytest.raises(ValueError, match="sword_2h"):
        MGR.retarget_mocap_to_warden(clip_combat, g_w, m_w, cal_nog, clip_name="x", mode="sword_2h")
    with pytest.raises(ValueError, match="sword_1h"):
        MGR.retarget_mocap_to_warden(clip_combat, g_w, m_w, cal_nog, clip_name="x", mode="sword_1h")

    # SOMA77 npz edge cases: short window, stationary heading, mirror_x=True, auto-peak distillation, short cycle error
    soma_names = list(MGR.SOMA77_TO_UE5_MAP.values())
    W_b = np.broadcast_to(np.eye(4, dtype=np.float32)[None], (len(soma_names), 4, 4)).copy()
    sni = {nm: i for i, nm in enumerate(soma_names)}
    W_b[sni["Hips"], :3, 3] = [0.0, 0.92, 0.0]
    W_b[sni["LeftArm"], :3, 3] = [0.20, 1.40, 0.0]
    W_b[sni["RightArm"], :3, 3] = [-0.20, 1.40, 0.0]
    W_b[sni["LeftFoot"], :3, 3] = [0.09, 0.08, 0.0]
    W_b[sni["RightFoot"], :3, 3] = [-0.09, 0.08, 0.0]
    W_seq = np.broadcast_to(W_b[None], (16, len(soma_names), 4, 4)).copy()
    npz_stat = tmp_path / "soma_stat.npz"
    np.savez(str(npz_stat), W_src=W_seq, W_bind=W_b, joint_names=np.array(soma_names), fps=np.array([30.0], dtype=np.float32))

    with pytest.raises(ValueError, match="too short"):
        MGR.load_gemx_soma_npz(npz_stat, frame_start=0, frame_end=2)
    stat_clip = MGR.load_gemx_soma_npz(npz_stat, target_fps=30.0, align_heading_plus_z=True, mirror_x=True)
    assert stat_clip["n_frames"] == 16

    # Auto-peak detection in distill_walk_clip_to_pmbank_v86 (both >=2 peaks and <2 peaks fallback + short cycle error)
    c_walk_2 = SPC.generate_biped_clip_120hz(cal_w, "patrol_walk", n_frames_60hz=72, in_place=False)
    G_double = np.concatenate([c_walk_2["G_world_60"][:-1], c_walk_2["G_world_60"]], axis=0)
    G_double[71:, :, 2, 3] += float(c_walk_2["G_world_60"][-1, m_w["joint_names"].index("hips"), 2, 3])
    dist_auto = MGR.distill_walk_clip_to_pmbank_v86({"G_world_60": G_double, "fps": 60.0}, m_w, cal_w)
    assert dist_auto["byte_len"] == 1584
    with pytest.raises(ValueError, match="too short"):
        MGR.distill_walk_clip_to_pmbank_v86({"G_world_60": G_double, "fps": 60.0}, m_w, cal_w, cycle_start_frame=0, cycle_end_frame=8)


# ---------------------------------------------------------------------------
# 8. production_round2.py & production_round2_driver.py
# ---------------------------------------------------------------------------


def _build_synthetic_sword_glb(out_path: Path) -> Path:
    """Build a minimal 1.150 m longsword GLB along local +Y."""
    verts = np.array(
        [
            [-0.015, -0.675, -0.005],
            [+0.015, -0.675, +0.005],
            [0.000, +0.475, 0.000],
            [-0.080, +0.280, 0.000],
            [+0.080, +0.280, 0.000],
            [0.000, +0.365, +0.010],
        ],
        dtype="<f4",
    )
    indices = np.array([0, 1, 2, 3, 4, 5], dtype="<u4")
    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []
    pa = _add_gltf_accessor(blob, bvs, accs, verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    ia = _add_gltf_accessor(blob, bvs, accs, indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    g = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=[pygltflib.Node(name="Longsword", mesh=0)],
        meshes=[pygltflib.Mesh(name="Longsword", primitives=[pygltflib.Primitive(attributes=pygltflib.Attributes(POSITION=pa), indices=ia)])],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    g.set_binary_blob(bytes(blob))
    g.save_binary(str(out_path))
    return out_path


def test_production_round2_helpers_clips_audits_and_driver(tmp_path: Path) -> None:
    """Exercise production_round2 helpers, shove/arachnid clips, serialized audits, and production_round2_driver."""
    # _jsonable & _sha256
    jb = P._jsonable({"arr": np.array([1.0, 2.0]), "f": np.float32(1.5), "b": np.bool_(True), "p": Path("x"), "t": (1, 2)})
    assert jb["arr"] == [1.0, 2.0] and jb["b"] is True and jb["t"] == [1, 2]
    f_hash = tmp_path / "h.bin"
    f_hash.write_bytes(b"armature-test")
    assert len(P._sha256(f_hash)) == 64

    # Non-finite PMB854 bank refusal
    bad_nan = bytearray(1414)
    bad_nan[:8] = b"PMB854\x00\x00"
    nan_arr = np.full((27, 12), np.float16("nan"), dtype="<f2")
    bad_nan[64:712] = nan_arr.tobytes()
    p_nan = tmp_path / "nan.pmbank"
    p_nan.write_bytes(bad_nan)
    with pytest.raises(G.GraspError) as e:
        P.load_warden_pmbank85_4(p_nan)
    assert e.value.evidence["clause"] == "pmbank85_4_non_finite"

    # dense_clearance empty population + warden_pouch_mask over-census refusals
    with pytest.raises(G.GraspError) as e:
        P.dense_clearance(np.zeros((2, 3)), np.zeros((2, 4), dtype=int), np.ones((2, 4)), np.eye(4)[None], np.eye(4)[None, None], np.array([], dtype=int), np.array([0]))
    assert e.value.evidence["clause"] == "clearance_empty_population"
    V_over = np.tile(np.array([[-0.18, 0.90, 0.0]]), (19726, 1))
    with pytest.raises(G.GraspError) as e:
        P.warden_pouch_mask(V_over, np.zeros((19726, 4), dtype=int), np.ones((19726, 4)), ["hips"])
    assert e.value.evidence["clause"] == "pouch_mask_over_census"

    # _foot_flat_submask edge branches (short run <= 3, clip starting mid-stance start==0 & end<N)
    assert np.all(P._foot_flat_submask(np.array([True, True, False, False]))[:2])
    m_mid = np.array([True] * 15 + [False] * 5 + [True] * 20 + [False] * 5)
    ff_m = P._foot_flat_submask(m_mid)
    assert np.any(ff_m[:15]) and np.any(ff_m[20:40])

    # Build canonical closed-form Warden + sword + spider for full serialized clip & audit tests
    w_src = _build_synthetic_biped_for_compilers(tmp_path / "w_r2.glb", include_toes=True, include_coat=True)
    g_w, m_w = GMB.prepare_canonical_identity_rig_glb(
        w_src, target_height_m=1.83, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    cal_w = SPC.extract_biped_rig_calibration(g_w, m_w)
    meta_w = {**m_w, **cal_w}
    sword_path = _build_synthetic_sword_glb(tmp_path / "sword.glb")

    # finger_neutral_and_medial_clip: missing palm basis, normal, preserve_aligned_arms=True, gauntlet_resting_curl=True
    c_walk = SPC.generate_biped_clip_120hz(cal_w, "patrol_walk", n_frames_60hz=20, in_place=False)
    with pytest.raises(G.GraspError) as e:
        P.finger_neutral_and_medial_clip(c_walk, {k: v for k, v in meta_w.items() if k != "n_palm_local"})
    assert e.value.evidence["clause"] == "palm_basis_missing"
    c_med = P.finger_neutral_and_medial_clip(c_walk, meta_w)
    c_pres = P.finger_neutral_and_medial_clip(c_walk, meta_w, preserve_aligned_arms=True)
    c_gaunt = P.finger_neutral_and_medial_clip(c_walk, meta_w, gauntlet_resting_curl=True)
    assert c_med["bind_relative_finger_delta_deg_max"] == 0.0
    assert c_pres["wrist_axial_twist_deg_max"] == 0.0
    assert c_gaunt["bind_relative_finger_delta_deg_max"] > 5.0

    # approved_shove_clip from a synthetic 16-frame MuJoCo trajectory
    wb_w = m_w["world_bind_matrices"]
    ni_w = {n: i for i, n in enumerate(m_w["joint_names"])}
    mj_from_gltf = P.MJ_TO_GLTF.T
    mj_bones = ("hips", "spine", "spine1", "chest", "neck", "head", "thigh_l", "shin_l", "foot_l", "thigh_r", "shin_r", "foot_r")
    bind_mj = {
        bn: {"pos": (mj_from_gltf @ wb_w[ni_w[bn]][:3, 3]).tolist(), "quat": [1.0, 0.0, 0.0, 0.0]}
        for bn in mj_bones
    }
    shove_frames = []
    for fi in range(16):
        bodies = {}
        for bn in mj_bones:
            p0_b = np.asarray(bind_mj[bn]["pos"], dtype=np.float64)
            p_f = p0_b + np.array([0.04 * math.sin(fi * 0.3), -0.05 * fi, 0.0])
            bodies[bn] = {"pos": p_f.tolist(), "quat": [1.0, 0.0, 0.0, 0.0]}
        shove_frames.append({"phi_eval": fi * 0.45, "g_pert": 0.6 if 5 <= fi <= 10 else 0.0, "bodies": bodies})
    c_shove_rec = P.approved_shove_clip({"bind_poses": bind_mj, "frames_24fps": shove_frames}, m_w, cal_w)
    assert c_shove_rec["clip_name"] == "shove_recovery"
    assert c_shove_rec["approved_source_frames"] == 16

    # Bake multi-clip Warden GLB and test read_serialized_clip + audit_unarmed_serialized + audit_longsword_serialized + audit_colossus_serialized
    c_pflug = SPC.generate_biped_clip_120hz(cal_w, "longsword_carry", n_frames_60hz=16, in_place=False)
    c_plate = SPC.generate_biped_clip_120hz(
        cal_w, "heavy_plate_march", archetype=SFI.SPRINT86_ARCHETYPE_ROSTER["colossus_plate"], n_frames_60hz=20, in_place=False
    )
    c_plate = P.finger_neutral_and_medial_clip(c_plate, meta_w, gauntlet_resting_curl=True)
    w_baked = tmp_path / "warden_multi.glb"
    GMB.bake_multiclip_glb(
        g_w, w_baked, m_w["joint_node_ids"],
        {"patrol_walk": c_med, "longsword_carry": c_pflug, "heavy_plate_march": c_plate},
    )

    # read_serialized_clip error clauses: missing clip, non-LINEAR, time mismatch
    with pytest.raises(G.GraspError) as e:
        P.read_serialized_clip(w_baked, "does_not_exist")
    assert e.value.evidence["clause"] == "serialized_clip_missing"

    g_bad_interp = pygltflib.GLTF2.load_binary(str(w_baked))
    g_bad_interp.animations[0].samplers[0].interpolation = "STEP"
    with pytest.raises(G.GraspError) as e:
        P.read_serialized_clip(w_baked, "patrol_walk", gltf_cached=g_bad_interp)
    assert e.value.evidence["clause"] == "serialized_linear_keys"

    g_bad_time = pygltflib.GLTF2.load_binary(str(w_baked))
    g_bad_time.animations[0].samplers[1].input = g_bad_time.animations[1].samplers[0].input  # 16 keys vs 20 keys!
    with pytest.raises(G.GraspError) as e:
        P.read_serialized_clip(w_baked, "patrol_walk", gltf_cached=g_bad_time)
    assert e.value.evidence["clause"] == "serialized_time_mismatch"

    # Run serialized audits (unarmed + pouch_required, colossus, longsword with and without grasp_cal)
    masks_w = PRD._stance60_from_clip(c_med)
    assert len(masks_w["l"]) == len(c_med["G_world_60"])
    rep_unarmed = P.audit_unarmed_serialized(w_baked, "patrol_walk", meta_w, mesh_index=2, stance_masks=masks_w, pouch_required=True)
    assert rep_unarmed["frames"] == 20
    rep_ls_gcal = P.audit_longsword_serialized(w_baked, sword_path, grasp_cal=m_w["grasp_calibration"])
    assert rep_ls_gcal["frames"] == 16
    # Break the off hand in one key after reloading. Comparing the socket to
    # itself would leave the lock metric exactly zero.
    serialized = P.read_serialized_clip(w_baked, "longsword_carry")
    prop = serialized["world"][:, serialized["joint_names"].index("SOCKET_weapon_r")]
    hand = serialized["world"][:, serialized["joint_names"].index("SOCKET_pommel_l")]
    hand[:, :3, 3] = prop[:, :3, 3] + prop[:, :3, 1] * .110
    hand[4, 0, 3] += .005
    from unittest.mock import patch
    with patch.object(P, "read_serialized_clip", return_value=serialized):
        broken = P.audit_longsword_serialized(w_baked, sword_path, grasp_cal=m_w["grasp_calibration"])
    assert broken["mount"]["first_failure"]["sample"] == 4
    assert broken["mount"]["worst"]["error_mm"] == pytest.approx(5.)
    assert "serialized_grip_gate" in broken["failures"]
    rep_ls_none = P.audit_longsword_serialized(w_baked, sword_path, grasp_cal=None)
    assert rep_ls_none["frames"] == 16

    # Colossus audit (mesh_index=0)
    col_src = _build_synthetic_biped_for_compilers(tmp_path / "col_r2.glb", include_toes=True, mesh_at_index_2=False)
    g_col, m_col = GMB.prepare_canonical_identity_rig_glb(col_src, target_height_m=2.15, add_weapon_sockets=True)
    cal_col = SPC.extract_biped_rig_calibration(g_col, m_col)
    meta_col = {**m_col, **cal_col}
    c_col_hm = P.finger_neutral_and_medial_clip(
        SPC.generate_biped_clip_120hz(cal_col, "heavy_plate_march", archetype=SFI.SPRINT86_ARCHETYPE_ROSTER["colossus_plate"], n_frames_60hz=20, in_place=False),
        meta_col, gauntlet_resting_curl=True,
    )
    col_baked = tmp_path / "col_multi.glb"
    GMB.bake_multiclip_glb(g_col, col_baked, m_col["joint_node_ids"], {"heavy_plate_march": c_col_hm})
    rep_col = P.audit_colossus_serialized(col_baked, "heavy_plate_march", meta_col, PRD._stance60_from_clip(c_col_hm))
    assert "upper_arm_abduction_deg_max" in rep_col

    # Arachnid approved_arachnid_clip + audit_arachnid_serialized + claw_mesh_contact_missing
    sp8 = _build_synthetic_arachnid_glb(tmp_path / "sp8_r2.glb", include_pair4_bones=True)
    g_sp, m_sp = GMB.prepare_canonical_identity_rig_glb(sp8, target_height_m=None, add_weapon_sockets=False)
    sp_geom = P.body_geometry({"gltf": g_sp, "blob": g_sp.binary_blob() or b""}, 0)
    with pytest.raises(G.GraspError) as e:
        P._measure_arachnid_claws(sp_geom["V"] + np.array([0.0, 2.0, 0.0]), sp_geom["J"], sp_geom["W"], m_sp["joint_names"], m_sp["world_bind_matrices"])
    assert e.value.evidence["clause"] == "claw_mesh_contact_missing"

    sp_clip = P.approved_arachnid_clip({"frames_24fps": [{"is_severed": False}, {"is_severed": True}]}, m_sp, sp_geom)
    sp_baked = tmp_path / "sp8_baked.glb"
    GMB.bake_multiclip_glb(g_sp, sp_baked, m_sp["joint_node_ids"], {"arachnid_tetrapod_walk": sp_clip})
    rep_sp = P.audit_arachnid_serialized(sp_baked, sp_clip)
    assert rep_sp["frames"] == 127
    assert len(rep_sp["legs"]) == 8

    # production_round2_driver: missing inputs + main CLI + full staged synthetic ai_root run!
    empty_root = tmp_path / "empty_ai"
    empty_root.mkdir()
    with pytest.raises(G.GraspError) as e:
        PRD.main(["--ai-root", str(empty_root)])
    assert e.value.evidence["clause"] == "production_input_missing"

    # Stage a full synthetic ai_root tree and run compile_all_round2 end-to-end!
    w_src_drv = _build_synthetic_biped_for_compilers(
        tmp_path / "w_drv.glb", include_toes=True, include_coat=True, align_driver_palm=True
    )
    ai_root = tmp_path / "synth_ai_root"
    import shutil
    for rel, src_f in (
        (P.WARDEN_SOURCE_REL, w_src_drv),
        (P.SWORD_SOURCE_REL, sword_path),
        (P.COLOSSUS_SOURCE_REL, col_src),
        (P.ARACHNID_SOURCE_REL, sp8),
    ):
        dst_f = ai_root / rel
        dst_f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_f, dst_f)
    import json
    for rel, payload in (
        (P.TRAJECTORIES_REL, {"warden_shove": {"frames_24fps": []}}),
        (P.FROZEN_TRAJECTORIES_REL, {"arachnid_2leg_severed": {"frames_24fps": [{"is_severed": False}]}}),
    ):
        dst_j = ai_root / rel
        dst_j.parent.mkdir(parents=True, exist_ok=True)
        dst_j.write_text(json.dumps(payload), encoding="utf-8")
    bank_raw = bytearray(1414)
    bank_raw[:8] = b"PMB854\x00\x00"
    bank_p = ai_root / P.WARDEN_BANK_REL
    bank_p.parent.mkdir(parents=True, exist_ok=True)
    bank_p.write_bytes(bank_raw)

    # compile_all_round2 executes the full pipeline and raises real_asset_certification_failed when synthetic proxy fails strict hero gates
    try:
        rep_all = PRD.compile_all_round2(ai_root)
        assert rep_all["all_gates_passed"] is True
    except G.GraspError as exc:
        assert exc.evidence["clause"] == "real_asset_certification_failed"
        assert (ai_root / P.OUT_REL / "real_asset_certification_report.json").is_file()
