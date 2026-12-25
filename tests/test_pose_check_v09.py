"""Tests for tools/armature_core/pose_check.py (Sprint 80 / v0.9.0)."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

from armature_core import pose_check


def _write_glb(path: Path, js_doc: dict[str, object], bin_bytes: bytes) -> None:
    js_raw = json.dumps(js_doc, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    js_pad = (4 - (len(js_raw) % 4)) % 4
    js_chunk = js_raw + (b" " * js_pad)
    bin_pad = (4 - (len(bin_bytes) % 4)) % 4
    bin_chunk = bin_bytes + (b"\x00" * bin_pad)
    total = 12 + 8 + len(js_chunk) + 8 + len(bin_chunk)
    blob = (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(js_chunk), 0x4E4F534A)
        + js_chunk
        + struct.pack("<II", len(bin_chunk), 0x004E4942)
        + bin_chunk
    )
    path.write_bytes(blob)


def _build_biped_test_glb(out_path: Path, stretch_arm: bool = False) -> None:
    """Minimal skinned biped with hips, spine, chest, head, upper_arm_l/r, thigh_l/r."""
    # Single quad along the left arm spanning joint 0 (hips) and joint 4 (upper_arm_l).
    positions = np.array(
        [
            [0.5, 1.0, 0.0],
            [0.8, 1.0, 0.0],
            [0.8, 1.2, 0.0],
            [0.5, 1.2, 0.0],
        ],
        dtype="<f4",
    )
    indices = np.array([0, 1, 2, 0, 2, 3], dtype="<u2")
    joints = np.array(
        [
            [0, 0, 0, 0],
            [4, 0, 0, 0],
            [4, 0, 0, 0],
            [0, 0, 0, 0],
        ],
        dtype="<u1",
    )
    if stretch_arm:
        # Vertices 1 and 2 follow upper_arm_l fully while 0 and 3 stay on hips -> stretches under 45 deg raise.
        weights = np.array(
            [
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
            ],
            dtype="<f4",
        )
        # Swap slots to lock verts 1,2 to upper_arm_l (joint index 4).
        joints = np.array([[0, 0, 0, 0], [4, 0, 0, 0], [4, 0, 0, 0], [0, 0, 0, 0]], dtype="<u1")
    else:
        # Rigidly attached to upper_arm_l (zero edge stretch under rotation).
        joints = np.array([[4, 0, 0, 0], [4, 0, 0, 0], [4, 0, 0, 0], [4, 0, 0, 0]], dtype="<u1")
        weights = np.array(
            [
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0, 0.0],
            ],
            dtype="<f4",
        )

    ibms = np.tile(np.eye(4, dtype="<f4"), (6, 1, 1)).reshape((6, 16))
    bin_buf = bytearray()
    views = []

    def add_view(data: bytes) -> int:
        pad = (4 - (len(bin_buf) % 4)) % 4
        if pad:
            bin_buf.extend(b"\x00" * pad)
        off = len(bin_buf)
        bin_buf.extend(data)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data)})
        return len(views) - 1

    bv_pos = add_view(positions.tobytes())
    bv_j = add_view(joints.tobytes())
    bv_w = add_view(weights.tobytes())
    bv_idx = add_view(indices.tobytes())
    bv_ibm = add_view(ibms.tobytes())

    js_doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_buf)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": bv_pos, "componentType": 5126, "count": 4, "type": "VEC3"},
            {"bufferView": bv_j, "componentType": 5121, "count": 4, "type": "VEC4"},
            {"bufferView": bv_w, "componentType": 5126, "count": 4, "type": "VEC4"},
            {"bufferView": bv_idx, "componentType": 5123, "count": 6, "type": "SCALAR"},
            {"bufferView": bv_ibm, "componentType": 5126, "count": 6, "type": "MAT4"},
        ],
        "materials": [{"name": "steel", "pbrMetallicRoughness": {"metallicFactor": 0.9}}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2},
                        "indices": 3,
                        "material": 0,
                    }
                ]
            }
        ],
        "skins": [{"joints": [0, 1, 2, 3, 4, 5], "inverseBindMatrices": 4}],
        "nodes": [
            {"name": "mixamorig:Hips", "children": [1, 5]},
            {"name": "mixamorig:Spine", "children": [2]},
            {"name": "mixamorig:Spine2", "children": [3, 4]},
            {"name": "mixamorig:Head"},
            {"name": "mixamorig:LeftArm"},
            {"name": "mixamorig:LeftUpLeg"},
            {"mesh": 0, "skin": 0},
        ],
        "scenes": [{"nodes": [0, 6]}],
        "scene": 0,
    }
    _write_glb(out_path, js_doc, bytes(bin_buf))


def test_rigid_arm_zero_stretch_all_poses(tmp_path: Path) -> None:
    glb = tmp_path / "rigid.glb"
    _build_biped_test_glb(glb, stretch_arm=False)
    rep = pose_check.evaluate_glb_poses(glb, pose_name="all", rigid_metal_threshold=0.55)
    if sorted(rep["poses"].keys()) != ["arm_raise_25", "arm_raise_45", "idle_breathe", "stride_run"]:
        raise ValueError("missing stress poses")
    for pname, metrics in rep["poses"].items():
        if metrics["nan_count"] != 0:
            raise ValueError(f"nan_count != 0 in {pname}")
        if metrics["severe_stretch_tri_frac"] != 0.0:
            raise ValueError(f"expected zero severe stretch in {pname}, got {metrics}")
        if metrics["rigid_group_max_strain"] > 1e-4:
            raise ValueError(f"expected rigid rotation strain near 0 in {pname}, got {metrics}")


def test_gate_exits_nonzero_on_severe_stretch(tmp_path: Path) -> None:
    glb = tmp_path / "stretch.glb"
    _build_biped_test_glb(glb, stretch_arm=True)
    # Run CLI via module invocation.
    env_path = str(REPO_ROOT / "tools")
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "armature_core.pose_check",
            "--glb",
            str(glb),
            "--pose",
            "arm_raise_45",
            "--gate-max-severe-frac",
            "0.05",
        ],
        check=False,
        env={"PYTHONPATH": env_path, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode == 0:
        raise ValueError("expected non-zero exit when severe stretch exceeds gate")
    if "ANDON:" not in proc.stderr:
        raise ValueError(f"expected ANDON in stderr, got: {proc.stderr}")


def test_cli_json_out(tmp_path: Path) -> None:
    glb = tmp_path / "rigid.glb"
    out_json = tmp_path / "report.json"
    _build_biped_test_glb(glb, stretch_arm=False)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "armature_core.pose_check",
            "--glb",
            str(glb),
            "--pose",
            "idle_breathe",
            "--json-out",
            str(out_json),
        ],
        env={"PYTHONPATH": str(REPO_ROOT / "tools"), "PATH": "/usr/bin:/bin"},
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise ValueError("expected exit 0")
    data = json.loads(out_json.read_text(encoding="utf-8"))
    if "idle_breathe" not in data["poses"]:
        raise ValueError("missing idle_breathe metrics")
    if "upper_arm_l" not in data["matched_joints"]:
        raise ValueError("Mixamo LeftArm alias was not matched")
    if "upper_arm_r" not in data["unmatched_joints"]:
        raise ValueError("expected unmatched upper_arm_r to be reported")
