"""Contact evidence must be independent of the observed socket."""
import json

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from conftest import load_ok_payload
from armature_core import grasp as G
from armature_core import cli, grasp_gltf as gg
from pygltflib import GLTF2, Asset, Node, Skin


def _frames():
    prop = np.tile(np.eye(4), (6, 1, 1))
    prop[:, :3, :3] = Rotation.from_euler("z", np.arange(6)[:, None] * 30., degrees=True).as_matrix()
    prop[:, :3, 3] = np.arange(18).reshape(6, 3) * 0.02
    tip = prop[:, :3, 3] + prop[:, :3, 1] * .11
    return dict(primary_world=prop, secondary_xyz=tip, offset_m=[0, .11, 0],
                times_s=np.array([0., .02, .03, .06, .15, .20]), tolerance_mm=.01)


def test_sideways_drift_preserves_distance_and_breaks_contact():
    take = _frames()
    clean = G.measure_mount(**take)
    assert clean["pass"] and clean["first_failure"] is None
    prop, point = take["primary_world"], take["secondary_xyz"]
    # Rotating a point about the primary does not change scalar spacing.
    point[2] = prop[2, :3, 3] + prop[2, :3, 0] * .11
    assert np.linalg.norm(point[2] - prop[2, :3, 3]) == pytest.approx(.11)
    point[1, 0] += .005
    report = G.measure_mount(**take)
    assert not report["pass"] and report["failed_samples"] == 2
    assert report["first_failure"]["error_mm"] == pytest.approx(5.)
    assert report["worst"]["time_s"] == .03
    assert report["worst"]["error_mm"] == pytest.approx(np.sqrt(2) * 110)
    json.dumps(report, allow_nan=False)
    held = G.measure_mount(**take, active=[True, False, False, True, True, True])
    assert held["pass"] and held["released"] == 2 and held["held"] == 4
    point[3, 1] -= .005
    assert G.measure_mount(**take, active=[True, False, False, True, True, True])["first_failure"]["sample"] == 3


def test_grip_scaled_and_translated_through_actor_space():
    take = _frames()
    prop = take["primary_world"]
    prop[:, :3, :3] *= 2
    prop[:, :3, 3] += [7, 0, -5]
    take["secondary_xyz"] = 2 * take["secondary_xyz"] - (prop[:, :3, 3] - [7, 0, -5]) + [7, 0, -5]
    assert G.measure_mount(**take)["pass"]
    take["secondary_xyz"][0, 2] += .003
    assert G.measure_mount(**take)["first_failure"]["error_mm"] == pytest.approx(3.)


@pytest.mark.parametrize("key,value,clause", [
    ("times_s", [0, 1, 1, 2, 3, 4], "mount_time_order"),
    ("times_s", [-1, 0, 1, 2, 3, 4], "mount_time_order"),
    ("offset_m", [0., np.nan, 0.], "numeric_array_not_finite"),
    ("primary_world", [], "mount_frames"),
    ("primary_world", np.zeros((6, 4, 4)), "mount_frame_invalid"),
    ("tolerance_mm", -1, "mount_tolerance"), ("tolerance_mm", np.inf, "mount_tolerance"),
    ("active", [False] * 6, "mount_hold_missing"),
    ("active", [True], "mount_hold_missing"),
    ("active", [1] * 6, "mount_hold_missing"),
])
def test_invalid_data_never_counts_as_a_held_contact(key, value, clause):
    take = _frames()
    take[key] = value
    with pytest.raises(G.GraspError) as bad:
        G.measure_mount(**take)
    assert bad.value.evidence["clause"] == clause


