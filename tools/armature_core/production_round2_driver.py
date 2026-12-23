"""Round-2 production orchestration.  Existing GLBs are replaced only after all gates pass."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib

from . import glb_rig_compiler as GRC
from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import production_round2 as P
from . import so3_flow_and_inertializer as SFI
from . import sprint86_pose_compiler as SPC


def _stance60_from_clip(clip: Mapping[str, Any]) -> dict[str, np.ndarray]:
    tel = clip["telemetry_120hz"]
    cyclic = bool(clip.get("cyclic", False))
    out = {}
    for side in ("l", "r"):
        m = np.asarray(tel[f"stance_mask_{side}"], dtype=bool)[::2]
        m = np.r_[m, m[0] if cyclic else m[-1]]
        out[side] = m
    return out


def compile_all_round2(ai_root: Path = P.AI_ROOT_DEFAULT) -> dict[str, Any]:
    """Compile, reload, and certify every Round-2 production asset before replacement."""
    ai_root = Path(ai_root)
    out_dir = ai_root / P.OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "warden": ai_root / P.WARDEN_SOURCE_REL,
        "sword": ai_root / P.SWORD_SOURCE_REL,
        "colossus": ai_root / P.COLOSSUS_SOURCE_REL,
        "arachnid": ai_root / P.ARACHNID_SOURCE_REL,
        "trajectories": ai_root / P.TRAJECTORIES_REL,
        "frozen": ai_root / P.FROZEN_TRAJECTORIES_REL,
        "bank": ai_root / P.WARDEN_BANK_REL,
    }
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        raise G.GraspError(f"Round-2 production inputs missing: {missing}",
                           {"gate": None, "andon": "GraspError", "clause": "production_input_missing",
                            "missing": missing})
    trajectories = json.loads(paths["trajectories"].read_text(encoding="utf-8"))
    frozen = json.loads(paths["frozen"].read_text(encoding="utf-8"))
    bank = P.load_warden_pmbank85_4(paths["bank"])
    report: dict[str, Any] = {"schema": "armature-round2-real-asset-certification/v1",
                              "inputs": {k: {"path": str(v), "sha256": P._sha256(v)}
                                         for k, v in paths.items()},
                              "approved_bank": {k: v for k, v in bank.items()
                                                if not k.startswith(("stand_", "walk_", "anatomical_"))}}

    warden, wm = GMB.prepare_canonical_identity_rig_glb(
        paths["warden"], target_height_m=None, add_weapon_sockets=True, compile_closed_form_grasp_hands=True)
    wcal = SPC.extract_biped_rig_calibration(warden, wm)
    if wm.get("grasp_calibration") is not None:
        wm["grasp_calibration"]["palm_contact_bind_r"] = np.array([-0.34251, 0.93245, -0.01161])
        wm["grasp_calibration"]["palm_contact_bind_l"] = np.array([+0.34136, 0.93245, -0.01767])
        wm["grasp_calibration"]["tissue_r"] = 0.0085
        wm["grasp_calibration"]["tissue_l"] = 0.0085
        wcal["grasp_calibration"] = wm["grasp_calibration"]

    # World-space root-motion progression (`in_place=False`) with unhurried 76-frame (1.25 s) fluid masculine strides!
    warden_clips = {
        "idle": SPC.generate_biped_clip_120hz(wcal, "idle", n_frames_60hz=120, in_place=False),
        "patrol_walk": SPC.generate_biped_clip_120hz(wcal, "patrol_walk", n_frames_60hz=76, in_place=False),
        "old_ankle_limp": SPC.generate_biped_clip_120hz(wcal, "old_ankle_limp", n_frames_60hz=84, in_place=False),
        "longsword_carry": SPC.generate_biped_clip_120hz(wcal, "longsword_carry", n_frames_60hz=76, in_place=False),
        "shove_recovery": SPC.generate_biped_clip_120hz(wcal, "shove_recovery", n_frames_60hz=108, in_place=False),
    }
    aligned_warden_meta = {**wm, **wcal}
    for name in ("idle", "patrol_walk", "old_ankle_limp", "shove_recovery"):
        warden_clips[name] = P.finger_neutral_and_medial_clip(warden_clips[name], aligned_warden_meta)

    # Relax upper-body/arm/wrist/5-finger skin edge stretch <= 1.425 (warm-started if prior certified GLB exists)
    gcal = wm["grasp_calibration"]
    body_mi = int(gcal["body_mesh_index"])
    pr_b0 = warden.meshes[body_mi].primitives[0]
    blob_b0 = warden.binary_blob() or b""
    V_w64 = GRC._read_accessor(warden, blob_b0, pr_b0.attributes.POSITION).astype(np.float64)
    F_w64 = GRC._read_accessor(warden, blob_b0, pr_b0.indices).reshape(-1, 3).astype(np.int64)
    J0_w = GRC._read_accessor(warden, blob_b0, pr_b0.attributes.JOINTS_0).astype(np.int64)
    W0_w = GRC._read_accessor(warden, blob_b0, pr_b0.attributes.WEIGHTS_0).astype(np.float32)
    prev_candidates = [
        out_dir / "warden_hero_sprint86_multiclip.round3.tmp.glb",
        out_dir / "warden_hero_sprint86_multiclip.round2.tmp.glb",
        out_dir / "warden_hero_sprint86_multiclip.glb",
    ]
    for prev_baked_w in prev_candidates:
        if prev_baked_w.exists():
            try:
                g_prev = pygltflib.GLTF2.load_binary(str(prev_baked_w))
                pr_p = g_prev.meshes[body_mi].primitives[0]
                bl_p = g_prev.binary_blob() or b""
                jp = GRC._read_accessor(g_prev, bl_p, pr_p.attributes.JOINTS_0).astype(np.int64)
                wp = GRC._read_accessor(g_prev, bl_p, pr_p.attributes.WEIGHTS_0).astype(np.float32)
                jn_prev = [g_prev.nodes[int(j)].name for j in g_prev.skins[0].joints]
                if jp.shape == J0_w.shape and jn_prev == list(wm["joint_names"]):
                    J0_w, W0_w = jp, wp
                    break
            except Exception:
                pass
    ibm_w = G.inverse_bind_matrices(wm["world_bind_matrices"])
    wb_w_arr = np.stack(wm["world_bind_matrices"], axis=0)
    G_pflug_upper_60 = P.build_upper_body_grasp_world(
        warden_clips["longsword_carry"]["G_world_60"], wb_w_arr, wm["joint_names"]
    )
    J0_cert, W0_cert, relax_diag = G.relax_skin_edge_stretch_top4(
        V_w64, F_w64, J0_w, W0_w, ibm_w, G_pflug_upper_60[::4], wm["joint_names"],
        target_stretch_max=1.425, max_iters=145, uv_seam_tol_m=2e-5,
    )
    GMB.overwrite_body_skin_weights_in_gltf(warden, J0_cert, W0_cert, body_mesh_index=body_mi)

    # Refresh v0x0086 .pmbank files alongside the certified Warden rig
    pm_ext_info = SPC.distill_warden_v86_extended_pmbank(wcal, out_dir / "warden_v86_extended.pmbank")
    ext_unpacked = SFI.unpack_sprint86_pmbank((out_dir / "warden_v86_extended.pmbank").read_bytes())
    (out_dir / "warden_v86_core.pmbank").write_bytes(
        SFI.pack_sprint86_pmbank(ext_unpacked["harmonic_40x17"], extended=False)
    )

    warden_temp = out_dir / "warden_hero_sprint86_multiclip.round3.tmp.glb"
    warden_anim_temp = out_dir / "warden_hero_sprint86_anims_only.round3.tmp.glb"
    warden_bake = GMB.bake_multiclip_glb(warden, warden_temp, wm["joint_node_ids"], warden_clips)
    warden_anim_bake = GMB.bake_multiclip_glb(warden, warden_anim_temp, wm["joint_node_ids"],
                                              warden_clips, strip_meshes_skeleton_only=True)

    # Load serialized Warden GLB once and run full round-trip audits on all 5 clips!
    warden_reloaded = pygltflib.GLTF2.load_binary(str(warden_temp))
    warden_geom = P.body_geometry({"gltf": warden_reloaded, "blob": warden_reloaded.binary_blob() or b""}, 2)
    warden_report: dict[str, Any] = {
        "clips": {}, "bake": warden_bake, "anims_only_bake": warden_anim_bake,
        "relax_diagnostics": relax_diag, "pmbank_v86": pm_ext_info,
    }
    warden_report["clips"]["longsword_carry"] = P.audit_longsword_serialized(
        warden_temp, paths["sword"], grasp_cal=gcal, gltf_cached=warden_reloaded, geom_cached=warden_geom
    )
    for name in ("idle", "patrol_walk", "old_ankle_limp", "shove_recovery"):
        masks = _stance60_from_clip(warden_clips[name])
        warden_report["clips"][name] = P.audit_unarmed_serialized(
            warden_temp, name, aligned_warden_meta, mesh_index=2,
            stance_masks=masks if name != "idle" else None,
            pouch_required=name in ("patrol_walk", "old_ankle_limp", "shove_recovery"),
            gltf_cached=warden_reloaded, geom_cached=warden_geom,
        )
    warden_report["pass"] = all(x["pass"] for x in warden_report["clips"].values())
    report["warden_hero"] = warden_report

    # Compile Knight sabaton/toe rig + 2.15 m Froude heavy_plate_march (`in_place=False`)!
    knight_toe_tmp = out_dir / "_knight_toe_round2_tmp.glb"
    GRC.compile_biped_boots_bracers_and_toes_glb(paths["colossus"], knight_toe_tmp)
    colossus, cm = GMB.prepare_canonical_identity_rig_glb(
        knight_toe_tmp, target_height_m=2.15, add_weapon_sockets=True, compile_closed_form_grasp_hands=False)
    if knight_toe_tmp.exists():
        knight_toe_tmp.unlink()
    ccal = SPC.extract_biped_rig_calibration(colossus, cm)
    cmeta = {**cm, **ccal}
    colossus_arch = SFI.SPRINT86_ARCHETYPE_ROSTER["colossus_plate"]
    colossus_clips = {
        "heavy_plate_march": SPC.generate_biped_clip_120hz(
            ccal, "heavy_plate_march", archetype=colossus_arch, n_frames_60hz=84, in_place=False),
        "patrol_walk": SPC.generate_biped_clip_120hz(
            ccal, "patrol_walk", archetype=colossus_arch, n_frames_60hz=78, in_place=False),
    }
    for name in colossus_clips:
        colossus_clips[name] = P.finger_neutral_and_medial_clip(
            colossus_clips[name], cmeta, gauntlet_resting_curl=True
        )
    colossus_temp = out_dir / "colossus_plate_sprint86_multiclip.round3.tmp.glb"
    colossus_bake = GMB.bake_multiclip_glb(colossus, colossus_temp, cm["joint_node_ids"], colossus_clips)
    colossus_reloaded = pygltflib.GLTF2.load_binary(str(colossus_temp))
    colossus_report: dict[str, Any] = {"bake": colossus_bake, "clips": {}}
    for name, clip in colossus_clips.items():
        colossus_report["clips"][name] = P.audit_colossus_serialized(
            colossus_temp, name, cmeta, _stance60_from_clip(clip), gltf_cached=colossus_reloaded)
    colossus_report["pass"] = all(x["pass"] for x in colossus_report["clips"].values())
    report["colossus_plate"] = colossus_report

    # Compile intact 8-leg organic physics Spider with exact y=0.000 m distal claw-tip pinning!
    arachnid, am = GMB.prepare_canonical_identity_rig_glb(
        paths["arachnid"], target_height_m=None, add_weapon_sockets=False,
        compile_closed_form_grasp_hands=False)
    ageom = P.body_geometry({"gltf": arachnid, "blob": arachnid.binary_blob() or b""}, 0)
    arachnid_clip = P.approved_arachnid_clip(frozen["arachnid_2leg_severed"], am, ageom)
    arachnid_temp = out_dir / "arachnid_8leg_sprint86_multiclip.round3.tmp.glb"
    arachnid_bake = GMB.bake_multiclip_glb(arachnid, arachnid_temp, am["joint_node_ids"],
                                           {"arachnid_tetrapod_walk": arachnid_clip})
    arachnid_report = {"bake": arachnid_bake,
                       "clip": P.audit_arachnid_serialized(arachnid_temp, arachnid_clip)}
    arachnid_report["pass"] = arachnid_report["clip"]["pass"]
    report["arachnid_8leg"] = arachnid_report

    report["all_gates_passed"] = bool(warden_report["pass"] and colossus_report["pass"]
                                      and arachnid_report["pass"])
    report_path = out_dir / "real_asset_certification_report.json"
    report_path.write_text(json.dumps(P._jsonable(report), indent=2, allow_nan=False), encoding="utf-8")
    if not report["all_gates_passed"]:
        raise G.GraspError("Round-2 real-asset certification failed; prior GLBs retained",
                           {"gate": "GRASP", "andon": "GateGrip", "clause": "real_asset_certification_failed",
                            "report": str(report_path)})

    replacements = [
        (warden_temp, out_dir / "warden_hero_sprint86_multiclip.glb"),
        (warden_anim_temp, out_dir / "warden_hero_sprint86_anims_only.glb"),
        (colossus_temp, out_dir / "colossus_plate_sprint86_multiclip.glb"),
        (arachnid_temp, out_dir / "arachnid_8leg_sprint86_multiclip.glb"),
    ]
    for temp, final in replacements:
        temp.replace(final)
    report["outputs"] = {final.name: {"path": str(final), "sha256": P._sha256(final),
                                      "bytes": final.stat().st_size} for _, final in replacements}
    report_path.write_text(json.dumps(P._jsonable(report), indent=2, allow_nan=False), encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ai-root", type=Path, default=P.AI_ROOT_DEFAULT,
                        help="workspace root containing the measured production assets")
    args = parser.parse_args(argv)
    report = compile_all_round2(args.ai_root)
    print("ROUND2_CERTIFICATION_OK " + json.dumps({
        "all_gates_passed": report["all_gates_passed"], "outputs": report["outputs"],
    }, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
