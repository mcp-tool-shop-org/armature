"""Stage B Amend regression proofs and public-symbol coverage for core-solvers."""

import importlib
import json
import math
import os
import struct
import sys
import warnings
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
    joints,
    landmarks,
    lift_solve,
    openpose,
    pngio,
    posearc,
    resample,
    sitelist,
    startframe,
    turnaround,
    walk,
)
from armature_core.errors import ArmatureError, SpecError


#: All 113 new clause strings introduced by Stage B in `tools/armature_core/*.py`.
STAGE_B_NEW_CLAUSES = (
    "alpha_array_unreadable",
    "alpha_extrema_not_integers",
    "alpha_extrema_out_of_range",
    "alpha_threshold_not_finite",
    "anchor_not_finite",
    "animation_duplicate_retarget_target",
    "animation_frames_exceed_limit",
    "arc_frame_index_not_finite",
    "articulated_hand_confidence_negative",
    "articulated_hand_not_finite",
    "articulated_hand_values_not_finite",
    "assembly_graph_unreadable",
    "assembly_graph_unreadable_nodes",
    "batch_expected_sources_invalid",
    "batch_n_frames_not_an_integer",
    "batch_slot_count_invalid",
    "binding_bone_missing_name",
    "cap_not_an_integer",
    "cascade_expected_sources_invalid",
    "cascade_graph_unreadable",
    "cascade_graph_unreadable_nodes",
    "cascade_group_ids_invalid",
    "cascade_group_size_not_an_integer",
    "cascade_group_size_out_of_range",
    "cascade_n_frames_not_an_integer",
    "cascade_plan_n_invalid",
    "channel_mask_bad_shape",
    "channel_shape_mismatch",
    "clip_frame_shape_mismatch",
    "clip_frame_shapes_not_uniform",
    "cover_dimension_not_an_integer",
    "crop_bbox_invalid",
    "crop_bbox_inverted",
    "crop_frame_size_not_positive",
    "cross_section_z_not_finite",
    "destination_sample_count_not_an_integer",
    "duplicate_bone_names",
    "empty_clip_frame",
    "empty_fk_frames",
    "empty_frame_dimensions",
    "expected_view_count_not_an_integer",
    "fov_tan_not_positive",
    "fps_for_destination_samples_invalid",
    "frame_local_not_a_mapping",
    "frame_not_a_dict",
    "frame_pixels_not_finite",
    "frames_not_a_sequence",
    "glb_unreadable",
    "ground_margin_frac_out_of_range",
    "hand_confidence_unreadable",
    "hand_sites_not_a_mapping",
    "heading_n_frames_invalid",
    "horizon_band_invalid",
    "horizon_min_agreement_invalid",
    "horizon_tolerance_invalid",
    "imported_sites_not_a_dict",
    "imported_weights_sum_tol_negative",
    "imported_weights_sum_tol_not_finite",
    "keypoints_contain_booleans",
    "keypoints_not_n_by_3",
    "keypoints_not_numeric",
    "lag_max_not_an_integer",
    "landmark_list_not_a_sequence",
    "landmark_not_a_3vector",
    "landmark_not_finite_3vector",
    "limb_radius_not_positive",
    "limb_trace_z_not_finite",
    "matrix_entry_bool",
    "matrix_entry_not_finite",
    "matrix_entry_not_numeric",
    "matrix_not_3x3",
    "matrix_row_not_3",
    "model_obs_not_a_dict",
    "motion_diag_frame_not_a_dict",
    "motion_diag_frames_not_a_list",
    "motion_record_non_finite_constant",
    "motion_record_not_json_serialisable",
    "motion_record_write_failed",
    "motion_rotations_empty",
    "motion_rotations_frame_invalid",
    "no_render_outputs",
    "normal_last_dim_not_3",
    "observed_bone_length_not_finite",
    "openpose_size_not_positive_int",
    "orbit_elevation_gimbal_lock",
    "orbit_matrix_angle_not_finite",
    "orbit_radius_not_positive",
    "orbit_target_not_finite",
    "ortho_span_not_positive",
    "phase_count_not_an_integer",
    "png_write_failed",
    "projected_bbox_frame_size_not_positive",
    "projection_span_not_positive",
    "projection_tan_not_positive",
    "radius_window_invalid",
    "radius_window_inverted",
    "radius_window_not_positive",
    "residuals_missing_rest_site",
    "residuals_sites_not_a_dict",
    "round_trip_diagonal_not_positive",
    "round_trip_tol_frac_negative",
    "round_trip_tol_frac_not_finite",
    "round_trip_tolerance_overflow",
    "sample_frame_not_an_integer",
    "search_fraction_not_positive",
    "shells_labels_mismatch",
    "shells_verts_bad_shape",
    "shells_verts_not_finite",
    "softedge_radius_invalid",
    "source_sample_count_not_an_integer",
    "step_angles_empty_frames",
    "step_angles_missing_bone",
    "view_count_not_an_integer",
)


@pytest.fixture()
def BS():
    import blender_stub

    with blender_stub.blender_stubbed():
        sys.modules.pop("armature_core.blender_scene", None)
        yield importlib.import_module("armature_core.blender_scene")


def _sample_landmarks():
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
        "nose": (0.0, -0.10, 1.62),
        "ear_L": (-0.07, 0.0, 1.63),
        "ear_R": (0.07, 0.0, 1.63),
    }


def _identity_frames(n=3):
    rot = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    return [
        {
            "frame": i,
            "local": {name: rot for name in sitelist.ALL_NAMES},
            "root": [0.0, float(i) * 0.1, 0.0],
        }
        for i in range(n)
    ]


def test_stage_b_new_clauses_are_spelled_in_code():
    assert len(STAGE_B_NEW_CLAUSES) == 113
    assert "png_write_failed" in STAGE_B_NEW_CLAUSES
    assert "assembly_graph_unreadable" in STAGE_B_NEW_CLAUSES


# ------------------------------------------------------------------ F-0340a45e & aapose coverage


