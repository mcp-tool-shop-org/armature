#!/usr/bin/env python
r"""make_pick_sheet — Gate PLATE's instrument: candidate plates, side by side, for the eye.

    <venv-python> tools/make_pick_sheet.py --frames=<lossless dir> --at=12,20,24,30,38,57
           --target=1024x576 --visible-rows=0,182 --out=<sheet.png> [--scale=0.6]

Gate PLATE is a human gate: which picture of a world this generation is conditioned on is
the maintainer's call, and it blocks all spend until decided. This tool builds the thing
he makes it from.

**Every label is derived from the frames themselves.** Nothing here is typed in and nothing
is a literal — the same rule `make_startframe_sheet` was split out to enforce, for the same
reason: *a tool that names an experiment in a literal is a tool that will lie the first time
it is reused.* A value the inputs do not carry prints `NOT RECORDED` rather than a plausible
default.

**The two geometry facts the pick turns on, drawn rather than described.** A candidate lifted
from one generation is rarely the frame of the next, so a cover fit crops it (see
`armature_core.startframe.cover_fit`); and only the part of the target frame the authored
master leaves transparent will show the plate at all. Both are marked on every tile and
printed in rows, in the candidate's OWN pixel coordinates, because a reviewer choosing
between six pictures should not have to do the arithmetic to know which parts of them
survive.

Sheets locate; full size decides. Tiles are the frames' own pixels at one printed scale.

Compensator (NAMED_COMPENSATORS): writes one PNG and one JSON. Compensator: delete them;
owner: the executor session. Inputs are opened read-only.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import argparse
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core import startframe as SF  # noqa: E402
from armature_core.errors import ArmatureError  # noqa: E402
from armature_core.parts import require_finite  # noqa: E402
from sheet_compose import font as sheet_font, max_text_width  # noqa: E402

TOOL_VERSION = "E12.1"

MARGIN = 10
LABEL_H = 16
HDR_H = 26
LINE_H = 16
BG = (18, 18, 20)
FG = (235, 235, 235)
DIM = (140, 140, 150)
CROP_INK = (255, 96, 96)
BAND_INK = (96, 220, 255)
MISSING = "NOT RECORDED"



HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'

class PickSheetError(ArmatureError):
    """This pick sheet cannot be built as asked.

    A NAMED andon rather than the family base: a halt record names which check pulled, and
    `ArmatureError` is the family, not an andon. It defines no `__init__` — the base stores
    what it is passed (`armature_core/errors.py::ArmatureError.__init__`) and normalising a bare refusal's
    receipt to `{}` is what wave 16 deleted from thirty classes in this domain.
    """


def _recorded(value):
    """A value the record does not carry prints `MISSING`; one it carries prints as it is.

    Deliberately NOT written `value or MISSING` (F-da27f9de, wave 16). That spelling was
    used for `prompt_id` and reads as a null check while being a truthiness test: a seed of
    `0` and a length of `0` are values a payload record can legitimately carry, and `or`
    erases both into "NOT RECORDED" — a different lie in the same place. The two shapes that
    mean "not carried" are `None` and a blank string, and those are what this keys on.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return MISSING
    return value


def sharpness(gray):
    """Variance of a discrete Laplacian — the standard focus measure.

    Reported, never ranked across brightness levels: the operator is a second difference of
    intensity, so halving a frame's contrast quarters this number without anything going out
    of focus. The clip this was built for darkens by a factor of five from end to end, which
    is exactly the case where a naive ranking would call the dark half blurry. The sheet
    prints luma beside it so the reader can see when that is happening.
    """
    a = gray.astype(np.float64)
    lap = (-4.0 * a[1:-1, 1:-1] + a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:])
    return float(lap.var())


def motion(gray, prev_gray):
    """Mean absolute difference from the previous frame — the motion-blur proxy.

    None when there is no previous frame, which prints as `NOT RECORDED`: frame 0 of a clip
    has no predecessor, and a zero there would read as the stillest frame in the run.
    """
    if prev_gray is None:
        return None
    if gray.shape != prev_gray.shape:
        raise PickSheetError(
            f"a frame and its predecessor are different sizes ({gray.shape} against "
            f"{prev_gray.shape}); their difference is not a motion measurement",
            {"gate": "MOTION", "andon": "PickSheetError",
             "clause": "frame_and_predecessor_are_different_sizes",
             "frame": list(gray.shape), "predecessor": list(prev_gray.shape)})
    return float(np.abs(gray.astype(np.float64) - prev_gray.astype(np.float64)).mean())


