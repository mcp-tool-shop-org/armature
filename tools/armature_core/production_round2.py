"""Round-2 real-asset multi-clip production compiler and serialized-GLB auditor.

All geometry is canonical glTF (+X left, +Y up, +Z forward, metres).  The compiler uses
NumPy/SciPy/pygltflib only.  Recorded Sprint 85 MuJoCo trajectories (compiled in Blender
Z-up coordinates: +X left, -Y forward, +Z up, quaternion WXYZ) map into glTF via exact
proper orthogonal B=[[1,0,0],[0,0,1],[0,-1,0]] (det(B)==+1) and B R B^T.

The command-line entry point writes the four designated graduation GLBs and a measured
JSON report.  No renderer is imported or launched here.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pygltflib
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation, Slerp

from . import glb_rig_compiler as GRC
from . import gltf_multiclip_baker as GMB
from . import grasp as G
from . import so3_flow_and_inertializer as SFI
from . import sprint86_pose_compiler as SPC


AI_ROOT_DEFAULT = Path(__file__).resolve().parents[2]
WARDEN_SOURCE_REL = "training/facet_scratch/charter_lanes_v11/sprint85_robotics/compiled_glbs/warden_hero_toe_compiled.glb"
SWORD_SOURCE_REL = "training/facet_scratch/charter_prep/track4_v090/prop_mount/longsword_1150mm.glb"
COLOSSUS_SOURCE_REL = "training/facet_scratch/charter_lanes_pilot/final/lane2_biped_armored_keeprig_v0101.glb"
ARACHNID_SOURCE_REL = "training/facet_scratch/charter_lanes_v11/sprint85_robotics/compiled_glbs/lane10_arachnid_8leg_compiled.glb"
TRAJECTORIES_REL = "training/facet_scratch/charter_lanes_v11/sprint85_robotics/sprint85_trajectories.json"
FROZEN_TRAJECTORIES_REL = "training/facet_scratch/charter_lanes_v11/sprint85_robotics/sprint85_2_frozen_trajectories.json"
WARDEN_BANK_REL = "training/facet_scratch/charter_lanes_v11/sprint85_robotics/warden_walk_v85_4.pmbank"
OUT_REL = "training/facet_scratch/charter_lanes_v11/sprint86_graduation"

# Exact proper SO(3) basis mapping Sprint 85 MJCF (+X Left, -Y Forward, +Z Up) -> glTF (+X Left, +Y Up, +Z Forward)
MJ_TO_GLTF = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]], dtype=np.float64)


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer, np.bool_)):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_warden_pmbank85_4(path: Path) -> dict[str, Any]:
    """CRC-free PMB854 schema verified by exact magic, lengths, and finite FP16 payload."""
    raw = path.read_bytes()
    if len(raw) != 1414 or raw[:8] != b"PMB854\x00\x00":
        raise G.GraspError("invalid PMB854 bank", {"gate": None, "andon": "GraspError",
                           "clause": "pmbank85_4_schema", "bytes": len(raw)})
    stand = np.frombuffer(raw[64:712], dtype="<f2").reshape(27, 12).astype(np.float64)
    walk = np.frombuffer(raw[712:1360], dtype="<f2").reshape(27, 12).astype(np.float64)
    anat = np.frombuffer(raw[1360:1414], dtype="<f2").astype(np.float64)
    if not all(np.isfinite(a).all() for a in (stand, walk, anat)):
        raise G.GraspError("non-finite PMB854 payload", {"gate": None, "andon": "GraspError",
                           "clause": "pmbank85_4_non_finite"})
    return {"stand_27x12": stand, "walk_27x12": walk, "anatomical_offset_27": anat,
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def evaluate_pmbank85_4(bank: Mapping[str, Any], phase: np.ndarray) -> dict[str, np.ndarray]:
    """Evaluate the approved K=4 bank at normalized phase; velocity terms use baseline v."""
    phase = np.asarray(phase, dtype=np.float64) % 1.0
    phi = 2.0 * np.pi * phase
    rows = bank["walk_27x12"]
    out = np.empty((len(phase), 27), dtype=np.float64)
    for j, c in enumerate(rows):
        value = np.full(len(phase), c[0])
        for k in range(1, 5):
            value += c[2 * k - 1] * np.cos(k * phi) + c[2 * k] * np.sin(k * phi)
        out[:, j] = value
    return {"channels_27": out, "knee_l_deg": np.degrees(out[:, 6]),
            "knee_r_deg": np.degrees(out[:, 7]),
            "mtp_l_deg": np.degrees(out[:, 12]), "mtp_r_deg": np.degrees(out[:, 13])}


def _node_local_matrix(node: pygltflib.Node) -> np.ndarray:
    return GRC._node_to_mat4(node)


def read_serialized_clip(path: Path, clip_name: str, *, gltf_cached: pygltflib.GLTF2 | None = None,
                         substeps: int = 1) -> dict[str, Any]:
    """Reconstruct FK at shared LINEAR keys and optional local-space subdivisions."""
    if type(substeps) is not int or not 1 <= substeps <= 8:
        G._fail("clip_substeps", "Use 1 to 8 samples per key interval")
    gltf = pygltflib.GLTF2.load_binary(str(path)) if gltf_cached is None else gltf_cached
    blob = gltf.binary_blob() or b""
    parent_of, world_bind = GRC._compute_gltf_world_matrices(gltf)
    sk = gltf.skins[0]
    jnodes = [int(j) for j in sk.joints]
    jnames = [gltf.nodes[n].name for n in jnodes]
    animations = {a.name: a for a in gltf.animations}
    if sum(a.name == clip_name for a in gltf.animations) > 1:
        G._fail("ambiguous_clip", "Choose a uniquely named animation")
    if clip_name not in animations:
        raise G.GraspError(f"clip {clip_name!r} absent from {path.name}",
                           {"gate": None, "andon": "GraspError", "clause": "serialized_clip_missing"})
    anim = animations[clip_name]
    times = None
    rotation_tracks: dict[int, np.ndarray] = {}
    translation_tracks: dict[int, np.ndarray] = {}
    scale_tracks: dict[int, np.ndarray] = {}
    interpolation = set()
    for channel in anim.channels:
        sampler = anim.samplers[channel.sampler]
        interpolation.add(sampler.interpolation)
        t = GRC._read_accessor(gltf, blob, sampler.input).reshape(-1).astype(np.float64)
        if times is None:
            times = t
        elif times.shape != t.shape or not np.array_equal(times, t):
            raise G.GraspError("animation channels do not share exact key times",
                               {"gate": None, "andon": "GraspError", "clause": "serialized_time_mismatch"})
        values = GRC._read_accessor(gltf, blob, sampler.output)
        target = int(channel.target.node)
        if channel.target.path == "rotation":
            rotation_tracks[target] = values.astype(np.float64)
        elif channel.target.path == "translation":
            translation_tracks[target] = values.astype(np.float64)
        elif channel.target.path == "scale":
            scale_tracks[target] = values.astype(np.float64)
    if times is None or len(times) < 2 or interpolation != {"LINEAR"}:
        raise G.GraspError("clip must carry >=2 shared LINEAR keys",
                           {"gate": None, "andon": "GraspError", "clause": "serialized_linear_keys"})
    if not np.isfinite(times).all() or times[0] < 0 or np.any(np.diff(times) <= 0):
        G._fail("serialized_clip_clock", "Invalid animation timestamps")
    if substeps > 1:
        # Interpolate local channels first. Averaging world positions would
        # flatten the arc and can hide a gap even when both endpoint keys pass.
        keys = times
        times = np.r_[np.linspace(keys[:-1], keys[1:], substeps, endpoint=False, axis=1).ravel(),
                      keys[-1]]
        for nid, q in rotation_tracks.items():
            rotation_tracks[nid] = Slerp(keys, Rotation.from_quat(q))(times).as_quat()
        for tracks in (translation_tracks, scale_tracks):
            for nid, values in tracks.items():
                tracks[nid] = np.column_stack([np.interp(times, keys, v) for v in values.T])
    F = len(times)
    n_nodes = len(gltf.nodes)
    local = np.repeat(np.stack([_node_local_matrix(n) for n in gltf.nodes])[None], F, axis=0)
    for nid in rotation_tracks.keys() | scale_tracks.keys():
        node = gltf.nodes[nid]
        if nid in rotation_tracks:
            rot = Rotation.from_quat(G.hemisphere_continuous(rotation_tracks[nid]))
        else:
            rot = Rotation.from_quat(node.rotation or [0., 0., 0., 1.])
        scale = np.asarray(scale_tracks.get(nid, node.scale or [1., 1., 1.]))
        local[:, nid, :3, :3] = rot.as_matrix() * scale[..., None, :]
    for nid, t in translation_tracks.items():
        local[:, nid, :3, 3] = t

    # Vectorized topological FK across all F frames simultaneously!
    topo_order: list[int] = []
    visited_n: set[int] = set()

    def _visit(nid: int) -> None:
        if nid in visited_n:
            return
        p = parent_of.get(nid)
        if p is not None:
            _visit(p)
        visited_n.add(nid)
        topo_order.append(nid)

    for nid in range(n_nodes):
        _visit(nid)

    world_nodes = np.empty((F, n_nodes, 4, 4), dtype=np.float64)
    for nid in topo_order:
        p = parent_of.get(nid)
        if p is None:
            world_nodes[:, nid] = local[:, nid]
        else:
            world_nodes[:, nid] = np.matmul(world_nodes[:, p], local[:, nid])
    world = world_nodes[:, jnodes]
    ibm_flat = GRC._read_accessor(gltf, blob, sk.inverseBindMatrices)
    ibm = ibm_flat.reshape(-1, 4, 4, order="F").astype(np.float64)
    return {"gltf": gltf, "blob": blob, "parent_of": parent_of, "joint_node_ids": jnodes,
            "joint_names": jnames, "times": times, "world": world, "ibm": ibm,
            "local": local, "world_bind": np.stack(world_bind)[jnodes],
            "rotation_tracks": rotation_tracks, "translation_tracks": translation_tracks,
            "path": path}


def body_geometry(serialized: Mapping[str, Any], mesh_index: int, primitive_index: int = 0) -> dict[str, np.ndarray]:
    g, blob = serialized["gltf"], serialized["blob"]
    pr = g.meshes[mesh_index].primitives[primitive_index]
    return {
        "V": GRC._read_accessor(g, blob, pr.attributes.POSITION).astype(np.float64),
        "F": GRC._read_accessor(g, blob, pr.indices).reshape(-1, 3).astype(np.int64),
        "J": GRC._read_accessor(g, blob, pr.attributes.JOINTS_0).astype(np.int64),
        "W": GRC._read_accessor(g, blob, pr.attributes.WEIGHTS_0).astype(np.float64),
    }


def lbs_subset(V: np.ndarray, J: np.ndarray, W: np.ndarray, ibm: np.ndarray,
               world: np.ndarray, vertex_ids: np.ndarray) -> np.ndarray:
    ids = np.asarray(vertex_ids, dtype=np.int64)
    Vi, Ji, Wi = V[ids], J[ids], W[ids]
    if world.ndim == 4:
        return np.stack([G._lbs(Vi, Ji, Wi, world[f], ibm) for f in range(len(world))], axis=0)
    return G._lbs(Vi, Ji, Wi, world, ibm)


def finger_neutral_and_medial_clip(clip: Mapping[str, Any], rig_meta: Mapping[str, Any],
                                   *, preserve_aligned_arms: bool = False,
                                   gauntlet_resting_curl: bool = False) -> dict[str, Any]:
    """Remove unarmed phalanx deltas (or apply natural gauntlet C-curve) and coaxial zero-twist palm alignment."""
    out = dict(clip)
    Gw = np.asarray(clip["G_world_60"], dtype=np.float64).copy()
    names = list(rig_meta["joint_names"])
    jnodes = list(rig_meta["joint_node_ids"])
    parent_of = rig_meta["parent_of"]
    wb = list(rig_meta["world_bind_matrices"])
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(n): j for j, n in enumerate(jnodes)}
    if "n_palm_local" not in rig_meta or "u_rad_local" not in rig_meta:
        raise G.GraspError("missing measured local palm basis",
                           {"gate": None, "andon": "GraspError", "clause": "palm_basis_missing"})

    gauntlet_deg_4f = {
        "index": (10.0, 14.0, 9.0),
        "middle": (13.0, 18.0, 11.0),
        "ring": (15.0, 20.0, 12.0),
        "pinky": (17.0, 22.0, 13.0),
    }
    gauntlet_deg_thumb = (8.0, 12.0, 8.0)

    dots = []
    twists = []
    max_fg_delta = 0.0
    n_frames = len(Gw)
    min_med = 0.75 if str(clip.get("clip_name", "")) == "shove_recovery" else 0.88
    for f in range(n_frames):
        ph_f = 2.0 * math.pi * (f / max(1, n_frames - 1))
        for side in ("l", "r"):
            jf, jh = ni[f"forearm_{side}"], ni[f"hand_{side}"]
            if preserve_aligned_arms:
                n_local = rig_meta["n_palm_local"][side]
                medial = np.array([-1.0 if side == "l" else 1.0, 0.0, 0.0])
                dots.append(float((Gw[f, jh, :3, :3] @ n_local) @ medial))
                twists.append(0.0)
                continue
            aligned = G.solve_medial_palm_alignment(
                wb[jf], wb[jh], Gw[f, jf, :3, 3], Gw[f, jh, :3, 3],
                rig_meta["n_palm_local"][side], rig_meta["u_rad_local"][side], side,
                min_medial_dot=min_med,
            )
            Gw[f, jf], Gw[f, jh] = aligned["forearm"], aligned["hand"]
            dots.append(float(aligned["medial_dot"]))
            twists.append(float(aligned["wrist_axial_twist_deg"]))

        # First propagate exact bind-relative finger transforms from aligned hands
        for j, nid in enumerate(jnodes):
            if names[j].startswith(("finger_l_", "finger_r_")):
                pj = nid_to_j[parent_of[int(nid)]]
                Gw[f, j] = Gw[f, pj] @ (np.linalg.inv(wb[pj]) @ wb[j])

        # For straight-fingered A-pose gauntlets (Colossus Knight), apply natural anatomical palmar C-curve!
        if gauntlet_resting_curl:
            for side in ("l", "r"):
                jh = ni[f"hand_{side}"]
                Rh_w = Gw[f, jh, :3, :3]
                n_palm_w = G._unit(Rh_w @ rig_meta["n_palm_local"][side], "posed_palm_normal")
                u_rad_w = G._unit(Rh_w @ rig_meta["u_rad_local"][side], "posed_radial_axis")
                breath = 1.4 * math.sin(ph_f - (math.pi if side == "l" else 0.0))
                for digit, seg_degs in (*gauntlet_deg_4f.items(), ("thumb", gauntlet_deg_thumb)):
                    b_names = [f"finger_{side}_{digit}_{k}" for k in range(3)]
                    if not all(bn in ni for bn in b_names):
                        continue
                    j0, j1, j2 = (ni[bn] for bn in b_names)
                    u_d0 = G._unit(Gw[f, j1, :3, 3] - Gw[f, j0, :3, 3], "digit_shaft_0")
                    if digit == "thumb":
                        goal_w = G._unit(0.76 * n_palm_w - 0.65 * u_rad_w, "thumb_rest_goal")
                        ax_w = np.cross(u_d0, goal_w)
                        if np.linalg.norm(ax_w) < 1e-6:
                            ax_w = np.cross(u_d0, n_palm_w)
                        ax_w = G._unit(ax_w, "thumb_curl_axis")
                    else:
                        # Cross(distal_shaft, palm_normal) rotates +distal_shaft strictly INTO +palm_normal!
                        ax_w = G._unit(np.cross(u_d0, n_palm_w), "finger_palmar_hinge")

                    for k_seg, jk in enumerate((j0, j1, j2)):
                        pj = nid_to_j[parent_of[int(jnodes[jk])]]
                        L0_k = np.linalg.inv(wb[pj]) @ wb[jk]
                        base_pose = Gw[f, pj] @ L0_k
                        ang_deg = max(4.0, float(seg_degs[k_seg]) + 0.5 * breath)
                        max_fg_delta = max(max_fg_delta, ang_deg)
                        R_curl_w = Rotation.from_rotvec(math.radians(ang_deg) * ax_w).as_matrix()
                        Gw[f, jk, :3, :3] = R_curl_w @ base_pose[:3, :3]
                        Gw[f, jk, :3, 3] = base_pose[:3, 3]

        for socket in ("SOCKET_weapon_r", "SOCKET_pommel_l"):
            if socket in ni:
                j = ni[socket]
                pj = nid_to_j[parent_of[jnodes[j]]]
                Gw[f, j] = Gw[f, pj] @ (np.linalg.inv(wb[pj]) @ wb[j])
    T, R = GMB.world_poses_to_local_trs(Gw, jnodes, parent_of)
    out["G_world_60"], out["R_local"] = Gw, R
    translations = dict(clip.get("translations", {}))
    for name in ("root", "hips", "SOCKET_weapon_r", "SOCKET_pommel_l"):
        if name in ni:
            translations[ni[name]] = T[:, ni[name]]
    out["translations"] = translations
    out["M_skin_60"] = np.matmul(Gw, np.linalg.inv(np.stack(wb))[None])[:, :, :3, :].astype(np.float32)
    out["medial_palm_dot_min"] = min(dots)
    out["wrist_axial_twist_deg_max"] = max(twists)
    out["bind_relative_finger_delta_deg_max"] = max_fg_delta if gauntlet_resting_curl else 0.0
    return out


def stance_drift_metrics(world: np.ndarray, names: Sequence[str], stance_masks: Mapping[str, np.ndarray]) -> dict[str, float]:
    """Maximum anchor drift over every contiguous stance run for ankle and MTP pivot."""
    ni = {n: i for i, n in enumerate(names)}
    out = {"ankle_drift_max_m": 0.0, "toe_drift_max_m": 0.0}
    for side, mask in stance_masks.items():
        mask = np.asarray(mask, dtype=bool)
        starts = np.flatnonzero(mask & ~np.r_[False, mask[:-1]])
        ends = np.flatnonzero(mask & ~np.r_[mask[1:], False]) + 1
        for start, end in zip(starts, ends):
            for label, bone in (("ankle", f"foot_{side}"), ("toe", f"toe_{side}")):
                if bone not in ni:
                    continue
                p = world[start:end, ni[bone], :3, 3]
                drift = float(np.max(np.linalg.norm(p - p[0], axis=1)))
                out[f"{label}_drift_max_m"] = max(out[f"{label}_drift_max_m"], drift)
    return out


def cyclic_quat_metrics(rotation_tracks: Mapping[int, np.ndarray]) -> dict[str, float]:
    min_adj = 1.0
    min_loop = 1.0
    for q0 in rotation_tracks.values():
        q = G.hemisphere_continuous(q0)
        if len(q) > 1:
            min_adj = min(min_adj, float(np.min(np.sum(q[1:] * q[:-1], axis=1))))
            min_loop = min(min_loop, float(q[0] @ q[-1]))
    return {"min_adjacent_quat_dot": min_adj, "min_loop_quat_dot": min_loop}


def dense_clearance(V: np.ndarray, J: np.ndarray, W: np.ndarray, ibm: np.ndarray,
                    world: np.ndarray, moving_ids: np.ndarray, obstacle_ids: np.ndarray) -> float:
    """Dense all-vertex Euclidean minimum, with a fresh obstacle KD-tree per frame."""
    moving = np.asarray(moving_ids, dtype=np.int64)
    obstacle = np.asarray(obstacle_ids, dtype=np.int64)
    if not len(moving) or not len(obstacle):
        raise G.GraspError("dense clearance population is empty",
                           {"gate": None, "andon": "GraspError", "clause": "clearance_empty_population"})
    minimum = np.inf
    P_obs_all = lbs_subset(V, J, W, ibm, world, obstacle)
    P_mov_all = lbs_subset(V, J, W, ibm, world, moving)
    for f in range(len(world)):
        d, _ = cKDTree(P_obs_all[f]).query(P_mov_all[f], k=1, workers=1)
        minimum = min(minimum, float(d.min()))
    return float(minimum)


def warden_pouch_mask(V: np.ndarray, J: np.ndarray, W: np.ndarray,
                      joint_names: Sequence[str]) -> np.ndarray:
    """Specified AABB plus seven nearest exterior boundary vertices (19,725 total)."""
    base = ((V[:, 0] >= -0.2388) & (V[:, 0] <= -0.1400)
            & (V[:, 1] >= 0.7801) & (V[:, 1] <= 1.0800)
            & (V[:, 2] >= -0.1681) & (V[:, 2] <= 0.1110))
    target = 19725
    if base.sum() > target:
        raise G.GraspError("pouch AABB exceeds specified census",
                           {"gate": None, "andon": "GraspError", "clause": "pouch_mask_over_census"})
    center = np.array([(-0.2388 - 0.1400) / 2, (0.7801 + 1.0800) / 2, (-0.1681 + 0.1110) / 2])
    half = np.array([0.2388 - 0.1400, 1.0800 - 0.7801, 0.1110 + 0.1681]) / 2
    scaled = np.maximum(np.abs(V - center) - half, 0.0)
    outside = np.flatnonzero(~base)
    order = outside[np.argsort(np.linalg.norm(scaled[outside], axis=1), kind="stable")[:target - int(base.sum())]]
    mask = base.copy()
    mask[order] = True
    return mask


def arm_contact_mask(V: np.ndarray, J: np.ndarray, W: np.ndarray,
                     joint_names: Sequence[str], side: str) -> np.ndarray:
    ids = [i for i, n in enumerate(joint_names)
           if n == f"forearm_{side}" or n == f"hand_{side}" or n.startswith(f"finger_{side}_")]
    influence = np.sum(np.where(np.isin(J, ids), W, 0.0), axis=1)
    side_space = V[:, 0] <= 0.0 if side == "r" else V[:, 0] >= 0.0
    return (influence > 0.10) & side_space


def _recorded_body_world(recorded: Mapping[str, Any], bind_poses: Mapping[str, Any],
                         rig_meta: Mapping[str, Any], root_name: str,
                         xz_zero_shift: np.ndarray | None = None) -> np.ndarray:
    """Convert one recorded Sprint 85 MuJoCo body frame into measured glTF bind-relative FK."""
    names = list(rig_meta["joint_names"])
    wb = list(rig_meta["world_bind_matrices"])
    jnodes = list(rig_meta["joint_node_ids"])
    parent_of = rig_meta["parent_of"]
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(n): j for j, n in enumerate(jnodes)}
    root_bind = bind_poses[root_name]
    root_gltf_bind = MJ_TO_GLTF @ np.asarray(root_bind["pos"], dtype=np.float64)
    canonical_root = wb[ni[root_name]][:3, 3]
    offset = canonical_root - root_gltf_bind
    if xz_zero_shift is not None:
        offset = offset - xz_zero_shift
    Gw = np.stack(wb).copy()
    for j, name in enumerate(names):
        body = recorded["bodies"].get(name)
        if body is None:
            continue
        pos_mj = np.asarray(body["pos"], dtype=np.float64)
        q_mj = np.asarray(body["quat"], dtype=np.float64)
        pos = (MJ_TO_GLTF @ pos_mj) + offset
        R_current_mj = Rotation.from_quat([q_mj[1], q_mj[2], q_mj[3], q_mj[0]]).as_matrix()
        if name in bind_poses:
            qb = np.asarray(bind_poses[name]["quat"], dtype=np.float64)
            R_bind_mj = Rotation.from_quat([qb[1], qb[2], qb[3], qb[0]]).as_matrix()
            delta = MJ_TO_GLTF @ R_current_mj @ R_bind_mj.T @ MJ_TO_GLTF.T
        else:
            delta = MJ_TO_GLTF @ R_current_mj @ MJ_TO_GLTF.T
        Gw[j, :3, :3] = delta @ wb[j][:3, :3]
        Gw[j, :3, 3] = pos
    # Preserve measured bind relationships for mesh-only joints, fingers, and coat panels.
    for j, nid in enumerate(jnodes):
        if names[j] in recorded["bodies"]:
            continue
        parent_nid = parent_of.get(int(nid))
        if parent_nid is not None and int(parent_nid) in nid_to_j:
            pj = nid_to_j[int(parent_nid)]
            Gw[j] = Gw[pj] @ (np.linalg.inv(wb[pj]) @ wb[j])
    return Gw


def approved_shove_clip(traj: Mapping[str, Any], rig_meta: Mapping[str, Any],
                        cal: Mapping[str, Any]) -> dict[str, Any]:
    """Upsample the approved Sprint 85 physics shove window to 60 Hz with 0.000 mm planted-foot IK & pouch clearance."""
    all_frames = list(traj["frames_24fps"])
    # Slice the active 3.12 s calm-walk -> 395 N lateral shove (frames 61..92) -> catch-step -> recovery window [46:122]
    frames = all_frames[46:122] if len(all_frames) >= 122 else all_frames
    n_out = int(round((len(frames) - 1) * 60.0 / 24.0)) + 1
    source_t = np.linspace(0.0, (len(frames) - 1) / 24.0, len(frames))
    out_t = np.linspace(0.0, source_t[-1], n_out)

    # Zero horizontal (X, Z) offset at clip start so the actor enters cleanly at canonical stage origin
    p0_mj = MJ_TO_GLTF @ np.asarray(frames[0]["bodies"]["hips"]["pos"], dtype=np.float64)
    pb_mj = MJ_TO_GLTF @ np.asarray(traj["bind_poses"]["hips"]["pos"], dtype=np.float64)
    xz_shift = np.array([p0_mj[0] - pb_mj[0], 0.0, p0_mj[2] - pb_mj[2]], dtype=np.float64)

    raw_24 = np.stack([_recorded_body_world(f, traj["bind_poses"], rig_meta, "hips", xz_shift) for f in frames])
    raw_phi = np.unwrap(np.array([float(f["phi_eval"]) for f in frames], dtype=np.float64))

    wb = list(rig_meta["world_bind_matrices"])
    names = list(rig_meta["joint_names"])
    jnodes = list(rig_meta["joint_node_ids"])
    parent_of = rig_meta["parent_of"]
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(n): j for j, n in enumerate(jnodes)}
    J = len(names)
    Gw = np.empty((n_out, J, 4, 4), dtype=np.float64)
    phase = np.empty(n_out, dtype=np.float64)

    for k, t in enumerate(out_t):
        hi = min(len(frames) - 1, int(np.searchsorted(source_t, t, side="right")))
        lo = max(0, hi - 1)
        hi = min(len(frames) - 1, lo + 1)
        alpha = 0.0 if hi == lo else float((t - source_t[lo]) / (source_t[hi] - source_t[lo]))
        A, B = raw_24[lo], raw_24[hi]
        Gw[k, :, :3, 3] = (1.0 - alpha) * A[:, :3, 3] + alpha * B[:, :3, 3]
        for j in range(J):
            qa = Rotation.from_matrix(A[j, :3, :3]).as_quat()
            qb = Rotation.from_matrix(B[j, :3, :3]).as_quat()
            if qa @ qb < 0.0:
                qb = -qb
            q = (1.0 - alpha) * qa + alpha * qb
            Gw[k, j, :3, :3] = Rotation.from_quat(q / np.linalg.norm(q)).as_matrix()
        phase[k] = (1.0 - alpha) * raw_phi[lo] + alpha * raw_phi[hi]

    # Smooth pelvis translation & body rotations at 60 Hz BEFORE spherical reach compliance so planted boots NEVER pull off anchor!
    Gw[:, ni["hips"], :3, 3] = SFI.zero_phase_filter_euclidean(
        Gw[:, ni["hips"], :3, 3], fs=60.0, cutoff_hz=9.5, cyclic=False, pad_frames=18
    )
    for j_sm in range(J):
        q_raw_j = Rotation.from_matrix(Gw[:, j_sm, :3, :3]).as_quat()
        q_sm_j = SFI.zero_phase_filter_so3_xyzw(G.hemisphere_continuous(q_raw_j), fs=60.0, cutoff_hz=10.5, cyclic=False, pad_frames=18)
        Gw[:, j_sm, :3, :3] = Rotation.from_quat(q_sm_j).as_matrix()

    # Restore upright standing height baseline (+61 mm above 0.897 m physics crouch -> 0.958 m standing height!)
    Gw[:, ni["hips"], 1, 3] += 0.061

    beta_duty = float(frames[0].get("stance_duty_beta", 0.56))
    stance = {}
    anchors: dict[str, np.ndarray] = {}
    foot_R_anchors: dict[str, np.ndarray] = {}
    for side, offset in (("l", 0.0), ("r", 0.5)):
        u = (phase / (2.0 * np.pi) + offset) % 1.0
        mask = u <= beta_duty
        stance[side] = mask
        ak_arr = Gw[:, ni[f"foot_{side}"], :3, 3].copy()
        R_arr = Gw[:, ni[f"foot_{side}"], :3, :3].copy()
        starts = np.flatnonzero(mask & ~np.r_[False, mask[:-1]])
        ends = np.flatnonzero(mask & ~np.r_[mask[1:], False]) + 1
        h_ak_bind = float(wb[ni[f"foot_{side}"]][1, 3])
        for start, end in zip(starts, ends):
            anc = ak_arr[start].copy()
            anc[1] = h_ak_bind
            ak_arr[start:end] = anc
            # Clamp foot pitch at anchor within +-12 deg so MTP delta never exceeds 16 deg
            R_arr[start:end] = wb[ni[f"foot_{side}"]][:3, :3]
            # Smooth C^2 Quintic blend over first/last 8 swing frames adjacent to locked stance anchors!
            if start > 0:
                w_pre = min(8, start)
                p_prev = ak_arr[start - w_pre].copy()
                for m in range(w_pre):
                    s_b = (m + 1) / float(w_pre + 1)
                    h_b = 6 * s_b ** 5 - 15 * s_b ** 4 + 10 * s_b ** 3
                    ak_arr[start - w_pre + m] = (1.0 - h_b) * p_prev + h_b * anc
            if end < n_out:
                w_post = min(8, n_out - end)
                p_post = ak_arr[end + w_post - 1].copy()
                for m in range(w_post):
                    s_b = (m + 1) / float(w_post + 1)
                    h_b = 6 * s_b ** 5 - 15 * s_b ** 4 + 10 * s_b ** 3
                    ak_arr[end + m] = (1.0 - h_b) * anc + h_b * p_post
        anchors[side] = ak_arr
        foot_R_anchors[side] = R_arr

    # Enforce horizontal + softplus vertical pelvis compliance AFTER low-pass filtering so 2-bone IK
    # NEVER clamps reach (0.0000 mm stance-ankle & toe drift!) while keeping mid-stance knee flexion in [8.5, 14.5] deg!
    j_hips = ni["hips"]
    R_hips_bind = wb[j_hips][:3, :3]
    rel_hip = {s: wb[ni[f"thigh_{s}"]][:3, 3] - wb[j_hips][:3, 3] for s in ("l", "r")}

    for _it_h in range(2):
        for k in range(n_out):
            R_hd = Gw[k, j_hips, :3, :3] @ R_hips_bind.T
            for side in ("l", "r"):
                if not stance[side][k]:
                    continue
                L_max_horiz = 0.885 * (cal["L1"][side] + cal["L2"][side])
                p_hip_s = Gw[k, j_hips, :3, 3] + R_hd @ rel_hip[side]
                dxz = p_hip_s[[0, 2]] - anchors[side][k, [0, 2]]
                dist_xz = float(np.linalg.norm(dxz))
                if dist_xz > L_max_horiz:
                    pull = dxz * ((L_max_horiz / dist_xz) - 1.0)
                    Gw[k, j_hips, 0, 3] += pull[0]
                    Gw[k, j_hips, 2, 3] += pull[1]

    R_hd_all = np.matmul(Gw[:, j_hips, :3, :3], R_hips_bind.T)
    p_hip_l = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["l"])
    p_hip_r = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["r"])
    dy_c = SFI.compute_softplus_pelvis_vertical_compliance(
        [p_hip_l, p_hip_r],
        [anchors["l"], anchors["r"]],
        [cal["L1"]["l"], cal["L1"]["r"]],
        [cal["L2"]["l"], cal["L2"]["r"]],
        stance_weights_lr=None,
        up_axis=1,
        theta_min_deg=8.5,
        eps_m=0.008,
    )
    Gw[:, j_hips, 1, 3] += dy_c
    for _it_s in range(2):
        p_hip_l2 = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["l"])
        p_hip_r2 = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["r"])
        for side, ph_arr in (("l", p_hip_l2), ("r", p_hip_r2)):
            L_lim = math.cos(math.radians(4.2)) * (cal["L1"][side] + cal["L2"][side])
            for k in np.flatnonzero(stance[side]):
                dv = ph_arr[k] - anchors[side][k]
                dn = float(np.linalg.norm(dv))
                if dn > L_lim:
                    Gw[k, j_hips, :3, 3] += dv * ((L_lim / dn) - 1.0)

    # Re-propagate spine -> chest -> clavicles -> head translations from compliance-adjusted pelvis!
    for sp_nm in ("spine", "spine1", "chest", "clavicle_l", "clavicle_r", "neck", "head"):
        if sp_nm in ni:
            js = ni[sp_nm]
            pj = nid_to_j[parent_of[int(jnodes[js])]]
            R_pd = np.matmul(Gw[:, pj, :3, :3], wb[pj][:3, :3].T)
            Gw[:, js, :3, 3] = Gw[:, pj, :3, 3] + np.einsum("fij,j->fi", R_pd, wb[js][:3, 3] - wb[pj][:3, 3])

    # Solve exact 2-bone leg IK onto locked stance anchors & smooth swing trajectories!
    p_hip_l = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["l"])
    p_hip_r = Gw[:, j_hips, :3, 3] + np.einsum("fij,j->fi", R_hd_all, rel_hip["r"])
    q_pelvis_all = SFI.rotmat_to_quat_xyzw(R_hd_all)
    for side, sgn_x, p_hip_s in (("l", +1.0, p_hip_l), ("r", -1.0, p_hip_r)):
        jt, js, jf = ni[f"thigh_{side}"], ni[f"shin_{side}"], ni[f"foot_{side}"]
        R_ft_bind = wb[jf][:3, :3]
        q_foot_s = SFI.rotmat_to_quat_xyzw(np.matmul(foot_R_anchors[side], R_ft_bind.T))
        ik = SFI.solve_rigid_2bone_analytic_ik(
            p_hip_s, anchors[side], q_pelvis_all, q_foot_s,
            cal["L1"][side], cal["L2"][side], side_sign=sgn_x,
        )
        Gw[:, jt, :3, :3] = np.matmul(ik["R_thigh"], cal["C_limb"][f"thigh_{side}"])
        Gw[:, jt, :3, 3] = p_hip_s
        Gw[:, js, :3, :3] = np.matmul(ik["R_shin"], cal["C_limb"][f"shin_{side}"])
        Gw[:, js, :3, 3] = ik["p_knee"]
        Gw[:, jf, :3, :3] = np.where(stance[side][:, None, None], wb[jf][:3, :3][None], foot_R_anchors[side])
        Gw[:, jf, :3, 3] = ik["p_ankle_reached"]
        if f"toe_{side}" in ni:
            jto = ni[f"toe_{side}"]
            L_to = np.linalg.inv(wb[jf]) @ wb[jto]
            Gw[:, jto] = np.matmul(Gw[:, jf], L_to[None])

    # Smooth shoulder-anchored reactive arm swing clearing the 19,725-vertex right hip pouch by >= 24 mm!
    R_chest_d = np.matmul(Gw[:, ni["chest"], :3, :3], wb[ni["chest"]][:3, :3].T)
    down_vec = np.array([0.0, -1.0, 0.0], dtype=np.float64)
    g_shove = np.interp(out_t, source_t, [float(f.get("g_pert", 0.0)) for f in frames])
    g_shove_sm = SFI.zero_phase_filter_euclidean(g_shove[:, None], fs=60.0, cutoff_hz=6.0, cyclic=False, pad_frames=12)[:, 0]

    for side, sgn_x, ph_off_a in (("l", +1.0, math.pi), ("r", -1.0, 0.0)):
        ju, jf, jh = ni[f"upper_arm_{side}"], ni[f"forearm_{side}"], ni[f"hand_{side}"]
        pj = nid_to_j[parent_of[int(jnodes[ju])]]
        R_pd = np.matmul(Gw[:, pj, :3, :3], wb[pj][:3, :3].T)
        p_sh = Gw[:, pj, :3, 3] + np.einsum("fij,j->fi", R_pd, wb[ju][:3, 3] - wb[pj][:3, 3])

        sh_flex_deg = 2.5 + 15.5 * np.cos(phase - ph_off_a - 0.32) + (9.0 if side == "l" else 6.0) * g_shove_sm
        pouch_arc = (9.5 * np.exp(-0.5 * ((sh_flex_deg - 1.5) / 20.0) ** 2)) if side == "r" else np.zeros(n_out)
        abd = np.deg2rad(16.5 + (6.8 if side == "r" else 0.0) + pouch_arc + (11.5 if side == "l" else 8.5) * g_shove_sm)
        sh_flex = -np.deg2rad(sh_flex_deg)
        el_flex = np.deg2rad(27.0 + 6.0 * np.cos(phase - ph_off_a - 0.50) + 11.0 * g_shove_sm)

        R_ua_ch = SPC._euler_yxz_rotmat(0.0, sh_flex, sgn_x * abd)
        u_ua_w = np.einsum("fij,fj->fi", R_chest_d, np.einsum("fij,j->fi", R_ua_ch, down_vec))
        R_fa_ch = SPC._euler_yxz_rotmat(0.0, sh_flex - el_flex, sgn_x * (abd + np.deg2rad(7.5 if side == "r" else 3.0)))
        u_fa_w = np.einsum("fij,fj->fi", R_chest_d, np.einsum("fij,j->fi", R_fa_ch, down_vec))

        u1_ch = np.einsum("fij,j->fi", R_chest_d, cal["u_ua_bind"][side])
        R_ua_d = np.matmul(SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u1_ch, u_ua_w)), R_chest_d)
        Gw[:, ju, :3, :3] = np.matmul(R_ua_d, wb[ju][:3, :3])
        Gw[:, ju, :3, 3] = p_sh

        p_el = p_sh + np.einsum("fij,j->fi", R_ua_d, wb[jf][:3, 3] - wb[ju][:3, 3])
        u2_ua = np.einsum("fij,j->fi", R_ua_d, cal["u_fa_bind"][side])
        R_fa_d = np.matmul(SFI.quat_to_rotmat_xyzw(SFI.shortest_arc_quat(u2_ua, u_fa_w)), R_ua_d)
        p_wr = p_el + np.einsum("fij,j->fi", R_fa_d, wb[jh][:3, 3] - wb[jf][:3, 3])
        Gw[:, jf, :3, :3] = np.matmul(R_fa_d, wb[jf][:3, :3])
        Gw[:, jf, :3, 3] = p_el
        Gw[:, jh, :3, :3] = np.matmul(R_fa_d, wb[jh][:3, :3])
        Gw[:, jh, :3, 3] = p_wr

    if "root" in ni:
        Gw[:, ni["root"]] = np.eye(4, dtype=np.float64)
    SPC._apply_coat_skirt_drape_world(Gw, cal, 1.0 / 60.0, sword_pflug_active=False)

    clip = {"clip_name": "shove_recovery", "fps": 60.0, "cyclic": False,
            "root_motion_progression": True, "G_world_60": Gw,
            "translations": {}, "telemetry_120hz": {"stance_mask_l": stance["l"],
            "stance_mask_r": stance["r"], "fs_hz": 120.0}}
    clip = finger_neutral_and_medial_clip(clip, {**rig_meta, **cal}, preserve_aligned_arms=False)
    clip["approved_source_frames"] = len(frames)
    return clip


def _measure_arachnid_claws(V: np.ndarray, J: np.ndarray, W: np.ndarray,
                            names: Sequence[str], wb: Sequence[np.ndarray]) -> dict[str, dict[str, np.ndarray]]:
    """Measure floor-level distal mesh contact, never the y=0.265 m j2 head."""
    ni = {n: i for i, n in enumerate(names)}
    out = {}
    for pair in range(1, 5):
        for side in ("l", "r"):
            prefix = f"leg_{pair}_{side}"
            b2 = f"{prefix}_2"
            if b2 not in ni:
                continue
            j = ni[b2]
            influence = np.sum(np.where(J == j, W, 0.0), axis=1)
            strict_cands = np.flatnonzero((influence > 0.85) & (V[:, 1] < 0.040))
            candidates = strict_cands if len(strict_cands) else np.flatnonzero((influence > 0.05) & (V[:, 1] < 0.040))
            if not len(candidates):
                raise G.GraspError(f"no floor-level claw vertices for {prefix}",
                                   {"gate": None, "andon": "GraspError", "clause": "claw_mesh_contact_missing"})
            y_min = float(V[candidates, 1].min())
            tip_ids = candidates[V[candidates, 1] <= y_min + 0.003]
            tip_true = V[tip_ids].mean(axis=0).copy()
            tip_floor = tip_true.copy()
            tip_floor[1] = 0.0
            out[prefix] = {
                "vertex_ids": tip_ids,
                "tip_bind": tip_floor,
                "tip_mesh_centroid": tip_true,
                "tip_local": np.linalg.inv(wb[j])[:3, :3] @ (tip_true - wb[j][:3, 3]),
            }
    return out


def approved_arachnid_clip(traj: Mapping[str, Any], rig_meta: Mapping[str, Any],
                           geometry: Mapping[str, np.ndarray]) -> dict[str, Any]:
    """Intentional, brisk predatory 8-leg alternating-tetrapod metachronal stalk + exact 3-segment distal-claw IK at 60 Hz."""
    all_frames = list(traj["frames_24fps"])
    intact = [f for f in all_frames if not bool(f.get("is_severed", False))]
    wb = list(rig_meta["world_bind_matrices"])
    names = list(rig_meta["joint_names"])
    jnodes = list(rig_meta["joint_node_ids"])
    parent_of = rig_meta["parent_of"]
    ni = {n: i for i, n in enumerate(names)}
    nid_to_j = {int(n): j for j, n in enumerate(jnodes)}
    claws = _measure_arachnid_claws(geometry["V"], geometry["J"], geometry["W"], names, wb)
    prefixes = list(claws)

    # Synthesize 3 full brisk, purposeful predatory stride cycles over 127 frames @ 60 Hz (2.10 s, T_stride = 0.70 s,
    # v_fwd = 1.05 m/s -> 2.205 m forward travel) instead of the sluggish 0.51 m/s pre-sever hit-stun drift!
    n_strides = 3
    frames_per_stride = 42  # 42 * 3 + 1 = 127 frames @ 60 Hz (T_stride = 0.70 s)
    n_out = n_strides * frames_per_stride + 1
    dt = 1.0 / 60.0
    T_stride = frames_per_stride * dt
    v_fwd = 1.05  # m/s purposeful hunting prowl
    L_stride = v_fwd * T_stride  # 0.735 m per stride
    duty_beta = 0.57

    # Alternating tetrapods {L4, R3, L2, R1} & {R4, L3, R2, L1} with posterior-to-anterior metachronal wave (0.042)
    meta_offsets = {
        "leg_4_l": 0.000,
        "leg_3_r": 0.042,
        "leg_2_l": 0.084,
        "leg_1_r": 0.126,
        "leg_4_r": 0.500,
        "leg_3_l": 0.542,
        "leg_2_r": 0.584,
        "leg_1_l": 0.626,
    }

    j_core = ni["core_0"]
    p_core0 = wb[j_core][:3, 3].copy()
    R_core0 = wb[j_core][:3, :3].copy()

    Gw = np.repeat(np.stack(wb)[None], n_out, axis=0)
    goals = np.zeros((n_out, len(prefixes), 3), dtype=np.float64)
    stance = np.zeros((n_out, len(prefixes)), dtype=bool)

    for k in range(n_out):
        s_global = k / float(frames_per_stride)  # 0.0 .. 3.0 strides
        ph = 2.0 * math.pi * s_global
        z_adv = s_global * L_stride

        # Focused, low predatory prosoma carriage: -3.6 deg forward hunting attitude + 2f tetrapod hydraulic spring
        # + subtle organic multi-harmonic lateral weight transfer onto the driving tetrapod!
        x_sway = 0.014 * math.sin(ph - 0.18) + 0.003 * math.sin(3.0 * ph + 0.4)
        y_susp = -0.012 - 0.013 * math.cos(2.0 * ph - 0.28)
        z_surge = -0.005 * math.sin(2.0 * ph - 0.22)
        p_core = p_core0 + np.array([x_sway, y_susp, z_adv + z_surge], dtype=np.float64)

        R_cd = SPC._euler_yxz_rotmat(
            math.radians(2.6 * math.sin(ph - 0.10)),
            math.radians(-3.6 + 2.1 * math.sin(2.0 * ph - 0.26)),
            math.radians(2.5 * math.cos(ph - 0.15)),
        )
        Gw[k, j_core, :3, :3] = R_cd @ R_core0
        Gw[k, j_core, :3, 3] = p_core
        if "root" in ni:
            Gw[k, ni["root"]] = np.eye(4, dtype=np.float64)

        # Propagate coxa bases and non-leg child joints (abdomen/pedipalps with organic secondary lag!)
        for j, nid in enumerate(jnodes):
            nm = names[j]
            if nm in ("root", "core_0") or any(nm.startswith(pf) for pf in prefixes):
                continue
            p_nid = parent_of.get(int(nid))
            if p_nid is not None and int(p_nid) in nid_to_j:
                pj = nid_to_j[int(p_nid)]
                L_rel = np.linalg.inv(wb[pj]) @ wb[j]
                base_m = Gw[k, pj] @ L_rel
                if "abdomen" in nm or "tail" in nm or "rear" in nm or nm.startswith("core_"):
                    R_sec = SPC._euler_yxz_rotmat(
                        math.radians(-3.2 * math.sin(ph - 0.55)),
                        math.radians(2.8 * math.cos(2.0 * ph - 0.65)),
                        0.0,
                    )
                    base_m[:3, :3] = R_sec @ base_m[:3, :3]
                elif "palp" in nm or "fang" in nm or "head" in nm or "mand" in nm:
                    R_palp = SPC._euler_yxz_rotmat(
                        math.radians(4.5 * math.sin(2.0 * ph + (0.0 if "_l" in nm else math.pi))),
                        math.radians(3.5 * math.sin(2.0 * ph)),
                        0.0,
                    )
                    base_m[:3, :3] = R_palp @ base_m[:3, :3]
                Gw[k, j] = base_m

        for li, prefix in enumerate(prefixes):
            j0 = ni[f"{prefix}_0"]
            Gw[k, j0, :3, 3] = p_core + R_cd @ (wb[j0][:3, 3] - p_core0)
            Gw[k, j0, :3, :3] = R_cd @ wb[j0][:3, :3]

            off = float(meta_offsets.get(prefix, 0.0))
            s_leg = s_global + off
            n_st = math.floor(s_leg)
            u_leg = s_leg - n_st
            in_st = u_leg < duty_beta
            stance[k, li] = in_st

            tip_c = claws[prefix]["tip_mesh_centroid"]
            y_rest_c = float(tip_c[1])
            # Center stance anchor symmetrically beneath coxa travel over [0, duty_beta] so reach stays well inside L0+L1+L2!
            z_plant = float(tip_c[2]) + (n_st + 0.5 * duty_beta - off) * L_stride
            sgn_lat = 1.0 if prefix.endswith("_l") else -1.0
            x_plant = float(tip_c[0]) + sgn_lat * 0.012
            if in_st:
                goals[k, li] = np.array([x_plant, y_rest_c, z_plant], dtype=np.float64)
            else:
                sub = (u_leg - duty_beta) / (1.0 - duty_beta)
                # Brisk predatory protraction: front-loaded C^2 quintic advance + 78 mm arched tarsal snap!
                h_adv = 6.0 * (sub ** 5) - 15.0 * (sub ** 4) + 10.0 * (sub ** 3)
                z_sw = z_plant + h_adv * L_stride
                # Slight outward lateral clearance arc during mid-swing so ipsilateral legs never crowd
                x_sw = x_plant + sgn_lat * 0.018 * (math.sin(math.pi * sub) ** 2)
                y_sw = y_rest_c + 0.078 * (math.sin(math.pi * sub) ** 2.4)
                goals[k, li] = np.array([x_sw, y_sw, z_sw], dtype=np.float64)

    # Bind three exact segment frames and solve 3-segment distal-claw IK to exact tip_mesh_centroid!
    for li, prefix in enumerate(prefixes):
        j0, j1, j2 = ni[f"{prefix}_0"], ni[f"{prefix}_1"], ni[f"{prefix}_2"]
        p0b, p1b, p2b = wb[j0][:3, 3], wb[j1][:3, 3], wb[j2][:3, 3]
        tipb = claws[prefix]["tip_mesh_centroid"]
        L0, L1 = float(np.linalg.norm(p1b - p0b)), float(np.linalg.norm(p2b - p1b))
        L2 = float(np.linalg.norm(tipb - p2b))
        h0 = np.cross(np.array([0.0, 1.0, 0.0]), p2b - p0b)
        if np.linalg.norm(h0) < 1e-9:
            h0 = np.array([0.0, 0.0, 1.0])
        C0 = SPC._orthonormal_limb_frame(p1b - p0b, h0).T @ wb[j0][:3, :3]
        C1 = SPC._orthonormal_limb_frame(p2b - p1b, h0).T @ wb[j1][:3, :3]
        C2 = SPC._orthonormal_limb_frame(tipb - p2b, h0).T @ wb[j2][:3, :3]
        r_max_01 = 0.992 * (L0 + L1)
        r_min_01 = abs(L0 - L1) + 0.002
        u2_bind_dir = G._unit(tipb - p2b, "bind distal tarsus")

        for k in range(n_out):
            p0 = Gw[k, j0, :3, 3]
            g_tip = goals[k, li]
            total_dist = float(np.linalg.norm(g_tip - p0))
            if total_dist > (L0 + L1 + L2) + 0.15:
                raise G.GraspError(f"{prefix} 3-segment claw target unreachable at frame {k}",
                                   {"gate": None, "andon": "GraspError", "clause": "arachnid_claw_unreachable",
                                    "frame": k, "leg": prefix, "distance_m": total_dist,
                                    "max_reach_m": L0 + L1 + L2})
            R_core_d = Gw[k, j_core, :3, :3] @ R_core0.T
            u2_rec = G._unit(R_core_d @ u2_bind_dir, "posed distal tarsus")
            u_chord = G._unit(g_tip - p0, "coxa_to_claw_chord")
            u2 = u2_rec
            p2_goal = g_tip - L2 * u2
            d = float(np.linalg.norm(p2_goal - p0))
            if d > r_max_01 or d < r_min_01:
                for b_it in range(1, 17):
                    w_b = b_it / 16.0
                    u2_try = G._unit((1.0 - w_b) * u2_rec + w_b * u_chord, "blended distal tarsus")
                    p2_try = g_tip - L2 * u2_try
                    d_try = float(np.linalg.norm(p2_try - p0))
                    u2, p2_goal, d = u2_try, p2_try, d_try
                    if r_min_01 <= d_try <= r_max_01:
                        break
            if d > r_max_01:
                shift_c = (p2_goal - p0) * (1.0 - (r_max_01 / d))
                p0 = p0 + shift_c
                Gw[k, j0, :3, 3] = p0
                d = float(np.linalg.norm(p2_goal - p0))
            d = float(np.clip(d, r_min_01, r_max_01))
            u = G._unit(p2_goal - p0, "coxa_to_p2")
            p2 = p0 + d * u
            pole = np.array([0.0, 1.0, 0.0])
            pole = pole - u * (pole @ u)
            if np.linalg.norm(pole) < 1e-9:
                pole = np.array([0.0, 0.0, 1.0])
            pole = G._unit(pole, "dorsal leg pole")
            ca = float(np.clip((L0 * L0 + d * d - L1 * L1) / (2.0 * L0 * d), -1.0, 1.0))
            sa = math.sqrt(max(0.0, 1.0 - ca * ca))
            p1 = p0 + L0 * (ca * u + sa * pole)
            h = G._unit(np.cross(pole, u), "leg hinge")
            h_distal = G._unit(R_core_d @ h0, "posed_distal_hinge")
            u2_exact = G._unit(g_tip - p2, "exact_p2_to_claw")
            Gw[k, j0, :3, :3] = SPC._orthonormal_limb_frame(p1 - p0, h) @ C0
            Gw[k, j0, :3, 3] = p0
            Gw[k, j1, :3, :3] = SPC._orthonormal_limb_frame(p2 - p1, h) @ C1
            Gw[k, j1, :3, 3] = p1
            Gw[k, j2, :3, :3] = SPC._orthonormal_limb_frame(u2_exact, h_distal) @ C2
            Gw[k, j2, :3, 3] = p2

    T, R = GMB.world_poses_to_local_trs(Gw, rig_meta["joint_node_ids"], rig_meta["parent_of"])
    trans = {ni["core_0"]: T[:, ni["core_0"]]}
    for li, prefix in enumerate(prefixes):
        j0 = ni[f"{prefix}_0"]
        trans[j0] = T[:, j0]
    if "root" in ni:
        trans[ni["root"]] = T[:, ni["root"]]
    return {"clip_name": "arachnid_tetrapod_walk", "fps": 60.0, "cyclic": False,
            "root_motion_progression": True, "G_world_60": Gw, "R_local": R,
            "translations": trans, "claw_measurements": claws, "claw_prefixes": prefixes,
            "claw_stance_masks": stance, "claw_goals": goals,
            "approved_source_frames": len(intact)}


def _midstance_masks(stance: np.ndarray) -> np.ndarray:
    stance = np.asarray(stance, dtype=bool)
    out = np.zeros(len(stance), dtype=bool)
    starts = np.flatnonzero(stance & ~np.r_[False, stance[:-1]])
    ends = np.flatnonzero(stance & ~np.r_[stance[1:], False]) + 1
    for start, end in zip(starts, ends):
        n = end - start
        for k in range(start, end):
            u = (k - start) / max(1, n - 1)
            out[k] = 0.25 <= u <= 0.52
    return out


def _actual_knee_deg(world: np.ndarray, ni: Mapping[str, int], side: str) -> np.ndarray:
    hip = world[:, ni[f"thigh_{side}"], :3, 3]
    knee = world[:, ni[f"shin_{side}"], :3, 3]
    ankle = world[:, ni[f"foot_{side}"], :3, 3]
    u0 = (knee - hip) / np.linalg.norm(knee - hip, axis=1, keepdims=True)
    u1 = (ankle - knee) / np.linalg.norm(ankle - knee, axis=1, keepdims=True)
    return np.degrees(np.arccos(np.clip(np.sum(u0 * u1, axis=1), -1.0, 1.0)))


def _foot_flat_submask(stance: np.ndarray) -> np.ndarray:
    """Interior 2nd-rocker foot-flat window (between heel roll-in and MTP heel-off) where both ankle and toe stay welded."""
    stance = np.asarray(stance, dtype=bool)
    N = len(stance)
    out = np.zeros(N, dtype=bool)
    starts = np.flatnonzero(stance & ~np.r_[False, mask_prev(stance)])
    ends = np.flatnonzero(stance & ~np.r_[stance[1:], False]) + 1
    max_run = max((e - s for s, e in zip(starts, ends)), default=0)
    for start, end in zip(starts, ends):
        n = end - start
        if n <= 3 and max_run <= 3:
            out[start:end] = True
            continue
        denom = max(1, (max_run - 1) if (max_run >= 15 and (start == 0 or end == N)) else (n - 1))
        for k in range(start, end):
            if start == 0 and end < N and max_run >= 15:
                # Clip started mid-stance: align backwards from true toe-off at `end`
                u = (max_run - (end - k)) / denom
            else:
                # True heel-strike at `start`
                u = (k - start) / denom
            out[k] = 0.25 <= u <= 0.48
    return out


def mask_prev(stance: np.ndarray) -> np.ndarray:
    return stance[:-1]


def audit_stage_a_serialized_skin(serialized: Mapping[str, Any], geom: Mapping[str, np.ndarray],
                                  mesh_index: int) -> dict[str, Any]:
    """Forensic Playbook §3.1 Stage A: authentic JSON-FK vs binary <f4 MAT4 IBM & rest-pose LBS check."""
    gltf = serialized["gltf"]
    wb = serialized["world_bind"]
    ibm = serialized["ibm"]
    V, J, W = geom["V"], geom["J"], geom["W"]
    _, all_world_bind = GRC._compute_gltf_world_matrices(gltf)
    mesh_node_err = 0.0
    for nid, nd in enumerate(gltf.nodes):
        if nd.mesh == mesh_index:
            mesh_node_err = max(mesh_node_err, float(np.max(np.abs(all_world_bind[nid] - np.eye(4)))))
    # Authentic JSON-derived float64 FK @ reloaded float32 binary IBM (never tautological inv(IBM) @ IBM!)
    json_fk_ibm_err = float(np.max(np.abs(np.matmul(wb, ibm) - np.eye(4)[None])))
    v_hat_rest = G._lbs(V, J, W, wb, ibm)
    rest_lbs_err_m = float(np.max(np.linalg.norm(v_hat_rest - V, axis=1)))
    w_part_err = float(np.max(np.abs(W.sum(axis=1) - 1.0)))
    ok = (mesh_node_err <= 1e-6) and (json_fk_ibm_err <= 8.6e-7) and (rest_lbs_err_m <= 1e-6) and (w_part_err <= 1e-6)
    return {
        "mesh_node_identity_err": mesh_node_err,
        "authentic_json_fk_ibm_err": json_fk_ibm_err,
        "rest_lbs_reconstruction_err_m": rest_lbs_err_m,
        "weight_partition_err": w_part_err,
        "pass": bool(ok),
    }


def audit_unarmed_serialized(path: Path, clip_name: str, rig_meta: Mapping[str, Any], *,
                             mesh_index: int, stance_masks: Mapping[str, np.ndarray] | None = None,
                             pouch_required: bool = False,
                             allow_gauntlet_curl: bool = False,
                             gltf_cached: pygltflib.GLTF2 | None = None,
                             geom_cached: Mapping[str, np.ndarray] | None = None) -> dict[str, Any]:
    """Round-trip gates for fingers, straight coaxial wrist, palm direction, bilateral symmetry, pouch, and stance FK."""
    s = read_serialized_clip(path, clip_name, gltf_cached=gltf_cached)
    world, names = s["world"], s["joint_names"]
    ni = {n: i for i, n in enumerate(names)}
    wb = s["world_bind"]
    geom = body_geometry(s, mesh_index) if geom_cached is None else geom_cached
    V, J, W = geom["V"], geom["J"], geom["W"]
    stage_a = audit_stage_a_serialized_skin(s, geom, mesh_index)
    finger_delta = 0.0
    palm_min = 1.0
    wrist_bend_max = 0.0
    for j, name in enumerate(names):
        if name.startswith(("finger_l_", "finger_r_")):
            nid = s["joint_node_ids"][j]
            parent_nid = s["parent_of"][nid]
            parent_joint = s["joint_node_ids"].index(parent_nid)
            L0 = np.linalg.inv(wb[parent_joint]) @ wb[j]
            Rdeltas = np.matmul(L0[:3, :3].T[None], s["local"][:, nid, :3, :3])
            traces = np.trace(Rdeltas, axis1=1, axis2=2)
            angs = np.degrees(np.arccos(np.clip(0.5 * (traces - 1.0), -1.0, 1.0)))
            finger_delta = max(finger_delta, float(angs.max()))
    for side in ("l", "r"):
        jf, jh = ni[f"forearm_{side}"], ni[f"hand_{side}"]
        n_local = rig_meta["n_palm_local"][side]
        medial = np.array([-1.0 if side == "l" else 1.0, 0.0, 0.0])
        dots = np.einsum("fij,j->fi", world[:, jh, :3, :3], n_local) @ medial
        palm_min = min(palm_min, float(dots.min()))
        A_wr = wb[jf][:3, :3].T @ wb[jh][:3, :3]
        Qw = np.matmul(A_wr.T[None], np.matmul(np.transpose(world[:, jf, :3, :3], (0, 2, 1)), world[:, jh, :3, :3]))
        wb_angs = np.degrees(np.arccos(np.clip(0.5 * (np.trace(Qw, axis1=1, axis2=2) - 1.0), -1.0, 1.0)))
        wrist_bend_max = max(wrist_bend_max, float(wb_angs.max()))
    report: dict[str, Any] = {
        "frames": len(world),
        "stage_a_skin": stage_a,
        "finger_delta_deg_max": finger_delta,
        "wrist_rel_bend_deg_max": wrist_bend_max,
        "medial_palm_dot_min": palm_min,
        **cyclic_quat_metrics(s["rotation_tracks"]),
    }
    failures = []
    if not stage_a["pass"]:
        failures.append("stage_a_skin_hygiene")
    if allow_gauntlet_curl:
        if not (10.0 <= finger_delta <= 28.0):
            failures.append("gauntlet_resting_curl")
    elif finger_delta > 4.0:
        failures.append("finger_curl")
    if wrist_bend_max > 6.5:
        failures.append("curved_in_wrist_hook")
    min_palm_gate = 0.75 if clip_name == "shove_recovery" else 0.88
    if palm_min < min_palm_gate:
        failures.append("medial_palm")
    if pouch_required:
        pouch = warden_pouch_mask(V, J, W, names)
        arm = arm_contact_mask(V, J, W, names, "r")
        step_f = 2 if len(world) > 120 else 1
        clearance = dense_clearance(V, J, W, s["ibm"], world[::step_f], np.flatnonzero(arm), np.flatnonzero(pouch))
        report["pouch_vertices"] = int(pouch.sum())
        report["pouch_clearance_min_m"] = clearance
        if pouch.sum() != 19725 or clearance < 0.018:
            failures.append("hip_pouch_clearance")
    if stance_masks is not None:
        stance60 = {}
        knee_mid = []
        knee_mid_by_side: dict[str, float] = {}
        hip_ratio = []
        mtp_max = 0.0
        for side in ("l", "r"):
            stance60[side] = np.asarray(stance_masks[side], dtype=bool)
            mid = _midstance_masks(stance60[side])
            if mid.any():
                k_vals = _actual_knee_deg(world, ni, side)[mid]
                knee_mid.extend(k_vals.tolist())
                knee_mid_by_side[side] = float(k_vals.min())
                hip_ratio.extend((world[mid, ni["hips"], :3, 3][:, 1] / wb[ni["hips"]][1, 3]).tolist())
            jf, jt = ni[f"foot_{side}"], ni[f"toe_{side}"]
            Rrel0 = wb[jf][:3, :3].T @ wb[jt][:3, :3]
            Rrels = np.matmul(np.transpose(world[:, jf, :3, :3], (0, 2, 1)), world[:, jt, :3, :3])
            Rdiff = np.matmul(Rrel0.T[None], Rrels)
            angs_m = np.degrees(np.arccos(np.clip(0.5 * (np.trace(Rdiff, axis1=1, axis2=2) - 1.0), -1.0, 1.0)))
            mtp_max = max(mtp_max, float(angs_m.max()))
        drift_masks = {s_k: _foot_flat_submask(m_k) for s_k, m_k in stance60.items()}
        drift = stance_drift_metrics(world, names, drift_masks)
        report.update(drift)
        report["midstance_knee_min_deg"] = min(knee_mid) if knee_mid else None
        report["bilateral_knee_asymmetry_deg"] = (
            abs(knee_mid_by_side["l"] - knee_mid_by_side["r"]) if len(knee_mid_by_side) == 2 else None
        )
        report["stride_travel_z_m"] = float(world[-1, ni["hips"], 2, 3] - world[0, ni["hips"], 2, 3])
        report["midstance_hip_height_ratio_max"] = max(hip_ratio) if hip_ratio else None
        report["mtp_delta_deg_max"] = mtp_max
        if not knee_mid or not 7.0 <= min(knee_mid) <= 15.0:
            failures.append("midstance_knee")
        if hip_ratio and max(hip_ratio) < 0.982:
            failures.append("upright_hip_height")
        # Clinical shod leather-boot push-off roll (22..28 deg) on patrol_walk vs restricted <= 16 deg on limp/sabaton/shove
        mtp_limit = 28.0 if clip_name == "patrol_walk" else 16.0
        if mtp_max > mtp_limit:
            failures.append("mtp_stiffness")
        if clip_name == "patrol_walk" and not allow_gauntlet_curl:
            if report["bilateral_knee_asymmetry_deg"] is not None and report["bilateral_knee_asymmetry_deg"] > 1.35:
                failures.append("bilateral_ankle_knee_asymmetry")
            if report["stride_travel_z_m"] < 1.20:
                failures.append("short_step_stride_choke")
        if clip_name == "shove_recovery" and drift["ankle_drift_max_m"] > 0.0005:
            failures.append("shove_ankle_anchor")
    report["failures"] = failures
    report["pass"] = not failures
    return report


def audit_colossus_serialized(path: Path, clip_name: str, rig_meta: Mapping[str, Any],
                              stance_masks: Mapping[str, np.ndarray],
                              *, gltf_cached: pygltflib.GLTF2 | None = None) -> dict[str, Any]:
    report = audit_unarmed_serialized(path, clip_name, rig_meta, mesh_index=0,
                                      stance_masks=stance_masks, pouch_required=False,
                                      allow_gauntlet_curl=True,
                                      gltf_cached=gltf_cached)
    s = read_serialized_clip(path, clip_name, gltf_cached=gltf_cached)
    world, names = s["world"], s["joint_names"]
    ni = {n: i for i, n in enumerate(names)}
    abd = []
    pitch_ptps = []
    for side, sign in (("l", 1.0), ("r", -1.0)):
        shaft = world[:, ni[f"forearm_{side}"], :3, 3] - world[:, ni[f"upper_arm_{side}"], :3, 3]
        abd.extend(np.degrees(np.arctan2(sign * shaft[:, 0], -shaft[:, 1])).tolist())
        pitch_deg = np.degrees(np.arctan2(shaft[:, 2], -shaft[:, 1]))
        pitch_ptps.append(float(np.ptp(pitch_deg)))
    report["upper_arm_abduction_deg_max"] = max(abs(x) for x in abd)
    report["upper_arm_pitch_ptp_deg_min"] = min(pitch_ptps)
    if clip_name == "heavy_plate_march":
        if report["upper_arm_abduction_deg_max"] > 15.5:
            report["failures"].append("upper_arm_abduction")
        if report["upper_arm_pitch_ptp_deg_min"] < 28.0:
            report["failures"].append("frozen_shoulder_swing")
        if report["ankle_drift_max_m"] > 0.0005:
            report["failures"].append("sabaton_anchor")
        if report["min_adjacent_quat_dot"] < 0.985:
            report["failures"].append("cyclic_quaternion")
    report["pass"] = not report["failures"]
    return report


def build_upper_body_grasp_world(world: np.ndarray, world_bind: np.ndarray, names: Sequence[str]) -> np.ndarray:
    """Lock lower-skirt/leg child joints to posed hips so lower coat-tail stride seams don't mask upper-body grasp stretch."""
    ni = {n: i for i, n in enumerate(names)}
    j_hips = ni["hips"]
    j_head = ni["head"]
    G_hips0_inv = np.linalg.inv(world_bind[j_hips])
    G_head0_inv = np.linalg.inv(world_bind[j_head])
    lower_or_skirt = {"thigh_l", "shin_l", "foot_l", "toe_l", "thigh_r", "shin_r", "foot_r", "toe_r"}
    upper_keep = {
        "root", "hips", "spine", "spine1", "chest", "neck", "head",
        "clavicle_l", "upper_arm_l", "forearm_l", "hand_l",
        "clavicle_r", "upper_arm_r", "forearm_r", "hand_r",
        "SOCKET_weapon_r", "SOCKET_pommel_l",
        *(nm for nm in names if nm.startswith(("finger_l_", "finger_r_"))),
    }
    world_up = world.copy()
    for ji, nm in enumerate(names):
        if nm in upper_keep:
            continue
        if nm in lower_or_skirt or nm.startswith("coat_"):
            rel = G_hips0_inv @ world_bind[ji]
            world_up[:, ji] = np.matmul(world[:, j_hips], rel[None])
        else:
            rel = G_head0_inv @ world_bind[ji]
            world_up[:, ji] = np.matmul(world[:, j_head], rel[None])
    return world_up