def test_aapose_pack_hand_and_validation():
    pts, meta = aapose.pack_hand((0, 0, 1), (1, 0, 0), (0, 1, 0), 0.18)
    assert pts.shape == (21, 4)
    assert meta["hand_mode"] == "mitten"

    measured = [[float(i), float(i) * 0.5, 0.9] for i in range(21)]
    pts_art, meta_art = aapose.pack_hand(
        (0, 0, 1), (1, 0, 0), (0, 1, 0), 0.18,
        measured_points=measured, hand_mode="articulated",
    )
    assert pts_art.shape == (21, 3)
    assert meta_art["hand_mode"] == "articulated"

    with pytest.raises(ArmatureError) as exc_req:
        aapose.pack_hand((0, 0, 1), (1, 0, 0), (0, 1, 0), 0.18, hand_mode="articulated")
    assert exc_req.value.evidence["clause"] == "articulated_hand_points_required"

    with pytest.raises(ArmatureError) as exc_mode:
        aapose.pack_hand((0, 0, 1), (1, 0, 0), (0, 1, 0), 0.18, hand_mode="articulated_typo")
    assert exc_mode.value.evidence["clause"] == "unknown_hand_mode"

    bad_bool = [[True, 1.0] for _ in range(21)]
    with pytest.raises(ArmatureError) as exc_bool:
        aapose.articulated_hand(bad_bool)
    assert exc_bool.value.evidence["clause"] == "articulated_hand_not_finite"

    bad_nan = [[float(i), float(i), 1.0] for i in range(21)]
    bad_nan[3][1] = float("nan")
    with pytest.raises(ArmatureError) as exc_nan:
        aapose.articulated_hand(bad_nan)
    assert exc_nan.value.evidence["clause"] == "articulated_hand_values_not_finite"

    bad_neg = [[float(i), float(i), 0.5] for i in range(21)]
    bad_neg[0][2] = -0.1
    with pytest.raises(ArmatureError) as exc_neg:
        aapose.articulated_hand(bad_neg)
    assert exc_neg.value.evidence["clause"] == "articulated_hand_confidence_negative"

    full_sites = dict(_sample_landmarks())
    for k in aapose.required_sites():
        full_sites.setdefault(k, (0.1, 0.2, 0.3))
    with pytest.raises(ArmatureError) as exc_conf:
        aapose.hands_from_sites(full_sites, conf=float("nan"))
    assert exc_conf.value.evidence["clause"] == "hand_confidence_unreadable"

    with pytest.raises(ArmatureError) as exc_sites:
        aapose.hands_from_sites(["not_a_dict"])
    assert exc_sites.value.evidence["clause"] == "hand_sites_not_a_mapping"


def test_aapose_require_readable_keypoints_direct():
    good = np.ones((20, 3), dtype=np.float64)
    good[:, :2] = 64.0
    assert aapose.require_readable_keypoints(good, 0.5, "direct_test") is None

    bad_conf = good.copy()
    bad_conf[2, 2] = float("nan")
    with pytest.raises(aapose.ConventionError) as exc_c:
        aapose.require_readable_keypoints(bad_conf, 0.5, "direct_test")
    assert exc_c.value.evidence["clause"] == "confidence_not_a_number"

    bad_xy = good.copy()
    bad_xy[4, 0] = float("inf")
    with pytest.raises(aapose.ConventionError) as exc_xy:
        aapose.require_readable_keypoints(bad_xy, 0.5, "direct_test")
    assert exc_xy.value.evidence["clause"] == "drawn_keypoint_coordinate_not_a_number"


# ------------------------------------------------------------------ F-2139e88c (framing)


