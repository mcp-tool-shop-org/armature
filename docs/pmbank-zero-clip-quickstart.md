# `.pmbank` & Zero-Clip Quickstart

End-to-end reference for inspecting CRC32-verified `.pmbank` motion banks, compiling zero-clip garment and bracer skinning, and scanning rigged GLBs for deformed triangle intersections on CPU (no `bpy`, no GPU).

See [tools.md](tools.md) for the full CLI surface, [facet-handoff.md](facet-handoff.md) for upstream asset prep, and [closed-form-two-handed-grasp.md](closed-form-two-handed-grasp.md) for the two-handed grip and wrist-band math.

## 1. `.pmbank` Binary Codec Formats

Every `.pmbank` format uses fixed little-endian framing with a trailing IEEE 802.3 `zlib.crc32` (`<I`). Files with mismatched magic, length, or CRC32 are rejected before retargeting or synthesis.

| Morphology / Track | Codec / Constant | Magic (ASCII / hex) | Exact Size | Owning Module |
|---|---|---|---|---|
| Humanoid (core) | `PMBK` `v0x0086` (`PMBK_V86_CORE_BYTES`) | `b"PMBK"` | `1,414 B` | `armature_core.so3_flow_and_inertializer` |
| Humanoid (extended, SIMD 16 B aligned) | `PMBK` `v0x0086` (`PMBK_V86_EXTENDED_BYTES`) | `b"PMBK"` | `1,584 B` (`99 x 16 B`) | `armature_core.so3_flow_and_inertializer` |
| Arachnid (8-leg) | `ARACHNID_PMBANK_v1` | `b"PMBA8V1\x00"` | `1,052 B` | `armature_core.arachnid_mocap` |
| Quadruped | `QUADRUPED_PMBANK_v1` (`morphology_id=2`) | `b"QUADB01\x00"` | `1,280 B` | `armature_core.multimorph_mocap` |
| Serpent | `SERPENT_PMBANK_v1` (`morphology_id=3`) | `b"SERPB01\x00"` | `1,184 B` | `armature_core.multimorph_mocap` |
| Winged biped | `WINGED_BIPED_PMBANK_v1` (`morphology_id=4`) | `b"WINGB01\x00"` | `1,408 B` | `armature_core.multimorph_mocap` |
| Facial (32 channels) | `FACE_PMBANK_v1` (`version=1`) | `b"FACEB01\x00"` | `1,200 B` | `facet` `tools/face_mocap_bake.py` |

Layout notes:

- **Humanoid `v0x0086` (`1,584 B`):** 16 B header (`<4sHHBBHI`), 38 B baseline (`19` float16 scalars), `1,360 B` harmonic bank (`40 x 17` float16 `K=8` Fourier coefficients), plus `170 B` of five 17-slot preset deltas (`idle`, `heavy_plate_march`, `old_ankle_injury_limp`, `scout_prowl`, `two_handed_longsword_pflug_carry`).
- **Arachnid (`1,052 B`):** 8 B magic, 6 float32 header scalars, 8 float32 duty factors (`beta_i`), 8 float32 metachronal phase offsets (`phi_i`), `28 x 17` float16 `K=8` harmonics, 4 B CRC32.
- **Quadruped / Serpent / Winged biped:** shared 24 B header (`<8sHHffI`) plus payload and trailing 4 B CRC32. Nine built-in presets are available via `armature multimorph-mocap --pack-preset <name> --out <file.pmbank>`.
- **Facial `FACEB01\x00` (`1,200 B`):** produced by sibling `facet` Stage 5 (`tools/face_mocap_bake.py`) for 32 canonical performance channels (26 muscle + 3 jaw/head + 3 gaze).

## 2. Inspect and Verify `.pmbank` Files

### Unified `armature pmbank` CLI (Wave 14)

```sh
armature pmbank inspect path/to/motion.pmbank --json
armature pmbank verify path/to/motion.pmbank
```

Failures emit a `PMBANK_HALT` JSON line with exit code `2` (or `1` on unhandled error).

### Existing Morphology-Specific CLI Verbs

