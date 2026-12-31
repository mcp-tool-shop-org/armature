"""The motion, character, checkpoint and prompt are independently reviewable."""
import json

import numpy as np
from PIL import Image
from pygltflib import GLTF2, Asset, Mesh, Node
import pytest

from conftest import load_ok_payload
from armature_core import cli, mocap_take as takes
from armature_core.errors import ArmatureError
from armature_core.grasp_gltf import add_linear_trs_animation


@pytest.fixture
def shot(tmp_path):
    actor = tmp_path / "performer.glb"
    doc = GLTF2(asset=Asset(version="2.0"), nodes=[Node(name="root")], meshes=[Mesh()])
    pose = np.tile(np.eye(4), (2, 1, 1, 1))
    pose[1, 0, 0, 3] = 2
    add_linear_trs_animation(doc, "crossing", pose, [0], fps=.2)
    add_linear_trs_animation(doc, "return", pose[::-1].copy(), [0], fps=.2)
    doc.save_binary(str(actor))
    controls = tmp_path / "depth"
    controls.mkdir()
    for i in (5, 3, 1, 4, 2):
        Image.new("L", (32, 16), i).save(controls / f"depth_{i}.png")
    return dict(actor=actor, motion=actor, clip="crossing", frames=controls, camera="fixed-side",
                prompt="Walking toward an old friend", fps=16., start_s=0., seed=17, strength=.9,
                control="depth", model="vace-14b", out=tmp_path / "first")


def _bundle(shot, name, **changes):
    target = shot["out"].parent / name
    take = {**shot, **changes, "out": target}
    assert takes.prepare(**take)["status"] == "prepared"
    return target


def test_full_length_order_prompt_and_checkpoint_reach_sampler(shot):
    for i in range(6, 82):
        Image.new("RGB", (32, 16), (i, i, i)).save(shot["frames"] / f"depth_{i}.png")
    a = _bundle(shot, "a")
    graph = json.loads((a / "graph.json").read_bytes())
    spec = takes.verify(a)
    assert len(spec["frames"]) == 81
    assert graph["8"]["inputs"]["positive"] == ["7", 0]
    assert graph["8"]["inputs"]["latent_image"] == ["7", 2]
    assert graph["7"]["inputs"]["positive"] == ["5", 0]
    assert graph["5"]["inputs"]["text"] == shot["prompt"]
    assert graph["7"]["inputs"]["length"] == 81
    assert graph["1"]["inputs"]["unet_name"] == takes.MODELS["vace-14b"]
    assert graph["8"]["inputs"]["seed"] == 17

    def resolve(link):
        node = graph[link[0]]
        if node["class_type"] == "LoadImage":
            with Image.open(a / "input" / node["inputs"]["image"]) as frame:
                return [frame.getpixel((0, 0))[0]]
        assert node["class_type"] == "BatchImagesNode" and len(node["inputs"]) <= 50
        return [value for edge in node["inputs"].values() for value in resolve(edge)]

    assert resolve(graph["7"]["inputs"]["control_video"]) == list(range(1, 82))
    assert str(shot["actor"]) not in (a / "take.json").read_text()
    assert not list(a.rglob("*.glb"))
    assert not takes.compare(a, a)["paired"]


def test_compare_distinguishes_effective_inputs_from_confounders(shot):
    a = _bundle(shot, "a")
    b = _bundle(shot, "b", prompt="Reluctant to enter")
    comparison = takes.compare(a, b)
    assert comparison["paired"] and comparison["changed_inputs"] == ["prompt"]
    assert not comparison["controls_changed"]
    c = _bundle(shot, "c", model="vace-1.3b")
    assert takes.compare(a, c)["paired"]
    assert not takes.compare(b, c)["paired"]
    assert not takes.compare(a, _bundle(shot, "d", seed=18, prompt="A different walk"))["paired"]
    assert not takes.compare(a, _bundle(shot, "e", clip="return"))["paired"]
    Image.new("L", (32, 16), 30).save(shot["frames"] / "depth_2.png")
    assert not takes.compare(a, _bundle(shot, "f", prompt="Different"))["paired"]
    g = _bundle(shot, "g", clip="return")
    assert takes.compare(a, g)["paired"]
    for i in range(6, 10):
        Image.new("L", (32, 16), 60).save(shot["frames"] / f"depth_{i}.png")
    assert takes.compare(g, _bundle(shot, "h", clip="return"))["changed_settings"] == ["frame_count"]


