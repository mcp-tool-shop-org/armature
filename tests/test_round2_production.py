"""Synthetic negative controls for the Round-2 real-asset compiler."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from armature_core import grasp as G
from armature_core import production_round2 as P


ROUND2_CLAUSE_WORDS = (
    "arachnid_claw_unreachable", "claw_mesh_contact_missing",
    "clearance_empty_population", "palm_basis_missing",
    "pmbank85_4_non_finite", "pmbank85_4_schema",
    "pouch_mask_over_census", "production_input_missing",
    "real_asset_certification_failed", "serialized_clip_missing",
    "serialized_linear_keys", "serialized_time_mismatch",
)


def _bind_arm(side="r", supinated=False):
    sign = -1.0 if side == "r" else 1.0
    pf = np.array([sign*.25, 1.20, 0.0])
    pw = pf + np.array([sign*.06, -.21, .02])
    Gf = G.anatomical_bone_frame(pf, pw, [0, 0, 1])
    Gh = Gf.copy(); Gh[:3, 3] = pw
    if supinated:
        Gh[:3, :3] = Rotation.from_rotvec([np.pi/2, 0, 0]).as_matrix() @ Gh[:3, :3]
    return Gf, Gh


def test_medial_palm_solver_is_measured_and_zero_wrist_twist():
    for side in ("l", "r"):
        Gf, Gh = _bind_arm(side)
        sign = -1.0 if side == "r" else 1.0
        n_local = np.array([-sign, 0., 0.])
        r_local = np.array([0., 0., 1.])
        out = G.solve_medial_palm_alignment(Gf, Gh, Gh[:3, 3], Gh[:3, 3]+[0, -.2, .03],
                                            n_local, r_local, side)
        assert out["medial_dot"] >= .88
        assert out["wrist_axial_twist_deg"] < 1e-10
        assert np.allclose(out["hand"][:3, 3], Gh[:3, 3]+[0, -.2, .03])


def test_medial_solver_handles_supinated_bind_without_angle_table():
    Gf, Gh = _bind_arm("r", supinated=True)
    hand = Gh[:3, 3]
    index = hand + np.array([.025, -.07, .045])
    pinky = hand + np.array([-.018, -.07, -.040])
    n_local, r_local = G.measured_palm_basis(Gh, hand, index, pinky, "r")
    out = G.solve_medial_palm_alignment(Gf, Gh, Gh[:3, 3], Gh[:3, 3]+[.01, -.2, .04],
                                        n_local, r_local, "r")
    assert out["medial_dot"] >= .88
    assert out["wrist_axial_twist_deg"] == 0.0


def test_pmbank85_4_schema_and_k4_evaluation(tmp_path):
    raw = bytearray(1414)
    raw[:8] = b"PMB854\x00\x00"
    walk = np.zeros((27, 12), dtype="<f2")
    walk[6, 0] = np.float16(np.radians(10.0))
    walk[6, 1] = np.float16(np.radians(2.0))
    raw[712:1360] = walk.tobytes()
    path = tmp_path / "walk.pmbank"
    path.write_bytes(raw)
    bank = P.load_warden_pmbank85_4(path)
    measured = P.evaluate_pmbank85_4(bank, np.array([0., .25, .5]))
    np.testing.assert_allclose(measured["knee_l_deg"], [12., 10., 8.], atol=0.002)
    bad = tmp_path / "bad.pmbank"
    bad.write_bytes(b"bad")
    with pytest.raises(G.GraspError) as err:
        P.load_warden_pmbank85_4(bad)
    assert err.value.evidence["clause"] == "pmbank85_4_schema"


def test_claw_measurement_uses_floor_mesh_not_joint_head():
    names = ["core_0"] + [f"leg_1_l_{k}" for k in range(3)]
    wb = [np.eye(4)]
    for k, y in enumerate((.46, .39, .265)):
        M = np.eye(4); M[:3, 3] = [.35, y, .45]; wb.append(M)
    V = np.array([[.35, .265, .45], [.35, .003, .45], [.35, .001, .45]])
    J = np.zeros((3, 4), dtype=int); J[:, 0] = 3
    W = np.zeros((3, 4)); W[:, 0] = 1.
    claws = P._measure_arachnid_claws(V, J, W, names, wb)
    assert claws["leg_1_l"]["tip_bind"][1] == 0.0
    assert claws["leg_1_l"]["tip_bind"][1] != wb[3][1, 3]


def test_pouch_mask_reconciles_rounded_bounds_to_exact_dense_census():
    rng = np.random.default_rng(86)
    V = rng.uniform(-.5, .5, size=(20000, 3))
    V[:, 1] = rng.uniform(.7, 1.2, len(V))
    V[:, 2] = rng.uniform(-.3, .3, len(V))
    # Deterministic in-box population, then arbitrary exterior points.
    V[:19718, 0] = np.linspace(-.238, -.141, 19718)
    V[:19718, 1] = .9
    V[:19718, 2] = 0.
    V[19718:, 0] = .35
    J = np.zeros((len(V), 4), dtype=int)
    W = np.zeros((len(V), 4)); W[:, 0] = 1.
    mask = P.warden_pouch_mask(V, J, W, ["hips"])
    assert mask.sum() == 19725


def test_stance_drift_catches_a_one_millimetre_anchor_break():
    names = ["foot_l", "toe_l"]
    world = np.zeros((3, 2, 4, 4))
    world[:, :, 3, 3] = 1.
    world[2, 0, :3, 3] = [.001, 0, 0]
    report = P.stance_drift_metrics(world, names, {"l": np.ones(3, dtype=bool)})
    assert report["ankle_drift_max_m"] == .001
