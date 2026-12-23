"""Unit tests for armature_core.foot_head_stabilizer (3-rocker feet & head lock).

Pure CPython + NumPy + SciPy + pygltflib with synthetic biped GLB and SOMA77 fixtures.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pygltflib
import pytest

from armature_core import foot_head_stabilizer as FHS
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


def _build_rich_biped_glb(
    out_path: Path,
    *,
    include_coat: bool = True,
    include_fingers: bool = True,
    elbow_bend_z: float = 0.02,
    hero_mesh_index: int = 2,
) -> Path:
    """Build a canonical biped GLB with dense boot soles, coat panels, eyes, and fingers."""
    joint_specs: list[tuple[str, str | None, list[float]]] = [
        ("hips", None, [0.0, 0.90, 0.0]),
        ("spine", "hips", [0.0, 0.11, 0.0]),
        ("spine1", "spine", [0.0, 0.11, 0.0]),
        ("chest", "spine1", [0.0, 0.14, 0.0]),
        ("neck", "chest", [0.0, 0.16, 0.0]),
        ("head", "neck", [0.0, 0.12, 0.0]),
        ("eye_l", "head", [+0.03, 0.05, 0.08]),
        ("eye_r", "head", [-0.03, 0.05, 0.08]),
        ("clavicle_l", "chest", [+0.06, +0.12, 0.0]),
        ("upper_arm_l", "clavicle_l", [+0.13, +0.00, 0.0]),
        ("forearm_l", "upper_arm_l", [+0.06, -0.26, 0.0]),
        ("hand_l", "forearm_l", [+0.04, -0.24, elbow_bend_z]),
        ("clavicle_r", "chest", [-0.06, +0.12, 0.0]),
        ("upper_arm_r", "clavicle_r", [-0.13, +0.00, 0.0]),
        ("forearm_r", "upper_arm_r", [-0.06, -0.26, 0.0]),
        ("hand_r", "forearm_r", [-0.04, -0.24, elbow_bend_z]),
        ("thigh_l", "hips", [+0.09, -0.02, 0.0]),
        ("shin_l", "thigh_l", [0.0, -0.39, 0.0]),
        ("foot_l", "shin_l", [0.0, -0.37, 0.0]),
        ("toe_l", "foot_l", [0.0, -0.115, +0.135]),
        ("thigh_r", "hips", [-0.09, -0.02, 0.0]),
        ("shin_r", "thigh_r", [0.0, -0.39, 0.0]),
        ("foot_r", "shin_r", [0.0, -0.37, 0.0]),
        ("toe_r", "foot_r", [0.0, -0.115, +0.135]),
    ]
    if include_coat:
        for nm, ox, oz in (
            ("coat_front_l", +0.10, +0.09),
            ("coat_front_r", -0.10, +0.09),
            ("coat_side_l", +0.14, 0.00),
            ("coat_side_r", -0.14, 0.00),
            ("coat_back_l", +0.09, -0.10),
            ("coat_back_r", -0.09, -0.10),
        ):
            joint_specs.append((f"{nm}_01", "hips", [ox, -0.10, oz]))
            joint_specs.append((f"{nm}_02", f"{nm}_01", [0.0, -0.22, 0.0]))
    if include_fingers:
        for s, sx in (("l", +1.0), ("r", -1.0)):
            joint_specs.append((f"finger_{s}_thumb_0", f"hand_{s}", [sx * 0.01, -0.03, 0.03]))
            joint_specs.append((f"finger_{s}_index_0", f"hand_{s}", [sx * 0.01, -0.06, 0.03]))
            joint_specs.append((f"finger_{s}_index_1", f"finger_{s}_index_0", [0.0, -0.03, 0.0]))
            joint_specs.append((f"finger_{s}_middle_0", f"hand_{s}", [sx * 0.01, -0.07, 0.00]))
            joint_specs.append((f"finger_{s}_pinky_0", f"hand_{s}", [sx * 0.01, -0.06, -0.03]))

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

    verts_list: list[list[float]] = []
    j_list: list[list[int]] = []
    w_list: list[list[float]] = []
    tri_list: list[list[int]] = []

    def _add_grid_boot(side: str, sx: float) -> None:
        j_sh = name_to_idx[f"shin_{side}"]
        j_ft = name_to_idx[f"foot_{side}"]
        j_to = name_to_idx[f"toe_{side}"]
        # Create a 3D triangulated boot grid from heel (-0.06) to toe-tip (+0.20) with duplicate UV seam
        zs = [-0.06, -0.01, 0.05, 0.11, 0.14, 0.17, 0.20]
        ys = [0.00, 0.03, 0.08, 0.11]
        base = len(verts_list)
        for yi, yv in enumerate(ys):
            for zi, zv in enumerate(zs):
                for dx in (-0.035, 0.035):
                    verts_list.append([sx + dx, yv, zv])
                    if yv > 0.095:
                        j_list.append([j_sh, j_ft, 0, 0])
                        w_list.append([0.5, 0.5, 0.0, 0.0])
                    elif zv > 0.135:
                        j_list.append([j_to, j_ft, 0, 0])
                        w_list.append([0.8, 0.2, 0.0, 0.0])
                    else:
                        j_list.append([j_ft, j_to, 0, 0])
                        w_list.append([0.9, 0.1, 0.0, 0.0])
        # Add UV-seam duplicate vertices at exact same 3D coordinates to test welding
        for zi in range(len(zs)):
            verts_list.append([sx + 0.035, 0.00, zs[zi]])
            j_list.append([j_ft, 0, 0, 0])
            w_list.append([1.0, 0.0, 0.0, 0.0])
        # Connect grid quads on sole & vamp into triangles
        stride_z = 2
        for yi in range(len(ys)):
            row_off = base + yi * len(zs) * stride_z
            for zi in range(len(zs) - 1):
                a = row_off + zi * stride_z
                b = a + 1
                c = row_off + (zi + 1) * stride_z
                d = c + 1
                tri_list.append([a, b, c])
                tri_list.append([b, d, c])

    _add_grid_boot("l", +0.09)
    _add_grid_boot("r", -0.09)

    def _add_pts(pts: list[list[float]], j_name: str) -> None:
        ji = name_to_idx[j_name]
        b0 = len(verts_list)
        for pt in pts:
            verts_list.append(pt)
            j_list.append([ji, 0, 0, 0])
            w_list.append([1.0, 0.0, 0.0, 0.0])
        for k in range(0, len(pts) - 2, 3):
            tri_list.append([b0 + k, b0 + k + 1, b0 + k + 2])

    _add_pts(
        [[x, y, z] for x in (-0.11, 0.0, 0.11) for y in (0.98, 1.18, 1.38) for z in (-0.08, 0.08)],
        "chest",
    )
    _add_pts([[-0.19, y, z] for y in (0.86, 0.96) for z in (-0.06, 0.04)], "hips")
    _add_pts([[0.29, y, 0.02] for y in (0.95, 1.05, 1.15)], "forearm_l")
    _add_pts([[-0.29, y, 0.02] for y in (0.95, 1.05, 1.15)], "forearm_r")
    _add_pts([[0.0, 1.83, 0.0], [0.01, 1.82, 0.0], [-0.01, 1.82, 0.0]], "head")

    verts = np.asarray(verts_list, dtype="<f4")
    joints0 = np.asarray(j_list, dtype="<u2")
    weights0 = np.asarray(w_list, dtype="<f4")
    indices = np.asarray(tri_list, dtype="<u4").reshape(-1)

    d_verts = np.array([[0.0, 1.55, 0.0], [0.01, 1.55, 0.0], [0.0, 1.56, 0.0]], dtype="<f4")
    d_idx = np.array([0, 1, 2], dtype="<u4")
    d_j0 = np.zeros((3, 4), dtype="<u2")
    d_w0 = np.array([[1.0, 0.0, 0.0, 0.0]] * 3, dtype="<f4")

    ibms = np.zeros((len(joint_specs), 16), dtype="<f4")
    for ji in range(len(joint_specs)):
        G_m = np.eye(4, dtype=np.float64)
        G_m[:3, 3] = world_pos[ji]
        ibms[ji] = np.linalg.inv(G_m).astype(np.float32).reshape(16, order="F")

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

    d_pos = _add(d_verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    d_ind = _add(d_idx, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    d_j = _add(d_j0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    d_w = _add(d_w0, pygltflib.FLOAT, pygltflib.VEC4)

    pos_acc = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, bounds=True)
    idx_acc = _add(indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR)
    j0_acc = _add(joints0, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4)
    w0_acc = _add(weights0, pygltflib.FLOAT, pygltflib.VEC4)
    ibm_acc = _add(ibms, pygltflib.FLOAT, pygltflib.MAT4)

    dummy_prim = pygltflib.Primitive(
        attributes=pygltflib.Attributes(POSITION=d_pos, JOINTS_0=d_j, WEIGHTS_0=d_w),
        indices=d_ind,
    )
    body_prim = pygltflib.Primitive(
        attributes=pygltflib.Attributes(POSITION=pos_acc, JOINTS_0=j0_acc, WEIGHTS_0=w0_acc),
        indices=idx_acc,
    )

    if hero_mesh_index == 0:
        meshes = [pygltflib.Mesh(name="HeroBody", primitives=[body_prim])]
        mesh_nodes = [len(nodes)]
        nodes.append(pygltflib.Node(name="HeroBody", mesh=0, skin=0, children=[]))
    else:
        meshes = [
            pygltflib.Mesh(name="EyeL", primitives=[dummy_prim]),
            pygltflib.Mesh(name="EyeR", primitives=[dummy_prim]),
            pygltflib.Mesh(name="HeroBody", primitives=[body_prim]),
        ]
        m0 = len(nodes)
        nodes.append(pygltflib.Node(name="EyeL", mesh=0, skin=0, children=[]))
        m1 = len(nodes)
        nodes.append(pygltflib.Node(name="EyeR", mesh=1, skin=0, children=[]))
        m2 = len(nodes)
        nodes.append(pygltflib.Node(name="HeroBody", mesh=2, skin=0, children=[]))
        mesh_nodes = [m0, m1, m2]

    root_container = len(nodes)
    nodes.append(pygltflib.Node(name="HeroContainer", children=[0] + mesh_nodes))

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[root_container])],
        nodes=nodes,
        skins=[pygltflib.Skin(joints=list(range(len(joint_specs))), inverseBindMatrices=ibm_acc)],
        meshes=meshes,
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    gltf.save_binary(str(out_path))
    return out_path


def _write_synthetic_soma77_npz(out_path: Path, *, n_frames: int = 120, fps: float = 30.0) -> Path:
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
    for f in range(n_frames):
        shift = np.array([0.014 * math.sin(phase[f]), 0.018 * math.sin(2.0 * phase[f]), 1.15 * t[f]])
        W_src[f, :, :3, 3] += shift[None]
        # Head bobble jitter to verify vestibulo-ocular damping
        W_src[f, sni["Head"], :3, :3] = _axis_angle_rot((1.0, 0.0, 0.0), math.radians(8.0 * math.sin(2.0 * phase[f])))
        for s_prefix, ph in (("Left", phase[f]), ("Right", phase[f] + math.pi)):
            lift = max(0.0, math.sin(ph)) * 0.07
            stride_z = 0.25 * math.cos(ph)
            # Strong heel-strike (+20 deg) and ball push-off (-40 deg)
            pitch = math.radians(20.0) if math.cos(ph) > 0 else math.radians(-40.0)
            R_ft = _axis_angle_rot((1.0, 0.0, 0.0), pitch)
            ji_f = sni[f"{s_prefix}Foot"]
            ji_b = sni[f"{s_prefix}ToeBase"]
            ji_e = sni[f"{s_prefix}ToeEnd"]
            W_src[f, ji_f, 1, 3] = W_bind[ji_f, 1, 3] + lift
            W_src[f, ji_f, 2, 3] += stride_z
            W_src[f, ji_f, :3, :3] = R_ft
            # Move ball/toe along pitched foot vector
            v_fb = W_bind[ji_b, :3, 3] - W_bind[ji_f, :3, 3]
            W_src[f, ji_b, :3, 3] = W_src[f, ji_f, :3, 3] + _axis_angle_rot((1.0, 0.0, 0.0), -pitch) @ v_fb
            W_src[f, ji_e, :3, 3] = W_src[f, ji_b, :3, 3] + np.array([0.0, 0.0, 0.07])
            # Contralateral hand swing
            hand_nm = "RightHand" if s_prefix == "Left" else "LeftHand"
            W_src[f, sni[hand_nm], 2, 3] += 0.14 * math.cos(ph)

    np.savez(
        str(out_path),
        W_src=W_src.astype(np.float32),
        W_bind=W_bind.astype(np.float32),
        joint_names=np.array(joint_names),
        fps=np.array([fps], dtype=np.float32),
    )
    return out_path


def test_compile_clean_3rocker_feet_welds_seams_measures_landmarks_and_validates_errors(
    tmp_path: Path,
) -> None:
    glb_path = _build_rich_biped_glb(tmp_path / "warden.glb")
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        glb_path, target_height_m=1.83, add_weapon_sockets=True
    )

    spec = FHS.compile_clean_3rocker_feet(gltf, meta, hero_mesh_index=2, modify_weights=True)
    assert set(spec["landmarks"]) == {"l", "r"}
    assert spec["stats"]["modified_verts"] > 0
    for s in ("l", "r"):
        lm = spec["landmarks"][s]
        assert lm["L_boot_m"] >= 0.15
        assert 0.58 <= lm["mtp_frac"] <= 0.76
        assert spec["stats"]["sides"][s]["pushoff_44deg_max_stretch"] < 2.0

    # Read-only mode modifies zero vertices
    spec_ro = FHS.compile_clean_3rocker_feet(gltf, meta, hero_mesh_index=2, modify_weights=False)
    assert spec_ro["stats"]["modified_verts"] == 0

    # Error clause: out-of-range mesh index
    with pytest.raises(FHS.FootHeadStabilizerError) as exc_mesh:
        FHS.compile_clean_3rocker_feet(gltf, meta, hero_mesh_index=99)
    assert exc_mesh.value.evidence["clause"] == "foot_mesh_missing"

    # Error clause: missing foot joints
    bad_meta = dict(meta, joint_names=[n for n in meta["joint_names"] if n != "toe_r"])
    with pytest.raises(FHS.FootHeadStabilizerError) as exc_j:
        FHS.compile_clean_3rocker_feet(gltf, bad_meta, hero_mesh_index=2)
    assert exc_j.value.evidence["clause"] == "foot_joints_missing"


def test_vestibulo_ocular_head_stabilization_attenuates_wobble_and_validates_range(
    tmp_path: Path,
) -> None:
    glb_path = _build_rich_biped_glb(tmp_path / "warden_head.glb")
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(glb_path, target_height_m=1.83)
    wb = meta["world_bind_matrices"]
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    F = 40
    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (F, len(wb), 4, 4)).copy()
    j_hd = ni["head"]
    for f in range(F):
        ang = math.radians(12.0 * math.sin(2.0 * math.pi * f / 20.0))
        dR = _axis_angle_rot((1.0, 0.0, 0.0), ang) @ _axis_angle_rot((0.0, 1.0, 0.0), 0.7 * ang)
        G_w[f, j_hd, :3, :3] = dR @ wb[j_hd][:3, :3]

    diag_hi = FHS.apply_vestibulo_ocular_head_stabilization(
        G_w.copy(), wb, ni, head_stabilization=0.90, gaze_pitch_deg=-3.0, gaze_yaw_deg=4.0
    )
    assert diag_hi["before_pitch_yaw_roll_deg"][0] > 15.0
    assert diag_hi["after_pitch_yaw_roll_deg"][0] < 3.5

    diag_zero = FHS.apply_vestibulo_ocular_head_stabilization(
        G_w.copy(), wb, ni, head_stabilization=0.0, preserve_mean_head_posture=False
    )
    assert diag_zero["after_pitch_yaw_roll_deg"][0] > 15.0

    # Missing neck branch + missing head branch
    ni_no_neck = {k: v for k, v in ni.items() if k != "neck"}
    diag_nn = FHS.apply_vestibulo_ocular_head_stabilization(G_w.copy(), wb, ni_no_neck, head_stabilization=0.8)
    assert diag_nn["head_stabilization"] == 0.8
    diag_nh = FHS.apply_vestibulo_ocular_head_stabilization(G_w.copy(), wb, {"hips": 0}, head_stabilization=0.8)
    assert diag_nh["after_pitch_yaw_roll_deg"] == [0.0, 0.0, 0.0]

    # Out-of-range refusal clause
    for bad_val in (-0.1, 1.5, float("nan"), True):
        with pytest.raises(FHS.FootHeadStabilizerError) as exc:
            FHS.apply_vestibulo_ocular_head_stabilization(G_w.copy(), wb, ni, head_stabilization=bad_val)
        assert exc.value.evidence["clause"] == "head_stabilization_out_of_range"


def test_unlocked_3rocker_retarget_and_pmbank_synthesis_walk_run_and_cross_rig(
    tmp_path: Path,
) -> None:
    src_glb = _build_rich_biped_glb(tmp_path / "src_warden.glb", elbow_bend_z=0.02, hero_mesh_index=2)
    tgt_glb = _build_rich_biped_glb(tmp_path / "tgt_knight.glb", elbow_bend_z=0.14, hero_mesh_index=0)
    npz_path = _write_synthetic_soma77_npz(tmp_path / "walk_10s.npz", n_frames=120, fps=30.0)

    g_src, m_src = GMB.prepare_canonical_identity_rig_glb(src_glb, target_height_m=1.83, add_weapon_sockets=True)
    cal_src = SPC.extract_biped_rig_calibration(g_src, m_src)
    cal_src["n_palm_local"] = {"l": np.array([-1.0, 0.0, 0.0]), "r": np.array([1.0, 0.0, 0.0])}
    cal_src["u_rad_local"] = {"l": np.array([0.0, 0.0, 1.0]), "r": np.array([0.0, 0.0, 1.0])}
    foot_spec_src = FHS.compile_clean_3rocker_feet(g_src, m_src, hero_mesh_index=2)

    ret = FHS.retarget_soma77_unlocked_3rocker(
        npz_path, g_src, m_src, cal_src, clip_name="walk_unlocked", foot_spec=foot_spec_src
    )
    assert ret["G_world_60"].shape[0] > 100

    # Distill a 1,584 B pmbank via mocap_glb_retarget then synthesize via synthesize_pmbank_3rocker
    distilled = MGR.distill_walk_clip_to_pmbank_v86(ret, m_src, cal_src)
    pmbank = distilled["pmbank_bytes"]
    assert len(pmbank) == 1584

    # Synthesize walk on source rig with finger curl, arm shaping, and foot clamp
    cal_src["finger_curl_axis_local"] = {
        "finger_l_index_0": np.array([1.0, 0.0, 0.0]),
        "finger_r_index_0": np.array([1.0, 0.0, 0.0]),
    }
    walk_out = FHS.synthesize_pmbank_3rocker(
        pmbank,
        g_src,
        m_src,
        cal_src,
        foot_spec=foot_spec_src,
        clip_name="warden_walk_v4",
        hero_mesh_index=2,
        is_run=False,
        n_cycles=2.0,
        arm_swing_scale=0.85,
        elbow_flex_scale=1.10,
        arm_abduct_deg=5.0,
        torso_pitch_add_deg=4.0,
        curl_fingers_deg=25.0,
        clamp_foot_x_range_r=(-0.18, 0.05),
        min_arm_chest_clear_deg=4.0,
        head_stabilization=0.90,
    )
    assert walk_out["diagnostics"]["source_pmbank_bytes"] == 1584
    assert walk_out["diagnostics"]["aerial_flight_peak_mm"] == 0.0
    assert walk_out["diagnostics"]["foot_rocker"]["max_mtp_deg"] >= 0.0
    assert np.all(np.isfinite(walk_out["G_world_60"]))

    # Synthesize run on cross-character target rig (mesh index 0 breastplate guard + bind arm alignment)
    g_tgt, m_tgt = GMB.prepare_canonical_identity_rig_glb(tgt_glb, target_height_m=1.95, add_weapon_sockets=False)
    cal_tgt = SPC.extract_biped_rig_calibration(g_tgt, m_tgt)
    cal_tgt["n_palm_local"] = {"l": np.array([-1.0, 0.0, 0.0]), "r": np.array([1.0, 0.0, 0.0])}
    cal_tgt["u_rad_local"] = {"l": np.array([0.0, 0.0, 1.0]), "r": np.array([0.0, 0.0, 1.0])}
    foot_spec_tgt = FHS.compile_clean_3rocker_feet(g_tgt, m_tgt, hero_mesh_index=0)

    arm_align = FHS.build_arm_bind_alignment(cal_src, cal_tgt)
    assert set(arm_align) == {"ua_l", "ua_r", "fa_l", "fa_r"}

    run_out = FHS.synthesize_pmbank_v4_3rocker(
        pmbank,
        g_tgt,
        m_tgt,
        cal_tgt,
        foot_spec=foot_spec_tgt,
        source_cal=cal_src,
        clip_name="knight_run_v4",
        hero_mesh_index=0,
        is_run=True,
        n_cycles=1.5,
        kappa_Fr=1.4,
        head_stabilization=0.85,
    )
    assert run_out["diagnostics"]["froude_lam_leg"] > 1.0
    assert np.all(np.isfinite(run_out["G_world_60"]))

    # Refusal clause: invalid foot_spec
    with pytest.raises(FHS.FootHeadStabilizerError) as exc_fs:
        FHS.synthesize_pmbank_3rocker(pmbank, g_src, m_src, cal_src, foot_spec={})
    assert exc_fs.value.evidence["clause"] == "foot_rocker_spec_missing"