def test_actor_pair_requires_fresh_controls_and_the_same_motion_donor(shot):
    a = _bundle(shot, "original")
    subject = GLTF2.load_binary(str(shot["actor"]))
    subject.nodes[0].scale = [1., 1.2, 1.]
    taller = shot["actor"].with_name("taller.glb")
    subject.save_binary(str(taller))
    stale = _bundle(shot, "stale", actor=taller)
    assert not takes.compare(a, stale)["paired"]
    Image.new("L", (32, 16), 80).save(shot["frames"] / "depth_1.png")
    b = _bundle(shot, "new", actor=taller)
    result = takes.compare(a, b)
    assert result["paired"] and result["changed_inputs"] == ["actor_sha256"]
    assert takes.verify(a)["clip"] == takes.verify(b)["clip"]


@pytest.mark.parametrize("issue,clause", [("mesh", "actor_mesh"), ("index", "clip_sampler"),
                                         ("clock", "clip_clock")])
def test_unusable_source_does_not_become_a_take(shot, issue, clause):
    model = GLTF2.load_binary(str(shot["actor"]))
    if issue == "mesh":
        model.meshes = []
    elif issue == "index":
        model.animations[0].channels[0].sampler = -1
    else:
        sampler = model.animations[0].samplers[0]
        sampler.input = sampler.output
    model.save_binary(str(shot["actor"]))
    with pytest.raises(ArmatureError) as bad:
        takes.prepare(**shot)
    assert bad.value.evidence["clause"] == clause
    assert not shot["out"].exists()


@pytest.mark.parametrize("override,clause", [
    ({"clip": "absent"}, "clip_selection"),
    ({"model": "image-only"}, "take_input"),
    ({"seed": -1}, "take_settings"),
    ({"strength": 0.}, "take_settings"),
    ({"fps": float("nan")}, "take_settings"),
    ({"start_s": 5.}, "clip_window"),
    ({"start_s": -1.}, "clip_window"),
    ({"prompt": " "}, "take_input"),
    ({"frames": "no-directory-here"}, "take_read"),
    ({"actor": "no-file-here"}, "glb_unreadable"),
])
def test_bad_input_never_leaves_a_runnable_graph(shot, override, clause):
    with pytest.raises(ArmatureError) as bad:
        takes.prepare(**{**shot, **override})
    assert bad.value.evidence["clause"] == clause
    assert not shot["out"].exists()


@pytest.mark.parametrize("problem,clause", [
    ("missing", "frame_count"), ("order", "frame_order"), ("size", "frame_size"),
    ("blank", "static_control"), ("alpha", "frame_alpha"), ("format", "frame_format"),
    ("name", "frame_name"),
])
def test_incomplete_control_sequences_refused(shot, problem, clause):
    frames = shot["frames"]
    f = frames / "depth_1.png"
    if problem == "missing":
        f.unlink()
    elif problem == "order":
        f.rename(frames / "depth_99.png")
    elif problem == "name":
        f.rename(frames / "unknown.png")
    elif problem == "blank":
        for file in frames.glob("*.png"):
            Image.new("RGB", (32, 16)).save(file)
    elif problem == "alpha":
        Image.new("RGBA", (32, 16)).save(f)
    elif problem == "format":
        Image.new("L", (32, 16)).save(f, "JPEG")
    else:
        Image.new("L", (16, 16)).save(f)
    with pytest.raises(ArmatureError) as bad:
        takes.prepare(**shot)
    assert bad.value.evidence["clause"] == clause
    assert not shot["out"].exists()


def test_cli_and_altered_evidence(shot, capsys):
    argv = ["mocap-gate", "prepare"]
    for name, value in shot.items():
        argv.extend(["--" + name.replace("_", "-"), str(value)])
    assert cli.main(argv + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["frames"] == 5
    assert cli.main(argv) == 2
    assert "take_exists" in capsys.readouterr().out
    a = shot["out"]
    b = _bundle(shot, "other", prompt="Brightly")
    assert cli.main(["mocap-gate", "compare", str(a), str(b)]) == 0
    receipt = load_ok_payload(capsys.readouterr().out, prefix="MOCAP_GATE_OK")
    assert receipt["paired"] and receipt["changed_inputs"] == ["prompt"]
    graph = a / "graph.json"
    graph.write_text("{}", encoding="utf8")
    with pytest.raises(ArmatureError, match="graph differs"):
        takes.verify(a)
    next((b / "input").rglob("0002.png")).write_bytes(b"wrong order")
    with pytest.raises(ArmatureError, match="Control 2"):
        takes.verify(b)
    with pytest.raises(ArmatureError, match="Cannot verify"):
        takes.verify(a / "absent")
    (a / "take.json").write_text('{"format":"other"}', encoding="utf8")
    with pytest.raises(ArmatureError, match="Unknown take"):
        takes.verify(a)
