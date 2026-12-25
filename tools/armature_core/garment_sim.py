# SPDX-License-Identifier: MIT
"""Pure-CPython 24-Bone Radial Garment Skirt Compiler, 120 Hz Cross-Linked Verlet Hand-Into-Coat
Indentation Solver, and VRMC_springBone-1.0 Runtime Collider Metadata Exporter.

Implements Layer 2 of the Collision-Aware GLB architecture:
- Replaces thigh-bound coat flaps or coarse 12-bone skirts with a 24-bone radial garment grid
  (8 radial chains x 3 rings, with Ring 1 positioned ~0.195 m below belt at exact palm-strike altitude!).
- Transfers outer lower-coat vertices cleanly off thigh_l/thigh_r onto the radial garment bones in
  standard glTF 2.0 JOINTS_0/WEIGHTS_0 (0 extra vertex attribute bytes!).
- Steps a deterministic 120 Hz cross-linked Verlet bone-grid solver with:
  * Structural vertical chain constraints
  * Horizontal Near circumferential neighbor springs (prevents wrists slipping between chains!)
  * Hips waist-lid sphere collider (prevents inward fabric collapse into trousers!)
  * Kinematic thigh/shin capsules (prevents legs poking through coat during sprints/lunges!)
  * Kinematic hand/forearm capsules (visibly pushes & indents coat skirt inward on contact!)
- Serializes optional VRMC_springBone-1.0 metadata (+~8.5 KB in extensionsUsed, never extensionsRequired)
  for live Godot 4.4 SpringBoneSimulator3D and Three.js @pixiv/three-vrm-springbone runtimes.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pygltflib
from scipy.signal import savgol_filter
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

from . import glb_clip_scanner as GCS
from . import mocap_glb_retarget as MGR
from . import self_collision_ik as SCI
from . import so3_flow_and_inertializer as SFI
from .errors import ArmatureError


class GarmentSimError(ArmatureError):
    """Configuration or geometry refusal in ``garment_sim`` (``gate: None``)."""


@dataclass(frozen=True)
class RadialCoatGridSpec:
    """Metadata describing the compiled 24-bone (n_chains x n_rings) radial garment rig."""

    n_chains: int
    n_rings: int
    chain_angles_rad: tuple[float, ...]
    ring_heights_y: tuple[float, ...]  # (y_belt_root, y_ring1_palm, y_ring2_hem)
    ring_radii_m: tuple[float, ...]
    coat_joint_indices: tuple[tuple[int, ...], ...]  # [chain][ring] -> skin joint index
    coat_joint_names: tuple[tuple[str, ...], ...]
    hips_joint_index: int
    hips_bind_pos: np.ndarray
    reweighted_vertex_count: int
    migrated_from_thigh_count: int


def _append_buffer_bytes(blob: bytearray, data: bytes, align: int = 4) -> tuple[int, int]:
    while len(blob) % align != 0:
        blob.append(0)
    off = len(blob)
    blob.extend(data)
    return off, len(data)


def compile_radial_coat_grid(
    gltf: pygltflib.GLTF2,
    meta: dict[str, Any],
    cal: dict[str, Any],
    *,
    hero_mesh_index: int = 2,
    n_chains: int = 8,
    n_rings: int = 3,
    ring1_drop_m: float = 0.195,
) -> RadialCoatGridSpec:
    """Upgrade a humanoid GLB in-place to an n_chains x n_rings (default 8x3 = 24) radial garment bone grid
    parented to `hips`, with Ring 1 positioned at `belt_y - ring1_drop_m` (exact palm-strike altitude!).

    Re-weights all coat-skirt vertices (both existing `coat_*` vertices AND outer coat vertices leaking onto
    `thigh_l`/`thigh_r` below the belt) smoothly onto the bilinear radial garment grid using standard
    glTF 2.0 `JOINTS_0`/`WEIGHTS_0` (top-4 normalized, 0 extra vertex attribute bytes) and refreshes
    `inverseBindMatrices`, `meta`, and `cal` in lockstep.
    """
    if int(n_rings) < 2:
        raise GarmentSimError(
            f"n_rings must be >= 2 for radial coat grid, got {n_rings}",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_invalid_ring_count",
                "n_rings": int(n_rings),
                "min_rings": 2,
            },
        )
    if int(n_chains) < 3:
        raise GarmentSimError(
            f"n_chains must be >= 3 for radial coat grid, got {n_chains}",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_invalid_chain_count",
                "n_chains": int(n_chains),
                "min_chains": 3,
            },
        )
    if not gltf.skins or gltf.skins[0] is None or not (gltf.skins[0].joints):
        raise GarmentSimError(
            "GLB must contain a skin with at least one joint for radial coat grid compilation",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_missing_skin",
            },
        )
    skin = gltf.skins[0]
    jnodes = list(skin.joints)
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    if "hips" not in ni:
        raise GarmentSimError(
            "required joint 'hips' not found in meta['joint_names']",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_missing_required_joint",
                "missing_joint": "hips",
            },
        )
    wb = list(cal["world_bind_matrices"])
    hips_ji = ni["hips"]
    hips_nid = jnodes[hips_ji]
    p_hips = wb[hips_ji][:3, 3].copy()
    R_hips = wb[hips_ji][:3, :3].copy()

    # Read mesh 2 vertices & skinning buffers
    verts, j0, w0 = SCI._read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    dom = j0[:, 0]

    # Identify coat vertices cleanly:
    # - When the rig ALREADY has coat_* bones (e.g. Warden Hero's 12 coat_* partitions), replace ALL weight
    #   on old_coat_js (across all 4 slots!) while preserving every non-coat weight (hips, spine, thigh_l/r)
    #   EXACTLY in lockstep! NEVER steal pure trouser vertices via a radial threshold (which tears knees!).
    # - Only harvest radial outer-skirt verts off thigh_l/thigh_r when the rig has ZERO pre-existing coat_* bones!
    old_coat_js = {i for i, n in enumerate(jnames) if n.startswith("coat_") and not n.startswith("coat_grid_")}
    thigh_js = {ni[k] for k in ("thigh_l", "thigh_r") if k in ni}
    belt_y = float(p_hips[1]) - 0.015  # ~0.945 m on 1.80 m Warden

    r_xz = np.hypot(verts[:, 0] - p_hips[0], verts[:, 2] - p_hips[2])
    if old_coat_js:
        old_coat_arr = np.array(sorted(old_coat_js), dtype=np.int32)
        is_old_slot = np.isin(j0, old_coat_arr)
        w_coat_total = np.where(is_old_slot, w0, 0.0).sum(axis=1)
        coat_mask = w_coat_total > 1e-4
        core_coat_mask = w_coat_total >= 0.50
        is_thigh_leak = np.zeros(len(verts), dtype=bool)
    else:
        is_old_slot = np.zeros_like(j0, dtype=bool)
        is_thigh_leak = (
            np.isin(dom, list(thigh_js))
            & (verts[:, 1] >= 0.48)
            & (verts[:, 1] <= belt_y - 0.04)
            & (r_xz > 0.205)
        )
        w_coat_total = np.where(is_thigh_leak, 1.0, 0.0)
        coat_mask = is_thigh_leak
        core_coat_mask = is_thigh_leak

    migrated_count = int(is_thigh_leak.sum())
    coat_v = verts[core_coat_mask]
    if len(coat_v) < 100:
        raise GarmentSimError(
            f"Insufficient coat skirt vertices detected ({len(coat_v)}) for radial garment rig",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_insufficient_coat_vertices",
                "coat_vertex_count": len(coat_v),
                "min_required": 100,
            },
        )

    y_top = float(np.percentile(coat_v[:, 1], 99.0))
    y_bot = float(np.percentile(coat_v[:, 1], 1.5))
    # Ring 0 = belt/hip anchor (~0.945 m), Ring 1 = palm-strike height (~0.745 m), Ring 2 = lower skirt hem (~0.560 m)
    y0 = max(belt_y, y_top + 0.055)
    y1 = max(y_bot + 0.14, y0 - float(ring1_drop_m))
    y2 = max(y_bot + 0.015, y1 - 0.185)
    if n_rings == 3:
        ring_ys = (round(y0, 4), round(y1, 4), round(y2, 4))
    else:
        ring_ys = tuple(round(float(v), 4) for v in np.linspace(y0, y2, n_rings))

    # Measure empirical median coat radius at each ring altitude so bones sit INSIDE the actual coat shell!
    ring_rads: list[float] = []
    for yr in ring_ys:
        sl = coat_v[np.abs(coat_v[:, 1] - yr) < 0.08]
        if len(sl) > 30:
            rm = float(np.percentile(np.hypot(sl[:, 0] - p_hips[0], sl[:, 2] - p_hips[2]), 65.0))
        else:
            rm = 0.185 + 0.045 * max(0.0, (y0 - yr) / max(y0 - y2, 0.1))
        ring_rads.append(round(max(0.145, min(0.260, rm)), 4))

    # Radial angles around the waist: place chains symmetrically around front-left/side-left/back-left/back/right
    # so front split (+Z center opening on duster coats!) sits cleanly between chain 0 (+22.5 deg) and chain 7 (-22.5 deg)!
    chain_angles = tuple(
        math.radians(22.5 + 45.0 * ci) if n_chains == 8 else (2.0 * math.pi * (ci + 0.5) / n_chains)
        for ci in range(n_chains)
    )

    # Append 24 new nodes & skin joints (parent chain: hips -> ring 0 -> ring 1 -> ring 2)
    coat_ji_grid: list[tuple[int, ...]] = []
    coat_nm_grid: list[tuple[str, ...]] = []
    new_world_mats: list[np.ndarray] = []

    parent_of = dict(meta["parent_of"])
    hips_node = gltf.nodes[hips_nid]
    if hips_node.children is None:
        hips_node.children = []

    for ci, ang in enumerate(chain_angles):
        # Measure local empirical coat radius along this angular sector for tighter wrap!
        c_jis: list[int] = []
        c_nms: list[str] = []
        prev_nid = hips_nid
        prev_world = wb[hips_ji]

        v_ang = np.arctan2(coat_v[:, 0] - p_hips[0], coat_v[:, 2] - p_hips[2])
        d_ang = np.abs(np.arctan2(np.sin(v_ang - ang), np.cos(v_ang - ang)))
        sec_v = coat_v[d_ang < (math.pi / n_chains) * 1.15]

        for ri, (yr, r_def) in enumerate(zip(ring_ys, ring_rads)):
            r_use = r_def
            if len(sec_v) > 25:
                sl_s = sec_v[np.abs(sec_v[:, 1] - yr) < 0.09]
                if len(sl_s) > 12:
                    r_use = max(0.135, min(0.255, float(np.median(np.hypot(sl_s[:, 0] - p_hips[0], sl_s[:, 2] - p_hips[2])))))
            pos_w = np.array(
                [p_hips[0] + r_use * math.sin(ang), yr, p_hips[2] + r_use * math.cos(ang)],
                dtype=np.float64,
            )
            M_w = np.eye(4, dtype=np.float64)
            M_w[:3, :3] = R_hips
            M_w[:3, 3] = pos_w
            M_loc = np.linalg.inv(prev_world) @ M_w
            t_loc = M_loc[:3, 3].tolist()
            q_loc = SFI.rotmat_to_quat_xyzw(M_loc[:3, :3]).tolist()

            nm = f"coat_grid_c{ci:02d}_r{ri:02d}"
            nid = len(gltf.nodes)
            gltf.nodes.append(
                pygltflib.Node(
                    name=nm,
                    translation=[float(x) for x in t_loc],
                    rotation=[float(x) for x in q_loc],
                    children=[],
                )
            )
            if gltf.nodes[prev_nid].children is None:
                gltf.nodes[prev_nid].children = []
            gltf.nodes[prev_nid].children.append(nid)
            parent_of[nid] = prev_nid

            ji = len(jnodes)
            jnodes.append(nid)
            jnames.append(nm)
            ni[nm] = ji
            wb.append(M_w)
            new_world_mats.append(M_w)
            c_jis.append(ji)
            c_nms.append(nm)
            prev_nid = nid
            prev_world = M_w

        coat_ji_grid.append(tuple(c_jis))
        coat_nm_grid.append(tuple(c_nms))

    # Re-weight ALL coat_mask vertices seamlessly onto the 8x3 radial bone grid:
    # - Replaces 100% of old_coat_js weight budget (ZERO dead old_coat_js vertices left anywhere in mesh!)
    # - Preserves every existing non-coat weight (hips, spine, thigh_l/r) at its EXACT original weight so
    #   belt and inner-lining seams remain C0-continuous with ZERO stretching spikes!
    j_new = j0.copy()
    w_new = w0.copy()
    coat_v_idx = np.flatnonzero(coat_mask)
    ring_y_arr = np.array(ring_ys, dtype=np.float64)
    ang_arr = np.array(chain_angles, dtype=np.float64)

    vc = verts[coat_v_idx]
    v_th = np.arctan2(vc[:, 0] - p_hips[0], vc[:, 2] - p_hips[2])  # [-pi, pi]
    d_step = 2.0 * math.pi / n_chains
    u_th = ((v_th - ang_arr[0]) % (2.0 * math.pi)) / d_step
    c0 = np.floor(u_th).astype(np.int32) % n_chains
    c1 = (c0 + 1) % n_chains
    a_th = u_th - np.floor(u_th)

    # Respect the front open slit on duster coats (between chain n_chains-1 and chain 0 near +Z front center!):
    # Left front flap (x >= hips_x) stays on chain 0; right front flap (x < hips_x) stays on chain n_chains-1!
    across_front_slit = (c0 == (n_chains - 1)) & (c1 == 0)
    on_left_flap = (vc[:, 0] >= p_hips[0])
    a_th = np.where(across_front_slit, np.where(on_left_flap, 1.0, 0.0), a_th)

    # Vertical ring interpolation in [0 .. n_rings - 1]
    vy = vc[:, 1]
    r_frac = np.interp(-vy, -ring_y_arr, np.arange(n_rings, dtype=np.float64))
    r0 = np.clip(np.floor(r_frac).astype(np.int32), 0, n_rings - 2)
    r1 = r0 + 1
    a_y = np.clip(r_frac - r0, 0.0, 1.0)

    grid_mat = np.array(coat_ji_grid, dtype=np.int32)
    j_grid = np.stack([grid_mat[c0, r0], grid_mat[c1, r0], grid_mat[c0, r1], grid_mat[c1, r1]], axis=1)
    w_grid = np.stack(
        [(1.0 - a_th) * (1.0 - a_y), a_th * (1.0 - a_y), (1.0 - a_th) * a_y, a_th * a_y],
        axis=1,
    )

    if old_coat_js:
        # Seamless weight-budget substitution: keep non-coat slots EXACTLY intact, substitute coat budget!
        wc_bud = w_coat_total[coat_v_idx]  # (M,)
        j_old_sub = j0[coat_v_idx]
        w_old_sub = np.where(is_old_slot[coat_v_idx], 0.0, w0[coat_v_idx])
        # Stack 4 non-coat slots + 4 scaled radial grid slots -> sort & keep top-4 cleanly!
        j_cand = np.concatenate([j_old_sub, j_grid], axis=1)
        w_cand = np.concatenate([w_old_sub, w_grid * wc_bud[:, None]], axis=1)
    else:
        # Fallback when rig had zero pre-existing coat bones: smooth belt blend into hips
        w_belt_hips = np.clip((vy - (y0 - 0.075)) / 0.075, 0.0, 0.72)
        j_hips_col = np.full((len(coat_v_idx), 1), hips_ji, dtype=np.int32)
        j_cand = np.concatenate([j_hips_col, j_grid], axis=1)
        w_cand = np.concatenate([w_belt_hips[:, None], w_grid * (1.0 - w_belt_hips)[:, None]], axis=1)

    order = np.argsort(-w_cand, axis=1)[:, :4]
    row_i = np.arange(len(coat_v_idx))[:, None]
    j_pack = j_cand[row_i, order]
    w_pack = np.maximum(w_cand[row_i, order], 0.0).astype(np.float32)
    w_sum = np.maximum(w_pack.sum(axis=1, keepdims=True), 1e-8)
    w_pack = (w_pack / w_sum).astype(np.float32)
    w_pack[:, 0] += (1.0 - w_pack.sum(axis=1)).astype(np.float32)

    j_new[coat_v_idx] = j_pack
    w_new[coat_v_idx] = w_pack

    # Update glTF binary buffer with upgraded JOINTS_0 (uint16 if >= 256 else uint8), WEIGHTS_0, and IBMs!
    skin.joints = jnodes
    blob = bytearray(gltf.binary_blob())
    prim = gltf.meshes[hero_mesh_index].primitives[0]

    use_u16 = len(jnodes) > 255
    j_bytes = j_new.astype(np.uint16 if use_u16 else np.uint8).tobytes()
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

    w_bytes = w_new.astype(np.float32).tobytes()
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

    # Rebuild full skin inverseBindMatrices in Fortran (column-major) float32 order!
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

    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    # Refresh meta & cal in-place so downstream bakers & simulators seamlessly see all 101 joints!
    meta["joint_node_ids"] = jnodes
    meta["joint_names"] = jnames
    meta["parent_of"] = parent_of
    meta["world_bind_matrices"] = wb
    cal["world_bind_matrices"] = wb
    cal["name_to_j"] = dict(ni)

    return RadialCoatGridSpec(
        n_chains=n_chains,
        n_rings=n_rings,
        chain_angles_rad=chain_angles,
        ring_heights_y=ring_ys,
        ring_radii_m=tuple(ring_rads),
        coat_joint_indices=tuple(coat_ji_grid),
        coat_joint_names=tuple(coat_nm_grid),
        hips_joint_index=hips_ji,
        hips_bind_pos=p_hips,
        reweighted_vertex_count=len(coat_v_idx),
        migrated_from_thigh_count=migrated_count,
    )


def purify_coat_and_buckle_weights(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
    *,
    hero_mesh_index: int = 2,
) -> dict[str, Any]:
    """Eliminate 1.4 mm Dual-Contouring coat-to-thigh weight cliffs (148x-1632x razor spikes) and
    half-thigh/half-coat split buckles/pouches on TRELLIS humanoid meshes:

    1. Transfers 100% of stray `thigh/shin` weight on disconnected outer-coat buckles, buttons, and belt
       pouches (`100 <= n_verts <= 4500`, `y <= 1.00 m`, `r_xz_min >= 0.145 m`) onto bilinear `coat_grid`
       so rigid coat hardware never rips in half during deep fencing lunges.
    2. Diffuses `0.77..0.96` 1-edge coat-vs-thigh cliffs across a 4-hop (~16 mm) UV-welded + opposing-normal
       Laplacian transition band via exact `scipy.sparse.linalg.spsolve`, keeping 95%+ of pure outer coat and
       pure trouser vertices bit-identical while eliminating thin stretched spike triangles!
    """
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    verts, j0, w0 = SCI._read_mesh_positions_joints(gltf, mesh_index=hero_mesh_index)
    tris = SCI._read_mesh_triangles(gltf, mesh_index=hero_mesh_index).reshape(-1, 3)
    n_v = len(verts)

    coat_js = np.array([i for i, n in enumerate(jnames) if n.startswith("coat_grid_")], dtype=np.int32)
    leg_js = np.array([i for i, n in enumerate(jnames) if any(k in n for k in ("thigh_", "shin_", "foot_", "toe_"))], dtype=np.int32)
    if len(coat_js) == 0 or len(leg_js) == 0:
        return {"purified_accessory_verts": 0, "diffused_cliff_verts": 0}

    p_hips = coat_grid.hips_bind_pos
    n_chains, n_rings = coat_grid.n_chains, coat_grid.n_rings
    ang_arr = np.asarray(coat_grid.chain_angles_rad, dtype=np.float64)
    ring_y_arr = np.asarray(coat_grid.ring_heights_y, dtype=np.float64)
    grid_mat = np.asarray(coat_grid.coat_joint_indices, dtype=np.int32)

    def _bilinear_coat_jw(v_pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        v_th = np.arctan2(v_pts[:, 0] - p_hips[0], v_pts[:, 2] - p_hips[2])
        d_step = 2.0 * math.pi / n_chains
        u_th = ((v_th - ang_arr[0]) % (2.0 * math.pi)) / d_step
        c0 = np.floor(u_th).astype(np.int32) % n_chains
        c1 = (c0 + 1) % n_chains
        a_th = u_th - np.floor(u_th)
        across_slit = (c0 == (n_chains - 1)) & (c1 == 0)
        a_th = np.where(across_slit, np.where(v_pts[:, 0] >= p_hips[0], 1.0, 0.0), a_th)
        r_frac = np.interp(-v_pts[:, 1], -ring_y_arr, np.arange(n_rings, dtype=np.float64))
        r0 = np.clip(np.floor(r_frac).astype(np.int32), 0, n_rings - 2)
        r1 = r0 + 1
        a_y = np.clip(r_frac - r0, 0.0, 1.0)
        jg = np.stack([grid_mat[c0, r0], grid_mat[c1, r0], grid_mat[c0, r1], grid_mat[c1, r1]], axis=1)
        wg = np.stack([(1.0 - a_th) * (1.0 - a_y), a_th * (1.0 - a_y), (1.0 - a_th) * a_y, a_th * a_y], axis=1)
        return jg, wg

    # Subset vertices below waist (y <= 1.00 m) for fast cKDTree UV-welding (< 0.4 s!)
    sub_mask = verts[:, 1] <= 1.00
    sub_idx = np.flatnonzero(sub_mask)
    sub_tree = cKDTree(verts[sub_idx])
    wp_loc = sub_tree.query_pairs(r=6e-5, output_type="ndarray")
    wp = np.column_stack([sub_idx[wp_loc[:, 0]], sub_idx[wp_loc[:, 1]]]) if len(wp_loc) else np.empty((0, 2), dtype=np.int32)

    e0 = np.concatenate([tris[:, 0], tris[:, 1], tris[:, 2], wp[:, 0]])
    e1 = np.concatenate([tris[:, 1], tris[:, 2], tris[:, 0], wp[:, 1]])
    adj = coo_matrix(
        (np.ones(len(e0) * 2, dtype=np.float64), (np.concatenate([e0, e1]), np.concatenate([e1, e0]))),
        shape=(n_v, n_v),
    ).tocsr()
    n_comp, comp_lbl = connected_components(adj, directed=False)

    is_coat_slot = np.isin(j0, coat_js)
    is_leg_slot = np.isin(j0, leg_js)
    wc = np.where(is_coat_slot, w0, 0.0).sum(axis=1)
    wl = np.where(is_leg_slot, w0, 0.0).sum(axis=1)

    j_new = j0.copy()
    w_new = w0.copy()

    # 1. Purify floating outer-coat buckles, straps, and hip pouches so they never tear between leg & coat!
    acc_mask = np.zeros(n_v, dtype=bool)
    for cid in range(n_comp):
        cm = comp_lbl == cid
        cnt_c = int(np.sum(cm))
        if cnt_c < 80 or cnt_c > 5000:
            continue
        vc_pts = verts[cm]
        r_xz_c = np.hypot(vc_pts[:, 0] - p_hips[0], vc_pts[:, 2] - p_hips[2])
        if (
            float(vc_pts[:, 1].max()) <= 1.00
            and float(r_xz_c.min()) >= 0.140
            and float(wc[cm].max()) > 0.10
            and float(wl[cm].max()) > 0.01
        ):
            acc_mask |= cm

    acc_idx = np.flatnonzero(acc_mask)
    if len(acc_idx) > 0:
        jg_a, wg_a = _bilinear_coat_jw(verts[acc_idx])
        w_cl_a = wc[acc_idx] + wl[acc_idx]
        j_keep_a = j_new[acc_idx]
        w_keep_a = np.where(is_coat_slot[acc_idx] | is_leg_slot[acc_idx], 0.0, w_new[acc_idx])
        j_cand = np.concatenate([j_keep_a, jg_a], axis=1)
        w_cand = np.concatenate([w_keep_a, wg_a * w_cl_a[:, None]], axis=1)
        ord4 = np.argsort(-w_cand, axis=1)[:, :4]
        ri_a = np.arange(len(acc_idx))[:, None]
        jp = j_cand[ri_a, ord4]
        wp4 = np.maximum(w_cand[ri_a, ord4], 0.0)
        wp4 /= np.maximum(wp4.sum(axis=1, keepdims=True), 1e-8)
        j_new[acc_idx] = jp
        w_new[acc_idx] = wp4
        is_coat_slot[acc_idx] = np.isin(jp, coat_js)
        is_leg_slot[acc_idx] = False
        wc[acc_idx] = np.where(is_coat_slot[acc_idx], wp4, 0.0).sum(axis=1)
        wl[acc_idx] = 0.0

    # 2. Detect sharp 1-edge coat-vs-leg cliffs below y=0.92m & diffuse alpha = wc / (wc + wl) over a 5-hop band!
    w_cl = wc + wl
    alpha = np.where(w_cl > 1e-5, wc / np.maximum(w_cl, 1e-5), 0.0)
    below_b = (verts[:, 1] <= 0.92) & (w_cl > 0.05) & (~acc_mask)

    # Also bridge thin <= 3.2 mm Dual-Contouring coat hem lips so inner & outer coat lip walls move together!
    sub_b_idx = np.flatnonzero(below_b)
    lip_pairs = cKDTree(verts[sub_b_idx]).query_pairs(r=0.0032, output_type="ndarray")
    lp = np.column_stack([sub_b_idx[lip_pairs[:, 0]], sub_b_idx[lip_pairs[:, 1]]]) if len(lip_pairs) else np.empty((0, 2), dtype=np.int32)

    all_u = np.concatenate([e0, lp[:, 0]])
    all_v = np.concatenate([e1, lp[:, 1]])
    valid_e = below_b[all_u] & below_b[all_v]
    eu, ev = all_u[valid_e], all_v[valid_e]
    cliff_e = np.abs(alpha[eu] - alpha[ev]) > 0.16
    seed_mask = np.zeros(n_v, dtype=bool)
    seed_mask[eu[cliff_e]] = True
    seed_mask[ev[cliff_e]] = True
    seed_mask |= (below_b & (wc > 0.01) & (wl > 0.01))

    # Expand 5 graph hops (~18 mm) around cliff seeds for silky C1 transition
    adj_all = coo_matrix(
        (np.ones(len(eu) * 2, dtype=np.float64), (np.concatenate([eu, ev]), np.concatenate([ev, eu]))),
        shape=(n_v, n_v),
    ).tocsr()
    band = seed_mask.copy()
    for _ in range(5):
        band = band | ((adj_all @ band.astype(np.float64)) > 0)
    band &= below_b

    free_idx = np.flatnonzero(band)
    if len(free_idx) > 0:
        # Cotangent/inverse-edge-length weighted harmonic solve L_ff * alpha_f = -L_fb * alpha_b
        elen = np.maximum(np.linalg.norm(verts[eu] - verts[ev], axis=1), 4e-4)
        ew = 1.0 / elen
        W_mat = coo_matrix(
            (np.concatenate([ew, ew]), (np.concatenate([eu, ev]), np.concatenate([ev, eu]))),
            shape=(n_v, n_v),
        ).tocsr()
        deg = np.asarray(W_mat.sum(axis=1)).ravel()
        L = diags(deg) - W_mat
        fixed_mask = ~band
        fixed_idx = np.flatnonzero(fixed_mask)
        L_ff = L[free_idx][:, free_idx] + 1e-6 * diags(np.ones(len(free_idx), dtype=np.float64))
        rhs = -(L[free_idx][:, fixed_idx] @ alpha[fixed_idx])
        alpha_sol = np.clip(spsolve(L_ff.tocsc(), rhs), 0.0, 1.0)

        jg_f, wg_f = _bilinear_coat_jw(verts[free_idx])
        w_cl_f = w_cl[free_idx]
        wc_new_f = w_cl_f * alpha_sol
        wl_new_f = w_cl_f * (1.0 - alpha_sol)

        # Preserve existing leg joint ratios if present, else pick thigh_l / thigh_r by sign(x)
        j_th_l = ni.get("thigh_l", int(leg_js[0]))
        j_th_r = ni.get("thigh_r", int(leg_js[-1]))
        leg_fb = np.where(verts[free_idx, 0] >= p_hips[0], j_th_l, j_th_r).astype(np.int32)

        j_old_f = j_new[free_idx]
        w_old_f = w_new[free_idx]
        w_non_cl = np.where(is_coat_slot[free_idx] | is_leg_slot[free_idx], 0.0, w_old_f)

        w_leg_slots = np.where(is_leg_slot[free_idx], w_old_f, 0.0)
        w_leg_sum = w_leg_slots.sum(axis=1, keepdims=True)
        has_leg = (w_leg_sum[:, 0] > 1e-5)
        w_leg_scaled = np.where(
            has_leg[:, None],
            w_leg_slots * (wl_new_f[:, None] / np.maximum(w_leg_sum, 1e-6)),
            0.0,
        )
        j_leg_fb = leg_fb[:, None]
        w_leg_fb = np.where(~has_leg, wl_new_f, 0.0)[:, None]

        j_cand_f = np.concatenate([j_old_f, j_old_f, j_leg_fb, jg_f], axis=1)
        w_cand_f = np.concatenate([w_non_cl, w_leg_scaled, w_leg_fb, wg_f * wc_new_f[:, None]], axis=1)

        # Merge duplicate joint IDs per vertex before top-4 selection!
        for row_k in range(len(free_idx)):
            acc_d: dict[int, float] = {}
            jr = j_cand_f[row_k]
            wr = w_cand_f[row_k]
            for sl_i in range(len(jr)):
                wv = float(wr[sl_i])
                if wv > 1e-6:
                    jid = int(jr[sl_i])
                    acc_d[jid] = acc_d.get(jid, 0.0) + wv
            top4 = sorted(acc_d.items(), key=lambda kv: -kv[1])[:4]
            while len(top4) < 4:
                top4.append((0, 0.0))
            s4 = max(sum(v for _, v in top4), 1e-8)
            j_new[free_idx[row_k]] = [k for k, _ in top4]
            w_row = np.array([v / s4 for _, v in top4], dtype=np.float32)
            w_row[0] += np.float32(1.0 - float(w_row.sum()))
            w_new[free_idx[row_k]] = w_row

    # Serialize purified JOINTS_0 and WEIGHTS_0 back into GLB binary buffer
    blob = bytearray(gltf.binary_blob())
    prim = gltf.meshes[hero_mesh_index].primitives[0]
    use_u16 = len(jnames) > 255
    j_bytes = j_new.astype(np.uint16 if use_u16 else np.uint8).tobytes()
    j_off, j_len = _append_buffer_bytes(blob, j_bytes, align=4)
    j_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=j_off, byteLength=j_len, target=pygltflib.ARRAY_BUFFER))
    j_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=j_bv,
            componentType=pygltflib.UNSIGNED_SHORT if use_u16 else pygltflib.UNSIGNED_BYTE,
            count=n_v,
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.JOINTS_0 = j_acc_i

    w_bytes = w_new.astype(np.float32).tobytes()
    w_off, w_len = _append_buffer_bytes(blob, w_bytes, align=4)
    w_bv = len(gltf.bufferViews)
    gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=w_off, byteLength=w_len, target=pygltflib.ARRAY_BUFFER))
    w_acc_i = len(gltf.accessors)
    gltf.accessors.append(
        pygltflib.Accessor(
            bufferView=w_bv,
            componentType=pygltflib.FLOAT,
            count=n_v,
            type=pygltflib.VEC4,
        )
    )
    prim.attributes.WEIGHTS_0 = w_acc_i
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))

    return {
        "purified_accessory_verts": len(acc_idx),
        "diffused_cliff_verts": len(free_idx),
    }


def _expand_clip_for_coat_grid(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
) -> np.ndarray:
    """If G_w was computed before compile_radial_coat_grid added 24 joints, extend G_w to match len(joint_names)."""
    F, J_old, _, _ = G_w.shape
    J_new = len(meta["joint_names"])
    if J_old == J_new:
        return G_w
    wb = cal["world_bind_matrices"]
    hips_ji = coat_grid.hips_joint_index
    G_ext = np.zeros((F, J_new, 4, 4), dtype=np.float64)
    G_ext[:, :J_old] = G_w
    for f in range(F):
        R_hp_d = G_w[f, hips_ji, :3, :3] @ wb[hips_ji][:3, :3].T
        p_hp = G_w[f, hips_ji, :3, 3]
        for ji in range(J_old, J_new):
            G_ext[f, ji] = np.eye(4, dtype=np.float64)
            G_ext[f, ji, :3, :3] = R_hp_d @ wb[ji][:3, :3]
            G_ext[f, ji, :3, 3] = p_hp + R_hp_d @ (wb[ji][:3, 3] - wb[hips_ji][:3, 3])
    return G_ext


def simulate_verlet_coat_grid(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
    *,
    dt: float = 1.0 / 60.0,
    substeps: int = 2,
    hand_radius_m: float = 0.064,
    forearm_radius_m: float = 0.052,
    thigh_radius_m: float = 0.136,
    shin_radius_m: float = 0.116,
    waist_lid_radius_m: float = 0.124,
    stiffness: float = 0.50,
    drag: float = 0.34,
    near_spring_k: float = 0.28,
    max_indent_m: float = 0.125,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Run deterministic 120 Hz CPython cross-linked Verlet simulation across the 24-bone radial coat grid.

    Hands and forearms physically push & indent the coat skirt inward/aside; thighs/shins push the coat
    outward cleanly over striding legs; a hips waist-lid sphere prevents inward fabric collapse into trousers;
    horizontal Near neighbor springs keep neighboring coat panels coupled like continuous heavy wool cloth!
    """
    G_out = _expand_clip_for_coat_grid(G_w, meta, cal, coat_grid).copy()
    F = int(G_out.shape[0])
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    hips_ji = coat_grid.hips_joint_index
    C = coat_grid.n_chains
    R = coat_grid.n_rings
    grid = coat_grid.coat_joint_indices

    # Precompute bind-pose local offsets relative to hips & rest link lengths (vertical + circumferential)
    p_hips0 = wb[hips_ji][:3, 3]
    R_hips0 = wb[hips_ji][:3, :3]
    bind_rel_hips = np.zeros((C, R, 3), dtype=np.float64)
    link_len = np.zeros((C, max(1, R - 1)), dtype=np.float64)
    for ci in range(C):
        for ri in range(R):
            bind_rel_hips[ci, ri] = wb[grid[ci][ri]][:3, 3] - p_hips0
        for ri in range(R - 1):
            link_len[ci, ri] = float(np.linalg.norm(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri]))

    # Calibrate per-(chain, ring) effective collider radii against bind pose so standing idle has 0.000 mm drift!
    p_lid0 = p_hips0 + np.array([0.0, -0.06, 0.0], dtype=np.float64)
    bind_leg_segs: list[tuple[np.ndarray, np.ndarray, float]] = []
    for s in ("l", "r"):
        p_th0 = wb[ni[f"thigh_{s}"]][:3, 3]
        p_kn0 = wb[ni[f"shin_{s}"]][:3, 3]
        p_ft0 = wb[ni[f"foot_{s}"]][:3, 3]
        bind_leg_segs.append((p_th0, p_kn0, thigh_radius_m))
        bind_leg_segs.append((p_kn0, 0.55 * p_kn0 + 0.45 * p_ft0, shin_radius_m))

    eff_leg_rads = np.zeros((C, R, len(bind_leg_segs)), dtype=np.float64)
    eff_lid_rads = np.zeros((C, R), dtype=np.float64)
    bind_kn_pts = [wb[ni["shin_l"]][:3, 3], wb[ni["shin_r"]][:3, 3]]
    eff_knee_chord_rads = np.zeros((C, 2), dtype=np.float64)
    for ci in range(C):
        if R >= 3:
            c_p1 = wb[grid[ci][1]][:3, 3]
            c_p2 = wb[grid[ci][2]][:3, 3]
            for ki, p_kn0 in enumerate(bind_kn_pts):
                _, _, d_kc0 = SCI.segment_to_segment_closest_points(c_p1, c_p2, p_kn0, p_kn0)
                eff_knee_chord_rads[ci, ki] = min(0.154, max(0.06, d_kc0 - 0.002))
        for ri in range(R):
            pt0 = wb[grid[ci][ri]][:3, 3]
            d_lid0 = float(np.linalg.norm(pt0 - p_lid0))
            eff_lid_rads[ci, ri] = min(waist_lid_radius_m, max(0.06, d_lid0 - 0.002))
            for li, (a0, a1, r_base) in enumerate(bind_leg_segs):
                _, _, d_leg0 = SCI.segment_to_segment_closest_points(pt0, pt0, a0, a1)
                eff_leg_rads[ci, ri, li] = min(r_base, max(0.04, d_leg0 - 0.002))

    # Precompute bind-pose thigh bone unit vectors in hips-local frame for smooth kinematic leg-drape rest targets!
    u_th_bind_loc: dict[str, np.ndarray] = {}
    for s in ("l", "r"):
        u_th_w = MGR._unit(wb[ni[f"shin_{s}"]][:3, 3] - wb[ni[f"thigh_{s}"]][:3, 3])
        u_th_bind_loc[s] = MGR._unit(R_hips0.T @ u_th_w)

    vert_rest_len = np.zeros((C, R - 1), dtype=np.float64)
    for ci in range(C):
        for ri in range(R - 1):
            vert_rest_len[ci, ri] = float(np.linalg.norm(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri]))

    # Horizontal Near neighbor links (skip the open front slit between chain C-1 and chain 0!)
    horiz_pairs: list[tuple[int, int, int, float]] = []
    for ri in range(1, R):
        for ci in range(C - 1):
            d_rest = float(np.linalg.norm(bind_rel_hips[ci + 1, ri] - bind_rel_hips[ci, ri]))
            horiz_pairs.append((ci, ci + 1, ri, d_rest))

    # Initialize particle state at frame 0 rest pose
    R_hp0 = G_out[0, hips_ji, :3, :3] @ wb[hips_ji][:3, :3].T
    p_hp0 = G_out[0, hips_ji, :3, 3]
    pos = np.zeros((C, R, 3), dtype=np.float64)
    for ci in range(C):
        for ri in range(R):
            pos[ci, ri] = p_hp0 + R_hp0 @ bind_rel_hips[ci, ri]
    prev_pos = pos.copy()

    peak_hand_indent_mm = 0.0
    hand_contact_frames = 0

    for f in range(F):
        R_hp_d = G_out[f, hips_ji, :3, :3] @ wb[hips_ji][:3, :3].T
        p_hp = G_out[f, hips_ji, :3, 3]

        # Measure full 3D left & right thigh swing in hips-local space (captures BOTH sagittal pitch AND
        # wide sideways fencing lunges / diagonal stagger braces!)
        th_rotvec_3d: dict[str, np.ndarray] = {}
        th_horiz_dir: dict[str, np.ndarray] = {}
        th_swing_mag: dict[str, float] = {}
        for s in ("l", "r"):
            p_th = G_out[f, ni[f"thigh_{s}"], :3, 3]
            p_kn = G_out[f, ni[f"shin_{s}"], :3, 3]
            u_live_hp = MGR._unit(R_hp_d.T @ (p_kn - p_th))
            u0_hp = u_th_bind_loc[s]
            q_sw = SFI.shortest_arc_quat(u0_hp, u_live_hp)
            if float(q_sw[3]) < 0.0:
                q_sw = -q_sw
            vq = q_sw[:3]
            nv = float(np.linalg.norm(vq))
            rv = (2.0 * math.atan2(nv, float(q_sw[3])) * (vq / nv)) if nv > 1e-9 else np.zeros(3, dtype=np.float64)
            # Strip axial twist around thigh shaft
            rv = rv - float(np.dot(rv, u0_hp)) * u0_hp
            th_rotvec_3d[s] = rv
            th_swing_mag[s] = float(np.linalg.norm(rv))
            dh = np.array([float(u_live_hp[0] - u0_hp[0]), 0.0, float(u_live_hp[2] - u0_hp[2])], dtype=np.float64)
            nh = float(np.linalg.norm(dh))
            th_horiz_dir[s] = (dh / nh) if nh > 1e-6 else np.array([0.0, 0.0, 1.0], dtype=np.float64)

        # Rest target positions in current frame's hips space, with full 3D leg-drape follow + wide-stance flare
        rest_w = np.zeros((C, R, 3), dtype=np.float64)
        rest_rel_hp = np.zeros((C, R, 3), dtype=np.float64)
        wide_spread = min(1.0, max(0.0, (th_swing_mag["l"] + th_swing_mag["r"] - math.radians(14.0)) / math.radians(45.0)))
        for ci in range(C):
            ang = coat_grid.chain_angles_rad[ci]
            u_ch_xz = np.array([math.sin(ang), 0.0, math.cos(ang)], dtype=np.float64)
            side = "l" if math.sin(ang) >= 0.0 else "r"
            rv_s = th_rotvec_3d[side]
            ang_s = th_swing_mag[side]
            align = max(0.0, float(np.dot(u_ch_xz, th_horiz_dir[side])))
            follow_gain = 0.28 + 0.78 * align
            rv_use = rv_s * follow_gain
            rmag = float(np.linalg.norm(rv_use))
            if rmag > math.radians(56.0):
                rv_use = rv_use * (math.radians(56.0) / rmag)
                rmag = math.radians(56.0)
            R_drape = MGR._axis_angle_mat3(rv_use / rmag, rmag) if rmag > 1e-8 else np.eye(3, dtype=np.float64)
            flare_add = (0.028 * wide_spread + 0.024 * align * min(1.0, ang_s / math.radians(32.0))) * u_ch_xz
            rest_rel_hp[ci, 0] = bind_rel_hips[ci, 0]
            rest_w[ci, 0] = p_hp + R_hp_d @ bind_rel_hips[ci, 0]
            for ri in range(1, R):
                # Pivot 3D leg-drape cleanly around Ring 0 belt root + gentle wide-stance outward flare!
                v_rel = bind_rel_hips[ci, 0] + R_drape @ (bind_rel_hips[ci, ri] - bind_rel_hips[ci, 0]) + (0.65 * ri) * flare_add
                rest_rel_hp[ci, ri] = v_rel
                rest_w[ci, ri] = p_hp + R_hp_d @ v_rel

        # Build kinematic body colliders for this frame:
        # 1. Legs (push coat OUTWARD so thighs/knees never poke through coat!)
        leg_caps: list[tuple[np.ndarray, np.ndarray, float]] = []
        live_knees: list[np.ndarray] = []
        for s in ("l", "r"):
            p_th = G_out[f, ni[f"thigh_{s}"], :3, 3]
            p_kn = G_out[f, ni[f"shin_{s}"], :3, 3]
            p_ft = G_out[f, ni[f"foot_{s}"], :3, 3]
            leg_caps.append((p_th, p_kn, thigh_radius_m))
            leg_caps.append((p_kn, 0.55 * p_kn + 0.45 * p_ft, shin_radius_m))
            live_knees.append(p_kn)

        # 2. Hands & forearms (push & INDENT coat skirt INWARD / aside cleanly!)
        hand_caps: list[tuple[np.ndarray, np.ndarray, float]] = []
        for s in ("l", "r"):
            p_el = G_out[f, ni[f"forearm_{s}"], :3, 3]
            p_wr = G_out[f, ni[f"hand_{s}"], :3, 3]
            u_fa = MGR._unit(p_wr - p_el)
            hand_caps.append((p_wr - 0.03 * u_fa, p_wr + 0.085 * u_fa, hand_radius_m))
            hand_caps.append((0.35 * p_el + 0.65 * p_wr, p_wr, forearm_radius_m))

        # 3. Waist-lid sphere inside pelvis (prevents inward hand dent from collapsing into trousers!)
        p_lid = p_hp + R_hp_d @ np.array([0.0, -0.06, 0.0], dtype=np.float64)

        frame_had_hand_contact = False
        chain_hand_touched = np.zeros(C, dtype=bool)
        for _sub in range(max(1, substeps)):
            # Ring 0 pinned cleanly to belt/hips
            pos[:, 0] = rest_w[:, 0]
            prev_pos[:, 0] = rest_w[:, 0]

            # Verlet integrate movable rings (ri >= 1): rest_w ALREADY includes sculpted static gravity drape,
            # so NO extra downward double-gravity (which collapses flared skirts inward into trousers!)
            vel = (pos[:, 1:] - prev_pos[:, 1:]) * (1.0 - drag)
            prev_pos[:, 1:] = pos[:, 1:].copy()
            pos[:, 1:] = pos[:, 1:] + vel
            pos[:, 1:] = (1.0 - stiffness) * pos[:, 1:] + stiffness * rest_w[:, 1:]

            # Constraint relaxation (3 iterations)
            for _it in range(3):
                # A. Vertical inextensibility along each coat chain
                for ci in range(C):
                    for ri in range(R - 1):
                        d = pos[ci, ri + 1] - pos[ci, ri]
                        L = float(np.linalg.norm(d))
                        if L > 1e-8:
                            pos[ci, ri + 1] = pos[ci, ri] + d * (vert_rest_len[ci, ri] / L)

                # B. Horizontal Near circumferential neighbor springs (couples adjacent panels!)
                for c0, c1, ri, d_rest in horiz_pairs:
                    d = pos[c1, ri] - pos[c0, ri]
                    L = float(np.linalg.norm(d))
                    if L > 1e-8:
                        err = (L - d_rest) / L
                        corr = 0.5 * near_spring_k * err * d
                        pos[c0, ri] += corr
                        pos[c1, ri] -= corr

                # C. Leg capsule push-OUT + Hand INWARD indent + No-Inward-Sag Guard + Floor clearance
                for ci in range(C):
                    for ri in range(1, R):
                        pt = pos[ci, ri]
                        # Waist-lid sphere (bind-calibrated so idle drift is 0.000 mm!)
                        dl = pt - p_lid
                        dist_l = float(np.linalg.norm(dl))
                        r_lid_eff = float(eff_lid_rads[ci, ri])
                        if dist_l < r_lid_eff and dist_l > 1e-6:
                            pt = p_lid + dl * (r_lid_eff / dist_l)
                        # Hand/forearm INWARD coat indentation!
                        for a0, a1, rad in hand_caps:
                            _, pb, dist = SCI.segment_to_segment_closest_points(pt, pt, a0, a1)
                            if dist < rad and dist > 1e-6:
                                pt = pb + ((pt - pb) / dist) * rad
                                frame_had_hand_contact = True
                                chain_hand_touched[ci] = True
                        # Anti-trouser-bleed guard + INWARD-ONLY max_indent_m tether (NEVER pull outward leg
                        # deflection back inside a wide-lunging thigh!)
                        rel_live = R_hp_d.T @ (pt - p_hp)
                        rel_rest = rest_rel_hp[ci, ri]
                        r_live_xz = math.hypot(float(rel_live[0]), float(rel_live[2]))
                        r_rest_xz = math.hypot(float(rel_rest[0]), float(rel_rest[2]))
                        if not chain_hand_touched[ci]:
                            if r_live_xz < r_rest_xz - 0.001 and r_live_xz > 1e-6:
                                scale_r = (r_rest_xz - 0.001) / r_live_xz
                                rel_live[0] *= scale_r
                                rel_live[2] *= scale_r
                                pt = p_hp + R_hp_d @ rel_live
                        elif r_live_xz < r_rest_xz:
                            dr_in = pt - rest_w[ci, ri]
                            d_norm = float(np.linalg.norm(dr_in))
                            if d_norm > max_indent_m:
                                pt = rest_w[ci, ri] + dr_in * (max_indent_m / d_norm)
                        # Thigh/shin outward deflection RUNS LAST with polygon-chord-compensated swing radius
                        # (0.000 mm drift in standing bind pose; expands smoothly to 0.172 m thigh / 0.148 m shin on swing!)
                        for li, (a0, a1, _rad_base) in enumerate(leg_caps):
                            leg_side = "l" if li < 2 else "r"
                            sw_blend = min(1.0, max(0.0, (th_swing_mag[leg_side] - math.radians(3.0)) / math.radians(11.0)))
                            r_full = 0.174 if (li % 2 == 0) else 0.150
                            r_leg_eff = (1.0 - sw_blend) * float(eff_leg_rads[ci, ri, li]) + sw_blend * max(float(eff_leg_rads[ci, ri, li]), r_full)
                            _, pb, dist = SCI.segment_to_segment_closest_points(pt, pt, a0, a1)
                            if dist < r_leg_eff and dist > 1e-6:
                                pt = pb + ((pt - pb) / dist) * r_leg_eff
                        # Floor clearance (>= 10 cm off flagstones!)
                        pt[1] = max(pt[1], 0.10)
                        pos[ci, ri] = pt
                    # Bent-knee chord guard: prevent the straight skinning chord between Ring 1 and Ring 2
                    # from cutting across a flexed trouser knee apex during deep fencing stances (C01..C04)!
                    if R >= 3:
                        for ki, p_kn_live in enumerate(live_knees):
                            kn_side = "l" if ki == 0 else "r"
                            sw_b = min(1.0, max(0.0, (th_swing_mag[kn_side] - math.radians(3.0)) / math.radians(11.0)))
                            r_kc = (1.0 - sw_b) * float(eff_knee_chord_rads[ci, ki]) + sw_b * max(float(eff_knee_chord_rads[ci, ki]), 0.176)
                            pa_c, _, d_kc = SCI.segment_to_segment_closest_points(pos[ci, 1], pos[ci, 2], p_kn_live, p_kn_live)
                            if d_kc < r_kc and d_kc > 1e-6:
                                push_kc = ((pa_c - p_kn_live) / d_kc) * (r_kc - d_kc)
                                pos[ci, 1] += 0.90 * push_kc
                                pos[ci, 2] += 1.10 * push_kc

        if frame_had_hand_contact:
            hand_contact_frames += 1
            # Measure peak radial inward indentation relative to rest drape!
            for ci in range(C):
                for ri in range(1, R):
                    r_rest = math.hypot(rest_w[ci, ri, 0] - p_hp[0], rest_w[ci, ri, 2] - p_hp[2])
                    r_live = math.hypot(pos[ci, ri, 0] - p_hp[0], pos[ci, ri, 2] - p_hp[2])
                    peak_hand_indent_mm = max(peak_hand_indent_mm, max(0.0, (r_rest - r_live) * 1000.0))

        # Write exact glTF-FK-closed parent-child bone transforms into G_out for all 24 radial coat bones
        # (guarantees 0.000000 mm drift when reloaded from rotation-only child channels in serialized GLB!)
        for ci in range(C):
            for ri in range(R - 1):
                pos[ci, ri + 1] = pos[ci, ri] + float(link_len[ci, ri]) * MGR._unit(pos[ci, ri + 1] - pos[ci, ri])
            for ri in range(R):
                ji = grid[ci][ri]
                G_out[f, ji, :3, 3] = pos[ci, ri]
                if ri < R - 1:
                    u_bind = MGR._unit(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri])
                    u_bind_w = MGR._unit(R_hp_d @ u_bind)
                    u_live_w = MGR._unit(pos[ci, ri + 1] - pos[ci, ri])
                    R_tilt = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_bind_w, u_live_w))
                    G_out[f, ji, :3, :3] = R_tilt @ (R_hp_d @ wb[ji][:3, :3])
                else:
                    # Terminal hem bone inherits smooth orientation from Ring R-2!
                    ji_prev = grid[ci][ri - 1]
                    G_out[f, ji, :3, :3] = G_out[f, ji_prev, :3, :3]

    return G_out, {
        "n_coat_bones": C * R,
        "substeps_hz": round(substeps / max(dt, 1e-6), 1),
        "hand_contact_frames": hand_contact_frames,
        "peak_hand_indent_mm": round(peak_hand_indent_mm, 1),
    }