def _gray(im):
    return np.asarray(im.convert("L"))


def _int_list(text, flag):
    """The components of a comma list as ints, refusing by NAME above the cast.

    F-3092e646's sibling shape, wave 22: `[int(v) for v in <flag>.split(",")]` puts the
    cast above its own length and range check, so a non-integer component dies with an
    untyped `ValueError` naming neither the flag nor the value.
    """
    parts = [t.strip() for t in str(text).split(",") if t.strip() != ""]
    bad = [t for t in parts if not t.lstrip("+-").isdigit()]
    if bad:
        raise PickSheetError(
            f"{flag} takes integers; got {text!r}",
            {"gate": "ARGS", "andon": "PickSheetError",
             "clause": "flag_component_not_an_integer",
             "flag": flag, "supplied": text, "unreadable": bad})
    return [int(t) for t in parts]


def frame_paths(frames_dir):
    names = [n for n in os.listdir(frames_dir)
             if n.lower().endswith(".png") and os.path.splitext(n)[0].isdigit()]
    if not names:
        raise PickSheetError(
            f"no NNNNN.png frames in {frames_dir}",
            {"gate": "FRAMES", "andon": "PickSheetError",
             "clause": "no_numbered_frames_in_the_directory",
             "flag": "--frames", "frames": os.path.abspath(frames_dir),
             "png_files": sorted(n for n in os.listdir(frames_dir)
                                 if n.lower().endswith(".png"))[:16]})
    return {int(os.path.splitext(n)[0]): os.path.join(frames_dir, n) for n in names}


def source_rows_of(target_rows, geom):
    """Map a row band in the TARGET frame back to rows of the source candidate.

    The band the maintainer chooses content for is defined on the frame the model will be
    handed; the candidate in front of the viewer is at its own size. Without this map
    the two are different coordinate systems and the marked band would be off by the crop.
    """
    y0, y1 = target_rows
    oy = geom["crop_offset"][1]
    s = geom["scale"]
    return ((y0 + oy) / s, (y1 + oy) / s)


def measure(frames_dir, indices):
    """Every candidate's derived numbers, plus the previous frame each one needs.

    The size check comes FIRST, before any arithmetic. One cover fit describes one source
    size, so a mixed-size set would draw the red and blue rectangles correctly on some tiles
    and wrongly on others with nothing to say which — and the reader would be judging bar
    content that does not survive into the frame.
    """
    paths = frame_paths(frames_dir)
    for i in indices:
        if i not in paths:
            lo, hi = min(paths), max(paths)
            raise PickSheetError(
                f"frame {i} is not in {frames_dir} ({len(paths)} frames, {lo}..{hi})",
                {"gate": "FRAMES", "andon": "PickSheetError",
                 "clause": "frame_index_not_in_the_clip", "flag": "--at",
                 "index": i, "frames": os.path.abspath(frames_dir),
                 "n_frames": len(paths), "first": lo, "last": hi})
    wanted = sorted({i for i in indices} | {i - 1 for i in indices if (i - 1) in paths})
    sizes = {}
    for i in wanted:
        with Image.open(paths[i]) as im:
            sizes[i] = im.size
    distinct = sorted(set(sizes.values()))
    if len(distinct) != 1:
        raise PickSheetError(
            f"the frames are not all one size ({distinct}); one cover fit cannot describe "
            f"all of them and the marked bands would be wrong on some tiles",
            {"gate": "SIZE", "andon": "PickSheetError",
             "clause": "candidate_frames_are_not_all_one_size",
             "sizes": [list(d) for d in distinct], "indices": sorted(sizes)})

    out = []
    for i in indices:
        with Image.open(paths[i]) as im:
            g = _gray(im)
            sz = list(im.size)
        if (i - 1) in paths:
            with Image.open(paths[i - 1]) as prev_im:
                prev = _gray(prev_im)
        else:
            prev = None
        out.append({
            "index": i, "path": paths[i], "size": sz,
            "sharpness": sharpness(g), "motion": motion(g, prev),
            "mean_luma": float(g.mean()),
            "motion_reference": (i - 1) if prev is not None else None,
        })
    return out


