"""ARMATURE_PYTHON is a pin, and a pin the launcher walks past is worse than no pin.

`candidates()` returned `[...pinned, "python", "py", "python3"]` and `locate()` kept walking
that list until something imported the toolkit. Measured on this rig: with the pin on an
interpreter that could NOT import `armature_core` and a different one first on PATH that
could, `armature --version` printed `armature-studio 0.3.0` and exited 0 -- byte-identical to
the control run with the variable unset. The launcher's own failure message tells the user to
point at a specific interpreter with this variable, so the user gets the OTHER install's
version and behaviour with nothing on screen saying so: the repo's "success while doing
something else" class, in the one file whose entire job is choosing an interpreter.

`npm test` (`--node-selftest`) is the launcher's only coverage in CI and needs no Python, so
the substitution is asserted there too and driven from here.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import REPO

LAUNCHER = os.path.join(REPO, "npm", "bin", "armature.mjs")
NODE = shutil.which("node")
requires_node = pytest.mark.skipif(
    NODE is None,
    reason="the launcher is node; none on PATH — install node or put it on PATH")

def _launch(args, **env):
    return subprocess.run(
        [NODE, LAUNCHER, *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        timeout=30,
    )


@requires_node
def test_the_pin_substitutes_for_the_search_order_rather_than_joining_it(tmp_path):
    """ARMATURE_PYTHON is a pin, and a pin the code walks past is worse than no pin.

    `candidates()` returned `[...pinned, "python", "py", "python3"]` and `locate()` kept
    walking until something imported the toolkit. Measured on this rig: with the pin on an
    interpreter that could not import `armature_core` and a different one first on PATH that
    could, `armature --version` printed the version and exited 0 -- byte-identical to the run
    with the variable unset. The launcher's own failure message tells the user to pin an
    interpreter with this variable, so honouring it is the difference between a pin and a
    decoration: the user gets the OTHER install's version and behaviour, silently.
    """
    pinned = str(tmp_path / "no-such-interpreter")
    got = _launch(["--version"], ARMATURE_PYTHON=pinned)
    assert got.returncode == 127, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    assert pinned in got.stderr, (
        "the launcher failed without naming the interpreter it was pinned to, so the user "
        f"cannot tell the pin was even read:\n{got.stderr}"
    )


@requires_node
def test_the_selftest_covers_the_pin():
    """`npm test` is the launcher's only CI coverage; the pin has to be inside it."""
    got = _launch(["--node-selftest"])
    assert got.returncode == 0, got.stderr
    assert "ok" in got.stdout


@requires_node
def test_the_selftest_reports_the_pin_it_was_given(tmp_path):
    pinned = str(tmp_path / "pinned-python")
    got = _launch(["--node-selftest"], ARMATURE_PYTHON=pinned)
    assert got.returncode == 0, got.stderr
    assert pinned in got.stdout, (
        f"the selftest did not report the pin as the candidate list:\n{got.stdout}"
    )
    assert "python3" not in got.stdout, (
        f"the pin was joined to the PATH walk instead of replacing it:\n{got.stdout}"
    )


# -- the diagnosis after the probe succeeded ----------------------------------------------
#
# `locate()` returns `{ exe, pre }` on success and `{ exe: null, pre: null, sawInterpreter }`
# on failure -- only the FAILURE shape carries `sawInterpreter`. The spawn-error handler hands
# the SUCCESS object to `fail()`, which branches on `found.sawInterpreter`: absent reads as
# false, so a user whose interpreter `locate()` had just probed successfully -- it imported
# `armature_core` -- is told "No Python interpreter was found on PATH." and to
# `pip install armature-studio`. Reinstalling the toolkit changes nothing, because the toolkit
# was never the problem: the branch fires when the SPAWN fails after a successful probe
# (EACCES/EPERM from an AV or policy hook, the interpreter renamed or unmounted between the
# two calls, EMFILE). The file's own comments name this exact misdiagnosis twice as the thing
# they exist to prevent.

HEAD_MARKER = "const argv = process.argv.slice(2);"


def launcher_head():
    """Everything above the module's first side effect, lifted verbatim.

    Nothing below the marker can be imported without running the launcher, so the functions
    under test are lifted rather than re-declared -- a copy written here would prove something
    about the copy.
    """
    with open(LAUNCHER, encoding="utf-8") as fh:
        source = fh.read()
    assert HEAD_MARKER in source, "the launcher no longer has the head this test lifts"
    return source[: source.index(HEAD_MARKER)]


def _drive_head(tmp_path, driver, **env):
    """Run `driver` with the launcher's real head in scope."""
    module = tmp_path / "head.mjs"
    module.write_text(launcher_head() + "\n" + driver, encoding="utf-8")
    return subprocess.run(
        [NODE, str(module)],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        timeout=30,
    )


def _real_success_shape_env(tmp_path):
    """Pin the launcher at an interpreter that CAN import the toolkit, so `locate()` succeeds.

    The shape under test is `locate()`'s own return value, never one fabricated here: the
    whole defect is that the success shape and the failure shape differ in a key `fail()`
    reads.
    """
    return {
        "ARMATURE_PYTHON": sys.executable,
        "PYTHONPATH": os.path.join(REPO, "tools"),
    }


