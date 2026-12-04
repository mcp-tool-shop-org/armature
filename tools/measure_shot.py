#!/usr/bin/env python
r"""measure_shot — camera error and masked identity diagnostics for a generated shot.

    python tools\measure_shot.py --frames=<lossless dir> --out=<shot_diagnostics.json>
           (--render-run=<stage_render dir> | --static)
           [--masks=<mask dir>] [--lens-mm=50] [--sensor-mm=36] [--label=shot]
           [--floor-frames=<render rgb dir>]
           [--reference=<rgba png or dir> --decoy-reference=<rgba png or dir>
            --dinov2-weights=<local model.safetensors> [--decoy-label=decoy]]

Runs `armature_core.shotdiag` over a directory of numerically named lossless `NNNNN.png`
frames (the `VAEDecode` tap — never a re-encoded video) and writes one JSON record with the
`camera` block first and the optional `identity` block after it.

**Rulings implemented (`docs/dispatches/shot-diagnostics-design.md`, kept privately):**
- **Camera error is REPORT ONLY (D1).** Printed first in every report with no pass/fail and
  no threshold; `followed` reads `"NO THRESHOLD — CALIBRATION NOT YET RUN"` until calibration
  runs on the F0, N and G populations.
- **Tier A only:** OpenCV SIFT on background features outside the dilated Blender character
  mask, fitting both Essential matrix (known `K`) and Homography with Torr GRIC selection,
  reporting translation as unobservable (`t_unobservable`) on rotation-only pairs, and
  aligning by frame-0 anchoring (zero fitted parameters for rotation and direction errors;
  `fitted_scale` and `ate` set to `"NOT COMPUTABLE — pairwise unit directions carry no relative scale"`). Tier B (`facebook/map-anything-apache`) is NOT
  built here and requires a later grant.
- **Masked identity:** DINOv2 ViT-B/14 (`facebook/dinov2-base` @ `f9e44c81`, Apache-2.0)
  behind a `"weights not present"` refusal (`weights_not_present`) and `MeasureWeightGate`
  (`MEASURE_WEIGHT`). Masked identity **gates nothing**: low scores and zero fired counts
  return normally, and non-separable or sub-patch frames report `score: null`.

Compensator (NAMED_COMPENSATORS): writes one JSON under `outputs/`. Compensator: delete the
file; owner: the executor session. Input directories and weights are opened read-only.

Prints `MEASURE_SHOT_OK`.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from encode_control import runtime_provenance  # noqa: E402
from measure_clip import round_or_none  # noqa: E402

from armature_core import shotdiag as SD  # noqa: E402
from armature_core.parts import gate_out_writable  # noqa: E402
from armature_core.shotdiag import ShotDiagError  # noqa: E402

HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'


def _parse_positive_mm(raw, flag):
    import math

    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise ShotDiagError(
            f"{flag} must be a positive finite number in mm; got {raw!r}",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "invalid_camera_intrinsics",
                "flag": flag,
                "value": str(raw),
            },
        ) from None
    if not math.isfinite(val) or val <= 0.0:
        raise ShotDiagError(
            f"{flag} must be a positive finite number in mm; got {raw!r}",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "invalid_camera_intrinsics",
                "flag": flag,
                "value": str(raw),
            },
        )
    return val


def _build_summary(cam_block, id_block):
    summary = {
        "camera_fired_pairs": f"{cam_block['n_fired']}/{cam_block['n_pairs']}",
        "rot_err_median_deg": round_or_none(cam_block["rot_err_deg"]["median"], 3),
        "rot_err_p90_deg": round_or_none(cam_block["rot_err_deg"]["p90"], 3),
        "tdir_err_median_deg": round_or_none(cam_block["tdir_err_deg"]["median"], 3),
        "static_parallax_median_px": round_or_none(
            cam_block["static_parallax_px"]["median"], 3
        ),
        "followed": cam_block["followed"],
    }
    if id_block is not None:
        summary["identity_fired_frames"] = (
            f"{id_block['n_fired']}/{id_block['n_frames']}"
        )
        summary["identity_score_median"] = round_or_none(
            id_block["score"]["median"], 4
        )
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="measure_shot",
        description=(
            "camera error (Tier A) and masked identity diagnostics for a generated "
            "shot — report-only diagnostics; the maintainer's eye is the judge"
        ),
        epilog=HALT_EPILOG,
    )
    ap.add_argument(
        "--frames",
        required=True,
        help="directory of numerically named lossless NNNNN.png generated frames",
    )
    ap.add_argument(
        "--out",
        required=True,
        help="path to write the shot diagnostics JSON record",
    )
    ap.add_argument(
        "--render-run",
        default=None,
        help="stage_render run directory holding manifest.json, optional spec.json, and mask/",
    )
    ap.add_argument(
        "--static",
        action="store_true",
        help="declare a Static camera request (identity GT pose; reports pixel parallax)",
    )
    ap.add_argument(
        "--masks",
        default=None,
        help="optional directory of numbered NNNNN.png character masks overriding stage_render mask/",
    )
    ap.add_argument(
        "--lens-mm",
        default=None,
        help="camera focal length in mm (defaults to stage_render spec.json or 50.0)",
    )
    ap.add_argument(
        "--sensor-mm",
        default=None,
        help="camera sensor width in mm (defaults to stage_render spec.json or 36.0)",
    )
    ap.add_argument(
        "--label",
        default="shot",
        help="label written into the record and sheet diagnostic lines",
    )
    ap.add_argument(
        "--floor-frames",
        default=None,
        help="optional directory of numbered NNNNN.png Blender render frames to measure the F0 instrument floor",
    )
    ap.add_argument(
        "--reference",
        default=None,
        help="optional authored RGBA reference PNG or directory to include masked identity",
    )
    ap.add_argument(
        "--decoy-reference",
        default=None,
        help="authored RGBA reference PNG or directory of a distinct canonical character for the decoy floor",
    )
    ap.add_argument(
        "--decoy-label",
        default="decoy",
        help="name of the decoy canonical character recorded in the identity block",
    )
    ap.add_argument(
        "--dinov2-weights",
        default=None,
        help=(
            "local path to facebook/dinov2-base @ f9e44c81 model.safetensors "
            "(checked by Gate MEASURE_WEIGHT; never auto-downloaded; note "
            "facebook/dinov2-base currently has sha256: None in MEASUREMENT_WEIGHTS "
            "and refuses with weight_hash_unverified until its sha256 is pinned)"
        ),
    )
    a = ap.parse_args(argv)

    parsed_lens_mm = (
        _parse_positive_mm(a.lens_mm, "--lens-mm") if a.lens_mm is not None else None
    )
    parsed_sensor_mm = (
        _parse_positive_mm(a.sensor_mm, "--sensor-mm")
        if a.sensor_mm is not None
        else None
    )

    if not a.render_run and not a.static:
        raise ShotDiagError(
            "measure_shot requires --render-run=<stage_render dir> or --static so "
            "ground-truth camera motion is known before any metric is computed",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "no_ground_truth_camera",
            },
        )
    if a.reference and not a.decoy_reference:
        raise ShotDiagError(
            "--reference requires --decoy-reference naming a distinct canonical "
            "character so the decoy floor is computed alongside subject similarity",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "missing_decoy_reference",
            },
        )
    if a.decoy_reference and not a.reference:
        raise ShotDiagError(
            "--decoy-reference was given without --reference",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "missing_subject_reference",
            },
        )
    if a.dinov2_weights and not a.reference:
        raise ShotDiagError(
            "--dinov2-weights was given without --reference (and --decoy-reference); "
            "masked identity requires subject and decoy references",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "missing_subject_reference",
                "dinov2_weights": str(a.dinov2_weights),
            },
        )

    gate_out_writable(
        a.out,
        exc=ShotDiagError,
        flag="--out",
        what="the shot diagnostics JSON record",
    )

    frames, frame_indices = SD.load_numbered_rgb_frames(a.frames, flag="--frames")

    cam_matrices = None
    lens_mm = 50.0
    sensor_mm = 36.0
    spec_width = None
    spec_height = None
    masks = None
    render_index_map = None

    if a.render_run:
        run_info = SD.load_stage_render_run(
            a.render_run, require_camera_matrices=not bool(a.static)
        )
        run_frame_nums = run_info["frame_numbers"]
        pos_by_num = {}
        for pos, fnum in enumerate(run_frame_nums):
            pos_by_num.setdefault(fnum, pos)
        missing_in_run = [fx for fx in frame_indices if fx not in pos_by_num]
        if missing_in_run:
            raise ShotDiagError(
                f"generated frame index/indices {missing_in_run} are not present in "
                f"stage_render manifest frame list {run_frame_nums}",
                {
                    "gate": None,
                    "andon": "ShotDiagError",
                    "clause": "frame_absent_from_manifest",
                    "missing_frames": missing_in_run,
                    "frame_indices": frame_indices,
                    "manifest_frames": run_frame_nums,
                },
            )
        render_index_map = [pos_by_num[fx] for fx in frame_indices]
        if not a.static:
            cam_matrices = run_info["camera_matrices"]
        lens_mm = run_info["lens_mm"]
        sensor_mm = run_info["sensor_mm"]
        spec_width = run_info["spec_width"]
        spec_height = run_info["spec_height"]
        masks = run_info["masks"]
        if masks is None and run_info.get("masks_by_frame"):
            by_frame = run_info["masks_by_frame"]
            if all(fx in by_frame for fx in frame_indices):
                # Subsampled/sparse mask files aligned directly to `frame_indices`; if we
                # also carry un-sliced `cam_matrices`, align them below so shapes match.
                masks = [by_frame[fx] for fx in frame_indices]
                if cam_matrices is not None:
                    cam_matrices = [cam_matrices[ix] for ix in render_index_map]
                render_index_map = None

    if parsed_lens_mm is not None:
        lens_mm = parsed_lens_mm
    if parsed_sensor_mm is not None:
        sensor_mm = parsed_sensor_mm

    if a.masks:
        mask_rgb_frames, mask_indices = SD.load_numbered_rgb_frames(
            a.masks, flag="--masks"
        )
        if mask_indices != frame_indices:
            raise ShotDiagError(
                f"--masks frame indices {mask_indices} do not match --frames indices {frame_indices}",
                {
                    "gate": None,
                    "andon": "ShotDiagError",
                    "clause": "frame_count_mismatch",
                    "frame_indices": frame_indices,
                    "mask_indices": mask_indices,
                },
            )
        masks = [f[:, :, 0] > 127 for f in mask_rgb_frames]
        if cam_matrices is not None and render_index_map is not None:
            cam_matrices = [cam_matrices[ix] for ix in render_index_map]
        render_index_map = None

    if a.reference and masks is None:
        raise ShotDiagError(
            "masked identity requires per-frame character masks (from --render-run "
            "mask/ or --masks=<dir>)",
            {
                "gate": None,
                "andon": "ShotDiagError",
                "clause": "missing_subject_mask",
            },
        )

    floor_rgb = None
    if a.floor_frames:
        floor_rgb, floor_indices = SD.load_numbered_rgb_frames(
            a.floor_frames, flag="--floor-frames"
        )
        if floor_indices != frame_indices:
            raise ShotDiagError(
                f"--floor-frames indices {floor_indices} do not match --frames indices {frame_indices}",
                {
                    "gate": None,
                    "andon": "ShotDiagError",
                    "clause": "frame_count_mismatch",
                    "frame_indices": frame_indices,
                    "floor_indices": floor_indices,
                },
            )

    subj_refs = None
    decoy_refs = None
    active_embedder = None
    if a.reference:
        subj_refs = SD.load_rgba_references(
            a.reference, role="subject", flag="--reference"
        )
        decoy_refs = SD.load_rgba_references(
            a.decoy_reference, role="decoy", flag="--decoy-reference"
        )
        active_embedder = SD.load_dinov2_vitb14_embedder(a.dinov2_weights)

    cam_block = SD.measure_camera_from_frames(
        frames,
        cam_matrices,
        lens_mm=lens_mm,
        sensor_mm=sensor_mm,
        spec_width=spec_width,
        spec_height=spec_height,
        masks=masks,
        is_static=bool(a.static),
        index_map=render_index_map,
    )

    if floor_rgb is not None:
        floor_cam = SD.measure_camera_from_frames(
            floor_rgb,
            cam_matrices,
            lens_mm=lens_mm,
            sensor_mm=sensor_mm,
            spec_width=spec_width,
            spec_height=spec_height,
            masks=masks,
            is_static=bool(a.static),
            index_map=render_index_map,
        )
        cam_block["instrument_floor"] = {
            "n_pairs": floor_cam["n_pairs"],
            "n_fired": floor_cam["n_fired"],
            "rot_err_deg": floor_cam["rot_err_deg"],
            "tdir_err_deg": floor_cam["tdir_err_deg"],
            "static_parallax_px": floor_cam["static_parallax_px"],
            "note": SD.FLOOR_NOTE,
        }

    id_block = None
    if a.reference:
        id_block = SD.measure_masked_identity(
            frames,
            masks,
            subj_refs,
            decoy_refs,
            embedder=active_embedder,
            dinov2_weights_path=a.dinov2_weights,
            decoy_label=a.decoy_label,
            index_map=render_index_map,
        )

    source_meta = {
        "frames": os.path.abspath(a.frames),
        "frame_indices": frame_indices,
    }
    if render_index_map is not None:
        source_meta["render_index_map"] = render_index_map
    if a.render_run:
        source_meta["render_run"] = os.path.abspath(a.render_run)
    if a.masks:
        source_meta["masks"] = os.path.abspath(a.masks)
    if a.floor_frames:
        source_meta["floor_frames"] = os.path.abspath(a.floor_frames)
    if a.reference:
        source_meta["reference"] = os.path.abspath(a.reference)
        source_meta["decoy_reference"] = os.path.abspath(a.decoy_reference)

    record = SD.build_shot_record(
        cam_block, id_block, label=a.label, source=source_meta
    )
    record.update(runtime_provenance())
    summary = _build_summary(cam_block, id_block)

    payload_text = json.dumps(record, indent=2, allow_nan=False) + "\n"
    ok_obj = {"out": os.path.abspath(a.out), "summary": summary}
    json.dumps(ok_obj, allow_nan=False)

    from armature_core.parts import atomic_write_text

    out_dir = os.path.dirname(os.path.abspath(a.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    atomic_write_text(a.out, payload_text)

    print("MEASURE_SHOT_OK " + json.dumps(ok_obj, allow_nan=False))
    return 0


if __name__ == "__main__":
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MEASURE_SHOT")
