"""The assembly graph: frames in, one VIDEO out, and nothing that costs a partner credit.

No bpy. S03 Task C builds the chain the halt ruling (R2) proposed as the rescue for a route
whose video slot has no loader:

    uploaded PNG frames -> BatchImagesNode -> CreateVideo(fps) -> SaveVideo

Every node in it is `api_node: false` — re-measured with `get_node` 2026-08-13 — so it
executes as ordinary workflow compute and spends no partner credits. This module is where
that claim is made checkable instead of asserted.

--------------------------------------------------------------------------------
Why the class allowlist is the andon, and the name pattern is only its second clause

The halt this graph runs under is "any partner-credit estimate above 0". `estimate_credits`
is the empirical instrument for that and it is called before submission — but it is a
*remote* answer about a graph that has already been built, and the thing worth preventing is
building a graph that could cost anything at all.

The obvious check — refuse class names that look like API nodes — is weak, and it is worth
writing down why rather than shipping it as though it were strong. Comfy's paid classes are
not uniformly named: `Wan2ReferenceVideoApi` ends in `Api`, and plenty of partner nodes do
not end in anything in particular. A pattern check therefore has unknown recall, and a gate
with unknown recall reads as protection while providing an unknown amount of it.

So the binding clause is an **allowlist**: this graph may contain these four classes and
nothing else. That has perfect recall by construction — a partner node cannot be in the
allowlist without somebody putting it there in a diff — and it cannot be tuned by anyone who
does not like the result. The name pattern rides along as an independent second clause,
because the two fail differently: the allowlist catches an unexpected class, and the pattern
catches somebody widening the allowlist without reading what they widened it to.

--------------------------------------------------------------------------------
Audio mux stance (F-2ad2d7cf) — route disclosure

`ALLOWED_CLASSES` is LoadImage / BatchImagesNode / CreateVideo / SaveVideo. No free
in-graph audio mux class has been measured `api_node: false` with `get_node`, so this
module does **not** widen the allowlist for dialogue or score. Movie-scope assembly that
needs audio muxes **out of band** after the free silent-VIDEO path — ffmpeg (or equivalent)
against the SaveVideo receipt — and the receipt stays split on purpose until a free mux
node is measured and landed in the same deliberate diff as its `MEASURED_FREE_CLASSES`
receipt plus `gate_batch_topology` optional-audio clauses. Widening without that
measurement is refused by construction (`OPTIONAL_AUDIO_CLASSES` is empty).

--------------------------------------------------------------------------------
Why the batch topology gets its own gate

`GateBBatching` already exists for the quantity that moves when `BatchImagesNode`'s auto-grow
list mis-binds — but it is measured on the batch as SAVED OFF the node at run time, which
needs a submission. This one is structural and runs before any submission: `n` dotted slot
keys, each bound to a distinct `LoadImage`. E02 measured the failure mode it exists for and
docs/engineering-rules.md#served-templates-and-gate-route records the receipt: a bare `images` list VALIDATED under `dry_run` with zero
warnings and was refused only by a real submission. A `dry_run` PASS does not prove link
sanity, so the link topology is checked in code.
"""

import datetime
import numbers

from . import route_gates
from .errors import GateFailure
from .parts import narrowed


def _is_bad_int(value):
    return (isinstance(value, bool)
            or type(value).__name__ == "bool_"
            or not isinstance(value, numbers.Integral))


def _require_assembly_graph(graph, where):
    if not isinstance(graph, dict):
        raise AssemblyGate(
            f"{where}: graph must be a dict mapping node id to node dict, got "
            f"{type(graph).__name__}",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "assembly_graph_unreadable",
             "where": where, "got_type": type(graph).__name__})
    bad = [str(nid) for nid, node in graph.items() if not isinstance(node, dict)]
    if bad:
        raise AssemblyGate(
            f"{where}: graph node(s) {bad!r} must be dicts, not non-dict values",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "assembly_graph_unreadable_nodes",
             "where": where, "bad_nodes": bad})


def _require_cascade_graph(graph, where):
    if not isinstance(graph, dict):
        raise CascadeGate(
            f"{where}: graph must be a dict mapping node id to node dict, got "
            f"{type(graph).__name__}",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_graph_unreadable",
             "where": where, "got_type": type(graph).__name__})
    bad = [str(nid) for nid, node in graph.items() if not isinstance(node, dict)]
    if bad:
        raise CascadeGate(
            f"{where}: graph node(s) {bad!r} must be dicts, not non-dict values",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_graph_unreadable_nodes",
             "where": where, "bad_nodes": bad})


class AssemblyGate(GateFailure):
    """The assembly graph is not the free, four-class chain it is supposed to be."""

    gate = "ASSEMBLY"


class CascadeGate(AssemblyGate):
    """Gate CASCADE — the cascade's own andons, under the id the receipt already used.

    F-fb4fc1c0: `gate_slot_ceiling` and `gate_cascade_topology` both set
    `ev["gate"] = "CASCADE"` and both raised `AssemblyGate`, whose class attribute is
    `gate = "ASSEMBLY"`. Measured 2026-09-04: `gate_slot_ceiling({}, cap=99)` raised with
    `.gate == "ASSEMBLY"`, `evidence["gate"] == "CASCADE"`, and `str(exc)` beginning
    `[ASSEMBLY]`. `stage_render.py` prints `exc.gate`, and the builders key the same
    evidence as `CASCADE_ceiling` / `CASCADE_topology`, so the record disagreed with
    itself about which andon pulled. Subclassing keeps every existing
    `except AssemblyGate` / `pytest.raises(AssemblyGate)` site catching these.
    """

    gate = "CASCADE"


#: The only classes this graph may contain. Every one re-measured `api_node: false` with
#: `get_node` on 2026-08-13. Widening this list is a deliberate diff, which is the point.
ALLOWED_CLASSES = ("LoadImage", "BatchImagesNode", "CreateVideo", "SaveVideo")

#: Free audio-mux classes admitted into the assembly graph. Empty until a candidate is
#: measured `api_node: false` with `get_node` and recorded in `MEASURED_FREE_CLASSES` in
#: the same diff (F-2ad2d7cf). A non-empty value here without a matching measurement
#: receipt is what `gate_no_paid_nodes` exists to refuse.
OPTIONAL_AUDIO_CLASSES = ()

#: Product stance for movie-scope audio until OPTIONAL_AUDIO_CLASSES is non-empty.
AUDIO_MUX_STANCE = {
    "in_graph_audio": False,
    "reason": ("no free mux node measured api_node:false; ALLOWED_CLASSES stays "
               "image->batch->CreateVideo->SaveVideo"),
    "product": "out_of_band_mux",
    "how": ("mux dialogue/score onto the SaveVideo output with a local tool after the "
            "free silent assembly path; do not widen ALLOWED_CLASSES without a "
            "MEASURED_FREE_CLASSES receipt"),
    "optional_audio_classes": list(OPTIONAL_AUDIO_CLASSES),
    "disclosure": ("assembly route emits silent VIDEO only; audio is out-of-band until "
                   "a free mux class is measured and allowlisted by deliberate diff"),
}

#: Substrings that mark a class as a paid partner node. The WEAK clause — see the module
#: docstring: its recall is unknown, and it is here to catch a careless widening of the
#: allowlist, never to be the thing standing between this graph and a credit.
API_MARKERS = ("api", "partner")

