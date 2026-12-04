"""Stage A Amend regression proofs for all 24 approved core-solvers findings."""

import json
import math
import struct
import zlib

import numpy as np
import pytest

from blender_stub import blender_stubbed

from armature_core import (
    assembly, binding, channels, clipcompare, clipstats, framing, glb, joints,
    landmarks, lift_solve, openpose, pngio, posearc, resample, sitelist,
    startframe, turnaround, walk,
)
from armature_core.errors import ArmatureError, SpecError


STAGE_A_NEW_CLAUSES = (
    "animation_accessor_past_bufferview",
    "animation_accessor_unpack_failed",
    "animation_duration_overflow",
    "animation_times_decreasing",
    "animation_times_not_finite",
    "animation_values_not_finite",
    "arc_angle_not_finite",
    "azimuth_not_finite",
    "binding_bone_endpoint_not_finite",
    "binding_geometry_not_finite",
    "body_site_not_finite",
    "cap_below_one",
    "cascade_node_inputs_unreadable",
    "declared_group_size_below_one",
    "direction_not_finite",
    "empty_channel_array",
    "empty_clip",
    "expectation_not_a_mapping",
    "expected_field_not_finite",
    "fps_for_too_few_source_samples",
    "fps_src_not_finite",
    "frame_too_small_for_gradient",
    "geodesic_trace_not_finite",
    "glb_container_wrong_type",
    "glb_field_not_an_integer",
    "glb_integer_below_minimum",
    "gradient_band_fraction_out_of_range",
    "hand_vector_not_finite",
    "imported_site_not_finite",
    "invalid_downsample_step",
    "json_chunk_non_finite_constant",
    "json_root_not_an_object",
    "landmark_not_a_3_vector",
    "malformed_json_chunk",
    "margin_not_finite_and_positive",
    "motion_record_frame_not_a_dict",
    "motion_record_frames_not_a_list",
    "orbit_angle_not_finite",
    "orbit_count_not_positive",
    "param_not_finite",
    "passes_not_positive",
    "pinned_camera_json_unreadable",
    "pinned_camera_root_not_an_object",
    "pinned_field_not_finite",
    "png_dimensions_exceed_limit",
    "png_iend_nonempty",
    "png_missing_iend",
    "png_zlib_bomb",
    "png_zlib_incomplete",
    "quaternion_not_finite",
    "root_provider_root_not_finite",
    "root_provider_scale_not_positive",
    "site_not_finite",
    "slerp_t_not_finite",
    "snappable_segment_endpoint_missing",
    "sphere_points_not_finite",
    "sphere_radius_not_finite_and_positive",
    "target_coordinate_not_finite",
    "vertex_cloud_not_finite",
    "vertices_not_finite",
)


def test_stage_a_new_clauses_are_spelled_for_the_vocabulary_census():
    assert len(STAGE_A_NEW_CLAUSES) == 60
    assert "png_zlib_bomb" in STAGE_A_NEW_CLAUSES
    assert "geodesic_trace_not_finite" in STAGE_A_NEW_CLAUSES
    assert "hand_vector_not_finite" in STAGE_A_NEW_CLAUSES
    assert "motion_record_frames_not_a_list" in STAGE_A_NEW_CLAUSES
    assert "motion_record_frame_not_a_dict" in STAGE_A_NEW_CLAUSES
    assert "root_provider_root_not_finite" in STAGE_A_NEW_CLAUSES
    assert "root_provider_scale_not_positive" in STAGE_A_NEW_CLAUSES


def _walk_landmarks():
    return {
        "crotch": (0.0, 0.0, 0.90),
        "spine_base": (0.0, 0.0, 1.00),
        "chest_base": (0.0, 0.0, 1.25),
        "neck_base": (0.0, 0.0, 1.45),
        "head_base": (0.0, 0.0, 1.55),
        "head_top": (0.0, 0.0, 1.70),
        "shoulder_L": (-0.20, 0.0, 1.40),
        "shoulder_R": (0.20, 0.0, 1.40),
        "elbow_L": (-0.25, 0.0, 1.12),
        "elbow_R": (0.25, 0.0, 1.12),
        "wrist_L": (-0.28, 0.0, 0.85),
        "wrist_R": (0.28, 0.0, 0.85),
        "hand_end_L": (-0.30, 0.0, 0.75),
        "hand_end_R": (0.30, 0.0, 0.75),
        "hip_L": (-0.10, 0.0, 0.90),
        "hip_R": (0.10, 0.0, 0.90),
        "knee_L": (-0.10, 0.0, 0.50),
        "knee_R": (0.10, 0.0, 0.50),
        "ankle_L": (-0.10, 0.0, 0.10),
        "ankle_R": (0.10, 0.0, 0.10),
        "toe_L": (-0.10, 0.08, 0.02),
        "toe_R": (0.10, 0.08, 0.02),
    }


def _identity_local():
    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    return {name: [row[:] for row in ident] for name in sitelist.ALL_NAMES}


def _glb_container(path, js_bytes, bin_bytes):
    js_pad = js_bytes + b" " * (-len(js_bytes) % 4)
    bin_pad = bin_bytes + b"\x00" * (-len(bin_bytes) % 4)
    total = 12 + 8 + len(js_pad) + 8 + len(bin_pad)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", glb.GLB_MAGIC, 2, total))
        fh.write(struct.pack("<II", len(js_pad), glb.CHUNK_JSON))
        fh.write(js_pad)
        fh.write(struct.pack("<II", len(bin_pad), glb.CHUNK_BIN))
        fh.write(bin_pad)
    return str(path)


