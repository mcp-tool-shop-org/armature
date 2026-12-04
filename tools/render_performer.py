#!/usr/bin/env python
"""render_performer — a shaded 1080p pass of the performer performing, for the detector.

    blender -b -P tools\\render_performer.py -- --glb=<walk.glb> --motion=<walk.motion.json>
                                                --manifest=<rig_manifest.json> --out=<dir>

E09 Stage B1's instrument. The control channels a video model consumes are not what a
landmark detector consumes: MediaPipe wants a photograph of a person, so this renders the
same performance shaded and textured at full size, composed so the whole walk stays inside
the frame with the figure as large as it can be.

**The camera is solved, not typed in.** `armature_core.framing` fits the radius to the
union of every authored frame and pins the target, so the composition is derivable and can
be checked afterwards against the render's own measured extent. The banked E08 shot solved
the same way at 832x480; this is the same machinery at the detector's resolution.

**The camera basis is recorded, and that is the point of the sidecar.** MediaPipe's world
landmarks arrive in an image-aligned frame, so turning them into rig-space directions needs
to know where the camera was. Writing the basis here means the conversion downstream is
derived from the render that produced the landmarks rather than assumed — and it can be
checked against a best-fit rotation to the known ground truth, which is what E09 does.

Prints `RENDER_PERFORMER_OK`. A crashed `blender -b -P` exits 0, so that line is the
contract and `$LASTEXITCODE` proves nothing.

--------------------------------------------------------------------------------
The gates

* **the fps andon** — the scene rate is pinned on an empty scene before the import, or
  `blender_scene.import_glb` raises. glTF key times are SECONDS; importing at Blender's
  default 24 lands a 16 fps action on the wrong frames while everything else passes.
* **the framing gate** — `solve_camera` reports whether the union stays inside the frame,
  and a composition that clips the performer is refused rather than rendered. A detector
  fed a cropped figure returns landmarks for the part it can see and no error at all.
* **the coverage andon** — every written frame must actually contain the subject. A render
  of an empty backdrop is well-formed, non-empty, correctly sized and counts correctly;
  the only thing wrong with it is that nobody is in it, and a detector would then be
  measured on the background. The bound is a fraction of the FRAME, and the check runs on
  every frame rather than a sample, because the figure walks out of frame gradually.
* **the frame-count check** — as many PNGs as there are authored frames.

Compensator (NAMED_COMPENSATORS): the only world-touching act is writing PNGs and a
sidecar under `outputs/`. Compensator: delete the directory; owner: the executor session.
Inputs are opened read-only.
"""

import argparse
import hashlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

from armature_core import blender_scene, framing, parts  # noqa: E402
# F-a2630f86: `render_target_snapshot` / `require_render_target_moved` are
# `export_target_snapshot`'s twins and live beside it. The idiom is
# `rig_bake`'s and `make_parts_sheet`'s -- one implementation, imported.
import rig_character as rc  # noqa: E402
from armature_core.errors import ArmatureError, GateFailure  # noqa: E402
# Control/performer plate — ONE name with render_turnaround (F-cade389c).
from render_turnaround import WORLD_LINEAR  # noqa: E402

TOOL_VERSION = "E09.1"

#: The composition. Every one of these is a decision and belongs in the report.
#: The azimuth is the banked E08 value and the reason carries: the camera sits at `az`
#: around a performer who faces -Y, and 225 deg is a true three-quarter front. A profile
#: would occlude one arm and one leg outright, and a detector cannot regress what the
#: silhouette does not show.
AZIMUTH_DEG = 225.0
ELEVATION_DEG = 6.0
LENS_MM = 50.0
SENSOR_MM = 36.0
#: 1080p, the reading of the spec's "1080p" that a detector benefits from: the vertical
#: resolution is what sets how many pixels the figure is drawn with.
WIDTH, HEIGHT = 1920, 1080
#: Of the frame, over the union of every authored frame INCLUDING the raised hand. Chosen
#: before any measurement: large enough that the figure is drawn with as many pixels as the
#: frame allows, small enough that 1.27 body-heights of travel still fit across 16:9.
HEIGHT_FRAC = 0.70
END_X_FRAC = 0.62
TARGET_Y_FRAC = 0.52

#: A frame whose subject covers less of it than this is not a picture of the performer.
#: Measured against the FRAME, which is the thing the detector is handed.
MIN_SUBJECT_FRAC = 0.01


#: The engine identifiers this tool will accept, in the order it tries them.
#:
#: WAVE 14, F-0bf74152. This module pinned the single literal `'BLENDER_EEVEE'`. The
#: candidate list exists in the four SHEET tools precisely because that identifier is not
#: stable across Blender versions, and their `except TypeError: continue` is this repo's own
#: recorded evidence that an invalid enum name RAISES rather than being ignored -- so on a
#: Blender where the other spelling is the live one, the diagnostic sheets kept working and
#: the four tools whose pixels become control sequences and reference stacks died with an
#: untyped `TypeError`, recorded by the halt contract as "FAILED - an unhandled error" at
#: exit 1 naming a bpy property assignment. The order is the sheets' order, so a sheet and
#: a render made beside each other cannot be drawn by different engines.
ENGINE_CANDIDATES = ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE")
#: F-787129aa: opt-in Cycles for beauty / identity plates; EEVEE stays the control default.
CYCLES_CANDIDATES = ("CYCLES",)
ENGINE_CHOICES = ("eevee", "cycles")


def engine_candidates_for(choice="eevee"):
    """Candidate engine ids for --engine=eevee|cycles (F-787129aa)."""
    key = (choice or "eevee").strip().lower()
    if key == "eevee":
        return ENGINE_CANDIDATES
    if key == "cycles":
        return CYCLES_CANDIDATES
    raise ArmatureError(
        f"--engine={choice!r} is not one of {list(ENGINE_CHOICES)}",
        {"clause": "unknown_render_engine_choice", "engine": choice,
         "known": list(ENGINE_CHOICES)})


def select_engine(scene, candidates=ENGINE_CANDIDATES):
    """Set the render engine and RETURN the one actually set, else raise.

    Carried from `preview_glb.select_engine` (F-bba38f1c) rather than reinvented: the loop
    has an `else` branch, because a loop that completes without setting anything leaves the
    render on whatever the factory settings put there with no field in any record able to
    say so. `armature_core.blender_scene` is where the one implementation belongs and is
    outside this domain's globs, so the lift is FILED, not done.
    """
    for eng in candidates:
        try:
            scene.render.engine = eng
        except TypeError:
            continue
        return eng
    raise RenderGate(
        "none of the candidate render engines is valid on this Blender, so the render "
        "would be drawn by whatever the factory settings left in place",
        {"clause": "engine", "candidates": list(candidates),
         "blender": bpy.app.version_string})


