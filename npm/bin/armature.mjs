#!/usr/bin/env node
/**
 * armature — the Node launcher for the `armature-studio` Python toolkit.
 *
 * WHY A LAUNCHER AND NOT A PORT. armature's measured pieces are Python: the gates, the
 * framing solves, the channel maths. Re-implementing any of them in Node would create a
 * second copy of a threshold, which is how a threshold drifts — the exact failure the
 * repository's own record was written to prevent. So this package installs a command and
 * forwards it, verbatim, to the Python that holds the truth.
 *
 * WHAT IT WILL NOT DO. It does not install Python, does not pip-install anything behind
 * your back, and does not guess at a substitute when the toolkit is absent. A launcher
 * that silently installed things would make `npx` a package manager pointed at your
 * machine. When the toolkit is missing it says so, prints the one command that fixes it,
 * and exits non-zero.
 */
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import { constants } from "node:os";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const PYPI = "armature-studio";
const DOCS = "https://mcp-tool-shop-org.github.io/armature/";
const PYTHON_BOUNDS = ">=3.11,<3.15";
const PYTHON_RANGE_LABEL = "Python 3.11-3.14";
const NODE_BOUNDS = ">=18";
const CLI_SUBCOMMANDS = [
  ["check", "import every module and report what resolved (--json)"],
  ["modules", "list the installed modules and what each is for (--json)"],
  ["where", "print where the docs and the Blender render scripts live"],
  ["canon", "Gate CANON: resolve, coverage, check, spend, or subjects"],
  ["gates", "map a halt receipt gate id to its SURFACE module"],
  ["verify", "Gate ROUTE/PAIR: load a graph and admit it before spend"],
  ["spec", "shot-spec preflight: schema check and optional Gate G1"],
  ["donor", "Gate DONOR: grade a clip for baseline fitness before lift"],
  ["weights", "Gate MEASURE_WEIGHT: check local weights or list rulings"],
  ["shot", "Tier A shot diagnostics: camera error and masked identity"],
  ["routes", "inspect route_gates rulings, profiles, and attribution"],
  ["review", "MP4 Review Desk: check, export Markdown, or serve locally"],
  ["arachnid", "Gate ARACHNID_MOCAP: inspect/verify ARACHNID_PMBANK_v1"],
  ["mocap-gate", "Gate MOCAP_QUALITY: audit raw SOMA77 .npz lifts"],
  ["wan22", "emit validated Split-Expert Wan 2.2 ComfyUI workflow JSON"],
  ["multimorph-mocap", "Gate MULTIMORPH_MOCAP: multi-morphology .pmbank & 60 Hz IK"],
  ["clip-scan", "Gate CLIP_SCAN: scan GLB clips for self-clip & floor"],
  ["pmbank", "Gate PMBANK: inspect or verify any studio .pmbank file"],
  ["procedural", "Gate PROCEDURAL: distill, tune, verify, or compile procedural mocap"],
];

/**
 * Interpreter candidates, in the order worth trying on each platform.
 *
 * ARMATURE_PYTHON SUBSTITUTES FOR THIS LIST; IT DOES NOT JOIN IT. It used to be prepended
 * — `[pinned, "python", "py", "python3"]` — and `locate()` kept walking until something
 * imported the toolkit. Measured: with the pin on an interpreter that could not import
 * `armature_core` and a different one first on PATH that could, `armature --version` printed
 * the version and exited 0, byte-identical to the run with the variable unset. The failure
 * message below tells the user to point at a specific interpreter with this variable, so a
 * pin the code walks past is worse than no pin at all: the user gets the OTHER install's
 * version and behaviour with nothing on screen saying so, which is the repo's "success while
 * doing something else" class. A pin that cannot run the toolkit is now a refusal that names
 * the pin, not a fall-through.
 */
function pinnedPython() {
  const raw = process.env.ARMATURE_PYTHON;
  if (raw === undefined) return null;
  let trimmed = raw.trim();
  if (
    trimmed.length >= 2 &&
    ((trimmed.startsWith('"') && trimmed.endsWith('"')) ||
      (trimmed.startsWith("'") && trimmed.endsWith("'")))
  ) {
    trimmed = trimmed.slice(1, -1).trim();
  }
  return trimmed ? trimmed : null;
}

function isSupportedPythonVersion(version) {
  if (typeof version !== "string") return false;
  const parts = version.split(".").map((n) => Number.parseInt(n, 10));
  if (parts.length < 2 || Number.isNaN(parts[0]) || Number.isNaN(parts[1])) {
    return false;
  }
  const [major, minor] = parts;
  return major === 3 && minor >= 11 && minor < 15;
}

function formatCandidate(exe, pre = []) {
  return pre && pre.length > 0 ? `${exe} ${pre.join(" ")}` : `${exe}`;
}

function formatPipExe(exe, pre = []) {
  const quoted = /\s/.test(exe) ? `"${exe}"` : exe;
  return pre && pre.length > 0 ? `${quoted} ${pre.join(" ")}` : quoted;
}

function inspectPinnedPath(pinned) {
  try {
    const st = fs.statSync(pinned);
    if (st.isDirectory()) {
      const winBin = path.join(pinned, "python.exe");
      const posixBin = path.join(pinned, "python");
      let suggestedBinary;
      if (fs.existsSync(winBin)) suggestedBinary = winBin;
      else if (fs.existsSync(posixBin)) suggestedBinary = posixBin;
      else {
        suggestedBinary = path.join(
          pinned,
          process.platform === "win32" ? "python.exe" : "python"
        );
      }
      return { state: "directory", suggestedBinary };
    }
    return { state: "file", suggestedBinary: null };
  } catch (e) {
    if (e && e.code === "ENOENT") {
      return { state: "missing", suggestedBinary: null };
    }
    return { state: "unknown", suggestedBinary: null };
  }
}

function argvBeforeDoubleDash(args) {
  const cut = args.indexOf("--");
  return cut === -1 ? args : args.slice(0, cut);
}

