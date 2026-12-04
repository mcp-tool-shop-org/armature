#!/usr/bin/env python
"""build_t2v_payload — E09 B2's graph, built in-repo from pieces the licence map covers.

    <venv-python> tools/build_t2v_payload.py --seeds=specs/E09-A3-seeds.json --out=outputs/E09/route2 \
        --subject=PERFORMER --no-canon

Commissioned by ruling R8 after Gate ROUTE refused the served `video_wan2_2_14B_t2v`
template. **A served template is a reference, never a route** (docs/engineering-rules.md#served-templates-and-gate-route, measured twice on
2026-08-11), so every number below comes from a fetched document, and each one is written
into the payload with the source it came from.

--------------------------------------------------------------------------------
TWO PROFILES, and why there are two (amendment A3, 2026-08-12)

The 2026-08-11 probe ran the `derived` profile and returned a near-still donor (mean
consecutive-frame pixel difference 0.703/255) with the ankles outside the image on 100% of
frames. A3 ruled that run failed, cause unlocated, and named two suspects: the DERIVED
step-26/40 expert split, and the euler/simple pair that profile could not source. A3
authorises one generation on values taken **exactly from Wan's own reference
documentation** instead.

    `derived`   — the probe's. Wan's native config + a split solved from the boundary.
                  SUPERSEDED, kept runnable, because a falsified approach that leaves the
                  tree becomes doctrine again.
    `reference` — A3's, and the default. Every sampling value documented, none solved.

**Where "Wan's own reference documentation" leads, in order. Each link fetched 2026-08-12
and banked under `outputs/E09/route2/` with its sha256:**

1. `https://github.com/Wan-Video/Wan2.2` README (Apache-2.0), line 41, verbatim:
   "Jul 28, 2025: Wan2.2 has been integrated into ComfyUI ([CN](...) | [EN](...)). Enjoy!"
   Wan's own repo carries NO ComfyUI numbers and designates that page for them. So the
   documented ComfyUI trajectory is the one that page serves — by the model authors' own
   pointer, not by this session's choice of a convenient source.
2. `https://docs.comfy.org/tutorials/video/wan/wan2_2` — states no numbers in prose; it
   serves the workflow JSON and tells the reader to load it.
3. That JSON, in `Comfy-Org/workflow_templates` (MIT), at two PINNED commits:
     * `5d6089c4250f` (2025-08-02) — the last revision in which the file contains ONLY the
       non-distilled workflow: 16 nodes, no LoRA node of any kind anywhere in it.
     * `dcc00d29d79d` (2025-09-29), whose commit message names it — "Fix Wan2.2 t2v
       template (non-lightning workflow) (#205)".
   The two agree on every SAMPLING value used here, and the agreement is recorded rather
   than one being picked. They do NOT agree on the negative prompt — measured, not
   assumed, by a check that failed on this session's first claim: `dcc00d29d79d` appends
   two tokens to Wan's own string (`NEGATIVE_DRIFT` below). This graph uses Wan's.
   WARNING: the file at `main` agrees with neither — it now carries only the lightx2v
   4-step variant, which Gate ROUTE excludes, so a later re-fetch of `main` is not a
   re-fetch of this.

The wiring of those revisions was traced through their `links` array in code, not read off
node order, and it is structurally identical to the graph built here: high-noise UNET ->
ModelSamplingSD3 -> KSamplerAdvanced(add_noise=enable, start 0, leftover=enable) ->
KSamplerAdvanced(add_noise=disable, leftover=disable) -> VAEDecode.

**What is NOT taken from the reference, and why.** The frame stays 832x480x65 (the
reference workflow's own latent is 640x640x81). A3 authorises two changes — the sampling
values and the prompt — and this run is simultaneously the graph-fault diagnostic and the
donor re-roll. A third moving variable would leave the diagnostic unable to locate
anything. The frame is therefore held at the probe's, and the aspect ratio is reported as
a named, unexercised lever rather than quietly pulled.

--------------------------------------------------------------------------------
The `derived` profile's trajectory, and where each number is from

Fetched verbatim 2026-08-11 from the Wan-Video/Wan2.2 repository (Apache-2.0, already the
licence map's cited source for the driving convention):

    wan/configs/wan_t2v_A14B.py     sample_steps = 40
                                    sample_shift = 12.0
                                    boundary = 0.875
                                    sample_guide_scale = (3.0, 4.0)  # low noise, high noise
    wan/configs/shared_config.py    num_train_timesteps = 1000
                                    sample_fps = 16
                                    sample_neg_prompt = <the reference negative, verbatim>

**The two-expert split is DERIVED, not dialled.** Wan 2.2 T2V is a mixture of two experts
and the reference switches between them on the *timestep*, not on a step index: the
high-noise expert runs while t >= boundary * num_train_timesteps. ComfyUI's
`KSamplerAdvanced` splits on a step index instead, so the index has to be computed from the
shifted sigma schedule rather than guessed — and guessing it is how a two-expert model gets
run as one and a half. With the flow shift

    sigma' = shift * sigma / (1 + (shift - 1) * sigma)

and `simple` stepping sigma linearly 1 -> 0 across `steps`, the crossing index is solved in
`boundary_step()` below and recorded in the payload with its arithmetic. The served
template's own split (2 of 4) is NOT the reference's and is not used.

`euler` / `simple` are the one choice here that comes from neither source: the reference's
`unipc` solver has no ComfyUI equivalent for this graph, and euler+simple is ComfyUI's
standard flow-matching pair. Recorded as a port necessity, with its reason, rather than
presented as a Wan default.

--------------------------------------------------------------------------------
Admission, in the order ruling R8 fixed

Gate ROUTE on our own graph -> Gate S against the committed seed list -> Gate L on the
actual graph. All three raise in-tool. Nothing here submits anything or spends anything;
the graph and its record are written to disk for a separate, deliberate submission step.
"""

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core import route_gates as RG  # noqa: E402
from armature_core.canon import add_spend_flags  # noqa: E402
from armature_core.errors import ArmatureError  # noqa: E402
# WAVE 25, F-af838b99: `GateFailure` / `ArmatureError` used to be named in this
# file's own `__main__` block, which chose the exit code by `isinstance`. That
# choice belongs to `armature_core.parts.halt_outcome` now, so the names that are
# no longer referenced here are dropped rather than left dangling.
from build_assembly_payload import (  # noqa: E402
    SeedRegistrationError, canonical_payload_digest, comfy_cloud_oss_disclosure,
    disclosure_lines, fetch_recipe, gate_output_not_overwritten,
    read_seed_registration, single_path_segment)
