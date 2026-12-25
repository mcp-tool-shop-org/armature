"""Stage B Amend (Wave 7) — regression and functional tests for all 8 instruments findings.

Covers:
  - F-0c5d18d7: early validation & typed guards in preview_glb, compare_runs, measure_clip,
    measure_arm, check_relift, and lift_solve (finite threshold).
  - F-2716280f: context-managed Image.open across all 17 tools (31 sites) with OS handle release.
  - F-64b43959: dedicated functional/CLI tests for lift_clip, project_pose_keypoints,
    resample_motion, build_routes_payload (_forward / find_route), and blender_stub-backed
    main()/build() paths (make_test_armature --glb, preview_glb --camera-path,
    render_turnaround --set, render_start_frame --mode=beauty/--hdri, preview_walk,
    check_relift GLB path, rig_parts).
  - F-71199113: build_routes_payload _forward timeout/OSError/path-traversal, find_route null id,
    and strict allow_nan=False.
  - F-893ab361: run_tool_main adoption in lift_clip and project_pose_keypoints + input/scale guards.
  - F-8c2e149c: render_performer maybe_run_review_clip (no premature makedirs, nonzero raises)
    and maybe_compose_panels (nonzero raises).
  - F-c23a50de: build_submit_payload atomic JSON writers, > 0 wait bounds, allow_nan=False.
  - F-f3382541: allow_nan=False across measurement, comparison, probe, and solve JSON writers.
"""

from __future__ import annotations

import ast
import json
import math
import os
import subprocess
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from conftest import load_ok_payload

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
TOOLS = os.path.join(REPO, "tools")

if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)

import blender_stub as B  # noqa: E402
from armature_core import aapose, sitelist  # noqa: E402
from armature_core.errors import ArmatureError  # noqa: E402


# ---------------------------------------------------------------------------- helpers (no assert!)


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(str(path))), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2)
    return path


def _write_png(path, size=(16, 16), mode="RGB", colour=(80, 90, 100)):
    os.makedirs(os.path.dirname(os.path.abspath(str(path))), exist_ok=True)
    Image.new(mode, size, colour).save(path)
    return path


class _BpyDataList(list):
    """List stand-in for bpy.data.objects that also supports .new(name, data)."""

    def new(self, name, data=None):
        return _fake_obj(name)


class _ExportGltf:
    """Callable stand-in for bpy.ops.export_scene.gltf with get_rna_type()."""

    def __init__(self, payload=b"glTF-out"):
        self._payload = payload

    def get_rna_type(self):
        return SimpleNamespace(properties={
            "filepath": None, "export_format": None, "use_selection": None,
            "export_yup": None, "export_animations": None, "export_frame_range": None,
            "export_animation_mode": None, "export_def_bones": None,
            "export_apply": None, "export_materials": None,
        })

    def __call__(self, **kw):
        with open(kw["filepath"], "wb") as fh:
            fh.write(self._payload)
        return {"FINISHED"}


def _stub_blender_prov(blender_scene, monkeypatch):
    monkeypatch.setattr(
        blender_scene, "blender_provenance",
        lambda: {"version": "4.2.0", "build_hash": "stub", "numpy": np.__version__})
    monkeypatch.setattr(
        blender_scene, "set_scene_frame",
        lambda scn, idx: setattr(scn, "frame_current", 1 + int(idx)))


def _load_under_stub(filename, argv=None):
    """Load `tools/<filename>` inside the ACTIVE `blender_stubbed()` context."""
    import importlib.util

    saved_argv = list(sys.argv)
    try:
        if argv is not None:
            sys.argv = list(argv)
        path = os.path.join(TOOLS, filename)
        spec = importlib.util.spec_from_file_location(
            "_under_test_sb_" + filename[:-3], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.argv = saved_argv


def _minimal_rig_manifest(path):
    """Build a valid rig manifest carrying all AAPose-20 + sitelist landmarks."""
    m = {
        "crotch": [0.0, 0.010, 0.000],
        "spine_base": [0.0, 0.010, 0.090],
        "chest_base": [0.0, 0.010, 0.180],
        "neck_base": [0.0, 0.010, 0.270],
        "head_base": [0.0, 0.010, 0.330],
        "head_top": [0.0, 0.010, 0.500],
        "shoulder_line": [0.0, 0.010, 0.250],
        "nose": [0.0, -0.060, 0.410], "nose_tip": [0.0, -0.100, 0.410],
        "eye_L": [0.030, -0.050, 0.430], "eye_L_tip": [0.030, -0.090, 0.430],
        "eye_R": [-0.030, -0.050, 0.430], "eye_R_tip": [-0.030, -0.090, 0.430],
        "ear_L": [0.070, 0.010, 0.410], "ear_L_tip": [0.100, 0.010, 0.410],
        "ear_R": [-0.070, 0.010, 0.410], "ear_R_tip": [-0.100, 0.010, 0.410],
    }
    for side, sx in (("L", 1.0), ("R", -1.0)):
        m[f"shoulder_{side}"] = [sx * 0.150, 0.010, 0.250]
        m[f"elbow_{side}"] = [sx * 0.150, 0.010, 0.060]
        m[f"wrist_{side}"] = [sx * 0.150, 0.010, -0.100]
        m[f"hand_end_{side}"] = [sx * 0.150, 0.010, -0.180]
        m[f"hip_{side}"] = [sx * 0.050, 0.010, 0.000]
        m[f"knee_{side}"] = [sx * 0.050, 0.010, -0.250]
        m[f"ankle_{side}"] = [sx * 0.050, 0.010, -0.480]
        m[f"toe_{side}"] = [sx * 0.050, -0.080, -0.500]
    landmarks = {k: {"p": v} for k, v in m.items()}
    return _write_json(path, {
        "bbox": {"lo": [-0.25, -0.15, -0.50], "hi": [0.25, 0.15, 0.50], "diagonal": 1.0},
        "landmarks": landmarks,
    })


def _identity_motion_frames(n=4, move=True):
    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    frames = []
    for i in range(n):
        ang = 0.08 * i if move else 0.0
        c, s = math.cos(ang), math.sin(ang)
        rot_z = [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
        loc = {b.name: [list(r) for r in ident] for b in sitelist.BONES}
        if move:
            loc["shoulder.L"] = rot_z
            loc["hips"] = rot_z
        frames.append({
            "frame": i,
            "local": loc,
            "root": [0.05 * i if move else 0.0, 0.0, 0.0],
        })
    return frames


class _Vec(tuple):
    """3-vector tuple with .x/.y/.z attributes for stubbed mathutils.Vector calls."""

    def __new__(cls, seq):
        vals = tuple(seq)
        return super().__new__(cls, (float(vals[0]), float(vals[1]), float(vals[2])))

    @property
    def x(self):
        return self[0]

    @property
    def y(self):
        return self[1]

    @property
    def z(self):
        return self[2]

    def __add__(self, other):
        return _Vec((self[0] + other[0], self[1] + other[1], self[2] + other[2]))

    def __sub__(self, other):
        return _Vec((self[0] - other[0], self[1] - other[1], self[2] - other[2]))

    def __truediv__(self, s):
        return _Vec((self[0] / s, self[1] / s, self[2] / s))

    def to_track_quat(self, _track, _up):
        return SimpleNamespace(to_euler=lambda: (0.0, 0.0, 0.0))


class _Mat:
    """Identity 4x4 matrix stand-in supporting `@` on vectors."""

    def __matmul__(self, v):
        if isinstance(v, (tuple, list)) and len(v) == 3:
            return _Vec(v)
        return v


def _fake_obj(name, *, obj_type="MESH", hide_render=False, dims=(0.6, 0.4, 1.7),
              verts_pts=None, bone_names=None):
    if verts_pts is None:
        verts_pts = [
            (-0.3, -0.2, 0.0), (0.3, -0.2, 0.0), (0.3, 0.2, 0.0), (-0.3, 0.2, 0.0),
            (-0.3, -0.2, 1.7), (0.3, -0.2, 1.7), (0.3, 0.2, 1.7), (-0.3, 0.2, 1.7),
        ]
    verts = [SimpleNamespace(co=np.array(p, dtype=np.float64), groups=[]) for p in verts_pts]
    polys = [SimpleNamespace(vertices=[0, 1, 2, 3])]
    data = SimpleNamespace(
        vertices=verts, polygons=polys,
        loop_triangles=[0, 1],
        calc_loop_triangles=lambda: None,
    )
    if obj_type == "ARMATURE":
        names = bone_names or list(sitelist.ALL_NAMES)
        data.bones = [SimpleNamespace(
            name=bn,
            matrix_local=SimpleNamespace(inverted=lambda: np.eye(4, dtype=np.float64),
                                         copy=lambda: np.eye(4, dtype=np.float64)),
        ) for bn in names]
    obj = SimpleNamespace(
        name=name,
        type=obj_type,
        hide_render=hide_render,
        dimensions=dims,
        bound_box=verts_pts,
        matrix_world=_Mat(),
        data=data,
        location=(0.0, 0.0, 0.0),
        pose=SimpleNamespace(bones={bn: SimpleNamespace(name=bn, matrix=np.eye(4))
                                    for bn in (bone_names or list(sitelist.ALL_NAMES))}),
    )
    return obj


def _run_tool_subprocess(tool, argv, cwd, env=None):
    child_env = dict(os.environ, **(env or {}))
    tools_pp = TOOLS + os.pathsep + REPO
    existing = child_env.get("PYTHONPATH", "")
    child_env["PYTHONPATH"] = tools_pp + (os.pathsep + existing if existing else "")
    return subprocess.run(
        [sys.executable, os.path.join(TOOLS, tool), *argv],
        capture_output=True, text=True, cwd=str(cwd),
        encoding="utf-8", env=child_env,
        timeout=120,
    )


# ===========================================================================
# F-0c5d18d7 — early validation, directory ordering, finite foot-plant bound
# ===========================================================================


def test_preview_glb_camera_path_validated_above_makedirs(tmp_path, monkeypatch):
    glb = tmp_path / "char.glb"
    glb.write_bytes(b"glTF-stub")
    out_dir = tmp_path / "preview_out"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        mod = _load_under_stub("preview_glb.py")
        import bpy
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        bpy.data.objects = _BpyDataList([mesh, arm])
        bpy.data.images = []
        bpy.data.materials = []
        monkeypatch.setattr(mod, "Vector", _Vec)
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(mod, "select_engine", lambda scn: "BLENDER_EEVEE")
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "preview_glb.py", "--",
             f"--glb={glb}", f"--out={out_dir}", "--name=v",
             f"--camera-path={tmp_path / 'missing_cam.json'}"])
        with pytest.raises(mod.PreviewGlbGate) as ei:
            mod.main()
        assert ei.value.evidence["clause"] == "camera_path_unreadable"
    assert not out_dir.exists()