#: The MEASUREMENT behind `ALLOWED_CLASSES`, written down as data rather than as a
#: sentence in a docstring (F-594e1792, wave 14). The module has always claimed "every
#: one re-measured `api_node: false` with `get_node` on 2026-08-13"; this is that claim
#: in a form a clause can read. It is not a second copy of the allowlist: the allowlist
#: is a set of names, and this is a per-class receipt — what was measured, with what,
#: and when. `gate_no_paid_nodes` refuses a class the graph carries that has no receipt
#: here, which is the one direction `parts.narrowed` leaves open (a deliberate diff to
#: `ALLOWED_CLASSES` itself, which the wave-12 docstring names as the licence clause's
#: reason for existing and which that clause could not in fact see — see the gate).
#:
#: Adding a class to `ALLOWED_CLASSES` therefore costs a `get_node` measurement recorded
#: here, in the same diff, and typing a receipt for a node nobody measured is a
#: deliberate false statement rather than an omission. That is the honest ceiling of
#: what a local gate can rule on: this module cannot call Comfy.
MEASURED_FREE_CLASSES = {
    "LoadImage": {"api_node": False, "measured_with": "get_node",
                  "measured_on": "2026-08-13"},
    "BatchImagesNode": {"api_node": False, "measured_with": "get_node",
                        "measured_on": "2026-08-13"},
    "CreateVideo": {"api_node": False, "measured_with": "get_node",
                    "measured_on": "2026-08-13"},
    "SaveVideo": {"api_node": False, "measured_with": "get_node",
                  "measured_on": "2026-08-13"},
}


#: The window a recorded `api_node: false` reading stays CURRENT for, in days. The same
#: number `docs/license-map.md` rows age at under docs/engineering-rules.md#licence-gate ("entries older than 90 days
#: are advisory until re-fetched"), for the same reason: a partner tier can reclassify a
#: node, and a measurement is a statement about the day it was taken.
MEASUREMENT_WINDOW_DAYS = 90


def measurement_age_days(record, today=None):
    """`(age_in_days, raw_value)` for one `MEASURED_FREE_CLASSES` receipt.

    The age is `None` for a receipt whose `measured_on` is absent or is not an ISO date —
    the two shapes that make the age unreadable. The caller refuses on those; nothing here
    decides.

    F-1f5282d5 (wave 16), the coordinator's dating seed. Nothing read `measured_on` at all:
    grep over `tools/` and `tests/` found it in one place, an assertion on truthiness, so
    `'yesterday'` satisfied the only clause that mentioned it. The four live entries are
    dated 2026-08-13 and were 22 days old when this was written, so the defect was the
    shape and not a live escape — but a receipt table with no ageing clause is a licence
    map with no fetch date.

    **The age is SIGNED and the clock had no floor** (F-47db9eff, wave 18). The staleness
    test is `a > MEASUREMENT_WINDOW_DAYS`, which a negative age can never satisfy, so the
    one direction a hand-typed date can go wrong without bound is the direction the clause
    did not bound. Measured on the wave-18 base: a receipt dated `'2126-08-13'` — a single
    transposed leading digit on the year the four live entries already carry — yields
    `(-36502, '2126-08-13')`, and `gate_no_paid_nodes` RETURNED the verdict "…oldest
    reading **-36502 day(s) old, all within the 90-day window**". A receipt dated in the
    future is permanently current, and the gate says so, in the ageing clause added one
    wave ago. The sign stays here — this function measures and does not decide — and
    `measurement_is_dated_in_the_future` below is the reading the gate refuses on.
    """
    raw = None if record is None else record.get("measured_on")
    if not isinstance(raw, str):
        return None, raw
    try:
        when = datetime.date.fromisoformat(raw)
    except ValueError:
        return None, raw
    on = datetime.date.today() if today is None else today
    return (on - when).days, raw


def measurement_is_dated_in_the_future(record, today=None):
    """Is this receipt's `measured_on` after `today`? `False` when it cannot be aged.

    The clause `gate_no_paid_nodes` refuses on, named so a halt record can carry it:
    `measurement_dated_in_the_future`, beside `class_with_an_unreadable_measurement_date`.
    A receipt that cannot be aged and a receipt aged from the wrong side of today are the
    same defect — a reading whose date is not a statement about a day anybody measured on.

    Zero is legal: a receipt taken today is current, and a gate that refused it would
    refuse the very diff that takes the `get_node` measurement.
    """
    age, _raw = measurement_age_days(record, today=today)
    return age is not None and age < 0