from canon_gate import canon_line, canon_spend  # noqa: E402

class PayloadError(ArmatureError):
    """This tool cannot build an honest payload from what it was given.

    The class its three sibling builders already declare (`build_animate_payload:138`,
    `build_i2v_payload:183`, `build_camera_i2v_payload:321`), added here in wave 22 for
    F-7e45e62b: `--tag` is pasted into two written filenames and its own help says so, and
    the refusal has to name an andon rather than the bare base (wave-18 rule 3). One
    wording, every builder.

    **WAVE 25, F-af838b99 — the class-level `gate`, the same one its four siblings gained
    in this commit.** `run_tool_main` writes `getattr(exc, "gate", None)` into the halt
    record, and this class carried none, so a payload refusal read `gate: null` beside a
    sentinel that names the tool. `gate` is a plain class attribute and NOT a
    `GateFailure`: `__str__`'s `[gate]` prefix lives on `GateFailure`, so no message text
    changes and `halt_outcome` still reads this as "REFUSED — the tool declined to
    proceed".
    """

    gate = "PAYLOAD"


TOOL_VERSION = "E09.2"

WAN22_SOURCE = "https://github.com/Wan-Video/Wan2.2 (Apache-2.0), fetched 2026-08-11"

#: Every number, with the source it came from. This dict IS the payload's provenance — a
#: value that cannot name its source does not belong in the graph.
REFERENCE = {
    "sample_steps": {"value": 40, "source": f"{WAN22_SOURCE} wan/configs/wan_t2v_A14B.py"},
    "sample_shift": {"value": 12.0, "source": f"{WAN22_SOURCE} wan/configs/wan_t2v_A14B.py"},
    "boundary": {"value": 0.875, "source": f"{WAN22_SOURCE} wan/configs/wan_t2v_A14B.py"},
    "guide_scale_low_noise": {
        "value": 3.0,
        "source": f"{WAN22_SOURCE} sample_guide_scale = (3.0, 4.0)  # low noise, high noise"},
    "guide_scale_high_noise": {
        "value": 4.0,
        "source": f"{WAN22_SOURCE} sample_guide_scale = (3.0, 4.0)  # low noise, high noise"},
    "num_train_timesteps": {"value": 1000,
                            "source": f"{WAN22_SOURCE} wan/configs/shared_config.py"},
    "fps": {"value": 16, "source": f"{WAN22_SOURCE} shared_config.sample_fps"},
    "sampler_name": {
        "value": "euler",
        "source": ("NOT from the Wan reference and NOT from the served template: the "
                   "reference's unipc solver has no ComfyUI equivalent for this graph, and "
                   "euler is ComfyUI's standard flow-matching sampler. A port necessity, "
                   "recorded as one")},
    "scheduler": {
        "value": "simple",
        "source": ("same port necessity as the sampler; `simple` is the flow scheduler the "
                   "shift formula below assumes, so the derived split and the scheduler "
                   "have to agree")},
}

#: A3's profile. Every value below is READ OFF a fetched document, not solved for. The two
#: pinned template revisions agree on all of them; `agrees_at` records both, because a
#: number confirmed in two independent revisions is a different object from one read once.
COMFY_TEMPLATE_SOURCE = (
    "Comfy-Org/workflow_templates (MIT), templates/video_wan2_2_14B_t2v.json — the "
    "workflow served by https://docs.comfy.org/tutorials/video/wan/wan2_2, which the "
    "Wan-Video/Wan2.2 README itself designates as the ComfyUI reference. Fetched "
    "2026-08-12 at the two pinned commits below; NOT from `main`, which now carries only "
    "the lightx2v 4-step variant Gate ROUTE excludes")

COMFY_PINS = ["5d6089c4250f", "dcc00d29d79d"]

