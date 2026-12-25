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
import contextlib
import datetime
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent
_PASS_COUNT_RE = re.compile(
    r"(?m)^(?:=+\s*)?"
    r"(?:\d+\s+(?:failed|passed|skipped|deselected|xfailed|xpassed|error|errors|warning|warnings|rerun|reruns|subtests?\s+(?:passed|failed|skipped)),\s+)*"
    r"(\d+)\s+passed"
    r"(?:,\s+\d+\s+(?:failed|skipped|deselected|xfailed|xpassed|error|errors|warning|warnings|rerun|reruns|subtests?\s+(?:passed|failed|skipped)))*"
    r"\s+in\s+\d+(?:\.\d+)?s(?:\s+\([^)]*\))?(?:\s*=+)?\s*$"
)
_PACKAGE_TOOL_PINS = (
    "build>=1.5,<2",
    "twine>=7,<8",
    "trove-classifiers>=2026.6.1.19,<2027",
)
_EXPECTED_NPM_FILES = 4
_EXPECTED_NPM_MEMBER_NAMES = frozenset({
    "package/package.json",
    "package/README.md",
    "package/LICENSE",
    "package/bin/armature.mjs",
})
_DEFAULT_CMD_TIMEOUT = 600
_DEFAULT_TEST_TIMEOUT = 2400
_DEFAULT_SITE_TIMEOUT = 900
_DEFAULT_PROBE_TIMEOUT = 60
_FAST_OPT_TESTS = (
    "tests/test_amend_w12_core_gates.py",
    "tests/test_amend_w12_core_solvers.py",
    "tests/test_amend_w16_core_solvers.py",
    "tests/test_amend_w3_andons.py",
    "tests/test_amend_w6_andons.py",
    "tests/test_assembly.py",
    "tests/test_cascade.py",
    "tests/test_ci_workflows.py",
    "tests/test_donor_gate.py",
    "tests/test_gate_s.py",
    "tests/test_gate_survives_optimize.py",
    "tests/test_instruments_amend_w18.py",
    "tests/test_instruments_amend_w18_optics.py",
    "tests/test_instruments_measure_amend_w12.py",
    "tests/test_instruments_measure_amend_w14.py",
    "tests/test_instruments_measure_amend_w18.py",
    "tests/test_lift_solve.py",
    "tests/test_resample.py",
    "tests/test_turnaround.py",
)
_ACTIVE_TIMEOUT: float | None = None
_LAST_SBOM_COMPONENTS: int | None = None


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


@contextlib.contextmanager
def _cmd_timeout(seconds: float):
    global _ACTIVE_TIMEOUT
    prev = _ACTIVE_TIMEOUT
    _ACTIVE_TIMEOUT = seconds
    try:
        yield
    finally:
        _ACTIVE_TIMEOUT = prev


def _to_text(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def _write_stream(text: str, *, stream) -> None:
    if not text:
        return
    stream.write(text)
    if not text.endswith("\n"):
        stream.write("\n")
    stream.flush()


def _run_cmd_split(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    json_mode: bool = False,
    timeout: float | None = None,
    echo: bool = True,
) -> tuple[int, str, str]:
    effective_timeout = timeout if timeout is not None else (_ACTIVE_TIMEOUT or _DEFAULT_CMD_TIMEOUT)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd or REPO),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=effective_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout_text = _to_text(exc.stdout)
        stderr_base = _to_text(exc.stderr)
        timeout_note = f"command timed out after {effective_timeout}s: {' '.join(cmd)}"
        stderr_text = f"{stderr_base}\n{timeout_note}".strip() if stderr_base else timeout_note
        if echo:
            log_stream = sys.stderr if json_mode else sys.stdout
            _write_stream(stdout_text, stream=log_stream)
            _write_stream(stderr_text, stream=sys.stderr)
        return 124, stdout_text, stderr_text
    stdout_text = proc.stdout or ""
    stderr_text = proc.stderr or ""
    if echo:
        log_stream = sys.stderr if json_mode else sys.stdout
        _write_stream(stdout_text, stream=log_stream)
        _write_stream(stderr_text, stream=sys.stderr)
    return proc.returncode, stdout_text, stderr_text


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    json_mode: bool = False,
) -> tuple[int, str]:
    rc, stdout_text, stderr_text = _run_cmd_split(
        cmd,
        cwd=cwd,
        env=env,
        json_mode=json_mode,
    )
    if stdout_text and stderr_text:
        return rc, f"{stdout_text}\n{stderr_text}"
    return rc, stdout_text + stderr_text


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


def _resolve_python(python_exe: str) -> str | None:
    if not python_exe:
        return None
    cand = Path(python_exe)
    if cand.is_file():
        return os.path.abspath(str(cand))
    found = shutil.which(python_exe)
    if found and Path(found).is_file():
        return os.path.abspath(found)
    return None


def _check_python_modules(python_exe: str, modules: tuple[str, ...]) -> tuple[bool, list[str]]:
    probe = (
        "import importlib.util, json, sys\n"
        "missing = [m for m in sys.argv[1:] if importlib.util.find_spec(m) is None]\n"
        "print(json.dumps(missing))\n"
    )
    try:
        rc, stdout_text, _ = _run_cmd_split(
            [python_exe, "-c", probe, *modules],
            timeout=_DEFAULT_PROBE_TIMEOUT,
            echo=False,
        )
    except OSError:
        return False, list(modules)
    if rc != 0:
        return False, list(modules)
    try:
        missing = json.loads(stdout_text.strip() or "[]")
    except json.JSONDecodeError:
        return False, list(modules)
    if not isinstance(missing, list):
        return False, list(modules)
    return len(missing) == 0, [str(m) for m in missing]


