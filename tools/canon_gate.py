#!/usr/bin/env python
"""canon_gate — resolve, cover, spend-check. Nothing here submits.

    python tools/canon_gate.py resolve --subject PERFORMER
    python tools/canon_gate.py --roots tests/fixtures/canon check --subject PROBE \
        --prompt "..."
    python tools/canon_gate.py coverage --canon tests/fixtures/canon/probe.surfaces.json
    python tools/canon_gate.py spend --subject PERFORMER --no-canon --prompt "..."

The spend subcommand is the same helper the payload builders call. It
creates nothing.

--------------------------------------------------------------------------------
The spend helper the builders import, and the two defects it closes

`canon_spend` / `canon_line` below are what every `build_*payload` tool calls, and they
exist because of two measurements taken on 2026-09-03:

* **Every builder discarded `gate_write`'s return.** `require_canon` builds an evidence
  dict carrying the verdict (ARMED / UNGATED), the clause, and an `announcement` string
  that `armature_core.canon` says exists so the census escape announces itself. No builder
  printed it and no builder put a CANON entry in its record. Measured:
  `build_r2v_payload.py --subject=BLACKGUARD --no-canon` printed BUILD_R2V_OK with four
  gate lines and no canon line, and the written record's gates were exactly
  `CEILING_one_paid_node, L_hosted, ROUTE, S_build_time` — a payload record submitted as
  the provenance for a paid generation with no way to tell whether canon was armed or
  escaped. The same helper through this CLI DID print the announcement, so the escape was
  loud from the diagnostic and silent from the tool that authors the spend.
* **`--canon-prompt` was gated instead of the shipped text.** Measured against a census row
  carrying a surfaces file: without the flag the build was refused; with the flag set to a
  covering string the identical invocation printed BUILD_R2V_OK and the record's
  `payload["model.prompt"]` was the very text the gate had just refused. The builders now
  gate the string they ship, and a `--canon-prompt` that disagrees with it raises rather
  than being silently ignored.
"""

import argparse
import json
import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core import canon as C  # noqa: E402
from armature_core import canon_census  # noqa: E402
from armature_core.errors import GateCanon  # noqa: E402
# WAVE 25, F-af838b99: `GateFailure` / `ArmatureError` used to be named in this
# file's own `__main__` block, which chose the exit code by `isinstance`. That
# choice belongs to `armature_core.parts.halt_outcome` now, so the names that are
# no longer referenced here are dropped rather than left dangling.


def gate_canon_ships_what_it_gated(canon_prompt, shipped):
    """Gate CANON · ANDON — the text handed to the router IS the text being sent.

    **The andon is on the direction the invariant does not bound.** `require_canon`
    checks a string against a ratified statement; nothing in it can know whether that
    string is the one the payload carries. So the router passes, the record records a
    different prompt, and every other gate is green. The realistic path is not malice: an
    operator hits a canon refusal, pastes the ratified phrases into `--canon-prompt` to
    get moving, and a paid generation goes out on text no canon governs.
    """
    if canon_prompt is not None and canon_prompt != shipped:
        # ---- wave 22, F-a22e9575. The evidence literal named neither the gate nor the
        # andon, so a triage or a wrapper keyed on `evidence["gate"]` at the spend boundary
        # read `None` — on the one andon standing between an operator pasting ratified
        # phrases into `--canon-prompt` and a paid generation going out on text no canon
        # governs. RE-MEASURED on `e8263a3` by calling
        # `gate_canon_ships_what_it_gated('a', 'b')`: GateCanon raised, `exc.evidence` keys
        # exactly ['canon_prompt', 'clause', 'shipped'] while `type(exc).gate` read
        # 'CANON'; the `__main__` block prints that dict verbatim under CANON_GATE_HALT.
        # The tree's law (`tests/test_core_solver_evidence.py`, and `cmd_resolve` twelve
        # lines down in THIS file) is that `ev["gate"]` is the raised class's own `.gate`
        # and `ev["andon"]` its class name. This is the most-reached raise in the file:
        # `canon_spend` calls it for all seven builders that arm Gate CANON.
        raise GateCanon(
            "--canon-prompt is not the text this payload ships. The router would have "
            "checked one string while the graph carried another, and every other gate "
            "would still be green. Either fix the shipped prompt or drop the flag",
            {"gate": "CANON", "andon": "GateCanon",
             "clause": "gated_text_is_not_shipped_text",
             "canon_prompt": canon_prompt, "shipped": shipped})