@requires_node
def test_locate_reports_the_same_facts_on_success_as_on_failure(tmp_path):
    """`sawInterpreter` is absent from the success shape, and `fail()` reads it as false."""
    got = _drive_head(
        tmp_path,
        'const found = locate();\n'
        'process.stdout.write(JSON.stringify({ exe: found.exe, saw: found.sawInterpreter }));\n',
        **_real_success_shape_env(tmp_path),
    )
    assert got.returncode == 0, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    payload = json.loads(got.stdout)
    assert payload["exe"], (
        "the pinned interpreter could not import armature_core, so this test never reached "
        f"locate()'s success path: {got.stdout} {got.stderr}"
    )
    assert payload.get("saw") is True, (
        "locate() found an interpreter and returned an object that does not say so; any "
        f"caller reading `sawInterpreter` off it concludes PATH was empty: {payload}"
    )


@requires_node
def test_a_spawn_that_fails_after_a_successful_probe_does_not_blame_path(tmp_path):
    """The measured misdiagnosis: exit 127 and `pip install armature-studio`, on a good install.

    Driven with the object `locate()` actually returns on success, and the kind of error
    `child.on("error")` actually carries.
    """
    got = _drive_head(
        tmp_path,
        'const found = locate();\n'
        'if (!found.exe) { process.stderr.write("probe did not succeed"); process.exit(3); }\n'
        'const err = new Error("spawn EACCES"); err.code = "EACCES";\n'
        'fail(found, err);\n',
        **_real_success_shape_env(tmp_path),
    )
    assert got.returncode == 127, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    # Both of `fail()`'s "we never got an interpreter" phrasings are wrong here — the pinned
    # one and the unpinned one. locate() ran this interpreter and imported the toolkit with it.
    for lie in ("No Python interpreter was found on PATH", "which this shell could not run"):
        assert lie not in got.stderr, (
            "the launcher told a user whose interpreter it had just probed successfully — it "
            f"imported armature_core with it — that {lie!r}:\n{got.stderr}"
        )
    assert "EACCES" in got.stderr, (
        f"the failure does not carry the error that actually stopped the run:\n{got.stderr}"
    )
    assert sys.executable.replace("\\", "/") in got.stderr.replace("\\", "/"), (
        f"the failure does not name the interpreter it could not start:\n{got.stderr}"
    )


@requires_node
def test_the_not_found_message_still_fires_when_nothing_was_found(tmp_path):
    """The other half: a real empty-PATH failure must keep saying so.

    A fix that made every failure say "could not start" would trade one misdiagnosis for
    another.
    """
    got = _drive_head(
        tmp_path,
        'const found = locate();\n'
        'fail(found);\n',
        ARMATURE_PYTHON=str(tmp_path / "no-such-interpreter"),
    )
    assert got.returncode == 127, got.stdout + got.stderr
    assert "could not run" in got.stderr or "not importable" in got.stderr, got.stderr
    assert str(tmp_path / "no-such-interpreter") in got.stderr, got.stderr


# -- a killed child is not a crash (F-46fe7537) -------------------------------------------
#
# `child.on("exit", (code, signal) => process.exit(signal ? 1 : code ?? 0))` collapsed every
# signal death of the Python child into exit 1. The comment on the line above states the
# contract it keeps -- "inherit the child's exit code, so a gate that raises in Python still
# fails the shell that called this launcher" -- and that half worked. What was lost is the
# distinction the rest of this repo spends effort on: 2 is a refusal, 1 is a crash
# (`tests/test_packaging.py` pins that convention on the CPU tools), and a child killed by
# SIGKILL -- the realistic case being the OOM killer during a frame or GLB pass -- arrived at
# the caller as 1, byte-identical to an ordinary Python traceback. A wrapper that retries a
# crash and halts on a kill cannot tell them apart, so an OOM-killed run is retried into the
# same wall and nothing on the caller's side names the signal.
#
# 128 + N is the shell convention, and it is what a caller already knows how to read.

SIGNAL_MAP_MARKER = "function exitCodeFor("


@requires_node
def test_a_signal_death_is_reported_as_the_shell_convention_and_not_as_a_crash(tmp_path):
    """The mapping, driven through the launcher's own function rather than a copy of it."""
    got = _drive_head(
        tmp_path,
        'const out = {};\n'
        'for (const s of ["SIGKILL", "SIGTERM", "SIGINT"]) out[s] = exitCodeFor(null, s);\n'
        'out.clean = exitCodeFor(0, null);\n'
        'out.refusal = exitCodeFor(2, null);\n'
        'out.crash = exitCodeFor(1, null);\n'
        'out.no_code_at_all = exitCodeFor(null, null);\n'
        'process.stdout.write(JSON.stringify(out));\n',
    )
    assert got.returncode == 0, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    payload = json.loads(got.stdout)
    assert payload["SIGKILL"] == 137, payload
    assert payload["SIGTERM"] == 143, payload
    assert payload["SIGINT"] == 130, payload
    # The half that must NOT move: the launcher's stated contract is that the child's exit
    # code reaches the caller, and 2-is-a-refusal is what the CPU tools' convention rests on.
    assert payload["clean"] == 0 and payload["refusal"] == 2 and payload["crash"] == 1, payload
    assert payload["no_code_at_all"] == 0, payload
    assert payload["SIGKILL"] != payload["crash"], (
        "a killed child and a crashed one still arrive at the caller as the same number"
    )


@requires_node
def test_the_selftest_pins_the_signal_mapping_without_a_child():
    """`npm test` is the launcher's only coverage in CI, and it has no Python to kill.

    So the mapping is asserted there, the same way the ARMATURE_PYTHON pin is: a run that
    honours the convention and a run that collapses every signal into 1 are indistinguishable
    from outside unless something asserts the mapping itself.
    """
    got = _launch(["--node-selftest"])
    assert got.returncode == 0, got.stderr
    assert "SIGKILL=137" in got.stdout, (
        f"the selftest does not report the signal mapping it checks:\n{got.stdout}"
    )


