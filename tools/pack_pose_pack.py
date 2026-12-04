#!/usr/bin/env python
"""pack_pose_pack — the pose-stick frames as ONE lossless animated WebP.

    <venv-python> tools/pack_pose_pack.py --frames=<sticks dir> --out=<dir> [--fps=16]

**Why this bridge instead of N x LoadImage.** E02's bridge was 33 `LoadImage` nodes into a
`BatchImagesNode`, and it works. At 65 frames on a hosted session it is 65 minted upload
URLs and 65 PUTs, and every one of them is a place for a frame to go missing quietly — which
is why Gate B exists at all.

`LoadImage` already does this job. Read from `ComfyUI/nodes.py` (fetched 2026-08-12,
sha256 fb38cf4f...): it first tries `InputImpl.VideoFromFile(path).get_components()` and
returns that image batch when it has frames; otherwise it falls through to a PIL
`ImageSequence.Iterator` loop that concatenates every frame into one batch, under a comment
naming its purpose outright — "This code is left here to handle animated webp which pyav does
not support loading". So a multi-frame WebP arrives as a 65-frame IMAGE batch from a single
upload, and `BatchImagesNode` is not needed at all.

**The whole bridge rests on the encoding being lossless, so that is gated, not assumed.**
These frames are one-pixel-wide coloured sticks on black: the thinnest possible subject for a
codec, and the palette IS the convention (G6, G10 — an off-convention driving signal fails
silently). The pack is therefore decoded straight back off disk and compared pixel for pixel
against the source PNGs by `gates.gate_r_round_trip` — the same andon E02 armed on its
encode/decode bridge — before the manifest is written. A lossy pack halts here rather than
reaching the model.

**APNG, not WebP, and that is a measurement.** Animated WebP was the first choice — it is
what `LoadImage`'s own fallback comment names — and Comfy Cloud's upload endpoint **refused
it**: `422 INVALID_IMAGE, "Uploaded input is not a valid image"` (measured 2026-08-12). The
same frames as a lossless APNG uploaded without complaint. Both encodings pass Gate R
locally, so the choice costs nothing; `--format=webp` is kept because the rejection is an
endpoint behaviour that can change, and the day it does the record should show what was tried.

**What this does NOT prove on its own**, and the report says so: that the SERVER decodes the
pack the same way. That is what the Gate B probe answers — a `SaveImage` hung off the
`LoadImage` output, counted and compared against these same source frames. Measured for this
pack 2026-08-12 on a model-free verification run (`LoadImage` -> `SaveImage`, prompt
`ef07f754-cf79-4998-8fdf-0f3d63051029`): **65 results, in order** (`batch_00001_` ...
`batch_00065_`), **pixel-identical** to the local frames at indices 0/16/32/48/64.

Compensator (NAMED_COMPENSATORS): writes a WebP and a manifest under `outputs/`.
Compensator: delete them; owner: the executor session. The frames are read-only.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from encode_control import runtime_provenance  # noqa: E402

from armature_core import gates  # noqa: E402
from armature_core.errors import ArmatureError  # noqa: E402

from composite_reference import (  # noqa: E402
    compose_over_named_plate, parse_plate)



HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'

class PosePackError(ArmatureError):
    """The pack cannot be built honestly — the authored-RGBA law, chiefly.

    These frames ARE the submitted control batch, so `im.convert("RGB")` on an RGBA stick
    render silently submitted whatever RGB sat under alpha. Same law, same implementation
    as `fit_reference`, `make_plate` and `encode_control`.
    """

TOOL_VERSION = "E08.1"

#: The rate this pack is written at. `--fps` is `type=int`, so a non-finite spelling never
#: reaches `main`: measured in this worktree on the base tree, `--fps=nan` is refused by
#: argparse itself with `invalid int value: 'nan'` at exit 2, before `main` is entered. The
#: bound below is therefore POSITIVITY only — a `math.isfinite` clause here would be a
#: clause with no caller, which this repo arms or deletes rather than ships, and `math`
#: is not imported for a clause that does not exist. The day `--fps` becomes a float,
#: the finiteness half is `resample_motion`'s two lines, in that order (`isfinite` first,
#: because `nan > 0` is False and `inf > 0` is True).
MIN_FPS_EXCLUSIVE = 0


def parse_args(argv=None):
    ap = argparse.ArgumentParser(  # F-e4e327b1
        description="pack the pose-stick frames into ONE lossless animated file, the "
                    "single artefact the pose route uploads. --from-motion + --manifest "
                    "runs project→render→pack in-process",
        epilog=HALT_EPILOG)
    ap.add_argument("--frames", default=None, help="directory of NNNNN.png stick frames "
                                                   "(required unless --from-motion)")
    ap.add_argument("--from-motion", default=None,  # F-e4e327b1
                    help="motion record; with --manifest, runs project_pose_keypoints → "
                         "render_pose_sticks → pack in-process and refuses fps/size drift "
                         "before writing")
    ap.add_argument("--manifest", default=None,
                    help="rig manifest; required with --from-motion")
    ap.add_argument("--width", type=int, default=832,
                    help="with --from-motion: projection width (default 832)")
    ap.add_argument("--height", type=int, default=480,
                    help="with --from-motion: projection height (default 480)")
    ap.add_argument("--out", required=True,
                    help="directory for the packed animation and its record")
    ap.add_argument("--fps", type=int, default=16,
                    help="the rate written into the packed animation and its record "
                         "(default 16); it is the rate the uploaded artefact plays at")
    ap.add_argument("--alpha-over", default=None,
                    help="R,G,B of the plate an RGBA stick frame is composited over. "
                         "Without it an alpha channel is a refusal, not a silent drop")
    ap.add_argument("--name", default="E08_pose_sticks",
                    help="the packed file's basename under --out; bounded to a single "
                         "path segment, so it cannot write outside the run directory")
    ap.add_argument("--format", default="apng", choices=("apng", "webp"),
                    help="apng is the default because Comfy Cloud's upload endpoint "
                         "refused animated WebP with 422 INVALID_IMAGE, measured 2026-08-12")
    return ap.parse_args(argv)


def from_motion_pipeline(motion, manifest, out_dir, fps, width, height):
    """project → render → return stick frames dir; refuse fps/size drift (F-e4e327b1)."""
    import project_pose_keypoints as PPK  # noqa: PLC0415
    import render_pose_sticks as RPS  # noqa: PLC0415

    kp_path = os.path.join(out_dir, "keypoints.json")
    sticks_dir = os.path.join(out_dir, "sticks")
    os.makedirs(out_dir, exist_ok=True)
    PPK.main([
        f"--motion={motion}", f"--manifest={manifest}", f"--out={out_dir}",
        f"--width={width}", f"--height={height}", f"--fps={fps}",
    ])
    with open(kp_path, encoding="utf-8") as fh:
        kp = json.load(fh)
    kp_fps = kp.get("fps")
    kp_res = kp.get("resolution")
    if kp_fps is not None and int(kp_fps) != int(fps):
        raise PosePackError(
            f"--from-motion fps drift: project wrote fps={kp_fps}, pack asked --fps={fps}",
            {"gate": "ARGS", "andon": "PosePackError",
             "clause": "from_motion_fps_drift",
             "project_fps": kp_fps, "pack_fps": fps, "keypoints": kp_path})
    if isinstance(kp_res, (list, tuple)) and len(kp_res) == 2:
        if int(kp_res[0]) != int(width) or int(kp_res[1]) != int(height):
            raise PosePackError(
                f"--from-motion size drift: project wrote {list(kp_res)}, pack asked "
                f"{width}x{height}",
                {"gate": "ARGS", "andon": "PosePackError",
                 "clause": "from_motion_size_drift",
                 "project_resolution": list(kp_res),
                 "pack_resolution": [width, height], "keypoints": kp_path})
    RPS.main([f"--keypoints={kp_path}", f"--out={sticks_dir}"])
    return {"keypoints": kp_path, "sticks": sticks_dir, "keypoints_record": kp}


def frame_paths(directory):
    """The NNNNN.png frames in index order. Sorted numerically, never lexically.

    A lexical sort is right for zero-padded names and wrong the moment the padding changes,
    and a pose video in the wrong order is a performance that still looks like a
    performance — E09 measured the cost of frame order going unnoticed and built an order
    discriminator for it.
    """
    if not os.path.isdir(directory):
        raise PosePackError(
            f"--frames {directory!r} is not a directory",
            {"gate": "FRAMES", "andon": "PosePackError",
             "clause": "frames_dir_is_not_a_directory",
             "flag": "--frames", "frames": os.path.abspath(directory)})
    names = [f for f in os.listdir(directory)
             if f.lower().endswith(".png") and os.path.splitext(f)[0].isdigit()]
    if not names:
        raise PosePackError(
            f"no NNNNN.png frames in {directory}",
            {"gate": "FRAMES", "andon": "PosePackError",
             "clause": "no_numbered_frames_in_the_directory",
             "flag": "--frames", "frames": os.path.abspath(directory),
             "png_files": sorted(n for n in os.listdir(directory)
                                 if n.lower().endswith(".png"))[:16]})
    return [os.path.join(directory, n)
            for n in sorted(names, key=lambda s: int(os.path.splitext(s)[0]))]


def load_frames(paths, alpha_over=None):
    from PIL import Image
    out = []
    for p in paths:
        with Image.open(p) as im:
            has_alpha = im.mode in ("RGBA", "LA", "PA")
            arr = np.array(im.convert("RGBA") if has_alpha else im.convert("RGB"))
        # ---- ANDON. One implementation of the authored-RGBA law.
        rgb, _rec = compose_over_named_plate(
            arr, alpha_over, label=os.path.abspath(p), exc=PosePackError,
            extra_evidence={"frame": os.path.basename(p), "mode": im.mode,
                            "tool": "pack_pose_pack"},
            channel_order="RGB")
        out.append(np.ascontiguousarray(rgb, dtype=np.uint8))
    shapes = {a.shape for a in out}
    if len(shapes) != 1:
        raise PosePackError(
            f"the frames are not all the same size: {sorted(shapes)}. LoadImage's PIL path "
            f"SKIPS any frame whose size differs from the first, so a mixed-size pack "
            f"arrives as a short batch with nothing erroring",
            {"gate": "FRAMES", "andon": "PosePackError",
             "clause": "frames_are_not_all_one_size",
             "shapes": [list(sh) for sh in sorted(shapes)], "n_frames": len(out)})
    return out


def write_pack(frames, path, fps, fmt="apng"):
    """One lossless multi-frame image. Losslessness is the entire point of this function.

    APNG is lossless by construction. WebP is lossless only with `lossless=True`, and a
    default-quality animated WebP smears a one-pixel stick immediately — which is why
    `tests/test_pack_pose_pack.py` proves Gate R actually fires on that encoding.
    """
    from PIL import Image
    imgs = [Image.fromarray(a, mode="RGB") for a in frames]
    duration = int(round(1000.0 / fps))
    if fmt == "webp":
        imgs[0].save(path, format="WEBP", save_all=True, append_images=imgs[1:],
                     lossless=True, quality=100, method=6, duration=duration, loop=0)
    else:
        imgs[0].save(path, format="PNG", save_all=True, append_images=imgs[1:],
                     duration=duration, loop=0, default_image=False)
    return path


def read_pack(path):
    """Every frame back off disk, through the same PIL path `LoadImage` falls through to."""
    from PIL import Image, ImageSequence
    out = []
    with Image.open(path) as im:
        for frame in ImageSequence.Iterator(im):
            out.append(np.array(frame.convert("RGB"), dtype=np.uint8))
    return out


def _sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main(argv=None):
    a = parse_args(argv)
    out_dir = os.path.abspath(a.out)
    pipeline = None

    if a.from_motion:
        if not a.manifest:
            raise PosePackError(
                "--from-motion requires --manifest=",
                {"gate": "ARGS", "andon": "PosePackError",
                 "clause": "from_motion_requires_manifest",
                 "from_motion": a.from_motion})
        if a.frames:
            raise PosePackError(
                "--from-motion builds stick frames in-process; do not also pass --frames",
                {"gate": "ARGS", "andon": "PosePackError",
                 "clause": "from_motion_excludes_frames",
                 "from_motion": a.from_motion, "frames": a.frames})
    elif not a.frames:
        raise PosePackError(
            "--frames is required unless --from-motion= is set",
            {"gate": "ARGS", "andon": "PosePackError",
             "clause": "frames_or_from_motion_required"})

    # ---- ANDON, before anything is read or written, and far above `os.makedirs`: the
    #      pack's rate is a rate. F-6bb38028, wave 18, and the same divisor
    #      `make_review_clip` (F-e924157e) and `resample_motion` (F-981fe49d) were given a
    #      bound for in wave 16 while this tool -- the one whose output is UPLOADED as the
    #      driving signal -- was left open. Measured on the base tree in this worktree, on a
    #      4-frame stick directory: `--fps=0` raised a bare `ZeroDivisionError` at
    #      `duration = int(round(1000.0 / fps))` under BOTH `--format=apng` and
    #      `--format=webp`, naming neither the flag nor the value; `--fps=-16` raised a bare
    #      `struct.error: 'H' format requires 0 <= number <= 65535` (apng) and a bare
    #      `RuntimeError: ERROR adding frame: timestamps must be non-decreasing` (webp). In
    #      all four runs `--out` had already been created by `os.makedirs` below and was
    #      left behind EMPTY, which a later reader takes for an attempt that produced
    #      nothing rather than one that was refused.
    #
    #      The consequence the bound is really for is the one no gate downstream can see:
    #      the frame delay of the uploaded pack is `1000/--fps` ms and Gate R compares
    #      PIXELS, so on the day a Pillow version accepts a negative or absurd delay rather
    #      than refusing it, the driving signal's timing is written from a value nothing
    #      checked, under a green gate.
    if a.fps <= MIN_FPS_EXCLUSIVE:
        raise PosePackError(
            f"--fps={a.fps} is not a rate; this pack's frame delay is 1000/--fps ms, "
            f"written into the animated image the run UPLOADS and quoted in the manifest "
            f"as `encoding.duration_ms`, and Gate R compares pixels and is blind to it",
            {"gate": "ARGS", "andon": "PosePackError",
             "clause": "pack_rate_not_positive",
             "flag": "--fps", "value": a.fps,
             "minimum_exclusive": MIN_FPS_EXCLUSIVE})

    # ---- ANDON, the same block: `--name` is a NAME. F-62dec63b, wave 18.
    # WAVE 22, SEAM 1: the ONE home for this check, adopted BY IMPORT (the two
    # byte-identical copies this domain held are deleted). The import is at the
    # CALL SITE rather than at module scope for one reason, stated so it is not
    # read as a cycle break: the helper lands on core-solvers' branch in the same
    # parallel wave, and a module-scope import makes this file uncollectable on
    # any tree where that branch has not merged yet. Same object either way.
    from armature_core.parts import single_path_segment

    single_path_segment(a.name, "--name", PosePackError,
                        extra={"tool": "pack_pose_pack", "out": out_dir})

    stage_ctx = (tempfile.TemporaryDirectory(prefix="armature-pose-pack-")
                 if a.from_motion else None)
    try:
        frames_dir = a.frames
        if a.from_motion:
            stage_dir = stage_ctx.name
            pipeline = from_motion_pipeline(
                a.from_motion, a.manifest, stage_dir, a.fps, a.width, a.height)
            frames_dir = pipeline["sticks"]

        paths = frame_paths(frames_dir)
        frames = load_frames(paths, alpha_over=parse_plate(a.alpha_over, PosePackError))
        from_motion_meta = None
        if pipeline is not None:
            # Refuse size drift above the pack write — a refused run must not leave a pack
            # directory that reads as an attempt that produced nothing (wave-37 pin-fix).
            stick_w = int(frames[0].shape[1])
            stick_h = int(frames[0].shape[0])
            if stick_w != int(a.width) or stick_h != int(a.height):
                raise PosePackError(
                    f"--from-motion size drift after render: sticks are {stick_w}x{stick_h}, "
                    f"pipeline asked {a.width}x{a.height}",
                    {"gate": "ARGS", "andon": "PosePackError",
                     "clause": "from_motion_stick_size_drift",
                     "stick_resolution": [stick_w, stick_h],
                     "asked": [a.width, a.height]})
        # WAVE-12 MERGE (coordinator, 2026-09-04): created below all frame & size-drift refusals
        # (a missing or unreadable frame leaves nothing on disk); Gate R reads back the pack.
        os.makedirs(out_dir, exist_ok=True)
        if pipeline is not None:
            final_kp = os.path.join(out_dir, "keypoints.json")
            shutil.copy2(pipeline["keypoints"], final_kp)
            final_sticks = os.path.join(out_dir, "sticks")
            shutil.copytree(pipeline["sticks"], final_sticks, dirs_exist_ok=True)
            paths = [os.path.join(final_sticks, os.path.basename(p)) for p in paths]
            from_motion_meta = {
                "motion": os.path.abspath(a.from_motion),
                "manifest": os.path.abspath(a.manifest),
                "keypoints": final_kp,
                "sticks": final_sticks,
                "width": a.width, "height": a.height, "fps": a.fps,
            }
    finally:
        if stage_ctx is not None:
            stage_ctx.cleanup()
    ext = "apng.png" if a.format == "apng" else "webp"
    dst = os.path.join(out_dir, f"{a.name}.{ext}")
    write_pack(frames, dst, a.fps, a.format)

    decoded = read_pack(dst)
    # Gate R · ANDON — the same andon E02 armed on its bridge. Per-channel, and it raises.
    gate_r = gates.gate_r_round_trip(frames, decoded,
                                     source_label=f"{len(frames)} stick PNGs",
                                     decoded_label=f"{os.path.basename(dst)} re-decoded")

    with open(dst, "rb") as fh:
        raw = fh.read()
    manifest = {
        "tool": "pack_pose_pack", "tool_version": TOOL_VERSION,
        "pack": {"path": dst, "sha256": hashlib.sha256(raw).hexdigest(),
                 "bytes": len(raw)},
        "frames": len(frames),
        "resolution": [int(frames[0].shape[1]), int(frames[0].shape[0])],
        "fps": a.fps,
        "encoding": {"format": a.format, "lossless": True,
                     "duration_ms": int(round(1000.0 / a.fps)),
                     "webp_rejected_by_endpoint": ("422 INVALID_IMAGE from the Comfy Cloud "
                                                  "upload endpoint, measured 2026-08-12")},
        "source_frames": [{"path": p,
                           "sha256": _sha256_file(p)}
                          for p in paths],
        "gates": {"R": gate_r},
        "what_this_does_not_prove": (
            "that the SERVER decodes this pack the same way. LoadImage's PIL fallback is "
            "the path read from ComfyUI/nodes.py, but the run has to demonstrate it: the "
            "Gate B probe saves the batch as the conditioning node received it, to be "
            "counted and compared against these source frames."),
    }
    if from_motion_meta is not None:
        manifest["from_motion"] = from_motion_meta
    mpath = os.path.join(out_dir, "pose_pack_manifest.json")
    with open(mpath, "w", encoding="utf-8") as fh:
        manifest.update(runtime_provenance())
        json.dump(manifest, fh, indent=2)

    print("PACK_POSE_PACK_OK " + json.dumps({
        "pack": dst, "format": a.format, "frames": len(frames), "bytes": len(raw),
        "sha256": manifest["pack"]["sha256"][:32],
        "gate_R": gate_r["verdict"], "manifest": mpath}))
    return 0


if __name__ == "__main__":
    # WAVE 22, SEAM 1: the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (core-solvers' file, posted to the wave-22 seams inbox). Never
    # copied — the whole point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "PACK_POSE_PACK")
