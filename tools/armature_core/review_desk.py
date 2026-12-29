# SPDX-License-Identifier: MIT
"""Studio MP4 Review Desk — Lightweight Local Dailies Judge (Zero External Dependencies).

Pure Python stdlib HTTP server and atomic ledger persistence parameterized by ``desk_dir``,
``host`` (default ``127.0.0.1`` — localhost-only), and ``port`` (default ``8792``):

- Serves per-clip MP4 dailies with HTTP ``Range`` scrubbing and strict ``desk_dir``
  containment checks (rejecting path traversal).
- Provides one-click ``PASS`` / ``POLISH`` / ``FAIL`` / ``REASSIGN`` verdicts, star
  ratings, defect chips, role tags, alt-canon slot tagging, and review notes.
- Persists atomically to ``review_ledger.json`` (write-temp + ``os.replace``) and appends
  an audit trail to ``review_events.jsonl``.
- Exports structured Markdown, JSON, and CSV review handoffs offline or over HTTP.
"""

from __future__ import annotations

import json
import math
import os
import re
import socket
import tempfile
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

from .errors import ArmatureError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8792
DEFAULT_TITLE = "Armature · MP4 Review Desk"
VALID_VERDICTS: tuple[str, ...] = ("UNJUDGED", "PASS", "POLISH", "FAIL", "REASSIGN")
MAX_REVIEW_BODY_BYTES = 1_048_576
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none">'
    '<rect width="32" height="32" rx="7" fill="#0f1520" stroke="#263246" stroke-width="2"/>'
    '<circle cx="16" cy="8.5" r="3" fill="#58a6ff"/>'
    '<path d="M16 12v7.5M10 14.5l6-1.5 6 1.5M16 19.5l-4.5 6.5M16 19.5l4.5 6.5" '
    'stroke="#e6edf7" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    '<circle cx="16" cy="19.5" r="2" fill="#58a6ff"/>'
    "</svg>"
)
_FAVICON_BYTES = _FAVICON_SVG.encode("utf-8")
_FAVICON_DATA_URI = "data:image/svg+xml," + quote(_FAVICON_SVG, safe="=:/,;")
_LEDGER_LOCKS_GUARD = threading.Lock()
_LEDGER_LOCKS: dict[Path, threading.Lock] = {}


def _desk_lock(root: Path) -> threading.Lock:
    key = root.resolve()
    with _LEDGER_LOCKS_GUARD:
        lock = _LEDGER_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LEDGER_LOCKS[key] = lock
        return lock
_MEDIA_CONTENT_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class ReviewDeskError(ArmatureError):
    """Input, catalog, or path-containment refusal in ``review_desk`` (``gate: None``)."""


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_clip_id(clip_id: Any) -> str:
    if not isinstance(clip_id, str) or not clip_id.strip():
        raise ReviewDeskError(
            "clip_id must be a non-empty string",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "field": "clip_id",
            },
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in clip_id):
        raise ReviewDeskError(
            f"clip_id contains invalid control characters: {clip_id!r}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "field": "clip_id",
            },
        )
    return clip_id


def _parse_host_header(host_header: str) -> tuple[str, int | None] | None:
    raw = host_header.strip().lower()
    if not raw:
        return None
    if raw.startswith("["):
        end = raw.find("]")
        if end == -1:
            return None
        host = raw[1:end]
        if not host:
            return None
        rest = raw[end + 1 :]
        if not rest:
            return host, None
        if not rest.startswith(":"):
            return None
        port_s = rest[1:]
        if not (port_s.isascii() and port_s.isdigit()):
            return None
        port = int(port_s)
        if port < 1 or port > 65535:
            return None
        return host, port
    if ":" in raw:
        if raw.count(":") > 1:
            return None
        host, port_s = raw.rsplit(":", 1)
        if not host or not (port_s.isascii() and port_s.isdigit()):
            return None
        port = int(port_s)
        if port < 1 or port > 65535:
            return None
        return host, port
    return raw, None


def _catalog_path(desk_dir: Path | str) -> Path:
    return Path(desk_dir) / "catalog.json"


def _ledger_path(desk_dir: Path | str) -> Path:
    return Path(desk_dir) / "review_ledger.json"


def _events_path(desk_dir: Path | str) -> Path:
    return Path(desk_dir) / "review_events.jsonl"


def _resolve_contained_media_from_root(root: Path, rel: str) -> Path:
    """Resolve ``rel`` inside an already-resolved ``root`` or raise ``ReviewDeskError``."""
    clean_rel = str(rel).replace("\\", "/").lstrip("/")
    target = (root / clean_rel).resolve()
    if root != target and root not in target.parents:
        raise ReviewDeskError(
            f"media path escapes desk directory: {rel!r}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_path_traversal",
                "rel": rel,
            },
        )
    return target


def _resolve_contained_media(desk_dir: Path, rel: str) -> Path:
    """Resolve ``rel`` inside ``desk_dir`` or raise ``ReviewDeskError`` on traversal."""
    return _resolve_contained_media_from_root(desk_dir.resolve(), rel)


def load_catalog(desk_dir: Path | str) -> dict[str, Any]:
    """Load ``catalog.json`` from ``desk_dir``, returning an empty v1 catalog if absent."""
    cat_path = _catalog_path(desk_dir)
    if not cat_path.exists():
        return {"version": 1, "items": []}
    try:
        doc = json.loads(cat_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReviewDeskError(
            f"unable to read review catalog {cat_path}: {exc}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_catalog",
                "path": str(cat_path),
                "error": str(exc),
            },
        ) from None
    if not isinstance(doc, dict) or not isinstance(doc.get("items", []), list):
        raise ReviewDeskError(
            f"review catalog must be a JSON object with an 'items' list: {cat_path}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_catalog",
                "path": str(cat_path),
            },
        )
    return doc


def load_ledger(desk_dir: Path | str) -> dict[str, Any]:
    """Load ``review_ledger.json`` from ``desk_dir``, returning an empty v1 ledger if absent."""
    led_path = _ledger_path(desk_dir)
    if not led_path.exists():
        return {"version": 1, "updated_at": None, "reviews": {}}
    try:
        doc = json.loads(led_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReviewDeskError(
            f"unable to read review ledger {led_path}: {exc}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_catalog",
                "path": str(led_path),
                "error": str(exc),
            },
        ) from None
    if not isinstance(doc, dict) or not isinstance(doc.get("reviews", {}), dict):
        raise ReviewDeskError(
            f"review ledger must be a JSON object with a 'reviews' mapping: {led_path}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_catalog",
                "path": str(led_path),
            },
        )
    return doc


def validate_catalog(desk_dir: Path | str) -> dict[str, Any]:
    """Validate ``desk_dir``, ``catalog.json``, media containment, and ``review_ledger.json``."""
    root = Path(desk_dir)
    if not root.is_dir():
        raise ReviewDeskError(
            f"review desk directory does not exist: {root}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_desk_dir_missing",
                "desk_dir": str(root),
            },
        )
    catalog = load_catalog(root)
    ledger = load_ledger(root)
    items = catalog.get("items", [])
    seen_ids: set[str] = set()
    missing_media: list[str] = []
    present_media = 0
    for idx, it in enumerate(items):
        if not isinstance(it, dict) or not str(it.get("id", "")).strip():
            raise ReviewDeskError(
                f"catalog item at index {idx} is missing a non-empty string 'id'",
                {
                    "gate": None,
                    "andon": "ReviewDeskError",
                    "clause": "review_invalid_catalog",
                    "index": idx,
                },
            )
        cid = str(it["id"]).strip()
        if cid in seen_ids:
            raise ReviewDeskError(
                f"duplicate clip id in catalog: {cid!r}",
                {
                    "gate": None,
                    "andon": "ReviewDeskError",
                    "clause": "review_invalid_catalog",
                    "clip_id": cid,
                },
            )
        seen_ids.add(cid)
        mp4_rel = str(it.get("mp4_rel", "")).strip()
        if mp4_rel:
            target = _resolve_contained_media(root, mp4_rel)
            if target.is_file():
                present_media += 1
            else:
                missing_media.append(mp4_rel)

    counts = {v: 0 for v in VALID_VERDICTS}
    reviews = ledger.get("reviews", {})
    for it in items:
        verdict = str(reviews.get(it["id"], {}).get("verdict", "UNJUDGED")).upper()
        counts[verdict] = counts.get(verdict, 0) + 1

    return {
        "desk_dir": str(root.resolve()),
        "catalog_exists": _catalog_path(root).is_file(),
        "ledger_exists": _ledger_path(root).is_file(),
        "item_count": len(items),
        "media_present": present_media,
        "media_missing": missing_media,
        "verdict_counts": counts,
        "updated_at": ledger.get("updated_at"),
    }


