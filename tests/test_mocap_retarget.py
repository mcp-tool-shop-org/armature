"""Tests for armature_core.mocap_retarget and lift_solve CMU retarget preset."""

from __future__ import annotations

import math

import numpy as np
import pytest

from blender_stub import load_tool
from armature_core import mocap_retarget as MR
from armature_core.errors import ArmatureError


def test_lift_solve_exposes_cmu_bone_map_preset() -> None:
    mod = load_tool("lift_solve.py")
    assert "cmu" in mod.BONE_MAP_PRESETS
    m, meta = mod.resolve_bone_map("cmu")
    assert m["hips"] == "Hips"
    assert m["chest"] == "Spine1"
    assert m["shoulder.L"] == "LeftArm"
    assert m["hip.L"] == "LeftUpLeg"
    assert meta["preset"] == "cmu"
    assert len(meta["preset_sha256"]) == 64


def test_cmu_starter_catalog_is_100_pct_commercially_permissive() -> None:
    assert len(MR.CMU_STARTER_CATALOG) >= 4
    for clip_id, entry in MR.CMU_STARTER_CATALOG.items():
        assert entry["commercial_use_allowed"] is True, clip_id
        ev = MR.validate_mocap_license(str(entry["license"]), commercial_only=True)
        assert ev["commercial_use_allowed"] is True


def test_validate_mocap_license_refuses_empty_and_nc_sources() -> None:
    with pytest.raises(ArmatureError) as exc_empty:
        MR.validate_mocap_license("   ")
    assert exc_empty.value.evidence["clause"] == "mocap_licence_row_empty"

    for bad in ("LAFAN1-CC-BY-NC-ND-4.0", "AMASS-SMPL", "HumanML3D", "CC-BY-NC-4.0"):
        with pytest.raises(ArmatureError) as exc_nc:
            MR.validate_mocap_license(bad, commercial_only=True)
        assert exc_nc.value.evidence["clause"] == "mocap_licence_non_commercial"


def test_chord_compensated_leg_retarget_eliminates_cmu_20deg_astance_scissoring() -> None:
    """CMU BVH LeftUpLeg rests at 20 deg outward A-stance (0.342, 0, -0.940) and adducts
    -20 deg to vertical (0, 0, -1) during stance. A vertical UniRig thigh (0, 0, -1)
    must land on vertical (0, 0, -1), NEVER scissored -20 deg across the midline!"""
    u_cmu_rest = np.array([math.sin(math.radians(20.0)), 0.0, -math.cos(math.radians(20.0))])
    u_tgt_rest = np.array([0.0, 0.0, -1.0])
    # CMU actor adducts LeftUpLeg -20 deg back to straight vertical (0, 0, -1)
    dR_cmu = MR.axis_angle_mat3((0.0, 1.0, 0.0), math.radians(+20.0))
    u_cmu_posed = dR_cmu @ u_cmu_rest
    assert np.allclose(u_cmu_posed, [0.0, 0.0, -1.0], atol=1e-6)

    dR_tgt = MR.retarget_limb_world_delta(dR_cmu, u_cmu_rest, u_tgt_rest)
    u_tgt_posed = dR_tgt @ u_tgt_rest
    assert np.allclose(u_tgt_posed, u_cmu_posed, atol=1e-6)


def test_conjugate_basis_to_world_converts_arbitrary_bone_roll_to_world_axes() -> None:
    """A 30 deg local pitch on a 90 deg rolled BVH bone becomes the exact world rotation."""
    B_src = MR.axis_angle_mat3((0.0, 0.0, 1.0), math.radians(90.0))
    # Rotate +30 deg around local X (which points along world +Y!)
    M_local = MR.axis_angle_mat3((1.0, 0.0, 0.0), math.radians(30.0))
    R_w = MR.conjugate_basis_to_world(B_src, M_local)
    expected_w = MR.axis_angle_mat3((0.0, 1.0, 0.0), math.radians(30.0))
    assert np.allclose(R_w, expected_w, atol=1e-7)


def test_retarget_unirig_arm_chain_preserves_zero_coronal_buckle() -> None:
    """Zig-zag UniRig upper_arm (24 deg) -> forearm (17.8 deg) lowers and swings with 0.000 deg buckle."""
    u_fa_tgt_rest = np.array([math.sin(math.radians(17.8)), -0.10, -math.cos(math.radians(17.8))])
    n_palm_rest = np.array([-0.96, 0.25, -0.12])
    # Live mocap actor arm swinging +18 deg forward with 24 deg elbow flexion
    u_ua_src = np.array([math.sin(math.radians(13.0)), -0.30, -0.94])
    u_fa_src = np.array([math.sin(math.radians(12.0)), -0.62, -0.77])

    res = MR.retarget_unirig_arm_chain(
        side_sign=+1.0,
        alpha_sw_rest_deg=34.9,
        beta_sw_rest_deg=9.6,
        visual_elbow_rest_deg=17.5,
        u_forearm_tgt_rest=u_fa_tgt_rest,
        n_palm_tgt_rest=n_palm_rest,
        u_ua_src_posed=u_ua_src,
        u_fa_src_posed=u_fa_src,
        L_ua_src=0.28,
        L_fa_src=0.25,
        min_corridor_alpha_deg=15.0,
    )
    assert res["elbow_coronal_buckle_deg"] < 1e-4
    n_palm_posed = res["R_hand"] @ (n_palm_rest / np.linalg.norm(n_palm_rest))
    assert float(np.dot(n_palm_posed, [-1.0, 0.0, 0.0])) > 0.85