def source_run(record_path):
    """The generation these candidates came out of, read from its own payload record.

    Read, never typed. The one time this line was going to be passed in by hand, the hand
    typed a prompt_id that did not exist — a placeholder shaped like evidence, on the sheet
    that a spending decision gets made from. `NOT RECORDED` is what a missing record prints.

    **F-da27f9de, wave 16 — a RECORDED null is not a missing key.** `prompt_id` was
    normalised with `or MISSING` and the other three with `.get(k, MISSING)` — a DEFAULT,
    which fires only when the key is ABSENT. Measured in this worktree: a payload record
    carrying `"seed": null` returned `{'seed': None}`, and `provenance_lines` printed the
    literal line `source seed    None` onto the sheet a spending decision is made from. This
    module's own rule (docstring, line 14) is that a value the inputs do not carry prints
    `NOT RECORDED` rather than a plausible default, and a reader reconstructing the pick
    later could not tell an unrecorded seed from a recorded null.

    All four fields now go through `_recorded`, which keys on the VALUE. `resolution` and
    `length` are printed by nothing today; they carried the same shape, which is exactly how
    a defect waits for its first caller.
    """
    if not record_path:
        return {"prompt_id": MISSING, "seed": MISSING, "resolution": MISSING,
                "length": MISSING, "record": MISSING}
    with open(record_path, encoding="utf-8") as fh:
        rec = json.load(fh)
    return {"prompt_id": _recorded(rec.get("prompt_id")),
            "seed": _recorded(rec.get("seed")),
            "resolution": _recorded(rec.get("resolution")),
            "length": _recorded(rec.get("length")),
            "record": os.path.abspath(record_path)}


def provenance_lines(rec):
    g = rec["cover_fit"]
    tb, sb = rec["visible_rows_target"], rec["visible_rows_source"]
    run = rec.get("source_run") or {}
    return [
        f"source run     {run.get('prompt_id', MISSING)}",
        f"source seed    {run.get('seed', MISSING)}",
        f"frames dir     {os.path.basename(rec['frames_dir'])}",
        f"frames present {rec['n_frames']}",
        f"candidate size {rec['source_size'][0]}x{rec['source_size'][1]}",
        f"target frame   {g['target_size'][0]}x{g['target_size'][1]}",
        "",
        "COVER FIT  (make_plate; never pads)",
        f"scale          {g['scale']:.6f}",
        f"resized to     {g['resized_size'][0]}x{g['resized_size'][1]}",
        f"crop box       {g['crop_box']}",
        f"drops          {g['dropped_px_resized']['x']} cols, "
        f"{g['dropped_px_resized']['y']} rows",
        f"of source area {g['kept_fraction_of_source_area']:.4f} kept",
        "",
        "VISIBLE BAND  (where a plate shows at all)",
        f"target rows    {tb[0]}..{tb[1]} of {g['target_size'][1]}",
        f"candidate rows {sb[0]:.1f}..{sb[1]:.1f} of {rec['source_size'][1]}",
        f"band fraction  {rec['band_fraction_of_target']:.4f} of the frame's rows",
        "",
        "RED   the cover crop - outside it is discarded",
        "BLUE  the visible band - only this shows in the",
        "      submitted frame; the rest is covered by the",
        "      authored master and its floor",
        "",
        "sharpness = variance of a discrete Laplacian.",
        "It scales with CONTRAST, so it ranks frames within",
        "a brightness band, never across one - read it",
        "beside luma, not instead of it.",
        "motion = mean |delta| from the previous frame.",
        "",
        "DIAGNOSTICS. They locate candidates; they do not",
        "rank them and they decide nothing. Gate PLATE is",
        "the maintainer's eye.",
    ]