def save_review(
    desk_dir: Path | str,
    clip_id: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Atomically save one clip verdict to ``review_ledger.json`` + ``review_events.jsonl``."""
    root = Path(desk_dir)
    if not root.is_dir():
        raise ReviewDeskError(
            f"review desk directory does not exist: {root}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_desk_dir_missing",
                "desk_dir": str(root),
            },
        )
    clip_id = _validate_clip_id(clip_id)
    if not isinstance(payload, Mapping):
        raise ReviewDeskError(
            f"review payload must be a JSON object, got {type(payload).__name__}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "payload_type": type(payload).__name__,
            },
        )
    verdict = str(payload.get("verdict", "UNJUDGED")).upper()
    if verdict not in VALID_VERDICTS:
        raise ReviewDeskError(
            f"invalid review verdict {verdict!r}; expected one of {list(VALID_VERDICTS)}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_verdict",
                "clip_id": clip_id,
                "verdict": verdict,
                "valid_verdicts": list(VALID_VERDICTS),
            },
        )
    raw_rating = payload.get("rating", 0)
    if isinstance(raw_rating, bool):
        raise ReviewDeskError(
            "review rating must be an integer, not bool",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "field": "rating",
            },
        )
    try:
        rating_raw = int(raw_rating or 0)
    except (TypeError, ValueError) as exc:
        raise ReviewDeskError(
            f"review rating must be an integer: {exc}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "field": "rating",
            },
        ) from exc
    rating = max(0, min(5, rating_raw))

    raw_issues = payload.get("issues", [])
    raw_tags = payload.get("tags", [])
    raw_bookmarks = payload.get("bookmarks", [])
    if isinstance(raw_issues, (str, bytes)) or not isinstance(raw_issues, list):
        raise ReviewDeskError(
            "review issues must be a list",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "field": "issues",
            },
        )
    if isinstance(raw_tags, (str, bytes)) or not isinstance(raw_tags, list):
        raise ReviewDeskError(
            "review tags must be a list",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "field": "tags",
            },
        )
    if isinstance(raw_bookmarks, (str, bytes)) or not isinstance(raw_bookmarks, list):
        raise ReviewDeskError(
            "review bookmarks must be a list of non-negative finite floats",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_payload",
                "clip_id": clip_id,
                "field": "bookmarks",
            },
        )
    parsed_bookmarks: list[float] = []
    for item in raw_bookmarks:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ReviewDeskError(
                f"review bookmark must be a finite non-negative number, got {item!r}",
                {
                    "gate": None,
                    "andon": "ReviewDeskError",
                    "clause": "review_invalid_payload",
                    "clip_id": clip_id,
                    "field": "bookmarks",
                },
            )
        val = float(item)
        if not math.isfinite(val) or val < 0.0:
            raise ReviewDeskError(
                f"review bookmark must be finite and >= 0, got {item!r}",
                {
                    "gate": None,
                    "andon": "ReviewDeskError",
                    "clause": "review_invalid_payload",
                    "clip_id": clip_id,
                    "field": "bookmarks",
                },
            )
        parsed_bookmarks.append(round(val, 3))
    bookmarks = sorted(set(parsed_bookmarks))

    with _desk_lock(root):
        ledger = load_ledger(root)
        now = _utc_now()
        prev = ledger.setdefault("reviews", {}).get(clip_id, {})
        history = list(prev.get("history", []))
        entry: dict[str, Any] = {
            "clip_id": clip_id,
            "verdict": verdict,
            "rating": rating,
            "issues": [str(x) for x in raw_issues],
            "tags": [str(x) for x in raw_tags],
            "bookmarks": bookmarks,
            "alt_slot": str(payload.get("alt_slot", "")).strip(),
            "notes": str(payload.get("notes", "")).strip(),
            "updated_at": now,
        }
        if prev and (
            prev.get("verdict") != entry["verdict"]
            or prev.get("notes") != entry["notes"]
            or prev.get("alt_slot") != entry["alt_slot"]
            or prev.get("bookmarks", []) != entry["bookmarks"]
        ):
            history.append(
                {
                    "verdict": prev.get("verdict"),
                    "rating": prev.get("rating", 0),
                    "issues": prev.get("issues", []),
                    "bookmarks": prev.get("bookmarks", []),
                    "alt_slot": prev.get("alt_slot", ""),
                    "notes": prev.get("notes", ""),
                    "updated_at": prev.get("updated_at"),
                }
            )
        entry["history"] = history[-10:]
        ledger["reviews"][clip_id] = entry
        ledger["updated_at"] = now

        led_path = _ledger_path(root)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(root),
                prefix=".review_ledger_",
                suffix=".tmp",
                delete=False,
            ) as tmp_fh:
                tmp_path = Path(tmp_fh.name)
                tmp_fh.write(json.dumps(ledger, indent=2))
                tmp_fh.flush()
                os.fsync(tmp_fh.fileno())
            os.replace(tmp_path, led_path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        ev_path = _events_path(root)
        with ev_path.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps({"ts": now, **{k: v for k, v in entry.items() if k != "history"}}) + "\n"
            )
    return entry


def export_ledger_markdown(
    desk_dir: Path | str,
    *,
    title: str = "MP4 Review Ledger Summary",
    include_unjudged: bool = False,
) -> str:
    """Export the catalog + ledger reviews as a structured Markdown summary."""
    root = Path(desk_dir)
    if not root.is_dir():
        raise ReviewDeskError(
            f"review desk directory does not exist: {root}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_desk_dir_missing",
                "desk_dir": str(root),
            },
        )
    catalog = load_catalog(root)
    ledger = load_ledger(root)
    items = catalog.get("items", [])
    reviews = ledger.get("reviews", {})
    lines = [f"# {title}", ""]
    seen: set[str] = set()
    for it in items:
        cid = str(it.get("id", ""))
        seen.add(cid)
        r = reviews.get(
            cid,
            {
                "verdict": "UNJUDGED",
                "rating": 0,
                "issues": [],
                "tags": [],
                "bookmarks": [],
                "alt_slot": "",
                "notes": "",
            },
        )
        verdict = str(r.get("verdict", "UNJUDGED")).upper()
        if not include_unjudged and verdict == "UNJUDGED" and not r.get("notes") and not r.get("bookmarks"):
            continue
        iss = f" | Issues: {', '.join(r.get('issues', []))}" if r.get("issues") else ""
        tgs = f" | Tags: {', '.join(r.get('tags', []))}" if r.get("tags") else ""
        bms_raw = [float(t) for t in r.get("bookmarks", []) if isinstance(t, (int, float)) and not isinstance(t, bool)]
        bms = f" | Bookmarks: {', '.join(f'{t:.2f}s' for t in bms_raw)}" if bms_raw else ""
        alt = f" | Alt-Slot: {r.get('alt_slot')}" if r.get("alt_slot") else ""
        rt = f" ({r.get('rating')}/5)" if r.get("rating") else ""
        nt = f"\n  - Notes: {r.get('notes')}" if r.get("notes") else ""
        char_lbl = it.get("character", "-")
        move_lbl = it.get("movement_type", "-")
        lines.append(f"- **{verdict}**{rt} — `{cid}` ({char_lbl} / {move_lbl}){iss}{tgs}{bms}{alt}{nt}")

    for cid, r in sorted(reviews.items()):
        if cid in seen:
            continue
        verdict = str(r.get("verdict", "UNJUDGED")).upper()
        if not include_unjudged and verdict == "UNJUDGED" and not r.get("notes") and not r.get("bookmarks"):
            continue
        bms_raw = [float(t) for t in r.get("bookmarks", []) if isinstance(t, (int, float)) and not isinstance(t, bool)]
        bms = f" | Bookmarks: {', '.join(f'{t:.2f}s' for t in bms_raw)}" if bms_raw else ""
        rt = f" ({r.get('rating')}/5)" if r.get("rating") else ""
        nt = f"\n  - Notes: {r.get('notes')}" if r.get("notes") else ""
        lines.append(f"- **{verdict}**{rt} — `{cid}`{bms}{nt}")

    return "\n".join(lines) + "\n"


def export_ledger_csv(desk_dir: Path | str) -> str:
    """Export the catalog + ledger reviews as CSV."""
    root = Path(desk_dir)
    if not root.is_dir():
        raise ReviewDeskError(
            f"review desk directory does not exist: {root}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_desk_dir_missing",
                "desk_dir": str(root),
            },
        )
    cat = load_catalog(root).get("items", [])
    revs = load_ledger(root).get("reviews", {})
    rows = [
        "clip_id,sprint,character,category,movement_type,verdict,rating,issues,tags,alt_slot,notes,bookmarks,updated_at"
    ]
    formula_prefixes = ("=", "+", "-", "@", "\t", "\r")

    def _esc(v: Any, *, numeric: bool = False) -> str:
        s = "" if v is None else str(v)
        if not numeric and s and s[0] in formula_prefixes:
            s = "'" + s
        s = s.replace('"', '""')
        return f'"{s}"'

    def _fmt_bookmarks(r: Mapping[str, Any]) -> str:
        vals = [float(t) for t in r.get("bookmarks", []) if isinstance(t, (int, float)) and not isinstance(t, bool)]
        return "; ".join(f"{t:.2f}s" for t in vals)

    seen: set[str] = set()
    for it in cat:
        cid = str(it.get("id", ""))
        seen.add(cid)
        r = revs.get(cid, {})
        rows.append(
            ",".join(
                [
                    _esc(cid),
                    _esc(it.get("sprint", "")),
                    _esc(it.get("character", "")),
                    _esc(it.get("category", "")),
                    _esc(it.get("movement_type", "")),
                    _esc(r.get("verdict", "UNJUDGED")),
                    _esc(r.get("rating", 0), numeric=True),
                    _esc("; ".join(r.get("issues", []))),
                    _esc("; ".join(r.get("tags", []))),
                    _esc(r.get("alt_slot", "")),
                    _esc(r.get("notes", "")),
                    _esc(_fmt_bookmarks(r)),
                    _esc(r.get("updated_at", "")),
                ]
            )
        )
    # Include orphan ledger rows not present in catalog.json for parity with export_ledger_markdown.
    for cid, r in sorted(revs.items()):
        if cid in seen:
            continue
        rows.append(
            ",".join(
                [
                    _esc(cid),
                    _esc(""),
                    _esc(""),
                    _esc(""),
                    _esc(""),
                    _esc(r.get("verdict", "UNJUDGED")),
                    _esc(r.get("rating", 0), numeric=True),
                    _esc("; ".join(r.get("issues", []))),
                    _esc("; ".join(r.get("tags", []))),
                    _esc(r.get("alt_slot", "")),
                    _esc(r.get("notes", "")),
                    _esc(_fmt_bookmarks(r)),
                    _esc(r.get("updated_at", "")),
                ]
            )
        )
    return "\n".join(rows) + "\n"


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="theme-color" content="#0c1017" />
<link rel="icon" type="image/svg+xml" href="__FAVICON_DATA_URI__" />
<title>__DESK_TITLE__</title>
<style>
  :root {
    color-scheme: dark;
    scrollbar-color: #2f3f59 #0c1017;
    scrollbar-width: thin;
    --bg: #0c1017; --panel: #131924; --panel2: #192130; --border: #263246;
    --text: #e6edf7; --muted: #8ea0b8; --accent: #58a6ff;
    --pass: #2ea043; --polish: #d29922; --fail: #f85149; --reassign: #a371f7;
  }
  * { box-sizing: border-box; scrollbar-color: #2f3f59 #0c1017; scrollbar-width: thin; }
  html, body { margin: 0; height: 100%; background: var(--bg); color: var(--text); font-family: "Segoe UI", system-ui, -apple-system, sans-serif; font-size: 14px; }
  body { display: grid; grid-template-rows: auto 1fr; overflow: hidden; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
  header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 16px;
    min-height: 54px; padding: 8px 18px; background: #0f1520; border-bottom: 1px solid var(--border);
  }
  .brand { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 12px; font-weight: 700; font-size: 15px; letter-spacing: 0.2px; }
  .pill-stat { font-size: 12px; padding: 3px 9px; border-radius: 999px; border: 1px solid var(--border); background: var(--panel2); color: var(--muted); }
  .pill-stat b { color: var(--text); }
  .hdr-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  button {
    cursor: pointer; font-family: inherit; font-size: 13px; border-radius: 7px;
    border: 1px solid var(--border); background: var(--panel2); color: var(--text);
    padding: 6px 11px; transition: background .12s, border-color .12s, transform .06s;
  }
  button:hover { background: #222e42; border-color: #3a4d6b; }
  button:active { transform: translateY(1px); }
  button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button.primary { background: #1f6feb; border-color: #388bfd; color: #fff; font-weight: 600; }
  button.primary:hover { background: #1a5fd0; border-color: #79c0ff; }
  main { display: grid; grid-template-columns: 310px 1fr 370px; min-height: 0; overflow: hidden; }
  aside.queue { display: flex; flex-direction: column; min-height: 0; min-width: 0; background: var(--panel); border-right: 1px solid var(--border); }
  .filters { padding: 10px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 8px; }
  .filters input, .filters select { width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 6px 9px; font-size: 13px; }
  .filter-row { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .status-pills { display: flex; flex-wrap: wrap; gap: 4px; }
  .status-pills button { font-size: 11px; padding: 3px 7px; border-radius: 999px; }
  .status-pills button.active { background: var(--accent); color: #08111d; border-color: var(--accent); font-weight: 700; }
  .status-pills button.active:hover { background: #79b8ff; border-color: #79b8ff; color: #08111d; }
  .queue-list { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .q-item { width: 100%; text-align: left; padding: 9px 10px; border-radius: 8px; border: 1px solid var(--border); background: var(--panel2); cursor: pointer; display: flex; flex-direction: column; gap: 4px; }
  .q-item:hover { border-color: #465d82; background: #1c2638; }
  .q-item.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent) inset; background: #1a263b; }
  .q-item.selected:hover { border-color: #79b8ff; box-shadow: 0 0 0 1px #79b8ff inset; background: #20304a; }
  .q-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; width: 100%; min-width: 0; }
  .q-title { display: block; min-width: 0; font-weight: 600; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .q-sub { font-size: 11.5px; color: var(--muted); display: flex; justify-content: space-between; gap: 6px; width: 100%; min-width: 0; }
  .q-sub > span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .q-sub > span:last-child { flex-shrink: 0; white-space: nowrap; }
  .empty-state { padding: 18px 12px; text-align: center; color: var(--muted); display: flex; flex-direction: column; align-items: center; gap: 10px; font-size: 13px; }
  .badge { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; letter-spacing: 0.3px; flex-shrink: 0; white-space: nowrap; }
  .b-UNJUDGED { background: #263246; color: #b7c5d8; }
  .b-PASS { background: rgba(46,160,67,0.22); color: #56d364; border: 1px solid rgba(46,160,67,0.5); }
  .b-POLISH { background: rgba(210,153,34,0.22); color: #e3b341; border: 1px solid rgba(210,153,34,0.5); }
  .b-FAIL { background: rgba(248,81,73,0.22); color: #ff7b72; border: 1px solid rgba(248,81,73,0.5); }
  .b-REASSIGN { background: rgba(163,113,247,0.22); color: #d2a8ff; border: 1px solid rgba(163,113,247,0.5); }
  section.stage { display: flex; flex-direction: column; min-height: 0; min-width: 0; overflow-y: auto; padding: 14px 18px; gap: 12px; }
  .clip-hdr { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; min-width: 0; }
  .clip-hdr > div { min-width: 0; }
  .clip-hdr h1 { margin: 0; font-size: 19px; overflow-wrap: anywhere; }
  .clip-meta { color: var(--muted); font-size: 12.5px; margin-top: 3px; overflow-wrap: anywhere; }
  .video-grid { display: grid; grid-template-columns: 1fr; gap: 10px; min-width: 0; }
  .video-grid.ab-active { grid-template-columns: 1fr 1fr; }
  .video-shell { background: #05070b; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; display: flex; align-items: center; justify-content: center; position: relative; min-height: 180px; min-width: 0; }
  .video-shell[hidden] { display: none; }
  .pane-tag { position: absolute; top: 8px; left: 8px; z-index: 2; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: rgba(12,16,23,0.86); border: 1px solid var(--border); color: #9ecbff; pointer-events: none; }
  .pane-tag[hidden] { display: none; }
  video { width: 100%; max-height: 58vh; display: block; background: #000; }
  .video-error { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; padding: 16px; text-align: center; background: rgba(12,16,23,0.88); color: #ffb3ae; font-weight: 600; font-size: 13.5px; }
  .video-error[hidden] { display: none; }
  .controls-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; background: var(--panel); border: 1px solid var(--border); border-radius: 9px; padding: 8px 12px; }
  .ctrl-grp { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .ab-select { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 5px 8px; font-size: 12.5px; max-width: 210px; }
  .spd.active { background: var(--accent); color: #08111d; border-color: var(--accent); font-weight: 700; }
  .spd.active:hover { background: #79b8ff; border-color: #79b8ff; color: #08111d; }
  .timecode { font-family: ui-monospace, "Cascadia Mono", "SFMono-Regular", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; font-size: 12.5px; color: #9ecbff; min-width: 118px; }
  .bookmarks-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-height: 0; }
  .bookmarks-bar:empty { display: none; }
  .bm-pill { display: inline-flex; align-items: center; border-radius: 999px; border: 1px solid #355078; background: rgba(88,166,255,0.14); overflow: hidden; }
  .bm-jump { border: none; background: transparent; color: #a5d6ff; font-size: 11.5px; font-family: ui-monospace, "Cascadia Mono", "SFMono-Regular", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; padding: 3px 8px; border-radius: 0; }
  .bm-jump:hover { background: rgba(88,166,255,0.24); color: #e6f2ff; border-color: transparent; }
  .bm-del { border: none; border-left: 1px solid #355078; background: transparent; color: #c9d8eb; font-size: 11.5px; padding: 3px 7px; border-radius: 0; }
  .bm-del:hover { background: rgba(248,81,73,0.28); color: #ffd4d1; border-color: transparent; }
  .metrics-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); gap: 8px; }
  .m-card { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; min-width: 0; }
  .m-k { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; }
  .m-v { font-size: 14.5px; font-weight: 700; margin-top: 2px; font-family: ui-monospace, "Cascadia Mono", "SFMono-Regular", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .shortcuts { font-size: 11.5px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 10px 12px; }
  kbd { background: var(--panel2); border: 1px solid var(--border); border-bottom-width: 2px; border-radius: 4px; padding: 1px 5px; font-family: ui-monospace, "Cascadia Mono", "SFMono-Regular", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; font-size: 11px; color: var(--text); }
  aside.judge { display: flex; flex-direction: column; min-height: 0; min-width: 0; overflow-y: auto; background: var(--panel); border-left: 1px solid var(--border); padding: 14px; gap: 13px; }
  .sec-lbl { font-size: 11.5px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .sec-lbl label { cursor: pointer; }
  .verdict-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
  .v-btn { padding: 10px 8px; font-weight: 700; font-size: 13px; border-radius: 8px; border: 1px solid var(--border); background: var(--panel2); color: var(--text); text-align: center; }
  .v-btn small { display: block; font-weight: 400; font-size: 11px; color: var(--muted); margin-top: 2px; }
  .v-btn:hover { background: #222e42; border-color: #3a4d6b; }
  .v-btn.sel-PASS { background: rgba(46,160,67,0.26); border-color: var(--pass); color: #6ee787; }
  .v-btn.sel-PASS:hover { background: rgba(46,160,67,0.34); border-color: #3fb950; filter: brightness(1.08); }
  .v-btn.sel-POLISH { background: rgba(210,153,34,0.26); border-color: var(--polish); color: #f0c659; }
  .v-btn.sel-POLISH:hover { background: rgba(210,153,34,0.34); border-color: #e3b341; filter: brightness(1.08); }
  .v-btn.sel-FAIL { background: rgba(248,81,73,0.26); border-color: var(--fail); color: #ff8c85; }
  .v-btn.sel-FAIL:hover { background: rgba(248,81,73,0.34); border-color: #ff7b72; filter: brightness(1.08); }
  .v-btn.sel-REASSIGN { background: rgba(163,113,247,0.26); border-color: var(--reassign); color: #d8b4fe; }
  .v-btn.sel-REASSIGN:hover { background: rgba(163,113,247,0.34); border-color: #bc8cff; filter: brightness(1.08); }
  .v-btn.sel-PASS small, .v-btn.sel-POLISH small, .v-btn.sel-FAIL small, .v-btn.sel-REASSIGN small { color: #dce5f2; }
  .v-btn.sel-PASS:hover small, .v-btn.sel-POLISH:hover small, .v-btn.sel-FAIL:hover small, .v-btn.sel-REASSIGN:hover small { color: #eef4fc; }
  .stars { display: flex; gap: 6px; }
  .star { font-size: 20px; background: transparent; border: none; padding: 2px 4px; color: #7c90ad; border-radius: 6px; }
  .star:hover { background: rgba(242,204,96,0.12); color: #f2cc60; border-color: transparent; }
  .star.on { color: #f2cc60; }
  .star.on:hover { background: rgba(242,204,96,0.18); color: #ffe082; border-color: transparent; }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; }
  .chip { font-size: 11.5px; padding: 4px 8px; border-radius: 999px; border: 1px solid var(--border); background: var(--bg); color: var(--muted); cursor: pointer; user-select: none; }
  .chip:hover { border-color: #4f678f; color: var(--text); background: #161f2e; }
  .chip.on-issue { background: rgba(248,81,73,0.2); border-color: #f85149; color: #ffb3ae; font-weight: 600; }
  .chip.on-issue:hover { background: rgba(248,81,73,0.3); border-color: #ff7b72; color: #ffd4d1; }
  .chip.on-tag { background: rgba(88,166,255,0.2); border-color: #58a6ff; color: #a5d6ff; font-weight: 600; }
  .chip.on-tag:hover { background: rgba(88,166,255,0.3); border-color: #79c0ff; color: #cde6ff; }
  input.field, textarea.field { width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 7px; padding: 8px 10px; font-family: inherit; font-size: 13px; }
  ::placeholder { color: #8ea0b8; opacity: 1; }
  textarea.field { min-height: 110px; resize: vertical; line-height: 1.45; }
  .save-status { font-size: 12px; color: #56d364; min-height: 18px; }
  .save-status.error { color: #ff7b72; font-weight: 600; }
  .nav-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: auto; padding-top: 6px; border-top: 1px solid var(--border); }
  .toast { position: fixed; bottom: 18px; right: 18px; background: #1f6feb; border: 1px solid #388bfd; color: #fff; padding: 9px 14px; border-radius: 8px; font-weight: 600; box-shadow: 0 8px 24px rgba(0,0,0,0.45); opacity: 0; pointer-events: none; transition: opacity .18s; z-index: 20; }
  .toast.error { background: #b62324; border: 1px solid #f85149; color: #fff; }
  .toast.ok { background: #1a7f37; border: 1px solid #3fb950; color: #fff; }
  .toast.show { opacity: 1; }
  @media (prefers-reduced-motion: reduce) {
    button, .toast { transition: none; }
    button:active { transform: none; }
  }
  @media (max-width: 1100px) {
    html, body { height: auto; min-height: 100%; }
    body { overflow-y: auto; grid-template-rows: auto auto; }
    main { grid-template-columns: 280px 1fr; overflow: visible; }
    aside.queue { max-height: 75vh; }
    section.stage { overflow: visible; }
    aside.judge { grid-column: 1 / -1; border-left: none; border-top: 1px solid var(--border); overflow: visible; }
  }
  @media (max-width: 760px) {
    header { padding: 10px 12px; }
    main { grid-template-columns: 1fr; }
    aside.queue { max-height: 36vh; border-right: none; border-bottom: 1px solid var(--border); }
    section.stage { padding: 12px; }
    .video-grid.ab-active { grid-template-columns: 1fr; }
    .controls-bar { gap: 8px; }
  }
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg width="20" height="20" viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="#0f1520" stroke="#263246" stroke-width="2" />
      <circle cx="16" cy="8.5" r="3" fill="#58a6ff" />
      <path d="M16 12v7.5M10 14.5l6-1.5 6 1.5M16 19.5l-4.5 6.5M16 19.5l4.5 6.5" stroke="#e6edf7" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
      <circle cx="16" cy="19.5" r="2" fill="#58a6ff" />
    </svg>
    <span>__DESK_TITLE__</span>
    <span class="pill-stat" id="statSummary" role="status" aria-live="polite">Loading...</span>
  </div>
  <div class="hdr-actions">
    <button type="button" id="btnCopyHandoff" class="primary">Copy Markdown Handoff</button>
    <button type="button" id="btnExportJson">Export JSON</button>
    <button type="button" id="btnExportCsv">Export CSV</button>
  </div>
</header>
<main>
  <aside class="queue">
    <div class="filters">
      <label class="sr-only" for="qSearch">Search clips</label>
      <input id="qSearch" type="search" aria-label="Search clips" placeholder="Search clip, movement, note..." />
      <div class="filter-row">
        <label class="sr-only" for="fChar">Filter by character</label>
        <select id="fChar" aria-label="Filter by character"><option value="">All Characters</option></select>
        <label class="sr-only" for="fCat">Filter by type</label>
        <select id="fCat" aria-label="Filter by type"><option value="">All Types</option></select>
      </div>
      <div class="status-pills" id="statusPills" role="group" aria-label="Filter by verdict status">
        <button type="button" data-st="ALL" class="active" aria-pressed="true">All</button>
        <button type="button" data-st="UNJUDGED" aria-pressed="false">Unjudged</button>
        <button type="button" data-st="PASS" aria-pressed="false">Pass</button>
        <button type="button" data-st="POLISH" aria-pressed="false">Polish</button>
        <button type="button" data-st="FAIL" aria-pressed="false">Fail</button>
        <button type="button" data-st="REASSIGN" aria-pressed="false">Reassign</button>
      </div>
    </div>
    <div class="queue-list" id="queueList" role="region" aria-label="Clip queue"></div>
  </aside>
  <section class="stage">
    <div class="clip-hdr">
      <div>
        <h1 id="clipTitle">-</h1>
        <div class="clip-meta" id="clipMeta">-</div>
      </div>
      <span class="badge b-UNJUDGED" id="clipBadge">UNJUDGED</span>
    </div>
    <div class="video-grid" id="videoGrid">
      <div class="video-shell">
        <span class="pane-tag" id="paneLabelA" hidden>A</span>
        <video id="vid" controls loop playsinline preload="auto"></video>
        <div id="videoError" class="video-error" role="alert" hidden></div>
      </div>
      <div class="video-shell" id="abPane" hidden>
        <span class="pane-tag" id="paneLabelB">B</span>
        <video id="vidB" controls loop playsinline preload="auto"></video>
        <div id="videoErrorB" class="video-error" role="alert" hidden></div>
      </div>
    </div>
    <div class="controls-bar">
      <div class="ctrl-grp">
        <button type="button" id="btnPlay">Play / Pause</button>
        <button type="button" id="btnPrevF">-1f</button>
        <button type="button" id="btnNextF">+1f</button>
        <button type="button" id="btnBookmark" title="Bookmark current frame (B)">+ Bookmark</button>
        <span class="timecode" id="timecode">0.00s / 0.00s</span>
      </div>
      <div class="ctrl-grp">
        <label for="abSelect" style="font-size:12px;color:var(--muted)">Compare B:</label>
        <select id="abSelect" class="ab-select" aria-label="Compare clip B">
          <option value="">Off (Single)</option>
        </select>
        <button type="button" id="btnAbLock" class="spd active" aria-pressed="true" title="Lock A/B playback and scrub sync">Sync</button>
      </div>
      <div class="ctrl-grp" role="group" aria-label="Playback speed">
        <span style="font-size:12px;color:var(--muted)">Speed:</span>
        <button type="button" class="spd" data-rate="0.25" aria-pressed="false">0.25x</button>
        <button type="button" class="spd" data-rate="0.5" aria-pressed="false">0.5x</button>
        <button type="button" class="spd" data-rate="0.75" aria-pressed="false">0.75x</button>
        <button type="button" class="spd active" data-rate="1" aria-pressed="true">1.0x</button>
      </div>
    </div>
    <div class="bookmarks-bar" id="bookmarksBar" role="region" aria-label="Frame bookmarks"></div>
    <div class="metrics-grid" id="metricsGrid"></div>
    <div class="shortcuts" aria-label="Keyboard shortcuts">
      <span><kbd>Space</kbd> Play/Pause</span>
      <span><kbd>,</kbd> / <kbd>.</kbd> Frame Step</span>
      <span><kbd>B</kbd> Bookmark</span>
      <span><kbd>1</kbd> Pass</span>
      <span><kbd>2</kbd> Polish</span>
      <span><kbd>3</kbd> Fail</span>
      <span><kbd>4</kbd> Reassign</span>
      <span><kbd>[</kbd> / <kbd>]</kbd> Prev/Next Clip</span>
      <span><kbd>N</kbd> Next Unjudged</span>
    </div>
  </section>
  <aside class="judge">
    <div>
      <div class="sec-lbl"><span>Verdict</span><span id="saveStatus" class="save-status" role="status" aria-live="polite"></span></div>
      <div class="verdict-grid" role="group" aria-label="Clip verdict">
        <button type="button" class="v-btn" data-v="PASS" aria-pressed="false">PASS (Canon)<small>Ship as approved bank</small></button>
        <button type="button" class="v-btn" data-v="POLISH" aria-pressed="false">POLISH<small>Keep base, tweak detail</small></button>
        <button type="button" class="v-btn" data-v="FAIL" aria-pressed="false">FAIL (Re-Roll)<small>Reject and recapture</small></button>
        <button type="button" class="v-btn" data-v="REASSIGN" aria-pressed="false">REASSIGN<small>Bank as alt canon slot</small></button>
      </div>
    </div>
    <div>
      <div class="sec-lbl"><span>Quality Rating</span><span id="ratingText" style="color:var(--muted)">Unrated</span></div>
      <div class="stars" id="stars" role="group" aria-label="Quality rating"></div>
    </div>
    <div>
      <div class="sec-lbl"><span>Quick Issue Chips</span></div>
      <div class="chips" id="issueChips" role="group" aria-label="Quick issue chips"></div>
    </div>
    <div>
      <div class="sec-lbl"><span>Use / Role Tags</span></div>
      <div class="chips" id="tagChips" role="group" aria-label="Use and role tags"></div>
    </div>
    <div>
      <div class="sec-lbl"><label for="altSlot">Alt / Reassign Canon Slot (optional)</label></div>
      <input id="altSlot" class="field" placeholder="e.g. injured_guard_walk, boss_charge_alt..." />
    </div>
    <div>
      <div class="sec-lbl"><label for="notes">Review Notes</label></div>
      <textarea id="notes" class="field" placeholder="What looks great, what feels off, exact polish notes..."></textarea>
    </div>
    <div class="nav-row">
      <button type="button" id="btnPrev">Previous</button>
      <button type="button" id="btnNextUnjudged" class="primary">Next Unjudged</button>
    </div>
  </aside>
</main>
<div class="toast" id="toast" role="status" aria-live="polite">Copied!</div>
<script>
const ISSUE_OPTIONS = [
  "Foot Slip", "Ankle / Boot", "Hands / Fingers", "Wrists",
  "Arm Clipping", "Stiff Spine / Neck", "Head / Gaze", "Cadence / Speed",
  "Unnatural Flow", "Flight / Gravity", "Coat / Armor Clip", "Loop Seam"
];
const TAG_OPTIONS = [
  "Hero Ready", "NPC Ready", "Boss Ready", "Injured Alt", "Stealth / Heavy Alt", "Needs Curl Fists"
];
const ALLOWED_VERDICTS = new Set(["UNJUDGED", "PASS", "POLISH", "FAIL", "REASSIGN"]);
const ALLOWED_STATUS_FILTERS = new Set(["ALL", "UNJUDGED", "PASS", "POLISH", "FAIL", "REASSIGN"]);
const STORAGE_KEY = `armature_review_desk::${document.title || ""}::${window.location.pathname || "/"}`;

let CATALOG = [];
let REVIEWS = {};
let ACTIVE_ID = null;
let AB_ID = "";
let AB_SYNC = true;
let SYNCING_AB = false;
let STATUS_FILTER = "ALL";
let CURRENT_RATE = 1.0;
let TOAST_TIMER = null;
const PENDING_TIMERS = new Map();
const PENDING_PAYLOADS = new Map();
const SAVE_SEQ = new Map();

const $ = (id) => document.getElementById(id);
const vid = $("vid");
const vidB = $("vidB");

function toast(msg, kind = "info") {
  const el = $("toast");
  const safeKind = (kind === "error" || kind === "ok") ? kind : "info";
  el.textContent = msg;
  el.classList.remove("error", "ok");
  if (safeKind === "error") {
    el.classList.add("error");
    el.setAttribute("role", "alert");
    el.setAttribute("aria-live", "assertive");
  } else {
    if (safeKind === "ok") el.classList.add("ok");
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
  }
  el.classList.add("show");
  clearTimeout(TOAST_TIMER);
  TOAST_TIMER = setTimeout(() => { el.classList.remove("show"); TOAST_TIMER = null; }, 1800);
}
function setSaveStatus(text, isError = false) {
  const el = $("saveStatus");
  el.textContent = text;
  el.classList.toggle("error", Boolean(isError));
}
function loadViewState() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return (parsed && typeof parsed === "object") ? parsed : {};
  } catch (_) {
    return {};
  }
}
function saveViewState() {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
      activeId: ACTIVE_ID,
      abId: AB_ID,
      abSync: AB_SYNC,
      statusFilter: STATUS_FILTER,
      search: $("qSearch").value,
      fChar: $("fChar").value,
      fCat: $("fCat").value,
      playbackRate: CURRENT_RATE,
    }));
  } catch (_) {}
}
function getReview(id) {
  const base = REVIEWS[id] || { clip_id: id, verdict: "UNJUDGED", rating: 0, issues: [], tags: [], bookmarks: [], alt_slot: "", notes: "" };
  return { ...base, bookmarks: Array.isArray(base.bookmarks) ? base.bookmarks : [] };
}
function safeVerdictClass(v) { return ALLOWED_VERDICTS.has(v) ? v : "UNJUDGED"; }
function encodeMediaPath(rel) {
  return String(rel || "").replace(/\\/g, "/").replace(/^\/+/, "").split("/").filter(Boolean).map(encodeURIComponent).join("/");
}
function getClipFrameStep() {
  const it = CATALOG.find(x => x.id === ACTIVE_ID);
  const rawFps = (it && (it.fps ?? (it.metrics && it.metrics.fps)));
  const fps = Number(rawFps);
  return (Number.isFinite(fps) && fps > 0) ? (1 / fps) : (1 / 30);
}
function applyPlaybackRate(rate, persist = true) {
  const r = Number(rate);
  if (!Number.isFinite(r) || r <= 0) return;
  CURRENT_RATE = r;
  vid.playbackRate = r;
  if (AB_ID) vidB.playbackRate = r;
  document.querySelectorAll(".spd[data-rate]").forEach(x => {
    const isAct = Math.abs(Number(x.dataset.rate) - r) < 1e-6;
    x.classList.toggle("active", isAct);
    x.setAttribute("aria-pressed", isAct ? "true" : "false");
  });
  if (persist) saveViewState();
}
function setAbSync(enabled, persist = true) {
  AB_SYNC = Boolean(enabled);
  const btn = $("btnAbLock");
  btn.classList.toggle("active", AB_SYNC);
  btn.setAttribute("aria-pressed", AB_SYNC ? "true" : "false");
  if (persist) saveViewState();
}
function setVideoErrorB(msg) {
  const el = $("videoErrorB");
  if (msg) {
    el.textContent = msg;
    el.hidden = false;
  } else {
    el.textContent = "";
    el.hidden = true;
  }
}
function syncVideoTime(src, dst) {
  if (!AB_ID || !AB_SYNC || SYNCING_AB) return;
  SYNCING_AB = true;
  try {
    const dur = Number.isFinite(dst.duration) ? dst.duration : null;
    const t = Math.max(0, dur !== null ? Math.min(dur, src.currentTime) : src.currentTime);
    if (Math.abs(dst.currentTime - t) > 0.015) dst.currentTime = t;
  } finally {
    SYNCING_AB = false;
  }
}
function setCompareClip(id, persist = true) {
  const cleanId = String(id || "").trim();
  const it = cleanId ? CATALOG.find(x => x.id === cleanId) : null;
  AB_ID = it ? it.id : "";
  $("abSelect").value = AB_ID;
  const grid = $("videoGrid");
  const paneB = $("abPane");
  const lblA = $("paneLabelA");
  const lblB = $("paneLabelB");
  setVideoErrorB("");
  if (!it) {
    vidB.pause();
    vidB.removeAttribute("src");
    vidB.load();
    paneB.hidden = true;
    lblA.hidden = true;
    grid.classList.remove("ab-active");
    if (persist) saveViewState();
    return;
  }
  grid.classList.add("ab-active");
  paneB.hidden = false;
  lblA.hidden = false;
  lblB.textContent = `B: ${it.title || it.id}`;
  const mediaRel = encodeMediaPath(it.mp4_rel);
  if (mediaRel) {
    vidB.src = `/media/${mediaRel}`;
    vidB.playbackRate = CURRENT_RATE;
    vidB.onloadedmetadata = () => {
      if (AB_SYNC) syncVideoTime(vid, vidB);
      if (AB_SYNC && !vid.paused) vidB.play().catch(() => {});
    };
  } else {
    vidB.removeAttribute("src");
    vidB.load();
    setVideoErrorB("No video file configured for comparison clip.");
  }
  if (persist) saveViewState();
}
function applyStatusFilter(st, persist = true) {
  STATUS_FILTER = ALLOWED_STATUS_FILTERS.has(st) ? st : "ALL";
  document.querySelectorAll("#statusPills button").forEach(x => {
    const isAct = x.dataset.st === STATUS_FILTER;
    x.classList.toggle("active", isAct);
    x.setAttribute("aria-pressed", isAct ? "true" : "false");
  });
  if (persist) saveViewState();
}
function resetFilters() {
  $("qSearch").value = "";
  $("fChar").value = "";
  $("fCat").value = "";
  applyStatusFilter("ALL");
  renderQueue();
}
function setVideoError(msg) {
  const el = $("videoError");
  if (msg) {
    el.textContent = msg;
    el.hidden = false;
  } else {
    el.textContent = "";
    el.hidden = true;
  }
}
async function init() {
  try {
    const res = await fetch("/api/state");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = data.error || `HTTP ${res.status}`;
      $("statSummary").textContent = `Load error: ${msg}`;
      toast(`Failed to load state: ${msg}`, "error");
      return;
    }
    CATALOG = (data.catalog && data.catalog.items) || [];
    REVIEWS = (data.ledger && data.ledger.reviews) || {};
    populateDropdowns();
    buildStaticChips();
    const saved = loadViewState();
    if (typeof saved.search === "string") $("qSearch").value = saved.search;
    if (typeof saved.fChar === "string" && [...$("fChar").options].some(o => o.value === saved.fChar)) $("fChar").value = saved.fChar;
    if (typeof saved.fCat === "string" && [...$("fCat").options].some(o => o.value === saved.fCat)) $("fCat").value = saved.fCat;
    if (typeof saved.statusFilter === "string") applyStatusFilter(saved.statusFilter, false);
    if (typeof saved.playbackRate === "number" && [0.25, 0.5, 0.75, 1].some(v => Math.abs(v - saved.playbackRate) < 1e-6)) {
      applyPlaybackRate(saved.playbackRate, false);
    }
    if (typeof saved.abSync === "boolean") setAbSync(saved.abSync, false);
    renderQueue();
    const restored = (typeof saved.activeId === "string") ? CATALOG.find(it => it.id === saved.activeId) : null;
    const firstUnjudged = CATALOG.find(it => getReview(it.id).verdict === "UNJUDGED") || CATALOG[0];
    const initial = restored || firstUnjudged;
    if (initial) selectClip(initial.id);
    if (typeof saved.abId === "string" && saved.abId) setCompareClip(saved.abId, false);
  } catch (err) {
    const msg = (err && err.message) ? err.message : String(err);
    $("statSummary").textContent = `Load error: ${msg}`;
    toast(`Failed to load state: ${msg}`, "error");
  }
}
function populateDropdowns() {
  const fChar = $("fChar");
  const fCat = $("fCat");
  const abSel = $("abSelect");
  while (fChar.options.length > 1) fChar.remove(1);
  while (fCat.options.length > 1) fCat.remove(1);
  while (abSel.options.length > 1) abSel.remove(1);
  [...new Set(CATALOG.map(c => c.character).filter(v => v != null && String(v).trim() !== ""))].forEach(c => {
    const o = document.createElement("option");
    o.value = String(c);
    o.textContent = String(c);
    fChar.appendChild(o);
  });
  [...new Set(CATALOG.map(c => c.category).filter(v => v != null && String(v).trim() !== ""))].forEach(c => {
    const o = document.createElement("option");
    o.value = String(c);
    o.textContent = String(c);
    fCat.appendChild(o);
  });
  CATALOG.forEach(c => {
    const o = document.createElement("option");
    o.value = String(c.id);
    const lbl = [c.id, c.title].map(v => String(v ?? "").trim()).filter(Boolean).join(" - ");
    o.textContent = lbl || String(c.id);
    abSel.appendChild(o);
  });
}
function buildStaticChips() {
  $("stars").innerHTML = "";
  for (let i = 1; i <= 5; i++) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "star";
    b.textContent = "\u2605";
    b.dataset.star = i;
    b.setAttribute("aria-label", `Rate ${i} of 5 stars`);
    b.setAttribute("aria-pressed", "false");
    b.onclick = () => setField("rating", getReview(ACTIVE_ID).rating === i ? 0 : i);
    $("stars").appendChild(b);
  }
  $("issueChips").innerHTML = "";
  ISSUE_OPTIONS.forEach(lbl => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = lbl;
    b.dataset.issue = lbl;
    b.setAttribute("aria-pressed", "false");
    b.onclick = () => toggleList("issues", lbl);
    $("issueChips").appendChild(b);
  });
  $("tagChips").innerHTML = "";
  TAG_OPTIONS.forEach(lbl => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = lbl;
    b.dataset.tag = lbl;
    b.setAttribute("aria-pressed", "false");
    b.onclick = () => toggleList("tags", lbl);
    $("tagChips").appendChild(b);
  });
}
function filteredCatalog() {
  const q = $("qSearch").value.trim().toLowerCase(), fc = $("fChar").value, ft = $("fCat").value;
  return CATALOG.filter(it => {
    const rev = getReview(it.id);
    if (STATUS_FILTER !== "ALL" && rev.verdict !== STATUS_FILTER) return false;
    if (fc && it.character !== fc) return false;
    if (ft && it.category !== ft) return false;
    if (q) {
      const hay = `${it.id ?? ""} ${it.title ?? ""} ${it.character ?? ""} ${it.category ?? ""} ${it.movement_type ?? ""} ${rev.notes ?? ""} ${rev.alt_slot ?? ""} ${(rev.issues||[]).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}
function updateStats() {
  const counts = { PASS: 0, POLISH: 0, FAIL: 0, REASSIGN: 0, UNJUDGED: 0 };
  CATALOG.forEach(it => { const v = getReview(it.id).verdict; counts[v] = (counts[v] || 0) + 1; });
  const judged = CATALOG.length - counts.UNJUDGED;
  $("statSummary").innerHTML = `<b>${judged}/${CATALOG.length}</b> judged · <span style="color:#56d364">${counts.PASS} Pass</span> · <span style="color:#e3b341">${counts.POLISH} Polish</span> · <span style="color:#ff7b72">${counts.FAIL} Fail</span> · <span style="color:#d2a8ff">${counts.REASSIGN} Alt</span>`;
}
function renderQueue() {
  updateStats();
  const box = $("queueList");
  box.textContent = "";
  const items = filteredCatalog();
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const msg = document.createElement("div");
    msg.textContent = CATALOG.length ? "No clips match the active filters." : "No clips in catalog.";
    empty.appendChild(msg);
    if (CATALOG.length) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "primary";
      btn.textContent = "Reset filters";
      btn.onclick = resetFilters;
      empty.appendChild(btn);
    }
    box.appendChild(empty);
    return;
  }
  items.forEach(it => {
    const rev = getReview(it.id);
    const el = document.createElement("button");
    el.type = "button";
    el.className = "q-item" + (it.id === ACTIVE_ID ? " selected" : "");
    if (it.id === ACTIVE_ID) el.setAttribute("aria-current", "true");
    el.onclick = () => selectClip(it.id);
    const top = document.createElement("span"); top.className = "q-top";
    const titleEl = document.createElement("span"); titleEl.className = "q-title"; titleEl.textContent = String(it.title ?? "");
    const badge = document.createElement("span"); badge.className = `badge b-${safeVerdictClass(rev.verdict)}`; badge.textContent = String(rev.verdict ?? "UNJUDGED");
    top.appendChild(titleEl); top.appendChild(badge);
    const sub = document.createElement("span"); sub.className = "q-sub";
    const subLeft = document.createElement("span");
    subLeft.textContent = [it.character, it.category].map(v => String(v ?? "").trim()).filter(Boolean).join(" \u00b7 ");
    const subRight = document.createElement("span");
    const rCount = Math.max(0, Math.min(5, Number(rev.rating) || 0));
    subRight.textContent = rCount ? "\u2605".repeat(rCount) : String(it.round || "");
    sub.appendChild(subLeft); sub.appendChild(subRight);
    el.appendChild(top); el.appendChild(sub);
    box.appendChild(el);
  });
}
function flushPendingSave(clipId, opts = {}) {
  if (!clipId) return;
  const t = PENDING_TIMERS.get(clipId);
  if (t !== undefined) {
    clearTimeout(t);
    PENDING_TIMERS.delete(clipId);
  }
  if (PENDING_PAYLOADS.has(clipId)) {
    const snap = PENDING_PAYLOADS.get(clipId);
    PENDING_PAYLOADS.delete(clipId);
    persistReview(clipId, snap, opts);
  }
}
function flushAllPendingSaves(opts = {}) {
  for (const clipId of [...PENDING_PAYLOADS.keys()]) {
    flushPendingSave(clipId, opts);
  }
}
function selectClip(id) {
  if (ACTIVE_ID && ACTIVE_ID !== id) flushPendingSave(ACTIVE_ID);
  ACTIVE_ID = id;
  saveViewState();
  const it = CATALOG.find(x => x.id === id);
  if (!it) return;
  const rev = getReview(id);
  const titleParts = [it.title, it.character].map(v => String(v ?? "").trim()).filter(Boolean);
  const baseTitle = titleParts.join(" - ") || String(it.id ?? "-");
  const heightStr = String(it.height ?? "").trim();
  $("clipTitle").textContent = heightStr ? `${baseTitle} (${heightStr})` : baseTitle;
  const metaParts = [it.sprint, it.category, it.movement_type, it.pipeline]
    .map(v => String(v ?? "").trim())
    .filter(Boolean);
  $("clipMeta").textContent = metaParts.join(" \u00b7 ") || "-";
  $("paneLabelA").textContent = `A: ${it.title || it.id}`;
  const b = $("clipBadge"); b.className = `badge b-${safeVerdictClass(rev.verdict)}`; b.textContent = String(rev.verdict ?? "UNJUDGED");
  setVideoError("");
  const mediaRel = encodeMediaPath(it.mp4_rel);
  if (mediaRel) {
    vid.src = `/media/${mediaRel}`;
    vid.playbackRate = CURRENT_RATE;
    vid.play().catch(() => {});
  } else {
    vid.removeAttribute("src");
    vid.load();
    setVideoError("No video file configured for this clip.");
  }
  const m = it.metrics || {};
  const pmBytes = (m.pmbank_bytes != null && String(m.pmbank_bytes).trim() !== "") ? `${m.pmbank_bytes} B` : "-";
  const cards = [
    [".pmbank", pmBytes],
    ["CRC32", m.crc32 || "-"],
    ["Cadence", `${m.cadence_spm ?? "-"} spm`],
    ["Speed", `${m.speed_mps ?? "-"} m/s`],
    ["Stride", `${m.stride_m ?? "-"} m`],
    ["Flight Peak", `${m.flight_peak_mm ?? 0} mm`],
    ["Rot RMSE", `${m.rot_rmse_deg ?? "-"} deg`],
    ["Froude Scale", `${m.froude_scale ?? 1.0}x`],
  ];
  const cs = (it.clip_scan && typeof it.clip_scan === "object")
    ? it.clip_scan
    : (m.clip_scan && typeof m.clip_scan === "object" ? m.clip_scan : m);
  if (cs.worst_frame_tri_pairs != null) cards.push(["Clip Pairs", `${cs.worst_frame_tri_pairs}`]);
  if (cs.worst_pair_label != null && String(cs.worst_pair_label).trim() !== "") {
    cards.push(["Worst Pair", String(cs.worst_pair_label)]);
  }
  if (cs.floor_min_nonfoot_clearance_mm != null) {
    cards.push(["Floor Clr", `${cs.floor_min_nonfoot_clearance_mm} mm`]);
  }
  const grid = $("metricsGrid"); grid.textContent = "";
  cards.forEach(([k, v]) => {
    const card = document.createElement("div"); card.className = "m-card";
    const kEl = document.createElement("div"); kEl.className = "m-k"; kEl.textContent = String(k);
    const vEl = document.createElement("div"); vEl.className = "m-v"; vEl.textContent = String(v);
    card.appendChild(kEl); card.appendChild(vEl); grid.appendChild(card);
  });
  syncJudgePanel();
  renderBookmarks();
  renderQueue();
}
function renderBookmarks() {
  const bar = $("bookmarksBar");
  bar.textContent = "";
  if (!ACTIVE_ID) return;
  const bms = (getReview(ACTIVE_ID).bookmarks || [])
    .map(Number)
    .filter(t => Number.isFinite(t) && t >= 0)
    .sort((a, b) => a - b);
  bms.forEach(t => {
    const pill = document.createElement("span");
    pill.className = "bm-pill";
    const jump = document.createElement("button");
    jump.type = "button";
    jump.className = "bm-jump";
    jump.textContent = `${t.toFixed(2)}s`;
    jump.title = `Jump to ${t.toFixed(2)}s`;
    jump.onclick = () => {
      vid.currentTime = t;
      if (AB_ID && AB_SYNC) syncVideoTime(vid, vidB);
    };
    const del = document.createElement("button");
    del.type = "button";
    del.className = "bm-del";
    del.textContent = "\u00d7";
    del.setAttribute("aria-label", `Remove bookmark at ${t.toFixed(2)}s`);
    del.onclick = () => removeBookmark(t);
    pill.appendChild(jump);
    pill.appendChild(del);
    bar.appendChild(pill);
  });
}
function addBookmark() {
  if (!ACTIVE_ID) return;
  const raw = Number(vid.currentTime);
  if (!Number.isFinite(raw) || raw < 0) return;
  const t = Number(raw.toFixed(3));
  const cur = (getReview(ACTIVE_ID).bookmarks || []).map(Number).filter(x => Number.isFinite(x) && x >= 0);
  if (cur.some(x => Math.abs(x - t) < 0.001)) {
    toast(`Bookmark already at ${t.toFixed(2)}s`, "info");
    return;
  }
  const next = [...cur, t].sort((a, b) => a - b);
  setField("bookmarks", next);
  renderBookmarks();
  toast(`Bookmarked ${t.toFixed(2)}s`, "ok");
}
function removeBookmark(t) {
  if (!ACTIVE_ID) return;
  const cur = (getReview(ACTIVE_ID).bookmarks || []).map(Number).filter(x => Number.isFinite(x) && x >= 0);
  const next = cur.filter(x => Math.abs(x - t) >= 0.001);
  setField("bookmarks", next);
  renderBookmarks();
}
function syncJudgePanel() {
  const rev = getReview(ACTIVE_ID);
  document.querySelectorAll(".v-btn").forEach(btn => {
    const isSel = btn.dataset.v === rev.verdict;
    btn.className = "v-btn" + (isSel ? ` sel-${rev.verdict}` : "");
    btn.setAttribute("aria-pressed", isSel ? "true" : "false");
  });
  document.querySelectorAll(".star").forEach(s => {
    const n = Number(s.dataset.star);
    const isOn = n <= (rev.rating || 0);
    s.classList.toggle("on", isOn);
    s.setAttribute("aria-pressed", n === (rev.rating || 0) ? "true" : "false");
  });
  $("ratingText").textContent = rev.rating ? `${rev.rating} / 5` : "Unrated";
  document.querySelectorAll("#issueChips .chip").forEach(c => {
    const on = (rev.issues || []).includes(c.dataset.issue);
    c.classList.toggle("on-issue", on);
    c.setAttribute("aria-pressed", on ? "true" : "false");
  });
  document.querySelectorAll("#tagChips .chip").forEach(c => {
    const on = (rev.tags || []).includes(c.dataset.tag);
    c.classList.toggle("on-tag", on);
    c.setAttribute("aria-pressed", on ? "true" : "false");
  });
  $("altSlot").value = rev.alt_slot || "";
  $("notes").value = rev.notes || "";
  renderBookmarks();
  if (ACTIVE_ID && PENDING_PAYLOADS.has(ACTIVE_ID)) {
    setSaveStatus("Saving...", false);
  } else {
    setSaveStatus(rev.updated_at ? `Saved ${rev.updated_at.slice(11,19)} UTC` : "", false);
  }
}
function setField(k, v, immediate = true) {
  const clipId = ACTIVE_ID;
  if (!clipId) return;
  const rev = { ...getReview(clipId), [k]: v };
  REVIEWS[clipId] = rev;
  syncJudgePanel();
  renderQueue();
  const b = $("clipBadge"); b.className = `badge b-${safeVerdictClass(rev.verdict)}`; b.textContent = String(rev.verdict ?? "UNJUDGED");
  const prevTimer = PENDING_TIMERS.get(clipId);
  if (prevTimer !== undefined) {
    clearTimeout(prevTimer);
    PENDING_TIMERS.delete(clipId);
  }
  if (immediate) {
    PENDING_PAYLOADS.delete(clipId);
    persistReview(clipId, rev);
  } else {
    PENDING_PAYLOADS.set(clipId, rev);
    setSaveStatus("Saving...", false);
    const tid = setTimeout(() => {
      PENDING_TIMERS.delete(clipId);
      const snap = PENDING_PAYLOADS.get(clipId);
      PENDING_PAYLOADS.delete(clipId);
      if (snap) persistReview(clipId, snap);
    }, 350);
    PENDING_TIMERS.set(clipId, tid);
  }
}
function toggleList(k, item) {
  const rev = getReview(ACTIVE_ID);
  const arr = new Set(rev[k] || []);
  if (arr.has(item)) arr.delete(item);
  else arr.add(item);
  setField(k, [...arr]);
}
async function persistReview(id, rev, opts = {}) {
  const seq = (SAVE_SEQ.get(id) || 0) + 1;
  SAVE_SEQ.set(id, seq);
  try {
    const fetchOpts = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(rev),
    };
    if (opts.keepalive) fetchOpts.keepalive = true;
    const res = await fetch(`/api/review/${encodeURIComponent(id)}`, fetchOpts);
    const body = await res.json().catch(() => ({}));
    if (SAVE_SEQ.get(id) !== seq) return;
    if (!res.ok) {
      const msg = body.error || `HTTP ${res.status}`;
      if (id === ACTIVE_ID) setSaveStatus(`Save failed: ${msg}`, true);
      toast(`Save failed: ${msg}`, "error");
      return;
    }
    REVIEWS[id] = body;
    if (id === ACTIVE_ID) {
      const ts = typeof body.updated_at === "string" && body.updated_at.length >= 19 ? body.updated_at.slice(11, 19) : "";
      setSaveStatus(ts ? `Saved ${ts} UTC` : "Saved", false);
    }
  } catch (err) {
    if (SAVE_SEQ.get(id) !== seq) return;
    const msg = (err && err.message) ? err.message : String(err);
    if (id === ACTIVE_ID) setSaveStatus(`Save failed: ${msg}`, true);
    toast(`Save failed: ${msg}`, "error");
  }
}
async function downloadExport(endpoint, filename) {
  try {
    const res = await fetch(endpoint);
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      toast(`Export failed: ${errBody.error || `HTTP ${res.status}`}`, "error");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (err) {
    const msg = (err && err.message) ? err.message : String(err);
    toast(`Export failed: ${msg}`, "error");
  }
}
function stepClip(delta) {
  const list = filteredCatalog();
  if (!list.length) return;
  const idx = list.findIndex(x => x.id === ACTIVE_ID);
  const next = list[(idx + delta + list.length) % list.length];
  if (next) selectClip(next.id);
}
function nextUnjudged() {
  const idx = CATALOG.findIndex(x => x.id === ACTIVE_ID);
  for (let off = 1; off <= CATALOG.length; off++) {
    const it = CATALOG[(idx + off) % CATALOG.length];
    if (getReview(it.id).verdict === "UNJUDGED") { selectClip(it.id); return; }
  }
  toast("All clips judged!", "ok");
}
function togglePlay() {
  if (vid.paused) {
    vid.play().catch(() => {});
    if (AB_ID && AB_SYNC) vidB.play().catch(() => {});
  } else {
    vid.pause();
    if (AB_ID && AB_SYNC) vidB.pause();
  }
}
function stepFrame(dir) {
  const step = getClipFrameStep();
  vid.pause();
  if (AB_ID && AB_SYNC) vidB.pause();
  const dur = Number.isFinite(vid.duration) ? vid.duration : 5;
  vid.currentTime = Math.max(0, Math.min(dur, vid.currentTime + dir * step));
  if (AB_ID && AB_SYNC) {
    const durB = Number.isFinite(vidB.duration) ? vidB.duration : dur;
    vidB.currentTime = Math.max(0, Math.min(durB, vid.currentTime));
  }
}

vid.onloadeddata = () => setVideoError("");
vid.onerror = () => {
  const it = CATALOG.find(x => x.id === ACTIVE_ID);
  const rel = it ? it.mp4_rel : "";
  setVideoError(rel ? `Video unavailable or unsupported: ${rel}` : "Video unavailable or unsupported.");
};
vidB.onloadeddata = () => setVideoErrorB("");
vidB.onerror = () => {
  const it = CATALOG.find(x => x.id === AB_ID);
  const rel = it ? it.mp4_rel : "";
  setVideoErrorB(rel ? `Video B unavailable or unsupported: ${rel}` : "Video B unavailable or unsupported.");
};
vid.onplay = () => {
  if (AB_ID && AB_SYNC && !SYNCING_AB && vidB.paused) {
    SYNCING_AB = true;
    vidB.play().catch(() => {}).finally(() => { SYNCING_AB = false; });
  }
};
vid.onpause = () => {
  if (AB_ID && AB_SYNC && !SYNCING_AB && !vidB.paused) {
    SYNCING_AB = true;
    vidB.pause();
    SYNCING_AB = false;
  }
};
vid.onseeking = () => syncVideoTime(vid, vidB);
vidB.onplay = () => {
  if (AB_ID && AB_SYNC && !SYNCING_AB && vid.paused) {
    SYNCING_AB = true;
    vid.play().catch(() => {}).finally(() => { SYNCING_AB = false; });
  }
};
vidB.onpause = () => {
  if (AB_ID && AB_SYNC && !SYNCING_AB && !vid.paused) {
    SYNCING_AB = true;
    vid.pause();
    SYNCING_AB = false;
  }
};
vidB.onseeking = () => syncVideoTime(vidB, vid);
document.querySelectorAll(".v-btn").forEach(b => b.onclick = () => setField("verdict", b.dataset.v));
document.querySelectorAll("#statusPills button").forEach(b => {
  b.onclick = () => { applyStatusFilter(b.dataset.st); renderQueue(); };
});
$("qSearch").oninput = () => { saveViewState(); renderQueue(); };
$("fChar").onchange = () => { saveViewState(); renderQueue(); };
$("fCat").onchange = () => { saveViewState(); renderQueue(); };
$("abSelect").onchange = (e) => setCompareClip(e.target.value);
$("btnAbLock").onclick = () => setAbSync(!AB_SYNC);
$("altSlot").oninput = (e) => setField("alt_slot", e.target.value, false);
$("notes").oninput = (e) => setField("notes", e.target.value, false);
$("btnPlay").onclick = togglePlay;
$("btnPrevF").onclick = () => stepFrame(-1);
$("btnNextF").onclick = () => stepFrame(1);
$("btnBookmark").onclick = addBookmark;
document.querySelectorAll(".spd[data-rate]").forEach(b => {
  b.onclick = () => applyPlaybackRate(Number(b.dataset.rate));
});
vid.ontimeupdate = () => { $("timecode").textContent = `${vid.currentTime.toFixed(2)}s / ${(vid.duration || 0).toFixed(2)}s`; };
$("btnPrev").onclick = () => stepClip(-1);
$("btnNextUnjudged").onclick = nextUnjudged;
$("btnCopyHandoff").onclick = async () => {
  try {
    const res = await fetch("/api/export.md");
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      toast(`Export failed: ${errBody.error || `HTTP ${res.status}`}`, "error");
      return;
    }
    const md = await res.text();
    await navigator.clipboard.writeText(md);
    toast("Copied Markdown handoff!", "ok");
  } catch (err) {
    const msg = (err && err.message) ? err.message : String(err);
    toast(`Copy failed: ${msg}`, "error");
  }
};
$("btnExportJson").onclick = () => downloadExport("/api/export.json", "review_ledger.json");
$("btnExportCsv").onclick = () => downloadExport("/api/export.csv", "review_ledger.csv");
window.addEventListener("beforeunload", () => flushAllPendingSaves({ keepalive: true }));
window.addEventListener("pagehide", () => flushAllPendingSaves({ keepalive: true }));
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const target = e.target;
  const tag = (target && target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select" || (target && target.isContentEditable)) return;
  if (e.code === "Space") {
    if (tag === "button") return;
    e.preventDefault();
    togglePlay();
  }
  else if (e.key === ",") stepFrame(-1);
  else if (e.key === ".") stepFrame(1);
  else if (e.key.toLowerCase() === "b") addBookmark();
  else if (e.key === "1") setField("verdict", "PASS");
  else if (e.key === "2") setField("verdict", "POLISH");
  else if (e.key === "3") setField("verdict", "FAIL");
  else if (e.key === "4") setField("verdict", "REASSIGN");
  else if (e.key === "[") stepClip(-1);
  else if (e.key === "]") stepClip(1);
  else if (e.key.toLowerCase() === "n") nextUnjudged();
});
init();
</script>
</body>
</html>
"""


def render_html_page(title: str = DEFAULT_TITLE) -> str:
    """Render the self-contained Review Desk HTML document."""
    safe_title = str(title).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        _HTML_TEMPLATE.replace("__DESK_TITLE__", safe_title).replace(
            "__FAVICON_DATA_URI__", _FAVICON_DATA_URI
        )
    )


