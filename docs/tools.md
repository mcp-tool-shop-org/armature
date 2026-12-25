# The instruments — every `tools/*.py`, by how it runs

Generated 2026-12-25 from each module's own first docstring line (80 tools: 59 CPython-importable — 58 plain-CPython plus `stage_render.py`, whose render pass runs inside Blender — and 21 top-level `bpy` Blender-side). A tool that imports `bpy` at module top level runs only inside Blender, headless: `blender -b -P tools/<name>.py -- <args>`; `python tools/<name>.py` on one of those fails with `ModuleNotFoundError: No module named 'bpy'`. Every other tool runs on the repo venv: `python tools/<name>.py --help`. Regenerate this page from the docstrings rather than editing a row by hand — a row that drifts from its module is worse than no row.

Every tool under `tools/` answers `--help` / `-h` (exiting 0 with usage text), and every CPython instrument routes refusals and crashes through `armature_core.parts.run_tool_main`.

## CPython instruments (`python tools/<name>.py --help`)

| tool | what its docstring says |
|---|---|
| `analyze_p3.py` | analyze_p3 — the sign and shape of the normalization difference. |
| `armature_index.py` | armature_index - armature's binding of the shared record index. |
| `build_animate_payload.py` | build_animate_payload — E08's `WanAnimateToVideo` graph, built in this repo. |
| `build_assembly_payload.py` | build_assembly_payload — the frames->VIDEO chain, built in-repo. S03 Task C. |
| `build_camera_i2v_payload.py` | build_camera_i2v_payload — E11's camera-held graph, built in this repo. |
| `build_cascade_payload.py` | build_cascade_payload — the frames->VIDEO chain, batched in a cascade. E13 re-arm, Stage 0. |
| `build_i2v_payload.py` | build_i2v_payload — E11's `WanImageToVideo` graph, built in this repo. |
| `build_lora_arm_payload.py` | build_lora_arm_payload — E14's bake-off arms, built in this repo from E12's pinned graph. |
| `build_payload.py` | build_payload — assemble a submission, with the gates that must fire first. |
| `build_r2v_payload.py` | build_r2v_payload — the composed route's graph, built in-repo. E13's re-arm. |
| `build_routes_payload.py` | build_routes_payload — owned spend-path dispatcher and route catalog CLI. |
| `build_submit_payload.py` | build_submit_payload — the ONE in-repo tool that may spend Comfy Cloud credits. |
| `build_t2v_payload.py` | build_t2v_payload — E09 B2's graph, built in-repo from pieces the licence map covers. |
| `build_uploads_payload.py` | build_uploads_payload — author the --uploads map six builders already require. |
| `canon_gate.py` | canon_gate — resolve, cover, spend-check. Nothing here submits. |
| `compare_runs.py` | compare_runs — G3's instrument. Compares two run directories **pixel by pixel**. |
| `composite_reference.py` | composite_reference — authored RGBA masters into the RGB plates a hosted tier receives. |
| `encode_control.py` | encode_control — build the control video and prove the bridge is lossless. |
| `extract_clip_frames.py` | extract_clip_frames — a generated clip to lossless per-frame PNGs, with its stream facts. |
| `fetch_run.py` | fetch_run — turn a get_output dump into a run directory on disk. |
| `fetch_t2v_run.py` | fetch_t2v_run — a get_output dump for the in-repo T2V graph, onto disk, in ORDER. |
| `fit_reference.py` | fit_reference — put a reference image into a generator's frame without losing the figure. |
| `gate_b_frames.py` | gate_b_frames — did the driving signal reach the model exactly as it was drawn? |
| `gate_saved_graph.py` | gate_saved_graph — run admission on the SAVED file, and compare it to what we built. |
| `invert_frames.py` | invert_frames — write the near-dark polarity of a rendered control channel. |
| `lift_clip.py` | lift_clip — a generated clip through the detector and the solver. No ground truth. |
| `make_ab_clip.py` | make_ab_clip — two clips at their OWN true tempos, side by side in one file. |
| `make_cast_sheet.py` | Cast-survey sheet: one row per subject — full 3/4 front, full back, head front, |
| `make_crop_strip.py` | make_crop_strip — named native-resolution crops across frames, in one strip. |
| `make_e08_sheet.py` | make_e08_sheet — the Gate 0 sheet: previz \| control \| output \| reference \| provenance. |
| `make_e13_sheet.py` | make_e13_sheet — the composed route's panel: references \| output \| provenance. |
| `make_gate0_sheet.py` | make_gate0_sheet — the control \| output \| reference \| provenance panel. |
| `make_hole_survey.py` | make_hole_survey — the old turnaround beside the new one, per view, at full size. |
| `make_identity_sheet.py` | make_identity_sheet — put the candidate reference plates beside the mesh. |
| `make_lift_sheet.py` | make_lift_sheet — source \| what the detector saw \| the rig performing the lift. |
| `make_overlay_sheet.py` | make_overlay_sheet — the pose sticks composited onto the render they claim to describe. |
| `make_pick_sheet.py` | make_pick_sheet — Gate PLATE's instrument: candidate plates, side by side, for the eye. |
| `make_plate.py` | make_plate — turn a picked still into the plate that stands behind the performer. |
| `make_review_clip.py` | make_review_clip — the motion review, and the stills where structure is hardest. |
| `make_sheet.py` | make_sheet — the panel the maintainer reads the run off. |
| `make_shotset_sheet.py` | make_shotset_sheet — the ortho shot-set as a sheet, and beside its perspective sibling. |
| `make_startframe_sheet.py` | make_startframe_sheet — Gate 0 for a route whose only conditioning is one image. |
| `make_thesis_sheet.py` | make_thesis_sheet — control vs controlled-output vs no-control-output, one panel. |
| `make_zoom_sheet.py` | make_zoom_sheet — native-resolution crops where structure is hardest, with their boxes. |
| `measure_arm.py` | measure_arm — where is the arm, frame by frame, in image space. |
| `measure_cascade_clip.py` | measure_cascade_clip — decode a cascade-assembled clip and compare it to its sources. |
| `measure_clip.py` | measure_clip — the numbers a generated clip can be quoted by. |
| `measure_floor.py` | measure_floor — the provider's repeat variance, per frame index. |
| `measure_lift.py` | measure_lift — the detector, then the solve, then the numbers. In that order. |
| `measure_shot.py` | measure_shot — camera error and masked identity diagnostics for a generated shot. |
| `measure_smoothness.py` | measure_smoothness — how big a step the driving signal takes, per keypoint, per frame. |
| `measure_tracking.py` | measure_tracking — the timing-correlation statistic, as an instrument. |
| `pack_pose_pack.py` | pack_pose_pack — the pose-stick frames as ONE lossless animated WebP. |
| `project_pose_keypoints.py` | project_pose_keypoints — the rig's AAPose-20 keypoints, per frame, in pixels. |
| `render_pose_sticks.py` | render_pose_sticks — the AAPose-20 driving frames, drawn to the pinned Wan convention. |
| `resample_motion.py` | resample_motion — the same dance, more in-betweens. |
| `rig_sheet_compose.py` | rig_sheet_compose — assemble legacy 3-row rig-sheet panels into a single sheet PNG. |
| `sheet_compose.py` | sheet_compose — assemble rendered panels into a dailies sheet. |
| `stage_render.py` | stage_render — the control-sequence exporter. |

