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


def test_review_desk_loopback_host_header_enforcement(tmp_path: Path) -> None:
    """Insight 39e5a47b: reject non-loopback, missing, malformed, and wrong-port Host headers
    across all GET and POST routes while permitting valid loopback Host headers.
    """
    import http.client

    desk = _seed_desk(tmp_path / "host_guard_desk")
    RD.save_review(desk, "W01c", {"verdict": "PASS", "rating": 5, "notes": "Canary secret note"})
    srv = RD.start_review_desk(desk, host="127.0.0.1", port=0, serve_forever=False)
    port = srv.server_port
    wrong_port = port + 1 if port < 65535 else port - 1
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        get_routes = (
            "/",
            "/index.html",
            "/favicon.ico",
            "/favicon.svg",
            "/api/state",
            "/api/export.json",
            "/api/export.csv",
            "/api/export.md",
            "/media/clips/walk_01.mp4",
        )
        bad_hosts = (
            f"evil.example:{port}",
            f"rebind.example:{port}",
            "evil.example",
            f"127.0.0.1:{wrong_port}",
            f"localhost:{wrong_port}",
            f"[::1]:{wrong_port}",
            "",
            "[::1",
            "127.0.0.1:notaport",
        )

        # 1. Every GET route rejects every bad Host header with HTTP 403
        for bad_host in bad_hosts:
            for route in get_routes:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.putrequest("GET", route, skip_host=True)
                    conn.putheader("Host", bad_host)
                    conn.endheaders()
                    resp = conn.getresponse()
                    raw = resp.read()
                    assert resp.status == 403, f"expected 403 for GET {route} Host={bad_host!r}, got {resp.status}"
                    if route.startswith("/api/"):
                        payload = json.loads(raw.decode("utf-8"))
                        assert "forbidden host header" in payload["error"].lower(), payload
                    else:
                        assert b"forbidden host header" in raw.lower(), raw
                finally:
                    conn.close()

        # 2. Missing Host header altogether -> HTTP 403 across all GET routes and POST
        for route in get_routes:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.putrequest("GET", route, skip_host=True)
                conn.endheaders()
                resp = conn.getresponse()
                raw = resp.read()
                assert resp.status == 403, f"expected 403 for missing Host on GET {route}, got {resp.status}"
                assert b"forbidden host header" in raw.lower(), raw
            finally:
                conn.close()

        # 3. POST routes (/api/review/* and non-API) also enforce Host check
        for post_route in ("/api/review/W01c", "/unknown"):
            body = json.dumps({"verdict": "PASS"}).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.putrequest("POST", post_route, skip_host=True)
                conn.putheader("Host", f"evil.example:{port}")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(body)))
                conn.endheaders(body)
                resp = conn.getresponse()
                raw = resp.read()
                assert resp.status == 403, f"expected 403 for POST {post_route}, got {resp.status}"
                assert b"forbidden host header" in raw.lower(), raw
            finally:
                conn.close()

        # 4. Valid loopback Host headers (with matching port and with omitted port) pass on GET routes
        valid_hosts = (
            f"127.0.0.1:{port}",
            f"localhost:{port}",
            f"[::1]:{port}",
            "127.0.0.1",
            "localhost",
            "[::1]",
        )
        for good_host in valid_hosts:
            for route in ("/", "/api/state", "/api/export.json", "/media/clips/walk_01.mp4"):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.putrequest("GET", route, skip_host=True)
                    conn.putheader("Host", good_host)
                    conn.endheaders()
                    resp = conn.getresponse()
                    raw = resp.read()
                    assert resp.status == 200, (
                        f"expected 200 for GET {route} Host={good_host!r}, got {resp.status}: {raw!r}"
                    )
                finally:
                    conn.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_review_desk_media_allowlist_stat_cache_invalidation_and_security(tmp_path: Path) -> None:
    """Insight 68e52328: steady-state O(1) media allowlist lookup keyed by catalog.json stat,
    live reload on catalog changes, corrupt catalog recovery, symlink escape rejection,
    and concurrent ThreadingHTTPServer Range reads.
    """
    import http.client
    from concurrent.futures import ThreadPoolExecutor
    from unittest import mock

    desk = tmp_path / "cache_desk"
    clips_dir = desk / "clips"
    clips_dir.mkdir(parents=True)
    n_clips = 250
    items = []
    for i in range(n_clips):
        rel = f"clips/clip_{i:04d}.mp4"
        (desk / rel).write_bytes(f"CLIP-{i:04d}-0123456789ABCDEF".encode("ascii"))
        items.append(
            {
                "id": f"C{i:04d}",
                "title": f"Clip {i}",
                "sprint": "S92",
                "character": "Warden",
                "category": "Walk",
                "movement_type": "walk",
                "pipeline": "pmbank",
                "mp4_rel": rel,
            }
        )
    cat_path = desk / "catalog.json"
    cat_path.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")

    srv = RD.start_review_desk(desk, host="127.0.0.1", port=0, serve_forever=False)
    port = srv.server_port
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        # 1. Cold warm-up populates the stat-keyed cache
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/media/clips/clip_0000.mp4", headers={"Range": "bytes=0-8"})
        r0 = conn.getresponse()
        assert r0.status == 206 and r0.read() == b"CLIP-0000"

        # 2. Warm steady-state: 0 load_catalog calls and <= 1 Path.resolve call per hit (0 on miss)
        resolve_calls = 0
        orig_resolve = Path.resolve

        def _counting_resolve(self: Path, *args, **kwargs):
            nonlocal resolve_calls
            resolve_calls += 1
            return orig_resolve(self, *args, **kwargs)

        with (
            mock.patch.object(RD, "load_catalog", wraps=RD.load_catalog) as spy_load,
            mock.patch.object(Path, "resolve", _counting_resolve),
        ):
            for k in range(20):
                idx = (k * 11) % n_clips
                conn.request("GET", f"/media/clips/clip_{idx:04d}.mp4", headers={"Range": "bytes=0-8"})
                resp = conn.getresponse()
                body = resp.read()
                assert resp.status == 206
                assert body == f"CLIP-{idx:04d}".encode("ascii")
            assert spy_load.call_count == 0, f"expected 0 warm catalog reloads, got {spy_load.call_count}"
            assert resolve_calls == 20, f"expected 1 Path.resolve/hit (20 total), got {resolve_calls}"

            # Uncatalogued miss executes 0 load_catalog calls and 0 Path.resolve calls
            resolve_calls = 0
            conn.request("GET", "/media/clips/uncatalogued.mp4")
            r_miss = conn.getresponse()
            r_miss.read()
            assert r_miss.status == 404
            assert spy_load.call_count == 0
            assert resolve_calls == 0

        # 3. Live cache invalidation when catalog.json adds/removes clips without server restart
        (clips_dir / "clip_added.mp4").write_bytes(b"ADDED-CLIP-DATA")
        updated_items = items[1:] + [
            {
                "id": "C_ADDED",
                "title": "Added Clip",
                "mp4_rel": "clips/clip_added.mp4",
            }
        ]
        # Atomic replace changes inode + size + mtime_ns immediately
        tmp_cat = desk / "catalog.json.tmp"
        tmp_cat.write_text(json.dumps({"version": 1, "items": updated_items}), encoding="utf-8")
        os.replace(tmp_cat, cat_path)

        conn.request("GET", "/media/clips/clip_added.mp4")
        r_add = conn.getresponse()
        assert r_add.status == 200 and r_add.read() == b"ADDED-CLIP-DATA"

        conn.request("GET", "/media/clips/clip_0000.mp4")
        r_rem = conn.getresponse()
        r_rem.read()
        assert r_rem.status == 404

        # 4. Corrupt catalog returns 500 and is NOT cached; fixing catalog recovers automatically
        cat_path.write_text("{corrupt_json", encoding="utf-8")
        conn.request("GET", "/media/clips/clip_added.mp4")
        r_500 = conn.getresponse()
        err_500 = json.loads(r_500.read().decode("utf-8"))
        assert r_500.status == 500 and "error" in err_500

        cat_path.write_text(json.dumps({"version": 1, "items": updated_items}), encoding="utf-8")
        conn.request("GET", "/media/clips/clip_added.mp4")
        r_rec = conn.getresponse()
        assert r_rec.status == 200 and r_rec.read() == b"ADDED-CLIP-DATA"

        # 5. Absent catalog.json returns 404 and reloads when recreated
        cat_path.unlink()
        conn.request("GET", "/media/clips/clip_added.mp4")
        r_abs = conn.getresponse()
        r_abs.read()
        assert r_abs.status == 404

        cat_path.write_text(json.dumps({"version": 1, "items": updated_items}), encoding="utf-8")
        conn.request("GET", "/media/clips/clip_added.mp4")
        r_reborn = conn.getresponse()
        assert r_reborn.status == 200 and r_reborn.read() == b"ADDED-CLIP-DATA"

        # 6. Post-cache symlink/escape check: containment runs live on every hit
        outside_secret = tmp_path / "outside_secret.mp4"
        outside_secret.write_bytes(b"SECRET-OUTSIDE-DESK")
        escaped_resolve = outside_secret.resolve()
        orig_res = Path.resolve

        def _fake_symlink_escape(self: Path, *args, **kwargs):
            if self.name == "clip_added.mp4":
                return escaped_resolve
            return orig_res(self, *args, **kwargs)

        with mock.patch.object(Path, "resolve", _fake_symlink_escape):
            conn.request("GET", "/media/clips/clip_added.mp4")
            r_esc = conn.getresponse()
            r_esc.read()
            assert r_esc.status == 404

        conn.close()

        # 7. Concurrent ThreadingHTTPServer Range reads stay consistent and fast
        def _worker(worker_id: int) -> list[bytes]:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            out: list[bytes] = []
            try:
                for step in range(10):
                    idx = 1 + ((worker_id * 13 + step) % (n_clips - 1))
                    c.request("GET", f"/media/clips/clip_{idx:04d}.mp4", headers={"Range": "bytes=0-8"})
                    resp = c.getresponse()
                    data = resp.read()
                    assert resp.status == 206
                    assert data == f"CLIP-{idx:04d}".encode("ascii")
                    out.append(data)
            finally:
                c.close()
            return out

        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_worker, wid) for wid in range(8)]
            results = [f.result() for f in futs]
        assert sum(len(x) for x in results) == 80
    finally:
        srv.shutdown()
        srv.server_close()
