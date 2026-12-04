"""armature — the command line surface of the installed toolkit.

WHAT THIS IS AND IS NOT. The installable package is `armature_core`: the gates, the
framing and turnaround solvers, the shot-spec contract, the channel maths and the
payload builders. Every one of those imports under a plain CPython, which is what
lets them be tested — and packaged — without Blender present.

The repo's rendering scripts are NOT entry points here and that is deliberate rather
than an omission. `render_turnaround.py`, `stage_render.py` and their siblings run
INSIDE Blender's own interpreter (`blender -b -P script.py -- args`); a console script
on the user's Python could not import `bpy` and would fail at the first line. Shipping
one would be a promise the package cannot keep. They stay in the repository, where the
invocation that works is the one written down.

Beyond the signpost commands (`modules`, `check`, `where`), this CLI also runs the
paid-path and preflight gates that ship inside the wheel: `armature canon …`
(Gate CANON), `armature verify` (Gate ROUTE / PAIR), `armature spec check` (shot-spec
schema + optional G1), and `armature donor check` (Gate DONOR). Those wrap library
entry points already in `armature_core`; they do not pull Blender render scripts into
the console script.
"""
import argparse
import ast
import importlib
import importlib.util
import json
import os
import re
import sys
import textwrap

REPO = "https://github.com/mcp-tool-shop-org/armature"
DOCS = "https://mcp-tool-shop-org.github.io/armature/"

HALT_EPILOG = (
    "Halt contract: exit 0 on success (<PREFIX>_OK JSON line on gate commands), "
    "2 on a deliberate gate refusal (one <PREFIX>_HALT JSON line on stdout; "
    "evidence.clause is the branch word) or argparse usage error, "
    "1 on a broken install or unhandled crash."
)

CHECK_EPILOG = (
    "Halt contract: exit 0 when all SURFACE modules resolve (including expected "
    "needs-blender outside Blender), 1 on missing or broken modules. "
    "Non-gate probe: does not emit CHECK_OK or CHECK_HALT."
)

_PYPI_PACKAGE_HINTS = {
    "cv2": "opencv-python-headless",
    "PIL": "Pillow",
}


def _halt(prefix, exc):
    """Print `<PREFIX>_HALT` with the six-key receipt and return the exit code."""
    from .parts import emit_halt

    return emit_halt(prefix, exc)


def _run_subcommand(prefix, fn, *args):
    """Run a CLI subcommand under the shared halt contract."""
    try:
        return fn(*args)
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException as exc:  # noqa: BLE001 — unexpected crash emits <PREFIX>_HALT
        return _halt(prefix, exc)


def _ok(prefix, payload):
    print(f"{prefix}_OK " + json.dumps(payload, default=str, allow_nan=False,
                                       sort_keys=True))
    return 0


def _load_census(path):
    from . import canon_census

    return canon_census.load_census(path)


def _cmd_canon_resolve(args):
    from . import canon as C
    from . import canon_census
    from .errors import GateCanon

    census = _load_census(args.census)
    table = canon_census.gate_census_table(census)
    rec = table.get(args.subject)
    if rec is None:
        known = sorted(table)
        raise GateCanon(
            f"unknown subject {args.subject!r}: it is in no canon census this "
            f"invocation can see, so nothing can be resolved for it (known: {known})",
            {"gate": "CANON", "andon": "GateCanon", "clause": "unknown_subject",
             "subject": args.subject, "known": known, "census": args.census,
             "roots": args.roots})
    if rec.get("surfaces") is None:
        if args.json:
            print(json.dumps({
                "cmd": "resolve",
                "subject": args.subject,
                "verdict": "IDENTITY_ONLY",
                "surfaces": None,
                "reason": rec.get("reason"),
            }, indent=2, default=str, allow_nan=False))
            return 0
        print(f"IDENTITY_ONLY {args.subject}")
        if rec.get("reason"):
            print(textwrap.fill(rec["reason"], width=80,
                                break_long_words=False, break_on_hyphens=False))
        return _ok("CANON", {"cmd": "resolve", "subject": args.subject,
                             "verdict": "IDENTITY_ONLY"})
    doc = C.resolve(args.subject, census=census, search_roots=args.roots)
    cov = C.coverage(doc)
    if args.json:
        print(json.dumps({
            "cmd": "resolve",
            "subject": args.subject,
            "verdict": "RESOLVED",
            "path": doc["_path"],
            "coverage": cov,
        }, indent=2, default=str, allow_nan=False))
        return 0
    print(f"RESOLVED {args.subject} {doc['_path']}")
    print(json.dumps(cov, indent=2, allow_nan=False))
    return _ok("CANON", {"cmd": "resolve", "subject": args.subject,
                         "path": doc["_path"], "verdict": "RESOLVED"})


