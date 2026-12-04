"""Wave 15 Stage D — instruments domain visual/CLI text-fit & composition regressions.

Covers all 9 approved Stage D findings:
  - F-0246cd9e: make_lift_sheet & make_identity_sheet TrueType font + footer/title/column fit
  - F-027bd495: sheet_compose & rig_sheet_compose per-panel column stride for long labels
  - F-03304776: make_thesis_sheet TrueType font + measured provenance width/height
  - F-3a4f46bf: measure_floor THE SHAPE + P1 clause A aligned columns without truncation
  - F-453584b7: make_startframe_sheet measured title/headings/captions/provenance + height LABEL_H
  - F-55855acd: make_pick_sheet widened tile column stride + measured title/provenance width
  - F-6797ce27: measure_floor.build_floor_sheet, compare_runs.write_diff_sheet, make_e08_sheet fit
  - F-6a5c369a: make_sheet TrueType font + header/p3_diff column fit + derived heights
  - F-aee566dd: make_overlay_sheet & make_zoom_sheet prepended header bars + crisp/unclipped labels
"""

from __future__ import annotations

import json
import math
import os
import re
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
TOOLS = os.path.join(REPO, "tools")

if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)

import compare_runs as CR  # noqa: E402
import make_e08_sheet as M8  # noqa: E402
import make_identity_sheet as MIS  # noqa: E402
import make_lift_sheet as MLS  # noqa: E402
import make_overlay_sheet as MOS  # noqa: E402
import make_pick_sheet as MPS  # noqa: E402
import make_sheet as MSH  # noqa: E402
import make_startframe_sheet as MSF  # noqa: E402
import make_thesis_sheet as MTS  # noqa: E402
import make_zoom_sheet as MZS  # noqa: E402
import measure_floor as MF  # noqa: E402
import rig_sheet_compose as RSC  # noqa: E402
import sheet_compose as SC  # noqa: E402
from conftest import load_ok_payload, pil_has_a_scalable_font, sheet_font  # noqa: E402

pytestmark = [
    pytest.mark.skipif(
        not pil_has_a_scalable_font(),
        reason="this Pillow cannot produce a scalable font at all",
    ),
]


def _save_rgb(path, size, color=(60, 70, 80)):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return str(path)


def _ink_cols(img, bg):
    arr = np.asarray(img.convert("RGB"))
    ink = np.any(arr != np.array(bg, dtype=np.uint8), axis=2)
    return np.where(ink.any(axis=0))[0]


def _ink_rows(img, bg):
    arr = np.asarray(img.convert("RGB"))
    ink = np.any(arr != np.array(bg, dtype=np.uint8), axis=2)
    return np.where(ink.any(axis=1))[0]


# --------------------------------------------------------------------------- F-0246cd9e


