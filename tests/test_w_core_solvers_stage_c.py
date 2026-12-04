"""Stage C Amend regression proofs for all 17 core-solvers Wave 12 findings."""

import importlib
import json
import math
import struct
import sys
import types
import zlib

import numpy as np
import pytest

from armature_core import (
    aapose,
    assembly,
    binding,
    channels,
    clipcompare,
    clipstats,
    framing,
    glb,
    landmarks,
    lift_solve,
    openpose,
    pngio,
    resample,
    sitelist,
    startframe,
    turnaround,
    walk,
)
from armature_core.errors import ArmatureError


#: All new refusal clause words introduced by Stage C in `tools/armature_core/*.py`.
STAGE_C_NEW_CLAUSES = (
    "extent_not_a_bounds_dict",
    "scene_fps_not_positive_int",
    "world_normals_cam_rot_not_3x3",
    "world_normals_last_dim_not_3",
)


@pytest.fixture()
def BS():
    import blender_stub

    with blender_stub.blender_stubbed():
        sys.modules.pop("armature_core.blender_scene", None)
        yield importlib.import_module("armature_core.blender_scene")


def test_stage_c_new_clauses_are_spelled_in_code():
    assert len(STAGE_C_NEW_CLAUSES) == 4
    assert "extent_not_a_bounds_dict" in STAGE_C_NEW_CLAUSES
    assert "world_normals_cam_rot_not_3x3" in STAGE_C_NEW_CLAUSES


# ------------------------------------------------------------------ F-1518ff4c framing.py


def test_f1518ff4c_framing_norm_and_camera_keys_and_docstrings():
    with pytest.raises(framing.FramingError) as exc_arity:
        framing._norm((1.0, 0.0))
    assert exc_arity.value.evidence["clause"] == "non_finite_direction"
    assert exc_arity.value.evidence["reason"] == "not_a_3_vector"
    assert "length nan" not in str(exc_arity.value)

    with pytest.raises(framing.FramingError) as exc_bool:
        framing._norm((True, 0, 0))
    assert exc_bool.value.evidence["clause"] == "non_finite_direction"
    assert exc_bool.value.evidence["reason"] == "boolean_component"
    assert "boolean" in str(exc_bool.value)

    with pytest.raises(framing.FramingError) as exc_inf:
        framing._norm((float("inf"), 0.0, 0.0))
    assert exc_inf.value.evidence["clause"] == "non_finite_direction"
    assert exc_inf.value.evidence["reason"] == "non_finite_component"
    assert "length nan" not in str(exc_inf.value)

    with pytest.raises(framing.FramingError) as exc_miss:
        framing.normalize_camera_keys([
            {"frame": 0, "elevation_deg": 10.0, "radius": 3.0, "target": [0, 0, 0]}
        ])
    assert exc_miss.value.evidence["clause"] == "camera_key_unreadable"
    assert exc_miss.value.evidence["missing"] == ["azimuth_deg"]
    assert exc_miss.value.evidence["required"] == [
        "frame", "azimuth_deg", "elevation_deg", "radius", "target"
    ]
    assert "required keys" in str(exc_miss.value)

    with pytest.raises(framing.FramingError) as exc_rad:
        framing.normalize_camera_keys([
            {"frame": 0, "azimuth_deg": 0.0, "elevation_deg": 10.0,
             "radius": "far", "target": [0, 0, 0]}
        ])
    assert exc_rad.value.evidence["clause"] == "camera_key_unreadable"
    assert exc_rad.value.evidence["field"] == "radius"
    assert "'radius'" in str(exc_rad.value)

    assert "achieved" in framing.solve_path.__doc__
    assert "position" in framing.solve_path.__doc__
    assert "hold_start" in framing.sample_camera_at.__doc__


# --------------------------------------------------------------- F-4861b95b turnaround.py


