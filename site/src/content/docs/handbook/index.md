---
title: The armature handbook
description: What armature is, install & quick verification, the measured thesis, and the honest measured state of the repo at v0.12.0.
sidebar:
  order: 1
---

**You block the shot. The model shoots it.**

A video model can produce motion, light and life that no renderer can. It cannot be told
*who is on screen and where they are standing*. armature supplies exactly that: a canonical
character mesh is staged and animated in headless Blender, and the render becomes a per-frame
**control sequence** the video model works inside — so AI-generated video carries one
persistent main character whose position and pose are known every frame.

**armature is image-to-video with a GLB instead of an image.** Everything spatial is authored —
character, pose, camera, staging, blocking — and the model paints life over it. The deliverable
is footage: film, cutscenes, character performance, any shot at all. A game is one consumer of
that footage, not the boundary of the tool.

The previz scene is ground truth. The video model paints life over it.

<div class="arm-cta-row not-content">
  <a href="/armature/handbook/cli-and-workflow/" class="arm-btn-primary">19-Command CLI Reference</a>
  <a href="/armature/handbook/reading-a-halt/" class="arm-btn-secondary">Reading a Halt</a>
</div>

## Install & quick verification

**Prerequisites:** Python `>=3.11,<3.15` for PyPI/npm installs; headless Blender 5.2+ and a cloned repository are required for `tools/*.py` rendering scripts.

```bash
pip install armature-studio
```

Or install the npm launcher, which forwards the same `armature` command to your Python environment:

```bash
npm install -g @mcptoolshop/armature-studio
```

Quick verification commands:

```bash
armature check
armature modules
armature where
armature gates
armature --launcher-json   # npm launcher diagnostics (requires Node)
```

Expected healthy probe (`armature check --json`, exit `0` outside Blender):

```json
{
  "version": "0.12.0",
  "modules": { "gates": "ok", "procedural": "ok", "blender_scene": "needs-blender" },
  "missing": []
}
```

Any deliberate gate refusal exits `2` with one six-key `<PREFIX>_HALT {json}` line naming the gate, clause, and what to change — see [Reading a halt](./reading-a-halt/).

Inspect individual gate, workflow, and diagnostic subcommands (`19` subcommands across `60` `SURFACE` modules and `42` `SURFACE` gates):