def _anim_doc(times=(0.0, 1.0), quats=None, view_overrides=None, acc_overrides=None,
              extra_bin=b""):
    t_bytes = struct.pack("<" + "f" * len(times), *times)
    if quats is None:
        quats = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, math.sin(0.1), math.cos(0.1))
    q_bytes = struct.pack("<" + "f" * len(quats), *quats)
    raw_bin = t_bytes + q_bytes + extra_bin
    views = [
        {"buffer": 0, "byteOffset": 0, "byteLength": len(t_bytes)},
        {"buffer": 0, "byteOffset": len(t_bytes), "byteLength": len(q_bytes)},
    ]
    if view_overrides:
        for i, ov in view_overrides.items():
            views[i].update(ov)
    accessors = [
        {"bufferView": 0, "componentType": 5126, "count": len(times), "type": "SCALAR"},
        {"bufferView": 1, "componentType": 5126, "count": len(times), "type": "VEC4"},
    ]
    if acc_overrides:
        for i, ov in acc_overrides.items():
            accessors[i].update(ov)
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(raw_bin)}],
        "bufferViews": views,
        "accessors": accessors,
        "nodes": [{"name": "hips"}],
        "animations": [{
            "name": "clip",
            "samplers": [{"input": 0, "output": 1, "interpolation": "LINEAR"}],
            "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
        }],
    }
    return doc, raw_bin


def _png_pack_chunk(tag, payload):
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _raw_png(chunks):
    blob = b"\x89PNG\r\n\x1a\n"
    for tag, payload in chunks:
        blob += _png_pack_chunk(tag, payload)
    return blob


# --------------------------------------------------------- F-1cd8e482 blender_scene

def test_f1cd8e482_blender_scene_guards_finite_inputs():
    with blender_stubbed():
        import importlib
        bs = importlib.import_module("armature_core.blender_scene")
        with pytest.raises(bs.CameraGeometry) as ei:
            bs.auto_radius(float("nan"), 50.0, 36.0, 64, 64, 1.1)
        assert ei.value.evidence["clause"] == "sphere_radius_not_finite_and_positive"

        with pytest.raises(bs.CameraGeometry) as ei:
            bs.auto_radius(1.0, 50.0, 36.0, 64, 64, 0.0)
        assert ei.value.evidence["clause"] == "margin_not_finite_and_positive"

        with pytest.raises(bs.CameraGeometry) as ei:
            bs.orbit_azimuth(0, 0, 0.0, 360.0)
        assert ei.value.evidence["clause"] == "orbit_count_not_positive"

        with pytest.raises(bs.CameraGeometry) as ei:
            bs.orbit_azimuth(0, True, 0.0, 360.0)
        assert ei.value.evidence["clause"] == "orbit_count_not_positive"

        with pytest.raises(ArmatureError) as ei:
            bs._sphere([(0.0, 0.0, 0.0), (1.0, float("nan"), 0.0)])
        assert ei.value.evidence["clause"] == "vertex_cloud_not_finite"

        with pytest.raises(ArmatureError) as ei:
            bs.union_sphere(lambda: [[(0.0, float("inf"), 0.0)]])
        assert ei.value.evidence["clause"] == "vertex_cloud_not_finite"


# --------------------------------------------------------- F-1ff9eee0 walk finite params

def test_f1ff9eee0_gait_params_and_performer_reject_non_finite():
    with pytest.raises(walk.WalkError) as ei:
        walk.GaitParams(hip_swing_deg=float("nan"))
    assert ei.value.evidence["clause"] == "param_not_finite"

    with pytest.raises(walk.WalkError) as ei:
        walk.GaitParams(stance_frac=True)
    assert ei.value.evidence["clause"] == "stance_frac_outside_0_1"

    bad = _walk_landmarks()
    bad["hip_L"] = (0.0, float("nan"), 0.9)
    with pytest.raises(walk.WalkError) as ei:
        walk.Performer(bad, 1.0, 1.0)
    assert ei.value.evidence["clause"] == "param_not_finite"

    bad_len = _walk_landmarks()
    bad_len["hip_L"] = (0.0, 0.9)
    with pytest.raises(walk.WalkError) as ei:
        walk.Performer(bad_len, 1.0, 1.0)
    assert ei.value.evidence["clause"] == "landmark_not_a_3_vector"


# --------------------------------------------------------- F-52086ef1 walk heading kinematics

@pytest.mark.parametrize("heading", [-90.0, 90.0, 180.0])
def test_f52086ef1_heading_preserves_low_foot_slip(heading):
    perf = walk.Performer(_walk_landmarks(), facing_y_sign=1.0, left_x_sign=-1.0)
    straight = walk.build_gait(perf, walk.GaitParams(n_walk=24, n_decel=4, n_gesture=2,
                                                     n_hold=4, steps=2, heading_deg=0.0))
    turned = walk.build_gait(perf, walk.GaitParams(n_walk=24, n_decel=4, n_gesture=2,
                                                   n_hold=4, steps=2, heading_deg=heading))
    s_slide = walk.foot_slip(walk.forward_kinematics(perf, straight))["slide"]["slide_fraction_total"]
    t_slide = walk.foot_slip(walk.forward_kinematics(perf, turned))["slide"]["slide_fraction_total"]
    assert abs(t_slide - s_slide) < 0.05, (heading, s_slide, t_slide)


# --------------------------------------------------------- F-2d40bede turnaround

