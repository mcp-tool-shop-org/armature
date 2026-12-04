#!/usr/bin/env python
r"""measure_shot — camera error and masked identity diagnostics for a generated shot.

    python tools\measure_shot.py --frames=<lossless dir> --out=<shot_diagnostics.json>
           (--render-run=<stage_render dir> | --static)
           [--masks=<mask dir>] [--lens-mm=50] [--sensor-mm=36] [--label=shot]
           [--floor-frames=<render rgb dir>]
           [--reference=<rgba png or dir> --decoy-reference=<rgba png or dir>
            --dinov2-weights=<local model.safetensors> [--decoy-label=decoy]
            [--weight-ruling=<json>]]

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

from armature_core import shotdiag as SD  # noqa: E402
from armature_core.parts import atomic_write_text, gate_out_writable  # noqa: E402
from armature_core.shotdiag import ShotDiagError  # noqa: E402

HALT_EPILOG = 'Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt".'

_parse_positive_mm = SD.parse_positive_mm
_build_summary = SD.build_shot_summary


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
    ap.add_argument(
        "--weight-ruling",
        default=None,
        help=(
            "JSON object for CONDITIONAL weight rows passed to Gate MEASURE_WEIGHT "
            "(required keys: by, date, scope, licence_clause)"
        ),
    )
    a = ap.parse_args(argv)

    gate_out_writable(
        a.out,
        exc=ShotDiagError,
        flag="--out",
        what="the shot diagnostics JSON record",
    )

    prepared = SD.prepare_shot_diagnostics(
        frames_dir=a.frames,
        out_path=a.out,
        render_run=a.render_run,
        static=bool(a.static),
        masks_dir=a.masks,
        lens_mm=a.lens_mm,
        sensor_mm=a.sensor_mm,
        label=a.label,
        floor_frames_dir=a.floor_frames,
        reference=a.reference,
        decoy_reference=a.decoy_reference,
        decoy_label=a.decoy_label,
        dinov2_weights=a.dinov2_weights,
        weight_ruling=a.weight_ruling,
        overwrite=True,
    )

    record = prepared["record"]
    ec_prov = runtime_provenance()
    merged_libs = dict(record.get("libraries") or {})
    merged_libs.update(ec_prov.get("libraries") or {})
    record["python_executable"] = ec_prov["python_executable"]
    record["python_version"] = ec_prov["python_version"]
    record["libraries"] = merged_libs

    payload_text = json.dumps(record, indent=2, allow_nan=False) + "\n"
    ok_obj = prepared["ok"]
    json.dumps(ok_obj, allow_nan=False)

    out_dir = os.path.dirname(os.path.abspath(a.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    atomic_write_text(a.out, payload_text)

    print("MEASURE_SHOT_OK " + json.dumps(ok_obj, allow_nan=False))
    return 0


if __name__ == "__main__":
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "MEASURE_SHOT")
