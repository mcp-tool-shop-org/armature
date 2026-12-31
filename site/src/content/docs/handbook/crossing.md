---
title: From a walk to a sprint
description: Inspect a planted foot, a change of speed and the projection into a 192 px sprite.
sidebar:
  order: 2
---

[Play The crossing](../../#crossing) · [Open the silent film at full size](../../crossing.mp4)

Follow the rear boot across one seam between the paving stones. The camera stays fixed for the entire shot. The character covers about 14.5 metres in just over eight seconds.

| Time | What to watch |
| --- | --- |
| 0–4.3 s | Track the walk against the seams. Check whether each planted boot holds its ground. |
| 4.3–5.2 s | Watch the left foot carry the change of pace. Look at when the shoulders tip forward and the rear foot lifts. |
| 5.2–8.33 s | Compare the distance between contacts. In flight, the shadow should separate from both boots. |

## Keep the stride in world space

Choose two source clips with a compatible support foot. Match the left stance before blending hips and limbs. In this shot the run was retimed to 1.30 times its original rate. The blend occupies roughly 4.49 to 5.09 seconds. This is an edited performance.

Keep a distance track beside the animation. Sample the skinned GLB at 30 poses per second from 60 Hz source keys. Draw the character in a cell around a common ground pivot, then use the distance track to place that cell in the scene. Applying the displacement to both the cell contents and its position would double the travel.

The 192 px class uses a 324 × 324 cell with a pivot at (162, 246). The spare space accommodates the stride. A fixed orthographic camera looks down at 26.565 degrees. All 250 frames use the lit GLB surface, including the face.

## Compare a video performance separately

The movie above comes directly from the animated GLB. For a video-controlled experiment, render a separate sequence of control images. Record the camera and timing alongside the actual files.

```sh
armature mocap-gate prepare --help
armature mocap-gate compare --help
armature mocap-gate contact --help
```

Keep the motion, camera and seed constant while changing the direction given to the actor. The [take guide](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/mocap-takes.md) walks through a pair of examples. Before accepting a prop pose, measure the free hand against a calibrated mount on the prop. Inspect the fingers separately.

## What made the shot

The character began as an original concept. Facet used TRELLIS.2 (MIT) for the body and costume. The finished asset includes fitted face materials and adapted MakeHuman hand geometry from MPFB2 (CC0). Armature (MIT) supplied motion tooling. The art pass used glb-to-2p5d and a custom procedural causeway. Only the rendered film and a still frame are distributed here. The coat has no cloth simulation and the open hands still need a separate contact test.

[Inspect the character in Facet](https://mcp-tool-shop-org.github.io/facet/handbook/crossing/)
