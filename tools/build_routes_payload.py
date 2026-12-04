#!/usr/bin/env python
"""build_routes_payload — owned spend-path dispatcher and route catalog CLI.

    <venv-python> tools/build_routes_payload.py list
    <venv-python> tools/build_routes_payload.py show E10
    <venv-python> tools/build_routes_payload.py dispatch E10 -- --out=... --uploads=...
    <venv-python> tools/build_routes_payload.py admit -- --saved=... --api=... --seeds=... --out=...
    <venv-python> tools/build_routes_payload.py fetch -- --dump=... --run=... --record=...
    <venv-python> tools/build_routes_payload.py fetch --t2v -- --dump=... --out=...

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


def cmd_fetch(args):
    # Default to fetch_run; --t2v (before or after --) forwards to fetch_t2v_run.
    tool = "fetch_run.py"
    forward = list(args.forward or [])
    if bool(getattr(args, "t2v", False)) or any(
            a == "--t2v" or a.startswith("--t2v=") for a in forward):
        tool = "fetch_t2v_run.py"
        forward = [a for a in forward if a != "--t2v" and not a.startswith("--t2v=")]
    return _forward(tool, forward, dry_run=args.dry_run,
                    timeout=getattr(args, "timeout", DEFAULT_FORWARD_TIMEOUT_S))


def cmd_ledger(args):
    """Read-only spend ledger / remaining view (wave 37, F-39aabdbf)."""
    from build_submit_payload import (  # noqa: WPS433
        default_ledger_path, ledger_report, load_ledger)
    from build_assembly_payload import read_seed_registration_budget  # noqa: WPS433

    if not os.path.isfile(args.seeds):
        raise RoutesGate(
            f"--seeds {args.seeds!r} is not a file",
            {"gate": "ROUTES", "andon": "RoutesGate",
             "clause": "input_missing", "flag": "--seeds",
             "path": os.path.abspath(args.seeds)})
    budget = read_seed_registration_budget(args.seeds, flag="--seeds")
    ledger_path = os.path.abspath(args.ledger or default_ledger_path(args.seeds))
    ledger = load_ledger(ledger_path)
    report = ledger_report(budget, ledger, arm=args.arm)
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
                            metavar="{list,show,dispatch,admit,fetch,ledger}")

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
        help="forward to fetch_run (or fetch_t2v_run with --t2v)",
        description="Forward to fetch_run.py by default, or fetch_t2v_run.py when "
                    "--t2v is passed (before or after --).")
    p.add_argument("--t2v", action="store_true",
                   help="forward to fetch_t2v_run.py (Gate ORDER retrieval) instead of fetch_run.py")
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
                    "ceiling.per_arm; never POSTs and never writes.")
    p.add_argument("--seeds", required=True,
                   help="committed seed registration declaring ceiling.*")
    p.add_argument("--ledger", default=None,
                   help="spend ledger JSON (default: <seeds-stem>-spend-ledger.json)")
    p.add_argument("--arm", default=None,
                   help="optional arm id when ceiling.per_arm is declared")
    p.set_defaults(func=cmd_ledger)

    args = ap.parse_args(argv)
    # Strip a leading bare '--' used as an argv separator.
    if getattr(args, "forward", None) is not None and args.forward[:1] == ["--"]:
        args.forward = args.forward[1:]
    code = args.func(args)
    if code == 0 and args.cmd in ("list", "show", "ledger"):
        pass
    elif code == 0 and args.cmd in ("dispatch", "admit", "fetch") and getattr(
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
