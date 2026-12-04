"""Resample a motion record to a different sample count over the identical duration.

No bpy, no numpy, no cv2 — arithmetic only, so its tests run in milliseconds and every
claim in them is checkable against mathematics rather than against a render. Same split as
`lift_solve`, whose representation this module reads and writes unchanged.

--------------------------------------------------------------------------------
Why interpolation is not a matter of taste here

The motion record stores each bone's LOCAL rotation as a 3x3 matrix (measured at use,
2026-08-12: `lifted_ema.motion.json`, 65 frames x 22 bones, every matrix orthonormal to
2.6e-15, because `lift_clip.ema_rotations` SVD-orthonormalises after each smoothing step).
Rotations do not live in a vector space, and the two obvious wrong moves both produce
something that plays:

* **Element-wise averaging of two rotation matrices is not a rotation.** The result has
  determinant below one and non-orthogonal columns; applied through `fk_sites` it scales
  and shears the body a little on every in-between frame. Nothing raises — the limbs simply
  shrink and skew at the frames nobody authored.
* **Averaging Euler triples interpolates the parameterisation, not the orientation.** Two
  triples that name the same orientation differ, and the path between them swings through
  poses neither endpoint asked for.

So each bone's rotation is carried to a **unit quaternion**, interpolated along the
**shortest great-circle arc** (slerp), and carried back. Root translation is a position in
a vector space, and linear interpolation is the same statement there.

**The double cover is the trap that makes this more than a formula.** A rotation has two
quaternion representations, `q` and `-q`, naming the identical orientation. Interpolating
between `q0` and a `q1` that happens to be the far representative takes the long way round
the sphere — nearly 360 degrees of spin where the correct answer was a few degrees. Nothing
errors, the count is right, the endpoints are right, and the character throws a limb around
between two nearly identical poses. `slerp` therefore negates `q1` whenever the dot product
is negative, and `test_resample.py` builds that case explicitly.

--------------------------------------------------------------------------------
What "the identical duration" means, exactly

The mapping is index-space: destination sample `j` reads source position
`u = j * (n_src - 1) / (n_dst - 1)`. Both endpoints therefore land ON source samples, and
the sample interval scales by `(n_src - 1) / (n_dst - 1)`. A record sampled at `fps_src`
resamples to `fps_dst = fps_src * (n_dst - 1) / (n_src - 1)` if the wall-clock span between
the first and last sample is to be unchanged — 65 -> 81 at 16 fps gives exactly 20.0 fps.

Endpoint samples are returned **verbatim**, not round-tripped through a quaternion. The
algebra says the round trip is an identity; float64 says it is an identity to about 1e-16,
and "the endpoints are the source's own endpoints" is a contract about the record rather
than about the algebra. `resample_frames` short-circuits at `t == 0.0` for that reason and
`endpoints_match` gates it.
"""

import math

from .errors import ArmatureError, GateFailure
from .parts import require_finite, tightened

TOOL_VERSION = "E10.1"

#: How far from orthonormal a stored matrix may be before it is not a rotation. Measured
#: float64 noise on this repo's own records is ~3e-15; a real defect (an element-wise
#: average of two rotations, a scaled matrix, a transposed convention) is orders of
#: magnitude larger. Sitting the bound between them means the gate cannot fire on correct
#: work and cannot stay silent on the failure it exists for.
ORTHONORMAL_TOL = 1e-6

#: Below this angular separation the slerp denominator `sin(theta)` is small enough that
#: the quotient loses precision, and a normalised linear blend is both stable and — at that
#: separation — indistinguishable from the arc.
SLERP_LINEAR_EPS = 1e-9


class ResampleError(ArmatureError):
    """The record cannot be resampled as asked."""


class ResampleGate(GateFailure):
    """A resampling invariant did not hold. Never a tuning target."""

    gate = "RESAMPLE"


# ------------------------------------------------------------------ rotation algebra

def is_rotation(m, tol=ORTHONORMAL_TOL):
    """Is this 3x3 a rotation — orthonormal, right-handed? Returns (bool, worst, det)."""
    worst = 0.0
    for i in range(3):
        for j in range(3):
            dot = sum(m[k][i] * m[k][j] for k in range(3))
            worst = max(worst, abs(dot - (1.0 if i == j else 0.0)))
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
           - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    return (worst <= tol and abs(det - 1.0) <= tol), worst, det


