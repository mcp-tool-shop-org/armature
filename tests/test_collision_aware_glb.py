# SPDX-License-Identifier: MIT
"""Unit and real-GLB integration tests for v10 self_collision_ik.py and garment_sim.py."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from tools.armature_core import garment_sim as GS
from tools.armature_core import gltf_multiclip_baker as GMB
from tools.armature_core import mocap_glb_retarget as MGR
from tools.armature_core import self_collision_ik as SCI
from tools.armature_core import sprint86_pose_compiler as SPC


WARDEN_GLB = Path(
    r"E:\AI\training\facet_scratch\charter_lanes_v11\sprint86_graduation\warden_hero_sprint86_multiclip.glb"
)


def test_cubic_hermite_push_is_c1_and_localized() -> None:
    target = 0.105
    margin = 0.024
    assert SCI.cubic_hermite_push_magnitude(target + margin + 0.01, target, margin) == 0.0
    assert SCI.cubic_hermite_push_magnitude(target + margin, target, margin) == 0.0
    p_mid = SCI.cubic_hermite_push_magnitude(target + 0.5 * margin, target, margin)
    p_edge = SCI.cubic_hermite_push_magnitude(target, target, margin)
    p_deep = SCI.cubic_hermite_push_magnitude(target - 0.05, target, margin)
    assert 0.0 < p_mid < p_edge < p_deep
    assert p_deep > 0.05


def test_c2_upper_envelope_box_qp_never_dips_below_lower_bound() -> None:
    F = 60
    lb = np.zeros(F, dtype=np.float64)
    # Noisy cKDTree facet-hopping peaks across frames 25..31
    lb[25:32] = np.array([0.08, 0.01, 0.10, 0.02, 0.09, 0.01, 0.07])
    for cyc in (True, False):
        sol = SCI.solve_c2_upper_envelope_box_qp(lb, cyclic=cyc, upper_cap=0.30)
        assert np.all(sol >= lb - 1e-12)
        if cyc:
            assert math.isclose(float(sol[0]), float(sol[-1]), abs_tol=1e-9)
        raw_acc = float(np.max(np.abs(np.diff(lb, n=2))))
        sm_acc = float(np.max(np.abs(np.diff(sol, n=2))))
        assert sm_acc < 0.15 * raw_acc, f"cyclic={cyc}: sm_acc={sm_acc:.4f} vs raw_acc={raw_acc:.4f}"


def test_swing_twist_continuous_unwrapping_across_180_branch_cut() -> None:
    u = np.array([0.0, -1.0, 0.0], dtype=np.float64)
    angs_deg = np.linspace(110.0, 220.0, 25)
    R_seq = np.stack([MGR._axis_angle_mat3(u, math.radians(float(a))) for a in angs_deg], axis=0)
    unwrapped = SCI._swing_twist_unwrap_series(R_seq, u, cyclic=False)
    assert np.allclose(np.degrees(unwrapped), angs_deg, atol=1e-4)
    # Scaling by +0.7 has ZERO 252-deg branch-cut snap!
    scaled = 0.7 * np.degrees(unwrapped)
    assert float(np.max(np.abs(np.diff(scaled)))) < 5.0

    # Overhead Ochs 180-deg SWING crossing (cos(sigma/2) flips sign while twist stays small ~15 deg!)
    # MUST NOT inject a fake +-360 deg winding offset!
    v_perp = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    sigmas = np.concatenate([np.linspace(20.0, 205.0, 20), np.linspace(205.0, 40.0, 20)])
    taus = 15.0 * np.sin(np.linspace(0.0, math.pi, 40))
    R_ochs = np.stack(
        [MGR._axis_angle_mat3(v_perp, math.radians(float(sg))) @ MGR._axis_angle_mat3(u, math.radians(float(tw))) for sg, tw in zip(sigmas, taus)],
        axis=0,
    )
    unwrapped_ochs = np.degrees(SCI._swing_twist_unwrap_series(R_ochs, u, cyclic=False))
    assert float(np.max(np.abs(unwrapped_ochs))) < 20.0, f"Fake 360-deg Ochs wind-up: max={np.max(np.abs(unwrapped_ochs)):.1f} deg"


@pytest.mark.skipif(not WARDEN_GLB.exists(), reason="Local Warden hero GLB not mounted")
def test_warden_v10_parallel_twist_dp_swivel_outer_shell_ckdtree_and_coat_yield() -> None:
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        WARDEN_GLB, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)
    ni0 = {n: i for i, n in enumerate(meta["joint_names"])}
    wb0 = [m.copy() for m in cal["world_bind_matrices"]]
    verts_orig, j0_orig, w0_orig = SCI._read_mesh_positions_joints(gltf, mesh_index=2)

    # 1. Compile 4 parallel leaf arm twist bones + 24-bone radial coat grid
    j_before = len(meta["joint_names"])
    tw_spec = SCI.compile_parallel_arm_twist_bones(gltf, meta, cal, hero_mesh_index=2)
    assert len(meta["joint_names"]) == j_before + 4
    assert tw_spec.reweighted_upper_arm_verts > 4000
    assert tw_spec.reweighted_forearm_verts > 4000

    # Verify locked-clip 0.000000 mm vertex parity across ALL 358k vertices under posed arms when twist leaves hold identity!
    verts_tw, j0_tw, w0_tw = SCI._read_mesh_positions_joints(gltf, mesh_index=2)
    J_tw = len(meta["joint_names"])
    wb_tw = cal["world_bind_matrices"]
    G_pose_orig = np.stack(wb0, axis=0)[None].copy()
    R_test = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-38.0))
    p_sh_l = wb0[ni0["upper_arm_l"]][:3, 3]
    for nm in ("upper_arm_l", "forearm_l", "hand_l"):
        ji = ni0[nm]
        G_pose_orig[0, ji, :3, :3] = R_test @ wb0[ji][:3, :3]
        G_pose_orig[0, ji, :3, 3] = p_sh_l + R_test @ (wb0[ji][:3, 3] - p_sh_l)
    G_pose_tw = SCI.expand_clip_for_appended_leaves(G_pose_orig, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_pose_tw, meta, cal, tw_spec, locked_identity=True)

    def _lbs_frame(G1: np.ndarray, wbs: list[np.ndarray], j_arr: np.ndarray, w_arr: np.ndarray) -> np.ndarray:
        M = np.stack([G1[k] @ np.linalg.inv(wbs[k]) for k in range(len(wbs))], axis=0)
        vh = np.concatenate([verts_orig, np.ones((len(verts_orig), 1))], axis=1)
        out = np.zeros_like(verts_orig)
        for s_k in range(4):
            out += w_arr[:, s_k : s_k + 1] * np.einsum("nij,nj->ni", M[j_arr[:, s_k], :3, :], vh)
        return out

    p_orig_lbs = _lbs_frame(G_pose_orig[0], wb0, j0_orig, w0_orig)
    p_tw_lbs = _lbs_frame(G_pose_tw[0], wb_tw, j0_tw, w0_tw)
    max_locked_drift_mm = float(np.max(np.linalg.norm(p_tw_lbs - p_orig_lbs, axis=1))) * 1000.0
    assert max_locked_drift_mm < 1e-3, f"Locked-clip parity drifted {max_locked_drift_mm:.6f} mm!"

    # 2. Verify opposite-sign driving law (-0.5 * theta_sh on upper_arm_twist, +0.7 * theta_wr on forearm_twist)
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    G_tw_test = np.broadcast_to(np.stack(wb_tw, axis=0)[None], (12, J_tw, 4, 4)).copy()
    u_ua_w = MGR._unit(wb_tw[ni["forearm_r"]][:3, 3] - wb_tw[ni["upper_arm_r"]][:3, 3])
    u_fa_w = MGR._unit(wb_tw[ni["hand_r"]][:3, 3] - wb_tw[ni["forearm_r"]][:3, 3])
    # Twist upper_arm_r by +60 deg around its bone axis, keep forearm_r 1-DOF untwisted, twist hand_r by +80 deg!
    for f in range(12):
        s_f = f / 11.0
        R_sh60 = MGR._axis_angle_mat3(u_ua_w, math.radians(60.0 * s_f))
        G_tw_test[f, ni["upper_arm_r"], :3, :3] = R_sh60 @ wb_tw[ni["upper_arm_r"]][:3, :3]
        # 1-DOF forearm follows upper_arm swing/twist cleanly (0 deg elbow axial delta!)
        G_tw_test[f, ni["forearm_r"], :3, :3] = R_sh60 @ wb_tw[ni["forearm_r"]][:3, :3]
        u_fa_live = R_sh60 @ u_fa_w
        R_wr80 = MGR._axis_angle_mat3(u_fa_live, math.radians(80.0 * s_f))
        G_tw_test[f, ni["hand_r"], :3, :3] = R_wr80 @ R_sh60 @ wb_tw[ni["hand_r"]][:3, :3]

    tw_diag = SCI.drive_parallel_arm_twist_leaves(G_tw_test, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    assert tw_diag["elbow_hinge_max_deg"]["r"] < 0.2
    assert math.isclose(tw_diag["upper_arm_half_max_deg"]["r"], 30.0, abs_tol=0.3)
    assert math.isclose(tw_diag["wrist_residual_max_deg"]["r"], 24.0, abs_tol=0.3)
    # Check net world twist on upper_arm_twist_r is +30 deg (NOT +90 deg double-twist!)
    R_leaf_ua_d = G_tw_test[-1, ni["upper_arm_twist_r"], :3, :3] @ wb_tw[ni["upper_arm_twist_r"]][:3, :3].T
    q_leaf_ua = SCI.SFI.rotmat_to_quat_xyzw(R_leaf_ua_d)
    net_ua_deg = math.degrees(2.0 * math.atan2(float(np.dot(q_leaf_ua[:3], u_ua_w)), float(q_leaf_ua[3])))
    assert math.isclose(net_ua_deg, +30.0, abs_tol=0.5), f"Double-twist trap! Expected +30 deg, got {net_ua_deg:.2f} deg"

    # 3. Compile 24-bone radial coat grid + build OuterShellClearanceCache & test deep (-29 mm) coat penetration!
    grid = GS.compile_radial_coat_grid(gltf, meta, cal, hero_mesh_index=2, n_chains=8, n_rings=3)
    cache = SCI.build_outer_shell_clearance_cache(gltf, meta, cal, hero_mesh_index=2, seam_mask_dist_m=0.080)
    assert cache.inner_lining_filtered_count > 5000  # Filtered inner coat lining & covered trouser cavity!

    # Place left hand 29 mm INSIDE the outer red coat wall at y=0.78 m -> MUST report NEGATIVE clearance (~-25..-35 mm),
    # NEVER +13..+15 mm false-clear from inner lining!
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    G_pen = np.broadcast_to(np.stack(wb, axis=0)[None], (4, len(wb), 4, 4)).copy()
    p_hd_bind = wb[ni["hand_l"]][:3, 3]
    shift_in = np.array([0.195 - p_hd_bind[0], 0.78 - p_hd_bind[1], 0.04 - p_hd_bind[2]], dtype=np.float64)
    for fnm in meta["joint_names"]:
        if fnm == "hand_l" or fnm.startswith("finger_l_"):
            G_pen[:, ni[fnm], :3, 3] += shift_in[None, :]
    clr_pen = SCI.evaluate_outer_shell_mesh_clearance(G_pen, meta, cache, frame_step=1)
    assert clr_pen["min_clr_l_mm"] < -15.0, f"Inner-lining false-clear! Expected < -15 mm, got {clr_pen['min_clr_l_mm']} mm"
    assert int(clr_pen["pen_cnt_l_per_frame"][0]) > 100

    # 4. Verify Whole-Clip Viterbi DP swivel holds frame-to-frame velocity <= 1.0 deg/frame and 0.00 deg elbow twist!
    F_dp = 30
    arm_bind = SCI.extract_bind_elbow_hinge_axes(wb, ni)
    p_sh_seq = np.repeat(wb[ni["upper_arm_r"]][:3, 3][None, :], F_dp, axis=0)
    R_cl_seq = np.repeat(wb[ni["clavicle_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_ch_seq = np.repeat(wb[ni["chest"]][:3, 3][None, :], F_dp, axis=0)
    R_ch_seq = np.repeat(wb[ni["chest"]][:3, :3][None, :, :], F_dp, axis=0)
    t_u = np.linspace(0.0, 1.0, F_dp)
    p_wr_seq = p_sh_seq + np.column_stack([0.18 - 0.24 * t_u, -0.18 + 0.10 * np.sin(math.pi * t_u), 0.34 * np.ones(F_dp)])
    R_hd_seq = np.repeat(wb[ni["hand_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_hint_seq = p_sh_seq + np.array([-0.22, -0.22, 0.08])[None, :]
    dp_res = SCI.solve_single_arm_swivel_dp(
        wb, ni, arm_bind, "r", R_cl_seq, p_sh_seq, p_wr_seq, R_hd_seq, p_ch_seq, R_ch_seq, p_hint_seq,
        max_step_deg_per_frame=1.0,
    )
    assert dp_res["max_swivel_vel_deg_per_frame"] <= 1.001


@pytest.mark.skipif(not WARDEN_GLB.exists(), reason="Local Warden hero GLB not mounted")
def test_warden_v11_wrist_cone_bracer_purification_relaxed_hands_clavicle_and_roundtrip_gate(
    tmp_path: Path,
) -> None:
    from tools.armature_core import grasp as G

    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        WARDEN_GLB, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)
    tw_spec = SCI.compile_parallel_arm_twist_bones(gltf, meta, cal, hero_mesh_index=2)
    coat_grid = GS.compile_radial_coat_grid(gltf, meta, cal, hero_mesh_index=2, n_chains=8, n_rings=3)
    piv_info = SCI.relocate_wrist_pivots_to_bracer_cuff_mouth(gltf, meta, cal, distal_factor=1.18)
    assert 30.0 <= piv_info["wrist_pivot_distal_shift_mm"]["l"] <= 48.0
    assert 30.0 <= piv_info["wrist_pivot_distal_shift_mm"]["r"] <= 48.0

    purify = SCI.purify_bracer_and_pauldron_weights_v11(gltf, meta, cal, tw_spec, hero_mesh_index=2)
    assert purify.steel_hand_contamination_max == 0.0
    assert purify.ibm_max_residual <= 8.6e-7
    assert purify.rest_lbs_max_err_m <= 1e-5
    assert int(np.sum(purify.steel_bracer_mask)) >= 12000
    assert int(np.sum(purify.steel_pauldron_mask)) >= 2000

    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    anat = SCI.build_anatomical_wrist_bases_v11(wb, ni, cal)

    # §8.3 Verify exact analytic wrist swing-twist decomposition against pure flexion, deviation, and twist
    for side in ("l", "r"):
        B = anat[side]["B"]
        R_fa0 = wb[ni[f"forearm_{side}"]][:3, :3]
        R_hd0 = wb[ni[f"hand_{side}"]][:3, :3]

        # Pure +21 deg flexion around b_flex (col 0)
        Q_flex = B @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(21.0)) @ B.T
        wc_flex = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_flex, anat[side])
        assert math.isclose(wc_flex["theta_flex_deg"], 21.0, abs_tol=0.15)
        assert abs(wc_flex["theta_dev_deg"]) < 0.15
        assert abs(wc_flex["theta_wr_deg"]) < 0.15
        assert wc_flex["eta_w"] < 1.0

        # Pure +14 deg deviation around b_dev (col 2)
        Q_dev = B @ MGR._axis_angle_mat3((0.0, 0.0, 1.0), math.radians(14.0)) @ B.T
        wc_dev = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_dev, anat[side])
        assert math.isclose(wc_dev["theta_dev_deg"], 14.0, abs_tol=0.15)
        assert abs(wc_dev["theta_flex_deg"]) < 0.15
        assert abs(wc_dev["theta_wr_deg"]) < 0.15
        assert wc_dev["eta_w"] < 1.0

        # Pure +48 deg axial pronation/supination around b_twist (col 1) -> 0 deg swing!
        Q_tw = B @ MGR._axis_angle_mat3((0.0, 1.0, 0.0), math.radians(48.0)) @ B.T
        wc_tw = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_tw, anat[side])
        assert math.isclose(wc_tw["theta_wr_deg"], 48.0, abs_tol=0.15)
        assert wc_tw["theta_swing_deg"] < 0.15
        assert wc_tw["eta_w"] < 1e-3

    # §5.1 Verify E03 relaxed standing hand points palm medially & slightly rearward (NOT supinated palm-up!)
    R_ch_live = wb[ni["chest"]][:3, :3]
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        R_h_stand = SCI.compute_relaxed_standing_hand_v11(side, R_ch_live, wb, ni, cal, pronation_rear_deg=18.0)
        n_palm_w = (R_h_stand @ wb[ni[f"hand_{side}"]][:3, :3].T) @ (
            wb[ni[f"hand_{side}"]][:3, :3] @ np.asarray(cal["n_palm_local"][side], dtype=np.float64)
        )
        assert float(np.dot(n_palm_w, np.array([-sgn, 0.0, 0.0]))) > 0.90  # Strongly medial!
        assert float(n_palm_w[2]) < -0.20  # Slightly rearward (-Z), NEVER forward/upward scoop!
        assert abs(float(n_palm_w[1])) < 0.10

    # §6.1 Verify R01 scapulohumeral clavicle driver produces ~9-11 deg organic shoulder follow for 38 deg arm swing
    F = 10
    J = len(wb)
    G_jog = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
    arm_bind = SCI.extract_bind_elbow_hinge_axes(wb, ni)
    for f in range(F):
        ang = math.radians(38.0 * math.sin(math.pi * f / (F - 1)))
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            p_sh = wb[ni[f"upper_arm_{side}"]][:3, 3]
            R_sw = MGR._axis_angle_mat3((1.0, 0.0, 0.0), -ang if side == "l" else ang) @ MGR._axis_angle_mat3(
                (0.0, 0.0, 1.0), sgn * math.radians(14.0)
            )
            p_el = p_sh + R_sw @ (wb[ni[f"forearm_{side}"]][:3, 3] - p_sh)
            R_el = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-55.0))
            p_wr = p_el + (R_sw @ R_el) @ (wb[ni[f"hand_{side}"]][:3, 3] - wb[ni[f"forearm_{side}"]][:3, 3])
            sol = SCI.solve_anatomical_arm_ik(wb, ni, arm_bind, side, p_sh, p_wr, p_el - np.array([0.0, 0.05, 0.15]))
            G_jog[f, ni[f"upper_arm_{side}"], :3, :3] = sol["R_ua_w"]
            G_jog[f, ni[f"forearm_{side}"], :3, :3], G_jog[f, ni[f"forearm_{side}"], :3, 3] = sol["R_fa_w"], sol["p_el"]
            G_jog[f, ni[f"hand_{side}"], :3, :3], G_jog[f, ni[f"hand_{side}"], :3, 3] = sol["R_hd_w"], sol["p_wr"]
            R_hd_d = sol["R_hd_w"] @ wb[ni[f"hand_{side}"]][:3, :3].T
            for fnm in meta["joint_names"]:
                if fnm.startswith(f"finger_{side}_"):
                    jf = ni[fnm]
                    G_jog[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    G_jog[f, jf, :3, 3] = sol["p_wr"] + R_hd_d @ (wb[jf][:3, 3] - wb[ni[f"hand_{side}"]][:3, 3])

    clav_peaks = SCI.apply_scapulohumeral_clavicle_follow_v11(G_jog, meta, cal, kappa_follow=0.27)
    assert 7.0 <= clav_peaks["l"] <= 14.0
    assert 7.0 <= clav_peaks["r"] <= 14.0
    SCI.apply_bind_relative_finger_cascade_v11(G_jog, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_jog, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    G_jog, _ = GS.simulate_verlet_coat_grid(G_jog, meta, cal, coat_grid, dt=1.0 / 60.0, substeps=2)

    outer_cache = SCI.build_outer_shell_clearance_cache(gltf, meta, cal, hero_mesh_index=2, seam_mask_dist_m=0.080)
    clr = SCI.evaluate_outer_shell_mesh_clearance(G_jog, meta, outer_cache, frame_step=1)
    if clr["min_clr_l_mm"] < 12.0 or clr["min_clr_r_mm"] < 12.0:
        dp_l = np.tile(np.array([+0.045, 0.0, +0.025], dtype=np.float64), (F, 1))
        dp_r = np.tile(np.array([-0.045, 0.0, +0.025], dtype=np.float64), (F, 1))
        SCI.apply_smooth_3d_wrist_clearance_ik(
            G_jog, meta, cal, "l", dp_l, carry_hand_with_forearm=True, min_elbow_flex_deg=14.0
        )
        SCI.apply_smooth_3d_wrist_clearance_ik(
            G_jog, meta, cal, "r", dp_r, carry_hand_with_forearm=True, min_elbow_flex_deg=14.0
        )
        SCI.drive_parallel_arm_twist_leaves(G_jog, meta, cal, tw_spec, cyclic=False, locked_identity=False)

    for snm, hnm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
        if snm in ni and hnm in ni:
            G_jog[:, ni[snm]] = G_jog[:, ni[hnm]]

    # §7.1 Round-trip serialized GLB positive pass + negative control refusal check!
    jnodes = list(meta["joint_node_ids"])
    T_loc, R_loc = GMB.world_poses_to_local_trs(G_jog, jnodes, meta["parent_of"])
    good_glb = tmp_path / "warden_v11_positive.glb"
    GMB.bake_multiclip_glb(
        gltf,
        good_glb,
        jnodes,
        {"jog_valid": {"R_local": R_loc, "translations": {ni["hips"]: T_loc[:, ni["hips"]]}}},
    )
    rep = SCI.audit_v11_serialized_glb_roundtrip(good_glb, meta, cal, tw_spec, purify, outer_cache)
    assert rep["passed"] is True
    assert rep["clips"]["jog_valid"]["armor_plate_strain_max"] <= 1.001
    assert rep["clips"]["jog_valid"]["arm_edge_stretch_p999"] <= 1.35
    assert rep["clips"]["jog_valid"]["arm_edge_stretch_max"] <= 1.45

    # Negative control A: stale twist leaf track -> MUST refuse with twist_leaf_driving_mismatch!
    G_bad = G_jog.copy()
    B_r = anat["r"]["B"]
    Q_broken = B_r @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(68.0)) @ B_r.T
    G_bad[4, ni["hand_r"], :3, :3] = G_bad[4, ni["hand_r"], :3, :3] @ Q_broken
    T_bad, R_bad = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_leaf_glb = tmp_path / "warden_v11_stale_leaf.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_leaf_glb,
        jnodes,
        {"jog_stale_leaf": {"R_local": R_bad, "translations": {ni["hips"]: T_bad[:, ni["hips"]]}}},
    )
    with pytest.raises(G.GraspError, match="deviated .* from driving law"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_leaf_glb, meta, cal, tw_spec, purify, outer_cache)

    # Negative control B: legal twist leaves + illegal 68-deg broken wrist flex -> MUST refuse with wrist_swing_cone!
    SCI.drive_parallel_arm_twist_leaves(G_bad, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    T_bad2, R_bad2 = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_glb = tmp_path / "warden_v11_broken_wrist.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_glb,
        jnodes,
        {"jog_broken_wrist": {"R_local": R_bad2, "translations": {ni["hips"]: T_bad2[:, ni["hips"]]}}},
    )
    with pytest.raises(G.GraspError, match="exceeded HEMA wrist ellipse"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_glb, meta, cal, tw_spec, purify, outer_cache)

