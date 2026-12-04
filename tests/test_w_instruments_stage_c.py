"""Wave 12 Stage C regression coverage for the instruments domain.

Covers the 10 approved findings:
  - F-137febb7: rig_parts.parse_args hand-parser validation and --flag error prose
  - F-228c5b29: build_routes_payload fetch --t2v, subparser descriptions, --catalog propagation
  - F-243a64bf: structured halt evidence + clause keys on measure_clip, measure_tracking,
                compare_runs, and sheet_compose
  - F-26d788b8: hand-parser argv checks on make_sheet, analyze_p3, sheet_compose, rig_sheet_compose
  - F-5d3cee8b: superseded/make_shot_spec runnable with --manifest, ShotSpecComposeError, run_tool_main
  - F-7cbb274b: build_submit_payload terminal failure refusal, stderr progress, upload counts, dump_hint
  - F-b0464fc3: stage_render bound-none retirement + lowercase stderr progress on long-running tools
  - F-c63248a0: render_performer maybe_compose_panels custom sheet path + CPython interpreter lookup
  - F-c862352d: CLI help wrapping, script names, <venv-python> docstrings, and no ticket tags in help
  - F-f31fc12f: --help / -h exit 0 with lowercase usage: across all eight hand-rolled parsers
"""

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import numpy as np
import pytest
from PIL import Image

from armature_core.errors import ArmatureError
from blender_stub import load_tool
from conftest import load_ok_payload
from fake_backend import FakeBackend, make_spec

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
TOOLS_DIR = os.path.join(REPO_ROOT, "tools")

# Every new refusal clause introduced by Wave 12 Stage C under tools/.
STAGE_C_NEW_CLAUSES = (
    "anchor_figures_do_not_reproduce",
    "cloud_execution_failed",
    "collar_fraction_not_finite_and_non_negative",
    "dailies_manifest_extra_arguments",
    "frame_names_disagree",
    "no_permitted_typeface",
    "no_shared_channels",
    "profile_is_constant",
    "profile_not_finite",
    "requested_frames_missing",
    "too_few_frames_for_correlation",
    "unexpected_extra_arguments",
    "unknown_assignment_rule",
)

OWNED_TOOL_NAMES = (
    "analyze_p3.py",
    "author_walk.py",
    "build_animate_payload.py",
    "build_assembly_payload.py",
    "build_camera_i2v_payload.py",
    "build_cascade_payload.py",
    "build_i2v_payload.py",
    "build_lora_arm_payload.py",
    "build_payload.py",
    "build_r2v_payload.py",
    "build_routes_payload.py",
    "build_submit_payload.py",
    "build_t2v_payload.py",
    "build_uploads_payload.py",
    "check_relift.py",
    "compare_runs.py",
    "composite_reference.py",
    "diagnose_bone_heat.py",
    "encode_control.py",
    "extract_clip_frames.py",
    "fetch_run.py",
    "fetch_t2v_run.py",
    "fit_reference.py",
    "invert_frames.py",
    "lift_clip.py",
    "lift_solve.py",
    "make_ab_clip.py",
    "make_binding_sheet.py",
    "make_cast_sheet.py",
    "make_crop_strip.py",
    "make_e08_sheet.py",
    "make_e13_sheet.py",
    "make_gate0_sheet.py",
    "make_hole_survey.py",
    "make_identity_sheet.py",
    "make_lift_sheet.py",
    "make_overlay_sheet.py",
    "make_parts_sheet.py",
    "make_pick_sheet.py",
    "make_plate.py",
    "make_review_clip.py",
    "make_rig_sheet.py",
    "make_sheet.py",
    "make_shotset_sheet.py",
    "make_skeleton_sheet.py",
    "make_startframe_sheet.py",
    "make_test_armature.py",
    "make_thesis_sheet.py",
    "make_zoom_sheet.py",
    "measure_arm.py",
    "measure_cascade_clip.py",
    "measure_clip.py",
    "measure_floor.py",
    "measure_lift.py",
    "measure_smoothness.py",
    "measure_tracking.py",
    "pack_pose_pack.py",
    "preview_glb.py",
    "preview_walk.py",
    "probe_glb.py",
    "probe_subject.py",
    "project_pose_keypoints.py",
    "render_performer.py",
    "render_pose_sticks.py",
    "render_start_frame.py",
    "render_turnaround.py",
    "resample_motion.py",
    "rig_bake.py",
    "rig_character.py",
    "rig_parts.py",
    "rig_repair.py",
    "rig_retopo.py",
    "rig_sheet_compose.py",
    "sheet_compose.py",
    "stage_render.py",
)