def canon_spend(subject, shipped_prompt, *, no_canon=False, out_dir=None,
                canon_prompt=None, census=None, search_roots=None):
    """The call every spend builder makes before mkdir. Returns the evidence dict.

    The SHIPPED prompt is the one gated. `canon_prompt` is only checked for agreement
    with it, so the flag can no longer change what the router examines.
    """
    ev = C.gate_write(subject, shipped_prompt, no_canon=no_canon, out_dir=out_dir,
                      census=census, search_roots=search_roots)
    gate_canon_ships_what_it_gated(canon_prompt, shipped_prompt)
    return ev


def canon_line(ev):
    """The one-line canon verdict a spend builder prints beside its other gate lines.

    `announcement` is `armature_core.canon`'s own string for the census escape, and it is
    used verbatim where present so the escape announces itself in the words the module
    wrote for it.
    """
    if ev.get("announcement"):
        return ev["announcement"]
    return f"[canon] {ev.get('verdict')}: {ev.get('subject')}"


def _roots(args):
    if args.roots:
        return args.roots
    return None


def _census(args):
    return canon_census.load_census(args.census)


def cmd_resolve(args):
    census = _census(args)
    table = canon_census.gate_census_table(census)
    rec = table.get(args.subject)
    if rec is None:
        known = sorted(table)
        # A REFUSAL, raised (wave 10, F-55e6d1cb). This used to `print("UNKNOWN …")` and
        # `return 2` — the code this CLI's own convention reserves for "a gate refused" —
        # with no `CANON_GATE_HALT` line and no evidence, so a wrapper obeying the module's
        # documented rule read it as one of argparse's usage errors, which also exit 2.
        raise GateCanon(
            f"unknown subject {args.subject!r}: it is in no canon census this invocation "
            f"can see, so nothing can be resolved for it (known: {known})",
            {"gate": "CANON", "andon": "GateCanon", "clause": "unknown_subject",
             "subject": args.subject, "known": known, "census": args.census,
             "roots": args.roots})
    if rec.get("surfaces") is None:
        print(f"IDENTITY_ONLY {args.subject}")
        if rec.get("reason"):
            print(textwrap.fill(rec["reason"], width=80,
                                break_long_words=False, break_on_hyphens=False))
        return 0
    doc = C.resolve(args.subject, census=census, search_roots=_roots(args))
    print(f"RESOLVED {args.subject} {doc['_path']}")
    print(json.dumps(C.coverage(doc), indent=2, allow_nan=False))
    return 0


def cmd_coverage(args):
    doc = C.load(args.canon)
    print(json.dumps(C.coverage(doc), indent=2, allow_nan=False))
    return 0


def cmd_check(args):
    if args.subject and args.canon:
        raise GateCanon(
            "--subject and --canon cannot both be passed to `canon_gate.py check`: "
            "--canon loads one surfaces file directly and would ignore --subject, "
            "--census and --roots. Pass either --subject <id> or --canon <path>",
            {"gate": "CANON", "andon": "GateCanon",
             "clause": "subject_and_canon_both_set",
             "subject": args.subject, "canon": args.canon})
    if not args.subject and not args.canon:
        census = _census(args)
        known = sorted(canon_census.gate_census_table(census))
        raise GateCanon(
            f"check requires either --subject <id> (known: {known}) or --canon <path>",
            {"gate": "CANON", "andon": "GateCanon", "clause": "missing_subject",
             "known": known, "census": args.census})
    if args.canon:
        doc = C.load(args.canon)
    else:
        doc = C.resolve(args.subject, census=_census(args), search_roots=_roots(args))
    ev = C.cover(doc, args.prompt)
    print(json.dumps({k: ev[k] for k in ev if k != "prompt"}, indent=2, allow_nan=False))
    return 0


def cmd_subjects(args):
    table = canon_census.gate_census_table(_census(args))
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
        print(f"{row['subject']:<{subj_w}}{row['verdict']:<{verd_w}}{row['surfaces'] or '-'}")
        if row.get("reason") and row["verdict"] == "IDENTITY_ONLY":
            print(textwrap.fill(row["reason"], width=80,
                                initial_indent="  ", subsequent_indent="  ",
                                break_long_words=False, break_on_hyphens=False))
    return 0


