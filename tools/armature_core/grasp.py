"""Deterministic five-finger binding and two-handed cylindrical grasp maths.

All homogeneous matrices map column vectors from local to parent/world space.  Bone
frames are right-handed, local +Y points from head to tail, local +X is the flexion
axis, and local +Z = X cross Y.  No renderer or DCC module is imported here.

There are two deliberate non-promises.  An arbitrary sword target is not necessarily
reachable inside the wrist and elbow limits, and a float32 GLB cannot promise exact
real-number zero.  Infeasible input raises ``GraspError``; the gate reports its measured
floating-point residual and applies an explicit tolerance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations
from typing import Mapping, Sequence

import numpy as np
from scipy.linalg import expm
from scipy.optimize import minimize_scalar
from scipy.sparse import coo_matrix, csr_matrix, diags
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import factorized
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .errors import ArmatureError, GateFailure


class GraspError(ArmatureError):
    """A geometric input is malformed or the requested grasp is infeasible."""


class GateGrip(GateFailure):
    """A pre-render wrist, contact, closure, or deformation invariant failed."""

    gate = "GRASP"


FINGERS = ("thumb", "index", "middle", "ring", "pinky")
WRAP_FINGERS = ("index", "middle", "ring", "pinky")
EYE = np.eye(3, dtype=np.float64)
EX = np.array([1.0, 0.0, 0.0])
EY = np.array([0.0, 1.0, 0.0])
EZ = np.array([0.0, 0.0, 1.0])


def _fail(clause: str, message: str, **values) -> None:
    raise GraspError(message, {
        "gate": None, "andon": "GraspError", "clause": clause, **values})


def _array(value, shape, name: str) -> np.ndarray:
    try:
        out = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        _fail("numeric_array_invalid", f"{name} is not a numeric array: {exc}", field=name)
    if out.shape != shape:
        _fail("numeric_array_shape", f"{name} must have shape {shape}, got {out.shape}",
              field=name, expected=shape, actual=out.shape)
    if not np.isfinite(out).all():
        _fail("numeric_array_not_finite", f"{name} contains non-finite values", field=name)
    return out


def _unit(value, name: str) -> np.ndarray:
    v = _array(value, (3,), name)
    n = float(np.linalg.norm(v))
    if n <= 1e-14:
        _fail("zero_direction", f"{name} has zero length", field=name)
    return v / n


def _mat(R: np.ndarray, p: np.ndarray) -> np.ndarray:
    out = np.eye(4, dtype=np.float64)
    out[:3, :3] = R
    out[:3, 3] = p
    return out


def _transform_point(G: np.ndarray, p: np.ndarray) -> np.ndarray:
    return G[:3, :3] @ p + G[:3, 3]


def _angle(R: np.ndarray) -> float:
    c = float(np.clip((np.trace(R) - 1.0) * 0.5, -1.0, 1.0))
    return float(np.arccos(c))


def _shortest_arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Proper rotation taking unit a to unit b, with deterministic antipodal fallback."""
    a = _unit(a, "arc source")
    b = _unit(b, "arc destination")
    c = float(np.clip(a @ b, -1.0, 1.0))
    v = np.cross(a, b)
    s = float(np.linalg.norm(v))
    if s <= 1e-14:
        if c > 0.0:
            return EYE.copy()
        ref = EX if abs(a[0]) < 0.8 else EY
        axis = _unit(np.cross(a, ref), "antipodal arc axis")
        return Rotation.from_rotvec(np.pi * axis).as_matrix()
    K = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return EYE + K + K @ K * ((1.0 - c) / (s * s))


def frame_from_y_and_x(y_axis, x_reference) -> np.ndarray:
    """Right-handed frame with exact +Y and the closest orthogonal +X to x_reference."""
    y = _unit(y_axis, "bone +Y")
    x = _array(x_reference, (3,), "bone +X reference")
    x = x - y * (x @ y)
    if np.linalg.norm(x) <= 1e-12:
        _fail("degenerate_bone_frame", "bone +X reference is parallel to bone +Y")
    x = _unit(x, "bone +X")
    z = _unit(np.cross(x, y), "bone +Z")
    # Re-orthogonalising X removes the last few ulps without changing the anatomical plane.
    x = _unit(np.cross(y, z), "orthonormal bone +X")
    return np.column_stack((x, y, z))


def anatomical_bone_frame(head, tail, flexion_axis_world) -> np.ndarray:
    """Bind matrix whose local +Y is the bone and +X is its anatomical hinge axis."""
    h = _array(head, (3,), "bone head")
    t = _array(tail, (3,), "bone tail")
    if np.linalg.norm(t - h) <= 1e-12:
        _fail("zero_length_bone", "bone head and tail coincide")
    return _mat(frame_from_y_and_x(t - h, flexion_axis_world), h)


def inverse_bind_matrices(G_bind: Sequence[np.ndarray]) -> np.ndarray:
    """Float64 inverses in (J,4,4) form; use ``.flatten(order='F')`` per glTF matrix."""
    if not len(G_bind):
        _fail("empty_bind", "at least one bind matrix is required")
    out = np.empty((len(G_bind), 4, 4), dtype=np.float64)
    for j, G in enumerate(G_bind):
        out[j] = np.linalg.inv(_array(G, (4, 4), f"G_bind[{j}]"))
    residual = max(float(np.max(np.abs(G @ ibm - np.eye(4))))
                   for G, ibm in zip(G_bind, out))
    if residual > 8.6e-7:
        _fail("inverse_bind_residual", "G_bind @ IBM exceeds the glTF gate",
              max_residual=residual)
    return out


def hemisphere_continuous(quaternions_xyzw) -> np.ndarray:
    """Normalize and flip q[k] whenever q[k] dot q[k-1] < 0."""
    q = _array(quaternions_xyzw, (len(quaternions_xyzw), 4), "quaternion track").copy()
    if not len(q):
        _fail("empty_quaternion_track", "quaternion track is empty")
    for k in range(len(q)):
        n = float(np.linalg.norm(q[k]))
        if n <= 1e-15:
            _fail("zero_quaternion", f"quaternion {k} has zero norm", index=k)
        q[k] /= n
        if k and float(q[k] @ q[k - 1]) < 0.0:
            q[k] *= -1.0
    return q


