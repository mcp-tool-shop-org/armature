#!/usr/bin/env python
"""stage_render — the control-sequence exporter.

Consumes a shot spec (JSON) plus a GLB and writes a directory of per-frame control
channels with a manifest that makes the run reproducible.

Run it headless, through PowerShell (Git Bash mangles the paths):

    blender -b -P tools\\stage_render.py -- --spec=<spec.json> --out=<run dir>
                                            [--asset=<subject.glb>] [--dry-run]

`--asset` overrides the GLB and `--dry-run` validates without writing; `KNOWN_FLAGS`
below is the tool's flag set and `_parse_argv` refuses anything else BY NAME.
`--views=-30,0,30` used to sit on this line as the example of the `--key=value` form;
this tool has no `--views`, and the parser it was illustrating accepted it in silence
and rendered the spec's own asset.

Note the `--key=value` form: argparse eats leading minus signs, so a value that begins
with one (`--asset=-oddly-named.glb`) still survives.

--------------------------------------------------------------------------------
Where the gates live, and why here

`run_export` is the function that performs the write. **G1 is its first statement**,
before the backend is loaded, before the asset is opened, and before the output
directory exists — so an illegal frame cannot produce a single byte. G2 runs after the
frames and *before* the manifest, because the manifest is what makes a run look
finished. G4 runs inside the per-frame loop. All of them `raise`; none of them is an
`assert` (deleted by -O / PYTHONOPTIMIZE=1) and none takes a skip argument.

**No number a gate compares against arrives through this tool.** G4's tolerance used to:
`g4_tol = spec['gates']['g4_tolerance_px']`, passed straight into `g4_bbox_sanity` with
no range check, no type check and no record of the value used. `normalise_spec` validated
nothing under `gates` — measured 2026-09-03, `g4_tolerance_px: 100000` was accepted and
the gate then did not fire on facet's own recorded defect, so a spec with one extra zero
would have rendered and submitted a control sequence whose mask was not the subject, with
a full per-frame `g4_deltas_px` record and a manifest that looked finished. Note the
asymmetry that made it invisible: too-SMALL values still fired, so the only unbounded
direction was the one that DISARMED the gate. The constant now lives in
`gates.G4_TOLERANCE_PX`, `g4_bbox_sanity` takes no tolerance argument at all, a spec that
still names the key is refused by `normalise_spec`, and the manifest reads the value and
its provenance back off the gate rather than restating them.

Nothing here is chained behind a shell operator, because a chain can walk past a
failing exit code.

This module imports cleanly **without** bpy. That is deliberate: it lets the gate tests
drive the real write path and observe a gate firing before Blender could ever be
reached, rather than testing a copy of the gate.

--------------------------------------------------------------------------------
Compensator (NAMED_COMPENSATORS)

The only world-touching act is creating one new directory under `outputs/`.
Compensator: `delete_output_dir(run_dir)`, below. Owner: the executor session that
made the run. Source assets are opened read-only and never modified — `<repo>/../training`
is not in git and has no revert, so nothing is written there, ever.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from armature_core import channels as ch  # noqa: E402
from armature_core import gates, openpose, pngio, shotspec  # noqa: E402
from armature_core.errors import (  # noqa: E402
    ArmatureError,
    NotInsideBlender,
    SpecError,
)

TOOL_VERSION = "E01.1"

#: Directories written per requested channel. `depth` produces both normalisations
#: plus their difference; which one ships is not this tool's decision (P3).
CHANNEL_DIRS = {
    "depth": ("depth_perframe", "depth_pershot", "p3_diff"),
    "normal": ("normal",),
    "mask": ("mask",),
    "edge": ("edge",),
    "pose": ("pose",),
}


# --------------------------------------------------------------------- compensator


def delete_output_dir(run_dir):
    """The named compensator for this tool's only irreversible act."""
    run_dir = os.path.abspath(run_dir)
    if not os.path.isdir(run_dir):
        return False
    marker = os.path.join(run_dir, ".armature_run")
    if not os.path.isfile(marker):
        raise StageRenderError(
            f"refusing to delete {run_dir}: it carries no .armature_run marker, so "
            f"this tool did not create it",
            {"gate": None, "andon": "StageRenderError",
             "clause": "compensator_target_carries_no_run_marker",
             "run_dir": run_dir, "marker": marker})
    shutil.rmtree(run_dir)
    return True


# ------------------------------------------------------------------------- backend


class StageRenderError(ArmatureError):
    """This tool declined to proceed — a refusal that reached no gate.

    F-e40749e9's shape, wave 22: `armature_core/errors.py::ArmatureError`'s own docstring
    states the rule the three sites in this file were breaking — "This is the root fix, not
    a licence for a bare base raise. A refusal still names a class with a `clause` or a
    `gate`; `ArmatureError` itself is the family, and a site that raises the family names
    nothing about which andon pulled." Every refusal here now names this class and carries
    a `clause`, so a halt record or a reader can tell the three apart.
    """


