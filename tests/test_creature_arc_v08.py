"""Tests for armature_core.creature_arc v0.8.0 exotic and ship presets (no bpy, safe under -O)."""

from __future__ import annotations

import numpy as np
import pytest
from armature_core.creature_arc import (
    CHAIN_KEYS,
    PRESETS,
    CreatureArcError,
    evaluate_creature_arc,
)
from armature_core.errors import ArmatureError

V08_PRESETS = (
    "serpentine_slither",
    "arachnid_skitter",
    "multi_arm_guard",
    "ship_gentle_roll",
)

EXOTIC_CHAINS = {
    "spine": ["spine_0", "spine_1", "spine_2"],
    "neck": ["neck_0", "head"],
    "tail": ["tail_0", "tail_1", "tail_2"],
    "front_legs": ["front_leg_l_0", "front_leg_r_0"],
    "hind_legs": ["hind_leg_l_0", "hind_leg_r_0"],
    "legs": ["leg_l_0", "leg_r_0", "leg_l_1", "leg_r_1"],
    "arms": ["arm_l_0", "arm_l_1", "arm_r_0", "arm_r_1"],
    "tentacles": ["tentacle_l_0", "tentacle_r_0"],
    "hull": ["hull_0"],
}


def test_presets_and_chain_keys_extended_preserving_existing() -> None:
    for p in (
        "idle_breathe",
        "head_look_greet",
        "creature_roar_tail_sweep",
        "wing_flare_hover",
        *V08_PRESETS,
    ):
        assert p in PRESETS
    for k in (
        "spine",
        "neck",
        "tail",
        "front_legs",
        "wings",
        "hind_legs",
        "legs",
        "arms",
        "tentacles",
        "hull",
    ):
        assert k in CHAIN_KEYS


@pytest.mark.parametrize("preset", V08_PRESETS)
def test_v08_presets_identity_endpoints_unit_norm_and_finite(preset: str) -> None:
    out = evaluate_creature_arc(EXOTIC_CHAINS, preset=preset, frame_count=25, fps=16, amplitude=1.0)
    assert out["preset"] == preset
    assert out["frame_count"] == 25
    assert out["fps"] == 16
    assert out["joint_count"] == sum(len(v) for v in EXOTIC_CHAINS.values())

    for joint_name, frames in out["trajectories"].items():
        assert len(frames) == 25
        assert frames[0] == [0.0, 0.0, 0.0, 1.0], f"{preset}/{joint_name} frame 0 not identity"
        assert frames[-1] == [0.0, 0.0, 0.0, 1.0], f"{preset}/{joint_name} final frame not identity"
        arr = np.asarray(frames, dtype=np.float64)
        assert np.all(np.isfinite(arr)), f"{preset}/{joint_name} non-finite float"
        norms = np.linalg.norm(arr, axis=1)
        assert np.all(np.abs(norms - 1.0) <= 1e-6), f"{preset}/{joint_name} non-unit norm"


def test_serpentine_slither_travelling_wave_and_neck_sway() -> None:
    out = evaluate_creature_arc(
        {"spine": ["s0", "s1", "s2"], "tail": ["t0", "t1", "t2"], "neck": ["neck_0"]},
        preset="serpentine_slither",
        frame_count=25,
        amplitude=1.0,
    )
    s0 = np.asarray(out["trajectories"]["s0"], dtype=np.float64)
    s2 = np.asarray(out["trajectories"]["s2"], dtype=np.float64)
    t0 = np.asarray(out["trajectories"]["t0"], dtype=np.float64)
    t2 = np.asarray(out["trajectories"]["t2"], dtype=np.float64)
    neck = np.asarray(out["trajectories"]["neck_0"], dtype=np.float64)

    assert float(np.max(np.abs(s0[:, 1]))) > 0.05
    assert float(np.max(np.abs(t2[:, 1]))) > 0.05
    assert not np.allclose(s0[1:-1], s2[1:-1], atol=1e-3)
    assert not np.allclose(t0[1:-1], t2[1:-1], atol=1e-3)
    assert float(np.max(np.abs(neck[:, :3]))) > 0.02