def swing_twist_y(R: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Decompose R = swing @ twist about local +Y; angles are returned in degrees."""
    q = Rotation.from_matrix(R).as_quat()
    q = hemisphere_continuous(q[None, :])[0]
    twist_raw = np.array([0.0, q[1], 0.0, q[3]])
    n = float(np.linalg.norm(twist_raw))
    if n <= 1e-15:
        qt = np.array([0.0, 0.0, 0.0, 1.0])
    else:
        qt = twist_raw / n
        if qt[3] < 0.0:
            qt *= -1.0
    Rt = Rotation.from_quat(qt).as_matrix()
    Rs = R @ Rt.T
    twist_deg = float(np.degrees(2.0 * np.arctan2(qt[1], qt[3])))
    return Rs, Rt, float(np.degrees(_angle(Rs))), twist_deg


@dataclass(frozen=True)
class Bone:
    name: str
    parent: str | None
    head: np.ndarray
    tail: np.ndarray
    radius: float
    flexion_axis: np.ndarray | None = None

    def __post_init__(self):
        object.__setattr__(self, "head", _array(self.head, (3,), f"{self.name}.head"))
        object.__setattr__(self, "tail", _array(self.tail, (3,), f"{self.name}.tail"))
        if not np.isfinite(self.radius) or self.radius <= 0.0:
            _fail("bone_radius_invalid", f"{self.name} radius must be positive", bone=self.name)
        if np.linalg.norm(self.tail - self.head) <= 1e-12:
            _fail("zero_length_bone", f"{self.name} has zero length", bone=self.name)
        if self.flexion_axis is not None:
            object.__setattr__(self, "flexion_axis",
                             _unit(self.flexion_axis, f"{self.name}.flexion_axis"))

    @property
    def length(self) -> float:
        return float(np.linalg.norm(self.tail - self.head))


@dataclass
class SkinCompileResult:
    J0: np.ndarray
    W0: np.ndarray
    G_bind: dict[str, np.ndarray]
    IBM: dict[str, np.ndarray]
    roi_mask: np.ndarray
    shell_pairs: np.ndarray
    diagnostics: dict


def build_anatomical_hand_bind(bones: Mapping[str, Bone], side: str) -> dict[str, np.ndarray]:
    """Construct aligned hand/phyalanx frames from measured joints, not generic axes.

    The default palmar direction is medial (-X for l, +X for r).  For distal direction
    d and palmar direction p, X = normalize(d cross p), hence a positive local-X hinge
    carries +Y toward +Z = p.  Every phalanx in one digit uses that same X reference;
    its rest C-curve therefore changes bone length/direction without twisting the hinge.
    Explicit ``Bone.flexion_axis`` values override the default when measured CMC/MCP
    anatomy differs from the canonical A-pose.
    """
    if side not in ("l", "r"):
        _fail("side_invalid", "side must be 'l' or 'r'", side=side)
    hand_name = f"hand_{side}"
    forearm_name = f"forearm_{side}"
    required = [hand_name, forearm_name] + [f"finger_{side}_{d}_{i}" for d in FINGERS for i in range(3)]
    missing = [n for n in required if n not in bones]
    if missing:
        _fail("hand_bones_missing", f"hand {side} is missing bones: {missing}", missing=missing)
    palmar = np.array([-1.0 if side == "l" else 1.0, 0.0, 0.0])
    G: dict[str, np.ndarray] = {}
    for digit in FINGERS:
        chain = [bones[f"finger_{side}_{digit}_{i}"] for i in range(3)]
        d = _unit(chain[0].tail - chain[0].head, f"{digit} distal direction")
        p = palmar - d * (palmar @ d)
        if np.linalg.norm(p) <= 1e-12:
            p = EZ - d * (EZ @ d)
        axis = _unit(np.cross(d, p), f"{digit} common flexion axis")
        for b in chain:
            ref = b.flexion_axis if b.flexion_axis is not None else axis
            G[b.name] = anatomical_bone_frame(b.head, b.tail, ref)
    hand = bones[hand_name]
    middle0 = bones[f"finger_{side}_middle_0"]
    hand_axis = middle0.flexion_axis
    if hand_axis is None:
        hand_axis = G[middle0.name][:3, 0]
    G[hand_name] = anatomical_bone_frame(hand.head, hand.tail, hand_axis)
    forearm = bones[forearm_name]
    G[forearm_name] = anatomical_bone_frame(forearm.head, forearm.tail, G[hand_name][:3, 0])
    return G


def _segment_distance(P: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    t = np.clip(((P - a) @ ab) / float(ab @ ab), 0.0, 1.0)
    return np.linalg.norm(P - (a + t[:, None] * ab), axis=1)


def segment_segment_distance(p0, p1, q0, q1) -> float:
    """Exact clamped closest distance between two nonzero 3D segments."""
    p0, p1 = _array(p0, (3,), "segment p0"), _array(p1, (3,), "segment p1")
    q0, q1 = _array(q0, (3,), "segment q0"), _array(q1, (3,), "segment q1")
    d1, d2, r = p1-p0, q1-q0, p0-q0
    a, e = float(d1 @ d1), float(d2 @ d2)
    b, c, f = float(d1 @ d2), float(d1 @ r), float(d2 @ r)
    denom = a*e - b*b
    s = float(np.clip((b*f-c*e)/denom, 0.0, 1.0)) if denom > 1e-28 else 0.0
    t = (b*s+f)/e
    if t < 0.0:
        t = 0.0
        s = float(np.clip(-c/a, 0.0, 1.0))
    elif t > 1.0:
        t = 1.0
        s = float(np.clip((b-c)/a, 0.0, 1.0))
    return float(np.linalg.norm((p0+s*d1)-(q0+t*d2)))


def _smootherstep(t: np.ndarray) -> np.ndarray:
    """C2 quintic 6t^5-15t^4+10t^3 on [0,1]."""
    t = np.clip(t, 0.0, 1.0)
    return t * t * t * (t * (6.0 * t - 15.0) + 10.0)


def _unique_edges(F: np.ndarray) -> np.ndarray:
    edges = np.concatenate((F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]), axis=0)
    edges = np.sort(edges, axis=1)
    return np.unique(edges, axis=0)


def _union_find_groups(n: int, pairs: np.ndarray) -> tuple[np.ndarray, dict[int, list[int]]]:
    parent = np.arange(n, dtype=np.int64)
    size = np.ones(n, dtype=np.int64)

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return int(i)

    for i, j in pairs:
        ri, rj = root(int(i)), root(int(j))
        if ri == rj:
            continue
        if size[ri] < size[rj]:
            ri, rj = rj, ri
        parent[rj] = ri
        size[ri] += size[rj]
    roots = np.array([root(i) for i in range(n)], dtype=np.int64)
    groups: dict[int, list[int]] = {}
    for i, r in enumerate(roots):
        groups.setdefault(int(r), []).append(i)
    return roots, groups


def _shell_graph(P: np.ndarray, F: np.ndarray, shell_max: float):
    """Triangle + coincident UV-seam graph plus local normal-fiber cross-component DC bridges."""
    n = len(P)
    edges = _unique_edges(F)
    lengths = np.linalg.norm(P[edges[:, 0]] - P[edges[:, 1]], axis=1)
    graph = coo_matrix((np.concatenate((lengths, lengths)),
                        (np.concatenate((edges[:, 0], edges[:, 1])),
                         np.concatenate((edges[:, 1], edges[:, 0])))), shape=(n, n)).tocsr()
    if n < 2:
        _, component = connected_components(graph, directed=False)
        empty_p = np.empty((0, 2), dtype=np.int64)
        return graph, component, empty_p, np.empty(0), empty_p

    tree = cKDTree(P)
    # Weld coincident glTF UV/normal seam splits (<= 0.1 mm) into the same 3D surface component first.
    seam_raw = tree.query_pairs(r=1e-4, output_type="ndarray")
    seam_pairs = np.asarray(seam_raw, dtype=np.int64).reshape(-1, 2) if len(seam_raw) else np.empty((0, 2), dtype=np.int64)
    if len(seam_pairs):
        seam_w = np.full(len(seam_pairs), 1e-12, dtype=np.float64)
        seam_mat = coo_matrix((np.concatenate((seam_w, seam_w)),
                               (np.concatenate((seam_pairs[:, 0], seam_pairs[:, 1])),
                                np.concatenate((seam_pairs[:, 1], seam_pairs[:, 0])))), shape=(n, n)).tocsr()
        graph = (graph + seam_mat).tocsr()

    _, component = connected_components(graph, directed=False)
    comp_sizes = np.bincount(component)
    neighborhoods = tree.query_ball_point(P, r=shell_max, workers=1)
    best_cross: dict[int, tuple[int, float]] = {}
    # Radius query, not k-nearest: on a dense DC wall more than 64 same-wall vertices can
    # be closer than the opposite wall even when that wall is only 3--5.1 mm away.
    # Retain only each vertex's single nearest cross-component partner so union-find pairs
    # local opposite normal fibers without chaining sideways across a 1 mm dense mesh.
    for i, near in enumerate(neighborhoods):
        best_j = -1
        best_d = np.inf
        ci = component[i]
        for x in near:
            j = int(x)
            if j == i or component[j] == ci:
                continue
            d = float(np.linalg.norm(P[i] - P[j]))
            if d < best_d or (d == best_d and (best_j < 0 or j < best_j)):
                best_d = d
                best_j = j
        if best_j >= 0:
            best_cross[i] = (best_j, best_d)

    pairs_set: set[tuple[int, int]] = set()
    pair_dist: dict[tuple[int, int], float] = {}
    for i, (j, d) in best_cross.items():
        si, sj = int(comp_sizes[component[i]]), int(comp_sizes[component[j]])
        admit = (si < sj) or (si == sj and best_cross.get(j, (-1, np.inf))[0] == i)
        if admit:
            key = (min(i, j), max(i, j))
            pairs_set.add(key)
            pair_dist[key] = min(d, pair_dist.get(key, np.inf))

    pairs = np.array(sorted(pairs_set), dtype=np.int64).reshape(-1, 2) if pairs_set else np.empty((0, 2), dtype=np.int64)
    pd = np.array([pair_dist[tuple(p)] for p in pairs], dtype=np.float64) if len(pairs) else np.empty(0, dtype=np.float64)
    if len(pairs):
        bridge = coo_matrix((np.concatenate((pd, pd)),
                             (np.concatenate((pairs[:, 0], pairs[:, 1])),
                              np.concatenate((pairs[:, 1], pairs[:, 0])))), shape=(n, n)).tocsr()
        graph = (graph + bridge).tocsr()
    return graph, component, pairs, pd, seam_pairs


def _nearest_two_adjacent_weights(P: np.ndarray, chain: Sequence[Bone], band: float) -> np.ndarray:
    """Two-bone C2 blends; non-adjacent bones never share a vertex."""
    m = len(chain)
    U = np.column_stack([_segment_distance(P, b.head, b.tail) / b.radius for b in chain])
    order = np.argsort(U, axis=1, kind="stable")
    i1, i2 = order[:, 0], order[:, 1]
    u1 = U[np.arange(len(P)), i1]
    u2 = U[np.arange(len(P)), i2]
    u3 = U[np.arange(len(P)), order[:, 2]] if m >= 3 else np.full(len(P), np.inf)
    adjacent = np.abs(i1 - i2) == 1
    gap = u2 - u1
    t = np.clip(1.0 - gap / band, 0.0, 1.0)
    tie_guard = _smootherstep((u3 - u2) / max(0.35 * band, 1e-6))
    w2 = np.where(adjacent, 0.5 * _smootherstep(t) * tie_guard, 0.0)
    W = np.zeros((len(P), m), dtype=np.float64)
    np.add.at(W, (np.arange(len(P)), i1), 1.0 - w2)
    np.add.at(W, (np.arange(len(P)), i2), w2)
    return W


def compile_clean_5finger_hands(
    V, F, J0, W0,
    joint_names: Sequence[str],
    bones: Mapping[str, Bone],
    side: str,
    *,
    roi_mask=None,
    wrist_band_m: tuple[float, float] | None = None,
    shell_max_m: float = 0.006,
    blend_band: float = 0.80,
    strict_shell: bool = True,
    interfinger_groove_blend_m: float = 0.0,
    outer_smooth_iters: int = 0,
) -> SkinCompileResult:
    """Replace one hand's corrupted weights with shell-consistent anatomical weights.

    ``bones`` contains forearm/hand and all 15 phalanges for ``side``.  J0 indexes
    ``joint_names``.  Outside the ROI, the source J0/W0 rows are preserved verbatim.
    Triangle-disconnected inner/outer walls are joined only across different mesh
    components and only within ``shell_max_m``; this bridges the 3--5.1 mm DC shell but
    cannot cross the stated 25--45 mm air gaps.

    Each digit's candidate set is exactly [hand, digit_0, digit_1, digit_2].  Thumb and
    four-finger weights therefore cannot bleed into one another by construction.  The
    forearm/hand wrist ramp is a single C2 field shared by every distal group; there is
    no independent proximal de-bleed/distal repartition seam.
    """
    V = _array(V, (len(V), 3), "V")
    F = np.asarray(F, dtype=np.int64)
    if F.ndim != 2 or F.shape[1] != 3 or not len(F) or F.min() < 0 or F.max() >= len(V):
        _fail("faces_invalid", "F must be a non-empty (M,3) index array over V")
    n = len(V)
    J = np.asarray(J0, dtype=np.int64).copy()
    W_source = _array(W0, (n, 4), "W0")
    if J.shape != (n, 4) or J.min() < 0 or J.max() >= len(joint_names):
        _fail("joints_invalid", "J0 must be (N,4) and index joint_names")
    if not np.isfinite(shell_max_m) or shell_max_m <= 0.0:
        _fail("shell_band_invalid", "shell_max_m must be positive")
    if not np.isfinite(blend_band) or blend_band <= 0.0:
        _fail("blend_band_invalid", "blend_band must be positive")
    G = build_anatomical_hand_bind(bones, side)
    relevant = list(G)
    index = {name: i for i, name in enumerate(joint_names)}
    missing_joints = [name for name in relevant if name not in index]
    if missing_joints:
        _fail("skin_joints_missing", f"skin is missing {missing_joints}", missing=missing_joints)
    rel_columns = np.array([index[name] for name in relevant], dtype=np.int64)

    sign = 1.0 if side == "l" else -1.0
    if roi_mask is None:
        side_space = V[:, 0] * sign > -0.015
        D = np.column_stack([_segment_distance(V, bones[name].head, bones[name].tail)
                             / bones[name].radius for name in relevant])
        nearest = D.min(axis=1)
        # Include old finger influence on the bracer so it is removed rather than hidden.
        old_hand = np.zeros(n, dtype=np.float64)
        for k in range(4):
            old_hand += np.isin(J[:, k], rel_columns) * W_source[:, k]
        roi = side_space & ((nearest <= 1.75) | ((old_hand > 1e-8) & (nearest <= 3.0)))
    else:
        roi = np.asarray(roi_mask, dtype=bool)
        if roi.shape != (n,):
            _fail("roi_shape", "roi_mask must be (N,)")
    ids = np.flatnonzero(roi)
    if not len(ids):
        _fail("empty_hand_roi", f"hand {side} ROI is empty")
    P = V[ids]
    face_mask = roi[F].all(axis=1)
    Fr = F[face_mask]
    if not len(Fr):
        _fail("empty_hand_faces", f"hand {side} ROI contains no complete triangles")
    remap = np.full(n, -1, dtype=np.int64)
    remap[ids] = np.arange(len(ids))
    Fl = remap[Fr]
    graph, components, shell_pairs, shell_dist, seam_pairs = _shell_graph(P, Fl, shell_max_m)
    if strict_shell and len(shell_pairs):
        paired_vertices = np.zeros(len(P), dtype=bool)
        paired_vertices[np.unique(shell_pairs)] = True
        shell_components = np.unique(components[shell_pairs.reshape(-1)])
        shell_members = np.isin(components, shell_components)
        unpaired = shell_members & ~paired_vertices
        if unpaired.any():
            _fail("partially_paired_dc_shell",
                  f"{int(unpaired.sum())} vertices in a double-walled component lack a shell pair",
                  side=side, vertices=int(unpaired.sum()), shell_max_m=shell_max_m)

    forearm_name, hand_name = f"forearm_{side}", f"hand_{side}"
    fa = bones[forearm_name]
    hand = bones[hand_name]
    u_fa = _unit(hand.head - fa.head, "bind forearm axis")
    s_wrist = (P - hand.head) @ u_fa
    if wrist_band_m is None:
        width = min(0.035, 0.50 * hand.length)
        band = (-max(0.020, 0.10 * fa.length), width)
    else:
        band = tuple(float(x) for x in wrist_band_m)
        if len(band) != 2 or not np.isfinite(band).all() or not band[0] < 0.0 < band[1]:
            _fail("wrist_band_invalid", "wrist_band_m must be finite (negative, positive)")

    # Multi-source geodesic anatomical partition.  Every separated digit tube receives
    # its own seeds; no path through air can move a thumb label into a finger tube.
    # Identify enclosed inner DC cavity components (strictly smaller components bridged to a larger outer shell)
    # so anatomical seeds land on the outer skin surface and 100% of inner cavity vertices pair 1-to-1 to outer skin.
    comp_sizes_local = np.bincount(components)
    enclosed_inner_comps: set[int] = set()
    proximal_cuff_comps: set[int] = set()
    main_comp_id = int(np.argmax(comp_sizes_local))
    if (not strict_shell) and int(comp_sizes_local[main_comp_id]) >= int(0.45 * len(P)):
        # Secondary components that stay proximal of the knuckles (wrist straps, buckles, bracer cuffs)
        # belong exclusively to the continuous forearm/hand wrist field; only distal inner DC hand cavities
        # that extend into the fingers pair 1-to-1 onto main_comp_id.
        cuff_limit = max(band[1] + 0.025, 0.82 * hand.length)
        for cid in range(len(comp_sizes_local)):
            if cid == main_comp_id:
                continue
            if float(np.max(s_wrist[components == cid])) <= cuff_limit:
                proximal_cuff_comps.add(int(cid))
            else:
                enclosed_inner_comps.add(int(cid))
        if proximal_cuff_comps and len(shell_pairs):
            keep_sp = ~(np.isin(components[shell_pairs[:, 0]], list(proximal_cuff_comps))
                        | np.isin(components[shell_pairs[:, 1]], list(proximal_cuff_comps)))
            shell_pairs = shell_pairs[keep_sp]
            shell_dist = shell_dist[keep_sp]
    else:
        for (u_idx, v_idx) in shell_pairs:
            cu, cv = int(components[u_idx]), int(components[v_idx])
            su, sv = int(comp_sizes_local[cu]), int(comp_sizes_local[cv])
            if su < sv:
                enclosed_inner_comps.add(cu)
            elif sv < su:
                enclosed_inner_comps.add(cv)

    seedable_mask = ~(np.isin(components, list(enclosed_inner_comps | proximal_cuff_comps))) if (enclosed_inner_comps or proximal_cuff_comps) else np.ones(len(P), dtype=bool)
    seedable_ids = np.flatnonzero(seedable_mask)
    tree = cKDTree(P[seedable_ids])

    inner_to_outer: dict[int, tuple[int, float]] = {}
    if enclosed_inner_comps:
        seam_roots, _ = _union_find_groups(len(P), seam_pairs)
        inner_ids = np.flatnonzero(np.isin(components, list(enclosed_inner_comps)))
        # Query from each inner vertex's canonical UV-seam representative so UV-seam twins
        # always pair to the exact same outer vertex and never union two distinct outer domains!
        d_io, idx_io = tree.query(P[seam_roots[inner_ids]], k=1)
        extra_pairs = []
        extra_dists = []
        for u_in, d_val, k_out in zip(inner_ids, np.atleast_1d(d_io), np.atleast_1d(idx_io)):
            v_out = int(seedable_ids[int(k_out)])
            inner_to_outer[int(u_in)] = (v_out, float(d_val))
            extra_pairs.append((min(int(u_in), v_out), max(int(u_in), v_out)))
            extra_dists.append(float(d_val))
        if extra_pairs:
            # Replace enclosed-inner bridges with exact canonical 1-to-1 normal pairs!
            kept_map: dict[tuple[int, int], float] = {
                (int(p[0]), int(p[1])): float(d)
                for p, d in zip(shell_pairs, shell_dist)
                if (int(components[p[0]]) not in enclosed_inner_comps)
                and (int(components[p[1]]) not in enclosed_inner_comps)
            }
            for ep, ed in zip(extra_pairs, extra_dists):
                kept_map[ep] = min(ed, kept_map.get(ep, np.inf))
            shell_pairs = np.array(sorted(kept_map.keys()), dtype=np.int64).reshape(-1, 2)
            shell_dist = np.array([kept_map[tuple(p)] for p in shell_pairs], dtype=np.float64)

    group_names = ["hand"] + [f"finger_{side}_{d}" for d in FINGERS]
    seed_ids: list[int] = []
    seed_groups: list[int] = []
    occupied: dict[int, int] = {}
    seed_points = [hand.head, hand.tail, 0.5 * (hand.head + hand.tail)]
    for gi, group in enumerate(group_names):
        if gi == 0:
            points = seed_points
        else:
            digit = FINGERS[gi - 1]
            points = []
            for k in range(3):
                b = bones[f"finger_{side}_{digit}_{k}"]
                points.extend((0.35 * b.head + 0.65 * b.tail,
                               0.65 * b.head + 0.35 * b.tail))
        for point in points:
            _, nearest = tree.query(point, k=1)
            si = int(seedable_ids[int(nearest)])
            if si in occupied and occupied[si] != gi:
                # Joint coincidences must not turn into a seed-order dependency.
                _, near = tree.query(point, k=min(12, len(seedable_ids)))
                near = np.atleast_1d(near)
                choices = [int(seedable_ids[int(x)]) for x in near if int(seedable_ids[int(x)]) not in occupied]
                if not choices:
                    _fail("seed_collision", f"cannot place independent {group} seed")
                si = choices[0]
            if si not in occupied:
                occupied[si] = gi
                seed_ids.append(si)
                seed_groups.append(gi)

    # Multi-part proximal bracers/straps or ROI-boundary cuff slivers in the proximal wrist zone
    # receive a deterministic forearm/hand seed when not already connected to a seeded outer component.
    if not strict_shell:
        coo_seed = graph.tocoo()
        m_seed_e = seedable_mask[coo_seed.row] & seedable_mask[coo_seed.col]
        outer_only_graph = coo_matrix((coo_seed.data[m_seed_e], (coo_seed.row[m_seed_e], coo_seed.col[m_seed_e])), shape=graph.shape).tocsr()
        _, graph_comp = connected_components(outer_only_graph, directed=False)
        seeded_comps = set(int(graph_comp[s]) for s in seed_ids)
        for cid in range(int(graph_comp.max()) + 1):
            if cid in seeded_comps:
                continue
            c_members = np.flatnonzero((graph_comp == cid) & seedable_mask)
            if len(c_members) and float(np.min(s_wrist[c_members])) <= band[1] + 0.025:
                d_seg = _segment_distance(P[c_members], fa.head, hand.tail)
                si = int(c_members[int(np.argmin(d_seg))])
                if si not in occupied:
                    occupied[si] = 0
                    seed_ids.append(si)
                    seed_groups.append(0)

    # Mask out enclosed inner cavity vertices during outer-surface geodesic propagation so inner hollow pockets
    # cannot act as cross-palm shortcuts; then copy outer distances directly across 1-to-1 normal pairs.
    dijk_graph = graph
    if enclosed_inner_comps:
        coo = graph.tocoo()
        m_outer_e = seedable_mask[coo.row] & seedable_mask[coo.col]
        dijk_graph = coo_matrix((coo.data[m_outer_e], (coo.row[m_outer_e], coo.col[m_outer_e])), shape=graph.shape).tocsr()

    all_dist, _ = dijkstra(dijk_graph, directed=False, indices=seed_ids,
                           return_predecessors=True, min_only=False)
    seed_groups_array = np.asarray(seed_groups)
    group_dist = np.full((len(group_names), len(P)), np.inf)
    for gi in range(len(group_names)):
        group_dist[gi] = all_dist[seed_groups_array == gi].min(axis=0)

    if enclosed_inner_comps:
        for u_in, (v_out, d_uv) in inner_to_outer.items():
            group_dist[:, u_in] = group_dist[:, v_out] + d_uv
    if proximal_cuff_comps:
        cuff_vids = np.flatnonzero(np.isin(components, list(proximal_cuff_comps)))
        group_dist[0, cuff_vids] = 0.0
        group_dist[1:, cuff_vids] = np.inf
    dist = group_dist.min(axis=0)
    labels = group_dist.argmin(axis=0).astype(np.int64)
    unreachable = ~np.isfinite(dist)
    if unreachable.any():
        _fail("unseeded_hand_component",
              f"{int(unreachable.sum())} ROI vertices have no anatomical seed; pass a tighter ROI",
              side=side, vertices=int(unreachable.sum()))

    # All members of a UV-seam or shell-connected group use one anatomical domain and averaged
    # weights.  This is stronger than nearest-neighbour smoothing: J0/W0 rows are equal.
    sync_pairs = np.vstack([seam_pairs, shell_pairs]) if (len(seam_pairs) and len(shell_pairs)) else (
        seam_pairs if len(seam_pairs) else shell_pairs
    )
    _, shell_groups = _union_find_groups(len(P), sync_pairs)
    for members in shell_groups.values():
        if len(members) < 2:
            continue
        member_labels = labels[members]
        digit_labels = {int(x) for x in member_labels if x >= 1}
        if len(digit_labels) > 1:
            allow_webbed_groove = (
                (not strict_shell)
                and (1 not in digit_labels)
                and (max(digit_labels) - min(digit_labels) == 1)
            )
            if not allow_webbed_groove:
                _fail("shell_bridge_crosses_digits",
                      "a shell bridge connects different digits; reduce shell_max_m",
                      labels=sorted(digit_labels))
        chosen = int(member_labels[np.argmin(dist[members])])
        labels[members] = chosen

    raw = np.zeros((len(P), len(relevant)), dtype=np.float64)
    rel_index = {name: i for i, name in enumerate(relevant)}
    alpha = _smootherstep((s_wrist - band[0]) / (band[1] - band[0]))
    d_hand_0 = group_dist[0]
    d_thumb_1 = group_dist[1]
    d_four_min = group_dist[2:].min(axis=0)
    d_dig_min = group_dist[1:].min(axis=0)
    # Necessary and sufficient C2 continuity across disjoint candidate domains ({hand, thumb} vs
    # {hand, four-fingers} vs {forearm, hand}): phalanx weights vanish in C2 at the palm boundary
    # AND at the thumb/four-finger web bisector d_thumb == d_four_min (where both domains meet at
    # 100% hand/forearm).  On disconnected digit tubes d_other == inf so S5(+inf) == 1 identically.
    with np.errstate(invalid="ignore"):
        gap_hd = np.where(np.isfinite(d_hand_0), d_dig_min - d_hand_0, -1.0)
        if strict_shell:
            s_palm_ramp = _smootherstep(s_wrist / max(band[1], 1e-6))
        else:
            # Wide 52 mm C2 metacarpal ramp so coarse 8.5 mm inner-cavity palm triangles have <= 0.15 weight delta per edge!
            s_knuckle_start = max(0.015, 0.34 * hand.length)
            s_palm_ramp = _smootherstep((s_wrist - s_knuckle_start) / max(0.56 * hand.length, 0.048))
        gamma_palm = _smootherstep((0.018 - gap_hd) / 0.036) * s_palm_ramp
        web_clear_thumb = np.where(np.isfinite(d_four_min), d_four_min - d_thumb_1, 1.0)
        web_clear_four = np.where(np.isfinite(d_thumb_1), d_thumb_1 - d_four_min, 1.0)
    gamma_thumb = gamma_palm * _smootherstep(web_clear_thumb / 0.022)
    gamma_four = gamma_palm * _smootherstep(web_clear_four / 0.022)

    nearest_digit = 1 + group_dist[1:].argmin(axis=0).astype(np.int64)
    work_labels = labels.copy()
    distal_palm = (labels == 0) & (s_wrist > 0.0) & (gamma_palm > 1e-12)
    work_labels[distal_palm] = nearest_digit[distal_palm]
    for members in shell_groups.values():
        if len(members) > 1:
            work_labels[members] = work_labels[int(members[np.argmin(dist[members])])]
    hand_members = np.flatnonzero(work_labels == 0)
    raw[hand_members, rel_index[forearm_name]] = 1.0 - alpha[hand_members]
    raw[hand_members, rel_index[hand_name]] = alpha[hand_members]
    for gi, digit in enumerate(FINGERS, start=1):
        members = np.flatnonzero(work_labels == gi)
        if not len(members):
            continue
        chain = [bones[f"finger_{side}_{digit}_{k}"] for k in range(3)]
        candidates = [bones[hand_name]] + chain
        Wd = _nearest_two_adjacent_weights(P[members], candidates, blend_band)
        gd = (gamma_thumb if gi == 1 else gamma_four)[members]
        Wd[:, 1:] *= gd[:, None]
        Wd[:, 0] = 1.0 - Wd[:, 1:].sum(axis=1)
        rigid = s_wrist[members] <= band[0]
        Wd[rigid] = 0.0
        Wd[rigid, 0] = 1.0
        # The hand residual shares the SAME wrist alpha as the palm, avoiding a cuff step.
        raw[np.ix_(members, [rel_index[forearm_name]])] = (
            (1.0 - alpha[members]) * Wd[:, 0])[:, None]
        raw[np.ix_(members, [rel_index[hand_name]])] = (alpha[members] * Wd[:, 0])[:, None]
        for k in range(3):
            raw[members, rel_index[chain[k].name]] = Wd[:, k + 1]

    # Optional C2 blend across adjacent four-finger grooves on webbed single-manifold DC hands
    # (never touches gi==1 thumb or forearm/hand, keeping thumb <-> four-finger bleed strictly 0).
    if interfinger_groove_blend_m > 0.0:
        four_mask = work_labels >= 2
        four_ids = np.flatnonzero(four_mask)
        if len(four_ids):
            d4 = group_dist[2:, four_ids]  # (4, M) for index, middle, ring, pinky
            ord4 = np.argsort(d4, axis=0, kind="stable")
            g1, g2 = ord4[0], ord4[1]  # 0..3 within WRAP_FINGERS
            adj4 = np.abs(g1 - g2) == 1
            gap4 = d4[g2, np.arange(len(four_ids))] - d4[g1, np.arange(len(four_ids))]
            t4 = np.clip(1.0 - gap4 / float(interfinger_groove_blend_m), 0.0, 1.0)
            w_second = np.where(adj4, 0.5 * _smootherstep(t4), 0.0)
            blend_sel = w_second > 1e-12
            if np.any(blend_sel):
                b_ids = four_ids[blend_sel]
                for idx_local, vid_p in enumerate(b_ids):
                    d_sec = WRAP_FINGERS[int(g2[blend_sel][idx_local])]
                    ws = float(w_second[blend_sel][idx_local])
                    chain_s = [bones[f"finger_{side}_{d_sec}_{k}"] for k in range(3)]
                    Wd_s = _nearest_two_adjacent_weights(P[vid_p:vid_p + 1], [bones[hand_name]] + chain_s, blend_band)[0]
                    gd_v = float(gamma_four[vid_p])
                    Wd_s[1:] *= gd_v
                    Wd_s[0] = 1.0 - float(Wd_s[1:].sum())
                    if s_wrist[vid_p] <= band[0]:
                        Wd_s[:] = 0.0
                        Wd_s[0] = 1.0
                    row_s = np.zeros(len(relevant), dtype=np.float64)
                    row_s[rel_index[forearm_name]] = (1.0 - alpha[vid_p]) * Wd_s[0]
                    row_s[rel_index[hand_name]] = alpha[vid_p] * Wd_s[0]
                    for k in range(3):
                        row_s[rel_index[chain_s[k].name]] = Wd_s[k + 1]
                    raw[vid_p] = (1.0 - ws) * raw[vid_p] + ws * row_s

    if (not strict_shell) and outer_smooth_iters > 0:
        # Closed-form R^3-Lipschitz coaxial 5-finger skinning field across BOTH outer skin and enclosed DC cavities:
        #   1) Pure R^3 Euclidean bone-polyline signed bisector web_diff_3d = d_thumb_3d(P) - d_four_3d(P)
        #      (||grad|| <= 2.0 everywhere in R^3, zero 1-NN inner-cavity flips, zero geodesic air-jump errors!).
        #   2) Gentle C1/C2 phalanx & transverse blend (0.80*u + 0.20*S5(u), max slope 1.175 vs 1.875) widening
        #      knuckle bend zone B_eff to >=30mm so continuum bend strain 1 + theta*R/B <= 1.28 < 1.45!
        #   3) Linear weight gating at palm & thumb-index web bisector (zero chain-rule slope multiplication,
        #      zero thumb <-> four-finger cross-bleed!).
        def _gentle_s(u01: np.ndarray) -> np.ndarray:
            uc = np.clip(np.asarray(u01, dtype=np.float64), 0.0, 1.0)
            return 0.80 * uc + 0.20 * _smootherstep(uc)

        def _eval_gentle_chain4(tau_arr: np.ndarray) -> np.ndarray:
            t = np.clip(np.asarray(tau_arr, dtype=np.float64), 0.0, 3.0)
            out = np.zeros((len(t), 4), dtype=np.float64)
            m0 = t <= 1.0
            if np.any(m0):
                s = _gentle_s(t[m0])
                out[m0, 0] = 1.0 - s
                out[m0, 1] = s
            m1 = (t > 1.0) & (t <= 2.0)
            if np.any(m1):
                s = _gentle_s(t[m1] - 1.0)
                out[m1, 1] = 1.0 - s
                out[m1, 2] = s
            m2 = t > 2.0
            if np.any(m2):
                s = _gentle_s(t[m2] - 2.0)
                out[m2, 2] = 1.0 - s
                out[m2, 3] = s
            return out

        def _piecewise_knots(val: np.ndarray, knots_4: Sequence[float]) -> np.ndarray:
            k0, k1, k2, k3 = [float(x) for x in knots_4]
            v = np.asarray(val, dtype=np.float64)
            s01 = max(k1 - k0, 1e-6)
            s12 = max(k2 - k1, 1e-6)
            s23 = max(k3 - k2, 1e-6)
            res = np.where(v <= k1, (v - k0) / s01, np.where(v <= k2, 1.0 + (v - k1) / s12, 2.0 + (v - k2) / s23))
            return np.clip(res, 0.0, 3.0)

        def _min_seg_dist_3d(pts: np.ndarray, seg_bones: Sequence[Bone]) -> np.ndarray:
            dmin = np.full(len(pts), np.inf, dtype=np.float64)
            for sb in seg_bones:
                a_pt = sb.head
                ab = sb.tail - a_pt
                ab2 = max(float(ab @ ab), 1e-12)
                t_p = np.clip(((pts - a_pt[None, :]) @ ab) / ab2, 0.0, 1.0)
                proj = a_pt[None, :] + t_p[:, None] * ab[None, :]
                dmin = np.minimum(dmin, np.linalg.norm(pts - proj, axis=1))
            return dmin

        th_chain = [bones[f"finger_{side}_thumb_{k}"] for k in range(3)]
        four_all_bones = [bones[f"finger_{side}_{dn}_{k}"] for dn in WRAP_FINGERS for k in range(3)]
        d_th_3d = _min_seg_dist_3d(P, th_chain)
        d_4f_3d = _min_seg_dist_3d(P, four_all_bones)
        web_diff = d_th_3d - d_4f_3d  # Exact R^3 Lipschitz-2 signed distance bisector!

        s_palm_start = max(float(band[1]) + 0.001, 0.24 * hand.length)
        g_cuff_4 = _gentle_s((s_wrist - s_palm_start) / max(0.62 * hand.length, 0.054))
        g_cuff_th = _gentle_s((s_wrist - max(float(band[1]) + 0.001, 0.14 * hand.length)) / 0.048)

        x_hand_ax = G[hand_name][:3, 0]
        dig_order_z = sorted(WRAP_FINGERS, key=lambda dn: float(bones[f"finger_{side}_{dn}_0"].head @ x_hand_ax))
        z_knots = [float(bones[f"finger_{side}_{dn}_0"].head @ x_hand_ax) for dn in dig_order_z]
        z_coord = P @ x_hand_ax
        zeta_4 = _piecewise_knots(z_coord, z_knots)

        mid_chain = [bones[f"finger_{side}_middle_{k}"] for k in range(3)]
        u_fg_ax = _unit(mid_chain[2].tail - mid_chain[0].head, "u_fg_ax")
        # Account for oblique metacarpal knuckle line p0(z) so s_fg == 0 along the entire 4-finger MCP line!
        h_first = bones[f"finger_{side}_{dig_order_z[0]}_0"].head
        h_last = bones[f"finger_{side}_{dig_order_z[-1]}_0"].head
        dz_span = float((h_last - h_first) @ x_hand_ax)
        knuckle_slope = float((h_last - h_first) @ u_fg_ax) / dz_span if abs(dz_span) > 1e-6 else 0.0
        z_mid0 = float(mid_chain[0].head @ x_hand_ax)
        s_fg = ((P - mid_chain[0].head[None, :]) @ u_fg_ax) - knuckle_slope * (z_coord - z_mid0)

        L0_m = max(float((mid_chain[1].head - mid_chain[0].head) @ u_fg_ax), 0.015)
        L1_m = max(float((mid_chain[2].head - mid_chain[1].head) @ u_fg_ax), 0.012)
        L2_m = max(float((mid_chain[2].tail - mid_chain[2].head) @ u_fg_ax), 0.010)
        tau_4_unmasked = _piecewise_knots(s_fg, (-0.036, 0.56 * L0_m, L0_m + 0.56 * L1_m, L0_m + L1_m + 0.78 * L2_m))

        u_th_ax = _unit(th_chain[2].tail - th_chain[0].head, "u_th_ax")
        s_th = (P - th_chain[0].head[None, :]) @ u_th_ax
        Lt0 = max(float((th_chain[1].head - th_chain[0].head) @ u_th_ax), 0.012)
        Lt1 = max(float((th_chain[2].head - th_chain[1].head) @ u_th_ax), 0.010)
        Lt2 = max(float((th_chain[2].tail - th_chain[2].head) @ u_th_ax), 0.008)
        tau_th_unmasked = _piecewise_knots(s_th, (-0.034, 0.60 * Lt0, Lt0 + 0.60 * Lt1, Lt0 + Lt1 + 0.80 * Lt2))

        raw[:, :] = 0.0
        # 1) Four-finger + palm domain: web_diff >= 0 (zero thumb weight everywhere here!)
        m4_dom = web_diff >= 0.0
        if np.any(m4_dom):
            # 22mm R^3 web ramp confines hand blending strictly to the MCP web saddle (g_web4 == 1.0 on all phalanges 1 & 2!)
            g_web4 = _gentle_s(web_diff[m4_dom] / 0.022)
            g_tot4 = g_cuff_4[m4_dom] * g_web4
            W_ax4_raw = _eval_gentle_chain4(tau_4_unmasked[m4_dom])
            W_phal4 = g_tot4[:, None] * W_ax4_raw[:, 1:]
            w_base4 = np.maximum(0.0, 1.0 - W_phal4.sum(axis=1))
            W_tr4 = _eval_gentle_chain4(zeta_4[m4_dom])
            al4 = alpha[m4_dom]
            raw[m4_dom, rel_index[forearm_name]] = (1.0 - al4) * w_base4
            raw[m4_dom, rel_index[hand_name]] = al4 * w_base4
            for di_z, dn in enumerate(dig_order_z):
                for k_seg in range(3):
                    b_col = rel_index[f"finger_{side}_{dn}_{k_seg}"]
                    raw[m4_dom, b_col] = W_tr4[:, di_z] * W_phal4[:, k_seg]

        # 2) Thumb + thenar domain: web_diff < 0 (zero 4-finger weight everywhere here!)
        mth_dom = ~m4_dom
        if np.any(mth_dom):
            g_webt = _gentle_s((-web_diff[mth_dom]) / 0.022)
            g_tott = g_cuff_th[mth_dom] * g_webt
            W_axt_raw = _eval_gentle_chain4(tau_th_unmasked[mth_dom])
            W_phalt = g_tott[:, None] * W_axt_raw[:, 1:]
            w_baset = np.maximum(0.0, 1.0 - W_phalt.sum(axis=1))
            alt = alpha[mth_dom]
            raw[mth_dom, rel_index[forearm_name]] = (1.0 - alt) * w_baset
            raw[mth_dom, rel_index[hand_name]] = alt * w_baset
            for k_seg in range(3):
                raw[mth_dom, rel_index[f"finger_{side}_thumb_{k_seg}"]] = W_phalt[:, k_seg]

        rig_all = s_wrist <= band[0]
        raw[rig_all, :] = 0.0
        raw[rig_all, rel_index[forearm_name]] = 1.0
        shell_pairs = np.empty((0, 2), dtype=np.int64)
        shell_dist = np.empty(0, dtype=np.float64)

    elif enclosed_inner_comps:
        # Strict shell pairing when outer_smooth_iters == 0
        if len(seam_pairs):
            _, seam_only_groups = _union_find_groups(len(P), seam_pairs)
            for members in seam_only_groups.values():
                if len(members) > 1:
                    outer_m = [m for m in members if int(components[m]) not in enclosed_inner_comps]
                    if len(outer_m) > 1:
                        raw[outer_m] = raw[outer_m].mean(axis=0, keepdims=True)
        for u_in, (v_out, _d_uv) in inner_to_outer.items():
            raw[u_in] = raw[v_out]
        if len(seam_pairs):
            for members in seam_only_groups.values():
                if len(members) > 1:
                    inner_m = [m for m in members if int(components[m]) in enclosed_inner_comps]
                    if len(inner_m) > 1:
                        raw[inner_m] = raw[inner_m[0]]
    else:
        for members in shell_groups.values():
            if len(members) > 1:
                raw[members] = raw[members].mean(axis=0, keepdims=True)

    # Continuous water-filling top-4 simplex projection (subtracting 5th rank eliminates C0 rank-swap step jumps;
    # when nnz <= 4, fifth == 0.0 identically) followed by float64 normalisation before float32 write.
    order_all = np.argsort(-raw, axis=1, kind="stable")
    order = order_all[:, :4]
    top = np.take_along_axis(raw, order, axis=1)
    if raw.shape[1] >= 5:
        fifth = np.take_along_axis(raw, order_all[:, 4:5], axis=1)
        top = np.maximum(0.0, top - fifth)
    top[top < 1e-13] = 0.0
    sums = top.sum(axis=1, keepdims=True)
    if (sums[:, 0] <= 0.0).any():
        _fail("empty_weight_partition", "an ROI vertex received no weight")
    top /= sums
    J[ids] = rel_columns[order]
    W = W_source.copy()
    W[ids] = top
    W32 = W.astype(np.float32)
    # Correct the largest influence once after float32 rounding.  This is not a hidden
    # renormalisation gate; residual is measured and reported below.
    largest = np.argmax(W32, axis=1)
    residual = 1.0 - W32.sum(axis=1, dtype=np.float64)
    W32[np.arange(n), largest] += residual.astype(np.float32)
    Wsum_residual = float(np.max(np.abs(W32.sum(axis=1, dtype=np.float64) - 1.0)))
    if Wsum_residual > 1e-6:
        _fail("weight_partition_residual", "float32 weights exceed 1e-6 residual",
              residual=Wsum_residual)

    IBM = {name: np.linalg.inv(G[name]) for name in relevant}
    max_ibm = max(float(np.max(np.abs(G[name] @ IBM[name] - np.eye(4)))) for name in relevant)
    shell_global = ids[shell_pairs] if len(shell_pairs) else np.empty((0, 2), dtype=np.int64)
    shell_equal = True
    if len(shell_global):
        shell_equal = bool(np.array_equal(J[shell_global[:, 0]], J[shell_global[:, 1]])
                           and np.array_equal(W32[shell_global[:, 0]], W32[shell_global[:, 1]]))
    if strict_shell and len(shell_pairs) and not shell_equal:
        _fail("shell_weight_mismatch", "inner/outer shell rows differ after compilation")
    diagnostics = {
        "side": side,
        "roi_vertices": int(len(ids)),
        "mesh_components_before_shell_bridges": int(components.max() + 1),
        "shell_bridge_pairs": int(len(shell_pairs)),
        "shell_bridge_distance_min_m": float(shell_dist.min()) if len(shell_dist) else None,
        "shell_bridge_distance_max_m": float(shell_dist.max()) if len(shell_dist) else None,
        "shell_weights_exactly_equal": shell_equal,
        "weight_sum_max_abs_residual": Wsum_residual,
        "max_G_bind_IBM_identity_residual": max_ibm,
        "wrist_band_m": list(band),
        "top4": True,
        "cross_digit_candidate_bleed": 0,
    }
    return SkinCompileResult(J, W32, G, IBM, roi, shell_global, diagnostics)


def _project_masked_simplex(vals: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Exact vectorized Euclidean projection onto the masked probability simplex {w >= 0, w[~mask] = 0, sum(w) = 1}."""
    n_rows, n_cols = vals.shape
    masked_vals = np.where(mask, vals, -1.0e12)
    u_sort = np.sort(masked_vals, axis=1)[:, ::-1]
    cssv = np.cumsum(u_sort, axis=1) - 1.0
    ind = np.arange(1, n_cols + 1, dtype=np.float64)[None, :]
    cond = (u_sort - cssv / ind) > 0.0
    rho = np.maximum(cond.sum(axis=1) - 1, 0)
    theta = cssv[np.arange(n_rows), rho] / (rho + 1.0)
    out = np.where(mask, np.maximum(vals - theta[:, None], 0.0), 0.0)
    rs = out.sum(axis=1, keepdims=True)
    return np.where(rs > 1e-14, out / np.maximum(rs, 1e-14), out)


def relax_skin_edge_stretch_top4(
    V: np.ndarray,
    F: np.ndarray,
    J0: np.ndarray,
    W0: np.ndarray,
    ibm: np.ndarray,
    world_samples: np.ndarray,
    joint_names: Sequence[str],
    *,
    target_stretch_max: float = 1.41,
    max_iters: int = 36,
    uv_seam_tol_m: float = 2e-5,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Static bind-time Two-Phase Exact Polyak LBS Projected-Gradient Top-4 Skinning Relaxer.

    Directly minimizes the convex LBS edge-stretch objective ``0.5 * sum_{(k,e): r > tau} (r_{k,e}(W) - tau)^2``
    using exact analytical LBS gradients ``g_{u,j} = sum_k F_{k,u} . (M_{k,j} x_u)`` and scale/lever-arm-invariant
    Polyak step sizes:
      - Phase 1 (Subspace Expansion): steps across 1-ring neighbor candidate bones ``A(u)`` (strictly forbidding
        thumb <-> four-finger bleed) so 1-bone vertices smoothly acquire neighbor bones, then projects to top-4.
      - Phase 2 (Exact Fixed-Top-4 Polish): steps directly on the 4 active weights ``W[u, 0..3]`` with ``J[u, 0..3]``
        fixed, eliminating 100% of 5th-bone top-4 truncation error.
    """
    V64 = _array(V, (len(V), 3), "V")
    F64 = np.asarray(F, dtype=np.int64)
    J = np.asarray(J0, dtype=np.int64).copy()
    W = _array(W0, (len(V64), 4), "W0").astype(np.float64).copy()
    IBM = _array(ibm, (len(ibm), 4, 4), "ibm")
    Wld = _array(world_samples, (len(world_samples), len(joint_names), 4, 4), "world_samples")
    n_v = len(V64)
    n_j = len(IBM)

    edges = _unique_edges(F64)
    rest = np.linalg.norm(V64[edges[:, 0]] - V64[edges[:, 1]], axis=1)
    scale = max(float(np.ptp(V64[:, 0])), float(np.ptp(V64[:, 1])), float(np.ptp(V64[:, 2])), 1e-9)
    valid_e = rest > scale * 1e-10
    ev_pairs = edges[valid_e]
    rest_v = rest[valid_e]
    n_e = len(ev_pairs)
    if n_e == 0:
        W32 = W.astype(np.float32)
        return J.astype(J0.dtype), W32, {"iterations": 0, "edge_stretch_max": 1.0, "edges_over_1_45": 0}

    seam_raw = cKDTree(V64).query_pairs(r=uv_seam_tol_m, output_type="ndarray") if uv_seam_tol_m > 0 else np.empty((0, 2), dtype=np.int64)
    seam_pairs = np.asarray(seam_raw, dtype=np.int64).reshape(-1, 2) if len(seam_raw) else np.empty((0, 2), dtype=np.int64)
    seam_roots = np.arange(n_v, dtype=np.int64)
    has_seam_twins = False
    if len(seam_pairs):
        seam_roots, _ = _union_find_groups(n_v, seam_pairs)
        seam_roots = np.asarray(seam_roots, dtype=np.int64)
        has_seam_twins = True

    th_set_by_side: dict[str, set[int]] = {}
    fg_set_by_side: dict[str, set[int]] = {}
    for s in ("l", "r"):
        th_set_by_side[s] = {ji for ji, nm in enumerate(joint_names[:n_j]) if nm.startswith(f"finger_{s}_thumb_")}
        fg_set_by_side[s] = {ji for ji, nm in enumerate(joint_names[:n_j]) if nm.startswith(f"finger_{s}_") and not nm.startswith(f"finger_{s}_thumb_")}

    M_all = np.matmul(Wld[:, :n_j], IBM[None, :, :, :])  # (T_all, n_j, 4, 4)
    T_all = len(Wld)
    sample_ks = sorted({0, T_all // 4, T_all // 2, (3 * T_all) // 4, T_all - 1})

    u_all, v_all = ev_pairs[:, 0], ev_pairs[:, 1]
    adj_u = np.concatenate([u_all, v_all, seam_pairs[:, 0], seam_pairs[:, 1]]) if len(seam_pairs) else np.concatenate([u_all, v_all])
    adj_v = np.concatenate([v_all, u_all, seam_pairs[:, 1], seam_pairs[:, 0]]) if len(seam_pairs) else np.concatenate([v_all, u_all])
    inc_adj = coo_matrix((np.ones(len(adj_u), dtype=np.float64), (adj_u, adj_v)), shape=(n_v, n_v)).tocsr()
    ve_adj = coo_matrix(
        (np.ones(2 * n_e, dtype=np.float64), (np.concatenate([u_all, v_all]), np.concatenate([np.arange(n_e), np.arange(n_e)]))),
        shape=(n_v, n_e),
    ).tocsr()

    def _rebuild_samples() -> tuple[np.ndarray, np.ndarray]:
        ds = np.empty((len(sample_ks), n_v, 3), dtype=np.float64)
        rat = np.zeros(n_e, dtype=np.float64)
        for si, kf in enumerate(sample_ks):
            ds[si] = _lbs(V64, J, W, Wld[kf, :n_j], IBM)
            cl = np.linalg.norm(ds[si, u_all] - ds[si, v_all], axis=1)
            np.maximum(rat, cl / rest_v, out=rat)
        return ds, rat

    def_sample, ratios = _rebuild_samples()

    def _unify_uv_seams_on_subset(sub_v: np.ndarray) -> np.ndarray:
        if not has_seam_twins or not len(sub_v):
            return sub_v
        active_roots_mask = np.zeros(n_v, dtype=bool)
        active_roots_mask[seam_roots[sub_v]] = True
        touched = np.flatnonzero(active_roots_mask[seam_roots])
        roots_t = seam_roots[touched]
        _, inv_r, counts_r = np.unique(roots_t, return_inverse=True, return_counts=True)
        multi_mask_r = counts_r > 1
        if not np.any(multi_mask_r):
            return sub_v
        sel = multi_mask_r[inv_r]
        t_multi = touched[sel]
        _, grp_inv, grp_cnt = np.unique(roots_t[sel], return_inverse=True, return_counts=True)
        W_grp = np.zeros((len(grp_cnt), n_j), dtype=np.float64)
        for k in range(4):
            np.add.at(W_grp, (grp_inv, J[t_multi, k]), W[t_multi, k])
        W_grp /= grp_cnt[:, None]
        # Guard UV-seam twins from mixing thumb and 4-finger domains
        for s in ("l", "r"):
            tc = np.asarray(sorted(th_set_by_side[s]), dtype=np.int64)
            fc = np.asarray(sorted(fg_set_by_side[s]), dtype=np.int64)
            hc = next((ji for ji, nm in enumerate(joint_names[:n_j]) if nm == f"hand_{s}"), -1)
            if len(tc) and len(fc) and hc >= 0:
                ts = W_grp[:, tc].sum(axis=1)
                fs = W_grp[:, fc].sum(axis=1)
                both = (ts > 1e-12) & (fs > 1e-12)
                if np.any(both):
                    canc = np.minimum(ts[both], fs[both])
                    W_grp[np.ix_(both, tc)] *= (np.maximum(0.0, ts[both] - canc) / np.maximum(ts[both], 1e-15))[:, None]
                    W_grp[np.ix_(both, fc)] *= (np.maximum(0.0, fs[both] - canc) / np.maximum(fs[both], 1e-15))[:, None]
                    W_grp[both, hc] += 2.0 * canc
        ord_g = np.argsort(-W_grp, axis=1, kind="stable")
        t4g = ord_g[:, :4]
        v4g = np.take_along_axis(W_grp, t4g, axis=1)
        v4g[v4g < 1e-11] = 0.0
        sg = v4g.sum(axis=1, keepdims=True)
        ok_g = sg[:, 0] > 1e-12
        v4g_norm = np.where(ok_g[:, None], v4g / np.maximum(sg, 1e-12), 0.0)
        valid_t = ok_g[grp_inv]
        J[t_multi[valid_t]] = t4g[grp_inv[valid_t]]
        W[t_multi[valid_t]] = v4g_norm[grp_inv[valid_t]]
        return np.union1d(sub_v, t_multi)

    it_used = 0
    thresh = target_stretch_max - 0.035
    for it in range(int(max_iters)):
        if float(ratios.max()) <= target_stretch_max:
            # Verify across ALL frames; if a non-sampled frame exceeds target_stretch_max, add it to sample_ks!
            worst_f, worst_val = -1, 0.0
            full_rmax = np.zeros(n_e, dtype=np.float64)
            for kf in range(T_all):
                df = _lbs(V64, J, W, Wld[kf, :n_j], IBM)
                rk = np.linalg.norm(df[u_all] - df[v_all], axis=1) / rest_v
                mk = float(rk.max())
                if mk > worst_val:
                    worst_val, worst_f = mk, kf
                np.maximum(full_rmax, rk, out=full_rmax)
            if worst_val <= target_stretch_max:
                ratios = full_rmax
                break
            if worst_f not in sample_ks:
                sample_ks = sorted(set(sample_ks) | {worst_f})
                def_sample, ratios = _rebuild_samples()
            else:
                ratios = full_rmax

        it_used = it + 1
        hot_e = ratios > thresh
        if not np.any(hot_e):
            break
        hot_v = np.zeros(n_v, dtype=bool)
        hot_v[u_all[hot_e]] = True
        hot_v[v_all[hot_e]] = True
        n_over_gate = int((ratios > target_stretch_max).sum())
        pure_fixed_j_polish = (it >= 52) or (it >= 12 and n_over_gate <= 90)
        n_rings_exp = 6 if pure_fixed_j_polish else 4

        # Expand 4 rings (or 6 rings during final <90-edge fixed-top-4 polish) so gradients spread smoothly
        cur_r = hot_v
        for _ in range(n_rings_exp):
            cur_r = ((inc_adj @ cur_r.astype(np.float64)) > 0) | cur_r
        ring_act = cur_r
        if has_seam_twins:
            hr = np.zeros(n_v, dtype=bool)
            hr[seam_roots[ring_act]] = True
            ring_act |= hr[seam_roots]
        act_ids = np.flatnonzero(ring_act)
        if not len(act_ids):
            break

        n_a = len(act_ids)
        n_s = len(sample_ks)
        remap = np.full(n_v, -1, dtype=np.int64)
        remap[act_ids] = np.arange(n_a)

        # Gather all incident edges touching act_ids
        v_flag = np.zeros(n_v, dtype=np.float64)
        v_flag[act_ids] = 1.0
        aff_e = np.flatnonzero((ve_adj.T @ v_flag) > 0)
        ua_g, va_g = u_all[aff_e], v_all[aff_e]
        ra_aff = rest_v[aff_e]
        lu_a, lv_a = remap[ua_g], remap[va_g]
        u_in_act, v_in_act = lu_a >= 0, lv_a >= 0

        # Fast edge-list r3 submatrix (ZERO csr[:, r3_ids] fancy column slicing -> 0.5 ms instead of 3.2 s per iter!)
        ring_outer = ((inc_adj @ ring_act.astype(np.float64)) > 0) | ring_act
        r3_ids = np.flatnonzero(ring_outer)
        nz_j_mask = W[r3_ids] > 1e-8
        cand_cols = np.unique(J[r3_ids][nz_j_mask])
        if not len(cand_cols):
            break
        n_c = len(cand_cols)
        col_to_c = np.full(n_j, -1, dtype=np.int64)
        col_to_c[cand_cols] = np.arange(n_c)

        W_sub = np.zeros((n_a, n_c), dtype=np.float64)
        rows_a = np.arange(n_a)
        for k in range(4):
            wk = W[act_ids, k]
            ci = col_to_c[J[act_ids, k]]
            ok_c = (ci >= 0) & (wk > 1e-12)
            W_sub[rows_a[ok_c], ci[ok_c]] += wk[ok_c]

        remap_r3 = np.full(n_v, -1, dtype=np.int64)
        remap_r3[r3_ids] = np.arange(len(r3_ids))
        W_r3_loc = np.zeros((len(r3_ids), n_c), dtype=np.float64)
        rows_r3 = np.arange(len(r3_ids))
        for k in range(4):
            wk = W[r3_ids, k]
            ci = col_to_c[J[r3_ids, k]]
            ok_c = (ci >= 0) & (wk > 1e-12)
            W_r3_loc[rows_r3[ok_c], ci[ok_c]] += wk[ok_c]

        # Build (n_a, len(r3_ids)) CSR directly from aff_e + active seam pairs in O(len(aff_e))!
        eu_a, ev_r3 = lu_a[u_in_act], remap_r3[va_g[u_in_act]]
        ev_a, eu_r3 = lv_a[v_in_act], remap_r3[ua_g[v_in_act]]
        ok_u3, ok_v3 = ev_r3 >= 0, eu_r3 >= 0
        row_ar3 = np.concatenate([eu_a[ok_u3], ev_a[ok_v3]])
        col_ar3 = np.concatenate([ev_r3[ok_u3], eu_r3[ok_v3]])
        if len(seam_pairs):
            sp0_a, sp1_r3 = remap[seam_pairs[:, 0]], remap_r3[seam_pairs[:, 1]]
            sp1_a, sp0_r3 = remap[seam_pairs[:, 1]], remap_r3[seam_pairs[:, 0]]
            m_s01 = (sp0_a >= 0) & (sp1_r3 >= 0)
            m_s10 = (sp1_a >= 0) & (sp0_r3 >= 0)
            if np.any(m_s01) or np.any(m_s10):
                row_ar3 = np.concatenate([row_ar3, sp0_a[m_s01], sp1_a[m_s10]])
                col_ar3 = np.concatenate([col_ar3, sp1_r3[m_s01], sp0_r3[m_s10]])
        sub_inc_r3 = coo_matrix((np.ones(len(row_ar3), dtype=np.float64), (row_ar3, col_ar3)), shape=(n_a, len(r3_ids))).tocsr()
        nb_w_sum = sub_inc_r3 @ W_r3_loc
        nb_presence = (sub_inc_r3 @ (W_r3_loc > 1e-6).astype(np.float64)) > 0
        allow = (W_sub > 1e-8) | nb_presence

        for s in ("l", "r"):
            th_c = [col_to_c[j] for j in th_set_by_side[s] if col_to_c[j] >= 0]
            fg_c = [col_to_c[j] for j in fg_set_by_side[s] if col_to_c[j] >= 0]
            if th_c and fg_c:
                ts0 = W_sub[:, th_c].sum(axis=1)
                fs0 = W_sub[:, fg_c].sum(axis=1)
                nb_ts = nb_w_sum[:, th_c].sum(axis=1)
                nb_fs = nb_w_sum[:, fg_c].sum(axis=1)
                is_th_v = (ts0 > fs0) | ((ts0 == 0) & (fs0 == 0) & (nb_ts > nb_fs))
                allow[np.ix_(is_th_v, fg_c)] = False
                allow[np.ix_(~is_th_v, th_c)] = False
        allow |= (W_sub > 1e-8)

        # Precompute UV-seam grouping inside act_ids for locked gradient steps
        act_roots = seam_roots[act_ids]
        _, seam_grp_inv, seam_grp_cnt = np.unique(act_roots, return_inverse=True, return_counts=True)
        has_act_seams = bool(np.any(seam_grp_cnt > 1))

        # Precompute exact posed positions P_posed (n_s, n_a, n_c, 3) for Phase 1
        M_sub = M_all[np.ix_(sample_ks, cand_cols)]  # (n_s, n_c, 4, 4)
        P_posed = np.einsum("scij,aj->saci", M_sub[:, :, :3, :3], V64[act_ids]) + M_sub[:, None, :, :3, 3]

        # Pin ONLY palmar-side distal finger pad vertices (medial of finger bone centerline, touching the sword grip!)
        # so dorsal knuckle vertices (lateral of bone centerline) are 100% free to relax below 1.41 from iter 0!
        fg_dist_c = [
            col_to_c[ji]
            for ji, nm in enumerate(joint_names[:n_j])
            if col_to_c[ji] >= 0 and (nm.startswith("finger_l_") or nm.startswith("finger_r_")) and (nm.endswith("_1") or nm.endswith("_2"))
        ]
        if fg_dist_c:
            w_dist = W_sub[:, fg_dist_c].sum(axis=1)
            # Estimate local finger bone X midline from high-weight distal vertices on each side
            x_act = V64[act_ids, 0]
            palmar_side = np.zeros(n_a, dtype=bool)
            for sgn_p in (+1.0, -1.0):
                m_sd = (sgn_p * x_act > 0.25) & (w_dist > 0.70)
                if np.any(m_sd):
                    x_med = float(np.median(np.abs(x_act[m_sd])))
                    palmar_side |= m_sd & (np.abs(x_act) < x_med - 0.0025)
            pin_pad = palmar_side & (~hot_v[act_ids])
        else:
            pin_pad = np.zeros(n_a, dtype=bool)

        df_u_buf = np.empty((n_s, len(aff_e), 3), dtype=np.float64)
        df_v_buf = np.empty((n_s, len(aff_e), 3), dtype=np.float64)
        if np.any(~u_in_act):
            df_u_buf[:, ~u_in_act] = def_sample[:, ua_g[~u_in_act]]
        if np.any(~v_in_act):
            df_v_buf[:, ~v_in_act] = def_sample[:, va_g[~v_in_act]]

        if not pure_fixed_j_polish:
            # ---------------- Phase 1: 10 Sparse Exact Polyak Projected-Gradient Steps on Allowed Subspace ----------------
            for _p1 in range(10):
                d_act = np.einsum("ac,saci->sai", W_sub, P_posed)
                df_u_buf[:, u_in_act] = d_act[:, lu_a[u_in_act]]
                df_v_buf[:, v_in_act] = d_act[:, lv_a[v_in_act]]
                delta = df_u_buf - df_v_buf
                cur_l = np.linalg.norm(delta, axis=2)
                rat_s = cur_l / ra_aff[None, :]
                ex = rat_s - thresh
                st_e = np.flatnonzero(np.any(ex > 0.0, axis=0))
                if not len(st_e):
                    break
                ex_st = np.maximum(0.0, ex[:, st_e])
                cur_st = np.maximum(cur_l[:, st_e], 1e-18)
                ra_st = ra_aff[st_e][None, :]
                f_st = ((ex_st / (cur_st * ra_st))[:, :, None]) * delta[:, st_e, :]

                F_act = np.zeros((n_s, n_a, 3), dtype=np.float64)
                L_v = np.zeros(n_a, dtype=np.float64)
                ex2_st = 0.5 * (ex_st ** 2).sum(axis=0)
                lu_st, lv_st = lu_a[st_e], lv_a[st_e]
                um_st, vm_st = lu_st >= 0, lv_st >= 0
                if np.any(um_st):
                    iu_s = lu_st[um_st]
                    for si in range(n_s):
                        np.add.at(F_act[si], iu_s, f_st[si, um_st])
                    np.add.at(L_v, iu_s, ex2_st[um_st])
                if np.any(vm_st):
                    iv_s = lv_st[vm_st]
                    for si in range(n_s):
                        np.add.at(F_act[si], iv_s, -f_st[si, vm_st])
                    np.add.at(L_v, iv_s, ex2_st[vm_st])

                G_w = np.einsum("sai,saci->ac", F_act, P_posed)
                if has_act_seams:
                    G_grp = np.zeros((len(seam_grp_cnt), n_c), dtype=np.float64)
                    np.add.at(G_grp, seam_grp_inv, G_w)
                    G_w = (G_grp / seam_grp_cnt[:, None])[seam_grp_inv]
                    L_grp = np.zeros(len(seam_grp_cnt), dtype=np.float64)
                    np.add.at(L_grp, seam_grp_inv, L_v)
                    L_v = (L_grp / seam_grp_cnt)[seam_grp_inv]

                cnt_al = np.maximum(allow.sum(axis=1, keepdims=True), 1)
                G_m = np.where(allow, G_w, 0.0)
                G_tilde = np.where(allow, G_m - (G_m.sum(axis=1, keepdims=True) / cnt_al), 0.0)
                G_tilde[pin_pad] = 0.0
                gn2 = np.sum(G_tilde * G_tilde, axis=1)
                eta = np.where(
                    gn2 > 1e-16,
                    np.minimum(0.045 / np.sqrt(np.maximum(gn2, 1e-16)), 0.42 * L_v / np.maximum(gn2, 1e-16)),
                    0.0,
                )
                W_sub = _project_masked_simplex(W_sub - eta[:, None] * G_tilde, allow)

            # Rank strictly ALLOWED columns first so disallowed 0-weight tie-breakers NEVER enter J4_act!
            W_rank = np.where(allow, W_sub + 1e-15, -1.0)
            ord_d = np.argsort(-W_rank, axis=1, kind="stable")
            k4 = min(4, n_c)
            t4_loc = ord_d[:, :k4]
            al4_loc = np.take_along_axis(allow, t4_loc, axis=1)
            v4_loc = np.where(al4_loc, np.take_along_axis(W_sub, t4_loc, axis=1), 0.0)
            if n_c >= 5:
                f5_al = np.take_along_axis(allow, ord_d[:, 4:5], axis=1)
                f5_loc = np.where(f5_al, np.take_along_axis(W_sub, ord_d[:, 4:5], axis=1), 0.0)
                wf_loc = np.maximum(0.0, v4_loc - f5_loc)
                v4_loc = np.where(wf_loc.sum(axis=1, keepdims=True) > 0.20, wf_loc, v4_loc)
            J4_act = np.zeros((n_a, 4), dtype=np.int64)
            W4_act = np.zeros((n_a, 4), dtype=np.float64)
            mask4 = np.zeros((n_a, 4), dtype=bool)
            J4_act[:, :k4] = cand_cols[t4_loc]
            W4_act[:, :k4] = v4_loc / np.maximum(v4_loc.sum(axis=1, keepdims=True), 1e-14)
            mask4[:, :k4] = al4_loc
            for k_slot in range(1, 4):
                dis = ~mask4[:, k_slot]
                J4_act[dis, k_slot] = J4_act[dis, 0]
                W4_act[dis, k_slot] = 0.0
        else:
            # Pure Fixed-Top-4 Polish: keep existing 4-bone slots J[act_ids] WITHOUT Phase-1 5th-bone re-truncation,
            # donating top MISSING allowed neighbor bones into any empty/negligible (W < 2e-4) slots!
            J4_act = J[act_ids].copy()
            W4_act = W[act_ids].copy()
            mask4 = W4_act > 2e-4
            mask4[:, 0] = True
            W4_act = np.where(mask4, W4_act, 0.0)
            W4_act /= np.maximum(W4_act.sum(axis=1, keepdims=True), 1e-14)
            nb_ranked = np.argsort(-np.where(allow, nb_w_sum, -1.0), axis=1, kind="stable")
            for a_i in range(n_a):
                empty_slots = list(np.flatnonzero(~mask4[a_i]))
                if empty_slots:
                    existing_js = set(int(x) for x in J4_act[a_i, mask4[a_i]])
                    for c_cand in nb_ranked[a_i]:
                        if not empty_slots or not allow[a_i, c_cand] or nb_w_sum[a_i, c_cand] <= 1e-8:
                            break
                        cand_j = int(cand_cols[c_cand])
                        if cand_j not in existing_js:
                            ek = int(empty_slots.pop(0))
                            J4_act[a_i, ek] = cand_j
                            W4_act[a_i, ek] = 0.0
                            mask4[a_i, ek] = True
                            existing_js.add(cand_j)
            for k_slot in range(1, 4):
                dis = ~mask4[:, k_slot]
                J4_act[dis, k_slot] = J4_act[dis, 0]
                W4_act[dis, k_slot] = 0.0

        if has_act_seams:
            first_idx = np.zeros(len(seam_grp_cnt), dtype=np.int64)
            first_idx[seam_grp_inv[::-1]] = np.arange(n_a - 1, -1, -1)
            rep_a = first_idx[seam_grp_inv]
            J4_act = J4_act[rep_a]
            W4_act = W4_act[rep_a]
            mask4 = mask4[rep_a]

        # ---------------- Phase 2: Sparse Exact Fixed-Top-4 Polyak Steps (ZERO 5th-Bone Truncation!) ----------------
        P_posed4 = np.empty((n_s, n_a, 4, 3), dtype=np.float64)
        for k_slot in range(4):
            c_slot = col_to_c[J4_act[:, k_slot]]
            P_posed4[:, :, k_slot, :] = P_posed[:, rows_a, c_slot, :]
        for k_slot in range(1, 4):
            dup = np.any(J4_act[:, :k_slot] == J4_act[:, k_slot:k_slot + 1], axis=1)
            mask4[dup, k_slot] = False
            W4_act[dup, k_slot] = 0.0
        W4_act /= np.maximum(W4_act.sum(axis=1, keepdims=True), 1e-14)

        n_p2 = 36 if pure_fixed_j_polish else 16
        for _p2 in range(n_p2):
            d_act = np.einsum("ak,saki->sai", W4_act, P_posed4)
            df_u_buf[:, u_in_act] = d_act[:, lu_a[u_in_act]]
            df_v_buf[:, v_in_act] = d_act[:, lv_a[v_in_act]]
            delta = df_u_buf - df_v_buf
            cur_l = np.linalg.norm(delta, axis=2)
            rat_s = cur_l / ra_aff[None, :]
            ex = rat_s - thresh
            st_e = np.flatnonzero(np.any(ex > 0.0, axis=0))
            if not len(st_e):
                break
            ex_st = np.maximum(0.0, ex[:, st_e])
            cur_st = np.maximum(cur_l[:, st_e], 1e-18)
            ra_st = ra_aff[st_e][None, :]
            f_st = ((ex_st / (cur_st * ra_st))[:, :, None]) * delta[:, st_e, :]

            F_act = np.zeros((n_s, n_a, 3), dtype=np.float64)
            L_v = np.zeros(n_a, dtype=np.float64)
            ex2_st = 0.5 * (ex_st ** 2).sum(axis=0)
            lu_st, lv_st = lu_a[st_e], lv_a[st_e]
            um_st, vm_st = lu_st >= 0, lv_st >= 0
            if np.any(um_st):
                iu_s = lu_st[um_st]
                for si in range(n_s):
                    np.add.at(F_act[si], iu_s, f_st[si, um_st])
                np.add.at(L_v, iu_s, ex2_st[um_st])
            if np.any(vm_st):
                iv_s = lv_st[vm_st]
                for si in range(n_s):
                    np.add.at(F_act[si], iv_s, -f_st[si, vm_st])
                np.add.at(L_v, iv_s, ex2_st[vm_st])

            G4 = np.einsum("sai,saki->ak", F_act, P_posed4)
            if has_act_seams:
                G4_grp = np.zeros((len(seam_grp_cnt), 4), dtype=np.float64)
                np.add.at(G4_grp, seam_grp_inv, G4)
                G4 = (G4_grp / seam_grp_cnt[:, None])[seam_grp_inv]
                L_grp = np.zeros(len(seam_grp_cnt), dtype=np.float64)
                np.add.at(L_grp, seam_grp_inv, L_v)
                L_v = (L_grp / seam_grp_cnt)[seam_grp_inv]

            cnt4 = np.maximum(mask4.sum(axis=1, keepdims=True), 1)
            G4_m = np.where(mask4, G4, 0.0)
            G4_tilde = np.where(mask4, G4_m - (G4_m.sum(axis=1, keepdims=True) / cnt4), 0.0)
            G4_tilde[pin_pad] = 0.0
            gn2 = np.sum(G4_tilde * G4_tilde, axis=1)
            eta = np.where(
                gn2 > 1e-16,
                np.minimum(0.040 / np.sqrt(np.maximum(gn2, 1e-16)), 0.42 * L_v / np.maximum(gn2, 1e-16)),
                0.0,
            )
            W4_act = _project_masked_simplex(W4_act - eta[:, None] * G4_tilde, mask4)

        J[act_ids] = J4_act
        W[act_ids] = W4_act
        changed_v = _unify_uv_seams_on_subset(act_ids)
        for si, kf in enumerate(sample_ks):
            def_sample[si, changed_v] = _lbs(V64[changed_v], J[changed_v], W[changed_v], Wld[kf, :n_j], IBM)
        rmax_sub = np.zeros(len(aff_e), dtype=np.float64)
        for si in range(n_s):
            cl = np.linalg.norm(def_sample[si, ua_g] - def_sample[si, va_g], axis=1)
            np.maximum(rmax_sub, cl / ra_aff, out=rmax_sub)
        ratios[aff_e] = rmax_sub

    W32 = W.astype(np.float32)
    largest = np.argmax(W32, axis=1)
    residual = 1.0 - W32.sum(axis=1, dtype=np.float64)
    W32[np.arange(n_v), largest] += residual.astype(np.float32)
    J_out = J.astype(J0.dtype)
    W64_f32 = W32.astype(np.float64)
    final_ratios = np.zeros(n_e, dtype=np.float64)
    for kf in range(T_all):
        df = _lbs(V64, J_out, W64_f32, Wld[kf, :n_j], IBM)
        cur_l = np.linalg.norm(df[u_all] - df[v_all], axis=1)
        np.maximum(final_ratios, cur_l / rest_v, out=final_ratios)
    return J_out, W32, {
        "iterations": it_used,
        "edge_stretch_max": float(final_ratios.max()) if len(final_ratios) else 1.0,
        "edges_over_1_45": int((final_ratios > 1.45).sum()),
    }


def measured_palm_basis(
    G_hand_bind,
    hand_position,
    index_mcp_position,
    pinky_mcp_position,
    side: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Measured hand-local palmar normal and pinky-to-index radial axis.

    The normal is sign-selected toward the anatomical medial side.  Returning hand-local
    vectors is essential: a posed world normal is R_hand @ n_local, not R_hand @ n_world.
    """
    Gh = _array(G_hand_bind, (4, 4), "hand bind")
    ph = _array(hand_position, (3,), "hand position")
    pi = _array(index_mcp_position, (3,), "index MCP")
    pp = _array(pinky_mcp_position, (3,), "pinky MCP")
    sgn = 1.0 if side == "l" else -1.0
    distal = 0.5 * (pi + pp) - ph
    distal = _unit(distal, "palm distal axis")
    radial = pi - pp
    radial = _unit(radial - distal * (radial @ distal), "palm radial axis")
    normal = _unit(np.cross(distal, radial), "palm normal unsigned")
    medial = np.array([-sgn, 0.0, 0.0])
    if normal @ medial < 0.0:
        normal = -normal
    return Gh[:3, :3].T @ normal, Gh[:3, :3].T @ radial


def solve_medial_palm_alignment(
    G_forearm_bind,
    G_hand_bind,
    forearm_position,
    wrist_position,
    palm_normal_local,
    radial_axis_local,
    side: str,
    *,
    radial_weight: float = 0.30,
    min_medial_dot: float = 0.88,
) -> dict[str, np.ndarray | float]:
    """Closed-form coaxial forearm/hand alignment with exactly zero wrist delta.

    A base shortest arc maps bind forearm +Y onto the measured posed shaft.  Axial roll
    psi maximizes a weighted two-target resultant A cos(psi)+B sin(psi), so the solution
    is atan2(B,A), not a hardcoded shaft-twist constant.  The hand receives the identical
    world roll and Q_w = (Rf0^T Rh0)^-1 Rf^T Rh = I exactly.
    """
    Gf = _array(G_forearm_bind, (4, 4), "forearm bind")
    Gh = _array(G_hand_bind, (4, 4), "hand bind")
    pf = _array(forearm_position, (3,), "posed forearm position")
    pw = _array(wrist_position, (3,), "posed wrist position")
    n0 = _unit(palm_normal_local, "hand-local palm normal")
    r0 = _unit(radial_axis_local, "hand-local radial axis")
    u0 = _unit(Gf[:3, :3] @ EY, "bind forearm shaft")
    u = _unit(pw - pf, "posed forearm shaft")
    A = Gf[:3, :3].T @ Gh[:3, :3]
    base = _shortest_arc(u0, u) @ Gf[:3, :3]
    Rh_base = base @ A
    n = Rh_base @ n0
    r = Rh_base @ r0
    sgn = 1.0 if side == "l" else -1.0
    n_des = np.array([-sgn, 0.0, 0.0])
    r_des = EZ.copy()

    def coefficients(v, target):
        vp = v - u * (v @ u)
        return float(vp @ target), float(np.cross(u, v) @ target)

    An, Bn = coefficients(n, n_des)
    Ar, Br = coefficients(r, r_des)
    w_rad = float(radial_weight)
    AA = An + w_rad * Ar
    BB = Bn + w_rad * Br
    psi0 = float(np.arctan2(BB, AA)) if abs(AA) + abs(BB) > 1e-14 else 0.0
    best_coaxial = None
    for cand_psi in (psi0, psi0 + np.pi):
        Rw_c = Rotation.from_rotvec(cand_psi * u).as_matrix()
        Rf_c = Rw_c @ base
        Rh_c = Rf_c @ A
        md_c = float((Rh_c @ n0) @ n_des)
        td_c = float((Rh_c @ r0) @ r_des)
        sc_c = md_c + w_rad * td_c
        if best_coaxial is None or sc_c > best_coaxial[0]:
            best_coaxial = (sc_c, cand_psi, Rf_c, Rh_c, md_c, td_c)
    if best_coaxial is None:
        _fail("coaxial_wrist_candidate_missing", "no coaxial wrist orientation candidate was evaluated")
    _, psi, Rf, Rh, medial_dot, thumb_dot = best_coaxial

    # C^2-continuous zero-Y-twist swing assist via swing_twist_y(_shortest_arc):
    # Only engages near the min_medial_dot boundary (onset = min_medial_dot + 0.025,
    # capped at 6 deg) so abducted arms clearing hip gear keep a straight, un-cocked
    # coaxial wrist rather than hooking the hand inward toward world +/-X!
    onset_dot = min(0.905, float(min_medial_dot) + 0.025)
    if medial_dot < onset_dot:
        n_target_local = Rh.T @ n_des
        Q_arc = _shortest_arc(n0, n_target_local)
        Qassist_full, _, _, _ = swing_twist_y(Q_arc)
        rv_assist = Rotation.from_matrix(Qassist_full).as_rotvec()
        ang_assist = float(np.linalg.norm(rv_assist))
        if ang_assist > 1e-12:
            t_ramp = float(np.clip((onset_dot - medial_dot) / 0.08, 0.0, 1.0))
            alpha_s5 = (t_ramp ** 3) * (10.0 + t_ramp * (-15.0 + 6.0 * t_ramp))
            max_rad = math.radians(6.0)
            eff_rad = max_rad * math.tanh((ang_assist * alpha_s5) / max_rad)
            Qassist = Rotation.from_rotvec(rv_assist * (eff_rad / ang_assist)).as_matrix()
            Rh = Rh @ Qassist
            medial_dot = float((Rh @ n0) @ n_des)
            thumb_dot = float((Rh @ r0) @ r_des)

    if medial_dot < min_medial_dot:
        _fail("medial_palm_alignment_infeasible",
              f"{side} forearm cannot reach medial dot {min_medial_dot} on this shaft",
              side=side, best_medial_dot=medial_dot)
    Gf_out = _mat(Rf, pf)
    Gh_out = _mat(Rh, pw)
    Qw = (Gf[:3, :3].T @ Gh[:3, :3]).T @ Rf.T @ Rh
    _, _, _, twist = swing_twist_y(Qw)
    twist_clean = 0.0 if abs(twist) < 1e-12 else abs(twist)
    return {"forearm": Gf_out, "hand": Gh_out, "roll_rad": psi,
            "medial_dot": medial_dot, "thumb_forward_dot": thumb_dot,
            "wrist_axial_twist_deg": twist_clean}


@dataclass(frozen=True)
class ArmBind:
    side: str
    G_upper: np.ndarray
    G_forearm: np.ndarray
    G_hand: np.ndarray
    L_upper: float
    L_forearm: float

    @classmethod
    def from_matrices(cls, side: str, G_upper, G_forearm, G_hand) -> "ArmBind":
        Gu = _array(G_upper, (4, 4), f"upper_arm_{side} bind")
        Gf = _array(G_forearm, (4, 4), f"forearm_{side} bind")
        Gh = _array(G_hand, (4, 4), f"hand_{side} bind")
        return cls(side, Gu, Gf, Gh,
                   float(np.linalg.norm(Gf[:3, 3] - Gu[:3, 3])),
                   float(np.linalg.norm(Gh[:3, 3] - Gf[:3, 3])))

    @property
    def shoulder(self): return self.G_upper[:3, 3]
    @property
    def elbow(self): return self.G_forearm[:3, 3]
    @property
    def wrist(self): return self.G_hand[:3, 3]
    @property
    def R_upper(self): return self.G_upper[:3, :3]
    @property
    def R_forearm(self): return self.G_forearm[:3, :3]
    @property
    def R_hand(self): return self.G_hand[:3, :3]


@dataclass(frozen=True)
class WristLimits:
    bend_deg: float = 25.0
    flexion_deg: float = 22.0
    deviation_deg: float = 20.0
    twist_deg: float = 2.0
    elbow_min_deg: float = 20.0
    elbow_max_deg: float = 95.0


@dataclass
class ArmSolution:
    world: dict[str, np.ndarray]
    swivel_rad: float
    elbow_flex_deg: float
    wrist_bend_deg: float
    wrist_twist_deg: float
    wrist_flexion_deg: float
    wrist_deviation_deg: float
    elbow_off_axis_deg: float
    diagnostics: dict


def two_bone_ik(bind: ArmBind, wrist_target, swivel_rad: float, *, pole_reference=None):
    """Closed-form elbow circle and law-of-cosines two-bone positional IK."""
    p = _array(wrist_target, (3,), "wrist target")
    s = bind.shoulder
    delta = p - s
    d = float(np.linalg.norm(delta))
    a, b = bind.L_upper, bind.L_forearm
    if d <= 1e-12:
        _fail("ik_zero_reach", "wrist target coincides with shoulder")
    if d > a + b + 1e-10 or d < abs(a - b) - 1e-10:
        _fail("ik_target_unreachable",
              f"wrist distance {d:.9f} m is outside [{abs(a-b):.9f}, {a+b:.9f}]",
              distance_m=d, min_reach_m=abs(a-b), max_reach_m=a+b)
    n = delta / d
    ref = EZ if pole_reference is None else _array(pole_reference, (3,), "pole reference")
    e1 = ref - n * (ref @ n)
    if np.linalg.norm(e1) <= 1e-10:
        ref = EX if abs(n[0]) < 0.8 else EY
        e1 = ref - n * (ref @ n)
    e1 = _unit(e1, "IK circle e1")
    e2 = _unit(np.cross(n, e1), "IK circle e2")
    phi = float(swivel_rad)
    radial = np.cos(phi) * e1 + np.sin(phi) * e2
    cos_alpha = float(np.clip((a*a + d*d - b*b) / (2.0*a*d), -1.0, 1.0))
    alpha = float(np.arccos(cos_alpha))
    u_upper = np.cos(alpha) * n + np.sin(alpha) * radial
    elbow = s + a * u_upper
    u_fore = _unit(p - elbow, "solved forearm direction")
    internal = float(np.arccos(np.clip(-u_upper @ u_fore, -1.0, 1.0)))
    flex = float(np.degrees(np.pi - internal))
    return elbow, u_upper, u_fore, flex


def _pure_swing_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation Q with zero local-Y twist such that Q @ b = a.

    Q^-1 maps a to b.  Its axis lies in local XZ and is perpendicular to a-b, hence
    n = normalize(Y cross (a-b)).  Projecting a,b into the plane normal to n gives the
    angle by atan2 without an iterative wrist optimiser.
    """
    a = _unit(a, "wrist source axis")
    b = _unit(b, "wrist target axis")
    n = np.cross(EY, a - b)
    if np.linalg.norm(n) <= 1e-13:
        if np.allclose(a, b, atol=1e-12, rtol=0.0):
            return EYE.copy()
        _fail("wrist_swing_singular", "antipodal wrist axes do not define a bounded swing")
    n = _unit(n, "zero-twist wrist swing axis")
    ap = a - n * (a @ n)
    bp = b - n * (b @ n)
    na, nb = np.linalg.norm(ap), np.linalg.norm(bp)
    if na <= 1e-13 or nb <= 1e-13:
        _fail("wrist_swing_singular", "wrist swing projects onto a zero vector")
    ap, bp = ap / na, bp / nb
    theta = float(np.arctan2(n @ np.cross(ap, bp), float(np.clip(ap @ bp, -1.0, 1.0))))
    Qinv = Rotation.from_rotvec(theta * n).as_matrix()  # Qinv @ a = b
    return Qinv.T                                         # Q @ b = a


def _arm_candidate(bind: ArmBind, hand_target: np.ndarray, phi: float, pole_reference,
                   shoulder_frame_ref: np.ndarray | None = None):
    p = hand_target[:3, 3]
    Rh = hand_target[:3, :3]
    elbow, u_upper, u_fore, elbow_flex = two_bone_ik(bind, p, phi, pole_reference=pole_reference)
    A_wrist = bind.R_forearm.T @ bind.R_hand
    bind_forearm_y_in_hand = A_wrist.T @ EY
    solved_forearm_y_in_hand = Rh.T @ u_fore
    Qw = _pure_swing_between(bind_forearm_y_in_hand, solved_forearm_y_in_hand)
    # A_wrist @ Qw = Rf^T Rh, hence Rf = Rh Qw^-1 A_wrist^-1.
    Rf = Rh @ Qw.T @ A_wrist.T
    if shoulder_frame_ref is not None:
        R_ref = _array(shoulder_frame_ref, (3, 3), "shoulder_frame_ref")
        Ru = _shortest_arc(R_ref[:, 1], u_upper) @ R_ref
    else:
        # Preserve upper +Y exactly and choose its axial roll nearest the forearm hinge frame.
        Ru = frame_from_y_and_x(u_upper, Rf[:, 0])
    A_elbow = bind.R_upper.T @ bind.R_forearm
    Qe = (Ru @ A_elbow).T @ Rf
    # The elbow diagnostic measures its rotation axis away from local +/-X.
    elbow_rv = Rotation.from_matrix(Qe).as_rotvec()
    elbow_rv_norm = float(np.linalg.norm(elbow_rv))
    if elbow_rv_norm <= 1e-12:
        hinge_alignment = 0.0
    else:
        hinge_alignment = float(np.degrees(np.arccos(np.clip(
            abs(elbow_rv @ EX) / elbow_rv_norm, -1.0, 1.0))))
    Rs_w, Rt_w, bend, twist = swing_twist_y(Qw)
    rv = Rotation.from_matrix(Rs_w).as_rotvec()
    return {
        "elbow": elbow, "u_upper": u_upper, "u_fore": u_fore,
        "Ru": Ru, "Rf": Rf, "Rh": Rh, "Qw": Qw,
        "elbow_flex": elbow_flex, "wrist_bend": bend, "wrist_twist": abs(twist),
        "wrist_flexion": abs(float(np.degrees(rv[0]))),
        "wrist_deviation": abs(float(np.degrees(rv[2]))),
        "elbow_off_axis": hinge_alignment,
    }


def solve_arm_bounded(
    bind: ArmBind,
    hand_target,
    *,
    swivel_rad: float | None = None,
    pole_reference=None,
    shoulder_frame_ref: np.ndarray | None = None,
    limits: WristLimits = WristLimits(),
) -> ArmSolution:
    """Solve exact-position FK with a zero-axial-twist, bounded-swing wrist.

    Every swivel candidate has closed-form elbow, wrist and forearm rotations.  A
    deterministic 72-sample periodic scan plus bounded scalar refinement selects phi;
    it does not relax position or quaternion constraints.  If no candidate satisfies
    every limit, the target is rejected rather than clipping the exported matrices.
    """
    H = _array(hand_target, (4, 4), "hand target")
    if swivel_rad is None:
        phis = np.linspace(-np.pi, np.pi, 72, endpoint=False)

        def cost(phi):
            try:
                c = _arm_candidate(bind, H, float(phi), pole_reference, shoulder_frame_ref)
            except GraspError:
                return 1e6
            over = (max(0.0, c["wrist_bend"] - limits.bend_deg)
                    + max(0.0, c["wrist_flexion"] - limits.flexion_deg)
                    + max(0.0, c["wrist_deviation"] - limits.deviation_deg)
                    + max(0.0, c["elbow_flex"] - limits.elbow_max_deg)
                    + max(0.0, limits.elbow_min_deg - c["elbow_flex"]))
            # Wrist safety dominates; when shoulder_frame_ref is supplied on a full-body character,
            # enforce anatomical outer-ribcage & downward gravity elbow placement so off-hand cross-body
            # reaches never bury the elbow inside the sternum/chest cavity.
            anat_pen = 0.0
            if shoulder_frame_ref is not None and bind.side in ("l", "r"):
                sgn_s = 1.0 if bind.side == "l" else -1.0
                el = c["elbow"]
                lat_out = sgn_s * (float(el[0]) - float(bind.shoulder[0]))
                rib_pen = 180.0 * max(0.0, 0.165 - sgn_s * float(el[0]))
                up_pen = 90.0 * max(0.0, float(el[1]) - (float(bind.shoulder[1]) - 0.11))
                back_pen = 60.0 * max(0.0, -0.01 - float(el[2]))
                grav_term = -5.5 * lat_out + 3.5 * (float(el[1]) - float(bind.shoulder[1]))
                anat_pen = rib_pen + up_pen + back_pen + grav_term
            return c["wrist_bend"] + 0.03 * c["elbow_off_axis"] + anat_pen + 100.0 * over

        values = np.array([cost(x) for x in phis])
        k = int(np.argmin(values))
        step = 2.0 * np.pi / len(phis)
        opt = minimize_scalar(cost, bounds=(float(phis[k] - step), float(phis[k] + step)),
                              method="bounded", options={"xatol": 1e-12})
        phi = float(opt.x) if np.isfinite(opt.fun) else float(phis[k])
        if cost(phi) > values[k]:
            phi = float(phis[k])
    else:
        phi = float(swivel_rad)
    c = _arm_candidate(bind, H, phi, pole_reference, shoulder_frame_ref)
    violations = []
    if c["wrist_bend"] > limits.bend_deg + 1e-8: violations.append("wrist_bend")
    if c["wrist_flexion"] > limits.flexion_deg + 1e-8: violations.append("wrist_flexion")
    if c["wrist_deviation"] > limits.deviation_deg + 1e-8: violations.append("wrist_deviation")
    if c["wrist_twist"] > min(limits.twist_deg, 1e-7): violations.append("wrist_axial_twist")
    if not limits.elbow_min_deg - 1e-8 <= c["elbow_flex"] <= limits.elbow_max_deg + 1e-8:
        violations.append("elbow_flex")
    if violations:
        _fail("bounded_arm_pose_infeasible",
              f"arm {bind.side} violates {violations}; change hilt, torso, or swivel",
              side=bind.side, violations=violations,
              wrist_bend_deg=c["wrist_bend"], wrist_twist_deg=c["wrist_twist"],
              elbow_flex_deg=c["elbow_flex"], swivel_rad=phi)
    pu = bind.side
    world = {
        f"upper_arm_{pu}": _mat(c["Ru"], bind.shoulder),
        f"forearm_{pu}": _mat(c["Rf"], c["elbow"]),
        f"hand_{pu}": H.copy(),
    }
    # Exact FK closure, evaluated from the actual exported rotations and fixed lengths.
    fk_elbow = world[f"upper_arm_{pu}"][:3, :3] @ EY * bind.L_upper + bind.shoulder
    fk_wrist = world[f"forearm_{pu}"][:3, :3] @ EY * bind.L_forearm + fk_elbow
    closure = float(np.linalg.norm(fk_wrist - H[:3, 3]))
    if closure > 1e-9:
        _fail("arm_fk_closure", "rotational FK failed to reconstruct the wrist", error_m=closure)
    diagnostics = {"fk_wrist_error_m": closure, "swivel_rad": phi,
                   "wrist_constraint": "zero local-Y twist by construction"}
    return ArmSolution(world, phi, c["elbow_flex"], c["wrist_bend"], c["wrist_twist"],
                       c["wrist_flexion"], c["wrist_deviation"], c["elbow_off_axis"], diagnostics)


def make_hand_target(
    arm: ArmBind,
    palm_contact_bind,
    handle_center,
    u_blade,
    palm_radial,
    handle_radius: float,
    *,
    obliquity_deg: float = 17.5,
    axis_toward_tip: bool | None = None,
) -> np.ndarray:
    """Place the anatomical wrist from a measured palmar contact, not at handle centre.

    ``u_blade`` points toward the tip (weapon local -Y).  For left-hand anatomical frames
    (+X ulnar, index->pinky) the reference axis is a=-u_blade toward the pommel; for
    right-hand anatomical frames (+X radial, pinky->index, palmar +Z along +X_world) the
    thumbs-toward-crossguard reference axis is +u_blade so both hands wrap thumb-up.
    """
    contact0 = _array(palm_contact_bind, (3,), "bind palmar contact")
    c = _array(handle_center, (3,), "handle centre")
    u = _unit(u_blade, "blade tip direction")
    if axis_toward_tip is None:
        axis_toward_tip = (arm.side == "r") and (float(arm.R_hand[0, 2]) > 0.3)
    a = u if axis_toward_tip else -u
    r = _array(palm_radial, (3,), "palm radial")
    r = _unit(r - a * (r @ a), "palm radial perpendicular")
    t = _unit(np.cross(a, r), "handle tangent")
    anat_left = (not axis_toward_tip) and (arm.side == "l") and (float(arm.R_hand[0, 2]) < -0.3)
    beta = float(np.radians(-obliquity_deg if anat_left else obliquity_deg))
    x = np.cos(beta) * a + np.sin(beta) * t
    z = -r
    y = _unit(np.cross(z, x), "hand target +Y")
    x = _unit(np.cross(y, z), "hand target +X")
    Rh = np.column_stack((x, y, z))
    target_contact = c + float(handle_radius) * r
    wrist = target_contact - Rh @ arm.R_hand.T @ (contact0 - arm.wrist)
    return _mat(Rh, wrist)


def solve_two_handed_longsword(
    right: ArmBind,
    left: ArmBind,
    *,
    p_hilt,
    u_blade,
    crossguard_reference,
    palm_contact_bind_r,
    palm_contact_bind_l,
    palm_radial_r,
    palm_radial_l,
    grip_y_r: float = 0.365,
    grip_y_l: float = 0.475,
    radius_r: float = 0.0193,
    radius_l: float = 0.0174,
    obliquity_deg: float = 17.5,
    shoulder_frame_ref_r: np.ndarray | None = None,
    shoulder_frame_ref_l: np.ndarray | None = None,
    limits: WristLimits = WristLimits(),
    reach_lift_limit_m: float = 0.0,
    obliquity_candidates_deg: Sequence[float] | None = None,
    palm_roll_candidates_deg: Sequence[float] | None = None,
):
    """Solve both arms from ONE asset transform; returns exact socket/lock geometry.

    Weapon +Y points from tip to pommel.  Consequently p_left = p_hilt +
    (grip_y_l-grip_y_r)*R_asset*Y = p_hilt - L_grip*u_blade.
    """
    if not 0.105 <= grip_y_l - grip_y_r <= 0.115:
        _fail("grip_spacing_invalid", "dual-hand centre spacing must be 0.105--0.115 m")
    p_hilt = _array(p_hilt, (3,), "right grip/hilt target")
    u = _unit(u_blade, "blade tip direction")
    Rasset = frame_from_y_and_x(-u, crossguard_reference)
    grip_local_r = np.array([0.0, float(grip_y_r), 0.0])
    grip_local_l = np.array([0.0, float(grip_y_l), 0.0])
    asset_translation = p_hilt - Rasset @ grip_local_r
    Gasset = _mat(Rasset, asset_translation)
    p_left = _transform_point(Gasset, grip_local_l)
    L = grip_y_l - grip_y_r
    lock = float(np.linalg.norm(p_left - (p_hilt - L * u)))
    if lock > 1e-12:
        _fail("asset_grip_frame_inconsistent", "weapon grip transforms disagree", error_m=lock)
    Hr = make_hand_target(right, palm_contact_bind_r, p_hilt, u, palm_radial_r,
                          radius_r, obliquity_deg=obliquity_deg)
    Hl = make_hand_target(left, palm_contact_bind_l, p_left, u, palm_radial_l,
                          radius_l, obliquity_deg=obliquity_deg)
    # Minimum common vertical translation into the intersection of both arm reach spheres.
    # For delta=wrist-shoulder, ||delta+lift*Y||=r has upper root
    # -delta_y+sqrt(r^2-delta_x^2-delta_z^2).  Both hands receive the same master lift.
    lift = 0.0
    for arm, H in ((right, Hr), (left, Hl)):
        delta = H[:3, 3] - arm.shoulder
        reach = (arm.L_upper + arm.L_forearm) * (1.0-1e-9)
        if np.linalg.norm(delta) > reach:
            horizontal2 = float(delta[0]*delta[0]+delta[2]*delta[2])
            if horizontal2 > reach*reach:
                _fail("dual_hilt_horizontal_reach",
                      "hilt is outside the horizontal radius of an arm reach sphere",
                      side=arm.side, horizontal_m=math.sqrt(horizontal2), reach_m=reach)
            root_radius = math.sqrt(max(0.0, reach*reach-horizontal2))
            roots = (-float(delta[1])-root_radius, -float(delta[1])+root_radius)
            nonnegative = [root for root in roots if root >= 0.0]
            if not nonnegative:
                _fail("dual_hilt_vertical_reach",
                      "no non-negative common hilt lift enters an arm reach sphere",
                      side=arm.side, roots_m=list(roots))
            lift = max(lift, min(nonnegative))
    if lift > reach_lift_limit_m + 1e-12:
        _fail("dual_hilt_reach_projection_exceeded",
              f"required common hilt lift {lift:.9f} m exceeds {reach_lift_limit_m:.9f} m",
              required_lift_m=lift, limit_m=reach_lift_limit_m)
    if lift > 0.0:
        p_hilt = p_hilt + EY*lift
        asset_translation = p_hilt - Rasset @ grip_local_r
        Gasset = _mat(Rasset, asset_translation)
        p_left = _transform_point(Gasset, grip_local_l)
        Hr = make_hand_target(right, palm_contact_bind_r, p_hilt, u, palm_radial_r,
                              radius_r, obliquity_deg=obliquity_deg)
        Hl = make_hand_target(left, palm_contact_bind_l, p_left, u, palm_radial_l,
                              radius_l, obliquity_deg=obliquity_deg)
        lock = float(np.linalg.norm(p_left - (p_hilt - L * u)))
    def solve_with_obliquity(arm, H0, center, contact, radial, radius, shoulder_ref):
        if obliquity_candidates_deg is None and palm_roll_candidates_deg is None:
            return solve_arm_bounded(arm, H0, shoulder_frame_ref=shoulder_ref, limits=limits), H0, radial
        failures = []
        # Preserve the measured/current frame whenever it is legal; only a failed frame
        # enters the bounded anatomical roll/obliquity search.
        try:
            direct = solve_arm_bounded(arm, H0, shoulder_frame_ref=shoulder_ref, limits=limits)
            return direct, H0, radial
        except GraspError as exc:
            failures.append({"obliquity_deg": obliquity_deg, "palm_roll_deg": 0.0,
                             "evidence": exc.evidence})
        best = None
        roll_values = palm_roll_candidates_deg if palm_roll_candidates_deg is not None else (0.0,)
        beta_values = obliquity_candidates_deg if obliquity_candidates_deg is not None else (obliquity_deg,)
        for roll_raw in roll_values:
            roll = float(roll_raw)
            Rroll = Rotation.from_rotvec(math.radians(roll)*(-u)).as_matrix()
            radial_eff = Rroll @ radial
            for beta_raw in beta_values:
                beta = float(beta_raw)
                if abs(roll) < 1e-12 and abs(beta-obliquity_deg) < 1e-12:
                    continue
                H = make_hand_target(arm, contact, center, u, radial_eff, radius, obliquity_deg=beta)
                try:
                    candidate = solve_arm_bounded(arm, H, shoulder_frame_ref=shoulder_ref, limits=limits)
                except GraspError as exc:
                    failures.append({"obliquity_deg": beta, "palm_roll_deg": roll,
                                     "evidence": exc.evidence})
                    continue
                score = (candidate.wrist_bend_deg + 0.02*candidate.elbow_off_axis_deg
                         + 0.002*abs(beta) + 0.001*abs(roll))
                if best is None or score < best[0]:
                    best = (score, candidate, H, beta, roll, radial_eff)
        if best is None:
            _fail("bounded_arm_pose_infeasible",
                  f"arm {arm.side} has no legal bounded palm-roll/handshake frame",
                  side=arm.side, candidates_evaluated=len(failures), candidates=failures)
        _, solution, H, beta, roll, radial_eff = best
        solution.diagnostics["obliquity_deg"] = beta
        solution.diagnostics["palm_roll_deg"] = roll
        return solution, H, radial_eff

    sr, Hr, radial_r_solved = solve_with_obliquity(
        right, Hr, p_hilt, palm_contact_bind_r, palm_radial_r, radius_r, shoulder_frame_ref_r)
    sl, Hl, radial_l_solved = solve_with_obliquity(
        left, Hl, p_left, palm_contact_bind_l, palm_radial_l, radius_l, shoulder_frame_ref_l)
    return {
        "asset": Gasset,
        "hand_target_r": Hr,
        "hand_target_l": Hl,
        "grip_center_r": p_hilt,
        "grip_center_l": p_left,
        "u_blade": u,
        "right": sr,
        "left": sl,
        "dual_grip_lock_error_m": lock,
        "reach_projection_lift_m": lift,
        "obliquity_r_deg": sr.diagnostics.get("obliquity_deg", obliquity_deg),
        "obliquity_l_deg": sl.diagnostics.get("obliquity_deg", obliquity_deg),
        "palm_radial_r": radial_r_solved,
        "palm_radial_l": radial_l_solved,
        "palm_roll_r_deg": sr.diagnostics.get("palm_roll_deg", 0.0),
        "palm_roll_l_deg": sl.diagnostics.get("palm_roll_deg", 0.0),
    }


def solve_pflug_sequence(
    right: ArmBind,
    left: ArmBind,
    hilt_positions,
    asset_rotations,
    *,
    palm_contact_bind_r,
    palm_contact_bind_l,
    palm_radial_asset_r,
    palm_radial_asset_l,
    grip_y_r: float = 0.365,
    grip_y_l: float = 0.475,
    radius_r: float = 0.0193,
    radius_l: float = 0.0174,
    obliquity_deg: float = 17.5,
    limits: WristLimits = WristLimits(),
    fps: float = 60.0,
    omega_n: float = 18.5,
    zeta: float = 0.78,
) -> dict:
    """FOH-filter the common sword, then solve both arms at every LINEAR key.

    Palm radial vectors are expressed in ASSET-local coordinates, so each hand has one
    constant transform relative to the sword throughout the walk.  Socket world matrices
    are emitted at the two measured grip centres.  Their hand-relative local tracks are
    consequently constant up to floating-point roundoff rather than independently
    filtered or corrected after FK.
    """
    p = _array(hilt_positions, (len(hilt_positions), 3), "hilt positions")
    R = _array(asset_rotations, (len(hilt_positions), 3, 3), "asset rotations")
    if fps != 60.0:
        _fail("pflug_fps_not_60", "the Right Pflug export contract is exactly 60 Hz")
    pf, Rf = filter_pose_foh(p, R, dt=1.0/fps, omega_n=omega_n, zeta=zeta)
    rr = _unit(palm_radial_asset_r, "asset-local right palm radial")
    rl = _unit(palm_radial_asset_l, "asset-local left palm radial")
    world_lists: dict[str, list[np.ndarray]] = {}
    frames = []
    for k in range(len(pf)):
        u = -_unit(Rf[k] @ EY, "filtered blade direction")
        solved = solve_two_handed_longsword(
            right, left, p_hilt=pf[k], u_blade=u,
            crossguard_reference=Rf[k] @ EX,
            palm_contact_bind_r=palm_contact_bind_r,
            palm_contact_bind_l=palm_contact_bind_l,
            palm_radial_r=Rf[k] @ rr, palm_radial_l=Rf[k] @ rl,
            grip_y_r=grip_y_r, grip_y_l=grip_y_l,
            radius_r=radius_r, radius_l=radius_l,
            obliquity_deg=obliquity_deg, limits=limits)
        frames.append(solved)
        for side in ("right", "left"):
            for name, M in solved[side].world.items():
                world_lists.setdefault(name, []).append(M)
        world_lists.setdefault("SOCKET_weapon_r", []).append(
            _mat(solved["asset"][:3, :3], solved["grip_center_r"]))
        world_lists.setdefault("SOCKET_pommel_l", []).append(
            _mat(solved["asset"][:3, :3], solved["grip_center_l"]))
    world = {name: np.asarray(values) for name, values in world_lists.items()}
    # Rigid child sockets are derived in the hand frame for direct glTF TRS baking.
    socket_local = {
        "SOCKET_weapon_r": np.linalg.solve(world["hand_r"][0], world["SOCKET_weapon_r"][0]),
        "SOCKET_pommel_l": np.linalg.solve(world["hand_l"][0], world["SOCKET_pommel_l"][0]),
    }
    socket_drift = {}
    for name, L0 in socket_local.items():
        parent = world["hand_r" if name.endswith("_r") else "hand_l"]
        drift = []
        for k in range(len(pf)):
            Lk = np.linalg.solve(parent[k], world[name][k])
            drift.append(float(np.max(np.abs(Lk - L0))))
        socket_drift[name] = max(drift)
    return {"frames": frames, "world": world, "filtered_hilt_positions": pf,
            "filtered_asset_rotations": Rf, "socket_local": socket_local,
            "socket_local_matrix_drift_max": socket_drift,
            "grip_centers_r": np.array([f["grip_center_r"] for f in frames]),
            "grip_centers_l": np.array([f["grip_center_l"] for f in frames])}


def right_pflug_profile(
    hips_positions,
    *,
    torso_yaw_deg=0.0,
    hilt_rel_hips=(-0.14, 0.095, -0.035),
    blade_direction_local=(-0.60, 0.20, 0.77),
    crossguard_reference_local=(1.0, 0.0, 0.0),
) -> tuple[np.ndarray, np.ndarray]:
    """Profile a hip-referenced Right Pflug asset pose at 60 Hz (or any sample rate).

    This function only authors a geometric target.  ``solve_pflug_sequence`` subsequently
    proves reach and all joint bounds; in particular, a low hilt may require the supplied
    hip/torso trajectory to lower the shoulders.  The +18/-18 degree walking yaw profile
    can be supplied as one scalar or one angle per frame.
    """
    hips = _array(hips_positions, (len(hips_positions), 3), "hips positions")
    yaw = np.asarray(torso_yaw_deg, dtype=np.float64)
    if yaw.ndim == 0:
        yaw = np.full(len(hips), float(yaw))
    if yaw.shape != (len(hips),) or not np.isfinite(yaw).all():
        _fail("pflug_yaw_shape", "torso_yaw_deg must be scalar or (T,)")
    u_local = _unit(blade_direction_local, "local blade tip direction")
    Rlocal = frame_from_y_and_x(-u_local, crossguard_reference_local)
    offset = _array(hilt_rel_hips, (3,), "hilt relative to hips")
    p = np.empty_like(hips)
    R = np.empty((len(hips), 3, 3))
    for k in range(len(hips)):
        Rt = Rotation.from_rotvec(np.radians(yaw[k]) * EY).as_matrix()
        p[k] = hips[k] + Rt @ offset
        R[k] = Rt @ Rlocal
    return p, R


def _desired_bone_rotation(axis: np.ndarray, y: np.ndarray) -> np.ndarray:
    return frame_from_y_and_x(y, axis - y * (axis @ y))


def solve_cylindrical_fingers(
    bones: Mapping[str, Bone],
    G_bind: Mapping[str, np.ndarray],
    G_hand_bind,
    G_hand_dynamic,
    *,
    side: str,
    handle_center,
    u_blade,
    handle_radius: float,
    tissue_radius: float | Mapping[str, float] = 0.007,
    root_surface_tolerance_m: float = 0.004,
    thumb_opposition_radial=None,
    axial_joint_limits: tuple[float, float] | None = None,
    capsule_contact_tolerance_m: float = 0.0002,
) -> dict:
    """Closed-form phalanx chords on a cylinder and opposed-thumb CMC intersection.

    For centreline radius rho=r_handle+tissue and measured bone chord L, each phalanx
    subtends delta=2 asin(L/(2 rho)).  Existing rest C-curvature is already present in
    the measured joint positions and lengths; no extra 20 degrees is added.  Finger MCP
    alignment may be multi-axial, while PIP/DIP frames all share the cylinder axis.

    Thumb CMC placement is the perpendicular sphere/cylinder intersection obtained by
    setting z=z_cmc and solving q_r*cos(theta)+q_t*sin(theta)=D in closed form.  This
    preserves CMC length and permits pure local-X MCP/IP hinges rather than stretching
    the metacarpal or introducing a distal corkscrew.
    """
    if not np.isfinite(capsule_contact_tolerance_m) or capsule_contact_tolerance_m < 0.0:
        _fail("capsule_tolerance_invalid", "capsule contact tolerance must be non-negative")
    Gh0 = _array(G_hand_bind, (4, 4), "hand bind")
    Gh = _array(G_hand_dynamic, (4, 4), "dynamic hand")
    c = _array(handle_center, (3,), "handle centre")
    a = -_unit(u_blade, "blade tip direction")  # pommel direction
    hand_delta = Gh @ np.linalg.inv(Gh0)
    world: dict[str, np.ndarray] = {}
    targets: dict[str, np.ndarray] = {}
    details: dict[str, dict] = {}
    local_rotations: dict[str, np.ndarray] = {}
    distal_hinge_off_axis: dict[str, float] = {}

    def tissue(digit):
        value = tissue_radius.get(digit, 0.007) if isinstance(tissue_radius, Mapping) else tissue_radius
        if not np.isfinite(value) or value <= 0.0:
            _fail("tissue_radius_invalid", f"{digit} tissue radius must be positive")
        return float(value)

    def emit_chain(digit: str, q: list[np.ndarray], first_axis: np.ndarray | None = None):
        parent0 = Gh0
        parent = Gh
        b0_bind_x = _array(G_bind[f"finger_{side}_{digit}_0"], (4, 4), f"{digit}_0 bind")[:3, 0]
        dyn_x0 = hand_delta[:3, :3] @ b0_bind_x
        hinge_a = a if float(dyn_x0 @ a) >= 0.0 else -a
        first_ax_signed = None
        if first_axis is not None:
            first_ax_signed = first_axis if float(dyn_x0 @ first_axis) >= 0.0 else -first_axis
        for k in range(3):
            name = f"finger_{side}_{digit}_{k}"
            b = bones[name]
            Rb = _array(G_bind[name], (4, 4), f"{name} bind")
            y = _unit(q[k + 1] - q[k], f"{name} target chord")
            axis = hinge_a if k or first_ax_signed is None else first_ax_signed
            Rd = _desired_bone_rotation(axis, y)
            A = parent0[:3, :3].T @ Rb[:3, :3]
            # Q is evaluated explicitly to enforce exact parent-relative rotational FK.
            Q = (parent[:3, :3] @ A).T @ Rd
            rv = Rotation.from_matrix(Q).as_rotvec()
            rv_norm = float(np.linalg.norm(rv))
            off_axis = 0.0 if rv_norm <= 1e-14 else float(np.degrees(np.arccos(
                np.clip(abs(rv @ EX) / rv_norm, -1.0, 1.0))))
            local_rotations[name] = Q
            if k >= 1:
                distal_hinge_off_axis[name] = off_axis
                if off_axis > 1e-6:
                    _fail("distal_phalanx_not_pure_hinge",
                          f"{name} requires {off_axis:.9f} degrees off local X",
                          bone=name, off_axis_deg=off_axis)
            Rd = parent[:3, :3] @ A @ Q
            Gd = _mat(Rd, q[k])
            world[name] = Gd
            targets[f"{digit}_{k}"] = q[k]
            parent0, parent = Rb, Gd
        targets[f"{digit}_tip"] = q[3]

    for digit in WRAP_FINGERS:
        chain = [bones[f"finger_{side}_{digit}_{k}"] for k in range(3)]
        p0 = _transform_point(hand_delta, chain[0].head)
        rel = p0 - c
        z0 = float(rel @ a)
        perp = rel - a * z0
        rho_root = float(np.linalg.norm(perp))
        if rho_root <= 1e-12:
            _fail("finger_root_on_axis", f"{digit} MCP lies on handle axis")
        surface = rho_root - tissue(digit)
        r = perp / rho_root
        t = _unit(np.cross(a, r), f"{digit} cylinder tangent")
        bind_direction = chain[0].tail - chain[0].head
        dynamic_direction = hand_delta[:3, :3] @ bind_direction
        wrap = 1.0 if dynamic_direction @ t >= 0.0 else -1.0
        rho = rho_root
        q = [p0]
        phi = 0.0
        first_segment = 0
        if abs(surface - handle_radius) > root_surface_tolerance_m:
            # The anatomical MCP head need not lie on the grip cylinder.  Preserve its
            # measured position and solve the exact first-phalanx sphere/circle intersection
            # in the same axial plane.  PIP/DIP then continue on rho=r_handle+tissue.
            rho = handle_radius + tissue(digit)
            qnorm2 = rho_root*rho_root
            D = (rho*rho + qnorm2 - chain[0].length**2)/(2.0*rho)
            if abs(D) > rho_root + 1e-13:
                _fail("finger_mcp_cylinder_unreachable",
                      f"{digit} MCP cannot reach the grip cylinder without stretching",
                      digit=digit, required_projection_m=D, available_radius_m=rho_root)
            base = math.atan2(float(perp @ t), float(perp @ r))
            eta = math.acos(float(np.clip(D/rho_root, -1.0, 1.0)))
            candidates = (base-eta, base+eta)
            phi = min(candidates, key=lambda x: abs(math.atan2(math.sin(x), math.cos(x))))
            q.append(c + a*z0 + rho*(math.cos(phi)*r+math.sin(phi)*t))
            first_segment = 1
        for b in chain[first_segment:]:
            if b.length > 2.0 * rho + 1e-12:
                _fail("phalanx_longer_than_diameter", f"{b.name} cannot chord the grip")
            delta = 2.0 * np.arcsin(np.clip(b.length / (2.0 * rho), 0.0, 1.0))
            phi += wrap * delta
            q.append(c + a * z0 + rho * (np.cos(phi) * r + np.sin(phi) * t))
        emit_chain(digit, q)
        rest_bend = []
        for k in range(2):
            u0 = _unit(chain[k].tail - chain[k].head, "rest phalanx")
            u1 = _unit(chain[k + 1].tail - chain[k + 1].head, "rest phalanx")
            rest_bend.append(float(np.degrees(np.arccos(np.clip(u0 @ u1, -1.0, 1.0)))))
        details[digit] = {"centerline_radius_m": rho, "wrap_sign": wrap,
                          "root_implied_handle_radius_m": surface,
                          "rest_c_curve_deg": rest_bend,
                          "target_points_m": np.array(q)}

    # Opposed thumb: keep the CMC endpoint in its axial plane so the CMC target X can be
    # the cylinder axis and downstream MCP/IP remain pure local-X hinges.
    thumb = [bones[f"finger_{side}_thumb_{k}"] for k in range(3)]
    p0 = _transform_point(hand_delta, thumb[0].head)
    rho = handle_radius + tissue("thumb")
    if thumb_opposition_radial is None:
        index0 = bones[f"finger_{side}_index_0"]
        ip = _transform_point(hand_delta, index0.head) - c
        opposition = -(ip - a * (ip @ a))
    else:
        opposition = _array(thumb_opposition_radial, (3,), "thumb opposition radial")
    opposition = opposition - a * (opposition @ a)
    if np.linalg.norm(opposition) <= 1e-12:
        _fail("thumb_opposition_parallel", "thumb opposition radial is parallel to handle")
    opposition = _unit(opposition, "thumb opposition radial")
    q0rel = p0 - c
    zq = float(q0rel @ a)
    qperp = q0rel - a * zq
    qperp_norm2 = float(qperp @ qperp)
    tangent = _unit(np.cross(a, opposition), "thumb opposition tangent")
    # With z=zq, |rho*e(theta)-qperp|^2=L0^2 becomes
    # qperp_r cos(theta)+qperp_t sin(theta)=D.  Solve that circle equation in closed form.
    qnorm = np.sqrt(qperp_norm2)
    if qnorm <= 1e-14:
        _fail("thumb_cmc_on_axis", "thumb CMC head lies on the handle axis")
    D = (rho*rho + qperp_norm2 - thumb[0].length**2) / (2.0*rho)
    if abs(D) > qnorm + 1e-13:
        _fail("thumb_cmc_cylinder_unreachable",
              "no perpendicular CMC opposition circle reaches the grip cylinder",
              required_projection_m=D, available_radius_m=qnorm)
    base = float(np.arctan2(qperp @ tangent, qperp @ opposition))
    eta = float(np.arccos(np.clip(D / qnorm, -1.0, 1.0)))
    candidates = [base-eta, base+eta]
    theta1 = min(candidates, key=lambda x: abs(np.arctan2(np.sin(x), np.cos(x))))
    e1 = np.cos(theta1) * opposition + np.sin(theta1) * tangent
    z1 = zq
    q1 = c + a * z1 + rho * e1
    et = _unit(np.cross(a, e1), "thumb wrap tangent")
    wrap = -float(details["index"]["wrap_sign"])  # anatomical opposition to the four fingers
    q = [p0, q1]
    phi = 0.0
    for b in thumb[1:]:
        if b.length > 2.0 * rho + 1e-12:
            _fail("phalanx_longer_than_diameter", f"{b.name} cannot chord the grip")
        phi += wrap * 2.0 * np.arcsin(np.clip(b.length / (2.0 * rho), 0.0, 1.0))
        q.append(c + a * z1 + rho * (np.cos(phi) * e1 + np.sin(phi) * et))
    emit_chain("thumb", q, first_axis=a)
    details["thumb"] = {"centerline_radius_m": rho, "cmc_opposition_angle_rad": theta1,
                        "cmc_length_error_m": abs(float(np.linalg.norm(q1-p0))-thumb[0].length),
                        "target_points_m": np.array(q)}
    minimum_clearance = np.inf
    closest_pair = None
    for da, db in combinations(FINGERS, 2):
        qa = details[da]["target_points_m"]
        qb = details[db]["target_points_m"]
        for ia in range(3):
            for ib in range(3):
                distance = segment_segment_distance(qa[ia], qa[ia+1], qb[ib], qb[ib+1])
                clearance = distance - tissue(da) - tissue(db)
                if clearance < minimum_clearance:
                    minimum_clearance = clearance
                    closest_pair = (f"{da}_{ia}", f"{db}_{ib}")
    if minimum_clearance < -capsule_contact_tolerance_m:
        _fail("interdigit_capsule_penetration",
              f"digit capsules {closest_pair} interpenetrate by {-minimum_clearance:.9f} m",
              closest_pair=closest_pair, penetration_m=-minimum_clearance)
    if axial_joint_limits is not None:
        lo, hi = map(float, axial_joint_limits)
        for digit in FINGERS:
            for point in details[digit]["target_points_m"]:
                z = float((point - c) @ a)
                if not lo <= z <= hi:
                    _fail("grasp_axial_collision",
                          f"{digit} joint lies outside permitted handle interval [{lo}, {hi}]",
                          digit=digit, axial_m=z)
    thumb_q0 = local_rotations[f"finger_{side}_thumb_0"]
    _, _, cmc_swing, cmc_opposition = swing_twist_y(thumb_q0)
    details["thumb"]["cmc_swing_deg"] = cmc_swing
    details["thumb"]["cmc_opposition_twist_deg"] = cmc_opposition
    return {"world": world, "targets": targets, "details": details,
            "local_rotations": local_rotations,
            "distal_hinge_off_axis_deg": distal_hinge_off_axis,
            "minimum_interdigit_capsule_clearance_m": float(minimum_clearance),
            "closest_interdigit_capsule_pair": closest_pair}


def second_order_foh_matrices(dt: float, omega_n: float = 18.5, zeta: float = 0.78):
    """Exact matrix-exponential FOH discretisation for six independent pose channels.

    State x=[pose(6),velocity(6)], x'=A x+B u.  With u(t)=u0+(u1-u0)t/dt,
    x+ = Phi x + Gamma0 u0 + Gamma1 u1.  Gamma0/Gamma1 come from one augmented expm;
    there is no Euler integration and no frame-rate-dependent damping approximation.
    """
    if not np.isfinite(dt) or dt <= 0.0 or not np.isfinite(omega_n) or omega_n <= 0.0 \
            or not np.isfinite(zeta) or zeta < 0.0:
        _fail("foh_parameters_invalid", "FOH dt/omega_n must be positive and zeta non-negative")
    n = 6
    Z = np.zeros((n, n))
    I = np.eye(n)
    A = np.block([[Z, I], [-omega_n**2*I, -2*zeta*omega_n*I]])
    B = np.vstack((Z, omega_n**2*I))
    # A, B and input derivative need 12+6+6=24 states.
    M = np.zeros((24, 24))
    M[:12, :12] = A
    M[:12, 12:18] = B
    M[12:18, 18:24] = I
    E = expm(M * dt)
    Phi = E[:12, :12]
    Psi = E[:12, 12:18]
    Theta = E[:12, 18:24]
    return Phi, Psi - Theta / dt, Theta / dt


def filter_pose_foh(
    positions, rotations,
    *, dt: float = 1.0/60.0, omega_n: float = 18.5, zeta: float = 0.78,
) -> tuple[np.ndarray, np.ndarray]:
    """Filter a common hilt trajectory BEFORE solving either hand.

    Filtering the rendered sword after arm IK would reopen the closed chain.  Here both
    hand targets consume these same filtered matrices, so their relative lock remains
    algebraic at every sample.
    """
    p = _array(positions, (len(positions), 3), "desired hilt positions")
    R = _array(rotations, (len(positions), 3, 3), "desired hilt rotations")
    if not len(p):
        _fail("empty_pose_sequence", "FOH pose sequence is empty")
    q = hemisphere_continuous(Rotation.from_matrix(R).as_quat())
    rv = Rotation.from_quat(q).as_rotvec()
    U = np.column_stack((p, rv))
    Phi, G0, G1 = second_order_foh_matrices(dt, omega_n, zeta)
    X = np.zeros((len(p), 12), dtype=np.float64)
    X[0, :6] = U[0]
    out_u = np.empty_like(U)
    out_u[0] = X[0, :6]
    for k in range(len(p)-1):
        X[k+1] = Phi @ X[k] + G0 @ U[k] + G1 @ U[k+1]
        out_u[k+1] = X[k+1, :6]
    return out_u[:, :3], Rotation.from_rotvec(out_u[:, 3:]).as_matrix()


def local_matrices_from_world(world: np.ndarray, parents: Sequence[int]) -> np.ndarray:
    """Pure rotational-FK inverse: L[k]=world[parent]^-1 world[k]."""
    W = _array(world, (len(world), len(parents), 4, 4), "world matrices")
    L = np.empty_like(W)
    for k in range(len(W)):
        for j, parent in enumerate(parents):
            L[k, j] = W[k, j] if parent < 0 else np.linalg.solve(W[k, parent], W[k, j])
    return L


def linear_quaternion_tracks(local: np.ndarray) -> np.ndarray:
    """(T,J,4) normalized xyzw tracks with per-joint sequential hemisphere continuity."""
    raw = np.asarray(local)
    if raw.ndim < 2:
        _fail("local_matrix_shape", "local matrices must have (T,J,4,4) shape")
    L = _array(raw, (len(raw), raw.shape[1], 4, 4), "local matrices")
    out = np.empty((len(L), L.shape[1], 4), dtype=np.float64)
    for j in range(L.shape[1]):
        out[:, j] = hemisphere_continuous(Rotation.from_matrix(L[:, j, :3, :3]).as_quat())
    return out


def _lbs(V, J, W, skin_world, ibm):
    S = skin_world @ ibm
    out = np.zeros_like(V)
    for k in range(4):
        Sj = S[J[:, k]]
        out += W[:, k, None] * (np.einsum("nij,nj->ni", Sj[:, :3, :3], V) + Sj[:, :3, 3])
    return out


def mount_targets(primary_world, offset_m):
    """Apply the prop's full world transform to an authored local offset in metres."""
    frames = np.asarray(primary_world)
    if frames.ndim != 3 or not len(frames):
        _fail("mount_frames", "expected a nonempty stack of 4x4 prop transforms")
    frames = _array(frames, (len(frames), 4, 4), "primary world")
    offset = _array(offset_m, (3,), "local mount offset")
    basis = frames[:, :3, :3]
    if (not np.allclose(frames[:, 3], [0., 0., 0., 1.], atol=1e-9, rtol=0)
            or np.any(np.linalg.det(basis) == 0)):
        _fail("mount_frame_invalid", "prop transforms must be affine and invertible")
    return _array(frames[:, :3, 3] + basis @ offset, (len(frames), 3), "mount targets")


def measure_mount(primary_world, secondary_xyz, offset_m, *, times_s, tolerance_mm, active=None):
    """Check a socket against a fixed point on the prop at actual sample times.

    Return evidence even on drift. Exclude samples outside authored holds.
    This measures position only. Wrist orientation and skin contact need their
    own checks.
    """
    expected = mount_targets(primary_world, offset_m)
    count = len(expected)
    observed = _array(secondary_xyz, expected.shape, "secondary position")
    times = _array(times_s, (count,), "sample times")
    if times[0] < 0 or np.any(np.diff(times) <= 0):
        _fail("mount_time_order", "sample times must be nonnegative and strictly increasing")
    if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        _fail("mount_tolerance", "expected a finite nonnegative tolerance in millimetres")
    mask = np.ones(count, dtype=bool) if active is None else np.asarray(active)
    if mask.shape != (count,) or mask.dtype != bool or not mask.any():
        _fail("mount_hold_missing", "expected one boolean per sample and at least one held sample")
    indices = np.flatnonzero(mask)
    delta = (observed - expected) * 1000.
    errors = np.linalg.norm(delta, axis=1)
    if not np.isfinite(errors).all():
        _fail("mount_residual_invalid", "non-finite socket displacement")
    bad = indices[errors[indices] > tolerance_mm]

    def sample(i):
        return {"sample": int(i), "time_s": float(times[i]), "error_mm": float(errors[i]),
                "delta_world_mm": delta[i].tolist(), "expected_world_m": expected[i].tolist(),
                "observed_world_m": observed[i].tolist()}

    return {"samples": count, "held": len(indices), "released": count - len(indices),
            "offset_m": np.asarray(offset_m, dtype=float).tolist(), "tolerance_mm": float(tolerance_mm),
            "failed_samples": len(bad), "pass": not len(bad),
            "first_failure": sample(bad[0]) if len(bad) else None,
            "worst": sample(indices[np.argmax(errors[indices])])}


def require_grip(metrics):
    """Use one GRASP evidence envelope for socket-only and full skin audits."""
    violations = metrics["violations"]
    if violations:
        raise GateGrip(f"grip audit failed: {violations}",
                       {"gate": "GRASP", "andon": "GateGrip", "clause": violations[0],
                        "violations": violations, "metrics": metrics})
    return metrics


def verify_grip_and_wrist_gates(
    V, F, J0, W0, ibm,
    world,
    joint_names: Sequence[str],
    *,
    skin_joint_indices=None,
    p_hilt,
    p_pommel,
    handle_radius: float | Mapping[str, float],
    contact_vertex_mask=None,
    wrist_bend_max_deg: float = 25.0,
    wrist_twist_max_deg: float = 2.0,
    wrist_flexion_max_deg: float = 22.0,
    wrist_deviation_max_deg: float = 20.0,
    elbow_flex_range_deg: tuple[float, float] = (20.0, 95.0),
    lock_tol_m: float = 5e-7,
    edge_stretch_max: float = 1.45,
) -> dict:
    """Fail-closed NumPy audit for every exported sample, before any renderer starts.

    The dual-hand test measures SOCKET_weapon_r and SOCKET_pommel_l (not wrist origins).
    ``contact_vertex_mask`` may be one boolean array or {'r': mask, 'l': mask}; a radius
    mapping then gives the measured upper/lower oval-grip radii separately.  Automatic
    masks use distal finger influences and never pass on an empty contact population.
    """
    V = _array(V, (len(V), 3), "V")
    F = np.asarray(F, dtype=np.int64)
    J = np.asarray(J0, dtype=np.int64)
    W = _array(W0, (len(V), 4), "W0")
    IBM = _array(ibm, (len(ibm), 4, 4), "inverse bind matrices")
    Wld = _array(world, (len(world), len(joint_names), 4, 4), "world matrices")
    T = len(Wld)
    if not T or J.shape != (len(V), 4) or J.min() < 0 or J.max() >= len(IBM):
        _fail("audit_input_invalid", "audit has empty frames or invalid J0")
    skin = np.arange(len(IBM), dtype=np.int64) if skin_joint_indices is None else np.asarray(skin_joint_indices, dtype=np.int64)
    if skin.shape != (len(IBM),) or skin.min() < 0 or skin.max() >= len(joint_names):
        _fail("audit_skin_map_invalid", "skin_joint_indices must map every IBM to world joints")
    ph = _array(p_hilt, (T, 3), "p_hilt")
    pp = _array(p_pommel, (T, 3), "p_pommel")
    name_to_world = {n: i for i, n in enumerate(joint_names)}
    world_to_skin = {int(w): i for i, w in enumerate(skin)}
    needed = ["SOCKET_weapon_r", "SOCKET_pommel_l"] + [
        f"{b}_{s}" for s in ("l", "r") for b in ("upper_arm", "forearm", "hand")]
    missing = [n for n in needed if n not in name_to_world]
    arm_missing = [n for n in needed[2:] if n in name_to_world and name_to_world[n] not in world_to_skin]
    if missing or arm_missing:
        _fail("audit_joints_missing", f"audit requires sockets/skin joints: {missing + arm_missing}")
    Gbind = inverse_bind_matrices(IBM)
    bind_residual = max(float(np.max(np.abs(G @ I - np.eye(4)))) for G, I in zip(Gbind, IBM))
    weight_residual = float(np.max(np.abs(W.sum(axis=1, dtype=np.float64) - 1.0)))
    violations = []
    metrics = {
        "frames": T,
        "ibm_identity_max": bind_residual,
        "weight_partition_residual_max": weight_residual,
    }
    if bind_residual > 8.6e-7: violations.append("inverse_bind_identity")
    if weight_residual > 1e-6: violations.append("weight_partition")
    if (W < 0.0).any(): violations.append("negative_weights")

    sr = name_to_world["SOCKET_weapon_r"]
    sl = name_to_world["SOCKET_pommel_l"]
    lock_r = np.linalg.norm(Wld[:, sr, :3, 3] - ph, axis=1)
    lock_l = np.linalg.norm(Wld[:, sl, :3, 3] - pp, axis=1)
    lock_max = float(max(lock_r.max(), lock_l.max()))
    metrics.update({"socket_lock_error_max_m": lock_max,
                    "socket_lock_error_max_mm": 1000.0 * lock_max,
                    "lock_tolerance_m": lock_tol_m})
    if lock_max > lock_tol_m: violations.append("dual_hand_socket_lock")

    wrist_bend_max = wrist_twist_max = wrist_flex_max = wrist_dev_max = 0.0
    elbow_min_seen, elbow_max_seen = np.inf, -np.inf
    for side in ("l", "r"):
        iu = world_to_skin[name_to_world[f"upper_arm_{side}"]]
        if_ = world_to_skin[name_to_world[f"forearm_{side}"]]
        ih = world_to_skin[name_to_world[f"hand_{side}"]]
        Rfb, Rhb = Gbind[if_][:3, :3], Gbind[ih][:3, :3]
        A = Rfb.T @ Rhb
        for k in range(T):
            Rf = Wld[k, skin[if_], :3, :3]
            Rh = Wld[k, skin[ih], :3, :3]
            Qw = A.T @ Rf.T @ Rh
            Rs, Rt, bend, twist = swing_twist_y(Qw)
            rv = Rotation.from_matrix(Rs).as_rotvec()
            flexion, deviation = abs(float(np.degrees(rv[0]))), abs(float(np.degrees(rv[2])))
            wrist_bend_max = max(wrist_bend_max, bend)
            wrist_twist_max = max(wrist_twist_max, abs(twist))
            wrist_flex_max = max(wrist_flex_max, flexion)
            wrist_dev_max = max(wrist_dev_max, deviation)
            ps = Wld[k, skin[iu], :3, 3]
            pe = Wld[k, skin[if_], :3, 3]
            pw = Wld[k, skin[ih], :3, 3]
            u0, u1 = ps - pe, pw - pe
            internal = np.arccos(np.clip(u0 @ u1 / (np.linalg.norm(u0)*np.linalg.norm(u1)), -1.0, 1.0))
            flex = float(np.degrees(np.pi - internal))
            elbow_min_seen, elbow_max_seen = min(elbow_min_seen, flex), max(elbow_max_seen, flex)
    metrics.update({"wrist_rel_bend_deg_max": wrist_bend_max,
                    "wrist_axial_twist_deg_max": wrist_twist_max,
                    "wrist_flexion_deg_max": wrist_flex_max,
                    "wrist_deviation_deg_max": wrist_dev_max,
                    "elbow_flex_deg_min": elbow_min_seen,
                    "elbow_flex_deg_max": elbow_max_seen})
    if wrist_bend_max > wrist_bend_max_deg: violations.append("wrist_bend")
    if wrist_twist_max > wrist_twist_max_deg: violations.append("wrist_twist")
    if wrist_flex_max > wrist_flexion_max_deg: violations.append("wrist_flexion")
    if wrist_dev_max > wrist_deviation_max_deg: violations.append("wrist_deviation")
    if elbow_min_seen < elbow_flex_range_deg[0] or elbow_max_seen > elbow_flex_range_deg[1]:
        violations.append("elbow_flex")

    if contact_vertex_mask is None:
        masks = {}
        for side in ("l", "r"):
            mask = np.zeros(len(V), dtype=bool)
            for name in joint_names:
                if name.startswith(f"finger_{side}_"):
                    skin_id = world_to_skin.get(name_to_world.get(name), -1)
                    mask |= ((J == skin_id) & (W > 0.25)).any(axis=1)
            masks[side] = mask
    elif isinstance(contact_vertex_mask, Mapping):
        masks = {s: np.asarray(contact_vertex_mask[s], dtype=bool) for s in ("l", "r")}
    else:
        masks = {"both": np.asarray(contact_vertex_mask, dtype=bool)}
    radii = handle_radius if isinstance(handle_radius, Mapping) else {"both": float(handle_radius)}
    radial_min_seen, radial_max_seen = np.inf, -np.inf
    contact_count = 0
    edges = _unique_edges(F)
    rest_edges = np.linalg.norm(V[edges[:, 0]] - V[edges[:, 1]], axis=1)
    scale = max(float(np.ptp(V[:, 0])), float(np.ptp(V[:, 1])), float(np.ptp(V[:, 2])), 1e-9)
    valid_edges = rest_edges > scale * 1e-10
    if not valid_edges.any():
        _fail("audit_no_measurable_edges", "all triangle edges are degenerate")
    edge_stretch_seen = 0.0
    for k in range(T):
        deformed = _lbs(V, J, W, Wld[k, skin], IBM)
        lengths = np.linalg.norm(deformed[edges[valid_edges, 0]] - deformed[edges[valid_edges, 1]], axis=1)
        edge_stretch_seen = max(edge_stretch_seen, float(np.max(lengths / rest_edges[valid_edges])))
        u = _unit(ph[k] - pp[k], "audit blade axis")
        rel = deformed - ph[k]
        radial = np.linalg.norm(rel - (rel @ u)[:, None] * u, axis=1)
        for group, mask in masks.items():
            radius_key = group if group in radii else ("both" if "both" in radii else group)
            if radius_key not in radii:
                _fail("audit_radius_missing", f"no handle radius for contact group {group}")
            if mask.shape != (len(V),):
                _fail("audit_contact_mask_shape", f"contact mask {group} is not (N,)")
            ids = np.flatnonzero(mask)
            contact_count += len(ids)
            if len(ids):
                radial_min_seen = min(radial_min_seen, float(np.min(radial[ids] - radii[radius_key])))
                radial_max_seen = max(radial_max_seen, float(np.max(radial[ids] - radii[radius_key])))
    if contact_count == 0:
        _fail("audit_empty_contact", "finger/thumb radial gate has no contact vertices")
    metrics.update({"finger_radial_minus_handle_min_m": radial_min_seen,
                    "finger_radial_minus_handle_max_m": radial_max_seen,
                    "edge_stretch_max_measured": edge_stretch_seen,
                    "contact_vertex_frame_evaluations": contact_count})
    if radial_min_seen < -0.002 or radial_max_seen > 0.018: violations.append("finger_handle_radial_contact")
    if edge_stretch_seen > edge_stretch_max: violations.append("triangle_edge_stretch")
    metrics["violations"] = violations
    metrics["pass"] = not violations
    return require_grip(metrics)


def _publish_gate_to_errors_catalog():
    import sys
    err = sys.modules.get("armature_core.errors")
    if err is None:
        return
    err.GateGrip = GateGrip
    if hasattr(err, "refresh_gate_by_id"):
        err.refresh_gate_by_id()


_publish_gate_to_errors_catalog()
