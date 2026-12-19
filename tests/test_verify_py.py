"""Tests for the cross-platform stdlib verifier at repo root (verify.py)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VERIFY_PY = REPO / "verify.py"


def _load_verify():
    spec = importlib.util.spec_from_file_location("armature_verify_py", VERIFY_PY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_verify_py_help_exits_zero():
    proc = subprocess.run(
        [sys.executable, str(VERIFY_PY), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--no-site" in proc.stdout
    assert "--no-package" in proc.stdout
    assert "--pip-audit" in proc.stdout
    assert "--filter" in proc.stdout
    assert "--json" in proc.stdout
    assert "--python" in proc.stdout


def test_verify_py_preflight_refuses_missing_interpreter_or_node(tmp_path, monkeypatch):
    mod = _load_verify()
    missing_py = str(tmp_path / "does-not-exist-python")
    rc = mod.main(["--python", missing_py, "--no-site", "--no-package"])
    assert rc == 2

    monkeypatch.setattr(mod, "_resolve_tool", lambda _name: None)
    rc_node = mod.main(["--python", sys.executable])
    assert rc_node == 2


def test_verify_py_stubbed_four_legs_pass_and_write_receipt(tmp_path, monkeypatch, capsys):
    mod = _load_verify()
    monkeypatch.setattr(mod, "REPO", tmp_path)
    monkeypatch.setattr(mod, "_resolve_tool", lambda name: f"/usr/bin/{name}")

    def fake_run(cmd, *, cwd=None, env=None, json_mode=False):
        if "-m" in cmd and "pytest" in cmd:
            return 0, "42 passed in 0.10s\n"
        return 0, ""

    monkeypatch.setattr(mod, "_run_cmd", fake_run)
    monkeypatch.setattr(mod, "_leg_package", lambda _py, *, json_mode=False: (0, ""))
    monkeypatch.setattr(mod, "_leg_site", lambda *, json_mode=False: (0, ""))

    rc = mod.main(["--python", sys.executable, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["overall"] == "PASS"
    assert len(payload["legs"]) == 4
    assert all(leg["Outcome"] == "PASS" for leg in payload["legs"])
    receipts = list((tmp_path / "outputs" / "verify").glob("*.json"))
    assert len(receipts) == 1
    assert json.loads(receipts[0].read_text(encoding="utf-8"))["overall"] == "PASS"


def test_verify_py_refuses_opt_pass_count_mismatch(tmp_path, monkeypatch, capsys):
    mod = _load_verify()
    monkeypatch.setattr(mod, "REPO", tmp_path)

    def fake_run(cmd, *, cwd=None, env=None, json_mode=False):
        if "-O" in cmd:
            return 0, "41 passed in 0.10s\n"
        return 0, "42 passed in 0.10s\n"

    monkeypatch.setattr(mod, "_run_cmd", fake_run)

    rc = mod.main(["--python", sys.executable, "--no-site", "--no-package", "--json"])
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["overall"] == "REFUSED"
    assert "mismatch" in payload["legs"][1]["Detail"]


def test_verify_py_filter_and_skips_report_pass_partial(tmp_path, monkeypatch, capsys):
    mod = _load_verify()
    monkeypatch.setattr(mod, "REPO", tmp_path)
    seen_cmds = []

    def fake_run(cmd, *, cwd=None, env=None, json_mode=False):
        seen_cmds.append(list(cmd))
        return 0, "3 passed in 0.05s\n"

    monkeypatch.setattr(mod, "_run_cmd", fake_run)

    rc = mod.main([
        "--python", sys.executable,
        "--no-site", "--no-package",
        "--filter", "test_alpha",
        "--json",
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["overall"] == "PASS_PARTIAL"
    assert all("-k" in cmd and "test_alpha" in cmd for cmd in seen_cmds)
