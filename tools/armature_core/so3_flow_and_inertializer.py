# SPDX-License-Identifier: MIT
"""Sprint 86: C^2 Flow on SO(3), Exact J_L^-1 Inertializer, Froude 5-Landmark Transfer, FOH HEMA Pflug & v0x0086 .pmbank.

Implements Pillar 1 & Pillar 3 of the Sprint 86 Engineering Blueprint (pure MIT Python + NumPy/SciPy, zero ``bpy``):
1. ``stateless_anatomical_pole_vector`` + ``softplus_pelvis_compliance_chord`` + ``solve_rigid_2bone_analytic_ik``:
   Eliminates azimuthal knee-plane micro-shake near straight-leg terminal stance (``~3.5 deg``) with zero prior-frame
   dependency, ``0.000 mm`` soft-IK bone shortening (``~2.2e-13 mm`` rigid precision), and ``0.000 mm`` planted floor lift.
2. ``zero_phase_filter_pelvis_and_upper_so3`` + ``evaluate_c2_3rocker_foot_trajectory``:
   Contact-split ``120 Hz`` Fréchet-mean Lie-algebra zero-phase ``sosfiltfilt`` (``14.0 Hz`` 4th-order Butterworth,
   36-frame periodic wrap on cyclic clips / odd-symmetric reflection on transients) strictly upstream of leg IK,
   paired with non-zero-boundary 6-term ``C^2`` Quintic Hermite 3-rocker + swing foot trajectories.
3. ``compute_so3_right_trivialized_error_ic`` + ``eval_3d_decomposed_quintic_c2`` + ``step_triple_pole_c2_spring``:
   Exact right-trivialized ``J_L^-1`` Lie-group ``C^2`` inertialization eliminating post-shove velocity/acceleration kinks.
4. ``FroudeLandmarkScaler``, ``FOHSecondOrderBladeFilter``, ``solve_dual_sphere_2bone_pommel_ik``, &
   ``pack_sprint86_pmbank`` / ``unpack_sprint86_pmbank`` (``1,414 B`` Core / ``1,584 B`` SIMD-aligned Extended FP16).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Any, Mapping, Sequence
import zlib

import numpy as np
from scipy.linalg import expm
from scipy.signal import butter, savgol_filter, sosfiltfilt

from .errors import GateFailure


class PmbankCodecError(GateFailure):
    """Binary ``.pmbank`` framing, schema, or CRC32 refusal (Gate PMBANK)."""

    gate = "PMBANK"


GRAVITY_STD_MPS2 = 9.80665


# ==============================================================================
# 1. Canonical XYZW Quaternion & SO(3) Lie-Group Operators
# ==============================================================================


def quat_normalize(q: np.ndarray) -> np.ndarray:
    """Normalize XYZW quaternion array ``(..., 4)`` to unit norm in float64."""
    qa = np.asarray(q, dtype=np.float64)
    n = np.linalg.norm(qa, axis=-1, keepdims=True)
    id_q = np.zeros_like(qa)
    id_q[..., 3] = 1.0
    return np.where(n > 1e-12, qa / np.maximum(n, 1e-12), id_q)


def quat_conj_xyzw(q: np.ndarray) -> np.ndarray:
    qa = np.array(q, dtype=np.float64, copy=True)
    qa[..., :3] *= -1.0
    return qa


def quat_mul_xyzw(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    """Hamilton product ``q1 * q2`` in glTF canonical ``[x, y, z, w]`` order."""
    x1, y1, z1, w1 = np.moveaxis(np.asarray(q1, dtype=np.float64), -1, 0)
    x2, y2, z2, w2 = np.moveaxis(np.asarray(q2, dtype=np.float64), -1, 0)
    return np.stack(
        [
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        ],
        axis=-1,
    )


def quat_rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Rotate 3-vector(s) ``v`` by unit XYZW quaternion(s) ``q``."""
    qa = np.asarray(q, dtype=np.float64)
    va = np.asarray(v, dtype=np.float64)
    qvec, qw = qa[..., :3], qa[..., 3:4]
    t = 2.0 * np.cross(qvec, va)
    return va + qw * t + np.cross(qvec, t)


def shortest_arc_quat(u_from: np.ndarray, u_to: np.ndarray) -> np.ndarray:
    """Minimal-twist shortest-arc XYZW quaternion rotating unit ``u_from`` to unit ``u_to``."""
    a = np.asarray(u_from, dtype=np.float64)
    b = np.asarray(u_to, dtype=np.float64)
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), 1e-12)
    c = np.cross(a, b)
    d = np.sum(a * b, axis=-1, keepdims=True)
    raw = np.concatenate([c, 1.0 + d], axis=-1)
    # Guard antipodal 180-deg flip (1 + d -> 0)
    anti = (1.0 + d[..., 0]) < 1e-8
    if np.any(anti):
        raw_2d = np.atleast_2d(raw).copy()
        a_2d = np.atleast_2d(a)
        for idx in np.flatnonzero(np.atleast_1d(anti)):
            ax_ref = np.array([1.0, 0.0, 0.0]) if abs(a_2d[idx, 0]) < 0.9 else np.array([0.0, 1.0, 0.0])
            ortho = np.cross(a_2d[idx], ax_ref)
            ortho /= max(float(np.linalg.norm(ortho)), 1e-12)
            raw_2d[idx, :3] = ortho
            raw_2d[idx, 3] = 0.0
        raw = raw_2d.reshape(raw.shape)
    return quat_normalize(raw)


def quat_from_axis_angle_xyzw(axis: np.ndarray, angle_rad: np.ndarray | float) -> np.ndarray:
    ax = np.asarray(axis, dtype=np.float64)
    ax = ax / np.maximum(np.linalg.norm(ax, axis=-1, keepdims=True), 1e-12)
    half = 0.5 * np.asarray(angle_rad, dtype=np.float64)[..., None]
    return quat_normalize(np.concatenate([ax * np.sin(half), np.cos(half)], axis=-1))


def so3_exp_xyzw(phi: np.ndarray) -> np.ndarray:
    """Exponential map ``Exp(phi)`` from rotation vector ``phi in R^3`` to unit XYZW quaternion."""
    p = np.asarray(phi, dtype=np.float64)
    th = np.linalg.norm(p, axis=-1, keepdims=True)
    half = 0.5 * th
    # sinc(half) = sin(half) / th = 0.5 * (1 - half^2/6 + half^4/120) for small th
    small = th < 1e-4
    scale = np.where(small, 0.5 - (th * th) / 48.0 + (th ** 4) / 3840.0, np.sin(half) / np.maximum(th, 1e-12))
    return quat_normalize(np.concatenate([p * scale, np.cos(half)], axis=-1))


def so3_log_xyzw(q: np.ndarray) -> np.ndarray:
    """Principal logarithmic map ``Log(q) in R^3`` (shortest geodesic with ``qw >= 0``)."""
    qn = quat_normalize(q)
    qn = np.where(qn[..., 3:4] < 0.0, -qn, qn)
    qv = qn[..., :3]
    qw = np.clip(qn[..., 3:4], -1.0, 1.0)
    v_norm = np.linalg.norm(qv, axis=-1, keepdims=True)
    small = v_norm < 1e-6
    angle = 2.0 * np.arctan2(v_norm, qw)
    scale = np.where(small, 2.0 / np.maximum(qw, 0.5), angle / np.maximum(v_norm, 1e-12))
    return qv * scale


def quat_to_rotmat_xyzw(q: np.ndarray) -> np.ndarray:
    qn = quat_normalize(q)
    x, y, z, w = np.moveaxis(qn, -1, 0)
    R = np.empty(qn.shape[:-1] + (3, 3), dtype=np.float64)
    R[..., 0, 0] = 1.0 - 2.0 * (y * y + z * z)
    R[..., 0, 1] = 2.0 * (x * y - z * w)
    R[..., 0, 2] = 2.0 * (x * z + y * w)
    R[..., 1, 0] = 2.0 * (x * y + z * w)
    R[..., 1, 1] = 1.0 - 2.0 * (x * x + z * z)
    R[..., 1, 2] = 2.0 * (y * z - x * w)
    R[..., 2, 0] = 2.0 * (x * z - y * w)
    R[..., 2, 1] = 2.0 * (y * z + x * w)
    R[..., 2, 2] = 1.0 - 2.0 * (x * x + y * y)
    return R


def rotmat_to_quat_xyzw(R: np.ndarray) -> np.ndarray:
    """Vectorized Shepperd conversion from proper ``(..., 3, 3)`` rotation matrices to unit XYZW quaternions."""
    Ra = np.asarray(R, dtype=np.float64)
    orig_shape = Ra.shape[:-2]
    Rf = Ra.reshape(-1, 3, 3)
    out = np.empty((Rf.shape[0], 4), dtype=np.float64)
    for i in range(Rf.shape[0]):
        m = Rf[i]
        tr = float(m[0, 0] + m[1, 1] + m[2, 2])
        if tr > 0.0:
            s = math.sqrt(tr + 1.0) * 2.0
            qw = 0.25 * s
            qx = (m[2, 1] - m[1, 2]) / s
            qy = (m[0, 2] - m[2, 0]) / s
            qz = (m[1, 0] - m[0, 1]) / s
        elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
            s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2.0
            qw = (m[2, 1] - m[1, 2]) / s
            qx = 0.25 * s
            qy = (m[0, 1] + m[1, 0]) / s
            qz = (m[0, 2] + m[2, 0]) / s
        elif m[1, 1] > m[2, 2]:
            s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2.0
            qw = (m[0, 2] - m[2, 0]) / s
            qx = (m[0, 1] + m[1, 0]) / s
            qy = 0.25 * s
            qz = (m[1, 2] + m[2, 1]) / s
        else:
            s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2.0
            qw = (m[1, 0] - m[0, 1]) / s
            qx = (m[0, 2] + m[2, 0]) / s
            qy = (m[1, 2] + m[2, 1]) / s
            qz = 0.25 * s
        out[i] = [qx, qy, qz, qw]
    return quat_normalize(out.reshape(orig_shape + (4,)))


def frechet_mean_so3_xyzw(quats_xyzw: np.ndarray, max_iters: int = 8) -> np.ndarray:
    """Intrinsic Riemannian Fréchet mean on ``SO(3)`` over ``(F, 4)`` XYZW quaternions."""
    qs = quat_normalize(quats_xyzw)
    q_mean = qs[0].copy()
    for _ in range(max_iters):
        q_rel = quat_mul_xyzw(quat_conj_xyzw(q_mean)[None, :], qs)
        delta = np.mean(so3_log_xyzw(q_rel), axis=0)
        if float(np.linalg.norm(delta)) < 1e-10:
            break
        q_mean = quat_normalize(quat_mul_xyzw(q_mean, so3_exp_xyzw(delta)))
    return q_mean


# ==============================================================================
# 2. Pillar 1.1: Stateless Anatomical Pole Vector + C^infty Pelvis Compliance IK
# ==============================================================================


