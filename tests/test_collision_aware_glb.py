# SPDX-License-Identifier: MIT
"""Unit, synthetic-GLB, and optional banked-GLB integration tests for self_collision_ik.py and garment_sim.py."""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import pygltflib
import pytest
from armature_core import garment_sim as GS
from armature_core import glb_clip_scanner as GCS
from armature_core import gltf_multiclip_baker as GMB
from armature_core import mocap_glb_retarget as MGR
from armature_core import self_collision_ik as SCI
from armature_core import sprint86_pose_compiler as SPC
from armature_core.errors import ArmatureError

WARDEN_GLB_ENV = "ARMATURE_WARDEN_GLB"
_WARDEN_ENV_VAL = os.environ.get(WARDEN_GLB_ENV, "").strip()
WARDEN_GLB: Path | None = Path(_WARDEN_ENV_VAL) if _WARDEN_ENV_VAL else None

_SKIP_NO_WARDEN = pytest.mark.skipif(
    WARDEN_GLB is None or not WARDEN_GLB.is_file(),
    reason=(
        f"Optional hero GLB fixture missing (ARMATURE_WARDEN_GLB={_WARDEN_ENV_VAL or '<unset>'}); "
        "set ARMATURE_WARDEN_GLB to a valid local hero GLB file path"
    ),
)


# ---------------------------------------------------------------------------
# Hermetic Synthetic Skinned Humanoid GLB Builder (Pure NumPy + pygltflib)
# ---------------------------------------------------------------------------


def _append_tube(
    verts_list: list[np.ndarray],
    tris_list: list[np.ndarray],
    j_list: list[np.ndarray],
    w_list: list[np.ndarray],
    centers: np.ndarray,
    radii: np.ndarray,
    ring_joints: list[tuple[int, int, float]],
    *,
    n_circ: int = 16,
    invert_winding: bool = False,
) -> tuple[int, int]:
    """Append a closed circumferential tube along `centers` (M, 3) with per-ring skinning."""
    base = sum(len(v) for v in verts_list)
    m = len(centers)
    angles = np.linspace(0.0, 2.0 * math.pi, n_circ, endpoint=False)
    v_ring = np.zeros((m, n_circ, 3), dtype=np.float32)
    j_ring = np.zeros((m, n_circ, 4), dtype=np.uint16)
    w_ring = np.zeros((m, n_circ, 4), dtype=np.float32)

    for i in range(m):
        tang = (centers[i + 1] - centers[i]) if i < m - 1 else (centers[i] - centers[i - 1])
        tn = float(np.linalg.norm(tang))
        t_u = np.array([0.0, 1.0, 0.0], dtype=np.float64) if tn < 1e-9 else (tang / tn)
        up = np.array([1.0, 0.0, 0.0], dtype=np.float64) if abs(float(t_u[2])) > 0.9 else np.array([0.0, 0.0, 1.0], dtype=np.float64)
        b1 = np.cross(up, t_u)
        b1 /= max(float(np.linalg.norm(b1)), 1e-12)
        b2 = np.cross(t_u, b1)
        r = float(radii[i])
        ja, jb, wa = ring_joints[i]
        wb_val = 1.0 - float(wa)
        for k, ang in enumerate(angles):
            v_ring[i, k] = (centers[i] + r * (math.cos(float(ang)) * b1 + math.sin(float(ang)) * b2)).astype(np.float32)
            if wb_val <= 1e-6 or ja == jb:
                j_ring[i, k] = [ja, 0, 0, 0]
                w_ring[i, k] = [1.0, 0.0, 0.0, 0.0]
            else:
                j_ring[i, k] = [ja, jb, 0, 0]
                w_ring[i, k] = [float(wa), float(wb_val), 0.0, 0.0]

    tris: list[list[int]] = []
    for i in range(m - 1):
        for k in range(n_circ):
            kn = (k + 1) % n_circ
            a = base + i * n_circ + k
            b = base + i * n_circ + kn
            c = base + (i + 1) * n_circ + k
            d = base + (i + 1) * n_circ + kn
            if invert_winding:
                tris.append([a, d, b])
                tris.append([a, c, d])
            else:
                tris.append([a, b, d])
                tris.append([a, d, c])

    verts_list.append(v_ring.reshape(-1, 3))
    tris_list.append(np.asarray(tris, dtype=np.uint32))
    j_list.append(j_ring.reshape(-1, 4))
    w_list.append(w_ring.reshape(-1, 4))
    return base, base + m * n_circ


