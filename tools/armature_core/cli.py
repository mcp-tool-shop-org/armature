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
    "scipy": "scipy",
    "pygltflib": "pygltflib",
}


def _emit_halt_stdlib(prefix, exc, *, tool=None):
    """Pure-stdlib fallback matching ``parts.emit_halt`` when numpy/parts is unavailable."""
    import math
    import traceback

    from .errors import ArmatureError, GateFailure

    def _keysafe(value, _seen=None):
        if _seen is None:
            _seen = set()
        if isinstance(value, (dict, list, tuple)):
            if id(value) in _seen:
                return "<circular>"
            _seen = _seen | {id(value)}
        if isinstance(value, dict):
            return {str(k): _keysafe(v, _seen) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_keysafe(v, _seen) for v in value]
        if isinstance(value, float) and not math.isfinite(value):
            return repr(value)
        return value

    standins = str.maketrans({
        "\u2264": "<=",
        "\u2265": ">=",
        "\u2260": "!=",
        "\u2026": "...",
    })

    def _standins(text):
        return (text if isinstance(text, str) else str(text)).translate(standins)

    def _clause_first(evidence):
        if not isinstance(evidence, dict) or "clause" not in evidence:
            return evidence
        return {
            "clause": evidence["clause"],
            **{k: v for k, v in evidence.items() if k != "clause"},
        }

    def _printable(line):
        text = line if isinstance(line, str) else str(line)
        enc = getattr(sys.stdout, "encoding", None)
        if not isinstance(enc, str) or not enc:
            return text
        errors = getattr(sys.stdout, "errors", None)
        try:
            text.encode(enc, errors if isinstance(errors, str) and errors else "strict")
            return text
        except (UnicodeError, LookupError, TypeError, ValueError):
            pass
        try:
            return text.encode(enc, "backslashreplace").decode(enc, "replace")
        except (UnicodeError, LookupError, TypeError, ValueError):
            return text.encode("ascii", "backslashreplace").decode("ascii")

    if isinstance(exc, GateFailure):
        _code, _outcome = 2, "HALTED \u2014 a gate fired"
    elif isinstance(exc, ArmatureError):
        _code, _outcome = 2, "REFUSED \u2014 the tool declined to proceed"
    else:
        _code, _outcome = 1, "FAILED \u2014 an unhandled error"

    name = prefix.lower() if tool is None else tool
    _sentinel = {
        "tool": name,
        "outcome": _standins(_outcome),
        "gate": None,
        "evidence": None,
        "error": type(exc).__name__,
        "message": "the halt line could not be built",
    }
    _line = json.dumps(_sentinel)
    try:
        if _code == 1:
            traceback.print_exc()
        _detail = getattr(exc, "evidence", None)
        _evidence = _keysafe(_detail) if isinstance(_detail, dict) else None
        _sentinel = {
            "tool": name,
            "outcome": _standins(_outcome),
            "gate": getattr(exc, "gate", None),
            "evidence": _clause_first(_evidence),
            "error": type(exc).__name__,
            "message": _standins(str(exc)),
        }
        _line = json.dumps(_sentinel, default=str, allow_nan=False, ensure_ascii=False)
    except BaseException:  # noqa: BLE001, S110
        pass
    finally:
        try:
            print(_printable(prefix + "_HALT " + _line))
        except BaseException:  # noqa: BLE001, S110
            pass
    return _code


def _halt(prefix, exc):
    """Print `<PREFIX>_HALT` with the six-key receipt and return the exit code."""
    try:
        from .parts import emit_halt
    except (ImportError, ModuleNotFoundError):
        return _emit_halt_stdlib(prefix, exc)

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


def _reject_non_finite_json(token):
    raise ValueError(f"non-finite JSON constant {token!r} is not permitted")


def _wrap_line(text, *, indent="", width=80):
    return textwrap.fill(
        str(text), width=width, initial_indent=indent, subsequent_indent=indent,
        break_long_words=False, break_on_hyphens=False,
    )


def _print_wrapped_kv(label, value, *, width=80, label_w=18):
    col_w = max(label_w, len(label) + 2)
    prefix = f"  {label:<{col_w}}"
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(v) for v in value) if value else "-"
    elif value is None:
        text = "-"
    else:
        text = str(value)
    body_w = max(16, width - len(prefix))
    lines = textwrap.wrap(
        text, width=body_w, break_long_words=False, break_on_hyphens=False,
    ) or ["-"]
    print(prefix + lines[0])
    hang = " " * len(prefix)
    for line in lines[1:]:
        print(hang + line)


def _strip_underscore_keys(obj):
    if isinstance(obj, dict):
        return {
            k: _strip_underscore_keys(v)
            for k, v in obj.items()
            if not str(k).startswith("_")
        }
    if isinstance(obj, list):
        return [_strip_underscore_keys(v) for v in obj]
    return obj


def _parse_attribution_json(raw_text, *, label, RG):
    try:
        raw = json.loads(raw_text, parse_constant=_reject_non_finite_json)
    except (json.JSONDecodeError, ValueError) as err:
        raise RG.RouteGate(
            f"{label} is not valid JSON: {err}",
            {"gate": "ROUTE", "andon": "RouteGate",
             "clause": "unreadable_attribution", "source": label, "error": str(err)},
        ) from None
    if isinstance(raw, dict):
        return (raw,)
    if isinstance(raw, list) and all(isinstance(item, dict) for item in raw):
        return tuple(raw)
    raise RG.RouteGate(
        f"{label} must decode to a JSON object or list of attribution objects",
        {"gate": "ROUTE", "andon": "RouteGate",
         "clause": "unreadable_attribution", "source": label,
         "got": type(raw).__name__},
    )