def test_f2d40bede_turnaround_rejects_nan_and_revisits():
    with pytest.raises(turnaround.TurnaroundGate) as ei:
        turnaround.orbit_azimuths(4, float("nan"), 360.0)
    assert ei.value.evidence["clause"] == "orbit_angle_not_finite"

    with pytest.raises(turnaround.TurnaroundGate) as ei:
        turnaround.orbit_azimuths(4, 0.1, 720.0)
    assert ei.value.evidence["clause"] == "sweep_revisits_an_azimuth"

    with pytest.raises(turnaround.TurnaroundPlanRefusal) as ei:
        turnaround.compose_view_list([0.0, float("nan")], [0.0, 0.0])
    assert ei.value.evidence["clause"] == "azimuth_not_finite"

    with pytest.raises(turnaround.TurnaroundGate) as ei:
        turnaround.compose_view_list([0.1, 360.1], [0.0, 0.0])
    assert ei.value.evidence["clause"] == "view_list_revisits_a_direction"


# --------------------------------------------------------- F-3a4e3d6b & F-f7e170ac startframe

def test_f3a4e3d6b_and_ff7e170ac_startframe_finite_guards():
    with pytest.raises(startframe.AlphaGate) as ei:
        startframe.composite_colour("nan,0.5,0.5")
    assert ei.value.evidence["clause"] == "composite_colour_not_linear_unit_floats"

    pts = [(0.0, 0.0, 0.0), (1.0, float("nan"), 0.0)]
    with pytest.raises(startframe.StartFrameGate) as ei:
        startframe.silhouette_extent(pts, (0.0, -3.0, 0.5), 3.0, 0.0, 0.0,
                                     50.0, 36.0, 64, 64)
    assert ei.value.evidence["clause"] == "point_cloud_not_finite"

    with pytest.raises(startframe.StartFrameGate) as ei:
        startframe.framing_cloud(pts)
    assert ei.value.evidence["clause"] == "point_cloud_not_finite"


# --------------------------------------------------------- F-7b02bdea & F-e82d485e framing

def test_f7b02bdea_and_fe82d485e_framing_guards(tmp_path):
    with pytest.raises(framing.FramingError) as ei:
        framing._norm((float("nan"), 0.0, 0.0))
    assert ei.value.evidence["clause"] == "non_finite_direction"

    with pytest.raises(framing.FramingError) as ei:
        framing.camera_basis((float("inf"), 0.0, 0.0), (0.0, 0.0, 0.0))
    assert ei.value.evidence["clause"] == "non_finite_direction"

    cloud = [(0.0, 0.0, -0.5), (0.0, 0.0, 0.5), (0.2, 0.0, 0.0), (-0.2, 0.0, 0.0)]
    with pytest.raises(framing.FramingError) as ei:
        framing.solve_camera(cloud, cloud, float("inf"), 0.0, 50.0, 36.0, 64, 64, 0.8, 0.5)
    assert ei.value.evidence["clause"] == "angle_not_finite"

    with pytest.raises(framing.FramingError) as ei:
        framing.solve_camera(cloud, cloud, 0.0, 0.0, 50.0, 36.0, 64, 64, 0.8, 0.5, passes=0)
    assert ei.value.evidence["clause"] == "passes_not_positive"

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken", encoding="utf-8")
    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(bad_json), {"azimuth_deg": 0.0})
    assert ei.value.evidence["clause"] == "pinned_camera_json_unreadable"

    arr_json = tmp_path / "arr.json"
    arr_json.write_text("[]", encoding="utf-8")
    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(arr_json), {"azimuth_deg": 0.0})
    assert ei.value.evidence["clause"] == "pinned_camera_root_not_an_object"

    pin_path = tmp_path / "pin.json"
    pin_path.write_text(json.dumps({
        "camera": {"target": [0.0, 0.0, 0.5], "radius": 2.0, "azimuth_deg": 0.0}
    }), encoding="utf-8")
    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(pin_path), "bad")
    assert ei.value.evidence["clause"] == "expectation_not_a_mapping"

    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(pin_path), {"azimuth_deg": float("nan")})
    assert ei.value.evidence["clause"] == "expected_field_not_finite"

    pin_path.write_text(
        '{"camera": {"target": [NaN, 0.0, 0.5], "radius": 2.0, "azimuth_deg": 0.0}}',
        encoding="utf-8",
    )
    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(pin_path), {"azimuth_deg": 0.0})
    assert ei.value.evidence["clause"] == "target_coordinate_not_finite"

    pin_path.write_text(
        '{"camera": {"target": [0.0, 0.0, 0.5], "radius": 2.0, "azimuth_deg": NaN}}',
        encoding="utf-8",
    )
    with pytest.raises(framing.PinnedCameraGate) as ei:
        framing.load_pinned_camera(str(pin_path), {"azimuth_deg": 0.0})
    assert ei.value.evidence["clause"] == "pinned_field_not_finite"


# --------------------------------------------------------- F-a0996cfd pngio

