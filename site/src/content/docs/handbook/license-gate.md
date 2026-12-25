---
title: The license gate
description: No non-commercially licensed model, weight, adapter, preprocessor or dependency — including in experiments — and the three traps that stance caught in the founding arc.
sidebar:
  order: 5
---

**No non-commercially licensed model, weight, LoRA, preprocessor or code dependency enters this
pipeline anywhere — including in experiments.** CC-BY-NC, research-only and academic-only are
banned outright.

The reason is not principle, it is waste. **An experiment concluded on a banned model is a
conclusion that has to be thrown away**, so it never starts. A licence check is minutes; a
discarded arc is a session.

This page summarizes the stance and the findings. The canonical, dated map is
[docs/license-map.md](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/license-map.md)
in the repo — every row there carries the URL of the actual licence document, the operative
clause, and the date it was fetched.

## How a dependency enters

1. Fetch the **actual licence document** — model card, `LICENSE` file, or official terms page.
   Not a blog summary, not a README badge.
2. Record name, version, licence name, URL, a short quote of the operative clause, and the fetch
   date.
3. Rule `COMMERCIAL: YES / NO / CONDITIONAL(<condition>)`.
4. `NO` → the dependency does not enter, and the spec names what replaces it.
5. `CONDITIONAL` → **a maintainer decision**, surfaced with its condition stated. Never a quiet yes.
6. `UNVERIFIED` → **treated as NO** until retrieved.

The check is recorded in the spec that introduces the dependency, and the row lands in the map.
**Entries older than 90 days are advisory until re-fetched** — licences in this space change.
The same window is mechanical in code: `assembly.MEASURED_FREE_CLASSES` refuses a receipt
dated in the future (`measurement_dated_in_the_future`) and surfaces `measurement_is_advisory`
past 90 days. Two separate structured **`CONDITIONAL` paths** enforce explicit decisions rather
than quiet assumptions:

- **Measurement weights (`Gate MEASURE_WEIGHT`, `armature_core.measure_weights`):** hashes local
  weights on disk with stdlib `hashlib.sha256` before any ML loader opens them, keyed by
  `(repo_id, revision, filename, sha256)` (`sha256: None` stays fail-closed until hashed under a
  weight-download grant). Unlocking a `CONDITIONAL` measurement row requires a four-key
  **structured `ruling`** (`by`, ISO `YYYY-MM-DD` `date`, `scope`, and `licence_clause`), passed in
  Python or via `armature weights check --ruling JSON` / `armature shot measure --weight-ruling JSON`.
- **ComfyUI graph components (`Gate ROUTE`, `armature_core.route_gates`):** checks nodes and
  loaded weights against `RULED_COMPONENTS` and the six `GATED_WEIGHT_FAMILIES`. Unlocking a
  `CONDITIONAL` row (such as `technically_color`) requires **`attribution` entries** with four
  required keys (`component`, `creditor`, `source`, `text`, plus optional `kind`), built via
  `route_gates.attribution_entry_for(<key>)` or `armature routes attribution <graph>` and passed
  via `armature verify --attribution JSON` or `--attribution-file PATH`. Unattributed spends
  refuse (`uncredited_conditional_component`), and entries naming no loaded component refuse as
  `orphan_attribution`.

Partner (hosted API) node classes are ruled by no licence-map row; that table is the population a
local gate can see.

And the rule that catches the most people: **the same family can split across variants.** Check
the exact variant and version you are about to run, not the family name.

## Three traps this caught early

All three are the kind of thing the gate exists for, and all three are worth knowing whether or not
you ever touch armature.

**1. OpenPose is non-commercial.** The most widely used pose extractor in the entire ControlNet
ecosystem is under a CMU academic licence permitting use *for your own noncommercial internal
research purposes*. It is banned here — and the obvious replacements are a trap of their own,
caught on a second pass (2026-08-10): DWPose's *code* is Apache 2.0, but its **weights are a
separate grant that has never been fetched**, so no detector cleanly replaces it. The honest
replacement is no detector at all: armature renders pose from geometry it owns.

**2. The Small/Large split is real.** Depth Anything V2 **Small is Apache 2.0**; Depth Anything
V2 **Large is CC-BY-NC-4.0**. Same family, same page structure, different licence. Depth Anything
V3's *code* is Apache while its **weights** are CC-BY-NC across the board — and the weights are
what a pipeline actually runs.