@requires_node
def test_the_selftest_goes_red_on_the_collapsing_handler_this_launcher_had(tmp_path):
    """The mutation: the pre-fix expression, run through the real selftest.

    A selftest that passed on both shapes would be a check that cannot fail, and this is the
    only coverage the launcher has in CI.
    """
    with open(LAUNCHER, encoding="utf-8") as fh:
        source = fh.read()
    assert SIGNAL_MAP_MARKER in source, "the launcher no longer has the function this mutates"
    mutated = source.replace(
        "  const number = signal ? constants.signals[signal] : undefined;\n"
        "  if (signal) return number ? 128 + number : 1;\n",
        "  if (signal) return 1;\n",
        1,
    )
    assert mutated != source, "the mutation did not apply; the mapping was rewritten"
    scratch = tmp_path / "collapsed.mjs"
    scratch.write_text(mutated, encoding="utf-8")
    got = subprocess.run(
        [NODE, str(scratch), "--node-selftest"],
        cwd=REPO, capture_output=True, text=True, env={**os.environ},
        timeout=30,
    )
    assert got.returncode != 0, (
        "the selftest passed on a launcher that collapses every signal death into exit 1:\n"
        f"{got.stdout}\n{got.stderr}"
    )


needs_posix_signals = pytest.mark.skipif(
    os.name == "nt",
    reason="a process cannot terminate itself BY SIGNAL on Windows, so no child of this "
           "launcher can be made to die by one here; CI runs this leg on ubuntu",
)


@requires_node
@needs_posix_signals
def test_a_child_killed_by_a_signal_reaches_the_caller_as_that_signal(tmp_path):
    """End to end, through the real handler: a child that dies by SIGKILL, and the caller.

    The mapping test above drives the function; this drives the `child.on("exit")` path the
    function exists for, on a real spawned interpreter. The fake toolkit is what makes the
    probe succeed and gives `-m armature_core.cli` something to run.
    """
    fake = tmp_path / "site"
    package = fake / "armature_core"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "cli.py").write_text(
        "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n", encoding="utf-8"
    )
    got = _launch(
        ["anything"],
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=str(fake),
    )
    assert got.returncode == 137, (
        "a child killed by SIGKILL did not reach the caller as 128+9; a wrapper cannot tell "
        f"it from an ordinary traceback: exit {got.returncode}\n{got.stdout}\n{got.stderr}"
    )
    assert "SIGKILL" in got.stderr, (
        f"nothing on the caller's side names the signal that ended the run:\n{got.stderr}"
    )


@requires_node
def test_whitespace_armature_python_is_treated_as_unset(tmp_path):
    """F-3a8af355: whitespace-only ARMATURE_PYTHON must not act as a broken executable pin."""
    got = _drive_head(
        tmp_path,
        'process.stdout.write(JSON.stringify({ c: candidates() }));\n',
        ARMATURE_PYTHON="   \t  ",
    )
    assert got.returncode == 0, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    cands = json.loads(got.stdout)["c"]
    assert "   \t  " not in cands, cands
    assert len(cands) >= 2 and "python" in cands, cands

    # Also verify fail() does not claim ARMATURE_PYTHON is set to whitespace.
    got_fail = _drive_head(
        tmp_path,
        'fail({ exe: null, pre: null, sawInterpreter: false, reason: "not-found" });\n',
        ARMATURE_PYTHON="   ",
    )
    assert got_fail.returncode == 127
    assert "ARMATURE_PYTHON is set to" not in got_fail.stderr, got_fail.stderr
    assert "No Python interpreter was found on PATH" in got_fail.stderr, got_fail.stderr


@requires_node
def test_args_for_recognizes_py_exe_and_full_windows_paths(tmp_path):
    """F-8194c141: argsFor(exe) passes -3 for py, py.exe, and full paths ending in py(.exe)."""
    win_tools_py = "C" + ":\\tools\\py.exe"
    win_sys_py = "C" + ":\\Windows\\py.exe"
    got = _drive_head(
        tmp_path,
        "process.stdout.write(JSON.stringify({\n"
        '  bare: argsFor("py"),\n'
        '  exe: argsFor("py.exe"),\n'
        '  upper: argsFor("PY.EXE"),\n'
        f"  sys: argsFor({json.dumps(win_sys_py)}),\n"
        f"  tools: argsFor({json.dumps(win_tools_py)}),\n"
        '  python: argsFor("python"),\n'
        '  mypy: argsFor("/usr/bin/mypy"),\n'
        "}));\n",
    )
    assert got.returncode == 0, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    payload = json.loads(got.stdout)
    for key in ("bare", "exe", "upper", "sys", "tools"):
        assert payload[key] == ["-3"], (key, payload)
    assert payload["python"] == [], payload
    assert payload["mypy"] == [], payload