def test_fa0996cfd_pngio_limits_iend_bomb_and_chunk_path(tmp_path):
    # Huge declared IHDR bounds refused BEFORE decompression with zero large alloc
    ihdr_huge = struct.pack(">IIBBBBB", 10000, 10000, 8, 6, 0, 0, 0)
    p_huge = tmp_path / "huge.png"
    p_huge.write_bytes(_raw_png([(b"IHDR", ihdr_huge), (b"IDAT", b"x"), (b"IEND", b"")]))
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_huge))
    assert ei.value.evidence["clause"] == "png_dimensions_exceed_limit"

    ihdr_1x1 = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    p_nonempty_iend = tmp_path / "iend.png"
    p_nonempty_iend.write_bytes(
        _raw_png([(b"IHDR", ihdr_1x1), (b"IDAT", zlib.compress(b"\x00\x05")), (b"IEND", b"!")])
    )
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_nonempty_iend))
    assert ei.value.evidence["clause"] == "png_iend_nonempty"

    p_no_iend = tmp_path / "no_iend.png"
    p_no_iend.write_bytes(
        _raw_png([(b"IHDR", ihdr_1x1), (b"IDAT", zlib.compress(b"\x00\x05"))])
    )
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_no_iend))
    assert ei.value.evidence["clause"] == "png_missing_iend"

    p_bomb = tmp_path / "bomb.png"
    p_bomb.write_bytes(
        _raw_png([(b"IHDR", ihdr_1x1), (b"IDAT", zlib.compress(b"\x00" * 1024)), (b"IEND", b"")])
    )
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_bomb))
    assert ei.value.evidence["clause"] == "png_zlib_bomb"

    p_incomplete = tmp_path / "inc.png"
    stream = zlib.compress(b"\x00\x05")[:-4]
    p_incomplete.write_bytes(_raw_png([(b"IHDR", ihdr_1x1), (b"IDAT", stream), (b"IEND", b"")]))
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_incomplete))
    assert ei.value.evidence["clause"] == "png_zlib_incomplete"

    p_trunc = tmp_path / "trunc.png"
    p_trunc.write_bytes(b"\x89PNG\r\n\x1a\n" + _png_pack_chunk(b"IHDR", ihdr_1x1) + b"\x00\x00")
    with pytest.raises(pngio.PngWriteError) as ei:
        pngio.read_png(str(p_trunc))
    assert ei.value.evidence["clause"] == "png_truncated"
    assert ei.value.evidence["path"] == str(p_trunc)
    assert str(p_trunc) in str(ei.value)


# --------------------------------------------------------- F-6f8d8651 & F-c6701254 glb

def test_f6f8d8651_and_fc6701254_glb_json_container_and_accessor_guards(tmp_path):
    bad_json = _glb_container(tmp_path / "badjson.glb", b"{broken", b"")
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_chunks(bad_json)
    assert ei.value.evidence["clause"] == "malformed_json_chunk"

    nonfinite_json = _glb_container(tmp_path / "nanjson.glb", b'{"asset": NaN}', b"")
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_chunks(nonfinite_json)
    assert ei.value.evidence["clause"] == "json_chunk_non_finite_constant"

    list_json = _glb_container(tmp_path / "listjson.glb", b"[]", b"")
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_chunks(list_json)
    assert ei.value.evidence["clause"] == "json_root_not_an_object"

    doc, raw_bin = _anim_doc(view_overrides={0: {"byteOffset": True}})
    p_bool = _glb_container(tmp_path / "bool_off.glb", json.dumps(doc).encode("utf-8"), raw_bin)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_bool, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "glb_field_not_an_integer"

    doc, raw_bin = _anim_doc(acc_overrides={0: {"byteOffset": -4}})
    p_neg = _glb_container(tmp_path / "neg_off.glb", json.dumps(doc).encode("utf-8"), raw_bin)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_neg, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "glb_integer_below_minimum"

    doc, raw_bin = _anim_doc()
    doc["nodes"] = ["bad_node"]
    p_type = _glb_container(tmp_path / "bad_node.glb", json.dumps(doc).encode("utf-8"), raw_bin)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_type, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "glb_container_wrong_type"

    doc, raw_bin = _anim_doc(view_overrides={0: {"byteLength": 4}})
    p_past = _glb_container(tmp_path / "past_bv.glb", json.dumps(doc).encode("utf-8"), raw_bin)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_past, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "animation_accessor_past_bufferview"

    # Trigger struct.error inside _accessor_values via monkeypatched struct.unpack_from
    doc_ok, bin_ok = _anim_doc()
    p_unpack = _glb_container(tmp_path / "unpack.glb", json.dumps(doc_ok).encode("utf-8"), bin_ok)
    mp = pytest.MonkeyPatch()
    mp.setattr(glb.struct, "unpack_from", lambda *a, **k: (_ for _ in ()).throw(struct.error("boom")))
    try:
        with pytest.raises(glb.MalformedGLB) as ei:
            glb.read_animation(p_unpack, sitelist_names=list(sitelist.ALL_NAMES))
        assert ei.value.evidence["clause"] == "animation_accessor_unpack_failed"
    finally:
        mp.undo()

    doc_nan_t, bin_nan_t = _anim_doc(times=(0.0, float("nan")))
    p_nant = _glb_container(tmp_path / "nant.glb", json.dumps(doc_nan_t).encode("utf-8"), bin_nan_t)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_nant, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "animation_times_not_finite"

    doc_dec, bin_dec = _anim_doc(times=(1.0, 0.5))
    p_dec = _glb_container(tmp_path / "dec.glb", json.dumps(doc_dec).encode("utf-8"), bin_dec)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_dec, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "animation_times_decreasing"

    doc_nan_v, bin_nan_v = _anim_doc(quats=(0.0, float("nan"), 0.0, 1.0, 0.0, 0.0, 0.0, 1.0))
    p_nanv = _glb_container(tmp_path / "nanv.glb", json.dumps(doc_nan_v).encode("utf-8"), bin_nan_v)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_nanv, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "animation_values_not_finite"

    doc_big, bin_big = _anim_doc(times=(0.0, 1e35))
    p_big = _glb_container(tmp_path / "big.glb", json.dumps(doc_big).encode("utf-8"), bin_big)
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.read_animation(p_big, fps=1e300, sitelist_names=list(sitelist.ALL_NAMES))
    assert ei.value.evidence["clause"] == "animation_duration_overflow"