def _package_pins_satisfied(python_exe: str, pins: tuple[str, ...]) -> tuple[bool, list[str]]:
    probe = (
        "import json, re, sys\n"
        "from importlib.metadata import PackageNotFoundError, version\n"
        "try:\n"
        "    from packaging.specifiers import SpecifierSet\n"
        "    from packaging.version import Version\n"
        "except Exception:\n"
        "    SpecifierSet = None\n"
        "    Version = None\n"
        "def _parse_ver(s):\n"
        "    parts = []\n"
        "    for tok in re.split(r'[._-]', s):\n"
        "        if tok.isdigit():\n"
        "            parts.append(int(tok))\n"
        "        else:\n"
        "            break\n"
        "    return tuple(parts)\n"
        "def _cmp_tuple(a, b):\n"
        "    n = max(len(a), len(b))\n"
        "    pa = a + (0,) * (n - len(a))\n"
        "    pb = b + (0,) * (n - len(b))\n"
        "    return (pa > pb) - (pa < pb)\n"
        "def _satisfies(ver_str, spec_str):\n"
        "    if SpecifierSet is not None and Version is not None:\n"
        "        try:\n"
        "            return Version(ver_str) in SpecifierSet(spec_str)\n"
        "        except Exception:\n"
        "            pass\n"
        "    v = _parse_ver(ver_str)\n"
        "    if not v:\n"
        "        return False\n"
        "    for clause in [c.strip() for c in spec_str.split(',') if c.strip()]:\n"
        "        m = re.fullmatch(r'(>=|<=|==|!=|>|<)([0-9][0-9.]*)', clause)\n"
        "        if not m:\n"
        "            return False\n"
        "        op, target_s = m.groups()\n"
        "        c = _cmp_tuple(v, _parse_ver(target_s))\n"
        "        if op == '>=' and c < 0: return False\n"
        "        if op == '<=' and c > 0: return False\n"
        "        if op == '>' and c <= 0: return False\n"
        "        if op == '<' and c >= 0: return False\n"
        "        if op == '==' and c != 0: return False\n"
        "        if op == '!=' and c == 0: return False\n"
        "    return True\n"
        "unsat = []\n"
        "for req in sys.argv[1:]:\n"
        "    m = re.match(r'^([A-Za-z0-9][A-Za-z0-9._-]*)(.*)$', req.strip())\n"
        "    if not m:\n"
        "        unsat.append(req)\n"
        "        continue\n"
        "    name, spec = m.group(1), m.group(2).strip()\n"
        "    try:\n"
        "        got = version(name)\n"
        "    except PackageNotFoundError:\n"
        "        unsat.append('%s (not installed)' % req)\n"
        "        continue\n"
        "    if spec and not _satisfies(got, spec):\n"
        "        unsat.append('%s (have %s)' % (req, got))\n"
        "print(json.dumps(unsat))\n"
    )
    try:
        rc, stdout_text, _ = _run_cmd_split(
            [python_exe, "-c", probe, *pins],
            timeout=_DEFAULT_PROBE_TIMEOUT,
            echo=False,
        )
    except OSError:
        return False, list(pins)
    if rc != 0:
        return False, list(pins)
    try:
        unsat = json.loads(stdout_text.strip() or "[]")
    except json.JSONDecodeError:
        return False, list(pins)
    if not isinstance(unsat, list):
        return False, list(pins)
    return len(unsat) == 0, [str(x) for x in unsat]


def _quote_cmd_path(path: str) -> str:
    if os.name == "nt":
        if any(ch.isspace() or ch in "&|<>^()" for ch in path):
            return f'"{path}"'
        return path
    return shlex.quote(path)