def test_f0246cd9e_lift_sheet_fits_footer_headings_and_vertical_spacing(tmp_path, capsys):
    src = tmp_path / "src"
    lif = tmp_path / "lif"
    src.mkdir()
    lif.mkdir()
    bg_plate = Image.new("RGB", (128, 96), (12, 12, 14))
    for i in (0, 1):
        im = bg_plate.copy()
        im.paste(Image.new("RGB", (24, 32), (200, 120, 40)), (50, 30))
        im.save(src / f"{i:05d}.png")
        im.save(lif / f"{i:05d}.png")
    bg_plate.save(lif / "empty_plate.png")
    det = tmp_path / "det.json"
    det.write_text(json.dumps({
        "rows": [{"frame": i, "file": f"{i:05d}.png", "fired": False,
                  "image": [], "visibility": []} for i in (0, 1)],
    }), encoding="utf-8")
    out = tmp_path / "lift.png"

    rc = MLS.main([
        f"--source={src}",
        f"--detection={det}",
        f"--lifted={lif}",
        f"--out={out}",
        "--frames=0,1",
        "--tile-h=60",
        "--source-uncropped",
        "--source-camera=frontal_generated_donor_cam",
        "--lifted-camera=banked_three_quarter_az225_elev06_rig_camera",
    ])
    assert rc == 0
    stdout = capsys.readouterr().out
    payload = load_ok_payload(stdout, "MAKE_LIFT_SHEET_OK")
    assert payload["frames"] == [0, 1]

    sheet = Image.open(out)
    cols = _ink_cols(sheet, MLS.BG)
    rows = _ink_rows(sheet, MLS.BG)
    assert cols.size and rows.size
    assert int(cols[-1]) < sheet.width - 1, "rightmost text/ink clipped at right edge"
    assert int(rows[-1]) < sheet.height - 1, "footer clipped at bottom edge"
    # Vertical spacing >= MARGIN above footer (blank BG band between last frame label and footer).
    arr = np.asarray(sheet.convert("RGB"))
    is_bg_row = ~np.any(arr != np.array(MLS.BG, dtype=np.uint8), axis=(1, 2))
    f_hdr = sheet_font("arial.ttf", 15)
    f_body = sheet_font("arial.ttf", 13)
    hdr_h = max(MLS.LABEL_H, SC.text_line_height(f_hdr, pad=6))
    row_lbl_h = max(MLS.LABEL_H, SC.text_line_height(f_body, pad=6))
    rows_end_y = MLS.MARGIN + hdr_h + 2 * (60 + row_lbl_h + MLS.MARGIN)
    footer_y = rows_end_y + MLS.MARGIN
    # Last row's label ('frame 001') sits above rows_end_y - MARGIN; band up to footer_y is pure BG.
    gap_band = is_bg_row[rows_end_y - MLS.MARGIN:footer_y]
    assert gap_band.all(), "expected >= 2*MARGIN blank rows between frame 001 label and footer"
    assert len(gap_band) >= MLS.MARGIN
    assert not is_bg_row[footer_y:].all(), "footer block is empty"


def test_f0246cd9e_identity_sheet_fits_long_row_title_and_plate_captions(tmp_path):
    run_dir = tmp_path / "run"
    n_dir = run_dir / "normal"
    n_dir.mkdir(parents=True)
    for i in (0, 1):
        _save_rgb(n_dir / f"{i:05d}.png", (48, 48), (40 + i * 20, 80, 100))
    p1 = _save_rgb(tmp_path / "very_long_candidate_reference_plate_alpha_v12.png", (48, 48), (90, 40, 40))
    p2 = _save_rgb(tmp_path / "very_long_candidate_reference_plate_beta_v12.png", (48, 48), (40, 90, 40))

    sheet = MIS.build(str(run_dir), [p1, p2], [0, 1], tile_h=40)
    f_title = sheet_font("arial.ttf", 15)
    f_label = sheet_font("arial.ttf", 13)
    cap1 = f"{os.path.basename(p1)}  48x48 @0.83x"
    cap2 = f"{os.path.basename(p2)}  48x48 @0.83x"
    need_cap1 = math.ceil(SC.max_text_width([(cap1, f_label)]))
    need_cap2 = math.ceil(SC.max_text_width([(cap2, f_label)]))
    row_title = "CANDIDATE REFERENCE PLATES  -  is this the same man?"
    need_title = math.ceil(SC.max_text_width([(row_title, f_title)]))

    assert sheet.width >= max(
        MIS.MARGIN + need_cap1 + MIS.MARGIN + need_cap2 + MIS.MARGIN,
        MIS.MARGIN + need_title + MIS.MARGIN,
    )
    cols = _ink_cols(sheet, MIS.BG)
    assert int(cols[-1]) < sheet.width - 1
    # Ensure a clear BG gutter separates plate 1's caption from plate 2's column start.
    col2_x = MIS.MARGIN + max(40, need_cap1) + MIS.MARGIN
    arr = np.asarray(sheet.convert("RGB"))
    caption_y0 = MIS.MARGIN + SC.text_line_height(f_title, pad=6) + 40
    gutter_band = arr[caption_y0:caption_y0 + 20, col2_x - MIS.MARGIN + 1:col2_x, :]
    assert not np.any(gutter_band != np.array(MIS.BG, dtype=np.uint8)), (
        "plate 1 caption overflowed into plate 2 column gutter"
    )


# --------------------------------------------------------------------------- F-027bd495


