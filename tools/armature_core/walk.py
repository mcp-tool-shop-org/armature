"""The gait model — a walk, a stop, and an emote, as numbers.

No bpy, no numpy, no file IO. That is deliberate and it is the same split
`blender_scene` / `channels` already uses (DECOMPOSE_BY_SECRETS): the thing that
changes when the performance changes is the gait, and the thing that changes when
Blender changes is the driver. Keeping the gait out here means its tests run in
milliseconds without Blender, and — more to the point — means the **authored ground
truth** is computed from the authored angles rather than read back from the mesh the
measurement is supposed to grade. E03 earned that: only the authored ground truth
caught a performance that arrived at two thirds of its magnitude while every gate
passed.

--------------------------------------------------------------------------------
Conventions, all measured on this character rather than assumed

* Blender/armature space is **Z up**. The character's facing and handedness are
  MEASURED properties of the mesh, carried in E07's rig manifest
  (`facing.facing_y_sign`, `facing.left_x_sign`) and passed in here — never
  hard-coded, because "the arm named _r" was a label on a planar T-pose once
  already (sitelist.PROBE_ARC_SIDE_X_SIGN records that lesson).
* A bone's authored pose is a rotation about **world axes**, applied about the
  bone's own rest head, composed as ``Rx @ Ry @ Rz``. Order matters exactly once —
  the gesture abducts (Y) and then lifts (X), and lifting first would leave the
  abduction rotating the arm about its own length instead of swinging it out.
* Positive rotation about +X carries a downward-pointing limb toward **+Y**. So a
  limb swings *forward* with the sign of `facing_y_sign`. Every sign below is
  derived from that sentence; none is a magic constant.

--------------------------------------------------------------------------------
Why the forward travel is integrated rather than dialled in

A walk whose hips advance at a rate somebody typed in slides: the stance foot skates
because the body speed and the leg swing disagree. Here the hips' forward increment
is derived from the stance leg's own geometry every frame —

    d(hip_y) = -L_leg * d(sin theta_stance)

which is exactly the condition "the planted ankle does not move". `L_leg` is the
character's **own measured hip-to-ankle distance**, not a constant: a global constant
must not govern a local feature. The residual slip (from blending the two legs across
double support) is then a *measurement*, reported by `foot_slip`, not a hope.
"""

import math
import numbers

from .errors import ArmatureError, GateFailure
from .parts import require_finite

#: Bones the gait writes. The five facial markers (`nose`, `eye.*`, `ear.*`) are
#: registered non-deforming and are deliberately NOT keyed — they deform nothing, so a
#: key on them would be a channel that cannot change a rendered pixel.
GAIT_BONES = (
    "hips", "spine", "chest", "neck", "head",
    "shoulder.L", "elbow.L", "wrist.L",
    "shoulder.R", "elbow.R", "wrist.R",
    "hip.L", "knee.L", "ankle.L",
    "hip.R", "knee.R", "ankle.R",
)

#: Parent of each gait bone, mirroring `sitelist.BONES`. Held here as well so the FK
#: ground truth can be computed without importing the site list's Bone objects — and
#: `tests/test_walk.py` checks the two agree, so they cannot drift apart.
PARENT = {
    "hips": None, "spine": "hips", "chest": "spine", "neck": "chest", "head": "neck",
    "shoulder.L": "chest", "elbow.L": "shoulder.L", "wrist.L": "elbow.L",
    "shoulder.R": "chest", "elbow.R": "shoulder.R", "wrist.R": "elbow.R",
    "hip.L": "hips", "knee.L": "hip.L", "ankle.L": "knee.L",
    "hip.R": "hips", "knee.R": "hip.R", "ankle.R": "knee.R",
}

#: Rest head landmark per gait bone (sitelist's `head` column).
HEAD_LANDMARK = {
    "hips": "crotch", "spine": "spine_base", "chest": "chest_base",
    "neck": "neck_base", "head": "head_base",
    "shoulder.L": "shoulder_L", "elbow.L": "elbow_L", "wrist.L": "wrist_L",
    "shoulder.R": "shoulder_R", "elbow.R": "elbow_R", "wrist.R": "wrist_R",
    "hip.L": "hip_L", "knee.L": "knee_L", "ankle.L": "ankle_L",
    "hip.R": "hip_R", "knee.R": "knee_R", "ankle.R": "ankle_R",
}


#: Every site `forward_kinematics` emits, and the (gait bone, rest landmark) it is placed
#: from. `forward_kinematics` BUILDS its per-frame record by iterating this table and
#: `Performer` requires exactly the landmarks it names, so the two cannot drift apart
#: (F-ed7acbf3: `head_top` was read on every frame by `place("head", "head_top")` and was
#: in neither the checked map nor the four hand-written extras, so a table missing it built
#: a Performer, built a full gait, and died with a bare `KeyError: 'head_top'` after the
#: whole performance had been computed).
FK_SITES = {
    "hips": ("hips", "crotch"),
    "head_top": ("head", "head_top"),
    "ankle_L": ("ankle.L", "ankle_L"),
    "ankle_R": ("ankle.R", "ankle_R"),
    "toe_L": ("ankle.L", "toe_L"),
    "toe_R": ("ankle.R", "toe_R"),
    "wrist_L": ("wrist.L", "wrist_L"),
    "wrist_R": ("wrist.R", "wrist_R"),
    "hand_end_L": ("wrist.L", "hand_end_L"),
    "hand_end_R": ("wrist.R", "hand_end_R"),
}

#: Derived, never restated: the rest heads every bone needs, plus every landmark
#: `forward_kinematics` reads. Adding a site to FK_SITES adds its landmark here.
REQUIRED_LANDMARKS = frozenset(HEAD_LANDMARK.values()) | {
    landmark for _bone, landmark in FK_SITES.values()}