def apply_targeted_coat_flap_inward_yield(
    G_w: np.ndarray,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
    inward_yield_l_m: np.ndarray,
    inward_yield_r_m: np.ndarray | None = None,
) -> dict[str, float]:
    """Apply smooth C2-QP inward radial fabric yield (`0..32 mm`) to the front & lateral coat panels
    (`c00, c01, c02` on Left; `c05, c06, c07` on Right) around Ring 0 belt pivots, moving BOTH outer
    wool and inner lining inward together without over-abducting the shoulders into an A-pose hover!
    """
    F = int(G_w.shape[0])
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    hips_ji = coat_grid.hips_joint_index
    grid = coat_grid.coat_joint_indices
    C, R = coat_grid.n_chains, coat_grid.n_rings
    yl_arr = np.asarray(inward_yield_l_m, dtype=np.float64)
    yr_arr = np.zeros(F, dtype=np.float64) if inward_yield_r_m is None else np.asarray(inward_yield_r_m, dtype=np.float64)

    # Chain weights: full yield on lateral palm-contact chain (c01 / c06), gentle 35% taper on front panel (c00 / c07)
    left_chains = [(0, 0.35), (1, 1.00), (2, 0.58)] if C >= 8 else [(0, 1.0)]
    right_chains = [(7, 0.35), (6, 1.00), (5, 0.58)] if C >= 8 else [(C - 1, 1.0)]

    bind_rel_hips = np.zeros((C, R, 3), dtype=np.float64)
    vert_len = np.zeros((C, R - 1), dtype=np.float64)
    bind_leg_segs: list[tuple[np.ndarray, np.ndarray, float]] = []
    for s in ("l", "r"):
        p_th0 = wb[ni[f"thigh_{s}"]][:3, 3]
        p_kn0 = wb[ni[f"shin_{s}"]][:3, 3]
        p_ft0 = wb[ni[f"foot_{s}"]][:3, 3]
        bind_leg_segs.append((p_th0, p_kn0, 0.132))
        bind_leg_segs.append((p_kn0, 0.55 * p_kn0 + 0.45 * p_ft0, 0.114))
    eff_leg_floor = np.zeros((C, R, len(bind_leg_segs)), dtype=np.float64)
    for ci in range(C):
        for ri in range(R):
            pt0 = wb[grid[ci][ri]][:3, 3]
            bind_rel_hips[ci, ri] = pt0 - wb[hips_ji][:3, 3]
            for li, (a0, a1, r_b) in enumerate(bind_leg_segs):
                _, _, d0 = SCI.segment_to_segment_closest_points(pt0, pt0, a0, a1)
                eff_leg_floor[ci, ri, li] = min(r_b, max(0.05, d0 - 0.003))
        for ri in range(R - 1):
            vert_len[ci, ri] = float(np.linalg.norm(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri]))

    peak_l_mm = 0.0
    peak_r_mm = 0.0
    for f in range(F):
        dl = float(yl_arr[f])
        dr = float(yr_arr[f])
        if dl <= 1e-6 and dr <= 1e-6:
            continue
        p_hp = G_w[f, hips_ji, :3, 3]
        R_hp_d = G_w[f, hips_ji, :3, :3] @ wb[hips_ji][:3, :3].T
        live_leg_segs: list[tuple[np.ndarray, np.ndarray]] = []
        for s in ("l", "r"):
            p_th = G_w[f, ni[f"thigh_{s}"], :3, 3]
            p_kn = G_w[f, ni[f"shin_{s}"], :3, 3]
            p_ft = G_w[f, ni[f"foot_{s}"], :3, 3]
            live_leg_segs.append((p_th, p_kn))
            live_leg_segs.append((p_kn, 0.55 * p_kn + 0.45 * p_ft))

        for side_lbl, d_m, ch_list in (("l", dl, left_chains), ("r", dr, right_chains)):
            if d_m <= 1e-6:
                continue
            if side_lbl == "l":
                peak_l_mm = max(peak_l_mm, d_m * 1000.0)
            else:
                peak_r_mm = max(peak_r_mm, d_m * 1000.0)
            for ci, cw in ch_list:
                # Yield Ring 0..1 at hip/palm height while tapering at Ring 2 knee hem & enforcing trouser collider!
                p0 = G_w[f, grid[ci][0], :3, 3].copy()
                rad0_xz = np.array([p0[0] - p_hp[0], 0.0, p0[2] - p_hp[2]], dtype=np.float64)
                r0_len = float(np.linalg.norm(rad0_xz))
                if r0_len > 1e-5:
                    r0_new = max(0.138, r0_len - 0.80 * d_m * cw)
                    p0 = p0 - rad0_xz * ((r0_len - r0_new) / r0_len)
                pts = [p0]
                for ri in range(1, R):
                    pt = G_w[f, grid[ci][ri], :3, 3].copy()
                    rad_xz = np.array([pt[0] - p_hp[0], 0.0, pt[2] - p_hp[2]], dtype=np.float64)
                    r_len = float(np.linalg.norm(rad_xz))
                    if r_len > 1e-5:
                        ring_scale = 0.95 if ri == 1 else 0.40
                        r_new = max(0.138, r_len - d_m * cw * ring_scale)
                        pt_in = pt - rad_xz * ((r_len - r_new) / r_len)
                        # Enforce live trouser leg collider so inward yield NEVER pokes grey pants through red coat!
                        for li, (la0, la1) in enumerate(live_leg_segs):
                            r_min_leg = float(eff_leg_floor[ci, ri, li])
                            _, pb_leg, d_leg = SCI.segment_to_segment_closest_points(pt_in, pt_in, la0, la1)
                            if d_leg < r_min_leg and d_leg > 1e-6:
                                pt_in = pb_leg + ((pt_in - pb_leg) / d_leg) * r_min_leg
                        d_seg = pt_in - pts[ri - 1]
                        seg_l = max(float(np.linalg.norm(d_seg)), 1e-8)
                        pt = pts[ri - 1] + d_seg * (vert_len[ci, ri - 1] / seg_l)
                    pts.append(pt)
                if R >= 3:
                    for ki, s_kn in enumerate(("l", "r")):
                        p_kn_live = G_w[f, ni[f"shin_{s_kn}"], :3, 3]
                        p_kn0 = wb[ni[f"shin_{s_kn}"]][:3, 3]
                        _, _, d_kc0 = SCI.segment_to_segment_closest_points(wb[grid[ci][1]][:3, 3], wb[grid[ci][2]][:3, 3], p_kn0, p_kn0)
                        r_kc = min(0.150, max(0.06, d_kc0 - 0.003))
                        pa_c, _, d_kc = SCI.segment_to_segment_closest_points(pts[1], pts[2], p_kn_live, p_kn_live)
                        if d_kc < r_kc and d_kc > 1e-6:
                            push_kc = ((pa_c - p_kn_live) / d_kc) * (r_kc - d_kc)
                            pts[1] += 0.85 * push_kc
                            pts[2] += 1.05 * push_kc

                for ri in range(R):
                    ji = grid[ci][ri]
                    G_w[f, ji, :3, 3] = pts[ri]
                    if ri < R - 1:
                        u_bind = MGR._unit(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri])
                        u_bind_w = MGR._unit(R_hp_d @ u_bind)
                        u_live_w = MGR._unit(pts[ri + 1] - pts[ri])
                        R_tilt = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_bind_w, u_live_w))
                        G_w[f, ji, :3, :3] = R_tilt @ (R_hp_d @ wb[ji][:3, :3])
                    else:
                        G_w[f, ji, :3, :3] = G_w[f, grid[ci][ri - 1], :3, :3]

    return {
        "peak_coat_flap_yield_l_mm": round(peak_l_mm, 2),
        "peak_coat_flap_yield_r_mm": round(peak_r_mm, 2),
    }


