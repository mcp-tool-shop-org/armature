"""The only module that imports bpy.

Scene assembly changes rarely; channel formats change often — so they live apart
(DECOMPOSE_BY_SECRETS). Everything measured here is handed back as plain numpy and
plain dicts, which is what lets the rest of the exporter be tested without Blender.

Blender 5.2 API notes, all measured on this rig 2026-08-10 rather than inherited:
  * `scene.node_tree` does not exist; the compositor is a node group assigned to
    `scene.compositing_node_group`, and `scene.use_nodes` is deprecated.
  * `CompositorNodeOutputFile` uses `directory` / `file_name` / `file_output_items`
    (not `base_path` / `file_slots`), and its `format.media_type` must be set to
    'IMAGE' before `format.file_format` will accept anything but multilayer EXR.
  * `file_output_items.new(socket_type, name)` takes a socket type from
    ('FLOAT', 'VECTOR', 'RGBA', ...) — 'COLOR' is not one.
  * The File Output node does not append a frame number; the caller sets
    `file_name` per frame, which is what this module does.
  * The Z pass is perpendicular camera-space depth (a plane parallel to the image
    plane reads one constant value across the frame), and unhit pixels read 1e10.
  * `image.pixels` is bottom-up; every array leaving this module is flipped so row
    0 is the top row, which is PNG's order.
"""

import hashlib
import math
import numbers
import os

import bpy
import mathutils
import numpy as np

from .errors import ArmatureError, G6SubjectMotion, GateFailure

SKY_Z = 1e9


class NonReiterableFrames(ArmatureError):
    """`union_sphere` was handed a frame source it could not walk twice.

    F-ae34fe44. The guard that was here checked `callable(frame_points)`, and its own
    message named the failure it exists to stop — "a single-use iterator would silently
    make the second pass read nothing". **Callability is not re-iterability.** Measured
    against the stubbed bpy/mathutils over two frames spanning a 1.118 bounding radius:
    `union_sphere(lambda: iter(frames))` returns 1.118033988749895, while
    `it = iter(frames); union_sphere(lambda: it)` passes the `callable()` guard and
    returns radius 0.0 — as does a generator FUNCTION closing over a spent source, which
    is the exact shape `world_bounds_over_frames.frames()` uses. `centre` and `half` are
    correct in every case, so nothing anywhere disagrees with the zero, and that radius is
    `auto_radius`'s only size input: a 0.0 sphere puts the orbit camera on the target with
    the subject wrapped around the lens.

    The andon is therefore on the direction the invariant does not bound — the frames each
    pass actually yields are counted and compared, which catches a spent source (zero), a
    partly-spent one (fewer) and a source that changes what it yields (different).

    **It carries an `evidence` dict** (F-197cf096 / F-9fab7829, wave 12), so both of this
    function's refusals reach a halt record with the measurement that fired them rather
    than as a sentence — and the second of them, the non-callable guard, stops being a bare
    `TypeError` that the halt contract records as a crash.

    **It defines no `__init__` of its own** (rule 5, wave 16). It carried
    `self.evidence = evidence or {}`, which manufactured an empty dict for a refusal raised
    with a bare message: the halt line then printed `"evidence": {}` for a refusal that
    carried no receipt, so "no receipt" and "a receipt with nothing in it" became the same
    record. `armature_core.errors.ArmatureError` stores what it is passed and normalises
    nothing; the one exemption is `GateFailure`, whose clauses index into `ev` while they
    measure. A bare-message refusal from this class now reads `"evidence": null`, which is
    the honest record; a refusal that passes a dict is unchanged in both directions, and the
    dict the raising line passed is the object the halt handler reads.
    """


class MeasurementWithoutScene(ArmatureError):
    """A measurement that filters by render visibility was asked to run without a scene.

    F-e2be2262 / F-efe65849, wave 12. `world_bounds(objects, scene=None)` routed to the
    unfiltered primitive and returned the naive bounds under the filtered name; the
    docstring on `world_bounds` records the measurement that showed the two spellings are
    behaviourally identical, and the grep that showed no live caller omits the scene any
    more. The refusal names `unfiltered_world_bounds`, which is what a deliberately naive
    reading is called here, so the message says what to do rather than only what not to.

    Carries an `evidence` dict; a plain refusal writes `gate: None` + `andon` + `clause`.

    **It defines no `__init__` of its own** (rule 5, wave 16). It carried
    `self.evidence = evidence or {}`, which manufactured an empty dict for a refusal raised
    with a bare message: the halt line then printed `"evidence": {}` for a refusal that
    carried no receipt, so "no receipt" and "a receipt with nothing in it" became the same
    record. `armature_core.errors.ArmatureError` stores what it is passed and normalises
    nothing; the one exemption is `GateFailure`, whose clauses index into `ev` while they
    measure. A bare-message refusal from this class now reads `"evidence": null`, which is
    the honest record; a refusal that passes a dict is unchanged in both directions, and the
    dict the raising line passed is the object the halt handler reads.
    """


def scene_fps():
    """Return the active Blender scene's effective frame rate (`fps / fps_base`)."""
    sc = bpy.context.scene
    return sc.render.fps / (sc.render.fps_base or 1.0)


# --------------------------------------------------------------------------- scene