class BlenderBackend:
    """The real backend. Imports bpy only when instantiated."""

    name = "blender"

    def __init__(self):
        try:
            from armature_core import blender_scene
        except ImportError as exc:  # pragma: no cover - exercised outside Blender
            raise NotInsideBlender(
                "stage_render needs Blender's python (bpy). Run it as: "
                "blender -b -P tools/stage_render.py -- --spec=... --out=..."
            ) from exc
        self._bs = blender_scene
        self._state = {}

    def prepare(self, spec, asset_path, width, height, work_dir, need_normal):
        bs = self._bs
        scene = bs.reset_scene()
        # The frame rate is pinned BEFORE the import, not by `configure_render` after it:
        # glTF key times are in seconds and the importer resolves them against whatever
        # rate the scene carries at that moment. See `import_glb`, which raises if this
        # ordering is ever broken again.
        bs.set_frame_rate(scene, spec["frames"]["fps"])
        imported_meshes, armatures, info = bs.import_glb(
            asset_path, expected_fps=spec["frames"]["fps"]
        )
        if not imported_meshes:
            raise SpecError(
                f"{asset_path} imported no mesh objects; nothing to render",
                {"gate": None, "andon": "SpecError",
                 "clause": "asset_imported_no_mesh_objects",
                 "asset": asset_path, "armatures": len(armatures)})
        bs.configure_render(scene, spec, width, height)

        # Only geometry that will actually render may define the framing or G4's
        # expected bbox. See blender_scene.render_visible_meshes for what fired.
        meshes = bs.render_visible_meshes(scene, imported_meshes)
        if not meshes:
            raise SpecError(
                f"{asset_path}: every imported mesh is hidden from render "
                f"({[o.name for o in imported_meshes]})",
                {"gate": None, "andon": "SpecError",
                 "clause": "every_imported_mesh_is_hidden_from_render",
                 "asset": asset_path,
                 "imported": [o.name for o in imported_meshes]})
        info["mesh_objects_render_visible"] = len(meshes)
        info["mesh_objects_excluded_from_render"] = sorted(
            o.name for o in imported_meshes if o.name not in {m.name for m in meshes}
        )

        # A performance changes the subject's extent, so a camera fitted to the bind pose
        # would crop the shot exactly where the motion is. Fit the union of every frame.
        animation = spec["subject"]["animation"]
        if animation == "per_frame":
            bounds = bs.world_bounds_over_frames(scene, meshes, spec["frames"]["count"])
        else:
            # `scene=` passed, so the filtering happens inside the reader rather than
            # depending on this caller having filtered `meshes` fifteen lines above. The
            # bare form is the spelling `tests/test_render_visibility.py` bans: it is
            # correct here only because of a fact a reader has to go and check, and the
            # day the two lines drift the framing silently includes a hidden decoy.
            bounds = bs.world_bounds(meshes, scene=scene)
        if bounds is None:
            raise SpecError(
                f"{asset_path} has no evaluated geometry",
                {"gate": None, "andon": "SpecError",
                 "clause": "asset_has_no_evaluated_geometry",
                 "asset": asset_path, "animation": animation,
                 "n_render_visible_meshes": len(meshes)})
        center, half, sphere_r = bounds

        cam = bs.make_camera(scene, spec)
        c = spec["camera"]
        measured_center = [float(v) for v in center]
        if c["target"] != "bbox_center":
            center = np.asarray(c["target"], dtype=np.float64)
        radius = c["radius"]
        if radius == "auto":
            radius = bs.auto_radius(
                sphere_r, c["lens_mm"], c["sensor_mm"], width, height, c["fit_margin"]
            )
        radius = float(radius)
        if radius + sphere_r >= float(c["clip_end"]):
            raise SpecError(
                f"camera clip_end {c['clip_end']} is closer than the subject "
                f"(radius {radius:.3f} + sphere {sphere_r:.3f})",
                {"gate": None, "andon": "SpecError",
                 "clause": "clip_end_is_closer_than_the_subject",
                 "clip_end": float(c["clip_end"]), "radius": float(radius),
                 "sphere_radius": float(sphere_r)})

        exr_dir = os.path.join(work_dir, "master")
        outputs = bs.setup_passes_and_compositor(scene, exr_dir, need_normal=need_normal)

        self._state = dict(
            scene=scene, cam=cam, meshes=meshes, armatures=armatures,
            outputs=outputs, exr_dir=exr_dir, width=width, height=height,
            center=center, radius=radius, spec=spec, need_normal=need_normal,
            animation=animation,
        )
        return {
            "import": info,
            "subject_animation": animation,
            "bounds_fitted_over": (
                f"union of {spec['frames']['count']} frames" if animation == "per_frame"
                else "the bind pose"
            ),
            "subject_bbox_center": measured_center,
            "camera_target_resolved": [float(v) for v in center],
            "camera_target_source": (
                "spec.camera.target (pinned)" if c["target"] != "bbox_center"
                else "measured bbox centre"
            ),
            "subject_bbox_half_extent": [float(v) for v in half],
            "subject_sphere_radius": float(sphere_r),
            "camera_radius_resolved": radius,
            "armature_names": [a.name for a in armatures],
        }

    def render_frame(self, index, count):
        st = self._state
        bs, spec = self._bs, st["spec"]

        # The subject moves BEFORE anything is measured about it: the geometry signature,
        # the projected bbox and the render itself must all describe the same frame.
        scene_frame = None
        if st["animation"] == "per_frame":
            scene_frame = bs.set_scene_frame(st["scene"], index)
        # `scene=` passed, so the render-visibility filtering happens inside the reader
        # rather than depending on this caller having filtered `meshes` in `prepare`. The
        # bare form is the spelling `tests/test_render_visibility.py` bans, and it is the
        # spelling this line carried: correct only because of a fact a reader has to go and
        # check, and wrong the day the two drift.
        signature = bs.evaluated_geometry_signature(st["meshes"], scene=st["scene"])

        c = spec["camera"]
        az = bs.orbit_azimuth(index, count, c["azimuth_start_deg"], c["azimuth_sweep_deg"])
        st["cam"].matrix_world = bs.orbit_matrix(
            st["center"], st["radius"], c["elevation_deg"], az
        )
        bs.bpy.context.view_layer.update()

        paths = bs.render_frame(st["scene"], st["outputs"], index, st["exr_dir"])
        z = bs.read_exr(paths["depth"])[..., 0].astype(np.float64)
        alpha = bs.read_exr(paths["alpha"])[..., 0].astype(np.float64)
        normal_world = (
            bs.read_exr(paths["normal"])[..., :3].astype(np.float64)
            if st["need_normal"] else None
        )
        cam_rot = np.array(st["cam"].matrix_world.to_3x3().normalized(), dtype=np.float64)
        projected = bs.projected_bbox_px(st["cam"], st["meshes"], st["width"],
                                         st["height"], scene=st["scene"])

        return {
            "z": z,
            "alpha": alpha,
            "normal_world": normal_world,
            "cam_rot_3x3": cam_rot,
            "projected_bbox": projected,
            "azimuth_deg": float(az),
            "scene_frame": scene_frame,
            "geometry_signature": signature,
            "camera_matrix": [list(map(float, row)) for row in st["cam"].matrix_world],
            "master_paths": {k: os.path.relpath(v, os.path.dirname(st["exr_dir"]))
                             for k, v in paths.items()},
        }

    def provenance(self):
        return self._bs.blender_provenance()