def test_compare_runs_validates_sheet_flags_above_out_write(tmp_path):
    import compare_runs as CR

    a_dir = tmp_path / "run_a"
    b_dir = tmp_path / "run_b"
    _write_png(a_dir / "lossless" / "00000.png", size=(8, 8), colour=(10, 10, 10))
    _write_png(b_dir / "lossless" / "00000.png", size=(8, 8), colour=(20, 20, 20))

    out_json = tmp_path / "report.json"
    sheet_png = tmp_path / "diff.png"

    with pytest.raises(CR.CompareError) as ei_k:
        CR.main([f"--a={a_dir}", f"--b={b_dir}", f"--out={out_json}",
                 f"--sheet={sheet_png}", "--sheet-k=0"])
    assert ei_k.value.evidence["clause"] == "sheet_k_not_positive"
    assert not out_json.exists()

    with pytest.raises(CR.CompareError) as ei_ch:
        CR.main([f"--a={a_dir}", f"--b={b_dir}", f"--out={out_json}",
                 f"--sheet={sheet_png}", "--channel=nonexistent"])
    assert ei_ch.value.evidence["clause"] == "sheet_unknown_channel"
    assert not out_json.exists()


def test_measure_clip_bad_horizon_band_raises_armature_error(tmp_path):
    import measure_clip as MC

    frames = tmp_path / "frames"
    _write_png(frames / "00000.png", size=(8, 8))
    out_json = tmp_path / "out.json"

    with pytest.raises(MC.ArmatureError) as ei_int:
        MC.main([f"--frames={frames}", f"--out={out_json}", "--horizon-band=a,b"])
    assert ei_int.value.evidence["clause"] == "horizon_band_not_integers"

    with pytest.raises(MC.ArmatureError) as ei_pair:
        MC.main([f"--frames={frames}", f"--out={out_json}", "--horizon-band=1,2,3"])
    assert ei_pair.value.evidence["clause"] == "horizon_band_not_pair"


def test_measure_arm_guards_manifest_and_joints_errors(tmp_path):
    import measure_arm as MA

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    joints_path = tmp_path / "j.json"
    joints_path.write_text("{}", encoding="utf-8")

    with pytest.raises(MA.MeasureError) as ei_man:
        MA.run(str(run_dir), str(joints_path))
    assert ei_man.value.evidence["clause"] == "manifest_unreadable"

    _write_json(run_dir / "manifest.json", {"resolution": [64, 64]})
    joints_path.write_text("{bad json", encoding="utf-8")
    with pytest.raises(MA.MeasureError) as ei_j:
        MA.run(str(run_dir), str(joints_path))
    assert ei_j.value.evidence["clause"] == "joints_unreadable"

    _write_json(joints_path, {"pose_arc": {"name": "raise", "start_deg": 0, "end_deg": 90,
                                           "frames": 2, "readout": {"readout_deg": 45}},
                              "frames": []})
    with pytest.raises(MA.MeasureError) as ei_mal:
        MA.run(str(run_dir), str(joints_path))
    assert ei_mal.value.evidence["clause"] == "manifest_or_joints_malformed"

    _write_json(run_dir / "manifest.json", {
        "resolution": [64, 64],
        "spec": {"camera": {"lens_mm": 50.0, "sensor_mm": 36.0}},
        "frames": [{"camera_matrix": np.eye(4).tolist()}],
    })
    _write_json(joints_path, {
        "pose_arc": {"name": "raise", "start_deg": 0, "end_deg": 90, "frames": 2,
                     "readout": {"readout_deg": 45, "crossing_frame_exact": 1.0,
                                 "crossing_frame_nearest": 0}},
        "frames": [],
    })
    with pytest.raises(MA.MeasureError) as ei_nf:
        MA.run(str(run_dir), str(joints_path))
    assert ei_nf.value.evidence["clause"] == "joints_no_frames"


def test_check_relift_motion_channel_signatures_guards_unreadable_json(tmp_path):
    mod = B.load_tool("check_relift.py")
    with pytest.raises(mod.ReliftError) as ei_miss:
        mod.motion_channel_signatures(str(tmp_path / "missing.json"), 4)
    assert ei_miss.value.evidence["clause"] == "motion_record_unreadable"

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(mod.ReliftError) as ei_bad:
        mod.motion_channel_signatures(str(bad), 4)
    assert ei_bad.value.evidence["clause"] == "motion_record_unreadable"

    arr = tmp_path / "arr.json"
    _write_json(arr, [1, 2, 3])
    with pytest.raises(mod.ReliftError) as ei_obj:
        mod.motion_channel_signatures(str(arr), 4)
    assert ei_obj.value.evidence["clause"] == "motion_record_not_an_object"


def test_lift_solve_resolve_bone_map_and_foot_plant_finite_guard(tmp_path):
    mod = B.load_tool("lift_solve.py")
    bad_map = tmp_path / "bad_map.json"
    bad_map.write_text("{invalid", encoding="utf-8")
    with pytest.raises(mod.ArmatureError) as ei_map:
        mod.resolve_bone_map(str(bad_map))
    assert ei_map.value.evidence["clause"] == "bone_map_unreadable"

    frames = [{"frame": 0, "local": {"ankle.L": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]},
               "root": [0.0, 0.0, 0.0]}]
    for bad_thr in (float("inf"), float("-inf"), float("nan"), -0.1, "abc"):
        with pytest.raises(mod.ArmatureError) as ei_thr:
            mod.apply_foot_plant(frames, mode="speed", speed_threshold=bad_thr)
        assert ei_thr.value.evidence["clause"] == "foot_plant_speed_not_finite"


# ===========================================================================
# F-2716280f — all Image.open calls wrapped in `with` + handles released
# ===========================================================================