**3. The badge is not the grant.** A community-LoRA page can render the *base model's* Apache
badge beside an adapter whose actual grant matrix withholds the rights you need. Caught
2026-08-13, twice in one afternoon: CivitAI's structured permissions API reversed two
page-derived verdicts — one wrong YES killed, one wrong NO revived — and a third model died
on a clause banning use "on any image/video generation service," which is what running it
through a hosted tier *is*. Fetch the grant, not the badge.

## The architectural consequence, which is the interesting part

armature renders depth from Blender's own Z-buffer, and can draw a skeleton from bone transforms
that are already known. Where it does that, **no depth or pose *estimator* is in the pipeline at
all.**

The entire banned preprocessor tier is sidestepped **by construction, not by substitution.** That
is a genuine advantage of CG-sourced control over video-extracted control, it was found by doing
the licence work rather than by design taste, and the first exporter is built to keep it.

One open question this raises, flagged for a later ruling: matching a pose ControlNet's expected
*drawing convention* is a format question, but the **conditioning model's own weights** carry
their own licence. Any pose or depth ControlNet checkpoint gets its own row before it runs.

## What the map says today

Founding rows fetched 2026-08-10–2026-08-13 (now past the 90-day window and therefore flagged
advisory until re-fetched on next adoption), alongside later dated pins such as `LTX-Video 2B
v0.9.5` (2026-11-25) and `Gate MEASURE_WEIGHT` stems (2026-11-11).

**Generation models.** **Wan 2.x is the default route** — the only family that is
unconditionally Apache 2.0 across base, VACE and Fun-Control, and it explicitly disclaims rights
in generated outputs. Mochi 1 preview is Apache 2.0. **`LTX-Video 2B v0.9.5`**
(`ltx-video-2b-v0.9.5.safetensors`, pinned 2026-11-25) is open weights (OpenRAIL-M style) with no
revenue cap found; other `0.9.x` and `13B` variants carry no pinned source here and refuse under the
`ltx` gated family.

**Conditional, hold, and gated families.** LTX-2 requires a paid licence above $10M annual revenue.
**`Lightricks/LTX-2.5`**, **`Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render`**, and
**`ComfyUI-LTXVideo`** carry the LTX-2.x / LTX-2 Community Licenses (`<$10M` combined entity +
affiliate annual revenue threshold, live AUP, machine-generated disclosure, non-LTX training ban,
provenance preservation, plus double-fee liquidated damages on LTX-2 nodes) and are ruled
**`CONDITIONAL, not accepted: on hold`** — mirrored as `BANNED` in `route_gates` so no graph can
load them while on hold. HunyuanVideo's community licence **excludes the European Union, the United
Kingdom and South Korea by territory**, which makes it unusable internationally. CogVideoX-5b
requires registration and caps traffic at one million visits per month.

**Preprocessors & the six `GATED_WEIGHT_FAMILIES`.** Any graph component whose name falls inside the
six covered weight families (`da3`, `depth_anything_v2`, `video_depth_anything`, `insightface`,
`smpl`, `ltx`) and matches neither a ruled row in `RULED_COMPONENTS` nor a map-cleared basename/repo
variant is refused fail-closed in `route_gates.verify` (`unclassified_in_gated_family`), whereas
unknown names outside those six families keep `NOT IN THIS TABLE` reporting (`ev["unclassified"]`).
Bare `type`-enum tokens on `CLIPLoader`/`DualCLIPLoader` (such as `"ltxv"`) and neutral family
parent folders (`loras/ltxv/...`) over non-family basenames do not trigger the family refusal:

- **DWPose & pose detectors:** DWPose's *code* is Apache 2.0, while **DWPose / ViTPose weights are
  `UNVERIFIED — treated as NO`** (blocking `WanAnimatePreprocess` and pose-detector routes).
  RTMPose/MMPose, SAM, and SAM 2 are Apache 2.0; BiRefNet is MIT; OpenPose (CMU) is banned.
  `rembg` is conditional — MIT covers the code, and its bundled weights carry separate licences that
  have not been fetched.
- **Depth Anything V2 (`depth_anything_v2`):** `Depth-Anything-V2-Small` (plus `vits` metric
  checkpoints) is Apache 2.0; `Base`, `Large`, and `Giant` — including `-hf` ports
  `Depth-Anything-V2-Base-hf` and `Large-hf` — are `CC-BY-NC-4.0` (**BANNED**);
  `Metric-Indoor-Large-hf` and `Metric-Outdoor-Large-hf` are `UNVERIFIED` (treated as **NO**) due
  to missing or contradictory port metadata on a `Large-hf` fine-tune.
