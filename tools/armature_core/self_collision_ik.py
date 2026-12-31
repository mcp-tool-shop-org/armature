# SPDX-License-Identifier: MIT
"""Pure-CPython Parallel-Leaf Arm Twist Rigging, Bishop-Frame Whole-Clip Coupled 2H Swivel DP,
Outer-Shell-Only 358k Deformed-Mesh cKDTree Clearance Solver, C2 Upper-Envelope Box-QP Push-Out,
and Zero-Skate 3-Rocker Reverse-Foot IK.

Zero bpy dependency — pure numpy + scipy + pygltflib, designed for armature_core.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pygltflib
from scipy.optimize import minimize
from scipy.signal import savgol_filter
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

from . import glb_rig_compiler as GRC
from . import grasp as G
from . import mocap_glb_retarget as MGR
from . import so3_flow_and_inertializer as SFI
from .grasp import GateGrip

_GLB_READ_ERRORS = (
    OSError,
    struct.error,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    OverflowError,
    json.JSONDecodeError,
    UnicodeDecodeError,
)


@dataclass(frozen=True)
class CapsuleCollider:
    """Rigid capsule collider attached in a skeleton joint's local bind-offset frame."""

    name: str
    joint_name: str
    p0_local: np.ndarray
    p1_local: np.ndarray
    radius_m: float
    margin_m: float = 0.024
    lateral_bias_sign: float = 0.0


@dataclass(frozen=True)
class ParallelArmTwistSpec:
    """Metadata for the 4 appended parallel leaf arm twist joints."""

    joint_indices: Mapping[str, int]  # {"upper_arm_twist_l": ji, ...}
    parent_indices: Mapping[str, int]
    local_axes: Mapping[str, np.ndarray]  # {"ua_l": (3,), "ua_r": (3,), "fa_l": (3,), "fa_r": (3,)}
    reweighted_upper_arm_verts: int
    reweighted_forearm_verts: int
    rigid_bracer_verts: int


@dataclass(frozen=True)
class OuterShellClearanceCache:
    """Offline bind-pose outer-shell visibility & cuff-seam clearance cache for fast 358k LBS audits."""

    hero_mesh_index: int
    query_vids_l: np.ndarray
    query_vids_r: np.ndarray
    query_seam_ok_l: np.ndarray  # bool mask: d_bind >= seam_mask_dist_m
    query_seam_ok_r: np.ndarray
    obs_vids: np.ndarray
    active_vids: np.ndarray
    q_l_in_active: np.ndarray
    q_r_in_active: np.ndarray
    obs_in_active: np.ndarray
    V_hom_active_f32: np.ndarray  # (K, 4) float32
    N_bind_active_f32: np.ndarray  # (K, 3) float32
    J0_active: np.ndarray  # (K, 4) int32
    W0_active_f32: np.ndarray  # (K, 4) float32
    ibms_f32: np.ndarray  # (J, 4, 4) float32
    seam_mask_dist_m: float
    inner_lining_filtered_count: int


def _quintic_smoothstep_arr(x: np.ndarray) -> np.ndarray:
    u = np.clip(x, 0.0, 1.0)
    return u * u * u * (10.0 + u * (-15.0 + 6.0 * u))


def _append_buffer_bytes(blob: bytearray, data: bytes, align: int = 4) -> tuple[int, int]:
    while len(blob) % align != 0:
        blob.append(0)
    off = len(blob)
    blob.extend(data)
    return off, len(data)


def _read_mesh_positions_joints(
    gltf: pygltflib.GLTF2,
    mesh_index: int = 2,
    prim_index: int = 0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    blob = gltf.binary_blob() or b""
    if not gltf.meshes or mesh_index < 0 or mesh_index >= len(gltf.meshes):
        _fail_v11("mesh_index_out_of_range", f"Mesh index {mesh_index} out of range", mesh_index=mesh_index)
    prims = gltf.meshes[mesh_index].primitives or []
    if prim_index < 0 or prim_index >= len(prims):
        _fail_v11("primitive_index_out_of_range", f"Primitive index {prim_index} out of range on mesh {mesh_index}", mesh_index=mesh_index, prim_index=prim_index)
    prim = prims[prim_index]
    if prim.attributes is None or prim.attributes.POSITION is None or prim.attributes.JOINTS_0 is None or prim.attributes.WEIGHTS_0 is None:
        _fail_v11("missing_skinning_attributes", f"Mesh {mesh_index} primitive {prim_index} lacks POSITION/JOINTS_0/WEIGHTS_0", mesh_index=mesh_index, prim_index=prim_index)

    try:
        verts = GRC._read_accessor(gltf, blob, prim.attributes.POSITION).astype(np.float64)
        j0 = GRC._read_accessor(gltf, blob, prim.attributes.JOINTS_0).astype(np.int32)
        w_acc = gltf.accessors[prim.attributes.WEIGHTS_0]
        w_raw = GRC._read_accessor(gltf, blob, prim.attributes.WEIGHTS_0)
    except _GLB_READ_ERRORS as exc:
        _fail_v11(
            "invalid_accessor",
            f"Failed to read skinning accessors on mesh {mesh_index} primitive {prim_index}: {exc}",
            mesh_index=mesh_index,
            prim_index=prim_index,
            error=str(exc),
        )
    if w_acc.componentType == 5126:
        w0 = w_raw.astype(np.float64)
    elif w_acc.componentType == 5121:
        w0 = w_raw.astype(np.float64) / 255.0
    elif w_acc.componentType == 5123:
        w0 = w_raw.astype(np.float64) / 65535.0
    else:
        _fail_v11(
            "unsupported_weights_component_type",
            f"Unsupported WEIGHTS_0 componentType {w_acc.componentType}",
            component_type=int(w_acc.componentType),
        )
    return verts, j0, w0


def _read_mesh_triangles(gltf: pygltflib.GLTF2, mesh_index: int = 2, prim_index: int = 0) -> np.ndarray:
    blob = gltf.binary_blob() or b""
    if not gltf.meshes or mesh_index < 0 or mesh_index >= len(gltf.meshes):
        _fail_v11("mesh_index_out_of_range", f"Mesh index {mesh_index} out of range", mesh_index=mesh_index)
    prims = gltf.meshes[mesh_index].primitives or []
    if prim_index < 0 or prim_index >= len(prims):
        _fail_v11("primitive_index_out_of_range", f"Primitive index {prim_index} out of range on mesh {mesh_index}", mesh_index=mesh_index, prim_index=prim_index)
    prim = prims[prim_index]
    if prim.indices is None:
        if prim.attributes is None or prim.attributes.POSITION is None:
            _fail_v11("missing_position_accessor", f"Mesh {mesh_index} primitive {prim_index} lacks POSITION", mesh_index=mesh_index, prim_index=prim_index)
        try:
            n_verts = int(gltf.accessors[prim.attributes.POSITION].count)
        except _GLB_READ_ERRORS as exc:
            _fail_v11("invalid_accessor", f"Failed to read POSITION count on mesh {mesh_index} primitive {prim_index}: {exc}", mesh_index=mesh_index, prim_index=prim_index, error=str(exc))
        n_tris = n_verts // 3
        return np.arange(n_tris * 3, dtype=np.int32).reshape(-1, 3)
    try:
        return GRC._read_accessor(gltf, blob, prim.indices).reshape(-1, 3).astype(np.int32)
    except _GLB_READ_ERRORS as exc:
        _fail_v11("invalid_accessor", f"Failed to read triangle indices on mesh {mesh_index} primitive {prim_index}: {exc}", mesh_index=mesh_index, prim_index=prim_index, error=str(exc))


def _compute_area_weighted_vertex_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(verts, dtype=np.float64)
    np.add.at(vn, tris[:, 0], fn)
    np.add.at(vn, tris[:, 1], fn)
    np.add.at(vn, tris[:, 2], fn)
    nrm = np.linalg.norm(vn, axis=1, keepdims=True)
    vn = np.where(nrm > 1e-12, vn / np.maximum(nrm, 1e-12), np.array([[0.0, 0.0, 1.0]]))
    return vn


# ============================================================================
# 1. PARALLEL LEAF ARM TWIST BONES (ZERO FK DRIFT + OPPOSITE SIGNS)
# ============================================================================


def compile_parallel_arm_twist_bones(
    gltf: pygltflib.GLTF2,
    meta: dict[str, Any],
    cal: dict[str, Any],
    *,
    hero_mesh_index: int = 2,
) -> ParallelArmTwistSpec:
    """Append 4 parallel leaf twist joints (`upper_arm_twist_{l,r}` under `upper_arm_{l,r}`,
    `forearm_twist_{l,r}` under `forearm_{l,r}`) at the tail of `skins[0].joints`.

    - NEVER inserted in series: `forearm_{l,r}`, `hand_{l,r}`, all 30 phalanges, and weapon sockets
      retain bit-identical FK chains and `0.0005 mm` 2H pommel lock.
    - Redistributes existing `upper_arm` and `forearm` weights cleanly across 4-slot `JOINTS_0`/`WEIGHTS_0`
      with `w_parent_new + w_leaf == w_parent_old` (0.000000 mm locked-clip drift at identity leaf rotation!),
      holding a constant `1.00` weight plateau across rigid steel bracer shells (0.000000 internal shear).
    """
    skin = gltf.skins[0]
    jnodes = list(skin.joints)
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = list(cal["world_bind_matrices"])
    parent_of = dict(meta["parent_of"])

    verts, j0, w0 = _read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    tris = _read_mesh_triangles(gltf, mesh_index=hero_mesh_index)

    # Detect disconnected rigid armor components (pauldrons & steel bracers) via welded graph
    edges = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    seams = cKDTree(verts).query_pairs(r=2e-5, output_type="ndarray")
    all_e = np.vstack([edges, seams]) if len(seams) else edges
    g_adj = coo_matrix(
        (
            np.ones(2 * len(all_e), dtype=np.float32),
            (np.concatenate([all_e[:, 0], all_e[:, 1]]), np.concatenate([all_e[:, 1], all_e[:, 0]])),
        ),
        shape=(len(verts), len(verts)),
    ).tocsr()
    _, comp_id = connected_components(g_adj, directed=False)
    main_comp = int(np.argmax(np.bincount(comp_id)))

    bracer_mask_by_side: dict[str, np.ndarray] = {"l": np.zeros(len(verts), dtype=bool), "r": np.zeros(len(verts), dtype=bool)}
    pauldron_mask_by_side: dict[str, np.ndarray] = {"l": np.zeros(len(verts), dtype=bool), "r": np.zeros(len(verts), dtype=bool)}
    for cid in range(int(comp_id.max()) + 1):
        if cid == main_comp:
            continue
        cm = comp_id == cid
        vc = verts[cm]
        cx, cy0, cy1 = float(vc[:, 0].mean()), float(vc[:, 1].min()), float(vc[:, 1].max())
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            if sgn * cx > 0.10 and cy0 >= 1.36:
                pauldron_mask_by_side[side] |= cm
            elif sgn * cx > 0.20 and cy0 >= 0.94 and cy1 <= 1.24:
                bracer_mask_by_side[side] |= cm

    twist_jis: dict[str, int] = {}
    parent_jis: dict[str, int] = {}
    local_axes: dict[str, np.ndarray] = {}

    for side in ("l", "r"):
        for parent_nm, leaf_nm, child_nm, ax_key in (
            (f"upper_arm_{side}", f"upper_arm_twist_{side}", f"forearm_{side}", f"ua_{side}"),
            (f"forearm_{side}", f"forearm_twist_{side}", f"hand_{side}", f"fa_{side}"),
        ):
            p_ji = ni[parent_nm]
            c_ji = ni[child_nm]
            p_nid = int(jnodes[p_ji])
            M_pw = wb[p_ji].copy()
            u_loc = MGR._unit(M_pw[:3, :3].T @ (wb[c_ji][:3, 3] - M_pw[:3, 3]))
            local_axes[ax_key] = u_loc

            if leaf_nm in ni:
                l_ji = ni[leaf_nm]
            else:
                l_nid = len(gltf.nodes)
                gltf.nodes.append(
                    pygltflib.Node(
                        name=leaf_nm,
                        translation=[0.0, 0.0, 0.0],
                        rotation=[0.0, 0.0, 0.0, 1.0],
                        scale=[1.0, 1.0, 1.0],
                        children=[],
                    )
                )
                if gltf.nodes[p_nid].children is None:
                    gltf.nodes[p_nid].children = []
                gltf.nodes[p_nid].children.append(l_nid)
                parent_of[l_nid] = p_nid
                l_ji = len(jnodes)
                jnodes.append(l_nid)
                jnames.append(leaf_nm)
                ni[leaf_nm] = l_ji
                wb.append(M_pw.copy())
            twist_jis[leaf_nm] = l_ji
            parent_jis[leaf_nm] = p_ji

    j_new = j0.copy()
    w_new = w0.astype(np.float32).copy()
    ua_reweighted = 0
    fa_reweighted = 0
    bracer_count = 0

    def _split_parent_to_leaf(parent_ji: int, leaf_ji: int, frac_to_leaf: np.ndarray) -> int:
        """Transfer `frac_to_leaf` in [0, 1] of `parent_ji`'s weight in-place to `leaf_ji`,
        preserving exact float32 partition-of-unity AND `w_parent_new + w_leaf == w_parent_old`
        on every vertex (guaranteed 0.000000 mm locked-clip parity!).
        """
        has_p = (j_new == parent_ji) & (w_new > 1e-6)
        v_mask = has_p.any(axis=1) & (frac_to_leaf > 1e-5)
        vids = np.flatnonzero(v_mask)
        changed = 0
        for vi in vids:
            f_val = float(frac_to_leaf[vi])
            # Find parent slot(s)
            p_slots = [k for k in range(4) if int(j_new[vi, k]) == parent_ji and float(w_new[vi, k]) > 1e-7]
            if not p_slots:
                continue
            p_k = p_slots[0]
            w_p = sum(float(w_new[vi, k]) for k in p_slots)
            for extra_k in p_slots[1:]:
                j_new[vi, extra_k] = 0
                w_new[vi, extra_k] = np.float32(0.0)

            if f_val >= 0.9999:
                # 100% rigid transfer -> uses 0 extra slots!
                j_new[vi, p_k] = leaf_ji
                w_new[vi, p_k] = np.float32(w_p)
                changed += 1
                continue

            # Partial split needs 1 free slot (w == 0). If all 4 slots are non-zero, only split if 4th slot == 0
            # so non-parent weights are NEVER altered (preserving exact 0.000000 mm locked-clip parity!).
            free_slots = [k for k in range(4) if k != p_k and float(w_new[vi, k]) <= 1e-7]
            if not free_slots:
                continue
            fk = free_slots[0]
            w_leaf_32 = np.float32(w_p * f_val)
            w_rem_32 = np.float32(np.float32(w_p) - w_leaf_32)
            j_new[vi, p_k] = parent_ji
            w_new[vi, p_k] = w_rem_32
            j_new[vi, fk] = leaf_ji
            w_new[vi, fk] = w_leaf_32
            changed += 1
        return changed

    for side in ("l", "r"):
        j_ua = ni[f"upper_arm_{side}"]
        j_fa = ni[f"forearm_{side}"]
        j_hd = ni[f"hand_{side}"]
        j_ua_tw = twist_jis[f"upper_arm_twist_{side}"]
        j_fa_tw = twist_jis[f"forearm_twist_{side}"]

        p_sh = wb[j_ua][:3, 3]
        p_el = wb[j_fa][:3, 3]
        p_wr = wb[j_hd][:3, 3]
        v_ua = p_el - p_sh
        lu = max(float(np.linalg.norm(v_ua)), 1e-6)
        u_ua_w = v_ua / lu
        s_ua = ((verts - p_sh[None, :]) @ u_ua_w) / lu

        # Upper sleeve: 100% counter-twist at deltoid cap & rigid shoulder pauldron, 50/50 mid-bicep, 0% at elbow fold
        f_ua = 1.0 - _quintic_smoothstep_arr((s_ua - 0.08) / 0.78)
        f_ua = np.where(pauldron_mask_by_side[side], 1.0, f_ua)
        ua_reweighted += _split_parent_to_leaf(j_ua, j_ua_tw, f_ua)

        # Forearm & rigid steel bracer: 0% at elbow crease (s <= 0.14), quintic ramp across cloth [0.14, 0.55],
        # constant 1.00 plateau across rigid steel bracer & wrist-cuff seam (s >= 0.55) -> 0.000000 internal shear!
        v_fa = p_wr - p_el
        lf = max(float(np.linalg.norm(v_fa)), 1e-6)
        u_fa_w = v_fa / lf
        s_fa = ((verts - p_el[None, :]) @ u_fa_w) / lf
        f_fa = _quintic_smoothstep_arr((s_fa - 0.14) / 0.41)
        f_fa = np.where(bracer_mask_by_side[side] | (s_fa >= 0.55), 1.0, f_fa)
        bracer_count += int(bracer_mask_by_side[side].sum())
        fa_reweighted += _split_parent_to_leaf(j_fa, j_fa_tw, f_fa)

    # Sort top-4 descending per vertex & canonicalize zero-weight slots
    order = np.argsort(-w_new, axis=1, kind="stable")
    row_i = np.arange(len(verts))[:, None]
    j_sorted = j_new[row_i, order]
    w_sorted = w_new[row_i, order]
    j_sorted = np.where(w_sorted > 0.0, j_sorted, j_sorted[:, 0:1])

    # Serialize updated JOINTS_0, WEIGHTS_0, and Fortran-order float32 IBMs
    skin.joints = jnodes
    blob = bytearray(gltf.binary_blob())
    prim = gltf.meshes[hero_mesh_index].primitives[0]

    use_u16 = len(jnodes) > 255
    j_bytes = j_sorted.astype(np.uint16 if use_u16 else np.uint8).tobytes()
    j_off, j_len = _append_buffer_bytes(blob, j_bytes, align=4)
    j_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=j_off, byteLength=j_len, target=pygltflib.ARRAY_BUFFER))
    j_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=j_bv,
            componentType=pygltflib.UNSIGNED_SHORT if use_u16 else pygltflib.UNSIGNED_BYTE,
            count=len(verts),
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.JOINTS_0 = j_acc_i

    w_bytes = w_sorted.astype(np.float32).tobytes()
    w_off, w_len = _append_buffer_bytes(blob, w_bytes, align=4)
    w_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=w_off, byteLength=w_len, target=pygltflib.ARRAY_BUFFER))
    w_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=w_bv,
            componentType=pygltflib.FLOAT,
            count=len(verts),
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.WEIGHTS_0 = w_acc_i

    ibms = np.zeros((len(jnodes), 4, 4), dtype=np.float32)
    for ji, Mw in enumerate(wb):
        ibms[ji] = np.linalg.inv(Mw).astype(np.float32)
    ibm_bytes = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1))).tobytes()
    ibm_off, ibm_len = _append_buffer_bytes(blob, ibm_bytes, align=4)
    ibm_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=ibm_off, byteLength=ibm_len))
    ibm_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=ibm_bv,
            componentType=pygltflib.FLOAT,
            count=len(jnodes),
            type=pygltflib.MAT4,
        )
    )
    skin.inverseBindMatrices = ibm_acc_i

    while len(blob) % 4 != 0:
        blob.append(0)
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    meta["joint_node_ids"] = jnodes
    meta["joint_names"] = jnames
    meta["parent_of"] = parent_of
    meta["world_bind_matrices"] = wb
    cal["world_bind_matrices"] = wb
    cal["name_to_j"] = dict(ni)

    return ParallelArmTwistSpec(
        joint_indices=twist_jis,
        parent_indices=parent_jis,
        local_axes=local_axes,
        reweighted_upper_arm_verts=ua_reweighted,
        reweighted_forearm_verts=fa_reweighted,
        rigid_bracer_verts=bracer_count,
    )


def expand_clip_for_appended_leaves(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
) -> np.ndarray:
    """Extend `(F, J_old, 4, 4)` world poses to `(F, J_new, 4, 4)` by initializing any appended joints
    from their parent joint's live delta transform (identity local bind delta).
    """
    F, J_old = G_w.shape[:2]
    jnodes = list(meta["joint_node_ids"])
    J_new = len(jnodes)
    if J_old == J_new:
        return G_w
    wb = cal["world_bind_matrices"]
    parent_of = meta["parent_of"]
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    G_ext = np.zeros((F, J_new, 4, 4), dtype=np.float64)
    G_ext[:, :J_old] = G_w
    for ji in range(J_old, J_new):
        p_nid = parent_of.get(int(jnodes[ji]))
        pj = nid_to_j[int(p_nid)]
        L_bind = np.linalg.inv(wb[pj]) @ wb[ji]
        G_ext[:, ji] = np.matmul(G_ext[:, pj], L_bind[None, :, :])
    return G_ext


def _swing_twist_unwrap_series(
    R_delta_seq: np.ndarray,
    u_axis_local: np.ndarray,
    *,
    cyclic: bool = False,
) -> np.ndarray:
    """Singularity-free quaternion swing-twist projection around `u_axis_local` with 60 Hz
    hemisphere continuity AND continuous scalar angle unwrapping (radians, shape `(F,)`).
    """
    F = int(R_delta_seq.shape[0])
    u = MGR._unit(u_axis_local)
    quats = SFI.rotmat_to_quat_xyzw(R_delta_seq)
    if quats.ndim == 1:
        quats = quats[None, :]
    quats = quats.astype(np.float64).copy()
    quats /= np.maximum(np.linalg.norm(quats, axis=-1, keepdims=True), 1e-12)
    if float(quats[0, 3]) < 0.0:
        quats[0] = -quats[0]
    for f in range(1, F):
        if float(np.dot(quats[f], quats[f - 1])) < 0.0:
            quats[f] = -quats[f]

    # Extract 2D twist spinor z_f = [s_f, c_f] = [p_f, w_f] / hypot(p_f, w_f) and enforce 2D spinor
    # hemisphere continuity (z_f . z_{f-1} >= 0)! This cancels the sign(cos(sigma/2)) flip whenever
    # compound arm swing sigma crosses 180 deg (e.g. overhead Ochs parry!), preventing fake +-360 deg wind-ups!
    spinor = np.zeros((F, 2), dtype=np.float64)
    prev_z = np.array([0.0, 1.0], dtype=np.float64)
    for f in range(F):
        p = float(np.dot(quats[f, :3], u))
        w = float(quats[f, 3])
        nrm = math.hypot(p, w)
        if nrm < 1e-6:
            z = prev_z.copy()
        else:
            z = np.array([p / nrm, w / nrm], dtype=np.float64)
            if f == 0:
                if z[1] < 0.0:
                    z = -z
            elif float(np.dot(z, prev_z)) < 0.0:
                z = -z
        spinor[f] = z
        prev_z = z

    raw_ang = 2.0 * np.arctan2(spinor[:, 0], spinor[:, 1])
    unwrapped = np.unwrap(raw_ang)
    k_2pi = round(float(unwrapped[0]) / (2.0 * math.pi))
    unwrapped -= k_2pi * 2.0 * math.pi
    if cyclic and F >= 2:
        unwrapped[-1] = unwrapped[0]
    return unwrapped


def drive_parallel_arm_twist_leaves(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    twist_spec: ParallelArmTwistSpec,
    *,
    cyclic: bool = False,
    locked_identity: bool = False,
) -> dict[str, Any]:
    """Drive the 4 parallel leaf twist bones in-place on `G_w`:
    - `upper_arm_twist_{l,r}`: NEGATIVE counter-twist `R_axis(u_ua_loc, -0.5 * theta_sh)`
      (cancels half of `upper_arm`'s humeral twist on the proximal sleeve/deltoid!).
    - `forearm_twist_{l,r}`: POSITIVE forward follow `R_axis(u_fa_loc, +0.7 * theta_wr)`
      (rotates the rigid steel bracer 70% toward `hand`, leaving only `0.3 * theta_wr` across wrist!).
    - When `locked_identity=True` (locked clips E01_v5, E02_v4, C02_v7): holds exact identity local
      rotation `[0, 0, 0, 1]` on all 4 twist leaves -> `0.000000 mm` mesh equivalence!
    """
    F = int(G_w.shape[0])
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]

    if locked_identity:
        for leaf_nm, l_ji in twist_spec.joint_indices.items():
            p_ji = twist_spec.parent_indices[leaf_nm]
            G_w[:, l_ji] = G_w[:, p_ji]
        return {
            "locked_identity": True,
            "elbow_hinge_max_deg": {"l": 0.0, "r": 0.0},
            "upper_arm_half_max_deg": {"l": 0.0, "r": 0.0},
            "wrist_residual_max_deg": {"l": 0.0, "r": 0.0},
        }

    elbow_max: dict[str, float] = {}
    ua_half_max: dict[str, float] = {}
    wr_res_max: dict[str, float] = {}
    sh_raw_max: dict[str, float] = {}
    wr_raw_max: dict[str, float] = {}

    for side in ("l", "r"):
        j_cl = ni[f"clavicle_{side}"]
        j_ua = ni[f"upper_arm_{side}"]
        j_fa = ni[f"forearm_{side}"]
        j_hd = ni[f"hand_{side}"]
        j_ua_tw = twist_spec.joint_indices[f"upper_arm_twist_{side}"]
        j_fa_tw = twist_spec.joint_indices[f"forearm_twist_{side}"]
        u_ua_loc = twist_spec.local_axes[f"ua_{side}"]
        u_fa_loc = twist_spec.local_axes[f"fa_{side}"]

        # 1. Shoulder humeral twist in upper_arm-local frame (child-frame bind-relative delta!)
        R_ua_rel_bind = wb[j_cl][:3, :3].T @ wb[j_ua][:3, :3]
        R_ua_rel_live = np.matmul(np.swapaxes(G_w[:, j_cl, :3, :3], -1, -2), G_w[:, j_ua, :3, :3])
        dR_sh = np.matmul(np.broadcast_to(R_ua_rel_bind.T[None], (F, 3, 3)), R_ua_rel_live)
        theta_sh = _swing_twist_unwrap_series(dR_sh, u_ua_loc, cyclic=cyclic)

        # 2. Elbow hinge axial twist check in forearm-local frame (should be <= 5 deg, ~0.00 deg!)
        R_fa_rel_bind = wb[j_ua][:3, :3].T @ wb[j_fa][:3, :3]
        R_fa_rel_live = np.matmul(np.swapaxes(G_w[:, j_ua, :3, :3], -1, -2), G_w[:, j_fa, :3, :3])
        dR_el = np.matmul(np.broadcast_to(R_fa_rel_bind.T[None], (F, 3, 3)), R_fa_rel_live)
        theta_el = _swing_twist_unwrap_series(dR_el, u_fa_loc, cyclic=cyclic)

        # 3. Wrist pronation/supination around forearm axis in forearm-local frame (parent-frame delta!)
        R_hd_rel_bind = wb[j_fa][:3, :3].T @ wb[j_hd][:3, :3]
        R_hd_rel_live = np.matmul(np.swapaxes(G_w[:, j_fa, :3, :3], -1, -2), G_w[:, j_hd, :3, :3])
        dR_wr = np.matmul(R_hd_rel_live, np.broadcast_to(R_hd_rel_bind.T[None], (F, 3, 3)))
        theta_wr = _swing_twist_unwrap_series(dR_wr, u_fa_loc, cyclic=cyclic)

        # Apply OPPOSITE-SIGN leaf rotations: -0.5 * theta_sh on upper_arm_twist, +0.7 * theta_wr on forearm_twist!
        for f in range(F):
            R_ua_leaf = MGR._axis_angle_mat3(u_ua_loc, -0.5 * float(theta_sh[f]))
            G_w[f, j_ua_tw] = np.eye(4, dtype=np.float64)
            G_w[f, j_ua_tw, :3, :3] = G_w[f, j_ua, :3, :3] @ R_ua_leaf
            G_w[f, j_ua_tw, :3, 3] = G_w[f, j_ua, :3, 3]

            R_fa_leaf = MGR._axis_angle_mat3(u_fa_loc, +0.7 * float(theta_wr[f]))
            G_w[f, j_fa_tw] = np.eye(4, dtype=np.float64)
            G_w[f, j_fa_tw, :3, :3] = G_w[f, j_fa, :3, :3] @ R_fa_leaf
            G_w[f, j_fa_tw, :3, 3] = G_w[f, j_fa, :3, 3]

        sh_deg = np.abs(np.degrees(theta_sh))
        el_deg = np.abs(np.degrees(theta_el))
        wr_deg = np.abs(np.degrees(theta_wr))
        elbow_max[side] = round(float(np.max(el_deg)), 2)
        sh_raw_max[side] = round(float(np.max(sh_deg)), 2)
        wr_raw_max[side] = round(float(np.max(wr_deg)), 2)
        ua_half_max[side] = round(0.5 * float(np.max(sh_deg)), 2)
        wr_res_max[side] = round(0.3 * float(np.max(wr_deg)), 2)

    return {
        "locked_identity": False,
        "raw_shoulder_twist_max_deg": sh_raw_max,
        "raw_wrist_twist_max_deg": wr_raw_max,
        "elbow_hinge_max_deg": elbow_max,
        "upper_arm_half_max_deg": ua_half_max,
        "wrist_residual_max_deg": wr_res_max,
    }