## Blender-side instruments (`blender -b -P tools/<name>.py -- <args>`)

| tool | what its docstring says |
|---|---|
| `author_walk.py` | author_walk — E08's commission: the performance, keyed onto E07's skeleton. |
| `check_relift.py` | check_relift — is a re-solved lift the same performance as the pinned one? |
| `diagnose_bone_heat.py` | diagnose_bone_heat — why `ARMATURE_AUTO` produced no weights on the E07 subject. |
| `lift_solve.py` | lift_solve — key a solved lift onto the performer's rig and write a GLB. |
| `make_binding_sheet.py` | make_binding_sheet — arm (a) beside arm (b), for the maintainer's eye to pick the binding. |
| `make_parts_sheet.py` | make_parts_sheet — the dailies sheet for E07 arm (c), the rigid-parts armature. |
| `make_rig_sheet.py` | The arm (d) comparison sheet — a SKINNED figure, judged beside the mesh it replaced. |
| `make_skeleton_sheet.py` | make_skeleton_sheet — the maintainer's skeleton-approval sheet. |
| `make_test_armature.py` | Generate the wire-armature test subject — the instrument, not a character. |
| `preview_glb.py` | Headless GLB preview: import, measure, render 2 full views + 2 head crops. |
| `preview_walk.py` | preview_walk — a shaded pass at the shot camera, so the walk can be LOOKED at. |
| `probe_glb.py` | probe_glb — measure what a GLB actually contains. Reads only; writes only JSON. |
| `probe_subject.py` | probe_subject — open a GLB and report what it is. Reads only; writes only JSON. |
| `render_performer.py` | render_performer — a shaded 1080p pass of the performer performing, for the detector. |
| `render_start_frame.py` | render_start_frame — the one frame E11 hands an image-to-video model. |
| `render_turnaround.py` | render_turnaround — an RGBA-true N-view turnaround of a static character GLB. |
| `rig_bake.py` | Arm (d) stage 2 — new UVs on the retopologised mesh, and the terracotta atlas baked |
| `rig_character.py` | rig_character — give a canonical character mesh a rig whose bones carry anatomical names. |
| `rig_parts.py` | rig_parts — E07 arm (c): a real stop-motion armature in software. |
| `rig_repair.py` | Arm (d), the route that actually works — **repair the shell, do not resample it**. |
| `rig_retopo.py` | Arm (d) stage 1 — strip the interior wall, then retopologise with **stock Blender only**. |

