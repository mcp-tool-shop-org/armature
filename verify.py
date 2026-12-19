#!/usr/bin/env python
"""Cross-platform local verifier mirroring verify.ps1 and .github/workflows/ci.yml.

Runs four legs using stdlib only so Linux, macOS, and Windows contributors can run
the same pre-PR gate without requiring PowerShell 7.4+:

    1. tests (pytest tests -q; optional --pip-audit at the start of this leg)
    2. tests under -O with PYTHONOPTIMIZE=1 (gates must still raise; exact pass parity)
    3. package build (build, twine check, classifier_gate.py, sdist + wheel clean rooms,
       lazy_import_probe.py, armature check --json, npm test, npm pack 4-file check)
    4. site build (npm audit --package-lock-only --audit-level=high, npm ci, npm run build)

Every selected leg runs even if an earlier leg fails. Exits:
    0  all selected legs passed (PASS, or PASS_PARTIAL when filtered/skipped)
    1  one or more legs failed (REFUSED)
    2  preflight dependency missing (ANDON)
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent
_PASS_COUNT_RE = re.compile(r"\b(\d+)\s+passed\b")
_EXPECTED_NPM_FILES = 4


def _emit(line: str, *, json_mode: bool) -> None:
    stream = sys.stderr if json_mode else sys.stdout
    print(line, file=stream, flush=True)


def _default_python() -> str:
    if os.name == "nt":
        cand = REPO / ".venv" / "Scripts" / "python.exe"
    else:
        cand = REPO / ".venv" / "bin" / "python"
    if cand.is_file():
        return str(cand)
    return sys.executable


def _venv_bin(venv_dir: Path, name: str) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / f"{name}.exe"
    return venv_dir / "bin" / name


def _parse_pass_count(output: str) -> int | None:
    matches = _PASS_COUNT_RE.findall(output)
    if not matches:
        return None
    return int(matches[-1])


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    json_mode: bool = False,
) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    if combined:
        stream = sys.stderr if json_mode else sys.stdout
        stream.write(combined)
        if not combined.endswith("\n"):
            stream.write("\n")
        stream.flush()
    return proc.returncode, combined


def _run_leg(name: str, body, *, json_mode: bool) -> dict[str, object]:
    _emit("", json_mode=json_mode)
    _emit(f"-------- {name}", json_mode=json_mode)
    start = time.monotonic()
    try:
        rc, detail = body()
    except Exception as exc:  # noqa: BLE001
        elapsed = round(time.monotonic() - start, 1)
        _emit(f"  leg raised: {type(exc).__name__}: {exc}", json_mode=json_mode)
        return {
            "Leg": name,
            "ExitCode": 253,
            "Outcome": "FAIL",
            "Seconds": elapsed,
            "Detail": f"{type(exc).__name__}: {exc}",
        }
    elapsed = round(time.monotonic() - start, 1)
    return {
        "Leg": name,
        "ExitCode": rc,
        "Outcome": "PASS" if rc == 0 else "FAIL",
        "Seconds": elapsed,
        "Detail": detail if rc != 0 else "",
    }


def _resolve_tool(name: str) -> str | None:
    if os.name == "nt":
        found = shutil.which(f"{name}.cmd") or shutil.which(f"{name}.exe") or shutil.which(name)
        return found
    return shutil.which(name)


def _preflight(python_exe: str, *, no_site: bool, no_package: bool, json_mode: bool) -> int:
    if not python_exe or not Path(python_exe).is_file():
        _emit(f"ANDON: no interpreter at {python_exe}", json_mode=json_mode)
        _emit("Pass --python <path> or create the repo virtualenv at .venv.", json_mode=json_mode)
        return 2
    needed: list[str] = []
    if not no_package or not no_site:
        needed.extend(["node", "npm"])
    absent = [tool for tool in sorted(set(needed)) if _resolve_tool(tool) is None]
    if absent:
        _emit(f"ANDON: not on PATH: {', '.join(absent)}", json_mode=json_mode)
        _emit(
            "Install Node.js/npm or skip those legs with --no-package / --no-site.",
            json_mode=json_mode,
        )
        return 2
    return 0


def _read_dist_meta(repo: Path) -> tuple[str, str]:
    with (repo / "pyproject.toml").open("rb") as fh:
        proj = tomllib.load(fh)["project"]
    dist_name = re.sub(r"[-_.]+", "_", proj["name"]).lower()
    return dist_name, str(proj["version"])


def _check_npm_tarball(npm_dir: Path, tarball: Path) -> tuple[bool, str]:
    with tarfile.open(tarball, "r:gz") as tf:
        members = [m.name for m in tf.getmembers() if m.isfile()]
    if len(members) != _EXPECTED_NPM_FILES:
        return False, f"expected {_EXPECTED_NPM_FILES} files in npm tarball, got {len(members)}: {members}"
    return True, ""


def _leg_tests(
    python_exe: str,
    *,
    pip_audit: bool,
    filter_expr: str,
    json_mode: bool,
    state: dict[str, int | None],
) -> tuple[int, str]:
    if pip_audit:
        rc, _ = _run_cmd(
            [python_exe, "-m", "pip", "install", "pip-audit>=2.7,<3"],
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "pip install pip-audit failed"
        rc, _ = _run_cmd(
            [python_exe, "-m", "pip_audit", "--progress-spinner", "off"],
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "pip-audit reported vulnerabilities"
    cmd = [python_exe, "-m", "pytest", str(REPO / "tests"), "-q"]
    if filter_expr:
        cmd.extend(["-k", filter_expr])
    rc, out = _run_cmd(cmd, json_mode=json_mode)
    state["plain_passed"] = _parse_pass_count(out)
    if rc != 0:
        return rc, f"pytest exited {rc}"
    return 0, ""


def _leg_tests_optimized(
    python_exe: str,
    *,
    filter_expr: str,
    json_mode: bool,
    state: dict[str, int | None],
) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONOPTIMIZE"] = "1"
    cmd = [python_exe, "-O", "-m", "pytest", str(REPO / "tests"), "-q"]
    if filter_expr:
        cmd.extend(["-k", filter_expr])
    rc, out = _run_cmd(cmd, env=env, json_mode=json_mode)
    opt_passed = _parse_pass_count(out)
    if rc != 0:
        return rc, f"pytest -O exited {rc}"
    plain_passed = state.get("plain_passed")
    if plain_passed is not None and opt_passed is not None and opt_passed != plain_passed:
        return 1, f"-O pass count mismatch: plain={plain_passed}, opt={opt_passed}"
    return 0, ""


def _leg_package(python_exe: str, *, json_mode: bool) -> tuple[int, str]:
    rc, _ = _run_cmd(
        [
            python_exe,
            "-m",
            "pip",
            "install",
            "build>=1.5,<2",
            "twine>=7,<8",
            "trove-classifiers>=2026.6.1.19,<2027",
        ],
        json_mode=json_mode,
    )
    if rc != 0:
        return rc, "pip install build/twine/trove-classifiers failed"

    dist_dir = REPO / "dist"
    if dist_dir.exists():
        for entry in list(dist_dir.iterdir()):
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        leftovers = list(dist_dir.iterdir())
        if leftovers:
            return 1, f"dist/ could not be cleared: {[p.name for p in leftovers]}"

    dist_name, version = _read_dist_meta(REPO)
    rc, _ = _run_cmd([python_exe, "-m", "build"], json_mode=json_mode)
    if rc != 0:
        return rc, "python -m build failed"

    wheel = dist_dir / f"{dist_name}-{version}-py3-none-any.whl"
    sdist = dist_dir / f"{dist_name}-{version}.tar.gz"
    for expected in (wheel, sdist):
        if not expected.is_file():
            return 1, f"build produced no {expected.name}"

    rc, _ = _run_cmd(
        [python_exe, "-m", "twine", "check", str(wheel), str(sdist)],
        json_mode=json_mode,
    )
    if rc != 0:
        return rc, "twine check failed"

    classifier_gate = REPO / ".github" / "actions" / "clean-room" / "classifier_gate.py"
    rc, _ = _run_cmd([python_exe, str(classifier_gate), str(dist_dir)], json_mode=json_mode)
    if rc != 0:
        return rc, "classifier_gate.py failed"

    probe_script = REPO / ".github" / "actions" / "clean-room" / "lazy_import_probe.py"
    with tempfile.TemporaryDirectory(prefix="armature-verify-sdist-") as tmp_sdist:
        sdist_venv = Path(tmp_sdist) / "venv"
        rc, _ = _run_cmd([python_exe, "-m", "venv", str(sdist_venv)], json_mode=json_mode)
        if rc != 0:
            return rc, "failed to create sdist clean-room venv"
        sdist_py = _venv_bin(sdist_venv, "python")
        sdist_cli = _venv_bin(sdist_venv, "armature")
        rc, _ = _run_cmd(
            [str(sdist_py), "-m", "pip", "install", "--no-deps", str(sdist)],
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "sdist clean-room install failed"
        rc, out = _run_cmd([str(sdist_cli), "modules", "--json"], json_mode=json_mode)
        if rc != 0:
            return rc, "sdist armature modules --json failed"
        try:
            json.loads(out)
        except json.JSONDecodeError as exc:
            return 1, f"sdist armature modules --json returned invalid JSON: {exc}"

    with tempfile.TemporaryDirectory(prefix="armature-verify-wheel-") as tmp_wheel:
        wheel_venv = Path(tmp_wheel) / "venv"
        rc, _ = _run_cmd([python_exe, "-m", "venv", str(wheel_venv)], json_mode=json_mode)
        if rc != 0:
            return rc, "failed to create wheel clean-room venv"
        wheel_py = _venv_bin(wheel_venv, "python")
        wheel_cli = _venv_bin(wheel_venv, "armature")
        rc, _ = _run_cmd(
            [str(wheel_py), "-m", "pip", "install", str(wheel)],
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "wheel clean-room install failed"
        rc, _ = _run_cmd([str(wheel_py), str(probe_script)], json_mode=json_mode)
        if rc != 0:
            return rc, "lazy_import_probe.py failed in wheel clean room"
        rc, out = _run_cmd([str(wheel_cli), "check", "--json"], json_mode=json_mode)
        if rc != 0:
            return rc, "wheel armature check --json failed"
        try:
            json.loads(out)
        except json.JSONDecodeError as exc:
            return 1, f"wheel armature check --json returned invalid JSON: {exc}"

    npm_bin = _resolve_tool("npm")
    assert npm_bin is not None
    npm_dir = REPO / "npm"
    rc, _ = _run_cmd([npm_bin, "test"], cwd=npm_dir, json_mode=json_mode)
    if rc != 0:
        return rc, "npm test failed in npm/"

    with tempfile.TemporaryDirectory(prefix="armature-verify-npm-") as tmp_npm:
        rc, _ = _run_cmd(
            [npm_bin, "pack", "--pack-destination", tmp_npm],
            cwd=npm_dir,
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "npm pack failed in npm/"
        tarballs = sorted(Path(tmp_npm).glob("*.tgz"))
        if len(tarballs) != 1:
            return 1, f"expected 1 npm tarball, got {[p.name for p in tarballs]}"
        ok, err = _check_npm_tarball(npm_dir, tarballs[0])
        if not ok:
            return 1, err
    return 0, ""


def _leg_site(*, json_mode: bool) -> tuple[int, str]:
    npm_bin = _resolve_tool("npm")
    assert npm_bin is not None
    site_dir = REPO / "site"
    rc, _ = _run_cmd(
        [npm_bin, "audit", "--package-lock-only", "--audit-level=high"],
        cwd=site_dir,
        json_mode=json_mode,
    )
    if rc != 0:
        return rc, "site npm audit failed"
    rc, _ = _run_cmd([npm_bin, "ci"], cwd=site_dir, json_mode=json_mode)
    if rc != 0:
        return rc, "site npm ci failed"
    rc, _ = _run_cmd([npm_bin, "run", "build"], cwd=site_dir, json_mode=json_mode)
    if rc != 0:
        return rc, "site npm run build failed"
    return 0, ""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cross-platform pre-PR verifier mirroring verify.ps1 and ci.yml.",
    )
    parser.add_argument("--no-site", action="store_true", help="Skip the site/ build leg.")
    parser.add_argument("--no-package", action="store_true", help="Skip wheel/sdist/npm packaging leg.")
    parser.add_argument(
        "--pip-audit",
        action="store_true",
        help="Run pip-audit at the start of the tests leg.",
    )
    parser.add_argument(
        "--filter",
        default="",
        help="Optional pytest -k expression (records overall PASS_PARTIAL).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the verification receipt JSON to stdout (logs go to stderr).",
    )
    parser.add_argument(
        "--python",
        default="",
        help="Python executable for test/build legs (defaults to .venv or sys.executable).",
    )
    return parser


def _write_receipt(receipt: dict[str, object]) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    receipt_dir = REPO / "outputs" / "verify"
    receipt_path = receipt_dir / f"{stamp}.json"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return str(receipt_path)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    filter_expr = args.filter.strip()
    has_filter = bool(filter_expr)
    json_mode = bool(args.json)
    python_exe = args.python.strip() or _default_python()

    pre = _preflight(
        python_exe,
        no_site=bool(args.no_site),
        no_package=bool(args.no_package),
        json_mode=json_mode,
    )
    if pre != 0:
        return pre

    started_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state: dict[str, int | None] = {"plain_passed": None}
    legs: list[dict[str, object]] = []

    legs.append(
        _run_leg(
            "tests",
            lambda: _leg_tests(
                python_exe,
                pip_audit=bool(args.pip_audit),
                filter_expr=filter_expr,
                json_mode=json_mode,
                state=state,
            ),
            json_mode=json_mode,
        )
    )
    legs.append(
        _run_leg(
            "tests under -O (gates must still raise)",
            lambda: _leg_tests_optimized(
                python_exe,
                filter_expr=filter_expr,
                json_mode=json_mode,
                state=state,
            ),
            json_mode=json_mode,
        )
    )

    if args.no_package:
        _emit("-------- package build -- SKIPPED (--no-package)", json_mode=json_mode)
    else:
        legs.append(
            _run_leg(
                "package build (wheel+sdist+twine+clean installs)",
                lambda: _leg_package(python_exe, json_mode=json_mode),
                json_mode=json_mode,
            )
        )

    if args.no_site:
        _emit("-------- site build -- SKIPPED (--no-site)", json_mode=json_mode)
    else:
        legs.append(
            _run_leg(
                "site build (audit+ci+build)",
                lambda: _leg_site(json_mode=json_mode),
                json_mode=json_mode,
            )
        )

    failed = [leg for leg in legs if leg["Outcome"] != "PASS"]
    if failed:
        overall = "REFUSED"
    elif args.no_site or args.no_package or has_filter:
        overall = "PASS_PARTIAL"
    else:
        overall = "PASS"

    receipt: dict[str, object] = {
        "started_utc": started_utc,
        "finished_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": platform.platform(),
        "flags": {
            "no_site": bool(args.no_site),
            "no_package": bool(args.no_package),
            "pip_audit": bool(args.pip_audit),
            "filter": filter_expr,
            "json": json_mode,
        },
        "interpreter": python_exe,
        "legs": legs,
        "overall": overall,
    }
    try:
        receipt_path = _write_receipt(receipt)
    except OSError as exc:
        receipt_path = f"(unwritable: {exc})"

    if json_mode:
        print(json.dumps(receipt, indent=2), flush=True)

    _emit("", json_mode=json_mode)
    for leg in legs:
        _emit(
            f"  {str(leg['Leg']):<52} {float(leg['Seconds']):>6.1f}s  {leg['Outcome']}",
            json_mode=json_mode,
        )
        if leg["Detail"]:
            _emit(f"    {leg['Detail']}", json_mode=json_mode)
    _emit(f"receipt: {receipt_path}", json_mode=json_mode)

    if failed:
        _emit(f"REFUSED -- {len(failed)} leg(s) failed.", json_mode=json_mode)
        return 1
    if overall == "PASS_PARTIAL":
        _emit("PASS_PARTIAL -- not a full verify.", json_mode=json_mode)
        return 0
    _emit("All legs passed.", json_mode=json_mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
