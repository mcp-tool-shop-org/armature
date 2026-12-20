"""Inspect and adapt externally rigged glTF 2.0 GLB files (zero bpy, zero network).

Parses GLB JSON + BIN chunks directly with ``struct``, ``json``, and ``numpy`` to:

- read ``skins``, ``nodes``, ``JOINTS_0``, and ``WEIGHTS_0`` accessors (including
  ``FLOAT`` and normalized ``UNSIGNED_BYTE`` / ``UNSIGNED_SHORT`` glTF weights);
- verify weight liveness (detecting all-zero bone-heat failures and unnormalized rows);
- classify the incoming rig convention (``armature_sitelist``, ``mixamo``,
  ``generic_indexed``, or ``creature_multi_limb``);
- map Mixamo / biped joint aliases onto ``armature_core.sitelist`` canonical names
  while reporting creature limb, tail, and wing chains cleanly without refusing monsters;
- losslessly rewrite joint node names into a target convention while preserving the
  GLB ``BIN`` chunk byte-for-byte.

All refusals raise ``ExternalRigError(ArmatureError)`` with ``clause`` and structured
``evidence``; never bare ``assert``.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

import numpy as np

from . import sitelist
from .errors import ArmatureError

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

# glTF component types
CT_UNSIGNED_BYTE = 5121
CT_UNSIGNED_SHORT = 5123
CT_UNSIGNED_INT = 5125
CT_FLOAT = 5126

_TYPE_WIDTH = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}

_CT_DTYPE = {
    CT_UNSIGNED_BYTE: (np.uint8, 1),
    CT_UNSIGNED_SHORT: (np.uint16, 2),
    CT_UNSIGNED_INT: (np.uint32, 4),
    CT_FLOAT: (np.float32, 4),
}

_GENERIC_INDEXED_RE = re.compile(r"^(?:bone|joint|jnt|mixamorig)?[_\-.]?\d+$", re.IGNORECASE)
_FINGER_NAMES = ("thumb", "index", "middle", "ring", "pinky")
_PHALANGES_STD = tuple(
    f"{finger}_{seg}_{side}"
    for side in ("l", "r")
    for finger in _FINGER_NAMES
    for seg in (1, 2, 3)
)
_PHALANGES_FACET = tuple(
    f"finger_{side}_{finger}_{seg}"
    for side in ("l", "r")
    for finger in _FINGER_NAMES
    for seg in (0, 1, 2)
)
_FACE_NODE_NAMES = ("jaw", "socket_eye_l", "socket_eye_r")
_LEG_CHAIN_RE = re.compile(r"^(leg_(?:[lr]|\d+_[lr]))(?:_\d+)?$", re.IGNORECASE)
_ARM_CHAIN_RE = re.compile(r"^(arm_(?:upper_[lr]|lower_[lr]|\d+_[lr]))(?:_\d+)?$", re.IGNORECASE)
_TENTACLE_RE = re.compile(r"^tentacle_\d+(?:_\d+)?$", re.IGNORECASE)

#: Mixamo / common biped aliases mapped to canonical armature_core.sitelist bone names.
MIXAMO_TO_SITELIST = {
    "mixamorig:Hips": "hips",
    "mixamorig:Spine": "spine",
    "mixamorig:Spine1": "spine",
    "mixamorig:Spine2": "chest",
    "mixamorig:Neck": "neck",
    "mixamorig:Head": "head",
    "mixamorig:LeftShoulder": "shoulder.L",
    "mixamorig:RightShoulder": "shoulder.R",
    "mixamorig:LeftArm": "shoulder.L",
    "mixamorig:RightArm": "shoulder.R",
    "mixamorig:LeftForeArm": "elbow.L",
    "mixamorig:RightForeArm": "elbow.R",
    "mixamorig:LeftHand": "wrist.L",
    "mixamorig:RightHand": "wrist.R",
    "mixamorig:LeftUpLeg": "hip.L",
    "mixamorig:RightUpLeg": "hip.R",
    "mixamorig:LeftLeg": "knee.L",
    "mixamorig:RightLeg": "knee.R",
    "mixamorig:LeftFoot": "ankle.L",
    "mixamorig:RightFoot": "ankle.R",
    "mixamorig:LeftToeBase": "ankle.L",
    "mixamorig:RightToeBase": "ankle.R",
}

#: Lowercased generic biped aliases mapped to canonical armature_core.sitelist names.
BIPED_ALIAS_TO_SITELIST = {
    "hips": "hips",
    "pelvis": "hips",
    "spine": "spine",
    "spine1": "spine",
    "spine2": "chest",
    "chest": "chest",
    "neck": "neck",
    "head": "head",
    "nose": "nose",
    "eye.l": "eye.L",
    "eye.r": "eye.R",
    "ear.l": "ear.L",
    "ear.r": "ear.R",
    "upper_arm_l": "shoulder.L",
    "upper_arm_r": "shoulder.R",
    "clavicle_l": "shoulder.L",
    "clavicle_r": "shoulder.R",
    "forearm_l": "elbow.L",
    "forearm_r": "elbow.R",
    "hand_l": "wrist.L",
    "hand_r": "wrist.R",
    "thigh_l": "hip.L",
    "thigh_r": "hip.R",
    "shin_l": "knee.L",
    "shin_r": "knee.R",
    "foot_l": "ankle.L",
    "foot_r": "ankle.R",
    "toe_l": "ankle.L",
    "toe_r": "ankle.R",
}


class ExternalRigError(ArmatureError):
    """Refusal raised when an external rigged GLB fails structure or weight checks."""

    @property
    def clause(self) -> str | None:
        return self.evidence.get("clause") if isinstance(self.evidence, dict) else None


def _read_glb(path: str | Path) -> tuple[dict, bytes | None]:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ExternalRigError(
            f"cannot read GLB {p}: {exc}",
            {"gate": None, "andon": "ExternalRigError", "clause": "io_error", "path": str(p)},
        ) from exc

    if len(raw) < 12:
        raise ExternalRigError(
            f"GLB {p} is truncated ({len(raw)} bytes < 12)",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "corrupt_glb",
                "path": str(p),
                "size_bytes": len(raw),
            },
        )
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC:
        raise ExternalRigError(
            f"{p} is not a GLB (magic {magic:#x})",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "corrupt_glb",
                "path": str(p),
                "magic": hex(magic),
            },
        )
    if version != 2:
        raise ExternalRigError(
            f"{p} is glTF version {version}, expected 2",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "unsupported_gltf_version",
                "path": str(p),
                "version": version,
            },
        )
    if length > len(raw):
        raise ExternalRigError(
            f"{p} header length {length} exceeds file size {len(raw)}",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "corrupt_glb",
                "path": str(p),
                "header_length": length,
                "size_bytes": len(raw),
            },
        )

    offset = 12
    end = min(length, len(raw))
    gltf_obj = None
    bin_bytes = None
    while offset < end:
        if offset + 8 > end:
            raise ExternalRigError(
                f"{p} has truncated chunk header at offset {offset}",
                {
                    "gate": None,
                    "andon": "ExternalRigError",
                    "clause": "corrupt_glb",
                    "path": str(p),
                    "offset": offset,
                },
            )
        clen, ctype = struct.unpack_from("<II", raw, offset)
        offset += 8
        if offset + clen > end:
            raise ExternalRigError(
                f"{p} has truncated chunk body at offset {offset}",
                {
                    "gate": None,
                    "andon": "ExternalRigError",
                    "clause": "corrupt_glb",
                    "path": str(p),
                    "offset": offset,
                    "chunk_length": clen,
                },
            )
        payload = raw[offset : offset + clen]
        offset += clen
        if ctype == CHUNK_JSON:
            try:
                gltf_obj = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ExternalRigError(
                    f"{p} has invalid JSON chunk: {exc}",
                    {
                        "gate": None,
                        "andon": "ExternalRigError",
                        "clause": "corrupt_json",
                        "path": str(p),
                    },
                ) from exc
        elif ctype == CHUNK_BIN:
            bin_bytes = payload

    if not isinstance(gltf_obj, dict):
        raise ExternalRigError(
            f"{p} has no valid JSON chunk",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "missing_json_chunk",
                "path": str(p),
            },
        )
    return gltf_obj, bin_bytes


def _write_glb(path: str | Path, gltf_obj: dict, bin_bytes: bytes | None) -> None:
    json_raw = json.dumps(gltf_obj, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(json_raw) % 4)) % 4
    if pad:
        json_raw = json_raw + (b" " * pad)
    chunks = [(CHUNK_JSON, json_raw)]
    if bin_bytes is not None:
        bin_pad = (4 - (len(bin_bytes) % 4)) % 4
        if bin_pad:
            bin_bytes = bin_bytes + (b"\x00" * bin_pad)
        chunks.append((CHUNK_BIN, bin_bytes))
    total_len = 12 + sum(8 + len(payload) for _ct, payload in chunks)
    out = [struct.pack("<III", GLB_MAGIC, 2, total_len)]
    for ctype, payload in chunks:
        out.append(struct.pack("<II", len(payload), ctype))
        out.append(payload)
    Path(path).write_bytes(b"".join(out))


def _read_accessor(gltf_obj: dict, bin_bytes: bytes | None, acc_idx: int) -> np.ndarray:
    accessors = gltf_obj.get("accessors", [])
    bviews = gltf_obj.get("bufferViews", [])
    if acc_idx < 0 or acc_idx >= len(accessors):
        raise ExternalRigError(
            f"accessor index {acc_idx} out of range",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "invalid_accessor",
                "accessor_index": acc_idx,
            },
        )
    acc = accessors[acc_idx]
    bv_idx = acc.get("bufferView")
    if bv_idx is None or bv_idx < 0 or bv_idx >= len(bviews):
        raise ExternalRigError(
            f"accessor {acc_idx} references invalid bufferView {bv_idx}",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "invalid_buffer_view",
                "accessor_index": acc_idx,
                "buffer_view": bv_idx,
            },
        )
    if bin_bytes is None:
        raise ExternalRigError(
            "GLB has no BIN chunk for skinning accessor",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "missing_bin_chunk",
                "accessor_index": acc_idx,
            },
        )

    ct = acc.get("componentType")
    atype = acc.get("type")
    count = int(acc.get("count", 0))
    if ct not in _CT_DTYPE or atype not in _TYPE_WIDTH:
        raise ExternalRigError(
            f"unsupported accessor format componentType={ct} type={atype}",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "unsupported_accessor_format",
                "accessor_index": acc_idx,
                "component_type": ct,
                "type": atype,
            },
        )
    dtype, item_bytes = _CT_DTYPE[ct]
    width = _TYPE_WIDTH[atype]
    bv = bviews[bv_idx]
    byte_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    elem_bytes = item_bytes * width
    stride = int(bv.get("byteStride") or elem_bytes)

    needed = byte_offset + max(0, count - 1) * stride + elem_bytes if count > 0 else byte_offset
    if needed > len(bin_bytes):
        raise ExternalRigError(
            f"accessor {acc_idx} reads past BIN chunk ({needed} > {len(bin_bytes)})",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "corrupt_bin_bounds",
                "accessor_index": acc_idx,
                "needed_bytes": needed,
                "bin_bytes": len(bin_bytes),
            },
        )

    if count == 0:
        return np.zeros((0, width), dtype=dtype)
    if stride == elem_bytes:
        arr = np.frombuffer(bin_bytes, dtype=dtype, count=count * width, offset=byte_offset)
        return arr.reshape((count, width)).copy()

    out = np.empty((count, width), dtype=dtype)
    for i in range(count):
        off = byte_offset + i * stride
        out[i] = np.frombuffer(bin_bytes, dtype=dtype, count=width, offset=off)
    return out


def _decode_weights(arr: np.ndarray, component_type: int) -> np.ndarray:
    if component_type == CT_FLOAT:
        return arr.astype(np.float64)
    if component_type == CT_UNSIGNED_BYTE:
        return arr.astype(np.float64) / 255.0
    if component_type == CT_UNSIGNED_SHORT:
        return arr.astype(np.float64) / 65535.0
    raise ExternalRigError(
        f"unsupported WEIGHTS_0 componentType={component_type}",
        {
            "gate": None,
            "andon": "ExternalRigError",
            "clause": "unsupported_weight_type",
            "component_type": component_type,
        },
    )


def _detect_creature_chains(joint_names: list[str]) -> dict[str, list[str]]:
    spine = [n for n in joint_names if "spine" in n.lower()]
    neck = [n for n in joint_names if "neck" in n.lower()]
    tails = [n for n in joint_names if "tail" in n.lower()]
    wings = [n for n in joint_names if "wing" in n.lower()]
    front_legs = [n for n in joint_names if "front_leg" in n.lower() or "foreleg" in n.lower()]
    hind_legs = [n for n in joint_names if "hind_leg" in n.lower() or "back_leg" in n.lower()]
    legs = [
        n for n in joint_names
        if _LEG_CHAIN_RE.match(n) and "front_leg" not in n.lower() and "hind_leg" not in n.lower()
    ]
    arms = [n for n in joint_names if _ARM_CHAIN_RE.match(n)]
    tentacles = [n for n in joint_names if _TENTACLE_RE.match(n)]
    return {
        "spine": spine,
        "neck": neck,
        "tail": tails,
        "wings": wings,
        "front_legs": front_legs,
        "hind_legs": hind_legs,
        "legs": legs,
        "arms": arms,
        "tentacles": tentacles,
    }


def _count_distinct_chains(names: list[str], pattern: re.Pattern[str]) -> int:
    roots = set()
    for name in names:
        m = pattern.match(name)
        if m:
            roots.add(m.group(1).lower())
    return len(roots)


def _detect_exotic_subtype(creature_chains: dict[str, list[str]]) -> str | None:
    leg_chain_count = _count_distinct_chains(creature_chains["legs"], _LEG_CHAIN_RE)
    arm_chain_count = _count_distinct_chains(creature_chains["arms"], _ARM_CHAIN_RE)
    has_any_leg = bool(
        creature_chains["legs"] or creature_chains["front_legs"] or creature_chains["hind_legs"]
    )
    if leg_chain_count >= 6:
        return "arachnid"
    if arm_chain_count >= 4:
        return "multi_arm"
    if not has_any_leg and (len(creature_chains["spine"]) + len(creature_chains["tail"])) >= 8:
        return "serpentine"
    if creature_chains["tentacles"] and not has_any_leg:
        return "floating"
    return None


def _inspect_sockets(gltf_obj: dict) -> list[dict]:
    sockets: list[dict] = []
    for idx, node in enumerate(gltf_obj.get("nodes", [])):
        name = str(node.get("name") or "")
        extras = node.get("extras") or {}
        has_flag = isinstance(extras, dict) and extras.get("charter_socket") is True
        if name.startswith("socket_") or has_flag:
            sockets.append({
                "name": name,
                "node_index": idx,
                "has_charter_socket_flag": has_flag,
            })
    return sockets


def _inspect_morph_targets(gltf_obj: dict) -> dict:
    total = 0
    target_names: list[str] = []
    prim_counts: list[int] = []
    for mesh in gltf_obj.get("meshes", []):
        extras = mesh.get("extras") or {}
        names = extras.get("targetNames")
        if isinstance(names, list) and not target_names:
            target_names = [str(n) for n in names]
        for prim in mesh.get("primitives", []):
            cnt = len(prim.get("targets") or [])
            prim_counts.append(cnt)
            total += cnt
    return {
        "count": total,
        "target_names": target_names,
        "primitive_target_counts": prim_counts,
    }


def _inspect_hero_face_hands(gltf_obj: dict, joint_names: list[str]) -> dict:
    node_names = {str(n.get("name") or "") for n in gltf_obj.get("nodes", [])}
    joint_set = set(joint_names) | node_names
    std_hits = [n for n in _PHALANGES_STD if n in joint_set]
    facet_hits = [n for n in _PHALANGES_FACET if n in joint_set]
    if len(std_hits) >= len(facet_hits) and std_hits:
        conv = "standard"
        found = std_hits
    elif facet_hits:
        conv = "facet"
        found = facet_hits
    else:
        conv = None
        found = []
    face_nodes = [n for n in _FACE_NODE_NAMES if n in node_names]
    morphs = _inspect_morph_targets(gltf_obj)
    return {
        "phalange_count": len(found),
        "phalange_convention": conv,
        "has_all_30_phalanges": len(found) == 30,
        "face_nodes": face_nodes,
        "has_jaw": "jaw" in node_names,
        "has_eye_sockets": ("socket_eye_l" in node_names and "socket_eye_r" in node_names),
        "morph_targets": morphs,
    }


def _classify_convention(joint_names: list[str], creature_chains: dict[str, list[str]]) -> str:
    if not joint_names:
        return "generic_indexed"
    if any(n.startswith("mixamorig:") for n in joint_names):
        return "mixamo"
    if (
        creature_chains["tail"]
        or creature_chains["wings"]
        or creature_chains["front_legs"]
        or creature_chains["hind_legs"]
        or creature_chains["legs"]
        or creature_chains["arms"]
        or creature_chains["tentacles"]
        or _detect_exotic_subtype(creature_chains) is not None
    ):
        return "creature_multi_limb"
    sitelist_names = set(sitelist.ALL_NAMES)
    if any(n in sitelist_names for n in joint_names):
        return "armature_sitelist"
    generic_hits = sum(1 for n in joint_names if _GENERIC_INDEXED_RE.match(n.strip()))
    if generic_hits >= max(1, len(joint_names) // 2):
        return "generic_indexed"
    return "generic_indexed"


def _map_to_sitelist(name: str) -> str | None:
    if name in sitelist.ALL_NAMES:
        return name
    if name in MIXAMO_TO_SITELIST:
        return MIXAMO_TO_SITELIST[name]
    low = name.lower()
    if low in BIPED_ALIAS_TO_SITELIST:
        return BIPED_ALIAS_TO_SITELIST[low]
    return None


def inspect_rigged_glb(
    path: str | Path,
    *,
    norm_tol: float = 0.02,
    allow_unskinned: bool = False,
) -> dict:
    """Inspect a rigged GLB's skins, weights, naming convention, sockets, and sitelist mapping."""
    gltf_obj, bin_bytes = _read_glb(path)
    sockets = _inspect_sockets(gltf_obj)
    morph_targets = _inspect_morph_targets(gltf_obj)
    skins = gltf_obj.get("skins", [])
    if not skins:
        if allow_unskinned:
            empty_chains = _detect_creature_chains([])
            return {
                "path": str(path),
                "skins": 0,
                "joint_count": 0,
                "joint_indices": [],
                "joint_names": [],
                "convention": "socket_asset",
                "sitelist_mapping": {},
                "creature_chains": empty_chains,
                "exotic_subtype": None,
                "sockets": sockets,
                "morph_targets": morph_targets,
                "hero_face_hands": _inspect_hero_face_hands(gltf_obj, []),
                "weights": None,
                "bin_bytes": 0 if bin_bytes is None else len(bin_bytes),
            }
        raise ExternalRigError(
            f"{path} contains no glTF skins",
            {"gate": None, "andon": "ExternalRigError", "clause": "missing_skin", "path": str(path), "skins": 0},
        )
    nodes = gltf_obj.get("nodes", [])
    joint_indices: list[int] = []
    seen = set()
    for skin in skins:
        for j in skin.get("joints", []):
            if j not in seen:
                if j < 0 or j >= len(nodes):
                    raise ExternalRigError(
                        f"skin references out-of-range node index {j}",
                        {
                            "gate": None,
                            "andon": "ExternalRigError",
                            "clause": "invalid_joint_index",
                            "path": str(path),
                            "joint_index": j,
                            "node_count": len(nodes),
                        },
                    )
                seen.add(j)
                joint_indices.append(j)
    if not joint_indices:
        raise ExternalRigError(
            f"{path} skin contains zero joints",
            {"gate": None, "andon": "ExternalRigError", "clause": "empty_skin", "path": str(path)},
        )

    joint_names = [str(nodes[j].get("name") or "") for j in joint_indices]
    total_vertices = 0
    zero_weight_vertices = 0
    unnormalized_vertices = 0
    weight_component_types: set[int] = set()
    has_skin_attrs = False

    for mesh in gltf_obj.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                continue
            has_skin_attrs = True
            j_idx = int(attrs["JOINTS_0"])
            w_idx = int(attrs["WEIGHTS_0"])
            # Validate JOINTS_0 bounds as well
            _read_accessor(gltf_obj, bin_bytes, j_idx)
            w_acc = gltf_obj["accessors"][w_idx]
            w_ct = int(w_acc.get("componentType", 0))
            weight_component_types.add(w_ct)
            w_raw = _read_accessor(gltf_obj, bin_bytes, w_idx)
            w_f = _decode_weights(w_raw, w_ct)
            if w_f.shape[0] == 0:
                continue
            sums = w_f.sum(axis=1)
            total_vertices += int(w_f.shape[0])
            zero_mask = sums <= 1e-8
            zero_weight_vertices += int(zero_mask.sum())
            unnorm_mask = (~zero_mask) & (np.abs(sums - 1.0) > norm_tol)
            unnormalized_vertices += int(unnorm_mask.sum())

    if not has_skin_attrs:
        raise ExternalRigError(
            f"{path} has no primitive with both JOINTS_0 and WEIGHTS_0",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "missing_skin_attributes",
                "path": str(path),
            },
        )

    dead_binding = total_vertices == 0 or zero_weight_vertices == total_vertices
    creature_chains = _detect_creature_chains(joint_names)
    convention = _classify_convention(joint_names, creature_chains)

    sitelist_mapping: dict[str, str] = {}
    for name in joint_names:
        canon = _map_to_sitelist(name)
        if canon is not None:
            sitelist_mapping[name] = canon

    return {
        "path": str(path),
        "skins": len(skins),
        "joint_count": len(joint_indices),
        "joint_indices": joint_indices,
        "joint_names": joint_names,
        "convention": convention,
        "sitelist_mapping": sitelist_mapping,
        "creature_chains": creature_chains,
        "exotic_subtype": _detect_exotic_subtype(creature_chains),
        "sockets": sockets,
        "morph_targets": morph_targets,
        "hero_face_hands": _inspect_hero_face_hands(gltf_obj, joint_names),
        "weights": {
            "total_vertices": total_vertices,
            "zero_weight_vertices": zero_weight_vertices,
            "unnormalized_vertices": unnormalized_vertices,
            "component_types": sorted(weight_component_types),
            "all_weights_zero": dead_binding,
            "is_live": not dead_binding,
        },
        "bin_bytes": 0 if bin_bytes is None else len(bin_bytes),
    }