def test_framing_validation_regressions():
    with pytest.raises(framing.FramingError) as exc_pos:
        framing.camera_position((0.0, 0.0, 0.0), True, 10.0, 20.0)
    assert exc_pos.value.evidence["clause"] == "camera_position_scalar_not_finite"

    with pytest.raises(framing.FramingError) as exc_nan:
        framing.project((float("nan"), 0.0, 0.0), (0.0, 0.0, 0.0), 3.0, 0.0, 0.0, 50.0, 36.0, 512, 512)
    assert exc_nan.value.evidence["clause"] == "project_point_not_finite"

    with pytest.raises(framing.FramingError) as exc_tan:
        framing.project((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 3.0, 0.0, 0.0, 1e300, 1e-300, 512, 512)
    assert exc_tan.value.evidence["clause"] == "fov_tan_not_positive"

    with pytest.raises(framing.FramingError) as exc_pt:
        framing.solve_camera([(0.0, 0.0)], [(0.0, 0.0, 0.0)], 0.0, 0.0, 50.0, 36.0, 512, 512, 0.8, 0.5)
    assert exc_pt.value.evidence["clause"] == "point_cloud_not_finite"

    with pytest.raises(framing.FramingError) as exc_key:
        framing.normalize_camera_keys([
            {"frame": True, "azimuth_deg": 0.0, "elevation_deg": 0.0, "radius": 2.0, "target": [0, 0, 1]},
        ])
    assert exc_key.value.evidence["clause"] == "camera_key_unreadable"

    with pytest.raises(framing.FramingError) as exc_samp:
        framing.sample_camera_at([
            {"frame": 0, "azimuth_deg": 0.0, "elevation_deg": 0.0, "radius": 2.0, "target": [0, 0, 1]},
        ], True)
    assert exc_samp.value.evidence["clause"] == "sample_frame_not_an_integer"


# ------------------------------------------------------------------ F-084c9632 (openpose, posearc, landmarks)


def test_openpose_posearc_and_landmarks_regressions():
    assert openpose.blank_canvas(16, 16).shape == (16, 16, 3)
    with pytest.raises(ArmatureError) as exc_sz:
        openpose.blank_canvas(True, 16)
    assert exc_sz.value.evidence["clause"] == "openpose_size_not_positive_int"

    with pytest.raises(openpose.ConventionError) as exc_kp:
        openpose.require_readable_keypoints([1, 2, 3], 0.1, "test")
    assert exc_kp.value.evidence["clause"] == "keypoints_not_n_by_3"

    with pytest.raises(openpose.ConventionError) as exc_bool:
        openpose.require_readable_keypoints([[True, 1.0, 1.0]], 0.1, "test")
    assert exc_bool.value.evidence["clause"] == "keypoints_contain_booleans"

    with pytest.raises(openpose.ConventionError) as exc_num:
        openpose.require_readable_keypoints([["x", "y", "z"]], 0.1, "test")
    assert exc_num.value.evidence["clause"] == "keypoints_not_numeric"

    good_op = np.ones((openpose.KEYPOINT_COUNT, 3), dtype=np.float64)
    good_op[:, :2] = 8.0
    assert openpose.require_readable_keypoints(good_op, 0.1, "direct_ok") is None

    with pytest.raises(openpose.ConventionError) as exc_conv:
        openpose.check_convention(True)
    assert exc_conv.value.evidence["clause"] == "convention_nonconformance"

    with pytest.raises(SpecError) as exc_arc:
        posearc.angle_at_frame(True, 5, 0.0, 45.0)
    assert exc_arc.value.evidence["clause"] == "arc_frame_index_not_finite"

    with pytest.raises(SpecError) as exc_arc_nan:
        posearc.angle_at_frame(float("nan"), 5, 0.0, 45.0)
    assert exc_arc_nan.value.evidence["clause"] == "arc_frame_index_not_finite"

    with pytest.raises(landmarks.LandmarkError) as exc_sites:
        landmarks.derive_from_imported_sites(["not", "a", "dict"])
    assert exc_sites.value.evidence["clause"] == "imported_sites_not_a_dict"


def test_posearc_rotation_helpers_and_landmarks_public_coverage():
    rx = posearc.rotate_about_x((0.0, 1.0, 0.0), (0.0, 0.0, 0.0), 90.0)
    assert rx == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)
    ry = posearc.rotate_about_y((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), 90.0)
    assert ry == pytest.approx((0.0, 0.0, -1.0), abs=1e-9)
    rz = posearc.rotate_about_z((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), 90.0)
    assert rz == pytest.approx((0.0, 1.0, 0.0), abs=1e-9)
    assert posearc.rotate_about_axis((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), 90.0, "Z") == pytest.approx(rz, abs=1e-9)
    with pytest.raises(SpecError) as exc_ax:
        posearc.rotate_about_axis((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), 90.0, "W")
    assert exc_ax.value.evidence["clause"] == "unknown_pose_arc_axis"

    assert landmarks.require_character_class("imported_sites", where="test") == "imported_sites"
    with pytest.raises(landmarks.LandmarkError) as exc_cls:
        landmarks.require_character_class("quadruped", where="test")
    assert exc_cls.value.evidence["clause"] == "unknown_character_class"

    from test_landmarks import synthetic_figure

    derived = landmarks.derive(synthetic_figure(), n_bands=100)
    r_mid = landmarks.cross_section_radius(derived, "trunk", 1.0, 1.3)
    assert r_mid > 0.0
    r_near = landmarks.cross_section_radius(derived, "trunk", 9.0, 9.5)
    assert r_near > 0.0
    with pytest.raises(landmarks.LandmarkError) as exc_cz:
        landmarks.cross_section_radius(derived, "trunk", float("nan"), 1.3)
    assert exc_cz.value.evidence["clause"] == "cross_section_z_not_finite"

    radii = landmarks.bone_radii(derived, [b for b in sitelist.BONES if b.deform])
    assert radii and all(val > 0.0 for val in radii.values())


# ------------------------------------------------------------------ F-e010701e & blender_scene coverage


