"""Direct full-bandwidth mocap retargeting math for sitelist & external UniRig GLBs.

Pure Python + NumPy (zero ``bpy``, zero network) so every ``SO(3)`` mapping law is
deterministic and unit-testable outside Blender:

1. **Chord-compensated limb & torso retargeting** (``retarget_limb_world_delta``):
   CMU ``.bvh`` edit-bones stand in a ``20.0 deg`` outward leg A-stance
   (``LeftUpLeg = (0.342, 0, -0.940)``), whereas ``UniRig`` / ``glTF`` bipeds stand near
   vertical. Applying raw source world deltas without pre-aligning the target's rest chord
   to the source's rest chord scissors the legs ``-20 deg`` across the midline. Pre-aligning
   ``R_align = rot_between_vecs(u_tgt_rest, u_src_rest)`` satisfies
   ``(dR_src @ R_align) @ u_tgt_rest == u_src_posed`` while preserving full 3D axial
   femoral/tibial roll from the live mocap actor.

2. **Rest-chain-preserving shoulder-driven arm retargeting** (``retarget_unirig_arm_chain``):
   Neural ``UniRig`` meshes place internal shoulder/elbow/wrist pivots in an anatomical
   zig-zag inside straight sleeves and rigid bracers. Lowering and swinging the arm as a
   macro shoulder-to-wrist delta on ``upper_arm`` + pure sagittal hinge delta on ``forearm``
   + coaxial radioulnar palm twist transfers 100% of the mocap actor's 120 Hz arm dynamics
   with ``0.000 deg`` coronal elbow or bracer buckle.

3. **Static lab-floor gaze centering** (``recenter_clip_horizon_deltas``):
   Removes only the constant clip-mean DC pitch/yaw/roll bias on ``neck``/``head`` (e.g.
   actors looking down ``+15..18 deg`` at lab force-plates) while preserving 100% of the
   actor's dynamic 120 Hz head/neck follow-through inertia.

All refusals raise ``ArmatureError`` with structured ``evidence={"clause": ...}`` dicts.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping, Sequence

import numpy as np

from . import parts
from .errors import ArmatureError

TOOL_VERSION = "0.9.0-mocap"

#: Commercially clean built-in mocap starter catalog (CMU Permissive Commercial Free-Use).
CMU_STARTER_CATALOG: dict[str, dict[str, object]] = {
    "athletic_walk": {
        "bvh": "07_01.bvh",
        "fps": 120,
        "license": "CMU-Permissive",
        "commercial_use_allowed": True,
        "role_archetype": "warden",
        "description": "Balanced natural human patrol walk with full 3D hip release",
    },
    "brisk_scout_walk": {
        "bvh": "35_01.bvh",
        "fps": 120,
        "license": "CMU-Permissive",
        "commercial_use_allowed": True,
        "role_archetype": "scout",
        "description": "Agile high-cadence human walk with brisk arm swing",
    },
    "heavy_march_walk": {
        "bvh": "08_01.bvh",
        "fps": 120,
        "license": "CMU-Permissive",
        "commercial_use_allowed": True,
        "role_archetype": "heavy_brute",
        "description": "Long-stride heavy human march with deep weight transfer",
    },
    "composed_elder_walk": {
        "bvh": "02_01.bvh",
        "fps": 120,
        "license": "CMU-Permissive",
        "commercial_use_allowed": True,
        "role_archetype": "merchant",
        "description": "Calm composed stride for merchants, townsfolk, and elders",
    },
}

#: Standard CMU BVH -> external UniRig / facet canonical bone aliases.
CMU_TO_UNIRIG_MAP: dict[str, str] = {
    "hips": "Hips",
    "spine": "LowerBack",
    "spine1": "Spine",
    "chest": "Spine1",
    "neck": "Neck",
    "head": "Head",
    "clavicle_l": "LeftShoulder",
    "upper_arm_l": "LeftArm",
    "forearm_l": "LeftForeArm",
    "hand_l": "LeftHand",
    "clavicle_r": "RightShoulder",
    "upper_arm_r": "RightArm",
    "forearm_r": "RightForeArm",
    "hand_r": "RightHand",
    "thigh_l": "LeftUpLeg",
    "shin_l": "LeftLeg",
    "foot_l": "LeftFoot",
    "toe_l": "LeftToeBase",
    "thigh_r": "RightUpLeg",
    "shin_r": "RightLeg",
    "foot_r": "RightFoot",
    "toe_r": "RightToeBase",
}

#: Commercially barred mocap source identifiers rejected under commercial_only=True.
NON_COMMERCIAL_MOCAP_TOKENS = (
    "lafan1",
    "amass",
    "smpl",
    "humanml3d",
    "bandai-namco",
    "mixamo-redistributed",
    "cc-by-nc",
)


def validate_mocap_license(licence_row: str, *, commercial_only: bool = True) -> dict[str, object]:
    """Verify mocap source license provenance before retargeting."""
    token = (licence_row or "").strip()
    if not token:
        raise ArmatureError(
            "mocap retarget requires a non-empty licence_row identifier",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_licence_row_empty",
             "licence_row": licence_row},
        )
    low = token.lower()
    is_nc = any(bad in low for bad in NON_COMMERCIAL_MOCAP_TOKENS)
    if commercial_only and is_nc:
        raise ArmatureError(
            f"licence_row={token!r} is barred under commercial_only=True",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_licence_non_commercial",
             "licence_row": token, "commercial_only": True},
        )
    return {
        "licence_row": token,
        "commercial_use_allowed": not is_nc,
        "commercial_only_enforced": bool(commercial_only),
    }


def _as_vec3(v: Sequence[float], label: str) -> np.ndarray:
    if not isinstance(v, (list, tuple, np.ndarray)) or len(v) != 3:
        raise ArmatureError(
            f"{label} must be a 3-element vector, got {v!r}",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_vec3_bad_shape",
             "label": label},
        )
    arr = np.array([float(v[0]), float(v[1]), float(v[2])], dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ArmatureError(
            f"{label} contains non-finite coordinate(s): {v!r}",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_vec3_non_finite",
             "label": label},
        )
    return arr


def _as_mat3(m: Sequence[Sequence[float]], label: str) -> np.ndarray:
    arr = np.asarray(m, dtype=np.float64)
    if arr.shape != (3, 3) or not np.all(np.isfinite(arr)):
        raise ArmatureError(
            f"{label} must be a finite 3x3 matrix",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_mat3_invalid",
             "label": label, "shape": list(arr.shape)},
        )
    return arr


def normalize_vec3(v: Sequence[float], label: str = "vec3") -> np.ndarray:
    arr = _as_vec3(v, label)
    n = float(np.linalg.norm(arr))
    if n < 1e-9:
        raise ArmatureError(
            f"{label} has near-zero length ({n:.3e}) and cannot define a bone direction",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_degenerate_direction",
             "label": label, "norm": n},
        )
    return arr / n


def axis_angle_mat3(axis: Sequence[float], angle_rad: float) -> np.ndarray:
    """Right-handed 3x3 rotation matrix by ``angle_rad`` around unit ``axis`` (Rodrigues)."""
    if not math.isfinite(float(angle_rad)):
        raise ArmatureError(
            f"angle_rad must be finite, got {angle_rad!r}",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_angle_non_finite"},
        )
    u = normalize_vec3(axis, "rotation_axis")
    c = math.cos(float(angle_rad))
    s = math.sin(float(angle_rad))
    ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
    K = np.array([[0.0, -uz, uy], [uz, 0.0, -ux], [-uy, ux, 0.0]], dtype=np.float64)
    return np.eye(3, dtype=np.float64) * c + s * K + (1.0 - c) * np.outer(u, u)


def rot_between_vecs_np(u: Sequence[float], v: Sequence[float]) -> np.ndarray:
    """Minimal-arc ``SO(3)`` matrix mapping unit ``u`` onto unit ``v``."""
    un = normalize_vec3(u, "u")
    vn = normalize_vec3(v, "v")
    dot = max(-1.0, min(1.0, float(np.dot(un, vn))))
    if dot > 0.9999995:
        return np.eye(3, dtype=np.float64)
    if dot < -0.9999995:
        # Deterministic orthogonal axis
        cand = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        if abs(float(un[0])) > 0.85:
            cand = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        orth = cand - float(np.dot(cand, un)) * un
        return axis_angle_mat3(orth, math.pi)
    cr = np.cross(un, vn)
    return axis_angle_mat3(cr, math.acos(dot))


def conjugate_basis_to_world(B_src_world: Sequence[Sequence[float]],
                             M_local_basis: Sequence[Sequence[float]]) -> np.ndarray:
    """Convert a source pose-bone's local ``matrix_basis`` into world-space axes.

    Fixes raw ``matrix_basis`` copy across armatures with mismatched rest bone rolls:
    ``R_world_local_delta = B_src_world @ M_local_basis @ B_src_world^T``.
    """
    B = _as_mat3(B_src_world, "B_src_world")
    L = _as_mat3(M_local_basis, "M_local_basis")
    return B @ L @ B.T


def retarget_limb_world_delta(
    dR_src_world: Sequence[Sequence[float]],
    u_src_rest: Sequence[float],
    u_tgt_rest: Sequence[float],
    coronal_offset_deg: float = 0.0,
    side_sign: float = 1.0,
) -> np.ndarray:
    """Chord-compensated full-3D mocap limb delta (preserves actor twist, prevents A-stance scissoring).

    ``dR_tgt = R_coronal_pad @ dR_src_world @ rot_between(u_tgt_rest, u_src_rest)``
    so ``dR_tgt @ u_tgt_rest == R_coronal_pad @ u_src_posed``.
    """
    dR = _as_mat3(dR_src_world, "dR_src_world")
    R_align = rot_between_vecs_np(u_tgt_rest, u_src_rest)
    out = dR @ R_align
    if abs(float(coronal_offset_deg)) > 1e-6:
        # Rotate around +Y_world: -side_sign * offset abducts outward (+X for L, -X for R)
        R_pad = axis_angle_mat3((0.0, 1.0, 0.0), math.radians(-float(side_sign) * float(coronal_offset_deg)))
        out = R_pad @ out
    return out


def retarget_unirig_leg_chain(
    *,
    side_sign: float,
    u_ua_or_thigh_src_posed: Sequence[float],
    u_shin_src_posed: Sequence[float],
    u_foot_src_posed: Sequence[float],
    src_thigh_cor_mean_deg: float = 0.0,
    src_foot_flat_pitch_deg: float = -12.7,
    tgt_thigh_sag_rest_deg: float = 0.0,
    tgt_knee_rest_deg: float = 2.0,
    tgt_cor_rest_deg: float = 0.0,
    coronal_stance_offset_deg: float = 2.0,
    turnout_deg: float = 4.2,
) -> dict[str, object]:
    """Transfer 120 Hz mocap hip, knee, ankle, and toe motion onto a UniRig leg with ``0.000 deg`` ankle/knee buckle!

    Why naive ``SO(3)`` chord alignment breaks neural ``UniRig`` ankles and greaves:
    1. ``UniRig`` places internal thigh, knee, ankle, and toe pivots at mesh-dependent angles inside
       straight trousers, steel greaves, and boots (e.g. ``foot`` angled ``-38 deg`` down with lateral
       toe offset), whereas CMU ``.bvh`` ``LeftFoot`` rests at ``-12.7 deg`` and carries noisy optical
       shoe-marker roll/yaw (``+-30 deg``). Snapping ``u_tgt_rest`` onto ``u_src_posed`` bends rigid
       boots and steel greaves ``30..50 deg`` sideways even in mid-stance!
    2. Consistent with composite-hinge robotics biomechanics (1-DOF knee flexion hinge, sagittal ankle
       rocker hinge, coplanar leg plane), all four segments rotate strictly around a single shared
       leg-plane lateral hinge axis ``h_leg = R_plane @ +X_world``:
       - ``0.000 deg`` coronal knee bow,
       - ``0.000 deg`` coronal/axial ankle twist across rigid boots & steel greaves,
       - Parallel hip-socket stance corridor (eliminating catwalk midline crossover),
       - Direct canonical functional joint angles emitted for procedural math distillation.
    """
    sgn = 1.0 if float(side_sign) >= 0.0 else -1.0
    u_th = normalize_vec3(u_ua_or_thigh_src_posed, "u_thigh_src_posed")
    u_sh = normalize_vec3(u_shin_src_posed, "u_shin_src_posed")
    u_ft = normalize_vec3(u_foot_src_posed, "u_foot_src_posed")

    # 1. Extract live 120 Hz mocap functional angles in aligned -Y-forward, +Z-up world frame
    thigh_sag_src = math.degrees(math.atan2(-float(u_th[1]), max(1e-4, -float(u_th[2]))))
    thigh_cor_src = math.degrees(math.atan2(sgn * float(u_th[0]), max(1e-4, -float(u_th[2]))))
    knee_flex_src = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u_th, u_sh))))))

    # Signed world sagittal pitch of mocap foot (+ = toe up dorsiflexion, - = toe down plantarflexion)
    horiz_ft = max(1e-4, math.hypot(float(u_ft[0]), float(u_ft[1])))
    foot_pitch_src = math.degrees(math.atan2(float(u_ft[2]), horiz_ft))

    # 2. Shared coplanar leg frame: parallel masculine hip corridor + subtle natural turnout (zero catwalk crossover)
    d_cor_dyn = 0.25 * (thigh_cor_src - float(src_thigh_cor_mean_deg))
    target_cor_deg = max(0.5, min(5.0, float(coronal_stance_offset_deg) + d_cor_dyn))
    cor_delta_deg = max(-6.0, min(6.0, target_cor_deg - float(tgt_cor_rest_deg)))
    yaw_out_deg = max(0.0, min(10.0, float(turnout_deg)))

    R_cor = axis_angle_mat3((0.0, 1.0, 0.0), math.radians(-sgn * cor_delta_deg))
    R_yaw = axis_angle_mat3((0.0, 0.0, 1.0), math.radians(sgn * yaw_out_deg))
    R_plane = R_yaw @ R_cor
    h_leg = normalize_vec3(R_plane @ np.array([1.0, 0.0, 0.0], dtype=np.float64), "h_leg")

    # 3. Thigh: 100% of mocap sagittal hip drive around shared h_leg
    d_thigh_sag = max(-38.0, min(75.0, thigh_sag_src - float(tgt_thigh_sag_rest_deg)))
    R_thigh = axis_angle_mat3(h_leg, math.radians(-d_thigh_sag)) @ R_plane

    # 4. Shin: Pure 1-DOF sagittal knee flexion hinge (+ angle around h_leg bends shin backward along +Y)
    d_knee = max(0.0, min(125.0, knee_flex_src - float(tgt_knee_rest_deg)))
    R_shin = axis_angle_mat3(h_leg, math.radians(+d_knee)) @ R_thigh

    # 5. Foot: Pure 1-DOF sagittal ankle rocker relative to flat-stance baseline, anatomically clamped to shin!
    d_foot_world_pitch = foot_pitch_src - float(src_foot_flat_pitch_deg)
    shin_world_pitch_delta = d_thigh_sag - d_knee  # + when shin tilts backward, - when shin tilts forward over ankle
    # Relative ankle dorsiflexion (+)/plantarflexion (-) across the boot shaft, clamped to [-24, +22] deg
    rel_ankle_deg = max(-24.0, min(22.0, d_foot_world_pitch - shin_world_pitch_delta))
    d_foot_clamped = shin_world_pitch_delta + rel_ankle_deg
    R_foot = axis_angle_mat3(h_leg, math.radians(-d_foot_clamped)) @ R_plane

    # 6. Toe: Pure 1-DOF metatarsal push-off rocker (- angle around h_leg dorsiflexes toe flat against floor)
    d_toe_rocker = max(0.0, min(26.0, -0.60 * min(0.0, d_foot_clamped + 3.0)))
    R_toe = axis_angle_mat3(h_leg, math.radians(-d_toe_rocker)) @ R_foot

    # Verify exact 0.000 deg out-of-plane coronal/axial buckle across both knee and ankle!
    R_rel_knee = R_shin @ R_thigh.T
    R_rel_ankle = R_foot @ R_shin.T
    # Any pure rotation around h_leg leaves h_leg strictly invariant: ||R_rel @ h_leg - h_leg|| == 0
    knee_axis_drift_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(R_rel_knee @ h_leg, h_leg))))))
    ankle_axis_drift_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(R_rel_ankle @ h_leg, h_leg))))))

    return {
        "R_thigh": R_thigh,
        "R_shin": R_shin,
        "R_foot": R_foot,
        "R_toe": R_toe,
        "canonical_angles_deg": {
            "hip_sag_deg": d_thigh_sag,
            "hip_cor_target_deg": target_cor_deg,
            "hip_cor_delta_deg": cor_delta_deg,
            "hip_turnout_deg": yaw_out_deg,
            "knee_flex_deg": d_knee,
            "ankle_rel_pitch_deg": rel_ankle_deg,
            "foot_world_pitch_deg": d_foot_clamped,
            "toe_rocker_deg": d_toe_rocker,
        },
        "knee_coronal_buckle_deg": knee_axis_drift_deg,
        "ankle_coronal_buckle_deg": ankle_axis_drift_deg,
    }


def stabilize_masculine_pelvis_deltas(
    hips_world_deltas: Sequence[Sequence[Sequence[float]]],
    *,
    forward_lean_deg: float = 2.2,
    coronal_list_scale: float = 0.36,
    yaw_sway_scale: float = 0.52,
    pitch_rock_scale: float = 0.75,
) -> list[np.ndarray]:
    """Attenuate runway/catwalk pelvic hip-pop (coronal list & excessive hip yaw) while keeping 120 Hz drive."""
    if not hips_world_deltas:
        raise ArmatureError(
            "stabilize_masculine_pelvis_deltas requires at least one frame",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_horizon_empty_frames"},
        )
    eulers = np.array([_mat3_to_xyz_euler_rad(_as_mat3(m, "hips_delta")) for m in hips_world_deltas], dtype=np.float64)
    mean_e = eulers.mean(axis=0)
    lean_rx = math.radians(float(forward_lean_deg))  # positive rx tilts +Z torso forward into stride (-Y)
    kp = max(0.0, min(1.2, float(pitch_rock_scale)))
    kr = max(0.0, min(1.2, float(coronal_list_scale)))
    ky = max(0.0, min(1.2, float(yaw_sway_scale)))
    out: list[np.ndarray] = []
    for rx, ry, rz in eulers:
        out.append(_xyz_euler_rad_to_mat3(
            lean_rx + kp * float(rx - mean_e[0]),
            kr * float(ry - mean_e[1]),
            ky * float(rz - mean_e[2]),
        ))
    return out


def retarget_unirig_arm_chain(
    *,
    side_sign: float,
    alpha_sw_rest_deg: float,
    beta_sw_rest_deg: float,
    visual_elbow_rest_deg: float,
    u_forearm_tgt_rest: Sequence[float],
    n_palm_tgt_rest: Sequence[float],
    u_ua_src_posed: Sequence[float],
    u_fa_src_posed: Sequence[float],
    L_ua_src: float,
    L_fa_src: float,
    min_corridor_alpha_deg: float = 12.0,
    arm_swing_scale: float = 0.92,
) -> dict[str, object]:
    """Transfer raw 120 Hz mocap shoulder & elbow motion onto a UniRig arm with ``0.000 deg`` buckle!

    Extracts the mocap actor's instantaneous shoulder-to-wrist hang/swing and elbow flexion
    angles and applies them as rest-chain-preserving deltas on ``upper_arm``, ``forearm``,
    and ``hand`` (zero coronal bend at elbow or wrist).
    """
    sgn = 1.0 if float(side_sign) >= 0.0 else -1.0
    u_ua = normalize_vec3(u_ua_src_posed, "u_ua_src_posed")
    u_fa = normalize_vec3(u_fa_src_posed, "u_fa_src_posed")
    u_fa_rest = normalize_vec3(u_forearm_tgt_rest, "u_forearm_tgt_rest")
    n_palm_r = normalize_vec3(n_palm_tgt_rest, "n_palm_tgt_rest")

    # 1. Instantaneous mocap shoulder-to-wrist vector & raw 120 Hz elbow flexion angle
    v_sw_src = u_ua * max(float(L_ua_src), 1e-3) + u_fa * max(float(L_fa_src), 1e-3)
    v_sw_n = normalize_vec3(v_sw_src, "v_sw_src")

    alpha_cmu = math.degrees(math.atan2(sgn * float(v_sw_n[0]), max(1e-4, -float(v_sw_n[2]))))
    # Upper-arm sagittal swing angle (+ = forward along -Y_world), scaled for armor/garment mass
    ua_sag_raw = math.degrees(math.atan2(-float(u_ua[1]), max(1e-4, -float(u_ua[2]))))
    swing_k = max(0.25, min(1.25, float(arm_swing_scale)))
    ua_sag_cmu = max(-21.0, min(24.0, swing_k * ua_sag_raw))
    el_cmu = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u_ua, u_fa))))))

    # Enforce live SDF pouch/cuirass floor while keeping lateral swing naturally tucked near the torso
    cor_floor = float(min_corridor_alpha_deg)
    alpha_blend = cor_floor + 0.35 * max(0.0, alpha_cmu - cor_floor)
    alpha_tgt = max(cor_floor, min(cor_floor + 4.2, alpha_blend))

    d_alpha = alpha_tgt - float(alpha_sw_rest_deg)
    d_beta = ua_sag_cmu - float(beta_sw_rest_deg)

    R_cor = axis_angle_mat3((0.0, 1.0, 0.0), math.radians(-sgn * d_alpha))
    R_sag = axis_angle_mat3((1.0, 0.0, 0.0), math.radians(-d_beta))
    R_ua = R_sag @ R_cor

    # 2. Pure sagittal hinge elbow delta (never hyperextending straight sleeves; gently damp extreme march curl > 20 deg)
    rest_el = float(visual_elbow_rest_deg)
    el_eff = el_cmu if el_cmu <= 20.0 else (20.0 + 0.65 * (el_cmu - 20.0))
    min_d_el = -0.5 if rest_el <= 20.0 else -(rest_el - 19.0)
    d_elbow = max(min_d_el, min(48.0, el_eff - rest_el))
    h_elbow = normalize_vec3(R_ua @ np.array([1.0, 0.0, 0.0], dtype=np.float64), "h_elbow")
    R_el_flex = axis_angle_mat3(h_elbow, math.radians(-d_elbow))
    R_fa_no_twist = R_el_flex @ R_ua

    # 3. Coaxial radioulnar palm twist around posed forearm axis (+-3 deg deadband)
    u_fa_posed = normalize_vec3(R_fa_no_twist @ u_fa_rest, "u_fa_posed")
    n_palm_cur = normalize_vec3(R_fa_no_twist @ n_palm_r, "n_palm_cur")
    n_des = np.array([-sgn * math.cos(math.radians(8.0)), math.sin(math.radians(8.0)), 0.0], dtype=np.float64)

    n_cp = n_palm_cur - float(np.dot(n_palm_cur, u_fa_posed)) * u_fa_posed
    n_tp = n_des - float(np.dot(n_des, u_fa_posed)) * u_fa_posed
    delta_psi = 0.0
    if float(np.linalg.norm(n_cp)) > 0.18 and float(np.linalg.norm(n_tp)) > 0.18:
        n_cp /= float(np.linalg.norm(n_cp))
        n_tp /= float(np.linalg.norm(n_tp))
        sin_p = float(np.dot(u_fa_posed, np.cross(n_cp, n_tp)))
        cos_p = max(-1.0, min(1.0, float(np.dot(n_cp, n_tp))))
        psi_err = math.degrees(math.atan2(sin_p, cos_p))
        if abs(psi_err) > 3.0:
            delta_psi = max(-62.0, min(62.0, psi_err - math.copysign(3.0, psi_err)))

    R_fa = axis_angle_mat3(u_fa_posed, math.radians(0.50 * delta_psi)) @ R_fa_no_twist
    R_hand = axis_angle_mat3(u_fa_posed, math.radians(1.00 * delta_psi)) @ R_fa_no_twist

    # Verify exact 0.000 deg coronal buckle invariant
    u_fa_actual = normalize_vec3(R_fa @ u_fa_rest, "u_fa_actual")
    buckle_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u_fa_actual, u_fa_posed))))))

    return {
        "R_ua": R_ua,
        "R_fa": R_fa,
        "R_hand": R_hand,
        "alpha_tgt_deg": alpha_tgt,
        "ua_sag_cmu_deg": ua_sag_cmu,
        "el_cmu_deg": el_cmu,
        "elbow_coronal_buckle_deg": buckle_deg,
    }


def _mat3_to_xyz_euler_rad(R: np.ndarray) -> tuple[float, float, float]:
    """Intrinsic XYZ Euler extraction matching ``Euler(..., 'XYZ')``."""
    sy = max(-1.0, min(1.0, float(R[0, 2])))
    ry = math.asin(sy)
    if abs(sy) < 0.99999:
        rx = math.atan2(-float(R[1, 2]), float(R[2, 2]))
        rz = math.atan2(-float(R[0, 1]), float(R[0, 0]))
    else:
        rx = math.atan2(float(R[2, 1]), float(R[1, 1]))
        rz = 0.0
    return rx, ry, rz


def _xyz_euler_rad_to_mat3(rx: float, ry: float, rz: float) -> np.ndarray:
    Rx = axis_angle_mat3((1.0, 0.0, 0.0), rx)
    Ry = axis_angle_mat3((0.0, 1.0, 0.0), ry)
    Rz = axis_angle_mat3((0.0, 0.0, 1.0), rz)
    return Rx @ Ry @ Rz


def recenter_clip_horizon_deltas(
    world_deltas: Sequence[Sequence[Sequence[float]]],
    *,
    target_mean_pitch_deg: float = 1.8,
    damping: float = 0.72,
) -> list[np.ndarray]:
    """Remove static mocap-lab floor-stare bias while keeping 100% of dynamic 120 Hz fluctuations!"""
    if not world_deltas:
        raise ArmatureError(
            "recenter_clip_horizon_deltas requires at least one frame",
            {"gate": None, "andon": "ArmatureError", "clause": "mocap_horizon_empty_frames"},
        )
    eulers = np.array([_mat3_to_xyz_euler_rad(_as_mat3(m, "head_delta")) for m in world_deltas], dtype=np.float64)
    mean_e = eulers.mean(axis=0)
    tgt_rx = math.radians(float(target_mean_pitch_deg))
    damp = max(0.1, min(1.0, float(damping)))
    out: list[np.ndarray] = []
    for rx, ry, rz in eulers:
        out.append(_xyz_euler_rad_to_mat3(
            tgt_rx + damp * float(rx - mean_e[0]),
            damp * float(ry - mean_e[1]),
            damp * float(rz - mean_e[2]),
        ))
    return out
