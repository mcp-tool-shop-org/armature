"""The installed command's tests.

What would this look like if the code were wrong in the specific way each check exists
to catch? The failure this file is really written against is a PACKAGING failure: the
surface table lists a module that the wheel does not ship, or ships a module the table
never names. Both make `armature check` lie — it would report a clean install while an
importer gets ImportError, or hide a module from the only list a user reads. So the
table is checked against the directory on disk in both directions, not merely for
self-consistency.

`blender_scene` is the deliberate exception everywhere below: it imports bpy, so it
cannot resolve under a plain CPython and MUST NOT be counted a defect.
"""
import json
import os

import pytest

from conftest import load_ok_payload
from armature_core import cli

CORE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "armature_core"
)


def _shipped_modules():
    """Every module actually on disk, minus the package machinery and the CLI itself."""
    out = set()
    for fn in os.listdir(CORE_DIR):
        if fn.endswith(".py") and not fn.startswith("__") and fn != "cli.py":
            out.add(fn[:-3])
    return out


def test_surface_names_only_modules_that_exist():
    """A name in the table with no file behind it is a promise the wheel cannot keep."""
    listed = {m for m, _ in cli.SURFACE}
    missing = listed - _shipped_modules()
    assert not missing, f"SURFACE lists modules with no file: {sorted(missing)}"


def test_surface_covers_every_shipped_module():
    """The other direction: a module the table forgets is invisible to every reader."""
    listed = {m for m, _ in cli.SURFACE}
    unlisted = _shipped_modules() - listed
    assert not unlisted, f"modules on disk missing from SURFACE: {sorted(unlisted)}"


def test_surface_entries_are_described():
    """An empty purpose column is a row that teaches nothing."""
    for name, purpose in cli.SURFACE:
        assert purpose.strip(), f"{name} carries no description"