def _build_synthetic_humanoid_glb(tmp_path: Path, filename: str = "synth_humanoid.glb") -> tuple[Path, dict[str, tuple[int, int]]]:
    """Build a fast (~1.5k vert), self-contained canonical skinned humanoid GLB in `tmp_path`
    with torso, outer + inner coat skirt, legs, arms, 5-finger hands, disconnected rigid pauldrons,
    disconnected contaminated steel bracers, and a disconnected coat/thigh split hip buckle.
    """
    # Joint hierarchy: (name, world_pos, parent_name)
    joint_defs: list[tuple[str, list[float], str | None]] = [
        ("hips", [0.0, 0.96, 0.0], None),
        ("spine", [0.0, 1.09, 0.0], "hips"),
        ("spine1", [0.0, 1.22, 0.0], "spine"),
        ("chest", [0.0, 1.36, 0.0], "spine1"),
        ("neck", [0.0, 1.52, 0.0], "chest"),
        ("head", [0.0, 1.66, 0.0], "neck"),
        ("coat_skirt_01", [0.0, 0.84, 0.0], "hips"),
        ("thigh_l", [+0.095, 0.92, 0.0], "hips"),
        ("shin_l", [+0.095, 0.49, 0.0], "thigh_l"),
        ("foot_l", [+0.095, 0.08, 0.0], "shin_l"),
        ("toe_l", [+0.095, 0.01, +0.135], "foot_l"),
        ("thigh_r", [-0.095, 0.92, 0.0], "hips"),
        ("shin_r", [-0.095, 0.49, 0.0], "thigh_r"),
        ("foot_r", [-0.095, 0.08, 0.0], "shin_r"),
        ("toe_r", [-0.095, 0.01, +0.135], "foot_r"),
        ("clavicle_l", [+0.075, 1.43, 0.0], "chest"),
        ("upper_arm_l", [+0.20, 1.42, 0.0], "clavicle_l"),
        ("forearm_l", [+0.31, 1.20, -0.02], "upper_arm_l"),
        ("hand_l", [+0.37, 1.01, +0.02], "forearm_l"),
        ("clavicle_r", [-0.075, 1.43, 0.0], "chest"),
        ("upper_arm_r", [-0.20, 1.42, 0.0], "clavicle_r"),
        ("forearm_r", [-0.31, 1.20, -0.02], "upper_arm_r"),
        ("hand_r", [-0.37, 1.01, +0.02], "forearm_r"),
    ]
    # 5-finger phalanges per hand (thumb medial-forward, index..pinky descending -Y)
    finger_offsets_z = {"index": +0.032, "middle": +0.010, "ring": -0.012, "pinky": -0.034}
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        h_pos = [sgn * 0.37, 1.01, 0.02]
        # Thumb
        joint_defs.append((f"finger_{side}_thumb_0", [h_pos[0] - sgn * 0.012, h_pos[1] - 0.045, h_pos[2] + 0.038], f"hand_{side}"))
        joint_defs.append((f"finger_{side}_thumb_1", [h_pos[0] - sgn * 0.016, h_pos[1] - 0.075, h_pos[2] + 0.052], f"finger_{side}_thumb_0"))
        joint_defs.append((f"finger_{side}_thumb_2", [h_pos[0] - sgn * 0.018, h_pos[1] - 0.100, h_pos[2] + 0.060], f"finger_{side}_thumb_1"))
        for fname, dz in finger_offsets_z.items():
            joint_defs.append((f"finger_{side}_{fname}_0", [h_pos[0] + sgn * 0.010, h_pos[1] - 0.115, h_pos[2] + dz], f"hand_{side}"))
            joint_defs.append((f"finger_{side}_{fname}_1", [h_pos[0] + sgn * 0.012, h_pos[1] - 0.145, h_pos[2] + dz], f"finger_{side}_{fname}_0"))
            joint_defs.append((f"finger_{side}_{fname}_2", [h_pos[0] + sgn * 0.014, h_pos[1] - 0.170, h_pos[2] + dz], f"finger_{side}_{fname}_1"))

    name_to_idx = {nm: i for i, (nm, _, _) in enumerate(joint_defs)}
    world_pos = {nm: np.asarray(pos, dtype=np.float64) for nm, pos, _ in joint_defs}
    children_map: dict[int, list[int]] = {i: [] for i in range(len(joint_defs))}
    for i, (_nm, _pos, parent_nm) in enumerate(joint_defs):
        if parent_nm is not None:
            children_map[name_to_idx[parent_nm]].append(i)

    nodes: list[pygltflib.Node] = []
    ibms = np.zeros((len(joint_defs), 4, 4), dtype=np.float32)
    for i, (nm, pos, parent_nm) in enumerate(joint_defs):
        t_loc = world_pos[nm] if parent_nm is None else (world_pos[nm] - world_pos[parent_nm])
        nodes.append(
            pygltflib.Node(
                name=nm,
                translation=[float(x) for x in t_loc],
                rotation=[0.0, 0.0, 0.0, 1.0],
                scale=[1.0, 1.0, 1.0],
                children=children_map[i] if children_map[i] else None,
            )
        )
        wb = np.eye(4, dtype=np.float64)
        wb[:3, 3] = world_pos[nm]
        ibms[i] = np.linalg.inv(wb).astype(np.float32)

    verts_list: list[np.ndarray] = []
    tris_list: list[np.ndarray] = []
    j_list: list[np.ndarray] = []
    w_list: list[np.ndarray] = []
    spans: dict[str, tuple[int, int]] = {}

    # 1. Main torso + outer coat skirt (connected single body component, outward normals)
    # y goes 0.54 -> 1.44: lower rings [0.54..0.92] are coat_skirt_01, upper rings [0.96..1.44] are hips/spine/chest
    ys_body = np.array([0.54, 0.62, 0.70, 0.78, 0.85, 0.91, 0.96, 1.08, 1.22, 1.36, 1.44], dtype=np.float64)
    rs_body = np.array([0.215, 0.210, 0.205, 0.200, 0.195, 0.190, 0.160, 0.150, 0.155, 0.160, 0.145], dtype=np.float64)
    c_body = np.column_stack([np.zeros_like(ys_body), ys_body, np.zeros_like(ys_body)])
    rj_body = [
        (name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0),
        (name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0),
        (name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0),
        (name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0),
        (name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0),
        (name_to_idx["coat_skirt_01"], name_to_idx["hips"], 0.85),
        (name_to_idx["hips"], name_to_idx["spine"], 0.80),
        (name_to_idx["spine"], name_to_idx["spine1"], 0.70),
        (name_to_idx["spine1"], name_to_idx["chest"], 0.70),
        (name_to_idx["chest"], name_to_idx["chest"], 1.0),
        (name_to_idx["chest"], name_to_idx["neck"], 0.80),
    ]
    spans["body_and_coat"] = _append_tube(
        verts_list, tris_list, j_list, w_list, c_body, rs_body, rj_body, n_circ=24, invert_winding=True
    )

    # 2. Inner coat lining (inward-facing normals at r=0.175 inside outer coat -> filtered by OuterShellClearanceCache!)
    ys_lin = np.linspace(0.56, 0.90, 6)
    c_lin = np.column_stack([np.zeros_like(ys_lin), ys_lin, np.zeros_like(ys_lin)])
    rj_lin = [(name_to_idx["coat_skirt_01"], name_to_idx["coat_skirt_01"], 1.0)] * len(ys_lin)
    spans["inner_lining"] = _append_tube(
        verts_list, tris_list, j_list, w_list, c_lin, np.full(len(ys_lin), 0.175), rj_lin, n_circ=18, invert_winding=False
    )

    # 3. Left & Right legs (thigh -> shin -> foot), with top seam bridge to coat to create a sharp coat-vs-thigh cliff
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        ys_leg = np.array([0.00, 0.12, 0.30, 0.49, 0.62, 0.74, 0.84, 0.91], dtype=np.float64)
        c_leg = np.column_stack([np.full_like(ys_leg, sgn * 0.095), ys_leg, np.zeros_like(ys_leg)])
        r_leg = np.array([0.055, 0.050, 0.055, 0.060, 0.068, 0.072, 0.074, 0.072], dtype=np.float64)
        rj_leg = [
            (name_to_idx[f"foot_{side}"], name_to_idx[f"foot_{side}"], 1.0),
            (name_to_idx[f"foot_{side}"], name_to_idx[f"shin_{side}"], 0.70),
            (name_to_idx[f"shin_{side}"], name_to_idx[f"shin_{side}"], 1.0),
            (name_to_idx[f"shin_{side}"], name_to_idx[f"thigh_{side}"], 0.50),
            (name_to_idx[f"thigh_{side}"], name_to_idx[f"thigh_{side}"], 1.0),
            (name_to_idx[f"thigh_{side}"], name_to_idx[f"thigh_{side}"], 1.0),
            (name_to_idx[f"thigh_{side}"], name_to_idx[f"thigh_{side}"], 1.0),
            # Sharp 1-edge coat/thigh cliff at top ring (y=0.91) so purify_coat_and_buckle_weights diffuses it!
            (name_to_idx["coat_skirt_01"], name_to_idx[f"thigh_{side}"], 0.85),
        ]
        spans[f"leg_{side}"] = _append_tube(
            verts_list, tris_list, j_list, w_list, c_leg, r_leg, rj_leg, n_circ=12, invert_winding=True
        )

    # 4. Left & Right continuous arm + forearm + wrist skin + finger tubes (attached to main component via weld edge)
    body_top_v = spans["body_and_coat"][1] - 1
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        p_ua = world_pos[f"upper_arm_{side}"]
        p_fa = world_pos[f"forearm_{side}"]
        p_hd = world_pos[f"hand_{side}"]
        p_fg = world_pos[f"finger_{side}_middle_0"]
        p_ft = world_pos[f"finger_{side}_middle_2"]
        c_arm = np.vstack([
            p_ua,
            0.5 * (p_ua + p_fa),
            p_fa,
            p_fa + 0.30 * (p_hd - p_fa),
            p_fa + 0.65 * (p_hd - p_fa),
            p_fa + 1.12 * (p_hd - p_fa),  # cuff mouth / relocated wrist pivot
            p_fa + 1.24 * (p_hd - p_fa),  # wrist/palm skin (forearm_twist <-> hand, zero finger weight!)
            p_fg,
            p_ft,
        ])
        r_arm = np.array([0.048, 0.045, 0.040, 0.038, 0.036, 0.034, 0.033, 0.024, 0.016], dtype=np.float64)
        j_ua = name_to_idx[f"upper_arm_{side}"]
        j_fa = name_to_idx[f"forearm_{side}"]
        j_hd = name_to_idx[f"hand_{side}"]
        j_fg = name_to_idx[f"finger_{side}_middle_0"]
        rj_arm = [
            (j_ua, j_ua, 1.0),
            (j_ua, j_fa, 0.70),
            (j_fa, j_ua, 0.80),
            (j_fa, j_fa, 1.0),
            (j_fa, j_fa, 1.0),
            (j_hd, j_fa, 0.60),
            (j_hd, j_hd, 1.0),
            (j_fg, j_hd, 0.75),
            (j_fg, j_fg, 1.0),
        ]
        arm_span = _append_tube(
            verts_list, tris_list, j_list, w_list, c_arm, r_arm, rj_arm, n_circ=10, invert_winding=True
        )
        spans[f"arm_{side}"] = arm_span
        # Connect arm tube to main torso component so connected_components places body+arms in main_comp
        tris_list.append(np.array([[body_top_v, arm_span[0], arm_span[0] + 1]], dtype=np.uint32))

        # 5. Disconnected rigid steel pauldron component (|x| > 0.10, y_min >= 1.36, >= 20 verts)
        ys_pl = np.linspace(1.39, 1.48, 4)
        c_pl = np.column_stack([np.full(4, sgn * 0.22), ys_pl, np.zeros(4)])
        rj_pl = [(j_ua, j_ua, 1.0)] * 4
        spans[f"pauldron_{side}"] = _append_tube(
            verts_list, tris_list, j_list, w_list, c_pl, np.full(4, 0.042), rj_pl, n_circ=8, invert_winding=True
        )

        # 6. Disconnected rigid steel bracer component (|x| > 0.20, y in [0.965, 1.24], >= 20 verts)
        # Intentionally contaminated 70% forearm + 30% hand so purify_bracer_and_pauldron_weights_v11 scrubs it!
        ts_br = np.linspace(0.35, 0.80, 4)
        c_br = p_fa[None, :] + ts_br[:, None] * (p_hd - p_fa)[None, :]
        rj_br = [(j_fa, j_hd, 0.70)] * 4
        spans[f"bracer_{side}"] = _append_tube(
            verts_list, tris_list, j_list, w_list, c_br, np.full(4, 0.044), rj_br, n_circ=8, invert_winding=True
        )

    # 7. Disconnected outer-coat belt buckle/pouch component (100 verts, y <= 1.00, r_xz >= 0.140)
    # Intentionally split 50% coat_skirt_01 + 50% thigh_l so purify_coat_and_buckle_weights purifies it!
    ys_bk = np.linspace(0.76, 0.86, 10)
    c_bk = np.column_stack([np.full(10, +0.23), ys_bk, np.full(10, +0.05)])
    rj_bk = [(name_to_idx["coat_skirt_01"], name_to_idx["thigh_l"], 0.50)] * 10
    spans["buckle_pouch"] = _append_tube(
        verts_list, tris_list, j_list, w_list, c_bk, np.full(10, 0.022), rj_bk, n_circ=10, invert_winding=True
    )

    verts = np.ascontiguousarray(np.vstack(verts_list), dtype=np.float32)
    indices = np.ascontiguousarray(np.vstack(tris_list).reshape(-1), dtype=np.uint32)
    joints = np.ascontiguousarray(np.vstack(j_list), dtype=np.uint16)
    weights = np.ascontiguousarray(np.vstack(w_list), dtype=np.float32)
    ibms_col = np.ascontiguousarray(np.transpose(ibms, (0, 2, 1)))

    mesh_nid = len(nodes)
    nodes.append(pygltflib.Node(name="SynthHeroMesh", mesh=0, skin=0))

    blob = bytearray()
    bvs: list[pygltflib.BufferView] = []
    accs: list[pygltflib.Accessor] = []

    def _add(arr: np.ndarray, ctype: int, atype: str, *, with_mm: bool = False, target: int | None = None) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        raw = arr.tobytes()
        blob.extend(raw)
        bvi = len(bvs)
        bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw), target=target))
        ac = pygltflib.Accessor(bufferView=bvi, byteOffset=0, componentType=ctype, count=len(arr), type=atype)
        if with_mm:
            ac.min = [float(x) for x in arr.min(axis=0)]
            ac.max = [float(x) for x in arr.max(axis=0)]
        aci = len(accs)
        accs.append(ac)
        return aci

    a_pos = _add(verts, pygltflib.FLOAT, pygltflib.VEC3, with_mm=True, target=pygltflib.ARRAY_BUFFER)
    a_j0 = _add(joints, pygltflib.UNSIGNED_SHORT, pygltflib.VEC4, target=pygltflib.ARRAY_BUFFER)
    a_w0 = _add(weights, pygltflib.FLOAT, pygltflib.VEC4, target=pygltflib.ARRAY_BUFFER)
    a_idx = _add(indices, pygltflib.UNSIGNED_INT, pygltflib.SCALAR, target=pygltflib.ELEMENT_ARRAY_BUFFER)
    a_ibm = _add(ibms_col, pygltflib.FLOAT, pygltflib.MAT4)

    gltf = pygltflib.GLTF2(
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0, mesh_nid])],
        nodes=nodes,
        meshes=[
            pygltflib.Mesh(
                name="SynthHeroMesh",
                primitives=[
                    pygltflib.Primitive(
                        attributes=pygltflib.Attributes(POSITION=a_pos, JOINTS_0=a_j0, WEIGHTS_0=a_w0),
                        indices=a_idx,
                    )
                ],
            )
        ],
        skins=[pygltflib.Skin(joints=list(range(len(joint_defs))), inverseBindMatrices=a_ibm)],
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=bvs,
        accessors=accs,
    )
    gltf.set_binary_blob(bytes(blob))
    out_path = tmp_path / filename
    gltf.save_binary(str(out_path))
    return out_path, spans