def _cmd_canon_coverage(args):
    from . import canon as C

    doc = C.load(args.canon)
    cov = C.coverage(doc)
    if args.json:
        print(json.dumps(cov, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(cov, indent=2, allow_nan=False))
    return _ok("CANON", {"cmd": "coverage", "path": args.canon, **{
        k: cov[k] for k in ("ratified", "holes") if k in cov}})


def _cmd_canon_check(args):
    from . import canon as C
    from . import canon_census
    from .errors import GateCanon

    if args.subject and args.canon:
        raise GateCanon(
            "--subject and --canon cannot both be passed to `canon check`: --canon "
            "loads one surfaces file directly and would ignore --subject, --census "
            "and --roots. Pass either --subject <id> or --canon <path>",
            {"gate": "CANON", "andon": "GateCanon",
             "clause": "subject_and_canon_both_set",
             "subject": args.subject, "canon": args.canon})
    if not args.subject and not args.canon:
        census = _load_census(args.census)
        known = sorted(canon_census.gate_census_table(census))
        raise GateCanon(
            f"canon check requires either --subject <id> (known: {known}) or "
            f"--canon <path>",
            {"gate": "CANON", "andon": "GateCanon", "clause": "missing_subject",
             "known": known, "census": args.census})
    if args.canon:
        doc = C.load(args.canon)
    else:
        doc = C.resolve(args.subject, census=_load_census(args.census),
                        search_roots=args.roots)
    ev = C.cover(doc, args.prompt)
    body = {k: ev[k] for k in ev if k != "prompt"}
    if args.json:
        print(json.dumps(body, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(body, indent=2, allow_nan=False))
    return _ok("CANON", {"cmd": "check", "verdict": ev.get("verdict")})


def _cmd_canon_spend(args):
    from . import canon as C
    from .errors import GateCanon

    # Same andon tools/canon_gate.gate_canon_ships_what_it_gated carries: the text
    # handed to the router IS the text being sent.
    if args.canon_prompt is not None and args.canon_prompt != args.prompt:
        raise GateCanon(
            "--canon-prompt is not the text this payload ships. The router would have "
            "checked one string while the graph carried another, and every other gate "
            "would still be green. Either fix the shipped prompt or drop the flag",
            {"gate": "CANON", "andon": "GateCanon",
             "clause": "gated_text_is_not_shipped_text",
             "canon_prompt": args.canon_prompt, "shipped": args.prompt})
    ev = C.gate_write(
        args.subject, args.prompt,
        no_canon=args.no_canon, out_dir=args.out,
        census=_load_census(args.census), search_roots=args.roots,
    )
    if args.json:
        print(json.dumps(ev, indent=2, default=str, allow_nan=False))
        return 0
    line = ev.get("announcement") or f"[canon] {ev.get('verdict')}: {ev.get('subject')}"
    print(line)
    print(json.dumps(ev, indent=2, default=str, allow_nan=False))
    return _ok("CANON", {"cmd": "spend", "verdict": ev.get("verdict"),
                         "subject": ev.get("subject")})


def _cmd_canon_subjects(args):
    """List census subjects and whether each is ARMED or an identity-only hole (F-1f2888ff)."""
    from . import canon_census

    table = canon_census.gate_census_table(_load_census(args.census))
    rows = []
    for subject in sorted(table):
        rec = table[subject]
        surfaces = rec.get("surfaces")
        armed = surfaces is not None
        rows.append({
            "subject": subject,
            "verdict": "ARMED" if armed else "IDENTITY_ONLY",
            "surfaces": surfaces,
            "reason": rec.get("reason"),
        })
    if args.json:
        print(json.dumps(rows, indent=2, default=str, allow_nan=False))
        return 0
    subj_w = max((len(r["subject"]) for r in rows), default=12) + 2
    verd_w = max((len(r["verdict"]) for r in rows), default=13) + 2
    for row in rows:
        print(f"{row['subject']:<{subj_w}}{row['verdict']:<{verd_w}}"
              f"{row['surfaces'] or '-'}")
        if row.get("reason") and row["verdict"] == "IDENTITY_ONLY":
            print(textwrap.fill(row["reason"], width=80,
                                initial_indent="  ", subsequent_indent="  ",
                                break_long_words=False, break_on_hyphens=False))
    return _ok("CANON", {"cmd": "subjects", "n": len(rows),
                         "subjects": [r["subject"] for r in rows]})


def _gates_index():
    """gate id → list of carrying SURFACE module names, reverse of `_gates_carried` (F-9a78b722)."""
    index = {}
    for name, _purpose in SURFACE:
        for gid in _gates_carried(name):
            mods = index.setdefault(gid, [])
            if name not in mods:
                mods.append(name)
    return index


def _cmd_gates(args):
    """Reverse lookup: halt receipt gate id → owning SURFACE module(s)."""
    index = _gates_index()
    if args.gate:
        mods = index.get(args.gate)
        if not mods:
            known = sorted(index)
            if args.json:
                print(json.dumps({"error": "unknown_gate", "gate": args.gate,
                                  "known": known}, indent=2, allow_nan=False))
            else:
                print(f"unknown gate {args.gate!r}; known: {known}")
            return 2
        payload = {"gate": args.gate, "module": mods[0], "modules": mods}
        if args.json:
            print(json.dumps(payload, indent=2, allow_nan=False))
        else:
            print(f"{args.gate}  {', '.join(mods)}")
        return 0
    rows = [{"gate": g, "module": index[g][0], "modules": index[g]}
            for g in sorted(index)]
    if args.json:
        print(json.dumps(rows, indent=2, allow_nan=False))
    else:
        col_w = max((len(r["gate"]) for r in rows), default=8) + 2
        for row in rows:
            print(f"  {row['gate']:<{col_w}}{', '.join(row['modules'])}")
    return 0


def _parse_frame(text):
    """`W,H,L` → (width, height, length). argparse eats leading minus signs — pass
    `--frame=-16,480,81` if a signed probe is ever needed."""
    from .route_gates import RouteGate

    parts = [p.strip() for p in text.split(",")]
    parsed = None
    if len(parts) == 3:
        try:
            parsed = tuple(int(p) for p in parts)
        except ValueError:
            parsed = None
    if parsed is None:
        raise RouteGate(
            f"--frame needs width,height,length as 3 integers; got {text!r}",
            {"gate": "ROUTE", "andon": "RouteGate", "clause": "frame_triple",
             "frame": text},
        )
    return parsed


def _cmd_verify(args):
    from . import route_gates as RG

    graph = RG.load_graph(args.graph)
    frame = _parse_frame(args.frame) if args.frame else None
    attribution = ()
    if args.attribution:
        try:
            raw = json.loads(args.attribution)
        except json.JSONDecodeError as err:
            raise RG.RouteGate(
                f"--attribution is not valid JSON: {err}",
                {"gate": "ROUTE", "andon": "RouteGate",
                 "clause": "unreadable_attribution", "error": str(err)},
            ) from None
        attribution = tuple(raw) if isinstance(raw, list) else (raw,)
    ev = RG.verify(
        graph,
        family=args.family,
        frame=frame,
        hosted_tier=args.hosted_tier,
        allow=tuple(args.allow or ()),
        carries_no_sampler=args.carries_no_sampler,
        attribution=attribution,
    )
    if args.json:
        print(json.dumps(ev, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(ev, indent=2, default=str, allow_nan=False))
    return _ok("VERIFY", {"cmd": "verify", "graph": args.graph,
                          "family": args.family,
                          "frame_legality_verdict": ev.get("frame_legality_verdict")})


def _cmd_spec_check(args):
    """Load and normalise a shot spec; optionally run G1 and/or asset sha256 check."""
    from . import shotspec as SS
    from .gates import g1_generator_legality

    spec = SS.load_spec(args.spec)
    payload = {
        "cmd": "check",
        "path": os.path.abspath(args.spec),
        "name": spec.get("name"),
        "generator": spec.get("generator"),
        "resolution": dict(spec.get("resolution") or {}),
        "frames": dict(spec.get("frames") or {}),
        "g1": False,
    }
    if args.g1:
        profile = g1_generator_legality(
            spec["resolution"]["width"],
            spec["resolution"]["height"],
            spec["frames"]["count"],
            spec["generator"],
        )
        payload["g1"] = True
        payload["g1_profile"] = profile.name if hasattr(profile, "name") else spec["generator"]
    if args.asset:
        asset_path, asset_digest = SS.resolve_asset(spec)
        payload["asset_checked"] = True
        payload["asset_path"] = asset_path
        payload["asset_sha256"] = asset_digest
    if args.json:
        print(json.dumps(payload, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps({k: v for k, v in payload.items()
                      if k not in ("cmd",)}, indent=2, default=str, allow_nan=False))
    return _ok("SPEC", payload)


def _cmd_donor_check(args):
    """Grade a clip for baseline fitness before lift (Gate DONOR)."""
    from . import donor_gate as DG

    ev = DG.check_donor_clip(args.frames, args.detection)
    if args.json:
        print(json.dumps(ev, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(ev, indent=2, default=str, allow_nan=False))
    return _ok("DONOR", {"cmd": "check",
                         "frames": os.path.abspath(args.frames),
                         "detection": os.path.abspath(args.detection),
                         "verdict": ev.get("verdict")})


class _EpilogUnwrapped(argparse.HelpFormatter):
    """Wrap epilog prose paragraphs to <=78 cols while preserving blank-line and URL breaks."""

    def _fill_text(self, text, width, indent):
        # ArgumentParser.format_help routes epilog through add_text → _fill_text,
        # which collapses newlines. Preserve blank-line paragraph breaks and short
        # URL/header lines while wrapping prose paragraphs to <=78 columns.
        if (
            REPO in text
            or "Halt contract:" in text
            or text.lstrip().startswith("Rendering scripts")
        ):
            wrap_width = min(width, 78)
            blocks = []
            for para in text.strip("\n").split("\n\n"):
                if REPO in para or para.lstrip().startswith("Rendering scripts"):
                    lines = []
                    for line in para.splitlines():
                        if len(indent) + len(line) <= wrap_width or "://" in line:
                            lines.append(indent + line)
                        else:
                            lines.append(textwrap.fill(
                                line, width=wrap_width,
                                initial_indent=indent, subsequent_indent=indent,
                                break_long_words=False, break_on_hyphens=False))
                    blocks.append("\n".join(lines))
                else:
                    blocks.append(textwrap.fill(
                        " ".join(para.split()), width=wrap_width,
                        initial_indent=indent, subsequent_indent=indent,
                        break_long_words=False, break_on_hyphens=False))
            return "\n\n".join(blocks) + "\n"
        return super()._fill_text(text, width, indent)

#: The modules that make up the installed surface, with what each one is for. Kept as
#: data rather than prose so `armature modules --json` can hand it to a machine.
#:
#: ⚠ **A row may only name a gate the module beside it carries**, and **every gate a
#: SURFACE module carries must be named in a SURFACE row.** The `route_gates` row once
#: read "graph-level gates: ROUTE, PAIR, PAIR_TIER, LEDGER" and that module defines
#: exactly two gate classes; PAIR_TIER and LEDGER live in `tools/build_lora_arm_payload.py`
#: and LEDGER_W3 in `tools/build_camera_i2v_payload.py`, none of which is in the installed
#: package at all. The reverse drift was measured 2026-09-06: 19 of 32 package gate ids
#: (CANON, N, P, D, TURN, …) appeared in no row, so a halt's `"gate"` field could not be
#: turned back into a module from the installed package. Both directions are pinned:
#: `test_every_gate_named_in_the_surface_exists_in_the_module_beside_it` and
#: `test_every_gate_a_surface_module_carries_is_named_in_a_surface_row`. `--json` also
#: carries a mechanical `gates` list per row.
SURFACE = [
    ("gates", "pure predicates that RAISE; no bpy, no I/O — gates: G1, G2, G4, G5, G6, "
              "R, B, S"),
    ("route_gates", "graph-level gates: ROUTE, PAIR"),
    ("canon", "surface-keyed character statement, both-direction router, fail-closed "
              "spend — Gate CANON"),
    ("canon_census", "which subjects have a surfaces file, as data — Gate CANON"),
    ("rig_gates", "rig and skeleton gates: N, P, D"),
    ("donor_gate", "Gate DONOR — is this clip fit to be a baseline before anything is lifted"),
    ("shotspec", "the shot-spec contract: schema, load, resolve, hash"),
    ("subject", "what a subject asset is, as a number rather than as a filename"),
    ("framing", "camera framing and projection, perspective and orthographic — Gate PIN"),
    ("turnaround", "turnaround planning, the projection plan — gates: TURN, ALPHA, CROP"),
    ("startframe", "start-frame measurement: silhouette extent, mask bbox — "
                   "gates: WHOLE, ALPHA, BACKDROP"),
    ("channels", "channel maths: normalization, edge derivation, encoding"),
    ("openpose", "the OpenPose-18 convention"),
    ("aapose", "AAPose stick construction"),
    ("landmarks", "landmark extraction — Gate FACING"),
    ("lift_solve", "land 33 MediaPipe-topology landmarks on the 22-bone rig, as rotations "
                   "— Gate SOLVE"),
    ("joints", "joint and skeleton maths"),
    ("binding", "procedural rigid-per-segment skinning, testable without bpy"),
    ("parts", "split a shell mesh into rigid per-segment parts — gates: PARTS, RIGID, D"),
    ("posearc", "authored performances for the procedural wire subject"),
    ("walk", "the gait model — a walk, a stop and an emote, as numbers — "
             "gates: GAIT, CADENCE"),
    ("resample", "control-sequence resampling — Gate RESAMPLE"),
    ("assembly", "the assembly graph: frames in, one VIDEO out, no partner credit — "
                 "gates: ASSEMBLY, CASCADE"),
    ("sitelist", "the registered site list, as data"),
    ("clipstats", "clip statistics"),
    ("clipcompare", "clip comparison"),
    ("measure_weights", "licence load gate for local measurement weights — Gate MEASURE_WEIGHT"),
    ("shotdiag", "shot diagnostics: Tier A camera error and masked identity"),
    ("glb", "GLB reading helpers — gates: ATLAS, RELIFT"),
    ("pngio", "a dependency-free PNG writer"),
    ("errors", "the exception types the gates raise — gates: G1, G2, G4, G5, G6, R, B, S, "
               "N, P, D, CANON, ROUTE, PAIR, DONOR, MEASURE_WEIGHT"),
    ("blender_scene", "the only module that imports bpy — needs Blender's interpreter — "
                      "gates: COMPOSITOR, FRAME"),
]


def _version():
    """The installed version, or a marker when running from a source checkout."""
    try:
        from importlib.metadata import version

        return version("armature-studio")
    except Exception:
        return "0.0.0+source"


def _gates_carried(name):
    """Gate ids this SURFACE module exposes as `GateFailure` subclasses.

    The mechanical half of `armature modules --json`: a consumer holding only a halt
    record's `"gate"` field can find the module without parsing purpose prose. For
    `blender_scene` — which cannot import under plain CPython — the ids are read from
    the source's `gate = "..."` class attributes, the same population an import would
    expose.
    """
    from .errors import GateFailure

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py")
    if name == "blender_scene":
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            return []
        return sorted(set(
            m.group(1) for m in re.finditer(
                r'^\s*gate\s*=\s*"([A-Z][A-Z0-9_]*)"', text, re.M)
            if m.group(1) != "G?"
        ))
    try:
        mod = importlib.import_module(f"armature_core.{name}")
    except Exception:  # noqa: BLE001 — a broken module still lists as a row with no gates
        return []
    # errors re-exports ROUTE/PAIR/DONOR lazily (F-77ed7f42); force-bind so vars() sees them.
    if name == "errors" and hasattr(mod, "_bind_reexports"):
        mod._bind_reexports()
    return sorted({
        getattr(obj, "gate")
        for obj in vars(mod).values()
        if isinstance(obj, type)
        and issubclass(obj, GateFailure)
        and obj is not GateFailure
        and getattr(obj, "gate", None)
        and getattr(obj, "gate") != "G?"
    })


#: Module names that are neither stdlib nor part of this package. Computed rather than
#: listed so a new dependency cannot be missed by an out-of-date literal.
_LOCAL_MODULES = frozenset(
    f[:-3] for f in os.listdir(os.path.dirname(os.path.abspath(__file__)))
    if f.endswith(".py")
)

_FUNC_LOCAL_CACHE = {}


def import_roots_by_scope(source, filename="<source>"):
    """Every root module a source imports, split by whether the import is at MODULE SCOPE.

    THE one import scan. Returns
    `{"module_scope": frozenset(...), "not_module_scope": frozenset(...)}` — the first is
    what a plain `import <module>` executes, the second is what it does not.

    ⚠ **This walk existed TWICE and the two copies did not agree on what "not at module
    scope" means.** `_function_local_dependencies` incremented its depth counter only on
    `FunctionDef`/`AsyncFunctionDef`, so an import in a CLASS BODY sat at depth 0 and was
    never collected; `tests/test_packaging.lazy_third_party_roots` classified laziness by
    whether the root appeared in `tree.body`, so a class-body import — and equally an
    import inside a module-level `try:` or `if:` — was classified LAZY, and
    `lazy_import_call_sites` (which walked `FunctionDef` nodes) then found no call site
    for it. Measured 2026-09-03 by dropping a module containing `class Thing: import
    cv2_probe_pkg` into `armature_core/` and removing it again: both readings returned
    nothing, i.e. `armature check` would print `ok` for that module on an install where
    the class body raises, and the packaging test's clean-room requirement would have no
    call site to demand. On today's tree the two agree exactly, so this is a divergence
    with no live instance — closed as ONE scanner both callers read, rather than as two
    walks patched to match.

    A `ClassDef` counts as a nested scope here for the same reason a `FunctionDef` does:
    the question this function answers for its callers is "which imports would a probe
    that only walks module-level statements fail to see", and a class body is one of
    them. `Lambda` is included for completeness.
    """
    tree = source if isinstance(source, ast.AST) else ast.parse(source, filename)
    at_module_scope, nested = set(), set()
    stack = [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        for child in ast.iter_child_nodes(node):
            d = depth
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                  ast.Lambda)):
                d += 1
            elif isinstance(child, ast.Import):
                (nested if depth else at_module_scope).update(
                    a.name.split(".")[0] for a in child.names)
            elif isinstance(child, ast.ImportFrom):
                if child.level == 0 and child.module:
                    (nested if depth else at_module_scope).add(
                        child.module.split(".")[0])
            stack.append((child, d))
    return {"module_scope": frozenset(at_module_scope),
            "not_module_scope": frozenset(nested)}


def _function_local_dependencies(name):
    """Third-party roots this module imports INSIDE a function body.

    ⚠ **`import` inside a function is invisible to an import probe.** `_probe` executed
    the module-level import and nothing else, so a dependency imported in a function body
    was never reached. Measured 2026-09-03 with cv2, PIL and matplotlib all blocked:
    every SURFACE row read `ok`, `armature check` printed "all modules resolved" and
    exited 0 — and `donor_gate.mean_consecutive_frame_difference` then raised
    `ModuleNotFoundError: PIL`. The command said "importable" in language an operator
    reads as "runnable", on an install where two modules' functions cannot run.

    They CAN be resolved without executing the functions: read the source and take the
    imports that are NOT at module scope, then `find_spec` on each root name. That reading
    finds gates -> numpy; donor_gate -> PIL, numpy; aapose -> cv2, matplotlib. Reading the
    source rather than importing keeps this probe as cheap and as side-effect-free as it
    was.

    The scan itself is `import_roots_by_scope`, which `tests/test_packaging.py` also
    reads — one walk, not two that disagree. See that function for the divergence.
    """
    if name in _FUNC_LOCAL_CACHE:
        return _FUNC_LOCAL_CACHE[name]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py")
    try:
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
    except (OSError, SyntaxError):
        # A source we cannot parse is reported by the import probe instead; this
        # function's silence here is not a verdict.
        _FUNC_LOCAL_CACHE[name] = []
        return []
    roots = import_roots_by_scope(tree, filename=path)["not_module_scope"]
    out = sorted(r for r in roots
                 if r not in sys.stdlib_module_names
                 and r not in _LOCAL_MODULES
                 and r != "armature_core")
    _FUNC_LOCAL_CACHE[name] = out
    return out


def _resolvable(root):
    """Is this root importable from here? A finder that raises is a `no`."""
    try:
        return importlib.util.find_spec(root) is not None
    except (ImportError, ValueError):
        return False


def _missing_root(exc):
    """The root module an ImportError says was missing, or None."""
    name = getattr(exc, "name", None)
    return name.split(".")[0] if isinstance(name, str) and name else None


def _probe(name):
    """Import one surface module, resolve its function-local deps, report the outcome.

    Returns a ROW — `{"module", "status", "error", "message", "missing_root"}` — not a bare
    status string.

    ⚠ **The failure row carried no CAUSE.** This caught `Exception` and returned the bare
    string `"MISSING"`; the exception's type and message were discarded and appeared in no
    output path. Measured 2026-09-05 by making
    `importlib.import_module("armature_core.shotspec")` raise `ValueError("boom: a table in
    this module is malformed")`: `main(["check", "--json"])` printed `{"version": ...,
    "modules": {..., "shotspec": "MISSING", ...}, "missing": ["shotspec"]}` and exited 1,
    with no key anywhere in the document naming the error type, the message, or the module
    that could not be found. The exit code and the row were correct; what was absent is
    anything an operator or a support reader can key on — and this command is the installed
    package's ONLY self-diagnosis. A user on a broken wheel install got one word and had to
    reproduce the import by hand to learn whether the cause was a missing dependency, a
    syntax error or a packaging omission.

    `status` keeps the four words the command already distinguishes (`ok`, `needs-blender`,
    `needs-<dep>/<dep>`, `MISSING`), so `--json`'s `modules` map and every pin on it are
    unchanged; the cause rides `error` / `message` / `missing_root` beside it, and the whole
    row is carried in `--json` under `module_rows`.

    `blender_scene` is EXPECTED to fail outside Blender — but that reading belongs to
    **bpy**, not to the module's name. `_probe` used to return `needs-blender` for any
    `ImportError` raised by `blender_scene` without inspecting which module was missing:
    measured 2026-09-03, making the import raise `ImportError(name=
    'armature_core.typo_helper')` returned `needs-blender`, identical to the genuine
    bpy-absent reading, and `armature check` printed "all modules resolved" and exited 0
    on a genuinely broken module. It also caught only `ImportError`, so a `SyntaxError`
    at import time escaped as a traceback rather than as a row.
    """
    try:
        importlib.import_module(f"armature_core.{name}")
    except Exception as exc:  # noqa: BLE001 — a broken module is a row, not a traceback
        return {"module": name,
                "status": "needs-blender" if _missing_root(exc) == "bpy" else "MISSING",
                "error": type(exc).__name__, "message": str(exc),
                "missing_root": _missing_root(exc)}
    unresolved = [r for r in _function_local_dependencies(name) if not _resolvable(r)]
    status = "needs-" + "/".join(unresolved) if unresolved else "ok"
    return {"module": name, "status": status, "error": None, "message": None,
            "missing_root": None}


def _print_module_row(name, purpose, width=80, col_w=None):
    """Name column dynamically sized; purpose wraps under its own column, never past width."""
    if col_w is None:
        col_w = max(17, max((len(m) for m, _ in SURFACE), default=15) + 2)
    col_w = max(17, col_w, len(name) + 2)
    prefix = f"  {name:<{col_w}}"
    body_width = max(16, width - len(prefix))
    lines = textwrap.wrap(
        purpose, width=body_width,
        break_long_words=False, break_on_hyphens=False,
    ) or [""]
    print(prefix + lines[0])
    hang = " " * len(prefix)
    for line in lines[1:]:
        print(hang + line)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="armature",
        description="armature — you block the shot; the model shoots it. "
        "GLB-authored previz for video-diffusion generation.",
        epilog=("Rendering scripts run inside Blender, from the repo:\n"
                f"{REPO}\n\n{HALT_EPILOG}"),
        formatter_class=_EpilogUnwrapped,
    )
    ap.add_argument("--version", action="version", version=f"armature-studio {_version()}")
    sub = ap.add_subparsers(dest="cmd", title="commands", metavar="COMMAND")

    p_mod = sub.add_parser("modules", help="list the installed modules and what each is for")
    p_mod.add_argument("--json", action="store_true", help="machine-readable output")

    p_chk = sub.add_parser(
        "check",
        help="import every module and report what resolved",
        description="Import every SURFACE module, probe function-local dependencies, "
                    "and report what resolved (exits 0 if ok, 1 on missing/broken modules).",
        epilog=CHECK_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_chk.add_argument("--json", action="store_true", help="machine-readable output")

    p_where = sub.add_parser("where", help="print where the docs and the render scripts live")
    p_where.add_argument("--json", action="store_true", help="machine-readable output")

    # Gate CANON — the five subcommands tools/canon_gate.py exposes, on the installed
    # console script (F-4b9ee614). Nested under `canon` so the top-level `check`
    # (import probe) keeps its name.
    _canon_shared = argparse.ArgumentParser(
        add_help=False, description="shared canon flags"
    )
    _canon_shared.add_argument(
        "--roots", dest="_sub_roots", metavar="ROOTS", action="append", default=None,
        help="a canon root directory to search; repeatable")
    _canon_shared.add_argument(
        "--census", dest="_sub_census", metavar="CENSUS", default=None,
        help="override census JSON")

    p_canon = sub.add_parser(
        "canon",
        help="Gate CANON: resolve, coverage, check, spend, or list subjects",
        description=(
            "Gate CANON at the command line: resolve a subject to its canon, measure "
            "coverage, check a prompt, run the spend gate every payload builder "
            "calls before authoring a submission, or list census subjects."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_canon.add_argument("--roots", action="append", default=None,
                         help="a canon root directory to search; repeatable")
    p_canon.add_argument("--census", default=None, help="override census JSON")
    canon_sub = p_canon.add_subparsers(
        dest="canon_cmd", required=True,
        metavar="{resolve,coverage,check,spend,subjects}")

    p_res = canon_sub.add_parser(
        "resolve", parents=[_canon_shared],
        help="name the canon file a subject resolves to",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    p_res.add_argument("--subject", required=True,
                       help="census subject id whose canon surfaces file is resolved")
    p_res.add_argument("--json", action="store_true", help="machine-readable output")
    p_res.set_defaults(_canon_func=_cmd_canon_resolve)

    p_cov = canon_sub.add_parser(
        "coverage", parents=[_canon_shared],
        help="report what a canon file covers",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    p_cov.add_argument("--canon", required=True, help="the canon file to measure")
    p_cov.add_argument("--json", action="store_true", help="machine-readable output")
    p_cov.set_defaults(_canon_func=_cmd_canon_coverage)

    p_cchk = canon_sub.add_parser(
        "check", parents=[_canon_shared],
        help="check a prompt against a canon; spends nothing",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    p_cchk.add_argument("--subject", default=None,
                        help="census subject id to resolve (mutually exclusive with --canon)")
    p_cchk.add_argument("--canon", default=None,
                        help="canon surfaces JSON file instead of resolving --subject")
    p_cchk.add_argument("--prompt", required=True,
                        help="prompt text to check against the canon surfaces")
    p_cchk.add_argument("--json", action="store_true", help="machine-readable output")
    p_cchk.set_defaults(_canon_func=_cmd_canon_check)

    p_spend = canon_sub.add_parser(
        "spend", parents=[_canon_shared],
        help="the spend gate every payload builder calls",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    from . import canon as _canon_mod
    _canon_mod.add_spend_flags(p_spend)
    p_spend.add_argument("--prompt", dest="prompt", required=True,
                         help="the prompt that will actually be sent; this is gated")
    p_spend.add_argument(
        "--out", default=None,
        help="preflight a target spend directory (must be absent or empty; writes nothing to disk)")
    p_spend.add_argument("--json", action="store_true", help="machine-readable output")
    p_spend.set_defaults(_canon_func=_cmd_canon_spend)

    p_subj = canon_sub.add_parser(
        "subjects", parents=[_canon_shared],
        help="list census subjects (ARMED vs IDENTITY_ONLY) from gate_census_table",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    p_subj.add_argument("--json", action="store_true", help="machine-readable output")
    p_subj.set_defaults(_canon_func=_cmd_canon_subjects)

    # Gate id → module reverse index over SURFACE + _gates_carried (F-9a78b722).
    p_gates = sub.add_parser(
        "gates",
        help="map a halt receipt gate id to its SURFACE module",
        description=(
            "Reverse of `armature modules --json` gates lists: given a gate id "
            "from a halt record (ROUTE, PAIR, CANON, …), name the module that "
            "raises it."),
    )
    p_gates.add_argument("--gate", default=None,
                         help="one gate id to resolve (omit to list all)")
    p_gates.add_argument("--json", action="store_true", help="machine-readable output")

    # Gate ROUTE / PAIR — load a saved/API graph and run verify (F-656ac783).
    from .route_gates import (
        RULED_COMPONENTS as _RULED_COMPONENTS,
        known_hosted_tiers as _known_hosted_tiers,
    )
    _hosted_tier_help = (
        "hosted tier name when the graph carries no pixel latent; "
        f"known: {', '.join(_known_hosted_tiers())}"
    )
    _excluded_keys = sorted(
        k for k, v in _RULED_COMPONENTS.items() if v.get("verdict") == "EXCLUDED"
    )
    p_ver = sub.add_parser(
        "verify",
        help="Gate ROUTE/PAIR: load a graph and admit it before credits are spent",
        description=(
            "Run Gate ROUTE / PAIR on a saved or API-format graph. Pure CPython — "
            "no Blender. Reuses the frame/hosted-tier/attribution kwargs builders pass."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_ver.add_argument("graph", help="path to a saved or API-format graph JSON")
    p_ver.add_argument("--family", default="wan",
                       help="generator family or G1 profile name (default: wan)")
    p_ver.add_argument("--frame", default=None,
                       help="width,height,length to supply to Gate L "
                            "(argparse eats leading minus signs: pass --frame=W,H,L)")
    p_ver.add_argument("--hosted-tier", default=None, dest="hosted_tier",
                       help=_hosted_tier_help,
                       metavar="TIER")
    p_ver.add_argument(
        "--allow", action="append", default=None,
        help="EXCLUDED methodology component key to waive (repeatable; valid keys: "
             + ", ".join(_excluded_keys) + ")")
    p_ver.add_argument(
        "--attribution", default=None,
        help="JSON object or list of attribution entries for CONDITIONAL rows "
             "(required keys per entry: component, creditor, source, text)")
    p_ver.add_argument("--carries-no-sampler", action="store_true",
                       dest="carries_no_sampler",
                       help="assert the graph is not expected to carry a sampler")
    p_ver.add_argument("--json", action="store_true", help="machine-readable output")

    # Shot-spec preflight — schema (+ optional G1 / asset sha256) before Blender (F-6a125ca5).
    p_spec = sub.add_parser(
        "spec",
        help="shot-spec preflight: schema check, optional G1 and asset check",
        description=(
            "Validate a shot spec under plain CPython before a Blender render. "
            "Wraps shotspec.load_spec; asset.path existence and asset.sha256 pinning "
            "are unchecked unless --asset is passed, and G1 runs when --g1 is passed."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    spec_sub = p_spec.add_subparsers(dest="spec_cmd", required=True,
                                     metavar="{check}")
    p_spec_chk = spec_sub.add_parser(
        "check",
        help="load and normalise a shot spec; optionally run --g1 and --asset",
        description=(
            "Load and normalise a shot spec JSON. Note: asset.path existence and "
            "asset.sha256 pinning are not checked unless --asset is passed."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_spec_chk.add_argument("spec", help="path to a shot-spec JSON file")
    p_spec_chk.add_argument(
        "--g1", action="store_true",
        help="also run Gate G1 on resolution.width/height and frames.count "
             "(requires a concrete G1 profile name, not bare family 'wan')")
    p_spec_chk.add_argument(
        "--asset", action="store_true",
        help="also run shotspec.resolve_asset to verify asset.path exists and matches asset.sha256")
    p_spec_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_spec_chk.set_defaults(_spec_func=_cmd_spec_check)

    # Gate DONOR — grade a clip before lift (F-debb7f91).
    p_donor = sub.add_parser(
        "donor",
        help="Gate DONOR: grade a clip for baseline fitness before lift",
        description=(
            "Ask whether a clip is fit to be a baseline. Reuses frame_paths, "
            "mean_consecutive_frame_difference, ankle_framing, and gate_donor. "
            "Detection rows come from a JSON file (lift_clip's detection_raw.json "
            "shape, or a bare list of rows) — this command does not run MediaPipe."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    donor_sub = p_donor.add_subparsers(dest="donor_cmd", required=True,
                                       metavar="{check}")
    p_donor_chk = donor_sub.add_parser(
        "check",
        help="run Gate DONOR on a frames directory + detection JSON",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_donor_chk.add_argument("--frames", required=True,
                             help="directory of numerically named PNG frames")
    p_donor_chk.add_argument(
        "--detection", required=True,
        help="detection JSON: a list of rows, or {\"rows\": [...]} "
             "(lift_clip detection_raw.json)")
    p_donor_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_donor_chk.set_defaults(_donor_func=_cmd_donor_check)

    a = ap.parse_args(argv)
    if hasattr(a, "_sub_roots") and a._sub_roots:
        a.roots = list(a.roots or []) + list(a._sub_roots)
    if hasattr(a, "_sub_census") and a._sub_census is not None:
        a.census = a._sub_census

    if a.cmd == "modules":
        if a.json:
            print(json.dumps([{"module": m, "purpose": d, "gates": _gates_carried(m)}
                              for m, d in SURFACE], indent=2, allow_nan=False))
        else:
            col_w = max(17, max((len(m) for m, _ in SURFACE), default=15) + 2)
            print(f"armature_core — {len(SURFACE)} modules\n")
            for m, d in SURFACE:
                _print_module_row(m, d, col_w=col_w)
        return 0

    if a.cmd == "gates":
        return _cmd_gates(a)

    if a.cmd == "check":
        rows = [_probe(m) for m, _ in SURFACE]
        # `needs-blender` is the one expected condition outside Blender. Every other
        # non-`ok` row is a broken install — including `needs-cv2` / `needs-PIL`, which
        # say the module imports and its functions cannot run. Reporting those as
        # resolved is what made this command worthless on a clean-venv wheel install.
        missing = [r["module"] for r in rows
                   if r["status"] not in ("ok", "needs-blender")]
        if a.json:
            # `modules` stays the module -> status map it has always been, so a consumer
            # keyed on it is unchanged; `module_rows` carries the whole row, including the
            # exception type and message this command used to discard. `missing` stays the
            # id list.
            print(json.dumps({"version": _version(),
                              "modules": {r["module"]: r["status"] for r in rows},
                              "module_rows": rows,
                              "missing": missing}, indent=2, allow_nan=False))
        else:
            col_w = max((len(r["module"]) for r in rows), default=15) + 2
            print(f"armature-studio {_version()}\n")
            for r in rows:
                print(f"  {r['module']:<{col_w}}{r['status']}")
                # `needs-blender` is EXPECTED outside Blender — say so in the same words
                # `armature where` already prints, not as an exception line that sits next
                # to "all modules resolved" and reads as a broken install.
                if r["status"] == "needs-blender":
                    print(f"  {'':<{col_w}}render scripts run inside Blender, "
                          f"from a repo checkout")
                elif r["status"].startswith("needs-"):
                    deps = r["status"][len("needs-"):].split("/")
                    hints = [f"{d} -> {_PYPI_PACKAGE_HINTS[d]}"
                             for d in deps if d in _PYPI_PACKAGE_HINTS]
                    if hints:
                        print(f"  {'':<{col_w}}install from PyPI: {', '.join(hints)}")
                elif r["error"]:
                    # The CAUSE, beside the module. Suppress the parenthetical when
                    # `missing_root` is already inside `message` — for ModuleNotFoundError
                    # `str(exc)` IS "No module named '<root>'", so appending the same
                    # fact duplicated the line the operator reads first.
                    cause = f"{r['error']}: {r['message']}"
                    root = r["missing_root"]
                    if root and root not in (r["message"] or ""):
                        cause += f" (no module named {root!r})"
                    print(f"  {'':<{col_w}}{cause}")
            print()
            print("all modules resolved" if not missing
                  else f"UNRESOLVED: {', '.join(missing)}")
        # A broken install is a broken install and the exit code says so.
        return 1 if missing else 0

    if a.cmd == "where":
        render_cmd = "blender -b -P tools/render_turnaround.py -- --glb X.glb --out D"
        if a.json:
            print(json.dumps({
                "docs": DOCS,
                "repo": REPO,
                "render": render_cmd,
            }, indent=2, allow_nan=False))
            return 0
        print(f"docs     {DOCS}")
        print(f"repo     {REPO}")
        print("render   scripts run inside Blender, from a repo checkout:")
        print(f"         {render_cmd}")
        return 0

    if a.cmd == "canon":
        return _run_subcommand("CANON", a._canon_func, a)

    if a.cmd == "verify":
        return _run_subcommand("VERIFY", _cmd_verify, a)

    if a.cmd == "spec":
        return _run_subcommand("SPEC", a._spec_func, a)

    if a.cmd == "donor":
        return _run_subcommand("DONOR", a._donor_func, a)

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