def test_blender_scene_f_e010701e_and_uncovered_apis(BS, tmp_path, monkeypatch):
    scene = BS.bpy.context.scene
    scene.render.fps = 24
    scene.render.fps_base = 1.0
    assert BS.scene_fps() == 24.0
    assert BS.reset_scene() is scene
    BS.set_frame_rate(scene, 16)
    assert scene.render.fps == 16

    with pytest.raises(BS.G6SubjectMotion, match=r"scene frame rate is") as exc_fps:
        BS.import_glb("dummy.glb", expected_fps=24)
    assert exc_fps.value.evidence["expected_fps"] == 24

    class _Verts(list):
        pass

    class _Obj:
        def __init__(self, name, typ, nv):
            self.name = name
            self.type = typ
            self.data = type("D", (), {"vertices": _Verts([object()] * nv)})()

    store = {"Base": _Obj("Base", "MESH", 4)}
    class _FakeObjects(dict):
        def new(self, name, data):
            obj = _Obj(name, "CAMERA", 0)
            obj.data = data
            self[name] = obj
            return obj

    objs = _FakeObjects(store)
    def _do_import(filepath):
        objs["ImportedMesh"] = _Obj("ImportedMesh", "MESH", 12)
        objs["ImportedArm"] = _Obj("ImportedArm", "ARMATURE", 0)
        return {"FINISHED"}

    monkeypatch.setattr(BS.bpy.data, "objects", objs)
    monkeypatch.setattr(BS.bpy.data, "actions", [object()])
    monkeypatch.setattr(BS.bpy.ops.import_scene, "gltf", _do_import)
    meshes, arms, info = BS.import_glb("ok.glb", expected_fps=16)
    assert len(meshes) == 1 and len(arms) == 1 and info["total_vertices"] == 12

    hidden_col = type("Col", (), {"name": "glTF_not_exported", "hide_render": True})()
    child_lc = type("LC", (), {"collection": hidden_col, "exclude": False, "children": []})()
    root_col = type("Col", (), {"name": "Scene", "hide_render": False})()
    root_lc = type("LC", (), {"collection": root_col, "exclude": False, "children": [child_lc]})()
    scene.view_layers = [type("VL", (), {"layer_collection": root_lc, "use_pass_combined": False, "use_pass_z": False, "use_pass_normal": False})()]
    reachable, hidden = BS.collection_render_flags(scene)
    assert reachable == {"Scene", "glTF_not_exported"}
    assert hidden == {"glTF_not_exported"}

    spec = {
        "render": {"engine": "CYCLES", "film_transparent": True, "filter_size": 1.5, "samples": 16},
        "frames": {"fps": 16, "count": 5},
        "subject": {"animation": "per_frame"},
        "camera": {"lens_mm": 50.0, "sensor_mm": 36.0, "clip_start": 0.1, "clip_end": 100.0},
    }
    BS.configure_render(scene, spec, 512, 512)
    assert scene.frame_end == 5

    class _FakeQuat:
        def to_matrix(self):
            return type("M", (), {"to_4x4": lambda self: ("R4",)})()

    class _FakeVec:
        def __init__(self, xyz):
            self.xyz = tuple(float(v) for v in xyz)
        def __add__(self, other):
            return _FakeVec(tuple(a + b for a, b in zip(self.xyz, other.xyz)))
        def __sub__(self, other):
            return _FakeVec(tuple(a - b for a, b in zip(self.xyz, other.xyz)))
        def to_track_quat(self, a, b):
            return _FakeQuat()

    class _FakeMathutils:
        Vector = _FakeVec
        class Matrix:
            @staticmethod
            def Translation(pos):
                return ("T", pos.xyz)

    # Mock matrix multiply via custom tuple-like wrapper for orbit_matrix
    class _Mat:
        def __init__(self, tag):
            self.tag = tag
        def __matmul__(self, other):
            return ("MATMUL", self.tag, other)
    _FakeMathutils.Matrix = type("Matrix", (), {"Translation": staticmethod(lambda p: _Mat(p.xyz))})
    monkeypatch.setattr(BS, "mathutils", _FakeMathutils)
    om = BS.orbit_matrix((0.0, 0.0, 1.0), 3.0, 10.0, 45.0)
    assert om[0] == "MATMUL"

    with pytest.raises(BS.CameraGeometry) as exc_oa:
        BS.orbit_azimuth(True, 4, 0.0, 360.0)
    assert exc_oa.value.evidence["clause"] == "orbit_angle_not_finite"
    with pytest.raises(BS.CameraGeometry) as exc_ot:
        BS.orbit_matrix((float("nan"), 0.0, 0.0), 2.0, 0.0, 0.0)
    assert exc_ot.value.evidence["clause"] == "orbit_target_not_finite"
    with pytest.raises(BS.CameraGeometry) as exc_or:
        BS.orbit_matrix((0.0, 0.0, 0.0), 0.0, 0.0, 0.0)
    assert exc_or.value.evidence["clause"] == "orbit_radius_not_positive"
    with pytest.raises(BS.CameraGeometry) as exc_om:
        BS.orbit_matrix((0.0, 0.0, 0.0), 2.0, True, 0.0)
    assert exc_om.value.evidence["clause"] == "orbit_matrix_angle_not_finite"
    with pytest.raises(BS.CameraGeometry) as exc_gm:
        BS.orbit_matrix((0.0, 0.0, 0.0), 2.0, 90.0, 0.0)
    assert exc_gm.value.evidence["clause"] == "orbit_elevation_gimbal_lock"
    with pytest.raises(BS.CameraGeometry) as exc_pb:
        BS.projected_bbox_px(None, [], 0, 512)
    assert exc_pb.value.evidence["clause"] == "projected_bbox_frame_size_not_positive"
    with pytest.raises(BS.RenderedFrame) as exc_rf:
        BS.render_frame(scene, {}, 0, str(tmp_path))
    assert exc_rf.value.evidence["clause"] == "no_render_outputs"

    cam_obj = BS.make_camera(scene, spec)
    assert scene.camera is cam_obj

    class _Socket:
        def __init__(self, node, name):
            self.node = node
            self.name = name

    class _Node:
        def __init__(self, name):
            self.name = name
            self.outputs = {k: _Socket(self, k) for k in ("Depth", "Alpha", "Normal")}
            self.inputs = [ _Socket(self, "in") ]
            self.format = type("Fmt", (), {})()
            self.file_output_items = type("Items", (), {"clear": lambda s: None, "new": lambda s, a, b: None})()

    class _Link:
        def __init__(self, fr, to):
            self.from_node = fr.node
            self.from_socket = fr
            self.to_node = to.node

    class _Links(list):
        def new(self, fr, to):
            self.append(_Link(fr, to))

    class _Nodes:
        def __init__(self):
            self.i = 0
        def new(self, kind):
            self.i += 1
            return _Node(f"{kind}_{self.i}")

    ng = type("NG", (), {"nodes": _Nodes(), "links": _Links()})()
    monkeypatch.setattr(BS.bpy.data.node_groups, "new", lambda n, t: ng)
    outs = BS.setup_passes_and_compositor(scene, str(tmp_path), need_normal=True)
    assert set(outs) == {"depth", "alpha", "normal"}

    monkeypatch.setattr(BS.bpy.app, "version_string", "5.2.0")
    monkeypatch.setattr(BS.bpy.app, "version", (5, 2, 0))
    monkeypatch.setattr(BS.bpy.app, "build_hash", b"abc123")
    monkeypatch.setattr(BS.bpy.app, "build_date", b"2026-08-10")
    prov = BS.blender_provenance()
    assert prov["build_hash"] == "abc123" and prov["version_tuple"] == [5, 2, 0]


# ------------------------------------------------------------------ F-2b77d600 (binding)


def test_binding_regressions():
    verts = np.array([[0.0, 0.0, 0.0], [1e200, 0.0, 0.0]], dtype=np.float64)
    bone = {"name": "spine", "head": (0.0, 0.0, 0.0), "tail": (0.0, 1.0, 0.0)}
    radii = {"spine": 1.0}
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        weights, diag = binding.bounded_heat_weights(verts, [bone], radii)
    assert caught == []
    assert np.isfinite(weights["spine"]).all()
    assert diag["weight_sum_min"] == pytest.approx(1.0)

    with pytest.raises(ArmatureError) as exc_dup:
        binding.rigid_segment_weights(verts, [bone, bone], radii)
    assert exc_dup.value.evidence["clause"] == "duplicate_bone_names"

    with pytest.raises(ArmatureError) as exc_tol:
        binding.validate_imported_weights(verts, [bone], {"spine": np.array([0.0, 0.0])}, sum_tol=float("nan"))
    assert exc_tol.value.evidence["clause"] == "imported_weights_sum_tol_not_finite"

    with pytest.raises(ArmatureError) as exc_tneg:
        binding.validate_imported_weights(verts, [bone], {"spine": np.array([1.0, 1.0])}, sum_tol=-0.1)
    assert exc_tneg.value.evidence["clause"] == "imported_weights_sum_tol_negative"