def test_f027bd495_sheet_compose_widens_column_stride_without_resampling(tmp_path, monkeypatch):
    p0 = _save_rgb(tmp_path / "p0.png", (240, 80), (90, 90, 90))
    p1 = _save_rgb(tmp_path / "p1.png", (240, 80), (90, 90, 90))
    lab0 = "ALPHA_0123456789_MEASUREMENT_WIDE_CAPTION"
    lab1 = "BETA_0123456789_MEASUREMENT_WIDE_CAPTION"
    spec = {
        "title": "t",
        "subtitle": "",
        "out": str(tmp_path),
        "filename": "out.png",
        "rows": [{"title": "r", "panels": [
            {"body": p0, "label": lab0},
            {"body": p1, "label": lab1},
        ]}],
    }
    spec_path = tmp_path / "panels.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["sheet_compose", str(spec_path)])
    SC.main()

    sheet = Image.open(tmp_path / "out.png")
    f_lab = sheet_font("arial.ttf", 26)
    lw0 = math.ceil(SC.max_text_width([(lab0, f_lab)]))
    lw1 = math.ceil(SC.max_text_width([(lab1, f_lab)]))
    stride0 = SC.panel_col_stride(240, lab0, f_lab, pad=SC.PAD)
    assert stride0 > 240 + SC.PAD
    assert sheet.width >= SC.PAD + stride0 + lw1 + 6 + SC.PAD
    # Clean BG gutter between label 0 ink end and panel 1 label start.
    arr = np.asarray(sheet.convert("RGB"))
    lbl_y = SC.TITLE_H + SC.ROW_TITLE_H + 80 + 10
    panel1_x = SC.PAD + stride0
    gutter = arr[lbl_y:lbl_y + 34, SC.PAD + 6 + lw0 + 1:panel1_x + 5, :]
    assert not np.any(gutter != np.array(SC.BG, dtype=np.uint8)), (
        "panel 0 label collided toward panel 1 label"
    )

    # Short-label invariant: preserves exact PAD + sum(im.width + PAD).
    short_spec = {
        "title": "t", "subtitle": "", "out": str(tmp_path), "filename": "short.png",
        "rows": [{"title": "r", "panels": [
            {"body": _save_rgb(tmp_path / "s0.png", (120, 80)), "label": "a"},
            {"body": _save_rgb(tmp_path / "s1.png", (120, 80)), "label": "b"},
        ]}],
    }
    short_path = tmp_path / "short.json"
    short_path.write_text(json.dumps(short_spec), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["sheet_compose", str(short_path)])
    SC.main()
    short_sheet = Image.open(tmp_path / "short.png")
    assert short_sheet.width == SC.PAD + 2 * (120 + SC.PAD)


def test_f027bd495_rig_sheet_compose_widens_column_stride_for_long_labels(tmp_path, monkeypatch):
    body = _save_rgb(tmp_path / "body.png", (80, 80), (80, 80, 80))
    bones = _save_rgb(tmp_path / "bones.png", (80, 80), (80, 80, 80))
    out_dir = tmp_path / "rigout"
    v0_label = "FRONT_LONG_CAPTION_0123456789_ABCDEFGHIJ"
    spec = {
        "geometry": {"pad": 26, "label_h": 54, "title_h": 150, "probe_frames": 33},
        "views": [["front", 0, v0_label], ["side", 90, "SIDE_LABEL"]],
        "full": {"front": [body, bones], "side": [body, bones]},
        "arc": {"1": body, "33": body},
        "insets": {"elbow.L": [body, bones]},
        "joint_order": ["elbow.L"],
        "side": "left",
        "probe": {"which_arm_is_on_plus_x": "left", "frames": 33, "fps": 16,
                  "start_deg": 0.0, "end_deg": 90.0, "axis": "Y", "sign": 1},
        "out": str(out_dir),
    }
    p = tmp_path / "panels.json"
    p.write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["rig_sheet_compose", str(p)])
    RSC.main()

    sheet = Image.open(out_dir / "E07-rig-sheet.png")
    f_lab = sheet_font("arial.ttf", 26)
    lw0 = math.ceil(SC.max_text_width([(v0_label, f_lab)]))
    stride0 = SC.panel_col_stride(80, v0_label, f_lab, pad=26)
    assert sheet.width >= 26 + stride0 + 80 + 26
    arr = np.asarray(sheet.convert("RGB"))
    lbl_y = 150 + 44 + 80 + 10
    panel1_x = 26 + stride0
    gutter = arr[lbl_y:lbl_y + 34, 26 + 6 + lw0 + 1:panel1_x + 5, :]
    assert not np.any(gutter != np.array(RSC.BG, dtype=np.uint8)), (
        "rig_sheet_compose panel 0 label collided into panel 1 label"
    )


