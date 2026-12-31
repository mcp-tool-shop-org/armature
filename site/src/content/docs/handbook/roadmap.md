---
title: Roadmap
description: The arc session by session, the hinge where the thesis lives or dies, and the drift tripwires named in advance.
sidebar:
  order: 6
---

The canonical roadmap is
[docs/ROADMAP.md](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/ROADMAP.md) in the
repo — this page summarizes it. Where they differ, the repo is right.

It was authored on 2026-08-10, before any code. **Phases A–C are firm; everything after is
provisional by construction** — each phase is shaped by what the phase before it measures. A
provisional phase may be re-cut. It may not be *skipped silently*, and a phase that gets re-cut
records why.

## Definition of done

Two bars, in order. The second is the real one:

1. **built** — the tool ships: repo public, quality gates pass, published, CI green.
2. **filled** — **the maintainer has accepted a shot armature produced and used it in a real
   project.** *(Corrected 2026-08-11: this line used to say "a real game project." The game is
   one consumer — a cutscene, a film shot, or any footage counts the same.)*

A test count is not the second bar. A demo reel is not the second bar. Until a shot is accepted
and used in a real project, armature is `built`, and the roadmap says so out loud. The studio has
a name for the failure this prevents: tools that get built and never filled.

At **v0.13.0**, armature is **built** by the first bar's own terms — public, hard gates green
(`shipcheck audit` exit 0), published to PyPI and npm from v0.2.1 onward, 14 experiments closed,
and 61 `SURFACE` core modules (60 pure CPython + `blender_scene`, 62 total in `armature_core` including `cli.py`) covering symbolic `SO(3)` procedural motion distillation & glTF `CUBICSPLINE` compilation (`procedural`), rig grading, LBS pose checking, closed-form five-finger
cylindrical weapon grasp, humanoid 3-rocker reverse-foot IK & vestibulo-ocular head stabilization,
Gate `MOCAP_QUALITY` + multi-cycle ensemble distillation, Split-Expert local `Wan 2.2 A14B` workflow
building, 8-leg arachnid mocap (`1,052 B` `ARACHNID_PMBANK_v1` + 6-gate radial claw IK),
multi-morphology quadruped/serpent/winged-biped mocap (`1,280 B` / `1,184 B` / `1,408 B` `.pmbank` +
geodesic dual-contouring rig compilers + 60 Hz Hard-IK synthesizers under Gate `MULTIMORPH_MOCAP`),
garment simulation (`garment_sim`), deformed-mesh clip scanning (`glb_clip_scanner`),
self-collision IK (`self_collision_ik`), localhost MP4
Review Desk, C2 `SO(3)` flow / `1,584 B` `.pmbank` procedural math, and hybrid UE5 / `SOMA77`
video-lift retargeting. **`filled` remains open**, and this page keeps saying so out loud.

## The arc as run — recorded 2026-08-11, after the audit

The plan below was authored on day one and the first arc re-cut it silently, which the
repo-wide [audit](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/audit-first-arc.md)
names as a first-class failure: E03–E06 as run bear little resemblance to E03–E06 as planned,
and identity — the planned experiment closest to the product — never ran while two unplanned
proxies did. What actually ran: exporter (E01) · first contact (E02) · authored motion (E03) ·
the between-generation noise floor (E04) · reference-onto-schematic (E06) · one withdrawal
un-run (E05). The measurements are real and kept; the framing failure is the audit's subject.

**What governs now:** every credit-spending spec carries a Trajectory row — what the spend
advances toward the full GLB→video scope — with the same force as its licence rows. The
current line: the first performer built fresh through facet's route (F01/E33) → the named-bone
rig (E07) → **the first authored performance of a real character (E08)**.

## The arc as it stands — v0.13.0 (14 experiments closed)

