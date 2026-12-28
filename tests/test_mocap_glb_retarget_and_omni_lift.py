"""Fast synthetic unit tests for mocap_glb_retarget and Sprint 86/87 Omni-lift pmbank math.

Pure NumPy / SciPy / pygltflib with zero external asset dependencies; safe under -O.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pygltflib
import pytest

from armature_core import gltf_multiclip_baker as GMB
from armature_core import mocap_glb_retarget as MGR
from armature_core import so3_flow_and_inertializer as SFI
from armature_core import sprint86_pose_compiler as SPC


def _axis_angle_rot(axis: tuple[float, float, float], angle_rad: float) -> np.ndarray:
    u = np.asarray(axis, dtype=np.float64)
    u /= float(np.linalg.norm(u))
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
    K = np.array([[0.0, -uz, uy], [uz, 0.0, -ux], [-uy, ux, 0.0]], dtype=np.float64)
    return np.eye(3, dtype=np.float64) * c + s * K + (1.0 - c) * np.outer(u, u)


def _write_synthetic_soma77_walk_npz(
    out_path: Path,
    *,
    n_frames: int = 61,
    fps: float = 30.0,
    tilt_deg: float = 4.0,
    yaw_deg: float = 32.0,
    joint_names_dtype: str | None = None,
) -> Path:
    """Write a synthetic 77-joint SOMA walking .npz with camera pitch tilt and heading yaw."""
    mapped_soma = list(MGR.SOMA77_TO_UE5_MAP.values())
    assert len(mapped_soma) == 30
    joint_names = mapped_soma + [f"ExtraJoint_{i:02d}" for i in range(77 - len(mapped_soma))]
    assert len(joint_names) == 77
    sni = {nm: idx for idx, nm in enumerate(joint_names)}

    # Canonical bind offsets in level +Z-forward, +Y-up world frame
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
    speed = 1.15
    phase = 2.0 * math.pi * (t / 1.10)

    W_src = np.broadcast_to(W_bind[None], (n_frames, 77, 4, 4)).copy()
    for f in range(n_frames):
        z_prog = speed * t[f]
        bob_y = 0.018 * math.sin(2.0 * phase[f])
        sway_x = 0.014 * math.sin(phase[f])
        shift = np.array([sway_x, bob_y, z_prog], dtype=np.float64)
        W_src[f, :, :3, 3] += shift[None]

        # Alternating foot stride on level floor y_min = 0.09 m
        for s_prefix, ph in (("Left", phase[f]), ("Right", phase[f] + math.pi)):
            lift = max(0.0, math.sin(ph)) * 0.06
            stride_z = 0.24 * math.cos(ph)
            pitch = 0.18 * math.sin(ph)
            R_ft = _axis_angle_rot((1.0, 0.0, 0.0), pitch)
            for jn in (f"{s_prefix}Foot", f"{s_prefix}ToeBase", f"{s_prefix}ToeEnd"):
                ji = sni[jn]
                W_src[f, ji, 1, 3] = W_bind[ji, 1, 3] + lift
                W_src[f, ji, 2, 3] += stride_z
                W_src[f, ji, :3, :3] = R_ft

    # Apply camera floor pitch tilt (4 deg downhill/uphill along walking direction) + heading yaw
    R_tilt = _axis_angle_rot((1.0, 0.0, 0.0), math.radians(tilt_deg))
    R_yaw = _axis_angle_rot((0.0, 1.0, 0.0), math.radians(yaw_deg))
    R_cam = R_yaw @ R_tilt
    origin = np.array([0.35, 0.0, -0.40], dtype=np.float64)
    for j in range(77):
        W_src[:, j, :3, :3] = np.matmul(R_cam[None], W_src[:, j, :3, :3])
        W_src[:, j, :3, 3] = np.matmul(W_src[:, j, :3, 3], R_cam.T) + origin[None]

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


def _build_synthetic_warden_glb(out_path: Path) -> Path:
    """Minimal 22-joint canonical biped GLB with hero body at mesh index 2 for pmbank synthesis."""
    joint_specs = [
        ("hips", None, [0.0, 0.90, 0.0]),
        ("spine", "hips", [0.0, 0.11, 0.0]),
        ("spine1", "spine", [0.0, 0.11, 0.0]),
        ("chest", "spine1", [0.0, 0.14, 0.0]),
        ("neck", "chest", [0.0, 0.16, 0.0]),
        ("head", "neck", [0.0, 0.12, 0.0]),
        ("clavicle_l", "chest", [+0.06, +0.12, 0.0]),
        ("upper_arm_l", "clavicle_l", [+0.13, +0.00, 0.0]),
        ("forearm_l", "upper_arm_l", [+0.06, -0.26, 0.0]),
        ("hand_l", "forearm_l", [+0.04, -0.24, +0.02]),
        ("clavicle_r", "chest", [-0.06, +0.12, 0.0]),
        ("upper_arm_r", "clavicle_r", [-0.13, +0.00, 0.0]),
        ("forearm_r", "upper_arm_r", [-0.06, -0.26, 0.0]),
        ("hand_r", "forearm_r", [-0.04, -0.24, +0.02]),
        ("thigh_l", "hips", [+0.09, -0.02, 0.0]),
        ("shin_l", "thigh_l", [0.0, -0.39, 0.0]),
        ("foot_l", "shin_l", [0.0, -0.37, 0.0]),
        ("toe_l", "foot_l", [0.0, -0.115, +0.135]),
        ("thigh_r", "hips", [-0.09, -0.02, 0.0]),
        ("shin_r", "thigh_r", [0.0, -0.39, 0.0]),
        ("foot_r", "shin_r", [0.0, -0.37, 0.0]),
        ("toe_r", "foot_r", [0.0, -0.115, +0.135]),
    ]
    nodes: list[pygltflib.Node] = []
    name_to_idx: dict[str, int] = {}
    world_pos: dict[int, np.ndarray] = {}
    for nm, par, t_loc in joint_specs:
        idx = len(nodes)
        name_to_idx[nm] = idx
        nodes.append(
            pygltflib.Node(
                name=nm,
                translation=t_loc,
                rotation=[0.0, 0.0, 0.0, 1.0],
                scale=[1.0, 1.0, 1.0],
                children=[],
            )
        )
        if par is not None:
            p_idx = name_to_idx[par]
            nodes[p_idx].children.append(idx)
            world_pos[idx] = world_pos[p_idx] + np.asarray(t_loc, dtype=np.float64)
        else:
            world_pos[idx] = np.asarray(t_loc, dtype=np.float64)

    mesh0_nid = len(nodes)
    nodes.append(pygltflib.Node(name="EyeL", mesh=0, skin=0, children=[]))
    mesh1_nid = len(nodes)
    nodes.append(pygltflib.Node(name="EyeR", mesh=1, skin=0, children=[]))
    mesh2_nid = len(nodes)
    nodes.append(pygltflib.Node(name="HeroBody", mesh=2, skin=0, children=[]))
    root_container = len(nodes)
    nodes.append(pygltflib.Node(name="HeroContainer", children=[0, mesh0_nid, mesh1_nid, mesh2_nid]))

    # Build lightweight skinned vertices covering feet, torso, both forearms/hands, and right pouch
    verts_list: list[list[float]] = []
    j_list: list[list[int]] = []
    w_list: list[list[float]] = []

    def _add_pts(pts: list[list[float]], j_name: str) -> None:
        ji = name_to_idx[j_name]
        for pt in pts:
            verts_list.append(pt)
            j_list.append([ji, 0, 0, 0])
            w_list.append([1.0, 0.0, 0.0, 0.0])

    # Feet & soles (heel behind z=0.0675, toe ahead of z=0.0675)
    for s, sx in (("l", +0.09), ("r", -0.09)):
        _add_pts(
            [[sx + dx, 0.00, z] for dx in (-0.03, 0.0, 0.03) for z in (-0.04, 0.02)],
            f"foot_{s}",
        )
        _add_pts(
            [[sx + dx, 0.00, z] for dx in (-0.03, 0.0, 0.03) for z in (0.10, 0.16)],
            f"toe_{s}",
        )
    # Torso band [0.92, 1.50]
    _add_pts(
        [[x, y, z] for x in (-0.11, 0.0, 0.11) for y in (0.98, 1.18, 1.38) for z in (-0.08, 0.08)],
        "chest",
    )
    # Right hip pouch band x in [-0.238, -0.141], y in [0.781, 1.079], z in [-0.16, 0.10]
    _add_pts(
        [[-0.19, y, z] for y in (0.86, 0.96) for z in (-0.06, 0.04)],
        "hips",
    )
    # Forearms & hands outside torso on both sides
    _add_pts(
        [[0.29, y, 0.02] for y in (0.95, 1.05, 1.15, 1.22)],
        "forearm_l",
    )
    _add_pts(
        [[-0.29, y, 0.02] for y in (0.95, 1.05, 1.15, 1.22)],
        "forearm_r",
    )
    # Crown point so height normalization hits 1.83 m cleanly
    _add_pts([[0.0, 1.83, 0.0]], "head")

    verts = np.asarray(verts_list, dtype="<f4")
    joints0 = np.asarray(j_list, dtype="<u2")
    weights0 = np.asarray(w_list, dtype="<f4")
    n_tris = len(verts) // 3
    indices = np.arange(n_tris * 3, dtype="<u4")

    # Tiny dummy triangle for meshes 0 and 1 so HeroBody sits at index 2
    d_verts = np.array([[0.0, 1.55, 0.0], [0.01, 1.55, 0.0], [0.0, 1.56, 0.0]], dtype="<f4")
    d_idx = np.array([0, 1, 2], dtype="<u4")
    d_j0 = np.zeros((3, 4), dtype="<u2")
    d_w0 = np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype="<f4")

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
        ac = pygltflib.Accessor(
            bufferView=len(bvs) - 1,
            byteOffset=0,
            componentType=ctype,
            count=len(arr),
            type=atype,
        )
        if bounds:
            ac.min = [float(v) for v in np.min(arr, axis=0)]
            ac.max = [float(v) for v in np.max(arr, axis=0)]
        accs.append(ac)
        return len(accs) - 1

    d_pos_acc = _add(d_verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    d_idx_acc = _add(d_idx, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    d_j0_acc = _add(d_j0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    d_w0_acc = _add(d_w0, pygltflib.FLOAT, pygltflib.VEC4)

    pos_acc = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    idx_acc = _add(indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    j0_acc = _add(joints0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w0_acc = _add(weights0, pygltflib.FLOAT, pygltflib.VEC4)
    ibm_acc = _add(ibms, pygltflib.FLOAT, pygltflib.MAT4)

    dummy_prim = pygltflib.Primitive(
        attributes=pygltflib.Attributes(POSITION=d_pos_acc, JOINTS_0=d_j0_acc, WEIGHTS_0=d_w0_acc),
        indices=d_idx_acc,
    )
    body_prim = pygltflib.Primitive(
        attributes=pygltflib.Attributes(POSITION=pos_acc, JOINTS_0=j0_acc, WEIGHTS_0=w0_acc),
        indices=idx_acc,
    )

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[root_container])],
        nodes=nodes,
        skins=[pygltflib.Skin(joints=list(range(len(joint_specs))), inverseBindMatrices=ibm_acc)],
        meshes=[
            pygltflib.Mesh(name="EyeL", primitives=[dummy_prim]),
            pygltflib.Mesh(name="EyeR", primitives=[dummy_prim]),
            pygltflib.Mesh(name="HeroBody", primitives=[body_prim]),
        ],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


def test_load_gemx_soma_npz_levels_floor_aligns_heading_resamples_and_maps_all_30_bones(
    tmp_path: Path,
) -> None:
    """Synthetic 77-joint SOMA walk with 4-deg camera floor tilt levels, aligns to +Z, resamples 30->60 Hz, and maps 30 bones."""
    npz_path = _write_synthetic_soma77_walk_npz(
        tmp_path / "synthetic_soma77_walk.npz",
        n_frames=61,
        fps=30.0,
        tilt_deg=4.0,
        yaw_deg=32.0,
    )
    clip = MGR.load_gemx_soma_npz(
        npz_path,
        target_fps=60.0,
        align_heading_plus_z=True,
        level_ground_plane=True,
        smooth_lift=True,
        cyclic_loop=False,
    )

    # 1. Resampling 30 Hz (2.0 s, 61 frames) -> 60 Hz (121 frames)
    assert clip["fps"] == 60.0
    assert clip["n_frames"] == 121

    # 2. All 30 mapped UE5 bones present with valid SO(3) rotation matrices
    expected_30 = set(MGR.SOMA77_TO_UE5_MAP.keys())
    assert len(expected_30) == 30
    assert set(clip["W_src"].keys()) == expected_30
    assert set(clip["W_bind"].keys()) == expected_30
    for bone, mat in clip["W_src"].items():
        assert mat.shape == (121, 4, 4), bone
        assert np.all(np.isfinite(mat)), bone
        R = mat[:, :3, :3]
        orth_err = float(np.max(np.abs(np.matmul(np.swapaxes(R, -1, -2), R) - np.eye(3))))
        assert orth_err < 1e-6, (bone, orth_err)

    # 3. Heading aligned cleanly onto +Z and start pelvis XZ centered at (0, 0)
    pel_pos = clip["W_src"]["pelvis"][:, :3, 3]
    assert math.hypot(float(pel_pos[0, 0]), float(pel_pos[0, 2])) < 0.02
    dp = pel_pos[-1] - pel_pos[0]
    assert float(dp[2]) > 2.0
    heading_err_deg = abs(math.degrees(math.atan2(float(dp[0]), float(dp[2]))))
    assert heading_err_deg < 1.5

    # 4. 4-degree camera floor tilt removed by ground-plane leveling
    y_ft_min = np.minimum(
        clip["W_src"]["foot_l"][:, 1, 3],
        clip["W_src"]["foot_r"][:, 1, 3],
    )
    slope = float(np.polyfit(pel_pos[:, 2], y_ft_min, 1)[0])
    residual_tilt_deg = abs(math.degrees(math.atan2(slope, 1.0)))
    assert residual_tilt_deg < 0.5

    # 5. Un-leveled control proves the synthetic 4-degree camera tilt was actually present
    unleveled = MGR.load_gemx_soma_npz(
        npz_path,
        target_fps=60.0,
        align_heading_plus_z=True,
        level_ground_plane=False,
        smooth_lift=False,
    )
    pel_u = unleveled["W_src"]["pelvis"][:, :3, 3]
    y_u = np.minimum(unleveled["W_src"]["foot_l"][:, 1, 3], unleveled["W_src"]["foot_r"][:, 1, 3])
    raw_tilt_deg = abs(math.degrees(math.atan2(float(np.polyfit(pel_u[:, 2], y_u, 1)[0]), 1.0)))
    assert 3.0 <= raw_tilt_deg <= 5.0


def test_pack_unpack_sprint86_pmbank_round_trip_and_crc32_integrity() -> None:
    """pack_sprint86_pmbank -> unpack_sprint86_pmbank preserves 1,584 B, CRC32, v_ref_mps=0.85, l_step0_m=0.52."""
    rng = np.random.default_rng(87)
    harm = rng.uniform(-0.35, 0.35, size=(40, 17))
    buf = SFI.pack_sprint86_pmbank(
        harm,
        extended=True,
        v_ref_mps=0.85,
        l_step0_m=0.52,
    )
    assert len(buf) == 1584
    assert len(buf) % 16 == 0

    unpacked = SFI.unpack_sprint86_pmbank(buf)
    assert unpacked["byte_len"] == 1584
    assert unpacked["version"] == 0x0086
    assert unpacked["simd_16b_aligned"] is True
    assert unpacked["n_channels"] == 40
    assert unpacked["n_harmonics"] == 8
    assert unpacked["canon_deltas_5x17"].shape == (5, 17)

    base_19 = unpacked["baseline_19"]
    assert base_19.shape == (19,)
    assert abs(float(base_19[7]) - 0.85) < 1e-3
    assert abs(float(base_19[8]) - 0.52) < 1e-3
    assert float(np.max(np.abs(unpacked["harmonic_40x17"] - harm))) < 1e-3

    # Corrupting a single payload byte must fail CRC32 verification
    corrupted = bytearray(buf)
    corrupted[100] ^= 0x01
    with pytest.raises(ValueError, match="CRC32 mismatch"):
        SFI.unpack_sprint86_pmbank(bytes(corrupted))


def test_k8_fourier_periodic_continuity_and_distill_synthesize_pmbank_v86(
    tmp_path: Path,
) -> None:
    """fit_k8_fourier_17 / eval_k8_fourier_17 hold < 0.5 deg RMSE & periodic continuity; distill -> synthesize round-trips."""
    # 1. Pure Troje K=8 Fourier continuity & FP16 accuracy test
    n_samples = 72
    u = np.arange(n_samples, dtype=np.float64) / float(n_samples)
    phi = 2.0 * math.pi * u
    # Smooth multi-harmonic gait angle in radians (amplitude ~25 deg)
    sig_rad = (
        math.radians(5.0)
        + math.radians(18.0) * np.sin(phi + 0.2)
        + math.radians(6.5) * np.cos(2.0 * phi - 0.4)
        - math.radians(2.2) * np.sin(3.0 * phi + 0.1)
        + math.radians(0.8) * np.cos(5.0 * phi)
    )
    c17 = SFI.fit_k8_fourier_17(sig_rad)
    assert c17.shape == (17,)
    c17_fp16 = c17.astype("<f2").astype(np.float64)
    recon = SFI.eval_k8_fourier_17(c17_fp16, u)
    rmse_deg = float(np.sqrt(np.mean(np.degrees(recon - sig_rad) ** 2)))
    assert rmse_deg < 0.5

    # Exact periodic continuity across cycle wrap u=0.0 vs u=1.0 and u=1.0-1e-9
    v_start = float(SFI.eval_k8_fourier_17(c17_fp16, 0.0))
    v_wrap = float(SFI.eval_k8_fourier_17(c17_fp16, 1.0))
    v_near = float(SFI.eval_k8_fourier_17(c17_fp16, 1.0 - 1e-9))
    assert abs(v_start - v_wrap) == 0.0
    assert abs(v_start - v_near) < 1e-6

    # 2. End-to-end distill_walk_clip_to_pmbank_v86 -> synthesize_walk_from_pmbank_v86 on synthetic biped
    glb_path = _build_synthetic_warden_glb(tmp_path / "synthetic_warden.glb")
    gltf_can, rig_meta = GMB.prepare_canonical_identity_rig_glb(glb_path, target_height_m=1.83)
    cal = SPC.extract_biped_rig_calibration(gltf_can, rig_meta)
    # Add palm basis vectors expected by synthesize_walk_from_pmbank_v86
    cal["n_palm_local"] = {
        "l": np.array([-1.0, 0.0, 0.0], dtype=np.float64),
        "r": np.array([+1.0, 0.0, 0.0], dtype=np.float64),
    }
    cal["u_rad_local"] = {
        "l": np.array([0.0, 0.0, 1.0], dtype=np.float64),
        "r": np.array([0.0, 0.0, 1.0], dtype=np.float64),
    }

    # Build a clean 2-cycle (145-frame @ 60 Hz) synthetic world-pose walk clip
    fps = 60.0
    n_cycle = 72
    n_frames = 2 * n_cycle + 1
    names = list(rig_meta["joint_names"])
    ni = {nm: idx for idx, nm in enumerate(names)}
    wb = cal["world_bind_matrices"]
    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (n_frames, len(names), 4, 4)).copy()

    t_arr = np.arange(n_frames, dtype=np.float64) / fps
    stride_period = n_cycle / fps
    v_walk = 1.10
    for f in range(n_frames):
        ph = 2.0 * math.pi * (t_arr[f] / stride_period)
        G_w[f, :, 2, 3] += v_walk * t_arr[f]
        G_w[f, :, 1, 3] += 0.015 * math.sin(2.0 * ph)
        G_w[f, ni["foot_l"], 2, 3] += 0.24 * math.cos(ph)
        G_w[f, ni["foot_r"], 2, 3] -= 0.24 * math.cos(ph)
        G_w[f, ni["foot_l"], 1, 3] += max(0.0, math.sin(ph)) * 0.04
        G_w[f, ni["foot_r"], 1, 3] += max(0.0, -math.sin(ph)) * 0.04
        G_w[f, ni["shin_l"], 2, 3] += 0.12 * math.cos(ph) + 0.04
        G_w[f, ni["shin_r"], 2, 3] -= 0.12 * math.cos(ph) - 0.04
        R_arm_l = _axis_angle_rot((1.0, 0.0, 0.0), math.radians(14.0 * math.cos(ph)))
        R_arm_r = _axis_angle_rot((1.0, 0.0, 0.0), math.radians(-14.0 * math.cos(ph)))
        G_w[f, ni["upper_arm_l"], :3, :3] = R_arm_l @ wb[ni["upper_arm_l"]][:3, :3]
        G_w[f, ni["upper_arm_r"], :3, :3] = R_arm_r @ wb[ni["upper_arm_r"]][:3, :3]

    distilled = MGR.distill_walk_clip_to_pmbank_v86(
        {"G_world_60": G_w, "fps": fps},
        rig_meta,
        cal,
        cycle_start_frame=0,
        cycle_end_frame=n_cycle,
    )
    assert distilled["byte_len"] == 1584
    assert distilled["joint_rot_rmse_deg"] < 0.5
    assert distilled["ankle_pos_rmse_mm"] < 5.0
    assert abs(distilled["speed_mps"] - v_walk) < 0.05

    synth = MGR.synthesize_walk_from_pmbank_v86(
        distilled["pmbank_bytes"],
        gltf_can,
        rig_meta,
        cal,
        clip_name="synthetic_pmbank_walk",
        n_cycles=1.0,
        fps=60.0,
    )
    assert synth["clip_name"] == "synthetic_pmbank_walk"
    assert synth["fps"] == 60.0
    assert synth["cyclic"] is True
    assert synth["G_world_60"].shape[1] == len(names)
    assert np.all(np.isfinite(synth["G_world_60"]))
    assert np.all(np.isfinite(synth["R_local"]))
    assert synth["diagnostics"]["source_pmbank_bytes"] == 1584
    assert synth["diagnostics"]["pelvis_travel_z_m"] > 0.8


def test_load_gemx_soma_npz_refuses_pickled_object_npy_missing_keys_and_decodes_bytes(
    tmp_path: Path,
) -> None:
    """load_gemx_soma_npz refuses pickled object arrays and .npy files (CWE-502) while decoding S16 byte joint_names."""
    # 1. Harmless .npz containing pickled object-dtype joint_names -> raises ValueError
    pickled_npz = tmp_path / "pickled_soma.npz"
    np.savez(
        str(pickled_npz),
        W_src=np.broadcast_to(np.eye(4, dtype=np.float32), (8, 1, 4, 4)).copy(),
        W_bind=np.broadcast_to(np.eye(4, dtype=np.float32), (1, 4, 4)).copy(),
        joint_names=np.array(["Hips"], dtype=object),
        fps=np.array([30.0], dtype=np.float32),
    )
    with pytest.raises(ValueError, match="allow_pickle=False"):
        MGR.load_gemx_soma_npz(pickled_npz)

    # 2. Non-archive .npy file -> raises ValueError
    raw_npy = tmp_path / "not_an_archive.npy"
    np.save(str(raw_npy), np.zeros((8, 3, 4, 4), dtype=np.float32))
    with pytest.raises(ValueError, match=r"not a \.npz archive"):
        MGR.load_gemx_soma_npz(raw_npy)

    # 3. Archive missing required keys -> raises ValueError
    missing_npz = tmp_path / "missing_keys.npz"
    np.savez(
        str(missing_npz),
        W_src=np.broadcast_to(np.eye(4, dtype=np.float32), (8, 1, 4, 4)).copy(),
        joint_names=np.array(["Hips"]),
    )
    with pytest.raises(ValueError, match="missing required arrays"):
        MGR.load_gemx_soma_npz(missing_npz)

    # 4. Byte-string (dtype="S16") joint_names + float32 transforms -> decodes cleanly and maps all 30 bones
    bytes_npz = _write_synthetic_soma77_walk_npz(
        tmp_path / "soma77_s16.npz",
        n_frames=61,
        fps=30.0,
        joint_names_dtype="S16",
    )
    clip_bytes = MGR.load_gemx_soma_npz(bytes_npz, target_fps=60.0)
    assert clip_bytes["fps"] == 60.0
    assert clip_bytes["n_frames"] == 121
    assert set(clip_bytes["W_src"].keys()) == set(MGR.SOMA77_TO_UE5_MAP.keys())
    assert set(clip_bytes["W_bind"].keys()) == set(MGR.SOMA77_TO_UE5_MAP.keys())
