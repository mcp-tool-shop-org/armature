"""Tests for armature_core.external_rig v0.8.0 extensions (Sprint 72)."""

from __future__ import annotations

import ast
import hashlib
import json
import py_compile
import struct
from pathlib import Path

import numpy as np
import pytest
from armature_core.errors import ArmatureError
from armature_core.external_rig import (
    CHUNK_BIN,
    CHUNK_JSON,
    GLB_MAGIC,
    ExternalRigError,
    _write_glb,
    adapt_rigged_glb,
    inspect_rigged_glb,
    inspect_socket_asset_glb,
)


def _make_glb_bytes(
    nodes: list[dict],
    *,
    with_skin: bool = True,
    joint_indices: list[int] | None = None,
    morph_names: list[str] | None = None,
    raw_bin_extra: bytes = b"",
) -> tuple[bytes, bytes]:
    n = 4
    pos = np.zeros((n, 3), dtype=np.float32)
    joints = np.zeros((n, 4), dtype=np.uint8)
    weights = np.tile(np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32), (n, 1))
    bin_bytes = pos.tobytes() + joints.tobytes() + weights.tobytes() + raw_bin_extra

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
            {"buffer": 0, "byteOffset": pos.nbytes + joints.nbytes, "byteLength": weights.nbytes},
        ])
        accs.extend([
            {"bufferView": 1, "componentType": 5121, "count": n, "type": "VEC4"},
            {"bufferView": 2, "componentType": 5126, "count": n, "type": "VEC4"},
        ])

    prim: dict = {"attributes": attrs}
    mesh: dict = {"name": "mesh", "primitives": [prim]}
    if morph_names:
        prim["targets"] = [{"POSITION": 0} for _ in morph_names]
        mesh["weights"] = [0.0 for _ in morph_names]
        mesh["extras"] = {"targetNames": list(morph_names)}

    gltf: dict = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_bytes)}],
        "bufferViews": bvs,
        "accessors": accs,
        "meshes": [mesh],
        "nodes": nodes,
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if with_skin:
        j_list = list(range(len(nodes))) if joint_indices is None else joint_indices
        gltf["skins"] = [{"joints": j_list}]

    json_raw = json.dumps(gltf, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(json_raw) % 4)) % 4
    if pad:
        json_raw += b" " * pad
    bin_pad = (4 - (len(bin_bytes) % 4)) % 4
    if bin_pad:
        bin_bytes += b"\x00" * bin_pad

    total_len = 12 + 8 + len(json_raw) + 8 + len(bin_bytes)
    header = struct.pack("<III", GLB_MAGIC, 2, total_len)
    jhead = struct.pack("<II", len(json_raw), CHUNK_JSON)
    bhead = struct.pack("<II", len(bin_bytes), CHUNK_BIN)
    return header + jhead + json_raw + bhead + bin_bytes, bin_bytes


def _read_raw_chunks(path: Path) -> tuple[bytes, bytes]:
    raw = path.read_bytes()
    _m, _v, total_len = struct.unpack_from("<III", raw, 0)
    off = 12
    j_chunk = b""
    b_chunk = b""
    while off < total_len:
        clen, ctype = struct.unpack_from("<II", raw, off)
        off += 8
        payload = raw[off : off + clen]
        off += clen
        if ctype == CHUNK_JSON:
            j_chunk = payload
        elif ctype == CHUNK_BIN:
            b_chunk = payload
    return j_chunk, b_chunk


def test_source_ascii_and_no_bare_assert() -> None:
    tool_path = Path(__file__).resolve().parents[1] / "tools" / "armature_core" / "external_rig.py"
    for p in (tool_path, Path(__file__)):
        txt = p.read_bytes().decode("ascii")
        py_compile.compile(str(p), doraise=True)
        if p == tool_path:
            tree = ast.parse(txt, filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assert):
                    pytest.fail(f"bare assert forbidden in {p}")


def test_json_0x20_bin_0x00_padding_and_bin_sha256_identity(tmp_path: Path) -> None:
    out_raw = tmp_path / "padded.glb"
    unpadded_bin = b"\x01\x02\x03"
    _write_glb(out_raw, {"asset": {"version": "2.0"}, "a": 1}, unpadded_bin)
    j_chunk, b_chunk = _read_raw_chunks(out_raw)
    assert len(j_chunk) % 4 == 0
    assert all(b == 0x20 for b in j_chunk[len(j_chunk.rstrip(b" ")) :])
    assert len(b_chunk) % 4 == 0
    assert b_chunk == b"\x01\x02\x03\x00"

    nodes = [
        {"name": "mixamorig:Hips"},
        {"name": "mixamorig:Spine"},
        {"name": "mixamorig:Head"},
    ]
    glb, orig_bin = _make_glb_bytes(nodes, with_skin=True)
    src = tmp_path / "src.glb"
    dst = tmp_path / "dst.glb"
    src.write_bytes(glb)

    res = adapt_rigged_glb(src, dst, target_convention="armature")
    expected_sha = hashlib.sha256(orig_bin).hexdigest()
    assert res["bin_sha256"] == expected_sha
    j2, b2 = _read_raw_chunks(dst)
    assert len(j2) % 4 == 0
    assert all(b == 0x20 for b in j2[len(j2.rstrip(b" ")) :])
    assert hashlib.sha256(b2).hexdigest() == expected_sha


