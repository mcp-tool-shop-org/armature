"""pygltflib 1.16.5 writers for the clean-hand and bounded-grasp solver.

The solver never needs a renderer.  These helpers append tightly packed, 4-byte-aligned
accessors to the existing GLB BIN chunk, replace JOINTS_0/WEIGHTS_0 and skin IBMs, and
write shared-time 60 Hz LINEAR TRS tracks.  Mesh/container node transforms are untouched.
"""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
from pygltflib import (
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    Buffer,
    BufferView,
    GLTF2,
)
from scipy.spatial.transform import Rotation

from .grasp import GraspError, hemisphere_continuous, inverse_bind_matrices, measure_mount


_COMPONENT_DTYPE = {
    5121: np.dtype("uint8"),
    5123: np.dtype("uint16"),
    5125: np.dtype("uint32"),
    5126: np.dtype("float32"),
}


def _fail(clause: str, message: str, **values):
    raise GraspError(message, {"gate": None, "andon": "GraspError", "clause": clause, **values})


def audit_mount(path, clip, primary, secondary, offset_mm, *, tolerance_mm, holds=None, substeps=2):
    """Check shared-time LINEAR skin joints, including subframes inside inclusive key holds."""
    from pathlib import Path
    from .production_round2 import read_serialized_clip

    if primary == secondary or not primary or not secondary:
        _fail("mount_names", "Choose two distinct named skin joints")
    try:
        model = GLTF2.load_binary(str(path))
        if len(model.skins) != 1:
            _fail("mount_skin", "Expected exactly one skin")
        clip_data = read_serialized_clip(Path(path), clip, gltf_cached=model, substeps=substeps)
    except (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as exc:
        _fail("mount_clip", f"Could not read the rigged clip: {exc}")
    names = clip_data["joint_names"]
    if any(names.count(name) != 1 for name in (primary, secondary)):
        _fail("mount_nodes", "Each named mount must appear exactly once on the skin")
    times, world = clip_data["times"], clip_data["world"]
    last = (len(times) - 1) // substeps
    spans = [[0, last]] if holds is None else holds
    active = np.zeros(len(times), dtype=bool)
    for start, end in spans:
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= last:
            _fail("mount_range", f"Use ordered key indices between 0 and {last}")
        active[start * substeps:end * substeps + 1] = True
    primary_index, secondary_index = names.index(primary), names.index(secondary)
    report = measure_mount(world[:, primary_index], world[:, secondary_index, :3, 3],
                           np.asarray(offset_mm) / 1000., times_s=times,
                           tolerance_mm=tolerance_mm, active=active)
    for row in (report["first_failure"], report["worst"]):
        if row:
            row["key_position"] = row["sample"] / substeps
    return {**report, "clip": clip, "primary": primary, "secondary": secondary,
            "keys": last + 1, "substeps": substeps, "holds": spans,
            "violations": [] if report["pass"] else ["dual_hand_socket_lock"]}


def _append_accessor(gltf: GLTF2, array, component_type: int, gltf_type: str,
                     *, target: int | None = 34962, extrema: bool = False,
                     column_major: bool = False) -> int:
    dtype = _COMPONENT_DTYPE[component_type]
    a = np.asarray(array)
    if not np.isfinite(a).all():
        _fail("accessor_not_finite", "refusing to write non-finite accessor values")
    if column_major:
        if a.ndim != 3 or a.shape[1:] != (4, 4):
            _fail("matrix_accessor_shape", "matrix accessor input must be (J,4,4)")
        a = np.stack([m.flatten(order="F") for m in a])
    a = np.ascontiguousarray(a.astype(dtype.newbyteorder("<"), copy=False))
    blob = bytearray(gltf.binary_blob() or b"")
    while len(blob) % 4:
        blob.append(0)
    offset = len(blob)
    blob.extend(a.tobytes(order="C"))
    gltf.set_binary_blob(bytes(blob))
    if not gltf.buffers:
        gltf.buffers = [Buffer(byteLength=len(blob))]
    if len(gltf.buffers) != 1 or gltf.buffers[0].uri not in (None, ""):
        _fail("glb_buffer_layout", "these writers require one embedded GLB buffer")
    gltf.buffers[0].byteLength = len(blob)
    view = BufferView(buffer=0, byteOffset=offset, byteLength=a.nbytes, target=target)
    gltf.bufferViews.append(view)
    view_index = len(gltf.bufferViews) - 1
    count = int(a.shape[0])
    acc = Accessor(bufferView=view_index, byteOffset=0, componentType=component_type,
                   count=count, type=gltf_type)
    if extrema:
        acc.min = np.min(a, axis=0).astype(float).tolist() if a.ndim > 1 else [float(np.min(a))]
        acc.max = np.max(a, axis=0).astype(float).tolist() if a.ndim > 1 else [float(np.max(a))]
    gltf.accessors.append(acc)
    return len(gltf.accessors) - 1


def write_joint_weights(gltf: GLTF2, mesh_index: int, primitive_index: int,
                        J0, W0) -> dict:
    """Write strict VEC4 top-4 weights; select UNSIGNED_SHORT only when required."""
    J = np.asarray(J0)
    W = np.asarray(W0, dtype=np.float64)
    if J.ndim != 2 or J.shape[1] != 4 or W.shape != J.shape or not len(J):
        _fail("skin_weight_shape", "J0 and W0 must be matching non-empty (N,4) arrays")
    if not np.issubdtype(J.dtype, np.integer) or J.min() < 0:
        _fail("skin_joint_indices", "J0 must contain non-negative integers")
    if J.max() > 65535:
        _fail("skin_joint_range", "JOINTS_0 cannot represent an index above 65535")
    residual = float(np.max(np.abs(W.sum(axis=1) - 1.0)))
    if residual > 1e-6 or (W < 0).any():
        _fail("skin_partition", "weights must be non-negative with sum residual <= 1e-6",
              residual=residual)
    component = 5123 if J.max() > 255 else 5121
    ji = _append_accessor(gltf, J, component, "VEC4")
    wi = _append_accessor(gltf, W, 5126, "VEC4")
    primitive = gltf.meshes[mesh_index].primitives[primitive_index]
    primitive.attributes.JOINTS_0 = ji
    primitive.attributes.WEIGHTS_0 = wi
    return {"joints_accessor": ji, "weights_accessor": wi,
            "componentType": component, "weight_sum_residual_float64_input": residual}


def write_inverse_bind_matrices(gltf: GLTF2, skin_index: int,
                                G_bind: Sequence[np.ndarray]) -> dict:
    """Invert in float64, serialize each matrix in Fortran/column-major order."""
    skin = gltf.skins[skin_index]
    if len(G_bind) != len(skin.joints):
        _fail("ibm_skin_length", "G_bind count must equal skin.joints count")
    IBM = inverse_bind_matrices(G_bind)
    accessor = _append_accessor(gltf, IBM, 5126, "MAT4", target=None, column_major=True)
    skin.inverseBindMatrices = accessor
    # Measure the actual float32 values, not only their pre-serialisation ancestors.
    a = gltf.accessors[accessor]
    view = gltf.bufferViews[a.bufferView]
    start = (view.byteOffset or 0) + (a.byteOffset or 0)
    raw = gltf.binary_blob()[start:start + view.byteLength]
    stored = np.frombuffer(raw, dtype="<f4").reshape(len(IBM), 16)
    worst = 0.0
    for G, flat in zip(G_bind, stored):
        M = flat.reshape(4, 4, order="F").astype(np.float64)
        worst = max(worst, float(np.max(np.abs(G @ M - np.eye(4)))))
    if worst > 8.6e-7:
        _fail("ibm_float32_residual", "stored IBM identity residual exceeds 8.6e-7",
              residual=worst)
    return {"inverse_bind_accessor": accessor, "stored_identity_residual_max": worst}


def add_linear_trs_animation(
    gltf: GLTF2,
    name: str,
    node_local,
    node_indices: Sequence[int],
    *,
    fps: float = 60.0,
) -> dict:
    """Append LINEAR rotation+translation tracks at exact k/fps sample times.

    Local matrices are rigid TRS with unit scale.  Quaternion tracks are normalized and
    hemisphere-continuous independently for every node.  Both wrist and socket tracks
    are sampled from the same already-filtered asset, preserving the two-hand lock.
    """
    L = np.asarray(node_local, dtype=np.float64)
    T, N = len(L), len(node_indices)
    if L.shape != (T, N, 4, 4) or not T or not N or not np.isfinite(L).all():
        _fail("animation_matrix_shape", "node_local must be finite (T,N,4,4)")
    if len(set(node_indices)) != N or min(node_indices) < 0 or max(node_indices) >= len(gltf.nodes):
        _fail("animation_node_indices", "node_indices must be unique valid glTF nodes")
    if not np.isfinite(fps) or fps <= 0.0:
        _fail("animation_fps", "fps must be positive")
    if not np.allclose(L[:, :, 3, :], np.array([0.0, 0.0, 0.0, 1.0]), atol=1e-10, rtol=0.0):
        _fail("animation_not_affine", "local matrices have a non-affine final row")
    times = np.arange(T, dtype=np.float64) / float(fps)
    time_accessor = _append_accessor(gltf, times, 5126, "SCALAR", target=None, extrema=True)
    animation = Animation(name=name, channels=[], samplers=[])

    for column, node in enumerate(node_indices):
        matrices = L[:, column]
        translations = matrices[:, :3, 3]
        rotations = matrices[:, :3, :3]
        quats = hemisphere_continuous(Rotation.from_matrix(rotations).as_quat())
        for path, values, gltf_type in (("rotation", quats, "VEC4"),
                                        ("translation", translations, "VEC3")):
            output = _append_accessor(gltf, values, 5126, gltf_type, target=None)
            sampler_index = len(animation.samplers)
            animation.samplers.append(AnimationSampler(input=time_accessor, output=output,
                                                        interpolation="LINEAR"))
            animation.channels.append(AnimationChannel(
                sampler=sampler_index,
                target=AnimationChannelTarget(node=int(node), path=path)))
    gltf.animations.append(animation)
    dots = []
    for column in range(N):
        q = hemisphere_continuous(Rotation.from_matrix(L[:, column, :3, :3]).as_quat())
        dots.extend(float(q[k] @ q[k-1]) for k in range(1, T))
    return {"animation_index": len(gltf.animations)-1, "frames": T, "nodes": N,
            "channels": len(animation.channels), "fps": float(fps),
            "sequential_quaternion_dot_min": min(dots) if dots else None}


def save_baked_grasp_glb(
    input_path: str,
    output_path: str,
    *,
    mesh_index: int,
    primitive_index: int,
    skin_index: int,
    J0,
    W0,
    G_bind: Sequence[np.ndarray],
    node_local,
    node_indices: Sequence[int],
    animation_name: str = "Right_Pflug_Walk_60Hz",
) -> dict:
    """One-call binary GLB bake using pygltflib only (no renderer import)."""
    gltf = GLTF2.load_binary(input_path)
    receipt = {
        "weights": write_joint_weights(gltf, mesh_index, primitive_index, J0, W0),
        "ibm": write_inverse_bind_matrices(gltf, skin_index, G_bind),
        "animation": add_linear_trs_animation(gltf, animation_name, node_local, node_indices),
    }
    gltf.save_binary(output_path)
    return receipt