# --------------------------------------------------------------------------- F-03304776


def test_f03304776_thesis_sheet_provenance_fits_width_and_height(tmp_path):
    ctl = tmp_path / "ctl"
    arm = tmp_path / "arm"
    ctl.mkdir()
    arm.mkdir()
    for i in (0, 1):
        _save_rgb(ctl / f"{i:05d}.png", (64, 36), (30, 30, 30))
        _save_rgb(arm / f"{i:05d}.png", (64, 36), (120, 60, 60))
    ref = _save_rgb(tmp_path / "ref.png", (64, 36), (200, 30, 200))
    meta = {
        "experiment": "E99", "arm": "A1", "prompt_id": "pid-very-long-1234567890",
        "models": {
            "unet": "very_long_wan_vace_14b_high_noise_fp16_model.safetensors",
            "clip": "umt5_xxl_fp16.safetensors",
            "vae": "wan_vae.safetensors",
        },
        "resolution": [832, 480], "length": 65, "fps": 16, "seed": 2026081231,
        "sampler_name": "res_multistep_custom_long", "scheduler": "beta",
        "steps": 30, "cfg": 6.0, "payload_sha256": "a" * 64,
        "control": {"bridge": "pose", "normalization": "unit", "polarity": "wob",
                    "distinct_images": 65, "total_images": 65,
                    "bridge_fidelity": "out = src"},
        "reference_image": {"path": "ref.png", "sha256": "b" * 64},
        "gate_L": {"verdict": "PASS - 65 is 4n+1"},
        "gate_S": "registered-and-verified-clean",
        "gate_R": "PASS",
    }
    meta_path = tmp_path / "meta.json"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    out_meta = tmp_path / "thesis_meta.png"
    MTS.main([
        f"--control={ctl}", f"--arms=A1:{arm}", f"--reference={ref}",
        f"--meta={meta_path}", f"--out={out_meta}", "--frames=0,1",
        "--tile-height=120",
    ])
    sheet = Image.open(out_meta)
    from make_gate0_sheet import provenance_lines as g0_prov
    prov = g0_prov(meta)
    assert sheet.height >= MTS.HDR + MTS.LABEL_H + 15 * len(prov) + MTS.MARGIN
    cols = _ink_cols(sheet, MTS.BG)
    rows = _ink_rows(sheet, MTS.BG)
    assert int(cols[-1]) < sheet.width - 1, "provenance clipped on right edge"
    assert int(rows[-1]) < sheet.height - 1, "provenance tail clipped at bottom edge"

    # No-meta keeps tile-rows height untouched.
    out_plain = tmp_path / "thesis_plain.png"
    MTS.main([
        f"--control={ctl}", f"--arms=A1:{arm}", f"--reference={ref}",
        f"--out={out_plain}", "--frames=0,1", "--tile-height=120",
    ])
    plain = Image.open(out_plain)
    assert plain.height == MTS.HDR + 2 * (MTS.LABEL_H + 120 + MTS.LABEL_H + MTS.MARGIN) + MTS.MARGIN


# --------------------------------------------------------------------------- F-3a4f46bf


def test_f3a4f46bf_measure_floor_cli_tables_align_for_long_pair_keys(tmp_path, capsys):
    for name, val in (("run_alpha", 10), ("run_beta", 25), ("short", 30)):
        d = tmp_path / name / "lossless"
        d.mkdir(parents=True)
        for i in range(6):
            _save_rgb(d / f"{i:05d}.png", (8, 8), (val + i, val, val))
    out = tmp_path / "floor.json"
    MF.main([
        "--runs=run_alpha,run_beta,short",
        f"--root={tmp_path}",
        "--early=0-1",
        "--late=4-5",
        f"--out={out}",
    ])
    printed = capsys.readouterr().out
    lines = printed.splitlines()

    # P1 clause A aligns `frames identical:` column across pairs of different lengths.
    p1_lines = [ln for ln in lines if "frames identical:" in ln]
    assert len(p1_lines) == 3
    p1_cols = {ln.index("frames identical:") for ln in p1_lines}
    assert len(p1_cols) == 1, p1_lines

    # THE SHAPE keeps full pair names (no 12-char truncation) and aligns every frame column.
    hdr_idx = next(i for i, ln in enumerate(lines) if re.match(r"^frame\s*:", ln.strip()))
    hdr = lines[hdr_idx]
    row = lines[hdr_idx + 1]
    assert "run_alpha|run_beta" in row, row
    assert hdr.index(":") == row.index(":"), (hdr, row)
    assert len(hdr) == len(row), (hdr, row)
    # Column 0..5 token end positions align identically between header and data row.
    hdr_tail = hdr.split(": ", 1)[1]
    row_tail = row.split(": ", 1)[1]
    assert [m.end() for m in re.finditer(r"\S+", hdr_tail)] == [
        m.end() for m in re.finditer(r"\S+", row_tail)
    ], (hdr_tail, row_tail)