# ---------------------------------------------------------------------------
# Pure-Math & Hermetic Synthetic-GLB Unit Tests (Unconditional on CI)
# ---------------------------------------------------------------------------


def test_cubic_hermite_push_is_c1_and_localized() -> None:
    target = 0.105
    margin = 0.024
    assert SCI.cubic_hermite_push_magnitude(target + margin + 0.01, target, margin) == 0.0
    assert SCI.cubic_hermite_push_magnitude(target + margin, target, margin) == 0.0
    p_mid = SCI.cubic_hermite_push_magnitude(target + 0.5 * margin, target, margin)
    p_edge = SCI.cubic_hermite_push_magnitude(target, target, margin)
    p_deep = SCI.cubic_hermite_push_magnitude(target - 0.05, target, margin)
    assert 0.0 < p_mid < p_edge < p_deep
    assert p_deep > 0.05


def test_c2_upper_envelope_box_qp_never_dips_below_lower_bound() -> None:
    F = 60
    lb = np.zeros(F, dtype=np.float64)
    # Noisy cKDTree facet-hopping peaks across frames 25..31
    lb[25:32] = np.array([0.08, 0.01, 0.10, 0.02, 0.09, 0.01, 0.07])
    for cyc in (True, False):
        sol = SCI.solve_c2_upper_envelope_box_qp(lb, cyclic=cyc, upper_cap=0.30)
        assert np.all(sol >= lb - 1e-12)
        if cyc:
            assert math.isclose(float(sol[0]), float(sol[-1]), abs_tol=1e-9)
        raw_acc = float(np.max(np.abs(np.diff(lb, n=2))))
        sm_acc = float(np.max(np.abs(np.diff(sol, n=2))))
        assert sm_acc < 0.15 * raw_acc, f"cyclic={cyc}: sm_acc={sm_acc:.4f} vs raw_acc={raw_acc:.4f}"


def test_swing_twist_continuous_unwrapping_across_180_branch_cut() -> None:
    u = np.array([0.0, -1.0, 0.0], dtype=np.float64)
    angs_deg = np.linspace(110.0, 220.0, 25)
    R_seq = np.stack([MGR._axis_angle_mat3(u, math.radians(float(a))) for a in angs_deg], axis=0)
    unwrapped = SCI._swing_twist_unwrap_series(R_seq, u, cyclic=False)
    assert np.allclose(np.degrees(unwrapped), angs_deg, atol=1e-4)
    # Scaling by +0.7 has ZERO 252-deg branch-cut snap!
    scaled = 0.7 * np.degrees(unwrapped)
    assert float(np.max(np.abs(np.diff(scaled)))) < 5.0

    # Overhead Ochs 180-deg SWING crossing (cos(sigma/2) flips sign while twist stays small ~15 deg!)
    # MUST NOT inject a fake +-360 deg winding offset!
    v_perp = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    sigmas = np.concatenate([np.linspace(20.0, 205.0, 20), np.linspace(205.0, 40.0, 20)])
    taus = 15.0 * np.sin(np.linspace(0.0, math.pi, 40))
    R_ochs = np.stack(
        [MGR._axis_angle_mat3(v_perp, math.radians(float(sg))) @ MGR._axis_angle_mat3(u, math.radians(float(tw))) for sg, tw in zip(sigmas, taus)],
        axis=0,
    )
    unwrapped_ochs = np.degrees(SCI._swing_twist_unwrap_series(R_ochs, u, cyclic=False))
    assert float(np.max(np.abs(unwrapped_ochs))) < 20.0, f"Fake 360-deg Ochs wind-up: max={np.max(np.abs(unwrapped_ochs)):.1f} deg"