def inspect_socket_asset_glb(path: str | Path, *, norm_tol: float = 0.02) -> dict:
    """Inspect a GLB allowing unskinned socket assets (vehicles, props, wearables)."""
    return inspect_rigged_glb(path, norm_tol=norm_tol, allow_unskinned=True)


def adapt_rigged_glb(
    in_path: str | Path,
    out_path: str | Path,
    target_convention: str = "armature",
) -> dict:
    """Rewrite joint node names losslessly while keeping the BIN chunk byte-identical.

    Raises ``ExternalRigError`` on corrupt GLB, missing skin, or dead zero-weight binding.
    """
    if target_convention not in ("armature", "mixamo"):
        raise ExternalRigError(
            f"unsupported target_convention={target_convention!r}",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "unknown_convention",
                "target_convention": target_convention,
            },
        )
    report = inspect_rigged_glb(in_path)
    if report["weights"]["all_weights_zero"]:
        raise ExternalRigError(
            f"{in_path} has dead zero-weight skin binding (0 live vertices)",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "dead_zero_weight_binding",
                "path": str(in_path),
                "total_vertices": report["weights"]["total_vertices"],
                "zero_weight_vertices": report["weights"]["zero_weight_vertices"],
            },
        )

    gltf_obj, bin_bytes = _read_glb(in_path)
    updated = json.loads(json.dumps(gltf_obj))
    nodes = updated.get("nodes", [])
    used_names: set[str] = set()
    renamed: dict[str, str] = {}

    rev_mixamo = {v: k for k, v in MIXAMO_TO_SITELIST.items()}

    for j_idx in report["joint_indices"]:
        old_name = str(nodes[j_idx].get("name") or "")
        if target_convention == "armature":
            cand = report["sitelist_mapping"].get(old_name, old_name)
        else:
            canon = report["sitelist_mapping"].get(old_name)
            cand = rev_mixamo.get(canon, old_name) if canon else old_name

        # Preserve uniqueness across all joints (e.g. Mixamo Spine+Spine1 or Arm+Shoulder)
        new_name = cand if cand else old_name
        if new_name in used_names:
            new_name = old_name if old_name not in used_names else f"{cand}_{j_idx}"
        used_names.add(new_name)
        nodes[j_idx]["name"] = new_name
        renamed[old_name] = new_name

    in_bin_sha = hashlib.sha256(bin_bytes).hexdigest() if bin_bytes is not None else None
    _write_glb(out_path, updated, bin_bytes)
    _out_obj, out_bin = _read_glb(out_path)
    out_bin_sha = hashlib.sha256(out_bin).hexdigest() if out_bin is not None else None
    if in_bin_sha != out_bin_sha:
        raise ExternalRigError(
            f"BIN chunk SHA-256 changed while adapting {in_path} -> {out_path}",
            {
                "gate": None,
                "andon": "ExternalRigError",
                "clause": "bin_sha256_mismatch",
                "in_path": str(in_path),
                "out_path": str(out_path),
                "in_sha256": in_bin_sha,
                "out_sha256": out_bin_sha,
            },
        )
    return {
        "in_path": str(in_path),
        "out_path": str(out_path),
        "source_convention": report["convention"],
        "target_convention": target_convention,
        "joint_count": report["joint_count"],
        "renamed": renamed,
        "bin_bytes": 0 if bin_bytes is None else len(bin_bytes),
        "bin_sha256": in_bin_sha,
    }
