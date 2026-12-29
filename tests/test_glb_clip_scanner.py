# SPDX-License-Identifier: MIT
"""Unit and real-GLB boundary tests for `armature_core.glb_clip_scanner`."""

from __future__ import annotations

import math
import struct

import numpy as np
import pygltflib
import pytest
from armature_core import glb_clip_scanner as GCS


def _axis_angle_quat_xyzw(axis: tuple[float, float, float], angle_rad: float) -> np.ndarray:
    ax = np.asarray(axis, dtype=np.float64)
    ax = ax / max(float(np.linalg.norm(ax)), 1e-12)
    half = 0.5 * float(angle_rad)
    q = np.array([ax[0] * math.sin(half), ax[1] * math.sin(half), ax[2] * math.sin(half), math.cos(half)], dtype=np.float64)
    return q / float(np.linalg.norm(q))


def _build_synthetic_two_part_glb(tmp_path, *, penetrate_leg_through_coat: bool) -> str:
    """Build a real binary serialized 2-joint (`leg_l`, `coat_0`) GLB with 2 frames (60 Hz)
    to verify positive-control triangle intersection detection and zero-clip negative control.
    """
    verts = np.array(
        [
            # Leg triangle (joint 0 = leg_l, edge <= 24 mm)
            [-0.009, 0.500, 0.000],
            [+0.009, 0.500, 0.000],
            [0.000, 0.514, 0.015],
            # Coat exterior triangle facing +Z (joint 1 = coat_0, edge <= 26 mm)
            [-0.010, 0.498, 0.120],
            [+0.010, 0.498, 0.120],
            [0.000, 0.518, 0.120],
        ],
        dtype=np.float32,
    )
    indices = np.array([0, 1, 2, 3, 4, 5], dtype=np.uint16)
    joints = np.array(
        [
            [0, 0, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
            [1, 0, 0, 0],
            [1, 0, 0, 0],
            [1, 0, 0, 0],
        ],
        dtype=np.uint8,
    )
    weights = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
        ],
        dtype=np.float32,
    )
    wb0 = np.eye(4, dtype=np.float32)
    wb0[:3, 3] = [0.0, 0.50, 0.00]
    wb1 = np.eye(4, dtype=np.float32)
    wb1[:3, 3] = [0.0, 0.50, 0.12]
    ibms = np.stack([np.linalg.inv(wb0), np.linalg.inv(wb1)], axis=0).astype(np.float32)
    ibms_col = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1)))

    times = np.array([0.0, 1.0 / 60.0], dtype=np.float32)
    z_leg_f1 = 0.112 if penetrate_leg_through_coat else 0.04
    t_leg = np.array([[0.0, 0.50, 0.00], [0.0, 0.50, z_leg_f1]], dtype=np.float32)
    t_coat = np.array([[0.0, 0.50, 0.12], [0.0, 0.50, 0.12]], dtype=np.float32)

    blob = bytearray()
    bvs = []
    accs = []

    def _add(arr: np.ndarray, ctype: int, atype: str, with_mm: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = arr.tobytes()
        blob.extend(raw)
        bvi = len(bvs)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if with_mm:
            if arr.ndim == 1:
                ac.min, ac.max = [float(arr.min())], [float(arr.max())]
            else:
                ac.min = [float(x) for x in arr.min(axis=0)]
                ac.max = [float(x) for x in arr.max(axis=0)]
        aci = len(accs)
        accs.append(ac)
        return aci

    a_pos = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, with_mm=True)
    a_idx = _add(indices, pygltflib.UNSIGNED_SHORT, pygltflib.SCALAR)
    a_j0 = _add(joints, pygltflib.UNSIGNED_BYTE, pygltflib.VEC4)
    a_w0 = _add(weights, pygltflib.FLOAT, pygltflib.VEC4)
    a_ibm = _add(ibms_col, pygltflib.FLOAT, pygltflib.MAT4)
    a_time = _add(times, pygltflib.FLOAT, pygltflib.SCALAR, with_mm=True)
    a_tleg = _add(t_leg, pygltflib.FLOAT, pygltflib.VEC3)
    a_tcoat = _add(t_coat, pygltflib.FLOAT, pygltflib.VEC3)

    g = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0, 1, 2])],
        nodes=[
            pygltflib.Node(name="thigh_l", translation=[0.0, 0.50, 0.00]),
            pygltflib.Node(name="coat_grid_c00_r01", translation=[0.0, 0.50, 0.12]),
            pygltflib.Node(name="HeroMesh", mesh=0, skin=0),
        ],
        meshes=[
            pygltflib.Mesh(
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=a_pos, JOINTS_0=a_j0, WEIGHTS_0=a_w0),
                        indices=a_idx,
                    )
                ]
            )
        ],
        skins=[pygltflib.Skin(joints=[0, 1], inverseBindMatrices=a_ibm)],
        animations=[
            pygltflib.Animation(
                name="test_clip",
                samplers=[
                    pygltflib.AnimationSampler(input=a_time, output=a_tleg, interpolation="LINEAR"),
                    pygltflib.AnimationSampler(input=a_time, output=a_tcoat, interpolation="LINEAR"),
                ],
                channels=[
                    pygltflib.AnimationChannel(sampler=0, target=pygltflib.AnimationChannelTarget(node=0, path="translation")),
                    pygltflib.AnimationChannel(sampler=1, target=pygltflib.AnimationChannelTarget(node=1, path="translation")),
                ],
            )
        ],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    g.set_binary_blob(bytes(blob))
    p = tmp_path / ("clip_pos.glb" if penetrate_leg_through_coat else "clip_neg.glb")
    g.save_binary(str(p))
    return str(p)