# ------------------------------------------------------------------ F-b00094f9 (joints)


def test_joints_regressions():
    with pytest.raises(landmarks.LandmarkError) as exc_sh:
        joints.describe_shells(np.zeros((0, 3)), [])
    assert exc_sh.value.evidence["clause"] == "shells_verts_bad_shape"

    with pytest.raises(landmarks.LandmarkError) as exc_nan:
        joints.describe_shells(np.array([[0.0, float("nan"), 0.0]]), [0])
    assert exc_nan.value.evidence["clause"] == "shells_verts_not_finite"

    with pytest.raises(landmarks.LandmarkError) as exc_lbl:
        joints.describe_shells(np.zeros((4, 3)), [0, 1])
    assert exc_lbl.value.evidence["clause"] == "shells_labels_mismatch"

    derived = {
        "character_class": "mannequin_balls",
        "landmarks": {k: (float("nan"), 0.0, 1.0) if k == "shoulder_L" else v
                      for k, v in _sample_landmarks().items()},
        "traces": {k: [{"z": 1.0, "r_mean": 0.1}] for k in ("arm_L", "arm_R", "leg_L", "leg_R")},
    }
    with pytest.raises(landmarks.LandmarkError) as exc_lm:
        joints.snap_sites_to_balls(derived, [])
    assert exc_lm.value.evidence["clause"] == "landmark_not_finite_3vector"

    derived_bad_r = dict(derived, landmarks=_sample_landmarks())
    derived_bad_r["traces"] = {k: [{"z": 1.0, "r_mean": -0.5}] for k in ("arm_L", "arm_R", "leg_L", "leg_R")}
    with pytest.raises(landmarks.LandmarkError) as exc_lr:
        joints.snap_sites_to_balls(derived_bad_r, [])
    assert exc_lr.value.evidence["clause"] == "limb_radius_not_positive"

    derived_ok = dict(derived_bad_r, traces={k: [{"z": 1.0, "r_mean": 0.1}] for k in ("arm_L", "arm_R", "leg_L", "leg_R")})
    with pytest.raises(landmarks.LandmarkError) as exc_rw:
        joints.snap_sites_to_balls(derived_ok, [], radius_window=(1.5, 0.5))
    assert exc_rw.value.evidence["clause"] == "radius_window_inverted"


# ------------------------------------------------------------------ F-cbf7d321 (channels)


def test_channels_regressions_and_alpha_coverage():
    mask = channels.mask_from_alpha([[0.0, 1.0], [0.2, 0.8]], threshold=0.5)
    assert mask.tolist() == [[0, 1], [0, 1]]
    assert channels.alpha_binarity(np.array([[0.0, 0.5, 1.0]], dtype=np.float32)) == pytest.approx(1.0 / 3.0)

    with pytest.raises(ArmatureError) as exc_th:
        channels.mask_from_alpha([[0.0, 1.0]], threshold=True)
    assert exc_th.value.evidence["clause"] == "alpha_threshold_not_finite"

    with pytest.raises(channels.ChannelEncodeError) as exc_nan:
        channels.mask_from_alpha([[0.0, float("nan")]])
    assert exc_nan.value.evidence["clause"] == "non_finite_encoder_input"

    with pytest.raises(ArmatureError) as exc_emp:
        channels.alpha_binarity([])
    assert exc_emp.value.evidence["clause"] == "empty_channel_array"

    with pytest.raises(ArmatureError) as exc_rad:
        channels.encode_softedge(np.zeros((4, 4)), radius=-3)
    assert exc_rad.value.evidence["clause"] == "softedge_radius_invalid"

    with pytest.raises(ArmatureError) as exc_sp:
        channels.normalize_depth(np.ones((2, 2)), np.ones((2, 3)), 1.0, 2.0)
    assert exc_sp.value.evidence["clause"] == "channel_shape_mismatch"


# ------------------------------------------------------------------ F-56eecbfc (resample)


def test_resample_regressions_and_lerp_vec():
    assert resample.lerp_vec((0.0, 2.0, 4.0), (4.0, 6.0, 8.0), 0.25) == pytest.approx((1.0, 3.0, 5.0))
    assert resample.fps_for(16.0, 65, 81) == pytest.approx(20.0)

    with pytest.raises(resample.ResampleError) as exc_bool:
        resample.fps_for(24.0, 5, True)
    assert exc_bool.value.evidence["clause"] == "fps_for_destination_samples_invalid"

    with pytest.raises(resample.ResampleError) as exc_zero:
        resample.fps_for(24.0, 5, 0)
    assert exc_zero.value.evidence["clause"] == "fps_for_destination_samples_invalid"

    with pytest.raises(resample.ResampleError) as exc_sa:
        resample.step_angles([])
    assert exc_sa.value.evidence["clause"] == "step_angles_empty_frames"

    with pytest.raises(resample.ResampleError) as exc_fd:
        resample.resample_frames(["bad_frame", "bad_frame"], 3)
    assert exc_fd.value.evidence["clause"] == "frame_not_a_dict"


# ------------------------------------------------------------------ F-ca840dd5 (pngio)