COMFY_REFERENCE = {
    "sample_steps": {
        "value": 20,
        "source": f"{COMFY_TEMPLATE_SOURCE}; KSamplerAdvanced.steps on BOTH samplers",
        "agrees_at": COMFY_PINS},
    "split_step": {
        "value": 10,
        "source": (f"{COMFY_TEMPLATE_SOURCE}; the high-noise KSamplerAdvanced runs "
                   f"start_at_step=0 end_at_step=10 and the low-noise one runs "
                   f"start_at_step=10 end_at_step=10000. READ OFF the workflow, not "
                   f"solved from the boundary — which is the whole point of this profile"),
        "agrees_at": COMFY_PINS},
    "sample_shift": {
        "value": 8.0,
        "source": (f"{COMFY_TEMPLATE_SOURCE}; ModelSamplingSD3.shift, the same value on "
                   f"both branches. Wan's own native config says 12.0; the ComfyUI "
                   f"reference says 8.0, and this profile follows the ComfyUI reference "
                   f"because that is the one that also fixes the step index"),
        "agrees_at": COMFY_PINS},
    "cfg": {
        "value": 3.5,
        "source": (f"{COMFY_TEMPLATE_SOURCE}; KSamplerAdvanced.cfg, the SAME 3.5 on both "
                   f"samplers — not Wan's native asymmetric (3.0 low, 4.0 high)"),
        "agrees_at": COMFY_PINS},
    "sampler_name": {
        "value": "euler",
        "source": (f"{COMFY_TEMPLATE_SOURCE}; KSamplerAdvanced.sampler_name on both. "
                   f"A3 named this a suspect because the `derived` profile could not "
                   f"source it. It is now sourced, and the value is unchanged"),
        "agrees_at": COMFY_PINS},
    "scheduler": {
        "value": "simple",
        "source": f"{COMFY_TEMPLATE_SOURCE}; KSamplerAdvanced.scheduler on both",
        "agrees_at": COMFY_PINS},
    "fps": {
        "value": 16,
        "source": (f"{COMFY_TEMPLATE_SOURCE}; CreateVideo.fps — which coincides with "
                   f"{WAN22_SOURCE} shared_config.sample_fps. Both are recorded"),
        "agrees_at": COMFY_PINS},
}

#: What A3's profile changes relative to the probe's, so the report cannot describe the
#: run without the delta. This table is the diagnostic's independent variable.
PROFILE_DELTA = [
    {"value": "sample_steps", "derived": 40, "reference": 20},
    {"value": "expert split", "derived": "step 26 of 40 (65% of steps on high-noise)",
     "reference": "step 10 of 20 (50% of steps on high-noise)"},
    {"value": "sample_shift", "derived": 12.0, "reference": 8.0},
    {"value": "cfg", "derived": "4.0 high / 3.0 low", "reference": "3.5 on both"},
    {"value": "sampler_name", "derived": "euler (unsourced)",
     "reference": "euler (sourced)"},
    {"value": "scheduler", "derived": "simple (unsourced)", "reference": "simple (sourced)"},
    {"value": "how the split was obtained", "derived": "solved from boundary x shift",
     "reference": "read off the reference workflow"},
]

#: The Wan 2.2 reference negative prompt, verbatim from `shared_config.sample_neg_prompt`.
#: Copied from the fetched file, not from the served template — the two agree because both
#: descend from this source, which is a coincidence worth naming rather than leaning on.
#: CORRECTED 2026-08-12, by the check that was written to catch exactly this. The claim
#: this session first wrote — "byte-identical at both pinned commits" — is FALSE, and the test
#: `test_the_reference_negative_prompt...` failed on it before any credit was spent. What
#: is measured: `5d6089c4250f` reproduces Wan's `shared_config.sample_neg_prompt`
#: byte-for-byte; `dcc00d29d79d` APPENDS two tokens to it (see NEGATIVE_DRIFT below). The
#: two pinned revisions therefore agree on every SAMPLING value and disagree on the
#: negative prompt. This graph uses Wan's own string — the upstream source both descend
#: from — and the drift is recorded rather than inherited.
REFERENCE_NEGATIVE = (
    "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，"
    "最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，"
    "画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，"
    "杂乱的背景，三条腿，背景人很多，倒着走"
)

#: The probe's prompt, recorded verbatim because the spec requires it and because a prompt
#: paraphrased in a report is a different experiment. Every clause is a bound the model
#: card names (single person, head visible, near subject) or a finding this experiment
#: already made: B1's H2c missed by predicting a blank face would detect weakly, and the
#: measurement said the weak landmarks were the OCCLUDED far-side arm — so the staging asks
#: for limbs held clear of the torso, and the arms are what B2's sheet inspects first.
PROBE_PROMPT = (
    "A single dancer alone in an empty studio, filmed head to feet in one continuous "
    "mid-shot. She dances slowly and evenly, facing the camera, with her arms held out "
    "away from her body and her legs apart, so that her arms and legs stay clear of her "
    "torso and never cross or overlap each other. Plain flat pale grey backdrop, even "
    "soft studio lighting, no props, no furniture. The camera does not move. One person "
    "only, whole body visible in frame at all times."
)

#: A3's prompt. Every edit below answers a MEASURED observation from the probe, and the
#: log travels with the graph so the report cannot describe the change from memory.
PROMPT_A3 = (
    "A single dancer alone in an empty studio, filmed in one continuous full-length wide "
    "shot from a fixed camera placed far back, so that her entire body is inside the "
    "frame from the top of her head down to her feet on the floor, with empty space above "
    "her head and the studio floor visible below her feet. She dances energetically with "
    "large, fast, sweeping movements of her whole body: she swings both arms wide out to "
    "the sides and up overhead, lifts her knees high, and steps from side to side, "
    "shifting her weight from one foot to the other. Her arms swing clear of her torso "
    "and her legs stay apart, so her limbs never cross or overlap her body. She faces the "
    "camera throughout. Plain flat pale grey backdrop, even soft studio lighting, no "
    "props, no furniture. The camera does not move, does not pan and does not zoom. One "
    "person only, her whole body and both of her feet visible in every frame."
)

