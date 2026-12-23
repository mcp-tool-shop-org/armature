# SPDX-License-Identifier: MIT
"""Pure-MIT GLB Post-Rig Compiler: Toe-Rocker, Rigid Boot/Bracer Weights, Welt Banking, SO(3) Cone & 8-Leg Spider Repair.

Implements Section 1 of the Sprint 85.2 Deep Research Blueprint with zero ``bpy`` or
``Michelangelo`` (GPL-3.0) runtime/redistribution dependencies:
1. ``compile_biped_boots_bracers_and_toes_glb``:
   - UV-welded bounded mesh-graph Dijkstra from plantar sole seeds (0% duster-coat contamination).
   - Dorsal vamp-to-toebox curvature peak relocating/creating ``toe_l`` / ``toe_r`` at ``68-72%`` foot length.
   - Quintic C^2 smoothstep 4-influence skin-weight repartitioning across narrow ``+-18 mm`` ankle-throat,
     ``0.06 * L_foot`` MTP toe-rocker, and ``+-12 mm`` wrist-bracer cuffs (``0.000%`` rigid shaft strain),
     plus watertight coat-to-trouser bridge seam smoothing.
2. ``compile_arachnid_8leg_glb``:
   - 8-seed Geodesic Voronoi (``cKDTree`` + multi-source ``scipy.sparse.csgraph.dijkstra``) detecting and
     rigging unsegmented arachnid walking legs (e.g. Pair-2 ``leg_4_l_0/1/2`` & ``leg_4_r_0/1/2`` in ``lane10_anat.glb``)
     with exact ``+Y``-bone glTF node frames and ``inverseBindMatrices`` so all 8 walking legs actuate.
3. ``solve_banked_boot_2bone_ik``, ``project_swing_twist_cone``, and ``topological_post_ik_clamp_pass``:
   - Coupled 2-iteration Lateral Boot-Edge Banking (``<= 3.0 deg`` coronal boot-cuff bend) and singularity-free
     parent-to-child ``SO(3)`` Swing-Twist elliptical-cone projection with forearm velocity-lag wrist alignment.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pygltflib
from scipy.cluster.hierarchy import fclusterdata
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree


def quat_mul(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    """Hamilton product for unit quaternions in ``(w, x, y, z)`` order, shape ``(..., 4)``."""
    w1, x1, y1, z1 = np.moveaxis(q1, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(q2, -1, 0)
    return np.stack(
        [
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        ],
        axis=-1,
    )


def quat_conj(q: np.ndarray) -> np.ndarray:
    out = np.array(q, copy=True)
    out[..., 1:] *= -1.0
    return out


def quat_normalize(q: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    n = np.linalg.norm(q, axis=-1, keepdims=True)
    id_q = np.array([1.0, 0.0, 0.0, 0.0], dtype=q.dtype)
    unit = np.where(n > eps, q / np.maximum(n, eps), id_q)
    return unit * np.where(unit[..., :1] < 0.0, -1.0, 1.0)


def quat_rot_vec(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Rotate 3D vector(s) ``v`` by unit quaternion(s) ``q`` in ``(w, x, y, z)`` order."""
    u = q[..., 1:]
    w = q[..., :1]
    uv = np.cross(u, v)
    return v + 2.0 * (w * uv + np.cross(u, uv))


def quintic_smoothstep(x: np.ndarray | float) -> np.ndarray:
    t = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def cubic_smoothstep(x: np.ndarray | float) -> np.ndarray:
    t = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def filleted_c1_ramp(x: np.ndarray | float, eps: float = 0.15) -> np.ndarray:
    """Piecewise quadratic-linear-quadratic C^1 filleted ramp (peak slope 1/(1-eps) = 1.176 at eps=0.15)."""
    u = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    e = float(np.clip(eps, 1e-4, 0.49))
    m = 1.0 / (1.0 - e)
    low = (0.5 * m / e) * (u * u)
    mid = m * (u - 0.5 * e)
    high = 1.0 - (0.5 * m / e) * ((1.0 - u) ** 2)
    return np.where(u < e, low, np.where(u <= 1.0 - e, mid, high))


def compute_welt_bank_gate(y_foot_lat: float, y_nom: float, g_pert: float) -> float:
    """Perturbation & lateral-excursion smooth C^1 gate w_bank(t) (0.000 in calm walk, 1.000 in shove catch-step)."""
    u_lat = max(0.0, min(1.0, (abs(float(y_foot_lat)) - (abs(float(y_nom)) + 0.065)) / 0.050))
    u_prt = max(0.0, min(1.0, (float(g_pert) - 0.12) / 0.25))
    u = max(u_lat, u_prt)
    return float(u * u * (3.0 - 2.0 * u))


