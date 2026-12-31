## Follow a motion take from source to review

The new [fixed-camera study](https://mcp-tool-shop-org.github.io/armature/#crossing) shows a walk blending into a sprint. The actor moves across a stationary causeway. Each of the 250 sprite poses comes from the animated GLB at 192 px.

- Use `armature mocap-gate prepare` to record the actor, animation, control images, prompt, seed and graph for an offline take.
- Use `armature mocap-gate compare` to identify which inputs changed before committing to a render.
- Check prop contact against an independent target, including the intervals between sampled keys. The contact check measures attachment accuracy. A human reviewer still needs to judge the grip and acting.

[Prepare a pair of takes](https://github.com/mcp-tool-shop-org/armature/blob/main/docs/mocap-takes.md) · [Inspect the crossing](https://mcp-tool-shop-org.github.io/armature/handbook/crossing/)
