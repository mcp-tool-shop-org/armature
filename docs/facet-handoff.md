# Cross-Tool Handoff: `facet` → `armature`

Practical contract for handing character, monster, and prop GLBs from [`facet`](https://github.com/mcp-tool-shop-org/facet) into `armature` for motion-bank retargeting, zero-clip garment/armor verification, and dailies review.

See [pmbank-zero-clip-quickstart.md](pmbank-zero-clip-quickstart.md) for `.pmbank` codecs and `clip-scan`, [closed-form-two-handed-grasp.md](closed-form-two-handed-grasp.md) for double-wall hand skinning math, and [tools.md](tools.md) for CLI commands.

## 1. Upstream Preflight in `facet` (`charter_preflight.py`)

Before exporting a GLB to `armature`, run `facet`'s pure-Python preflight gate (`tools/charter_preflight.py`, zero `bpy`). It validates a two-axis contract and exits non-zero with `ANDON: ...` on failure (even under `python -O`):

- **Axis 1 — structural `--archetype` (12 mutually exclusive classes):**
  - Characters & creatures: `biped_cloth`, `biped_armored`, `quadruped`, `winged_beast`, `multi_limb_exotic` (requires `--exotic-subtype`), `hero_face_hands`.
  - Props & environments: `prop`, `architecture_kit`, `environment_prop`, `foliage`, `vehicle_ship`, `wearable_modular`.
- **Axis 2 — composable modifiers:**
  - `--require-pbr`: verifies ORM `metallicRoughnessTexture` variance and `normalTexture` integrity.
  - `--material-profile <csv>`: `opaque`, `alpha_cutout`, `glass_transmissive`, `emissive`.
  - `--lod-tier {none,single,lod0_2}` with optional `--lod1` / `--lod2` GLBs.
  - `--check-face-rig` (for `hero_face_hands` / rigged faces): verifies facial rig binding metadata.

Example handoff check from the `facet` repository:

```sh
python tools/charter_preflight.py exports/warden.glb --archetype biped_armored --require-pbr
```

## 2. Dual-Contouring Double-Wall Skinning Parity

Meshes reconstructed with Dual Contouring contain opposing inner and outer thin walls (`~3–6 mm` apart). Both `facet` and `armature` enforce paired skinning so inner walls never poke through outer shells during deformation:

- **Hand & digit skinning (`armature_core.grasp`):** augments triangle edges with shell edges between disconnected components within `<= 6 mm`, assigns unified labels across paired shell groups, and enforces identical top-4 normalized `JOINTS_0` / `WEIGHTS_0` rows across paired vertices.
- **Creature geodesic skinning (`armature_core.multimorph_mocap`):** pairs back-to-back opposing normals within `<= 9 mm` using Log-Sum-Exp geodesic softmax, UV-seam welding, and Laplacian diffusion across `quadruped` (25 joints), `serpentine` (33 joints), and `winged_beast` (31 joints).
- **Rigid armor locking:** `facet`'s `tools/rigid_armor_weights.py` and `armature_core.self_collision_ik` keep metallic bracer/pauldron islands rigid so plates rotate without stretching.
- **Intersection scanner parity (`armature_core.glb_clip_scanner`):** culls opposing inner-wall faces (`<= 5.5 mm`, dot `< -0.50`) within the same part so hollow linings do not emit false-positive collisions while exterior overlaps remain flagged.

## 3. `semantic_binding_v1` Contract (Sockets, Hinges, & 478-Point Face Rigs)

`facet`'s `tools/semantic_binding.py` separates canon, surface binding, rig compilation, and performance under schema `semantic_binding_v1` (`1.0.0`) across `humanoid`, `monster`, `robot_armor`, `prop`, and `vehicle_architecture` assets.

Six binding tables ride on the asset:

| Table | Purpose | Handoff Use in `armature` |
|---|---|---|
| `points` | Named 3D landmarks `(mesh_index, primitive_index, triangle_index, barycentric_uvw)` | Anchors `mp478_000..mp478_477` facial landmarks and contact probes |
| `curves` | Ordered polylines / closed loops (`deformation_loop`, `topology_barrier`, `uv_seam_keepout`, `rigid_panel_seam`, `contact_contour`) | Marks seam keep-outs, lip/eyelid rims, and blade edges |
| `regions` | Semantic groups with policy (`soft_muscle`, `rigid_plate`, `static_prop`, `hybrid_hinge`) | Guides rigid armor locking and cloth/garment partitioning |
| `frames` | Named SE(3) attachment, grip, contact, or optical frames | Supplies weapon-grip and prop sockets consumed by `grasp` / IK solvers |
| `axes` | Revolute, prismatic, `curved_tmj`, or fixed hinge axes with limits | Constrains jaw/hinge articulation and clearance checks |
| `controls` | Named actuation channels mapping drivers to morphs or joints | Bridges facial muscle rigs and `FACE_PMBANK_v1` (`1,200 B`) tracks |

For facial performances, `facet` registers 478 landmarks via `tools/face_landmarks_478.py` (pure-Python `ai-edge-litert` multi-view orthographic Z-buffer projection, `mp478_000..mp478_477`), filters and solves 32 canonical channels with JALI coarticulation in `tools/face_mocap_bake.py`, and writes CRC32-verified `1,200 B` `FACEB01\x00` banks.

## 4. `armature` Intake & Zero-Clip Verification Checklist

Once a GLB passes `facet`'s preflight, verify it inside `armature`:

```sh
# 1. Confirm toolkit modules resolve (CPU-only; blender_scene shows needs-blender)
armature check

# 2. Verify motion bank framing, byte length, and CRC32
armature pmbank verify motion.pmbank

# 3. For quadruped/serpent/winged assets, audit deformed mesh stretch & floor clearance
armature multimorph-mocap --audit-glb creature_mocap.glb --json

# 4. Scan all baked animation clips for deformed triangle-triangle & floor clipping
armature clip-scan character_mocap.glb --json

# 5. For camera/video shots using this GLB, validate shot spec & asset SHA-256
armature spec check shot.json --g1 --asset
```

A GLB is cleared for downstream video blocking or game export only when:

1. `facet` `charter_preflight.py` passes with zero `ANDON` refusals for its archetype and modifier flags.
2. Motion bank checks exit `0` (`pmbank verify`, plus `mocap-gate check` when sourced from a SOMA77 `.npz` lift).
3. `armature clip-scan` reports zero offending triangle pairs and non-foot floor clearance `>= -8.0 mm`.
4. Rendered dailies are judged `PASS` in the local MP4 Review Desk ([local-wan22-and-review-desk.md](local-wan22-and-review-desk.md)).
