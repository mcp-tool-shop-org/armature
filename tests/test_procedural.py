# SPDX-License-Identifier: MIT
"""Arc 0 + Arc 1 verification suite for armature_core.procedural (Gate PROCEDURAL).

Covers:
1. Every GateProceduralMocap refusal clause (RTMW3D-x COCO-WholeBody ban, yolox_humanart
   IDEA Human-Art ban, SMPL/GVHMR/FlowHMR ban, naver/anny online auto-download guard,
   MotionAGFormer unverified weights ban, GEM-X cached-box receipt gate, track/spec/mutation/GLB
   validation clauses).
2. Exact 1/3-time-trisected glTF CUBICSPLINE <-> Blender BEZIER polynomial bijection.
3. Shared-phase cyclic locomotion routing (Fourier + second-order matrix-exponential spring-damper
   + phase-aligned Unuma fluidity delta) and commensurate byte/float/key/geodesic metrics.
4. Ballistic action adaptive Hermite routing + sharp-transient residual fallback recovery.
5. Symbolic immutable tuning, post-tune soft-pelvis 2-bone contact IK re-solve, direct pygltflib
   CUBICSPLINE GLB injection with glb.read_animation parity, bin_sha256 prefix immutability,
   Gate CLIP_SCAN zero-clip verification, and 1,584 B v0x0086 .pmbank export.
6. Real CLI subprocess entrypoints and headless Blender 5.2 Slotted Action channelbag + NLA parity.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pygltflib
import pytest

from armature_core import cli
from armature_core import pmbank_inspect as PMI
from armature_core import procedural as PM
from armature_core import so3_flow_and_inertializer as SFI
from conftest import BLENDER, REPO, TOOLS, assert_gate, load_ok_payload, requires_blender


def _build_synthetic_humanoid_track(
    *,
    cyclic: bool = True,
    n_frames: int = 121,
    fps: float = 60.0,
    cadence_hz: float = 1.0,
    add_spike: bool = False,
    add_sharp_impact: bool = False,
) -> tuple[PM.CanonicalMotionTrack, PM.CanonicalMotionTrack]:
    """Create a 9-joint biped track (hips, spine, head, thigh/shin/foot L & R) + rough block."""
    joint_names = (
        "hips",
        "spine",
        "head",
        "thigh_l",
        "shin_l",
        "foot_l",
        "thigh_r",
        "shin_r",
        "foot_r",
    )
    parent_indices = (-1, 0, 1, 0, 3, 4, 0, 6, 7)
    rest_t = np.array(
        [
            [0.0, 0.90, 0.0],
            [0.0, 0.25, 0.0],
            [0.0, 0.28, 0.0],
            [0.09, -0.02, 0.0],
            [0.0, -0.43, 0.0],
            [0.0, -0.43, 0.0],
            [-0.09, -0.02, 0.0],
            [0.0, -0.43, 0.0],
            [0.0, -0.43, 0.0],
        ],
        dtype=np.float64,
    )
    t_s = np.arange(n_frames, dtype=np.float64) / fps
    j_count = len(joint_names)
    phi_ai = np.zeros((n_frames, j_count, 3), dtype=np.float64)
    phi_rough = np.zeros((n_frames, j_count, 3), dtype=np.float64)
    roots = np.zeros((n_frames, 3), dtype=np.float64)

    if cyclic:
        w = 2.0 * math.pi * cadence_hz * t_s
        # Hips gentle sway + double-cadence bounce
        phi_ai[:, 0, 1] = 0.08 * np.sin(w)
        phi_ai[:, 0, 2] = 0.05 * np.cos(w)
        phi_rough[:, 0, 1] = 0.02 * np.sin(w - 0.35)
        # Spine follows hips through genuine second-order damped spring-damper ODE
        phi_ai[:, 1] = PM.rollout_spring_damper_3d(
            t_s,
            phi_ai[:, 0],
            omega_n=14.0,
            zeta=0.75,
            gain_k=0.65,
            x0=np.zeros(3, dtype=np.float64),
            v0=np.zeros(3, dtype=np.float64),
        )
        phi_ai[:, 2] = PM.rollout_spring_damper_3d(
            t_s,
            phi_ai[:, 1],
            omega_n=18.0,
            zeta=0.90,
            gain_k=-0.50,
            x0=np.zeros(3, dtype=np.float64),
            v0=np.zeros(3, dtype=np.float64),
        )
        # Legs shared-phase locomotion harmonics
        phi_ai[:, 3, 0] = 0.42 * np.sin(w) + 0.09 * np.cos(2.0 * w)
        phi_ai[:, 4, 0] = -0.35 * np.maximum(0.0, np.sin(w - 0.4))
        phi_ai[:, 5, 0] = 0.14 * np.cos(w)
        phi_ai[:, 6, 0] = -0.42 * np.sin(w) + 0.09 * np.cos(2.0 * w)
        phi_ai[:, 7, 0] = -0.35 * np.maximum(0.0, -np.sin(w - 0.4))
        phi_ai[:, 8, 0] = -0.14 * np.cos(w)

        phi_rough[:, 3, 0] = 0.28 * np.sin(w - 0.35)
        phi_rough[:, 6, 0] = -0.28 * np.sin(w - 0.35)
        roots[:, 1] = 0.90 + 0.018 * np.cos(2.0 * w)
        roots[:, 2] = 1.15 * t_s
    else:
        # Ballistic sword lunge (acyclic smooth minimum-jerk S-curve)
        u = np.clip((t_s - 0.25) / 1.10, 0.0, 1.0)
        s_mj = 10.0 * (u ** 3) - 15.0 * (u ** 4) + 6.0 * (u ** 5)
        phi_ai[:, 0, 1] = 0.55 * s_mj
        phi_ai[:, 1, 0] = -0.38 * np.sin(math.pi * s_mj)
        phi_ai[:, 3, 0] = 0.65 * s_mj
        phi_ai[:, 6, 0] = -0.45 * s_mj
        roots[:, 1] = 0.90 - 0.08 * np.sin(math.pi * s_mj)
        roots[:, 2] = 0.85 * s_mj

    if add_sharp_impact:
        # Narrow 3-frame high-frequency clash spike on head/foot to force residual sidecar
        mid = n_frames // 2
        phi_ai[mid - 1 : mid + 2, 5, 1] += np.array([0.16, 0.34, 0.14], dtype=np.float64)

    q_id = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    quats_ai = np.zeros((n_frames, j_count, 4), dtype=np.float64)
    quats_rough = np.zeros((n_frames, j_count, 4), dtype=np.float64)
    for j in range(j_count):
        quats_ai[:, j] = PM.retract_tangent_to_quats(phi_ai[:, j], q_id)
        quats_rough[:, j] = PM.retract_tangent_to_quats(phi_rough[:, j], q_id)

    if add_spike:
        # Single-frame occlusion outlier + antipodal sign flip
        quats_ai[30, 3] = SFI.quat_from_axis_angle_xyzw(np.array([1.0, 0.0, 0.0]), 1.45)
        quats_ai[45, 6] *= -1.0

    c_l = np.zeros(n_frames, dtype=bool)
    c_r = np.zeros(n_frames, dtype=bool)
    c_l[10:35] = True
    c_r[40:65] = True

    tr_ai = PM.track_from_arrays(
        joint_names=joint_names,
        parent_indices=parent_indices,
        rest_local_trans_m=rest_t,
        local_quats_xyzw=quats_ai,
        root_trans_m=roots,
        contact_left=c_l,
        contact_right=c_r,
        fps=fps,
        timestamps_s=t_s,
        backend="kinemiq_cc0",
        source_license="CC0-1.0",
    )
    tr_rough = PM.track_from_arrays(
        joint_names=joint_names,
        parent_indices=parent_indices,
        rest_local_trans_m=rest_t,
        local_quats_xyzw=quats_rough,
        root_trans_m=roots,
        contact_left=c_l,
        contact_right=c_r,
        fps=fps,
        timestamps_s=t_s,
        backend="authored_glb",
        source_license="MIT",
    )
    return tr_ai, tr_rough


def _write_minimal_rigged_glb(out_path: Path, track: PM.CanonicalMotionTrack) -> Path:
    """Build a minimal valid skinned two-triangle GLB matching ``track.joint_names``."""
    gltf = pygltflib.GLTF2(
        asset=pygltflib.Asset(version="2.0"),
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0, len(track.joint_names)])],
    )
    nodes: list[pygltflib.Node] = []
    children_of: dict[int, list[int]] = {i: [] for i in range(len(track.joint_names))}
    for idx, p in enumerate(track.parent_indices):
        if p >= 0:
            children_of[p].append(idx)
    for idx, nm in enumerate(track.joint_names):
        nodes.append(
            pygltflib.Node(
                name=nm,
                translation=track.rest_local_trans_m[idx].astype(float).tolist(),
                rotation=track.rest_local_quats_xyzw[idx].astype(float).tolist(),
                children=children_of[idx] or None,
            )
        )

    # Tiny benign 2-triangle quad above floor bound to joint 0 so CLIP_SCAN also runs cleanly
    blob = bytearray()

    def _add_acc(arr: np.ndarray, ctype: int, atype: str, target: int | None = None, minmax: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        raw = arr.tobytes()
        off = len(blob)
        blob.extend(raw)
        bv = len(gltf.bufferViews)
        gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw), target=target))
        acc = pygltflib.Accessor(
            bufferView=bv,
            byteOffset=0,
            componentType=ctype,
            count=int(arr.shape[0]),
            type=atype,
            min=arr.min(axis=0).astype(float).tolist() if minmax else None,
            max=arr.max(axis=0).astype(float).tolist() if minmax else None,
        )
        gltf.accessors.append(acc)
        return len(gltf.accessors) - 1

    verts = np.array(
        [[-0.05, 0.85, 0.0], [0.05, 0.85, 0.0], [0.05, 0.95, 0.0], [-0.05, 0.95, 0.0]],
        dtype="<f4",
    )
    idxs = np.array([0, 1, 2, 0, 2, 3], dtype="<u2")
    j0 = np.zeros((4, 4), dtype="<u2")
    w0 = np.array([[1.0, 0.0, 0.0, 0.0]] * 4, dtype="<f4")
    ibms = np.broadcast_to(np.eye(4, dtype="<f4"), (len(track.joint_names), 4, 4)).copy()

    pos_a = _add_acc(verts, pygltflib.FLOAT, pygltflib.VEC3, minmax=True)
    idx_a = _add_acc(idxs, pygltflib.UNSIGNED_SHORT, pygltflib.SCALAR)
    j_a = _add_acc(j0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w_a = _add_acc(w0, pygltflib.FLOAT, pygltflib.VEC4)
    ibm_a = _add_acc(ibms, pygltflib.FLOAT, pygltflib.MAT4)

    gltf.meshes.append(
        pygltflib.Mesh(
            name="HeroProxyMesh",
            primitives=[
                pygltflib.Primitive(
                    attributes=pygltflib.Attributes(POSITION=pos_a, JOINTS_0=j_a, WEIGHTS_0=w_a),
                    indices=idx_a,
                )
            ],
        )
    )
    gltf.skins.append(
        pygltflib.Skin(
            name="HeroRig",
            joints=list(range(len(track.joint_names))),
            inverseBindMatrices=ibm_a,
        )
    )
    nodes.append(pygltflib.Node(name="HeroMeshNode", mesh=0, skin=0))
    gltf.nodes = nodes
    gltf.buffers = [pygltflib.Buffer(byteLength=len(blob))]
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


def test_arc0_component_license_gate_clauses() -> None:
    # 1. RTMW3D-x / COCO-WholeBody barred
    with pytest.raises(PM.GateProceduralMocap) as exc_rtm:
        PM.gate_mocap_backend_license("rtmw3d_onnx")
    assert exc_rtm.value.evidence["clause"] == "mocap_noncommercial_training_data"
    assert_gate(exc_rtm, "PROCEDURAL", clause="mocap_noncommercial_training_data")

    # 2. yolox_humanart.onnx IDEA Human-Art detector barred (NVlabs/GEM-X#32)
    with pytest.raises(PM.GateProceduralMocap) as exc_ha:
        PM.gate_mocap_backend_license("gemx_soma", detector="yolox_humanart.onnx")
    assert exc_ha.value.evidence["clause"] == "mocap_noncommercial_detector"
    assert_gate(exc_ha, "PROCEDURAL", clause="mocap_noncommercial_detector")

    # 3. SMPL / SMPL-X / academic HMR lifters barred
    for banned in ("gvhmr", "wham", "flowhmr_0.46b", "smplx_fit"):
        with pytest.raises(PM.GateProceduralMocap) as exc_b:
            PM.gate_mocap_backend_license(banned)
        assert exc_b.value.evidence["clause"] == "mocap_banned_body_or_weights"
        assert_gate(exc_b, "PROCEDURAL", clause="mocap_banned_body_or_weights")

    # 4. naver/anny online auto-download or smplx interop barred
    with pytest.raises(PM.GateProceduralMocap) as exc_an:
        PM.gate_mocap_backend_license("naver_anny", offline_only=False)
    assert exc_an.value.evidence["clause"] == "mocap_anny_online_download_blocked"
    assert_gate(exc_an, "PROCEDURAL", clause="mocap_anny_online_download_blocked")
    ok_anny = PM.gate_mocap_backend_license("naver_anny", offline_only=True, block_smplx=True)
    assert ok_anny["commercial_clean"] is True

    # 5. MotionAGFormer / unknown backends barred as unverified
    for unv in ("motionagformer_h36m", "", "mystery_mocap_v9"):
        with pytest.raises(PM.GateProceduralMocap) as exc_u:
            PM.gate_mocap_backend_license(unv)
        assert exc_u.value.evidence["clause"] == "mocap_unverified_checkpoint_terms"
        assert_gate(exc_u, "PROCEDURAL", clause="mocap_unverified_checkpoint_terms")

    # 6. GEM-X cached boxes requires detector='shotspec_cached_boxes' + full receipt
    with pytest.raises(PM.GateProceduralMocap) as exc_gm1:
        PM.gate_mocap_backend_license("gemx_soma_cached_boxes", detector="default")
    assert exc_gm1.value.evidence["clause"] == "mocap_missing_license_receipt"
    assert_gate(exc_gm1, "PROCEDURAL", clause="mocap_missing_license_receipt")

    with pytest.raises(PM.GateProceduralMocap) as exc_gm2:
        PM.gate_mocap_backend_license("gemx_soma_cached_boxes", detector="shotspec_cached_boxes", attribution_receipt={})
    assert exc_gm2.value.evidence["clause"] == "mocap_missing_license_receipt"
    assert_gate(exc_gm2, "PROCEDURAL", clause="mocap_missing_license_receipt")

    with pytest.raises(PM.GateProceduralMocap) as exc_rec:
        PM.gate_mocap_backend_license("recorded_clip", source_license="CC-BY-NC-4.0")
    assert exc_rec.value.evidence["clause"] == "mocap_banned_body_or_weights"
    assert_gate(exc_rec, "PROCEDURAL", clause="mocap_banned_body_or_weights")

    with pytest.raises(PM.GateProceduralMocap) as exc_rec2:
        PM.gate_mocap_backend_license("recorded_clip", source_license="Custom-Proprietary")
    assert exc_rec2.value.evidence["clause"] == "mocap_missing_license_receipt"
    assert_gate(exc_rec2, "PROCEDURAL", clause="mocap_missing_license_receipt")

    ok_gem = PM.gate_mocap_backend_license(
        "gemx_soma_cached_boxes",
        detector="shotspec_cached_boxes",
        attribution_receipt={
            "code_license": "Apache-2.0",
            "weights_license": "NVIDIA Open Model License",
            "backbone_lineage": "Meta SAM License + DINOv3 (NVlabs/GEM-X#32)",
            "isolated_subprocess": True,
        },
    )
    assert ok_gem["commercial_clean"] is True
    assert ok_gem["isolation"] == "os_subprocess_only"


def test_trisected_hermite_bezier_exact_bijection() -> None:
    t0, t1 = 0.25, 0.95
    v0 = np.array([0.15, -0.42, 0.31], dtype=np.float64)
    v1 = np.array([-0.28, 0.53, 0.08], dtype=np.float64)
    m0 = np.array([1.20, -0.65, -0.40], dtype=np.float64)
    m1 = np.array([-0.85, 0.90, -0.15], dtype=np.float64)

    seg = PM.hermite_segment_to_trisected_bezier(t0, t1, v0, m0, v1, m1, fps=60.0)
    inv = PM.trisected_bezier_to_hermite_segment(
        seg["frame0"],
        seg["frame1"],
        seg["co0_y"],
        seg["handle_right0_y"],
        seg["handle_left1_y"],
        seg["co1_y"],
        fps=60.0,
    )
    assert np.max(np.abs(inv["out_slope0"] - m0)) < 1e-13
    assert np.max(np.abs(inv["in_slope1"] - m1)) < 1e-13

    t_grid = np.linspace(t0, t1, 41, dtype=np.float64)
    y_bezier = PM.eval_trisected_bezier_1d(seg, t_grid, fps=60.0)
    y_hermite = PM.eval_hermite_nd(
        np.array([t0, t1]),
        np.vstack([v0, v1]),
        np.vstack([m0, m1]),
        np.vstack([m0, m1]),
        t_grid,
    )
    assert float(np.max(np.abs(y_bezier - y_hermite))) < 1e-13


def test_cyclic_shared_phase_spring_fluidity_tuning_and_glb_pmbank_compile(tmp_path: Path) -> None:
    tr_ai, tr_rough = _build_synthetic_humanoid_track(cyclic=True, add_spike=True)
    npz_p = PM.save_track_npz(tr_ai, tmp_path / "donor_cyclic.npz")
    tr_loaded = PM.track_from_npz(npz_p)
    assert tr_loaded.track_hash == tr_ai.track_hash

    spec = PM.fit_procedural_motion(tr_loaded, rough_track=tr_rough, hermite_tol_deg=1.0, max_harmonics=5)
    ver = PM.verify_procedural_spec(spec)
    assert ver["spec_hash"] == spec["spec_hash"]

    # Shared cyclic cadence detected (~1.0 Hz) + Hampel spike excised + spine routed to spring_damper_so3
    assert spec["timing"]["shared_cyclic"]["is_cyclic"] is True
    assert abs(spec["timing"]["shared_cyclic"]["cadence_hz"] - 1.0) < 0.08
    assert spec["cleanup_report"]["hampel_spikes_excised"] >= 1
    assert spec["cleanup_report"]["bone_length_max_err_mm"] < 1e-6
    kinds = {ch["kind"] for ch in spec["channels"].values()}
    assert "fourier_so3" in kinds
    assert "spring_damper_so3" in kinds
    assert spec["diagnostics"]["role"] == "diagnostic_only"
    assert spec["metrics"]["float_compression_ratio"] > 3.0
    assert spec["metrics"]["mean_geodesic_rmse_deg"] < 1.5

    # Immutable tuning: fluidity blend s=0.0 vs s=1.0 vs s=1.25 + cadence + stride + loop closure
    tuned = PM.tune_procedural_spec(
        spec,
        [
            {"op": "set_fluidity_blend", "value": 1.15},
            {"op": "set_cadence_hz", "value": 1.10},
            {"op": "scale_stride", "value": 1.08},
            {"op": "set_spring_damping", "value": 0.95},
            {"op": "enforce_loop_closure", "value": True},
        ],
    )
    assert tuned["parent_spec_hash"] == spec["spec_hash"]
    assert tuned["spec_hash"] != spec["spec_hash"]

    compiled, ik_rep = PM.compile_procedural_to_track(tuned)
    assert ik_rep["ik_applied"] is True
    assert ik_rep["bone_length_max_err_mm"] < 1e-6
    # Loop closure holds on quaternions
    assert float(np.max(PM.geodesic_angle_deg(compiled.local_quats_xyzw[0], compiled.local_quats_xyzw[-1]))) < 1e-6

    # Inject directly as glTF 2.0 CUBICSPLINE + verify reader parity + Gate CLIP_SCAN + .pmbank bridge
    base_glb = _write_minimal_rigged_glb(tmp_path / "hero_base.glb", tr_ai)
    out_glb = tmp_path / "hero_performed.glb"
    inj = PM.inject_procedural_glb(
        tuned,
        base_glb,
        out_glb,
        verify_reader_parity=True,
        zero_clip_gate=True,
    )
    assert out_glb.is_file()
    assert inj["max_reader_parity_deg"] < 0.25
    assert inj["clip_scan"]["ok"] is True
    assert inj["clip_scan"]["clips"][0]["worst_frame_tri_pairs"] == 0

    pmbank_p = tmp_path / "hero_walk.pmbank"
    pm_rep = PM.export_procedural_to_pmbank(tuned, pmbank_p)
    assert pm_rep["byte_length"] == 1584
    insp = PMI.inspect_pmbank(pmbank_p)
    assert insp["crc32_ok"] is True and "0x0086" in insp["format"]


def test_ballistic_hermite_and_residual_fallback_plus_refusal_clauses(tmp_path: Path) -> None:
    tr_bal, _ = _build_synthetic_humanoid_track(cyclic=False, add_sharp_impact=True)
    # Tight residual_threshold_deg=0.35 guarantees sharp impact triggers residual fallback recovery
    spec = PM.fit_procedural_motion(
        tr_bal,
        clean_first=False,
        hermite_tol_deg=1.5,
        residual_threshold_deg=0.35,
    )
    assert spec["metrics"]["residual_fallback_channel_count"] >= 1
    assert spec["metrics"]["max_geodesic_err_deg"] <= 0.35

    # Exercise remaining refusal clauses (proc_invalid_track, proc_invalid_spec, proc_invalid_mutation, proc_glb_inject_error)
    with pytest.raises(PM.GateProceduralMocap) as exc_tr:
        PM.track_from_arrays(joint_names=[], local_quats_xyzw=np.zeros((4, 0, 4)), root_trans_m=np.zeros((4, 3)))
    assert exc_tr.value.evidence["clause"] == "proc_invalid_track"
    assert_gate(exc_tr, "PROCEDURAL", clause="proc_invalid_track")

    with pytest.raises(PM.GateProceduralMocap) as exc_tr2:
        PM.track_from_npz(tmp_path / "missing_track.npz")
    assert exc_tr2.value.evidence["clause"] == "proc_invalid_track"
    assert_gate(exc_tr2, "PROCEDURAL", clause="proc_invalid_track")

    bad_spec = dict(spec)
    bad_spec["spec_hash"] = "0" * 64
    with pytest.raises(PM.GateProceduralMocap) as exc_sp:
        PM.verify_procedural_spec(bad_spec)
    assert exc_sp.value.evidence["clause"] == "proc_invalid_spec"
    assert_gate(exc_sp, "PROCEDURAL", clause="proc_invalid_spec")

    with pytest.raises(PM.GateProceduralMocap) as exc_mut:
        PM.tune_procedural_spec(spec, [{"op": "teleport_moon"}])
    assert exc_mut.value.evidence["clause"] == "proc_invalid_mutation"
    assert_gate(exc_mut, "PROCEDURAL", clause="proc_invalid_mutation")

    with pytest.raises(PM.GateProceduralMocap) as exc_mut2:
        PM.tune_procedural_spec(spec, [])
    assert exc_mut2.value.evidence["clause"] == "proc_invalid_mutation"
    assert_gate(exc_mut2, "PROCEDURAL", clause="proc_invalid_mutation")

    with pytest.raises(PM.GateProceduralMocap) as exc_glb:
        PM.inject_procedural_glb(spec, tmp_path / "no_such.glb", tmp_path / "out.glb")
    assert exc_glb.value.evidence["clause"] == "proc_glb_inject_error"
    assert_gate(exc_glb, "PROCEDURAL", clause="proc_glb_inject_error")


def test_cli_procedural_end_to_end_and_subprocess_halt(tmp_path: Path, capsys) -> None:
    tr_ai, tr_rough = _build_synthetic_humanoid_track(cyclic=True)
    npz_in = PM.save_track_npz(tr_ai, tmp_path / "in_track.npz")
    npz_rough = PM.save_track_npz(tr_rough, tmp_path / "rough_track.npz")
    base_glb = _write_minimal_rigged_glb(tmp_path / "rig.glb", tr_ai)
    spec_out = tmp_path / "fit.proc.json"
    tuned_out = tmp_path / "tuned.proc.json"
    glb_out = tmp_path / "compiled.glb"

    rc_fit = cli.main([
        "procedural", "fit",
        "--in", str(npz_in),
        "--rough", str(npz_rough),
        "--out", str(spec_out),
    ])
    assert rc_fit == 0
    fit_ok = load_ok_payload(capsys.readouterr().out, "PROCEDURAL_OK")
    assert fit_ok["cmd"] == "fit" and spec_out.is_file()

    rc_tun = cli.main([
        "procedural", "tune",
        "--spec", str(spec_out),
        "--out", str(tuned_out),
        "--fluidity-blend", "1.0",
        "--stride-scale", "1.05",
        "--enforce-loop",
    ])
    assert rc_tun == 0
    assert load_ok_payload(capsys.readouterr().out, "PROCEDURAL_OK")["cmd"] == "tune"

    rc_ver = cli.main(["procedural", "verify", "--spec", str(tuned_out)])
    assert rc_ver == 0
    assert load_ok_payload(capsys.readouterr().out, "PROCEDURAL_OK")["cmd"] == "verify"

    rc_cmp = cli.main([
        "procedural", "compile",
        "--spec", str(tuned_out),
        "--target-glb", str(base_glb),
        "--out-glb", str(glb_out),
        "--zero-clip-gate",
    ])
    assert rc_cmp == 0
    cmp_ok = load_ok_payload(capsys.readouterr().out, "PROCEDURAL_OK")
    assert cmp_ok["cmd"] == "compile" and glb_out.is_file()

    # Real subprocess license refusal check (RTMW3D-x COCO-WholeBody -> exit 2 + PROCEDURAL_HALT)
    proc = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "procedural", "license-check", "--backend", "rtmw3d_onnx"],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 2
    assert "PROCEDURAL_HALT " in proc.stdout
    halt_rec = json.loads(proc.stdout.split("PROCEDURAL_HALT ", 1)[1])
    assert halt_rec["gate"] == "PROCEDURAL"
    assert halt_rec["evidence"]["clause"] == "mocap_noncommercial_training_data"


@requires_blender()
def test_headless_blender52_slotted_action_channelbag_trisected_bezier_parity(tmp_path: Path) -> None:
    tr_ai, _ = _build_synthetic_humanoid_track(cyclic=True, n_frames=61, fps=60.0)
    spec = PM.fit_procedural_motion(tr_ai, hermite_tol_deg=1.0)
    blend_out = tmp_path / "procedural_b52.blend"
    rep = PM.compile_procedural_blend_headless(
        spec,
        blender_bin=BLENDER,
        out_blend_path=blend_out,
        use_nla_two_track=True,
    )
    assert blend_out.is_file()
    assert rep["first_layer_created"] is True or rep["initial_layer_count"] == 1
    assert rep["second_layer_error"] is not None  # Proves Blender 5.2 single-layer limit empirically
    assert rep["max_bezier_vs_cubicspline_deg"] < 1e-3
