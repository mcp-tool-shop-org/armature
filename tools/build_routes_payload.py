#!/usr/bin/env python
"""build_routes_payload — owned spend-path dispatcher and route catalog CLI.

    <venv-python> tools/build_routes_payload.py list
    <venv-python> tools/build_routes_payload.py show E10
    <venv-python> tools/build_routes_payload.py dispatch E10 -- --out=... --uploads=...
    <venv-python> tools/build_routes_payload.py uploads --route=E11 -- --start-frame=... --out=... --dry-run
    <venv-python> tools/build_routes_payload.py admit --route=E13 -- --saved=... --api=... --out=...
    <venv-python> tools/build_routes_payload.py submit --route=E13 -- --api=... --saved=... --admission=... --dry-run
    <venv-python> tools/build_routes_payload.py fetch --route=E11 -- --dump=... --run=... --record=...
    <venv-python> tools/build_routes_payload.py fetch --t2v -- --dump=... --out=...
    <venv-python> tools/build_routes_payload.py ledger --route=E13

Wave 35, F-dfbc5d79 / F-fb6e1577. The nine builders + gate_saved_graph + two fetchers
had no owned umbrella that lists or forwards them. This CLI reads specs/routes.json and
either prints the catalog or execs the named tool. It spends nothing itself; forwarded
builders still refuse dry / gated paths.

OUT-OF-DOMAIN: armature_core/cli.py is the installed package front door — wire later.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core.errors import ArmatureError, GateFailure  # noqa: E402

TOOL_VERSION = "W37.1"
DEFAULT_FORWARD_TIMEOUT_S = 600
ROUTES_CATALOG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "specs", "routes.json")


class RoutesGate(GateFailure):
    """Catalog / dispatcher refusal — nothing is forwarded."""

    gate = "ROUTES"


def load_catalog(path=None):
    """Read specs/routes.json through clauses rather than bare json.load."""
    path = path or ROUTES_CATALOG
    ev = {"gate": "ROUTES", "andon": "RoutesGate", "path": os.path.abspath(path)}
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except OSError as exc:
        raise RoutesGate(
            f"routes catalog {path!r} cannot be opened ({exc.__class__.__name__}: {exc})",
            dict(ev, clause="catalog_missing", error=exc.__class__.__name__)) from exc
    except json.JSONDecodeError as exc:
        raise RoutesGate(
            f"routes catalog {path!r} is not readable JSON ({exc})",
            dict(ev, clause="catalog_unreadable", error=str(exc))) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("routes"), list):
        raise RoutesGate(
            f"routes catalog {path!r} carries no `routes` list",
            dict(ev, clause="catalog_no_routes",
                 keys=sorted(doc) if isinstance(doc, dict) else None))
    return doc


def find_route(doc, route_id, *, catalog_path=None):
    """Return the route object for `route_id`, or raise."""
    rid = "" if route_id is None else str(route_id)
    for row in doc["routes"]:
        if isinstance(row, dict) and isinstance(row.get("id"), str) and row.get("id") == rid:
            return row
    known = sorted(r["id"] for r in doc["routes"]
                   if isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"])
    searched = str(catalog_path) if catalog_path else "specs/routes.json"
    raise RoutesGate(
        f"route {rid!r} is not in {searched}. Known: {known}",
        {"gate": "ROUTES", "andon": "RoutesGate", "clause": "unknown_route",
         "route": rid, "known": known, "catalog": searched})


def cmd_list(args):
    doc = load_catalog(args.catalog)
    rows = []
    for r in doc["routes"]:
        if not isinstance(r, dict):
            continue
        if args.live_only and r.get("status") != "live":
            continue
        rows.append({
            "id": r.get("id"),
            "status": r.get("status"),
            "builder": r.get("builder"),
            "seeds": r.get("seeds"),
            "fetch_profile": r.get("fetch_profile"),
            "admission": r.get("admission"),
        })
    print("ROUTES_LIST_OK " + json.dumps({
        "catalog": os.path.abspath(args.catalog or ROUTES_CATALOG),
        "n": len(rows), "routes": rows}, ensure_ascii=False, allow_nan=False))
    return 0


def cmd_show(args):
    doc = load_catalog(args.catalog)
    row = find_route(doc, args.route, catalog_path=args.catalog or "specs/routes.json")
    print("ROUTES_SHOW_OK " + json.dumps(row, ensure_ascii=False, allow_nan=False))
    return 0


def _forward(script_rel, forward_argv, *, dry_run=False, timeout=DEFAULT_FORWARD_TIMEOUT_S):
    """Exec an owned tools/*.py with the operator's remaining argv."""
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise RoutesGate(
            f"--timeout must be > 0, got {timeout!r}",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "forward_timeout_not_positive", "timeout": timeout})
    tools_dir = os.path.abspath(os.path.dirname(os.path.abspath(__file__)))
    if not isinstance(script_rel, str) or not script_rel.strip():
        raise RoutesGate(
            f"builder {script_rel!r} is not a valid script name",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "builder_path_escapes_tools", "builder": script_rel})
    script = script_rel
    if script.startswith("tools/") or script.startswith("tools\\"):
        script = script.split("/", 1)[-1].split("\\", 1)[-1]
    path = os.path.abspath(os.path.join(tools_dir, script))
    try:
        inside = os.path.commonpath([tools_dir, path]) == tools_dir and path != tools_dir
    except ValueError:
        inside = False
    if not inside:
        raise RoutesGate(
            f"builder {script_rel!r} resolves outside tools/ ({path})",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "builder_path_escapes_tools", "builder": script_rel,
             "path": path})
    if not os.path.isfile(path):
        raise RoutesGate(
            f"builder {script_rel!r} is not a file under tools/ ({path})",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "builder_missing", "builder": script_rel,
             "path": path})
    cmd = [sys.executable, path, *list(forward_argv or [])]
    if dry_run:
        print("ROUTES_DISPATCH_DRY_RUN " + json.dumps({
            "cmd": cmd, "builder": script_rel}, ensure_ascii=False, allow_nan=False))
        return 0
    # Forward exit code; child prints its own OK/HALT sentinel.
    try:
        proc = subprocess.run(cmd, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RoutesGate(
            f"forwarded tool {script_rel!r} timed out after {timeout}s",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "forward_timed_out", "builder": script_rel,
             "timeout_s": timeout}) from exc
    except OSError as exc:
        raise RoutesGate(
            f"forwarded tool {script_rel!r} failed to launch ({type(exc).__name__}: {exc})",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "forward_exec_failed", "builder": script_rel,
             "error": type(exc).__name__}) from exc
    return int(proc.returncode)


def cmd_dispatch(args):
    doc = load_catalog(args.catalog)
    row = find_route(doc, args.route, catalog_path=args.catalog or "specs/routes.json")
    if row.get("status") == "narrative-only":
        raise RoutesGate(
            f"route {args.route!r} is narrative-only (no owned builder). See "
            f"docs/experiments/; do not invent a spend path from the catalog row",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "route_narrative_only", "route": args.route,
             "notes": row.get("notes")})
    builder = row.get("builder")
    if not builder:
        raise RoutesGate(
            f"route {args.route!r} declares no builder",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "route_has_no_builder", "route": args.route})
    forward = list(args.forward or [])
    # Seed default when the catalog names one and the operator did not.
    # Wave 37, F-49ed6f1d: every builder accepts --seeds (seeds-registry is alias only).
    seeds = row.get("seeds")
    if seeds and not any(a.startswith("--seeds") for a in forward):
        forward = [f"--seeds={seeds}", *forward]
    print("ROUTES_DISPATCH " + json.dumps({
        "route": args.route, "builder": builder, "seeds": seeds,
        "admission": row.get("admission"), "fetch_profile": row.get("fetch_profile"),
        "forward": forward}, ensure_ascii=False, allow_nan=False))
    return _forward(builder, forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


def _has_flag(forward, name):
    """True when argv already carries --name or --name=..."""
    prefix = f"--{name}"
    return any(a == prefix or a.startswith(prefix + "=") for a in forward)


def cmd_admit(args):
    """Forward to gate_saved_graph; optional route id injects admission defaults.

    Wave 37, F-966d9a73: `routes admit E13 -- --saved=...` applies the catalog's
    admission.experiment/stage the same way dispatch applies seeds, unless the
    operator already passed those flags (or --record, which supplies labels).
    """
    forward = list(args.forward or [])
    route_id = getattr(args, "route", None)
    injected = {}
    if route_id:
        doc = load_catalog(args.catalog)
        row = find_route(doc, route_id, catalog_path=args.catalog or "specs/routes.json")
        admission = row.get("admission") if isinstance(row.get("admission"), dict) else {}
        if (admission.get("experiment") is not None
                and not _has_flag(forward, "experiment")
                and not _has_flag(forward, "record")):
            forward = [f"--experiment={admission['experiment']}", *forward]
            injected["experiment"] = admission["experiment"]
        if (admission.get("stage") is not None
                and not _has_flag(forward, "stage")
                and not _has_flag(forward, "record")):
            forward = [f"--stage={admission['stage']}", *forward]
            injected["stage"] = admission["stage"]
        print("ROUTES_ADMIT " + json.dumps({
            "route": route_id, "admission": admission, "injected": injected,
            "forward": forward}, ensure_ascii=False, allow_nan=False))
    return _forward("gate_saved_graph.py", forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


UPLOAD_ROUTES = ("i2v", "camera_i2v", "animate", "assembly", "cascade", "r2v_a2")
CATALOG_UPLOAD_SCHEMA = {
    "E08": "animate",
    "E10": "animate",
    "E11": "i2v",
    "E12": "camera_i2v",
    "E13": "r2v_a2",
    "assembly": "assembly",
    "cascade": "cascade",
}


def _resolve_upload_route(route_id, catalog_path=None):
    """Map a catalog route id or upload schema name to build_uploads_payload --route."""
    if route_id in UPLOAD_ROUTES:
        return route_id, None
    doc = load_catalog(catalog_path)
    row = find_route(doc, route_id, catalog_path=catalog_path or "specs/routes.json")
    if row.get("status") == "narrative-only":
        raise RoutesGate(
            f"route {route_id!r} is narrative-only and has no upload schema",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "route_narrative_only", "route": route_id,
             "notes": row.get("notes")})
    upload_route = (
        CATALOG_UPLOAD_SCHEMA.get(route_id)
        or row.get("upload_route")
        or (row.get("fetch_profile") if row.get("fetch_profile") in UPLOAD_ROUTES else None)
        or ("r2v_a2" if row.get("fetch_profile") == "r2v" else None)
    )
    if not upload_route:
        raise RoutesGate(
            f"route {route_id!r} declares no build_uploads_payload schema "
            f"(supported upload schemas: {list(UPLOAD_ROUTES)})",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "route_has_no_builder", "route": route_id,
             "fetch_profile": row.get("fetch_profile"),
             "known_upload_routes": list(UPLOAD_ROUTES)})
    return upload_route, row


def cmd_uploads(args):
    """Forward to build_uploads_payload; optional --route resolves schema defaults."""
    forward = list(args.forward or [])
    route_id = getattr(args, "route", None)
    injected = {}
    if route_id:
        upload_route, _row = _resolve_upload_route(route_id, catalog_path=args.catalog)
        if not _has_flag(forward, "route"):
            forward = [f"--route={upload_route}", *forward]
            injected["route"] = upload_route
        print("ROUTES_UPLOADS " + json.dumps({
            "route": route_id, "upload_route": upload_route,
            "injected": injected, "forward": forward},
            ensure_ascii=False, allow_nan=False))
    return _forward("build_uploads_payload.py", forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


def cmd_submit(args):
    """Forward to build_submit_payload; optional --route injects catalog seeds."""
    forward = list(args.forward or [])
    route_id = getattr(args, "route", None)
    injected = {}
    if route_id:
        doc = load_catalog(args.catalog)
        row = find_route(doc, route_id, catalog_path=args.catalog or "specs/routes.json")
        if row.get("status") == "narrative-only":
            raise RoutesGate(
                f"route {route_id!r} is narrative-only (no spend path)",
                {"gate": "ROUTES", "andon": "RoutesGate",
                 "clause": "route_narrative_only", "route": route_id,
                 "notes": row.get("notes")})
        seeds = row.get("seeds")
        if (seeds and not _has_flag(forward, "seeds")
                and not _has_flag(forward, "seeds-registry")):
            forward = [f"--seeds={seeds}", *forward]
            injected["seeds"] = seeds
        print("ROUTES_SUBMIT " + json.dumps({
            "route": route_id, "seeds": seeds, "injected": injected,
            "forward": forward}, ensure_ascii=False, allow_nan=False))
    return _forward("build_submit_payload.py", forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


def cmd_fetch(args):
    # Default to fetch_run; --t2v (before or after --) or catalog fetch_tool/profile
    # selects fetch_t2v_run vs fetch_run with --route=<fetch_profile>.
    tool = "fetch_run.py"
    forward = list(args.forward or [])
    route_id = getattr(args, "route", None)
    use_t2v = bool(getattr(args, "t2v", False)) or _has_flag(forward, "t2v")
    profile = None
    if use_t2v:
        tool = "fetch_t2v_run.py"
        forward = [a for a in forward if a != "--t2v" and not a.startswith("--t2v=")]
    elif route_id:
        doc = load_catalog(args.catalog)
        row = find_route(doc, route_id, catalog_path=args.catalog or "specs/routes.json")
        if row.get("status") == "narrative-only":
            raise RoutesGate(
                f"route {route_id!r} is narrative-only (no fetch target)",
                {"gate": "ROUTES", "andon": "RoutesGate",
                 "clause": "route_narrative_only", "route": route_id,
                 "notes": row.get("notes")})
        fetch_tool = row.get("fetch_tool")
        profile = row.get("fetch_profile")
        if (isinstance(fetch_tool, str) and fetch_tool.endswith("fetch_t2v_run.py")) or profile == "t2v":
            tool = "fetch_t2v_run.py"
        elif isinstance(profile, str) and profile:
            tool = fetch_tool or "fetch_run.py"
            if not _has_flag(forward, "route"):
                forward = [f"--route={profile}", *forward]
        else:
            raise RoutesGate(
                f"route {route_id!r} declares no fetch_profile or fetch_tool",
                {"gate": "ROUTES", "andon": "RoutesGate",
                 "clause": "route_has_no_builder", "route": route_id})
    if route_id:
        print("ROUTES_FETCH " + json.dumps({
            "route": route_id, "tool": tool,
            "fetch_profile": profile, "forward": forward},
            ensure_ascii=False, allow_nan=False))
    return _forward(tool, forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


def cmd_ledger(args):
    """Read-only spend ledger / remaining view; resolves --seeds from --route if omitted."""
    from build_submit_payload import (  # noqa: WPS433
        default_ledger_path, ledger_report, load_ledger)
    from build_assembly_payload import read_seed_registration_budget  # noqa: WPS433

    seeds_path = args.seeds
    route_id = getattr(args, "route", None)
    if not seeds_path:
        if not route_id:
            raise RoutesGate(
                "ledger requires --seeds=<path> or --route=<id>",
                {"gate": "ROUTES", "andon": "RoutesGate",
                 "clause": "missing_required", "missing": ["--seeds", "--route"]})
        doc = load_catalog(args.catalog)
        row = find_route(doc, route_id, catalog_path=args.catalog or "specs/routes.json")
        seeds_path = row.get("seeds")
        if not seeds_path:
            raise RoutesGate(
                f"route {route_id!r} declares no seeds file in catalog; pass --seeds=<path>",
                {"gate": "ROUTES", "andon": "RoutesGate",
                 "clause": "missing_required", "route": route_id, "flag": "--seeds"})
    if not os.path.isfile(seeds_path):
        raise RoutesGate(
            f"--seeds {seeds_path!r} is not a file",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "input_missing", "flag": "--seeds",
             "path": os.path.abspath(seeds_path)})
    budget = read_seed_registration_budget(seeds_path, flag="--seeds")
    ledger_path = os.path.abspath(args.ledger or default_ledger_path(seeds_path))
    ledger = load_ledger(ledger_path)
    report = ledger_report(budget, ledger, arm=args.arm)
    if route_id is not None:
        report = dict(report, route=route_id)
    print("ROUTES_LEDGER_OK " + json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 0


def main(argv=None):
    # Wave 35 umbrella CLI; Wave 37 F-966d9a73 admit defaults.
    ap = argparse.ArgumentParser(
        description=(
            "List and dispatch the owned spend-path CLIs from specs/routes.json. "
            "Submits nothing; forwarded tools keep their own gates and dry-run paths."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "ROUTE: the owned umbrella for builders / admit / fetch.\n"
            "\n"
            "WHAT A REFUSAL COSTS: nothing but your time; this tool never posts."))
    ap.add_argument("--catalog", default=None,
                    help="routes catalog JSON (default: specs/routes.json)")
    sub = ap.add_subparsers(dest="cmd", required=True,
                            metavar="{list,show,dispatch,admit,fetch,ledger,uploads,submit}")

    p = sub.add_parser(
        "list",
        help="print every catalog row",
        description="List routes declared in specs/routes.json (pass --live-only for executable routes).")
    p.add_argument("--live-only", action="store_true",
                   help="omit narrative-only and tool rows")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser(
        "show",
        help="print one catalog row",
        description="Print the full catalog entry for one route id from specs/routes.json.")
    p.add_argument("route", help="route id (E08, E10, assembly, admit, …)")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser(
        "dispatch",
        help="forward remaining argv to the route's builder",
        description="Forward to the builder named by the catalog row. "
                    "Pass --dry-run before the route id.")
    p.add_argument("--dry-run", action="store_true",
                   help="print the command that would run; do not exec")
    p.add_argument("--timeout", type=int, default=DEFAULT_FORWARD_TIMEOUT_S,
                   help=f"seconds before a forwarded child times out (default: {DEFAULT_FORWARD_TIMEOUT_S})")
    p.add_argument("route", help="live experiment id (E08, E10, assembly, …)")
    p.add_argument("forward", nargs=argparse.REMAINDER,
                   help="args after -- passed to the builder")
    p.set_defaults(func=cmd_dispatch)

    p = sub.add_parser(
        "admit",
        help="forward to gate_saved_graph (optional --route injects admission defaults)",
        description="Forward to gate_saved_graph. Optional --route=E13 applies "
                    "catalog admission.experiment/stage when those flags are omitted. "
                    "Keep `admit -- --saved=...` working.")
    p.add_argument("--dry-run", action="store_true",
                   help="print the command that would run; do not exec")
    p.add_argument("--timeout", type=int, default=DEFAULT_FORWARD_TIMEOUT_S,
                   help=f"seconds before a forwarded child times out (default: {DEFAULT_FORWARD_TIMEOUT_S})")
    p.add_argument("--route", default=None,
                   help="catalog route id whose admission.experiment/stage are injected "
                        "when --experiment/--stage/--record are omitted")
    p.add_argument("forward", nargs=argparse.REMAINDER,
                   help="args after -- passed to gate_saved_graph")
    p.set_defaults(func=cmd_admit)

    p = sub.add_parser(
        "fetch",
        help="forward to fetch_run (or fetch_t2v_run via --t2v or --route)",
        description="Forward to fetch_run.py by default, or select fetch_t2v_run.py / "
                    "fetch_run profile from --t2v or catalog --route.")
    p.add_argument("--t2v", action="store_true",
                   help="forward to fetch_t2v_run.py (Gate ORDER retrieval) instead of fetch_run.py")
    p.add_argument("--route", default=None,
                   help="catalog route id selecting fetch_t2v_run vs fetch_run profile")
    p.add_argument("--dry-run", action="store_true",
                   help="print the command that would run; do not exec")
    p.add_argument("--timeout", type=int, default=DEFAULT_FORWARD_TIMEOUT_S,
                   help=f"seconds before a forwarded child times out (default: {DEFAULT_FORWARD_TIMEOUT_S})")
    p.add_argument("forward", nargs=argparse.REMAINDER,
                   help="args after -- passed to the fetcher")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser(
        "ledger",
        help="show spend-ledger remaining against ceiling.submissions / per_arm "
             "(read-only; never POSTs)",
        description="Read-only spend-ledger summary against ceiling.submissions and "
                    "ceiling.per_arm; resolves --seeds from --route when omitted.")
    p.add_argument("--seeds", default=None,
                   help="committed seed registration declaring ceiling.* (or pass --route)")
    p.add_argument("--route", default=None,
                   help="catalog route id whose seeds registration supplies ceiling.* "
                        "when --seeds is omitted")
    p.add_argument("--ledger", default=None,
                   help="spend ledger JSON (default: <seeds-stem>-spend-ledger.json)")
    p.add_argument("--arm", default=None,
                   help="optional arm id when ceiling.per_arm is declared")
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser(
        "uploads",
        help="forward to build_uploads_payload (optional --route resolves schema)",
        description="Forward to build_uploads_payload.py; optional --route maps catalog "
                    "routes or upload schema names into --route=<schema>.")
    p.add_argument("--dry-run", action="store_true",
                   help="print the command that would run; do not exec")
    p.add_argument("--timeout", type=int, default=DEFAULT_FORWARD_TIMEOUT_S,
                   help=f"seconds before a forwarded child times out (default: {DEFAULT_FORWARD_TIMEOUT_S})")
    p.add_argument("--route", default=None,
                   help="catalog route id or upload schema (i2v, camera_i2v, animate, "
                        "assembly, cascade, r2v_a2)")
    p.add_argument("forward", nargs=argparse.REMAINDER,
                   help="args after -- passed to build_uploads_payload")
    p.set_defaults(func=cmd_uploads)

    p = sub.add_parser(
        "submit",
        help="forward to build_submit_payload (optional --route injects catalog seeds)",
        description="Forward to build_submit_payload.py; optional --route injects catalog "
                    "seeds when --seeds/--seeds-registry are omitted while preserving all gates.")
    p.add_argument("--dry-run", action="store_true",
                   help="print the command that would run; do not exec")
    p.add_argument("--timeout", type=int, default=DEFAULT_FORWARD_TIMEOUT_S,
                   help=f"seconds before a forwarded child times out (default: {DEFAULT_FORWARD_TIMEOUT_S})")
    p.add_argument("--route", default=None,
                   help="catalog route id whose seeds registration is injected when "
                        "--seeds/--seeds-registry are omitted")
    p.add_argument("forward", nargs=argparse.REMAINDER,
                   help="args after -- passed to build_submit_payload")
    p.set_defaults(func=cmd_submit)

    args = ap.parse_args(argv)
    # Strip a leading bare '--' used as an argv separator.
    if getattr(args, "forward", None) is not None and args.forward[:1] == ["--"]:
        args.forward = args.forward[1:]
    code = args.func(args)
    if code == 0 and args.cmd in ("list", "show", "ledger"):
        pass
    elif code == 0 and args.cmd in ("dispatch", "admit", "fetch", "uploads", "submit") and getattr(
            args, "dry_run", False):
        print("ROUTES_OK " + json.dumps({"cmd": args.cmd, "dry_run": True,
                                         "tool_version": TOOL_VERSION},
                                        allow_nan=False))
    elif code == 0:
        print("ROUTES_OK " + json.dumps({"cmd": args.cmd, "tool_version": TOOL_VERSION},
                                        allow_nan=False))
    return code


if __name__ == "__main__":
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "ROUTES")