class WalkError(ArmatureError):
    """The gait could not be built as specified.

    Carries an `evidence` dict like `armature_core.errors.GateFailure` does, so a refusal
    reports the measurement that fired it rather than only a sentence.

    **It used to subclass `ValueError`, and that made both of this module's andons
    invisible** (F-0d621185, corrected 2026-09-04). The ONE halt contract every tool runs —
    `author_walk.py::__main__`, `preview_walk.py::__main__` and nineteen siblings —
    discriminates three outcomes by `isinstance`: `GateFailure` is "HALTED — a gate fired"
    at exit 2, `ArmatureError` is "REFUSED" at exit 2, and anything else is "FAILED — an
    unhandled error" at exit 1. Measured on the wave-10 base by replaying that expression
    over `gate_stance_frac_is_modelled(0.4)`: outcome "FAILED — an unhandled error", gate
    null, error "WalkError", exit code 1 — while the evidence dict it carried said gate
    "GAIT". `author_walk.py`'s own comment at that handler reads "Recording a crash as a
    gate fired is a false record"; this was the inverse, on the tool that authors the
    ground truth every downstream lift is graded against. `test_core_solver_evidence.
    evidence_dicts_missing` filters on family membership and examined 0 of this module's
    12 raises, and `_gate_raises`'s population pin had no `walk` row at all.

    The two named ANDONs are the subclasses below, which are `GateFailure`s as well, so
    they carry a gate id into `str(exc)` and into every receipt. Everything else here is a
    plain refusal and stays on this class. Both keep `WalkError` in their bases so
    `except WalkError` — and every `pytest.raises(walk.WalkError)` in the suite — still
    catches them.

    **A refusal's evidence names `gate` explicitly as `None`.** Now that this class is in
    the family, `tests/test_gates.evidence_dicts_missing` examines every raise here that
    carries a dict, and it asks for `gate` and `andon`. A refusal is not an andon and has
    no gate id, so the honest answer is written down rather than left absent: the receipt
    line reads "REFUSED" with `gate` null and the class name under `andon`, which is a
    different fact from the crash line it used to read (outcome "FAILED", `gate` null
    because nothing knew what had happened).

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


class GaitGate(WalkError, GateFailure):
    """Gate GAIT · ANDON — a stance fraction this gait model does not represent."""

    gate = "GAIT"


class CadenceGate(WalkError, GateFailure):
    """Gate CADENCE · ANDON — a cadence that outruns the frame rate."""

    gate = "CADENCE"


#: Default / canonical walk stance fraction. F-ce5896e5 generalises the integrator so
#: other fractions are modelled too; this constant remains the default `GaitParams` value
#: and the name `walk_50` in `NAMED_GAITS`.
STANCE_FRAC_MODELLED = 0.5

#: Two-leg bipedal contralateral offset, derived as half a cycle (not a free knob).
CONTRALATERAL_OFFSET = 0.5

#: Named gaits (F-ce5896e5). Each maps to a stance_frac; offset/planted set/hip_z are
#: derived from that fraction by `_planted_set` / `_integrate_forward` / `build_gait`.
NAMED_GAITS = {
    "walk_50": 0.5,
    "run_flight": 0.4,
    "walk_double": 0.6,
}


def _finite_float(name, value):
    raw = repr(value) if isinstance(value, bool) else value
    return require_finite(
        name, raw, WalkError,
        {"gate": None, "andon": "WalkError", "clause": "param_not_finite",
         "param": name},
        positive=False)


def _require_phase_counts(n_walk, n_decel, n_gesture, n_hold, where="GaitParams"):
    counts = {}
    for name, raw in (("n_walk", n_walk), ("n_decel", n_decel),
                      ("n_gesture", n_gesture), ("n_hold", n_hold)):
        if (isinstance(raw, bool) or type(raw).__name__ == "bool_"
                or not isinstance(raw, numbers.Integral)):
            raise WalkError(
                f"{name}={raw!r} ({where}) must be a non-bool integer",
                {"gate": None, "andon": "WalkError",
                 "clause": "phase_count_not_an_integer",
                 "where": where, "param": name, "value": repr(raw)})
        counts[name] = int(raw)
    if min(counts.values()) < 1:
        raise WalkError(
            f"every phase must be at least one frame long, and this gait was given "
            f"n_walk={counts['n_walk']} n_decel={counts['n_decel']} "
            f"n_gesture={counts['n_gesture']} n_hold={counts['n_hold']}",
            {"gate": None, "andon": "WalkError", "clause": "phase_shorter_than_a_frame",
             "where": where,
             "n_walk": counts["n_walk"], "n_decel": counts["n_decel"],
             "n_gesture": counts["n_gesture"], "n_hold": counts["n_hold"]})
    return counts


def require_at_least_one_step(steps, where="GaitParams"):
    """Refuse a step count a walk cannot be authored from. One implementation, two callers.

    `GaitParams.__init__` refused `steps < 1` inline and `build_gait` re-validated only
    `stance_frac` — whose own re-call carries the comment "so mutating the attribute
    after construction does not get past it" (F-bed000c4, wave 14). The identical
    post-construction mutation on `steps` walked straight through: measured 2026-09-04,
    `p.steps = -12` on a constructed `GaitParams` makes `_phase_schedule` solve a
    NEGATIVE omega, and `build_gait` authored the ground truth from it. So the refusal
    lives in a function both callers use, the way `gate_stance_frac_is_modelled` already
    does for its own attribute, and `where` says which door it fired at.
    """
    if (isinstance(steps, bool) or type(steps).__name__ == "bool_"
            or not isinstance(steps, numbers.Integral) or int(steps) < 1):
        raise WalkError(
            f"a walk needs at least one step ({where}); integer {steps!r} was asked for",
            {"gate": None, "andon": "WalkError", "clause": "no_steps",
             "where": where, "steps": repr(steps)})
    return int(steps)


def _planted_set(u, stance_frac, offset=CONTRALATERAL_OFFSET):
    """(stance_L, stance_R) at cycle position `u` in [0, 1)."""
    u = u % 1.0
    return (u < stance_frac), (((u + offset) % 1.0) < stance_frac)


def gait_phase_fractions(stance_frac, offset=CONTRALATERAL_OFFSET):
    """flight / single / double fractions of one cycle for a bipedal gait."""
    sf = float(stance_frac)
    flight = double = single = 0.0
    n = 10000
    for i in range(n):
        L, R = _planted_set(i / n, sf, offset)
        n_p = int(L) + int(R)
        if n_p == 0:
            flight += 1
        elif n_p == 2:
            double += 1
        else:
            single += 1
    return {
        "stance_frac": sf,
        "contralateral_offset": float(offset),
        "flight_fraction_of_cycle": flight / n,
        "double_support_fraction_of_cycle": double / n,
        "single_support_fraction_of_cycle": single / n,
    }


def gate_stance_frac_is_modelled(stance_frac, where="GaitParams"):
    """ANDON — refuse a stance fraction outside the open unit interval.

    F-ce5896e5: the integrator now derives planted set, exchange, flight coast, double-
    support blend and hip_z from `stance_frac`, so every value in (0, 1) is modelled.
    Values outside that interval still cannot describe a leg cycle. Raises `GaitGate`.
    """
    sf = None
    if not (isinstance(stance_frac, bool) or type(stance_frac).__name__ == "bool_"):
        try:
            sf = float(stance_frac)
        except (TypeError, ValueError, OverflowError):
            sf = None
    if sf is None or not math.isfinite(sf) or not (0.0 < sf < 1.0):
        sf_disp = repr(stance_frac) if sf is None else str(sf)
        sf_ev = repr(stance_frac) if (sf is None or not math.isfinite(sf)) else sf
        raise GaitGate(
            f"stance_frac={sf_disp} ({where}); a leg cycle needs stance_frac in (0, 1)",
            {"clause": "stance_frac_outside_0_1",
             "gate": "GAIT", "andon": "GaitGate", "stance_frac": sf_ev,
             "where": where})
    phases = gait_phase_fractions(sf)
    named = [n for n, v in NAMED_GAITS.items() if v == sf]
    return {"gate": "GAIT", "andon": "GaitGate", "stance_frac": sf, "where": where,
            "named_gait": named[0] if named else None,
            "phases": phases,
            "verdict": (f"stance_frac {sf} is modelled"
                        + (f" (named {named[0]})" if named else ""))}


#: The largest fraction of a gait cycle one frame interval may advance. Half a cycle is
#: the Nyquist bound for the stance state: past it, more than one stance exchange can fall
#: between two samples and no downstream reader can reconstruct which foot was on the
#: floor when. Not a tuning knob — a sampling limit.
MAX_CYCLES_PER_FRAME = 0.5


def gate_cadence_is_representable(phase, stance_frac=STANCE_FRAC_MODELLED,
                                  where="build_gait"):
    """ANDON - refuse a cadence that outruns the frame rate, over EVERY frame interval.

    Raises `CadenceGate` — a `GateFailure` AND a `WalkError` (F-0d621185); no flag, no
    environment escape, no `assert`.

    **Why it is not inside the exchange branch** (F-84f8fd3b). The refusal used to live in
    `_integrate_forward`'s `else`, which runs only when two sampled frames DISAGREE about
    which foot is planted - so it was reached only when an exchange happened to be
    observed. The failure it names does not require one: the phase can advance a whole
    number of cycles plus a fraction and land back in the same stance state. Measured
    2026-09-04 on a 21-landmark performer, `GaitParams(n_walk=2, n_decel=2, steps=30)`
    gives 3 of 20 frame intervals advancing more than half a cycle (max 6.100
    cycles/frame) with ZERO exchanges detected, and `build_gait` returned normally with
    `derived.total_forward_travel` 0.11539 against its own `step_distance_derived`
    0.23078 x 30 steps = 6.92340 - 1.67% of the travel its own record describes.
    `GaitParams(n_walk=4, steps=12)` DID fire the old refusal (4 exchanges detected), so
    whether the andon fired was a coincidence of sampling rather than a property of the
    input.

    The exchange count rides the evidence as a diagnostic, never as a condition.

    **The comparison is on the MAGNITUDE, and every interval is a number first**
    (F-bed000c4, wave 14). The clause was `du[i-1] > MAX_CYCLES_PER_FRAME` on a SIGNED
    per-interval advance and the evidence reported `max(du)`, so both escapes were
    reachable and the receipt printed the number that hid each of them.

    * REVERSE. Measured 2026-09-04: `GaitParams(n_walk=4, n_decel=2, n_gesture=1,
      n_hold=1, steps=5)` with `steps` mutated to -12 solves omega = -8.0285, giving five
      consecutive intervals each advancing -1.278 cycles per frame — 2.56x the limit —
      and this function RETURNED with `max_cycles_per_frame: 0.0` and the verdict "7
      frame interval(s), the largest advancing 0.000 of a cycle against a limit of 0.5".
      `max()` over the signed list had picked the 0.0 hold interval. The same magnitude
      forwards refuses, so which way the gait ran decided whether the andon existed —
      and the refusal message already says the invariant "is about the sampling rate",
      which is symmetric in sign. `abs()` is the whole correction; the signed extreme
      rides the evidence beside it so a reader can still see the direction.
    * NaN. `nan > 0.5` is False in both directions and `max()` skips it, so a phase
      carrying one NaN RETURNED `max_cycles_per_frame: 0.3` over a population two of
      whose four intervals were not numbers. `parts.require_finite` — the package's one
      implementation of that refusal — was written for exactly this and was not called
      here.
    """
    n = len(phase)
    if n < 2:
        raise CadenceGate(
            f"the cadence was gated over {n} phase sample(s) ({where}); a walk cannot be "
            f"checked for representability on fewer than two frames, and a gate that "
            f"compares no interval is a check that cannot fail",
            {"clause": "too_few_phase_samples",
             "gate": "CADENCE", "andon": "CadenceGate", "where": where,
             "n_phase_samples": n})

    du = [(phase[i] - phase[i - 1]) / (2.0 * math.pi) for i in range(1, n)]
    base = {"gate": "CADENCE", "andon": "CadenceGate", "where": where,
            "limit_cycles_per_frame": MAX_CYCLES_PER_FRAME, "n_intervals": len(du)}
    # Every interval is a number before any bound is asked of any of them. The helper is
    # `parts.require_finite`, the package's one implementation — not a second copy of
    # `math.isfinite` with a different message — and it raises this module's own andon
    # into this module's own evidence dict.
    for _i, _d in enumerate(du, start=1):
        require_finite(f"interval_{_i}_cycles_per_frame", _d, CadenceGate, base,
                       positive=False)

    stance = [_leg_state((ph / (2.0 * math.pi)) % 1.0, stance_frac)[2] for ph in phase]
    exchanges = sum(1 for i in range(1, n) if stance[i] != stance[i - 1])
    over = [(i, du[i - 1]) for i in range(1, n)
            if abs(du[i - 1]) > MAX_CYCLES_PER_FRAME]
    worst = max(abs(d) for d in du)
    signed_extreme = max(du, key=abs)
    ev = dict(base)
    ev.update({"max_cycles_per_frame": worst,
               "signed_extreme_cycles_per_frame": signed_extreme,
               "n_intervals_over_half_a_cycle": len(over),
               "n_stance_exchanges_detected": exchanges,
               "first_offending_interval": over[0][0] if over else None,
               "offending_intervals": [[i, d] for i, d in over[:12]]})

    if over:
        i, d = over[0]
        raise CadenceGate(
            f"frame {i}: the gait advances {d:.3f} of a cycle in one frame "
            f"({len(over)}/{len(du)} intervals over {MAX_CYCLES_PER_FRAME} in magnitude, "
            f"worst {worst:.3f}) and cannot be represented at this frame rate",
            ev)

    ev["verdict"] = (f"{len(du)} frame interval(s), the largest advancing {worst:.3f} of "
                     f"a cycle in magnitude (signed extreme {signed_extreme:.3f}) "
                     f"against a limit of {MAX_CYCLES_PER_FRAME}")
    return ev


# ------------------------------------------------------------------ small numerics


def smootherstep(x):
    """Ken Perlin's C2 smoothstep. Clamped, so callers cannot run off either end."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x * x * x * (x * (x * 6.0 - 15.0) + 10.0)


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _mat_vec(m, v):
    return [sum(m[i][k] * v[k] for k in range(3)) for i in range(3)]


