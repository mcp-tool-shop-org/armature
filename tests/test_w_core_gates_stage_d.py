"""Wave 15 Stage D (`stage-d-amend`) regressions for `core-gates-cli`.

Covers all 5 approved Stage D findings:
- F-0949959e: `armature check --help` accurate exit-code epilog (`0` resolved, `1`
  missing/broken, no `<PREFIX>_OK`/`CHECK_OK`/`CHECK_HALT`); `armature_index.py --help`
  `options:` section covering `--db`, `--limit`, `--table`, `--debug`, and `-h, --help`.
- F-0dcb69bc: Dynamic column widths in `armature gates`, `modules`, `check`, and
  `canon subjects` (both `cli.py` and `canon_gate.py`) with >= 2 spaces margin.
- F-be7097c1: Paragraph-preserving wrapping formatter (`<= 80` cols) in `canon_gate.py`
  and `gate_saved_graph.py`, `CANON: Gate CANON` label fix in `canon_gate.py`, and
  wrapped `Halt contract:` footers with `0`/`2`/`1` and `<TOOL>_OK`/`<TOOL>_HALT`.
- F-c36abe5c: Paragraph-preserving `<= 78`-col wrapping for `Halt contract:` / `HALT_EPILOG`
  in `cli.py:_EpilogUnwrapped._fill_text` (across `armature` + subcommands) and
  `armature_index.py:_print_help()`.
- F-da2660c6: Wrapping long `IDENTITY_ONLY` `reason` lines to `<= 80` cols in
  `canon subjects` (indented 2 spaces) and `canon resolve` (`cli.py` and `canon_gate.py`).
"""

import json
import os
import subprocess
import sys

import pytest

from conftest import REPO, TOOLS, load_ok_payload
import armature_index as AI
import canon_gate as CG
from armature_core import cli