# --------------------------------------------------------------------------- F-453584b7


def test_f453584b7_startframe_sheet_fits_provenance_headings_and_captions(tmp_path):
    start = _save_rgb(tmp_path / "start_very_long_frame_filename_v01.png", (832, 480), (40, 80, 120))
    fdir = tmp_path / "frames"
    fdir.mkdir()
    frame_paths = [
        _save_rgb(fdir / f"{i:05d}.png", (832, 480), (50 + i * 10, 60, 70))
        for i in range(4)
    ]
    meta = {
        "experiment": "E99", "route": "no-control I2V",
        "resolution": [832, 480], "length": 65, "fps": 16, "seed": 2026081231,
        "models": {
            "unet_high_noise": "wan22_i2v_14b_very_long_high_noise_fp16_model.safetensors",
            "unet_low_noise": "wan22_i2v_14b_low.safetensors",
            "clip": "umt5_xxl.safetensors", "vae": "wan_vae.safetensors", "loras": [],
        },
        "trajectory": {
            "steps": {"value": 20}, "split_step": {"value": 10},
            "cfg": {"value": 3.5}, "shift": {"value": 8.0},
            "sampler_name": {"value": "euler"}, "scheduler": {"value": "simple"},
        },
        "start_image": {"server_name": "start.png", "fit": "native"},
        "payload_sha256": "d" * 64,
        "gate_PIN": {"verdict": "pinned"}, "gate_S": {"verdict": "registered"},
        "gate_L": {"verdict": "PASS"}, "gate_ROUTE_built": {"verdict": "clean"},
    }
    captions = {0: "very_long_caption_column_zero_0123456789", 1: "short_1", 2: "short_2"}
    sheet = MSF.build(
        start, frame_paths, [0, 1, 2], meta,
        prompt_id="prompt-id-0123456789", captions=captions, scale=0.25,
    )

    lines = MSF.provenance_lines(meta, prompt_id="prompt-id-0123456789")
    assert sheet.height >= MSF.HDR_H + MSF.MARGIN + MSF.LABEL_H + len(lines) * MSF.LINE_H + MSF.MARGIN
    cols = _ink_cols(sheet, MSF.BG)
    rows = _ink_rows(sheet, MSF.BG)
    assert int(cols[-1]) < sheet.width - 1, "startframe provenance/title clipped on right"
    assert int(rows[-1]) < sheet.height - 1, "bottom provenance line sliced off"

    # START FRAME subheading must not touch OUTPUT subheading.
    f_body = sheet_font("arial.ttf", 13)
    start_hdr = "START FRAME  (the GLB, staged and rendered - the only image conditioning)"
    start_cap = os.path.basename(start)
    start_col_w = max(round(832 * 0.25), math.ceil(SC.max_text_width([(start_hdr, f_body), (start_cap, f_body)])))
    gx = MSF.MARGIN + start_col_w + MSF.MARGIN
    arr = np.asarray(sheet.convert("RGB"))
    y0 = MSF.HDR_H + MSF.MARGIN
    heading_gutter = arr[y0:y0 + MSF.LABEL_H, gx - MSF.MARGIN + 1:gx, :]
    assert not np.any(heading_gutter != np.array(MSF.BG, dtype=np.uint8)), (
        "START FRAME heading collided with OUTPUT heading"
    )
    # Bottom provenance line ('verify_topology') must have ink above bottom margin.
    last_line_top = y0 + MSF.LABEL_H + (len(lines) - 1) * MSF.LINE_H
    assert np.any(arr[last_line_top:last_line_top + MSF.LINE_H] != np.array(MSF.BG, dtype=np.uint8))