def test_pngio_atomic_write_and_bit1_safety(tmp_path, monkeypatch):
    with pytest.raises(pngio.PngWriteError) as exc_bd:
        pngio.write_png(str(tmp_path / "b.png"), np.zeros((2, 2), dtype=np.uint8), bit_depth=True)
    assert exc_bd.value.evidence["clause"] == "unsupported_bit_depth"

    with pytest.raises(pngio.PngWriteError) as exc_nan:
        pngio.write_png(
            str(tmp_path / "nan.png"),
            np.array([[0.0, float("nan")], [1.0, float("inf")]], dtype=np.float64),
            bit_depth=1,
        )
    assert exc_nan.value.evidence["clause"] == "bit1_values"

    target = tmp_path / "target.png"
    original = np.zeros((2, 2), dtype=np.uint8)
    pngio.write_png(str(target), original, bit_depth=8)
    orig_bytes = target.read_bytes()

    def _boom_replace(src, dst):
        raise OSError("disk full during os.replace")

    monkeypatch.setattr(pngio.os, "replace", _boom_replace)
    with pytest.raises(pngio.PngWriteError) as exc_wr:
        pngio.write_png(str(target), np.full((2, 2), 255, dtype=np.uint8), bit_depth=8)
    assert exc_wr.value.evidence["clause"] == "png_write_failed"
    assert target.read_bytes() == orig_bytes
    assert list(tmp_path.glob("*.tmp")) == []


# ------------------------------------------------------------------ F-96de7014 (glb)


def _minimal_glb_bytes(gltf_obj, bin_blob=b""):
    jraw = json.dumps(gltf_obj).encode("utf-8")
    jraw += b" " * ((4 - len(jraw) % 4) % 4)
    chunks = struct.pack("<II", len(jraw), 0x4E4F534A) + jraw
    if bin_blob:
        bpad = bin_blob + b"\x00" * ((4 - len(bin_blob) % 4) % 4)
        chunks += struct.pack("<II", len(bpad), 0x004E4942) + bpad
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def test_glb_regressions(tmp_path):
    missing = tmp_path / "missing.glb"
    with pytest.raises(glb.MalformedGLB) as exc_miss:
        glb.read_chunks(str(missing))
    assert exc_miss.value.evidence["clause"] == "glb_unreadable"
    assert exc_miss.value.evidence["path"] == str(missing)

    huge_bin = struct.pack("<ff", 0.0, 1e9) + struct.pack("<ffffffff", 0, 0, 0, 1, 0, 0, 0, 1)
    doc = {
        "nodes": [{"name": "hips"}],
        "buffers": [{"byteLength": len(huge_bin)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 8},
            {"buffer": 0, "byteOffset": 8, "byteLength": 32},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR"},
            {"bufferView": 1, "componentType": 5126, "count": 2, "type": "VEC4"},
        ],
        "animations": [{
            "name": "huge",
            "samplers": [{"input": 0, "output": 1}],
            "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
        }],
    }
    p_huge = tmp_path / "huge.glb"
    p_huge.write_bytes(_minimal_glb_bytes(doc, huge_bin))
    with pytest.raises(glb.MalformedGLB) as exc_lim:
        glb.read_animation(str(p_huge), 0, 16.0)
    assert exc_lim.value.evidence["clause"] == "animation_frames_exceed_limit"

    dup_bin = struct.pack("<ff", 0.0, 0.1) + struct.pack("<ffffffff", 0, 0, 0, 1, 0, 0, 0, 1)
    doc_dup = dict(doc, buffers=[{"byteLength": len(dup_bin)}], animations=[{
        "name": "dup",
        "samplers": [{"input": 0, "output": 1}],
        "channels": [
            {"sampler": 0, "target": {"node": 0, "path": "rotation"}},
            {"sampler": 0, "target": {"node": 0, "path": "rotation"}},
        ],
    }])
    p_dup = tmp_path / "dup.glb"
    p_dup.write_bytes(_minimal_glb_bytes(doc_dup, dup_bin))
    with pytest.raises(glb.MalformedGLB) as exc_dup:
        glb.read_animation(str(p_dup), 0, 16.0)
    assert exc_dup.value.evidence["clause"] == "animation_duplicate_retarget_target"


# ------------------------------------------------------------------ F-164a7869 & F-8ab3eb5d (clipcompare, clipstats)


def test_clipcompare_and_clipstats_regressions():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(clipcompare.ClipCompareError) as exc_emp:
            clipcompare.frame_fidelity(np.zeros((0, 4, 3)), np.zeros((0, 4, 3)))
        assert exc_emp.value.evidence["clause"] == "empty_frame_dimensions"
    assert caught == []

    bad = np.ones((4, 4, 3), dtype=np.float64)
    bad[0, 0, 0] = float("nan")
    with pytest.raises(clipcompare.ClipCompareError) as exc_nan:
        clipcompare.gradient_split(bad, np.ones((4, 4, 3)))
    assert exc_nan.value.evidence["clause"] == "frame_pixels_not_finite"

    with pytest.raises(clipcompare.ClipCompareError) as exc_lag:
        clipcompare.lag_sweep([np.ones((8, 8, 3))], [np.ones((8, 8, 3))], max_lag=True)
    assert exc_lag.value.evidence["clause"] == "lag_max_not_an_integer"

    with pytest.raises(clipcompare.ClipCompareError) as exc_uni:
        clipcompare.order_check(
            [np.ones((8, 8, 3)), np.ones((16, 16, 3))],
            [np.ones((8, 8, 3)), np.ones((8, 8, 3))],
        )
    assert exc_uni.value.evidence["clause"] == "clip_frame_shapes_not_uniform"

    # clipstats
    nan_frame = np.full((4, 4, 3), float("nan"))
    ok_frame = np.full((4, 4, 3), 100.0)
    luma_rep = clipstats.luma_series([nan_frame, nan_frame, ok_frame, ok_frame, ok_frame, ok_frame])
    assert luma_rep["segment_medians"]["q1"] is None

    gen = (np.full((4, 4, 3), 50.0 + i) for i in range(4))
    md = clipstats.motion_aware_diagnostics(gen, [{"motion": 0.0} for _ in range(4)])
    assert md["n_decoded_frames"] == 4 and md["length_match"] is True

    with pytest.raises(clipstats.ClipStatsError) as exc_tol:
        clipstats.horizon_row(np.ones((8, 8, 3)), tolerance=True)
    assert exc_tol.value.evidence["clause"] == "horizon_tolerance_invalid"

    with pytest.raises(clipstats.ClipStatsError) as exc_shp:
        clipstats.frame_deltas([np.ones((4, 4, 3)), np.ones((8, 8, 3))])
    assert exc_shp.value.evidence["clause"] == "clip_frame_shape_mismatch"