# -------------------------------------------------------------------------- writer


def _sha256_dir(root, names):
    return {n: shotspec.sha256_file(os.path.join(root, n)) for n in names}


def run_export(spec, out_dir, backend=None, progress=None):
    """Render a shot spec into `out_dir`. Returns the manifest dict.

    Raises GateFailure (G1/G2/G4/G5) or SpecError. Nothing is written before G1.

    The only step that precedes G1 is filling the spec's defaults, which touches no
    filesystem — it exists so a caller handing over a raw dict gets a named SpecError
    instead of a KeyError from somewhere in the middle of the render loop.

    **`progress` — the export says it is alive, and says how far it got** (F-3dc24905,
    wave 28). `progress(stage, done, total)` is called once per frame of each of the two
    loops that take the wall-clock time here: `"frames"` (render, write mask / normal /
    edge) and `"depth"` (the pass that needs the whole shot's extent, so it cannot run
    inside the first). MEASURED by AST census over this domain's 42 modules on `3380ae2`:
    33 of the 42 contain exactly ONE `print` — the terminal success sentinel — and this
    module is 768 lines with one, while `run_export` renders and writes `count` frames
    under `blender -b -P`. An operator staging a long shot could not tell a live render
    from a hung Blender, had no frame counter and no elapsed time, and when the per-frame
    refusal at `depth_buffer_is_not_the_frame_size` fired it named a frame index with no
    prior line to compare against.

    The callback is the CALLER's, and `main` below is the only caller that supplies one:
    the line it prints goes to **stderr** and is lowercase-led, because stdout carries
    exactly one sentinel per tool and
    `tests/test_instruments_amend_w10.py::test_every_blender_tool_prints_the_success_token_its_halt_token_pairs_with`
    asserts exactly one UPPERCASE token per Blender tool. A progress line is not a
    sentinel and must not look like one.

    The same callback is what makes the write refusal in `main` honest: `frames_written`
    in that refusal's evidence is the count this callback last reported, so the number in
    the halt line is the number the operator watched go by.
    """
    spec = shotspec.normalise_spec(spec)
    width = spec["resolution"]["width"]
    height = spec["resolution"]["height"]
    count = spec["frames"]["count"]

    # ---- G1 · ANDON — generator legality. First statement; nothing exists yet.
    profile = gates.g1_generator_legality(width, height, count, spec["generator"])

    requested = list(spec["channels"])
    if "pose" in requested:
        # Not a soft warning: emitting a skeleton needs a convention this repo has
        # not retrieved. openpose.require_drawing_convention() raises with the reason.
        openpose.require_drawing_convention()

    need_normal = ("normal" in requested) or ("edge" in requested)

    asset_path, asset_sha = shotspec.resolve_asset(spec)

    backend = backend if backend is not None else BlenderBackend()

    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)  # scripts create their own output directories
    with open(os.path.join(out_dir, ".armature_run"), "w", encoding="utf-8") as fh:
        fh.write(f"{TOOL_VERSION}\n")

    emitted = []
    for channel in requested:
        emitted.extend(CHANNEL_DIRS[channel])
    for d in emitted:
        os.makedirs(os.path.join(out_dir, d), exist_ok=True)

    scene_info = backend.prepare(spec, asset_path, width, height, out_dir, need_normal)

    names = shotspec.frame_names(count, "png")

    z_frames, mask_frames, per_frame = [], [], []

    # ---- render pass: everything that does not need shot-wide statistics
    for i in range(count):
        f = backend.render_frame(i, count)
        z = np.asarray(f["z"], dtype=np.float64)
        alpha = np.asarray(f["alpha"], dtype=np.float64)
        if z.shape != (height, width):
            raise StageRenderError(
                f"frame {i}: depth buffer is {z.shape}, expected {(height, width)}",
                {"gate": None, "andon": "StageRenderError",
                 "clause": "depth_buffer_is_not_the_frame_size",
                 "frame": i, "measured": [int(v) for v in z.shape],
                 "expected": [height, width]})
        mask = ch.mask_from_alpha(alpha)
        mask_bbox = ch.bbox_of(mask)

        # ---- G4 · bbox sanity, inside the loop that writes the frame.
        #      **No tolerance argument.** One used to be read out of the spec here and
        #      handed over unvalidated; the number lives in `gates.G4_TOLERANCE_PX` and no
        #      caller may widen it, this one included. The module docstring records what a
        #      settable one cost.
        deltas = gates.g4_bbox_sanity(i, mask_bbox, f["projected_bbox"], width, height)

        rec = {
            "frame": i,
            "azimuth_deg": f.get("azimuth_deg"),
            "scene_frame": f.get("scene_frame"),
            "geometry_signature": f.get("geometry_signature"),
            "camera_matrix": f.get("camera_matrix"),
            "mask_px": int(mask.sum()),
            "mask_bbox": list(mask_bbox) if mask_bbox else None,
            "projected_bbox": list(f["projected_bbox"]) if f["projected_bbox"] else None,
            "g4_deltas_px": deltas,
            "alpha_soft_fraction": ch.alpha_binarity(alpha),
            "master_paths": f.get("master_paths"),
        }

        extent = ch.depth_extent(z, mask, extra={"frame": i, "channel": "depth"})
        if extent is None:
            # F-92a67269, wave 22. This raise read "mask is non-empty but carries no finite
            # depth", which names a condition this branch can no longer reach and misnames
            # the one it does. Measured on the merged tree against `channels.depth_extent`:
            # an all-NaN masked population no longer returns None at all — it raises
            # `DepthError` with clause `non_finite_geometry_depth` INSIDE `channels` (the
            # wave-18 fix), so "no finite depth" describes a case that never arrives here.
            # What DOES return None with a non-empty mask is every masked pixel sitting at
            # or beyond `SKY_Z`, and `SKY_Z` is 1e9, a FINITE value (measured:
            # `np.isfinite(ch.SKY_Z)` is True, and `depth_extent(full(SKY_Z), ones_mask)`
            # returns None): the frame's geometry all reads BACKGROUND depth. The
            # empty-mask half of the old sentence was redundant rather than wrong —
            # `g4_bbox_sanity` refuses `mask_bbox is None` three statements above.
            #
            # It was also the family BASE with a bare message, so the halt line printed
            # `"gate": null, "evidence": null` for a refusal on the control-sequence
            # exporter, with the frame index living only in prose.
            raise StageRenderError(
                f"frame {i}: every pixel the mask admits reads at or beyond the background "
                f"sentinel (SKY_Z = {ch.SKY_Z:g}), so this frame carries no geometry depth "
                f"to normalise. A holdout or shadow-catcher material, geometry past "
                f"clip_end, or a compositor alpha not sourced from the same objects as the "
                f"Z pass all land here — the depth pass has no NaNs to go looking for",
                {"gate": None, "andon": "StageRenderError",
                 "clause": "masked_geometry_is_all_background_depth",
                 "frame": i, "n_mask_px": int(np.asarray(mask).astype(bool).sum()),
                 "sky_z": ch.SKY_Z})
        rec["z_min"], rec["z_max"] = extent
        rec["z_range"] = extent[1] - extent[0]

        if "mask" in requested:
            pngio.write_png(os.path.join(out_dir, "mask", names[i]), mask, bit_depth=1)

        n_cam = None
        if need_normal:
            n_cam = ch.world_normals_to_camera(f["normal_world"], f["cam_rot_3x3"])
            if "normal" in requested:
                pngio.write_png(
                    os.path.join(out_dir, "normal", names[i]),
                    ch.encode_normal(n_cam, mask, extra={"frame": i, "path": os.path.join(out_dir, "normal", names[i]), "channel": "normal"}),
                    bit_depth=8,
                )

        if "edge" in requested:
            edge, ediag = ch.derive_edge(
                z, n_cam, mask,
                spec["edge"]["depth_rel_threshold"], spec["edge"]["normal_angle_deg"],
                extra={"frame": i, "path": os.path.join(out_dir, "edge", names[i]), "channel": "edge"},
            )
            pngio.write_png(os.path.join(out_dir, "edge", names[i]), edge, bit_depth=8)
            rec["edge"] = ediag

        z_frames.append(z)
        mask_frames.append(mask)
        per_frame.append(rec)
        if progress is not None:
            progress("frames", i + 1, count)

    # ---- depth pass: needs the whole shot's extent, so it runs after the loop
    p3 = None
    if "depth" in requested:
        mins = [r["z_min"] for r in per_frame]
        maxs = [r["z_max"] for r in per_frame]
        measured_min, measured_max = float(min(mins)), float(max(maxs))

        # A pinned window lets two arms share one tonal scale; see shotspec.normalise_spec.
        # The MEASURED extent is recorded either way, so a pinned window that no longer fits
        # its shot is visible in the manifest rather than silently clipping.
        window = spec["depth"]["window"]
        pinned = window != "per_shot"
        shot_min, shot_max = (float(window[0]), float(window[1])) if pinned else (
            measured_min, measured_max
        )
        p3 = {
            "shot_z_min": shot_min,
            "shot_z_max": shot_max,
            "shot_z_range": shot_max - shot_min,
            "window_source": "spec.depth.window (pinned)" if pinned else "measured per-shot",
            "measured_z_min": measured_min,
            "measured_z_max": measured_max,
            "measured_within_window": shot_min <= measured_min and measured_max <= shot_max,
            "per_frame": [],
        }
        for i in range(count):
            z, mask = z_frames[i], mask_frames[i]
            d_pf = ch.normalize_depth(z, mask, per_frame[i]["z_min"], per_frame[i]["z_max"], extra={"frame": i, "path": os.path.join(out_dir, "depth_perframe", names[i]), "channel": "depth_perframe"})
            d_ps = ch.normalize_depth(z, mask, shot_min, shot_max, extra={"frame": i, "path": os.path.join(out_dir, "depth_pershot", names[i]), "channel": "depth_pershot"})
            pngio.write_png(
                os.path.join(out_dir, "depth_perframe", names[i]), ch.encode_u8(d_pf, extra={"frame": i, "path": os.path.join(out_dir, "depth_perframe", names[i]), "channel": "depth_perframe"}), 8
            )
            pngio.write_png(
                os.path.join(out_dir, "depth_pershot", names[i]), ch.encode_u8(d_ps, extra={"frame": i, "path": os.path.join(out_dir, "depth_pershot", names[i]), "channel": "depth_pershot"}), 8
            )
            diff, stats = ch.normalization_difference(d_pf, d_ps, mask)
            pngio.write_png(os.path.join(out_dir, "p3_diff", names[i]), ch.encode_u8(diff, extra={"frame": i, "path": os.path.join(out_dir, "p3_diff", names[i]), "channel": "p3_diff"}), 8)
            stats["frame"] = i
            stats["z_min"] = per_frame[i]["z_min"]
            stats["z_max"] = per_frame[i]["z_max"]
            stats["z_range"] = per_frame[i]["z_range"]
            stats["window_ratio"] = (
                per_frame[i]["z_range"] / p3["shot_z_range"] if p3["shot_z_range"] > 0 else None
            )
            p3["per_frame"].append(stats)
            if progress is not None:
                progress("depth", i + 1, count)

        weights = np.array([s["n_px"] for s in p3["per_frame"]], dtype=np.float64)
        means = np.array([s["mean_abs"] for s in p3["per_frame"]], dtype=np.float64)
        total = float(weights.sum())
        p3["pixel_weighted_mean_abs"] = float((means * weights).sum() / total) if total else None
        p3["worst_frame_mean_abs"] = float(means.max()) if means.size else None
        p3["worst_frame_index"] = int(means.argmax()) if means.size else None
        p3["max_abs_any_pixel"] = float(max(s["max_abs"] for s in p3["per_frame"]))
        ranges = np.array([r["z_range"] for r in per_frame], dtype=np.float64)
        p3["z_range_min"] = float(ranges.min())
        p3["z_range_max"] = float(ranges.max())
        p3["z_range_swing"] = float(ranges.max() / ranges.min()) if ranges.min() > 0 else None
        p3["n_px_per_shot_darker"] = int(sum(s["n_darker"] for s in p3["per_frame"]))
        p3["n_px_per_shot_lighter"] = int(sum(s["n_lighter"] for s in p3["per_frame"]))
        with open(os.path.join(out_dir, "p3_normalization.json"), "w", encoding="utf-8") as fh:
            json.dump(p3, fh, indent=2)

    # ---- G6 · ANDON — the subject performed. Runs on the whole shot, so it cannot run
    #      inside the frame loop, and it runs before G2 because a control sequence of a
    #      figure standing still is a *worse* artifact than a short one: it is complete,
    #      well-formed, passes every other gate, and is wrong.
    g6_detail = gates.g6_subject_motion(
        [r["geometry_signature"] for r in per_frame], spec["subject"]["animation"]
    )

    # ---- G2 · ANDON — completeness. Before the manifest, which is what makes a run
    #      look finished.
    expected = {d: names for d in emitted}
    g2_detail = gates.g2_completeness(out_dir, expected, count)

    manifest = {
        "tool": "stage_render",
        "tool_version": TOOL_VERSION,
        "spec": {k: v for k, v in spec.items() if not k.startswith("_")},
        "asset": {"path": asset_path, "sha256": asset_sha},
        "generator_profile": profile.as_dict(),
        "resolution": [width, height],
        "frame_count": count,
        "channels_requested": requested,
        "channel_dirs": emitted,
        "backend": getattr(backend, "name", type(backend).__name__),
        "provenance": backend.provenance(),
        "scene": scene_info,
        "gates": {
            "G1": {"verdict": "PASS", "profile": profile.as_dict()},
            "G2": {"verdict": "PASS", "detail": g2_detail},
            # The tolerance is READ BACK from the gate that used it, so the manifest
            # cannot name a number the run did not actually check against.
            "G4": {"verdict": "PASS",
                   "tolerance_px": gates.G4_TOLERANCE_PX,
                   "tolerance_source": gates.G4_TOLERANCE_SOURCE,
                   "max_delta_px": max((max(r["g4_deltas_px"]) for r in per_frame), default=None)},
            # G5 is NEVER "PASS" here, and the branch that said so could not be
            # reached: `pose` in `channels` is refused by
            # `openpose.require_drawing_convention()` above — before the output directory
            # exists — so this tool emits no skeleton for `gates.g5_openpose_conformance`
            # to conform-check, and the verdict recorded a gate that had not run. A
            # verdict beside a gate nobody called is a placeholder shaped like evidence.
            # When a pose route lands here it calls that gate and records ITS return.
            "G5": {"verdict": "NOT RUN — this tool does not emit pose; "
                              "openpose.require_drawing_convention refuses the channel",
                   "gate_called": None},
            "G6": {
                "verdict": "PASS" if spec["subject"]["animation"] == "per_frame" else "N/A",
                "detail": g6_detail,
            },
        },
        "frames": per_frame,
        "p3": p3,
        "sha256": {d: _sha256_dir(os.path.join(out_dir, d), names) for d in emitted},
    }

    shotspec.dump_spec(spec, os.path.join(out_dir, "spec.json"))
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    return manifest