def _preflight(python_exe: str, *, no_site: bool, no_package: bool, json_mode: bool) -> int:
    resolved_py = _resolve_python(python_exe)
    if resolved_py is None:
        _emit(f"ANDON: no interpreter at {python_exe}", json_mode=json_mode)
        _emit("Pass --python <path> or create and populate .venv first:", json_mode=json_mode)
        if os.name == "nt":
            _emit("  py -3 -m venv .venv", json_mode=json_mode)
            _emit('  .\\.venv\\Scripts\\python.exe -m pip install -e ".[dev,media]"', json_mode=json_mode)
        else:
            _emit("  python3 -m venv .venv", json_mode=json_mode)
            _emit('  ./.venv/bin/python -m pip install -e ".[dev,media]"', json_mode=json_mode)
        return 2
    quoted_py = _quote_cmd_path(resolved_py)
    ok_pytest, missing_pytest = _check_python_modules(resolved_py, ("pytest",))
    if not ok_pytest:
        _emit(
            f"ANDON: pytest is not installed in {resolved_py}",
            json_mode=json_mode,
        )
        _emit(
            f"  missing: {', '.join(missing_pytest)}",
            json_mode=json_mode,
        )
        _emit(
            "Install dev dependencies with:",
            json_mode=json_mode,
        )
        _emit(
            f'  {quoted_py} -m pip install -e ".[dev,media]"',
            json_mode=json_mode,
        )
        return 2
    if not no_package:
        ok_pkg, missing_pkg = _check_python_modules(resolved_py, ("venv", "pip"))
        if not ok_pkg:
            _emit(
                f"ANDON: packaging prerequisites missing in {resolved_py}:",
                json_mode=json_mode,
            )
            _emit(
                f"  missing: {', '.join(missing_pkg)}",
                json_mode=json_mode,
            )
            _emit(
                "Ensure venv/pip are available or pass --no-package:",
                json_mode=json_mode,
            )
            _emit(
                f"  {quoted_py} -m ensurepip --upgrade",
                json_mode=json_mode,
            )
            return 2
    needed: list[str] = []
    if not no_package or not no_site:
        needed.extend(["node", "npm"])
    absent = [tool for tool in sorted(set(needed)) if _resolve_tool(tool) is None]
    if absent:
        _emit(f"ANDON: not on PATH: {', '.join(absent)}", json_mode=json_mode)
        _emit(
            "Install Node.js/npm or skip those legs with both",
            json_mode=json_mode,
        )
        _emit(
            "  --no-package and --no-site.",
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
    del npm_dir
    with tarfile.open(tarball, "r:gz") as tf:
        members = [
            m.name.replace("\\", "/").removeprefix("./")
            for m in tf.getmembers()
            if m.isfile()
        ]
    if len(members) != _EXPECTED_NPM_FILES:
        return False, f"expected {_EXPECTED_NPM_FILES} files in npm tarball, got {len(members)}: {members}"
    member_set = set(members)
    if member_set != _EXPECTED_NPM_MEMBER_NAMES:
        missing = sorted(_EXPECTED_NPM_MEMBER_NAMES - member_set)
        extra = sorted(member_set - _EXPECTED_NPM_MEMBER_NAMES)
        return (
            False,
            f"npm tarball filenames mismatch (missing={missing}, extra={extra}, got={sorted(members)})",
        )
    return True, ""


def _parse_json_stdout(label: str, raw_stdout: str) -> tuple[bool, str]:
    cleaned = raw_stdout.strip()
    if not cleaned:
        return False, f"{label} produced empty stdout"
    try:
        json.loads(cleaned)
    except json.JSONDecodeError as exc:
        first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
        preview = first_line[:117] + "..." if len(first_line) > 120 else first_line
        return False, f"{label} returned invalid JSON: {exc} (first line: {preview})"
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
        _emit("  [tests] pip install pip-audit", json_mode=json_mode)
        with _cmd_timeout(_DEFAULT_CMD_TIMEOUT):
            rc, _ = _run_cmd(
                [python_exe, "-m", "pip", "install", "pip-audit>=2.7,<3"],
                json_mode=json_mode,
            )
            if rc != 0:
                return rc, "pip install pip-audit failed"
            _emit("  [tests] pip-audit", json_mode=json_mode)
            rc, _ = _run_cmd(
                [python_exe, "-m", "pip_audit", "--progress-spinner", "off"],
                json_mode=json_mode,
            )
            if rc != 0:
                return rc, "pip-audit reported vulnerabilities"
    cmd = [python_exe, "-m", "pytest", str(REPO / "tests"), "-q"]
    if filter_expr:
        cmd.extend(["-k", filter_expr])
    _emit("  [tests] pytest tests -q" + (f" -k {filter_expr}" if filter_expr else ""), json_mode=json_mode)
    with _cmd_timeout(_DEFAULT_TEST_TIMEOUT):
        rc, out = _run_cmd(cmd, json_mode=json_mode)
    state["plain_passed"] = _parse_pass_count(out)
    if rc != 0:
        return rc, f"pytest exited {rc}"
    if state["plain_passed"] is None:
        return 1, "could not parse pytest pass count from plain test output"
    return 0, ""


def _leg_tests_optimized(
    python_exe: str,
    *,
    filter_expr: str,
    fast_opt: bool,
    json_mode: bool,
    state: dict[str, int | None],
) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONOPTIMIZE"] = "1"
    if fast_opt:
        targets = [str(REPO / rel) for rel in _FAST_OPT_TESTS]
        label = f"  [tests -O] fast-opt ({len(_FAST_OPT_TESTS)} marker files)"
    else:
        targets = [str(REPO / "tests")]
        label = "  [tests -O] python -O -m pytest tests -q"
    cmd = [python_exe, "-O", "-m", "pytest", *targets, "-q"]
    if filter_expr:
        cmd.extend(["-k", filter_expr])
        label += f" -k {filter_expr}"
    _emit(label, json_mode=json_mode)
    with _cmd_timeout(_DEFAULT_TEST_TIMEOUT):
        rc, out = _run_cmd(cmd, env=env, json_mode=json_mode)
    opt_passed = _parse_pass_count(out)
    state["opt_passed"] = opt_passed
    if rc != 0:
        return rc, f"pytest -O exited {rc}"
    if fast_opt:
        if opt_passed is None or opt_passed < 1:
            return 1, f"-O fast-opt pass count unavailable: opt={opt_passed}"
        return 0, ""
    plain_passed = state.get("plain_passed")
    if plain_passed is None or opt_passed is None:
        return 1, f"-O pass count parity unavailable: plain={plain_passed}, opt={opt_passed}"
    if opt_passed != plain_passed:
        return 1, f"-O pass count mismatch: plain={plain_passed}, opt={opt_passed}"
    return 0, ""


def _leg_package(python_exe: str, *, json_mode: bool) -> tuple[int, str]:
    global _LAST_SBOM_COMPONENTS
    _LAST_SBOM_COMPONENTS = None
    # Intentional CalVer-year ceiling on `trove-classifiers>=2026.6.1.19,<2027` (shared
    # verbatim with `.github/actions/clean-room/action.yml`, `verify.ps1`, and pinned by
    # `tests/test_verify_script.py`). Jan 2027 rollover procedure: bump all four files
    # together and execute `release.yml` rehearsal (`workflow_dispatch -f rehearse=true`)
    # so the pinned copies and rehearsal receipt roll forward atomically.
    pins_ok, unsat_pins = _package_pins_satisfied(python_exe, _PACKAGE_TOOL_PINS)
    if pins_ok:
        _emit(
            "  [pkg 1/20] build/twine/trove-classifiers already satisfy pins",
            json_mode=json_mode,
        )
        _emit("    (skipping pip install)", json_mode=json_mode)
    else:
        _emit(
            f"  [pkg 1/20] pip install build/twine/trove-classifiers (unsatisfied: {', '.join(unsat_pins)})",
            json_mode=json_mode,
        )
        rc, _, err = _run_cmd_split(
            [python_exe, "-m", "pip", "install", *_PACKAGE_TOOL_PINS],
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "pip install build/twine/trove-classifiers failed"

    dist_dir = REPO / "dist"
    if dist_dir.exists() and not dist_dir.is_dir():
        return 1, f"{dist_dir} exists and is not a directory -- remove it and re-run"
    if dist_dir.exists():
        clear_errors: list[str] = []
        for entry in list(dist_dir.iterdir()):
            try:
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            except OSError as exc:
                clear_errors.append(f"{entry.name}: {exc}")
        leftovers = list(dist_dir.iterdir())
        if leftovers:
            names = ", ".join(p.name for p in leftovers)
            detail = f"dist/ could not be cleared ({names})"
            if clear_errors:
                detail += f"; errors: {'; '.join(clear_errors)}"
            detail += " -- close open handles or remove stale artifacts and re-run"
            return 1, detail

    dist_name, version = _read_dist_meta(REPO)
    _emit("  [pkg 2/20] python -m build", json_mode=json_mode)
    rc, _, err = _run_cmd_split(
        [python_exe, "-m", "build"],
        json_mode=json_mode,
        timeout=_DEFAULT_CMD_TIMEOUT,
    )
    if rc != 0:
        return rc, err or "python -m build failed"

    wheel = dist_dir / f"{dist_name}-{version}-py3-none-any.whl"
    sdist = dist_dir / f"{dist_name}-{version}.tar.gz"
    for expected in (wheel, sdist):
        if not expected.is_file():
            return 1, f"build produced no {expected.name}"

    _emit("  [pkg 3/20] twine check", json_mode=json_mode)
    rc, _, err = _run_cmd_split(
        [python_exe, "-m", "twine", "check", str(wheel), str(sdist)],
        json_mode=json_mode,
        timeout=_DEFAULT_CMD_TIMEOUT,
    )
    if rc != 0:
        return rc, err or "twine check failed"

    classifier_gate = REPO / ".github" / "actions" / "clean-room" / "classifier_gate.py"
    if not classifier_gate.is_file():
        return 1, f"missing classifier gate script at {classifier_gate}"
    probe_script = REPO / ".github" / "actions" / "clean-room" / "lazy_import_probe.py"
    if not probe_script.is_file():
        return 1, f"missing lazy-import probe script at {probe_script}"
    sbom_script = REPO / ".github" / "actions" / "clean-room" / "sbom_emit.py"
    if not sbom_script.is_file():
        return 1, f"missing SBOM emitter script at {sbom_script}"

    _emit("  [pkg 4/20] classifier_gate.py", json_mode=json_mode)
    rc, _, err = _run_cmd_split(
        [python_exe, str(classifier_gate), str(dist_dir)],
        json_mode=json_mode,
        timeout=_DEFAULT_CMD_TIMEOUT,
    )
    if rc != 0:
        return rc, err or "classifier_gate.py failed"

    with tempfile.TemporaryDirectory(prefix="armature-verify-sdist-") as tmp_sdist:
        sdist_venv = Path(tmp_sdist) / "venv"
        _emit("  [pkg 5/20] create sdist clean-room venv", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [python_exe, "-m", "venv", str(sdist_venv)],
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "failed to create sdist clean-room venv"
        sdist_py = _venv_bin(sdist_venv, "python")
        sdist_cli = _venv_bin(sdist_venv, "armature")
        _emit("  [pkg 6/20] sdist pip install --no-deps", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [str(sdist_py), "-m", "pip", "install", "--no-deps", str(sdist)],
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "sdist clean-room install failed"
        _emit("  [pkg 7/20] sdist pip freeze", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [str(sdist_py), "-m", "pip", "freeze"],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "sdist pip freeze failed"
        if not sdist_cli.is_file():
            return 1, f"sdist install provides no armature command at {sdist_cli}"
        _emit("  [pkg 8/20] sdist armature modules --json", json_mode=json_mode)
        rc, stdout_text, err = _run_cmd_split(
            [str(sdist_cli), "modules", "--json"],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "sdist armature modules --json failed"
        ok, parse_err = _parse_json_stdout("sdist armature modules --json", stdout_text)
        if not ok:
            return 1, parse_err

    with tempfile.TemporaryDirectory(prefix="armature-verify-wheel-") as tmp_wheel:
        wheel_venv = Path(tmp_wheel) / "venv"
        _emit("  [pkg 9/20] create wheel clean-room venv", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [python_exe, "-m", "venv", str(wheel_venv)],
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "failed to create wheel clean-room venv"
        wheel_py = _venv_bin(wheel_venv, "python")
        wheel_cli = _venv_bin(wheel_venv, "armature")
        _emit("  [pkg 10/20] wheel pip install", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [str(wheel_py), "-m", "pip", "install", str(wheel)],
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "wheel clean-room install failed"
        _emit("  [pkg 11/20] wheel pip freeze", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [str(wheel_py), "-m", "pip", "freeze"],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "wheel pip freeze failed"
        if not wheel_cli.is_file():
            return 1, f"wheel install provides no armature command at {wheel_cli}"
        _emit("  [pkg 12/20] wheel armature check --json", json_mode=json_mode)
        rc, stdout_text, err = _run_cmd_split(
            [str(wheel_cli), "check", "--json"],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "wheel armature check --json failed"
        ok, parse_err = _parse_json_stdout("wheel armature check --json", stdout_text)
        if not ok:
            return 1, parse_err
        _emit("  [pkg 13/20] wheel armature modules --json", json_mode=json_mode)
        rc, stdout_text, err = _run_cmd_split(
            [str(wheel_cli), "modules", "--json"],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "wheel armature modules --json failed"
        ok, parse_err = _parse_json_stdout("wheel armature modules --json", stdout_text)
        if not ok:
            return 1, parse_err
        _emit("  [pkg 14/20] wheel lazy_import_probe.py", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [str(wheel_py), str(probe_script)],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "lazy_import_probe.py failed in wheel clean room"
        # CycloneDX SBOM emitted to temp dir (never dist/) matching clean-room/action.yml.
        sbom_path = Path(tmp_wheel) / f"{dist_name}-{version}.cdx.json"
        _emit("  [pkg 15/20] wheel sbom_emit.py", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [
                python_exe,
                str(sbom_script),
                str(wheel_py),
                str(sbom_path),
                "--name",
                dist_name,
                "--version",
                version,
            ],
            json_mode=json_mode,
            timeout=_DEFAULT_PROBE_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "sbom_emit.py failed in wheel clean room"
        if not sbom_path.is_file():
            return 1, f"sbom_emit.py wrote no SBOM at {sbom_path}"
        try:
            bom = json.loads(sbom_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return 1, f"sbom_emit.py wrote invalid JSON: {exc}"
        root_comp = (bom.get("metadata") or {}).get("component") or {}
        comps = bom.get("components")
        if bom.get("bomFormat") != "CycloneDX":
            return 1, f"SBOM bomFormat mismatch: {bom.get('bomFormat')!r}"
        if root_comp.get("name") != dist_name or root_comp.get("version") != version:
            return (
                1,
                f"SBOM root component mismatch: {root_comp.get('name')}=={root_comp.get('version')}",
            )
        if not isinstance(comps, list) or len(comps) < 1:
            return 1, "SBOM components list is empty"
        _LAST_SBOM_COMPONENTS = len(comps)

    npm_bin = _resolve_tool("npm")
    if npm_bin is None:
        return 1, "npm executable not found on PATH"
    npm_dir = REPO / "npm"
    npm_pkg = json.loads((npm_dir / "package.json").read_text(encoding="utf-8"))
    expected_npm_version = str(npm_pkg["version"])
    _emit("  [pkg 16/20] npm test (npm/)", json_mode=json_mode)
    rc, _, err = _run_cmd_split(
        [npm_bin, "test"],
        cwd=npm_dir,
        json_mode=json_mode,
        timeout=_DEFAULT_CMD_TIMEOUT,
    )
    if rc != 0:
        return rc, err or "npm test failed in npm/"

    with tempfile.TemporaryDirectory(prefix="armature-verify-npm-") as tmp_npm:
        _emit("  [pkg 17/20] npm pack", json_mode=json_mode)
        rc, _, err = _run_cmd_split(
            [npm_bin, "pack", "--pack-destination", tmp_npm],
            cwd=npm_dir,
            json_mode=json_mode,
            timeout=_DEFAULT_CMD_TIMEOUT,
        )
        if rc != 0:
            return rc, err or "npm pack failed in npm/"
        tarballs = sorted(Path(tmp_npm).glob("*.tgz"))
        if len(tarballs) != 1:
            return 1, f"expected 1 npm tarball, got {[p.name for p in tarballs]}"
        tarball = tarballs[0]
        ok, err = _check_npm_tarball(npm_dir, tarball)
        if not ok:
            return 1, err
        with tempfile.TemporaryDirectory(prefix="armature-verify-npmroom-") as tmp_npmroom:
            npmroom = Path(tmp_npmroom)
            _emit("  [pkg 18/20] npm install packed tarball", json_mode=json_mode)
            rc, _, err = _run_cmd_split(
                [npm_bin, "install", "--prefix", str(npmroom), str(tarball)],
                cwd=npm_dir,
                json_mode=json_mode,
                timeout=_DEFAULT_CMD_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "npm install of packed tarball failed"
            shim_name = "armature.cmd" if os.name == "nt" else "armature"
            shim = npmroom / "node_modules" / ".bin" / shim_name
            if not shim.is_file():
                return 1, f"installed npm tarball provides no armature shim at {shim}"
            _emit("  [pkg 19/20] npm shim --node-selftest", json_mode=json_mode)
            rc, _, err = _run_cmd_split(
                [str(shim), "--node-selftest"],
                cwd=npmroom,
                json_mode=json_mode,
                timeout=_DEFAULT_PROBE_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "installed npm shim --node-selftest failed"
            shim_env = dict(os.environ)
            shim_env["ARMATURE_PYTHON"] = python_exe
            _emit(
                "  [pkg 20/20] npm shim --version, check, launcher flags",
                json_mode=json_mode,
            )
            rc, _, err = _run_cmd_split(
                [str(shim), "--version"],
                cwd=npmroom,
                env=shim_env,
                json_mode=json_mode,
                timeout=_DEFAULT_PROBE_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "installed npm shim --version failed"
            rc, _, err = _run_cmd_split(
                [str(shim), "check"],
                cwd=npmroom,
                env=shim_env,
                json_mode=json_mode,
                timeout=_DEFAULT_PROBE_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "installed npm shim check failed"
            rc, lj_out, err = _run_cmd_split(
                [str(shim), "--launcher-json"],
                cwd=npmroom,
                env=shim_env,
                json_mode=json_mode,
                timeout=_DEFAULT_PROBE_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "installed npm shim --launcher-json failed"
            try:
                lj = json.loads(lj_out.strip())
            except json.JSONDecodeError as exc:
                return 1, f"installed npm shim --launcher-json invalid JSON: {exc}"
            if lj.get("resolved") is not True:
                return 1, f"installed npm shim --launcher-json resolved={lj.get('resolved')!r}"
            if lj.get("launcher_version") != expected_npm_version:
                return (
                    1,
                    f"npm shim launcher_version={lj.get('launcher_version')!r} != {expected_npm_version!r}",
                )
            rc, lh_out, err = _run_cmd_split(
                [str(shim), "--launcher-help"],
                cwd=npmroom,
                env=shim_env,
                json_mode=json_mode,
                timeout=_DEFAULT_PROBE_TIMEOUT,
            )
            if rc != 0:
                return rc, err or "installed npm shim --launcher-help failed"
            if "armature" not in lh_out.lower():
                return 1, "installed npm shim --launcher-help produced unexpected output"
    return 0, ""


def _leg_site(*, json_mode: bool) -> tuple[int, str]:
    npm_bin = _resolve_tool("npm")
    if npm_bin is None:
        return 1, "npm executable not found on PATH"
    site_dir = REPO / "site"
    with _cmd_timeout(_DEFAULT_SITE_TIMEOUT):
        _emit("  [site 1/3] npm audit --package-lock-only --audit-level=high", json_mode=json_mode)
        rc, _ = _run_cmd(
            [npm_bin, "audit", "--package-lock-only", "--audit-level=high"],
            cwd=site_dir,
            json_mode=json_mode,
        )
        if rc != 0:
            return rc, "site npm audit failed"
        _emit("  [site 2/3] npm ci", json_mode=json_mode)
        rc, _ = _run_cmd([npm_bin, "ci"], cwd=site_dir, json_mode=json_mode)
        if rc != 0:
            return rc, "site npm ci failed"
        _emit("  [site 3/3] npm run build", json_mode=json_mode)
        rc, _ = _run_cmd([npm_bin, "run", "build"], cwd=site_dir, json_mode=json_mode)
        if rc != 0:
            return rc, "site npm run build failed"
    return 0, ""


def _probe_version(cmd: list[str], pattern: str) -> str:
    try:
        rc, stdout_text, stderr_text = _run_cmd_split(
            cmd,
            timeout=_DEFAULT_PROBE_TIMEOUT,
            echo=False,
        )
    except OSError:
        return "(version unreadable)"
    if rc != 0:
        return "(version unreadable)"
    combined = (stdout_text or stderr_text).strip()
    match = re.search(pattern, combined)
    return match.group(0) if match else "(version unreadable)"


def _first_err_line(stderr_text: str) -> str:
    for ln in stderr_text.splitlines():
        stripped = ln.strip()
        if stripped:
            return stripped[:120]
    return ""


def _collect_pinned_report(python_exe: str) -> list[str]:
    ci_yml = REPO / ".github" / "workflows" / "ci.yml"
    if not ci_yml.is_file():
        return [f"(unreadable: missing {ci_yml.name})"]
    probe = (
        "import io, re, sys\n"
        "from importlib.metadata import PackageNotFoundError, version\n"
        "ci = io.open(sys.argv[1], encoding='utf-8').read()\n"
        "spec_re = re.compile(r'([A-Za-z0-9][A-Za-z0-9._-]*)((?:==|>=|<=|~=|<|>)[0-9][A-Za-z0-9._<>,!=]*)')\n"
        "pins = []\n"
        "for line in ci.splitlines():\n"
        "    if '-m pip' not in line or line.strip().startswith('#'):\n"
        "        continue\n"
        "    for name, spec in spec_re.findall(line):\n"
        "        if (name, spec) not in pins:\n"
        "            pins.append((name, spec))\n"
        "for req in sys.argv[2:]:\n"
        "    for name, spec in spec_re.findall(req):\n"
        "        if (name, spec) not in pins:\n"
        "            pins.append((name, spec))\n"
        "for name, spec in pins:\n"
        "    try:\n"
        "        got = version(name)\n"
        "    except PackageNotFoundError:\n"
        "        got = '(absent)'\n"
        "    print('%s%s -> %s' % (name, spec, got))\n"
        "print(\"setuptools -> (resolves inside build's isolated env; not on this venv)\")\n"
        "try:\n"
        "    import cv2\n"
        "    provider = '(no distribution claims cv2)'\n"
        "    for dist in ('opencv-python-headless', 'opencv-python', 'opencv-contrib-python', 'opencv-contrib-python-headless'):\n"
        "        try:\n"
        "            provider = '%s %s' % (dist, version(dist))\n"
        "            break\n"
        "        except PackageNotFoundError:\n"
        "            continue\n"
        "    print('cv2 %s is provided by %s' % (cv2.__version__, provider))\n"
        "except Exception as exc:\n"
        "    print('cv2 could not be imported: %s' % exc)\n"
    )
    try:
        rc, stdout_text, stderr_text = _run_cmd_split(
            [python_exe, "-c", probe, str(ci_yml), *_PACKAGE_TOOL_PINS],
            timeout=_DEFAULT_PROBE_TIMEOUT,
            echo=False,
        )
    except OSError as exc:
        return [f"(unreadable: {type(exc).__name__}: {exc})"]
    if rc != 0:
        detail = _first_err_line(stderr_text)
        return [f"(unreadable: rc={rc}{': ' + detail if detail else ''})"]
    lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
    return lines or ["(unreadable: empty output)"]


def _collect_font_report(python_exe: str) -> list[str]:
    sheet_fonts = REPO / ".github" / "actions" / "sheet-fonts" / "action.yml"
    compose_py = REPO / "tools" / "sheet_compose.py"
    missing = [p.name for p in (sheet_fonts, compose_py) if not p.is_file()]
    if missing:
        return [f"(unreadable: missing {', '.join(missing)})"]
    probe = (
        "import io, os, re, sys\n"
        "action, compose = sys.argv[1], sys.argv[2]\n"
        "ci_faces = []\n"
        "if os.path.isfile(action):\n"
        "    text = io.open(action, encoding='utf-8').read()\n"
        "    m = re.search(r'FACES=\"([^\"]+)\"', text)\n"
        "    if m:\n"
        "        ci_faces = m.group(1).split()\n"
        "print('CI (.github/actions/sheet-fonts) installs: %s' % (', '.join(ci_faces) if ci_faces else '(unreadable)'))\n"
        "tools = os.path.dirname(compose)\n"
        "if tools and tools not in sys.path:\n"
        "    sys.path.insert(0, tools)\n"
        "try:\n"
        "    from sheet_compose import FONT_ALIASES, font_search_paths, resolve_font_path\n"
        "except Exception as exc:\n"
        "    print('rig FONT_ALIASES: (unreadable: %s)' % exc)\n"
        "    sys.exit(0)\n"
        "print('rig font search paths: %s' % font_search_paths())\n"
        "for requested, aliases in FONT_ALIASES.items():\n"
        "    try:\n"
        "        path = resolve_font_path(requested)\n"
        "        print('rig %s -> %s (aliases %s)' % (requested, path, ', '.join(aliases)))\n"
        "    except Exception:\n"
        "        print('rig %s -> (unresolved) (aliases %s)' % (requested, ', '.join(aliases)))\n"
    )
    try:
        rc, stdout_text, stderr_text = _run_cmd_split(
            [python_exe, "-c", probe, str(sheet_fonts), str(compose_py)],
            timeout=_DEFAULT_PROBE_TIMEOUT,
            echo=False,
        )
    except OSError as exc:
        return [f"(unreadable: {type(exc).__name__}: {exc})"]
    if rc != 0:
        detail = _first_err_line(stderr_text)
        return [f"(unreadable: rc={rc}{': ' + detail if detail else ''})"]
    lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
    return lines or ["(unreadable: empty output)"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cross-platform pre-PR verifier mirroring verify.ps1 and ci.yml.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exit codes:\n"
            "  0  PASS or PASS_PARTIAL (all selected legs passed)\n"
            "  1  REFUSED (one or more legs failed)\n"
            "  2  ANDON (preflight prerequisite missing)\n"
            "\n"
            "Examples:\n"
            "  python verify.py\n"
            "  python verify.py --pip-audit\n"
            "  python verify.py --no-site --no-package --filter test_verify_py\n"
            "  python verify.py --json\n"
            "\n"
            "Note:\n"
            "  Local verification does not exercise release.yml's tag/ref equality,\n"
            "  repository visibility, or pre-release gates. Rehearse before tagging:\n"
            "  gh workflow run release.yml --ref <tag-carrying-actions> -f rehearse=true\n"
        ),
    )
    parser.add_argument("--no-site", action="store_true", help="Skip the site/ build leg.")
    parser.add_argument("--no-package", action="store_true", help="Skip wheel/sdist/npm packaging leg.")
    parser.add_argument(
        "--pip-audit",
        action="store_true",
        help="Run pip-audit at the start of the tests leg.",
    )
    parser.add_argument(
        "--fast-opt",
        action="store_true",
        help="Run only CI's 19 -O marker files under python -O (PASS_PARTIAL).",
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
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"
    nonce = os.urandom(3).hex()
    receipt_dir = REPO / "outputs" / "verify"
    receipt_path = receipt_dir / f"verify-{stamp}-{nonce}.json"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(receipt, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=".verify-",
        suffix=".tmp",
        dir=str(receipt_dir),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, receipt_path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return str(receipt_path)


def main(argv: list[str] | None = None) -> int:
    global _LAST_SBOM_COMPONENTS
    args = _build_parser().parse_args(argv)
    filter_expr = args.filter.strip()
    has_filter = bool(filter_expr)
    fast_opt = bool(args.fast_opt)
    json_mode = bool(args.json)
    raw_python = args.python.strip() or _default_python()
    _LAST_SBOM_COMPONENTS = None

    pre = _preflight(
        raw_python,
        no_site=bool(args.no_site),
        no_package=bool(args.no_package),
        json_mode=json_mode,
    )
    if pre != 0:
        return pre
    python_exe = _resolve_python(raw_python)
    if python_exe is None:
        _emit(f"ANDON: no interpreter at {raw_python}", json_mode=json_mode)
        return 2

    started_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state: dict[str, int | None] = {"plain_passed": None, "opt_passed": None}
    legs: list[dict[str, object]] = []
    skipped_legs: list[tuple[str, str]] = []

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
                fast_opt=fast_opt,
                json_mode=json_mode,
                state=state,
            ),
            json_mode=json_mode,
        )
    )

    if args.no_package:
        _emit("-------- package build -- SKIPPED (--no-package)", json_mode=json_mode)
        skipped_legs.append(
            ("package build (wheel+sdist+twine+clean installs)", "--no-package")
        )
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
        skipped_legs.append(("site build (audit+ci+build)", "--no-site"))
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
    elif args.no_site or args.no_package or has_filter or fast_opt:
        overall = "PASS_PARTIAL"
    else:
        overall = "PASS"

    py_ver = _probe_version([python_exe, "--version"], r"^Python\s+\S+")
    interpreter_report = (
        f"{python_exe} -- {py_ver}" if py_ver != "(version unreadable)" else f"{python_exe} (version unreadable)"
    )
    if args.no_package and args.no_site:
        node_report = "not exercised (--no-package and --no-site)"
        npm_report = "not exercised (--no-package and --no-site)"
    else:
        node_bin = _resolve_tool("node")
        npm_bin = _resolve_tool("npm")
        node_report = _probe_version([node_bin, "--version"], r"^v\d+\.\d+\.\d+") if node_bin else "(version unreadable)"
        npm_report = _probe_version([npm_bin, "--version"], r"^\d+\.\d+\.\d+") if npm_bin else "(version unreadable)"
    pinned_report = _collect_pinned_report(python_exe)
    font_report = _collect_font_report(python_exe)

    receipt: dict[str, object] = {
        "started_utc": started_utc,
        "finished_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": platform.platform(),
        "flags": {
            "no_site": bool(args.no_site),
            "no_package": bool(args.no_package),
            "pip_audit": bool(args.pip_audit),
            "fast_opt": fast_opt,
            "filter": filter_expr,
            "json": json_mode,
        },
        "plain_passed": state["plain_passed"],
        "opt_passed": state["opt_passed"],
        "sbom_components": _LAST_SBOM_COMPONENTS,
        "interpreter": interpreter_report,
        "node": node_report,
        "npm": npm_report,
        "pinned": pinned_report,
        "fonts": font_report,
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
    _emit("======== verify", json_mode=json_mode)
    _emit(f"  interpreter: {interpreter_report}", json_mode=json_mode)
    _emit(f"  node:        {node_report}", json_mode=json_mode)
    _emit(f"  npm:         {npm_report}", json_mode=json_mode)
    _emit(
        "  pinned dependencies (ci.yml + leg-3 toolchain, bounded specifiers,",
        json_mode=json_mode,
    )
    _emit("    resolved on this venv):", json_mode=json_mode)
    for line in pinned_report:
        _emit(f"    {line}", json_mode=json_mode)
    _emit("  fonts (rig vs CI):", json_mode=json_mode)
    for line in font_report:
        _emit(f"    {line}", json_mode=json_mode)
    _emit(
        "  (the legs and their order are ci.yml's;",
        json_mode=json_mode,
    )
    _emit(
        "    the runtimes are this rig's venv and PATH)",
        json_mode=json_mode,
    )
    _emit("  release gates: NOT exercised here", json_mode=json_mode)
    _emit(
        "    (tag/ref, visibility, pre-release -- release.yml only)",
        json_mode=json_mode,
    )
    _emit("    rehearse: gh workflow run release.yml", json_mode=json_mode)
    _emit(
        "      --ref <tag-carrying-actions> -f rehearse=true",
        json_mode=json_mode,
    )
    if args.pip_audit:
        _emit("  python dep audit (pip-audit): exercised in tests leg", json_mode=json_mode)
        _emit("    (--pip-audit; same pin as ci.yml / release.yml)", json_mode=json_mode)
    else:
        _emit("  python dep audit (pip-audit): NOT exercised here", json_mode=json_mode)
        _emit(
            "    (pass --pip-audit; ci.yml / release.yml always run it)",
            json_mode=json_mode,
        )
    if has_filter:
        _emit(
            f"  pytest filter: --filter {filter_expr} (PASS_PARTIAL -- not full suite)",
            json_mode=json_mode,
        )
    if fast_opt:
        _emit(
            f"  opt mode: --fast-opt ({len(_FAST_OPT_TESTS)} marker files; PASS_PARTIAL)",
            json_mode=json_mode,
        )
    _emit("", json_mode=json_mode)
    for leg in legs:
        _emit(
            f"  {str(leg['Leg']):<52} {float(leg['Seconds']):>6.1f}s  {leg['Outcome']}",
            json_mode=json_mode,
        )
        if leg["Detail"]:
            _emit(f"    {leg['Detail']}", json_mode=json_mode)
    for leg_name, reason in skipped_legs:
        _emit(
            f"  {leg_name:<52} {'-':>7}  SKIPPED ({reason})",
            json_mode=json_mode,
        )
    _emit(f"receipt: {receipt_path}", json_mode=json_mode)

    if failed:
        _emit(f"REFUSED -- {len(failed)} leg(s) failed.", json_mode=json_mode)
        return 1
    if overall == "PASS_PARTIAL":
        reasons: list[str] = []
        if has_filter:
            reasons.append(f"--filter {filter_expr}")
        if fast_opt:
            reasons.append("--fast-opt")
        if args.no_package:
            reasons.append("--no-package")
        if args.no_site:
            reasons.append("--no-site")
        _emit(
            f"PASS_PARTIAL ({', '.join(reasons)}) -- not a full verify.",
            json_mode=json_mode,
        )
        return 0
    _emit("All legs passed.", json_mode=json_mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
