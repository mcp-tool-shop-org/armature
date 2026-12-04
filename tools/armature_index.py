#!/usr/bin/env python
"""armature_index - armature's binding of the shared record index.

armature is the SECOND repo to adopt these conventions, and its adoption was the
condition the extraction was gated on. What that means concretely: this file is
four lines of wiring, and everything that is true about armature's record lives
in `docs/index/conventions.json` - a full declaration, validated at load, with
no default inherited from facet for anything it does not state.

WHAT THIS REPO'S DECLARATION SAYS THAT FACET'S DOES NOT, all of it measured:

  * TWO ruling-header forms. The closing rulings write `## Ruling N`; the early
    ones (E01, E02-bridge, E02-halt) write `## N. RULING - ...`. Running facet's
    single-pattern parser here left three ruling documents at zero rows and said
    nothing about it.
  * VIDEO artifact kinds. facet's extension map has no `.mp4` or `.mkv`, so its
    parser dropped six artifact mentions here in silence - in the repo whose
    entire product is video.
  * NO profiles, NO prose-file list, NO experiments table, NO phenomenon
    markers. Each declared EMPTY rather than omitted, because "armature has none
    of these" is a statement and a missing key is not.

`arc` stays the document stem. armature carries four E02 ruling documents and
they are four arcs numbering from 1 independently; the `E\\d\\d` prefix lives in
the `experiment` column, where grouping belongs and identity does not.

WHAT THIS BINDING ADDS TO THE SHARED VERB SURFACE. Two verbs, each closing a
hole measured on 2026-08-18, the day six artifact rows were found dangling:

  * `build` CERTIFIES. The shared CLI's `build` calls the builder and returns
    EXIT_OK unconditionally, writing a db and leaving whatever certificate was
    already beside it. `certificate.py` states the invariant it exists to hold -
    that there is no path which writes a db without writing a certificate for it
    - and the shared `build` verb is a path that does. Measured: `build` into an
    empty directory produced `fresh.db` and no `fresh.db.cert.json`. Here
    `build` routes through `certificate.build_and_certify`, so the db and its
    certificate move together, and a build whose own verify failed returns
    EXIT_REFUSED rather than EXIT_OK.
  * `health` ASKS WHETHER THE INDEX IS CURRENT. `certificate.health` already
    computes SERVING / STALE / the three refusals, and no verb reached it. So
    the first thing a session learned about a six-day-old index was `verify`
    failing on dangling pointers - the late symptom, named after the parser
    rather than after the corpus drift that produced it. STALE keeps `serving`
    true and exits OK, because the library rules bounded staleness the normal
    state of a record whose db commits at session boundaries rather than at
    every fold; the three refusals exit 4.

    <venv-python> tools/armature_index.py build|verify|q|claims|health
Halt contract: exit 0 on SERVING/STALE or clean build/verify/query, 4 on an index or certificate refusal (plain-text diagnostic), 1 on invalid usage or an unhandled crash, 2 on an ArmatureError halt (one <TOOL>_HALT JSON line; evidence.clause is the branch word). See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""
import argparse
import os
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
_DEFAULT_RECORD_INDEX = os.path.join(os.path.dirname(_REPO_ROOT), "record-index")
_RECORD_INDEX_ENV = os.environ.get("ARMATURE_RECORD_INDEX")
if _RECORD_INDEX_ENV:
    if _RECORD_INDEX_ENV not in sys.path:
        sys.path.insert(0, _RECORD_INDEX_ENV)
elif os.path.isdir(_DEFAULT_RECORD_INDEX) and _DEFAULT_RECORD_INDEX not in sys.path:
    sys.path.insert(0, _DEFAULT_RECORD_INDEX)

from armature_core.errors import ArmatureError  # noqa: E402

try:
    import record_index
    from record_index import certificate as _cert
    from record_index import cli as _cli
except ModuleNotFoundError:
    record_index = None
    _cert = None
    _cli = None


class _FallbackCli:
    """Minimal stand-in when the sibling `record_index` checkout is absent."""

    DEBUG_HELP = "show tracebacks"
    ContractParser = argparse.ArgumentParser

    @staticmethod
    def prog_name():
        return os.path.basename(sys.argv[0]) if sys.argv else "armature_index.py"

    @staticmethod
    def user_error(msg, hint=None):
        sys.stderr.write("error: %s\n" % msg)
        if hint:
            sys.stderr.write("hint: %s\n" % hint)
        return 1

    @staticmethod
    def run_contract(dispatch, argv=None, db_env="ARMATURE_INDEX_DB"):
        return dispatch(argv)


if record_index is not None:
    BINDING = record_index.bind(__file__, name="armature",
                                db_rel="docs/index/armature.db",
                                db_env="ARMATURE_INDEX_DB")
    globals().update(BINDING.exports())
    RootNotFound = record_index.RootNotFound
    run_contract = _cli.run_contract
    REPO = BINDING.root
    BINDING.set_root_provider(lambda: globals().get("REPO"))
else:
    _cli = _FallbackCli()
    BINDING = None
    DB_REL = "docs/index/armature.db"
    DB_ENV = "ARMATURE_INDEX_DB"
    EXIT_OK = 0
    EXIT_USER = 1
    EXIT_REFUSED = 4
    RootNotFound = RuntimeError
    run_contract = _cli.run_contract
    REPO = _REPO_ROOT

#: The verbs this file implements itself, and the ones it hands to the shared
#: CLI unchanged. Kept as data rather than as an `if` chain because a test pins
#: DELEGATED_VERBS against the shared parser's own choices: a verb added
#: upstream then fails here instead of silently going unoffered.
OWNED_VERBS = ("build", "health")
DELEGATED_VERBS = ("verify", "q", "claims")
VERBS = ("build", "verify", "q", "claims", "health")



HALT_EPILOG = (
    'Halt contract: exit 0 on SERVING/STALE or clean build/verify/query, '
    '4 on an index or certificate refusal, 1 on invalid usage or an unhandled crash, '
    '2 on an ArmatureError halt (one <TOOL>_HALT JSON line; evidence.clause is the '
    'branch word). See README §"Reading a halt".'
)

def repo():
    if REPO is None:
        raise RootNotFound(
            "no record corpus found - neither %s nor the working directory %s "
            "contains docs/engineering-rules.md + docs/experiments"
            % (os.path.dirname(HERE), os.getcwd()))
    return REPO


def _resolve_db(explicit):
    """The shared CLI's precedence, mirrored for the verbs this file owns: an
    explicit --db wins over the env var, which wins over the record's own
    tracked index. Pinned against the shared implementation by a test."""
    return explicit or os.environ.get(DB_ENV) or BINDING.db_default()      # noqa: F821


def _value_flags():
    """The flags that CONSUME the token after them, derived from the parsers.

    Keyed on the `add_argument` calls themselves — this binding's own parser below and
    the shared CLI's, read out of `record_index.cli.main`'s source by AST — rather than
    typed, so a value-taking flag added upstream joins the set the day it lands. An
    option with an `action=` keyword (`store_true`) takes no value and is excluded.
    """
    import ast
    import inspect
    import textwrap

    flags = set()
    for src in (inspect.getsource(_dispatch), _shared_cli_source()):
        if not src:
            continue
        try:
            tree = ast.parse(textwrap.dedent(src))
        except SyntaxError:                                  # pragma: no cover
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add_argument"):
                continue
            if any(kw.arg == "action" for kw in node.keywords):
                continue
            for arg in node.args:
                if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                        and arg.value.startswith("-")):
                    flags.add(arg.value)
    if record_index is None:
        flags.update(("--limit", "--table"))
    return flags


def _shared_cli_source():
    """The shared CLI's own parser source, or None if it cannot be read.

    Read rather than assumed: `--limit` and `--table` are the shared surface's, not this
    binding's, and a list of them typed here would be a claim about another package.
    """
    import inspect

    if record_index is None:
        return None
    try:
        return inspect.getsource(_cli.main)
    except (OSError, TypeError):                             # pragma: no cover
        return None


def _peek_verb(argv):
    """The first non-flag token that is not a flag's VALUE. Read before parsing, because
    which parser runs depends on it.

    It used to return the first token not starting with `-`, so in the
    space-separated `--db PATH health` form the token it returned was the PATH.
    Measured 2026-09-04: `armature_index.py --db C:/tmp/nonexistent.db health` printed
    `error: invalid choice: 'C:/tmp/nonexistent.db' (choose from 'build','verify','q',
    'claims','health')` and exited 1, while `--db=C:/tmp/nonexistent.db health` reached
    the verb and printed `state INDEX_MISSING`, exit 4 — and `_print_help` advertises the
    space form. The refusal below was written to stop exactly this class of unhelpful
    message and produced one: an operator was told their database path is an invalid verb.
    """
    value_flags = _value_flags()
    skip = False
    for a in argv:
        if skip:
            skip = False
            continue
        if a.startswith("-"):
            skip = a in value_flags          # `--db=PATH` consumes nothing after it
            continue
        return a
    return None


def _print_help():
    # `--db=PATH`, the form the dispatcher accepts and this line used to contradict. The
    # space form works too now, and both are pinned by tests/test_record_index_binding.py.
    print("usage: %s {%s} [term] [--db=PATH] [--limit=N] [--table=T] [--debug]"
          % (_cli.prog_name(), ",".join(VERBS)))
    print("\nthe derived SQLite+FTS5 index over the armature record\n")
    print("verbs:")
    print("  build     rebuild the index AND write its certificate - one verb")
    print("  verify    the four legs, against an index already on disk")
    print("  q TERM    query the index")
    print("  claims    the claims sweep")
    print("  health    SERVING / STALE / the refusal that says why")
    print("\noptions:")
    print("  -h, --help   show this help message and exit")
    print("  --db=PATH    path to index database (overrides $ARMATURE_INDEX_DB)")
    print("  --limit=N    maximum rows returned by `q`")
    print("  --table=T    restrict `q` to a single FTS5 table")
    print("  --debug      show tracebacks on unhandled errors")
    print("\nenvironment:")
    print("  ARMATURE_INDEX_DB      override default index path (%s)" % DB_REL)
    print("  ARMATURE_RECORD_INDEX  path to record-index checkout (default <repo>/../record-index)")
    print("\n" + textwrap.fill(HALT_EPILOG, width=78,
                               break_long_words=False, break_on_hyphens=False))


def _build_and_certify(db_path):
    doc = _cert.build_and_certify(BINDING, db_path)
    print("\n[certificate] %s" % _cert.cert_path(db_path))
    print("  state            %s" % doc["state"])
    print("  verify exit      %d" % doc["verify_exit_code"])
    print("  db               %d bytes  %s" % (doc["db"]["bytes"],
                                               doc["db"]["sha256"]))
    print("  corpus           %d files  %s" % (doc["corpus"]["files"],
                                               doc["corpus"]["id"]))
    # A build whose own verify refused is not a build that succeeded. The shared
    # verb returned EXIT_OK here and left the reader to notice the transcript.
    return EXIT_OK if doc["verify_exit_code"] == EXIT_OK else EXIT_REFUSED  # noqa: F821


def _health(db_path):
    h = _cert.health(BINDING, db_path)
    print("%-16s %s" % ("state", h["state"]))
    print("%-16s %s" % ("serving", "yes" if h["serving"] else "no"))
    if h.get("why"):
        print("%-16s %s" % ("why", h["why"]))
    if h.get("moved_total"):
        print("%-16s %d file(s) moved since this index was built; first %d:"
              % ("corpus", h["moved_total"], len(h["moved"])))
        for rel in h["moved"]:
            print("    %s" % rel)
        print("%-16s %s build" % ("rebuild with", _cli.prog_name()))
    # STALE SERVES AND EXITS OK. The library rules bounded staleness the normal
    # state of a record whose db commits at session boundaries, and a refusal
    # here would fire on correct work. The three refusals do not serve, and say
    # which one it is.
    return EXIT_OK if h["serving"] else EXIT_REFUSED                       # noqa: F821


def _dispatch(argv):
    argv = list(sys.argv[1:] if argv is None else argv)
    verb = _peek_verb(argv)
    if verb is None:
        _print_help()
        return EXIT_OK if ("-h" in argv or "--help" in argv) else EXIT_USER  # noqa: F821
    if verb not in VERBS:
        # NAMED HERE RATHER THAN DELEGATED. The shared parser's `choices` do not
        # carry this binding's two verbs, so handing it an unknown verb produced
        # an error message that offered four of the five that work.
        return _cli.user_error(
            "invalid choice: %r (choose from %s)"
            % (verb, ", ".join(repr(v) for v in VERBS)),
            "%s --help" % _cli.prog_name())
    if record_index is None:
        raise ArmatureError(
            "record_index is not importable; set ARMATURE_RECORD_INDEX to your "
            "record-index checkout or clone it beside this repo at <repo>/../record-index",
            {
                "gate": None,
                "andon": "ArmatureError",
                "clause": "record_index_unavailable",
                "env_var": "ARMATURE_RECORD_INDEX",
                "default_sibling": "<repo>/../record-index",
            },
        )
    if verb not in OWNED_VERBS:
        return _cli.main(BINDING, argv)
    ap = _cli.ContractParser(
        prog=_cli.prog_name(),
        description="the derived SQLite+FTS5 index over the armature record",
        epilog=HALT_EPILOG)
    ap.add_argument("verb", choices=OWNED_VERBS,
                    help="what to do: build the index from the record, or report its health")
    ap.add_argument("--db", default=None,
                    help="the index to work against (default %s under the "
                         "record's root, or $%s)" % (DB_REL, DB_ENV))      # noqa: F821
    ap.add_argument("--debug", action="store_true", help=_cli.DEBUG_HELP)
    args = ap.parse_args(argv)
    survivable_stdout()                                                    # noqa: F821
    db_path = _resolve_db(args.db)
    return _build_and_certify(db_path) if args.verb == "build" else _health(db_path)


def main(argv=None):
    return _cli.run_contract(_dispatch, argv, db_env="ARMATURE_INDEX_DB")


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "ARMATURE_INDEX")