def _render_status(result):
    """The render operator's status set as a sorted list of strings, `[]` if unreadable.

    WAVE 14, F-6a9a0f72. `bpy.ops.render.render(write_still=True)` returns an operator
    STATUS SET and can return `{'CANCELLED'}` without raising -- the premise this repo
    recorded in wave 12 and then read at none of its 14 render call sites. Every check
    those call sites have downstream (`os.path.isfile`, `getsize`, a re-read of the pixels)
    is a property a PREVIOUS run's file at the same path satisfies, so the operator's own
    verdict is the only clause that distinguishes "this call drew nothing" from "an older
    file is sitting where this call's output was supposed to land". An unreadable return is
    `[]`, which FAILS the `'FINISHED' in ...` clause rather than passing it.

    It is spelled once per tool rather than imported, because these modules share no
    parent inside `tools/` -- `armature_core` is where one implementation belongs and it is
    outside this domain's globs (FILED, see the wave-14 report). The census in
    `tests/test_instruments_amend_w14.py` asserts every copy is byte-identical, so the
    duplication cannot drift.
    """
    try:
        return sorted(str(s) for s in result)
    except TypeError:
        return []


class RenderGate(GateFailure):
    """A gate specific to rendering the performer for a detector."""

    gate = "RENDER"


#: WAVE 28, F-2b8afc38 -- the two operator-facing lines of `--help`, DERIVED, not typed.
#:
#: `prog` defaults to `os.path.basename(sys.argv[0])`, which under `blender -b -P` is the
#: BLENDER BINARY: every parser in this domain printed `usage: blender.exe [-h] --glb GLB
#: ...` and omitted the `-b -P tools/<name>.py --` prologue that every flag below requires,
#: so the string an operator would copy is not an invocation that works. README.md:181 is
#: the route line this spells. `description` was absent on all 20 parsers here, so `--help`
#: could not say what any tool does; it is read off this module's own docstring rather than
#: retyped, because two spellings of one sentence is how the other one goes stale.
HELP_PROG = "blender -b -P tools/render_performer.py --"
HELP_DESCRIPTION = ((__doc__ or "").strip().splitlines() or [None])[0]


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(
        prog=HELP_PROG, description=HELP_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", action="append", required=True,
                    help="the performer GLB carrying the action to render; read only")
    ap.add_argument("--motion", default=None,
                    help="an AUTHORED motion record (walk.motion.json) to frame against")
    ap.add_argument("--lift", default=None,
                    help="a SOLVED motion record (lift_clip/measure_lift output) to frame "
                         "against; used when there is no authored ground truth, as in B2")
    ap.add_argument("--manifest", required=True,
                    help="the rig's own rig_manifest.json -- the landmark table the "
                         "framing is solved against, never typed in")
    ap.add_argument("--out", required=True,
                    help="the directory the shaded frames, the empty plate and "
                         "render_provenance.json are written into. Compensator: delete "
                         "it; owner: the executor session")
    ap.add_argument("--fps", type=int, default=16,
                    help="frame rate the action is read at (default 16); glTF key times "
                         "are SECONDS, so a mismatch renders a different span")
    ap.add_argument("--floor", type=int, default=1,
                    help="1 draws a ground plane; recorded either way")
    ap.add_argument("--camera-path", default=None,  # F-82f88f23
                    help="optional keyframed orbit JSON consumed via framing.sample_camera_at "
                         "/ solve_path. Default: today's single solve_camera")
    ap.add_argument("--set", action="append", default=None,  # F-0f6135ad
                    help="owned 3D set/prop GLB imported as non-deforming scenery. "
                         "Appendable. Excluded from subject framing; "
                         "included in the render")
    ap.add_argument("--width", type=int, default=WIDTH,  # F-4d4508b0
                    help=f"frame width in pixels (default {WIDTH}); generator-legal "
                         f"multiples of 16")
    ap.add_argument("--height", type=int, default=HEIGHT,
                    help=f"frame height in pixels (default {HEIGHT}); same rule as --width")
    ap.add_argument("--review-clip", action="store_true",  # F-86b53f15
                    help="after frames gate green, shell make_review_clip on --out. "
                         "Absent: RENDER_PERFORMER_OK still carries next:")
    ap.add_argument("--engine", default="eevee", choices=ENGINE_CHOICES,  # F-787129aa
                    help="eevee (default, control speed) or cycles (opt-in beauty "
                         "renderer)")
    return ap.parse_args(argv)




# ---- wave-35 MEDIUM helpers (F-5b7048d5 / F-82f88f23 / F-938485d6 / F-cee7b569) ----

def load_camera_path(path):
    """Load a keyframed orbit camera path JSON (F-82f88f23).

    Schema is framing.normalize_camera_keys: list of {frame, azimuth_deg,
    elevation_deg, radius, target[3]} or {"keys": [...]}. Absent path => None
    (today's solve_camera default).
    """
    import json as _json
    from armature_core import framing as _framing
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        raw = _json.load(fh)
    keys = raw["keys"] if isinstance(raw, dict) and "keys" in raw else raw
    return _framing.normalize_camera_keys(keys)


def subject_glbs(args):
    """Normalise appendable --glb into an ordered list (F-5b7048d5)."""
    glbs = getattr(args, "glb", None)
    if glbs is None:
        return []
    if isinstance(glbs, (list, tuple)):
        return list(glbs)
    return [glbs]


def glb_provenance_records(glbs, sha_fn):
    """One provenance row per source GLB with sha256 (F-5b7048d5)."""
    import os as _os
    return [{"index": i, "glb": _os.path.abspath(g), "sha256": sha_fn(g)}
            for i, g in enumerate(glbs)]


DEFAULT_SUBPROCESS_TIMEOUT_S = 300


def _require_child_script(script_path, *, clause, label):
    import os as _os
    if not _os.path.isfile(script_path):
        raise ArmatureError(
            f"{label} not found at {script_path}",
            {"clause": clause, "script": script_path})


def _run_child_script(exe, script_path, args, *, timeout_s, timeout_clause, exec_clause):
    import subprocess as _sp
    cmd = [exe, script_path, *args]
    try:
        return _sp.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except _sp.TimeoutExpired as exc:
        raise ArmatureError(
            f"child script {script_path!r} timed out after {timeout_s}s",
            {"clause": timeout_clause, "script": script_path, "python": exe,
             "timeout_s": timeout_s}) from exc
    except OSError as exc:
        raise ArmatureError(
            f"failed to launch {script_path!r} ({type(exc).__name__}: {exc})",
            {"clause": exec_clause, "script": script_path, "python": exe,
             "error": type(exc).__name__}) from exc