# --------------------------------------------------------- F-adc64e5c & F-9a125225 channels

def test_fadc64e5c_and_f9a125225_channels_guards():
    z = np.ones((4, 4), dtype=np.float64)
    z[1, 1] = float("nan")
    n = np.zeros((4, 4, 3), dtype=np.float64)
    n[..., 2] = 1.0
    m = np.ones((4, 4), dtype=np.uint8)
    with pytest.raises(channels.DepthError) as ei:
        channels.derive_edge(z, n, m, 0.05, 30.0)
    assert ei.value.evidence["clause"] == "non_finite_geometry_depth"

    with pytest.raises(channels.ChannelEncodeError) as ei:
        channels.encode_softedge(np.array([[float("inf"), 0.5]], dtype=np.float64))
    assert ei.value.evidence["clause"] == "non_finite_encoder_input"

    with pytest.raises(channels.ChannelEncodeError) as ei:
        channels.encode_canny(np.array([[float("nan"), 1.0]], dtype=np.float64))
    assert ei.value.evidence["clause"] == "non_finite_encoder_input"

    flow = np.zeros((2, 2, 2), dtype=np.float64)
    flow[0, 0, 0] = float("inf")
    with pytest.raises(channels.ChannelEncodeError) as ei:
        channels.encode_flow(flow, np.ones((2, 2), dtype=np.uint8), max_mag=1.0)
    assert ei.value.evidence["clause"] == "non_finite_encoder_input"

    with pytest.raises(ArmatureError) as ei:
        channels.encode_softedge(np.zeros((0, 4), dtype=np.float64))
    assert ei.value.evidence["clause"] == "empty_channel_array"


# --------------------------------------------------------- F-d2aa2623 openpose

def test_fd2aa2623_openpose_rejects_non_finite_keypoints_and_sites():
    kp = np.zeros((openpose.KEYPOINT_COUNT, 3), dtype=np.float64)
    for i in range(openpose.KEYPOINT_COUNT):
        kp[i] = (32.0, 32.0, 1.0)
    kp[3, 2] = float("nan")
    with pytest.raises(openpose.ConventionError) as ei:
        openpose.draw_body(np.zeros((64, 64, 3), dtype=np.uint8), kp)
    assert ei.value.evidence["clause"] == "confidence_not_a_number"

    sites = {aliases[0]: (float(i), float(i + 1))
             for i, (_, aliases) in enumerate(openpose.BODY_SITE_ALIASES)}
    with pytest.raises(ArmatureError) as ei:
        openpose.body_from_sites(sites, conf=float("inf"))
    assert ei.value.evidence["clause"] == "body_confidence_unreadable"

    sites["nose"] = (float("nan"), 2.0)
    with pytest.raises(ArmatureError) as ei:
        openpose.body_from_sites(sites, conf=1.0)
    assert ei.value.evidence["clause"] == "body_site_not_finite"


# --------------------------------------------------------- F-75f6ec59 & F-7cd444e2 lift_solve