# --------------------------------------------------------------------------- F-55855acd


def test_f55855acd_pick_sheet_widens_columns_and_provenance_at_small_scale(tmp_path):
    fdir = tmp_path / "lossless"
    fdir.mkdir()
    rng = np.random.default_rng(1)
    for i in range(4):
        arr = rng.integers(0, 256, (480, 832, 3), dtype=np.uint8)
        Image.fromarray(arr).save(fdir / f"{i:05d}.png")
    rec_path = tmp_path / "src_rec.json"
    long_pid = "ecedbe1c-8658-4119-8151-cfa693db1c50-extra-long-prompt-identifier"
    rec_path.write_text(json.dumps({"prompt_id": long_pid, "seed": 2026081231}), encoding="utf-8")
    out = tmp_path / "pick.png"

    MPS.main([
        f"--frames={fdir}",
        "--at=0,1,2",
        "--target=1024x576",
        "--visible-rows=0,182",
        "--scale=0.25",
        f"--source-record={rec_path}",
        "--title=GATE PLATE - very long custom pick sheet title that exceeds narrow grid",
        f"--out={out}",
    ])
    sheet = Image.open(out)
    # At scale=0.25, tw=208, while metrics caption is wider -> columns must widen past 3*(208+10)+400.
    f_body = sheet_font("arial.ttf", 13)
    rec = json.loads((tmp_path / "pick.json").read_text(encoding="utf-8"))
    prov_w = math.ceil(SC.max_text_width([(ln, f_body) for ln in MPS.provenance_lines(rec) if ln]))
    assert sheet.width >= MPS.MARGIN + 3 * (208 + MPS.MARGIN) + MPS.MARGIN + prov_w + MPS.MARGIN
    cols = _ink_cols(sheet, MPS.BG)
    assert int(cols[-1]) < sheet.width - 1, "pick sheet clipped long prompt_id or title on right"


# --------------------------------------------------------------------------- F-6797ce27