@requires_node
def test_broken_armature_python_pin_refuses_even_on_help(tmp_path):
    """F-ae058c7f: explicit broken ARMATURE_PYTHON must exit 127 on --help/-h, not exit 0."""
    missing = str(tmp_path / "no-such-python")
    for flag in ("--help", "-h"):
        got = _launch([flag], ARMATURE_PYTHON=missing)
        assert got.returncode == 127, f"{flag}: exit {got.returncode}\n{got.stdout}\n{got.stderr}"
        assert missing in got.stderr, got.stderr
        assert "Node launcher" not in got.stdout, got.stdout

    # With ARMATURE_PYTHON blank and no Python on PATH, --help still prints the launcher blurb.
    empty_path = tmp_path / "empty_bin"
    empty_path.mkdir()
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    env["PATH"] = str(empty_path)
    env["ARMATURE_PYTHON"] = "   "
    got_unpinned = subprocess.run(
        [NODE, LAUNCHER, "--help"],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert got_unpinned.returncode == 0, got_unpinned.stderr
    assert "Node launcher" in got_unpinned.stdout, got_unpinned.stdout


@requires_node
@needs_posix_signals
def test_launcher_forwards_sigterm_to_running_child(tmp_path):
    """F-31d0c908: SIGTERM sent to the launcher reaches the Python child and returns 143."""
    import signal

    fake = tmp_path / "site"
    package = fake / "armature_core"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "cli.py").write_text(
        "import sys, time\n"
        "sys.stdout.write('READY\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [NODE, LAUNCHER, "anything"],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "ARMATURE_PYTHON": sys.executable, "PYTHONPATH": str(fake)},
    )
    try:
        ready = proc.stdout.readline()
        assert ready.strip() == "READY", ready
        os.kill(proc.pid, signal.SIGTERM)
        _out, err = proc.communicate(timeout=10)
        assert proc.returncode == 143, f"exit {proc.returncode}, stderr:\n{err}"
        assert "SIGTERM" in err, err
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def _zero_exit_non_python(tmp_path):
    """Return an executable that ignores `-c ...` and exits 0 without printing the sentinel."""
    if os.name != "nt":
        stub = tmp_path / "zero_non_python.sh"
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)
        return str(stub)
    found = shutil.which("true")
    if found:
        return found
    git_exe = shutil.which("git")
    if git_exe:
        candidate = os.path.normpath(
            os.path.join(os.path.dirname(git_exe), "..", "usr", "bin", "true.exe")
        )
        if os.path.isfile(candidate):
            return candidate
    return None


@requires_node
def test_hung_interpreter_probe_times_out_and_stdin_is_ignored(tmp_path):
    """F-a05ab25d: a hung probe hits timeout (ETIMEDOUT) and stdin-reading binaries see EOF."""
    # First prove stdin is ignored in pythonVersion(): reading stdin returns EOF immediately.
    eof_site = tmp_path / "eof_site"
    eof_site.mkdir()
    (eof_site / "sitecustomize.py").write_text(
        "import sys\n"
        "if len(sys.argv) >= 2 and 'armature-python' in sys.argv[1]:\n"
        "    sys.stdin.read()\n",
        encoding="utf-8",
    )
    got_eof = _launch(
        ["--version"],
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=f"{eof_site}{os.pathsep}{os.path.join(REPO, 'tools')}",
    )
    assert got_eof.returncode == 0, f"stdout: {got_eof.stdout}\nstderr: {got_eof.stderr}"

    # Next drive the real default 10s timeout end-to-end with a sleeping sitecustomize hook.
    hang_site = tmp_path / "hang_site"
    hang_site.mkdir()
    (hang_site / "sitecustomize.py").write_text("import time; time.sleep(30)\n", encoding="utf-8")
    got_timeout = _launch(
        ["--version"],
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=str(hang_site),
    )
    assert got_timeout.returncode == 127, f"stdout: {got_timeout.stdout}\nstderr: {got_timeout.stderr}"
    assert "timed out" in got_timeout.stderr.lower(), got_timeout.stderr
    assert "which this shell could not run" not in got_timeout.stderr, got_timeout.stderr
    assert "pip install" not in got_timeout.stderr, got_timeout.stderr


@requires_node
def test_import_probe_timeout_and_signal_do_not_prescribe_pip_install(tmp_path):
    """F-a05ab25d: locate()/fail() distinguish ETIMEDOUT and signal/spawn errors on Question 2."""
    import_hang = tmp_path / "import_hang"
    pkg = import_hang / "armature_core"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("import time; time.sleep(30)\n", encoding="utf-8")
    got_imp = _drive_head(
        tmp_path,
        'const found = locate({ importTimeoutMs: 400 });\n'
        'process.stderr.write("REASON=" + found.reason + "\\n");\n'
        'fail(found);\n',
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=str(import_hang),
    )
    assert got_imp.returncode == 127, got_imp.stdout + got_imp.stderr
    assert "REASON=import-timed-out" in got_imp.stderr, got_imp.stderr
    assert "timed out" in got_imp.stderr.lower(), got_imp.stderr
    assert "pip install" not in got_imp.stderr, got_imp.stderr

    # Signaled Question 2 probe and non-ENOENT Question 1 spawn error must also avoid pip install.
    got_sig = _drive_head(
        tmp_path,
        'fail({ exe: null, pre: null, sawInterpreter: true, reason: "import-signaled", '
        'signal: "SIGKILL", failedExe: process.execPath });\n',
        ARMATURE_PYTHON=sys.executable,
    )
    assert got_sig.returncode == 127
    assert "SIGKILL" in got_sig.stderr, got_sig.stderr
    assert "pip install" not in got_sig.stderr, got_sig.stderr

    got_eacces = _drive_head(
        tmp_path,
        'const err = new Error("spawn EACCES"); err.code = "EACCES";\n'
        'fail({ exe: null, pre: null, sawInterpreter: false, reason: "spawn-error", '
        'error: err, failedExe: process.execPath });\n',
        ARMATURE_PYTHON=sys.executable,
    )
    assert got_eacces.returncode == 127
    assert "EACCES" in got_eacces.stderr, got_eacces.stderr
    assert "pip install" not in got_eacces.stderr, got_eacces.stderr


