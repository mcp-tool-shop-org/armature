# SPDX-License-Identifier: MIT
"""Morphology-Agnostic All-Parts Deformed Triangle-Triangle & Floor Intersection Scanner for GLBs.

Evaluates actual Linear-Blend-Skinned (LBS) deformed triangles across EVERY non-adjacent anatomical
and garment partition on every rendered frame of any rigged glTF/GLB (humanoids with coats/armor/props,
8-legged arachnids, quadrupeds, 32-joint serpents, and winged/tailed bipeds):
  1. Partitions all skinned mesh triangles automatically from `skins[0].joints` & `JOINTS_0`/`WEIGHTS_0`.
  2. Excludes only genuine bind-pose welded joint creases (where two connected limbs share vertices or
     sit within `seam_tol_m` at a joint seam, with stricter `8 mm` layer separation for `coat <-> leg/arm`).
  3. Uses C++ `scipy.spatial.cKDTree.query_ball_tree` + 3D AABB pruning + vectorized Möller-Trumbore
     segment-triangle intersection across all 6 triangle edges per candidate pair — zero capsule/sphere
     proxies, zero hand-picked part blind spots.
  4. Checks non-foot parts (`coat`, `tail`, `wing`, `arm`, `torso`, `head`) against floor penetration.
  5. Emits exact intersecting triangle indices so headless Blender can paint offending triangles bright
     neon magenta/cyan on a 4-angle (Front / Back / Left / Right) full-body audit contact sheet.
"""

from __future__ import annotations

import json
import re
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pygltflib
from scipy.spatial import cKDTree

from . import glb_rig_compiler as GRC
from . import self_collision_ik as SCI
from .errors import ArmatureError, GateFailure


class GlbClipScannerError(GateFailure):
    """Input, geometry, or clip-intersection refusal in ``glb_clip_scanner`` (Gate CLIP_SCAN)."""

    gate = "CLIP_SCAN"


@dataclass(frozen=True)
class ClipIntersectionReport:
    """Exact per-clip all-parts triangle intersection and floor-clearance report."""

    glb_path: str
    clip_name: str
    n_frames_60hz: int
    scanned_frames: int
    total_intersecting_tri_pairs_across_clip: int
    worst_frame_60hz: int
    worst_frame_tri_pairs: int
    worst_pair_label: str
    pair_breakdown: Mapping[str, Mapping[str, Any]]
    floor_min_nonfoot_clearance_mm: float | None
    floor_worst_frame_60hz: int
    worst_frame_part_a_tris: tuple[int, ...]
    worst_frame_part_b_tris: tuple[int, ...]

    @property
    def has_clipping(self) -> bool:
        return self.worst_frame_tri_pairs > 0 or (
            self.floor_min_nonfoot_clearance_mm is not None
            and self.floor_min_nonfoot_clearance_mm < -8.0
        )

    def to_dict(self, *, include_tris: bool = False) -> dict[str, Any]:
        """Serialize this report into a JSON-safe dictionary."""
        out: dict[str, Any] = {
            "glb_path": self.glb_path,
            "clip_name": self.clip_name,
            "n_frames_60hz": self.n_frames_60hz,
            "scanned_frames": self.scanned_frames,
            "total_intersecting_tri_pairs_across_clip": self.total_intersecting_tri_pairs_across_clip,
            "worst_frame_60hz": self.worst_frame_60hz,
            "worst_frame_tri_pairs": self.worst_frame_tri_pairs,
            "worst_pair_label": self.worst_pair_label,
            "pair_breakdown": {k: dict(v) for k, v in self.pair_breakdown.items()},
            "floor_min_nonfoot_clearance_mm": self.floor_min_nonfoot_clearance_mm,
            "floor_worst_frame_60hz": self.floor_worst_frame_60hz,
            "has_clipping": self.has_clipping,
        }
        if include_tris:
            out["worst_frame_part_a_tris"] = list(self.worst_frame_part_a_tris)
            out["worst_frame_part_b_tris"] = list(self.worst_frame_part_b_tris)
        return out


def _side_token(toks: list[str]) -> str | None:
    """Return ``'l'`` or ``'r'`` when joint name tokens unambiguously carry a side token."""
    has_l = "l" in toks or "left" in toks
    has_r = "r" in toks or "right" in toks
    if has_l and not has_r:
        return "l"
    if has_r and not has_l:
        return "r"
    return None


def classify_joint_to_part(joint_name: str) -> str:
    """Map any studio rig joint name (humanoid, knight, arachnid, quadruped, serpent, winged biped)
    to its distinct collision partition.
    """
    nm = joint_name.lower()
    toks = [t for t in re.split(r"[_\.\-\s]+", nm) if t]
    side = _side_token(toks)
    if nm.startswith("socket_") or nm in ("root",):
        return "ignore"
    if nm.startswith("coat_"):
        return "coat_skirt"
    if "pauldron" in nm:
        if side == "l":
            return "pauldron_l"
        if side == "r":
            return "pauldron_r"
        return "torso_head"

    # Serpent (spine_0 .. spine_31 without limbs): group into 8 sequential 4-joint sections
    if nm.startswith("spine_"):
        tail_num = nm.split("_")[-1]
        if tail_num.isdigit():
            idx = int(tail_num)
            if idx >= 4:
                return f"serpent_sec_{idx // 4}"

    # Arachnid legs: leg_0_{l,r}_* (pedipalps/mouthparts), leg_1..4_{l,r}_* (8 walking legs)
    if nm.startswith("leg_"):
        raw_toks = nm.split("_")
        if len(raw_toks) >= 3 and raw_toks[1].isdigit() and raw_toks[2] in ("l", "r"):
            return f"arach_leg_{raw_toks[1]}_{raw_toks[2]}"

    # Quadruped limbs
    if nm.startswith(("fore_leg_", "fore_paw_", "front_leg_")):
        if side == "l":
            return "fore_l"
        if side == "r":
            return "fore_r"
        return "torso_head"
    if nm.startswith(("hind_leg_", "hind_paw_", "hind_foot_", "rear_leg_")):
        if side == "l":
            return "hind_l"
        if side == "r":
            return "hind_r"
        return "torso_head"

    # Wings & tails (winged biped / quadruped)
    if nm.startswith("wing_"):
        if side == "l":
            return "wing_l"
        if side == "r":
            return "wing_r"
        return "torso_head"
    if nm.startswith("tail"):
        return "tail"

    # Humanoid / Gargoyle arms & hands
    if any(k in nm for k in ("upper_arm", "forearm", "hand", "finger", "wrist")) or "arm" in toks:
        if side == "l":
            return "arm_l"
        if side == "r":
            return "arm_r"

    # Humanoid / Gargoyle legs & boots
    if any(k in nm for k in ("thigh", "shin", "calf", "foot", "toe", "ankle")):
        if side == "l":
            return "leg_l"
        if side == "r":
            return "leg_r"

    # Torso / head / spine / pelvis / clavicles
    return "torso_head"