def cmd_spend(args):
    ev = canon_spend(
        args.subject,
        args.prompt,
        no_canon=args.no_canon,
        out_dir=args.out,
        canon_prompt=args.canon_prompt,
        census=_census(args),
        search_roots=_roots(args),
    )
    print(canon_line(ev))
    print(json.dumps(ev, indent=2, allow_nan=False))
    return 0


HALT_EPILOG = (
    "Halt contract: exit 0 on success (CANON_GATE_OK JSON line), 2 on a "
    "deliberate gate refusal (one CANON_GATE_HALT JSON line on stdout; "
    "evidence.clause is the branch word) or argparse usage error, 1 on an "
    "unhandled crash."
)


class _ParagraphWrappingFormatter(argparse.RawDescriptionHelpFormatter):
    """Wrap prose paragraphs to <=78 cols while preserving blank-line breaks."""

    def _fill_text(self, text, width, indent):
        wrap_width = min(width, 78)
        paragraphs = []
        for para in text.strip("\n").split("\n\n"):
            collapsed = " ".join(para.split())
            if collapsed:
                paragraphs.append(textwrap.fill(
                    collapsed, width=wrap_width,
                    initial_indent=indent, subsequent_indent=indent,
                    break_long_words=False, break_on_hyphens=False))
        return "\n\n".join(paragraphs) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=(
            "Gate CANON at the command line: resolve a subject to its canon, measure a "
            "canon's coverage, check a prompt against one, or run the SPEND gate every "
            "payload builder calls before it authors a submission."),
        formatter_class=_ParagraphWrappingFormatter,
        epilog=(
                "CANON: Gate CANON, the check that a prompt about a character is grounded in that character's canon rather than improvised at the keyboard. `spend` is the subcommand the builders themselves call - what it refuses here, it refuses there.\n"
                "\n"
                "ROUTE: all canon-gated generation routes (pre-spend gate).\n"
                "\n"
                "WHAT A REFUSAL COSTS: nothing but your time. Read the halt line's `clause`; a refusal is not worked around by pasting the refused phrases into --canon-prompt, because the SHIPPED prompt is what is gated.\n"
                "\n"
                f"{HALT_EPILOG}"))
    _canon_shared = argparse.ArgumentParser(
        add_help=False, description="shared canon flags"
    )
    _canon_shared.add_argument(
        "--roots", dest="_sub_roots", metavar="ROOTS", action="append", default=None,
        help="a canon root directory to search; repeatable")
    _canon_shared.add_argument(
        "--census", dest="_sub_census", metavar="CENSUS", default=None,
        help="override census JSON")

    ap.add_argument("--roots", action="append", default=None,
                    help="a canon root directory to search; repeatable. Omitted, this "
                         "tool's own recorded roots are used")
    ap.add_argument("--census", default=None, help="override census JSON")
    sub = ap.add_subparsers(dest="cmd", required=True,
                            metavar="{resolve,coverage,check,spend,subjects}")

    p = sub.add_parser(
        "resolve", parents=[_canon_shared],
        help="name the canon file(s) a subject resolves to, and say why",
        description="Resolve a subject name to the canon documents that ground it.")
    p.add_argument("--subject", required=True,
                   help="the character whose canon is being resolved")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser(
        "coverage", parents=[_canon_shared],
        help="report what a canon file covers, without judging a prompt",
        description="Measure one canon file's coverage of the census terms.")
    p.add_argument("--canon", required=True, help="the canon file to measure")
    p.set_defaults(func=cmd_coverage)

    p = sub.add_parser(
        "check", parents=[_canon_shared],
        help="check a prompt against a canon and REPORT; spends nothing",
        description=("Check one prompt against a subject's canon and report the result. "
                     "This is the reporting form; `spend` is the gate."))
    p.add_argument("--subject", default=None,
                   help="the character the prompt is about (mutually exclusive with --canon)")
    p.add_argument("--canon", default=None,
                   help="the canon file to check against, instead of resolving --subject")
    p.add_argument("--prompt", required=True, help="the prompt text to check")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser(
        "spend", parents=[_canon_shared],
        help="THE GATE every payload builder calls before authoring a submission",
        description=("Run Gate CANON in its spending form - the same call the payload "
                     "builders make. It refuses a prompt that is not grounded in the "
                     "subject's canon, and it gates the SHIPPED prompt, so a refusal "
                     "cannot be worked around with --canon-prompt."))
    C.add_spend_flags(p)
    p.add_argument("--prompt", dest="prompt", required=True,
                   help="the prompt that will actually be sent; this is what is gated")
    p.add_argument("--out", default=None,
                   help="preflight a target spend directory (must be absent or empty; "
                        "writes nothing to disk)")
    p.set_defaults(func=cmd_spend)

    p = sub.add_parser(
        "subjects", parents=[_canon_shared],
        help="list census subjects (ARMED vs IDENTITY_ONLY) from gate_census_table",
        description="List subjects in the canon census and whether each carries surfaces.")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    p.set_defaults(func=cmd_subjects)

    args = ap.parse_args(argv)
    if args._sub_roots:
        args.roots = list(args.roots or []) + list(args._sub_roots)
    if args._sub_census is not None:
        args.census = args._sub_census
    # There used to be a fallback here — `if args.cmd == "spend" and args.prompt is None:
    # args.prompt = args.canon_prompt` — describing a behaviour argparse forbids: the spend
    # subparser declares --prompt with required=True, so the branch could never run.
    # Measured: `canon_gate.py spend --subject BLACKGUARD --no-canon --canon-prompt x`
    # exits with argparse's "the following arguments are required: --prompt". The branch is
    # deleted rather than the requirement relaxed: --prompt is the string this CLI checks,
    # and `--canon-prompt` is now compared against it by `canon_spend` instead of quietly
    # standing in for it.
    # ⚠ There used to be an `except GateCanon` here that printed `CANON_REFUSE …` plus the
    # evidence to STDERR and returned 2. `raise SystemExit(2)` is then re-raised by the
    # `except SystemExit: raise` in the `__main__` block below, so the
    # `print("CANON_GATE_HALT " + …)` line that block exists to emit NEVER RAN on this
    # tool's PRIMARY refusal. Measured 2026-09-04: `canon_gate.py --roots … spend
    # --subject PROBE --prompt hello` printed `CANON_REFUSE [CANON] unknown subject 'PROBE'`
    # on stderr and exited 2 with no `CANON_GATE_HALT` anywhere, while `--census <missing
    # file>` — a plain FileNotFoundError, not a gate at all — DID print the sentinel and
    # exit 1. The convention was inverted: crashes got the machine-readable line, gate
    # refusals did not, and this module's own comment tells callers to key on the sentinel.
    #
    # The gate now reaches the `__main__` handler, which prints `CANON_GATE_HALT` with the
    # evidence dict on STDOUT — where the other twelve tools put it — and picks 2 for any
    # ArmatureError. In-process callers get the typed `GateCanon` instead of a bare 2.
    code = args.func(args)
    if code == 0 and not (args.cmd == "subjects" and args.json):
        # The SUCCESS half of the exit convention (wave 10): `<PREFIX>_OK `, the same
        # prefix the `__main__` block prints on a halt. Suppressed only when `subjects
        # --json` was explicitly asked for pure JSON output.
        print("CANON_GATE_OK " + json.dumps({"cmd": args.cmd, "code": code}, allow_nan=False))
    return code


if __name__ == "__main__":
    # The exit convention, wave 8 (F-3f642bd9), through the ONE handler wave 22 built and
    # wave 25 adopted here (F-af838b99): 2 = a gate refused (any `ArmatureError`;
    # `GateFailure` is one), 1 = this tool crashed, and the record is the six keys
    # `run_tool_main` prints — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —
    # as strict JSON (`allow_nan=False`) with `halt_keysafe` applied to the evidence.
    # ⚠ argparse's own usage errors ALSO exit 2, so a wrapper keys on the
    # `CANON_GATE_HALT` sentinel this handler prints, never on the code alone.
    # The local three-key copy this replaces, and what it cost, are described in full at
    # `gate_saved_graph.py`'s block — one description, thirteen adopters, no second spelling.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "CANON_GATE")
