"""Pure-NumPy GLB Linear Blend Skinning (LBS) FK deformation stress tester.

Reuses armature_core.glb.read_chunks without modifying existing modules.
Evaluates deterministic biped stress poses (idle_breathe, arm_raise_25,
arm_raise_45, stride_run) across armature_sitelist, Mixamo, and MPFB2 joint
naming conventions and emits JSON deformation metrics.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from .glb import MalformedGLB, read_chunks

COMPONENT_DTYPES: dict[int, np.dtype[Any]] = {
    5120: np.dtype("<i1"),
    5121: np.dtype("<u1"),
    5122: np.dtype("<i2"),
    5123: np.dtype("<u2"),
    5125: np.dtype("<u4"),
    5126: np.dtype("<f4"),
}

TYPE_COUNTS: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT4": 16,
}

# Canonical joint aliases spanning armature_sitelist, Mixamo, and MPFB2 conventions.
JOINT_ALIASES: dict[str, tuple[str, ...]] = {
    "hips": ("hips", "mixamorig:hips", "pelvis", "root"),
    "spine": ("spine", "mixamorig:spine", "spine01", "spine_01"),
    "chest": ("chest", "mixamorig:spine2", "mixamorig:spine1", "spine02", "spine_02", "upperchest"),
    "neck": ("neck", "mixamorig:neck", "neck01", "neck_01"),
    "head": ("head", "mixamorig:head"),
    "clavicle_l": ("clavicle_l", "shoulder_l", "shoulder.l", "mixamorig:leftshoulder", "clavicle.l"),
    "clavicle_r": ("clavicle_r", "shoulder_r", "shoulder.r", "mixamorig:rightshoulder", "clavicle.r"),
    "upper_arm_l": ("upper_arm_l", "upperarm_l", "arm_l", "upperarm.l", "upper_arm.l", "mixamorig:leftarm", "arm.l"),
    "upper_arm_r": ("upper_arm_r", "upperarm_r", "arm_r", "upperarm.r", "upper_arm.r", "mixamorig:rightarm", "arm.r"),
    "lower_arm_l": ("forearm_l", "lower_arm_l", "lowerarm_l", "elbow_l", "elbow.l", "forearm.l", "lower_arm.l", "mixamorig:leftforearm"),
    "lower_arm_r": ("forearm_r", "lower_arm_r", "lowerarm_r", "elbow_r", "elbow.r", "forearm.r", "lower_arm.r", "mixamorig:rightforearm"),
    "thigh_l": ("thigh_l", "upper_leg_l", "hip_l", "hip.l", "thigh.l", "upper_leg.l", "mixamorig:leftupleg"),
    "thigh_r": ("thigh_r", "upper_leg_r", "hip_r", "hip.r", "thigh.r", "upper_leg.r", "mixamorig:rightupleg"),
    "shin_l": ("shin_l", "calf_l", "lower_leg_l", "knee_l", "knee.l", "shin.l", "lower_leg.l", "mixamorig:leftleg"),
    "shin_r": ("shin_r", "calf_r", "lower_leg_r", "knee_r", "knee.r", "shin.r", "lower_leg.r", "mixamorig:rightleg"),
}

# Deterministic local Euler XYZ rotations (degrees) per canonical joint.
POSE_DEFS: dict[str, dict[str, tuple[float, float, float]]] = {
    "idle_breathe": {
        "spine": (2.5, 0.0, 0.0),
        "chest": (3.0, 0.0, 0.0),
        "clavicle_l": (0.0, 0.0, 2.0),
        "clavicle_r": (0.0, 0.0, -2.0),
        "head": (-2.0, 1.5, 0.0),
    },
    "arm_raise_25": {
        "upper_arm_l": (0.0, 0.0, 25.0),
        "upper_arm_r": (0.0, 0.0, -25.0),
    },
    "arm_raise_45": {
        "upper_arm_l": (0.0, 0.0, 45.0),
        "upper_arm_r": (0.0, 0.0, -45.0),
    },
    "stride_run": {
        "spine": (6.0, 8.0, 0.0),
        "chest": (4.0, 10.0, 0.0),
        "thigh_l": (30.0, 0.0, 0.0),
        "thigh_r": (-30.0, 0.0, 0.0),
        "shin_l": (-25.0, 0.0, 0.0),
        "shin_r": (-10.0, 0.0, 0.0),
        "upper_arm_l": (-25.0, 0.0, 5.0),
        "upper_arm_r": (25.0, 0.0, -5.0),
        "lower_arm_l": (-20.0, 0.0, 0.0),
        "lower_arm_r": (-20.0, 0.0, 0.0),
    },
}


def _quat_to_mat4(q: np.ndarray) -> np.ndarray:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n > 0.0:
        x, y, z, w = x / n, y / n, z / n, w / n
    m = np.eye(4, dtype=np.float64)
    m[0, 0] = 1.0 - 2.0 * (y * y + z * z)
    m[0, 1] = 2.0 * (x * y - z * w)
    m[0, 2] = 2.0 * (x * z + y * w)
    m[1, 0] = 2.0 * (x * y + z * w)
    m[1, 1] = 1.0 - 2.0 * (x * x + z * z)
    m[1, 2] = 2.0 * (y * z - x * w)
    m[2, 0] = 2.0 * (x * z - y * w)
    m[2, 1] = 2.0 * (y * z + x * w)
    m[2, 2] = 1.0 - 2.0 * (x * x + y * y)
    return m


def _euler_deg_to_mat4(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    mx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype=np.float64)
    my = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)
    return mz @ my @ mx


def _node_local_matrix(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape((4, 4), order="F")
    t = node.get("translation", [0.0, 0.0, 0.0])
    r = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    s = node.get("scale", [1.0, 1.0, 1.0])
    mt = np.eye(4, dtype=np.float64)
    mt[:3, 3] = np.array(t, dtype=np.float64)
    mr = _quat_to_mat4(np.array(r, dtype=np.float64))
    ms = np.diag([float(s[0]), float(s[1]), float(s[2]), 1.0])
    return mt @ mr @ ms


def _read_accessor(js_doc: dict[str, Any], bin_bytes: bytes, acc_idx: int) -> np.ndarray:
    accessors = js_doc.get("accessors") or []
    views = js_doc.get("bufferViews") or []
    if acc_idx < 0 or acc_idx >= len(accessors):
        raise SystemExit(f"ANDON: accessor index {acc_idx} out of range")
    acc = accessors[acc_idx]
    comp_type = int(acc["componentType"])
    acc_type = str(acc["type"])
    if comp_type not in COMPONENT_DTYPES or acc_type not in TYPE_COUNTS:
        raise SystemExit(f"ANDON: unsupported accessor format {comp_type}/{acc_type}")
    dtype = COMPONENT_DTYPES[comp_type]
    ncomp = TYPE_COUNTS[acc_type]
    count = int(acc["count"])
    bv = views[int(acc["bufferView"])]
    start = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    item_bytes = dtype.itemsize * ncomp
    stride = int(bv.get("byteStride") or item_bytes)
    if stride == item_bytes:
        arr = np.frombuffer(bin_bytes, dtype=dtype, count=count * ncomp, offset=start).copy()
        if ncomp > 1:
            arr = arr.reshape((count, ncomp))
    else:
        arr = np.empty((count, ncomp), dtype=dtype)
        for i in range(count):
            arr[i] = np.frombuffer(bin_bytes, dtype=dtype, count=ncomp, offset=start + i * stride)
        if ncomp == 1:
            arr = arr.reshape((count,))
    normalized = bool(acc.get("normalized", False))
    if normalized and comp_type == 5121:
        return arr.astype(np.float64) / 255.0
    if normalized and comp_type == 5123:
        return arr.astype(np.float64) / 65535.0
    return arr


def _match_joints(nodes: list[dict[str, Any]], joint_node_ids: list[int]) -> tuple[dict[str, int], list[str]]:
    name_to_node: dict[str, int] = {}
    for nid in joint_node_ids:
        raw_name = str(nodes[nid].get("name", "")).strip().lower()
        if raw_name:
            name_to_node[raw_name] = nid

    matched: dict[str, int] = {}
    unmatched: list[str] = []
    for canonical, aliases in JOINT_ALIASES.items():
        found: int | None = None
        for alias in aliases:
            if alias in name_to_node:
                found = name_to_node[alias]
                break
        if found is None:
            for alias in aliases:
                for node_name, nid in name_to_node.items():
                    if alias in node_name:
                        found = nid
                        break
                if found is not None:
                    break
        if found is not None:
            matched[canonical] = found
        else:
            unmatched.append(canonical)
    return matched, unmatched


def _compute_world_matrices(
    nodes: list[dict[str, Any]],
    local_overrides: dict[int, np.ndarray],
) -> list[np.ndarray]:
    parent_of: dict[int, int] = {}
    for idx, node in enumerate(nodes):
        for child in node.get("children") or []:
            parent_of[int(child)] = idx

    cache: dict[int, np.ndarray] = {}

    def solve(nid: int) -> np.ndarray:
        if nid in cache:
            return cache[nid]
        local = _node_local_matrix(nodes[nid])
        if nid in local_overrides:
            local = local @ local_overrides[nid]
        if nid in parent_of:
            world = solve(parent_of[nid]) @ local
        else:
            world = local
        cache[nid] = world
        return world

    return [solve(i) for i in range(len(nodes))]


def _sample_rigid_mask(
    js_doc: dict[str, Any],
    bin_bytes: bytes,
    prim: dict[str, Any],
    vert_count: int,
    metal_threshold: float,
) -> np.ndarray | None:
    if metal_threshold is None:
        return None
    materials = js_doc.get("materials") or []
    mat_idx = prim.get("material")
    if mat_idx is None or mat_idx < 0 or mat_idx >= len(materials):
        return np.zeros(vert_count, dtype=bool)
    pbr = materials[int(mat_idx)].get("pbrMetallicRoughness") or {}
    metallic_factor = float(pbr.get("metallicFactor", 1.0))
    mr_ref = pbr.get("metallicRoughnessTexture")
    attrs = prim.get("attributes") or {}
    if not isinstance(mr_ref, dict) or "TEXCOORD_0" not in attrs or "index" not in mr_ref:
        return np.full(vert_count, metallic_factor >= metal_threshold, dtype=bool)

    textures = js_doc.get("textures") or []
    images = js_doc.get("images") or []
    views = js_doc.get("bufferViews") or []
    tex_idx = int(mr_ref["index"])
    tex_obj = textures[tex_idx]
    if "source" in tex_obj and tex_obj["source"] is not None:
        img_idx = int(tex_obj["source"])
    else:
        webp_ext = (tex_obj.get("extensions") or {}).get("EXT_texture_webp") or {}
        if "source" not in webp_ext or webp_ext["source"] is None:
            return np.full(vert_count, metallic_factor >= metal_threshold, dtype=bool)
        img_idx = int(webp_ext["source"])
    from PIL import Image

    bv = views[int(images[img_idx]["bufferView"])]
    blob = bin_bytes[int(bv.get("byteOffset", 0)) : int(bv.get("byteOffset", 0)) + int(bv["byteLength"])]
    rgb = np.array(Image.open(io.BytesIO(blob)).convert("RGB"), dtype=np.float64) / 255.0
    h, w, _ = rgb.shape
    uvs = _read_accessor(js_doc, bin_bytes, int(attrs["TEXCOORD_0"])).astype(np.float64)
    px = np.clip(np.round(np.mod(uvs[:, 0], 1.0) * float(w - 1)).astype(np.int64), 0, w - 1)
    py = np.clip(np.round(np.mod(uvs[:, 1], 1.0) * float(h - 1)).astype(np.int64), 0, h - 1)
    metallic = rgb[py, px, 2] * metallic_factor
    return metallic >= metal_threshold


def _lbs_deform(
    positions: np.ndarray,
    joints: np.ndarray,
    weights: np.ndarray,
    skin_mats: np.ndarray,
) -> np.ndarray:
    vert_count = positions.shape[0]
    pos_h = np.ones((vert_count, 4), dtype=np.float64)
    pos_h[:, :3] = positions
    out = np.zeros((vert_count, 3), dtype=np.float64)
    for slot in range(4):
        j_ids = joints[:, slot].astype(np.int64)
        w = weights[:, slot]
        active = w > 0.0
        if not np.any(active):
            continue
        mats = skin_mats[j_ids[active]]
        pts = pos_h[active]
        transformed = np.einsum("nij,nj->ni", mats, pts)[:, :3]
        out[active] += w[active, None] * transformed
    return out


def _edge_metrics(
    rest_pos: np.ndarray,
    def_pos: np.ndarray,
    triangles: np.ndarray,
    rigid_mask: np.ndarray | None,
) -> dict[str, Any]:
    nan_count = int(np.count_nonzero(~np.isfinite(def_pos)))
    pos_delta = np.linalg.norm(np.where(np.isfinite(def_pos), def_pos - rest_pos, 0.0), axis=1)
    max_pos_delta = float(np.max(pos_delta)) if pos_delta.size > 0 else 0.0

    if triangles.shape[0] == 0:
        return {
            "nan_count": nan_count,
            "max_edge_stretch_ratio": 1.0,
            "p99_edge_stretch_ratio": 1.0,
            "severe_stretch_tri_frac": 0.0,
            "rigid_group_max_strain": 0.0 if rigid_mask is not None else None,
            "max_pos_delta_m": round(max_pos_delta, 6),
        }

    pairs = ((0, 1), (1, 2), (2, 0))
    tri_max_ratios = np.ones(triangles.shape[0], dtype=np.float64)
    all_valid_ratios: list[np.ndarray] = []
    rigid_max_strain = 0.0

    for a_i, b_i in pairs:
        va = triangles[:, a_i]
        vb = triangles[:, b_i]
        rest_len = np.linalg.norm(rest_pos[vb] - rest_pos[va], axis=1)
        def_len = np.linalg.norm(def_pos[vb] - def_pos[va], axis=1)
        valid = (rest_len >= 1e-6) & np.isfinite(def_len)
        ratio = np.ones(triangles.shape[0], dtype=np.float64)
        ratio[valid] = def_len[valid] / rest_len[valid]
        tri_max_ratios = np.maximum(tri_max_ratios, ratio)
        if np.any(valid):
            all_valid_ratios.append(ratio[valid])
        if rigid_mask is not None:
            rm = valid & rigid_mask[va] & rigid_mask[vb]
            if np.any(rm):
                strain = float(np.max(np.abs(ratio[rm] - 1.0)))
                rigid_max_strain = max(rigid_max_strain, strain)

    if all_valid_ratios:
        flat_ratios = np.concatenate(all_valid_ratios)
        max_ratio = float(np.max(flat_ratios))
        p99_ratio = float(np.percentile(flat_ratios, 99))
    else:
        max_ratio = 1.0
        p99_ratio = 1.0

    severe_frac = float(np.count_nonzero(tri_max_ratios > 1.6)) / float(triangles.shape[0])
    return {
        "nan_count": nan_count,
        "max_edge_stretch_ratio": round(max_ratio, 6),
        "p99_edge_stretch_ratio": round(p99_ratio, 6),
        "severe_stretch_tri_frac": round(severe_frac, 6),
        "rigid_group_max_strain": round(rigid_max_strain, 6) if rigid_mask is not None else None,
        "max_pos_delta_m": round(max_pos_delta, 6),
    }


def evaluate_glb_poses(
    glb_path: Path,
    pose_name: str = "all",
    rigid_metal_threshold: float | None = 0.55,
    gate_max_severe_frac: float | None = None,
) -> dict[str, Any]:
    """Run deterministic LBS FK stress poses on a skinned GLB."""
    try:
        js_doc, bin_bytes = read_chunks(str(glb_path))
    except MalformedGLB as exc:
        raise SystemExit(f"ANDON: malformed GLB: {exc}") from exc

    skins = js_doc.get("skins") or []
    meshes = js_doc.get("meshes") or []
    nodes = js_doc.get("nodes") or []
    if not skins:
        raise SystemExit("ANDON: GLB contains no skins")
    skin = skins[0]
    joint_node_ids = [int(j) for j in skin.get("joints") or []]
    if not joint_node_ids:
        raise SystemExit("ANDON: skin 0 defines no joints")

    if "inverseBindMatrices" in skin:
        ibm_raw = _read_accessor(js_doc, bin_bytes, int(skin["inverseBindMatrices"]))
        ibms = np.array(
            [m.reshape((4, 4), order="F") for m in ibm_raw.astype(np.float64)],
            dtype=np.float64,
        )
    else:
        ibms = np.tile(np.eye(4, dtype=np.float64), (len(joint_node_ids), 1, 1))

    matched_joints, unmatched_joints = _match_joints(nodes, joint_node_ids)

    target_poses = list(POSE_DEFS.keys()) if pose_name == "all" else [pose_name]
    for pname in target_poses:
        if pname not in POSE_DEFS:
            raise SystemExit(f"ANDON: unknown pose {pname!r}")

    prim_data: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]] = []
    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if not all(k in attrs for k in ("POSITION", "JOINTS_0", "WEIGHTS_0")):
                continue
            pos = _read_accessor(js_doc, bin_bytes, int(attrs["POSITION"])).astype(np.float64)
            j_arr = _read_accessor(js_doc, bin_bytes, int(attrs["JOINTS_0"])).astype(np.int64)
            w_arr = _read_accessor(js_doc, bin_bytes, int(attrs["WEIGHTS_0"])).astype(np.float64)
            if "indices" in prim:
                idx = _read_accessor(js_doc, bin_bytes, int(prim["indices"])).astype(np.int64)
                tris = idx.reshape((-1, 3))
            else:
                tris = np.arange((pos.shape[0] // 3) * 3, dtype=np.int64).reshape((-1, 3))
            rigid_mask = (
                _sample_rigid_mask(js_doc, bin_bytes, prim, pos.shape[0], rigid_metal_threshold)
                if rigid_metal_threshold is not None
                else None
            )
            prim_data.append((pos, j_arr, w_arr, tris, rigid_mask))

    if not prim_data:
        raise SystemExit("ANDON: GLB contains no skinned mesh primitives")

    pose_reports: dict[str, dict[str, Any]] = {}
    worst_severe = 0.0
    total_nans = 0

    for pname in target_poses:
        overrides: dict[int, np.ndarray] = {}
        for canonical, euler_deg in POSE_DEFS[pname].items():
            if canonical in matched_joints:
                overrides[matched_joints[canonical]] = _euler_deg_to_mat4(*euler_deg)

        world_mats = _compute_world_matrices(nodes, overrides)
        skin_mats = np.array(
            [world_mats[nid] @ ibms[j_i] for j_i, nid in enumerate(joint_node_ids)],
            dtype=np.float64,
        )

        all_nan = 0
        max_stretch = 1.0
        p99_stretch = 1.0
        severe_tris = 0
        total_tris = 0
        max_delta = 0.0
        rigid_strain: float | None = 0.0 if rigid_metal_threshold is not None else None

        for pos, j_arr, w_arr, tris, rigid_mask in prim_data:
            def_pos = _lbs_deform(pos, j_arr, w_arr, skin_mats)
            metrics = _edge_metrics(pos, def_pos, tris, rigid_mask)
            all_nan += int(metrics["nan_count"])
            max_stretch = max(max_stretch, float(metrics["max_edge_stretch_ratio"]))
            p99_stretch = max(p99_stretch, float(metrics["p99_edge_stretch_ratio"]))
            total_tris += int(tris.shape[0])
            severe_tris += round(float(metrics["severe_stretch_tri_frac"]) * tris.shape[0])
            max_delta = max(max_delta, float(metrics["max_pos_delta_m"]))
            if rigid_strain is not None and metrics["rigid_group_max_strain"] is not None:
                rigid_strain = max(rigid_strain, float(metrics["rigid_group_max_strain"]))

        severe_frac = float(severe_tris) / float(total_tris) if total_tris > 0 else 0.0
        worst_severe = max(worst_severe, severe_frac)
        total_nans += all_nan

        pose_reports[pname] = {
            "nan_count": all_nan,
            "max_edge_stretch_ratio": round(max_stretch, 6),
            "p99_edge_stretch_ratio": round(p99_stretch, 6),
            "severe_stretch_tri_frac": round(severe_frac, 6),
            "rigid_group_max_strain": round(rigid_strain, 6) if rigid_strain is not None else None,
            "max_pos_delta_m": round(max_delta, 6),
        }

    report = {
        "tool": "pose_check",
        "input": str(glb_path),
        "joint_count": len(joint_node_ids),
        "matched_joints": sorted(matched_joints.keys()),
        "unmatched_joints": sorted(unmatched_joints),
        "poses": pose_reports,
        "gate_max_severe_frac": gate_max_severe_frac,
    }

    if total_nans > 0:
        raise SystemExit(f"ANDON: non-finite vertex positions detected (nan_count={total_nans})")
    if gate_max_severe_frac is not None and worst_severe > gate_max_severe_frac:
        raise SystemExit(
            f"ANDON: severe_stretch_tri_frac {worst_severe:.6f} exceeds gate {gate_max_severe_frac:.6f}"
        )
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Pure-NumPy GLB LBS forward-kinematics deformation stress tester."
    )
    parser.add_argument("--glb", required=True, type=Path, help="Input skinned GLB path")
    parser.add_argument(
        "--pose",
        choices=("all", *POSE_DEFS.keys()),
        default="all",
        help="Stress pose to evaluate",
    )
    parser.add_argument(
        "--rigid-metal-threshold",
        type=float,
        default=0.55,
        help="Metallic threshold for rigid_group_max_strain",
    )
    parser.add_argument(
        "--gate-max-severe-frac",
        type=float,
        default=None,
        help="Exit non-zero with ANDON if severe_stretch_tri_frac exceeds threshold",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON report path")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.glb.is_file():
        raise SystemExit(f"ANDON: input GLB not found: {args.glb}")

    report = evaluate_glb_poses(
        glb_path=args.glb,
        pose_name=args.pose,
        rigid_metal_threshold=args.rigid_metal_threshold,
        gate_max_severe_frac=args.gate_max_severe_frac,
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    else:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
