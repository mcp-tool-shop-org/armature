"""Unit and CLI tests for armature_core.multimorph_mocap (Sprint 90 Multi-Morphology Mocap)."""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import cv2
import numpy as np
import pygltflib
import pytest
from armature_core import cli
from armature_core import multimorph_mocap as MM
from armature_core.errors import GATE_BY_ID, GateMultiMorphMocap
from conftest import REPO, TOOLS, assert_gate, load_ok_payload


# ---------------------------------------------------------------------------
# Procedural Synthetic Creature GLB Builders (Pure NumPy + pygltflib, Zero bpy)
# ---------------------------------------------------------------------------
class _MeshBuilder:
    def __init__(self) -> None:
        self.verts: list[np.ndarray] = []
        self.norms: list[np.ndarray] = []
        self.uvs: list[np.ndarray] = []
        self.faces: list[np.ndarray] = []
        self.n_v = 0

    def add_tube(
        self,
        centers: np.ndarray,
        radii_xy: np.ndarray,
        *,
        n_circ: int = 10,
        reverse_winding: bool = False,
        seam_split: bool = False,
    ) -> None:
        """Add a closed tubular mesh along ``centers`` (M, 3) with ``radii_xy`` (M, 2)."""
        m = len(centers)
        cols = n_circ + (1 if seam_split else 0)
        angles = np.linspace(0.0, 2.0 * math.pi, cols, endpoint=not seam_split)
        if seam_split:
            angles = np.linspace(0.0, 2.0 * math.pi, cols, endpoint=True)

        v_ring = np.zeros((m, cols, 3), dtype=np.float64)
        n_ring = np.zeros((m, cols, 3), dtype=np.float64)
        uv_ring = np.zeros((m, cols, 2), dtype=np.float64)
        up_hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)

        for i in range(m):
            tang = (centers[i + 1] - centers[i]) if i < m - 1 else (centers[i] - centers[i - 1])
            tn = float(np.linalg.norm(tang))
            t_u = np.array([0.0, 0.0, 1.0]) if tn < 1e-9 else (tang / tn)
            up = np.array([1.0, 0.0, 0.0]) if abs(float(np.dot(t_u, up_hint))) > 0.92 else up_hint
            b1 = np.cross(up, t_u)
            b1 /= max(float(np.linalg.norm(b1)), 1e-12)
            b2 = np.cross(t_u, b1)
            rx, ry = float(radii_xy[i, 0]), float(radii_xy[i, 1])
            for j, ang in enumerate(angles):
                ca, sa = math.cos(float(ang)), math.sin(float(ang))
                off = (rx * ca) * b1 + (ry * sa) * b2
                nrm = (ca / max(rx, 1e-4)) * b1 + (sa / max(ry, 1e-4)) * b2
                nrm /= max(float(np.linalg.norm(nrm)), 1e-12)
                if reverse_winding:
                    nrm = -nrm
                v_ring[i, j] = centers[i] + off
                n_ring[i, j] = nrm
                uv_ring[i, j] = [j / float(max(cols - 1, 1)), i / float(max(m - 1, 1))]

        base = self.n_v
        self.verts.append(v_ring.reshape(-1, 3))
        self.norms.append(n_ring.reshape(-1, 3))
        self.uvs.append(uv_ring.reshape(-1, 2))
        self.n_v += m * cols

        tris: list[list[int]] = []
        j_lim = cols - 1 if seam_split else cols
        for i in range(m - 1):
            for j in range(j_lim):
                jn = (j + 1) if seam_split else ((j + 1) % cols)
                a = base + i * cols + j
                b = base + i * cols + jn
                c = base + (i + 1) * cols + j
                d = base + (i + 1) * cols + jn
                if reverse_winding:
                    tris.append([a, d, b])
                    tris.append([a, c, d])
                else:
                    tris.append([a, b, d])
                    tris.append([a, d, c])
        self.faces.append(np.asarray(tris, dtype=np.int64))

    def save_glb(self, path: Path) -> Path:
        V = np.ascontiguousarray(np.vstack(self.verts), dtype="<f4")
        N = np.ascontiguousarray(np.vstack(self.norms), dtype="<f4")
        UV = np.ascontiguousarray(np.vstack(self.uvs), dtype="<f4")
        F = np.ascontiguousarray(np.vstack(self.faces).reshape(-1), dtype="<u4")

        blob = bytearray()

        def _add_bv(raw: bytes, target: int) -> int:
            while len(blob) % 4 != 0:
                blob.append(0)
            off = len(blob)
            blob.extend(raw)
            bvs.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw), target=target))
            return len(bvs) - 1

        bvs: list[pygltflib.BufferView] = []
        bv_v = _add_bv(V.tobytes(), 34962)
        bv_n = _add_bv(N.tobytes(), 34962)
        bv_uv = _add_bv(UV.tobytes(), 34962)
        bv_f = _add_bv(F.tobytes(), 34963)
        while len(blob) % 4 != 0:
            blob.append(0)

        gltf = pygltflib.GLTF2(
            scene=0,
            scenes=[pygltflib.Scene(nodes=[0])],
            nodes=[pygltflib.Node(name="RawCreature", mesh=0)],
            meshes=[
                pygltflib.Mesh(
                    name="RawCreatureMesh",
                    primitives=[
                        pygltflib.Primitive(
                            attributes=pygltflib.Attributes(POSITION=0, NORMAL=1, TEXCOORD_0=2),
                            indices=3,
                        )
                    ],
                )
            ],
            accessors=[
                pygltflib.Accessor(
                    bufferView=bv_v,
                    byteOffset=0,
                    componentType=pygltflib.FLOAT,
                    count=len(V),
                    type=pygltflib.VEC3,
                    min=[float(x) for x in V.min(axis=0)],
                    max=[float(x) for x in V.max(axis=0)],
                ),
                pygltflib.Accessor(
                    bufferView=bv_n,
                    byteOffset=0,
                    componentType=pygltflib.FLOAT,
                    count=len(N),
                    type=pygltflib.VEC3,
                ),
                pygltflib.Accessor(
                    bufferView=bv_uv,
                    byteOffset=0,
                    componentType=pygltflib.FLOAT,
                    count=len(UV),
                    type=pygltflib.VEC2,
                ),
                pygltflib.Accessor(
                    bufferView=bv_f,
                    byteOffset=0,
                    componentType=pygltflib.UNSIGNED_INT,
                    count=len(F),
                    type=pygltflib.SCALAR,
                ),
            ],
            bufferViews=bvs,
            buffers=[pygltflib.Buffer(byteLength=len(blob))],
        )
        gltf.set_binary_blob(bytes(blob))
        path.parent.mkdir(parents=True, exist_ok=True)
        gltf.save_binary(str(path))
        return path