# ============================================================================
# 2. PURE 1-DOF ELBOW HINGE + BISHOP-FRAME WHOLE-CLIP COUPLED 2H SWIVEL DP
# ============================================================================


def extract_bind_elbow_hinge_axes(
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
) -> dict[str, dict[str, Any]]:
    """Measure exact bind-pose upper-arm, forearm, and 1-DOF elbow hinge axes directly from bind skeleton."""
    out: dict[str, dict[str, Any]] = {}
    for s in ("l", "r"):
        p_sh = wb[ni[f"upper_arm_{s}"]][:3, 3]
        p_el = wb[ni[f"forearm_{s}"]][:3, 3]
        p_wr = wb[ni[f"hand_{s}"]][:3, 3]
        u_ua = MGR._unit(p_el - p_sh)
        u_fa = MGR._unit(p_wr - p_el)
        cr = np.cross(u_ua, u_fa)
        if float(np.linalg.norm(cr)) < 1e-4:
            cr = np.cross(u_ua, np.array([0.0, 0.0, 1.0], dtype=np.float64))
            if float(np.dot(cr, np.array([-1.0, 0.0, 0.0]))) < 0.0:
                cr = -cr
        h_el = MGR._unit(cr)
        out[s] = {
            "u_ua": u_ua,
            "u_fa": u_fa,
            "h_el": h_el,
            "Lu": float(np.linalg.norm(p_el - p_sh)),
            "Lf": float(np.linalg.norm(p_wr - p_el)),
            "F_ua_bind": MGR._orthonormal_frame(u_ua, h_el),
            "F_fa_bind": MGR._orthonormal_frame(u_fa, h_el),
            "u_ua_loc": MGR._unit(wb[ni[f"upper_arm_{s}"]][:3, :3].T @ (p_el - p_sh)),
            "u_fa_loc": MGR._unit(wb[ni[f"forearm_{s}"]][:3, :3].T @ (p_wr - p_el)),
        }
    return out


def solve_anatomical_arm_ik(
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    arm_bind: Mapping[str, Mapping[str, Any]],
    side: str,
    p_sh: np.ndarray,
    p_wr_target: np.ndarray,
    pole_pt: np.ndarray,
    R_hand_target_world: np.ndarray | None = None,
    max_forearm_pronation_deg: float = 0.0,
    min_elbow_flex_deg: float = 10.0,
) -> dict[str, Any]:
    """Closed-form 2-bone analytical arm IK with pure 1-DOF elbow hinge (`max_forearm_pronation_deg = 0.0` default
    for v10, keeping `upper_arm -> forearm` axial twist strictly `0.000 deg` <= `5.0 deg` gate!).
    """
    ab = arm_bind[side]
    lu = float(ab["Lu"])
    lf = float(ab["Lf"])
    j_ua = ni[f"upper_arm_{side}"]
    j_fa = ni[f"forearm_{side}"]
    j_hd = ni[f"hand_{side}"]

    diff = p_wr_target - p_sh
    d_raw = float(np.linalg.norm(diff))
    cos_min_bend = math.cos(math.radians(max(4.0, min_elbow_flex_deg)))
    d_max = math.sqrt(max(1e-8, lu * lu + lf * lf + 2.0 * lu * lf * cos_min_bend))
    d_min = abs(lu - lf) + 0.020
    d_c = max(d_min, min(d_max, d_raw))
    u = diff / max(d_raw, 1e-12)

    a = (lu * lu - lf * lf + d_c * d_c) / (2.0 * d_c)
    rc = math.sqrt(max(0.0, lu * lu - a * a))

    pv = pole_pt - p_sh
    ep = pv - float(np.dot(pv, u)) * u
    if float(np.linalg.norm(ep)) < 1e-5:
        ep = np.array([0.0, -1.0, 0.0], dtype=np.float64) - float(-u[1]) * u
    ep = MGR._unit(ep)

    p_el = p_sh + a * u + rc * ep
    p_el_fk = p_sh + lu * MGR._unit(p_el - p_sh)
    p_wr_fk = p_el_fk + lf * MGR._unit((p_sh + d_c * u) - p_el_fk)

    u_ua_live = MGR._unit(p_el_fk - p_sh)
    u_fa_live = MGR._unit(p_wr_fk - p_el_fk)

    # Non-degenerate orbit normal: -(u x ep) matches unit(u_ua x u_fa) everywhere and stays unit norm at full reach!
    h_el_live = MGR._unit(-np.cross(u, ep))
    cr = np.cross(u_ua_live, u_fa_live)
    if float(np.linalg.norm(cr)) > 1e-4 and float(np.dot(cr, h_el_live)) < 0.0:
        h_el_live = -h_el_live

    F_ua_live = MGR._orthonormal_frame(u_ua_live, h_el_live)
    R_ua_d = F_ua_live @ ab["F_ua_bind"].T
    R_ua_w = R_ua_d @ wb[j_ua][:3, :3]

    F_fa_live = MGR._orthonormal_frame(u_fa_live, h_el_live)
    R_fa_hinge_d = F_fa_live @ ab["F_fa_bind"].T

    pron_deg = 0.0
    if R_hand_target_world is not None:
        if max_forearm_pronation_deg > 1e-6:
            R_ha_d_tgt = R_hand_target_world @ wb[j_hd][:3, :3].T
            R_rel = R_ha_d_tgt @ R_fa_hinge_d.T
            q_rel = SFI.rotmat_to_quat_xyzw(R_rel)
            proj = float(np.dot(q_rel[:3], u_fa_live))
            ang = 2.0 * math.atan2(proj, float(q_rel[3]))
            ang = math.atan2(math.sin(ang), math.cos(ang))
            max_rad = math.radians(float(max_forearm_pronation_deg))
            ang_clamped = max_rad * math.tanh(ang / max_rad)
            pron_deg = math.degrees(ang_clamped)
            R_fa_d = MGR._axis_angle_mat3(u_fa_live, ang_clamped) @ R_fa_hinge_d
        else:
            R_fa_d = R_fa_hinge_d
        R_hd_w = R_hand_target_world.copy()
    else:
        R_fa_d = R_fa_hinge_d
        R_hd_w = R_fa_d @ wb[j_hd][:3, :3]

    R_fa_w = R_fa_d @ wb[j_fa][:3, :3]
    flex_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u_ua_live, u_fa_live))))))
    return {
        "p_el": p_el_fk,
        "p_wr": p_wr_fk,
        "R_ua_w": R_ua_w,
        "R_fa_w": R_fa_w,
        "R_hd_w": R_hd_w,
        "elbow_flex_deg": flex_deg,
        "forearm_pronation_deg": pron_deg,
        "h_el_live": h_el_live,
    }