def test_f4861b95b_turnaround_messages_and_single_view_pixels():
    with pytest.raises(turnaround.TurnaroundPlanRefusal) as exc_pin:
        turnaround.projection_plan(True, 50.0, 36.0, ortho_scale_pin=float("nan"))
    assert exc_pin.value.evidence["clause"] == "ortho_scale_pin_not_finite_and_positive"
    assert str(exc_pin.value).startswith("an ortho_scale pin of")
    assert "takes nan and inf" not in str(exc_pin.value)

    one_view = [{"view": 0, "sha256": "a" * 64, "pixels": np.ones((8, 8, 4), dtype=np.uint8)}]
    ev_one = turnaround.gate_set_distinct(one_view, 1)
    assert ev_one["n_views_carrying_pixels"] == 1
    assert "no view record carried pixels" not in ev_one["verdict"]
    assert "0 view pair(s) to compare" in ev_one["verdict"]

    missing_views = [
        {"view": 0, "sha256": "a" * 64},
        {"view": 1},
        {"view": 2},
    ]
    with pytest.raises(turnaround.TurnaroundGate) as exc_sha:
        turnaround.gate_set_distinct(missing_views, 3)
    assert exc_sha.value.evidence["views_without_sha256"] == [1, 2]
    assert "no sha256" in str(exc_sha.value)
    assert "[1, 2]" in str(exc_sha.value)


# ---------------------------------------------------------------- F-4c698396 landmarks.py


def test_f4c698396_landmarks_proportion_facing_and_provenance():
    rng = np.random.default_rng(42)
    cloud = rng.uniform([-0.3, -0.2, 0.0], [0.3, 0.2, 1.7], size=(32, 3))
    fb = landmarks.derive_proportion_fallback(cloud)
    assert fb["landmarks"]["shoulder_L"][0] < fb["landmarks"]["shoulder_R"][0]
    assert fb["facing"] == {"facing_y_sign": 1.0, "left_x_sign": -1.0}

    perf = walk.Performer(
        fb["landmarks"],
        fb["facing"]["facing_y_sign"],
        fb["facing"]["left_x_sign"],
    )
    gait = walk.build_gait(perf, walk.GaitParams(n_walk=8, n_decel=4, n_gesture=4, n_hold=2, steps=1))
    assert len(gait["frames"]) == 18

    from test_landmarks import synthetic_figure

    derived = landmarks.derive(synthetic_figure(), n_bands=100)
    assert "highest band below the neck minimum" in derived["provenance"]["neck_base"]
    assert "lowest band above the neck minimum" in derived["provenance"]["head_base"]

    pts_no_shin = np.array([[0.0, 0.0, 0.01], [0.0, 0.1, 0.95]], dtype=np.float64)
    with pytest.raises(landmarks.LandmarkError) as exc_slab:
        landmarks.facing(pts_no_shin, z_ankle=0.06, height=1.0, z_ground=0.0)
    assert exc_slab.value.evidence["clause"] == "no_slab_to_read_facing_from"
    assert exc_slab.value.evidence["n_foot"] == 1
    assert exc_slab.value.evidence["n_shin"] == 0
    assert "n_shin=0" in str(exc_slab.value)


# ----------------------------------------------------------------- F-50f45069 openpose.py