# ---------------------------------------------------------------------------- cli


#: The flags `main` reads, split by whether the tool refuses without them. ONE literal:
#: `_parse_argv` refuses anything outside `KNOWN_FLAGS` and `main` subscripts `args` with
#: nothing else, so a flag cannot be accepted by the parser and read by nobody
#: (`tests/test_instruments_measure_amend_w14.py` derives `main`'s subscripts from the AST
#: and asserts the two sets are the same object).
REQUIRED_FLAGS = ("spec", "out")
OPTIONAL_FLAGS = ("asset", "dry-run")
KNOWN_FLAGS = REQUIRED_FLAGS + OPTIONAL_FLAGS


def help_text():
    """`--help` output for stage_render (F-f31fc12f)."""
    headline = ((__doc__ or "").strip().splitlines() or [None])[0]
    return "\n".join([
        "usage: blender -b -P tools/stage_render.py -- --spec=<spec.json> --out=<run dir> "
        "[--asset=<subject.glb>] [--dry-run]",
        "",
        headline,
        "",
        "arguments:",
        "  --spec=<spec.json>     shot spec JSON validated by shotspec.load_spec (required)",
        "  --out=<run dir>        output directory for control channels and manifest.json (required)",
        "  --asset=<subject.glb>  optional GLB overriding spec.asset.path",
        "  --dry-run              validate spec, asset, G1, and planned channels without "
        "creating --out or importing bpy",
    ])