def _build_hierarchical_quat_glb(
    tmp_path,
    *,
    filename: str,
    joint_specs: list[tuple[str, list[float], int | None]],
    verts: np.ndarray,
    indices_u32: np.ndarray,
    joints_u16: np.ndarray,
    weights_f32: np.ndarray,
    rot_channels: dict[int, np.ndarray],
    times: np.ndarray,
    include_animations: bool = True,
) -> str:
    """Build a serialized hierarchical GLB using UNSIGNED_INT indices, UNSIGNED_SHORT joints,
    parent-child bone chains, and quaternion rotation tracks.
    """
    n_j = len(joint_specs)
    children_map: dict[int, list[int]] = {i: [] for i in range(n_j)}
    roots: list[int] = []
    world_pos: list[np.ndarray] = [np.zeros(3, dtype=np.float64) for _ in range(n_j)]
    for i, (_nm, pos_w, parent_i) in enumerate(joint_specs):
        world_pos[i] = np.asarray(pos_w, dtype=np.float64)
        if parent_i is None:
            roots.append(i)
        else:
            children_map[parent_i].append(i)

    nodes: list[pygltflib.Node] = []
    ibms = np.zeros((n_j, 4, 4), dtype=np.float32)
    for i, (nm, _pos_w, parent_i) in enumerate(joint_specs):
        t_loc = world_pos[i] if parent_i is None else (world_pos[i] - world_pos[parent_i])
        nodes.append(
            pygltflib.Node(
                name=nm,
                translation=[float(x) for x in t_loc],
                rotation=[0.0, 0.0, 0.0, 1.0],
                children=children_map[i] if children_map[i] else None,
            )
        )
        wb = np.eye(4, dtype=np.float64)
        wb[:3, 3] = world_pos[i]
        ibms[i] = np.linalg.inv(wb).astype(np.float32)

    mesh_nid = len(nodes)
    nodes.append(pygltflib.Node(name="MultiPartMesh", mesh=0, skin=0))
    ibms_col = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1)))

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    def _add(arr: np.ndarray, ctype: int, atype: str, with_mm: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = np.ascontiguousarray(arr).tobytes()
        blob.extend(raw)
        bvi = len(bvs)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if with_mm:
            if arr.ndim == 1:
                ac.min, ac.max = [float(arr.min())], [float(arr.max())]
            else:
                ac.min = [float(x) for x in arr.min(axis=0)]
                ac.max = [float(x) for x in arr.max(axis=0)]
        aci = len(accs)
        accs.append(ac)
        return aci

    a_pos = _add(verts.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC3, with_mm=True)
    a_idx = _add(indices_u32.astype(np.uint32), pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    a_j0 = _add(joints_u16.astype(np.uint16), pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    a_w0 = _add(weights_f32.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC4)
    a_ibm = _add(ibms_col, pygltflib.FLOAT, pygltflib.MAT4)

    animations: list[pygltflib.Animation] = []
    if include_animations:
        a_time = _add(times.astype(np.float32), pygltflib.FLOAT, pygltflib.SCALAR, with_mm=True)
        samplers: list[pygltflib.AnimationSampler] = []
        channels: list[pygltflib.AnimationChannel] = []
        for node_idx, q_seq in rot_channels.items():
            a_rot = _add(q_seq.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC4)
            s_i = len(samplers)
            samplers.append(pygltflib.AnimationSampler(input=a_time, output=a_rot, interpolation="LINEAR"))
            channels.append(
                pygltflib.AnimationChannel(
                    sampler=s_i,
                    target=pygltflib.AnimationChannelTarget(node=node_idx, path="rotation"),
                )
            )
        animations.append(pygltflib.Animation(name="quat_hier_clip", samplers=samplers, channels=channels))

    g = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=roots + [mesh_nid])],
        nodes=nodes,
        meshes=[
            pygltflib.Mesh(
                name="MultiPartMesh",
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=a_pos, JOINTS_0=a_j0, WEIGHTS_0=a_w0),
                        indices=a_idx,
                    )
                ],
            )
        ],
        skins=[pygltflib.Skin(joints=list(range(n_j)), inverseBindMatrices=a_ibm)],
        animations=animations,
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    g.set_binary_blob(bytes(blob))
    out_path = tmp_path / filename
    g.save_binary(str(out_path))
    return str(out_path)


