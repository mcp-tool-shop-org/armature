"""Find the subject's own sculpted ball-joints and snap the skeleton's pivots onto them.

**The failure this module exists to correct, named plainly: placement by proportion when the
subject carries its own markers.** E07's first skeleton put the elbow at 0.44 along the arm's
measured centreline because a figure standing with straight limbs presents no *bend* to read a
joint from. That reasoning was right about silhouettes and wrong about this subject: he is a
clay artist's mannequin and he is **covered in sculpted ball-joints**. The balls are the ground
truth, and they were sitting in the mesh the whole time. The maintainer caught it by eye at 1:1 —
"This looks like it's not lined up properly" — and the measurement put the elbows **27–30 % of
the upper arm's own length** away from their balls.

**Standing method for this character class:** where the subject carries a sculpted marker, the
marker is the pivot. Proportion heuristics are the fallback for sites that genuinely have no
marker, and those sites are named in the report rather than left to look measured.

**How a ball is found.** The mannequin's joints are separate shells in the mesh. Welding the
glTF seam-splits collapses the file's 21,514 vertex-split shells to the asset's real 67 pieces,
and among those the joints stand out as near-spherical: bbox aspect near 1, and a small residual
around a least-squares sphere fit. The face carries small spherical pieces too, so a candidate
must also be the right *size* for the limb it is claimed for — a fraction of that limb's own
measured cross-section radius, never a length in metres.

Nothing here is a gate. It produces an offset table; the maintainer decides on the sheet.
"""

import math

import numpy as np

from .errors import LandmarkError
from .parts import require_finite

#: A candidate must be this round to be a ball at all (min bbox dimension over max).
BALL_MIN_ASPECT = 0.58
#: …and sit this close to its own least-squares sphere (std of radii over mean radius).
BALL_MAX_RESIDUAL = 0.20
#: …and carry at least this many vertices, so a 6-vertex sliver cannot become a pivot.
BALL_MIN_VERTS = 100

#: A ball may be claimed for a site only if its radius lies in this window, expressed as a
#: multiple of THAT limb's own measured cross-section radius. Keeps the face's 0.006-radius
#: pieces from being claimed as elbows without naming a length in metres anywhere.
BALL_RADIUS_WINDOW = (0.5, 2.5)

#: …and only if it lies within this fraction of that segment's own length from the site's
#: current estimate. Per-structure, so a long thigh searches further than a short forearm.
SNAP_SEARCH_FRACTION = 0.35

#: The twelve limb pivots this subject carries balls for, each with the trace that sizes it
#: and the segment whose length bounds its search. Torso, neck, head, hands, feet and face
#: are absent on purpose: this mannequin sculpts no ball at any of them.
SNAPPABLE = {
    "shoulder_L": ("arm_L", ("shoulder_L", "elbow_L")),
    "elbow_L":    ("arm_L", ("shoulder_L", "elbow_L")),
    "wrist_L":    ("arm_L", ("elbow_L", "wrist_L")),
    "shoulder_R": ("arm_R", ("shoulder_R", "elbow_R")),
    "elbow_R":    ("arm_R", ("shoulder_R", "elbow_R")),
    "wrist_R":    ("arm_R", ("elbow_R", "wrist_R")),
    "hip_L":      ("leg_L", ("hip_L", "knee_L")),
    "knee_L":     ("leg_L", ("hip_L", "knee_L")),
    "ankle_L":    ("leg_L", ("knee_L", "ankle_L")),
    "hip_R":      ("leg_R", ("hip_R", "knee_R")),
    "knee_R":     ("leg_R", ("hip_R", "knee_R")),
    "ankle_R":    ("leg_R", ("knee_R", "ankle_R")),
}


