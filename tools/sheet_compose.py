"""sheet_compose — assemble rendered panels into a dailies sheet.

    <venv-python> tools\\sheet_compose.py <out-dir>/panels.json

Separate from the renderers because Blender's bundled Python carries no PIL. A renderer
writes `panels.json`; this reads it and composites. Nothing irreversible waits on this step,
which is why a two-step is acceptable here and would not be for a gate.

**Panels are pasted at their rendered size and never resampled.** Every camera in a row
shares one orthographic scale, so a millimetre of character is the same number of pixels in
every panel of that row and the joint insets are true 1:1. Resizing here to make a row fit
would silently destroy both properties, so a row that is too wide makes the sheet wider
rather than making the panels smaller.

The spec is generic: a title, a subtitle, and a list of rows, each row a title and a list of
panels. A panel names a body render and optionally an overlay to composite over it.

--------------------------------------------------------------------------------
The typeface is resolved here, and stated on the output line

`_font` used to be `ImageFont.truetype(os.path.join(r'C:\\Windows\\Fonts', name), size)`.
Pillow catches its own OSError, takes the BASENAME, and walks the platform's font
directories for a file of that name — measured on this rig with Pillow 12.3.0, a font
requested from a nonexistent directory came back with `.path` of `C:\\WINDOWS\\fonts\\arial.ttf`.
So the constant's value was never load-bearing; only its basename was. On a POSIX runner
`posixpath.join(r'C:\\Windows\\Fonts', 'arial.ttf')` is a RELATIVE string, so the intended
directory is never consulted at all: the sheet is typeset from whatever the basename walk
finds, with nothing said, or dies with `OSError: cannot open resource` naming neither the
directory nor the file.

`resolve_font_path` replaces both outcomes with an explicit ordered search — the
`ARMATURE_FONT_DIR` override, then the platform's own font directories, walked — and a
`FontError` naming every directory and every face tried when none resolves. The resolved
path is printed on the sheet's own `SHEET_COMPOSE_OK` line, so a substituted typeface is
stated
rather than silent.

**Which faces, and their licences.** The requested face first (a system font already on
the machine; using one is not redistributing it), then `LiberationSans` (SIL OFL 1.1) and
`NotoSans` (SIL OFL 1.1). DejaVu is deliberately NOT in that list: it is present on most
Linux boxes, but its licence document could not be fetched from the environment that wrote this,
and this repo treats a licence it cannot retrieve as NO. It is named in the refusal instead
of quietly substituted. No font binary is committed here — that would need a licence-map row
of its own, and big binaries stay out of git.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import json
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core.errors import ArmatureError  # noqa: E402
from armature_core.parts import single_path_segment  # noqa: E402
from armature_core.shotdiag import (  # noqa: E402
    FOLLOWED_NO_THRESHOLD,
    FLOOR_NOTE,
    IDENTITY_EYE_NOTE,
    ShotDiagError,
)

class SheetPopulationError(ArmatureError):
    """A panel cannot show what it was asked to show, and would not have said so.

    `if fi >= len(names): continue` dropped every requested index past the end of a
    listing. Measured 2026-09-03 on `make_gate0_sheet`: a 3-frame control and a 3-frame
    output asked for `--frames=0,8,16,24` saved a ONE-column sheet, exit 0, with nothing
    on the panel or in the record saying three of the four requested frames were absent —
    and when EVERY requested index was dropped it died instead at `cols[0][1].width` with
    a bare `IndexError` naming nothing.

    `make_identity_sheet` was given this refusal in wave 3, because dropping one silently
    shows the maintainer fewer angles than were asked for on the panel where identity is
    judged. Four siblings kept the `continue`; `require_frames` is that one refusal, in
    one place, for all of them.
    """


#: The RGB plate a sheet composites an RGBA tile over before drawing it.
#:
#: Black, which is what all five composing sheets used — hard-coded, in five copies, and
#: recorded nowhere. The maintainer's authored-RGBA decision is that "the RGB composite each
#: route actually submits is a deliberate, recorded choice", and `composite_reference`
#: records exactly that for the submitted plates (`plate_rgb_srgb` + `plate_why`), with
#: `SURVEY_PLATE = (154, 154, 157)` as the value his eye passed on the S03 kit. So a
#: reference could be composited over black on the panel while the route composited the
#: same master over mid-grey, and the panel said nothing — the difference then reads as a
#: difference in the OUTPUT. The plate is a parameter here, and every sheet prints it.
SHEET_PLATE = (0, 0, 0)


def _round_or_none(v, nd=4):
    if v is None:
        return "NOT RECORDED"
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return "NOT RECORDED"


def _shot_diagnostic_lines(rec, shot_tag):
    """Format `measure_shot` camera (first) and masked identity (after) report lines."""
    cam = rec.get("camera")
    ident = rec.get("identity")
    if ident is not None and not isinstance(cam, dict):
        raise ShotDiagError(
            "cannot render sheet diagnostic lines carrying an identity block without "
            "a camera block; camera diagnostics always precede identity",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "identity_without_camera_block",
            },
        )
    if not isinstance(cam, dict):
        return []

    out = []
    n_pairs = int(cam.get("n_pairs", 0))
    n_fired = int(cam.get("n_fired", 0))
    gt_span = _round_or_none(cam.get("gt_rot_span_deg"), 2)
    followed = cam.get("followed") or FOLLOWED_NO_THRESHOLD

    if n_fired <= 0:
        out.append(
            f"{shot_tag}.camera      fired 0/{n_pairs} pairs  NOT FIRED  (GT span {gt_span}°)"
        )
        out.append(f"{shot_tag}.camera      followed: {followed}")
    else:
        rot_stats = cam.get("rot_err_deg") or {}
        rot_med = _round_or_none(rot_stats.get("median"), 2)
        rot_p90 = _round_or_none(rot_stats.get("p90"), 2)
        ratio = cam.get("est_to_gt_rot_span_ratio")
        ratio_part = (
            f"  est/GT span {round(float(ratio), 3)}" if ratio is not None else ""
        )
        out.append(
            f"{shot_tag}.camera      fired {n_fired}/{n_pairs} pairs  "
            f"rot err med {rot_med}° / p90 {rot_p90}°  (GT span {gt_span}°){ratio_part}"
        )

        if cam.get("gt_source") == "static":
            par_stats = cam.get("static_parallax_px") or {}
            par_med = _round_or_none(par_stats.get("median"), 2)
            out.append(
                f"{shot_tag}.camera      static parallax med {par_med} px  followed: {followed}"
            )
        else:
            n_obs = int(cam.get("n_tdir_observable", 0))
            n_unobs = int(cam.get("n_rotation_only_t_unobservable", 0))
            unobs_part = (
                f" ({n_unobs} rotation-only, t unobservable)" if n_unobs > 0 else ""
            )
            if n_obs > 0:
                t_med = _round_or_none((cam.get("tdir_err_deg") or {}).get("median"), 2)
                out.append(
                    f"{shot_tag}.camera      t-dir err med {t_med}° on "
                    f"{n_obs}/{n_pairs}{unobs_part}  followed: {followed}"
                )
            else:
                out.append(
                    f"{shot_tag}.camera      t-dir unobservable on "
                    f"0/{n_pairs}{unobs_part}  followed: {followed}"
                )

    floor = cam.get("instrument_floor")
    if isinstance(floor, dict):
        fl_pairs = int(floor.get("n_pairs", n_pairs))
        fl_fired = int(floor.get("n_fired", 0))
        fl_note = floor.get("note") or FLOOR_NOTE
        if fl_fired > 0:
            fl_med = _round_or_none((floor.get("rot_err_deg") or {}).get("median"), 2)
            out.append(
                f"{shot_tag}.camera      floor (render through estimator) "
                f"rot err med {fl_med}°  {fl_note}"
            )
        else:
            out.append(
                f"{shot_tag}.camera      floor (render through estimator) "
                f"NOT FIRED  {fl_note}"
            )

    if isinstance(ident, dict):
        id_frames = int(ident.get("n_frames", 0))
        id_fired = int(ident.get("n_fired", 0))
        model_name = ident.get("model") or "DINOv2-B/14"
        score_stats = ident.get("score") or {}
        if id_fired > 0 and score_stats.get("median") is not None:
            med_part = f"med {round(float(score_stats['median']), 3)}"
        else:
            med_part = "NOT FIRED"
        fm = ident.get("floor_maxima") or {}
        decoy_part = (
            f"decoy max {round(float(fm['decoy']), 3)}"
            if fm.get("decoy") is not None
            else "decoy n/a"
        )
        bg_part = (
            f"bg max {round(float(fm['background']), 3)}"
            if fm.get("background") is not None
            else "bg n/a"
        )
        out.append(
            f"{shot_tag}.identity    masked {model_name}  "
            f"fired {id_fired}/{id_frames} frames  {med_part}  [{decoy_part} · {bg_part}]"
        )
        out.append(
            f"{shot_tag}.identity    {ident.get('reading') or IDENTITY_EYE_NOTE}"
        )

    return out


def diagnostic_lines(*records, labels=None):
    """Headline diagnostic lines from measure_* JSON records (F-79c25d9e).

    Generalises startframe/gate0's measurements block so thesis/e13/gate0 can print
    floor / tracking / smoothness / lift / clipstats under provenance. Every number is
    labelled diagnostic; these lines gate nothing.
    """
    shot_lines = []
    lines = []
    labels = labels or []
    for i, rec in enumerate(records):
        if rec is None:
            continue
        if isinstance(rec, str):
            if not os.path.isfile(rec):
                lines.append(f"diag[{labels[i] if i < len(labels) else i}]  MISSING {rec}")
                continue
            with open(rec, encoding="utf-8") as fh:
                rec = json.load(fh)
        if not isinstance(rec, dict):
            continue
        if (
            rec.get("tool") == "measure_shot"
            or isinstance(rec.get("camera"), dict)
            or isinstance(rec.get("identity"), dict)
        ):
            shot_tag = (
                labels[i]
                if i < len(labels)
                else rec.get("label") or rec.get("tool") or "shot"
            )
            shot_lines.extend(_shot_diagnostic_lines(rec, shot_tag))
            continue
        tag = labels[i] if i < len(labels) else rec.get("tool") or rec.get("quantity") or "diag"
        # measure_clip
        arms = rec.get("arms")
        if isinstance(arms, list) and arms:
            arm = arms[0]
            lines.append(
                f"{tag}.frames     {arm.get('n_frames')} / "
                f"{(arm.get('distinct') or {}).get('n_distinct')} distinct")
            fd = ((arm.get("frame_deltas") or {}).get("stats") or {})
            lines.append(f"{tag}.d(frame)   {_round_or_none(fd.get('median'), 3)}")
        # measure_tracking
        if "timing_correlation" in rec:
            lines.append(f"{tag}.r=         {_round_or_none(rec.get('timing_correlation'), 4)}")
        # measure_floor / seed_spread
        qty = rec.get("quantity")
        if qty in ("fixed_seed_floor", "seed_spread") or rec.get("mode") in (
                "fixed-seed", "seed-spread"):
            pairs = rec.get("pairs") or rec.get("per_seed") or []
            identical = sum(
                1 for p in pairs
                if isinstance(p, dict) and (
                    p.get("bit_identical") is True
                    or p.get("identical") is True
                    or (p.get("max_abs_diff") == 0)))
            lines.append(
                f"{tag}.floor      {qty or rec.get('mode')}: "
                f"{identical}/{len(pairs)} identical-frame pairs")
            ws = rec.get("window_source")
            if isinstance(ws, dict):
                lines.append(
                    f"{tag}.windows    early={ws.get('early')} late={ws.get('late')}")
        # measure_smoothness
        if rec.get("tool") == "measure_smoothness" or "keypoints_whose_per_frame_median_ROSE" in rec:
            rose = rec.get("keypoints_whose_per_frame_median_ROSE") or []
            lines.append(f"{tag}.smooth     rose={len(rose)}")
        # measure_lift
        if rec.get("tool") == "measure_lift":
            lines.append(
                f"{tag}.lift       frames={rec.get('n_frames', rec.get('frames', 'NOT RECORDED'))}")
        # generic headline keys already flattened by load_measurements
        for k in ("frames", "d(frame) med", "d(luma) med", "corr to f0", "horizon", "r="):
            if k in rec and not any(k in ln for ln in lines):
                lines.append(f"{tag}.{k:<10} {rec[k]}")
    combined = [*shot_lines, *lines]
    if combined:
        return ["", "MEASURED (diagnostics; they gate nothing)", *combined]
    return []


def load_diagnostic_record(path):
    """Load one measure_* JSON path, or None when path is omitted."""
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_rgb_over_plate(path, plate=SHEET_PLATE):
    """One RGB tile for a sheet, and the record of how its alpha was disposed of.

    Deliberately not `Image.convert("RGB")`, which drops alpha silently onto whatever RGB
    the author made invisible. This composites through the alpha, like the five copies it
    replaces — the difference is that the plate is named, returned, and printable.
    """
    with Image.open(path) as im:
        if im.mode == "1":
            # A bilevel mask. `make_sheet` special-cased this before routing here.
            im = im.convert("L")
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            src = im.convert("RGBA")
            flat = Image.new("RGB", src.size, tuple(int(v) for v in plate))
            flat.paste(src, mask=src.split()[3])
            return flat, {
                "plate_rgb_srgb": [int(v) for v in plate],
                "alpha_disposition": (f"composited over the named sheet plate "
                                      f"{tuple(int(v) for v in plate)}"),
            }
        return im.convert("RGB"), {
            "plate_rgb_srgb": None,
            "alpha_disposition": "no alpha channel in the source",
        }


def frames_by_number(names, *, where, what="frame(s)", exc=SheetPopulationError,
                     evidence=None):
    """`{frame NUMBER: name}` off a listing, or raise naming the stray.

    The `make_crop_strip.frames_by_number` shape, lifted here as ONE implementation for
    the eight `require_frames` call sites rather than a copy per sheet — wave 12,
    F-e96ed69b. (All eight pass `numbers=` derived from this function: `make_gate0_sheet`
    :177/:179, `make_identity_sheet` :128, `make_lift_sheet` :228/:230/:232,
    `make_review_clip` :161, `make_startframe_sheet` :140.)

    **The two functions differ in more than directory-versus-listing, and the difference is
    the load-bearing one** (F-90c26d7b, wave 14 — this paragraph used to say the only
    difference was the argument type). `make_crop_strip.frames_by_number` takes a DIRECTORY
    and returns paths; it also FILTERS a non-numbered PNG out of the listing and refuses
    only when nothing numbered survives. This one RAISES on a stray. Both behaviours are
    deliberate and neither is the other's bug:

    * here, the stray would be pasted into a sheet and shown to the maintainer as a frame of
      this run, under a caption naming a frame number it does not have;
    * there, the population is a frames directory this repo's own tools write contact
      strips into (`render_pose_sticks` writes `strip_every<N>.png` beside its frames), so
      raising would refuse the ordinary input — and since wave 14 the strays it drops are
      RECORDED in the sidecar and printed on the tool's own line, rather than silently
      narrowing a population whose whole product is provenance a later reader can re-cut
      from.

    `make_identity_sheet._numbered_population` carried this refusal alone; it now delegates
    here.
    """
    names = list(names)
    numbered = [n for n in names if os.path.splitext(str(n))[0].isdigit()]
    unexpected = [n for n in names if n not in set(numbered)]
    if unexpected:
        ev_unexpected = {"andon": exc.__name__,
                         "clause": "stray_png_in_the_frame_population"}
        ev_unexpected.update(evidence or {})
        ev_unexpected.update(
            gate="FRAMES", where=str(where),
            unexpected=[str(u) for u in unexpected],
            frames=sorted(str(n) for n in numbered))
        raise exc(
            f"{where} holds {len(unexpected)} PNG(s) that are not numbered {what} "
            f"({', '.join(str(u) for u in unexpected[:8])}); a stray sorts into the "
            f"population and is drawn as a tile of the run under a caption naming a frame",
            ev_unexpected)
    return {int(os.path.splitext(str(n))[0]): n for n in numbered}


def require_frames(requested, population, *, what, where, exc=SheetPopulationError,
                   numbers=None):
    """Every requested index EXISTS in `population`, or raise naming the shortfall.

    Returns the evidence dict when it holds — a gate whose passing verdict is never
    written down is a gate nobody can read.

    `numbers` switches the bound from POSITION to the frames' own NUMBERS — one
    implementation with two modes rather than a second copy of the refusal, because the
    two questions differ only in what "exists" means. A run numbered 00001..00003 holds
    no frame 0, and the positional bound (`0 <= i < n`) admits it: measured 2026-09-04,
    `make_identity_sheet` drew that run's FIRST file under the caption `f000`. Pass the
    population's frame numbers and the same evidence dict carries `frame_numbers` beside
    `missing_indices`.
    """
    requested = list(requested)
    n = len(population)
    if numbers is None:
        missing = [i for i in requested if i < 0 or i >= n]
    else:
        available = set(int(v) for v in numbers)
        missing = [i for i in requested if i not in available]
    ev = {"gate": "FRAMES", "what": what, "where": str(where), "n_frames": n,
          "requested": requested, "missing_indices": missing}
    if numbers is not None:
        ev["frame_numbers"] = sorted(int(v) for v in numbers)[:64]
    if missing or not n or not requested:
        ev["andon"] = exc.__name__
        ev["clause"] = "requested_frames_missing"
        raise exc(
            f"{where} holds {n} {what} and frame(s) {missing} of the requested "
            f"{requested} are not among them; a panel built from whichever of them happen "
            f"to exist shows fewer than were asked for and says nothing about it", ev)
    ev["verdict"] = (f"all {len(requested)} requested "
                     f"{'frame numbers' if numbers is not None else 'indices'} exist "
                     f"in {n} {what}")
    return ev


BG, INK, SUB = (22, 22, 24), (238, 238, 240), (166, 166, 172)
PAD, LABEL_H, ROW_TITLE_H, TITLE_H = 26, 54, 46, 150

#: os.pathsep-separated directories searched BEFORE the platform's own. Read at call time,
#: so a run can be pinned to a known face without editing the module.
FONT_ENV = "ARMATURE_FONT_DIR"

#: The faces this repo may typeset with, per requested name, in preference order.
FONT_ALIASES = {
    "arial.ttf": ("arial.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf"),
    "arialbd.ttf": ("arialbd.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf"),
}

#: Faces that exist on many machines and that this repo will NOT use: their licence
#: documents have not been fetched into `docs/license-map.md`, and an unretrieved licence
#: is treated as NO. Named in the refusal so the operator knows why the sheet stopped.
LICENCE_UNVERIFIED_FACES = ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf",
                            "DejaVuSansMono.ttf", "FreeSans.ttf")

_FONT_EXTS = (".ttf", ".otf", ".ttc")
_FONT_INDEX_CACHE = {}

#: Kept as a NAME only, for callers that still reference it. It is no longer consulted:
#: `platform_font_dirs()` derives the Windows directory from %WINDIR%.
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")


class FontError(ArmatureError):
    """No permitted typeface could be found. Names every path and face that was tried."""


def platform_font_dirs():
    """Where this operating system keeps its fonts. No repo constant decides this."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        return [os.path.join(windir, "Fonts"),
                os.path.join(local, "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/Library/Fonts",
                os.path.join(home, "Library", "Fonts")]
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return [os.path.join(xdg, "fonts"), "/usr/local/share/fonts", "/usr/share/fonts",
            os.path.join(home, ".fonts")]