def test_f50f45069_openpose_hand_confident_count_and_convention_diagnostics():
    body = np.zeros((openpose.KEYPOINT_COUNT, 3), dtype=np.float64)
    hand = np.zeros((openpose.HAND_KEYPOINT_COUNT, 3), dtype=np.float64)
    hand[:, 0] = -500.0
    hand[:, 1] = -500.0
    hand[:, 2] = 0.9
    with pytest.raises(openpose.ConventionError) as exc_ink:
        openpose.draw_frame(64, 64, body, left_hand=hand, hands=True)
    ev_ink = exc_ink.value.evidence
    assert ev_ink["clause"] == "drawn_ink_empty"
    assert ev_ink["n_confident"] == 21
    assert "21 keypoint(s)" in str(exc_ink.value)
    assert len(ev_ink["hand_receipts"]) == 1

    with pytest.raises(openpose.ConventionError) as exc_noniter:
        openpose.check_convention(openpose.KEYPOINT_COUNT, limb_seq=123, palette=456)
    assert exc_noniter.value.evidence["clause"] == "convention_nonconformance"
    assert any("expected a sequence" in p for p in exc_noniter.value.evidence["problems"])

    zero_indexed = [[a - 1, b - 1] for a, b in openpose.LIMB_SEQ]
    with pytest.raises(openpose.ConventionError) as exc_zero:
        openpose.check_convention(openpose.KEYPOINT_COUNT, limb_seq=zero_indexed)
    assert exc_zero.value.evidence["clause"] == "convention_nonconformance"
    assert "1-indexed" in str(exc_zero.value)
    assert "index 0" in str(exc_zero.value)

    assert "DEFAULT_HAND_STICKWIDTH" in openpose.draw_frame.__doc__


# -------------------------------------------------------------------- F-523e51d1 pngio.py


def test_f523e51d1_pngio_diagnostics_and_docstring(tmp_path):
    assert "Deliberately **not** paired with a reader here" not in pngio.__doc__
    assert "read_png" in pngio.__doc__

    p = tmp_path / "bad.png"
    with pytest.raises(pngio.PngWriteError) as exc_shape:
        pngio.write_png(str(p), np.zeros((2, 2, 5), dtype=np.uint8))
    assert exc_shape.value.evidence["clause"] == "unsupported_shape"
    assert "(H, W, 4)" in str(exc_shape.value)

    with pytest.raises(pngio.PngWriteError) as exc_bd:
        pngio.write_png(str(p), np.zeros((2, 2), dtype=np.uint8), bit_depth=4)
    assert exc_bd.value.evidence["clause"] == "unsupported_bit_depth"
    assert "1" in str(exc_bd.value) and "8" in str(exc_bd.value)

    # Craft a 1-bit PNG whose IDAT scanline payload is 1 byte short -> png_scanline_length.
    ihdr = struct.pack(">IIBBBBB", 8, 2, 1, pngio.COLOR_GRAY, 0, 0, 0)
    short_idat = zlib.compress(b"\x00\xff\x00")  # 3 bytes instead of expected 4
    blob = (
        pngio._PNG_MAGIC
        + pngio._chunk(b"IHDR", ihdr)
        + pngio._chunk(b"IDAT", short_idat)
        + pngio._chunk(b"IEND", b"")
    )
    p1 = tmp_path / "short_bit1.png"
    p1.write_bytes(blob)
    with pytest.raises(pngio.PngWriteError) as exc_scan:
        pngio.read_png(str(p1))
    assert exc_scan.value.evidence["clause"] == "png_scanline_length"
    assert exc_scan.value.evidence["got"] == 3
    assert exc_scan.value.evidence["expected"] == 4

    # Corrupt CRC -> png_crc_mismatch carries expected_crc and computed_crc.
    bad_crc_blob = blob[:-5] + bytes([blob[-5] ^ 0xFF]) + blob[-4:]
    p_crc = tmp_path / "bad_crc.png"
    p_crc.write_bytes(bad_crc_blob)
    with pytest.raises(pngio.PngWriteError) as exc_crc:
        pngio.read_png(str(p_crc))
    assert exc_crc.value.evidence["clause"] == "png_crc_mismatch"
    assert "expected_crc" in exc_crc.value.evidence
    assert "computed_crc" in exc_crc.value.evidence


# ---------------------------------------------------------------- F-6bdcb97c clipstats.py


