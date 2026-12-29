"""Unit and CLI tests for armature_core.mocap_quality_gate (Gate MOCAP_QUALITY).

Exercises speed/accel teleport glitches, hip-travel drops, contralateral arm-phase
inversions, multi-cycle ensemble .pmbank distillation, optical UE5 distillation,
and the real `armature mocap-gate` CLI subcommand.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pygltflib
import pytest

from conftest import REPO, TOOLS, assert_gate, load_ok_payload
from armature_core import cli
from armature_core import foot_head_stabilizer as FHS
from armature_core import gltf_multiclip_baker as GMB
from armature_core import mocap_glb_retarget as MGR
from armature_core import mocap_quality_gate as MQG
from armature_core import sprint86_pose_compiler as SPC
from armature_core.errors import GATE_BY_ID, GateMocapQuality

from test_foot_head_stabilizer import _axis_angle_rot, _build_rich_biped_glb


def _write_soma77_npz(
    out_path: Path,
    *,
    n_frames: int = 180,
    fps: float = 30.0,
    speed_mps: float = 1.15,
    glitch_frame: int | None = None,
    invert_arms: bool = False,
    joint_names_dtype: str | None = None,
) -> Path:
    mapped_soma = list(MGR.SOMA77_TO_UE5_MAP.values())
    joint_names = mapped_soma + [f"ExtraJoint_{i:02d}" for i in range(77 - len(mapped_soma))]
    sni = {nm: idx for idx, nm in enumerate(joint_names)}

    bind_pos = {
        "Hips": [0.0, 0.92, 0.0],
        "Spine1": [0.0, 1.05, 0.0],
        "Spine2": [0.0, 1.18, 0.0],
        "Chest": [0.0, 1.32, 0.0],
        "Neck1": [0.0, 1.50, 0.0],
        "Head": [0.0, 1.62, 0.0],
        "LeftShoulder": [0.08, 1.44, 0.0],
        "LeftArm": [0.19, 1.42, 0.0],
        "LeftForeArm": [0.46, 1.42, 0.0],
        "LeftHand": [0.71, 1.42, 0.0],
        "LeftHandIndex1": [0.79, 1.42, 0.03],
        "LeftHandMiddle1": [0.80, 1.42, 0.00],
        "LeftHandPinky1": [0.78, 1.42, -0.03],
        "RightShoulder": [-0.08, 1.44, 0.0],
        "RightArm": [-0.19, 1.42, 0.0],
        "RightForeArm": [-0.46, 1.42, 0.0],
        "RightHand": [-0.71, 1.42, 0.0],
        "RightHandIndex1": [-0.79, 1.42, 0.03],
        "RightHandMiddle1": [-0.80, 1.42, 0.00],
        "RightHandPinky1": [-0.78, 1.42, -0.03],
        "LeftLeg": [0.09, 0.88, 0.0],
        "LeftShin": [0.09, 0.48, 0.0],
        "LeftFoot": [0.09, 0.09, 0.0],
        "LeftToeBase": [0.09, 0.02, 0.14],
        "LeftToeEnd": [0.09, 0.02, 0.21],
        "RightLeg": [-0.09, 0.88, 0.0],
        "RightShin": [-0.09, 0.48, 0.0],
        "RightFoot": [-0.09, 0.09, 0.0],
        "RightToeBase": [-0.09, 0.02, 0.14],
        "RightToeEnd": [-0.09, 0.02, 0.21],
    }
    W_bind = np.broadcast_to(np.eye(4, dtype=np.float64)[None], (77, 4, 4)).copy()
    for nm, pos in bind_pos.items():
        W_bind[sni[nm], :3, 3] = np.asarray(pos, dtype=np.float64)

    t = np.arange(n_frames, dtype=np.float64) / float(fps)
    phase = 2.0 * math.pi * (t / 1.10)
    W_src = np.broadcast_to(W_bind[None], (n_frames, 77, 4, 4)).copy()
    arm_sign = -1.0 if invert_arms else 1.0

    for f in range(n_frames):
        shift = np.array([0.012 * math.sin(phase[f]), 0.015 * math.sin(2.0 * phase[f]), speed_mps * t[f]])
        W_src[f, :, :3, 3] += shift[None]
        for s_prefix, ph in (("Left", phase[f]), ("Right", phase[f] + math.pi)):
            lift = max(0.0, math.sin(ph)) * 0.06
            stride_z = 0.24 * math.cos(ph)
            pitch = 0.22 * math.sin(ph)
            R_ft = _axis_angle_rot((1.0, 0.0, 0.0), pitch)
            for jn in (f"{s_prefix}Foot", f"{s_prefix}ToeBase", f"{s_prefix}ToeEnd"):
                ji = sni[jn]
                W_src[f, ji, 1, 3] = W_bind[ji, 1, 3] + lift
                W_src[f, ji, 2, 3] += stride_z
                W_src[f, ji, :3, :3] = R_ft
            # Contralateral hand moves WITH opposite foot; ipsilateral (inverted) moves WITH same foot
            opp_hand = "RightHand" if s_prefix == "Left" else "LeftHand"
            W_src[f, sni[opp_hand], 2, 3] += arm_sign * 0.16 * math.cos(ph)

    if glitch_frame is not None and 0 <= glitch_frame < n_frames:
        # Inject a single-frame leg-swap teleport (> 5 m/s, > 180 m/s^2)
        W_src[glitch_frame, sni["LeftFoot"], :3, 3] += np.array([-0.22, 0.05, 0.28])

    if joint_names_dtype is not None and joint_names_dtype.startswith("S"):
        jn_arr = np.array([nm.encode("utf-8") for nm in joint_names], dtype=joint_names_dtype)
    elif joint_names_dtype is not None:
        jn_arr = np.array(joint_names, dtype=joint_names_dtype)
    else:
        jn_arr = np.array(joint_names)

    np.savez(
        str(out_path),
        W_src=W_src.astype(np.float32),
        W_bind=W_bind.astype(np.float32),
        joint_names=jn_arr,
        fps=np.array([fps], dtype=np.float32),
    )
    return out_path


def _write_synthetic_ue5_optical_glb(out_path: Path, tpose_out: Path, *, n_frames: int = 120) -> tuple[Path, Path]:
    """Create a synthetic UE5/Quaternius 65-bone optical mocap GLB + T-pose reference."""
    # Reuse MGR's exact UE5 bone names
    ue5_specs = [
        ("pelvis", None, [0.0, 0.92, 0.0]),
        ("spine_01", "pelvis", [0.0, 0.12, 0.0]),
        ("spine_02", "spine_01", [0.0, 0.12, 0.0]),
        ("spine_03", "spine_02", [0.0, 0.14, 0.0]),
        ("neck_01", "spine_03", [0.0, 0.16, 0.0]),
        ("head", "neck_01", [0.0, 0.12, 0.0]),
        ("clavicle_l", "spine_03", [+0.06, +0.12, 0.0]),
        ("upperarm_l", "clavicle_l", [+0.13, 0.0, 0.0]),
        ("lowerarm_l", "upperarm_l", [+0.26, 0.0, 0.0]),
        ("hand_l", "lowerarm_l", [+0.24, 0.0, 0.0]),
        ("index_01_l", "hand_l", [+0.08, 0.0, +0.03]),
        ("middle_01_l", "hand_l", [+0.09, 0.0, 0.00]),
        ("pinky_01_l", "hand_l", [+0.08, 0.0, -0.03]),
        ("clavicle_r", "spine_03", [-0.06, +0.12, 0.0]),
        ("upperarm_r", "clavicle_r", [-0.13, 0.0, 0.0]),
        ("lowerarm_r", "upperarm_r", [-0.26, 0.0, 0.0]),
        ("hand_r", "lowerarm_r", [-0.24, 0.0, 0.0]),
        ("index_01_r", "hand_r", [-0.08, 0.0, +0.03]),
        ("middle_01_r", "hand_r", [-0.09, 0.0, 0.00]),
        ("pinky_01_r", "hand_r", [-0.08, 0.0, -0.03]),
        ("thigh_l", "pelvis", [+0.09, -0.02, 0.0]),
        ("calf_l", "thigh_l", [0.0, -0.40, 0.0]),
        ("foot_l", "calf_l", [0.0, -0.40, 0.0]),
        ("ball_l", "foot_l", [0.0, -0.07, +0.14]),
        ("thigh_r", "pelvis", [-0.09, -0.02, 0.0]),
        ("calf_r", "thigh_r", [0.0, -0.40, 0.0]),
        ("foot_r", "calf_r", [0.0, -0.40, 0.0]),
        ("ball_r", "foot_r", [0.0, -0.07, +0.14]),
    ]

    def _make_base_gltf() -> tuple[pygltflib.GLTF2, dict[str, int], dict[int, np.ndarray]]:
        nodes: list[pygltflib.Node] = []
        ni: dict[str, int] = {}
        wp: dict[int, np.ndarray] = {}
        for nm, par, t_loc in ue5_specs:
            idx = len(nodes)
            ni[nm] = idx
            nodes.append(pygltflib.Node(name=nm, translation=t_loc, rotation=[0.0, 0.0, 0.0, 1.0], scale=[1.0, 1.0, 1.0], children=[]))
            if par is not None:
                p = ni[par]
                nodes[p].children.append(idx)
                wp[idx] = wp[p] + np.asarray(t_loc, dtype=np.float64)
            else:
                wp[idx] = np.asarray(t_loc, dtype=np.float64)
        ibms = np.zeros((len(ue5_specs), 16), dtype="<f4")
        for ji in range(len(ue5_specs)):
            G_m = np.eye(4, dtype=np.float64)
            G_m[:3, 3] = wp[ji]
            ibms[ji] = np.linalg.inv(G_m).astype(np.float32).reshape(16, order="F")
        raw = ibms.tobytes()
        g = pygltflib.GLTF2(
            scene=0,
            scenes=[pygltflib.Scene(nodes=[0])],
            nodes=nodes,
            skins=[pygltflib.Skin(joints=list(range(len(ue5_specs))), inverseBindMatrices=0)],
            buffers=[pygltflib.Buffer(byteLength=len(raw))],
            bufferViews=[pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=len(raw))],
            accessors=[pygltflib.Accessor(bufferView=0, byteOffset=0, componentType=pygltflib.FLOAT, count=len(ue5_specs), type=pygltflib.MAT4)],
        )
        g.set_binary_blob(raw)
        return g, ni, wp

    g_tp, _, _ = _make_base_gltf()
    g_tp.save_binary(str(tpose_out))

    g_anim, ni, _ = _make_base_gltf()
    fps = 30.0
    t_arr = (np.arange(n_frames, dtype=np.float32) / fps)
    phase = 2.0 * math.pi * (t_arr / 1.10)

    blob = bytearray(g_anim.binary_blob() or b"")
    bvs = list(g_anim.bufferViews)
    accs = list(g_anim.accessors)

    def _add(arr: np.ndarray, atype: str, bounds: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = np.ascontiguousarray(arr, dtype="<f4").tobytes()
        blob.extend(raw)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=len(bvs) - 1, byteOffset=0, componentType=pygltflib.FLOAT, count=len(arr), type=atype)
        if bounds:
            ac.min = [float(np.min(arr))]
            ac.max = [float(np.max(arr))]
        accs.append(ac)
        return len(accs) - 1

    t_acc = _add(t_arr, pygltflib.SCALAR, bounds=True)
    pelvis_t = np.zeros((n_frames, 3), dtype=np.float32)
    pelvis_t[:, 1] = 0.92 + 0.015 * np.sin(2.0 * phase)
    pelvis_t[:, 2] = 1.15 * t_arr
    pt_acc = _add(pelvis_t, pygltflib.VEC3)

    # Swing thighs to create strong foot_l - foot_r Z separation across cycles
    samplers = [pygltflib.AnimationSampler(input=t_acc, output=pt_acc, interpolation="LINEAR")]
    channels = [pygltflib.AnimationChannel(sampler=0, target=pygltflib.AnimationChannelTarget(node=ni["pelvis"], path="translation"))]
    for nm, ph_off in (("thigh_l", 0.0), ("thigh_r", math.pi)):
        quats = np.zeros((n_frames, 4), dtype=np.float32)
        for k in range(n_frames):
            ang = 0.42 * math.cos(float(phase[k]) + ph_off)
            quats[k] = [math.sin(0.5 * ang), 0.0, 0.0, math.cos(0.5 * ang)]
        q_acc = _add(quats, pygltflib.VEC4)
        s_idx = len(samplers)
        samplers.append(pygltflib.AnimationSampler(input=t_acc, output=q_acc, interpolation="LINEAR"))
        channels.append(pygltflib.AnimationChannel(sampler=s_idx, target=pygltflib.AnimationChannelTarget(node=ni[nm], path="rotation")))

    g_anim.bufferViews = bvs
    g_anim.accessors = accs
    g_anim.buffers = [pygltflib.Buffer(byteLength=len(blob))]
    g_anim.animations = [pygltflib.Animation(name="Walk", samplers=samplers, channels=channels)]
    g_anim.set_binary_blob(bytes(blob))
    g_anim.save_binary(str(out_path))
    return out_path, tpose_out


def test_gate_mocap_quality_registered_and_catches_all_four_failure_modes(tmp_path: Path) -> None:
    assert GATE_BY_ID["MOCAP_QUALITY"] is GateMocapQuality

    # 1. Clean capture passes
    clean_npz = _write_soma77_npz(tmp_path / "clean.npz", n_frames=120, speed_mps=1.15)
    rep = MQG.gate_mocap_quality(clean_npz)
    assert rep["passed_full_clip"] is True
    assert rep["n_bad_frames"] == 0
    assert rep["hip_travel_drop"] is False
    assert rep["contralateral_inverted"] is False
    assert rep["contralateral_corr"] is not None and rep["contralateral_corr"] > 0.5

    # 2. Single-frame teleport spike -> refused by GateMocapQuality
    spike_npz = _write_soma77_npz(tmp_path / "spike.npz", n_frames=120, glitch_frame=50)
    with pytest.raises(GateMocapQuality) as exc_sp:
        MQG.gate_mocap_quality(spike_npz)
    assert_gate(exc_sp, "MOCAP_QUALITY", clause="mocap_quality_failed")
    assert "ankle_glitch_spike" in exc_sp.value.evidence["failure_reasons"]

    # Partial clean windows mode passes isolated glitch
    rep_partial = MQG.gate_mocap_quality(spike_npz, allow_partial_clean_windows=True)
    assert rep_partial["clean_frame_ratio"] > 0.8

    # 3. Hip-travel drop (walking in place) -> refused
    stalled_npz = _write_soma77_npz(tmp_path / "stalled.npz", n_frames=120, speed_mps=0.01)
    with pytest.raises(GateMocapQuality) as exc_hip:
        MQG.gate_mocap_quality(stalled_npz)
    assert_gate(exc_hip, "MOCAP_QUALITY", clause="mocap_quality_failed")
    assert exc_hip.value.evidence["hip_travel_drop"] is True

    # 4. Contralateral arm-phase inversion -> refused
    inv_npz = _write_soma77_npz(tmp_path / "inv_arms.npz", n_frames=120, invert_arms=True)
    with pytest.raises(GateMocapQuality) as exc_arm:
        MQG.gate_mocap_quality(inv_npz)
    assert_gate(exc_arm, "MOCAP_QUALITY", clause="mocap_quality_failed")
    assert exc_arm.value.evidence["contralateral_inverted"] is True

    # 5. Unreadable / missing / bad schema inputs -> mocap_input_unreadable
    with pytest.raises(GateMocapQuality) as exc_miss:
        MQG.audit_soma77_mocap_quality(tmp_path / "missing.npz")
    assert_gate(exc_miss, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_miss.value.evidence["clause"] == "mocap_input_unreadable"

    corrupt = tmp_path / "corrupt.npz"
    corrupt.write_bytes(b"not-a-zip")
    with pytest.raises(GateMocapQuality) as exc_cor:
        MQG.audit_soma77_mocap_quality(corrupt)
    assert_gate(exc_cor, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_cor.value.evidence["clause"] == "mocap_input_unreadable"

    bad_keys = tmp_path / "bad_keys.npz"
    np.savez(str(bad_keys), foo=np.zeros(3))
    with pytest.raises(GateMocapQuality) as exc_bk:
        MQG.audit_soma77_mocap_quality(bad_keys)
    assert_gate(exc_bk, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_bk.value.evidence["clause"] == "mocap_input_unreadable"

    bad_shape = tmp_path / "bad_shape.npz"
    np.savez(str(bad_shape), joint_names=np.array(["Hips"]), W_src=np.zeros((2, 1, 4, 4)), fps=np.array([30.0]))
    with pytest.raises(GateMocapQuality) as exc_bs:
        MQG.audit_soma77_mocap_quality(bad_shape)
    assert_gate(exc_bs, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_bs.value.evidence["clause"] == "mocap_input_unreadable"

    bad_nan = tmp_path / "bad_nan.npz"
    W_nan = np.broadcast_to(np.eye(4), (10, 3, 4, 4)).copy()
    W_nan[3, 0, 0, 3] = float("nan")
    np.savez(str(bad_nan), joint_names=np.array(["Hips", "LeftFoot", "RightFoot"]), W_src=W_nan, fps=np.array([30.0]))
    with pytest.raises(GateMocapQuality) as exc_nan:
        MQG.audit_soma77_mocap_quality(bad_nan)
    assert_gate(exc_nan, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_nan.value.evidence["clause"] == "mocap_input_unreadable"

    bad_joints = tmp_path / "bad_joints.npz"
    np.savez(str(bad_joints), joint_names=np.array(["Hips"]), W_src=np.broadcast_to(np.eye(4), (10, 1, 4, 4)).copy(), fps=np.array([30.0]))
    with pytest.raises(GateMocapQuality) as exc_bj:
        MQG.audit_soma77_mocap_quality(bad_joints)
    assert_gate(exc_bj, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_bj.value.evidence["clause"] == "mocap_input_unreadable"


def test_multicycle_ensemble_distiller_averages_clean_cycles_and_rejects_glitched(
    tmp_path: Path,
) -> None:
    glb_path = _build_rich_biped_glb(tmp_path / "warden_ens.glb")
    g_w, m_w = GMB.prepare_canonical_identity_rig_glb(glb_path, target_height_m=1.83, add_weapon_sockets=True)
    cal_w = SPC.extract_biped_rig_calibration(g_w, m_w)
    cal_w["n_palm_local"] = {"l": np.array([-1.0, 0.0, 0.0]), "r": np.array([1.0, 0.0, 0.0])}
    cal_w["u_rad_local"] = {"l": np.array([0.0, 0.0, 1.0]), "r": np.array([0.0, 0.0, 1.0])}
    foot_spec = FHS.compile_clean_3rocker_feet(g_w, m_w, hero_mesh_index=2)

    # 10s-like 6-second capture with 1 glitch in cycle 1 -> rejects glitched cycle, averages remaining clean cycles
    mixed_npz = _write_soma77_npz(tmp_path / "mixed.npz", n_frames=210, glitch_frame=40)
    res = MQG.distill_multicycle_ensemble_pmbank(
        mixed_npz, g_w, m_w, cal_w, foot_spec=foot_spec, clip_name="mixed_walk", max_cycles_to_average=4
    )
    assert res["byte_len"] == 1584
    assert res["cycles_rejected"] >= 1
    assert res["cycles_averaged"] >= 2
    assert res["closed_seam_mm"] < 0.05

    # Inverted arm clip rejected before retargeting
    inv_npz = _write_soma77_npz(tmp_path / "inv_distill.npz", n_frames=180, invert_arms=True)
    with pytest.raises(GateMocapQuality) as exc_inv:
        MQG.distill_multicycle_ensemble_pmbank(
            inv_npz, g_w, m_w, cal_w, foot_spec=foot_spec, clip_name="inv_walk"
        )
    assert_gate(exc_inv, "MOCAP_QUALITY", clause="mocap_quality_failed")
    assert exc_inv.value.evidence["clause"] == "mocap_quality_failed"

    # All-glitched capture (tiny threshold fails every cycle) -> raises mocap_quality_failed
    with pytest.raises(GateMocapQuality) as exc_all:
        MQG.distill_multicycle_ensemble_pmbank(
            mixed_npz, g_w, m_w, cal_w, foot_spec=foot_spec, clip_name="too_strict", max_cycle_speed_mps=0.05
        )
    assert_gate(exc_all, "MOCAP_QUALITY", clause="mocap_quality_failed")
    assert exc_all.value.evidence["clause"] == "mocap_quality_failed"


def test_ue5_optical_ensemble_distiller_happy_path_and_no_cycles_refusal(tmp_path: Path) -> None:
    glb_path = _build_rich_biped_glb(tmp_path / "warden_opt.glb")
    g_w, m_w = GMB.prepare_canonical_identity_rig_glb(glb_path, target_height_m=1.83, add_weapon_sockets=True)
    cal_w = SPC.extract_biped_rig_calibration(g_w, m_w)
    cal_w["n_palm_local"] = {"l": np.array([-1.0, 0.0, 0.0]), "r": np.array([1.0, 0.0, 0.0])}
    cal_w["u_rad_local"] = {"l": np.array([0.0, 0.0, 1.0]), "r": np.array([0.0, 0.0, 1.0])}
    foot_spec = FHS.compile_clean_3rocker_feet(g_w, m_w, hero_mesh_index=2)

    opt_glb, tpose_glb = _write_synthetic_ue5_optical_glb(
        tmp_path / "opt_walk.glb", tmp_path / "tpose.glb", n_frames=150
    )
    res = MQG.distill_ue5_optical_ensemble_pmbank(
        opt_glb, tpose_glb, g_w, m_w, cal_w, foot_spec=foot_spec, clip_name="opt_walk"
    )
    assert res["byte_len"] == 1584
    assert res["cycles_averaged"] >= 2
    assert res["closed_seam_mm"] < 0.05

    # Too-short optical clip -> mocap_no_valid_cycles
    short_glb, tpose2 = _write_synthetic_ue5_optical_glb(
        tmp_path / "opt_short.glb", tmp_path / "tpose2.glb", n_frames=16
    )
    with pytest.raises(GateMocapQuality) as exc_short:
        MQG.distill_ue5_optical_ensemble_pmbank(
            short_glb, tpose2, g_w, m_w, cal_w, foot_spec=foot_spec, clip_name="opt_short"
        )
    assert_gate(exc_short, "MOCAP_QUALITY", clause="mocap_no_valid_cycles")
    assert exc_short.value.evidence["clause"] == "mocap_no_valid_cycles"


def test_cli_mocap_gate_subcommand_ok_json_and_halt(tmp_path: Path, capsys) -> None:
    clean_npz = _write_soma77_npz(tmp_path / "cli_clean.npz", n_frames=120)
    spike_npz = _write_soma77_npz(tmp_path / "cli_spike.npz", n_frames=120, glitch_frame=50)

    rc_ok = cli.main(["mocap-gate", "check", str(clean_npz)])
    out_ok = capsys.readouterr().out
    assert rc_ok == 0
    payload = load_ok_payload(out_ok, "MOCAP_GATE_OK")
    assert payload["passed_full_clip"] is True

    rc_json = cli.main(["mocap-gate", "check", str(spike_npz), "--report-only", "--json"])
    out_json = capsys.readouterr().out
    assert rc_json == 0
    doc = json.loads(out_json)
    assert doc["passed_full_clip"] is False

    rc_halt = cli.main(["mocap-gate", "check", str(spike_npz)])
    out_halt = capsys.readouterr().out
    assert rc_halt == 2
    assert "MOCAP_GATE_HALT " in out_halt

    # Real subprocess check
    proc = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "mocap-gate", "check", str(clean_npz)],
        cwd=REPO,
        env={**__import__("os").environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert load_ok_payload(proc.stdout, "MOCAP_GATE_OK")["passed_full_clip"] is True


def test_mocap_quality_gate_refuses_pickled_object_npz_and_npy_and_accepts_bytes_joint_names(
    tmp_path: Path,
) -> None:
    # 1. Harmless .npz containing a pickled object-dtype joint_names array -> refused (CWE-502)
    pickled_npz = tmp_path / "pickled_joint_names.npz"
    np.savez(
        str(pickled_npz),
        joint_names=np.array(["Hips"], dtype=object),
        W_src=np.broadcast_to(np.eye(4, dtype=np.float32), (10, 1, 4, 4)).copy(),
        fps=np.array([30.0], dtype=np.float32),
    )
    with pytest.raises(GateMocapQuality) as exc_pkl:
        MQG.audit_soma77_mocap_quality(pickled_npz)
    assert_gate(exc_pkl, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert "allow_pickle=False" in exc_pkl.value.evidence["error"]

    # 2. Pickled object-dtype W_src array -> refused
    pickled_w = tmp_path / "pickled_w_src.npz"
    np.savez(
        str(pickled_w),
        joint_names=np.array(["Hips", "LeftFoot", "RightFoot"]),
        W_src=np.array([{"bad": 1}], dtype=object),
        fps=np.array([30.0], dtype=np.float32),
    )
    with pytest.raises(GateMocapQuality) as exc_pw:
        MQG.audit_soma77_mocap_quality(pickled_w)
    assert_gate(exc_pw, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_pw.value.evidence["clause"] == "mocap_input_unreadable"
    assert "allow_pickle=False" in exc_pw.value.evidence["error"]

    # 3. Non-archive .npy file -> refused cleanly as mocap_input_unreadable
    raw_npy = tmp_path / "not_an_archive.npy"
    np.save(str(raw_npy), np.zeros((10, 3, 4, 4), dtype=np.float32))
    with pytest.raises(GateMocapQuality) as exc_npy:
        MQG.audit_soma77_mocap_quality(raw_npy)
    assert_gate(exc_npy, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert "not a .npz archive" in exc_npy.value.evidence["error"]

    # 4. Corrupt zip header (BadZipFile) -> refused cleanly as mocap_input_unreadable
    bad_zip = tmp_path / "bad_zip.npz"
    bad_zip.write_bytes(b"PK\x03\x04corrupt")
    with pytest.raises(GateMocapQuality) as exc_zip:
        MQG.audit_soma77_mocap_quality(bad_zip)
    assert_gate(exc_zip, "MOCAP_QUALITY", clause="mocap_input_unreadable")
    assert exc_zip.value.evidence["clause"] == "mocap_input_unreadable"

    # 5. Byte-string (dtype="S16") joint_names + float32 transforms -> decoded cleanly and passes
    bytes_npz = _write_soma77_npz(
        tmp_path / "clean_s16.npz", n_frames=120, speed_mps=1.15, joint_names_dtype="S16"
    )
    rep_bytes = MQG.gate_mocap_quality(bytes_npz)
    assert rep_bytes["passed_full_clip"] is True
    assert rep_bytes["n_bad_frames"] == 0

    # 6. Real CLI subprocess refuses pickled .npz & .npy with exit 2 and accepts S16 .npz with exit 0
    env = {**__import__("os").environ, "PYTHONPATH": TOOLS}
    proc_pkl = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "mocap-gate", "check", str(pickled_npz)],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc_pkl.returncode == 2, proc_pkl.stdout + proc_pkl.stderr
    halt_lines = [ln for ln in proc_pkl.stdout.splitlines() if ln.startswith("MOCAP_GATE_HALT ")]
    assert len(halt_lines) == 1, proc_pkl.stdout
    halt_doc = json.loads(halt_lines[0][len("MOCAP_GATE_HALT ") :])
    assert halt_doc["gate"] == "MOCAP_QUALITY"
    assert halt_doc["evidence"]["clause"] == "mocap_input_unreadable"

    proc_npy = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "mocap-gate", "check", str(raw_npy)],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc_npy.returncode == 2, proc_npy.stdout + proc_npy.stderr
    halt_npy_lines = [ln for ln in proc_npy.stdout.splitlines() if ln.startswith("MOCAP_GATE_HALT ")]
    assert len(halt_npy_lines) == 1, proc_npy.stdout
    assert json.loads(halt_npy_lines[0][len("MOCAP_GATE_HALT ") :])["evidence"]["clause"] == "mocap_input_unreadable"

    proc_s16 = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "mocap-gate", "check", str(bytes_npz)],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc_s16.returncode == 0, proc_s16.stdout + proc_s16.stderr
    assert load_ok_payload(proc_s16.stdout, "MOCAP_GATE_OK")["passed_full_clip"] is True
