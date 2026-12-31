# @mcptoolshop/armature-studio

[![npm](https://img.shields.io/npm/v/@mcptoolshop/armature-studio)](https://www.npmjs.com/package/@mcptoolshop/armature-studio)
[![PyPI](https://img.shields.io/pypi/v/armature-studio)](https://pypi.org/project/armature-studio/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/mcp-tool-shop-org/armature/blob/main/LICENSE)

![Armature — GLB-authored previz for video-diffusion generation](https://raw.githubusercontent.com/mcp-tool-shop-org/armature/main/docs/assets/logo-wide.png)

**You block the shot. The model shoots it.**

Node launcher for [`armature-studio`](https://pypi.org/project/armature-studio/) — GLB-authored
previz, control sequences and gates for video-diffusion generation.

A video model can produce motion, light and life that no renderer can. It cannot be told
*who is on screen and where they are standing*. armature supplies exactly that: a canonical
character mesh is staged and animated in headless Blender, and the render becomes a per-frame
**control sequence** the video model must obey — so AI-generated video can carry one
persistent main character whose position and pose are known every frame.

**armature is image-to-video with a GLB instead of an image.**

## Install

Requires **Node `>=18`** and **Python `>=3.11,<3.15`** (Python 3.11–3.14).

```bash
npm install -g @mcptoolshop/armature-studio
```

The toolkit itself is Python, so install that into your target interpreter too:

```bash
python -m pip install armature-studio
```

```bash
armature check
```

If you keep multiple Python environments, point the launcher at a specific interpreter binary
with `ARMATURE_PYTHON` (surrounding quotes are stripped if present):

```bash
# POSIX (sh / bash / zsh)
export ARMATURE_PYTHON=.venv/bin/python
```

```powershell
# PowerShell
$env:ARMATURE_PYTHON = '.venv\Scripts\python.exe'
```

```bat
:: Windows cmd.exe
set "ARMATURE_PYTHON=.venv\Scripts\python.exe"
```

## Sample output

```text
$ armature check
module            status
canon             ok
route_gates       ok
shotspec          ok
review_desk       ok
...

$ armature --launcher-help
armature — Node launcher for the armature-studio Python toolkit.

usage: armature [--help] [--version] [--launcher-help]
                [--launcher-json] [--node-selftest] <command> [args...]

  Requires: Node >=18, Python >=3.11,<3.15 (3.11-3.14).

  Commands (forwarded to armature-studio once installed):
    check             import every module and report what resolved (--json)
    review            MP4 Review Desk: check, export Markdown, or serve locally
    multimorph-mocap  Gate MULTIMORPH_MOCAP: multi-morphology .pmbank & 60 Hz IK
```

## Why a launcher and not a port

armature's measured pieces — the gates, the framing solves, the channel maths — are Python.
Re-implementing any of them in Node would create a second copy of a threshold, which is how a
threshold drifts. This package installs the `armature` command and forwards it, verbatim, to
the Python that holds the truth.

**It will not install Python for you and will not `pip install` anything behind your back.**
When the toolkit is missing it says which of the two things is wrong — no interpreter, or an
interpreter without the package — prints the one command that fixes it, and exits non-zero.

Point it at a specific interpreter with `ARMATURE_PYTHON` if you keep several. While it is
set it is the only interpreter tried — PATH is not searched — so a pinned interpreter without
the package refuses by name (exit 127) instead of quietly running a different install that
happens to have it.

## Commands

| Command | Purpose |
|---|---|
| `armature check` | Resolve every module and its function-local imports (`--json` for machine output) |
| `armature modules` | List installed modules, purposes, and carried gates (`--json` for machine output) |
| `armature where` | Print where the docs and Blender render scripts live |
| `armature canon {resolve,coverage,check,spend,subjects}` | Gate CANON: resolve subjects, measure coverage, check prompts, or gate spend |
| `armature gates [--gate ID] [--json]` | Map a halt receipt gate ID back to its SURFACE module |
| `armature verify <graph> [--family wan]` | Gate ROUTE/PAIR: admit a saved or API graph before spend |
| `armature spec check <spec> [--g1]` | Shot-spec schema preflight (+ optional Gate G1) |
| `armature donor check --frames <dir> --detection <json>` | Gate DONOR: grade a clip for baseline fitness before lift |
| `armature weights {check,list}` | Gate MEASURE_WEIGHT: verify measurement weights or list licence rulings |
| `armature shot measure --frames <dir>` | Tier A shot diagnostics: camera error and masked identity |
| `armature routes {check-weight,profiles,rulings,attribution}` | Inspect route_gates rulings, G1/hosted profiles, and attribution |
| `armature review --desk <dir> [--check \| --export-md]` | MP4 Review Desk: check, export Markdown, or serve locally |
| `armature arachnid` | Gate ARACHNID_MOCAP: inspect/verify ARACHNID_PMBANK_v1 |
| `armature mocap-gate` | Prepare and compare video-controlled takes or audit raw SOMA77 .npz lifts |
| `armature wan22` | Emit validated Split-Expert Wan 2.2 ComfyUI workflow JSON |
| `armature multimorph-mocap` | Gate MULTIMORPH_MOCAP: multi-morphology .pmbank & 60 Hz IK |
| `armature clip-scan` | Gate CLIP_SCAN: deformed-mesh GLB self-collision & floor scanner |
| `armature pmbank {inspect,verify}` | Gate PMBANK: unified inspector & verifier across all 7 .pmbank formats |
| `armature procedural {license-check,fit,verify,tune,compile}` | Gate PROCEDURAL: distill, tune, verify, and compile procedural mocap |

Launcher-only flags (run directly in Node without forwarding to Python):

| Flag | Purpose |
|---|---|
| `armature --launcher-help` | Print launcher usage, runtime bounds, and forwarded command overview |
| `armature --launcher-json` | Emit machine-readable JSON diagnostics for interpreter probe and pin state |
| `armature --node-selftest` | Verify candidate resolution, pin handling, and signal exit mapping |

`armature --node-selftest` needs no Python at all: it proves this file parses, probes the interpreter candidate list,
verifies that the Windows launcher keeps its `-3` and that `ARMATURE_PYTHON` replaces the search order rather than
joining it, and exits 1 with the reason on any mismatch. `npm test` runs it in CI, where Python may be absent.

## The rendering scripts are not here, deliberately

`render_turnaround.py` and its siblings run inside **Blender's own interpreter**:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

They live in the repository, where the invocation that works is the one written down.

- [Docs and handbook](https://mcp-tool-shop-org.github.io/armature/)
- [Repository and the full record](https://github.com/mcp-tool-shop-org/armature)

## License

MIT.