def _parse_argv(argv, known=KNOWN_FLAGS, required=REQUIRED_FLAGS):
    """`--key=value` tokens into a dict, refusing an unknown key BY NAME.

    F-a254bbd3, wave 14. This parser accepted ANY `--key=value` token and checked only
    that `spec` and `out` were present, so `--assset=WRONG.glb` (three s's) registered
    under its typo, `main`'s `if "asset" in args` never fired, and a headless Blender
    render was spent writing a per-frame control sequence for the SPEC's subject — with
    exit 0, a `STAGE_RENDER_OK` line and a manifest that looks finished. The substitution
    was recoverable only by reading `manifest['asset']['path']`, which nothing prompts an
    operator to do. `--views=-30,0,30`, advertised on line 11 of this module's own
    docstring for a flag this tool does not have, went the same way.

    The refusal is `make_sheet.parse_argv`'s, whose docstring already cites this function
    as its model — the citation is now true in this direction too. It is CARRIED rather
    than imported: `make_sheet` imports `sheet_compose`, which imports PIL, and this
    module runs under `blender -b -P` where Blender's bundled Python has no PIL (that
    absence is why `sheet_compose` exists as a separate step at all). An import here would
    turn every export into an `ImportError` at module load.

    **The three refusals carry an evidence dict, and the blocker that stopped them is
    gone.** This paragraph used to close: "Until `ArmatureError` gains the
    `(message, evidence=None)` constructor `GateFailure` already has (core-gates owns it,
    wave 14), the honest place for the flag, the token and the known set is the MESSAGE."
    That condition was SATISFIED at the wave-14 merge and the sentence outlived it.
    Measured in this worktree 2026-09-04: `armature_core/errors.py::ArmatureError.__init__` defines
    `ArmatureError.__init__(self, message, evidence=None)`, and
    `SpecError("m", {"gate": None, "flag": "--nope"}).evidence` returns the dict with
    `str(exc) == "m"` — no 2-tuple repr. Measured on the live path before the fix,
    `main(["--sepc=x", "--out=y"])` printed `STAGE_RENDER_HALT` with `"evidence": null`
    for a mistyped flag on a spend-adjacent tool, so a CI or PowerShell chain parsing the
    line to route a failure had to regex the prose to learn which flag was rejected and
    what the known set was.

    The message keeps saying all of it — a human reads the line too — and the receipt is
    beside it now: `{gate, andon, clause, token, key, known}`, with `clause` one of
    `not_a_flag`, `unknown_flag`, `missing_required`.
    """
    if any(t in ("--help", "-h") for t in argv):
        print(help_text())
        raise SystemExit(0)
    known = tuple(known)
    args = {}
    for token in argv:
        if token == "--dry-run" and "dry-run" in known:
            args["dry-run"] = "true"
            continue
        if not token.startswith("--") or "=" not in token:
            raise SpecError(
                f"expected --key=value, got {token!r}; stage_render takes "
                f"{', '.join('--' + k for k in known)}",
                {"gate": None, "andon": "SpecError", "clause": "not_a_flag",
                 "token": token, "key": None, "known": list(known)})
        key, _, value = token[2:].partition("=")
        if key not in known:
            raise SpecError(
                f"unknown flag --{key}; stage_render takes "
                f"{', '.join('--' + k for k in known)}. A flag registered under a typo is "
                f"read by nobody, and the render is then spent on the spec's own values "
                f"with a success line and a finished-looking manifest",
                {"gate": None, "andon": "SpecError", "clause": "unknown_flag",
                 "token": token, "key": key, "known": list(known)})
        args[key] = value
    for name in required:
        if name not in args:
            raise SpecError(
                f"missing --{name}=<path>; stage_render takes "
                f"{', '.join('--' + k for k in known)}",
                {"gate": None, "andon": "SpecError", "clause": "missing_required",
                 "token": None, "key": name, "known": list(known),
                 "given": sorted(args)})
    return args