```bash
armature canon --help
armature verify --help
armature spec --help
armature donor check --help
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

For complete flag schemas, `--json` contracts, and the five-stage GLB-to-footage pipeline across
film, cutscenes, and character performance, see [CLI & workflow](./cli-and-workflow/).

What installs is `armature_core` — the gates, the framing and turnaround solvers, the
shot-spec contract, the channel maths and the payload builders — every one of which imports
under a plain CPython. **The rendering scripts are deliberately not console entry points:**
they run inside Blender's own interpreter (`blender -b -P tools/render_turnaround.py -- …`),
where a script on your Python could not import `bpy` at all, and shipping one would be a
promise the package cannot keep. The npm package is a launcher, not a port — a second copy of
a threshold in a second language is how a threshold drifts.

## Read this part first

**The founding thesis is no longer untested.** Fourteen experiments have closed since 2026-08-10,
and the arc has been through a repo-wide audit — called by the maintainer, recorded in
[docs/audit-first-arc.md](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/audit-first-arc.md) —
whose finding is stated plainly rather than buried: the first arc bought clean measurements of
the *mechanism* and zero frames of the *product*, and the work now runs under a binding
trajectory rule because of it. **v0.2.1 — released 2026-08-15 — made the toolkit
installable**: `armature_core` ships to PyPI as `armature-studio` and to npm as `@mcptoolshop/armature-studio`, published from a tag by OIDC with no long-lived token anywhere.
Hard gates were green and README translations landed ahead of that tag.

**v0.3.0 puts a gate in front of the money.** Cloud generation costs real credits and spent
credits have no undo, so the bound used to be a sentence in a spec honoured by whoever read it.
It is now a check that runs inside the tools that author a spend — see
[the spend gate](#the-spend-gate-v030) below.

**v0.4.0 is the health run.** Over four days a dogfood swarm audited the tree in seven domains,
a ten-family cross-model panel re-rated every finding, a local jury corroborated every wave, and
832 findings were fixed with a test seen red first: one halt contract for every CPython instrument,
a refusal that names what it measured and what to change, a progress line for every tool that
waits, `--help` on every instrument, a suite that grew from 1,359 tests to 7,538. What an
operator now reads on screen is on its own page — [Reading a halt](./reading-a-halt/).

**v0.6.0–v0.12.0 (2026-12-04 → 12-25):**

- **v0.6.0 (2026-12-04)** — Closes a 16-wave Stages A–D health pass (207 findings fixed) and 15-feature pass atop post-v0.5.0 diagnostics and routing. Sanctioned cloud-boundary tools sit on `tools/build_submit_payload.py` (dry-run / ceiling-gated submission), `tools/build_uploads_payload.py` (content-addressed or `curl.exe` uploads under `Gate UPLOAD`), and `tools/build_routes_payload.py` (`specs/routes.json` route catalog and dispatcher under `Gate ROUTES` — no live credits in the suite). Added `shotdiag` / `tools/measure_shot.py` / `measure_weights` (Tier A camera diagnostics and `Gate MEASURE_WEIGHT`-gated DINOv2 masked identity measurement), structured `CONDITIONAL` rulings (`by`, `date`, `scope`, `licence_clause`), and licence-gate hardening. At v0.6.0, the CLI exposed 11 subcommands (expanded to 19 by v0.12.0; see [CLI & workflow](./cli-and-workflow/)), growing the suite to **8,602 passing tests** (identical under `-O`).
- **v0.6.1 (2026-12-08)** — Added OpenSSF Scorecard and Python/Atheris `fuzz/` harnesses.
- **v0.6.2 (2026-12-19)** — Added cross-platform `curl` resolution, stdlib `verify.py`, `GOVERNANCE.md` / `CODE_OF_CONDUCT.md`, the `80%` Python `3.13` coverage ratchet, and automated front-door version parity.
- **v0.7.0 (2026-12-19)** — Opened the external GLB handoff with `armature_core.external_rig` and `armature_core.creature_arc` for zero-`bpy` external rig ingestion and C1-continuous motion arcs.
- **v0.8.0 (2026-12-20)** — Extended both across exotic multi-limb subtypes (`arachnid`, `serpentine`, `multi_arm`, `tentacled`), `30`-phalange / `jaw` / `socket_eye_{l,r}` / morph-target inspection, `socket_asset` ships and wearables, `bin_sha256` immutability + `0x20` JSON padding guards, and four exotic/ship C1 presets.
- **v0.9.0 (2026-12-22)** — Added `rig_audit`, `pose_check`, closed-form five-finger cylindrical weapon grasp (`grasp`, `grasp_gltf`), C2 `SO(3)` flow / `1,584 B` `.pmbank` procedural math, and UE5 / `SOMA77` video-lift retargeting.
- **v0.10.0 (2026-12-23)** — Added humanoid 3-rocker reverse-foot IK and vestibulo-ocular head stabilization (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + multi-cycle ensemble distillation (`mocap_quality_gate`), a pure-stdlib Split-Expert local `Wan 2.2 A14B` driver (`wan22_local_driver`), 8-leg arachnid mocap + `ARACHNID_PMBANK_v1` (`1,052 B`) + 6-gate radial claw IK (`arachnid_mocap`), and the localhost MP4 Review Desk (`review_desk`).
- **v0.11.0 (2026-12-25)** — Added multi-morphology quadruped (`QUADRUPED_PMBANK_v1` `1,280 B`), serpentine (`SERPENT_PMBANK_v1` `1,184 B`), and winged-biped (`WINGED_BIPED_PMBANK_v1` `1,408 B`) `.pmbank` codecs, video silhouette kinematics tracking, geodesic dual-contouring rig compilers (`FACET-DOGFOOD-04..07`), and 60 Hz Hard-IK multi-clip synthesizers + deformed-mesh LBS auditing (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`), alongside `garment_sim` (24-bone skirt compiler, Verlet coat drape, `VRMC_springBone` export), `glb_clip_scanner` (`armature clip-scan`), `pmbank_inspect` (`armature pmbank`), and `self_collision_ik`.
- **v0.12.0 (2026-12-25)** — Added Arc 0 + Arc 1 symbolic `SO(3)` procedural motion distillation (`armature_core.procedural`, `armature procedural`, Gate `PROCEDURAL`), pre-download commercial mocap backend license gating, immutable parameter tuning (`cadence`, `stride`, `amplitude`, `fluidity`, `spring_damping`), and glTF 2.0 Appendix C `CUBICSPLINE` GLB compilation with `bin_sha256` provenance preservation — bringing the installed CLI to **19 subcommands** over **60 `SURFACE` modules** (`59` pure CPython + `blender_scene`; `61` total in `armature_core` including `cli.py`) and **42 `SURFACE` gates**.