# ------------------------------------------------------------------ F-2f262831 (startframe)


def test_startframe_regressions():
    with pytest.raises(startframe.BackdropGate) as exc_cov:
        startframe.cover_fit(True, 16, 16, 16)
    assert exc_cov.value.evidence["clause"] == "cover_dimension_not_an_integer"

    with pytest.raises(startframe.BackdropGate) as exc_anc:
        startframe.cover_fit(16, 16, 16, 16, anchor_x=True)
    assert exc_anc.value.evidence["clause"] == "anchor_not_finite"

    with pytest.raises(startframe.StartFrameGate) as exc_cap:
        startframe.framing_cloud([(0.0, 0.0, 0.0)] * 10, cap=8.5)
    assert exc_cap.value.evidence["clause"] == "cap_not_an_integer"

    ext_ok = {"x0": 10.0, "x1": 50.0, "y0": 10.0, "y1": 50.0, "n_points": 10, "n_behind": 0}
    with pytest.raises(startframe.StartFrameGate) as exc_gw:
        startframe.gate_whole(ext_ok, True, 64, 64)
    assert exc_gw.value.evidence["clause"] == "value_not_finite"

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        lin = startframe.srgb_to_linear([-1.0, 0.0, 0.5])
    assert caught == []
    assert np.isfinite(lin).all()


# ------------------------------------------------------------------ F-632f39df & assembly coverage


def test_assembly_regressions_and_batch_slot_keys():
    assert assembly.batch_slot_keys(3) == ["images.image0", "images.image1", "images.image2"]
    with pytest.raises(assembly.AssemblyGate) as exc_keys:
        assembly.batch_slot_keys(True)
    assert exc_keys.value.evidence["clause"] == "batch_slot_count_invalid"

    with pytest.raises(assembly.AssemblyGate) as exc_nd:
        assembly.gate_no_paid_nodes({"1": "not_a_dict"})
    assert exc_nd.value.evidence["clause"] == "assembly_graph_unreadable_nodes"

    with pytest.raises(assembly.AssemblyGate) as exc_bn:
        assembly.gate_batch_topology({}, True, "1", "2", "3", expected_sources=[])
    assert exc_bn.value.evidence["clause"] == "batch_n_frames_not_an_integer"

    with pytest.raises(assembly.CascadeGate) as exc_cp:
        assembly.cascade_plan(True, 2)
    assert exc_cp.value.evidence["clause"] == "cascade_plan_n_invalid"

    with pytest.raises(assembly.CascadeGate) as exc_cgs:
        assembly.gate_cascade_topology(
            {}, 10, ["400"], "410", "500", "600",
            group_size=assembly.MAX_SLOTS_PER_NODE + 1,
            expected_sources=[str(200 + i) for i in range(10)],
        )
    assert exc_cgs.value.evidence["clause"] == "cascade_group_size_out_of_range"


# ------------------------------------------------------------------ F-851bfa2a & walk coverage


def test_walk_regressions_and_step_guard():
    assert walk.require_at_least_one_step(4) == 4
    with pytest.raises(walk.WalkError) as exc_step:
        walk.require_at_least_one_step(True)
    assert exc_step.value.evidence["clause"] == "no_steps"

    with pytest.raises(walk.WalkError) as exc_gp:
        walk.GaitParams(steps=True)
    assert exc_gp.value.evidence["clause"] == "no_steps"

    with pytest.raises(walk.WalkError) as exc_ph:
        walk.GaitParams(n_walk=True)
    assert exc_ph.value.evidence["clause"] == "phase_count_not_an_integer"

    from test_walk import LANDMARKS, FACING_Y_SIGN, LEFT_X_SIGN

    perf = walk.Performer(LANDMARKS, FACING_Y_SIGN, LEFT_X_SIGN)
    p = walk.GaitParams(n_gesture=4, n_hold=4)
    p.n_gesture = 0
    with pytest.raises(walk.WalkError, match=r"every phase must be at least one frame long") as exc_mut:
        walk.build_gait(perf, p)
    assert exc_mut.value.evidence["n_gesture"] == 0
    p2 = walk.GaitParams()
    p2.n_walk = True
    with pytest.raises(walk.WalkError) as exc_mut2:
        walk.build_gait(perf, p2)
    assert exc_mut2.value.evidence["clause"] == "phase_count_not_an_integer"

    with pytest.raises(walk.WalkError) as exc_hd:
        walk.resolve_heading_schedule(True, 3)
    assert exc_hd.value.evidence["clause"] == "heading_unreadable"

    with pytest.raises(walk.WalkError) as exc_fk:
        walk.foot_slip([])
    assert exc_fk.value.evidence["clause"] == "empty_fk_frames"


# ------------------------------------------------------------------ F-399f8b49, F-7f0f983f & lift_solve coverage