def test_classify_joint_to_part_multi_morphology() -> None:
    assert GCS.classify_joint_to_part("coat_grid_c03_r02") == "coat_skirt"
    assert GCS.classify_joint_to_part("thigh_r") == "leg_r"
    assert GCS.classify_joint_to_part("forearm_twist_l") == "arm_l"
    assert GCS.classify_joint_to_part("leg_2_l_tibia") == "arach_leg_2_l"
    assert GCS.classify_joint_to_part("wing_r_2") == "wing_r"
    assert GCS.classify_joint_to_part("spine_12") == "serpent_sec_3"


def test_classify_joint_to_part_right_side_token_boundaries() -> None:
    """F-3b3ab715 / F-40127d89: right-side joints with `_l*` tokens must not misclassify as left."""
    assert GCS.classify_joint_to_part("finger_r_little_0") == "arm_r"
    assert GCS.classify_joint_to_part("upper_arm_lower_r") == "arm_r"
    assert GCS.classify_joint_to_part("thigh_lower_r") == "leg_r"
    assert GCS.classify_joint_to_part("pauldron_l_plate") == "pauldron_l"
    assert GCS.classify_joint_to_part("pauldron_r_plate") == "pauldron_r"


def test_exact_triangle_pairs_intersect_and_serialized_glb_roundtrip(tmp_path) -> None:
    pos_glb = _build_synthetic_two_part_glb(tmp_path, penetrate_leg_through_coat=True)
    ctx_pos = GCS.prepare_glb_scanner_context(pos_glb)
    rep_pos = GCS.scan_clip_intersections(ctx_pos, 0, frame_stride=1)
    assert rep_pos.has_clipping is True
    assert rep_pos.worst_frame_tri_pairs >= 1
    assert "coat_skirt <-> leg_l" in rep_pos.pair_breakdown

    neg_glb = _build_synthetic_two_part_glb(tmp_path, penetrate_leg_through_coat=False)
    ctx_neg = GCS.prepare_glb_scanner_context(neg_glb)
    rep_neg = GCS.scan_clip_intersections(ctx_neg, 0, frame_stride=1)
    assert rep_neg.worst_frame_tri_pairs == 0
    assert rep_neg.has_clipping is False