def _run_tool(script_name, *args, env=None):
    run_env = dict(os.environ if env is None else env)
    run_env["PYTHONPATH"] = os.pathsep.join([REPO, TOOLS])
    return subprocess.run(
        [sys.executable, os.path.join(TOOLS, script_name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=REPO,
        env=run_env,
        timeout=120,
    )


def _cli_help(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


# ---------------------------------------------------------------------------
# F-0949959e: accurate `armature check --help` epilog & `armature_index.py` options
# ---------------------------------------------------------------------------


def test_armature_check_help_epilog_and_armature_index_options(capsys):
    chk_help = _cli_help(["check", "--help"], capsys)
    squashed = " ".join(chk_help.split())
    assert "Halt contract:" in squashed
    assert "exit 0" in squashed
    assert "1 on missing or broken modules" in squashed
    assert "<PREFIX>_OK" not in chk_help
    assert "<PREFIX>_HALT" not in chk_help
    assert "2 on a deliberate gate refusal" not in squashed
    assert "does not emit CHECK_OK or CHECK_HALT" in squashed

    AI._print_help()
    idx_help = capsys.readouterr().out
    assert "options:" in idx_help
    options_section = idx_help.split("options:", 1)[1].split("environment:", 1)[0]
    for flag in ("-h, --help", "--db=PATH", "--limit=N", "--table=T", "--debug"):
        assert flag in options_section


# ---------------------------------------------------------------------------
# F-0dcb69bc: dynamic column widths in gates, modules, check, and canon subjects
# ---------------------------------------------------------------------------


def test_dynamic_column_widths_align_long_identifiers(tmp_path, monkeypatch, capsys):
    # 1. `armature gates` aligns COMPOSITOR (10) and MEASURE_WEIGHT (14) cleanly (>=2 spaces).
    assert cli.main(["gates"]) == 0
    gates_lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    col_starts = set()
    for ln in gates_lines:
        stripped = ln.lstrip()
        gate_id, rest = stripped.split(None, 1)
        gap = len(stripped) - len(gate_id) - len(rest)
        assert gap >= 2, f"gap < 2 on gate row: {ln!r}"
        col_starts.add(ln.index(rest))
    assert len(col_starts) == 1, f"misaligned modules column: {col_starts}"

    # 2. `armature modules` and `armature check` align 15-char `measure_weights` and longer names.
    assert cli.main(["modules"]) == 0
    mod_lines = [
        ln for ln in capsys.readouterr().out.splitlines()
        if ln.startswith("  ") and not ln.startswith("   ")
    ]
    mw_line = next(ln for ln in mod_lines if "measure_weights" in ln)
    assert "measure_weights  " in mw_line, f"expected >=2 spaces after measure_weights: {mw_line!r}"

    monkeypatch.setattr(
        cli,
        "SURFACE",
        [
            ("short", "short desc"),
            ("very_long_module_name_xyz", "long desc"),
        ],
    )
    assert cli.main(["modules"]) == 0
    dyn_mod_lines = [
        ln for ln in capsys.readouterr().out.splitlines()
        if ln.startswith("  ") and not ln.startswith("   ")
    ]
    starts = {ln.index(ln.lstrip().split(None, 1)[1]) for ln in dyn_mod_lines}
    assert len(starts) == 1
    assert "  very_long_module_name_xyz  long desc" in dyn_mod_lines

    assert cli.main(["check"]) == 1
    chk_lines = [
        ln for ln in capsys.readouterr().out.splitlines()
        if ln.startswith("  ") and ("MISSING" in ln or "ok" in ln)
    ]
    assert len(chk_lines) == 2
    chk_starts = {ln.index(ln.lstrip().split(None, 1)[1]) for ln in chk_lines}
    assert len(chk_starts) == 1
    assert "  very_long_module_name_xyz  MISSING" in chk_lines

    # 3. `canon subjects` dynamically aligns >16-char subject ids in both cli.py and canon_gate.py.
    census = tmp_path / "census.json"
    census.write_text(
        json.dumps(
            {
                "HERO": {"surfaces": "hero.surfaces.json"},
                "VERY_LONG_SUBJECT_NAME_24": {"surfaces": None, "reason": "short reason"},
            }
        ),
        encoding="utf-8",
    )
    assert cli.main(["canon", "subjects", "--census", str(census)]) == 0
    cli_out = capsys.readouterr().out
    assert load_ok_payload(cli_out, "CANON_OK")["n"] == 2
    subj_rows = [
        ln for ln in cli_out.splitlines()
        if ln.startswith(("HERO ", "VERY_LONG_SUBJECT_NAME_24 "))
    ]
    assert len(subj_rows) == 2
    assert "VERY_LONG_SUBJECT_NAME_24  IDENTITY_ONLY  -" in subj_rows
    assert subj_rows[0].index("ARMED") == subj_rows[1].index("IDENTITY_ONLY")

    assert CG.main(["subjects", "--census", str(census)]) == 0
    cg_out = capsys.readouterr().out
    assert load_ok_payload(cg_out, "CANON_GATE_OK")["cmd"] == "subjects"
    cg_rows = [
        ln for ln in cg_out.splitlines()
        if ln.startswith(("HERO ", "VERY_LONG_SUBJECT_NAME_24 "))
    ]
    assert len(cg_rows) == 2
    assert "VERY_LONG_SUBJECT_NAME_24  IDENTITY_ONLY  -" in cg_rows
    assert cg_rows[0].index("ARMED") == cg_rows[1].index("IDENTITY_ONLY")


# ---------------------------------------------------------------------------
# F-be7097c1: canon_gate.py & gate_saved_graph.py wrapping + CANON label + Halt contract
# ---------------------------------------------------------------------------


def test_canon_gate_and_gate_saved_graph_help_wrap_and_carry_halt_contract():
    cg_proc = _run_tool("canon_gate.py", "--help")
    assert cg_proc.returncode == 0, cg_proc.stdout + cg_proc.stderr
    cg_lines = cg_proc.stdout.splitlines()
    assert all(len(ln) <= 80 for ln in cg_lines), [ln for ln in cg_lines if len(ln) > 80]
    cg_squashed = " ".join(cg_proc.stdout.split())
    assert "CANON: Gate CANON" in cg_squashed
    assert "ROUTE: Gate CANON" not in cg_squashed
    assert "Halt contract:" in cg_squashed
    assert "CANON_GATE_OK" in cg_squashed
    assert "CANON_GATE_HALT" in cg_squashed
    assert "0" in cg_squashed and "2" in cg_squashed and "1" in cg_squashed
    assert "\n\n" in cg_proc.stdout

    gsg_proc = _run_tool("gate_saved_graph.py", "--help")
    assert gsg_proc.returncode == 0, gsg_proc.stdout + gsg_proc.stderr
    gsg_lines = gsg_proc.stdout.splitlines()
    assert all(len(ln) <= 80 for ln in gsg_lines), [ln for ln in gsg_lines if len(ln) > 80]
    gsg_squashed = " ".join(gsg_proc.stdout.split())
    assert "Halt contract:" in gsg_squashed
    assert "SAVED_ADMISSION_OK" in gsg_squashed
    assert "SAVED_ADMISSION_HALT" in gsg_squashed
    assert "\n\n" in gsg_proc.stdout


# ---------------------------------------------------------------------------
# F-c36abe5c: wrapped Halt contract in cli.py and armature_index.py
# ---------------------------------------------------------------------------


_NON_HALT_SIGNPOSTS = frozenset({"modules", "where", "gates"})


def _capture_root_cli_parser():
    import argparse
    from unittest import mock

    captured = {}

    class _GotParser(Exception):
        pass

    orig_parse = argparse.ArgumentParser.parse_args

    def _capture(self, args=None, namespace=None):
        if self.prog == "armature":
            captured["parser"] = self
            raise _GotParser()
        return orig_parse(self, args, namespace)

    with mock.patch.object(argparse.ArgumentParser, "parse_args", _capture):
        try:
            cli.main(["--help"])
        except _GotParser:
            pass
    if "parser" not in captured:
        raise RuntimeError("failed to capture root parser from armature_core.cli.main")
    return captured["parser"]


def _all_cli_subcommand_paths():
    """Recursively derive every top-level and nested CLI subcommand path tuple."""
    import argparse

    root = _capture_root_cli_parser()
    paths = []

    def _walk(parser, prefix=()):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, subparser in action.choices.items():
                    path = (*prefix, name)
                    paths.append(path)
                    _walk(subparser, path)

    _walk(root)
    if not paths:
        raise RuntimeError("failed to derive subcommand paths from armature_core.cli.main")
    return tuple(paths)


def _top_level_cli_subcommands():
    return tuple(path[0] for path in _all_cli_subcommand_paths() if len(path) == 1)


@pytest.mark.parametrize(
    "argv",
    [
        ["--help"],
        ["check", "--help"],
        ["canon", "--help"],
        ["canon", "resolve", "--help"],
        ["canon", "coverage", "--help"],
        ["canon", "check", "--help"],
        ["canon", "spend", "--help"],
        ["canon", "subjects", "--help"],
        ["verify", "--help"],
        ["spec", "--help"],
        ["spec", "check", "--help"],
        ["donor", "--help"],
        ["donor", "check", "--help"],
        ["weights", "--help"],
        ["shot", "--help"],
        ["routes", "--help"],
        ["review", "--help"],
        ["arachnid", "--help"],
        ["arachnid", "inspect", "--help"],
        ["arachnid", "verify", "--help"],
        ["mocap-gate", "--help"],
        ["mocap-gate", "check", "--help"],
        ["wan22", "--help"],
        ["wan22", "emit-graph", "--help"],
        ["multimorph-mocap", "--help"],
    ],
)
def test_armature_cli_halt_contract_wraps_at_78_cols(argv, capsys):
    out = _cli_help(argv, capsys)
    halt_idx = out.index("Halt contract:")
    halt_block = out[halt_idx:].strip("\n")
    halt_lines = halt_block.splitlines()
    assert len(halt_lines) >= 2, f"Halt contract not wrapped for {argv}: {halt_block!r}"
    assert all(len(ln) <= 78 for ln in halt_lines), (argv, halt_lines)
    if argv == ["--help"]:
        assert "Rendering scripts run inside Blender, from the repo:\n" in out
        assert cli.REPO + "\n\nHalt contract:" in out


def test_all_derived_top_level_cli_subcommands_help_and_halt_wrap(capsys):
    """F-973a396b / F-069640c0: derive all top-level and nested CLI subcommands so none
    bypass the Stage D --help and Halt contract <= 78-col (<= 80-col) wrapping guard."""
    all_paths = _all_cli_subcommand_paths()
    top_commands = tuple(p[0] for p in all_paths if len(p) == 1)
    for required in ("review", "arachnid", "mocap-gate", "wan22", "multimorph-mocap"):
        assert required in top_commands, top_commands
    for required_nested in (
        ("wan22", "emit-graph"),
        ("arachnid", "inspect"),
        ("arachnid", "verify"),
        ("mocap-gate", "check"),
    ):
        assert required_nested in all_paths, all_paths
    for path in all_paths:
        out = _cli_help([*path, "--help"], capsys)
        if len(path) == 1 and path[0] in _NON_HALT_SIGNPOSTS:
            assert "Halt contract:" not in out, (path, out)
            continue
        halt_idx = out.index("Halt contract:")
        halt_lines = out[halt_idx:].strip("\n").splitlines()
        assert len(halt_lines) >= 2, f"Halt contract not wrapped for {path}: {halt_lines!r}"
        assert all(len(ln) <= 78 for ln in halt_lines), (path, halt_lines)


def test_conftest_marker_cache_and_fast_suite_tiering():
    """F-cf556053 / F-5b04c627: per-module marker cache and fast-suite tiering."""
    import conftest as CF

    assert hasattr(CF._module_marker_names, "cache_info")
    tests_dir = os.path.dirname(os.path.abspath(__file__))

    collision_path = os.path.join(tests_dir, "test_collision_aware_glb.py")
    CF._module_marker_names.cache_clear()
    m1 = CF._module_marker_names(collision_path)
    m2 = CF._module_marker_names(collision_path)
    assert m1 is m2
    assert CF._module_marker_names.cache_info().hits >= 1
    assert "fast" in m1 and "full" in m1
    assert "subprocess" not in m1

    # Heavy subprocess and amend modules land in full only, not fast.
    stage_d_marks = CF._module_marker_names(os.path.abspath(__file__))
    assert "subprocess" in stage_d_marks
    assert "full" in stage_d_marks
    assert "fast" not in stage_d_marks

    amend_builders = os.path.join(tests_dir, "test_amend_w22_builders.py")
    if os.path.isfile(amend_builders):
        ab_marks = CF._module_marker_names(amend_builders)
        assert {"amend", "paid", "full"} <= ab_marks
        assert "fast" not in ab_marks


def test_armature_index_halt_contract_wraps_at_78_cols(capsys):
    AI._print_help()
    out = capsys.readouterr().out
    halt_idx = out.index("Halt contract:")
    halt_lines = out[halt_idx:].strip("\n").splitlines()
    assert len(halt_lines) >= 2, halt_lines
    assert all(len(ln) <= 78 for ln in halt_lines), halt_lines


# ---------------------------------------------------------------------------
# F-da2660c6: wrap long reason lines in canon subjects and canon resolve
# ---------------------------------------------------------------------------


def test_canon_subjects_and_resolve_wrap_long_reason_lines(tmp_path, capsys):
    long_reason = (
        "this identity-only character carries no ratified surfaces JSON file yet "
        "because only the base silhouette and neutral turntable reference were locked "
        "in the initial studio census"
    )
    assert len(long_reason) > 120
    census = tmp_path / "census.json"
    census.write_text(
        json.dumps({"PERFORMER": {"surfaces": None, "reason": long_reason}}),
        encoding="utf-8",
    )

    assert cli.main(["canon", "subjects", "--census", str(census)]) == 0
    cli_subj = capsys.readouterr().out
    assert load_ok_payload(cli_subj, "CANON_OK")["cmd"] == "subjects"
    cli_reason_lines = [ln for ln in cli_subj.splitlines() if ln.startswith("  ")]
    assert len(cli_reason_lines) >= 2
    assert all(len(ln) <= 80 for ln in cli_reason_lines), cli_reason_lines
    assert " ".join(ln.strip() for ln in cli_reason_lines) == long_reason

    assert CG.main(["subjects", "--census", str(census)]) == 0
    cg_subj = capsys.readouterr().out
    assert load_ok_payload(cg_subj, "CANON_GATE_OK")["cmd"] == "subjects"
    cg_reason_lines = [ln for ln in cg_subj.splitlines() if ln.startswith("  ")]
    assert len(cg_reason_lines) >= 2
    assert all(len(ln) <= 80 for ln in cg_reason_lines), cg_reason_lines
    assert " ".join(ln.strip() for ln in cg_reason_lines) == long_reason

    assert cli.main(["canon", "resolve", "--census", str(census), "--subject", "PERFORMER"]) == 0
    cli_res = capsys.readouterr().out
    assert load_ok_payload(cli_res, "CANON_OK")["verdict"] == "IDENTITY_ONLY"
    cli_res_body = [ln for ln in cli_res.splitlines()[1:] if not ln.startswith("CANON_OK ")]
    assert len(cli_res_body) >= 2
    assert all(len(ln) <= 80 for ln in cli_res_body), cli_res_body
    assert " ".join(cli_res_body) == long_reason

    assert CG.main(["resolve", "--census", str(census), "--subject", "PERFORMER"]) == 0
    cg_res = capsys.readouterr().out
    assert load_ok_payload(cg_res, "CANON_GATE_OK")["cmd"] == "resolve"
    cg_res_body = [ln for ln in cg_res.splitlines()[1:] if not ln.startswith("CANON_GATE_OK ")]
    assert len(cg_res_body) >= 2
    assert all(len(ln) <= 80 for ln in cg_res_body), cg_res_body
    assert " ".join(cg_res_body) == long_reason