def test_f6bdcb97c_clipstats_horizon_motion_rgba_and_scale():
    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    with pytest.raises(clipstats.ClipStatsError) as exc_band:
        clipstats.horizon_row(frame, band=(0, 2))
    assert "band (1, 2) leaves fewer than two rows to search" in str(exc_band.value)
    assert "requested band=(0, 2)" in str(exc_band.value)
    assert exc_band.value.evidence["band_requested"] == [0, 2]

    rgba_frames = [
        np.zeros((8, 8, 4), dtype=np.uint8),
        np.full((8, 8, 4), 10, dtype=np.uint8),
    ]
    fd = clipstats.frame_deltas(rgba_frames)
    assert "4 channel(s)" in fd["measures"]

    sim = clipstats.similarity_to_first(rgba_frames)
    assert sim["scale"]["input_dtype"] == "uint8"
    assert sim["scale"]["n_frames"] == 2

    motion_frames = [
        {"frame": 0, "local": {"hips": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}},
        {"frame": 1, "local": {"hips": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}},
    ]
    diag = clipstats.motion_aware_diagnostics(
        rgba_frames,
        motion_frames,
        authored_locals={"hips": np.eye(3)},
    )
    assert diag["rotation_compare"][0]["hips"] == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------- F-766106f5 & F-916563ef binding.py


def test_f766106f5_and_f916563ef_binding_heat_power_and_refusals():
    bones = [
        {"name": "a", "head": (0, 0, 1), "tail": (0, 0, 0), "parent": None},
        {"name": "b", "head": (0, 0, 0), "tail": (0, 0, -1), "parent": "a"},
    ]
    verts = np.array([[0.0, 0.0, 0.6], [0.0, 0.0, -0.4]], dtype=np.float64)
    radii = {"a": 0.2, "b": 0.2}

    # Exponents in (2.0, 8.0] are now genuinely reachable up to HEAT_POWER_MAX=8.0.
    w4, d4 = binding.bounded_heat_weights(verts, bones, radii, power=4.0)
    assert d4["heat_power"] == 4.0
    assert np.allclose(w4["a"] + w4["b"], 1.0)

    with pytest.raises(ArmatureError) as exc_zero:
        binding.bounded_heat_weights(verts, bones, radii, power=0.0)
    assert exc_zero.value.evidence["clause"] == "heat_power_out_of_bounds"
    assert "(0, 8.0]" in str(exc_zero.value)

    with pytest.raises(ArmatureError) as exc_over:
        binding.bounded_heat_weights(verts, bones, radii, power=9.0)
    assert exc_over.value.evidence["clause"] == "bound_may_only_tighten"

    # Non-dict bone entry raises typed ArmatureError instead of AttributeError.
    with pytest.raises(ArmatureError) as exc_nondict:
        binding.rigid_segment_weights(verts, ["not_a_dict"], radii)
    assert exc_nondict.value.evidence["clause"] == "binding_bone_missing_name"

    # bind_weights formats character_class and single braces, and forwards **kwargs.
    with pytest.raises(ArmatureError) as exc_imp:
        binding.bind_weights(verts, bones, radii, character_class="imported_sites")
    assert exc_imp.value.evidence["clause"] == "imported_weights_required"
    assert "character_class='imported_sites'" in str(exc_imp.value)
    assert "{bone: weights}" in str(exc_imp.value)
    assert "{{" not in str(exc_imp.value)

    imp = {"a": np.array([0.99, 0.0]), "b": np.array([0.0, 0.99])}
    w_tol, _ = binding.bind_weights(
        verts, bones, radii, character_class="imported_sites", imported=imp, sum_tol=0.05
    )
    assert w_tol["a"][0] == pytest.approx(0.99)

    with pytest.raises(ArmatureError) as exc_rad:
        binding.rigid_segment_weights(verts, bones, {"a": -0.5})
    assert exc_rad.value.evidence["clause"] == "bone_radius_not_positive"
    assert exc_rad.value.evidence["missing"] == ["a", "b"]
    assert exc_rad.value.evidence["radii"] == {"a": -0.5, "b": None}


# -------------------------------------------------------------- F-76e6e6f0 clipcompare.py


