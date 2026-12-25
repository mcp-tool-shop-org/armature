# SPDX-License-Identifier: MIT
"""Unit and real-GLB boundary tests for `tools.armature_core.glb_clip_scanner`."""

from __future__ import annotations

import numpy as np
import pygltflib

from tools.armature_core import glb_clip_scanner as GCS


def _build_synthetic_two_part_glb(tmp_path, *, penetrate_leg_through_coat: bool) -> str:
    """Build a real binary serialized 2-joint (`leg_l`, `coat_0`) GLB with 2 frames (60 Hz)
    to verify positive-control triangle intersection detection and zero-clip negative control.
    """
    # Joint 0 = leg_l at [0, 0.5, 0], Joint 1 = coat_0 at [0, 0.5, 0.12]
    # Leg triangle lies in XZ plane at y = 0.50..0.58; Coat quad lies vertically at z = 0.12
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
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=int(len(arr)), type=atype)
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


def test_classify_joint_to_part_multi_morphology() -> None:
    assert GCS.classify_joint_to_part("coat_grid_c03_r02") == "coat_skirt"
    assert GCS.classify_joint_to_part("thigh_r") == "leg_r"
    assert GCS.classify_joint_to_part("forearm_twist_l") == "arm_l"
    assert GCS.classify_joint_to_part("leg_2_l_tibia") == "arach_leg_2_l"
    assert GCS.classify_joint_to_part("wing_r_2") == "wing_r"
    assert GCS.classify_joint_to_part("spine_12") == "serpent_sec_3"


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
