---
title: CLI & workflow
description: Reference for all 19 installed armature CLI commands, npm launcher flags, the staged GLB-to-footage workflow, and shotdiag interpretation.
sidebar:
  order: 3.5
---

armature's installable surface is `armature_core` (on PyPI as `armature-studio`, and on npm as the `@mcptoolshop/armature-studio` launcher forwarding to your Python environment). Every `armature` subcommand runs under plain CPython with zero Blender dependency — while the rendering tools (`tools/stage_render.py`, `tools/render_turnaround.py`, and the 20 other Blender-side instruments) stay in the repository because they execute inside Blender's own Python interpreter (`blender -b -P tools/<name>.py -- <args>`).

The deliverable across the whole workflow is **shot footage** — film, cutscenes, character performance, or any shot image-to-video can produce from a staged GLB scene. A game is one consumer of that footage, never the boundary.

## Installed CLI commands (19 subcommands)

Every gate-bearing subcommand follows the [Reading a halt](../reading-a-halt/) contract: exit `0` (`<PREFIX>_OK {json}` or raw JSON under `--json`), exit `2` on a deliberate refusal (`<PREFIX>_HALT {json}` with `evidence.clause`), and exit `1` on an unhandled crash or broken install (`check`).

| # | Command | Prefix | `--json` | Mode |
|---|---|---|---|---|
| 1 | [`check`](#1-armature-check) | *(probe)* | Yes | Offline CPython |
| 2 | [`modules`](#2-armature-modules) | *(list)* | Yes | Offline CPython |
| 3 | [`where`](#3-armature-where) | *(paths)* | Yes | Offline CPython |
| 4 | [`gates`](#4-armature-gates) | *(lookup)* | Yes | Offline CPython |
| 5 | [`canon`](#5-armature-canon) | `CANON` | Yes | Offline CPython |
| 6 | [`verify`](#6-armature-verify) | `VERIFY` | Yes | Offline CPython |
| 7 | [`spec`](#7-armature-spec) | `SPEC` | Yes | Offline CPython |
| 8 | [`donor check`](#8-armature-donor-check) | `DONOR` | Yes | Offline CPython |
| 9 | [`weights`](#9-armature-weights) | `MEASURE_WEIGHT` | Yes | Offline CPython |
| 10 | [`shot measure`](#10-armature-shot-measure) | `MEASURE_SHOT` | Yes | Offline CPython |
| 11 | [`routes`](#11-armature-routes) | `ROUTE` | Yes | Offline CPython |
| 12 | [`review`](#12-armature-review) | `REVIEW` | Yes | Local check / localhost HTTP |
| 13 | [`arachnid`](#13-armature-arachnid) | `ARACHNID` | Yes | Offline CPython |
| 14 | [`mocap-gate`](#14-armature-mocap-gate) | `MOCAP_GATE` | Yes | Offline CPython |
| 15 | [`wan22`](#15-armature-wan22) | `WAN22` | Yes | Dry-run emitter (no GPU) |
| 16 | [`multimorph-mocap`](#16-armature-multimorph-mocap) | `MULTIMORPH_MOCAP` | Yes | Offline CPython |
| 17 | [`clip-scan`](#17-armature-clip-scan) | `CLIP_SCAN` | Yes | Offline CPython |
| 18 | [`pmbank`](#18-armature-pmbank) | `PMBANK` | Yes | Offline CPython |
| 19 | [`procedural`](#19-armature-procedural) | `PROCEDURAL` | Yes | Offline CPython |

*(Note: `self_collision_ik` and `garment_sim` ship as pure-CPython `armature_core` Python solver modules rather than separate CLI subcommands; see [Local mocap, Wan 2.2, zero-clip auditing & Review Desk](#local-mocap-wan-22-zero-clip-auditing--review-desk) below.)*

### 1. `armature check`

```bash
armature check [--json]
```

Imports every module listed in `armature_core.cli.SURFACE` (61 modules — 60 pure CPython + `blender_scene`; `cli` itself is the 62nd module in `armature_core`, adding `procedural` in v0.12.0 alongside v0.11.0's `garment_sim`, `glb_clip_scanner`, `self_collision_ik`, `multimorph_mocap`, and `pmbank_inspect`, v0.10.0's `foot_head_stabilizer`, `mocap_quality_gate`, `wan22_local_driver`, `arachnid_mocap`, and `review_desk`, and v0.9.0's `rig_audit`, `pose_check`, `grasp`, `grasp_gltf`, `so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`, `mocap_glb_retarget`, and `mocap_retarget`) and resolves function-local imports (`cv2`, `matplotlib`, `PIL`, `numpy`, `scipy`, `pygltflib`) without executing render bodies.

- `blender_scene` is reported as `needs-blender` outside Blender (expected).
- Any missing module or unresolved function-local dependency prints `UNRESOLVED: ...` and exits `1`. This is a non-gate probe (it does not emit `CHECK_OK` or `CHECK_HALT`).
- `--json` returns:

```json
{
  "version": "0.13.0",
  "modules": {"gates": "ok", "blender_scene": "needs-blender"},
  "module_rows": [
    {"module": "gates", "status": "ok", "error": null, "message": null, "missing_root": null}
  ],
  "missing": []
}
```

### 2. `armature modules`

```bash
armature modules [--json]
```

Lists all 61 `SURFACE` modules in `armature_core` and what each one owns.

- `--json` returns an array of `{"module": "<name>", "purpose": "<summary>", "gates": ["<GATE_ID>", ...]}` objects derived from the `GateFailure` subclasses each module exposes.

### 3. `armature where`

```bash
armature where [--json]
```

Prints where the handbook site, GitHub repository, and headless Blender render scripts live.

- `--json` returns `{"docs": "...", "repo": "...", "render": "blender -b -P tools/render_turnaround.py -- --glb X.glb --out D"}`.

### 4. `armature gates`

```bash
armature gates [--gate ID] [--json]
```

Reverse lookup from a halt receipt's `"gate"` field across all 42 `SURFACE` gate IDs (`ALPHA`, `ARACHNID_MOCAP`, `ASSEMBLY`, `ATLAS`, `B`, `BACKDROP`, `CADENCE`, `CANON`, `CASCADE`, `CLIP_SCAN`, `COMPOSITOR`, `CROP`, `D`, `DONOR`, `FACING`, `FRAME`, `G1`, `G2`, `G4`, `G5`, `G6`, `GAIT`, `GRASP`, `MEASURE_WEIGHT`, `MOCAP_QUALITY`, `MULTIMORPH_MOCAP`, `N`, `P`, `PAIR`, `PARTS`, `PIN`, `PMBANK`, `PROCEDURAL`, `R`, `RELIFT`, `RESAMPLE`, `RIGID`, `ROUTE`, `S`, `SOLVE`, `TURN`, `WHOLE`) to the `SURFACE` module(s) that raise it. (The four spend/network tool-level gates — `SUBMIT`, `CEILING_BUDGET`, `UPLOAD`, and `ROUTES` — live under `tools/` rather than `SURFACE` and are documented in the workflow below.)

- Omit `--gate` to list every registered gate ID and its module(s).
- Pass `--gate <ID>` to resolve a single gate ID; an unknown ID exits `2` (`{"error": "unknown_gate", "gate": "...", "known": [...]}` under `--json`).

### 5. `armature canon`

```bash
armature canon {resolve,coverage,check,spend,subjects} [--roots DIR ...] [--census PATH] [--json]
```

Command-line interface to **Gate CANON** (`CANON_OK` / `CANON_HALT`), using the same library checks that fire before output directory creation inside the seven `canon_spend` payload builders. Shared flags `--roots` (repeatable canon directory) and `--census` (override census JSON) apply across all five sub-actions:

| Sub-action | Flags | What it does |
|---|---|---|
| `resolve` | `--subject <id> [--json]` | Resolves a census subject to `RESOLVED` (with `path` and `coverage`) or `IDENTITY_ONLY` (when `surfaces` is `null` in the census). Refuses unknown IDs (`unknown_subject`). |
| `coverage` | `--canon <path> [--json]` | Reports `ratified` and `holes` surface counts for a canon surfaces JSON file. |
| `check` | `(--subject <id> \| --canon <path>) --prompt <text> [--json]` | Checks a prompt in both directions (canon coverage and prompt residue / `blocked_additions`). Spends nothing; `--subject` and `--canon` are mutually exclusive (`subject_and_canon_both_set`). |
| `spend` | `--prompt <text> [--subject <id>] [--no-canon] [--canon-prompt <text>] [--out <dir>] [--json]` | Runs `canon.gate_write`. Refuses missing `--subject`, `--no-canon` on a subject with ratified canon, `--canon-prompt` mismatching `--prompt` (`gated_text_is_not_shipped_text`), or a non-empty `--out` directory (`out_dir_not_empty`, writing nothing to disk). |
| `subjects` | `[--json]` | Lists all census subjects from `gate_census_table`, showing `ARMED` vs `IDENTITY_ONLY`, surface paths, and reasons. |

### 6. `armature verify`

Runs **Gate ROUTE / PAIR** (`route_gates.verify`) on a saved or API-format ComfyUI workflow JSON under pure CPython (`VERIFY_OK` / `VERIFY_HALT`):

```bash
armature verify graph.json \
  [--family wan] \
  [--frame=W,H,L | --hosted-tier TIER] \
  [--allow KEY ...] \
  [--attribution JSON | --attribution-file PATH] \
  [--carries-no-sampler] \
  [--json]
```

- `--family`: generator family (`wan`) or G1 profile (`wan-vace`, `wan-fun-control`, `wan-animate`, `wan-i2v`, `wan-fun-camera`). Defaults to `wan`.
- `--frame=W,H,L`: supplies `(width, height, length)` to Gate L. Always use `=` syntax when testing negative values (`--frame=-16,480,81`), because `argparse` treats a space-separated leading `-` as a flag.
- `--hosted-tier TIER`: selects a hosted partner envelope from `HOSTED_TIER_RULES` (for example `wan2.7-r2v`: resolutions `720P`/`1080P`, ratios `16:9`/`9:16`/`1:1`/`4:3`/`3:4`, duration `2..10s`). Mutually exclusive with `--frame` (`two_answers`).
- `--allow KEY`: repeatable waiver for methodology `EXCLUDED` rows (such as `lightx2v`). Cannot waive `BANNED` licence rows (`conditional_allow_on_a_banned_row`).
- `--attribution JSON` / `--attribution-file PATH`: mutually exclusive inputs supplying a JSON object or list of attribution records (`{"component", "creditor", "source", "text"}`, optional `"kind"`) required for `CONDITIONAL` components. Missing or unreadable files fail closed via `RouteGate`. Build entries from the graph with `armature routes attribution <graph>`.
- `--carries-no-sampler`: asserts the graph intentionally contains no sampler node.

### 7. `armature spec`

```bash
armature spec {check,schema} [options]
```

Preflights shot-spec JSON files under pure CPython before launching Blender (`SPEC_OK` / `SPEC_HALT`).

- `armature spec check <spec.json> [--g1] [--asset] [--show-normalised] [--json]`:
  - Loads and normalises the spec via `shotspec.load_spec`. Summary fields include `path`, `name`, `generator`, `resolution`, `frames`, `g1`, `camera_type`, `channels`, `render_engine`, `animation`, and `passthrough_keys` (any `_`-prefixed annotation keys).
  - `--g1`: runs Gate `G1` (`gates.g1_generator_legality`) on `resolution.width`, `resolution.height`, and `frames.count`. Requires a concrete G1 profile name (such as `wan-vace`), not bare `wan`.
  - `--asset`: runs `shotspec.resolve_asset` to confirm `asset.path` exists on disk and matches `asset.sha256` (unchecked unless `--asset` is passed).
  - `--show-normalised`: emits the full normalised spec (internal `_`-prefixed helper fields stripped, preserving the explicit `passthrough_keys` list).
- `armature spec schema [--json]`: prints `SPEC_KEYS`, `KNOWN_CHANNELS`, `KNOWN_CAMERA_TYPES`, `KNOWN_ENGINES`, `ANIMATION_MODES`, and `DEFAULTS`.

### 8. `armature donor check`

```bash
armature donor check --frames <dir> --detection <json> [--json]
```

Runs **Gate DONOR** (`donor_gate.check_donor_clip`, `DONOR_OK` / `DONOR_HALT`) to grade a clip for baseline fitness before lifting. Reads numerically named PNG frames and a detection JSON (`{"rows": [...]}` from `lift_clip.py` `detection_raw.json`, or a bare list of detection rows) without running MediaPipe.

### 9. `armature weights`

```bash
armature weights {check,list} [options]
```

CLI interface to **Gate MEASURE_WEIGHT** (`armature_core.measure_weights`, `MEASURE_WEIGHT_OK` / `MEASURE_WEIGHT_HALT`). Strictly offline with zero bypass flags for `BANNED` or `UNVERIFIED` weights.

- `armature weights check <path> [--repo-id REPO] [--revision REV] [--ruling JSON] [--json]`: hashes `<path>` with stdlib `hashlib.sha256` before any ML loader imports, checks `DISTINCTIVE_BANNED_STEMS` and `MEASUREMENT_WEIGHTS`, and validates `--ruling` JSON into the required 4-key structured mapping (`by`, `date`, `scope`, `licence_clause`; malformed rulings refuse with `invalid_conditional_ruling`).
- `armature weights list [--as-of YYYY-MM-DD] [--json]`: lists all `MEASUREMENT_WEIGHTS` rows (`repo_id`, `revision`, `filename`, `verdict`, `licence`, pinned vs unpinned `sha256` status, and 90-day `licence_advisory_after`) alongside `DISTINCTIVE_BANNED_STEMS`.

### 10. `armature shot measure`

Runs `armature_core.shotdiag` Tier A camera diagnostics and optional DINOv2 ViT-B/14 masked identity on lossless `NNNNN.png` frames (`MEASURE_SHOT_OK` / `MEASURE_SHOT_HALT`):

```bash
armature shot measure \
  --frames DIR --out PATH \
  (--render-run DIR | --static) \
  [--masks DIR] [--lens-mm MM] [--sensor-mm MM] [--label NAME] \
  [--floor-frames DIR] \
  [--reference PATH --decoy-reference PATH [--decoy-label NAME] \
   --dinov2-weights PATH [--weight-ruling JSON]] \
  [--overwrite] [--json]
```

See [Reading shotdiag & measure_shot output](#reading-shotdiag--measure_shot-output) below for contract rules (`NO THRESHOLD — CALIBRATION NOT YET RUN`, `t_unobservable`, and `identity_without_camera_block`).

### 11. `armature routes`

```bash
armature routes {check-weight,profiles,rulings,attribution} [--json]
```

Offline inspection of `route_gates` licence rules, generator envelopes, and graph obligations:

| Sub-action | Flags | What it reports |
|---|---|---|
| `check-weight <name_or_path>` | `[--class NODE_CLASS] [--json]` | `rulings_for`, `rulings_for_class`, `unclassified_gated_families_of`, and `licence_advisory_after`. |
| `profiles` | `[--json]` | `gates.GENERATOR_PROFILES` (`dim_divisor`, `frame_form`, `max_frames`), `route_gates.PROFILE_FAMILY` / `GENERATOR_RULES`, and `HOSTED_TIER_RULES` (`resolutions`, `ratios`, `duration_s`). |
| `rulings` | `[--advisory-only] [--as-of YYYY-MM-DD] [--json]` | `RULED_COMPONENTS` and `GATED_WEIGHT_FAMILIES` with 90-day `LICENCE_ADVISORY_DAYS` aging status. |
| `attribution <graph>` | `[--json]` | Builds `attribution_entry_for(k)` payloads for `conditional_component_keys(graph)` without auto-crediting `verify`. |

### 12. `armature review`

```bash
armature review [--desk DIR] [--check | --export-md] [options]
```

Validates or serves a localhost-only MP4 Review Desk (`armature_core.review_desk`, `REVIEW_OK` / `REVIEW_HALT`):

- `--desk DIR`: directory containing `catalog.json`, clip media files, and `review_ledger.json` / `review_events.jsonl`.
- `--check`: non-blocking validation of `catalog.json`, media file presence, and verdict counts (`PASS`, `POLISH`, `FAIL`, `REASSIGN`, `UNJUDGED`).
- `--export-md [--include-unjudged] [--out PATH]`: non-blocking Markdown ledger summary export.
- `--host HOST` (default `127.0.0.1`) / `--port PORT` (default `8792`) / `--title TITLE`: launches the stdlib HTTP Range-streaming review server with path-traversal confinement and atomic ledger persistence.

### 13. `armature arachnid`

```bash
armature arachnid {inspect,verify} <path> [--json]
```

Inspects or verifies an `ARACHNID_PMBANK_v1` (`1,052 B` little-endian CRC32 binary) 8-leg creature locomotion bank (`armature_core.arachnid_mocap`, `ARACHNID_OK` / `ARACHNID_HALT`):

- `inspect <path>`: validates magic, `1,052`-byte size, and IEEE CRC32, then prints `L_span_m`, `stride_period_s`, `cadence_hz`, `stride_length_m`, `speed_mps`, `froude_number`, `per_leg_beta` (`L1..L4`, `R1..R4`), and `per_leg_phi`.
- `verify <path>`: runs strict CRC32 and schema/range validation under Gate `ARACHNID_MOCAP`.

### 14. `armature mocap-gate`

Use [prepare, compare and contact](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/mocap-takes.md) to record video inputs, isolate changes and check a grip against a second reference. All three checks run offline.

```bash
armature mocap-gate check <npz_path> [--json]
```

Runs **Gate `MOCAP_QUALITY`** (`armature_core.mocap_quality_gate`, `MOCAP_GATE_OK` / `MOCAP_GATE_HALT`) over a lifted `SOMA77` `.npz` capture to detect single-frame ankle speed/acceleration teleport spikes, hip-travel drops, and contralateral arm-phase inversions ahead of multi-cycle ensemble `.pmbank` distillation. Key flags: `--max-speed` (`3.8`), `--max-accel` (`78.0`), `--min-hip-travel` (`0.35`), `--min-contralateral-corr` (`-0.25`), `--allow-partial`, `--report-only`.

### 15. `armature wan22`

```bash
armature wan22 emit-graph [--mode {t2v,i2v,t2v_10s,i2v_10s}] [--out PATH] [--json]
```

Emits validated Watchdog-safe **Split-Expert `Wan 2.2 A14B FP8 + 4-Step LightX2V`** ComfyUI API workflow JSON bundles (`SaveLatent -> POST /free -> LoadLatent + VAEDecodeTiled`) under pure CPython without touching a GPU (`WAN22_OK` / `WAN22_HALT`). Enforces `16`-pixel spatial alignment and `4n + 1` temporal frame counts (`81` / `161` at `16 fps`), defaults `ModelSamplingSD3` `shift=8.0` for T2V and `shift=5.0` for I2V, and flags that `CFG=1.0` LightX2V ignores negative prompts. See the local per-route disclosure on [The license gate](../license-gate/#per-route-disclosure).

### 16. `armature multimorph-mocap`

```bash
armature multimorph-mocap (--inspect-pmbank | --pack-preset | --rig-glb | --track-video | --synthesize | --audit-glb) [--json]
```

Multi-morphology `.pmbank` packaging, video silhouette tracking, geodesic dual-contouring rig compilation, 60 Hz Hard-IK multi-clip synthesis, and deformed-mesh LBS auditing (`armature_core.multimorph_mocap`, `MULTIMORPH_MOCAP_OK` / `MULTIMORPH_MOCAP_HALT`, Gate `MULTIMORPH_MOCAP`):

- `--inspect-pmbank FILE [--json]`: auto-detects `QUADRUPED_PMBANK_v1` (`1,280 B`), `SERPENT_PMBANK_v1` (`1,184 B`), or `WINGED_BIPED_PMBANK_v1` (`1,408 B`), verifies IEEE CRC32, and emits header kinematics.
- `--pack-preset {quadruped_walk,quadruped_trot,quadruped_sprint,serpent_slither,serpent_sidewind,serpent_strike,winged_stalk,winged_wair,winged_hover} --out FILE [--json]`: packs one of the nine reference locomotion banks.
- `--rig-glb IN.glb --morphology {quadruped,serpentine,winged_beast} --out RIGGED.glb [--span-m FLOAT] [--json]`: compiles a 25-joint quadruped, 33-joint serpent, or 31-joint winged-biped rig with `r <= 9 mm` back-to-back dual-contouring wall pairing.
- `--track-video VIDEO.mp4 --morphology {quadruped,serpentine,winged_beast} [--json]`: extracts silhouette cadence and gait kinematics (`>= 0.80` tracking lock gate).
- `--synthesize --morphology {quadruped,serpentine,winged_beast} --glb RIGGED.glb --pmbank CLIP_NAME=PATH [...] --out MOCAP.glb [--min-duration-s 2.0] [--json]`: bakes 60 Hz `LINEAR` Hard-IK clips (`<= 162 deg` interior limb extension gate).
- `--audit-glb MOCAP.glb [--max-edge-stretch 8.0] [--json]`: audits deformed LBS vertices across all baked clips for edge stretch and floor clearance.

### 17. `armature clip-scan`

```bash
armature clip-scan <glb> [--max-tri-pairs 0] [--min-floor-mm -2.0] [--stride 2] [--include-tris] [--json]
```

Runs **Gate `CLIP_SCAN`** (`armature_core.glb_clip_scanner`, `CLIP_SCAN_OK` / `CLIP_SCAN_HALT`) across every animation clip in a rigged GLB, checking non-adjacent deformed LBS triangle-triangle intersections and non-foot floor clearance. Exits `2` on `clip_intersection_violation` or `clip_floor_violation`.

### 18. `armature pmbank`

```bash
armature pmbank {inspect,verify} <file> [--json]
```

Runs **Gate `PMBANK`** (`armature_core.pmbank_inspect`, `PMBANK_OK` / `PMBANK_HALT`) to auto-detect, inspect, and IEEE CRC32-verify any of the seven studio `.pmbank` formats (`humanoid v0x0086`, `modular v0x0087`, `ARACHNID_PMBANK_v1`, `QUADRUPED_PMBANK_v1`, `SERPENT_PMBANK_v1`, `WINGED_BIPED_PMBANK_v1`, or `FACE_PMBANK_v1`).

### 19. `armature procedural`

```bash
armature procedural {license-check,fit,verify,tune,compile} [options]
```

Runs **Gate `PROCEDURAL`** and the symbolic `SO(3)` procedural motion distillation / tuning / glTF `CUBICSPLINE` compilation pipeline (`armature_core.procedural`, `PROCEDURAL_OK` / `PROCEDURAL_HALT`):

- `license-check --backend BACKEND [--detector DETECTOR] [--offline-only] [--block-smplx] [--receipt JSON_OR_PATH] [--json]`: pre-download / pre-inference commercial license check for mocap backends (`recorded_licensed_clip`, `anny`, `gemx_soma_cached_boxes`; refuses banned `rtmlib_rtmw3d`, `yolox_humanart`, `smpl_family`, and `motionagformer_h36m`).
- `fit --track PATH --out SPEC.proc.json [--backend BACKEND] [--receipt JSON_OR_PATH] [--hermite-tol-deg 1.0] [--max-harmonics 5] [--residual-threshold-deg 2.0] [--json]`: cleans canonical tracks (Hampel MAD despiking + zero-phase `SO(3)` tangent filtering + soft-pelvis leg IK) and fits symbolic `ProceduralMotionSpec` representations.
- `verify --spec SPEC.proc.json [--json]`: verifies `ProceduralMotionSpec` schema, SHA-256 content digest, and embedded license receipt.
- `tune --spec SPEC.proc.json --out TUNED.proc.json [--cadence-hz HZ] [--stride-scale S] [--amplitude-scale A] [--fluidity-blend B] [--spring-damping ZETA] [--enforce-loop] [--json]`: applies symbolic parameter mutations and re-runs leg-IK floor/reach compliance to mint a new immutable spec.
- `compile --spec SPEC.proc.json --target-glb IN.glb --out-glb OUT.glb [--out-pmbank OUT.pmbank] [--zero-clip-gate] [--json]`: injects glTF 2.0 Appendix C `CUBICSPLINE` tracks into `IN.glb` (preserving `bin_sha256` mesh/rig provenance), optionally writes a `1,584 B` `v0x0086` `.pmbank`, and optionally runs `Gate CLIP_SCAN` (`--zero-clip-gate`).

### npm launcher flags (`@mcptoolshop/armature-studio`)

The Node launcher (`npm/bin/armature.mjs`) forwards arguments verbatim to `python -m armature_core.cli` and stops immediately before `--` for its own three diagnostic flags:

- `armature --launcher-help`: prints launcher usage, supported Python bounds (`>=3.11,<3.15`), `ARMATURE_PYTHON` pin examples, and exits `0` even when Python or `armature-studio` is absent.
- `armature --node-selftest`: zero-Python self-test verifying candidate resolution, `ARMATURE_PYTHON` pin/quoting handling, version bounds, and refusal text.
- `armature --launcher-json`: runs `locate()` and `inspectPinnedPath()`, emitting deterministic JSON (`launcher_version`, `node_version`, `platform`, `python_bounds`, `node_bounds`, `armature_python`, `resolved`, `selected`, `reason`, `attempts`). Exits `0` when `resolved` is `true` and `127` when `false`.

---

## End-to-end GLB-to-footage workflow

Every shot across film, cutscenes, and character performance moves through five gated stages from staged geometry to maintainer-judged dailies:

1. **Preflight the spec and GLB asset (CPython, $0):**
   ```bash
   armature spec check specs/E01-anchor.json --g1 --asset --json
   python tools/stage_render.py --spec=specs/E01-anchor.json --out=outputs/shot-01 --dry-run
   ```
   `spec check --g1 --asset` verifies generator legality and asset SHA-256 pinning; `stage_render.py --dry-run` validates G1, `openpose` drawing conventions, and planned `CHANNEL_DIRS` output paths without importing `bpy` or creating directories.

2. **Render control sequences and turnaround references (headless Blender):**
   ```bash
   blender -b -P tools/stage_render.py -- --spec=specs/E01-anchor.json --out=outputs/shot-01
   blender -b -P tools/render_turnaround.py -- --glb=subject.glb --out=outputs/turnaround --ortho
   ```
   `stage_render.py` writes per-frame `depth_perframe`, `depth_pershot`, `p3_diff`, `normal`, `mask`, `edge`, and `pose` channels plus `manifest.json` under Gates `G1`, `G2`, `G4`, `G5`, and `G6`. `render_turnaround.py` writes RGBA-true reference kits under Gates `ALPHA`, `TURN`, `WHOLE`, and `CROP`. When packing a video control stream, run `python tools/encode_control.py` under Gate `R`.

3. **Stage uploads, build the graph, and check gates ($0 dry-run first):**
   ```bash
   python tools/build_uploads_payload.py --route=i2v --start-frame=outputs/start.png --out=outputs/uploads.json --dry-run
   python tools/build_routes_payload.py uploads --route=i2v -- --start-frame=outputs/start.png --out=outputs/uploads.json --dry-run
   python tools/build_routes_payload.py list
   python tools/build_routes_payload.py dispatch E12 -- --out=outputs/E12-run --uploads=outputs/uploads.json
   python tools/build_routes_payload.py admit --route=E12 -- --saved=outputs/E12-run/saved.json --api=outputs/E12-run/api.json --seeds=specs/E12-seeds.json --out=outputs/E12-run/admission.json
   ```
   `build_uploads_payload.py --dry-run` (also callable via `build_routes_payload.py uploads`) emits SHA-256 content-addressed names under Gate `UPLOAD` without network access (live upload uses `curl.exe` multipart with `COMFY_CLOUD_API_KEY`). `build_routes_payload.py dispatch` invokes the route's builder (firing Gate `CANON`, `ROUTE`/`PAIR`, `S`, and `L`); `admit` forwards to `gate_saved_graph.py`. You can inspect graph attribution and licences ahead of dispatch with `armature routes attribution <graph.json>` and `armature verify <graph.json>`.

4. **Check ceiling, submit, and fetch lossless frames:**
   ```bash
   python tools/build_routes_payload.py ledger --route=E12
   python tools/build_routes_payload.py submit --route=E12 -- --api=outputs/E12-run/api.json --saved=outputs/E12-run/saved.json --admission=outputs/E12-run/admission.json --record=outputs/E12-run/record.json --dry-run
   python tools/build_routes_payload.py fetch --route=E12 -- --dump=outputs/E12-run/history.json --run=E12-seed-01 --record=outputs/E12-run/record.json
   ```
   `build_submit_payload.py` is the single in-repo credit submitter (`Gate SUBMIT` + `Gate CEILING_BUDGET` + digest-matched admission + in-process `verify` and Gate `S`/`L`). After generation, `fetch` (`fetch_run.py` or `fetch_t2v_run.py`) sorts the downloaded frames into `lossless/` (raw `VAEDecode` frames, free of H.264 codec noise) beside the review MP4.

5. **Measure diagnostics and compose the maintainer-judging sheet:**
   ```bash
   armature shot measure --frames outputs/E12-run/lossless --out outputs/E12-run/shot_diag.json --render-run outputs/shot-01
   # or directly in-repo: python tools/measure_shot.py --frames=outputs/E12-run/lossless --out=outputs/E12-run/shot_diag.json --render-run=outputs/shot-01
   python tools/make_startframe_sheet.py --start=outputs/start.png --frames=outputs/E12-run/lossless --meta=outputs/E12-run/record.json --shot=outputs/E12-run/shot_diag.json --out=outputs/E12-run/gate0_sheet.png
   python tools/make_sheet.py --dailies-manifest=outputs/E12-run/dailies.json
   ```
   `make_sheet.py --dailies-manifest=` supports `gate0`, `startframe`, and `e13` sheet modes in one offline pass; `sheet_compose.py` composites panels at 1:1 native resolution without resampling so the maintainer judges footage at full size by eye.

---

## Reading `shotdiag` & `measure_shot` output

Both `armature shot measure` and `tools/measure_shot.py` run `armature_core.shotdiag` over numerically named lossless `NNNNN.png` frames (never an encoded review video):

- **Report-only camera diagnostics (`followed: "NO THRESHOLD — CALIBRATION NOT YET RUN"`):** Tier A matches OpenCV SIFT features outside the dilated character mask and solves Essential matrix (known `K`) and Homography with Torr GRIC selection, anchored on frame 0 with zero fitted parameters. Until calibration runs across baseline populations, `camera.followed` reads `"NO THRESHOLD — CALIBRATION NOT YET RUN"` and `fitted_scale` / `ate` read `"NOT COMPUTABLE — pairwise unit directions carry no relative scale"`.
- **`--render-run` vs `--static`:** You must pass one of `--render-run <stage_render dir>` (which supplies `manifest.json` camera matrices, intrinsics, and `mask/` character masks) or `--static` (which declares a locked-off camera and reports pixel parallax). Passing neither refuses (`no_ground_truth_camera`).
- **`t_unobservable` on rotation-only pairs:** Pure rotation pairs or stationary baselines carry zero translation baseline, so pairwise unit directions cannot observe translation direction; `shotdiag` marks those pairs `t_unobservable` instead of inventing a direction error.
- **Masked identity (`Gate MEASURE_WEIGHT` & `embedder=`):** When `--reference` and `--decoy-reference` are supplied alongside character masks and `--dinov2-weights` (`facebook/dinov2-base`), `load_dinov2_vitb14_embedder` enforces `weights_not_present` (never auto-downloading), runs `Gate MEASURE_WEIGHT` (`--weight-ruling` accepts the 4-key structured ruling JSON if needed), and refuses with `dinov2_runtime_unavailable` if `torch`/`safetensors`/`transformers` are absent. Non-separable or sub-patch frames report `score: null`. Masked identity gates nothing.
- **`identity_without_camera_block` refusal:** In `tools/sheet_compose.py`, `_shot_diagnostic_lines` places camera diagnostics first and refuses with `clause: "identity_without_camera_block"` if a shot diagnostics record carries an `identity` block without a `camera` block. Camera stability is always read before identity numbers — and the maintainer's eye on the full-resolution sheet remains the sole judge.

---

## External GLB handoff & C1 motion arcs (v0.7.0–v0.8.0)

Two pure-CPython `SURFACE` modules consume `facet` rigs and socket assets with zero `bpy` dependency:

- **`armature_core.external_rig`:**
  - `inspect_rigged_glb(path)` detects `armature_sitelist` (including `30`-phalange hands, `jaw`, `socket_eye_{l,r}`, and morph-target counts) and `creature_multi_limb` (`arachnid`, `serpentine`, `multi_arm`, `tentacled`).
  - `inspect_socket_asset_glb(path)` reads `socket_*` attachment nodes and `charter_socket` flags on ships and rigid wearables.
  - `adapt_rigged_glb(in_glb, out_glb)` re-targets joint metadata while enforcing 4-byte `0x20` JSON chunk padding and byte-identical `BIN` payloads (`ExternalRigError` with clause `bin_sha256_mismatch` on any payload drift).
- **`armature_core.creature_arc`:**
  - `evaluate_creature_arc(chains, preset=..., frame_count=25, fps=16)` and `build_creature_shot_spec(...)` emit C1-continuous quaternion trajectories across **8 presets**: `idle_breathe`, `head_look_greet`, `creature_roar_tail_sweep`, `wing_flare_hover`, `serpentine_slither`, `arachnid_skitter`, `multi_arm_guard`, and `ship_gentle_roll`.

---

## Local mocap, Wan 2.2, zero-clip auditing & Review Desk

Alongside the 5-stage cloud ComfyUI workflow above, v0.10.0–v0.11.0 ship a fully local mocap, `.pmbank`, Split-Expert `Wan 2.2 A14B`, zero-clip auditing, and MP4 review stack under plain CPython (zero `bpy`, zero cloud spend):

```bash
# 1. Emit a Watchdog-safe local Split-Expert Wan 2.2 A14B workflow JSON (no GPU touched)
armature wan22 emit-graph --mode t2v --width 832 --height 480 --length 81 --out outputs/wan22-t2v.json --json

# 2. Gate a lifted SOMA77 .npz capture before distilling a humanoid .pmbank
armature mocap-gate check outputs/capture_soma77.npz --report-only --json

# 3. Inspect or verify binary .pmbank locomotion banks (arachnid vs quadruped/serpent/winged)
armature arachnid inspect spider_walk.pmbank --json
armature arachnid verify spider_walk.pmbank --json
armature multimorph-mocap --pack-preset quadruped_trot --out outputs/quad_trot.pmbank --json
armature multimorph-mocap --inspect-pmbank outputs/quad_trot.pmbank --json

# 4. Rig, synthesize 60 Hz LINEAR multi-clip GLB, and audit deformed LBS edge stretch / floor clearance
armature multimorph-mocap --rig-glb beast.glb --morphology quadruped --out outputs/beast_rigged.glb --json
armature multimorph-mocap --synthesize --morphology quadruped --glb outputs/beast_rigged.glb \
  --pmbank trot=outputs/quad_trot.pmbank --out outputs/beast_mocap.glb --json
armature multimorph-mocap --audit-glb outputs/beast_mocap.glb --max-edge-stretch 8.0 --json

# 5. Validate, export Markdown ledger, or serve the localhost-only MP4 Review Desk
armature review --desk outputs/review_desk --check --json
armature review --desk outputs/review_desk --export-md --out outputs/review_summary.md --json
armature review --desk outputs/review_desk --host 127.0.0.1 --port 8792
```

Inside the browser Review Desk UI, synchronized side-by-side A/B comparison (`#abSelect`) pairs versions frame-for-frame, and keyboard shortcuts cover `Space` (play/pause), `,` / `.` (frame step), `B` (bookmark current frame timestamp), `1`–`4` (`PASS` / `POLISH` / `FAIL` / `REASSIGN`), `[` / `]` (prev/next clip), and `N` (next unjudged).

### Zero-clip GLB auditing & garment simulation (Python API)

`glb_clip_scanner` (`armature clip-scan`), `self_collision_ik`, and `garment_sim` are pure-CPython modules in `armature_core`:

```python
from armature_core import garment_sim, glb_clip_scanner, self_collision_ik

ctx = glb_clip_scanner.prepare_glb_scanner_context("outputs/hero_mocap.glb")
report = glb_clip_scanner.scan_clip_intersections(ctx, clip_name="patrol_walk")
# report.has_clipping, report.worst_frame_tri_pairs, report.floor_min_nonfoot_clearance_mm
```

- **`glb_clip_scanner`:** `classify_joint_to_part`, `are_parts_anatomically_adjacent`, `exact_triangle_pairs_intersect`, `prepare_glb_scanner_context`, and `scan_clip_intersections` evaluate deformed LBS triangle-triangle and floor intersections across every non-adjacent partition using `scipy.spatial.cKDTree` + vectorized Möller-Trumbore intersection.
- **`self_collision_ik`:** `compile_parallel_arm_twist_bones`, `purify_bracer_and_pauldron_weights_v11`, `build_anatomical_wrist_bases_v11`, `solve_coupled_bimanual_sword_v11`, `build_outer_shell_clearance_cache`, `solve_c2_upper_envelope_box_qp`, and `audit_v11_serialized_glb_roundtrip` keep arm twist, rigid armor/bracers, and coupled two-handed weapon IK free of self-penetration.
- **`garment_sim`:** `compile_radial_coat_grid` (default 8 chains × 3 rings = 24 bones), `purify_coat_and_buckle_weights`, `simulate_verlet_coat_grid` (120 Hz cross-linked Verlet solver), `apply_targeted_coat_flap_inward_yield`, `enforce_zero_clip_coat_over_legs`, and `attach_vrmc_springbone_extension` (`VRMC_springBone-1.0` in `extensionsUsed`, never `extensionsRequired`).

### Canonical `.pmbank` format comparison

All `.pmbank` binary formats recognized by `armature pmbank inspect|verify` (`pmbank_inspect`) are little-endian and IEEE CRC32-verified (covering humanoid `v0x0086`/`v0x0087`, arachnid, quadruped, serpent, winged-biped, and sibling `facet`'s `1,200 B` `FACE_PMBANK_v1` `FACEB01\x00`):

| Format | Magic | Size | CLI / API entry point | Notes & presets |
|---|---|---|---|---|
| Humanoid `v0x0086` | `PMBK` | `1,414 B` core / `1,584 B` extended | `so3_flow_and_inertializer` (`pack_sprint86_pmbank` / `unpack_sprint86_pmbank`) | 40-ch `K=8` extended FP16 (`99 × 16 B` SIMD-aligned) |
| `ARACHNID_PMBANK_v1` | `PMBA8V1\x00` | `1,052 B` | `armature arachnid inspect\|verify` | 8-leg duty factors (`beta_i`), phases (`phi_i`), `28 × 17` FP16 harmonics |
| `QUADRUPED_PMBANK_v1` | `QUADB01\x00` | `1,280 B` | `armature multimorph-mocap --inspect-pmbank\|--pack-preset` | `quadruped_walk`, `quadruped_trot`, `quadruped_sprint` (25-joint rig) |
| `SERPENT_PMBANK_v1` | `SERPB01\x00` | `1,184 B` | `armature multimorph-mocap --inspect-pmbank\|--pack-preset` | `serpent_slither`, `serpent_sidewind`, `serpent_strike` (33-joint rig) |
| `WINGED_BIPED_PMBANK_v1` | `WINGB01\x00` | `1,408 B` | `armature multimorph-mocap --inspect-pmbank\|--pack-preset` | `winged_stalk`, `winged_wair`, `winged_hover` (31-joint rig) |

### Key halt prefixes & refusal clauses (commands 12–19)

| Halt sentinel | Representative `evidence.clause` values |
|---|---|
| `REVIEW_HALT` | `review_desk_dir_missing`, `review_invalid_catalog`, `review_invalid_verdict`, `review_path_traversal`, `review_non_loopback_host`, `review_invalid_port`, `review_bind_failed` |
| `ARACHNID_HALT` | `arachnid_pmbank_magic`, `arachnid_pmbank_truncated`, `arachnid_pmbank_crc`, `arachnid_pmbank_non_finite`, `arachnid_ik_gate_failed` |
| `MOCAP_GATE_HALT` | `mocap_input_unreadable`, `mocap_quality_failed` |
| `WAN22_HALT` | `wan22_invalid_mode`, `wan22_invalid_frame_spec`, `wan22_missing_start_image`, `wan22_invalid_url_scheme`, `wan22_comfy_error`, `wan22_output_path_traversal`, `wan22_ffmpeg_missing` |
| `MULTIMORPH_MOCAP_HALT` | `multimorph_input_missing`, `multimorph_invalid_rig_glb`, `multimorph_deformed_edge_stretch`, `multimorph_floor_penetration` |
| `CLIP_SCAN_HALT` | `clip_intersection_violation`, `clip_floor_violation`, `scanner_no_animations`, `scanner_invalid_threshold`, `scanner_glb_missing`, `scanner_invalid_glb` |
| `PMBANK_HALT` | `pmbank_crc_mismatch`, `pmbank_byte_len`, `pmbank_header_invalid`, `pmbank_non_finite`, `pmbank_truncated`, `pmbank_unknown_magic`, `pmbank_file_missing`, `pmbank_file_unreadable` |
| `PROCEDURAL_HALT` | `mocap_noncommercial_training_data`, `mocap_noncommercial_detector`, `mocap_banned_body_or_weights`, `mocap_anny_online_download_blocked`, `mocap_missing_license_receipt`, `mocap_unverified_checkpoint_terms`, `procedural_spec_hash_mismatch`, `procedural_invalid_tune_param` |
