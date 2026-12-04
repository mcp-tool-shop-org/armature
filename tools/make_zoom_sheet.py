#!/usr/bin/env python
"""make_zoom_sheet — native-resolution crops where structure is hardest, with their boxes.

    <venv-python> tools/make_zoom_sheet.py --frames=<painted dir> --keypoints=<keypoints.json>
           --site=LWrist --at=15,16,31,32,49,64 --out=<sheet.png> [--crop=140 --scale=4]

*Sheets locate; full size decides.* The Gate 0 sheet fits five 832x480 frames across a
page, which is where a melted hand hides. This cuts the same frames at 1:1 around a named
keypoint and magnifies with NEAREST, so what is on screen is the pixels that came back and
not an interpolation of them.

**The crop centre comes from the DRIVING signal, not from a detector.** The keypoints this
pipeline rendered as sticks are exactly where the figure was told to put its wrists, so
they locate the painted wrist without running an estimator over the output — and where the
painted figure did NOT follow, the crop shows that too, which is the more useful failure.

Every crop box is written to a sidecar. A still whose provenance is unrecorded is a
picture, not evidence.

Compensator (NAMED_COMPENSATORS): writes one PNG and one JSON under `outputs/`.
Compensator: delete them; owner: the executor session. Inputs are read-only.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core.errors import ArmatureError  # noqa: E402
from sheet_compose import PAD as SHEET_PAD  # noqa: E402

#: Gutter between zoom tiles — same PAD dailies sheets use (F-5b24109f).
TILE_GUTTER = SHEET_PAD
GUTTER_RGB = (18, 18, 20)


HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'

class ZoomSheetError(ArmatureError):
    """The zoom sheet cannot be cut as asked.

    One typed refusal for this tool, carrying an evidence dict, rather than the bare
    `SystemExit(<str>)` these checks used to raise. A bare `SystemExit` carries no
    measurement, cannot be caught by class, and is indistinguishable at the process
    boundary from argparse's own usage exit — which is the whole reason the repo's
    refusals are typed.
    """



def crop_box(cx, cy, size, width, height):
    """A `size x size` box centred on (cx, cy), shifted to stay inside the frame.

    Clamped rather than padded: a padded crop invents pixels at the edge, and a keypoint
    near the border is exactly where the interesting failures live. Returns the box and
    whether the requested centre had to move — because a crop that silently slid is a crop
    whose caption is wrong.
    """
    if size <= 0 or size > width or size > height:
        raise ZoomSheetError(
            f"crop size {size} must satisfy 1 <= size <= min({width}, {height})",
            {"gate": "ARGS", "andon": "ZoomSheetError",
             "clause": ("crop_size_not_positive" if size <= 0
                        else "crop_exceeds_frame_size"),
             "crop": size, "frame_size": [width, height]})
    half = size // 2
    x0 = int(round(cx)) - half
    y0 = int(round(cy)) - half
    x0c = max(0, min(width - size, x0))
    y0c = max(0, min(height - size, y0))
    return (x0c, y0c, x0c + size, y0c + size), (x0c != x0 or y0c != y0)


def _wrap_zoom_caption(text, cv2, font_face, font_scale, thickness, max_w):
    """Wrap zoom tile caption onto lines fitting `max_w` without truncating tokens."""
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for word in words[1:]:
        cand = f"{cur} {word}"
        if cv2.getTextSize(cand, font_face, font_scale, thickness)[0][0] <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="native-resolution crops where structure is hardest, with the boxes "
                    "they were cut from — a clip that reads well at speed can carry a "
                    "melted hand in every frame",
        epilog=HALT_EPILOG)
    ap.add_argument("--frames", required=True, help="directory of NNNNN.png frames")
    ap.add_argument("--keypoints", required=True,
                    help="the keypoints record that says where --site is, per frame")
    ap.add_argument("--site", required=True,
                    help="a name from the record's keypoint_names, e.g. LWrist / Nose")
    ap.add_argument("--at", required=True,
                    help="comma-separated frame indices (argparse eats leading minus "
                         "signs, so pass flags as --flag=value)")
    ap.add_argument("--out", required=True, help="the zoom sheet image to write")
    ap.add_argument("--crop", type=int, default=140,
                    help="the crop's side length in SOURCE pixels, centred on --site")
    ap.add_argument("--scale", type=int, default=4,
                    help="integer enlargement of each native-resolution crop")
    a = ap.parse_args(argv)

    import cv2
    import numpy as np

    if a.crop <= 0 or a.scale <= 0:
        raise ZoomSheetError(
            f"--crop={a.crop} and --scale={a.scale} must both be positive",
            {"gate": "ARGS", "andon": "ZoomSheetError",
             "clause": "zoom_size_not_positive",
             "crop": a.crop, "scale": a.scale})
    if not os.path.isdir(a.frames):
        raise ZoomSheetError(
            f"--frames {a.frames!r} is not a directory",
            {"gate": "INPUT", "andon": "ZoomSheetError",
             "clause": "frames_dir_is_not_a_directory",
             "flag": "--frames", "frames": os.path.abspath(a.frames)})

    try:
        with open(a.keypoints, encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ZoomSheetError(
            f"--keypoints {a.keypoints!r} cannot be read ({type(exc).__name__}: {exc})",
            {"gate": "INPUT", "andon": "ZoomSheetError",
             "clause": "keypoints_unreadable", "flag": "--keypoints",
             "path": os.path.abspath(a.keypoints), "error": type(exc).__name__}) from exc
    if (not isinstance(rec, dict) or not isinstance(rec.get("keypoint_names"), list)
            or not isinstance(rec.get("resolution"), list)
            or len(rec["resolution"]) != 2
            or not isinstance(rec.get("body"), list)):
        raise ZoomSheetError(
            f"--keypoints {a.keypoints!r} lacks required keypoint_names/resolution/body structure",
            {"gate": "INPUT", "andon": "ZoomSheetError",
             "clause": "keypoints_unreadable", "flag": "--keypoints",
             "path": os.path.abspath(a.keypoints)})

    names = rec["keypoint_names"]
    if a.site not in names:
        raise ZoomSheetError(
            f"--site {a.site!r} is not one of the keypoints this record was projected "
            f"with; the sheet would be located on a landmark nobody measured",
            {"gate": "SITE", "andon": "ZoomSheetError", "clause": "unknown_site",
             "site": a.site, "keypoint_names": names})
    k = names.index(a.site)

    tokens = [v.strip() for v in str(a.at).split(",") if v.strip() != ""]
    if not tokens:
        raise ZoomSheetError(
            f"--at={a.at!r} names no frame indices",
            {"gate": "ARGS", "andon": "ZoomSheetError",
             "clause": "frame_list_is_empty", "flag": "--at", "supplied": a.at})
    bad_tokens = [t for t in tokens if not t.lstrip("-").isdigit() or t.lstrip("-") == ""]
    if bad_tokens:
        raise ZoomSheetError(
            f"--at={a.at!r} carries non-integer token(s) {bad_tokens}",
            {"gate": "ARGS", "andon": "ZoomSheetError",
             "clause": "frame_index_not_an_integer", "flag": "--at",
             "supplied": a.at, "unreadable": bad_tokens})
    idx = [int(t) for t in tokens]
    n_body = len(rec["body"])
    bad_idx = [i for i in idx if not 0 <= i < n_body]
    if bad_idx:
        raise ZoomSheetError(
            f"--at={a.at!r} names frame(s) {bad_idx} outside 0..{n_body - 1}",
            {"gate": "ARGS", "andon": "ZoomSheetError",
             "clause": "frame_index_outside_the_record", "flag": "--at",
             "supplied": a.at, "out_of_range": bad_idx, "n_frames": n_body})

    tiles, cuts = [], []
    for i in idx:
        path = os.path.join(a.frames, f"{i:05d}.png")
        img = cv2.imread(path)
        if img is None:
            raise ZoomSheetError(
                f"cv2 could not read {path}; the tile it would contribute is not a crop "
                f"of anything",
                {"gate": "READ", "andon": "ZoomSheetError",
                 "clause": "frame_unreadable", "path": path, "frame": i,
                 "frames_dir": a.frames})
        h, w = img.shape[:2]
        if [w, h] != rec["resolution"]:
            raise ZoomSheetError(
                f"{path} is {w}x{h} and the keypoints were projected at "
                f"{rec['resolution']}; a crop located across resolutions points nowhere",
                {"gate": "RESOLUTION", "andon": "ZoomSheetError",
                 "clause": "frame_resolution_mismatch", "path": path, "frame": i,
                 "frame_size": [w, h], "projected_at": rec["resolution"]})
        if a.crop > w or a.crop > h:
            raise ZoomSheetError(
                f"--crop={a.crop} exceeds frame dimensions {w}x{h}",
                {"gate": "ARGS", "andon": "ZoomSheetError",
                 "clause": "crop_exceeds_frame_size", "flag": "--crop",
                 "crop": a.crop, "frame_size": [w, h]})
        cx, cy, _c = rec["body"][i][k]
        box, moved = crop_box(cx, cy, a.crop, w, h)
        cut = img[box[1]:box[3], box[0]:box[2]]
        big = cv2.resize(cut, (a.crop * a.scale, a.crop * a.scale),
                         interpolation=cv2.INTER_NEAREST)
        caption = f"f{i} {a.site}{' [clamped]' if moved else ''}"
        cap_font = cv2.FONT_HERSHEY_SIMPLEX
        cap_scale = 0.5
        cap_lines = _wrap_zoom_caption(
            caption, cv2, cap_font, cap_scale, 1, max(1, big.shape[1] - 12)
        )
        max_line_w = max(
            cv2.getTextSize(ln, cap_font, cap_scale, 1)[0][0] for ln in cap_lines
        )
        slot_w = max(big.shape[1], max_line_w + 12)
        bar_h = max(26, 8 + len(cap_lines) * 20)
        bar = np.zeros((bar_h, slot_w, 3), dtype=np.uint8)
        for li, ln in enumerate(cap_lines):
            cv2.putText(bar, ln, (6, 19 + li * 20), cap_font, cap_scale,
                        (255, 255, 255), 1, cv2.LINE_AA)
        if slot_w > big.shape[1]:
            big = cv2.copyMakeBorder(
                big, 0, 0, 0, slot_w - big.shape[1],
                cv2.BORDER_CONSTANT, value=GUTTER_RGB,
            )
        tiles.append(np.vstack([bar, big]))
        cuts.append({"frame": i, "site": a.site, "keypoint_index": k,
                     "centre_px": [cx, cy], "crop_box": list(box),
                     "clamped_to_frame": moved, "scale": a.scale,
                     "interpolation": "NEAREST"})

    # F-5b24109f: gutter between tiles so abutting crops do not fuse at the shared edge.
    if len(tiles) == 1:
        sheet = tiles[0]
    else:
        h = max(t.shape[0] for t in tiles)
        padded = [
            cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 0,
                               cv2.BORDER_CONSTANT, value=GUTTER_RGB)
            if t.shape[0] < h else t
            for t in tiles
        ]
        gap = np.full((h, TILE_GUTTER, 3), GUTTER_RGB, dtype=np.uint8)
        parts = []
        for i, t in enumerate(padded):
            if i:
                parts.append(gap)
            parts.append(t)
        sheet = np.concatenate(parts, axis=1)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    # Checked BEFORE the sidecar is written: the `_crops.json` describing the crops used
    # to survive a sheet that does not exist, because the image write was discarded and
    # the sidecar came after it. `cv2.imwrite` returns a BOOL on failure and raises
    # nothing -- measured 2026-09-04 with this venv's OpenCV on an --out naming an
    # existing directory.
    if not cv2.imwrite(a.out, sheet):
        raise ZoomSheetError(
            f"cv2 refused to write {os.path.abspath(a.out)}; the sidecar below would "
            f"describe the crops of a sheet that is not there",
            {"gate": "WRITE", "out": os.path.abspath(a.out), "site": a.site,
             "frames": idx})
    side = os.path.splitext(a.out)[0] + "_crops.json"
    with open(side, "w", encoding="utf-8") as fh:
        json.dump({"tool": "make_zoom_sheet", "frames_dir": os.path.abspath(a.frames),
                   "keypoints": os.path.abspath(a.keypoints),
                   "crop_px": a.crop, "cuts": cuts,
                   "note": ("crop centres are the DRIVING keypoints this pipeline rendered "
                            "as sticks, not detector output; where the painted figure did "
                            "not follow, the crop shows that")}, fh, indent=2)
    print("ZOOM_SHEET_OK " + json.dumps({"out": os.path.abspath(a.out), "site": a.site,
                                         "frames": idx, "sidecar": side}))
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MAKE_ZOOM_SHEET")