def test_arachnid_skitter_metachronal_phase_and_body_motion() -> None:
    out = evaluate_creature_arc(
        {
            "spine": ["thorax"],
            "legs": ["leg_l_0", "leg_r_0", "leg_l_1", "leg_r_1"],
            "front_legs": ["f_l", "f_r"],
            "hind_legs": ["h_l", "h_r"],
            "tentacles": ["ten_l", "ten_r"],
        },
        preset="arachnid_skitter",
        frame_count=25,
        amplitude=1.0,
    )
    leg0 = np.asarray(out["trajectories"]["leg_l_0"], dtype=np.float64)
    leg1 = np.asarray(out["trajectories"]["leg_r_0"], dtype=np.float64)
    thorax = np.asarray(out["trajectories"]["thorax"], dtype=np.float64)
    tent = np.asarray(out["trajectories"]["ten_l"], dtype=np.float64)

    assert float(np.max(np.abs(leg0[:, 0]))) > 0.05
    assert not np.allclose(leg0[1:-1], leg1[1:-1], atol=1e-3)
    assert float(np.max(np.abs(thorax[:, 0]))) > 0.01
    assert float(np.max(np.abs(tent[:, 1]))) > 0.02


def test_multi_arm_guard_staggered_sweep_and_braced_torso() -> None:
    out = evaluate_creature_arc(
        {
            "arms": ["arm_l_0", "arm_l_1", "arm_r_0", "arm_r_1"],
            "spine": ["spine_0"],
            "neck": ["neck_0"],
        },
        preset="multi_arm_guard",
        frame_count=25,
        amplitude=1.0,
    )
    arm_l0 = np.asarray(out["trajectories"]["arm_l_0"], dtype=np.float64)
    arm_l1 = np.asarray(out["trajectories"]["arm_l_1"], dtype=np.float64)
    arm_r0 = np.asarray(out["trajectories"]["arm_r_0"], dtype=np.float64)
    spine = np.asarray(out["trajectories"]["spine_0"], dtype=np.float64)
    neck = np.asarray(out["trajectories"]["neck_0"], dtype=np.float64)

    assert float(np.max(np.abs(arm_l0[:, :3]))) > 0.05
    assert not np.allclose(arm_l0[1:-1], arm_l1[1:-1], atol=1e-3)
    assert not np.allclose(arm_l0[1:-1], arm_r0[1:-1], atol=1e-3)
    assert float(np.max(np.abs(spine[:, 0]))) > 0.01
    assert float(np.max(np.abs(neck[:, 0]))) > 0.01


def test_ship_gentle_roll_hull_and_spine_fallback() -> None:
    with_hull = evaluate_creature_arc(
        {"hull": ["hull_root"], "spine": ["mast_0"]},
        preset="ship_gentle_roll",
        frame_count=25,
        amplitude=1.0,
    )
    hull = np.asarray(with_hull["trajectories"]["hull_root"], dtype=np.float64)
    mast = np.asarray(with_hull["trajectories"]["mast_0"], dtype=np.float64)
    assert float(np.max(np.abs(hull[:, 2]))) > 0.03
    assert float(np.max(np.abs(hull[:, 0]))) > 0.005
    assert np.allclose(mast, [0.0, 0.0, 0.0, 1.0], atol=0.0)

    fallback = evaluate_creature_arc(
        {"hull": [], "spine": ["ship_spine"]},
        preset="ship_gentle_roll",
        frame_count=25,
        amplitude=1.0,
    )
    spine_fb = np.asarray(fallback["trajectories"]["ship_spine"], dtype=np.float64)
    assert float(np.max(np.abs(spine_fb[:, 2]))) > 0.03
    assert float(np.max(np.abs(spine_fb[:, 0]))) > 0.005


def test_v08_refusals_raise_creature_arc_error() -> None:
    with pytest.raises(CreatureArcError) as e_preset:
        evaluate_creature_arc(EXOTIC_CHAINS, preset="nonexistent_v08", frame_count=17)
    assert isinstance(e_preset.value, ArmatureError)
    assert e_preset.value.clause == "unknown_preset"

    with pytest.raises(CreatureArcError) as e_chains:
        evaluate_creature_arc(["bad"], preset="ship_gentle_roll", frame_count=17)  # type: ignore[arg-type]
    assert e_chains.value.clause == "invalid_chains"

    with pytest.raises(CreatureArcError) as e_fc:
        evaluate_creature_arc(EXOTIC_CHAINS, preset="serpentine_slither", frame_count=1)
    assert e_fc.value.clause == "invalid_frame_count"

    with pytest.raises(CreatureArcError) as e_fps:
        evaluate_creature_arc(EXOTIC_CHAINS, preset="arachnid_skitter", frame_count=17, fps=0)
    assert e_fps.value.clause == "invalid_fps"

    with pytest.raises(CreatureArcError) as e_amp:
        evaluate_creature_arc(EXOTIC_CHAINS, preset="multi_arm_guard", frame_count=17, amplitude=float("nan"))
    assert e_amp.value.clause == "invalid_amplitude"