def reset_scene():
    """Reset Blender to empty factory settings and return the fresh `bpy.context.scene`."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def set_frame_rate(scene, fps):
    """Pin the scene's integer frame rate (`fps_base = 1.0`). MUST be called before `import_glb`.

    glTF stores animation key times in **seconds**, and the importer converts them to
    frames using the scene's rate *at import time*. Setting the rate afterwards does not
    move the keys — they are already on the wrong frames. `fps` must be a positive
    integer (or integral float); booleans, non-positive values, and fractional rates
    are refused rather than silently truncated via `int(fps)`.
    """
    fps_int = None
    if not (isinstance(fps, bool) or type(fps).__name__ == "bool_"):
        if isinstance(fps, numbers.Integral):
            if int(fps) > 0:
                fps_int = int(fps)
        elif isinstance(fps, float):
            if math.isfinite(fps) and fps > 0.0 and fps.is_integer():
                fps_int = int(fps)
    if fps_int is None:
        raise ArmatureError(
            f"set_frame_rate fps={fps!r} must be a positive integer frame rate "
            f"(fractional or non-positive rates cannot be represented at fps_base=1.0)",
            {"gate": None, "andon": "ArmatureError",
             "clause": "scene_fps_not_positive_int", "fps": repr(fps)})
    scene.render.fps = fps_int
    scene.render.fps_base = 1.0
    return scene


def import_glb(path, *, expected_fps):
    """Import a GLB and return (mesh_objects, armature_objects, info).

    `expected_fps` makes the ordering requirement executable rather than a comment. It is
    **keyword-only and required** (F-abcb06a8): the signature used to be
    `import_glb(path, expected_fps=None)`, so a caller that omitted it skipped the check
    below entirely and the import proceeded at whatever rate the scene carried.
    `probe_subject.py::probe_one` did exactly that, immediately after `reset_scene()` (factory
    settings, 24 fps) - harmless there because it reads geometry, and proof that nothing
    anywhere required a caller to arm the andon. Wave 3 removed the identical shape from
    `assembly.gate_batch_topology` by making `expected_sources` required and keyword-only;
    this is the same removal. An optional keyword IS a skip flag.

    MEASURED 2026-08-10, and it cost a full debugging pass: importing at Blender's default
    24 fps a 33-key action authored and exported at 16 fps lands the keys on frames 1..49.
    The render then samples frames 1..33 and captures the first **two thirds** of the
    performance — a 0..90° arm raise arrives as a 0..60° one. Every frame is well-formed,
    the action is present with the right number of keys, the arc is smooth and monotonic,
    and **G6 passes**, because the subject genuinely does move. Only the authored ground
    truth disagrees: the union bbox topped out at 1.1013 m where the wrist should reach
    1.1314 m, which is sin(60°)/sin(90°) of the authored rise, to five digits.

    The andon is here, inside the function performing the import, because this is the last
    moment the mistake is still cheap.
    """
    if int(scene_fps()) != int(expected_fps):
        raise G6SubjectMotion(
            f"scene frame rate is {scene_fps()} fps but the shot is {expected_fps} fps, and "
            f"the glTF importer maps key times (seconds) to frames using the rate it finds "
            f"NOW. Importing here would silently place the action on the wrong frames and "
            f"the render would sample a fraction of the performance — call "
            f"`set_frame_rate(scene, fps)` before importing",
            {"clause": "scene_fps_disagrees_with_the_shot",
             "gate": "G6", "andon": "G6SubjectMotion",
             "scene_fps": scene_fps(), "expected_fps": expected_fps, "asset": path},
        )
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.gltf(filepath=path)
    added = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in before]

    meshes = [o for o in added if o.type == "MESH"]
    armatures = [o for o in added if o.type == "ARMATURE"]
    info = {
        "objects_imported": len(added),
        "mesh_objects": len(meshes),
        "armature_objects": len(armatures),
        "actions_present": len(bpy.data.actions),
        "total_vertices": int(sum(len(o.data.vertices) for o in meshes)),
    }
    return meshes, armatures, info


def collection_render_flags(scene):
    """(reachable, hidden) collection-name sets, walked from the view layer.

    The layer-collection tree is used rather than `view_layer.objects` because the
    latter is empty until a depsgraph update runs — a freshly linked object is invisible
    to it, which made an earlier version of this predicate reject everything. Walking the
    tree also picks up `exclude`, which plain collection flags do not carry.
    """
    reachable, hidden = set(), set()
    layer = scene.view_layers[0].layer_collection

    def walk(lc, parent_hidden):
        name = lc.collection.name
        reachable.add(name)
        here = parent_hidden or bool(lc.exclude) or bool(lc.collection.hide_render)
        if here:
            hidden.add(name)
        for child in lc.children:
            walk(child, here)

    walk(layer, False)
    return reachable, hidden


def render_visible_meshes(scene, objects):
    """The mesh objects the renderer will actually draw.

    Earned by a G4 firing on 2026-08-10. Blender's glTF importer creates a collection
    named `glTF_not_exported` with `hide_render=True` and drops a 42-vertex Icosphere
    of world radius 1.0 into it. Selecting subject geometry by `type == 'MESH'` swept
    that decoy up, which (a) inflated the auto camera radius so the subject was framed
    too small and (b) made G4's expected bbox far larger than the rendered mask. The
    gate fired; this is the defect it found.

    `visible_get()` is deliberately not used: it reports *viewport* visibility, and a
    collection can be hidden in render while visible in the viewport. Render visibility
    is `hide_render` on the object, plus `hide_render` anywhere up its collection
    ancestry, plus presence in the view layer.
    """
    reachable, hidden = collection_render_flags(scene)
    drawable = reachable - hidden
    keep = []
    for ob in objects:
        if ob.type != "MESH" or ob.hide_render:
            continue
        # An object renders if it is reachable through at least one collection that is
        # neither excluded from the view layer nor hidden from render.
        if not any(c.name in drawable for c in ob.users_collection):
            continue
        keep.append(ob)
    return keep


def configure_render(scene, spec, width, height):
    """Apply `spec['render']`, resolution, integer `fps`, and timeline range to `scene`.

    Configures CYCLES (deterministic seed 0, box pixel filter, denoising off) or EEVEE
    sampling, pins `fps_base = 1.0` with integer `spec['frames']['fps']`, sets the frame
    range (`1..count` for `per_frame` subject animation, `1..1` otherwise), and settles
    the scene on frame 1.
    """
    r = spec["render"]
    scene.render.engine = r["engine"]
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = bool(r["film_transparent"])
    scene.render.filter_size = float(r["filter_size"])
    scene.render.use_persistent_data = True

    if r["engine"] == "CYCLES":
        scene.cycles.samples = int(r["samples"])
        scene.cycles.use_denoising = False
        scene.cycles.pixel_filter_type = "BOX"
        scene.cycles.filter_width = float(r["filter_size"])
        scene.cycles.seed = 0
    else:
        scene.eevee.taa_render_samples = int(r["samples"])

    # The frame rate is set BEFORE anything else touches the timeline because glTF stores
    # keyframe times in **seconds**. An action exported at 16 fps and evaluated at Blender's
    # 24 fps default lands its keys on different frames, so a 33-frame arc would be sampled
    # over 22 of them and the last third of the shot would hold the final pose. Nothing
    # errors when that happens; the arc is simply the wrong shape.
    scene.render.fps = int(spec["frames"]["fps"])
    scene.render.fps_base = 1.0

    animation = spec["subject"]["animation"]
    if animation == "per_frame":
        # E03 renders a performance: the frame range spans the shot and `set_scene_frame`
        # advances it per control frame. G6 checks the subject actually moved.
        scene.frame_start = 1
        scene.frame_end = int(spec["frames"]["count"])
    else:
        # E01/E02 render an existing pose, not a performance: the scene frame is pinned so
        # any animation the asset carries cannot move the subject while the camera does.
        # P3 measures normalisation on *static* geometry, and this is what makes it static.
        scene.frame_start = 1
        scene.frame_end = 1
    scene.frame_set(1)
    return scene


def set_scene_frame(scene, frame_index):
    """Advance the timeline to control frame `frame_index` (0-based) and settle it.

    Scene frames are 1-based and control frames are 0-based, so the shot's first control
    frame is scene frame 1 — which is also the frame `configure_render` leaves the scene on
    and the frame the bind pose is authored at.

    The depsgraph update is not optional: `frame_set` schedules the evaluation, and reading
    `matrix_world` or evaluated vertices before it settles returns the *previous* frame's
    values. That failure is silent and would show up as a one-frame lag between the control
    and its own manifest.
    """
    scene.frame_set(1 + int(frame_index))
    bpy.context.view_layer.update()
    return scene.frame_current


# ------------------------------------------------------------------------ geometry


def _evaluated_world_vertices(objects, census=None):
    """World-space vertex positions of every mesh object, as one (N, 3) array.

    **Two silent drop paths, and the census that makes them legible** (F-e6d76657, wave 25).
    An object leaves this measurement without a trace on either of two branches —
    `except RuntimeError: continue` (an evaluated object with no mesh to give) and
    `me is None or len(me.vertices) == 0` (an object that gave an empty one) — and the
    return is a bare (N, 3) array, so no caller could learn how many of the objects it
    handed in actually contributed.

    MEASURED in this worktree on `580af47` under a stub `bpy`, three render-visible mesh
    objects: one 4-vertex body at world offset 1, one whose `to_mesh()` raises
    `RuntimeError`, one whose `to_mesh()` returns `None`, the latter two at world offset
    100. The call returned a **(4, 3)** array and `_sphere` over it gave centre
    `[1.5, 1.5, 1.5]`, radius **0.866** — the body alone — while the same three objects
    with all three contributing give centre `[51.0, 51.0, 51.0]` and radius **86.6**. The
    shot would be framed on a fraction of the subject.

    The ALL-drop case is guarded, and by all three consumers: `_sphere` returns None over
    an empty array (measured in the same run) and `stage_render.py::prepare`,
    `preview_walk.py::main` and `probe_subject.py::probe_one` each refuse or record on
    `bounds is None`. The PARTIAL case is the one that mis-frames the shot, and it is the
    unguarded one: `stage_render`'s refusal evidence quotes `n_render_visible_meshes:
    len(meshes)`, the count BEFORE the drop, so the number in the record names a population
    that did not contribute.

    **Two populations, counted separately** — the shape this domain settled one module over
    in wave 16, where `turnaround._pixel_pairs` returns `carrying`, `skipped` and
    `unreadable` beside the distances for exactly this reason (F-1935e0e1 / F-e207fd20).
    Pass a dict as `census` and it is filled with `n_objects`, `n_contributing`,
    `n_dropped`, `n_vertices` and `dropped` (one `{name, reason}` row per dropped object);
    `world_bounds_census` and `unfiltered_world_bounds_census` below are the public names
    that hand it back beside the bounds, so a framing receipt can state the population it
    was measured over. The array return is UNCHANGED for every existing caller — the count
    is what was missing, not the geometry.

    Whether a partial drop should also REFUSE is the maintainer's call and is not decided
    here; the count is not optional either way.
    """
    depsgraph = bpy.context.evaluated_depsgraph_get()
    chunks = []
    dropped = []
    n_objects = 0
    for ob in objects:
        n_objects += 1
        ev = ob.evaluated_get(depsgraph)
        try:
            me = ev.to_mesh()
        except RuntimeError as exc:
            dropped.append({"name": str(getattr(ob, "name", ob)),
                            "reason": "to_mesh_raised_runtime_error",
                            "detail": str(exc)})
            continue
        try:
            if me is None or len(me.vertices) == 0:
                dropped.append({"name": str(getattr(ob, "name", ob)),
                                "reason": ("to_mesh_returned_none" if me is None
                                           else "evaluated_mesh_has_no_vertices")})
                continue
            co = np.empty(len(me.vertices) * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            M = np.array(ev.matrix_world, dtype=np.float64)
            chunks.append(co @ M[:3, :3].T + M[:3, 3])
        finally:
            ev.to_mesh_clear()
    pts = (np.zeros((0, 3), dtype=np.float64) if not chunks
           else np.concatenate(chunks, axis=0))
    if census is not None:
        census.clear()
        census.update({
            "n_objects": n_objects,
            "n_contributing": n_objects - len(dropped),
            "n_dropped": len(dropped),
            "n_vertices": int(pts.shape[0]),
            "dropped": dropped,
        })
    return pts


def evaluated_world_vertices(scene, objects, census=None):
    """World-space vertices of the objects that will actually RENDER, as one (N, 3) array.

    The public entry point. `_evaluated_world_vertices` is the unfiltered primitive, and
    two tools outside this module import it by its underscore name and apply no visibility
    filter at all, so geometry that will never reach a frame can define a measurement -
    the failure `render_visible_meshes` exists for, reintroduced one import at a time. This
    name takes the scene and filters first, and there is no shape of it that skips the
    filter.

    `census`, when a dict is passed, is filled with the drop census
    `_evaluated_world_vertices` records (F-e6d76657): its `n_objects` is the count AFTER
    the visibility filter, which is the population a framing receipt should be quoting.
    """
    return _evaluated_world_vertices(render_visible_meshes(scene, objects), census=census)


def _points_to_measure(objects, scene, census=None):
    """The vertices a measurement should read — filtered whenever a scene is available.

    F-0e29613a. `evaluated_world_vertices(scene, objects)` was introduced so that "there
    is no shape of it that skips the filter", but the split guarded ONE entry point of
    five: `world_bounds`, `world_bounds_over_frames`, `evaluated_geometry_signature` and
    `projected_bbox_px` all still called the unfiltered primitive on whatever object list
    they were handed, so the visibility obligation stayed on every caller of those four —
    the state the public name was created to end. Every production caller measured on this
    tree does pass a `render_visible_meshes` result, so this is a shape rather than a live
    defect; it is also the shape the defect came back through once already, one import at
    a time. This funnel is where a scene turns the obligation back into the module's.

    `scene=None` keeps the caller-filtered contract for the sites that have already
    selected (and for `unfiltered_world_bounds`, the one measurement that is DELIBERATELY
    naive: `probe_subject` reports the difference between the two, so filtering that row
    would silently turn its comparison into a no-op).

    `census` (F-e6d76657) is passed straight through on both branches, so a caller that
    wants the drop count gets it whichever side of the filter it is on.
    """
    if scene is not None:
        return evaluated_world_vertices(scene, objects, census=census)
    return _evaluated_world_vertices(objects, census=census)


def _require_finite_pts(pts, where):
    """Validate that a vertex cloud is numeric and contains no NaN/Inf values."""
    err = None
    arr = None
    try:
        arr = np.asarray(pts, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        err = str(exc)
    bad_count = 0 if arr is None else int((~np.isfinite(arr)).sum())
    if err is not None or bad_count > 0:
        raise ArmatureError(
            f"{where}: vertex cloud is non-finite or unreadable"
            + (f" ({err})" if err else f" ({bad_count} non-finite value(s))"),
            {"gate": None, "andon": "ArmatureError",
             "clause": "vertex_cloud_not_finite", "where": where,
             "n_non_finite": bad_count})
    return arr


def _sphere(pts):
    """(center, half_extent, bounding_sphere_radius) over a vertex cloud, or None."""
    pts = _require_finite_pts(pts, "_sphere")
    if pts.shape[0] == 0:
        return None
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    center = (lo + hi) * 0.5
    half = (hi - lo) * 0.5
    radius = float(np.linalg.norm(pts - center, axis=1).max())
    return center, half, radius


def world_bounds(objects, scene):
    """(center, half_extent, bounding_sphere_radius) over the RENDER-VISIBLE geometry.

    `scene` is REQUIRED and may not be None: this function filters by render visibility
    itself, and there is no shape of it that does not. The deliberately naive measurement
    has its own public name, `unfiltered_world_bounds`.

    **Why omitting `scene` was the naive measurement, and why it is gone** (F-08b5c1b8,
    measured 2026-09-04; signature tightened by F-e2be2262 / F-efe65849, wave 12). With
    `scene` omitted this routed through `_points_to_measure`'s
    `return _evaluated_world_vertices(objects)` and was behaviourally IDENTICAL to
    `unfiltered_world_bounds`: under the bpy stub with `_evaluated_world_vertices`
    monkeypatched to record its argument, `world_bounds(["decoy", "real"])` and
    `unfiltered_world_bounds(["decoy", "real"])` returned the same triple and were handed
    the same object list. So a deliberately naive row and a forgotten `scene=` read the
    same way to a reader — and to the census that polices naive measurement, which keys on
    the private name `_evaluated_world_vertices` appearing in a tool's source, a name that
    spelling never mentions.

    **The claim that used to stand here, corrected in place with the measurement that
    overturned it** (F-e2be2262). This docstring read: "The guard on the other spelling is
    a suite-side ban ... not a refusal here: three call sites in other domains still omit
    it and the signature cannot tighten until they move." Re-derived by grep across
    `tools/` and `tests/` on the wave-12 base (`89269f1`), re-derived and re-anchored on the
    SYMBOL 2026-09-04 (F-0f035830 — four of the five line numbers below had already drifted
    onto unrelated code): every live `world_bounds(...)` call passes a scene —
    `preview_walk.py::main`, `probe_subject.py::probe_one`, `stage_render.py::prepare`,
    `tests/blender/check_visibility.py::filtered_bounds` and
    `tests/test_blender_scene_pure.py::test_world_bounds_filters_by_render_visibility_when_it_is_given_the_scene`
    — and the single omission left, `tools/superseded/render_reference.py::main`, is inside
    `UNFILTERED_BAN_EXEMPT_DIRS` by name and date. **Zero live call sites, not three**, so
    the signature could tighten and now has. It is the second time this same docstring asserted a call-site relationship
    the tree did not have (F-08b5c1b8 corrected `unfiltered_world_bounds`'s "probe_subject
    reports the naive bounds" for the same reason), which is why the correction is written
    here beside the claim rather than substituted for it.

    **The two doors that are still open are named, because this one is not the one
    production uses naively** (F-efe65849). `_points_to_measure` has three public entry
    points; `evaluated_geometry_signature` and `projected_bbox_px` keep their `scene=None`
    default, so the naive door is still open on both.

    **Corrected in place 2026-09-04 (F-0f035830): the four call sites this paragraph named
    as omitting the scene now all PASS it.** The paragraph said they "ARE called with the
    scene omitted" and cited four line numbers, every one of which had drifted onto
    unrelated code. Re-derived by grep and re-anchored on the symbol:
    `check_relift.py::signatures`, `render_start_frame.py::main` and
    `stage_render.py::render_frame` (twice — the geometry signature and the projected bbox)
    are the four sites, and each spells `scene=` explicitly today. The naming half of the
    finding is therefore closed by the call sites themselves; what is left open is the
    SIGNATURE, which still defaults `scene=None` on both doors, so a fifth caller can omit
    it silently. Tightening those two defaults is a separate change with its own callers to
    move; the ban's population half (widening `BOUNDS_FAMILY` to all three doors by
    behaviour) is the tests domain's. What is closed here is the one door whose naive
    spelling had no remaining caller.

    A superseded tool calling the old shape (`tools/superseded/render_reference.py::main`)
    will now raise where it calls. That file is a recorded failure kept runnable for its
    reason, not a route; the exempt list names it, and the refusal it now gets says what to
    call instead.
    """
    if scene is None:
        raise MeasurementWithoutScene(
            f"world_bounds measures the geometry that will actually RENDER and needs "
            f"the scene to filter with; `scene=None` is the naive measurement wearing the "
            f"filtered name over "
            f"{len(objects) if hasattr(objects, '__len__') else 'an unsized collection of'} "
            f"object(s). Pass the scene, or call "
            "`blender_scene.unfiltered_world_bounds(objects)` if the naive bounds are what "
            "you want — that name is what a deliberately unfiltered reading is called here",
            {"gate": None, "andon": "MeasurementWithoutScene",
             "clause": "world_bounds_without_scene",
             "n_objects": len(objects) if hasattr(objects, "__len__") else None})
    return _sphere(_points_to_measure(objects, scene))


def unfiltered_world_bounds(objects):
    """`world_bounds` over the objects AS GIVEN — the deliberately naive measurement.

    A public name for the one thing that must not be filtered: a session compares the naive
    bounds against the filtered ones to see what the glTF importer's hidden decoy would have
    done to the framing.

    **Its caller, corrected in place 2026-09-04** (F-08b5c1b8). This docstring said
    "`probe_subject` reports the naive bounds beside the filtered ones". Measured by grep
    across `tools/` and `tests/` on the wave-10 base: the ONLY call site of this name in the
    tree was `tests/blender/check_visibility.py::naive_bounds`, and
    `tools/probe_subject.py::probe_one` still read `naive =
    blender_scene.world_bounds(meshes)` — so the named production consumer did not use the
    name, and the docstring asserted a relationship the tree did not have. (Re-anchored on
    the symbol 2026-09-04, F-0f035830: `probe_subject.py:75` had become a blank line, and
    `probe_subject` was routed onto this name in wave 12 — it calls
    `unfiltered_world_bounds` today.)
    `check_visibility.py` pins that the filtered and naive bounds differ; the instruments
    domain is routing `probe_subject` onto this name in the same wave.

    Naming it here keeps that row honest AND keeps tools out of the private primitive, which
    `tests/test_render_visibility.py` bans.
    """
    return _sphere(_evaluated_world_vertices(objects))


def world_bounds_census(objects, scene):
    """`(bounds, census)` — `world_bounds` beside the population it was measured over.

    F-e6d76657, wave 25. `world_bounds` returns a triple (or None) and every caller unpacks
    it, so the drop census cannot ride that return without breaking them; this is the name
    that hands both back. `bounds` is exactly what `world_bounds` returns for the same
    arguments, and `census` is `_evaluated_world_vertices`' dict — `n_objects`,
    `n_contributing`, `n_dropped`, `n_vertices`, `dropped`.

    `n_objects` here is the count AFTER `render_visible_meshes` and BEFORE the two drop
    branches, which is the number a framing receipt has to state beside the bounds:
    `stage_render`'s refusal evidence quotes `n_render_visible_meshes` taken before both,
    and on a partial drop that is a population which did not contribute. Adopting this name
    there is instruments-measure's half and is posted to the wave-25 seams inbox; the count
    exists here either way.
    """
    census = {}
    pts = evaluated_world_vertices(scene, objects, census=census)
    return _sphere(pts), census


def unfiltered_world_bounds_census(objects):
    """`(bounds, census)` — `unfiltered_world_bounds`' sibling, same contract.

    The naive measurement gets the census too, because `probe_subject` reports the naive
    bounds BESIDE the filtered ones and a difference between two numbers is only readable
    when both name the population they were taken over.

    It goes through `_points_to_measure(objects, None)` rather than through the private
    primitive directly, so
    `tests/test_blender_scene_pure.test_the_unfiltered_primitive_has_exactly_three_readers_inside_the_module`
    stays a census of three and this name does not become a fourth door onto the naive
    reading. `scene=None` there is the DELIBERATELY naive branch that funnel's own docstring
    names, so the measurement is `unfiltered_world_bounds`' to the value.
    """
    census = {}
    pts = _points_to_measure(objects, None, census=census)
    return _sphere(pts), census


def union_sphere(frame_points):
    """(center, half_extent, radius) over a sequence of per-frame (N, 3) arrays.

    Pure — no bpy — so the arithmetic that decides a shot's framing is testable without a
    render. `frame_points` is a CALLABLE returning a fresh iterator, because the union
    centre is not known until every frame has been seen and the radius is measured about
    THAT centre: the function walks the frames twice rather than keeping them, which is the
    whole point (F-39c191a8). Handing it a plain iterator raises, because a single-use
    iterator would leave the radius pass reading nothing and returning 0.0 — a bounding
    sphere of radius zero around a real subject, with every other check green.

    **Callability was never the invariant** (F-ae34fe44). `lambda: it` over a spent
    iterator is callable and returns radius 0.0; so does a generator function closing over
    a spent source, which is the exact shape `world_bounds_over_frames.frames()` uses. The
    frames each pass yields are counted and compared, and a disagreement raises
    `NonReiterableFrames` with both counts. See that class.

    Returns None when no frame carried geometry.
    """
    if not callable(frame_points):
        # F-9fab7829, wave 12: this was a bare `TypeError`, which the 21-tool halt contract
        # records as "FAILED - an unhandled error" at exit 1. It is a refusal, and the class
        # that already exists for this function's refusals is `NonReiterableFrames`.
        raise NonReiterableFrames(
            f"union_sphere takes a CALLABLE returning a fresh iterator of per-frame "
            f"vertex arrays, and was given a {type(frame_points).__name__}: it walks the "
            f"frames twice (the radius is measured "
            "about a centre that is not known until the first pass ends), and a "
            "single-use iterator would silently make the second pass read nothing",
            {"gate": None, "andon": "NonReiterableFrames",
             "clause": "frame_source_not_callable",
             "given_type": type(frame_points).__name__})

    lo = hi = None
    n_first = 0
    for pts in frame_points():
        n_first += 1
        pts = _require_finite_pts(pts, "union_sphere")
        if pts.shape[0] == 0:
            continue
        f_lo, f_hi = pts.min(axis=0), pts.max(axis=0)
        lo = f_lo if lo is None else np.minimum(lo, f_lo)
        hi = f_hi if hi is None else np.maximum(hi, f_hi)
    if lo is None:
        return None

    center = (lo + hi) * 0.5
    half = (hi - lo) * 0.5
    # Measured about the UNION centre over every frame's vertices, so it bounds the whole
    # performance rather than the worst single frame about its own centre.
    radius = 0.0
    n_second = 0
    for pts in frame_points():
        n_second += 1
        pts = _require_finite_pts(pts, "union_sphere")
        if pts.shape[0] == 0:
            continue
        radius = max(radius, float(np.linalg.norm(pts - center, axis=1).max()))
    # Counted, not assumed. The frames are counted BEFORE the empty-array skip, so this
    # reads re-iterability itself rather than the geometry that survived it.
    if n_second != n_first:
        raise NonReiterableFrames(
            f"the frame source is not re-iterable: the first pass yielded {n_first} "
            f"frame(s) and the second pass {n_second}. The union radius is measured about "
            f"a centre the first pass computes, so the two passes must see the same "
            f"frames; a spent iterator yields zero and returns a bounding sphere of "
            f"radius 0.0 around a real subject, which is auto_radius's only size input",
            {"gate": None, "andon": "NonReiterableFrames",
             "clause": "frame_source_not_reiterable",
             "n_first_pass": n_first, "n_second_pass": n_second})
    return center, half, radius


def world_bounds_over_frames(scene, objects, count):
    """`world_bounds` over the union of every frame in the shot.

    A performance changes the subject's extent, so bounds taken at the bind pose are the
    wrong input to `auto_radius`. E03's arc is the concrete case: the wire figure is 1.000
    tall in T-pose, and raising the right arm overhead puts the wrist above the head — a
    camera fitted to the bind pose frames the shot too tightly and crops the hand out at
    exactly the moment the experiment is asking about.

    Fitting the union instead makes framing constant across the shot, which matters twice
    over here: the camera is static, so any breathing in the framing would be the subject's
    size changing rather than the camera moving, and that is a second variable inside a
    measurement of one.

    **The frames are walked twice and none is retained** (F-39c191a8). This used to do
    `centers.append(pts)` - appending every frame's FULL evaluated vertex array, held until
    a second loop consumed it - so peak resident memory was the whole shot's geometry at
    once: on the performer (306,110 faces, `_evaluated_world_vertices` returns float64)
    roughly 0.3 GB for an 81-frame shot and 1.2 GB for a 320-frame one, on a rig whose GPU
    work runs under a VRAM watchdog and whose Blender process is doing the render. The
    union radius needs the union centre, which is not known until every frame has been
    seen, so the honest shape is two passes over the frames rather than one pass plus a
    list. The trade is stated rather than hidden: depsgraph evaluation happens twice per
    frame, and resident memory falls from O(frames x vertices) to O(vertices).
    """
    def frames():
        for i in range(count):
            set_scene_frame(scene, i)
            # Through the filtering reader (F-0e29613a): this function already holds the
            # scene, so there was never a reason for it to read the unfiltered primitive.
            pts = evaluated_world_vertices(scene, objects)
            if pts.shape[0]:
                yield pts

    result = union_sphere(frames)
    set_scene_frame(scene, 0)
    return result


def evaluated_geometry_signature(objects, scene=None):
    """A hash of the subject's evaluated world-space vertices at the current frame.

    G6's quantity. Taken from *evaluated* geometry so it follows the imported glTF action,
    parenting and modifiers — the authored intent is irrelevant here, only what the
    renderer is about to draw. Rounded to 1e-9 before hashing so float noise in the
    depsgraph cannot manufacture motion that is not there.

    Pass `scene` and this filters by render visibility itself (F-0e29613a); omit it and
    the caller carries that obligation. See `_points_to_measure`.
    """
    pts = _points_to_measure(objects, scene)
    if pts.shape[0] == 0:
        return "empty"
    return hashlib.sha256(np.round(pts, 9).tobytes()).hexdigest()


# -------------------------------------------------------------------------- camera


class CameraGeometry(ArmatureError):
    """A camera number the projection divides by is not one a shot can be composed from.

    F-329a9555, wave 18. `half_fovs` here is the byte-twin `tests/test_framing.py::
    test_half_fovs_matches_blenders` pins `framing.half_fovs` against, and neither copy
    carried a clause. Measured on the wave-18 base: `half_fovs(50.0, 0.0, 832, 480)`
    returns `(0.0, 0.0)`, so `auto_radius`' `sphere_radius / math.sin(min(hx, hy))` is a
    bare `ZeroDivisionError`; `half_fovs(nan, 36.0, ...)` returns `(nan, nan)` and places
    the orbit camera at a NaN radius; and a negative lens returns a NEGATIVE half-FOV,
    which point-mirrors every projected point about the frame centre.

    The refusal lives in `half_fovs` rather than in `auto_radius` because that is the
    function performing the step both of them divide by — one clause per copy, not one per
    division.

    It is a plain refusal, not a gate: nothing here is an andon standing in front of an
    irreversible step, and the honest halt record is "REFUSED" with `gate` null and the
    class name under `andon`. It carries no `__init__` of its own, so
    `armature_core.errors.ArmatureError` stores the receipt the raising line passes and
    manufactures nothing when a raise carries none.
    """


def half_fovs(lens_mm, sensor_mm, width, height):
    """Half field-of-view in radians per axis, matching Blender's AUTO sensor fit.

    The clauses are spelled inline rather than factored into a helper because
    `tests/test_framing.py::test_half_fovs_matches_blenders` slices this function's SOURCE
    out of the file and executes it in an isolated namespace to compare it against
    `framing.half_fovs`; a helper call would be a name that slice cannot resolve. See
    `CameraGeometry` for what each clause stands on.
    """
    for _name, _v in (("width", width), ("height", height)):
        try:
            _f = float(_v)
        except (TypeError, ValueError):
            _f = float("nan")
        if not (math.isfinite(_f) and _f > 0.0):
            raise CameraGeometry(
                f"{_name}={_v!r} is not a finite positive number of pixels; the AUTO "
                f"sensor fit divides one sensor dimension by the frame's aspect and "
                f"`width >= height` chooses which",
                {"gate": None, "andon": "CameraGeometry",
                 "clause": "frame_size_not_positive", _name: _v,
                 "width": width, "height": height})
    for _name, _v in (("sensor_mm", sensor_mm), ("lens_mm", lens_mm)):
        try:
            _f = float(_v)
        except (TypeError, ValueError):
            _f = float("nan")
        if not (math.isfinite(_f) and _f > 0.0):
            # The clause word is assigned as a LITERAL rather than interpolated
            # (`f"{_name}_not_finite_and_positive"`, wave 25's `[proactive]` seed on this
            # file). `tests/_census_nodes.clause_literals` — the ONE walk over the clause
            # vocabulary — reads a `Constant` inside an evidence dict and a `Constant`
            # assigned into one, and an f-string is neither, so both of this loop's clause
            # words were invisible to the census that exists to notice a clause word being
            # added, misspelled or doubled. MEASURED on `580af47`: the census resolved 9 of
            # this module's 13 family raise sites; these two spellings and the three
            # `CompositorWiring` raises below were the four sites it could not see. The
            # assignment form is used rather than two unrolled blocks because
            # `tests/test_framing.py::test_half_fovs_matches_blenders` slices this
            # function's SOURCE out of the file and execs it in a namespace holding only
            # `math` — no new name may appear here that the slice cannot resolve.
            _ev = {"gate": None, "andon": "CameraGeometry",
                   "lens_mm": lens_mm, "sensor_mm": sensor_mm,
                   "width": width, "height": height}
            if _name == "sensor_mm":
                _ev["clause"] = "sensor_mm_not_finite_and_positive"
            else:
                _ev["clause"] = "lens_mm_not_finite_and_positive"
            raise CameraGeometry(
                f"{_name}={_v!r} is not a finite positive camera number. A zero divides, "
                f"a NaN walks past every comparison in both directions, and a negative "
                f"one returns a negative half-FOV that point-mirrors the frame about its "
                f"centre while every extent and crop check still reads a plausible box",
                _ev)
    if width >= height:
        sx = sensor_mm
        sy = sensor_mm * height / width
    else:
        sy = sensor_mm
        sx = sensor_mm * width / height
    return math.atan(sx * 0.5 / lens_mm), math.atan(sy * 0.5 / lens_mm)


def auto_radius(sphere_radius, lens_mm, sensor_mm, width, height, margin):
    """Orbit radius that fits the subject's bounding sphere with a margin.

    Derived from the subject's own size, and rotation-invariant because it fits a
    sphere: framing does not breathe as the camera goes round, which would otherwise
    put a second variable inside P3's measurement.
    """
    for _name, _v in (("sphere_radius", sphere_radius), ("margin", margin)):
        try:
            _f = float("nan") if isinstance(_v, bool) else float(_v)
        except (TypeError, ValueError):
            _f = float("nan")
        if not (math.isfinite(_f) and _f > 0.0):
            _ev = {"gate": None, "andon": "CameraGeometry",
                   "sphere_radius": repr(sphere_radius) if isinstance(sphere_radius, bool) else sphere_radius,
                   "margin": repr(margin) if isinstance(margin, bool) else margin}
            if _name == "sphere_radius":
                _ev["clause"] = "sphere_radius_not_finite_and_positive"
            else:
                _ev["clause"] = "margin_not_finite_and_positive"
            raise CameraGeometry(
                f"{_name}={_v!r} is not a finite positive camera framing number",
                _ev)
    hx, hy = half_fovs(lens_mm, sensor_mm, width, height)
    return float(float(sphere_radius) / math.sin(min(hx, hy)) * float(margin))


def orbit_azimuth(frame_index, count, start_deg, sweep_deg):
    """Azimuth of one frame. `sweep` is the angle of the closed path: frame `count`
    would coincide with frame 0, so a 360 sweep does not render the first pose twice."""
    import math as _math

    try:
        _n = int(count)
    except (TypeError, ValueError, OverflowError):
        _n = 0
    if isinstance(count, bool) or _n < 1 or (isinstance(count, float) and count != _n):
        raise CameraGeometry(
            f"orbit_azimuth needs count >= 1, got {count!r}",
            {"gate": None, "andon": "CameraGeometry",
             "clause": "orbit_count_not_positive", "count": repr(count)})
    vals = {}
    for _name, _raw in (("frame_index", frame_index),
                        ("start_deg", start_deg),
                        ("sweep_deg", sweep_deg)):
        if isinstance(_raw, bool) or type(_raw).__name__ == "bool_":
            _f = float("nan")
        else:
            try:
                _f = float(_raw)
            except (TypeError, ValueError, OverflowError):
                _f = float("nan")
        if not _math.isfinite(_f):
            raise CameraGeometry(
                f"orbit_azimuth {_name}={_raw!r} is not a finite non-bool number",
                {"gate": None, "andon": "CameraGeometry",
                 "clause": "orbit_angle_not_finite",
                 "param": _name, "value": repr(_raw)})
        vals[_name] = _f
    return vals["start_deg"] + vals["sweep_deg"] * (vals["frame_index"] / float(_n))


def orbit_matrix(target, radius, elevation_deg, azimuth_deg):
    """Build a 4x4 camera `matrix_world` orbiting `target` at `(radius, elevation_deg, azimuth_deg)`.

    Places the camera in Blender's Z-up world frame and tracks `target` down the camera's
    local `-Z` axis with `+Y` up (`to_track_quat('-Z', 'Y')`). Refuses non-finite targets,
    non-positive radii, non-finite angles, and vertical gimbal lock (`|cos(el)| < 1e-9`)
    with `CameraGeometry`.
    """
    t_vals = []
    if not isinstance(target, (str, bytes, dict, set, frozenset)):
        try:
            raw_seq = tuple(target)
        except TypeError:
            raw_seq = ()
        if len(raw_seq) == 3:
            for v in raw_seq:
                if isinstance(v, bool) or type(v).__name__ == "bool_":
                    t_vals = []
                    break
                try:
                    fv = float(v)
                except (TypeError, ValueError, OverflowError):
                    t_vals = []
                    break
                if not math.isfinite(fv):
                    t_vals = []
                    break
                t_vals.append(fv)
    if len(t_vals) != 3:
        raise CameraGeometry(
            f"orbit_matrix target={target!r} is not three finite non-bool numbers",
            {"gate": None, "andon": "CameraGeometry",
             "clause": "orbit_target_not_finite", "target": repr(target)})
    try:
        r = float("nan") if isinstance(radius, bool) or type(radius).__name__ == "bool_" else float(radius)
    except (TypeError, ValueError, OverflowError):
        r = float("nan")
    if not (math.isfinite(r) and r > 0.0):
        raise CameraGeometry(
            f"orbit_matrix radius={radius!r} must be a finite positive distance",
            {"gate": None, "andon": "CameraGeometry",
             "clause": "orbit_radius_not_positive", "radius": repr(radius)})
    ang = {}
    for _name, _raw in (("elevation_deg", elevation_deg), ("azimuth_deg", azimuth_deg)):
        try:
            fv = float("nan") if isinstance(_raw, bool) or type(_raw).__name__ == "bool_" else float(_raw)
        except (TypeError, ValueError, OverflowError):
            fv = float("nan")
        if not math.isfinite(fv):
            raise CameraGeometry(
                f"orbit_matrix {_name}={_raw!r} is not a finite non-bool angle",
                {"gate": None, "andon": "CameraGeometry",
                 "clause": "orbit_matrix_angle_not_finite",
                 "param": _name, "value": repr(_raw)})
        ang[_name] = fv
    el = math.radians(ang["elevation_deg"])
    az = math.radians(ang["azimuth_deg"])
    if abs(math.cos(el)) < 1e-9:
        raise CameraGeometry(
            f"orbit_matrix elevation_deg={ang['elevation_deg']!r} looks straight up/down "
            f"(cos(el)={math.cos(el):.3e}); camera roll is gimbal-degenerate",
            {"gate": None, "andon": "CameraGeometry",
             "clause": "orbit_elevation_gimbal_lock",
             "elevation_deg": ang["elevation_deg"]})
    offset = mathutils.Vector(
        (
            r * math.cos(el) * math.cos(az),
            r * math.cos(el) * math.sin(az),
            r * math.sin(el),
        )
    )
    pos = mathutils.Vector(tuple(t_vals)) + offset
    direction = mathutils.Vector(tuple(t_vals)) - pos
    rot = direction.to_track_quat("-Z", "Y").to_matrix().to_4x4()
    return mathutils.Matrix.Translation(pos) @ rot


def make_camera(scene, spec):
    """Create and link `armature_cam` from `spec['camera']` (`lens_mm`, `sensor_mm`, clip range).

    Uses `sensor_fit = 'AUTO'` to match `half_fovs` (`sensor_mm` spans `max(width, height)`),
    links the camera object into `scene.collection`, and assigns `scene.camera`.
    """
    cam_data = bpy.data.cameras.new("armature_cam")
    c = spec["camera"]
    cam_data.lens = float(c["lens_mm"])
    cam_data.sensor_fit = "AUTO"
    cam_data.sensor_width = float(c["sensor_mm"])
    cam_data.clip_start = float(c["clip_start"])
    cam_data.clip_end = float(c["clip_end"])
    cam = bpy.data.objects.new("armature_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam


def projected_bbox_px(cam, objects, width, height, scene=None):
    """Pixel bbox of every mesh vertex pushed through the camera matrix.

    For a polygonal mesh whose silhouette outline runs along edges between vertices,
    this is the *exact* expected mask bbox — which is what lets G4's tolerance be
    tight enough to bind in both directions.

    Pass `scene` and this filters by render visibility itself (F-0e29613a); omit it and
    the caller carries that obligation. See `_points_to_measure`.
    """
    for _name, _raw in (("width", width), ("height", height)):
        if (isinstance(_raw, bool) or type(_raw).__name__ == "bool_"
                or not isinstance(_raw, numbers.Integral) or int(_raw) <= 0):
            raise CameraGeometry(
                f"projected_bbox_px {_name}={_raw!r} must be a positive integer",
                {"gate": None, "andon": "CameraGeometry",
                 "clause": "projected_bbox_frame_size_not_positive",
                 _name: repr(_raw), "width": repr(width), "height": repr(height)})
    width, height = int(width), int(height)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    pts = _points_to_measure(objects, scene)
    if pts.shape[0] == 0:
        return None

    proj = np.array(cam.calc_matrix_camera(depsgraph, x=width, y=height), dtype=np.float64)
    view = np.array(cam.matrix_world.inverted(), dtype=np.float64)
    mvp = proj @ view

    homo = np.concatenate([pts, np.ones((pts.shape[0], 1))], axis=1)
    clip = homo @ mvp.T
    w = clip[:, 3]
    in_front = w > 1e-9
    if not in_front.any():
        return None
    ndc = clip[in_front, :3] / w[in_front, None]

    px = (ndc[:, 0] * 0.5 + 0.5) * width
    py = (1.0 - (ndc[:, 1] * 0.5 + 0.5)) * height

    inside = (px >= 0) & (px <= width) & (py >= 0) & (py <= height)
    if not inside.any():
        return None
    px, py = px[inside], py[inside]

    x0 = int(np.clip(np.floor(px.min()), 0, width - 1))
    x1 = int(np.clip(np.ceil(px.max()) - 1, 0, width - 1))
    y0 = int(np.clip(np.floor(py.min()), 0, height - 1))
    y1 = int(np.clip(np.ceil(py.max()) - 1, 0, height - 1))
    return (x0, y0, max(x0, x1), max(y0, y1))


# ---------------------------------------------------------------------- compositor


class CompositorWiring(GateFailure):
    """Gate COMPOSITOR — the render passes are not wired to the sockets they claim.

    The three checks this replaces raised a bare `RuntimeError` with no gate id and no
    evidence (F-ac989919), while their own comment named them as the andon: "a dry_run PASS
    does not prove link sanity — check the topology in code". `ArmatureError` subclasses
    `RuntimeError`, so this was not merely untyped: `stage_render.py::__main__` classifies
    on the family and writes the halt contract's `<PREFIX>_HALT` line before exiting (the
    `GATE_FAILURE` / `GATE_EVIDENCE` prints this used to name were deleted in wave 12;
    corrected in passing), so a bare `RuntimeError` was recorded as "FAILED — an unhandled
    error" at exit 1 rather than as the andon it is, with no gate id and no evidence for an
    orchestrator or a later reader to key on. (Re-anchored on the symbol 2026-09-04,
    F-0f035830: the cited `stage_render.py:508` had become a blank line, and the handler
    catches `BaseException` — the "escaped entirely" reading was the wave-12 shape and is
    corrected here rather than deleted, because exit 1 with `"gate": null` is the same
    false record by a different route.) The
    Depth pass wired to the Alpha socket is the case: the run stops, correctly, and leaves
    nothing behind saying which andon stopped it.
    """

    gate = "COMPOSITOR"


def gate_compositor_wiring(tag, expected_socket, render_layers_name, incoming):
    """Gate COMPOSITOR — ANDON — one link, from the Render Layers node, on the right socket.

    `incoming` is `[(from_node_name, from_socket_name), ...]` for the links arriving at
    this output node. Plain tuples, not bpy proxies, so the topology this gate decides on
    is checkable without a render.
    """
    ev = {"gate": "COMPOSITOR", "andon": "CompositorWiring", "tag": tag,
          "expected_socket": expected_socket,
          "render_layers_node": render_layers_name,
          "n_links": len(incoming),
          "incoming": [[str(a), str(b)] for a, b in incoming]}

    # Gate COMPOSITOR's three refusals carried NO `clause` key at all on `580af47` — the
    # only three raises in this module with none, and three of the four sites the clause
    # census could not see (wave 25's `[proactive]` seed on this file). A halt reader keys
    # on that string and never on the sentence around it, and these three sentences are the
    # ones that say WHICH way the control sequence was mis-wired: no link, the wrong source
    # node, or the right node's wrong socket. `stage_render` reads these refusals; the words
    # are posted to the wave-25 seams inbox so that domain can key on them.
    if len(incoming) != 1:
        ev["clause"] = "compositor_link_count"
        raise CompositorWiring(
            f"compositor wiring for {tag!r}: expected exactly 1 incoming link, got "
            f"{len(incoming)}. A pass with no link writes a blank channel and a pass with "
            f"two writes whichever the compositor evaluated last; both produce a run whose "
            f"files are all present and correctly sized",
            ev)

    from_node, from_socket = incoming[0]
    ev["from_node"] = str(from_node)
    ev["got_socket"] = str(from_socket)

    if str(from_node) != render_layers_name:
        ev["clause"] = "compositor_source_is_not_render_layers"
        raise CompositorWiring(
            f"compositor wiring for {tag!r}: source is {from_node!r}, not the Render "
            f"Layers node {render_layers_name!r}", ev)

    if str(from_socket) != expected_socket:
        ev["clause"] = "compositor_socket_is_not_the_pass"
        raise CompositorWiring(
            f"compositor wiring for {tag!r}: connected to socket {from_socket!r}, expected "
            f"{expected_socket!r}. The channel would be written from the wrong pass and "
            f"every file would still open, be the right size, and carry plausible numbers",
            ev)

    ev["verdict"] = (f"{tag} takes its one link from {render_layers_name}."
                     f"{expected_socket}")
    return ev


def setup_passes_and_compositor(scene, exr_dir, need_normal=True):
    """Wire Depth / Normal / Alpha to File Output nodes writing single-layer EXR."""
    vl = scene.view_layers[0]
    vl.use_pass_combined = True
    vl.use_pass_z = True
    vl.use_pass_normal = bool(need_normal)

    ng = bpy.data.node_groups.new("armature_comp", "CompositorNodeTree")
    scene.compositing_node_group = ng
    rl = ng.nodes.new("CompositorNodeRLayers")
    rl.scene = scene

    outputs = {}
    wanted = [("depth", "Depth", "BW", "FLOAT"), ("alpha", "Alpha", "BW", "FLOAT")]
    if need_normal:
        wanted.append(("normal", "Normal", "RGB", "VECTOR"))

    for tag, socket, color_mode, socket_type in wanted:
        node = ng.nodes.new("CompositorNodeOutputFile")
        node.directory = os.path.join(exr_dir, tag)
        node.format.media_type = "IMAGE"
        node.format.file_format = "OPEN_EXR"
        node.format.color_depth = "32"
        node.format.color_mode = color_mode
        node.format.exr_codec = "ZIP"
        node.use_file_extension = True
        node.file_output_items.clear()
        node.file_output_items.new(socket_type, tag)
        ng.links.new(rl.outputs[socket], node.inputs[0])
        outputs[tag] = node

    # A dry_run PASS does not prove link sanity — check the topology in code.
    # `is` is wrong here: bpy hands back a fresh Python proxy per attribute access, so
    # identity comparison on a datablock is always False. Compare names.
    wanted_sockets = {tag: socket for tag, socket, _, _ in wanted}
    for tag, node in outputs.items():
        incoming = [(l.from_node.name, l.from_socket.name)
                    for l in ng.links if l.to_node.name == node.name]
        gate_compositor_wiring(tag, wanted_sockets[tag], rl.name, incoming)
    return outputs


class RenderedFrame(GateFailure):
    """Gate FRAME — the EXRs this function names are not the ones this call drew.

    F-25a5ecbf, wave 18. `bpy.ops.render.render(write_still=False)` at `render_frame` was
    the ONE render invocation in the live tree whose operator status set was neither
    captured nor read. Measured by grep over `tools/` on the wave-18 base: 17 live
    `bpy.ops.render.render` sites, 16 of which assign `render_result = ...` and pass it
    through a `_render_status` copy, and this one discarded it. It is the single member of
    the population `_render_status` was written for that wave 14's sweep could not reach,
    because that sweep enumerated `tools/*.py` and this call lives in `armature_core`.

    **Why the operator's own verdict is the only clause that can tell.** The operator
    returns `{'CANCELLED'}` without raising. `exr_dir` is `os.path.join(work_dir,
    "master")` (`stage_render.py::BlenderBackend.prepare`), stable across runs, and the filename stem is the
    frame index — so nothing distinguishes this run's frame 7 EXRs from the previous run's.
    Every check the consumer has downstream (`os.path.isfile`, `getsize`, a re-read of the
    pixels, and `stage_render`'s `z.shape != (height, width)` shape check) is a property a
    PREVIOUS run's file at the same path satisfies. The frame is then hashed into the
    manifest and becomes a per-frame control image driving a paid generation, with the
    geometry signature and camera matrix of THIS run recorded beside pixels from another.

    On a FIRST run the same cancelled render instead reached `bpy.data.images.load` on an
    absent path and raised an untyped `RuntimeError` — exit 1, "an unhandled error", where
    a refusal at exit 2 belongs.

    **The writer verifies its own output**, so the five clauses are all here rather than at
    the consumer: the operator status; the file reaching disk; a zero-byte file; and the
    stale-target clause, which is `rig_character.gate_glb_written`'s fourth clause applied
    one channel at a time — size AND nanosecond mtime both unchanged from a snapshot taken
    before the render is the file that was already there.
    """

    gate = "FRAME"


def _render_status(result):
    """The render operator's status set as a sorted list of strings, `[]` if unreadable.

    WAVE 18, F-25a5ecbf. The EXECUTABLE BODY is copied verbatim from
    `tools/render_start_frame.py::_render_status` — all nine tool-side copies are one AST
    body (`distinct bodies: 1`, re-derived on this worktree). The helper is COPIED and not
    lifted: `tests/test_instruments_amend_w14.py::
    test_the_render_status_helper_is_byte_identical_in_every_copy` pins nine copies across
    `tools/` and `tools/superseded/`, and moving the implementation here is a filed Stage B
    item, not this wave's.

    The docstring differs from the tool-side one deliberately, because the tool-side one
    gives the wrong reason for THIS copy: it says the helper is spelled per tool "because
    these modules share no parent inside `tools/` -- `armature_core` is where one
    implementation belongs and it is outside this domain's globs". `armature_core` is
    inside this domain's globs, and this is that module.
    `tests/test_amend_w18_core_solvers.py::
    test_the_render_status_helper_here_matches_the_body_the_instruments_spelled` compares
    the executable bodies, so the copy cannot drift while the reason stays honest.

    An unreadable return is `[]`, which FAILS the `'FINISHED' in ...` clause rather than
    passing it — the direction the invariant does not bound.
    """
    try:
        return sorted(str(s) for s in result)
    except TypeError:
        return []


def _channel_snapshot(path):
    """What is at `path` before the render runs, so a file this call did not write shows.

    The shape of `rig_character.export_target_snapshot`, per channel. `mtime_ns` rather
    than `mtime`: the float seconds a `stat` reports are rounded, and two writes inside one
    tick would compare equal.
    """
    if not os.path.isfile(path):
        return {"path": path, "existed": False, "bytes": None, "mtime_ns": None}
    st = os.stat(path)
    return {"path": path, "existed": True, "bytes": st.st_size,
            "mtime_ns": st.st_mtime_ns}


def render_frame(scene, outputs, frame_index, exr_dir):
    """Render one camera position and return the EXR path per channel tag, or raise.

    Gate FRAME · ANDON. See `RenderedFrame` for what each clause stands on. The return
    contract is unchanged — `{tag: path}` for every tag in `outputs` — and every path it
    now names has been shown to exist, to be non-empty, and to differ from whatever stood
    at that path before this call ran.
    """
    if not outputs:
        raise RenderedFrame(
            f"frame {frame_index}: render_frame called with empty outputs",
            {"gate": "FRAME", "andon": "RenderedFrame",
             "clause": "no_render_outputs",
             "frame_index": repr(frame_index) if isinstance(frame_index, bool) else int(frame_index),
             "exr_dir": exr_dir})
    stem = f"{frame_index:05d}_"
    paths = {tag: os.path.join(exr_dir, tag, f"{stem}{tag}.exr") for tag in outputs}
    before = {tag: _channel_snapshot(p) for tag, p in paths.items()}
    for node in outputs.values():
        node.file_name = stem

    render_result = bpy.ops.render.render(write_still=False)
    status = _render_status(render_result)

    ev = {"gate": "FRAME", "andon": "RenderedFrame", "frame_index": int(frame_index),
          "stem": stem, "exr_dir": exr_dir, "status": status,
          "tags": sorted(paths), "paths": dict(sorted(paths.items())),
          "before": {t: dict(s) for t, s in sorted(before.items())}}

    if "FINISHED" not in status:
        ev["clause"] = "operator_status"
        raise RenderedFrame(
            f"frame {frame_index}: the render operator did not report FINISHED; it "
            f"returned {status!r}. `bpy.ops.render.render` returns an operator status set "
            f"and can return CANCELLED without raising, and the EXRs at this stem are then "
            f"the PREVIOUS run's frames — which `os.path.isfile`, `getsize`, a re-read of "
            f"the pixels and a shape check all pass on", ev)

    for tag in sorted(paths):
        p = paths[tag]
        ev["tag"] = tag
        ev["path"] = p
        if not os.path.isfile(p):
            ev["clause"] = "channel_never_reached_disk"
            raise RenderedFrame(
                f"frame {frame_index}: the {tag!r} channel never reached disk at {p}. The "
                f"render reported FINISHED and the compositor wrote nothing, so returning "
                f"this path would hand the consumer an absent file to load — an untyped "
                f"error at exit 1 where a refusal belongs", ev)
        n = os.path.getsize(p)
        ev["bytes"] = n
        if n == 0:
            ev["clause"] = "channel_is_zero_bytes"
            raise RenderedFrame(
                f"frame {frame_index}: the {tag!r} channel at {p} is zero bytes. A file "
                f"that exists and holds nothing is what an interrupted write leaves "
                f"behind, and every consumer downstream reads the path rather than the "
                f"size", ev)
        after_mtime_ns = os.stat(p).st_mtime_ns
        ev["after"] = {"bytes": n, "mtime_ns": after_mtime_ns}
        snap = before[tag]
        if (snap["existed"] and snap["bytes"] == n
                and snap["mtime_ns"] == after_mtime_ns):
            ev["clause"] = "stale_channel"
            raise RenderedFrame(
                f"frame {frame_index}: the {tag!r} channel at {p} is byte-for-byte the "
                f"file that was already there before this render ran (same size, same "
                f"mtime to the nanosecond). The stem is the frame index and `exr_dir` is "
                f"stable across runs, so this is the PREVIOUS run's frame; a manifest "
                f"naming its hash would record this run's geometry signature and camera "
                f"matrix beside another run's pixels, and the control sequence built from "
                f"it would steer a paid generation", ev)

    for key in ("tag", "path", "bytes", "after"):
        ev.pop(key, None)
    return paths


def read_exr(path):
    """Load an EXR written by the compositor as a top-down (H, W, C) float32 array."""
    img = bpy.data.images.load(path)
    try:
        w, h = img.size
        ch = img.channels
        buf = np.empty(w * h * ch, dtype=np.float32)
        img.pixels.foreach_get(buf)
        arr = buf.reshape(h, w, ch)[::-1]  # bottom-up -> top-down
        return np.ascontiguousarray(arr)
    finally:
        bpy.data.images.remove(img)


def blender_provenance():
    """Return version, build hash/date, and numpy version metadata for run manifests."""
    return {
        "version": bpy.app.version_string,
        "version_tuple": list(bpy.app.version),
        "build_hash": bpy.app.build_hash.decode() if isinstance(bpy.app.build_hash, bytes) else str(bpy.app.build_hash),
        "build_date": bpy.app.build_date.decode() if isinstance(bpy.app.build_date, bytes) else str(bpy.app.build_date),
        "numpy": np.__version__,
    }