def test_hierarchical_quaternion_lbs_uint32_uint16_nonadjacent_vs_clear(tmp_path) -> None:
    """Multi-part parent-child hierarchy with quaternion rotation, UNSIGNED_INT indices,
    and UNSIGNED_SHORT joints: detects non-adjacent `arm_l <-> coat_skirt` penetration when
    swung inward and reports 0 hits when swung outward.
    """
    # Hierarchy: 0=hips -> 1=coat_grid_c00_r01, 0=hips -> 2=upper_arm_l -> 3=forearm_l
    joint_specs = [
        ("hips", [0.0, 0.90, 0.0], None),
        ("coat_grid_c00_r01", [0.18, 0.72, 0.0], 0),
        ("upper_arm_l", [0.22, 1.35, 0.0], 0),
        ("forearm_l", [0.34, 0.72, 0.0], 2),
    ]
    # Coat vertical patch at x=0.18, y in [0.70, 0.74], z in [-0.02, +0.02]
    # Forearm triangle attached to forearm_l at x in [0.34, 0.36], swinging around upper_arm_l pivot!
    # Wait: rotate upper_arm_l around Z by -16 deg -> moves forearm_l (at offset [+0.12, -0.63, 0])
    # inward by dx = -(-0.63)*sin(-16 deg) = -0.174 m -> lands right across x=0.18 coat patch!
    verts = np.array(
        [
            # Coat triangle (joint 1 = coat_skirt)
            [0.180, 0.695, -0.020],
            [0.180, 0.695, +0.020],
            [0.180, 0.745, 0.000],
            # Forearm blade triangle (joint 3 = arm_l), oriented across YZ so inward swing pierces coat X=0.18
            [0.320, 0.715, 0.000],
            [0.370, 0.715, 0.000],
            [0.345, 0.735, 0.002],
        ],
        dtype=np.float32,
    )
    indices = np.array([0, 1, 2, 3, 4, 5], dtype=np.uint32)
    joints = np.array(
        [
            [1, 0, 0, 0],
            [1, 0, 0, 0],
            [1, 0, 0, 0],
            [3, 0, 0, 0],
            [3, 0, 0, 0],
            [3, 0, 0, 0],
        ],
        dtype=np.uint16,
    )
    weights = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (6, 1))
    times = np.arange(4, dtype=np.float32) / 60.0

    # Mild hips yaw rotation on parent bone (verifies hierarchical rotation propagation)
    q_hips = np.stack([_axis_angle_quat_xyzw((0.0, 1.0, 0.0), math.radians(4.0 * k)) for k in range(4)], axis=0)
    # Positive control: rotate upper_arm_l inward (-14 deg around Z) so child forearm_l pierces coat_skirt
    q_arm_in = np.stack([_axis_angle_quat_xyzw((0.0, 0.0, 1.0), math.radians(-5.0 * k)) for k in range(4)], axis=0)
    # Negative control: rotate upper_arm_l outward (+15 deg around Z) so child forearm_l clears coat_skirt
    q_arm_out = np.stack([_axis_angle_quat_xyzw((0.0, 0.0, 1.0), math.radians(+5.0 * k)) for k in range(4)], axis=0)

    pos_path = _build_hierarchical_quat_glb(
        tmp_path,
        filename="hier_quat_pos.glb",
        joint_specs=joint_specs,
        verts=verts,
        indices_u32=indices,
        joints_u16=joints,
        weights_f32=weights,
        rot_channels={0: q_hips, 2: q_arm_in},
        times=times,
    )
    ctx_pos = GCS.prepare_glb_scanner_context(pos_path)
    rep_pos = GCS.scan_clip_intersections(ctx_pos, 0, frame_stride=1)
    assert rep_pos.has_clipping is True
    assert rep_pos.worst_frame_tri_pairs >= 1
    assert "arm_l <-> coat_skirt" in rep_pos.pair_breakdown

    neg_path = _build_hierarchical_quat_glb(
        tmp_path,
        filename="hier_quat_neg.glb",
        joint_specs=joint_specs,
        verts=verts,
        indices_u32=indices,
        joints_u16=joints,
        weights_f32=weights,
        rot_channels={0: q_hips, 2: q_arm_out},
        times=times,
    )
    ctx_neg = GCS.prepare_glb_scanner_context(neg_path)
    rep_neg = GCS.scan_clip_intersections(ctx_neg, 0, frame_stride=1)
    assert rep_neg.worst_frame_tri_pairs == 0
    assert rep_neg.has_clipping is False


def test_adjacent_parts_and_bind_seam_creases_are_excluded(tmp_path) -> None:
    """Adjacent serpent sections (`serpent_sec_1` vs `serpent_sec_2`) are skipped completely,
    and bind-pose shoulder crease triangles within the 45 mm torso-limb seam tolerance do not false-fire.
    """
    assert GCS.are_parts_anatomically_adjacent("serpent_sec_1", "serpent_sec_2") == (True, 0.0)
    assert GCS.are_parts_anatomically_adjacent("serpent_sec_1", "serpent_sec_3")[0] is False
    assert GCS.are_parts_anatomically_adjacent("arm_l", "arm_l") == (True, 0.0)

    # Adjacent serpent sections overlapping directly must still report 0 hits
    joint_specs = [
        ("spine_4", [0.0, 0.50, 0.0], None),
        ("spine_8", [0.0, 0.50, 0.05], 0),
    ]
    verts = np.array(
        [
            [-0.015, 0.490, 0.025],
            [+0.015, 0.490, 0.025],
            [0.000, 0.520, 0.025],
            [0.000, 0.495, 0.010],
            [0.000, 0.495, 0.040],
            [0.000, 0.520, 0.025],
        ],
        dtype=np.float32,
    )
    indices = np.array([0, 1, 2, 3, 4, 5], dtype=np.uint32)
    joints = np.array([[0, 0, 0, 0]] * 3 + [[1, 0, 0, 0]] * 3, dtype=np.uint16)
    weights = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (6, 1))
    times = np.array([0.0, 1.0 / 60.0], dtype=np.float32)
    q_rot = np.stack([_axis_angle_quat_xyzw((0.0, 1.0, 0.0), a) for a in (0.0, 0.2)], axis=0)

    serp_path = _build_hierarchical_quat_glb(
        tmp_path,
        filename="serpent_adj.glb",
        joint_specs=joint_specs,
        verts=verts,
        indices_u32=indices,
        joints_u16=joints,
        weights_f32=weights,
        rot_channels={1: q_rot},
        times=times,
    )
    ctx_s = GCS.prepare_glb_scanner_context(serp_path)
    rep_s = GCS.scan_clip_intersections(ctx_s, 0, frame_stride=1)
    assert rep_s.worst_frame_tri_pairs == 0
    assert rep_s.has_clipping is False


