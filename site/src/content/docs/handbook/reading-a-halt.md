---
title: Reading a halt
description: What every armature instrument prints when it refuses, waits or finishes — the exit codes, the halt line, the clause vocabulary, and how to run the suite that holds them.
sidebar:
  order: 4
---

Every instrument under `tools/` is a script an operator runs, and the whole of what it says to that
operator was standardized in the health run of 2026-09-03 to 09-06 and extended through v0.11.0.
This page describes the contract on the rig, on a CI runner, and inside
Blender's own interpreter; the suite holds every sentence of it as a census, so a tool that drifts
from it fails a test by name.

## Exit codes

| exit | meaning | what you see |
|---|---|---|
| **0** | the tool did what it says | one success sentinel earned by an effect — `BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, … — on stdout |
| **2** | a deliberate refusal: a gate fired, a premise failed, an argument was refused | one `<TOOL>_HALT {json}` line on stdout, nothing written that the refusal guards |
| **1** | a crash: an error the tool did not anticipate | one `<TOOL>_HALT {json}` line, a traceback on stderr |

Never key on the exit code alone under `blender -b -P`: Blender exits 0 when a script's exception
propagates, which is why the 21 top-level `bpy` tools print the same halt line through a local handler
(`stage_render.py`, the 22nd Blender-reaching tool, prints it through `run_tool_main`) and five of the
rig tools also write a `halt.json` beside the outputs they did not produce.

## The halt line

A refusal or a crash prints exactly one line of the form `<TOOL>_HALT {json}`. The record carries six
keys:

```json
{"tool": "encode_control", "outcome": "REFUSED — the tool declined to proceed", "gate": "ENCODE",
 "error": "EncodeRefusal", "message": "…what was measured, which clause fired, what to change…",
 "evidence": {"clause": "ffmpeg_exceeded_the_time_bound", "bound_s": 220.0, "elapsed_s": 220.4,
              "binary": "ffmpeg", "input": "out/depth", "partial": ["out/c.mkv (1.2 MB)"]}}