def gate_no_paid_nodes(graph, allowed=None):
    """Gate ASSEMBLY - ANDON - nothing in this graph can bill a partner credit.

    Seven clauses now, and the evidence shows every one of them ran, against the
    population each one could have failed on:

    * a vacuity guard — an empty graph is refused rather than certified;
    * the allowlist, which may only be NARROWED by a caller (`parts.narrowed`);
    * the allowlist membership check, which binds;
    * a **licence** second opinion: every class name is read against the same
      `route_gates` tables the licence clause reads, and a class the licence map has ruled
      BANNED or EXCLUDED is refused even when the allowlist names it. Its recall is
      stated, not implied — see below;
    * the **measurement** clause: every class in the graph carries a receipt in
      `MEASURED_FREE_CLASSES` whose recorded `api_node` value READS `False`, or it is
      refused — the VALUE, never the presence of the key (F-1f5282d5);
    * the **dating** clause: that receipt's `measured_on` parses as an ISO date, so the
      reading can be aged. Past `MEASUREMENT_WINDOW_DAYS` it is reported ADVISORY in the
      verdict and on `measurement_is_advisory`, the way `docs/license-map.md` rows age;
    * the **floor** on that clock (F-47db9eff, wave 18): a receipt dated in the FUTURE is
      refused by name. The staleness test is `age > MEASUREMENT_WINDOW_DAYS` and a
      negative age can never satisfy it, so before this clause a receipt dated
      `'2126-08-13'` — one transposed digit on the year the four live entries carry — was
      permanently current AND the verdict said "oldest reading -36502 day(s) old, all
      within the 90-day window".

    A node carrying **no** `class_type` is refused before anything is sorted. It used to
    contribute `None` to the class set, and `sorted()` then raised `TypeError: '<' not
    supported between instances of 'str' and 'NoneType'` - so the failure path was broken
    in exactly one class of malformed graph, and the caller got an untyped error with no
    gate id and no evidence where the andon belonged. `parts.py::joint_planes` records the
    identical defect being caught by its own test.

    **What changed and why** (F-5a810b95, wave 12). `allowed` was a plain keyword with no
    tightening guard — the fourth site of the family closed three times in wave 10
    (`parts.gate_rigid_arrival`/`gate_parts_determinism`, `gate_slot_ceiling`,
    `resample.require_rotation`, `lift_solve.gate_round_trip`) and **the only one of the
    family that guards spend**. The docstring called the name-pattern clause "a second
    opinion on the allowlist itself" and "the moment to look" when the allowlist is
    widened, but it was `any(m in c.lower() for m in ("api", "partner"))` — a two-word
    substring match, and no real Comfy partner class name (Kling, Luma, Minimax, Veo,
    Ideogram, Recraft, Pixverse, Runway, Moonvalley, Gemini, Dalle) contains either word.
    Measured 2026-09-04: `gate_no_paid_nodes({'1': {'class_type': 'KlingVideoNode'}})`
    raises on the default allowlist, and the same graph with
    `allowed=ALLOWED_CLASSES + ('KlingVideoNode',)` RETURNED the full success verdict "1
    node(s) across 1 class(es), all named by the allowlist and none reading as a partner
    class" — the second opinion silent because the widening it was written to catch does
    not contain its two words. Both production call sites take the default today
    (`tools/build_assembly_payload.py::build_and_write`,
    `tools/build_cascade_payload.py::build_and_write`, measured by grep 2026-09-04), so this
    was the SHAPE and not a live escape.

    Measured in the same call: `gate_no_paid_nodes({})` returned "PASS — 0 node(s) across 0
    class(es), all named by the allowlist" — no vacuity guard, while its two siblings in
    this module got theirs at wave 10 (`gate_cascade_topology`, and
    `parts.gate_parts_determinism`).

    `allowed=None` means "the module's", the same spelling `parts.tightened`'s callers use.
    The name-pattern markers are kept in the evidence as a reported diagnostic — they are
    cheap and they cost nothing — but they are no longer the clause that is claimed to
    stand between this graph and a credit.

    **The replacement clause had the same recall as the clause it replaced: zero**
    (F-594e1792, wave 14). The licence second opinion reads every class through
    `route_gates.rulings_for_class`, and `RULED_COMPONENTS` carries 15 class patterns
    across 11 rows every one of which is a LoRA or a preprocessor tier (lightx2v,
    causvid, openpose, dwpose, technically_color, smartphonesnapshot,
    candid_photography, 80s_fantasy, instareal, instagirl, vintage_film_grain). The
    licence map has no partner-node row at all. Measured 2026-09-04:
    `rulings_for_class` returns ZERO hits for all fifteen real Comfy partner class names
    tried (Kling, Luma, Minimax, Veo, Ideogram, Recraft, Pixverse, Runway, Moonvalley,
    Gemini, OpenAIDalle3, Stability, FluxPro, Pika, Vidu), so the second opinion can fire
    only on a banned preprocessor or LoRA class — which `route_gates.verify` already
    refuses on its own path — and never on a paid node, which is the class of thing this
    gate exists for. Measured end to end in the exact scenario the paragraph above names
    as the clause's reason for existing: with `ALLOWED_CLASSES` widened by
    ('KlingVideoNode',), `gate_no_paid_nodes({'1': {'class_type': 'KlingVideoNode'}})`
    RETURNED with `licence_rulings: {}` and the verdict "1 node(s) across 1 class(es),
    all named by the allowlist, none reading as a partner class, and 0 carrying a
    licence-map ruling (none BANNED/EXCLUDED)".

    Two corrections, and the first is the one that mattered. **The verdict named two
    licence properties nothing measured** — this repo's most expensive defect class,
    reintroduced by the commit that closed it, on the last free-chain gate before an
    assembly payload is submitted. `0 carrying a licence-map ruling (none
    BANNED/EXCLUDED)` reads as a clearance and means "the map has never heard of this
    class". It now says `0 of N class(es) are known to the licence map` and the evidence
    carries `classes_unknown_to_the_licence_map` by name.

    **And the clause got a population it can rule on**: `MEASURED_FREE_CLASSES` above.
    A class the graph carries that has no recorded `api_node: false` measurement is
    refused, whatever an allowlist names. That is not the licence map's job and it is not
    a name pattern; it is the module's own claim, made checkable. Its recall on the
    falsifying population is total — none of the fifteen partner class names carries a
    receipt, so every one of them is refused the moment a diff widens `ALLOWED_CLASSES`
    to admit it. The licence second opinion stays, ahead of it, with the recall it
    actually has (a BANNED or EXCLUDED preprocessor or LoRA class), and the verdict now
    says which population each clause ran against.
    """
    _require_assembly_graph(graph, "gate_no_paid_nodes")
    ev = {"gate": "ASSEMBLY", "andon": "AssemblyGate",
          "n_nodes": len(graph), "module_allowed": list(ALLOWED_CLASSES)}
    allowed = narrowed("allowed", allowed, ALLOWED_CLASSES, AssemblyGate, ev)

    if not graph:
        ev["clause"] = "empty_graph"
        raise AssemblyGate(
            "the graph is empty, so there is nothing to clear. A gate that certifies "
            "zero nodes as free reports its strongest verdict on its weakest input, and "
            "the caller reads it as a licence clause that ran", ev)

    unnamed = sorted(str(nid) for nid, n in graph.items() if n.get("class_type") is None)
    classes = sorted(c for c in {n.get("class_type") for n in graph.values()}
                     if c is not None)
    ev.update({"classes": classes, "allowed": list(allowed),
               "nodes_without_class_type": unnamed})

    if unnamed:
        ev["clause"] = "node_without_a_class_type"
        raise AssemblyGate(
            f"node(s) {unnamed} carry no `class_type`, so what they would execute is "
            f"unknown and the allowlist cannot name them. A graph this gate cannot read is "
            f"not a graph this gate can clear", ev)

    # The second opinion, measured rather than spelled, and it runs BEFORE the allowlist
    # membership clause on purpose: after it, every remaining class is one of the module's
    # four and the licence tables have nothing to say about any of them, so the clause
    # would be a check that cannot fire. Placed here it is reachable from both directions
    # the finding names — a graph carrying a ruled class (diagnosed by its licence ruling
    # rather than by the generic "not in the allowlist"), and a widening of the module
    # constant itself, which is the only widening the narrowing guard still permits.
    ruled = {}
    refused = []
    for c in classes:
        hits = route_gates.rulings_for_class(c)
        if hits:
            ruled[c] = {"verdict": hits[0].get("verdict"),
                        "licence": hits[0].get("licence"),
                        "matched_on": hits[0].get("matched_on")}
            if hits[0].get("verdict") in ("BANNED", "EXCLUDED"):
                refused.append(c)
    ev["licence_rulings"] = ruled
    ev["licence_refused"] = refused
    ev["n_classes_ruled_by_the_licence_map"] = len(ruled)
    ev["classes_unknown_to_the_licence_map"] = [c for c in classes if c not in ruled]
    if refused:
        ev["clause"] = "licence_map_ruling"
        raise AssemblyGate(
            f"the licence map rules {refused} "
            f"{[ruled[c]['verdict'] for c in refused]}, and a class the map has ruled is "
            f"refused whatever an allowlist names. This is the second opinion on the "
            f"allowlist: the substring match it replaces looked for the words 'api' and "
            f"'partner', which no real partner class name carries", ev)

    unexpected = [c for c in classes if c not in allowed]
    if unexpected:
        ev["clause"] = "class_not_named_by_the_allowlist"
        raise AssemblyGate(
            f"the assembly graph contains {unexpected}, which the allowlist does not name. "
            "This chain is supposed to cost nothing, and the way that is guaranteed is by "
            "the graph containing only classes measured `api_node: false` - not by hoping "
            "an unfamiliar class is free", ev)

    # The clause with real recall on the population the licence second opinion cannot
    # see: a class in this graph that carries no recorded `api_node: false` measurement.
    # It runs on the classes the allowlist just admitted, which is exactly the direction
    # `parts.narrowed` leaves open — a diff to the module constant itself.
    #
    # **It reads the recorded VALUE, never the presence of the key** (F-1f5282d5, wave
    # 16). This was `[c for c in classes if c not in MEASURED_FREE_CLASSES]` — a
    # membership test — while the refusal message and the verdict both said "a recorded
    # api_node: false measurement". Measured 2026-09-04 with `ALLOWED_CLASSES` widened by
    # ('KlingVideoNode',), the one widening `parts.narrowed` still permits and the one the
    # docstring above names as the clause's reason for existing: with the receipt
    # `{'api_node': True, 'measured_with': 'get_node', 'measured_on': '2026-08-13'}` the
    # gate RETURNED "1 node(s) across 1 class(es), all named by the allowlist, all 1
    # carrying a recorded api_node: false measurement..."; with the receipt `{}` it
    # returned the identical sentence. A receipt recording the class as a PAID node
    # cleared the gate that exists to keep paid nodes out — the last free-chain clause
    # before an assembly or cascade payload is written, and this repo's named
    # most-expensive defect class (a verdict stating a licence property nothing read),
    # reintroduced one wave after F-594e1792 closed it on this same function.
    #
    # Three readings now, and each is refused by name: no receipt at all; a receipt whose
    # `api_node` is anything other than the boolean `False`; and a receipt whose
    # `measured_on` cannot be read as a date, because a receipt that cannot be aged is a
    # licence-map row with no fetch date.
    unmeasured, measured_as_paid, undateable, ages = [], {}, {}, {}
    future = {}
    for c in classes:
        rec = MEASURED_FREE_CLASSES.get(c)
        if rec is None:
            unmeasured.append(c)
            continue
        if rec.get("api_node") is not False:
            measured_as_paid[c] = repr(rec.get("api_node"))
            continue
        age, raw = measurement_age_days(rec)
        if age is None:
            undateable[c] = repr(raw)
        elif age < 0:
            # F-47db9eff. The ageing clock's floor. A negative age can never satisfy
            # `a > MEASUREMENT_WINDOW_DAYS`, so a future-dated receipt was permanently
            # current AND said so in the verdict. It is partitioned out of `ages` so no
            # `oldest` / `stale` reading is computed from a number measured from the
            # wrong side of today.
            future[c] = age
        else:
            ages[c] = age
    ev["classes_without_a_free_measurement"] = unmeasured
    ev["classes_measured_as_paid"] = measured_as_paid
    ev["classes_with_an_unreadable_measurement_date"] = undateable
    ev["classes_measured_in_the_future"] = future
    ev["measurement_age_days"] = ages
    ev["measurement_window_days"] = MEASUREMENT_WINDOW_DAYS
    stale = sorted(c for c, a in ages.items() if a > MEASUREMENT_WINDOW_DAYS)
    ev["classes_whose_measurement_is_advisory"] = stale
    # F-47db9eff, the second half, decided contrastively. ADVISORY stays REPORTING-ONLY —
    # a stale receipt does not refuse, which is what `docs/license-map.md`'s own ageing
    # rule says ("advisory until re-fetched") — but the state had NO reader: grep over
    # `tools/` found zero hits for `classes_whose_measurement_is_advisory` outside this
    # module and its unit test, so the state that begins 2026-11-12 for all four live
    # entries existed only in a sentence nobody reads. It is a named boolean on the
    # returned record now, which is the cheapest reader a payload writer can key on.
    ev["measurement_is_advisory"] = bool(stale)
    ev["n_classes_with_a_free_measurement"] = len(ages)
    if unmeasured or measured_as_paid:
        ev["clause"] = "class_without_a_recorded_free_measurement"
        raise AssemblyGate(
            f"the graph carries {sorted(unmeasured) + sorted(measured_as_paid)}, which "
            f"MEASURED_FREE_CLASSES does not clear: "
            + (f"{sorted(unmeasured)} carry no receipt at all" if unmeasured else "")
            + ("; " if unmeasured and measured_as_paid else "")
            + (f"{sorted(measured_as_paid)} carry a receipt whose api_node reads "
               f"{sorted(measured_as_paid.values())}, which records the class as a PAID "
               f"node" if measured_as_paid else "")
            + ". The allowlist says somebody meant to permit the class; the measurement "
              "record says whether anybody checked what it costs AND whether the answer "
              "was no. A chain that is supposed to cost nothing is cleared by the second, "
              "not the first, and never by the mere existence of a row. Record the "
              "`get_node` measurement in the same diff that widens the allowlist", ev)
    if undateable:
        ev["clause"] = "class_with_an_unreadable_measurement_date"
        raise AssemblyGate(
            f"{sorted(undateable)} carry an `api_node: false` reading whose `measured_on` "
            f"is {sorted(undateable.values())}, which is not an ISO date. A measurement is "
            f"a statement about the day it was taken; a receipt that cannot be aged cannot "
            f"be told from one taken before the node's tier changed, and "
            f"`docs/license-map.md` rows age at {MEASUREMENT_WINDOW_DAYS} days for exactly "
            f"that reason", ev)
    if future:
        ev["clause"] = "measurement_dated_in_the_future"
        raise AssemblyGate(
            f"{sorted(future)} carry an `api_node: false` reading dated in the FUTURE "
            f"({sorted(future.values())} day(s) old). The staleness test is "
            f"`age > {MEASUREMENT_WINDOW_DAYS}`, which a negative age can never satisfy, "
            f"so such a receipt is permanently current and this gate's verdict says so — "
            f"a verdict stating a licence-adjacent property nothing measured, on the last "
            f"free-chain gate before an assembly or cascade payload is written. A receipt "
            f"that cannot be aged and a receipt aged from the wrong side of today are the "
            f"same defect: the date is not a statement about a day anybody measured on. "
            f"The reachability is the clause's own — `MEASURED_FREE_CLASSES` is hand-typed, "
            f"in the same diff that widens `ALLOWED_CLASSES`", ev)

    flagged = [c for c in allowed if any(m in c.lower() for m in API_MARKERS)]
    ev["name_pattern_flagged"] = flagged
    if flagged:
        ev["clause"] = "allowlist_name_pattern"
        raise AssemblyGate(
            f"the allowlist itself names {flagged}, which reads as a partner/API class. "
            "The allowlist is the binding clause, so widening it is the moment to look - "
            "this is that look", ev)

    # Every noun in this sentence names a clause that ran against a population that
    # could have failed it. `ruled` is reported as a COUNT OF WHAT THE MAP KNOWS, never
    # as "none BANNED/EXCLUDED" over an empty set (F-594e1792).
    oldest = max(ages.values()) if ages else None
    ev["verdict"] = (
        f"{len(graph)} node(s) across {len(classes)} class(es), all named by the "
        f"allowlist, all {len(ages)} carrying a receipt whose recorded api_node value "
        f"READS False"
        + ("" if oldest is None else
           (f" (oldest reading {oldest} day(s) old, {len(stale)} of them past the "
            f"{MEASUREMENT_WINDOW_DAYS}-day window and therefore ADVISORY: {stale})"
            if stale else
            f" (oldest reading {oldest} day(s) old, all within the "
            f"{MEASUREMENT_WINDOW_DAYS}-day window)"))
        + f", none reading as a partner class; "
        f"{len(ruled)} of {len(classes)} class(es) are known to the licence map"
        + (" and none of those is BANNED/EXCLUDED" if ruled else
           " (so the licence clause ruled on nothing here)"))
    return ev