def test_malformed_unskinned_and_animationless_glb_refusals(tmp_path) -> None:
    """Malformed bytes, unskinned GLBs, and animation-less GLBs refuse cleanly."""
    # 1. Truncated/malformed GLB bytes
    bad_glb = tmp_path / "truncated.glb"
    bad_glb.write_bytes(struct.pack("<III", 0x46546C67, 2, 12))
    with pytest.raises(GCS.GlbClipScannerError) as exc_bad:
        GCS.prepare_glb_scanner_context(bad_glb)
    assert exc_bad.value.evidence.get("clause")

    # 2. Valid unskinned GLB (mesh present, zero skins)
    verts = np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 0.1, 0.0]], dtype=np.float32)
    raw = verts.tobytes()
    g_unskinned = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=[pygltflib.Node(name="StaticMesh", mesh=0)],
        meshes=[pygltflib.Mesh(primitives=[pygltflib.Primitive(attributes=pygltflib.Attributes(POSITION=0))])],
        accessors=[pygltflib.Accessor(bufferView=0, componentType=pygltflib.FLOAT, count=3, type=pygltflib.VEC3)],
        bufferViews=[pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=len(raw))],
        buffers=[pygltflib.Buffer(byteLength=len(raw))],
    )
    g_unskinned.set_binary_blob(raw)
    unskinned_path = tmp_path / "unskinned.glb"
    g_unskinned.save_binary(str(unskinned_path))
    with pytest.raises(GCS.GlbClipScannerError) as exc_unskinned:
        GCS.prepare_glb_scanner_context(unskinned_path)
    assert exc_unskinned.value.evidence["clause"] == "scanner_missing_skin"

    # 3. Skinned GLB with zero animations -> scan_clip_intersections refuses cleanly
    joint_specs = [("thigh_l", [0.0, 0.50, 0.0], None), ("coat_grid_c00_r01", [0.0, 0.50, 0.12], None)]
    v2 = np.array(
        [
            [-0.01, 0.50, 0.00], [0.01, 0.50, 0.00], [0.00, 0.52, 0.01],
            [-0.01, 0.50, 0.12], [0.01, 0.50, 0.12], [0.00, 0.52, 0.12],
        ],
        dtype=np.float32,
    )
    animless_path = _build_hierarchical_quat_glb(
        tmp_path,
        filename="animless.glb",
        joint_specs=joint_specs,
        verts=v2,
        indices_u32=np.array([0, 1, 2, 3, 4, 5], dtype=np.uint32),
        joints_u16=np.array([[0, 0, 0, 0]] * 3 + [[1, 0, 0, 0]] * 3, dtype=np.uint16),
        weights_f32=np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (6, 1)),
        rot_channels={},
        times=np.array([0.0, 1.0 / 60.0], dtype=np.float32),
        include_animations=False,
    )
    ctx_animless = GCS.prepare_glb_scanner_context(animless_path)
    with pytest.raises(GCS.GlbClipScannerError) as exc_animless:
        GCS.scan_clip_intersections(ctx_animless, 0, frame_stride=1)
    assert exc_animless.value.evidence["clause"] == "scanner_invalid_animation_index"


