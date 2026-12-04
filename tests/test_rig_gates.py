"""Gates N, P and D — driven with the wrong inputs they exist to catch.

Every fixture below answers the question the repo asks of a fixture: *what would this look
like if the code were wrong in the specific way this check exists to catch?* For Gate N
that question has a documented answer sitting in E01's report, so it is used verbatim as
the wrong input.
"""

import numpy as np
import pytest

from armature_core import sitelist
from armature_core.errors import GateDDeterminism, GateNNames, GatePRestPose
from armature_core import rig_gates

REGISTERED = list(sitelist.ALL_NAMES)
DIAGONAL = 1.069037


# --------------------------------------------------------------------------- Gate N


def test_gate_n_passes_on_exactly_the_registered_list():
    ev = rig_gates.gate_n_names(REGISTERED, REGISTERED, "test")
    assert ev["mapped"] == 22
    assert ev["missing"] == [] and ev["unregistered"] == []


def test_gate_n_fires_on_e01s_actual_result():
    """The wrong input is not hypothetical. E01 measured four rigged GLBs on this machine
    naming their bones `bone_0 … bone_N` with zero of 18 sites findable. That rig imports,
    skins and poses; only the names are wrong. If Gate N does not fire on it, Gate N does
    not do the one job it exists for."""
    e01_style = [f"bone_{i}" for i in range(22)]
    with pytest.raises(GateNNames) as exc:
        rig_gates.gate_n_names(e01_style, REGISTERED, "an E01-style rig")
    assert exc.value.evidence["mapped"] == 0
    assert len(exc.value.evidence["missing"]) == 22
    assert exc.value.gate == "N"


def test_gate_n_fires_when_the_export_drops_the_non_deforming_markers():
    """`export_def_bones=True` is a single flag that silently deletes every marker bone.
    The rig would still carry 17 of 22 names and nothing else would notice."""
    deform_only = [b.name for b in sitelist.BONES if b.deform]
    with pytest.raises(GateNNames) as exc:
        rig_gates.gate_n_names(deform_only, REGISTERED, "an export with def-bones only")
    assert sorted(exc.value.evidence["missing"]) == ["ear.L", "ear.R", "eye.L", "eye.R",
                                                     "nose"]
    assert exc.value.evidence["mapped"] == 17


def test_gate_n_fires_on_a_bone_no_list_registered():
    """The second direction, and the one a coverage-only gate would wave through: a
    glTF round trip that suffixes a clashing name leaves all 22 sites present AND an
    extra bone nobody registered."""
    with pytest.raises(GateNNames) as exc:
        rig_gates.gate_n_names(REGISTERED + ["neck.001"], REGISTERED, "a suffixed import")
    assert exc.value.evidence["unregistered"] == ["neck.001"]
    assert exc.value.evidence["missing"] == []


def test_gate_n_fires_on_a_duplicated_site():
    with pytest.raises(GateNNames) as exc:
        rig_gates.gate_n_names(REGISTERED + ["wrist.L"], REGISTERED, "a doubled bone")
    assert exc.value.evidence["duplicated"] == ["wrist.L"]


def test_gate_n_is_case_and_spelling_exact():
    """`Shoulder.L` is not `shoulder.L`. A matcher looking for substrings would pass this
    and a downstream consumer asking for the registered name would get nothing."""
    sloppy = [n if n != "shoulder.L" else "Shoulder.L" for n in REGISTERED]
    with pytest.raises(GateNNames) as exc:
        rig_gates.gate_n_names(sloppy, REGISTERED, "a case-mangled rig")
    assert "shoulder.L" in exc.value.evidence["missing"]


# --------------------------------------------------------------------------- Gate P


def _cloud(n=500, seed=0):
    rng = np.random.default_rng(seed)
    return rng.uniform(-0.5, 0.5, size=(n, 3))


def test_gate_p_passes_when_binding_moves_nothing():
    a = _cloud()
    ev = rig_gates.gate_p_rest_pose(a, a.copy(), DIAGONAL)
    assert ev["max_displacement"] == 0.0
    assert ev["verdict"] == "rest pose preserved"


def test_gate_p_passes_just_under_the_threshold_and_fires_just_over():
    """The threshold is a boundary, so it is tested as one — otherwise a gate could be
    off by an order of magnitude and every test would still be green."""
    a = _cloud()
    eps = rig_gates.REST_POSE_EPSILON_FRAC * DIAGONAL

    under = a.copy()
    under[7, 0] += eps * 0.99
    assert rig_gates.gate_p_rest_pose(a, under, DIAGONAL)["n_over_threshold"] == 0

    over = a.copy()
    over[7, 0] += eps * 1.01
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_rest_pose(a, over, DIAGONAL)
    assert exc.value.evidence["max_displacement_vertex"] == 7
    assert exc.value.gate == "P"


