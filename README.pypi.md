<p align="center">
  <img src="https://raw.githubusercontent.com/mcp-tool-shop-org/armature/main/docs/assets/logo-wide.png" alt="armature — you block the shot, the model shoots it" width="820">
</p>

<p align="center">
  <a href="https://pypi.org/project/armature-studio/"><img src="https://img.shields.io/pypi/v/armature-studio" alt="PyPI"></a>
  <a href="https://github.com/mcp-tool-shop-org/armature/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License"></a>
  <a href="https://mcp-tool-shop-org.github.io/armature/"><img src="https://img.shields.io/badge/docs-live-blue" alt="Docs"></a>
  <a href="https://github.com/mcp-tool-shop-org/armature"><img src="https://img.shields.io/badge/source-GitHub-181717" alt="GitHub"></a>
</p>

# armature

[Watch a walk blend into a sprint](https://mcp-tool-shop-org.github.io/armature/#crossing) · [Prepare and compare motion takes](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/mocap-takes.md)

**You block the shot. The model shoots it.**

A video model can produce motion, light and life that no renderer can. It cannot be told
*who is on screen and where they are standing*. armature supplies exactly that: a canonical
character mesh is staged and animated in headless Blender, and the render becomes a per-frame
**control sequence** the video model must obey — so AI-generated video can carry one
persistent main character whose position and pose are known every frame.

**armature is image-to-video with a GLB instead of an image.** Everything spatial is
authored, and the model paints life over it. The deliverable is footage — film, cutscenes,
character poses and movement, any shot at all. A game is one consumer of that footage, never
the boundary of the tool.

## Install

```bash
pip install armature-studio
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

## What this package is

The installable package is `armature_core` — the measured pieces of the pipeline, every one
of which imports under a plain CPython:

- **Gates that raise.** `gates`, `route_gates`, `rig_gates`, `donor_gate`, `canon`,
  `canon_census`, `measure_weights`, plus the dual-role gate/solver modules
  `mocap_quality_gate` (Gate `MOCAP_QUALITY`), `arachnid_mocap` (Gate `ARACHNID_MOCAP`),
  `multimorph_mocap` (Gate `MULTIMORPH_MOCAP`), `glb_clip_scanner` (Gate `CLIP_SCAN`),
  `pmbank_inspect` (Gate `PMBANK`), and `procedural` (Gate `PROCEDURAL`) — predicates
  that refuse a bad step *inside* the tool performing it, rather than warning beside it.
- **Framing, turnaround and shot diagnostics.** `framing`, `turnaround`, `startframe`,
  `shotdiag` — perspective and orthographic camera solves, shared-scale shot-sets, silhouette
  extent, frame-clearance checks, and camera/identity shot diagnostics.
- **Control channels.** `channels`, `openpose`, `aapose`, `landmarks`, `lift_solve`,
  `resample` — channel maths, pose conventions and motion resampling for driving a video model.
- **Rig, grasp, locomotion & baking (v0.7.0–v0.12.1).** `joints`, `binding`, `parts`,
  `posearc`, `walk`, `glb`, `external_rig`, `creature_arc`, `rig_audit`, `pose_check`,
  `grasp`, `grasp_gltf`, `glb_rig_compiler`, `gltf_multiclip_baker`,
  `so3_flow_and_inertializer`, `sprint86_pose_compiler`, `mocap_retarget`,
  `mocap_glb_retarget`, `foot_head_stabilizer`, `wan22_local_driver`, `review_desk`,
  `garment_sim`, `glb_clip_scanner`, `self_collision_ik`, `procedural`,
  `gate_smoothness_sparc_ldlj`, `gate_gait_naturalness`, `mesh_extremity_gate` (plus the dual-role mocap and
  locomotion modules listed under *Gates that raise* above).
- **Contracts, CLI and records.** `cli`, `shotspec`, `subject`, `sitelist`, `assembly`,
  `clipstats`, `clipcompare`, `pngio`, `errors`.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

## What this package is not

**The rendering scripts are not console entry points, deliberately.**
`render_turnaround.py`, `stage_render.py` and their siblings run inside **Blender's own
interpreter**:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

A console script installed on your Python could not import `bpy` and would fail on its first
line, so shipping one would be a promise the package cannot keep. Those scripts live in the
repository, where the invocation that works is the one written down.

`armature_core.blender_scene` is the single module that imports `bpy`. It is packaged, and it
resolves only under Blender — `armature check` reports it as `needs-blender` rather than as a
defect.

## The discipline this comes from

armature is an experiment repository whose product is its record: a spec before the work, a
report after, a ruling last, and the maintainer's eye as the verdict of record. Metrics are
diagnostics and gate nothing on their own. Every generation records its model, payload, seed
and control hashes, because a recipe that does not reproduce its output is not a recipe. No
non-commercially-licensed model, weight or dependency enters the pipeline — anywhere,
including experiments.

- **[Docs and handbook](https://mcp-tool-shop-org.github.io/armature/)** — guides, specs, and CLI reference.
- **[Repository and full record](https://github.com/mcp-tool-shop-org/armature)** — experiments, rendering scripts, and issue tracker.

## Requirements

Python `>=3.11,<3.15` (the interval `pyproject.toml` declares; CI runs 3.11 and 3.13, the
rig exercises 3.14) and `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy`,
and `pygltflib`. For optional bundled FFmpeg encoding (`imageio-ffmpeg==0.6.0`), install
`pip install "armature-studio[media]"`. Blender 5.x is required only for the rendering scripts in the repository,
not for this package.

## License

MIT.