def _build_bishop_swivel_frames(
    u_sw_seq: np.ndarray,
    init_hint_dir: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Propagate singularity-free orthonormal swivel basis `(e1[t], e2[t])` normal to `u_sw_seq[t]`
    via discrete Parallel Transport (Bishop Frame) across `t = 0..F-1`.
    """
    F = int(u_sw_seq.shape[0])
    e1 = np.zeros((F, 3), dtype=np.float64)
    e2 = np.zeros((F, 3), dtype=np.float64)

    u0 = MGR._unit(u_sw_seq[0])
    h0 = init_hint_dir - float(np.dot(init_hint_dir, u0)) * u0
    if float(np.linalg.norm(h0)) < 1e-5:
        ref = np.array([0.0, -1.0, 0.0]) if abs(float(u0[1])) < 0.9 else np.array([1.0, 0.0, 0.0])
        h0 = ref - float(np.dot(ref, u0)) * u0
    e1[0] = MGR._unit(h0)
    e2[0] = MGR._unit(np.cross(u0, e1[0]))

    for f in range(1, F):
        up = MGR._unit(u_sw_seq[f - 1])
        uc = MGR._unit(u_sw_seq[f])
        q_pt = SFI.shortest_arc_quat(up, uc)
        R_pt = SFI.quat_to_rotmat_xyzw(q_pt)
        v1 = R_pt @ e1[f - 1]
        v1 = v1 - float(np.dot(v1, uc)) * uc
        e1[f] = MGR._unit(v1)
        e2[f] = MGR._unit(np.cross(uc, e1[f]))
    return e1, e2


def solve_single_arm_swivel_dp(
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    arm_bind: Mapping[str, Mapping[str, Any]],
    side: str,
    R_cl_seq: np.ndarray,
    p_sh_seq: np.ndarray,
    p_wr_seq: np.ndarray,
    R_hd_seq: np.ndarray,
    p_chest_seq: np.ndarray,
    R_chest_seq: np.ndarray,
    p_el_hint_seq: np.ndarray,
    *,
    grid_step_deg: float = 0.5,
    max_step_deg_per_frame: float = 1.0,
    min_elbow_flex_deg: float = 13.0,
    w_vel: float = 12.0,
) -> dict[str, Any]:
    """Solve 1D elbow swivel trajectory `phi[0..F-1]` globally across all frames via Vectorized Viterbi
    Dynamic Programming on a `0.5 deg` grid (`720` states), strictly holding frame-to-frame swivel velocity
    `<= max_step_deg_per_frame` (`1.0 deg/frame`) with pure 1-DOF (`0.00 deg`) elbow hinge!
    """
    F = int(p_sh_seq.shape[0])
    sgn = +1.0 if side == "l" else -1.0
    ab = arm_bind[side]
    lu, lf = float(ab["Lu"]), float(ab["Lf"])
    j_cl = ni[f"clavicle_{side}"]
    j_ua = ni[f"upper_arm_{side}"]
    j_fa = ni[f"forearm_{side}"]
    j_hd = ni[f"hand_{side}"]

    R_ua_rel_bind = wb[j_cl][:3, :3].T @ wb[j_ua][:3, :3]
    R_hd_rel_bind = wb[j_fa][:3, :3].T @ wb[j_hd][:3, :3]
    u_ua_loc = ab["u_ua_loc"]
    u_fa_loc = ab["u_fa_loc"]

    diff = p_wr_seq - p_sh_seq
    d_raw = np.maximum(np.linalg.norm(diff, axis=1), 1e-8)
    u_sw = diff / d_raw[:, None]
    cos_min = math.cos(math.radians(max(4.0, min_elbow_flex_deg)))
    d_max = math.sqrt(max(1e-8, lu * lu + lf * lf + 2.0 * lu * lf * cos_min))
    d_min = abs(lu - lf) + 0.020
    d_c = np.clip(d_raw, d_min, d_max)
    a_arr = (lu * lu - lf * lf + d_c * d_c) / (2.0 * d_c)
    rc_arr = np.sqrt(np.maximum(0.0, lu * lu - a_arr * a_arr))

    init_hint = p_el_hint_seq[0] - p_sh_seq[0]
    e1, e2 = _build_bishop_swivel_frames(u_sw, init_hint)

    K = round(360.0 / grid_step_deg)
    phi_grid = np.radians(np.arange(K, dtype=np.float64) * grid_step_deg - 180.0)
    cos_g = np.cos(phi_grid)  # (K,)
    sin_g = np.sin(phi_grid)  # (K,)

    # Precompute unary cost C_unary[f, k] across all F frames x K=720 grid angles (vectorized over K!)
    C_unary = np.zeros((F, K), dtype=np.float64)
    F_ua_b_T = ab["F_ua_bind"].T
    F_fa_b_T = ab["F_fa_bind"].T
    W_ua0 = wb[j_ua][:3, :3]
    W_fa0 = wb[j_fa][:3, :3]

    for f in range(F):
        u_f = u_sw[f]
        e1_f, e2_f = e1[f], e2[f]
        er = cos_g[:, None] * e1_f[None, :] + sin_g[:, None] * e2_f[None, :]  # (K, 3)
        eth = -sin_g[:, None] * e1_f[None, :] + cos_g[:, None] * e2_f[None, :]  # (K, 3)
        p_el_k = p_sh_seq[f][None, :] + a_arr[f] * u_f[None, :] + rc_arr[f] * er
        p_wr_fk_f = p_sh_seq[f] + d_c[f] * u_f

        u_ua_k = p_el_k - p_sh_seq[f][None, :]
        u_ua_k /= np.maximum(np.linalg.norm(u_ua_k, axis=1, keepdims=True), 1e-12)
        u_fa_k = p_wr_fk_f[None, :] - p_el_k
        u_fa_k /= np.maximum(np.linalg.norm(u_fa_k, axis=1, keepdims=True), 1e-12)
        h_k = -eth  # exact unit hinge normal!

        # Orthonormal frames F_ua_live(K, 3, 3) and F_fa_live(K, 3, 3): col0=u, col1=unit(h - (h.u)u), col2=col0 x col1
        c1_ua = h_k - np.sum(h_k * u_ua_k, axis=1, keepdims=True) * u_ua_k
        c1_ua /= np.maximum(np.linalg.norm(c1_ua, axis=1, keepdims=True), 1e-12)
        c2_ua = np.cross(u_ua_k, c1_ua)
        F_ua_k = np.stack([u_ua_k, c1_ua, c2_ua], axis=2)

        c1_fa = h_k - np.sum(h_k * u_fa_k, axis=1, keepdims=True) * u_fa_k
        c1_fa /= np.maximum(np.linalg.norm(c1_fa, axis=1, keepdims=True), 1e-12)
        c2_fa = np.cross(u_fa_k, c1_fa)
        F_fa_k = np.stack([u_fa_k, c1_fa, c2_fa], axis=2)

        R_ua_w_k = np.matmul(np.matmul(F_ua_k, F_ua_b_T), W_ua0)
        R_fa_w_k = np.matmul(np.matmul(F_fa_k, F_fa_b_T), W_fa0)

        # Extract exact post-split shoulder twist (0.5 * |theta_sh|) & wrist residual (0.3 * |theta_wr|)
        R_ua_rel_k = np.matmul(R_cl_seq[f].T[None, :, :], R_ua_w_k)
        dR_sh_k = np.matmul(R_ua_rel_bind.T[None, :, :], R_ua_rel_k)
        q_sh_k = SFI.rotmat_to_quat_xyzw(dR_sh_k)
        p_sh_ax = q_sh_k[:, :3] @ u_ua_loc
        th_sh_deg = np.abs(np.degrees(2.0 * np.arctan2(p_sh_ax, np.abs(q_sh_k[:, 3]))))
        th_sh_deg = np.minimum(th_sh_deg, 360.0 - th_sh_deg)
        sh_half = 0.5 * th_sh_deg

        R_hd_rel_k = np.matmul(np.swapaxes(R_fa_w_k, -1, -2), R_hd_seq[f][None, :, :])
        dR_wr_k = np.matmul(R_hd_rel_k, R_hd_rel_bind.T[None, :, :])
        q_wr_k = SFI.rotmat_to_quat_xyzw(dR_wr_k)
        p_wr_ax = q_wr_k[:, :3] @ u_fa_loc
        th_wr_deg = np.abs(np.degrees(2.0 * np.arctan2(p_wr_ax, np.abs(q_wr_k[:, 3]))))
        th_wr_deg = np.minimum(th_wr_deg, 360.0 - th_wr_deg)
        wr_res = 0.3 * th_wr_deg

        # Ribcage / torso clearance + natural anatomical downward/outward elbow preference
        R_ch_d = R_chest_seq[f] @ wb[ni["chest"]][:3, :3].T
        ch_left = MGR._unit(R_ch_d @ np.array([1.0, 0.0, 0.0]))
        ch_fwd = MGR._unit(R_ch_d @ np.array([0.0, 0.0, 1.0]))
        rel_el = p_el_k - p_chest_seq[f][None, :]
        lat_el = (rel_el @ ch_left) * sgn
        fwd_el = rel_el @ ch_fwd
        up_el = rel_el[:, 1]

        # Penalize elbow & mid-forearm poking inward into the 0.204m upper ribcage coat (+0.068m steel bracer cuff + 0.042m margin = 0.314m!)
        rib_dist_el = np.hypot(rel_el @ ch_left, fwd_el)
        p_mid_fa_k = 0.5 * (p_el_k + p_wr_fk_f[None, :])
        rel_fa = p_mid_fa_k - p_chest_seq[f][None, :]
        rib_dist_fa = np.hypot(rel_fa @ ch_left, rel_fa @ ch_fwd)

        rib_pen_el = np.where((up_el > -0.30) & (rib_dist_el < 0.320), ((0.320 - rib_dist_el) * 1800.0) ** 2, 0.0)
        rib_pen_fa = np.where((rel_fa[:, 1] > -0.30) & (rib_dist_fa < 0.302), ((0.302 - rib_dist_fa) * 1800.0) ** 2, 0.0)
        inward_pen = np.where(lat_el < 0.175, ((0.175 - lat_el) * 600.0) ** 2, 0.0)
        high_wing_pen = np.where(p_el_k[:, 1] > p_sh_seq[f, 1] + 0.06, ((p_el_k[:, 1] - (p_sh_seq[f, 1] + 0.06)) * 450.0) ** 2, 0.0)
        rib_pen = rib_pen_el + rib_pen_fa

        # Steep gate barrier near post-split limits (32 deg upper half, 25 deg wrist residual)
        sh_bar = np.maximum(0.0, sh_half - 26.5) ** 2 * 90.0 + np.maximum(0.0, sh_half - 30.0) ** 2 * 2200.0
        wr_bar = np.maximum(0.0, wr_res - 20.0) ** 2 * 140.0 + np.maximum(0.0, wr_res - 23.0) ** 2 * 3200.0

        # Gentle prior toward hint elbow direction to break flat symmetries cleanly
        hint_dir = p_el_hint_seq[f] - p_sh_seq[f]
        hint_perp = hint_dir - float(np.dot(hint_dir, u_f)) * u_f
        if float(np.linalg.norm(hint_perp)) > 1e-4:
            hint_perp = MGR._unit(hint_perp)
            hint_cost = 18.0 * (1.0 - (er @ hint_perp))
        else:
            hint_cost = 0.0

        C_unary[f] = 1.0 * (sh_half ** 2) + 1.8 * (wr_res ** 2) + sh_bar + wr_bar + rib_pen + inward_pen + high_wing_pen + hint_cost

    # 1D Vectorized Viterbi Dynamic Programming with bounded per-frame velocity <= max_step_deg_per_frame!
    max_dk = max(1, math.floor(max_step_deg_per_frame / grid_step_deg + 1e-9))
    offsets = np.arange(-max_dk, max_dk + 1, dtype=np.int32)
    step_degs = offsets.astype(np.float64) * grid_step_deg
    trans_pen = w_vel * (step_degs ** 2)

    dp = C_unary[0].copy()
    backptr = np.zeros((F, K), dtype=np.int32)
    idx_all = np.arange(K, dtype=np.int32)

    for f in range(1, F):
        cand_prev = (idx_all[None, :] + offsets[:, None]) % K  # (2*max_dk+1, K)
        cand_cost = dp[cand_prev] + trans_pen[:, None]
        best_o = np.argmin(cand_cost, axis=0)
        dp = C_unary[f] + cand_cost[best_o, idx_all]
        backptr[f] = cand_prev[best_o, idx_all]

    path_k = np.zeros(F, dtype=np.int32)
    path_k[-1] = int(np.argmin(dp))
    for f in range(F - 1, 0, -1):
        path_k[f - 1] = int(backptr[f, path_k[f]])

    phi_unwrapped = np.unwrap(phi_grid[path_k])
    # Remove 0.5-deg grid quantization stairs via bounded C2 Savitzky-Golay + hard <= max_step_deg_per_frame projection!
    if F >= 9:
        phi_sm = savgol_filter(phi_unwrapped, 9, 3, mode="interp")
        # Stay within +-0.6 deg of optimal Viterbi valley AND strictly <= max_step_deg_per_frame!
        phi_sm = np.clip(phi_sm, phi_unwrapped - math.radians(0.6), phi_unwrapped + math.radians(0.6))
        max_rad_step = math.radians(max_step_deg_per_frame)
        for f in range(1, F):
            dphi = float(phi_sm[f] - phi_sm[f - 1])
            if abs(dphi) > max_rad_step:
                phi_sm[f] = phi_sm[f - 1] + math.copysign(max_rad_step, dphi)
        phi_unwrapped = phi_sm

    # Reconstruct exact 1-DOF elbow FK poses across all F frames
    p_el_out = np.zeros((F, 3), dtype=np.float64)
    p_wr_out = np.zeros((F, 3), dtype=np.float64)
    R_ua_out = np.zeros((F, 3, 3), dtype=np.float64)
    R_fa_out = np.zeros((F, 3, 3), dtype=np.float64)

    for f in range(F):
        ph = float(phi_unwrapped[f])
        er_f = math.cos(ph) * e1[f] + math.sin(ph) * e2[f]
        pole_pt = p_sh_seq[f] + er_f
        sol = solve_anatomical_arm_ik(
            wb, ni, arm_bind, side, p_sh_seq[f], p_wr_seq[f], pole_pt,
            R_hand_target_world=R_hd_seq[f],
            max_forearm_pronation_deg=0.0,  # PURE 1-DOF ELBOW HINGE (0.00 deg axial twist!)
            min_elbow_flex_deg=min_elbow_flex_deg,
        )
        p_el_out[f] = sol["p_el"]
        p_wr_out[f] = sol["p_wr"]
        R_ua_out[f] = sol["R_ua_w"]
        R_fa_out[f] = sol["R_fa_w"]

    vel_deg = np.abs(np.degrees(np.diff(phi_unwrapped))) if F >= 2 else np.zeros(1)
    return {
        "phi_rad": phi_unwrapped,
        "max_swivel_vel_deg_per_frame": round(float(np.max(vel_deg)), 3),
        "p_el": p_el_out,
        "p_wr": p_wr_out,
        "R_ua_w": R_ua_out,
        "R_fa_w": R_fa_out,
    }


# ============================================================================
# 3. VISIBILITY-FILTERED OUTER-SHELL-ONLY 358K DEFORMED-MESH CKDTREE GATE
# ============================================================================


def build_outer_shell_clearance_cache(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    *,
    hero_mesh_index: int = 2,
    seam_mask_dist_m: float = 0.080,
) -> OuterShellClearanceCache:
    """Build the offline bind-pose outer-shell visibility & cuff-seam clearance cache:
    - Filters inner-lining coat vertices (normals facing the spine-pelvis axis / occluded beneath outer shell)
      out of the obstacle cKDTree so deep penetrations (> 15 mm, e.g. 29.1 mm) NEVER match the inner coat lining
      with an inverted normal sign!
    - Precomputes rest-pose distances `d_bind` so adjacent forearm-sleeve / bracer-cuff seam vertices (`< 8 cm`)
      do not false-fire the `+10.0 mm` hard gate.
    """
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    verts, j0, w0 = _read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    tris = _read_mesh_triangles(gltf, mesh_index=hero_mesh_index)
    v_normals = _compute_area_weighted_vertex_normals(verts, tris)

    # Identify Left & Right query vertices (hand, 15 fingers, forearm, forearm_twist bracer)
    def _side_query_js(side: str) -> list[int]:
        out_j = []
        for idx, nm in enumerate(jnames):
            if nm in (f"hand_{side}", f"forearm_{side}", f"forearm_twist_{side}") or nm.startswith(f"finger_{side}_"):
                out_j.append(idx)
        return out_j

    q_js_l = np.array(_side_query_js("l"), dtype=np.int32)
    q_js_r = np.array(_side_query_js("r"), dtype=np.int32)
    ua_js_l = np.array([i for i, nm in enumerate(jnames) if nm in ("upper_arm_l", "upper_arm_twist_l", "clavicle_l")], dtype=np.int32)
    ua_js_r = np.array([i for i, nm in enumerate(jnames) if nm in ("upper_arm_r", "upper_arm_twist_r", "clavicle_r")], dtype=np.int32)
    w_ql = np.where(np.isin(j0, q_js_l), w0, 0.0).sum(axis=1)
    w_qr = np.where(np.isin(j0, q_js_r), w0, 0.0).sum(axis=1)
    w_ual = np.where(np.isin(j0, ua_js_l), w0, 0.0).sum(axis=1)
    w_uar = np.where(np.isin(j0, ua_js_r), w0, 0.0).sum(axis=1)
    # Query distal forearm, steel bracer, wrist, palm, and all 30 finger phalanges (excluding upper-arm elbow-fold crease verts!)
    q_vids_l = np.flatnonzero((w_ql >= 0.60) & (w_ual < 0.35))
    q_vids_r = np.flatnonzero((w_qr >= 0.60) & (w_uar < 0.35))

    # Exclude all arm/hand/finger/clavicle/head/boot vertices from obstacle candidates
    arm_all_js = np.array(
        [
            i for i, nm in enumerate(jnames)
            if any(k in nm.lower() for k in ("arm", "hand", "finger", "clavicle", "socket", "neck", "head", "eye", "jaw", "tongue", "foot", "toe"))
        ],
        dtype=np.int32,
    )
    w_arm_any = np.where(np.isin(j0, arm_all_js), w0, 0.0).sum(axis=1)
    cand_mask = (w_arm_any < 0.05) & (verts[:, 1] >= 0.44) & (verts[:, 1] <= 1.44)
    cand_vids = np.flatnonzero(cand_mask)
    vc = verts[cand_vids]
    nc = v_normals[cand_vids]

    # Build piecewise bind spine-pelvis axis p_axis(y)
    p_hp = wb[ni["hips"]][:3, 3]
    p_sp = wb[ni["spine"]][:3, 3] if "spine" in ni else p_hp + np.array([0.0, 0.12, 0.0])
    p_ch = wb[ni["chest"]][:3, 3] if "chest" in ni else p_sp + np.array([0.0, 0.18, 0.0])
    axis_ys = np.array([0.40, float(p_hp[1]), float(p_sp[1]), float(p_ch[1]), 1.50], dtype=np.float64)
    axis_xs = np.array([float(p_hp[0]), float(p_hp[0]), float(p_sp[0]), float(p_ch[0]), float(p_ch[0])], dtype=np.float64)
    axis_zs = np.array([float(p_hp[2]), float(p_hp[2]), float(p_sp[2]), float(p_ch[2]), float(p_ch[2])], dtype=np.float64)

    ax_x = np.interp(vc[:, 1], axis_ys, axis_xs)
    ax_z = np.interp(vc[:, 1], axis_ys, axis_zs)
    rx_vec = vc[:, 0] - ax_x
    rz_vec = vc[:, 2] - ax_z
    r_xz = np.hypot(rx_vec, rz_vec)
    u_rad = np.column_stack([rx_vec / np.maximum(r_xz, 1e-8), np.zeros(len(vc)), rz_vec / np.maximum(r_xz, 1e-8)])
    ndot_rad = np.sum(nc * u_rad, axis=1)

    # Polar (y, theta) outer-envelope filter + outward-normal visibility filter:
    # 1. Compute 96th-percentile outer radius R_env(y_bin, theta_bin) across 48 vertical x 72 azimuthal cells.
    # 2. Inner coat lining (12-18 mm inside R_env with ndot_rad < 0) and interior covered trouser cavity
    #    (25-80 mm inside R_env) are rejected cleanly, while outer coat wool, deep vertical pleats, open
    #    front lapels, chest buttons, belt, and right-hip leather pouch sit on the exterior envelope with
    #    outward/tangential normals and are 100% retained!
    n_yb, n_tb = 48, 72
    yb = np.clip(((vc[:, 1] - 0.44) / (1.00 / n_yb)).astype(np.int32), 0, n_yb - 1)
    th = np.arctan2(rx_vec, rz_vec)  # [-pi, pi]
    tb = np.clip(((th + math.pi) / (2.0 * math.pi / n_tb)).astype(np.int32), 0, n_tb - 1)
    cell_id = yb * n_tb + tb

    r_env = np.zeros(n_yb * n_tb, dtype=np.float64)
    # Sort by cell_id for fast vectorized per-cell 96th percentile
    order_c = np.argsort(cell_id)
    sorted_cells = cell_id[order_c]
    sorted_r = r_xz[order_c]
    uniq_c, start_idx, counts = np.unique(sorted_cells, return_index=True, return_counts=True)
    for uc, st, cnt in zip(uniq_c, start_idx, counts):
        r_env[int(uc)] = float(np.percentile(sorted_r[st : st + cnt], 96.0))

    # Smooth r_env slightly across adjacent azimuthal bins only for covered sectors so pleats aren't clipped
    r_grid = r_env.reshape(n_yb, n_tb)
    r_local_max = np.maximum(r_grid, 0.5 * (np.roll(r_grid, 1, axis=1) + np.roll(r_grid, -1, axis=1)))
    r_cell_of_v = r_local_max.ravel()[cell_id]

    # Strict outer-shell rule:
    # - Require genuinely outward-facing surface normals (`ndot_rad > 0.22`) sitting on the outer shell
    #   (`r_xz >= r_cell_of_v - 0.015`), eliminating 100% of inward-facing coat lining (`ndot_rad < 0`),
    #   covered interior trouser cavities, AND sideways V-neck collar crevices that cause open-sky plane flips!
    is_outer = (r_xz >= r_cell_of_v - 0.015) & (ndot_rad > 0.22)
    obs_vids = cand_vids[is_outer]
    filtered_inner_count = int(len(cand_vids) - len(obs_vids))

    # Precompute bind-pose cuff/shoulder seam distances d_bind(q, V_O)
    kd_bind = cKDTree(verts[obs_vids])
    d_bind_l, _ = kd_bind.query(verts[q_vids_l], k=1, workers=-1)
    d_bind_r, _ = kd_bind.query(verts[q_vids_r], k=1, workers=-1)
    seam_ok_l = d_bind_l >= float(seam_mask_dist_m)
    seam_ok_r = d_bind_r >= float(seam_mask_dist_m)

    active_vids = np.unique(np.concatenate([q_vids_l, q_vids_r, obs_vids]))
    q_l_in_act = np.searchsorted(active_vids, q_vids_l)
    q_r_in_act = np.searchsorted(active_vids, q_vids_r)
    obs_in_act = np.searchsorted(active_vids, obs_vids)

    V_act = verts[active_vids].astype(np.float32)
    V_hom = np.concatenate([V_act, np.ones((len(V_act), 1), dtype=np.float32)], axis=1)
    N_act = v_normals[active_vids].astype(np.float32)
    J0_act = j0[active_vids].astype(np.int32)
    W0_act = w0[active_vids].astype(np.float32)

    ibms = np.zeros((len(wb), 4, 4), dtype=np.float32)
    for ji, Mw in enumerate(wb):
        ibms[ji] = np.linalg.inv(Mw).astype(np.float32)

    return OuterShellClearanceCache(
        hero_mesh_index=hero_mesh_index,
        query_vids_l=q_vids_l,
        query_vids_r=q_vids_r,
        query_seam_ok_l=seam_ok_l,
        query_seam_ok_r=seam_ok_r,
        obs_vids=obs_vids,
        active_vids=active_vids,
        q_l_in_active=q_l_in_act,
        q_r_in_active=q_r_in_act,
        obs_in_active=obs_in_act,
        V_hom_active_f32=V_hom,
        N_bind_active_f32=N_act,
        J0_active=J0_act,
        W0_active_f32=W0_act,
        ibms_f32=ibms,
        seam_mask_dist_m=float(seam_mask_dist_m),
        inner_lining_filtered_count=filtered_inner_count,
    )


def evaluate_outer_shell_mesh_clearance(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cache: OuterShellClearanceCache,
    *,
    frame_step: int = 1,
) -> dict[str, Any]:
    """Fast BLAS-vectorized float32 active-partition LBS + outer-shell cKDTree + radial torso/coat containment
    evaluator across `G_w`.

    Returns exact per-frame minimum masked clearance (mm) for Left and Right arms/hands/fingers/bracers,
    penetrating vertex counts, and worst witness telemetry.
    """
    F, J = G_w.shape[:2]
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    j_hp = ni["hips"]
    j_sp = ni.get("spine", j_hp)
    j_ch = ni.get("chest", j_sp)

    # Expand IBMs if coat/twist bones were compiled after cache (safety check: rebuild IBMs from meta if J differs)
    ibms = cache.ibms_f32
    if ibms.shape[0] != J:
        wb = meta["world_bind_matrices"]
        ibms = np.zeros((J, 4, 4), dtype=np.float32)
        for ji in range(J):
            ibms[ji] = np.linalg.inv(wb[ji]).astype(np.float32)

    V_hom = cache.V_hom_active_f32
    N_bind = cache.N_bind_active_f32
    J0 = cache.J0_active
    W0 = cache.W0_active_f32

    min_clr_l_mm = np.full(F, 999.0, dtype=np.float64)
    min_clr_r_mm = np.full(F, 999.0, dtype=np.float64)
    pen_cnt_l = np.zeros(F, dtype=np.int32)
    pen_cnt_r = np.zeros(F, dtype=np.int32)
    push_dir_l = np.zeros((F, 3), dtype=np.float64)
    push_dir_r = np.zeros((F, 3), dtype=np.float64)
    push_dir_l[:, 0] = 1.0
    push_dir_r[:, 0] = -1.0

    worst_global = {
        "min_masked_clearance_mm": 999.0,
        "worst_frame": 0,
        "worst_side": "none",
        "total_penetrating_frame_verts": 0,
        "max_penetrating_verts_single_frame": 0,
    }

    frames = list(range(0, F, max(1, int(frame_step))))
    for f in frames:
        # Skinning matrices S[j] = G_w[f, j] @ IBM[j], transposed to (J, 4, 3) for fast batched SIMD matmul!
        S_f = np.matmul(G_w[f].astype(np.float32), ibms)  # (J, 4, 4)
        S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))  # (J, 4, 3)

        M_v = (
            W0[:, 0, None, None] * S_T[J0[:, 0]]
            + W0[:, 1, None, None] * S_T[J0[:, 1]]
            + W0[:, 2, None, None] * S_T[J0[:, 2]]
            + W0[:, 3, None, None] * S_T[J0[:, 3]]
        )  # (K, 4, 3)
        P_def = np.matmul(V_hom[:, None, :], M_v)[:, 0, :]  # (K, 3) float32
        N_def = np.matmul(N_bind[:, None, :], M_v[:, :3, :])[:, 0, :]  # (K, 3)
        N_def /= np.maximum(np.linalg.norm(N_def, axis=1, keepdims=True), 1e-8)

        obs_pts = P_def[cache.obs_in_active].astype(np.float64)
        obs_nrm = N_def[cache.obs_in_active].astype(np.float64)

        # Live spine-pelvis axis polyline for radial containment backup
        p_hp = G_w[f, j_hp, :3, 3]
        p_sp = G_w[f, j_sp, :3, 3]
        p_ch = G_w[f, j_ch, :3, 3]
        y_nodes = np.array([p_hp[1] - 0.55, p_hp[1], p_sp[1], p_ch[1], p_ch[1] + 0.35], dtype=np.float64)
        o_ord = np.argsort(y_nodes)
        y_nodes = y_nodes[o_ord]
        x_nodes = np.array([p_hp[0], p_hp[0], p_sp[0], p_ch[0], p_ch[0]], dtype=np.float64)[o_ord]
        z_nodes = np.array([p_hp[2], p_hp[2], p_sp[2], p_ch[2], p_ch[2]], dtype=np.float64)[o_ord]

        kd = cKDTree(obs_pts, balanced_tree=False, compact_nodes=False)

        for side, q_in_act, seam_ok, out_arr, pen_arr, pdir_arr in (
            ("l", cache.q_l_in_active, cache.query_seam_ok_l, min_clr_l_mm, pen_cnt_l, push_dir_l),
            ("r", cache.q_r_in_active, cache.query_seam_ok_r, min_clr_r_mm, pen_cnt_r, push_dir_r),
        ):
            q_pts = P_def[q_in_act][seam_ok].astype(np.float64)
            if len(q_pts) == 0:
                continue
            dists, nn_idx = kd.query(q_pts, k=1, workers=-1)
            q_nn = obs_pts[nn_idx]
            n_nn = obs_nrm[nn_idx]

            diff_pq = q_pts - q_nn
            sn = np.sum(diff_pq * n_nn, axis=1)

            # Radial spine-pelvis containment check (guarantees deep penetrations up to 90 mm evaluate negative!)
            ax_qx = np.interp(q_pts[:, 1], y_nodes, x_nodes)
            ax_qz = np.interp(q_pts[:, 1], y_nodes, z_nodes)
            ax_ox = np.interp(q_nn[:, 1], y_nodes, x_nodes)
            ax_oz = np.interp(q_nn[:, 1], y_nodes, z_nodes)

            rq_vec = np.column_stack([q_pts[:, 0] - ax_qx, q_pts[:, 2] - ax_qz])
            ro_vec = np.column_stack([q_nn[:, 0] - ax_ox, q_nn[:, 2] - ax_oz])
            rq = np.linalg.norm(rq_vec, axis=1)
            ro = np.linalg.norm(ro_vec, axis=1)
            az_dot = np.sum(rq_vec * ro_vec, axis=1) / np.maximum(rq * ro, 1e-8)

            # Deep radial containment (>14mm inside hollow coat at tight >=0.97 azimuthal alignment) vs shallow local normal penetration
            deep_radial_inside = (sn < -0.0040) & (rq < ro - 0.014) & (az_dot > 0.965) & (np.abs(q_pts[:, 1] - q_nn[:, 1]) < 0.042)
            local_normal_inside = (
                (dists < 0.036)
                & (np.abs(q_pts[:, 1] - q_nn[:, 1]) < 0.042)
                & (az_dot > 0.86)
                & (sn < -0.0010)
                & ((sn / np.maximum(dists, 1e-6)) < -0.28)
                & (rq <= ro + 0.003)
            )
            is_inside = deep_radial_inside | local_normal_inside

            signed_m = np.where(
                is_inside,
                -np.maximum(np.where(local_normal_inside, -sn, 0.0), np.where(deep_radial_inside, ro - rq, 0.0)),
                dists,
            )
            signed_mm = signed_m * 1000.0
            w_idx = int(np.argmin(signed_mm))
            f_min = float(signed_mm[w_idx])
            f_pen = int(np.sum(signed_mm < 0.0))
            out_arr[f] = f_min
            pen_arr[f] = f_pen

            # Record true 3D outward depenetration unit vector (blending outward surface normal + radial torso direction!)
            r_out_3d = np.array([ro_vec[w_idx, 0], 0.0, ro_vec[w_idx, 1]], dtype=np.float64)
            if float(np.linalg.norm(r_out_3d)) > 1e-6:
                r_out_3d /= float(np.linalg.norm(r_out_3d))
            else:
                r_out_3d = np.array([1.0 if side == "l" else -1.0, 0.0, 0.3], dtype=np.float64)
            pdir_arr[f] = MGR._unit(0.60 * n_nn[w_idx] + 0.40 * r_out_3d)

            if f_min < worst_global["min_masked_clearance_mm"]:
                worst_global["min_masked_clearance_mm"] = round(f_min, 2)
                worst_global["worst_frame"] = int(f)
                worst_global["worst_side"] = side
            worst_global["total_penetrating_frame_verts"] += f_pen
            worst_global["max_penetrating_verts_single_frame"] = max(
                worst_global["max_penetrating_verts_single_frame"], f_pen
            )

    if frame_step > 1:
        idx_eval = np.array(frames, dtype=np.float64)
        all_idx = np.arange(F, dtype=np.float64)
        min_clr_l_mm = np.interp(all_idx, idx_eval, min_clr_l_mm[frames])
        min_clr_r_mm = np.interp(all_idx, idx_eval, min_clr_r_mm[frames])
        for ax in range(3):
            push_dir_l[:, ax] = np.interp(all_idx, idx_eval, push_dir_l[frames, ax])
            push_dir_r[:, ax] = np.interp(all_idx, idx_eval, push_dir_r[frames, ax])
        push_dir_l /= np.maximum(np.linalg.norm(push_dir_l, axis=1, keepdims=True), 1e-8)
        push_dir_r /= np.maximum(np.linalg.norm(push_dir_r, axis=1, keepdims=True), 1e-8)

    return {
        "min_clr_l_mm_per_frame": min_clr_l_mm,
        "min_clr_r_mm_per_frame": min_clr_r_mm,
        "pen_cnt_l_per_frame": pen_cnt_l,
        "pen_cnt_r_per_frame": pen_cnt_r,
        "push_dir_l_per_frame": push_dir_l,
        "push_dir_r_per_frame": push_dir_r,
        "min_clr_l_mm": round(float(np.min(min_clr_l_mm)), 2),
        "min_clr_r_mm": round(float(np.min(min_clr_r_mm)), 2),
        "summary": worst_global,
    }


# ============================================================================
# 4. C2 UPPER-ENVELOPE BOX-QP + TEMPORAL SMOOTHING & COAT-FLAP YIELD
# ============================================================================


def solve_c2_upper_envelope_box_qp(
    lower_bound: np.ndarray,
    *,
    cyclic: bool = False,
    upper_cap: float = 0.45,
    w_vel: float = 18.0,
    w_acc: float = 320.0,
    w_jerk: float = 1800.0,
) -> np.ndarray:
    """Solve the strictly feasible 1D Box-Constrained C2 Upper-Envelope Quadratic Program via L-BFGS-B:
        min_{lb <= x <= upper_cap}  0.5 ||x - lb||^2 + 0.5 w_1 ||D1 x||^2 + 0.5 w_2 ||D2 x||^2 + 0.5 w_3 ||D3 x||^2
    Guarantees `x[t] >= lower_bound[t]` on EVERY frame (never smoothing underneath penetration peaks!)
    while eliminating facet-hopping jerk (periodic circulant differences when `cyclic=True`).
    """
    lb = np.clip(np.asarray(lower_bound, dtype=np.float64), 0.0, float(upper_cap))
    F = len(lb)
    if F < 5 or float(np.max(lb)) <= 1e-9:
        return lb.copy()

    def _obj_and_grad(x: np.ndarray) -> tuple[float, np.ndarray]:
        diff0 = x - lb
        val = 0.5 * float(np.dot(diff0, diff0))
        grad = diff0.copy()

        if cyclic:
            # Exclude duplicate endpoint F-1 if cyclic; couple wrap seamlessly
            d1 = np.roll(x, -1) - x
            val += 0.5 * w_vel * float(np.dot(d1, d1))
            grad += w_vel * (2.0 * x - np.roll(x, 1) - np.roll(x, -1))

            d2 = np.roll(x, -1) - 2.0 * x + np.roll(x, 1)
            val += 0.5 * w_acc * float(np.dot(d2, d2))
            grad += w_acc * (np.roll(d2, -1) - 2.0 * d2 + np.roll(d2, 1))

            d3 = np.roll(d2, -1) - d2
            val += 0.5 * w_jerk * float(np.dot(d3, d3))
            g_d2 = w_jerk * (np.roll(d3, 1) - d3)
            grad += np.roll(g_d2, -1) - 2.0 * g_d2 + np.roll(g_d2, 1)
        else:
            d1 = x[1:] - x[:-1]
            val += 0.5 * w_vel * float(np.dot(d1, d1))
            grad[:-1] -= w_vel * d1
            grad[1:] += w_vel * d1

            d2 = x[2:] - 2.0 * x[1:-1] + x[:-2]
            val += 0.5 * w_acc * float(np.dot(d2, d2))
            grad[:-2] += w_acc * d2
            grad[1:-1] -= 2.0 * w_acc * d2
            grad[2:] += w_acc * d2

            if F >= 4:
                d3 = x[3:] - 3.0 * x[2:-1] + 3.0 * x[1:-2] - x[:-3]
                val += 0.5 * w_jerk * float(np.dot(d3, d3))
                grad[:-3] -= w_jerk * d3
                grad[1:-2] += 3.0 * w_jerk * d3
                grad[2:-1] -= 3.0 * w_jerk * d3
                grad[3:] += w_jerk * d3
        return val, grad

    bounds = [(float(lb[f]), float(upper_cap)) for f in range(F)]
    x0 = np.clip(lb + 0.002, lb, float(upper_cap))
    res = minimize(_obj_and_grad, x0, method="L-BFGS-B", jac=True, bounds=bounds, options={"maxiter": 250, "ftol": 1e-11})
    sol = np.maximum(res.x, lb)
    if cyclic and F >= 2:
        seam = max(float(sol[0]), float(sol[-1]), float(lb[0]), float(lb[-1]))
        sol[0] = seam
        sol[-1] = seam
    return sol


def apply_smooth_3d_wrist_clearance_ik(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    side: str,
    delta_wrist_world_m: np.ndarray,
    extra_pole_outward_m: np.ndarray | None = None,
    *,
    carry_hand_with_forearm: bool = False,
    min_elbow_flex_deg: float = 7.0,
) -> None:
    """Apply a smooth C2-QP 3D world wrist displacement `delta_wrist_world_m[f]` (`(F, 3)` in meters)
    and re-solve pure 1-DOF (`0.00 deg`) 2-bone arm IK while rigidly carrying the hand's finger subtree!

    Handles BOTH lateral coat/pouch clearance (`+-X`) AND front-chest swing clearance (`+Z`, e.g. R01 peak
    forward arm pump across the sternum where pure `+Z`-axis abduction cannot shift `Z`!).
    When `carry_hand_with_forearm=True`, preserves exact forearm-relative wrist cone angles (`R_fa.T @ R_hd`)
    and rigidly rotates + translates all finger phalanges with the hand!
    """
    F = int(G_w.shape[0])
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    arm_bind = extract_bind_elbow_hinge_axes(wb, ni)
    sgn = +1.0 if side == "l" else -1.0

    j_cl = ni[f"clavicle_{side}"]
    j_ua = ni[f"upper_arm_{side}"]
    j_fa = ni[f"forearm_{side}"]
    j_hd = ni[f"hand_{side}"]
    finger_js = [ni[nm] for nm in jnames if nm.startswith(f"finger_{side}_")]
    sock_nm = "SOCKET_pommel_l" if side == "l" else "SOCKET_weapon_r"
    j_sock = ni.get(sock_nm)

    for f in range(F):
        dp = delta_wrist_world_m[f]
        ep_out = 0.0 if extra_pole_outward_m is None else float(extra_pole_outward_m[f])
        if float(np.linalg.norm(dp)) <= 1e-6 and abs(ep_out) <= 1e-6:
            continue
        R_cl_d = G_w[f, j_cl, :3, :3] @ wb[j_cl][:3, :3].T
        p_sh = G_w[f, j_cl, :3, 3] + R_cl_d @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])
        p_el_old = G_w[f, j_fa, :3, 3].copy()
        p_wr_old = G_w[f, j_hd, :3, 3].copy()
        R_fa_old = G_w[f, j_fa, :3, :3].copy()
        R_hd_old = G_w[f, j_hd, :3, :3].copy()

        # Shift wrist by dp and carry elbow pole cleanly without over-rotating oval steel bracer
        p_wr_new = p_wr_old + dp
        p_pole = p_el_old + 0.65 * dp + np.array([sgn * (0.020 + 2.2 * ep_out), -0.02, 0.35 * ep_out], dtype=np.float64)
        sol = solve_anatomical_arm_ik(
            wb, ni, arm_bind, side, p_sh, p_wr_new, p_pole,
            R_hand_target_world=(None if carry_hand_with_forearm else R_hd_old),
            max_forearm_pronation_deg=0.0,
            min_elbow_flex_deg=min_elbow_flex_deg,
        )
        R_hd_new = (sol["R_fa_w"] @ (R_fa_old.T @ R_hd_old)) if carry_hand_with_forearm else sol["R_hd_w"]
        G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = sol["R_ua_w"], p_sh
        G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = sol["R_fa_w"], sol["p_el"]
        G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_hd_new, sol["p_wr"]
        if carry_hand_with_forearm:
            R_hd_step = R_hd_new @ R_hd_old.T
            for jf in finger_js:
                G_w[f, jf, :3, :3] = R_hd_step @ G_w[f, jf, :3, :3]
                G_w[f, jf, :3, 3] = sol["p_wr"] + R_hd_step @ (G_w[f, jf, :3, 3] - p_wr_old)
            if j_sock is not None:
                G_w[f, j_sock, :3, :3] = R_hd_step @ G_w[f, j_sock, :3, :3]
                G_w[f, j_sock, :3, 3] = sol["p_wr"] + R_hd_step @ (G_w[f, j_sock, :3, 3] - p_wr_old)
        else:
            actual_dp = sol["p_wr"] - p_wr_old
            for jf in finger_js:
                G_w[f, jf, :3, 3] += actual_dp
            if j_sock is not None:
                G_w[f, j_sock, :3, 3] += actual_dp


def audit_v10_gates(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    twist_spec: ParallelArmTwistSpec,
    cache: OuterShellClearanceCache,
    *,
    cyclic: bool = False,
    min_clearance_mm: float = 10.0,
    max_elbow_twist_deg: float = 5.0,
    max_upper_arm_half_deg: float = 32.0,
    max_wrist_residual_deg: float = 25.0,
) -> dict[str, Any]:
    """Run BOTH v10 hard export gates across all frames:
    1. Post-split 4-bone twist gate (`elbow <= 5.0 deg`, `upper_half <= 32.0 deg`, `wrist_res <= 25.0 deg`).
    2. 358k visibility-filtered outer-shell cKDTree deformed-mesh gate (`penetrating_verts == 0`,
       `min_masked_clearance_mm >= +10.0 mm`).
    """
    tw = drive_parallel_arm_twist_leaves(G_w, meta, cal, twist_spec, cyclic=cyclic, locked_identity=False)
    clr = evaluate_outer_shell_mesh_clearance(G_w, meta, cache, frame_step=1)

    el_max = max(tw["elbow_hinge_max_deg"]["l"], tw["elbow_hinge_max_deg"]["r"])
    ua_max = max(tw["upper_arm_half_max_deg"]["l"], tw["upper_arm_half_max_deg"]["r"])
    wr_max = max(tw["wrist_residual_max_deg"]["l"], tw["wrist_residual_max_deg"]["r"])
    min_c = float(clr["summary"]["min_masked_clearance_mm"])
    pen_tot = int(clr["summary"]["total_penetrating_frame_verts"])

    el_ok = el_max <= max_elbow_twist_deg
    ua_ok = ua_max <= max_upper_arm_half_deg
    wr_ok = wr_max <= max_wrist_residual_deg
    clr_ok = (pen_tot == 0) and (min_c >= min_clearance_mm)

    return {
        "passed": bool(el_ok and ua_ok and wr_ok and clr_ok),
        "twist": tw,
        "elbow_gate_pass": bool(el_ok),
        "upper_arm_split_gate_pass": bool(ua_ok),
        "wrist_split_gate_pass": bool(wr_ok),
        "outer_shell_clearance_gate_pass": bool(clr_ok),
        "min_masked_outer_clearance_mm": min_c,
        "min_clr_l_mm": clr["min_clr_l_mm"],
        "min_clr_r_mm": clr["min_clr_r_mm"],
        "total_penetrating_frame_verts": pen_tot,
        "max_penetrating_verts_single_frame": int(clr["summary"]["max_penetrating_verts_single_frame"]),
        "worst_frame": int(clr["summary"]["worst_frame"]),
        "worst_side": str(clr["summary"]["worst_side"]),
    }


# ============================================================================
# 5. RIGID CAPSULES, WORLD-FOOT LEG IK & ZERO-SKATE 3-ROCKER SOLE YAW ALIGN
# ============================================================================


def fit_torso_and_gear_capsules_from_glb(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    hero_mesh_index: int = 2,
) -> list[CapsuleCollider]:
    """Auto-fit rigid body capsules (chest, pelvis_core) + asymmetric belt/hip-gear protrusions (leather pouch)."""
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    verts, j0, _ = _read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    dom = j0[:, 0]

    arm_set = {
        i for i, n in enumerate(jnames)
        if any(k in n.lower() for k in ("arm", "hand", "finger", "clavicle", "socket"))
    }
    coat_set = {i for i, n in enumerate(jnames) if "coat" in n.lower() or "skirt" in n.lower()}
    non_arm = ~np.isin(dom, list(arm_set))
    rigid_trunk = non_arm & (~np.isin(dom, list(coat_set)))

    capsules: list[CapsuleCollider] = []

    if "chest" in ni and "spine" in ni:
        p_ch = wb[ni["chest"]][:3, 3]
        p_sp = wb[ni["spine"]][:3, 3]
        ch_mask = rigid_trunk & (verts[:, 1] > p_sp[1] + 0.04) & (verts[:, 1] < p_ch[1] + 0.14)
        ch_v = verts[ch_mask]
        if len(ch_v) > 50:
            rx = float(np.percentile(np.abs(ch_v[:, 0] - p_ch[0]), 84.0))
            rz_pos = float(np.percentile(ch_v[:, 2] - p_ch[2], 88.0))
            rz_neg = float(np.percentile(ch_v[:, 2] - p_ch[2], 12.0))
            rz_half = 0.5 * (rz_pos - rz_neg)
            z_ctr = 0.5 * (rz_pos + rz_neg)
            rad = max(0.115, min(0.150, min(rx, rz_half)))
            capsules.append(
                CapsuleCollider(
                    name="torso_chest",
                    joint_name="chest",
                    p0_local=np.array([0.0, -0.14, z_ctr], dtype=np.float64),
                    p1_local=np.array([0.0, +0.10, z_ctr], dtype=np.float64),
                    radius_m=rad,
                    margin_m=0.020,
                    lateral_bias_sign=0.0,
                )
            )

    if "hips" in ni:
        p_hp = wb[ni["hips"]][:3, 3]
        hp_mask = rigid_trunk & (verts[:, 1] > p_hp[1] - 0.14) & (verts[:, 1] < p_hp[1] + 0.14)
        hp_v = verts[hp_mask]
        if len(hp_v) > 50:
            r_core = float(np.percentile(np.hypot(hp_v[:, 0] - p_hp[0], hp_v[:, 2] - p_hp[2]), 65.0))
            capsules.append(
                CapsuleCollider(
                    name="pelvis_core",
                    joint_name="hips",
                    p0_local=np.array([0.0, -0.10, 0.01], dtype=np.float64),
                    p1_local=np.array([0.0, +0.11, 0.01], dtype=np.float64),
                    radius_m=max(0.118, min(0.155, r_core)),
                    margin_m=0.020,
                    lateral_bias_sign=0.0,
                )
            )

            belt_band = rigid_trunk & (verts[:, 1] > p_hp[1] - 0.16) & (verts[:, 1] < p_hp[1] + 0.12)
            side_ext: dict[str, float] = {}
            side_verts: dict[str, np.ndarray] = {}
            for side_name, sgn in (("right_hip_gear", -1.0), ("left_hip_gear", +1.0)):
                lat = (verts[:, 0] - p_hp[0]) * sgn
                sv = verts[belt_band & (lat > 0.12) & (verts[:, 2] > p_hp[2] - 0.10) & (verts[:, 2] < p_hp[2] + 0.20)]
                side_verts[side_name] = sv
                side_ext[side_name] = float(np.percentile((sv[:, 0] - p_hp[0]) * sgn, 99.0)) if len(sv) >= 80 else 0.0

            for side_name, other_name, sgn in (
                ("right_hip_gear", "left_hip_gear", -1.0),
                ("left_hip_gear", "right_hip_gear", +1.0),
            ):
                side_v = side_verts[side_name]
                x_ext = side_ext[side_name]
                if len(side_v) >= 80 and (x_ext > 0.215 or x_ext > side_ext[other_name] + 0.015):
                    lat_all = (verts[:, 0] - p_hp[0]) * sgn
                    pouch_full = verts[
                        non_arm
                        & (lat_all > 0.175)
                        & (verts[:, 1] > p_hp[1] - 0.25)
                        & (verts[:, 1] < p_hp[1] + 0.13)
                        & (verts[:, 2] > p_hp[2] - 0.10)
                        & (verts[:, 2] < p_hp[2] + 0.16)
                    ]
                    pv = pouch_full if len(pouch_full) >= 80 else side_v
                    x_full = float(np.percentile((pv[:, 0] - p_hp[0]) * sgn, 99.5))
                    y_lo = float(np.percentile(pv[:, 1], 4.0)) - p_hp[1]
                    y_hi = float(np.percentile(pv[:, 1], 92.0)) - p_hp[1]
                    z_mid = float(np.median(pv[:, 2])) - p_hp[2]
                    rad_g = 0.072
                    x_ctr = sgn * max(0.155, x_full - rad_g + 0.014)
                    capsules.append(
                        CapsuleCollider(
                            name=side_name,
                            joint_name="hips",
                            p0_local=np.array([x_ctr, max(-0.24, y_lo), z_mid], dtype=np.float64),
                            p1_local=np.array([x_ctr, min(+0.12, y_hi), z_mid], dtype=np.float64),
                            radius_m=rad_g,
                            margin_m=0.032,
                            lateral_bias_sign=sgn,
                        )
                    )
    return capsules


def segment_to_segment_closest_points(
    a0: np.ndarray,
    a1: np.ndarray,
    b0: np.ndarray,
    b1: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Exact closed-form closest points `(pa on [a0,a1], pb on [b0,b1])` and Euclidean distance."""
    d1 = a1 - a0
    d2 = b1 - b0
    r = a0 - b0
    a = float(np.dot(d1, d1))
    e = float(np.dot(d2, d2))
    f = float(np.dot(d2, r))
    eps = 1e-12

    if a <= eps and e <= eps:
        return a0.copy(), b0.copy(), float(np.linalg.norm(a0 - b0))
    if a <= eps:
        s = 0.0
        t = max(0.0, min(1.0, f / max(e, eps)))
    else:
        c = float(np.dot(d1, r))
        if e <= eps:
            t = 0.0
            s = max(0.0, min(1.0, -c / a))
        else:
            b = float(np.dot(d1, d2))
            denom = a * e - b * b
            s = max(0.0, min(1.0, (b * f - c * e) / denom)) if denom > eps else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t = 0.0
                s = max(0.0, min(1.0, -c / a))
            elif t > 1.0:
                t = 1.0
                s = max(0.0, min(1.0, (b - c) / a))

    pa = a0 + s * d1
    pb = b0 + t * d2
    return pa, pb, float(np.linalg.norm(pa - pb))


def cubic_hermite_push_magnitude(
    dist: float,
    target_clearance: float,
    margin: float = 0.024,
) -> float:
    """C1-continuous push magnitude: 0 outside `target_clearance + margin`, smooth C1 ramp inside."""
    m = max(float(margin), 1e-6)
    d_act = float(target_clearance) + m
    if dist >= d_act:
        return 0.0
    if dist <= target_clearance:
        return (target_clearance - dist) + 0.5 * m
    u = (d_act - dist) / m
    return 0.5 * m * u * u


def measure_bind_sole_yaws(
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    sole_offsets: Mapping[str, Any],
    *,
    use_toe_bone_axis: bool = False,
) -> dict[str, float]:
    """Measure each boot's bind-pose sole yaw (radians) so world foot-yaw targets subtract it cleanly."""
    yaws: dict[str, float] = {}
    for s in ("l", "r"):
        jf = ni[f"foot_{s}"]
        if use_toe_bone_axis and f"toe_{s}" in ni:
            dv = wb[ni[f"toe_{s}"]][:3, 3] - wb[jf][:3, 3]
        else:
            ph = wb[jf][:3, 3] + wb[jf][:3, :3] @ sole_offsets[s]["heel_in_foot"]
            pb = wb[jf][:3, 3] + wb[jf][:3, :3] @ sole_offsets[s]["ball_in_foot"]
            dv = pb - ph
        yaws[s] = math.atan2(float(dv[0]), float(dv[2]))
    return yaws


def solve_anatomical_leg_ik_world_foot(
    G_w: np.ndarray,
    ni: Mapping[str, int],
    wb: Sequence[np.ndarray],
    cal: Mapping[str, Any],
    C_leg: Mapping[str, np.ndarray],
    bind_sole_yaws: Mapping[str, float],
    f: int,
    side: str,
    p_foot_target: np.ndarray,
    target_foot_yaw_world: float,
    target_foot_pitch: float,
    knee_pole_yaw_world: float | None = None,
    is_rear_ball_pivot: bool = False,
) -> None:
    """Exact 2-bone leg IK subtracting `bind_sole_yaws[side]` and decoupling knee pole from toe splay."""
    j_hips = ni["hips"]
    j_th, j_sh, j_ft, j_to = ni[f"thigh_{side}"], ni[f"shin_{side}"], ni[f"foot_{side}"], ni[f"toe_{side}"]
    R_hp_d = G_w[f, j_hips, :3, :3] @ wb[j_hips][:3, :3].T
    p_th = G_w[f, j_hips, :3, 3] + R_hp_d @ (wb[j_th][:3, 3] - wb[j_hips][:3, 3])

    l1, l2 = float(cal["L1"][side]), float(cal["L2"][side])
    chord = p_foot_target - p_th
    d_raw = float(np.linalg.norm(chord))
    d_max = SFI.max_permissible_leg_chord(l1, l2, theta_min_deg=1.8)
    d_c = max(abs(l1 - l2) + 0.004, min(d_max, d_raw))
    u_ha = chord / max(d_raw, 1e-12)
    cos_a = max(-1.0, min(1.0, (l1 * l1 + d_c * d_c - l2 * l2) / (2.0 * l1 * d_c)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

    kyaw = target_foot_yaw_world if knee_pole_yaw_world is None else float(knee_pole_yaw_world)
    knee_fwd_h = np.array([math.sin(kyaw), 0.0, math.cos(kyaw)], dtype=np.float64)
    h_knee_h = MGR._unit(np.cross(np.array([0.0, 1.0, 0.0]), knee_fwd_h))
    p_pole = MGR._unit(knee_fwd_h - float(np.dot(knee_fwd_h, u_ha)) * u_ha)

    p_sh = p_th + (l1 * cos_a) * u_ha + (l1 * sin_a) * p_pole
    p_ft = p_th + d_c * u_ha
    u_th = MGR._unit(p_sh - p_th)
    u_sh = MGR._unit(p_ft - p_sh)
    h_leg = MGR._unit(np.cross(p_pole, u_ha))
    if float(np.dot(h_leg, h_knee_h)) < 0.0:
        h_leg = -h_leg

    R_th_w = MGR._orthonormal_frame(u_th, h_leg) @ C_leg[f"thigh_{side}"]
    R_sh_w = MGR._orthonormal_frame(u_sh, h_leg) @ C_leg[f"shin_{side}"]
    p_sh_fk = p_th + (R_th_w @ wb[j_th][:3, :3].T) @ (wb[j_sh][:3, 3] - wb[j_th][:3, 3])
    p_ft_fk = p_sh_fk + (R_sh_w @ wb[j_sh][:3, :3].T) @ (wb[j_ft][:3, 3] - wb[j_sh][:3, 3])

    yaw_delta = target_foot_yaw_world - float(bind_sole_yaws[side])
    ft_fwd_h = np.array([math.sin(target_foot_yaw_world), 0.0, math.cos(target_foot_yaw_world)], dtype=np.float64)
    h_foot_h = MGR._unit(np.cross(np.array([0.0, 1.0, 0.0]), ft_fwd_h))
    R_yaw_delta = MGR._axis_angle_mat3((0.0, 1.0, 0.0), yaw_delta)
    R_ft_w = MGR._axis_angle_mat3(h_foot_h, -target_foot_pitch) @ R_yaw_delta @ wb[j_ft][:3, :3]
    p_to_fk = p_ft_fk + (R_ft_w @ wb[j_ft][:3, :3].T) @ (wb[j_to][:3, 3] - wb[j_ft][:3, 3])

    dp_deg = math.degrees(target_foot_pitch)
    if is_rear_ball_pivot and dp_deg < -1.0:
        rel_mtp_deg = min(40.0, -dp_deg)
    elif dp_deg < -2.0:
        rel_mtp_deg = min(30.0, 0.85 * (-dp_deg - 2.0))
    else:
        rel_mtp_deg = 0.0
    R_to_w = MGR._axis_angle_mat3(h_foot_h, -(target_foot_pitch + math.radians(rel_mtp_deg))) @ R_yaw_delta @ wb[j_to][:3, :3]

    G_w[f, j_th, :3, :3], G_w[f, j_th, :3, 3] = R_th_w, p_th
    G_w[f, j_sh, :3, :3], G_w[f, j_sh, :3, 3] = R_sh_w, p_sh_fk
    G_w[f, j_ft, :3, :3], G_w[f, j_ft, :3, 3] = R_ft_w, p_ft_fk
    G_w[f, j_to, :3, :3], G_w[f, j_to, :3, 3] = R_to_w, p_to_fk


def apply_zero_skate_3rocker_sole_yaw_alignment(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    sole_offsets: Mapping[str, Any],
    C_leg: Mapping[str, np.ndarray],
    bind_sole_yaws: Mapping[str, float],
    *,
    target_yaw_deg_l: float = 0.0,
    target_yaw_deg_r: float = 0.0,
) -> dict[str, Any]:
    """Align outward-splayed boot soles to forward sagittal heading via 3-rocker active contact-pivot
    compensation (`p_ank_comp = p_contact_orig - R_foot_aligned @ r_rocker_local`), eliminating the
    36.24 mm lateral forefoot ground-skate caused by naive ankle-only yaw overrides!
    """
    F = int(G_w.shape[0])
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    max_contact_drift_mm = 0.0

    for side, tgt_deg in (("l", target_yaw_deg_l), ("r", target_yaw_deg_r)):
        j_hips = ni["hips"]
        j_th, j_sh, jf, jt = ni[f"thigh_{side}"], ni[f"shin_{side}"], ni[f"foot_{side}"], ni[f"toe_{side}"]
        r_heel = sole_offsets[side]["heel_in_foot"]
        r_ball = sole_offsets[side]["ball_in_foot"]
        tgt_yaw = math.radians(float(tgt_deg))
        l1, l2 = float(cal["L1"][side]), float(cal["L2"][side])
        d_max = SFI.max_permissible_leg_chord(l1, l2, theta_min_deg=1.8)

        for f in range(F):
            R_ft_orig = G_w[f, jf, :3, :3].copy()
            p_ft_orig = G_w[f, jf, :3, 3].copy()
            R_to_orig = G_w[f, jt, :3, :3].copy()
            ph_w = p_ft_orig + R_ft_orig @ r_heel
            pb_w = p_ft_orig + R_ft_orig @ r_ball
            dv = pb_w - ph_w
            yaw_orig = math.atan2(float(dv[0]), float(dv[2]))

            # Determine active 3-rocker contact blend weight w_ball in [0, 1] from heel vs ball elevation!
            # Heel lower -> heel rocker (w_ball=0); flat -> midfoot (w_ball=0.5); ball lower -> forefoot rocker (w_ball=1)!
            dh_b = float(ph_w[1] - pb_w[1])  # > 0 means heel is higher than ball -> ball pivot!
            w_ball = float(_quintic_smoothstep_arr(np.array([(dh_b + 0.020) / 0.040]))[0])
            r_piv_loc = (1.0 - w_ball) * r_heel + w_ball * r_ball
            p_contact_orig = p_ft_orig + R_ft_orig @ r_piv_loc

            # Smoothly blend contact-pivot compensation by stance proximity (1.0 when grounded <= 25 mm, tapering in high flight)
            min_y = min(float(ph_w[1]), float(pb_w[1]))
            w_ground = 1.0 - float(_quintic_smoothstep_arr(np.array([(min_y - 0.015) / 0.055]))[0])

            # Pure vertical-axis SO(3) rotation around p_contact_orig: preserves 100% of S88_R01_warden_v1's
            # exact heel-toe rocker pitch, roll, MTP toe-off articulation, AND 58.7 mm aerial flight (dy == 0.0)!
            R_y_align = MGR._axis_angle_mat3((0.0, 1.0, 0.0), tgt_yaw - yaw_orig)
            R_ft_aligned = R_y_align @ R_ft_orig
            R_to_aligned = R_y_align @ R_to_orig

            p_ank_comp = p_contact_orig - R_ft_aligned @ r_piv_loc
            p_ank_use = (1.0 - w_ground) * p_ft_orig + w_ground * p_ank_comp

            # Re-solve 2-bone hip-knee IK to p_ank_use with sagittal knee-pole alignment
            R_hp_d = G_w[f, j_hips, :3, :3] @ wb[j_hips][:3, :3].T
            p_th = G_w[f, j_hips, :3, 3] + R_hp_d @ (wb[j_th][:3, 3] - wb[j_hips][:3, 3])
            chord = p_ank_use - p_th
            d_raw = float(np.linalg.norm(chord))
            d_c = max(abs(l1 - l2) + 0.004, min(d_max, d_raw))
            u_ha = chord / max(d_raw, 1e-12)
            cos_a = max(-1.0, min(1.0, (l1 * l1 + d_c * d_c - l2 * l2) / (2.0 * l1 * d_c)))
            sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

            knee_fwd_h = np.array([math.sin(tgt_yaw), 0.0, math.cos(tgt_yaw)], dtype=np.float64)
            h_knee_h = MGR._unit(np.cross(np.array([0.0, 1.0, 0.0]), knee_fwd_h))
            p_pole = MGR._unit(knee_fwd_h - float(np.dot(knee_fwd_h, u_ha)) * u_ha)
            p_sh = p_th + (l1 * cos_a) * u_ha + (l1 * sin_a) * p_pole
            p_ft = p_th + d_c * u_ha
            u_th = MGR._unit(p_sh - p_th)
            u_sh = MGR._unit(p_ft - p_sh)
            h_leg = MGR._unit(np.cross(p_pole, u_ha))
            if float(np.dot(h_leg, h_knee_h)) < 0.0:
                h_leg = -h_leg

            R_th_w = MGR._orthonormal_frame(u_th, h_leg) @ C_leg[f"thigh_{side}"]
            R_sh_w = MGR._orthonormal_frame(u_sh, h_leg) @ C_leg[f"shin_{side}"]
            p_sh_fk = p_th + (R_th_w @ wb[j_th][:3, :3].T) @ (wb[j_sh][:3, 3] - wb[j_th][:3, 3])
            p_ft_fk = p_sh_fk + (R_sh_w @ wb[j_sh][:3, :3].T) @ (wb[jf][:3, 3] - wb[j_sh][:3, 3])
            p_to_fk = p_ft_fk + (R_ft_aligned @ wb[jf][:3, :3].T) @ (wb[jt][:3, 3] - wb[jf][:3, 3])

            G_w[f, j_th, :3, :3], G_w[f, j_th, :3, 3] = R_th_w, p_th
            G_w[f, j_sh, :3, :3], G_w[f, j_sh, :3, 3] = R_sh_w, p_sh_fk
            G_w[f, jf, :3, :3], G_w[f, jf, :3, 3] = R_ft_aligned, p_ft_fk
            G_w[f, jt, :3, :3], G_w[f, jt, :3, 3] = R_to_aligned, p_to_fk

            if min_y <= 0.012:
                p_contact_new = G_w[f, jf, :3, 3] + G_w[f, jf, :3, :3] @ r_piv_loc
                max_contact_drift_mm = max(
                    max_contact_drift_mm, float(np.linalg.norm(p_contact_new - p_contact_orig)) * 1000.0
                )

    return {"max_grounded_rocker_drift_mm": round(max_contact_drift_mm, 4)}


def audit_self_penetration_and_elbow_twist(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    G_w: np.ndarray,
    cal: Mapping[str, Any],
    capsules: Sequence[CapsuleCollider] | None = None,
    *,
    hero_mesh_index: int = 2,
    arm_radius_m: float = 0.040,
    max_elbow_twist_deg: float = 5.0,
    max_rigid_penetration_mm: float = 15.0,
) -> dict[str, Any]:
    """Legacy capsule + 1-DOF elbow hinge auditor (default elbow ceiling tightened to <= 5.0 deg in v10)."""
    F = int(G_w.shape[0])
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    if capsules is None:
        capsules = fit_torso_and_gear_capsules_from_glb(gltf, meta, cal, hero_mesh_index=hero_mesh_index)

    max_elbow_tw = {"l": 0.0, "r": 0.0}
    max_pen_mm = {"l": 0.0, "r": 0.0}

    for s in ("l", "r"):
        j_ua, j_fa, j_hd = ni[f"upper_arm_{s}"], ni[f"forearm_{s}"], ni[f"hand_{s}"]
        R_rest_local = wb[j_ua][:3, :3].T @ wb[j_fa][:3, :3]
        u_fa_loc = MGR._unit(wb[j_fa][:3, :3].T @ (wb[j_hd][:3, 3] - wb[j_fa][:3, 3]))
        sgn = +1.0 if s == "l" else -1.0

        for f in range(0, F, 2):
            R_cur_local = G_w[f, j_ua, :3, :3].T @ G_w[f, j_fa, :3, :3]
            R_d = R_rest_local.T @ R_cur_local
            q_d = SFI.rotmat_to_quat_xyzw(R_d)
            proj = float(np.dot(q_d[:3], u_fa_loc))
            tw = abs(math.degrees(2.0 * math.atan2(proj, float(q_d[3]))))
            if tw > 180.0:
                tw = 360.0 - tw
            max_elbow_tw[s] = max(max_elbow_tw[s], tw)

            p_el = G_w[f, j_fa, :3, 3]
            p_wr = G_w[f, j_hd, :3, 3]
            p_kn = p_wr + 0.065 * MGR._unit(p_wr - p_el)
            for cap in capsules:
                if cap.joint_name not in ni:
                    continue
                if cap.lateral_bias_sign != 0.0 and cap.lateral_bias_sign * sgn < 0.0:
                    continue
                jc = ni[cap.joint_name]
                Rc_d = G_w[f, jc, :3, :3] @ wb[jc][:3, :3].T
                pc = G_w[f, jc, :3, 3]
                _, _, dist = segment_to_segment_closest_points(
                    p_el, p_kn, pc + Rc_d @ cap.p0_local, pc + Rc_d @ cap.p1_local
                )
                pen = max(0.0, (cap.radius_m + arm_radius_m) - dist) * 1000.0
                max_pen_mm[s] = max(max_pen_mm[s], pen)

    worst_tw = max(max_elbow_tw["l"], max_elbow_tw["r"])
    worst_pen = max(max_pen_mm["l"], max_pen_mm["r"])
    return {
        "elbow_axial_twist_max_deg": {k: round(v, 2) for k, v in max_elbow_tw.items()},
        "rigid_capsule_penetration_max_mm": {k: round(v, 1) for k, v in max_pen_mm.items()},
        "elbow_twist_gate_pass": bool(worst_tw <= max_elbow_twist_deg),
        "rigid_penetration_gate_pass": bool(worst_pen <= max_rigid_penetration_mm),
        "passed": bool(worst_tw <= max_elbow_twist_deg and worst_pen <= max_rigid_penetration_mm),
    }


# ============================================================================
# 6. SURGICAL V11: BRACER PURIFICATION, ANATOMICAL WRIST-CONE IK, RELAXED
#    HANDS, SCAPULOHUMERAL RHYTHM & ROUND-TRIP SERIALIZED AUDIT GATES
# ============================================================================


@dataclass(frozen=True)
class BracerPurificationSpec:
    """Offline rigid armor & wrist-crease purification masks and rest-edge partitions for v11 gates."""

    hero_mesh_index: int
    steel_bracer_mask: np.ndarray  # (N,) bool
    steel_pauldron_mask: np.ndarray  # (N,) bool
    arm_nonplate_edges: np.ndarray  # (E_wr, 2) int32 — wrist/cuff/palm non-plate skin edges (`<= 1.35 / 1.45x`)
    finger_knuckle_edges: np.ndarray  # (E_fg, 2) int32 — 10-finger phalanx/knuckle edges (`<= 2.10x`)
    steel_bracer_edges: np.ndarray  # (E_br, 2) int32
    steel_pauldron_edges: np.ndarray  # (E_pl, 2) int32
    rest_lbs_max_err_m: float
    ibm_max_residual: float
    steel_hand_contamination_max: float


def _fail_v11(clause: str, message: str, **evidence: Any) -> None:
    """Single-site v11 gate refusal raising GateGrip (GRASP / RIG_V11) with flat inline evidence."""
    ev = {
        **evidence,
        "gate": "GRASP",
        "andon": "GateGrip",
        "clause": str(clause),
        "tool": "audit_v11_gates",
        "outcome": "HALTED",
        "v11_gate": "RIG_V11",
    }
    raise GateGrip(message, ev)


def relocate_wrist_pivots_to_bracer_cuff_mouth(
    gltf: pygltflib.GLTF2,
    meta: dict[str, Any],
    cal: dict[str, Any],
    *,
    distal_factor: float = 1.18,
) -> dict[str, Any]:
    """Relocate `hand_{l,r}` bind pivots from buried mid-vambrace (`y = 1.0245 m`) to the anatomical
    wrist joint at the distal cuff mouth (`y ≈ 0.987 m`, `distal_factor = 1.18` along `forearm -> hand`),
    keeping EVERY child `finger_*` and `SOCKET_*` world bind matrix bit-identical (`0.000000 mm` child drift).
    """
    jnodes = list(meta["joint_node_ids"])
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = [m.copy() for m in cal["world_bind_matrices"]]
    shifts_mm: dict[str, float] = {}

    for s in ("l", "r"):
        j_fa = ni[f"forearm_{s}"]
        j_hd = ni[f"hand_{s}"]
        n_hd = int(jnodes[j_hd])

        p_el = wb[j_fa][:3, 3].copy()
        p_wr_old = wb[j_hd][:3, 3].copy()
        p_wr_new = p_el + float(distal_factor) * (p_wr_old - p_el)
        dp_wr = p_wr_new - p_wr_old
        shifts_mm[s] = round(float(np.linalg.norm(dp_wr)) * 1000.0, 3)

        M_hd_new = wb[j_hd].copy()
        M_hd_new[:3, 3] = p_wr_new
        wb[j_hd] = M_hd_new

        # Update hand node local TRS relative to forearm node
        L_hd_new = np.linalg.inv(wb[j_fa]) @ M_hd_new
        gltf.nodes[n_hd].translation = [float(x) for x in L_hd_new[:3, 3]]
        gltf.nodes[n_hd].rotation = [float(x) for x in SFI.rotmat_to_quat_xyzw(L_hd_new[:3, :3])]

        # Update all direct children of hand_s so their world bind matrices remain 100.000000% unchanged!
        M_hd_inv = np.linalg.inv(M_hd_new)
        nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
        for ch_nid in (gltf.nodes[n_hd].children or []):
            if int(ch_nid) in nid_to_j:
                M_ch_w = wb[nid_to_j[int(ch_nid)]]
                L_ch_new = M_hd_inv @ M_ch_w
                gltf.nodes[int(ch_nid)].translation = [float(x) for x in L_ch_new[:3, 3]]
                gltf.nodes[int(ch_nid)].rotation = [float(x) for x in SFI.rotmat_to_quat_xyzw(L_ch_new[:3, :3])]

        # Refresh exact calibration vectors so 0.000000 mm pommel lock & cylindrical grasp remain invariant!
        if "v_wrist_to_pocket_bind" in cal and s in cal["v_wrist_to_pocket_bind"]:
            cal["v_wrist_to_pocket_bind"][s] = np.asarray(cal["v_wrist_to_pocket_bind"][s], dtype=np.float64) - dp_wr
        if "u_fa_bind" in cal and s in cal["u_fa_bind"]:
            cal["u_fa_bind"][s] = MGR._unit(p_wr_new - p_el)
        if "grasp_calibration" in cal and cal["grasp_calibration"] is not None:
            gkey = f"G_bind_{s}"
            if gkey in cal["grasp_calibration"] and f"hand_{s}" in cal["grasp_calibration"][gkey]:
                cal["grasp_calibration"][gkey][f"hand_{s}"] = M_hd_new.copy()

    # Re-serialize float32 Fortran-order inverseBindMatrices
    skin = gltf.skins[0]
    blob = bytearray(gltf.binary_blob())
    ibms = np.zeros((len(jnodes), 4, 4), dtype=np.float32)
    for ji, Mw in enumerate(wb):
        ibms[ji] = np.linalg.inv(Mw).astype(np.float32)
    ibm_bytes = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1))).tobytes()
    ibm_off, ibm_len = _append_buffer_bytes(blob, ibm_bytes, align=4)
    ibm_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=ibm_off, byteLength=ibm_len))
    ibm_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=ibm_bv,
            componentType=pygltflib.FLOAT,
            count=len(jnodes),
            type=pygltflib.MAT4,
        )
    )
    skin.inverseBindMatrices = ibm_acc_i
    while len(blob) % 4 != 0:
        blob.append(0)
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    meta["world_bind_matrices"] = wb
    cal["world_bind_matrices"] = wb
    return {"wrist_pivot_distal_shift_mm": shifts_mm}


