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


def test_all_remaining_external_rig_refusal_clauses(tmp_path: Path) -> None:
    from armature_core.external_rig import _decode_weights, _read_accessor

    # io_error
    with pytest.raises(ExternalRigError) as e_io:
        inspect_rigged_glb(tmp_path / "does_not_exist.glb")
    assert e_io.value.clause == "io_error"

    # unsupported_gltf_version
    bad_ver = tmp_path / "v1.glb"
    bad_ver.write_bytes(struct.pack("<III", 0x46546C67, 1, 12))
    with pytest.raises(ExternalRigError) as e_ver:
        inspect_rigged_glb(bad_ver)
    assert e_ver.value.clause == "unsupported_gltf_version"

    # corrupt_json
    bad_json_payload = b"{not-json!!!"
    bad_json = tmp_path / "bad_json.glb"
    bad_json.write_bytes(
        struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(bad_json_payload))
        + struct.pack("<II", len(bad_json_payload), 0x4E4F534A)
        + bad_json_payload
    )
    with pytest.raises(ExternalRigError) as e_cj:
        inspect_rigged_glb(bad_json)
    assert e_cj.value.clause == "corrupt_json"

    # missing_json_chunk
    only_bin = tmp_path / "only_bin.glb"
    only_bin.write_bytes(
        struct.pack("<III", 0x46546C67, 2, 12 + 8 + 4)
        + struct.pack("<II", 4, 0x004E4942)
        + b"\x00\x00\x00\x00"
    )
    with pytest.raises(ExternalRigError) as e_mjc:
        inspect_rigged_glb(only_bin)
    assert e_mjc.value.clause == "missing_json_chunk"

    # Direct accessor & weight decoder clauses
    with pytest.raises(ExternalRigError) as e_ia:
        _read_accessor({"accessors": [], "bufferViews": []}, b"1234", 0)
    assert e_ia.value.clause == "invalid_accessor"

    with pytest.raises(ExternalRigError) as e_ibv:
        _read_accessor({"accessors": [{"bufferView": 9}], "bufferViews": []}, b"1234", 0)
    assert e_ibv.value.clause == "invalid_buffer_view"

    with pytest.raises(ExternalRigError) as e_mbc:
        _read_accessor({"accessors": [{"bufferView": 0}], "bufferViews": [{}]}, None, 0)
    assert e_mbc.value.clause == "missing_bin_chunk"

    with pytest.raises(ExternalRigError) as e_uaf:
        _read_accessor(
            {"accessors": [{"bufferView": 0, "componentType": 9999, "type": "VEC4"}], "bufferViews": [{}]},
            b"1234",
            0,
        )
    assert e_uaf.value.clause == "unsupported_accessor_format"

    with pytest.raises(ExternalRigError) as e_cbb:
        _read_accessor(
            {
                "accessors": [{"bufferView": 0, "componentType": 5126, "type": "VEC4", "count": 4}],
                "bufferViews": [{"byteOffset": 0, "byteLength": 64}],
            },
            b"short",
            0,
        )
    assert e_cbb.value.clause == "corrupt_bin_bounds"

    with pytest.raises(ExternalRigError) as e_uwt:
        _decode_weights(np.zeros((2, 4), dtype=np.uint32), 5125)
    assert e_uwt.value.clause == "unsupported_weight_type"

    # Helper to write custom JSON-only GLB
    def _write_json_glb(p: Path, obj: dict) -> Path:
        jr = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        jr += b" " * ((4 - (len(jr) % 4)) % 4)
        p.write_bytes(
            struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jr))
            + struct.pack("<II", len(jr), 0x4E4F534A)
            + jr
        )
        return p

    # invalid_joint_index
    p_iji = _write_json_glb(
        tmp_path / "iji.glb",
        {"asset": {"version": "2.0"}, "nodes": [{"name": "root"}], "skins": [{"joints": [5]}]},
    )
    with pytest.raises(ExternalRigError) as e_iji:
        inspect_rigged_glb(p_iji)
    assert e_iji.value.clause == "invalid_joint_index"

    # empty_skin
    p_es = _write_json_glb(
        tmp_path / "es.glb",
        {"asset": {"version": "2.0"}, "nodes": [{"name": "root"}], "skins": [{"joints": []}]},
    )
    with pytest.raises(ExternalRigError) as e_es:
        inspect_rigged_glb(p_es)
    assert e_es.value.clause == "empty_skin"

    # missing_skin_attributes
    p_msa = _write_json_glb(
        tmp_path / "msa.glb",
        {
            "asset": {"version": "2.0"},
            "nodes": [{"name": "hips"}],
            "skins": [{"joints": [0]}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        },
    )
    with pytest.raises(ExternalRigError) as e_msa:
        inspect_rigged_glb(p_msa)
    assert e_msa.value.clause == "missing_skin_attributes"

    # unknown_convention
    w = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (2, 1))
    ok_bytes, _b = _make_glb(["hips"], w)
    ok_p = tmp_path / "ok.glb"
    ok_p.write_bytes(ok_bytes)
    with pytest.raises(ExternalRigError) as e_uc:
        adapt_rigged_glb(ok_p, tmp_path / "out.glb", target_convention="unreal")
    assert e_uc.value.clause == "unknown_convention"