def _write_synthetic_quadruped_glb(path: Path) -> Path:
    mb = _MeshBuilder()
    # Torso + neck/head (+Z, elevated to 0.88 m) + tail (-Z) with UV-seam split
    z_sp = np.linspace(-0.30, 0.30, 14)
    c_sp = np.column_stack([np.zeros_like(z_sp), np.full_like(z_sp, 0.65), z_sp])
    r_sp = np.column_stack([np.full_like(z_sp, 0.12), np.full_like(z_sp, 0.11)])
    mb.add_tube(c_sp, r_sp, n_circ=12, seam_split=True)

    t_hd = np.linspace(0.0, 1.0, 8)
    c_hd = np.column_stack([np.zeros_like(t_hd), 0.68 + 0.14 * t_hd, 0.28 + 0.24 * t_hd])
    r_hd = np.column_stack([0.08 - 0.02 * t_hd, 0.06 - 0.01 * t_hd])
    mb.add_tube(c_hd, r_hd, n_circ=10)

    t_tl = np.linspace(0.0, 1.0, 8)
    c_tl = np.column_stack([np.zeros_like(t_tl), 0.63 - 0.14 * t_tl, -0.28 - 0.34 * t_tl])
    r_tl = np.column_stack([0.045 - 0.02 * t_tl, 0.045 - 0.02 * t_tl])
    mb.add_tube(c_tl, r_tl, n_circ=8)

    # Detached small steel shoulder pauldron detail plate (tests multi-component bridge in geodesic graph)
    z_pl = np.linspace(0.14, 0.24, 4)
    c_pl = np.column_stack([np.full_like(z_pl, 0.135), np.full_like(z_pl, 0.64), z_pl])
    mb.add_tube(c_pl, np.full((4, 2), 0.015), n_circ=6)

    # Four grounded digitigrade legs with anatomical elbow/stifle/hock angles reaching y = 0.00 m
    for sx in (+1.0, -1.0):
        # Forelegs (shoulder -> caudal elbow -> grounded paw)
        c_fk = np.array(
            [[sx * 0.11, 0.52, +0.25], [sx * 0.11, 0.22, +0.02], [sx * 0.11, 0.00, +0.25]],
            dtype=np.float64,
        )
        t_f = np.linspace(0.0, 1.0, 14)
        c_f = np.column_stack([np.interp(t_f, [0.0, 0.52, 1.0], c_fk[:, ax]) for ax in range(3)])
        mb.add_tube(c_f, np.full((14, 2), 0.036), n_circ=8)
        # Hindlegs (hip -> cranial stifle -> caudal hock -> grounded paw)
        c_hk = np.array(
            [
                [sx * 0.11, 0.60, -0.22],
                [sx * 0.11, 0.35, -0.09],
                [sx * 0.11, 0.17, -0.32],
                [sx * 0.11, 0.00, -0.23],
            ],
            dtype=np.float64,
        )
        t_h = np.linspace(0.0, 1.0, 16)
        c_h = np.column_stack([np.interp(t_h, [0.0, 0.42, 0.72, 1.0], c_hk[:, ax]) for ax in range(3)])
        mb.add_tube(c_h, np.full((16, 2), 0.038), n_circ=8)
    return mb.save_glb(path)


