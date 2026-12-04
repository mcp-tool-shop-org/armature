"""rig_sheet_compose — assemble legacy 3-row rig-sheet panels into a single sheet PNG.

    <venv-python> tools/rig_sheet_compose.py <out-dir>/panels.json

Separate from the renderer because Blender's bundled Python carries no PIL. Composes the
legacy `geometry` / `full` / `views` / `arc` / `insets` `panels.json` layout; current
`make_rig_sheet.py` (and `make_skeleton_sheet.py` / `make_binding_sheet.py` /
`make_parts_sheet.py`) emits the generic `rows` schema consumed by `tools/sheet_compose.py`.
Nothing irreversible waits on this step, which is why a two-step is acceptable here and
would not be for a gate.

**Panels are pasted at their rendered size and never resampled.** Every camera in a row
shares one orthographic scale, so a millimetre of character is the same number of pixels in
every panel of that row, and the joint insets are true 1:1. Resizing here to make a row fit
would silently destroy both properties.

**Every value on the subtitle is read from the run (2026-09-03).** The line carried three
values out of `spec['probe']` and two typed as literals beside them — `22 named bones` and
`0°→90° about +Y` — with no way for a reader to tell which half was measured.
Both are in the record already: `len(armature_core.sitelist.BONES)` is 22, and
`rig_character`'s probe dict writes `start_deg`, `end_deg`, `axis` and `sign`. Wave 3
rewrote this exact line for the new width computation and left them. A value the record does
not carry now prints `NOT RECORDED`, the same rule `make_gate0_sheet` and
`make_startframe_sheet` carry, rather than a plausible number beside a measured one.

**The sheet is as wide as its longest line of text, too.** `W` was the widest PANEL ROW and
ignored every string drawn on it — while the subtitle below is a ~150-character line carrying
the arm, the arc range, the key count and the fps. `sheet_compose` computes exactly this and
records why ("a cropped sheet still saves, still opens, and looks fine"); the fix was written
there and never carried here. The width computation and the typeface resolution are now
imported from that module rather than re-derived, so there is one of each.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import json
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sheet_compose  # noqa: E402
from armature_core import sitelist  # noqa: E402
from armature_core.errors import ArmatureError  # noqa: E402
from sheet_compose import (max_text_width, panel_col_stride,  # noqa: E402
                           row_layout_width)


#: The keys `make_rig_sheet` writes into `panels.json` that this composer reads. Stated once
#: so a refusal can name what it expected, rather than a bare subscript naming one word.
REQUIRED_SPEC_KEYS = ("geometry", "full", "views", "arc", "insets", "joint_order", "side",
                      "out")


class RigSheetComposeError(ArmatureError):
    """The panels document is not the one this composer reads. F-c66ad0c4, wave 25.

    Measured on `580af47` by AST walk: this module held ZERO `raise` statements. `main`
    read `sys.argv[1]` with no guard (`IndexError: list index out of range` when the tool is
    run with no argument, which is the ordinary mistake, since its documented invocation is
    `rig_sheet_compose.py <out-dir>/panels.json`) and then indexed eight keys of the
    document with bare subscripts. It is the compose half of a TWO-STEP: `make_rig_sheet`
    renders under Blender and writes `panels.json`; this reads it in CPython because
    Blender's bundled Python carries no PIL. A two-step's second half is exactly where a
    contract between two programs needs to be stated and checked.
    """

BG, INK, SUB = (22, 22, 24), (238, 238, 240), (166, 166, 172)

#: What a value the record does not carry prints, instead of a plausible number.
MISSING = "NOT RECORDED"

#: Kept as a name for callers; the search is `sheet_compose.font_search_paths()`.
FONT_DIR = sheet_compose.FONT_DIR


def _font(name, size):
    """The face, resolved at CALL time through `sheet_compose`'s one implementation.

    This was `from sheet_compose import font as _font`, which binds the function OBJECT at
    import: the two composers that did it held a different callable from the one
    `sheet_compose` itself calls, so a substitution installed on the module reached
    `sheet_compose` and neither composer. There is one typeface resolver in this repo and
    this reads it every time.
    """
    return sheet_compose._font(name, size)


def _probe_value(probe, key):
    v = (probe or {}).get(key)
    return MISSING if v is None else v


def bone_count(spec):
    """How many named bones the sheet depicts, and where that number came from.

    The spec's own count wins; `sitelist.BONES` is the fallback and is NAMED as one, so a
    reader can tell a number read off this run from the repo's default.
    """
    for key in ("bone_count", "n_bones"):
        if isinstance(spec.get(key), int):
            return spec[key], "from the spec"
        if isinstance((spec.get("probe") or {}).get(key), int):
            return spec["probe"][key], "from the spec"
    return len(sitelist.BONES), "armature_core.sitelist.BONES"


def arc_phrase(probe):
    """`start°→end° about <axis>` out of the probe, or NOT RECORDED.

    The literal `0°→90° about +Y` was E03's arc typed into a tool that is
    handed the real one: `rig_character` records `start_deg`, `end_deg`, `axis` and `sign`.
    """
    probe = probe or {}
    start, end, axis = probe.get("start_deg"), probe.get("end_deg"), probe.get("axis")
    if start is None or end is None or axis is None:
        return MISSING
    sign = probe.get("sign")
    prefix = {1: "+", -1: "-"}.get(sign, "")
    return f"{start:g}°→{end:g}° about {prefix}{axis}"


def subtitle_text(spec):
    """The parameter line under the title — every value from the run, or NOT RECORDED."""
    p = spec.get("probe") or {}
    n_bones, source = bone_count(spec)
    return (f"{n_bones} named bones ({source}) placed from landmarks measured on the mesh"
            f"  ·  the arc: the +X-side arm ({_probe_value(p, 'which_arm_is_on_plus_x')}"
            f"), {arc_phrase(p)}, {_probe_value(p, 'frames')} keys at "
            f"{_probe_value(p, 'fps')} fps")


def _open_mode(path, mode):
    with Image.open(path) as im:
        return im.convert(mode)


def over(body_path, bones_path, alpha=0.92):
    a = _open_mode(body_path, "RGBA")
    b = _open_mode(bones_path, "RGBA")
    b.putalpha(b.getchannel("A").point(lambda v: int(v * alpha)))
    return Image.alpha_composite(a, b).convert("RGB")


def help_text():
    """`--help` output for rig_sheet_compose (F-26d788b8 / F-f31fc12f)."""
    headline = ((__doc__ or "").strip().splitlines() or [None])[0]
    return "\n".join([
        "usage: <venv-python> tools/rig_sheet_compose.py <out-dir>/panels.json",
        "",
        headline,
        "",
        "arguments:",
        "  <panels.json>  legacy 3-row panels document (geometry/full/views/arc/insets/out).",
        "                 For rows-schema panels.json (from make_rig_sheet.py), run",
        "                 `<venv-python> tools/sheet_compose.py <out-dir>/panels.json`.",
    ])


def gate_spec(argv):
    """ANDON - the panels document named on the command line exists and is this one."""
    tail = [str(t) for t in argv[1:]]
    if any(t in ("--help", "-h") for t in tail):
        print(help_text())
        raise SystemExit(0)
    if len(argv) < 2 or not str(argv[1]).strip():
        raise RigSheetComposeError(
            "rig_sheet_compose takes one legacy panels.json path: "
            "`<venv-python> tools/rig_sheet_compose.py <out-dir>/panels.json` "
            "(for rows-schema panels.json from make_rig_sheet.py, use `tools/sheet_compose.py`)",
            {"gate": "ARGS", "andon": "RigSheetComposeError",
             "clause": "panels_document_not_named", "argv": tail})
    if len(argv) > 2:
        raise RigSheetComposeError(
            f"rig_sheet_compose takes a single <panels.json> path; got {len(tail)} "
            f"arguments ({tail!r})",
            {"gate": "ARGS", "andon": "RigSheetComposeError",
             "clause": "unexpected_extra_arguments", "argv": tail})
    path = str(argv[1])
    if not os.path.isfile(path):
        raise RigSheetComposeError(
            f"no panels document at {path}; this is the compose half of a two-step and "
            f"the render half writes that file",
            {"gate": "ARGS", "andon": "RigSheetComposeError",
             "clause": "panels_document_is_not_on_disk", "file": path})
    with open(path, encoding="utf-8") as fh:
        spec = json.load(fh)
    if not isinstance(spec, dict):
        raise RigSheetComposeError(
            f"{path} is a {type(spec).__name__}, not the panels object this composer reads",
            {"gate": "INPUT", "andon": "RigSheetComposeError",
             "clause": "panels_document_is_not_an_object",
             "file": path, "type": type(spec).__name__})
    absent = [k for k in REQUIRED_SPEC_KEYS if k not in spec]
    if absent:
        rows_hint = (
            " `rows` is present — `make_rig_sheet.py` emits the generic `rows` schema "
            "composed by `<venv-python> tools/sheet_compose.py <panels.json>`."
            if "rows" in spec else
            " For `rows`-schema panels.json (emitted by `make_rig_sheet.py`), run "
            "`<venv-python> tools/sheet_compose.py <panels.json>`."
        )
        raise RigSheetComposeError(
            f"{path} carries no {', '.join(absent)}; every one is read by a bare subscript "
            f"below, and a KeyError names one word and neither the document nor the step "
            f"that wrote it.{rows_hint}",
            {"gate": "INPUT", "andon": "RigSheetComposeError",
             "clause": "panels_document_is_missing_a_key",
             "file": path, "missing": absent,
             "expected_keys": list(REQUIRED_SPEC_KEYS), "given": sorted(spec),
             "compose_tool_for_rows_schema": "tools/sheet_compose.py"})
    return spec


def main():
    spec = gate_spec(sys.argv)
    g = spec["geometry"]
    PAD, LABEL_H, TITLE_H = g["pad"], g["label_h"], g["title_h"]
    last = g["probe_frames"]

    f_title, f_head, f_lab = _font("arialbd.ttf", 44), _font("arialbd.ttf", 30), \
        _font("arial.ttf", 26)

    row_a = [(over(*spec["full"][tag]), label) for tag, _, label in spec["views"]]
    row_b = [(_open_mode(spec["arc"]["1"], "RGB"), "frame 1 — the bind pose"),
             (_open_mode(spec["arc"][str(last)], "RGB"),
              f"frame {last} — the end of the authored arc")]
    row_c = [(over(*spec["insets"][n]), n) for n in spec["joint_order"]]

    rows = [("The figure, with the skeleton in place", row_a),
            ("The authored arc, body only", row_b),
            (f"At 1:1 — the deforming joints, character's {spec['side']} side", row_c)]

    title_text = "E07 — the skeleton on the performer"
    subtitle = subtitle_text(spec)

    # As wide as the widest ROW **or the longest line of text** — sheet_compose's rule,
    # carried across at last. The numbers are what a cropped sheet loses first.
    text_w = max_text_width(
        [(title_text, f_title), (subtitle, f_lab)]
        + [(t, f_head) for t, _ in rows]
        + [(lab, f_lab) for _, row in rows for _, lab in row])
    W = max(max(row_layout_width(row, f_lab, pad=PAD) for _, row in rows),
            int(PAD + text_w + PAD) + 6)
    # A row is as tall as its TALLEST panel, not as its first: panels are never resampled.
    row_heights = [max(im.height for im, _ in row) for _, row in rows]
    H = TITLE_H + sum(44 + rh + LABEL_H + PAD for rh in row_heights) + PAD
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)

    d.text((PAD, 30), title_text, font=f_title, fill=INK)
    d.text((PAD, 88), subtitle, font=f_lab, fill=SUB)

    y = TITLE_H
    for (title, row), row_h in zip(rows, row_heights):
        d.text((PAD, y), title, font=f_head, fill=INK)
        y += 44
        x = PAD
        for im, label in row:
            sheet.paste(im, (x, y))
            d.text((x + 6, y + row_h + 12), label, font=f_lab, fill=SUB)
            x += panel_col_stride(im.width, label, f_lab, pad=PAD)
        y += row_h + LABEL_H + PAD

    os.makedirs(spec["out"], exist_ok=True)  # scripts create their own output directories
    path = os.path.join(spec["out"], "E07-rig-sheet.png")
    sheet.save(path)
    # Its OWN token -- see make_cast_sheet for the four-way collision this retires.
    print(f"RIG_SHEET_OK {path} font={f_lab.path}")


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "RIG_SHEET_COMPOSE")