def font_search_paths():
    """The override, then the platform. Order is the preference."""
    dirs = [d for d in os.environ.get(FONT_ENV, "").split(os.pathsep) if d.strip()]
    return dirs + list(platform_font_dirs())


def clear_font_index():
    """Forget what was found. The index is a cache, not state."""
    _FONT_INDEX_CACHE.clear()


def _font_index(dirs):
    key = tuple(dirs)
    if key in _FONT_INDEX_CACHE:
        return _FONT_INDEX_CACHE[key]
    index = {}
    for d in dirs:
        if not os.path.isdir(d):
            continue
        # Walked, not joined: Linux nests its fonts (/usr/share/fonts/truetype/<family>/),
        # so a flat join finds nothing there even when the face is installed.
        for root, _sub, files in os.walk(d):
            for f in files:
                if f.lower().endswith(_FONT_EXTS):
                    index.setdefault(f.lower(), os.path.join(root, f))
    _FONT_INDEX_CACHE[key] = index
    return index


def resolve_font_path(name):
    """The absolute path of the face to typeset `name` with, or raise naming what was tried.

    Always an absolute path this function found itself — never a bare basename handed to
    Pillow, which would let its own platform walk decide the typeface from a directory
    nobody named.
    """
    dirs = font_search_paths()
    index = _font_index(dirs)
    faces = FONT_ALIASES.get(name, (name,))
    for face in faces:
        hit = index.get(face.lower())
        if hit:
            return hit
    seen_unverified = [f for f in LICENCE_UNVERIFIED_FACES if f.lower() in index]
    note = ""
    if seen_unverified:
        note = (f" Found but NOT used: {', '.join(seen_unverified)} — no licence row in "
                f"docs/license-map.md, and an unretrieved licence is treated as NO.")
    raise FontError(
        f"no permitted typeface for {name!r}. Tried {', '.join(faces)} under "
        f"{', '.join(dirs) or '(no directories)'}.{note} Set {FONT_ENV} to a directory "
        f"holding one of them, or install an SIL OFL face (Liberation, Noto)",
        {"gate": "FONT", "andon": "FontError", "clause": "no_permitted_typeface",
         "requested": name, "faces_tried": list(faces), "directories": list(dirs),
         "found_but_licence_unverified": seen_unverified},
    )