def _write_synthetic_curved_serpent_glb(path: Path, *, with_ghost_island: bool = True) -> Path:
    mb = _MeshBuilder()
    s = np.linspace(0.0, 1.0, 96)
    # Open C/S-curve serpent: broad skull at s=0, sleek whip tail at s=1
    cx = 0.34 * np.sin(1.35 * math.pi * s)
    cz = 0.80 - 1.60 * s
    cy = np.full_like(s, 0.09)
    rx = np.where(s < 0.16, 0.095, 0.055 * (1.0 - 0.55 * s))
    ry = np.where(s < 0.16, 0.075, 0.050 * (1.0 - 0.50 * s))
    mb.add_tube(np.column_stack([cx, cy, cz]), np.column_stack([rx, ry]), n_circ=10, seam_split=True)

    if with_ghost_island:
        # Disconnected floating TRELLIS.2 back-projection debris island (2 * 3 * 6 = 36 triangles)
        g_z = np.linspace(-0.08, 0.08, 4)
        c_g = np.column_stack([np.full_like(g_z, 0.95), np.full_like(g_z, 0.65), g_z])
        mb.add_tube(c_g, np.full((4, 2), 0.03), n_circ=6)
    return mb.save_glb(path)


def _write_synthetic_winged_biped_glb(path: Path, *, include_wings: bool = True) -> Path:
    mb = _MeshBuilder()
    # Upright elliptical torso + neck + horned head up to Y = 1.85 m (dominant vertex component)
    y_tr = np.linspace(0.68, 1.85, 30)
    z_tr = np.interp(y_tr, [0.68, 1.25, 1.55, 1.85], [0.04, 0.07, 0.14, 0.16])
    rx_tr = np.interp(y_tr, [0.68, 1.25, 1.40, 1.85], [0.13, 0.15, 0.08, 0.10])
    ry_tr = np.interp(y_tr, [0.68, 1.25, 1.40, 1.85], [0.09, 0.10, 0.07, 0.08])
    mb.add_tube(
        np.column_stack([np.zeros_like(y_tr), y_tr, z_tr]),
        np.column_stack([rx_tr, ry_tr]),
        n_circ=16,
        seam_split=True,
    )

    # Double-walled 5-station posterior tail (outer skin + 5mm inner reversed-normal DC cavity wall!)
    t_tl = np.linspace(0.0, 1.0, 22)
    c_tl = np.column_stack([np.zeros_like(t_tl), 0.50 - 0.22 * t_tl, -0.10 - 0.95 * t_tl])
    r_outer = np.column_stack([0.055 - 0.020 * t_tl, 0.055 - 0.020 * t_tl])
    r_inner = np.maximum(r_outer - 0.005, 0.015)
    mb.add_tube(c_tl, r_outer, n_circ=10)
    mb.add_tube(c_tl, r_inner, n_circ=10, reverse_winding=True)

    for sx in (+1.0, -1.0):
        # Digitigrade hindlegs + grounded talons at Y = 0.00 m, Z ~ 0.00 m
        c_leg = np.array(
            [
                [sx * 0.14, 0.74, +0.04],
                [sx * 0.16, 0.52, +0.09],
                [sx * 0.17, 0.27, -0.06],
                [sx * 0.17, 0.14, -0.01],
                [sx * 0.17, 0.00, +0.02],
            ],
            dtype=np.float64,
        )
        t_dense = np.linspace(0.0, 1.0, 14)
        t_knots = np.linspace(0.0, 1.0, len(c_leg))
        c_leg_d = np.column_stack([np.interp(t_dense, t_knots, c_leg[:, ax]) for ax in range(3)])
        mb.add_tube(c_leg_d, np.full((14, 2), 0.055), n_circ=10)

        # Anterior clawed forearms
        c_arm = np.array(
            [
                [sx * 0.19, 1.22, +0.10],
                [sx * 0.31, 1.00, +0.12],
                [sx * 0.50, 0.72, +0.20],
            ],
            dtype=np.float64,
        )
        t_a = np.linspace(0.0, 1.0, 9)
        c_arm_d = np.column_stack([np.interp(t_a, [0.0, 0.5, 1.0], c_arm[:, ax]) for ax in range(3)])
        mb.add_tube(c_arm_d, np.full((9, 2), 0.045), n_circ=8)

        if include_wings:
            # 4-strut dorsal bat wings spanning X to +-1.00 m
            c_wing = np.array(
                [
                    [sx * 0.17, 1.24, -0.08],
                    [sx * 0.36, 1.63, -0.05],
                    [sx * 0.67, 1.35, -0.09],
                    [sx * 0.94, 1.16, -0.05],
                    [sx * 0.98, 0.80, -0.05],
                ],
                dtype=np.float64,
            )
            t_w = np.linspace(0.0, 1.0, 16)
            t_wk = np.linspace(0.0, 1.0, len(c_wing))
            c_wing_d = np.column_stack([np.interp(t_w, t_wk, c_wing[:, ax]) for ax in range(3)])
            mb.add_tube(c_wing_d, np.column_stack([np.full(16, 0.05), np.full(16, 0.08)]), n_circ=10)

    return mb.save_glb(path)