def _run_tool_subprocess(rel_script, argv, *, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([TOOLS_DIR, TESTS_DIR])
    if extra_env:
        env.update(extra_env)
    script_path = os.path.join(REPO_ROOT, *rel_script.split("/"))
    return subprocess.run(
        [sys.executable, script_path, *argv],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )


def _parse_halt_line(stdout, sentinel_prefix):
    tag = f"{sentinel_prefix}_HALT "
    for line in stdout.splitlines():
        if line.startswith(tag):
            return json.loads(line[len(tag):])
    raise AssertionError(f"missing {tag} in stdout:\n{stdout}")


def _write_rgb_png(path, rgb=(40, 80, 120), size=(32, 32)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arr = np.full((size[1], size[0], 3), rgb, dtype=np.uint8)
    Image.fromarray(arr, mode="RGB").save(path)


# ---- F-137febb7: rig_parts.parse_args + probe_glb/probe_subject --flag prose ----

@pytest.fixture(scope="module")
def rp_mod():
    return load_tool("rig_parts.py")


@pytest.fixture(scope="module")
def pg_mod():
    return load_tool("probe_glb.py")


@pytest.fixture(scope="module")
def ps_mod():
    return load_tool("probe_subject.py")


@pytest.mark.parametrize(
    "argv,expected_clause",
    [
        (["glb=mesh.glb", "--out=d"], "argument_is_not_attached_with_equals"),
        (["--bands", "--glb=mesh.glb", "--out=d"], "argument_carries_no_value"),
        (["--bands=", "--glb=mesh.glb", "--out=d"], "argument_carries_no_value"),
        (["--bands=abc", "--glb=mesh.glb", "--out=d"], "bands_not_a_usable_band_count"),
        (["--bands=0", "--glb=mesh.glb", "--out=d"], "bands_not_a_usable_band_count"),
        (
            ["--collar-fraction=abc", "--glb=mesh.glb", "--out=d"],
            "collar_fraction_not_finite_and_non_negative",
        ),
        (
            ["--collar-fraction=nan", "--glb=mesh.glb", "--out=d"],
            "collar_fraction_not_finite_and_non_negative",
        ),
        (
            ["--collar-fraction=-0.1", "--glb=mesh.glb", "--out=d"],
            "collar_fraction_not_finite_and_non_negative",
        ),
        (
            ["--assignment=normalized", "--glb=mesh.glb", "--out=d"],
            "unknown_assignment_rule",
        ),
        (["--bogus=1", "--glb=mesh.glb", "--out=d"], "unknown_argument"),
    ],
)
def test_f137febb7_rig_parts_parse_args_refuses_typed_exit2(rp_mod, argv, expected_clause):
    with pytest.raises(rp_mod.RigPartsError) as exc:
        rp_mod.parse_args(argv)
    ev = exc.value.evidence
    assert isinstance(ev, dict)
    assert ev["clause"] == expected_clause
    if expected_clause == "unknown_argument":
        assert all(flag.startswith("--") for flag in ev["known"])
        assert "--collar-fraction" in ev["known"]
        assert "collar_fraction" not in str(ev["known"])


def test_f137febb7_rig_parts_usage_and_probe_known_flags(rp_mod, pg_mod, ps_mod):
    with pytest.raises(rp_mod.RigPartsError, match=r"--assignment=") as exc:
        rp_mod.parse_args(["--glb=mesh.glb"])
    assert exc.value.evidence["clause"] == "glb_and_out_are_required"
    assert "--name=" in str(exc.value)
    assert "--assignment=" in str(exc.value)

    parsed = rp_mod.parse_args(
        ["--glb=mesh.glb", "--out=out_dir", "--bands=24",
         "--collar-fraction=0.0", "--assignment=normalised", "--name=hero"]
    )
    assert parsed["bands"] == 24
    assert parsed["collar_fraction"] == 0.0
    assert parsed["assignment"] == "normalised"
    assert parsed["name"] == "hero"

    for mod in (pg_mod, ps_mod):
        with pytest.raises(ArmatureError, match=r"\['--glb', '--out'\]") as p_exc:
            mod.parse_argv(["--out=d", "--glb=a.glb", "--bogus=1"])
        assert p_exc.value.evidence["clause"] == "unknown_argument"


# ---- F-228c5b29: build_routes_payload CLI subparsers & --catalog propagation ----

def test_f228c5b29_routes_payload_fetch_t2v_subparser_descriptions_and_catalog(tmp_path):
    import build_routes_payload as brp

    # (1) fetch --t2v before `--` parses cleanly and routes to fetch_t2v_run.py
    out_buf = io.StringIO()
    with redirect_stdout(out_buf):
        rc = brp.main(["fetch", "--t2v", "--dry-run", "--", "--prompt-id=pid123", "--out=o"])
    assert rc == 0
    raw_out = out_buf.getvalue()
    ok_rec = load_ok_payload(raw_out, "ROUTES_OK")
    assert ok_rec["cmd"] == "fetch" and ok_rec["dry_run"] is True
    dispatch_lines = [
        json.loads(ln[len("ROUTES_DISPATCH_DRY_RUN "):])
        for ln in raw_out.splitlines()
        if ln.startswith("ROUTES_DISPATCH_DRY_RUN ")
    ]
    assert len(dispatch_lines) == 1
    assert dispatch_lines[0]["builder"] == "fetch_t2v_run.py"
    assert "--t2v" not in dispatch_lines[0]["cmd"]

    # (2) list, show, fetch, ledger subparsers carry descriptions, and --catalog help is relative
    top_help = _run_tool_subprocess("tools/build_routes_payload.py", ["--help"])
    assert top_help.returncode == 0
    assert "specs/routes.json" in top_help.stdout
    assert "w12-instruments" not in top_help.stdout

    for subcmd in ("list", "show", "fetch", "ledger"):
        sub_help = _run_tool_subprocess("tools/build_routes_payload.py", [subcmd, "--help"])
        assert sub_help.returncode == 0
        lines = [ln.strip() for ln in sub_help.stdout.splitlines() if ln.strip()]
        assert len(lines) >= 3, f"{subcmd} --help missing description"
    fetch_help = _run_tool_subprocess("tools/build_routes_payload.py", ["fetch", "--help"])
    assert "--t2v" in fetch_help.stdout

    # (3) unknown_route names the custom --catalog path actually searched
    custom_cat = tmp_path / "custom_routes.json"
    custom_cat.write_text(
        json.dumps({"schema_version": "routes-v1", "routes": [{"id": "i2v", "status": "live"}]}),
        encoding="utf-8",
    )
    with pytest.raises(brp.RoutesGate, match="custom_routes.json") as exc:
        brp.main(["--catalog", str(custom_cat), "show", "nonexistent_route"])
    assert exc.value.evidence["clause"] == "unknown_route"
    assert exc.value.evidence["catalog"] == str(custom_cat)

    # (4) module docstring uses <venv-python> and does not pass bogus --route= to fetch_run.py
    assert "<venv-python> tools/build_routes_payload.py" in (brp.__doc__ or "")
    assert "fetch_run.py --route=" not in (brp.__doc__ or "")


# ---- F-243a64bf: structured halt clauses in measure_clip, measure_tracking, compare_runs, sheet_compose ----

def test_f243a64bf_measure_clip_and_measure_tracking_structured_clauses(tmp_path):
    import measure_clip as mc
    import measure_tracking as mt

    missing_dir = tmp_path / "missing_frames"
    proc = _run_tool_subprocess(
        "tools/measure_clip.py",
        [f"--frames={missing_dir}", f"--out={tmp_path / 'clip.json'}"],
    )
    assert proc.returncode == 2
    halt = _parse_halt_line(proc.stdout, "MEASURE_CLIP")
    assert halt["error"] == "ClipMeasureError"
    assert halt["evidence"]["andon"] == "ClipMeasureError"
    assert halt["evidence"]["clause"] == "frames_dir_is_not_a_directory"
    assert halt["evidence"]["flag"] == "--frames"
    assert "--frames" in halt["message"]

    empty_dir = tmp_path / "empty_frames"
    empty_dir.mkdir()
    with pytest.raises(mc.ClipMeasureError, match="--compare") as exc_empty:
        mc.frame_paths(str(empty_dir), flag="--compare")
    assert exc_empty.value.evidence["clause"] == "no_numbered_frames_to_measure"
    assert exc_empty.value.evidence["flag"] == "--compare"

    # measure_tracking six refusal clauses
    two_dir = tmp_path / "two_frames"
    _write_rgb_png(str(two_dir / "00000.png"), (10, 10, 10), (16, 16))
    _write_rgb_png(str(two_dir / "00001.png"), (40, 40, 40), (16, 16))
    with pytest.raises(mt.TrackingError, match="fewer than two deltas") as exc_lp:
        mt.load_profile(str(two_dir), flag="--run")
    assert exc_lp.value.evidence["clause"] == "too_few_frames_for_correlation"
    assert exc_lp.value.evidence["flag"] == "--run"

    with pytest.raises(mt.TrackingError, match="different lengths") as exc_len:
        mt.pearson([1.0, 2.0], [1.0, 2.0, 3.0], run_dir="/r", control_dir="/c")
    assert exc_len.value.evidence["clause"] == "correspondence_length_mismatch"
    assert exc_len.value.evidence["run_dir"] == "/r"

    with pytest.raises(mt.TrackingError, match="non-finite") as exc_nan:
        mt.pearson(
            [1.0, 2.0, float("nan")], [1.0, 2.0, 3.0],
            run_dir=str(empty_dir), control_dir=str(empty_dir),
        )
    assert exc_nan.value.evidence["clause"] == "profile_not_finite"
    assert str(empty_dir) in str(exc_nan.value)

    with pytest.raises(mt.TrackingError, match="constant") as exc_const:
        mt.pearson(
            [4.0, 4.0, 4.0], [1.0, 2.0, 3.0],
            run_dir=str(empty_dir), control_dir=str(empty_dir),
        )
    assert exc_const.value.evidence["clause"] == "profile_is_constant"

    # AnchorMismatch carries structured clause (use accelerating luma so diff std > 0)
    ctrl_dir = tmp_path / "ctrl"
    cand_dir = tmp_path / "cand"
    for idx, (lc, lr) in enumerate(((10, 200), (40, 180), (220, 20))):
        _write_rgb_png(str(ctrl_dir / f"{idx:05d}.png"), (lc, lc, lc), (16, 16))
        _write_rgb_png(str(cand_dir / f"{idx:05d}.png"), (lr, lr, lr), (16, 16))

    # measure() frame_counts_differ clause
    four_dir = tmp_path / "four"
    four_dir.mkdir()
    for idx in range(3):
        shutil.copyfile(ctrl_dir / f"{idx:05d}.png", four_dir / f"{idx:05d}.png")
    shutil.copyfile(ctrl_dir / "00002.png", four_dir / "00003.png")
    with pytest.raises(mt.TrackingError, match="frame counts differ") as exc_diff:
        mt.measure(str(four_dir), str(ctrl_dir))
    assert exc_diff.value.evidence["clause"] == "frame_counts_differ"

    anchor_root = tmp_path / "anchor_root"
    for sub in ("runs/A0r1/lossless", "runs/A1b/lossless", "runs/A2/lossless"):
        sub_d = anchor_root / sub
        sub_d.mkdir(parents=True)
        for idx in range(3):
            shutil.copyfile(cand_dir / f"{idx:05d}.png", sub_d / f"{idx:05d}.png")
    for ctl_sub in ("control_480x832/depth_pershot", "control_480x832/depth_pershot_inverted"):
        ctl_d = anchor_root / ctl_sub
        ctl_d.mkdir(parents=True)
        for idx in range(3):
            shutil.copyfile(ctrl_dir / f"{idx:05d}.png", ctl_d / f"{idx:05d}.png")

    with pytest.raises(mt.AnchorMismatch, match="published") as exc_anc:
        mt.anchor(str(anchor_root))
    assert exc_anc.value.evidence["clause"] == "anchor_figures_do_not_reproduce"


def test_f243a64bf_compare_runs_and_sheet_compose_clauses(tmp_path):
    import compare_runs as cr
    import sheet_compose as sc

    run_a = tmp_path / "run_a"
    run_b = tmp_path / "run_b"
    _write_rgb_png(str(run_a / "beauty" / "00000.png"), (10, 20, 30), (16, 16))
    _write_rgb_png(str(run_b / "beauty" / "00001.png"), (10, 20, 30), (16, 16))

    with pytest.raises(cr.CompareError, match="not name the same frames") as exc_names:
        cr.compare_channel(str(run_a / "beauty"), str(run_b / "beauty"))
    assert exc_names.value.evidence["clause"] == "frame_names_disagree"

    _write_rgb_png(str(run_b / "beauty" / "00000.png"), (10, 20, 30), (32, 16))
    os.remove(run_b / "beauty" / "00001.png")
    with pytest.raises(cr.CompareError, match="SHAPE") as exc_shape:
        cr.compare_channel(str(run_a / "beauty"), str(run_b / "beauty"))
    assert exc_shape.value.evidence["clause"] == "shape_mismatch"

    empty_ch = tmp_path / "empty_ch"
    empty_ch.mkdir()
    with pytest.raises(cr.CompareError, match="0 PNG") as exc_empty:
        cr.compare_channel(str(empty_ch), str(empty_ch))
    assert exc_empty.value.evidence["clause"] == "empty_frames"

    run_c = tmp_path / "run_c"
    _write_rgb_png(str(run_c / "depth" / "00000.png"), (10, 20, 30), (16, 16))
    (run_a / "manifest.json").write_text(
        json.dumps({"sha256": {"beauty": {"00000.png": "0" * 64}}}), encoding="utf-8"
    )
    (run_c / "manifest.json").write_text(
        json.dumps({"sha256": {"depth": {"00000.png": "0" * 64}}}), encoding="utf-8"
    )
    with pytest.raises(cr.CompareError, match="no channel") as exc_noshare:
        cr.main([f"--a={run_a}", f"--b={run_c}"])
    assert exc_noshare.value.evidence["clause"] == "no_shared_channels"

    # sheet_compose three clauses
    with pytest.raises(sc.SheetPopulationError, match="stray") as exc_stray:
        sc.frames_by_number(["0000.png", "sheet.png"], where="frames_dir")
    assert exc_stray.value.evidence["clause"] == "stray_png_in_the_frame_population"

    with pytest.raises(sc.SheetPopulationError, match="are not among them") as exc_miss:
        sc.require_frames([0, 2], ["0000.png"], what="frame(s)", where="frames_dir")
    assert exc_miss.value.evidence["clause"] == "requested_frames_missing"

    with mock.patch.object(sc, "font_search_paths", return_value=()):
        with pytest.raises(sc.FontError, match="no permitted typeface") as exc_font:
            sc.resolve_font_path("sans")
        assert exc_font.value.evidence["clause"] == "no_permitted_typeface"


# ---- F-26d788b8: hand-parser argv validation on make_sheet, analyze_p3, sheet_compose, rig_sheet_compose ----

def test_f26d788b8_hand_parsers_refuse_extra_and_empty_args_with_clauses(tmp_path):
    import make_sheet as ms
    import rig_sheet_compose as rsc
    import sheet_compose as sc

    # make_sheet --dailies-manifest refuses extra tokens
    dm = tmp_path / "dailies.json"
    dm.write_text("{}", encoding="utf-8")
    proc_dm = _run_tool_subprocess(
        "tools/make_sheet.py",
        [f"--dailies-manifest={dm}", "--bogus=1"],
    )
    assert proc_dm.returncode == 2
    halt_dm = _parse_halt_line(proc_dm.stdout, "MAKE_SHEET")
    assert halt_dm["evidence"]["clause"] == "dailies_manifest_extra_arguments"

    # make_sheet.parse_argv clauses: not_a_flag, unknown_flag (mentions --dailies-manifest),
    # argument_carries_no_value, missing_required
    with pytest.raises(ms.MakeSheetError, match="expected --key=value") as exc_naf:
        ms.parse_argv(["bare_positional"], required=("run", "out"))
    assert exc_naf.value.evidence["clause"] == "not_a_flag"

    with pytest.raises(ms.MakeSheetError, match="--dailies-manifest") as exc_unk:
        ms.parse_argv(
            ["--dailies=foo.json"],
            required=("run", "out"),
            also_known=("dailies-manifest",),
        )
    assert exc_unk.value.evidence["clause"] == "unknown_flag"

    with pytest.raises(ms.MakeSheetError, match="carries no value") as exc_emp:
        ms.parse_argv(["--run=", "--out=x.png"], required=("run", "out"))
    assert exc_emp.value.evidence["clause"] == "argument_carries_no_value"

    with pytest.raises(ms.MakeSheetError, match="missing --out=<value>") as exc_req:
        ms.parse_argv(["--run=r"], required=("run", "out"))
    assert exc_req.value.evidence["clause"] == "missing_required"

    # sheet_compose and rig_sheet_compose refuse extra positional args
    with pytest.raises(sc.SheetPopulationError, match="single <panels.json>") as exc_sc:
        sc.main(["one.json", "two.json"])
    assert exc_sc.value.evidence["clause"] == "unexpected_extra_arguments"

    with pytest.raises(rsc.RigSheetComposeError, match="single <panels.json>") as exc_rsc:
        rsc.gate_spec(["rig_sheet_compose.py", "one.json", "two.json"])
    assert exc_rsc.value.evidence["clause"] == "unexpected_extra_arguments"

    # rig_sheet_compose points rows-schema panels.json (from make_rig_sheet.py) to sheet_compose.py
    rows_json = tmp_path / "panels.json"
    rows_json.write_text(
        json.dumps({"title": "rig", "rows": [{"label": "r"}], "out": str(tmp_path)}),
        encoding="utf-8",
    )
    with pytest.raises(rsc.RigSheetComposeError, match="tools/sheet_compose.py") as exc_rows:
        rsc.gate_spec(["rig_sheet_compose.py", str(rows_json)])
    assert exc_rows.value.evidence["clause"] == "panels_document_is_missing_a_key"


# ---- F-5d3cee8b: tools/superseded/make_shot_spec.py runnable + ShotSpecComposeError ----

def test_f5d3cee8b_superseded_make_shot_spec_composes_and_halts_cleanly(tmp_path):
    glb_path = tmp_path / "performer.glb"
    glb_path.write_bytes(b"glTF-stub-bytes")

    # 65-frame steady walk along +X with hips/head/feet landmarks
    gt = []
    for f in range(65):
        x = -1.2 + (2.4 * f / 64.0)
        gt.append({
            "frame": f,
            "world": {
                "hips": [x, 0.0, 0.9],
                "head": [x, 0.0, 1.7],
                "foot_L": [x - 0.1, 0.1, 0.0],
                "foot_R": [x + 0.1, -0.1, 0.0],
            },
        })
    motion_path = tmp_path / "walk.motion.json"
    motion_path.write_text(
        json.dumps({"ground_truth": gt, "output": {"sha256": "a" * 64}}),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "custom_rig_manifest.json"
    manifest_path.write_text(
        json.dumps({"bbox": {"lo": [-0.25, -0.2, 0.0], "hi": [0.25, 0.2, 1.75]}}),
        encoding="utf-8",
    )
    out_spec = tmp_path / "shot_spec.json"

    proc_ok = _run_tool_subprocess(
        "tools/superseded/make_shot_spec.py",
        [
            f"--motion={motion_path}",
            f"--glb={glb_path}",
            f"--manifest={manifest_path}",
            f"--out={out_spec}",
        ],
    )
    assert proc_ok.returncode == 0, proc_ok.stdout + proc_ok.stderr
    payload = load_ok_payload(proc_ok.stdout, "SHOT_SPEC_OK")
    assert payload["out"] == str(out_spec)
    written = json.loads(out_spec.read_text(encoding="utf-8"))
    assert "gates" not in written

    # Missing manifest exits 2 with MAKE_SHOT_SPEC_HALT JSON instead of raw traceback
    proc_bad = _run_tool_subprocess(
        "tools/superseded/make_shot_spec.py",
        [
            f"--motion={motion_path}",
            f"--glb={glb_path}",
            f"--manifest={tmp_path / 'absent.json'}",
            f"--out={tmp_path / 'bad.json'}",
        ],
    )
    assert proc_bad.returncode == 2
    halt = _parse_halt_line(proc_bad.stdout, "MAKE_SHOT_SPEC")
    assert halt["evidence"]["andon"] == "ShotSpecComposeError"
    assert halt["evidence"]["clause"] == "rig_manifest_unreadable"


# ---- F-7cbb274b: build_submit_payload terminal failure refusal, progress, upload counts, dump_hint ----

def test_f7cbb274b_submit_cloud_failure_refusal_progress_and_upload_counts(tmp_path):
    import build_submit_payload as bsp
    import build_uploads_payload as bup

    # (1) status_str='error' or execution_error message is NOT treated as complete;
    #     poll_history raises SubmitGate(clause='cloud_execution_failed') citing spend_receipt & prompt_id
    failed_entry = {
        "status": {
            "status_str": "error",
            "completed": False,
            "messages": [["execution_error", {"node_type": "KSampler", "exception_message": "OOM"}]],
        },
        "outputs": {},
    }
    assert bsp.history_entry_complete(failed_entry) is False
    assert bsp.history_entry_failure(failed_entry) is not None

    stderr_buf = io.StringIO()
    with mock.patch.object(
        bsp, "_curl_get_json", return_value={"pid-err-1": failed_entry}
    ), redirect_stderr(stderr_buf):
        with pytest.raises(bsp.SubmitGate, match="pid-err-1") as exc_poll:
            bsp.poll_history(
                "pid-err-1",
                base_url="https://cloud.example",
                api_key="test-key",
                timeout_s=30,
                interval_s=1,
                spend_receipt="/tmp/spend-receipt.json",
            )
    ev = exc_poll.value.evidence
    assert ev["clause"] == "cloud_execution_failed"
    assert ev["prompt_id"] == "pid-err-1"
    assert ev["spend_receipt"] == "/tmp/spend-receipt.json"
    assert "spend-receipt.json" in str(exc_poll.value)
    assert "poll 1" in stderr_buf.getvalue()
    assert "elapsed" in stderr_buf.getvalue()
    assert "bound 30" in stderr_buf.getvalue()

    # Success poll emits progress and returns completed=True; dump_hint carries --run=<name>
    ok_entry = {"status": {"status_str": "success", "completed": True}, "outputs": {"9": {}}}
    ok_stderr = io.StringIO()
    with mock.patch.object(
        bsp, "_curl_get_json", return_value={"pid-ok-1": ok_entry}
    ), redirect_stderr(ok_stderr):
        wait_res = bsp.poll_history(
            "pid-ok-1",
            base_url="https://cloud.example",
            api_key="test-key",
            timeout_s=20,
            interval_s=1,
        )
    assert wait_res["completed"] is True
    assert "build_submit_payload poll 1" in ok_stderr.getvalue()

    src_submit = open(os.path.join(TOOLS_DIR, "build_submit_payload.py"), encoding="utf-8").read()
    assert "tools/fetch_run.py --dump=<that> --run=<name>" in src_submit

    # (2) build_uploads_payload emits stderr progress and records uploaded_count / planned_count on failure
    frames_d = tmp_path / "upload_frames"
    _write_rgb_png(str(frames_d / "00000.png"))
    _write_rgb_png(str(frames_d / "00001.png"))
    calls = {"n": 0}

    def _fake_resolve(path, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return "srv_00000.png"
        raise bup.UploadGate(
            "HTTP 502 on second file",
            {"gate": "UPLOAD", "andon": "UploadGate", "http_status": 502},
        )

    up_stderr = io.StringIO()
    with mock.patch.dict(os.environ, {"TEST_UPLOAD_KEY": "secret"}), mock.patch.object(
        bup, "resolve_name", side_effect=_fake_resolve
    ), redirect_stderr(up_stderr):
        with pytest.raises(bup.UploadGate, match=r"1/2 prior file\(s\) already uploaded") as exc_up:
            bup.main([
                "--route=assembly",
                f"--frames-dir={frames_d}",
                f"--out={tmp_path / 'uploads.json'}",
                "--base-url=https://cloud.example",
                "--api-key-env=TEST_UPLOAD_KEY",
            ])
    assert exc_up.value.evidence["uploaded_count"] == 1
    assert exc_up.value.evidence["planned_count"] == 2
    assert "build_uploads_payload upload 1/2" in up_stderr.getvalue()
    assert "elapsed" in up_stderr.getvalue()
    assert "bound " in up_stderr.getvalue()


# ---- F-b0464fc3: stage_render bound-none retired + stderr progress on long-running tools ----

def test_fb0464fc3_stage_render_progress_and_sibling_stderr_liveness(tmp_path):
    import stage_render as sr

    spec = make_spec(tmp_path)
    spec_path = tmp_path / "shot_spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    out_dir = tmp_path / "stage_run"

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with mock.patch.object(
        sr, "BlenderBackend", lambda: FakeBackend(64, 96, breathe=0.8)
    ), redirect_stdout(out_buf), redirect_stderr(err_buf):
        sr.main([f"--spec={spec_path}", f"--out={out_dir}"])

    progress_lines = [ln for ln in err_buf.getvalue().splitlines() if ln.strip()]
    assert progress_lines
    assert any("stage_render frames " in ln and "elapsed" in ln for ln in progress_lines)
    assert all("bound none" not in ln for ln in progress_lines)
    assert all(ln == ln.lower() for ln in progress_lines)

    for rel in (
        "tools/render_performer.py",
        "tools/preview_walk.py",
        "tools/lift_clip.py",
        "tools/measure_lift.py",
        "tools/rig_character.py",
        "tools/rig_parts.py",
    ):
        src = open(os.path.join(REPO_ROOT, *rel.split("/")), encoding="utf-8").read()
        assert "file=sys.stderr, flush=True" in src, f"{rel} missing flushed stderr progress"
        assert "bound none" not in src


# ---- F-c63248a0: render_performer maybe_compose_panels custom filename + CPython lookup ----

def test_fc63248a0_maybe_compose_panels_custom_sheet_and_cpython_resolution(tmp_path):
    rperf = load_tool("render_performer.py")

    custom_dir = tmp_path / "sheets"
    custom_dir.mkdir()
    panels_path = custom_dir / "panels.json"
    expected_png = custom_dir / "E07-rig-armature.png"
    panels_path.write_text(
        json.dumps({"out": str(custom_dir), "filename": "E07-rig-armature.png", "rows": []}),
        encoding="utf-8",
    )

    seen_cmd = []

    def _fake_run(cmd, **kwargs):
        seen_cmd.append(cmd)
        expected_png.write_bytes(b"\x89PNG\r\n\x1a\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="SHEET_OK {}\n", stderr="")

    fake_py = tmp_path / "venv_python.exe"
    fake_py.write_bytes(b"stub")
    with mock.patch.dict(os.environ, {"ARMATURE_PYTHON": str(fake_py)}), mock.patch(
        "subprocess.run", side_effect=_fake_run
    ):
        res = rperf.maybe_compose_panels(str(panels_path), compose=True)

    assert res["composed"] is True
    assert res["sheet"] == os.path.abspath(str(expected_png))
    assert seen_cmd and seen_cmd[0][0] == str(fake_py)

    # Failure mentions --no-compose and ARMATURE_PYTHON
    def _fail_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="No module named PIL")

    with mock.patch("subprocess.run", side_effect=_fail_run):
        with pytest.raises(rperf.RenderGate, match="--no-compose") as exc_fail:
            rperf.maybe_compose_panels(str(panels_path), compose=True, python_exe=str(fake_py))
    assert "ARMATURE_PYTHON" in str(exc_fail.value)
    assert exc_fail.value.evidence["clause"] == "compose_panels_failed"

    # review_clip_next uses <venv-python>
    nxt = rperf.review_clip_next("/tmp/frames")
    assert nxt["next"].startswith("<venv-python> tools/make_review_clip.py ")


# ---- F-c862352d: CLI help wrapping, script names, <venv-python> docstrings, no ticket tags ----

def test_fc862352d_help_surfaces_clean_of_ticket_jargon_and_broken_wraps():
    # (1) 80-col help wrapping check on build_submit_payload.py and fetch_run.py
    rx_mid_flag = re.compile(r"--[a-z0-9-]+-\s*\n\s*[a-z0-9-]+")
    for script in ("tools/build_submit_payload.py", "tools/fetch_run.py"):
        proc = _run_tool_subprocess(script, ["--help"], extra_env={"COLUMNS": "80"})
        assert proc.returncode == 0
        assert rx_mid_flag.findall(proc.stdout) == [], (
            f"{script} wrapped a hyphenated flag across lines at 80 cols:\n{proc.stdout}"
        )

    # (2) Wrong script names fixed in the 4 named files
    expected_headers = {
        "tools/build_submit_payload.py": "<venv-python> tools/build_submit_payload.py",
        "tools/build_uploads_payload.py": "<venv-python> tools/build_uploads_payload.py",
        "tools/pack_pose_pack.py": "<venv-python> tools/pack_pose_pack.py",
        "tools/superseded/make_shot_spec.py": "<venv-python> tools/superseded/make_shot_spec.py",
    }
    for rel, needle in expected_headers.items():
        src = open(os.path.join(REPO_ROOT, *rel.split("/")), encoding="utf-8").read()
        assert needle in src, f"{rel} missing {needle!r}"

    # (3) No F-xxxxxxxx ticket IDs in ArgumentParser / add_argument help/description/epilog
    #     across all instruments-owned tools
    rx_ticket = re.compile(r"\bF-[0-9a-f]{8}\b")
    for name in OWNED_TOOL_NAMES:
        full = os.path.join(TOOLS_DIR, name)
        src = open(full, encoding="utf-8").read()
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = (
                    node.func.attr if isinstance(node.func, ast.Attribute)
                    else node.func.id if isinstance(node.func, ast.Name) else ""
                )
                if fn in ("ArgumentParser", "ContractParser", "add_parser", "add_argument"):
                    for kw in node.keywords:
                        if kw.arg in ("description", "epilog", "help"):
                            txt = ast.unparse(kw.value)
                            assert not rx_ticket.search(txt), (
                                f"{name}:{node.lineno} leaks ticket ID in {kw.arg}: {txt}"
                            )


# ---- F-f31fc12f: --help and -h exit 0 with lowercase usage: on all 8 hand-parsed CLIs ----

@pytest.mark.parametrize(
    "rel_script,expected_runner",
    [
        ("tools/stage_render.py", "blender -b -P tools/stage_render.py --"),
        ("tools/make_sheet.py", "<venv-python> tools/make_sheet.py"),
        ("tools/analyze_p3.py", "<venv-python> tools/analyze_p3.py"),
        ("tools/rig_sheet_compose.py", "<venv-python> tools/rig_sheet_compose.py"),
        ("tools/sheet_compose.py", "<venv-python> tools/sheet_compose.py"),
    ],
)
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_ff31fc12f_cpython_hand_parsed_tools_support_help(rel_script, expected_runner, flag):
    proc = _run_tool_subprocess(rel_script, [flag])
    assert proc.returncode == 0, f"{rel_script} {flag} exited {proc.returncode}: {proc.stdout}"
    assert proc.stdout.startswith("usage:"), proc.stdout
    assert expected_runner in proc.stdout


def test_ff31fc12f_make_sheet_help_wins_even_beside_dailies_manifest():
    proc = _run_tool_subprocess(
        "tools/make_sheet.py", ["--dailies-manifest=nonexistent.json", "--help"]
    )
    assert proc.returncode == 0
    assert proc.stdout.startswith("usage:")


@pytest.mark.parametrize("tool_name", ["probe_glb.py", "probe_subject.py", "rig_parts.py"])
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_ff31fc12f_blender_hand_parsed_tools_support_help(tool_name, flag):
    mod = load_tool(tool_name)
    parser_fn = getattr(mod, "parse_argv", None) or getattr(mod, "parse_args")
    out_buf = io.StringIO()
    with redirect_stdout(out_buf):
        with pytest.raises(SystemExit) as exc:
            parser_fn([flag])
    assert exc.value.code == 0
    txt = out_buf.getvalue()
    assert txt.startswith("usage:"), txt
    assert f"blender -b -P tools/{tool_name} --" in txt


def test_stage_c_new_clause_vocabulary_is_exercised():
    assert len(STAGE_C_NEW_CLAUSES) == 13
    assert all(re.match(r"^[a-z][a-z0-9_]*$", c) for c in STAGE_C_NEW_CLAUSES)
