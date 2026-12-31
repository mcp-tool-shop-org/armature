# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

A version here marks **a state of the record** — which experiments are closed, which routes
exist, and what the evidence behind them is. ⚑ **Corrected at 0.2.0:** this line used to read
"nothing here is published to a registry… not an artifact anyone installs", which stopped
being true the moment `armature_core` was packaged. The record is still the point; it now also
installs.

## [Unreleased]

## [0.13.0] - 2026-12-31

### Follow a motion take from source to review

The new [fixed-camera study](https://mcp-tool-shop-org.github.io/armature/#crossing) shows a walk blending into a sprint. The actor moves across a stationary causeway. Each of the 250 sprite poses comes from the animated GLB at 192 px.

- Use `armature mocap-gate prepare` to record the actor, animation, control images, prompt, seed and graph for an offline take.
- Use `armature mocap-gate compare` to identify which inputs changed before committing to a render.
- Check prop contact against an independent target, including the intervals between sampled keys. The contact check measures attachment accuracy. A human reviewer still needs to judge the grip and acting.

[Prepare a pair of takes](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/mocap-takes.md) · [Inspect the crossing](https://mcp-tool-shop-org.github.io/armature/handbook/crossing/)

## [0.12.1] - 2026-12-29

**Security hardening (CWE-502 `SOMA77` `.npz` pickle disallow + Review Desk `GET` loopback `Host` guard), Review Desk & Clip Scanner performance (`O(1)` stat-cached media allowlist `9.2x–43.1x` faster; `cKDTree` + lazy AABB broadphase deferral `1.89x` faster with bit-for-bit parity), `@mcptoolshop/site-theme@2.4.0` UX & handbook parity, and parallel `pytest-xdist` CI + Astro site verification.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target).

### Security
- **Disallow pickle deserialization in `SOMA77` `.npz` loaders (CWE-502, `#57`):** Switched `np.load(..., allow_pickle=False)` in `tools/armature_core/mocap_glb_retarget.py` and `tools/armature_core/mocap_quality_gate.py`, returning explicit structured refusals on object-dtype / pickled archives instead of executing arbitrary pickled payloads (`tests/test_mocap_glb_retarget_and_omni_lift.py`, `tests/test_mocap_quality_gate.py`).
- **Enforce loopback `Host` guard on Review Desk `GET` endpoints (`#58`):** Extended `review_desk.py`'s DNS-rebinding `Host`-header guard to cover `GET` routes alongside `POST`, rejecting non-loopback `Host` headers before serving media or ledger endpoints (`tests/test_review_desk.py`).

### Changed
- **Review Desk & Clip Scanner hot-path speedups (`#58`):** Replaced per-request recursive directory scans in `tools/armature_core/review_desk.py` with a stat-keyed `O(1)` media allowlist cache (`9.2x–43.1x` faster on repeated requests while preserving live mtime invalidation), and precomputed `scipy.spatial.cKDTree` + deferred AABB broadphase construction in `tools/armature_core/glb_clip_scanner.py` (`1.89x` faster with bit-for-bit parity, `tests/test_glb_clip_scanner.py`).
- **Site theme, Stitch UX & handbook parity (`#56`):** Upgraded `site/` to `@mcptoolshop/site-theme@2.4.0` with updated monogram accessibility, copyable quickstart blocks, handbook navigation, and `v0.12.0` CLI/module reference parity.
- **Parallel CI & Astro site verification (`#59`):** Parallelized `ci.yml` and `release.yml` pytest legs with `pytest-xdist` (`-n auto --dist=loadscope`, cutting Python `3.13` coverage runs from `61m` to `~24m` across `8,772 passed / 130 skipped` at `85.89%` coverage), deduplicated push/PR runs via path-gated `changes`, pre-installed `trove-classifiers` with `ARMATURE_STRICT_CI=1`, recorded verified `Python 3.13 / numpy 2.6.0 / cv2 5.0.0` AAPose parity, and gated `site/` PRs with `astro check` + `site/scripts/verify-site.mjs`.

## [0.12.0] - 2026-12-25

**Procedural AI-Mocap Arc 0 + Arc 1 (`armature_core.procedural`, `armature procedural {license-check,fit,verify,tune,compile}`, Gate `PROCEDURAL`): pre-download/pre-inference mocap backend license gate, geodesic `SO(3)` Fréchet-mean + shared-phase Fourier / adaptive cubic Hermite / spring-damper symbolic motion distillation (`ProceduralMotionSpec`), immutable symbolic mutation (`tune`), glTF 2.0 `CUBICSPLINE` + `v0x0086` `.pmbank` compiler with reader-writer parity and optional `Gate CLIP_SCAN` zero-clip verification.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target).

### Added
- **Pre-download / pre-inference mocap backend license gate (`tools/armature_core/procedural.py`, `docs/procedural-mocap-arc0-baseline.md`, `tests/test_procedural.py`):** Adds `gate_mocap_backend_license` under `GateProceduralMocap` (`PROCEDURAL`, re-exported in `errors.py`), enforcing commercial-use rulings before any download or inference (`recorded_licensed_clip` allowed with SHA-256 + attribution receipt; `rtmlib_rtmw3d`, `yolox_humanart`, `smpl_family`, and `motionagformer_h36m` refused by named clause; `anny` gated offline-only with `block_smplx=True`; `gemx_soma_cached_boxes` gated on `shotspec_cached_boxes` + multi-license receipt).
- **Symbolic `SO(3)` motion distiller, immutable tuner & `CUBICSPLINE` GLB compiler (`tools/armature_core/procedural.py`, `tools/armature_core/self_collision_ik.py`, `tests/test_procedural.py`):** Adds `clean_canonical_track` (5-frame Hampel MAD despiking + zero-phase `SO(3)` tangent filtering + soft-pelvis reach compliance + rigid 2-bone leg IK), `fit_procedural_motion` (shared-cadence `SO(3)` Fourier harmonics for cyclic tracks, adaptive cubic Hermite knots + critically/under-damped spring-damper follow-through for acyclic tracks, optional `.residual.npz` sidecar, and 4 commensurate representation units alongside geodesic `SO(3)` RMSE, held-out block RMSE, lag-1 residual ACF, and peak-event timing/attenuation), `tune_procedural_spec` (`--cadence-hz`, `--stride-scale`, `--amplitude-scale`, `--fluidity-blend`, `--spring-damping`, `--enforce-loop` with automatic leg-IK re-projection), and `compile_procedural_to_glb` (glTF 2.0 Appendix C `CUBICSPLINE` quaternion/translation track injection verified against `glb.read_animation` + headless Blender `5.2`, optional `1,584 B` `v0x0086` `.pmbank` export, and optional `--zero-clip-gate`).
- **Installed CLI expanded to 19 subcommands (`tools/armature_core/cli.py`, `npm/bin/armature.mjs`, `npm/README.md`):** Adds `armature procedural {license-check,fit,verify,tune,compile}` (`PROCEDURAL_OK` / `PROCEDURAL_HALT`), registering `procedural` as the 60th `SURFACE` module (`59` pure CPython + `blender_scene`; `61` total in `armature_core` including `cli.py`) and 42nd `SURFACE` gate ID (`PROCEDURAL`).

## [0.11.0] - 2026-12-25

**Multi-morphology procedural mocap (`QUADRUPED_PMBANK_v1` `1,280 B`, `SERPENT_PMBANK_v1` `1,184 B`, `WINGED_BIPED_PMBANK_v1` `1,408 B`), silhouette video kinematics tracker, geodesic dual-contouring rig compilers (`FACET-DOGFOOD-04..07`), 60 Hz Hard-IK multi-clip synthesizers & deformed-mesh LBS auditor (`Gate MULTIMORPH_MOCAP`), Sprint 91 all-parts GLB collision scanner + purified 24-bone coat drape + rigid bracer/pauldron HEMA IK, and `armature multimorph-mocap` CLI.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target).

