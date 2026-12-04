#!/usr/bin/env python
r"""make_startframe_sheet — Gate 0 for a route whose only conditioning is one image.

    <venv-python> tools/make_startframe_sheet.py --start=<start_frame.png>
           --frames=<lossless dir> --meta=<payload record.json> --out=<sheet.png>
           [--at=0,8,16,32,48,64] [--measurements=<measure_clip.json>] [--prompt-id=...]

Gate 0's rule is unchanged: **no number is quoted for an arm until this sheet exists.** The
columns change because the route does. There is no control channel to show — that absence
IS the experiment — so the panel is

    START FRAME (the authored conditioning image) | OUTPUT at chosen frames | PROVENANCE

**Why this is a new tool rather than a flag on `make_gate0_sheet`.** That sheet's
provenance panel carries E02-era literals: `Wan 2.1 VACE 14B fp16`, `uni_pc / simple / 30
steps / cfg 6`, `distinct imgs ... of 33`, and a bridge-fidelity note about a control
channel. Pointed at any later run it would print those beside that run's seed — a report
containing a placeholder shaped like evidence, which is the exact defect E10's closing
lesson names: *a tool that names an experiment in a literal is a tool that will lie the
first time it is reused.* Nothing here is a literal. Every provenance line is read from the
run's own payload record, and a value the record does not carry prints `NOT RECORDED`
rather than a plausible default.

Sheets locate; full size decides. Output tiles are the frames' own pixels scaled by one
factor, and the scale is printed on the sheet.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image, ImageDraw  # noqa: E402

from armature_core.parts import require_finite  # noqa: E402
from composite_reference import parse_plate  # noqa: E402
from measure_clip import round_or_none  # noqa: E402
from sheet_compose import (SHEET_PLATE, SheetPopulationError,  # noqa: E402
                           font as sheet_font, frames_by_number, load_rgb_over_plate,
                           max_text_width, require_frames)

MARGIN = 10
LABEL_H = 18
HDR_H = 24
LINE_H = 16
BG = (18, 18, 20)
FG = (235, 235, 235)
DIM = (140, 140, 150)
MISSING = "NOT RECORDED"



HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'

def _rgb(path, plate=SHEET_PLATE):
    """One tile, composited over the NAMED plate. See `sheet_compose.SHEET_PLATE`."""
    return load_rgb_over_plate(path, plate)[0]


def _get(meta, *path, default=MISSING):
    """Walk a dotted path through the record, or return `NOT RECORDED`.

    The default is a string that cannot be mistaken for a measurement. A sheet that
    printed `0`, `-`, or an empty cell for a value nobody recorded would be asserting
    something about the run.
    """
    cur = meta
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur if cur is not None else default


def _resolve_prompt_id(meta, prompt_id=None):
    """Explicit prompt_id -> top-level meta.prompt_id -> spend.prompt_id -> MISSING."""
    if prompt_id:
        return prompt_id
    if isinstance(meta, dict):
        top = meta.get("prompt_id")
        if top:
            return top
        spend = meta.get("spend")
        if isinstance(spend, dict) and spend.get("prompt_id"):
            return spend["prompt_id"]
    return MISSING


def provenance_lines(meta, prompt_id=None, measurements=None, diagnostics=None):
    """Every line of the provenance column, derived from the record. No literals.

    The one value not in the payload record until submission is the `prompt_id`; when
    --prompt-id and top-level prompt_id are absent, falls back to spend.prompt_id and
    then prints `NOT RECORDED`.
    """
    models = _get(meta, "models", default={})
    models = models if isinstance(models, dict) else {}
    traj = _get(meta, "trajectory", default={})
    traj = traj if isinstance(traj, dict) else {}

    def tv(name):
        rec = traj.get(name)
        return rec.get("value") if isinstance(rec, dict) else MISSING

    lines = [
        f"experiment     {_get(meta, 'experiment')}",
        f"route          {_get(meta, 'route')}",
        f"prompt_id      {_resolve_prompt_id(meta, prompt_id)}",
        "",
        f"unet (high)    {models.get('unet_high_noise', models.get('unet', MISSING))}",
        f"unet (low)     {models.get('unet_low_noise', MISSING)}",
        f"text encoder   {models.get('clip', MISSING)}",
        f"vae            {models.get('vae', MISSING)}",
        f"loras          {models.get('loras', MISSING)}",
        "",
        f"frame          {_get(meta, 'resolution')} x {_get(meta, 'length')} "
        f"@ {_get(meta, 'fps')} fps",
        f"seed           {_get(meta, 'seed')}",
        f"steps          {tv('steps')}   split at {tv('split_step')}",
        f"cfg            {tv('cfg')}   shift {tv('shift')}",
        f"sampler        {tv('sampler_name')} / {tv('scheduler')}",
        f"payload sha256 {str(_get(meta, 'payload_sha256', default=''))[:32]}",
        "",
        f"start image    {_get(meta, 'start_image', 'server_name')}",
        f"fit            {_get(meta, 'start_image', 'fit')}",
        "",
        f"Gate PIN       {_get(meta, 'gate_PIN', 'verdict')}",
        f"Gate S         {_get(meta, 'gate_S', 'verdict')}",
        f"Gate L         {_get(meta, 'gate_L', 'verdict')}",
        f"Gate ROUTE     {_get(meta, 'gate_ROUTE_built', 'verdict')}",
        f"Gate B         {_get(meta, 'gate_B', default='NOT YET RUN')}",
        "",
        "NO DRIVING SIGNAL — no pose video, no control video,",
        "no reference image, no clip-vision. Checked in code by",
        "build_i2v_payload.verify_topology, not by reading.",
    ]
    diag_lines = [
        ln for ln in (diagnostics or [])
        if ln and not ln.startswith("MEASURED")
    ]
    has_meas = isinstance(measurements, dict) and bool(measurements)
    if has_meas or diag_lines:
        lines += ["", "MEASURED (diagnostics; they gate nothing)"]
        for ln in diag_lines:
            if ln.startswith("shot."):
                lines.append(ln)
        if has_meas:
            for k, v in measurements.items():
                lines.append(f"{k:<14} {v}")
        for ln in diag_lines:
            if not ln.startswith("shot."):
                lines.append(ln)
    return lines


def build(start_path, frame_paths, indices, meta, prompt_id=None, measurements=None,
          captions=None, scale=0.5, plate=SHEET_PLATE, diagnostics=None):
    scale = require_finite(
        "scale", scale, SheetPopulationError,
        {"gate": "ARGS", "andon": "SheetPopulationError", "flag": "--scale"},
        positive=True)
    start = _rgb(start_path, plate)
    # ---- the family refusal (`sheet_compose.require_frames`): a requested index past the
    #      population was DROPPED, and only a total wipeout raised. A partial drop showed
    #      the maintainer fewer frames than were asked for and said nothing.
    #      Bounded by the frames' own NUMBERS (wave 12): the positional bound admitted
    #      `--at=0` on a run numbered from 1 and drew that run's FIRST file under the
    #      caption `f000`, a frame the run does not hold, while refusing the number it
    #      does hold. The numbers come off the paths' own basenames, so the signature is
    #      unchanged for every caller that already hands over a numbered listing.
    by_number = frames_by_number([os.path.basename(p) for p in frame_paths],
                                 where="the output frame listing",
                                 what="output frame(s)")
    path_of = {n: frame_paths[[os.path.basename(p) for p in frame_paths].index(name)]
               for n, name in by_number.items()}
    require_frames(indices, frame_paths, what="output frame(s)",
                   where="the output frame listing", numbers=sorted(by_number))
    tiles = [(fi, _rgb(path_of[fi], plate)) for fi in indices]

    def fit(im):
        return im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                         Image.LANCZOS)

    stile = fit(start)
    otiles = [(fi, fit(im)) for fi, im in tiles]
    tw, th = otiles[0][1].width, otiles[0][1].height

    per_row = 3
    rows = (len(otiles) + per_row - 1) // per_row
    lines = provenance_lines(meta, prompt_id, measurements, diagnostics=diagnostics)

    # F-7f9eb100: resolved TrueType face (sheet_compose), not PIL's default bitmap.
    f_body = sheet_font("arial.ttf", 13)
    f_hdr = sheet_font("arial.ttf", 15)
    title_text = (
        f"{_get(meta, 'experiment')}  -  GATE 0 SHEET   "
        f"start frame | output | provenance      "
        f"(tiles at {scale:g}x of {start.width}x{start.height}; "
        f"sheets locate, full size decides)"
    )
    start_hdr = "START FRAME  (the GLB, staged and rendered - the only image conditioning)"
    start_cap = os.path.basename(start_path)
    output_hdr = "OUTPUT  (everything below frame 0 is the model's)"

    start_col_w = max(
        stile.width,
        math.ceil(max_text_width([(start_hdr, f_body), (start_cap, f_body)])),
    )
    gx = MARGIN + start_col_w + MARGIN

    caps = []
    n_cols = min(per_row, len(otiles))
    col_widths = [tw] * n_cols
    for i, (fi, _im) in enumerate(otiles):
        cap = f"f{fi:03d}"
        if captions and fi in captions:
            cap += f"  {captions[fi]}"
        caps.append(cap)
        c = i % per_row
        col_widths[c] = max(col_widths[c], math.ceil(max_text_width([(cap, f_body)])))
    col_xs, acc_x = [], 0
    for cw in col_widths:
        col_xs.append(gx + acc_x)
        acc_x += cw + MARGIN
    grid_w = max(acc_x, math.ceil(max_text_width([(output_hdr, f_body)])) + MARGIN)

    px = gx + grid_w + MARGIN
    prov_w = math.ceil(max_text_width(
        [(ln, f_body) for ln in lines if ln] + [("PROVENANCE", f_hdr)]))
    title_w = math.ceil(max_text_width([(title_text, f_hdr)]))
    width = max(px + prov_w + MARGIN, MARGIN + title_w + MARGIN)
    height = max(HDR_H + MARGIN + LABEL_H + stile.height + LABEL_H + MARGIN,
                 HDR_H + MARGIN + rows * (LABEL_H + th + LABEL_H) + MARGIN,
                 HDR_H + MARGIN + LABEL_H + len(lines) * LINE_H + MARGIN)

    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)
    d.text((MARGIN, 6), title_text, fill=FG, font=f_hdr)

    y0 = HDR_H + MARGIN
    d.text((MARGIN, y0), start_hdr, fill=DIM, font=f_body)
    sheet.paste(stile, (MARGIN, y0 + LABEL_H))
    d.text((MARGIN, y0 + LABEL_H + stile.height + 2), start_cap, fill=DIM, font=f_body)

    d.text((gx, y0), output_hdr, fill=DIM, font=f_body)
    for i, (fi, im) in enumerate(otiles):
        cx = col_xs[i % per_row]
        cy = y0 + LABEL_H + (i // per_row) * (LABEL_H + th + LABEL_H)
        sheet.paste(im, (cx, cy))
        d.text((cx, cy + th + 2), caps[i], fill=DIM, font=f_body)

    d.text((px, y0), "PROVENANCE", fill=DIM, font=f_hdr)
    yy = y0 + LABEL_H
    for ln in lines:
        d.text((px, yy), ln,
               fill=FG if ln.startswith(("Gate", "NO DRIVING")) else DIM, font=f_body)
        yy += LINE_H
    return sheet


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Gate 0 for a route whose only conditioning is one image: the start "
                    "frame beside what the model made of it, with provenance",
        epilog=HALT_EPILOG)
    ap.add_argument("--start", required=True,
                    help="the start frame the route actually submitted")
    ap.add_argument("--frames", required=True,
                    help="the run's returned frames, the output column")
    ap.add_argument("--meta", required=True,
                    help="the run's payload record; every provenance line is read off it")
    ap.add_argument("--out", required=True, help="the sheet image to write")
    ap.add_argument("--at", default="0,8,16,32,48,64",
                    help="frame indices (argparse eats leading minus signs: --at=0,8,16)")
    ap.add_argument("--prompt-id", default=None,
                    help="the run this sheet shows, when --meta does not carry it")
    ap.add_argument("--scale", type=float, default=0.5,
                    help="how far each panel is scaled down for the sheet")
    ap.add_argument("--captions", default=None, help="idx=text,idx=text")
    ap.add_argument("--sheet-plate", default=",".join(str(v) for v in SHEET_PLATE),
                    help="R,G,B of the plate an RGBA tile is composited over before it "
                         "is drawn; printed on the OK line")
    ap.add_argument("--measurements", default=None,
                    help="a measure_clip record; a few of its headline numbers are "
                         "printed under the provenance, labelled as diagnostics")
    ap.add_argument("--floor", default=None,
                    help="optional floor.json / seed_spread.json; prints under provenance "
                         "via sheet_compose.diagnostic_lines")
    ap.add_argument("--tracking", default=None,
                    help="optional measure_tracking.json; prints under provenance "
                         "via sheet_compose.diagnostic_lines")
    ap.add_argument("--smoothness", default=None,
                    help="optional measure_smoothness.json; diagnostic only")
    ap.add_argument("--shot", default=None,
                    help="optional measure_shot.json; camera diagnostics precede identity")
    a = ap.parse_args(argv)
    scale = require_finite(
        "scale", a.scale, SheetPopulationError,
        {"gate": "ARGS", "andon": "SheetPopulationError", "flag": "--scale"},
        positive=True)

    with open(a.meta, encoding="utf-8") as fh:
        meta = json.load(fh)

    names = [n for n in os.listdir(a.frames)
             if n.lower().endswith(".png") and os.path.splitext(n)[0].isdigit()]
    paths = [os.path.join(a.frames, n)
             for n in sorted(names, key=lambda n: int(os.path.splitext(n)[0]))]

    measurements = None
    if a.measurements:
        with open(a.measurements, encoding="utf-8") as fh:
            rec = json.load(fh)
        arm = rec["arms"][0]
        # The second, unnamed consumer of the two fields F-cd036a86 is about: a
        # `--measurements` record from a one-frame clip carries `median: null` in both,
        # and `round(None, 3)` killed the START-FRAME SHEET build with a bare TypeError
        # naming no flag. `round_or_none` is `measure_clip`'s — one implementation for the
        # two readers of the same record.
        measurements = {
            "frames": f"{arm['n_frames']}, {arm['distinct']['n_distinct']} distinct",
            "d(frame) med": round_or_none(arm["frame_deltas"]["stats"]["median"], 3),
            "d(luma) med": round_or_none(arm["luma"]["stats"]["median"], 3),
            "corr to f0": round_or_none(
                arm["similarity_to_first"]["per_frame_correlation"][-1], 4),
            "horizon": f"found on {arm['horizon']['n_found']}/{arm['n_frames']}",
        }

    from sheet_compose import diagnostic_lines, load_diagnostic_record  # noqa: PLC0415

    diag = diagnostic_lines(
        load_diagnostic_record(a.shot),
        load_diagnostic_record(a.floor),
        load_diagnostic_record(a.tracking),
        load_diagnostic_record(a.smoothness),
        labels=["shot", "floor", "tracking", "smoothness"],
    )

    captions = None
    if a.captions:
        captions = {}
        for part in a.captions.split(","):
            k, _, v = part.partition("=")
            captions[int(k)] = v

    idx = [int(v) for v in a.at.split(",") if v.strip()]
    plate = parse_plate(a.sheet_plate, SheetPopulationError, flag="--sheet-plate")
    sheet = build(a.start, paths, idx, meta, prompt_id=a.prompt_id,
                  measurements=measurements, captions=captions, scale=scale,
                  plate=plate, diagnostics=diag)
    # ---- the output directory is created only once every in-tool andon above
    #      and the sheet build itself have succeeded (zero stranded directories).
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    sheet.save(a.out)
    print(f"STARTFRAME_SHEET {a.out} {sheet.width}x{sheet.height} "
          f"plate={tuple(int(v) for v in plate)}")
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MAKE_STARTFRAME_SHEET")