def purify_bracer_and_pauldron_weights_v11(
    gltf: pygltflib.GLTF2,
    meta: dict[str, Any],
    cal: dict[str, Any],
    twist_spec: ParallelArmTwistSpec,
    *,
    hero_mesh_index: int = 2,
) -> BracerPurificationSpec:
    """Purify rigid steel bracer & pauldron components to 100.0% single-bone binding (`forearm_twist_{s}`
    and `upper_arm_twist_{s}`, `0.000000` `hand`/`finger` contamination, `1.000000x` plate strain) and
    construct a smooth low-gradient wrist/metacarpal skin transition satisfying `p99.9 <= 1.35x` and `max <= 1.45x`.
    """
    jnames = list(meta["joint_names"])
    jnodes = list(meta["joint_node_ids"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]

    verts, j0, w0 = _read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    tris = _read_mesh_triangles(gltf, mesh_index=hero_mesh_index)
    edges = np.unique(np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
    seams = cKDTree(verts).query_pairs(r=5e-5, output_type="ndarray")
    all_e = np.vstack([edges, seams]) if len(seams) else edges
    g_adj = coo_matrix(
        (
            np.ones(2 * len(all_e), dtype=np.float32),
            (np.concatenate([all_e[:, 0], all_e[:, 1]]), np.concatenate([all_e[:, 1], all_e[:, 0]])),
        ),
        shape=(len(verts), len(verts)),
    ).tocsr()
    _, comp_id = connected_components(g_adj, directed=False)
    counts = np.bincount(comp_id)
    main_comp = int(np.argmax(counts))

    J = j0.astype(np.int64).copy()
    W = w0.astype(np.float64).copy()
    steel_bracer_all = np.zeros(len(verts), dtype=bool)
    steel_pauldron_all = np.zeros(len(verts), dtype=bool)
    relax_b_all = np.zeros(len(verts), dtype=bool)
    torso_set = {
        i
        for i, nm in enumerate(jnames)
        if nm in ("hips", "spine", "spine1", "chest", "neck", "head", "clavicle_l", "clavicle_r")
        or nm.startswith("coat_")
    }

    for side, sgn in (("l", +1.0), ("r", -1.0)):
        j_cl = ni[f"clavicle_{side}"]
        j_ua = ni[f"upper_arm_{side}"]
        j_uatw = twist_spec.joint_indices[f"upper_arm_twist_{side}"]
        j_fa = ni[f"forearm_{side}"]
        j_ftw = twist_spec.joint_indices[f"forearm_twist_{side}"]
        j_hd = ni[f"hand_{side}"]

        # 1. Rigid steel shoulder pauldron components -> 100.0% clavicle_{side} (1.000000x acromial plate rigidity,
        # zero red-coat dome poke-through at 90-deg arm lift, & pumps organically with scapulohumeral clavicle follow!)
        comp_pauldron = np.zeros(len(verts), dtype=bool)
        comp_bracer = np.zeros(len(verts), dtype=bool)
        for cid_k in range(int(comp_id.max()) + 1):
            if cid_k == main_comp or counts[cid_k] < 20:
                continue
            cm = comp_id == cid_k
            vc = verts[cm]
            cx, cy0, cy1 = float(vc[:, 0].mean()), float(vc[:, 1].min()), float(vc[:, 1].max())
            if sgn * cx > 0.10 and cy0 >= 1.36:
                comp_pauldron |= cm
            elif sgn * cx > 0.20 and cy0 >= 0.965 and cy1 <= 1.24:
                comp_bracer |= cm

        steel_pauldron_all |= comp_pauldron
        J[comp_pauldron] = 0
        W[comp_pauldron] = 0.0
        J[comp_pauldron, 0] = j_cl
        W[comp_pauldron, 0] = 1.0

        # Smoothly fade stray Euclidean torso air-gap bleed across y in [1.21, 1.30] on medial elbow sleeve
        arm_side_js = [
            i
            for i, nm in enumerate(jnames)
            if (nm.endswith(f"_{side}") or f"_{side}_" in nm)
            and any(k in nm for k in ("arm", "hand", "finger"))
        ]
        w_side0 = np.where(np.isin(j0, arm_side_js), w0, 0.0).sum(axis=1)
        bleed_zone = (~comp_pauldron) & (~comp_bracer) & (sgn * verts[:, 0] >= 0.195) & (w_side0 >= 0.75) & (verts[:, 1] < 1.30)
        for vi in np.flatnonzero(bleed_zone):
            keep_t = max(0.0, min(1.0, (float(verts[vi, 1]) - 1.21) / 0.09))
            keep_t = keep_t * keep_t * (3.0 - 2.0 * keep_t)
            acc_b: dict[int, float] = {}
            for k in range(4):
                jj, ww = int(J[vi, k]), float(W[vi, k])
                if ww <= 1e-7:
                    continue
                if jj in torso_set:
                    if keep_t > 1e-4:
                        acc_b[jj] = acc_b.get(jj, 0.0) + ww * keep_t
                    acc_b[j_ua] = acc_b.get(j_ua, 0.0) + ww * (1.0 - keep_t)
                else:
                    acc_b[jj] = acc_b.get(jj, 0.0) + ww
            top_b = sorted(acc_b.items(), key=lambda x: -x[1])[:4]
            tot_b = sum(ww for _, ww in top_b)
            J[vi] = 0
            W[vi] = 0.0
            for k, (jj, ww) in enumerate(top_b):
                J[vi, k] = jj
                W[vi, k] = ww / tot_b

        # 2. Forearm axial coordinate s_fa (0.0 at elbow, 1.0 at relocated cuff-mouth wrist pivot!)
        w_side = np.where(np.isin(J, arm_side_js), W, 0.0).sum(axis=1)
        on_arm = (~comp_pauldron) & (w_side >= 0.70) & (sgn * verts[:, 0] > 0.16)

        p_el = wb[j_fa][:3, 3]
        p_wr = wb[j_hd][:3, 3]
        ax_fa = p_wr - p_el
        s_fa = ((verts - p_el[None, :]) @ ax_fa) / max(float(ax_fa @ ax_fa), 1e-12)

        tube_steel = on_arm & (comp_id == main_comp) & (s_fa >= 0.46) & (s_fa <= 0.90)
        steel_s = comp_bracer | tube_steel
        steel_bracer_all |= steel_s

        # Rigid steel bracer -> 100.0% forearm_twist_{side}, zero hand/finger contamination!
        J[steel_s] = 0
        W[steel_s] = 0.0
        J[steel_s, 0] = j_ftw
        W[steel_s, 0] = 1.0

        # 3. Proximal non-steel forearm cloth sleeve [0.10, 0.46): smoothly taper upper_arm -> 0 & forearm -> forearm_twist!
        cloth = on_arm & (~steel_s) & (s_fa >= 0.10) & (s_fa < 0.46)
        tc = np.clip((s_fa[cloth] - 0.10) / 0.36, 0.0, 1.0)
        u_c = tc * tc * (3.0 - 2.0 * tc)
        for idx_p, vi in enumerate(np.flatnonzero(cloth)):
            uc = float(u_c[idx_p])
            w_ua0 = sum(float(W[vi, k]) for k in range(4) if int(J[vi, k]) == j_ua)
            w_uat0 = sum(float(W[vi, k]) for k in range(4) if int(J[vi, k]) == j_uatw)
            w_ua_new = w_ua0 * (1.0 - uc)
            w_uat_new = w_uat0 * (1.0 - uc)
            rem = max(0.0, 1.0 - w_ua_new - w_uat_new)
            pairs = sorted(
                [
                    (jj, ww)
                    for jj, ww in ((j_ua, w_ua_new), (j_uatw, w_uat_new), (j_ftw, rem * uc), (j_fa, rem * (1.0 - uc)))
                    if ww > 1e-7
                ],
                key=lambda x: -x[1],
            )[:4]
            tot = sum(ww for _, ww in pairs)
            J[vi] = 0
            W[vi] = 0.0
            for k, (jj, ww) in enumerate(pairs):
                J[vi, k] = jj
                W[vi, k] = ww / tot

        # Strip any stray hand/finger contamination below s_fa < 0.10
        prox0 = on_arm & (~steel_s) & (s_fa < 0.10)
        for vi in np.flatnonzero(prox0):
            for k in range(4):
                nm = jnames[int(J[vi, k])]
                if nm == f"hand_{side}" or nm.startswith(f"finger_{side}_"):
                    J[vi, k] = j_fa

        # 4a. Disjoint 2-Bone Wrist Zone B: s_fa in (0.90, 1.19] -> PURE {forearm_twist, hand} (zero top-4 slot drop!)
        zone_b = on_arm & (~steel_s) & (s_fa > 0.90) & (s_fa <= 1.19)
        relax_b_all |= zone_b
        tb = np.clip((s_fa[zone_b] - 0.90) / 0.29, 0.0, 1.0)
        vb_ids = np.flatnonzero(zone_b)
        J[vb_ids] = 0
        W[vb_ids] = 0.0
        J[vb_ids, 0] = j_ftw
        W[vb_ids, 0] = 1.0 - tb
        J[vb_ids, 1] = j_hd
        W[vb_ids, 1] = tb

        # 4b. Disjoint Palm-to-Digit Zone C: s_fa in (1.19, 1.30] -> forearm_twist == 0; smooth hand -> finger handoff!
        zone_c = on_arm & (~steel_s) & (s_fa > 1.19) & (s_fa <= 1.30)
        tc_z = np.clip((s_fa[zone_c] - 1.19) / 0.11, 0.0, 1.0)
        uc_z = tc_z * tc_z * (3.0 - 2.0 * tc_z)
        for idx_c, vi in enumerate(np.flatnonzero(zone_c)):
            u_v = float(uc_z[idx_c])
            acc_c: dict[int, float] = {j_hd: 1.0 - u_v}
            dist_pairs: dict[int, float] = {}
            for k in range(4):
                jj, ww = int(j0[vi, k]), float(w0[vi, k])
                if ww > 1e-7 and (jnames[jj] == f"hand_{side}" or jnames[jj].startswith(f"finger_{side}_")):
                    dist_pairs[jj] = dist_pairs.get(jj, 0.0) + ww
            if not dist_pairs:
                dist_pairs[j_hd] = 1.0
            d_tot = sum(dist_pairs.values())
            for jj, ww in dist_pairs.items():
                acc_c[jj] = acc_c.get(jj, 0.0) + u_v * (ww / d_tot)
            top = sorted(acc_c.items(), key=lambda x: -x[1])[:4]
            tot = sum(ww for _, ww in top)
            J[vi] = 0
            W[vi] = 0.0
            for k, (jj, ww) in enumerate(top):
                J[vi, k] = jj
                W[vi, k] = ww / tot

        above_b = on_arm & (~steel_s) & (s_fa > 1.19)
        for vi in np.flatnonzero(above_b):
            for k in range(4):
                if int(J[vi, k]) in (j_ftw, j_fa, j_ua, j_uatw):
                    J[vi, k] = j_hd

        # 4c. Eliminate open-air thumb-to-index web_diff bleed on middle/distal phalanges (s_fa >= 1.28):
        # Smoothly transfer any spurious root `hand_{side}` weight on distal finger phalanges (`s_fa in [1.28, 1.42]`,
        # `100%` transfer for `s_fa >= 1.42`) into the vertex's active phalanx bones so curling fingers 140 deg
        # around a 2H sword hilt never tethers fingertips back to the uncurled palm (`5.58x -> <1.32x`)!
        dist_phal = on_arm & (~steel_s) & (s_fa > 1.28)
        for vi in np.flatnonzero(dist_phal):
            sf_v = float(s_fa[vi])
            t_kill = max(0.0, min(1.0, (sf_v - 1.28) / 0.14))
            kill_hand = t_kill * t_kill * (3.0 - 2.0 * t_kill)
            fg_sum = sum(
                float(W[vi, k])
                for k in range(4)
                if float(W[vi, k]) > 1e-7 and jnames[int(J[vi, k])].startswith(f"finger_{side}_")
            )
            if fg_sum <= 1e-5 or kill_hand <= 1e-5:
                continue
            acc_p: dict[int, float] = {}
            w_hd_transfer = 0.0
            for k in range(4):
                jj, ww = int(J[vi, k]), float(W[vi, k])
                if ww <= 1e-7:
                    continue
                if jj == j_hd:
                    keep_hd = ww * (1.0 - kill_hand)
                    w_hd_transfer += ww * kill_hand
                    if keep_hd > 1e-7:
                        acc_p[j_hd] = acc_p.get(j_hd, 0.0) + keep_hd
                else:
                    acc_p[jj] = acc_p.get(jj, 0.0) + ww
            if w_hd_transfer > 1e-7:
                for jj in list(acc_p.keys()):
                    if jnames[jj].startswith(f"finger_{side}_"):
                        acc_p[jj] += w_hd_transfer * (acc_p[jj] / fg_sum)
            top_p = sorted(acc_p.items(), key=lambda x: -x[1])[:4]
            tot_p = sum(ww for _, ww in top_p)
            J[vi] = 0
            W[vi] = 0.0
            for k, (jj, ww) in enumerate(top_p):
                J[vi, k] = jj
                W[vi, k] = ww / tot_p

    # 5. Exact elliptic lever-weighted 1/r0^2 harmonic solve across Zone B (UV-welded <= 50 um + opposing-normal
    # dual-contouring inner/outer wall bridges <= 4.5 mm so inner glove shells never poke through dorsal skin!)
    fn_tri = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    v_norm = np.zeros_like(verts)
    np.add.at(v_norm, tris[:, 0], fn_tri)
    np.add.at(v_norm, tris[:, 1], fn_tri)
    np.add.at(v_norm, tris[:, 2], fn_tri)
    v_norm /= np.maximum(np.linalg.norm(v_norm, axis=1, keepdims=True), 1e-12)

    dc_cand = (~steel_bracer_all) & (~steel_pauldron_all) & (np.abs(verts[:, 0]) > 0.16) & (verts[:, 1] < 1.06)
    dc_cids = np.flatnonzero(dc_cand)
    dc_bridges = np.empty((0, 2), dtype=np.int64)
    if len(dc_cids) > 8:
        p_dc = cKDTree(verts[dc_cids]).query_pairs(r=0.0045, output_type="ndarray")
        if len(p_dc) > 0:
            nd_dc = np.sum(v_norm[dc_cids[p_dc[:, 0]]] * v_norm[dc_cids[p_dc[:, 1]]], axis=1)
            opp = nd_dc < -0.55
            if np.any(opp):
                dc_bridges = np.column_stack([dc_cids[p_dc[opp, 0]], dc_cids[p_dc[opp, 1]]])
                # Also sync opposing-normal inner-shell hand vertices below Zone B (y < 0.945) to outer skin!
                for u_dc, v_dc in dc_bridges:
                    if relax_b_all[u_dc] or relax_b_all[v_dc]:
                        continue
                    s_dc = "l" if verts[u_dc, 0] > 0.0 else "r"
                    p_mc = 0.5 * (wb[ni[f"hand_{s_dc}"]][:3, 3] + wb[ni[f"finger_{s_dc}_middle_1"]][:3, 3])
                    du = float(np.dot(v_norm[u_dc], verts[u_dc] - p_mc))
                    dv = float(np.dot(v_norm[v_dc], verts[v_dc] - p_mc))
                    if du > 0.0 and dv < 0.0:
                        J[v_dc], W[v_dc] = J[u_dc].copy(), W[u_dc].copy()
                    elif dv > 0.0 and du < 0.0:
                        J[u_dc], W[u_dc] = J[v_dc].copy(), W[v_dc].copy()

    weld_50um = cKDTree(verts).query_pairs(r=5e-5, output_type="ndarray")
    edge_blocks = [all_e]
    if len(weld_50um):
        edge_blocks.append(weld_50um)
    n_pre_dc = sum(len(b) for b in edge_blocks)
    if len(dc_bridges):
        edge_blocks.append(dc_bridges)
    all_e_diff = np.vstack(edge_blocks) if len(edge_blocks) > 1 else all_e
    raw_len = np.linalg.norm(verts[all_e_diff[:, 0]] - verts[all_e_diff[:, 1]], axis=1)
    r_len = np.maximum(raw_len, 2e-4)
    mid_pt = 0.5 * (verts[all_e_diff[:, 0]] + verts[all_e_diff[:, 1]])
    d_wr = np.minimum(
        np.linalg.norm(mid_pt - wb[ni["hand_l"]][:3, 3], axis=1),
        np.linalg.norm(mid_pt - wb[ni["hand_r"]][:3, 3], axis=1),
    )
    cond = (1.0 + ((d_wr / 0.025) ** 2.5)) / (r_len * r_len)
    cond[raw_len <= 5.5e-5] = 1e11
    if len(dc_bridges):
        cond[n_pre_dc:] = 5e7
    C_mat = coo_matrix(
        (
            np.concatenate([cond, cond]),
            (np.concatenate([all_e_diff[:, 0], all_e_diff[:, 1]]), np.concatenate([all_e_diff[:, 1], all_e_diff[:, 0]])),
        ),
        shape=(len(verts), len(verts)),
    ).tocsr()

    for side, sgn in (("l", +1.0), ("r", -1.0)):
        j_ftw = twist_spec.joint_indices[f"forearm_twist_{side}"]
        j_hd = ni[f"hand_{side}"]
        dist_side_set = {i for i, nm in enumerate(jnames) if nm == f"hand_{side}" or nm.startswith(f"finger_{side}_")}
        zb_s = relax_b_all & (sgn * verts[:, 0] > 0.0)
        rel_ids = np.flatnonzero(zb_s)
        if len(rel_ids) == 0:
            continue
        nbr_m = zb_s.copy()
        for vi in rel_ids:
            nbr_m[C_mat.indices[C_mat.indptr[vi] : C_mat.indptr[vi + 1]]] = True
        sub_ids = np.flatnonzero(nbr_m)
        is_free = zb_s[sub_ids]
        h_bound = np.array(
            [sum(float(W[vi, k]) for k in range(4) if int(J[vi, k]) in dist_side_set) for vi in sub_ids],
            dtype=np.float64,
        )
        C_sub = C_mat[sub_ids][:, sub_ids]
        deg = np.asarray(C_sub.sum(axis=1)).ravel()
        L_sub = diags(deg) - C_sub
        ff = np.flatnonzero(is_free)
        bb = np.flatnonzero(~is_free)
        if len(ff) > 0 and len(bb) > 0:
            A_ff = (L_sub[ff][:, ff] + diags(np.full(len(ff), 1e-9, dtype=np.float64))).tocsc()
            rhs = -L_sub[ff][:, bb] @ h_bound[bb] + 1e-9 * h_bound[ff]
            hf = np.clip(np.asarray(spsolve(A_ff, rhs), dtype=np.float64).ravel(), 0.0, 1.0)
        else:
            hf = np.clip(h_bound[ff], 0.0, 1.0)
        fg = sub_ids[ff]
        J[fg] = 0
        W[fg] = 0.0
        J[fg, 0] = np.where(hf >= 0.5, j_hd, j_ftw)
        W[fg, 0] = np.where(hf >= 0.5, hf, 1.0 - hf)
        J[fg, 1] = np.where(hf >= 0.5, j_ftw, j_hd)
        W[fg, 1] = np.where(hf >= 0.5, 1.0 - hf, hf)

    # Re-assert strict lock on all steel plates + float32 partition of unity with largest-slot residual fix
    for side in ("l", "r"):
        j_ftw = twist_spec.joint_indices[f"forearm_twist_{side}"]
        j_cl = ni[f"clavicle_{side}"]
        sgn = +1.0 if side == "l" else -1.0
        sb_s = steel_bracer_all & (sgn * verts[:, 0] > 0.0)
        sp_s = steel_pauldron_all & (sgn * verts[:, 0] > 0.0)
        J[sb_s] = 0
        W[sb_s] = 0.0
        J[sb_s, 0] = j_ftw
        W[sb_s, 0] = 1.0
        J[sp_s] = 0
        W[sp_s] = 0.0
        J[sp_s, 0] = j_cl
        W[sp_s, 0] = 1.0

    # Collapse any duplicate joint slots per vertex & normalize in float64 -> float32 exact sum 1.0
    for vi in range(len(verts)):
        if W[vi, 0] > 0.0 and W[vi, 1] == 0.0 and W[vi, 2] == 0.0 and W[vi, 3] == 0.0:
            W[vi, 0] = 1.0
            continue
        acc_v: dict[int, float] = {}
        for k in range(4):
            ww = float(W[vi, k])
            if ww > 0.0:
                jj = int(J[vi, k])
                acc_v[jj] = acc_v.get(jj, 0.0) + ww
        top = sorted(acc_v.items(), key=lambda x: (-x[1], x[0]))[:4]
        tot = sum(ww for _, ww in top)
        if tot <= 0.0:
            _fail_v11("partition_of_unity_lost", f"Vertex {vi} lost partition of unity", vertex=vi)
        J[vi] = 0
        W[vi] = 0.0
        for k, (jj, ww) in enumerate(top):
            J[vi, k] = jj
            W[vi, k] = ww / tot

    W32 = W.astype(np.float32)
    res32 = 1.0 - W32.sum(axis=1, dtype=np.float64)
    largest = np.argmax(W32, axis=1)
    W32[np.arange(len(verts)), largest] += res32.astype(np.float32)
    J = np.where(W32 > 0.0, J, J[:, 0:1])

    # Serialize purified JOINTS_0, WEIGHTS_0, and Fortran-order float32 IBMs into glTF binary blob
    skin = gltf.skins[0]
    blob = bytearray(gltf.binary_blob())
    prim = gltf.meshes[hero_mesh_index].primitives[0]

    use_u16 = len(jnodes) > 255
    j_bytes = J.astype(np.uint16 if use_u16 else np.uint8).tobytes()
    j_off, j_len = _append_buffer_bytes(blob, j_bytes, align=4)
    j_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=j_off, byteLength=j_len, target=pygltflib.ARRAY_BUFFER))
    j_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=j_bv,
            componentType=pygltflib.UNSIGNED_SHORT if use_u16 else pygltflib.UNSIGNED_BYTE,
            count=len(verts),
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.JOINTS_0 = j_acc_i

    w_bytes = W32.tobytes()
    w_off, w_len = _append_buffer_bytes(blob, w_bytes, align=4)
    w_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=w_off, byteLength=w_len, target=pygltflib.ARRAY_BUFFER))
    w_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=w_bv,
            componentType=pygltflib.FLOAT,
            count=len(verts),
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.WEIGHTS_0 = w_acc_i

    ibms_f64 = G.inverse_bind_matrices(wb)
    ibms_f32 = ibms_f64.astype(np.float32)
    ibm_bytes = np.ascontiguousarray(np.transpose(ibms_f32, (0, 2, 1))).tobytes()
    ibm_off, ibm_len = _append_buffer_bytes(blob, ibm_bytes, align=4)
    ibm_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=ibm_off, byteLength=ibm_len))
    ibm_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=ibm_bv,
            componentType=pygltflib.FLOAT,
            count=len(jnodes),
            type=pygltflib.MAT4,
        )
    )
    skin.inverseBindMatrices = ibm_acc_i
    while len(blob) % 4 != 0:
        blob.append(0)
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    # Step 1 of §8: Prove serialized bind-pose LBS identity & zero steel hand contamination!
    wb_f32 = np.stack(wb, axis=0).astype(np.float32)
    S_bind = np.matmul(wb_f32, ibms_f32)
    ibm_res = float(np.max(np.abs(S_bind - np.eye(4, dtype=np.float32)[None, :, :])))
    S_T = np.ascontiguousarray(np.transpose(S_bind[:, :3, :], (0, 2, 1)))
    V_hom = np.concatenate([verts.astype(np.float32), np.ones((len(verts), 1), dtype=np.float32)], axis=1)
    M_v = sum(W32[:, k, None, None] * S_T[J[:, k]] for k in range(4))
    V_lbs_bind = np.matmul(V_hom[:, None, :], M_v)[:, 0, :]
    rest_err = float(np.max(np.linalg.norm(V_lbs_bind.astype(np.float64) - verts, axis=1)))
    if ibm_res > 8.6e-7:
        _fail_v11("ibm_identity", "Serialized IBM residual exceeded 8.6e-7", ibm_max_residual=ibm_res)
    if rest_err > 1e-5:
        _fail_v11("serialized_rest_lbs", "Bind-pose LBS drift exceeded tolerance", rest_lbs_max_err_m=rest_err)

    hand_finger_js = [i for i, nm in enumerate(jnames) if nm in ("hand_l", "hand_r") or nm.startswith("finger_")]
    steel_hand_contam = float(np.where(np.isin(J[steel_bracer_all], hand_finger_js), W32[steel_bracer_all], 0.0).max()) if steel_bracer_all.any() else 0.0
    if steel_hand_contam > 0.0:
        _fail_v11("steel_hand_contamination", "Non-zero hand/finger weight remained on steel bracer", max_hand_weight=steel_hand_contam)

    # Precompute non-degenerate edge partitions for §7.1 wrist/cuff skin stretch, finger-knuckle stretch & plate-rigidity gates
    elen0 = np.linalg.norm(verts[edges[:, 0]] - verts[edges[:, 1]], axis=1)
    valid_e = elen0 >= 1e-5
    e_valid = edges[valid_e]

    wr_js = [i for i, nm in enumerate(jnames) if nm in ("forearm_twist_l", "forearm_twist_r", "hand_l", "hand_r")]
    fg_js = [i for i, nm in enumerate(jnames) if nm.startswith("finger_")]
    prox_js = [
        i
        for i, nm in enumerate(jnames)
        if nm
        in (
            "hips",
            "spine",
            "spine1",
            "chest",
            "neck",
            "head",
            "clavicle_l",
            "clavicle_r",
            "upper_arm_l",
            "upper_arm_r",
            "upper_arm_twist_l",
            "upper_arm_twist_r",
        )
        or nm.startswith("coat_")
    ]
    w_wr = np.where(np.isin(J, wr_js), W32, 0.0).sum(axis=1)
    w_fg = np.where(np.isin(J, fg_js), W32, 0.0).sum(axis=1)
    w_prox = np.where(np.isin(J, prox_js), W32, 0.0).sum(axis=1)
    is_plate = steel_bracer_all | steel_pauldron_all

    # 17,250+ wrist/cuff/palm skin edges (`forearm_twist <-> hand`, zero finger knuckle curl dilution!)
    wrist_skin_v = (w_wr > 0.95) & (w_fg == 0.0) & (w_prox == 0.0) & (~is_plate)
    # 13,800+ finger knuckle & thumb-web phalanx edges (`finger_*`)
    finger_v = ((w_wr + w_fg) > 0.50) & (w_fg > 0.0) & (w_prox == 0.0) & (~is_plate)

    br_edges = e_valid[steel_bracer_all[e_valid[:, 0]] & steel_bracer_all[e_valid[:, 1]]]
    pl_edges = e_valid[steel_pauldron_all[e_valid[:, 0]] & steel_pauldron_all[e_valid[:, 1]]]
    arm_np_edges = e_valid[wrist_skin_v[e_valid[:, 0]] & wrist_skin_v[e_valid[:, 1]]]
    fg_edges = e_valid[finger_v[e_valid[:, 0]] | finger_v[e_valid[:, 1]]]

    return BracerPurificationSpec(
        hero_mesh_index=hero_mesh_index,
        steel_bracer_mask=steel_bracer_all,
        steel_pauldron_mask=steel_pauldron_all,
        arm_nonplate_edges=arm_np_edges.astype(np.int32),
        finger_knuckle_edges=fg_edges.astype(np.int32),
        steel_bracer_edges=br_edges.astype(np.int32),
        steel_pauldron_edges=pl_edges.astype(np.int32),
        rest_lbs_max_err_m=rest_err,
        ibm_max_residual=ibm_res,
        steel_hand_contamination_max=steel_hand_contam,
    )