function hasLauncherHelpFlag(args) {
  return argvBeforeDoubleDash(args).includes("--launcher-help");
}

function hasLauncherJsonFlag(args) {
  return argvBeforeDoubleDash(args).includes("--launcher-json");
}

function hasNodeSelftestFlag(args) {
  return argvBeforeDoubleDash(args).includes("--node-selftest");
}

function hasHelpFlag(args) {
  const pre = argvBeforeDoubleDash(args);
  return pre.includes("--help") || pre.includes("-h");
}

function launcherVersion() {
  try {
    const selfPath = fs.realpathSync(fileURLToPath(import.meta.url));
    const pkgPath = path.resolve(path.dirname(selfPath), "..", "package.json");
    const pkg = JSON.parse(fs.readFileSync(pkgPath, "utf8"));
    return typeof pkg.version === "string" ? pkg.version : null;
  } catch {
    return null;
  }
}

function candidates() {
  const pinned = pinnedPython();
  if (pinned) return [pinned];
  // `py -3` is the Windows launcher and resolves when `python3` is only the Store stub.
  return process.platform === "win32"
    ? ["python", "py", "python3"]
    : ["python3", "python"];
}

/** Args that turn a bare candidate into a working interpreter invocation. */
function argsFor(exe) {
  return /(?:^|[\\/])py(?:\.exe)?$/i.test(exe) ? ["-3"] : [];
}

/**
 * A program only a Python can run, and a token only a Python running it can print.
 *
 * WHY A SENTINEL AND NOT `--version`. This string decides which sentence the user is told, so
 * it has to be a fact this launcher established rather than one it recognised. A `-V` banner
 * is text an unrelated program can also emit; a token this file chose, printed with the
 * running interpreter's own `sys.version_info`, is not. The version rides along because the
 * answer to "is this a Python" is worth reporting as "which Python".
 */
const IDENT = "armature-python";
const IDENT_PROGRAM =
  'import sys;sys.stdout.write("' + IDENT + ' %d.%d.%d" % sys.version_info[:3])';
const IDENT_SHAPE = new RegExp("(?:^|\\n)" + IDENT + " (\\d+\\.\\d+\\.\\d+)");
const PROBE_IDENTITY_TIMEOUT_MS = 10_000;
const PROBE_IMPORT_TIMEOUT_MS = 15_000;

/**
 * QUESTION ONE: is this candidate a Python at all?
 *
 * Returns `{ version }` on success, or `{ reason }` where reason is one of:
 *   `not-found`   — spawn errored (not on PATH at all)
 *   `not-a-python` — it started and exited non-zero (Store stub, renamed where.exe, node)
 *   `no-sentinel` — exited 0 without printing the IDENT token
 *
 * Collapsing the three into `null` made `fail()` assert "could not run" about a pin that
 * ran perfectly and simply is not a Python — the Store App Execution Alias's install notice
 * contradicted by the launcher's next line.
 *
 * WHAT THIS REPLACES. `locate()` set `sawInterpreter = true` for any candidate whose spawn did
 * not `error` — `if (probe.error) continue; sawInterpreter = true;` — so "this thing is a
 * Python" was decided by "this thing could be started". Measured on a Windows rig with the
 * file as shipped: a copy of `where.exe` renamed `python.exe`, alone on PATH beside node, made
 * `armature --version` print "Python is installed, but the armature-studio toolkit is not
 * importable from it." and tell the user to `pip install armature-studio` — on a machine with
 * no Python and no pip anywhere. `ARMATURE_PYTHON` pointed at the same file said the same
 * thing about the pin.
 *
 * That shape is not hypothetical, and the comment on `candidates()` above already names it:
 * the Windows Store App Execution Alias IS an executable called `python.exe` that starts,
 * prints an install notice and exits non-zero. It is the most common state a Windows machine
 * with no Python is in, and it is exactly the state this check exists to report correctly.
 *
 * A non-zero exit is "not an interpreter", not "a broken interpreter": nothing that can run
 * Python fails to run a `write`. The stdout is matched against the sentinel as well, because
 * an exit code of 0 is also something an unrelated program can produce.
 */
function pythonVersion(exe, pre, timeoutMs = PROBE_IDENTITY_TIMEOUT_MS) {
  const probe = spawnSync(exe, [...pre, "-c", IDENT_PROGRAM], {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
    timeout: timeoutMs,
    shell: false,
  });
  if (probe.error) {
    if (probe.error.code === "ETIMEDOUT") {
      return { reason: "timed-out", error: probe.error };
    }
    if (probe.error.code === "ENOENT") {
      return { reason: "not-found", error: probe.error };
    }
    return { reason: "spawn-error", error: probe.error };
  }
  if (probe.signal) {
    return { reason: "signaled", signal: probe.signal };
  }
  if (probe.status !== 0) return { reason: "not-a-python" };
  const match = `${probe.stdout ?? ""}`.match(IDENT_SHAPE);
  return match ? { version: match[1] } : { reason: "no-sentinel" };
}

/**
 * Find an interpreter that can actually import the toolkit.
 *
 * Deliberately two questions, not one: an interpreter that exists but lacks the package
 * is a DIFFERENT problem from no interpreter at all, and telling them apart is the whole
 * value of this check. Reporting "python not found" to someone who has three Pythons and
 * no package would send them fixing the wrong thing.
 *
 * The two questions are now asked with two probes, in that order, because a single
 * `import armature_core` spawn could only ever answer the second one — see `pythonVersion`
 * above for what it was reading as "Python is installed".
 */