Not 1.0.0: `filled` is still open.

| Counter | Measured, as of v0.12.0 |
|---|---|
| Installed surface (v0.12.0) | **19 CLI subcommands** over **60 `SURFACE` modules** (`59` pure CPython + `blender_scene`), **42 `SURFACE` gates**, and **80 tools** under `tools/`; PyPI `armature-studio` + npm `@mcptoolshop/armature-studio` |
| External rigs & arcs (v0.7.0–v0.8.0) | **Gate C3 PASS** on real `facet v0.11.0` GLBs in Blender `5.2.6 LTS`: `lane9` ship (`6/6` `socket_*` flags, `ship_gentle_roll` symmetric `±0.0305385z` C1 wave), `lane10` `39j` arachnid (`arachnid_skitter`, `38` bones matched, `0` NaN, `max_mid_angle_deg: 15.9912`), `lane11` `52j` hero (`30/30` phalanges, `6` morph targets, `idle_breathe`, `0` NaN, `max_mid_angle_deg: 3.85`), `lane12b` `socket_asset`; `BIN` SHA-256 identical and `0x20`-padded |
| Experiments closed | **14** (one more withdrawn un-run on a falsified premise) — the control arc · rig repair and skeleton approval · **the first painted shot** · the clean-chain baseline · densified driving · the no-control route's instructive hard fail · **the free route's first held world** · **the composed route's identity verdict** (E13, its whole dispatch–halt–repair–run arc inside one date) · **the LoRA scene-lever priced live** (E14 — the character holds on `technically_color`, fails on the photo-real pair; zero partner credits) |
| Routes | the **driven route** (rig-rendered pose → Animate; proven at shot level, parked — licence-clear for its unpark) · the **free route** (authored start frame → camera tier at the 6.0 / uni_pc baseline; LoRA scene-lever measured live — E14) · the **composed route**, graduated by E13: identity-locked, model-decided cinematography from authored references, worlds steered by what the references carry |
| What a control sequence governs | **where** the figure is, at what scale, **when** it moves, and **authored subject motion** — 85.0° against 0.062° |
| The division of labour | **control owns the outline; the reference owns surface, material and costume** |
| Identity | **holds at the maintainer's eye, three ways** — driven (E08), unanchored (E11 wave 1), and now through a hosted human-trained tier fed nothing but authored references (E13, both arms, both seeds) |
| Worlds | **hold when handed** (E12) — and on the hosted tier, **the reference's own ground steers the model-decided world and dominates seed chaos** (E13; mechanism attribution honestly open at four generations) |

Everything on this site is measured, cited to a numbered experiment, or explicitly marked
open. A page that implies a capability nobody has measured is the same defect as a report
with a placeholder shaped like evidence — the repo's method exists to catch that defect, so
its own public surface has to survive it.

## The spend gate (v0.3.0)

Every generation on a cloud tier costs credits, and **spent credits have no compensator** —
there is no undo, no refund, no rollback. Until v0.3.0 the bound on that was a line in each
experiment's spec, honoured by whichever session read it. That is a document discipline, and this
repo's whole method exists because document disciplines fail quietly.

**Gate CANON** makes it mechanical. A subject's canon is a machine-readable statement of what
that character **is**, keyed on surface — and a surface with no occupant is recorded as a
**hole**, not left absent, because an element list cannot show you what it forgot. Before a
payload is written, the gate checks it **both ways**: that the submission covers the canon, and
that everything in the submission *is* canon. The second direction is the one that catches
things — a prompt naming a garment the character does not own reads perfectly well to a human.

Four details matter more than the feature:

- **It fires before the output directory exists.** Gate CANON lives inside the seven spend payload
  builders that call `canon_spend` (`build_animate_payload`, `build_camera_i2v_payload`,
  `build_i2v_payload`, `build_lora_arm_payload`, `build_payload`, `build_r2v_payload`, and
  `build_t2v_payload` — wrapping `armature_core.canon.gate_write` in `tools/canon_gate.py`; by
  contrast, `build_assembly_payload` and `build_cascade_payload` assemble authored frames without
  arming Gate CANON), as well as `canon_gate.py` and `armature canon spend` — so a refusal leaves
  no output directory behind to be mistaken later for work that happened.