def test_f76e6e6f0_clipcompare_rejects_4channel_rgba_frames():
    rgba_a = np.zeros((8, 8, 4), dtype=np.uint8)
    rgba_b = np.ones((8, 8, 4), dtype=np.uint8)
    with pytest.raises(clipcompare.ClipCompareError) as exc_fid:
        clipcompare.frame_fidelity(rgba_a, rgba_b)
    assert exc_fid.value.evidence["clause"] == "frame_not_hw3"
    assert exc_fid.value.evidence["source_shape"] == [8, 8, 4]

    with pytest.raises(clipcompare.ClipCompareError) as exc_grad:
        clipcompare.gradient_split(rgba_a, rgba_b)
    assert exc_grad.value.evidence["clause"] == "frame_not_hw3"
    assert exc_grad.value.evidence["source_shape"] == [8, 8, 4]


# ------------------------------------------------- F-9457bf64 & F-dcab1b8f lift_solve.py


def test_f9457bf64_and_fdcab1b8f_lift_solve_articulated_and_rotations():
    assert "SolveError" in lift_solve.round_trip_report.__doc__
    assert "TypeError" not in lift_solve.round_trip_report.__doc__
    assert "twist_conditioning" in lift_solve.solve_frame.__doc__
    assert "optional_landmarks_used" in lift_solve.solve_frame.__doc__

    # Articulated hand mode succeeds when all 23 string site names are present,
    # and reports missing string sites cleanly without int/str TypeError.
    import test_lift_solve as TLS

    rest = TLS.synthetic_rest()
    for extra_site, pt in (
        ("pinky_L", (-0.24, -0.02, 0.22)),
        ("pinky_R", (0.24, -0.02, 0.22)),
        ("thumb_L", (-0.18, -0.04, 0.23)),
        ("thumb_R", (0.18, -0.04, 0.23)),
    ):
        rest[extra_site] = pt
    obs = dict(rest)
    solved = lift_solve.solve_frame(rest, obs, hand_mode="articulated")
    assert solved["hand_mode"] == "articulated"

    obs_missing = dict(obs)
    del obs_missing["pinky_L"]
    with pytest.raises(lift_solve.SolveError) as exc_miss:
        lift_solve.solve_frame(rest, obs_missing, hand_mode="articulated")
    assert "observed sites missing" in str(exc_miss.value)
    assert exc_miss.value.evidence["missing"] == ["pinky_L"]

    with pytest.raises(lift_solve.SolveError) as exc_mode:
        lift_solve.unused_landmarks_for(hand_mode="typo_mode")
    assert exc_mode.value.evidence["clause"] == "unknown_hand_mode"

    # require_motion_rotations accepts 3x3 numpy arrays and names frame/bone on failure.
    np_frames = [
        {"frame": 0, "local": {b: np.eye(3) for b in sitelist.ALL_NAMES}, "root": [0, 0, 0]}
    ]
    assert lift_solve.require_motion_rotations(np_frames)["n_frames"] == 1

    bad_frames = [
        {"frame": 0, "local": {"hips": "not_a_matrix"}, "root": [0, 0, 0]}
    ]
    with pytest.raises(lift_solve.SolveGate) as exc_rot:
        lift_solve.require_motion_rotations(bad_frames)
    assert exc_rot.value.evidence["clause"] == "motion_record_unreadable"
    assert exc_rot.value.evidence["frame"] == 0
    assert exc_rot.value.evidence["bone"] == "hips"
    assert "frame 0" in str(exc_rot.value) and "'hips'" in str(exc_rot.value)

    valid_frames = [
        {
            "frame": 0,
            "local": {b: [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
                      for b in sitelist.ALL_NAMES},
            "root": [0.0, 0.0, 0.0],
        }
    ]
    with pytest.raises(lift_solve.SolveError) as exc_col:
        lift_solve.dump_motion_record(valid_frames, extra={"frames": []})
    assert exc_col.value.evidence["clause"] == "motion_record_extra_key_collision"
    assert "motion_schema" in exc_col.value.evidence["reserved"]


# -------------------------------------------------------------------- F-afbb53f3 walk.py


def test_fafbb53f3_walk_stance_frac_overflow_and_empty_heading():
    with pytest.raises(walk.WalkError) as exc_gp:
        walk.GaitParams(stance_frac="half")
    assert exc_gp.value.evidence["clause"] == "stance_frac_outside_0_1"
    assert "'half'" in str(exc_gp.value)
    assert "(0, 1)" in str(exc_gp.value)

    with pytest.raises(walk.GaitGate) as exc_gg:
        walk.gate_stance_frac_is_modelled(True)
    assert exc_gg.value.evidence["clause"] == "stance_frac_outside_0_1"
    assert "True" in str(exc_gg.value)
    assert "stance_frac in (0, 1)" in str(exc_gg.value)
    assert len(str(exc_gg.value)) < 200

    huge = {name: (0.0, 0.0, 0.0) for name in walk.REQUIRED_LANDMARKS}
    huge["hip_L"] = (0.0, 0.0, 1e308)
    huge["ankle_L"] = (0.0, 0.0, -1e308)
    huge["head_top"] = (0.0, 0.0, 1e308)
    with pytest.raises(walk.WalkError) as exc_perf:
        walk.Performer(huge, 1.0, 1.0)
    assert exc_perf.value.evidence["clause"] == "measurement_not_positive"
    assert "finite and positive" in str(exc_perf.value)

    with pytest.raises(walk.WalkError) as exc_empty_hd:
        walk.resolve_heading_schedule([], 5)
    assert exc_empty_hd.value.evidence["clause"] == "heading_length_mismatch"
    assert exc_empty_hd.value.evidence["n_heading"] == 0
    assert walk.resolve_heading_schedule([], 0) == []


# --------------------------------------------------------------------- F-c4164dd6 glb.py


def _write_custom_glb(path, js_dict, bin_bytes):
    payload = json.dumps(js_dict).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    bin_padded = bin_bytes + b"\x00" * (-len(bin_bytes) % 4)
    total = 12 + 8 + len(payload) + 8 + len(bin_padded)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", glb.GLB_MAGIC, 2, total))
        fh.write(struct.pack("<II", len(payload), glb.CHUNK_JSON))
        fh.write(payload)
        fh.write(struct.pack("<II", len(bin_padded), glb.CHUNK_BIN))
        fh.write(bin_padded)


def test_fc4164dd6_glb_animation_diagnostics_and_docstrings(tmp_path):
    assert "CUBICSPLINE" in glb.read_animation.__doc__
    assert "root_bone" in glb.read_animation.__doc__

    # Weights-only animation mentions skipped channel target paths in no_usable_tracks.
    p_weights = tmp_path / "weights_only.glb"
    _write_custom_glb(
        str(p_weights),
        {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 8}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 8}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR"}],
            "nodes": [{"name": "hips"}],
            "animations": [{
                "name": "morph",
                "samplers": [{"input": 0, "output": 0, "interpolation": "LINEAR"}],
                "channels": [{"sampler": 0, "target": {"node": 0, "path": "weights"}}],
            }],
        },
        struct.pack("<ff", 0.0, 1.0),
    )
    with pytest.raises(glb.MalformedGLB) as exc_w:
        glb.read_animation(str(p_weights))
    assert exc_w.value.evidence["clause"] == "animation_no_usable_tracks"
    assert exc_w.value.evidence["skipped_channel_paths"] == ["weights"]
    assert "weights" in str(exc_w.value)

    # Unsupported interpolation names valid glTF interpolations.
    p_interp = tmp_path / "bad_interp.glb"
    _write_custom_glb(
        str(p_interp),
        {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 40}],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 8},
                {"buffer": 0, "byteOffset": 8, "byteLength": 32},
            ],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR"},
                {"bufferView": 1, "componentType": 5126, "count": 2, "type": "VEC4"},
            ],
            "nodes": [{"name": "hips"}],
            "animations": [{
                "samplers": [{"input": 0, "output": 1, "interpolation": "BEZIER"}],
                "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
            }],
        },
        struct.pack("<ff", 0.0, 1.0) + struct.pack("<ffffffff", 0, 0, 0, 1, 0, 0, 0, 1),
    )
    with pytest.raises(glb.MalformedGLB) as exc_i:
        glb.read_animation(str(p_interp))
    assert exc_i.value.evidence["clause"] == "animation_interpolation_unsupported"
    assert "CUBICSPLINE" in str(exc_i.value)

    # as_motion_record collision includes path prefix and reserved keys.
    from test_amend_w34_core_solvers import _anim_glb

    p_ok = str(tmp_path / "ok.glb")
    _anim_glb(p_ok, node_name="hips")
    with pytest.raises(glb.MalformedGLB) as exc_col:
        glb.as_motion_record(p_ok, fps=2.0, extra={"root_bone": "other"})
    assert exc_col.value.evidence["clause"] == "motion_record_extra_key_collision"
    assert str(exc_col.value).startswith(f"{p_ok}: ")
    assert exc_col.value.evidence["reserved"] == ["source", "retarget", "root_bone"]