@pytest.fixture
def arc(tmp_path):
    # Prop rotates 90 degrees. The second socket travels on the chord,
    # meeting the handle exactly at both keys but missing the circular arc.
    scene = GLTF2(asset=Asset(version="2.0"),
                  nodes=[Node(name="root", children=[1, 2]), Node(name="handle"),
                         Node(name="palm")], skins=[Skin(joints=[0, 1, 2])])
    gg.write_inverse_bind_matrices(scene, 0, np.tile(np.eye(4), (3, 1, 1)))
    poses = np.tile(np.eye(4), (3, 3, 1, 1))
    poses[1:, 1, :3, :3] = Rotation.from_rotvec([0., 0., np.pi / 2]).as_matrix()
    poses[0, 2, 1, 3] = .11
    poses[1:, 2, 0, 3] = -.11
    gg.add_linear_trs_animation(scene, "turn", poses, [0, 1, 2], fps=4)
    path = tmp_path / "arc.glb"
    scene.save_binary(str(path))
    return path


def test_cli_detects_between_keys_and_reports_deliberate_release(arc, capsys):
    argv = ["mocap-gate", "contact", str(arc), "--clip", "turn",
            "--primary", "handle", "--secondary", "palm", "--offset-mm", "0", "110", "0",
            "--tolerance-mm", "0.001"]
    assert cli.main(argv + ["--substeps", "1"]) == 0
    receipt = load_ok_payload(capsys.readouterr().out, prefix="MOCAP_GATE_OK")
    assert receipt["pass"] and receipt["held"] == 3
    assert cli.main(argv) == 2
    failure = json.loads(capsys.readouterr().out.split("MOCAP_GATE_HALT ")[1])
    assert failure["gate"] == "GRASP"
    metrics = failure["evidence"]["metrics"]
    assert metrics["worst"]["error_mm"] == pytest.approx(110 * (1 - np.sqrt(.5)))
    assert metrics["first_failure"]["time_s"] == .125
    assert metrics["worst"]["key_position"] == .5
    assert cli.main(argv + ["--hold", "0", "0", "--hold", "1", "2", "--json"]) == 0
    held = json.loads(capsys.readouterr().out)
    assert held["pass"] and held["released"] == 1 and held["held"] == 4


@pytest.mark.parametrize("changes,clause", [
    ({"primary": "palm"}, "mount_names"), ({"secondary": "absent"}, "mount_nodes"),
    ({"substeps": 0}, "clip_substeps"), ({"substeps": 9}, "clip_substeps"),
    ({"holds": [[0, 3]]}, "mount_range"), ({"holds": [[1, 0]]}, "mount_range"),
    ({"path": "missing.glb"}, "mount_clip"),
])
def test_malformed_contact_request(arc, changes, clause):
    args = dict(path=arc, clip="turn", primary="handle", secondary="palm", offset_mm=[0, 110, 0],
                tolerance_mm=.001)
    with pytest.raises(G.GraspError) as bad:
        gg.audit_mount(**{**args, **changes})
    assert bad.value.evidence["clause"] == clause


def test_ambiguous_or_unskinned_source_cannot_measure_contact(arc):
    doc = GLTF2.load_binary(str(arc))
    doc.animations.append(doc.animations[0])
    doc.save_binary(str(arc))
    with pytest.raises(G.GraspError, match="uniquely named"):
        gg.audit_mount(arc, "turn", "handle", "palm", [0, 110, 0], tolerance_mm=.1)
    doc.skins = []
    doc.save_binary(str(arc))
    with pytest.raises(G.GraspError, match="exactly one skin"):
        gg.audit_mount(arc, "turn", "handle", "palm", [0, 110, 0], tolerance_mm=.1)


def test_animated_scale_moves_local_target_with_the_prop(arc):
    doc = GLTF2.load_binary(str(arc))
    # Replace root translation with a scale track using its own time keys.
    channel = doc.animations[0].channels[1]
    channel.target.path = "scale"
    sampler = doc.animations[0].samplers[channel.sampler]
    sampler.output = gg._append_accessor(doc, np.array([[1., 1., 1.], [2., 2., 2.], [3., 3., 3.]]),
                                         5126, "VEC3", target=None)
    doc.animations[0].channels.pop(0)
    doc.save_binary(str(arc))
    held = gg.audit_mount(arc, "turn", "handle", "palm", [0, 110, 0],
                          tolerance_mm=.001, holds=[[2, 2]])
    assert held["pass"]
    assert held["worst"]["expected_world_m"][0] == pytest.approx(-.33)