def _rot(axis, deg):
    """Rotation matrix about a world axis, right-handed, degrees in."""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    if axis == "X":
        return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]
    if axis == "Y":
        return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]
    if axis == "Z":
        return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
    raise WalkError(
        f"unknown axis {axis!r}; expected 'X', 'Y' or 'Z'",
        {"gate": None, "andon": "WalkError", "clause": "unknown_axis", "axis": axis})


def rotation_matrix(rx, ry, rz):
    """The authored per-bone rotation, ``Rx @ Ry @ Rz``, degrees in.

    The order is load-bearing for the gesture and irrelevant for everything else (the
    walk uses one axis per bone). Rz is applied first, then Ry, then Rx: the arm
    abducts away from the body and *then* lifts, which is the shape of a raised hand.
    Lifting first would put the arm along +/-Y and the abduction would spin it about
    its own length instead of swinging it out — measured on paper, then on the sheet.
    """
    return _mat_mul(_rot("X", rx), _mat_mul(_rot("Y", ry), _rot("Z", rz)))


# ----------------------------------------------------------------------- parameters


class GaitParams:
    """Every number the performance is made of. All of them are in this one place so
    a report can quote the recipe and a reader can re-derive any frame by hand."""

    def __init__(
        self,
        n_walk=40, n_decel=8, n_gesture=12, n_hold=5,
        steps=5, stance_frac=0.5, named_gait=None,
        hip_swing_deg=12.0, knee_flex_deg=42.0,
        arm_swing_deg=14.0, elbow_base_deg=9.0, elbow_swing_deg=7.0,
        ankle_level_frac=0.60, sway_frac=0.30, chest_twist_deg=4.0,
        nod_peak_deg=15.0, nod_settle_deg=6.0,
        gesture_lift_deg=105.0, gesture_abduct_deg=30.0, gesture_elbow_deg=55.0,
        gesture_wrist_deg=12.0,
        heading_deg=None,
    ):
        counts = _require_phase_counts(n_walk, n_decel, n_gesture, n_hold, where="GaitParams")
        self.n_walk = counts["n_walk"]
        self.n_decel = counts["n_decel"]
        self.n_gesture = counts["n_gesture"]
        self.n_hold = counts["n_hold"]
        self.steps = require_at_least_one_step(steps, where="GaitParams")
        if named_gait is not None:
            if named_gait not in NAMED_GAITS:
                raise WalkError(
                    f"named_gait={named_gait!r} is not one of {sorted(NAMED_GAITS)}",
                    {"gate": None, "andon": "WalkError", "clause": "unknown_named_gait",
                     "named_gait": named_gait, "known": sorted(NAMED_GAITS)})
            stance_frac = NAMED_GAITS[named_gait]
        self.named_gait = named_gait
        raw_stance_frac = stance_frac
        sf_parsed = None
        if not (isinstance(stance_frac, bool) or type(stance_frac).__name__ == "bool_"):
            try:
                sf_parsed = float(stance_frac)
            except (TypeError, ValueError, OverflowError):
                sf_parsed = None
        self.stance_frac = float("nan") if sf_parsed is None else sf_parsed
        self.contralateral_offset = float(CONTRALATERAL_OFFSET)
        self.hip_swing_deg = _finite_float("hip_swing_deg", hip_swing_deg)
        self.knee_flex_deg = _finite_float("knee_flex_deg", knee_flex_deg)
        self.arm_swing_deg = _finite_float("arm_swing_deg", arm_swing_deg)
        self.elbow_base_deg = _finite_float("elbow_base_deg", elbow_base_deg)
        self.elbow_swing_deg = _finite_float("elbow_swing_deg", elbow_swing_deg)
        self.ankle_level_frac = _finite_float("ankle_level_frac", ankle_level_frac)
        self.sway_frac = _finite_float("sway_frac", sway_frac)
        self.chest_twist_deg = _finite_float("chest_twist_deg", chest_twist_deg)
        self.nod_peak_deg = _finite_float("nod_peak_deg", nod_peak_deg)
        self.nod_settle_deg = _finite_float("nod_settle_deg", nod_settle_deg)
        self.gesture_lift_deg = _finite_float("gesture_lift_deg", gesture_lift_deg)
        self.gesture_abduct_deg = _finite_float("gesture_abduct_deg", gesture_abduct_deg)
        self.gesture_elbow_deg = _finite_float("gesture_elbow_deg", gesture_elbow_deg)
        self.gesture_wrist_deg = _finite_float("gesture_wrist_deg", gesture_wrist_deg)
        # Optional planar heading (F-7f15fb7f). None → straight-Y default. Scalar =
        # constant yaw; sequence of floats = per-frame yaw; list of {frame,heading_deg}
        # = keyframed bearing (held between keys).
        self.heading_deg = heading_deg

        if sf_parsed is None or not math.isfinite(self.stance_frac) or not (0.0 < self.stance_frac < 1.0):
            sf_disp = repr(raw_stance_frac) if sf_parsed is None else str(self.stance_frac)
            sf_ev = (repr(raw_stance_frac)
                     if (sf_parsed is None or not math.isfinite(self.stance_frac))
                     else self.stance_frac)
            raise WalkError(
                f"stance_frac={sf_disp} must be in (0, 1); a leg must spend part of "
                f"the cycle on the ground and part of it in the air",
                {"gate": None, "andon": "WalkError",
                 "clause": "stance_frac_outside_0_1",
                 "stance_frac": sf_ev},
            )

    @property
    def n_frames(self):
        return self.n_walk + self.n_decel + self.n_gesture + self.n_hold

    def as_dict(self):
        return {k: v for k, v in sorted(vars(self).items())}