- **DA3 (`da3`):** `DA3-SMALL`, `DA3-BASE`, `DA3MONO-LARGE`, `DA3METRIC-LARGE`, and explicit
  same-segment `DA3-LARGE-1.1` are Apache 2.0; **`DA3-LARGE` 1.0**, **`DA3-GIANT` 1.0/1.1**, and
  **`DA3NESTED-GIANT-LARGE` 1.0/1.1** are `CC-BY-NC-4.0` (**BANNED**). Bare local
  `da3_large.safetensors` is **`UNVERIFIED` (treated as NO)** because `ComfyUI-DepthAnythingV3`
  mapped that filename to 1.0 before 2025-12-27 and 1.1 after without replacing local files.
- **Video-Depth-Anything (`video_depth_anything`):** `Video-Depth-Anything-Small` and
  `Metric-Video-Depth-Anything-Small` are Apache 2.0; `Video-Depth-Anything-Large` and
  `Metric-Video-Depth-Anything-Large` are `CC-BY-NC-4.0` (**BANNED**).
- **InsightFace (`insightface`):** pretrained weights (`buffalo_*`, `antelopev2`,
  `inswapper_128.onnx`, `inswapper_128_fp16.onnx`, `glintr100.onnx`, `scrfd_*`, `w600k_*`,
  `det_*`, `1k3d68`, `2d106det`, `genderage`) are non-commercial research only (**BANNED**).
- **SMPL / SMPL-X (`smpl`):** `SMPL` (`v1.0.0`, `v1.1.0`, `basicmodel_*`) and `SMPL-X` (`smplx`)
  body models are non-commercial scientific research (**BANNED**; commercial licensing only via
  Meshcapade).

**Measurement tier (`Gate MEASURE_WEIGHT`) & `armature-studio[media]`.** Local measurement
checkpoints share generic filenames (`model.safetensors`) and never enter ComfyUI graphs, so
`measure_weights` enforces hash-pinned rows independently of `route_gates`:

- **Cleared (Apache 2.0):** `facebook/dinov2-base` (primary masked-identity embedder in `shotdiag`,
  plus `dinov2-small`, `dinov2-large`, `dinov2-giant`, and `dinov2-with-registers-base`), OpenCV 5.x
  SIFT (Tier A CPU camera solver, zero learned weights), and `facebook/map-anything-apache` /
  `map-anything-apache-v1` (Tier B reserved for a later grant, not built).
- **Excluded / refused:** **`MapAnything` default** (`facebook/map-anything`, `CC-BY-NC-4.0`,
  **BANNED**), **`VGGT-1B`** (`CC-BY-NC-4.0`, **BANNED**), **`VGGT-1B-Commercial`** (`UNVERIFIED`,
  HTTP 401 behind manual gate), **`VGGT-Omega`** (`fair-noncommercial-research-license`,
  **BANNED**), **`MonST3R` / `DUSt3R` / `MASt3R` / `CUT3R`** (`CC-BY-NC-SA-4.0`, **BANNED**),
  **`InsightFace / ArcFace`** (non-commercial research only, **BANNED**), **`Pi3` / `Pi3X`**
  (`CC-BY-NC-4.0` weights despite BSD code, **BANNED**), **`DINOv3`** (custom gated licence,
  `CONDITIONAL` — refused without an explicit 4-key structured ruling), and **`DreamSim`** release
  checkpoints (`UNVERIFIED` asset / NIGHTS data — refused).
- **`embedder=` bypass responsibility:** `shotdiag.measure_masked_identity` accepts an injected
  `embedder=` callable for tests or custom backends, which bypasses `load_dinov2_vitb14_embedder`
  and `MeasureWeightGate` for weights that callable loads itself. Any caller supplying a
  weight-backed `embedder=` must gate those weights through `measure_weights.gate_measurement_weight`
  first.
- **Optional `media` extra (`armature-studio[media]`):** `pyproject.toml` declares
  `imageio-ffmpeg==0.6.0` (BSD-2-Clause Python wrapper) for local subprocess control encoding in
  `tools/encode_control.py` and `tools/extract_clip_frames.py`. Bundled FFmpeg binaries are
  GPL-3.0-or-later on Windows x86_64 (`v7.1`) and Linux x86_64/aarch64 (`v7.0.2`), and
  GPL-2.0-or-later on macOS arm64 (`v7.1`); local execution carries no redistribution obligation and
  `armature-studio` bundles neither package nor binary. On **Intel macOS (`darwin` / `x86_64`)**,
  the `imageio-ffmpeg==0.6.0` wheel builds FFmpeg with `--enable-nonfree` (non-redistributable),
  so `encode_control._resolve_ffmpeg()` skips `imageio-ffmpeg` (`ARMATURE_FFMPEG > PATH > none`,
  recording `imageio_ffmpeg_skipped` in the receipt); Intel macOS operators supply `ARMATURE_FFMPEG`
  or a clean `ffmpeg` on `PATH`.