def test_gate_p_fires_on_a_vertex_collapsed_to_the_origin():
    """The failure it is really for: a vertex weighted to nothing that Blender drops to
    the object origin. One vertex in 400k, invisible in any mean, catastrophic on screen."""
    a = _cloud()
    bad = a.copy()
    bad[123] = (0.0, 0.0, 0.0)
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_rest_pose(a, bad, DIAGONAL)
    assert exc.value.evidence["max_displacement_vertex"] == 123


def test_gate_p_fires_when_the_vertex_arrays_do_not_correspond():
    a = _cloud(n=500)
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_rest_pose(a, _cloud(n=499), DIAGONAL)
    assert "different vertex array" in str(exc.value)


def test_gate_p_fires_on_a_degenerate_diagonal():
    """The threshold is a fraction of the subject's own size; with no size there is no
    threshold, and defaulting to one would be a global constant sneaking back in."""
    a = _cloud()
    with pytest.raises(GatePRestPose, match=r"\[P\] bbox diagonal is 0\.0; the threshold is a fraction of"):
        rig_gates.gate_p_rest_pose(a, a.copy(), 0.0)


def test_gate_p_liveness_fires_when_the_deform_is_not_live():
    """Gate P reads 0.0 both when skinning is a perfect identity and when the mesh was
    never bound. This is the clause that separates them."""
    a = _cloud()
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_evaluation_is_live(a, a.copy(), DIAGONAL)
    assert "not live" in str(exc.value)


def test_gate_p_liveness_passes_when_a_posed_bone_moves_the_mesh():
    a = _cloud()
    moved = a.copy()
    moved[:, 0] += 0.05
    ev = rig_gates.gate_p_evaluation_is_live(a, moved, DIAGONAL)
    assert ev["n_vertices_moved"] == len(a)


# --------------------------------------------------------------------------- Gate D


def _fp(seed=0, n=64):
    rng = np.random.default_rng(seed)
    bones = {b.name: {"head": rng.uniform(-1, 1, 3).tolist(),
                      "tail": rng.uniform(-1, 1, 3).tolist(),
                      "roll": 0.0, "parent": b.parent, "use_deform": b.deform}
             for b in sitelist.BONES}
    weights = {b.name: rng.uniform(0, 1, n) for b in sitelist.BONES if b.deform}
    return rig_gates.rig_fingerprint(bones, weights, n)


def test_gate_d_passes_on_two_identical_builds():
    ev = rig_gates.gate_d_determinism(_fp(), _fp(), DIAGONAL)
    assert ev["verdict"].startswith("two builds agree")


def test_gate_d_is_content_comparison_not_byte_comparison():
    """The property the docstring claims: a rig whose *content* is identical but whose
    serialisation order differs must pass. A hash comparison would fail this, and would
    then be quoted as evidence of nondeterminism that does not exist."""
    a = _fp()
    b = rig_gates.rig_fingerprint(
        {k: a["bones"][k] for k in reversed(list(a["bones"]))},
        {k: a["weights"][k] for k in reversed(list(a["weights"]))},
        a["n_verts"],
    )
    assert list(a["bones"]) != list(b["bones"])          # the serialisation differs
    assert rig_gates.gate_d_determinism(a, b, DIAGONAL)["verdict"].startswith("two builds")


def test_gate_d_fires_when_a_bone_head_moves():
    a, b = _fp(), _fp()
    b["bones"]["elbow.L"]["head"][0] += 1e-3
    with pytest.raises(GateDDeterminism) as exc:
        rig_gates.gate_d_determinism(a, b, DIAGONAL)
    assert "elbow.L.head" in str(exc.value)
    assert exc.value.gate == "D"


def test_gate_d_fires_on_a_weight_difference_of_one_vertex():
    """The realistic nondeterminism: a solver that reorders and lands a hair differently
    on one vertex. Bone positions would be identical and the GLB would look the same."""
    a, b = _fp(), _fp()
    b["weights"]["shoulder.L"][17] += 1e-3
    with pytest.raises(GateDDeterminism) as exc:
        rig_gates.gate_d_determinism(a, b, DIAGONAL)
    assert "shoulder.L" in str(exc.value)