def _write_synthetic_creature_video(
    video_path: Path,
    morphology: str,
    *,
    n_frames: int = 36,
    fps: float = 16.0,
    blank_after: int | None = None,
) -> Path:
    W, H = 320, 240
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    vw = cv2.VideoWriter(str(video_path), fourcc, fps, (W, H))
    period = 12.0
    for f in range(n_frames):
        img = np.full((H, W, 3), 230, dtype=np.uint8)
        if blank_after is not None and f >= blank_after:
            vw.write(img)
            continue
        ph = 2.0 * math.pi * (f / period)
        if morphology == "quadruped":
            cv2.rectangle(img, (105, 95), (215, 138), (28, 30, 36), -1)
            spread = int(26 * math.sin(ph))
            cv2.line(img, (125, 135), (110 - spread, 195), (24, 26, 30), 10)
            cv2.line(img, (195, 135), (210 + spread, 195), (24, 26, 30), 10)
        elif morphology == "serpentine":
            xs = np.linspace(45, 275, 28)
            pts = []
            for xi in xs:
                u = (xi - 45.0) / 230.0
                yi = 120.0 + 24.0 * math.sin(2.0 * math.pi * 1.6 * u - ph)
                pts.append([int(xi), int(yi)])
            cv2.polylines(img, [np.array(pts, dtype=np.int32)], False, (26, 32, 28), 16)
        else:  # winged_beast
            span = int(85 + 32 * math.sin(ph))
            cv2.ellipse(img, (160, 88), (span, 24), 0, 0, 360, (30, 28, 34), -1)
            cv2.rectangle(img, (144, 88), (176, 155), (25, 25, 30), -1)
            leg_s = int(18 * math.cos(ph))
            cv2.line(img, (150, 155), (138 - leg_s, 200), (25, 25, 30), 9)
            cv2.line(img, (170, 155), (182 + leg_s, 200), (25, 25, 30), 9)
        vw.write(img)
    vw.release()
    return video_path