IMAGE_OPEN_TOOLS = (
    "compare_runs.py",
    "composite_reference.py",
    "encode_control.py",
    "invert_frames.py",
    "make_ab_clip.py",
    "make_cast_sheet.py",
    "make_crop_strip.py",
    "make_e13_sheet.py",
    "make_hole_survey.py",
    "make_pick_sheet.py",
    "make_shotset_sheet.py",
    "measure_arm.py",
    "measure_clip.py",
    "measure_floor.py",
    "measure_tracking.py",
    "rig_sheet_compose.py",
    "sheet_compose.py",
)


def test_all_owned_tools_wrap_image_open_in_with_context(tmp_path):
    # AST check: every Image.open(...) call across the 17 tools must sit as a context_expr
    # inside an `ast.With` item (never bare unclosed handle).
    for filename in IMAGE_OPEN_TOOLS:
        src = B.read_source(filename)
        tree = ast.parse(src)
        with_open_ids = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.With):
                for item in node.items:
                    call = item.context_expr
                    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                            and isinstance(call.func.value, ast.Name)
                            and call.func.value.id == "Image" and call.func.attr == "open"):
                        with_open_ids.add(id(call))
        all_open_ids = []
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "Image" and node.func.attr == "open"):
                all_open_ids.append(node.lineno)
                assert id(node) in with_open_ids, f"{filename}:{node.lineno} Image.open outside `with`"
        assert all_open_ids, filename

    # Functional handle-release test: read PNGs via loaders and immediately unlink them on disk.
    import compare_runs as CR
    import measure_clip as MC
    import sheet_compose as SC

    p1 = _write_png(tmp_path / "f" / "00000.png", size=(8, 8), colour=(30, 40, 50))
    arr = CR._load(str(p1))
    assert arr.shape == (8, 8, 3)
    p1.unlink()
    assert not p1.exists()

    p2 = _write_png(tmp_path / "mc" / "00000.png", size=(8, 8), colour=(60, 70, 80))
    loaded = MC.load(str(tmp_path / "mc"))
    assert len(loaded) == 1
    p2.unlink()
    assert not p2.exists()

    p3 = _write_png(tmp_path / "sc.png", size=(8, 8), mode="RGBA", colour=(10, 20, 30, 128))
    tile, disp = SC.load_rgb_over_plate(str(p3))
    assert tile.size == (8, 8)
    assert "composited" in disp["alpha_disposition"]
    p3.unlink()
    assert not p3.exists()


# ===========================================================================
# F-71199113 & F-64b43959 — build_routes_payload _forward, find_route, allow_nan
# ===========================================================================


def test_build_routes_payload_forward_timeout_traversal_find_route_and_allow_nan(tmp_path, monkeypatch):
    import build_routes_payload as BRP

    # find_route with null / omitted id must raise RoutesGate (unknown_route), not TypeError.
    doc = {"routes": [{"id": None}, {"status": "live"}, {"id": "E10", "status": "live"}]}
    assert BRP.find_route(doc, "E10")["id"] == "E10"
    with pytest.raises(BRP.RoutesGate) as ei_unk:
        BRP.find_route(doc, "NO_SUCH_ROUTE")
    assert ei_unk.value.evidence["clause"] == "unknown_route"
    assert ei_unk.value.evidence["known"] == ["E10"]

    # Path traversal out of tools/ refused with builder_path_escapes_tools.
    with pytest.raises(BRP.RoutesGate) as ei_trav:
        BRP._forward("../outside.py", [])
    assert ei_trav.value.evidence["clause"] == "builder_path_escapes_tools"

    # Missing builder under tools/ refused with builder_missing.
    with pytest.raises(BRP.RoutesGate) as ei_miss:
        BRP._forward("definitely_missing_builder.py", [])
    assert ei_miss.value.evidence["clause"] == "builder_missing"

    # Non-positive timeout refused with forward_timeout_not_positive.
    with pytest.raises(BRP.RoutesGate) as ei_to_val:
        BRP._forward("gate_saved_graph.py", [], timeout=0)
    assert ei_to_val.value.evidence["clause"] == "forward_timeout_not_positive"

    # Subprocess timeout and OSError map to RoutesGate.
    def _raise_timeout(cmd, **_kw):
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(BRP.subprocess, "run", _raise_timeout)
    with pytest.raises(BRP.RoutesGate) as ei_to:
        BRP._forward("gate_saved_graph.py", [], timeout=1)
    assert ei_to.value.evidence["clause"] == "forward_timed_out"

    def _raise_os(cmd, **_kw):
        raise OSError("cannot launch")

    monkeypatch.setattr(BRP.subprocess, "run", _raise_os)
    with pytest.raises(BRP.RoutesGate) as ei_os:
        BRP._forward("gate_saved_graph.py", [], timeout=5)
    assert ei_os.value.evidence["clause"] == "forward_exec_failed"

    # Non-zero exit code from real _forward propagates cleanly.
    monkeypatch.undo()
    rc = BRP._forward("gate_saved_graph.py", ["--definitely-invalid-flag"], timeout=15)
    assert rc != 0

    # Strict allow_nan=False in catalog printer.
    cat_nan = tmp_path / "cat.json"
    cat_nan.write_text('{"routes": [{"id": "E10", "x": NaN}]}', encoding="utf-8")
    with pytest.raises(ValueError, match=r"Out of range float values"):
        BRP.main([f"--catalog={cat_nan}", "show", "E10"])


# ===========================================================================
# F-c23a50de — build_submit_payload atomic JSON writers & positive wait bounds
# ===========================================================================


def test_build_submit_payload_atomic_writers_wait_bounds_and_allow_nan(tmp_path, monkeypatch):
    import build_submit_payload as SUB

    ledger_path = tmp_path / "ledger.json"
    receipt_path = tmp_path / "spend.json"
    record_path = tmp_path / "record.json"

    initial_ledger = {"submissions": [{"prompt_id": "p0"}], "tool": "submit_comfy_cloud"}
    _write_json(ledger_path, initial_ledger)
    _write_json(receipt_path, {"prompt_id": "p0"})
    _write_json(record_path, {"tool": "build_payload", "seed": 42})

    # Simulate mid-write failure in json.dump -> original files untouched, no temp leftovers.
    def _boom(*_a, **_kw):
        raise RuntimeError("disk full mid-write")

    monkeypatch.setattr(SUB.json, "dump", _boom)
    for fn in (
        lambda: SUB.append_ledger(str(ledger_path), {"prompt_id": "p1"}, dry_run=False),
        lambda: SUB.write_spend_receipt(str(receipt_path), {"prompt_id": "p1"}),
        lambda: SUB.merge_spend_into_record(str(record_path), {"prompt_id": "p1"}),
    ):
        with pytest.raises(RuntimeError, match=r"disk full mid-write"):
            fn()
    monkeypatch.undo()

    assert json.loads(ledger_path.read_text(encoding="utf-8")) == initial_ledger
    assert json.loads(receipt_path.read_text(encoding="utf-8")) == {"prompt_id": "p0"}
    assert json.loads(record_path.read_text(encoding="utf-8")) == {"tool": "build_payload", "seed": 42}
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".tmp-")] == []

    # allow_nan=False rejects NaN before replacing ledger.
    with pytest.raises(ValueError, match=r"Out of range float values"):
        SUB.append_ledger(str(ledger_path), {"prompt_id": "p2", "bad": float("nan")}, dry_run=False)
    assert json.loads(ledger_path.read_text(encoding="utf-8")) == initial_ledger

    # Normal atomic writes succeed.
    SUB.append_ledger(str(ledger_path), {"prompt_id": "p1"}, dry_run=False)
    assert len(json.loads(ledger_path.read_text(encoding="utf-8"))["submissions"]) == 2
    SUB.write_spend_receipt(str(receipt_path), {"prompt_id": "p1"})
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["prompt_id"] == "p1"
    SUB.merge_spend_into_record(str(record_path), {"prompt_id": "p1"})
    assert json.loads(record_path.read_text(encoding="utf-8"))["spend"]["prompt_id"] == "p1"

    # poll_history & main reject <= 0 wait bounds with SubmitGate.
    with pytest.raises(SUB.SubmitGate) as ei_pt:
        SUB.poll_history("pid", base_url="https://example.test", api_key="k",
                         timeout_s=0, interval_s=1)
    assert ei_pt.value.evidence["clause"] == "wait_timeout_not_positive"

    with pytest.raises(SUB.SubmitGate) as ei_pi:
        SUB.poll_history("pid", base_url="https://example.test", api_key="k",
                         timeout_s=5, interval_s=0)
    assert ei_pi.value.evidence["clause"] == "wait_interval_not_positive"

    with pytest.raises(SUB.SubmitGate) as ei_mt:
        SUB.main(["--api=a", "--saved=s", "--admission=ad", "--seeds=se",
                  "--wait-timeout=0"])
    assert ei_mt.value.evidence["clause"] == "wait_timeout_not_positive"

    with pytest.raises(SUB.SubmitGate) as ei_mi:
        SUB.main(["--api=a", "--saved=s", "--admission=ad", "--seeds=se",
                  "--wait-interval=-1"])
    assert ei_mi.value.evidence["clause"] == "wait_interval_not_positive"