def require_rotation(m, where, tol=None):
    """· ANDON — the input really is a rotation, checked before it is believed.

    Put on the direction the invariant does not bound: nothing upstream of this module
    guarantees that what a motion record calls a rotation is one. A matrix that is merely
    NEAR a rotation converts to a quaternion that is silently wrong, interpolates to
    something plausible, and lands a body slightly sheared on every frame — while every
    count, every frame index and every downstream legality check passes.

    It raises rather than repairing. Orthonormalising here would erase the evidence that
    the record arrived broken, and the repair would be indistinguishable in the output from
    a record that was fine.

    **The bound is this module's; a caller may only TIGHTEN it** (F-1c6683f0, wave 10).
    `tol` was a plain keyword defaulting to `ORTHONORMAL_TOL` with no guard, so one keyword
    could void the claim `ORTHONORMAL_TOL`'s own comment makes: the value sits deliberately
    between measured float64 noise (~3e-15) and a real defect ("orders of magnitude
    larger"), which is what makes the gate unable to fire on correct work and unable to
    stay silent on the failure it exists for. A caller-supplied bound is a bound the caller
    can raise, and this gate decides whether a motion record's matrices may be believed. It
    now defaults to None, meaning the module's, and a value ABOVE it — or a non-finite or
    non-positive one — raises. Verified by grep at the time of the change: no call site
    anywhere in `tools/` or `tests/` passed `tol`, so the freedom bought nothing.

    This is the third instance of the same shape; the first two were closed on
    `parts.gate_rigid_arrival` / `gate_parts_determinism` and `assembly.gate_slot_ceiling`,
    and `parts.tightened` is that implementation, imported rather than re-written.
    `is_rotation` keeps its plain `tol` keyword: it RETURNS rather than gating, so it is a
    diagnostic knob and not an andon a caller can widen.
    """
    ev = {"gate": "RESAMPLE", "andon": "ResampleGate", "where": where,
          "module_tolerance": ORTHONORMAL_TOL, "tolerance_requested": tol}
    tol = tightened("tol", tol, ORTHONORMAL_TOL, ResampleGate, ev)
    ok, worst, det = is_rotation(m, tol)
    if not ok:
        raise ResampleGate(
            f"{where}: this 3x3 is not a rotation — worst |M^T M - I| entry {worst:.3e}, "
            f"det {det:.12f}, against a tolerance of {tol:.1e}. Interpolating it would "
            f"produce a plausible pose that shears the body, and nothing downstream checks "
            f"for that",
            {"clause": "not_a_rotation",
             "gate": "RESAMPLE", "andon": "ResampleGate", "where": where,
             "orthonormality_error": worst, "determinant": det, "tolerance": tol})
    return {"orthonormality_error": worst, "determinant": det}