**Fourteen experiments have closed** (E01–E14, with E05 withdrawn un-run on a falsified premise),
and the toolkit has progressed from **v0.1.0** (2026-08-13, the first marked state of the record,
cut at twelve closed experiments before E13 and E14 closed later the same day) through **v0.13.0**.
The phase letters below map loosely onto what actually
ran: foundation, the exporter and first contact (A–C) held; control (D) became the control
arc and the **driven route**, proven at shot level and parked for AI-animation buildout;
identity (E) was measured at the maintainer's eye three ways — driven (E08), unanchored (E11
wave 1), and through a held world (E12) — before reference-view mechanics ran as **E13's probe**
on a hosted identity-lock tier: dispatched, halted at zero spend on two structural premise
failures, repaired by a support arc that rebuilt the reference kit with true alpha, and
re-armed on 2026-08-13. Continuity (F) waits on the narration shelf. The posture since
2026-08-12 is a **learning monorepo**: experiments prove paths, no route is canon by
momentum, and three routes now stand where the plan imagined one.

*Later the same day:* E13 ran its four generations — the repo's first partner-credit
spend, inside its pre-stated bracket — and closed with the identity verdict at the
maintainer's eye: **the character survives the hosted tier**, and the reference's own
ground steers the model-decided world. The composed route graduated from probe to
measured route. E14, the LoRA scene-lever bake-off, closed behind it the same date:
both T2V-trained style LoRAs bound on the camera tier's derivative weights at zero
partner credits, **the character held on the grading LoRA and failed on the photo-real
pair**, and the free route's lever is priced — winner named, its served-file tier
question and credit obligation recorded beside it.

## The arc

| Phase | What it is |
|---|---|
| **A — Foundation** | Repo footing, the discipline, this roadmap, the research grounding, the first licence map, the exporter's spec. No code beyond scaffold. |
| **B — The exporter** | Given a mesh and a shot spec, render per-frame control channels from a staged scene in headless Blender, plus a manifest that makes the run reproducible. Everything downstream consumes its output. **Zero generation, zero credits** — no credit is spent until the exporter's output is trusted. |
| **C — First contact** | **The hinge.** Measure the provider's noise floor *first*, then run one control probe: one character, one short shot. The gate is a **control \| output \| reference \| provenance** sheet built before any metric is quoted. |
| **D — Control** | Which control signal, at what strength. Arms vary one thing each. |
| **E — Identity** | How many reference views, arranged how. A per-character adapter runs only if the reference stack leaves a gap worth the training cost. |
| **F — Continuity** | Whether the same character survives across separate generations, and where a single shot's coherence ends. |
| **G — Ship** | The tool surface, then the quality gates, then the full treatment, then a real shot in a real project. |

**Phase C is where the thesis lives or dies.** If a CG-rendered control sequence does not hold a
character in a real video model, the honest outcome is to say so and stop — and that is written
down *now*, in advance, so that it cannot later be renegotiated. A negative result there is a
full success and saves the rest of the arc.

Two structural notes carried from the spec:

- **Phase D must observe both failure directions**: too weak, where structure and identity drift;
  and too strong, where motion goes stiff and the render's own artifacts print through. A strength
  curve with only one end observed is half a result.
- **Phase F's artifact is a cut**, judged as a cut — not as a set of clips that each look fine.

## Drift tripwires

Named in advance so they can be caught **by name**. Any session may call one; the maintainer rules.

1. **Building the tool before proving the thesis.** Product polish before the hinge rules is
   drift.
2. **Chasing the newest model.** A new model is an arm in a future experiment, never a reason to
   restart. The arc outlives any model version.
3. **A metric quietly becoming the judge.** The first time a number is cited to accept an artifact
   the maintainer has not seen, this one has fired.
4. **Scope leaking toward an editor.** Assembly is not the job.
5. **"Just for a test" non-commercial models.** The [licence gate](../license-gate/)
   has no test exemption.
6. **Unbounded credits.** A submission without a stated ceiling is a defect, not a shortcut.
7. **Feature creep in the exporter** because a channel is easy to add. It ships what the
   experiments need, not what Blender can do.
8. **Session sprawl** — a session that keeps going past its deliverable. Sessions end at the
   deliverable and its gates.

## What is deliberately still open