@requires_node
def test_no_sentinel_branch_in_python_version_and_fail(tmp_path):
    """F-c659b69b (1): pythonVersion returns 'no-sentinel' on exit 0 without sentinel; fail formats it."""
    non_py = _zero_exit_non_python(tmp_path)
    if non_py is not None:
        got_probe = _drive_head(
            tmp_path,
            f'const res = pythonVersion({json.dumps(non_py)}, []);\n'
            'process.stdout.write(JSON.stringify(res));\n',
        )
        assert got_probe.returncode == 0, got_probe.stderr
        assert json.loads(got_probe.stdout) == {"reason": "no-sentinel"}, got_probe.stdout

    got_fail = _drive_head(
        tmp_path,
        'fail({ exe: null, pre: null, sawInterpreter: false, reason: "no-sentinel" });\n',
        ARMATURE_PYTHON=str(tmp_path / "stub-zero"),
    )
    assert got_fail.returncode == 127
    assert "it ran, and it is not a Python interpreter" in got_fail.stderr, got_fail.stderr
    assert "python.org/downloads" in got_fail.stderr, got_fail.stderr


@requires_node
def test_unpinned_fail_when_saw_interpreter_is_true(tmp_path):
    """F-c659b69b (2): unpinned fail() with sawInterpreter=true names Python on PATH lacking toolkit."""
    module = tmp_path / "head_unpinned.mjs"
    module.write_text(
        launcher_head()
        + '\nfail({ exe: null, pre: null, sawInterpreter: true, reason: "not-importable" });\n',
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k != "ARMATURE_PYTHON"}
    got = subprocess.run(
        [NODE, str(module)],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert got.returncode == 127
    assert "Python is installed, but the armature-studio toolkit is not importable from it." in got.stderr, got.stderr
    assert "pip install armature-studio" in got.stderr, got.stderr
    assert "Point at a specific interpreter with ARMATURE_PYTHON" in got.stderr, got.stderr


@requires_node
def test_exit_code_and_err_message_fallbacks(tmp_path):
    """F-c659b69b (3): exitCodeFor(null, unknownSignal) -> 1; fail(found, err) falls back to err.message."""
    got_sig = _drive_head(
        tmp_path,
        'process.stdout.write(JSON.stringify({ code: exitCodeFor(null, "SIG_ARMATURE_UNKNOWN") }));\n',
    )
    assert got_sig.returncode == 0, got_sig.stderr
    assert json.loads(got_sig.stdout)["code"] == 1, got_sig.stdout

    got_err = _drive_head(
        tmp_path,
        'fail({ exe: "/fake/python", pre: [], sawInterpreter: true, reason: null }, '
        'new Error("synthetic launch error without code"));\n',
    )
    assert got_err.returncode == 127
    assert "synthetic launch error without code" in got_err.stderr, got_err.stderr
    assert ": undefined" not in got_err.stderr, got_err.stderr


@requires_node
def test_launcher_help_with_working_armature_python(tmp_path):
    """F-c659b69b (4): --launcher-help prints launcher blurb even with a valid ARMATURE_PYTHON."""
    got = _launch(["--launcher-help"], **_real_success_shape_env(tmp_path))
    assert got.returncode == 0, f"stdout: {got.stdout}\nstderr: {got.stderr}"
    assert "Node launcher for the armature-studio Python toolkit" in got.stdout, got.stdout
    assert "--node-selftest" in got.stdout, got.stdout
    assert "--launcher-help" in got.stdout, got.stdout


@requires_node
def test_locate_and_fail_report_candidate_version_pip_m_and_unsupported_bounds(tmp_path):
    """F-bd5aeb05: locate()/fail() preserve failedExe/failedVersion, check >=3.11,<3.15, and emit <exe> -m pip install."""
    # 1. Supported Python where armature_core is blocked -> names candidate, version, and `<exe> -m pip install`.
    blocked_site = tmp_path / "blocked_site"
    blocked_site.mkdir()
    (blocked_site / "sitecustomize.py").write_text(
        'import sys\nsys.modules["armature_core"] = None\n',
        encoding="utf-8",
    )
    got_loc = _drive_head(
        tmp_path,
        "const found = locate();\nprocess.stdout.write(JSON.stringify(found));\n",
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=str(blocked_site),
    )
    assert got_loc.returncode == 0, got_loc.stderr
    loc_payload = json.loads(got_loc.stdout)
    expected_ver = "%d.%d.%d" % sys.version_info[:3]
    assert loc_payload["exe"] is None
    assert loc_payload["reason"] == "not-importable", loc_payload
    assert loc_payload["failedExe"] == sys.executable, loc_payload
    assert loc_payload["failedVersion"] == expected_ver, loc_payload

    # Unpinned fail() with failedExe + failedVersion includes probed candidate/version and `<exe> -m pip install`.
    unpinned_mod = tmp_path / "unpinned_cand.mjs"
    unpinned_mod.write_text(
        launcher_head()
        + '\nfail({ exe: null, pre: null, sawInterpreter: true, reason: "not-importable", '
        'failedExe: "py", failedPre: ["-3"], failedVersion: "3.13.2", '
        'attempts: [{ exe: "python", pre: [], status: "not-found" }, '
        '{ exe: "py", pre: ["-3"], status: "Python 3.13.2 [not-importable]" }] });\n',
        encoding="utf-8",
    )
    clean_env = {k: v for k, v in os.environ.items() if k != "ARMATURE_PYTHON"}
    got_unpinned = subprocess.run(
        [NODE, str(unpinned_mod)],
        cwd=REPO, capture_output=True, text=True, env=clean_env, timeout=30,
    )
    assert got_unpinned.returncode == 127
    assert "probed: py -3 (Python 3.13.2)" in got_unpinned.stderr, got_unpinned.stderr
    assert "py -3 -m pip install armature-studio" in got_unpinned.stderr, got_unpinned.stderr
    assert "Candidates probed:" in got_unpinned.stderr, got_unpinned.stderr

    # 2. Unsupported Python versions (<3.11 and >=3.15) are caught before Question 2 and point to Python 3.11-3.14.
    for fake_tuple, fake_str in (((3, 10, 14), "3.10.14"), ((3, 15, 0), "3.15.0")):
        ver_site = tmp_path / f"ver_{fake_str}"
        ver_site.mkdir()
        (ver_site / "sitecustomize.py").write_text(
            f"import sys\nsys.version_info = ({fake_tuple[0]}, {fake_tuple[1]}, {fake_tuple[2]}, 'final', 0)\n",
            encoding="utf-8",
        )
        got_unsup = _launch(
            ["--version"],
            ARMATURE_PYTHON=sys.executable,
            PYTHONPATH=f"{ver_site}{os.pathsep}{os.path.join(REPO, 'tools')}",
        )
        assert got_unsup.returncode == 127, f"{fake_str}: {got_unsup.stdout}\n{got_unsup.stderr}"
        assert fake_str in got_unsup.stderr, got_unsup.stderr
        assert "Python 3.11-3.14" in got_unsup.stderr, got_unsup.stderr
        assert "python.org/downloads" in got_unsup.stderr, got_unsup.stderr

    # 3. --node-selftest prints live bracketed status per candidate.
    got_self = _launch(["--node-selftest"])
    assert got_self.returncode == 0, got_self.stderr
    assert "[" in got_self.stdout and "]" in got_self.stdout, got_self.stdout


@requires_node
def test_quoted_directory_and_missing_armature_python_pins(tmp_path):
    """F-d84d3786: pinnedPython() strips outer quotes; directory/missing pins get targeted remedies without python.org."""
    tools_path = os.path.join(REPO, "tools")
    for quoted in (f'"{sys.executable}"', f"'{sys.executable}'"):
        got_q = _launch(["--version"], ARMATURE_PYTHON=quoted, PYTHONPATH=tools_path)
        assert got_q.returncode == 0, f"{quoted}: {got_q.stdout}\n{got_q.stderr}"
        assert "armature-studio" in got_q.stdout, got_q.stdout

    # Directory pin (e.g. .venv/Scripts or .venv/bin) points at the binary inside it.
    scripts_dir = tmp_path / ".venv" / "Scripts"
    scripts_dir.mkdir(parents=True)
    expected_bin = scripts_dir / ("python.exe" if os.name == "nt" else "python")
    expected_bin.write_bytes(b"")
    got_dir = _launch(["--version"], ARMATURE_PYTHON=str(scripts_dir))
    assert got_dir.returncode == 127, got_dir.stdout + got_dir.stderr
    assert "points to a directory" in got_dir.stderr, got_dir.stderr
    assert str(expected_bin) in got_dir.stderr, got_dir.stderr
    assert "python.org/downloads" not in got_dir.stderr, got_dir.stderr

    # Missing explicit pin path does NOT tell the user to download Python from python.org.
    missing_pin = str(tmp_path / "mistyped-python-exe")
    got_missing = _launch(["--version"], ARMATURE_PYTHON=missing_pin)
    assert got_missing.returncode == 127
    assert missing_pin in got_missing.stderr, got_missing.stderr
    assert "No executable was found at that ARMATURE_PYTHON path" in got_missing.stderr, got_missing.stderr
    assert "python.org/downloads" not in got_missing.stderr, got_missing.stderr


@requires_node
def test_subcommand_help_and_launcher_help_anywhere_before_double_dash(tmp_path):
    """F-ebf2e779: --launcher-help and absent-toolkit <subcommand> --help/-h work anywhere before `--`."""
    empty_bin = tmp_path / "empty_bin"
    empty_bin.mkdir()
    no_py_env = {k: v for k, v in os.environ.items() if k.upper() != "PATH" and k != "ARMATURE_PYTHON"}
    no_py_env["PATH"] = str(empty_bin)

    for argv in (["check", "--help"], ["canon", "-h"], ["-h", "verify"]):
        got = subprocess.run(
            [NODE, LAUNCHER, *argv],
            cwd=REPO, capture_output=True, text=True, env=no_py_env, timeout=30,
        )
        assert got.returncode == 0, f"{argv}: exit {got.returncode}\n{got.stderr}"
        out = got.stdout
        assert "usage: armature" in out, out
        assert "Node >=18" in out and "Python >=3.11,<3.15" in out, out
        assert "export ARMATURE_PYTHON=" in out and "$env:ARMATURE_PYTHON" in out, out
        assert "set ARMATURE_PYTHON=<python>" not in out, out
        for sub in (
            "check",
            "modules",
            "where",
            "canon",
            "gates",
            "verify",
            "spec",
            "donor",
            "weights",
            "shot",
            "routes",
        ):
            assert sub in out, (sub, out)
        assert "--launcher-json" in out, out
        assert "needs the Python toolkit installed" in out, out

    # With a working Python toolkit, `armature check --launcher-help` still intercepts in Node,
    # while `armature check --help` forwards to Python's argparse subcommand help.
    got_lh = _launch(["check", "--launcher-help"], **_real_success_shape_env(tmp_path))
    assert got_lh.returncode == 0, got_lh.stderr
    assert "Node launcher for the armature-studio Python toolkit" in got_lh.stdout, got_lh.stdout

    got_py_help = _launch(["check", "--help"], **_real_success_shape_env(tmp_path))
    assert got_py_help.returncode == 0, got_py_help.stderr
    assert "armature check" in got_py_help.stdout and "--json" in got_py_help.stdout, got_py_help.stdout
    assert "Node launcher for the armature-studio Python toolkit" not in got_py_help.stdout

    # Flags after `--` are NOT intercepted as launcher help.
    for post_flag in ("--help", "--launcher-help"):
        got_after = subprocess.run(
            [NODE, LAUNCHER, "verify", "graph.json", "--", post_flag],
            cwd=REPO, capture_output=True, text=True, env=no_py_env, timeout=30,
        )
        assert got_after.returncode == 127, (post_flag, got_after.stdout, got_after.stderr)


@requires_node
def test_selftest_formats_multiline_block_under_80_columns():
    """F-c69a1fa5: --node-selftest prints structured multi-line output <= 80 cols per line."""
    got = _launch(["--node-selftest"])
    assert got.returncode == 0, got.stderr
    lines = got.stdout.splitlines()
    assert lines[0] == "armature launcher ok", lines
    assert lines[1] == "  candidates:", lines
    assert lines[-1] == "  signal exits: SIGKILL=137, SIGTERM=143, SIGINT=130", lines
    cand_lines = lines[2:-1]
    assert len(cand_lines) >= 2, lines
    for ln in cand_lines:
        assert ln.startswith("    ") and "[" in ln and "]" in ln, ln
    for ln in lines:
        assert len(ln) <= 80, f"selftest line exceeded 80 cols ({len(ln)}): {ln!r}"


@requires_node
def test_fail_layout_aligns_footer_splits_candidates_and_wraps_prose(tmp_path):
    """F-4bc1ce14: fail() splits multi/long candidates, aligns Docs: at col 25, separates footer, and wraps <= 80 cols."""
    cases = [
        (
            "err",
            'fail({ exe: "python", pre: [], sawInterpreter: true }, '
            'Object.assign(new Error("spawn EACCES"), { code: "EACCES" }));\n',
            {},
        ),
        (
            "directory",
            'fail({ exe: null, pre: null, sawInterpreter: false, reason: "not-found", '
            'attempts: [{ exe: process.env.ARMATURE_PYTHON, pre: [], status: "not-found" }] });\n',
            {"ARMATURE_PYTHON": str(tmp_path)},
        ),
        (
            "probeAbnormal",
            'fail({ exe: null, pre: null, sawInterpreter: false, reason: "timed-out", '
            'error: { code: "ETIMEDOUT" }, failedExe: "python", '
            'attempts: [{ exe: "python", pre: [], status: "timed-out" }, '
            '{ exe: "py", pre: ["-3"], status: "not-found" }] });\n',
            {},
        ),
        (
            "unsupportedPython",
            'fail({ exe: null, pre: null, sawInterpreter: true, reason: "unsupported-python", '
            'failedExe: "python", failedPre: [], failedVersion: "3.15.2", '
            'attempts: [{ exe: "python", pre: [], status: "Python 3.15.2 (unsupported)" }, '
            '{ exe: "py", pre: ["-3"], status: "not-found" }] });\n',
            {"ARMATURE_PYTHON": "python"},
        ),
        (
            "mainRefusal",
            'fail({ exe: null, pre: null, sawInterpreter: false, reason: "not-found", '
            'attempts: [{ exe: "python", pre: [], status: "not-found" }, '
            '{ exe: "python3", pre: [], status: "not-found" }] });\n',
            {},
        ),
    ]
    for label, driver, extra_env in cases:
        mod = tmp_path / f"fail_{label}.mjs"
        mod.write_text(launcher_head() + "\n" + driver, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "ARMATURE_PYTHON"}
        env.update(extra_env)
        got = subprocess.run(
            [NODE, str(mod)], cwd=REPO, capture_output=True, text=True, env=env, timeout=30,
        )
        assert got.returncode == 127, (label, got.stdout, got.stderr)
        err_text = got.stderr
        lines = err_text.splitlines()
        docs_line = next((ln for ln in lines if ln.startswith("  Docs:")), None)
        diag_line = next((ln for ln in lines if ln.startswith("  Launcher diagnostics:")), None)
        assert docs_line is not None and diag_line is not None, (label, err_text)
        assert docs_line.index("https://") == 25, (label, docs_line)
        assert diag_line.index("armature --node-selftest") == 25, (label, diag_line)
        footer_anchor = "  Candidates probed:" if "  Candidates probed:" in err_text else "  Launcher diagnostics:"
        idx = lines.index(footer_anchor) if footer_anchor in lines else next(
            i for i, ln in enumerate(lines) if ln.startswith(footer_anchor)
        )
        assert idx > 0 and lines[idx - 1] == "", (label, lines[: idx + 1])
        if label in ("probeAbnormal", "unsupportedPython", "mainRefusal"):
            assert "  Candidates probed:\n    " in err_text, (label, err_text)
        if label in ("err", "unsupportedPython"):
            for ln in lines:
                if not ln.startswith("  pin: "):
                    assert len(ln) <= 80, (label, len(ln), ln)


@requires_node
def test_launcher_json_reports_resolved_and_refused_paths_and_respects_double_dash(tmp_path):
    """F-b1b4c68c: --launcher-json emits deterministic probe/pin JSON before `--` and exits 0/127."""
    pkg_version = json.loads(
        open(os.path.join(REPO, "npm", "package.json"), encoding="utf-8").read()
    )["version"]
    expected_ver = "%d.%d.%d" % sys.version_info[:3]
    expected_keys = {
        "launcher_version",
        "node_version",
        "platform",
        "python_bounds",
        "node_bounds",
        "armature_python",
        "resolved",
        "selected",
        "reason",
        "attempts",
    }

    # 1. Resolved path (both standalone and preceded by a subcommand before `--`).
    for flag_argv in (["--launcher-json"], ["check", "--launcher-json"]):
        got_ok = _launch(flag_argv, **_real_success_shape_env(tmp_path))
        assert got_ok.returncode == 0, (flag_argv, got_ok.stdout, got_ok.stderr)
        assert got_ok.stderr == "", got_ok.stderr
        payload = json.loads(got_ok.stdout)
        assert set(payload) == expected_keys, payload
        assert payload["launcher_version"] == pkg_version, payload
        assert payload["node_version"].startswith("v"), payload
        assert payload["platform"], payload
        assert payload["python_bounds"] == ">=3.11,<3.15", payload
        assert payload["node_bounds"] == ">=18", payload
        assert payload["armature_python"] == {
            "raw_set": True,
            "pinned": sys.executable,
            "path_state": "file",
        }, payload
        assert payload["resolved"] is True, payload
        assert payload["selected"] == {
            "exe": sys.executable,
            "pre": [],
            "version": expected_ver,
        }, payload
        assert payload["reason"] is None, payload
        assert len(payload["attempts"]) == 1, payload
        assert payload["attempts"][0]["status"] == f"Python {expected_ver} [ok]", payload

    # 2. Refused pin: missing path, directory path, non-Python executable, and not-importable.
    missing_pin = str(tmp_path / "missing-python-exe")
    got_miss = _launch(["--launcher-json"], ARMATURE_PYTHON=missing_pin)
    assert got_miss.returncode == 127, got_miss.stdout + got_miss.stderr
    miss_doc = json.loads(got_miss.stdout)
    assert miss_doc["resolved"] is False and miss_doc["selected"] is None, miss_doc
    assert miss_doc["reason"] == "not-found", miss_doc
    assert miss_doc["armature_python"] == {
        "raw_set": True,
        "pinned": missing_pin,
        "path_state": "missing",
    }, miss_doc
    assert len(miss_doc["attempts"]) == 1 and miss_doc["attempts"][0]["status"] == "not-found", miss_doc

    dir_pin = tmp_path / "venv_scripts"
    dir_pin.mkdir()
    got_dir = _launch(["--launcher-json"], ARMATURE_PYTHON=str(dir_pin))
    assert got_dir.returncode == 127
    dir_doc = json.loads(got_dir.stdout)
    assert dir_doc["resolved"] is False and dir_doc["selected"] is None, dir_doc
    assert dir_doc["armature_python"]["path_state"] == "directory", dir_doc

    got_non_py = _launch(["--launcher-json"], ARMATURE_PYTHON=NODE)
    assert got_non_py.returncode == 127
    non_py_doc = json.loads(got_non_py.stdout)
    assert non_py_doc["resolved"] is False and non_py_doc["selected"] is None, non_py_doc
    assert non_py_doc["armature_python"]["path_state"] == "file", non_py_doc
    assert non_py_doc["reason"] in ("not-a-python", "no-sentinel"), non_py_doc

    blocked_site = tmp_path / "blocked_json_site"
    blocked_site.mkdir()
    (blocked_site / "sitecustomize.py").write_text(
        'import sys\nsys.modules["armature_core"] = None\n',
        encoding="utf-8",
    )
    got_blocked = _launch(
        ["--launcher-json"],
        ARMATURE_PYTHON=sys.executable,
        PYTHONPATH=str(blocked_site),
    )
    assert got_blocked.returncode == 127
    blocked_doc = json.loads(got_blocked.stdout)
    assert blocked_doc["resolved"] is False and blocked_doc["selected"] is None, blocked_doc
    assert blocked_doc["reason"] == "not-importable", blocked_doc
    assert blocked_doc["attempts"][0]["version"] == expected_ver, blocked_doc

    # 3. Unpinned and whitespace-pinned on empty PATH walk candidates instead of failing early.
    empty_bin = tmp_path / "empty_json_bin"
    empty_bin.mkdir()
    base_env = {k: v for k, v in os.environ.items() if k.upper() != "PATH" and k != "ARMATURE_PYTHON"}
    base_env["PATH"] = str(empty_bin)

    got_unset = subprocess.run(
        [NODE, LAUNCHER, "--launcher-json"],
        cwd=REPO, capture_output=True, text=True, env=base_env, timeout=30,
    )
    assert got_unset.returncode == 127
    unset_doc = json.loads(got_unset.stdout)
    assert unset_doc["armature_python"] == {"raw_set": False, "pinned": None, "path_state": None}, unset_doc
    assert unset_doc["resolved"] is False and len(unset_doc["attempts"]) >= 2, unset_doc

    ws_env = {**base_env, "ARMATURE_PYTHON": "   "}
    got_ws = subprocess.run(
        [NODE, LAUNCHER, "--launcher-json"],
        cwd=REPO, capture_output=True, text=True, env=ws_env, timeout=30,
    )
    assert got_ws.returncode == 127
    ws_doc = json.loads(got_ws.stdout)
    assert ws_doc["armature_python"] == {"raw_set": True, "pinned": None, "path_state": None}, ws_doc
    assert ws_doc["resolved"] is False and len(ws_doc["attempts"]) >= 2, ws_doc

    # 4. --launcher-json after `--` must NOT be intercepted by Node.
    got_after = subprocess.run(
        [NODE, LAUNCHER, "verify", "graph.json", "--", "--launcher-json"],
        cwd=REPO, capture_output=True, text=True, env=base_env, timeout=30,
    )
    assert got_after.returncode == 127
    assert got_after.stdout == "", got_after.stdout
    assert "No Python interpreter was found on PATH" in got_after.stderr, got_after.stderr