# ---------------------------------------------------------------------------
# 1. Binary CRC32 .pmbank Codec & Negative-Control Gate Tests
# ---------------------------------------------------------------------------
def test_multimorph_pmbank_codecs_roundtrip_presets_and_negative_gates(tmp_path: Path) -> None:
    assert GATE_BY_ID["MULTIMORPH_MOCAP"] is GateMultiMorphMocap

    # Pack & unpack all 3 morphologies + auto-detect magic via inspect_multimorph_pmbank
    q_blob = MM.pack_quadruped_pmbank(nominal_speed_mps=1.12, cycle_freq_hz=1.66, gait_id=1)
    assert len(q_blob) == MM.QUAD_BYTES == 1280
    q_unp = MM.unpack_quadruped_pmbank(q_blob)
    assert q_unp["morphology"] == "quadruped" and q_unp["gait_id"] == 1
    assert q_unp["limb_fourier"].shape == (240,)

    s_blob = MM.pack_serpent_pmbank(
        nominal_speed_mps=1.35,
        cycle_freq_hz=1.38,
        horiz_harmonics=np.array([[1.0, 0.80, 1.85, 0.0], [2.0, 0.07, 1.85, 0.4], [0.0, 0.0, 1.0, 0.0]]),
    )
    assert len(s_blob) == MM.SERP_BYTES == 1184
    s_unp = MM.unpack_serpent_pmbank(s_blob)
    assert s_unp["morphology"] == "serpentine" and s_unp["key_node_lut"].shape == (64, 4)

    s_custom_lut = MM.pack_serpent_pmbank(
        nominal_speed_mps=1.0,
        cycle_freq_hz=1.2,
        horiz_harmonics=np.zeros((3, 4), dtype=np.float32),
        key_node_lut=np.ones((64, 4), dtype=np.float32),
    )
    assert float(MM.unpack_serpent_pmbank(s_custom_lut)["key_node_lut"][0, 0]) == 1.0

    w_blob = MM.pack_winged_biped_pmbank(nominal_speed_mps=0.88, cycle_freq_hz=1.42, mode_flags=2)
    assert len(w_blob) == MM.WING_BYTES == 1408
    w_unp = MM.unpack_winged_biped_pmbank(w_blob)
    assert w_unp["morphology"] == "winged_beast" and w_unp["mode_flags"] == 2

    # All 9 canonical horde presets pack and auto-inspect cleanly
    expected_sizes = {
        "quadruped": 1280,
        "serpentine": 1184,
        "winged_beast": 1408,
    }
    for preset in MM.PRESET_NAMES:
        blob = MM.pack_preset_pmbank(preset)
        info = MM.inspect_multimorph_pmbank(blob)
        assert info["crc32_ok"] is True, f"{preset}: {info}"
        assert info["byte_len"] == expected_sizes[info["morphology"]], f"{preset}: {info}"

    # Negative Gate 1: bad magic (unpack + inspect)
    with pytest.raises(GateMultiMorphMocap) as exc_m1:
        MM.unpack_quadruped_pmbank(b"BADMAGIC" + b"\x00" * (1280 - 8))
    assert_gate(exc_m1.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_magic")

    with pytest.raises(GateMultiMorphMocap) as exc_m2:
        MM.inspect_multimorph_pmbank(b"BADMAGIC" + b"\x00" * 64)
    assert_gate(exc_m2.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_magic")

    # Negative Gate 2: bad byte length (_pack_with_crc + truncated unpack + <8B inspect)
    with pytest.raises(GateMultiMorphMocap) as exc_b0:
        MM._pack_with_crc(b"short", 1280, "QUADRUPED_PMBANK_v1")
    assert_gate(exc_b0.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_byte_len")

    with pytest.raises(GateMultiMorphMocap) as exc_b1:
        MM.unpack_serpent_pmbank(MM.SERP_MAGIC + b"\x00" * 24)
    assert_gate(exc_b1.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_byte_len")

    with pytest.raises(GateMultiMorphMocap) as exc_b2:
        MM.inspect_multimorph_pmbank(b"SHORT")
    assert_gate(exc_b2.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_byte_len")

    # Negative Gate 3: bad CRC32
    corrupted = bytearray(w_blob)
    corrupted[40] ^= 0x5A
    with pytest.raises(GateMultiMorphMocap) as exc_crc:
        MM.unpack_winged_biped_pmbank(bytes(corrupted))
    assert_gate(exc_crc.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_crc")

    # Negative Gate 4: bad schema_version (valid length, magic, and recomputed CRC32, schema=2)
    bad_schema = bytearray(q_blob[:-4])
    struct.pack_into("<H", bad_schema, 8, 2)
    new_crc = zlib.crc32(bytes(bad_schema)) & 0xFFFFFFFF
    bad_schema_blob = bytes(bad_schema) + struct.pack("<I", new_crc)
    with pytest.raises(GateMultiMorphMocap) as exc_sch:
        MM.unpack_quadruped_pmbank(bad_schema_blob)
    assert_gate(exc_sch.value, "MULTIMORPH_MOCAP", clause="multimorph_pmbank_schema")

    # Negative Gate 5: unknown preset, unknown morphology, missing file
    with pytest.raises(GateMultiMorphMocap) as exc_pre:
        MM.pack_preset_pmbank("hydra_teleport")
    assert_gate(exc_pre.value, "MULTIMORPH_MOCAP", clause="multimorph_unknown_preset")

    with pytest.raises(GateMultiMorphMocap) as exc_mor:
        MM.compile_multimorph_rig(tmp_path / "in.glb", tmp_path / "out.glb", "centaur")
    assert_gate(exc_mor.value, "MULTIMORPH_MOCAP", clause="multimorph_unknown_morphology")

    with pytest.raises(GateMultiMorphMocap) as exc_mis:
        MM.inspect_multimorph_pmbank(tmp_path / "missing.pmbank")
    assert_gate(exc_mis.value, "MULTIMORPH_MOCAP", clause="multimorph_input_missing")


# ---------------------------------------------------------------------------
# 2. Permissive Silhouette Video Tracker & Lock Gate Tests
# ---------------------------------------------------------------------------
def test_silhouette_video_tracker_all_three_morphologies_and_refusals(tmp_path: Path) -> None:
    for morph in ("quadruped", "serpentine", "winged_beast"):
        vid = _write_synthetic_creature_video(tmp_path / f"{morph}.avi", morph, n_frames=36, fps=16.0)
        rep = MM.track_creature_silhouette_kinematics(vid, morph)
        assert rep["morphology"] == morph, (morph, rep)
        assert rep["frames"] == 36, (morph, rep)
        assert rep["lock_ratio"] >= 0.95, (morph, rep)
        assert 0.40 <= rep["measured_freq_hz"] <= 3.50, (morph, rep)
        assert rep["cycles_observed"] >= 1, (morph, rep)
        if morph == "serpentine":
            assert rep["serpent_rel_amp"] > 0.01, (morph, rep)

    # Low silhouette lock (< 0.80) refuses with multimorph_tracking_lock_low
    low_lock_vid = _write_synthetic_creature_video(
        tmp_path / "low_lock.avi", "quadruped", n_frames=30, fps=16.0, blank_after=6
    )
    with pytest.raises(GateMultiMorphMocap) as exc_lock:
        MM.track_creature_silhouette_kinematics(low_lock_vid, "quadruped")
    assert_gate(exc_lock.value, "MULTIMORPH_MOCAP", clause="multimorph_tracking_lock_low")

    # Too-short (< 24 frames) and missing videos refuse with multimorph_video_unreadable
    short_vid = _write_synthetic_creature_video(
        tmp_path / "short.avi", "winged_beast", n_frames=10, fps=16.0
    )
    with pytest.raises(GateMultiMorphMocap) as exc_short:
        MM.track_creature_silhouette_kinematics(short_vid, "winged_beast")
    assert_gate(exc_short.value, "MULTIMORPH_MOCAP", clause="multimorph_video_unreadable")

    with pytest.raises(GateMultiMorphMocap) as exc_unopen:
        MM.track_creature_silhouette_kinematics(tmp_path / "no_such_video.avi", "serpentine")
    assert_gate(exc_unopen.value, "MULTIMORPH_MOCAP", clause="multimorph_video_unreadable")


# ---------------------------------------------------------------------------
# 3. End-to-End Geodesic Rig -> 60 Hz Multi-Clip Synthesis -> Deformed-Mesh Audit
# ---------------------------------------------------------------------------
def test_quadruped_compile_synthesize_and_audit_end_to_end(tmp_path: Path) -> None:
    raw_glb = _write_synthetic_quadruped_glb(tmp_path / "quad_raw.glb")
    rig_glb = tmp_path / "quad_rigged.glb"
    mocap_glb = tmp_path / "quad_mocap.glb"

    rig_info = MM.compile_quadruped_rig(raw_glb, rig_glb, target_height_m=0.88)
    assert rig_info["joint_count"] == 25
    assert rig_info["rest_bind_ibm_max_err"] < 1e-5

    pmbanks = {
        "Q01_walk": MM.pack_preset_pmbank("quadruped_walk"),
        "Q02_trot": MM.pack_preset_pmbank("quadruped_trot"),
        "Q03_sprint": MM.pack_preset_pmbank("quadruped_sprint"),
    }
    syn = MM.synthesize_quadruped_multiclip(rig_glb, pmbanks, mocap_glb, min_duration_s=1.5)
    for cname, diag in syn["clips"].items():
        assert diag["max_stance_paw_fk_err_mm"] == 0.0, (cname, diag)
        assert diag["max_interior_joint_deg"] <= 162.0, (cname, diag)
        assert diag["loop_seam_deg"] == 0.0, (cname, diag)

    audit = MM.audit_multiclip_deformed_mesh(mocap_glb, max_edge_stretch=8.0, min_floor_y=-0.08)
    assert audit["passed"] is True
    for cname, crep in audit["clips"].items():
        assert crep["max_tail_edge_stretch"] < 1.25, (cname, crep)

    # Interior limb over-extension negative gate
    with pytest.raises(GateMultiMorphMocap) as exc_ext:
        MM.synthesize_quadruped_multiclip(
            rig_glb,
            {"Q01_walk": pmbanks["Q01_walk"]},
            tmp_path / "over_ext.glb",
            min_duration_s=1.2,
            gate_max_interior_deg=95.0,
        )
    assert_gate(exc_ext.value, "MULTIMORPH_MOCAP", clause="multimorph_limb_overextension")


def test_serpent_ghost_island_prune_compile_synthesize_and_audit(tmp_path: Path) -> None:
    raw_glb = _write_synthetic_curved_serpent_glb(tmp_path / "serp_raw.glb", with_ghost_island=True)
    rig_glb = tmp_path / "serp_rigged.glb"
    mocap_glb = tmp_path / "serp_mocap.glb"

    rig_info = MM.compile_serpent_rig(raw_glb, rig_glb, n_spine=32, target_arc_len_m=3.60)
    assert rig_info["joint_count"] == 33
    assert rig_info["pruned_ghost_island_faces"] == 36
    assert rig_info["rest_bind_ibm_max_err"] < 1e-5
    assert rig_info["aspect_ratio_len_to_width"] > 10.0

    pmbanks = {
        "S01_slither": MM.pack_preset_pmbank("serpent_slither"),
        "S02_sidewind": MM.pack_preset_pmbank("serpent_sidewind"),
        "S03_strike": MM.pack_preset_pmbank("serpent_strike"),
    }
    syn = MM.synthesize_serpent_multiclip(rig_glb, pmbanks, mocap_glb, min_duration_s=1.5)
    for cname, diag in syn["clips"].items():
        assert diag["max_axial_torsion_deg"] == 0.0, (cname, diag)
        assert diag["loop_seam_deg"] == 0.0, (cname, diag)

    audit = MM.audit_multiclip_deformed_mesh(mocap_glb, max_edge_stretch=8.0, min_floor_y=-0.05)
    assert audit["passed"] is True
    for cname, crep in audit["clips"].items():
        assert crep["max_global_edge_stretch"] < 2.0, (cname, crep)
        assert crep["max_tail_edge_stretch"] < 1.25, (cname, crep)


def test_winged_biped_double_wall_dc_tail_compile_synthesize_audit_and_gates(tmp_path: Path) -> None:
    raw_glb = _write_synthetic_winged_biped_glb(tmp_path / "wing_raw.glb", include_wings=True)
    rig_glb = tmp_path / "wing_rigged.glb"
    mocap_glb = tmp_path / "wing_mocap.glb"

    rig_info = MM.compile_winged_biped_rig(raw_glb, rig_glb, target_height_m=1.85)
    assert rig_info["joint_count"] == 31
    assert rig_info["rest_bind_ibm_max_err"] < 1e-5
    assert rig_info["max_pivot_to_surface_m"] <= 0.14, rig_info

    pmbanks = {
        "WB01_stalk": MM.pack_preset_pmbank("winged_stalk"),
        "WB02_wair": MM.pack_preset_pmbank("winged_wair"),
        "WB03_hover": MM.pack_preset_pmbank("winged_hover"),
    }
    syn = MM.synthesize_winged_biped_multiclip(rig_glb, pmbanks, mocap_glb, min_duration_s=1.8)
    for cname, diag in syn["clips"].items():
        assert diag["max_stance_paw_fk_err_mm"] == 0.0, (cname, diag)
        assert diag["max_stance_talon_fk_err_mm"] == 0.0, (cname, diag)
        assert diag["max_interior_joint_deg"] <= 162.0, (cname, diag)

    audit = MM.audit_multiclip_deformed_mesh(mocap_glb, max_edge_stretch=8.0, min_floor_y=-0.08)
    assert audit["passed"] is True
    for cname, crep in audit["clips"].items():
        assert crep["max_tail_edge_stretch"] < 1.25, (cname, crep)

    # FACET-DOGFOOD-05 floating-pivot gate (> 0.14 m outside wingless mesh)
    wingless_glb = _write_synthetic_winged_biped_glb(tmp_path / "wingless.glb", include_wings=False)
    with pytest.raises(GateMultiMorphMocap) as exc_piv:
        MM.compile_winged_biped_rig(wingless_glb, tmp_path / "wingless_rig.glb")
    assert_gate(exc_piv.value, "MULTIMORPH_MOCAP", clause="multimorph_pivot_outside_surface")

    # Winged-biped hindlimb overextension gate
    with pytest.raises(GateMultiMorphMocap) as exc_wext:
        MM.synthesize_winged_biped_multiclip(
            rig_glb,
            {"WB01_stalk": pmbanks["WB01_stalk"]},
            tmp_path / "wb_over.glb",
            min_duration_s=1.5,
            gate_max_interior_deg=90.0,
        )
    assert_gate(exc_wext.value, "MULTIMORPH_MOCAP", clause="multimorph_limb_overextension")

    # Deformed-mesh auditor negative gates: unanimated GLB, edge-stretch exceeded, floor penetration
    with pytest.raises(GateMultiMorphMocap) as exc_inv:
        MM.audit_multiclip_deformed_mesh(raw_glb)
    assert_gate(exc_inv.value, "MULTIMORPH_MOCAP", clause="multimorph_invalid_rig_glb")

    with pytest.raises(GateMultiMorphMocap) as exc_str:
        MM.audit_multiclip_deformed_mesh(mocap_glb, max_edge_stretch=1.001, min_floor_y=-0.50)
    assert_gate(exc_str.value, "MULTIMORPH_MOCAP", clause="multimorph_deformed_edge_stretch")

    with pytest.raises(GateMultiMorphMocap) as exc_flr:
        MM.audit_multiclip_deformed_mesh(mocap_glb, max_edge_stretch=8.0, min_floor_y=0.50)
    assert_gate(exc_flr.value, "MULTIMORPH_MOCAP", clause="multimorph_floor_penetration")


# ---------------------------------------------------------------------------
# 4. Installed CLI `armature multimorph-mocap` End-to-End & Subprocess Tests
# ---------------------------------------------------------------------------
def test_cli_multimorph_mocap_modes_and_halts(tmp_path: Path, capsys) -> None:
    pmb_path = tmp_path / "q_walk.pmbank"

    # 1. --pack-preset
    rc = cli.main(["multimorph-mocap", "--pack-preset", "quadruped_walk", "--out", str(pmb_path)])
    out = capsys.readouterr().out
    assert rc == 0
    ok_pack = load_ok_payload(out, "MULTIMORPH_MOCAP_OK")
    assert ok_pack["byte_len"] == 1280 and pmb_path.is_file()

    # 2. --inspect-pmbank --json
    rc_ins = cli.main(["multimorph-mocap", "--inspect-pmbank", str(pmb_path), "--json"])
    assert rc_ins == 0
    doc_ins = json.loads(capsys.readouterr().out)
    assert doc_ins["morphology"] == "quadruped" and doc_ins["crc32_ok"] is True

    # 3. --rig-glb -> --synthesize -> --audit-glb -> --track-video
    raw_glb = _write_synthetic_curved_serpent_glb(tmp_path / "cli_serp.glb", with_ghost_island=False)
    rig_glb = tmp_path / "cli_serp_rig.glb"
    mocap_glb = tmp_path / "cli_serp_mocap.glb"
    serp_pmb = tmp_path / "s_slither.pmbank"
    assert cli.main(["multimorph-mocap", "--pack-preset", "serpent_slither", "--out", str(serp_pmb), "--json"]) == 0
    capsys.readouterr()

    rc_rig = cli.main([
        "multimorph-mocap",
        "--rig-glb", str(raw_glb),
        "--morphology", "serpentine",
        "--span-m", "3.40",
        "--out", str(rig_glb),
    ])
    assert rc_rig == 0
    assert load_ok_payload(capsys.readouterr().out, "MULTIMORPH_MOCAP_OK")["joint_count"] == 33

    rc_syn = cli.main([
        "multimorph-mocap",
        "--synthesize",
        "--morphology", "serpentine",
        "--glb", str(rig_glb),
        "--pmbank", f"slither={serp_pmb}",
        "--min-duration-s", "1.5",
        "--out", str(mocap_glb),
        "--json",
    ])
    assert rc_syn == 0
    doc_syn = json.loads(capsys.readouterr().out)
    assert "slither" in doc_syn["clips"]

    rc_aud = cli.main([
        "multimorph-mocap",
        "--audit-glb", str(mocap_glb),
        "--max-edge-stretch", "8.0",
        "--json",
    ])
    assert rc_aud == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True

    vid = _write_synthetic_creature_video(tmp_path / "cli_serp.avi", "serpentine", n_frames=32, fps=16.0)
    rc_trk = cli.main(["multimorph-mocap", "--track-video", str(vid), "--morphology", "serpentine", "--json"])
    assert rc_trk == 0
    assert json.loads(capsys.readouterr().out)["lock_ratio"] >= 0.90

    # 4. CLI argument validation refusal exits 2 with MULTIMORPH_MOCAP_HALT (clause multimorph_cli_args)
    rc_bad = cli.main(["multimorph-mocap", "--pack-preset", "quadruped_walk"])
    out_bad = capsys.readouterr().out
    assert rc_bad == 2
    assert "MULTIMORPH_MOCAP_HALT " in out_bad
    halt_bad = json.loads(out_bad.split("MULTIMORPH_MOCAP_HALT ", 1)[1])
    assert halt_bad["evidence"]["clause"] == "multimorph_cli_args", halt_bad
    assert "--out" in halt_bad["message"], halt_bad

    with pytest.raises(GateMultiMorphMocap) as exc_cli:
        MM.parse_pmbank_bindings(["missing_equals_sign"])
    assert_gate(exc_cli.value, "MULTIMORPH_MOCAP", clause="multimorph_cli_args")

    # 5. Real Python subprocess CLI entrypoint verification
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "armature_core.cli",
            "multimorph-mocap",
            "--inspect-pmbank",
            str(pmb_path),
        ],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert load_ok_payload(proc.stdout, "MULTIMORPH_MOCAP_OK")["byte_len"] == 1280