function locate(opts = {}) {
  const versionTimeoutMs = opts.versionTimeoutMs ?? PROBE_IDENTITY_TIMEOUT_MS;
  const importTimeoutMs = opts.importTimeoutMs ?? PROBE_IMPORT_TIMEOUT_MS;
  let sawInterpreter = false;
  let sawSupportedInterpreter = false;
  let probeReason = null;
  let probeError = null;
  let probeSignal = null;
  let failedExe = null;
  let failedPre = null;
  let failedVersion = null;
  const attempts = [];
  for (const exe of candidates()) {
    const pre = argsFor(exe);
    // QUESTION ONE. A candidate that is not a Python leaves `sawInterpreter` alone, so the
    // refusal below stays "no interpreter was found" rather than becoming a claim about a
    // toolkit missing from something that could never have imported it. The reason rides
    // so `fail()` can distinguish "not on PATH" from "ran, and is not a Python" or timeout.
    const identity = pythonVersion(exe, pre, versionTimeoutMs);
    if (!identity.version) {
      attempts.push({ exe, pre, status: identity.reason, version: null });
      if (
        !sawInterpreter &&
        (probeReason === null || probeReason === "not-found" || identity.reason !== "not-found")
      ) {
        probeReason = identity.reason;
        probeError = identity.error ?? null;
        probeSignal = identity.signal ?? null;
        failedExe = exe;
        failedPre = pre;
        failedVersion = null;
      }
      continue;
    }
    sawInterpreter = true;
    if (!isSupportedPythonVersion(identity.version)) {
      attempts.push({
        exe,
        pre,
        status: `Python ${identity.version} [unsupported; requires 3.11-3.14]`,
        version: identity.version,
      });
      if (!sawSupportedInterpreter) {
        probeReason = "unsupported-python";
        probeError = null;
        probeSignal = null;
        failedExe = exe;
        failedPre = pre;
        failedVersion = identity.version;
      }
      continue;
    }
    // QUESTION TWO.
    const probe = spawnSync(exe, [...pre, "-c", "import armature_core"], {
      stdio: "ignore",
      timeout: importTimeoutMs,
      shell: false,
    });
    // `sawInterpreter` rides the SUCCESS shape too. It used to be on the failure shape only,
    // and `fail()` branches on it: handed a success object, `found.sawInterpreter` was
    // undefined and the launcher reported "No Python interpreter was found on PATH" about an
    // interpreter it had just imported the toolkit with. A caller cannot read a fact off a
    // shape that only carries it when the answer is no.
    if (!probe.error && probe.status === 0) {
      attempts.push({
        exe,
        pre,
        status: `Python ${identity.version} [ok]`,
        version: identity.version,
      });
      return {
        exe,
        pre,
        version: identity.version,
        sawInterpreter: true,
        reason: null,
        failedExe: null,
        failedPre: null,
        failedVersion: null,
        attempts,
      };
    }
    let thisReason;
    let thisError = null;
    let thisSignal = null;
    if (probe.error) {
      thisError = probe.error;
      thisReason = probe.error.code === "ETIMEDOUT" ? "import-timed-out" : "import-error";
    } else if (probe.signal) {
      thisSignal = probe.signal;
      thisReason = "import-signaled";
    } else {
      thisReason = "not-importable";
    }
    attempts.push({
      exe,
      pre,
      status: `Python ${identity.version} [${thisReason}]`,
      version: identity.version,
    });
    if (!sawSupportedInterpreter || thisReason !== "not-importable") {
      sawSupportedInterpreter = true;
      failedExe = exe;
      failedPre = pre;
      failedVersion = identity.version;
      probeReason = thisReason;
      probeError = thisError;
      probeSignal = thisSignal;
    }
  }
  return {
    exe: null,
    pre: null,
    sawInterpreter,
    reason: probeReason,
    error: probeError,
    signal: probeSignal,
    failedExe,
    failedPre,
    failedVersion,
    attempts,
  };
}

function diagnosticFooter(triedLine = "") {
  return (
    `\n${triedLine}` +
    `  Launcher diagnostics:  armature --node-selftest\n` +
    `  Docs:                  ${DOCS}\n`
  );
}

/**
 * The refusal. `err` is present only when an interpreter was FOUND and then would not start.
 *
 * That distinction is the whole point of the two-question probe above: telling someone whose
 * Python is fine, and whose toolkit is installed, to `pip install` the toolkit sends them
 * fixing the one thing that is not broken — and reinstalling changes nothing. The spawn fails
 * after a successful probe for reasons that have nothing to do with either: EACCES/EPERM from
 * an AV or policy hook, the interpreter renamed or unmounted between the two calls, EMFILE.
 */