### Added
- **Multi-morphology `.pmbank` codecs & presets (`tools/armature_core/multimorph_mocap.py`, `tests/test_multimorph_mocap.py`):** Adds three IEEE CRC32-verified binary locomotion codecs — `QUADRUPED_PMBANK_v1` (`1,280 B`, `QUADB01\x00`), `SERPENT_PMBANK_v1` (`1,184 B`, `SERPB01\x00`), and `WINGED_BIPED_PMBANK_v1` (`1,408 B`, `WINGB01\x00`) — plus magic auto-detection (`inspect_multimorph_pmbank`) and nine procedural presets (`quadruped_{walk,trot,sprint}`, `serpent_{slither,sidewind,strike}`, `winged_{stalk,wair,hover}`).
- **Permissive video silhouette kinematics tracker (`tools/armature_core/multimorph_mocap.py`):** Adds `track_creature_silhouette_kinematics(video_path, morphology)` extracting cadence, body travel, undulation, and wing-stroke kinematics from monocular creature clips with a `>= 0.80` silhouette lock gate and lazy `_cv2()` loading preserving `lazy_third_party_roots()`.
- **Geodesic dual-contouring rig compilers (`tools/armature_core/multimorph_mocap.py`):** Adds `_build_surface_geodesic_graph` with signed back-to-back normal dual-contouring solid-wall pairing (`r <= 9 mm`, `dot(V_v - V_u, N_u) < -0.0004`, `dot(V_u - V_v, N_v) < -0.0004`, `dot(N_u, N_v) < -0.25`), Log-Sum-Exp geodesic softmax, UV-seam welding, and Laplacian diffusion (`FACET-DOGFOOD-04..07`) powering `compile_quadruped_rig` (25 joints, rigid pauldron core lock, 3-bone digitigrade hindlimb), `compile_serpent_rig` (33 joints, dominant 3D shell pruning, rigid-skull Bishop-tube unbending), and `compile_winged_biped_rig` (31 joints, coronal foot-plane Z alignment, `<= 0.14 m` pivot-to-surface gate, 5-station medial-centerline `tail_0..4` spline, 4-strut dorsal wings, flat-ankle pivot).
- **60 Hz Hard-IK multi-clip synthesizers & deformed-mesh LBS auditor (`tools/armature_core/multimorph_mocap.py`, `tools/armature_core/errors.py`):** Adds `synthesize_quadruped_multiclip`, `synthesize_serpent_multiclip`, `synthesize_winged_biped_multiclip` (`<= 162 deg` interior limb extension gate, `0.0 mm` stance FK foot lock), and `audit_multiclip_deformed_mesh(glb_path, max_edge_stretch=8.0, min_floor_y=-0.05)` under `GateMultiMorphMocap` (`MULTIMORPH_MOCAP`, re-exported in `errors.py`).
- **Sprint 91 collision-aware GLB scanner, coat drape & HEMA IK (`tools/armature_core/glb_clip_scanner.py`, `tools/armature_core/garment_sim.py`, `tools/armature_core/self_collision_ik.py`, `tests/test_glb_clip_scanner.py`, `tests/test_collision_aware_glb.py`):** Adds all-parts deformed-mesh GLB triangle intersection scanner (`glb_clip_scanner`), purified 24-bone coat/buckle/crease drape solver plus `enforce_zero_clip_coat_over_legs` (`garment_sim`), and `100%` rigid bracer/pauldron coupled `SO(3)xR^3` HEMA wrist-cone IK (`self_collision_ik`) landed in `c1abd15` (`+6,328` insertions across 5 files).
- **Installed CLI expanded to 18 subcommands (`tools/armature_core/cli.py`, `tools/armature_core/pmbank_inspect.py`, `npm/bin/armature.mjs`):** Adds `armature multimorph-mocap` (`--inspect-pmbank`, `--pack-preset`, `--rig-glb`, `--track-video`, `--synthesize`, `--audit-glb`, `--json`), `armature clip-scan` (`<glb> [--json]`, `CLIP_SCAN_HALT`), and `armature pmbank` (`inspect`, `verify`, `PMBANK_HALT` across all 7 `.pmbank` formats) under the `<PREFIX>_OK` / `<PREFIX>_HALT` contract, targeting 59 `SURFACE` modules (`58` CPython + `blender_scene`, `60` total in `armature_core` including `cli.py`; registering `garment_sim`, `glb_clip_scanner`, `pmbank_inspect`, and `self_collision_ik` alongside the 55 modules from `#53`).

## [0.10.0] - 2026-12-23

**Humanoid 3-rocker reverse-foot solver & vestibulo-ocular head stabilization, Gate `MOCAP_QUALITY` + multi-cycle ensemble `.pmbank` distillation, pure-stdlib Split-Expert local Wan 2.2 A14B driver, 8-leg arachnid mocap + `ARACHNID_PMBANK_v1` (`1,052 B`) + 6-gate radial claw IK, and localhost MP4 Review Desk.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target).

### Added
- **Humanoid 3-rocker feet & vestibulo-ocular head stabilization (`tools/armature_core/foot_head_stabilizer.py`, `tests/test_foot_head_stabilizer.py`):** Adds `compile_clean_3rocker_feet` (UV-seam welded boot skinning, 4-point anatomical landmarks, and -44 deg MTP push-off LBS stretch verification), `apply_vestibulo_ocular_head_stabilization` (`head_stabilization` in `[0, 1]`, `gaze_pitch_deg`, `gaze_yaw_deg`), canonical bind-frame arm alignment (`build_arm_bind_alignment`), sprint-safe 2nd-order coat drape (`apply_sprint_safe_coat_drape_world`), unlocked SOMA77 3-rocker retargeting (`retarget_soma77_unlocked_3rocker`), and `synthesize_pmbank_3rocker` with `C^inf` knee-pole guard and Fourier arm-shaping (`arm_swing_scale`, `elbow_flex_scale`, `arm_abduct_deg`).
- **Gate `MOCAP_QUALITY` & multi-cycle ensemble averager (`tools/armature_core/mocap_quality_gate.py`, `tests/test_mocap_quality_gate.py`):** Adds `GateMocapQuality` (`MOCAP_QUALITY`, re-exported in `errors.py`) auditing raw SOMA77 `.npz` lifts for ankle speed/acceleration glitches, hip-travel drops, and contralateral arm-phase inversions, plus `distill_multicycle_ensemble_pmbank` and `distill_ue5_optical_ensemble_pmbank` producing seamless `0.00 mm` loop-seam `1,584 B` `.pmbank` assets from 10s+ captures.
- **Pure-stdlib Split-Expert local Wan 2.2 A14B driver (`tools/armature_core/wan22_local_driver.py`, `tests/test_wan22_local_driver.py`):** Adds `Wan22ModelSpec`, strict `16`-px spatial and `4n+1` temporal frame validation (`Wan22DriverError`), Split-Expert ComfyUI workflow graph builders (`SaveLatent -> POST /free -> LoadLatent + VAEDecodeTiled`) with `shift=8.0` T2V and `shift=5.0` I2V defaults, `T2V`/`I2V`/`10s` chained generation, and native 16 fps MP4 export.
- **8-leg arachnid mocap & `ARACHNID_PMBANK_v1` (`tools/armature_core/arachnid_mocap.py`, `tests/test_arachnid_mocap.py`):** Adds `ARACHNID_PMBANK_v1` binary CRC32 codec (`1,052 B`, `pack_arachnid_pmbank` / `unpack_arachnid_pmbank` / `inspect_arachnid_pmbank`), anatomical `(side, Z)` leg mapping (`anatomical_leg_map`), body-axis lateral corridor overhead 8-leg tracker (`track_spider_overhead_video`, lazy `cv2` import preserving `lazy_third_party_roots()`), multi-cycle ensemble distiller (`distill_arachnid_pmbank`), and 6-gate radial 3-bone claw IK synthesizer (`synthesize_arachnid_from_pmbank`, `verify_arachnid_ik_gates`, `GateArachnidMocap`).
- **Localhost MP4 Review Desk (`tools/armature_core/review_desk.py`, `tests/test_review_desk.py`):** Adds zero-dependency stdlib HTTP Review Desk (`start_review_desk`, `build_review_handler`, default `127.0.0.1:8792`) with HTTP `Range` scrubbing, path-traversal confinement, atomic `review_ledger.json` + `review_events.jsonl` persistence, and Markdown/CSV/JSON handoff exporters.
- **Installed CLI expanded to 15 subcommands (`tools/armature_core/cli.py`, `npm/bin/armature.mjs`):** Adds `armature review` (`--check`, `--export-md`, localhost serve), `armature arachnid {inspect,verify}`, `armature mocap-gate check`, and `armature wan22 emit-graph` under the shared `<PREFIX>_OK` / `<PREFIX>_HALT` contract, and registers all 54 `SURFACE` modules (`53` CPython + `blender_scene`).

## [0.9.0] - 2026-12-22