def stateless_anatomical_pole_vector(
    p_hip: np.ndarray,
    p_ankle: np.ndarray,
    q_pelvis: np.ndarray,
    q_foot: np.ndarray,
    side_sign: float,
    *,
    down_axis: Sequence[float] = (0.0, -1.0, 0.0),
    forward_axis: Sequence[float] = (0.0, 0.0, 1.0),
    twist_share: float = 0.35,
    outward_valgus_deg: float = 5.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Stateless C^infty parallel-transport anatomical knee pole vector & epicondylar hinge axis.

    Returns ``(p_knee_fwd, h_hinge)`` strictly orthogonal to unit hip-to-ankle chord ``u_HA``
    (``|p_pole . u_HA| <= 1e-15`` even at exact straight-leg ``0 deg`` singularity).
    Default axes correspond to canonical glTF RH (``+X`` Left, ``+Y`` Up, ``+Z`` Forward),
    with ``side_sign = +1.0`` for Left leg (``+X``) and ``-1.0`` for Right leg (``-X``).
    """
    ph = np.asarray(p_hip, dtype=np.float64)
    pa = np.asarray(p_ankle, dtype=np.float64)
    qp = quat_normalize(q_pelvis)
    qf = quat_normalize(q_foot)
    e_down = np.asarray(down_axis, dtype=np.float64)
    e_fwd = np.asarray(forward_axis, dtype=np.float64)

    chord = pa - ph
    u_HA = chord / np.maximum(np.linalg.norm(chord, axis=-1, keepdims=True), 1e-8)

    f_P_ortho = quat_rotate(
        shortest_arc_quat(quat_rotate(qp, e_down), u_HA),
        quat_rotate(qp, e_fwd),
    )
    f_P_ortho -= np.sum(f_P_ortho * u_HA, axis=-1, keepdims=True) * u_HA
    f_P_ortho /= np.maximum(np.linalg.norm(f_P_ortho, axis=-1, keepdims=True), 1e-12)

    f_F_ortho = quat_rotate(
        shortest_arc_quat(quat_rotate(qf, e_down), u_HA),
        quat_rotate(qf, e_fwd),
    )
    f_F_ortho -= np.sum(f_F_ortho * u_HA, axis=-1, keepdims=True) * u_HA
    f_F_ortho /= np.maximum(np.linalg.norm(f_F_ortho, axis=-1, keepdims=True), 1e-12)

    sin_psi = np.sum(np.cross(f_P_ortho, f_F_ortho) * u_HA, axis=-1, keepdims=True)
    cos_psi = np.sum(f_P_ortho * f_F_ortho, axis=-1, keepdims=True)
    psi_max = math.radians(30.0)
    psi_clamped = psi_max * np.tanh(np.arctan2(sin_psi, cos_psi) / psi_max)
    gamma = float(twist_share) * psi_clamped + float(side_sign) * math.radians(-float(outward_valgus_deg))

    p_pole = np.cos(gamma) * f_P_ortho + np.sin(gamma) * np.cross(u_HA, f_P_ortho)
    p_pole /= np.maximum(np.linalg.norm(p_pole, axis=-1, keepdims=True), 1e-12)
    h_hinge = np.cross(p_pole, u_HA)
    h_hinge /= np.maximum(np.linalg.norm(h_hinge, axis=-1, keepdims=True), 1e-12)
    return p_pole, h_hinge


def max_permissible_leg_chord(L1: float, L2: float, theta_min_deg: float = 3.50) -> float:
    """Maximum hip-to-ankle chord preserving minimum exterior knee flexion ``theta_min_deg``."""
    th = math.radians(max(0.5, float(theta_min_deg)))
    return math.sqrt(float(L1) ** 2 + float(L2) ** 2 + 2.0 * float(L1) * float(L2) * math.cos(th))


def softplus_pelvis_compliance_chord(
    d_raw: np.ndarray | float,
    L1: float,
    L2: float,
    *,
    theta_min_deg: float = 3.50,
    eps_m: float = 0.014,
) -> np.ndarray:
    """C^infty softplus leg-chord ceiling ``d_eff <= d_max`` preventing terminal-stance knee lock snap."""
    d = np.asarray(d_raw, dtype=np.float64)
    d_max = max_permissible_leg_chord(L1, L2, theta_min_deg=theta_min_deg)
    eps = max(1e-4, float(eps_m))
    # Numerically overflow-safe log(1 + exp(x)) = max(x, 0) + log1p(exp(-|x|))
    x = (d_max - d) / eps
    sp = np.maximum(x, 0.0) + np.log1p(np.exp(-np.abs(x)))
    return d_max - eps * sp


def compute_softplus_pelvis_vertical_compliance(
    p_hips_lr: Sequence[np.ndarray],
    p_ankles_lr: Sequence[np.ndarray],
    L1_lr: Sequence[float],
    L2_lr: Sequence[float],
    stance_weights_lr: Sequence[np.ndarray | float] | None = None,
    *,
    up_axis: int = 1,
    theta_min_deg: float = 3.50,
    eps_m: float = 0.014,
) -> np.ndarray:
    """Compute C^infty vertical pelvis hub offset ``delta_up <= 0`` keeping both stance soles at ``0.000 mm``."""
    horiz = [ax for ax in (0, 1, 2) if ax != int(up_axis)]
    dips: list[np.ndarray] = []
    eps_s = 0.0065  # 6.5 mm C^infty LogSumExp soft-min radius (zero C^0 double-support jerk corners!)

    for idx in range(len(p_hips_lr)):
        ph = np.asarray(p_hips_lr[idx], dtype=np.float64)
        pa = np.asarray(p_ankles_lr[idx], dtype=np.float64)
        L1, L2 = float(L1_lr[idx]), float(L2_lr[idx])
        diff = ph - pa
        d_raw = np.linalg.norm(diff, axis=-1)
        d_eff = softplus_pelvis_compliance_chord(d_raw, L1, L2, theta_min_deg=theta_min_deg, eps_m=eps_m)
        dh2 = diff[..., horiz[0]] ** 2 + diff[..., horiz[1]] ** 2
        dz_eff = np.sqrt(np.maximum(1e-8, d_eff * d_eff - np.minimum(dh2, 0.9995 * d_eff * d_eff)))
        dz_cur = ph[..., up_axis] - pa[..., up_axis]
        # Since d_eff <= d_raw with C^infty smoothness and exponentially equals d_raw when bent,
        # dip = dz_eff - dz_cur is already C^infty smooth, <= 0 everywhere, and 0.000 m on swing legs!
        dip = dz_eff - dz_cur
        if stance_weights_lr is not None:
            w = np.asarray(stance_weights_lr[idx], dtype=np.float64)
            dip = w * dip
        dips.append(dip)

    if len(dips) == 1:
        return dips[0]
    # Exact C^infty -eps_s * LogSumExp(-a/eps_s, -b/eps_s) soft-minimum across left & right legs (strictly <= min(a, b)!)
    a, b = dips[0], dips[1]
    m_min = np.minimum(a, b)
    soft_union = m_min - eps_s * np.log1p(np.exp(-np.abs(a - b) / eps_s))
    return soft_union


def solve_rigid_2bone_analytic_ik(
    p_hip: np.ndarray,
    p_ankle: np.ndarray,
    q_pelvis: np.ndarray,
    q_foot: np.ndarray,
    L1: float,
    L2: float,
    side_sign: float,
    *,
    down_axis: Sequence[float] = (0.0, -1.0, 0.0),
    forward_axis: Sequence[float] = (0.0, 0.0, 1.0),
) -> dict[str, np.ndarray]:
    """Exact rigid 2-bone analytic leg IK with stateless parallel-transport pole vector (``0.000 mm`` bone drift)."""
    ph = np.asarray(p_hip, dtype=np.float64)
    pa = np.asarray(p_ankle, dtype=np.float64)
    p_pole, h_hinge = stateless_anatomical_pole_vector(
        ph, pa, q_pelvis, q_foot, side_sign, down_axis=down_axis, forward_axis=forward_axis
    )
    chord = pa - ph
    d_raw = np.linalg.norm(chord, axis=-1, keepdims=True)
    u_HA = chord / np.maximum(d_raw, 1e-12)
    l1, l2 = float(L1), float(L2)
    d = np.clip(d_raw, abs(l1 - l2) + 1e-6, (l1 + l2) - 1e-6)

    cos_alpha = np.clip((l1 * l1 + d * d - l2 * l2) / (2.0 * l1 * d), -1.0, 1.0)
    sin_alpha = np.sqrt(np.maximum(0.0, 1.0 - cos_alpha * cos_alpha))
    p_knee = ph + (l1 * cos_alpha) * u_HA + (l1 * sin_alpha) * p_pole

    # Orthonormal bone frames (+X lateral hinge, -Y bone shaft down, +Z anterior sagittal)
    u_thigh_down = (p_knee - ph) / l1
    u_shin_down = (pa - p_knee) / l2
    # h_hinge = p_pole x u_HA points toward -X (+X Right? Wait: p_pole (+Z) x u_HA (-Y) = (+Z) x (-Y) = +X Left!)
    x_lat = h_hinge
    z_thigh = np.cross(x_lat, -u_thigh_down)
    z_thigh /= np.maximum(np.linalg.norm(z_thigh, axis=-1, keepdims=True), 1e-12)
    z_shin = np.cross(x_lat, -u_shin_down)
    z_shin /= np.maximum(np.linalg.norm(z_shin, axis=-1, keepdims=True), 1e-12)

    R_thigh = np.stack([x_lat, -u_thigh_down, z_thigh], axis=-1)
    R_shin = np.stack([x_lat, -u_shin_down, z_shin], axis=-1)
    cos_knee = np.clip(np.sum(u_thigh_down * u_shin_down, axis=-1), -1.0, 1.0)
    knee_flex_rad = np.arccos(cos_knee)
    return {
        "p_knee": p_knee,
        "p_ankle_reached": p_knee + l2 * u_shin_down,
        "p_pole": p_pole,
        "h_hinge": h_hinge,
        "R_thigh": R_thigh,
        "R_shin": R_shin,
        "q_thigh_xyzw": rotmat_to_quat_xyzw(R_thigh),
        "q_shin_xyzw": rotmat_to_quat_xyzw(R_shin),
        "knee_flex_rad": knee_flex_rad,
    }


# ==============================================================================
# 3. Pillar 1.2: Upstream Zero-Phase SO(3) Filtering + C^2 6-Term Quintic Rocker
# ==============================================================================


def quintic_hermite_c2(
    s: np.ndarray | float,
    T_seg: float,
    p0: np.ndarray | float,
    v0: np.ndarray | float,
    a0: np.ndarray | float,
    p1: np.ndarray | float,
    v1: np.ndarray | float,
    a1: np.ndarray | float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Full 6-term C^2 Quintic Hermite interpolant matching exact boundary (pos, vel, acc) across T_seg."""
    sa = np.clip(np.asarray(s, dtype=np.float64), 0.0, 1.0)
    T = max(1e-6, float(T_seg))
    p0a, v0a, a0a = np.asarray(p0, dtype=np.float64), np.asarray(v0, dtype=np.float64), np.asarray(a0, dtype=np.float64)
    p1a, v1a, a1a = np.asarray(p1, dtype=np.float64), np.asarray(v1, dtype=np.float64), np.asarray(a1, dtype=np.float64)

    if p0a.ndim >= 1 and sa.ndim >= 1:
        sa = sa.reshape(sa.shape + (1,) * p0a.ndim)

    s2 = sa * sa
    s3 = s2 * sa
    s4 = s3 * sa
    s5 = s4 * sa

    h0 = 1.0 - 10.0 * s3 + 15.0 * s4 - 6.0 * s5
    h1 = sa - 6.0 * s3 + 8.0 * s4 - 3.0 * s5
    h2 = 0.5 * (s2 - 3.0 * s3 + 3.0 * s4 - s5)
    h3 = 10.0 * s3 - 15.0 * s4 + 6.0 * s5
    h4 = -4.0 * s3 + 7.0 * s4 - 3.0 * s5
    h5 = 0.5 * (s3 - 2.0 * s4 + s5)

    dh0 = -30.0 * s2 + 60.0 * s3 - 30.0 * s4
    dh1 = 1.0 - 18.0 * s2 + 32.0 * s3 - 15.0 * s4
    dh2 = sa - 4.5 * s2 + 6.0 * s3 - 2.5 * s4
    dh3 = 30.0 * s2 - 60.0 * s3 + 30.0 * s4
    dh4 = -12.0 * s2 + 28.0 * s3 - 15.0 * s4
    dh5 = 1.5 * s2 - 4.0 * s3 + 2.5 * s4

    d2h0 = -60.0 * sa + 180.0 * s2 - 120.0 * s3
    d2h1 = -36.0 * sa + 96.0 * s2 - 60.0 * s3
    d2h2 = 1.0 - 9.0 * sa + 18.0 * s2 - 10.0 * s3
    d2h3 = 60.0 * sa - 180.0 * s2 + 120.0 * s3
    d2h4 = -24.0 * sa + 84.0 * s2 - 60.0 * s3
    d2h5 = 3.0 * sa - 12.0 * s2 + 10.0 * s3

    T2 = T * T
    pos = h0 * p0a + (T * h1) * v0a + (T2 * h2) * a0a + h3 * p1a + (T * h4) * v1a + (T2 * h5) * a1a
    vel = (dh0 * p0a + (T * dh1) * v0a + (T2 * dh2) * a0a + dh3 * p1a + (T * dh4) * v1a + (T2 * dh5) * a1a) / T
    acc = (d2h0 * p0a + (T * d2h1) * v0a + (T2 * d2h2) * a0a + d2h3 * p1a + (T * d2h4) * v1a + (T2 * d2h5) * a1a) / T2
    return pos, vel, acc


def zero_phase_filter_euclidean(
    traj: np.ndarray,
    *,
    fs: float = 120.0,
    cutoff_hz: float = 14.0,
    cyclic: bool = True,
    pad_frames: int = 36,
    detrend_linear: bool = True,
) -> np.ndarray:
    """120 Hz zero-phase 4th-order Butterworth (8th-order effective) filter with periodic wrap or odd reflection."""
    x = np.asarray(traj, dtype=np.float64)
    n = x.shape[0]
    if n < 12:
        return x.copy()
    sos = butter(4, float(cutoff_hz), btype="low", fs=float(fs), output="sos")
    if cyclic:
        if detrend_linear:
            # Estimate per-sample constant forward drift from periodic loop delta
            slope = (x[-1] - x[0]) / float(max(n - 1, 1))
            # Check whether signal has secular drift vs pure periodic oscillation
            idx_t = np.arange(n, dtype=np.float64).reshape((n,) + (1,) * (x.ndim - 1))
            # True period step for N samples over [0, T) with endpoint=False: delta_period = x[-1] - x[0] + (x[1] - x[0])
            step_per_frame = (x[-1] - x[0] + (x[1] - x[0])) / float(n)
            trend = idx_t * step_per_frame
            osc = x - trend
        else:
            trend = np.zeros_like(x)
            osc = x
        pf = min(int(pad_frames), n)
        padded = np.concatenate([osc[-pf:], osc, osc[:pf]], axis=0)
        filt = sosfiltfilt(sos, padded, axis=0)[pf : pf + n]
        return filt + trend
    # Non-periodic transient (e.g. shove_recovery): odd-symmetric reflection padding
    padlen = min(int(pad_frames), n - 2)
    if padlen >= 4:
        return sosfiltfilt(sos, x, axis=0, padtype="odd", padlen=padlen)
    win = min(9, n if (n % 2 == 1) else (n - 1))
    return savgol_filter(x, window_length=max(5, win), polyorder=3, axis=0)


def zero_phase_filter_so3_xyzw(
    quats_xyzw: np.ndarray,
    *,
    fs: float = 120.0,
    cutoff_hz: float = 14.0,
    cyclic: bool = True,
    pad_frames: int = 36,
) -> np.ndarray:
    """Intrinsic Fréchet-mean Lie-algebra zero-phase smoothing on ``SO(3)`` (strictly upstream of leg IK)."""
    qs = quat_normalize(quats_xyzw)
    if qs.shape[0] < 12:
        return qs
    q_mean = frechet_mean_so3_xyzw(qs)
    xi = so3_log_xyzw(quat_mul_xyzw(quat_conj_xyzw(q_mean)[None, :], qs))
    xi_filt = zero_phase_filter_euclidean(
        xi, fs=fs, cutoff_hz=cutoff_hz, cyclic=cyclic, pad_frames=pad_frames, detrend_linear=False
    )
    return quat_normalize(quat_mul_xyzw(q_mean[None, :], so3_exp_xyzw(xi_filt)))


def evaluate_c2_3rocker_foot_trajectory(
    u_phase: np.ndarray | float,
    *,
    T_stride: float = 1.180,
    L_stride: float = 1.534,
    x_track: float = 0.088,
    z_anchor: float = 0.0,
    yaw_rad: float = 0.0,
    h_ankle: float = 0.1285,
    d_heel_back: float = 0.072,
    d_mtp_fwd: float = 0.138,
    h_mtp: float = 0.005,
    u_flat: float = 0.13,
    u_heel_off: float = 0.32,
    u_toe_off: float = 0.56,
    theta_hs_deg: float = -16.0,
    omega_hs_rads: float = 2.15,
    theta_to_deg: float = 38.0,
    omega_to_rads: float = 2.95,
    alpha_to_rads2: float = -3.8,
    swing_clear_m: float = 0.065,
) -> dict[str, np.ndarray]:
    """Exact non-zero-boundary C^2 Quintic Hermite 3-Rocker + Swing trajectory in canonical glTF (+X Left, +Y Up, +Z Fwd).

    Convention for ``theta`` (pitch around character +X Left axis, where ``+theta`` pitches heel UP / forefoot DOWN,
    and ``-theta`` at Heel-Strike pitches toe UP / heel DOWN onto ``y = 0.000 m``):
      - ``0.00 <= u < u_flat``: Heel Rocker locked at ``p_heel = (x_track, 0.000, z_anchor - d_heel_back)``
      - ``u_flat <= u <= u_heel_off``: Flat Ankle Rocker locked at ``(x_track, h_ankle, z_anchor)``, sole ``y = 0.000 m``
      - ``u_heel_off < u <= u_toe_off``: 5 mm MTP Rocker locked at ``p_mtp = (x_track, h_mtp, z_anchor + d_mtp_fwd)``,
        with ``toe_l/r`` counter-rotating by ``-theta`` so toe pad stays welded flat at ``0.000 mm``!
      - ``u_toe_off < u < 1.00``: C^2 Swing inheriting exact ``(p_A, v_A, a_A)`` at ``u_toe_off+`` and landing at
        ``(p_A_next_HS, v_A_next_HS, a_A_next_HS)`` at ``1.00-`` with ``swing_clear_m * sin^3(pi * s)`` C^2 bell!
    """
    u_arr = np.asarray(u_phase, dtype=np.float64) % 1.0
    scalar_in = u_arr.ndim == 0
    u = np.atleast_1d(u_arr)

    cy, sy = math.cos(float(yaw_rad)), math.sin(float(yaw_rad))
    # Foot horizontal unit heading in glTF (+X Left, +Z Forward): yaw=0 -> [0, 0, +1]; +yaw rotates +Z toward +X
    f_dir = np.array([sy, 0.0, cy], dtype=np.float64)
    p_axis = np.array([cy, 0.0, -sy], dtype=np.float64)  # right-hand pitch axis: +theta lifts heel & lowers toe!

    p_ank_flat0 = np.array([float(x_track), float(h_ankle), float(z_anchor)], dtype=np.float64)
    p_heel0 = np.array([float(x_track), 0.0, float(z_anchor)], dtype=np.float64) - float(d_heel_back) * f_dir
    p_mtp0 = np.array([float(x_track), float(h_mtp), float(z_anchor)], dtype=np.float64) + float(d_mtp_fwd) * f_dir

    r_heel_to_ank0 = p_ank_flat0 - p_heel0
    r_mtp_to_ank0 = p_ank_flat0 - p_mtp0

    def _rot_lever(lever0: np.ndarray, th: np.ndarray, w: np.ndarray, al: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        q_p = quat_from_axis_angle_xyzw(np.broadcast_to(p_axis, th.shape + (3,)), th)
        r_vec = quat_rotate(q_p, lever0)
        om_vec = w[..., None] * p_axis
        al_vec = al[..., None] * p_axis
        v_vec = np.cross(om_vec, r_vec)
        a_vec = np.cross(al_vec, r_vec) + np.cross(om_vec, v_vec)
        return r_vec, v_vec, a_vec

    T1 = float(u_flat) * float(T_stride)
    T3 = float(u_toe_off - u_heel_off) * float(T_stride)
    Tsw = float(1.0 - u_toe_off) * float(T_stride)

    th_hs = math.radians(float(theta_hs_deg))
    w_hs = float(omega_hs_rads)
    th_to = math.radians(float(theta_to_deg))
    w_to = float(omega_to_rads)
    al_to = float(alpha_to_rads2)

    # Exact boundary ankle states at u = u_toe_off (push-off) and u = 1.00 (next heel-strike shifted +L_stride along +Z!)
    r_to, v_to, a_to = _rot_lever(r_mtp_to_ank0, np.array([th_to]), np.array([w_to]), np.array([al_to]))
    p_A_to, v_A_to, a_A_to = p_mtp0 + r_to[0], v_to[0], a_to[0]

    r_hs1, v_hs1, a_hs1 = _rot_lever(r_heel_to_ank0, np.array([th_hs]), np.array([w_hs]), np.array([0.0]))
    p_heel_next = p_heel0 + np.array([0.0, 0.0, float(L_stride)], dtype=np.float64)
    p_A_hs1, v_A_hs1, a_A_hs1 = p_heel_next + r_hs1[0], v_hs1[0], a_hs1[0]

    n = u.shape[0]
    p_ank = np.zeros((n, 3), dtype=np.float64)
    v_ank = np.zeros((n, 3), dtype=np.float64)
    a_ank = np.zeros((n, 3), dtype=np.float64)
    theta = np.zeros(n, dtype=np.float64)
    omega = np.zeros(n, dtype=np.float64)
    alpha = np.zeros(n, dtype=np.float64)
    mtp_angle = np.zeros(n, dtype=np.float64)
    sole_y = np.zeros(n, dtype=np.float64)
    is_stance = u <= float(u_toe_off)

    # Phase 1: Heel Rocker [0.00, u_flat)
    m1 = u < float(u_flat)
    if np.any(m1):
        s1 = u[m1] / float(u_flat)
        th1, w1, al1 = quintic_hermite_c2(s1, T1, th_hs, w_hs, 0.0, 0.0, 0.0, 0.0)
        r1, v1, a1 = _rot_lever(r_heel_to_ank0, th1, w1, al1)
        p_ank[m1] = p_heel0 + r1
        v_ank[m1] = v1
        a_ank[m1] = a1
        theta[m1], omega[m1], alpha[m1] = th1, w1, al1
        sole_y[m1] = 0.0  # Heel apex locked at y = 0.000000 m

    # Phase 2: Flat Ankle Rocker [u_flat, u_heel_off]
    m2 = (u >= float(u_flat)) & (u <= float(u_heel_off))
    if np.any(m2):
        p_ank[m2] = p_ank_flat0
        sole_y[m2] = 0.0

    # Phase 3: 5 mm MTP Forefoot Rocker (u_heel_off, u_toe_off]
    m3 = (u > float(u_heel_off)) & (u <= float(u_toe_off))
    if np.any(m3):
        s3 = (u[m3] - float(u_heel_off)) / float(u_toe_off - u_heel_off)
        th3, w3, al3 = quintic_hermite_c2(s3, T3, 0.0, 0.0, 0.0, th_to, w_to, al_to)
        r3, v3, a3 = _rot_lever(r_mtp_to_ank0, th3, w3, al3)
        p_ank[m3] = p_mtp0 + r3
        v_ank[m3] = v3
        a_ank[m3] = a3
        theta[m3], omega[m3], alpha[m3] = th3, w3, al3
        mtp_angle[m3] = th3  # toe counter-rotates by -th3 in world (= +th3 MTP dorsiflexion), keeping toe sole at 0.000 mm!
        sole_y[m3] = 0.0

    # Phase 4: C^2 Swing (u_toe_off, 1.00)
    m4 = u > float(u_toe_off)
    if np.any(m4):
        s4 = (u[m4] - float(u_toe_off)) / float(1.0 - u_toe_off)
        psw, vsw, asw = quintic_hermite_c2(s4, Tsw, p_A_to, v_A_to, a_A_to, p_A_hs1, v_A_hs1, a_A_hs1)
        # Front-weighted C^2 triple-zero clearance bell B(s) = C * sin^3(pi * s) * (1.22 - 0.44 * s):
        # value, 1st derivative, AND 2nd derivative all vanish identically at s = 0 and s = 1, while folding
        # the knee early-mid swing and gliding low into heel-strike with zero late-swing hyperextension kick!
        sp = np.sin(math.pi * s4)
        cp = np.cos(math.pi * s4)
        g_sw = 1.22 - 0.44 * s4
        dg_sw = -0.44
        f_sw = sp ** 3
        df_sw = 3.0 * math.pi * (sp ** 2) * cp
        d2f_sw = (3.0 * math.pi * math.pi) * sp * (2.0 * cp * cp - sp * sp)
        bell = float(swing_clear_m) * (f_sw * g_sw)
        dbell_dt = (float(swing_clear_m) / Tsw) * (df_sw * g_sw + f_sw * dg_sw)
        d2bell_dt2 = (float(swing_clear_m) / (Tsw * Tsw)) * (d2f_sw * g_sw + 2.0 * df_sw * dg_sw)
        psw[:, 1] += bell
        vsw[:, 1] += dbell_dt
        asw[:, 1] += d2bell_dt2
        p_ank[m4], v_ank[m4], a_ank[m4] = psw, vsw, asw

        # Two-stage C^2 swing foot pitch (unloads +th_to -> -4 deg neutral mid-swing -> th_hs at touchdown)
        th_sw, w_sw, al_sw = quintic_hermite_c2(s4, Tsw, th_to, w_to, al_to, th_hs, w_hs, 0.0)
        theta[m4], omega[m4], alpha[m4] = th_sw, w_sw, al_sw
        # Smoothly release MTP flexion during early swing [0, 0.45] of swing
        s_rel = np.clip(s4 / 0.45, 0.0, 1.0)
        mtp_rel, _, _ = quintic_hermite_c2(s_rel, 0.45 * Tsw, th_to, w_to, al_to, 0.0, 0.0, 0.0)
        mtp_angle[m4] = np.where(s4 < 0.45, mtp_rel, 0.0)
        sole_y[m4] = np.maximum(0.0, psw[:, 1] - float(h_ankle))

    q_yaw = quat_from_axis_angle_xyzw(np.broadcast_to(np.array([0.0, 1.0, 0.0]), (n, 3)), np.full(n, float(yaw_rad)))
    q_pitch = quat_from_axis_angle_xyzw(np.broadcast_to(p_axis, (n, 3)), theta)
    q_foot = quat_normalize(quat_mul_xyzw(q_pitch, q_yaw))
    q_toe_local = quat_from_axis_angle_xyzw(np.broadcast_to(np.array([1.0, 0.0, 0.0]), (n, 3)), -mtp_angle)

    res = {
        "p_ankle": p_ank,
        "v_ankle": v_ank,
        "a_ankle": a_ank,
        "q_foot_xyzw": q_foot,
        "q_toe_local_xyzw": q_toe_local,
        "theta_pitch_rad": theta,
        "omega_pitch_rads": omega,
        "alpha_pitch_rads2": alpha,
        "mtp_dorsiflex_rad": mtp_angle,
        "stance_sole_y_m": sole_y,
        "is_stance": is_stance,
    }
    if scalar_in:
        return {k: v[0] for k, v in res.items()}
    return res


# ==============================================================================
# 4. Pillar 1.3: Exact Right-Trivialized J_L^-1 Lie-Group C^2 Inertializer
# ==============================================================================


def so3_j_left_inv(phi: np.ndarray) -> np.ndarray:
    """Closed-form inverse left Jacobian ``J_L^-1(phi)`` on ``SO(3)`` with float32-safe Taylor expansion."""
    p = np.asarray(phi, dtype=np.float64)
    th = float(np.linalg.norm(p))
    K = np.array([[0.0, -p[2], p[1]], [p[2], 0.0, -p[0]], [-p[1], p[0], 0.0]], dtype=np.float64)
    if th < 2e-2:
        c = (1.0 / 12.0) + (th ** 2) / 720.0 + (th ** 4) / 30240.0
    else:
        c = (1.0 / (th * th)) - (1.0 + math.cos(th)) / (2.0 * th * math.sin(th))
    return np.eye(3, dtype=np.float64) - 0.5 * K + c * (K @ K)


def so3_j_left(phi: np.ndarray) -> np.ndarray:
    """Closed-form left Jacobian ``J_L(phi)`` mapping ``dphi/dt -> omega_err``."""
    p = np.asarray(phi, dtype=np.float64)
    th = float(np.linalg.norm(p))
    K = np.array([[0.0, -p[2], p[1]], [p[2], 0.0, -p[0]], [-p[1], p[0], 0.0]], dtype=np.float64)
    if th < 2e-2:
        b1 = 0.5 - (th ** 2) / 24.0 + (th ** 4) / 720.0
        b2 = (1.0 / 6.0) - (th ** 2) / 120.0 + (th ** 4) / 5040.0
    else:
        b1 = (1.0 - math.cos(th)) / (th * th)
        b2 = (th - math.sin(th)) / (th ** 3)
    return np.eye(3, dtype=np.float64) + b1 * K + b2 * (K @ K)


def so3_dj_left_times_dphi(phi: np.ndarray, dphi: np.ndarray) -> np.ndarray:
    """Matrix-free curvature product ``(d/dt J_L(phi)) @ dphi`` for exact C^2 acceleration transport."""
    p = np.asarray(phi, dtype=np.float64)
    dp = np.asarray(dphi, dtype=np.float64)
    th = float(np.linalg.norm(p))
    p_dot_dp = float(np.dot(p, dp))
    p_x_dp = np.cross(p, dp)
    if th < 2e-2:
        a1 = -1.0 / 12.0 + (th ** 2) / 180.0 - (th ** 4) / 6720.0
        b = 1.0 / 6.0 - (th ** 2) / 120.0 + (th ** 4) / 5040.0
        b1 = -1.0 / 60.0 + (th ** 2) / 1260.0 - (th ** 4) / 60480.0
    else:
        a1 = (th * math.sin(th) - 2.0 * (1.0 - math.cos(th))) / (th ** 4)
        b = (th - math.sin(th)) / (th ** 3)
        b1 = (3.0 * math.sin(th) - th * (2.0 + math.cos(th))) / (th ** 5)
    return (a1 * p_dot_dp) * p_x_dp + (b1 * p_dot_dp) * np.cross(p, p_x_dp) + b * np.cross(dp, p_x_dp)


def compute_so3_right_trivialized_error_ic(
    q_src_xyzw: np.ndarray,
    omega_src: np.ndarray,
    alpha_src: np.ndarray,
    q_tgt_xyzw: np.ndarray,
    omega_tgt: np.ndarray,
    alpha_tgt: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute exact zero-kink Lie-algebra initial conditions ``(phi0, dphi0, ddphi0)`` at transition t = 0.

    Right-trivialized error ``q_err = q_src * q_tgt^-1`` satisfies ``q_out(t) = Exp(phi(t)) * q_tgt(t)``,
    where ``omega_out = omega_err + Ad_{q_err} omega_tgt`` and ``omega_err(0) = omega_src - Ad_{q_err0} omega_tgt``.
     Wait — let's check the exact spatial right-trivialized kinematic identity!
    Let ``R_out(t) = R_err(t) @ R_tgt(t)``, with right-trivialized spatial angular velocity
    ``[omega]_x = dR/dt @ R^T``.
    Differentiating ``R_out = R_err @ R_tgt``:
      ``dR_out/dt @ R_out^T = (dR_err/dt @ R_tgt + R_err @ dR_tgt/dt) @ R_tgt^T @ R_err^T``
                            ``= omega_err_x + R_err @ omega_tgt_x @ R_err^T``
      => ``omega_out = omega_err + R_err @ omega_tgt``!
    Therefore at ``t = 0`` (``R_out(0) = R_src(0)``):
      ``omega_err(0) = omega_src - R_err(0) @ omega_tgt``!
    And differentiating ``omega_out = omega_err + R_err @ omega_tgt`` wrt ``t``:
      ``d/dt (R_err @ omega_tgt) = omega_err x (R_err @ omega_tgt) + R_err @ alpha_tgt``
      => ``alpha_err(0) = alpha_src - R_err(0) @ alpha_tgt - omega_err(0) x (R_err(0) @ omega_tgt)``
                        ``= alpha_src - R_err(0) @ alpha_tgt - omega_src x (R_err(0) @ omega_tgt)``!
    And since ``R_err(t) = Exp(phi(t))`` satisfies ``omega_err = J_L(phi) @ dphi`` and
    ``alpha_err = J_L(phi) @ ddphi + (dJ_L @ dphi)``:
      ``dphi0 = J_L^-1(phi0) @ omega_err0``
      ``ddphi0 = J_L^-1(phi0) @ (alpha_err0 - dJ_L_dphi0)``!
    """
    qs = quat_normalize(q_src_xyzw)
    qt = quat_normalize(q_tgt_xyzw)
    ws = np.asarray(omega_src, dtype=np.float64)
    wt = np.asarray(omega_tgt, dtype=np.float64)
    als = np.asarray(alpha_src, dtype=np.float64)
    alt = np.asarray(alpha_tgt, dtype=np.float64)

    q_err0 = quat_normalize(quat_mul_xyzw(qs, quat_conj_xyzw(qt)))
    phi0 = so3_log_xyzw(q_err0)
    wt_rot = quat_rotate(q_err0, wt)
    alt_rot = quat_rotate(q_err0, alt)

    omega_err0 = ws - wt_rot
    alpha_err0 = als - alt_rot - np.cross(omega_err0, wt_rot)

    J_inv = so3_j_left_inv(phi0)
    dphi0 = J_inv @ omega_err0
    dj_dp = so3_dj_left_times_dphi(phi0, dphi0)
    ddphi0 = J_inv @ (alpha_err0 - dj_dp)
    return phi0, dphi0, ddphi0


def eval_3d_decomposed_quintic_c2(
    t: float,
    T_blend: float,
    x0_vec: np.ndarray,
    v0_vec: np.ndarray,
    a0_vec: np.ndarray,
) -> np.ndarray:
    """Overshoot-free 3D axial-monotone Quintic + orthogonal cubic-damped C^2 inertializer on [0, T_blend]."""
    x0 = np.asarray(x0_vec, dtype=np.float64)
    v0 = np.asarray(v0_vec, dtype=np.float64)
    a0 = np.asarray(a0_vec, dtype=np.float64)
    tb = max(1e-5, float(T_blend))
    tc = max(0.0, float(t))

    x_mag = float(np.linalg.norm(x0))
    if x_mag > 1e-7:
        e_par = x0 / x_mag
        v_par_raw = float(np.dot(v0, e_par))
        a_par_raw = float(np.dot(a0, e_par))
        v_perp = v0 - v_par_raw * e_par
        a_perp = a0 - a_par_raw * e_par
        # Note: if v_par_raw > 0 (moving away from target), clamping v_par to 0 introduces a velocity jump;
        # only clamp when axial overshoot clamp is requested, OR handle general C^2 quintic when preserving exact C^2!
        # Let's check: in Bollo's monotone quintic (Blueprint lines 355-367), v_par <= 0 is monotonic decay;
        # if v_par_raw > 0, the orthogonal + axial full C^2 quintic still reaches 0 smoothly without velocity kink!
        if v_par_raw <= 0.0:
            v_par = v_par_raw
            t1 = min(tb, -5.0 * x_mag / v_par) if v_par < -1e-7 else tb
            if tc >= t1:
                par_val = 0.0
            else:
                a_min = -(8.0 * v_par * t1 + 20.0 * x_mag) / (t1 ** 2)
                rad = max(0.0, -15.0 * v_par * t1 * (8.0 * x_mag + v_par * t1))
                a_max = (-7.0 * v_par * t1 + math.sqrt(rad)) / (t1 ** 2)
                a_par = float(np.clip(a_par_raw, a_min, a_max))
                c3 = -(3.0 * a_par * t1 ** 2 + 12.0 * t1 * v_par + 20.0 * x_mag) / (2.0 * t1 ** 3)
                c4 = (3.0 * a_par * t1 ** 2 + 16.0 * t1 * v_par + 30.0 * x_mag) / (2.0 * t1 ** 4)
                c5 = -(a_par * t1 ** 2 + 6.0 * t1 * v_par + 12.0 * x_mag) / (2.0 * t1 ** 5)
                par_val = ((((c5 * tc + c4) * tc + c3) * tc + 0.5 * a_par) * tc + v_par) * tc + x_mag
        else:
            # Preserve exact C^2 velocity & acceleration at t=0+ when initial recovery momentum briefly pushes outward!
            if tc >= tb:
                par_val = 0.0
            else:
                p_q, _, _ = quintic_hermite_c2(tc / tb, tb, x_mag, v_par_raw, a_par_raw, 0.0, 0.0, 0.0)
                par_val = float(p_q)
    else:
        e_par, par_val, v_perp, a_perp = np.zeros(3, dtype=np.float64), 0.0, v0, a0

    if tc >= tb:
        perp_val = np.zeros(3, dtype=np.float64)
    else:
        rem = 1.0 - (tc / tb)
        perp_val = (v_perp * tc + (0.5 * a_perp + (3.0 / tb) * v_perp) * (tc * tc)) * (rem ** 3)
    return par_val * e_par + perp_val


def step_triple_pole_c2_spring(
    x: np.ndarray,
    v: np.ndarray,
    a: np.ndarray,
    dt: float,
    *,
    half_life_s: float = 0.11,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Closed-form unconditionally-stable C^2 state update for ``(s + y)^3 = 0`` (``y = 2.4384 / half_life_s``)."""
    x0 = np.asarray(x, dtype=np.float64)
    v0 = np.asarray(v, dtype=np.float64)
    a0 = np.asarray(a, dtype=np.float64)
    t = max(0.0, float(dt))
    y = 2.43841037 / max(1e-4, float(half_life_s))

    c0 = x0
    c1 = v0 + y * x0
    c2 = a0 + 2.0 * y * v0 + (y * y) * x0
    e = math.exp(-y * t)
    t2 = 0.5 * t * t

    p = c0 + c1 * t + c2 * t2
    dp = c1 + c2 * t
    ddp = c2

    x_new = e * p
    v_new = e * (dp - y * p)
    a_new = e * (ddp - 2.0 * y * dp + (y * y) * p)
    return x_new, v_new, a_new


# ==============================================================================
# 5. Pillar 3.1 & 3.2: Froude 5-Landmark Transfer, FOH HEMA Pflug & v0x0086 .pmbank
# ==============================================================================


@dataclass(frozen=True)
class FroudeArchetypeSpec:
    archetype_id: str
    height_m: float
    L_leg: float
    W_hip: float
    W_sh: float
    L_arm: float
    L_spine: float
    belt_envelope_r_m: float = 0.172


WARDEN_BASELINE_ARCHETYPE = FroudeArchetypeSpec(
    archetype_id="warden_hero",
    height_m=1.83,
    L_leg=0.900,
    W_hip=0.176,
    W_sh=0.410,
    L_arm=0.580,
    L_spine=0.520,
    belt_envelope_r_m=0.172,
)

SPRINT86_ARCHETYPE_ROSTER: dict[str, FroudeArchetypeSpec] = {
    "colossus_plate": FroudeArchetypeSpec("colossus_plate", 2.15, 1.085, 0.224, 0.530, 0.695, 0.625, 0.228),
    "warden_hero": WARDEN_BASELINE_ARCHETYPE,
    "scout_ranger": FroudeArchetypeSpec("scout_ranger", 1.58, 0.775, 0.154, 0.355, 0.505, 0.450, 0.148),
    "dwarven_sapper": FroudeArchetypeSpec("dwarven_sapper", 1.36, 0.590, 0.196, 0.435, 0.440, 0.415, 0.198),
}

MOVEMENT_CANON_PRESETS_V86: dict[str, dict[str, float]] = {
    "idle": {
        "kappa_fr": 0.00,
        "kappa_step": 0.00,
        "u_toe_off": 1.00,
        "delta_track_m": 0.010,
        "delta_y_com_m": -0.004,
        "theta_hs_deg": 0.0,
        "theta_to_deg": 0.0,
        "spine_lean_deg": 2.0,
        "torso_profile_yaw_deg": 6.0,
        "arm_swing_scale": 0.04,
        "arm_abd_flare_deg": 0.0,
        "limp_phase_warp": 0.0,
        "limp_hip_drop_m": 0.0,
    },
    "patrol_walk": {
        "kappa_fr": 1.00,
        "kappa_step": 1.00,
        "u_toe_off": 0.56,
        "delta_track_m": 0.000,
        "delta_y_com_m": 0.000,
        "theta_hs_deg": -19.5,
        "theta_to_deg": 41.5,
        "spine_lean_deg": 4.2,
        "torso_profile_yaw_deg": 0.0,
        "arm_swing_scale": 1.00,
        "arm_abd_flare_deg": 0.0,
        "limp_phase_warp": 0.0,
        "limp_hip_drop_m": 0.0,
    },
    "heavy_plate_march": {
        "kappa_fr": 0.68,
        "kappa_step": 0.88,
        "u_toe_off": 0.62,
        "delta_track_m": 0.044,
        "delta_y_com_m": -0.006,
        "theta_hs_deg": -11.0,
        "theta_to_deg": 27.0,
        "spine_lean_deg": 6.2,
        "torso_profile_yaw_deg": 0.0,
        "arm_swing_scale": 0.65,
        "arm_abd_flare_deg": 0.0,
        "limp_phase_warp": 0.0,
        "limp_hip_drop_m": 0.0,
    },
    "old_ankle_injury_limp": {
        "kappa_fr": 0.58,
        "kappa_step": 0.84,
        "u_toe_off": 0.59,
        "delta_track_m": 0.028,
        "delta_y_com_m": 0.003,
        "theta_hs_deg": -6.5,
        "theta_to_deg": 15.0,
        "spine_lean_deg": 5.2,
        "torso_profile_yaw_deg": 0.0,
        "arm_swing_scale": 0.88,
        "arm_abd_flare_deg": 1.5,
        "limp_phase_warp": 0.048,
        "limp_hip_drop_m": 0.020,
    },
    "scout_prowl": {
        "kappa_fr": 0.52,
        "kappa_step": 0.86,
        "u_toe_off": 0.62,
        "delta_track_m": 0.040,
        "delta_y_com_m": -0.068,
        "theta_hs_deg": 4.0,
        "theta_to_deg": 28.0,
        "spine_lean_deg": 18.0,
        "torso_profile_yaw_deg": 0.0,
        "arm_swing_scale": 0.42,
        "arm_abd_flare_deg": 3.0,
        "limp_phase_warp": 0.0,
        "limp_hip_drop_m": 0.0,
    },
    "two_handed_longsword_pflug_carry": {
        "kappa_fr": 0.88,
        "kappa_step": 0.95,
        "u_toe_off": 0.57,
        "delta_track_m": 0.032,
        "delta_y_com_m": -0.016,
        "theta_hs_deg": -15.0,
        "theta_to_deg": 32.0,
        "spine_lean_deg": 3.0,
        "torso_profile_yaw_deg": -21.0,
        "arm_swing_scale": 0.00,
        "arm_abd_flare_deg": 0.0,
        "limp_phase_warp": 0.0,
        "limp_hip_drop_m": 0.0,
    },
}


def scale_archetype_froude_kinematics(
    target: FroudeArchetypeSpec,
    *,
    preset_name: str = "patrol_walk",
    base: FroudeArchetypeSpec = WARDEN_BASELINE_ARCHETYPE,
    v_ref_mps: float = 1.300,
    step_ref_m: float = 0.767,
    daylight_min_m: float = 0.0246,
) -> dict[str, float]:
    """Scale gait speed, step length, stride period, track width & gear-clearing arm abduction at constant Froude."""
    preset = MOVEMENT_CANON_PRESETS_V86[preset_name]
    fr_ref = (float(v_ref_mps) ** 2) / (GRAVITY_STD_MPS2 * base.L_leg)
    fr_eff = fr_ref * float(preset["kappa_fr"])

    r_leg = target.L_leg / base.L_leg
    r_hip = target.W_hip / base.W_hip
    r_sh = target.W_sh / base.W_sh
    r_arm = target.L_arm / base.L_arm
    r_spine = target.L_spine / base.L_spine

    v_scaled = math.sqrt(fr_eff * GRAVITY_STD_MPS2 * target.L_leg)
    step_scaled = float(step_ref_m) * r_leg * float(preset["kappa_step"])
    stride_scaled = 2.0 * step_scaled
    t_stride = (stride_scaled / max(v_scaled, 0.05)) if v_scaled > 1e-4 else 2.000
    w_track = base.W_hip * r_hip + float(preset["delta_track_m"]) * r_hip

    # Gear-clearing whole-arm resting abduction accounting for shoulder-to-belt geometry
    wrist_drop = max(0.20, 0.78 * target.L_arm)
    lat_need = max(0.02, (target.belt_envelope_r_m + float(daylight_min_m)) - 0.5 * target.W_sh)
    abd_clear_deg = max(16.5, math.degrees(math.asin(min(0.85, lat_need / wrist_drop))) + 14.0 + float(preset["arm_abd_flare_deg"]))
    counter_rot_scale = math.sqrt((r_leg * r_hip) / max(0.25, r_sh * r_spine))

    return {
        "froude_ref": round(fr_ref, 6),
        "froude_effective": round(fr_eff, 6),
        "v_mps": round(v_scaled, 4),
        "step_length_m": round(step_scaled, 4),
        "stride_length_m": round(stride_scaled, 4),
        "stride_period_s": round(t_stride, 4),
        "cadence_spm": round((120.0 / t_stride) if v_scaled > 1e-4 else 0.0, 2),
        "track_width_m": round(w_track, 4),
        "com_y_delta_m": round(float(preset["delta_y_com_m"]) * r_leg, 4),
        "arm_abd_clear_deg": round(abd_clear_deg, 3),
        "counter_rot_scale": round(counter_rot_scale, 4),
        "r_leg": round(r_leg, 4),
        "r_arm": round(r_arm, 4),
    }


def arachnid_metachronal_tetrapod_phases(
    u_base: float,
    *,
    delta_u_meta: float = 0.035,
    duty_beta: float = 0.58,
) -> dict[str, dict[str, float | bool]]:
    """8-leg Arachnid alternating-tetrapod gait with posterior-to-anterior metachronal wave ``delta_u_meta = 0.035``."""
    # Pair ordering 1 (anterior: leg_1) .. 4 (posterior: leg_2/3)
    u0 = float(u_base) % 1.0
    # Blueprint Sec 3.1: u_L = [0.000, 0.535, 0.070, 0.605], u_R = [0.500, 0.035, 0.570, 0.105]
    offsets = {
        "leg_1_l": 0.000,
        "leg_4_l": 0.500 + 1.0 * float(delta_u_meta),
        "leg_3_l": 0.000 + 2.0 * float(delta_u_meta),
        "leg_2_l": 0.500 + 3.0 * float(delta_u_meta),
        "leg_1_r": 0.500,
        "leg_4_r": 0.000 + 1.0 * float(delta_u_meta),
        "leg_3_r": 0.500 + 2.0 * float(delta_u_meta),
        "leg_2_r": 0.000 + 3.0 * float(delta_u_meta),
    }
    out: dict[str, dict[str, float | bool]] = {}
    for leg_nm, off in offsets.items():
        ul = (u0 + off) % 1.0
        in_st = ul <= float(duty_beta)
        sub_s = (ul / float(duty_beta)) if in_st else ((ul - float(duty_beta)) / max(1e-6, 1.0 - float(duty_beta)))
        out[leg_nm] = {"u": ul, "in_stance": in_st, "sub_s": sub_s}
    return out


class FOHSecondOrderBladeFilter:
    """Input-derivative-free First-Order Hold (FOH) observable-canonical matrix-exponential 2nd-order blade lag.

    Integrates ``ddxi + 2*zeta*wn*dxi + wn^2*xi = 2*zeta*wn*du + wn^2*u`` (or pure spring-damper ``wn^2*u``
    when ``viscoelastic_lead=False``) across ANY frame rate (24 Hz .. 2400 Hz) via a precomputed ``4x4``
    FOH matrix exponential with zero input finite-differencing!
    """

    def __init__(
        self,
        dt: float,
        *,
        omega_n_rads: float = 18.5,
        zeta: float = 0.78,
        viscoelastic_lead: bool = True,
        dim: int = 3,
    ) -> None:
        self.dt = max(1e-6, float(dt))
        self.omega_n = float(omega_n_rads)
        self.zeta = float(zeta)
        self.viscoelastic_lead = bool(viscoelastic_lead)
        self.dim = int(dim)

        c_d = 2.0 * self.zeta * self.omega_n
        k_s = self.omega_n * self.omega_n
        b1 = c_d if self.viscoelastic_lead else 0.0

        # Observable-canonical state z = [xi, dxi + c_d*xi - b1*u]:
        # dz/dt = A z + B u,  xi = z[0]
        A = np.array([[-c_d, 1.0], [-k_s, 0.0]], dtype=np.float64)
        B = np.array([[b1], [k_s]], dtype=np.float64)

        # 4x4 Augmented FOH matrix over tau in [0, dt] where u(tau) = u_k + (tau/dt)*(u_{k+1} - u_k)
        M_aug = np.zeros((4, 4), dtype=np.float64)
        M_aug[0:2, 0:2] = A * self.dt
        M_aug[0:2, 2:3] = B * self.dt
        M_aug[2, 3] = 1.0
        Phi = expm(M_aug)

        self.Phi_z = Phi[0:2, 0:2]
        self.Gamma_0 = Phi[0:2, 2] - Phi[0:2, 3]
        self.Gamma_1 = Phi[0:2, 3]
        self._b1 = b1
        self._c_d = c_d
        self.z = np.zeros((2, self.dim), dtype=np.float64)
        self.u_prev: np.ndarray | None = None

    def reset(self, u0: np.ndarray, xi0: np.ndarray | None = None, dxi0: np.ndarray | None = None) -> np.ndarray:
        u_init = np.asarray(u0, dtype=np.float64).reshape(self.dim)
        x_init = u_init.copy() if xi0 is None else np.asarray(xi0, dtype=np.float64).reshape(self.dim)
        v_init = np.zeros(self.dim, dtype=np.float64) if dxi0 is None else np.asarray(dxi0, dtype=np.float64).reshape(self.dim)
        self.z[0] = x_init
        self.z[1] = v_init + self._c_d * x_init - self._b1 * u_init
        self.u_prev = u_init.copy()
        return self.z[0].copy()

    def step(self, u_next: np.ndarray) -> np.ndarray:
        u1 = np.asarray(u_next, dtype=np.float64).reshape(self.dim)
        if self.u_prev is None:
            return self.reset(u1)
        u0 = self.u_prev
        self.z = (self.Phi_z @ self.z) + self.Gamma_0[:, None] * u0[None, :] + self.Gamma_1[:, None] * u1[None, :]
        self.u_prev = u1.copy()
        return self.z[0].copy()


def solve_dual_sphere_2bone_pommel_ik(
    p_shoulder_l: np.ndarray,
    p_hilt_r: np.ndarray,
    q_sword_xyzw: np.ndarray,
    L_upper_l: float,
    L_fore_l: float,
    *,
    L_grip: float = 0.220,
    hilt_axis_local: Sequence[float] = (0.0, 1.0, 0.0),
    pole_dir_hint: Sequence[float] = (0.36, -0.89, 0.28),
) -> dict[str, Any]:
    """Closed-form dual-sphere intersection locking FK left wrist onto sword pommel with ``0.000000000 mm`` drift."""
    p_sh = np.asarray(p_shoulder_l, dtype=np.float64)
    p_hi = np.asarray(p_hilt_r, dtype=np.float64)
    qs = quat_normalize(q_sword_xyzw)
    u_blade = quat_rotate(qs, np.asarray(hilt_axis_local, dtype=np.float64))
    u_blade /= max(float(np.linalg.norm(u_blade)), 1e-12)

    lu, lf, lg = float(L_upper_l), float(L_fore_l), float(L_grip)
    r_max = 0.996 * (lu + lf)
    r_min = abs(lu - lf) + 1e-4

    # Ensure p_pommel = p_hilt - L_grip * u_blade lies strictly inside the left-arm workspace [r_min, r_max]
    p_pommel = p_hi - lg * u_blade
    diff_sp = p_pommel - p_sh
    d_raw = float(np.linalg.norm(diff_sp))
    if d_raw > r_max:
        p_pommel = p_sh + diff_sp * (r_max / d_raw)
        p_hi = p_pommel + lg * u_blade
        diff_sp = p_pommel - p_sh
        d_raw = float(np.linalg.norm(diff_sp))
    elif d_raw < r_min:
        u_push = (diff_sp / d_raw) if d_raw > 1e-8 else np.array([0.0, -1.0, 0.0], dtype=np.float64)
        p_pommel = p_sh + u_push * r_min
        p_hi = p_pommel + lg * u_blade
        diff_sp = p_pommel - p_sh
        d_raw = float(np.linalg.norm(diff_sp))

    u_SP = diff_sp / d_raw
    a = (lu * lu - lf * lf + d_raw * d_raw) / (2.0 * d_raw)
    r_c = math.sqrt(max(0.0, lu * lu - a * a))

    pole = np.asarray(pole_dir_hint, dtype=np.float64)
    e_perp = pole - float(np.dot(pole, u_SP)) * u_SP
    en = float(np.linalg.norm(e_perp))
    if en < 1e-8:
        fallback = np.array([1.0, 0.0, 0.0], dtype=np.float64) if abs(u_SP[0]) < 0.9 else np.array([0.0, 1.0, 0.0], dtype=np.float64)
        e_perp = fallback - float(np.dot(fallback, u_SP)) * u_SP
        en = float(np.linalg.norm(e_perp))
    e_perp /= en

    p_elbow_l = p_sh + a * u_SP + r_c * e_perp
    # Reconstruct exact forward-kinematic left wrist from rigid segment lengths L_upper_l and L_fore_l!
    u_upper = (p_elbow_l - p_sh) / max(float(np.linalg.norm(p_elbow_l - p_sh)), 1e-12)
    u_fore = (p_pommel - p_elbow_l) / max(float(np.linalg.norm(p_pommel - p_elbow_l)), 1e-12)
    p_fk_elbow = p_sh + lu * u_upper
    p_fk_wrist_l = p_fk_elbow + lf * u_fore
    pommel_err_mm = float(np.linalg.norm(p_fk_wrist_l - p_pommel)) * 1000.0

    return {
        "p_hilt_r": p_hi,
        "p_pommel_l": p_pommel,
        "p_elbow_l": p_fk_elbow,
        "p_fk_wrist_l": p_fk_wrist_l,
        "u_blade": u_blade,
        "pommel_separation_mm": pommel_err_mm,
    }


def evaluate_hema_right_pflug_pose(
    u_phase: float,
    foh_filter: FOHSecondOrderBladeFilter,
    *,
    p_shoulder_r: np.ndarray,
    p_shoulder_l: np.ndarray,
    L_upper: float,
    L_fore: float,
    L_grip: float = 0.220,
    p_hilt_nom: Sequence[float] = (-0.165, 0.945, 0.195),
    pitch_deg: float = 44.0,
    inward_yaw_deg: float = 16.0,
    short_edge_roll_deg: float = -22.0,
) -> dict[str, Any]:
    """Evaluate Liechtenauer Right Pflug two-handed longsword carry at gait phase ``u_phase``."""
    phi = 2.0 * math.pi * (float(u_phase) % 1.0)
    # Subtle step-cadence hand/hip inertial excitation (pitch 2f bounce + 1f lateral/yaw cadence)
    u_drive_rad = np.array(
        [
            math.radians(-3.8 * math.cos(2.0 * phi - 0.25)),
            math.radians(+1.4 * math.sin(phi + 0.20)),
            math.radians(-2.5 * math.cos(phi - 0.15)),
        ],
        dtype=np.float64,
    )
    xi_lag = foh_filter.step(u_drive_rad)

    # Nominal Right Pflug guard orientation (point directed upward +44 deg and inward +16 deg toward centerline)
    # Note: blade axis is +Y in local sword frame; pitch forward toward +Z by (90 - 44) = +46 deg around +X!
    q_pitch = quat_from_axis_angle_xyzw(np.array([1.0, 0.0, 0.0]), math.radians(90.0 - float(pitch_deg)))
    q_yaw = quat_from_axis_angle_xyzw(np.array([0.0, 1.0, 0.0]), math.radians(float(inward_yaw_deg)))
    q_roll = quat_from_axis_angle_xyzw(np.array([0.0, 0.0, 1.0]), math.radians(float(short_edge_roll_deg)))
    q_pflug_nom = quat_normalize(quat_mul_xyzw(q_yaw, quat_mul_xyzw(q_pitch, q_roll)))
    q_sword = quat_normalize(quat_mul_xyzw(q_pflug_nom, so3_exp_xyzw(xi_lag)))

    p_hilt_step = np.asarray(p_hilt_nom, dtype=np.float64) + np.array(
        [0.004 * math.sin(phi), -0.011 * math.cos(2.0 * phi - 0.20), 0.006 * math.cos(phi)],
        dtype=np.float64,
    )
    # Ensure right-arm reach first so p_hilt_r is reachable by both arms
    p_sr = np.asarray(p_shoulder_r, dtype=np.float64)
    r_max = 0.992 * (float(L_upper) + float(L_fore))
    d_r = float(np.linalg.norm(p_hilt_step - p_sr))
    if d_r > r_max:
        p_hilt_step = p_sr + (p_hilt_step - p_sr) * (r_max / d_r)

    ik_l = solve_dual_sphere_2bone_pommel_ik(
        p_shoulder_l,
        p_hilt_step,
        q_sword,
        L_upper,
        L_fore,
        L_grip=L_grip,
    )
    # Right elbow via dual-sphere intersection between p_shoulder_r and p_hilt_r
    diff_r = ik_l["p_hilt_r"] - p_sr
    dr = float(np.linalg.norm(diff_r))
    u_sr = diff_r / max(dr, 1e-12)
    lu, lf = float(L_upper), float(L_fore)
    a_r = (lu * lu - lf * lf + dr * dr) / (2.0 * max(dr, 1e-8))
    rc_r = math.sqrt(max(0.0, lu * lu - a_r * a_r))
    pole_r = np.array([-0.34, -0.90, 0.26], dtype=np.float64)
    ep_r = pole_r - float(np.dot(pole_r, u_sr)) * u_sr
    ep_r /= max(float(np.linalg.norm(ep_r)), 1e-12)
    p_elbow_r = p_sr + a_r * u_sr + rc_r * ep_r

    return {
        "q_sword_xyzw": q_sword,
        "xi_lag_rad": xi_lag,
        "p_hilt_r": ik_l["p_hilt_r"],
        "p_pommel_l": ik_l["p_pommel_l"],
        "p_elbow_r": p_elbow_r,
        "p_elbow_l": ik_l["p_elbow_l"],
        "p_fk_wrist_l": ik_l["p_fk_wrist_l"],
        "u_blade": ik_l["u_blade"],
        "pommel_separation_mm": ik_l["pommel_separation_mm"],
    }


# ==============================================================================
# 6. Binary v0x0086 .pmbank (1,414 B Core / 1,584 B SIMD-Aligned Extended FP16)
# ==============================================================================

PMBK_V86_MAGIC = b"PMBK"
PMBK_V86_VERSION = 0x0086
PMBK_V86_CORE_BYTES = 1414
PMBK_V86_EXTENDED_BYTES = 1584
PMBK_V86_PRESET_ORDER = (
    "idle",
    "heavy_plate_march",
    "old_ankle_injury_limp",
    "scout_prowl",
    "two_handed_longsword_pflug_carry",
)


def fit_k8_fourier_17(signal: np.ndarray) -> np.ndarray:
    """Fit 17-coefficient ``K = 8`` harmonic row ``[a0, a1, b1, ..., a8, b8]`` over 1 stride cycle."""
    y = np.asarray(signal, dtype=np.float64)
    n = y.shape[0]
    phi = 2.0 * math.pi * np.arange(n, dtype=np.float64) / float(n)
    out = np.zeros(17, dtype=np.float64)
    out[0] = float(np.mean(y))
    for k in range(1, 9):
        out[2 * k - 1] = float(2.0 * np.mean(y * np.cos(k * phi)))
        out[2 * k] = float(2.0 * np.mean(y * np.sin(k * phi)))
    return out


def eval_k8_fourier_17(coeffs_17: np.ndarray, u_phase: np.ndarray | float) -> np.ndarray:
    c = np.asarray(coeffs_17, dtype=np.float64)
    ph = 2.0 * math.pi * (np.asarray(u_phase, dtype=np.float64) % 1.0)
    acc = np.full_like(ph, c[0], dtype=np.float64)
    for k in range(1, 9):
        acc = acc + c[2 * k - 1] * np.cos(k * ph) + c[2 * k] * np.sin(k * ph)
    return acc


def pack_sprint86_pmbank(
    harmonic_40x17: np.ndarray | None = None,
    *,
    extended: bool = True,
    baseline: FroudeArchetypeSpec = WARDEN_BASELINE_ARCHETYPE,
    v_ref_mps: float = 1.3000,
    l_step0_m: float = 0.7670,
) -> bytes:
    """Serialize Sprint 86 ``v0x0086`` ``.pmbank`` (``1,414 B`` Core or ``1,584 B = 99 x 16 B`` Extended FP16)."""
    if harmonic_40x17 is None:
        harm_f16 = np.zeros((40, 17), dtype="<f2")
    else:
        harm_arr = np.asarray(harmonic_40x17, dtype=np.float64)
        if harm_arr.shape != (40, 17):
            raise ValueError(f"harmonic_40x17 must have shape (40, 17), got {harm_arr.shape}")
        harm_f16 = harm_arr.astype("<f2")

    fr_ref = (float(v_ref_mps) ** 2) / (GRAVITY_STD_MPS2 * baseline.L_leg)
    base_19 = np.array(
        [
            baseline.L_leg,
            baseline.W_hip,
            baseline.W_sh,
            baseline.L_arm,
            baseline.L_spine,
            0.1285,  # H_ank0
            0.0050,  # H_mtp0
            float(v_ref_mps),  # V_ref
            float(l_step0_m),  # L_step0
            baseline.W_hip,  # W_track0
            fr_ref,  # Fr_ref
            0.1000,  # u_flat
            0.3400,  # u_heel_off
            0.5600,  # u_toe_off
            math.radians(-19.5),  # th_HS
            2.2000,  # w_HS
            math.radians(41.5),   # th_TO
            3.4000,  # w_TO
            0.0140,  # mu_comp (softplus eps_d = 14 mm)
        ],
        dtype="<f2",
    )
    if base_19.nbytes != 38:
        raise PmbankCodecError(
            f"base_19 block must be 38 bytes, got {base_19.nbytes}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_base_block_size",
                "actual_bytes": int(base_19.nbytes),
                "expected_bytes": 38,
            },
        )
    if harm_f16.nbytes != 1360:
        raise PmbankCodecError(
            f"harmonic block must be 1360 bytes, got {harm_f16.nbytes}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_harmonic_block_size",
                "actual_bytes": int(harm_f16.nbytes),
                "expected_bytes": 1360,
            },
        )

    body = bytearray(base_19.tobytes() + harm_f16.tobytes())
    flags = 0x0001
    if extended:
        flags |= 0x0002
        # Pack exact 5 x 34 B (170 B) validated 17-slot MovementCanonDeltas into bytes 0x0586..0x062F!
        preset_map_v86 = {
            "idle": STUDIO_HUMANOID_SHAPING_RECIPES_8["idle_breathing"],
            "heavy_plate_march": STUDIO_HUMANOID_SHAPING_RECIPES_8["heavy_plate_march"],
            "old_ankle_injury_limp": STUDIO_HUMANOID_SHAPING_RECIPES_8["old_ankle_injury_limp"],
            "scout_prowl": STUDIO_HUMANOID_SHAPING_RECIPES_8["scout_prowl"],
            "two_handed_longsword_pflug_carry": STUDIO_HUMANOID_SHAPING_RECIPES_8["longsword_pflug_carry"],
        }
        deltas_bytes = bytearray()
        for p_nm in PMBK_V86_PRESET_ORDER:
            deltas_bytes.extend(
                compile_character_preset_fp16(p_nm, preset_map_v86[p_nm], L_leg_m=baseline.L_leg, export_fps=60.0)
            )
        if len(deltas_bytes) != 170:
            raise PmbankCodecError(
                f"preset deltas block must be 170 bytes, got {len(deltas_bytes)}",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_deltas_block_size",
                    "actual_bytes": int(len(deltas_bytes)),
                    "expected_bytes": 170,
                },
            )
        body.extend(deltas_bytes)

    total_len = 16 + len(body)
    if total_len not in (PMBK_V86_CORE_BYTES, PMBK_V86_EXTENDED_BYTES):
        raise PmbankCodecError(
            f"v0x0086 .pmbank total length {total_len} not in ({PMBK_V86_CORE_BYTES}, {PMBK_V86_EXTENDED_BYTES})",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v86_total_length",
                "total_len": int(total_len),
                "allowed_lengths": [PMBK_V86_CORE_BYTES, PMBK_V86_EXTENDED_BYTES],
            },
        )
    crc32 = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    hdr = struct.pack("<4sHHBBHI", PMBK_V86_MAGIC, PMBK_V86_VERSION, flags, 40, 8, total_len, crc32)
    payload = hdr + bytes(body)
    if len(payload) != total_len:
        raise PmbankCodecError(
            f"v0x0086 .pmbank payload length {len(payload)} != declared {total_len}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v86_payload_length",
                "payload_len": int(len(payload)),
                "total_len": int(total_len),
            },
        )
    if extended and (len(payload) != 1584 or (len(payload) % 16 != 0)):
        raise PmbankCodecError(
            f"extended v0x0086 .pmbank must be 1584 bytes (16-byte aligned), got {len(payload)}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v86_extended_alignment",
                "payload_len": int(len(payload)),
                "expected_len": 1584,
            },
        )
    return payload