function fail(found, err) {
  const pinned = pinnedPython();
  if (err) {
    process.stderr.write(
      `armature: could not start ${found.exe}: ${err.code ?? err.message}\n\n` +
        `  That interpreter WAS found and it imports the ${PYPI} toolkit —\n` +
        `  the probe ran and succeeded. Something stopped this process from\n` +
        `  launching it: a security or policy hook, a file that moved\n` +
        `  between the probe and the launch, or a process limit.\n` +
        `  Reinstalling ${PYPI} will not change this.\n` +
        diagnosticFooter()
    );
    process.exit(127);
  }
  let triedLine = "";
  if (Array.isArray(found.attempts) && found.attempts.length > 0) {
    const entries = found.attempts.map(
      (a) => `${formatCandidate(a.exe, a.pre)} (${a.status})`
    );
    const single = `  Candidates probed:     ${entries[0]}`;
    if (entries.length === 1 && single.length <= 80) {
      triedLine = `${single}\n`;
    } else {
      triedLine =
        `  Candidates probed:\n` +
        entries.map((entry) => `    ${entry}`).join("\n") +
        `\n`;
    }
  }
  const pinCheck = pinned ? inspectPinnedPath(pinned) : null;
  if (pinned && !found.sawInterpreter && pinCheck?.state === "directory") {
    process.stderr.write(
      `armature: ARMATURE_PYTHON points to a directory, not an interpreter binary.\n` +
        `  pin: ${pinned}\n\n` +
        `  Point ARMATURE_PYTHON at the Python executable inside that directory, e.g.:\n\n` +
        `      ${pinCheck.suggestedBinary}\n\n` +
        `  Or unset ARMATURE_PYTHON to search PATH again.\n` +
        diagnosticFooter(triedLine)
    );
    process.exit(127);
  }
  const probeAbnormal =
    found.reason === "timed-out" ||
    found.reason === "signaled" ||
    found.reason === "spawn-error" ||
    found.reason === "import-timed-out" ||
    found.reason === "import-signaled" ||
    found.reason === "import-error";
  if (probeAbnormal) {
    const target = pinned ?? found.failedExe ?? "Python";
    let detail;
    if (found.reason === "timed-out") {
      detail =
        `  Timed out probing interpreter candidate (${found.error?.code ?? "ETIMEDOUT"}).\n` +
        `  A hung shim, slow network-mounted environment, or blocked binary stalled the probe.\n`;
    } else if (found.reason === "signaled") {
      detail = `  The interpreter probe was terminated by ${found.signal}.\n`;
    } else if (found.reason === "spawn-error") {
      detail =
        `  Failed to launch interpreter candidate: ` +
        `${found.error?.code ?? found.error?.message ?? "unknown error"}.\n`;
    } else if (found.reason === "import-timed-out") {
      detail =
        `  The interpreter started, but \`import armature_core\` timed out ` +
        `(${found.error?.code ?? "ETIMEDOUT"}).\n` +
        `  Check for a stalled filesystem, slow network site-packages, or hung import hook.\n`;
    } else if (found.reason === "import-signaled") {
      detail =
        `  The interpreter started, but \`import armature_core\` was killed by ${found.signal}.\n` +
        `  Something terminated the interpreter during import; reinstalling ${PYPI} may not fix this.\n`;
    } else {
      detail =
        `  Failed while probing \`import armature_core\`: ` +
        `${found.error?.code ?? found.error?.message ?? "unknown error"}.\n`;
    }
    const headlineText =
      found.reason === "import-timed-out"
        ? `${target} timed out probing ${PYPI}.`
        : found.reason === "import-signaled"
          ? `${target} was killed by ${found.signal} probing ${PYPI}.`
          : found.reason === "timed-out"
            ? `probe timed out waiting for ${target}.`
            : found.reason === "signaled"
              ? `probe for ${target} was killed by ${found.signal}.`
              : `could not probe ${target}.`;
    const headline =
      headlineText.length <= 72
        ? `armature: ${headlineText}\n\n`
        : pinned
          ? `armature: interpreter probe failed (${found.reason}).\n  pin: ${pinned}\n\n`
          : `armature: interpreter probe failed (${found.reason}).\n  candidate: ${target}\n\n`;
    process.stderr.write(
      headline + detail + diagnosticFooter(triedLine)
    );
    process.exit(127);
  }
  const unsupportedPython =
    found.reason === "unsupported-python" ||
    (Boolean(found.failedVersion) && !isSupportedPythonVersion(found.failedVersion));
  if (unsupportedPython) {
    const ver = found.failedVersion ?? "unknown";
    const targetExe = pinned ?? found.failedExe ?? "python";
    const targetPre = pinned
      ? argsFor(pinned)
      : found.failedPre ?? argsFor(targetExe);
    const candLabel = formatCandidate(targetExe, targetPre);
    const headline = pinned
      ? `armature: ARMATURE_PYTHON is Python ${ver} (requires ${PYTHON_RANGE_LABEL}).\n  pin: ${pinned}\n\n`
      : `armature: Found Python ${ver}, outside supported ${PYTHON_RANGE_LABEL}.\n  probed: ${candLabel} (Python ${ver})\n\n`;
    const hint = pinned
      ? `  Point ARMATURE_PYTHON at a ${PYTHON_RANGE_LABEL} interpreter, or unset it\n` +
        `  to search PATH.\n`
      : `  Point at a ${PYTHON_RANGE_LABEL} interpreter with ARMATURE_PYTHON if you\n` +
        `  already have one.\n`;
    process.stderr.write(
      headline +
        `  ${PYPI} requires ${PYTHON_RANGE_LABEL} (${PYTHON_BOUNDS}).\n` +
        `  Install ${PYTHON_RANGE_LABEL} from https://www.python.org/downloads/, then:\n\n` +
        `      python -m pip install ${PYPI}\n\n` +
        hint +
        diagnosticFooter(triedLine)
    );
    process.exit(127);
  }
  // A pinned run and an unpinned one fail for different reasons, and saying "no Python was
  // found on PATH" to someone who pinned one would send them fixing the wrong thing — the
  // same distinction `locate()` draws between "no interpreter" and "no package". A pin that
  // RAN and is not a Python is a third sentence: "could not run" is the opposite of what
  // happened for the Store stub and for `ARMATURE_PYTHON` pointed at node.
  const ranButNotPython =
    !found.sawInterpreter &&
    (found.reason === "not-a-python" || found.reason === "no-sentinel");
  const pinnedMissingPath =
    Boolean(pinned) && !found.sawInterpreter && !ranButNotPython;
  const targetExe = pinned ?? found.failedExe ?? null;
  const targetPre = pinned
    ? argsFor(pinned)
    : found.failedPre ?? (targetExe ? argsFor(targetExe) : []);
  const targetLabel = targetExe ? formatCandidate(targetExe, targetPre) : null;
  const pipPrefix = targetExe ? `${formatPipExe(targetExe, targetPre)} -m ` : "";
  const verNote = found.failedVersion ? ` (Python ${found.failedVersion})` : "";
  const what = pinned
    ? found.sawInterpreter
      ? `ARMATURE_PYTHON is set to ${pinned}${verNote}, and the ${PYPI} toolkit is not importable from it.`
      : ranButNotPython
        ? `ARMATURE_PYTHON is set to ${pinned}; it ran, and it is not a Python interpreter.`
        : `ARMATURE_PYTHON is set to ${pinned}, which this shell could not run.`
    : found.sawInterpreter
      ? `Python is installed, but the ${PYPI} toolkit is not importable from it.`
      : "No Python interpreter was found on PATH.";
  const remedy = found.sawInterpreter
    ? `  This package is a launcher. The toolkit itself is Python (${PYTHON_RANGE_LABEL}):\n\n` +
      `      ${pipPrefix}pip install ${PYPI}\n\n`
    : pinnedMissingPath
      ? `  No executable was found at that ARMATURE_PYTHON path. Check the path for typos\n` +
        `  (point at the python / python.exe binary itself, not a venv folder), or unset\n` +
        `  ARMATURE_PYTHON to search PATH again.\n\n`
      : `  This package is a launcher. Install ${PYTHON_RANGE_LABEL} (${PYTHON_BOUNDS}) first\n` +
        `  (https://www.python.org/downloads/), then:\n\n` +
        `      python -m pip install ${PYPI}\n\n`;
  const hint = pinned
    ? pinnedMissingPath
      ? `  That pin is the ONLY interpreter tried — PATH is not searched while it is set.\n`
      : `  That pin is the ONLY interpreter tried — PATH is not searched while it is set.\n` +
        `  Install the toolkit into it, or unset ARMATURE_PYTHON to search PATH again.\n`
    : `  Point at a specific interpreter with ARMATURE_PYTHON if you use one.\n`;
  // Long pin paths wrap mid-sentence on an 80-col terminal; keep a short headline and put
  // the path on its own indented line under a label so the refusal kind still scans.
  let headline;
  if (!pinned && found.sawInterpreter && targetLabel) {
    headline = `armature: ${what}\n  probed: ${targetLabel}${verNote}\n\n`;
  } else if (what.length <= 72) {
    headline = `armature: ${what}\n\n`;
  } else if (pinned) {
    const kind = found.sawInterpreter
      ? `ARMATURE_PYTHON is set; ${PYPI} is not importable from it.`
      : ranButNotPython
        ? `ARMATURE_PYTHON is set; it ran, and it is not a Python interpreter.`
        : `ARMATURE_PYTHON is set; this shell could not run it.`;
    headline = `armature: ${kind}\n  pin: ${pinned}${verNote}\n\n`;
  } else {
    headline = `armature: ${what}\n\n`;
  }
  process.stderr.write(
    headline + remedy + hint + diagnosticFooter(triedLine)
  );
  process.exit(127);
}