# WAVE 25 (F-40316edd): `_halt_keysafe` IS DELETED HERE, and the docstring that used to sit
# on it is corrected in place with the measurement that overturned it. It closed with
# "STAGE B: this is the ninth copy of a helper that belongs in `armature_core.errors`
# beside the halt vocabulary ... the lift is FILED, not done" — an inherited claim wearing a
# fact's clothes. The lift LANDED in wave 22: `armature_core.parts.halt_keysafe`
# (`parts.py::halt_keysafe`) is the same walk with the same two failure modes recorded (a
# non-str key escaping through `json.dumps(default=str)`; a self-referencing dict recursing
# until `RecursionError`) PLUS the non-finite-float clause, which the local copy spelled as
# `value != value or value in (inf, -inf)` where the home uses `math.isfinite`. The two
# agreed behaviourally on this tree, so this was never a live defect — it was a divergence
# surface: a clause added to the home would not have reached the tool that writes the run
# directory, the per-frame manifest and the control frames every downstream payload builder
# consumes. Adopt the home, never a second copy: the `__main__` block below imports
# `run_tool_main`, which calls `halt_keysafe` itself.
#
# This is the 22nd Blender-side tool and it is instruments-measure's file, so the wave-22
# exception that keeps instruments' 21 local handlers local does not cover it.


class _UnreadablePath(ArmatureError):
    """A path this tool was pointed at could not be opened. Carries its own evidence.

    F-8393e66c, wave 14. The OSError branch below used to raise the BASE `ArmatureError`
    with a second positional argument, which that class then had no `__init__` to receive.
    Measured on that branch: `tools/stage_render.py --spec=nope.json --out=<tmp>` exited 2
    and printed a `STAGE_RENDER_HALT` line whose `evidence` was `null` and whose `message`
    was the Python 2-tuple repr of (the FileNotFoundError text, the evidence dict) — the
    receipt the comment beside it promised was delivered by no code. An AST census that
    keys on "the raise passes a literal dict" scores that site compliant while the runtime
    discards it, which is why the fix is a class and not a census.

    **WAVE 16 (F-13333ef4): its own constructor is DELETED.** The base gained
    `__init__(self, message, evidence=None)` at the wave-14 merge and stores what it is
    passed, so the local copy added exactly one thing — `evidence or {}` — which turns a
    bare-message refusal's honest `null` receipt into an empty dict. The class remains,
    because the CLASS is what makes the halt legible (a named andon rather than the family
    base); only the redundant constructor goes.

    It is NOT a `GateFailure`: no gate ran. `gate: None` in the evidence is the receipt for
    that, exactly as the comment at the raise site says, and the `__main__` handler reads
    `getattr(exc, "gate", None)` — which is `None` here — to classify the halt as REFUSED
    rather than HALTED.
    """