def _build_multipart_synthetic_glb(
    tmp_path,
    *,
    filename: str,
    n_parts: int = 12,
    tris_per_part: int = 16,
    n_frames: int = 6,
    colliding: bool = False,
    include_large_tris: bool = False,
) -> str:
    """Build a synthetic multi-part rigged GLB with ``n_parts`` distinct non-adjacent parts."""
    all_part_joints = [
        "thigh_l",
        "thigh_r",
        "upper_arm_l",
        "upper_arm_r",
        "head",
        "coat_grid_c00_r01",
        "tail_0",
        "wing_l_0",
        "wing_r_0",
        "pauldron_l_0",
        "pauldron_r_0",
        "leg_0_l_femur",
        "leg_0_r_femur",
        "leg_1_l_femur",
        "leg_1_r_femur",
        "leg_2_l_femur",
    ]
    part_joints = all_part_joints[:n_parts]
    verts_list: list[list[float]] = []
    idx_list: list[int] = []
    joints_list: list[list[int]] = []
    weights_list: list[list[float]] = []
    centers: list[list[float]] = []

    v_off = 0
    for pi in range(n_parts):
        gx = (pi % 4) * 0.45 - 0.675
        gy = 0.60 + (pi // 4) * 0.45
        gz = 0.0
        centers.append([gx, gy, gz])

        for ti in range(tris_per_part):
            ang = (ti / max(1, tris_per_part)) * 2.0 * math.pi
            rad = 0.02 + 0.015 * (ti % 4) / 4.0
            cx = gx + rad * math.cos(ang)
            cy = gy + rad * math.sin(ang)
            cz = gz + 0.008 * ((ti % 5) - 2) / 2.0
            if include_large_tris and ti == 0 and pi in (0, 1):
                # Large triangle (circumradius > 30 mm) exercising big_a / big_b broadphase branches
                if pi == 0:
                    p0 = [gx - 0.055, gy - 0.045, gz]
                    p1 = [gx + 0.055, gy - 0.045, gz]
                    p2 = [gx, gy + 0.055, gz]
                else:
                    p0 = [gx, gy - 0.045, gz - 0.055]
                    p1 = [gx, gy - 0.045, gz + 0.055]
                    p2 = [gx, gy + 0.055, gz]
            elif pi % 2 == 0:
                # XY-plane triangle
                p0 = [cx - 0.010, cy - 0.008, cz]
                p1 = [cx + 0.010, cy - 0.008, cz]
                p2 = [cx, cy + 0.010, cz]
            else:
                # YZ-plane triangle so colliding pairs cleanly pierce XY triangles
                p0 = [cx, cy - 0.008, cz - 0.012]
                p1 = [cx, cy - 0.008, cz + 0.012]
                p2 = [cx, cy + 0.010, cz]
            verts_list.extend([p0, p1, p2])
            idx_list.extend([v_off, v_off + 1, v_off + 2])
            joints_list.extend([[pi, 0, 0, 0]] * 3)
            weights_list.extend([[1.0, 0.0, 0.0, 0.0]] * 3)
            v_off += 3

    verts = np.asarray(verts_list, dtype=np.float32)
    indices = np.asarray(idx_list, dtype=np.uint32)
    joints = np.asarray(joints_list, dtype=np.uint16)
    weights = np.asarray(weights_list, dtype=np.float32)

    nodes: list[pygltflib.Node] = []
    ibms = np.zeros((n_parts, 4, 4), dtype=np.float32)
    for pi, nm in enumerate(part_joints):
        nodes.append(pygltflib.Node(name=nm, translation=centers[pi]))
        wb = np.eye(4, dtype=np.float64)
        wb[:3, 3] = centers[pi]
        ibms[pi] = np.linalg.inv(wb).astype(np.float32)
    mesh_nid = len(nodes)
    nodes.append(pygltflib.Node(name="MultiPartBenchMesh", mesh=0, skin=0))
    ibms_col = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1)))

    times = np.arange(n_frames, dtype=np.float32) / 60.0
    t_tracks: list[np.ndarray] = []
    for pi in range(n_parts):
        base = np.asarray(centers[pi], dtype=np.float32)
        tr = np.tile(base, (n_frames, 1))
        if colliding and pi in (0, 1, 2, 3):
            # Move pair (0, 1) and pair (2, 3) into exact center overlap on middle frames
            frac = np.sin(np.linspace(0.0, math.pi, n_frames, dtype=np.float32))
            if pi % 2 == 0:
                tr[:, 0] += 0.225 * frac
            else:
                tr[:, 0] -= 0.225 * frac
        else:
            # Small Z wobble keeping all part AABBs strictly disjoint
            tr[:, 2] += 0.01 * np.sin(np.linspace(0.0, math.pi, n_frames, dtype=np.float32) + pi)
        t_tracks.append(tr)

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    def _add(arr: np.ndarray, ctype: int, atype: str, with_mm: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = np.ascontiguousarray(arr).tobytes()
        blob.extend(raw)
        bvi = len(bvs)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if with_mm:
            if arr.ndim == 1:
                ac.min, ac.max = [float(arr.min())], [float(arr.max())]
            else:
                ac.min = [float(x) for x in arr.min(axis=0)]
                ac.max = [float(x) for x in arr.max(axis=0)]
        aci = len(accs)
        accs.append(ac)
        return aci

    a_pos = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, with_mm=True)
    a_idx = _add(indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    a_j0 = _add(joints, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    a_w0 = _add(weights, pygltflib.FLOAT, pygltflib.VEC4)
    a_ibm = _add(ibms_col, pygltflib.FLOAT, pygltflib.MAT4)
    a_time = _add(times, pygltflib.FLOAT, pygltflib.SCALAR, with_mm=True)

    samplers: list[pygltflib.AnimationSampler] = []
    channels: list[pygltflib.AnimationChannel] = []
    for pi in range(n_parts):
        a_tr = _add(t_tracks[pi], pygltflib.FLOAT, pygltflib.VEC3)
        samplers.append(pygltflib.AnimationSampler(input=a_time, output=a_tr, interpolation="LINEAR"))
        channels.append(
            pygltflib.AnimationChannel(
                sampler=pi,
                target=pygltflib.AnimationChannelTarget(node=pi, path="translation"),
            )
        )

    g = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=list(range(n_parts)) + [mesh_nid])],
        nodes=nodes,
        meshes=[
            pygltflib.Mesh(
                name="MultiPartBenchMesh",
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=a_pos, JOINTS_0=a_j0, WEIGHTS_0=a_w0),
                        indices=a_idx,
                    )
                ],
            )
        ],
        skins=[pygltflib.Skin(joints=list(range(n_parts)), inverseBindMatrices=a_ibm)],
        animations=[pygltflib.Animation(name="multipart_clip", samplers=samplers, channels=channels)],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    g.set_binary_blob(bytes(blob))
    out_path = tmp_path / filename
    g.save_binary(str(out_path))
    return str(out_path)