/**
 * The exit code a caller should see for a child that ended with `code` / `signal`.
 *
 * THE COLLAPSE THIS REPLACES. The handler was `signal ? 1 : code ?? 0`, so every signal
 * death arrived at the caller as 1 — byte-identical to an ordinary Python traceback. The
 * rest of this repository spends real effort on that distinction: 2 is a refusal, 1 is a
 * crash (`tests/test_packaging.py` pins that convention on the CPU tools), and the realistic
 * signal here is the OOM killer taking the Python process during a frame or GLB pass. A
 * wrapper that retries a crash and halts on a kill could not tell them apart, so an
 * OOM-killed run was retried into the same wall with nothing naming the signal.
 *
 * 128 + N is the shell convention, which is what a caller already knows how to read — a
 * shell reports exactly this for its own killed children. A signal Node names but this
 * platform does not number falls back to 1 rather than inventing a code.
 */
function exitCodeFor(code, signal) {
  const number = signal ? constants.signals[signal] : undefined;
  if (signal) return number ? 128 + number : 1;
  return code ?? 0;
}

/** Say which signal ended the run, because the exit code alone is a number to look up. */
function reportSignal(signal) {
  process.stderr.write(
    `armature: the ${PYPI} process was killed by ${signal} ` +
      `(exit ${exitCodeFor(null, signal)}).\n\n` +
      `  Nothing in Python refused: the process was terminated from outside. On a long\n` +
      `  frame or GLB pass the usual cause is the OOM killer. Retrying without changing\n` +
      `  anything will meet the same limit.\n\n` +
      `  Docs: ${DOCS}\n`
  );
}

/**
 * Launcher-side help when the toolkit is absent (or when `--launcher-help` is asked).
 *
 * `--help` / `-h` used to fall through to `locate()` → `fail()`, so a machine without the
 * Python toolkit printed the install-refusal path for the one flag every CLI teaches.
 * First-run `npx` users hit that shape. Print purpose + pin + selftest + docs and exit 0;
 * when `locate()` succeeds, `--help` still forwards to Python so the full command list stays
 * one source of truth.
 */
function printLauncherHelp(opts = {}) {
  const padW = Math.max(...CLI_SUBCOMMANDS.map(([n]) => n.length)) + 2;
  const cmdRows = CLI_SUBCOMMANDS.map(
    ([name, desc]) => `    ${name.padEnd(padW)}${desc}\n`
  ).join("");
  const subcommandNote = opts.subcommand
    ? `\n  Note: \`armature ${opts.subcommand} --help\` needs the Python toolkit installed\n` +
      `  (\`python -m pip install ${PYPI}\`) to display subcommand-specific flags.\n`
    : "";
  process.stdout.write(
    `armature — Node launcher for the ${PYPI} Python toolkit.\n\n` +
      `usage: armature [--help] [--version] [--launcher-help]\n` +
      `                [--launcher-json] [--node-selftest] <command> [args...]\n\n` +
      `  This package forwards argv to \`python -m armature_core.cli\`.\n` +
      `  It does not install Python or the toolkit.\n` +
      `  Requires: Node ${NODE_BOUNDS}, Python ${PYTHON_BOUNDS} (3.11-3.14).\n\n` +
      `  Commands (forwarded to ${PYPI} once installed):\n` +
      cmdRows +
      `\n` +
      `  Install the toolkit:   python -m pip install ${PYPI}\n` +
      `  Pin an interpreter:\n` +
      `    POSIX (sh/zsh):      export ARMATURE_PYTHON=.venv/bin/python\n` +
      `    PowerShell:          $env:ARMATURE_PYTHON = '.venv\\Scripts\\python.exe'\n` +
      `    Windows cmd.exe:     set "ARMATURE_PYTHON=.venv\\Scripts\\python.exe"\n` +
      `  Launcher self-test:    armature --node-selftest\n` +
      `  Launcher JSON status:  armature --launcher-json\n` +
      `  Launcher-only help:    armature --launcher-help\n` +
      `  Docs:                  ${DOCS}\n` +
      subcommandNote +
      `\n  With the toolkit installed, \`armature --help\` and \`armature <command> --help\`\n` +
      `  print full Python CLI and subcommand options.\n`
  );
}