def batch_slot_keys(n):
    """The dotted COMFY_AUTOGROW_V3 slot keys for an `n`-image batch."""
    if _is_bad_int(n) or int(n) < 0:
        raise AssemblyGate(
            f"batch_slot_keys n={n!r} must be a non-negative non-bool integer",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "batch_slot_count_invalid", "n": repr(n)})
    return [f"images.image{i}" for i in range(int(n))]


def _link(v):
    """A `[node_id, output_index]` link with its node id normalised to `str`, else None.

    Node ids arrive as `str` from a builder and as whatever a hand-written fixture used, so
    a raw `==` between two links can differ on type alone and report an ordering fault that
    is not one.
    """
    if isinstance(v, list) and len(v) == 2:
        return [str(v[0]), v[1]]
    return None


def _links_equal(got, want):
    """Do two links name the same node and output slot? Type-normalised, like `_link`.

    F-527b4284. `_link` exists precisely because "a raw `==` between two links can differ
    on type alone and report an ordering fault that is not one", and two of the seven link
    comparisons in this module went through it while five compared raw file values against
    `[str(x), 0]`. Measured on a 2-frame, group-size-1 cascade: with string node ids inside
    the links `gate_cascade_topology` PASSES; with the identical topology whose links carry
    INTEGER node ids it raises "the final batch's slots are [[10, 0], [11, 0]], not the
    group nodes in order [['10', 0], ['11', 0]] - the clip's frames would be assembled out
    of sequence", while the per-group slots (which do go through `_link`) pass on the same
    input. The direction is a false REFUSAL, so nothing is submitted wrong; the cost is a
    halt whose message misdescribes the graph, on the andon a builder is meant to trust
    before spending credits. All seven comparisons now read the same way.

    A missing or malformed link normalises to None and therefore never compares equal,
    which is the behaviour the raw `!=` already had for those cases.
    """
    a = _link(got)
    return a is not None and a == _link(want)