def test_synthetic_garment_sim_radial_grid_purify_verlet_and_zero_clip(tmp_path: Path) -> None:
    """F-845236c1: Hermetic synthetic-GLB coverage of `compile_radial_coat_grid`,
    `purify_coat_and_buckle_weights`, `simulate_verlet_coat_grid`, `attach_vrmc_springbone_extension`,
    and `enforce_zero_clip_coat_over_legs` (runs unconditionally on CI in <2s).
    """
    glb_path, spans = _build_synthetic_humanoid_glb(tmp_path, "synth_garment.glb")
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        glb_path, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)

    # 1. Compile 24-bone (8x3) radial coat grid
    j_before = len(meta["joint_names"])
    coat_grid = GS.compile_radial_coat_grid(gltf, meta, cal, hero_mesh_index=0, n_chains=8, n_rings=3)
    assert len(meta["joint_names"]) == j_before + 24
    assert coat_grid.reweighted_vertex_count > 100

    # 2. Purify disconnected buckle/pouch split weights & diffuse coat-vs-thigh cliffs
    purify_res = GS.purify_coat_and_buckle_weights(gltf, meta, cal, coat_grid, hero_mesh_index=0)
    assert purify_res["purified_accessory_verts"] >= 90
    assert purify_res["diffused_cliff_verts"] > 0

    # Verify buckle vertices have zero remaining leg weight after purification
    _, j_after, w_after = SCI._read_mesh_positions_joints(gltf, mesh_index=0)
    bk_lo, bk_hi = spans["buckle_pouch"]
    leg_js = [i for i, n in enumerate(meta["joint_names"]) if any(k in n for k in ("thigh_", "shin_", "foot_", "toe_"))]
    leg_on_buckle = float(np.where(np.isin(j_after[bk_lo:bk_hi], leg_js), w_after[bk_lo:bk_hi], 0.0).max())
    assert leg_on_buckle == 0.0

    # 3. Attach VRMC_springBone-1.0 extension (in extensionsUsed, never extensionsRequired)
    sb_info = GS.attach_vrmc_springbone_extension(gltf, meta, cal, coat_grid)
    assert sb_info["n_springs"] == 8
    assert sb_info["n_colliders"] >= 7
    assert "VRMC_springBone" in (gltf.extensionsUsed or [])
    assert "VRMC_springBone" not in (gltf.extensionsRequired or [])

    # 4. Run 120 Hz Verlet coat simulation with a hand brushing the coat + striding leg
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    F = 8
    G_w = np.broadcast_to(np.stack(wb, axis=0)[None], (F, len(wb), 4, 4)).copy()
    # Swing left thigh forward (+38 deg pitch) and move left hand into lateral coat flank on middle frames
    p_th_l = wb[ni["thigh_l"]][:3, 3]
    for f in range(F):
        s_f = math.sin(math.pi * f / max(F - 1, 1))
        R_leg = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-38.0 * s_f))
        for nm in ("thigh_l", "shin_l", "foot_l", "toe_l"):
            ji = ni[nm]
            G_w[f, ji, :3, :3] = R_leg @ wb[ji][:3, :3]
            G_w[f, ji, :3, 3] = p_th_l + R_leg @ (wb[ji][:3, 3] - p_th_l)
        if 2 <= f <= 5:
            G_w[f, ni["hand_l"], :3, 3] = np.array([0.21, 0.74, 0.04], dtype=np.float64)

    G_sim, sim_diag = GS.simulate_verlet_coat_grid(G_w, meta, cal, coat_grid, dt=1.0 / 60.0, substeps=2)
    assert sim_diag["n_coat_bones"] == 24
    assert sim_diag["hand_contact_frames"] >= 1
    assert np.isfinite(G_sim).all()

    # 5. Exercise enforce_zero_clip_coat_over_legs on a serialized scanner context where leg_l pokes coat
    compiled_glb = tmp_path / "synth_garment_compiled.glb"
    gltf.save_binary(str(compiled_glb))
    scanner_ctx = GCS.prepare_glb_scanner_context(compiled_glb)

    # Start from rest coat bones + deep +50 deg forward thigh kick that pierces the resting coat skirt
    G_clip = np.broadcast_to(np.stack(wb, axis=0)[None], (6, len(wb), 4, 4)).copy()
    for f in range(6):
        s_f = math.sin(math.pi * f / 5.0)
        R_kick = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-50.0 * s_f))
        for nm in ("thigh_l", "shin_l", "foot_l", "toe_l"):
            ji = ni[nm]
            G_clip[f, ji, :3, :3] = R_kick @ wb[ji][:3, :3]
            G_clip[f, ji, :3, 3] = p_th_l + R_kick @ (wb[ji][:3, 3] - p_th_l)

    non_coat_js = [i for i, n in enumerate(meta["joint_names"]) if not n.startswith("coat_grid_")]
    G_non_coat_before = G_clip[:, non_coat_js].copy()
    zc_rep = GS.enforce_zero_clip_coat_over_legs(
        G_clip, scanner_ctx, meta, cal, coat_grid, max_iters=8, step_push_m=0.032
    )
    assert zc_rep["iterations"] >= 1
    assert zc_rep["remaining_coat_leg_tri_pairs"] == 0
    assert (zc_rep["max_flare_r1_mm"] > 0.0) or (zc_rep["max_flare_r2_mm"] > 0.0)
    # Non-coat tracks must remain bit-identical!
    assert np.array_equal(G_clip[:, non_coat_js], G_non_coat_before)