def unpack_sprint86_pmbank(buf: bytes) -> dict[str, Any]:
    """Unpack and CRC32-verify a ``1,414 B`` Core or ``1,584 B`` Extended ``v0x0086`` ``.pmbank``."""
    if len(buf) not in (PMBK_V86_CORE_BYTES, PMBK_V86_EXTENDED_BYTES):
        raise ValueError(f"Expected 1414 or 1584 bytes for v0x0086 .pmbank, got {len(buf)}")
    magic, ver, flags, n_ch, n_harm, byte_len, crc_stored = struct.unpack("<4sHHBBHI", buf[:16])
    if magic != PMBK_V86_MAGIC or ver != PMBK_V86_VERSION or byte_len != len(buf):
        raise ValueError(f"Corrupt PMBK v0x0086 header: magic={magic!r}, ver={ver:#x}, len={byte_len}")
    crc_calc = zlib.crc32(buf[16:]) & 0xFFFFFFFF
    if crc_calc != crc_stored:
        raise ValueError(f"PMBK CRC32 mismatch: expected {crc_stored:#010x}, got {crc_calc:#010x}")
    base_19 = np.frombuffer(buf[16:54], dtype="<f2").astype(np.float64)
    harm_40x17 = np.frombuffer(buf[54:1414], dtype="<f2").reshape(40, 17).astype(np.float64)
    deltas = (
        np.frombuffer(buf[1414:1584], dtype="<f2").reshape(5, 17).astype(np.float64)
        if len(buf) == PMBK_V86_EXTENDED_BYTES
        else None
    )
    return {
        "version": ver,
        "flags": flags,
        "n_channels": n_ch,
        "n_harmonics": n_harm,
        "byte_len": byte_len,
        "crc32": crc_stored,
        "simd_16b_aligned": (byte_len % 16 == 0),
        "baseline_19": base_19,
        "harmonic_40x17": harm_40x17,
        "canon_deltas_5x17": deltas,
    }