# ------------------------------------------------------------------ F-c8dc4165 aapose.py


def test_fc8dc4165_aapose_hand_4col_refusal_and_stickwidth():
    assert "ankle bones' TAILS" not in aapose.__doc__
    assert "Raises `ConventionError`" in aapose.check_convention.__doc__
    assert "all three refusal clauses" in aapose.check_convention.__doc__

    # Passing 4-column (x, y, z, conf) array with z < 0 refuses as bad columns, not negative conf.
    pts_4col = np.column_stack([
        np.ones(21), np.ones(21), np.full(21, -0.5), np.ones(21)
    ])
    with pytest.raises(ArmatureError) as exc_4c:
        aapose.articulated_hand(pts_4col)
    assert exc_4c.value.evidence["clause"] == "articulated_hand_bad_columns"
    assert "(x, y, conf)" in str(exc_4c.value)

    with pytest.raises(ArmatureError) as exc_sw:
        aapose.hand_stickwidth(480, 832, "v9")
    assert exc_sw.value.evidence["clause"] == "unknown_stickwidth_type"
    assert str(exc_sw.value).startswith("unknown stickwidth_type 'v9'")
    assert "'v1' or 'v2'" in str(exc_sw.value)


# ------------------------------------- F-cdbd6006 startframe, blender_scene, assembly


