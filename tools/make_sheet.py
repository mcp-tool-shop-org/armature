#!/usr/bin/env python
"""make_sheet — the panel the maintainer reads the run off.

    <venv-python> tools/make_sheet.py --run=<run dir> --out=<sheet.png> [--frames=0,8,16,24]
    <venv-python> tools/make_sheet.py --dailies-manifest=<run.json>

facet ran four arms and two gates before building its comparison sheet, and when the
sheet finally existed the maintainer read the whole thesis off one panel. E01 generates
nothing, so there is no *output* or *reference* column yet — what exists is the
**control** stack and its **provenance**, and those are what this lays out.

**F-ca0f0408 — `--dailies-manifest=`.** Post-generation judging used to be a hand-wired
chain of separate CLIs. `make_dailies.py` is outside this domain's frozen owned glob, so
the orchestrator lives here: a small run.json/toml names control/frames/reference/meta
and optional detection; this invokes the existing tools in-process and refuses to print
MEASURE_*_OK without GATE0_SHEET present. Each tool stays callable alone.

**F-9b7d1d35 / F-fdc0027f.** Optional `clip=` extracts into `frames_dir` before Gate 0;
optional `floor={runs|seeds,mode,...}` runs measure_floor after Gate 0; optional
`lift_out=` supplies `detection_raw.json` when `detection` is omitted. encode_control
`--run` stays a separate control-pack step.

Sheets locate; full size decides. Every tile here is written at native resolution with
no resampling, so what is on the sheet is what is in the file.

Runs outside Blender (Pillow).
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core.errors import ArmatureError  # noqa: E402
from armature_core.parts import single_path_segment  # noqa: E402
from sheet_compose import (SHEET_PLATE, font as sheet_font,  # noqa: E402
                           load_rgb_over_plate, max_text_width, text_line_height)


class MakeSheetError(ArmatureError):
    """This panel cannot be built as asked. One typed refusal for this tool.

    It used to answer a missing required flag with a bare `KeyError: 'run'` out of
    `args["run"]` — a traceback ending in one word, naming neither the flag it wanted nor
    the token it got, on the panel tool. Every argparse instrument in this domain answers
    `error: the following arguments are required: --run`, and `stage_render._parse_argv` is
    the counter-example in the same hand-rolled shape: `missing --{required}=<path>`.
    """


def help_text():
    """`--help` output for make_sheet (F-26d788b8 / F-f31fc12f)."""
    headline = ((__doc__ or "").strip().splitlines() or [None])[0]
    return "\n".join([
        "usage: <venv-python> tools/make_sheet.py --run=<run dir> --out=<sheet.png> "
        "[--frames=0,8,16,24] [--channels=depth,mask]",
        "       <venv-python> tools/make_sheet.py --dailies-manifest=<run.json|run.toml>",
        "",
        headline,
        "",
        "arguments:",
        "  --run=<dir>                  stage_render run directory holding manifest.json",
        "  --out=<sheet.png>            output PNG path for the control-stack sheet",
        "  --frames=0,8,16,24           optional comma-separated frame indices to sample",
        "  --channels=depth,mask        optional comma-separated channel directory names",
        "  --dailies-manifest=<path>    standalone run.json/run.toml orchestrating Gate 0 + dailies (modes: gate0, startframe, e13)",
    ])


def parse_argv(argv, *, required, optional=(), also_known=(), help_fn=None,
               tool="make_sheet", exc=None):
    """`--key=value` tokens into a dict, refusing by NAME rather than by KeyError.

    ONE implementation for the two hand-rolled parsers in this domain (`make_sheet` and
    `analyze_p3`), in the shape `stage_render._parse_argv` already carries: a token that
    is not `--key=value` names itself, and a missing required flag names the flag.
    """
    exc = exc or MakeSheetError
    if help_fn is not None and any(t in ("--help", "-h") for t in argv):
        print(help_fn())
        raise SystemExit(0)
    known = set(required) | set(optional)
    advertised = sorted(known | set(also_known))
    andon = exc.__name__
    args = {}
    for token in argv:
        if not token.startswith("--") or "=" not in token:
            raise exc(
                f"{tool}: expected --key=value, got {token!r}; a token that lost its "
                f"leading dashes registers a key nobody asked for and the refusal below "
                f"then names the wrong thing",
                {"gate": "ARGV", "andon": andon, "clause": "not_a_flag",
                 "tool": tool, "token": token, "argv": list(argv),
                 "known_flags": advertised})
        key, _, value = token[2:].partition("=")
        if key not in known:
            raise exc(
                f"{tool}: unknown flag --{key}; this tool takes "
                f"{', '.join('--' + k for k in advertised)}",
                {"gate": "ARGV", "andon": andon, "clause": "unknown_flag",
                 "tool": tool, "flag": f"--{key}",
                 "known_flags": advertised})
        if not value:
            raise exc(
                f"{tool}: --{key}= carries no value; supply a non-empty value for --{key}",
                {"gate": "ARGV", "andon": andon, "clause": "argument_carries_no_value",
                 "tool": tool, "flag": f"--{key}", "token": token,
                 "known_flags": advertised})
        args[key] = value
    for name in required:
        if name not in args:
            extra_note = (
                f" (or pass {', '.join('--' + k + '=<path>' for k in sorted(also_known))})"
                if also_known else ""
            )
            raise exc(
                f"{tool}: missing --{name}=<value>{extra_note}",
                {"gate": "ARGV", "andon": andon, "clause": "missing_required",
                 "tool": tool, "missing": f"--{name}",
                 "given": sorted(args), "known_flags": advertised})
    return args

MARGIN = 8
LABEL_H = 18
HEADER_H = 74


def _load_rgb(path, plate=SHEET_PLATE):
    """One channel tile, composited over the NAMED plate.

    This was `img.convert("RGB")` — PIL's SILENT alpha drop, which is the worse half of
    the family the four sheets carried: they at least composited through the mask, while
    this one submitted whatever RGB the author had made invisible with nothing recording
    that a channel had been dropped. Found 2026-09-04 by the census in
    `tests/test_sheet_pairing.py`, which derives its population from the tree rather than
    from the three sheets the finding named.
    """
    return load_rgb_over_plate(path, plate)[0]


def build_sheet(run_dir, frames=None, channels=None):
    manifest_path = os.path.join(run_dir, "manifest.json")
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MakeSheetError(
            f"make_sheet: manifest at {manifest_path!r} cannot be read "
            f"({type(exc).__name__}: {exc})",
            {"gate": "INPUT", "andon": "MakeSheetError",
             "clause": "run_manifest_unreadable",
             "path": os.path.abspath(manifest_path),
             "error": type(exc).__name__}) from exc
    if not isinstance(manifest, dict) or "frame_count" not in manifest or (
            channels is None and "channel_dirs" not in manifest):
        raise MakeSheetError(
            f"make_sheet: manifest at {manifest_path!r} lacks required fields",
            {"gate": "INPUT", "andon": "MakeSheetError",
             "clause": "run_manifest_invalid",
             "path": os.path.abspath(manifest_path)})
    count = manifest["frame_count"]
    if frames is None:
        n = min(5, count)
        frames = [round(i * (count - 1) / max(n - 1, 1)) for i in range(n)]
    if channels is None:
        channels = [c for c in (manifest.get("channel_dirs") or [])
                    if os.path.isdir(os.path.join(run_dir, c))]
    if not frames:
        raise MakeSheetError(
            f"make_sheet: no frames selected for {run_dir!r} (frame_count={count})",
            {"gate": "INPUT", "andon": "MakeSheetError",
             "clause": "sheet_frames_empty",
             "run_dir": os.path.abspath(run_dir), "frame_count": count})
    if not channels:
        raise MakeSheetError(
            f"make_sheet: no channels found in {run_dir!r}",
            {"gate": "INPUT", "andon": "MakeSheetError",
             "clause": "sheet_channels_empty",
             "run_dir": os.path.abspath(run_dir),
             "channel_dirs": list(manifest.get("channel_dirs") or [])})

    first = _load_rgb(os.path.join(run_dir, channels[0], f"{frames[0]:05d}.png"))
    tw, th = first.size

    f_hdr = sheet_font("arial.ttf", 14)
    f_lab = sheet_font("arial.ttf", 13)
    hdr_step = max(16, text_line_height(f_hdr, pad=2))
    label_h = max(LABEL_H, text_line_height(f_lab, pad=4))

    p3 = manifest.get("p3") or {}
    prov = manifest.get("provenance", {})
    header = [
        f"{manifest['spec']['name']}  ·  {os.path.basename(manifest['asset']['path'])}"
        f"  ·  sha256 {manifest['asset']['sha256'][:16]}…",
        f"{manifest['resolution'][0]}x{manifest['resolution'][1]}  ·  {count} frames  ·  "
        f"generator {manifest['generator_profile']['name']} "
        f"(/{manifest['generator_profile']['dim_divisor']}, "
        f"{manifest['generator_profile']['frame_form']})  ·  "
        f"engine {manifest['spec']['render']['engine']} @ {manifest['spec']['render']['samples']} spp"
        f"  ·  Blender {prov.get('version', '?')}",
        f"G1 {manifest['gates']['G1']['verdict']} · G2 {manifest['gates']['G2']['verdict']} · "
        f"G4 {manifest['gates']['G4']['verdict']} (max delta "
        f"{manifest['gates']['G4']['max_delta_px']} px) · G5 {manifest['gates']['G5']['verdict']}",
        (
            "P3 mean |per-frame - per-shot| on geometry = "
            f"{p3.get('pixel_weighted_mean_abs'):.4f} "
            f"({p3.get('pixel_weighted_mean_abs') * 255:.1f}/255)  ·  worst frame "
            f"{p3.get('worst_frame_index')} = {p3.get('worst_frame_mean_abs'):.4f}  ·  "
            f"z-range swing {p3.get('z_range_swing'):.3f}x"
        ) if p3.get("pixel_weighted_mean_abs") is not None else "P3 NOT COMPUTED",
    ]
    header_h = max(HEADER_H, 6 + len(header) * hdr_step + 4)

    cell_labels = {}
    for r, f in enumerate(frames):
        for c, chan in enumerate(channels):
            label = f"{chan}  f{f:03d}"
            if chan == "p3_diff":
                stats = next((s for s in p3.get("per_frame", []) if s["frame"] == f), None)
                if stats:
                    label += f"  mean {stats['mean_abs']:.3f}  max {stats['max_abs']:.3f}"
            cell_labels[(r, c)] = label

    col_widths = []
    for c, _chan in enumerate(channels):
        lbl_w = math.ceil(max_text_width(
            [(cell_labels[(r, c)], f_lab) for r in range(len(frames))])) + 4
        col_widths.append(max(tw, lbl_w))
    col_xs, acc = [], MARGIN
    for cw in col_widths:
        col_xs.append(acc)
        acc += cw + MARGIN

    rows = len(frames)
    hdr_w = math.ceil(max_text_width([(ln, f_hdr) for ln in header]))
    W = max(acc, MARGIN + hdr_w + MARGIN)
    H = header_h + MARGIN + rows * (th + label_h + MARGIN)
    sheet = Image.new("RGB", (W, H), (18, 18, 20))
    draw = ImageDraw.Draw(sheet)

    for i, line in enumerate(header):
        draw.text((MARGIN, 6 + i * hdr_step), line, fill=(215, 215, 220), font=f_hdr)

    for r, f in enumerate(frames):
        y = header_h + MARGIN + r * (th + label_h + MARGIN)
        for c, chan in enumerate(channels):
            x = col_xs[c]
            path = os.path.join(run_dir, chan, f"{f:05d}.png")
            if not os.path.isfile(path):
                draw.rectangle([x, y, x + tw, y + th], outline=(90, 40, 40))
                draw.text((x + 4, y + 4), "MISSING", fill=(220, 90, 90), font=f_lab)
            else:
                sheet.paste(_load_rgb(path), (x, y))
            draw.text((x + 2, y + th + 3), cell_labels[(r, c)], fill=(170, 170, 178), font=f_lab)
    return sheet


def _manifest_path(token):
    """Split `--dailies-manifest=<path>` (or bare path after the flag form)."""
    if token.startswith("--dailies-manifest="):
        return token.split("=", 1)[1]
    return None


DAILIES_MODES = ("gate0", "startframe", "e13")


def load_dailies_manifest(path):
    """Read the small run.json / run.toml naming the post-fetch judging inputs.

    F-ca0f0408: make_dailies.py is outside the frozen owned glob; this tool is the
    owned entry that turns a fetched run directory into Gate 0 + review pack +
    measurement JSON in one invocation. Each underlying tool stays callable alone.
    Supports optional `mode` / `sheet`: `"gate0"` (default), `"startframe"`, `"e13"`.
    """
    if not os.path.isfile(path):
        raise MakeSheetError(
            f"--dailies-manifest={path} is not a file",
            {"gate": "ARGS", "andon": "MakeSheetError",
             "clause": "dailies_manifest_missing", "path": os.path.abspath(path)})
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise MakeSheetError(
            f"--dailies-manifest={path} cannot be read: {exc}",
            {"gate": "ARGS", "andon": "MakeSheetError",
             "clause": "dailies_manifest_missing", "path": os.path.abspath(path),
             "error": type(exc).__name__}) from exc
    lower = path.lower()
    if lower.endswith(".toml"):
        try:
            import tomllib  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover — 3.11+ on this rig
            raise MakeSheetError(
                f"tomllib unavailable for {path}: {exc}",
                {"gate": "ARGS", "andon": "MakeSheetError",
                 "clause": "dailies_toml_unavailable", "path": os.path.abspath(path)}) from exc
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise MakeSheetError(
                f"--dailies-manifest={path} is not readable TOML: {exc}",
                {"gate": "ARGS", "andon": "MakeSheetError",
                 "clause": "dailies_manifest_not_toml", "path": os.path.abspath(path)}) from exc
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise MakeSheetError(
                f"--dailies-manifest={path} is not readable JSON: {exc}",
                {"gate": "ARGS", "andon": "MakeSheetError",
                 "clause": "dailies_manifest_not_json", "path": os.path.abspath(path)}) from exc
    if not isinstance(data, dict):
        raise MakeSheetError(
            f"--dailies-manifest={path} must be a JSON/TOML object",
            {"gate": "ARGS", "andon": "MakeSheetError",
             "clause": "dailies_manifest_not_object", "path": os.path.abspath(path)})
    mode = data.get("sheet") or data.get("mode") or "gate0"
    if not isinstance(mode, str) or mode not in DAILIES_MODES:
        raise MakeSheetError(
            f"--dailies-manifest={path} declares unknown mode/sheet {mode!r}; "
            f"expected one of {list(DAILIES_MODES)}",
            {"gate": "ARGS", "andon": "MakeSheetError",
             "clause": "unknown_mode", "mode": mode,
             "known": list(DAILIES_MODES), "path": os.path.abspath(path)})
    if mode == "startframe":
        if not data.get("start_frame") and data.get("start"):
            data = dict(data, start_frame=data["start"])
        required = ("start_frame", "frames_dir", "meta", "out_dir")
    elif mode == "e13":
        required = ("arm", "seed", "frames_dir", "payload", "out_dir")
    else:
        required = ("control_dir", "frames_dir", "reference", "meta", "out_dir")
    if data.get("measure_tracking") and not data.get("tracking_control_dir") and "control_dir" not in required:
        required = (*required, "control_dir")
    missing = [k for k in required if not data.get(k)]
    if missing:
        raise MakeSheetError(
            f"--dailies-manifest missing required keys for mode {mode!r}: {missing}",
            {"gate": "ARGS", "andon": "MakeSheetError",
             "clause": "dailies_manifest_missing_keys", "missing": missing,
             "required": list(required), "mode": mode, "path": os.path.abspath(path)})
    return data


def resolve_dailies_detection(man):
    """Optional lift_out → detection_raw.json when detection is omitted (F-fdc0027f)."""
    if man.get("detection"):
        return man["detection"]
    lift_out = man.get("lift_out")
    if not lift_out:
        return None
    candidate = os.path.join(lift_out, "detection_raw.json")
    if os.path.isfile(candidate):
        return candidate
    return None


def _build_dailies_sheet(sheet_mode, man, out_path, products=None):
    """Build the initial or measured Gate 0 sheet for gate0 / startframe / e13."""
    import make_e13_sheet as E13  # noqa: PLC0415
    import make_gate0_sheet as G0  # noqa: PLC0415
    import make_startframe_sheet as SFS  # noqa: PLC0415

    diag_flags = []
    if products:
        if products.get("measure_clip"):
            diag_flags.append(f"--measurements={products['measure_clip']}")
        if products.get("measure_tracking"):
            diag_flags.append(f"--tracking={products['measure_tracking']}")
        if products.get("floor"):
            diag_flags.append(f"--floor={products['floor']}")
        if products.get("measure_smoothness"):
            diag_flags.append(f"--smoothness={products['measure_smoothness']}")
        if products.get("measure_shot"):
            diag_flags.append(f"--shot={products['measure_shot']}")

    if sheet_mode == "startframe":
        start_path = man.get("start_frame") or man.get("start")
        at_flag = man.get("at") or man.get("frames") or "0,8,16,32,48,64"
        argv = [
            f"--start={start_path}",
            f"--frames={man['frames_dir']}",
            f"--meta={man['meta']}",
            f"--out={out_path}",
            f"--at={at_flag}",
        ]
        if man.get("scale") is not None:
            argv.append(f"--scale={man['scale']}")
        if man.get("prompt_id"):
            argv.append(f"--prompt-id={man['prompt_id']}")
        argv.extend(diag_flags)
        SFS.main(argv)
        return

    if sheet_mode == "e13":
        sample_flag = man.get("sample") or man.get("frames") or "0,37,75,112,149"
        argv = [
            f"--arm={man['arm']}",
            f"--seed={man['seed']}",
            f"--frames={man['frames_dir']}",
            f"--payload={man['payload']}",
            f"--out={out_path}",
            f"--sample={sample_flag}",
        ]
        if man.get("refs"):
            argv.append(f"--refs={man['refs']}")
        elif man.get("ref_frames"):
            argv.append(f"--ref-frames={man['ref_frames']}")
        if man.get("prompt_id"):
            argv.append(f"--prompt-id={man['prompt_id']}")
        argv.extend(diag_flags)
        E13.main(argv)
        return

    frames_flag = man.get("frames", "0,8,16,24")
    argv = [
        f"--run={man['control_dir']}",
        f"--frames-dir={man['frames_dir']}",
        f"--reference={man['reference']}",
        f"--meta={man['meta']}",
        f"--out={out_path}",
        f"--frames={frames_flag}",
    ]
    if man.get("prompt_id"):
        argv.append(f"--prompt-id={man['prompt_id']}")
    argv.extend(diag_flags)
    G0.main(argv)


def run_dailies(manifest_path):
    """Gate 0 first; measurements only after GATE0_SHEET exists on disk (F-ca0f0408).

    F-9b7d1d35: optional `clip` extracts into frames_dir; optional floor / seed-spread
    run lists call measure_floor after Gate 0. encode_control --run stays a separate step.
    F-fdc0027f: optional `lift_out` supplies detection_raw.json when detection is omitted.
    Supports `mode` / `sheet`: `"gate0"` (default), `"startframe"`, `"e13"`.
    """
    import extract_clip_frames as ECF  # noqa: PLC0415
    import make_ab_clip as AB  # noqa: PLC0415
    import make_review_clip as MRC  # noqa: PLC0415
    import measure_clip as MC  # noqa: PLC0415
    import measure_floor as MF  # noqa: PLC0415
    import measure_tracking as MT  # noqa: PLC0415

    man = load_dailies_manifest(manifest_path)
    sheet_mode = man.get("sheet") or man.get("mode") or "gate0"
    out_dir = os.path.abspath(man["out_dir"])
    floor_cfg = man.get("floor")
    floor_mode = floor_cfg.get("mode", "fixed-seed") if isinstance(floor_cfg, dict) and floor_cfg else None
    default_sheet_name = {
        "gate0": "gate0_sheet.png",
        "startframe": "startframe_sheet.png",
        "e13": "e13_sheet.png",
    }[sheet_mode]
    default_measured_name = {
        "gate0": "gate0_sheet_measured.png",
        "startframe": "startframe_sheet_measured.png",
        "e13": "e13_sheet_measured.png",
    }[sheet_mode]
    sheet_name = (
        man.get("sheet_name")
        or man.get(f"{sheet_mode}_name")
        or man.get("gate0_name")
        or default_sheet_name
    )
    measured_name = (
        man.get("sheet_measured_name")
        or man.get(f"{sheet_mode}_measured_name")
        or man.get("gate0_measured_name")
        or default_measured_name
    )
    output_names = [
        ("sheet_name", sheet_name),
        ("measure_clip_name", man.get("measure_clip_name", "measure_clip.json")),
        ("measure_tracking_name", man.get("measure_tracking_name", "measure_tracking.json")),
        ("review_dir_name", man.get("review_dir_name", "review")),
        ("ab_clip_name", man.get("ab_clip_name", "gate0_ab.webp")),
        ("sheet_measured_name", measured_name),
    ]
    if isinstance(floor_cfg, dict) and floor_cfg:
        output_names.append((
            "floor.out_name",
            floor_cfg.get("out_name", "seed_spread.json" if floor_mode == "seed-spread" else "floor.json")))
        if floor_cfg.get("sheet"):
            output_names.append(("floor.sheet_name", floor_cfg.get("sheet_name", "floor_sheet.png")))
    for field_name, raw_name in output_names:
        single_path_segment(
            raw_name if isinstance(raw_name, str) else str(raw_name),
            f"dailies.{field_name}", MakeSheetError, extra={"out_dir": out_dir})
    os.makedirs(out_dir, exist_ok=True)
    products = {}

    # Optional extract BEFORE Gate 0 so frames_dir exists for the panel (F-9b7d1d35).
    # Does not auto-encode; control pack remains encode_control --run.
    if man.get("clip"):
        frames_dir = os.path.abspath(man["frames_dir"])
        os.makedirs(frames_dir, exist_ok=True)
        ECF.main([
            f"--clip={man['clip']}",
            f"--out={frames_dir}",
            f"--label={man.get('label', 'clip')}",
        ])
        products["extract_clip_frames"] = frames_dir

    sheet_out = os.path.join(out_dir, sheet_name)
    # ---- Gate 0 BEFORE any MEASURE_*_OK. The judging discipline forbids quoting a
    #      number without this sheet; the orchestrator refuses to print measure OK
    #      unless the sheet file is present after this step.
    _build_dailies_sheet(sheet_mode, man, sheet_out)
    if not os.path.isfile(sheet_out):
        raise MakeSheetError(
            f"Gate 0 sheet ({sheet_mode}) was not written at {sheet_out}; refusing MEASURE_*_OK",
            {"gate": "DAILIES", "andon": "MakeSheetError",
             "clause": "gate0_sheet_missing_before_measure",
             "mode": sheet_mode, "gate0_out": sheet_out})

    products[f"{sheet_mode}_sheet"] = sheet_out
    products["sheet"] = sheet_out
    measure_ok_allowed = True  # sheet is on disk

    # Floor / seed-spread AFTER Gate 0, BEFORE or beside clipstats (F-9b7d1d35).
    if isinstance(floor_cfg, dict) and floor_cfg:
        root = floor_cfg.get("root") or man.get("floor_root") or out_dir
        fmode = floor_cfg.get("mode", "fixed-seed")
        floor_out = os.path.join(
            out_dir,
            floor_cfg.get("out_name",
                          "seed_spread.json" if fmode == "seed-spread" else "floor.json"))
        argv = [f"--mode={fmode}", f"--root={root}", f"--out={floor_out}"]
        if fmode == "seed-spread":
            seeds = floor_cfg.get("seeds") or floor_cfg.get("runs")
            if not seeds:
                raise MakeSheetError(
                    "dailies floor.mode=seed-spread needs floor.seeds=",
                    {"gate": "DAILIES", "andon": "MakeSheetError",
                     "clause": "dailies_floor_seeds_required"})
            argv.append(f"--seeds={seeds if isinstance(seeds, str) else ','.join(seeds)}")
        else:
            runs = floor_cfg.get("runs")
            if not runs:
                raise MakeSheetError(
                    "dailies floor needs floor.runs= for fixed-seed",
                    {"gate": "DAILIES", "andon": "MakeSheetError",
                     "clause": "dailies_floor_runs_required"})
            argv.append(f"--runs={runs if isinstance(runs, str) else ','.join(runs)}")
        if floor_cfg.get("early"):
            argv.append(f"--early={floor_cfg['early']}")
        if floor_cfg.get("late"):
            argv.append(f"--late={floor_cfg['late']}")
        MF.main(argv)
        products["floor"] = floor_out
        if floor_cfg.get("sheet"):
            floor_sheet_out = os.path.join(out_dir, floor_cfg.get("sheet_name", "floor_sheet.png"))
            MF.main(["--sheet", f"--floor={floor_out}", f"--root={root}",
                     f"--frames={floor_cfg.get('sheet_frames', '0,8,16')}",
                     f"--out={floor_sheet_out}"])
            products["floor_sheet"] = floor_sheet_out
    elif isinstance(floor_cfg, str) and floor_cfg:
        products["floor"] = floor_cfg

    if (man.get("measure_clip", True) or man.get("measure_tracking", False)) and not measure_ok_allowed:
        raise MakeSheetError(
            "refusing MEASURE_*_OK without Gate 0 sheet present",
            {"gate": "DAILIES", "andon": "MakeSheetError",
             "clause": "measure_without_gate0"})

    if man.get("measure_clip", True):
        clip_out = os.path.join(out_dir, man.get("measure_clip_name", "measure_clip.json"))
        clip_argv = [f"--frames={man['frames_dir']}", f"--out={clip_out}",
                     f"--label={man.get('label', 'clip')}"]
        if man.get("overwrite"):
            clip_argv.append("--overwrite")
        MC.main(clip_argv)
        products["measure_clip"] = clip_out

    if man.get("measure_tracking", False):
        ctl_dir = man.get("tracking_control_dir") or man.get("control_dir")
        track_out = os.path.join(out_dir, man.get("measure_tracking_name",
                                                   "measure_tracking.json"))
        MT.main([f"--run={man['frames_dir']}", f"--control={ctl_dir}",
                 f"--out={track_out}", f"--label={man.get('label', 'clip')}"])
        products["measure_tracking"] = track_out
    elif isinstance(man.get("tracking"), str) and man["tracking"]:
        products["measure_tracking"] = man["tracking"]

    if isinstance(man.get("smoothness"), str) and man["smoothness"]:
        products["measure_smoothness"] = man["smoothness"]
    if isinstance(man.get("shot"), str) and man["shot"]:
        products["measure_shot"] = man["shot"]

    if man.get("review_clip", True):
        review_out = os.path.join(out_dir, man.get("review_dir_name", "review"))
        argv = [f"--frames={man['frames_dir']}", f"--out={review_out}"]
        detection = resolve_dailies_detection(man)
        if detection:
            argv.append(f"--detection={detection}")
            products["detection"] = detection
        if man.get("stills"):
            argv.append(f"--stills={man['stills']}")
        MRC.main(argv)
        products["review_clip"] = review_out

    ab_ctl = man.get("ab_a") or man.get("control_dir")
    if man.get("ab_clip", False) and ab_ctl:
        ab_out = os.path.join(out_dir, man.get("ab_clip_name", "gate0_ab.webp"))
        fps = float(man.get("fps", 16))
        ab_argv = [
            "--mode=gate0",
            f"--a={ab_ctl}", f"--b={man['frames_dir']}",
            f"--a-fps={fps}", f"--b-fps={fps}",
            f"--meta={man.get('meta') or man.get('payload')}", f"--out={ab_out}",
        ]
        if man.get("reference") and str(man["reference"]).lower() != "none":
            ab_argv.append(f"--reference={man['reference']}")
        AB.main(ab_argv)
        products["ab_clip"] = ab_out

    # Optional: rebuild Gate 0 sheet with diagnostics bound onto the provenance column.
    has_diag = any(products.get(k) for k in (
        "measure_clip", "measure_tracking", "floor", "measure_smoothness", "measure_shot"))
    with_measured = man.get("with_measurements", man.get("gate0_with_measurements", True))
    if has_diag and with_measured:
        measured_out = os.path.join(out_dir, measured_name)
        _build_dailies_sheet(sheet_mode, man, measured_out, products=products)
        products[f"{sheet_mode}_sheet_measured"] = measured_out
        products["sheet_measured"] = measured_out

    summary_doc = {
        "manifest": os.path.abspath(manifest_path),
        "mode": sheet_mode,
        "out_dir": out_dir,
        "sheet": sheet_out,
        "products": products,
    }
    if sheet_mode == "gate0":
        summary_doc["gate0_sheet"] = sheet_out
    print("DAILIES_OK " + json.dumps(summary_doc))
    return 0


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv[1:])
    if any(t in ("--help", "-h") for t in argv):
        print(help_text())
        raise SystemExit(0)
    # F-ca0f0408: dailies pack from a run manifest (owned stand-in for make_dailies.py).
    dailies = None
    manifest_tokens = []
    rest = []
    for token in argv:
        path = _manifest_path(token)
        if path is not None:
            dailies = path
            manifest_tokens.append(token)
        else:
            rest.append(token)
    if dailies is not None:
        if not dailies.strip():
            raise MakeSheetError(
                "make_sheet: --dailies-manifest= carries no value; supply a run.json/run.toml path",
                {"gate": "ARGV", "andon": "MakeSheetError",
                 "clause": "argument_carries_no_value", "tool": "make_sheet",
                 "flag": "--dailies-manifest"})
        if rest or len(manifest_tokens) > 1:
            extra = rest if rest else manifest_tokens[1:]
            raise MakeSheetError(
                f"make_sheet: --dailies-manifest runs standalone and accepts no extra "
                f"arguments (got {extra!r})",
                {"gate": "ARGV", "andon": "MakeSheetError",
                 "clause": "dailies_manifest_extra_arguments", "tool": "make_sheet",
                 "extra": list(extra), "argv": list(argv)})
        return run_dailies(dailies)
    args = parse_argv(rest, required=("run", "out"), optional=("frames", "channels"),
                      also_known=("dailies-manifest",), help_fn=help_text)
    frames = None
    if args.get("frames"):
        frames = []
        for raw in args["frames"].split(","):
            tok = raw.strip()
            try:
                frames.append(int(tok))
            except ValueError as exc:
                raise MakeSheetError(
                    f"make_sheet: --frames takes comma-separated integers; got {args['frames']!r}",
                    {"gate": "ARGV", "andon": "MakeSheetError",
                     "clause": "frames_flag_not_integers",
                     "flag": "--frames", "supplied": args["frames"],
                     "token": raw}) from exc
    channels = args["channels"].split(",") if args.get("channels") else None
    sheet = build_sheet(args["run"], frames=frames, channels=channels)
    out = args["out"]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    sheet.save(out)
    print("SHEET " + json.dumps({"path": os.path.abspath(out), "size": list(sheet.size),
                                 "sheet_plate": [int(v) for v in SHEET_PLATE]}))
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MAKE_SHEET")
