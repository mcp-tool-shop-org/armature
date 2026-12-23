"""Synthetic falsification tests for the five-finger / two-handed grasp solver."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from armature_core import grasp as G


def _tube(points, radii, sides=10):
    """Two disconnected cylindrical walls sampled at the supplied axial ring points."""
    verts, faces = [], []
    # Tubes run along Y; this fixture is deliberately not edge-welded across its walls.
    for radius in radii:
        base = len(verts)
        for y in points:
            for k in range(sides):
                a = 2.0 * np.pi * k / sides
                verts.append([radius * np.cos(a), y, radius * np.sin(a)])
        for j in range(len(points)-1):
            for k in range(sides):
                a = base + j*sides + k
                b = base + j*sides + (k+1) % sides
                c = base + (j+1)*sides + (k+1) % sides
                d = base + (j+1)*sides + k
                faces.extend(([a, b, c], [a, c, d]))
    return np.array(verts, float), np.array(faces, dtype=np.int64)


def _double_wall_hand():
    verts, faces, bones = [], [], {}
    names = [f"forearm_l", "hand_l"] + [f"finger_l_{d}_{i}" for d in G.FINGERS for i in range(3)]
    # Palm/forearm tube, disconnected from all five digit tubes in this synthetic fixture.
    palm, pf = _tube(np.linspace(-0.025, 0.13, 9), [0.012, 0.008])
    verts.extend(palm), faces.extend(pf)
    bones["forearm_l"] = G.Bone("forearm_l", None, [0, .13, 0], [0, .06, 0], .010)
    bones["hand_l"] = G.Bone("hand_l", "forearm_l", [0, .06, 0], [0, .01, 0], .010)
    for di, digit in enumerate(G.FINGERS):
        x = .065 + .040 * di
        lengths = (.018, .016, .014)
        heads = [np.array([x, .01 - sum(lengths[:i]), 0.0]) for i in range(3)]
        for i in range(3):
            name = f"finger_l_{digit}_{i}"
            bones[name] = G.Bone(name, "hand_l" if i == 0 else f"finger_l_{digit}_{i-1}",
                                 heads[i], heads[i] + [0, -lengths[i], 0], .006)
        tube, tf = _tube(np.linspace(.014, -.052, 8), [.008, .004])
        tube[:, 0] += x
        offset = len(verts)
        verts.extend(tube)
        faces.extend(tf + offset)
    V = np.asarray(verts)
    F = np.asarray(faces)
    J = np.zeros((len(V), 4), dtype=np.uint16)
    W = np.zeros((len(V), 4), dtype=np.float32)
    W[:, 0] = 1.0
    return V, F, J, W, names, bones


def test_double_walls_receive_identical_rows_and_digit_supports_are_disjoint():
    V, F, J, W, names, bones = _double_wall_hand()
    result = G.compile_clean_5finger_hands(V, F, J, W, names, bones, "l")
    assert result.diagnostics["shell_bridge_pairs"] > 100
    a, b = result.shell_pairs[:, 0], result.shell_pairs[:, 1]
    assert np.array_equal(result.J0[a], result.J0[b])
    assert np.array_equal(result.W0[a], result.W0[b])
    assert np.max(np.abs(result.W0.sum(axis=1, dtype=np.float64)-1.0)) <= 1e-6
    assert result.diagnostics["max_G_bind_IBM_identity_residual"] < 1e-12

    idx = {n: i for i, n in enumerate(names)}
    thumb = idx["finger_l_thumb_0"]
    index = idx["finger_l_index_0"]
    # No vertex can carry the two corrupted source influences after recompilation.
    w_thumb = ((result.J0 == thumb) * result.W0).sum(axis=1)
    w_index = ((result.J0 == index) * result.W0).sum(axis=1)
    assert not ((w_thumb > .10) & (w_index > .10)).any()
    assert np.all((result.W0 >= 0.0) & (result.W0 <= 1.0))
    rigid = V[:, 1] >= .10
    assert np.allclose(result.W0[rigid, 0], 1.0)
    for vertex in range(len(V)):
        influenced_digits = {names[j].split("_")[2] for j, w in zip(result.J0[vertex], result.W0[vertex])
                             if w > 1e-8 and names[j].startswith("finger_l_")}
        assert len(influenced_digits) <= 1


def _simple_arm(side="r", shoulder=(0., 1.4, 0.)):
    s = np.asarray(shoulder, float)
    e = s + [0, -.24, 0]
    w = e + [0, -.22, 0]
    Gu = G.anatomical_bone_frame(s, e, [1, 0, 0])
    Gf = G.anatomical_bone_frame(e, w, [1, 0, 0])
    Gh = G.anatomical_bone_frame(w, w + [0, -.06, 0], [1, 0, 0])
    return G.ArmBind.from_matrices(side, Gu, Gf, Gh)


def test_bounded_arm_has_zero_twist_and_exact_rotational_fk():
    bind = _simple_arm()
    target = bind.G_hand.copy()
    target[:3, 3] = [.10, 1.04, .10]
    solved = G.solve_arm_bounded(bind, target)
    assert 20 <= solved.elbow_flex_deg <= 95
    assert solved.wrist_bend_deg <= 25
    assert solved.wrist_twist_deg == 0.0
    assert solved.diagnostics["fk_wrist_error_m"] < 1e-12
    # The exact same local wrist decomposition used by the export gate.
    Rf = solved.world["forearm_r"][:3, :3]
    Rh = solved.world["hand_r"][:3, :3]
    A = bind.R_forearm.T @ bind.R_hand
    Q = A.T @ Rf.T @ Rh
    _, _, bend, twist = G.swing_twist_y(Q)
    assert bend <= 25
    assert abs(twist) < 1e-10


def test_arm_rejects_an_unreachable_hip_target_instead_of_clipping():
    bind = _simple_arm()
    target = bind.G_hand.copy()
    target[:3, 3] = [0., .80, 0.]
    with pytest.raises(G.GraspError) as err:
        G.solve_arm_bounded(bind, target)
    assert err.value.evidence["clause"] == "ik_target_unreachable"


def _cylinder_hand_bones():
    bones = {}
    axis = np.array([0., 1., 0.])  # pommel direction; u_blade=-Y
    radial = np.array([1., 0., 0.])
    tangent = np.cross(axis, radial)
    rho = .026
    for di, digit in enumerate(G.WRAP_FINGERS):
        z0 = .020 + .016 * di
        p0 = rho * radial + axis * z0
        points = [p0]
        # A measured 8-degree rest bend per joint; target chord lengths are what matter.
        for k, length in enumerate((.024, .019, .015)):
            delta = length / rho
            direction = np.cos(delta * k) * tangent + np.sin(delta * k) * radial
            points.append(points[-1] + length * direction)
        for k in range(3):
            name = f"finger_r_{digit}_{k}"
            parent = "hand_r" if k == 0 else f"finger_r_{digit}_{k-1}"
            bones[name] = G.Bone(name, parent, points[k], points[k+1], .006,
                                 flexion_axis=axis)
    thumb_points = [np.array([-.050, 0., 0.]), np.array([-.020, 0., 0.]),
                    np.array([-.004, 0., 0.]), np.array([.010, 0., 0.])]
    for k in range(3):
        name = f"finger_r_thumb_{k}"
        parent = "hand_r" if k == 0 else f"finger_r_thumb_{k-1}"
        bones[name] = G.Bone(name, parent, thumb_points[k], thumb_points[k+1], .007,
                             flexion_axis=axis)
    return bones


def test_cylindrical_wrap_preserves_lengths_and_thumb_cmc_contact():
    bones = _cylinder_hand_bones()
    Gbind = {b.name: G.anatomical_bone_frame(b.head, b.tail, b.flexion_axis)
             for b in bones.values()}
    hand_bind = np.eye(4)
    solved = G.solve_cylindrical_fingers(
        bones, Gbind, hand_bind, hand_bind, side="r", handle_center=[0, 0, 0],
        u_blade=[0, -1, 0], handle_radius=.019,
        thumb_opposition_radial=[-1, 0, 0], root_surface_tolerance_m=1e-8)
    assert solved["details"]["thumb"]["cmc_length_error_m"] < 1e-12
    assert max(solved["distal_hinge_off_axis_deg"].values()) < 1e-9
    for digit in G.FINGERS:
        for k in range(3):
            name = f"finger_r_{digit}_{k}"
            p0 = solved["world"][name][:3, 3]
            p1 = (solved["targets"][f"{digit}_{k+1}"] if k < 2
                  else solved["targets"][f"{digit}_tip"])
            assert abs(np.linalg.norm(p1-p0) - bones[name].length) < 1e-10
            radial = p1 - np.array([0., p1[1], 0.])
            expected = .026 if digit != "thumb" else .026
            assert abs(np.linalg.norm(radial) - expected) < 1e-10


def test_cylindrical_wrap_accepts_anatomical_mcp_head_off_the_cylinder():
    bones = dict(_cylinder_hand_bones())
    b = bones["finger_r_index_0"]
    bones["finger_r_index_0"] = G.Bone(b.name, b.parent, b.head+np.array([.008, 0, 0]),
                                      b.tail, b.radius, b.flexion_axis)
    Gbind = {bone.name: G.anatomical_bone_frame(bone.head, bone.tail, bone.flexion_axis)
             for bone in bones.values()}
    solved = G.solve_cylindrical_fingers(
        bones, Gbind, np.eye(4), np.eye(4), side="r", handle_center=[0, 0, 0],
        u_blade=[0, -1, 0], handle_radius=.019,
        thumb_opposition_radial=[-1, 0, 0], root_surface_tolerance_m=1e-8)
    p0 = solved["targets"]["index_0"]
    p1 = solved["targets"]["index_1"]
    assert np.linalg.norm(p0) > .026
    assert abs(np.linalg.norm(p1-p0)-bones["finger_r_index_0"].length) < 1e-10
    assert abs(np.linalg.norm(p1-np.array([0, p1[1], 0]))-.026) < 1e-10


def test_cylindrical_wrap_rejects_two_digits_that_interpenetrate_each_other():
    bones = dict(_cylinder_hand_bones())
    for di, digit in enumerate(G.WRAP_FINGERS):
        shift = np.array([0., -(.020 + .016*di), 0.])
        for k in range(3):
            name = f"finger_r_{digit}_{k}"
            b = bones[name]
            bones[name] = G.Bone(b.name, b.parent, b.head+shift, b.tail+shift,
                                 b.radius, b.flexion_axis)
    Gbind = {b.name: G.anatomical_bone_frame(b.head, b.tail, b.flexion_axis)
             for b in bones.values()}
    with pytest.raises(G.GraspError) as err:
        G.solve_cylindrical_fingers(
            bones, Gbind, np.eye(4), np.eye(4), side="r", handle_center=[0, 0, 0],
            u_blade=[0, -1, 0], handle_radius=.019,
            thumb_opposition_radial=[-1, 0, 0], root_surface_tolerance_m=1e-8)
    assert err.value.evidence["clause"] == "interdigit_capsule_penetration"


def test_foh_constant_input_is_fixed_point_and_ramp_has_velocity_state():
    dt = 1/60
    R = np.repeat(np.eye(3)[None], 8, axis=0)
    p = np.ones((8, 3)) * [.2, .9, .1]
    pf, Rf = G.filter_pose_foh(p, R, dt=dt)
    assert np.max(np.abs(pf-p)) < 1e-12
    assert np.max(np.abs(Rf-R)) < 1e-12
    p[:, 2] = np.linspace(0, .1, 8)
    pf, _ = G.filter_pose_foh(p, R, dt=dt)
    assert 0 < pf[-1, 2] < p[-1, 2]


def test_foh_sequence_locks_both_sockets_with_constant_hand_relative_transforms():
    right = _simple_arm("r", (0., 1.4, 0.))
    left = _simple_arm("l", (.30, 1.4, 0.))
    p = np.repeat(np.array([[0., 1.08, .12]]), 3, axis=0)
    R = np.repeat(Rotation.from_rotvec([-np.pi/2, 0, 0]).as_matrix()[None], 3, axis=0)
    solved = G.solve_pflug_sequence(
        right, left, p, R,
        palm_contact_bind_r=right.wrist, palm_contact_bind_l=left.wrist,
        palm_radial_asset_r=[1, 0, 0], palm_radial_asset_l=[1, 0, 0],
        obliquity_deg=0.0)
    assert solved["socket_local_matrix_drift_max"] == {
        "SOCKET_weapon_r": 0.0, "SOCKET_pommel_l": 0.0}
    assert max(f["dual_grip_lock_error_m"] for f in solved["frames"]) < 1e-12
    assert np.max(np.linalg.norm(
        solved["world"]["SOCKET_weapon_r"][:, :3, 3] - solved["grip_centers_r"], axis=1)) == 0
    assert np.max(np.linalg.norm(
        solved["world"]["SOCKET_pommel_l"][:, :3, 3] - solved["grip_centers_l"], axis=1)) == 0


def _audit_fixture():
    right = _simple_arm("r", (0., 1.4, 0.))
    left = _simple_arm("l", (.30, 1.4, 0.))
    Hr = right.G_hand.copy(); Hr[:3, 3] = [.10, 1.04, .10]
    Hl = left.G_hand.copy(); Hl[:3, 3] = [.30, 1.04, .10]
    sr = G.solve_arm_bounded(right, Hr)
    sl = G.solve_arm_bounded(left, Hl)
    names = [f"{b}_{s}" for s in ("r", "l") for b in ("upper_arm", "forearm", "hand")]
    names += ["SOCKET_weapon_r", "SOCKET_pommel_l"]
    bind = [right.G_upper, right.G_forearm, right.G_hand,
            left.G_upper, left.G_forearm, left.G_hand]
    ibm = G.inverse_bind_matrices(bind)
    world = np.zeros((1, 8, 4, 4))
    for j, M in enumerate((sr.world["upper_arm_r"], sr.world["forearm_r"], Hr,
                           sl.world["upper_arm_l"], sl.world["forearm_l"], Hl)):
        world[0, j] = M
    world[0, 6, :3, 3] = Hr[:3, 3]
    world[0, 7, :3, 3] = Hl[:3, 3]
    world[0, 6:8, :3, :3] = np.eye(3)
    axis = (Hr[:3, 3]-Hl[:3, 3]); axis /= np.linalg.norm(axis)
    r = np.cross(axis, [0, 0, 1.]); r /= np.linalg.norm(r)
    t = np.cross(axis, r)
    desired = np.array([Hr[:3, 3] + .02*r + .004*axis,
                        Hr[:3, 3] - .01*r + .0173205080756888*t,
                        Hr[:3, 3] - .01*r - .0173205080756888*t])
    V = np.array([right.G_hand @ np.linalg.inv(Hr) @ np.r_[p, 1.] for p in desired])[:, :3]
    F = np.array([[0, 1, 2]])
    J = np.zeros((3, 4), dtype=np.uint16); J[:, 0] = 2
    W = np.zeros((3, 4)); W[:, 0] = 1.
    return V, F, J, W, ibm, world, names, Hr[:3, 3][None], Hl[:3, 3][None]


def test_pre_render_audit_passes_and_detects_a_torn_wrist():
    V, F, J, W, ibm, world, names, ph, pp = _audit_fixture()
    masks = {"r": np.ones(3, dtype=bool), "l": np.zeros(3, dtype=bool)}
    report = G.verify_grip_and_wrist_gates(
        V, F, J, W, ibm, world, names, p_hilt=ph, p_pommel=pp,
        handle_radius={"r": .02, "l": .02}, contact_vertex_mask=masks)
    assert report["pass"]
    assert report["socket_lock_error_max_m"] == 0.0
    assert report["edge_stretch_max_measured"] == pytest.approx(1.0)
    broken = world.copy()
    broken[0, 2, :3, :3] = Rotation.from_rotvec([0, 0, np.radians(80)]).as_matrix()
    with pytest.raises(G.GateGrip) as err:
        G.verify_grip_and_wrist_gates(
            V, F, J, W, ibm, broken, names, p_hilt=ph, p_pommel=pp,
            handle_radius={"r": .02, "l": .02}, contact_vertex_mask=masks)
    assert "wrist_bend" in err.value.evidence["violations"]


def test_pre_render_audit_catches_edge_stretch_independent_of_socket_lock():
    V, F, J, W, ibm, world, names, ph, pp = _audit_fixture()
    desired = G._lbs(V, J, W, world[0, :6], ibm)
    # Give the two synthetic arms identical bind and normal-pose frames so changing only
    # the influence cannot itself change the rest triangle or the normal posed triangle.
    ibm[3:6] = ibm[0:3].copy()
    world[0, 3:6] = world[0, 0:3].copy()
    # Rebind only vertex 2 to the left hand without changing the normal posed triangle.
    V[2] = (np.linalg.inv(ibm[5]) @ np.linalg.inv(world[0, 5])
            @ np.r_[desired[2], 1.])[:3]
    J[2] = [5, 0, 0, 0]
    masks = {"r": np.array([True, True, False]), "l": np.zeros(3, dtype=bool)}
    report = G.verify_grip_and_wrist_gates(
        V, F, J, W, ibm, world, names, p_hilt=ph, p_pommel=pp,
        handle_radius={"r": .02, "l": .02}, contact_vertex_mask=masks)
    assert report["edge_stretch_max_measured"] == pytest.approx(1.0)
    torn = world.copy()
    torn[0, 5, :3, 3] += [.10, .04, -.03]
    with pytest.raises(G.GateGrip) as err:
        G.verify_grip_and_wrist_gates(
            V, F, J, W, ibm, torn, names, p_hilt=ph, p_pommel=pp,
            handle_radius={"r": .02, "l": .02}, contact_vertex_mask=masks)
    assert "triangle_edge_stretch" in err.value.evidence["violations"]
    assert "dual_hand_socket_lock" not in err.value.evidence["violations"]