def test_bin_sha256_mismatch_clause_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import armature_core.external_rig as er

    nodes = [{"name": "mixamorig:Hips"}]
    glb, _orig = _make_glb_bytes(nodes, with_skin=True)
    src = tmp_path / "src.glb"
    dst = tmp_path / "dst.glb"
    src.write_bytes(glb)

    def _corrupt_writer(path: str | Path, gltf_obj: dict, bin_bytes: bytes | None) -> None:
        tampered = b"\xff" + (bin_bytes[1:] if bin_bytes else b"")
        _write_glb(path, gltf_obj, tampered)

    monkeypatch.setattr(er, "_write_glb", _corrupt_writer)
    with pytest.raises(ExternalRigError) as exc_info:
        adapt_rigged_glb(src, dst, target_convention="armature")
    assert isinstance(exc_info.value, ArmatureError)
    assert exc_info.value.clause == "bin_sha256_mismatch"


@pytest.mark.parametrize(
    "joint_names,expected_subtype,chain_key,min_count",
    [
        ([f"spine_{i}" for i in range(4)] + [f"tail_{i}" for i in range(5)], "serpentine", "tail", 5),
        (
            ["core_0"] + [f"leg_{k}_{s}_{seg}" for k in range(3) for s in ("l", "r") for seg in (0, 1)],
            "arachnid",
            "legs",
            12,
        ),
        (
            ["pelvis", "spine_0"] + [f"arm_{k}_{s}_{seg}" for k in range(2) for s in ("l", "r") for seg in (0, 1)],
            "multi_arm",
            "arms",
            8,
        ),
        (["core_0", "tentacle_0_0", "tentacle_0_1", "tentacle_1_0", "tentacle_1_1"], "floating", "tentacles", 4),
    ],
)
def test_exotic_creature_chains_and_subtypes(
    tmp_path: Path,
    joint_names: list[str],
    expected_subtype: str,
    chain_key: str,
    min_count: int,
) -> None:
    nodes = [{"name": n} for n in joint_names]
    glb, _b = _make_glb_bytes(nodes, with_skin=True)
    p = tmp_path / f"{expected_subtype}.glb"
    p.write_bytes(glb)

    rep = inspect_rigged_glb(p)
    assert rep["convention"] == "creature_multi_limb"
    assert rep["exotic_subtype"] == expected_subtype
    assert len(rep["creature_chains"][chain_key]) >= min_count


@pytest.mark.parametrize("convention", ["standard", "facet"])
def test_hero_face_hands_both_conventions_and_morphs(tmp_path: Path, convention: str) -> None:
    fingers = ("thumb", "index", "middle", "ring", "pinky")
    if convention == "standard":
        phalanges = [f"{f}_{s}_{side}" for side in ("l", "r") for f in fingers for s in (1, 2, 3)]
    else:
        phalanges = [f"finger_{side}_{f}_{s}" for side in ("l", "r") for f in fingers for s in (0, 1, 2)]
    morph_names = ["blink_l", "blink_r", "jaw_open", "smile", "frown", "brow_up"]
    nodes = (
        [{"name": "hips"}, {"name": "head"}, {"name": "jaw"}]
        + [{"name": "socket_eye_l", "extras": {"charter_socket": True}}]
        + [{"name": "socket_eye_r", "extras": {"charter_socket": True}}]
        + [{"name": n} for n in phalanges]
    )
    glb, _b = _make_glb_bytes(nodes, with_skin=True, morph_names=morph_names)
    p = tmp_path / f"hero_{convention}.glb"
    p.write_bytes(glb)

    rep = inspect_rigged_glb(p)
    hfh = rep["hero_face_hands"]
    assert hfh["phalange_count"] == 30
    assert hfh["phalange_convention"] == convention
    assert hfh["has_all_30_phalanges"] is True
    assert hfh["has_jaw"] is True
    assert hfh["has_eye_sockets"] is True
    assert rep["morph_targets"]["count"] == 6
    assert rep["morph_targets"]["target_names"] == morph_names
    assert len(rep["sockets"]) == 2


def test_unskinned_socket_assets_ship_and_wearable(tmp_path: Path) -> None:
    ship_nodes = [
        {"name": "hull"},
        {"name": "socket_buoyancy_pivot", "extras": {"charter_socket": True}},
        {"name": "socket_helm", "extras": {"charter_socket": True}},
        {"name": "socket_lantern_bow", "extras": {"charter_socket": True}},
        {"name": "socket_cargo_0", "extras": {"charter_socket": True}},
        {"name": "socket_rider_0", "extras": {"charter_socket": True}},
        {"name": "socket_mast_step_0", "extras": {"charter_socket": True}},
    ]
    ship_glb, _b = _make_glb_bytes(ship_nodes, with_skin=False)
    ship_p = tmp_path / "ship.glb"
    ship_p.write_bytes(ship_glb)

    # Default inspect_rigged_glb keeps refusing unskinned GLBs
    with pytest.raises(ExternalRigError) as exc_info:
        inspect_rigged_glb(ship_p)
    assert exc_info.value.clause == "missing_skin"

    rep_ship = inspect_socket_asset_glb(ship_p)
    assert rep_ship["convention"] == "socket_asset"
    assert rep_ship["joint_names"] == []
    assert rep_ship["sitelist_mapping"] == {}
    assert rep_ship["weights"] is None
    assert len(rep_ship["sockets"]) == 6
    assert all(s["has_charter_socket_flag"] is True for s in rep_ship["sockets"])

    wearable_nodes = [
        {"name": "pauldron"},
        {"name": "rigid_socket", "extras": {"charter_socket": True}},
    ]
    wear_glb, _b2 = _make_glb_bytes(wearable_nodes, with_skin=False)
    wear_p = tmp_path / "wearable.glb"
    wear_p.write_bytes(wear_glb)

    rep_wear = inspect_socket_asset_glb(wear_p)
    assert rep_wear["convention"] == "socket_asset"
    assert len(rep_wear["sockets"]) == 1
    assert rep_wear["sockets"][0]["name"] == "rigid_socket"
    assert rep_wear["sockets"][0]["has_charter_socket_flag"] is True