def _problem(problems, clause, detail):
    """Append one `{clause, detail}` record to a topology gate's problem list.

    F-8d0e4cf1, wave 18. `gate_batch_topology` and `gate_cascade_topology` accumulate up to
    eight and eleven structurally different failures respectively and then raise ONE prose
    string over them — a bare `images` list, the wrong slot count, slot k bound to the wrong
    frame, a duplicated LoadImage, a missing node, a non-LoadImage source, CreateVideo not
    fed by the batch, SaveVideo not fed by CreateVideo. The message distinguishes all of
    them and the RECEIPT distinguished none: no `clause` field at all, on the andons that
    stand between this repo and a submitted assembly or cascade payload.

    An ASSEMBLY or CASCADE halt is a record an orchestrator, the swarm's own receipts and a
    later session all key on. Without a clause a recurrence cannot be fingerprinted and a
    regression on one clause cannot be told from a regression on another. So the message
    stays the same sentence — `"; ".join` over the details, in the same order — and the
    evidence gains `problems` as `{clause, detail}` records, `clauses` as the list, and
    `ev["clause"]` as the first.

    The vocabulary is `gate_no_paid_nodes`' own, established in this file: a lowercase
    snake_case noun phrase naming what failed, never what to do about it. A clause name
    shared between the two gates (`bare_images_list`, `wrong_slot_key_set`,
    `duplicated_load_image`, `slot_bound_to_the_wrong_frame`) is deliberately the same
    word in both, so one fingerprint reads across the flat chain and the cascade.
    """
    problems.append({"clause": clause, "detail": detail})


def _node_inputs(node, nid, role, problems):
    inp = node.get("inputs") if isinstance(node, dict) else None
    if not isinstance(inp, dict):
        _problem(problems, "node_inputs_unreadable",
                 f"{role} {nid} has missing or non-object 'inputs'")
        return None
    return inp


def gate_batch_topology(graph, n_frames, batch_id, video_id, save_id, *, expected_sources):
    """Gate ASSEMBLY - ANDON - all `n_frames` reach the batch in order, and it is wired.

    The clauses, each for a failure that is silent in the others' presence:

    * a bare `images` list instead of dotted keys - `dry_run` VALIDATES it (E02, measured);
    * the wrong NUMBER of slots - a 40-frame batch produces a shorter video and nothing errs;
    * two slots bound to the SAME `LoadImage` - the count is right and a frame is doubled;
    * a slot bound to the WRONG frame - the count is right, every source is distinct, and
      the clip plays in an order nobody chose. `expected_sources` is the caller's own
      per-frame `LoadImage` node ids IN FRAME ORDER and is **required**: measured
      2026-09-03, permuting slots 2 and 6 of an 8-frame batch passed with a full verdict,
      because sources were collected in slot order and then only tested for length and
      distinctness;
    * `CreateVideo` not fed by the batch, or `SaveVideo` not fed by `CreateVideo` - a graph
      that assembles something other than what was uploaded, or saves nothing.
    """
    _require_assembly_graph(graph, "gate_batch_topology")
    if _is_bad_int(n_frames):
        raise AssemblyGate(
            f"gate_batch_topology n_frames={n_frames!r} must be a non-bool integer",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "batch_n_frames_not_an_integer",
             "n_frames": repr(n_frames)})
    if isinstance(expected_sources, (str, bytes, dict)) or not hasattr(expected_sources, "__iter__"):
        raise AssemblyGate(
            f"gate_batch_topology expected_sources must be a sequence of node ids, got "
            f"{type(expected_sources).__name__}",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "batch_expected_sources_invalid",
             "got_type": type(expected_sources).__name__})
    n = int(n_frames)
    exp = [str(s) for s in expected_sources]
    ev = {"gate": "ASSEMBLY", "andon": "AssemblyGate",
          "n_frames": n, "batch_node": batch_id,
          "video_node": video_id, "save_node": save_id, "n_expected_sources": len(exp)}
    problems = []

    if n < 1:
        ev["clause"] = "no_frames_to_gate"
        raise AssemblyGate(
            f"the batch was gated over {n} frame(s): every count clause would compare 0 to "
            f"0 and the verdict would report a wired chain over an empty clip. A comparison "
            f"over nothing must not report agreement", ev)
    if len(exp) != n:
        ev["clause"] = "expectation_is_not_the_frame_list"
        raise AssemblyGate(
            f"{len(exp)} expected per-frame source id(s) against {n} frame(s); the gate "
            f"cannot relate slot k to frame k on a list that is not the frame list", ev)
    if len(set(exp)) != len(exp):
        ev["clause"] = "expectation_carries_a_duplicated_frame"
        raise AssemblyGate(
            f"the {len(exp)} expected per-frame source id(s) are not distinct, so the "
            f"expectation itself already carries a duplicated frame", ev)

    batch = graph.get(str(batch_id))
    if batch is None or batch.get("class_type") != "BatchImagesNode":
        ev["clause"] = "batch_node_is_not_a_batch"
        raise AssemblyGate(f"node {batch_id} is not a BatchImagesNode", ev)
    bi = _node_inputs(batch, batch_id, "BatchImagesNode", problems)
    ev["n_slot_keys"] = len(bi) if bi is not None else 0

    if bi is not None:
        if "images" in bi:
            _problem(problems, "bare_images_list",
                     "the batch uses a bare `images` list; COMFY_AUTOGROW_V3 needs dotted "
                     "`images.image<N>` keys, and dry_run does NOT catch this (measured, E02)")
        want = batch_slot_keys(n)
        if sorted(bi) != sorted(want):
            _problem(problems, "wrong_slot_key_set",
                     f"batch slot keys are wrong: {len(bi)} key(s), expected {n} named "
                     f"images.image0..images.image{n - 1}")
        else:
            got = [_link(bi[k]) for k in want]
            expect = [[e, 0] for e in exp]
            ev["slot_links"] = got
            if got != expect:
                bad = [j for j in range(n) if got[j] != expect[j]]
                j = bad[0]
                _problem(problems, "slot_bound_to_the_wrong_frame",
                    f"batch slot images.image{j} is bound to {got[j]!r}, not frame {j}'s "
                    f"LoadImage {expect[j]!r} ({len(bad)} slot(s) differ): the clip would play "
                    f"its frames out of sequence while the count and the distinct-source "
                    f"clause both still read right")
        sources = [str(v[0]) for v in bi.values() if isinstance(v, list) and len(v) == 2]
        ev["distinct_sources"] = len(set(sources))
        if len(sources) != len(bi):
            bad_slots = [
                k for k, v in sorted(bi.items())
                if not (isinstance(v, list) and len(v) == 2)
            ]
            ev["slots_not_bound_to_links"] = bad_slots
            _problem(
                problems, "slot_not_bound_to_a_link",
                f"a batch slot is not bound to a link at all: slot(s) {bad_slots} must "
                f"each be a [node_id, output_index] 2-element list "
                f"(got { {k: bi[k] for k in bad_slots[:4]}!r })")
        elif len(set(sources)) != n:
            _problem(problems, "duplicated_load_image",
                f"the batch's {len(bi)} slot(s) name only {len(set(sources))} distinct "
                f"LoadImage node(s): a link is bound twice and a frame is duplicated while "
                f"the count still reads right")
        for src in sources:
            node = graph.get(str(src))
            if node is None:
                _problem(problems, "slot_names_a_missing_node",
                         f"batch slot names missing node {src}")
            elif node.get("class_type") != "LoadImage":
                _problem(problems, "slot_source_is_not_a_load_image",
                         f"batch slot names {node.get('class_type')} node {src}, "
                         f"not a LoadImage")

    video = graph.get(str(video_id))
    if video is None or video.get("class_type") != "CreateVideo":
        _problem(problems, "video_node_is_not_a_create_video",
                 f"node {video_id} is not a CreateVideo")
    else:
        vi = _node_inputs(video, video_id, "CreateVideo", problems)
        if vi is not None and not _links_equal(vi.get("images"), [str(batch_id), 0]):
            _problem(problems, "create_video_not_fed_by_the_batch",
                f"CreateVideo.images is {vi.get('images')!r}, not the batch "
                f"node's output - the video would be assembled from something other than the "
                f"frames that were uploaded")

    save = graph.get(str(save_id))
    if save is None or save.get("class_type") != "SaveVideo":
        _problem(problems, "save_node_is_not_a_save_video",
                 f"node {save_id} is not a SaveVideo")
    else:
        si = _node_inputs(save, save_id, "SaveVideo", problems)
        if si is not None and not _links_equal(si.get("video"), [str(video_id), 0]):
            _problem(problems, "save_video_not_fed_by_create_video",
                f"SaveVideo.video is {si.get('video')!r}, not CreateVideo's "
                f"output; CreateVideo is `output_node: false`, so nothing would be saved at all")

    # Optional audio (F-2ad2d7cf): until OPTIONAL_AUDIO_CLASSES is measured non-empty,
    # any class whose name suggests audio/mux is a topology defect — the product stance
    # is out-of-band mux, not a silent in-graph widen.
    audio_hits = []
    for nid, node in graph.items():
        ct = (node or {}).get("class_type") or ""
        low = ct.lower()
        if ct in OPTIONAL_AUDIO_CLASSES:
            continue
        if any(tok in low for tok in ("audio", "mux", "soundtrack", "voiceover")):
            audio_hits.append({"node": str(nid), "class_type": ct})
    if audio_hits and not OPTIONAL_AUDIO_CLASSES:
        _problem(problems, "audio_class_without_allowlist",
                 f"graph carries audio/mux class(es) {audio_hits!r} but "
                 f"OPTIONAL_AUDIO_CLASSES is empty — assembly is silent VIDEO only; "
                 f"mux out of band per AUDIO_MUX_STANCE, or measure a free mux node and "
                 f"widen by deliberate diff")

    if problems:
        ev["problems"] = problems
        ev["clauses"] = [p["clause"] for p in problems]
        ev["clause"] = problems[0]["clause"]
        raise AssemblyGate("; ".join(p["detail"] for p in problems), ev)

    ev["audio_mux_stance"] = dict(AUDIO_MUX_STANCE)
    ev["verdict"] = (f"{n} distinct LoadImage nodes -> batch -> CreateVideo -> SaveVideo, "
                     f"dotted slot keys, slot k bound to frame k, every link resolved; "
                     f"silent VIDEO (audio out-of-band per AUDIO_MUX_STANCE)")
    return ev