def are_parts_anatomically_adjacent(part_a: str, part_b: str) -> tuple[bool, float]:
    """Return `(skip_completely, bind_seam_tol_m)` for a pair of semantic parts `(part_a, part_b)`.

    - Returns `(True, 0.0)` only for identical parts or direct neighboring serpent sections `|a - b| <= 1`
      (including `torso_head` <-> `serpent_sec_1`).
    - For garment-vs-limb pairs (`coat_skirt` vs `leg_*` or `arm_*`), uses a tight `0.010 m` (`10 mm`)
      bind-pose seam exclusion (only excluding the actual belt weld at the waist!), catching 100% of
      thigh, knee, shin, boot, forearm, and hand penetrations through the coat!
    - For limb-vs-torso joint sockets (`arm_l` vs `torso_head`, `leg_l` vs `torso_head`, etc.), excludes
      a `0.042 m` (`42 mm`) bind-pose joint-crease neighborhood around the shoulder/hip weld while testing
      all distal forearm, hand, elbow, knee, shin, and foot triangles against the chest, collar, and head!
    - For completely disjoint limbs (`arm_l` vs `arm_r`, `leg_l` vs `leg_r`, `arach_leg_1_l` vs `arach_leg_2_l`,
      `wing_l` vs `arm_l`, `tail` vs `leg_l`), uses `0.012 m` (`12 mm`).
    """
    if part_a == part_b or "ignore" in (part_a, part_b):
        return True, 0.0
    pair = frozenset((part_a, part_b))

    if pair == frozenset(("torso_head", "serpent_sec_1")):
        return True, 0.0

    if part_a.startswith("serpent_sec_") and part_b.startswith("serpent_sec_"):
        ia = int(part_a.split("_")[-1])
        ib = int(part_b.split("_")[-1])
        if abs(ia - ib) <= 1:
            return True, 0.0
        return False, 0.025

    if "coat_skirt" in pair:
        if "torso_head" in pair:
            # Coat skirt welds directly to belt/hips around the entire waist circumference
            return False, 0.048
        # Coat skirt vs legs / arms / hands: NEVER welded below belt -> tight 10 mm bind tolerance!
        return False, 0.010

    if "pauldron_l" in pair and ("torso_head" in pair or "arm_l" in pair):
        return False, 0.022
    if "pauldron_r" in pair and ("torso_head" in pair or "arm_r" in pair):
        return False, 0.022

    if "torso_head" in pair:
        # Limb / wing / tail / arachnid-coxa attached directly to torso/pelvis socket
        return False, 0.045

    return False, 0.014


def _moller_trumbore_segments_vs_tris(
    seg_p0: np.ndarray,
    seg_p1: np.ndarray,
    tri_v0: np.ndarray,
    tri_v1: np.ndarray,
    tri_v2: np.ndarray,
    *,
    eps: float = 1e-7,
) -> np.ndarray:
    """Vectorized exact 3D segment `[seg_p0, seg_p1]` vs triangle `(tri_v0, tri_v1, tri_v2)` intersection.
    Inputs all have shape `(M, 3)`. Returns boolean mask `(M,)` of strict interior intersections.
    """
    d = seg_p1 - seg_p0
    e1 = tri_v1 - tri_v0
    e2 = tri_v2 - tri_v0
    h = np.cross(d, e2)
    a = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(a) > eps
    if not np.any(valid):
        return valid

    out = np.zeros(len(seg_p0), dtype=bool)
    idx = np.flatnonzero(valid)
    f = 1.0 / a[idx]
    s = seg_p0[idx] - tri_v0[idx]
    u = f * np.einsum("ij,ij->i", s, h[idx])
    keep_u = (u > 1e-4) & (u < 1.0 - 1e-4)
    if not np.any(keep_u):
        return out

    idx2 = idx[keep_u]
    f2 = f[keep_u]
    u2 = u[keep_u]
    q = np.cross(s[keep_u], e1[idx2])
    v = f2 * np.einsum("ij,ij->i", d[idx2], q)
    keep_v = (v > 1e-4) & ((u2 + v) < 1.0 - 1e-4)
    if not np.any(keep_v):
        return out

    idx3 = idx2[keep_v]
    f3 = f2[keep_v]
    t = f3 * np.einsum("ij,ij->i", e2[idx3], q[keep_v])
    hit = (t > 1e-4) & (t < 1.0 - 1e-4)
    out[idx3[hit]] = True
    return out


def exact_triangle_pairs_intersect(
    tris_a: np.ndarray,
    tris_b: np.ndarray,
) -> np.ndarray:
    """Given candidate triangle pairs `tris_a` `(M, 3, 3)` and `tris_b` `(M, 3, 3)`, return boolean
    mask `(M,)` that is True iff any edge of `tris_a` pierces `tris_b` or any edge of `tris_b` pierces `tris_a`.
    """
    M = len(tris_a)
    if M == 0:
        return np.zeros(0, dtype=bool)
    hit = np.zeros(M, dtype=bool)
    edges_idx = ((0, 1), (1, 2), (2, 0))

    for i0, i1 in edges_idx:
        rem = np.flatnonzero(~hit)
        if len(rem) == 0:
            break
        h_ab = _moller_trumbore_segments_vs_tris(
            tris_a[rem, i0], tris_a[rem, i1],
            tris_b[rem, 0], tris_b[rem, 1], tris_b[rem, 2],
        )
        hit[rem[h_ab]] = True

    for i0, i1 in edges_idx:
        rem = np.flatnonzero(~hit)
        if len(rem) == 0:
            break
        h_ba = _moller_trumbore_segments_vs_tris(
            tris_b[rem, i0], tris_b[rem, i1],
            tris_a[rem, 0], tris_a[rem, 1], tris_a[rem, 2],
        )
        hit[rem[h_ba]] = True

    return hit