# ==============================================================================
# 7. Studio 17-Slot Character Preset Shaping Guide, Weapon Heft & 10-Class Taxonomy
# ==============================================================================

CANON_BOUNDS: tuple[tuple[str, float, float], ...] = (
    ("kappa_Fr", 0.00, 1.85),
    ("kappa_step", 0.65, 1.25),
    ("u_TO_L", 0.42, 0.72),  # 1.00 allowed ONLY when kappa_Fr == 0.00 (idle)
    ("u_TO_R", 0.42, 0.72),
    ("phase_warp_a1", -0.090, 0.090),
    ("dW_track_m", -0.045, 0.085),
    ("dy_CoM_m", -0.140, 0.025),
    ("gain_bob", 0.15, 1.45),
    ("gain_sway", 0.30, 1.80),
    ("th_HS_deg", -18.0, 8.0),
    ("th_TO_deg", 10.0, 46.0),
    ("h_swing_m", 0.025, 0.135),
    ("lean_pitch_deg", -10.0, 28.0),
    ("yaw_profile_deg", -35.0, 35.0),
    ("gain_twist", 0.20, 1.50),
    ("gain_arm_swing", 0.00, 1.60),
    ("d_abduct_deg", -3.0, 18.0),
)

STUDIO_HUMANOID_SHAPING_RECIPES_8: dict[str, dict[str, float]] = {
    "idle_breathing": {
        "kappa_Fr": 0.00, "kappa_step": 1.00, "u_TO_L": 1.00, "u_TO_R": 1.00, "phase_warp_a1": 0.000,
        "dW_track_m": 0.015, "dy_CoM_m": -0.008, "gain_bob": 0.30, "gain_sway": 0.35,
        "th_HS_deg": 0.0, "th_TO_deg": 10.0, "h_swing_m": 0.025, "lean_pitch_deg": 1.5,
        "yaw_profile_deg": 0.0, "gain_twist": 0.20, "gain_arm_swing": 0.05, "d_abduct_deg": 0.0,
    },
    "patrol_walk": {
        "kappa_Fr": 1.00, "kappa_step": 1.00, "u_TO_L": 0.56, "u_TO_R": 0.56, "phase_warp_a1": 0.000,
        "dW_track_m": 0.000, "dy_CoM_m": 0.000, "gain_bob": 1.00, "gain_sway": 1.00,
        "th_HS_deg": -12.0, "th_TO_deg": 36.0, "h_swing_m": 0.065, "lean_pitch_deg": 2.0,
        "yaw_profile_deg": 0.0, "gain_twist": 1.00, "gain_arm_swing": 1.00, "d_abduct_deg": 0.0,
    },
    "heavy_plate_march": {
        "kappa_Fr": 0.68, "kappa_step": 0.88, "u_TO_L": 0.62, "u_TO_R": 0.62, "phase_warp_a1": 0.000,
        "dW_track_m": 0.034, "dy_CoM_m": -0.018, "gain_bob": 1.15, "gain_sway": 1.25,
        "th_HS_deg": -7.0, "th_TO_deg": 24.0, "h_swing_m": 0.055, "lean_pitch_deg": 6.0,
        "yaw_profile_deg": 0.0, "gain_twist": 0.72, "gain_arm_swing": 0.55, "d_abduct_deg": 2.0,
    },
    "old_ankle_injury_limp": {
        "kappa_Fr": 0.58, "kappa_step": 0.82, "u_TO_L": 0.64, "u_TO_R": 0.46, "phase_warp_a1": -0.065,
        "dW_track_m": 0.028, "dy_CoM_m": -0.012, "gain_bob": 1.18, "gain_sway": 1.35,
        "th_HS_deg": -4.0, "th_TO_deg": 14.0, "h_swing_m": 0.048, "lean_pitch_deg": 5.0,
        "yaw_profile_deg": -4.0, "gain_twist": 0.85, "gain_arm_swing": 1.15, "d_abduct_deg": 1.5,
    },
    "scout_prowl": {
        "kappa_Fr": 0.52, "kappa_step": 1.06, "u_TO_L": 0.64, "u_TO_R": 0.64, "phase_warp_a1": 0.000,
        "dW_track_m": 0.040, "dy_CoM_m": -0.068, "gain_bob": 0.35, "gain_sway": 0.85,
        "th_HS_deg": 4.0, "th_TO_deg": 28.0, "h_swing_m": 0.052, "lean_pitch_deg": 18.0,
        "yaw_profile_deg": 8.0, "gain_twist": 0.65, "gain_arm_swing": 0.40, "d_abduct_deg": 2.5,
    },
    "longsword_pflug_carry": {
        "kappa_Fr": 0.86, "kappa_step": 0.94, "u_TO_L": 0.58, "u_TO_R": 0.58, "phase_warp_a1": 0.000,
        "dW_track_m": 0.032, "dy_CoM_m": -0.022, "gain_bob": 0.85, "gain_sway": 0.90,
        "th_HS_deg": -10.0, "th_TO_deg": 30.0, "h_swing_m": 0.058, "lean_pitch_deg": 5.5,
        "yaw_profile_deg": 22.0, "gain_twist": 0.45, "gain_arm_swing": 0.00, "d_abduct_deg": 0.0,
    },
    "noble_duelist_swagger": {
        "kappa_Fr": 0.92, "kappa_step": 1.04, "u_TO_L": 0.55, "u_TO_R": 0.55, "phase_warp_a1": 0.000,
        "dW_track_m": -0.018, "dy_CoM_m": 0.006, "gain_bob": 0.95, "gain_sway": 1.22,
        "th_HS_deg": -14.0, "th_TO_deg": 39.0, "h_swing_m": 0.068, "lean_pitch_deg": -2.5,
        "yaw_profile_deg": 12.0, "gain_twist": 1.20, "gain_arm_swing": 1.10, "d_abduct_deg": 1.0,
    },
    "exhausted_survivor": {
        "kappa_Fr": 0.36, "kappa_step": 0.74, "u_TO_L": 0.67, "u_TO_R": 0.67, "phase_warp_a1": 0.020,
        "dW_track_m": 0.026, "dy_CoM_m": -0.038, "gain_bob": 1.30, "gain_sway": 1.55,
        "th_HS_deg": -3.0, "th_TO_deg": 16.0, "h_swing_m": 0.032, "lean_pitch_deg": 14.0,
        "yaw_profile_deg": 0.0, "gain_twist": 0.50, "gain_arm_swing": 0.35, "d_abduct_deg": 1.0,
    },
}