def test_f75f6ec59_and_f7cd444e2_lift_solve(tmp_path):
    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve._unit((float("nan"), 0.0, 0.0), "dir")
    assert ei.value.evidence["clause"] == "direction_not_finite"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.frame_from((1.0, 0.0, 0.0), (0.0, float("inf"), 0.0), "test")
    assert ei.value.evidence["clause"] == "direction_not_finite"

    nan_mat = ((float("nan"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.geodesic_deg(nan_mat, lift_solve.IDENTITY)
    assert ei.value.evidence["clause"] == "geodesic_trace_not_finite"

    import test_lift_solve as tls
    rest, obs, _ = tls._round_trip_inputs()
    obs_nan = dict(obs)
    obs_nan["wrist_L"] = (float("nan"), 0.0, 0.0)
    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(rest, obs_nan)
    assert ei.value.evidence["clause"] == "site_not_finite"

    bad_rec = [{"frame": 0, "local": _identity_local()}]
    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.validate_motion_record(bad_rec)
    assert ei.value.evidence["clause"] == "root_is_not_a_3_vector"

    bad_schema = tmp_path / "schema_bool.json"
    bad_schema.write_text(json.dumps({
        "motion_schema": True,
        "frames": [{"frame": 0, "local": _identity_local(), "root": [0.0, 0.0, 0.0]}],
    }), encoding="utf-8")
    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.load_motion_record(str(bad_schema))
    assert ei.value.evidence["clause"] == "motion_schema_unreadable"


# --------------------------------------------------------- F-49be9789 & F-7cd444e2 resample

def test_f49be9789_and_f7cd444e2_resample():
    with pytest.raises(resample.ResampleError) as ei:
        resample.quat_normalise((float("nan"), 0.0, 0.0, 1.0))
    assert ei.value.evidence["clause"] == "quaternion_not_finite"

    with pytest.raises(resample.ResampleError) as ei:
        resample.slerp((1.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), float("nan"))
    assert ei.value.evidence["clause"] == "slerp_t_not_finite"

    nan_mat = ((float("nan"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    with pytest.raises(resample.ResampleError) as ei:
        resample.geodesic_deg(nan_mat, lift_solve.IDENTITY)
    assert ei.value.evidence["clause"] == "geodesic_trace_not_finite"

    with pytest.raises(resample.ResampleError) as ei:
        resample.fps_for(float("nan"), 4, 8)
    assert ei.value.evidence["clause"] == "fps_src_not_finite"

    with pytest.raises(resample.ResampleError) as ei:
        resample.fps_for(24.0, 1, 8)
    assert ei.value.evidence["clause"] == "fps_for_too_few_source_samples"

    frames = [
        {"frame": 0, "local": _identity_local(), "root": [0.0, float("nan"), 0.0]},
        {"frame": 1, "local": _identity_local(), "root": [0.0, 0.0, 0.0]},
    ]
    with pytest.raises(resample.ResampleError) as ei:
        resample.resample_frames(frames, 3)
    assert ei.value.evidence["clause"] == "root_is_not_a_3_vector"

    with pytest.raises(resample.ResampleError) as ei:
        resample.decimate_frames(frames, max_step_deg=float("inf"))
    assert ei.value.evidence["clause"] == "decimate_budget_not_positive"


# --------------------------------------------------------- F-6ebb7e8e posearc

def test_f6ebb7e8e_posearc_guards():
    with pytest.raises(SpecError) as ei:
        posearc.arc_readout(posearc.POSE_ARCS["arm_r_raise"], 1, 0.0, 90.0)
    assert ei.value.evidence["clause"] == "too_few_frames_for_an_arc"

    with pytest.raises(SpecError) as ei:
        posearc.arc_readout(posearc.POSE_ARCS["arm_r_raise"], 33, 0.0, float("inf"))
    assert ei.value.evidence["clause"] == "arc_angle_not_finite"


# --------------------------------------------------------- F-83601942 landmarks

def test_f83601942_landmarks_guards():
    verts = np.zeros((16, 3), dtype=np.float64)
    verts[3, 1] = float("nan")
    with pytest.raises(landmarks.LandmarkError) as ei:
        landmarks.band_profile(verts, n_bands=8)
    assert ei.value.evidence["clause"] == "vertices_not_finite"

    with pytest.raises(landmarks.LandmarkError) as ei:
        landmarks.facing(verts, 0.1, 1.7, 0.0)
    assert ei.value.evidence["clause"] == "vertices_not_finite"

    with pytest.raises(landmarks.LandmarkError) as ei:
        landmarks.derive_proportion_fallback(verts)
    assert ei.value.evidence["clause"] == "vertices_not_finite"

    with pytest.raises(landmarks.LandmarkError) as ei:
        landmarks.derive_from_imported_sites({"hip_L": (0.0, float("nan"), 0.9)})
    assert ei.value.evidence["clause"] == "imported_site_not_finite"


# --------------------------------------------------------- F-4dba759c joints

def test_f4dba759c_joints_guards():
    pts = np.zeros((6, 3), dtype=np.float64)
    pts[2, 0] = float("nan")
    with pytest.raises(joints.LandmarkError) as ei:
        joints.sphere_fit(pts)
    assert ei.value.evidence["clause"] == "sphere_points_not_finite"

    derived = {
        "landmarks": {"shoulder_L": (0.0, 0.0, 1.4)},
        "traces": {"arm_L": [{"z": 1.4, "r_mean": 0.02}]},
    }
    with pytest.raises(joints.LandmarkError) as ei:
        joints.snap_sites_to_balls(derived, [])
    assert ei.value.evidence["clause"] == "snappable_segment_endpoint_missing"

    table = {
        "elbow_L": {"matched": True, "offset": 0.0, "offset_vector": [0.0, 0.0, 0.0],
                    "offset_as_fraction_of_segment": 0.0},
        "wrist_L": {"matched": True, "offset": 0.05, "offset_vector": [0.05, 0.0, 0.0],
                    "offset_as_fraction_of_segment": 0.25},
    }
    res = joints.verdict(table)
    assert res["offset_spread_ratio"] is None
    assert "THE SUBJECT" in res["ruling"]
    json.dumps(res, allow_nan=False)


# --------------------------------------------------------- F-9ed2301b binding

def test_f9ed2301b_binding_guards():
    verts_nan = np.array([[0.0, 0.0, 0.0], [1.0, float("nan"), 0.0]])
    bones = [{"name": "a", "head": (0.0, 0.0, 0.0), "tail": (0.0, 0.0, 1.0), "parent": None}]
    with pytest.raises(ArmatureError) as ei:
        binding.rigid_segment_weights(verts_nan, bones, {"a": 0.1})
    assert ei.value.evidence["clause"] == "binding_geometry_not_finite"

    verts_ok = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.5]])
    bad_bones = [{"name": "a", "head": (0.0, float("inf"), 0.0), "tail": (0.0, 0.0, 1.0), "parent": None}]
    with pytest.raises(ArmatureError) as ei:
        binding.bounded_heat_weights(verts_ok, bad_bones, {"a": 0.1})
    assert ei.value.evidence["clause"] == "binding_bone_endpoint_not_finite"

    with pytest.raises(ArmatureError) as ei:
        binding.rigid_segment_weights(verts_ok, bones, {"a": float("inf")})
    assert ei.value.evidence["clause"] == "bone_radius_not_positive"


# --------------------------------------------------------- F-9071cb84 assembly

def test_f9071cb84_assembly_guards():
    # Mixed int/str source ids in batch slots must be deduplicated cleanly
    g = {
        "10": {"class_type": "LoadImage", "inputs": {}},
        "1": {"class_type": "BatchImagesNode",
              "inputs": {"images.image0": [10, 0], "images.image1": ["10", 0]}},
        "2": {"class_type": "CreateVideo", "inputs": {"images": ["1", 0]}},
        "3": {"class_type": "SaveVideo", "inputs": {"video": ["2", 0]}},
    }
    with pytest.raises(assembly.AssemblyGate) as ei:
        assembly.gate_batch_topology(g, 2, "1", "2", "3", expected_sources=["10", "11"])
    assert "duplicated_load_image" in ei.value.evidence["clauses"]

    # Unreadable inputs mapping reported cleanly
    g_bad_in = {
        "1": {"class_type": "BatchImagesNode", "inputs": []},
        "2": {"class_type": "CreateVideo", "inputs": {"images": ["1", 0]}},
        "3": {"class_type": "SaveVideo", "inputs": {"video": ["2", 0]}},
    }
    with pytest.raises(assembly.AssemblyGate) as ei:
        assembly.gate_batch_topology(g_bad_in, 1, "1", "2", "3", expected_sources=["10"])
    assert ei.value.evidence["clause"] == "node_inputs_unreadable"

    g_valid = {"1": {"class_type": "BatchImagesNode", "inputs": {"images.image0": ["10", 0]}}}
    with pytest.raises(assembly.CascadeGate) as ei:
        assembly.gate_slot_ceiling(g_valid, cap=0)
    assert ei.value.evidence["clause"] == "cap_below_one"

    with pytest.raises(assembly.CascadeGate) as ei:
        assembly.gate_slot_ceiling(g_valid, group_size=0)
    assert ei.value.evidence["clause"] == "declared_group_size_below_one"

    with pytest.raises(assembly.CascadeGate) as ei:
        assembly.gate_slot_ceiling({"1": {"class_type": "BatchImagesNode", "inputs": []}})
    assert ei.value.evidence["clause"] == "cascade_node_inputs_unreadable"


# --------------------------------------------------------- F-b1d84e2a clipcompare

def test_fb1d84e2a_clipcompare_guards():
    with pytest.raises(clipcompare.ClipCompareError) as ei:
        clipcompare.downsample(np.zeros((4, 4, 3), dtype=np.uint8), step=0)
    assert ei.value.evidence["clause"] == "invalid_downsample_step"

    with pytest.raises(clipcompare.ClipCompareError) as ei:
        clipcompare.order_check([], [])
    assert ei.value.evidence["clause"] == "empty_clip"

    tiny = np.zeros((1, 4, 3), dtype=np.uint8)
    with pytest.raises(clipcompare.ClipCompareError) as ei:
        clipcompare.gradient_split(tiny, tiny)
    assert ei.value.evidence["clause"] == "frame_too_small_for_gradient"

    pair = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(clipcompare.ClipCompareError) as ei:
        clipcompare.gradient_split(pair, pair, top_frac=float("nan"))
    assert ei.value.evidence["clause"] == "gradient_band_fraction_out_of_range"


# --------------------------------------------------------- F-d654e843 clipstats

def test_fd654e843_clipstats_finite_luma_and_single_pass_generators():
    gen = (np.full((4, 4, 3), v, dtype=np.uint8) for v in (10, 20, 10))
    df = clipstats.distinct_frames(gen)
    assert df["n_frames"] == 3
    assert df["n_distinct"] == 2

    frames_nan = [
        np.full((2, 2, 3), 10.0, dtype=np.float64),
        np.full((2, 2, 3), float("nan"), dtype=np.float64),
        np.full((2, 2, 3), 30.0, dtype=np.float64),
    ]
    ls = clipstats.luma_series(iter(frames_nan))
    assert math.isfinite(ls["mean_luma_over_clip"])
    assert ls["mean_luma_over_clip"] == pytest.approx(20.0, abs=1e-6)
    assert ls["luma_range_over_clip"] == pytest.approx(20.0, abs=1e-6)

    all_nan = [np.full((2, 2, 3), float("nan"), dtype=np.float64)]
    ls_nan = clipstats.luma_series(all_nan)
    assert ls_nan["mean_luma_over_clip"] is None
    assert ls_nan["luma_range_over_clip"] is None


# --------------------------------------------------------- F-a992382b aapose

def test_fa992382b_aapose_body_and_hand_finite_guards():
    from armature_core import aapose

    sites = {name: (float(i), float(i + 1), 0.0)
             for i, name in enumerate(aapose.required_sites())}

    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(sites, conf=float("inf"))
    assert ei.value.evidence["clause"] == "body_confidence_unreadable"

    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(sites, conf=True)
    assert ei.value.evidence["clause"] == "body_confidence_unreadable"

    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(sites, conf="bad")
    assert ei.value.evidence["clause"] == "body_confidence_unreadable"

    bad_sites = dict(sites)
    bad_sites["nose"] = (float("nan"), 1.0)
    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(bad_sites, conf=1.0)
    assert ei.value.evidence["clause"] == "body_site_not_finite"

    bool_sites = dict(sites)
    bool_sites["nose"] = (True, 1.0)
    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(bool_sites, conf=1.0)
    assert ei.value.evidence["clause"] == "body_site_not_finite"

    str_sites = dict(sites)
    str_sites["nose"] = "bad"
    with pytest.raises(ArmatureError) as ei:
        aapose.body_from_sites(str_sites, conf=1.0)
    assert ei.value.evidence["clause"] == "body_site_not_finite"

    with pytest.raises(ArmatureError) as ei:
        aapose.hand_frame((0.0, 0.0, 0.0), (0.0, 0.1, float("nan")), (0.0, -0.3, 0.0))
    assert ei.value.evidence["clause"] == "hand_vector_not_finite"

    with pytest.raises(ArmatureError) as ei:
        aapose.hand_frame((0.0, 0.0, 0.0), (0.0, 0.1, 0.0), (0.0, float("nan"), 0.0))
    assert ei.value.evidence["clause"] == "hand_vector_not_finite"

    with pytest.raises(ArmatureError) as ei:
        aapose.hand_frame((0.0, 0.0, 0.0), (True, 0.1, 0.0), (0.0, -0.3, 0.0))
    assert ei.value.evidence["clause"] == "hand_vector_not_finite"

    with pytest.raises(ArmatureError) as ei:
        aapose.mitten_hand((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), float("inf"))
    assert ei.value.evidence["clause"] == "hand_length_not_positive"

    with pytest.raises(ArmatureError) as ei:
        aapose.mitten_hand((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), True)
    assert ei.value.evidence["clause"] == "hand_length_not_positive"

    with pytest.raises(ArmatureError) as ei:
        aapose.mitten_hand((0.0, float("nan"), 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), 1.0)
    assert ei.value.evidence["clause"] == "hand_vector_not_finite"


# --------------------------------------------------------- F-aa87d253 glb embedded_images

def test_faa87d253_glb_embedded_images_validates_containers(tmp_path):
    p_bad_img = _glb_container(
        tmp_path / "bad_img_elem.glb",
        json.dumps({"asset": {"version": "2.0"}, "images": ["not_a_dict"]}).encode("utf-8"),
        b"",
    )
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.embedded_images(p_bad_img)
    assert ei.value.evidence["clause"] == "glb_container_wrong_type"

    p_bad_imgs = _glb_container(
        tmp_path / "bad_imgs.glb",
        json.dumps({"asset": {"version": "2.0"}, "images": {"0": {}}}).encode("utf-8"),
        b"",
    )
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.embedded_images(p_bad_imgs)
    assert ei.value.evidence["clause"] == "glb_container_wrong_type"

    p_bad_views = _glb_container(
        tmp_path / "bad_views.glb",
        json.dumps({
            "asset": {"version": "2.0"},
            "bufferViews": {"0": {"buffer": 0, "byteLength": 4}},
            "images": [{"bufferView": 0}],
        }).encode("utf-8"),
        b"\x00\x00\x00\x00",
    )
    with pytest.raises(glb.MalformedGLB) as ei:
        glb.embedded_images(p_bad_views)
    assert ei.value.evidence["clause"] == "glb_container_wrong_type"


# --------------------------------------------------------- F-9c921c7c lift_solve root_provider & motion_record

def test_f9c921c7c_lift_solve_root_provider_and_motion_record_guards(tmp_path):
    import test_lift_solve as tls

    rest, obs, _ = tls._round_trip_inputs()

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs, root_provider={"source": "walk_gait", "root": [float("nan"), 0.0, 0.0]})
    assert ei.value.evidence["clause"] == "root_provider_root_not_finite"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs, root_provider={"source": "walk_gait", "root": [True, 0.0, 0.0]})
    assert ei.value.evidence["clause"] == "root_provider_root_not_finite"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs, root_provider={"source": "walk_gait", "root": ["bad", 0.0, 0.0]})
    assert ei.value.evidence["clause"] == "root_provider_root_not_finite"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs, root_provider=lambda r, o, d: ([float("inf"), 0.0, 0.0], "custom"))
    assert ei.value.evidence["clause"] == "root_provider_root_not_finite"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs,
            root_provider={"source": "image_trajectory", "root": [1.0, 2.0, 0.0], "scale": float("nan")})
    assert ei.value.evidence["clause"] == "root_provider_scale_not_positive"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs,
            root_provider={"source": "image_trajectory", "root": [1.0, 2.0, 0.0], "scale": True})
    assert ei.value.evidence["clause"] == "root_provider_scale_not_positive"

    with pytest.raises(lift_solve.SolveError) as ei:
        lift_solve.solve_frame(
            rest, obs,
            root_provider={"source": "image_trajectory", "root": [1.0, 2.0, 0.0], "scale": -1.0})
    assert ei.value.evidence["clause"] == "root_provider_scale_not_positive"

    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.validate_motion_record("bad")
    assert ei.value.evidence["clause"] == "motion_record_frames_not_a_list"

    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.validate_motion_record(["bad"])
    assert ei.value.evidence["clause"] == "motion_record_frame_not_a_dict"

    bad_frames_path = tmp_path / "bad_frames.json"
    bad_frames_path.write_text(json.dumps({"motion_schema": 1, "frames": ["bad"]}), encoding="utf-8")
    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.load_motion_record(str(bad_frames_path))
    assert ei.value.evidence["clause"] == "motion_record_frame_not_a_dict"

    bad_json_path = tmp_path / "bad_json.json"
    bad_json_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.load_motion_record(str(bad_json_path))
    assert ei.value.evidence["clause"] == "motion_record_unreadable"

    with pytest.raises(lift_solve.SolveGate) as ei:
        lift_solve.load_motion_record(str(tmp_path / "missing.json"))
    assert ei.value.evidence["clause"] == "motion_record_unreadable"