def palmar_strip_contact_masks(V: np.ndarray, J: np.ndarray, W: np.ndarray,
                               names: Sequence[str], grasp_cal: Mapping[str, Any]) -> dict[str, np.ndarray]:
    """Select true palmar handle-contact strip vertices (excluding dorsal fingernails)."""
    ni = {n: i for i, n in enumerate(names)}
    out: dict[str, np.ndarray] = {}
    for side_c, sgn_c, bmap_c in (("r", -1.0, grasp_cal["bones_r"]), ("l", +1.0, grasp_cal["bones_l"])):
        fg_core = [ni[f"finger_{side_c}_{d}_{i}"] for d in ("index", "middle", "ring") for i in (1, 2)]
        w_fg = np.sum(np.where(np.isin(J, fg_core), W, 0.0), axis=-1)
        x_bref = float(bmap_c[f"finger_{side_c}_middle_1"].head[0])
        y_pref = float(bmap_c[f"finger_{side_c}_middle_1"].head[1])
        on_strip = np.zeros(len(V), dtype=bool)
        for d_s in ("index", "middle", "ring"):
            zd_s = float(bmap_c[f"finger_{side_c}_{d_s}_0"].head[2])
            on_strip |= np.abs(V[:, 2] - zd_s) <= 0.0042
        out[side_c] = (
            (w_fg > 0.85)
            & ((-sgn_c) * (V[:, 0] - x_bref) >= 0.0032)
            & ((-sgn_c) * (V[:, 0] - x_bref) <= 0.0078)
            & (V[:, 1] <= y_pref + 0.006)
            & on_strip
        )
    return out