def test_f6797ce27_floor_diff_and_e08_text_fit(tmp_path):
    # (1) measure_floor.build_floor_sheet: fits full rendered header & long run names.
    r1 = "run_with_a_very_long_experiment_label_alpha"
    r2 = "run_with_a_very_long_experiment_label_beta"
    for r, col in ((r1, (20, 40, 60)), (r2, (20, 40, 60))):
        d = tmp_path / "floor_root" / r / "lossless"
        d.mkdir(parents=True)
        for i in range(4):
            _save_rgb(d / f"{i:05d}.png", (16, 16), col)
    floor_rec = {
        "mode": "fixed-seed", "quantity": "fixed_seed_floor",
        "runs": [r1, r2], "n_frames": 4,
        "window_source": {"early": "derived", "late": "derived"},
        "early_window": [0], "late_window": [3],
        "pairs": {f"{r1}|{r2}": [{"identical": True} for _ in range(4)]},
    }
    fsheet = MF.build_floor_sheet(floor_rec, str(tmp_path / "floor_root"), [0, 2], tile_h=24)
    f_hdr = sheet_font("arial.ttf", 15)
    f_body = sheet_font("arial.ttf", 13)
    full_hdr = f"FLOOR SHEET  fixed_seed_floor  ·  2 runs  ·  frames 0,2"
    assert fsheet.width >= 2 * MF._SHEET_MARGIN + math.ceil(SC.max_text_width([(full_hdr, f_hdr)]))
    assert fsheet.width >= (
        MF._SHEET_MARGIN
        + math.ceil(SC.max_text_width([(r1, f_body)])) + MF._SHEET_MARGIN
        + math.ceil(SC.max_text_width([(r2, f_body)])) + MF._SHEET_MARGIN
    )
    assert int(_ink_cols(fsheet, MF._SHEET_BG)[-1]) < fsheet.width - 1

    # (2) compare_runs.write_diff_sheet: small 8x8 tiles widen for TrueType caption.
    dir_a = tmp_path / "cmp" / "a"
    dir_b = tmp_path / "cmp" / "b"
    _save_rgb(dir_a / "00000.png", (8, 8), (10, 10, 10))
    _save_rgb(dir_b / "00000.png", (8, 8), (20, 30, 40))
    rep = CR.compare_frames(str(dir_a), str(dir_b))
    diff_png = tmp_path / "diff.png"
    CR.write_diff_sheet(str(dir_a), str(dir_b), rep, str(diff_png), mode="frames", k=1)
    dsheet = Image.open(diff_png)
    cap_txt = "00000.png  max|d|=30  scale=8.500"
    assert dsheet.width >= 16 + math.ceil(SC.max_text_width([(cap_txt, f_body)])) + 8
    assert int(_ink_cols(dsheet, (12, 12, 14))[-1]) < dsheet.width - 1

    # (3) make_e08_sheet: ellipsizes overflowing previz-label and wraps long provenance lines.
    tile = np.full((60, M8.TILE_W, 3), 50, dtype=np.uint8)
    long_lbl = "f0  " + "very_long_previz_label_segment_" * 4
    labelled = M8.label(tile, long_lbl, cv2)
    assert labelled.shape == tile.shape
    ell = M8._ellipsize_cv(long_lbl, cv2, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1, M8.TILE_W - 12)
    assert ell.endswith("...")
    assert cv2.getTextSize(ell, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)[0][0] <= M8.TILE_W - 12

    for dname in ("previz", "sticks", "painted"):
        _save_rgb(tmp_path / "e08" / dname / "00000.png", (64, 48), (40, 60, 80))
    ref_p = _save_rgb(tmp_path / "e08" / "ref.png", (64, 48), (90, 40, 40))
    prov_p = tmp_path / "e08" / "prov.json"
    prov_p.write_text(json.dumps({
        "experiment": "E08", "resolution": [64, 48], "length": 5, "fps": 16, "seed": 1,
        "models": {}, "sampler": {}, "payload_sha256": "0" * 64,
        "gate_ROUTE_built": {
            "verdict": "WAIVED " + "very_long_component_name " * 14,
            "seed_clause_verdict": "PINNED",
        },
    }), encoding="utf-8")
    e08_out = tmp_path / "e08" / "sheet.png"
    M8.main([
        f"--previz={tmp_path / 'e08' / 'previz'}",
        f"--sticks={tmp_path / 'e08' / 'sticks'}",
        f"--painted={tmp_path / 'e08' / 'painted'}",
        f"--reference={ref_p}",
        f"--provenance={prov_p}",
        f"--out={e08_out}",
        "--frames=0",
        "--prompt-id=pid",
        "--seeds-file=seeds.json",
        f"--previz-label={'long_previz_label_' * 5}",
    ])
    e08_img = Image.open(e08_out)
    raw_lines = M8.provenance_lines(json.loads(prov_p.read_text(encoding="utf-8")),
                                    prompt_id="pid", seeds_file="seeds.json")
    assert e08_img.height > (312 + 26 * len(raw_lines) + 24), "long provenance line did not wrap"


# --------------------------------------------------------------------------- F-6a5c369a


def test_f6a5c369a_make_sheet_widens_for_header_and_p3_diff_captions(tmp_path):
    run = tmp_path / "run"
    for ch in ("normal", "p3_diff"):
        (run / ch).mkdir(parents=True)
        _save_rgb(run / ch / "00000.png", (200, 200), (60, 70, 80))
    manifest = {
        "frame_count": 1,
        "channel_dirs": ["normal", "p3_diff"],
        "spec": {"name": "subject_hero_v01", "render": {"engine": "BLENDER_EEVEE_NEXT", "samples": 64}},
        "asset": {"path": "assets/very_long_hero_rigged_asset.glb", "sha256": "ab" * 32},
        "resolution": [1920, 1080],
        "generator_profile": {"name": "wan22_i2v_profile", "dim_divisor": 16, "frame_form": "4n+1"},
        "provenance": {"version": "5.2.0"},
        "gates": {
            "G1": {"verdict": "PASS"}, "G2": {"verdict": "PASS"},
            "G4": {"verdict": "PASS", "max_delta_px": 0}, "G5": {"verdict": "PASS"},
        },
        "p3": {
            "pixel_weighted_mean_abs": 0.0123,
            "worst_frame_index": 0,
            "worst_frame_mean_abs": 0.0456,
            "z_range_swing": 1.234,
            "per_frame": [{"frame": 0, "mean_abs": 0.012, "max_abs": 0.345}],
        },
    }
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    sheet = MSH.build_sheet(str(run), frames=[0], channels=["normal", "p3_diff"])
    # Must be wider than naive 2 * (200 + 8) + 8 = 424 because header + p3_diff caption are wider.
    assert sheet.width > 2 * (200 + MSH.MARGIN) + MSH.MARGIN
    cols = _ink_cols(sheet, (18, 18, 20))
    assert int(cols[-1]) < sheet.width - 1, "make_sheet header or p3_diff caption clipped on right"