class Performer:
    """The character's MEASURED metrics — everything the gait scales itself against.

    Built from E07's rig manifest, never typed in. `leg_length` is the mean hip-to-ankle
    distance of this mesh; `hip_half_separation` is half the distance between its own hip
    landmarks. Both exist so that no length in the gait is a global constant.
    """

    def __init__(self, landmarks, facing_y_sign, left_x_sign):
        missing = sorted(n for n in REQUIRED_LANDMARKS if n not in landmarks)
        if missing:
            raise WalkError(
                f"the landmark table is missing {missing}; the gait scales itself against "
                f"this character's own measurements and cannot proceed on defaults. The "
                f"required set is derived from HEAD_LANDMARK and FK_SITES rather than "
                f"restated, so it cannot drift from what the code reads",
                {"gate": None, "andon": "WalkError", "clause": "landmarks_missing",
                 "missing": missing, "n_given": len(landmarks)}
            )
        validated = {}
        for k, p in landmarks.items():
            coords = None
            if not isinstance(p, (str, bytes, dict)):
                try:
                    coords = list(p)
                except TypeError:
                    coords = None
            if coords is None or len(coords) != 3:
                raise WalkError(
                    f"landmark {k!r} is {p!r}, expected a finite 3-vector",
                    {"gate": None, "andon": "WalkError", "clause": "landmark_not_a_3_vector",
                     "landmark": k})
            validated[k] = [_finite_float(f"landmarks[{k!r}][{idx}]", v)
                            for idx, v in enumerate(coords)]
        self.landmarks = validated
        try:
            self.facing_y_sign = float("nan") if isinstance(facing_y_sign, bool) else float(facing_y_sign)
            self.left_x_sign = float("nan") if isinstance(left_x_sign, bool) else float(left_x_sign)
        except (TypeError, ValueError):
            self.facing_y_sign = float("nan")
            self.left_x_sign = float("nan")
        if self.facing_y_sign not in (1.0, -1.0) or self.left_x_sign not in (1.0, -1.0):
            raise WalkError(
                f"facing_y_sign={facing_y_sign} left_x_sign={left_x_sign}; both are "
                f"measured signs and must be exactly +1 or -1",
                {"gate": None, "andon": "WalkError", "clause": "sign_not_unit",
                 "facing_y_sign": facing_y_sign, "left_x_sign": left_x_sign}
            )

        def dist(a, b):
            pa, pb = self.landmarks[a], self.landmarks[b]
            return math.sqrt(sum((pa[i] - pb[i]) ** 2 for i in range(3)))

        self.leg_length = 0.5 * (dist("hip_L", "ankle_L") + dist("hip_R", "ankle_R"))
        self.arm_length = 0.5 * (dist("shoulder_L", "wrist_L") + dist("shoulder_R", "wrist_R"))
        self.hip_half_separation = 0.5 * abs(
            self.landmarks["hip_L"][0] - self.landmarks["hip_R"][0]
        )
        # Over every landmark supplied. It came back short whenever a required one was
        # absent - measured on the suite's performer, 1.0018 complete against 0.8190 with
        # head_top dropped, 18.2% short - and that number rides the record, so the
        # completeness check above is what makes this span mean anything.
        zs = [p[2] for p in self.landmarks.values()]
        self.height = max(zs) - min(zs)
        if (not math.isfinite(self.leg_length) or self.leg_length <= 0.0
                or not math.isfinite(self.height) or self.height <= 0.0):
            # F-9dbfdf8f, wave 28. The evidence held BOTH numbers and the sentence named
            # NEITHER — and because the condition is a DISJUNCTION the operator was not
            # even told which of the two failed, on the authored ground truth every
            # downstream measurement is graded against. The sentence now carries both
            # values and says which side fired.
            _failed = ([n for n, v in (("leg_length", self.leg_length),
                                       ("height", self.height))
                        if not math.isfinite(v) or v <= 0.0])
            raise WalkError(
                f"the measured {' and '.join(_failed)} is not finite and positive "
                f"(leg_length={self.leg_length}, height={self.height}); the gait scales "
                f"itself against this character's own measurements and both must be "
                f"finite and greater than zero",
                {"gate": None, "andon": "WalkError", "clause": "measurement_not_positive",
                 "leg_length": self.leg_length, "height": self.height,
                 "not_positive": _failed})

    def as_dict(self):
        return {
            "leg_length": self.leg_length,
            "arm_length": self.arm_length,
            "hip_half_separation": self.hip_half_separation,
            "landmark_height_span": self.height,
            "n_landmarks": len(self.landmarks),
            "facing_y_sign": self.facing_y_sign,
            "left_x_sign": self.left_x_sign,
        }


# ------------------------------------------------------------------------ the gait