def _is_truthy_flag(raw, *, flag="--dry-run"):
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes"):
        return True
    if s in ("0", "false", "no"):
        return False
    raise SpecError(
        f"expected boolean value for {flag}, got {raw!r}",
        {"gate": None, "andon": "SpecError",
         "clause": "spec_value_wrong_type", "key": flag, "value": repr(raw)})


def _dry_run_plan(spec, out_dir, *, asset_overridden=False):
    """Validate spec, asset existence, G1, and planned CHANNEL_DIRS without touching bpy."""
    spec_norm = shotspec.normalise_spec(spec)
    width = spec_norm["resolution"]["width"]
    height = spec_norm["resolution"]["height"]
    count = spec_norm["frames"]["count"]
    profile = gates.g1_generator_legality(width, height, count, spec_norm["generator"])
    requested = list(spec_norm["channels"])
    if "pose" in requested:
        openpose.require_drawing_convention()
    if asset_overridden:
        asset_path = os.path.abspath(spec_norm["asset"]["path"])
        if not os.path.isfile(asset_path):
            raise SpecError(
                f"spec.asset.path does not exist: {asset_path}",
                {"gate": None, "andon": "SpecError", "clause": "asset_missing",
                 "where": "spec.asset", "key": "path",
                 "path": asset_path, "declared": repr(spec_norm["asset"]["path"])})
        asset_sha = shotspec.sha256_file(asset_path)
    else:
        asset_path, asset_sha = shotspec.resolve_asset(spec_norm)
    channel_dirs = []
    for channel in requested:
        channel_dirs.extend(CHANNEL_DIRS[channel])
    return {
        "dry_run": True,
        "run_dir": os.path.abspath(out_dir),
        "frames": count,
        "resolution": [width, height],
        "generator": profile.as_dict()["name"],
        "asset": asset_path,
        "asset_sha256": asset_sha,
        "channels": channel_dirs,
    }


