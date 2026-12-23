"""Binary/accessor tests for the pure-pygltflib grasp writer."""

import numpy as np
from pygltflib import Asset, Attributes, GLTF2, Mesh, Node, Primitive, Skin
from scipy.spatial.transform import Rotation

from armature_core.grasp import anatomical_bone_frame, hemisphere_continuous
from armature_core.grasp_gltf import (
    add_linear_trs_animation,
    write_inverse_bind_matrices,
    write_joint_weights,
)


def _document():
    return GLTF2(
        asset=Asset(version="2.0"),
        nodes=[Node(name="root"), Node(name="hand_r")],
        meshes=[Mesh(primitives=[Primitive(attributes=Attributes())])],
        skins=[Skin(joints=[0, 1])],
        accessors=[], bufferViews=[], buffers=[], animations=[])


def test_glb_writer_preserves_matrix_layout_weights_and_hemisphere(tmp_path):
    doc = _document()
    J = np.array([[0, 1, 0, 0], [1, 0, 0, 0]], dtype=np.uint16)
    W = np.array([[.5, .5, 0, 0], [1, 0, 0, 0]], dtype=np.float32)
    wr = write_joint_weights(doc, 0, 0, J, W)
    assert wr["componentType"] == 5121
    G = [anatomical_bone_frame([0, 1, 0], [0, .8, 0], [1, 0, 0]),
         anatomical_bone_frame([0, .8, 0], [0, .6, 0], [1, 0, 0])]
    ir = write_inverse_bind_matrices(doc, 0, G)
    assert ir["stored_identity_residual_max"] < 1e-7

    local = np.repeat(np.repeat(np.eye(4)[None, None], 4, axis=0), 2, axis=1)
    local[:, 0, :3, :3] = Rotation.from_rotvec(
        np.array([[0, 0, 0], [0, 0, 1.], [0, 0, 2.], [0, 0, 3.]])).as_matrix()
    local[:, 1, :3, 3] = [0, -.1, 0]
    ar = add_linear_trs_animation(doc, "walk", local, [0, 1])
    assert ar["channels"] == 4
    assert ar["sequential_quaternion_dot_min"] >= 0
    path = tmp_path / "grasp.glb"
    doc.save_binary(str(path))
    loaded = GLTF2.load_binary(str(path))
    assert loaded.animations[0].samplers[0].interpolation == "LINEAR"
    assert loaded.meshes[0].primitives[0].attributes.WEIGHTS_0 == wr["weights_accessor"]
    # The first IBM is explicitly column-major in the BIN payload.
    ai = loaded.skins[0].inverseBindMatrices
    acc = loaded.accessors[ai]
    view = loaded.bufferViews[acc.bufferView]
    raw = loaded.binary_blob()[view.byteOffset:view.byteOffset+view.byteLength]
    flat = np.frombuffer(raw, dtype="<f4")[:16]
    assert np.max(np.abs(flat.reshape(4, 4, order="F") @ G[0] - np.eye(4))) < 1e-7


def test_hemisphere_flip_is_per_track_not_a_global_sign():
    q = np.array([[0., 0., 0., 1.], [0., 0., 1., 0.]])
    out = hemisphere_continuous(q)
    assert out[0] @ out[1] >= 0
    assert np.allclose(np.abs(out), np.abs(q))