**Multi-backend character rig grading, LBS FK deformation stress testing, closed-form five-finger cylindrical weapon grasp, C2 SO(3) flow / 1,584-byte `.pmbank` procedural math, and hybrid UE5 / SOMA77 video-lift retargeting.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target).

### Added
- **Multi-backend rig grader & LBS FK deformation stress tester (`tools/armature_core/rig_audit.py`, `pose_check.py`, `tests/test_rig_audit_v09.py`, `tests/test_pose_check_v09.py`):** Grades rigged GLBs across backends (`RigAuditError`) and exercises live LBS forward kinematics (`pose_check.py`, lazy `PIL` import preserving `lazy_third_party_roots()`) to verify joint responsiveness and zero NaN matrices before animation.
- **Closed-form five-finger cylindrical grasp solver & glTF writer (`tools/armature_core/grasp.py`, `grasp_gltf.py`, `docs/closed-form-two-handed-grasp.md`, `tests/test_grasp.py`, `tests/test_grasp_gltf.py`):** Density-independent 6 mm double-wall hand skin binding (`compile_clean_5finger_hands`), bounded two-bone arm IK with coupled swivel and zero-axial-twist wrist solving (`solve_arm_bounded`), closed-form thumb CMC opposition + pure local-X distal phalanx wrapping (`solve_cylindrical_fingers`), FOH matrix-exponential blade filtering, and `GateGrip` audit gates (`verify_grip_and_wrist_gates`).
- **Sprint 86 C2 SO(3) flow, exact `J_L^-1` inertializer, multi-clip glTF baker & `1,584 B` `.pmbank` (`so3_flow_and_inertializer.py`, `glb_rig_compiler.py`, `gltf_multiclip_baker.py`, `sprint86_pose_compiler.py`, `gate_smoothness_sparc_ldlj.py`, `gate_gait_naturalness.py`, `mesh_extremity_gate.py`, `production_round2.py`, `production_round2_driver.py`):** Pure-MIT zero-`bpy` 60 Hz LINEAR multi-clip GLB baking with float64-inverted Fortran IBMs, Froude 5-landmark transfer across humanoid/colossus/8-leg arachnid archetypes, and CRC32-verified `1,584 B` SIMD-aligned `v0x0086` / `v0x0087` `.pmbank` Troje `K=8` FP16 Fourier banks.
- **Hybrid UE5 / SOMA77 video-lift retargeter & `.pmbank` distiller (`tools/armature_core/mocap_glb_retarget.py`, `mocap_retarget.py`, `tests/test_mocap_retarget.py`, `tests/test_mocap_glb_retarget_and_omni_lift.py`):** Pure-MIT (`numpy`, `scipy`, `pygltflib`) retargeter over shared 65-bone UE5/Quaternius skeletons (`KinemIQ CC0`, `100STYLE CC BY 4.0`, `CMU NSF`) and local `SOMA77` `.npz` 3D video-lift arrays (`load_gemx_soma_npz` ground-plane leveling, heading alignment, 30->60 Hz cubic/SLERP resampling), paired with coaxial medial palms, semi-rigid leather boot soles, closed-form 10-finger 2H & 5-finger 1H sword lock (`654/654` exact frames, `0.0005 mm` Blender pommel lock), and `distill_walk_clip_to_pmbank_v86` / `synthesize_walk_from_pmbank_v86` (`0.13 deg` rot / `2.02 mm` ankle RMSE, zero neural network at runtime).

### Changed
- **Runtime dependencies & censuses (`pyproject.toml`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `tools/armature_core/cli.py`, `errors.py`, `tools/lift_solve.py`):** Added `scipy>=1.11,<2` and `pygltflib==1.16.5` to runtime dependencies and CI/release test installs, registered all 49 `cli.SURFACE` modules (`48` CPython + `blender_scene`), added `GateGrip` re-export and `cmu` preset in `lift_solve.py`, and updated gate/evidence/refusal censuses (`tests/test_gates.py`, `test_core_solver_evidence.py`, `test_refusal_clauses.py`).

## [0.8.0] - 2026-12-20

**Exotic multi-limb rig inspection, hero face/hand/morph detection, socket-asset support, and new C1 motion presets.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target). Latest CI on Python `3.11`/`3.13` (`#46` `841b68c`): **8,614 passed, 132 skipped** (all 14/14 checks + CodeQL green).