def sphere_fit(points):
    """Least-squares sphere through a vertex cloud: centre, mean radius, relative residual."""
    p = np.asarray(points, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] != 3 or len(p) < 4:
        raise LandmarkError(f"a sphere fit needs at least 4 points in 3D, got {p.shape}",
            {"gate": None, "andon": "LandmarkError",
             "clause": "too_few_points_for_a_sphere_fit"})
    if not np.isfinite(p).all():
        raise LandmarkError(
            "sphere_fit received non-finite vertex coordinates",
            {"gate": None, "andon": "LandmarkError",
             "clause": "sphere_points_not_finite"})
    a = np.hstack([2.0 * p, np.ones((len(p), 1))])
    sol, *_ = np.linalg.lstsq(a, (p ** 2).sum(axis=1), rcond=None)
    centre = sol[:3]
    d = np.linalg.norm(p - centre, axis=1)
    mean = float(d.mean())
    return centre, mean, float(d.std() / mean) if mean > 0 else float("inf")


def describe_shells(verts, labels):
    """One record per connected shell: sphere fit, bbox aspect, vertex count."""
    verts_err = None
    v_arr = None
    try:
        raw_verts = np.asarray(verts)
        if raw_verts.dtype == bool:
            raise TypeError("boolean vertex coordinates")
        v_arr = np.asarray(raw_verts, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        verts_err = str(exc)
    if v_arr is None or v_arr.ndim != 2 or v_arr.shape[1] != 3 or not len(v_arr):
        raise LandmarkError(
            f"describe_shells expected non-empty numeric (N, 3) vertices"
            + (f": {verts_err}" if verts_err else f", got {v_arr.shape}"),
            {"gate": None, "andon": "LandmarkError",
             "clause": "shells_verts_bad_shape",
             "shape": [] if v_arr is None else list(v_arr.shape)})
    verts = v_arr
    if not np.isfinite(verts).all():
        raise LandmarkError(
            "describe_shells received non-finite vertex coordinates",
            {"gate": None, "andon": "LandmarkError",
             "clause": "shells_verts_not_finite"})
    labels = np.asarray(labels)
    if labels.ndim != 1 or len(labels) != len(verts):
        raise LandmarkError(
            f"describe_shells expected 1D labels of length {len(verts)}, got shape {labels.shape}",
            {"gate": None, "andon": "LandmarkError",
             "clause": "shells_labels_mismatch",
             "n_verts": int(len(verts)), "labels_shape": list(labels.shape)})
    out = []
    for shell in np.unique(labels):
        idx = np.flatnonzero(labels == shell)
        if len(idx) < 4:
            continue
        p = verts[idx]
        dims = p.max(axis=0) - p.min(axis=0)
        centre, radius, residual = sphere_fit(p)
        out.append({
            "shell": int(shell), "n": int(len(idx)),
            "centre": [float(v) for v in centre], "radius": radius,
            "relative_residual": residual,
            "aspect": float(dims.min() / dims.max()) if dims.max() > 0 else 0.0,
            "dims": [float(v) for v in dims],
        })
    out.sort(key=lambda r: -r["n"])
    return out


def candidate_balls(shells, min_aspect=BALL_MIN_ASPECT, max_residual=BALL_MAX_RESIDUAL,
                    min_verts=BALL_MIN_VERTS):
    """The shells round enough, tight enough and big enough to be a sculpted joint."""
    return [s for s in shells
            if s["aspect"] >= min_aspect
            and s["relative_residual"] <= max_residual
            and s["n"] >= min_verts]


def _limb_radius(derived, trace_key, z):
    """That limb's own measured cross-section radius nearest a height. Sizes the window."""
    traces = derived.get("traces") if isinstance(derived, dict) else None
    trace = traces.get(trace_key) if isinstance(traces, dict) else None
    if not trace:
        raise LandmarkError(f"no trace {trace_key!r} to size a ball against",
            {"gate": None, "andon": "LandmarkError",
             "clause": "no_trace_to_size_a_ball_against"})
    for pt in trace:
        pz = pt.get("z") if isinstance(pt, dict) else None
        require_finite(
            "trace.z",
            repr(pz) if isinstance(pz, bool) or type(pz).__name__ == "bool_" else pz,
            LandmarkError,
            {"gate": None, "andon": "LandmarkError",
             "clause": "limb_trace_z_not_finite", "trace": trace_key},
            positive=False,
        )
    near = min(trace, key=lambda p: abs(float(p["z"]) - z))
    raw_r = near.get("r_mean") if isinstance(near, dict) else None
    return require_finite(
        "r_mean",
        repr(raw_r) if isinstance(raw_r, bool) or type(raw_r).__name__ == "bool_" else raw_r,
        LandmarkError,
        {"gate": None, "andon": "LandmarkError",
         "clause": "limb_radius_not_positive",
         "trace": trace_key, "r_mean": repr(raw_r)},
        positive=True,
    )


def _landmark_vec3(marks, site):
    raw = marks[site]
    if isinstance(raw, (str, bytes, dict)) or not hasattr(raw, "__len__") or len(raw) != 3:
        raise LandmarkError(
            f"landmark {site!r} is {raw!r}, expected a 3-vector",
            {"gate": None, "andon": "LandmarkError",
             "clause": "landmark_not_a_3vector", "site": site})
    vals = []
    for c in raw:
        vals.append(require_finite(
            f"landmark.{site}",
            repr(c) if isinstance(c, bool) or type(c).__name__ == "bool_" else c,
            LandmarkError,
            {"gate": None, "andon": "LandmarkError",
             "clause": "landmark_not_finite_3vector", "site": site},
            positive=False,
        ))
    return np.asarray(vals, dtype=np.float64)


def snap_sites_to_balls(derived, balls, snappable=SNAPPABLE,
                        radius_window=BALL_RADIUS_WINDOW,
                        search_fraction=SNAP_SEARCH_FRACTION,
                        character_class=None):
    """Move each limb pivot onto its sculpted ball. Returns (new landmarks, offset table).

    Greedy by match distance so the most confident pairing claims its ball first, and every
    ball is claimed at most once — otherwise a single prominent shoulder ball could be handed
    to the shoulder *and* the elbow, and the table would report two confident matches to the
    same piece of geometry.

    A site with no qualifying ball keeps its heuristic position and is reported as
    `matched: false`, so the report can name which pivots are measured and which are not.

    F-3c80ad38: ball snapping is the mannequin_balls adapter. Calling it on another
    character class refuses rather than silently claiming sculpted balls on a mesh that
    has none.
    """
    cls = character_class or derived.get("character_class") or "mannequin_balls"
    if cls != "mannequin_balls":
        raise LandmarkError(
            f"snap_sites_to_balls is the mannequin_balls adapter and was called on "
            f"character_class={cls!r}; refuse silent cross-class use — imported_sites "
            f"and proportion_fallback do not claim sculpted balls",
            {"gate": None, "andon": "LandmarkError",
             "clause": "character_class_mismatch",
             "character_class": cls, "adapter": "mannequin_balls"})
    search_fraction = require_finite(
        "search_fraction",
        repr(search_fraction) if isinstance(search_fraction, bool) or type(search_fraction).__name__ == "bool_" else search_fraction,
        LandmarkError,
        {"gate": None, "andon": "LandmarkError",
         "clause": "search_fraction_not_positive"},
        positive=True,
    )
    if (isinstance(radius_window, (str, bytes, dict))
            or not hasattr(radius_window, "__len__") or len(radius_window) != 2):
        raise LandmarkError(
            f"radius_window must be a 2-tuple (lo, hi) of positive finite numbers, got {radius_window!r}",
            {"gate": None, "andon": "LandmarkError",
             "clause": "radius_window_invalid", "radius_window": repr(radius_window)})
    rw_bounds = [
        require_finite(
            f"radius_window[{idx}]",
            repr(val) if isinstance(val, bool) or type(val).__name__ == "bool_" else val,
            LandmarkError,
            {"gate": None, "andon": "LandmarkError",
             "clause": "radius_window_not_positive"},
            positive=True,
        )
        for idx, val in enumerate(radius_window)
    ]
    rw_lo, rw_hi = rw_bounds
    if rw_lo > rw_hi:
        raise LandmarkError(
            f"radius_window lower bound {rw_lo!r} exceeds upper bound {rw_hi!r}",
            {"gate": None, "andon": "LandmarkError",
             "clause": "radius_window_inverted", "lo": rw_lo, "hi": rw_hi})
    marks = dict(derived["landmarks"])
    pool = list(balls)

    proposals = []
    for site, (trace_key, (seg_a, seg_b)) in snappable.items():
        if site not in marks:
            raise LandmarkError(f"snappable site {site!r} is not a derived landmark",
                {"gate": None, "andon": "LandmarkError",
                 "clause": "snappable_site_is_not_a_landmark"})
        missing_ends = [end for end in (seg_a, seg_b) if end not in marks]
        if missing_ends:
            raise LandmarkError(
                f"snappable site {site!r} segment {seg_a}->{seg_b} is missing endpoint(s) "
                f"{missing_ends} in derived landmarks",
                {"gate": None, "andon": "LandmarkError",
                 "clause": "snappable_segment_endpoint_missing",
                 "site": site, "missing": missing_ends})
        here = _landmark_vec3(marks, site)
        pt_a = _landmark_vec3(marks, seg_a)
        pt_b = _landmark_vec3(marks, seg_b)
        seg_len = float(np.linalg.norm(pt_a - pt_b))
        if seg_len <= 0:
            raise LandmarkError(f"segment {seg_a}->{seg_b} has zero length; it cannot bound "
                                f"a search radius for {site!r}",
                {"gate": None, "andon": "LandmarkError",
                 "clause": "segment_has_zero_length"})
        limb_r = _limb_radius(derived, trace_key, float(here[2]))
        lo, hi = rw_lo * limb_r, rw_hi * limb_r
        tol = search_fraction * seg_len
        for ball in pool:
            if not (lo <= ball["radius"] <= hi):
                continue
            d = float(np.linalg.norm(np.asarray(ball["centre"]) - here))
            if d <= tol:
                proposals.append((d, site, ball, seg_len, limb_r, tol))
    proposals.sort(key=lambda t: t[0])

    taken_sites, taken_balls, table = set(), set(), {}
    for d, site, ball, seg_len, limb_r, tol in proposals:
        if site in taken_sites or id(ball) in taken_balls:
            continue
        taken_sites.add(site)
        taken_balls.add(id(ball))
        before = np.asarray(marks[site], dtype=np.float64)
        after = np.asarray(ball["centre"], dtype=np.float64)
        offset = after - before
        table[site] = {
            "matched": True,
            "before": [float(v) for v in before],
            "after": [float(v) for v in after],
            "offset_vector": [float(v) for v in offset],
            "offset": float(np.linalg.norm(offset)),
            "offset_as_fraction_of_segment": float(np.linalg.norm(offset) / seg_len),
            "segment": f"{snappable[site][1][0]}->{snappable[site][1][1]}",
            "segment_length": seg_len,
            "ball_radius": ball["radius"],
            "ball_vertices": ball["n"],
            "ball_aspect": ball["aspect"],
            "ball_relative_residual": ball["relative_residual"],
            "limb_cross_section_radius": limb_r,
            "search_tolerance": tol,
        }
        marks[site] = tuple(float(v) for v in after)

    for site, (trace_key, (seg_a, seg_b)) in snappable.items():
        if site in table:
            continue
        table[site] = {
            "matched": False,
            "before": [float(v) for v in marks[site]],
            "after": [float(v) for v in marks[site]],
            "offset": 0.0,
            "offset_as_fraction_of_segment": 0.0,
            "segment": f"{seg_a}->{seg_b}",
            "reason": ("no shell qualified as this site's ball: none was round enough, the "
                       "right size for this limb, and inside the search radius. The pivot "
                       "keeps its heuristic position and is NOT a measured marker."),
        }
    return marks, table


def verdict(table):
    """Instrument-or-subject, decided from the spread of the offsets rather than asserted.

    **A projection or overlay error moves every marker by the same transform.** If the sheet's
    overlay were the defect, every offset would be near-equal — that is what a wrong transform
    does. Offsets that differ by an order of magnitude between joints cannot come from one bad
    transform, so they are the subject's: the pivots really are in the wrong places.

    **The discriminator needs at least two offsets** (F-41134b38). With exactly one matched
    ball `spread = offs.max() / offs.min()` is 1.0 and
    `residual_after_removing_common_translation_max` is 0.0 BY CONSTRUCTION — measured,
    both, on a single-entry table — so `spread > 3.0` was False and the ruling came
    back unconditionally THE INSTRUMENT. A single offset cannot be near-uniform or not: the
    two hypotheses this function exists to separate are indistinguishable at n=1 and it
    reported one of them with certainty. That is the "grade an arm only on what it can
    move" law — the value is the same when the evidence supports the instrument
    hypothesis and when it supports nothing at all — and it lands on exactly the
    thin-evidence subject (one qualifying shell) where the reader would be sent to check the
    overlay projector rather than to look at the pivots the maintainer caught by eye. Below
    two matched balls the numbers are still reported and the RULING is withheld, the same
    shape as the `not matched` branch.
    """
    matched = {k: v for k, v in table.items() if v["matched"]}
    if not matched:
        return {"n_matched": 0,
                "ruling": "NO BALLS MATCHED — neither hypothesis is testable "
                          "from this table"}
    offs = np.array([v["offset"] for v in matched.values()])
    fracs = np.array([v["offset_as_fraction_of_segment"] for v in matched.values()])
    vectors = np.array([v["offset_vector"] for v in matched.values()])
    off_min = float(offs.min())
    off_max = float(offs.max())
    spread = (
        float(off_max / off_min)
        if off_min > 0.0
        else (None if off_max > 0.0 else 1.0)
    )
    common = vectors.mean(axis=0)
    residual_after_common = np.linalg.norm(vectors - common, axis=1)
    if spread is None:
        ruling_text = (
            "THE SUBJECT — the pivots are genuinely misplaced. A projection or overlay error "
            "applies one transform to every marker and would produce near-equal offsets; "
            f"minimum offset is {off_min:.4f} while maximum is {off_max:.4f} (unbounded ratio), "
            f"and removing the best single translation still leaves up to "
            f"{residual_after_common.max():.4f} of error."
        )
    elif spread > 3.0:
        ruling_text = (
            "THE SUBJECT — the pivots are genuinely misplaced. A projection or overlay error "
            "applies one transform to every marker and would produce near-equal offsets; "
            "these differ by a factor of "
            f"{spread:.1f} between joints, and removing the best single translation still "
            f"leaves up to {residual_after_common.max():.4f} of error."
        )
    else:
        ruling_text = (
            "THE INSTRUMENT — the offsets are near-uniform, which is what one wrong transform "
            "looks like. Check the overlay projector before moving any bone."
        )
    out = {
        "n_matched": len(matched),
        "offset_min": off_min, "offset_max": off_max,
        "offset_spread_ratio": spread,
        "fraction_of_segment_min": float(fracs.min()),
        "fraction_of_segment_max": float(fracs.max()),
        "best_common_translation": [float(v) for v in common],
        "residual_after_removing_common_translation_max":
            float(residual_after_common.max()),
        "ruling": ruling_text,
    }
    if len(matched) < 2:
        # One offset separates nothing: the spread is 1.0 and the residual 0.0 whatever
        # the true cause is, so the ruling below would be the same string on a perfect
        # projector and on a pivot that is genuinely 30% of a bone out of place.
        out["ruling"] = (
            f"ONE BALL MATCHED — the two hypotheses are not separable from a single "
            f"offset. The spread is 1.0 and the residual after removing a common "
            f"translation is 0.0 by construction at n=1, not by measurement. The offset "
            f"itself stands: {offs.max():.4f} "
            f"({fracs.max() * 100:.1f}% of its own segment). Judge it by eye at 1:1.")
    return out
