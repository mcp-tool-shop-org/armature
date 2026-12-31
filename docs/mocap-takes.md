# From a rough clip to an editable performance

A take is a private folder with an ordered video control, the exact text and checkpoint requested, and a ComfyUI API graph. Preparation and comparison work offline. They never start a model, upload files, spend credits or accept a performance.

## Direct the same movement twice

Start with one continuous rough animation and a fixed camera. Render depth, pose or edge controls as consecutively numbered, opaque PNGs at the intended frame rate. Use one prefix and a single folder. The first PNG corresponds to `--start-s` on the source clock. Frame N samples `start + N/fps`, counting from zero. At 16 fps, 81 frames span five seconds between first and last sample. A short clip needs a shorter sequence or a genuinely different sample rate. The tool refuses a missing or constant sequence.

In this example the same character walks to a doorway twice. Only the acting direction changes.

```sh
armature mocap-gate prepare --actor worker.glb --motion blocking.glb --clip crossing --frames control/depth --control depth --camera side-v1 --fps 16 --seed 41 --model vace-14b --prompt "Fixed side view. Full body. He walks to the doorway, glad to see a friend. He settles at the threshold." --out takes/welcome
armature mocap-gate prepare --actor worker.glb --motion blocking.glb --clip crossing --frames control/depth --control depth --camera side-v1 --fps 16 --seed 41 --model vace-14b --prompt "Fixed side view. Full body. He walks to the doorway, reluctant to enter. He settles at the threshold." --out takes/duty
armature mocap-gate compare takes/welcome takes/duty --json
```

The actor and motion may be the same file. Separate them when comparing different bodies with one motion donor. The actor file identifies the whole GLB, including any embedded animations. The camera ID should identify a fixed, saved camera setup. A changed label alone cannot establish which camera rendered the files.

| Change one input | Hold constant | Check |
| --- | --- | --- |
| Prompt | Actor, motion, controls, model, seed, shot settings | The exact positive text reaches the conditioning node. |
| Video model | Actor, motion, controls, prompt and settings | Compare `vace-1.3b` with `vace-14b` on the same sequence. A filename identifies the requested checkpoint. Verify actual weights separately before use. |
| Initial clip | Actor, prompt, model, seed and shot settings | Render a fresh sequence for each motion. A stale render invalidates this comparison. |
| Actor GLB | Same donor clip, prompt, model and settings | Render the same motion on the second body. Inspect silhouette and reach. |

`compare` verifies both input folders and reconstructs each graph before comparing. It exits successfully for a valid report. Check `paired` to see whether the recorded changes isolate one input. A different seed, control strength, camera, length, frame rate or resolution confounds a pair. The frame digests establish which images enter the graph. They cannot establish their origin. Preserve the renderer's camera and source receipt too.

## Inspect a take before inference

- `take.json` records the actor and donor digests, selected clip, clocks, camera ID, model, positive prompt, seed, control strength and frame digests. It contains private directions.
- `input/armature/<id>/` contains the actual control PNGs in temporal order. Each dimension must be divisible by 16. Use 5 to 81 frames with a count of 4n + 1. Use the control convention of the selected model. The tool does not convert a beauty pass to depth.
- `graph.json` is the API graph for an environment with the required VACE weights and ComfyUI nodes. Preserve the input subtree and JSON order. The graph saves a control preview, lossless output frames and the video. Compare the preview against the input sequence before lifting motion.
- `route.json` records Armature's graph checks. Review any unclassified components and local model availability separately. Jobs still require the normal spending, asset and distribution approvals.

This graph uses [VACE video conditioning](https://github.com/ali-vilab/VACE/blob/main/UserGuide.md). The [Wan 2.2 driver](local-wan22-and-review-desk.md) also supports workflows driven by text or an initial image. A first-frame run can test how much the model invents without seeing the rough timing.

## Bring the performance back

Use the clip's registered prop transform to check the off hand. This example uses a handle with two mounts 110 mm apart along local +Y. Replace both the offset and the illustrative tolerance with your prop's calibration. Use a single skin with shared LINEAR time keys.

```sh
armature mocap-gate contact carry.glb --clip lift --primary handle --secondary palm --offset-mm 0 110 0 --tolerance-mm 0.5 --hold 0 32 --hold 48 90 --json
```

The held key ranges are inclusive and zero-based. Omit them for continuous contact. The default samples keys and midpoints, with local rotation interpolation before world transforms. Use `--substeps 1` for keys alone or up to 8 samples per interval. On drift the command exits 2 and reports the first and worst sample in `evidence.metrics`, including source seconds, fractional key position and displacement. Unsampled instants remain untested.

Compare the rough control, generated performance, captured motion, retargeted rig and game-size sprite at the same instants. Preserve the input video separately. For a human walking capture use the SOMA77 gait audit. For a quadruped use the matching silhouette tracker and inspect paw identity and plant times. A gait audit has no authority over a held pose or a dramatic gesture.

For a held prop, `armature_core.grasp.measure_mount` takes the driving frame, a measured secondary socket, a prop-local offset in metres, sample times, a tolerance in millimetres and an optional boolean hold mask. Use the prop's authored attachment offset. Inspect the first failure, the worst displacement and the first held sample after a release. A hand resting on a tray may leave it after the tray touches the table. A hand sliding away mid-carry still matters. Separate finger contact, wrist comfort and the character's intention during visual review.
