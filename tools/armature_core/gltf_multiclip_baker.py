# SPDX-License-Identifier: MIT
"""Sprint 86: Pure-MIT Offline Multi-Clip glTF 2.0 (.glb) Baker via pygltflib (Zero bpy).

Implements Pillar 2 of the Sprint 86 Engineering Blueprint:
- Enforces canonical glTF 2.0 right-handed meter coordinates (+X Left, +Y Up, +Z Asset Front) with boot soles on y = 0.000 m.
- Normalizes any scaled/offset mesh into canonical floor-grounded meters and enforces exact IDENTITY TRS on scene root,
  armature container, and SkinnedMesh container nodes (eliminating UE 5.8.4/5.9 Interchange double-applied import offset
  ``CalculateCompleteSceneNodeTransform`` s^2 scale drift & 2x yaw).
- Inserts dedicated floor ``root`` joint at ``[0, 0, 0]`` above ``hips`` (or ``core_0``) plus unit-scaled leaf sockets
  ``SOCKET_weapon_r`` and ``SOCKET_pommel_l``.
- Recomputes float64-inverted Fortran column-major ``inverseBindMatrices`` asserting ``rest_bind_ibm_max_err <= 8.6e-7``.
- Bakes ``60 Hz`` ``LINEAR`` SLERP quaternion tracks (with float64 unit normalization, hemisphere continuity
  ``q_k . q_{k-1} >= 0``, bind-pose frame-0 anchor, and cyclic closure ``q_{N-1} == q_0``), 4-byte aligned ``bufferViews``,
  mandatory ``min``/``max`` exclusively on ``POSITION`` and sampler ``input`` time accessors, unit ``scale: [1, 1, 1]``
  (zero scale animation tracks), and ``N >= 2`` exact ``k / 60.0`` frame timestamps.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib

from scipy.sparse import coo_matrix, csr_matrix, diags
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import cg
from scipy.spatial import cKDTree

from . import glb_rig_compiler as GRC
from . import grasp as G
from . import so3_flow_and_inertializer as SFI
from .errors import ArmatureError


class MulticlipBakerError(ArmatureError):
    """Export invariant refusal in ``gltf_multiclip_baker`` (``gate: None``)."""


def _compile_anatomical_5finger_hands_canonical(
    gltf: pygltflib.GLTF2,
    blob_ba: bytearray,
    sk: pygltflib.Skin,
    parent_of: dict[int, int],
    G_world_joints: dict[int, np.ndarray],
    joint_set: set[int],
) -> dict[str, Any]:
    """Upgrade incomplete or cross-contaminated hand skinning to clean 15-bone 5-finger C^2 phalanx rigs in place.

    Eliminates UniRig thumb-to-finger cross-bleed (1,681 vertices on Warden) and finger-to-bracer bleed (3,844 vertices),
    welds outer/inner narrow-band Dual-Contouring shell walls in 3D (r=5.8mm cKDTree) so inner cavity walls never poke
    through outer skin, and emits canonical ``finger_{l,r}_{thumb,index,middle,ring,pinky}_{0,1,2}`` joints.
    """
    skinned_mis = [
        mi
        for mi, m in enumerate(gltf.meshes)
        if m.primitives and m.primitives[0].attributes.JOINTS_0 is not None and m.primitives[0].attributes.POSITION is not None
    ]
    if not skinned_mis:
        return {"upgraded_hands": []}

    body_mi = max(skinned_mis, key=lambda mi: gltf.accessors[gltf.meshes[mi].primitives[0].attributes.POSITION].count)
    pr = gltf.meshes[body_mi].primitives[0]
    V = GRC._read_accessor(gltf, blob_ba, pr.attributes.POSITION).astype(np.float64)
    J0 = GRC._read_accessor(gltf, blob_ba, pr.attributes.JOINTS_0).astype(np.int32)
    W0 = GRC._read_accessor(gltf, blob_ba, pr.attributes.WEIGHTS_0).astype(np.float64)

    jnames = [gltf.nodes[int(j)].name for j in sk.joints]
    upgraded_sides: list[str] = []
    hand_reports: dict[str, Any] = {}

    for side, sgn in (("l", +1.0), ("r", -1.0)):
        if f"forearm_{side}" not in jnames or f"hand_{side}" not in jnames:
            continue
        has_all_5 = all(
            f"finger_{side}_{d}_{k}" in jnames
            for d in ("thumb", "index", "middle", "ring", "pinky")
            for k in (0, 1, 2)
        )
        if has_all_5:
            th_idx = [jnames.index(f"finger_{side}_thumb_{k}") for k in (0, 1, 2)]
            fg_idx = [
                jnames.index(f"finger_{side}_{d}_{k}")
                for d in ("index", "middle", "ring", "pinky")
                for k in (0, 1, 2)
            ]
            w_th0 = np.sum(np.where(np.isin(J0, th_idx), W0, 0.0), axis=-1)
            w_fg0 = np.sum(np.where(np.isin(J0, fg_idx), W0, 0.0), axis=-1)
            if int(np.sum((w_th0 > 0.10) & (w_fg0 > 0.10))) <= 120:
                continue

        fa_i = jnames.index(f"forearm_{side}")
        hd_i = jnames.index(f"hand_{side}")
        fa_nid = int(sk.joints[fa_i])
        hd_nid = int(sk.joints[hd_i])
        old_fg_i = [
            idx for idx, nm in enumerate(jnames)
            if nm.startswith(f"finger_{side}_") or nm.startswith(f"thumb_{side}")
        ]
        p_fa = G_world_joints[fa_nid][:3, 3].copy()
        p_hd = G_world_joints[hd_nid][:3, 3].copy()
        u_arm = p_hd - p_fa
        u_arm /= max(float(np.linalg.norm(u_arm)), 1e-9)

        arm_group = np.array(sorted({fa_i, hd_i, *old_fg_i}), dtype=np.int32)
        w_arm_tot = np.sum(np.where(np.isin(J0, arm_group), W0, 0.0), axis=-1)
        s_wrist = (V - p_hd[None, :]) @ u_arm

        # 1. Strip 100% of stray finger/thumb weights from forearm & leather wrist bracer (s_wrist <= +0.012 m)
        m_prox = (w_arm_tot > 1e-4) & (s_wrist <= 0.012) & (sgn * V[:, 0] > 0.04)
        for iv in np.flatnonzero(m_prox):
            wt = float(w_arm_tot[iv])
            th_cuff = float(GRC.quintic_smoothstep((s_wrist[iv] + 0.012) / 0.024))
            others = [
                (int(J0[iv, k]), float(W0[iv, k]))
                for k in range(4)
                if (int(J0[iv, k]) not in arm_group) and W0[iv, k] > 1e-6
            ]
            cand = others + [(fa_i, wt * (1.0 - th_cuff)), (hd_i, wt * th_cuff)]
            cand.sort(key=lambda x: x[1], reverse=True)
            top4 = cand[:4]
            s4 = sum(w for _, w in top4)
            for k in range(4):
                if k < len(top4) and s4 > 1e-8:
                    J0[iv, k] = top4[k][0]
                    W0[iv, k] = top4[k][1] / s4
                else:
                    J0[iv, k] = 0
                    W0[iv, k] = 0.0

        # 2. 3D cKDTree geodesic split on distal hand (r=5.8mm welds outer/inner DC shell without bridging 28mm thumb air gap!)
        m_dist = (w_arm_tot > 0.10) & (s_wrist > 0.004) & (sgn * V[:, 0] > 0.15)
        dist_vids = np.flatnonzero(m_dist)
        if len(dist_vids) < 80:
            continue
        Vd = V[dist_vids]
        s_wr_d = s_wrist[dist_vids]
        kd = cKDTree(Vd)
        prs = kd.query_pairs(r=0.0058, output_type="ndarray")
        if len(prs) == 0:
            continue
        ew = np.linalg.norm(Vd[prs[:, 0]] - Vd[prs[:, 1]], axis=1).astype(np.float32)
        Gd = csr_matrix(
            (
                np.concatenate([ew, ew]),
                (np.concatenate([prs[:, 0], prs[:, 1]]), np.concatenate([prs[:, 1], prs[:, 0]])),
            ),
            shape=(len(Vd), len(Vd)),
        )

        th_seeds = np.flatnonzero(
            (Vd[:, 1] < p_hd[1] - 0.105)
            & (Vd[:, 1] > p_hd[1] - 0.175)
            & (sgn * Vd[:, 0] < sgn * p_hd[0] - 0.022)
            & (Vd[:, 2] > p_hd[2] + 0.040)
        )
        fg_seeds = np.flatnonzero(Vd[:, 1] < p_hd[1] - 0.165)
        if len(th_seeds) < 4 or len(fg_seeds) < 10:
            continue

        d_th = dijkstra(Gd, directed=False, indices=th_seeds, min_only=True)
        d_fg = dijkstra(Gd, directed=False, indices=fg_seeds, min_only=True)

        # Heal any disconnected micro-island via nearest connected thumb/finger neighbor in Vd
        conn_ok = np.isfinite(d_th) | np.isfinite(d_fg)
        if np.any(~conn_ok) and np.any(conn_ok):
            ok_idx = np.flatnonzero(conn_ok)
            _, nn = cKDTree(Vd[ok_idx]).query(Vd[~conn_ok], k=1)
            src = ok_idx[nn]
            d_th[~conn_ok] = d_th[src]
            d_fg[~conn_ok] = d_fg[src]
        d_th = np.where(np.isfinite(d_th), d_th, 1.0)
        d_fg = np.where(np.isfinite(d_fg), d_fg, 1.0)

        # 3. Fit exact 15-bone 5-finger joint centers directly to measured finger geometry
        m_th_pure = (d_th + 0.008 < d_fg) & (s_wr_d > 0.036)
        V_th = Vd[m_th_pure]
        d_th_sub = d_th[m_th_pure]
        q08, q34, q66, q88 = np.percentile(d_th_sub, [8.0, 34.0, 66.0, 88.0])
        p_th_tip = V_th[d_th_sub <= q08 + 0.003].mean(axis=0)
        p_th2 = V_th[np.abs(d_th_sub - q34) <= 0.010].mean(axis=0)
        p_th1 = V_th[np.abs(d_th_sub - q66) <= 0.011].mean(axis=0)
        p_th0 = V_th[d_th_sub >= q88 - 0.004].mean(axis=0)

        m_4f_pure = (d_fg < d_th) & (Vd[:, 1] < p_hd[1] - 0.075)
        m_mid4 = m_4f_pure & (Vd[:, 1] < p_hd[1] - 0.108) & (Vd[:, 1] > p_hd[1] - 0.168)
        z_ctrs = np.percentile(Vd[m_mid4, 2], [11.0, 37.0, 63.0, 89.0])  # pinky, ring, middle, index
        y_mcp = float(p_hd[1] - 0.086)

        digit_chains: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {
            "thumb": (p_th0, p_th1, p_th2, p_th_tip),
        }
        digit_y_spans: dict[str, tuple[float, float, float, float]] = {}
        for d_nm, zc in zip(("pinky", "ring", "middle", "index"), z_ctrs):
            m_dig = m_4f_pure & (np.abs(Vd[:, 2] - float(zc)) <= 0.015)
            V_dig = Vd[m_dig] if int(np.sum(m_dig)) >= 12 else Vd[m_4f_pure]
            y_tip = float(np.percentile(V_dig[:, 1], 3.0))
            L_dig = max(0.065, y_mcp - y_tip)
            y0, y1, y2 = y_mcp, y_mcp - 0.40 * L_dig, y_mcp - 0.72 * L_dig
            pts_d: list[np.ndarray] = []
            for yk in (y0, y1, y2, y_tip + 0.004):
                sl = V_dig[np.abs(V_dig[:, 1] - yk) <= 0.015]
                if len(sl) >= 3:
                    pts_d.append(np.array([float(sl[:, 0].mean()), float(yk), float(sl[:, 2].mean())], dtype=np.float64))
                else:
                    pts_d.append(np.array([float(V_dig[:, 0].mean()), float(yk), float(zc)], dtype=np.float64))
            digit_chains[d_nm] = (pts_d[0], pts_d[1], pts_d[2], pts_d[3])
            digit_y_spans[d_nm] = (y0, y1, y2, y_tip)

        # Create or update all 15 finger joints in gltf.nodes & sk.joints
        digit_j_idx: dict[str, tuple[int, int, int]] = {}
        for d_nm in ("index", "middle", "ring", "pinky", "thumb"):
            p0, p1, p2, ptip = digit_chains[d_nm]
            W0_m = GRC._make_y_bone_world_mat(p0, p1)
            W1_m = GRC._make_y_bone_world_mat(p1, p2)
            W2_m = GRC._make_y_bone_world_mat(p2, ptip)
            prev_nid = hd_nid
            j_triple: list[int] = []
            for k_seg, Wm in enumerate((W0_m, W1_m, W2_m)):
                bnm = f"finger_{side}_{d_nm}_{k_seg}"
                if bnm in jnames:
                    ji = jnames.index(bnm)
                    nid = int(sk.joints[ji])
                else:
                    nd = pygltflib.Node(
                        name=bnm,
                        translation=[0.0, 0.0, 0.0],
                        rotation=[0.0, 0.0, 0.0, 1.0],
                        scale=[1.0, 1.0, 1.0],
                        children=[],
                    )
                    gltf.nodes.append(nd)
                    nid = len(gltf.nodes) - 1
                    sk.joints.append(nid)
                    jnames.append(bnm)
                    joint_set.add(nid)
                    ji = len(jnames) - 1

                # Enforce exact parent-child chain (hand -> digit_0 -> digit_1 -> digit_2)
                old_p = parent_of.get(nid)
                if old_p is not None and old_p != prev_nid and gltf.nodes[old_p].children:
                    gltf.nodes[old_p].children = [c for c in gltf.nodes[old_p].children if int(c) != nid]
                if nid not in (gltf.nodes[prev_nid].children or []):
                    gltf.nodes[prev_nid].children = list(gltf.nodes[prev_nid].children or []) + [nid]
                parent_of[nid] = prev_nid
                G_world_joints[nid] = Wm
                prev_nid = nid
                j_triple.append(ji)
            digit_j_idx[d_nm] = (j_triple[0], j_triple[1], j_triple[2])

        # 4. Compute smooth C^2 zero-bleed phalanx weights across all distal hand vertices!
        tau_wrist = GRC.quintic_smoothstep((s_wr_d + 0.012) / 0.024)
        g_thumb = (
            tau_wrist
            * GRC.quintic_smoothstep((d_fg - d_th + 0.004) / 0.018)
            * GRC.quintic_smoothstep((s_wr_d - 0.036) / 0.030)
        )
        g_4f = (tau_wrist - g_thumb) * GRC.quintic_smoothstep(((y_mcp + 0.015) - Vd[:, 1]) / 0.028)
        w_palm = np.maximum(0.0, tau_wrist - g_thumb - g_4f)
        w_fore = np.maximum(0.0, 1.0 - tau_wrist)

        # Thumb 3-segment polyline weights
        th_a = np.stack([p_th0, p_th1, p_th2], axis=0)
        th_b = np.stack([p_th1, p_th2, p_th_tip], axis=0)
        th_ab = th_b - th_a
        th_ab2 = np.maximum(1e-8, np.sum(th_ab * th_ab, axis=1))
        t_th_seg = np.clip(np.sum((Vd[:, None, :] - th_a[None, :, :]) * th_ab[None, :, :], axis=2) / th_ab2[None, :], 0.0, 1.0)
        cl_th = th_a[None, :, :] + t_th_seg[:, :, None] * th_ab[None, :, :]
        d2_th = np.sum((Vd[:, None, :] - cl_th) ** 2, axis=2)
        w_th_3 = np.exp(-d2_th / (0.0125 ** 2)) + 1e-8
        w_th_3 /= np.sum(w_th_3, axis=1, keepdims=True)

        # 4-Finger Z-band x C^2 phalanx weights
        order_4 = ("pinky", "ring", "middle", "index")
        wz_4 = np.exp(-(((Vd[:, 2:3] - z_ctrs[None, :]) / 0.0130) ** 2)) + 1e-8
        wz_4 /= np.sum(wz_4, axis=1, keepdims=True)

        phalanx_4x3 = np.zeros((len(Vd), 4, 3), dtype=np.float64)
        for m_i, d_nm in enumerate(order_4):
            _y0, y1, y2, _yt = digit_y_spans[d_nm]
            t_pip = GRC.quintic_smoothstep(((y1 + 0.008) - Vd[:, 1]) / 0.016)
            t_dip = GRC.quintic_smoothstep(((y2 + 0.007) - Vd[:, 1]) / 0.014)
            phalanx_4x3[:, m_i, 0] = 1.0 - t_pip
            phalanx_4x3[:, m_i, 1] = t_pip * (1.0 - t_dip)
            phalanx_4x3[:, m_i, 2] = t_pip * t_dip

        all_hand_arm_set = set(arm_group.tolist()) | {
            j_k for trip in digit_j_idx.values() for j_k in trip
        }
        j_th0, j_th1, j_th2 = digit_j_idx["thumb"]

        for idx_d, iv in enumerate(dist_vids):
            wt = float(w_arm_tot[iv])
            if wt <= 1e-5:
                continue
            others = [
                (int(J0[iv, k]), float(W0[iv, k]))
                for k in range(4)
                if (int(J0[iv, k]) not in all_hand_arm_set) and W0[iv, k] > 1e-6
            ]
            cand: list[tuple[int, float]] = list(others)
            if w_fore[idx_d] > 1e-5:
                cand.append((fa_i, wt * float(w_fore[idx_d])))
            if w_palm[idx_d] > 1e-5:
                cand.append((hd_i, wt * float(w_palm[idx_d])))
            gt = float(g_thumb[idx_d])
            if gt > 1e-5:
                cand.append((j_th0, wt * gt * float(w_th_3[idx_d, 0])))
                cand.append((j_th1, wt * gt * float(w_th_3[idx_d, 1])))
                cand.append((j_th2, wt * gt * float(w_th_3[idx_d, 2])))
            g4 = float(g_4f[idx_d])
            if g4 > 1e-5:
                for m_i, d_nm in enumerate(order_4):
                    wm = g4 * float(wz_4[idx_d, m_i])
                    if wm > 1e-5:
                        jd0, jd1, jd2 = digit_j_idx[d_nm]
                        for pk, jdk in enumerate((jd0, jd1, jd2)):
                            wp = wm * float(phalanx_4x3[idx_d, m_i, pk])
                            if wp > 1e-5:
                                cand.append((jdk, wt * wp))

            cand.sort(key=lambda x: x[1], reverse=True)
            top4 = cand[:4]
            s4 = sum(w for _, w in top4)
            for k in range(4):
                if k < len(top4) and s4 > 1e-8:
                    J0[iv, k] = top4[k][0]
                    W0[iv, k] = top4[k][1] / s4
                else:
                    J0[iv, k] = 0
                    W0[iv, k] = 0.0

        upgraded_sides.append(side)
        th_all = list(digit_j_idx["thumb"])
        fg_all = [j_k for d_nm in order_4 for j_k in digit_j_idx[d_nm]]
        w_th_after = np.sum(np.where(np.isin(J0, th_all), W0, 0.0), axis=-1)
        w_fg_after = np.sum(np.where(np.isin(J0, fg_all), W0, 0.0), axis=-1)
        hand_reports[side] = {
            "distal_verts": int(len(dist_vids)),
            "thumb_verts": int(np.sum(w_th_after > 0.35)),
            "four_finger_verts": int(np.sum(w_fg_after > 0.35)),
            "cross_bleed_after": int(np.sum((w_th_after > 0.05) & (w_fg_after > 0.05))),
        }

    if upgraded_sides:
        j0_ctype = gltf.accessors[pr.attributes.JOINTS_0].componentType
        if len(sk.joints) > 255 and j0_ctype == 5121:
            j0_ctype = 5123  # UNSIGNED_SHORT
        j0_dtype = np.uint8 if j0_ctype == 5121 else np.uint16
        GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.JOINTS_0, J0.astype(j0_dtype), j0_ctype, "VEC4")
        GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.WEIGHTS_0, W0.astype(np.float32), 5126, "VEC4")

    return {"upgraded_hands": upgraded_sides, "hand_reports": hand_reports}


def _extract_measured_hand_bones_and_palm_canonical(
    V: np.ndarray,
    F: np.ndarray,
    J0: np.ndarray,
    W0: np.ndarray,
    jnames: list[str],
    jpos: Mapping[str, np.ndarray],
    side: str,
) -> tuple[dict[str, G.Bone], np.ndarray, np.ndarray, float]:
    """Measure anatomical 15-phalanx + forearm/hand Bone map, ROI mask, and exact algebraic palmar contact point."""
    sgn = 1.0 if side == "l" else -1.0
    p_fa = jpos[f"forearm_{side}"].copy()
    p_hd = jpos[f"hand_{side}"].copy()
    u_arm = (p_hd - p_fa) / max(float(np.linalg.norm(p_hd - p_fa)), 1e-12)

    fa_i = jnames.index(f"forearm_{side}")
    hd_i = jnames.index(f"hand_{side}")
    old_fg_i = [idx for idx, nm in enumerate(jnames) if nm.startswith(f"finger_{side}_") or nm.startswith(f"thumb_{side}")]
    arm_group = np.array(sorted({fa_i, hd_i, *old_fg_i}), dtype=np.int64)
    w_arm_tot = np.sum(np.where(np.isin(J0, arm_group), W0, 0.0), axis=-1)
    s_wrist = (V - p_hd[None, :]) @ u_arm

    roi = (w_arm_tot > 0.02) & (s_wrist > -0.042) & (sgn * V[:, 0] > 0.245)
    ids = np.flatnonzero(roi)
    P = V[ids]
    fmask = roi[F].all(axis=1)
    remap = np.full(len(V), -1, dtype=np.int64)
    remap[ids] = np.arange(len(ids))
    Fl = remap[F[fmask]]

    edges = np.unique(np.sort(np.concatenate((Fl[:, [0, 1]], Fl[:, [1, 2]], Fl[:, [2, 0]]), axis=0), axis=1), axis=0)
    seams = cKDTree(P).query_pairs(r=1e-5, output_type="ndarray")
    all_e = np.vstack([edges, seams]) if len(seams) else edges
    elen = np.linalg.norm(P[all_e[:, 0]] - P[all_e[:, 1]], axis=1) + 1e-12
    g_weld = coo_matrix(
        (np.concatenate([elen, elen]), (np.concatenate([all_e[:, 0], all_e[:, 1]]), np.concatenate([all_e[:, 1], all_e[:, 0]]))),
        shape=(len(P), len(P)),
    ).tocsr()
    _, comp = connected_components(g_weld, directed=False)
    main_c = int(np.argmax(np.bincount(comp)))

    P_th_tube = None
    dist_cut_mask = (comp == main_c) & (P[:, 1] < p_hd[1] - 0.114)
    dist_cut_ids = np.flatnonzero(dist_cut_mask)
    if len(dist_cut_ids) >= 40:
        sub_g = g_weld[dist_cut_ids][:, dist_cut_ids]
        _, dc_comp = connected_components(sub_g, directed=False)
        dc_order = np.argsort(np.bincount(dc_comp))[::-1]
        P4 = P[dist_cut_ids[dc_comp == int(dc_order[0])]]
        if len(dc_order) >= 2 and int(np.sum(dc_comp == int(dc_order[1]))) >= 25:
            P_th_tube = P[dist_cut_ids[dc_comp == int(dc_order[1])]]
    else:
        p_th_guess = p_hd + np.array([-sgn * 0.035, -0.105, 0.030])
        th_seeds = [int(cKDTree(P).query(p_th_guess, k=1)[1])]
        fg_seeds = np.flatnonzero(P[:, 1] < p_hd[1] - 0.165)
        d_th = dijkstra(g_weld, directed=False, indices=th_seeds, min_only=True)
        d_fg = dijkstra(g_weld, directed=False, indices=fg_seeds, min_only=True)
        P4 = P[(comp == main_c) & (d_fg < d_th) & (P[:, 1] < p_hd[1] - 0.080)]

    sl_upper4 = P4[P4[:, 1] >= np.percentile(P4[:, 1], 70.0)]
    sl_dist4 = P4[P4[:, 1] <= np.percentile(P4[:, 1], 60.0)]
    if len(sl_upper4) < 12:
        sl_upper4 = P4
    if len(sl_dist4) < 20:
        sl_dist4 = P4
    x_palm_up = float(np.percentile(sl_upper4[:, 0], 12.0 if side == "l" else 88.0))
    x_dors_up = float(np.percentile(sl_upper4[:, 0], 88.0 if side == "l" else 12.0))
    x_up_mid = 0.55 * x_palm_up + 0.45 * x_dors_up
    x_palm_dn = float(np.percentile(sl_dist4[:, 0], 10.0 if side == "l" else 90.0))
    x_dors_dn = float(np.percentile(sl_dist4[:, 0], 90.0 if side == "l" else 10.0))
    x_dn_mid = 0.50 * x_palm_dn + 0.50 * x_dors_dn
    x_palm_inner = 0.55 * x_palm_up + 0.45 * x_palm_dn
    x_mcp_bone = 0.55 * x_up_mid + 0.45 * x_dn_mid
    y_mcp = float(p_hd[1] - 0.092)
    tissue_m = 0.0085

    if P_th_tube is not None:
        z_th_true = min(float(np.percentile(P_th_tube[:, 2], 82.0)), float(np.max(P_th_tube[:, 2])) - 0.002)
    else:
        z_th_true = float(np.percentile(P4[:, 2], 87.0)) + 0.014
    z_lo4 = float(np.percentile(P4[:, 2], 8.0))
    z_hi4 = min(float(np.percentile(P4[:, 2], 80.0)), z_th_true - 0.0188)
    if z_hi4 - z_lo4 < 0.048:
        z_lo4 = z_hi4 - 0.048
    z_ctrs = np.linspace(z_lo4, z_hi4, 4)
    z_mid_palm = float(np.mean(z_ctrs))
    p_mcp_mid = np.array([x_mcp_bone, y_mcp, z_mid_palm], dtype=np.float64)

    if P_th_tube is not None:
        p_th_tip_raw = P_th_tube[P_th_tube[:, 1] <= np.percentile(P_th_tube[:, 1], 14.0)].mean(axis=0)
        p_th_top_raw = P_th_tube[P_th_tube[:, 1] >= np.percentile(P_th_tube[:, 1], 75.0)].mean(axis=0)
        x_th_tip = float(p_th_tip_raw[0])
        y_th_tip = float(p_th_tip_raw[1]) + 0.006
        x_th_cmc = 0.35 * float(x_palm_inner) + 0.65 * float(p_th_top_raw[0])
        y_th_cmc = float(p_hd[1] - 0.044)
    else:
        x_th_cmc = float(x_palm_inner) - sgn * 0.018
        y_th_cmc = float(p_hd[1] - 0.044)
        x_th_tip = float(x_palm_inner) - sgn * 0.036
        y_th_tip = float(p_hd[1] - 0.145)

    p_th0 = np.array([x_th_cmc, y_th_cmc, z_th_true], dtype=np.float64)
    p_th_end = np.array([x_th_tip, y_th_tip, z_th_true], dtype=np.float64)
    p_th1 = p_th0 + 0.36 * (p_th_end - p_th0) + np.array([+sgn * 0.0025, 0.0, 0.0], dtype=np.float64)
    p_th2 = p_th0 + 0.70 * (p_th_end - p_th0) + np.array([+sgn * 0.0018, 0.0, 0.0], dtype=np.float64)

    palmar_vec = np.array([-1.0 if side == "l" else 1.0, 0.0, 0.0], dtype=np.float64)
    y_tip_med = float(np.percentile(P4[:, 1], 6.0))
    L_unison = max(0.076, min(0.0955, (y_mcp - y_tip_med) - 0.004))
    d_mid0 = G._unit(np.array([0.0, -0.45 * L_unison, 0.0]), "d_mid0")
    x_flex = G._unit(np.cross(d_mid0, palmar_vec), "x_flex")
    chains: dict[str, list[np.ndarray]] = {"thumb": [p_th0, p_th1, p_th2, p_th_end]}
    for d_nm, zc in zip(("pinky", "ring", "middle", "index"), z_ctrs):
        p0_d = np.array([x_mcp_bone, y_mcp, float(zc)], dtype=np.float64)
        p1_d = p0_d + np.array([0.0, -0.45 * L_unison, 0.0], dtype=np.float64)
        p2_d = p0_d + np.array([0.0, -0.77 * L_unison, 0.0], dtype=np.float64)
        p3_d = p0_d + np.array([0.0, -1.00 * L_unison, 0.0], dtype=np.float64)
        chains[d_nm] = [p0_d, p1_d, p2_d, p3_d]

    hand_tail = p_hd + np.array([0.0, -0.088, 0.0], dtype=np.float64)
    bones: dict[str, G.Bone] = {
        f"forearm_{side}": G.Bone(f"forearm_{side}", f"upper_arm_{side}", p_fa, p_hd, 0.015),
        f"hand_{side}": G.Bone(f"hand_{side}", f"forearm_{side}", p_hd, hand_tail, 0.015, flexion_axis=x_flex),
    }
    for d_nm in G.FINGERS:
        pts = chains[d_nm]
        for k in range(3):
            bn = f"finger_{side}_{d_nm}_{k}"
            par = f"hand_{side}" if k == 0 else f"finger_{side}_{d_nm}_{k - 1}"
            bones[bn] = G.Bone(bn, par, pts[k], pts[k + 1], 0.015, flexion_axis=x_flex)

    G_tmp = G.build_anatomical_hand_bind(bones, side)
    z_hand_bind = G_tmp[f"hand_{side}"][:3, 2]
    palm_contact_bind = p_mcp_mid + tissue_m * z_hand_bind
    return bones, roi, palm_contact_bind, tissue_m


def _compile_closed_form_grasp_rig_in_place(
    gltf: pygltflib.GLTF2,
    blob_ba: bytearray,
    sk: pygltflib.Skin,
    parent_of: dict[int, int],
    G_world_joints: dict[int, np.ndarray],
    joint_set: set[int],
) -> dict[str, Any]:
    """Compile GateGrip-certified 5-finger hands + rigid armor + disjoint shoulder/elbow skinning in place."""
    skinned_mis = [
        mi
        for mi, m in enumerate(gltf.meshes)
        if m.primitives and m.primitives[0].attributes.JOINTS_0 is not None and m.primitives[0].attributes.POSITION is not None
    ]
    if not skinned_mis:
        return {"enabled": False}

    body_mi = max(skinned_mis, key=lambda mi: gltf.accessors[gltf.meshes[mi].primitives[0].attributes.POSITION].count)
    pr = gltf.meshes[body_mi].primitives[0]
    V = GRC._read_accessor(gltf, blob_ba, pr.attributes.POSITION).astype(np.float64)
    F = GRC._read_accessor(gltf, blob_ba, pr.indices).reshape(-1, 3).astype(np.int64)
    J0 = GRC._read_accessor(gltf, blob_ba, pr.attributes.JOINTS_0).astype(np.int64)
    W0 = GRC._read_accessor(gltf, blob_ba, pr.attributes.WEIGHTS_0).astype(np.float64)

    jnames = [gltf.nodes[int(j)].name for j in sk.joints]
    jpos = {gltf.nodes[int(j)].name: G_world_joints[int(j)][:3, 3].copy() for j in sk.joints}

    # Ensure all 30 canonical finger_{l,r}_{digit}_{0..2} nodes exist in gltf.nodes & sk.joints
    for side in ("l", "r"):
        hd_nid = int(sk.joints[jnames.index(f"hand_{side}")])
        for d_nm in G.FINGERS:
            prev_nid = hd_nid
            for k_seg in range(3):
                bnm = f"finger_{side}_{d_nm}_{k_seg}"
                if bnm in jnames:
                    nid = int(sk.joints[jnames.index(bnm)])
                else:
                    nd = pygltflib.Node(
                        name=bnm,
                        translation=[0.0, 0.0, 0.0],
                        rotation=[0.0, 0.0, 0.0, 1.0],
                        scale=[1.0, 1.0, 1.0],
                        children=[],
                    )
                    gltf.nodes.append(nd)
                    nid = len(gltf.nodes) - 1
                    sk.joints.append(nid)
                    jnames.append(bnm)
                    joint_set.add(nid)
                    G_world_joints[nid] = G_world_joints[hd_nid].copy()
                old_p = parent_of.get(nid)
                if old_p is not None and old_p != prev_nid and gltf.nodes[old_p].children:
                    gltf.nodes[old_p].children = [c for c in gltf.nodes[old_p].children if int(c) != nid]
                if nid not in (gltf.nodes[prev_nid].children or []):
                    gltf.nodes[prev_nid].children = list(gltf.nodes[prev_nid].children or []) + [nid]
                parent_of[nid] = prev_nid
                prev_nid = nid

    edges_body = G._unique_edges(F)
    body_seams = cKDTree(V).query_pairs(r=2e-5, output_type="ndarray")
    all_e_weld = np.vstack([edges_body, body_seams]) if len(body_seams) else edges_body
    g_adj = coo_matrix(
        (np.ones(2 * len(all_e_weld), dtype=np.float64),
         (np.concatenate([all_e_weld[:, 0], all_e_weld[:, 1]]), np.concatenate([all_e_weld[:, 1], all_e_weld[:, 0]]))),
        shape=(len(V), len(V)),
    ).tocsr()
    _, comp_b = connected_components(g_adj, directed=False)
    main_body_c = int(np.argmax(np.bincount(comp_b)))

    rigid_armor_mask = np.zeros(len(V), dtype=bool)
    for side_a, sgn_a in (("l", +1.0), ("r", -1.0)):
        if f"clavicle_{side_a}" not in jnames or f"forearm_{side_a}" not in jnames or f"upper_arm_{side_a}" not in jnames:
            continue
        cl_id = jnames.index(f"clavicle_{side_a}")
        ua_id = jnames.index(f"upper_arm_{side_a}")
        fa_id = jnames.index(f"forearm_{side_a}")
        for cid_b in range(int(comp_b.max()) + 1):
            if cid_b == main_body_c:
                continue
            cmask = comp_b == cid_b
            vc = V[cmask]
            cx_mean, cy_min, cy_max = float(vc[:, 0].mean()), float(vc[:, 1].min()), float(vc[:, 1].max())
            if sgn_a * cx_mean > 0.10 and cy_min >= 1.37:
                # Deltoid-coupled shoulder pauldron: 56% clavicle + 44% upper_arm so the iron pauldron tilts
                # downward/forward flush with the upper sleeve instead of hovering over air when arms lower!
                J0[cmask, :], W0[cmask, :] = 0, 0.0
                J0[cmask, 0], W0[cmask, 0] = cl_id, 0.56
                J0[cmask, 1], W0[cmask, 1] = ua_id, 0.44
                rigid_armor_mask |= cmask
            elif sgn_a * cx_mean > 0.22 and cy_min >= 0.96 and cy_max <= 1.22:
                J0[cmask, :], W0[cmask, :] = 0, 0.0
                J0[cmask, 0], W0[cmask, 0] = fa_id, 1.0
                rigid_armor_mask |= cmask

    ua_l_id, ua_r_id = jnames.index("upper_arm_l"), jnames.index("upper_arm_r")
    fa_l_id, fa_r_id = jnames.index("forearm_l"), jnames.index("forearm_r")
    cl_l_id, cl_r_id = jnames.index("clavicle_l"), jnames.index("clavicle_r")
    ch_id = jnames.index("chest")
    torso_ids = {jnames.index(nm) for nm in ("hips", "spine", "spine1", "chest", "neck", "head") if nm in jnames}
    ribcage_mask = ((np.abs(V[:, 0]) < 0.175) & (V[:, 1] < 1.31)) | (np.abs(V[:, 0]) < 0.145)
    for vi in np.flatnonzero(ribcage_mask & np.isin(J0, [ua_l_id, ua_r_id, fa_l_id, fa_r_id]).any(axis=1)):
        fb = (cl_l_id if V[vi, 0] >= 0 else cl_r_id) if V[vi, 1] >= 1.38 else ch_id
        cm: dict[int, float] = {}
        for k in range(4):
            jid, wv = int(J0[vi, k]), float(W0[vi, k])
            if wv > 0:
                tgt_b = fb if jid in (ua_l_id, ua_r_id, fa_l_id, fa_r_id) else jid
                cm[tgt_b] = cm.get(tgt_b, 0.0) + wv
        t4 = sorted(cm.items(), key=lambda x: x[1], reverse=True)[:4]
        s4 = sum(w for _, w in t4)
        J0[vi, :], W0[vi, :] = 0, 0.0
        for k, (ji, wv) in enumerate(t4):
            J0[vi, k], W0[vi, k] = ji, wv / s4

    arm_check_ids = [ua_l_id, ua_r_id, fa_l_id, fa_r_id, jnames.index("hand_l"), jnames.index("hand_r")]
    w_arm_exist = np.sum(np.where(np.isin(J0, arm_check_ids), W0, 0.0), axis=-1)
    for vi in np.flatnonzero((w_arm_exist > 0.50) & (np.abs(V[:, 0]) > 0.245) & (V[:, 1] < 1.28) & np.isin(J0, list(torso_ids)).any(axis=1)):
        tgt = (fa_l_id if V[vi, 1] < 1.20 else ua_l_id) if V[vi, 0] >= 0 else (fa_r_id if V[vi, 1] < 1.20 else ua_r_id)
        cm2: dict[int, float] = {}
        for k in range(4):
            jid, wv = int(J0[vi, k]), float(W0[vi, k])
            if wv > 0:
                cm2[tgt if jid in torso_ids else jid] = cm2.get(tgt if jid in torso_ids else jid, 0.0) + wv
        t4 = sorted(cm2.items(), key=lambda x: x[1], reverse=True)[:4]
        s4 = sum(w for _, w in t4)
        J0[vi, :], W0[vi, :] = 0, 0.0
        for k, (ji, wv) in enumerate(t4):
            J0[vi, k], W0[vi, k] = ji, wv / s4

    if len(body_seams):
        _, seam_grps = G._union_find_groups(len(V), np.asarray(body_seams, dtype=np.int64))
        for members in seam_grps.values():
            if len(members) > 1:
                w_acc: dict[int, float] = {}
                for mv in members:
                    for k in range(4):
                        wv = float(W0[mv, k])
                        if wv > 1e-8:
                            jid = int(J0[mv, k])
                            w_acc[jid] = w_acc.get(jid, 0.0) + wv
                top4 = sorted(w_acc.items(), key=lambda x: x[1], reverse=True)[:4]
                s4 = sum(w for _, w in top4)
                J0[members, :], W0[members, :] = 0, 0.0
                if s4 > 1e-12:
                    for k, (jid, wv) in enumerate(top4):
                        J0[members, k], W0[members, k] = jid, wv / s4

    bones_l, roi_l, palm_l, tissue_l = _extract_measured_hand_bones_and_palm_canonical(V, F, J0, W0, jnames, jpos, "l")
    bones_r, roi_r, palm_r, tissue_r = _extract_measured_hand_bones_and_palm_canonical(V, F, J0, W0, jnames, jpos, "r")

    for side_s, roi_s in (("l", roi_l), ("r", roi_r)):
        fa_idx_s = jnames.index(f"forearm_{side_s}")
        hd_idx_s = jnames.index(f"hand_{side_s}")
        fg_set_s = {hd_idx_s} | {idx for idx, nm in enumerate(jnames) if nm.startswith(f"finger_{side_s}_") or nm.startswith(f"thumb_{side_s}")}
        stray = (~roi_s) & np.isin(J0, list(fg_set_s)).any(axis=1)
        for vi in np.flatnonzero(stray):
            c_st: dict[int, float] = {}
            for k in range(4):
                jid, wv = int(J0[vi, k]), float(W0[vi, k])
                if wv > 0.0:
                    tgt_j = fa_idx_s if jid in fg_set_s else jid
                    c_st[tgt_j] = c_st.get(tgt_j, 0.0) + wv
            top4 = sorted(c_st.items(), key=lambda x: x[1], reverse=True)[:4]
            s4 = sum(w for _, w in top4)
            J0[vi, :], W0[vi, :] = 0, 0.0
            for k, (jid, wv) in enumerate(top4):
                J0[vi, k], W0[vi, k] = jid, wv / s4

    comp_l = G.compile_clean_5finger_hands(
        V, F, J0, W0, jnames, bones_l, "l",
        roi_mask=roi_l, wrist_band_m=(-0.028, 0.035), shell_max_m=0.006,
        blend_band=1.35, strict_shell=False, interfinger_groove_blend_m=0.016,
        outer_smooth_iters=14,
    )
    comp_r = G.compile_clean_5finger_hands(
        V, F, comp_l.J0, comp_l.W0, jnames, bones_r, "r",
        roi_mask=roi_r, wrist_band_m=(-0.028, 0.035), shell_max_m=0.006,
        blend_band=1.35, strict_shell=False, interfinger_groove_blend_m=0.016,
        outer_smooth_iters=14,
    )

    J0_cur = comp_r.J0.copy()
    W0_cur = comp_r.W0.astype(np.float64).copy()
    u_fa_l = G._unit(jpos["hand_l"] - jpos["forearm_l"], "ufa_l")
    u_fa_r = G._unit(jpos["hand_r"] - jpos["forearm_r"], "ufa_r")
    sw_l = (V - jpos["hand_l"][None, :]) @ u_fa_l
    sw_r = (V - jpos["hand_r"][None, :]) @ u_fa_r

    for vi in np.flatnonzero((~roi_l) & (~roi_r) & (~rigid_armor_mask) & np.isin(J0_cur, [fa_l_id, fa_r_id]).any(axis=1)):
        cm_m: dict[int, float] = {}
        for k in range(4):
            jid, wv = int(J0_cur[vi, k]), float(W0_cur[vi, k])
            if wv > 0:
                tgt_m = ua_l_id if jid == fa_l_id else (ua_r_id if jid == fa_r_id else jid)
                cm_m[tgt_m] = cm_m.get(tgt_m, 0.0) + wv
        t4 = sorted(cm_m.items(), key=lambda x: x[1], reverse=True)[:4]
        s4 = sum(w for _, w in t4)
        J0_cur[vi, :], W0_cur[vi, :] = 0, 0.0
        for k, (ji, wv) in enumerate(t4):
            J0_cur[vi, k], W0_cur[vi, k] = ji, wv / s4

    def _solve_mmatrix_cg(dom_bool: np.ndarray, tau_per_v: np.ndarray, solve_col_ids: list[int]) -> None:
        coo_g = g_adj.tocoo()
        touch = dom_bool[coo_g.row] | dom_bool[coo_g.col]
        sub_b = np.zeros(len(V), dtype=bool)
        sub_b[coo_g.row[touch]] = True
        sub_b[coo_g.col[touch]] = True
        s_vids = np.flatnonzero(sub_b)
        if not len(s_vids):
            return
        tau_loc = np.where(dom_bool[s_vids], tau_per_v[s_vids], 0.0)
        rm = np.full(len(V), -1, dtype=np.int64)
        rm[s_vids] = np.arange(len(s_vids))
        es = sub_b[coo_g.row] & sub_b[coo_g.col]
        ru_s, rv_s = rm[coo_g.row[es]], rm[coo_g.col[es]]
        A_s = coo_matrix((coo_g.data[es], (ru_s, rv_s)), shape=(len(s_vids), len(s_vids))).tocsr()
        deg_s = np.maximum(np.asarray(A_s.sum(axis=1)).ravel(), 1.0)
        te_s = np.sqrt(tau_loc[ru_s] * tau_loc[rv_s]) * coo_g.data[es]
        A_ts = coo_matrix((te_s, (ru_s, rv_s)), shape=(len(s_vids), len(s_vids))).tocsc()
        d_ts = np.asarray(A_ts.sum(axis=1)).ravel()
        M_s = (diags(deg_s + d_ts, format="csc") - A_ts).tocsc()

        W_in = np.zeros((len(s_vids), len(solve_col_ids)), dtype=np.float64)
        col_lookup = {jid: ci for ci, jid in enumerate(solve_col_ids)}
        for k in range(4):
            jc = J0_cur[s_vids, k]
            wc = W0_cur[s_vids, k]
            for ci, jid in enumerate(solve_col_ids):
                mc = jc == jid
                W_in[mc, ci] += wc[mc]
        W_rem = np.maximum(0.0, 1.0 - W_in.sum(axis=1))
        W_out = np.zeros_like(W_in)
        inv_diag_m = diags(1.0 / np.maximum(M_s.diagonal(), 1e-12))
        for ci in range(len(solve_col_ids)):
            rhs_s = deg_s * W_in[:, ci]
            if float(np.max(rhs_s)) > 1e-13:
                sol_ci, _ = cg(M_s, rhs_s, x0=W_in[:, ci], rtol=1e-6, maxiter=90, M=inv_diag_m)
                W_out[:, ci] = np.maximum(0.0, sol_ci)

        f_ids = np.flatnonzero(tau_loc > 1e-6)
        tot_o = np.maximum(W_out[f_ids].sum(axis=1, keepdims=True), 1e-12)
        W_out[f_ids] = np.where(
            W_out[f_ids].sum(axis=1, keepdims=True) > 1e-11,
            W_out[f_ids] * (np.maximum(0.0, 1.0 - W_rem[f_ids])[:, None] / tot_o),
            W_in[f_ids],
        )
        sc_arr = np.asarray(solve_col_ids, dtype=np.int64)
        pure_m = f_ids[W_rem[f_ids] <= 1e-8]
        if len(pure_m):
            ord_m = np.argsort(-W_out[pure_m], axis=1, kind="stable")
            k_take = min(4, W_out.shape[1])
            t4i = ord_m[:, :k_take]
            t4w = np.take_along_axis(W_out[pure_m], t4i, axis=1)
            if W_out.shape[1] >= 5:
                f5w = np.take_along_axis(W_out[pure_m], ord_m[:, 4:5], axis=1)
                t4w = np.maximum(0.0, t4w - f5w)
            t4w[t4w < 1e-9] = 0.0
            J0_cur[s_vids[pure_m], :], W0_cur[s_vids[pure_m], :] = 0, 0.0
            J0_cur[s_vids[pure_m], :k_take] = sc_arr[t4i]
            W0_cur[s_vids[pure_m], :k_take] = t4w / np.maximum(t4w.sum(axis=1, keepdims=True), 1e-12)
        for fi_x in f_ids[W_rem[f_ids] > 1e-8]:
            vi = int(s_vids[fi_x])
            cm_x = [(int(J0_cur[vi, k]), float(W0_cur[vi, k])) for k in range(4) if int(J0_cur[vi, k]) not in col_lookup and W0_cur[vi, k] > 1e-8]
            for ci, jid in enumerate(solve_col_ids):
                if W_out[fi_x, ci] > 1e-8:
                    cm_x.append((jid, float(W_out[fi_x, ci])))
            cm_x.sort(key=lambda x: x[1], reverse=True)
            f5x = cm_x[4][1] if len(cm_x) >= 5 else 0.0
            t4x = [(j_i, max(0.0, w_i - f5x)) for j_i, w_i in cm_x[:4]]
            s4x = sum(w for _, w in t4x)
            J0_cur[vi, :], W0_cur[vi, :] = 0, 0.0
            if s4x > 1e-12:
                for k, (ji, wv) in enumerate(t4x):
                    J0_cur[vi, k], W0_cur[vi, k] = ji, wv / s4x

    ub_all_names = ("hips", "spine", "spine1", "chest", "neck", "head", "clavicle_l", "upper_arm_l", "forearm_l", "clavicle_r", "upper_arm_r", "forearm_r")
    ub_all_ids = [jnames.index(nm) for nm in ub_all_names if nm in jnames]
    sw_side = np.where(V[:, 0] >= 0.0, sw_l, sw_r)
    pin_hand = roi_l | roi_r | rigid_armor_mask
    dom_ub = (V[:, 1] >= 0.90) & (~pin_hand)
    tau_ub = (
        720.0
        * G._smootherstep((V[:, 1] - 0.92) / 0.10)
        * (1.0 - G._smootherstep((sw_side - (-0.085)) / 0.035) * G._smootherstep((np.abs(V[:, 0]) - 0.22) / 0.04))
    )
    _solve_mmatrix_cg(dom_ub, tau_ub, ub_all_ids)

    ub_3d_mask = (V[:, 1] >= 0.92) & (~pin_hand)
    ub_3d_ids = np.flatnonzero(ub_3d_mask)
    if len(ub_3d_ids):
        kd_ub = cKDTree(V[ub_3d_ids])
        dm_ub = kd_ub.sparse_distance_matrix(kd_ub, max_distance=0.030, output_type="coo_matrix")
        kw_ub = np.exp(-0.5 * ((dm_ub.data / 0.014) ** 2))
        K_ub = coo_matrix((kw_ub, (dm_ub.row, dm_ub.col)), shape=(len(ub_3d_ids), len(ub_3d_ids))).tocsr()
        ksum_ub = np.maximum(np.asarray(K_ub.sum(axis=1)).ravel(), 1e-12)[:, None]

        W_ub3 = np.zeros((len(ub_3d_ids), len(ub_all_ids)), dtype=np.float64)
        ub_lookup3 = {jid: ci for ci, jid in enumerate(ub_all_ids)}
        for k in range(4):
            jc3 = J0_cur[ub_3d_ids, k]
            wc3 = W0_cur[ub_3d_ids, k]
            for ci, jid in enumerate(ub_all_ids):
                mc3 = jc3 == jid
                W_ub3[mc3, ci] += wc3[mc3]
        W_rem3 = np.maximum(0.0, 1.0 - W_ub3.sum(axis=1))
        W_sm3 = (K_ub @ W_ub3) / ksum_ub
        blend3 = G._smootherstep((V[ub_3d_ids, 1] - 0.92) / 0.08)[:, None]
        W_fin3 = (1.0 - blend3) * W_ub3 + blend3 * W_sm3

        y_u3 = V[ub_3d_ids, 1]
        ax_u3 = np.abs(V[ub_3d_ids, 0])
        for src_nm, dst_nm, y0_c, dy_c in (("hips", "spine", 0.94, 0.08), ("spine", "spine1", 1.00, 0.08), ("spine1", "chest", 1.06, 0.08)):
            if src_nm in jnames and dst_nm in jnames:
                js, jd = jnames.index(src_nm), jnames.index(dst_nm)
                if js in ub_lookup3 and jd in ub_lookup3:
                    cs, cd = ub_lookup3[js], ub_lookup3[jd]
                    mv_c = W_fin3[:, cs] * G._smootherstep((y_u3 - y0_c) / dy_c)
                    W_fin3[:, cs] -= mv_c
                    W_fin3[:, cd] += mv_c

        arm_ub_ramp = G._smootherstep((w_arm_exist[ub_3d_ids] - 0.25) / 0.40)
        free_arm_fade = arm_ub_ramp * (1.0 - G._smootherstep((y_u3 - 1.27) / 0.08)) * G._smootherstep((ax_u3 - 0.205) / 0.035)
        for side_df, ua_j, cl_j in (("l", ua_l_id, cl_l_id), ("r", ua_r_id, cl_r_id)):
            side_m = (V[ub_3d_ids, 0] >= 0.0) if side_df == "l" else (V[ub_3d_ids, 0] < 0.0)
            cu = ub_lookup3[ua_j]
            for src_j in (cl_j, ch_id, *(jnames.index(nm) for nm in ("spine", "spine1", "hips") if nm in jnames)):
                if src_j in ub_lookup3:
                    cs = ub_lookup3[src_j]
                    moved = np.where(side_m, W_fin3[:, cs] * free_arm_fade, 0.0)
                    W_fin3[:, cs] -= moved
                    W_fin3[:, cu] += moved

        for side_el, ua_j, fa_j, sw_arr in (("l", ua_l_id, fa_l_id, sw_l), ("r", ua_r_id, fa_r_id, sw_r)):
            side_m_el = (V[ub_3d_ids, 0] >= 0.0) if side_el == "l" else (V[ub_3d_ids, 0] < 0.0)
            t_lin_u = np.clip((sw_arr[ub_3d_ids] - (-0.275)) / 0.220, 0.0, 1.0)
            t_fa_u = np.where(side_m_el, 0.82 * t_lin_u + 0.18 * G._smootherstep(t_lin_u), 0.0)
            cu, cf = ub_lookup3[ua_j], ub_lookup3[fa_j]
            mv_fa = W_fin3[:, cu] * t_fa_u
            W_fin3[:, cu] -= mv_fa
            W_fin3[:, cf] += mv_fa

        tot3 = np.maximum(W_fin3.sum(axis=1, keepdims=True), 1e-12)
        W_fin3 *= np.maximum(0.0, 1.0 - W_rem3)[:, None] / tot3
        ub_arr3 = np.asarray(ub_all_ids, dtype=np.int64)
        pure3 = np.flatnonzero(W_rem3 <= 1e-8)
        if len(pure3):
            ord3 = np.argsort(-W_fin3[pure3], axis=1, kind="stable")
            t4i3 = ord3[:, :4]
            t4w3 = np.take_along_axis(W_fin3[pure3], t4i3, axis=1)
            f5w3 = np.take_along_axis(W_fin3[pure3], ord3[:, 4:5], axis=1)
            t4w3 = np.maximum(0.0, t4w3 - f5w3)
            t4w3[t4w3 < 1e-9] = 0.0
            J0_cur[ub_3d_ids[pure3]] = ub_arr3[t4i3]
            W0_cur[ub_3d_ids[pure3]] = t4w3 / np.maximum(t4w3.sum(axis=1, keepdims=True), 1e-12)
        for idx3 in np.flatnonzero(W_rem3 > 1e-8):
            vi = int(ub_3d_ids[idx3])
            cm3 = [(int(J0_cur[vi, k]), float(W0_cur[vi, k])) for k in range(4) if int(J0_cur[vi, k]) not in ub_lookup3 and W0_cur[vi, k] > 1e-8]
            for ci, jid in enumerate(ub_all_ids):
                if W_fin3[idx3, ci] > 1e-8:
                    cm3.append((jid, float(W_fin3[idx3, ci])))
            cm3.sort(key=lambda x: x[1], reverse=True)
            f5_3 = cm3[4][1] if len(cm3) >= 5 else 0.0
            t4_3 = [(j_i, max(0.0, w_i - f5_3)) for j_i, w_i in cm3[:4]]
            s4_3 = sum(w for _, w in t4_3)
            J0_cur[vi, :], W0_cur[vi, :] = 0, 0.0
            if s4_3 > 1e-12:
                for k, (ji, wv) in enumerate(t4_3):
                    J0_cur[vi, k], W0_cur[vi, k] = ji, wv / s4_3

    W32 = W0_cur.astype(np.float32)
    largest = np.argmax(W32, axis=1)
    residual = 1.0 - W32.sum(axis=1, dtype=np.float64)
    W32[np.arange(len(V)), largest] += residual.astype(np.float32)

    # Update G_world_joints for upper_arm, forearm, hand, and all 30 finger joints to exact anatomical frames!
    name_to_nid = {gltf.nodes[int(j)].name: int(j) for j in sk.joints}
    for nm, M in comp_l.G_bind.items():
        G_world_joints[name_to_nid[nm]] = M.copy()
    for nm, M in comp_r.G_bind.items():
        G_world_joints[name_to_nid[nm]] = M.copy()
    G_world_joints[name_to_nid["upper_arm_l"]] = G.anatomical_bone_frame(
        jpos["upper_arm_l"], jpos["forearm_l"], comp_l.G_bind["forearm_l"][:3, 0]
    )
    G_world_joints[name_to_nid["upper_arm_r"]] = G.anatomical_bone_frame(
        jpos["upper_arm_r"], jpos["forearm_r"], comp_r.G_bind["forearm_r"][:3, 0]
    )

    j0_ctype = gltf.accessors[pr.attributes.JOINTS_0].componentType
    if len(sk.joints) > 255 and j0_ctype == 5121:
        j0_ctype = 5123
    j0_dtype = np.uint8 if j0_ctype == 5121 else np.uint16
    GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.JOINTS_0, J0_cur.astype(j0_dtype), j0_ctype, "VEC4")
    GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.WEIGHTS_0, W32, 5126, "VEC4")

    return {
        "enabled": True,
        "body_mesh_index": body_mi,
        "bones_l": bones_l,
        "bones_r": bones_r,
        "palm_contact_bind_l": palm_l,
        "palm_contact_bind_r": palm_r,
        "tissue_l": tissue_l,
        "tissue_r": tissue_r,
        "G_bind_l": comp_l.G_bind,
        "G_bind_r": comp_r.G_bind,
        "roi_l": roi_l,
        "roi_r": roi_r,
        "diagnostics_l": comp_l.diagnostics,
        "diagnostics_r": comp_r.diagnostics,
    }


def overwrite_body_skin_weights_in_gltf(
    gltf: pygltflib.GLTF2,
    J0_new: np.ndarray,
    W0_new: np.ndarray,
    *,
    body_mesh_index: int = 2,
) -> None:
    """Overwrite JOINTS_0 and WEIGHTS_0 in-place on ``gltf.meshes[body_mesh_index].primitives[0]``."""
    gltf.convert_buffers(pygltflib.BufferFormat.BINARYBLOB)
    blob_ba = bytearray(gltf.binary_blob() or b"")
    pr = gltf.meshes[int(body_mesh_index)].primitives[0]
    j0_ctype = gltf.accessors[pr.attributes.JOINTS_0].componentType
    if len(gltf.skins[0].joints) > 255 and j0_ctype == 5121:
        j0_ctype = 5123
    j0_dtype = np.uint8 if j0_ctype == 5121 else np.uint16
    W_arr = np.asarray(W0_new, dtype=np.float32)
    J_arr = np.asarray(J0_new, dtype=np.int64).copy()
    # Canonicalize unused (w == 0) influence columns to the vertex's primary slot (Forensic Playbook §4.1)
    J_arr = np.where(W_arr > 0.0, J_arr, J_arr[:, 0:1])
    GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.JOINTS_0, np.asarray(J_arr, dtype=j0_dtype), j0_ctype, "VEC4")
    GRC._overwrite_or_append_accessor(gltf, blob_ba, pr.attributes.WEIGHTS_0, W_arr, 5126, "VEC4")
    while len(blob_ba) % 4 != 0:
        blob_ba.append(0)
    gltf.buffers[0].byteLength = len(blob_ba)
    gltf.set_binary_blob(bytes(blob_ba))


def enforce_hemisphere_continuity(
    quats_xyzw: np.ndarray,
    q_bind_xyzw: np.ndarray,
    *,
    cyclic: bool = False,
) -> np.ndarray:
    """Float64 unit normalization + bind-anchored sequential hemisphere unwrap ``q_k . q_{k-1} >= 0``."""
    q = np.asarray(quats_xyzw, dtype=np.float64).copy()
    q /= np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    qb = np.asarray(q_bind_xyzw, dtype=np.float64)
    qb /= max(float(np.linalg.norm(qb)), 1e-12)
    if float(np.dot(q[0], qb)) < 0.0:
        q[0] = -q[0]
    if cyclic and q.shape[0] >= 2:
        q[-1] = q[0].copy()
    for k in range(1, q.shape[0]):
        if float(np.dot(q[k], q[k - 1])) < 0.0:
            q[k] = -q[k]
    return q.astype(np.float32)


def prepare_canonical_identity_rig_glb(
    src_glb_path: str | Path,
    out_canonical_glb_path: str | Path | None = None,
    *,
    target_height_m: float | None = None,
    add_weapon_sockets: bool = True,
    compile_closed_form_grasp_hands: bool = False,
) -> tuple[pygltflib.GLTF2, dict[str, Any]]:
    """Normalize a skinned GLB to identity container TRS, y=0.000m floor soles, floor ``root`` joint & exact IBMs."""
    gltf = pygltflib.GLTF2().load(str(src_glb_path))
    gltf.convert_buffers(pygltflib.BufferFormat.BINARYBLOB)
    blob_ba = bytearray(gltf.binary_blob() or b"")

    parent_of, world_mats = GRC._compute_gltf_world_matrices(gltf)
    sk = gltf.skins[0]
    orig_jnodes = [int(j) for j in sk.joints]

    # 1. Measure world mesh bounds across all skinned primitives
    all_vw: list[np.ndarray] = []
    mesh_node_map: dict[int, int] = {}
    for ni, nd in enumerate(gltf.nodes):
        if nd.mesh is not None:
            mesh_node_map[int(nd.mesh)] = ni
    for mi, m in enumerate(gltf.meshes):
        W_m = world_mats[mesh_node_map[mi]] if mi in mesh_node_map else np.eye(4, dtype=np.float64)
        for pr in m.primitives:
            if pr.attributes.POSITION is not None:
                V = GRC._read_accessor(gltf, blob_ba, pr.attributes.POSITION).astype(np.float64)
                Vw = (V @ W_m[:3, :3].T) + W_m[:3, 3]
                all_vw.append(Vw)

    pts_w = np.vstack(all_vw)
    y_min_raw = float(pts_w[:, 1].min())
    y_max_raw = float(pts_w[:, 1].max())
    raw_h = max(1e-5, y_max_raw - y_min_raw)
    scale_f = (float(target_height_m) / raw_h) if target_height_m is not None else 1.0
    x_ctr = 0.5 * float(pts_w[:, 0].min() + pts_w[:, 0].max())
    z_ctr = 0.5 * float(pts_w[:, 2].min() + pts_w[:, 2].max())

    def _xform_pt(p: np.ndarray) -> np.ndarray:
        out = p.copy()
        out[..., 0] = (out[..., 0] - x_ctr) * scale_f
        out[..., 1] = (out[..., 1] - y_min_raw) * scale_f
        out[..., 2] = (out[..., 2] - z_ctr) * scale_f
        return out

    # 2. Bake canonical meter world coordinates directly into mesh POSITION attributes (& update mandatory min/max!)
    for mi, m in enumerate(gltf.meshes):
        W_m = world_mats[mesh_node_map[mi]] if mi in mesh_node_map else np.eye(4, dtype=np.float64)
        R_m = W_m[:3, :3]
        det_s = max(abs(float(np.linalg.det(R_m))) ** (1.0 / 3.0), 1e-8)
        R_unit = R_m / det_s
        for pr in m.primitives:
            if pr.attributes.POSITION is not None:
                V = GRC._read_accessor(gltf, blob_ba, pr.attributes.POSITION).astype(np.float64)
                Vw = _xform_pt((V @ W_m[:3, :3].T) + W_m[:3, 3]).astype(np.float32)
                p_acc_idx = GRC._overwrite_or_append_accessor(
                    gltf, blob_ba, pr.attributes.POSITION, Vw, pygltflib.FLOAT, pygltflib.VEC3
                )
                gltf.accessors[p_acc_idx].min = [float(v) for v in np.min(Vw, axis=0)]
                gltf.accessors[p_acc_idx].max = [float(v) for v in np.max(Vw, axis=0)]
            if pr.attributes.NORMAL is not None:
                N = GRC._read_accessor(gltf, blob_ba, pr.attributes.NORMAL).astype(np.float64)
                Nw = N @ R_unit.T
                Nw /= np.maximum(np.linalg.norm(Nw, axis=-1, keepdims=True), 1e-12)
                n_acc_idx = GRC._overwrite_or_append_accessor(
                    gltf, blob_ba, pr.attributes.NORMAL, Nw.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC3
                )
                gltf.accessors[n_acc_idx].min = []
                gltf.accessors[n_acc_idx].max = []

    # 3. Compute canonical world matrices for all existing skeleton joints (unit scale, pure rotation + meter translation)
    joint_set = set(orig_jnodes)
    G_world_joints: dict[int, np.ndarray] = {}
    for jn in orig_jnodes:
        Wj = world_mats[jn].copy()
        Rj = Wj[:3, :3]
        # Orthonormalize rotation via Polar/SVD so bone local scale is strictly [1, 1, 1]
        U, _S, Vt = np.linalg.svd(Rj)
        R_orth = U @ Vt
        if float(np.linalg.det(R_orth)) < 0.0:
            U[:, -1] *= -1.0
            R_orth = U @ Vt
        Gj = np.eye(4, dtype=np.float64)
        Gj[:3, :3] = R_orth
        Gj[:3, 3] = _xform_pt(Wj[:3, 3])
        G_world_joints[jn] = Gj

    # 4. Enforce exact identity TRS on all non-joint container / mesh nodes
    for ni, nd in enumerate(gltf.nodes):
        nd.matrix = None
        if ni not in joint_set:
            nd.translation = [0.0, 0.0, 0.0]
            nd.rotation = [0.0, 0.0, 0.0, 1.0]
            nd.scale = [1.0, 1.0, 1.0]

    # 5. Ensure dedicated floor `root` joint_0 at [0, 0, 0] above top skeleton joint (`hips` or `core_0`)
    top_joints = [jn for jn in orig_jnodes if parent_of.get(jn) not in joint_set]
    existing_names = {gltf.nodes[jn].name: jn for jn in orig_jnodes}
    if "root" in existing_names and np.linalg.norm(G_world_joints[existing_names["root"]][:3, 3]) < 1e-4:
        root_nid = existing_names["root"]
    else:
        container_parent = parent_of.get(top_joints[0]) if top_joints else None
        root_node = pygltflib.Node(
            name="root",
            translation=[0.0, 0.0, 0.0],
            rotation=[0.0, 0.0, 0.0, 1.0],
            scale=[1.0, 1.0, 1.0],
            children=list(top_joints),
        )
        gltf.nodes.append(root_node)
        root_nid = len(gltf.nodes) - 1
        G_world_joints[root_nid] = np.eye(4, dtype=np.float64)
        if container_parent is not None:
            cp_ch = [c for c in (gltf.nodes[container_parent].children or []) if c not in top_joints]
            cp_ch.append(root_nid)
            gltf.nodes[container_parent].children = cp_ch
            parent_of[root_nid] = container_parent
        else:
            sc = gltf.scenes[gltf.scene or 0]
            sc.nodes = [c for c in (sc.nodes or []) if c not in top_joints] + [root_nid]
        for tj in top_joints:
            parent_of[tj] = root_nid

        # Prepend root_nid at index 0 of skin.joints? Wait: shifting skin.joints indices would require shifting JOINTS_0!
        # Keep existing skin.joints indices 0..J-1 untouched so JOINTS_0 vertex attributes remain 100% valid,
        # OR append root_nid & socket leaf nodes to skin.joints (or keep root_nid as sk.skeleton + joint)!
        # Appending root_nid and sockets to sk.joints preserves every existing JOINTS_0 index 0..J_orig-1 identically!
        sk.joints.append(root_nid)
        sk.skeleton = root_nid
        joint_set.add(root_nid)

    # 5b. Compile surgical 15-bone 5-finger phalanx hands (either GateGrip closed-form compiler or canonical fallback)
    grasp_cal: dict[str, Any] | None = None
    if compile_closed_form_grasp_hands:
        grasp_res = _compile_closed_form_grasp_rig_in_place(
            gltf, blob_ba, sk, parent_of, G_world_joints, joint_set
        )
        if grasp_res.get("enabled"):
            grasp_cal = grasp_res
            hand_upgrade = {"upgraded_hands": ["l", "r"], "closed_form_grasp": True}
        else:
            hand_upgrade = _compile_anatomical_5finger_hands_canonical(
                gltf, blob_ba, sk, parent_of, G_world_joints, joint_set
            )
    else:
        hand_upgrade = _compile_anatomical_5finger_hands_canonical(
            gltf, blob_ba, sk, parent_of, G_world_joints, joint_set
        )

    # 6. Append unit-scaled leaf weapon sockets (`SOCKET_weapon_r` under `hand_r`, `SOCKET_pommel_l` under `hand_l`)
    if add_weapon_sockets:
        name_to_nid = {gltf.nodes[jn].name: jn for jn in sk.joints}
        for sock_nm, parent_bone_nm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
            if sock_nm not in name_to_nid and parent_bone_nm in name_to_nid:
                p_nid = name_to_nid[parent_bone_nm]
                s_nd = pygltflib.Node(
                    name=sock_nm,
                    translation=[0.0, 0.0, 0.0],
                    rotation=[0.0, 0.0, 0.0, 1.0],
                    scale=[1.0, 1.0, 1.0],
                )
                gltf.nodes.append(s_nd)
                s_nid = len(gltf.nodes) - 1
                gltf.nodes[p_nid].children = list(gltf.nodes[p_nid].children or []) + [s_nid]
                parent_of[s_nid] = p_nid
                # Use world identity rotation on socket bind pose when closed-form grasp is active so Blender pose delta == R_asset!
                if grasp_cal is not None:
                    Gs = np.eye(4, dtype=np.float64)
                    Gs[:3, 3] = G_world_joints[p_nid][:3, 3].copy()
                    G_world_joints[s_nid] = Gs
                else:
                    G_world_joints[s_nid] = G_world_joints[p_nid].copy()
                sk.joints.append(s_nid)
                joint_set.add(s_nid)

    # 7. Decompose node-local TRS (unit scale [1,1,1], XYZW unit quaternion, no node.matrix) for all joints
    all_jnodes = [int(j) for j in sk.joints]
    for jn in all_jnodes:
        p_nid = parent_of.get(jn)
        G_parent = G_world_joints[p_nid] if (p_nid is not None and p_nid in G_world_joints) else np.eye(4, dtype=np.float64)
        L_mat = np.linalg.inv(G_parent) @ G_world_joints[jn]
        t_loc = L_mat[:3, 3]
        q_loc = SFI.rotmat_to_quat_xyzw(L_mat[:3, :3])
        nd = gltf.nodes[jn]
        nd.matrix = None
        nd.translation = [float(t_loc[0]), float(t_loc[1]), float(t_loc[2])]
        nd.rotation = [float(q_loc[0]), float(q_loc[1]), float(q_loc[2]), float(q_loc[3])]
        nd.scale = [1.0, 1.0, 1.0]

    # 8. Recompute exact world bind matrices from decomposed TRS & serialize float64-inverted Fortran 'F' IBMs!
    parent_of2, world_mats2 = GRC._compute_gltf_world_matrices(gltf)
    ibms_f32_col = np.zeros((len(all_jnodes), 16), dtype="<f4")
    max_ibm_err = 0.0
    for ji, jn in enumerate(all_jnodes):
        G_bind = world_mats2[jn].astype(np.float64)
        ibm_f64 = np.linalg.inv(G_bind)
        ibm_f32 = ibm_f64.astype(np.float32)
        err = float(np.max(np.abs((G_bind.astype(np.float32) @ ibm_f32) - np.eye(4, dtype=np.float32))))
        max_ibm_err = max(max_ibm_err, err)
        ibms_f32_col[ji] = ibm_f32.reshape(16, order="F")

    if max_ibm_err > 8.6e-7:
        raise MulticlipBakerError(
            f"rest_bind_ibm_max_err={max_ibm_err:.3e} > 8.6e-7",
            {
                "gate": None,
                "andon": "MulticlipBakerError",
                "clause": "baker_ibm_residual_exceeded",
                "rest_bind_ibm_max_err": float(max_ibm_err),
                "limit": 8.6e-7,
            },
        )
    ibm_acc_idx = GRC._overwrite_or_append_accessor(
        gltf, blob_ba, sk.inverseBindMatrices, ibms_f32_col, pygltflib.FLOAT, pygltflib.MAT4
    )
    sk.inverseBindMatrices = ibm_acc_idx
    gltf.accessors[ibm_acc_idx].min = []
    gltf.accessors[ibm_acc_idx].max = []

    while len(blob_ba) % 4 != 0:
        blob_ba.append(0)
    gltf.buffers[0].byteLength = len(blob_ba)
    gltf.set_binary_blob(bytes(blob_ba))

    if out_canonical_glb_path is not None:
        p_out = Path(out_canonical_glb_path)
        p_out.parent.mkdir(parents=True, exist_ok=True)
        gltf.save_binary(str(p_out))

    meta = {
        "root_node_id": root_nid,
        "joint_node_ids": all_jnodes,
        "joint_names": [gltf.nodes[jn].name for jn in all_jnodes],
        "parent_of": parent_of2,
        "world_bind_matrices": [world_mats2[jn] for jn in all_jnodes],
        "rest_bind_ibm_max_err": max_ibm_err,
        "scale_applied": scale_f,
        "hand_upgrade": hand_upgrade,
        "grasp_calibration": grasp_cal,
    }
    return gltf, meta


def bake_multiclip_glb(
    base_gltf_or_path: pygltflib.GLTF2 | str | Path,
    out_glb_path: str | Path,
    joint_node_indices: Sequence[int],
    clips_dict: Mapping[str, Mapping[str, Any]],
    *,
    strip_meshes_skeleton_only: bool = False,
) -> dict[str, Any]:
    """Bake 60 Hz LINEAR multi-clip glTF 2.0 binary (.glb) via pure-MIT pygltflib (Zero bpy).

    ``clips_dict``: ``{clip_name: {"fps": 60.0, "cyclic": bool, "translations": {j_idx: (F, 3)}, "R_local": (F, J, 4)}}``
    """
    if isinstance(base_gltf_or_path, (str, Path)):
        gltf = pygltflib.GLTF2().load(str(base_gltf_or_path))
    else:
        gltf = copy.deepcopy(base_gltf_or_path)

    gltf.convert_buffers(pygltflib.BufferFormat.BINARYBLOB)

    if strip_meshes_skeleton_only:
        # Build compact skeleton+animations-only .glb (~485 KB for 56 joints x 5 clips)
        sk = gltf.skins[0]
        ibm_mat = GRC._read_accessor(gltf, gltf.binary_blob() or b"", sk.inverseBindMatrices)
        gltf.meshes = []
        gltf.materials = []
        gltf.textures = []
        gltf.images = []
        gltf.samplers = []
        for nd in gltf.nodes:
            nd.mesh = None
        gltf.bufferViews = []
        gltf.accessors = []
        blob = bytearray()
        raw_ibm = np.ascontiguousarray(ibm_mat, dtype="<f4").tobytes()
        blob.extend(raw_ibm)
        gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=len(raw_ibm)))
        gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=0,
                byteOffset=0,
                componentType=pygltflib.FLOAT,
                count=len(joint_node_indices),
                type=pygltflib.MAT4,
            )
        )
        sk.inverseBindMatrices = 0
    else:
        blob = bytearray(gltf.binary_blob() or b"")

    def pad4(buf: bytearray) -> None:
        while len(buf) % 4 != 0:
            buf.append(0)

    def add_f32_accessor(arr: np.ndarray, acc_type: str, with_bounds: bool = False) -> int:
        pad4(blob)
        arr_f32 = np.ascontiguousarray(arr, dtype="<f4")
        byte_offset = len(blob)
        if byte_offset % 4 != 0:
            raise MulticlipBakerError(
                f"accessor byteOffset {byte_offset} is not 4-byte aligned",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_accessor_unaligned",
                    "byte_offset": int(byte_offset),
                },
            )
        raw = arr_f32.tobytes()
        blob.extend(raw)
        bv_idx = len(gltf.bufferViews)
        gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=byte_offset, byteLength=len(raw)))
        acc = pygltflib.Accessor(
            bufferView=bv_idx,
            byteOffset=0,
            componentType=pygltflib.FLOAT,
            count=int(arr_f32.shape[0]),
            type=acc_type,
        )
        if with_bounds:
            if arr_f32.ndim == 1:
                acc.min = [float(np.min(arr_f32))]
                acc.max = [float(np.max(arr_f32))]
            else:
                acc.min = [float(v) for v in np.min(arr_f32, axis=0)]
                acc.max = [float(v) for v in np.max(arr_f32, axis=0)]
        else:
            acc.min = []
            acc.max = []
        acc_idx = len(gltf.accessors)
        gltf.accessors.append(acc)
        return acc_idx

    gltf.animations = []
    clip_summaries: dict[str, dict[str, Any]] = {}

    for clip_name, data in clips_dict.items():
        R_all = np.asarray(data["R_local"], dtype=np.float64)  # (F, J, 4) XYZW
        n_frames, n_j = R_all.shape[:2]
        if n_frames < 2:
            raise MulticlipBakerError(
                f"Clip {clip_name!r} must have >= 2 frames (avoids UE-240046), got {n_frames}",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_clip_too_few_frames",
                    "clip_name": str(clip_name),
                    "n_frames": int(n_frames),
                    "min_frames": 2,
                },
            )
        if n_j != len(joint_node_indices):
            raise MulticlipBakerError(
                f"Clip {clip_name!r} joint count {n_j} != expected {len(joint_node_indices)}",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_joint_count_mismatch",
                    "clip_name": str(clip_name),
                    "actual_joints": int(n_j),
                    "expected_joints": int(len(joint_node_indices)),
                },
            )
        fps = float(data.get("fps", 60.0))
        cyclic = bool(data.get("cyclic", False))

        times = (np.arange(n_frames, dtype=np.float64) / fps).astype(np.float32)
        if not bool(np.all(np.diff(times) > 0.0)):
            raise MulticlipBakerError(
                f"Timestamps in {clip_name!r} must strictly increase",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_timestamps_not_increasing",
                    "clip_name": str(clip_name),
                    "fps": fps,
                    "n_frames": int(n_frames),
                },
            )
        time_acc = add_f32_accessor(times, pygltflib.SCALAR, with_bounds=True)

        samplers: list[pygltflib.AnimationSampler] = []
        channels: list[pygltflib.AnimationChannel] = []

        trans_map: Mapping[int, np.ndarray] = data.get("translations", {})
        for j_local, t_arr in trans_map.items():
            t_np = np.asarray(t_arr, dtype=np.float64).copy()
            if cyclic and not bool(data.get("root_motion_progression", False)):
                t_np[-1] = t_np[0].copy()
            t_acc = add_f32_accessor(t_np, pygltflib.VEC3, with_bounds=False)
            s_idx = len(samplers)
            samplers.append(pygltflib.AnimationSampler(input=time_acc, output=t_acc, interpolation="LINEAR"))
            channels.append(
                pygltflib.AnimationChannel(
                    sampler=s_idx,
                    target=pygltflib.AnimationChannelTarget(node=int(joint_node_indices[int(j_local)]), path="translation"),
                )
            )

        max_norm_drift = 0.0
        min_adj_dot = 1.0
        for j_idx, node_id in enumerate(joint_node_indices):
            q_bind = np.asarray(gltf.nodes[int(node_id)].rotation or [0.0, 0.0, 0.0, 1.0], dtype=np.float64)
            q_clean = enforce_hemisphere_continuity(R_all[:, j_idx, :], q_bind, cyclic=cyclic)
            norms = np.linalg.norm(q_clean.astype(np.float64), axis=-1)
            max_norm_drift = max(max_norm_drift, float(np.max(np.abs(norms - 1.0))))
            adj_dots = np.sum(q_clean[1:] * q_clean[:-1], axis=-1)
            min_adj_dot = min(min_adj_dot, float(np.min(adj_dots)))

            q_acc = add_f32_accessor(q_clean, pygltflib.VEC4, with_bounds=False)
            s_idx = len(samplers)
            samplers.append(pygltflib.AnimationSampler(input=time_acc, output=q_acc, interpolation="LINEAR"))
            channels.append(
                pygltflib.AnimationChannel(
                    sampler=s_idx,
                    target=pygltflib.AnimationChannelTarget(node=int(node_id), path="rotation"),
                )
            )

        if max_norm_drift >= 2e-6:
            raise MulticlipBakerError(
                f"Quaternion float32 norm drift {max_norm_drift} too large in {clip_name}",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_quaternion_norm_drift",
                    "clip_name": str(clip_name),
                    "max_norm_drift": float(max_norm_drift),
                    "limit": 2e-6,
                },
            )
        if min_adj_dot < -1e-6:
            raise MulticlipBakerError(
                f"Antipodal hemisphere flip detected in {clip_name}: min_dot={min_adj_dot}",
                {
                    "gate": None,
                    "andon": "MulticlipBakerError",
                    "clause": "baker_quaternion_hemisphere_flip",
                    "clip_name": str(clip_name),
                    "min_adj_dot": float(min_adj_dot),
                },
            )
        gltf.animations.append(pygltflib.Animation(name=str(clip_name), samplers=samplers, channels=channels))
        clip_summaries[str(clip_name)] = {
            "frames": int(n_frames),
            "fps": fps,
            "duration_s": round(float(times[-1]), 6),
            "channels": len(channels),
            "max_quat_norm_drift": max_norm_drift,
            "min_adjacent_quat_dot": round(min_adj_dot, 6),
        }

    pad4(blob)
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))
    out_p = Path(out_glb_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_p))

    raw_file = out_p.read_bytes()
    magic, ver, total_len = int.from_bytes(raw_file[0:4], "little"), int.from_bytes(raw_file[4:8], "little"), int.from_bytes(raw_file[8:12], "little")
    if not (magic == 0x46546C67 and ver == 2 and total_len == len(raw_file) and (total_len % 4 == 0)):
        raise MulticlipBakerError(
            f"Baked GLB header invalid: magic={magic:#x}, ver={ver}, total_len={total_len}, actual={len(raw_file)}",
            {
                "gate": None,
                "andon": "MulticlipBakerError",
                "clause": "baker_glb_header_invalid",
                "magic": int(magic),
                "version": int(ver),
                "declared_length": int(total_len),
                "actual_length": int(len(raw_file)),
            },
        )

    return {
        "out_glb_path": str(out_p),
        "total_bytes": len(raw_file),
        "aligned_4byte": (len(raw_file) % 4 == 0),
        "clip_count": len(gltf.animations),
        "clips": clip_summaries,
    }


def world_poses_to_local_trs(
    G_world_f_j_4_4: np.ndarray,
    joint_node_ids: Sequence[int],
    parent_of: Mapping[int, int],
) -> tuple[np.ndarray, np.ndarray]:
    """Convert ``(F, J, 4, 4)`` world-space rigid joint matrices into ``(T_local (F, J, 3), R_local_xyzw (F, J, 4))``."""
    F, J = G_world_f_j_4_4.shape[:2]
    nid_to_j = {int(nid): ji for ji, nid in enumerate(joint_node_ids)}
    T_loc = np.zeros((F, J, 3), dtype=np.float64)
    R_loc = np.zeros((F, J, 4), dtype=np.float64)
    R_loc[..., 3] = 1.0

    for ji, nid in enumerate(joint_node_ids):
        Gw = G_world_f_j_4_4[:, ji]  # (F, 4, 4)
        Rw = Gw[:, :3, :3]
        pw = Gw[:, :3, 3]
        p_nid = parent_of.get(int(nid))
        if p_nid is not None and int(p_nid) in nid_to_j:
            pj = nid_to_j[int(p_nid)]
            Gp = G_world_f_j_4_4[:, pj]
            Rp = Gp[:, :3, :3]
            pp = Gp[:, :3, 3]
            Rp_T = np.swapaxes(Rp, -1, -2)
            T_loc[:, ji] = np.einsum("fij,fj->fi", Rp_T, pw - pp)
            R_rel = np.matmul(Rp_T, Rw)
            R_loc[:, ji] = SFI.rotmat_to_quat_xyzw(R_rel)
        else:
            T_loc[:, ji] = pw
            R_loc[:, ji] = SFI.rotmat_to_quat_xyzw(Rw)
    return T_loc, R_loc