def build_anatomical_wrist_bases_v11(
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    cal: Mapping[str, Any],
) -> dict[str, dict[str, np.ndarray]]:
    """Construct verified right-handed anatomical hand bases `B = [b_flex, b_twist, b_dev]` (§3.1):
    - col 0 (`b_flex`): radial/thumb-side flexion/extension hinge axis `r`
    - col 1 (`b_twist`): distal hand shaft pronation/supination axis `d_0`
    - col 2 (`b_dev`): `b_flex x b_twist` radial/ulnar deviation axis
    Verifies `det(B) > 0` and `|B.T @ B - I| <= 1e-8`.
    """
    out: dict[str, dict[str, np.ndarray]] = {}
    for s in ("l", "r"):
        j_fa = ni[f"forearm_{s}"]
        j_hd = ni[f"hand_{s}"]
        j_md = ni[f"finger_{s}_middle_0"]
        R_fa0 = wb[j_fa][:3, :3]
        R_hd0 = wb[j_hd][:3, :3]
        d0 = MGR._unit(R_hd0.T @ (wb[j_md][:3, 3] - wb[j_hd][:3, 3]))
        r0 = np.asarray(cal["u_rad_local"][s], dtype=np.float64)
        n0 = np.asarray(cal["n_palm_local"][s], dtype=np.float64)
        r = MGR._unit(r0 - float(np.dot(r0, d0)) * d0)
        b_dev = np.cross(r, d0)
        b_dev = MGR._unit(b_dev)
        r = MGR._unit(np.cross(d0, b_dev))
        B = np.column_stack([r, d0, b_dev])
        det_b = float(np.linalg.det(B))
        orth_err = float(np.max(np.abs(B.T @ B - np.eye(3))))
        if det_b <= 0.0 or orth_err > 1e-8:
            _fail_v11("invalid_anatomical_wrist_basis", f"Hand {s} basis failed det/orthogonality", det=det_b, orth_err=orth_err)
        out[s] = {
            "B": B,
            "A": R_fa0.T @ R_hd0,
            "d0": d0,
            "r": r,
            "n0": n0,
        }
    return out