# --------------------------------------------------------------------------------
# The cascade — E13's re-arm, 2026-08-13
#
# S03 measured the flat chain above executing at 8 slots and failing at 81 with
# `BatchImagesNode.execute() got an unexpected keyword argument 'images.image50'`. The cap
# is a runtime property of the node's signature: the catalog declares no maximum, and S03
# made no boundary-hunting submission, so **50 is INFERRED from one error message and is
# not a measured boundary.** Everything below treats it as the untrustworthy number it is.
#
# The cascade batches the batches: groups of `GROUP_SIZE`, then one batch over the groups.
# The invariant it needs is "no node carries more slots than the node signature accepts",
# and the direction that invariant does not bound is UPWARD — a group size edited larger,
# a frame count grown, an off-by-one in the last group. So the andon is a ceiling, and it
# is deliberately set well below the inferred cap rather than at it: a gate placed exactly
# on an inferred number inherits that number's uncertainty.

#: What one error message implies about `BatchImagesNode.execute()`'s arity: it named
#: `images.image50` as unexpected and 8 slots execute, so image0..image49 is the reading.
#: INFERRED, never measured — no submission was made at 49, 50 or 51 slots.
INFERRED_SLOT_CAP = 50

#: The ceiling the cascade actually builds to. Well under INFERRED_SLOT_CAP on purpose:
#: the cap is one error message's implication, and a design that sits on it is a design
#: that fails if the implication is off by one.
GROUP_SIZE = 27

#: The gate's ceiling. Equal to GROUP_SIZE, so any widening of the group is a deliberate
#: diff in both places rather than a number quietly growing toward a cap nobody measured.
MAX_SLOTS_PER_NODE = GROUP_SIZE


def cascade_plan(n, group_size=GROUP_SIZE):
    """Contiguous, ascending, exhaustive frame ranges — one per group node.

    Returns a list of `(start, stop)` half-open ranges. Contiguity and ascent are the
    whole point: the frames are a clip, and a cascade is exactly where an ordering bug
    hides while every count still reads correctly.
    """
    if _is_bad_int(n) or int(n) < 0:
        raise CascadeGate(
            f"cascade_plan frame count must be a non-negative non-bool integer, got {n!r}",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_plan_n_invalid", "n": repr(n)})
    if _is_bad_int(group_size) or int(group_size) < 1:
        raise CascadeGate(
            f"group size must be at least 1 (non-bool integer), got {group_size!r}",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "group_size_below_one",
             "group_size": repr(group_size)})
    n, group_size = int(n), int(group_size)
    return [(s, min(s + group_size, n)) for s in range(0, n, group_size)]


def _bare_images_arity(inputs):
    """How many images a bare `images` key carries, or None when there is no bare key.

    E02's shape is `{"images": [[node, 0], [node, 0], ...]}` — a LIST of links where the
    dotted `images.imageN` keys belong. `gate_batch_topology` and `gate_cascade_topology`
    refuse it outright on the nodes they are handed by name; `gate_slot_ceiling` walks the
    WHOLE graph and so is the only check that sees a batch node neither of them names.
    Counting only `images.image*` keys made such a node contribute ZERO slots (F-0f585645,
    measured 2026-09-04: an 81-link bare-`images` node passed with `per_node {"400": 0}`).

    A single link is `[node_id, slot]` — two scalars — and carries one image. A list of
    links carries one image per element.
    """
    if "images" not in inputs:
        return None
    value = inputs["images"]
    if not isinstance(value, list):
        return 1
    if value and all(isinstance(v, (list, tuple)) for v in value):
        return len(value)
    return 1 if value else 0