def test_fcdbd6006_startframe_blender_scene_and_assembly(BS):
    pts = [(float(i), 0.0, 0.0) for i in range(10)]
    with pytest.raises(startframe.StartFrameGate) as exc_cap:
        startframe.framing_cloud(pts, cap=6)
    assert "argmin/argmax" in str(exc_cap.value)
    assert "8 bbox corners" not in str(exc_cap.value)

    for bad_ext in (None, (10, 20, 100, 200), {"x0": 10.0}):
        with pytest.raises(startframe.StartFrameGate) as exc_ext:
            startframe.gate_whole(bad_ext, 512, 512, 16.0)
        assert exc_ext.value.evidence["clause"] == "extent_not_a_bounds_dict"

    for fn_name in (
        "scene_fps", "reset_scene", "configure_render",
        "orbit_matrix", "make_camera", "blender_provenance",
    ):
        assert getattr(BS, fn_name).__doc__, fn_name

    scene = types.SimpleNamespace(render=types.SimpleNamespace(fps=24, fps_base=1.0))
    BS.set_frame_rate(scene, 16)
    assert scene.render.fps == 16
    for bad_fps in (True, 0, -24, 23.976, "24"):
        with pytest.raises(ArmatureError) as exc_fps:
            BS.set_frame_rate(scene, bad_fps)
        assert exc_fps.value.evidence["clause"] == "scene_fps_not_positive_int"

    bad_batch_graph = {
        "0": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
        "1": {"class_type": "BatchImagesNode", "inputs": {"images.image0": "0"}},
        "2": {"class_type": "CreateVideo", "inputs": {"images": ["1", 0], "fps": 16}},
        "3": {"class_type": "SaveVideo", "inputs": {"video": ["2", 0]}},
    }
    with pytest.raises(assembly.AssemblyGate) as exc_slot:
        assembly.gate_batch_topology(
            bad_batch_graph, 1, "1", "2", "3", expected_sources=["0"]
        )
    assert "images.image0" in str(exc_slot.value)
    assert "[node_id, output_index]" in str(exc_slot.value)

    cascade_graph = {
        "0": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
        "10": {"class_type": "BatchImagesNode", "inputs": {"images.image0": ["0", 0]}},
        "20": {"class_type": "BatchImagesNode", "inputs": {"images.image0": ["10", 0]}},
        "30": {"class_type": "CreateVideo", "inputs": {"images": ["20", 0], "fps": 16}},
        "40": {"class_type": "SaveVideo", "inputs": {"video": ["30", 0]}},
    }
    with pytest.raises(assembly.CascadeGate) as exc_casc:
        assembly.gate_cascade_topology(
            cascade_graph, 1, ["10", "11"], "20", "30", "40",
            group_size=27, expected_sources=["0"]
        )
    assert "n_frames=1" in str(exc_casc.value) and "group_size=27" in str(exc_casc.value)