PROMPT_CHANGE_LOG = [
    {"change": "deleted the words 'mid-shot'",
     "answers": ("`mid-shot` is a term of art for a waist-up framing, and it sat in the "
                 "SAME sentence as 'head to feet'. The probe delivered the mid-shot: all "
                 "six lower-leg landmarks outside the image on 100% of frames. A prompt "
                 "that contradicts itself lets the model pick, and it picked"),
     "replaced_with": "'full-length wide shot', 'camera placed far back'"},
    {"change": "deleted 'dances slowly and evenly'",
     "answers": ("the probe's mean consecutive-frame pixel difference was 0.703/255. The "
                 "prompt asked for slow and got slow"),
     "replaced_with": ("'energetically with large, fast, sweeping movements of her whole "
                       "body', with the movements named — arms wide and overhead, knees "
                       "high, weight shifting foot to foot")},
    {"change": ("re-expressed the anti-occlusion clause as motion rather than as a held "
                "configuration"),
     "answers": ("'arms held out away from her body and her legs apart' describes a POSE, "
                 "not a movement, and the probe held it. The property B1/B2 measured as "
                 "load-bearing — limbs clear of the torso, because the weakest landmark "
                 "in B1 was the occluded far-side arm — is kept, but as 'her arms swing "
                 "clear of her torso'"),
     "replaced_with": "'Her arms swing clear of her torso and her legs stay apart'"},
    {"change": "added the ground plane and the headroom explicitly",
     "answers": ("nothing in the probe's prompt forced the floor into the frame, so "
                 "'whole body visible' had no anchor the model could fail visibly"),
     "replaced_with": ("'the studio floor visible below her feet', 'empty space above her "
                       "head', 'both of her feet visible in every frame'")},
    {"change": "kept unchanged",
     "answers": ("the model card's own in-scope bounds and B1/B2's detectability "
                 "findings: one person, plain flat backdrop, even lighting, fixed camera, "
                 "facing the camera. 'turns' was deliberately NOT added — a turning "
                 "dancer self-occludes and the detector is the next stage"),
     "replaced_with": "—"},
]

#: Measured 2026-08-12: what the later pinned revision adds to Wan's negative prompt. Not
#: used — recorded, because a difference found and then dropped from the record is a
#: difference the next session gets to rediscover.
NEGATIVE_DRIFT = {
    "5d6089c4250f": "byte-identical to Wan's shared_config.sample_neg_prompt",
    "dcc00d29d79d": "the same string with '，裸露，NSFW' appended",
    "this_graph_uses": ("Wan's own shared_config.sample_neg_prompt, the upstream source "
                        "both revisions descend from"),
}

WIDTH, HEIGHT, LENGTH = 832, 480, 65

#: Weights, all covered by the licence map — the two Wan 2.2 T2V experts, the umt5 text
#: encoder and the Wan 2.1 VAE. The fp8-scaled files are Comfy-Org repacks of the mapped
#: Apache weights; the map's repack ruling (2026-08-11) says the upstream grant governs and
#: the repack asserts nothing itself, so no new rows. NO LoRA of any kind is loaded.
UNET_HIGH = "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors"
UNET_LOW = "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"
CLIP_NAME = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE_NAME = "wan_2.1_vae.safetensors"


def shifted_sigma(sigma, shift):
    """The flow-matching shift ComfyUI's `ModelSamplingSD3` applies."""
    return shift * sigma / (1.0 + (shift - 1.0) * sigma)


def boundary_step(steps, shift, boundary):
    """The step index at which the high-noise expert hands over to the low-noise one.

    Returns the first index whose shifted sigma falls BELOW the boundary — so every step
    the reference would run on the high-noise expert stays on it, and the handover is not
    half a step early. The whole table is returned as evidence, because a split nobody can
    recompute is a magic number.
    """
    table = []
    crossing = None
    for i in range(steps + 1):
        sigma = 1.0 - i / float(steps)
        s = shifted_sigma(sigma, shift)
        high = s >= boundary
        table.append({"step": i, "sigma": sigma, "sigma_shifted": s,
                      "timestep": s * REFERENCE["num_train_timesteps"]["value"],
                      "expert": "high" if high else "low"})
        if crossing is None and not high:
            crossing = i
    if crossing is None:
        raise RG.RouteGate(
            f"the shifted sigma never falls below the boundary {boundary} across {steps} "
            f"steps, so the low-noise expert would never run",
            {"gate": "ROUTE", "andon": "RouteGate",
             "clause": "boundary_is_never_crossed",
             "boundary": boundary, "steps": steps, "table": table[:6]})
    if crossing == 0:
        raise RG.RouteGate(
            f"the shifted sigma is below the boundary {boundary} from step 0, so the "
            f"high-noise expert would never run",
            {"gate": "ROUTE", "andon": "RouteGate",
             "clause": "boundary_is_crossed_at_step_zero",
             "boundary": boundary, "steps": steps, "table": table[:6]})
    return crossing, table