def main(argv=None):
    """Export one shot spec. Returns 0 on success; every deliberate refusal RAISES.

    The refusal is an `ArmatureError`-family exception and the `__main__` handler below
    turns it into exit 2 and the one `STAGE_RENDER_HALT` line — there is no path that
    returns 2. This sentence used to say "returns 0 on success and 2 on any deliberate
    refusal", which stopped being true at the wave-12 merge when the `except ArmatureError`
    branch began re-raising so the single handler could deliver the line; measured on this
    branch, `main(['--out=x'])`, `main(['--spec=nope.json','--out=x'])` and
    `main(['-spec=x'])` all raise and none returns anything but 0. An in-process caller —
    which is how this suite drives the tool — writing `if stage_render.main(argv) == 2:`
    got an uncaught exception instead of a code.

    **The handler covers the whole body, not `run_export` alone.** It used to wrap
    `run_export` in `except GateFailure` and nothing else: `_parse_argv`,
    `shotspec.load_spec` and every `SpecError` inside `BlenderBackend.prepare` (no mesh
    objects; every mesh hidden from render; no evaluated geometry; clip_end closer than the
    subject) sat OUTSIDE any handler, and `NotInsideBlender` with them. `SpecError` is not
    a `GateFailure` -- measured -- so all of those propagated, and under `blender -b -P` a
    propagating exception exits **0**. Measured 2026-09-04: `--spec=nope.json` ->
    FileNotFoundError escaped; `--out=x` alone -> SpecError escaped; `-spec=x` -> SpecError
    escaped. A PowerShell chain or CI step reading `$LASTEXITCODE` read "the control
    sequence was exported" and moved to the submission step.

    **WAVE 28 (F-18e31b77): the ONE `except OSError` is SPLIT BY CAUSE.** It wrapped four
    statements — `_parse_argv`, `shotspec.load_spec`, the `--asset` splice and
    `run_export` — and re-labelled every one of them `spec_or_asset_path_unreadable` with
    an evidence dict naming `spec` / `asset` / `out`. Its own comment stated the only case
    it was written for ("the operator mistyped a flag"), but `run_export` is the half that
    WRITES: `os.makedirs(out_dir)`, then every channel PNG inside `for i in range(count)`.
    MEASURED on `3380ae2` with the repo venv — `run_export` patched to raise
    `OSError(28, 'No space left on device', '<out>/depth/00040.png')` and `main` driven
    with `--spec=whatever.json --out=<tmp>` — the operator got `_UnreadablePath`,
    `clause: spec_or_asset_path_unreadable`, `gate: None`, and an evidence dict about
    paths that were fine, while a partial control sequence sat in `--out` with no manifest
    and neither the halt line nor the record said how many frames had been written.

    Three statements, three fates now:

    * `_parse_argv` raises only `SpecError` (measured: every one of its three refusals is
      that class), so it needs no OSError handler at all and sits above both;
    * the spec read and the `--asset` splice keep `_UnreadablePath` with the UNCHANGED
      clause word `spec_or_asset_path_unreadable` — the census vocabulary does not move
      under a fix to the sentence it names;
    * `run_export` gets its own handler, classified by WHERE the failure happened rather
      than by what a comment assumed: a path under `--out` (or a failure with no filename
      after the export had begun writing) is `control_sequence_write_failed` on this
      module's own andon class, carrying the frame reached, the total, and the statement
      that `--out` holds a partial export; a path OUTSIDE `--out` — the GLB, a backend
      read — is `export_input_path_unreadable`, because calling that a write failure would
      be a second wrong label rather than a fix.

    No new exception class: `StageRenderError` is the module's named andon and
    `_UnreadablePath` already means "a path this tool was pointed at could not be opened",
    so `RECORDED_ANDON_CLASSES` and the family-class pins do not move for a prose fix.
    """
    if argv is None:
        argv = (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv
                else sys.argv[1:])
    # WAVE-12 MERGE (coordinator, 2026-09-04): the former `GATE_FAILURE` / `GATE_EVIDENCE` lines are gone —
    # the six-key `STAGE_RENDER_HALT` line carries the gate id and the evidence, and a second
    # uppercase token per tool failed tests' success/halt pairing census (four test docstrings
    # cite the old lines as history; nothing asserted on them). The six-key halt line is
    # delivered by the `__main__` handler below, in the shape all 21 siblings carry (one
    # handler, one line, exit 2). WAVE 28: the `except ArmatureError: raise` that used to
    # stand here was a no-op re-raise whose only job was to let the OSError branch below run
    # second; with the OSError handlers scoped to the statements that can raise one, a family
    # refusal reaches that handler by propagating, which is what the re-raise did.
    args = _parse_argv(argv)

    try:
        spec = shotspec.load_spec(args["spec"])
        if "asset" in args:
            spec["asset"]["path"] = args["asset"]
    except (OSError, shotspec.SpecError) as _raw_exc:
        exc = _raw_exc if isinstance(_raw_exc, OSError) else (
            _raw_exc.__cause__ if isinstance(_raw_exc.__cause__, OSError) else None)
        if exc is None:
            raise
        # A spec path that is not there is a refusal, not a crash: the operator mistyped a
        # flag. It reached no gate, so it carries no gate id (`gate: None` is the receipt).
        # WAVE 14 (F-8393e66c): the class is `_UnreadablePath`, not the bare base. On that
        # branch the base had no `__init__`, so this dict landed in `args[1]` and the halt
        # line printed `"evidence": null` beside a message that was a 2-tuple repr. The base
        # carries the constructor now (wave-14 merge, `errors.py::ArmatureError.__init__`); the named class
        # stays because a halt record names the andon that pulled, never the family.
        raise _UnreadablePath(
            f"{type(exc).__name__}: {exc}. The spec this tool was pointed at could not be "
            f"read, so nothing was staged and nothing was written: check --spec and "
            f"--asset",
            {"gate": None, "andon": "_UnreadablePath",
             "clause": "spec_or_asset_path_unreadable",
             "spec": args.get("spec"), "asset": args.get("asset"),
             "out": args.get("out"), "path": getattr(exc, "filename", None),
             "errno": getattr(exc, "errno", None),
             "os_error": type(exc).__name__},
        ) from exc

    if _is_truthy_flag(args.get("dry-run", "0"), flag="--dry-run"):
        plan = _dry_run_plan(spec, args["out"], asset_overridden=("asset" in args))
        print("STAGE_RENDER_OK " + json.dumps(plan), flush=True)
        return 0

    # The wait says it is alive (F-3dc24905, wave 28): a lowercase line per frame on
    # stderr, and the last one it reported is the count the write refusal below quotes.
    started = time.monotonic()
    watch = {"stage": None, "done": 0, "total": None}

    def _progress(stage, done, total):
        watch["stage"], watch["done"], watch["total"] = stage, done, total
        pct = (100.0 * done / total) if total else 100.0
        print(f"stage_render {stage} {done}/{total} ({pct:.0f}%)  "
              f"elapsed {time.monotonic() - started:.1f}s",
              file=sys.stderr, flush=True)

    try:
        manifest = run_export(spec, args["out"], progress=_progress)
    except OSError as exc:
        # WAVE 28 (F-18e31b77). Classified by the path the OS named, not by assumption.
        failed_path = getattr(exc, "filename", None)
        out_abs = os.path.abspath(args["out"])
        abs_failed = os.path.abspath(failed_path) if failed_path else None
        under_out = bool(abs_failed) and (
            abs_failed == out_abs or abs_failed.startswith(out_abs + os.sep))
        began_writing = watch["stage"] is not None
        if under_out or (failed_path is None and began_writing):
            raise StageRenderError(
                f"{type(exc).__name__}: {exc}. The control-sequence WRITE failed at "
                f"{failed_path!r} after {watch['done']} of {watch['total']} frame(s) of "
                f"the {watch['stage']!r} pass; --spec and --asset are not implicated. "
                f"{out_abs} now holds a PARTIAL export with no manifest.json — a full "
                f"disk, a locked path or a path-length limit all land here, and the "
                f"compensator is delete_output_dir on that directory",
                {"gate": None, "andon": "StageRenderError",
                 "clause": "control_sequence_write_failed",
                 "path": failed_path, "errno": getattr(exc, "errno", None),
                 "os_error": type(exc).__name__, "out": out_abs,
                 "stage": watch["stage"], "frames_written": watch["done"],
                 "frame_count": watch["total"], "partial_export": True},
            ) from exc
        raise _UnreadablePath(
            f"{type(exc).__name__}: {exc}. The export could not read {failed_path!r}, "
            f"which is outside --out ({out_abs}) — the asset the spec names, or something "
            f"the render backend opens. {watch['done']} frame(s) had been written when it "
            f"failed",
            {"gate": None, "andon": "_UnreadablePath",
             "clause": "export_input_path_unreadable",
             "path": failed_path, "errno": getattr(exc, "errno", None),
             "os_error": type(exc).__name__, "out": out_abs,
             "spec": args.get("spec"), "asset": args.get("asset"),
             "stage": watch["stage"], "frames_written": watch["done"],
             "frame_count": watch["total"], "partial_export": began_writing},
        ) from exc
    # WAVE-12 MERGE (coordinator, 2026-09-04): `STAGE_RENDER_OK` pairs with `STAGE_RENDER_HALT` (was `EXPORT_OK`).
    print("STAGE_RENDER_OK " + json.dumps({
        "run_dir": os.path.abspath(args["out"]),
        "frames": manifest["frame_count"],
        "channels": manifest["channel_dirs"],
    }), flush=True)
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-40316edd): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1). `parts.halt_outcome` produces the SAME three
    # outcome strings and the same two codes this block spelled by hand, and
    # `parts.halt_keysafe` is the walk deleted above — so the halt line is unchanged and the
    # copy is gone. Under `blender -b -P` an exception that propagates exits **0**, which is
    # why this handler exists at all and why it must never be reached by a second copy.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "STAGE_RENDER")
