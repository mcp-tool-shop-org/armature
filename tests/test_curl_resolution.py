"""Cross-platform native curl resolution tests (zero Python networking imports)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from armature_core import parts  # noqa: E402
import build_submit_payload as BSUB  # noqa: E402
import build_uploads_payload as BUP  # noqa: E402
import fetch_run as FR  # noqa: E402


def test_resolve_curl_executable_prefers_curl_exe_then_curl(monkeypatch):
    monkeypatch.setattr(parts.shutil, "which", lambda name: "/bin/curl.exe" if name == "curl.exe" else None)
    assert parts.resolve_curl_executable() == "/bin/curl.exe"

    monkeypatch.setattr(parts.shutil, "which", lambda name: "/usr/bin/curl" if name == "curl" else None)
    assert parts.resolve_curl_executable() == "/usr/bin/curl"

    monkeypatch.setattr(parts.shutil, "which", lambda _name: None)
    expected = "curl.exe" if os.name == "nt" else "curl"
    assert parts.resolve_curl_executable() == expected


def test_submit_and_upload_use_resolved_curl(tmp_path, monkeypatch):
    seen = []

    def fake_run(cmd, **kw):
        seen.append(list(cmd))
        return subprocess.CompletedProcess(
            cmd, 0, json.dumps({"prompt_id": "p1", "name": "n.png"}), ""
        )

    monkeypatch.setattr(BSUB, "resolve_curl_executable", lambda: "/usr/bin/curl")
    monkeypatch.setattr(BUP, "resolve_curl_executable", lambda: "/usr/bin/curl")
    monkeypatch.setattr(BSUB.subprocess, "run", fake_run)
    monkeypatch.setattr(BUP.subprocess, "run", fake_run)

    BSUB.post_prompt({}, base_url="https://cloud.comfy.org", api_key="k", body_path=str(tmp_path / "b.json"))
    BSUB._curl_get_json("https://cloud.comfy.org/api/history/p1", api_key="k")
    img = tmp_path / "a.png"
    img.write_bytes(b"png")
    BUP.curl_upload(str(img), base_url="https://cloud.comfy.org", api_key="k")

    assert len(seen) == 3
    assert all(cmd[0] == "/usr/bin/curl" for cmd in seen)


def test_fetch_run_passes_curl_bin_env_and_uses_constant_fallback(tmp_path, monkeypatch):
    for cmd in (FR.DOWNLOAD_PS, FR.DOWNLOAD_PS_NO_URLS):
        assert f"$env:{FR.CURL_BIN_ENV}" in cmd
        assert "'curl.exe'" in cmd
        assert "'curl'" in cmd

    captured_env = {}
    manifest = tmp_path / "urls.json"
    out_file = tmp_path / "00000.png"
    manifest.write_text(json.dumps([{"out": str(out_file), "url": "https://example.invalid/0.png"}]), encoding="utf-8")

    def fake_run(cmd, **kw):
        captured_env.update(kw.get("env") or {})
        out_file.write_bytes(FR.PNG_SIGNATURE + b"\x00" * 8)
        exits = captured_env[FR.EXITS_ENV]
        Path(exits).write_text(
            json.dumps([{"out": str(out_file), "url": "https://example.invalid/0.png", "code": 0, "message": ""}]),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(FR, "resolve_curl_executable", lambda: "/usr/bin/curl")
    monkeypatch.setattr(FR, "gate_downloader_shell", lambda: {"resolved": "/usr/bin/pwsh"})
    monkeypatch.setattr(FR.subprocess, "run", fake_run)

    FR.download(str(manifest))
    assert captured_env[FR.CURL_BIN_ENV] == "/usr/bin/curl"