def mat_to_quat(m):
    """A rotation matrix to a unit quaternion `(w, x, y, z)`, Shepperd's branch.

    The branch is not decoration. The naive trace formula divides by `sqrt(trace + 1)`,
    which goes to zero at a 180-degree rotation and has already lost most of its precision
    well before that; choosing the branch on the largest diagonal term keeps the divisor
    away from zero for every rotation. Convention: `mat_vec` applies `M` to a column
    vector, which is what `lift_solve.axis_angle` produces, so this reads the same matrices
    the solver wrote.
    """
    m00, m01, m02 = m[0]
    m10, m11, m12 = m[1]
    m20, m21, m22 = m[2]
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        q = (0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        q = ((m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s)
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        q = ((m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s)
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        q = ((m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s)
    return quat_normalise(q)


def quat_normalise(q):
    vals = None
    if hasattr(q, "__len__") and not isinstance(q, (str, bytes, dict)) and len(q) == 4:
        try:
            raw = (q[0], q[1], q[2], q[3])
            if not any(isinstance(c, bool) or type(c).__name__ == "bool_" for c in raw):
                fvals = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
                if all(math.isfinite(c) for c in fvals):
                    vals = fvals
        except (TypeError, ValueError, OverflowError):
            vals = None
    if vals is None:
        raise ResampleError(
            f"quaternion {q!r} contains non-finite or unreadable components",
            {"gate": None, "andon": "ResampleError",
             "clause": "quaternion_not_finite", "quaternion": repr(q)})
    n = math.sqrt(sum(c * c for c in vals))
    if not math.isfinite(n) or n < 1e-12:
        raise ResampleError("a zero quaternion names no orientation and cannot be "
                            "normalised",
            {"gate": None, "andon": "ResampleError",
             "clause": "zero_quaternion"})
    return tuple(c / n for c in vals)


def quat_to_mat(q):
    """A unit quaternion back to a 3x3 rotation, the same convention as `mat_to_quat`."""
    w, x, y, z = quat_normalise(q)
    return ((1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)),
            (2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)),
            (2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)))


def quat_dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def slerp(q0, q1, t):
    """Shortest-arc spherical linear interpolation between two unit quaternions.

    Two clauses, each with a silent failure behind it:

    * **the double cover** — `q` and `-q` are the same orientation, so the sign of `q1` is
      chosen to make the arc the short one. Without it the in-betweens take the long way
      round and the limb spins.
    * **the near-parallel case** — `sin(theta)` in the denominator goes to zero as the two
      orientations coincide, so below `SLERP_LINEAR_EPS` a normalised linear blend is used.
      At that separation the two agree far beyond float64's ability to tell them apart.
    """
    t = require_finite(
        "t", repr(t) if isinstance(t, bool) else t, ResampleError,
        {"gate": None, "andon": "ResampleError", "clause": "slerp_t_not_finite"},
        positive=False,
    )
    q0 = quat_normalise(q0)
    q1 = quat_normalise(q1)
    d = quat_dot(q0, q1)
    if d < 0.0:
        q1 = tuple(-c for c in q1)
        d = -d
    d = max(-1.0, min(1.0, d))
    if 1.0 - d < SLERP_LINEAR_EPS:
        return quat_normalise(tuple(a + t * (b - a) for a, b in zip(q0, q1)))
    theta = math.acos(d)
    s = math.sin(theta)
    a = math.sin((1.0 - t) * theta) / s
    b = math.sin(t * theta) / s
    return quat_normalise(tuple(a * x + b * y for x, y in zip(q0, q1)))


def slerp_matrix(m0, m1, t):
    """The rotation `t` of the way from `m0` to `m1`, along the shortest arc."""
    return quat_to_mat(slerp(mat_to_quat(m0), mat_to_quat(m1), t))


def geodesic_deg(a, b):
    """Angle of the rotation carrying `a` onto `b`, in degrees. The comparison unit.

    Compared as matrices, never as Euler triples: two triples that differ can name the same
    orientation, and a report that subtracted them would print an error that is not one.
    """
    r = tuple(tuple(sum(a[k][i] * b[k][j] for k in range(3)) for j in range(3))
              for i in range(3))
    tr = r[0][0] + r[1][1] + r[2][2]
    if not math.isfinite(tr):
        raise ResampleError(
            f"geodesic_deg received non-finite rotation trace {tr!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "geodesic_trace_not_finite", "trace": repr(tr)})
    return math.degrees(math.acos(max(-1.0, min(1.0, (tr - 1.0) / 2.0))))


# ------------------------------------------------------------------- the index map

def _require_sample_counts(n_src, n_dst):
    if isinstance(n_src, bool) or type(n_src).__name__ == "bool_" or not isinstance(n_src, int):
        raise ResampleError(
            f"source sample count must be an integer >= 2, got {n_src!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "source_sample_count_not_an_integer", "n_src": repr(n_src)})
    if n_src < 2:
        raise ResampleError(f"a {n_src}-sample record carries no interval to resample over",
            {"gate": None, "andon": "ResampleError",
             "clause": "too_few_source_samples"})
    if isinstance(n_dst, bool) or type(n_dst).__name__ == "bool_" or not isinstance(n_dst, int):
        raise ResampleError(
            f"destination sample count must be an integer >= 2, got {n_dst!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "destination_sample_count_not_an_integer", "n_dst": repr(n_dst)})
    if n_dst < 2:
        raise ResampleError(f"resampling to {n_dst} samples would discard the performance",
            {"gate": None, "andon": "ResampleError",
             "clause": "too_few_destination_samples"})


def sample_map(n_src, n_dst):
    """`[(i, t)]` per destination sample: read source `i` and `i + 1`, blend by `t`.

    Both endpoints are made exact by construction rather than by hoping the division lands
    on an integer, and every position is strictly increasing, which `monotonic` gates.
    """
    _require_sample_counts(n_src, n_dst)
    out = []
    span = n_src - 1
    for j in range(n_dst):
        if j == 0:
            out.append((0, 0.0))
            continue
        if j == n_dst - 1:
            out.append((span, 0.0))
            continue
        u = j * span / (n_dst - 1)
        i = int(math.floor(u))
        t = u - i
        # WAVE 22, F-60909e5b — A RAISE, NOT A CLAMP. This branch cannot fire: it is
        # reached only for `0 < j < n_dst - 1`, where `u = j * span / (n_dst - 1) < span`,
        # so `floor(u) <= span - 1` always. SWEPT every `(n_src, n_dst)` pair over
        # 2..59 x 2..59 on `e8263a3`: zero interior samples reach it. It was a silent clamp
        # — dead defensive code in a module whose comments otherwise distinguish gates from
        # diagnostics carefully, and a clamp is the one shape that would hide the very
        # arithmetic change it was written to survive. Converted rather than deleted,
        # because the argument above is algebra and not a measurement of every future
        # edit: if the arithmetic on the two lines above ever changes, the violation is
        # loud.
        if i >= span:
            raise ResampleError(
                f"sample_map({n_src}, {n_dst}) put destination sample {j} at source "
                f"position {u!r}, index {i} against a span of {span}. The interior of the "
                f"map is bounded by construction — `u = j * span / (n_dst - 1) < span` for "
                f"every `0 < j < n_dst - 1`, so `floor(u) <= span - 1` — and the endpoints "
                f"are appended verbatim above. Reaching here means the arithmetic two "
                f"lines up has changed; clamping it silently would resample the timeline "
                f"onto a shorter one and every gate downstream would rule on the result",
                {"gate": None, "andon": "ResampleError",
                 "clause": "interior_sample_past_the_span", "n_src": n_src,
                 "n_dst": n_dst, "j": j, "u": u, "i": i, "span": span})
        out.append((i, t))
    return out


def positions(n_src, n_dst):
    """The source position each destination sample reads. A diagnostic and a fixture."""
    return [i + t for i, t in sample_map(n_src, n_dst)]


def monotonic(n_src, n_dst):
    """· ANDON — the resampled timeline runs forwards and spans the source exactly.

    A mapping that stalled or reversed would emit a sequence that plays, counts correctly,
    and holds or stutters at the stall. The gate is on time itself because nothing else in
    the chain looks at it.
    """
    _require_sample_counts(n_src, n_dst)
    u = positions(n_src, n_dst)
    bad = [(k, u[k], u[k + 1]) for k in range(len(u) - 1) if not (u[k + 1] > u[k])]
    ev = {"gate": "RESAMPLE", "andon": "ResampleGate", "n_src": n_src, "n_dst": n_dst,
          "first": u[0], "last": u[-1], "non_increasing": bad}
    if bad:
        # F-f7449bc9, wave 28 — the two raises shared one `ev` with no `clause`, so the
        # live andon and the labelled cross-function tripwire below wrote the same receipt
        # shape. `endpoints_match` in this file already names all four of its clauses.
        ev["clause"] = "timeline_not_strictly_increasing"
        raise ResampleGate(
            f"the resampled timeline is not strictly increasing at {len(bad)} position(s), "
            f"first at destination sample {bad[0][0]}: {bad[0][1]} -> {bad[0][2]}", ev)
    # WAVE 22, F-63a37caf — LABELLED, and labelled as what it is. This clause cannot fire
    # against today's `sample_map`, which hard-codes both endpoints (`out.append((0, 0.0))`
    # at `j == 0` and `out.append((span, 0.0))` at `j == n_dst - 1`) while `positions` is
    # just `i + t` over that map. SWEPT every `(n_src, n_dst)` pair over 2..80 x 2..80 on
    # `e8263a3`: 6241 pairs, 0 violations. The clause ABOVE it — strict increase — is live.
    #
    # It is kept rather than deleted because it is a CROSS-FUNCTION REGRESSION GUARD: it
    # protects `monotonic` against a future change in `sample_map`'s endpoint construction,
    # which is a legitimate reason to keep a check that cannot fire today — but only if it
    # is labelled as one, which is the treatment `binding.rigid_segment_weights` already
    # gives its three `invariant_by_construction` diagnostics. The distinction that matters:
    # the increase clause is an ANDON on this function's own input, this one is a TRIPWIRE
    # on a sibling function's contract.
    if u[0] != 0.0 or u[-1] != float(n_src - 1):
        ev["invariant_by_construction"] = "sample_map hard-codes both endpoints"
        ev["clause"] = "timeline_does_not_span_the_source"
        raise ResampleGate(
            f"the resampled timeline spans {u[0]}..{u[-1]} where the source spans "
            f"0..{n_src - 1}; the performance would be cropped or extrapolated", ev)
    ev["verdict"] = f"{n_dst} strictly increasing positions spanning 0..{n_src - 1}"
    return ev


def fps_for(fps_src, n_src, n_dst):
    """The playback rate that leaves the first-to-last wall-clock span unchanged.

    `fps_src` must be a finite non-bool number (`fps_src * (n_dst - 1) / (n_src - 1)`),
    and both `n_src` and `n_dst` must be non-bool integers `>= 2`.
    """
    fps_src = require_finite(
        "fps_src", repr(fps_src) if isinstance(fps_src, bool) else fps_src,
        ResampleError,
        {"gate": None, "andon": "ResampleError", "clause": "fps_src_not_finite"},
        positive=False,
    )
    if isinstance(n_src, bool) or type(n_src).__name__ == "bool_" or not isinstance(n_src, int) or n_src < 2:
        raise ResampleError(
            f"fps_for needs at least 2 source samples, got n_src={n_src!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "fps_for_too_few_source_samples", "n_src": repr(n_src)})
    if isinstance(n_dst, bool) or type(n_dst).__name__ == "bool_" or not isinstance(n_dst, int) or n_dst < 2:
        raise ResampleError(
            f"fps_for needs at least 2 destination samples, got n_dst={n_dst!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "fps_for_destination_samples_invalid", "n_dst": repr(n_dst)})
    return fps_src * (n_dst - 1) / (n_src - 1)


# ------------------------------------------------------------------- the resampling

def lerp_vec(a, b, t):
    return tuple(x + t * (y - x) for x, y in zip(a, b))


def _require_root_vec(fr, k):
    root = fr.get("root")
    vals = None
    if isinstance(root, (list, tuple)) and len(root) == 3:
        try:
            if not any(isinstance(v, bool) or type(v).__name__ == "bool_" for v in root):
                fvals = [float(v) for v in root]
                if all(math.isfinite(v) for v in fvals):
                    vals = fvals
        except (TypeError, ValueError, OverflowError):
            vals = None
    if vals is None:
        raise ResampleError(f"frame {k}: root is {root!r}, not a finite 3-vector",
            {"gate": None, "andon": "ResampleError",
             "clause": "root_is_not_a_3_vector", "frame": k})
    return vals


def _require_frame_dicts(frames, where):
    if isinstance(frames, (str, bytes, dict)) or not hasattr(frames, "__len__"):
        raise ResampleError(
            f"{where}: frames must be a sequence of frame dicts, got {type(frames).__name__}",
            {"gate": None, "andon": "ResampleError",
             "clause": "frames_not_a_sequence", "where": where})
    for k, fr in enumerate(frames):
        if not isinstance(fr, dict):
            raise ResampleError(
                f"{where}: frame {k} is {type(fr).__name__}, expected a dict",
                {"gate": None, "andon": "ResampleError",
                 "clause": "frame_not_a_dict", "where": where, "frame": k})
        local = fr.get("local")
        if local is not None and not isinstance(local, dict):
            raise ResampleError(
                f"{where}: frame {k} 'local' is {type(local).__name__}, expected a mapping",
                {"gate": None, "andon": "ResampleError",
                 "clause": "frame_local_not_a_mapping", "where": where, "frame": k})
    return frames


def _as_mat(m, where=None, frame=None, bone=None):
    prefix = f"{where}: " if where is not None else ""
    if isinstance(m, (str, bytes, dict)) or not hasattr(m, "__len__") or len(m) != 3:
        raise ResampleError(
            f"{prefix}expected a 3x3 numeric matrix, got {m!r}",
            {"gate": None, "andon": "ResampleError",
             "clause": "matrix_not_3x3", "matrix": repr(m),
             "where": where, "frame": frame, "bone": bone})
    rows = []
    for row in m:
        if isinstance(row, (str, bytes, dict)) or not hasattr(row, "__len__") or len(row) != 3:
            raise ResampleError(
                f"{prefix}expected a 3x3 numeric matrix row of length 3, got {row!r}",
                {"gate": None, "andon": "ResampleError",
                 "clause": "matrix_row_not_3", "row": repr(row),
                 "where": where, "frame": frame, "bone": bone})
        vals = []
        for v in row:
            if isinstance(v, bool) or type(v).__name__ == "bool_":
                raise ResampleError(
                    f"{prefix}matrix entry cannot be a bool, got {v!r}",
                    {"gate": None, "andon": "ResampleError",
                     "clause": "matrix_entry_bool", "value": repr(v),
                     "where": where, "frame": frame, "bone": bone})
            try:
                fv = float(v)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ResampleError(
                    f"{prefix}matrix entry {v!r} is not numeric",
                    {"gate": None, "andon": "ResampleError",
                     "clause": "matrix_entry_not_numeric", "value": repr(v),
                     "where": where, "frame": frame, "bone": bone}) from exc
            if not math.isfinite(fv):
                raise ResampleError(
                    f"{prefix}matrix entry {v!r} is not finite",
                    {"gate": None, "andon": "ResampleError",
                     "clause": "matrix_entry_not_finite", "value": repr(v),
                     "where": where, "frame": frame, "bone": bone})
            vals.append(fv)
        rows.append(tuple(vals))
    return tuple(rows)


def resample_frames(frames, n_dst):
    """Resample `{frame, local: {bone: 3x3}, root: [x, y, z]}` records to `n_dst` frames.

    Every input rotation is gated as a rotation FIRST — before any of them is believed — so
    a broken record halts before a single in-between exists rather than after the whole
    sequence is built.
    """
    _require_frame_dicts(frames, "resample_frames")
    n_src = len(frames)
    monotonic(n_src, n_dst)

    bones = list(frames[0].get("local") or {})
    if not bones:
        raise ResampleError("frame 0 carries no bone rotations to resample",
            {"gate": None, "andon": "ResampleError",
             "clause": "frame_zero_carries_no_bones"})
    for k, fr in enumerate(frames):
        names = list(fr.get("local") or {})
        if set(names) != set(bones):
            raise ResampleError(
                f"frame {k} disagrees with frame 0 about which bones exist "
                f"({sorted(set(names) ^ set(bones))}); interpolating across a changing bone "
                f"set would hold the missing bone's last pose with nothing reporting it",
                {"gate": None, "andon": "ResampleError",
                 "clause": "bone_set_changes_between_frames"})
        for name in names:
            loc = f"frame {k}, bone {name!r}"
            require_rotation(_as_mat(fr["local"][name], where=loc, frame=k, bone=name), loc)
        _require_root_vec(fr, k)

    out = []
    for j, (i, t) in enumerate(sample_map(n_src, n_dst)):
        src = frames[i]
        if t == 0.0:
            # Verbatim, not round-tripped: "the endpoints are the source's own endpoints"
            # is a contract about the record, not about the algebra.
            local = {
                b: _as_mat(src["local"][b], where=f"frame {i}, bone {b!r}", frame=i, bone=b)
                for b in bones
            }
            root = tuple(float(v) for v in src["root"])
        else:
            nxt = frames[i + 1]
            local = {
                b: slerp_matrix(
                    _as_mat(src["local"][b], where=f"frame {i}, bone {b!r}", frame=i, bone=b),
                    _as_mat(nxt["local"][b], where=f"frame {i + 1}, bone {b!r}",
                            frame=i + 1, bone=b),
                    t,
                )
                for b in bones
            }
            root = lerp_vec([float(v) for v in src["root"]],
                            [float(v) for v in nxt["root"]], t)
        out.append({"frame": j,
                    "local": {b: [list(r) for r in local[b]] for b in bones},
                    "root": list(root)})
    return out


def endpoints_match(src_frames, dst_frames):
    """· ANDON — the resampled record starts and ends on the source's own end poses.

    The failure this guards has no symptom anywhere else: an off-by-one in the index map,
    or a `t` that never quite reaches zero, shifts the whole performance by a fraction of a
    frame. The count is right, the timeline is monotonic, every rotation is a rotation, and
    the clip plays — starting a little into the dance and ending a little before it
    finishes. Compared as stored VALUES, because that is what the contract says.

    **Four clauses now, because the gate had one and three ways to answer without it**
    (F-62774c72, wave 18). Its population is `s["local"]` — the SOURCE's bone set — and it
    indexed `d["local"][b]` unguarded. Measured on the wave-18 base with identity matrices:

    * `endpoints_match([], [])` raised a bare `IndexError: list index out of range` from
      `src_frames[0]` — exit 1, no gate id, no evidence — where `monotonic` and
      `resample_frames` both refuse `n < 2` by name;
    * a ONE-frame source and destination RETURNED the full PASS verdict "first and last
      frames are the source's own, value for value" with `checked: ['first','last']`,
      having compared frame 0 to itself twice. A comparison over nothing reporting
      agreement — the shape `gate_parts_determinism`, `gate_cascade_topology` and
      `gate_no_paid_nodes` all got vacuity guards for;
    * a destination that DROPPED a bone raised a bare `KeyError('b')` — the exact defect
      this gate exists to detect, arriving as a crash rather than as a refusal naming the
      missing bone;
    * a destination that GAINED a bone the source never had RETURNED the full PASS
      verdict, because the extra bone is outside the iterated population.

    `resample_motion.py::main` is the only production caller and it runs this gate on a
    record read from a JSON file, between `monotonic` and `validate_motion_record`. Every
    raise carries a `clause` key, so a halt record can say which of the four fired.
    """
    ev = {"gate": "RESAMPLE", "andon": "ResampleGate",
          "n_src": len(src_frames), "n_dst": len(dst_frames), "checked": []}

    # Vacuity, in the words `monotonic` already writes. Two distinct clauses, because
    # "there is nothing to compare" and "the two ends are one frame" are different
    # defects: the first is an empty record, the second is a record whose endpoints
    # cannot disagree with each other.
    if not src_frames or not dst_frames:
        raise ResampleGate(
            f"the endpoints were gated over {len(src_frames)} source frame(s) and "
            f"{len(dst_frames)} destination frame(s): there is no first frame and no last "
            f"frame to compare, and indexing one is how this refusal used to arrive — as "
            f"an untyped IndexError at exit 1 with no gate id and no evidence",
            dict(ev, clause="no_frames_to_compare"))
    if len(src_frames) < 2 or len(dst_frames) < 2:
        raise ResampleGate(
            f"the endpoints were gated over {len(src_frames)} source frame(s) and "
            f"{len(dst_frames)} destination frame(s): the first and the last are the SAME "
            f"frame, so this gate would compare frame 0 to itself and report that the "
            f"endpoints agree. A comparison over nothing must not report agreement — "
            f"`monotonic` and `resample_frames` both refuse a record this short by name",
            dict(ev, clause="a_single_frame_is_both_endpoints"))

    pairs = ((0, 0, "first"), (len(src_frames) - 1, len(dst_frames) - 1, "last"))
    for si, di, label in pairs:
        s, d = src_frames[si], dst_frames[di]
        src_bones = set(s.get("local") or {})
        dst_bones = set(d.get("local") or {})
        # THE BONE POPULATION, compared as two SETS. The old loop walked the source's
        # names and indexed the destination, so it crashed on the first direction and was
        # blind to the second.
        missing = sorted(src_bones - dst_bones)
        extra = sorted(dst_bones - src_bones)
        if missing:
            raise ResampleGate(
                f"the {label} resampled frame is missing {len(missing)} bone(s) the "
                f"source's {label} frame carries: {missing[:8]}. Interpolating across a "
                f"changing bone set holds the missing bone's last pose with nothing "
                f"reporting it, and this gate used to report the same fact as an untyped "
                f"KeyError",
                dict(ev, label=label, clause="bones_missing_from_destination",
                     bones_missing_from_destination=missing[:8],
                     n_src_bones=len(src_bones), n_dst_bones=len(dst_bones)))
        if extra:
            raise ResampleGate(
                f"the {label} resampled frame carries {len(extra)} bone(s) the source's "
                f"{label} frame never had: {extra[:8]}. A bone outside the source's "
                f"population is outside every comparison this gate makes, so the record "
                f"would ship with a green endpoint verdict and a bone nobody authored",
                dict(ev, label=label, clause="bones_absent_from_source",
                     bones_absent_from_source=extra[:8],
                     n_src_bones=len(src_bones), n_dst_bones=len(dst_bones)))
        rot_bad = [
            b for b in s["local"]
            if _as_mat(s["local"][b], where=f"source frame {si} ({label}), bone {b!r}",
                       frame=si, bone=b)
            != _as_mat(d["local"][b], where=f"destination frame {di} ({label}), bone {b!r}",
                       frame=di, bone=b)
        ]
        root_bad = tuple(float(v) for v in s["root"]) != tuple(float(v) for v in d["root"])
        if rot_bad or root_bad:
            raise ResampleGate(
                f"the {label} resampled frame is not the source's {label} frame: "
                f"{len(rot_bad)} bone rotation(s) differ"
                + (" and the root translation differs" if root_bad else "")
                + ". The performance would be shifted in time with every count still right",
                dict(ev, label=label, clause="endpoint_pose_differs",
                     bones=sorted(rot_bad)[:8], root_differs=root_bad))
        ev["checked"].append(label)
    ev["verdict"] = ("first and last frames are the source's own, value for value, over "
                     f"the same {len(set(src_frames[0].get('local') or {}))} bone(s) at "
                     "both ends")
    return ev


def step_angles(frames, bones=None):
    """Per bone, the geodesic angle between consecutive frames. A DIAGNOSTIC; gates nothing.

    What it is for: a resampled record's steps should be smaller than the source's by the
    interval ratio wherever the path is smooth, and the same size wherever the source
    turned a corner. Reporting the distribution rather than a single number is the point —
    slerp densifies the path between knots and leaves the knots exactly where they were.

    Returns `{}` when `frames` has length 1 (zero consecutive frame intervals to measure);
    raises `ResampleError` (`step_angles_empty_frames`) when `frames` is empty.
    """
    _require_frame_dicts(frames, "step_angles")
    if not frames:
        raise ResampleError(
            "step_angles requires at least 1 frame",
            {"gate": None, "andon": "ResampleError",
             "clause": "step_angles_empty_frames"})
    names = list(bones if bones is not None else (frames[0].get("local") or {}))
    out = {}
    for b in names:
        seq = []
        for k, fr in enumerate(frames):
            local = fr.get("local") or {}
            if b not in local:
                raise ResampleError(
                    f"step_angles: frame {k} is missing bone {b!r}",
                    {"gate": None, "andon": "ResampleError",
                     "clause": "step_angles_missing_bone", "frame": k, "bone": b})
            seq.append(_as_mat(local[b], where=f"frame {k}, bone {b!r}", frame=k, bone=b))
        d = [geodesic_deg(seq[i], seq[i + 1]) for i in range(len(seq) - 1)]
        if not d:
            continue
        s = sorted(d)
        out[b] = {"n": len(d), "median_deg": s[len(s) // 2],
                  "p90_deg": s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))],
                  "max_deg": s[-1], "sum_deg": sum(d)}
    return out


def _frame_step_cost(a, b, bones, frame_a=None, frame_b=None):
    """Max geodesic degrees across `bones` between two adjacent motion frames."""
    worst = 0.0
    for name in bones:
        where_a = f"frame {frame_a}, bone {name!r}" if frame_a is not None else f"bone {name!r}"
        where_b = f"frame {frame_b}, bone {name!r}" if frame_b is not None else f"bone {name!r}"
        worst = max(
            worst,
            geodesic_deg(
                _as_mat(a["local"][name], where=where_a, frame=frame_a, bone=name),
                _as_mat(b["local"][name], where=where_b, frame=frame_b, bone=name),
            ),
        )
    return worst


def decimate_frames(frames, max_step_deg, bones=None):
    """Keyframe reduction under a geodesic budget (F-54ffc7d4).

    Keeps endpoints. Walks the source left-to-right and drops an interior sample when the
    geodesic cost from the last *kept* frame stays within `max_step_deg` (max over `bones`,
    reusing `geodesic_deg` / the same algebra as `step_angles`). Returns contiguous frame
    dicts `{frame, local, root, source_frame}` where `source_frame` records the retained
    input frame index.

    Every input frame's `local` mapping must carry all 22 registered `sitelist.ALL_NAMES`
    bones (even when `bones=` narrows the geodesic budget subset): this function
    revalidates the reduced sequence with `endpoints_match` (`ResampleGate`) and
    `lift_solve.validate_motion_record` (`lift_solve.SolveGate`, `[SOLVE]`), which refuses
    partial bone sets. Densify remains `resample_frames`; this is the reduction half.
    """
    _require_frame_dicts(frames, "decimate_frames")
    n = len(frames)
    if n < 2:
        raise ResampleError(
            f"decimate_frames needs at least 2 frames, got {n}",
            {"gate": None, "andon": "ResampleError",
             "clause": "too_few_frames_to_decimate", "n": n})
    budget = require_finite(
        "max_step_deg",
        repr(max_step_deg) if isinstance(max_step_deg, bool) else max_step_deg,
        ResampleError,
        {"gate": None, "andon": "ResampleError",
         "clause": "decimate_budget_not_positive", "max_step_deg": max_step_deg},
        positive=True,
    )
    bone_names = list(bones or (frames[0].get("local") or {}))
    if not bone_names:
        raise ResampleError(
            "decimate_frames: frame 0 carries no bone rotations",
            {"gate": None, "andon": "ResampleError",
             "clause": "frame_zero_carries_no_bones"})
    for k, fr in enumerate(frames):
        local = fr.get("local") or {}
        missing = [b for b in bone_names if b not in local]
        if missing:
            raise ResampleError(
                f"frame {k} is missing bone(s) {missing} needed to decimate",
                {"gate": None, "andon": "ResampleError",
                 "clause": "bone_set_changes_between_frames", "frame": k,
                 "missing": missing})
        for name in bone_names:
            loc = f"frame {k}, bone {name!r}"
            require_rotation(_as_mat(local[name], where=loc, frame=k, bone=name), loc)
        _require_root_vec(fr, k)

    kept_idx = [0]
    last = 0
    for i in range(1, n - 1):
        cost = _frame_step_cost(frames[last], frames[i], bone_names,
                                frame_a=last, frame_b=i)
        # Also look ahead to the next candidate so a corner past `i` is not absorbed.
        nxt = _frame_step_cost(frames[i], frames[i + 1], bone_names,
                               frame_a=i, frame_b=i + 1)
        if cost > budget or nxt > budget:
            kept_idx.append(i)
            last = i
    kept_idx.append(n - 1)

    out = []
    for j, src_i in enumerate(kept_idx):
        src = frames[src_i]
        local = {
            b: [list(r) for r in _as_mat(
                src["local"][b], where=f"frame {src_i}, bone {b!r}",
                frame=src_i, bone=b)]
            for b in bone_names
        }
        # Preserve any bones beyond the budget set so validate_motion_record still sees
        # the full registered set when the caller passed a subset.
        for b, mat in (src.get("local") or {}).items():
            local.setdefault(
                b,
                [list(r) for r in _as_mat(
                    mat, where=f"frame {src_i}, bone {b!r}",
                    frame=src_i, bone=b)],
            )
        root = _require_root_vec(src, src_i)
        out.append({"frame": j, "local": local, "root": root,
                    "source_frame": int(src.get("frame", src_i))})

    endpoints_match(frames, out)
    from .lift_solve import validate_motion_record
    validate_motion_record(out)
    return out