def gate_slot_ceiling(graph, group_size=None, cap=None):
    """Gate CASCADE - ANDON - no batch node carries more auto-grow slots than the ceiling.

    This is the andon on the direction the invariant does not bound. S03's 81-slot graph
    passed the round trip, passed Gate ROUTE, and passed pre-flight with zero warnings -
    and then failed at execution. Pre-flight cannot see this, so it is checked here, before
    a submission, in the tool that builds the graph.

    **The ceiling belongs to this module, not to the caller.** The signature was
    `cap=MAX_SLOTS_PER_NODE` and both production builders passed `cap=max(--group, 1)`, so
    the same number that widened the graph widened the ceiling with it and the gate could
    never see the widening: measured 2026-09-03, `--group 81` builds the byte-for-byte
    graph S03 watched pass pre-flight and die at execution, and it PASSED with the verdict
    "largest carries 81 slot(s), ceiling 81". A caller-supplied bound on a caller-supplied
    quantity is the shape `gates.py`'s own docstring rules out - "a skip flag wearing a
    schema's clothes".

    So `group_size` is the caller's DECLARED group size, checked AGAINST this module's
    constant, and `cap` may only TIGHTEN: asking for a ceiling above `MAX_SLOTS_PER_NODE`
    raises, which is what the module docstring already claimed happened.

    **What the ceiling counts, and refusing to count nothing** (F-0f585645, measured
    2026-09-04). The per-node count was `len([k for k in inputs if k.startswith(
    "images.image")])`, so a BatchImagesNode carrying the E02 bare-`images` list
    contributed ZERO: a graph whose single batch node held 81 links passed with
    `per_node {"400": 0}` and the verdict "1 batch node(s), largest carries 0 slot(s),
    ceiling 27". The topology gates do refuse a bare list, but only on the group and final
    nodes they are handed BY NAME, while this gate is the one that walks the whole graph —
    so any other batch node was covered by nothing. A bare `images` list is now counted at
    its real arity (`_bare_images_arity`). Measured separately: a graph with no batch node
    at all passed with "0 batch node(s), largest carries 0 slot(s)", so the empty
    population is now refused in this module's own words, the way `gate_batch_topology`
    and `gate_cascade_topology` already refuse a comparison over nothing.
    """
    _require_cascade_graph(graph, "gate_slot_ceiling")
    ceiling = int(MAX_SLOTS_PER_NODE)
    ev = {"gate": "CASCADE", "andon": "CascadeGate",
          "module_ceiling": int(MAX_SLOTS_PER_NODE),
          "cap_requested": (None if cap is None
                            else (repr(cap) if isinstance(cap, bool) or not isinstance(cap, int)
                                  else cap)),
          "declared_group_size": (None if group_size is None
                                  else (repr(group_size)
                                        if isinstance(group_size, bool) or not isinstance(group_size, int)
                                        else group_size)),
          "ceiling": ceiling, "per_node": {}}

    if cap is not None:
        if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
            ev["clause"] = "cap_below_one"
            raise CascadeGate(
                f"cap={cap!r} must be an integer >= 1", ev)
        if cap > ceiling:
            ev["clause"] = "cap_would_loosen_the_module_ceiling"
            raise CascadeGate(
                f"a caller asked this gate to run with a ceiling of {cap}, above the "
                f"module's own MAX_SLOTS_PER_NODE={ceiling}. `cap` may only TIGHTEN: a "
                f"ceiling the caller supplies is a ceiling the caller can raise, and a gate "
                f"whose ceiling grows with the graph it is measuring cannot see the growth. "
                f"The runtime cap is INFERRED at {INFERRED_SLOT_CAP} from a single error "
                f"message and was never measured at its boundary", ev)
        ceiling = cap
        ev["ceiling"] = ceiling

    if group_size is not None:
        if isinstance(group_size, bool) or not isinstance(group_size, int) or group_size < 1:
            ev["clause"] = "declared_group_size_below_one"
            raise CascadeGate(
                f"group_size={group_size!r} must be an integer >= 1", ev)
        if group_size > ceiling:
            ev["clause"] = "declared_group_size_above_the_ceiling"
            raise CascadeGate(
                f"the declared group size {group_size} is above the ceiling {ceiling}. "
                f"The runtime cap is INFERRED at {INFERRED_SLOT_CAP} from a single error "
                f"message and was never measured at its boundary; a graph built above this "
                f"ceiling is a graph whose execution depends on that inference being exact", ev)

    over = []
    for nid, node in graph.items():
        if not isinstance(node, dict) or node.get("class_type") != "BatchImagesNode":
            continue
        if "inputs" in node and not isinstance(node.get("inputs"), dict):
            ev["clause"] = "cascade_node_inputs_unreadable"
            raise CascadeGate(
                f"BatchImagesNode {nid} has unreadable 'inputs' "
                f"({type(node.get('inputs')).__name__})", ev)
        inputs = node.get("inputs") or {}
        k = len([key for key in inputs if key.startswith("images.image")])
        bare = _bare_images_arity(inputs)
        if bare is not None:
            ev.setdefault("bare_images_nodes", {})[nid] = bare
            k += bare
        ev["per_node"][nid] = k
        if k > ceiling:
            over.append((nid, k))

    if not ev["per_node"]:
        ev["clause"] = "no_batch_node_to_measure"
        raise CascadeGate(
            "the graph carries no BatchImagesNode at all, so this gate walked every node "
            "and measured nothing: its verdict would read '0 batch node(s), largest "
            "carries 0 slot(s)' about a graph in which no slot exists to be over any "
            "ceiling. A comparison over nothing must not report agreement", ev)

    if over:
        ev["over"] = over
        ev["clause"] = "batch_node_over_the_slot_ceiling"
        raise CascadeGate(
            f"batch node(s) {over} carry more than {ceiling} auto-grow slot(s). The runtime "
            f"cap is INFERRED at {INFERRED_SLOT_CAP} from a single error message and was "
            f"never measured at its boundary; a graph built above this ceiling is a graph "
            f"whose execution depends on that inference being exact", ev)
    ev["verdict"] = (f"{len(ev['per_node'])} batch node(s), largest carries "
                     f"{max(ev['per_node'].values(), default=0)} slot(s), ceiling "
                     f"{ceiling} - this module's MAX_SLOTS_PER_NODE={MAX_SLOTS_PER_NODE}, "
                     f"never a number the caller supplied")
    return ev