function buildLauncherJson(opts = {}) {
  const raw = process.env.ARMATURE_PYTHON;
  const pinned = pinnedPython();
  const pinInfo = pinned ? inspectPinnedPath(pinned) : null;
  const found = locate(opts);
  const resolved = Boolean(found.exe);
  return {
    launcher_version: launcherVersion(),
    node_version: process.version,
    platform: process.platform,
    python_bounds: PYTHON_BOUNDS,
    node_bounds: NODE_BOUNDS,
    armature_python: {
      raw_set: raw !== undefined,
      pinned,
      path_state: pinInfo ? pinInfo.state : null,
    },
    resolved,
    selected: resolved
      ? {
          exe: found.exe,
          pre: found.pre,
          version: found.version,
        }
      : null,
    reason: resolved ? null : (found.reason ?? null),
    attempts: found.attempts,
  };
}

const argv = process.argv.slice(2);

// A self-test that does not need Python present: it proves this file parses, resolves its
// candidate list and reports honestly. `npm test` runs it in CI where Python may be absent.
if (hasNodeSelftestFlag(argv)) {
  const list = candidates();
  if (!Array.isArray(list) || list.length === 0) {
    process.stderr.write("selftest: no interpreter candidates\n");
    process.exit(1);
  }
  if (
    argsFor("py")[0] !== "-3" ||
    argsFor("py.exe")[0] !== "-3" ||
    argsFor("C:\\Windows\\py.exe")[0] !== "-3" ||
    argsFor("/usr/bin/mypy").length !== 0
  ) {
    process.stderr.write("selftest: the Windows launcher lost its -3\n");
    process.exit(1);
  }
  const blankSaved = process.env.ARMATURE_PYTHON;
  try {
    process.env.ARMATURE_PYTHON = "   ";
    const blankList = candidates();
    if (blankList.includes("   ") || blankList.length < 2) {
      process.stderr.write(
        `selftest: whitespace ARMATURE_PYTHON was treated as a pin: ${blankList.join(", ")}\n`
      );
      process.exit(1);
    }
  } finally {
    if (blankSaved === undefined) delete process.env.ARMATURE_PYTHON;
    else process.env.ARMATURE_PYTHON = blankSaved;
  }
  // The pin is checked here because `npm test` is the launcher's only coverage in CI, and
  // the pin was prepended to the PATH walk rather than replacing it — a run that honours
  // the variable and a run that ignores it are indistinguishable from the outside unless
  // something asserts the candidate list itself.
  const saved = process.env.ARMATURE_PYTHON;
  try {
    process.env.ARMATURE_PYTHON = "/armature/selftest/pinned-python";
    const pinnedList = candidates();
    if (pinnedList.length !== 1 || pinnedList[0] !== "/armature/selftest/pinned-python") {
      process.stderr.write(
        `selftest: ARMATURE_PYTHON did not substitute for the search order — ` +
          `candidates were: ${pinnedList.join(", ")}\n`
      );
      process.exit(1);
    }
    process.env.ARMATURE_PYTHON = '"/armature/selftest/quoted python"';
    if (pinnedPython() !== "/armature/selftest/quoted python") {
      process.stderr.write(
        `selftest: quoted ARMATURE_PYTHON kept outer quotes: ${pinnedPython()}\n`
      );
      process.exit(1);
    }
    process.env.ARMATURE_PYTHON = "'/armature/selftest/single-quoted'";
    if (pinnedPython() !== "/armature/selftest/single-quoted") {
      process.stderr.write(
        `selftest: single-quoted ARMATURE_PYTHON kept outer quotes: ${pinnedPython()}\n`
      );
      process.exit(1);
    }
    process.env.ARMATURE_PYTHON = '""';
    if (pinnedPython() !== null) {
      process.stderr.write(
        `selftest: empty quoted ARMATURE_PYTHON was treated as a pin: ${pinnedPython()}\n`
      );
      process.exit(1);
    }
  } finally {
    if (saved === undefined) delete process.env.ARMATURE_PYTHON;
    else process.env.ARMATURE_PYTHON = saved;
  }
  if (
    isSupportedPythonVersion("3.10.14") ||
    !isSupportedPythonVersion("3.11.0") ||
    !isSupportedPythonVersion("3.14.5") ||
    isSupportedPythonVersion("3.15.0")
  ) {
    process.stderr.write("selftest: Python >=3.11,<3.15 bound check drifted\n");
    process.exit(1);
  }
  // THE TWO-QUESTION PROBE, exercised where there is no Python to exercise it with. `node`
  // itself is an executable that starts and exits non-zero for the sentinel program (`-c` is
  // `--check` and wants a file), which is precisely the shape that used to be read as "Python
  // is installed": the Store stub, a `where.exe` renamed `python.exe`, anything on PATH under
  // that name. Driven through `locate()` rather than through the probe alone, because
  // `sawInterpreter` is the operand `fail()` branches on, and the pin substitutes for the
  // whole candidate list — so this asks the real question of the real function.
  const pinSaved = process.env.ARMATURE_PYTHON;
  try {
    process.env.ARMATURE_PYTHON = process.execPath;
    const probed = locate();
    if (
      probed.exe !== null ||
      probed.sawInterpreter !== false ||
      (probed.reason !== "not-a-python" && probed.reason !== "no-sentinel")
    ) {
      process.stderr.write(
        `selftest: a non-Python executable (${process.execPath}) was read as an interpreter ` +
          `— exe=${probed.exe}, sawInterpreter=${probed.sawInterpreter}, ` +
          `reason=${probed.reason}.\n` +
          `  Someone with no Python at all would be told to pip install the toolkit, with no\n` +
          `  pip to run it with.\n`
      );
      process.exit(1);
    }
    // Drive fail()'s four operand pairs (pinned × sawInterpreter) and assert: every
    // refusal names --node-selftest; the no-interpreter body names a Python install;
    // a pin that ran and is not a Python gets the third headline.
    const captured = [];
    const realWrite = process.stderr.write.bind(process.stderr);
    const realExit = process.exit.bind(process);
    process.stderr.write = (chunk) => {
      captured.push(String(chunk));
      return true;
    };
    process.exit = () => {};
    try {
      const pairs = [
        { pin: "/armature/selftest/pinned-python", sawInterpreter: false, reason: "not-found" },
        {
          pin: "/armature/selftest/pinned-python",
          sawInterpreter: false,
          reason: "not-a-python",
        },
        {
          pin: "/armature/selftest/pinned-python",
          sawInterpreter: true,
          reason: "not-importable",
          failedVersion: "3.13.2",
        },
        { pin: undefined, sawInterpreter: false, reason: "not-found" },
        {
          pin: undefined,
          sawInterpreter: true,
          reason: "not-importable",
          failedExe: "python",
          failedPre: [],
          failedVersion: "3.13.2",
        },
        {
          pin: undefined,
          sawInterpreter: true,
          reason: "unsupported-python",
          failedExe: "python",
          failedPre: [],
          failedVersion: "3.10.14",
        },
      ];
      for (const shape of pairs) {
        if (shape.pin === undefined) delete process.env.ARMATURE_PYTHON;
        else process.env.ARMATURE_PYTHON = shape.pin;
        captured.length = 0;
        fail({
          exe: null,
          pre: null,
          sawInterpreter: shape.sawInterpreter,
          reason: shape.reason,
          failedExe: shape.failedExe ?? null,
          failedPre: shape.failedPre ?? null,
          failedVersion: shape.failedVersion ?? null,
        });
        const body = captured.join("");
        if (!body.includes("--node-selftest")) {
          throw new Error("fail() no longer names --node-selftest in the refusal");
        }
        const pinnedNotFound = shape.pin !== undefined && shape.reason === "not-found";
        const expectsPythonDownload =
          shape.reason === "unsupported-python" || (!shape.sawInterpreter && !pinnedNotFound);
        if (expectsPythonDownload && !/python\.org\/downloads/i.test(body)) {
          throw new Error("no-interpreter / unsupported-version refusal omits python.org");
        }
        if (!expectsPythonDownload && /python\.org\/downloads/i.test(body)) {
          throw new Error("refusal unexpectedly points at python.org");
        }
        if (
          shape.reason === "not-a-python" &&
          !body.includes("it ran, and it is not a Python interpreter")
        ) {
          throw new Error(
            "not-a-python pin no longer gets the ran-but-not-Python sentence"
          );
        }
        if (shape.reason === "unsupported-python" && !body.includes("3.11-3.14")) {
          throw new Error("unsupported-python refusal omits supported 3.11-3.14 range");
        }
        if (
          shape.pin === undefined &&
          shape.reason === "not-importable" &&
          (!body.includes("python (Python 3.13.2)") ||
            !body.includes("python -m pip install armature-studio"))
        ) {
          throw new Error(
            "unpinned not-importable refusal omits probed candidate/version or -m pip install"
          );
        }
      }
    } catch (e) {
      process.stderr.write = realWrite;
      process.exit = realExit;
      process.stderr.write(`selftest: ${e.message}\n`);
      process.exit(1);
    } finally {
      process.stderr.write = realWrite;
      process.exit = realExit;
      process.env.ARMATURE_PYTHON = process.execPath;
    }
  } finally {
    if (pinSaved === undefined) delete process.env.ARMATURE_PYTHON;
    else process.env.ARMATURE_PYTHON = pinSaved;
  }
  // The signal mapping, checked here because `npm test` is the launcher's only coverage in
  // CI and there is no Python to kill on a runner. A launcher that honours the convention
  // and one that collapses every signal into 1 are indistinguishable from outside unless
  // something asserts the mapping itself — the same reason the pin is checked above.
  const mapping = [
    ["SIGKILL", 137],
    ["SIGTERM", 143],
    ["SIGINT", 130],
  ];
  for (const [name, expected] of mapping) {
    const got = exitCodeFor(null, name);
    if (got !== expected) {
      process.stderr.write(`selftest: ${name} maps to ${got}, not ${expected}\n`);
      process.exit(1);
    }
  }
  // The half that must not move while the half above is added: the child's own exit code
  // still reaches the caller, and a refusal (2) is still distinct from a crash (1).
  if (exitCodeFor(0, null) !== 0 || exitCodeFor(2, null) !== 2 || exitCodeFor(1, null) !== 1) {
    process.stderr.write("selftest: the child's exit code no longer reaches the caller\n");
    process.exit(1);
  }
  const reported = mapping.map(([name, code]) => `${name}=${code}`).join(", ");
  // Launcher blurb content — the absent-toolkit --help intercept is production code below;
  // assert the text here so a truncated blurb fails npm test without needing a second locate().
  {
    const helpOut = [];
    const realWriteOut = process.stdout.write.bind(process.stdout);
    process.stdout.write = (chunk) => {
      helpOut.push(String(chunk));
      return true;
    };
    try {
      printLauncherHelp();
    } finally {
      process.stdout.write = realWriteOut;
    }
    const body = helpOut.join("");
    const missingCmd = CLI_SUBCOMMANDS.map(([n]) => n).find(
      (n) => !new RegExp(`\\b${n}\\b`).test(body)
    );
    if (
      !body.includes("Node launcher") ||
      !body.includes("usage: armature") ||
      !body.includes(`Node ${NODE_BOUNDS}`) ||
      !body.includes(`Python ${PYTHON_BOUNDS}`) ||
      !body.includes("--node-selftest") ||
      !body.includes("--launcher-help") ||
      !body.includes("--launcher-json") ||
      !body.includes(`pip install ${PYPI}`) ||
      !body.includes("export ARMATURE_PYTHON=") ||
      !body.includes("$env:ARMATURE_PYTHON") ||
      missingCmd
    ) {
      process.stderr.write(`selftest: printLauncherHelp blurb incomplete:\n${body}\n`);
      process.exit(1);
    }
  }
  {
    if (
      !hasLauncherJsonFlag(["--launcher-json"]) ||
      !hasLauncherJsonFlag(["check", "--launcher-json"]) ||
      hasLauncherJsonFlag(["verify", "graph.json", "--", "--launcher-json"])
    ) {
      process.stderr.write("selftest: hasLauncherJsonFlag pre-`--` interception drifted\n");
      process.exit(1);
    }
    const jsonPinSaved = process.env.ARMATURE_PYTHON;
    try {
      process.env.ARMATURE_PYTHON = "/armature/selftest/missing-python";
      const missPayload = buildLauncherJson();
      if (
        typeof missPayload.launcher_version !== "string" ||
        missPayload.launcher_version.length === 0 ||
        missPayload.node_version !== process.version ||
        missPayload.platform !== process.platform ||
        missPayload.python_bounds !== PYTHON_BOUNDS ||
        missPayload.node_bounds !== NODE_BOUNDS ||
        missPayload.armature_python?.raw_set !== true ||
        missPayload.armature_python?.pinned !== "/armature/selftest/missing-python" ||
        missPayload.armature_python?.path_state !== "missing" ||
        missPayload.resolved !== false ||
        missPayload.selected !== null ||
        missPayload.reason !== "not-found" ||
        !Array.isArray(missPayload.attempts) ||
        missPayload.attempts.length !== 1
      ) {
        process.stderr.write(
          `selftest: buildLauncherJson missing-pin shape drifted: ${JSON.stringify(missPayload)}\n`
        );
        process.exit(1);
      }

      process.env.ARMATURE_PYTHON = process.execPath;
      const nonPyPayload = buildLauncherJson();
      if (
        nonPyPayload.armature_python?.path_state !== "file" ||
        nonPyPayload.resolved !== false ||
        nonPyPayload.selected !== null ||
        (nonPyPayload.reason !== "not-a-python" && nonPyPayload.reason !== "no-sentinel")
      ) {
        process.stderr.write(
          `selftest: buildLauncherJson non-Python shape drifted: ${JSON.stringify(nonPyPayload)}\n`
        );
        process.exit(1);
      }

      process.env.ARMATURE_PYTHON = path.dirname(process.execPath);
      const dirPayload = buildLauncherJson();
      if (
        dirPayload.armature_python?.path_state !== "directory" ||
        dirPayload.resolved !== false ||
        dirPayload.selected !== null
      ) {
        process.stderr.write(
          `selftest: buildLauncherJson directory-pin shape drifted: ${JSON.stringify(dirPayload)}\n`
        );
        process.exit(1);
      }
    } finally {
      if (jsonPinSaved === undefined) delete process.env.ARMATURE_PYTHON;
      else process.env.ARMATURE_PYTHON = jsonPinSaved;
    }
  }
  const liveCandidates = list.map((exe) => {
    const pre = argsFor(exe);
    const probe = pythonVersion(exe, pre, 1500);
    const status = probe.version
      ? `Python ${probe.version}${
          isSupportedPythonVersion(probe.version) ? "" : " (unsupported; requires 3.11-3.14)"
        }`
      : probe.reason;
    return `${formatCandidate(exe, pre)} [${status}]`;
  });
  const candidateLines = liveCandidates.map((line) => `    ${line}`).join("\n");
  process.stdout.write(
    `armature launcher ok\n` +
      `  candidates:\n` +
      `${candidateLines}\n` +
      `  signal exits: ${reported}\n`
  );
  process.exit(0);
}