def resolve_cpython_executable(python_exe=None):
    """Resolve CPython interpreter for child Pillow/CV2 scripts launched under Blender (F-c63248a0).

    Precedence: explicit `python_exe` -> `ARMATURE_PYTHON` env -> `<repo>/.venv` -> `sys.executable`.
    """
    import os as _os
    import sys as _sys

    if python_exe:
        return python_exe
    env_py = (_os.environ.get("ARMATURE_PYTHON") or "").strip()
    if env_py:
        return env_py
    repo_root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    for rel in (
        _os.path.join(".venv", "Scripts", "python.exe"),
        _os.path.join(".venv", "bin", "python"),
        _os.path.join(".venv", "bin", "python3"),
    ):
        cand = _os.path.join(repo_root, rel)
        if _os.path.isfile(cand):
            return cand
    return _sys.executable


def maybe_compose_panels(panels_json, *, compose=True, python_exe=None,
                         timeout_s=DEFAULT_SUBPROCESS_TIMEOUT_S):
    """Optionally spawn the repo venv sheet_compose on panels.json (F-938485d6 / F-c63248a0).

    Default compose=True. panels.json remains the compensator-friendly intermediate.
    Returns a record with sheet path / skipped reason; never launches Blender.
    """
    import json as _json
    import os as _os

    panels_json = _os.path.abspath(panels_json)
    if not compose:
        return {"composed": False, "panels": panels_json, "sheet": None,
                "reason": "--no-compose"}
    if not _os.path.isfile(panels_json):
        raise ArmatureError(
            f"panels.json missing at {panels_json}; cannot compose",
            {"clause": "panels_json_missing_for_compose", "panels": panels_json})
    out_dir = _os.path.dirname(panels_json)
    filename = "sheet.png"
    try:
        with open(panels_json, encoding="utf-8") as _fh:
            _spec = _json.load(_fh)
        if isinstance(_spec, dict):
            if isinstance(_spec.get("out"), str) and _spec["out"].strip():
                out_dir = _spec["out"]
            if isinstance(_spec.get("filename"), str) and _spec["filename"].strip():
                filename = _spec["filename"]
    except (OSError, ValueError):
        pass
    tools_dir = _os.path.dirname(_os.path.abspath(__file__))
    compose_py = _os.path.join(tools_dir, "sheet_compose.py")
    if not _os.path.isfile(compose_py):
        # Sibling name used by some sheets.
        alt = _os.path.join(tools_dir, "rig_sheet_compose.py")
        compose_py = alt if _os.path.isfile(alt) else compose_py
    _require_child_script(compose_py, clause="compose_script_missing",
                          label="sheet_compose.py")
    exe = resolve_cpython_executable(python_exe)
    proc = _run_child_script(
        exe, compose_py, [panels_json], timeout_s=timeout_s,
        timeout_clause="compose_panels_timed_out",
        exec_clause="compose_panels_exec_failed")
    if proc.returncode != 0:
        raise RenderGate(
            f"sheet_compose failed with exit code {proc.returncode} (python={exe!r}): "
            f"{(proc.stderr or proc.stdout or '').strip()[:300]}. Under Blender's "
            f"bundled Python (no Pillow), set ARMATURE_PYTHON=<venv-python> or pass "
            f"--no-compose",
            {"gate": RenderGate.gate, "andon": "RenderGate",
             "clause": "compose_panels_failed", "script": compose_py,
             "python": exe,
             "returncode": proc.returncode, "panels": panels_json,
             "stdout_tail": (proc.stdout or "")[-500:],
             "stderr_tail": (proc.stderr or "")[-500:]})
    sheet = _os.path.abspath(_os.path.join(out_dir, filename))
    return {
        "composed": True,
        "panels": panels_json,
        "sheet": sheet if _os.path.isfile(sheet) else None,
        "returncode": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-500:],
        "stderr_tail": (proc.stderr or "")[-500:],
        "compose_py": compose_py,
        "python": exe,
    }


def review_clip_next(frames_dir, out_dir=None):
    """Invocation string / record for make_review_clip (F-cee7b569 / F-c63248a0)."""
    import os as _os
    frames_dir = _os.path.abspath(frames_dir)
    out = _os.path.abspath(out_dir) if out_dir else _os.path.join(
        _os.path.dirname(frames_dir), "review")
    return {
        "tool": "make_review_clip",
        "next": f"<venv-python> tools/make_review_clip.py --frames={frames_dir} --out={out}",
        "frames_dir": frames_dir,
        "out": out,
    }


def maybe_run_review_clip(frames_dir, *, enabled=False, out_dir=None, python_exe=None,
                          timeout_s=DEFAULT_SUBPROCESS_TIMEOUT_S):
    """Optionally shell make_review_clip after preview frames gate green (F-cee7b569 / F-c63248a0)."""
    import os as _os
    nxt = review_clip_next(frames_dir, out_dir=out_dir)
    if not enabled:
        return dict(nxt, ran=False, reason="--review-clip not set")
    tools_dir = _os.path.dirname(_os.path.abspath(__file__))
    clip_py = _os.path.join(tools_dir, "make_review_clip.py")
    _require_child_script(clip_py, clause="review_clip_script_missing",
                          label="make_review_clip.py")
    exe = resolve_cpython_executable(python_exe)
    proc = _run_child_script(
        exe, clip_py, [f"--frames={nxt['frames_dir']}", f"--out={nxt['out']}"],
        timeout_s=timeout_s,
        timeout_clause="review_clip_timed_out",
        exec_clause="review_clip_exec_failed")
    if proc.returncode != 0:
        raise RenderGate(
            f"make_review_clip failed with exit code {proc.returncode} (python={exe!r}): "
            f"{(proc.stderr or proc.stdout or '').strip()[:300]}. Under Blender's "
            f"bundled Python (no Pillow), set ARMATURE_PYTHON=<venv-python> or omit "
            f"--review-clip",
            {"gate": RenderGate.gate, "andon": "RenderGate",
             "clause": "review_clip_failed", "script": clip_py,
             "python": exe,
             "returncode": proc.returncode,
             "stdout_tail": (proc.stdout or "")[-500:],
             "stderr_tail": (proc.stderr or "")[-500:]})
    return dict(nxt, ran=True, returncode=proc.returncode,
                python=exe,
                stdout_tail=(proc.stdout or "")[-500:],
                stderr_tail=(proc.stderr or "")[-500:])


