"""Tests for armature_core.creature_arc (zero bpy, zero network, safe under python -O)."""

from __future__ import annotations

import numpy as np
import pytest

from armature_core.creature_arc import (
    PRESETS,
    CreatureArcError,
    build_creature_shot_spec,
    evaluate_creature_arc,
)
from armature_core.errors import ArmatureError, SpecError

DRAGON_CHAINS = {
    "spine": ["spine_0", "spine_1", "chest"],
    "neck": ["neck_0", "head"],
    "tail": ["tail_0", "tail_1", "tail_2", "tail_3"],
    "front_legs": ["front_leg_l_0", "front_leg_r_0"],
    "wings": ["wing_l_0", "wing_l_1", "wing_r_0", "wing_r_1"],
}


@pytest.mark.parametrize("preset", PRESETS)
def test_all_presets_identity_frame0_and_unit_norms(preset: str) -> None:
    out = evaluate_creature_arc(DRAGON_CHAINS, preset=preset, frame_count=17, fps=16, amplitude=1.0)
    assert out["preset"] == preset
    assert out["frame_count"] == 17
    assert out["fps"] == 16
    assert out["joint_count"] == sum(len(v) for v in DRAGON_CHAINS.values())

    for joint_name, frames in out["trajectories"].items():
        assert len(frames) == 17
        assert frames[0] == [0.0, 0.0, 0.0, 1.0], f"{preset}/{joint_name} frame 0 not identity"
        arr = np.asarray(frames, dtype=np.float64)
        norms = np.linalg.norm(arr, axis=1)
        assert np.all(np.abs(norms - 1.0) < 1e-6), f"{preset}/{joint_name} non-unit norm"


def test_tail_phase_propagation_in_roar_preset() -> None:
    out = evaluate_creature_arc(
        DRAGON_CHAINS,
        preset="creature_roar_tail_sweep",
        frame_count=17,
        fps=16,
        amplitude=1.0,
    )
    t0 = np.asarray(out["trajectories"]["tail_0"], dtype=np.float64)
    t3 = np.asarray(out["trajectories"]["tail_3"], dtype=np.float64)
    # Multi-segment phase shift ensures tip segment lags/differs from root segment mid-shot
    assert not np.allclose(t0[1:16], t3[1:16], atol=1e-3)
    # Non-trivial motion actually occurred
    assert float(np.max(np.abs(t3[:, 1]))) > 0.05


def test_build_creature_shot_spec_normalises_and_validates() -> None:
    spec = build_creature_shot_spec(
        name="dragon_roar",
        asset_path="assets/dragon.glb",
        asset_sha256="a" * 64,
        frame_count=17,
        fps=16,
        width=640,
        height=480,
        azimuth_start_deg=225.0,
        azimuth_sweep_deg=45.0,
        channels=("depth", "normal", "mask", "edge"),
    )
    assert spec["name"] == "dragon_roar"
    assert spec["subject"]["animation"] == "per_frame"
    assert spec["resolution"] == {"width": 640, "height": 480}
    assert spec["frames"] == {"count": 17, "fps": 16}
    assert spec["camera"]["azimuth_start_deg"] == 225.0
    assert spec["camera"]["azimuth_sweep_deg"] == 45.0
    assert spec["channels"] == ["depth", "normal", "mask", "edge"]


def test_refusals_under_normal_and_python_O() -> None:
    with pytest.raises(CreatureArcError) as exc1:
        evaluate_creature_arc(DRAGON_CHAINS, preset="not_a_preset", frame_count=17)
    assert isinstance(exc1.value, ArmatureError)
    assert exc1.value.clause == "unknown_preset"

    with pytest.raises(CreatureArcError) as exc2:
        evaluate_creature_arc(DRAGON_CHAINS, preset="idle_breathe", frame_count=1)
    assert exc2.value.clause == "invalid_frame_count"

    with pytest.raises(CreatureArcError) as exc3:
        evaluate_creature_arc(DRAGON_CHAINS, preset="idle_breathe", frame_count=17, amplitude=-0.5)
    assert exc3.value.clause == "invalid_amplitude"

    with pytest.raises(CreatureArcError) as exc_ch:
        evaluate_creature_arc(["not", "a", "dict"], preset="idle_breathe", frame_count=17)  # type: ignore[arg-type]
    assert exc_ch.value.clause == "invalid_chains"

    with pytest.raises(CreatureArcError) as exc_fps:
        evaluate_creature_arc(DRAGON_CHAINS, preset="idle_breathe", frame_count=17, fps=0)
    assert exc_fps.value.clause == "invalid_fps"

    with pytest.raises(SpecError) as exc4:
        build_creature_shot_spec(
            name="bad_res",
            asset_path="assets/dragon.glb",
            asset_sha256="b" * 64,
            width=0,
            height=480,
        )
    assert exc4.value.evidence["clause"]

    with pytest.raises(SpecError) as exc5:
        build_creature_shot_spec(
            name="bad_frames",
            asset_path="assets/dragon.glb",
            asset_sha256="c" * 64,
            frame_count=-5,
        )
    assert exc5.value.evidence["clause"]