WEAPON_HEFT_PRESETS_5: dict[str, dict[str, float]] = {
    "dagger_buckler_1h": {"omega_n_rads": 28.0, "zeta": 0.90, "settle_2pct_s": 0.16, "L_grip_m": 0.000},
    "arming_sword_1h": {"omega_n_rads": 22.0, "zeta": 0.82, "settle_2pct_s": 0.22, "L_grip_m": 0.000},
    "longsword_pflug_2h": {"omega_n_rads": 18.5, "zeta": 0.78, "settle_2pct_s": 0.28, "L_grip_m": 0.220},
    "poleaxe_halberd_2h": {"omega_n_rads": 13.5, "zeta": 0.74, "settle_2pct_s": 0.40, "L_grip_m": 0.540},
    "greathammer_zweihander_2h": {"omega_n_rads": 9.8, "zeta": 0.70, "settle_2pct_s": 0.58, "L_grip_m": 0.340},
}

ARACHNID_MOOD_PRESETS_3: dict[str, dict[str, float]] = {
    "arachnid_ambush_creep": {"kappa_Fr": 0.28, "u_TO": 0.72, "delta_u_meta": 0.065, "dy_carapace_m": -0.045, "h_bell_m": 0.035},
    "arachnid_patrol_skitter": {"kappa_Fr": 1.00, "u_TO": 0.62, "delta_u_meta": 0.035, "dy_carapace_m": 0.000, "h_bell_m": 0.055},
    "arachnid_aggro_charge": {"kappa_Fr": 1.75, "u_TO": 0.48, "delta_u_meta": 0.015, "dy_carapace_m": 0.020, "h_bell_m": 0.085},
}