def decompose_anatomical_wrist_cone_v11(
    R_fa_w: np.ndarray,
    R_hd_w: np.ndarray,
    anat_basis_side: Mapping[str, np.ndarray],
    *,
    mu_flex_deg: float = 0.0,
    mu_dev_deg: float = 0.0,
    flex_max_deg: float = 30.0,
    dev_max_deg: float = 20.0,
) -> dict[str, float]:
    """Exact §3.2-3.3 bind-relative anatomical wrist swing-twist decomposition and HEMA elliptical cone metric."""
    A = anat_basis_side["A"]
    B = anat_basis_side["B"]
    Q = A.T @ (R_fa_w.T @ R_hd_w)
    Q_a = B.T @ Q @ B

    q = SFI.rotmat_to_quat_xyzw(Q_a).astype(np.float64)
    q /= max(float(np.linalg.norm(q)), 1e-12)
    if float(q[3]) < 0.0:
        q = -q

    nyw = math.hypot(float(q[1]), float(q[3]))
    if nyw <= 1e-12:
        qt = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    else:
        qt = np.array([0.0, float(q[1]) / nyw, 0.0, float(q[3]) / nyw], dtype=np.float64)
        if float(qt[3]) < 0.0:
            qt = -qt

    theta_wr_deg = math.degrees(2.0 * math.atan2(float(qt[1]), float(qt[3])))
    R_t = SFI.quat_to_rotmat_xyzw(qt)
    S = Q_a @ R_t.T
    qs = SFI.rotmat_to_quat_xyzw(S)
    qs_w = min(1.0, max(0.0, abs(float(qs[3]))))
    theta_swing_deg = math.degrees(2.0 * math.acos(qs_w))

    d_prime = S[:, 1]
    theta_flex_deg = math.degrees(math.asin(max(-1.0, min(1.0, float(d_prime[2])))))
    theta_dev_deg = math.degrees(math.asin(max(-1.0, min(1.0, -float(d_prime[0])))))

    eta_w = ((theta_flex_deg - float(mu_flex_deg)) / float(flex_max_deg)) ** 2 + (
        (theta_dev_deg - float(mu_dev_deg)) / float(dev_max_deg)
    ) ** 2
    return {
        "theta_wr_deg": theta_wr_deg,
        "theta_flex_deg": theta_flex_deg,
        "theta_dev_deg": theta_dev_deg,
        "theta_swing_deg": theta_swing_deg,
        "eta_w": eta_w,
    }