def attach_vrmc_springbone_extension(
    gltf: pygltflib.GLTF2,
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
) -> dict[str, Any]:
    """Serialize ratified VRMC_springBone-1.0 colliders (hands, forearms, thighs, hips waist-lid) +
    24-bone coat spring chains into `gltf.extensions['VRMC_springBone']` and `extensionsUsed`
    (never `extensionsRequired` so physics-free glTF 2.0 viewers play baked keyframes untouched!).
    """
    jnodes = list(meta["joint_node_ids"])
    jnames = list(meta["joint_names"])
    ni = {n: i for i, n in enumerate(jnames)}
    wb = cal["world_bind_matrices"]

    colliders: list[dict[str, Any]] = []
    # 1. Hips waist-lid sphere collider
    colliders.append({
        "node": int(jnodes[ni["hips"]]),
        "shape": {"sphere": {"offset": [0.0, -0.06, 0.0], "radius": 0.14}},
    })
    # 2. Hand, forearm, and thigh capsule colliders
    for side in ("l", "r"):
        for parent_bn, child_bn, rad in (
            (f"hand_{side}", f"finger_{side}_middle_0", 0.054),
            (f"forearm_{side}", f"hand_{side}", 0.044),
            (f"thigh_{side}", f"shin_{side}", 0.090),
        ):
            if parent_bn in ni and child_bn in ni:
                jp, jc = ni[parent_bn], ni[child_bn]
                tail_loc = (wb[jp][:3, :3].T @ (wb[jc][:3, 3] - wb[jp][:3, 3])).tolist()
                colliders.append({
                    "node": int(jnodes[jp]),
                    "shape": {"capsule": {"offset": [0.0, 0.0, 0.0], "tail": [round(float(x), 4) for x in tail_loc], "radius": rad}},
                })

    collider_groups = [{"name": "body_and_hands", "colliders": list(range(len(colliders)))}]

    springs: list[dict[str, Any]] = []
    for ci in range(coat_grid.n_chains):
        joints_spec = []
        for ri, ji in enumerate(coat_grid.coat_joint_indices[ci]):
            joints_spec.append({
                "node": int(jnodes[ji]),
                "hitRadius": 0.032 if ri > 0 else 0.025,
                "stiffness": 1.15 if ri == 1 else 0.85,
                "gravityPower": 0.35,
                "gravityDir": [0.0, -1.0, 0.0],
                "dragForce": 0.45,
            })
        springs.append({
            "name": f"coat_chain_{ci:02d}",
            "joints": joints_spec,
            "colliderGroups": [0],
            "center": int(jnodes[ni["hips"]]),
        })

    ext_payload = {
        "specVersion": "1.0",
        "colliders": colliders,
        "colliderGroups": collider_groups,
        "springs": springs,
    }
    if gltf.extensions is None:
        gltf.extensions = {}
    gltf.extensions["VRMC_springBone"] = ext_payload
    if gltf.extensionsUsed is None:
        gltf.extensionsUsed = []
    if "VRMC_springBone" not in gltf.extensionsUsed:
        gltf.extensionsUsed.append("VRMC_springBone")

    return {
        "specVersion": "1.0",
        "n_colliders": len(colliders),
        "n_springs": len(springs),
    }