def build(cands, rec, scale=0.6, title=None, per_row=3):
    scale = require_finite(
        "scale", scale, PickSheetError,
        {"gate": "ARGS", "andon": "PickSheetError", "flag": "--scale"},
        positive=True)
    tiles = []
    for c in cands:
        with Image.open(c["path"]) as raw:
            im = raw.convert("RGB")
        tiles.append((c, im.resize((max(1, round(im.width * scale)),
                                    max(1, round(im.height * scale))), Image.LANCZOS)))
    tw, th = tiles[0][1].width, tiles[0][1].height
    rows = (len(tiles) + per_row - 1) // per_row

    lines = provenance_lines(rec)
    # F-7f9eb100: resolved TrueType face (sheet_compose), not PIL's default bitmap.
    f_body = sheet_font("arial.ttf", 13)
    f_hdr = sheet_font("arial.ttf", 15)
    title_text = (
        (title or "GATE PLATE - candidate plates")
        + f"      (tiles at {scale:g}x of "
          f"{rec['source_size'][0]}x{rec['source_size'][1]}; "
          f"sheets locate, full size decides)"
    )
    tile_caps = []
    for c, _im in tiles:
        mot = MISSING if c["motion"] is None else f"{c['motion']:.3f}"
        cap_id = f"f{c['index']:03d}"
        cap_stats = f"sharp {c['sharpness']:.0f}   motion {mot}   luma {c['mean_luma']:.1f}"
        tile_caps.append((cap_id, cap_stats))

    max_tile_label_w = max_text_width(
        [(cap_id, f_body) for cap_id, _ in tile_caps]
        + [(cap_stats, f_body) for _, cap_stats in tile_caps]
    )
    col_w = max(tw, math.ceil(max_tile_label_w))
    grid_w = per_row * (col_w + MARGIN)
    px = MARGIN + grid_w + MARGIN
    prov_w = math.ceil(max_text_width([(ln, f_body) for ln in lines if ln]))
    title_w = math.ceil(max_text_width([(title_text, f_hdr)]))
    width = max(px + prov_w + MARGIN, MARGIN + title_w + MARGIN)
    height = max(HDR_H + MARGIN + rows * (th + 2 * LABEL_H + MARGIN) + MARGIN,
                 HDR_H + MARGIN + len(lines) * LINE_H + MARGIN)

    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)
    d.text((MARGIN, 6), title_text, fill=FG, font=f_hdr)

    g = rec["cover_fit"]
    sb = rec["visible_rows_source"]
    # The crop, in the candidate's own pixels, then scaled to the tile.
    crop_top = (g["crop_offset"][1]) / g["scale"]
    crop_bot = (g["crop_offset"][1] + g["target_size"][1]) / g["scale"]
    crop_l = (g["crop_offset"][0]) / g["scale"]
    crop_r = (g["crop_offset"][0] + g["target_size"][0]) / g["scale"]

    for i, (c, im) in enumerate(tiles):
        cx = MARGIN + (i % per_row) * (col_w + MARGIN)
        cy = HDR_H + MARGIN + (i // per_row) * (th + 2 * LABEL_H + MARGIN)
        sheet.paste(im, (cx, cy))
        d.rectangle([cx + crop_l * scale, cy + crop_top * scale,
                     cx + min(crop_r, c["size"][0]) * scale - 1,
                     cy + min(crop_bot, c["size"][1]) * scale - 1], outline=CROP_INK)
        d.rectangle([cx, cy + sb[0] * scale,
                     cx + tw - 1, cy + sb[1] * scale], outline=BAND_INK)
        cap_id, cap_stats = tile_caps[i]
        d.text((cx, cy + th + 2), cap_id, fill=FG, font=f_body)
        d.text((cx, cy + th + 2 + LABEL_H), cap_stats, fill=DIM, font=f_body)

    yy = HDR_H + MARGIN
    for ln in lines:
        d.text((px, yy), ln,
               fill=FG if ln.startswith(("COVER", "VISIBLE", "DIAGNOSTICS")) else DIM,
               font=f_body)
        yy += LINE_H
    return sheet


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="Gate PLATE's instrument: the candidate plates side by side, at the "
                    "band the target frame actually shows, for the eye to pick from",
        epilog=HALT_EPILOG)
    ap.add_argument("--frames", required=True,
                    help="the lossless frame directory the candidates are cut from")
    ap.add_argument("--at", required=True,
                    help="candidate frame indices (argparse eats leading minus signs: "
                         "pass flags as --flag=value)")
    ap.add_argument("--target", required=True, help="the generation's frame, WxH")
    ap.add_argument("--visible-rows", required=True,
                    help="y0,y1 of the target frame that a plate actually shows in")
    ap.add_argument("--out", required=True, help="the pick sheet image to write")
    ap.add_argument("--scale", type=float, default=0.6,
                    help="how far each candidate panel is scaled for the sheet")
    ap.add_argument("--title", default=None,
                    help="the sheet's heading; default: derived from --frames")
    ap.add_argument("--source-record", default=None,
                    help="the payload record of the generation these frames came out of; "
                         "its prompt_id and seed are READ onto the sheet, never typed")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    scale = require_finite(
        "scale", a.scale, PickSheetError,
        {"gate": "ARGS", "andon": "PickSheetError", "flag": "--scale"},
        positive=True)
    tw, _, thh = a.target.partition("x")
    target = (int(tw), int(thh))
    # F-3092e646's SIBLING, enumerated and read: the cast sat ABOVE its own length and
    # range check, so a non-integer component died with an untyped `ValueError`.
    vr = _int_list(a.visible_rows, "--visible-rows")
    if len(vr) != 2 or not (0 <= vr[0] < vr[1] <= target[1]):
        raise PickSheetError(
            f"--visible-rows must be y0,y1 inside 0..{target[1]}; got {a.visible_rows!r}",
            {"gate": "ARGS", "andon": "PickSheetError",
             "clause": "visible_rows_not_a_band_inside_the_frame",
             "flag": "--visible-rows", "supplied": a.visible_rows,
             "parsed": vr, "target_height": target[1]})

    indices = [int(v) for v in a.at.split(",") if v.strip()]
    # ---- ANDON, above the size check and above every write: `--at` named candidates.
    #      F-9b7cc1de, wave 16. `--at=` (and `--at=,,`) yields `[]`; `measure` then walked
    #      nothing, `sizes` was `{}`, `distinct` was `[]`, and the SIZE andon fired because
    #      `len([]) != 1` — measured in this worktree on a 6-frame directory whose frames
    #      ARE all one size: "the frames are not all one size ([]); one cover fit cannot
    #      describe all of them and the marked bands would be wrong on some tiles". The
    #      refusal was right that it must not proceed (`cands[0]` below would have died) and
    #      named a fault that does not exist, so an operator whose `--at` list was eaten by a
    #      shell spends the next step inspecting frame dimensions.
    if not indices:
        present = frame_paths(a.frames)
        raise PickSheetError(
            f"--at={a.at!r} named no candidate frames; a pick sheet over zero candidates "
            f"decides nothing, and Gate PLATE is the decision it exists to serve "
            f"({len(present)} frame(s) are present, {min(present)}..{max(present)})",
            {"gate": "PLATE", "andon": "PickSheetError", "clause": "no_candidate_frames",
             "at": a.at, "frames_dir": os.path.abspath(a.frames),
             "frames_present": len(present),
             "frames_range": [min(present), max(present)]})
    cands = measure(a.frames, indices)      # raises if the frames are not all one size
    src = list(cands[0]["size"])

    geom = SF.cover_fit(src[0], src[1], target[0], target[1])
    rec = {
        "tool": "make_pick_sheet", "tool_version": TOOL_VERSION,
        "frames_dir": os.path.abspath(a.frames),
        "n_frames": len(frame_paths(a.frames)),
        "source_size": src, "target_size": list(target),
        "cover_fit": geom,
        "source_run": source_run(a.source_record),
        "visible_rows_target": vr,
        "visible_rows_source": list(source_rows_of(vr, geom)),
        "band_fraction_of_target": (vr[1] - vr[0]) / float(target[1]),
        "candidates": cands,
        "status": ("DIAGNOSTIC - Gate PLATE is a human gate; nothing here ranks the "
                   "candidates or decides between them"),
    }

    sheet = build(cands, rec, scale=scale, title=a.title)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    sheet.save(a.out)
    rpath = os.path.splitext(a.out)[0] + ".json"
    with open(rpath, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2)

    print("PICK_SHEET " + json.dumps({
        "out": a.out, "record": rpath, "candidates": indices,
        "source_size": src, "target_size": list(target),
        "visible_rows_target": vr,
        "visible_rows_source": [round(v, 1) for v in rec["visible_rows_source"]]},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MAKE_PICK_SHEET")