def import_set_glbs(scene, set_paths, *, expected_fps, sha_fn):
    """Import owned set GLBs as scenery-not-subject (F-0f6135ad / F-91411b51).

    Armatures are hide_render; meshes stay visible. Framing callers must NOT pass
    returned meshes into the subject solve. Shared by render_performer, preview_walk,
    render_start_frame, and render_turnaround.
    """
    records, meshes, arms = [], [], []
    for sp in (set_paths or []):
        path = os.path.abspath(sp)
        if not os.path.isfile(path):
            raise RenderGate(
                f"--set={sp!r} is not a file at {path}",
                {"clause": "set_glb_is_not_a_file", "set": path, "set_as_typed": sp})
        sm, sa, sinfo = blender_scene.import_glb(path, expected_fps=expected_fps)
        for arm in sa:
            arm.hide_render = True
            arms.append(arm)
        visible = blender_scene.render_visible_meshes(scene, sm)
        meshes.extend(visible)
        records.append({
            "glb": path, "sha256": sha_fn(path),
            "meshes": [o.name for o in visible],
            "armatures_hidden": [o.name for o in sa],
            "import_info": sinfo,
        })
    return {"records": records, "meshes": meshes, "arms": arms}


def write_camera_path(*, out_path, n_frames, azimuth_start_deg, azimuth_end_deg,
                      elevation_deg, radius, target, keys=None):
    """Author a framing.normalize_camera_keys record (F-dec5af66).

    Pure aside from writing ``out_path``. Either pass explicit ``keys``, or build a
    two-key azimuth sweep from start/end over ``n_frames``.
    """
    from armature_core import framing as _framing
    if keys is None:
        n = max(int(n_frames), 1)
        last = max(n - 1, 0)
        tgt = list(target)
        keys = [
            {"frame": 0, "azimuth_deg": float(azimuth_start_deg),
             "elevation_deg": float(elevation_deg), "radius": float(radius),
             "target": tgt},
            {"frame": last, "azimuth_deg": float(azimuth_end_deg),
             "elevation_deg": float(elevation_deg), "radius": float(radius),
             "target": list(tgt)},
        ]
    normalised = _framing.normalize_camera_keys(keys)
    payload = {
        "tool": "write_camera_path",
        "schema": "framing.normalize_camera_keys",
        "keys": normalised,
    }
    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, allow_nan=False)
    return {"path": out_abs, "n_keys": len(normalised), "keys": normalised}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def body_cloud(world, lo, hi):
    """Points that must stay in frame for one authored frame.

    The ground truth carries landmarks, and landmarks under-report the SILHOUETTE: this
    character's torso is wider than his shoulder landmarks, so the rest bbox's own
    half-extents are hung on the hips as a bound. Under-reporting here would frame him
    correctly on paper and clip his shoulder in the render. Lifted in form from E08's
    banked `make_shot_spec.body_cloud` rather than re-derived.
    """
    pts = [tuple(v) for v in world.values() if isinstance(v, list) and len(v) == 3]
    hx, hy = 0.5 * (hi[0] - lo[0]), 0.5 * (hi[1] - lo[1])
    hips = tuple(world["hips"])
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            pts.append((hips[0] + sx * hx, hips[1] + sy * hy, hips[2]))
    return pts


def _pixels(path):
    img = bpy.data.images.load(path)
    try:
        return np.array(img.pixels[:], dtype=np.float32).reshape(-1, 4)[:, :3].copy()
    finally:
        bpy.data.images.remove(img)


def gate_coverage(paths, empty_plate, min_frac=MIN_SUBJECT_FRAC):
    """ANDON — the performer is actually in every frame that was written.

    **The invariant nothing else here bounds.** The frame count is right, the files are
    non-empty, the resolution is right and the camera solves perfectly on a render with
    nobody in it; the only thing wrong with such a render is that it is a picture of a
    floor, and a detector measured on it would be measured on a floor.

    **Measured against an empty plate, and the first version was not.** That one counted
    pixels differing from the frame's own modal colour, which on a scene with a ground
    plane reads about 0.63 whether the character is there or not — the floor supplies the
    non-modal pixels by itself. A check that returns a healthy number on the failure it
    exists to catch is not a check. The plate is the same camera, the same lights and the
    same floor with the character hidden, rendered once because none of those move, so the
    difference is the subject and nothing else.

    **The gate owns its threshold; a caller may only tighten it.** ROUTED 2026-09-04 from
    core-gates' threshold-argument family (the same shape they applied to four rig gates):
    a tolerance the caller can LOOSEN is a gate the caller can switch off, one keyword at a
    time, with the record still reporting that the gate ran and passed. `MIN_SUBJECT_FRAC`
    is a decision about what a picture of the performer IS, and it belongs to the gate.
    Passing a smaller `min_frac` (a stricter bar) is allowed and recorded; passing a larger
    one raises here, before a single pixel is read.
    """
    # F-f25774c2, wave 22 — THE ONE IMPLEMENTATION OF THIS COMPARISON. The guard was
    # spelled inline as `if min_frac > MIN_SUBJECT_FRAC`, where the repo has exactly one
    # `armature_core.parts.tightened` (parts.py:353) whose own docstring records the
    # measurement that motivates it: `float("nan") > 1e-4` is False, so a NaN was
    # accepted as a tightening. RE-MEASURED on `e8263a3` against `MIN_SUBJECT_FRAC`: the
    # inline guard does NOT fire for `min_frac=nan` or `min_frac=-1.0`, both of which
    # `parts.tightened` refuses with a typed gate — and with a NaN floor this gate's own
    # refusal clause below (`if worst["frac"] < min_frac`) is False for EVERY frame
    # (`0.0 < nan` is False), so `gate_coverage` returns its PASS verdict over a set of
    # frames with nobody in them: precisely the failure the docstring above says it
    # exists to catch ("the only thing wrong with such a render is that it is a picture
    # of a floor"). Sixth member of the family F-196c4257 routed — `author_walk`'s Gates
    # F/A/SPACE and `lift_solve`'s Gates SPACE/ARRIVED all go through `parts.tightened`,
    # and this gate, whose docstring cites that same routed sweep, kept the inline
    # comparison. Finiteness and the tightening DIRECTION are asked by the one
    # implementation, before a single pixel is read.
    ev_bound = {"gate": RenderGate.gate, "sub_gate": "COVERAGE",
                "andon": RenderGate.__name__, "who": "render_performer",
                "clause": "min_frac_may_only_tighten",
                "requested_min_fraction": min_frac,
                "gate_floor": MIN_SUBJECT_FRAC}
    min_frac = parts.tightened("min_frac", min_frac, MIN_SUBJECT_FRAC, RenderGate,
                               ev_bound)
    # WAVE 25, F-8c2ad415, the second half -- THE VACUITY THIS GATE COULD NOT SEE.
    # `worst` is seeded `{"frame": None, "frac": 1.0}` and updated ONLY inside the
    # loop below, so on an empty plan the refusal clause reads `1.0 < 0.01` -- False
    # -- and this function RETURNS `{'min_fraction': 0.01, 'worst': {'frame': None,
    # 'frac': 1.0}, 'verdict': 'min 1.0000 at frame None over 0 frames'}`: a full
    # PASS over zero frames from the gate whose stated job is that the performer is
    # in every frame. MEASURED in this worktree with the module loaded under
    # `blender_stub` and a real 16x16 empty plate.
    #
    # The empty-record refusal in `main` shields this today, which is exactly why
    # the clause belongs HERE as well: a gate whose andon is load-bearing only in
    # another statement's presence is the direction docs/engineering-rules.md#gates-raise-inside-the-step rules against, and
    # the next caller of this function would inherit the vacuity. Same family as
    # F-1dd37d93 (Gate D on `{}` vs `{}`) and F-2c39d08d (two empty weight dicts).
    if not paths:
        raise RenderGate(
            "gate COVERAGE was asked to rule over zero frames: `worst` never leaves "
            "its seed, so the gate would report its strongest verdict -- min 1.0000 "
            "-- about a plan with no performance in it at all",
            {"gate": RenderGate.gate, "sub_gate": "COVERAGE",
             "andon": RenderGate.__name__, "who": "render_performer",
             "clause": "coverage_has_no_frames_to_rule_on",
             "n_frames": 0, "min_fraction": min_frac,
             "empty_plate": empty_plate})
    base = _pixels(empty_plate)
    per_frame, worst = [], {"frame": None, "frac": 1.0}
    for i, p in enumerate(paths):
        px = _pixels(p)
        # 1/255 per channel: below one 8-bit step is not a subject, it is quantisation.
        diff = np.abs(px - base).max(axis=1) > (1.0 / 255.0)
        frac = float(diff.mean())
        per_frame.append(frac)
        if frac < worst["frac"]:
            worst = {"frame": i, "frac": frac}
    ev = {"gate": RenderGate.gate, "sub_gate": "COVERAGE",
          "min_fraction": min_frac, "worst": worst,
          "empty_plate": empty_plate, "per_frame_subject_fraction": per_frame,
          "note": ("fraction of pixels differing from an empty-plate render of the same "
                   "camera, lights and floor with the character hidden; a frame with "
                   "nobody in it reads 0 while passing every count-based check")}
    if worst["frac"] < min_frac:
        raise RenderGate(
            f"frame {worst['frame']} differs from the empty plate over only "
            f"{worst['frac']:.5f} of the image (floor {min_frac}); the performer is not "
            f"in it and a detector run on this would be measured on the backdrop", ev)
    ev["verdict"] = (f"min {worst['frac']:.4f} at frame {worst['frame']} over "
                     f"{len(paths)} frames")
    return ev


