"""Unit, live-HTTP, and CLI tests for armature_core.review_desk."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from armature_core import cli
from armature_core import review_desk as RD
from conftest import REPO, TOOLS, load_ok_payload


def _seed_desk(desk_dir: Path) -> Path:
    desk_dir.mkdir(parents=True, exist_ok=True)
    media_dir = desk_dir / "clips"
    media_dir.mkdir(exist_ok=True)
    (media_dir / "walk_01.mp4").write_bytes(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    catalog = {
        "version": 1,
        "items": [
            {
                "id": "W01c",
                "title": "Hero Walk 01",
                "sprint": "S88",
                "character": "Warden",
                "category": "Walk",
                "movement_type": "walk",
                "pipeline": "pmbank",
                "mp4_rel": "clips/walk_01.mp4",
                "metrics": {"pmbank_bytes": 1584, "crc32": "0x1234abcd", "cadence_spm": 108.0},
            },
            {
                "id": "M01",
                "title": "Spider Patrol",
                "sprint": "S89",
                "character": "Spider",
                "category": "Monster",
                "movement_type": "patrol",
                "pipeline": "arachnid",
                "mp4_rel": "clips/missing.mp4",
            },
        ],
    }
    (desk_dir / "catalog.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    return desk_dir


def test_review_desk_catalog_atomic_ledger_exports_and_refusals(tmp_path: Path) -> None:
    desk = _seed_desk(tmp_path / "desk")

    # Empty defaults when absent
    empty = tmp_path / "empty_desk"
    empty.mkdir()
    assert RD.load_catalog(empty) == {"version": 1, "items": []}
    assert RD.load_ledger(empty)["reviews"] == {}

    val = RD.validate_catalog(desk)
    assert val["item_count"] == 2
    assert val["media_present"] == 1
    assert val["media_missing"] == ["clips/missing.mp4"]

    # Save first review, then update to record history and events JSONL
    e1 = RD.save_review(
        desk,
        "W01c",
        {"verdict": "polish", "rating": 4, "issues": ["Loop Seam"], "tags": ["Hero Ready"], "notes": "Tighten seam"},
    )
    assert e1["verdict"] == "POLISH" and e1["rating"] == 4
    e2 = RD.save_review(
        desk,
        "W01c",
        {"verdict": "PASS", "rating": 9, "issues": [], "tags": ["Hero Ready"], "alt_slot": "canon_walk", "notes": "Locked"},
    )
    assert e2["verdict"] == "PASS" and e2["rating"] == 5
    assert len(e2["history"]) == 1 and e2["history"][0]["verdict"] == "POLISH"
    events_lines = (desk / "review_events.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(events_lines) == 2

    # Also save an extra non-catalog clip review
    RD.save_review(desk, "EXTRA_01", {"verdict": "REASSIGN", "rating": 3, "notes": "Alt slot"})

    md = RD.export_ledger_markdown(desk, title="Studio Review Summary")
    assert "# Studio Review Summary" in md
    assert "`W01c`" in md and "Alt-Slot: canon_walk" in md
    assert "`EXTRA_01`" in md
    assert "`M01`" not in md

    md_all = RD.export_ledger_markdown(desk, include_unjudged=True)
    assert "`M01`" in md_all

    csv_text = RD.export_ledger_csv(desk)
    assert "clip_id,sprint,character" in csv_text
    assert '"W01c"' in csv_text

    # Error clauses
    missing_dir = tmp_path / "no_such_desk"
    for fn in (
        lambda: RD.validate_catalog(missing_dir),
        lambda: RD.save_review(missing_dir, "X", {"verdict": "PASS"}),
        lambda: RD.export_ledger_markdown(missing_dir),
        lambda: RD.export_ledger_csv(missing_dir),
        lambda: RD.start_review_desk(missing_dir, serve_forever=False),
    ):
        with pytest.raises(RD.ReviewDeskError) as exc_md:
            fn()
        assert exc_md.value.evidence["clause"] == "review_desk_dir_missing"

    with pytest.raises(RD.ReviewDeskError) as exc_v:
        RD.save_review(desk, "W01c", {"verdict": "BOGUS"})
    assert exc_v.value.evidence["clause"] == "review_invalid_verdict"

    bad_cat_dir = tmp_path / "bad_cat"
    bad_cat_dir.mkdir()
    (bad_cat_dir / "catalog.json").write_text("{corrupt", encoding="utf-8")
    with pytest.raises(RD.ReviewDeskError) as exc_bc:
        RD.load_catalog(bad_cat_dir)
    assert exc_bc.value.evidence["clause"] == "review_invalid_catalog"

    (bad_cat_dir / "catalog.json").write_text(json.dumps({"items": [{"id": "A"}, {"id": "A"}]}), encoding="utf-8")
    with pytest.raises(RD.ReviewDeskError) as exc_dup:
        RD.validate_catalog(bad_cat_dir)
    assert exc_dup.value.evidence["clause"] == "review_invalid_catalog"

    (bad_cat_dir / "catalog.json").write_text(
        json.dumps({"items": [{"id": "A", "mp4_rel": "../../etc/passwd"}]}), encoding="utf-8"
    )
    with pytest.raises(RD.ReviewDeskError) as exc_trav:
        RD.validate_catalog(bad_cat_dir)
    assert exc_trav.value.evidence["clause"] == "review_path_traversal"


def _assert_interactive_controls_labelled(html: str) -> None:
    """Raise unless every form control exposes a <label for=...> or non-empty aria-label."""
    from html.parser import HTMLParser

    class _ControlAudit(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.label_fors: set[str] = set()
            self.controls: list[tuple[str, dict[str, str | None]]] = []
            self.elements_by_id: dict[str, tuple[str, dict[str, str | None]]] = {}

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attr_map = dict(attrs)
            if tag == "label" and attr_map.get("for"):
                self.label_fors.add(attr_map["for"] or "")
            if attr_map.get("id"):
                self.elements_by_id[attr_map["id"] or ""] = (tag, attr_map)
            if tag in ("input", "select", "textarea"):
                self.controls.append((tag, attr_map))

    parser = _ControlAudit()
    parser.feed(html)
    if not parser.controls:
        raise AssertionError("Review Desk HTML exposed zero <input>/<select>/<textarea> controls")
    for tag, attrs in parser.controls:
        cid = (attrs.get("id") or "").strip()
        aria = (attrs.get("aria-label") or "").strip()
        if not aria and cid not in parser.label_fors:
            raise AssertionError(
                f"unlabelled <{tag}> control (id={cid!r}): missing <label for=...> and aria-label"
            )
    for required_id in ("qSearch", "fChar", "fCat", "altSlot", "notes"):
        if required_id not in parser.elements_by_id:
            raise AssertionError(f"missing expected Review Desk control #{required_id}")
        _tag, attrs = parser.elements_by_id[required_id]
        if required_id not in parser.label_fors and not (attrs.get("aria-label") or "").strip():
            raise AssertionError(f"control #{required_id} lacks <label for=...> and aria-label")
    status_pills = parser.elements_by_id.get("statusPills")
    if status_pills is None or not (status_pills[1].get("aria-label") or "").strip():
        raise AssertionError("verdict filter group #statusPills lacks non-empty aria-label")


def test_review_desk_live_localhost_http_range_post_and_security(tmp_path: Path) -> None:
    import re

    desk = _seed_desk(tmp_path / "http_desk")
    srv = RD.start_review_desk(desk, host="127.0.0.1", port=0, title="Test <Desk>", serve_forever=False)
    base = f"http://127.0.0.1:{srv.server_port}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        # HTML index escapes title and preserves accessibility, theme, focus, and icon invariants
        with urlopen(f"{base}/", timeout=5) as r:
            html = r.read().decode("utf-8")
            html_low = html.lower()
            assert r.status == 200
            assert "charset=utf-8" in (r.headers.get("Content-Type") or "").lower()
            assert "<title>Test &lt;Desk&gt;</title>" in html
            assert 'lang="en"' in html_low
            assert 'charset="utf-8"' in html_low
            assert 'name="viewport"' in html_low
            assert 'name="theme-color"' in html_low
            assert "<main" in html_low
            assert "aria-live" in html_low
            assert re.search(r"color-scheme\s*:\s*dark", html_low), "missing color-scheme: dark token"
            assert ":focus-visible" in html_low, "missing :focus-visible keyboard focus styling"
            for css_tok in ("--bg:", "--text:", "--accent:"):
                assert css_tok in html_low, f"missing core theme CSS token {css_tok!r}"
            assert re.search(r'<link[^>]+rel="icon"[^>]+href="[^"]+"', html_low), (
                "missing <link rel=\"icon\" href=\"...\">"
            )
            _assert_interactive_controls_labelled(html)

        # GET /favicon.ico and /favicon.svg must return HTTP 200 with non-empty SVG/icon body
        for fav_path in ("/favicon.ico", "/favicon.svg"):
            with urlopen(f"{base}{fav_path}", timeout=5) as fav_r:
                fav_body = fav_r.read()
                fav_ctype = (fav_r.headers.get("Content-Type") or "").lower()
                assert fav_r.status == 200, f"unexpected status on {fav_path}: {fav_r.status}"
                assert fav_ctype.startswith("image/"), f"unexpected content-type on {fav_path}: {fav_ctype!r}"
                assert len(fav_body) > 64, f"unexpectedly small {fav_path} body: {len(fav_body)} B"
                assert b"<svg" in fav_body or fav_ctype.startswith("image/x-icon"), fav_body[:80]

        # GET /api/state
        with urlopen(f"{base}/api/state", timeout=5) as r:
            st = json.loads(r.read().decode("utf-8"))
            assert len(st["catalog"]["items"]) == 2

        # POST /api/review/W01c
        req = Request(
            f"{base}/api/review/W01c",
            data=json.dumps({"verdict": "PASS", "rating": 5, "notes": "Great stride"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as r:
            saved = json.loads(r.read().decode("utf-8"))
            assert saved["verdict"] == "PASS"

        # Invalid POST verdict -> 400 with actionable JSON error body
        bad_req = Request(
            f"{base}/api/review/W01c",
            data=json.dumps({"verdict": "INVALID"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_400:
            urlopen(bad_req, timeout=5)
        assert exc_400.value.code == 400
        err_400 = json.loads(exc_400.value.read().decode("utf-8"))
        assert "INVALID" in err_400["error"] and "PASS" in err_400["error"], err_400

        # Cross-site POST -> 403 with actionable JSON error body
        csrf_req = Request(
            f"{base}/api/review/W01c",
            data=json.dumps({"verdict": "PASS"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_csrf:
            urlopen(csrf_req, timeout=5)
        assert exc_csrf.value.code == 403
        err_csrf = json.loads(exc_csrf.value.read().decode("utf-8"))
        assert "cross-site" in err_csrf["error"].lower(), err_csrf

        # Exports over HTTP
        for ep in ("/api/export.json", "/api/export.csv", "/api/export.md"):
            with urlopen(f"{base}{ep}", timeout=5) as r:
                assert r.status == 200
                assert b"W01c" in r.read()

        # Full media GET + HTTP Range partial content
        with urlopen(f"{base}/media/clips/walk_01.mp4", timeout=5) as r:
            assert r.status == 200
            assert r.read().startswith(b"0123456789")

        rng_req = Request(f"{base}/media/clips/walk_01.mp4", headers={"Range": "bytes=4-9"})
        with urlopen(rng_req, timeout=5) as r:
            assert r.status == 206
            assert r.headers["Content-Range"].startswith("bytes 4-9/")
            assert r.read() == b"456789"

        # Traversal rejected with 403, missing media with 404 (both with non-empty message)
        with pytest.raises(HTTPError) as exc_403:
            urlopen(f"{base}/media/%2e%2e/%2e%2e/secret.txt", timeout=5)
        assert exc_403.value.code == 403
        body_403 = exc_403.value.read().decode("utf-8")
        assert "forbidden" in body_403.lower(), body_403

        with pytest.raises(HTTPError) as exc_404:
            urlopen(f"{base}/media/clips/missing.mp4", timeout=5)
        assert exc_404.value.code == 404
        body_404 = exc_404.value.read().decode("utf-8")
        assert "not found" in body_404.lower(), body_404

        # Uncatalogued files inside desk_dir (e.g. review_ledger.json) are not exposed via /media/
        with pytest.raises(HTTPError) as exc_uncat:
            urlopen(f"{base}/media/review_ledger.json", timeout=5)
        assert exc_uncat.value.code == 404
        body_uncat = exc_uncat.value.read().decode("utf-8")
        assert body_uncat.strip(), "uncatalogued /media/ 404 returned empty body"
        assert "not found" in body_uncat.lower(), body_uncat
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_review_check_and_export_md(tmp_path: Path, capsys) -> None:
    desk = _seed_desk(tmp_path / "cli_desk")
    RD.save_review(desk, "W01c", {"verdict": "PASS", "rating": 5, "notes": "Approved"})

    rc_chk = cli.main(["review", "--desk", str(desk), "--check"])
    out_chk = capsys.readouterr().out
    assert rc_chk == 0
    ok_chk = load_ok_payload(out_chk, "REVIEW_OK")
    assert ok_chk["item_count"] == 2

    md_out = tmp_path / "ledger.md"
    rc_md = cli.main(["review", "--desk", str(desk), "--export-md", "--out", str(md_out)])
    out_md = capsys.readouterr().out
    assert rc_md == 0
    assert load_ok_payload(out_md, "REVIEW_OK")["cmd"] == "export-md"
    assert "`W01c`" in md_out.read_text(encoding="utf-8")

    rc_j = cli.main(["review", "--desk", str(desk), "--export-md", "--json"])
    assert rc_j == 0
    assert "W01c" in json.loads(capsys.readouterr().out)["markdown"]

    # Missing desk halts cleanly at exit 2
    rc_halt = cli.main(["review", "--desk", str(tmp_path / "nope"), "--check"])
    out_halt = capsys.readouterr().out
    assert rc_halt == 2
    assert "REVIEW_HALT " in out_halt
    halt = json.loads(out_halt.split("REVIEW_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "review_desk_dir_missing", halt
    assert "does not exist" in halt["message"], halt

    # Real subprocess check
    proc = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "review", "--desk", str(desk), "--export-md"],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert load_ok_payload(proc.stdout, "REVIEW_OK")["cmd"] == "export-md"