# --------------------------------------------------------------------------- F-aee566dd


def test_faee566dd_overlay_sheet_prepends_bar_and_draws_clamped_indices(tmp_path):
    rdir = tmp_path / "render"
    rdir.mkdir()
    # Solid bright green render so any black bar pasted over top 26 rows is immediately caught.
    arr = np.full((480, 640, 3), (40, 180, 40), dtype=np.uint8)
    Image.fromarray(arr).save(rdir / "00000.png")
    body = [[10, 6, 1.0], [636, 476, 1.0]] + [[320, 240, 1.0] for _ in range(18)]
    hands = [[[320, 240, 1.0] for _ in range(21)]]
    kp = {
        "keypoint_names": [f"kp{i}" for i in range(20)],
        "resolution": [640, 480],
        "body": [body],
        "left_hand": hands,
        "right_hand": hands,
    }
    kp_path = tmp_path / "kp.json"
    kp_path.write_text(json.dumps(kp), encoding="utf-8")
    out = tmp_path / "overlay.png"

    rc = MOS.main([f"--keypoints={kp_path}", f"--render={rdir}", f"--out={out}",
                   "--frames=0", "--scale=0.5"])
    assert rc == 0
    img = cv2.imread(str(out))
    tile_h = 240
    assert img.shape == (MOS.LABEL_BAR_H + tile_h, 320, 3)
    # Top 26px is the prepended caption bar; crop row 0 (sheet y=26) retains green render pixels!
    assert (img[MOS.LABEL_BAR_H + 3, 100] == np.array([40, 180, 40])).all(), (
        "overlay top image rows were overwritten by caption bar"
    )
    # Index 0 at source y=6 (tile y=3) is not erased by caption bar; tile contains white index ink.
    assert np.any(img[MOS.LABEL_BAR_H:MOS.LABEL_BAR_H + 20, :40] == 255)


def test_faee566dd_zoom_sheet_prepends_bar_and_never_truncates_clamped(tmp_path):
    fdir = tmp_path / "frames"
    fdir.mkdir()
    # Fill top rows with distinct blue/green colour so overwriting top 26px is detectable.
    arr = np.full((256, 256, 3), (30, 140, 210), dtype=np.uint8)
    Image.fromarray(arr).save(fdir / "00000.png")
    body = [[[5.0, 5.0, 1.0]]]
    kp_path = tmp_path / "kp.json"
    kp_path.write_text(json.dumps({
        "keypoint_names": ["LShoulder"],
        "resolution": [256, 256],
        "body": body,
    }), encoding="utf-8")
    out = tmp_path / "zoom.png"

    rc = MZS.main([
        f"--frames={fdir}", f"--keypoints={kp_path}", "--site=LShoulder",
        "--at=0", f"--out={out}", "--crop=64", "--scale=2",
    ])
    assert rc == 0
    img = cv2.imread(str(out))
    # Crop is 64*2 = 128px tall, plus prepended caption bar (> 26px for wrapped clamped caption).
    assert img.shape[0] > 128
    assert img.shape[1] >= 128
    # Crop pixels at the bottom 128 rows retain the exact BGR source color (210, 140, 30).
    crop_region = img[-128:, :128]
    assert (crop_region[0, 0] == np.array([210, 140, 30])).all(), (
        "top rows of zoomed crop were overwritten by caption bar"
    )
    wrapped = MZS._wrap_zoom_caption(
        "f0 LShoulder [clamped]", cv2, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1, 128 - 12
    )
    assert any("[clamped]" in ln for ln in wrapped), wrapped
    assert all(cv2.getTextSize(ln, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)[0][0] <= 128 - 12
               for ln in wrapped), wrapped