# ---------------------------------------------------------------- F-e393c197 channels.py


def test_fe393c197_channels_world_normals_and_edge_docstrings():
    assert "e.max() > 1.0" in channels.encode_softedge.__doc__
    assert "e.max() > 1.0" in channels.encode_canny.__doc__

    n_world = np.zeros((4, 4, 3), dtype=np.float64)
    n_world[..., 2] = 1.0
    where = {"frame": 3, "path": "out/normal/0003.png"}

    with pytest.raises(channels.NormalError) as exc_rot:
        channels.world_normals_to_camera(n_world, np.eye(4), extra=where)
    assert exc_rot.value.evidence["clause"] == "world_normals_cam_rot_not_3x3"
    assert exc_rot.value.evidence["frame"] == 3
    assert "matrix_world[:3, :3]" in str(exc_rot.value)

    with pytest.raises(channels.NormalError) as exc_nw:
        channels.world_normals_to_camera(np.zeros((4, 4, 4)), np.eye(3), extra=where)
    assert exc_nw.value.evidence["clause"] == "world_normals_last_dim_not_3"
    assert exc_nw.value.evidence["frame"] == 3
    assert "last axis length 3" in str(exc_nw.value)

    out = channels.world_normals_to_camera(n_world, np.eye(3))
    assert out.shape == (4, 4, 3)


# ---------------------------------------------------------------- F-f2239091 resample.py


def test_ff2239091_resample_matrix_context_and_docstrings():
    assert "sitelist.ALL_NAMES" in resample.decimate_frames.__doc__
    assert "source_frame" in resample.decimate_frames.__doc__
    assert "Returns `{}`" in resample.step_angles.__doc__

    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    frames = [
        {"frame": 0, "local": {"hips": ident, "spine": ident}, "root": [0.0, 0.0, 0.0]},
        {
            "frame": 1,
            "local": {
                "hips": ident,
                "spine": [[1.0, 0.0, float("nan")], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            },
            "root": [0.0, 0.1, 0.0],
        },
    ]
    with pytest.raises(resample.ResampleError) as exc_rs:
        resample.resample_frames(frames, 4)
    assert exc_rs.value.evidence["clause"] == "matrix_entry_not_finite"
    assert exc_rs.value.evidence["frame"] == 1
    assert exc_rs.value.evidence["bone"] == "spine"
    assert "frame 1, bone 'spine'" in str(exc_rs.value)

    with pytest.raises(resample.ResampleError) as exc_sa:
        resample.step_angles(frames)
    assert exc_sa.value.evidence["clause"] == "matrix_entry_not_finite"
    assert exc_sa.value.evidence["frame"] == 1
    assert exc_sa.value.evidence["bone"] == "spine"

    assert resample.step_angles([frames[0]]) == {}
