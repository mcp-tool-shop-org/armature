# Procedural AI-Mocap Pipeline — Arc 0 Baseline, Reuse Inventory & License Gate (`v0.12.0`)

This document establishes the **Arc 0** engineering contract for `armature_core.procedural` (`armature procedural`), rebaselining the procedural motion distillation architecture onto `armature v0.11.0` so that existing `SO(3)`, `CUBICSPLINE`, retargeting, `.pmbank`, and deformed-mesh clipping kernels are wrapped cleanly rather than duplicated.

## 1. Kernel Reuse Matrix (`v0.11.0` -> `v0.12.0`)

| Procedural Capability | Existing `v0.11.0` Implementation | `v0.12.0` `armature_core.procedural` Role |
|---|---|---|
| Quaternion & `SO(3)` Lie operators | `so3_flow_and_inertializer.py` (`quat_normalize`, `quat_conj_xyzw`, `quat_mul_xyzw`, `so3_exp_xyzw`, `so3_log_xyzw`) | Reused directly for geodesic mean (`Fréchet`), tangent-space lifting, and geodesic angular error metrics |
| Zero-phase `SO(3)` tangent filtering & Hampel despiking | `so3_flow_and_inertializer.py` (`zero_phase_filter_pelvis_and_upper_so3`) | Wrapped by `clean_canonical_track()` with 5-frame Hampel MAD spike excision prior to zero-phase `sosfiltfilt` |
| Soft-pelvis reach compliance & rigid 2-bone analytic leg IK | `so3_flow_and_inertializer.py` (`softplus_pelvis_compliance_chord`, `solve_rigid_2bone_analytic_ik`, `stateless_anatomical_pole_vector`) | Re-invoked both during initial track cleanup and after any `tune_procedural_spec()` mutation affecting `cadence_hz`, `stride_scale`, or `fluidity_blend_s` |
| glTF 2.0 Appendix C `CUBICSPLINE` polynomial evaluation | `glb.py` (`_sample_channel`, `read_animation`) | Shared as the single evaluation kernel for writer-reader parity testing (zero parallel cubic evaluator) |
| Physical gait sanity & multi-cycle distillation | `mocap_quality_gate.py` (`audit_soma77_mocap_quality`, `GateMocapQuality`) | Upstream gate before fitting cyclic tracks; `.pmbank` bridge calls `pack_sprint86_pmbank` / `unpack_sprint86_pmbank` (`1,584 B` `v0x0086`) |
| Deformed-mesh self-intersection & floor-penetration audit | `glb_clip_scanner.py` (`scan_glb_clips`, `GlbClipScannerError`) | Post-compile / post-tune zero-clip verification gate on injected `.glb` clips |

## 2. Component-Level Mocap Backend License Rulings

Per `docs/engineering-rules.md#licence-gate` and `docs/license-map.md`, every mocap backend, detector, body topology, and checkpoint is gated **before download and before inference** by `gate_mocap_backend_license()` (`GateProceduralMocap`, gate `PROCEDURAL`):