MORPHOLOGY_TAXONOMY_10: dict[int, str] = {
    0x01: "biped_plantigrade",
    0x02: "biped_multi_arm",
    0x03: "biped_digitigrade",
    0x04: "quadruped_digitigrade",
    0x05: "quadruped_unguligrade",
    0x06: "chimera_winged_tailed",
    0x07: "arthropod_hexapod_arachnid",
    0x08: "arthropod_myriapod",
    0x09: "serpentine_limbless",
    0x0A: "mechanical_construct",
}


def compile_character_preset_fp16(
    preset_name: str,
    values: Mapping[str, float],
    L_leg_m: float = 0.900,
    export_fps: float = 60.0,
) -> bytes:
    """Validate all 17 shaping knobs against biomechanical & Nyquist ANDON gates and pack 34-byte FP16."""
    if not np.isfinite(L_leg_m) or L_leg_m <= 0.10:
        raise ValueError(f"ANDON [WalkError]: invalid L_leg_m={L_leg_m!r} for {preset_name}")

    is_idle = float(values.get("kappa_Fr", 1.0)) == 0.0
    vec = np.zeros(17, dtype=np.float64)

    for idx, (key, lo, hi) in enumerate(CANON_BOUNDS):
        if key not in values or not np.isfinite(values[key]):
            raise ValueError(f"ANDON [WalkError]: missing or non-finite {key!r} in {preset_name}")
        val = float(values[key])
        if is_idle and key in ("u_TO_L", "u_TO_R") and val == 1.0:
            vec[idx] = 1.0
            continue
        if not (lo <= val <= hi):
            raise ValueError(f"ANDON [GaitGate]: {preset_name}.{key}={val} outside [{lo}, {hi}]")
        vec[idx] = val

    if abs(vec[4]) >= (1.0 / (2.0 * math.pi)):
        raise ValueError(f"ANDON [CadenceGate]: phase_warp_a1={vec[4]} reverses time flow")

    if not is_idle:
        lam_leg = float(L_leg_m) / 0.900
        v_mps = 1.300 * math.sqrt(lam_leg * vec[0])
        l_step = 0.767 * lam_leg * vec[1]
        t_stride = (2.0 * l_step) / max(v_mps, 1e-6)
        max_cycles_per_frame = (1.0 + 2.0 * math.pi * abs(vec[4])) / (t_stride * float(export_fps))
        if max_cycles_per_frame > 0.5:
            raise ValueError(
                f"ANDON [CadenceGate]: {preset_name} advances {max_cycles_per_frame:.3f} cycles/frame (> 0.5 limit)"
            )

    return vec.astype("<f2").tobytes()