The founding day-one questions (initial exporter control channels, first probe route, shot-as-unit,
and reference stack vs adapter) were answered across E01–E14. What remains open in `README.md` at
v0.11.0 is concrete and evidence-gated:

- **`filled` (the second bar of done)** — an accepted armature-produced shot used in a real film,
  cutscene, or game project.
- **Arms and hands at speed** — still failing at frame 80 on both seeds and settings (E12);
  re-scoped presentation-first (wrist and camera staging from the GLB diagnosis before any mesh
  surgery).
- **A seam-free camera instrument on photographic worlds** — 0/81 horizon detections across all four
  E12 room clips reflects a detector expecting a seam the room does not have; a seam-free camera
  instrument is owed before reading camera numbers on real rooms.
- **The narration shelf** — beat endpoints, per-chunk prompts, video-time area conditioning, and
  camera embeddings: adopted and licence-checked where needed, still untested.

**Nothing above is a prediction.** Where the roadmap states a number or a mechanism later, it
carries the measurement that produced it, or it is marked provisional.

## Where publishing sits

Publishing reached its first milestone on 2026-08-13 and moved to PyPI and npm OIDC publishing at `v0.2.1`. *(This section read "nothing ships to a package registry" until v0.2.1; re-measured against the registries and release list.)*

| Version | Date | Milestone |
|---|---|---|
| **v0.1.0** | 2026-08-13 | First GitHub release marking a state of the record — twelve experiments, three routes, the laws, with translations landed before the immutable tag. |
| **v0.2.1** | 2026-08-15 | First installable release: `armature_core` on PyPI (`armature-studio`) and npm (`@mcptoolshop/armature-studio`), published from the tag via OIDC. |
| **v0.3.0** | 2026-08-18 | Put Gate `CANON` in front of the money before spend payload directories are created. |
| **v0.4.0** | 2026-09-06 | Closed a 28-wave health run — 832 findings fixed, one halt contract for every instrument, and a suite of 7,538 tests. |
| **v0.5.0** | 2026-09-07 | Stage D visual polish plus the feature pass: sanctioned dry-run / ceiling-gated submitter (`tools/build_submit_payload.py`), installed CLI commands (`check`, `modules`, `where`, `gates`, `canon`, `verify`, `spec check`, `donor check`), and 8,051 passing tests (59 skipped) at the tag. |
| **v0.6.0** | 2026-12-04 | Post-v0.5.0 `Gate UPLOAD` (`tools/build_uploads_payload.py`), `Gate ROUTES` (`tools/build_routes_payload.py`), Tier A camera and `Gate MEASURE_WEIGHT`-gated DINOv2 shot diagnostics (`shotdiag`, `tools/measure_shot.py`, `measure_weights`), structured `CONDITIONAL` rulings (`by`, `date`, `scope`, `licence_clause`), licence-gate hardening, 16 health waves (207 findings fixed), and 15 Law-8 capabilities across the 11-subcommand CLI (`weights`, `shot`, `routes`, `spec schema`), `--launcher-json`, vectorized `framing.project_points`, glTF 2.0 `CUBICSPLINE` animation, and multi-route dailies (**8,602 passing tests**, identical under `-O`). |
| **v0.6.1** | 2026-12-08 | Added OpenSSF Scorecard, Best Practices (`#17830`), and Python/Atheris `fuzz/` regression harnesses. |
| **v0.6.2** | 2026-12-19 | Added cross-platform `curl` resolution, stdlib `verify.py`, `CODE_OF_CONDUCT.md` / `GOVERNANCE.md` (OSPS Baseline L1–L3 evidence map), the `80%` Python `3.13` coverage ratchet (`83.01%` measured across `tools/`), and automated front-door version parity (`8,631 passed, 78 skipped`). |
| **v0.7.0** | 2026-12-19 | Added external multi-limb GLB rig ingestion (`armature_core.external_rig`) and C1 creature motion arcs (`armature_core.creature_arc`). |
| **v0.8.0** | 2026-12-20 | Extended both across exotic subtypes (`arachnid`, `serpentine`, `multi_arm`, `tentacled`), `30`-phalange / face / morph inspection, `socket_asset` ships and wearables, `bin_sha256_mismatch` + `0x20` JSON padding guards, and four exotic/ship C1 presets (`8,615 passed / 132 skipped` in Python `3.13` Linux CI, `83.23%` line coverage; `1,117 passed / 8 skipped` under `-O`). |
| **v0.9.0** | 2026-12-22 | Added `rig_audit`, `pose_check`, closed-form five-finger cylindrical weapon grasp (`grasp`, `grasp_gltf`, `Gate GRASP`), C2 `SO(3)` flow / `1,584 B` `.pmbank` procedural math, and hybrid UE5 / `SOMA77` video-lift retargeting. |
| **v0.10.0** | 2026-12-23 | Added humanoid 3-rocker reverse-foot IK and vestibulo-ocular head stabilization (`foot_head_stabilizer`), `Gate MOCAP_QUALITY` + multi-cycle ensemble distillation (`mocap_quality_gate`), pure-stdlib Split-Expert local `Wan 2.2 A14B` workflow building (`wan22_local_driver`), 8-leg arachnid mocap + `ARACHNID_PMBANK_v1` (`1,052 B`, `arachnid_mocap`), and the localhost MP4 Review Desk (`review_desk`). |
| **v0.11.0** | 2026-12-25 | Added quadruped (`1,280 B`), serpentine (`1,184 B`), and winged-biped (`1,408 B`) `.pmbank` codecs, silhouette video kinematics tracking, geodesic dual-contouring rig compilers (`FACET-DOGFOOD-04..07`), 60 Hz Hard-IK multi-clip synthesizers + deformed-mesh LBS auditing (`multimorph_mocap`, `Gate MULTIMORPH_MOCAP`), plus `garment_sim`, `glb_clip_scanner` (`armature clip-scan`), `pmbank_inspect` (`armature pmbank`), and `self_collision_ik` (skirt/Verlet drape, deformed-mesh clip scanning, unified 7-format `.pmbank` verification, parallel-leaf arm twist / rigid armor purification / HEMA wrist IK), expanding the installed CLI to **18 subcommands** over **59 `SURFACE` modules** (58 pure CPython + `blender_scene`; 60 total in `armature_core`, **8,819 tests**). |
| **v0.12.0** | 2026-12-25 | Added Procedural AI-Mocap Arc 0 + Arc 1 (`armature_core.procedural`, `armature procedural {license-check,fit,verify,tune,compile}`, `Gate PROCEDURAL`): pre-download/pre-inference mocap backend license gating, geodesic `SO(3)` Fréchet-mean + shared-phase Fourier / adaptive cubic Hermite / spring-damper symbolic motion distillation (`ProceduralMotionSpec`), immutable symbolic parameter tuning (`tune`), and glTF 2.0 Appendix C `CUBICSPLINE` + `v0x0086` `.pmbank` compilation, expanding the installed CLI to **19 subcommands** over **60 `SURFACE` modules** (59 pure CPython + `blender_scene`; 61 total in `armature_core`). |
| **v0.12.1** | 2026-12-29 | Security, performance, site & CI hardening: disallowed pickle deserialization (`allow_pickle=False`) in `SOMA77` `.npz` loaders (CWE-502, `#57`); added Review Desk `GET` loopback `Host` guard and `O(1)` stat-cached media allowlist (`9.2x–43.1x` faster) plus `cKDTree` + lazy AABB deferral in `glb_clip_scanner` (`1.89x` faster, `#58`); upgraded `site/` to `@mcptoolshop/site-theme@2.4.0` (`#56`); parallelized CI/release pytest with `pytest-xdist`, added `ARMATURE_STRICT_CI=1` + `trove-classifiers`, and gated `site/` PRs with `astro check` + `verify-site.mjs` (`#59`, **8,772 passed, 85.89% coverage**). |
| **v0.13.0** | 2026-12-31 | Compare offline video takes, check prop contact between keys and [inspect the crossing](../crossing/). |

The details — including a load-bearing constraint about which workflow filename the release path authenticates — are in [docs/publishing.md](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/publishing.md).