def build_review_handler(
    desk_dir: Path | str,
    *,
    title: str = DEFAULT_TITLE,
) -> type[BaseHTTPRequestHandler]:
    """Build a parameterized ``BaseHTTPRequestHandler`` subclass bound to ``desk_dir``."""
    desk_path = Path(desk_dir).resolve()
    html_bytes = render_html_page(title=title).encode("utf-8")
    cat_file = _catalog_path(desk_path)
    media_cache_lock = threading.Lock()
    _absent_stat: tuple[Any, ...] = ("absent",)
    cached_stat: tuple[Any, ...] | None = None
    cached_media_keys: frozenset[str] = frozenset()

    def _catalog_stat_sig() -> tuple[Any, ...] | None:
        try:
            st = cat_file.stat()
            return (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            return _absent_stat
        except OSError:
            return None

    def _get_media_allowlist() -> frozenset[str]:
        nonlocal cached_stat, cached_media_keys
        sig = _catalog_stat_sig()
        if sig is not None:
            with media_cache_lock:
                if cached_stat == sig:
                    return cached_media_keys
        try:
            cat_items = load_catalog(desk_path).get("items", [])
        except ReviewDeskError:
            with media_cache_lock:
                cached_stat = None
            raise
        keys = frozenset(
            item_rel
            for item in cat_items
            if isinstance(item, Mapping)
            and (item_rel := str(item.get("mp4_rel", "")).replace("\\", "/").lstrip("/"))
        )
        sig_after = _catalog_stat_sig()
        if sig is not None and sig_after == sig:
            with media_cache_lock:
                cached_stat = sig_after
                cached_media_keys = keys
        return keys

    class ReviewDeskHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _drain_bounded_body(self) -> None:
            if getattr(self, "_body_consumed", False):
                return
            self._body_consumed = True
            if getattr(self, "command", "") != "POST" or not hasattr(self, "headers"):
                return
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except (TypeError, ValueError):
                return
            if n <= 0 or n > MAX_REVIEW_BODY_BYTES:
                return
            conn = getattr(self, "connection", None)
            prev_timeout = conn.gettimeout() if conn is not None else None
            try:
                if conn is not None:
                    conn.settimeout(0.25)
                self.rfile.read(n)
            except OSError:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.settimeout(prev_timeout)
                    except OSError:
                        pass

        def _send_bytes(
            self,
            body: bytes,
            content_type: str,
            status: int = 200,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            if status >= 400:
                self._drain_bounded_body()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

        def _send_json_error(self, message: str, status: int) -> None:
            self._send_bytes(
                json.dumps({"error": message}).encode("utf-8"),
                "application/json; charset=utf-8",
                status=status,
            )

        def _check_loopback_host(self, route_path: str) -> bool:
            """Reject missing, malformed, non-loopback, or wrong-port Host headers."""
            host_hdr = self.headers.get("Host", "")
            parsed_host = _parse_host_header(host_hdr)
            srv_port = getattr(self.server, "server_port", None)
            if (
                parsed_host is None
                or parsed_host[0] not in _LOOPBACK_HOSTS
                or (
                    parsed_host[1] is not None
                    and srv_port is not None
                    and parsed_host[1] != srv_port
                )
            ):
                msg = f"forbidden Host header: {host_hdr!r}"
                if route_path.startswith("/api/"):
                    self._send_json_error(msg, status=403)
                else:
                    self._send_bytes(
                        msg.encode("utf-8"),
                        "text/plain; charset=utf-8",
                        status=403,
                    )
                return False
            return True

        def _serve_media_range(self, file_path: Path) -> None:
            if not file_path.exists() or not file_path.is_file():
                self._send_bytes(b"Not found: media file missing", "text/plain; charset=utf-8", 404)
                return
            size = file_path.stat().st_size
            ctype = _MEDIA_CONTENT_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
            rng = self.headers.get("Range")
            if rng:
                rng_s = rng.strip()
                m_std = re.fullmatch(r"bytes=(\d+)-(\d*)", rng_s)
                m_suf = re.fullmatch(r"bytes=-(\d+)", rng_s) if not m_std else None
                start: int | None = None
                end: int | None = None
                if m_std and size > 0:
                    s_val = int(m_std.group(1))
                    e_val = int(m_std.group(2)) if m_std.group(2) else size - 1
                    if s_val < size and s_val <= e_val:
                        start = s_val
                        end = min(e_val, size - 1)
                elif m_suf and size > 0:
                    suf_len = int(m_suf.group(1))
                    if suf_len > 0:
                        start = max(0, size - suf_len)
                        end = size - 1
                if start is None or end is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                try:
                    with file_path.open("rb") as fh:
                        fh.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = fh.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            try:
                with file_path.open("rb") as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            p = unquote(parsed.path)
            if not self._check_loopback_host(p):
                return
            if p in ("/", "/index.html"):
                self._send_bytes(html_bytes, "text/html; charset=utf-8")
                return
            if p in ("/favicon.ico", "/favicon.svg"):
                self._send_bytes(_FAVICON_BYTES, "image/svg+xml")
                return
            if p == "/api/state":
                try:
                    body = json.dumps(
                        {"catalog": load_catalog(desk_path), "ledger": load_ledger(desk_path)}
                    ).encode("utf-8")
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=500)
                    return
                self._send_bytes(body, "application/json; charset=utf-8")
                return
            if p == "/api/export.json":
                try:
                    body = json.dumps(
                        {"catalog": load_catalog(desk_path), "ledger": load_ledger(desk_path)},
                        indent=2,
                    ).encode("utf-8")
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=500)
                    return
                self._send_bytes(
                    body,
                    "application/json; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": "attachment; filename=review_ledger.json"
                    },
                )
                return
            if p == "/api/export.csv":
                try:
                    csv_text = export_ledger_csv(desk_path)
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=500)
                    return
                self._send_bytes(
                    csv_text.encode("utf-8"),
                    "text/csv; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": "attachment; filename=review_ledger.csv"
                    },
                )
                return
            if p == "/api/export.md":
                try:
                    md_text = export_ledger_markdown(desk_path)
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=500)
                    return
                self._send_bytes(md_text.encode("utf-8"), "text/markdown; charset=utf-8")
                return
            if p.startswith("/media/"):
                raw_rel = p[len("/media/") :].replace("\\", "/").lstrip("/")
                parts = [seg for seg in raw_rel.split("/") if seg]
                if not parts or ".." in parts or "." in parts:
                    self._send_bytes(b"Forbidden", "text/plain", 403)
                    return
                clean_key = "/".join(parts)
                try:
                    allow_keys = _get_media_allowlist()
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=500)
                    return
                if clean_key not in allow_keys:
                    self._send_bytes(
                        b"Not found: clip media is not catalogued",
                        "text/plain; charset=utf-8",
                        404,
                    )
                    return
                try:
                    target = _resolve_contained_media_from_root(desk_path, clean_key)
                except ReviewDeskError:
                    self._send_bytes(
                        b"Not found: clip media is not catalogued",
                        "text/plain; charset=utf-8",
                        404,
                    )
                    return
                self._serve_media_range(target)
                return
            self._send_bytes(b"Not found", "text/plain; charset=utf-8", 404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            p = unquote(parsed.path)
            if not self._check_loopback_host(p):
                return
            if p.startswith("/api/review/"):
                srv_port = getattr(self.server, "server_port", None)

                # 2. Cross-site / CSRF guard: reject cross-site Sec-Fetch-Site or mismatched Origin.
                sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
                if sec_fetch_site == "cross-site":
                    self._send_json_error("cross-site POST forbidden", status=403)
                    return
                origin_hdr = (self.headers.get("Origin") or "").strip()
                if origin_hdr:
                    try:
                        o_parsed = urlparse(origin_hdr)
                        o_host = (o_parsed.hostname or "").lower()
                        raw_o_port = o_parsed.port
                    except ValueError:
                        self._send_json_error(
                            f"forbidden Origin header: {origin_hdr!r}", status=403
                        )
                        return
                    o_port = raw_o_port if raw_o_port is not None else (80 if o_parsed.scheme == "http" else None)
                    if (
                        o_parsed.scheme != "http"
                        or o_host not in _LOOPBACK_HOSTS
                        or (srv_port is not None and o_port != srv_port)
                    ):
                        self._send_json_error(
                            f"forbidden Origin header: {origin_hdr!r}", status=403
                        )
                        return

                # 3. Require application/json Content-Type to prevent CORS-simple form/text POSTs.
                ctype_hdr = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype_hdr != "application/json":
                    self._send_json_error(
                        "Content-Type must be application/json", status=415
                    )
                    return

                clip_id = p[len("/api/review/") :]
                try:
                    clip_id = _validate_clip_id(clip_id)
                except ReviewDeskError as exc:
                    self._send_json_error(str(exc), status=400)
                    return

                raw_len = self.headers.get("Content-Length", "0")
                try:
                    n = int(raw_len)
                except (TypeError, ValueError):
                    self._send_json_error("invalid Content-Length", status=400)
                    return
                if n < 0:
                    self._send_json_error("negative Content-Length", status=400)
                    return
                if n > MAX_REVIEW_BODY_BYTES:
                    self._send_json_error(
                        f"request body too large (max {MAX_REVIEW_BODY_BYTES} bytes)",
                        status=413,
                    )
                    return
                self._body_consumed = True
                raw = self.rfile.read(n) if n > 0 else b"{}"
                if n > 0 and len(raw) != n:
                    self._send_json_error(
                        f"truncated request body: expected {n} bytes, got {len(raw)}",
                        status=400,
                    )
                    return
                try:
                    payload = json.loads(raw.decode("utf-8"))
                    saved = save_review(desk_path, clip_id, payload)
                except (UnicodeDecodeError, json.JSONDecodeError, ReviewDeskError) as exc:
                    self._send_json_error(str(exc), status=400)
                    return
                self._send_bytes(
                    json.dumps(saved).encode("utf-8"), "application/json; charset=utf-8"
                )
                return
            self._send_bytes(b"Not found", "text/plain; charset=utf-8", 404)

    return ReviewDeskHandler


class _ThreadingHTTPServerV6(ThreadingHTTPServer):
    """IPv6 variant of ``ThreadingHTTPServer`` for ``::1`` loopback bindings."""

    address_family = socket.AF_INET6


def start_review_desk(
    desk_dir: Path | str,
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    title: str = DEFAULT_TITLE,
    serve_forever: bool = True,
) -> ThreadingHTTPServer:
    """Create (and optionally serve forever) a localhost MP4 Review Desk HTTP server."""
    root = Path(desk_dir)
    if not root.is_dir():
        raise ReviewDeskError(
            f"review desk directory does not exist: {root}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_desk_dir_missing",
                "desk_dir": str(root),
            },
        )
    if isinstance(port, bool) or not isinstance(port, int) or port < 0 or port > 65535:
        raise ReviewDeskError(
            f"review desk port must be an integer in 0..65535, got {port!r}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_invalid_port",
                "port": port,
            },
        )
    host_norm = str(host).strip().lower()
    if host_norm.startswith("[") and host_norm.endswith("]"):
        host_norm = host_norm[1:-1]
    if host_norm not in _LOOPBACK_HOSTS:
        raise ReviewDeskError(
            f"review desk host {host!r} is not a loopback address; allowed: 127.0.0.1, localhost, ::1",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_non_loopback_host",
                "host": str(host),
                "allowed_hosts": sorted(_LOOPBACK_HOSTS),
            },
        )
    handler = build_review_handler(root, title=title)
    server_cls = _ThreadingHTTPServerV6 if ":" in host_norm else ThreadingHTTPServer
    try:
        srv = server_cls((host_norm, int(port)), handler)
    except OSError as exc:
        raise ReviewDeskError(
            f"unable to bind review desk server on {host_norm}:{port}: {exc}",
            {
                "gate": None,
                "andon": "ReviewDeskError",
                "clause": "review_bind_failed",
                "host": host_norm,
                "port": int(port),
                "error": str(exc),
            },
        ) from None
    if serve_forever:
        try:
            srv.serve_forever()
        finally:
            srv.server_close()
    return srv