```sh
# 8-leg arachnid bank (Gate ARACHNID_MOCAP)
armature arachnid inspect spider_walk.pmbank --json
armature arachnid verify spider_walk.pmbank

# Quadruped / serpent / winged-biped bank (Gate MULTIMORPH_MOCAP)
armature multimorph-mocap --inspect-pmbank jackal_trot.pmbank --json
armature multimorph-mocap --pack-preset quadruped_trot --out jackal_trot.pmbank

# Audit a raw SOMA77 .npz lift before distilling a humanoid .pmbank (Gate MOCAP_QUALITY)
armature mocap-gate check lift.npz --json
```

## 3. Zero-Clip Garment & Bracer Skinning

Two pure-CPython modules enforce collision-free skinning on rigged GLBs before animation export:

1. **Radial coat grid & Verlet drape (`armature_core.garment_sim`):**
   - `compile_radial_coat_grid` replaces thigh-bound coat flaps with an `n_chains x n_rings` radial bone grid (default `8 x 3 = 24` bones parented to `hips`, Ring 1 at `belt_y - 0.195 m` palm-strike height).
   - Transfers outer lower-coat vertices off `thigh_l` / `thigh_r` using standard glTF 2.0 `JOINTS_0` / `WEIGHTS_0` (zero extra vertex attribute bytes).
   - Steps a deterministic 120 Hz cross-linked Verlet solver with structural vertical constraints, circumferential neighbor springs, hips waist-lid sphere, thigh/shin capsules, and hand/forearm indentation capsules.
   - Optionally writes `VRMC_springBone-1.0` metadata under `extensionsUsed` (never `extensionsRequired`) for live Godot 4.4 or Three.js runtimes.

2. **Parallel-leaf arm twist & rigid bracers (`armature_core.self_collision_ik`):**
   - Appends 4 parallel-leaf arm twist joints (`upper_arm_twist_{l,r}`, `forearm_twist_{l,r}`) and locks metallic bracer/pauldron islands rigid so armor plates do not shear or candy-wrap.
   - Runs Bishop-frame coupled two-handed swivel DP, outer-shell `cKDTree` clearance audits, and `verify_grip_and_wrist_gates` (Gate `GRASP`).
   - Detailed bind-matrix, double-wall hand graph, and cylindrical phalanx math live in [closed-form-two-handed-grasp.md](closed-form-two-handed-grasp.md).

## 4. Deformed Triangle Intersection Scan (`armature clip-scan`)

`armature_core.glb_clip_scanner` evaluates Linear-Blend-Skinned (LBS) deformed triangles across every non-adjacent part partition (humanoid coats/limbs/pauldrons, 8-leg arachnids, quadrupeds, 32-joint serpents, winged bipeds) using `scipy.spatial.cKDTree` + 3D AABB pruning + vectorized Möller-Trumbore edge-triangle tests.

```sh
armature clip-scan path/to/character.glb --json
```

What the scanner checks:

- **Inner-wall filtering:** culls thin-shell Dual-Contouring inner wall faces (`<= 5.5 mm`, opposing normal) within the same part so hollow linings do not trigger false positives while trousers under a coat remain fully tested.
- **Bind-pose seam tolerances:** `coat_skirt` vs legs/arms uses a tight `10 mm` (`0.010 m`) seam mask (belt weld only); limb vs torso sockets use `45 mm` (`0.045 m`); disjoint limbs use `14 mm` (`0.014 m`).
- **Floor clearance:** flags non-foot part penetration below `-8.0 mm` (`ClipIntersectionReport.has_clipping`).
- **Halt contract:** CLI failures emit `CLIP_SCAN_HALT` with exit code `2` on input/geometry refusals or clip failures.

## 5. Typical End-to-End Check Order

1. Verify upstream GLB preflight in `facet` (see [facet-handoff.md](facet-handoff.md)).
2. Verify `.pmbank` magic, byte size, and CRC32 (`armature pmbank verify`).
3. Apply garment grid and rigid-bracer/twist compilation (`garment_sim`, `self_collision_ik`).
4. Scan every baked animation clip (`armature clip-scan character.glb --json`).
5. Review rendered MP4 dailies in the local desk (see [local-wan22-and-review-desk.md](local-wan22-and-review-desk.md)).
