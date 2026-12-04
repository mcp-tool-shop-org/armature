"""Wave 18 / v0.6.0 instruments tests — F-9cd64a37, F-f69b6d7c, F-71b3ce6d."""

from __future__ import annotations

import json
import os
import sys

import numpy as np
import pytest
from PIL import Image

from conftest import load_ok_payload
import _census_nodes as CN
import compare_runs as CR
import make_e08_sheet as ME08
import make_e13_sheet as ME13
import make_gate0_sheet as MG0
import make_sheet as MSH
import make_startframe_sheet as MSF
import measure_clip as MC
import stage_render as SR
from armature_core.errors import G1GeneratorLegality, SpecError
from fake_backend import make_spec


pytestmark = pytest.mark.usefixtures("sheet_fonts")


def _write_png_series(directory, n=4, size=(32, 24), base=(40, 60, 80)):
    directory.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        arr = np.full((size[1], size[0], 3), (base[0] + i * 15, base[1], base[2]), dtype=np.uint8)
        arr[i % size[1], (i * 3) % size[0]] = (240, 210, 40)
        Image.fromarray(arr).save(directory / f"{i:05d}.png")
    return directory


def _write_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# F-9cd64a37 — spend.prompt_id fallback, startframe diagnostics, dailies modes
# ---------------------------------------------------------------------------


def test_spend_prompt_id_fallback_across_all_four_gate0_sheets(tmp_path):
    sf_meta = {"experiment": "E11", "spend": {"prompt_id": "pid-spend-sf"}}
    sf_text = "\n".join(MSF.provenance_lines(sf_meta))
    assert "pid-spend-sf" in sf_text
    assert "pid-override" in "\n".join(MSF.provenance_lines(sf_meta, prompt_id="pid-override"))

    g0_meta = {"arm": "A1", "spend": {"prompt_id": "pid-spend-g0"}}
    g0_text = "\n".join(MG0.provenance_lines(g0_meta))
    assert "pid-spend-g0" in g0_text

    e08_rec = {"experiment": "E08", "spend": {"prompt_id": "pid-spend-e08"}}
    e08_text = "\n".join(ME08.provenance_lines(e08_rec, seeds_file="specs/E08-seeds.json"))
    assert "pid-spend-e08" in e08_text

    e13_payload = {"experiment": "E13", "arm": "A1", "tier": "wan2.7-r2v",
                   "seed": 2026081351, "spend": {"prompt_id": "pid-spend-e13"}, "payload": {}}
    e13_text = "\n".join(ME13.provenance_lines(e13_payload, None, "c" * 64, []))
    assert "pid-spend-e13" in e13_text

    # CLI fallback when --prompt-id is omitted for make_startframe_sheet.
    start = tmp_path / "start.png"
    Image.new("RGB", (64, 48), (30, 50, 70)).save(start)
    fdir = _write_png_series(tmp_path / "frames", n=3, size=(64, 48))
    meta_path = _write_json(tmp_path / "meta.json", sf_meta)
    out = tmp_path / "sf.png"
    assert MSF.main([f"--start={start}", f"--frames={fdir}", f"--meta={meta_path}",
                     f"--out={out}", "--at=0,1,2"]) == 0
    assert out.is_file()


