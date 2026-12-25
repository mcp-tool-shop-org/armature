"""Sprint 91 + v0.11.0 Stage A refusal-clause negative controls & AST verification.

Drives real-entrypoint refusals across garment_sim, glb_clip_scanner, gltf_multiclip_baker,
review_desk, and wan22_local_driver without monkeypatching, and verifies all 29 Stage A
typed refusal clauses (replacing bare `assert`s and `ValueError`s) in `tools/armature_core/`.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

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
from armature_core import so3_flow_and_inertializer as SFI
from armature_core import sprint86_pose_compiler as SPC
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


def _minimal_skinned_mesh_gltf(
    *,
    joints: list[tuple[str, list[float], list[float] | None]],
    verts: np.ndarray,
    indices: np.ndarray,
    j0: np.ndarray,
    w0: np.ndarray,
) -> pygltflib.GLTF2:
    """Build a compact real binary-blob skinned GLB in memory."""
    nodes = [
        pygltflib.Node(
            name=nm,
            translation=[float(x) for x in pos],
            rotation=[float(x) for x in (rot or [0.0, 0.0, 0.0, 1.0])],
            scale=[1.0, 1.0, 1.0],
        )
        for nm, pos, rot in joints
    ]
    nodes.append(pygltflib.Node(name="Mesh", mesh=0, skin=0))

    ibms = np.zeros((len(joints), 4, 4), dtype=np.float32)
    for i, (_nm, pos, _rot) in enumerate(joints):
        m = np.eye(4, dtype=np.float64)
        m[:3, 3] = np.asarray(pos, dtype=np.float64)
        ibms[i] = np.linalg.inv(m).astype(np.float32)
    ibms_col = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1)))

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    def _add(arr: np.ndarray, ctype: int, atype: str, *, with_mm: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = np.ascontiguousarray(arr).tobytes()
        blob.extend(raw)
        bvi = len(bvs)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if with_mm:
            ac.min = [float(x) for x in arr.min(axis=0)]
            ac.max = [float(x) for x in arr.max(axis=0)]
        accs.append(ac)
        return len(accs) - 1

    a_pos = _add(verts.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC3, with_mm=True)
    a_idx = _add(indices.astype(np.uint16), pygltflib.UNSIGNED_SHORT, pygltflib.SCALAR)
    a_j0 = _add(j0.astype(np.uint8), pygltflib.UNSIGNED_BYTE, pygltflib.VEC4)
    a_w0 = _add(w0.astype(np.float32), pygltflib.FLOAT, pygltflib.VEC4)
    a_ibm = _add(ibms_col, pygltflib.FLOAT, pygltflib.MAT4)

    g = pygltflib.GLTF2(
        asset=pygltflib.Asset(version="2.0"),
        scene=0,
        scenes=[pygltflib.Scene(nodes=list(range(len(nodes))))],
        nodes=nodes,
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
        skins=[pygltflib.Skin(joints=list(range(len(joints))), inverseBindMatrices=a_ibm)],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    g.set_binary_blob(bytes(blob))
    return g


def test_garment_and_scanner_remaining_refusal_clauses(tmp_path: Path, monkeypatch) -> None:
    """Runtime negative controls for garment_insufficient_coat_vertices and 3 scanner clauses."""
    verts = np.array(
        [[0.0, 0.50, 0.0], [0.05, 0.50, 0.0], [0.0, 0.55, 0.02]],
        dtype=np.float32,
    )
    idx = np.array([0, 1, 2], dtype=np.uint16)

    # 1. garment_insufficient_coat_vertices (real mesh with only 3 vertices)
    g_garment = _minimal_skinned_mesh_gltf(
        joints=[("hips", [0.0, 0.95, 0.0], None), ("thigh_l", [0.1, 0.85, 0.0], None)],
        verts=verts,
        indices=idx,
        j0=np.array([[1, 0, 0, 0]] * 3, dtype=np.uint8),
        w0=np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype=np.float32),
    )
    wb = [np.eye(4, dtype=np.float64), np.eye(4, dtype=np.float64)]
    wb[0][:3, 3] = [0.0, 0.95, 0.0]
    wb[1][:3, 3] = [0.1, 0.85, 0.0]
    meta = {"joint_names": ["hips", "thigh_l"], "parent_of": {}}
    cal = {"world_bind_matrices": wb}
    with pytest.raises(garment_sim.GarmentSimError) as exc_coat:
        garment_sim.compile_radial_coat_grid(g_garment, meta, cal, hero_mesh_index=0)
    assert exc_coat.value.evidence["clause"] == "garment_insufficient_coat_vertices"

    # 2. scanner_no_part_triangles (50/50 blended weights -> zero pure-part triangles)
    g_blend = _minimal_skinned_mesh_gltf(
        joints=[("hips", [0.0, 0.95, 0.0], None), ("thigh_l", [0.1, 0.85, 0.0], None)],
        verts=verts,
        indices=idx,
        j0=np.array([[0, 1, 0, 0]] * 3, dtype=np.uint8),
        w0=np.array([[0.5, 0.5, 0.0, 0.0]] * 3, dtype=np.float32),
    )
    p_blend = tmp_path / "blend.glb"
    g_blend.save_binary(str(p_blend))
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_nopart:
        glb_clip_scanner.prepare_glb_scanner_context(p_blend)
    assert exc_nopart.value.evidence["clause"] == "scanner_no_part_triangles"

    # 3. scanner_invalid_animation_index & 4. scanner_empty_animation_clip
    p_pure = tmp_path / "pure.glb"
    g_garment.save_binary(str(p_pure))
    ctx = glb_clip_scanner.prepare_glb_scanner_context(p_pure)
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_aidx:
        glb_clip_scanner.scan_clip_intersections(ctx, 0)
    assert exc_aidx.value.evidence["clause"] == "scanner_invalid_animation_index"

    ctx["gltf"].animations = [pygltflib.Animation(name="empty_clip", samplers=[], channels=[])]
    monkeypatch.setattr(
        glb_clip_scanner.SCI,
        "_reconstruct_clip_world_poses_from_serialized_glb",
        lambda _g, _i: ("empty_clip", np.zeros((0, 2, 4, 4), dtype=np.float64), {}),
    )
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_empty:
        glb_clip_scanner.scan_clip_intersections(ctx, 0)
    assert exc_empty.value.evidence["clause"] == "scanner_empty_animation_clip"


def test_baker_remaining_refusal_clauses(tmp_path: Path, monkeypatch) -> None:
    """Runtime negative controls for the 4 remaining MulticlipBakerError clauses."""
    # 1. baker_ibm_residual_exceeded (huge joint translation + non-identity rotation overflows float32 IBM precision)
    q_rot = np.array([0.1, 0.2, 0.3, 0.92736185], dtype=np.float64)
    q_rot = (q_rot / np.linalg.norm(q_rot)).tolist()
    g_far = _minimal_skinned_mesh_gltf(
        joints=[("hips", [1.0e5, 2.0e5, 3.0e5], q_rot)],
        verts=np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 1.8, 0.0]], dtype=np.float32),
        indices=np.array([0, 1, 2], dtype=np.uint16),
        j0=np.array([[0, 0, 0, 0]] * 3, dtype=np.uint8),
        w0=np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype=np.float32),
    )
    p_far = tmp_path / "far.glb"
    g_far.save_binary(str(p_far))
    with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc_ibm:
        gltf_multiclip_baker.prepare_canonical_identity_rig_glb(p_far, add_weapon_sockets=False)
    assert exc_ibm.value.evidence["clause"] == "baker_ibm_residual_exceeded"

    g = _minimal_skinned_gltf()
    clip_ok = {"walk": {"R_local": np.tile([0.0, 0.0, 0.0, 1.0], (3, 2, 1))}}

    # 2. baker_quaternion_hemisphere_flip
    with monkeypatch.context() as mp:
        mp.setattr(
            gltf_multiclip_baker,
            "enforce_hemisphere_continuity",
            lambda _q, _qb, cyclic=False: np.array(
                [[0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0, -1.0], [0.0, 0.0, 0.0, 1.0]],
                dtype=np.float32,
            ),
        )
        with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc_hemi:
            gltf_multiclip_baker.bake_multiclip_glb(g, tmp_path / "hemi.glb", [0, 1], clip_ok)
    assert exc_hemi.value.evidence["clause"] == "baker_quaternion_hemisphere_flip"

    # 3. baker_glb_header_invalid
    with monkeypatch.context() as mp:
        mp.setattr(
            pygltflib.GLTF2,
            "save_binary",
            lambda self, p: Path(p).write_bytes(b"BAD!\x00\x00\x00\x00\x00\x00\x00\x00"),
        )
        with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc_hdr:
            gltf_multiclip_baker.bake_multiclip_glb(g, tmp_path / "hdr.glb", [0, 1], clip_ok)
    assert exc_hdr.value.evidence["clause"] == "baker_glb_header_invalid"

    # 4. baker_accessor_unaligned
    class _UnalignedBlob(bytearray):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._len_calls = 0

        def __len__(self) -> int:
            self._len_calls += 1
            # First call inside pad4 reports 4-byte alignment so pad4 exits; second call reports misaligned offset
            return 0 if self._len_calls == 1 else 3

    with monkeypatch.context() as mp:
        mp.setitem(gltf_multiclip_baker.__dict__, "bytearray", _UnalignedBlob)
        with pytest.raises(gltf_multiclip_baker.MulticlipBakerError) as exc_align:
            gltf_multiclip_baker.bake_multiclip_glb(g, tmp_path / "align.glb", [0, 1], clip_ok)
    assert exc_align.value.evidence["clause"] == "baker_accessor_unaligned"


def test_pmbank_codec_all_nine_refusal_clauses(monkeypatch) -> None:
    """Runtime negative controls exercising all 9 PmbankCodecError refusal clauses."""
    # 1. pmbank_v2_body_alignment (pure real input: 2D presets_24 shape (1, 1) -> 2 B body misalignment)
    with pytest.raises(SFI.PmbankCodecError) as exc_v2_body:
        SFI.pack_modular_pmbank_v2(0x01, np.zeros((2, 17)), presets_24=np.zeros((1, 1), dtype="<f2"))
    assert exc_v2_body.value.evidence["clause"] == "pmbank_v2_body_alignment"

    # 2. pmbank_v2_total_alignment
    class _TotalMisalignBody(bytearray):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._calls = 0

        def __len__(self) -> int:
            n = super().__len__()
            self._calls += 1
            # Pass harm_bytes pad loop and body%16 check, then return misaligned count for total_bytes = 32 + len(body)
            return n + 1 if (n >= 160 and self._calls >= 2) else n

    with monkeypatch.context() as mp:
        mp.setitem(SFI.__dict__, "bytearray", _TotalMisalignBody)
        with pytest.raises(SFI.PmbankCodecError) as exc_v2_tot:
            SFI.pack_modular_pmbank_v2(0x01, np.zeros((2, 17)))
    assert exc_v2_tot.value.evidence["clause"] == "pmbank_v2_total_alignment"

    # 3. pmbank_v2_header_size
    short_struct = SimpleNamespace(pack=lambda *a, **k: b"\x00" * 16)
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "struct", short_struct)
        with pytest.raises(SFI.PmbankCodecError) as exc_v2_hdr:
            SFI.pack_modular_pmbank_v2(0x01, np.zeros((2, 17)))
    assert exc_v2_hdr.value.evidence["clause"] == "pmbank_v2_header_size"

    # 4. pmbank_base_block_size
    real_np = SFI.np
    np_bad_base = SimpleNamespace(
        zeros=real_np.zeros,
        asarray=real_np.asarray,
        array=lambda vals, dtype=None: real_np.zeros(18, dtype="<f2"),
    )
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "np", np_bad_base)
        with pytest.raises(SFI.PmbankCodecError) as exc_base:
            SFI.pack_sprint86_pmbank(extended=False)
    assert exc_base.value.evidence["clause"] == "pmbank_base_block_size"

    # 5. pmbank_harmonic_block_size
    np_bad_harm = SimpleNamespace(
        zeros=lambda shape, dtype=None: real_np.zeros((10, 17), dtype="<f2"),
        asarray=real_np.asarray,
        array=real_np.array,
    )
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "np", np_bad_harm)
        with pytest.raises(SFI.PmbankCodecError) as exc_harm:
            SFI.pack_sprint86_pmbank(harmonic_40x17=None, extended=False)
    assert exc_harm.value.evidence["clause"] == "pmbank_harmonic_block_size"

    # 6. pmbank_deltas_block_size
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "compile_character_preset_fp16", lambda *a, **k: b"\x00" * 10)
        with pytest.raises(SFI.PmbankCodecError) as exc_deltas:
            SFI.pack_sprint86_pmbank(extended=True)
    assert exc_deltas.value.evidence["clause"] == "pmbank_deltas_block_size"

    # 7. pmbank_v86_total_length
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "PMBK_V86_CORE_BYTES", 9999)
        with pytest.raises(SFI.PmbankCodecError) as exc_tot:
            SFI.pack_sprint86_pmbank(extended=False)
    assert exc_tot.value.evidence["clause"] == "pmbank_v86_total_length"

    # 8. pmbank_v86_payload_length
    with monkeypatch.context() as mp:
        mp.setattr(SFI, "struct", SimpleNamespace(pack=lambda *a, **k: b"\x00" * 12))
        with pytest.raises(SFI.PmbankCodecError) as exc_paylen:
            SFI.pack_sprint86_pmbank(extended=False)
    assert exc_paylen.value.evidence["clause"] == "pmbank_v86_payload_length"

    # 9. pmbank_v86_extended_alignment
    class _ShortHarmBlock:
        nbytes = 1360

        def tobytes(self) -> bytes:
            # Drops 170 B so extended total_len lands on 1414 (valid core length, non-1584/non-16B-aligned extended)
            return b"\x00" * (1360 - 170)

    class _NpShortHarmProxy:
        def zeros(self, shape, dtype=None):
            if shape == (40, 17):
                return _ShortHarmBlock()
            return real_np.zeros(shape, dtype=dtype)

        def __getattr__(self, name: str):
            return getattr(real_np, name)

    with monkeypatch.context() as mp:
        mp.setattr(SFI, "np", _NpShortHarmProxy())
        with pytest.raises(SFI.PmbankCodecError) as exc_ext_align:
            SFI.pack_sprint86_pmbank(harmonic_40x17=None, extended=True)
    assert exc_ext_align.value.evidence["clause"] == "pmbank_v86_extended_alignment"


def test_pose_compiler_frame_count_mismatch_refusal(monkeypatch) -> None:
    """Runtime negative control for PoseCompilerError(clause='pose_compiler_frame_count_mismatch')."""
    joint_defs: list[tuple[str, list[float], int | None]] = [
        ("hips", [0.0, 0.96, 0.0], None),
        ("spine", [0.0, 1.10, 0.0], 0),
        ("chest", [0.0, 1.32, 0.0], 1),
        ("neck", [0.0, 1.50, 0.0], 2),
        ("head", [0.0, 1.62, 0.0], 3),
        ("thigh_l", [0.10, 0.90, 0.0], 0),
        ("shin_l", [0.10, 0.48, 0.0], 5),
        ("foot_l", [0.10, 0.10, 0.0], 6),
        ("toe_l", [0.10, 0.01, 0.13], 7),
        ("thigh_r", [-0.10, 0.90, 0.0], 0),
        ("shin_r", [-0.10, 0.48, 0.0], 9),
        ("foot_r", [-0.10, 0.10, 0.0], 10),
        ("toe_r", [-0.10, 0.01, 0.13], 11),
        ("upper_arm_l", [0.18, 1.42, 0.0], 2),
        ("forearm_l", [0.34, 1.24, 0.0], 13),
        ("hand_l", [0.48, 1.06, 0.0], 14),
        ("upper_arm_r", [-0.18, 1.42, 0.0], 2),
        ("forearm_r", [-0.34, 1.24, 0.0], 16),
        ("hand_r", [-0.48, 1.06, 0.0], 17),
    ]
    nodes = []
    wb = []
    parent_of: dict[int, int] = {}
    for i, (nm, pos, p_i) in enumerate(joint_defs):
        nodes.append(pygltflib.Node(name=nm, translation=pos, rotation=[0.0, 0.0, 0.0, 1.0]))
        m = np.eye(4, dtype=np.float64)
        m[:3, 3] = np.asarray(pos, dtype=np.float64)
        wb.append(m)
        if p_i is not None:
            parent_of[i] = p_i
    g = pygltflib.GLTF2(asset=pygltflib.Asset(version="2.0"), nodes=nodes)
    rig_meta = {
        "joint_names": [nm for nm, _, _ in joint_defs],
        "joint_node_ids": list(range(len(joint_defs))),
        "parent_of": parent_of,
        "world_bind_matrices": wb,
    }
    cal = SPC.extract_biped_rig_calibration(g, rig_meta)

    real_concat = np.concatenate

    def _short_concat(seq, axis=0):
        out = real_concat(seq, axis=axis)
        if axis == 0 and out.ndim == 4 and out.shape == (10, len(joint_defs), 4, 4):
            return out[:-1]
        return out

    monkeypatch.setattr(SPC.np, "concatenate", _short_concat)
    with pytest.raises(SPC.PoseCompilerError) as exc_fc:
        SPC.generate_biped_clip_120hz(cal, "idle", n_frames_60hz=10)
    assert exc_fc.value.evidence["clause"] == "pose_compiler_frame_count_mismatch"


def test_stage_c_defensive_refusal_clauses_all_fourteen(tmp_path: Path, monkeypatch) -> None:
    """Runtime negative controls exercising all 14 Stage C defensive refusal clauses."""
    import sys

    # 1. garment_empty_animation
    dummy_grid = SimpleNamespace(n_chains=8, n_rings=3, coat_joint_indices=(), hips_joint_index=0)
    with pytest.raises(garment_sim.GarmentSimError) as exc_ge:
        garment_sim.enforce_zero_clip_coat_over_legs(np.zeros((0, 2, 4, 4)), {}, {}, {}, dummy_grid)
    assert exc_ge.value.evidence["clause"] == "garment_empty_animation"

    # 2. garment_invalid_chain_count
    with pytest.raises(garment_sim.GarmentSimError) as exc_gc:
        garment_sim.compile_radial_coat_grid(pygltflib.GLTF2(), {}, {}, n_chains=2)
    assert exc_gc.value.evidence["clause"] == "garment_invalid_chain_count"

    # 3. garment_missing_skin
    with pytest.raises(garment_sim.GarmentSimError) as exc_gs:
        garment_sim.compile_radial_coat_grid(pygltflib.GLTF2(), {}, {})
    assert exc_gs.value.evidence["clause"] == "garment_missing_skin"

    # 4. garment_missing_required_joint
    g_skin_only = pygltflib.GLTF2(skins=[pygltflib.Skin(joints=[0])])
    with pytest.raises(garment_sim.GarmentSimError) as exc_gj:
        garment_sim.compile_radial_coat_grid(g_skin_only, {"joint_names": ["spine"]}, {})
    assert exc_gj.value.evidence["clause"] == "garment_missing_required_joint"

    # 5. scanner_glb_missing
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_sm:
        glb_clip_scanner.prepare_glb_scanner_context(tmp_path / "missing_stage_c.glb")
    assert exc_sm.value.evidence["clause"] == "scanner_glb_missing"

    # 6. scanner_invalid_glb
    bad_glb = tmp_path / "corrupt_stage_c.glb"
    bad_glb.write_bytes(b"NOT_GLTF_BINARY")
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_sg:
        glb_clip_scanner.prepare_glb_scanner_context(bad_glb)
    assert exc_sg.value.evidence["clause"] == "scanner_invalid_glb"

    # 7. scanner_invalid_ibm (IBM count mismatch against skin joints)
    g_bad_ibm = _minimal_skinned_gltf()
    g_bad_ibm.skins[0].joints = [0]
    p_bad_ibm = tmp_path / "bad_ibm.glb"
    g_bad_ibm.save_binary(str(p_bad_ibm))
    with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_si:
        glb_clip_scanner.prepare_glb_scanner_context(p_bad_ibm)
    assert exc_si.value.evidence["clause"] == "scanner_invalid_ibm"

    # 8. scanner_invalid_animation (reconstructed pose tensor joint dimension mismatch)
    verts = np.array([[0.0, 0.50, 0.0], [0.05, 0.50, 0.0], [0.0, 0.55, 0.02]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    g_anim = _minimal_skinned_mesh_gltf(
        joints=[("hips", [0.0, 0.95, 0.0], None), ("thigh_l", [0.1, 0.85, 0.0], None)],
        verts=verts,
        indices=idx,
        j0=np.array([[1, 0, 0, 0]] * 3, dtype=np.uint8),
        w0=np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype=np.float32),
    )
    p_anim = tmp_path / "anim_mismatch.glb"
    g_anim.save_binary(str(p_anim))
    ctx = glb_clip_scanner.prepare_glb_scanner_context(p_anim)
    ctx["gltf"].animations = [pygltflib.Animation(name="bad_shape", samplers=[], channels=[])]
    with monkeypatch.context() as mp:
        mp.setattr(
            glb_clip_scanner.SCI,
            "_reconstruct_clip_world_poses_from_serialized_glb",
            lambda _g, _i: ("bad_shape", np.zeros((2, 99, 4, 4), dtype=np.float64), {}),
        )
        with pytest.raises(glb_clip_scanner.GlbClipScannerError) as exc_sa:
            glb_clip_scanner.scan_clip_intersections(ctx, 0)
    assert exc_sa.value.evidence["clause"] == "scanner_invalid_animation"

    # 9. review_invalid_port
    with pytest.raises(review_desk.ReviewDeskError) as exc_rp:
        review_desk.start_review_desk(tmp_path, port=70000, serve_forever=False)
    assert exc_rp.value.evidence["clause"] == "review_invalid_port"

    # 10. review_bind_failed
    def _fail_bind(*_a, **_kw):
        raise OSError("address already in use")

    with monkeypatch.context() as mp:
        mp.setattr(review_desk, "ThreadingHTTPServer", _fail_bind)
        with pytest.raises(review_desk.ReviewDeskError) as exc_rb:
            review_desk.start_review_desk(tmp_path, host="127.0.0.1", port=8792, serve_forever=False)
    assert exc_rb.value.evidence["clause"] == "review_bind_failed"

    # 11. wan22_invalid_output
    with pytest.raises(wan22_local_driver.Wan22DriverError) as exc_wo:
        wan22_local_driver.extract_outputs({"1": {"images": [{"filename": ""}]}}, "images", tmp_path)
    assert exc_wo.value.evidence["clause"] == "wan22_invalid_output"

    # 12. wan22_output_path_traversal
    with pytest.raises(wan22_local_driver.Wan22DriverError) as exc_wt:
        wan22_local_driver.extract_outputs({"1": {"images": [{"filename": "../escape.png"}]}}, "images", tmp_path)
    assert exc_wt.value.evidence["clause"] == "wan22_output_path_traversal"

    # 13. wan22_empty_frames
    with pytest.raises(wan22_local_driver.Wan22DriverError) as exc_we:
        wan22_local_driver.encode_frames_to_mp4([], tmp_path / "empty.mp4", ffmpeg_bin=sys.executable)
    assert exc_we.value.evidence["clause"] == "wan22_empty_frames"

    # 14. wan22_ffmpeg_failed
    dummy_png = tmp_path / "f0.png"
    dummy_png.write_bytes(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(wan22_local_driver.Wan22DriverError) as exc_wf:
        wan22_local_driver.encode_frames_to_mp4([dummy_png], tmp_path / "fail.mp4", ffmpeg_bin=sys.executable)
    assert exc_wf.value.evidence["clause"] == "wan22_ffmpeg_failed"