def _phase_schedule(p):
    """Per-frame gait speed in [0, 1], and the phase angle it integrates to.

    The phase rate is **solved**, not chosen: omega is set so the last moving frame
    lands the cycle on a half-step boundary, where the legs pass each other, rather than
    freezing the figure mid-stride. Typing a rate in and hoping the stop lands somewhere
    presentable is how a walk ends with one leg stuck out.
    """
    speed = [1.0] * p.n_walk
    for j in range(p.n_decel):
        speed.append(1.0 - smootherstep((j + 1) / float(p.n_decel)))
    moving_frames = p.n_walk + p.n_decel
    effective = sum(speed[:moving_frames])
    if effective <= 0.0:
        raise WalkError(
            f"the deceleration envelope leaves no moving frames: it sums to "
            f"{effective} over {moving_frames} frame(s)",
            {"gate": None, "andon": "WalkError", "clause": "no_moving_frames",
             "effective": effective, "moving_frames": moving_frames})
    omega = (p.steps + 0.5) * math.pi / effective

    phase = [0.0]
    for i in range(1, moving_frames + 1):
        phase.append(phase[-1] + omega * speed[i - 1])
    # Past the stop the phase is frozen. The amplitude envelope has already reached 0 by
    # then, so both legs are straight and together whatever the phase happens to be.
    while len(phase) < p.n_frames:
        phase.append(phase[-1])
    speed.extend([0.0] * (p.n_frames - len(speed)))
    return speed[:p.n_frames], phase[:p.n_frames], omega


def _leg_state(u, stance_frac):
    """(psi_unit, knee_unit, is_stance) for one leg at cycle position `u` in [0, 1).

    `psi_unit` is the leg's swing in units of the amplitude, measured **positive
    forward**; `knee_unit` is flexion in units of its amplitude and is never negative,
    because a knee is a hinge.

    THE shape that matters, and the first version got it wrong: through stance the leg
    rotates at a CONSTANT rate. A sinusoidal leg angle is stationary at both extremes,
    so the body it carries stalls twice per cycle and the planted foot skates to make up
    the difference — measured at 0.226 of slip against a 0.231 stride, i.e. the foot
    moved almost a whole step while it was supposed to be on the floor. A linear stance
    ramp makes the hip's forward rate constant and the same at the instant the legs
    exchange, which is what plants the foot.

    Knee flexion is zero through the whole of stance. That is not cosmetic: the forward
    travel below is derived assuming the stance leg is straight, so a knee that bent
    under load would be describing a different leg than the one on the ground.
    """
    if u < stance_frac:
        v = u / stance_frac
        return 1.0 - 2.0 * v, 0.0, True
    v = (u - stance_frac) / (1.0 - stance_frac)
    # skewed bump: zero at toe-off and at heel strike, peaking about 30% into swing
    knee = math.sin(math.pi * (v ** 0.75)) ** 1.4
    return -1.0 + 2.0 * smootherstep(v), knee, False


def _stance_delta(s_of, L, a, b, amp_a, amp_b, key):
    return -L * (s_of(b[key], amp_b) - s_of(a[key], amp_a))


def resolve_heading_schedule(heading_deg, n_frames):
    """Expand `heading_deg` into a per-frame yaw list (degrees) of length `n_frames`.

    Accepted forms:
      * `None` -> `[0.0] * n_frames`.
      * finite scalar (`int` / `float`, non-bool) -> `[float(heading_deg)] * n_frames`.
      * sequence of finite floats -> per-frame yaw list; length must equal `n_frames`
        (including `[]` when `n_frames > 0`, which raises `heading_length_mismatch`).
      * non-empty sequence of `{frame, heading_deg}` keyframe dicts -> sorted by integer
        `frame`, extended with `(0, first_yaw)` when the earliest key has `frame > 0`
        and `(n_frames - 1, last_yaw)` when the latest key has `frame < n_frames - 1`.
        Yaws step-hold (never lerp) from each `frame <= fi` until the next key; out-of-
        range negative frames apply from frame 0, frames `>= n_frames` never fire, and
        duplicate `frame` entries keep the last yaw in input order.
    """
    if (isinstance(n_frames, bool) or type(n_frames).__name__ == "bool_"
            or not isinstance(n_frames, numbers.Integral) or int(n_frames) < 0):
        raise WalkError(
            f"n_frames={n_frames!r} must be a non-negative integer",
            {"gate": None, "andon": "WalkError", "clause": "heading_n_frames_invalid",
             "n_frames": repr(n_frames)})
    n = int(n_frames)
    if heading_deg is None:
        return [0.0] * n
    if (isinstance(heading_deg, (int, float))
            and not isinstance(heading_deg, bool)
            and type(heading_deg).__name__ != "bool_"):
        yaw = float(heading_deg)
        if not math.isfinite(yaw):
            raise WalkError(
                f"heading_deg={heading_deg!r} is not finite",
                {"gate": None, "andon": "WalkError",
                 "clause": "heading_not_finite", "heading_deg": heading_deg})
        return [yaw] * n
    if isinstance(heading_deg, (list, tuple)):
        if all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and type(v).__name__ != "bool_" for v in heading_deg):
            if len(heading_deg) != n:
                raise WalkError(
                    f"heading_deg sequence length {len(heading_deg)} != n_frames {n}",
                    {"gate": None, "andon": "WalkError",
                     "clause": "heading_length_mismatch",
                     "n_heading": len(heading_deg), "n_frames": n})
            out = [float(v) for v in heading_deg]
            if not all(math.isfinite(v) for v in out):
                raise WalkError(
                    "heading_deg sequence carries a non-finite yaw",
                    {"gate": None, "andon": "WalkError",
                     "clause": "heading_not_finite"})
            return out
        if heading_deg and all(isinstance(v, dict) for v in heading_deg):
            keys = []
            for i, raw in enumerate(heading_deg):
                try:
                    raw_fr = raw["frame"]
                    raw_yaw = raw["heading_deg"]
                    if (isinstance(raw_fr, bool) or type(raw_fr).__name__ == "bool_"
                            or not isinstance(raw_fr, numbers.Integral)):
                        raise TypeError("frame must be a non-bool integer")
                    if isinstance(raw_yaw, bool) or type(raw_yaw).__name__ == "bool_":
                        raise TypeError("heading_deg must not be bool")
                    fr = int(raw_fr)
                    yaw = float(raw_yaw)
                except (KeyError, TypeError, ValueError) as exc:
                    raise WalkError(
                        f"heading key {i} is missing or unreadable ({exc})",
                        {"gate": None, "andon": "WalkError",
                         "clause": "heading_key_unreadable", "index": i}) from exc
                if not math.isfinite(yaw):
                    raise WalkError(
                        f"heading key at frame {fr}: heading_deg={yaw!r} is not finite",
                        {"gate": None, "andon": "WalkError",
                         "clause": "heading_not_finite", "frame": fr})
                keys.append((fr, yaw))
            keys.sort(key=lambda kv: kv[0])
            if keys[0][0] > 0:
                keys.insert(0, (0, keys[0][1]))
            if keys[-1][0] < n - 1:
                keys.append((n - 1, keys[-1][1]))
            out = []
            for fi in range(n):
                # Hold each key's yaw until the next key (step, not lerp — authorship
                # of turns is discrete bearings; continuous arcs use a dense sequence).
                yaw = keys[0][1]
                for fr, y in keys:
                    if fr <= fi:
                        yaw = y
                    else:
                        break
                out.append(yaw)
            return out
    raise WalkError(
        f"heading_deg={heading_deg!r} is not None, a scalar, a float sequence, or "
        f"keyframed {{frame, heading_deg}} entries",
        {"gate": None, "andon": "WalkError", "clause": "heading_unreadable",
         "type": type(heading_deg).__name__})