def test_gate_d_fires_on_a_changed_parent_and_on_a_changed_deform_flag():
    a, b = _fp(), _fp()
    b["bones"]["wrist.R"]["parent"] = "chest"
    with pytest.raises(GateDDeterminism,
                       match=r"\[D\] two builds from identical inputs produced different"):
        rig_gates.gate_d_determinism(a, b, DIAGONAL)

    a, c = _fp(), _fp()
    c["bones"]["nose"]["use_deform"] = True
    with pytest.raises(GateDDeterminism,
                       match=r"\[D\] two builds from identical inputs produced different"):
        rig_gates.gate_d_determinism(a, c, DIAGONAL)


def test_gate_d_fires_when_a_bone_is_missing_from_the_second_build():
    a, b = _fp(), _fp()
    del b["bones"]["ear.L"]
    with pytest.raises(GateDDeterminism) as exc:
        rig_gates.gate_d_determinism(a, b, DIAGONAL)
    assert "ear.L" in str(exc.value)


def test_gate_d_tolerance_scales_with_the_subject_not_with_metres():
    """A global constant must not govern a local feature. The same absolute wobble must
    fire on a small subject and pass on a large one."""
    wobble = 1e-5
    a, b = _fp(), _fp()
    b["bones"]["hips"]["head"][2] += wobble
    with pytest.raises(GateDDeterminism,
                       match=r"\[D\] two builds from identical inputs produced different"):
        rig_gates.gate_d_determinism(a, b, bbox_diagonal=1.0)
    rig_gates.gate_d_determinism(a, b, bbox_diagonal=1000.0)


# ------------------------------------------------- Gate P, the round-trip clause


def test_round_trip_passes_when_only_vertex_MULTIPLICITY_changed():
    """The measured case. glTF re-splits vertices at attribute discontinuities: this
    subject went out as 399,140 vertices and came back as 399,903, over the same 149,643
    positions. An index-wise comparison reads two different arrays against each other —
    which is what the first version of this code did, until it raised and said so."""
    rng = np.random.default_rng(3)
    base = rng.uniform(-0.5, 0.5, size=(400, 3)).astype(np.float32)
    doubled = np.concatenate([base, base[:37]], axis=0)   # 37 seam-splits
    ev = rig_gates.gate_p_round_trip_positions(base, doubled, DIAGONAL)
    assert ev["unique_positions_source"] == ev["unique_positions_roundtrip"] == 400
    assert ev["n_roundtrip_vertices"] == 437
    assert ev["max_deviation"] == 0.0


def test_round_trip_fires_when_a_position_actually_moved():
    rng = np.random.default_rng(3)
    base = rng.uniform(-0.5, 0.5, size=(400, 3)).astype(np.float32)
    moved = base.copy()
    moved[11, 2] += 0.01
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_round_trip_positions(base, moved, DIAGONAL)
    assert exc.value.evidence["positions_only_in_source"] == 1
    assert exc.value.evidence["positions_only_in_roundtrip"] == 1
    assert exc.value.evidence["max_deviation"] > 0.009


def test_round_trip_tolerates_a_last_bit_difference_the_format_is_entitled_to():
    """float32 is glTF's storage precision. Firing on one ULP would fire on correct exports."""
    rng = np.random.default_rng(3)
    base = rng.uniform(-0.5, 0.5, size=(400, 3)).astype(np.float32)
    nudged = base.copy()
    nudged[5] = np.nextafter(nudged[5], np.float32(1.0))
    ev = rig_gates.gate_p_round_trip_positions(base, nudged, DIAGONAL)
    assert ev["positions_only_in_source"] == 1
    assert ev["max_deviation"] < ev["threshold"]


def test_round_trip_fires_on_a_degenerate_diagonal():
    a = np.zeros((10, 3), dtype=np.float32)
    with pytest.raises(GatePRestPose,
                       match=r"\[P\] bbox diagonal is 0\.0; no threshold can be derived"):
        rig_gates.gate_p_round_trip_positions(a, a, 0.0)


# --- W6 amend: Gate D's verdict says only what was checked (F-2c39d08d) --------------


