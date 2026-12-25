<p align="center">
  <a href="README.md">English</a> | <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/mcp-tool-shop-org/brand/main/logos/armature/readme.png" alt="armature — you block the shot, the model shoots it" width="820">
</p>

<p align="center">
  <a href="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml"><img src="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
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

## Install

```bash
pip install armature-studio
```

```bash
npm install -g @mcptoolshop/armature-studio   # the same command, as a launcher
```

```bash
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

| | |
|---|---|
| Experiments | **E01–E14 closed** (E05 withdrawn on a falsified premise) — the control arc (E01–E06) · rig repair + skeleton approval (E07) · **the first painted shot** (E08) · the clean-chain baseline (E09) · densified driving adopted (E10) · the no-control route, three waves to an instructive hard fail (E11) · **the free route gains a world** and the 6.0 / uni_pc baseline (E12) · **the composed route answers its question** (E13 — dispatched, halted at zero spend, repaired by a support arc, re-armed, run, and closed inside one date: identity holds at the maintainer's eye; reference grounds steer model-decided worlds) · **the LoRA scene-lever priced live** (E14 — the bake-off: both style LoRAs bind on the derivative weights; the character holds on `technically_color` and fails on the photo-real pair; the winner carries an unresolvable served-file tier and a credit obligation, both recorded) |
| Routes | **three, measured** — the **driven route** (rig-rendered AAPose sticks → Animate; proven at shot level, parked, and licence-clear for its unpark) · the **free route** (GLB-authored start frame → camera tier at the 6.0 / uni_pc baseline; identity holds unanchored, a handed world holds on two seeds, and the LoRA scene-lever is measured live — E14) · the **composed route** (authored references into a hosted identity-lock tier — graduated by E13: identity-locked, model-decided cinematography with worlds steered by what the references carry; disclosure note in its spec) |
| Spend | 22 probes in the founding arc at 4 credits each; the E08–E12 arc metered **0 credits** (GPU-hour billing) under per-experiment ceilings; **E13's four generations are the repo's first partner-credit spend, inside their pre-stated 424–844 bracket**; E14's two generations metered **0 partner credits** at a two-generation ceiling, reached exactly |
| Licence map | every adopted dependency carries a **retrieved licence document**; UNVERIFIED is treated as NO; routes through third-party tiers additionally carry **per-route disclosure** (maintainer's decision, 2026-08-12); the gate's stated purpose is publishing the studio's art |
| Spend gates | **Gate CANON** refuses a paid submission whose subject cannot be named against a machine-readable canon — surface is the row, a null occupant is a **hole rather than an absence**, and both directions are checked (the prompt covers the canon; everything in the prompt *is* canon). It fires **before** the output directory is created, inside each of the seven payload builders, because the irreversible step this repo owns is writing a payload. The escape is census-backed: `--no-canon` on a subject that *has* canon is refused, not honoured — and since the first health pass it is **loud on every spend**: each builder prints `[canon] ARMED: <subject>`, and on the census escape `[canon] UNGATED: <subject> — <the census row's reason>`, so a build log distinguishes a ratified hole from a subject whose canon was never written; and records the verdict under `gates.CANON`, so no record can leave the question of whether canon was armed or escaped unanswered |
| Tests | Last measured full-suite baseline (`v0.6.2`, 2026-12-19): **8631 passing on the rig** (`78` skipped, `83.01%` line coverage across `tools/`; up from `8602` at `v0.6.0` after adding `v0.6.1` `fuzz/` corpus tests and `v0.6.2` `verify.py`, cross-platform `curl`, and front-door parity tests). Post-`v0.6.2` suites (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk`, and Sprint 91 collision tests) are re-measured by CI / serial verify before tagging `v0.11.0`; CI enforces `>=80%` line coverage on Python `3.13`, identical under `-O`, and skips rig-local assets visibly |
| Status | **v0.11.0** (manifest target, pending tag cut; `v0.10.0` is the latest cut git tag) — 16-subcommand CLI targeting 58 `SURFACE` modules (`57` CPython + `blender_scene`), Sprint 91 zero-clip GLB collision suite, multi-morph/arachnid/humanoid locomotion & mocap gates, local Wan 2.2 driver, and OpenSSF `#17830` / `80%` CI coverage ratchet. Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open. See the capability inventory below, [CHANGELOG.md](CHANGELOG.md), and [docs/tools.md](docs/tools.md). |

### Current capabilities (`v0.11.0` manifest target)

- **Collision & garment simulation (Sprint 91):** all-parts deformed-mesh GLB triangle intersection scanner (`glb_clip_scanner`), purified 24-bone coat/buckle/crease drape + `enforce_zero_clip_coat_over_legs` (`garment_sim`), and `100%` rigid bracer/pauldron coupled `SO(3)xR^3` HEMA wrist-cone IK (`self_collision_ik`).
- **Multi-morphology & arachnid locomotion:** quadruped/serpent/winged-biped `.pmbank` codecs (`1,280 B` / `1,184 B` / `1,408 B`), silhouette video kinematics tracker, geodesic dual-contouring rig compilers (`FACET-DOGFOOD-04..07`), 60 Hz Hard-IK multi-clip synthesizers + deformed-mesh LBS auditor (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`), and 8-leg arachnid mocap + `ARACHNID_PMBANK_v1` (`1,052 B`) + 6-gate radial claw IK (`arachnid_mocap`, Gate `ARACHNID_MOCAP`).
- **Humanoid mocap, rig auditing & baking:** 3-rocker reverse-foot solver & vestibulo-ocular head stabilization (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + multi-cycle ensemble `.pmbank` distiller (`mocap_quality_gate`), multi-backend character rig grading (`rig_audit`), LBS FK deformation stress testing (`pose_check`), closed-form five-finger cylindrical weapon grasp (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flow / 60 Hz multi-clip glTF baking / `1,584 B` Troje `K=8` `.pmbank` procedural math (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), hybrid UE5 / `SOMA77` video-lift retargeting (`mocap_glb_retarget`, `mocap_retarget`), external GLB rig ingestion (`external_rig`), and C1 creature/ship motion arcs (`creature_arc`).
- **Local studio tooling & engineering hygiene:** pure-stdlib Split-Expert local Wan 2.2 A14B driver (`wan22_local_driver`), localhost MP4 Review Desk (`review_desk`), cross-platform `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` CI coverage ratchet, `fuzz/` corpus, and 16-subcommand CLI targeting 58 `SURFACE` modules (`57` CPython + `blender_scene`).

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
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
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
.venv\Scripts\python.exe -m pytest -q                           # Windows, from the repo root on the repo venv — never the system Python
.venv/bin/python -m pytest -q                                   # Linux / macOS
```

Optional environment levers: `PYTHONPATH=<repo>/../record-index` (or `ARMATURE_RECORD_INDEX`, the sibling working copy the index tests
import; without it those tests skip by name), `ARMATURE_BLENDER` (the Blender executable the Blender-driving fixtures
run; without it, or off this rig, those tests skip visibly), `ARMATURE_GIT` (the git the packaging test invokes),
`ARMATURE_FFMPEG` (overrides FFmpeg binary resolution in `tools/encode_control.py` and `wan22_local_driver.py` ahead of `imageio-ffmpeg` and `PATH`),
`ARMATURE_TWIN_PROMPT_JSON` (path to facet's E33 twin-prompt JSON read by `build_animate_payload.identity_clause`;
defaults to `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`), `ARMATURE_E09_PROVENANCE` (path to the
E09 previz `render_provenance.json` fixture; defaults to `outputs/E09/b2-a3-render-lifted/render_provenance.json`),
`ARMATURE_WARDEN_GLB` (optional path to a banked hero multi-clip GLB for integration tests in `tests/test_collision_aware_glb.py`; skipped when unset),
`ARMATURE_CURL_BIN` (overrides native `curl` executable resolution in `tools/fetch_run.py`; defaults to `curl.exe` on Windows, `curl` on POSIX),
`ARMATURE_PYTHON` (Python executable override for the `npm/bin/armature.mjs` launcher and `tools/render_performer.py`; defaults to `<repo>/.venv` then `sys.executable`),
`ARMATURE_FONT_DIR` (`os.pathsep`-separated extra font directories searched before platform font dirs in `tools/sheet_compose.py`), and
`ARMATURE_INDEX_DB` (overrides the default SQLite index path `docs/index/armature.db` in `tools/armature_index.py`).
CI's exact recipe is the `python-tests` job in `.github/workflows/ci.yml`; `verify.py` (cross-platform) and `verify.ps1` (Windows PowerShell 7.4+) run the same suite twice
(once under `-O`) and then build the package and installs it into two clean rooms (wheel and sdist).

A seed spec's `ceiling` block carries the numbers that bind — `submissions`, the per-arm or per-wave split,
`counted_in`, `note`. The correction history behind them has one home at
[specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (moved there from eight identical
in-spec copies on 2026-09-06; `specs/*.json` went from 80,321 to 45,585 bytes).

| | |
|---|---|
| Platform | Windows 11 on the rig (Omen 45L, RTX 5090). The hermetic tests also run on `ubuntu-latest` in CI; Blender-dependent tests **skip visibly** where Blender is absent rather than passing silently |
| Python | `>=3.11,<3.15` per the package; CI runs 3.11 and 3.13, the rig venv runs 3.14. `pip install armature-studio` installs `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy`, and `pygltflib` — the runtime dependencies the code actually imports (declared since the wave-3 health pass; a clean install used to import `armature_core` and then fail on its first drawing call). For running the suite and packaging checks, install `pip install -e ".[dev]"` (`dev` includes `pytest`, pinned `opencv-python-headless==5.0.0.93` and `matplotlib==3.11.2` for byte-stable pose-raster tests, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3`, and `setuptools>=83.0.0,<85`) |
| Blender | 5.2, headless only. A live GUI session produces artifacts with no recorded parameters, and a recipe that does not reproduce its output is not a recipe |
| Node | the `armature` launcher (`npm/`) is tested on 18 and 22 in CI; the site under `site/` builds on 22 |
| Generation | runs on Comfy Cloud and is submitted by the operator; rendering and measurement run locally |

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
- **Support status** — `main` is the only supported state. Tagged releases exist (`v0.11.0`
  is the current manifest target, pending tag cut; `v0.10.0` is the latest cut git tag); there is no backport policy and no SLA.

**Governance & community.** [GOVERNANCE.md](GOVERNANCE.md) documents maintainer authority,
release signing, and the OpenSSF Best Practices (`projects/17830`) / OSPS Baseline evidence map.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopts Contributor Covenant v2.1.

**Ship gate.** [SHIP_GATE.md](SHIP_GATE.md) carries the hard gates A–D as they actually stand,
with every line either checked with its evidence or skipped with the reason on its merits. The
soft-gate identity items are all checked.

## License

MIT — see [LICENSE](LICENSE). The license of any *model* used through this tool is a separate
question, tracked in `docs/license-map.md`.
