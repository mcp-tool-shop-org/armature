# Contributing to armature

Thank you for contributing to `armature`.

## Development setup

- **Python:** `>=3.11,<3.15` (tested in CI on 3.11 and 3.13)
- **Node.js:** `>=18` for the `npm/` launcher (`>=22.12.0` for `site/`)
- **Optional Blender:** Required only for Blender rendering scripts (`tools/render_*.py`, `tools/stage_render.py`). All `armature_core` gates, solvers, and offline tests run under plain CPython without Blender.

Install editable dev dependencies locally (add `media` for optional bundled FFmpeg):

```bash
python -m pip install -e ".[dev]"
# Optional bundled FFmpeg (imageio-ffmpeg):
python -m pip install -e ".[dev,media]"
```

## Verification before opening a PR

Run the test suite (including `-O` assert-stripping verification with `PYTHONOPTIMIZE=1` so spawned Python subprocesses also strip `assert` statements) and packaging checks:

```bash
python -m pytest tests -q
# POSIX:
PYTHONOPTIMIZE=1 python -O -m pytest \
  tests/test_ci_workflows.py tests/test_packaging.py \
  tests/test_gates.py tests/test_fuzz_corpus.py -q
```

```powershell
# PowerShell:
$env:PYTHONOPTIMIZE='1'
python -O -m pytest `
  tests/test_ci_workflows.py tests/test_packaging.py `
  tests/test_gates.py tests/test_fuzz_corpus.py -q
Remove-Item Env:PYTHONOPTIMIZE
```

Fast targeted verification (skips site and packaging legs, records `PASS_PARTIAL`):

```bash
python verify.py --no-site --no-package --filter <expr>
```

Cross-platform verification (Linux, macOS, Windows Python `>=3.11,<3.15`):

```bash
python verify.py --pip-audit
```

On Windows PowerShell 7.4+, `verify.ps1` runs the same four legs:

```powershell
pwsh -NoProfile -File .\verify.ps1 -PipAudit
```

## Community & Governance

- Participation is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Maintainer authority, review rules, and OpenSSF `#17830` / OSPS Baseline evidence live in [GOVERNANCE.md](GOVERNANCE.md).

## Fuzzing

Pure-CPU fuzz harnesses for `armature_core` parsers, gates, and maths live under `fuzz/`:

- `fuzz/fuzz_armature.py` — `PythonAtheris` harness (`atheris.Setup` / `atheris.Fuzz`)
- `fuzz/targets.py` — shared pure-CPU target dispatchers (no GPU, CUDA, Blender, or network calls)
- `tests/test_fuzz_corpus.py` — deterministic offline corpus and regression tests run in CI

## Engineering & security rules

- Follow the invariants in [docs/engineering-rules.md](docs/engineering-rules.md): gates must `raise` typed `ArmatureError` subclasses carrying structured evidence (never bare `assert`s).
- Never commit secrets, tokens, `.env`, `.npmrc`, `.pypirc`, or generated binary artifacts (`*.png`, `*.mp4`, `*.glb`).
- Report security vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