def main():
    started = time.time()
    a = parse_args()
    out = os.path.abspath(a.out)

    if not (a.motion or a.lift):
        raise RenderGate(
            "give either --motion (authored ground truth) or --lift (a solved record); the "
            "camera is SOLVED against where the body actually goes, and framing a "
            "performance against nothing would fit the rest pose and clip the performance",
            {"clause": "no_motion_source_given"})
    with open(a.manifest, encoding="utf-8") as fh:
        rig = json.load(fh)
    lo, hi = rig["bbox"]["lo"], rig["bbox"]["hi"]

    if a.motion:
        with open(a.motion, encoding="utf-8") as fh:
            gt = json.load(fh)["ground_truth"]
        clouds = [body_cloud(rec["world"], lo, hi) for rec in gt]
        frame_source = {"kind": "authored", "path": os.path.abspath(a.motion)}
    else:
        # No ground truth exists for a generated clip, so the framing cloud is computed
        # from the SOLVED rotations through the same kinematics the solver inverts —
        # `lift_solve.fk_sites` — rather than from the rest pose, which would frame a
        # standing figure and clip whatever the performance actually did.
        from armature_core import lift_solve as LS  # noqa: E402  (only this branch needs it)
        rest = {}
        for name, rec in rig["landmarks"].items():
            p = rec["p"] if isinstance(rec, dict) and "p" in rec else rec
            if isinstance(p, (list, tuple)) and len(p) == 3:
                rest[name] = tuple(float(v) for v in p)
        with open(a.lift, encoding="utf-8") as fh:
            frames = json.load(fh)["frames"]
        clouds = []
        for fr in frames:
            placed = LS.fk_sites(rest, {
                "local": {k: tuple(map(tuple, v)) for k, v in fr["local"].items()},
                "root": {"hips_delta_translation": tuple(fr["root"])}})
            world = {k: list(v) for k, v in placed.items()}
            # `body_cloud` hangs the torso's own half-extents on "hips"; the solver's site
            # list calls that landmark "crotch". Aliased rather than renamed, so the two
            # vocabularies stay each correct in their own module.
            world["hips"] = world["crotch"]
            clouds.append(body_cloud(world, lo, hi))
        frame_source = {"kind": "solved_lift", "path": os.path.abspath(a.lift)}

    count = len(clouds)
    # WAVE 25, F-8c2ad415 -- THE EMPTY RECORD, REFUSED WHERE IT IS READ.
    # `clouds` is built at the two branches above from a JSON list nothing
    # bounds, and `clouds[-1]` on an empty one raises `IndexError`. MEASURED in
    # this worktree by driving this file's own `__main__` handler with that
    # exception through `blender_stub.exit_code_of_main_block`:
    # `RENDER_PERFORMER_HALT {"outcome": "FAILED -- an unhandled error",
    # "gate": null, "error": "IndexError", "message": "list index out of range",
    # "evidence": null}` at exit 1 -- no gate, no clause, no operand, and the halt
    # contract's own three-outcome rule (a deliberate refusal exits 2, a crash
    # exits 1) recording an ordinary input mistake as a crash.
    #
    # Above `clouds[-1]` AND above `os.makedirs` further down, so a truncated
    # record leaves nothing behind.
    if count == 0:
        raise RenderGate(
            f"the {frame_source['kind']} motion record at "
            f"{frame_source['path']} carries no frames: there is no performance "
            f"to frame, to render or to measure, and every gate below this line "
            f"would rule over an empty plan",
            {"gate": RenderGate.gate, "sub_gate": "FRAMES",
             "andon": RenderGate.__name__, "who": "render_performer",
             "clause": "motion_record_has_no_frames",
             "source": frame_source["path"], "source_kind": frame_source["kind"],
             "n_frames": 0})
    all_points = [p for c in clouds for p in c]
    end_points = clouds[-1]

    from render_start_frame import require_frame_size  # noqa: E402 — shared bound
    width, height = require_frame_size(
        int(getattr(a, "width", WIDTH)), int(getattr(a, "height", HEIGHT)),
        who="render_performer", module_frame=(WIDTH, HEIGHT),
        gate=RenderGate, gate_id="PERFORMER_FRAME")

    cam_keys = load_camera_path(getattr(a, "camera_path", None))
    path_rec = None
    if cam_keys:
        # F-82f88f23: authored path wins over the single-orbit solve default.
        path_rec = framing.solve_path(
            all_points, cam_keys, LENS_MM, SENSOR_MM, width, height,
            require_in_frame=True)
        sample0 = framing.sample_camera_at(cam_keys, 0)
        sol = framing.solve_camera(
            all_points, end_points, sample0["azimuth_deg"], sample0["elevation_deg"],
            LENS_MM, SENSOR_MM, width, height,
            height_frac=HEIGHT_FRAC, end_x_frac=END_X_FRAC,
            target_y_frac=TARGET_Y_FRAC)
        sol = dict(sol)
        sol["camera_path"] = path_rec
    else:
        sol = framing.solve_camera(all_points, end_points, AZIMUTH_DEG, ELEVATION_DEG,
                                   LENS_MM, SENSOR_MM, width, height,
                                   height_frac=HEIGHT_FRAC, end_x_frac=END_X_FRAC,
                                   target_y_frac=TARGET_Y_FRAC)
    if not sol["in_frame"]:
        raise RenderGate(
            f"the solved composition puts part of the performance outside the frame: "
            f"x {sol['achieved']['union_x']} y {sol['achieved']['union_y']}. A detector "
            f"fed a clipped figure returns landmarks for the part it can see and no "
            f"error at all", {"clause": "performance_outside_the_frame", "solution": sol})

    target, radius = tuple(sol["target"]), float(sol["radius"])

    # ---- fps FIRST, on an empty scene, before the import. glTF key times are seconds.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    blender_scene.set_frame_rate(scene, a.fps)
    glbs = subject_glbs(a)
    primary = glbs[0]
    meshes, arms, info = blender_scene.import_glb(primary, expected_fps=a.fps)
    for extra in glbs[1:]:
        blender_scene.import_glb(extra, expected_fps=a.fps)
    subjects_prov = glb_provenance_records(glbs, _sha256)
    set_pack = import_set_glbs(
        scene, getattr(a, "set", None), expected_fps=a.fps, sha_fn=_sha256)

    engine = select_engine(scene, engine_candidates_for(getattr(a, "engine", "eevee")))
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"
    scene.frame_start, scene.frame_end = 1, count

    world = bpy.data.worlds.new("performer")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (*WORLD_LINEAR, 1.0)

    key = bpy.data.lights.new("key", type="SUN")
    key.energy = 3.2
    ko = bpy.data.objects.new("key", key)
    scene.collection.objects.link(ko)
    ko.rotation_euler = (math.radians(58), 0.0, math.radians(-25))
    fill = bpy.data.lights.new("fill", type="SUN")
    fill.energy = 1.1
    fo = bpy.data.objects.new("fill", fill)
    scene.collection.objects.link(fo)
    fo.rotation_euler = (math.radians(65), 0.0, math.radians(150))

    if a.floor:
        ground = bpy.data.meshes.new("ground")
        ground.from_pydata([(-20, -20, 0), (20, -20, 0), (20, 20, 0), (-20, 20, 0)], [],
                           [(0, 1, 2, 3)])
        gob = bpy.data.objects.new("ground", ground)
        scene.collection.objects.link(gob)
        # Same filter as render_start_frame.py:435 and render_turnaround: the ground
        # plane's height is a MEASUREMENT of the subject, and the glTF importer's hidden
        # radius-1.0 Icosphere sits at the origin, so an unfiltered `min(zs)` puts the
        # floor a metre under a character standing on it and nothing reports the gap.
        zs = [(o.matrix_world @ Vector(c)).z
              for o in blender_scene.render_visible_meshes(scene, meshes)
              for c in o.bound_box]
        if not zs:
            raise RenderGate(
                "the GLB imported no render-visible mesh, so the floor has no height to "
                "sit at", {"clause": "glb_has_no_render_visible_mesh",
                           "glb": primary, "mesh_objects": [o.name for o in meshes]})
        gob.location = (0.0, 0.0, min(zs))

    # Every refusal above this line can fire before a single pixel exists; the output
    # directory is created HERE so a halt does not leave an empty one behind for a
    # later run to read as a used one (F-8d2b9d7d). Nothing between the old site and
    # this one writes.
    os.makedirs(out, exist_ok=True)          # scripts create their own output directories

    cam_data = bpy.data.cameras.new("performer_cam")
    cam_data.lens, cam_data.sensor_fit, cam_data.sensor_width = LENS_MM, "AUTO", SENSOR_MM
    cam_data.clip_start, cam_data.clip_end = 0.01, 100.0
    cam = bpy.data.objects.new("performer_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.matrix_world = blender_scene.orbit_matrix(Vector(target), radius,
                                                  ELEVATION_DEG, AZIMUTH_DEG)

    position = framing.camera_position(target, radius, ELEVATION_DEG, AZIMUTH_DEG)
    right, up, back = framing.camera_basis(target, position)

    paths = []
    for i in range(count):
        blender_scene.set_scene_frame(scene, i)
        p = os.path.join(out, f"{i:05d}.png")
        print(
            f"render_performer frame {i + 1}/{count}  "
            f"elapsed {time.time() - started:.1f}s -> {os.path.basename(p)}",
            file=sys.stderr, flush=True)
        _before = rc.render_target_snapshot(p)
        scene.render.filepath = p
        render_result = bpy.ops.render.render(write_still=True)
        # WAVE 14, F-6a9a0f72: the render operator's STATUS SET, read. The existence and
        # size checks below are properties a PREVIOUS run's file at the same path satisfies;
        # only the operator's own verdict says whether THIS call drew anything. Shape carried
        # from `rig_bake.py`'s `if 'FINISHED' not in result`.
        _status = _render_status(render_result)
        if "FINISHED" not in _status:
            raise RenderGate(
                f"the render operator did not report FINISHED for "
                f"{os.path.basename(p)}; it returned {_status!r}, and any file at "
                f"that path is then the previous run's",
                {"clause": "operator_status", "status": _status,
                 "path": os.path.abspath(p),
                 # F-d6042cf6: where the partial run is, and its named undo.
                 "out": os.path.dirname(os.path.abspath(p)),
                 "compensator": "delete --out; owner: the executor session"})
        rc.require_render_target_moved(
            p, _before, RenderGate,
            {"gate": RenderGate.gate, "sub_gate": "RENDER_TARGET",
             "who": "render_performer"})
        paths.append(p)

    # The population is the PLAN, not whatever is in the directory — the shape
    # `preview_walk.py:167` carries, under a comment naming this exact failure. MEASURED
    # 2026-09-04 (F-ed1dfdb5) on the superseded two lines
    #
    #     written = sorted(f for f in os.listdir(out) if f.startswith("0") ...)
    #     if len(written) != count: raise RenderGate(f"wrote {len(written)} frames ...")
    #
    # a 16-frame run into an `--out` already holding a stale `00099.png`, with `00007.png`
    # never written, gives `len(written) == 16 == count` and the gate does NOT fire; and a
    # 16-frame run into a directory holding 33 stale frames prints "wrote 33 frames" about
    # a run that wrote 16. A zero-byte frame passed either way, because nothing read
    # `getsize`. `paths` is built two lines above and is the list the render wrote against.
    missing = [p for p in paths if not os.path.isfile(p)]
    empty = [p for p in paths
             if p not in missing and os.path.getsize(p) == 0]
    planned_names = {os.path.basename(p) for p in paths}
    # `.lower().endswith` and not `.endswith` (F-ffdb6d4d). MEASURED 2026-09-04: this
    # test was case-SENSITIVE while the consumers that list frames downstream
    # (`encode_control.py:126`, `invert_frames.py:70`) match case-INSENSITIVELY, so a
    # frame arriving as `.PNG` -- an operator copy, a tool from another pipeline -- was
    # absent from this record (which then said nothing unexpected was in the directory)
    # while a consumer picked it up and encoded it into the clip. The sibling renderer
    # `preview_walk` now derives the same population.
    strays = sorted(f for f in os.listdir(out)
                    if f.lower().endswith(".png") and f not in planned_names
                    and f != "empty_plate.png")
    if missing or empty:
        raise RenderGate(
            f"the performance is not complete: {len(missing)} of {count} frames were "
            f"never written {[os.path.basename(p) for p in missing[:8]]} and "
            f"{len(empty)} are zero bytes {[os.path.basename(p) for p in empty[:8]]}",
            {"clause": "performance_is_incomplete", "out": os.path.abspath(out),
             "compensator": "delete --out; owner: the executor session", "planned": count,
             "missing": [os.path.basename(p) for p in missing],
             "empty": [os.path.basename(p) for p in empty],
             "unexpected_files_in_out_dir": strays})

    # ---- the empty plate the coverage andon measures against: same camera, same lights,
    # same floor, character hidden. One frame, because none of those move.
    for o in meshes + arms:
        o.hide_render = True
    empty_plate = os.path.join(out, "empty_plate.png")
    print(
        f"render_performer empty_plate 1/1  "
        f"elapsed {time.time() - started:.1f}s -> {os.path.basename(empty_plate)}",
        file=sys.stderr, flush=True)
    _before = rc.render_target_snapshot(empty_plate)
    scene.render.filepath = empty_plate
    render_result = bpy.ops.render.render(write_still=True)
    # WAVE 14, F-6a9a0f72: the render operator's STATUS SET, read. The existence and
    # size checks below are properties a PREVIOUS run's file at the same path satisfies;
    # only the operator's own verdict says whether THIS call drew anything. Shape carried
    # from `rig_bake.py`'s `if 'FINISHED' not in result`.
    _status = _render_status(render_result)
    if "FINISHED" not in _status:
        raise RenderGate(
            f"the render operator did not report FINISHED for "
            f"{os.path.basename(empty_plate)}; it returned {_status!r}, and any file at "
            f"that path is then the previous run's",
            {"clause": "operator_status", "status": _status,
             "path": os.path.abspath(empty_plate),
             # F-d6042cf6: where the partial run is, and its named undo.
             "out": os.path.dirname(os.path.abspath(empty_plate)),
             "compensator": "delete --out; owner: the executor session"})
    rc.require_render_target_moved(
        empty_plate, _before, RenderGate,
        {"gate": RenderGate.gate, "sub_gate": "RENDER_TARGET",
         "who": "render_performer"})

    for o in meshes + arms:
        o.hide_render = False

    gate_cov = gate_coverage(paths, empty_plate)

    side = os.path.join(out, "render_provenance.json")
    with open(side, "w", encoding="utf-8") as fh:
        json.dump({
            "tool": "render_performer", "tool_version": TOOL_VERSION,
            "blender": blender_scene.blender_provenance(),
            "source": {"glb": os.path.abspath(primary), "sha256": _sha256(primary),
                       "subjects": subjects_prov,
                       "sets": set_pack["records"],
                       "camera_path": getattr(a, "camera_path", None),
                       "framed_against": frame_source,
                       "manifest": os.path.abspath(a.manifest)},
            "resolution": [width, height], "frames": count, "fps": a.fps,
            # the engine ACTUALLY set, from `select_engine`'s return (F-0bf74152).
            "engine": engine,
            "engine_choice": getattr(a, "engine", "eevee"),
            "unexpected_files_in_out_dir": strays,
            "unexpected_files_rule": (
                "every file in --out whose name ends in .png, compared "
                "case-INSENSITIVELY, that the plan did not name, minus empty_plate.png. "
                "A DIAGNOSTIC: it gates nothing, and a stray cannot make the "
                "frame-completeness check pass or fail. The sibling renderer "
                "preview_walk.py derives the same population"),
            "floor_drawn": bool(a.floor),
            "camera": {
                "azimuth_deg": AZIMUTH_DEG, "elevation_deg": ELEVATION_DEG,
                "lens_mm": LENS_MM, "sensor_mm": SENSOR_MM,
                "target": list(target), "radius": radius,
                "position": list(position),
                # The three axes the MediaPipe conversion is built from. Recorded rather
                # than reconstructed downstream: a conversion derived from the render that
                # produced the landmarks can be checked; one assumed cannot.
                "basis_right": list(right), "basis_up": list(up), "basis_back": list(back),
                "height_frac": HEIGHT_FRAC, "end_x_frac": END_X_FRAC,
                "target_y_frac": TARGET_Y_FRAC,
                "solver_achieved": sol["achieved"], "in_frame": sol["in_frame"],
            },
            "import_info": info,
            "frame_sha256": {os.path.basename(p): _sha256(p) for p in paths},
            "gates": {"fps_ordering": {"verdict": "PASS",
                                       "detail": "import_glb(expected_fps)"},
                      "FRAMING": {"verdict": "PASS", "achieved": sol["achieved"]},
                      "COUNT": {"verdict": "PASS", "frames": count},
                      "COVERAGE": gate_cov},
            "elapsed_s": time.time() - started,
        }, fh, indent=2, allow_nan=False)

    review = maybe_run_review_clip(
        out, enabled=bool(getattr(a, "review_clip", False)))
    if not review.get("ran"):
        review = dict(review_clip_next(out), ran=False,
                      reason=review.get("reason", "--review-clip not set"))
    print("RENDER_PERFORMER_OK " + json.dumps({
        "out": out, "frames": count, "resolution": [width, height],
        "radius": round(radius, 5), "target": [round(v, 5) for v in target],
        "coverage": gate_cov["verdict"], "provenance": side,
        "next": review.get("next"), "review_clip": review,
        # Zero sets is the finding when the operator passed no --set (wave 37).
        "set_glbs_requested": bool(getattr(a, "set", None)),
        "sets": len(set_pack["records"])}, allow_nan=False))
    return 0