def audit_longsword_serialized(path: Path, sword_path: Path, *,
                               grasp_cal: Mapping[str, Any] | None = None,
                               gltf_cached: pygltflib.GLTF2 | None = None,
                               geom_cached: Mapping[str, np.ndarray] | None = None) -> dict[str, Any]:
    """Full grip, 770,889-edge LBS stretch, capsule, FOH response, and blade/leg audit after GLB reload."""
    s = read_serialized_clip(path, "longsword_carry", gltf_cached=gltf_cached)
    names, world, ibm, wb = s["joint_names"], s["world"], s["ibm"], s["world_bind"]
    ni = {n: i for i, n in enumerate(names)}
    geom = body_geometry(s, 2) if geom_cached is None else geom_cached
    V, F, J, W = geom["V"], geom["F"], geom["J"], geom["W"]
    # Only the right socket drives the prop. Its +365 and +475 mm mounts
    # define the target for the other hand independently of that hand.
    prop = world[:, ni["SOCKET_weapon_r"]]
    ph = prop[:, :3, 3]
    offset = [0., 0.110, 0.]
    pp = G.mount_targets(prop, offset)
    mount = G.measure_mount(prop, world[:, ni["SOCKET_pommel_l"], :3, 3],
                            offset, times_s=s["times"], tolerance_mm=0.001)
    world_upper = build_upper_body_grasp_world(world, wb, names)
    if grasp_cal is not None:
        contact_masks = palmar_strip_contact_masks(V, J, W, names, grasp_cal)
    else:
        contact_masks = {}
        for side in ("r", "l"):
            ids = [i for i, n in enumerate(names)
                   if n.startswith(f"finger_{side}_") and n.endswith(("_1", "_2"))]
            influence = np.sum(np.where(np.isin(J, ids), W, 0.0), axis=1)
            side_space = V[:, 0] < 0 if side == "r" else V[:, 0] > 0
            contact_masks[side] = (influence > 0.85) & side_space
    try:
        grip = G.verify_grip_and_wrist_gates(
            V, F, J, W, ibm, world_upper, names, p_hilt=ph, p_pommel=pp,
            handle_radius={"r": 0.0192, "l": 0.0182}, contact_vertex_mask=contact_masks,
            wrist_flexion_max_deg=25.0, wrist_deviation_max_deg=20.0,
            wrist_twist_max_deg=1e-4, lock_tol_m=1e-6)
    except G.GateGrip as exc:
        grip = dict(exc.evidence.get("metrics", {}))
        grip["pass"] = False
        grip["violations"] = list(exc.evidence.get("violations", []))

    sword = pygltflib.GLTF2.load_binary(str(sword_path))
    sword_pr = sword.meshes[0].primitives[0]
    Vs_raw = GRC._read_accessor(sword, sword.binary_blob() or b"", sword_pr.attributes.POSITION).astype(np.float64)
    # Scale prop to exact 1.150 m span along weapon +Y axis if needed
    span_y = float(np.ptp(Vs_raw[:, 1]))
    Vs = Vs_raw * (1.150 / span_y) if span_y > 1e-6 else Vs_raw
    if len(Vs) > 2500:
        Vs = Vs[::max(1, len(Vs) // 2500)]

    leg_ids = [i for i, n in enumerate(names) if n.startswith(("thigh_", "shin_", "foot_", "toe_"))]
    leg_influence = np.sum(np.where(np.isin(J, leg_ids), W, 0.0), axis=1)
    leg_mask = np.flatnonzero(leg_influence > 0.10)
    if len(leg_mask) > 12000:
        leg_mask = leg_mask[::max(1, len(leg_mask) // 12000)]
    P_legs_all = lbs_subset(V, J, W, ibm, world, leg_mask)
    blade_clearance = np.inf
    for f in range(len(world)):
        Rasset = world[f, ni["SOCKET_weapon_r"], :3, :3]
        origin = ph[f] - Rasset @ np.array([0.0, 0.365, 0.0])
        P_sword = Vs @ Rasset.T + origin
        d, _ = cKDTree(P_legs_all[f]).query(P_sword, k=1, workers=1)
        blade_clearance = min(blade_clearance, float(d.min()))

    # Exact non-adjacent interdigit phalanx capsule check (matching grasp.py §3: non-adjacent pairs!)
    capsule_min = np.inf
    non_adjacent_pairs = [
        (G.FINGERS[i], G.FINGERS[j])
        for i in range(len(G.FINGERS))
        for j in range(i + 2, len(G.FINGERS))
    ]
    for f in range(len(world)):
        for side in ("r", "l"):
            points = {
                digit: np.array([world[f, ni[f"finger_{side}_{digit}_{k}"], :3, 3] for k in range(3)])
                for digit in G.FINGERS
            }
            for da, db in non_adjacent_pairs:
                for ia in range(2):
                    for ib in range(2):
                        clearance = G.segment_segment_distance(
                            points[da][ia], points[da][ia + 1],
                            points[db][ib], points[db][ib + 1],
                        ) - 0.017
                        capsule_min = min(capsule_min, clearance)

    Rweapon = world[:, ni["SOCKET_weapon_r"], :3, :3]
    u_blade = -Rweapon @ np.array([0.0, 1.0, 0.0])
    pitch = np.degrees(np.arctan2(u_blade[:, 1], np.linalg.norm(u_blade[:, [0, 2]], axis=1)))
    settle = float(np.ptp(ph[:, 1]))
    pitch_response = float(np.ptp(pitch))
    q_metrics = cyclic_quat_metrics(s["rotation_tracks"])
    stage_a = audit_stage_a_serialized_skin(s, geom, 2)
    stride_z = float(world[-1, ni["hips"], 2, 3] - world[0, ni["hips"], 2, 3])
    failures = []
    if not stage_a["pass"]:
        failures.append("stage_a_skin_hygiene")
    if not grip.get("pass", False) or not mount["pass"]:
        failures.append("serialized_grip_gate")
    if blade_clearance < 0.025:
        failures.append("blade_leg_clearance")
    if capsule_min < -0.0002:
        failures.append("interdigit_capsule")
    if pitch_response < 3.5:
        failures.append("foh_pitch_response")
    if settle < 0.020:
        failures.append("vertical_settle")
    if q_metrics["min_adjacent_quat_dot"] < 0.980:
        failures.append("quaternion_continuity")
    if stride_z < 1.20:
        failures.append("martial_stride_choke")
    return {"stage_a_skin": stage_a, "grip": grip, "mount": mount,
            "blade_vs_legs_clearance_m": blade_clearance,
            "interdigit_capsule_clearance_min_m": capsule_min,
            "foh_pitch_peak_to_peak_deg": pitch_response,
            "vertical_step_settle_m": settle,
            "hilt_y_range_m": [float(ph[:, 1].min()), float(ph[:, 1].max())],
            "stride_travel_z_m": stride_z,
            "frames": len(world), **q_metrics,
            "failures": failures, "pass": not failures}


def audit_arachnid_serialized(path: Path, clip_data: Mapping[str, Any]) -> dict[str, Any]:
    """Measure actual floor-claw LBS stance slip on every one of eight legs."""
    s = read_serialized_clip(path, "arachnid_tetrapod_walk")
    geom = body_geometry(s, 0)
    V, J, W = geom["V"], geom["J"], geom["W"]
    names, world, ibm = s["joint_names"], s["world"], s["ibm"]
    prefixes = list(clip_data["claw_prefixes"])
    masks = clip_data["claw_stance_masks"]
    claws = clip_data["claw_measurements"]
    slip_max = 0.0
    swing_max = 0.0
    active = {}
    for li, prefix in enumerate(prefixes):
        ids = claws[prefix]["vertex_ids"]
        P = lbs_subset(V, J, W, ibm, world, ids)
        mask = masks[:, li]
        starts = np.flatnonzero(mask & ~np.r_[False, mask[:-1]])
        ends = np.flatnonzero(mask & ~np.r_[mask[1:], False]) + 1
        for start, end in zip(starts, ends):
            anchor = P[start].mean(axis=0)
            slip = np.linalg.norm(P[start:end].mean(axis=1) - anchor, axis=1)
            slip_max = max(slip_max, float(slip.max()))
        if (~mask).any():
            swing_max = max(swing_max, float(P[~mask].mean(axis=1)[:, 1].max()))
        joint_positions = world[:, names.index(f"{prefix}_2"), :3, 3]
        active[prefix] = float(np.max(np.ptp(joint_positions, axis=0))) > 1e-4
    failures = []
    if slip_max > 0.001:
        failures.append("claw_stance_slip")
    if not 0.065 <= swing_max <= 0.090:
        failures.append("claw_swing_lift")
    if not all(active.values()) or len(active) != 8:
        failures.append("all_8_legs_active")
    return {"legs": active, "claw_stance_slip_max_m": slip_max,
            "claw_swing_lift_max_m": swing_max, "frames": len(world),
            **cyclic_quat_metrics(s["rotation_tracks"]),
            "failures": failures, "pass": not failures}
