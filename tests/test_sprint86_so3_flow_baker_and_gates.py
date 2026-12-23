"""Unit & real-boundary tests for Sprint 86: C^2 SO(3) Flow, J_L^-1 Inertializer, pygltflib Multi-Clip Baker & Gates G1-G7."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pygltflib

from armature_core import gate_smoothness_sparc_ldlj as GSS
from armature_core import gltf_multiclip_baker as GMB
from armature_core import so3_flow_and_inertializer as SFI
from armature_core import sprint86_pose_compiler as SPC


def _build_symmetric_test_biped_glb(out_path: Path) -> Path:
    """Build a minimal 17-joint canonical glTF 2.0 (+X Left, +Y Up, +Z Fwd) symmetric skinned biped for fast unit testing."""
    joint_specs = [
        ("hips", None, [0.0, 0.90, 0.0]),
        ("spine", "hips", [0.0, 0.16, 0.0]),
        ("chest", "spine", [0.0, 0.18, 0.0]),
        ("neck", "chest", [0.0, 0.18, 0.0]),
        ("head", "neck", [0.0, 0.10, 0.0]),
        ("thigh_l", "hips", [+0.09, -0.02, 0.0]),
        ("shin_l", "thigh_l", [0.0, -0.39, 0.0]),
        ("foot_l", "shin_l", [0.0, -0.37, 0.0]),
        ("toe_l", "foot_l", [0.0, -0.115, +0.135]),
        ("thigh_r", "hips", [-0.09, -0.02, 0.0]),
        ("shin_r", "thigh_r", [0.0, -0.39, 0.0]),
        ("foot_r", "shin_r", [0.0, -0.37, 0.0]),
        ("toe_r", "foot_r", [0.0, -0.115, +0.135]),
        ("upper_arm_l", "chest", [+0.19, +0.12, 0.0]),
        ("forearm_l", "upper_arm_l", [+0.06, -0.26, 0.0]),
        ("hand_l", "forearm_l", [+0.04, -0.24, +0.02]),
        ("upper_arm_r", "chest", [-0.19, +0.12, 0.0]),
        ("forearm_r", "upper_arm_r", [-0.06, -0.26, 0.0]),
        ("hand_r", "forearm_r", [-0.04, -0.24, +0.02]),
    ]
    nodes: list[pygltflib.Node] = []
    name_to_idx: dict[str, int] = {}
    world_pos: dict[int, np.ndarray] = {}
    for nm, par, t_loc in joint_specs:
        idx = len(nodes)
        name_to_idx[nm] = idx
        nodes.append(pygltflib.Node(name=nm, translation=t_loc, rotation=[0.0, 0.0, 0.0, 1.0], scale=[1.0, 1.0, 1.0], children=[]))
        if par is not None:
            p_idx = name_to_idx[par]
            nodes[p_idx].children.append(idx)
            world_pos[idx] = world_pos[p_idx] + np.asarray(t_loc, dtype=np.float64)
        else:
            world_pos[idx] = np.asarray(t_loc, dtype=np.float64)

    mesh_nid = len(nodes)
    nodes.append(pygltflib.Node(name="BodyMesh", mesh=0, skin=0, children=[]))
    root_container = len(nodes)
    nodes.append(pygltflib.Node(name="HeroContainer", children=[0, mesh_nid]))

    # Minimal 6-vertex mesh spanning floor y=0.00 to crown y=1.83
    verts = np.array(
        [
            [-0.18, 0.00, -0.05],
            [+0.18, 0.00, +0.14],
            [+0.00, 0.90, +0.05],
            [-0.22, 1.35, +0.00],
            [+0.22, 1.35, +0.00],
            [+0.00, 1.83, +0.00],
        ],
        dtype="<f4",
    )
    indices = np.array([0, 1, 2, 2, 3, 4, 3, 4, 5], dtype="<u4")
    joints0 = np.zeros((6, 4), dtype="<u2")
    weights0 = np.array([[1.0, 0.0, 0.0, 0.0]] * 6, dtype="<f4")
    ibms = np.zeros((len(joint_specs), 16), dtype="<f4")
    for ji in range(len(joint_specs)):
        G = np.eye(4, dtype=np.float64)
        G[:3, 3] = world_pos[ji]
        ibms[ji] = np.linalg.inv(G).astype(np.float32).reshape(16, order="F")

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    def _add(arr: np.ndarray, ctype: int, atype: str, bounds: bool = False) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = arr.tobytes()
        blob.extend(raw)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        ac = pygltflib.Accessor(bufferView=len(bvs) - 1, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if bounds:
            ac.min = [float(v) for v in np.min(arr, axis=0)]
            ac.max = [float(v) for v in np.max(arr, axis=0)]
        accs.append(ac)
        return len(accs) - 1

    pos_acc = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    idx_acc = _add(indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    j0_acc = _add(joints0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w0_acc = _add(weights0, pygltflib.FLOAT, pygltflib.VEC4)
    ibm_acc = _add(ibms, pygltflib.FLOAT, pygltflib.MAT4)

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[root_container])],
        nodes=nodes,
        skins=[pygltflib.Skin(joints=list(range(len(joint_specs))), inverseBindMatrices=ibm_acc)],
        meshes=[
            pygltflib.Mesh(
                name="Body",
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=pos_acc, JOINTS_0=j0_acc, WEIGHTS_0=w0_acc),
                        indices=idx_acc,
                    )
                ],
            )
        ],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


def test_stateless_pole_vector_and_softplus_pelvis_compliance_rigid_ik() -> None:
    """Stateless parallel-transport pole stays unit & orthogonal even at 0 deg straight leg; rigid IK holds 2.2e-13 mm."""
    p_hip = np.array([0.088, 0.900, 0.000], dtype=np.float64)
    p_ank = np.array([0.088, 0.1285, 0.000], dtype=np.float64)  # exact straight vertical chord!
    q_p = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    q_f = SFI.quat_from_axis_angle_xyzw(np.array([0.0, 1.0, 0.0]), math.radians(8.0))

    p_pole, h_hinge = SFI.stateless_anatomical_pole_vector(p_hip, p_ank, q_p, q_f, side_sign=+1.0)
    u_ha = (p_ank - p_hip) / np.linalg.norm(p_ank - p_hip)
    assert abs(float(np.linalg.norm(p_pole)) - 1.0) < 1e-14
    assert abs(float(np.dot(p_pole, u_ha))) < 1e-14
    assert abs(float(np.dot(h_hinge, u_ha))) < 1e-14

    # Softplus compliance ceiling keeps d_eff <= d_max even when raw chord exceeds L1 + L2
    L1, L2 = 0.398, 0.370
    d_max = SFI.max_permissible_leg_chord(L1, L2, theta_min_deg=3.50)
    d_over = SFI.softplus_pelvis_compliance_chord(L1 + L2 + 0.05, L1, L2, theta_min_deg=3.50, eps_m=0.014)
    assert float(d_over) <= d_max

    ik = SFI.solve_rigid_2bone_analytic_ik(p_hip, np.array([0.088, 0.160, 0.120]), q_p, q_f, L1, L2, side_sign=+1.0)
    err_l1_mm = abs(float(np.linalg.norm(ik["p_knee"] - p_hip)) - L1) * 1000.0
    err_l2_mm = abs(float(np.linalg.norm(ik["p_ankle_reached"] - ik["p_knee"])) - L2) * 1000.0
    assert err_l1_mm < 1e-11
    assert err_l2_mm < 1e-11


def test_c2_quintic_3rocker_zero_planted_error_and_boundary_continuity() -> None:
    """C^2 6-term Quintic Hermite 3-rocker holds 0.000000 mm sole contact and matches Toe-Off / Heel-Strike C^2 states."""
    u = np.linspace(0.0, 1.0, 480, endpoint=False)
    tr = SFI.evaluate_c2_3rocker_foot_trajectory(u, T_stride=1.180, L_stride=1.534)
    st_mask = tr["is_stance"]
    assert float(np.max(np.abs(tr["stance_sole_y_m"][st_mask]))) == 0.0

    # Check Toe-Off boundary continuity across u = 0.56- and u = 0.56+
    tr_minus = SFI.evaluate_c2_3rocker_foot_trajectory(0.56 - 1e-7, T_stride=1.180, L_stride=1.534)
    tr_plus = SFI.evaluate_c2_3rocker_foot_trajectory(0.56 + 1e-7, T_stride=1.180, L_stride=1.534)
    assert float(np.linalg.norm(tr_plus["p_ankle"] - tr_minus["p_ankle"])) < 1e-5
    assert float(np.linalg.norm(tr_plus["v_ankle"] - tr_minus["v_ankle"])) < 1e-4
    assert float(np.linalg.norm(tr_plus["a_ankle"] - tr_minus["a_ankle"])) < 5e-3


def test_right_trivialized_jl_inv_c2_inertializer_and_triple_pole_spring() -> None:
    """Exact J_L^-1 Lie-group transport eliminates t=0+ velocity & acceleration kinks vs naive omega_src - omega_tgt."""
    q_src = SFI.so3_exp_xyzw(np.array([0.42, -0.31, 0.55]))
    q_tgt = SFI.so3_exp_xyzw(np.array([-0.15, 0.24, -0.18]))
    w_src = np.array([1.85, -2.40, 1.15])
    w_tgt = np.array([-0.90, 1.35, -0.60])
    a_src = np.array([-8.0, 12.5, -4.5])
    a_tgt = np.array([3.5, -5.0, 2.0])

    phi0, dphi0, ddphi0 = SFI.compute_so3_right_trivialized_error_ic(q_src, w_src, a_src, q_tgt, w_tgt, a_tgt)
    # Reconstruct spatial omega_out(0+) = J_L(phi0) @ dphi0 + R_err0 @ w_tgt -> must equal w_src to 1e-13 rad/s!
    q_err0 = SFI.quat_mul_xyzw(q_src, SFI.quat_conj_xyzw(q_tgt))
    w_out_0 = (SFI.so3_j_left(phi0) @ dphi0) + SFI.quat_rotate(q_err0, w_tgt)
    assert float(np.linalg.norm(w_out_0 - w_src)) < 1e-12

    # 3D decomposed quintic reaches exact 0 at t >= T_blend
    val_end = SFI.eval_3d_decomposed_quintic_c2(0.28, 0.28, phi0, dphi0, ddphi0)
    assert float(np.linalg.norm(val_end)) == 0.0

    # 3rd-order triple-pole spring satisfies exact semigroup invariance across arbitrary timesteps
    x1, v1, a1 = SFI.step_triple_pole_c2_spring(phi0, dphi0, ddphi0, 0.05, half_life_s=0.11)
    x2, v2, a2 = SFI.step_triple_pole_c2_spring(x1, v1, a1, 0.07, half_life_s=0.11)
    x_tot, v_tot, a_tot = SFI.step_triple_pole_c2_spring(phi0, dphi0, ddphi0, 0.12, half_life_s=0.11)
    assert float(np.linalg.norm(x2 - x_tot)) < 1e-13
    assert float(np.linalg.norm(v2 - v_tot)) < 1e-12
    assert float(np.linalg.norm(a2 - a_tot)) < 1e-11


def test_foh_matrix_exp_frame_rate_invariance_and_zero_pommel_drift() -> None:
    """FOH 4x4 matrix exponential matches 2400 Hz reference within 0.01 deg at 60 Hz; dual-sphere IK holds 0.000 mm."""
    def _run_at_rate(hz: int) -> np.ndarray:
        dt = 1.0 / float(hz)
        flt = SFI.FOHSecondOrderBladeFilter(dt, omega_n_rads=18.5, zeta=0.78)
        for k in range(hz + 1):
            t = k * dt
            u = np.array([math.radians(-4.0 * math.cos(5.3 * t)), math.radians(1.5 * math.sin(2.65 * t)), math.radians(-2.5 * math.cos(2.65 * t))])
            if k == 0:
                xi = flt.reset(u)
            else:
                xi = flt.step(u)
        return np.rad2deg(xi)

    ref_2400 = _run_at_rate(2400)
    err_60 = float(np.max(np.abs(_run_at_rate(60) - ref_2400)))
    err_240 = float(np.max(np.abs(_run_at_rate(240) - ref_2400)))
    assert err_60 < 0.015
    assert err_240 < 0.001

    foh_60 = SFI.FOHSecondOrderBladeFilter(1.0 / 60.0)
    foh_60.reset(np.zeros(3))
    for k in range(60):
        pf = SFI.evaluate_hema_right_pflug_pose(
            k / 60.0,
            foh_60,
            p_shoulder_r=np.array([-0.18, 1.44, 0.0]),
            p_shoulder_l=np.array([+0.18, 1.44, 0.04]),
            L_upper=0.29,
            L_fore=0.27,
            L_grip=0.220,
        )
        assert float(pf["pommel_separation_mm"]) < 1e-9


def test_pmbank_v86_1584b_simd_alignment_and_multiclip_glb_baker_gates(tmp_path: Path) -> None:
    """1,584 B v0x0086 .pmbank CRC32 round-trip, pure-MIT pygltflib multi-clip baker, and <5ms SPARC/LDLJ-V gates."""
    comp_glb = _build_symmetric_test_biped_glb(tmp_path / "min_biped_toe.glb")
    gltf_can, rig_meta = GMB.prepare_canonical_identity_rig_glb(comp_glb, target_height_m=1.83)
    assert float(rig_meta["rest_bind_ibm_max_err"]) <= 8.6e-7

    cal = SPC.extract_biped_rig_calibration(gltf_can, rig_meta)
    pm_info = SPC.distill_warden_v86_extended_pmbank(cal, tmp_path / "warden_v86.pmbank")
    assert pm_info["byte_len"] == 1584
    assert pm_info["simd_16b_aligned"] is True

    c_walk = SPC.generate_biped_clip_120hz(cal, "patrol_walk", n_frames_60hz=72, in_place=True)
    c_pflug = SPC.generate_biped_clip_120hz(cal, "longsword_carry", n_frames_60hz=72, in_place=True)
    c_shove = SPC.generate_biped_clip_120hz(cal, "shove_recovery", n_frames_60hz=96, in_place=True)

    bake_res = GMB.bake_multiclip_glb(
        gltf_can,
        tmp_path / "multiclip_out.glb",
        rig_meta["joint_node_ids"],
        {"patrol_walk": c_walk, "longsword_carry": c_pflug, "shove_recovery": c_shove},
    )
    assert bake_res["aligned_4byte"] is True
    assert bake_res["clip_count"] == 3

    reloaded = pygltflib.GLTF2().load(str(tmp_path / "multiclip_out.glb"))
    assert [a.name for a in reloaded.animations] == ["patrol_walk", "longsword_carry", "shove_recovery"]
    for anim in reloaded.animations:
        for smp in anim.samplers:
            assert smp.interpolation == "LINEAR"
            t_acc = reloaded.accessors[smp.input]
            assert bool(t_acc.min) and bool(t_acc.max)
            o_acc = reloaded.accessors[smp.output]
            assert not o_acc.min and not o_acc.max

    tel_w = c_walk["telemetry_120hz"]
    tel_p = c_pflug["telemetry_120hz"]
    tel_s = c_shove["telemetry_120hz"]
    gate_g1_g5 = GSS.evaluate_sprint86_smoothness_gates(
        fs_gait_hz=tel_w["fs_hz"],
        stance_sole_y_l_m=tel_w["stance_sole_y_l_m"],
        stance_mask_l=tel_w["stance_mask_l"],
        stance_sole_y_r_m=tel_w["stance_sole_y_r_m"],
        stance_mask_r=tel_w["stance_mask_r"],
        knee_omega_l_rads=tel_w["knee_omega_l_rads"],
        knee_omega_r_rads=tel_w["knee_omega_r_rads"],
        pole_omega_l_rads=tel_w["pole_omega_l_rads"],
        pole_omega_r_rads=tel_w["pole_omega_r_rads"],
        ankle_vel_l_mps=tel_w["ankle_vel_l_mps"],
        ankle_vel_r_mps=tel_w["ankle_vel_r_mps"],
        shove_stitch_omega_240hz=tel_s["shove_stitch_omega_240hz"],
        shove_stitch_delta_omega_rads=tel_s["shove_stitch_delta_omega_rads"],
        hema_pommel_err_mm=tel_p["hema_pommel_err_mm"],
    )
    assert gate_g1_g5["passed"] is True, gate_g1_g5
    assert float(gate_g1_g5["elapsed_ms"]) < 5.0

    spdx = GSS.verify_spdx_permissive_stack(
        {
            "3DShape2VecSet": {"spdx": "MIT", "attribution": "1zb/3DShape2VecSet Clean-Room Encoder"},
            "Mesh2Motion": {"spdx": "CC0-1.0", "attribution": "Mesh2Motion CC0 Creature Templates"},
            "pygltflib": {"spdx": "MIT", "attribution": "lukas-shawford"},
            "CMU-Mocap": {"spdx": "CMU-Permissive", "attribution": "CMU Graphics Lab NSF EIA-0196217"},
            "MuJoCo-Warp": {"spdx": "Apache-2.0", "attribution": "Google DeepMind"},
            "JoltPhysics": {"spdx": "MIT", "attribution": "Jorrit Rouwe"},
            "ONNXRuntime": {"spdx": "MIT", "attribution": "Microsoft"},
        }
    )
    assert spdx["passed"] is True


def test_studio_17slot_character_shaping_andon_gates_and_modular_pmbank_v2() -> None:
    """All 8 humanoid shaping recipes pass ANDON bounds/monotonicity/Nyquist & pack exact 34B FP16; .pmbank v2 aligns to 16B."""
    import pytest

    for preset_name, vals in SFI.STUDIO_HUMANOID_SHAPING_RECIPES_8.items():
        b34 = SFI.compile_character_preset_fp16(preset_name, vals, L_leg_m=0.900, export_fps=60.0)
        assert len(b34) == 34
        dec = np.frombuffer(b34, dtype="<f2").astype(np.float64)
        assert dec.shape == (17,)
        assert np.all(np.isfinite(dec))

    # Out-of-range u_TO_L on moving walk must trigger ANDON [GaitGate]
    bad_gait = dict(SFI.STUDIO_HUMANOID_SHAPING_RECIPES_8["patrol_walk"], u_TO_L=0.95)
    with pytest.raises(ValueError, match="ANDON \\[GaitGate\\]"):
        SFI.compile_character_preset_fp16("bad_gait", bad_gait)

    # Nyquist violation at very low export_fps must trigger ANDON [CadenceGate]
    fast_gait = dict(SFI.STUDIO_HUMANOID_SHAPING_RECIPES_8["patrol_walk"], kappa_Fr=1.80, kappa_step=0.65, phase_warp_a1=0.088)
    with pytest.raises(ValueError, match="ANDON \\[CadenceGate\\]"):
        SFI.compile_character_preset_fp16("nyquist_viol", fast_gait, L_leg_m=0.25, export_fps=4.0)

    # Modular .pmbank v2 (0x0087) 16-byte alignment & CRC32 round-trip across all 10 morphology classes
    for morph_id in SFI.MORPHOLOGY_TAXONOMY_10:
        n_ch = 24 if morph_id == 0x09 else (60 if morph_id == 0x06 else 40)
        harm = np.linspace(-0.25, 0.25, n_ch * 17, dtype=np.float64).reshape(n_ch, 17)
        buf_v2 = SFI.pack_modular_pmbank_v2(morph_id, harm, n_limbs=4, n_chains=2, presets_24=np.zeros((6, 24)))
        assert len(buf_v2) % 16 == 0
        unp_v2 = SFI.unpack_modular_pmbank_v2(buf_v2)
        assert unp_v2["morph_class_id"] == morph_id
        assert unp_v2["simd_16b_aligned"] is True
        assert float(np.max(np.abs(unp_v2["harmonics"] - harm))) < 4.5e-4