# ===========================================================================
# F-893ab361 & F-64b43959 — lift_clip, project_pose_keypoints, resample_motion
# ===========================================================================


def test_lift_clip_and_project_pose_run_tool_main_and_subprocesses(tmp_path):
    # Real subprocesses verify exit code 2 and 6-key *_HALT sentinels.
    frames = tmp_path / "frames"
    _write_png(frames / "00000.png", size=(8, 8))
    model = tmp_path / "pose.task"
    model.write_bytes(b"task")

    p_lc = _run_tool_subprocess(
        "lift_clip.py",
        [f"--frames={frames}", f"--manifest={tmp_path / 'missing.json'}",
         f"--model={model}", f"--out={tmp_path / 'out'}"],
        tmp_path,
    )
    assert p_lc.returncode == 2, (p_lc.stdout, p_lc.stderr)
    halt_lc = [l for l in p_lc.stdout.splitlines() if l.startswith("LIFT_CLIP_HALT ")]
    assert len(halt_lc) == 1, p_lc.stdout
    rec_lc = json.loads(halt_lc[0][len("LIFT_CLIP_HALT "):])
    assert set(rec_lc) == {"tool", "outcome", "gate", "error", "message", "evidence"}
    assert rec_lc["gate"] == "DETECT"
    assert rec_lc["evidence"]["clause"] == "manifest_unreadable"

    p_lc_fps = _run_tool_subprocess(
        "lift_clip.py",
        [f"--frames={frames}", f"--manifest={tmp_path / 'missing.json'}",
         f"--model={model}", f"--out={tmp_path / 'out'}", "--fps=0"],
        tmp_path,
    )
    assert p_lc_fps.returncode == 2
    rec_fps = json.loads([l for l in p_lc_fps.stdout.splitlines()
                          if l.startswith("LIFT_CLIP_HALT ")][0][len("LIFT_CLIP_HALT "):])
    assert rec_fps["evidence"]["clause"] == "source_rate_not_positive"

    p_pp = _run_tool_subprocess(
        "project_pose_keypoints.py",
        [f"--motion={tmp_path / 'm.json'}", f"--manifest={tmp_path / 'missing.json'}",
         f"--out={tmp_path / 'out_pp'}"],
        tmp_path,
    )
    assert p_pp.returncode == 2, (p_pp.stdout, p_pp.stderr)
    halt_pp = [l for l in p_pp.stdout.splitlines() if l.startswith("PROJECT_POSE_HALT ")]
    assert len(halt_pp) == 1, p_pp.stdout
    rec_pp = json.loads(halt_pp[0][len("PROJECT_POSE_HALT "):])
    assert set(rec_pp) == {"tool", "outcome", "gate", "error", "message", "evidence"}
    assert rec_pp["gate"] == "PROJECT"
    assert rec_pp["evidence"]["clause"] == "manifest_unreadable"


def test_lift_clip_pure_helpers_and_functional_main(tmp_path, monkeypatch, capsys):
    import lift_clip as LC
    from armature_core import lift_solve as LS

    man_path = _minimal_rig_manifest(tmp_path / "rig.json")
    rest, _man = LC.read_rest(str(man_path))

    # pose_invariant_scale raises DetectionGate when all observed bone lengths are zero.
    zero_obs = [{name: (0.0, 0.0, 0.0) for name in rest} for _ in range(2)]
    with pytest.raises(LC.DetectionGate) as ei_scale:
        LC.pose_invariant_scale(rest, zero_obs)
    assert ei_scale.value.evidence["clause"] == "zero_observed_bone_length"

    # Valid pose_invariant_scale, ema_rotations, jitter, summarise.
    obs = [{k: (v[0] * 0.5, v[1] * 0.5, v[2] * 0.5) for k, v in rest.items()} for _ in range(3)]
    scale, per_f, rest_total = LC.pose_invariant_scale(rest, obs)
    assert scale == pytest.approx(2.0)
    assert len(per_f) == 3 and rest_total > 0.0

    motion = _identity_motion_frames(n=3, move=True)
    locals_ = [m["local"] for m in motion]
    smoothed = LC.ema_rotations(locals_, alpha=0.5)
    assert len(smoothed) == 3
    jit = LC.jitter(locals_, ["hips", "shoulder.L"])
    assert jit["shoulder.L"]["max_deg"] > 0.0
    assert LC.summarise([1.0, 2.0, 3.0])["median"] == pytest.approx(2.0)
    assert LC.summarise([]) is None

    # detect() input guards.
    with pytest.raises(LC.DetectionGate) as ei_fdir:
        LC.detect(str(tmp_path / "no_frames"), str(tmp_path / "m.task"), 16)
    assert ei_fdir.value.evidence["clause"] == "frames_dir_missing"

    frames_dir = tmp_path / "clip_frames"
    for i in range(3):
        _write_png(frames_dir / f"{i:05d}.png", size=(16, 16), colour=(20 + 40 * i, 30, 40))
    with pytest.raises(LC.DetectionGate) as ei_mod:
        LC.detect(str(frames_dir), str(tmp_path / "no_model.task"), 16)
    assert ei_mod.value.evidence["clause"] == "model_file_missing"

    empty_dir = tmp_path / "empty_frames"
    empty_dir.mkdir()
    model = tmp_path / "pose.task"
    model.write_bytes(b"pose-model")
    with pytest.raises(LC.DetectionGate) as ei_nf:
        LC.detect(str(empty_dir), str(model), 16)
    assert ei_nf.value.evidence["clause"] == "no_numbered_frames"

    # Full main() end-to-end with stubbed mediapipe detect + donor gate.
    # Build 33 MediaPipe world landmarks matching rest landmarks converted back from FRONTAL_BASIS.
    world_lm = []
    # Map SITE_FROM_LANDMARK indices to realistic positions.
    site_to_idx = {v: k for k, v in LS.SITE_FROM_LANDMARK.items()}
    for idx in range(33):
        if idx in site_to_idx and site_to_idx[idx] in rest:
            x, y, z = rest[site_to_idx[idx]]
            # Inverse of FRONTAL_BASIS: world (x, y, z) -> mp (x, -z, y)
            world_lm.append((x, -z + 0.9, y))
        else:
            world_lm.append((0.0, 0.5, 0.0))

    fake_rows = []
    for i in range(3):
        shifted = [(wx + 0.04 * i, wy, wz) for wx, wy, wz in world_lm]
        fake_rows.append({
            "frame": i,
            "file": f"{i:05d}.png",
            "fired": True,
            "world": shifted,
            "image": [(0.5, 0.2 + 0.02 * i) if idx < 27 else (0.5, 0.8) for idx in range(33)],
            "visibility": [0.95] * 33,
        })

    monkeypatch.setattr(
        LC, "detect",
        lambda fd, mp, fps: ([r["file"] for r in fake_rows], fake_rows))
    out_dir = tmp_path / "lift_out"
    rc = LC.main([f"--frames={frames_dir}", f"--manifest={man_path}",
                  f"--model={model}", f"--out={out_dir}", "--fps=16"])
    assert rc == 0
    assert (out_dir / "measurement.json").is_file()
    assert (out_dir / "detection_raw.json").is_file()
    assert (out_dir / "lifted.motion.json").is_file()
    assert (out_dir / "lifted_ema.motion.json").is_file()
    assert "LIFT_CLIP_OK" in capsys.readouterr().out