def _halt_keysafe(value, _seen=None):
    """`value` with every mapping key stringified, at every depth.

    `json.dumps(..., default=str)` applies `default` to VALUES ONLY: a tuple key or a
    `numpy.int64` key raises `TypeError` from inside the halt handler below, the new
    exception leaves the whole `try` statement, `sys.exit` never runs -- and `blender -b -P`
    then exits **0** on a fired andon, with no sentinel line at all. MEASURED 2026-09-04
    against all 21 handlers: 21 of 21 escaped that way. Pinned by
    `tests/test_instruments_amend_w10.py`.

    STAGE B: this belongs in `armature_core.errors` beside the halt vocabulary, as one
    implementation with 21 call sites (together with `halt_outcome`, which lives in
    `rig_character.py` today and is inlined as a ternary in the other twenty).
    `armature_core` is outside the instruments domain's globs, so the lift is FILED, not
    done -- see the wave-10 `skipped[]` entry for F-ce3a471d.
    """
    # WAVE-10 MERGE (coordinator, 2026-09-04): a SELF-REFERENCING evidence dict recursed here until
    # `RecursionError` escaped the handler — measured on the merged tree by
    # `tests/test_instrument_exits.py` (the "circular" direction), 21 of 21. Containers already
    # on the path are written as the literal "<circular>" instead of re-entered.
    if _seen is None:
        _seen = set()
    # WAVE 22, F-897a3329: the VALUE clause, beside the key clause this walk was written
    # for. `json.dumps`'s `default=` applies to values Python cannot encode, never to a
    # float it CAN, and `allow_nan` defaults True -- so a non-finite operand that
    # `armature_core.parts.require_finite` wrote into the evidence (`ev[name] = v`)
    # reached the halt line as the bare token `NaN`. MEASURED end-to-end on `e8263a3`:
    # a sentinel of that shape serialises to `{"evidence": {"max_displacement": NaN}}`;
    # `json.loads(payload)` ACCEPTS it -- which is why every reader in this suite was
    # green -- and `json.loads(payload, parse_constant=<raise>)` REJECTS it naming the
    # constant, as would JS `JSON.parse`, Go `encoding/json` and serde. The halt contract
    # promises "stdout EXACTLY ONE line `<STEM>_HALT <json object>`", and for exactly the
    # refusal family wave 16 added -- the NaN andons -- the object was not JSON.
    #
    # The operand stays READABLE: `repr` gives "nan" / "inf" / "-inf", which is the same
    # text `require_finite`'s own message carries, rather than a null that erases which
    # non-finite value it was. `json.dumps(..., allow_nan=False)` below then cannot raise,
    # so the guard around the sentinel keeps its meaning.
    if isinstance(value, float) and (value != value
                                     or value in (float("inf"), float("-inf"))):
        return repr(value)
    if isinstance(value, (dict, list, tuple)):
        if id(value) in _seen:
            return "<circular>"
        _seen = _seen | {id(value)}
    if isinstance(value, dict):
        return {str(k): _halt_keysafe(v, _seen) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_halt_keysafe(v, _seen) for v in value]
    return value