def test_check_reports_ok_for_pure_python_modules(capsys):
    """The real import path, not a mock: every non-Blender module must resolve here."""
    rc = cli.main(["check", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["missing"] == []
    assert rc == 0
    for name, state in payload["modules"].items():
        if name == "blender_scene":
            assert state == "needs-blender"
        else:
            assert state == "ok", f"{name} did not import: {state}"


def test_check_exits_nonzero_when_a_module_is_missing(monkeypatch, capsys):
    """The red case. A broken install must not exit 0 — a green exit code on a broken
    install is the failure mode that makes the whole command worthless."""
    monkeypatch.setattr(cli, "SURFACE", [("no_such_module_xyz", "invented for this test")])
    rc = cli.main(["check"])
    assert rc == 1
    assert "MISSING" in capsys.readouterr().out


def test_blender_probe_is_not_counted_a_defect(monkeypatch):
    """bpy is absent in this suite by construction, so this asserts the real outcome."""
    assert cli._probe("blender_scene")["status"] == "needs-blender"


def test_modules_json_is_machine_readable(capsys):
    rows = json.loads(_run(["modules", "--json"], capsys))
    assert len(rows) == len(cli.SURFACE)
    assert {"module", "purpose", "gates"} == set(rows[0])
    assert isinstance(rows[0]["gates"], list)


def test_where_names_the_blender_invocation(capsys):
    """`where` exists to stop a user reaching for a console script that cannot exist;
    if it stops naming the Blender call, it has stopped doing its one job."""
    cli.main(["where"])
    out = capsys.readouterr().out
    assert "blender -b -P" in out
    assert "armature" in out


def test_version_flag_exits_clean(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert "armature-studio" in capsys.readouterr().out


def test_bare_invocation_prints_help_and_exits_zero(capsys):
    rc = cli.main([])
    assert rc == 0
    assert "usage" in capsys.readouterr().out.lower()


def _run(argv, capsys):
    cli.main(argv)
    return capsys.readouterr().out


# =====================================================================================
# W3 amend — `armature check` must state what is true of the install.
# =====================================================================================

import re
import sys


class _Blocker:
    """A meta_path finder that makes named roots unfindable, as a clean-venv would."""

    def __init__(self, *roots):
        self.roots = set(roots)

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in self.roots:
            raise ModuleNotFoundError(f"blocked for this test: {name}", name=name)
        return None


@pytest.fixture
def block(monkeypatch):
    """Make named roots unfindable, as they would be on a clean-venv wheel install.

    Every `armature_core.*` entry is dropped from `sys.modules` too, or the probe would
    hand back the copy this test session already imported and the blocker would never be
    consulted. monkeypatch restores both maps at teardown.
    """
    def _block(*roots):
        # `armature_core` itself goes too. Deleting only the submodules leaves the
        # ORIGINAL package object in sys.modules while the re-import rebinds its
        # attributes to fresh copies, so a later `from armature_core import gates`
        # elsewhere in the session gets a class that is not the one its module-level
        # import bound — and `pytest.raises(SomeGate)` stops matching.
        stale = [k for k in sys.modules
                 if k.split(".")[0] in roots or k == "armature_core"
                 or k.startswith("armature_core.")]
        for key in stale:
            monkeypatch.delitem(sys.modules, key, raising=False)
        monkeypatch.setattr(sys, "meta_path", [_Blocker(*roots)] + list(sys.meta_path))
    return _block


# --- a dependency imported inside a function body (F-4466d82c, pair P6) -----------

def test_a_function_local_dependency_that_is_absent_is_reported(block):
    """`_probe` executed the module-level import and nothing else, so a dependency
    imported inside a function body was never reached. Measured with cv2, PIL and
    matplotlib all blocked: every SURFACE row read 'ok', `main(['check'])` printed "all
    modules resolved" and returned 0 — and `donor_gate.mean_consecutive_frame_difference`
    then raised ModuleNotFoundError: PIL. The command said 'importable' in language an
    operator reads as 'runnable', on an install where two modules' functions cannot run."""
    block("PIL")
    assert cli._probe("donor_gate")["status"] == "needs-PIL"
    assert cli.main(["check"]) == 1


def test_the_json_names_the_row_it_counted(block, capsys):
    block("cv2", "matplotlib")
    rc = cli.main(["check", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["modules"]["aapose"] == "needs-cv2/matplotlib"
    assert "aapose" in payload["missing"]


def test_the_function_local_scan_finds_what_the_ast_walk_found():
    """The measurement this fix is built on, pinned: an ast.walk over each SURFACE
    module's source for Import/ImportFrom nested in a FunctionDef finds
    gates -> numpy; donor_gate -> PIL, numpy; aapose -> cv2, matplotlib."""
    assert cli._function_local_dependencies("gates") == ["numpy"]
    assert cli._function_local_dependencies("donor_gate") == ["PIL", "numpy"]
    assert cli._function_local_dependencies("aapose") == ["cv2", "matplotlib"]
    assert cli._function_local_dependencies("errors") == []


def test_a_module_level_dependency_is_still_reported_as_missing(block):
    """The other half: a root the module imports at the top is caught by the import
    itself, and must not be mistaken for the expected Blender condition."""
    block("numpy")
    assert cli._probe("channels")["status"] in ("MISSING", "needs-numpy")
    assert cli.main(["check"]) == 1


# --- needs-blender is a reading about bpy, not about blender_scene (F-96137082) ---

def test_a_genuinely_broken_blender_scene_is_not_read_as_the_expected_condition(monkeypatch):
    """`_probe` caught ImportError and returned 'needs-blender' for `blender_scene`
    without inspecting which module was missing. Measured: making the import raise
    ImportError(name='armature_core.typo_helper') returned 'needs-blender', identical to
    the genuine bpy-absent reading, and `main(['check'])` printed "all modules resolved"
    and returned 0 — the repo's own install verifier reporting a healthy install on a
    genuinely broken module."""
    real = cli.importlib.import_module

    def fake(name, *a, **kw):
        if name.endswith("blender_scene"):
            raise ImportError("no module named armature_core.nope",
                              name="armature_core.nope")
        return real(name, *a, **kw)

    monkeypatch.setattr(cli.importlib, "import_module", fake)
    assert cli._probe("blender_scene")["status"] == "MISSING"
    assert cli.main(["check"]) == 1


def test_a_non_import_error_at_import_time_is_missing_not_a_traceback(monkeypatch):
    """A SyntaxError or an AttributeError raised at import time escaped `except
    ImportError` and reached the operator as a traceback rather than as a MISSING row."""
    real = cli.importlib.import_module

    def fake(name, *a, **kw):
        if name.endswith("channels"):
            raise SyntaxError("invalid syntax")
        return real(name, *a, **kw)

    monkeypatch.setattr(cli.importlib, "import_module", fake)
    assert cli._probe("channels")["status"] == "MISSING"
    assert cli.main(["check"]) == 1


def test_bpy_is_still_the_expected_condition():
    """The direction that must not break: bpy really is absent here, and that row is
    not a defect."""
    assert cli._probe("blender_scene")["status"] == "needs-blender"
    assert cli.main(["check"]) == 0


# --- the surface may not name a gate the module does not carry (F-7f9ab627) -------

def _gate_ids(description):
    """Gate ids a SURFACE description names, in the two forms the table uses:
    a `gates: A, B` list and an inline `Gate NAME` (or `Gate A/B`)."""
    ids = []
    listed = re.search(r"gates?:\s*([A-Z0-9_,/ ]+)", description)
    if listed:
        ids += re.findall(r"[A-Z][A-Z0-9_]*|G\d", listed.group(1))
    for named in re.findall(r"\bGate ([A-Z][A-Z0-9_]*(?:/[A-Z][A-Z0-9_]*)*)", description):
        ids += named.split("/")
    return sorted(set(ids))


def test_the_id_parser_finds_the_ids_that_are_there():
    """A parser that extracted nothing would make the test below vacuous."""
    found = {m: _gate_ids(d) for m, d in cli.SURFACE}
    assert found["route_gates"]
    assert found["donor_gate"] == ["DONOR"]
    assert "ALPHA" in found["turnaround"] and "CROP" in found["turnaround"]
    assert "G1" in found["gates"]


def test_every_gate_named_in_the_surface_exists_in_the_module_beside_it():
    """Measured 2026-09-03: the `route_gates` row read "graph-level gates: ROUTE, PAIR,
    PAIR_TIER, LEDGER" and the module defines exactly two gate classes. PAIR_TIER and
    LEDGER live in `tools/build_lora_arm_payload.py`, which is not in the installed
    package at all — so `armature modules --json`, the machine-readable surface, told a
    consumer a gate exists in a module that does not carry it."""
    import importlib as _il

    for name, description in cli.SURFACE:
        wanted = _gate_ids(description)
        if not wanted or name == "blender_scene":
            continue
        mod = _il.import_module(f"armature_core.{name}")
        carried = {getattr(obj, "gate", None) for obj in vars(mod).values()
                   if isinstance(obj, type)}
        for gid in wanted:
            assert gid in carried, (
                f"SURFACE says {name} carries gate {gid!r}; that module exposes "
                f"{sorted(g for g in carried if g)}")


def test_every_gate_a_surface_module_carries_is_named_in_a_surface_row():
    """The closing direction. Measured 2026-09-06: 19 of 32 package gate ids appeared in
    no SURFACE row, so a halt's `"gate"` field could not be mapped back to a module from
    the installed package. A row may only name a gate it carries (above); every gate a
    module carries must also be named somewhere in a SURFACE row."""
    named = set()
    for _, description in cli.SURFACE:
        named |= set(_gate_ids(description))
    carried = set()
    for name, _ in cli.SURFACE:
        carried |= set(cli._gates_carried(name))
    assert carried <= named, (
        f"gate id(s) carried but named in no SURFACE row: {sorted(carried - named)}")


def test_route_gates_is_described_by_what_it_defines():
    row = dict(cli.SURFACE)["route_gates"]
    assert "PAIR_TIER" not in row and "LEDGER" not in row

def test_blender_scene_gate_ids_in_the_surface_match_its_source():
    """`blender_scene` is skipped by the import-based one-direction pin; this pins the
    COMPOSITOR/FRAME names against the source `_gates_carried` reads."""
    wanted = _gate_ids(dict(cli.SURFACE)["blender_scene"])
    assert wanted == cli._gates_carried("blender_scene") == ["COMPOSITOR", "FRAME"]


def test_the_no_deps_install_state_the_wave_1_auditor_measured(block, capsys):
    """The exact state this probe now has to fire on (coordinator relay, P6).

    `pyproject.toml` declares opencv-python-headless, Pillow and matplotlib as hard
    runtime deps, so a plain `pip install armature-studio` brings them. What it does not
    cover is a **source checkout without them, or a `--no-deps` install** — measured
    there: `armature check` printed "all modules resolved" and exited 0 while
    `aapose.draw_body` raised ModuleNotFoundError: cv2. Blocking all three roots at once
    reproduces that install without one, exactly as the wave-1 auditor did.
    """
    block("cv2", "PIL", "matplotlib")
    rc = cli.main(["check", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert payload["modules"]["aapose"] == "needs-cv2/matplotlib"
    assert payload["modules"]["donor_gate"] == "needs-PIL"
    assert payload["modules"]["blender_scene"] == "needs-blender"
    assert payload["modules"]["gates"] == "ok"          # numpy is present, so this row is
    assert set(payload["missing"]) >= {"aapose", "donor_gate"}
    assert "blender_scene" not in payload["missing"]    # the one expected condition
    assert rc == 1


def test_the_plain_summary_line_names_the_unresolved_rows(block, capsys):
    block("cv2", "PIL", "matplotlib")
    rc = cli.main(["check"])
    out = capsys.readouterr().out
    assert "all modules resolved" not in out
    assert "UNRESOLVED:" in out and "aapose" in out
    assert rc == 1


def _parse_halt(output, prefix):
    marker = f"{prefix}_HALT "
    halts = [ln for ln in output.splitlines() if ln.startswith(marker)]
    assert len(halts) == 1, output
    return json.loads(halts[0][len(marker):], parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))


def test_cli_verify_canon_spec_donor_and_canon_gate_halt_cleanly_at_exit_2(tmp_path, capsys):
    """F-1c8a3b18, F-3ee2a31c, F-53847d45: malformed CLI inputs exit 2 with structured *_HALT JSON."""
    from armature_core.errors import GateCanon
    import canon_gate

    # 1. NaN literal seed refuses cleanly without printing bare NaN to stdout.
    nan_graph = tmp_path / "nan_seed.json"
    nan_graph.write_text(
        '{"10": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"}}, '
        '"49": {"class_type": "EmptyHunyuanLatentVideo", "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1}}, '
        '"3": {"class_type": "KSampler", "inputs": {"seed": NaN, "control_after_generate": "fixed"}}}',
        encoding="utf-8",
    )
    rc_nan = cli.main(["verify", str(nan_graph), "--frame", "832,480,81"])
    out_nan = capsys.readouterr().out
    assert rc_nan == 2
    assert "NaN" not in out_nan
    halt_nan = _parse_halt(out_nan, "VERIFY")
    assert halt_nan["evidence"]["clause"] == "non_finite_graph_value"

    str_seed_graph = tmp_path / "str_seed.json"
    str_seed_graph.write_text(
        json.dumps({
            "10": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"}},
            "49": {"class_type": "EmptyHunyuanLatentVideo",
                   "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"seed": "bad", "control_after_generate": "fixed"}},
        }),
        encoding="utf-8",
    )
    assert cli.main(["verify", str(str_seed_graph), "--frame", "832,480,81"]) == 2
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "seed_not_pinned"

    # 2. Missing graph, bad --frame, and bad --attribution halt at exit 2 with typed RouteGate clauses.
    assert cli.main(["verify", str(tmp_path / "missing_graph.json"), "--frame", "832,480,81"]) == 2
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "unparseable_file"

    valid_graph = tmp_path / "valid.json"
    valid_graph.write_text(
        json.dumps({
            "10": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"}},
            "49": {"class_type": "EmptyHunyuanLatentVideo",
                   "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"seed": 42, "control_after_generate": "fixed"}},
        }),
        encoding="utf-8",
    )
    assert cli.main(["verify", str(valid_graph), "--frame", "bad"]) == 2
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "frame_triple"

    assert cli.main(["verify", str(valid_graph), "--frame", "832,480,81", "--attribution", "{bad"]) == 2
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "unreadable_attribution"

    # 3. Missing/corrupt --census refuses in both armature canon and canon_gate.py.
    missing_census = tmp_path / "missing_census.json"
    assert cli.main(["canon", "--census", str(missing_census), "subjects"]) == 2
    assert _parse_halt(capsys.readouterr().out, "CANON")["evidence"]["clause"] == "unreadable_census"

    bad_census = tmp_path / "bad_census.json"
    bad_census.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(GateCanon) as cg_exc:
        canon_gate.main(["--census", str(bad_census), "resolve", "--subject", "PROBE"])
    assert cg_exc.value.evidence["clause"] == "unreadable_census"

    # 4. armature spec check and armature donor check refuse missing inputs cleanly at exit 2.
    assert cli.main(["spec", "check", str(tmp_path / "missing_spec.json")]) == 2
    assert _parse_halt(capsys.readouterr().out, "SPEC")["evidence"]["clause"] == "unreadable_spec"

    assert cli.main([
        "donor", "check",
        "--frames", str(tmp_path / "missing_frames"),
        "--detection", str(tmp_path / "missing_det.json"),
    ]) == 2
    assert _parse_halt(capsys.readouterr().out, "DONOR")["evidence"]["clause"] == "unreadable_gate_input"


def test_gates_subcommand_exposes_all_owning_modules_including_parts_for_gate_d(capsys):
    """F-00c5bc73: `armature gates --gate D --json` must expose both rig_gates and parts."""
    rc_d = cli.main(["gates", "--gate", "D", "--json"])
    assert rc_d == 0
    payload_d = json.loads(capsys.readouterr().out)
    assert payload_d["gate"] == "D"
    assert payload_d["module"] == "rig_gates"
    assert "rig_gates" in payload_d["modules"]
    assert "parts" in payload_d["modules"]

    rc_all = cli.main(["gates", "--json"])
    assert rc_all == 0
    rows = json.loads(capsys.readouterr().out)
    by_gate = {r["gate"]: r for r in rows}
    assert "parts" in by_gate["D"]["modules"]
    assert by_gate["ALPHA"]["modules"] == ["turnaround", "startframe"]

    rc_bad = cli.main(["gates", "--gate", "NO_SUCH_GATE"])
    assert rc_bad == 2
    assert "unknown gate" in capsys.readouterr().out


def test_canon_subjects_json_is_valid_json_and_text_keeps_canon_ok(capsys):
    """F-3746ca88: `canon subjects --json` prints pure JSON; text mode keeps CANON_OK."""
    rc_json = cli.main(["canon", "subjects", "--json"])
    out_json = capsys.readouterr().out
    assert rc_json == 0
    assert "CANON_OK" not in out_json
    rows = json.loads(out_json)
    by_subj = {r["subject"]: r for r in rows}
    assert by_subj["BLACKGUARD"]["verdict"] == "ARMED"
    assert by_subj["PERFORMER"]["verdict"] == "IDENTITY_ONLY"

    rc_txt = cli.main(["canon", "subjects"])
    out_txt = capsys.readouterr().out
    assert rc_txt == 0
    ok_payload = load_ok_payload(out_txt, "CANON_OK")
    assert ok_payload["cmd"] == "subjects"
    assert "BLACKGUARD" in ok_payload["subjects"]


def test_cli_unexpected_exception_emits_halt_json_at_exit_1(monkeypatch, capsys):
    """F-3746ca88: unexpected exceptions in CLI subcommands emit six-key *_HALT JSON via parts."""
    def _boom(_args):
        raise RuntimeError("boom \u2264 5")

    monkeypatch.setattr(cli, "_cmd_verify", _boom)
    rc = cli.main(["verify", "ignored.json"])
    out = capsys.readouterr().out
    assert rc == 1
    halt = _parse_halt(out, "VERIFY")
    assert halt["gate"] is None
    assert halt["error"] == "RuntimeError"
    assert "<=" in halt["message"]
    assert "\u2264" not in halt["message"]
    assert halt["outcome"].startswith("FAILED")


def test_cli_happy_paths_canon_verify_spec_and_donor(tmp_path, capsys):
    """F-f12adea9: happy-path CLI coverage for canon, verify, spec check --g1, and donor check."""
    import numpy as np
    from PIL import Image
    from armature_core import lift_solve as LS

    canon_dir = tmp_path / "canon_root"
    canon_dir.mkdir()
    canon_file = canon_dir / "hero.surfaces.json"
    canon_file.write_text(json.dumps({
        "schema": 1,
        "surfaces": [
            {"id": "coat", "occupant": {"kind": "prompt", "phrase": "red coat", "ratified": True}},
        ],
        "legal_clauses": [
            {"id": "c1", "phrase": "studio", "class": "framing"},
        ],
    }), encoding="utf-8")
    census_file = tmp_path / "census.json"
    census_file.write_text(json.dumps({
        "HERO": {"surfaces": "hero.surfaces.json"},
        "GHOST": {"surfaces": None, "reason": "identity only"},
    }), encoding="utf-8")

    # canon resolve (ARMED and IDENTITY_ONLY), coverage, check, spend
    assert cli.main(["canon", "--roots", str(canon_dir), "--census", str(census_file),
                     "resolve", "--subject", "HERO"]) == 0
    assert load_ok_payload(capsys.readouterr().out, "CANON_OK")["verdict"] == "RESOLVED"

    assert cli.main(["canon", "--census", str(census_file),
                     "resolve", "--subject", "GHOST"]) == 0
    assert load_ok_payload(capsys.readouterr().out, "CANON_OK")["verdict"] == "IDENTITY_ONLY"

    assert cli.main(["canon", "coverage", "--canon", str(canon_file)]) == 0
    assert load_ok_payload(capsys.readouterr().out, "CANON_OK")["ratified"] == 1

    assert cli.main(["canon", "check", "--canon", str(canon_file),
                     "--prompt", "red coat studio"]) == 0
    assert load_ok_payload(capsys.readouterr().out, "CANON_OK")["verdict"] == "COVERED"

    spend_out = tmp_path / "fresh_spend_dir"
    assert cli.main(["canon", "--roots", str(canon_dir), "--census", str(census_file),
                     "spend", "--subject", "HERO", "--prompt", "red coat studio",
                     "--out", str(spend_out)]) == 0
    assert load_ok_payload(capsys.readouterr().out, "CANON_OK")["verdict"] == "ARMED"

    # verify happy path
    graph_path = tmp_path / "clean_graph.json"
    graph_path.write_text(json.dumps({
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"}},
        "49": {"class_type": "EmptyHunyuanLatentVideo",
               "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1}},
        "3": {"class_type": "KSampler", "inputs": {"seed": 42, "control_after_generate": "fixed"}},
    }), encoding="utf-8")
    assert cli.main(["verify", str(graph_path), "--frame", "832,480,81"]) == 0
    assert load_ok_payload(capsys.readouterr().out, "VERIFY_OK")["cmd"] == "verify"

    # spec check --g1 happy path
    asset = tmp_path / "hero.glb"
    asset.write_bytes(b"glb")
    spec_path = tmp_path / "shot.json"
    spec_path.write_text(json.dumps({
        "spec_version": 1,
        "name": "cli_test",
        "generator": "wan-vace",
        "asset": {"path": str(asset)},
        "resolution": {"width": 832, "height": 480},
        "frames": {"count": 33, "fps": 24},
        "channels": ["depth"],
    }), encoding="utf-8")
    assert cli.main(["spec", "check", str(spec_path), "--g1"]) == 0
    spec_ok = load_ok_payload(capsys.readouterr().out, "SPEC_OK")
    assert spec_ok["g1"] is True

    # donor check happy path
    frames_dir = tmp_path / "donor_frames"
    frames_dir.mkdir()
    for i in range(4):
        arr = np.full((8, 8, 3), i * 30, dtype=np.uint8)
        Image.fromarray(arr).save(frames_dir / f"{i:05d}.png")
    lm = [[0.5, 0.5]] * len(LS.POSE_LANDMARKS)
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps([{"frame": i, "fired": True, "image": lm} for i in range(4)]),
                        encoding="utf-8")
    assert cli.main(["donor", "check", "--frames", str(frames_dir), "--detection", str(det_path)]) == 0
    assert "verdict" in load_ok_payload(capsys.readouterr().out, "DONOR_OK")