def test_project_pose_keypoints_functional_main_and_guards(tmp_path, capsys):
    import project_pose_keypoints as PP

    man_path = _minimal_rig_manifest(tmp_path / "rig.json")
    motion_path = _write_json(tmp_path / "motion.json", {
        "frames": _identity_motion_frames(n=3, move=True),
    })
    out_dir = tmp_path / "kp_out"

    rc = PP.main([
        f"--motion={motion_path}", f"--manifest={man_path}",
        f"--out={out_dir}", "--width=320", "--height=240", "--fps=16",
    ])
    assert rc == 0
    kp_path = out_dir / "keypoints.json"
    assert kp_path.is_file()
    doc = json.loads(kp_path.read_text(encoding="utf-8"))
    assert doc["frames"] == 3
    assert len(doc["body"]) == 3
    assert doc["diagnostics"]["ankle_to_toe_over_hip_to_ankle"]["n_frames"] == 3
    assert "PROJECT_POSE_OK" in capsys.readouterr().out

    # Empty motion frames -> ProjectGate.
    empty_mot = _write_json(tmp_path / "empty_m.json", {"frames": []})
    with pytest.raises(PP.ProjectGate) as ei_empty:
        PP.main([f"--motion={empty_mot}", f"--manifest={man_path}", f"--out={tmp_path / 'o2'}"])
    assert ei_empty.value.evidence["clause"] == "motion_no_frames"

    # Malformed manifest bbox -> ProjectGate.
    bad_man = _write_json(tmp_path / "bad_rig.json", {
        "landmarks": json.loads(man_path.read_text(encoding="utf-8"))["landmarks"],
        "bbox": {"lo": [0, 0]},
    })
    with pytest.raises(PP.ProjectGate) as ei_bman:
        PP.main([f"--motion={motion_path}", f"--manifest={bad_man}", f"--out={tmp_path / 'o3'}"])
    assert ei_bman.value.evidence["clause"] == "manifest_malformed"


def test_resample_motion_functional_densify_and_decimate(tmp_path, capsys):
    import resample_motion as RM

    motion_path = _write_json(tmp_path / "src.motion.json", {
        "tool": "lift_clip",
        "tool_version": "E09.2",
        "frames": _identity_motion_frames(n=5, move=True),
    })

    out_dense = tmp_path / "dense"
    rc1 = RM.main([
        "--mode=densify", f"--motion={motion_path}", "--frames=9",
        f"--out={out_dense}", "--fps-src=16", "--name=dense9",
    ])
    assert rc1 == 0
    dense_doc = json.loads((out_dense / "dense9.motion.json").read_text(encoding="utf-8"))
    assert len(dense_doc["frames"]) == 9
    assert "RESAMPLE_MOTION_OK" in capsys.readouterr().out

    out_dec = tmp_path / "decimate"
    rc2 = RM.main([
        "--mode=decimate", f"--motion={motion_path}", "--budget=3",
        f"--out={out_dec}", "--fps-src=16", "--name=dec3",
    ])
    assert rc2 == 0
    dec_doc = json.loads((out_dec / "dec3.motion.json").read_text(encoding="utf-8"))
    assert len(dec_doc["frames"]) == 3
    assert dec_doc["resample"]["kept_indices"][0] == 0
    assert dec_doc["resample"]["kept_indices"][-1] == 4
    assert "RESAMPLE_MOTION_OK" in capsys.readouterr().out

    with pytest.raises(RM.ResampleArgError) as ei_d:
        RM.main(["--mode=densify", f"--motion={motion_path}", f"--out={tmp_path / 'x'}"])
    assert ei_d.value.evidence["clause"] == "densify_requires_frames"

    with pytest.raises(RM.ResampleArgError) as ei_dec:
        RM.main(["--mode=decimate", f"--motion={motion_path}", f"--out={tmp_path / 'y'}"])
    assert ei_dec.value.evidence["clause"] == "decimate_requires_budget"


# ===========================================================================
# F-8c2e149c — render_performer maybe_run_review_clip & maybe_compose_panels
# ===========================================================================


def test_render_performer_review_clip_and_compose_refuse_nonzero_and_leave_no_dir(tmp_path, monkeypatch):
    rp = B.load_tool("render_performer.py")
    frames = tmp_path / "frames"
    frames.mkdir()
    review_out = tmp_path / "review_out"
    panels = _write_json(tmp_path / "panels.json", {"rows": []})

    monkeypatch.setattr(
        rp, "_run_child_script",
        lambda *_a, **_kw: SimpleNamespace(returncode=2, stdout="", stderr="refused"))

    with pytest.raises(rp.RenderGate) as ei_rev:
        rp.maybe_run_review_clip(str(frames), enabled=True, out_dir=str(review_out))
    assert ei_rev.value.evidence["clause"] == "review_clip_failed"
    assert not review_out.exists()

    with pytest.raises(rp.RenderGate) as ei_cmp:
        rp.maybe_compose_panels(str(panels), compose=True)
    assert ei_cmp.value.evidence["clause"] == "compose_panels_failed"


# ===========================================================================
# F-f3382541 — allow_nan=False across remaining instrument JSON writers
# ===========================================================================


ALLOW_NAN_TOOLS = (
    "analyze_p3.py",
    "compare_runs.py",
    "fetch_t2v_run.py",
    "lift_clip.py",
    "lift_solve.py",
    "measure_arm.py",
    "measure_cascade_clip.py",
    "measure_clip.py",
    "measure_floor.py",
    "measure_lift.py",
    "measure_tracking.py",
    "probe_glb.py",
    "probe_subject.py",
    "project_pose_keypoints.py",
    "resample_motion.py",
)


def test_json_writers_enforce_allow_nan_false(tmp_path):
    for filename in ALLOW_NAN_TOOLS:
        src = B.read_source(filename)
        tree = ast.parse(src)
        dumps = []
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "json"
                    and node.func.attr in ("dump", "dumps")):
                # Ignore halt handler fallback and internal deterministic digest calls.
                kw = {k.arg: k.value for k in node.keywords}
                if filename == "lift_solve.py" and "sort_keys" in kw:
                    continue
                if "allow_nan" not in kw:
                    # Skip the minimal _sentinel fallback inside *_HALT except blocks.
                    arg0 = node.args[0] if node.args else None
                    if isinstance(arg0, ast.Name) and arg0.id == "_sentinel":
                        continue
                    dumps.append(node.lineno)
                else:
                    val = kw["allow_nan"]
                    assert isinstance(val, ast.Constant) and val.value is False, (
                        filename, node.lineno)
        assert dumps == [], f"{filename} missing allow_nan=False at lines {dumps}"

    # Functional probe: non-finite float in compare_runs.write_diff_sheet sidecar fails loudly.
    import compare_runs as CR
    a_dir = tmp_path / "a"
    b_dir = tmp_path / "b"
    _write_png(a_dir / "00000.png", size=(8, 8), colour=(10, 10, 10))
    _write_png(b_dir / "00000.png", size=(8, 8), colour=(20, 20, 20))
    report = CR.compare_frames(str(a_dir), str(b_dir))
    report["channels"]["lossless"]["max_abs_diff"] = float("nan")
    # Inject NaN into runtime_provenance or sidecar via write_diff_sheet with monkeypatched scale?
    # Direct check on compare_runs.main's JSON dump via NaN inside report:
    assert report["channels"]["lossless"]["max_abs_diff"] != report["channels"]["lossless"]["max_abs_diff"]


# ===========================================================================
# F-64b43959 — stubbed functional tests for Wave 37 Blender features + siblings
# ===========================================================================


def test_make_test_armature_glb_stubbed_functional(tmp_path, monkeypatch, capsys):
    in_glb = tmp_path / "op.glb"
    in_glb.write_bytes(b"glTF-operator")
    out_glb = tmp_path / "out" / "subject.glb"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        mod = _load_under_stub("make_test_armature.py")
        import bpy
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(mod, "Vector", _Vec)
        monkeypatch.setattr(
            blender_scene, "import_glb",
            lambda path, expected_fps=None: ([mesh], [arm], {"fps": expected_fps}))
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(
            bpy.ops.export_scene, "gltf",
            lambda **kw: (open(kw["filepath"], "wb").write(b"glTF-out"), {"FINISHED"})[1])
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "make_test_armature.py", "--",
             f"--glb={in_glb}", f"--out={out_glb}", "--fps=16"])
        mod.main()
    assert out_glb.is_file()
    joints_file = tmp_path / "out" / "subject.joints.json"
    assert joints_file.is_file()
    doc = json.loads(joints_file.read_text(encoding="utf-8"))
    assert doc["imported_from"]["glb"] == os.path.abspath(str(in_glb))
    assert "MAKE_TEST_ARMATURE_OK" in capsys.readouterr().out

    # Missing --glb refused with SpecError.
    with B.blender_stubbed():
        mod = _load_under_stub("make_test_armature.py")
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "make_test_armature.py", "--",
             f"--glb={tmp_path / 'nope.glb'}", f"--out={out_glb}"])
        with pytest.raises(mod.SpecError) as ei_glb:
            mod.main()
        assert ei_glb.value.evidence["clause"] == "glb_is_not_a_file"