PMBK_V87_VERSION = 0x0087


def pack_modular_pmbank_v2(
    morph_class_id: int,
    harmonic_ch_x_17: np.ndarray,
    *,
    n_limbs: int = 2,
    n_chains: int = 2,
    presets_24: np.ndarray | None = None,
    landmarks_24: np.ndarray | None = None,
) -> bytes:
    """Pack 16-byte-aligned Modular ``.pmbank v2`` (``0x0087``) across all 10 creature morphology classes."""
    if int(morph_class_id) not in MORPHOLOGY_TAXONOMY_10:
        raise ValueError(f"Unknown morph_class_id={morph_class_id:#x}")
    harm = np.asarray(harmonic_ch_x_17, dtype=np.float64)
    if harm.ndim != 2 or harm.shape[1] != 17:
        raise ValueError(f"harmonic_ch_x_17 must have shape (N_ch, 17), got {harm.shape}")
    n_ch = int(harm.shape[0])
    m_cnt = int(n_limbs)
    c_cnt = int(n_chains)

    lm = np.zeros(24, dtype="<f2") if landmarks_24 is None else np.asarray(landmarks_24, dtype="<f2").reshape(24)
    limb_blk = np.zeros((m_cnt, 16), dtype="<f2")
    chain_blk = np.zeros((c_cnt, 16), dtype="<f2")
    harm_bytes = bytearray(harm.astype("<f2").tobytes())
    while len(harm_bytes) % 16 != 0:
        harm_bytes.append(0)

    if presets_24 is None:
        p_arr = np.zeros((1, 24), dtype="<f2")
    else:
        p_arr = np.asarray(presets_24, dtype="<f2")
        if p_arr.ndim == 1:
            p_arr = p_arr.reshape(1, 24)
    n_presets = int(p_arr.shape[0])

    body = bytearray()
    body.extend(lm.tobytes())         # Block 1: 48 B
    body.extend(limb_blk.tobytes())   # Block 2: M * 32 B
    body.extend(chain_blk.tobytes())  # Block 3: C * 32 B
    body.extend(harm_bytes)           # Block 4: align16(34 * N_ch)
    body.extend(p_arr.tobytes())      # Block 5: P * 48 B
    if len(body) % 16 != 0:
        raise PmbankCodecError(
            f".pmbank v2 body length {len(body)} is not 16-byte aligned",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v2_body_alignment",
                "body_len": int(len(body)),
            },
        )

    total_bytes = 32 + len(body)
    if total_bytes % 16 != 0:
        raise PmbankCodecError(
            f".pmbank v2 total length {total_bytes} is not 16-byte aligned",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v2_total_alignment",
                "total_bytes": int(total_bytes),
            },
        )
    crc32 = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    schema_hash = 0x504D424B_30303837
    hdr = struct.pack(
        "<4sHHBBBBBBHIIQ",
        PMBK_V86_MAGIC,
        PMBK_V87_VERSION,
        0x0001,
        int(morph_class_id),
        m_cnt,
        c_cnt,
        n_ch,
        8,
        n_presets,
        0,
        total_bytes,
        crc32,
        schema_hash,
    )
    if len(hdr) != 32:
        raise PmbankCodecError(
            f".pmbank v2 header length must be 32 bytes, got {len(hdr)}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_v2_header_size",
                "header_len": int(len(hdr)),
                "expected_len": 32,
            },
        )
    return hdr + bytes(body)