| Component / Route | Code License | Weights / Dataset Lineage | Ruling in `armature` | Enforcement Clause |
|---|---|---|---|---|
| **Recorded licensed clips** (`CMU`, `KinemIQ-CC0`, `100STYLE-CC-BY-4.0`, `authored_glb`) | MIT / CC0 / CC-BY-4.0 | Permissive commercial motion capture | **ALLOWED** (Arc 1 default) | Passes `gate_mocap_backend_license` with source hash & attribution receipt |
| **`Tau-J/rtmlib` `RTMW3D-x` ONNX** | Apache-2.0 | Trained on **COCO-WholeBody** (research / non-commercial only unless separate permission obtained; `rtmlib` commercial caution) | **NO — BANNED** (removed from low-VRAM / CI fallback) | Refuses with `clause: "mocap_noncommercial_training_data"` |
| **`yolox_humanart.onnx`** (GEM-X default detector) | Apache-2.0 | Trained on **IDEA Human-Art** dataset (non-commercial research only; declined clearance in `NVlabs/GEM-X#32`) | **NO — BANNED** | Refuses with `clause: "mocap_noncommercial_detector"`; bypass via known `ShotSpec` rendered 2D boxes |
| **SMPL / SMPL-X / SMPL-H & dependent lifters** (`GVHMR`, `WHAM`, `TRAM`, `4DHumans`, `FlowHMR`, `anny[smpl]`) | Mixed | Max Planck / Meshcapade non-commercial body topology or non-commercial checkpoints | **NO — BANNED** | Refuses with `clause: "mocap_banned_body_or_weights"` |
| **`naver/anny` (`rig="anny"`)** | Apache-2.0 | Base `anny` topology is Apache-2.0/CC0, but runtime helper can auto-download `noncommercial.zip` for `smplx` interop | **CONDITIONAL (offline-only)** | Requires `offline_only=True` & `block_smplx=True`; refuses online auto-download (`clause: "mocap_anny_online_download_blocked"`) |
| **`NVlabs/GEM-X` + `SOMA-X v0.3.3` (cached `ShotSpec` boxes only)** | Apache-2.0 (isolated venv subprocess) | `NVIDIA Open Model License` + `Meta SAM License` (§1.b.i/§4) & `DINOv3` lineage on `body_s240000.ckpt` / `vitpose.pth` (`NVlabs/GEM-X#32`) | **CONDITIONAL (isolated subprocess + cached boxes + multi-license receipt)** | Refuses unless `detector="shotspec_cached_boxes"` and full attribution receipt is attached (`clause: "mocap_missing_license_receipt"`) |
| **`MotionAGFormer` pretrained checkpoints** | Apache-2.0 (code) | Human3.6M pretrained weight terms unverified for commercial redistribution/use | **UNVERIFIED — treated as NO** | Refuses with `clause: "mocap_unverified_checkpoint_terms"` |

## 3. Commensurate Compression & Distortion Units

`ProceduralMotionSpec` reports separate, non-interchangeable metrics on every fit and compile operation:

1. **Frame & Channel Population:** `frame_count`, `fps`, `duration_s`, `active_joint_count`.
2. **Representation Cost (Four Separate Units):**
   - `keyframe_count`: total time-indexed knots across spline channels.
   - `gltf_triplet_float_count`: total serialized glTF `CUBICSPLINE` floats (`[in_tangent, value, out_tangent]` = `3 * D` floats per key, plus `1` timestamp float per knot).
   - `editable_scalar_float_count`: total symbolic floats in `ProceduralMotionSpec` (geodesic mean quaternions, shared cadence `f_0`, harmonic `(a_k, b_k)` pairs, Hermite knot values/slopes/times, spring `(omega_n, zeta, gain_k, x0, v0)` states).
   - `serialized_bytes`: `raw_dense_track_bytes` vs. `spec_json_bytes` + `residual_sidecar_bytes` = `total_serialized_bytes` (`byte_compression_ratio`).
3. **Reconstruction & Constraint Fidelity:**
   - `mean_geodesic_rmse_deg` and `max_geodesic_err_deg` on `SO(3)` (`2 * arccos(|q_fit . q_ref|)`), never Euclidean `R^4` component RMSE alone.
   - `heldout_block_rmse_deg` (contiguous final-block cross-validation) and `residual_acf1` (lag-1 autocorrelation of fit residuals).
   - `event_peak_attenuation_deg` and `event_timing_shift_ms` at peak angular-velocity frames.
   - Post-IK `stance_foot_skate_mm_per_frame`, `floor_penetration_mm`, `bone_length_max_err_mm`, and post-injection `glb_clip_scanner` `intersecting_tri_pairs`.
   - `ldlj` and `npss` emitted strictly under `diagnostics` (`role: "diagnostic_only"`), never used as an automatic quality approval gate.

## 4. Compensator (`NAMED_COMPENSATORS`)

`armature procedural` (`fit`, `tune`, `compile`) writes content-hashed JSON specifications (`*.proc.json`), optional compressed residual sidecars (`*.residual.npz`), injected `.glb` clips, or headless Blender `.blend` files only to caller-designated `--out` paths. Compensator: remove the generated `--out` artifact (and any sibling `.residual.npz` or `halt.json` sidecar) to restore the pre-invocation filesystem state; input donor tracks and canonical character `.glb` files are read-only (`bin_sha256` verified). Owner: the executor session.