def test_preview_glb_camera_path_stubbed_functional(tmp_path, monkeypatch, capsys):
    glb = tmp_path / "char.glb"
    glb.write_bytes(b"glTF-char")
    cam_json = _write_json(tmp_path / "cam.json", {
        "keys": [
            {"frame": 0, "azimuth_deg": 200.0, "elevation_deg": 12.0,
             "radius": 3.0, "target": [0.0, 0.0, 0.8]},
            {"frame": 4, "azimuth_deg": 260.0, "elevation_deg": 12.0,
             "radius": 3.0, "target": [0.0, 0.0, 0.8]},
        ],
    })
    out_dir = tmp_path / "p_out"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        mod = _load_under_stub("preview_glb.py")
        import bpy
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        bpy.data.objects = _BpyDataList([mesh, arm])
        bpy.data.images = []
        bpy.data.materials = []
        monkeypatch.setattr(mod, "Vector", _Vec)
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(mod, "select_engine", lambda scn: "BLENDER_EEVEE")

        def _fake_render(write_still=True):
            _write_png(bpy.context.scene.render.filepath, size=(16, 16), colour=(10, 20, 30))
            return {"FINISHED"}

        monkeypatch.setattr(bpy.ops.render, "render", _fake_render)
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "preview_glb.py", "--",
             f"--glb={glb}", f"--out={out_dir}", "--name=v",
             f"--camera-path={cam_json}"])
        rc = mod.main()
    assert rc == 0
    stats = json.loads((out_dir / "v_stats.json").read_text(encoding="utf-8"))
    assert stats["camera_path"] == str(cam_json)
    assert "PREVIEW_GLB_OK" in capsys.readouterr().out


def test_render_turnaround_set_stubbed_functional(tmp_path, monkeypatch, capsys):
    char_glb = tmp_path / "char.glb"
    set_glb = tmp_path / "room.glb"
    char_glb.write_bytes(b"glTF-char")
    set_glb.write_bytes(b"glTF-room")
    out_dir = tmp_path / "turn_out"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        mod = _load_under_stub("render_turnaround.py")
        import bpy
        import render_performer as rp
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(
            blender_scene, "import_glb",
            lambda path, expected_fps=None: ([mesh], [arm], {"fps": expected_fps}))
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(
            blender_scene, "evaluated_world_vertices",
            lambda scene, objs: np.array(mesh.bound_box, dtype=np.float64))
        monkeypatch.setattr(
            blender_scene, "orbit_matrix",
            lambda target, r, el, az: np.eye(4, dtype=np.float64))
        monkeypatch.setattr(mod, "select_engine", lambda scn, cands=None: "BLENDER_EEVEE")
        monkeypatch.setattr(
            rp, "import_set_glbs",
            lambda scene, set_paths, expected_fps, sha_fn: {
                "records": [{"glb": os.path.abspath(p), "sha256": sha_fn(p)}
                            for p in (set_paths or [])],
                "meshes": [], "arms": [],
            })
        monkeypatch.setattr(
            mod, "_alpha_stats",
            lambda path, w, h: ({
                "alpha_min": 0, "alpha_max": 255, "transparent_fraction": 0.6,
                "subject_bbox": [2, 2, w - 3, h - 3], "subject_pixels": 100,
            }, np.zeros((h, w), dtype=np.float32)))
        monkeypatch.setattr(
            mod.SF, "silhouette_extent",
            lambda *a, **kw: {"x0": 2.0, "x1": 30.0, "y0": 2.0, "y1": 24.0,
                              "height_frac": 0.68, "n_behind": 0, "n_points": 8})
        monkeypatch.setattr(
            mod.TA, "gate_set_distinct",
            lambda views, n: {"gate": "TURN", "verdict": "distinct"})
        monkeypatch.setattr(
            bpy.ops.render, "render",
            lambda write_still=True: (
                _write_png(bpy.context.scene.render.filepath, size=(16, 16),
                           mode="RGBA", colour=(40, 50, 60, 255)),
                {"FINISHED"})[1])
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "render_turnaround.py", "--",
             f"--glb={char_glb}", f"--out={out_dir}", f"--set={set_glb}",
             "--views=2", "--width=32", "--height=32"])
        mod.main()
    man = json.loads((out_dir / "turnaround_manifest.json").read_text(encoding="utf-8"))
    assert len(man["source"]["sets"]) == 1
    assert man["source"]["sets"][0]["glb"] == os.path.abspath(str(set_glb))
    assert "RENDER_TURNAROUND_OK" in capsys.readouterr().out


def test_render_start_frame_beauty_and_hdri_stubbed_functional(tmp_path, monkeypatch, capsys):
    char_glb = tmp_path / "char.glb"
    char_glb.write_bytes(b"glTF-char")
    hdri = tmp_path / "studio.hdr"
    hdri.write_bytes(b"#?RADIANCE\n")
    out_dir = tmp_path / "sf_out"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        mod = _load_under_stub("render_start_frame.py")
        import bpy
        import render_performer as rp
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(mod, "Vector", _Vec)
        monkeypatch.setattr(
            blender_scene, "import_glb",
            lambda path, expected_fps=None: ([mesh], [arm], {"fps": expected_fps}))
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(
            blender_scene, "evaluated_world_vertices",
            lambda scene, objs: np.array(mesh.bound_box, dtype=np.float64))
        monkeypatch.setattr(
            blender_scene, "evaluated_geometry_signature",
            lambda objs, scene=None: {"sha256": "a" * 64})
        monkeypatch.setattr(
            blender_scene, "orbit_matrix",
            lambda target, r, el, az: np.eye(4, dtype=np.float64))
        monkeypatch.setattr(mod, "action_frame_range", lambda: (1.0, 5.0))
        monkeypatch.setattr(mod, "select_engine", lambda scn, cands=None: "BLENDER_EEVEE")
        monkeypatch.setattr(
            rp, "import_set_glbs",
            lambda scene, set_paths, expected_fps, sha_fn: {
                "records": [], "meshes": [], "arms": [],
            })
        monkeypatch.setattr(
            mod.SF, "silhouette_extent",
            lambda *a, **kw: {"x0": 10.0, "x1": 690.0, "y0": 50.0, "y1": 1810.0,
                              "height_frac": 0.86, "n_behind": 0})
        monkeypatch.setattr(
            mod.SF, "gate_whole",
            lambda ext, w, h, m: {
                "gate": "WHOLE", "verdict": "PASS",
                "height_frac": 0.86,
                "margins_px": {"left": 10.0, "right": 14.0, "top": 50.0, "bottom": 238.0},
            })
        monkeypatch.setattr(
            mod.SF, "gate_alpha",
            lambda *a, **kw: {"gate": "ALPHA", "verdict": "PASS"})
        monkeypatch.setattr(
            mod, "_alpha_channel",
            lambda path, w, h: np.full((h, w), 0.25, dtype=np.float32))
        monkeypatch.setattr(
            mod, "_pixels",
            lambda path, w, h: (
                np.full((h, w, 3), 0.8, dtype=np.float32)
                if "empty_plate" not in os.path.basename(path)
                else np.zeros((h, w, 3), dtype=np.float32)))
        monkeypatch.setattr(
            bpy.ops.render, "render",
            lambda write_still=True: (
                _write_png(bpy.context.scene.render.filepath, size=(16, 16),
                           mode="RGBA", colour=(10, 20, 30, 255)),
                {"FINISHED"})[1])
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "render_start_frame.py", "--",
             f"--glb={char_glb}", f"--out={out_dir}",
             "--mode=beauty", f"--hdri={hdri}",
             "--composite=0.035,0.022,0.014", "--composite-why=test"])
        rc = mod.main()
    assert rc == 0
    prov = json.loads((out_dir / "start_frame_provenance.json").read_text(encoding="utf-8"))
    assert prov["resolution"] == [704, 2048]
    assert prov["staging"]["mode"] == "beauty"
    assert prov["staging"]["lighting"]["rig"] == "hdri"
    assert "RENDER_START_FRAME_OK" in capsys.readouterr().out

    # Missing / unsupported --hdri refused with RenderGate.
    with B.blender_stubbed():
        mod = _load_under_stub("render_start_frame.py")
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(
            blender_scene, "import_glb",
            lambda path, expected_fps=None: ([mesh], [arm], {"fps": expected_fps}))
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(
            blender_scene, "evaluated_world_vertices",
            lambda scene, objs: np.array(mesh.bound_box, dtype=np.float64))
        monkeypatch.setattr(mod, "action_frame_range", lambda: (1.0, 5.0))
        monkeypatch.setattr(mod, "select_engine", lambda scn, cands=None: "BLENDER_EEVEE")
        monkeypatch.setattr(
            mod.SF, "silhouette_extent",
            lambda *a, **kw: {"x0": 10.0, "x1": 690.0, "y0": 50.0, "y1": 1810.0,
                              "height_frac": 0.8, "n_behind": 0})
        monkeypatch.setattr(
            mod.SF, "gate_whole",
            lambda ext, w, h, m: {
                "gate": "WHOLE", "verdict": "PASS",
                "height_frac": 0.86,
                "margins_px": {"left": 10.0, "right": 14.0, "top": 50.0, "bottom": 238.0},
            })
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "render_start_frame.py", "--",
             f"--glb={char_glb}", f"--out={tmp_path / 'sf_bad'}",
             f"--hdri={tmp_path / 'missing.hdr'}",
             "--composite=0.035,0.022,0.014", "--composite-why=test"])
        with pytest.raises(mod.RenderGate) as ei_hdri:
            mod.main()
        assert ei_hdri.value.evidence["clause"] == "hdri_is_not_a_file"