def trajectory(profile):
    """The sampling values for a profile, with the arithmetic that produced or checks them.

    `derived` solves the split from Wan's native boundary. `reference` reads it off the
    documented workflow and then runs the SAME arithmetic as a cross-check — reported as a
    diagnostic, never as a gate, because the reference is the authority here and an
    arithmetic disagreement with it is a finding rather than a fault.
    """
    if profile == "derived":
        steps = REFERENCE["sample_steps"]["value"]
        shift = REFERENCE["sample_shift"]["value"]
        boundary = REFERENCE["boundary"]["value"]
        split, table = boundary_step(steps, shift, boundary)
        return {"profile": "derived", "steps": steps, "shift": shift, "split_step": split,
                "cfg_high": REFERENCE["guide_scale_high_noise"]["value"],
                "cfg_low": REFERENCE["guide_scale_low_noise"]["value"],
                "sampler_name": REFERENCE["sampler_name"]["value"],
                "scheduler": REFERENCE["scheduler"]["value"],
                "fps": REFERENCE["fps"]["value"],
                "split_origin": "SOLVED from boundary x shift",
                "schedule": table, "values": REFERENCE}
    if profile != "reference":
        raise RG.RouteGate(
            f"unknown profile {profile!r}",
            {"gate": "ROUTE", "andon": "RouteGate",
             "clause": "unknown_trajectory_profile",
             "profile": profile, "known": ["reference", "derived"]})

    steps = COMFY_REFERENCE["sample_steps"]["value"]
    shift = COMFY_REFERENCE["sample_shift"]["value"]
    split = COMFY_REFERENCE["split_step"]["value"]
    cfg = COMFY_REFERENCE["cfg"]["value"]
    # Cross-check only: where would Wan's own native boundary put the handover, on THIS
    # schedule? If the documented index and the arithmetic disagree, the report says so.
    solved, table = boundary_step(steps, shift, REFERENCE["boundary"]["value"])
    return {"profile": "reference", "steps": steps, "shift": shift, "split_step": split,
            "cfg_high": cfg, "cfg_low": cfg,
            "sampler_name": COMFY_REFERENCE["sampler_name"]["value"],
            "scheduler": COMFY_REFERENCE["scheduler"]["value"],
            "fps": COMFY_REFERENCE["fps"]["value"],
            "split_origin": "READ OFF the documented reference workflow",
            "schedule": table, "values": COMFY_REFERENCE,
            "boundary_cross_check": {
                "documented_split_step": split,
                "step_wan_native_boundary_would_put_it_at": solved,
                "wan_native_boundary": REFERENCE["boundary"]["value"],
                "agree_within_one_step": abs(solved - split) <= 1,
                "status": "DIAGNOSTIC, not a gate — the documented value governs"}}


