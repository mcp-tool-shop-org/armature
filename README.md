<p align="center">
  <a href="README.md">English</a> | <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/mcp-tool-shop-org/brand/main/logos/armature/readme.png" alt="armature — you block the shot, the model shoots it" width="820">
</p>

<p align="center">
  <a href="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml"><img src="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://pypi.org/project/armature-studio/"><img src="https://img.shields.io/pypi/v/armature-studio" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/@mcptoolshop/armature-studio"><img src="https://img.shields.io/npm/v/%40mcptoolshop/armature-studio" alt="npm"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License"></a>
  <a href="https://mcp-tool-shop-org.github.io/armature/"><img src="https://img.shields.io/badge/Landing_Page-live-blue" alt="Landing Page"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/mcp-tool-shop-org/armature"><img src="https://api.scorecard.dev/projects/github.com/mcp-tool-shop-org/armature/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/en/projects/17830"><img src="https://www.bestpractices.dev/projects/17830/badge" alt="OpenSSF Best Practices"></a>
</p>

# armature

**You block the shot. The model shoots it.**

**[Landing page & handbook →](https://mcp-tool-shop-org.github.io/armature/)**

A video model can produce motion, light and life that no renderer can. It cannot be told *who
is on screen and where they are standing*. armature supplies exactly that: a canonical
character mesh is staged and animated in headless Blender, and the render becomes a per-frame
**control sequence** the video model must obey — so AI-generated video can carry one persistent
main character whose position and pose are known every frame.

**armature is image-to-video with a GLB instead of an image.** Everything spatial is authored,
and the model paints life over it. The deliverable is footage — film, cutscenes, character
poses and movement, any shot at all. A game is one consumer of that footage, never the
boundary of the tool.

Stage your character in Blender. Render the control sequence. Let the video model paint the life
over it. Structure comes from geometry you own; life comes from the model; identity is a named,
versioned thing that rides in the prompt and the reference stack — never an accident of a lucky
frame.

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## Install

```bash
pip install armature-studio
```

```bash
npm install -g @mcptoolshop/armature-studio   # the same command, as a launcher
```

```bash
armature --help
armature check
armature canon --help
armature verify --help
armature weights --help
armature shot measure --help
armature routes --help
armature review --help
armature arachnid --help
armature mocap-gate --help
armature wan22 --help
armature multimorph-mocap --help
armature clip-scan --help
armature pmbank --help
armature procedural --help
```

The installable package is **`armature_core`** — the gates, the framing and turnaround solvers,
the shot-spec contract, the channel maths and the payload builders. Every one of them imports
under a plain CPython, which is what lets them be tested, and packaged, without Blender present.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**The rendering scripts are not console entry points, and that is deliberate.**
`render_turnaround.py`, `stage_render.py` and their siblings run inside **Blender's own
interpreter** — a console script on your Python could not import `bpy` and would fail on its
first line, so shipping one would be a promise the package cannot keep:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

They stay here in the repository, where the invocation that works is the one written down.
`armature_core.blender_scene` is the single module that imports `bpy`; `armature check` reports
it as `needs-blender` rather than as a defect. `check` states what is true of the install you
ran it from, not merely what imports: it resolves the function-local imports too, so a source
checkout or a `--no-deps` install missing OpenCV, Pillow or matplotlib reports `needs-cv2` /
`needs-PIL` rows, prints `UNRESOLVED:` and exits 1 — where it once printed "all modules
resolved" on an install whose drawing functions could not run. A failing row prints the
exception type and message; `--json` carries the same rows under `module_rows`.

The npm package is a **launcher, not a port**: re-implementing a threshold in a second language
is how a threshold drifts, so it forwards to the Python that holds the truth, and refuses —
loudly, non-zero, with the one command that fixes it — rather than installing anything on your
behalf.

---

## State: the thesis is measured at product level

Founded **2026-08-10**. Thirteen experiments closed and the thesis has moved from *under test*
to **measured at product level**: the character has danced on screen driven from his own rig
and free, a handed world holds to the last frame on two seeds (E12), and **identity now
survives a hosted, human-trained tier fed nothing but authored references** (E13) — all
judged by the maintainer's eye. The founding-arc audit is at
[docs/audit-first-arc.md](docs/audit-first-arc.md); the posture since 2026-08-12 is a learning
monorepo — experiments prove paths, no route is canon by momentum ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| Area | Summary |
|---|---|
| Experiments | **E01–E14 closed** (E05 withdrawn on a falsified premise) — control arc, rig repair, first painted shot, free-route world, composed identity lock, and LoRA bake-off. |
| Routes | **Three measured routes** — **driven** (parked, licence-clear), **free** (6.0 / uni_pc baseline + LoRA lever), and **composed** (graduated by E13, disclosed in spec). |
| Spend | 22 founding probes at 4 credits each; E08–E12 metered **0 credits** (GPU-hour billing); E13 spent inside 424–844 partner credits; E14 metered **0 partner credits**. |
| Licence map | Every adopted dependency carries a **retrieved licence document** (UNVERIFIED = NO); third-party tiers add **per-route disclosure** (maintainer decision, 2026-08-12). |
| Spend gates | **Gate CANON** refuses paid submissions whose subject cannot be matched against a machine-readable canon, firing **before** the output directory is created. |
| Tests | Latest CI full-suite run (`v0.12.1`, 2026-12-29): **8,772 passing** (`130` skipped, `85.89%` line coverage across `tools/`; `1,136` passing under `-O`); CI enforces `>=80%` on Python `3.13` and `-O` parity. |
| Status | **v0.12.1** (manifest target, pending tag cut; `v0.12.0` is the latest cut git tag) — 19-subcommand CLI targeting 60 `SURFACE` modules (`59` CPython + `blender_scene`). |

- **Experiments detail:** control arc (`E01–E06`), rig repair + skeleton approval (`E07`), **first painted shot** (`E08`), clean-chain baseline (`E09`), densified driving (`E10`), no-control hard fail (`E11`), **free-route world** at 6.0 / `uni_pc` (`E12`), **composed route** identity lock (`E13`, dispatched, halted at zero spend, repaired, re-armed, run, and closed inside one date; reference grounds steer model-decided worlds), and **LoRA scene-lever** bake-off (`E14`: both style LoRAs bind on derivative weights; figure holds on `technically_color` and fails on the photo-real pair; winner carries an unresolvable served-file tier and a credit obligation).
- **Routes detail:** **driven route** (rig-rendered AAPose sticks → Animate; proven at shot level, parked, licence-clear for unpark), **free route** (GLB-authored start frame → camera tier at 6.0 / `uni_pc`; identity holds unanchored, handed world holds on two seeds, LoRA scene-lever measured in E14), **composed route** (authored references into a hosted identity-lock tier — identity-locked, model-decided cinematography with worlds steered by references; disclosure note in spec).
- **Gate CANON detail:** checks both directions (prompt covers canon; everything in prompt *is* canon), treating a null occupant as a **hole rather than an absence**, inside each of the seven payload builders. `--no-canon` on a subject that *has* canon is refused; every spend prints `[canon] ARMED: <subject>` or `[canon] UNGATED: <subject> — <census row reason>` and records the verdict under `gates.CANON`.
- **Tests detail:** `8631` is up from `8602` at `v0.6.0` after adding `v0.6.1` `fuzz/` corpus tests and `v0.6.2` `verify.py`, cross-platform `curl`, and front-door parity tests. Post-`v0.6.2` suites (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk`, Sprint 91 collision tests, and `procedural`) are re-measured by CI / serial verify before tagging `v0.12.0`; rig-local assets skip visibly.
- **Status detail:** adds Arc 0 + Arc 1 symbolic `SO(3)` procedural motion distillation & `CUBICSPLINE` compiler (`procedural`), Sprint 91 zero-clip GLB collision suite, multi-morph/arachnid/humanoid locomotion & mocap gates, local Wan 2.2 driver, and OpenSSF `#17830` / `80%` CI coverage ratchet. Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open. See below, [CHANGELOG.md](CHANGELOG.md), and [docs/tools.md](docs/tools.md).

### Current capabilities (`v0.12.1` manifest target)

- **Procedural AI-mocap distillation & `CUBICSPLINE` compilation (Arc 0 + Arc 1):** pre-download/pre-inference mocap backend license gate (`Gate PROCEDURAL`), geodesic `SO(3)` Fréchet-mean + shared-phase Fourier / adaptive cubic Hermite / spring-damper symbolic motion distillation (`ProceduralMotionSpec`), immutable symbolic parameter tuning (`tune`), and glTF 2.0 Appendix C `CUBICSPLINE` + `v0x0086` `.pmbank` compilation (`procedural` / `armature procedural {license-check,fit,verify,tune,compile}`).
- **Collision & garment simulation (Sprint 91):** all-parts deformed-mesh GLB triangle intersection scanner (`glb_clip_scanner` / `armature clip-scan`, Gate `CLIP_SCAN`), purified 24-bone coat/buckle/crease drape + `enforce_zero_clip_coat_over_legs` (`garment_sim`), and `100%` rigid bracer/pauldron coupled `SO(3)xR^3` HEMA wrist-cone IK (`self_collision_ik`).
- **Multi-morphology & arachnid locomotion:** quadruped/serpent/winged-biped `.pmbank` codecs (`1,280 B` / `1,184 B` / `1,408 B`), silhouette video kinematics tracker, geodesic dual-contouring rig compilers (`FACET-DOGFOOD-04..07`), 60 Hz Hard-IK multi-clip synthesizers + deformed-mesh LBS auditor (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`), and 8-leg arachnid mocap + `ARACHNID_PMBANK_v1` (`1,052 B`) + 6-gate radial claw IK (`arachnid_mocap`, Gate `ARACHNID_MOCAP`).
- **Humanoid mocap, rig auditing & baking:** 3-rocker reverse-foot solver & vestibulo-ocular head stabilization (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + multi-cycle ensemble `.pmbank` distiller (`mocap_quality_gate`), multi-backend character rig grading (`rig_audit`), LBS FK deformation stress testing (`pose_check`), closed-form five-finger cylindrical weapon grasp (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flow / 60 Hz multi-clip glTF baking / `1,584 B` Troje `K=8` `.pmbank` procedural math (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), hybrid UE5 / `SOMA77` video-lift retargeting (`mocap_glb_retarget`, `mocap_retarget`), external GLB rig ingestion (`external_rig`), and C1 creature/ship motion arcs (`creature_arc`).
- **Local studio tooling & engineering hygiene:** pure-stdlib Split-Expert local Wan 2.2 A14B driver (`wan22_local_driver`), localhost MP4 Review Desk with synchronized A/B compare & `B` frame bookmarks (`review_desk`), unified 7-format `.pmbank` inspector/verifier (`pmbank_inspect` / `armature pmbank`, Gate `PMBANK`), cross-platform `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` CI coverage ratchet, `fuzz/` corpus, and 19-subcommand CLI targeting 60 `SURFACE` modules (`59` CPython + `blender_scene`).

### What is measured (the current arc)

- **Identity holds** — driven (E08: the face reads as the twin's through the shot) *and*
  unanchored (E11 wave 1: every feature to the last frame with no reference, no clip-vision,
  no driving signal). The maintainer's eye is the verdict of record on both.
- **The camera obeys explicit control to one pixel** on the camera-tier weights (E11 wave 3) —
  and pushes in uncommanded without it (E11 wave 1).
- **Density moves the signal, not the performance** (E10) — resampling smooths steps 41 %,
  the performance 8.6 %; adopted anyway by eye: more fps reads better.
- **A licence row is not a wiring claim** (E11 wave 2) — a mapped-Apache model and a graph that
  never loaded it produced 65 frames of noise with every gate green. Gate PAIR now exists.
- **Scene composition is seed-volatile** (E10 / E11) — identical text re-composed the world
  wholesale across seeds. **A scene claim needs two seeds before it is a property.**
- **A handed world holds** (E12) — a real room in the start frame survives to the last frame
  on two seeds on the camera tier, one-variable-attributed to the start image by field diff.
  The same tier handed a previz void held a void (E11 wave 3): worlds are authored, then kept.
- **The catalog's 6.0 / uni_pc is the camera tier's baseline** (E12) — the inherited
  3.5 / euler premise fell to its own rung: at the catalog settings the same seeds that lost a
  head and grew a limb hold the figure to f80. The cost is named — stronger adherence pushed
  the **unscoped identity clause** onto the crowd on one seed of two; the subject-scoped
  prompt is the promoted lever.
- **Identity survives a hosted tier fed only authored references** (E13) — on wan2.7's
  reference-to-video, both arms, both seeds, the stylized wooden performer came through a
  human-trained model as the same character at the maintainer's eye. Three blind predictions
  across two sessions expected the tier to overwrite non-human structure; none was right —
  one-directional pessimism about these models is now written down as calibration doctrine.
- **Reference grounds steer model-decided worlds, and dominate seed chaos on that tier**
  (E13) — grey plates begat a grey studio, a warm bar clip begat a warm interior, and both
  seeds per arm agreed. Mechanism attribution (plate-bleed vs studio-default) honestly open
  at four generations; a property-grade claim runs under the two-seed law in a designed
  follow-up.
- **A constructed VIDEO reaches VIDEO sockets** (E13) — no upload path exists for clips, but
  81 authored frames assembled in-graph (`CreateVideo`) were accepted at a reference-video
  socket. Every VIDEO-typed input on the platform is in principle reachable from authored
  frames.

### What is not

- **Arms and hands at speed.** Still failing at f80 on both seeds at both settings (E12).
  The lever is re-scoped **presentation-first** — wrist and camera staging, from the
  maintainer's own diagnosis on the GLB (the claw is a projection artifact, not mesh damage) —
  with mesh surgery as the fallback, never the first move.
- **The camera claim on photographic worlds.** 0/81 horizon detections across all four E12
  clips is a detector wanting a seam this world does not have — registered blind before
  submission, never converted into a camera result. A **seam-free camera instrument** is owed
  before any camera number is read on a real room.
- **The narration shelf** (consult #7): beat endpoints, per-chunk prompts, video-time area
  conditioning, camera embeddings — adopted, licensed where needed, untested.

A negative answer remains a full success here — E11's hard fail bought three gates, two laws,
and the exact shape of the next work, and the roadmap said it would before any evidence arrived.

## How this repo works

- [docs/engineering-rules.md](docs/engineering-rules.md) — the engineering rules the code enforces (the license gate,
  bounded credits, gates raising rather than asserting, and visual identity judgement).
- [docs/ROADMAP.md](docs/ROADMAP.md) — the whole build, session by session, with the drift
  tripwires named in advance.
- `docs/experiments/` — every non-trivial change runs as a numbered experiment:
  **spec before the work → report after → advisor ruling last.**
- `docs/license-map.md` — the verified commercial-use map. Nothing enters the pipeline without
  a retrieved license document.

The method is inherited from [facet](https://github.com/mcp-tool-shop-org/facet), where it was paid for: in facet's founding
session six inherited claims were falsified, each in minutes, because each sat next to runnable
code. armature is downstream of facet — facet cuts and paints the figure; armature stages and
performs it.

## Running it

`armature_core` installs from PyPI (above); the **experiment record and the rendering
instruments** are this repository, cloned and run — no service, no daemon. Every instrument is
invoked directly:

```bash
# The 58 CPython instruments: measurement, sheets, payload builders
python tools/<name>.py --help
# The 22 Blender-reaching instruments (stage_render, rig_* tools, 3D renderers):
# headless only; `python tools/<name>.py` on the 21 `bpy` scripts fails with
# `No module named 'bpy'`
blender -b -P tools/<name>.py -- <args>
# Cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
python verify.py
# Windows PowerShell 7.4+ equivalent
pwsh -NoProfile -File .\verify.ps1
```

Every tool, by how it runs, with its own one-line description: [docs/tools.md](docs/tools.md)
(generated from the docstrings across all 80 top-level instruments, 2026-12-25; predates Sprint 86–91 `armature_core` library modules).

### Reading a halt

Every CPython instrument exits **0** when it did what it says, **2** on a deliberate refusal (a gate fired, a
premise failed, an argument was refused) and **1** on a crash. A refusal or a crash prints exactly one line of the
form `<TOOL>_HALT {json}` whose record carries six keys — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —
where `outcome` is one of three sentences (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — an
unhandled error`), `message` is the refusal's own text,
and `evidence.clause` is the machine-readable word a caller branches on; the clause vocabulary is held by the suite
(`tests/test_refusal_clauses.py`). Success is a sentinel the tool earns by an effect (`BUILD_PAYLOAD_OK`, `RIG_OK`,
`ENCODE_OK`, …), never the exit code alone — `blender -b -P` exits 0 when a script's exception propagates, which is
why the Blender-side tools carry the same halt line through a local handler and five of the rig tools also write a
`halt.json` beside the outputs they did not produce. The one implementation of the CPython contract is
`armature_core.parts.run_tool_main`; its docstring is the specification. The record is printed as strict JSON with the
tool's own prose left as prose; where the terminal's encoding cannot carry a character, the line falls back to a
`\uXXXX` escape for that character rather than failing to print, and the exit code is unaffected either way.

Three refusal families arrived with the Stage C pass (2026-09-06) and read the same everywhere:

- **A tool that would write over an earlier run's artefacts** — a build's graph and record, a render's frames — refuses
  with the clause `output_already_exists` and names them (a build names both files and both digests); `--overwrite`
  replaces them, and the success record then carries `out_dir_pre_existed` and `overwrote`. The one spend builder that
  sits under Gate CANON's `out_dir_not_empty` refuses a non-empty `--out` one gate earlier and takes no flag.
- **A tool that waits** — an encode, a decode, a render, a download — prints a lowercase progress line to stderr,
  `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, before and after the wait (and per item where the work is
  countable); stdout still carries only the one success or halt line. Every subprocess carries a bound derived from the
  work, and a bound that is reached is a refusal by name (`ffmpeg_exceeded_the_time_bound`,
  `downloader_exceeded_the_time_bound`) that names the partial work on disk and never retries — on the paid path a retry
  spends credits that have no compensator.
- **A gate that fires after the output directory exists** says so: the refusal names the directory, says it holds
  partial work and is not a result, and says the supported next step.

### Running the suite

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### Optional environment levers

| Variable | Purpose | Default / Fallback |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | Sibling `record-index` working copy imported by index tests | Unset (index tests skip by name) |
| `ARMATURE_BLENDER` | Blender executable used by Blender-driving test fixtures | Unset (Blender tests skip visibly) |
| `ARMATURE_GIT` | `git` executable invoked by the packaging test | System `git` on `PATH` |
| `ARMATURE_FFMPEG` | FFmpeg binary override for `tools/encode_control.py` and `wan22_local_driver.py` | Ahead of `imageio-ffmpeg` and `PATH` |
| `ARMATURE_TWIN_PROMPT_JSON` | Facet E33 twin-prompt JSON read by `build_animate_payload.identity_clause` | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | E09 previz `render_provenance.json` fixture path | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | Banked hero multi-clip GLB for `tests/test_collision_aware_glb.py` | Unset (integration tests skip) |
| `ARMATURE_CURL_BIN` | Native `curl` executable override in `tools/fetch_run.py` | `curl.exe` on Windows, `curl` on POSIX |
| `ARMATURE_PYTHON` | Python executable override for `npm/bin/armature.mjs` and `tools/render_performer.py` | `<repo>/.venv`, then `sys.executable` |
| `ARMATURE_FONT_DIR` | `os.pathsep`-separated extra font dirs searched in `tools/sheet_compose.py` | Searched before platform font dirs |
| `ARMATURE_INDEX_DB` | SQLite index path override in `tools/armature_index.py` | `docs/index/armature.db` |

CI's exact recipe is the `python-tests` job in `.github/workflows/ci.yml`; `verify.py` (cross-platform) and `verify.ps1` (Windows PowerShell 7.4+) run the same suite twice (once under `-O`) and then build the package and install it into two clean rooms (wheel and sdist).

A seed spec's `ceiling` block carries the numbers that bind — `submissions`, the per-arm or per-wave split,
`counted_in`, `note`. The correction history behind them has one home at
[specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (moved there from eight identical
in-spec copies on 2026-09-06; `specs/*.json` went from 80,321 to 45,585 bytes).

| Runtime | Requirement |
|---|---|
| Platform | Windows 11 on the rig (Omen 45L, RTX 5090). The hermetic tests also run on `ubuntu-latest` in CI; Blender-dependent tests **skip visibly** where Blender is absent rather than passing silently |
| Python | `>=3.11,<3.15` per package metadata; CI runs `3.11` and `3.13`, the rig venv runs `3.14`. Runtime dependencies install via `pip install armature-studio`; dev/test tooling via `pip install -e ".[dev]"`. |
| Blender | 5.2, headless only. A live GUI session produces artifacts with no recorded parameters, and a recipe that does not reproduce its output is not a recipe |
| Node | the `armature` launcher (`npm/`) is tested on 18 and 22 in CI; the site under `site/` builds on 22 |
| Generation | runs on Comfy Cloud and is submitted by the operator; rendering and measurement run locally |

- **Python dependencies:** `pip install armature-studio` installs `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy`, and `pygltflib` — the runtime dependencies the code actually imports (declared since the wave-3 health pass; a clean install used to import `armature_core` and fail on its first drawing call).
- **Dev extras (`pip install -e ".[dev]"`):** adds `pytest`, pinned `opencv-python-headless==5.0.0.93` and `matplotlib==3.11.2` for byte-stable pose-raster tests, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3`, and `setuptools>=83.0.0,<85`.

Absolute rig paths are baked into many tools and docs — they are not secrets, but they do
mean most instruments will not run unmodified on another machine.

## Standing rules that shape everything here

**No non-commercial models, ever — including in experiments.** CC-BY-NC, research-only and
academic-only licenses are banned outright. A conclusion drawn on a banned model is a
conclusion that has to be thrown away, so it never starts.

**Metrics are diagnostics; the maintainer judges.** Whether the figure on screen is the same
character is canon, and no metric approximates it. Every generating experiment builds a
**control | output | reference | provenance** sheet before a single number is quoted.

**Cloud credits are bounded before they are spent.** Spent credits have no undo, so every spec
states its ceiling per arm in advance.

**Routes disclose what rides with them** (the maintainer's decision, 2026-08-12). Any route
through a third-party tier documents its providers' data-use and training posture, its
AI-content disclosure duties and its watermark policy, grounded in the licence map's fetched
documents. Fully-local routes state that nothing leaves the rig. A route without its
disclosure note is not complete — the first application rides E13's spec.

## Trust and threat model

The full policy is [SECURITY.md](SECURITY.md), measured against the tree rather than asserted.
The short form:

- **Data touched** — meshes, renders, videos, images and JSON on local disk, at paths you pass
  on the command line, plus `docs/index/armature.db`, a SQLite index *derived* from this repo's
  own markdown. Canonical assets are consumed read-only from sibling trees and never written to.
- **Data NOT touched** — no credentials of any kind live in this repository: none are stored in
  tracked files, and a sweep of every tracked file for provider-prefixed keys, tokens,
  private-key blocks and inline secret assignments returns zero matches. When you explicitly
  invoke live upload/submission (`build_uploads_payload.py` / `build_submit_payload.py --live`),
  your `COMFY_CLOUD_API_KEY` is read from the environment and passed to `curl -K -` (`curl.exe`
  on Windows, `curl` on POSIX) over stdin only (never argv, never written to disk). **No telemetry, analytics or usage counting**
  is collected or sent; there is no opt-out because there is nothing to opt out of.
- **Network egress** — zero third-party networking libraries are imported anywhere in `tools/`
  (`tests/test_packaging.py:34` carries one metadata-only exception, `import requests.utils` for
  `NETRC_FILES`, with zero network calls). Four cloud-route tools shell out to native `curl` (`curl.exe` on Windows, `curl` on POSIX) over HTTPS only when invoked (`fetch_run.py`,
  `fetch_t2v_run.py`, `build_uploads_payload.py`, and `build_submit_payload.py --live`);
  `build_routes_payload.py` delegates to those tools with no separate network path.
  Two opt-in local studio modules (`review_desk.py` and `wan22_local_driver.py`) use Python stdlib HTTP bound to `127.0.0.1` by default when explicitly invoked by the operator.
  Nothing else here makes a network call.
- **Permissions** — ordinary user permissions. No elevation, no service installation, no
  registry or system-settings writes.
- **The sharp edges, disclosed rather than claimed away** — file operations are not sandboxed;
  a tool writes wherever its arguments say. Unexpected failures print a raw traceback.
  Deliberate refusals do not: every gate raises a typed error carrying the measurement that
  fired it, and **none of them is an `assert`** — the suite runs a second time under `-O` in CI
  to prove they still raise.
- **Support status** — `main` is the only supported state. Tagged releases exist (`v0.12.1`
  is the current manifest target, pending tag cut; `v0.12.0` is the latest cut git tag); there is no backport policy and no SLA.

**Governance & community.** [GOVERNANCE.md](GOVERNANCE.md) documents maintainer authority,
release signing, and the OpenSSF Best Practices (`projects/17830`) / OSPS Baseline evidence map.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopts Contributor Covenant v2.1.

**Ship gate.** [SHIP_GATE.md](SHIP_GATE.md) carries the hard gates A–D as they actually stand,
with every line either checked with its evidence or skipped with the reason on its merits. The
soft-gate identity items are all checked.

## License

MIT — see [LICENSE](LICENSE). The license of any *model* used through this tool is a separate
question, tracked in `docs/license-map.md`.