```

- `outcome` is one of three sentences: `HALTED — a gate fired`, `REFUSED — the tool declined to proceed`,
  `FAILED — an unhandled error`.
- `message` is the refusal's own prose, written for a person: what was measured (the value, the path,
  the frame, the file), which clause fired, and what to change (a flag, a file, a value).
- `evidence.clause` is the machine-readable word a caller branches on. The clause vocabulary —
  **1,421** registered clauses in `tests/test_refusal_clauses.py` (`RECORDED_CLAUSES`, grown from
  698 words at v0.4.0 across Stage D, post-v0.5.0 gates, v0.6.0, and v0.7.0–v0.8.0 `external_rig`/`creature_arc` to 1,306, plus 12 Round-2 real-asset certification, 10 v0.9.0 `rig_audit`/`mocap_retarget`, 23 v0.10.0 Sprint 88+89 canon, 15 v0.11.0 Sprint 90 `multimorph_mocap`, 29 v0.11.0 Sprint 91 / Stage A hardening, 14 Stage C defensive-guard clauses, and 12 Wave 14 `clip-scan`/`pmbank` CLI clauses) — is pinned by equality; an unregistered
  clause fails the suite.
- The record is strict JSON with the tool's prose left as prose; where the terminal's encoding cannot
  carry a character, that character falls back to a `\uXXXX` escape rather than the line failing to
  print, and the exit code is unaffected either way.

The one implementation of the CPython contract is `armature_core.parts.run_tool_main`; its docstring
is the specification, and **59 `tools/*.py` modules** call `run_tool_main` (all **58** plain-CPython
tools — 58/58 — plus `stage_render.py`). The recorded exceptions are the 21 top-level `bpy` scripts
under `tools/` (which run local Blender-side halt handlers) and the three standalone clean-room
scripts under `.github/actions/clean-room/` (`classifier_gate.py`, `lazy_import_probe.py`, and
`sbom_emit.py`), which run where `armature_core` cannot be imported.

## Three refusals you will meet

**A tool that would write over an earlier run's artefacts** — a build's graph and record, a render's
frames — refuses with the clause `output_already_exists` and names them; a build names both files and
both digests. `--overwrite` replaces them, and the success record then carries `out_dir_pre_existed`
and `overwrote`. The one spend builder that sits under Gate CANON's `out_dir_not_empty` refuses a
non-empty `--out` one gate earlier and takes no flag.

**A tool that waits** — an encode, a decode, a render, a download — prints a lowercase progress line
to stderr before and after the wait, and per item where the work is countable:

```text
stage_render frames 7/81  elapsed 12.3s  bound none
fetch_run download 0/12  elapsed 0.0s  bound 660s -> outputs/E13/runs/A1
```

stdout still carries only the one success or halt line, so a wrapper that keys on stdout sees
nothing new. Every subprocess carries a bound derived from the work — an encode from its frame count,
a decode from the file's bytes, a download from its job count and throttle — and a bound that is
reached is a refusal by name (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`)
that names the partial work on disk and never retries: on the paid path a retry spends credits that
have no compensator.

**A gate that fires after the output directory exists** says so: the refusal names the directory,
says it holds partial work and is not a result, and says the supported next step. The control-sequence
exporter distinguishes a write failure inside the run (`control_sequence_write_failed`, with the errno,
the path, the frame reached and the total) from an unreadable spec or asset
(`spec_or_asset_path_unreadable`).

## `--help` and the installed CLI

The installed `armature` CLI (`armature_core.cli`) exposes **19 top-level subcommands**, each
answering `--help`: `check`, `modules`, `where`, `gates`, `canon` (`resolve`, `coverage`, `check`,
`spend`, `subjects`), `verify`, `spec` (`check`, `schema`), `donor check`, `weights` (`check`,
`list`), `shot measure`, `routes` (`check-weight`, `profiles`, `rulings`, `attribution`), `review`
(`--check`, `--export-md`, localhost serve), `arachnid` (`inspect`, `verify`), `mocap-gate`
(`check`), `wan22` (`emit-graph`), `multimorph-mocap` (`--inspect-pmbank`, `--pack-preset`,
`--rig-glb`, `--track-video`, `--synthesize`, `--audit-glb`), `clip-scan` (`<glb> [--json]`),
`pmbank` (`inspect`, `verify`), and `procedural` (`license-check`, `fit`, `verify`, `tune`,
`compile`). Full flags, `--json` contracts, and
npm launcher flags live
on [CLI & workflow](../cli-and-workflow/).

Under `tools/` (**80 scripts total**: **58** plain-CPython tools and **22** Blender-reaching tools):

- **CPython tools (`58/58` on `run_tool_main`):** All **54** argparse-based CPython instruments answer `python tools/<name>.py --help` with one sentence saying what it does and to whom, text on every flag that reaches an operator, `choices=` where a value set exists, the default named where a default matters, and an `--help` epilogue (`epilog=`) naming the route, gate, or refusal contract.
- **Spend and network boundary:** `canon_gate` and the seven `canon_spend` payload builders sit beside `gate_saved_graph`, `build_submit_payload.py` (`Gate SUBMIT` / `Gate CEILING_BUDGET`, the one dry-run / ceiling-gated Comfy Cloud submitter), `build_uploads_payload.py` (`Gate UPLOAD`, the only other network writer in the repo, authoring the `--uploads` maps six builders require via `--dry-run` SHA-256 names or live `curl.exe` multipart upload), and `build_routes_payload.py` (`Gate ROUTES`, the `specs/routes.json` route catalog and dispatcher across all nine graph builders, `gate_saved_graph`, `fetch_run`, `build_submit_payload`, and `build_uploads_payload`).
- **Hand-parsed flags:** All 80 scripts under `tools/` — including the hand-parsed `--key=value` instruments (`stage_render`, `make_sheet`, `analyze_p3`, `rig_sheet_compose`, `sheet_compose`, and their Blender-side siblings) — serve `--help` / `-h` at exit 0, and each hand-parsed instrument also refuses an unknown token by name and prints its own flag set in the refusal.
- **Blender `bpy` scripts (`21` top-level + `stage_render.py`):** The 21 top-level `bpy` tools (and `stage_render.py`, which drives Blender lazily and also calls `run_tool_main`) run under `blender -b -P tools/<name>.py -- <args>`; `python tools/<name>.py` on a top-level `bpy` script fails with `No module named 'bpy'`. The snapshot inventory is in [docs/tools.md](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/tools.md), generated from the docstrings.

## Running the suite

```bash
python -m pytest -q                  # from the repo root, on the repo venv — never a system Python
python verify.py --pip-audit         # tests, -O leg, clean rooms, site build
pwsh -NoProfile -File .\verify.ps1   # Windows PowerShell 7.4+ equivalent
```

Six environment levers, all optional:

- `PYTHONPATH` (or `ARMATURE_RECORD_INDEX`) pointing at the sibling `record-index` working copy
  (the index tests skip by name without it).
- `ARMATURE_BLENDER` — the Blender executable the Blender-driving fixtures run (without it those
  tests skip visibly).
- `ARMATURE_GIT` — the `git` executable invoked by packaging tests.
- `ARMATURE_FFMPEG` — overrides FFmpeg binary resolution in `tools/encode_control.py`
  (`ARMATURE_FFMPEG` > `imageio-ffmpeg` > `PATH`; on Intel macOS `darwin`/`x86_64`, `imageio-ffmpeg`
  is skipped because the `0.6.0` wheel carries `--enable-nonfree`, so set `ARMATURE_FFMPEG` or place
  a clean `ffmpeg` on `PATH`).
- `ARMATURE_TWIN_PROMPT_JSON` — path to the E33 twin-prompt JSON read by
  `build_animate_payload.identity_clause` (defaults to `../facet/docs/experiments/E33-twin-prompts-r3.json`
  relative to the repo checkout).
- `ARMATURE_E09_PROVENANCE` — path to the E09 previz `render_provenance.json` fixture (defaults to
  `outputs/E09/b2-a3-render-lifted/render_provenance.json`).

CI's exact recipe is the `python-tests` job in `.github/workflows/ci.yml`, on Python 3.11 and 3.13
(with `--fail-under=80` line coverage on Python `3.13`). Both `verify.py` (cross-platform stdlib Python)
and `verify.ps1` (Windows PowerShell 7.4+) run the suite twice (once under `-O`, because a gate that
an optimiser flag can delete is not a gate), build and clean-room install the Python and npm packages,
and audit and build the site:

- `--filter <expr>` / `-Filter <expr>` passes `-k <expr>` to `pytest` in both the normal and `-O` legs and records
  `overall: "PASS_PARTIAL"` rather than `"PASS"`.
- `--json` / `-Json` emits the verification receipt JSON object to stdout after writing
  `outputs/verify/<stamp>.json`.
- `--pip-audit` / `-PipAudit` runs the opt-in `pip-audit` advisory check at the start of the tests leg.
- `--no-site` / `-NoSite` and `--no-package` / `-NoPackage` skip the site leg or packaging clean-room leg when iterating locally
  (not a full verify).

As of **v0.11.0**, the suite exceeds **8,800 tests** (historical CI baseline at **v0.8.0**: **8,615 passing tests**,
`132` skipped, `83.23%` line coverage in Python `3.13` Linux CI; `1,117 passed, 8 skipped` under `-O`;
previously 8,631 / 78 at v0.6.2, 8,602 at v0.6.0, 8,051 / 59 at v0.5.0, 7,811 / 66 after Stage D, and 7,538 / 64 at v0.4.0).

Two things the suite holds that are easy to break from outside: every `<TOOL>_HALT` line must be
strict JSON, and a tool's success token must be the one its halt token pairs with — a second all-caps
token printed outside the handler (a progress line spelled `STAGE_RENDER_PROGRESS`, say) reads as a
second sentinel and fails the pairing census. That is why progress goes to stderr in lowercase.