def test_synthetic_self_collision_ik_twist_dp_outer_shell_bracer_wrist_and_roundtrip(tmp_path: Path) -> None:
    """F-845236c1: Hermetic synthetic-GLB coverage of `self_collision_ik` twist bones,
    outer-shell cKDTree clearance, Viterbi DP swivel, wrist pivot relocation, bracer/pauldron
    purification, HEMA wrist cone, relaxed standing hand, clavicle follow, and serialized
    GLB round-trip positive + negative refusal gates (runs unconditionally on CI in <2s).
    """
    glb_path, _ = _build_synthetic_humanoid_glb(tmp_path, "synth_sci.glb")
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        glb_path, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)
    ni0 = {n: i for i, n in enumerate(meta["joint_names"])}
    wb0 = [m.copy() for m in cal["world_bind_matrices"]]
    verts_orig, j0_orig, w0_orig = SCI._read_mesh_positions_joints(gltf, mesh_index=0)

    # 1. Parallel arm twist leaves + 0.000 mm locked-clip parity + opposite-sign driving law
    j_before = len(meta["joint_names"])
    tw_spec = SCI.compile_parallel_arm_twist_bones(gltf, meta, cal, hero_mesh_index=0)
    assert len(meta["joint_names"]) == j_before + 4
    assert tw_spec.reweighted_upper_arm_verts > 0
    assert tw_spec.reweighted_forearm_verts > 0

    _, j0_tw, w0_tw = SCI._read_mesh_positions_joints(gltf, mesh_index=0)
    wb_tw = cal["world_bind_matrices"]
    G_pose_orig = np.stack(wb0, axis=0)[None].copy()
    R_test = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-30.0))
    p_sh_l = wb0[ni0["upper_arm_l"]][:3, 3]
    for nm in ("upper_arm_l", "forearm_l", "hand_l"):
        ji = ni0[nm]
        G_pose_orig[0, ji, :3, :3] = R_test @ wb0[ji][:3, :3]
        G_pose_orig[0, ji, :3, 3] = p_sh_l + R_test @ (wb0[ji][:3, 3] - p_sh_l)
    G_pose_tw = SCI.expand_clip_for_appended_leaves(G_pose_orig, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_pose_tw, meta, cal, tw_spec, locked_identity=True)

    def _lbs(G1: np.ndarray, wbs: list[np.ndarray], ja: np.ndarray, wa: np.ndarray) -> np.ndarray:
        M = np.stack([G1[k] @ np.linalg.inv(wbs[k]) for k in range(len(wbs))], axis=0)
        vh = np.concatenate([verts_orig, np.ones((len(verts_orig), 1))], axis=1)
        out = np.zeros_like(verts_orig)
        for sk in range(4):
            out += wa[:, sk : sk + 1] * np.einsum("nij,nj->ni", M[ja[:, sk], :3, :], vh)
        return out

    drift_mm = float(np.max(np.linalg.norm(_lbs(G_pose_tw[0], wb_tw, j0_tw, w0_tw) - _lbs(G_pose_orig[0], wb0, j0_orig, w0_orig), axis=1))) * 1000.0
    assert drift_mm < 1e-3

    # 2. Relocate wrist pivots + purify rigid steel bracers & pauldrons (0.0 hand contamination!)
    piv_info = SCI.relocate_wrist_pivots_to_bracer_cuff_mouth(gltf, meta, cal, distal_factor=1.18)
    assert piv_info["wrist_pivot_distal_shift_mm"]["l"] > 20.0
    assert piv_info["wrist_pivot_distal_shift_mm"]["r"] > 20.0

    purify = SCI.purify_bracer_and_pauldron_weights_v11(gltf, meta, cal, tw_spec, hero_mesh_index=0)
    assert purify.steel_hand_contamination_max == 0.0
    assert purify.ibm_max_residual <= 8.6e-7
    assert purify.rest_lbs_max_err_m <= 1e-5
    assert int(np.sum(purify.steel_bracer_mask)) >= 32
    assert int(np.sum(purify.steel_pauldron_mask)) >= 32
    assert len(purify.arm_nonplate_edges) > 0

    # 3. Outer-shell cKDTree clearance (filters inner lining; catches deep hand-into-coat penetration!)
    outer_cache = SCI.build_outer_shell_clearance_cache(gltf, meta, cal, hero_mesh_index=0, seam_mask_dist_m=0.060)
    assert outer_cache.inner_lining_filtered_count > 20

    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    G_pen = np.broadcast_to(np.stack(wb, axis=0)[None], (3, len(wb), 4, 4)).copy()
    p_hd_l0 = wb[ni["hand_l"]][:3, 3]
    shift_in = np.array([0.165 - p_hd_l0[0], 0.74 - p_hd_l0[1], 0.02 - p_hd_l0[2]], dtype=np.float64)
    for fnm in meta["joint_names"]:
        if fnm == "hand_l" or fnm.startswith("finger_l_"):
            G_pen[:, ni[fnm], :3, 3] += shift_in[None, :]
    clr_pen = SCI.evaluate_outer_shell_mesh_clearance(G_pen, meta, outer_cache, frame_step=1)
    assert clr_pen["min_clr_l_mm"] < -10.0, clr_pen
    assert int(clr_pen["pen_cnt_l_per_frame"][0]) > 0, clr_pen

    # 4. Whole-clip Viterbi DP swivel velocity bound
    F_dp = 12
    arm_bind = SCI.extract_bind_elbow_hinge_axes(wb, ni)
    p_sh_seq = np.repeat(wb[ni["upper_arm_r"]][:3, 3][None, :], F_dp, axis=0)
    R_cl_seq = np.repeat(wb[ni["clavicle_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_ch_seq = np.repeat(wb[ni["chest"]][:3, 3][None, :], F_dp, axis=0)
    R_ch_seq = np.repeat(wb[ni["chest"]][:3, :3][None, :, :], F_dp, axis=0)
    t_u = np.linspace(0.0, 1.0, F_dp)
    p_wr_seq = p_sh_seq + np.column_stack([0.10 - 0.16 * t_u, -0.22 + 0.06 * np.sin(math.pi * t_u), 0.24 * np.ones(F_dp)])
    R_hd_seq = np.repeat(wb[ni["hand_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_hint_seq = p_sh_seq + np.array([-0.20, -0.20, 0.06])[None, :]
    dp_res = SCI.solve_single_arm_swivel_dp(
        wb, ni, arm_bind, "r", R_cl_seq, p_sh_seq, p_wr_seq, R_hd_seq, p_ch_seq, R_ch_seq, p_hint_seq,
        max_step_deg_per_frame=1.0,
    )
    assert dp_res["max_swivel_vel_deg_per_frame"] <= 1.001, dp_res

    # 5. HEMA wrist cone decomposition + relaxed standing hand + clavicle follow
    anat = SCI.build_anatomical_wrist_bases_v11(wb, ni, cal)
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        B = anat[side]["B"]
        R_fa0 = wb[ni[f"forearm_{side}"]][:3, :3]
        R_hd0 = wb[ni[f"hand_{side}"]][:3, :3]
        Q_flex = B @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(18.0)) @ B.T
        wc = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_flex, anat[side])
        assert math.isclose(wc["theta_flex_deg"], 18.0, abs_tol=0.2), f"{side}: {wc}"
        assert wc["eta_w"] < 1.0, f"{side}: {wc}"

        R_stand = SCI.compute_relaxed_standing_hand_v11(side, wb[ni["chest"]][:3, :3], wb, ni, cal, pronation_rear_deg=18.0)
        n_palm_w = (R_stand @ R_hd0.T) @ (R_hd0 @ np.asarray(cal["n_palm_local"][side], dtype=np.float64))
        assert float(np.dot(n_palm_w, np.array([-sgn, 0.0, 0.0]))) > 0.90, f"{side}: {n_palm_w}"

    # 6. Build a valid 6-frame arm-swing clip -> bake GLB -> positive pass + negative refusals!
    F = 6
    G_jog = np.broadcast_to(np.stack(wb, axis=0)[None], (F, len(wb), 4, 4)).copy()
    for f in range(F):
        ang = math.radians(24.0 * math.sin(math.pi * f / (F - 1)))
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            p_sh = wb[ni[f"upper_arm_{side}"]][:3, 3]
            R_sw = MGR._axis_angle_mat3((1.0, 0.0, 0.0), -ang if side == "l" else ang) @ MGR._axis_angle_mat3(
                (0.0, 0.0, 1.0), sgn * math.radians(16.0)
            )
            p_el = p_sh + R_sw @ (wb[ni[f"forearm_{side}"]][:3, 3] - p_sh)
            R_el = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-42.0))
            p_wr = p_el + (R_sw @ R_el) @ (wb[ni[f"hand_{side}"]][:3, 3] - wb[ni[f"forearm_{side}"]][:3, 3])
            sol = SCI.solve_anatomical_arm_ik(wb, ni, arm_bind, side, p_sh, p_wr, p_el - np.array([0.0, 0.05, 0.15]))
            G_jog[f, ni[f"upper_arm_{side}"], :3, :3] = sol["R_ua_w"]
            G_jog[f, ni[f"forearm_{side}"], :3, :3], G_jog[f, ni[f"forearm_{side}"], :3, 3] = sol["R_fa_w"], sol["p_el"]
            G_jog[f, ni[f"hand_{side}"], :3, :3], G_jog[f, ni[f"hand_{side}"], :3, 3] = sol["R_hd_w"], sol["p_wr"]
            R_hd_d = sol["R_hd_w"] @ wb[ni[f"hand_{side}"]][:3, :3].T
            for fnm in meta["joint_names"]:
                if fnm.startswith(f"finger_{side}_"):
                    jf = ni[fnm]
                    G_jog[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    G_jog[f, jf, :3, 3] = sol["p_wr"] + R_hd_d @ (wb[jf][:3, 3] - wb[ni[f"hand_{side}"]][:3, 3])

    clav_peaks = SCI.apply_scapulohumeral_clavicle_follow_v11(G_jog, meta, cal, kappa_follow=0.27)
    assert clav_peaks["l"] > 3.0 and clav_peaks["r"] > 3.0
    SCI.apply_bind_relative_finger_cascade_v11(G_jog, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_jog, meta, cal, tw_spec, cyclic=False, locked_identity=False)

    jnodes = list(meta["joint_node_ids"])
    T_loc, R_loc = GMB.world_poses_to_local_trs(G_jog, jnodes, meta["parent_of"])
    good_glb = tmp_path / "synth_v11_valid.glb"
    GMB.bake_multiclip_glb(
        gltf,
        good_glb,
        jnodes,
        {"synth_jog": {"R_local": R_loc, "translations": {ni["hips"]: T_loc[:, ni["hips"]]}}},
    )
    rep = SCI.audit_v11_serialized_glb_roundtrip(good_glb, meta, cal, tw_spec, purify, outer_cache)
    assert rep["passed"] is True
    assert rep["clips"]["synth_jog"]["armor_plate_strain_max"] <= 1.001
    # A jog has sockets, but it cannot pass as carrying a fixed two-hand prop.
    with pytest.raises(SCI.GateGrip) as drift:
        SCI.audit_v11_serialized_glb_roundtrip(
            good_glb, meta, cal, tw_spec, purify, outer_cache, sword_clip_names=["synth_jog"])
    assert drift.value.evidence["clause"] == "two_hand_pommel_lock"
    assert drift.value.evidence["mount"]["failed_samples"] > 0
    with pytest.raises(SCI.GateGrip) as bad_spacing:
        SCI.audit_v11_serialized_glb_roundtrip(
            good_glb, meta, cal, tw_spec, purify, outer_cache, sword_clip_names=["synth_jog"], l_grip=0.)
    assert bad_spacing.value.evidence["clause"] == "two_hand_spacing"

    # Negative control A: stale twist leaf track -> must refuse!
    G_bad = G_jog.copy()
    B_r = anat["r"]["B"]
    Q_broken = B_r @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(68.0)) @ B_r.T
    G_bad[3, ni["hand_r"], :3, :3] = G_bad[3, ni["hand_r"], :3, :3] @ Q_broken
    T_bad, R_bad = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_leaf_glb = tmp_path / "synth_v11_stale_leaf.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_leaf_glb,
        jnodes,
        {"synth_stale_leaf": {"R_local": R_bad, "translations": {ni["hips"]: T_bad[:, ni["hips"]]}}},
    )
    with pytest.raises(ArmatureError, match="deviated .* from driving law"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_leaf_glb, meta, cal, tw_spec, purify, outer_cache)

    # Negative control B: legal twist leaves + illegal 68-deg wrist flex -> must refuse!
    SCI.drive_parallel_arm_twist_leaves(G_bad, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    T_bad2, R_bad2 = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_wrist_glb = tmp_path / "synth_v11_broken_wrist.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_wrist_glb,
        jnodes,
        {"synth_broken_wrist": {"R_local": R_bad2, "translations": {ni["hips"]: T_bad2[:, ni["hips"]]}}},
    )
    with pytest.raises(ArmatureError, match="exceeded HEMA wrist ellipse"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_wrist_glb, meta, cal, tw_spec, purify, outer_cache)


# ---------------------------------------------------------------------------
# Optional Banked 358k-Vertex Hero GLB Integration Tests (ARMATURE_WARDEN_GLB)
# ---------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.real_asset
@_SKIP_NO_WARDEN
def test_warden_v10_parallel_twist_dp_swivel_outer_shell_ckdtree_and_coat_yield() -> None:
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        WARDEN_GLB, add_weapon_sockets=True, compile_closed_form_grasp_hands=False
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)
    ni0 = {n: i for i, n in enumerate(meta["joint_names"])}
    wb0 = [m.copy() for m in cal["world_bind_matrices"]]
    verts_orig, j0_orig, w0_orig = SCI._read_mesh_positions_joints(gltf, mesh_index=2)

    # 1. Compile 4 parallel leaf arm twist bones + 24-bone radial coat grid
    j_before = len(meta["joint_names"])
    tw_spec = SCI.compile_parallel_arm_twist_bones(gltf, meta, cal, hero_mesh_index=2)
    assert len(meta["joint_names"]) == j_before + 4
    assert tw_spec.reweighted_upper_arm_verts > 4000
    assert tw_spec.reweighted_forearm_verts > 4000

    # Verify locked-clip 0.000000 mm vertex parity across ALL 358k vertices under posed arms when twist leaves hold identity!
    _verts_tw, j0_tw, w0_tw = SCI._read_mesh_positions_joints(gltf, mesh_index=2)
    J_tw = len(meta["joint_names"])
    wb_tw = cal["world_bind_matrices"]
    G_pose_orig = np.stack(wb0, axis=0)[None].copy()
    R_test = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-38.0))
    p_sh_l = wb0[ni0["upper_arm_l"]][:3, 3]
    for nm in ("upper_arm_l", "forearm_l", "hand_l"):
        ji = ni0[nm]
        G_pose_orig[0, ji, :3, :3] = R_test @ wb0[ji][:3, :3]
        G_pose_orig[0, ji, :3, 3] = p_sh_l + R_test @ (wb0[ji][:3, 3] - p_sh_l)
    G_pose_tw = SCI.expand_clip_for_appended_leaves(G_pose_orig, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_pose_tw, meta, cal, tw_spec, locked_identity=True)

    def _lbs_frame(G1: np.ndarray, wbs: list[np.ndarray], j_arr: np.ndarray, w_arr: np.ndarray) -> np.ndarray:
        M = np.stack([G1[k] @ np.linalg.inv(wbs[k]) for k in range(len(wbs))], axis=0)
        vh = np.concatenate([verts_orig, np.ones((len(verts_orig), 1))], axis=1)
        out = np.zeros_like(verts_orig)
        for s_k in range(4):
            out += w_arr[:, s_k : s_k + 1] * np.einsum("nij,nj->ni", M[j_arr[:, s_k], :3, :], vh)
        return out

    p_orig_lbs = _lbs_frame(G_pose_orig[0], wb0, j0_orig, w0_orig)
    p_tw_lbs = _lbs_frame(G_pose_tw[0], wb_tw, j0_tw, w0_tw)
    max_locked_drift_mm = float(np.max(np.linalg.norm(p_tw_lbs - p_orig_lbs, axis=1))) * 1000.0
    assert max_locked_drift_mm < 1e-3, f"Locked-clip parity drifted {max_locked_drift_mm:.6f} mm!"

    # 2. Verify opposite-sign driving law (-0.5 * theta_sh on upper_arm_twist, +0.7 * theta_wr on forearm_twist)
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    G_tw_test = np.broadcast_to(np.stack(wb_tw, axis=0)[None], (12, J_tw, 4, 4)).copy()
    u_ua_w = MGR._unit(wb_tw[ni["forearm_r"]][:3, 3] - wb_tw[ni["upper_arm_r"]][:3, 3])
    u_fa_w = MGR._unit(wb_tw[ni["hand_r"]][:3, 3] - wb_tw[ni["forearm_r"]][:3, 3])
    # Twist upper_arm_r by +60 deg around its bone axis, keep forearm_r 1-DOF untwisted, twist hand_r by +80 deg!
    for f in range(12):
        s_f = f / 11.0
        R_sh60 = MGR._axis_angle_mat3(u_ua_w, math.radians(60.0 * s_f))
        G_tw_test[f, ni["upper_arm_r"], :3, :3] = R_sh60 @ wb_tw[ni["upper_arm_r"]][:3, :3]
        # 1-DOF forearm follows upper_arm swing/twist cleanly (0 deg elbow axial delta!)
        G_tw_test[f, ni["forearm_r"], :3, :3] = R_sh60 @ wb_tw[ni["forearm_r"]][:3, :3]
        u_fa_live = R_sh60 @ u_fa_w
        R_wr80 = MGR._axis_angle_mat3(u_fa_live, math.radians(80.0 * s_f))
        G_tw_test[f, ni["hand_r"], :3, :3] = R_wr80 @ R_sh60 @ wb_tw[ni["hand_r"]][:3, :3]

    tw_diag = SCI.drive_parallel_arm_twist_leaves(G_tw_test, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    assert tw_diag["elbow_hinge_max_deg"]["r"] < 0.2
    assert math.isclose(tw_diag["upper_arm_half_max_deg"]["r"], 30.0, abs_tol=0.3)
    assert math.isclose(tw_diag["wrist_residual_max_deg"]["r"], 24.0, abs_tol=0.3)
    # Check net world twist on upper_arm_twist_r is +30 deg (NOT +90 deg double-twist!)
    R_leaf_ua_d = G_tw_test[-1, ni["upper_arm_twist_r"], :3, :3] @ wb_tw[ni["upper_arm_twist_r"]][:3, :3].T
    q_leaf_ua = SCI.SFI.rotmat_to_quat_xyzw(R_leaf_ua_d)
    net_ua_deg = math.degrees(2.0 * math.atan2(float(np.dot(q_leaf_ua[:3], u_ua_w)), float(q_leaf_ua[3])))
    assert math.isclose(net_ua_deg, +30.0, abs_tol=0.5), f"Double-twist trap! Expected +30 deg, got {net_ua_deg:.2f} deg"

    # 3. Compile 24-bone radial coat grid + build OuterShellClearanceCache & test deep (-29 mm) coat penetration!
    GS.compile_radial_coat_grid(gltf, meta, cal, hero_mesh_index=2, n_chains=8, n_rings=3)
    cache = SCI.build_outer_shell_clearance_cache(gltf, meta, cal, hero_mesh_index=2, seam_mask_dist_m=0.080)
    assert cache.inner_lining_filtered_count > 5000  # Filtered inner coat lining & covered trouser cavity!

    # Place left hand 29 mm INSIDE the outer red coat wall at y=0.78 m -> MUST report NEGATIVE clearance (~-25..-35 mm),
    # NEVER +13..+15 mm false-clear from inner lining!
    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    G_pen = np.broadcast_to(np.stack(wb, axis=0)[None], (4, len(wb), 4, 4)).copy()
    p_hd_bind = wb[ni["hand_l"]][:3, 3]
    shift_in = np.array([0.195 - p_hd_bind[0], 0.78 - p_hd_bind[1], 0.04 - p_hd_bind[2]], dtype=np.float64)
    for fnm in meta["joint_names"]:
        if fnm == "hand_l" or fnm.startswith("finger_l_"):
            G_pen[:, ni[fnm], :3, 3] += shift_in[None, :]
    clr_pen = SCI.evaluate_outer_shell_mesh_clearance(G_pen, meta, cache, frame_step=1)
    assert clr_pen["min_clr_l_mm"] < -15.0, f"Inner-lining false-clear! Expected < -15 mm, got {clr_pen['min_clr_l_mm']} mm"
    assert int(clr_pen["pen_cnt_l_per_frame"][0]) > 100

    # 4. Verify Whole-Clip Viterbi DP swivel holds frame-to-frame velocity <= 1.0 deg/frame and 0.00 deg elbow twist!
    F_dp = 30
    arm_bind = SCI.extract_bind_elbow_hinge_axes(wb, ni)
    p_sh_seq = np.repeat(wb[ni["upper_arm_r"]][:3, 3][None, :], F_dp, axis=0)
    R_cl_seq = np.repeat(wb[ni["clavicle_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_ch_seq = np.repeat(wb[ni["chest"]][:3, 3][None, :], F_dp, axis=0)
    R_ch_seq = np.repeat(wb[ni["chest"]][:3, :3][None, :, :], F_dp, axis=0)
    t_u = np.linspace(0.0, 1.0, F_dp)
    p_wr_seq = p_sh_seq + np.column_stack([0.18 - 0.24 * t_u, -0.18 + 0.10 * np.sin(math.pi * t_u), 0.34 * np.ones(F_dp)])
    R_hd_seq = np.repeat(wb[ni["hand_r"]][:3, :3][None, :, :], F_dp, axis=0)
    p_hint_seq = p_sh_seq + np.array([-0.22, -0.22, 0.08])[None, :]
    dp_res = SCI.solve_single_arm_swivel_dp(
        wb, ni, arm_bind, "r", R_cl_seq, p_sh_seq, p_wr_seq, R_hd_seq, p_ch_seq, R_ch_seq, p_hint_seq,
        max_step_deg_per_frame=1.0,
    )
    assert dp_res["max_swivel_vel_deg_per_frame"] <= 1.001, dp_res


@pytest.mark.slow
@pytest.mark.real_asset
@_SKIP_NO_WARDEN
def test_warden_v11_wrist_cone_bracer_purification_relaxed_hands_clavicle_and_roundtrip_gate(
    tmp_path: Path,
) -> None:
    gltf, meta = GMB.prepare_canonical_identity_rig_glb(
        WARDEN_GLB, add_weapon_sockets=True, compile_closed_form_grasp_hands=True
    )
    cal = SPC.extract_biped_rig_calibration(gltf, meta)
    tw_spec = SCI.compile_parallel_arm_twist_bones(gltf, meta, cal, hero_mesh_index=2)
    coat_grid = GS.compile_radial_coat_grid(gltf, meta, cal, hero_mesh_index=2, n_chains=8, n_rings=3)
    piv_info = SCI.relocate_wrist_pivots_to_bracer_cuff_mouth(gltf, meta, cal, distal_factor=1.18)
    assert 30.0 <= piv_info["wrist_pivot_distal_shift_mm"]["l"] <= 48.0
    assert 30.0 <= piv_info["wrist_pivot_distal_shift_mm"]["r"] <= 48.0

    purify = SCI.purify_bracer_and_pauldron_weights_v11(gltf, meta, cal, tw_spec, hero_mesh_index=2)
    assert purify.steel_hand_contamination_max == 0.0
    assert purify.ibm_max_residual <= 8.6e-7
    assert purify.rest_lbs_max_err_m <= 1e-5
    assert int(np.sum(purify.steel_bracer_mask)) >= 12000
    assert int(np.sum(purify.steel_pauldron_mask)) >= 2000

    ni = {n: i for i, n in enumerate(meta["joint_names"])}
    wb = cal["world_bind_matrices"]
    anat = SCI.build_anatomical_wrist_bases_v11(wb, ni, cal)

    # §8.3 Verify exact analytic wrist swing-twist decomposition against pure flexion, deviation, and twist
    for side in ("l", "r"):
        B = anat[side]["B"]
        R_fa0 = wb[ni[f"forearm_{side}"]][:3, :3]
        R_hd0 = wb[ni[f"hand_{side}"]][:3, :3]

        # Pure +21 deg flexion around b_flex (col 0)
        Q_flex = B @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(21.0)) @ B.T
        wc_flex = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_flex, anat[side])
        assert math.isclose(wc_flex["theta_flex_deg"], 21.0, abs_tol=0.15), f"{side}: {wc_flex}"
        assert abs(wc_flex["theta_dev_deg"]) < 0.15, f"{side}: {wc_flex}"
        assert abs(wc_flex["theta_wr_deg"]) < 0.15, f"{side}: {wc_flex}"
        assert wc_flex["eta_w"] < 1.0, f"{side}: {wc_flex}"

        # Pure +14 deg deviation around b_dev (col 2)
        Q_dev = B @ MGR._axis_angle_mat3((0.0, 0.0, 1.0), math.radians(14.0)) @ B.T
        wc_dev = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_dev, anat[side])
        assert math.isclose(wc_dev["theta_dev_deg"], 14.0, abs_tol=0.15), f"{side}: {wc_dev}"
        assert abs(wc_dev["theta_flex_deg"]) < 0.15, f"{side}: {wc_dev}"
        assert abs(wc_dev["theta_wr_deg"]) < 0.15, f"{side}: {wc_dev}"
        assert wc_dev["eta_w"] < 1.0, f"{side}: {wc_dev}"

        # Pure +48 deg axial pronation/supination around b_twist (col 1) -> 0 deg swing!
        Q_tw = B @ MGR._axis_angle_mat3((0.0, 1.0, 0.0), math.radians(48.0)) @ B.T
        wc_tw = SCI.decompose_anatomical_wrist_cone_v11(R_fa0, R_hd0 @ Q_tw, anat[side])
        assert math.isclose(wc_tw["theta_wr_deg"], 48.0, abs_tol=0.15), f"{side}: {wc_tw}"
        assert wc_tw["theta_swing_deg"] < 0.15, f"{side}: {wc_tw}"
        assert wc_tw["eta_w"] < 1e-3, f"{side}: {wc_tw}"

    # §5.1 Verify E03 relaxed standing hand points palm medially & slightly rearward (NOT supinated palm-up!)
    R_ch_live = wb[ni["chest"]][:3, :3]
    for side, sgn in (("l", +1.0), ("r", -1.0)):
        R_h_stand = SCI.compute_relaxed_standing_hand_v11(side, R_ch_live, wb, ni, cal, pronation_rear_deg=18.0)
        n_palm_w = (R_h_stand @ wb[ni[f"hand_{side}"]][:3, :3].T) @ (
            wb[ni[f"hand_{side}"]][:3, :3] @ np.asarray(cal["n_palm_local"][side], dtype=np.float64)
        )
        assert float(np.dot(n_palm_w, np.array([-sgn, 0.0, 0.0]))) > 0.90, f"{side}: {n_palm_w}"  # Strongly medial!
        assert float(n_palm_w[2]) < -0.20  # Slightly rearward (-Z), NEVER forward/upward scoop!
        assert abs(float(n_palm_w[1])) < 0.10

    # §6.1 Verify R01 scapulohumeral clavicle driver produces ~9-11 deg organic shoulder follow for 38 deg arm swing
    F = 10
    J = len(wb)
    G_jog = np.broadcast_to(np.stack(wb, axis=0)[None], (F, J, 4, 4)).copy()
    arm_bind = SCI.extract_bind_elbow_hinge_axes(wb, ni)
    for f in range(F):
        ang = math.radians(38.0 * math.sin(math.pi * f / (F - 1)))
        for side, sgn in (("l", +1.0), ("r", -1.0)):
            p_sh = wb[ni[f"upper_arm_{side}"]][:3, 3]
            R_sw = MGR._axis_angle_mat3((1.0, 0.0, 0.0), -ang if side == "l" else ang) @ MGR._axis_angle_mat3(
                (0.0, 0.0, 1.0), sgn * math.radians(14.0)
            )
            p_el = p_sh + R_sw @ (wb[ni[f"forearm_{side}"]][:3, 3] - p_sh)
            R_el = MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-55.0))
            p_wr = p_el + (R_sw @ R_el) @ (wb[ni[f"hand_{side}"]][:3, 3] - wb[ni[f"forearm_{side}"]][:3, 3])
            sol = SCI.solve_anatomical_arm_ik(wb, ni, arm_bind, side, p_sh, p_wr, p_el - np.array([0.0, 0.05, 0.15]))
            G_jog[f, ni[f"upper_arm_{side}"], :3, :3] = sol["R_ua_w"]
            G_jog[f, ni[f"forearm_{side}"], :3, :3], G_jog[f, ni[f"forearm_{side}"], :3, 3] = sol["R_fa_w"], sol["p_el"]
            G_jog[f, ni[f"hand_{side}"], :3, :3], G_jog[f, ni[f"hand_{side}"], :3, 3] = sol["R_hd_w"], sol["p_wr"]
            R_hd_d = sol["R_hd_w"] @ wb[ni[f"hand_{side}"]][:3, :3].T
            for fnm in meta["joint_names"]:
                if fnm.startswith(f"finger_{side}_"):
                    jf = ni[fnm]
                    G_jog[f, jf, :3, :3] = R_hd_d @ wb[jf][:3, :3]
                    G_jog[f, jf, :3, 3] = sol["p_wr"] + R_hd_d @ (wb[jf][:3, 3] - wb[ni[f"hand_{side}"]][:3, 3])

    clav_peaks = SCI.apply_scapulohumeral_clavicle_follow_v11(G_jog, meta, cal, kappa_follow=0.27)
    assert 7.0 <= clav_peaks["l"] <= 14.0
    assert 7.0 <= clav_peaks["r"] <= 14.0
    SCI.apply_bind_relative_finger_cascade_v11(G_jog, meta, cal)
    SCI.drive_parallel_arm_twist_leaves(G_jog, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    G_jog, _ = GS.simulate_verlet_coat_grid(G_jog, meta, cal, coat_grid, dt=1.0 / 60.0, substeps=2)

    outer_cache = SCI.build_outer_shell_clearance_cache(gltf, meta, cal, hero_mesh_index=2, seam_mask_dist_m=0.080)
    clr = SCI.evaluate_outer_shell_mesh_clearance(G_jog, meta, outer_cache, frame_step=1)
    if clr["min_clr_l_mm"] < 12.0 or clr["min_clr_r_mm"] < 12.0:
        dp_l = np.tile(np.array([+0.045, 0.0, +0.025], dtype=np.float64), (F, 1))
        dp_r = np.tile(np.array([-0.045, 0.0, +0.025], dtype=np.float64), (F, 1))
        SCI.apply_smooth_3d_wrist_clearance_ik(
            G_jog, meta, cal, "l", dp_l, carry_hand_with_forearm=True, min_elbow_flex_deg=14.0
        )
        SCI.apply_smooth_3d_wrist_clearance_ik(
            G_jog, meta, cal, "r", dp_r, carry_hand_with_forearm=True, min_elbow_flex_deg=14.0
        )
        SCI.drive_parallel_arm_twist_leaves(G_jog, meta, cal, tw_spec, cyclic=False, locked_identity=False)

    for snm, hnm in (("SOCKET_weapon_r", "hand_r"), ("SOCKET_pommel_l", "hand_l")):
        if snm in ni and hnm in ni:
            G_jog[:, ni[snm]] = G_jog[:, ni[hnm]]

    # §7.1 Round-trip serialized GLB positive pass + negative control refusal check!
    jnodes = list(meta["joint_node_ids"])
    T_loc, R_loc = GMB.world_poses_to_local_trs(G_jog, jnodes, meta["parent_of"])
    good_glb = tmp_path / "warden_v11_positive.glb"
    GMB.bake_multiclip_glb(
        gltf,
        good_glb,
        jnodes,
        {"jog_valid": {"R_local": R_loc, "translations": {ni["hips"]: T_loc[:, ni["hips"]]}}},
    )
    rep = SCI.audit_v11_serialized_glb_roundtrip(good_glb, meta, cal, tw_spec, purify, outer_cache)
    assert rep["passed"] is True
    assert rep["clips"]["jog_valid"]["armor_plate_strain_max"] <= 1.001
    assert rep["clips"]["jog_valid"]["arm_edge_stretch_p999"] <= 1.35
    assert rep["clips"]["jog_valid"]["arm_edge_stretch_max"] <= 1.45

    # Negative control A: stale twist leaf track -> MUST refuse with twist_leaf_driving_mismatch!
    G_bad = G_jog.copy()
    B_r = anat["r"]["B"]
    Q_broken = B_r @ MGR._axis_angle_mat3((1.0, 0.0, 0.0), math.radians(68.0)) @ B_r.T
    G_bad[4, ni["hand_r"], :3, :3] = G_bad[4, ni["hand_r"], :3, :3] @ Q_broken
    T_bad, R_bad = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_leaf_glb = tmp_path / "warden_v11_stale_leaf.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_leaf_glb,
        jnodes,
        {"jog_stale_leaf": {"R_local": R_bad, "translations": {ni["hips"]: T_bad[:, ni["hips"]]}}},
    )
    with pytest.raises(ArmatureError, match="deviated .* from driving law"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_leaf_glb, meta, cal, tw_spec, purify, outer_cache)

    # Negative control B: legal twist leaves + illegal 68-deg broken wrist flex -> MUST refuse with wrist_swing_cone!
    SCI.drive_parallel_arm_twist_leaves(G_bad, meta, cal, tw_spec, cyclic=False, locked_identity=False)
    T_bad2, R_bad2 = GMB.world_poses_to_local_trs(G_bad, jnodes, meta["parent_of"])
    bad_glb = tmp_path / "warden_v11_broken_wrist.glb"
    GMB.bake_multiclip_glb(
        gltf,
        bad_glb,
        jnodes,
        {"jog_broken_wrist": {"R_local": R_bad2, "translations": {ni["hips"]: T_bad2[:, ni["hips"]]}}},
    )
    with pytest.raises(ArmatureError, match="exceeded HEMA wrist ellipse"):
        SCI.audit_v11_serialized_glb_roundtrip(bad_glb, meta, cal, tw_spec, purify, outer_cache)