def test_gate_d_refuses_two_fingerprints_with_no_bones_at_all():
    """Measured 2026-09-03: gate_d_determinism(rig_fingerprint({}, {}, 0),
    rig_fingerprint({}, {}, 0), 1.0) returned "two builds agree on bones, hierarchy and
    weights" with n_bones_a == n_bones_b == 0. gate_p_rest_pose on the same page already
    raises on an empty vertex array."""
    empty = rig_gates.rig_fingerprint({}, {}, 0)
    with pytest.raises(GateDDeterminism) as exc:
        rig_gates.gate_d_determinism(empty, rig_gates.rig_fingerprint({}, {}, 0), 1.0)
    assert "ZERO bones" in str(exc.value)
    assert exc.value.evidence["n_bones_a"] == 0


def test_gate_d_does_not_claim_weights_agree_when_neither_side_carries_any():
    """The skeleton-only route: rig_character.build_pass initialises weights = {} and
    only fills it inside `if bind:`, and that route calls build_pass(..., bind=False)
    twice and hands both fingerprints straight to this gate. The per-vertex comparison
    the docstring names as part of the contract then examines nothing."""
    bones = {b.name: {"head": [0.0, 0.0, float(i)], "tail": [0.0, 0.0, float(i) + 1],
                      "roll": 0.0, "parent": b.parent, "use_deform": b.deform}
             for i, b in enumerate(sitelist.BONES)}
    a = rig_gates.rig_fingerprint(bones, {}, 0)
    b = rig_gates.rig_fingerprint(dict(bones), {}, 0)
    ev = rig_gates.gate_d_determinism(a, b, DIAGONAL)
    assert "weights NOT COMPARED" in ev["verdict"]
    assert "agree on bones and hierarchy" in ev["verdict"]
    assert ev["n_weight_groups_compared"] == 0


def test_gate_d_still_claims_weights_when_it_actually_compared_some():
    ev = rig_gates.gate_d_determinism(_fp(), _fp(), DIAGONAL)
    assert ev["verdict"] == "two builds agree on bones, hierarchy and weights"
    assert ev["n_weight_groups_compared"] > 0


# --- W8 amend: Gate P's probe may not report a pass over a population it never read
# --- (F-ee3a9228), and no rig gate takes a tolerance from its caller (F-7c74c1ec).

import inspect  # noqa: E402  (placed with the block it serves)


def _ten_odd_positions():
    """Ten source positions, a round trip in which every one of them differs, and the
    LAST one in the gate's own sort order moved 50.0 units.

    The gate compares structured float32 records through `np.setdiff1d`, which returns
    them sorted, and the truncation keeps the FIRST `max_probe` of that order — so a
    deviation parked at the end is exactly what a truncated probe cannot see."""
    base = np.array([[float(i), 0.0, 0.0] for i in range(10)], dtype=np.float32)
    moved = base + np.float32(0.5)          # every position differs
    moved[-1, 0] += np.float32(50.0)        # the worst one, last in sort order
    return base, moved


def test_round_trip_refuses_a_probe_it_could_not_finish_instead_of_passing_it():
    """The whole population, or a refusal — never a pass verdict computed over a prefix.

    Measured 2026-09-04 before the fix: with `max_probe=3` this call returned
    `verdict='positions agree within 0.000100000'`, `max_deviation=9.99e-07`,
    `positions_only_in_source=10`, `probe_truncated_at=3` — while the position moved
    50.0 units sat outside the probe window and was never measured.
    `tools/rig_character.py:881` calls this clause on a subject whose own docstring
    records 149,643 unique positions, so the truncated branch is reachable in production
    and its verdict was 'positions agree'."""
    base, moved = _ten_odd_positions()
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_round_trip_positions(base, moved, DIAGONAL, max_probe=3)
    ev = exc.value.evidence
    assert ev["probe_truncated_at"] == 3
    # CORRECTED IN PLACE, wave 28 (F-594c5a7a). `probe_population` used to be written ONLY
    # on this refusal branch and meant "this direction's odd positions" (10). It is now
    # written above the loop on EVERY path — the walk's whole population, both directions
    # (20) — so a receipt from a run that COMPLETED also says how much was measured; this
    # branch's own per-side count kept its meaning under `probe_population_this_side`.
    assert ev["probe_population_this_side"] == 10
    assert ev["probe_population"] == 20
    assert ev["probe_unexamined"] == 7
    assert "verdict" not in ev
    assert "agree" not in str(exc.value)


def test_round_trip_still_measures_the_whole_population_when_it_fits():
    """The other half: the refusal is about the probe window, not about odd positions.
    Under the default window these same ten are measured and the 50.0 outlier fires the
    ordinary deviation clause — so the new refusal has not swallowed the old one."""
    base, moved = _ten_odd_positions()
    with pytest.raises(GatePRestPose) as exc:
        rig_gates.gate_p_round_trip_positions(base, moved, DIAGONAL)
    ev = exc.value.evidence
    assert "probe_truncated_at" not in ev
    assert ev["max_deviation"] > 49.0
    assert "moved the surface" in str(exc.value)