if __name__ == "__main__":
    # THE HALT CONTRACT — one shape across all 21 Blender-side tools (wave 8; pinned by
    # `tests/test_instruments_amend_w8.py`). `blender -b -P` exits **0** when the script's
    # exception propagates (E07, measured three times: rig_character.py, rig_parts.py,
    # author_walk.py), so a halt that does not exit deliberately is reported as a success.
    #
    # THREE outcomes, not two. A typed `GateFailure` is an andon that fired and names
    # itself; a bare `ArmatureError` is a deliberate refusal with no gate behind it (an
    # unknown flag, an unknown `--mode=`); anything else is a crash. Recording a crash as
    # "a gate fired" is a false record — F-c3f86abc measured `rig_character` writing one.
    # A deliberate refusal exits 2; a crash exits 1.
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - the halt must be legible and loud
        import traceback
        # THE HALT CONTRACT'S OWN GUARD (F-586822bf, wave 12). Wave 10 moved `json.dumps`
        # inside a try/except/finally so a sentinel that cannot serialise could no longer
        # delete `sys.exit` — but the sentinel's CONSTRUCTION stayed ABOVE that guard, and
        # so did `traceback.print_exc()`. MEASURED 2026-09-04 by driving
        # `blender_stub.exit_code_of_main_block` over all 21 WITH_MAIN tools with a
        # `GateFailure` whose evidence carried (a) a key whose `__str__` raises and (b) 6000
        # levels of non-cyclic nesting: 21 of 21 returned code None, with `RuntimeError` /
        # `RecursionError` escaping the handler and ZERO sentinel lines printed — which is
        # `blender -b -P` reporting exit 0 on a fired andon, the E07 failure this contract
        # exists to end.
        #
        # Stated plainly: neither trigger is reachable from today's raise sites (an AST scan
        # of all 21 finds no non-string-literal evidence key, and every `raise` passes an
        # already-materialised f-string, so `str(exc)` cannot fail). The measured defect was
        # in the CLAIM `tests/test_instrument_exits.py` makes about this block — that any
        # secondary failure in a handler still yields a sentinel and an exit code — and the
        # claim is made TRUE here rather than weakened there.
        #
        # Everything below that can fail is inside the guard. What is above it cannot:
        # `isinstance` on an exception, `type(exc).__name__`, and a `json.dumps` of six
        # values that are already strings or None.
        _code = 2 if isinstance(exc, (GateFailure, ArmatureError)) else 1
        _outcome = ("HALTED — a gate fired" if isinstance(exc, GateFailure)
                    else "REFUSED — the tool declined to proceed"
                    if isinstance(exc, ArmatureError)
                    else "FAILED — an unhandled error")
        _sentinel = {
            "tool": "render_performer", "outcome": _outcome, "gate": None,
            "error": type(exc).__name__,
            "message": "the halt line could not be built", "evidence": None}
        _line = json.dumps(_sentinel)
        try:
            traceback.print_exc()
            _detail = getattr(exc, "evidence", None)
            _sentinel = {
                "tool": "render_performer", "outcome": _outcome,
                "gate": getattr(exc, "gate", None),
                "error": type(exc).__name__, "message": str(exc),
                "evidence": (_halt_keysafe(_detail)
                             if isinstance(_detail, dict) else None)}
            # `allow_nan=False` (F-897a3329): strict JSON, and it cannot raise here because
            # `_halt_keysafe` above has already replaced every non-finite float with its repr.
            _line = json.dumps(_sentinel, default=str, allow_nan=False)
        except BaseException:                                         # noqa: BLE001
            pass
        finally:
            print("RENDER_PERFORMER_HALT " + _line)
            sys.exit(_code)
