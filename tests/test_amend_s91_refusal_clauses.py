"""Sprint 91 + v0.11.0 Stage A refusal-clause negative controls & AST verification.

Drives real-entrypoint refusals across garment_sim, glb_clip_scanner, gltf_multiclip_baker,
review_desk, and wan22_local_driver without monkeypatching, and verifies all 29 Stage A
typed refusal clauses (replacing bare `assert`s and `ValueError`s) in `tools/armature_core/`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pygltflib
import pytest

from armature_core import (
    garment_sim,
    glb_clip_scanner,
    gltf_multiclip_baker,
    review_desk,
    wan22_local_driver,
)
from armature_core.errors import ArmatureError

REPO = Path(__file__).resolve().parent.parent
CORE = REPO / "tools" / "armature_core"

S91_STAGE_A_CLAUSE_WORDS: dict[str, tuple[str, str]] = {
    "baker_accessor_unaligned": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_clip_too_few_frames": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_glb_header_invalid": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_ibm_residual_exceeded": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_joint_count_mismatch": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_quaternion_hemisphere_flip": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_quaternion_norm_drift": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "baker_timestamps_not_increasing": ("gltf_multiclip_baker.py", "MulticlipBakerError"),
    "garment_insufficient_coat_vertices": ("garment_sim.py", "GarmentSimError"),
    "garment_invalid_ring_count": ("garment_sim.py", "GarmentSimError"),
    "pmbank_base_block_size": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_deltas_block_size": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_harmonic_block_size": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v2_body_alignment": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v2_header_size": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v2_total_alignment": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v86_extended_alignment": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v86_payload_length": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pmbank_v86_total_length": ("so3_flow_and_inertializer.py", "PmbankCodecError"),
    "pose_compiler_frame_count_mismatch": ("sprint86_pose_compiler.py", "PoseCompilerError"),
    "review_invalid_payload": ("review_desk.py", "ReviewDeskError"),
    "review_non_loopback_host": ("review_desk.py", "ReviewDeskError"),
    "scanner_empty_animation_clip": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "scanner_invalid_animation_index": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "scanner_missing_ibm": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "scanner_missing_skin": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "scanner_no_part_triangles": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "scanner_no_skinned_meshes": ("glb_clip_scanner.py", "GlbClipScannerError"),
    "wan22_invalid_url_scheme": ("wan22_local_driver.py", "Wan22DriverError"),
}


def _minimal_skinned_gltf() -> pygltflib.GLTF2:
    g = pygltflib.GLTF2(
        asset=pygltflib.Asset(version="2.0"),
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=[
            pygltflib.Node(name="hips", rotation=[0.0, 0.0, 0.0, 1.0], children=[1]),
            pygltflib.Node(name="spine", rotation=[0.0, 0.0, 0.0, 1.0]),
        ],
        skins=[pygltflib.Skin(joints=[0, 1], inverseBindMatrices=0)],
    )
    ibms = np.tile(np.eye(4, dtype="<f4"), (2, 1, 1)).tobytes()
    g.buffers = [pygltflib.Buffer(byteLength=len(ibms))]
    g.bufferViews = [pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=len(ibms))]
    g.accessors = [
        pygltflib.Accessor(
            bufferView=0,
            byteOffset=0,
            componentType=pygltflib.FLOAT,
            count=2,
            type=pygltflib.MAT4,
        )
    ]
    g.set_binary_blob(ibms)
    return g


def test_s91_stage_a_clause_table_matches_core_ast() -> None:
    for clause, (mod_file, andon_name) in S91_STAGE_A_CLAUSE_WORDS.items():
        tree = ast.parse((CORE / mod_file).read_text(encoding="utf-8"))
        matched = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                continue
            fn_name = (
                node.exc.func.id
                if isinstance(node.exc.func, ast.Name)
                else node.exc.func.attr
                if isinstance(node.exc.func, ast.Attribute)
                else ""
            )
            if fn_name != andon_name:
                continue
            src_seg = ast.unparse(node.exc)
            if f"'{clause}'" in src_seg or f'"{clause}"' in src_seg:
                matched = True
                break
        assert matched, f"{clause!r} not raised via {andon_name} in {mod_file}"


def test_baker_refusal_clauses_fire_on_invalid_clips(tmp_path: Path) -> None:
    g = _minimal_skinned_gltf()
    out = tmp_path / "out.glb"

    with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc1:
        gltf_multiclip_baker.bake_multiclip_glb(
            g, out, [0, 1], {"one_frame": {"R_local": np.tile([0, 0, 0, 1], (1, 2, 1))}}
        )
    assert isinstance(exc1.value, ArmatureError)
    assert exc1.value.evidence["clause"] == "baker_clip_too_few_frames"

    with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc2:
        gltf_multiclip_baker.bake_multiclip_glb(
            g, out, [0, 1], {"bad_j": {"R_local": np.tile([0, 0, 0, 1], (3, 1, 1))}}
        )
    assert exc2.value.evidence["clause"] == "baker_joint_count_mismatch"

    with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc3:
        gltf_multiclip_baker.bake_multiclip_glb(
            g,
            out,
            [0, 1],
            {"neg_fps": {"fps": -60.0, "R_local": np.tile([0, 0, 0, 1], (3, 2, 1))}},
        )
    assert exc3.value.evidence["clause"] == "baker_timestamps_not_increasing"

    bad_q = np.zeros((3, 2, 4), dtype=np.float64)  # zero norm -> drift 1.0 >= 2e-6
    with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc4:
        gltf_multiclip_baker.bake_multiclip_glb(
            g, out, [0, 1], {"zero_quat": {"R_local": bad_q}}
        )
    assert exc4.value.evidence["clause"] == "baker_quaternion_norm_drift"


def test_review_desk_and_wan22_security_refusal_clauses(tmp_path: Path) -> None:
    with pytest.raises(wan22_local_driver.Wan22DriverError) as exc_url:
        wan22_local_driver.http_json("file:///etc/passwd", "GET", "/system_stats")
    assert exc_url.value.evidence["clause"] == "wan22_invalid_url_scheme"

    cat = tmp_path / "catalog.json"
    cat.write_text('{"clips": [{"id": "c1", "file": "a.mp4"}]}', encoding="utf-8")
    (tmp_path / "a.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")

    with pytest.raises(review_desk.ReviewDeskError) as exc_host:
        review_desk.start_review_desk(tmp_path, host="0.0.0.0", port=0)
    assert exc_host.value.evidence["clause"] == "review_non_loopback_host"

    with pytest.raises(review_desk.ReviewDeskError) as exc_pay:
        review_desk.save_review(tmp_path, "c1", {"verdict": "PASS", "rating": "not_an_int"})
    assert exc_pay.value.evidence["clause"] == "review_invalid_payload"


def test_scanner_and_garment_refusal_clauses(tmp_path: Path) -> None:
    g_noskin = pygltflib.GLTF2(asset=pygltflib.Asset(version="2.0"))
    p_noskin = tmp_path / "noskin.glb"
    g_noskin.save_binary(str(p_noskin))
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_sk:
        glb_clip_scanner.prepare_glb_scanner_context(p_noskin)
    assert exc_sk.value.evidence["clause"] == "scanner_missing_skin"

    g_noibm = _minimal_skinned_gltf()
    g_noibm.skins[0].inverseBindMatrices = None
    p_noibm = tmp_path / "noibm.glb"
    g_noibm.save_binary(str(p_noibm))
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_ibm:
        glb_clip_scanner.prepare_glb_scanner_context(p_noibm)
    assert exc_ibm.value.evidence["clause"] == "scanner_missing_ibm"

    g_nomesh = _minimal_skinned_gltf()
    p_nomesh = tmp_path / "nomesh.glb"
    g_nomesh.save_binary(str(p_nomesh))
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_nm:
        glb_clip_scanner.prepare_glb_scanner_context(p_nomesh)
    assert exc_nm.value.evidence["clause"] == "scanner_no_skinned_meshes"

    with pytest.raises(garment_sim.GarmentSimError) as exc_ring:
        garment_sim.compile_radial_coat_grid(g_nomesh, {}, {}, n_rings=1)
    assert exc_ring.value.evidence["clause"] == "garment_invalid_ring_count"