def _integrate_forward(performer, p, phase, speed, legs, headings=None):
    """The hips' forward travel, integrated from the planted-leg set.

    `d(hip_y) = -L * d(sin theta_stance)` is "the planted ankle does not move". F-ce5896e5
    generalises the single-boolean path:

    * exactly one planted → integrate that leg (with exact exchange split when the set
      flips between adjacent samples);
    * both planted (double support) → average the two stance contributions;
    * neither planted (flight) → coast: repeat the previous frame's dy (run_flight).

    When `headings` (per-frame yaw degrees) is supplied (F-7f15fb7f), each forward step is
    rotated into world XY by that yaw; returns `(xs, ys)` world translations. Default
    headings=None keeps the measured straight-Y path as a single `ys` list.
    """
    gate_cadence_is_representable(phase, getattr(p, "stance_frac", STANCE_FRAC_MODELLED),
                                  where="_integrate_forward")
    L = performer.leg_length
    fy = performer.facing_y_sign

    def s_of(psi, amp):
        return math.sin(math.radians(p.hip_swing_deg * amp * fy * psi))

    def planted_keys(rec):
        keys = []
        if rec.get("stance_L"):
            keys.append("psi_L")
        if rec.get("stance_R"):
            keys.append("psi_R")
        return keys

    ys = [0.0]
    xs = [0.0]
    prev_dy = 0.0
    for i in range(1, len(phase)):
        a, b = legs[i - 1], legs[i]
        amp_a, amp_b = speed[i - 1], speed[i]
        y = ys[-1]
        x = xs[-1]
        keys_a, keys_b = planted_keys(a), planted_keys(b)
        du = (phase[i] - phase[i - 1]) / (2.0 * math.pi)
        if du > MAX_CYCLES_PER_FRAME:
            raise WalkError(
                f"frame {i}: the gait advances {du:.3f} of a cycle in one frame, so "
                f"more than one stance exchange falls between two samples; the walk "
                f"cannot be represented at this frame rate. "
                f"`gate_cadence_is_representable` walks every consecutive interval at "
                f"the top of this function and refuses this input before the loop "
                f"starts, so reaching here means that gate's coverage has changed",
                {"gate": None, "andon": "WalkError",
                 "clause": "cadence_outruns_frame_rate_at_a_stance_exchange",
                 "reachability": "structural tripwire on "
                                 "gate_cadence_is_representable's coverage, not a "
                                 "reachable refusal",
                 "frame": i, "cycles_this_frame": du,
                 "max_cycles_per_frame": MAX_CYCLES_PER_FRAME})

        if not keys_b:
            # Flight: coast with the last stance-derived dy.
            dy = prev_dy
        elif keys_a == keys_b:
            if len(keys_b) == 1:
                dy = _stance_delta(s_of, L, a, b, amp_a, amp_b, keys_b[0])
            else:
                dy = 0.5 * (
                    _stance_delta(s_of, L, a, b, amp_a, amp_b, "psi_L")
                    + _stance_delta(s_of, L, a, b, amp_a, amp_b, "psi_R"))
        elif len(keys_a) == 1 and len(keys_b) == 1 and keys_a != keys_b:
            # Single-support exchange: split at psi endpoints of the stance interval.
            amp_mid = 0.5 * (amp_a + amp_b)
            out_key, in_key = keys_a[0], keys_b[0]
            dy = (-L * (s_of(-1.0, amp_mid) - s_of(a[out_key], amp_a))
                  + -L * (s_of(b[in_key], amp_b) - s_of(1.0, amp_mid)))
        else:
            # Entering/leaving double support or flight: average whatever is planted now.
            dy = sum(_stance_delta(s_of, L, a, b, amp_a, amp_b, k)
                     for k in keys_b) / float(len(keys_b))
        prev_dy = dy
        if headings is None:
            xs.append(x)
            ys.append(y + dy)
        else:
            # Rotate character-forward travel (0, dy, 0) by right-handed +yaw about Z.
            yaw = math.radians(headings[i])
            xs.append(x - dy * math.sin(yaw))
            ys.append(y + dy * math.cos(yaw))
    if headings is None:
        return ys
    return xs, ys