def font(name, size):
    """A loaded face, from a path this module resolved. Raises rather than substituting."""
    return ImageFont.truetype(resolve_font_path(name), size)


def _font(name, size):
    return font(name, size)


def max_text_width(pairs):
    """The widest rendered string among `(text, font)` pairs, in pixels.

    Shared with `rig_sheet_compose` and `make_cast_sheet`, which sized themselves to their
    panels alone and cropped their own parameter lines.
    """
    ruler = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    widths = [ruler.textlength(t, font=f) for t, f in pairs if t]
    return max(widths) if widths else 0.0


def text_line_height(face, pad=4):
    """Vertical line step in pixels for a loaded Pillow font, covering ascent and descent."""
    try:
        ascent, descent = face.getmetrics()
        return max(1, int(ascent + descent + pad))
    except AttributeError:
        box = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), "Agypq", font=face)
        return max(1, int(box[3] - box[1] + pad))


def wrap_text_to_width(text, face, max_w):
    """Word-wrap `text` into lines whose rendered width under `face` stays within `max_w`."""
    words = str(text).split()
    if not words:
        return [""]
    ruler = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines, cur = [], words[0]
    for word in words[1:]:
        cand = f"{cur} {word}"
        if ruler.textlength(cand, font=face) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


def panel_col_stride(panel_w, label, face, pad=PAD, label_offset=6):
    """Horizontal stride for one panel so long labels never collide with the next panel."""
    if not label:
        return panel_w + pad
    lw = math.ceil(max_text_width([(label, face)]))
    if lw <= panel_w + pad - label_offset:
        return panel_w + pad
    return max(panel_w, lw + label_offset) + pad