def gate_cascade_topology(graph, n_frames, group_ids, final_id, video_id, consumer_id,
                          consumer_input="video", group_size=GROUP_SIZE, *,
                          expected_sources):
    """Gate CASCADE - ANDON - every frame reaches the video exactly once, in order.

    The flat gate above cannot describe this shape, and the failures it would miss are the
    ones a cascade adds:

    * a group dropped from the final batch - 54 frames instead of 81, no error anywhere;
    * groups wired to the final batch out of order - 81 frames, correct count, shuffled clip;
    * a frame in two groups and another in none - count right, clip wrong;
    * a frame in the WRONG SLOT of the right group - count right, every source distinct,
      the groups in order, and the clip playing its frames in an order nobody chose;
    * the final batch fed by a group's LoadImage rather than the group - silently short.

    `expected_sources` is the caller's own per-frame `LoadImage` node ids IN FRAME ORDER,
    and it is **required**. Until it existed this gate ended its verdict with "groups in
    frame order" while relating no slot to any frame: measured 2026-09-03 on an 81-frame
    cascade, swapping the LoadImage bound to `images.image0` with the one bound to
    `images.image20` inside group 0 passed with the verdict unchanged. A verdict that names
    a property no code checked is this repo's most expensive defect class, so the property
    is checked and the caller supplies what checking it needs - the builders already hold
    the ordered list, because it is the frame order they built the graph from.

    `consumer_id` / `consumer_input` name where the constructed VIDEO must go, because the
    cascade has two callers with different terminals: the Stage-0 probe saves it
    (`SaveVideo.video`), and E13's A2 arm feeds it to the generator's reference slot
    (`Wan2ReferenceVideoApi.model.reference_videos.video1`). Hard-coding `SaveVideo` here
    would have made this gate silently inapplicable to the arm that spends credits.
    """
    _require_cascade_graph(graph, "gate_cascade_topology")
    if _is_bad_int(n_frames):
        raise CascadeGate(
            f"gate_cascade_topology n_frames={n_frames!r} must be a non-bool integer",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_n_frames_not_an_integer",
             "n_frames": repr(n_frames)})
    if _is_bad_int(group_size):
        raise CascadeGate(
            f"gate_cascade_topology group_size={group_size!r} must be a non-bool integer",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_group_size_not_an_integer",
             "group_size": repr(group_size)})
    n = int(n_frames)
    group_size = int(group_size)
    if group_size < 1:
        raise CascadeGate(
            f"gate_cascade_topology group_size={group_size} must be >= 1",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_group_size_out_of_range",
             "group_size": group_size})
    if isinstance(group_ids, (str, bytes, dict)) or not hasattr(group_ids, "__iter__"):
        raise CascadeGate(
            f"gate_cascade_topology group_ids must be a sequence, got {type(group_ids).__name__}",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_group_ids_invalid",
             "got_type": type(group_ids).__name__})
    if isinstance(expected_sources, (str, bytes, dict)) or not hasattr(expected_sources, "__iter__"):
        raise CascadeGate(
            f"gate_cascade_topology expected_sources must be a sequence, got "
            f"{type(expected_sources).__name__}",
            {"gate": "CASCADE", "andon": "CascadeGate",
             "clause": "cascade_expected_sources_invalid",
             "got_type": type(expected_sources).__name__})
    group_ids = list(group_ids)
    exp = [str(s) for s in expected_sources]
    ev = {"gate": "CASCADE", "andon": "CascadeGate",
          "n_frames": n, "group_size": group_size,
          "group_nodes": [str(g) for g in group_ids],
          "final_node": str(final_id), "video_node": str(video_id),
          "consumer": {"node": str(consumer_id), "input": consumer_input},
          "n_expected_sources": len(exp)}

    if n < 1:
        ev["clause"] = "no_frames_to_gate"
        raise CascadeGate(
            f"the cascade was gated over {n} frame(s): the plan is empty, the group loop "
            f"never runs, and every count clause would compare 0 to 0. A comparison over "
            f"nothing must not report agreement", ev)
    if len(exp) != n:
        ev["clause"] = "expectation_is_not_the_frame_list"
        raise CascadeGate(
            f"{len(exp)} expected per-frame source id(s) against {n} frame(s); the gate "
            f"cannot relate slot k to frame k on a list that is not the frame list", ev)
    if len(set(exp)) != len(exp):
        ev["clause"] = "expectation_carries_a_duplicated_frame"
        raise CascadeGate(
            f"the {len(exp)} expected per-frame source id(s) are not distinct, so the "
            f"expectation itself already carries a duplicated frame", ev)

    plan = cascade_plan(n, group_size)
    ev["n_groups"] = len(plan)
    ev["plan"] = [list(p) for p in plan]
    problems = []

    if len(group_ids) != len(plan):
        ev["clause"] = "group_node_count_disagrees_with_the_plan"
        raise CascadeGate(
            f"{len(group_ids)} group node(s) for a plan that needs {len(plan)} "
            f"(n_frames={n}, group_size={group_size})", ev)

    # ---- each group: dotted keys, contiguous slot names, distinct LoadImage sources, and
    # slot k bound to FRAME start+k rather than to some other frame of the same clip.
    seen_sources, per_group = [], []
    for (start, stop), gid in zip(plan, group_ids):
        g = graph.get(str(gid))
        if g is None or g.get("class_type") != "BatchImagesNode":
            _problem(problems, "group_node_is_not_a_batch",
                     f"group node {gid} is not a BatchImagesNode")
            per_group.append([])
            continue
        gi = _node_inputs(g, gid, "group BatchImagesNode", problems)
        if gi is None:
            per_group.append([])
            continue
        want = batch_slot_keys(stop - start)
        if "images" in gi:
            _problem(problems, "bare_images_list",
                     f"group {gid} uses a bare `images` list; dry_run does NOT catch "
                     f"this (measured, E02)")
        if sorted(gi) != sorted(want):
            _problem(problems, "wrong_slot_key_set",
                     f"group {gid} has {len(gi)} slot(s), expected {stop - start} "
                     f"named images.image0..images.image{stop - start - 1}")
        else:
            got = [_link(gi[k]) for k in want]
            expect = [[exp[start + j], 0] for j in range(stop - start)]
            if got != expect:
                bad = [j for j in range(len(want)) if got[j] != expect[j]]
                j = bad[0]
                _problem(problems, "slot_bound_to_the_wrong_frame",
                    f"group {gid} slot images.image{j} is bound to {got[j]!r}, not frame "
                    f"{start + j}'s LoadImage {expect[j]!r} ({len(bad)} slot(s) differ): "
                    f"the clip would play its frames out of sequence while the count, the "
                    f"distinct-source clause and the group order all still read right")
        srcs = [str(gi[k][0]) for k in want
                if isinstance(gi.get(k), list) and len(gi[k]) == 2]
        per_group.append(srcs)
        seen_sources.extend(srcs)
        for src in srcs:
            node = graph.get(str(src))
            if node is None:
                _problem(problems, "slot_names_a_missing_node",
                         f"group {gid} names missing node {src}")
            elif node.get("class_type") != "LoadImage":
                _problem(problems, "slot_source_is_not_a_load_image",
                         f"group {gid} names {node.get('class_type')} node {src}, "
                         f"not a LoadImage")

    ev["n_sources"] = len(seen_sources)
    ev["n_distinct_sources"] = len(set(seen_sources))
    if len(seen_sources) != n:
        _problem(problems, "group_slot_count_disagrees_with_the_frames",
                 f"the groups carry {len(seen_sources)} frame slot(s) for {n} frames")
    elif len(set(seen_sources)) != n:
        _problem(problems, "duplicated_load_image",
                 f"the groups' {len(seen_sources)} slot(s) name only "
                 f"{len(set(seen_sources))} distinct LoadImage node(s): a frame is "
                 f"duplicated and another is missing while the count reads right")

    # ---- the final batch: one slot per group, IN GROUP ORDER.
    final = graph.get(str(final_id))
    if final is None or final.get("class_type") != "BatchImagesNode":
        _problem(problems, "final_node_is_not_a_batch",
                 f"node {final_id} is not a BatchImagesNode")
    else:
        fi = _node_inputs(final, final_id, "final BatchImagesNode", problems)
        if fi is not None:
            want = batch_slot_keys(len(plan))
            if sorted(fi) != sorted(want):
                _problem(problems, "final_batch_wrong_slot_count",
                         f"the final batch has {len(fi)} slot(s), expected {len(plan)}")
            else:
                got = [_link(fi[k]) for k in want]
                expect = [[str(g), 0] for g in group_ids]
                ev["final_links"] = got
                if got != expect:
                    _problem(problems, "groups_out_of_order_in_the_final_batch",
                        f"the final batch's slots are {got!r}, not the group nodes in order "
                        f"{expect!r} - the clip's frames would be assembled out of sequence "
                        f"while every count still read right")

    video = graph.get(str(video_id))
    if video is None or video.get("class_type") != "CreateVideo":
        _problem(problems, "video_node_is_not_a_create_video",
                 f"node {video_id} is not a CreateVideo")
    else:
        vi = _node_inputs(video, video_id, "CreateVideo", problems)
        if vi is not None and not _links_equal(vi.get("images"), [str(final_id), 0]):
            _problem(problems, "create_video_not_fed_by_the_final_batch",
                f"CreateVideo.images is {vi.get('images')!r}, not the FINAL "
                f"batch's output - the video would carry one group instead of the clip")

    consumer = graph.get(str(consumer_id))
    if consumer is None:
        _problem(problems, "video_consumer_is_not_in_the_graph",
                 f"the constructed VIDEO's consumer, node {consumer_id}, is not in "
                 f"the graph")
    else:
        ci = _node_inputs(consumer, consumer_id, consumer.get("class_type") or "consumer",
                          problems)
        if ci is not None and not _links_equal(ci.get(consumer_input), [str(video_id), 0]):
            _problem(problems, "video_consumer_not_fed_by_create_video",
                f"{consumer.get('class_type')}.{consumer_input} is "
                f"{ci.get(consumer_input)!r}, not CreateVideo's output. "
                f"CreateVideo is `output_node: false`, so a VIDEO nothing consumes is a VIDEO "
                f"that never exists")

    if problems:
        ev["problems"] = problems
        ev["clauses"] = [p["clause"] for p in problems]
        ev["clause"] = problems[0]["clause"]
        raise CascadeGate("; ".join(p["detail"] for p in problems), ev)

    ev["verdict"] = (f"{n} distinct LoadImage nodes -> {len(plan)} group batch(es) of at "
                     f"most {group_size} -> final batch -> CreateVideo -> "
                     f"{graph[str(consumer_id)].get('class_type')}.{consumer_input}, "
                     f"dotted slot keys, groups in frame order, slot k of each group bound "
                     f"to frame k of that group's range, every link resolved")
    return ev