def build_gait(performer, params):
    """The whole performance: per-frame world-axis rotations and the hips' translation.

    Returns a dict with `frames` (one record per frame, each mapping bone -> channels),
    plus the resolved schedule and derived stride numbers. Pure: the same inputs return
    the same floats, which is what `tests/test_walk.py::test_determinism` pins.
    """
    p = params
    # The refusal below is the same one GaitParams' constructor makes, repeated here
    # because THIS is the tool that performs the step - authoring the ground truth every
    # downstream measurement is graded against. A params object whose `stance_frac` was
    # mutated after construction would otherwise walk straight past the constructor's
    # check, and docs/engineering-rules.md#gates-raise-inside-the-step puts the andon inside the tool that performs the step.
    gate_stance_frac_is_modelled(getattr(p, "stance_frac", STANCE_FRAC_MODELLED),
                                 where="build_gait")
    # The same argument for the other mutable attribute the schedule is solved from
    # (F-bed000c4). `steps` reaches `_phase_schedule` as omega's numerator, so a value
    # mutated after construction sets the cadence of the authored ground truth.
    require_at_least_one_step(getattr(p, "steps", 1), where="build_gait")
    _require_phase_counts(
        getattr(p, "n_walk", None), getattr(p, "n_decel", None),
        getattr(p, "n_gesture", None), getattr(p, "n_hold", None),
        where="build_gait")
    fy = performer.facing_y_sign
    lx = performer.left_x_sign
    L = performer.leg_length
    speed, phase, omega = _phase_schedule(p)
    # The cadence andon runs over EVERY consecutive pair, here, before pass 1 reads the
    # phase - not inside the integrator's exchange branch, where it was reachable only
    # when an exchange happened to be sampled (F-84f8fd3b). One implementation, called
    # from both places, so a direct `_integrate_forward` caller is covered too.
    gate_cadence_is_representable(phase, p.stance_frac, where="build_gait")

    n = p.n_frames
    frames = []

    # ---- pass 1: every leg's state + planted SET (F-ce5896e5). Offset is the bipedal
    # half-cycle constant; planted membership is derived from stance_frac.
    offset = float(getattr(p, "contralateral_offset", CONTRALATERAL_OFFSET))
    legs = []
    for i in range(n):
        u_L = (phase[i] / (2.0 * math.pi)) % 1.0
        psi_L, kn_L, _ = _leg_state(u_L, p.stance_frac)
        psi_R, kn_R, _ = _leg_state((u_L + offset) % 1.0, p.stance_frac)
        stance_L, stance_R = _planted_set(u_L, p.stance_frac, offset)
        legs.append({"u_L": u_L, "psi_L": psi_L, "psi_R": psi_R,
                     "kn_L": kn_L, "kn_R": kn_R,
                     "stance_L": stance_L, "stance_R": stance_R})

    headings = resolve_heading_schedule(getattr(p, "heading_deg", None), n)
    heading_active = any(abs(h) > 1e-12 for h in headings)
    integrated = _integrate_forward(
        performer, p, phase, speed, legs,
        headings=headings if heading_active else None)
    if heading_active:
        hips_x_path, hips_y = integrated
    else:
        hips_y = integrated
        hips_x_path = [0.0] * n

    # phase boundaries, 0-based frame indices, half-open at the top
    f_decel = p.n_walk
    f_gesture = p.n_walk + p.n_decel
    f_hold = f_gesture + p.n_gesture

    for i in range(n):
        phi = phase[i]
        amp = speed[i]
        st = legs[i]
        u_L, psi_L, psi_R = st["u_L"], st["psi_L"], st["psi_R"]
        kn_L, kn_R = st["kn_L"], st["kn_R"]
        stance_L, stance_R = st["stance_L"], st["stance_R"]
        yaw = headings[i]
        # hips.rz applies +yaw to the whole body, so character-local swing signs stay
        # driven by fy and lx while hip translation rotates into world XY by Rz(+yaw).
        yaw_rad = math.radians(yaw)

        # ---- legs. `fy` puts the swing in the direction the character actually faces:
        # positive about +X carries a hanging limb toward +Y, so forward is fy's sign.
        th_hip_L = p.hip_swing_deg * amp * fy * psi_L
        th_hip_R = p.hip_swing_deg * amp * fy * psi_R
        # A knee bends backward: positive about +X carries the shin toward +Y, which is
        # backward when the character faces -Y, so the sign follows -fy.
        knee_L = p.knee_flex_deg * amp * kn_L * -fy
        knee_R = p.knee_flex_deg * amp * kn_R * -fy
        th_ankle_L = -p.ankle_level_frac * (th_hip_L + knee_L)
        th_ankle_R = -p.ankle_level_frac * (th_hip_R + knee_R)

        # ---- vertical bob from the planted SET (F-ce5896e5). Single support rides that
        # leg; double support averages; flight averages both swing angles (no plant).
        if stance_L and not stance_R:
            th_stance = th_hip_L
        elif stance_R and not stance_L:
            th_stance = th_hip_R
        else:
            th_stance = 0.5 * (th_hip_L + th_hip_R)
        hip_z = L * (math.cos(math.radians(th_stance)) - 1.0)
        sway = (p.sway_frac * performer.hip_half_separation * lx * amp
                * math.sin(2.0 * math.pi * u_L))
        # Sway is lateral (+X in character frame); rotate into world XY by Rz(+yaw).
        hip_x = hips_x_path[i] + sway * math.cos(yaw_rad)
        hip_y = hips_y[i] + sway * math.sin(yaw_rad)

        # ---- arms counter-swing the same-side leg, on that leg's own profile.
        th_sh_L = -p.arm_swing_deg * amp * fy * psi_L
        th_sh_R = -p.arm_swing_deg * amp * fy * psi_R
        # The elbow bends the forearm forward, so its sign is fy; the extra bend rides
        # the forward half of that arm's swing.
        el_L = fy * (p.elbow_base_deg + p.elbow_swing_deg * amp * max(0.0, -psi_L))
        el_R = fy * (p.elbow_base_deg + p.elbow_swing_deg * amp * max(0.0, -psi_R))

        # ---- torso counter-twist about Z. Sign derived, not guessed: the forward-going
        # shoulder must travel toward `fy`, and +Z carries the +X shoulder toward +Y.
        twist = p.chest_twist_deg * amp * -psi_L * lx * (-fy)

        pose = {b: {"rx": 0.0, "ry": 0.0, "rz": 0.0} for b in GAIT_BONES}
        pose["hips"].update(rz=-0.5 * twist + yaw)
        pose["hips"]["translation"] = [hip_x, hip_y, hip_z]
        pose["spine"]["rz"] = 0.35 * twist
        pose["chest"]["rz"] = 0.65 * twist
        pose["head"]["rz"] = -0.45 * twist
        pose["hip.L"]["rx"] = th_hip_L
        pose["hip.R"]["rx"] = th_hip_R
        pose["knee.L"]["rx"] = knee_L
        pose["knee.R"]["rx"] = knee_R
        pose["ankle.L"]["rx"] = th_ankle_L
        pose["ankle.R"]["rx"] = th_ankle_R
        pose["shoulder.L"]["rx"] = th_sh_L
        pose["shoulder.R"]["rx"] = th_sh_R
        pose["elbow.L"]["rx"] = el_L
        pose["elbow.R"]["rx"] = el_R

        # ---- the emote, layered on the (by now motionless) stance.
        if i >= f_gesture:
            t = (i - f_gesture + 1) / float(p.n_gesture)
            lift = smootherstep(min(1.0, t / 0.85))
            # Nod: down and back up to a settled slight tilt, inside the first 60% of
            # the gesture window so the hand and the head are not one simultaneous move.
            tn = (i - f_gesture + 1) / float(max(1, int(round(p.n_gesture * 0.60))))
            if tn <= 1.0:
                nod = p.nod_peak_deg * math.sin(math.pi * smootherstep(tn))
                nod += p.nod_settle_deg * smootherstep(tn)
            else:
                nod = p.nod_settle_deg
            # Positive about +X carries the head top toward +Y; chin-down is therefore
            # the direction the character faces.
            pose["head"]["rx"] += -fy * nod
            pose["neck"]["rx"] += -fy * nod * 0.25

            # The hail. Abduct (Y) then lift (X) — see `rotation_matrix`.
            # `-lx` is the character's RIGHT side, and outward for that arm is the
            # positive Y-rotation that carries a hanging limb toward -X.
            pose["shoulder.R"]["ry"] += lx * p.gesture_abduct_deg * lift
            pose["shoulder.R"]["rx"] += fy * p.gesture_lift_deg * lift
            pose["elbow.R"]["rx"] += fy * p.gesture_elbow_deg * lift
            pose["wrist.R"]["rx"] += fy * p.gesture_wrist_deg * lift

        frames.append({
            "frame": i,
            "scene_frame": 1 + i,
            "phase_rad": phi,
            "gait_speed": amp,
            "stance_L": bool(stance_L),
            "stance_R": bool(stance_R),
            "heading_deg": yaw,
            "phase_name": ("walk" if i < f_decel else
                           "decelerate" if i < f_gesture else
                           "gesture" if i < f_hold else "hold"),
            "pose": pose,
        })

    step_distance = 2.0 * L * math.sin(math.radians(p.hip_swing_deg))
    last_t = frames[-1]["pose"]["hips"]["translation"]
    return {
        "frames": frames,
        "omega_rad_per_frame": omega,
        "gait_speed": speed,
        "phase_rad": phase,
        "heading_deg": headings,
        "phase_boundaries": {"walk": [0, f_decel], "decelerate": [f_decel, f_gesture],
                             "gesture": [f_gesture, f_hold], "hold": [f_hold, n]},
        "derived": {
            "leg_length_measured": L,
            "step_distance_derived": step_distance,
            "total_forward_travel": abs(last_t[1]) if not heading_active else math.hypot(
                last_t[0], last_t[1]),
            "forward_axis": "Y" if not heading_active else "heading",
            "forward_sign": fy,
            "heading_active": heading_active,
        },
        "params": p.as_dict(),
        "performer": performer.as_dict(),
    }


# ---------------------------------------------------------------- forward kinematics


def forward_kinematics(performer, gait):
    """World positions of every landmark at every frame, from the authored angles.

    This is the GROUND TRUTH — computed from what was authored, never read back from
    the render it exists to grade. `author_walk.py` cross-checks it against Blender's
    own evaluated pose matrices (Gate F) so the two cannot quietly disagree.

    The composition matches Blender's pose-bone semantics: a bone's delta is its
    parent's delta composed with a rotation about the bone's **rest** head, so a child's
    axes are carried by its parent's rotation exactly as `matrix_basis` does.
    """
    lm = performer.landmarks
    out = []
    for rec in gait["frames"]:
        pose = rec["pose"]
        deltas = {}
        for bone in GAIT_BONES:
            ch = pose[bone]
            R = rotation_matrix(ch["rx"], ch["ry"], ch["rz"])
            p0 = lm[HEAD_LANDMARK[bone]]
            # local delta: rotate about this bone's rest head
            t_local = [p0[k] - sum(R[k][j] * p0[j] for j in range(3)) for k in range(3)]
            trans = ch.get("translation")
            if trans:
                t_local = [t_local[k] + trans[k] for k in range(3)]
            parent = PARENT[bone]
            if parent is None:
                deltas[bone] = (R, t_local)
            else:
                Rp, tp = deltas[parent]
                deltas[bone] = (_mat_mul(Rp, R),
                                [sum(Rp[k][j] * t_local[j] for j in range(3)) + tp[k]
                                 for k in range(3)])

        def place(bone, landmark):
            R, t = deltas[bone]
            v = lm[landmark]
            return [_mat_vec(R, v)[k] + t[k] for k in range(3)]

        record = {"frame": rec["frame"]}
        if "stance_L" in rec:
            record["stance_L"] = bool(rec["stance_L"])
            record["stance_R"] = bool(rec["stance_R"])
        # Iterated, not restated: FK_SITES is the same table `Performer` derives its
        # required landmark set from, so a site added here cannot be read off a table
        # nobody checked for it.
        for site, (bone, landmark) in FK_SITES.items():
            record[site] = place(bone, landmark)
        out.append(record)
    return out