def row_layout_width(panels, face, pad=PAD, label_offset=6):
    """Total row width including padding and final-panel label margin."""
    x = pad
    right = pad
    for im, label in panels:
        if label:
            lw = math.ceil(max_text_width([(label, face)]))
            right = max(right, x + label_offset + lw + pad)
        x += panel_col_stride(im.width, label, face, pad=pad, label_offset=label_offset)
        right = max(right, x)
    return right


def _panel(spec):
    with Image.open(spec["body"]) as src:
        im = src.convert("RGBA")
    if spec.get("overlay"):
        with Image.open(spec["overlay"]) as ov_src:
            ov = ov_src.convert("RGBA")
        alpha = float(spec.get("overlay_alpha", 0.92))
        ov.putalpha(ov.getchannel("A").point(lambda v: int(v * alpha)))
        im = Image.alpha_composite(im, ov)
    return im.convert("RGB")


def help_text():
    """`--help` output for sheet_compose (F-26d788b8 / F-f31fc12f)."""
    headline = ((__doc__ or "").strip().splitlines() or [None])[0]
    return "\n".join([
        "usage: <venv-python> tools/sheet_compose.py <out-dir>/panels.json",
        "",
        headline,
        "",
        "arguments:",
        "  <panels.json>  rows-schema panel layout JSON written by make_rig_sheet,",
        "                 make_skeleton_sheet, make_binding_sheet, or make_parts_sheet.",
        f"                 Override typeface search with ${FONT_ENV}.",
    ])


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if any(str(t) in ("--help", "-h") for t in args):
        print(help_text())
        raise SystemExit(0)
    if not args or not str(args[0]).strip():
        raise SheetPopulationError(
            "sheet_compose expects <panels.json> as its argument",
            {"gate": "ARGS", "andon": "SheetPopulationError",
             "clause": "sheet_spec_path_missing"})
    if len(args) > 1:
        raise SheetPopulationError(
            f"sheet_compose takes a single <panels.json> path; got {len(args)} "
            f"arguments ({args!r})",
            {"gate": "ARGS", "andon": "SheetPopulationError",
             "clause": "unexpected_extra_arguments",
             "argv": [str(t) for t in args]})
    spec_path = args[0]
    try:
        with open(spec_path, encoding="utf-8") as fh:
            spec = json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SheetPopulationError(
            f"spec {spec_path!r} cannot be read ({type(exc).__name__}: {exc})",
            {"gate": "INPUT", "andon": "SheetPopulationError",
             "clause": "sheet_spec_unreadable",
             "path": os.path.abspath(spec_path), "error": type(exc).__name__}) from exc
    if not isinstance(spec, dict):
        raise SheetPopulationError(
            f"spec {spec_path!r} must be a JSON object, got {type(spec).__name__}",
            {"gate": "INPUT", "andon": "SheetPopulationError",
             "clause": "sheet_spec_not_a_mapping",
             "path": os.path.abspath(spec_path), "read_as": type(spec).__name__})
    raw_rows = spec.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise SheetPopulationError(
            f"spec {spec_path!r} has no rows to compose",
            {"gate": "INPUT", "andon": "SheetPopulationError",
             "clause": "sheet_rows_empty", "path": os.path.abspath(spec_path)})
    for idx, r in enumerate(raw_rows):
        if not isinstance(r, dict) or not isinstance(r.get("panels"), list) or not r["panels"]:
            raise SheetPopulationError(
                f"spec {spec_path!r} row[{idx}] must carry a non-empty `panels` list",
                {"gate": "INPUT", "andon": "SheetPopulationError",
                 "clause": "sheet_rows_empty", "path": os.path.abspath(spec_path),
                 "row_index": idx})
    if not isinstance(spec.get("title"), str) or not isinstance(spec.get("out"), str):
        raise SheetPopulationError(
            f"spec {spec_path!r} must declare string `title` and `out` fields",
            {"gate": "INPUT", "andon": "SheetPopulationError",
             "clause": "sheet_spec_missing_keys", "path": os.path.abspath(spec_path)})

    out_dir = spec["out"]
    raw_filename = spec.get("filename")
    filename = "sheet.png" if raw_filename is None else raw_filename
    single_path_segment(
        filename if isinstance(filename, str) else str(filename),
        "spec.filename", SheetPopulationError,
        extra={"out": out_dir})

    f_title, f_row, f_lab = (_font("arialbd.ttf", 44), _font("arialbd.ttf", 30),
                             _font("arial.ttf", 26))

    rows = [(r.get("title", ""), [(_panel(p), p.get("label", "")) for p in r["panels"]])
            for r in raw_rows]

    # The sheet is as wide as its widest ROW **or its longest line of text**. Sizing to the
    # panels alone silently crops every title and label that overruns them, which on a sheet
    # whose whole job is carrying gate numbers to a human means the numbers are the first
    # thing to disappear — and a cropped sheet still saves, still opens, and looks fine.
    text_w = max_text_width(
        [(spec["title"], f_title), (spec.get("subtitle", ""), f_lab)]
        + [(t, f_row) for t, _ in rows]
        + [(lab, f_lab) for _, panels in rows for _, lab in panels])
    width = max(
        max(row_layout_width(panels, f_lab, pad=PAD) for _, panels in rows),
        int(PAD + text_w + PAD) + 6)
    # A ROW is as tall as its tallest panel, not as its first. Panels are pasted at their
    # rendered size and never resampled (the rule this module exists for), so a row whose
    # later panels are taller than its first used to overflow into the next row and off the
    # bottom of the sheet — cropped in silence, with the success sentinel printed.
    row_heights = [max(im.height for im, _ in panels) for _, panels in rows]
    height = TITLE_H + sum(ROW_TITLE_H + rh + LABEL_H + PAD for rh in row_heights) + PAD
    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)

    d.text((PAD, 30), spec["title"], font=f_title, fill=INK)
    d.text((PAD, 88), spec.get("subtitle", ""), font=f_lab, fill=SUB)

    y = TITLE_H
    for (title, panels), row_h in zip(rows, row_heights):
        d.text((PAD, y), title, font=f_row, fill=INK)
        y += ROW_TITLE_H
        x = PAD
        for im, label in panels:
            sheet.paste(im, (x, y))
            if label:
                d.text((x + 6, y + row_h + 12), label, font=f_lab, fill=SUB)
            x += panel_col_stride(im.width, label, f_lab, pad=PAD)
        y += row_h + LABEL_H + PAD

    # Scripts create their own output directories — two facet runs died on this, and a
    # compose step should not depend on whichever renderer happened to run first.
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)
    sheet.save(path)
    # Its OWN token -- see make_cast_sheet for the four-way collision this retires.
    print(f"SHEET_COMPOSE_OK {path} font={f_lab.path}")


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "SHEET_COMPOSE")