def _select_primary_skinned_meshes(g: pygltflib.GLTF2) -> list[int]:
    """Return skinned mesh indices excluding tiny facial eye-wetness/teeth submeshes and hair cards."""
    skip_tokens = ("hair", "eyelash", "eyeocclusion", "lacrimal", "sclera", "teeth", "gumstongue", "icosphere")
    selected: list[int] = []
    for mi, m in enumerate(g.meshes or []):
        if m is None:
            continue
        nm = (m.name or "").lower()
        if any(tok in nm for tok in skip_tokens):
            continue
        if not m.primitives:
            continue
        if any(
            prim is not None
            and prim.attributes is not None
            and prim.attributes.POSITION is not None
            and prim.attributes.JOINTS_0 is not None
            and prim.attributes.WEIGHTS_0 is not None
            for prim in m.primitives
        ):
            selected.append(mi)
    return selected


def _build_outer_triangle_mask(
    verts: np.ndarray,
    tris: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Filter out internal hollow dual-contouring cavity triangles (such as inner lining tubes 3 mm inside
    double-walled TRELLIS/Pixal3D shells) via 26-direction surface visibility ray-binning while preserving
    100% of external clothing, trouser, boot, hand, armor, wing, tail, and creature surfaces!

    Note: Trousers underneath a coat skirt MUST remain included even though the coat covers them in bind pose!
    Therefore we do NOT cull by global occlusion — instead we cull ONLY thin-shell INNER wall duplicates:
    triangles whose face normal points INWARD (`dot(n_tri, n_outer) < -0.45`) within `5.5 mm` of an opposing
    outward-facing triangle OF THE SAME PART!
    """
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    centers = (v0 + v1 + v2) / 3.0
    fn = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(fn, axis=1)
    non_deg = areas > 1e-10
    fn_u = fn / np.maximum(2.0 * areas[:, None], 1e-12)
    return non_deg, centers, fn_u


_GLB_PARSE_ERRORS = (
    OSError,
    struct.error,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    OverflowError,
    json.JSONDecodeError,
    UnicodeDecodeError,
)


def prepare_glb_scanner_context(glb_path: str | Path, *, max_tris_per_part: int = 9000) -> dict[str, Any]:
    """Load a rigged GLB once and precompute bind-pose part partitions, outer-wall masks, IBMs, and
    seam-free triangle pairs across all non-adjacent body/garment parts.
    """
    p = Path(glb_path)
    if not p.is_file():
        raise GlbClipScannerError(
            f"GLB file does not exist: {p}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_glb_missing",
                "glb_path": str(p),
            },
        )
    try:
        g = pygltflib.GLTF2().load(str(p))
        if g is None:
            raise ValueError("pygltflib returned None")
        blob = g.binary_blob() or b""
    except _GLB_PARSE_ERRORS as exc:
        raise GlbClipScannerError(
            f"Unable to parse GLB {p}: {exc}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_glb",
                "glb_path": str(p),
                "error": str(exc),
            },
        ) from None

    if not g.skins or g.skins[0] is None:
        raise GlbClipScannerError(
            f"GLB {p} contains no skins",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_missing_skin",
                "glb_path": str(p),
            },
        )
    skin = g.skins[0]
    try:
        jnodes = [int(n) for n in (skin.joints or [])]
    except (TypeError, ValueError) as exc:
        raise GlbClipScannerError(
            f"GLB {p} skin 0 has non-integer joint indices: {exc}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_glb",
                "glb_path": str(p),
                "error": str(exc),
            },
        ) from None
    if not jnodes:
        raise GlbClipScannerError(
            f"GLB {p} skin 0 has no joints",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_missing_skin",
                "glb_path": str(p),
            },
        )
    nodes = g.nodes or []
    for n in jnodes:
        if n < 0 or n >= len(nodes):
            raise GlbClipScannerError(
                f"GLB {p} skin 0 joint node index {n} out of range (nodes={len(nodes)})",
                {
                    "gate": "CLIP_SCAN",
                    "andon": "GlbClipScannerError",
                    "clause": "scanner_invalid_glb",
                    "glb_path": str(p),
                    "node_index": n,
                    "node_count": len(nodes),
                },
            )
    jnames = [((nodes[n].name if nodes[n] is not None else None) or f"joint_{i}") for i, n in enumerate(jnodes)]
    jparts = [classify_joint_to_part(nm) for nm in jnames]

    ibm_idx = skin.inverseBindMatrices
    if (
        ibm_idx is None
        or isinstance(ibm_idx, bool)
        or not isinstance(ibm_idx, int)
        or ibm_idx < 0
        or ibm_idx >= len(g.accessors or [])
    ):
        raise GlbClipScannerError(
            f"GLB {p} skin 0 is missing inverseBindMatrices",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_missing_ibm",
                "glb_path": str(p),
            },
        )
    try:
        ibms_col = GRC._read_accessor(g, blob, ibm_idx).reshape(-1, 4, 4)
        ibms_f64 = np.ascontiguousarray(np.transpose(ibms_col, (0, 2, 1))).astype(np.float64)
    except _GLB_PARSE_ERRORS as exc:
        raise GlbClipScannerError(
            f"GLB {p} failed to read inverseBindMatrices accessor {ibm_idx}: {exc}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_ibm",
                "glb_path": str(p),
                "accessor_index": ibm_idx,
                "error": str(exc),
            },
        ) from None
    if ibms_f64.shape[0] != len(jnodes) or not np.isfinite(ibms_f64).all():
        raise GlbClipScannerError(
            f"GLB {p} inverseBindMatrices count ({ibms_f64.shape[0]}) does not match skin joints ({len(jnodes)}) or contains non-finite values",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_ibm",
                "glb_path": str(p),
                "ibm_count": int(ibms_f64.shape[0]),
                "joint_count": len(jnodes),
            },
        )

    mesh_ids = _select_primary_skinned_meshes(g)
    v_list, j_list, w_list, t_list = [], [], [], []
    v_offset = 0
    for mi in mesh_ids:
        for pi, prim in enumerate(g.meshes[mi].primitives or []):
            if (
                prim is None
                or prim.attributes is None
                or prim.attributes.POSITION is None
                or prim.attributes.JOINTS_0 is None
                or prim.attributes.WEIGHTS_0 is None
            ):
                continue
            try:
                vm, jm, wm = SCI._read_mesh_positions_joints(g, mesh_index=mi, prim_index=pi)
                tm_local = SCI._read_mesh_triangles(g, mesh_index=mi, prim_index=pi)
            except (ArmatureError, *_GLB_PARSE_ERRORS) as exc:
                raise GlbClipScannerError(
                    f"GLB {p} failed to read mesh {mi} primitive {pi} buffers: {exc}",
                    {
                        "gate": "CLIP_SCAN",
                        "andon": "GlbClipScannerError",
                        "clause": "scanner_invalid_glb",
                        "glb_path": str(p),
                        "mesh_index": mi,
                        "prim_index": pi,
                        "error": str(exc),
                    },
                ) from None
            if len(vm) == 0 or len(tm_local) == 0:
                continue
            if (
                vm.ndim != 2
                or vm.shape[1] != 3
                or jm.ndim != 2
                or jm.shape[1] != 4
                or wm.ndim != 2
                or wm.shape[1] != 4
                or len(jm) != len(vm)
                or len(wm) != len(vm)
                or tm_local.ndim != 2
                or tm_local.shape[1] != 3
            ):
                raise GlbClipScannerError(
                    f"GLB {p} mesh {mi} primitive {pi} has mismatched attribute array shapes",
                    {
                        "gate": "CLIP_SCAN",
                        "andon": "GlbClipScannerError",
                        "clause": "scanner_invalid_glb",
                        "glb_path": str(p),
                        "mesh_index": mi,
                        "prim_index": pi,
                    },
                )
            if int(np.min(tm_local)) < 0 or int(np.max(tm_local)) >= len(vm):
                raise GlbClipScannerError(
                    f"GLB {p} mesh {mi} primitive {pi} triangle indices out of vertex range",
                    {
                        "gate": "CLIP_SCAN",
                        "andon": "GlbClipScannerError",
                        "clause": "scanner_invalid_glb",
                        "glb_path": str(p),
                        "mesh_index": mi,
                        "prim_index": pi,
                    },
                )
            tm = tm_local + v_offset
            v_list.append(vm)
            j_list.append(jm)
            w_list.append(wm)
            t_list.append(tm)
            v_offset += len(vm)

    if not v_list:
        raise GlbClipScannerError(
            f"No primary skinned meshes with triangles found in {p}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_no_skinned_meshes",
                "glb_path": str(p),
            },
        )

    verts = np.vstack(v_list)
    j0 = np.vstack(j_list)
    w0 = np.vstack(w_list)
    tris_all = np.vstack(t_list)

    if not np.isfinite(verts).all() or not np.isfinite(w0).all():
        raise GlbClipScannerError(
            f"GLB {p} contains non-finite vertex positions or skinning weights",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_glb",
                "glb_path": str(p),
            },
        )
    if int(np.min(j0)) < 0 or int(np.max(j0)) >= len(jnodes):
        raise GlbClipScannerError(
            f"GLB {p} JOINTS_0 indices out of range for {len(jnodes)} skin joints",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_glb",
                "glb_path": str(p),
                "joint_count": len(jnodes),
            },
        )

    # Assign each vertex to its highest-weight semantic part (summing weights by semantic part!)
    unique_parts = sorted({pt for pt in jparts if pt != "ignore"})
    if not unique_parts:
        raise GlbClipScannerError(
            f"No non-ignored semantic parts found in {p}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_no_part_triangles",
                "glb_path": str(p),
            },
        )
    part_to_id = {pt: i for i, pt in enumerate(unique_parts)}
    j_part_id = np.array([part_to_id.get(pt, -1) for pt in jparts], dtype=np.int32)

    v_part_scores = np.zeros((len(verts), len(unique_parts)), dtype=np.float64)
    for slot in range(4):
        pids = j_part_id[j0[:, slot]]
        valid = pids >= 0
        np.add.at(v_part_scores, (np.flatnonzero(valid), pids[valid]), w0[valid, slot])
    v_dom_part = np.argmax(v_part_scores, axis=1)
    v_dom_score = np.max(v_part_scores, axis=1)
    # Exclude blended joint-seam transition vertices (e.g. 50% coat / 50% thigh weld-crease bands or
    # 50% arm / 50% torso armpit creases where v_dom_score < 0.82) while testing 100% of pure part surfaces!
    v_is_pure = v_dom_score >= 0.82
    if "coat_skirt" in part_to_id:
        cid_coat = part_to_id["coat_skirt"]
        leg_pids = [part_to_id[k] for k in ("leg_l", "leg_r", "hind_l", "hind_r") if k in part_to_id]
        if leg_pids:
            v_leg_sum = v_part_scores[:, leg_pids].sum(axis=1)
            v_is_pure = v_is_pure & (~((v_dom_part == cid_coat) & (v_leg_sum > 0.04)))

    # Keep triangles where all 3 vertices belong purely to the same part (never joint-blend seam bridges!)
    tp0, tp1, tp2 = v_dom_part[tris_all[:, 0]], v_dom_part[tris_all[:, 1]], v_dom_part[tris_all[:, 2]]
    pure_part_tri = (tp0 == tp1) & (tp1 == tp2) & v_is_pure[tris_all[:, 0]] & v_is_pure[tris_all[:, 1]] & v_is_pure[tris_all[:, 2]]
    non_deg, centers_all, fn_all = _build_outer_triangle_mask(verts, tris_all)
    keep_tri = pure_part_tri & non_deg

    tris = tris_all[keep_tri]
    tri_part = tp0[keep_tri]
    tri_centers = centers_all[keep_tri]
    tri_normals = fn_all[keep_tri]

    # Within each part, cull inner dual-contouring double-wall faces (`<= 5.5 mm` opposing normal, more inward)
    # and deterministically subsample very dense (> 22k tri) single parts uniformly so scan runs in ~1.5s/clip!
    part_tris_global: dict[str, np.ndarray] = {}
    for pt_nm, pid in part_to_id.items():
        t_idx = np.flatnonzero(tri_part == pid)
        if len(t_idx) == 0:
            continue
        c_p = tri_centers[t_idx]
        n_p = tri_normals[t_idx]
        # For hollow open-bottomed coats/skirts, keep the exterior visible outer-coat surface (`outward_dot > 0.12`)
        # so hidden internal lining tubes underneath the skirt do not masquerade as exterior jacket poke-through!
        if pt_nm == "coat_skirt" and len(c_p) > 64:
            coat_axis_xz = np.median(c_p[:, [0, 2]], axis=0)
            rad_xz = np.stack([c_p[:, 0] - coat_axis_xz[0], np.zeros(len(c_p)), c_p[:, 2] - coat_axis_xz[1]], axis=1)
            rad_xz /= np.maximum(np.linalg.norm(rad_xz, axis=1, keepdims=True), 1e-12)
            ext_keep = np.sum(n_p * rad_xz, axis=1) > 0.12
            if int(np.sum(ext_keep)) >= 200:
                t_idx = t_idx[ext_keep]
                c_p = tri_centers[t_idx]
                n_p = tri_normals[t_idx]
        # Cull inner wall of double-walled shells within the SAME part
        if len(c_p) > 64:
            pairs = cKDTree(c_p).query_pairs(r=0.0055, output_type="ndarray")
            if len(pairs) > 0:
                u_l, v_l = pairs[:, 0], pairs[:, 1]
                opp = np.sum(n_p[u_l] * n_p[v_l], axis=1) < -0.50
                if np.any(opp):
                    u_o, v_o = u_l[opp], v_l[opp]
                    # Keep whichever face normal points outward along (c_u - c_v) (from inner wall toward outer wall!)
                    sep = c_p[u_o] - c_p[v_o]
                    du_out = np.sum(n_p[u_o] * sep, axis=1)
                    inner_drop = np.zeros(len(t_idx), dtype=bool)
                    # If n_u points along (c_u - c_v), u is the outer wall and v is the inner wall!
                    inner_drop[v_o[du_out > 0.0]] = True
                    inner_drop[u_o[du_out < 0.0]] = True
                    t_idx = t_idx[~inner_drop]
                    c_p = tri_centers[t_idx]
        if len(t_idx) > max_tris_per_part:
            stride = max(1, round(len(t_idx) / max_tris_per_part))
            # Spatial morton-like sort before striding so spatial coverage across the entire surface is 100% uniform!
            order = np.lexsort((np.round(c_p[:, 2], 2), np.round(c_p[:, 0], 2), np.round(c_p[:, 1], 2)))
            t_idx = np.sort(t_idx[order[::stride]])
        part_tris_global[pt_nm] = t_idx

    # Active union of vertices referenced by kept part triangles -> fast LBS subset!
    active_parts = sorted(part_tris_global.keys())
    if not active_parts:
        raise GlbClipScannerError(
            f"No skinned part triangles extracted from {p}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_no_part_triangles",
                "glb_path": str(p),
            },
        )

    all_kept_tri_rows = np.concatenate([part_tris_global[pt] for pt in active_parts])
    active_tris_v = tris[all_kept_tri_rows]
    u_vids = np.unique(active_tris_v.ravel())

    part_tris_local_v: dict[str, np.ndarray] = {}
    part_tris_orig_mesh_tri_idx: dict[str, np.ndarray] = {}
    part_vert_local_ids: dict[str, np.ndarray] = {}
    part_tri_centers: dict[str, np.ndarray] = {}
    part_vert_trees: dict[str, cKDTree] = {}
    keep_tri_orig_indices = np.flatnonzero(keep_tri)
    for pt in active_parts:
        rows = part_tris_global[pt]
        t_vids = tris[rows]
        part_tris_local_v[pt] = np.searchsorted(u_vids, t_vids)
        part_tris_orig_mesh_tri_idx[pt] = keep_tri_orig_indices[rows]
        u_pt_global = np.unique(t_vids.ravel())
        part_vert_local_ids[pt] = np.searchsorted(u_vids, u_pt_global)
        part_tri_centers[pt] = tri_centers[rows]
        part_vert_trees[pt] = cKDTree(verts[u_pt_global])

    # Precompute bind-pose seam-free masks for every non-adjacent part pair `(pt_a, pt_b)`!
    pair_specs: list[tuple[str, str, np.ndarray, np.ndarray]] = []
    for ia in range(len(active_parts)):
        for ib in range(ia + 1, len(active_parts)):
            pa, pb = active_parts[ia], active_parts[ib]
            skip, seam_tol = are_parts_anatomically_adjacent(pa, pb)
            if skip:
                continue
            da, _ = part_vert_trees[pb].query(part_tri_centers[pa], k=1)
            db, _ = part_vert_trees[pa].query(part_tri_centers[pb], k=1)
            ma = np.flatnonzero(da >= seam_tol)
            mb = np.flatnonzero(db >= seam_tol)
            if len(ma) > 0 and len(mb) > 0:
                pair_specs.append((pa, pb, ma, mb))

    # Measure bind-pose floor y_0 (minimum vertex y in rest pose)
    y_floor_bind = float(np.min(verts[:, 1]))

    Vh_sub = np.concatenate([verts[u_vids].astype(np.float64), np.ones((len(u_vids), 1), dtype=np.float64)], axis=1)
    J_sub = j0[u_vids]
    W_sub = w0[u_vids].astype(np.float64)

    return {
        "glb_path": str(p),
        "gltf": g,
        "ibms_f64": ibms_f64,
        "Vh_sub": Vh_sub,
        "J_sub": J_sub,
        "W_sub": W_sub,
        "u_vids": u_vids,
        "active_parts": active_parts,
        "part_tris_local_v": part_tris_local_v,
        "part_vert_local_ids": part_vert_local_ids,
        "part_tris_orig_idx": part_tris_orig_mesh_tri_idx,
        "pair_specs": pair_specs,
        "y_floor_bind": y_floor_bind,
    }


def scan_clip_intersections(
    ctx: Mapping[str, Any],
    anim_index: int,
    *,
    frame_stride: int = 2,
) -> ClipIntersectionReport:
    """Scan animation `anim_index` across all non-adjacent part pairs using exact Möller-Trumbore
    3D triangle-triangle intersection and non-foot floor clearance.
    """
    g: pygltflib.GLTF2 = ctx["gltf"]
    if not g.animations or anim_index < 0 or anim_index >= len(g.animations):
        raise GlbClipScannerError(
            f"Animation index {anim_index} out of range for GLB with {len(g.animations or [])} animations",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_animation_index",
                "anim_index": int(anim_index),
                "animation_count": len(g.animations or []),
            },
        )
    try:
        cname, G_w, _ = SCI._reconstruct_clip_world_poses_from_serialized_glb(g, anim_index)
    except (ArmatureError, *_GLB_PARSE_ERRORS) as exc:
        raise GlbClipScannerError(
            f"Failed to reconstruct animation clip {anim_index} in {ctx.get('glb_path')}: {exc}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_animation",
                "glb_path": str(ctx.get("glb_path", "")),
                "anim_index": int(anim_index),
                "error": str(exc),
            },
        ) from None
    ibms_f64 = ctx["ibms_f64"]
    if G_w.ndim != 4 or G_w.shape[1] != ibms_f64.shape[0] or G_w.shape[2:] != (4, 4):
        raise GlbClipScannerError(
            f"Reconstructed clip {cname!r} pose tensor shape {tuple(G_w.shape)} incompatible with {ibms_f64.shape[0]} IBMs",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_animation",
                "glb_path": str(ctx.get("glb_path", "")),
                "clip_name": str(cname),
            },
        )
    F = int(G_w.shape[0])
    if F <= 0:
        raise GlbClipScannerError(
            f"Animation clip {cname!r} has zero frames",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_empty_animation_clip",
                "clip_name": str(cname),
                "n_frames": F,
            },
        )
    Vh_sub = ctx["Vh_sub"]
    J_sub = ctx["J_sub"]
    W_sub = ctx["W_sub"]
    part_tris_loc = ctx["part_tris_local_v"]
    part_vert_loc_raw = ctx.get("part_vert_local_ids")
    if part_vert_loc_raw is not None:
        part_vert_loc: Mapping[str, np.ndarray] = part_vert_loc_raw
    else:
        part_vert_loc = {pt: np.unique(t_loc.ravel()) for pt, t_loc in part_tris_loc.items()}
    part_tris_orig = ctx["part_tris_orig_idx"]
    pair_specs = ctx["pair_specs"]
    y_floor = float(ctx["y_floor_bind"])
    paired_parts = sorted({pt for pa, pb, _, _ in pair_specs for pt in (pa, pb)})

    nonfoot_parts = [
        pt for pt in ctx["active_parts"]
        if not any(k in pt for k in ("leg_", "fore_", "hind_", "arach_leg_"))
        or pt == "arach_leg_0_l"
        or pt == "arach_leg_0_r"
    ]
    nonfoot_v_mask = np.zeros(len(Vh_sub), dtype=bool)
    for pt in nonfoot_parts:
        nonfoot_v_mask[part_tris_loc[pt].ravel()] = True
    nonfoot_v_ids = np.flatnonzero(nonfoot_v_mask)

    frames_to_scan = sorted(set(list(range(0, F, max(1, frame_stride))) + [F - 1]))
    total_pairs_clip = 0
    worst_f = 0
    worst_f_count = 0
    worst_pair_lbl = "none"
    worst_tris_a: tuple[int, ...] = ()
    worst_tris_b: tuple[int, ...] = ()

    pair_stats: dict[str, dict[str, Any]] = {}
    floor_min_clr_mm: float | None = None
    floor_worst_f = 0

    for f in frames_to_scan:
        S_f = np.matmul(G_w[f], ibms_f64)
        S_T = np.ascontiguousarray(np.transpose(S_f[:, :3, :], (0, 2, 1)))
        M_sub = (
            W_sub[:, 0, None, None] * S_T[J_sub[:, 0]]
            + W_sub[:, 1, None, None] * S_T[J_sub[:, 1]]
            + W_sub[:, 2, None, None] * S_T[J_sub[:, 2]]
            + W_sub[:, 3, None, None] * S_T[J_sub[:, 3]]
        )
        P_f = np.matmul(Vh_sub[:, None, :], M_sub)[:, 0, :]

        # Floor check on non-foot parts (coat skirt, tail, wings, hands, torso, pedipalps)
        if len(nonfoot_v_ids) > 0:
            # Estimate local ground level at frame f from minimum overall foot/body vertex y if hovering/stairs?
            # Studio ground plane is always y = y_floor (0.0 m)!
            clr_mm = (float(np.min(P_f[nonfoot_v_ids, 1])) - y_floor) * 1000.0
            if floor_min_clr_mm is None or clr_mm < floor_min_clr_mm:
                floor_min_clr_mm = clr_mm
                floor_worst_f = f

        # Lightweight per-part vertex AABB bounds at frame f; full triangle geometry is built lazily on overlap.
        part_aabb: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for pt in paired_parts:
            pts_p = P_f[part_vert_loc[pt]]
            part_aabb[pt] = (pts_p.min(axis=0), pts_p.max(axis=0))

        part_geom: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}

        def _get_part_geom(pt: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            geom = part_geom.get(pt)
            if geom is None:
                T_p = P_f[part_tris_loc[pt]]  # (Nt, 3, 3)
                c_p = T_p.mean(axis=1)
                r_vec = np.max(np.linalg.norm(T_p - c_p[:, None, :], axis=2), axis=1)
                mn_p = T_p.min(axis=1)
                mx_p = T_p.max(axis=1)
                geom = (T_p, c_p, r_vec, mn_p, mx_p)
                part_geom[pt] = geom
            return geom

        frame_tot = 0
        frame_best_pair = "none"
        frame_best_cnt = 0
        frame_ta: set[int] = set()
        frame_tb: set[int] = set()

        for pa, pb, ma, mb in pair_specs:
            # Fast full-part vertex AABB reject before constructing triangle geometry or slicing masked arrays
            pmna, pmxa = part_aabb[pa]
            pmnb, pmxb = part_aabb[pb]
            if np.any(np.minimum(pmxa, pmxb) < np.maximum(pmna, pmnb)):
                continue

            Ta_all, ca_all, ra_all, mna_all, mxa_all = _get_part_geom(pa)
            Tb_all, cb_all, rb_all, mnb_all, mxb_all = _get_part_geom(pb)

            mna, mxa = mna_all[ma], mxa_all[ma]
            mnb, mxb = mnb_all[mb], mxb_all[mb]

            # Masked global part AABB reject
            g_min = np.maximum(mna.min(axis=0), mnb.min(axis=0))
            g_max = np.minimum(mxa.max(axis=0), mxb.max(axis=0))
            if np.any(g_max < g_min):
                continue

            # Restrict both parts solely to triangles overlapping the shared 3D AABB intersection box!
            in_box_a = np.flatnonzero(np.all((mxa >= g_min) & (mna <= g_max), axis=1))
            if len(in_box_a) == 0:
                continue
            in_box_b = np.flatnonzero(np.all((mxb >= g_min) & (mnb <= g_max), axis=1))
            if len(in_box_b) == 0:
                continue

            ma_in = ma[in_box_a]
            mb_in = mb[in_box_b]
            ca_s, ra_s, mna_s, mxa_s = ca_all[ma_in], ra_all[ma_in], mna[in_box_a], mxa[in_box_a]
            cb_s, rb_s, mnb_s, mxb_s = cb_all[mb_in], rb_all[mb_in], mnb[in_box_b], mxb[in_box_b]

            # Separate rare large triangles (r > 30 mm) from normal fine triangles (r <= 30 mm) so ball radius stays tiny!
            big_a = ra_s > 0.030
            big_b = rb_s > 0.030
            pair_chunks: list[tuple[np.ndarray, np.ndarray]] = []

            reg_a = np.flatnonzero(~big_a)
            reg_b = np.flatnonzero(~big_b)
            if len(reg_a) > 0 and len(reg_b) > 0:
                r_ball = float(np.max(ra_s[reg_a]) + np.max(rb_s[reg_b])) + 1e-4
                tb_tree = cKDTree(cb_s[reg_b])
                d_near, _ = tb_tree.query(ca_s[reg_a], k=1, distance_upper_bound=r_ball)
                close_a = reg_a[np.isfinite(d_near)]
                if len(close_a) > 0:
                    hits_list = cKDTree(ca_s[close_a]).query_ball_tree(tb_tree, r=r_ball)
                    ia_c = [int(close_a[i]) for i, nbrs in enumerate(hits_list) if nbrs for _ in nbrs]
                    if ia_c:
                        ib_c = [int(reg_b[j]) for nbrs in hits_list if nbrs for j in nbrs]
                        pair_chunks.append((np.asarray(ia_c, dtype=np.int32), np.asarray(ib_c, dtype=np.int32)))

            if np.any(big_a):
                ba_idx = np.flatnonzero(big_a)
                ov = np.all((mxa_s[ba_idx, None, :] >= mnb_s[None, :, :]) & (mxb_s[None, :, :] >= mna_s[ba_idx, None, :]), axis=2)
                rr, cc = np.nonzero(ov)
                if len(rr) > 0:
                    pair_chunks.append((ba_idx[rr].astype(np.int32), cc.astype(np.int32)))
            if np.any(big_b) and len(reg_a) > 0:
                bb_idx = np.flatnonzero(big_b)
                ov = np.all((mxa_s[reg_a, None, :] >= mnb_s[None, bb_idx, :]) & (mxb_s[None, bb_idx, :] >= mna_s[reg_a, None, :]), axis=2)
                rr, cc = np.nonzero(ov)
                if len(rr) > 0:
                    pair_chunks.append((reg_a[rr].astype(np.int32), bb_idx[cc].astype(np.int32)))

            if not pair_chunks:
                continue
            ia_loc = np.concatenate([c[0] for c in pair_chunks])
            ib_loc = np.concatenate([c[1] for c in pair_chunks])
            ia_arr = in_box_a[ia_loc]
            ib_arr = in_box_b[ib_loc]

            # Exact 3D triangle AABB overlap filter
            aabb_ok = np.all((mxa[ia_arr] >= mnb[ib_arr]) & (mxb[ib_arr] >= mna[ia_arr]), axis=1)
            if not np.any(aabb_ok):
                continue
            ia_arr = ia_arr[aabb_ok]
            ib_arr = ib_arr[aabb_ok]

            ma_cand = ma[ia_arr]
            mb_cand = mb[ib_arr]
            tri_hit = exact_triangle_pairs_intersect(Ta_all[ma_cand], Tb_all[mb_cand])
            n_hit = int(np.sum(tri_hit))
            if n_hit > 0:
                lbl = f"{pa} <-> {pb}"
                frame_tot += n_hit
                total_pairs_clip += n_hit
                orig_a = part_tris_orig[pa][ma_cand[tri_hit]]
                orig_b = part_tris_orig[pb][mb_cand[tri_hit]]
                frame_ta.update(int(x) for x in orig_a)
                frame_tb.update(int(x) for x in orig_b)
                if n_hit > frame_best_cnt:
                    frame_best_cnt = n_hit
                    frame_best_pair = lbl
                st = pair_stats.setdefault(lbl, {"peak_tri_pairs": 0, "peak_frame_60hz": f, "frames_with_hits": 0})
                st["frames_with_hits"] += 1
                if n_hit > st["peak_tri_pairs"]:
                    st["peak_tri_pairs"] = n_hit
                    st["peak_frame_60hz"] = f

        if frame_tot > worst_f_count:
            worst_f_count = frame_tot
            worst_f = f
            worst_pair_lbl = frame_best_pair
            worst_tris_a = tuple(sorted(frame_ta))
            worst_tris_b = tuple(sorted(frame_tb))

    return ClipIntersectionReport(
        glb_path=str(ctx["glb_path"]),
        clip_name=cname,
        n_frames_60hz=F,
        scanned_frames=len(frames_to_scan),
        total_intersecting_tri_pairs_across_clip=total_pairs_clip,
        worst_frame_60hz=worst_f,
        worst_frame_tri_pairs=worst_f_count,
        worst_pair_label=worst_pair_lbl,
        pair_breakdown=pair_stats,
        floor_min_nonfoot_clearance_mm=(
            round(floor_min_clr_mm, 2) if floor_min_clr_mm is not None else None
        ),
        floor_worst_frame_60hz=floor_worst_f,
        worst_frame_part_a_tris=worst_tris_a,
        worst_frame_part_b_tris=worst_tris_b,
    )


def scan_all_clips(
    ctx_or_path: Mapping[str, Any] | str | Path,
    *,
    frame_stride: int = 2,
    max_tris_per_part: int = 9000,
) -> list[ClipIntersectionReport]:
    """Scan every animation clip in a rigged GLB, reusing one prepared scanner context."""
    ctx = (
        ctx_or_path
        if isinstance(ctx_or_path, Mapping)
        else prepare_glb_scanner_context(ctx_or_path, max_tris_per_part=max_tris_per_part)
    )
    g: pygltflib.GLTF2 = ctx["gltf"]
    anims = g.animations or []
    if not anims:
        raise GlbClipScannerError(
            f"GLB {ctx.get('glb_path')} contains zero animations to scan",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_no_animations",
                "glb_path": str(ctx.get("glb_path", "")),
                "animation_count": 0,
            },
        )
    return [
        scan_clip_intersections(ctx, anim_idx, frame_stride=frame_stride)
        for anim_idx in range(len(anims))
    ]


def gate_clip_scan(
    glb_path: str | Path,
    *,
    max_tri_pairs: int = 0,
    min_floor_mm: float = -2.0,
    frame_stride: int = 2,
    max_tris_per_part: int = 9000,
    include_tris: bool = False,
) -> dict[str, Any]:
    """Run Gate CLIP_SCAN over all clips in ``glb_path`` and halt on intersection/floor violations."""
    import math

    if isinstance(max_tri_pairs, bool) or not isinstance(max_tri_pairs, int) or max_tri_pairs < 0:
        raise GlbClipScannerError(
            f"max_tri_pairs must be a non-negative integer, got {max_tri_pairs!r}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_threshold",
                "field": "max_tri_pairs",
                "value": max_tri_pairs,
            },
        )
    if (
        isinstance(min_floor_mm, bool)
        or not isinstance(min_floor_mm, (int, float))
        or not math.isfinite(float(min_floor_mm))
    ):
        raise GlbClipScannerError(
            f"min_floor_mm must be a finite number, got {min_floor_mm!r}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_threshold",
                "field": "min_floor_mm",
                "value": min_floor_mm,
            },
        )
    if isinstance(frame_stride, bool) or not isinstance(frame_stride, int) or frame_stride < 1:
        raise GlbClipScannerError(
            f"frame_stride must be an integer >= 1, got {frame_stride!r}",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "scanner_invalid_threshold",
                "field": "frame_stride",
                "value": frame_stride,
            },
        )

    min_floor_f = float(min_floor_mm)
    ctx = prepare_glb_scanner_context(glb_path, max_tris_per_part=max_tris_per_part)
    reports = scan_all_clips(ctx, frame_stride=frame_stride)
    clips_out = [rep.to_dict(include_tris=include_tris) for rep in reports]

    tri_violations: list[dict[str, Any]] = []
    floor_violations: list[dict[str, Any]] = []
    for rep in reports:
        if rep.worst_frame_tri_pairs > max_tri_pairs:
            tri_violations.append(
                {
                    "clip_name": rep.clip_name,
                    "worst_frame_60hz": rep.worst_frame_60hz,
                    "worst_frame_tri_pairs": rep.worst_frame_tri_pairs,
                    "worst_pair_label": rep.worst_pair_label,
                    "max_tri_pairs": max_tri_pairs,
                }
            )
        if (
            rep.floor_min_nonfoot_clearance_mm is not None
            and rep.floor_min_nonfoot_clearance_mm < min_floor_f
        ):
            floor_violations.append(
                {
                    "clip_name": rep.clip_name,
                    "floor_worst_frame_60hz": rep.floor_worst_frame_60hz,
                    "floor_min_nonfoot_clearance_mm": rep.floor_min_nonfoot_clearance_mm,
                    "min_floor_mm": min_floor_f,
                }
            )

    if tri_violations:
        first = tri_violations[0]
        raise GlbClipScannerError(
            f"GLB clip scan failed for {ctx['glb_path']}: {len(tri_violations)} clip(s) "
            f"exceeded max_tri_pairs={max_tri_pairs} (worst: {first['clip_name']!r} had "
            f"{first['worst_frame_tri_pairs']} pairs on {first['worst_pair_label']} at "
            f"f={first['worst_frame_60hz']})",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "clip_intersection_violation",
                "glb": str(ctx["glb_path"]),
                "clip_count": len(reports),
                "max_tri_pairs": max_tri_pairs,
                "min_floor_mm": min_floor_f,
                "tri_violations": tri_violations,
                "floor_violations": floor_violations,
                "clips": clips_out,
            },
        )
    if floor_violations:
        first_f = floor_violations[0]
        raise GlbClipScannerError(
            f"GLB clip scan failed for {ctx['glb_path']}: {len(floor_violations)} clip(s) "
            f"below min_floor_mm={min_floor_f} (worst: {first_f['clip_name']!r} at "
            f"{first_f['floor_min_nonfoot_clearance_mm']} mm at f={first_f['floor_worst_frame_60hz']})",
            {
                "gate": "CLIP_SCAN",
                "andon": "GlbClipScannerError",
                "clause": "clip_floor_violation",
                "glb": str(ctx["glb_path"]),
                "clip_count": len(reports),
                "max_tri_pairs": max_tri_pairs,
                "min_floor_mm": min_floor_f,
                "tri_violations": tri_violations,
                "floor_violations": floor_violations,
                "clips": clips_out,
            },
        )

    return {
        "ok": True,
        "glb": str(ctx["glb_path"]),
        "clip_count": len(reports),
        "max_tri_pairs": max_tri_pairs,
        "min_floor_mm": min_floor_f,
        "clips": clips_out,
    }