def foot_slip(fk, ground_margin_frac=0.25):
    """How far each foot travels horizontally while it is the planted one.

    THE diagnostic for this tool, and it is defined so it can actually fail. Two
    readings, because the first needs a threshold and the second does not:

    **`slide_fraction_total`** — threshold-free, and the one to quote. At every frame at
    least one foot should be still, so sum the horizontal path of the *slower* foot over
    the shot and divide by the hips' own path. A planted walk reads ~0; a figure gliding
    with its feet painted on reads ~1. No ground plane, no contact test, no tuned constant
    anywhere in it, and dimensionless, so it does not care how big the character is.

    It is a **total**, not a per-frame maximum, and deliberately: the per-frame ratio is
    reported too, but its denominator goes to zero as the figure decelerates, so it reads
    1.0 on the settling frames where both the hips and the feet have all but stopped. A
    ratio whose denominator vanishes is not a measurement of sliding; quoting its maximum
    would be quoting an artefact of the stop.

    **The per-contact slip** — a foot counts as planted on frames where its toe sits in the
    lowest `ground_margin_frac` of that foot's OWN vertical range over the shot (its own
    range, never a typed-in floor: a global constant must not govern a local feature), and
    the reading is the toe's horizontal displacement between landing and lifting. It is the
    reading a person can check by eye against the preview, which is why it survives despite
    needing a threshold.

    Both gate nothing. The maintainer's eye on the preview is the judge; these say where to
    look.
    """
    fk_list = (list(fk)
               if not isinstance(fk, (str, bytes, dict)) and hasattr(fk, "__iter__")
               else None)
    if not fk_list:
        raise WalkError(
            f"foot_slip requires a non-empty sequence of FK frame records, got {type(fk).__name__}",
            {"gate": None, "andon": "WalkError", "clause": "empty_fk_frames",
             "n_frames": 0})
    fk = fk_list
    try:
        margin = (
            float("nan")
            if isinstance(ground_margin_frac, bool) or type(ground_margin_frac).__name__ == "bool_"
            else float(ground_margin_frac)
        )
    except (TypeError, ValueError):
        margin = float("nan")
    if not math.isfinite(margin) or not (0.0 <= margin <= 1.0):
        raise WalkError(
            f"ground_margin_frac={ground_margin_frac!r} must be a finite number in [0, 1]",
            {"gate": None, "andon": "WalkError",
             "clause": "ground_margin_frac_out_of_range",
             "ground_margin_frac": repr(ground_margin_frac)})
    report = {}
    speeds = []
    for a, b in zip(fk, fk[1:]):
        def h(name):
            return math.hypot(b[name][0] - a[name][0], b[name][1] - a[name][1])
        def lat(name):
            # Lateral (world-X) component — surfaces when heading turns the path
            # off the measured +Y axis (F-7f15fb7f).
            return abs(b[name][0] - a[name][0])
        v_hips = h("hips")
        slower = min(h("toe_L"), h("toe_R"))
        slower_lat = min(lat("toe_L"), lat("toe_R"))
        speeds.append({
            "frame": a["frame"],
            "hips_speed": v_hips,
            "hips_lateral_speed": lat("hips"),
            "slower_foot_speed": slower,
            "slower_foot_lateral_speed": slower_lat,
            "slide_fraction": (slower / v_hips) if v_hips > 1e-9 else None,
        })
    moving = [s for s in speeds if s["slide_fraction"] is not None
              and s["hips_speed"] > 1e-6]
    foot_path = sum(s["slower_foot_speed"] for s in speeds)
    hips_path = sum(s["hips_speed"] for s in speeds)
    foot_lat_path = sum(s["slower_foot_lateral_speed"] for s in speeds)
    hips_lat_path = sum(s["hips_lateral_speed"] for s in speeds)
    worst = max(moving, key=lambda s: s["slide_fraction"]) if moving else None
    report["slide"] = {
        "slide_fraction_total": (foot_path / hips_path) if hips_path > 1e-9 else 0.0,
        "slower_foot_path": foot_path,
        "hips_path": hips_path,
        "lateral_slip_fraction_total": (
            (foot_lat_path / hips_lat_path) if hips_lat_path > 1e-9 else 0.0),
        "slower_foot_lateral_path": foot_lat_path,
        "hips_lateral_path": hips_lat_path,
        "n_moving_frames": len(moving),
        "worst_frame": worst["frame"] if worst else None,
        "worst_frame_ratio": worst["slide_fraction"] if worst else None,
        "worst_frame_hips_speed": worst["hips_speed"] if worst else None,
        "worst_frame_slower_foot_speed": worst["slower_foot_speed"] if worst else None,
        "note": ("headline is slide_fraction_total = (path of the slower foot) / (path "
                 "of the hips) over the whole shot; 0 = a foot is always planted, 1 = "
                 "both feet glide with the body. lateral_slip_fraction_total is the "
                 "same ratio on world-X only — informative when heading changes. The "
                 "per-frame worst is reported WITH its denominator because that "
                 "denominator vanishes at the stop."),
    }
    for side in ("L", "R"):
        key = f"toe_{side}"
        zs = [f[key][2] for f in fk]
        lo, hi = min(zs), max(zs)
        span = hi - lo
        threshold = lo + margin * span if span > 0 else lo
        contacts, run = [], []
        for f in fk:
            if f[key][2] <= threshold:
                run.append(f)
            elif run:
                contacts.append(run)
                run = []
        if run:
            contacts.append(run)

        intervals = []
        for run in contacts:
            a, b = run[0][key], run[-1][key]
            dx, dy = b[0] - a[0], b[1] - a[1]
            intervals.append({
                "frames": [run[0]["frame"], run[-1]["frame"]],
                "n_frames": len(run),
                "horizontal_slip": math.sqrt(dx * dx + dy * dy),
                "slip_xy": [dx, dy],
            })
        report[side] = {
            "toe_z_range": [lo, hi],
            "contact_threshold_z": threshold,
            "n_contacts": len(intervals),
            "intervals": intervals,
            "max_slip": max((iv["horizontal_slip"] for iv in intervals), default=0.0),
        }
    report["max_slip_either_foot"] = max(report["L"]["max_slip"], report["R"]["max_slip"])
    # Per-gait phase census (F-ce5896e5): how much of the FK clip is single / double /
    # flight under the planted-set rule, so a run_flight receipt cannot look like walk_50.
    if fk and "stance_L" in fk[0] and "stance_R" in fk[0]:
        n_single = n_double = n_flight = 0
        for f in fk:
            n_p = int(bool(f["stance_L"])) + int(bool(f["stance_R"]))
            if n_p == 0:
                n_flight += 1
            elif n_p == 2:
                n_double += 1
            else:
                n_single += 1
        n = len(fk)
        report["gait_phases"] = {
            "n_frames": n,
            "single_support_frames": n_single,
            "double_support_frames": n_double,
            "flight_frames": n_flight,
            "single_support_fraction": n_single / n,
            "double_support_fraction": n_double / n,
            "flight_fraction": n_flight / n,
        }
    return report