- **Submission, uploads, and route dispatch have owned gates.** Since v0.5.0/v0.6.0,
  `tools/build_submit_payload.py` (`Gate SUBMIT` / `Gate CEILING_BUDGET`) is the one in-repo credit
  submitter — verifying digest-matched admission records, re-running `verify` and Gate S/L
  in-process, checking the ceiling ledger (`ceiling.submissions`), and gating live `curl.exe`
  submission behind `--dry-run`. Beside it sit `tools/build_uploads_payload.py` (`Gate UPLOAD` —
  the only other network writer in the repo, authoring the `--uploads` maps six builders require via
  `--dry-run` SHA-256 content-addressed names or live `curl.exe` multipart upload) and
  `tools/build_routes_payload.py` (`Gate ROUTES` — the `specs/routes.json` route catalog and
  dispatcher across all nine graph builders, `gate_saved_graph`, `fetch_run`,
  `build_submit_payload`, and `build_uploads_payload`).
- **It raises; it is not an `assert`.** `assert` is deleted by `-O`, so the suite runs a second
  time under `-O` in CI to prove the gate still fires.
- **The escape cannot be worn by a subject that has canon.** `--no-canon` on a character with a
  ratified canon file is refused as a checkbox; with no subject named at all it is refused as a
  skip flag; and a canon file whose every occupant is unratified is refused outright — because a
  check that cannot fail is not a check.

What it does **not** do is judge whether the figure is the right character. That is canon and the
maintainer's to rule; no metric here approximates it. The gate checks that a spend can *name* its
subject, which is a different and answerable question.

## Where armature sits

armature is downstream of [facet](https://github.com/mcp-tool-shop-org/facet), a sibling repo
that turns a styled 2D concept into a textured 3D asset. **facet cuts and paints the figure;
armature stages and performs it.** Since `v0.7.0–v0.8.0`, `armature_core.external_rig` and
`armature_core.creature_arc` consume `facet v0.12.3` multi-limb, hero face/hand, ship, and
wearable GLBs directly without touching their `BIN` bytes. armature never writes
into facet's tree — and the two repos share one record engine
([record-index](https://github.com/mcp-tool-shop-org/record-index)), so each side's evidence
trail is queryable by the other.

It inherits facet's discipline too, described on the [method](./method/) page
and paid for the hard way.

## What armature is not

Named because each is a plausible-sounding drift that would eat the project:

- **Not limited to games.** Cutscenes, movies, character poses and movement — anything
  image-to-video can make, made with a scene you own instead of a still. The scope has been
  shrunk twice and corrected twice; describing armature by a single use-case is the drift
  signature.
- **Not a video editor or NLE.** It produces shots. Assembly, grading and sound live elsewhere.
- **Not an animation suite.** Blender is the animation tool. armature stages and renders.
- **Not a character creator.** facet makes the asset; armature consumes it.
- **Not a model.** No training a video model from scratch. Per-character identity adapters are
  a measured question, not a founding assumption.
- **Not a real-time system.** Batch, headless, recorded.

## The rest of this handbook

- [The thesis](./the-thesis/) — why control sequences rendered from geometry,
  and what the measured evidence actually says.
- [Method](./method/) — three roles, spec → report → ruling, and why the
  discipline exists.
- [CLI & workflow](./cli-and-workflow/) — all 19 installed CLI commands, npm launcher flags,
  the GLB-to-footage pipeline, and `shotdiag` interpretation.
- [Reading a halt](./reading-a-halt/) — exit codes, the six-key halt line,
  the three refusal families, `--help`, and how to run the suite.
- [The license gate](./license-gate/) — no non-commercial models anywhere,
  the verified map, and the traps it caught.
- [Roadmap](./roadmap/) — the arc as planned, the arc as run, and what
  governs now.

The canonical copies of everything summarized here live in the repo:
[README](https://github.com/mcp-tool-shop-org/armature/blob/main/README.md) ·
[engineering rules](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/engineering-rules.md) ·
[the audit](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/audit-first-arc.md) ·
[license map](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/license-map.md) ·
[roadmap](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/ROADMAP.md).
Where this handbook and the repo disagree, the repo is right — it is what the specs cite.