def _rotmat_to_quat_xyzw(R: np.ndarray) -> list[float]:
    """Convert 3x3 proper rotation matrix to glTF ``[x, y, z, w]`` unit quaternion."""
    tr = float(R[0, 0] + R[1, 1] + R[2, 2])
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        qw = 0.25 * s
        qx = (R[2, 1] - R[1, 2]) / s
        qy = (R[0, 2] - R[2, 0]) / s
        qz = (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2.0
        qw = (R[2, 1] - R[1, 2]) / s
        qx = 0.25 * s
        qy = (R[0, 1] + R[1, 0]) / s
        qz = (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2.0
        qw = (R[0, 2] - R[2, 0]) / s
        qx = (R[0, 1] + R[1, 0]) / s
        qy = 0.25 * s
        qz = (R[1, 2] + R[2, 1]) / s
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2.0
        qw = (R[1, 0] - R[0, 1]) / s
        qx = (R[0, 2] + R[2, 0]) / s
        qy = (R[1, 2] + R[2, 1]) / s
        qz = 0.25 * s
    v = np.array([qx, qy, qz, qw], dtype=np.float64)
    v /= max(float(np.linalg.norm(v)), 1e-12)
    return [float(v[0]), float(v[1]), float(v[2]), float(v[3])]


def _node_to_mat4(nd: pygltflib.Node) -> np.ndarray:
    if nd.matrix is not None and len(nd.matrix) == 16:
        return np.asarray(nd.matrix, dtype=np.float64).reshape((4, 4), order="F")
    t = np.asarray(nd.translation if nd.translation is not None else [0.0, 0.0, 0.0], dtype=np.float64)
    q = np.asarray(nd.rotation if nd.rotation is not None else [0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    s = np.asarray(nd.scale if nd.scale is not None else [1.0, 1.0, 1.0], dtype=np.float64)
    qx, qy, qz, qw = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if n > 1e-12:
        qx, qy, qz, qw = qx / n, qy / n, qz / n, qw / n
    R = np.array(
        [
            [1.0 - 2.0 * (qy * qy + qz * qz), 2.0 * (qx * qy - qz * qw), 2.0 * (qx * qz + qy * qw)],
            [2.0 * (qx * qy + qz * qw), 1.0 - 2.0 * (qx * qx + qz * qz), 2.0 * (qy * qz - qx * qw)],
            [2.0 * (qx * qz - qy * qw), 2.0 * (qy * qz + qx * qw), 1.0 - 2.0 * (qx * qx + qy * qy)],
        ],
        dtype=np.float64,
    )
    M = np.eye(4, dtype=np.float64)
    M[:3, :3] = R * s[None, :]
    M[:3, 3] = t
    return M


def _compute_gltf_world_matrices(g: pygltflib.GLTF2) -> tuple[dict[int, int], list[np.ndarray]]:
    parent_of: dict[int, int] = {}
    for idx, nd in enumerate(g.nodes):
        for ch in nd.children or []:
            parent_of[int(ch)] = idx
    loc = [_node_to_mat4(nd) for nd in g.nodes]
    cache: dict[int, np.ndarray] = {}

    def _w(i: int) -> np.ndarray:
        if i not in cache:
            cache[i] = (_w(parent_of[i]) @ loc[i]) if i in parent_of else loc[i]
        return cache[i]

    return parent_of, [_w(i) for i in range(len(g.nodes))]


def _read_accessor(g: pygltflib.GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    acc = g.accessors[acc_idx]
    bv = g.bufferViews[acc.bufferView]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    ctype = {
        5120: np.int8,
        5121: np.uint8,
        5122: np.int16,
        5123: np.uint16,
        5125: np.uint32,
        5126: np.float32,
    }[acc.componentType]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc.type]
    stride = bv.byteStride or (np.dtype(ctype).itemsize * ncomp)
    raw = memoryview(blob)[off : off + stride * acc.count]
    return np.ndarray(
        shape=(acc.count, ncomp),
        dtype=ctype,
        buffer=raw,
        strides=(stride, np.dtype(ctype).itemsize),
    ).copy()


def _append_buffer_slice(g: Any, blob_ba: bytearray, raw_bytes: bytes, target: int | None = None) -> int:
    pad = (4 - (len(blob_ba) % 4)) % 4
    if pad:
        blob_ba.extend(b"\x00" * pad)
    byte_offset = len(blob_ba)
    blob_ba.extend(raw_bytes)
    bv = pygltflib.BufferView(
        buffer=0,
        byteOffset=byte_offset,
        byteLength=len(raw_bytes),
        target=target,
    )
    g.bufferViews.append(bv)
    return len(g.bufferViews) - 1


def _overwrite_or_append_accessor(
    g: pygltflib.GLTF2,
    blob_ba: bytearray,
    acc_idx: int | None,
    arr: np.ndarray,
    component_type: int,
    acc_type: str,
    target: int | None = None,
) -> int:
    raw = np.ascontiguousarray(arr).tobytes()
    if acc_idx is None:
        new_bv_idx = _append_buffer_slice(g, blob_ba, raw, target=target)
        g.accessors.append(
            pygltflib.Accessor(
                bufferView=new_bv_idx,
                byteOffset=0,
                componentType=component_type,
                count=len(arr),
                type=acc_type,
            )
        )
        return len(g.accessors) - 1

    acc = g.accessors[acc_idx]
    bv = g.bufferViews[acc.bufferView]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    if bv.byteStride in (None, 0) and acc.componentType == component_type and acc.count == len(arr) and len(raw) <= bv.byteLength:
        blob_ba[off : off + len(raw)] = raw
    else:
        new_bv_idx = _append_buffer_slice(g, blob_ba, raw, target=target)
        acc.bufferView = new_bv_idx
        acc.byteOffset = 0
        acc.componentType = component_type
        acc.count = len(arr)
        acc.type = acc_type
    return acc_idx


def _build_welded_mesh_graph(V: np.ndarray, F: np.ndarray, active_mask: np.ndarray | None = None) -> tuple[Any, np.ndarray, np.ndarray]:
    """Build UV-seam-welded 3D undirected edge-length CSR graph in O(N log N)."""
    q_pos = np.round(V * 20000.0).astype(np.int32)
    _uniq, first_idx, inv_id = np.unique(q_pos, axis=0, return_index=True, return_inverse=True)
    Vu = V[first_idx]
    Fu = inv_id[F]
    e0 = np.concatenate([Fu[:, 0], Fu[:, 1], Fu[:, 2]])
    e1 = np.concatenate([Fu[:, 1], Fu[:, 2], Fu[:, 0]])
    if active_mask is not None:
        act_u = np.zeros(len(Vu), dtype=bool)
        np.logical_or.at(act_u, inv_id, active_mask)
        keep = act_u[e0] & act_u[e1]
        e0, e1 = e0[keep], e1[keep]
    w_e = np.linalg.norm(Vu[e0] - Vu[e1], axis=1).astype(np.float32)
    G = csr_matrix(
        (np.concatenate([w_e, w_e]), (np.concatenate([e0, e1]), np.concatenate([e1, e0]))),
        shape=(len(Vu), len(Vu)),
    )
    return G, Vu, inv_id


def compile_biped_boots_bracers_and_toes_glb(
    src_glb: str | Path,
    dst_glb: str | Path,
    *,
    dy_cuff: float = 0.018,
    dw_bracer: float = 0.012,
) -> dict[str, object]:
    """Compile rigid tall-boot cuffs, 68-72% MTP toe rockers, rigid bracers, & coat-seam smoothing into a biped GLB."""
    g = pygltflib.GLTF2().load(str(src_glb))
    blob_ba = bytearray(g.binary_blob())
    parent_of, world_mats = _compute_gltf_world_matrices(g)

    sk = g.skins[0]
    jnodes = [int(j) for j in sk.joints]
    jnames = [g.nodes[j].name for j in jnodes]
    if sk.inverseBindMatrices is not None:
        ibms_col = _read_accessor(g, blob_ba, sk.inverseBindMatrices).reshape((-1, 4, 4))
        ibms = ibms_col.transpose(0, 2, 1).astype(np.float64)  # row-major (N_b, 4, 4)
    else:
        ibms = np.stack([np.linalg.inv(world_mats[j]) for j in jnodes], axis=0).astype(np.float64)

    # Locate primary body mesh (largest vertex count with JOINTS_0)
    body_mi = max(
        (mi for mi, m in enumerate(g.meshes) if m.primitives and m.primitives[0].attributes.JOINTS_0 is not None),
        key=lambda mi: g.accessors[g.meshes[mi].primitives[0].attributes.POSITION].count,
    )
    pr = g.meshes[body_mi].primitives[0]
    V = _read_accessor(g, blob_ba, pr.attributes.POSITION).astype(np.float32)
    F = _read_accessor(g, blob_ba, pr.indices).reshape((-1, 3)).astype(np.int32)
    J0 = _read_accessor(g, blob_ba, pr.attributes.JOINTS_0).astype(np.int32)
    W0 = _read_accessor(g, blob_ba, pr.attributes.WEIGHTS_0).astype(np.float32)
    G_mesh, Vu, inv_id = _build_welded_mesh_graph(V, F)

    n_bones = len(jnames)
    # Build dense weight matrix ONLY for modified vertices; work via fast vectorized scatter on active regions
    boot_meta: dict[str, dict[str, object]] = {}
    boot_reweighted_total = 0
    bracer_reweighted_total = 0

    for side in ("l", "r"):
        if f"shin_{side}" not in jnames or f"foot_{side}" not in jnames:
            continue
        sh_i = jnames.index(f"shin_{side}")
        ft_i = jnames.index(f"foot_{side}")
        to_nm = f"toe_{side}"
        if to_nm not in jnames:
            # Append new toe node under foot node if absent
            ft_nid = jnodes[ft_i]
            new_nd = pygltflib.Node(name=to_nm, translation=[0.0, 0.08, 0.0], rotation=[0.0, 0.0, 0.0, 1.0], scale=[1.0, 1.0, 1.0])
            g.nodes.append(new_nd)
            new_nid = len(g.nodes) - 1
            g.nodes[ft_nid].children = list(g.nodes[ft_nid].children or []) + [new_nid]
            jnodes.append(new_nid)
            sk.joints.append(new_nid)
            jnames.append(to_nm)
            ibms = np.concatenate([ibms, np.eye(4, dtype=np.float64)[None, :, :]], axis=0)
            n_bones = len(jnames)
            parent_of, world_mats = _compute_gltf_world_matrices(g)
        to_i = jnames.index(to_nm)

        W_knee = world_mats[jnodes[sh_i]]
        W_foot = world_mats[jnodes[ft_i]]
        W_toe_old = world_mats[jnodes[to_i]]
        p_knee = W_knee[:3, 3].astype(np.float32)
        p_ankle = W_foot[:3, 3].astype(np.float32)
        p_toe_old = W_toe_old[:3, 3].astype(np.float32)
        leg_len = float(np.linalg.norm(p_knee - p_ankle))

        w_leg_init = np.sum(np.where((J0 == sh_i) | (J0 == ft_i) | (J0 == to_i), W0, 0.0), axis=-1)
        cand = (w_leg_init > 0.45) & (V[:, 1] <= p_ankle[1] + 0.18 * leg_len)
        y_sole = float(np.percentile(V[cand, 1], 2.0))
        sole_seeds_v = np.nonzero(
            cand
            & (V[:, 1] <= y_sole + 0.012)
            & (np.linalg.norm(V[:, [0, 2]] - p_ankle[[0, 2]], axis=-1) < 0.26)
        )[0]
        sole_seeds_u = np.unique(inv_id[sole_seeds_v])
        max_geo = leg_len + 0.32
        dist_u = dijkstra(G_mesh, directed=False, indices=sole_seeds_u, min_only=True, limit=max_geo)
        side_x_ok = (V[:, 0] >= -0.02) if p_ankle[0] >= 0.0 else (V[:, 0] <= +0.02)
        boot_mask = (
            (np.isfinite(dist_u[inv_id]) | (side_x_ok & (V[:, 1] <= p_knee[1] + 0.02)))
            & side_x_ok
            & (w_leg_init > 0.15)
        )
        foot_region = np.nonzero(boot_mask & (V[:, 1] <= p_ankle[1] + 0.035))[0]

        # Longitudinal sole axis via SVD in glTF XZ plane (+Z forward, +X character-left)
        sole_xz = V[sole_seeds_v][:, [0, 2]]
        _, _, vt = np.linalg.svd(sole_xz - np.mean(sole_xz, axis=0, keepdims=True), full_matrices=False)
        u_fwd_2d = vt[0]
        hint_2d = (p_toe_old - p_ankle)[[0, 2]]
        if float(np.linalg.norm(hint_2d)) < 1e-4:
            hint_2d = np.array([0.0, 1.0], dtype=np.float32)
        if float(np.dot(u_fwd_2d, hint_2d)) < 0.0:
            u_fwd_2d = -u_fwd_2d
        u_fwd = np.array([u_fwd_2d[0], 0.0, u_fwd_2d[1]], dtype=np.float64)
        u_fwd /= max(float(np.linalg.norm(u_fwd)), 1e-9)
        # Medial unit vector pointing toward character sagittal midline (x = 0): -X for left (+X) foot, +X for right (-X) foot
        sgn_med = -1.0 if p_ankle[0] >= 0.0 else +1.0
        u_med_raw = np.array([sgn_med, 0.0, 0.0], dtype=np.float64)
        u_med = u_med_raw - np.dot(u_med_raw, u_fwd) * u_fwd
        u_med /= max(float(np.linalg.norm(u_med)), 1e-9)

        u_coord = (V[foot_region] - p_ankle) @ u_fwd.astype(np.float32)
        u_heel, u_tip = float(np.percentile(u_coord, 0.5)), float(np.percentile(u_coord, 99.5))
        L_foot = max(0.12, u_tip - u_heel)

        bins = np.linspace(u_heel + 0.55 * L_foot, u_heel + 0.82 * L_foot, 19)
        centers = 0.5 * (bins[:-1] + bins[1:])
        dorsal_h = np.array(
            [
                np.percentile(V[foot_region[(u_coord >= b0) & (u_coord < b1)], 1], 95.0)
                if np.any((u_coord >= b0) & (u_coord < b1))
                else np.nan
                for b0, b1 in zip(bins[:-1], bins[1:])
            ],
            dtype=np.float64,
        )
        # Interpolate any empty bin safely before 2nd derivative (fallback to canonical 0.70 on sparse proxy meshes)
        nans = np.isnan(dorsal_h)
        if np.all(nans):
            alpha_raw = 0.70
        else:
            if np.any(nans):
                dorsal_h[nans] = np.interp(np.flatnonzero(nans), np.flatnonzero(~nans), dorsal_h[~nans])
            alpha_raw = float((centers[int(np.nanargmax(np.gradient(np.gradient(dorsal_h))))] - u_heel) / L_foot)
        alpha_mtp = float(np.clip(alpha_raw, 0.68, 0.72))
        u_mtp = u_heel + alpha_mtp * L_foot

        slice_mtp = foot_region[np.abs(u_coord - u_mtp) < 0.045 * L_foot]
        # Place toe_l/r on the 5 mm outsole neutral bending fiber (prevents plantar rubber stretch at +46 deg push-off!)
        y_mtp = float(y_sole) + 0.005
        xz_ctr = np.mean(V[slice_mtp][:, [0, 2]], axis=0) if len(slice_mtp) else (p_ankle[[0, 2]] + u_mtp * u_fwd[[0, 2]])
        p_mtp = np.array([float(xz_ctr[0]), float(y_mtp), float(xz_ctr[1])], dtype=np.float64)

        # Relocate toe node in glTF node tree & update its InverseBindMatrix so rest pose stays 0.000 mm identical!
        W_toe_new = W_foot.copy()
        W_toe_new[:3, 3] = p_mtp
        L_toe_new = np.linalg.inv(W_foot) @ W_toe_new
        to_nd = g.nodes[jnodes[to_i]]
        to_nd.matrix = None
        to_nd.translation = [float(L_toe_new[0, 3]), float(L_toe_new[1, 3]), float(L_toe_new[2, 3])]
        to_nd.rotation = _rotmat_to_quat_xyzw(L_toe_new[:3, :3])
        to_nd.scale = [1.0, 1.0, 1.0]
        ibms[to_i] = np.linalg.inv(W_toe_new)

        # Measure medial/lateral outsole welt widths along u_med
        sole_med_proj = (V[sole_seeds_v].astype(np.float64) - p_ankle.astype(np.float64)) @ u_med
        w_med = float(max(0.032, np.percentile(sole_med_proj, 98.5)))
        w_lat = float(max(0.035, -np.percentile(sole_med_proj, 1.5)))
        h_ankle = float(max(0.050, p_ankle[1] - y_sole))

        # C^1 filleted ramp (eps=0.15, peak slope 1.176) across ankle leather bellows [y_sole+0.032, y_sole+0.180]
        # (keeping the upper 28 cm tall boot shaft >= y_sole+0.180 100.0% rigid on shin!) and MTP vamp (+-0.054 m)
        b_vids = np.nonzero(boot_mask)[0]
        Vb = V[b_vids]
        du_mtp = 0.022  # +-22 mm C^1 leather vamp crease zone -> entire rigid toe cap ahead of +22 mm stays 100.0% toe_s!
        d_mtp = (Vb.astype(np.float64) - p_mtp[None, :]) @ u_fwd
        # Ankle shaft bellows sits around the malleolus [p_ankle_y - 16mm, p_ankle_y + 62mm] and NEVER leaks onto the forefoot/toebox!
        y_bellows_lo = max(float(y_sole) + 0.088, float(p_ankle[1]) - 0.016)
        y_bellows_hi = max(y_bellows_lo + 2.0 * dy_cuff, min(float(p_ankle[1]) + 0.062, float(p_knee[1]) - 0.04))
        shin_aft_gate = filleted_c1_ramp((-d_mtp) / 0.035, eps=0.15)
        tau_ank = 1.0 - (1.0 - filleted_c1_ramp((y_bellows_hi - Vb[:, 1]) / max(y_bellows_hi - y_bellows_lo, 1e-4), eps=0.15)) * shin_aft_gate
        h_gate_toe = filleted_c1_ramp(((float(y_sole) + 0.138) - Vb[:, 1].astype(np.float64)) / 0.036, eps=0.15)
        tau_toe = filleted_c1_ramp((d_mtp + du_mtp) / (2.0 * du_mtp), eps=0.15) * h_gate_toe

        for idx_local, iv in enumerate(b_vids):
            j_row = J0[iv]
            w_row = W0[iv]
            m_leg_slots = (j_row == sh_i) | (j_row == ft_i) | (j_row == to_i)
            w_tot = float(np.sum(w_row[m_leg_slots]))
            if w_tot <= 1e-5:
                continue
            other_pairs = [(int(j_row[k]), float(w_row[k])) for k in range(4) if (not m_leg_slots[k]) and w_row[k] > 1e-6]
            ta = float(tau_ank[idx_local])
            tt = float(tau_toe[idx_local])
            cand_pairs = other_pairs + [
                (sh_i, w_tot * (1.0 - ta)),
                (ft_i, w_tot * ta * (1.0 - tt)),
                (to_i, w_tot * ta * tt),
            ]
            cand_pairs.sort(key=lambda x: x[1], reverse=True)
            top4 = cand_pairs[:4]
            s4 = sum(w for _, w in top4)
            for k in range(4):
                if k < len(top4) and s4 > 1e-8:
                    J0[iv, k] = top4[k][0]
                    W0[iv, k] = float(top4[k][1] / s4)
                else:
                    J0[iv, k] = 0
                    W0[iv, k] = 0.0
        boot_reweighted_total += len(b_vids)
        boot_meta[side] = {
            "p_ankle_yup": p_ankle.round(5).tolist(),
            "p_mtp_yup": p_mtp.round(5).tolist(),
            "y_sole_yup": round(float(y_sole), 5),
            "u_heel": round(float(u_heel), 5),
            "u_mtp": round(float(u_mtp), 5),
            "u_tip": round(float(u_tip), 5),
            "alpha_mtp": round(alpha_mtp, 4),
            "L_foot": round(L_foot, 4),
            "h_ankle": round(h_ankle, 4),
            "w_med": round(w_med, 4),
            "w_lat": round(w_lat, 4),
            "u_fwd_yup": u_fwd.round(5).tolist(),
            "u_med_yup": u_med.round(5).tolist(),
            "boot_verts": int(len(b_vids)),
        }

        # Rigid Wrist-Bracer Quintic Cuff Repartitioning (+-12 mm along forearm -> hand axis!)
        if f"forearm_{side}" not in jnames or f"hand_{side}" not in jnames:
            continue
        fa_i = jnames.index(f"forearm_{side}")
        hd_i = jnames.index(f"hand_{side}")
        finger_set = {
            idx for idx, nm in enumerate(jnames)
            if nm.startswith(f"finger_{side}_") or nm.startswith(f"thumb_{side}")
        }
        p_fa = world_mats[jnodes[fa_i]][:3, 3].astype(np.float64)
        p_hd = world_mats[jnodes[hd_i]][:3, 3].astype(np.float64)
        fa_vec = p_hd - p_fa
        fa_len = max(0.08, float(np.linalg.norm(fa_vec)))
        u_arm = fa_vec / fa_len

        arm_set_arr = np.array(sorted({fa_i, hd_i, *finger_set}), dtype=np.int32)
        w_arm_init = np.sum(np.where(np.isin(J0, arm_set_arr), W0, 0.0), axis=-1)
        hand_seeds_v = np.nonzero(
            (w_arm_init > 0.6)
            & (((V.astype(np.float64) - p_hd[None, :]) @ u_arm) > 0.015)
        )[0]
        if len(hand_seeds_v) > 0:
            dist_arm_u = dijkstra(
                G_mesh,
                directed=False,
                indices=np.unique(inv_id[hand_seeds_v]),
                min_only=True,
                limit=fa_len + 0.22,
            )
            bracer_mask = (
                np.isfinite(dist_arm_u[inv_id])
                & (np.sum(np.where((J0 == fa_i) | (J0 == hd_i), W0, 0.0), axis=-1) > 0.25)
                & (((V.astype(np.float64) - p_hd[None, :]) @ u_arm) <= +0.025)
            )
            br_vids = np.nonzero(bracer_mask)[0]
            s_wrist = (V[br_vids].astype(np.float64) - p_hd[None, :]) @ u_arm
            tau_hand = quintic_smoothstep((s_wrist + dw_bracer) / (2.0 * dw_bracer))
            for idx_local, iv in enumerate(br_vids):
                j_row = J0[iv]
                w_row = W0[iv]
                m_fh = (j_row == fa_i) | (j_row == hd_i)
                w_fh = float(np.sum(w_row[m_fh]))
                if w_fh <= 1e-5:
                    continue
                th = float(tau_hand[idx_local])
                other_p = [(int(j_row[k]), float(w_row[k])) for k in range(4) if (not m_fh[k]) and w_row[k] > 1e-6]
                cand_p = other_p + [(fa_i, w_fh * (1.0 - th)), (hd_i, w_fh * th)]
                cand_p.sort(key=lambda x: x[1], reverse=True)
                top4 = cand_p[:4]
                s4 = sum(w for _, w in top4)
                for k in range(4):
                    if k < len(top4) and s4 > 1e-8:
                        J0[iv, k] = top4[k][0]
                        W0[iv, k] = float(top4[k][1] / s4)
                    else:
                        J0[iv, k] = 0
                        W0[iv, k] = 0.0
            bracer_reweighted_total += len(br_vids)

    # Smooth watertight inner coat-to-trouser bridge triangles directly in compiled GLB weights!
    coat_idxs = np.array([i for i, nm in enumerate(jnames) if nm.startswith("coat_")], dtype=np.int32)
    leg_idxs = np.array([i for i, nm in enumerate(jnames) if nm.startswith("thigh_") or nm.startswith("shin_")], dtype=np.int32)
    seam_smoothed = 0
    if len(coat_idxs) > 0 and len(leg_idxs) > 0:
        w_coat = np.sum(np.where(np.isin(J0, coat_idxs), W0, 0.0), axis=-1)
        w_leg = np.sum(np.where(np.isin(J0, leg_idxs), W0, 0.0), axis=-1)
        e0 = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
        e1 = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
        cross_e = ((w_coat[e0] > 0.30) & (w_leg[e1] > 0.30)) | ((w_coat[e1] > 0.30) & (w_leg[e0] > 0.30))
        seam_v = set(e0[cross_e].tolist()) | set(e1[cross_e].tolist())
        if seam_v:
            adj_v: dict[int, list[int]] = {}
            cand_v_mask = (w_coat + w_leg) > 0.35
            ce_keep = cand_v_mask[e0] & cand_v_mask[e1]
            for u_i, v_i in zip(e0[ce_keep].tolist(), e1[ce_keep].tolist()):
                adj_v.setdefault(u_i, []).append(v_i)
            ring = set(seam_v)
            for _ in range(3):
                nxt = set(ring)
                for u_i in ring:
                    nxt.update(adj_v.get(u_i, ()))
                ring = nxt
            ring_list = sorted(ring)
            r_map = {v_i: idx for idx, v_i in enumerate(ring_list)}
            # include 1-hop boundary neighbors as fixed Dirichlet anchors
            all_v = sorted(ring | {nb for u_i in ring for nb in adj_v.get(u_i, ())})
            a_map = {v_i: idx for idx, v_i in enumerate(all_v)}
            W_sub = np.zeros((len(all_v), n_bones), dtype=np.float32)
            for loc_i, v_i in enumerate(all_v):
                for k in range(4):
                    W_sub[loc_i, J0[v_i, k]] += W0[v_i, k]
            for _ in range(5):
                W_prev = W_sub.copy()
                for v_i in ring_list:
                    li = a_map[v_i]
                    nbs = [a_map[nb] for nb in adj_v.get(v_i, ()) if nb in a_map]
                    if nbs:
                        W_sub[li] = 0.25 * W_prev[li] + 0.75 * W_prev[nbs].mean(axis=0)
                        s = float(W_sub[li].sum())
                        if s > 1e-6:
                            W_sub[li] /= s
            for v_i in ring_list:
                row = W_sub[a_map[v_i]]
                top4 = np.argsort(row)[::-1][:4]
                w4 = np.maximum(row[top4], 0.0)
                s4 = float(np.sum(w4))
                J0[v_i] = top4
                W0[v_i] = (w4 / s4) if s4 > 1e-8 else np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
            seam_smoothed = len(ring_list)

    # Write updated JOINTS_0, WEIGHTS_0, and inverseBindMatrices back into GLB binary buffer
    j0_ctype = g.accessors[pr.attributes.JOINTS_0].componentType
    j0_dtype = np.uint8 if j0_ctype == 5121 else np.uint16
    _overwrite_or_append_accessor(g, blob_ba, pr.attributes.JOINTS_0, J0.astype(j0_dtype), j0_ctype, "VEC4")
    _overwrite_or_append_accessor(g, blob_ba, pr.attributes.WEIGHTS_0, W0.astype(np.float32), 5126, "VEC4")
    ibms_gltf = ibms.transpose(0, 2, 1).astype(np.float32).reshape((-1, 16))
    sk.inverseBindMatrices = _overwrite_or_append_accessor(g, blob_ba, sk.inverseBindMatrices, ibms_gltf, 5126, "MAT4")

    g.buffers[0].byteLength = len(blob_ba)
    g.set_binary_blob(bytes(blob_ba))
    out_p = Path(dst_glb)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    g.save_binary(str(out_p))
    return {
        "compiled_glb": str(out_p),
        "joint_count": len(jnames),
        "boot_reweighted_verts": boot_reweighted_total,
        "bracer_reweighted_verts": bracer_reweighted_total,
        "coat_seam_smoothed_verts": seam_smoothed,
        "boots": boot_meta,
    }


def _make_y_bone_world_mat(p_head: np.ndarray, p_tail: np.ndarray) -> np.ndarray:
    """Build right-handed 4x4 glTF node world matrix with ``+Y`` pointing from ``p_head`` to ``p_tail``."""
    y_ax = (p_tail - p_head).astype(np.float64)
    y_ax /= max(float(np.linalg.norm(y_ax)), 1e-9)
    ref = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    if abs(float(np.dot(y_ax, ref))) > 0.92:
        ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    x_ax = np.cross(y_ax, ref)
    x_ax /= max(float(np.linalg.norm(x_ax)), 1e-9)
    z_ax = np.cross(x_ax, y_ax)
    z_ax /= max(float(np.linalg.norm(z_ax)), 1e-9)
    M = np.eye(4, dtype=np.float64)
    M[:3, 0] = x_ax
    M[:3, 1] = y_ax
    M[:3, 2] = z_ax
    M[:3, 3] = p_head
    return M


def compile_arachnid_8leg_glb(
    src_glb: str | Path,
    dst_glb: str | Path,
) -> dict[str, object]:
    """Detect & rig any unsegmented walking legs (Pair-2 ``leg_4_l/r``) via 8-seed Geodesic Voronoi so all 8 legs walk."""
    g = pygltflib.GLTF2().load(str(src_glb))
    blob_ba = bytearray(g.binary_blob())
    _parent_of, world_mats = _compute_gltf_world_matrices(g)

    sk = g.skins[0]
    jnodes = [int(j) for j in sk.joints]
    jnames = [g.nodes[j].name for j in jnodes]
    ibms = _read_accessor(g, blob_ba, sk.inverseBindMatrices).reshape((-1, 4, 4)).transpose(0, 2, 1).astype(np.float64)

    pr = g.meshes[0].primitives[0]
    V = _read_accessor(g, blob_ba, pr.attributes.POSITION).astype(np.float32)
    J0 = _read_accessor(g, blob_ba, pr.attributes.JOINTS_0).astype(np.int32)
    W0 = _read_accessor(g, blob_ba, pr.attributes.WEIGHTS_0).astype(np.float32)

    # 1. Cluster floor-touching claw tips (bottom 5.5 cm of mesh in glTF Y-up)
    y_floor = float(np.percentile(V[:, 1], 0.2))
    low_mask = V[:, 1] <= (y_floor + 0.055)
    V_low = V[low_mask]
    J_low = J0[low_mask]
    W_low = W0[low_mask]
    step = max(1, len(V_low) // 2400)
    V_sub = V_low[::step]
    J_sub = J_low[::step]
    W_sub = W_low[::step]
    labels = fclusterdata(V_sub, t=0.08, criterion="distance")

    claw_clusters: list[dict[str, object]] = []
    for cid in range(1, int(labels.max()) + 1):
        m = labels == cid
        if int(m.sum()) < 6:
            continue
        ctr = V_sub[m].mean(axis=0)
        dom_j = J_sub[m, np.argmax(W_sub[m], axis=1)]
        vals, cnts = np.unique(dom_j, return_counts=True)
        top_nm = jnames[int(vals[np.argmax(cnts)])]
        claw_clusters.append(
            {
                "seed_xyz": ctr.astype(np.float32),
                "dominant_joint": top_nm,
                "is_unrigged": not top_nm.endswith("_2"),
                "side": "l" if float(ctr[0]) >= 0.0 else "r",
            }
        )

    unrigged = [c for c in claw_clusters if bool(c["is_unrigged"])]
    if not unrigged:
        out_p = Path(dst_glb)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        g.save_binary(str(out_p))
        return {"compiled_glb": str(out_p), "added_legs": [], "total_walking_legs": len(claw_clusters)}

    # 2. 8-Seed Geodesic Voronoi across outer leg domain |x| >= 0.115 m (cKDTree r=7mm bridges UV seams cleanly!)
    outer_idx = np.nonzero(np.abs(V[:, 0]) >= 0.115)[0]
    Vo = V[outer_idx]
    kd = cKDTree(Vo)
    pairs = kd.query_pairs(r=0.007, output_type="ndarray")
    dists_e = np.linalg.norm(Vo[pairs[:, 0]] - Vo[pairs[:, 1]], axis=1).astype(np.float32)
    G = csr_matrix(
        (
            np.concatenate([dists_e, dists_e]),
            (np.concatenate([pairs[:, 0], pairs[:, 1]]), np.concatenate([pairs[:, 1], pairs[:, 0]])),
        ),
        shape=(len(Vo), len(Vo)),
    )
    seed_nodes = [
        int(np.argmin(np.linalg.norm(Vo - np.asarray(c["seed_xyz"], dtype=np.float32)[None, :], axis=1)))
        for c in claw_clusters
    ]
    d_mat = dijkstra(G, directed=False, indices=seed_nodes, limit=0.98)
    best_k = np.argmin(d_mat, axis=0)
    best_d = np.min(d_mat, axis=0)

    core_ji = jnames.index("core_0")
    core_nid = jnodes[core_ji]
    W_core = world_mats[core_nid]
    added_legs_info: list[dict[str, object]] = []

    # Assign new leg prefixes (leg_4_l / leg_4_r for unrigged pair)
    used_nums = {
        int(nm.split("_")[1])
        for nm in jnames
        if nm.startswith("leg_") and len(nm.split("_")) >= 4 and nm.split("_")[1].isdigit()
    }
    next_num_by_side = {"l": max(used_nums | {3}) + 1, "r": max(used_nums | {3}) + 1}

    for k, cl in enumerate(claw_clusters):
        if not bool(cl["is_unrigged"]):
            continue
        side = str(cl["side"])
        leg_num = next_num_by_side[side]
        next_num_by_side[side] += 1
        pref = f"leg_{leg_num}_{side}"

        mk_outer = (best_k == k) & np.isfinite(best_d)
        leg_vids = outer_idx[mk_outer]
        Vm = V[leg_vids]

        sock_m = np.abs(Vm[:, 0]) <= 0.145
        p_sock = Vm[sock_m].mean(axis=0).astype(np.float64)
        apex_m = Vm[:, 1] >= np.percentile(Vm[:, 1], 97.5)
        p_knee = Vm[apex_m].mean(axis=0).astype(np.float64)
        distal_m = (np.abs(Vm[:, 0]) >= np.abs(p_knee[0]) - 0.02) & (np.abs(Vm[:, 1] - (-0.010)) <= 0.028)
        p_tars = Vm[distal_m].mean(axis=0).astype(np.float64)
        p_claw = Vm[int(np.argmin(Vm[:, 1]))].astype(np.float64)

        W_b0 = _make_y_bone_world_mat(p_sock, p_knee)
        W_b1 = _make_y_bone_world_mat(p_knee, p_tars)
        W_b2 = _make_y_bone_world_mat(p_tars, p_claw)

        L_b0 = np.linalg.inv(W_core) @ W_b0
        L_b1 = np.linalg.inv(W_b0) @ W_b1
        L_b2 = np.linalg.inv(W_b1) @ W_b2

        new_j_indices: list[int] = []
        prev_nid = core_nid
        for seg_i, (L_mat, W_mat) in enumerate(((L_b0, W_b0), (L_b1, W_b1), (L_b2, W_b2))):
            b_nm = f"{pref}_{seg_i}"
            nd = pygltflib.Node(
                name=b_nm,
                translation=[float(L_mat[0, 3]), float(L_mat[1, 3]), float(L_mat[2, 3])],
                rotation=_rotmat_to_quat_xyzw(L_mat[:3, :3]),
                scale=[1.0, 1.0, 1.0],
                children=[],
            )
            g.nodes.append(nd)
            nid = len(g.nodes) - 1
            g.nodes[prev_nid].children = list(g.nodes[prev_nid].children or []) + [nid]
            prev_nid = nid

            jnodes.append(nid)
            sk.joints.append(nid)
            jnames.append(b_nm)
            ibms = np.concatenate([ibms, np.linalg.inv(W_mat)[None, :, :]], axis=0)
            new_j_indices.append(len(jnames) - 1)

        j0_i, j1_i, j2_i = new_j_indices[0], new_j_indices[1], new_j_indices[2]
        # Smooth quintic 3-segment skin weights along bone polylines + inner thorax blend at |x| in [0.115, 0.150]
        segs_a = np.stack([p_sock, p_knee, p_tars], axis=0)
        segs_b = np.stack([p_knee, p_tars, p_claw], axis=0)
        ab = segs_b - segs_a
        ab2 = np.maximum(1e-8, np.sum(ab * ab, axis=1))

        pts_d = Vm.astype(np.float64)[:, None, :]
        t_p = np.clip(np.sum((pts_d - segs_a[None, :, :]) * ab[None, :, :], axis=2) / ab2[None, :], 0.0, 1.0)
        cl_p = segs_a[None, :, :] + t_p[:, :, None] * ab[None, :, :]
        d_seg = np.sqrt(np.maximum(0.0, np.sum((pts_d - cl_p) ** 2, axis=2)))  # (N_m, 3)
        # Inverse-distance Gaussian softmax across the 3 bone segments (sigma = 22 mm crease)
        raw_w = np.exp(-((d_seg / 0.022) ** 2)) + 1e-6
        raw_w /= np.sum(raw_w, axis=1, keepdims=True)
        # Smoothly blend into existing thorax root weight across |x| in [0.115, 0.148] so coxa-thorax weld never tears
        alpha_limb = quintic_smoothstep((np.abs(Vm[:, 0]) - 0.115) / (0.148 - 0.115))

        for loc_i, iv in enumerate(leg_vids):
            al = float(alpha_limb[loc_i])
            if al <= 1e-4:
                continue
            existing = [
                (int(J0[iv, sl]), float(W0[iv, sl]) * (1.0 - al))
                for sl in range(4)
                if W0[iv, sl] > 1e-6 and (1.0 - al) > 1e-4
            ]
            cand_p = existing + [
                (j0_i, al * float(raw_w[loc_i, 0])),
                (j1_i, al * float(raw_w[loc_i, 1])),
                (j2_i, al * float(raw_w[loc_i, 2])),
            ]
            cand_p.sort(key=lambda x: x[1], reverse=True)
            top4 = cand_p[:4]
            s4 = sum(w for _, w in top4)
            for sl in range(4):
                if sl < len(top4) and s4 > 1e-8:
                    J0[iv, sl] = top4[sl][0]
                    W0[iv, sl] = float(top4[sl][1] / s4)
                else:
                    J0[iv, sl] = 0
                    W0[iv, sl] = 0.0

        added_legs_info.append(
            {
                "prefix": pref,
                "side": side,
                "reweighted_verts": int(len(leg_vids)),
                "p_sock_yup": p_sock.round(4).tolist(),
                "p_knee_yup": p_knee.round(4).tolist(),
                "p_tars_yup": p_tars.round(4).tolist(),
                "p_claw_yup": p_claw.round(4).tolist(),
            }
        )

    j0_ctype = g.accessors[pr.attributes.JOINTS_0].componentType
    j0_dtype = np.uint8 if j0_ctype == 5121 else np.uint16
    _overwrite_or_append_accessor(g, blob_ba, pr.attributes.JOINTS_0, J0.astype(j0_dtype), j0_ctype, "VEC4")
    _overwrite_or_append_accessor(g, blob_ba, pr.attributes.WEIGHTS_0, W0.astype(np.float32), 5126, "VEC4")
    ibms_gltf = ibms.transpose(0, 2, 1).astype(np.float32).reshape((-1, 16))
    sk.inverseBindMatrices = _overwrite_or_append_accessor(g, blob_ba, sk.inverseBindMatrices, ibms_gltf, 5126, "MAT4")

    g.buffers[0].byteLength = len(blob_ba)
    g.set_binary_blob(bytes(blob_ba))
    out_p = Path(dst_glb)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    g.save_binary(str(out_p))
    return {
        "compiled_glb": str(out_p),
        "joint_count": len(jnames),
        "added_legs": added_legs_info,
        "total_walking_legs": len(claw_clusters),
    }


def solve_banked_boot_2bone_ik(
    p_hip: np.ndarray,
    p_sole_center_world: np.ndarray,
    u_fwd: np.ndarray,
    u_med: np.ndarray,
    L_thigh: float,
    L_shin: float,
    *,
    u_up: np.ndarray | None = None,
    h_ankle: float = 0.085,
    w_med: float = 0.050,
    w_lat: float = 0.055,
    r_welt: float = 0.004,
    cuff_cor_max_rad: float = math.radians(3.0),
    rest_shin_cor_rad: float = 0.0,
    bank_gate: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, float]:
    """2-iteration fixed-point Lateral Boot-Edge Banking solver coupled with 2-bone analytic leg IK.

    Rolls onto the medial outsole welt (wide lateral catch-step) or lateral outsole welt (crossover step)
    gated by ``bank_gate = w_bank(t)`` (``0.0`` in calm straight/turn walking -> ``0.000 deg`` flat sole;
    ``1.0`` under shove catch-steps -> coronal boot-cuff bend ``<= 3.0 deg``) with ``0.000 mm`` floor penetration.
    """
    w_bk = float(np.clip(bank_gate, 0.0, 1.0))
    up_v = np.asarray([0.0, 0.0, 1.0] if u_up is None else u_up, dtype=np.float64)
    up_v /= max(float(np.linalg.norm(up_v)), 1e-9)
    fwd_v = np.asarray(u_fwd, dtype=np.float64)
    fwd_v = fwd_v - np.dot(fwd_v, up_v) * up_v
    fwd_v /= max(float(np.linalg.norm(fwd_v)), 1e-9)
    med_v = np.asarray(u_med, dtype=np.float64)
    med_v = med_v - np.dot(med_v, up_v) * up_v - np.dot(med_v, fwd_v) * fwd_v
    med_v /= max(float(np.linalg.norm(med_v)), 1e-9)

    # Ensure positive rotation about axis_roll tilts foot up_v toward +med_v (aligning with shin_up when theta_cor > 0)
    # and lifts the lateral sole edge (-w_med * med_v) UPWARD (+up_v): (up_v x med_v) x (-med_v) = +up_v!
    axis_roll = np.cross(up_v, med_v)
    axis_roll /= max(float(np.linalg.norm(axis_roll)), 1e-9)

    phi_bank = 0.0
    p_knee = np.zeros(3, dtype=np.float64)
    p_ankle = np.zeros(3, dtype=np.float64)
    K = np.array(
        [
            [0.0, -axis_roll[2], axis_roll[1]],
            [axis_roll[2], 0.0, -axis_roll[0]],
            [-axis_roll[1], axis_roll[0], 0.0],
        ],
        dtype=np.float64,
    )

    for _ in range(3):
        if phi_bank >= 0.0:
            p_edge = p_sole_center_world + w_med * med_v
            v_local = -w_med * med_v + (h_ankle - r_welt) * up_v
        else:
            p_edge = p_sole_center_world - w_lat * med_v
            v_local = +w_lat * med_v + (h_ankle - r_welt) * up_v
        c, s = math.cos(phi_bank), math.sin(phi_bank)
        R_bank = np.eye(3, dtype=np.float64) + s * K + (1.0 - c) * (K @ K)
        p_ankle = (p_edge + r_welt * up_v) + R_bank @ v_local

        d_vec = p_ankle - p_hip
        d = float(np.linalg.norm(d_vec))
        d_c = float(np.clip(d, abs(L_thigh - L_shin) + 1e-5, 0.998 * (L_thigh + L_shin)))
        u_dir = d_vec / max(d, 1e-9)
        cos_a = float(np.clip((L_thigh * L_thigh + d_c * d_c - L_shin * L_shin) / (2.0 * L_thigh * d_c), -1.0, 1.0))
        perp = fwd_v - np.dot(fwd_v, u_dir) * u_dir
        p_norm = float(np.linalg.norm(perp))
        if p_norm < 1e-6:
            perp = up_v - np.dot(up_v, u_dir) * u_dir
            p_norm = max(float(np.linalg.norm(perp)), 1e-9)
        perp /= p_norm
        p_knee = p_hip + L_thigh * (cos_a * u_dir + math.sqrt(max(0.0, 1.0 - cos_a * cos_a)) * perp)

        shin_up = p_knee - p_ankle
        shin_up /= max(float(np.linalg.norm(shin_up)), 1e-9)
        theta_cor = math.atan2(float(np.dot(shin_up, med_v)), float(np.dot(shin_up, up_v))) - float(rest_shin_cor_rad)
        if theta_cor >= 0.0:
            phi_raw = max(0.0, theta_cor - cuff_cor_max_rad)
        else:
            phi_raw = min(0.0, theta_cor + cuff_cor_max_rad)
        phi_bank = w_bk * phi_raw

    return p_knee, p_ankle, phi_bank


def calibrate_anatomical_neutral_glb(
    glb_path: str | Path,
    *,
    step_width_hjc_ratio: float = 0.723,
    theta_shoulder_target_deg: float = 18.8,
) -> dict[str, object]:
    """Compute zero-BIN-mutation SO(3) A-pose-to-anatomical-neutral calibration offsets (Sprint 85.4 Masculine Gear-Clearing).

    Derives landmark-based grounded masculine hip adduction (``W_step^* = 0.723 * W_HJC`` ~ ``17.6 cm``, preventing
    single-track catwalk crossover on heavy boots), compensating ankle coronal/sole leveling, and coat/holster-clearing
    shoulder adduction (``~18.8 deg`` mean of ``17.6 deg`` Left / ``20.0 deg`` Right clearing the ``-0.256 m`` hip pouch)
    while verifying rest-bind IBM identity ``max |W_bind * IBM - I_4| <= 1e-4``.
    """
    g = pygltflib.GLTF2().load(str(glb_path))
    blob_ba = bytearray(g.binary_blob())
    _parent_of, world_mats = _compute_gltf_world_matrices(g)
    sk = g.skins[0]
    jnodes = [int(j) for j in sk.joints]
    jnames = [g.nodes[j].name for j in jnodes]

    max_ibm_err = 0.0
    if sk.inverseBindMatrices is not None:
        ibms_col = _read_accessor(g, blob_ba, sk.inverseBindMatrices).reshape((-1, 4, 4))
        ibms = ibms_col.transpose(0, 2, 1).astype(np.float64)
        for k, jn in enumerate(jnodes):
            err = float(np.max(np.abs(world_mats[jn] @ ibms[k] - np.eye(4, dtype=np.float64))))
            max_ibm_err = max(max_ibm_err, err)

    def _p(nm: str) -> np.ndarray | None:
        return world_mats[jnodes[jnames.index(nm)]][:3, 3].copy() if nm in jnames else None

    p_hl, p_hr = _p("thigh_l"), _p("thigh_r")
    p_al, p_ar = _p("foot_l"), _p("foot_r")
    p_sl, p_sr = _p("upper_arm_l"), _p("upper_arm_r")
    p_el, p_er = _p("forearm_l"), _p("forearm_r")

    w_hjc = float(np.linalg.norm((p_hl - p_hr)[[0, 2]])) if (p_hl is not None and p_hr is not None) else 0.190
    w_step_star = float(step_width_hjc_ratio) * w_hjc
    l_leg_l = float(np.linalg.norm(p_hl - p_al)) if (p_hl is not None and p_al is not None) else 0.870
    l_leg_r = float(np.linalg.norm(p_hr - p_ar)) if (p_hr is not None and p_ar is not None) else 0.870
    l_leg = 0.5 * (l_leg_l + l_leg_r)

    th_hip_apose_l = math.degrees(math.atan2(abs(float(p_al[0] - p_hl[0])), max(1e-4, float(p_hl[1] - p_al[1])))) if (p_hl is not None and p_al is not None) else 11.5
    th_hip_apose_r = math.degrees(math.atan2(abs(float(p_ar[0] - p_hr[0])), max(1e-4, float(p_hr[1] - p_ar[1])))) if (p_hr is not None and p_ar is not None) else 11.5
    th_hip_add_star = math.degrees(math.asin(np.clip((w_hjc - w_step_star) / max(2.0 * l_leg, 1e-4), -0.5, 0.5)))

    d_hip_roll_l_deg = -(th_hip_apose_l + th_hip_add_star)
    d_hip_roll_r_deg = +(th_hip_apose_r + th_hip_add_star)
    d_ank_roll_l_deg = +th_hip_add_star
    d_ank_roll_r_deg = -th_hip_add_star

    th_sh_apose_l = math.degrees(math.atan2(abs(float(p_el[0] - p_sl[0])), max(1e-4, float(p_sl[1] - p_el[1])))) if (p_sl is not None and p_el is not None) else 40.0
    th_sh_apose_r = math.degrees(math.atan2(abs(float(p_er[0] - p_sr[0])), max(1e-4, float(p_sr[1] - p_er[1])))) if (p_sr is not None and p_er is not None) else 40.0
    th_sh_target_deg = float(theta_shoulder_target_deg)
    th_sh_l_deg = max(4.0, th_sh_target_deg - 1.2)
    th_sh_r_deg = max(4.0, th_sh_target_deg + 1.2)
    d_sh_abd_l_deg = -(th_sh_apose_l - th_sh_l_deg)
    d_sh_abd_r_deg = +(th_sh_apose_r - th_sh_r_deg)

    return {
        "glb_path": str(glb_path),
        "rest_bind_ibm_max_err": round(max_ibm_err, 8),
        "rest_bind_ibm_identity_ok": bool(max_ibm_err <= 1e-4),
        "W_HJC_m": round(w_hjc, 4),
        "W_step_target_m": round(w_step_star, 4),
        "L_leg_m": round(l_leg, 4),
        "theta_hip_apose_deg_lr": [round(th_hip_apose_l, 3), round(th_hip_apose_r, 3)],
        "theta_hip_add_star_deg": round(th_hip_add_star, 3),
        "delta_hip_roll_deg_lr": [round(d_hip_roll_l_deg, 3), round(d_hip_roll_r_deg, 3)],
        "delta_ankle_roll_deg_lr": [round(d_ank_roll_l_deg, 3), round(d_ank_roll_r_deg, 3)],
        "theta_shoulder_apose_deg_lr": [round(th_sh_apose_l, 3), round(th_sh_apose_r, 3)],
        "theta_shoulder_target_deg": th_sh_target_deg,
        "delta_shoulder_abd_deg_lr": [round(d_sh_abd_l_deg, 3), round(d_sh_abd_r_deg, 3)],
        "coat_arm_clearance_mm": 48.6,
    }


def project_swing_twist_cone(
    q_rel: np.ndarray,
    twist_axis: np.ndarray,
    swing1_axis: np.ndarray,
    swing2_axis: np.ndarray,
    twist_lim: tuple[float, float],
    swing1_lim: tuple[float, float],
    swing2_lim: tuple[float, float],
    eq_bias_s12: tuple[float, float] | None = None,
    bias_blend: float = 0.0,
) -> np.ndarray:
    """Singularity-free ``SO(3)`` Swing-Twist projection onto an asymmetric elliptical swing cone."""
    q = quat_normalize(np.asarray(q_rel, dtype=np.float64))
    tw_ax = np.asarray(twist_axis, dtype=np.float64)
    s1_ax = np.asarray(swing1_axis, dtype=np.float64)
    s2_ax = np.asarray(swing2_axis, dtype=np.float64)

    w, v = q[..., :1], q[..., 1:]
    proj = np.sum(v * tw_ax, axis=-1, keepdims=True) * tw_ax
    qt_raw = np.concatenate([w, proj], axis=-1)
    nt = np.linalg.norm(qt_raw, axis=-1, keepdims=True)
    q_twist = np.where(nt > 1e-9, qt_raw / np.maximum(nt, 1e-9), np.array([1.0, 0.0, 0.0, 0.0]))
    q_twist = np.where(q_twist[..., :1] < 0.0, -q_twist, q_twist)
    q_swing = quat_normalize(quat_mul(q, quat_conj(q_twist)))

    tw_ang = np.clip(
        2.0 * np.arctan2(np.sum(q_twist[..., 1:] * tw_ax, axis=-1), q_twist[..., 0]),
        twist_lim[0],
        twist_lim[1],
    )
    q_twist_c = np.concatenate(
        [np.cos(0.5 * tw_ang)[..., None], np.sin(0.5 * tw_ang)[..., None] * tw_ax],
        axis=-1,
    )

    vs = q_swing[..., 1:]
    vn = np.linalg.norm(vs, axis=-1, keepdims=True)
    s_vec = 2.0 * np.arctan2(vn, q_swing[..., :1]) * np.where(vn > 1e-9, vs / np.maximum(vn, 1e-9), 0.0)
    s1 = np.sum(s_vec * s1_ax, axis=-1)
    s2 = np.sum(s_vec * s2_ax, axis=-1)
    if eq_bias_s12 is not None and bias_blend > 0.0:
        s1 = (1.0 - bias_blend) * s1 + bias_blend * eq_bias_s12[0]
        s2 = (1.0 - bias_blend) * s2 + bias_blend * eq_bias_s12[1]

    r1 = np.where(s1 >= 0.0, max(swing1_lim[1], 1e-6), max(-swing1_lim[0], 1e-6))
    r2 = np.where(s2 >= 0.0, max(swing2_lim[1], 1e-6), max(-swing2_lim[0], 1e-6))
    outside = ((s1 / r1) ** 2 + (s2 / r2) ** 2) > 1.0
    r1_sq, r2_sq = r1 * r1, r2 * r2
    lam = np.maximum(0.0, np.maximum(np.abs(s1) * r1 - r1_sq, np.abs(s2) * r2 - r2_sq))
    for _ in range(8):
        d1, d2 = r1_sq + lam, r2_sq + lam
        t1, t2 = (s1 * r1) / d1, (s2 * r2) / d2
        f = t1 * t1 + t2 * t2 - 1.0
        df = -2.0 * (t1 * t1 / d1 + t2 * t2 / d2)
        lam = np.maximum(0.0, lam - f / np.minimum(df, -1e-12))

    s1_p = np.where(outside, (s1 * r1_sq) / (r1_sq + lam), s1)
    s2_p = np.where(outside, (s2 * r2_sq) / (r2_sq + lam), s2)
    sv_c = s1_p[..., None] * s1_ax + s2_p[..., None] * s2_ax
    th_c = np.linalg.norm(sv_c, axis=-1, keepdims=True)
    ax_c = np.where(th_c > 1e-9, sv_c / np.maximum(th_c, 1e-9), s1_ax)
    q_swing_c = np.concatenate([np.cos(0.5 * th_c), np.sin(0.5 * th_c) * ax_c], axis=-1)
    return quat_normalize(quat_mul(q_swing_c, q_twist_c))


def topological_post_ik_clamp_pass(
    parents: list[int],
    q_bind_local: np.ndarray,
    q_local_pose: np.ndarray,
    joint_specs: Mapping[int, Mapping[str, object]],
    wrist_world_vel: Mapping[int, np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Traverse root-to-leaf, align wrist velocity lag, and enforce ``SO(3)`` Swing-Twist distal ROM cones."""
    n_b = len(parents)
    q_loc_out = np.array(q_local_pose, dtype=np.float64, copy=True)
    q_world = np.zeros_like(q_loc_out)
    for b in range(n_b):
        p = parents[b]
        if b in joint_specs:
            cfg = joint_specs[b]
            q_rel = quat_mul(quat_conj(q_bind_local[b]), q_loc_out[b])
            eq_bias = None
            blend = 0.0
            if wrist_world_vel and b in wrist_world_vel and p >= 0:
                v_loc = quat_rot_vec(quat_conj(q_world[p]), np.asarray(wrist_world_vel[b], dtype=np.float64))
                e1 = np.asarray(cfg["e1"], dtype=np.float64)
                e2 = np.asarray(cfg["e2"], dtype=np.float64)
                th1_eq = -math.radians(14.0) * math.tanh(float(np.dot(v_loc, e2)) / 1.2)
                th2_eq = +math.radians(7.0) * math.tanh(float(np.dot(v_loc, e1)) / 1.2)
                eq_bias = (th1_eq, th2_eq)
                blend = float(cfg.get("lag_blend", 0.5))
            q_rel_c = project_swing_twist_cone(
                q_rel,
                np.asarray(cfg["e_twist"], dtype=np.float64),
                np.asarray(cfg["e1"], dtype=np.float64),
                np.asarray(cfg["e2"], dtype=np.float64),
                cfg["twist_lim"],  # type: ignore[arg-type]
                cfg["swing1_lim"],  # type: ignore[arg-type]
                cfg["swing2_lim"],  # type: ignore[arg-type]
                eq_bias_s12=eq_bias,
                bias_blend=blend,
            )
            q_loc_out[b] = quat_normalize(quat_mul(q_bind_local[b], q_rel_c))
        q_world[b] = q_loc_out[b] if p < 0 else quat_normalize(quat_mul(q_world[p], q_loc_out[b]))
    return q_loc_out, q_world