def test_gate_p_takes_no_tolerance_argument():
    """The structural half, mirroring `test_g4_takes_no_tolerance_argument`. A number a
    gate compares against may not arrive from the caller: measured 2026-09-04,
    `gate_p_rest_pose(a, collapsed, 1.0, epsilon_frac=1e9)` returned
    verdict='rest pose preserved' on a mesh with a vertex 1.0 from where it started."""
    assert list(inspect.signature(rig_gates.gate_p_rest_pose).parameters) == [
        "source_world", "bound_world", "bbox_diagonal"]
    assert list(inspect.signature(rig_gates.gate_p_evaluation_is_live).parameters) == [
        "rest_world", "probe_world", "bbox_diagonal"]
    params = inspect.signature(rig_gates.gate_p_round_trip_positions).parameters
    assert list(params) == ["source", "roundtrip", "bbox_diagonal", "max_probe",
                            "progress"]
    # `max_probe` survives because it is no longer a threshold a caller can widen past:
    # exceeding it REFUSES (the test above). It is keyword-only so a caller states it.
    assert params["max_probe"].kind is inspect.Parameter.KEYWORD_ONLY
    # CORRECTED IN PLACE, wave 28 (F-594c5a7a). `progress` JOINED the signature and this
    # census is about numbers a gate COMPARES AGAINST, not about arity: it is a callback,
    # keyword-only, defaults to None, and no clause reads it — the verdict is identical
    # with and without one (asserted in `test_amend_w28_core_gates.py`). The list is
    # corrected rather than the assertion loosened, so the next parameter still has to
    # justify itself here.
    assert params["progress"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["progress"].default is None


def test_gate_d_takes_no_tolerance_argument():
    """Measured 2026-09-04: `gate_d_determinism(fa, fb, 1.0, length_frac=1e9,
    weight_tol=1e9, angle_tol=1e9)` returned 'two builds agree on bones, hierarchy and
    weights' on a rig whose bone tail had moved 4.0 and whose weights went 0 -> 1."""
    assert list(inspect.signature(rig_gates.gate_d_determinism).parameters) == [
        "a", "b", "bbox_diagonal"]


def test_no_rig_gate_can_be_widened_by_a_keyword_the_caller_supplies():
    """The behavioural half of the two pins above, derived rather than typed: every
    public `gate_*` in `rig_gates` is walked and its threshold-shaped parameter names
    are asserted absent, so a gate added later joins this check automatically."""
    banned = {"epsilon_frac", "length_frac", "weight_tol", "angle_tol", "min_frac",
              "tolerance", "tol", "threshold"}
    gates_here = {name: fn for name, fn in vars(rig_gates).items()
                  if name.startswith("gate_") and inspect.isfunction(fn)}
    assert set(gates_here) == {"gate_n_names", "gate_p_rest_pose",
                               "gate_p_round_trip_positions",
                               "gate_p_evaluation_is_live", "gate_d_determinism"}
    offenders = {name: sorted(banned & set(inspect.signature(fn).parameters))
                 for name, fn in gates_here.items()
                 if banned & set(inspect.signature(fn).parameters)}
    assert not offenders, offenders


# --- W10 amend: every Gate P clause carries the two input guards (F-51235687) ---------


def _gate_p_clauses():
    """The Gate P clause population, DERIVED rather than typed.

    **The node this census keys on is `rig_gates`' own function namespace** — the object a
    fourth clause is added to — walked with `inspect.isfunction` over `vars(rig_gates)` and
    filtered on the `gate_p_` prefix the module names its clauses with. It is not
    `os.listdir`, not a substring in source, and not a tuple in this file: a clause added
    to the module joins this population on the next collection, which is the direction the
    finding names ("asserted over all three Gate P clauses together so a fourth clause
    cannot be added without them").
    """
    return {name: fn for name, fn in vars(rig_gates).items()
            if name.startswith("gate_p_") and inspect.isfunction(fn)}


GATE_P_CLAUSES_TODAY = {"gate_p_rest_pose", "gate_p_round_trip_positions",
                        "gate_p_evaluation_is_live"}


def test_the_gate_p_clause_population_is_the_three_measured_today():
    """Size and membership, so a new clause fails loudly here before the property tests
    below silently stop covering it."""
    assert set(_gate_p_clauses()) == GATE_P_CLAUSES_TODAY
    assert len(_gate_p_clauses()) == 3


def _refuses_an_empty_pair(fn):
    """Does this clause refuse `(0, 3)` by name, as `GatePRestPose`?"""
    try:
        fn(np.zeros((0, 3)), np.zeros((0, 3)), 1.0)
    except GatePRestPose:
        return True
    except Exception:
        return False
    return False


def test_a_fourth_gate_p_clause_is_seen_by_this_census(monkeypatch):
    """The census's RED direction, by mutation: a clause added to the node this census
    keys on joins the population, and a clause without the guards is the one member the
    property below does not hold for. Before the fix this same walk named
    `gate_p_evaluation_is_live` and `gate_p_round_trip_positions`."""
    def gate_p_fourth_clause(a, b, bbox_diagonal):        # no guards at all
        return {"verdict": "green"}

    monkeypatch.setattr(rig_gates, "gate_p_fourth_clause", gate_p_fourth_clause,
                        raising=False)
    population = _gate_p_clauses()
    assert set(population) == GATE_P_CLAUSES_TODAY | {"gate_p_fourth_clause"}
    unguarded = sorted(n for n, fn in population.items()
                       if not _refuses_an_empty_pair(fn))
    assert unguarded == ["gate_p_fourth_clause"], unguarded


@pytest.mark.parametrize("clause", sorted(GATE_P_CLAUSES_TODAY))
def test_every_gate_p_clause_refuses_an_empty_vertex_array_by_name(clause):
    """Measured 2026-09-04: `gate_p_evaluation_is_live(zeros((0,3)), zeros((0,3)), 1.0)`
    raised a bare `ValueError: zero-size array to reduction operation maximum which has no
    identity` out of `float(d.max())`, and `gate_p_round_trip_positions` on the same input
    returned a green verdict. A ValueError is not an `ArmatureError`, so the halt
    contract's exit-2 branch and the `STAGE_RENDER_HALT` receipt line every census reads
    are bypassed (CORRECTED wave 14: this named `GATE_FAILURE` / `GATE_EVIDENCE`, two
    lines the handler no longer prints). `gate_p_rest_pose` — the clause `rig_character.py:666`
    calls two lines AFTER the liveness clause at :664 — already refused it by name."""
    empty = np.zeros((0, 3), dtype=np.float64)
    with pytest.raises(GatePRestPose, match=r"non-empty \(N, 3\) vertex array"):
        _gate_p_clauses()[clause](empty, empty, 1.0)


@pytest.mark.parametrize("clause", sorted(GATE_P_CLAUSES_TODAY))
def test_every_gate_p_clause_refuses_a_degenerate_bbox_diagonal(clause):
    """The second guard, and the andon-inverting one: with `bbox_diagonal == 0` the
    liveness floor is `min_frac * 0.0 == 0.0`, so `d.max() <= threshold` is False for any
    non-zero float noise and the clause returned 'the deform is live' on a probe that
    measured nothing — which is what its own docstring says a floor of 0 would do."""
    a = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64)
    b = a + 1e-3
    with pytest.raises(GatePRestPose, match=r"bbox diagonal is 0"):
        _gate_p_clauses()[clause](a, b, 0.0)


def test_the_liveness_clause_still_reads_a_live_deform_and_still_fires_on_a_dead_one():
    """The guards are guards, not a new refusal: the clause's own two verdicts are
    unchanged on well-formed input."""
    a = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64)
    ev = rig_gates.gate_p_evaluation_is_live(a, a + 0.5, DIAGONAL)
    assert ev["verdict"].startswith("the deform is live")
    with pytest.raises(GatePRestPose, match=r"did not move when a bone was posed"):
        rig_gates.gate_p_evaluation_is_live(a, a.copy(), DIAGONAL)


def test_round_trip_positions_refuses_matching_non_finite_coordinates():
    """F-6ff4777d: identical +inf/-inf/nan vertex coordinates must refuse instead of passing setdiff1d."""
    for bad in (float("inf"), float("-inf"), float("nan")):
        verts = np.array([[0.0, 0.0, 0.0], [bad, 1.0, 2.0]], dtype=np.float32)
        with pytest.raises(GatePRestPose) as exc:
            rig_gates.gate_p_round_trip_positions(verts, verts.copy(), DIAGONAL)
        assert exc.value.evidence["clause"] == "value_not_finite"
