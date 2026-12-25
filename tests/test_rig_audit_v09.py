"""Hermetic tests for armature_core.rig_audit (Sprint 76)."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from armature_core import rig_audit  # noqa: E402
from armature_core.external_rig import CHUNK_BIN, CHUNK_JSON, GLB_MAGIC  # noqa: E402

BANNED_WORDS = ("verified", "shipped", "works", "decisive", "validated", "proven")

CORE_BIPED_JOINTS = [
    "hips",
    "spine",
    "chest",
    "neck",
    "head",
    "shoulder.L",
    "elbow.L",
    "wrist.L",
    "shoulder.R",
    "elbow.R",
    "wrist.R",
    "hip.L",
    "knee.L",
    "ankle.L",
    "hip.R",
    "knee.R",
    "ankle.R",
]

PHALANGES_30 = [
    f"{finger}_{seg}_{side}"
    for side in ("l", "r")
    for finger in ("thumb", "index", "middle", "ring", "pinky")
    for seg in (1, 2, 3)
]


def _pad4(raw: bytes, fill: bytes) -> bytes:
    rem = (4 - (len(raw) % 4)) % 4
    return raw + (fill * rem) if rem else raw


def _write_char_glb(
    out_path: Path,
    joint_names: list[str],
    *,
    weights: np.ndarray | None = None,
    extra_nodes: list[str] | None = None,
    morph_count: int = 0,
    unskinned: bool = False,
) -> None:
    pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    joints = np.array([[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], dtype=np.uint16)
    if weights is None:
        weights = np.array(
            [[1.0, 0.0, 0.0, 0.0], [0.5, 0.5, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],
            dtype=np.float32,
        )

    bvs: list[dict[str, int]] = []
    chunks: list[bytes] = []
    off = 0

    def add_bv(data: bytes) -> int:
        nonlocal off
        idx = len(bvs)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(data)})
        p = _pad4(data, b"\x00")
        chunks.append(p)
        off += len(p)
        return idx

    bv_pos = add_bv(pos.tobytes())
    bv_j = add_bv(joints.tobytes())
    bv_w = add_bv(weights.tobytes())

    accessors = [
        {"bufferView": bv_pos, "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": bv_j, "componentType": 5123, "count": 3, "type": "VEC4"},
        {"bufferView": bv_w, "componentType": 5126, "count": 3, "type": "VEC4"},
    ]
    attrs = {"POSITION": 0}
    nodes: list[dict] = [{"name": "mesh_root", "mesh": 0}]
    skins: list[dict] = []
    if not unskinned:
        attrs["JOINTS_0"] = 1
        attrs["WEIGHTS_0"] = 2
        j_indices: list[int] = []
        for name in joint_names:
            j_indices.append(len(nodes))
            nodes.append({"name": name})
        nodes[0]["skin"] = 0
        skins.append({"joints": j_indices})

    for name in extra_nodes or []:
        nodes.append({"name": name})

    prim: dict = {"attributes": attrs}
    if morph_count > 0:
        prim["targets"] = [{"POSITION": 0} for _ in range(morph_count)]

    gltf: dict = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": off}],
        "bufferViews": bvs,
        "accessors": accessors,
        "meshes": [{"name": "char_mesh", "primitives": [prim]}],
        "nodes": nodes,
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if skins:
        gltf["skins"] = skins

    bin_blob = b"".join(chunks)
    json_blob = _pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total = 12 + 8 + len(json_blob) + 8 + len(bin_blob)
    raw = (
        struct.pack("<III", GLB_MAGIC, 2, total)
        + struct.pack("<II", len(json_blob), CHUNK_JSON)
        + json_blob
        + struct.pack("<II", len(bin_blob), CHUNK_BIN)
        + bin_blob
    )
    out_path.write_bytes(raw)


def test_source_ascii_hygiene_and_banned_words() -> None:
    src = TOOLS_DIR / "armature_core" / "rig_audit.py"
    text = src.read_text(encoding="utf-8")
    assert all(ord(ch) < 128 for ch in text)
    assert "\r" not in text
    lowered = text.lower()
    for term in BANNED_WORDS:
        assert term not in lowered, f"banned term found: {term}"
    assert "import bpy" not in lowered


def test_tier_classification_all_four_tiers(tmp_path: Path) -> None:
    # 1. cutscene_ready
    cutscene_glb = tmp_path / "cutscene.glb"
    _write_char_glb(
        cutscene_glb,
        CORE_BIPED_JOINTS + PHALANGES_30,
        extra_nodes=["jaw", "socket_eye_l", "socket_eye_r"],
        morph_count=8,
    )
    rep_cut = rig_audit.audit_character_rig(cutscene_glb)
    assert rep_cut["tier"] == "cutscene_ready"
    assert rep_cut["phalange_count"] == 30
    assert rep_cut["morph_count"] == 8
    assert rep_cut["face_rig_summary"]["has_jaw"] is True
    assert rep_cut["face_rig_summary"]["has_eye_sockets"] is True
    assert rep_cut["lr_paired_joints"] == 21
    assert rep_cut["unmatched_side_joints"] == []
    assert rep_cut["bin_sha256"] and len(rep_cut["bin_sha256"]) == 64

    # 2. gameplay_hero (has >=10 phalanges, missing jaw/morphs)
    hero_glb = tmp_path / "hero.glb"
    _write_char_glb(hero_glb, CORE_BIPED_JOINTS + PHALANGES_30[:12])
    rep_hero = rig_audit.audit_character_rig(hero_glb)
    assert rep_hero["tier"] == "gameplay_hero"
    assert "missing_jaw_node" in rep_hero["actionable_gaps"]
    assert "missing_eye_sockets" in rep_hero["actionable_gaps"]

    # 3. npc_locomotion (live core biped, no fingers)
    npc_glb = tmp_path / "npc.glb"
    _write_char_glb(npc_glb, CORE_BIPED_JOINTS)
    rep_npc = rig_audit.audit_character_rig(npc_glb)
    assert rep_npc["tier"] == "npc_locomotion"
    assert rep_npc["weight_liveness"]["is_live"] is True

    # 4. static_unrigged (unskinned and dead zero-weight)
    static_glb = tmp_path / "static.glb"
    _write_char_glb(static_glb, [], unskinned=True)
    rep_static = rig_audit.audit_character_rig(static_glb)
    assert rep_static["tier"] == "static_unrigged"
    assert "missing_skin_or_joints" in rep_static["actionable_gaps"]

    dead_glb = tmp_path / "dead.glb"
    _write_char_glb(dead_glb, CORE_BIPED_JOINTS, weights=np.zeros((3, 4), dtype=np.float32))
    rep_dead = rig_audit.audit_character_rig(dead_glb)
    assert rep_dead["tier"] == "static_unrigged"
    assert "dead_zero_weight_binding" in rep_dead["actionable_gaps"]


def test_unmatched_side_and_max_influences_gap(tmp_path: Path) -> None:
    glb = tmp_path / "asym.glb"
    w = np.array(
        [[0.25, 0.25, 0.25, 0.25], [1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],
        dtype=np.float32,
    )
    _write_char_glb(glb, CORE_BIPED_JOINTS + ["extra_arm_l"], weights=w)
    rep = rig_audit.audit_character_rig(glb, max_influences=2)
    assert rep["max_vertex_influences"] == 4
    assert "extra_arm_l" in rep["unmatched_side_joints"]
    assert "exceeds_max_vertex_influences" in rep["actionable_gaps"]


def test_compare_rigs_and_cli(tmp_path: Path) -> None:
    g_npc = tmp_path / "npc.glb"
    g_cut = tmp_path / "cutscene.glb"
    _write_char_glb(g_npc, CORE_BIPED_JOINTS)
    _write_char_glb(
        g_cut,
        CORE_BIPED_JOINTS + PHALANGES_30,
        extra_nodes=["jaw", "socket_eye_l", "socket_eye_r"],
        morph_count=6,
    )
    report_file = tmp_path / "matrix.json"
    env_py = str(TOOLS_DIR)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "armature_core.rig_audit",
            "--glb",
            str(g_npc),
            "--glb",
            str(g_cut),
            "--json-out",
            str(report_file),
        ],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": env_py},
        check=False,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(report_file.read_text(encoding="utf-8"))
    assert data["count"] == 2
    assert data["leader_tier"] == "cutscene_ready"
    assert data["rigs"][0]["rank"] == 1
    assert data["rigs"][1]["rank"] == 2
    assert "UniRig" in data["reference_backends"]


def test_invalid_max_influences_refuses_cleanly(tmp_path: Path) -> None:
    glb = tmp_path / "ok.glb"
    _write_char_glb(glb, CORE_BIPED_JOINTS)
    with pytest.raises(rig_audit.RigAuditError) as exc:
        rig_audit.audit_character_rig(glb, max_influences=0)
    assert exc.value.clause == "invalid_max_influences"


def test_compare_rigs_empty_paths_refuses_cleanly() -> None:
    with pytest.raises(rig_audit.RigAuditError) as exc:
        rig_audit.compare_rigs([])
    assert exc.value.clause == "empty_paths"
    assert exc.value.evidence["clause"] == "empty_paths"