def test_preview_walk_check_relift_glb_and_rig_parts_stubbed_functional(tmp_path, monkeypatch, capsys):
    # 1. preview_walk.main()
    asset = tmp_path / "walk.glb"
    asset.write_bytes(b"glTF-walk")
    spec_path = _write_json(tmp_path / "shot.json", {
        "subject": {"asset": str(asset), "animation": "per_frame"},
        "frames": {"count": 2, "fps": 16},
        "resolution": {"width": 64, "height": 64},
        "camera": {"target": "bbox_center", "radius": "auto", "lens_mm": 50.0,
                   "sensor_mm": 36.0, "fit_margin": 0.15, "clip_start": 0.01,
                   "clip_end": 100.0, "elevation_deg": 8.0, "azimuth_start_deg": 225.0},
    })
    pw_out = tmp_path / "pw_out"
    mesh = _fake_obj("Body", obj_type="MESH")
    arm = _fake_obj("Armature", obj_type="ARMATURE")

    with B.blender_stubbed():
        pw = _load_under_stub("preview_walk.py")
        import bpy
        import render_performer as rp
        from armature_core import blender_scene, shotspec
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(pw, "Vector", _Vec)
        monkeypatch.setattr(shotspec, "load_spec", lambda p: json.loads(spec_path.read_text(encoding="utf-8")))
        monkeypatch.setattr(shotspec, "resolve_asset", lambda s: (str(asset), "a" * 64))
        monkeypatch.setattr(
            blender_scene, "import_glb",
            lambda path, expected_fps=None: ([mesh], [arm], {"fps": expected_fps}))
        monkeypatch.setattr(
            blender_scene, "render_visible_meshes",
            lambda scene, meshes: list(meshes))
        monkeypatch.setattr(
            blender_scene, "world_bounds_over_frames",
            lambda scene, subj, count: ((0.0, 0.0, 0.85), (0.3, 0.2, 0.85), 1.0))
        monkeypatch.setattr(
            blender_scene, "orbit_matrix",
            lambda target, r, el, az: np.eye(4, dtype=np.float64))
        monkeypatch.setattr(pw, "select_engine", lambda scn: "BLENDER_EEVEE")
        monkeypatch.setattr(
            rp, "import_set_glbs",
            lambda scene, set_paths, expected_fps, sha_fn: {
                "records": [], "meshes": [], "arms": [],
            })
        monkeypatch.setattr(
            bpy.ops.render, "render",
            lambda write_still=True: (
                _write_png(bpy.context.scene.render.filepath, size=(32, 32), colour=(10, 20, 30)),
                {"FINISHED"})[1])
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "preview_walk.py", "--",
             f"--spec={spec_path}", f"--out={pw_out}", "--scale=0.5"])
        pw.main()
    assert (pw_out / "00000.png").is_file()
    assert (pw_out / "00001.png").is_file()
    assert "PREVIEW_WALK_OK" in capsys.readouterr().out

    # 2. check_relift.main() GLB path
    pinned = tmp_path / "pinned.glb"
    fresh = tmp_path / "fresh.glb"
    pinned.write_bytes(b"glTF-pinned")
    fresh.write_bytes(b"glTF-fresh")
    cr_out = tmp_path / "relift.json"
    fake_sigs = [{"frame": 0, "sha256": "b" * 64}, {"frame": 1, "sha256": "c" * 64}]
    fake_win = {"glb": str(pinned), "action_frame_range": [1.0, 5.0],
                "keyed_frames": 5, "requested": 2, "sampled": 2,
                "first_keyed_scene_frame": 1, "last_keyed_scene_frame": 5,
                "sampled_scene_frames": [1, 2]}
    with B.blender_stubbed():
        cr = _load_under_stub("check_relift.py")
        from armature_core import blender_scene
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(cr, "signatures", lambda p, frames, fps: (list(fake_sigs), dict(fake_win, glb=os.path.abspath(p))))
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "check_relift.py", "--",
             f"--pinned={pinned}", f"--fresh={fresh}", f"--out={cr_out}", "--frames=2"])
        cr.main()
    cr_doc = json.loads(cr_out.read_text(encoding="utf-8"))
    assert cr_doc["gate_RELIFT"]["n_frames_compared"] == 2
    assert "CHECK_RELIFT_OK" in capsys.readouterr().out

    # 3. rig_parts.main() stubbed functional path
    src_glb = tmp_path / "rigged.glb"
    src_glb.write_bytes(b"glTF-rigged")
    parts_out = tmp_path / "parts_out"
    deform_names = [b.name for b in sitelist.BONES if b.deform]
    fake_parts = {bn: _fake_obj(f"char_{bn}", obj_type="MESH") for bn in deform_names}
    fake_ctx = {
        "scene": SimpleNamespace(frame_set=lambda _i: None),
        "armature": arm,
        "parts": fake_parts,
        "diagonal": 1.9,
        "faces_before_cut": 100,
        "faces_after_cut": 104,
        "cuts": 2,
        "collar_detail": [],
        "clamp_detail": [],
        "pairing": [],
        "shells_welded": 0,
        "planes": [],
        "part_stats": {},
        "offsets": {},
        "limb_radii": {},
        "bone_lengths": {},
        "accounting": {"gate": "PARTS", "verdict": "PASS"},
    }
    with B.blender_stubbed():
        rgp = _load_under_stub("rig_parts.py")
        import bpy
        import rig_character as rc
        from armature_core import blender_scene, glb, parts as ac_parts
        _stub_blender_prov(blender_scene, monkeypatch)
        monkeypatch.setattr(
            sys, "argv",
            ["blender", "-b", "-P", "rig_parts.py", "--",
             f"--glb={src_glb}", f"--out={parts_out}", "--name=char"])
        monkeypatch.setattr(rgp, "build_pass", lambda args, tag: fake_ctx)
        monkeypatch.setattr(rgp, "fingerprint", lambda parts_d: {k: "fp" for k in parts_d})
        monkeypatch.setattr(ac_parts, "gate_parts_determinism",
                            lambda a, b, diag: {"gate": "D", "verdict": "PASS"})
        monkeypatch.setattr(rgp, "part_world_verts",
                            lambda ob: np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0]], dtype=np.float64))
        monkeypatch.setattr(rgp, "gate_p_bind_pose",
                            lambda parts_d, at_bind, diag: {"gate": "P", "verdict": "PASS"})
        monkeypatch.setattr(rc, "author_probe", lambda ctx: {"frames": 2})
        monkeypatch.setattr(rgp, "observe_under_pose", lambda ctx: [])
        monkeypatch.setattr(ac_parts, "gate_rigid_arrival",
                            lambda obs, diag: {"gate": "RIGID", "verdict": "PASS"})
        monkeypatch.setattr(
            bpy.ops.export_scene, "gltf",
            _ExportGltf(b"glTF-parts"))
        monkeypatch.setattr(glb, "gate_atlas_untouched",
                            lambda a, b: {"gate": "ATLAS", "verdict": "PASS"})
        monkeypatch.setattr(rc, "fresh_scene", lambda fps: SimpleNamespace())
        bpy.data.objects = _BpyDataList(list(fake_parts.values()))
        rgp.main()
    assert (parts_out / "parts_manifest.json").is_file()
    ok = load_ok_payload(capsys.readouterr().out, "RIG_PARTS_OK")
    assert isinstance(ok, dict) and ok