def unpack_modular_pmbank_v2(buf: bytes) -> dict[str, Any]:
    """Unpack & CRC-32 verify a 16-byte-aligned Modular ``.pmbank v2`` (``0x0087``) binary."""
    if len(buf) < 80 or (len(buf) % 16 != 0):
        raise ValueError(f"Invalid .pmbank v2 length {len(buf)} (must be >= 80 and 16-byte aligned)")
    (
        magic, ver, flags, morph_id, m_cnt, c_cnt, n_ch, n_harm, n_presets, _pad, total_bytes, crc_stored, schema_hash
    ) = struct.unpack("<4sHHBBBBBBHIIQ", buf[:32])
    if magic != PMBK_V86_MAGIC or ver != PMBK_V87_VERSION or total_bytes != len(buf):
        raise ValueError(f"Corrupt .pmbank v2 header: magic={magic!r}, ver={ver:#x}, len={total_bytes}")
    crc_calc = zlib.crc32(buf[32:]) & 0xFFFFFFFF
    if crc_calc != crc_stored:
        raise ValueError(f".pmbank v2 CRC32 mismatch: expected {crc_stored:#010x}, got {crc_calc:#010x}")
    off = 32 + 48 + m_cnt * 32 + c_cnt * 32
    harm_raw_len = 34 * n_ch
    if off + harm_raw_len > len(buf):
        raise ValueError(
            f".pmbank v2 harmonic block [{off}:{off + harm_raw_len}] exceeds buffer length {len(buf)}"
        )
    harm = np.frombuffer(buf[off : off + harm_raw_len], dtype="<f2").reshape(n_ch, 17).astype(np.float64)
    return {
        "version": ver,
        "flags": flags,
        "morph_class_id": morph_id,
        "morph_class_key": MORPHOLOGY_TAXONOMY_10.get(morph_id, "unknown"),
        "n_limbs": m_cnt,
        "n_chains": c_cnt,
        "n_channels": n_ch,
        "n_harmonics": n_harm,
        "n_presets": n_presets,
        "total_bytes": total_bytes,
        "simd_16b_aligned": (total_bytes % 16 == 0),
        "crc32": crc_stored,
        "schema_hash": schema_hash,
        "harmonics": harm,
    }
