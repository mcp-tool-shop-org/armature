"""Character rig readiness audit and multi-backend comparison (zero bpy).

Reuses armature_core.external_rig for GLB parsing, weight liveness, sockets,
morph targets, and sitelist mapping; computes GLB BIN SHA-256 and per-vertex
maximum nonzero WEIGHTS_0 influence count directly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

from .errors import ArmatureError
from .external_rig import (
    _decode_weights,
    _read_accessor,
    _read_glb,
    inspect_rigged_glb,
)

CORE_SPINE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("hips", "pelvis", "mixamorig:hips"),
    ("spine", "spine1", "mixamorig:spine", "mixamorig:spine1"),
    ("chest", "spine2", "mixamorig:spine2"),
    ("neck", "mixamorig:neck"),
    ("head", "mixamorig:head"),
)
CORE_ARM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("shoulder.l", "upper_arm_l", "mixamorig:leftarm", "mixamorig:leftshoulder"),
    ("shoulder.r", "upper_arm_r", "mixamorig:rightarm", "mixamorig:rightshoulder"),
    ("elbow.l", "forearm_l", "mixamorig:leftforearm"),
    ("elbow.r", "forearm_r", "mixamorig:rightforearm"),
    ("wrist.l", "hand_l", "mixamorig:lefthand"),
    ("wrist.r", "hand_r", "mixamorig:righthand"),
)
CORE_LEG_GROUPS: tuple[tuple[str, ...], ...] = (
    ("hip.l", "thigh_l", "mixamorig:leftupleg"),
    ("hip.r", "thigh_r", "mixamorig:rightupleg"),
    ("knee.l", "shin_l", "mixamorig:leftleg"),
    ("knee.r", "shin_r", "mixamorig:rightleg"),
    ("ankle.l", "foot_l", "mixamorig:leftfoot"),
    ("ankle.r", "foot_r", "mixamorig:rightfoot"),
)

_TIER_RANK: dict[str, int] = {
    "cutscene_ready": 3,
    "gameplay_hero": 2,
    "npc_locomotion": 1,
    "static_unrigged": 0,
}

_LEFT_RE = re.compile(r"^(.*?)(?:\.l|_l)$", re.IGNORECASE)
_RIGHT_RE = re.compile(r"^(.*?)(?:\.r|_r)$", re.IGNORECASE)
_MIXAMO_LEFT_RE = re.compile(r"^mixamorig:Left(.+)$")
_MIXAMO_RIGHT_RE = re.compile(r"^mixamorig:Right(.+)$")


class RigAuditError(ArmatureError):
    """Structured refusal raised when a rig audit input or threshold check fails."""

    @property
    def clause(self) -> str | None:
        return self.evidence.get("clause") if isinstance(self.evidence, dict) else None


def _side_split(name: str) -> tuple[str | None, str]:
    m = _MIXAMO_LEFT_RE.match(name)
    if m:
        return "L", f"mixamorig:{m.group(1).lower()}"
    m = _MIXAMO_RIGHT_RE.match(name)
    if m:
        return "R", f"mixamorig:{m.group(1).lower()}"
    m = _LEFT_RE.match(name)
    if m:
        return "L", m.group(1).lower()
    m = _RIGHT_RE.match(name)
    if m:
        return "R", m.group(1).lower()
    return None, name.lower()


def _compute_lr_symmetry(joint_names: list[str]) -> tuple[int, list[str]]:
    left_map: dict[str, str] = {}
    right_map: dict[str, str] = {}
    for name in joint_names:
        side, stem = _side_split(name)
        if side == "L":
            left_map[stem] = name
        elif side == "R":
            right_map[stem] = name
    paired_stems = set(left_map) & set(right_map)
    unmatched = sorted(
        [left_map[s] for s in set(left_map) - paired_stems]
        + [right_map[s] for s in set(right_map) - paired_stems]
    )
    return len(paired_stems), unmatched


def _compute_max_influences(gltf_obj: dict[str, Any], bin_bytes: bytes | None) -> int:
    max_inf = 0
    for mesh in gltf_obj.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "WEIGHTS_0" not in attrs:
                continue
            w_idx = int(attrs["WEIGHTS_0"])
            w_acc = gltf_obj["accessors"][w_idx]
            w_ct = int(w_acc.get("componentType", 0))
            w_raw = _read_accessor(gltf_obj, bin_bytes, w_idx)
            w_f = _decode_weights(w_raw, w_ct)
            if w_f.shape[0] == 0:
                continue
            counts = np.sum(w_f > 1e-6, axis=1)
            prim_max = int(np.max(counts))
            if prim_max > max_inf:
                max_inf = prim_max
    return max_inf


def _count_core_hits(joint_names: list[str], sitelist_map: dict[str, str]) -> dict[str, int]:
    low_names = {n.lower() for n in joint_names}
    canon_names = {v.lower() for v in sitelist_map.values()}
    all_names = low_names | canon_names

    def _hit_count(groups: tuple[tuple[str, ...], ...]) -> int:
        return sum(1 for grp in groups if any(alias in all_names for alias in grp))

    spine_hits = _hit_count(CORE_SPINE_GROUPS)
    arm_hits = _hit_count(CORE_ARM_GROUPS)
    leg_hits = _hit_count(CORE_LEG_GROUPS)
    return {
        "spine": spine_hits,
        "arms": arm_hits,
        "legs": leg_hits,
        "total": spine_hits + arm_hits + leg_hits,
    }


def _classify_tier(
    *,
    is_live: bool,
    joint_count: int,
    core_hits: dict[str, int],
    phalange_count: int,
    has_jaw: bool,
    has_eye_sockets: bool,
    morph_count: int,
    max_influences_ok: bool,
) -> tuple[str, list[str]]:
    gaps: list[str] = []
    if joint_count == 0 or not is_live:
        if joint_count == 0:
            gaps.append("missing_skin_or_joints")
        if not is_live:
            gaps.append("dead_zero_weight_binding")
        return "static_unrigged", gaps

    has_core_chains = (
        core_hits["spine"] >= 3
        and core_hits["arms"] >= 4
        and core_hits["legs"] >= 4
    )
    if not has_core_chains:
        if core_hits["spine"] < 3:
            gaps.append("incomplete_spine_chain")
        if core_hits["arms"] < 4:
            gaps.append("incomplete_arm_chains")
        if core_hits["legs"] < 4:
            gaps.append("incomplete_leg_chains")
        return "static_unrigged", gaps

    if not max_influences_ok:
        gaps.append("exceeds_max_vertex_influences")

    if phalange_count < 10:
        gaps.append(f"phalanges_below_hero_threshold({phalange_count}<10)")
        return "npc_locomotion", gaps

    if (
        core_hits["total"] >= 16
        and joint_count >= 20
        and phalange_count == 30
        and has_jaw
        and has_eye_sockets
        and morph_count >= 6
        and max_influences_ok
    ):
        return "cutscene_ready", gaps

    if joint_count < 20:
        gaps.append(f"joint_count_below_cutscene({joint_count}<20)")
    if phalange_count < 30:
        gaps.append(f"phalanges_below_cutscene({phalange_count}<30)")
    if not has_jaw:
        gaps.append("missing_jaw_node")
    if not has_eye_sockets:
        gaps.append("missing_eye_sockets")
    if morph_count < 6:
        gaps.append(f"morph_targets_below_cutscene({morph_count}<6)")
    return "gameplay_hero", gaps


def audit_character_rig(path: str | Path, *, max_influences: int = 4) -> dict[str, Any]:
    """Audit a single character GLB and classify its production readiness tier."""
    if max_influences < 1:
        raise RigAuditError(
            f"max_influences must be >= 1, got {max_influences}",
            {"gate": None, "andon": "RigAuditError", "clause": "invalid_max_influences", "value": max_influences},
        )
    p = Path(path)
    gltf_obj, bin_bytes = _read_glb(p)
    bin_sha256 = hashlib.sha256(bin_bytes).hexdigest() if bin_bytes is not None else None
    report = inspect_rigged_glb(p, allow_unskinned=True)

    joint_names: list[str] = list(report["joint_names"])
    weights = report["weights"]
    is_live = bool(weights["is_live"]) if isinstance(weights, dict) else False
    max_v_inf = _compute_max_influences(gltf_obj, bin_bytes) if report["skins"] > 0 else 0
    lr_paired, unmatched_side = _compute_lr_symmetry(joint_names)
    face_hands = report["hero_face_hands"]
    phalange_count = int(face_hands["phalange_count"])
    morph_count = int(report["morph_targets"]["count"])
    core_hits = _count_core_hits(joint_names, report["sitelist_mapping"])

    tier, gaps = _classify_tier(
        is_live=is_live,
        joint_count=int(report["joint_count"]),
        core_hits=core_hits,
        phalange_count=phalange_count,
        has_jaw=bool(face_hands["has_jaw"]),
        has_eye_sockets=bool(face_hands["has_eye_sockets"]),
        morph_count=morph_count,
        max_influences_ok=(max_v_inf <= max_influences),
    )

    return {
        "path": str(p),
        "tier": tier,
        "convention": report["convention"],
        "joint_count": int(report["joint_count"]),
        "lr_paired_joints": lr_paired,
        "unmatched_side_joints": unmatched_side,
        "phalange_count": phalange_count,
        "face_rig_summary": {
            "has_jaw": bool(face_hands["has_jaw"]),
            "has_eye_sockets": bool(face_hands["has_eye_sockets"]),
            "face_nodes": list(face_hands["face_nodes"]),
        },
        "morph_count": morph_count,
        "weight_liveness": weights,
        "max_vertex_influences": max_v_inf,
        "max_influences_limit": max_influences,
        "core_biped_hits": core_hits,
        "actionable_gaps": gaps,
        "bin_sha256": bin_sha256,
    }


def _score_tuple(entry: dict[str, Any]) -> tuple[int, int, int, int, int]:
    return (
        _TIER_RANK.get(entry["tier"], 0),
        int(entry["phalange_count"]),
        int(entry["morph_count"]),
        int(entry["lr_paired_joints"]),
        int(entry["joint_count"]),
    )


def compare_rigs(paths: list[str | Path], *, max_influences: int = 4) -> dict[str, Any]:
    """Audit multiple character GLBs and return a ranked comparison matrix."""
    if not paths:
        raise RigAuditError(
            "compare_rigs requires at least one GLB path",
            {"gate": None, "andon": "RigAuditError", "clause": "empty_paths"},
        )
    entries = [audit_character_rig(p, max_influences=max_influences) for p in paths]
    ranked = sorted(entries, key=_score_tuple, reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
    return {
        "count": len(ranked),
        "reference_backends": ["UniRig", "MPFB2", "Puppeteer", "MetaHuman"],
        "leader_path": ranked[0]["path"],
        "leader_tier": ranked[0]["tier"],
        "rigs": ranked,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit character GLB rig readiness and compare multiple backends."
    )
    parser.add_argument("--glb", action="append", required=True, help="GLB path (repeat for comparison).")
    parser.add_argument("--max-influences", type=int, default=4, help="Maximum allowed nonzero vertex weights.")
    parser.add_argument("--json-out", default=None, help="Optional JSON report output path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        if len(args.glb) == 1:
            payload: dict[str, Any] = audit_character_rig(args.glb[0], max_influences=args.max_influences)
        else:
            payload = compare_rigs(args.glb, max_influences=args.max_influences)
    except ArmatureError as exc:
        err_doc = {
            "error": str(exc),
            "evidence": getattr(exc, "evidence", None),
        }
        sys.stderr.write(json.dumps(err_doc, sort_keys=True) + "\n")
        return 2

    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