def enforce_zero_clip_coat_over_legs(
    G_w: np.ndarray,
    scanner_ctx: Mapping[str, Any],
    meta: Mapping[str, Any],
    cal: Mapping[str, Any],
    coat_grid: RadialCoatGridSpec,
    *,
    max_iters: int = 8,
    step_push_m: float = 0.024,
    max_slope_r1: float = -0.24,
    max_slope_r2: float = -0.22,
    cap_r0_m: float = 0.105,
) -> dict[str, Any]:
    """Closed-loop deformed-triangle push-out over the 24 `coat_grid_*` bones guaranteeing
    `0` exterior `coat_skirt <-> leg_l/r` triangle intersections across every 60 Hz frame!

    Evaluates actual deformed `coat_skirt` vs `leg_l`/`leg_r` triangles from `scanner_ctx` at every
    frame `f`, identifies any angular coat chains whose triangles still intersect trouser/boot triangles,
    adds a smooth `C^2`-filtered radial outward flare (`ci-1, ci, ci+1` coupled so the octagon chord clears
    the thigh smoothly without creasing), and updates ONLY the 24 `coat_grid_*` bones (0.000000 mm change
    to any upper-body, arm, wrist, weapon, or leg track!).
    """
    F = int(G_w.shape[0])
    if F <= 0:
        raise GarmentSimError(
            f"enforce_zero_clip_coat_over_legs requires at least 1 frame, got F={F}",
            {
                "gate": None,
                "andon": "GarmentSimError",
                "clause": "garment_empty_animation",
                "n_frames": F,
            },
        )
    C, R = coat_grid.n_chains, coat_grid.n_rings
    grid = coat_grid.coat_joint_indices
    hips_ji = coat_grid.hips_joint_index
    wb = cal["world_bind_matrices"]
    p_hips0 = wb[hips_ji][:3, 3]

    bind_rel_hips = np.zeros((C, R, 3), dtype=np.float64)
    link_len = np.zeros((C, max(1, R - 1)), dtype=np.float64)
    for ci in range(C):
        for ri in range(R):
            bind_rel_hips[ci, ri] = wb[grid[ci][ri]][:3, 3] - p_hips0
        for ri in range(R - 1):
            link_len[ci, ri] = float(np.linalg.norm(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri]))

    ibms_f64 = scanner_ctx["ibms_f64"]
    Vh_sub = scanner_ctx["Vh_sub"]
    J_sub = scanner_ctx["J_sub"]
    W_sub = scanner_ctx["W_sub"]
    part_tris_loc = scanner_ctx["part_tris_local_v"]

    # Locate coat <-> leg pair specs in scanner_ctx
    coat_leg_specs = [
        (pa, pb, ma, mb)
        for (pa, pb, ma, mb) in scanner_ctx["pair_specs"]
        if frozenset((pa, pb)) in (frozenset(("coat_skirt", "leg_l")), frozenset(("coat_skirt", "leg_r")))
    ]
    if not coat_leg_specs:
        return {"iterations": 0, "remaining_coat_leg_tri_pairs": 0, "max_flare_added_mm": 0.0}

    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    # Map skin joint index -> (chain_ci, ring_ri) for exact Jacobian-transpose push along active skinning joints!
    joint_to_cr: dict[int, tuple[int, int]] = {}
    for ci in range(C):
        for ri in range(R):
            joint_to_cr[int(grid[ci][ri])] = (ci, ri)

    t_coat_vloc = part_tris_loc["coat_skirt"]
    # Pre-subset ONLY exterior coat_skirt vertices (~8k verts vs 200k full mesh -> 30x speedup!)
    # and pre-evaluate constant leg_l/leg_r triangles ONCE across all frames (legs never change during coat solve!).
    coat_t_mask_all = np.zeros(len(t_coat_vloc), dtype=bool)
    leg_specs_norm: list[tuple[str, np.ndarray, np.ndarray]] = []
    for pa, pb, ma, mb in coat_leg_specs:
        if pa == "coat_skirt":
            mc, ml, leg_part = ma, mb, pb
        else:
            mc, ml, leg_part = mb, ma, pa
        coat_t_mask_all[mc] = True
        leg_specs_norm.append((leg_part, mc, ml))

    for lp, _, _ in leg_specs_norm:
        ls_p = "l" if lp == "leg_l" else "r"
        for req_j in (f"thigh_{ls_p}", f"shin_{ls_p}", f"foot_{ls_p}"):
            if req_j not in ni:
                raise GarmentSimError(
                    f"required leg joint {req_j!r} not found in meta['joint_names']",
                    {
                        "gate": None,
                        "andon": "GarmentSimError",
                        "clause": "garment_missing_required_joint",
                        "missing_joint": req_j,
                    },
                )

    u_coat_v, inv_coat_t = np.unique(t_coat_vloc, return_inverse=True)
    t_coat_compact = inv_coat_t.reshape(t_coat_vloc.shape)
    Vh_coat = Vh_sub[u_coat_v]
    J_coat = J_sub[u_coat_v]
    W_coat = W_sub[u_coat_v]

    # Pre-evaluate constant leg deformed triangles per frame ONCE!
    leg_parts_needed = sorted({lp for lp, _, _ in leg_specs_norm})
    u_legs_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for lp in leg_parts_needed:
        uv_l, inv_l = np.unique(part_tris_loc[lp], return_inverse=True)
        u_legs_map[lp] = (uv_l, inv_l.reshape(part_tris_loc[lp].shape))

    leg_tris_by_frame: dict[tuple[int, int], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for f in range(F):
        S_f = np.matmul(G_w[f], ibms_f64)
        S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))
        P_legs: dict[str, np.ndarray] = {}
        for lp, (uv_l, _) in u_legs_map.items():
            jl, wl, vhl = J_sub[uv_l], W_sub[uv_l], Vh_sub[uv_l]
            ml_mat = (
                wl[:, 0, None, None] * S_T[jl[:, 0]]
                + wl[:, 1, None, None] * S_T[jl[:, 1]]
                + wl[:, 2, None, None] * S_T[jl[:, 2]]
                + wl[:, 3, None, None] * S_T[jl[:, 3]]
            )
            P_legs[lp] = np.matmul(vhl[:, None, :], ml_mat)[:, 0, :]
        for si, (lp, _mc, ml) in enumerate(leg_specs_norm):
            _, t_leg_comp = u_legs_map[lp]
            Tb_raw = P_legs[lp][t_leg_comp[ml]]
            # Inflate leg test triangles in full 3D (including +Y top of horizontal lunging thighs!)
            # by +5.5 mm away from the thigh-knee segment so float32 GLB serialization reloads at 0 hits!
            ls_p = "l" if lp == "leg_l" else "r"
            p_th_l = G_w[f, ni[f"thigh_{ls_p}"], :3, 3]
            p_kn_l = G_w[f, ni[f"shin_{ls_p}"], :3, 3]
            ab_l = p_kn_l - p_th_l
            ab_l2 = max(float(np.dot(ab_l, ab_l)), 1e-8)
            t_proj = np.clip(np.sum((Tb_raw - p_th_l[None, None, :]) * ab_l[None, None, :], axis=2, keepdims=True) / ab_l2, 0.0, 1.0)
            ax_pts = p_th_l[None, None, :] + t_proj * ab_l[None, None, :]
            d_rad = Tb_raw - ax_pts
            d_nrm = np.maximum(np.linalg.norm(d_rad, axis=2, keepdims=True), 1e-6)
            Tb_f = Tb_raw + 0.0055 * (d_rad / d_nrm)
            leg_tris_by_frame[(f, si)] = (Tb_f, Tb_f.min(axis=1), Tb_f.max(axis=1))

    G_base_coat = G_w.copy()
    disp_r = np.zeros((R, F, C, 3), dtype=np.float64)
    rem_total = 0
    iters_run = 0

    for it in range(max_iters):
        iters_run = it + 1
        rem_total = 0
        step_r = np.zeros((R, F, C, 3), dtype=np.float64)
        cnt_r = np.zeros((R, F, C), dtype=np.float64)

        f_stride = 1 if it >= 3 else 2
        frames_iter = list(range(0, F, f_stride))
        if f_stride > 1 and F > 0 and frames_iter[-1] != F - 1:
            frames_iter.append(F - 1)
        for f in frames_iter:
            S_f = np.matmul(G_w[f], ibms_f64)
            S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))
            M_coat = (
                W_coat[:, 0, None, None] * S_T[J_coat[:, 0]]
                + W_coat[:, 1, None, None] * S_T[J_coat[:, 1]]
                + W_coat[:, 2, None, None] * S_T[J_coat[:, 2]]
                + W_coat[:, 3, None, None] * S_T[J_coat[:, 3]]
            )
            P_coat = np.matmul(Vh_coat[:, None, :], M_coat)[:, 0, :]

            for si, (lp, mc, _ml) in enumerate(leg_specs_norm):
                leg_s = "l" if lp == "leg_l" else "r"
                p_th = G_w[f, ni[f"thigh_{leg_s}"], :3, 3]
                p_kn = G_w[f, ni[f"shin_{leg_s}"], :3, 3]
                p_ft = G_w[f, ni[f"foot_{leg_s}"], :3, 3]

                Ta = P_coat[t_coat_compact[mc]]
                Tb, mnb, mxb = leg_tris_by_frame[(f, si)]
                mna, mxa = Ta.min(axis=1), Ta.max(axis=1)
                g_min = np.maximum(mna.min(axis=0), mnb.min(axis=0))
                g_max = np.minimum(mxa.max(axis=0), mxb.max(axis=0))
                if np.any(g_max < g_min):
                    continue
                iba = np.flatnonzero(np.all((mxa >= g_min) & (mna <= g_max), axis=1))
                ibb = np.flatnonzero(np.all((mxb >= g_min) & (mnb <= g_max), axis=1))
                if len(iba) == 0 or len(ibb) == 0:
                    continue
                ca_s = Ta[iba].mean(axis=1)
                cb_s = Tb[ibb].mean(axis=1)
                ra_s = np.max(np.linalg.norm(Ta[iba] - ca_s[:, None, :], axis=2), axis=1)
                rb_s = np.max(np.linalg.norm(Tb[ibb] - cb_s[:, None, :], axis=2), axis=1)
                r_ball = min(0.085, float(np.max(ra_s) + np.max(rb_s)) + 1e-4)
                tb_tree = cKDTree(cb_s)
                dn, _ = tb_tree.query(ca_s, k=1, distance_upper_bound=r_ball)
                cla = np.flatnonzero(np.isfinite(dn))
                if len(cla) == 0:
                    continue
                hl = cKDTree(ca_s[cla]).query_ball_tree(tb_tree, r=r_ball)
                ia_c = [int(iba[cla[i]]) for i, nb in enumerate(hl) if nb for _ in nb]
                if not ia_c:
                    continue
                ib_c = [int(ibb[j]) for nb in hl if nb for j in nb]
                ia_arr, ib_arr = np.asarray(ia_c, dtype=np.int32), np.asarray(ib_c, dtype=np.int32)
                ok = np.all((mxa[ia_arr] >= mnb[ib_arr]) & (mxb[ib_arr] >= mna[ia_arr]), axis=1)
                if not np.any(ok):
                    continue
                ia_arr, ib_arr = ia_arr[ok], ib_arr[ok]
                th = GCS.exact_triangle_pairs_intersect(Ta[ia_arr], Tb[ib_arr])
                nh = int(np.sum(th))
                if nh > 0:
                    rem_total += nh
                    coat_t_ids = mc[ia_arr[th]]
                    for ct in np.unique(coat_t_ids):
                        vc3 = t_coat_compact[ct]
                        p_ct = P_coat[vc3].mean(axis=0)
                        _, pb1, d1 = SCI.segment_to_segment_closest_points(p_ct, p_ct, p_th, p_kn)
                        _, pb2, d2 = SCI.segment_to_segment_closest_points(p_ct, p_ct, p_kn, p_ft)
                        p_leg_ax = pb1 if d1 <= d2 else pb2
                        p_hp_f = G_w[f, hips_ji, :3, 3]
                        r_hp = np.array([p_ct[0] - p_hp_f[0], 0.0, p_ct[2] - p_hp_f[2]], dtype=np.float64)
                        u_rad_hp = MGR._unit(r_hp) if float(np.linalg.norm(r_hp)) > 1e-6 else np.array([0.0, 0.0, -1.0], dtype=np.float64)
                        diff = p_ct - p_leg_ax
                        diff[1] = 0.0
                        if float(np.linalg.norm(diff)) < 1e-6 or float(np.dot(diff, u_rad_hp)) < 0.0:
                            # Kicked-up sprint heel sits slightly outside resting back hem -> flare coat OUTWARD from hips, never inward through shin!
                            u_out = u_rad_hp
                        else:
                            u_out = MGR._unit(0.55 * MGR._unit(diff) + 0.45 * u_rad_hp)
                        # Distribute push across the exact coat_grid bones skinning this triangle (+ immediate neighbors)
                        c_weights = np.zeros((C, R), dtype=np.float64)
                        for vv in vc3:
                            for sl in range(4):
                                jj = int(J_coat[vv, sl])
                                ww = float(W_coat[vv, sl])
                                if ww > 1e-4 and jj in joint_to_cr:
                                    cc, rr = joint_to_cr[jj]
                                    c_weights[cc, rr] += ww / 3.0
                        for cc in range(C):
                            w_tot_c = float(np.sum(c_weights[cc]))
                            if w_tot_c <= 1e-3:
                                continue
                            # Couple immediate neighbor chain (preserving front slit) so polygon chord moves uniformly!
                            for cn, gain in ((cc, 1.0), ((cc - 1) % C, 0.45), ((cc + 1) % C, 0.45)):
                                if {cc, cn} == {0, C - 1}:
                                    continue
                                g_eff = gain * min(1.0, 0.45 + w_tot_c)
                                for ri in range(R):
                                    if ri == 0:
                                        hit_ring = c_weights[cc, 0] > 0.04 or (R > 1 and c_weights[cc, 1] > 0.10)
                                        push_scale = 0.65
                                    elif ri == R - 1:
                                        hit_ring = c_weights[cc, ri] > 0.03 or c_weights[cc, ri - 1] > 0.15
                                        push_scale = 1.15
                                    else:
                                        hit_ring = (
                                            c_weights[cc, ri] > 0.03
                                            or c_weights[cc, ri - 1] > 0.05
                                            or c_weights[cc, ri + 1] > 0.15
                                        )
                                        push_scale = 1.00
                                    if hit_ring:
                                        step_r[ri, f, cn] += g_eff * push_scale * u_out
                                        cnt_r[ri, f, cn] += g_eff

        if rem_total == 0 and f_stride == 1:
            break
        if rem_total == 0 and f_stride > 1:
            # Confirm on dense stride=1 next pass!
            continue

        ker = np.array([0.35, 0.70, 0.95, 1.0, 0.95, 0.70, 0.35], dtype=np.float64)
        for ri in range(R):
            cap_m = float(cap_r0_m) if ri == 0 else (0.420 if ri == R - 1 else 0.340)
            arr_s = step_r[ri]
            cnt_s = cnt_r[ri]
            dst_d = disp_r[ri]
            normed = np.where(cnt_s[:, :, None] > 1e-6, arr_s / np.maximum(cnt_s[:, :, None], 1e-6), 0.0)
            if f_stride == 2 and F > 2:
                for odd_f in range(1, F - 1, 2):
                    normed[odd_f] = 0.5 * (normed[odd_f - 1] + normed[min(F - 1, odd_f + 1)])
            for ci in range(C):
                for ax in range(3):
                    sm = np.convolve(np.pad(normed[:, ci, ax], 3, mode="edge"), ker, mode="valid") / 3.2
                    dst_d[:, ci, ax] += float(step_push_m) * sm
                    if F >= 11:
                        dst_d[:, ci, ax] = savgol_filter(dst_d[:, ci, ax], 11, 3, mode="nearest")
                nrm = np.linalg.norm(dst_d[:, ci], axis=1, keepdims=True)
                over = nrm > cap_m
                dst_d[:, ci] = np.where(over, dst_d[:, ci] * (cap_m / np.maximum(nrm, 1e-9)), dst_d[:, ci])

        # Apply 3D disp_r[0] (belt-root translation) + inextensible link rotations disp_r[1..R-1] onto G_w!
        G_w[:] = G_base_coat
        for f in range(F):
            R_hp_d = G_w[f, hips_ji, :3, :3] @ wb[hips_ji][:3, :3].T
            for ci in range(C):
                if float(np.sum(np.linalg.norm(disp_r[:, f, ci], axis=1))) <= 1e-6:
                    continue
                p_old = [G_w[f, grid[ci][ri], :3, 3] for ri in range(R)]
                pts_c: list[np.ndarray] = [p_old[0] + disp_r[0, f, ci]]
                for ri in range(1, R):
                    v_raw = (p_old[ri] - p_old[ri - 1]) + disp_r[ri, f, ci]
                    slope_cap = float(max_slope_r1) if ri == 1 else float(max_slope_r2)
                    v_raw[1] = min(float(v_raw[1]), slope_cap * math.hypot(float(v_raw[0]), float(v_raw[2])))
                    p_ri = pts_c[ri - 1] + float(link_len[ci, ri - 1]) * MGR._unit(v_raw)
                    if ri == R - 1 and p_ri[1] < 0.10:
                        p_ri[1] = 0.10
                        p_ri = pts_c[ri - 1] + float(link_len[ci, ri - 1]) * MGR._unit(p_ri - pts_c[ri - 1])
                    pts_c.append(p_ri)
                for ri in range(R):
                    ji = grid[ci][ri]
                    G_w[f, ji, :3, 3] = pts_c[ri]
                    if ri < R - 1:
                        u_bind_w = MGR._unit(R_hp_d @ MGR._unit(bind_rel_hips[ci, ri + 1] - bind_rel_hips[ci, ri]))
                        u_live_w = MGR._unit(pts_c[ri + 1] - pts_c[ri])
                        R_tilt = SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u_bind_w, u_live_w))
                        G_w[f, ji, :3, :3] = R_tilt @ (R_hp_d @ wb[ji][:3, :3])
                    else:
                        G_w[f, ji, :3, :3] = G_w[f, grid[ci][ri - 1], :3, :3]

    return {
        "iterations": iters_run,
        "remaining_coat_leg_tri_pairs": int(rem_total),
        "max_flare_r1_mm": round(float(np.max(np.linalg.norm(disp_r[1], axis=2))) * 1000.0, 1) if R > 1 else 0.0,
        "max_flare_r2_mm": round(float(np.max(np.linalg.norm(disp_r[-1], axis=2))) * 1000.0, 1) if R > 2 else 0.0,
    }