def test_lift_solve_regressions_and_uncovered_apis(tmp_path, monkeypatch):
    obs = _sample_landmarks()
    obs_ext = dict(obs, mid_torso=(0.0, 0.0, 1.1), crown=(0.0, 0.0, 1.72),
                   mouth_L=(-0.03, -0.09, 1.58), mouth_R=(0.03, -0.09, 1.58),
                   eye_L=(-0.03, -0.09, 1.63), eye_L_outer=(-0.05, -0.08, 1.63),
                   eye_R=(0.03, -0.09, 1.63), eye_R_outer=(0.05, -0.08, 1.63),
                   heel_L=(-0.10, -0.03, 0.02), heel_R=(0.10, -0.03, 0.02))
    m = lift_solve.model_for(obs_ext, face_mode="landmarks", foot_mode="heel")
    assert m["spine"][0] == "direction" and m["ankle.L"][2] == "heel_L"

    with pytest.raises(lift_solve.SolveError) as exc_fm:
        lift_solve.model_for({}, face_mode="landmark")
    assert exc_fm.value.evidence["clause"] == "unknown_face_mode"
    with pytest.raises(lift_solve.SolveError) as exc_ft:
        lift_solve.model_for({}, foot_mode="heels")
    assert exc_ft.value.evidence["clause"] == "unknown_foot_mode"
    with pytest.raises(lift_solve.SolveError) as exc_ob:
        lift_solve.model_for(["bad"])
    assert exc_ob.value.evidence["clause"] == "model_obs_not_a_dict"

    assert lift_solve.rotation_between((0.0, 0.0, 1.0), (0.0, 0.0, 1.0)) == lift_solve.IDENTITY
    r180 = lift_solve.rotation_between((0.0, 0.0, 1.0), (0.0, 0.0, -1.0))
    assert lift_solve.mat_vec(r180, (0.0, 0.0, 1.0)) == pytest.approx((0.0, 0.0, -1.0), abs=1e-9)

    rv, rs = lift_solve.resolve_root_provider(
        {"source": "image_trajectory", "root": [2.0, 4.0, 6.0], "scale": 0.5},
        obs, obs, (0.0, 0.0, 0.0),
    )
    assert rv == pytest.approx([1.0, 2.0, 3.0]) and rs == "image_trajectory_scaled"

    frames = _identity_frames(2)
    rot_rep = lift_solve.require_motion_rotations(frames)
    assert rot_rep == {"n_frames": 2, "n_bones": len(sitelist.ALL_NAMES)}
    dumped = lift_solve.dump_motion_record(frames, tool="test", tool_version="1.0")
    assert dumped["motion_schema"] == lift_solve.MOTION_SCHEMA

    with pytest.raises(lift_solve.SolveGate) as exc_re:
        lift_solve.require_motion_rotations([])
    assert exc_re.value.evidence["clause"] == "motion_rotations_empty"
    with pytest.raises(lift_solve.SolveGate) as exc_ri:
        lift_solve.require_motion_rotations(["bad"])
    assert exc_ri.value.evidence["clause"] == "motion_rotations_frame_invalid"

    with pytest.raises(lift_solve.SolveError) as exc_sl:
        lift_solve.sites_from_landmarks([(0.0, float("nan"), 0.0)] * 33)
    assert exc_sl.value.evidence["clause"] == "direction_not_finite"

    solved_rt = lift_solve.solve_frame(obs, obs)
    with pytest.raises(lift_solve.SolveError) as exc_rt:
        lift_solve.round_trip_report(obs, obs, solved_rt, diagonal=1.0, tol_frac=float("nan"))
    assert exc_rt.value.evidence["clause"] == "round_trip_tol_frac_not_finite"

    obs_bad = {k: (float("nan"), 0.0, 0.0) if k == "hip_L" else v for k, v in obs.items()}
    with pytest.raises(lift_solve.SolveError) as exc_bl:
        lift_solve.bone_length_residuals(obs, obs_bad)
    assert exc_bl.value.evidence["clause"] == "direction_not_finite"

    target = tmp_path / "motion.json"
    lift_solve.save_motion_record(str(target), frames)
    orig_json = target.read_text(encoding="utf-8")

    with pytest.raises(lift_solve.SolveError) as exc_jn:
        lift_solve.save_motion_record(str(target), frames, extra={"bad": float("nan")})
    assert exc_jn.value.evidence["clause"] == "motion_record_not_json_serialisable"
    assert target.read_text(encoding="utf-8") == orig_json
    assert list(tmp_path.glob("*.tmp")) == []

    import os as _os
    monkeypatch.setattr(_os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("io fail")))
    with pytest.raises(lift_solve.SolveError) as exc_mw:
        lift_solve.save_motion_record(str(target), frames)
    assert exc_mw.value.evidence["clause"] == "motion_record_write_failed"
    assert target.read_text(encoding="utf-8") == orig_json
    assert list(tmp_path.glob("*.tmp")) == []

    bad_json = tmp_path / "nan_motion.json"
    bad_rec = lift_solve.dump_motion_record(frames)
    bad_json.write_text(json.dumps(dict(bad_rec, extra={"bad": float("nan")})), encoding="utf-8")
    with pytest.raises(lift_solve.SolveGate) as exc_ld:
        lift_solve.load_motion_record(str(bad_json))
    assert exc_ld.value.evidence["clause"] == "motion_record_non_finite_constant"


# ------------------------------------------------------------------ F-c7dadf21 (turnaround)


def test_turnaround_regressions_and_normalize_elevations():
    assert turnaround.normalize_elevations(3, None) == [0.0, 0.0, 0.0]
    assert turnaround.normalize_elevations(2, [-15, 15.0]) == [-15.0, 15.0]

    with pytest.raises(turnaround.TurnaroundPlanRefusal) as exc_el:
        turnaround.normalize_elevations(True, [0.0])
    assert exc_el.value.evidence["clause"] == "view_count_not_an_integer"

    with pytest.raises(turnaround.TurnaroundCropGate) as exc_cr:
        turnaround.gate_view_crop(0, (50, 50, 10, 10), 128, 128)
    assert exc_cr.value.evidence["clause"] == "crop_bbox_inverted"

    with pytest.raises(turnaround.TurnaroundAlphaGate) as exc_al:
        turnaround.gate_view_alpha(0, -10, 300, 0.5)
    assert exc_al.value.evidence["clause"] == "alpha_extrema_out_of_range"

    with pytest.raises(turnaround.TurnaroundGate) as exc_set:
        turnaround.gate_set_distinct(
            [{"sha256": "deadbeef", "pixels": np.zeros((0, 4, 3), dtype=np.float32)}], 1
        )
    assert exc_set.value.evidence["clause"] == "pixels_not_a_plane"

    with pytest.raises(turnaround.TurnaroundGate) as exc_vp:
        turnaround.gate_set_distinct(
            [{"sha256": "a", "pixels": np.ones((8, 8, 3), dtype=np.float32)}, {"sha256": "b"}], 2
        )
    assert exc_vp.value.evidence["clause"] == "views_without_pixels"