// --launcher-help (anywhere before `--`) is always the short blurb; never forward it to Python.
if (hasLauncherHelpFlag(argv)) {
  printLauncherHelp();
  process.exit(0);
}

// --launcher-json (anywhere before `--`) emits deterministic probe and pin diagnostics without forwarding.
if (hasLauncherJsonFlag(argv)) {
  const payload = buildLauncherJson();
  process.stdout.write(JSON.stringify(payload, null, 2) + "\n");
  process.exit(payload.resolved ? 0 : 127);
}

const found = locate();
if (!found.exe) {
  // First-run npm users asking --help / -h (including `armature <subcommand> --help`)
  // get the launcher blurb (exit 0), not fail(). Only intercept when ARMATURE_PYTHON is
  // unset/blank; a broken explicit pin must refuse.
  if (!pinnedPython() && hasHelpFlag(argv)) {
    const pre = argvBeforeDoubleDash(argv);
    const subcommand = pre.find((tok) => !tok.startsWith("-")) ?? null;
    printLauncherHelp({ subcommand });
    process.exit(0);
  }
  fail(found);
}

// Forward everything verbatim and inherit the child's exit code, so a gate that raises in
// Python still fails the shell that called this launcher. A child that did not exit on its
// own has no exit code to inherit, so its signal is named and reported as 128 + N rather
// than erased into the crash code — see `exitCodeFor` above.
const child = spawn(found.exe, [...found.pre, "-m", "armature_core.cli", ...argv], {
  stdio: "inherit",
  shell: false,
});
const forwardSignals = ["SIGINT", "SIGTERM"];
const signalHandlers = new Map();
const detachSignals = () => {
  for (const [sig, fn] of signalHandlers) {
    process.removeListener(sig, fn);
  }
  signalHandlers.clear();
};
for (const sig of forwardSignals) {
  const onSig = () => {
    try {
      child.kill(sig);
    } catch {
      // Child may already have exited.
    }
  };
  signalHandlers.set(sig, onSig);
  process.on(sig, onSig);
}
child.on("exit", (code, signal) => {
  detachSignals();
  if (signal) reportSignal(signal);
  process.exit(exitCodeFor(code, signal));
});
// The error is carried in, not dropped: `fail(found)` with no error reports "no interpreter",
// which is a claim about a probe that had already succeeded.
child.on("error", (e) => {
  detachSignals();
  fail(found, e);
});