### Added
- **Exotic, hero, and socket-asset GLB inspection (`tools/armature_core/external_rig.py`, `tests/test_external_rig_v08.py`):** Detects `serpentine`/`arachnid`/`multi_arm`/`floating` subtypes, 30-phalange hand conventions (`standard` and `facet`), `jaw`/`socket_eye_{l,r}` face nodes, glTF morph targets (`targetNames`), and `socket_*` nodes; adds `allow_unskinned` / `inspect_socket_asset_glb()`, strict `0x20` JSON / `0x00` BIN chunk padding verification, and `BIN` SHA-256 identity guard (`bin_sha256_mismatch`) ([#46](https://github.com/mcp-tool-shop-org/armature/pull/46)).
- **Exotic and vessel C1 motion presets (`tools/armature_core/creature_arc.py`, `tests/test_creature_arc_v08.py`):** Adds `serpentine_slither`, `arachnid_skitter`, `multi_arm_guard`, and `ship_gentle_roll` presets across `legs`, `arms`, `tentacles`, and `hull` chains with unit-norm, finite, identity-endpoint guarantees ([#46](https://github.com/mcp-tool-shop-org/armature/pull/46)).

### Changed
- **Refusal and gate census reconciliation:** Pinned `bin_sha256_mismatch` in `tests/test_refusal_clauses.py`, updated `armature_core` `family_raise_count` pin `855 -> 856` in `tests/test_gates.py`, and refreshed `atlas/` ([#46](https://github.com/mcp-tool-shop-org/armature/pull/46)).

## [0.7.0] - 2026-12-19

**External multi-limb GLB rig ingestion and C1 creature motion arcs.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target). Latest CI on Python `3.13` (`#44` `08b86f6`): **8,591 passed, 132 skipped** (`83.15%` line coverage across `tools/`, `--fail-under=80`).

### Added
- **External GLB rig ingestion (`tools/armature_core/external_rig.py`, `tests/test_external_rig.py`):** Validates and classifies external glTF 2.0 rigged GLBs across `biped`, `quadruped`, `winged_beast`, and `multi_limb` archetypes, checks skin/weight health (joint bounds, zero-weight vertices, row normalization), and enforces typed `ExternalRigError` refusals carrying inline evidence clauses ([#44](https://github.com/mcp-tool-shop-org/armature/pull/44)).
- **C1 creature motion arcs (`tools/armature_core/creature_arc.py`, `tests/test_creature_arc.py`):** Adds C1 smoothstep procedural gait, bilateral wing-flap, and tail-curl motion spec builders registered in `armature_core.cli.SURFACE` with typed `CreatureArcError` refusals ([#44](https://github.com/mcp-tool-shop-org/armature/pull/44)).

### Changed
- **Refusal and gate census reconciliation:** Updated `tests/test_gates.py` and `tests/test_refusal_clauses.py` for the new `ExternalRigError` and `CreatureArcError` clauses and regenerated `atlas/` ([#44](https://github.com/mcp-tool-shop-org/armature/pull/44)).

## [0.6.2] - 2026-12-19

**Cross-platform portability, OpenSSF governance evidence, coverage ratchet, and front-door parity.** Not 1.0.0: `filled` and `shotdiag.py` visual calibration remain open (`SHIP_GATE.md` keeps the `v0.x` target). Suite on the rig: **8,631 passed, 78 skipped** (`83.01%` line coverage across `tools/`, `--fail-under=80` in CI).

### Added
- **Cross-platform verifier (`verify.py`):** Stdlib-only Python mirror of `verify.ps1` supporting Linux, macOS, and Windows with `--no-site`, `--no-package`, `--pip-audit`, `--filter`, `--json`, and `--python`. Writes structured receipts under `outputs/verify/`.
- **Governance & OpenSSF evidence:** Added `CODE_OF_CONDUCT.md` (Contributor Covenant v2.1) and `GOVERNANCE.md` with maintainer governance, access continuity notes, and the OpenSSF Best Practices (`projects/17830`) Silver / OSPS Baseline L1-L3 evidence map (`implementation_languages: Python, JavaScript`).
- **Front-door parity tests:** Added `tests/test_front_door_parity.py` enforcing version agreement across `pyproject.toml`, `npm/package.json`, `CHANGELOG.md`, `README.md`, `SECURITY.md`, `SHIP_GATE.md`, and `site/src/site-config.ts`, plus presence of `CODE_OF_CONDUCT.md`, `GOVERNANCE.md`, and `verify.py`. Added `tests/test_verify_py.py` covering `verify.py` preflight, receipt output, `-O` parity refusal, and `PASS_PARTIAL`.

### Changed
- **Cross-platform `curl` resolution:** Added `armature_core.parts.resolve_curl_executable()` (`curl.exe` -> `curl` fallback with zero Python networking imports) and adopted it across `tools/build_submit_payload.py`, `tools/build_uploads_payload.py`, and `tools/fetch_run.py` (via `ARMATURE_CURL_BIN` with platform fallback inside the shared `pwsh` command).
- **CI coverage ratchet & Atlas bump:** Raised the Python `3.13` coverage floor in `.github/workflows/ci.yml` from `--fail-under=75` to `--fail-under=80` (latest measured CI coverage `83.01%`), bumped `@dogfood-lab/atlas` from `1.28.0` to `1.29.0`, and added `verify.py`, `CODE_OF_CONDUCT.md`, and `GOVERNANCE.md` to CI path filters.
- **Front-door reconciliation:** Updated `README.md`, `SECURITY.md`, `SHIP_GATE.md`, `CONTRIBUTING.md`, `site/src/site-config.ts`, `site/src/content/docs/handbook/roadmap.md`, and `site/src/content/docs/handbook/reading-a-halt.md` to `v0.6.2`, cross-platform `curl` egress wording (noting `build_routes_payload.py` delegates to those four tools without separate egress), `verify.py`, `fuzz/`, and OpenSSF Scorecard / `#17830`.

## [0.6.1] - 2026-12-08

### Security & CI
- **OpenSSF Scorecard & Best Practices hardening:** Added `.github/workflows/scorecard.yml` with SHA-pinned actions and least-privilege permissions, expanded `CONTRIBUTING.md`, `SECURITY.md`, and `SCORECARD.md` documentation/badges (`#38`, `#39`, `#40`), and tightened supply-chain pinning (`@dogfood-lab/atlas@1.28.0` in `.github/workflows/ci.yml`, `#37`).
- **Fuzzing & input-validation hardening:** Added Python/Atheris fuzz targets (`fuzz/fuzz_armature.py`, `fuzz/targets.py`) and regression corpus tests (`tests/test_fuzz_corpus.py`), plus bounded/validated canon and shotspec inputs (`tools/armature_core/canon.py`, `tools/armature_core/shotspec.py`) (`#39`).
- **CI & packaging hygiene:** Added `fuzz/**` and `CONTRIBUTING.md` to `.github/workflows/ci.yml` path filters, excluded `fuzz` from sdist packaging in `MANIFEST.in`, refreshed the `atlas/` repository map, and enabled pip Dependabot updates in `.github/dependabot.yml` (`#37`, `#39`).

## [0.6.0] - 2026-12-04

**Campaign #6 dogfood-swarm health pass (Stages A–D: 207 findings fixed) + Law 8 feature pass (15 capabilities), folding post-v0.5.0 shot diagnostics, gated weights, and route dispatch.** Not 1.0.0: `filled` remains open (`SHIP_GATE.md` keeps the `v0.x` target). Suite on the rig: **8,602 passed**, identical under `-O`.

### Added
- **Installed `armature` CLI expanded from 8 to 11 subcommands (`tools/armature_core/cli.py`):**
  - `armature weights check` & `armature weights list` (`--as-of`, `--ruling`, `--json`) exposing Gate `MEASURE_WEIGHT` (`tools/armature_core/measure_weights.py`) with SHA-256 verification, `DISTINCTIVE_BANNED_STEMS`, structured 4-key `CONDITIONAL` rulings, and 90-day licence-age advisories.
  - `armature shot measure` (`--frames`, `--out`, `--render-run` | `--static`, `--masks`, `--dinov2-weights`, `--weight-ruling`, `--overwrite`, `--json`) exposing Tier A camera and masked-identity shot diagnostics (`tools/armature_core/shotdiag.py`, preserving `followed: "NO THRESHOLD — CALIBRATION NOT YET RUN"`), plus `--weight-ruling` forwarding in `tools/measure_shot.py`.
  - `armature routes {check-weight,profiles,rulings,attribution}` (`--json`) and `armature verify --attribution-file PATH` exposing `route_gates` licence rulings, `GATED_WEIGHT_FAMILIES`, G1/hosted-tier profiles, and graph `CONDITIONAL` attribution templates.
  - `armature spec schema [--json]` and full normalised fields (`camera_type`, `channels`, `render_engine`, `animation`, `passthrough_keys`, `--show-normalised`) on `armature spec check`, plus `--json` across every `armature` subcommand.
- **Node launcher & `verify.ps1` ergonomics (`npm/bin/armature.mjs`, `verify.ps1`):**
  - Zero-dependency `armature --launcher-json` environment/pin probe (`exit 0` resolved / `127` unresolved), cross-platform subcommand `--help` interception, Python `>=3.11,<3.15` version bounds diagnosis, and 11-subcommand help/README tables (`npm` tarball remains strictly 4 files).
  - `verify.ps1 -Filter <expr>` (recording `overall = "PASS_PARTIAL"`, never `"PASS"`) and `-Json` stdout receipt output, plus restored `Get-Help .\verify.ps1 -Full` comment-based help across all 5 parameters.
- **Core solvers (`tools/armature_core/framing.py`, `startframe.py`, `glb.py`):**
  - NumPy-vectorized `framing.project_points` with shared `_projection_spans` validation and `_bisect` endpoint caching across `framing._extent` and `startframe.silhouette_extent` (scalar `framing.project` parity preserved).
  - True glTF 2.0 Appendix C cubic Hermite `CUBICSPLINE` interpolation with quaternion normalization and `bisect` `O(log K)` keyframe lookup in `glb.read_animation` (`source["cubicspline_samplers"]` provenance preserved).
- **Instruments & workflow orchestration (`tools/`):**
  - `tools/build_routes_payload.py` `uploads` and `submit` subcommands plus `--route` catalog resolution on `ledger` and `fetch`.
  - Multi-route dailies (`gate0`, `startframe`, `e13`) in `tools/make_sheet.py --dailies-manifest`, `--shot`/`--floor`/`--tracking`/`--smoothness` diagnostic rendering in `tools/make_startframe_sheet.py`, and `meta["spend"]["prompt_id"]` provenance fallback across Gate 0 sheets.
  - `$0` plain-CPython `tools/stage_render.py --dry-run` preflight without `bpy`, repeatable `--arm` + `--overwrite` in `tools/measure_clip.py`, and `--channel` filtering in `tools/compare_runs.py`.
- **Site & Starlight handbook (`site/`):**
  - Added `handbook/cli-and-workflow` covering all 11 `armature` subcommands, launcher flags, the 5-stage GLB-to-footage workflow, and `shotdiag` output rules; synced `handbook/license-gate` with `GATED_WEIGHT_FAMILIES`, `Gate MEASURE_WEIGHT`, structured `CONDITIONAL` rulings, and `armature-studio[media]`; added 3-command quickstart, supersampled multi-size icons, and `1200x630` `og-card.png`.

### Fixed & Changed (Stages A–D + Post-v0.5.0)
- **Stages A–D dogfood-swarm health pass (Waves 1–16, 207 findings fixed, 0 open):** path/symlink/JSON `allow_nan=False` hardening, `pack_pose_pack.from_motion_pipeline` staging-directory fix (`F-a1c57ac2`), `poll_history` `cloud_execution_failed` gate on remote Comfy Cloud errors, `route_gates.verify` G1 profile family normalization (`--family wan-vace`), `--help`/`-h` across all 80 `tools/*.py`, WCAG AA light/dark theme contrast, `<=80`-col CLI/epilog wrapping, and TrueType/measured text-fit + non-destructive crop headers across 13 sheet/CLI instruments.
- **Public-repo hygiene & ffmpeg / receipt consistency:**
  - Deleted 50 internal dispatch, consult, and role-governance files (moved to private store) and de-labelled the 89 remaining historical docs and index files; upgraded `tests/test_public_hygiene.py` to scan the entire repository with identifier-aware label matching and drive/`/mnt/` path coverage
  - Added `docs/engineering-rules.md` documenting only the engineering rules cited in `tools/`, `tests/`, and `specs/`, and repointed code, spec, README, and handbook rule citations from the removed internal guide
  - Added optional `[project.optional-dependencies]` `media = ["imageio-ffmpeg==0.6.0"]` (shipping GPL FFmpeg v7.1 on Windows x86_64 / macOS arm64 and v7.0.2 on Linux) in `pyproject.toml`, documented ffmpeg resolution precedence (`ARMATURE_FFMPEG` > `imageio-ffmpeg` > `PATH`, recorded as `ffmpeg_source` in receipts), and ensured receipt env-source fields (`identity_clause_source`, `ffmpeg_source()`, `from_env` / `ffmpeg_from_env`) reflect the path or binary actually used
  - Skipped `imageio-ffmpeg` in `tools/encode_control.py` on Intel macOS (`darwin` / `x86_64`, where the `0.6.0` wheel binary is built `--enable-nonfree`), resolving `ARMATURE_FFMPEG` > `PATH` > `none` and recording `imageio_ffmpeg_skipped` in receipts, and updated `docs/license-map.md` with full five-wheel provenance, GPL-2.0 §0 / GPL-3.0 §2 citations, and redistribution / codec-patent caveats
  - Removed internal labels and local paths from public code and docs (PR #33)
  - De-labelling `pinned_by` in `specs/E13-prompt.json` changes its `prompt_sha256` (`0ec902e0…` → `63a58097…`), so a rebuilt E13 record will not match the original run's digest

- **Structured `CONDITIONAL` rulings, shot diagnostics lows, route-gate false-refusal fixes, pinned licence links, and CI coverage:**
  - `tools/armature_core/measure_weights.py`, `tools/armature_core/shotdiag.py`: replaced the
    old truthy ruling keyword with structured
    `ruling={"by", "date", "scope", "licence_clause"}` validation (single-read 4-key snapshot,
    `date` bounded to `2000-01-01..UTC today`, only those 4 string-normalised fields recorded in
    the receipt, and explicit `scope` row coverage), refused missing/partial/out-of-scope/legacy/unexpected
    keyword calls with structured `MeasureWeightGate` errors (`code`/`message`/`hint`).
  - `tools/armature_core/shotdiag.py`: refused non-finite (`NaN`/`inf`) vectors, trajectory
    translation directions, `parallax_residual_px`, `gric_e`, and `gric_h` with `ShotDiagError`
    (`non_finite_direction`) before JSON serialization; verified `load_state_dict(strict=False)`
    reports zero `missing_keys` and only documented `DINOV2_ALLOWED_UNEXPECTED_KEYS`
    (`dinov2_state_dict_mismatch`); documented the injected `embedder=` contract and
    `MeasureWeightGate` bypass caveat in `shotdiag.py` and `docs/license-map.md`.
  - `docs/license-map.md`, `tools/armature_core/route_gates.py`, `tools/armature_core/measure_weights.py`:
    pinned GitHub and Hugging Face licence source links to commit/revision URLs, added dated
    Wayback archive snapshots alongside live non-git pages, and added a guard test against
    unpinned `/blob/main/`, `/raw/main/`, and `/resolve/main/` links.
  - `tools/armature_core/route_gates.py`: added `.bin` to `WEIGHT_SUFFIXES`, narrowed bare neutral
    family type tokens to allow-listed ComfyUI `type`-enum widget slots (`TYPE_ENUM_WIDGET_SLOTS`,
    e.g. `CLIPLoader` index 1 and `DualCLIPLoader` index 2), and restricted the neutral-parent
    exemption so it skips the family check only when the file basename carries no in-family token
    AND matches an `ALLOWED` or `CONDITIONAL` row in `RULED_COMPONENTS`
    (`loras/ltxv/smartphonesnapshot_v3.safetensors`). Note from #31: merged `lightx2v_` +
    in-family weight names (such as `lightx2v_da3_small.safetensors`) now refuse as
    `unclassified_in_gated_family` even under `allow=("lightx2v",)`.
  - `.github/workflows/ci.yml`: added `coverage` line measurement on the Python `3.13`
    matrix leg with a `--fail-under=75` ratchet floor (calibrated against `75.83%` measured total line coverage).

- **Licence-gate gap closure (`tools/armature_core/route_gates.py`, `docs/license-map.md`):**
  - Ban any `da3_large` / `da3-large` / `da3large` name (any case, separator, weight suffix,
    or HF cache path) unless `1.1` is explicitly present, keeping `DA3-LARGE-1.1` forms passing.
  - Added explicit `GATED_WEIGHT_FAMILIES` (`da3`, `depth_anything_v2`, `video_depth_anything`,
    `insightface`, `smpl`, `ltx`); unmatched names inside a gated family now refuse in
    `verify()` as `unclassified in a gated family` (`clause: unclassified_in_gated_family`),
    while out-of-family names keep `NOT IN THIS TABLE` reporting.
  - Added `.pkl` and `.onnx` to `WEIGHT_SUFFIXES` and mirrored `smpl_v1.1.0` plus
    InsightFace weights `inswapper_128_fp16`, `glintr100`, `scrfd_10g_bnkps`, and `w600k_mbf`
    from pinned licence documents.
  - Ruled the four `Depth-Anything-V2-*-hf` Transformers ports (`-Base-hf`, `-Large-hf`,
    `-Metric-Indoor-Large-hf`, `-Metric-Outdoor-Large-hf`) from their pinned model cards.
  - Aligned `smpl_` pattern matching with `docs/license-map.md` (`basicModel_*` / `SMPL_*`),
    extended LTX row matching to underscore and no-hyphen spellings, gave `da3_giant.safetensors`
    its own row citing both 1.0 and 1.1 `ComfyUI-DepthAnythingV3` mappings, and replaced
    role labels in `docs/license-map.md` with plain wording.
  - Hardened gated-family and `DA3-LARGE` matching against bypasses:
    - Anchored `cleared_patterns` per path segment (basename stem or Hugging Face repo segment)
      so a cleared token clears the path only when the weight carries cleared variants and
      every in-family parent folder is cleared or a bare neutral family/container name.
    - Required `1.1` in `DA3-LARGE` paths to stand as the version segment directly after the
      model name inside the same path segment rather than anywhere in the path.
    - Executed the gated-family check whenever no `BANNED` row matched (and keyed `verify()`'s
      gated-family refusal on `gated_families`), so `ALLOWED`, `CONDITIONAL`, or `allow=`-waived
      `EXCLUDED` row matches never bypass in-family refusal.
    - Added `det_500m`, `det_2.5g`, `det_10g`, `1k3d68`, `2d106det`, and `genderage` stems to
      the `insightface` family patterns.
    - Pinned `LTX-Video 2B v0.9.5` in `docs/license-map.md` to commit `8984fa25007f` and
      narrowed the `ltx` cleared pattern to `ltx-video-2b-v0.9.5`.

- **Shot diagnostics (`shotdiag`, `measure_shot`, `measure_weights`):**
  - Tier A two-view camera error (`armature_core.shotdiag`, `tools/measure_shot.py`): OpenCV
    SIFT on background features outside the dilated Blender character mask, Essential matrix
    (known `K` via `framing.half_fovs`) plus Homography with Torr GRIC model selection,
    `t_unobservable` reporting on rotation-only pairs, pixel parallax residual on `--static`
    requests, and frame-0 anchored scoring with `followed: "NO THRESHOLD — CALIBRATION NOT YET RUN"`.
    Tier B (`facebook/map-anything-apache`) is documented as later, needing a grant.
  - Masked subject identity (`armature_core.shotdiag`): DINOv2 ViT-B/14
    (`facebook/dinov2-base` @ `f9e44c81`, Apache-2.0) CLS and in-mask `14x14` patch-token
    cosine on neutral-plate crops with occupancy and background/decoy/plate floor separation,
    behind a `"weights not present"` refusal (`weights_not_present`) and `MeasureWeightGate`
    (`MEASURE_WEIGHT` in `armature_core.measure_weights`). Defines no `GateFailure` in
    `shotdiag`; camera precedes identity in JSON records and `sheet_compose.diagnostic_lines`,
    and an identity block without a camera block refuses (`identity_without_camera_block`).
  - Licence map (`docs/license-map.md`): added the `Measurement tier — shot diagnostics`
    section (`2026-11-11`) for DINOv2, OpenCV 5.x, MapAnything-Apache (Tier B, not built),
    and the `MEASUREMENT_WEIGHTS` exclusions.

## [0.5.0] - 2026-09-07

**Stage D + feature pass on top of the health run.** Not 1.0.0: `filled` is still open (no maintainer-accepted shot used in a real project). SHIP_GATE keeps the v0.x target.

- Operator-facing pages re-measured against the v0.4.0 registries and the wave 6–26
  DOC-IMPACT rows: publishing versions, SECURITY provenance (public-only), `requires-python`,
  the ship-gate header, the licence-map reader note, `armature check`'s failing-row cause,
  `verify.ps1`'s two clean installs.
- **Stage D visual polish** (waves 29–32): 29 of 30 deferred Stage C looks amended, then
  43 confirming visual findings (3 HIGH) amended — halt-line wrap, argparse groups, sheet
  provenance clip, in-frame hands, head-crop, cadence representability. Serial floor after
  pin re-derivation: **7811 passed / 66 skipped**.
- **Feature pass** (waves 33–37): the irreversible spend now has an in-repo home
  (`tools/build_submit_payload.py`, dry-run / refuse-without-admission, ceiling ledger,
  `--uploads`, `--wait`; fetch `--resume`). Installed `armature` grew `canon`, `verify`,
  `spec check`, `donor check`. OpenPose-18 drawing, metric lift root, GLB animation ingest,
  `--set` scenery, mocap `--retarget`, FLF2V pair lock, `-m paid`. Confirming audit then
  executed 69 remaining capabilities. Local serial after pin-fix: **8051 passed / 59 skipped**.
- **CI:** `pip-audit` on python-tests (setuptools `>=83.0.0,<84`); Dependabot for Actions
  and pip; python-tests job timeout 90 min (3.11 `-O` needs it); rehearsal STATUS
  `RUN 34098347849`.
- Suite on CI `2aa5dc2`: python-tests 3.11 and 3.13 both green including `-O` and both
  clean rooms.

## [0.4.0] - 2026-09-06

**The health run: 832 findings fixed across three stages, and a suite that grew from 1,359 tests to 7,538.**
A dogfood swarm ran 28 waves over four days — ten audit and ten amend waves for defects and safety (Stage A),
two and four for proactive health (Stage B), one and one for what an operator reads and waits on (Stage C).
Every wave: seven domains audited in isolated worktrees, a ten-family cross-model panel re-rated every
finding, a five-reviewer local panel corroborated each case-file, and every approved finding was fixed with a test
seen red first and a family line naming the ground it stands on. Thirty Stage C findings are deferred as the
visual-polish stage's ground; nothing else is open. The floor is law: the last receipt reads 7,538 passed /
64 skipped, identical under `-O`, with the package build and two clean installs green. The first health pass's
notes, written at the time, follow the three stage summaries.

### Stage A — defects and safety (waves 1–20, 665 findings)

- **One halt contract for every CPython instrument:** `armature_core.parts.run_tool_main` — exit 0 on success,
  2 on a deliberate refusal, 1 on a crash, one strict-JSON `<TOOL>_HALT` line with six keys (`tool`, `outcome`,
  `gate`, `error`, `message`, `evidence`), `evidence.clause` the word a caller branches on; adopted by 50 tools
  of a population of 54, the rest recorded exceptions (the 21 Blender-side tools keep local handlers of the
  same shape; the clean-room classifier gate keeps its own because the clean room cannot import the package).
- **Gates raise named classes with evidence, never `assert`, never a bare `SystemExit`:** 148 family classes,
  a 698-word clause vocabulary held by the suite, every refusal on the paid path and the control sequence
  policed by a census keyed on the resolved shape rather than a spelling.
- **The paid path fails closed before a spend:** Gate ROUTE walks every hosted node and nested subgraph, refuses
  a graph carrying hosted nodes with no declared tier, asks the licence ruling table before the suffix predicate
  (a ruled name with an unknown extension is a refusal), and its receipt carries the tool version, the graph
  digest and the rulings' fetch dates against the licence map's 90-day advisory rule; Gate CANON prints
  `[canon] ARMED: <subject>` or `[canon] UNGATED: <subject> — <reason>` on every spend builder; every builder
  record carries `payload_sha256`; `--frame` is required at the saved-graph admission.
- **Instruments stopped reporting what they had not measured** — unequal runs, empty channel directories,
  stream-size mismatches, unhashable atlas images, non-finite point clouds, dropped framing objects — and the
  write-ordering law (refuse before the first write) is a census over the 70-tool population with three pins.

### Stage B — proactive health (waves 21–26, 128 findings)

- **The record index verifies itself** and skips by name where its sibling working copy is absent; the E02
  payload pins run everywhere from committed fixtures; the golden-frame environment record is a table of every
  host the hashes were verified on, held at the minor-version boundary.
- **CI and packaging are runner-honest:** the clean-room action clears `dist/` with an emptiness refusal, selects
  the wheel and sdist by a name derived from `pyproject.toml`, builds its rooms under `RUNNER_TEMP`; the lazy-import
  probe refuses by a named andon; `requires-python` is `>=3.11,<3.15`; `verify.ps1` states which pinned build it
  ran; every dependency the code imports is declared, and four rig-only assumptions the runner exposed were
  each reproduced under a CI-shaped environment before their fix.
- **Every census reads a resolved shape:** clause words as dict-literal keys, delegation as an AST call, the
  guarded-path list derived from what the suite opens, doubled laws and dated ceilings retired to one home each.

### Stage C — what an operator reads and waits on (waves 27–28, 69 findings; 30 deferred to visual polish)

- **Every parser says what its tool does and what every flag means** (69 parsers gained a description, more
  than 400 flags gained help text, `--codec` gained `choices=`); the four tools that spend or gate a spend carry
  an epilogue naming the route and what a refusal costs; `docs/tools.md` is generated from the docstrings.
- **A refusal names what it measured and what to change:** canon's refusals name the file and the valid set,
  the licence kill names the node, G2 names the run directory, the PNG writer names the path, the channel
  refusals carry the frame, channel and target path, the ALPHA law's refusals name their flags, 33 evidence
  dicts gained their clause word, and the halt line prints its own prose on any terminal encoding without
  ever losing its exit code.
- **A tool that would write over an earlier run refuses by name** (`output_already_exists`; `--overwrite` replaces
  and the record says so); **a tool that waits says it is alive** (a lowercase stderr progress line with the
  bound it will refuse at; every subprocess bounded; `*_exceeded_the_time_bound` refusals that never retry — a
  retry on the paid path spends credits that have no compensator); **a gate that fires after the output
  directory exists says what the directory holds.** The control-sequence exporter distinguishes a write failure
  from an unreadable spec; the eight seed specs share one ceiling-history file instead of eight copies.
- **README carries the operator contract:** "Reading a halt", "Running the suite", the split route line for the
  21 Blender-side tools; the publishing page and the ship gate are re-measured and dated.

### The first health pass, as written at the time (waves 1–8)


**The first health pass: 89 defects, most of them a check that reported safety it never
verified.** A dogfood swarm audited the tree in six domains, a cross-family panel re-rated the
findings, a family-different jury corroborated the wave, and six amend agents fixed every
approved finding with a test that was seen red first. The suite grew from 1359 to 1781 tests.

### Added

- **Every spend builder prints `[canon] ARMED|UNGATED: <subject>` and records the verdict under
  `gates.CANON`.** Gate CANON's escape was silent from the seven tools that author a spend and
  loud only from the diagnostic CLI; a record could not say whether canon was armed or escaped.
  `--canon-prompt` must now be the text the builder ships — gating a string other than the one
  shipped was a working skip.
- **The cascade and batch topology gates check that slot *k* carries frame *k*.** They required
  the caller's ordered per-frame source ids; an upload map keyed by unpadded names put `10.png`
  in slot 2 with "groups in frame order" printed. Upload maps must be keyed `00000`… or
  `00000.png`…, one shape per map, with no gaps.
- **G2 reports `unexpected` files beside `missing` and `empty`, and raises on them.** It counted
  expected filenames only, so a stale frame from a longer earlier run passed a shorter run's
  completeness check and reached the encoder.
- **`encode_control` refuses RGBA and non-8-bit frames** (`--alpha-over=R,G,B` makes a composite an
  explicit, recorded choice) and takes its frame population from the shot spec, not a bare
  directory listing. `--expect` checks the count.
- **Gate DONOR's framing clause counts the clip**, not only the frames the detector fired on, and
  the `thresholds=` parameter that let a caller disarm the andon is gone.
- **Gate ROUTE's verdict says what ran**: `N seed(s) NOT CHECKED for pinning` when the seed clause
  is skipped, and `WAIVED components [...]` when a licence row was waved — and only `EXCLUDED`
  rows can be waved; a `BANNED` (non-commercial) weight can no longer pass with one keyword.
  Gate PAIR's unknown-class detector keys on the `*ToVideo` role, not the `Wan` prefix. Every
  hosted node in a graph is graded, not the first one found. Nested subgraph definitions are
  walked.
- **The G4 tolerance is the gate's** (`gates.G4_TOLERANCE_PX`), no longer a shot-spec field a
  spec could widen to disarm it; **`asset.sha256` is required** in every shot spec, so a spec
  pins the bytes it was written against. Five committed specs lost their `gates` row (every
  value was the default) and the two E03 specs gained the hash their run manifests recorded.
- **The gait refuses every `stance_frac` but 0.5**, the one value the model represents; the
  integrator's ±1 stance endpoints and the literal half-cycle offset were valid only there, and at
  0.4 the hips travelled backward for a frame while the character walked forward.
- **`armature check` resolves function-local imports** and exits 1 with `needs-cv2` / `needs-PIL`
  on an install that cannot run its drawing functions; **the wheel declares its real runtime
  dependencies** (opencv-python-headless, Pillow, matplotlib) instead of numpy alone.
- **`release.yml`'s tag gate is unconditional** — a `workflow_dispatch` from a branch fails
  closed instead of reaching both registries with the tag comparison skipped; the manifests'
  version agreement is now also a test. The PyPI publish action is pinned to a commit SHA.
- **`verify.ps1` records an explicit outcome per leg**: an absent command is a FAIL, not the
  previous leg's zero; two legs added (clean-venv install-and-run, `npm audit`); an ANDON when
  `node`/`npm` are missing for the selected legs.
- **The sheet composers find a licence-verified font or refuse by name** (Arial → Liberation Sans
  → Noto Sans); `C:\Windows\Fonts` is no longer hard-coded, and CI installs Liberation
  explicitly so 23 sheet tests that always skipped there now run.
- Instruments stopped reporting what they had not measured: `measure_floor` refuses unequal or
  duplicate runs instead of truncating with `zip`; `compare_runs` refuses empty channel
  directories instead of printing `max_abs_diff 0`; `measure_cascade_clip` decodes at the
  stream's dimensions and refuses a mismatch; the E08 sheet renders every panel line from the
  record. `fetch_run` inspects curl's return code, indexes fallback paths, and halts on an
  unmapped source node.
- Tests: the E02 payload byte pins run everywhere on a committed fixture; a `-O` receipt for the
  gate every submitted graph passes; the pose-arc round-trip check gained the pytest wrapper its
  siblings had; twenty guards that depended on the caller's working directory are anchored.

### Fixed

- `build_camera_i2v_payload` requires `--start-frame` and hashes it (the sha256 flag was an
  optional ledger entry); the three animate/i2v builders resolve the seed default before Gate S.
- `gate_saved_graph.link_round_trip` walks both socket lists, so a socket the save/convert round
  trip dropped is a refusal, not a silent pass.
- `clipcompare.frame_fidelity` counts differing pixels, not channels ×3; `compare_runs` likewise.
- `glb.gate_atlas_untouched` reports `K unhashable` images instead of silently comparing only the
  hashable ones; `normalize_depth` reserves byte 0 for background — geometry starts at 1/255.
- `assembly.gate_no_paid_nodes` raises the gate, not a `TypeError`, on a node with no `class_type`.
- `lift_solve.round_trip_report` lost the `raise_on_fail` keyword that let a caller disarm it.

### Changed

- **Shot-spec contract:** no `gates` block; `asset.sha256` required. **Gait:** `GaitParams` accepts
  `stance_frac == 0.5` only. **Records:** the `ceiling` field in `specs/*seeds.json` is an object
  (`ceiling.note` carries the prose); assembly records name whose frames they hold.
- Verdict strings changed in `gate_atlas_untouched`, the CASCADE ceiling and topology gates, and
  Gate ROUTE; `compare_runs` renames `mean_abs_diff` → `mean_abs_diff_per_sample`;
  `measure_cascade_clip` names `first_frame` / `mid_frame` with a `frame_index`.
- `tests/blender/check_pose_arc_roundtrip.py` signals by a printed `POSE_ARC <json>` record, not
  an exit code, and accepts `--fps N`.
- `ci.yml` also triggers on `README.pypi.md` and `LICENSE` (they ride the sdist).

## [0.3.0] - 2026-08-18

**A spend that cannot name its subject creates nothing, and the index verifies itself.**

### Added

- **Gate CANON** — `armature_core.canon` plus the `canon_gate` tool. A machine-readable
  statement of what a subject **is**, keyed on surface, where a null occupant is a **hole rather
  than an absence** — an element list cannot show what it omitted. The router checks **both
  directions**: that the submission covers the canon, and that everything in the submission *is*
  canon. The reverse direction is the one that discriminates.
- **The gate fires before the output directory exists**, inside each of the **seven** payload
  builders that author a spend. Nothing in this repository submits — the payload builders write
  files and a session submits them — so the irreversible step this tree owns is *writing a
  payload*, and that is where the check lives. It `raise`s; it is not an `assert`, and the suite
  runs again under `-O` to prove it still fires.
- **A census-backed escape.** `--no-canon` on a subject that *has* canon is refused as a
  checkbox; with no subject at all it is refused as a skip flag; a canon file whose every
  occupant is unratified is refused outright, because a check that cannot fail is not a check.
- **Spatial binding in the schema** — a surface may name a bone, validated against the real
  sitelist census. Material and region bindings are carried and **labelled unbound** rather than
  implied.
- **Eighteen tests over the record index**, ten of them stdlib-only so they run in every CI job
  rather than skipping where the sibling library is absent. There were none before.

### Fixed

- **`armature_index.py build` never wrote a certificate**, despite the library's own docstring
  stating no such path existed. It now routes through `build_and_certify` and returns non-zero
  when its own verify refuses.
- **`health()` had no verb reaching it.** It computes the early, actionable form of a stale
  index — the signal that would have caught six dangling pointers days before `verify` failed.
- The index itself, rebuilt: it was six days old against a corpus that had grown from 45 files
  to 139. Three of its six dangling rows described **another repository's files** under
  armature-relative paths.

### Changed

- The front door loses a self-contradiction carried since v0.2.0 — it claimed *no package on any
  registry* three sections below `pip install armature-studio`.

**The registry names, corrected before the first publish.** `v0.2.0` was tagged and pushed
under the working names `armature-previz` / `@mcptoolshop/armature`; the maintainer's
Trusted Publisher was registered for **`armature-studio`** with workflow **`release.yml`**, and a
Trusted Publisher that does not match the manifest and workflow filename byte-for-byte does not
publish at all. Renamed rather than force-moving a pushed tag: `v0.2.0` stands as a tag that
was cut and never released, and **nothing was ever published under the old names.**

- PyPI project: **`armature-studio`**, matching the registered pending Trusted Publisher.
- npm package: **`@mcptoolshop/armature-studio`**, under the studio's existing scope rather
  than a new one — the org already exists, so no org has to be created for this package to
  have a home.
- `.github/workflows/publish.yml` → **`.github/workflows/release.yml`**, matching the
  registered Trusted Publisher's workflow filename exactly.

## [0.2.0] - 2026-08-15 (tagged, never released)

**The record becomes an installable toolkit.** Until now a version here marked a state of the
record and nothing more — `SHIP_GATE.md` said so plainly, because there was no manifest and
nothing was published. There is now.

### Added

- **`armature-studio` on PyPI** — `armature_core` packaged: the gates (`gates`, `route_gates`,
  `rig_gates`, `donor_gate`), the framing and turnaround solvers (`framing`, `turnaround`,
  `startframe`), the control-channel maths (`channels`, `openpose`, `aapose`, `landmarks`,
  `lift_solve`), the rig and mesh modules, and the contracts. numpy is the only runtime
  dependency; Python 3.10+.
- **`@mcptoolshop/armature-studio` on npm** — a **launcher, not a port**. It forwards the `armature`
  command verbatim to the Python that holds the truth, because re-implementing a threshold in
  a second language is how a threshold drifts. It will not install Python and will not
  `pip install` anything on your behalf: it distinguishes *no interpreter* from *an interpreter
  without the package*, prints the one command that fixes each, and exits non-zero.
- **The `armature` command** — `check` (imports every module and exits non-zero if any is
  missing), `modules` (what each is for, `--json` for machines), `where` (the docs, and the
  Blender invocation that actually works). Ten tests ride it, including the red case where a
  broken install must not exit 0, and both directions of the module-table check — a name with
  no file behind it, and a shipped module the table forgets. The second direction failed on
  first run and caught nine real omissions.
- **`.github/workflows/release.yml`** — publishing on `release: published` only, by **OIDC
  Trusted Publishing**, so no long-lived registry token exists anywhere. Both registries sit
  behind one gate: the suite, the suite again under `-O`, `twine check`, and a version-agreement
  check across the git tag, `pyproject.toml` and `npm/package.json`.

### Changed

- The rendering scripts are documented as **deliberately not console entry points**. They run
  inside Blender's own interpreter; a console script on the user's Python could not import
  `bpy` and would fail on its first line, so shipping one would be a promise the package cannot
  keep. `blender_scene` is packaged and reports `needs-blender` rather than counting as a
  defect.
- README, handbook and landing surfaces carry install instructions; `SHIP_GATE.md`'s
  no-manifest skip is retired by the manifest existing.

## [0.1.1] - 2026-08-13

A patch-scale state of the record, cut the same day as v0.1.0: the fourteenth experiment
closed and the free route's LoRA scene-lever priced live.

### Added

- **E14 closed — the LoRA scene-lever bake-off**
  ([spec](docs/experiments/E14-lora-scene-lever.md) →
  [report](docs/experiments/E14-report.md) →
  [closing ruling](docs/experiments/E14-closing-ruling.md), with both sessions' predictions
  committed before the first submission). Two arms against the byte-pinned E12 wave-3
  graph, two generations at a ceiling reached exactly, zero partner credits. The transfer
  premise — the experiment's central ASSUMED question — resolved live on both arms: a
  T2V-trained style LoRA binds visibly on the Fun-Camera derivative weights. The verdicts
  of record: the style transform held on both arms; the character held on
  `technically_color` and failed on the SmartphoneSnapshot pair. The winner carries two
  standing caveats, recorded where they bind: the served single file's expert tier is
  unresolvable in-graph (Gate PAIR reports NOT VISIBLE rather than a pass no gate
  verified), and the `technically_color` grant sets `allowNoCredit: false` — published
  footage from that arm carries a credits line for renderartist.
- **`tools/build_lora_arm_payload.py`** — the in-repo arm builder: the LoRA insertion
  point measured from the served template's walked subgraph rather than inherited from
  convention, Gate LEDGER's break-aware boxes declared before the diff runs, and
  **Gate PAIR_TIER**, which raises on a crossed tier-labeled pair and reports NOT VISIBLE
  for an unlabeled single file. 32 tests, including the red test for the crossed pair the
  spec named in advance.
- **Consult #11** (`docs/comfy-consult-11.md`, kept privately) — the
  GLB→2.5D-sprite side question ruled reference-not-route: the local catalog's honest
  limit banked (no headless mesh-camera render; the wired-camera path is splat-only;
  Load3D's camera is serializable node state with round-trip fidelity NOT VISIBLE), the
  capability located on the existing headless shelf, and orthographic projection named as
  the one genuine gap — a candidate small spec, not dispatched.
- `specs/E14-seeds.json` and the byte-pinned E12 wave-3 fixture
  (`tests/fixtures/E12-w3-camera-i2v.api.json`), so the arms rebuild from the repo alone.

### Fixed

- **`make_thesis_sheet.py` stopped lying twice** — both defects the repo's named class, a
  literal that lies when reused: the reference plate was silently dropped for any first
  row not labelled `CONTROL`, and default captions fabricated a turnaround azimuth for
  video frames. Four regression tests ride the fix; E03's socket prose removed from the
  shared composer.

### Changed

- The grading law gains its complement, written in the E14 closing ruling: no session's
  frame-read approximates identity either — an identity prediction is graded only by the
  eye that holds the canon, and grading waits for the verdict.
- The role-boundary law gains its mechanical form after a disclosed, ruled deviation: an
  executor who finds binding documents self-contradictory halts and reports, the way a
  gate fires; role identity comes from the dispatch mechanics, never a session's
  self-impression.
- Front door, handbook and landing surfaces carry fourteen closed, three routes measured,
  and the winner's caveats. Suite at the close-merge: **1183 passed, 13 skipped** on the
  rig.

## [0.1.0] - 2026-08-13

The first marked state of the record. Founded 2026-08-10; twelve experiments closed and a
thirteenth dispatched by 2026-08-13.

### What this version marks

**The instruments.** Headless-Blender staging and render (`tools/stage_render.py` and the
scene layer under `tools/armature_core/`), the control-channel encoders, the payload
builders for each generation tier, the rig line (`rig_character.py`, `rig_repair.py`,
`rig_bake.py`) and the measurement and sheet-composition tools that every experiment is
read off. **1005 tests passing on the rig, 13 skipped** — rig-local tests skip visibly
rather than passing silently, and the suite runs a second time under `-O` so that gates
which must raise are proven not to be `assert`s the interpreter may delete.

**The gates.** G1 generator legality · G2 completeness · G4 bbox sanity · G5 convention
conformance · G6 subject motion · R control-video round-trip · B batching · S seed
registration · N rig names · P rest pose · D determinism · ROUTE subgraph blueprints ·
PAIR conditioning-class to weight-family · the break-aware LEDGER (named fields must
move, unnamed must hold) · BACKDROP (start-frame discrimination at measured thresholds).
Each was earned by a specific silent failure,
each raises rather than asserts, and each carries the story of what it exists to catch in
its own docstring.

**The routes.** Two, plus one under probe. The **driven route** — rig-rendered pose sticks
into the Animate tier — is proven at shot level and parked for AI-animation buildout. The
**free route** — a GLB-authored start frame into the I2V and camera tiers — holds identity
unanchored and, at the catalog's 6.0 / uni_pc baseline adopted in E12, holds a handed world
to the last frame on two seeds. The **composed route** — authored references into a hosted
identity-lock tier — is E13's probe, dispatched 2026-08-13 with its per-route disclosure
note in the spec.

**The record.** `docs/experiments/` carries E01–E13 as spec → report → ruling, amendments
appended in place with dates and reasons. `docs/license-map.md` carries a retrieved licence
document for every adopted dependency, with UNVERIFIED treated as NO. `docs/audit-first-arc.md`
audits the founding arc against itself. `docs/index/armature.db` is the derived record
index. Withdrawn and superseded approaches stay in the tree — `tools/superseded/`, runnable,
with the reason — because a falsified approach that leaves the tree becomes doctrine again.

**The laws that were paid for.** Per-route disclosure for any route through a third-party
tier (2026-08-12). A Trajectory row on every credit-spending spec. Authored image inputs
carry alpha rather than a baked void. A licence row is not a wiring claim — the graph must
be shown to load the weights the row names. Binding documents are read from `main` at
dispatch time. The code-enforced rules are recorded in `docs/engineering-rules.md` (`#per-route-disclosure`, `#alpha-law`, `#licence-row-not-wiring-claim`), while the workflow rules and the measurements behind them are kept privately.

**The public surfaces.** README with its seven translations — landed before this tag was
cut, per the release-ordering rule that a tag is immutable and stale translations under it
are forever; the landing page and the five-page handbook under `site/`, deployed to GitHub
Pages; SECURITY.md with a threat model measured against the tree; this changelog; and
SHIP_GATE.md carrying the hard-gate results as they actually stand — `shipcheck audit`
exits 0 at this version.

### What this version deliberately does not mark

- **Not a release of software anyone installs.** Nothing publishes to npm or PyPI. The
  names are reserved (`docs/publishing.md`) and unused.
- **Not a claim that the pipeline is finished.** Arms and hands at speed still fail at f80
  on both seeds at both settings (E12), and the lever chosen is presentation-first staging
  with mesh surgery as the fallback.
- **Not a camera claim on photographic worlds.** The horizon instrument found no seam to
  measure across all four E12 clips; a seam-free camera instrument is owed before any
  camera number is read on a real room.
- **Not a stable API.** Tool flags, spec schemas and node maps have moved between
  experiments and will move again; the record documents each move rather than promising
  it will not happen.

