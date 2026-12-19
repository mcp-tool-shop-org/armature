"""Tests for armature_core.external_rig (zero bpy, zero network)."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
import pytest

from armature_core import sitelist
from armature_core.errors import ArmatureError
from armature_core.external_rig import (
    ExternalRigError,
    adapt_rigged_glb,
    inspect_rigged_glb,
)


def _make_glb(
    joint_names: list[str],
    weights_arr: np.ndarray,
    weight_ct: int = 5126,
    with_skin: bool = True,
) -> tuple[bytes, bytes]:
    n = int(weights_arr.shape[0])
    pos = np.zeros((n, 3), dtype=np.float32)
    joints = np.zeros((n, 4), dtype=np.uint8)
    bin_bytes = pos.tobytes() + joints.tobytes() + weights_arr.tobytes()

    attrs = {"POSITION": 0}
    bvs = [{"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes}]
    accs = [
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": n,
            "type": "VEC3",
            "min": [0.0, 0.0, 0.0],
            "max": [0.0, 0.0, 0.0],
        }
    ]
    if with_skin:
        attrs["JOINTS_0"] = 1
        attrs["WEIGHTS_0"] = 2
        bvs.extend([
            {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": joints.nbytes},
            {"buffer": 0, "byteOffset": pos.nbytes + joints.nbytes, "byteLength": weights_arr.nbytes},
        ])
        accs.extend([
            {"bufferView": 1, "componentType": 5121, "count": n, "type": "VEC4"},
            {"bufferView": 2, "componentType": weight_ct, "count": n, "type": "VEC4"},
        ])

    nodes = [{"name": name} for name in joint_names]
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_bytes)}],
        "bufferViews": bvs,
        "accessors": accs,
        "meshes": [{"name": "mesh", "primitives": [{"attributes": attrs}]}],
        "nodes": nodes,
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if with_skin:
        gltf["skins"] = [{"joints": list(range(len(joint_names)))}]

    json_raw = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(json_raw) % 4)) % 4
    if pad:
        json_raw += b" " * pad

    total_len = 12 + 8 + len(json_raw) + 8 + len(bin_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    jhead = struct.pack("<II", len(json_raw), 0x4E4F534A)
    bhead = struct.pack("<II", len(bin_bytes), 0x004E4942)
    return header + jhead + json_raw + bhead + bin_bytes, bin_bytes


def _extract_bin(glb_path: Path) -> bytes:
    raw = glb_path.read_bytes()
    _m, _v, length = struct.unpack_from("<III", raw, 0)
    off = 12
    while off < length:
        clen, ctype = struct.unpack_from("<II", raw, off)
        off += 8
        if ctype == 0x004E4942:
            return raw[off : off + clen]
        off += clen
    return b""


def test_armature_sitelist_glb(tmp_path: Path) -> None:
    w = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (6, 1))
    glb, _bin = _make_glb(list(sitelist.ALL_NAMES), w, weight_ct=5126)
    p = tmp_path / "armature.glb"
    p.write_bytes(glb)

    rep = inspect_rigged_glb(p)
    assert rep["convention"] == "armature_sitelist"
    assert rep["joint_count"] == len(sitelist.ALL_NAMES)
    assert rep["weights"]["is_live"] is True
    assert rep["weights"]["zero_weight_vertices"] == 0
    assert rep["weights"]["unnormalized_vertices"] == 0


def test_mixamo_humanoid_mapping_and_bin_identity(tmp_path: Path) -> None:
    mixamo_joints = [
        "mixamorig:Hips",
        "mixamorig:Spine",
        "mixamorig:Spine2",
        "mixamorig:Neck",
        "mixamorig:Head",
        "mixamorig:LeftArm",
        "mixamorig:LeftForeArm",
        "mixamorig:LeftHand",
        "mixamorig:RightArm",
        "mixamorig:RightForeArm",
        "mixamorig:RightHand",
        "mixamorig:LeftUpLeg",
        "mixamorig:LeftLeg",
        "mixamorig:LeftFoot",
        "mixamorig:RightUpLeg",
        "mixamorig:RightLeg",
        "mixamorig:RightFoot",
    ]
    w = np.tile(np.array([[0.5, 0.5, 0.0, 0.0]], dtype=np.float32), (5, 1))
    glb, orig_bin = _make_glb(mixamo_joints, w, weight_ct=5126)
    src = tmp_path / "mixamo.glb"
    dst = tmp_path / "adapted.glb"
    src.write_bytes(glb)

    rep = inspect_rigged_glb(src)
    assert rep["convention"] == "mixamo"
    assert rep["sitelist_mapping"]["mixamorig:Hips"] == "hips"
    assert rep["sitelist_mapping"]["mixamorig:LeftArm"] == "shoulder.L"
    assert rep["sitelist_mapping"]["mixamorig:RightFoot"] == "ankle.R"

    res = adapt_rigged_glb(src, dst, target_convention="armature")
    assert res["source_convention"] == "mixamo"
    assert res["target_convention"] == "armature"
    assert _extract_bin(dst) == orig_bin

    rep2 = inspect_rigged_glb(dst)
    assert "hips" in rep2["joint_names"]
    assert "shoulder.L" in rep2["joint_names"]
    assert "ankle.R" in rep2["joint_names"]


def test_dragon_27_bone_creature_not_refused(tmp_path: Path) -> None:
    names = (
        ["pelvis", "spine_0", "spine_1", "chest", "neck_0", "head"]
        + [f"tail_{i}" for i in range(5)]
        + [f"wing_l_{i}" for i in range(4)]
        + [f"wing_r_{i}" for i in range(4)]
        + ["front_leg_l_0", "front_leg_l_1", "front_leg_r_0", "front_leg_r_1"]
        + ["hind_leg_l_0", "hind_leg_l_1", "hind_leg_r_0", "hind_leg_r_1"]
    )
    assert len(names) == 27
    w = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (8, 1))
    glb, _bin = _make_glb(names, w, weight_ct=5126)
    p = tmp_path / "dragon.glb"
    p.write_bytes(glb)

    rep = inspect_rigged_glb(p)
    assert rep["convention"] == "creature_multi_limb"
    assert rep["joint_count"] == 27
    assert len(rep["creature_chains"]["tail"]) == 5
    assert len(rep["creature_chains"]["wings"]) == 8
    assert len(rep["creature_chains"]["front_legs"]) == 4
    assert len(rep["creature_chains"]["hind_legs"]) == 4


def test_unsigned_byte_normalized_weights(tmp_path: Path) -> None:
    w = np.array([
        [255, 0, 0, 0],
        [128, 127, 0, 0],
        [200, 0, 0, 0],  # unnormalized (~0.784)
    ], dtype=np.uint8)
    glb, _bin = _make_glb(["bone_0", "bone_1"], w, weight_ct=5121)
    p = tmp_path / "u8.glb"
    p.write_bytes(glb)

    rep = inspect_rigged_glb(p)
    assert rep["convention"] == "generic_indexed"
    assert rep["weights"]["component_types"] == [5121]
    assert rep["weights"]["is_live"] is True
    assert rep["weights"]["zero_weight_vertices"] == 0
    assert rep["weights"]["unnormalized_vertices"] == 1


def test_dead_zero_weight_binding_refused(tmp_path: Path) -> None:
    w = np.zeros((4, 4), dtype=np.float32)
    glb, _bin = _make_glb(["hips", "spine"], w, weight_ct=5126)
    src = tmp_path / "dead.glb"
    dst = tmp_path / "out.glb"
    src.write_bytes(glb)

    rep = inspect_rigged_glb(src)
    assert rep["weights"]["all_weights_zero"] is True
    assert rep["weights"]["is_live"] is False

    with pytest.raises(ExternalRigError) as exc_info:
        adapt_rigged_glb(src, dst)
    assert isinstance(exc_info.value, ArmatureError)
    assert exc_info.value.clause == "dead_zero_weight_binding"
    assert exc_info.value.evidence["zero_weight_vertices"] == 4


def test_corrupt_and_skinless_glb_refused(tmp_path: Path) -> None:
    corrupt = tmp_path / "bad.glb"
    corrupt.write_bytes(b"NOTGLB123456")
    with pytest.raises(ExternalRigError) as exc_info:
        inspect_rigged_glb(corrupt)
    assert exc_info.value.clause == "corrupt_glb"

    w = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (3, 1))
    skinless_bytes, _b = _make_glb(["hips"], w, with_skin=False)
    skinless = tmp_path / "skinless.glb"
    skinless.write_bytes(skinless_bytes)
    with pytest.raises(ExternalRigError) as exc2:
        inspect_rigged_glb(skinless)
    assert exc2.value.clause == "missing_skin"