def _cmd_verify(args):
    from . import route_gates as RG

    if args.attribution is not None and args.attribution_file is not None:
        raise RG.RouteGate(
            "--attribution and --attribution-file are mutually exclusive; pass only one",
            {"gate": "ROUTE", "andon": "RouteGate",
             "clause": "unreadable_attribution",
             "conflict": ["--attribution", "--attribution-file"]},
        )

    graph = RG.load_graph(args.graph)
    frame = _parse_frame(args.frame) if args.frame else None
    attribution = ()
    if args.attribution_file is not None:
        try:
            with open(args.attribution_file, encoding="utf-8") as fh:
                raw_text = fh.read()
        except (OSError, UnicodeDecodeError) as err:
            raise RG.RouteGate(
                f"--attribution-file {args.attribution_file!r} could not be read: {err}",
                {"gate": "ROUTE", "andon": "RouteGate",
                 "clause": "unreadable_attribution",
                 "path": str(args.attribution_file), "error": str(err)},
            ) from None
        attribution = _parse_attribution_json(
            raw_text, label=f"--attribution-file {args.attribution_file!r}", RG=RG
        )
    elif args.attribution is not None:
        attribution = _parse_attribution_json(
            args.attribution, label="--attribution", RG=RG
        )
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
        "camera_type": (spec.get("camera") or {}).get("type"),
        "channels": list(spec.get("channels") or []),
        "render_engine": (spec.get("render") or {}).get("engine"),
        "animation": (spec.get("subject") or {}).get("animation"),
        "resolution": dict(spec.get("resolution") or {}),
        "frames": dict(spec.get("frames") or {}),
        "passthrough_keys": dict(spec.get("_passthrough_keys") or {}),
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
    if getattr(args, "show_normalised", False):
        payload["normalised"] = _strip_underscore_keys(spec)
    if args.json:
        print(json.dumps(payload, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps({k: v for k, v in payload.items()
                      if k not in ("cmd",)}, indent=2, default=str, allow_nan=False))
    return _ok("SPEC", payload)


def _cmd_spec_schema(args):
    """Inspect allowed shot-spec blocks, enums, and defaults."""
    from . import shotspec as SS

    schema_doc = {
        "cmd": "schema",
        "spec_version": SS.SPEC_VERSION,
        "spec_keys": {k: list(v) for k, v in SS.SPEC_KEYS.items()},
        "known_channels": list(SS.KNOWN_CHANNELS),
        "known_camera_types": list(SS.KNOWN_CAMERA_TYPES),
        "camera_path_key_fields": list(SS.CAMERA_PATH_KEY_FIELDS),
        "known_engines": list(SS.KNOWN_ENGINES),
        "animation_modes": list(SS.ANIMATION_MODES),
        "passthrough_prefix": SS.PASSTHROUGH_PREFIX,
        "defaults": SS.DEFAULTS,
    }
    if args.json:
        print(json.dumps(schema_doc, indent=2, default=str, allow_nan=False))
        return 0
    print(f"shotspec schema (spec_version={SS.SPEC_VERSION})")
    print("\nSPEC_KEYS")
    block_w = max((len(k) for k in SS.SPEC_KEYS), default=14) + 2
    for block, keys in SS.SPEC_KEYS.items():
        _print_wrapped_kv(block, list(keys), label_w=block_w)
    print("\nENUMS")
    _print_wrapped_kv("channels", list(SS.KNOWN_CHANNELS), label_w=24)
    _print_wrapped_kv("camera_types", list(SS.KNOWN_CAMERA_TYPES), label_w=24)
    _print_wrapped_kv("camera_path_keys", list(SS.CAMERA_PATH_KEY_FIELDS), label_w=24)
    _print_wrapped_kv("render_engines", list(SS.KNOWN_ENGINES), label_w=24)
    _print_wrapped_kv("animation_modes", list(SS.ANIMATION_MODES), label_w=24)
    _print_wrapped_kv("passthrough_prefix", SS.PASSTHROUGH_PREFIX, label_w=24)
    print("\nDEFAULTS")
    for section, val in SS.DEFAULTS.items():
        if isinstance(val, dict):
            for sub_k, sub_v in val.items():
                _print_wrapped_kv(f"{section}.{sub_k}", json.dumps(sub_v), label_w=26)
        else:
            _print_wrapped_kv(section, json.dumps(val), label_w=26)
    return _ok("SPEC", {"cmd": "schema", "spec_version": SS.SPEC_VERSION,
                        "blocks": sorted(SS.SPEC_KEYS)})


def _cmd_weights_check(args):
    """Run Gate MEASURE_WEIGHT on a local measurement weight file."""
    from . import measure_weights as MW

    ruling = MW.parse_ruling_json(args.ruling, flag="--ruling") if args.ruling is not None else None
    ev = MW.gate_measurement_weight(
        args.path,
        repo_id=args.repo_id,
        revision=args.revision,
        ruling=ruling,
    )
    if args.json:
        print(json.dumps(ev, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(ev, indent=2, default=str, allow_nan=False))
    return _ok("MEASURE_WEIGHT", {
        "cmd": "check",
        "verdict": ev.get("verdict"),
        "repo_id": ev.get("repo_id"),
        "revision": ev.get("revision"),
        "filename": ev.get("filename"),
        "sha256": ev.get("sha256"),
    })


def _cmd_weights_list(args):
    """List MEASUREMENT_WEIGHTS and DISTINCTIVE_BANNED_STEMS with 90-day advisory status."""
    from . import measure_weights as MW

    cat = MW.list_weights_catalog(as_of=args.as_of)
    if args.json:
        print(json.dumps(cat, indent=2, default=str, allow_nan=False))
        return 0

    weights = cat["weights"]
    stems = cat["distinctive_banned_stems"]
    print(f"MEASUREMENT_WEIGHTS ({len(weights)} rows, as of {cat['as_of']}, "
          f"{cat['advisory_days']}d advisory)")
    repo_w = max((len(str(r["repo_id"] or "")) for r in weights), default=16) + 2
    verd_w = max((len(str(r["verdict"] or "")) for r in weights), default=10) + 2
    sha_w = max((len(str(r["sha256_status"] or "")) for r in weights), default=8)
    for r in weights:
        if 2 + repo_w + verd_w + sha_w <= 80:
            print(f"  {r['repo_id']:<{repo_w}}{r['verdict']:<{verd_w}}{r['sha256_status']}")
        else:
            print(_wrap_line(r["repo_id"], indent="  "))
            print(f"    {r['verdict']:<{verd_w}}{r['sha256_status']}")
        age_tag = "PAST_ADVISORY" if r["past_advisory_days"] else "in-date"
        adv = r["licence_advisory_after"] or "-"
        detail = (
            f"rev={r['revision']}  file={r['filename']}  "
            f"licence={r['licence']}  fetched={r['fetched']}  "
            f"advisory_after={adv}  {age_tag}"
        )
        print(_wrap_line(detail, indent="    "))

    print(f"\nDISTINCTIVE_BANNED_STEMS ({len(stems)} stems)")
    stem_w = max((len(str(s["stem"])) for s in stems), default=12) + 2
    for s in stems:
        age_tag = "PAST_ADVISORY" if s["past_advisory_days"] else "in-date"
        adv = s["licence_advisory_after"] or "-"
        row_line = f"  {s['stem']:<{stem_w}}{s['verdict']:<{verd_w}}{adv}  {age_tag}"
        if len(row_line) <= 80:
            print(row_line)
        else:
            print(f"  {s['stem']}")
            print(f"    {s['verdict']:<{verd_w}}{adv}  {age_tag}")
        detail = f"licence={s['licence']}  fetched={s['fetched']}"
        print(_wrap_line(detail, indent="    "))

    return _ok("MEASURE_WEIGHT", {
        "cmd": "list",
        "as_of": cat["as_of"],
        "n_weights": len(weights),
        "n_banned_stems": len(stems),
    })


def _cmd_shot_measure(args):
    """Run Tier A camera error and optional masked identity diagnostics."""
    from . import shotdiag as SD

    prepared = SD.prepare_shot_diagnostics(
        frames_dir=args.frames,
        out_path=args.out,
        render_run=args.render_run,
        static=bool(args.static),
        masks_dir=args.masks,
        lens_mm=args.lens_mm,
        sensor_mm=args.sensor_mm,
        label=args.label,
        floor_frames_dir=args.floor_frames,
        reference=args.reference,
        decoy_reference=args.decoy_reference,
        decoy_label=args.decoy_label,
        dinov2_weights=args.dinov2_weights,
        weight_ruling=args.weight_ruling,
        overwrite=bool(args.overwrite),
    )
    SD.write_shot_record(args.out, prepared["record"])
    if args.json:
        out_doc = dict(prepared["record"])
        out_doc["out"] = prepared["ok"]["out"]
        out_doc["summary"] = prepared["summary"]
        print(json.dumps(out_doc, indent=2, default=str, allow_nan=False))
        return 0
    return _ok("MEASURE_SHOT", prepared["ok"])


def _annotate_route_hits(hits, RG, today):
    out = []
    for hit in hits:
        rec = dict(hit)
        fetched = rec.get("fetched")
        adv = RG.licence_advisory_after(fetched)
        age_days = RG.licence_age_days(fetched, today=today)
        rec["licence_advisory_after"] = adv
        rec["age_days"] = age_days
        rec["past_advisory_days"] = bool(
            age_days is not None and age_days > RG.LICENCE_ADVISORY_DAYS
        )
        out.append(rec)
    return out


def _cmd_routes_check_weight(args):
    """Query route_gates rulings, gated families, and 90-day advisory dates for a weight/class."""
    from . import route_gates as RG

    today = RG._today()
    name_hits = _annotate_route_hits(RG.rulings_for(args.name), RG, today)
    class_hits = (
        _annotate_route_hits(RG.rulings_for_class(args.node_class), RG, today)
        if args.node_class
        else []
    )
    gated_families = list(RG.gated_families_of(args.name, node_class=args.node_class))
    unclassified = list(
        RG.unclassified_gated_families_of(args.name, node_class=args.node_class)
    )

    all_hits = sorted(
        name_hits + class_hits,
        key=lambda r: (-RG.VERDICT_RANK.get(r.get("verdict"), 0), str(r.get("matched_on"))),
    )
    if all_hits:
        verdict = all_hits[0]["verdict"]
    elif unclassified:
        verdict = "UNCLASSIFIED_GATED_FAMILY"
    else:
        verdict = "NOT IN THIS TABLE"

    advisory_by_row = {
        h["matched_on"]: h["licence_advisory_after"]
        for h in all_hits
        if h.get("matched_on")
    }
    dated_adv = sorted(d for d in advisory_by_row.values() if d)
    payload = {
        "cmd": "check-weight",
        "name": args.name,
        "node_class": args.node_class,
        "verdict": verdict,
        "rulings": name_hits,
        "class_rulings": class_hits,
        "gated_families": gated_families,
        "unclassified_gated_families": unclassified,
        "licence_advisory_after": dated_adv[0] if dated_adv else None,
        "advisory_after_by_row": advisory_by_row,
    }
    if args.json:
        print(json.dumps(payload, indent=2, default=str, allow_nan=False))
        return 0

    _print_wrapped_kv("name", args.name, label_w=28)
    if args.node_class:
        _print_wrapped_kv("class", args.node_class, label_w=28)
    _print_wrapped_kv("verdict", verdict, label_w=28)
    _print_wrapped_kv("gated_families", gated_families, label_w=28)
    _print_wrapped_kv("unclassified_gated_families", unclassified, label_w=28)
    _print_wrapped_kv("licence_advisory_after", payload["licence_advisory_after"], label_w=28)
    for label, hits in (("name_rulings", name_hits), ("class_rulings", class_hits)):
        if not hits:
            continue
        print(f"\n{label} ({len(hits)})")
        for h in hits:
            adv = h["licence_advisory_after"] or "-"
            age_tag = "PAST_ADVISORY" if h["past_advisory_days"] else "in-date"
            print(_wrap_line(
                f"{h['matched_on']}  {h['verdict']}  fetched={h.get('fetched')}  "
                f"advisory_after={adv}  {age_tag}",
                indent="  ",
            ))
            _print_wrapped_kv("licence", h.get("licence"), label_w=12)
            if h.get("reason"):
                _print_wrapped_kv("reason", h.get("reason"), label_w=12)

    return _ok("ROUTE", {
        "cmd": "check-weight",
        "name": args.name,
        "node_class": args.node_class,
        "verdict": verdict,
        "n_rulings": len(name_hits),
        "n_class_rulings": len(class_hits),
        "unclassified_gated_families": unclassified,
    })


def _cmd_routes_profiles(args):
    """List G1 generator profiles, Gate L family rules, and hosted tier rules."""
    from . import gates as G
    from . import route_gates as RG

    profiles = [
        {**prof.as_dict(), "family": RG.PROFILE_FAMILY.get(name)}
        for name, prof in sorted(G.GENERATOR_PROFILES.items())
    ]
    gen_rules = {k: dict(v) for k, v in sorted(RG.GENERATOR_RULES.items())}
    hosted_rules = {
        tier: {
            "resolutions": list(row["resolutions"]),
            "ratios": list(row["ratios"]),
            "duration_s": list(row["duration_s"]),
            "measured": row["measured"],
        }
        for tier, row in sorted(RG.HOSTED_TIER_RULES.items())
    }
    payload = {
        "cmd": "profiles",
        "generator_profiles": profiles,
        "profile_family": dict(sorted(RG.PROFILE_FAMILY.items())),
        "generator_rules": gen_rules,
        "hosted_tier_rules": hosted_rules,
    }
    if args.json:
        print(json.dumps(payload, indent=2, default=str, allow_nan=False))
        return 0

    print(f"GENERATOR_PROFILES ({len(profiles)})")
    prof_w = max((len(p["name"]) for p in profiles), default=16) + 2
    fam_w = max((len(str(p["family"] or "-")) for p in profiles), default=6) + 2
    for p in profiles:
        row = (
            f"  {p['name']:<{prof_w}}{p['family'] or '-'!s:<{fam_w}}"
            f"div={p['dim_divisor']}  frames={p['frame_form']}  max={p['max_frames']}"
        )
        print(row if len(row) <= 80 else _wrap_line(row.strip(), indent="  "))

    print(f"\nGENERATOR_RULES ({len(gen_rules)})")
    for fam, rule in gen_rules.items():
        print(_wrap_line(
            f"{fam}  div={rule['dim_multiple']}  frames={rule['frame_form']}  "
            f"max={rule['max_frames']}",
            indent="  ",
        ))

    print(f"\nHOSTED_TIER_RULES ({len(hosted_rules)})")
    for tier, row in hosted_rules.items():
        print(f"  {tier}")
        _print_wrapped_kv("resolutions", row["resolutions"], label_w=14)
        _print_wrapped_kv("ratios", row["ratios"], label_w=14)
        _print_wrapped_kv("duration_s", row["duration_s"], label_w=14)
        _print_wrapped_kv("measured", row["measured"], label_w=14)

    return _ok("ROUTE", {
        "cmd": "profiles",
        "n_profiles": len(profiles),
        "n_families": len(gen_rules),
        "n_hosted_tiers": len(hosted_rules),
    })


def _cmd_routes_rulings(args):
    """List RULED_COMPONENTS and GATED_WEIGHT_FAMILIES with 90-day advisory status."""
    from . import route_gates as RG

    cat = RG.rulings_catalog(advisory_only=bool(args.advisory_only), as_of=args.as_of)
    if args.json:
        print(json.dumps(cat, indent=2, default=str, allow_nan=False))
        return 0

    rows = cat["ruled_components"]
    print(f"RULED_COMPONENTS ({len(rows)} rows, as of {cat['as_of']}, "
          f"{cat['advisory_days']}d advisory)")
    key_w = max((len(str(r["key"])) for r in rows), default=16) + 2
    verd_w = max((len(str(r["verdict"])) for r in rows), default=11) + 2
    for r in rows:
        adv = r["licence_advisory_after"] or "-"
        age_tag = (
            f"ADVISORY ({r['age_days']}d)"
            if r["past_advisory_days"]
            else f"in-date ({r['age_days']}d)"
        )
        if 2 + key_w + verd_w + len(adv) + 2 + len(age_tag) <= 80:
            print(f"  {r['key']:<{key_w}}{r['verdict']:<{verd_w}}{adv}  {age_tag}")
        else:
            print(_wrap_line(r["key"], indent="  "))
            print(f"    {r['verdict']:<{verd_w}}{adv}  {age_tag}")
        print(_wrap_line(f"licence={r['licence']}  fetched={r['fetched']}", indent="    "))

    if not cat["advisory_only"]:
        fams = cat["gated_weight_families"]
        print(f"\nGATED_WEIGHT_FAMILIES ({len(fams)} families)")
        fam_w = max((len(f["family"]) for f in fams), default=14) + 2
        for f in fams:
            cleared = len(f["cleared_patterns"])
            line = f"  {f['family']:<{fam_w}}{f['label']}  (cleared={cleared})"
            if len(line) <= 80:
                print(line)
            else:
                print(f"  {f['family']}")
                print(_wrap_line(f"{f['label']}  (cleared={cleared})", indent="    "))

    return _ok("ROUTE", {
        "cmd": "rulings",
        "as_of": cat["as_of"],
        "advisory_only": cat["advisory_only"],
        "n_ruled_components": len(rows),
        "n_gated_families": len(cat["gated_weight_families"]),
    })


def _cmd_routes_attribution(args):
    """Emit CONDITIONAL attribution entries for a graph without running verify."""
    from . import route_gates as RG

    graph = RG.load_graph(args.graph)
    keys = RG.conditional_component_keys(graph)
    entries = [RG.attribution_entry_for(k) for k in keys]
    if args.json:
        print(json.dumps(entries, indent=2, default=str, allow_nan=False))
        return 0
    if not entries:
        print("no CONDITIONAL components requiring attribution")
    else:
        print(f"CONDITIONAL attribution entries ({len(entries)})")
        for entry in entries:
            print(f"\n  component  {entry['component']}")
            _print_wrapped_kv("creditor", entry.get("creditor"), label_w=12)
            _print_wrapped_kv("kind", entry.get("kind"), label_w=12)
            _print_wrapped_kv("source", entry.get("source"), label_w=12)
            _print_wrapped_kv("text", entry.get("text"), label_w=12)
    return _ok("ROUTE", {
        "cmd": "attribution",
        "graph": os.path.abspath(args.graph),
        "conditional_keys": keys,
        "n_entries": len(entries),
    })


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


def _cmd_review(args):
    """Validate, export Markdown, or launch the local MP4 Review Desk."""
    from pathlib import Path

    from . import review_desk as RD

    desk = Path(args.desk)
    if args.check:
        summary = RD.validate_catalog(desk)
        if args.json:
            print(json.dumps(summary, indent=2, default=str, allow_nan=False))
            return 0
        print(json.dumps(summary, indent=2, default=str, allow_nan=False))
        return _ok("REVIEW", {"cmd": "check", **summary})

    if args.export_md:
        md = RD.export_ledger_markdown(
            desk,
            title=args.title,
            include_unjudged=bool(args.include_unjudged),
        )
        out_path = None
        if args.out:
            out_path = os.path.abspath(args.out)
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_text(md, encoding="utf-8")
        if args.json:
            print(json.dumps({
                "cmd": "export-md",
                "desk_dir": str(desk.resolve()),
                "out": out_path,
                "markdown": md,
            }, indent=2, default=str, allow_nan=False))
            return 0
        if out_path is None:
            print(md, end="")
        return _ok("REVIEW", {
            "cmd": "export-md",
            "desk_dir": str(desk.resolve()),
            "out": out_path,
            "bytes": len(md.encode("utf-8")),
        })

    srv = RD.start_review_desk(
        desk,
        host=args.host,
        port=args.port,
        title=args.title,
        serve_forever=False,
    )
    host_str = str(args.host).strip()
    host_url = f"[{host_str}]" if ":" in host_str and not host_str.startswith("[") else host_str
    print(f"REVIEW_DESK_LIVE http://{host_url}:{srv.server_port} desk={desk.resolve()}", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


def _cmd_arachnid_inspect(args):
    """Inspect or verify an ARACHNID_PMBANK_v1 binary file with CRC32 receipt."""
    from . import arachnid_mocap as AM

    info = AM.inspect_arachnid_pmbank(args.pmbank)
    if args.json:
        print(json.dumps(info, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(info, indent=2, default=str, allow_nan=False))
    return _ok("ARACHNID", {
        "cmd": args.arachnid_cmd,
        "path": info["path"],
        "byte_len": info["byte_len"],
        "crc32_hex": info["crc32_hex"],
        "cadence_hz": info["cadence_hz"],
    })


def _cmd_mocap_contact(args):
    from . import grasp, grasp_gltf

    result = grasp_gltf.audit_mount(args.glb, args.clip, args.primary, args.secondary,
                                   args.offset_mm, tolerance_mm=args.tolerance_mm,
                                   holds=args.hold, substeps=args.substeps)
    grasp.require_grip(result)
    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    return _ok("MOCAP_GATE", result)


def _cmd_mocap_take(args):
    from . import mocap_take

    if args.mocap_gate_cmd == "prepare":
        result = mocap_take.prepare(
            actor=args.actor, motion=args.motion, clip=args.clip, frames=args.frames,
            out=args.out, camera=args.camera, control=args.control, model=args.model,
            prompt=args.prompt, fps=args.fps, start_s=args.start_s, seed=args.seed,
            strength=args.strength)
    else:
        result = mocap_take.compare(args.left, args.right)
    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    return _ok("MOCAP_GATE", result)


def _cmd_mocap_gate_check(args):
    """Run Gate MOCAP_QUALITY on a SOMA77 .npz lift."""
    from . import mocap_quality_gate as MQG

    if args.report_only:
        raw = MQG.audit_soma77_mocap_quality(
            args.npz,
            max_ankle_speed_mps=args.max_speed,
            max_ankle_accel_mps2=args.max_accel,
            min_hip_travel_m=args.min_hip_travel,
            min_contralateral_corr=args.min_contralateral_corr,
        )
        ev = {k: v for k, v in raw.items() if k != "bad_mask_30fps"}
    else:
        ev = MQG.gate_mocap_quality(
            args.npz,
            max_ankle_speed_mps=args.max_speed,
            max_ankle_accel_mps2=args.max_accel,
            min_hip_travel_m=args.min_hip_travel,
            min_contralateral_corr=args.min_contralateral_corr,
            allow_partial_clean_windows=bool(args.allow_partial),
        )
    if args.json:
        print(json.dumps(ev, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(ev, indent=2, default=str, allow_nan=False))
    return _ok("MOCAP_GATE", {
        "cmd": "check",
        "file": ev["file"],
        "passed_full_clip": ev["passed_full_clip"],
        "clean_frame_ratio": ev["clean_frame_ratio"],
    })


def _cmd_wan22_emit_graph(args):
    """Emit validated Split-Expert Wan 2.2 ComfyUI workflow JSON dry-run."""
    from pathlib import Path

    from . import wan22_local_driver as W22

    bundle = W22.emit_split_expert_bundle(
        args.mode,
        args.prompt,
        width=args.width,
        height=args.height,
        length=args.length,
        seed=args.seed,
        start_image=args.start_image,
        tag=args.tag,
        steps=args.steps,
        split_step=args.split_step,
        cfg=args.cfg,
        shift=args.shift,
        neg_text=args.neg,
    )
    out_path = None
    if args.out:
        out_path = os.path.abspath(args.out)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(
            json.dumps(bundle, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(bundle, indent=2, default=str, allow_nan=False))
        return 0
    if out_path is None:
        print(json.dumps(bundle, indent=2, default=str, allow_nan=False))
    return _ok("WAN22", {
        "cmd": "emit-graph",
        "mode": bundle["mode"],
        "expected_frames": bundle["expected_frames"],
        "passes": len(bundle["passes"]),
        "out": out_path,
    })


def _cmd_multimorph_mocap(args):
    """Run multi-morphology .pmbank codecs, geodesic rig compilers, video trackers, IK, or mesh audit."""
    from . import multimorph_mocap as MM

    doc, summary = MM.run_multimorph_cli_action(
        inspect_pmbank=args.inspect_pmbank,
        pack_preset=args.pack_preset,
        rig_glb=args.rig_glb,
        track_video=args.track_video,
        synthesize=bool(args.synthesize),
        audit_glb=args.audit_glb,
        morphology=args.morphology,
        out_path=args.out,
        span_m=args.span_m,
        glb_path=args.glb,
        pmbank_items=args.pmbank,
        min_duration_s=args.min_duration_s,
        max_edge_stretch=args.max_edge_stretch,
        min_floor_y=args.min_floor_y,
    )
    if args.json:
        print(json.dumps(doc, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(doc, indent=2, default=str, allow_nan=False))
    return _ok("MULTIMORPH_MOCAP", summary)


def _cmd_clip_scan(args):
    """Run Gate CLIP_SCAN across all animation clips in a rigged GLB."""
    from . import glb_clip_scanner as GCS

    result = GCS.gate_clip_scan(
        args.glb,
        max_tri_pairs=args.max_tri_pairs,
        min_floor_mm=args.min_floor_mm,
        frame_stride=args.stride,
        include_tris=bool(args.include_tris),
    )
    if args.json:
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(result, indent=2, default=str, allow_nan=False))
    return _ok("CLIP_SCAN", {
        "cmd": "clip-scan",
        "ok": True,
        "glb": result["glb"],
        "clip_count": result["clip_count"],
    })


def _cmd_pmbank(args):
    """Inspect or verify any studio .pmbank binary file under Gate PMBANK."""
    from . import pmbank_inspect as PI

    info = PI.inspect_pmbank(args.file)
    if args.json:
        print(json.dumps(info, indent=2, default=str, allow_nan=False))
        return 0
    print(json.dumps(info, indent=2, default=str, allow_nan=False))
    return _ok("PMBANK", {
        "cmd": args.pmbank_cmd,
        "ok": True,
        "path": info["path"],
        "format": info["format"],
        "byte_len": info["byte_len"],
        "crc32_hex": info["crc32_hex"],
    })


def _load_track_any(path_str: str, fps: float = 60.0):
    from . import procedural as PM

    if str(path_str).lower().endswith(".glb"):
        return PM.track_from_glb(path_str, fps=fps)
    return PM.track_from_npz(path_str)


def _cmd_procedural(args):
    from . import procedural as PM

    subcmd = args.proc_cmd
    if subcmd == "license-check":
        res = PM.gate_mocap_backend_license(
            args.backend,
            detector=args.detector,
            source_license=args.source_license,
            offline_only=not args.allow_online,
            block_smplx=not args.allow_smplx,
        )
        if args.json:
            print(json.dumps(res, indent=2, sort_keys=True, allow_nan=False))
            return 0
        return _ok("PROCEDURAL", {"cmd": "license-check", **res})

    if subcmd == "fit":
        tr = _load_track_any(args.input_path, fps=args.fps)
        r_tr = _load_track_any(args.rough, fps=args.fps) if args.rough else None
        spec = PM.fit_procedural_motion(
            tr,
            rough_track=r_tr,
            hermite_tol_deg=args.hermite_tol_deg,
            max_harmonics=args.max_harmonics,
            residual_threshold_deg=args.residual_threshold_deg,
        )
        PM.save_procedural_spec(spec, args.out)
        summary = {
            "cmd": "fit",
            "out": str(args.out),
            "spec_hash": spec["spec_hash"],
            "metrics": spec["metrics"],
            "shared_cyclic": spec["timing"]["shared_cyclic"],
        }
        if args.json:
            print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
            return 0
        return _ok("PROCEDURAL", summary)

    if subcmd == "verify":
        spec = PM.load_procedural_spec(args.spec)
        res = PM.verify_procedural_spec(spec)
        if args.json:
            print(json.dumps(res, indent=2, sort_keys=True, allow_nan=False))
            return 0
        return _ok("PROCEDURAL", {"cmd": "verify", **res})

    if subcmd == "tune":
        spec = PM.load_procedural_spec(args.spec)
        muts = []
        if args.cadence_hz is not None:
            muts.append({"op": "set_cadence_hz", "value": args.cadence_hz})
        if args.stride_scale is not None:
            muts.append({"op": "scale_stride", "value": args.stride_scale})
        if args.amplitude_scale is not None:
            muts.append({"op": "scale_amplitude", "value": args.amplitude_scale})
        if args.fluidity_blend is not None:
            muts.append({"op": "set_fluidity_blend", "value": args.fluidity_blend})
        if args.spring_damping is not None:
            muts.append({"op": "set_spring_damping", "value": args.spring_damping})
        if args.enforce_loop:
            muts.append({"op": "enforce_loop_closure", "value": True})
        tuned = PM.tune_procedural_spec(spec, muts)
        PM.save_procedural_spec(tuned, args.out)
        summary = {
            "cmd": "tune",
            "out": str(args.out),
            "parent_spec_hash": tuned["parent_spec_hash"],
            "spec_hash": tuned["spec_hash"],
        }
        if args.json:
            print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
            return 0
        return _ok("PROCEDURAL", summary)

    if subcmd == "compile":
        spec = PM.load_procedural_spec(args.spec)
        rep = PM.inject_procedural_glb(
            spec,
            args.target_glb,
            args.out_glb,
            zero_clip_gate=args.zero_clip_gate,
        )
        if args.out_pmbank:
            rep["pmbank"] = PM.export_procedural_to_pmbank(spec, args.out_pmbank)
        if args.json:
            print(json.dumps(rep, indent=2, default=str, sort_keys=True, allow_nan=False))
            return 0
        return _ok("PROCEDURAL", {"cmd": "compile", **rep})
    return 0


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
    ("gates", ("pure predicates that RAISE; no bpy, no I/O — gates: G1, G2, G4, G5, G6, "
               "R, B, S")),
    ("route_gates", "graph-level gates: ROUTE, PAIR"),
    ("canon", ("surface-keyed character statement, both-direction router, fail-closed "
               "spend — Gate CANON")),
    ("canon_census", "which subjects have a surfaces file, as data — Gate CANON"),
    ("rig_gates", "rig and skeleton gates: N, P, D"),
    ("donor_gate", "Gate DONOR — is this clip fit to be a baseline before anything is lifted"),
    ("shotspec", "the shot-spec contract: schema, load, resolve, hash"),
    ("subject", "what a subject asset is, as a number rather than as a filename"),
    ("framing", "camera framing and projection, perspective and orthographic — Gate PIN"),
    ("turnaround", "turnaround planning, the projection plan — gates: TURN, ALPHA, CROP"),
    ("startframe", ("start-frame measurement: silhouette extent, mask bbox — "
                    "gates: WHOLE, ALPHA, BACKDROP")),
    ("channels", "channel maths: normalization, edge derivation, encoding"),
    ("openpose", "the OpenPose-18 convention"),
    ("aapose", "AAPose stick construction"),
    ("landmarks", "landmark extraction — Gate FACING"),
    ("lift_solve", ("land 33 MediaPipe-topology landmarks on the 22-bone rig, as rotations "
                    "— Gate SOLVE")),
    ("joints", "joint and skeleton maths"),
    ("binding", "procedural rigid-per-segment skinning, testable without bpy"),
    ("grasp", "double-wall five-finger binding and bounded two-handed IK — Gate GRASP"),
    ("grasp_gltf", "pygltflib skin/accessor and 60 Hz LINEAR grasp writers"),
    ("glb_rig_compiler", "pure-Python GLB rig and mesh-graph compiler"),
    ("so3_flow_and_inertializer", "SO(3) flow, C2 foot IK, FOH and pmbank maths — Gate PMBANK"),
    ("gltf_multiclip_baker", "canonical rig preparation and 60 Hz multi-clip GLB baking"),
    ("sprint86_pose_compiler", "measured biped and eight-leg production pose compiler"),
    ("gate_smoothness_sparc_ldlj", "SPARC/LDLJ gait smoothness and licence checks"),
    ("gate_gait_naturalness", "21-clause kinematic gait-naturalness and dual-order BARS auditor"),
    ("mesh_extremity_gate", "batched-LBS extremity and garment measurements"),
    ("production_round2", "real-asset trajectory conversion and serialized audits"),
    ("production_round2_driver", "staged Round-2 multi-asset certification entry point"),
    ("mocap_retarget", "chord-compensated 120 Hz mocap retargeting maths for UniRig GLBs"),
    ("mocap_glb_retarget", "hybrid 3D mocap, GEM-X/SOMA77 lift, and pmbank retargeter"),
    ("mocap_take", "prepare and compare offline video-controlled motion takes"),
    ("foot_head_stabilizer", "humanoid 3-rocker reverse-foot solver and vestibulo-ocular head stabilizer"),
    ("mocap_quality_gate", "multi-cycle ensemble .pmbank distiller and lift audit — Gate MOCAP_QUALITY"),
    ("wan22_local_driver", "pure-stdlib split-expert Wan 2.2 A14B FP8 + LightX2V ComfyUI driver"),
    ("arachnid_mocap", "8-leg overhead tracker, ARACHNID_PMBANK_v1 codec, 6-gate claw IK — Gate ARACHNID_MOCAP"),
    ("multimorph_mocap", ("quadruped, serpent & winged-biped .pmbank codecs, geodesic rigs, "
                          "and 60 Hz IK — Gate MULTIMORPH_MOCAP")),
    ("glb_clip_scanner", ("all-parts deformed triangle-triangle and floor intersection "
                          "scanner for rigged GLBs — Gate CLIP_SCAN")),
    ("pmbank_inspect", ("unified .pmbank codec inspector and CRC32 verifier across all "
                        "studio formats — Gate PMBANK")),
    ("procedural", ("procedural AI-mocap distillation, symbolic tuning, and CUBICSPLINE "
                    "GLB/Blender 5.2 compiler — Gate PROCEDURAL")),
    ("garment_sim", "24-bone radial garment skirt compiler, Verlet coat drape, and VRMC_springBone exporter"),
    ("self_collision_ik", "parallel-leaf arm twist, rigid armor purification, HEMA wrist IK, and round-trip audit — Gate GRASP"),
    ("review_desk", "localhost-only stdlib HTTP MP4 review desk and atomic ledger exporter"),
    ("rig_audit", "character GLB rig readiness grader and multi-backend comparison"),
    ("pose_check", "pure-NumPy GLB linear-blend-skinning FK deformation stress tester"),
    ("parts", "split a shell mesh into rigid per-segment parts — gates: PARTS, RIGID, D"),
    ("posearc", "authored performances for the procedural wire subject"),
    ("walk", ("the gait model — a walk, a stop and an emote, as numbers — "
              "gates: GAIT, CADENCE")),
    ("resample", "control-sequence resampling — Gate RESAMPLE"),
    ("assembly", ("the assembly graph: frames in, one VIDEO out, no partner credit — "
                  "gates: ASSEMBLY, CASCADE")),
    ("sitelist", "the registered site list, as data"),
    ("clipstats", "clip statistics"),
    ("clipcompare", "clip comparison"),
    ("measure_weights", "licence load gate for local measurement weights — Gate MEASURE_WEIGHT"),
    ("shotdiag", "shot diagnostics: Tier A camera error and masked identity"),
    ("external_rig", "inspect and adapt external multi-limb rigged GLBs without bpy"),
    ("creature_arc", "C1-continuous creature motion-arc trajectories and shot-spec builder"),
    ("glb", "GLB reading helpers — gates: ATLAS, RELIFT"),
    ("pngio", "a dependency-free PNG writer"),
    ("errors", ("the exception types the gates raise — gates: G1, G2, G4, G5, G6, R, B, S, "
                "N, P, D, CANON, ROUTE, PAIR, DONOR, MEASURE_WEIGHT, GRASP, "
                "MOCAP_QUALITY, ARACHNID_MOCAP, MULTIMORPH_MOCAP, CLIP_SCAN, PMBANK, PROCEDURAL")),
    ("blender_scene", ("the only module that imports bpy — needs Blender's interpreter — "
                       "gates: COMPOSITOR, FRAME")),
]


def _version():
    """The installed version, or a marker when running from a source checkout."""
    try:
        from importlib.metadata import version

        return version("armature-studio")
    except Exception:  # noqa: BLE001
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
        return sorted({
            m.group(1) for m in re.finditer(
                r'^\s*gate\s*=\s*"([A-Z][A-Z0-9_]*)"', text, re.MULTILINE)
            if m.group(1) != "G?"
        })
    try:
        mod = importlib.import_module(f"armature_core.{name}")
    except Exception:  # noqa: BLE001 — a broken module still lists as a row with no gates
        return []
    # errors re-exports ROUTE/PAIR/DONOR lazily (F-77ed7f42); force-bind so vars() sees them.
    if name == "errors" and hasattr(mod, "_bind_reexports"):
        mod._bind_reexports()
    return sorted({
        obj.gate
        for obj in vars(mod).values()
        if isinstance(obj, type)
        and issubclass(obj, GateFailure)
        and obj is not GateFailure
        and getattr(obj, "gate", None)
        and obj.gate != "G?"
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
            elif isinstance(child, ast.ImportFrom) and child.level == 0 and child.module:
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

    p_mod = sub.add_parser("modules", help="list installed modules and their purposes")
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

    p_where = sub.add_parser("where", help="print where docs and render scripts live")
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
        help="Gate CANON: resolve, coverage, check, spend",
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
        help="map a halt gate id to its SURFACE module",
        description=(
            "Reverse of `armature modules --json` gates lists: given a gate id "
            "from a halt record (ROUTE, PAIR, CANON, …), name the module that "
            "raises it."),
    )
    p_gates.add_argument("--gate", default=None,
                         help="one gate id to resolve (omit to list all)")
    p_gates.add_argument("--json", action="store_true", help="machine-readable output")

    # Gate ROUTE / PAIR — load a saved/API graph and run verify (F-656ac783).
    from .route_gates import RULED_COMPONENTS as _RULED_COMPONENTS
    from .route_gates import known_hosted_tiers as _known_hosted_tiers
    _hosted_tier_help = (
        "hosted tier name when the graph carries no pixel latent; "
        f"known: {', '.join(_known_hosted_tiers())}"
    )
    _excluded_keys = sorted(
        k for k, v in _RULED_COMPONENTS.items() if v.get("verdict") == "EXCLUDED"
    )
    p_ver = sub.add_parser(
        "verify",
        help="Gate ROUTE/PAIR: admit a graph before spend",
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
             "(mutually exclusive with --attribution-file; required keys per entry: "
             "component, creditor, source, text)")
    p_ver.add_argument(
        "--attribution-file", default=None, dest="attribution_file", metavar="PATH",
        help="path to a JSON file containing an attribution object or list "
             "(mutually exclusive with --attribution)")
    p_ver.add_argument("--carries-no-sampler", action="store_true",
                       dest="carries_no_sampler",
                       help="assert the graph is not expected to carry a sampler")
    p_ver.add_argument("--json", action="store_true", help="machine-readable output")

    # Shot-spec preflight — schema (+ optional G1 / asset sha256) before Blender (F-6a125ca5).
    p_spec = sub.add_parser(
        "spec",
        help="shot-spec preflight: schema, G1, and asset",
        description=(
            "Validate a shot spec under plain CPython before a Blender render. "
            "Wraps shotspec.load_spec; asset.path existence and asset.sha256 pinning "
            "are unchecked unless --asset is passed, and G1 runs when --g1 is passed."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    spec_sub = p_spec.add_subparsers(dest="spec_cmd", required=True,
                                     metavar="{check,schema}")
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
    p_spec_chk.add_argument(
        "--show-normalised", action="store_true", dest="show_normalised",
        help="emit the full normalised spec (internal _-prefixed keys stripped)")
    p_spec_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_spec_chk.set_defaults(_spec_func=_cmd_spec_check)

    p_spec_sch = spec_sub.add_parser(
        "schema",
        help="inspect allowed shot-spec keys, enums, and defaults",
        description="Print SPEC_KEYS, KNOWN_CHANNELS, KNOWN_CAMERA_TYPES, KNOWN_ENGINES, "
                    "ANIMATION_MODES, and DEFAULTS from armature_core.shotspec.",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_spec_sch.add_argument("--json", action="store_true", help="machine-readable output")
    p_spec_sch.set_defaults(_spec_func=_cmd_spec_schema)

    # Gate DONOR — grade a clip before lift (F-debb7f91).
    p_donor = sub.add_parser(
        "donor",
        help="Gate DONOR: grade clip fitness before lift",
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

    # Gate MEASURE_WEIGHT — verify or inspect local measurement weights (F-4d6e8b62).
    p_weights = sub.add_parser(
        "weights",
        help="Gate MEASURE_WEIGHT: check weights or rulings",
        description=(
            "Check local measurement weight files offline via SHA-256 and inspect "
            "MEASUREMENT_WEIGHTS / DISTINCTIVE_BANNED_STEMS with 90-day advisory aging."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    weights_sub = p_weights.add_subparsers(
        dest="weights_cmd", required=True, metavar="{check,list}"
    )
    p_weights_chk = weights_sub.add_parser(
        "check",
        help="run Gate MEASURE_WEIGHT on a local measurement weight file",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_weights_chk.add_argument("path", help="local path to a measurement weight file")
    p_weights_chk.add_argument(
        "--repo-id", default=None, dest="repo_id",
        help="declared repository id (e.g. facebook/dinov2-base)")
    p_weights_chk.add_argument(
        "--revision", default=None,
        help="declared pinned revision / commit hash")
    p_weights_chk.add_argument(
        "--ruling", default=None,
        help="JSON object for CONDITIONAL rows (required keys: by, date, scope, licence_clause)")
    p_weights_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_weights_chk.set_defaults(_weights_func=_cmd_weights_check)

    p_weights_lst = weights_sub.add_parser(
        "list",
        help="list MEASUREMENT_WEIGHTS and DISTINCTIVE_BANNED_STEMS with advisory dates",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_weights_lst.add_argument(
        "--as-of", default=None, dest="as_of", metavar="YYYY-MM-DD",
        help="ISO date to evaluate 90-day advisory aging against (default: UTC today)")
    p_weights_lst.add_argument("--json", action="store_true", help="machine-readable output")
    p_weights_lst.set_defaults(_weights_func=_cmd_weights_list)

    # Shot diagnostics — Tier A camera error and optional masked identity (F-eeb81702).
    p_shot = sub.add_parser(
        "shot",
        help="Tier A camera error and masked identity",
        description=(
            "Run Tier A two-view camera error and optional masked DINOv2 identity "
            "diagnostics on lossless NNNNN.png frames. Report-only — gates nothing."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    shot_sub = p_shot.add_subparsers(
        dest="shot_cmd", required=True, metavar="{measure}"
    )
    p_shot_meas = shot_sub.add_parser(
        "measure",
        help="measure camera error and optional masked identity for a shot",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_shot_meas.add_argument(
        "--frames", required=True,
        help="directory of numerically named lossless NNNNN.png generated frames")
    p_shot_meas.add_argument(
        "--out", required=True,
        help="path to write the shot diagnostics JSON record")
    p_shot_meas.add_argument(
        "--render-run", default=None, dest="render_run",
        help="stage_render run directory holding manifest.json, optional spec.json, and mask/")
    p_shot_meas.add_argument(
        "--static", action="store_true",
        help="declare a Static camera request (identity GT pose; reports pixel parallax)")
    p_shot_meas.add_argument(
        "--masks", default=None,
        help="optional directory of numbered NNNNN.png character masks overriding stage_render mask/")
    p_shot_meas.add_argument(
        "--lens-mm", default=None, dest="lens_mm",
        help="camera focal length in mm (defaults to stage_render spec.json or 50.0)")
    p_shot_meas.add_argument(
        "--sensor-mm", default=None, dest="sensor_mm",
        help="camera sensor width in mm (defaults to stage_render spec.json or 36.0)")
    p_shot_meas.add_argument(
        "--label", default="shot",
        help="label written into the diagnostics record (default: shot)")
    p_shot_meas.add_argument(
        "--floor-frames", default=None, dest="floor_frames",
        help="optional directory of numbered NNNNN.png render frames for the F0 instrument floor")
    p_shot_meas.add_argument(
        "--reference", default=None,
        help="optional authored RGBA reference PNG or directory to include masked identity")
    p_shot_meas.add_argument(
        "--decoy-reference", default=None, dest="decoy_reference",
        help="authored RGBA reference PNG or directory of a distinct canonical character")
    p_shot_meas.add_argument(
        "--decoy-label", default="decoy", dest="decoy_label",
        help="name of the decoy canonical character recorded in the identity block")
    p_shot_meas.add_argument(
        "--dinov2-weights", default=None, dest="dinov2_weights",
        help="local path to DINOv2 model.safetensors (checked by Gate MEASURE_WEIGHT)")
    p_shot_meas.add_argument(
        "--weight-ruling", default=None, dest="weight_ruling",
        help="JSON object for CONDITIONAL weights (required keys: by, date, scope, licence_clause)")
    p_shot_meas.add_argument(
        "--overwrite", action="store_true",
        help="allow replacing an existing --out file")
    p_shot_meas.add_argument("--json", action="store_true", help="machine-readable output")
    p_shot_meas.set_defaults(_shot_func=_cmd_shot_measure)

    # Route inspection — rulings, profiles, and graph attribution requirements (F-58aa8f98).
    p_routes = sub.add_parser(
        "routes",
        help="inspect route rulings, profiles, attribution",
        description=(
            "Inspect route_gates licence rulings, gated weight families, G1/hosted-tier "
            "profiles, and graph CONDITIONAL attribution entries offline."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    routes_sub = p_routes.add_subparsers(
        dest="routes_cmd", required=True,
        metavar="{check-weight,profiles,rulings,attribution}",
    )
    p_routes_chk = routes_sub.add_parser(
        "check-weight",
        help="query rulings_for, rulings_for_class, and gated families for a weight/path",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_routes_chk.add_argument("name", help="weight filename or path to classify")
    p_routes_chk.add_argument(
        "--class", default=None, dest="node_class", metavar="NODE_CLASS",
        help="optional ComfyUI node class name to check via rulings_for_class")
    p_routes_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_routes_chk.set_defaults(_routes_func=_cmd_routes_check_weight)

    p_routes_prof = routes_sub.add_parser(
        "profiles",
        help="list G1 generator profiles, Gate L family rules, and hosted tier envelopes",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_routes_prof.add_argument("--json", action="store_true", help="machine-readable output")
    p_routes_prof.set_defaults(_routes_func=_cmd_routes_profiles)

    p_routes_rul = routes_sub.add_parser(
        "rulings",
        help="list RULED_COMPONENTS and GATED_WEIGHT_FAMILIES with 90-day advisory status",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_routes_rul.add_argument(
        "--advisory-only", action="store_true", dest="advisory_only",
        help="show only rows past the 90-day LICENCE_ADVISORY_DAYS horizon")
    p_routes_rul.add_argument(
        "--as-of", default=None, dest="as_of", metavar="YYYY-MM-DD",
        help="ISO date to evaluate 90-day advisory aging against (default: today)")
    p_routes_rul.add_argument("--json", action="store_true", help="machine-readable output")
    p_routes_rul.set_defaults(_routes_func=_cmd_routes_rulings)

    p_routes_attr = routes_sub.add_parser(
        "attribution",
        help="emit attribution_entry_for objects for CONDITIONAL components in a graph",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_routes_attr.add_argument("graph", help="path to a saved or API-format graph JSON")
    p_routes_attr.add_argument("--json", action="store_true", help="machine-readable output")
    p_routes_attr.set_defaults(_routes_func=_cmd_routes_attribution)

    # Studio MP4 Review Desk — validate, export Markdown, or launch localhost server.
    p_rev = sub.add_parser(
        "review",
        help="MP4 Review Desk: check, export, or serve",
        description=(
            "Validate a review desk catalog/ledger (--check), export a Markdown summary "
            "(--export-md), or launch the localhost-only HTTP MP4 Review Desk server."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_rev.add_argument("--desk", default=".", help="review desk directory holding catalog.json (default: .)")
    rev_mode = p_rev.add_mutually_exclusive_group()
    rev_mode.add_argument("--check", action="store_true", help="validate catalog & ledger non-blocking")
    rev_mode.add_argument("--export-md", action="store_true", dest="export_md",
                          help="export Markdown ledger summary non-blocking")
    p_rev.add_argument("--include-unjudged", action="store_true", dest="include_unjudged",
                       help="include UNJUDGED clips in Markdown export")
    p_rev.add_argument("--out", default=None, help="optional output path when using --export-md")
    p_rev.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    p_rev.add_argument("--port", type=int, default=8792, help="bind port 0..65535 (default: 8792; 0 selects ephemeral port)")
    p_rev.add_argument("--title", default="Armature · MP4 Review Desk",
                       help="desk page/export title (default: Armature · MP4 Review Desk)")
    p_rev.add_argument("--json", action="store_true", help="machine-readable output")

    # Arachnid ARACHNID_PMBANK_v1 inspector & CRC32 verifier.
    p_arach = sub.add_parser(
        "arachnid",
        help="Gate ARACHNID_MOCAP: inspect/verify .pmbank",
        description=(
            "Verify ARACHNID_PMBANK_v1 magic, 1,052-byte length, CRC32 integrity, "
            "duty factors (beta), metachronal phases (phi), and cadence."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    arach_sub = p_arach.add_subparsers(
        dest="arachnid_cmd", required=True, metavar="{inspect,verify}"
    )
    for _acmd, _ahelp in (
        ("inspect", "inspect an ARACHNID_PMBANK_v1 file and emit cadence/beta/phi JSON"),
        ("verify", "verify an ARACHNID_PMBANK_v1 file CRC32 and schema"),
    ):
        p_asub = arach_sub.add_parser(
            _acmd, help=_ahelp, epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped
        )
        p_asub.add_argument("pmbank", help="path to an ARACHNID_PMBANK_v1 binary file")
        p_asub.add_argument("--json", action="store_true", help="machine-readable output")
        p_asub.set_defaults(_arachnid_func=_cmd_arachnid_inspect)

    # Gate MOCAP_QUALITY — physical audit on a raw SOMA77 .npz lift.
    p_mgate = sub.add_parser(
        "mocap-gate",
        help="prepare motion takes, compare inputs and audit SOMA77 lifts",
        description=(
            "Prepare video controls offline, compare two takes, or run Gate MOCAP_QUALITY "
            "over a SOMA77 walking capture."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    mgate_sub = p_mgate.add_subparsers(
        dest="mocap_gate_cmd", required=True, metavar="{prepare,compare,contact,check}"
    )
    contact = mgate_sub.add_parser(
        "contact", help="check a prop-local mount at and between shared LINEAR keys",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    contact.add_argument("glb", help="single-skin GLB with a named animation")
    contact.add_argument("--clip", required=True)
    contact.add_argument("--primary", default="SOCKET_weapon_r", help="driving skin joint")
    contact.add_argument("--secondary", default="SOCKET_pommel_l", help="measured skin joint")
    contact.add_argument("--offset-mm", required=True, type=float, nargs=3, metavar=("X", "Y", "Z"))
    contact.add_argument("--tolerance-mm", required=True, type=float)
    contact.add_argument("--hold", action="append", nargs=2, type=int, metavar=("START", "END"),
                         help="inclusive zero-based held key range, repeat after a release")
    contact.add_argument("--substeps", type=int, default=2, help="samples per key interval (1 to 8)")
    contact.add_argument("--json", action="store_true", help="machine-readable output")
    contact.set_defaults(_mocap_gate_func=_cmd_mocap_contact)
    take = mgate_sub.add_parser(
        "prepare", help="stage a private ComfyUI VACE graph and ordered PNG controls offline",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    take.add_argument("--actor", required=True, help="source character GLB")
    take.add_argument("--motion", required=True, help="GLB containing the rough animation")
    take.add_argument("--clip", required=True, help="unique animation name in the motion GLB")
    take.add_argument("--frames", required=True, help="folder of consecutive numbered PNG controls")
    take.add_argument("--control", required=True, choices=("depth", "pose", "edge"))
    take.add_argument("--camera", required=True, help="camera setup identifier")
    take.add_argument("--prompt", required=True, help="positive acting direction")
    take.add_argument("--model", choices=("vace-14b", "vace-1.3b"), default="vace-14b")
    take.add_argument("--fps", required=True, type=float, help="control frames per second")
    take.add_argument("--start-s", type=float, default=0., help="first control time in seconds")
    take.add_argument("--strength", type=float, default=1., help="VACE control strength in (0,1]")
    take.add_argument("--seed", required=True, type=int)
    take.add_argument("--out", required=True, help="new private take directory")
    take.add_argument("--json", action="store_true", help="machine-readable output")
    take.set_defaults(_mocap_gate_func=_cmd_mocap_take)
    pair = mgate_sub.add_parser(
        "compare", help="verify staged graphs and identify which take inputs changed",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped)
    pair.add_argument("left", help="first take directory")
    pair.add_argument("right", help="second take directory")
    pair.add_argument("--json", action="store_true", help="machine-readable output")
    pair.set_defaults(_mocap_gate_func=_cmd_mocap_take)
    p_mg_chk = mgate_sub.add_parser(
        "check",
        help="run Gate MOCAP_QUALITY on a SOMA77 .npz file",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_mg_chk.add_argument("npz", help="path to a SOMA77 .npz lift file")
    p_mg_chk.add_argument("--max-speed", type=float, default=3.8, dest="max_speed",
                          help="maximum permitted ankle speed in m/s (default: 3.8)")
    p_mg_chk.add_argument("--max-accel", type=float, default=78.0, dest="max_accel",
                          help="maximum permitted ankle acceleration in m/s^2 (default: 78.0)")
    p_mg_chk.add_argument("--min-hip-travel", type=float, default=0.35, dest="min_hip_travel",
                          help="minimum horizontal hip travel in meters (default: 0.35)")
    p_mg_chk.add_argument("--min-contralateral-corr", type=float, default=-0.25,
                          dest="min_contralateral_corr",
                          help="minimum foot/hand contralateral correlation (default: -0.25)")
    p_mg_chk.add_argument("--allow-partial", action="store_true", dest="allow_partial",
                          help="pass when clean stride windows remain despite isolated spikes")
    p_mg_chk.add_argument("--report-only", action="store_true", dest="report_only",
                          help="emit full audit report without halting on glitch spikes")
    p_mg_chk.add_argument("--json", action="store_true", help="machine-readable output")
    p_mg_chk.set_defaults(_mocap_gate_func=_cmd_mocap_gate_check)

    # Wan 2.2 Split-Expert ComfyUI workflow emitter (dry-run, zero GPU).
    p_w22 = sub.add_parser(
        "wan22",
        help="emit Split-Expert Wan 2.2 workflow JSON",
        description=(
            "Emit validated Split-Expert Wan 2.2 A14B FP8 + 4-step LightX2V ComfyUI API "
            "workflow graphs (SaveLatent -> POST /free -> LoadLatent + VAEDecodeTiled) "
            "without touching a GPU. Defaults: shift=8.0 for T2V, shift=5.0 for I2V. "
            "Note: at CFG=1.0 LightX2V ignores negative prompts, so put framing rules "
            "positively in --prompt."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    w22_sub = p_w22.add_subparsers(
        dest="wan22_cmd", required=True, metavar="{emit-graph}"
    )
    p_w22_emit = w22_sub.add_parser(
        "emit-graph",
        help="emit Split-Expert ComfyUI API workflow JSON bundle for t2v/i2v/10s",
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_w22_emit.add_argument("--mode", choices=["t2v", "i2v", "t2v_10s", "i2v_10s"], default="t2v",
                            help="workflow mode (default: t2v)")
    p_w22_emit.add_argument("--prompt", default="full body character walking steadily on level ground",
                            help="positive motion/framing prompt (CFG=1.0 ignores negative prompts)")
    p_w22_emit.add_argument("--width", type=int, default=832, help="width divisible by 16 (default: 832)")
    p_w22_emit.add_argument("--height", type=int, default=480, help="height divisible by 16 (default: 480)")
    p_w22_emit.add_argument("--length", type=int, default=81, help="4n+1 frame length (default: 81)")
    p_w22_emit.add_argument("--seed", type=int, default=880501, help="deterministic noise seed (default: 880501)")
    p_w22_emit.add_argument("--start-image", default="start.png", dest="start_image",
                            help="ComfyUI input image filename for i2v/i2v_10s modes (default: start.png)")
    p_w22_emit.add_argument("--tag", default="wan22", help="filename prefix tag (default: wan22)")
    p_w22_emit.add_argument("--steps", type=int, default=4, help="total sampler steps (default: 4)")
    p_w22_emit.add_argument("--split-step", type=int, default=2, dest="split_step",
                            help="high-to-low expert handoff step (default: 2)")
    p_w22_emit.add_argument("--cfg", type=float, default=1.0, help="CFG scale (default: 1.0)")
    p_w22_emit.add_argument("--shift", type=float, default=None,
                            help="ModelSamplingSD3 shift (default: 8.0 T2V, 5.0 I2V)")
    p_w22_emit.add_argument(
        "--neg",
        default="",
        help="optional negative prompt text (default: ''; ignored at CFG=1.0)",
    )
    p_w22_emit.add_argument("--out", default=None, help="optional path to write workflow JSON bundle")
    p_w22_emit.add_argument("--json", action="store_true", help="machine-readable output")
    p_w22_emit.set_defaults(_wan22_func=_cmd_wan22_emit_graph)

    # Multi-morphology monster mocap (.pmbank codecs, geodesic rigs, trackers, 60 Hz IK, deformed-mesh audit).
    # Declared as plain tuples here so `armature check` never imports numpy during parser setup.
    _mm_presets = (
        "quadruped_walk",
        "quadruped_trot",
        "quadruped_sprint",
        "serpent_slither",
        "serpent_sidewind",
        "serpent_strike",
        "winged_stalk",
        "winged_wair",
        "winged_hover",
    )
    _mm_morphs = ("quadruped", "serpentine", "winged_beast")
    p_mm = sub.add_parser(
        "multimorph-mocap",
        help="Gate MULTIMORPH_MOCAP: .pmbank & 60 Hz IK",
        description=(
            "Pack/inspect CRC32 multi-morphology .pmbank files (1,280 B quadruped, 1,184 B "
            "serpent, 1,408 B winged biped), compile surface-geodesic rigs, track creature "
            "silhouettes, synthesize 60 Hz LINEAR multi-clip GLBs, or audit deformed LBS meshes."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    mm_mode = p_mm.add_mutually_exclusive_group(required=True)
    mm_mode.add_argument("--inspect-pmbank", default=None, dest="inspect_pmbank", metavar="FILE",
                         help="auto-detect magic and verify CRC32/schema on a .pmbank file")
    mm_mode.add_argument(
        "--pack-preset", choices=list(_mm_presets), default=None, dest="pack_preset",
        help=(
            "pack one of the 9 canonical horde .pmbank presets (requires --out; "
            "'winged_wair' = winged walk-to-air transition, mode_flags=1 / flags=3)"
        ),
    )
    mm_mode.add_argument("--rig-glb", default=None, dest="rig_glb", metavar="IN.glb",
                         help="compile a geodesic creature rig onto IN.glb (requires --morphology and --out)")
    mm_mode.add_argument("--track-video", default=None, dest="track_video", metavar="VIDEO.mp4",
                         help="track silhouette cadence and lock ratio (requires --morphology)")
    mm_mode.add_argument("--synthesize", action="store_true",
                         help="synthesize 60 Hz LINEAR multi-clip GLB from --glb and --pmbank CLIP=PATH")
    mm_mode.add_argument("--audit-glb", default=None, dest="audit_glb", metavar="MOCAP.glb",
                         help="audit deformed LBS mesh edge stretch and floor clearance across all clips")
    p_mm.add_argument("--morphology", choices=list(_mm_morphs), default=None,
                      help="creature morphology: quadruped, serpentine, or winged_beast")
    p_mm.add_argument("--out", default=None, metavar="FILE",
                      help="output .pmbank or .glb path")
    p_mm.add_argument("--span-m", type=float, default=None, dest="span_m", metavar="FLOAT",
                      help="target canonical height/length span in meters")
    p_mm.add_argument("--glb", default=None, metavar="RIGGED.glb",
                      help="input rigged .glb path when running --synthesize")
    p_mm.add_argument("--pmbank", nargs="+", action="extend", default=None, metavar="CLIP_NAME=PATH",
                      help="one or more CLIP_NAME=PATH bindings when running --synthesize")
    p_mm.add_argument(
        "--min-duration-s",
        type=float,
        default=2.0,
        dest="min_duration_s",
        help="minimum synthesized clip duration in seconds (default: 2.0 for short CLI presets; Python API default is 10.0)",
    )
    p_mm.add_argument("--max-edge-stretch", type=float, default=8.0, dest="max_edge_stretch",
                      help="maximum deformed-to-rest triangle edge stretch ratio (default: 8.0)")
    p_mm.add_argument("--min-floor-y", type=float, default=-0.05, dest="min_floor_y",
                      help="minimum permitted deformed vertex Y coordinate in meters (default: -0.05)")
    p_mm.add_argument("--json", action="store_true", help="machine-readable output")

    # Gate CLIP_SCAN — all-parts LBS triangle intersection & floor clearance scanner.
    p_cscan = sub.add_parser(
        "clip-scan",
        help="Gate CLIP_SCAN: scan GLB clips for clipping",
        description=(
            "Scan every animation clip in a rigged GLB for non-adjacent deformed "
            "triangle-triangle intersections and non-foot floor clearance violations."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    p_cscan.add_argument("glb", help="path to a rigged animated .glb file")
    p_cscan.add_argument(
        "--max-tri-pairs", type=int, default=0, dest="max_tri_pairs",
        help="max allowed intersecting triangle pairs per frame (default: 0)",
    )
    p_cscan.add_argument(
        "--min-floor-mm", type=float, default=-2.0, dest="min_floor_mm",
        help="minimum non-foot floor clearance in mm (default: -2.0)",
    )
    p_cscan.add_argument(
        "--stride", type=int, default=2,
        help="frame scan stride >= 1 (default: 2)",
    )
    p_cscan.add_argument(
        "--include-tris", action="store_true", dest="include_tris",
        help="include worst-frame offending triangle indices in output",
    )
    p_cscan.add_argument("--json", action="store_true", help="machine-readable output")

    # Gate PMBANK — unified inspector/verifier across all studio .pmbank formats.
    p_pm = sub.add_parser(
        "pmbank",
        help="Gate PMBANK: inspect or verify .pmbank files",
        description=(
            "Auto-detect, inspect, and CRC32-verify any studio .pmbank binary "
            "(humanoid v0x0086, modular v0x0087, arachnid, quadruped, serpent, "
            "winged biped, or facial FACEB01)."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    pm_sub = p_pm.add_subparsers(
        dest="pmbank_cmd", required=True, metavar="{inspect,verify}"
    )
    for _pcmd, _phelp in (
        ("inspect", "inspect any studio .pmbank file and emit metadata JSON"),
        ("verify", "verify .pmbank magic, size, header fields, and CRC32"),
    ):
        p_psub = pm_sub.add_parser(
            _pcmd, help=_phelp, epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped
        )
        p_psub.add_argument("file", help="path to a studio .pmbank binary file")
        p_psub.add_argument("--json", action="store_true", help="machine-readable output")
        p_psub.set_defaults(_pmbank_func=_cmd_pmbank)

    # Gate PROCEDURAL — procedural AI-mocap distillation, tuning & CUBICSPLINE compiler.
    p_proc = sub.add_parser(
        "procedural",
        help="Gate PROCEDURAL: distill, tune, verify, or compile procedural mocap",
        description=(
            "Distill motion tracks into shared-phase Fourier/Hermite-Bezier/Spring equations, "
            "tune parameters symbolically, verify license & spec hashes, and compile glTF 2.0 "
            "CUBICSPLINE animations."),
        epilog=HALT_EPILOG,
        formatter_class=_EpilogUnwrapped,
    )
    proc_sub = p_proc.add_subparsers(
        dest="proc_cmd", required=True, metavar="{license-check,fit,verify,tune,compile}"
    )

    p_plic = proc_sub.add_parser(
        "license-check", help="verify mocap backend/detector commercial license ruling",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped,
    )
    p_plic.add_argument("--backend", required=True, help="mocap backend identifier")
    p_plic.add_argument("--detector", default="none", help="detector route (default: none)")
    p_plic.add_argument("--source-license", default="", dest="source_license",
                        help="SPDX license for recorded clips")
    p_plic.add_argument("--allow-online", action="store_true", dest="allow_online",
                        help="test flag: attempt online mode (refused for naver/anny)")
    p_plic.add_argument("--allow-smplx", action="store_true", dest="allow_smplx",
                        help="test flag: attempt smplx interop (refused)")
    p_plic.add_argument("--json", action="store_true", help="machine-readable output")
    p_plic.set_defaults(_proc_func=_cmd_procedural)

    p_pfit = proc_sub.add_parser(
        "fit", help="distill a .npz track or animated .glb into a ProceduralMotionSpec JSON",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped,
    )
    p_pfit.add_argument("--in", required=True, dest="input_path",
                        help="input .npz CanonicalMotionTrack or animated .glb")
    p_pfit.add_argument("--out", required=True, help="output .proc.json spec path")
    p_pfit.add_argument("--rough", default=None, help="optional rough-draft .npz/.glb for fluidity delta")
    p_pfit.add_argument("--fps", type=float, default=60.0, help="sampling FPS for .glb inputs (default: 60)")
    p_pfit.add_argument("--hermite-tol-deg", type=float, default=1.0, dest="hermite_tol_deg",
                        help="adaptive Hermite geodesic tolerance in degrees (default: 1.0)")
    p_pfit.add_argument("--max-harmonics", type=int, default=5, dest="max_harmonics",
                        help="maximum shared-phase Fourier harmonic order (default: 5)")
    p_pfit.add_argument("--residual-threshold-deg", type=float, default=2.0,
                        dest="residual_threshold_deg",
                        help="peak geodesic error threshold triggering residual fallback (default: 2.0)")
    p_pfit.add_argument("--json", action="store_true", help="machine-readable output")
    p_pfit.set_defaults(_proc_func=_cmd_procedural)

    p_pver = proc_sub.add_parser(
        "verify", help="verify ProceduralMotionSpec schema, SHA-256 hash, and license receipt",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped,
    )
    p_pver.add_argument("--spec", required=True, help="path to a .proc.json spec file")
    p_pver.add_argument("--json", action="store_true", help="machine-readable output")
    p_pver.set_defaults(_proc_func=_cmd_procedural)

    p_ptun = proc_sub.add_parser(
        "tune", help="apply symbolic mutations and mint a new immutable ProceduralMotionSpec",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped,
    )
    p_ptun.add_argument("--spec", required=True, help="input .proc.json spec file")
    p_ptun.add_argument("--out", required=True, help="output tuned .proc.json spec file")
    p_ptun.add_argument("--cadence-hz", type=float, default=None, dest="cadence_hz",
                        help="new shared cyclic cadence in Hz")
    p_ptun.add_argument("--stride-scale", type=float, default=None, dest="stride_scale",
                        help="root & leg stride scale factor")
    p_ptun.add_argument("--amplitude-scale", type=float, default=None, dest="amplitude_scale",
                        help="global harmonic/spline amplitude scale factor")
    p_ptun.add_argument("--fluidity-blend", type=float, default=None, dest="fluidity_blend",
                        help="AI fluidity residual blend s in [0.0, 1.5]")
    p_ptun.add_argument("--spring-damping", type=float, default=None, dest="spring_damping",
                        help="spring-damper damping ratio zeta in [0.10, 3.0]")
    p_ptun.add_argument("--enforce-loop", action="store_true", dest="enforce_loop",
                        help="enforce exact frame-0/frame-N loop closure")
    p_ptun.add_argument("--json", action="store_true", help="machine-readable output")
    p_ptun.set_defaults(_proc_func=_cmd_procedural)

    p_pcmp = proc_sub.add_parser(
        "compile", help="inject ProceduralMotionSpec CUBICSPLINE animation into a target .glb",
        epilog=HALT_EPILOG, formatter_class=_EpilogUnwrapped,
    )
    p_pcmp.add_argument("--spec", required=True, help="input .proc.json spec file")
    p_pcmp.add_argument("--target-glb", required=True, dest="target_glb",
                        help="canonical target character .glb")
    p_pcmp.add_argument("--out-glb", required=True, dest="out_glb",
                        help="output animated .glb path")
    p_pcmp.add_argument("--out-pmbank", default=None, dest="out_pmbank",
                        help="optional output v0x0086 .pmbank binary path")
    p_pcmp.add_argument("--zero-clip-gate", action="store_true", dest="zero_clip_gate",
                        help="run Gate CLIP_SCAN deformed-mesh intersection gate after injection")
    p_pcmp.add_argument("--json", action="store_true", help="machine-readable output")
    p_pcmp.set_defaults(_proc_func=_cmd_procedural)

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

    if a.cmd == "weights":
        return _run_subcommand("MEASURE_WEIGHT", a._weights_func, a)

    if a.cmd == "shot":
        return _run_subcommand("MEASURE_SHOT", a._shot_func, a)

    if a.cmd == "routes":
        return _run_subcommand("ROUTE", a._routes_func, a)

    if a.cmd == "review":
        return _run_subcommand("REVIEW", _cmd_review, a)

    if a.cmd == "arachnid":
        return _run_subcommand("ARACHNID", a._arachnid_func, a)

    if a.cmd == "mocap-gate":
        return _run_subcommand("MOCAP_GATE", a._mocap_gate_func, a)

    if a.cmd == "wan22":
        return _run_subcommand("WAN22", a._wan22_func, a)

    if a.cmd == "multimorph-mocap":
        return _run_subcommand("MULTIMORPH_MOCAP", _cmd_multimorph_mocap, a)

    if a.cmd == "clip-scan":
        return _run_subcommand("CLIP_SCAN", _cmd_clip_scan, a)

    if a.cmd == "pmbank":
        return _run_subcommand("PMBANK", a._pmbank_func, a)

    if a.cmd == "procedural":
        return _run_subcommand("PROCEDURAL", a._proc_func, a)

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