The halt contract every one of these follows — exit codes, the `<TOOL>_HALT` line, the success sentinel — is in [README.md](../README.md) under "Reading a halt".

## Core package modules (`tools/armature_core/*.py`, 59 modules)

Excluding `__init__.py`, `tools/armature_core/` contains **59 modules**: **55 registered in `cli.SURFACE`** (54 CPython + `blender_scene`, the only module importing `bpy`) and **4 unregistered** (`cli`, plus Sprint 91 modules `garment_sim`, `glb_clip_scanner`, and `self_collision_ik`).

| module | `cli.SURFACE` | summary |
|---|---|---|
| `aapose` | yes | AAPose stick construction |
| `arachnid_mocap` | yes | 8-leg overhead tracker, `ARACHNID_PMBANK_v1` codec, 6-gate claw IK — Gate `ARACHNID_MOCAP` |
| `assembly` | yes | the assembly graph: frames in, one VIDEO out, no partner credit — gates: `ASSEMBLY`, `CASCADE` |
| `binding` | yes | procedural rigid-per-segment skinning, testable without `bpy` |
| `blender_scene` | yes | the only module that imports `bpy` — needs Blender's interpreter — gates: `COMPOSITOR`, `FRAME` |
| `canon` | yes | surface-keyed character statement, both-direction router, fail-closed spend — Gate `CANON` |
| `canon_census` | yes | which subjects have a surfaces file, as data — Gate `CANON` |
| `channels` | yes | channel maths: normalization, edge derivation, encoding |
| `cli` | unregistered | `armature` — the command line surface of the installed toolkit |
| `clipcompare` | yes | clip comparison |
| `clipstats` | yes | clip statistics |
| `creature_arc` | yes | C1-continuous creature motion-arc trajectories and shot-spec builder |
| `donor_gate` | yes | Gate `DONOR` — is this clip fit to be a baseline before anything is lifted |
| `errors` | yes | exception types the gates raise (`G1`, `G2`, `G4`, `G5`, `G6`, `R`, `B`, `S`, `N`, `P`, `D`, `CANON`, `ROUTE`, `PAIR`, `DONOR`, `MEASURE_WEIGHT`, `GRASP`, `MOCAP_QUALITY`, `ARACHNID_MOCAP`, `MULTIMORPH_MOCAP`) |
| `external_rig` | yes | inspect and adapt external multi-limb rigged GLBs without `bpy` |
| `foot_head_stabilizer` | yes | humanoid 3-rocker reverse-foot solver and vestibulo-ocular head stabilizer |
| `framing` | yes | camera framing and projection, perspective and orthographic — Gate `PIN` |
| `garment_sim` | unregistered | Pure-CPython 24-bone radial garment skirt compiler and 120 Hz cross-linked Verlet coat solver (Sprint 91) |
| `gate_gait_naturalness` | yes | 21-clause kinematic gait-naturalness and dual-order BARS auditor |
| `gate_smoothness_sparc_ldlj` | yes | SPARC/LDLJ gait smoothness and licence checks |
| `gates` | yes | pure predicates that RAISE; no `bpy`, no I/O — gates: `G1`, `G2`, `G4`, `G5`, `G6`, `R`, `B`, `S` |
| `glb` | yes | GLB reading helpers — gates: `ATLAS`, `RELIFT` |
| `glb_clip_scanner` | unregistered | Morphology-agnostic all-parts deformed triangle-triangle & floor intersection scanner for GLBs (Sprint 91) |
| `glb_rig_compiler` | yes | pure-Python GLB rig and mesh-graph compiler |
| `gltf_multiclip_baker` | yes | canonical rig preparation and 60 Hz multi-clip GLB baking |
| `grasp` | yes | double-wall five-finger binding and bounded two-handed IK — Gate `GRASP` |
| `grasp_gltf` | yes | `pygltflib` skin/accessor and 60 Hz LINEAR grasp writers |
| `joints` | yes | joint and skeleton maths |
| `landmarks` | yes | landmark extraction — Gate `FACING` |
| `lift_solve` | yes | land 33 MediaPipe-topology landmarks on the 22-bone rig, as rotations — Gate `SOLVE` |
| `measure_weights` | yes | licence load gate for local measurement weights — Gate `MEASURE_WEIGHT` |
| `mesh_extremity_gate` | yes | batched-LBS extremity and garment measurements |
| `mocap_glb_retarget` | yes | hybrid 3D mocap, GEM-X/SOMA77 lift, and `.pmbank` retargeter |
| `mocap_quality_gate` | yes | multi-cycle ensemble `.pmbank` distiller and lift audit — Gate `MOCAP_QUALITY` |
| `mocap_retarget` | yes | chord-compensated 120 Hz mocap retargeting maths for UniRig GLBs |
| `multimorph_mocap` | yes | quadruped, serpent & winged-biped `.pmbank` codecs, geodesic rigs, and 60 Hz IK — Gate `MULTIMORPH_MOCAP` |
| `openpose` | yes | the OpenPose-18 convention |
| `parts` | yes | split a shell mesh into rigid per-segment parts — gates: `PARTS`, `RIGID`, `D` |
| `pngio` | yes | a dependency-free PNG writer |
| `pose_check` | yes | pure-NumPy GLB linear-blend-skinning FK deformation stress tester |
| `posearc` | yes | authored performances for the procedural wire subject |
| `production_round2` | yes | real-asset trajectory conversion and serialized audits |
| `production_round2_driver` | yes | staged Round-2 multi-asset certification entry point |
| `resample` | yes | control-sequence resampling — Gate `RESAMPLE` |
| `review_desk` | yes | localhost-only stdlib HTTP MP4 review desk and atomic ledger exporter |
| `rig_audit` | yes | character GLB rig readiness grader and multi-backend comparison |
| `rig_gates` | yes | rig and skeleton gates: `N`, `P`, `D` |
| `route_gates` | yes | graph-level gates: `ROUTE`, `PAIR` |
| `self_collision_ik` | unregistered | Pure-CPython parallel-leaf arm twist rigging and Bishop-frame coupled 2H swivel DP (Sprint 91) |
| `shotdiag` | yes | shot diagnostics: Tier A camera error and masked identity |
| `shotspec` | yes | the shot-spec contract: schema, load, resolve, hash |
| `sitelist` | yes | the registered site list, as data |
| `so3_flow_and_inertializer` | yes | SO(3) flow, C2 foot IK, FOH and `.pmbank` maths |
| `sprint86_pose_compiler` | yes | measured biped and eight-leg production pose compiler |
| `startframe` | yes | start-frame measurement: silhouette extent, mask bbox — gates: `WHOLE`, `ALPHA`, `BACKDROP` |
| `subject` | yes | what a subject asset is, as a number rather than as a filename |
| `turnaround` | yes | turnaround planning, the projection plan — gates: `TURN`, `ALPHA`, `CROP` |
| `walk` | yes | the gait model — a walk, a stop and an emote, as numbers — gates: `GAIT`, `CADENCE` |
| `wan22_local_driver` | yes | pure-stdlib split-expert Wan 2.2 A14B FP8 + LightX2V ComfyUI driver |