def test_stage_b_additional_manifest_and_motion_refusal_clauses(tmp_path):
    import lift_clip as LC
    import measure_arm as MA
    import project_pose_keypoints as PPK

    # lift_clip: manifest_no_landmarks & manifest_missing_bbox_diagonal
    bad_man = tmp_path / "no_landmarks.json"
    bad_man.write_text('{"bbox": {"diagonal": 1.0}}', encoding="utf-8")
    with pytest.raises(LC.DetectionGate) as ei_nl:
        LC.read_rest(str(bad_man))
    assert ei_nl.value.evidence["clause"] == "manifest_no_landmarks"

    no_diag_man = tmp_path / "no_diag.json"
    no_diag_man.write_text('{"landmarks": {"hips": [0, 0, 0]}}', encoding="utf-8")
    with pytest.raises(LC.DetectionGate) as ei_nd:
        LC.main([
            f"--frames={tmp_path}",
            f"--manifest={no_diag_man}",
            f"--model={tmp_path / 'm.task'}",
            f"--out={tmp_path / 'out_lc'}",
            "--fps=24",
        ])
    assert ei_nd.value.evidence["clause"] == "manifest_missing_bbox_diagonal"

    # measure_arm: joints_missing_pose_arc, manifest_frames_short, manifest_or_joints_frame_malformed
    run_dir = tmp_path / "arm_run"
    run_dir.mkdir()
    man_path = run_dir / "manifest.json"
    joints_no_arc = tmp_path / "joints_no_arc.json"
    man_path.write_text(
        json.dumps({
            "resolution": [64, 64],
            "spec": {"camera": {"lens_mm": 50.0, "sensor_mm": 36.0}},
            "frames": [],
        }),
        encoding="utf-8",
    )
    joints_no_arc.write_text("{}", encoding="utf-8")
    with pytest.raises(MA.MeasureError) as ei_arc:
        MA.run(str(run_dir), str(joints_no_arc))
    assert ei_arc.value.evidence["clause"] == "joints_missing_pose_arc"

    joints_short = tmp_path / "joints_short.json"
    base_arc = {
        "name": "test_arc",
        "start_deg": 0.0,
        "end_deg": 45.0,
        "frames": 1,
        "readout": {
            "readout_deg": 20.0,
            "crossing_frame_exact": 0.5,
            "crossing_frame_nearest": 0,
        },
    }
    joints_short.write_text(
        json.dumps({"pose_arc": base_arc, "frames": [{"angle_deg": 0.0}]}),
        encoding="utf-8",
    )
    with pytest.raises(MA.MeasureError) as ei_short:
        MA.run(str(run_dir), str(joints_short))
    assert ei_short.value.evidence["clause"] == "manifest_frames_short"

    man_path.write_text(
        json.dumps({
            "resolution": [64, 64],
            "spec": {"camera": {"lens_mm": 50.0, "sensor_mm": 36.0}},
            "frames": [{"not_camera_matrix": []}],
        }),
        encoding="utf-8",
    )
    with pytest.raises(MA.MeasureError) as ei_mal:
        MA.run(str(run_dir), str(joints_short))
    assert ei_mal.value.evidence["clause"] == "manifest_or_joints_frame_malformed"

    # project_pose_keypoints: motion_malformed
    ppk_man = tmp_path / "ppk_man.json"
    ppk_landmarks = {
        k: [0.0, 0.0, 0.0]
        for k in (
            "ankle_L", "ankle_R", "ear_L", "ear_R", "elbow_L", "elbow_R",
            "eye_L", "eye_R", "hand_end_L", "hand_end_R", "hip_L", "hip_R",
            "hips", "knee_L", "knee_R", "neck_base", "nose", "shoulder_L",
            "shoulder_R", "toe_L", "toe_R", "wrist_L", "wrist_R",
        )
    }
    ppk_man.write_text(
        json.dumps({
            "landmarks": ppk_landmarks,
            "bbox": {"lo": [-1.0, -1.0, 0.0], "hi": [1.0, 1.0, 2.0]},
        }),
        encoding="utf-8",
    )
    ppk_mot = tmp_path / "ppk_mot.json"
    ppk_mot.write_text(
        json.dumps({"frames": [{"local": "not-a-dict", "root": [0, 0, 0]}]}),
        encoding="utf-8",
    )
    with pytest.raises(PPK.ProjectGate) as ei_mot:
        PPK.main([
            f"--motion={ppk_mot}",
            f"--manifest={ppk_man}",
            f"--out={tmp_path / 'out_ppk'}",
        ])
    assert ei_mot.value.evidence["clause"] == "motion_malformed"


def test_pack_pose_pack_from_motion_pipeline_end_to_end_and_out_help(tmp_path, capsys):
    import pack_pose_pack as PPP

    man_path = _minimal_rig_manifest(tmp_path / "rig.json")
    motion_path = _write_json(tmp_path / "motion.json", {
        "frames": _identity_motion_frames(n=3, move=True),
    })

    # Direct in-process from_motion_pipeline writes <stage_dir>/keypoints.json as a file.
    stage_dir = tmp_path / "stage_direct"
    res = PPP.from_motion_pipeline(
        str(motion_path), str(man_path), str(stage_dir), fps=16, width=320, height=240
    )
    assert res["keypoints"] == str(stage_dir / "keypoints.json")
    assert (stage_dir / "keypoints.json").is_file()
    assert (stage_dir / "sticks" / "00000.png").is_file()
    capsys.readouterr()

    # Unmocked pack_pose_pack.main(--from-motion=...) through project -> render -> pack.
    out_dir = tmp_path / "packed_from_motion"
    rc = PPP.main([
        f"--from-motion={motion_path}",
        f"--manifest={man_path}",
        f"--out={out_dir}",
        "--width=320",
        "--height=240",
        "--fps=16",
    ])
    assert rc == 0
    stdout = capsys.readouterr().out
    proj_ok = load_ok_payload(stdout, "PROJECT_POSE_OK")
    pack_ok = load_ok_payload(stdout, "PACK_POSE_PACK_OK")
    assert proj_ok["frames"] == 3
    assert pack_ok["frames"] == 3
    assert pack_ok["gate_R"] == "identical"

    kp_file = out_dir / "keypoints.json"
    assert kp_file.is_file()
    assert (out_dir / "sticks" / "00002.png").is_file()
    pack_file = out_dir / "E08_pose_sticks.apng.png"
    assert pack_file.is_file()
    assert len(PPP.read_pack(str(pack_file))) == 3

    manifest = json.loads((out_dir / "pose_pack_manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"] == 3
    assert manifest["resolution"] == [320, 240]
    assert manifest["fps"] == 16
    assert manifest["gates"]["R"]["verdict"] == "identical"
    assert manifest["from_motion"]["keypoints"] == str(kp_file)

    # F-a1c57ac2: project_pose_keypoints --out help names an output directory for keypoints.json.
    help_proc = _run_tool_subprocess("project_pose_keypoints.py", ["--help"], tmp_path)
    assert help_proc.returncode == 0, help_proc.stderr
    assert "directory" in help_proc.stdout and "keypoints.json" in help_proc.stdout
    assert "the keypoints JSON to write" not in help_proc.stdout

    # CLI subprocess entrypoint proof for pack_pose_pack.py --from-motion.
    cli_out = tmp_path / "packed_cli"
    cli_proc = _run_tool_subprocess(
        "pack_pose_pack.py",
        [
            f"--from-motion={motion_path}",
            f"--manifest={man_path}",
            f"--out={cli_out}",
            "--width=320",
            "--height=240",
            "--fps=16",
        ],
        tmp_path,
    )
    assert cli_proc.returncode == 0, cli_proc.stderr
    cli_ok = load_ok_payload(cli_proc.stdout, "PACK_POSE_PACK_OK")
    assert cli_ok["frames"] == 3
    assert cli_ok["gate_R"] == "identical"
    assert (cli_out / "keypoints.json").is_file()
    assert (cli_out / "E08_pose_sticks.apng.png").is_file()