def test_recenter_clip_horizon_removes_lab_floor_stare_and_keeps_dynamic_motion() -> None:
    """An actor staring +18 deg down at force-plates is centered to +1.8 deg while dynamic nod survives."""
    frames = [
        MR.axis_angle_mat3((1.0, 0.0, 0.0), math.radians(18.0 + 2.0 * math.sin(k * 0.5)))
        for k in range(16)
    ]
    centered = MR.recenter_clip_horizon_deltas(frames, target_mean_pitch_deg=1.8, damping=0.80)
    assert len(centered) == 16
    # Forward gaze vector (0, -1, 0) under centered mean should look ~1.8 deg down (-Z slightly negative), not -18 deg!
    gaze_vecs = np.array([R @ np.array([0.0, -1.0, 0.0]) for R in centered])
    mean_pitch_deg = math.degrees(math.asin(float(-gaze_vecs[:, 2].mean())))
    assert 1.2 <= mean_pitch_deg <= 2.4
    # Dynamic nod variance is preserved (not frozen neckbrace!)
    assert float(np.ptp(gaze_vecs[:, 2])) > 0.02


def test_retarget_unirig_leg_chain_eliminates_sideways_ankle_and_knee_break() -> None:
    """Even when a mocap actor's foot marker rolls 35 deg sideways and adducts across midline,
    retarget_unirig_leg_chain guarantees 0.000 deg out-of-plane knee/ankle buckle on rigid greaves & boots!"""
    # Simulated mocap mid-swing with noisy inward thigh adduction and 35 deg sideways rolled foot vector
    u_th_src = np.array([-0.18, -0.42, -0.89])
    u_sh_src = np.array([+0.12, +0.28, -0.95])
    u_ft_src = np.array([-0.55, -0.75, -0.36])

    sol = MR.retarget_unirig_leg_chain(
        side_sign=+1.0,
        u_ua_or_thigh_src_posed=u_th_src,
        u_shin_src_posed=u_sh_src,
        u_foot_src_posed=u_ft_src,
        src_thigh_cor_mean_deg=2.0,
        src_foot_flat_pitch_deg=-12.7,
    )
    assert sol["knee_coronal_buckle_deg"] < 1e-4
    assert sol["ankle_coronal_buckle_deg"] < 1e-4
    ang = sol["canonical_angles_deg"]
    assert ang["knee_flex_deg"] > 20.0
    assert -24.0 <= ang["ankle_rel_pitch_deg"] <= 22.0


def test_stabilize_masculine_pelvis_damps_catwalk_hip_pop() -> None:
    """Runway +/-14 deg coronal hip list is damped >60% while keeping smooth 120 Hz dynamic cadence."""
    frames = [
        MR.axis_angle_mat3((0.0, 1.0, 0.0), math.radians(14.0 * math.sin(k * 0.4)))
        for k in range(20)
    ]
    stab = MR.stabilize_masculine_pelvis_deltas(frames, coronal_list_scale=0.35)
    up_vecs = np.array([R @ np.array([0.0, 0.0, 1.0]) for R in stab])
    max_lat_tilt_deg = math.degrees(math.asin(float(np.abs(up_vecs[:, 0]).max())))
    assert max_lat_tilt_deg < 5.5
    assert float(np.ptp(up_vecs[:, 0])) > 0.03


def test_all_remaining_mocap_retarget_refusal_clauses() -> None:
    with pytest.raises(ArmatureError) as e1:
        MR.normalize_vec3([1.0, 2.0], "bad2")  # type: ignore[arg-type]
    assert e1.value.evidence["clause"] == "mocap_vec3_bad_shape"

    with pytest.raises(ArmatureError) as e2:
        MR.normalize_vec3([1.0, float("nan"), 0.0], "nanv")
    assert e2.value.evidence["clause"] == "mocap_vec3_non_finite"

    with pytest.raises(ArmatureError) as e3:
        MR.normalize_vec3([0.0, 0.0, 0.0], "zerov")
    assert e3.value.evidence["clause"] == "mocap_degenerate_direction"

    with pytest.raises(ArmatureError) as e4:
        MR.axis_angle_mat3([1.0, 0.0, 0.0], float("inf"))
    assert e4.value.evidence["clause"] == "mocap_angle_non_finite"

    with pytest.raises(ArmatureError) as e5:
        MR.conjugate_basis_to_world([[1.0, 0.0], [0.0, 1.0]], np.eye(3))  # type: ignore[arg-type]
    assert e5.value.evidence["clause"] == "mocap_mat3_invalid"

    with pytest.raises(ArmatureError) as e6:
        MR.recenter_clip_horizon_deltas([])
    assert e6.value.evidence["clause"] == "mocap_horizon_empty_frames"