## Installed CLI (`armature`, 16 top-level subcommands)

Defined in `tools/armature_core/cli.py` and exposed as `armature` (PyPI `armature-studio`) and `@mcptoolshop/armature-studio` (npm launcher).

| command | nested verbs / modes | summary |
|---|---|---|
| `armature modules` | — | list the installed modules and what each is for |
| `armature check` | — | import every module and report what resolved |
| `armature where` | — | print where the docs and the render scripts live |
| `armature canon` | `resolve`, `coverage`, `check`, `spend`, `subjects` | Gate `CANON`: resolve, coverage, check, spend, or list subjects |
| `armature gates` | — | map a halt receipt gate id to its `SURFACE` module |
| `armature verify` | — | Gate `ROUTE`/`PAIR`: load a graph and admit it before credits are spent |
| `armature spec` | `check`, `schema` | shot-spec preflight: schema check, optional `--g1` and asset check |
| `armature donor` | `check` | Gate `DONOR`: grade a clip for baseline fitness before lift |
| `armature weights` | `check`, `list` | Gate `MEASURE_WEIGHT`: verify a local weight file or list weight rulings |
| `armature shot` | `measure` | shot diagnostics: Tier A camera error and optional masked identity |
| `armature routes` | `check-weight`, `profiles`, `rulings`, `attribution` | inspect route licence rulings, generator/hosted profiles, and graph attribution |
| `armature review` | `--check`, `--export-md`, or serve (`--host`, `--port`) | MP4 Review Desk: validate catalog, export Markdown ledger, or serve locally |
| `armature arachnid` | `inspect`, `verify` | Gate `ARACHNID_MOCAP`: inspect or verify an `ARACHNID_PMBANK_v1` binary file |
| `armature mocap-gate` | `check` | Gate `MOCAP_QUALITY`: audit a raw SOMA77 `.npz` lift for physical gait integrity |
| `armature wan22` | `emit-graph` | emit validated Split-Expert Wan 2.2 A14B ComfyUI workflow JSON (dry-run) |
| `armature multimorph-mocap` | `--inspect-pmbank`, `--pack-preset`, `--rig-glb`, `--track-video`, `--synthesize`, `--audit-glb` | Gate `MULTIMORPH_MOCAP`: quadruped, serpent & winged-biped `.pmbank`, rigs, and 60 Hz IK |
