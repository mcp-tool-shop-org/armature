#!/usr/bin/env python
"""build_uploads_payload — author the --uploads map six builders already require.

    <venv-python> tools/build_uploads_payload.py --route=i2v --start-frame=<start.png> \\
        --out=<uploads.json> --dry-run

    <venv-python> tools/build_uploads_payload.py --route=assembly --frames-dir=<dir> \\
        --out=<uploads.json> --dry-run

Six builders declare `--uploads` and none authored that map in-repo (wave 34,
F-cc2dff5c). This tool emits the schema each builder already validates:

* i2v / camera_i2v — `{start_frame: <server name>}`
* animate — `{reference, pose_pack, pose_frames}`
* assembly / cascade / r2v_a2 — zero-padded frame keys -> server names
* r2v_a1 uses `--refs` (reference record), not this map

`--dry-run` writes the map without contacting the cloud: each server name is
`sha256(file bytes) + extension`, the content-addressed shape Comfy Cloud returns
and the fixtures under tests/fixtures/uploads/ already use. Live mode POSTs via
curl.exe multipart (no Python networking library — SECURITY.md).

Builders stay offline; this is the only network writer beside submit_comfy_cloud.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core.parts import resolve_curl_executable  # noqa: E402
from armature_core.route_gates import RouteGate  # noqa: E402
from build_assembly_payload import (  # noqa: E402
    FRAME_KEY, format_curl_header_config, frame_order,
    gate_output_not_overwritten, validate_https_base_url)

TOOL_VERSION = "W37.1"
DEFAULT_BASE_URL = "https://cloud.comfy.org"
DEFAULT_API_KEY_ENV = "COMFY_CLOUD_API_KEY"
DEFAULT_CONNECT_TIMEOUT_S = 15
DEFAULT_UPLOAD_TIMEOUT_S = 120

ROUTES = ("i2v", "camera_i2v", "animate", "assembly", "cascade", "r2v_a2")


class UploadGate(RouteGate):
    """Gate UPLOAD — refusals while authoring the uploads map."""

    gate = "UPLOAD"


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def content_addressed_name(path):
    """sha256 hex + original extension — the dry-run / fixture shape."""
    ext = os.path.splitext(path)[1].lower() or ".png"
    return file_sha256(path) + ext


def list_frame_files(frames_dir):
    """Local frame files whose basenames are valid assembly/cascade keys."""
    if not os.path.isdir(frames_dir):
        raise UploadGate(
            f"--frames-dir {frames_dir!r} is not a directory",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "frames_dir_missing",
             "path": os.path.abspath(frames_dir)})
    names = []
    for name in sorted(os.listdir(frames_dir)):
        path = os.path.join(frames_dir, name)
        if not os.path.isfile(path):
            continue
        if FRAME_KEY.match(name):
            names.append(name)
    if not names:
        raise UploadGate(
            f"--frames-dir {frames_dir!r} holds no zero-padded frame files "
            f"(00000 / 00000.png)",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "frames_dir_empty",
             "path": os.path.abspath(frames_dir)})
    return names


def _require_https_base_url(base_url):
    normalized, reason = validate_https_base_url(base_url)
    if reason is not None:
        raise UploadGate(
            f"--base-url {base_url!r} rejected ({reason})",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "base_url_not_https", "base_url": base_url,
             "reason": reason})
    return normalized


def curl_upload(path, *, base_url, api_key, timeout_s=DEFAULT_UPLOAD_TIMEOUT_S):
    """Multipart upload via curl. Returns the server-side name."""
    clean_base = _require_https_base_url(base_url)
    curl_cfg, reason = format_curl_header_config([("X-API-Key", api_key)])
    if reason is not None:
        raise UploadGate(
            f"Comfy Cloud API key cannot be passed to curl safely ({reason})",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "api_key_invalid", "reason": reason})
    url = clean_base + "/api/upload/image"
    req_timeout = max(1, int(timeout_s))
    cmd = [
        resolve_curl_executable(), "-sS", "-L", "--fail-with-body",
        "--proto", "=https", "--proto-redir", "=https",
        "--connect-timeout", str(DEFAULT_CONNECT_TIMEOUT_S),
        "--max-time", str(req_timeout),
        "-K", "-",
        "-X", "POST",
        "-F", f"image=@{os.path.abspath(path)}",
        "--", url,
    ]
    try:
        proc = subprocess.run(
            cmd, input=curl_cfg, capture_output=True, text=True, check=False,
            timeout=req_timeout + 15)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise UploadGate(
            f"upload of {path!r} aborted ({type(exc).__name__}: {exc})",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "cloud_upload_timed_out", "path": os.path.abspath(path),
             "error": type(exc).__name__, "timeout_s": req_timeout}) from exc
    if proc.returncode != 0:
        raise UploadGate(
            f"upload of {path!r} failed (curl exit {proc.returncode}): "
            f"{(proc.stderr or proc.stdout or '')[:400]}",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "cloud_upload_failed", "path": os.path.abspath(path),
             "curl_exit": proc.returncode,
             "stderr": (proc.stderr or "")[:400]})
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise UploadGate(
            f"upload of {path!r} returned non-JSON ({exc}): "
            f"{(proc.stdout or '')[:300]}",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "cloud_upload_unreadable",
             "path": os.path.abspath(path)}) from exc
    if not isinstance(doc, dict):
        raise UploadGate(
            f"upload of {path!r} returned {type(doc).__name__}, expected JSON object",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "cloud_upload_not_a_mapping",
             "path": os.path.abspath(path), "read_as": type(doc).__name__})
    name = doc.get("name")
    if not isinstance(name, str) or not name.strip():
        raise UploadGate(
            f"upload of {path!r} returned no `name`: keys {sorted(doc)[:20]}",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "cloud_upload_no_name",
             "path": os.path.abspath(path), "keys": sorted(map(str, doc))[:40]})
    return name


def resolve_name(path, *, dry_run, base_url, api_key):
    if dry_run:
        return content_addressed_name(path)
    return curl_upload(path, base_url=base_url, api_key=api_key)


def build_map(a):
    import time

    clean_base = _require_https_base_url(a.base_url)
    dry = bool(a.dry_run)
    key_env = a.api_key_env
    api_key = (os.environ.get(key_env) or "").strip()
    if not dry and not api_key:
        raise UploadGate(
            f"env {key_env!r} is empty; live upload needs the Comfy Cloud API key. "
            f"Pass --dry-run to author the map from local sha256 names",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "api_key_missing", "api_key_env": key_env})
    if not dry:
        _cfg, reason = format_curl_header_config([("X-API-Key", api_key)])
        if reason is not None:
            raise UploadGate(
                f"env {key_env!r} cannot be passed to curl.exe safely ({reason})",
                {"gate": "UPLOAD", "andon": "UploadGate",
                 "clause": "api_key_invalid", "reason": reason})

    route = a.route
    uploads = {}
    meta = {"route": route, "dry_run": dry, "tool": "upload_assets",
            "tool_version": TOOL_VERSION, "files": {}}
    started = time.monotonic()
    progress_state = {"uploaded": 0, "planned": 0}

    def _upload_one(local_key, path):
        planned = progress_state["planned"]
        done_before = progress_state["uploaded"]
        bound_s = max(1, planned) * DEFAULT_UPLOAD_TIMEOUT_S
        if not path or not os.path.isfile(path):
            raise UploadGate(
                f"route {route!r} needs file for `{local_key}` at {path!r} "
                f"({done_before}/{planned} prior file(s) already uploaded)",
                {"gate": "UPLOAD", "andon": "UploadGate",
                 "clause": "asset_missing", "key": local_key,
                 "path": path, "uploaded_count": done_before,
                 "planned_count": planned})
        try:
            name = resolve_name(path, dry_run=dry, base_url=clean_base, api_key=api_key)
        except UploadGate as exc:
            ev = dict(exc.evidence or {})
            ev["uploaded_count"] = done_before
            ev["planned_count"] = planned
            raise UploadGate(
                f"{exc} ({done_before}/{planned} prior file(s) already uploaded)",
                ev) from exc
        progress_state["uploaded"] += 1
        done_now = progress_state["uploaded"]
        elapsed = time.monotonic() - started
        print(
            f"build_uploads_payload upload {done_now}/{planned}  "
            f"elapsed {elapsed:.1f}s  bound {bound_s}s -> {os.path.basename(path)}",
            file=sys.stderr, flush=True)
        uploads[local_key] = name
        meta["files"][local_key] = {
            "path": os.path.abspath(path),
            "sha256": file_sha256(path),
            "server_name": name,
            "bytes": os.path.getsize(path),
        }
        return name

    if route in ("i2v", "camera_i2v"):
        progress_state["planned"] = 1
        _upload_one("start_frame", a.start_frame)
    elif route == "animate":
        if a.pose_frames is None:
            raise UploadGate(
                "--pose-frames is required for --route=animate (integer frame count "
                "checked against the shot length by build_animate_payload)",
                {"gate": "UPLOAD", "andon": "UploadGate",
                 "clause": "pose_frames_missing",
                 "uploaded_count": 0, "planned_count": 2})
        progress_state["planned"] = 2
        _upload_one("reference", a.reference)
        _upload_one("pose_pack", a.pose_pack)
        uploads["pose_frames"] = int(a.pose_frames)
        meta["files"]["pose_frames"] = {"value": int(a.pose_frames)}
    elif route in ("assembly", "cascade", "r2v_a2"):
        if not a.frames_dir:
            raise UploadGate(
                f"--frames-dir is required for --route={route}",
                {"gate": "UPLOAD", "andon": "UploadGate",
                 "clause": "frames_dir_required", "route": route})
        frame_names = list_frame_files(a.frames_dir)
        progress_state["planned"] = len(frame_names)
        for name in frame_names:
            path = os.path.join(a.frames_dir, name)
            _upload_one(name, path)
        # Validate the key shape the builders will re-check.
        frame_order(uploads)
    else:
        raise UploadGate(
            f"--route={route!r} is not one of {list(ROUTES)}",
            {"gate": "UPLOAD", "andon": "UploadGate",
             "clause": "route_unknown", "route": route, "known": list(ROUTES)})
    return uploads, meta


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=(
            "Author the --uploads JSON six payload builders require. Dry-run writes "
            "content-addressed names from local file digests; live mode uploads via "
            "curl.exe."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "ROUTE: the upload step that used to be operator craft upstream of Gate L.\n"
            "\n"
            "WHAT A REFUSAL COSTS: no file leaves the rig on --dry-run; a live refusal "
            "leaves partial cloud objects content-addressed and inert unless a graph "
            "names them."))
    ap.add_argument("--route", required=True, choices=ROUTES,
                    help="which builder schema to emit")
    # Wave 37, F-7bdf1b38: refuse existing --out unless --overwrite is passed.
    ap.add_argument("--out", required=True,
                    help="path of the uploads JSON this tool writes; an existing file is "
                         "refused unless --overwrite is passed")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace an existing uploads map at --out. Without it a re-author "
                         "refuses by name (`output_already_exists`)")
    ap.add_argument("--dry-run", action="store_true",
                    help="emit sha256+ext server names without contacting the cloud")
    ap.add_argument("--start-frame", default=None,
                    help="i2v / camera_i2v: local start-frame image")
    ap.add_argument("--reference", default=None,
                    help="animate: local reference image")
    ap.add_argument("--pose-pack", default=None,
                    help="animate: local lossless animated WebP pose pack")
    ap.add_argument("--pose-frames", type=int, default=None,
                    help="animate: frame count declared by the pose pack")
    ap.add_argument("--frames-dir", default=None,
                    help="assembly / cascade / r2v_a2: directory of zero-padded frames")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL,
                    help=f"Comfy Cloud base URL (default: {DEFAULT_BASE_URL})")
    ap.add_argument("--api-key-env", default=DEFAULT_API_KEY_ENV,
                    help=f"env var holding the X-API-Key (default: {DEFAULT_API_KEY_ENV})")
    ap.add_argument("--meta-out", default=None,
                    help="optional provenance JSON beside the uploads map")
    a = ap.parse_args(argv)

    uploads, meta = build_map(a)
    out = os.path.abspath(a.out)
    paths = [out]
    if a.meta_out:
        paths.append(os.path.abspath(a.meta_out))
    gate_overwrite = gate_output_not_overwritten(
        paths, os.path.dirname(out) or ".", a.overwrite, UploadGate, gate="UPLOAD")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(uploads, fh, indent=2, ensure_ascii=False)
    if a.meta_out:
        meta_path = os.path.abspath(a.meta_out)
        os.makedirs(os.path.dirname(meta_path) or ".", exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2, ensure_ascii=False)

    print("UPLOAD_ASSETS_OK")
    print(json.dumps({
        "path": out,
        "route": a.route,
        "dry_run": bool(a.dry_run),
        "n_keys": len(uploads),
        "keys": sorted(uploads, key=lambda k: (str(k),)),
        "out_dir_pre_existed": gate_overwrite["out_dir_pre_existed"],
        "overwrote": gate_overwrite["overwrote"],
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "UPLOAD_ASSETS")