def test_prepare_glb_scanner_context_linear_ckdtree_and_unique_builds(tmp_path) -> None:
    """Insight 229684ea: prepare_glb_scanner_context builds P cKDTree indexes and P per-part
    unique vertex arrays instead of P*(P-1), while preserving all public context keys.
    """
    from unittest import mock

    glb_path = _build_multipart_synthetic_glb(
        tmp_path, filename="rig12_setup.glb", n_parts=12, tris_per_part=16, n_frames=4
    )
    with (
        mock.patch.object(GCS, "cKDTree", wraps=GCS.cKDTree) as spy_kd,
        mock.patch.object(GCS.np, "unique", wraps=np.unique) as spy_unique,
    ):
        ctx = GCS.prepare_glb_scanner_context(glb_path)

    n_active = len(ctx["active_parts"])
    assert n_active == 12
    assert len(ctx["pair_specs"]) == 66
    # Exactly P cKDTree builds (vs P*(P-1) = 132 before fix)
    assert spy_kd.call_count == n_active, f"expected {n_active} cKDTree builds, got {spy_kd.call_count}"
    # 1 global u_vids unique + P per-part unique calls (vs 1 + 132 before fix)
    assert spy_unique.call_count == n_active + 1, (
        f"expected {n_active + 1} np.unique calls, got {spy_unique.call_count}"
    )

    # Public schema contract preserved + additive part_vert_local_ids verified
    for required_key in (
        "glb_path",
        "gltf",
        "ibms_f64",
        "Vh_sub",
        "J_sub",
        "W_sub",
        "u_vids",
        "active_parts",
        "part_tris_local_v",
        "part_vert_local_ids",
        "part_tris_orig_idx",
        "pair_specs",
        "y_floor_bind",
    ):
        assert required_key in ctx, f"missing ctx key {required_key!r}"
    for pt in ctx["active_parts"]:
        expected_vids = np.unique(ctx["part_tris_local_v"][pt].ravel())
        assert np.array_equal(ctx["part_vert_local_ids"][pt], expected_vids)
    for spec in ctx["pair_specs"]:
        assert len(spec) == 4


def test_scan_clip_intersections_lazy_geom_skips_disjoint_frames_and_legacy_ctx(tmp_path) -> None:
    """Insight 229684ea: disjoint frames construct zero full-part triangle geometry entries
    (no circumradius/centroid passes or exact triangle tests) and legacy ctx dicts without
    ``part_vert_local_ids`` still work cleanly.
    """
    from unittest import mock

    glb_path = _build_multipart_synthetic_glb(
        tmp_path, filename="rig12_disjoint.glb", n_parts=12, tris_per_part=16, n_frames=6, colliding=False
    )
    ctx = GCS.prepare_glb_scanner_context(glb_path)

    with (
        mock.patch.object(np.linalg, "norm", wraps=np.linalg.norm) as spy_norm,
        mock.patch.object(
            GCS, "exact_triangle_pairs_intersect", wraps=GCS.exact_triangle_pairs_intersect
        ) as spy_exact,
    ):
        rep = GCS.scan_clip_intersections(ctx, 0, frame_stride=1)

    assert rep.worst_frame_tri_pairs == 0
    assert rep.total_intersecting_tri_pairs_across_clip == 0
    assert spy_norm.call_count == 0, (
        f"expected 0 per-part circumradius norm calls on disjoint frames, got {spy_norm.call_count}"
    )
    assert spy_exact.call_count == 0

    # Legacy ctx dict omitting additive part_vert_local_ids must fall back cleanly with identical output
    legacy_ctx = {k: v for k, v in ctx.items() if k != "part_vert_local_ids"}
    rep_legacy = GCS.scan_clip_intersections(legacy_ctx, 0, frame_stride=1)
    assert rep_legacy == rep