def test_startframe_sheet_accepts_floor_tracking_smoothness_and_shot_with_fit(tmp_path):
    start = tmp_path / "start.png"
    Image.new("RGB", (128, 96), (25, 45, 65)).save(start)
    fdir = _write_png_series(tmp_path / "frames", n=3, size=(128, 96))
    meta = {
        "experiment": "E12", "route": "camera-i2v",
        "resolution": [128, 96], "length": 3, "fps": 16, "seed": 2026081232,
        "models": {"unet_high_noise": "high.safetensors"},
        "trajectory": {"steps": {"value": 20}},
        "start_image": {"server_name": "start.png", "fit": "native"},
        "payload_sha256": "a" * 64,
        "spend": {"prompt_id": "pid-e12-diag"},
    }
    meta_path = _write_json(tmp_path / "meta.json", meta)
    clip_path = _write_json(tmp_path / "clip.json", {
        "tool": "measure_clip",
        "arms": [{
            "n_frames": 3, "distinct": {"n_distinct": 3},
            "frame_deltas": {"stats": {"median": 2.5}},
            "luma": {"stats": {"median": 1.2}},
            "similarity_to_first": {"per_frame_correlation": [1.0, 0.9, 0.85]},
            "horizon": {"n_found": 3},
        }],
    })
    floor_path = _write_json(tmp_path / "floor.json", {
        "quantity": "fixed_seed_floor",
        "pairs": [{"bit_identical": False, "max_abs_diff": 4}],
        "window_source": {"early": "0-1", "late": "1-2"},
    })
    track_path = _write_json(tmp_path / "tracking.json", {"timing_correlation": 0.9123})
    smooth_path = _write_json(tmp_path / "smooth.json", {
        "tool": "measure_smoothness",
        "keypoints_whose_per_frame_median_ROSE": ["wrist.L"],
    })
    shot_path = _write_json(tmp_path / "shot.json", {
        "tool": "measure_shot",
        "label": "shot",
        "camera": {
            "n_pairs": 2, "n_fired": 2,
            "rot_err_deg": {"median": 0.4, "p90": 0.8},
            "gt_rot_span_deg": 30.0,
            "n_tdir_observable": 2, "n_rotation_only_t_unobservable": 0,
            "tdir_err_deg": {"median": 1.5},
        },
        "identity": {
            "n_frames": 3, "n_fired": 3, "model": "DINOv2-B/14",
            "score": {"median": 0.88},
            "floor_maxima": {"decoy": 0.21, "background": 0.14},
        },
    })

    out = tmp_path / "sf_diag.png"
    rc = MSF.main([
        f"--start={start}", f"--frames={fdir}", f"--meta={meta_path}",
        f"--out={out}", "--at=0,1,2", "--scale=0.5",
        f"--measurements={clip_path}",
        f"--floor={floor_path}",
        f"--tracking={track_path}",
        f"--smoothness={smooth_path}",
        f"--shot={shot_path}",
    ])
    assert rc == 0 and out.is_file()

    # Check Stage D non-clipping ink boundaries and camera-before-identity line ordering.
    from sheet_compose import diagnostic_lines, load_diagnostic_record
    diag = diagnostic_lines(
        load_diagnostic_record(str(shot_path)),
        load_diagnostic_record(str(floor_path)),
        load_diagnostic_record(str(track_path)),
        load_diagnostic_record(str(smooth_path)),
        labels=["shot", "floor", "tracking", "smoothness"],
    )
    lines = MSF.provenance_lines(
        meta,
        measurements={"frames": "3, 3 distinct", "d(frame) med": 2.5},
        diagnostics=diag,
    )
    cam_i = [i for i, ln in enumerate(lines) if ln.startswith("shot.camera")]
    id_i = [i for i, ln in enumerate(lines) if ln.startswith("shot.identity")]
    fl_i = [i for i, ln in enumerate(lines) if ln.startswith("floor.")]
    tr_i = [i for i, ln in enumerate(lines) if ln.startswith("tracking.")]
    sm_i = [i for i, ln in enumerate(lines) if ln.startswith("smoothness.")]
    assert cam_i and id_i and fl_i and tr_i and sm_i
    assert max(cam_i) < min(id_i) < min(fl_i)

    arr = np.asarray(Image.open(out).convert("RGB"))
    fg = arr != np.array(MSF.BG, dtype=np.uint8)
    ink_cols = np.where(fg.any(axis=(0, 2)))[0]
    ink_rows = np.where(fg.any(axis=(1, 2)))[0]
    assert int(ink_cols[-1]) < arr.shape[1] - 1
    assert int(ink_rows[-1]) < arr.shape[0] - 1