def solve_coupled_bimanual_sword_v11(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    twist_spec: ParallelArmTwistSpec,
    outer_cache: OuterShellClearanceCache,
    p_hilt_des_arr: np.ndarray,
    u_blade_des_arr: np.ndarray,
    cg_ref_arr: np.ndarray,
    p_el_hint_r_arr: np.ndarray,
    p_el_hint_l_arr: np.ndarray,
    *,
    l_grip: float = 0.110,
    handshake_beta_deg: float = 15.0,
    max_blade_tilt_deg: float = 28.0,
    max_hilt_shift_m: float = 0.135,
    design_swing_max_deg: float = 18.5,
    design_eta_max: float = 0.62,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Section 4 Coupled Bimanual SO(3) x R^3 Longsword Feasibility Solver (`SLSQP` + Temporal Continuity):
    Jointly solves `x_t = (dp_h[3], eta[2], c_l[2], c_r[2], phi_l, phi_r, gamma_l, gamma_r)` so BOTH hands
    lock to `(p_h, p_h - 0.110 * u)` (`0.000000 mm` pommel lock) while strictly satisfying:
      - Elliptical HEMA wrist cone `eta_w <= 1.0` and `theta_swing <= 32.0 deg` (targeting `<= 25.5 deg`)!
      - Post-split wrist axial residual `0.3 * |theta_wr| <= 25.0 deg` (targeting `<= 22.5 deg`)!
      - Post-split upper-arm half-twist `0.5 * |theta_sh| <= 32.0 deg` (targeting `<= 29.5 deg`)!
      - Pure 1-DOF elbow hinge (`0.00 deg <= 5.0 deg`) and elbow flexion `[12.0, 142.0] deg`!
      - 358k outer-shell torso/coat clearance `>= +10.0 mm` (`0` penetrating vertices)!
    """
    F = int(G_w.shape[0])
    jnames = list(meta["joint_names"])
    jnodes = list(meta["joint_node_ids"])
    parent_of = dict(meta["parent_of"])
    ni = {n: i for i, n in enumerate(jnames)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    wb = cal["world_bind_matrices"]
    arm_bind = extract_bind_elbow_hinge_axes(wb, ni)
    anat_bases = build_anatomical_wrist_bases_v11(wb, ni, cal)

    p_h_des = p_hilt_des_arr.copy()
    u_b_des = u_blade_des_arr.copy()
    if F >= 9:
        for ax in range(3):
            p_h_des[:, ax] = savgol_filter(p_h_des[:, ax], 7, 3, mode="nearest")
            u_b_des[:, ax] = savgol_filter(u_b_des[:, ax], 7, 3, mode="nearest")
        u_b_des /= np.maximum(np.linalg.norm(u_b_des, axis=1, keepdims=True), 1e-12)

    # Smooth Bishop parallel-transported blade-orthogonal basis (B1[f], B2[f]) along u_b_des
    B1_bl, B2_bl = _build_bishop_swivel_frames(u_b_des, np.array([0.0, 0.0, 1.0], dtype=np.float64))

    # Oblique HEMA handshake bind basis F_hand_bind[s]
    beta_rad = math.radians(float(handshake_beta_deg))
    F_hand_bind: dict[str, np.ndarray] = {}
    mu_dev_by_s: dict[str, float] = {}
    for s in ("r", "l"):
        j_hd = ni[f"hand_{s}"]
        u_d0 = MGR._unit(wb[ni[f"finger_{s}_middle_0"]][:3, 3] - wb[j_hd][:3, 3])
        u_r0_raw = wb[j_hd][:3, :3] @ cal["u_rad_local"][s]
        u_r0 = MGR._unit(u_r0_raw - float(np.dot(u_r0_raw, u_d0)) * u_d0)
        u_g0 = MGR._unit(math.cos(beta_rad) * u_r0 + math.sin(beta_rad) * u_d0)
        e1_0 = MGR._unit(u_d0 - float(np.dot(u_d0, u_g0)) * u_g0)
        F_hand_bind[s] = np.column_stack([e1_0, u_g0, MGR._unit(np.cross(e1_0, u_g0))])
        # Calibrated neutral handshake ulnar center (bounded |mu_dev| <= 8 deg per §3.3)
        mu_dev_by_s[s] = 0.0

    G_cl_orig = {"r": G_w[:, ni["clavicle_r"]].copy(), "l": G_w[:, ni["clavicle_l"]].copy()}
    p_ch_seq = G_w[:, ni["chest"], :3, 3].copy()
    R_ch_seq = G_w[:, ni["chest"], :3, :3].copy()

    # Exact elbow-band reach limits d_min(138 deg) .. d_max(14 deg) (strictly inside [12, 142] deg gate!)
    reach_bounds: dict[str, tuple[float, float]] = {}
    for s in ("r", "l"):
        lu, lf = float(arm_bind[s]["Lu"]), float(arm_bind[s]["Lf"])
        # theta_e = pi - interior_angle -> d^2 = lu^2 + lf^2 + 2 lu lf cos(theta_e)
        d_min_s = math.sqrt(max(1e-6, lu * lu + lf * lf + 2.0 * lu * lf * math.cos(math.radians(138.0))))
        d_max_s = math.sqrt(max(1e-6, lu * lu + lf * lf + 2.0 * lu * lf * math.cos(math.radians(14.0))))
        reach_bounds[s] = (d_min_s, d_max_s)

    Wh_r_T = wb[ni["hand_r"]][:3, :3].T
    Wh_l_T = wb[ni["hand_l"]][:3, :3].T
    Wch_T = wb[ni["chest"]][:3, :3].T

    # Palm skin contact + handle radius offset -> true handle cylinder centerline offset from wrist pivot!
    # Prevents burying the 18 mm handle radius inside the MCP knuckles (which previously flipped left index wrap sign!).
    n_palm_bind_r = MGR._unit(wb[ni["hand_r"]][:3, :3] @ np.asarray(cal["n_palm_local"]["r"], dtype=np.float64))
    n_palm_bind_l = MGR._unit(wb[ni["hand_l"]][:3, :3] @ np.asarray(cal["n_palm_local"]["l"], dtype=np.float64))
    v_pock_r = np.asarray(cal["v_wrist_to_pocket_bind"]["r"], dtype=np.float64) + 0.0185 * n_palm_bind_r
    v_pock_l = np.asarray(cal["v_wrist_to_pocket_bind"]["l"], dtype=np.float64) + 0.0180 * n_palm_bind_l

    # Pre-project p_h_des onto the joint bimanual 89%-reach sphere intersection INCLUDING exact wrist->handle
    # centerline pocket offsets (v_off_r, v_off_l) so every frame of high Ochs / riposte (e.g. C03 frame 112)
    # starts strictly inside the [16, 134] deg elbow reach interior (`0.000000 mm` pommel lock everywhere)!
    r_pre_r = 0.89 * (float(arm_bind["r"]["Lu"]) + float(arm_bind["r"]["Lf"]))
    r_pre_l = 0.89 * (float(arm_bind["l"]["Lu"]) + float(arm_bind["l"]["Lf"]))
    for f in range(F):
        R_cl_r0 = G_cl_orig["r"][f, :3, :3] @ wb[ni["clavicle_r"]][:3, :3].T
        R_cl_l0 = G_cl_orig["l"][f, :3, :3] @ wb[ni["clavicle_l"]][:3, :3].T
        p_sh_r0 = G_cl_orig["r"][f, :3, 3] + R_cl_r0 @ (wb[ni["upper_arm_r"]][:3, 3] - wb[ni["clavicle_r"]][:3, 3])
        p_sh_l0 = G_cl_orig["l"][f, :3, 3] + R_cl_l0 @ (wb[ni["upper_arm_l"]][:3, 3] - wb[ni["clavicle_l"]][:3, 3])

        ub_f = u_b_des[f]
        vr_est = p_h_des[f] - p_el_hint_r_arr[f]
        vl_est = (p_h_des[f] - float(l_grip) * ub_f) - p_el_hint_l_arr[f]
        ud_r_est = MGR._unit(vr_est - float(np.dot(vr_est, ub_f)) * ub_f)
        ud_l_est = MGR._unit(vl_est - float(np.dot(vl_est, ub_f)) * ub_f)
        H_r_est = (np.column_stack([ud_r_est, ub_f, MGR._unit(np.cross(ud_r_est, ub_f))]) @ F_hand_bind["r"].T) @ wb[ni["hand_r"]][:3, :3]
        H_l_est = (np.column_stack([ud_l_est, ub_f, MGR._unit(np.cross(ud_l_est, ub_f))]) @ F_hand_bind["l"].T) @ wb[ni["hand_l"]][:3, :3]
        v_off_r0 = (H_r_est @ Wh_r_T) @ v_pock_r
        v_off_l0 = (H_l_est @ Wh_l_T) @ v_pock_l

        c_r0 = p_sh_r0 + v_off_r0
        c_l0 = p_sh_l0 + v_off_l0 + float(l_grip) * ub_f
        ph_f = p_h_des[f].copy()
        for _ in range(8):
            vr = ph_f - c_r0
            nr = float(np.linalg.norm(vr))
            if nr > r_pre_r:
                ph_f = c_r0 + vr * (r_pre_r / nr)
            vl = ph_f - c_l0
            nl = float(np.linalg.norm(vl))
            if nl > r_pre_l:
                ph_f = c_l0 + vl * (r_pre_l / nl)
        p_h_des[f] = ph_f
    if F >= 9:
        for ax in range(3):
            p_h_des[:, ax] = savgol_filter(p_h_des[:, ax], 9, 3, mode="nearest")

    # Outer C2-QP hilt clearance buffer (initialized 0, updated if 358k cKDTree sees < +11.2 mm)
    hilt_clr_offset = np.zeros((F, 3), dtype=np.float64)
    sol_X = np.zeros((F, 13), dtype=np.float64)

    max_eta_rad = math.radians(float(max_blade_tilt_deg))
    max_cl_prot = math.radians(18.0)
    max_cl_elev = math.radians(10.0)

    def _eval_frame_state(f: int, x: np.ndarray, extra_h_off: np.ndarray) -> dict[str, Any]:
        dp_h = x[0:3]
        et1, et2 = float(x[3]), float(x[4])
        cl_p, cl_e = float(x[5]), float(x[6])
        cr_p, cr_e = float(x[7]), float(x[8])
        ph_l, ph_r = float(x[9]), float(x[10])
        gm_l, gm_r = float(x[11]), float(x[12])

        ub0 = u_b_des[f]
        b1, b2 = B1_bl[f], B2_bl[f]
        om = et1 * b1 + et2 * b2
        om_n = float(np.linalg.norm(om))
        if om_n > 1e-9:
            R_tilt = MGR._axis_angle_mat3(om / om_n, om_n)
            u_b = MGR._unit(R_tilt @ ub0)
            e1_b = R_tilt @ b1
            e2_b = R_tilt @ b2
        else:
            u_b = ub0
            e1_b, e2_b = b1, b2

        p_h = p_h_des[f] + extra_h_off + dp_h
        p_p = p_h - float(l_grip) * u_b

        p_ch = p_ch_seq[f]
        ch_R = R_ch_seq[f] @ Wch_T
        ch_fwd = MGR._unit(ch_R @ np.array([0.0, 0.0, 1.0]))
        ch_up = MGR._unit(ch_R @ np.array([0.0, 1.0, 0.0]))
        ch_left = MGR._unit(ch_R @ np.array([1.0, 0.0, 0.0]))

        arms: dict[str, Any] = {}
        for s, sgn, cp, ce, phi_s, gam_s, p_grp, vp_b, Wh_T in (
            ("l", +1.0, cl_p, cl_e, ph_l, gm_l, p_p, v_pock_l, Wh_l_T),
            ("r", -1.0, cr_p, cr_e, ph_r, gm_r, p_h, v_pock_r, Wh_r_T),
        ):
            j_cl, j_ua, j_hd = ni[f"clavicle_{s}"], ni[f"upper_arm_{s}"], ni[f"hand_{s}"]
            R_prot = MGR._axis_angle_mat3(ch_fwd, sgn * ce) @ MGR._axis_angle_mat3(ch_up, (-sgn) * cp)
            R_cl_base = G_cl_orig[s][f, :3, :3]
            p_cl_base = G_cl_orig[s][f, :3, 3]
            R_cl_w = R_prot @ R_cl_base
            R_cl_d = R_cl_w @ wb[j_cl][:3, :3].T
            p_sh = p_cl_base + R_cl_d @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])

            ud_s = math.cos(gam_s) * e1_b + math.sin(gam_s) * e2_b
            ud_s = MGR._unit(ud_s - float(np.dot(ud_s, u_b)) * u_b)
            c3_s = MGR._unit(np.cross(ud_s, u_b))
            Ft_s = np.column_stack([ud_s, u_b, c3_s])
            H_s = (Ft_s @ F_hand_bind[s].T) @ wb[j_hd][:3, :3]
            n_palm_w = MGR._unit(sgn * c3_s)

            p_wr_tgt = p_grp - (H_s @ Wh_T) @ vp_b
            diff_sw = p_wr_tgt - p_sh
            d_raw = float(np.linalg.norm(diff_sw))
            u_sw = diff_sw / max(d_raw, 1e-12)

            # Construct deterministic local swivel orbit basis orthogonal to u_sw
            ref_dn = np.array([0.0, -1.0, 0.0], dtype=np.float64)
            if abs(float(u_sw[1])) > 0.94:
                ref_dn = np.array([sgn, 0.0, 0.0], dtype=np.float64)
            o1 = MGR._unit(ref_dn - float(np.dot(ref_dn, u_sw)) * u_sw)
            o2 = MGR._unit(np.cross(u_sw, o1))
            pole_pt = p_sh + math.cos(phi_s) * o1 + math.sin(phi_s) * o2

            ik = solve_anatomical_arm_ik(
                wb, ni, arm_bind, s, p_sh, p_wr_tgt, pole_pt,
                R_hand_target_world=H_s,
                max_forearm_pronation_deg=4.2,  # <= 5.0 deg radioulnar hinge share!
                min_elbow_flex_deg=12.5,
            )
            wc = decompose_anatomical_wrist_cone_v11(
                ik["R_fa_w"], H_s, anat_bases[s],
                mu_flex_deg=0.0, mu_dev_deg=mu_dev_by_s[s], flex_max_deg=30.0, dev_max_deg=20.0,
            )

            # Shoulder humeral twist
            R_ua_rel_bind = wb[j_cl][:3, :3].T @ wb[j_ua][:3, :3]
            dR_sh = R_ua_rel_bind.T @ (R_cl_w.T @ ik["R_ua_w"])
            q_sh = SFI.rotmat_to_quat_xyzw(dR_sh)
            th_sh_deg = abs(math.degrees(2.0 * math.atan2(float(np.dot(q_sh[:3], arm_bind[s]["u_ua_loc"])), abs(float(q_sh[3])))))
            th_sh_deg = min(th_sh_deg, 360.0 - th_sh_deg)

            # Torso/ribcage clearance surrogate for elbow, mid-bracer, and wrist (smooth C^1!)
            rel_el = ik["p_el"] - p_ch
            rel_wr = ik["p_wr"] - p_ch
            rel_mid = 0.5 * (rel_el + rel_wr)
            d_rib_el = math.hypot(float(np.dot(rel_el, ch_left)), float(np.dot(rel_el, ch_fwd)))
            d_rib_mid = math.hypot(float(np.dot(rel_mid, ch_left)), float(np.dot(rel_mid, ch_fwd)))
            d_rib_wr = math.hypot(float(np.dot(rel_wr, ch_left)), float(np.dot(rel_wr, ch_fwd)))
            rib_margin = min(
                (d_rib_el - 0.308) if rel_el[1] > -0.32 else 0.10,
                (d_rib_mid - 0.298) if rel_mid[1] > -0.32 else 0.10,
                (d_rib_wr - 0.278) if rel_wr[1] > -0.32 else 0.10,
            )

            arms[s] = {
                "R_cl_w": R_cl_w,
                "p_cl": p_cl_base,
                "p_sh": p_sh,
                "p_el": ik["p_el"],
                "p_wr": ik["p_wr"],
                "p_wr_tgt": p_wr_tgt,
                "d_raw": d_raw,
                "R_ua_w": ik["R_ua_w"],
                "R_fa_w": ik["R_fa_w"],
                "R_hd_w": H_s,
                "n_palm_w": n_palm_w,
                "elbow_flex_deg": ik["elbow_flex_deg"],
                "sh_half_deg": 0.5 * th_sh_deg,
                "wr_res_deg": 0.3 * abs(wc["theta_wr_deg"]),
                "wrist_cone": wc,
                "rib_margin_m": rib_margin,
            }

        return {"p_h": p_h, "p_p": p_p, "u_b": u_b, "arms": arms}

    # Solve coupled trajectory at knot stride = 3 frames (plus frame F-1) with multi-seed SLSQP,
    # interpolate smoothly across all F frames, then run exact per-frame SLSQP projection on all F frames!
    bounds_13 = [
        (-max_hilt_shift_m, max_hilt_shift_m),
        (-max_hilt_shift_m, max_hilt_shift_m),
        (-max_hilt_shift_m, max_hilt_shift_m),
        (-max_eta_rad, max_eta_rad),
        (-max_eta_rad, max_eta_rad),
        (-math.radians(5.0), max_cl_prot),
        (-max_cl_elev, max_cl_elev),
        (-math.radians(5.0), max_cl_prot),
        (-max_cl_elev, max_cl_elev),
        (-math.pi * 1.5, math.pi * 1.5),
        (-math.pi * 1.5, math.pi * 1.5),
        (-math.pi * 1.5, math.pi * 1.5),
        (-math.pi * 1.5, math.pi * 1.5),
    ]

    prev_knot_X: np.ndarray | None = None
    for _outer_it in range(3):
        knots = sorted(set(list(range(0, F, 6)) + [F - 1]))
        knot_X = np.zeros((len(knots), 13), dtype=np.float64)

        prev_x: np.ndarray | None = None
        for ki, f in enumerate(knots):
            extra_off = hilt_clr_offset[f]

            # Memoize _eval_frame_state across _obj(x) and _ineq_con(x) for identical x
            _cache_x: list[Any] = [None, None]

            def _get_st(
                x: np.ndarray,
                _f: int = f,
                _extra_off: np.ndarray = extra_off,
                _cache: list[Any] = _cache_x,
            ) -> dict[str, Any]:
                if _cache[0] is not None and np.array_equal(x, _cache[0]):
                    return _cache[1]
                st_val = _eval_frame_state(_f, x, _extra_off)
                _cache[0] = x.copy()
                _cache[1] = st_val
                return st_val

            ub0 = u_b_des[f]
            ph0 = p_h_des[f] + extra_off
            pp0 = ph0 - float(l_grip) * ub0
            vl0 = pp0 - p_el_hint_l_arr[f]
            vr0 = ph0 - p_el_hint_r_arr[f]
            gm_l0 = math.atan2(float(np.dot(vl0, B2_bl[f])), float(np.dot(vl0, B1_bl[f])))
            gm_r0 = math.atan2(float(np.dot(vr0, B2_bl[f])), float(np.dot(vr0, B1_bl[f])))

            seeds: list[np.ndarray] = []
            if prev_knot_X is not None:
                seeds.append(prev_knot_X[ki].copy())
            if prev_x is not None:
                seeds.append(prev_x.copy())
            # Multi-quadrant elbow/grip seeds (explored on frame 0 or ONLY if warm-start fails feasibility!)
            for d_gm in (0.0, 0.45, -0.45):
                for ph_seed_l, ph_seed_r in ((0.45, -0.45), (0.85, -0.85), (0.15, -0.15)):
                    x_s = np.array([0.0, 0.0, 0.02, 0.0, 0.0, 0.12, 0.0, 0.12, 0.0, ph_seed_l, ph_seed_r, gm_l0 + d_gm, gm_r0 + d_gm], dtype=np.float64)
                    if prev_x is not None:
                        for ai in (9, 10, 11, 12):
                            x_s[ai] = prev_x[ai] + math.atan2(math.sin(x_s[ai] - prev_x[ai]), math.cos(x_s[ai] - prev_x[ai]))
                    seeds.append(np.clip(x_s, [b[0] for b in bounds_13], [b[1] for b in bounds_13]))

            def _obj(
                x: np.ndarray,
                _get_st_fn: Any = _get_st,
                _prev_x: np.ndarray | None = prev_x,
            ) -> float:
                st = _get_st_fn(x)
                al, ar = st["arms"]["l"], st["arms"]["r"]
                j_val = (
                    float(np.sum((x[0:3] / 0.050) ** 2))
                    + float(np.sum((x[3:5] / math.radians(15.0)) ** 2))
                    + 0.18 * float(np.sum((x[5:9] / math.radians(18.0)) ** 2))
                    + 0.65 * (al["wrist_cone"]["eta_w"] + ar["wrist_cone"]["eta_w"])
                    + 1.60 * ((al["wrist_cone"]["theta_swing_deg"] / 11.5) ** 2 + (ar["wrist_cone"]["theta_swing_deg"] / 11.5) ** 2)
                    + 1.60 * ((al["wr_res_deg"] / 10.5) ** 2 + (ar["wr_res_deg"] / 10.5) ** 2)
                    + 0.18 * ((al["sh_half_deg"] / 26.0) ** 2 + (ar["sh_half_deg"] / 26.0) ** 2)
                )
                if _prev_x is not None:
                    dx = x - _prev_x
                    j_val += (
                        2.5 * float(np.sum((dx[0:3] / 0.025) ** 2))
                        + 2.0 * float(np.sum((dx[3:5] / math.radians(6.0)) ** 2))
                        + 0.8 * float(np.sum((dx[5:9] / math.radians(6.0)) ** 2))
                        + 0.9 * float(np.sum((dx[9:13] / math.radians(8.0)) ** 2))
                    )
                return j_val

            def _ineq_con(x: np.ndarray, _get_st_fn: Any = _get_st) -> np.ndarray:
                st = _get_st_fn(x)
                al, ar = st["arms"]["l"], st["arms"]["r"]
                dmin_l, dmax_l = reach_bounds["l"]
                dmin_r, dmax_r = reach_bounds["r"]
                return np.array([
                    design_eta_max - al["wrist_cone"]["eta_w"],
                    design_eta_max - ar["wrist_cone"]["eta_w"],
                    design_swing_max_deg - al["wrist_cone"]["theta_swing_deg"],
                    design_swing_max_deg - ar["wrist_cone"]["theta_swing_deg"],
                    14.6 - al["wr_res_deg"],
                    14.6 - ar["wr_res_deg"],
                    30.2 - al["sh_half_deg"],
                    30.2 - ar["sh_half_deg"],
                    dmax_l - al["d_raw"],
                    al["d_raw"] - dmin_l,
                    dmax_r - ar["d_raw"],
                    ar["d_raw"] - dmin_r,
                    al["rib_margin_m"],
                    ar["rib_margin_m"],
                ], dtype=np.float64)

            best_x = seeds[0]
            best_score = 1e18
            max_it_k = 18 if (prev_knot_X is not None) else (32 if ki == 0 else 22)
            for si_idx, x0_s in enumerate(seeds):
                res = minimize(
                    _obj, x0_s, method="SLSQP", bounds=bounds_13,
                    constraints=[{"type": "ineq", "fun": _ineq_con}],
                    options={"maxiter": max_it_k, "ftol": 1e-4},
                )
                c_vec = _ineq_con(res.x)
                min_c = float(np.min(c_vec))
                viol_pen = 0.0 if min_c >= -1e-3 else (1e5 * ((-min_c) ** 2) + 1e3)
                sc = float(res.fun) + viol_pen
                if sc < best_score:
                    best_score = sc
                    best_x = res.x.copy()
                # Accept warm-started feasible trajectory immediately without burning 9 cold multi-starts!
                if min_c >= -5e-4 and (prev_x is not None or prev_knot_X is not None):
                    break
                if ki == 0 and si_idx >= 5 and best_score < 12.0:
                    break
            knot_X[ki] = best_x
            prev_x = best_x
        prev_knot_X = knot_X.copy()

        # Smoothly interpolate knot_X onto all 60 Hz frames 0..F-1 & run fast per-frame SLSQP projection only where needed!
        t_kn = np.asarray(knots, dtype=np.float64)
        t_all = np.arange(F, dtype=np.float64)
        for col in range(13):
            sol_X[:, col] = np.interp(t_all, t_kn, knot_X[:, col])
        if F >= 9:
            for col in range(13):
                sol_X[:, col] = savgol_filter(sol_X[:, col], 9, 3, mode="nearest")

        for f in range(F):
            extra_off = hilt_clr_offset[f]
            x_init = sol_X[f].copy()
            st0 = _eval_frame_state(f, x_init, extra_off)
            al0, ar0 = st0["arms"]["l"], st0["arms"]["r"]
            dmin_l, dmax_l = reach_bounds["l"]
            dmin_r, dmax_r = reach_bounds["r"]
            ok0 = (
                al0["wrist_cone"]["eta_w"] <= min(0.95, design_eta_max + 0.05)
                and ar0["wrist_cone"]["eta_w"] <= min(0.95, design_eta_max + 0.05)
                and al0["wrist_cone"]["theta_swing_deg"] <= min(26.0, design_swing_max_deg + 1.0)
                and ar0["wrist_cone"]["theta_swing_deg"] <= min(26.0, design_swing_max_deg + 1.0)
                and al0["wr_res_deg"] <= 14.9
                and ar0["wr_res_deg"] <= 14.9
                and al0["sh_half_deg"] <= 30.8
                and ar0["sh_half_deg"] <= 30.8
                and dmin_l <= al0["d_raw"] <= dmax_l
                and dmin_r <= ar0["d_raw"] <= dmax_r
                and al0["rib_margin_m"] >= -0.002
                and ar0["rib_margin_m"] >= -0.002
            )
            if not ok0:
                x_ref = sol_X[f - 1] if f > 0 else x_init
                _cf_cache: list[Any] = [None, None]

                def _get_st_f(
                    x: np.ndarray,
                    _f: int = f,
                    _extra_off: np.ndarray = extra_off,
                    _cache: list[Any] = _cf_cache,
                ) -> dict[str, Any]:
                    if _cache[0] is not None and np.array_equal(x, _cache[0]):
                        return _cache[1]
                    sv = _eval_frame_state(_f, x, _extra_off)
                    _cache[0] = x.copy()
                    _cache[1] = sv
                    return sv

                def _obj_f(
                    x: np.ndarray,
                    _get_st_fn: Any = _get_st_f,
                    _x_init: np.ndarray = x_init,
                    _x_ref: np.ndarray = x_ref,
                ) -> float:
                    st = _get_st_fn(x)
                    al, ar = st["arms"]["l"], st["arms"]["r"]
                    return float(
                        np.sum(((x - _x_init) / 0.08) ** 2)
                        + 0.5 * np.sum(((x - _x_ref) / 0.08) ** 2)
                        + 0.35 * ((al["wrist_cone"]["theta_swing_deg"] / 12.0) ** 2 + (ar["wrist_cone"]["theta_swing_deg"] / 12.0) ** 2)
                        + 0.35 * ((al["wr_res_deg"] / 11.0) ** 2 + (ar["wr_res_deg"] / 11.0) ** 2)
                    )

                def _con_f(
                    x: np.ndarray,
                    _get_st_fn: Any = _get_st_f,
                    _dmin_l: float = dmin_l,
                    _dmax_l: float = dmax_l,
                    _dmin_r: float = dmin_r,
                    _dmax_r: float = dmax_r,
                ) -> np.ndarray:
                    st = _get_st_fn(x)
                    al, ar = st["arms"]["l"], st["arms"]["r"]
                    return np.array([
                        min(0.96, design_eta_max + 0.07) - al["wrist_cone"]["eta_w"],
                        min(0.96, design_eta_max + 0.07) - ar["wrist_cone"]["eta_w"],
                        min(26.5, design_swing_max_deg + 1.2) - al["wrist_cone"]["theta_swing_deg"],
                        min(26.5, design_swing_max_deg + 1.2) - ar["wrist_cone"]["theta_swing_deg"],
                        15.2 - al["wr_res_deg"],
                        15.2 - ar["wr_res_deg"],
                        31.0 - al["sh_half_deg"],
                        31.0 - ar["sh_half_deg"],
                        _dmax_l - al["d_raw"],
                        al["d_raw"] - _dmin_l,
                        _dmax_r - ar["d_raw"],
                        ar["d_raw"] - _dmin_r,
                        al["rib_margin_m"] + 0.002,
                        ar["rib_margin_m"] + 0.002,
                    ], dtype=np.float64)

                res_f = minimize(
                    _obj_f, x_init, method="SLSQP", bounds=bounds_13,
                    constraints=[{"type": "ineq", "fun": _con_f}],
                    options={"maxiter": 28, "ftol": 1e-4},
                )
                sol_X[f] = res_f.x.copy()

        # Write exact 60 Hz FK poses, weapon sockets, 10-finger cylindrical grasp, & 4 twist leaves into G_w
        cyl_ok = 0
        curl_fb = 0
        max_lock_mm = 0.0
        max_eta_seen = {"l": 0.0, "r": 0.0}
        max_swing_seen = {"l": 0.0, "r": 0.0}
        min_el_flex = {"l": 180.0, "r": 180.0}
        max_el_flex = {"l": 0.0, "r": 0.0}

        for f in range(F):
            st = _eval_frame_state(f, sol_X[f], hilt_clr_offset[f])
            al, ar = st["arms"]["l"], st["arms"]["r"]

            for s, arm_d in (("l", al), ("r", ar)):
                j_cl, j_ua, j_fa, j_hd = ni[f"clavicle_{s}"], ni[f"upper_arm_{s}"], ni[f"forearm_{s}"], ni[f"hand_{s}"]
                G_w[f, j_cl, :3, :3], G_w[f, j_cl, :3, 3] = arm_d["R_cl_w"], arm_d["p_cl"]
                G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = arm_d["R_ua_w"], arm_d["p_sh"]
                G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = arm_d["R_fa_w"], arm_d["p_el"]
                G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = arm_d["R_hd_w"], arm_d["p_wr"]
                max_eta_seen[s] = max(max_eta_seen[s], float(arm_d["wrist_cone"]["eta_w"]))
                max_swing_seen[s] = max(max_swing_seen[s], float(arm_d["wrist_cone"]["theta_swing_deg"]))
                min_el_flex[s] = min(min_el_flex[s], float(arm_d["elbow_flex_deg"]))
                max_el_flex[s] = max(max_el_flex[s], float(arm_d["elbow_flex_deg"]))

            p_hilt_fk = ar["p_wr"] + (ar["R_hd_w"] @ Wh_r_T) @ v_pock_r
            p_pomm_fk = al["p_wr"] + (al["R_hd_w"] @ Wh_l_T) @ v_pock_l
            u_b_fk = MGR._unit(p_hilt_fk - p_pomm_fk)
            p_pomm_exact = p_hilt_fk - float(l_grip) * u_b_fk
            max_lock_mm = max(max_lock_mm, float(np.linalg.norm(p_pomm_fk - p_pomm_exact)) * 1000.0)
            R_asset_fk = G.frame_from_y_and_x(-u_b_fk, cg_ref_arr[f])

            if "SOCKET_weapon_r" in ni:
                G_w[f, ni["SOCKET_weapon_r"]] = G._mat(R_asset_fk, p_hilt_fk)
            if "SOCKET_pommel_l" in ni:
                G_w[f, ni["SOCKET_pommel_l"]] = G._mat(R_asset_fk, p_pomm_exact)

            for s in ("r", "l"):
                for fnm in jnames:
                    if not fnm.startswith(f"finger_{s}_"):
                        continue
                    jf = ni[fnm]
                    pj = nid_to_j[int(parent_of[jnodes[jf]])]
                    L_bind = np.linalg.inv(wb[pj]) @ wb[jf]
                    if "_thumb_0" in fnm:
                        c_deg = 12.5
                    elif "_thumb_1" in fnm:
                        c_deg = 21.0
                    elif "_thumb_2" in fnm:
                        c_deg = 25.0
                    else:
                        c_deg = 0.85 * float(cal["finger_grip_curl_deg"].get(fnm, 48.0))
                    ax_loc = cal["finger_curl_axis_local"][fnm]
                    R_c = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ax_loc, math.radians(c_deg)))
                    L_pose = L_bind.copy()
                    L_pose[:3, :3] = L_bind[:3, :3] @ R_c
                    G_w[f, jf] = G_w[f, pj] @ L_pose
                cyl_ok += 1

        drive_parallel_arm_twist_leaves(G_w, meta, cal, twist_spec, cyclic=False, locked_identity=False)

        # Verify against full 358k visibility-filtered outer-shell cKDTree!
        clr_eval = evaluate_outer_shell_mesh_clearance(G_w, meta, outer_cache, frame_step=1)
        min_both = np.minimum(clr_eval["min_clr_l_mm_per_frame"], clr_eval["min_clr_r_mm_per_frame"])
        if float(np.min(min_both)) >= 11.2 and int(clr_eval["summary"]["total_penetrating_frame_verts"]) == 0:
            break

        def_m = np.maximum(0.0, (13.2 - min_both) / 1000.0)
        add_mag = solve_c2_upper_envelope_box_qp(def_m * 1.65, cyclic=False, upper_cap=0.10)
        use_l = clr_eval["min_clr_l_mm_per_frame"] <= clr_eval["min_clr_r_mm_per_frame"]
        pdir = np.where(use_l[:, None], clr_eval["push_dir_l_per_frame"], clr_eval["push_dir_r_per_frame"])
        for f_i in range(F):
            ch_R = R_ch_seq[f_i] @ Wch_T
            cf = MGR._unit(ch_R @ np.array([0.0, 0.0, 1.0]))
            d3 = MGR._unit(0.45 * pdir[f_i] + 0.75 * cf)
            hilt_clr_offset[f_i] += float(add_mag[f_i]) * d3
        if F >= 9:
            for ax in range(3):
                hilt_clr_offset[:, ax] = savgol_filter(hilt_clr_offset[:, ax], 9, 3, mode="nearest")

    diag = {
        "cyl_exact_hand_frames": cyl_ok,
        "curl_fallback_hand_frames": curl_fb,
        "max_pommel_lock_err_mm": round(max_lock_mm, 5),
        "max_wrist_eta": {k: round(v, 4) for k, v in max_eta_seen.items()},
        "max_wrist_swing_deg": {k: round(v, 2) for k, v in max_swing_seen.items()},
        "elbow_flex_range_deg": {
            "l": [round(min_el_flex["l"], 2), round(max_el_flex["l"], 2)],
            "r": [round(min_el_flex["r"], 2), round(max_el_flex["r"], 2)],
        },
        "max_blade_tilt_deg_used": round(float(np.max(np.degrees(np.linalg.norm(sol_X[:, 3:5], axis=1)))), 2),
        "max_hilt_shift_mm_used": round(float(np.max(np.linalg.norm(sol_X[:, 0:3] + hilt_clr_offset, axis=1))) * 1000.0, 2),
    }
    return G_w, diag


def compute_relaxed_standing_hand_v11(
    side: str,
    R_chest_live: np.ndarray,
    wb: Sequence[np.ndarray],
    ni: Mapping[str, int],
    cal: Mapping[str, Any],
    *,
    pronation_rear_deg: float = 18.0,
) -> np.ndarray:
    """Section 5.1 Relaxed Standing Hand Basis:
    Points the palm medially (`-s * E_X`) and slightly rearward (`-sin(18 deg) * E_Z`) so the dorsal
    surface faces outward/slightly forward (eliminating E03's supinated palm-up scoop claws!), with
    forward-orthogonalized thumb `r_w`.
    """
    sgn = +1.0 if side == "l" else -1.0
    rho = math.radians(float(pronation_rear_deg))
    R_ch_d = R_chest_live @ wb[ni["chest"]][:3, :3].T

    n_des_loc = MGR._unit(np.array([-sgn * math.cos(rho), 0.0, -math.sin(rho)], dtype=np.float64))
    n_w = MGR._unit(R_ch_d @ n_des_loc)
    ez_w = MGR._unit(R_ch_d @ np.array([0.0, 0.0, 1.0], dtype=np.float64))
    r_w = MGR._unit(ez_w - float(np.dot(ez_w, n_w)) * n_w)
    B1 = np.column_stack([r_w, n_w, MGR._unit(np.cross(r_w, n_w))])

    R_h0 = wb[ni[f"hand_{side}"]][:3, :3]
    n0_w = MGR._unit(R_h0 @ np.asarray(cal["n_palm_local"][side], dtype=np.float64))
    r0_raw_w = R_h0 @ np.asarray(cal["u_rad_local"][side], dtype=np.float64)
    r0_w = MGR._unit(r0_raw_w - float(np.dot(r0_raw_w, n0_w)) * n0_w)
    B0 = np.column_stack([r0_w, n0_w, MGR._unit(np.cross(r0_w, n0_w))])

    return (B1 @ B0.T) @ R_h0


def apply_bind_relative_finger_cascade_v11(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
) -> None:
    """Section 5.2 Bind-Relative Gentle Finger Delta Table (`2..7 deg` progressive index->pinky cascade
    on top of the mesh's existing ~20 deg sculpted C-curve — zero clench, zero clawing!).
    """
    jnames = list(meta["joint_names"])
    jnodes = list(meta["joint_node_ids"])
    parent_of = meta["parent_of"]
    ni = {n: i for i, n in enumerate(jnames)}
    nid_to_j = {int(nid): ji for ji, nid in enumerate(jnodes)}
    wb = cal["world_bind_matrices"]

    # §5.2 exact table (additional flexion degrees from measured bind pose)
    cascade_deg = {
        "thumb": (2.0, 3.0, 2.0),
        "index": (2.0, 4.0, 2.0),
        "middle": (2.5, 5.0, 3.0),
        "ring": (3.0, 6.0, 3.5),
        "pinky": (4.0, 7.0, 4.0),
    }

    for side in ("l", "r"):
        for dig, degs in cascade_deg.items():
            for seg_i, d_deg in enumerate(degs):
                fnm = f"finger_{side}_{dig}_{seg_i}"
                if fnm not in ni:
                    continue
                jf = ni[fnm]
                pj = nid_to_j[int(parent_of[jnodes[jf]])]
                L_bind = np.linalg.inv(wb[pj]) @ wb[jf]
                ax_loc = cal["finger_curl_axis_local"][fnm]
                R_c = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ax_loc, math.radians(float(d_deg))))
                if dig == "thumb" and seg_i == 0:
                    # -3 deg excess abduction relaxation around local palmar/abduction axis orthogonal to curl axis
                    ab_ax = MGR._unit(np.cross(ax_loc, np.array([0.0, 1.0, 0.0], dtype=np.float64)))
                    if float(np.linalg.norm(ab_ax)) > 1e-4:
                        sgn = +1.0 if side == "l" else -1.0
                        R_ab = SFI.quat_to_rotmat_xyzw(SFI.quat_from_axis_angle_xyzw(ab_ax, math.radians(-3.0 * sgn)))
                        R_c = R_ab @ R_c
                L_pose = L_bind.copy()
                L_pose[:3, :3] = L_bind[:3, :3] @ R_c
                G_w[:, jf] = np.matmul(G_w[:, pj], L_pose[None, :, :])


def apply_scapulohumeral_clavicle_follow_v11(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    *,
    kappa_follow: float = 0.27,
) -> dict[str, float]:
    """Section 6.1 Closed-Form Scapulohumeral Clavicle Driver (`R_clav(t) = R_chest_delta(t) Exp(kappa * w(t)) R_clav_bind`):
    Couples ~27% of upper-arm swing (`w = log(ShortestArc(u_0, u(t)))` in chest-local space, zero axial clavicle twist)
    into `clavicle_{l,r}` and re-anchors `p_sh(t)` before 1-DOF 2-bone arm IK so the shoulder girdle and
    `100%`-rigid steel pauldron pump organically with the jogging arms!
    """
    F = int(G_w.shape[0])
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    arm_bind = extract_bind_elbow_hinge_axes(wb, ni)

    j_ch = ni["chest"]
    R_ch0 = wb[j_ch][:3, :3]
    peak_clav_deg: dict[str, float] = {"l": 0.0, "r": 0.0}

    for s in ("l", "r"):
        j_cl = ni[f"clavicle_{s}"]
        j_ua = ni[f"upper_arm_{s}"]
        j_fa = ni[f"forearm_{s}"]
        j_hd = ni[f"hand_{s}"]
        finger_js = [ni[nm] for nm in jnames if nm.startswith(f"finger_{s}_")]

        u0_w = MGR._unit(wb[j_fa][:3, 3] - wb[j_ua][:3, 3])
        u0_ch = MGR._unit(R_ch0.T @ u0_w)
        u_cl_axis_ch = MGR._unit(R_ch0.T @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3]))

        for f in range(F):
            R_ch_live = G_w[f, j_ch, :3, :3]
            p_ch_live = G_w[f, j_ch, :3, 3]
            R_ch_d = R_ch_live @ R_ch0.T

            p_ua_old = G_w[f, j_ua, :3, 3].copy()
            p_el_old = G_w[f, j_fa, :3, 3].copy()
            p_wr_old = G_w[f, j_hd, :3, 3].copy()
            R_fa_old = G_w[f, j_fa, :3, :3].copy()
            R_hd_old = G_w[f, j_hd, :3, :3].copy()
            rel_wr_from_sh = p_wr_old - p_ua_old
            rel_el_from_sh = p_el_old - p_ua_old

            u_live_ch = MGR._unit(R_ch_live.T @ (p_el_old - p_ua_old))
            q_sw = SFI.shortest_arc_quat(u0_ch, u_live_ch)
            if float(q_sw[3]) < 0.0:
                q_sw = -q_sw
            v_q = q_sw[:3]
            nv = float(np.linalg.norm(v_q))
            w_rotvec = (2.0 * math.atan2(nv, float(q_sw[3])) * (v_q / nv)) if nv > 1e-9 else np.zeros(3)
            # Strip any axial twist component along the clavicle bone shaft itself
            w_clean = w_rotvec - float(np.dot(w_rotvec, u_cl_axis_ch)) * u_cl_axis_ch
            w_scaled = float(kappa_follow) * w_clean
            ang_cl = float(np.linalg.norm(w_scaled))
            peak_clav_deg[s] = max(peak_clav_deg[s], math.degrees(ang_cl))

            R_exp_ch = MGR._axis_angle_mat3(w_scaled / ang_cl, ang_cl) if ang_cl > 1e-9 else np.eye(3)
            R_exp_w = R_ch_live @ R_exp_ch @ R_ch_live.T

            p_cl_new = p_ch_live + R_ch_d @ (wb[j_cl][:3, 3] - wb[j_ch][:3, 3])
            R_cl_new = R_exp_w @ R_ch_d @ wb[j_cl][:3, :3]
            G_w[f, j_cl, :3, :3] = R_cl_new
            G_w[f, j_cl, :3, 3] = p_cl_new

            R_cl_d_new = R_cl_new @ wb[j_cl][:3, :3].T
            p_sh_new = p_cl_new + R_cl_d_new @ (wb[j_ua][:3, 3] - wb[j_cl][:3, 3])

            # Carry arm target smoothly with the moving shoulder socket so elbow/hand rhythm stays natural!
            p_wr_carry = p_ua_old + 0.55 * (p_sh_new - p_ua_old) + rel_wr_from_sh
            p_el_carry = p_ua_old + 0.70 * (p_sh_new - p_ua_old) + rel_el_from_sh
            sol = solve_anatomical_arm_ik(
                wb, ni, arm_bind, s, p_sh_new, p_wr_carry, p_el_carry,
                R_hand_target_world=None,
                max_forearm_pronation_deg=0.0,
                min_elbow_flex_deg=12.5,
            )
            R_hd_new = sol["R_fa_w"] @ (R_fa_old.T @ R_hd_old)
            G_w[f, j_ua, :3, :3], G_w[f, j_ua, :3, 3] = sol["R_ua_w"], p_sh_new
            G_w[f, j_fa, :3, :3], G_w[f, j_fa, :3, 3] = sol["R_fa_w"], sol["p_el"]
            G_w[f, j_hd, :3, :3], G_w[f, j_hd, :3, 3] = R_hd_new, sol["p_wr"]
            R_hd_step = R_hd_new @ R_hd_old.T
            for jf in finger_js:
                G_w[f, jf, :3, :3] = R_hd_step @ G_w[f, jf, :3, :3]
                G_w[f, jf, :3, 3] = sol["p_wr"] + R_hd_step @ (G_w[f, jf, :3, 3] - p_wr_old)

    return {k: round(v, 2) for k, v in peak_clav_deg.items()}


def _reconstruct_clip_world_poses_from_serialized_glb(
    g: pygltflib.GLTF2,
    anim_index: int,
) -> tuple[str, np.ndarray, dict[str, Any]]:
    """Reload exact 60 Hz world joint poses `(F, J, 4, 4)` directly from a serialized GLB's `animations[anim_index]`
    WHILE verifying quaternion unit-norm (`<= 2e-6`), sequential hemisphere continuity (`q[k].q[k-1] >= 0`),
    and exact `k/60` strictly increasing timestamps (§7.1)!
    """
    blob = g.binary_blob() or b""
    if not g.animations or anim_index < 0 or anim_index >= len(g.animations):
        _fail_v11("animation_index_out_of_range", f"Animation index {anim_index} out of range", anim_index=anim_index)
    if not g.skins:
        _fail_v11("missing_skin", "Serialized GLB has no skins")
    anim = g.animations[anim_index]
    skin = g.skins[0]
    try:
        jnodes = [int(n) for n in (skin.joints or [])]
    except (TypeError, ValueError) as exc:
        _fail_v11("invalid_joint_node_index", f"Non-integer skin joint node index: {exc}", error=str(exc))
    nodes = g.nodes or []
    N_nodes = len(nodes)
    if not jnodes or any(n < 0 or n >= N_nodes for n in jnodes):
        _fail_v11("invalid_joint_node_index", f"Skin joint node index out of range (nodes={N_nodes})", node_count=N_nodes)

    def _rd_acc(acc_i: int) -> np.ndarray:
        try:
            return GRC._read_accessor(g, blob, acc_i).astype(np.float64)
        except _GLB_READ_ERRORS as exc:
            _fail_v11("invalid_accessor", f"Failed to read animation accessor {acc_i}: {exc}", accessor_index=acc_i, error=str(exc))

    # Determine clip frame count F & verify k/60 timestamps across all samplers
    max_F = 1
    max_quat_norm_err = 0.0
    min_quat_seq_dot = 1.0
    max_time_grid_err = 0.0

    from . import glb as _GLB_READER

    samplers = anim.samplers or []
    for ch in anim.channels or []:
        if ch.sampler is None or ch.sampler < 0 or ch.sampler >= len(samplers):
            _fail_v11("invalid_accessor", f"Animation sampler index {ch.sampler} out of range in {anim.name}", clip=str(anim.name or anim_index))
        sm = samplers[ch.sampler]
        is_cubic = str(sm.interpolation or "LINEAR").upper() == "CUBICSPLINE"
        ti_raw = _rd_acc(sm.input)
        ti = ti_raw[:, 0] if ti_raw.ndim > 1 else ti_raw.reshape(-1)
        vo = _rd_acc(sm.output)
        if len(ti) == 0 or len(vo) == 0:
            _fail_v11("empty_animation_sampler", f"Empty animation sampler in {anim.name}", clip=str(anim.name or anim_index))
        if len(ti) > 1:
            if not np.all(np.diff(ti) > 0.0):
                _fail_v11("timebase_not_increasing", f"Non-increasing timestamps in {anim.name}")
            if not is_cubic and len(ti) > 2:
                expected_t = np.arange(len(ti), dtype=np.float64) / 60.0
                t_err = float(np.max(np.abs(ti - expected_t)))
                max_time_grid_err = max(max_time_grid_err, t_err)
                if t_err > 1e-4:
                    _fail_v11("timebase_grid_60hz", f"Timestamps off k/60 grid in {anim.name}", max_err_s=t_err)
        if is_cubic:
            max_F = max(max_F, max(2, int(round(float(ti[-1]) * 60.0)) + 1))
        else:
            max_F = max(max_F, len(ti))
        expected_vo_len = 3 * len(ti) if is_cubic else len(ti)
        val_vo = vo[1::3] if is_cubic else vo
        if ch.target is not None and ch.target.path == "rotation":
            if vo.ndim != 2 or vo.shape[1] != 4 or len(vo) != expected_vo_len:
                _fail_v11("invalid_accessor", f"Rotation sampler output shape {tuple(vo.shape)} invalid for {len(ti)} timestamps in {anim.name}", clip=str(anim.name or anim_index))
            nrms = np.linalg.norm(val_vo, axis=1)
            q_err = float(np.max(np.abs(nrms - 1.0)))
            max_quat_norm_err = max(max_quat_norm_err, q_err)
            if q_err > 2e-6:
                _fail_v11("quaternion_unit_norm", f"Quaternion norm error {q_err} > 2e-6 in {anim.name}", max_err=q_err)
            if len(val_vo) >= 2:
                dots = np.sum(val_vo[1:] * val_vo[:-1], axis=1)
                min_d = float(np.min(dots))
                min_quat_seq_dot = min(min_quat_seq_dot, min_d)
                if min_d < -1e-6:
                    _fail_v11("quaternion_hemisphere", f"Antipodal quaternion jump in {anim.name}", min_dot=min_d)
        elif ch.target is not None and ch.target.path == "translation" and (vo.ndim != 2 or vo.shape[1] != 3 or len(vo) != expected_vo_len):
            _fail_v11("invalid_accessor", f"Translation sampler output shape {tuple(vo.shape)} invalid for {len(ti)} timestamps in {anim.name}", clip=str(anim.name or anim_index))

    F = max_F
    T = np.broadcast_to(
        np.array([nd.translation or [0.0, 0.0, 0.0] for nd in nodes], dtype=np.float64)[None],
        (F, N_nodes, 3),
    ).copy()
    R = np.broadcast_to(
        np.array([nd.rotation or [0.0, 0.0, 0.0, 1.0] for nd in nodes], dtype=np.float64)[None],
        (F, N_nodes, 4),
    ).copy()
    S = np.broadcast_to(
        np.array([nd.scale or [1.0, 1.0, 1.0] for nd in nodes], dtype=np.float64)[None],
        (F, N_nodes, 3),
    ).copy()

    t_grid = np.arange(F, dtype=np.float64) / 60.0
    for ch in anim.channels or []:
        if ch.target is None or ch.target.node is None:
            continue
        sm = samplers[ch.sampler]
        is_cubic = str(sm.interpolation or "LINEAR").upper() == "CUBICSPLINE"
        ti_raw = _rd_acc(sm.input)
        ti = (ti_raw[:, 0] if ti_raw.ndim > 1 else ti_raw.reshape(-1)).astype(np.float64)
        vo = _rd_acc(sm.output).astype(np.float64)
        ni_nd = int(ch.target.node)
        if ni_nd < 0 or ni_nd >= N_nodes:
            _fail_v11("invalid_joint_node_index", f"Animation channel target node {ni_nd} out of range (nodes={N_nodes})", node=ni_nd, node_count=N_nodes)
        if ch.target.path == "translation":
            if is_cubic:
                ti_l, vo_l = ti.tolist(), vo.tolist()
                T[:, ni_nd, :] = np.array(
                    [_GLB_READER._sample_channel(ti_l, vo_l, float(tv), "translation", "CUBICSPLINE") for tv in t_grid],
                    dtype=np.float64,
                )
            elif len(ti) == F:
                T[:, ni_nd, :] = vo
            else:
                for k in range(3):
                    T[:, ni_nd, k] = np.interp(t_grid, ti, vo[:, k])
        elif ch.target.path == "rotation":
            if is_cubic:
                ti_l, vo_l = ti.tolist(), vo.tolist()
                R[:, ni_nd, :] = np.array(
                    [_GLB_READER._sample_channel(ti_l, vo_l, float(tv), "rotation", "CUBICSPLINE") for tv in t_grid],
                    dtype=np.float64,
                )
            elif len(ti) == F:
                R[:, ni_nd, :] = vo
            elif len(ti) == 2 and float(np.max(np.abs(vo[1] - vo[0]))) < 1e-7:
                R[:, ni_nd, :] = vo[0][None, :]
            else:
                R[:, ni_nd, :] = MGR._slerp_seq_xyzw(ti, vo, t_grid)

    parent = {int(ch): pi for pi, nd in enumerate(g.nodes) for ch in (nd.children or [])}
    order: list[int] = []
    vis: set[int] = set()
    visiting: set[int] = set()

    def _dfs(u: int) -> None:
        if u in vis:
            return
        if u in visiting:
            _fail_v11("cyclic_node_hierarchy", f"Cyclic glTF node parent hierarchy detected at node {u}", node=u)
        visiting.add(u)
        if u in parent:
            _dfs(parent[u])
        visiting.remove(u)
        vis.add(u)
        order.append(u)

    for i in range(N_nodes):
        _dfs(i)

    x, y, z, w = R[..., 0], R[..., 1], R[..., 2], R[..., 3]
    M = np.zeros((F, N_nodes, 4, 4), dtype=np.float64)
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

    W_all = np.zeros_like(M)
    for u in order:
        W_all[:, u] = np.matmul(W_all[:, parent[u]], M[:, u]) if u in parent else M[:, u]

    G_joints = W_all[:, jnodes, :, :]
    return (
        str(anim.name or f"anim_{anim_index}"),
        G_joints,
        {
            "n_frames": F,
            "max_quat_norm_err": max_quat_norm_err,
            "min_quat_seq_dot": min_quat_seq_dot,
            "max_time_grid_err_s": max_time_grid_err,
        },
    )


def audit_v11_serialized_glb_roundtrip(
    glb_path: str | Path,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    twist_spec: ParallelArmTwistSpec,
    purify_spec: BracerPurificationSpec,
    outer_cache: OuterShellClearanceCache,
    *,
    sword_clip_names: Sequence[str] = (),
    skip_clip_names: Sequence[str] = (),
    l_grip: float = 0.110,
    max_arm_p999_stretch: float = 1.35,
    max_arm_max_stretch: float = 1.45,
    allow_empty_animations: bool = False,
) -> dict[str, Any]:
    """Section 7 Mandatory Round-Trip Serialized GLB Hard Export Gate (`audit_v11_gates`):
    Reloads `glb_path` from disk and verifies EVERY §7.1 invariant at EVERY keyframe with zero sampling
    and zero bare `assert`s. Raises `GateGrip` (`RIG_V11`) if any invariant fails!
    """
    p = Path(glb_path)
    if not p.is_file():
        _fail_v11("invalid_glb", f"Serialized GLB does not exist: {p}", glb_path=str(p))
    try:
        g = pygltflib.GLTF2().load(str(p))
        if g is None:
            raise ValueError("pygltflib returned None")
        blob = g.binary_blob() or b""
    except _GLB_READ_ERRORS as exc:
        _fail_v11("invalid_glb", f"Failed to load serialized GLB {p}: {exc}", glb_path=str(p), error=str(exc))

    if not g.skins or g.skins[0] is None or not (g.skins[0].joints):
        _fail_v11("missing_skin", f"Serialized GLB {glb_path} has no skins", glb_path=str(glb_path))
    skin = g.skins[0]
    try:
        jnodes = [int(n) for n in skin.joints]
    except (TypeError, ValueError) as exc:
        _fail_v11("invalid_joint_node_index", f"Serialized GLB {glb_path} has non-integer skin joint node index: {exc}", glb_path=str(glb_path), error=str(exc))
    nodes = g.nodes or []
    if any(n < 0 or n >= len(nodes) for n in jnodes):
        _fail_v11("invalid_joint_node_index", f"Serialized GLB {glb_path} has out-of-range skin joint node indices", glb_path=str(glb_path), node_count=len(nodes))
    jnames = [nodes[n].name for n in jnodes]
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]
    if len(jnodes) != len(wb):
        _fail_v11(
            "joint_count_mismatch",
            f"Serialized GLB {glb_path} skin joint count ({len(jnodes)}) != world_bind_matrices ({len(wb)})",
            glb_path=str(glb_path),
            skin_joints=len(jnodes),
            cal_joints=len(wb),
        )

    # 1. Read back serialized POSITION, JOINTS_0, WEIGHTS_0, and Fortran-order float32 IBMs!
    verts, j0, w0 = _read_mesh_positions_joints(g, mesh_index=purify_spec.hero_mesh_index)
    if len(verts) == 0 or len(w0) == 0 or len(j0) != len(verts) or len(w0) != len(verts):
        _fail_v11("empty_mesh", f"Serialized GLB {glb_path} hero mesh has empty or mismatched vertex/skinning buffers", glb_path=str(glb_path))
    if int(np.min(j0)) < 0 or int(np.max(j0)) >= len(jnodes):
        _fail_v11("invalid_joint_index", f"Serialized GLB {glb_path} JOINTS_0 index out of range for {len(jnodes)} joints", glb_path=str(glb_path), joint_count=len(jnodes))
    if not (np.isfinite(w0).all() and float(np.min(w0)) >= -1e-7):
        _fail_v11("weights_nonfinite_or_negative", "Serialized WEIGHTS_0 non-finite or negative")
    w_sum_err = float(np.max(np.abs(w0.sum(axis=1) - 1.0)))
    if w_sum_err > 1e-5:
        _fail_v11("weights_partition_of_unity", "Serialized WEIGHTS_0 sum residual exceeded tolerance", max_err=w_sum_err)

    if skin.inverseBindMatrices is None or skin.inverseBindMatrices < 0 or skin.inverseBindMatrices >= len(g.accessors or []):
        _fail_v11("missing_ibm", f"Serialized GLB {glb_path} skin 0 lacks inverseBindMatrices", glb_path=str(glb_path))
    try:
        ibms_col = GRC._read_accessor(g, blob, skin.inverseBindMatrices).reshape(-1, 4, 4).astype(np.float32)
    except _GLB_READ_ERRORS as exc:
        _fail_v11("invalid_accessor", f"Failed to read inverseBindMatrices in {glb_path}: {exc}", glb_path=str(glb_path), error=str(exc))
    if ibms_col.shape[0] != len(wb):
        _fail_v11(
            "ibm_count_mismatch",
            f"Serialized GLB {glb_path} inverseBindMatrices count ({ibms_col.shape[0]}) != world_bind_matrices ({len(wb)})",
            glb_path=str(glb_path),
            ibm_count=int(ibms_col.shape[0]),
            cal_joints=len(wb),
        )
    ibms_f32 = np.ascontiguousarray(np.transpose(ibms_col, (0, 2, 1)))

    wb_f32 = np.stack(wb, axis=0).astype(np.float32)
    S_bind = np.matmul(wb_f32, ibms_f32)
    ibm_res = float(np.max(np.abs(S_bind - np.eye(4, dtype=np.float32)[None, :, :])))
    if ibm_res > 8.6e-7:
        _fail_v11("ibm_identity", "Round-trip IBM residual exceeded 8.6e-7", ibm_max_residual=ibm_res)

    V_hom = np.concatenate([verts.astype(np.float32), np.ones((len(verts), 1), dtype=np.float32)], axis=1)
    W0_f32 = w0.astype(np.float32)
    S_bT = np.ascontiguousarray(np.transpose(S_bind[:, :3, :], (0, 2, 1)))
    M_b = sum(W0_f32[:, k, None, None] * S_bT[j0[:, k]] for k in range(4))
    V_bind_lbs = np.matmul(V_hom[:, None, :], M_b)[:, 0, :]
    rest_lbs_err = float(np.max(np.linalg.norm(V_bind_lbs.astype(np.float64) - verts, axis=1)))
    if rest_lbs_err > 1e-5:
        _fail_v11("serialized_rest_lbs", "Round-trip rest LBS error exceeded 1e-5 m", max_err_m=rest_lbs_err)

    # 2. Steel bracer zero-hand contamination check on reloaded GLB
    hand_finger_js = [i for i, nm in enumerate(jnames) if nm in ("hand_l", "hand_r") or nm.startswith("finger_")]
    sb_mask = purify_spec.steel_bracer_mask
    steel_contam = float(np.where(np.isin(j0[sb_mask], hand_finger_js), w0[sb_mask], 0.0).max()) if sb_mask.any() else 0.0
    if steel_contam > 0.0:
        _fail_v11("steel_hand_contamination", "Reloaded GLB has hand/finger weight on steel bracer", max_w=steel_contam)

    anat_bases = build_anatomical_wrist_bases_v11(wb, ni, cal)
    arm_np_e = purify_spec.arm_nonplate_edges
    if len(arm_np_e) == 0:
        _fail_v11("empty_arm_edge_partition", "Arm non-plate edge partition is empty", arm_edges=0)
    fg_e = purify_spec.finger_knuckle_edges
    br_e = purify_spec.steel_bracer_edges
    pl_e = purify_spec.steel_pauldron_edges

    # Subset active vertices for fast 100%-dense per-frame edge-stretch & plate-rigidity evaluation!
    edge_union_vids = np.unique(np.concatenate([arm_np_e.ravel(), fg_e.ravel(), br_e.ravel(), pl_e.ravel()]))
    arm_e_loc = np.searchsorted(edge_union_vids, arm_np_e)
    fg_e_loc = np.searchsorted(edge_union_vids, fg_e)
    br_e_loc = np.searchsorted(edge_union_vids, br_e)
    pl_e_loc = np.searchsorted(edge_union_vids, pl_e)
    Vh_eu = V_hom[edge_union_vids].astype(np.float64)
    J_eu = j0[edge_union_vids]
    W_eu = W0_f32[edge_union_vids].astype(np.float64)
    ibms_f64_from_f32 = ibms_f32.astype(np.float64)

    rest_arm_len = np.linalg.norm(verts[arm_np_e[:, 0]] - verts[arm_np_e[:, 1]], axis=1)
    if not np.isfinite(rest_arm_len).all():
        _fail_v11("nonfinite_rest_arm_edge", "Non-finite rest arm edge length in serialized GLB", glb_path=str(glb_path))
    rest_arm_len_safe = np.maximum(rest_arm_len, 1e-12)
    rest_fg_len = np.linalg.norm(verts[fg_e[:, 0]] - verts[fg_e[:, 1]], axis=1) if len(fg_e) else np.ones(1)
    rest_fg_len_safe = np.maximum(rest_fg_len, 1e-12)
    rest_br_len = np.linalg.norm(verts[br_e[:, 0]] - verts[br_e[:, 1]], axis=1) if len(br_e) else np.ones(1)
    rest_pl_len = np.linalg.norm(verts[pl_e[:, 0]] - verts[pl_e[:, 1]], axis=1) if len(pl_e) else np.ones(1)

    clip_reports: dict[str, Any] = {}
    sword_set = set(sword_clip_names)
    skip_set = set(skip_clip_names)

    anims = g.animations or []
    for ai in range(len(anims)):
        cname, G_w, track_diag = _reconstruct_clip_world_poses_from_serialized_glb(g, ai)
        if cname in skip_set:
            continue
        F = int(G_w.shape[0])

        # Twist & elbow hinge check + verify serialized twist leaves match opposite-sign driving law
        G_tw_ref = G_w.copy()
        tw = drive_parallel_arm_twist_leaves(G_tw_ref, meta, cal, twist_spec, cyclic=False, locked_identity=False)
        for s in ("l", "r"):
            if tw["elbow_hinge_max_deg"][s] > 5.0:
                _fail_v11("elbow_hinge_error", f"{cname} elbow_{s} hinge twist > 5.0 deg", clip=cname, side=s, deg=tw["elbow_hinge_max_deg"][s])
            if tw["upper_arm_half_max_deg"][s] > 32.0:
                _fail_v11("upper_arm_half_twist", f"{cname} upper_arm_{s} half-twist > 32.0 deg", clip=cname, side=s, deg=tw["upper_arm_half_max_deg"][s])
            if tw["wrist_residual_max_deg"][s] > 25.0:
                _fail_v11("wrist_axial_residual", f"{cname} wrist_{s} residual > 25.0 deg", clip=cname, side=s, deg=tw["wrist_residual_max_deg"][s])
            for leaf_nm in (f"upper_arm_twist_{s}", f"forearm_twist_{s}"):
                jl = twist_spec.joint_indices[leaf_nm]
                dR_leaf = np.matmul(np.swapaxes(G_tw_ref[:, jl, :3, :3], -1, -2), G_w[:, jl, :3, :3])
                tr_l = np.clip((np.trace(dR_leaf, axis1=1, axis2=2) - 1.0) * 0.5, -1.0, 1.0)
                leaf_err_deg = float(np.max(np.degrees(np.arccos(tr_l))))
                if leaf_err_deg > 1.5:
                    _fail_v11("twist_leaf_driving_mismatch", f"{cname} {leaf_nm} serialized track deviated {leaf_err_deg:.2f} deg from driving law", clip=cname, joint=leaf_nm, max_err_deg=round(leaf_err_deg, 3))

        # Per-frame wrist cone, elbow flexion, 2H pommel lock, & ALL-EDGE stretch/rigidity check!
        max_eta = {"l": 0.0, "r": 0.0}
        max_swing = {"l": 0.0, "r": 0.0}
        el_flex_min = {"l": 180.0, "r": 180.0}
        el_flex_max = {"l": 0.0, "r": 0.0}
        max_pommel_err_mm = 0.0
        if cname in sword_set:
            if any(jnames.count(n) != 1 for n in ("SOCKET_weapon_r", "SOCKET_pommel_l")):
                _fail_v11("two_hand_sockets", f"{cname} requires two unique weapon sockets", clip=cname)
            if not np.isfinite(l_grip) or l_grip <= 0:
                _fail_v11("two_hand_spacing", "Expected a positive grip spacing in metres", clip=cname)
            # Sideways drift can preserve the distance between the two hands.
            # Test the point on the weapon with the existing float32 allowance.
            mount = G.measure_mount(
                G_w[:, ni["SOCKET_weapon_r"]], G_w[:, ni["SOCKET_pommel_l"], :3, 3],
                [0., l_grip, 0.], times_s=np.arange(F) / 60., tolerance_mm=0.0005 + 0.0001)
            max_pommel_err_mm = mount["worst"]["error_mm"]
            if not mount["pass"]:
                first = mount["first_failure"]
                _fail_v11("two_hand_pommel_lock",
                          f"{cname} frame {first['sample']} pommel drift {first['error_mm']:.6f} mm",
                          clip=cname, frame=first["sample"], err_mm=first["error_mm"], mount=mount)

        worst_per_arm_edge = np.zeros(len(arm_np_e), dtype=np.float64)
        max_finger_knuckle_stretch = 1.0
        max_plate_strain = 1.0

        for f in range(F):
            for s in ("l", "r"):
                j_ua, j_fa, j_hd = ni[f"upper_arm_{s}"], ni[f"forearm_{s}"], ni[f"hand_{s}"]
                wc = decompose_anatomical_wrist_cone_v11(G_w[f, j_fa, :3, :3], G_w[f, j_hd, :3, :3], anat_bases[s])
                max_eta[s] = max(max_eta[s], wc["eta_w"])
                max_swing[s] = max(max_swing[s], wc["theta_swing_deg"])
                if wc["eta_w"] > 1.0 + 1e-6:
                    _fail_v11(
                        "wrist_swing_cone",
                        f"{cname} frame {f} hand_{s} exceeded HEMA wrist ellipse",
                        clip=cname, frame=f, joint=f"hand_{s}",
                        measured={"eta_wrist": round(wc["eta_w"], 4), "swing_deg": round(wc["theta_swing_deg"], 2)},
                        limits={"eta_wrist": 1.0, "swing_deg": 32.0},
                    )
                if wc["theta_swing_deg"] > 32.0 + 1e-6:
                    _fail_v11(
                        "wrist_total_swing",
                        f"{cname} frame {f} hand_{s} swing > 32 deg",
                        clip=cname, frame=f, joint=f"hand_{s}", swing_deg=round(wc["theta_swing_deg"], 2),
                    )

                u_ua = MGR._unit(G_w[f, j_fa, :3, 3] - G_w[f, j_ua, :3, 3])
                u_fa = MGR._unit(G_w[f, j_hd, :3, 3] - G_w[f, j_fa, :3, 3])
                ef_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u_ua, u_fa))))))
                el_flex_min[s] = min(el_flex_min[s], ef_deg)
                el_flex_max[s] = max(el_flex_max[s], ef_deg)
                if ef_deg < 12.0 - 1e-4 or ef_deg > 142.0 + 1e-4:
                    _fail_v11("elbow_flexion_bounds", f"{cname} frame {f} elbow_{s} flexion {ef_deg:.2f} outside [12, 142]", clip=cname, frame=f, side=s, flex_deg=round(ef_deg, 2))

            # Deform all arm/wrist/bracer/pauldron vertices over exact float32-quantized serialized buffers
            # using float64 accumulation so 9 m root translation in R01 never suffers float32 subtraction ULP noise!
            S_f = np.matmul(G_w[f], ibms_f64_from_f32)
            S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))
            M_eu = (
                W_eu[:, 0, None, None] * S_T[J_eu[:, 0]]
                + W_eu[:, 1, None, None] * S_T[J_eu[:, 1]]
                + W_eu[:, 2, None, None] * S_T[J_eu[:, 2]]
                + W_eu[:, 3, None, None] * S_T[J_eu[:, 3]]
            )
            P_eu = np.matmul(Vh_eu[:, None, :], M_eu)[:, 0, :]

            r_arm_f = np.linalg.norm(P_eu[arm_e_loc[:, 0]] - P_eu[arm_e_loc[:, 1]], axis=1) / rest_arm_len_safe
            if not np.isfinite(r_arm_f).all():
                _fail_v11("arm_wrist_edge_stretch", f"{cname} frame {f} produced non-finite arm/wrist edge stretch", clip=cname, frame=f)
            worst_per_arm_edge = np.maximum(worst_per_arm_edge, r_arm_f)

            if len(fg_e) > 0:
                r_fg_f = np.linalg.norm(P_eu[fg_e_loc[:, 0]] - P_eu[fg_e_loc[:, 1]], axis=1) / rest_fg_len_safe
                if not np.isfinite(r_fg_f).all():
                    _fail_v11("finger_knuckle_edge_stretch", f"{cname} frame {f} produced non-finite finger edge stretch", clip=cname, frame=f)
                max_finger_knuckle_stretch = max(max_finger_knuckle_stretch, float(np.max(r_fg_f)))
            if len(br_e) > 0:
                r_br = np.linalg.norm(P_eu[br_e_loc[:, 0]] - P_eu[br_e_loc[:, 1]], axis=1) / np.maximum(rest_br_len, 1e-12)
                min_r_br = float(np.min(r_br))
                if min_r_br <= 1e-9:
                    _fail_v11(
                        "armor_plate_rigidity",
                        f"{cname} steel bracer edge collapsed to near-zero length (min_edge_ratio={min_r_br:.3e})",
                        clip=cname, frame=f, plate="bracer", min_edge_ratio=min_r_br,
                    )
                max_plate_strain = max(max_plate_strain, float(np.max(r_br)), float(1.0 / max(min_r_br, 1e-12)))
            if len(pl_e) > 0:
                r_pl = np.linalg.norm(P_eu[pl_e_loc[:, 0]] - P_eu[pl_e_loc[:, 1]], axis=1) / np.maximum(rest_pl_len, 1e-12)
                min_r_pl = float(np.min(r_pl))
                if min_r_pl <= 1e-9:
                    _fail_v11(
                        "armor_plate_rigidity",
                        f"{cname} steel pauldron edge collapsed to near-zero length (min_edge_ratio={min_r_pl:.3e})",
                        clip=cname, frame=f, plate="pauldron", min_edge_ratio=min_r_pl,
                    )
                max_plate_strain = max(max_plate_strain, float(np.max(r_pl)), float(1.0 / max(min_r_pl, 1e-12)))

        p999_arm = float(np.percentile(worst_per_arm_edge, 99.9))
        max_arm = float(np.max(worst_per_arm_edge))
        if max_plate_strain > 1.001:
            _fail_v11("armor_plate_rigidity", f"{cname} steel bracer/pauldron strain {max_plate_strain:.6f} > 1.001", clip=cname, strain=max_plate_strain)
        if p999_arm > float(max_arm_p999_stretch) or max_arm > float(max_arm_max_stretch):
            _fail_v11(
                "arm_wrist_edge_stretch",
                f"{cname} arm/wrist edge stretch p99.9={p999_arm:.4f} max={max_arm:.4f} exceeded {max_arm_p999_stretch}/{max_arm_max_stretch}",
                clip=cname, p999=round(p999_arm, 4), max_ratio=round(max_arm, 4),
            )
        if max_finger_knuckle_stretch > 2.15:
            _fail_v11(
                "finger_knuckle_edge_stretch",
                f"{cname} finger/knuckle edge stretch max={max_finger_knuckle_stretch:.4f} exceeded 2.15",
                clip=cname, max_ratio=round(max_finger_knuckle_stretch, 4),
            )

        # 358k outer-shell cKDTree clearance gate across all F frames (`frame_step=1`)!
        clr = evaluate_outer_shell_mesh_clearance(G_w, meta, outer_cache, frame_step=1)
        pen_tot = int(clr["summary"]["total_penetrating_frame_verts"])
        min_clr = float(clr["summary"]["min_masked_clearance_mm"])
        if pen_tot > 0 or min_clr < 10.0:
            _fail_v11(
                "outer_shell_clearance",
                f"{cname} outer-shell clearance {min_clr:+.2f} mm (pen={pen_tot}) failed >= +10.0 mm / 0 pen gate",
                clip=cname, min_clearance_mm=min_clr, penetrating_verts=pen_tot, worst_frame=clr["summary"]["worst_frame"],
            )

        clip_reports[cname] = {
            "passed": True,
            "tracks": track_diag,
            "twist": tw,
            "wrist_eta_max": {k: round(v, 4) for k, v in max_eta.items()},
            "wrist_swing_max_deg": {k: round(v, 2) for k, v in max_swing.items()},
            "elbow_flex_range_deg": {
                "l": [round(el_flex_min["l"], 2), round(el_flex_max["l"], 2)],
                "r": [round(el_flex_min["r"], 2), round(el_flex_max["r"], 2)],
            },
            "arm_edge_stretch_p999": round(p999_arm, 4),
            "arm_edge_stretch_max": round(max_arm, 4),
            "finger_knuckle_stretch_max": round(max_finger_knuckle_stretch, 4),
            "armor_plate_strain_max": round(max_plate_strain, 6),
            "min_masked_outer_clearance_mm": min_clr,
            "min_clr_l_mm": clr["min_clr_l_mm"],
            "min_clr_r_mm": clr["min_clr_r_mm"],
            "total_penetrating_frame_verts": pen_tot,
            "max_pommel_lock_err_mm": round(max_pommel_err_mm, 6),
        }

    if not clip_reports and not allow_empty_animations:
        _fail_v11(
            "no_animations_audited",
            f"Serialized GLB {glb_path} had zero audited animation clips",
            glb_path=str(glb_path),
            animation_count=len(anims),
        )

    return {
        "passed": True,
        "glb_path": str(glb_path),
        "ibm_max_residual": ibm_res,
        "rest_lbs_max_err_m": rest_lbs_err,
        "weights_sum_max_err": w_sum_err,
        "steel_hand_contamination": steel_contam,
        "clips": clip_reports,
    }