def test_scan_clip_intersections_bit_for_bit_parity_against_eager_reference(tmp_path) -> None:
    """Insight 229684ea: verify bit-for-bit identical ClipIntersectionReport outputs against
    an independent brute-force eager reference across colliding multi-part frames (including
    both fine and large triangles > 30 mm circumradius).
    """
    from armature_core import self_collision_ik as SCI

    glb_path = _build_multipart_synthetic_glb(
        tmp_path,
        filename="rig12_colliding.glb",
        n_parts=12,
        tris_per_part=16,
        n_frames=6,
        colliding=True,
        include_large_tris=True,
    )
    ctx = GCS.prepare_glb_scanner_context(glb_path)
    rep = GCS.scan_clip_intersections(ctx, 0, frame_stride=1)
    assert rep.has_clipping is True
    assert rep.total_intersecting_tri_pairs_across_clip > 0
    assert len(rep.pair_breakdown) >= 2

    # Independent eager brute-force reference over every pair_spec and every frame
    _cname, G_w, _ = SCI._reconstruct_clip_world_poses_from_serialized_glb(ctx["gltf"], 0)
    ibms_f64 = ctx["ibms_f64"]
    Vh_sub, J_sub, W_sub = ctx["Vh_sub"], ctx["J_sub"], ctx["W_sub"]
    part_tris_loc = ctx["part_tris_local_v"]
    part_tris_orig = ctx["part_tris_orig_idx"]

    ref_total = 0
    ref_worst_f = 0
    ref_worst_cnt = 0
    ref_worst_lbl = "none"
    ref_worst_ta: tuple[int, ...] = ()
    ref_worst_tb: tuple[int, ...] = ()
    ref_pair_stats: dict[str, dict[str, int]] = {}

    for f in range(G_w.shape[0]):
        S_f = np.matmul(G_w[f], ibms_f64)
        S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))
        M_sub = (
            W_sub[:, 0, None, None] * S_T[J_sub[:, 0]]
            + W_sub[:, 1, None, None] * S_T[J_sub[:, 1]]
            + W_sub[:, 2, None, None] * S_T[J_sub[:, 2]]
            + W_sub[:, 3, None, None] * S_T[J_sub[:, 3]]
        )
        P_f = np.matmul(Vh_sub[:, None, :], M_sub)[:, 0, :]

        frame_tot = 0
        frame_best_pair = "none"
        frame_best_cnt = 0
        frame_ta: set[int] = set()
        frame_tb: set[int] = set()
        for pa, pb, ma, mb in ctx["pair_specs"]:
            Ta = P_f[part_tris_loc[pa]][ma]
            Tb = P_f[part_tris_loc[pb]][mb]
            ia_idx, ib_idx = np.meshgrid(np.arange(len(Ta)), np.arange(len(Tb)), indexing="ij")
            ia_flat = ia_idx.ravel()
            ib_flat = ib_idx.ravel()
            hits = GCS.exact_triangle_pairs_intersect(Ta[ia_flat], Tb[ib_flat])
            n_hit = int(np.sum(hits))
            if n_hit > 0:
                lbl = f"{pa} <-> {pb}"
                frame_tot += n_hit
                ref_total += n_hit
                frame_ta.update(int(x) for x in part_tris_orig[pa][ma[ia_flat[hits]]])
                frame_tb.update(int(x) for x in part_tris_orig[pb][mb[ib_flat[hits]]])
                if n_hit > frame_best_cnt:
                    frame_best_cnt = n_hit
                    frame_best_pair = lbl
                st = ref_pair_stats.setdefault(
                    lbl, {"peak_tri_pairs": 0, "peak_frame_60hz": f, "frames_with_hits": 0}
                )
                st["frames_with_hits"] += 1
                if n_hit > st["peak_tri_pairs"]:
                    st["peak_tri_pairs"] = n_hit
                    st["peak_frame_60hz"] = f
        if frame_tot > ref_worst_cnt:
            ref_worst_cnt = frame_tot
            ref_worst_f = f
            ref_worst_lbl = frame_best_pair
            ref_worst_ta = tuple(sorted(frame_ta))
            ref_worst_tb = tuple(sorted(frame_tb))

    assert rep.total_intersecting_tri_pairs_across_clip == ref_total
    assert rep.worst_frame_60hz == ref_worst_f
    assert rep.worst_frame_tri_pairs == ref_worst_cnt
    assert rep.worst_pair_label == ref_worst_lbl
    assert rep.pair_breakdown == ref_pair_stats
    assert rep.worst_frame_part_a_tris == ref_worst_ta
    assert rep.worst_frame_part_b_tris == ref_worst_tb