def test_dailies_manifest_startframe_and_e13_modes_offline(tmp_path, capsys):
    # (1) Reject unknown mode cleanly.
    bad_mode = _write_json(tmp_path / "bad_mode.json", {
        "mode": "unknown_sheet_mode",
        "frames_dir": str(tmp_path), "out_dir": str(tmp_path / "o"),
    })
    with pytest.raises(MSH.MakeSheetError) as ei_mode:
        MSH.load_dailies_manifest(str(bad_mode))
    assert ei_mode.value.evidence["clause"] == "unknown_mode"

    # (2) Missing startframe required keys refuses cleanly.
    miss_sf = _write_json(tmp_path / "miss_sf.json", {
        "mode": "startframe", "frames_dir": str(tmp_path), "out_dir": str(tmp_path / "o"),
    })
    with pytest.raises(MSH.MakeSheetError) as ei_miss:
        MSH.load_dailies_manifest(str(miss_sf))
    assert ei_miss.value.evidence["clause"] == "dailies_manifest_missing_keys"

    # (3) End-to-end startframe mode offline via --dailies-manifest.
    start = tmp_path / "sf_start.png"
    Image.new("RGB", (64, 48), (30, 50, 70)).save(start)
    sf_frames = _write_png_series(tmp_path / "sf_frames", n=3, size=(64, 48))
    sf_meta = _write_json(tmp_path / "sf_meta.json", {
        "experiment": "E11", "route": "no-control I2V",
        "spend": {"prompt_id": "pid-sf-dailies"},
    })
    sf_out = tmp_path / "sf_dailies"
    sf_man = _write_json(tmp_path / "sf_manifest.json", {
        "mode": "startframe",
        "start_frame": str(start),
        "frames_dir": str(sf_frames),
        "meta": str(sf_meta),
        "out_dir": str(sf_out),
        "frames": "0,1,2",
        "review_clip": False,
        "label": "E11-probe",
    })
    assert MSH.main([f"--dailies-manifest={sf_man}"]) == 0
    sf_ok = load_ok_payload(capsys.readouterr().out, "DAILIES_OK")
    assert sf_ok["mode"] == "startframe"
    assert os.path.isfile(sf_ok["products"]["startframe_sheet"])
    assert os.path.isfile(sf_ok["products"]["measure_clip"])
    assert os.path.isfile(sf_ok["products"]["startframe_sheet_measured"])

    # (4) End-to-end e13 mode offline via --dailies-manifest.
    e13_frames = _write_png_series(tmp_path / "e13_frames", n=3, size=(64, 36))
    _write_json(e13_frames / "frames.json", {
        "n_frames": 3, "distinct_frames": 3, "clip_bytes": 120,
        "clip_sha256": "c" * 64,
        "stream": {"width": 64, "height": 36, "fps": 16, "line": "stub"},
    })
    e13_payload = _write_json(tmp_path / "e13_payload.json", {
        "experiment": "E13", "arm": "A1", "tier": "wan2.7-r2v",
        "seed": 2026081351, "spend": {"prompt_id": "pid-e13-dailies"}, "payload": {},
    })
    ref_img = tmp_path / "e13_ref.png"
    Image.new("RGB", (32, 64), (100, 120, 140)).save(ref_img)
    e13_refs = _write_json(tmp_path / "e13_refs.json", {"views": [{
        "slot": "image1", "view": "turn_0", "azimuth_deg": 0,
        "composited": str(ref_img), "composited_sha256": "b" * 64,
    }]})
    e13_out = tmp_path / "e13_dailies"
    e13_man = _write_json(tmp_path / "e13_manifest.json", {
        "sheet": "e13",
        "arm": "A1",
        "seed": 2026081351,
        "frames_dir": str(e13_frames),
        "payload": str(e13_payload),
        "refs": str(e13_refs),
        "out_dir": str(e13_out),
        "sample": "0,1,2",
        "review_clip": False,
        "label": "E13-A1",
    })
    assert MSH.main([f"--dailies-manifest={e13_man}"]) == 0
    e13_ok = load_ok_payload(capsys.readouterr().out, "DAILIES_OK")
    assert e13_ok["mode"] == "e13"
    assert os.path.isfile(e13_ok["products"]["e13_sheet"])
    assert os.path.isfile(e13_ok["products"]["measure_clip"])
    assert os.path.isfile(e13_ok["products"]["e13_sheet_measured"])


# ---------------------------------------------------------------------------
# F-f69b6d7c — stage_render --dry-run offline preflight
# ---------------------------------------------------------------------------


def test_stage_render_dry_run_validates_without_bpy_or_creating_out(tmp_path, capsys):
    assert "dry-run" in SR.OPTIONAL_FLAGS
    assert "dry-run" in SR.KNOWN_FLAGS

    spec = make_spec(tmp_path)
    spec_path = _write_json(tmp_path / "spec.json", spec)
    alt_asset = tmp_path / "override.glb"
    alt_asset.write_bytes(b"glTF\x02\x00\x00\x00override")
    out_dir = tmp_path / "never_created_run"

    had_bpy = "bpy" in sys.modules
    rc = SR.main([
        f"--spec={spec_path}",
        f"--out={out_dir}",
        f"--asset={alt_asset}",
        "--dry-run",
    ])
    assert rc == 0
    assert not out_dir.exists()
    if not had_bpy:
        assert "bpy" not in sys.modules

    ok = load_ok_payload(capsys.readouterr().out, "STAGE_RENDER_OK")
    assert ok["dry_run"] is True
    assert ok["frames"] == 9
    assert ok["asset"] == os.path.abspath(str(alt_asset))
    assert ok["channels"] == [
        "depth_perframe", "depth_pershot", "p3_diff", "normal", "mask", "edge"
    ]

    # Invalid asset raises asset_missing before creating --out.
    with pytest.raises(SpecError) as ei_asset:
        SR.main([
            f"--spec={spec_path}", f"--out={out_dir}",
            f"--asset={tmp_path / 'missing.glb'}", "--dry-run",
        ])
    assert ei_asset.value.evidence["clause"] == "asset_missing"
    assert not out_dir.exists()

    # Invalid generator width still trips G1 in --dry-run.
    illegal_spec = make_spec(tmp_path, width=1020)
    illegal_path = _write_json(tmp_path / "illegal.json", illegal_spec)
    with pytest.raises(G1GeneratorLegality, match=r"\[G1\]") as ei_g1:
        SR.main([f"--spec={illegal_path}", f"--out={out_dir}", "--dry-run"])
    assert "wan-vace" in str(ei_g1.value)
    assert not out_dir.exists()

    # Invalid boolean --dry-run value fails cleanly.
    with pytest.raises(SpecError) as ei_bool:
        SR.main([f"--spec={spec_path}", f"--out={out_dir}", "--dry-run=maybe"])
    assert ei_bool.value.evidence["clause"] == "spec_value_wrong_type"