**Services.** Comfy Cloud's terms state that the customer retains all right, title and interest
in outputs, and that inputs and outputs will not be used to train generative AI.

**The wan2.x partner tier** (wan2.6/2.7 hosted, reference-to-video) was retrieved 2026-08-12 —
the consumer terms via export where every fetcher got a JavaScript shell — and ruled
**CONDITIONAL, accepted by the maintainer**: outputs are assigned to the user; published footage
carries a clear-and-conspicuous AI-generated disclosure duty; the consumer surface licenses
everything uploaded broadly (training use included) while both vendor papers on the API chain —
Comfy's contractual no-training clause and Alibaba's published API-tier posture — commit the
other way, and *which paper governs API-mediated calls* is recorded as not established. The
residual no fetch can close is the reseller agreement between the two vendors, a residual every
partner tier carries permanently.

**The Animate-2 loadout** resolved on 2026-08-13, off a consult round that delivered the
served template's loader filenames as exact strings: the upstream, Wan2.2-Animate-2-14B, is
Apache 2.0; the entire served loadout lives in one repack repo declaring the same; and the
CLIP-vision upstream is MIT (with its intended-use caveat quoted in the map rather than
discovered later). Every verdict YES — **the driven route's unpark is licence-clear**, and
what still gates it is experimental, not legal.

## Per-route disclosure

The condition attached to that ruling became standing law (maintainer's decision, 2026-08-12): **any route
through a third-party tier documents what a user of that route is exposed to** — the providers'
data-use and training posture, AI-content disclosure duties, and watermark policy, each grounded
in the licence map's fetched documents. Fully-local routes state that nothing leaves the rig.
**A route without its disclosure note is not complete.** The first application rides the E13
spec in the repo.

**Local Split-Expert `Wan 2.2 A14B` (`armature wan22 emit-graph`).** This dry-run emitter targets
a loopback ComfyUI instance (`http://127.0.0.1:8188`) only — **nothing leaves the rig** (no
partner API, no upload, no cloud telemetry, no external watermark service). The base
`Wan 2.2 T2V-A14B` and `I2V-A14B` weights are **Apache 2.0** (commercially clean; the model cards
disclaim rights over generated outputs). The paired **`lightx2v` 4-step speed-LoRAs**
(`Wan2.2-Lightning`) are also **Apache 2.0** (retrieved 2026-08-10 in `docs/license-map.md`), so
they are *commercially clean* — they are flagged `EXCLUDED` in `route_gates` strictly on
**methodology grounds**, because a 4-step / `CFG=1.0` distilled trajectory confounds a
control-strength curve. Passing `--allow lightx2v` to `armature verify` is therefore a live
methodology waiver, never a licence bypass, and cannot waive any `BANNED` or `UNVERIFIED` row.

## What is unverified is recorded rather than assumed

Each blocks the thing that depends on it:

| Item | Why unverified |
|---|---|
| Kling terms | HTTP 446, Cloudflare block, on two URLs |
| MiniMax terms | JavaScript-rendered page, no text returned |
| ByteDance / Seedance output ownership | the master terms contain no AI-output clause; the service-specific agreement was not located |
| `rembg` bundled weights (u2net / isnet) | individual model licences not fetched |

Two founding-era rows have since been **resolved by retrieval**: Blender (the installed build
carries its own licence documents — a better source than the 403ing website, because it is the
licence of the exact binary that renders here) and the wan2.x partner tier (above). The rest are
hard blocks: **Kling, MiniMax and Seedance may not be used here until their terms are fetched.**

**Note the shape of those gaps.** Every unverified row is a partner API or a bundled weight;
every verified-clean row is open weights. Partner-API terms are the harder half of this map to
establish, which is itself an argument for the open-weights route being the default.

## No test exemption

"Just for a test" is a named drift tripwire in the [roadmap](../roadmap/). The
gate has no test exemption, because the output of a test is a conclusion, and a conclusion drawn
on a banned model is one that has to be discarded.