def build_graph(seed, profile="reference", prompt=None, negative=REFERENCE_NEGATIVE):
    """The API-format graph. Node ids are stable so the record and the graph line up.

    `profile` has no silent default that could be the superseded one: it defaults to the
    route A3 authorises, and asking for `derived` is an explicit act.
    """
    t = trajectory(profile)
    steps, split = t["steps"], t["split_step"]
    shift = t["shift"]
    table = t["schedule"]
    if prompt is None:
        prompt = PROMPT_A3 if profile == "reference" else PROBE_PROMPT

    g = {
        "10": {"class_type": "UNETLoader",
               "inputs": {"unet_name": UNET_HIGH, "weight_dtype": "default"}},
        "11": {"class_type": "UNETLoader",
               "inputs": {"unet_name": UNET_LOW, "weight_dtype": "default"}},
        "12": {"class_type": "ModelSamplingSD3",
               "inputs": {"shift": shift, "model": ["10", 0]}},
        "13": {"class_type": "ModelSamplingSD3",
               "inputs": {"shift": shift, "model": ["11", 0]}},
        "20": {"class_type": "CLIPLoader",
               "inputs": {"clip_name": CLIP_NAME, "type": "wan", "device": "default"}},
        "21": {"class_type": "VAELoader", "inputs": {"vae_name": VAE_NAME}},
        "30": {"class_type": "CLIPTextEncode",
               "inputs": {"text": prompt, "clip": ["20", 0]}},
        "31": {"class_type": "CLIPTextEncode",
               "inputs": {"text": negative, "clip": ["20", 0]}},
        "40": {"class_type": "EmptyHunyuanLatentVideo",
               "inputs": {"width": WIDTH, "height": HEIGHT, "length": LENGTH,
                          "batch_size": 1}},
        # The high-noise expert carries the run's registered seed and adds the noise.
        "50": {"class_type": "KSamplerAdvanced",
               "inputs": {"add_noise": "enable", "noise_seed": seed, "steps": steps,
                          "cfg": t["cfg_high"],
                          "sampler_name": t["sampler_name"],
                          "scheduler": t["scheduler"],
                          "start_at_step": 0, "end_at_step": split,
                          "return_with_leftover_noise": "enable",
                          "model": ["12", 0], "positive": ["30", 0],
                          "negative": ["31", 0], "latent_image": ["40", 0]}},
        # The low-noise expert continues the same trajectory: it adds no noise, so its own
        # seed draws nothing and is inert — Gate S reports it and does not demand it.
        "51": {"class_type": "KSamplerAdvanced",
               "inputs": {"add_noise": "disable", "noise_seed": 0, "steps": steps,
                          "cfg": t["cfg_low"],
                          "sampler_name": t["sampler_name"],
                          "scheduler": t["scheduler"],
                          "start_at_step": split, "end_at_step": 10000,
                          "return_with_leftover_noise": "disable",
                          "model": ["13", 0], "positive": ["30", 0],
                          "negative": ["31", 0], "latent_image": ["50", 0]}},
        "60": {"class_type": "VAEDecode",
               "inputs": {"samples": ["51", 0], "vae": ["21", 0]}},
        # THE LOSSLESS TAP. PNG frames straight off the decode, because the review is at
        # 0.5x from lossless and a compressed clip cannot be un-compressed later. The video
        # below is a convenience for watching, never the thing measured.
        "70": {"class_type": "SaveImage",
               "inputs": {"images": ["60", 0], "filename_prefix": "E09B2/lossless"}},
        "80": {"class_type": "CreateVideo",
               "inputs": {"images": ["60", 0], "fps": t["fps"]}},
        "81": {"class_type": "SaveVideo",
               "inputs": {"video": ["80", 0], "filename_prefix": "E09B2/probe",
                          "format": "auto", "codec": "auto"}},
    }
    return g, dict(t, prompt=prompt)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=(
            "Build and gate the t2v route's API graph on a recorded trajectory. Writes the "
            "graph and its payload record; submits nothing."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
                "ROUTE: E09's A3 arm. The served T2V template is a REFERENCE, never a route - it wires the licence map's EXCLUDED 4-step trajectory at strength 1.0 under a randomising seed, with no length or seed slot exposed - so this graph is built here and gated here.\n"
                "\n"
                "WHAT A REFUSAL COSTS: nothing but your time; every gate runs before anything is submitted."))
    build_opts = ap.add_argument_group("build")
    output_opts = ap.add_argument_group("output")

    build_opts.add_argument("--seeds", default="specs/E09-A3-seeds.json",
                    help="the committed seed registration Gate S checks --seed against, and "
                         "the list the default seed is taken from (default: %(default)s)")
    output_opts.add_argument("--out", default="outputs/E09/route2",
                    help="the directory the graph and its payload record are written into "
                         "(default: %(default)s); an existing build there is refused "
                         "unless --overwrite is passed")
    output_opts.add_argument("--overwrite", action="store_true",
                    help="replace an existing graph/record pair in --out. Without it a "
                         "rebuild over an earlier build refuses by name "
                         "(`output_already_exists`) and names both digests")
    build_opts.add_argument("--seed", type=int, default=None,
                    help="which registered seed to use; defaults to the first")
    build_opts.add_argument("--profile", default="reference", choices=["reference", "derived"],
                    help="reference = A3's documented trajectory; derived = the "
                         "superseded probe's, kept runnable")
    build_opts.add_argument("--tag", default="A3", help="goes in the written filenames")
    add_spend_flags(ap)
    a = ap.parse_args(argv)
    # ---- ANDON, wave 22 (F-7e45e62b, sibling carry). `--tag` is pasted into this tool's
    # written filenames with no clause, exactly as `fetch_run --run` was. Census over this
    # domain, 2026-09-05: FIVE free-string flags reach a written filename -- `--experiment`
    # in `build_animate_payload`, `build_i2v_payload` and `build_camera_i2v_payload`,
    # `--tag` in `build_t2v_payload` (whose own help says "goes in the written filenames"),
    # and `fetch_run --run`. `build_camera_i2v_payload --wave` also reaches a filename and
    # is ALREADY BOUNDED by `type=int` -- measured, argparse refuses `--wave=a/b` before
    # `main` is entered -- so it takes no clause of its own. The bounded convention already
    # exists in this domain: `build_payload --experiment` and `build_r2v` /
    # `build_lora_arm --arm` are `choices=`-bounded.
    #
    # The clause is `single_path_segment`'s, imported from its ONE home (SEAM 1): same
    # clause word `output_name_is_not_a_name`, same evidence keys.
    single_path_segment(a.tag, "--tag", PayloadError,
                        extra={"pasted_into": ["<out>/E09-B2-{tag}-t2v.api.json",
                                        "<out>/E09-B2-{tag}-payload-record.json"]})

    # `--canon-prompt` has ONE meaning across all seven spend builders: it is the text the
    # router is asked to check, cross-checked against the text this payload SHIPS, and it
    # can do nothing but refuse. Until wave 6 this builder alone read it as a prompt
    # OVERRIDE (`prompt = a.canon_prompt or ...`), so an operator who learned the flag on
    # r2v or i2v — where passing it can only raise — silently changed the text the paid
    # generation was made from, with every gate green and the shared help string still
    # describing a check. The profile is the only thing that decides the prompt.
    prompt = PROMPT_A3 if a.profile == "reference" else PROBE_PROMPT
    canon_ev = canon_spend(a.subject, prompt, no_canon=a.no_canon, out_dir=a.out,
                           canon_prompt=a.canon_prompt)
    # ONE reader, eight callers (wave 16, F-0682bd00). `reg["seeds"]` raised a bare
    # KeyError on a registration with no key at all.
    registered = read_seed_registration(a.seeds, flag="--seeds")
    # ---- ANDON. `registered[0]` indexed the committed registration with no clause on it
    # being non-empty, and `--seed` defaults to None, so the fallback is the DOCUMENTED
    # path. Measured 2026-09-04 as a subprocess against `{"seeds": []}`: `BUILD_T2V_HALT
    # {"error": "IndexError", "message": "list index out of range", "evidence": null}` and
    # exit 1 — the code this module's own `__main__` block reserves for "this tool crashed"
    # — for an operator supplying an emptied registration file. The three sibling builders
    # (`build_animate_payload`, `build_i2v_payload`, `build_camera_i2v_payload`) each
    # carried this clause before their own `sorted(registry)[0]`; this was the fourth
    # builder with the same shape and the only one without it.
    if a.seed is None and not registered:
        raise SeedRegistrationError(
            f"no --seed and {a.seeds!r} pre-registers no seeds, so there is no committed "
            f"number to default to, and Gate S refuses a seed varied without a "
            f"registration. Pass --seeds with the experiment's committed list, or pass "
            f"--seed with a number that is on it",
            {"gate": "PAYLOAD", "andon": "seed_registration",
             "clause": "no_seed_and_no_registration", "flag": "--seeds",
             "seeds_file": os.path.abspath(a.seeds), "registered": list(registered)})
    seed = a.seed if a.seed is not None else registered[0]

    graph, split = build_graph(seed, profile=a.profile, prompt=prompt)

    # ---- admission, in the order ruling R8 fixed. Each raises in-tool.
    #
    # ⚠ **The third call used to be a check that could not fail** (wave 10, F-45bc4fbb).
    # It was `gate_l = RG.frame_legality(WIDTH, HEIGHT, LENGTH)` followed by a raise on
    # `not gate_l["legal"]` — a re-reading of the same three module constants that build
    # the graph's ONLY latent (node 40), two lines below a `RG.verify(graph)` that already
    # reads that latent and raises on any illegal frame. Measured in a worktree by
    # rebinding WIDTH/HEIGHT/LENGTH to 833/481/64 and rebuilding: node 40 carried
    # {'width': 833, 'height': 481, 'length': 64} and `RG.verify(graph)` raised FIRST with
    # "Gate L: width 833 is not a multiple of 16 …; length 64 is not of the form 4n+1";
    # the standalone call then evaluated `legal=False` on a line that is never reached.
    # There was no input to this tool that made that branch run, and the record's
    # `gates.L` entry asserted a verdict from a check with no failing input.
    #
    # The frame is SUPPLIED to `verify` instead. It is not a second reading of the same
    # constants: `verify` compares a supplied frame against every frame the GRAPH pins and
    # raises `CONTRADICTED` when they disagree — the one clause here that a graph this tool
    # built can actually fail, and the one that catches a latent edited out from under the
    # constants. Gate L's record entry is now the graph-read verdict `verify` produced.
    gate_route = RG.verify(graph, frame=(WIDTH, HEIGHT, LENGTH))   # 1
    gate_s = RG.gate_s_registration(graph, registered)             # 2
    gate_l = {"gate": "L",
              "source": ("read off Gate ROUTE's frame_legality, not re-derived from the "
                         "module constants: a re-derivation of the numbers that built the "
                         "latent has no failing input and is not a check"),
              "frame_legality": gate_route["frame_legality"],
              "frame_legality_verdict": gate_route.get("frame_legality_verdict"),
              "legal": all(f["legal"] for f in gate_route["frame_legality"])}

    # Below the last in-tool gate. `os.makedirs` used to sit directly under `canon_spend`
    # and ABOVE Gates ROUTE, S and L, so a build refused by Gate S left an empty run
    # directory beside real ones under `outputs/E09/route2`, to be read later as a run that
    # happened. build_payload.py states the invariant and the other five builders were
    # moved below their last gate on 2026-09-03; this was the sixth.
    graph_path = os.path.join(a.out, f"E09-B2-{a.tag}-t2v.api.json")
    record_path = os.path.join(a.out, f"E09-B2-{a.tag}-payload-record.json")
    # Wave 35, F-0bd5c9c9: refuse a silent replace before any write.
    gate_overwrite = gate_output_not_overwritten(
        [graph_path, record_path], a.out, a.overwrite, PayloadError, gate="PAYLOAD")
    os.makedirs(a.out, exist_ok=True)        # scripts create their own output directories
    with open(graph_path, "w", encoding="utf-8") as fh:
        json.dump(graph, fh, indent=2, ensure_ascii=False)
    with open(graph_path, "rb") as fh:
        graph_sha = hashlib.sha256(fh.read()).hexdigest()

    record = {
        "tool": "build_t2v_payload", "tool_version": TOOL_VERSION,
        "experiment": "E09", "stage": "B2", "amendment": "A3", "profile": a.profile,
        # `graph.sha256` is the PRETTY-PRINTED FILE's digest and stays that. It is not
        # the tie `gate_saved_graph.route_facts` reads: that compares the canonical
        # serialisation of the graph as an object, and the two are not equal (wave 20,
        # F-dba1bcd8).
        "graph": {"path": os.path.abspath(graph_path), "sha256": graph_sha,
                  "format": "api", "n_nodes": len(graph)},
        "payload_sha256": canonical_payload_digest(graph),
        "built_not_served": (
            "This graph is built in-repo from the mapped pieces. The template the docs "
            "page serves is used as a REFERENCE for documented VALUES and for node "
            "classes; no template file is submitted, and the graph submitted is this one, "
            "which passes Gate ROUTE. docs/engineering-rules.md#served-templates-and-gate-route: a served template is a reference, never "
            "a route. The template revision at `main` is the excluded lightx2v 4-step "
            "variant and is NOT the revision these values come from."),
        "weights": {"unet_high_noise": UNET_HIGH, "unet_low_noise": UNET_LOW,
                    "clip": CLIP_NAME, "vae": VAE_NAME, "loras": [],
                    "licence": ("all four covered by docs/license-map.md; the fp8-scaled "
                                "files are Comfy-Org repacks of the mapped Apache weights "
                                "and the map's repack ruling (2026-08-11) says the upstream "
                                "grant governs. No LoRA of any kind is loaded.")},
        "documentation_chain": {
            "1_wan_own_readme": {
                "url": "https://github.com/Wan-Video/Wan2.2",
                "licence": "Apache-2.0",
                "fetched": "2026-08-12",
                "banked": "outputs/E09/route2/wan22_README.md",
                "quote_line_41": ("Jul 28, 2025: Wan2.2 has been integrated into ComfyUI "
                                  "([CN](https://docs.comfy.org/zh-CN/tutorials/video/wan/"
                                  "wan2_2) | [EN](https://docs.comfy.org/tutorials/video/"
                                  "wan/wan2_2)). Enjoy!"),
                "why_it_matters": ("Wan's own repo carries no ComfyUI numbers and points "
                                   "at that page for them, so the ComfyUI trajectory this "
                                   "run uses is the one the MODEL AUTHORS designate")},
            "2_the_designated_page": {
                "url": "https://docs.comfy.org/tutorials/video/wan/wan2_2",
                "fetched": "2026-08-12",
                "banked": "outputs/E09/route2/docs_comfy_wan2_2.html",
                "finding": "states no sampling numbers in prose; it serves the workflow"},
            "3_the_served_workflow": {
                "repo": "Comfy-Org/workflow_templates", "licence": "MIT",
                "path": "templates/video_wan2_2_14B_t2v.json",
                "pinned_commits": COMFY_PINS,
                "banked": [f"outputs/E09/route2/template_{s}.json" for s in COMFY_PINS],
                "both_agree": True,
                "main_is_different": ("`main` now carries only the lightx2v 4-step "
                                      "variant, which Gate ROUTE excludes")},
            "licence_note_for_the_advisor": (
                "the templates repo is MIT. It is cited as DOCUMENTATION for numeric "
                "settings, not loaded as a dependency and not copied as code, so this "
                "session does not add a licence-map row for it — the advisor rules on "
                "whether the map should carry one anyway")},
        "reference_values": split["values"],
        "wan_native_values_for_comparison": REFERENCE,
        "two_expert_split": {
            "profile": a.profile,
            "split_origin": split["split_origin"],
            "shift": split["shift"],
            "steps": split["steps"],
            "split_step": split["split_step"],
            "high_noise_steps": f"0..{split['split_step']}",
            "low_noise_steps": f"{split['split_step']}..{split['steps']}",
            "formula": "sigma' = shift * sigma / (1 + (shift - 1) * sigma), sigma linear 1->0",
            "boundary_cross_check": split.get("boundary_cross_check"),
            "schedule": split["schedule"]},
        "what_changed_from_the_probe": PROFILE_DELTA,
        "frame": {"width": WIDTH, "height": HEIGHT, "length": LENGTH, "fps": split["fps"],
                  "held_at_the_probes_frame_on_purpose": (
                      "the reference workflow's own latent is 640x640x81. A3 authorises "
                      "two changes (sampling values, prompt); a third moving variable "
                      "would leave the diagnostic unable to locate anything. Aspect ratio "
                      "is a named, unexercised lever on the framing clause")},
        "prompt_verbatim": split["prompt"],
        "prompt_change_log": PROMPT_CHANGE_LOG,
        "probe_prompt_for_comparison": PROBE_PROMPT,
        "negative_prompt_verbatim": negative_source(),
        "seed": seed,
        "seed_registration": {"file": os.path.abspath(a.seeds), "registered": list(registered)},
        "gates": {"ROUTE": gate_route, "S": gate_s, "L": gate_l, "CANON": canon_ev,
                  "PAYLOAD_overwrite": gate_overwrite},
        "out_dir_pre_existed": gate_overwrite["out_dir_pre_existed"],
        "overwrote": gate_overwrite["overwrote"],
    }
    disc = comfy_cloud_oss_disclosure(route_verdict=gate_route.get("verdict"))
    record["disclosure"] = disc
    recipe = fetch_recipe(
        node_map={"70": "lossless"}, video_nodes=("81",),
        root_hint="outputs/E09/runs",
        taps=[{"node": "70", "class_type": "SaveImage", "subdir": "lossless"},
              {"node": "81", "class_type": "SaveVideo", "subdir": None}])
    record.update(recipe)
    with open(record_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, ensure_ascii=False)

    print(canon_line(canon_ev))
    for line in disclosure_lines(disc):
        print(line)
    print("BUILD_T2V_OK " + json.dumps({"path": graph_path,
        "profile": a.profile, "graph": graph_path, "sha256": graph_sha,
        "nodes": len(graph), "seed": seed,
        "split_step": split["split_step"], "steps": split["steps"],
        "shift": split["shift"], "cfg": [split["cfg_high"], split["cfg_low"]],
        "sampler": split["sampler_name"], "scheduler": split["scheduler"],
        "split_origin": split["split_origin"],
        "frame": [WIDTH, HEIGHT, LENGTH],
        "gate_ROUTE": gate_route["verdict"], "gate_S": gate_s["verdict"],
        "gate_L": "legal", "record": record_path}))
    return 0


def negative_source():
    return {"text": REFERENCE_NEGATIVE,
            "source": f"{WAN22_SOURCE} wan/configs/shared_config.py sample_neg_prompt"}


if __name__ == "__main__":
    # The exit convention, wave 8 (F-3f642bd9), through the ONE handler wave 22 built and
    # wave 25 adopted here (F-af838b99): 2 = a gate refused (any `ArmatureError`;
    # `GateFailure` is one), 1 = this tool crashed, and the record is the six keys
    # `run_tool_main` prints — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —
    # as strict JSON (`allow_nan=False`) with `halt_keysafe` applied to the evidence.
    # ⚠ argparse's own usage errors ALSO exit 2, so a wrapper keys on the
    # `BUILD_T2V_HALT` sentinel this handler prints, never on the code alone.
    # The local three-key copy this replaces, and what it cost, are described in full at
    # `gate_saved_graph.py`'s block — one description, thirteen adopters, no second spelling.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "BUILD_T2V")