def test_stage_render_dry_run_reverted_red():
    decoy_optional = ("asset",)
    assert "dry-run" not in decoy_optional
    assert "dry-run" in SR.OPTIONAL_FLAGS


# ---------------------------------------------------------------------------
# F-71b3ce6d — measure_clip multi-arm / overwrite + compare_runs --channel
# ---------------------------------------------------------------------------


def test_measure_clip_multi_arm_and_overwrite_guard(tmp_path, capsys):
    d1 = _write_png_series(tmp_path / "a1", n=3, base=(20, 40, 60))
    d2 = _write_png_series(tmp_path / "a2", n=3, base=(40, 60, 80))
    d3 = _write_png_series(tmp_path / "a3", n=3, base=(60, 80, 100))
    out = tmp_path / "multi.json"

    # Pure --arm repeatable execution (no --frames required).
    assert MC.main([
        f"--arm=A1:{d1}", f"--arm=A2:{d2}", f"--arm=A3:{d3}", f"--out={out}",
    ]) == 0
    ok = load_ok_payload(capsys.readouterr().out, "MEASURE_CLIP_OK")
    assert set(ok["summary"]) == {"A1", "A2", "A3"}
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert [arm["label"] for arm in rec["arms"]] == ["A1", "A2", "A3"]
    assert set(rec["source"]["arms"]) == {"A1", "A2", "A3"}

    # Re-run without --overwrite refuses output_already_exists and preserves bytes.
    before = out.read_bytes()
    with pytest.raises(MC.ClipMeasureError) as ei_ow:
        MC.main([f"--arm=A1:{d1}", f"--out={out}"])
    assert ei_ow.value.evidence["clause"] == "output_already_exists"
    assert out.read_bytes() == before

    # --overwrite allows replacing and preserves --frames as arms[0] with --arm after it.
    assert MC.main([
        f"--frames={d1}", "--label=base", f"--arm=alt:{d2}", f"--out={out}", "--overwrite",
    ]) == 0
    capsys.readouterr()
    updated = json.loads(out.read_text(encoding="utf-8"))
    assert [arm["label"] for arm in updated["arms"]] == ["base", "alt"]

    # Missing both --frames and --arm fails cleanly.
    with pytest.raises(MC.ClipMeasureError) as ei_req:
        MC.main([f"--out={tmp_path / 'none.json'}"])
    assert ei_req.value.evidence["clause"] == "missing_required"


def test_compare_runs_channel_filter_skips_unrequested_channels(tmp_path, capsys):
    run_a = tmp_path / "run_a"
    run_b = tmp_path / "run_b"
    _write_png_series(run_a / "mask", n=2, base=(10, 10, 10))
    _write_png_series(run_b / "mask", n=2, base=(10, 10, 10))
    # Unrequested shared `depth` channel has incompatible frame counts; if decoded,
    # compare_channel would raise frame_names_disagree.
    _write_png_series(run_a / "depth", n=3, base=(20, 20, 20))
    _write_png_series(run_b / "depth", n=1, base=(20, 20, 20))

    out_json = tmp_path / "compare_mask.json"
    rc = CR.main([
        f"--a={run_a}", f"--b={run_b}", "--mode=channels",
        "--channel=mask", f"--out={out_json}",
    ])
    assert rc == 0
    ok = load_ok_payload(capsys.readouterr().out, "COMPARE_RUNS_OK")
    assert ok["channels_compared"] == ["mask"]
    doc = json.loads(out_json.read_text(encoding="utf-8"))
    assert list(doc["channels"]) == ["mask"]

    # Unknown requested channel refuses cleanly above any file write.
    missing_out = tmp_path / "should_not_exist.json"
    with pytest.raises(CR.CompareError) as ei_unk:
        CR.main([
            f"--a={run_a}", f"--b={run_b}", "--mode=channels",
            "--channel=nonexistent", f"--out={missing_out}",
        ])
    assert ei_unk.value.evidence["clause"] == "sheet_unknown_channel"
    assert not missing_out.exists()


def test_measure_clip_and_compare_runs_reverted_red():
    mc_flags = CN.flag_names(CN.read_source("measure_clip.py"), func="main")
    assert "--arm" in mc_flags
    assert "--overwrite" in mc_flags
    import inspect
    assert "channel" in inspect.signature(CR.compare_runs).parameters
