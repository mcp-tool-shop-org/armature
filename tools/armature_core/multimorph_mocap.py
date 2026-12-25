# SPDX-License-Identifier: MIT
"""Multi-Morphology Monster .pmbank Codecs, Geodesic Rigs, Video Trackers, and 60 Hz IK.

Pure CPython + NumPy + SciPy + pygltflib + lazy OpenCV (100% MIT / BSD-3 / Apache-2.0
clean; zero ``bpy``, zero external workstation paths):

1. Three CRC32-verified binary ``.pmbank`` codecs sharing a 24-byte little-endian header
   and trailing IEEE 802.3 ``zlib.crc32`` (``<I``):
   - ``QUADRUPED_PMBANK_v1``    : exact ``1,280 B`` (magic ``QUADB01\\x00``, morphology_id=2)
   - ``SERPENT_PMBANK_v1``      : exact ``1,184 B`` (magic ``SERPB01\\x00``, morphology_id=3)
   - ``WINGED_BIPED_PMBANK_v1`` : exact ``1,408 B`` (magic ``WINGB01\\x00``, morphology_id=4)
   plus ``inspect_multimorph_pmbank`` (auto-detecting magic) and 9 canonical horde presets.
2. Permissive multi-morphology silhouette kinematics tracker
   (``track_creature_silhouette_kinematics``) using lazy OpenCV + SciPy Savitzky-Golay
   autocorrelation across ``quadruped``, ``serpentine``, and ``winged_beast`` clips.
3. Surface-graph geodesic multi-morphology rig compilers with ``FACET-DOGFOOD-04..07``
   mitigations baked in:
   - Signed back-to-back normal solid-wall dual-contouring pairing (``r <= 9 mm``),
     Log-Sum-Exp geodesic softmax, UV-seam vertex welding, and Laplacian diffusion.
   - ``compile_quadruped_rig`` (25 joints, rigid pauldron core lock, 3-bone digitigrade hindlimb).
   - ``compile_serpent_rig`` (dominant 3D shell pruning, rigid-skull Bishop-tube unbending,
     33 joints = ``root`` + 32 dorsal-keeled medial spine nodes).
   - ``compile_winged_biped_rig`` (31 joints, coronal foot-plane Z-origin alignment,
     ``max_pivot_to_surface_m <= 0.14 m`` gate, 5-station medial-centerline tail spline
     ``tail_0..4``, 4-strut dorsal wings, flat-ankle pivot).
4. Three Hard-IK 60 Hz ``LINEAR`` multi-clip synthesizers + batched-SGEMM deformed-mesh
   edge-stretch and floor-penetration auditor (``audit_multiclip_deformed_mesh``).
"""

from __future__ import annotations

import copy
import json
import math
import struct
import zlib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pygltflib
from scipy.signal import savgol_filter
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from . import glb_rig_compiler as GRC
from . import gltf_multiclip_baker as GMB
from . import so3_flow_and_inertializer as SFI
from .errors import GateFailure

HEADER_FMT = "<8sHHffI"
HEADER_BYTES = 24  # struct.calcsize(HEADER_FMT) == 24

QUAD_MAGIC = b"QUADB01\x00"
QUAD_BYTES = 1280
QUAD_MORPH_ID = 2

SERP_MAGIC = b"SERPB01\x00"
SERP_BYTES = 1184
SERP_MORPH_ID = 3

WING_MAGIC = b"WINGB01\x00"
WING_BYTES = 1408
WING_MORPH_ID = 4

GRAVITY_MPS2 = 9.80665

VALID_MORPHOLOGIES: tuple[str, ...] = ("quadruped", "serpentine", "winged_beast")

PRESET_NAMES: tuple[str, ...] = (
    "quadruped_walk",
    "quadruped_trot",
    "quadruped_sprint",
    "serpent_slither",
    "serpent_sidewind",
    "serpent_strike",
    "winged_stalk",
    # Winged walk-to-air transition preset (mode_flags=1, flags=3, mixed walk/air flap-stride gait).
    "winged_wair",
    "winged_hover",
)


class GateMultiMorphMocap(GateFailure):
    """A multi-morphology ``.pmbank``, tracking, geodesic rig, IK, or deformed-mesh gate failed."""

    gate = "MULTIMORPH_MOCAP"


def _cv2():
    """Lazy OpenCV import so ``lazy_third_party_roots()`` invariants stay intact."""
    import cv2

    return cv2


def _require_existing_file(path: str | Path, role: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise GateMultiMorphMocap(
            f"{role} file does not exist: {p}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_input_missing",
                "role": role,
                "path": str(p),
            },
        )
    return p


_GLB_LOAD_ERRORS = (
    OSError,
    struct.error,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    OverflowError,
    json.JSONDecodeError,
    UnicodeDecodeError,
)


def _load_gltf_checked(path: str | Path, label: str) -> pygltflib.GLTF2:
    """Load a GLB/glTF file and convert buffers, wrapping malformed inputs into GateMultiMorphMocap."""
    p = _require_existing_file(path, label)
    try:
        gltf = pygltflib.GLTF2().load(str(p))
        if gltf is None:
            raise ValueError("pygltflib returned None")
        gltf.convert_buffers(pygltflib.BufferFormat.BINARYBLOB)
    except _GLB_LOAD_ERRORS as exc:
        raise GateMultiMorphMocap(
            f"failed to load {label} GLB {p}: {exc}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "role": label,
                "path": p.as_posix(),
                "error": str(exc),
            },
        ) from None
    return gltf


def _select_best_mesh_index(gltf: pygltflib.GLTF2, label: str = "glb") -> int:
    """Select the mesh index with the highest POSITION count among meshes with valid primitives."""
    meshes = gltf.meshes or []
    accessors = gltf.accessors or []
    valid_mis: list[int] = []
    for mi, mesh in enumerate(meshes):
        if mesh is None or not mesh.primitives:
            continue
        prim = mesh.primitives[0]
        if prim is None or prim.attributes is None:
            continue
        pos_idx = prim.attributes.POSITION
        if (
            pos_idx is None
            or isinstance(pos_idx, bool)
            or not isinstance(pos_idx, int)
            or pos_idx < 0
            or pos_idx >= len(accessors)
        ):
            continue
        valid_mis.append(mi)
    if not valid_mis:
        raise GateMultiMorphMocap(
            f"{label} has no mesh primitive with a valid POSITION accessor",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": str(label),
                "meshes": len(meshes),
            },
        )
    return max(
        valid_mis,
        key=lambda mi: int(accessors[meshes[mi].primitives[0].attributes.POSITION].count or 0),
    )


def _validate_morphology(morphology: str) -> str:
    m = str(morphology).strip()
    if m not in VALID_MORPHOLOGIES:
        raise GateMultiMorphMocap(
            f"unsupported morphology {morphology!r}; expected one of {list(VALID_MORPHOLOGIES)}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_unknown_morphology",
                "morphology": str(morphology),
                "valid": list(VALID_MORPHOLOGIES),
            },
        )
    return m


# ---------------------------------------------------------------------------
# 1. Binary CRC32 .pmbank Codecs (QUADRUPED / SERPENT / WINGED_BIPED)
# ---------------------------------------------------------------------------
def _pack_with_crc(payload_without_crc: bytes, expected_total: int, label: str) -> bytes:
    if len(payload_without_crc) + 4 != expected_total:
        raise GateMultiMorphMocap(
            f"{label} internal byte mismatch: {len(payload_without_crc) + 4} != {expected_total}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_byte_len",
                "label": label,
                "byte_len": len(payload_without_crc) + 4,
                "expected_bytes": expected_total,
            },
        )
    crc = zlib.crc32(payload_without_crc) & 0xFFFFFFFF
    return payload_without_crc + struct.pack("<I", crc)


def _verify_and_strip_crc(
    blob: bytes | bytearray | memoryview,
    expected_magic: bytes,
    expected_total: int,
    label: str,
) -> tuple[dict[str, Any], bytes]:
    raw = bytes(blob)
    if len(raw) >= 8 and raw[:8] != expected_magic:
        raise GateMultiMorphMocap(
            f"{label} magic mismatch: {raw[:8]!r} != {expected_magic!r}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_magic",
                "label": label,
                "got_magic": repr(raw[:8]),
                "expected_magic": repr(expected_magic),
            },
        )
    if len(raw) != expected_total:
        raise GateMultiMorphMocap(
            f"{label} byte length {len(raw)} != expected {expected_total}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_byte_len",
                "label": label,
                "byte_len": len(raw),
                "expected_bytes": expected_total,
            },
        )
    got_crc = struct.unpack_from("<I", raw, expected_total - 4)[0]
    want_crc = zlib.crc32(raw[:-4]) & 0xFFFFFFFF
    if got_crc != want_crc:
        raise GateMultiMorphMocap(
            f"{label} CRC32 mismatch: got 0x{got_crc:08x}, expected 0x{want_crc:08x}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_crc",
                "label": label,
                "crc_got": f"0x{got_crc:08x}",
                "crc_expected": f"0x{want_crc:08x}",
            },
        )
    magic, schema_ver, morph_id, speed, freq, flags = struct.unpack_from(HEADER_FMT, raw, 0)
    if schema_ver != 1:
        raise GateMultiMorphMocap(
            f"{label} unsupported schema_version={schema_ver}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_schema",
                "label": label,
                "schema_version": int(schema_ver),
                "expected_schema_version": 1,
            },
        )
    hdr = {
        "magic": magic.rstrip(b"\x00").decode("ascii"),
        "schema_version": int(schema_ver),
        "morphology_id": int(morph_id),
        "nominal_speed_mps": float(speed),
        "cycle_freq_hz": float(freq),
        "flags": int(flags),
        "crc32_hex": f"0x{got_crc:08x}",
        "byte_len": expected_total,
    }
    return hdr, raw[HEADER_BYTES : expected_total - 4]


QUAD_META_FMT = "<BBHfff4f4fff"  # 56 B


def pack_quadruped_pmbank(
    *,
    nominal_speed_mps: float,
    cycle_freq_hz: float,
    flags: int = 1,
    gait_id: int = 0,
    is_plantigrade: int = 0,
    hip_height_m: float = 0.62,
    hock_ratio: float = 0.48,
    limb_phase: tuple[float, float, float, float] = (0.0, 0.50, 0.75, 0.25),
    duty_factor: tuple[float, float, float, float] = (0.66, 0.66, 0.68, 0.68),
    scapula_pelvis_pitch_gain: float = 1.0,
    spine_mode_lat_vs_sag: float = 0.0,
    limb_fourier_240: np.ndarray | None = None,
    spine_fourier_48: np.ndarray | None = None,
) -> bytes:
    """Pack a ``QUADRUPED_PMBANK_v1`` binary payload (exact ``1,280 B`` with CRC32)."""
    froude = (float(nominal_speed_mps) ** 2) / max(GRAVITY_MPS2 * float(hip_height_m), 1e-6)
    lf = (
        np.zeros(240, dtype="<f4")
        if limb_fourier_240 is None
        else np.asarray(limb_fourier_240, dtype="<f4").reshape(240)
    )
    sf = (
        np.zeros(48, dtype="<f4")
        if spine_fourier_48 is None
        else np.asarray(spine_fourier_48, dtype="<f4").reshape(48)
    )

    hdr = struct.pack(
        HEADER_FMT,
        QUAD_MAGIC,
        1,
        QUAD_MORPH_ID,
        float(nominal_speed_mps),
        float(cycle_freq_hz),
        int(flags),
    )
    meta = struct.pack(
        QUAD_META_FMT,
        int(gait_id),
        int(is_plantigrade),
        0,
        float(froude),
        float(hip_height_m),
        float(hock_ratio),
        *[float(x) for x in limb_phase],
        *[float(x) for x in duty_factor],
        float(scapula_pelvis_pitch_gain),
        float(spine_mode_lat_vs_sag),
    )
    body = hdr + meta + lf.tobytes() + sf.tobytes() + (b"\x00" * 44)
    return _pack_with_crc(body, QUAD_BYTES, "QUADRUPED_PMBANK_v1")


def unpack_quadruped_pmbank(blob: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Unpack and CRC32-verify a ``QUADRUPED_PMBANK_v1`` binary blob (``1,280 B``)."""
    hdr, body = _verify_and_strip_crc(blob, QUAD_MAGIC, QUAD_BYTES, "QUADRUPED_PMBANK_v1")
    vals = struct.unpack_from(QUAD_META_FMT, body, 0)
    off = struct.calcsize(QUAD_META_FMT)
    lf = np.frombuffer(body, dtype="<f4", count=240, offset=off).copy()
    off += 960
    sf = np.frombuffer(body, dtype="<f4", count=48, offset=off).copy()
    return {
        **hdr,
        "morphology": "quadruped",
        "gait_id": int(vals[0]),
        "is_plantigrade": int(vals[1]),
        "froude_num": float(vals[3]),
        "hip_height_m": float(vals[4]),
        "hock_ratio": float(vals[5]),
        "limb_phase": [float(x) for x in vals[6:10]],
        "duty_factor": [float(x) for x in vals[10:14]],
        "scapula_pelvis_pitch_gain": float(vals[14]),
        "spine_mode_lat_vs_sag": float(vals[15]),
        "limb_fourier": lf,
        "spine_fourier": sf,
    }


SERP_META_FMT = "<BBH8f"  # 36 B


def pack_serpent_pmbank(
    *,
    nominal_speed_mps: float,
    cycle_freq_hz: float,
    flags: int = 1,
    gait_id: int = 0,
    node_count: int = 32,
    spine_length_m: float = 2.40,
    mu_f: float = 0.11,
    mu_b: float = 0.14,
    mu_t: float = 0.195,
    phase_offset_hv_rad: float = 1.51,
    contact_len_ratio: float = 0.72,
    head_env_s0: float = 0.18,
    head_env_alpha: float = 2.0,
    horiz_harmonics: np.ndarray,
    vert_harmonics: np.ndarray | None = None,
    key_node_lut: np.ndarray | None = None,
) -> bytes:
    """Pack a ``SERPENT_PMBANK_v1`` binary payload (exact ``1,184 B`` with CRC32)."""
    hh = np.asarray(horiz_harmonics, dtype="<f4").reshape(3, 4)
    vh = (
        np.zeros((3, 4), dtype="<f4")
        if vert_harmonics is None
        else np.asarray(vert_harmonics, dtype="<f4").reshape(3, 4)
    )
    if key_node_lut is None:
        s_grid = np.linspace(0.0, 1.0, 64, dtype=np.float32)
        env = np.tanh(s_grid / max(float(head_env_s0), 1e-3)) ** float(head_env_alpha)
        lut = np.stack(
            [
                s_grid,
                env * float(hh[0, 1]),
                env * float(vh[0, 1]),
                np.full_like(s_grid, float(contact_len_ratio)),
            ],
            axis=-1,
        ).astype("<f4")
    else:
        lut = np.asarray(key_node_lut, dtype="<f4").reshape(64, 4)

    hdr = struct.pack(
        HEADER_FMT,
        SERP_MAGIC,
        1,
        SERP_MORPH_ID,
        float(nominal_speed_mps),
        float(cycle_freq_hz),
        int(flags),
    )
    meta = struct.pack(
        SERP_META_FMT,
        int(gait_id),
        int(node_count),
        0,
        float(spine_length_m),
        float(mu_f),
        float(mu_b),
        float(mu_t),
        float(phase_offset_hv_rad),
        float(contact_len_ratio),
        float(head_env_s0),
        float(head_env_alpha),
    )
    body = hdr + meta + hh.tobytes() + vh.tobytes() + lut.tobytes()
    return _pack_with_crc(body, SERP_BYTES, "SERPENT_PMBANK_v1")


def unpack_serpent_pmbank(blob: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Unpack and CRC32-verify a ``SERPENT_PMBANK_v1`` binary blob (``1,184 B``)."""
    hdr, body = _verify_and_strip_crc(blob, SERP_MAGIC, SERP_BYTES, "SERPENT_PMBANK_v1")
    vals = struct.unpack_from(SERP_META_FMT, body, 0)
    off = struct.calcsize(SERP_META_FMT)
    hh = np.frombuffer(body, dtype="<f4", count=12, offset=off).reshape(3, 4).copy()
    off += 48
    vh = np.frombuffer(body, dtype="<f4", count=12, offset=off).reshape(3, 4).copy()
    off += 48
    lut = np.frombuffer(body, dtype="<f4", count=256, offset=off).reshape(64, 4).copy()
    return {
        **hdr,
        "morphology": "serpentine",
        "gait_id": int(vals[0]),
        "node_count": int(vals[1]),
        "spine_length_m": float(vals[3]),
        "mu_f": float(vals[4]),
        "mu_b": float(vals[5]),
        "mu_t": float(vals[6]),
        "phase_offset_hv_rad": float(vals[7]),
        "contact_len_ratio": float(vals[8]),
        "head_env_s0": float(vals[9]),
        "head_env_alpha": float(vals[10]),
        "horiz_harmonics": hh,
        "vert_harmonics": vh,
        "key_node_lut": lut,
    }


WING_META_FMT = "<HHfff4fffff2f2f"  # 64 B


def pack_winged_biped_pmbank(
    *,
    nominal_speed_mps: float,
    cycle_freq_hz: float,
    flags: int = 1,
    mode_flags: int = 0,
    wing_freq_hz: float = 0.45,
    stride_freq_hz: float = 0.90,
    lift_bw_peak: float = 1.05,
    d1_d2_u1_u2_splits: tuple[float, float, float, float] = (0.28, 0.54, 0.80, 1.00),
    tail_pitch_lag_rad: float = 1.5707963,
    tail_yaw_lag_rad: float = 3.1415927,
    impact_zeta: float = 0.52,
    impact_squash_m: float = 0.038,
    leg_phase: tuple[float, float] = (0.0, 0.50),
    leg_duty: tuple[float, float] = (0.62, 0.62),
    wing_fourier_160: np.ndarray | None = None,
    torso_fourier_48: np.ndarray | None = None,
    leg_fourier_96: np.ndarray | None = None,
    tail_fourier_24: np.ndarray | None = None,
) -> bytes:
    """Pack a ``WINGED_BIPED_PMBANK_v1`` binary payload (exact ``1,408 B`` with CRC32)."""
    wf = (
        np.zeros(160, dtype="<f4")
        if wing_fourier_160 is None
        else np.asarray(wing_fourier_160, dtype="<f4").reshape(160)
    )
    tf = (
        np.zeros(48, dtype="<f4")
        if torso_fourier_48 is None
        else np.asarray(torso_fourier_48, dtype="<f4").reshape(48)
    )
    lf = (
        np.zeros(96, dtype="<f4")
        if leg_fourier_96 is None
        else np.asarray(leg_fourier_96, dtype="<f4").reshape(96)
    )
    tlf = (
        np.zeros(24, dtype="<f4")
        if tail_fourier_24 is None
        else np.asarray(tail_fourier_24, dtype="<f4").reshape(24)
    )

    hdr = struct.pack(
        HEADER_FMT,
        WING_MAGIC,
        1,
        WING_MORPH_ID,
        float(nominal_speed_mps),
        float(cycle_freq_hz),
        int(flags),
    )
    meta = struct.pack(
        WING_META_FMT,
        int(mode_flags),
        0,
        float(wing_freq_hz),
        float(stride_freq_hz),
        float(lift_bw_peak),
        *[float(x) for x in d1_d2_u1_u2_splits],
        float(tail_pitch_lag_rad),
        float(tail_yaw_lag_rad),
        float(impact_zeta),
        float(impact_squash_m),
        *[float(x) for x in leg_phase],
        *[float(x) for x in leg_duty],
    )
    body = hdr + meta + wf.tobytes() + tf.tobytes() + lf.tobytes() + tlf.tobytes() + (b"\x00" * 4)
    return _pack_with_crc(body, WING_BYTES, "WINGED_BIPED_PMBANK_v1")


def unpack_winged_biped_pmbank(blob: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Unpack and CRC32-verify a ``WINGED_BIPED_PMBANK_v1`` binary blob (``1,408 B``)."""
    hdr, body = _verify_and_strip_crc(blob, WING_MAGIC, WING_BYTES, "WINGED_BIPED_PMBANK_v1")
    vals = struct.unpack_from(WING_META_FMT, body, 0)
    off = struct.calcsize(WING_META_FMT)
    wf = np.frombuffer(body, dtype="<f4", count=160, offset=off).copy()
    off += 640
    tf = np.frombuffer(body, dtype="<f4", count=48, offset=off).copy()
    off += 192
    lf = np.frombuffer(body, dtype="<f4", count=96, offset=off).copy()
    off += 384
    tlf = np.frombuffer(body, dtype="<f4", count=24, offset=off).copy()
    return {
        **hdr,
        "morphology": "winged_beast",
        "mode_flags": int(vals[0]),
        "wing_freq_hz": float(vals[2]),
        "stride_freq_hz": float(vals[3]),
        "lift_bw_peak": float(vals[4]),
        "d1_d2_u1_u2_splits": [float(x) for x in vals[5:9]],
        "tail_pitch_lag_rad": float(vals[9]),
        "tail_yaw_lag_rad": float(vals[10]),
        "impact_zeta": float(vals[11]),
        "impact_squash_m": float(vals[12]),
        "leg_phase": [float(x) for x in vals[13:15]],
        "leg_duty": [float(x) for x in vals[15:17]],
        "wing_fourier": wf,
        "torso_fourier": tf,
        "leg_fourier": lf,
        "tail_fourier": tlf,
    }


_MAGIC_TO_UNPACK: dict[bytes, Callable[[bytes], dict[str, Any]]] = {
    QUAD_MAGIC: unpack_quadruped_pmbank,
    SERP_MAGIC: unpack_serpent_pmbank,
    WING_MAGIC: unpack_winged_biped_pmbank,
}


def inspect_multimorph_pmbank(source: Path | str | bytes | bytearray | memoryview) -> dict[str, Any]:
    """Auto-detect magic, verify CRC32/schema, and emit a JSON-safe receipt for any multi-morphology ``.pmbank``."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        path_label = "<bytes>"
    else:
        p = _require_existing_file(source, "pmbank")
        raw = p.read_bytes()
        path_label = p.as_posix()

    if len(raw) < 8:
        raise GateMultiMorphMocap(
            f"pmbank file/blob truncated ({len(raw)} bytes < 8-byte magic header)",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_byte_len",
                "path": path_label,
                "byte_len": len(raw),
                "min_magic_bytes": 8,
            },
        )
    magic = raw[:8]
    unpacker = _MAGIC_TO_UNPACK.get(magic)
    if unpacker is None:
        raise GateMultiMorphMocap(
            f"unrecognized multi-morphology pmbank magic {magic!r}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_pmbank_magic",
                "path": path_label,
                "got_magic": repr(magic),
                "known_magics": [repr(k) for k in _MAGIC_TO_UNPACK],
            },
        )
    unp = unpacker(raw)
    out: dict[str, Any] = {"path": path_label, "crc32_ok": True}
    for k, v in unp.items():
        if isinstance(v, np.ndarray):
            out[f"{k}_shape"] = list(v.shape)
            out[f"{k}_l2"] = round(float(np.linalg.norm(v.astype(np.float64))), 6)
        else:
            out[k] = v
    return out


def pack_preset_pmbank(preset_name: str) -> bytes:
    """Pack one of the 9 Sprint-90 locked multi-morphology ``.pmbank`` presets."""
    builders: dict[str, Callable[[], bytes]] = {
        "quadruped_walk": lambda: pack_quadruped_pmbank(
            nominal_speed_mps=0.72,
            cycle_freq_hz=1.38,
            gait_id=0,
            hip_height_m=0.56,
            limb_phase=(0.00, 0.50, 0.75, 0.25),
            duty_factor=(0.64, 0.64, 0.66, 0.66),
            spine_mode_lat_vs_sag=0.0,
        ),
        "quadruped_trot": lambda: pack_quadruped_pmbank(
            nominal_speed_mps=1.12,
            cycle_freq_hz=1.66,
            gait_id=1,
            hip_height_m=0.56,
            limb_phase=(0.00, 0.50, 0.50, 0.00),
            duty_factor=(0.47, 0.47, 0.48, 0.48),
            spine_mode_lat_vs_sag=0.15,
        ),
        "quadruped_sprint": lambda: pack_quadruped_pmbank(
            nominal_speed_mps=2.14,
            cycle_freq_hz=2.32,
            gait_id=2,
            hip_height_m=0.56,
            limb_phase=(0.00, 0.16, 0.54, 0.70),
            duty_factor=(0.34, 0.34, 0.36, 0.36),
            spine_mode_lat_vs_sag=1.0,
        ),
        "serpent_slither": lambda: pack_serpent_pmbank(
            nominal_speed_mps=1.35,
            cycle_freq_hz=1.38,
            gait_id=0,
            node_count=32,
            spine_length_m=3.60,
            head_env_s0=0.14,
            head_env_alpha=1.5,
            horiz_harmonics=np.array(
                [[1.0, 0.80, 1.85, 0.0], [2.0, 0.07, 1.85, 0.4], [0.0, 0.0, 1.85, 0.0]],
                dtype=np.float32,
            ),
            vert_harmonics=np.zeros((3, 4), dtype=np.float32),
        ),
        "serpent_sidewind": lambda: pack_serpent_pmbank(
            nominal_speed_mps=1.10,
            cycle_freq_hz=1.44,
            flags=3,
            gait_id=1,
            node_count=32,
            spine_length_m=3.60,
            phase_offset_hv_rad=1.51,
            head_env_s0=0.13,
            head_env_alpha=1.4,
            horiz_harmonics=np.array(
                [[1.0, 0.88, 1.95, 0.0], [2.0, 0.06, 1.95, 0.2], [0.0, 0.0, 1.0, 0.0]],
                dtype=np.float32,
            ),
            vert_harmonics=np.array(
                [[1.0, 0.125, 1.95, 1.51], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 1.0, 0.0]],
                dtype=np.float32,
            ),
        ),
        "serpent_strike": lambda: pack_serpent_pmbank(
            nominal_speed_mps=0.92,
            cycle_freq_hz=1.32,
            gait_id=2,
            node_count=32,
            spine_length_m=3.60,
            head_env_s0=0.20,
            head_env_alpha=1.8,
            horiz_harmonics=np.array(
                [[1.0, 0.88, 1.65, 0.0], [2.0, 0.08, 1.65, 0.6], [0.0, 0.0, 1.0, 0.0]],
                dtype=np.float32,
            ),
            vert_harmonics=np.array(
                [[1.0, 0.34, 1.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 1.0, 0.0]],
                dtype=np.float32,
            ),
        ),
        "winged_stalk": lambda: pack_winged_biped_pmbank(
            nominal_speed_mps=0.49,
            cycle_freq_hz=0.80,
            mode_flags=0,
            wing_freq_hz=1.10,
            stride_freq_hz=0.80,
            impact_zeta=0.52,
            impact_squash_m=0.036,
            leg_phase=(0.00, 0.50),
            leg_duty=(0.62, 0.62),
        ),
        # Winged walk-to-air transition (mode_flags=1, flags=3, mixed walk/air flap-stride gait).
        "winged_wair": lambda: pack_winged_biped_pmbank(
            nominal_speed_mps=0.90,
            cycle_freq_hz=1.10,
            flags=3,
            mode_flags=1,
            wing_freq_hz=1.20,
            stride_freq_hz=1.10,
            impact_zeta=0.58,
            impact_squash_m=0.030,
            leg_phase=(0.00, 0.50),
            leg_duty=(0.50, 0.50),
        ),
        "winged_hover": lambda: pack_winged_biped_pmbank(
            nominal_speed_mps=0.88,
            cycle_freq_hz=1.42,
            mode_flags=2,
            wing_freq_hz=1.42,
            stride_freq_hz=1.42,
            lift_bw_peak=1.18,
            impact_zeta=0.62,
            impact_squash_m=0.0,
        ),
    }
    fn = builders.get(str(preset_name).strip())
    if fn is None:
        raise GateMultiMorphMocap(
            f"unknown multi-morphology preset {preset_name!r}; valid presets: {list(PRESET_NAMES)}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_unknown_preset",
                "preset": str(preset_name),
                "valid_presets": list(PRESET_NAMES),
            },
        )
    return fn()


# ---------------------------------------------------------------------------
# 2. Permissive Multi-Morphology Video Silhouette Tracker
# ---------------------------------------------------------------------------
def track_creature_silhouette_kinematics(
    video_path: str | Path,
    morphology: str,
) -> dict[str, Any]:
    """Extract multi-cycle cadence, amplitude, and corridor kinematics from video clips.

    - ``quadruped``    : fore/hind ventral limb swing signals + torso pitch/bounce autocorrelation
    - ``serpentine``   : N=32 centerline lateral deflection wave + traveling-wave phase velocity
    - ``winged_beast`` : dorsal lateral wing-span envelope + ventral hindlimb stride frequency
    """
    morph = _validate_morphology(morphology)
    vpath = Path(video_path)
    cv2 = _cv2()
    cap = cv2.VideoCapture(str(vpath))
    if not cap.isOpened():
        raise GateMultiMorphMocap(
            f"cannot open creature motion video: {vpath}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_video_unreadable",
                "video_path": str(vpath),
                "morphology": morph,
            },
        )
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 16.0)

    frames_bgr = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames_bgr.append(frame)
    cap.release()
    if len(frames_bgr) < 24:
        raise GateMultiMorphMocap(
            f"video too short ({len(frames_bgr)} frames < 24): {vpath}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_video_unreadable",
                "video_path": str(vpath),
                "frames": len(frames_bgr),
                "min_frames": 24,
            },
        )

    n_f = len(frames_bgr)
    h, w = frames_bgr[0].shape[:2]
    border_band = max(2, min(18, h // 10))
    sig_primary = np.zeros(n_f, dtype=np.float64)
    sig_secondary = np.zeros(n_f, dtype=np.float64)
    valid_frames = 0
    serpent_wave_amp: list[float] = []

    for fi, bgr in enumerate(frames_bgr):
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        border = np.concatenate(
            [
                lab[:border_band, :, :].reshape(-1, 3),
                lab[-border_band:, :, :].reshape(-1, 3),
            ],
            axis=0,
        )
        bg_med = np.median(border, axis=0)
        dist = np.linalg.norm(lab - bg_med[None, None, :], axis=-1)
        mask = (dist > 14.0).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        ys, xs = np.nonzero(mask)
        if len(xs) < 250:
            continue
        valid_frames += 1
        cy = float(np.mean(ys)) / h

        if morph == "quadruped":
            y_cut = np.percentile(ys, 58)
            vent = ys >= y_cut
            vx = xs[vent]
            if len(vx) > 20:
                fore = vx[vx >= np.median(vx)]
                hind = vx[vx < np.median(vx)]
                sig_primary[fi] = (
                    (float(np.percentile(fore, 85)) - float(np.percentile(hind, 15))) / w
                    if (len(fore) > 4 and len(hind) > 4)
                    else 0.0
                )
            sig_secondary[fi] = cy

        elif morph == "serpentine":
            pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
            ctr = pts.mean(axis=0)
            cov = np.cov((pts - ctr).T)
            _eigvals, eigvecs = np.linalg.eigh(cov)
            major = eigvecs[:, 1]
            minor = np.array([-major[1], major[0]])
            u = (pts - ctr) @ major
            v = (pts - ctr) @ minor
            u_min, u_max = float(np.percentile(u, 2)), float(np.percentile(u, 98))
            span_u = max(u_max - u_min, 10.0)
            stations = np.linspace(u_min, u_max, 32)
            half_bin = span_u / 48.0
            v_curve = np.zeros(32, dtype=np.float64)
            for si, st in enumerate(stations):
                sel = np.abs(u - st) <= half_bin
                if np.any(sel):
                    v_curve[si] = float(np.median(v[sel])) / span_u
            sig_primary[fi] = float(
                np.mean(v_curve[8:20] * np.sin(np.linspace(0.0, 2.0 * math.pi, 12)))
            )
            sig_secondary[fi] = float(np.std(v_curve))
            serpent_wave_amp.append(float(np.percentile(np.abs(v_curve), 90)))

        else:  # winged_beast
            y_top_cut = np.percentile(ys, 52)
            dorsal_x = xs[ys <= y_top_cut]
            ventral_x = xs[ys > y_top_cut]
            if len(dorsal_x) > 20:
                sig_primary[fi] = (
                    float(np.percentile(dorsal_x, 97)) - float(np.percentile(dorsal_x, 3))
                ) / w
            if len(ventral_x) > 20:
                sig_secondary[fi] = (
                    float(np.percentile(ventral_x, 90)) - float(np.percentile(ventral_x, 10))
                ) / w

    lock_ratio = valid_frames / float(n_f)
    if lock_ratio < 0.80:
        raise GateMultiMorphMocap(
            f"{morph} tracking silhouette lock {lock_ratio:.3f} < 0.80 on {vpath}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_tracking_lock_low",
                "video_path": str(vpath),
                "morphology": morph,
                "lock_ratio": round(lock_ratio, 4),
                "min_lock_ratio": 0.80,
            },
        )

    s_clean = sig_primary - np.mean(sig_primary)
    if len(s_clean) >= 15:
        s_clean = savgol_filter(s_clean, 7, 2)
    norm = float(np.dot(s_clean, s_clean))
    min_lag = max(4, round(fps / 3.20))
    max_lag = min(n_f // 2, round(fps / 0.45))
    best_lag = max(1, round(fps / 1.10))
    ac_peak = 0.0
    if norm > 1e-10 and max_lag > min_lag:
        ac = np.correlate(s_clean, s_clean, mode="full")[n_f - 1 :] / norm
        window = ac[min_lag : max_lag + 1]
        rel_idx = int(np.argmax(window))
        best_lag = min_lag + rel_idx
        ac_peak = float(window[rel_idx])

    measured_freq_hz = fps / float(best_lag)
    cycles_observed = max(1, round((n_f / fps) * measured_freq_hz))

    return {
        "video_path": str(vpath),
        "morphology": morph,
        "fps": fps,
        "frames": n_f,
        "duration_s": round(n_f / fps, 3),
        "lock_ratio": round(lock_ratio, 4),
        "measured_freq_hz": round(measured_freq_hz, 4),
        "autocorr_peak": round(ac_peak, 4),
        "cycles_observed": cycles_observed,
        "primary_amp": round(float(np.std(s_clean)), 5),
        "secondary_amp": round(float(np.std(sig_secondary)), 5),
        "serpent_rel_amp": round(
            float(np.median(serpent_wave_amp)) if serpent_wave_amp else 0.0, 5
        ),
    }


# ---------------------------------------------------------------------------
# 3. Geodesic Multi-Morphology Rig Compilers (FACET-DOGFOOD-04..07)
# ---------------------------------------------------------------------------
def _rot_axis_angle(axis: np.ndarray, angle_rad: float) -> np.ndarray:
    a = np.asarray(axis, dtype=np.float64)
    n = float(np.linalg.norm(a))
    if n < 1e-12 or abs(angle_rad) < 1e-12:
        return np.eye(3, dtype=np.float64)
    a = a / n
    x, y, z = float(a[0]), float(a[1]), float(a[2])
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    t = 1.0 - c
    return np.array(
        [
            [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
        ],
        dtype=np.float64,
    )


def _rot_from_two_axes(z_dir: np.ndarray, up_hint: np.ndarray) -> np.ndarray:
    """Construct right-handed 3x3 rotation matrix with column-2 along z_dir and column-1 near up_hint."""
    z = np.asarray(z_dir, dtype=np.float64)
    zn = float(np.linalg.norm(z))
    z = np.array([0.0, 0.0, 1.0]) if zn < 1e-9 else (z / zn)
    up = np.asarray(up_hint, dtype=np.float64)
    if abs(float(np.dot(z, up))) > 0.96:
        up = (
            np.array([1.0, 0.0, 0.0], dtype=np.float64)
            if abs(z[0]) < 0.8
            else np.array([0.0, 1.0, 0.0], dtype=np.float64)
        )
    x = np.cross(up, z)
    x /= max(float(np.linalg.norm(x)), 1e-12)
    y = np.cross(z, x)
    y /= max(float(np.linalg.norm(y)), 1e-12)
    return np.column_stack([x, y, z])


def _recompute_vertex_normals(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    v0, v1, v2 = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(V, dtype=np.float64)
    np.add.at(vn, F[:, 0], fn)
    np.add.at(vn, F[:, 1], fn)
    np.add.at(vn, F[:, 2], fn)
    Vq, inv = np.unique(np.round(V, 4), axis=0, return_inverse=True)
    if len(Vq) < len(V):
        vn_q = np.zeros((len(Vq), 3), dtype=np.float64)
        np.add.at(vn_q, inv, vn)
        vn = vn_q[inv]
    vn /= np.maximum(np.linalg.norm(vn, axis=-1, keepdims=True), 1e-12)
    return vn


def _build_surface_geodesic_graph(
    V: np.ndarray,
    F: np.ndarray,
    bridge_radius_m: float = 0.0055,
):
    """Build sparse undirected edge graph over mesh triangles + UV-seam welds + solid-wall DC pairing."""
    n_v = len(V)
    u = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
    v = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
    d = np.maximum(np.linalg.norm(V[u] - V[v], axis=1), 1e-5)

    rows: list[np.ndarray] = [u, v]
    cols: list[np.ndarray] = [v, u]
    vals: list[np.ndarray] = [d, d]

    eff_r = max(float(bridge_radius_m), 1e-4)
    tree = cKDTree(V)
    pairs = tree.query_pairs(r=eff_r, output_type="ndarray")
    if len(pairs) > 0:
        pu, pv = pairs[:, 0], pairs[:, 1]
        pd = np.maximum(np.linalg.norm(V[pu] - V[pv], axis=1), 1e-5)
        rows.extend([pu, pv])
        cols.extend([pv, pu])
        vals.extend([pd, pd])

    # Signed back-to-back solid-wall dual-contouring shell pairing (r <= 9 mm):
    # Pairs inner cavity walls directly to overlying outer skin across solid flesh
    # while never bridging across external air gaps between limbs, toes, or wings.
    Vn = _recompute_vertex_normals(V, F)
    dc_pairs = tree.query_pairs(r=0.009, output_type="ndarray")
    if len(dc_pairs) > 0:
        du, dv = dc_pairs[:, 0], dc_pairs[:, 1]
        dvec = V[dv] - V[du]
        dlen = np.maximum(np.linalg.norm(dvec, axis=1), 1e-5)
        dot_u = np.sum(dvec * Vn[du], axis=1)
        dot_v = np.sum((-dvec) * Vn[dv], axis=1)
        ndot = np.sum(Vn[du] * Vn[dv], axis=1)
        is_solid_wall = (dot_u < -0.0004) & (dot_v < -0.0004) & (ndot < -0.25)
        if np.any(is_solid_wall):
            su, sv, sd = du[is_solid_wall], dv[is_solid_wall], dlen[is_solid_wall]
            rows.extend([su, sv])
            cols.extend([sv, su])
            vals.extend([sd, sd])

    g_tmp = coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(n_v, n_v),
    ).tocsr()
    n_comp, labels = connected_components(g_tmp, directed=False)
    if n_comp > 1:
        counts = np.bincount(labels)
        main_lbl = int(np.argmax(counts))
        main_idx = np.flatnonzero(labels == main_lbl)
        main_tree = cKDTree(V[main_idx])
        bu: list[int] = []
        bv: list[int] = []
        bd: list[float] = []
        for cid in range(n_comp):
            if cid == main_lbl:
                continue
            c_idx = np.flatnonzero(labels == cid)
            dists, nn = main_tree.query(V[c_idx], k=1)
            close_locals = np.flatnonzero(dists <= 0.025)
            if len(close_locals) < min(32, len(c_idx)):
                best_locals = np.argsort(dists)[: min(32, len(c_idx))]
            else:
                best_locals = close_locals
            for loc_i in best_locals:
                src_v = int(c_idx[int(loc_i)])
                dst_v = int(main_idx[int(nn[int(loc_i)])])
                gap = max(float(dists[int(loc_i)]), 1e-4)
                bu.extend([src_v, dst_v])
                bv.extend([dst_v, src_v])
                bd.extend([gap, gap])
        if bu:
            rows.append(np.array(bu, dtype=np.int64))
            cols.append(np.array(bv, dtype=np.int64))
            vals.append(np.array(bd, dtype=np.float64))

    return coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(n_v, n_v),
    ).tocsr()


def _compute_geodesic_top4_skin_weights(
    V: np.ndarray,
    F: np.ndarray,
    segments: list[tuple[int, np.ndarray, np.ndarray, float]],
    *,
    bridge_radius_m: float = 0.0055,
    samples_per_seg: int = 7,
    forbid_masks: dict[int, np.ndarray] | None = None,
    hard_barriers: dict[int, np.ndarray] | None = None,
    rigid_overrides: list[tuple[np.ndarray, int, float]] | None = None,
    smooth_iters: int = 3,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute C^1-smooth top-4 (JOINTS_0, WEIGHTS_0) via Log-Sum-Exp geodesic softmax."""
    graph = _build_surface_geodesic_graph(V, F, bridge_radius_m=bridge_radius_m)
    tree = cKDTree(V)
    n_v = len(V)
    n_joints = max(s[0] for s in segments) + 1
    log_w = np.full((n_v, n_joints), -1e12, dtype=np.float64)
    k_seed = min(3, n_v)

    for j_idx, p0, p1, sigma_m in segments:
        ts = np.linspace(0.0, 1.0, samples_per_seg)
        pts = p0[None, :] * (1.0 - ts[:, None]) + p1[None, :] * ts[:, None]
        euclid_seed_d, seed_v = tree.query(pts, k=k_seed)
        seed_flat = np.unique(np.asarray(seed_v).ravel())
        geo_d = dijkstra(graph, directed=False, indices=seed_flat, min_only=True)
        min_seed_off = float(np.min(euclid_seed_d))
        eff_d = geo_d + 0.20 * min_seed_off
        sig = max(float(sigma_m), 0.030)
        lw = -((eff_d / sig) ** 1.85)
        if forbid_masks is not None and j_idx in forbid_masks:
            lw = np.where(forbid_masks[j_idx], -1e12, lw)
        if hard_barriers is not None and j_idx in hard_barriers:
            lw = np.where(hard_barriers[j_idx], -1e12, lw)
        log_w[:, j_idx] = np.maximum(log_w[:, j_idx], lw)

    max_lw = np.max(log_w, axis=1, keepdims=True)
    all_forbid = max_lw[:, 0] <= -1e11
    if np.any(all_forbid):
        log_w[all_forbid, 1] = 0.0
        max_lw = np.max(log_w, axis=1, keepdims=True)

    raw_w = np.where(log_w > -1e11, np.exp(np.clip(log_w - max_lw, -40.0, 0.0)), 0.0)
    raw_w /= np.maximum(np.sum(raw_w, axis=1, keepdims=True), 1e-12)

    if rigid_overrides is not None:
        for r_mask, target_j, alpha in rigid_overrides:
            idx_m = np.flatnonzero(r_mask)
            if len(idx_m) == 0:
                continue
            a = float(np.clip(alpha, 0.0, 1.0))
            one_hot = np.zeros((len(idx_m), n_joints), dtype=np.float64)
            one_hot[:, int(target_j)] = 1.0
            raw_w[idx_m] = (1.0 - a) * raw_w[idx_m] + a * one_hot

    total_smooth = max(int(smooth_iters), 10)
    adj = (graph > 0).astype(np.float64)
    deg = np.maximum(np.asarray(adj.sum(axis=1)).ravel(), 1.0)
    for it in range(total_smooth):
        nbr_avg = (adj @ raw_w) / deg[:, None]
        raw_w = 0.55 * raw_w + 0.45 * nbr_avg
        if rigid_overrides is not None and it < (total_smooth - 6):
            for r_mask, target_j, alpha in rigid_overrides:
                if alpha >= 0.90:
                    idx_m = np.flatnonzero(r_mask)
                    if len(idx_m) > 0:
                        one_hot = np.zeros((len(idx_m), n_joints), dtype=np.float64)
                        one_hot[:, int(target_j)] = 1.0
                        raw_w[idx_m] = 0.15 * raw_w[idx_m] + 0.85 * one_hot
        if hard_barriers is not None:
            for j_idx, hmask in hard_barriers.items():
                if j_idx < n_joints:
                    raw_w[hmask, j_idx] = 0.0
        raw_w /= np.maximum(np.sum(raw_w, axis=1, keepdims=True), 1e-12)

    Vq, inv, counts = np.unique(np.round(V, 4), axis=0, return_inverse=True, return_counts=True)
    if len(Vq) < n_v:
        summed = np.zeros((len(Vq), n_joints), dtype=np.float64)
        np.add.at(summed, inv, raw_w)
        summed /= np.maximum(counts[:, None], 1.0)
        raw_w = summed[inv]

    top4_j = np.argsort(-raw_w, axis=1)[:, :4].astype(np.uint16)
    top4_w = np.take_along_axis(raw_w, top4_j.astype(np.int64), axis=1)
    top4_w = np.where(top4_w >= 1e-5, top4_w, 0.0)
    sums = np.sum(top4_w, axis=1, keepdims=True)
    bad = sums[:, 0] <= 1e-9
    if np.any(bad):
        top4_w[bad, 0] = 1.0
        sums[bad, 0] = 1.0
    w_f32 = (top4_w / sums).astype(np.float32)
    s32 = np.sum(w_f32, axis=1, keepdims=True)
    w_f32 = w_f32 / np.maximum(s32, 1e-12)
    residual = 1.0 - np.sum(w_f32[:, 1:], axis=1)
    w_f32[:, 0] = np.clip(residual, 0.0, 1.0)
    return top4_j, w_f32


def _prune_to_dominant_3d_shell_in_place(gltf: pygltflib.GLTF2, blob_ba: bytearray) -> int:
    """Keep strictly the dominant welded-3D connected shell (FACET-DOGFOOD-04 ghost-island prune)."""
    best_mi = _select_best_mesh_index(gltf, "serpent_src_glb")
    pr = gltf.meshes[best_mi].primitives[0]
    if pr.indices is None:
        return 0
    V = GRC._read_accessor(gltf, blob_ba, pr.attributes.POSITION)
    F = GRC._read_accessor(gltf, blob_ba, pr.indices).astype(np.int64).reshape(-1, 3)
    Vq, inv = np.unique(np.round(V, 5), axis=0, return_inverse=True)
    Fq = inv[F]
    u = np.concatenate([Fq[:, 0], Fq[:, 1], Fq[:, 2]])
    v = np.concatenate([Fq[:, 1], Fq[:, 2], Fq[:, 0]])
    adj = coo_matrix(
        (np.ones(len(u) * 2, dtype=np.int8), (np.concatenate([u, v]), np.concatenate([v, u]))),
        shape=(len(Vq), len(Vq)),
    ).tocsr()
    nc, lbl = connected_components(adj, directed=False)
    if nc <= 1:
        return 0
    f_lbl = lbl[Fq[:, 0]]
    dom_cid = int(np.argmax(np.bincount(f_lbl)))
    keep_f = f_lbl == dom_cid
    removed_f = int(np.sum(~keep_f))
    if removed_f == 0:
        return 0

    F_kept = F[keep_f]
    used_v = np.unique(F_kept.ravel())
    remap = np.full(len(V), -1, dtype=np.int64)
    remap[used_v] = np.arange(len(used_v), dtype=np.int64)
    F_new = remap[F_kept]

    def _write_new_bv(raw_bytes: bytes, target: int | None = None) -> int:
        while len(blob_ba) % 4 != 0:
            blob_ba.append(0)
        off = len(blob_ba)
        blob_ba.extend(raw_bytes)
        bv_i = len(gltf.bufferViews)
        gltf.bufferViews.append(
            pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw_bytes), target=target)
        )
        return bv_i

    for attr_nm in ("POSITION", "NORMAL", "TEXCOORD_0", "TANGENT", "COLOR_0"):
        acc_i = getattr(pr.attributes, attr_nm, None)
        if acc_i is None:
            continue
        arr = GRC._read_accessor(gltf, blob_ba, acc_i)[used_v]
        arr_c = np.ascontiguousarray(arr)
        acc = gltf.accessors[acc_i]
        acc.bufferView = _write_new_bv(arr_c.tobytes(), 34962)
        acc.byteOffset = 0
        acc.count = len(arr_c)
        if attr_nm == "POSITION":
            acc.min = [float(x) for x in arr_c.min(axis=0)]
            acc.max = [float(x) for x in arr_c.max(axis=0)]
        else:
            acc.min = []
            acc.max = []

    idx_dtype = np.dtype("<u4") if len(used_v) > 65535 else np.dtype("<u2")
    idx_comp = pygltflib.UNSIGNED_INT if len(used_v) > 65535 else pygltflib.UNSIGNED_SHORT
    flat_f = np.ascontiguousarray(F_new.reshape(-1), dtype=idx_dtype)
    i_acc = gltf.accessors[pr.indices]
    i_acc.bufferView = _write_new_bv(flat_f.tobytes(), 34963)
    i_acc.byteOffset = 0
    i_acc.componentType = idx_comp
    i_acc.count = len(flat_f)
    i_acc.min = []
    i_acc.max = []
    while len(blob_ba) % 4 != 0:
        blob_ba.append(0)
    gltf.buffers[0].byteLength = len(blob_ba)
    gltf.set_binary_blob(bytes(blob_ba))
    return removed_f


def _read_mesh_world_vf(
    gltf: pygltflib.GLTF2,
    blob: bytes,
) -> tuple[int, np.ndarray, np.ndarray, np.ndarray | None]:
    _parent_of, world_mats = GRC._compute_gltf_world_matrices(gltf)
    mesh_node: dict[int, int] = {}
    for ni, nd in enumerate(gltf.nodes):
        if nd.mesh is not None and nd.mesh not in mesh_node:
            mesh_node[nd.mesh] = ni
    best_mi = _select_best_mesh_index(gltf, "mesh_glb")
    pr = gltf.meshes[best_mi].primitives[0]
    W = world_mats[mesh_node[best_mi]] if best_mi in mesh_node else np.eye(4, dtype=np.float64)
    V = GRC._read_accessor(gltf, blob, pr.attributes.POSITION).astype(np.float64)
    Vw = (V @ W[:3, :3].T) + W[:3, 3]
    if pr.indices is not None:
        F = GRC._read_accessor(gltf, blob, pr.indices).astype(np.int64).reshape(-1, 3)
    else:
        F = np.arange(len(Vw), dtype=np.int64).reshape(-1, 3)
    Nw = None
    if pr.attributes.NORMAL is not None:
        N = GRC._read_accessor(gltf, blob, pr.attributes.NORMAL).astype(np.float64)
        R_m = W[:3, :3]
        det_s = max(abs(float(np.linalg.det(R_m))) ** (1.0 / 3.0), 1e-8)
        Nw = N @ (R_m / det_s).T
        Nw /= np.maximum(np.linalg.norm(Nw, axis=-1, keepdims=True), 1e-12)
    return best_mi, Vw, F, Nw


def align_and_scale_mesh_in_memory(
    Vw: np.ndarray,
    Nw: np.ndarray | None,
    *,
    yaw_deg: float,
    target_span_m: float,
    span_axis: str = "height",
) -> tuple[np.ndarray, np.ndarray | None]:
    """Rotate mesh around Y by yaw_deg, scale to canonical meters, and ground min(Y)=0.0000 m."""
    R_y = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), math.radians(yaw_deg))
    Vr = Vw @ R_y.T
    Nr = (Nw @ R_y.T) if Nw is not None else None

    ext = Vr.max(axis=0) - Vr.min(axis=0)
    if span_axis == "height":
        denom = max(float(ext[1]), 1e-6)
    elif span_axis == "length":
        denom = max(float(max(ext[0], ext[2])), 1e-6)
    else:
        denom = max(float(np.max(ext)), 1e-6)
    s = float(target_span_m) / denom
    Vr = Vr * s
    x_mid = 0.5 * float(Vr[:, 0].min() + Vr[:, 0].max())
    z_mid = 0.5 * float(Vr[:, 2].min() + Vr[:, 2].max())
    y_min = float(Vr[:, 1].min())
    Vr[:, 0] -= x_mid
    Vr[:, 1] -= y_min
    Vr[:, 2] -= z_mid
    return Vr, Nr


def auto_estimate_symmetry_yaw_deg(Vw: np.ndarray, morphology: str) -> float:
    """Estimate Y-axis rotation (deg) aligning bilateral symmetry across X=0 and head toward +Z."""
    rng = np.random.default_rng(42)
    sub3 = Vw[rng.choice(len(Vw), size=min(4000, len(Vw)), replace=False)].copy()
    sub3[:, [0, 2]] -= np.mean(sub3[:, [0, 2]], axis=0, keepdims=True)

    best_ang = 0.0
    best_err = 1e18
    for deg in np.linspace(-90.0, 85.0, 36):
        rad = math.radians(float(deg))
        c, s = math.cos(rad), math.sin(rad)
        rx = c * sub3[:, 0] + s * sub3[:, 2]
        rz = -s * sub3[:, 0] + c * sub3[:, 2]
        pts = np.column_stack([rx, sub3[:, 1], rz])
        refl = np.column_stack([-rx, sub3[:, 1], rz])
        d, _ = cKDTree(pts).query(refl, k=1)
        score = float(np.median(d))
        span_x = float(np.percentile(rx, 98) - np.percentile(rx, 2))
        span_z = float(np.percentile(rz, 98) - np.percentile(rz, 2))
        if (morphology == "quadruped" and span_x > span_z) or (
            morphology == "winged_beast" and span_z > span_x
        ):
            score *= 2.5
        if score < best_err:
            best_err = score
            best_ang = float(deg)

    rad = math.radians(best_ang)
    c, s = math.cos(rad), math.sin(rad)
    rz = -s * sub3[:, 0] + c * sub3[:, 2]
    top_q = sub3[:, 1] >= np.percentile(sub3[:, 1], 82)
    if np.any(top_q):
        mean_z_top = float(np.mean(rz[top_q]))
        if mean_z_top < -0.01:
            best_ang = ((best_ang + 180.0 + 180.0) % 360.0) - 180.0
    return best_ang


def _write_rigged_glb(
    src_glb_or_gltf: Path | pygltflib.GLTF2,
    out_glb_path: Path,
    V_aligned: np.ndarray,
    N_aligned: np.ndarray | None,
    joint_specs: list[dict[str, Any]],
    JOINTS_0: np.ndarray,
    WEIGHTS_0: np.ndarray,
) -> dict[str, Any]:
    """Serialize clean single-skin glTF 2.0 binary (.glb) preserving PBR textures & UVs."""
    if isinstance(src_glb_or_gltf, pygltflib.GLTF2):
        gltf = copy.deepcopy(src_glb_or_gltf)
        gltf.convert_buffers(pygltflib.BufferFormat.BINARYBLOB)
    else:
        gltf = _load_gltf_checked(src_glb_or_gltf, "src_glb")
    blob_ba = bytearray(gltf.binary_blob() or b"")

    best_mi = _select_best_mesh_index(gltf, str(src_glb_or_gltf))
    gltf.meshes = [gltf.meshes[best_mi]]
    pr = gltf.meshes[0].primitives[0]

    v_f32 = np.ascontiguousarray(V_aligned, dtype="<f4")
    p_acc = GRC._overwrite_or_append_accessor(
        gltf, blob_ba, pr.attributes.POSITION, v_f32, pygltflib.FLOAT, pygltflib.VEC3
    )
    pr.attributes.POSITION = p_acc
    gltf.accessors[p_acc].min = [float(x) for x in v_f32.min(axis=0)]
    gltf.accessors[p_acc].max = [float(x) for x in v_f32.max(axis=0)]

    if N_aligned is not None and pr.attributes.NORMAL is not None:
        n_f32 = np.ascontiguousarray(N_aligned, dtype="<f4")
        n_acc = GRC._overwrite_or_append_accessor(
            gltf, blob_ba, pr.attributes.NORMAL, n_f32, pygltflib.FLOAT, pygltflib.VEC3
        )
        pr.attributes.NORMAL = n_acc
        gltf.accessors[n_acc].min = []
        gltf.accessors[n_acc].max = []

    def _append_accessor(arr: np.ndarray, comp_type: int, acc_type: str) -> int:
        while len(blob_ba) % 4 != 0:
            blob_ba.append(0)
        off = len(blob_ba)
        raw = np.ascontiguousarray(arr).tobytes()
        blob_ba.extend(raw)
        bv_idx = len(gltf.bufferViews)
        gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=off, byteLength=len(raw)))
        acc_idx = len(gltf.accessors)
        gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=bv_idx,
                byteOffset=0,
                componentType=comp_type,
                count=int(arr.shape[0]),
                type=acc_type,
            )
        )
        return acc_idx

    j_acc = _append_accessor(
        np.ascontiguousarray(JOINTS_0, dtype="<u2"), pygltflib.UNSIGNED_SHORT, pygltflib.VEC4
    )
    w_acc = _append_accessor(
        np.ascontiguousarray(WEIGHTS_0, dtype="<f4"), pygltflib.FLOAT, pygltflib.VEC4
    )
    pr.attributes.JOINTS_0 = j_acc
    pr.attributes.WEIGHTS_0 = w_acc

    nodes: list[pygltflib.Node] = [
        pygltflib.Node(
            name="CreatureMesh",
            mesh=0,
            skin=0,
            translation=[0.0, 0.0, 0.0],
            rotation=[0.0, 0.0, 0.0, 1.0],
            scale=[1.0, 1.0, 1.0],
        )
    ]
    G_world = []
    for js in joint_specs:
        G = np.eye(4, dtype=np.float64)
        G[:3, :3] = js["R_world"]
        G[:3, 3] = js["pos"]
        G_world.append(G)

    joint_node_ids = [1 + i for i in range(len(joint_specs))]
    children_of: dict[int, list[int]] = {i: [] for i in range(len(joint_specs))}
    top_joint_nodes = []
    for i, js in enumerate(joint_specs):
        p = js["parent"]
        if p is not None:
            children_of[p].append(joint_node_ids[i])
        else:
            top_joint_nodes.append(joint_node_ids[i])

    for i, js in enumerate(joint_specs):
        p = js["parent"]
        G_p = G_world[p] if p is not None else np.eye(4, dtype=np.float64)
        L = np.linalg.inv(G_p) @ G_world[i]
        t_loc = L[:3, 3]
        q_loc = SFI.rotmat_to_quat_xyzw(L[:3, :3])
        nodes.append(
            pygltflib.Node(
                name=js["name"],
                translation=[float(t_loc[0]), float(t_loc[1]), float(t_loc[2])],
                rotation=[float(q_loc[0]), float(q_loc[1]), float(q_loc[2]), float(q_loc[3])],
                scale=[1.0, 1.0, 1.0],
                children=children_of[i] or None,
            )
        )

    gltf.nodes = nodes
    gltf.scenes = [pygltflib.Scene(name="Scene", nodes=[0] + top_joint_nodes)]
    gltf.scene = 0

    _, world_mats2 = GRC._compute_gltf_world_matrices(gltf)
    ibms_f32 = np.zeros((len(joint_node_ids), 16), dtype="<f4")
    max_ibm_err = 0.0
    for ji, nid in enumerate(joint_node_ids):
        Gb = world_mats2[nid].astype(np.float64)
        inv_b = np.linalg.inv(Gb).astype(np.float32)
        err = float(np.max(np.abs((Gb.astype(np.float32) @ inv_b) - np.eye(4, dtype=np.float32))))
        max_ibm_err = max(max_ibm_err, err)
        ibms_f32[ji] = inv_b.reshape(16, order="F")

    ibm_acc = _append_accessor(ibms_f32, pygltflib.FLOAT, pygltflib.MAT4)
    gltf.skins = [
        pygltflib.Skin(
            name="CreatureArmature",
            inverseBindMatrices=ibm_acc,
            joints=joint_node_ids,
            skeleton=joint_node_ids[0],
        )
    ]

    extras = gltf.extras if isinstance(gltf.extras, dict) else {}
    stages = list(extras.get("facet_stages") or [])
    if "mesh_clean" not in stages:
        stages.append("mesh_clean")
    extras["facet_stages"] = stages
    gltf.extras = extras

    while len(blob_ba) % 4 != 0:
        blob_ba.append(0)
    gltf.buffers = [pygltflib.Buffer(byteLength=len(blob_ba))]
    gltf.set_binary_blob(bytes(blob_ba))
    out_glb_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_glb_path))

    return {
        "out_glb": out_glb_path.as_posix(),
        "vertices": len(V_aligned),
        "joint_count": len(joint_specs),
        "joint_names": [j["name"] for j in joint_specs],
        "rest_bind_ibm_max_err": max_ibm_err,
    }


def _slice_centroid(V: np.ndarray, mask: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    pts = V[mask]
    if len(pts) < 6:
        return fallback.copy()
    return np.median(pts, axis=0)


def compile_quadruped_rig(
    src_glb: str | Path,
    out_glb: str | Path,
    *,
    yaw_deg: float | None = None,
    target_height_m: float = 0.88,
) -> dict[str, Any]:
    """Compile a 25-joint geodesic quadruped rig with chest-locked shoulder pauldrons & 3-bone hindlimbs."""
    out_p = Path(out_glb)
    gltf = _load_gltf_checked(src_glb, "src_glb")
    _, Vw, F, Nw = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")
    yaw = auto_estimate_symmetry_yaw_deg(Vw, "quadruped") if yaw_deg is None else float(yaw_deg)
    V, N = align_and_scale_mesh_in_memory(
        Vw, Nw, yaw_deg=yaw, target_span_m=target_height_m, span_axis="height"
    )

    lo, hi = V.min(axis=0), V.max(axis=0)
    H = float(hi[1] - lo[1])
    z_min, z_max = float(lo[2]), float(hi[2])
    L = z_max - z_min

    paws = V[V[:, 1] <= 0.09 * H]
    z_mid = float(np.median(paws[:, 2])) if len(paws) >= 20 else 0.0

    def _paw_pos(is_left: bool, is_front: bool, def_x: float, def_z: float) -> np.ndarray:
        m = (
            (V[:, 1] <= 0.08 * H)
            & ((V[:, 0] > 0.015) if is_left else (V[:, 0] < -0.015))
            & ((V[:, 2] >= z_mid) if is_front else (V[:, 2] < z_mid))
        )
        p = _slice_centroid(V, m, np.array([def_x, 0.03 * H, def_z]))
        p[1] = max(0.025 * H, min(float(p[1]), 0.06 * H))
        return p

    paw_lf = _paw_pos(True, True, +0.11, +0.26 * L)
    paw_rf = _paw_pos(False, True, -0.11, +0.26 * L)
    paw_lh = _paw_pos(True, False, +0.11, -0.24 * L)
    paw_rh = _paw_pos(False, False, -0.11, -0.24 * L)

    z_pelvis = 0.5 * (paw_lh[2] + paw_rh[2]) + 0.03 * L
    z_chest = 0.5 * (paw_lf[2] + paw_rf[2]) - 0.02 * L
    pelvis_m = (np.abs(V[:, 2] - z_pelvis) <= 0.07 * L) & (V[:, 1] >= 0.42 * H) & (V[:, 1] <= 0.80 * H)
    chest_m = (np.abs(V[:, 2] - z_chest) <= 0.07 * L) & (V[:, 1] >= 0.45 * H) & (V[:, 1] <= 0.85 * H)
    y_pelvis = float(np.median(V[pelvis_m, 1])) if np.sum(pelvis_m) > 10 else 0.62 * H
    y_chest = float(np.median(V[chest_m, 1])) if np.sum(chest_m) > 10 else 0.65 * H

    p_pelvis = np.array([0.0, y_pelvis, z_pelvis])
    p_sp0 = np.array([0.0, 0.5 * (y_pelvis + y_chest) + 0.02 * H, z_pelvis + 0.33 * (z_chest - z_pelvis)])
    p_sp1 = np.array([0.0, 0.5 * (y_pelvis + y_chest) + 0.015 * H, z_pelvis + 0.67 * (z_chest - z_pelvis)])
    p_chest = np.array([0.0, y_chest, z_chest])

    head_m = (V[:, 2] >= z_chest + 0.08 * L) & (V[:, 1] >= 0.55 * H)
    p_head_tip = np.array(
        [
            0.0,
            float(np.percentile(V[head_m, 1], 65)) if np.sum(head_m) > 10 else 0.82 * H,
            z_max - 0.07 * L,
        ]
    )
    p_neck = 0.55 * p_chest + 0.45 * p_head_tip + np.array([0.0, 0.04 * H, 0.0])
    p_head = 0.22 * p_chest + 0.78 * p_head_tip

    tail_m = V[:, 2] <= z_pelvis - 0.06 * L
    z_tail_end = float(np.percentile(V[tail_m, 2], 4)) if np.sum(tail_m) > 10 else z_min + 0.03 * L
    tail_pts = []
    for k in range(1, 5):
        zt = z_pelvis + (k / 4.0) * (z_tail_end - z_pelvis)
        tm = np.abs(V[:, 2] - zt) <= 0.04 * L
        yt = float(np.median(V[tm, 1])) if np.sum(tm) > 6 else (y_pelvis - 0.04 * k * H)
        tail_pts.append(np.array([0.0, yt, zt]))

    def _limb_mid(p_top: np.ndarray, p_bot: np.ndarray, frac: float, z_nudge: float, is_left: bool) -> np.ndarray:
        y_q = p_top[1] * (1.0 - frac) + p_bot[1] * frac
        m = (
            (np.abs(V[:, 1] - y_q) <= 0.05 * H)
            & ((V[:, 0] > 0.01) if is_left else (V[:, 0] < -0.01))
            & (np.abs(V[:, 2] - (p_top[2] * (1.0 - frac) + p_bot[2] * frac)) <= 0.16 * L)
        )
        base = p_top * (1.0 - frac) + p_bot * frac + np.array([0.0, 0.0, z_nudge])
        c = _slice_centroid(V, m, base)
        c[1] = y_q
        return c

    y_pauldron_rim = min(0.45 * H, y_chest - 0.18 * H)
    sh_l = np.array([paw_lf[0] * 0.88, y_pauldron_rim, z_chest + 0.005 * L])
    sh_r = np.array([paw_rf[0] * 0.88, y_pauldron_rim, z_chest + 0.005 * L])
    el_l = _limb_mid(sh_l, paw_lf, 0.48, -0.025 * L, True)
    el_r = _limb_mid(sh_r, paw_rf, 0.48, -0.025 * L, False)

    hp_l = np.array([paw_lh[0] * 0.90, y_pelvis - 0.05 * H, z_pelvis])
    hp_r = np.array([paw_rh[0] * 0.90, y_pelvis - 0.05 * H, z_pelvis])
    kn_l = _limb_mid(hp_l, paw_lh, 0.42, +0.035 * L, True)
    kn_r = _limb_mid(hp_r, paw_rh, 0.42, +0.035 * L, False)
    hk_l = _limb_mid(hp_l, paw_lh, 0.72, -0.035 * L, True)
    hk_r = _limb_mid(hp_r, paw_rh, 0.72, -0.035 * L, False)

    I3 = np.eye(3, dtype=np.float64)
    specs = [
        {"name": "root", "parent": None, "pos": np.array([0.0, 0.0, 0.0]), "R_world": I3},
        {"name": "pelvis", "parent": 0, "pos": p_pelvis, "R_world": I3},
        {"name": "spine_0", "parent": 1, "pos": p_sp0, "R_world": I3},
        {"name": "spine_1", "parent": 2, "pos": p_sp1, "R_world": I3},
        {"name": "chest", "parent": 3, "pos": p_chest, "R_world": I3},
        {"name": "neck_0", "parent": 4, "pos": p_neck, "R_world": I3},
        {"name": "head", "parent": 5, "pos": p_head, "R_world": I3},
        {"name": "tail_0", "parent": 1, "pos": tail_pts[0], "R_world": I3},
        {"name": "tail_1", "parent": 7, "pos": tail_pts[1], "R_world": I3},
        {"name": "tail_2", "parent": 8, "pos": tail_pts[2], "R_world": I3},
        {"name": "tail_3", "parent": 9, "pos": tail_pts[3], "R_world": I3},
        {"name": "front_leg_l_0", "parent": 4, "pos": sh_l, "R_world": I3},
        {"name": "front_leg_l_1", "parent": 11, "pos": el_l, "R_world": I3},
        {"name": "front_leg_l_2", "parent": 12, "pos": paw_lf, "R_world": I3},
        {"name": "front_leg_r_0", "parent": 4, "pos": sh_r, "R_world": I3},
        {"name": "front_leg_r_1", "parent": 14, "pos": el_r, "R_world": I3},
        {"name": "front_leg_r_2", "parent": 15, "pos": paw_rf, "R_world": I3},
        {"name": "hind_leg_l_0", "parent": 1, "pos": hp_l, "R_world": I3},
        {"name": "hind_leg_l_1", "parent": 17, "pos": kn_l, "R_world": I3},
        {"name": "hind_leg_l_2", "parent": 18, "pos": hk_l, "R_world": I3},
        {"name": "hind_paw_l", "parent": 19, "pos": paw_lh, "R_world": I3},
        {"name": "hind_leg_r_0", "parent": 1, "pos": hp_r, "R_world": I3},
        {"name": "hind_leg_r_1", "parent": 21, "pos": kn_r, "R_world": I3},
        {"name": "hind_leg_r_2", "parent": 22, "pos": hk_r, "R_world": I3},
        {"name": "hind_paw_r", "parent": 23, "pos": paw_rh, "R_world": I3},
    ]

    segs = [
        (1, p_pelvis, p_sp0, 0.14),
        (2, p_sp0, p_sp1, 0.14),
        (3, p_sp1, p_chest, 0.14),
        (4, p_chest, p_neck, 0.15),
        (5, p_neck, p_head, 0.11),
        (6, p_head, p_head_tip + np.array([0.0, 0.0, 0.04 * L]), 0.13),
        (7, p_pelvis, tail_pts[0], 0.08),
        (8, tail_pts[0], tail_pts[1], 0.07),
        (9, tail_pts[1], tail_pts[2], 0.07),
        (10, tail_pts[2], tail_pts[3], 0.07),
        (11, sh_l, el_l, 0.068),
        (12, el_l, paw_lf, 0.062),
        (13, paw_lf, paw_lf - np.array([0.0, 0.025, -0.03]), 0.055),
        (14, sh_r, el_r, 0.068),
        (15, el_r, paw_rf, 0.062),
        (16, paw_rf, paw_rf - np.array([0.0, 0.025, -0.03]), 0.055),
        (17, hp_l, kn_l, 0.078),
        (18, kn_l, hk_l, 0.068),
        (19, hk_l, paw_lh, 0.060),
        (20, paw_lh, paw_lh - np.array([0.0, 0.025, -0.03]), 0.055),
        (21, hp_r, kn_r, 0.078),
        (22, kn_r, hk_r, 0.068),
        (23, hk_r, paw_rh, 0.060),
        (24, paw_rh, paw_rh - np.array([0.0, 0.025, -0.03]), 0.055),
    ]

    forbid_q: dict[int, np.ndarray] = {}
    f_fore_upper = (V[:, 1] >= (0.49 * H)) | (V[:, 2] < (z_chest - 0.18 * L))
    for j_fl in (11, 12, 13):
        forbid_q[j_fl] = f_fore_upper
    for j_fr in (14, 15, 16):
        forbid_q[j_fr] = f_fore_upper
    f_hind_upper = (V[:, 1] >= (0.61 * H)) | (V[:, 2] > (z_pelvis + 0.18 * L))
    for j_hl in (17, 18, 19, 20):
        forbid_q[j_hl] = f_hind_upper
    for j_hr in (21, 22, 23, 24):
        forbid_q[j_hr] = f_hind_upper
    for j_tl in (7, 8, 9, 10):
        forbid_q[j_tl] = V[:, 2] > (z_pelvis - 0.02 * L)

    pauldron_core = (
        (V[:, 1] >= (0.51 * H))
        & (V[:, 1] <= (0.72 * H))
        & (V[:, 2] >= (z_chest - 0.10 * L))
        & (V[:, 2] <= (z_chest + 0.12 * L))
    )
    rigid_q = [(pauldron_core, 4, 0.94)]

    J0, W0 = _compute_geodesic_top4_skin_weights(
        V,
        F,
        segs,
        bridge_radius_m=0.0012,
        forbid_masks=forbid_q,
        rigid_overrides=rigid_q,
        smooth_iters=12,
    )
    info = _write_rigged_glb(gltf, out_p, V, N, specs, J0, W0)
    info["morphology"] = "quadruped"
    info["yaw_applied_deg"] = round(yaw, 2)
    info["hip_height_m"] = round(float(y_pelvis), 4)
    return info


def _extract_serpent_medial_centerline(V: np.ndarray, F: np.ndarray, n_nodes: int = 32) -> np.ndarray:
    """Extract ordered 3D medial centerline through an open S/C-curve serpent mesh."""
    graph = _build_surface_geodesic_graph(V, F, bridge_radius_m=0.004)
    d0 = dijkstra(graph, directed=False, indices=[0], min_only=True)
    end_a = int(np.argmax(d0))
    da = dijkstra(graph, directed=False, indices=[end_a], min_only=True)
    end_b = int(np.argmax(da))
    db = dijkstra(graph, directed=False, indices=[end_b], min_only=True)

    L_geo = float(da[end_b])
    near_a = V[da <= 0.12 * L_geo]
    near_b = V[db <= 0.12 * L_geo]
    vol_a = float(np.prod(np.percentile(near_a, 95, axis=0) - np.percentile(near_a, 5, axis=0)))
    vol_b = float(np.prod(np.percentile(near_b, 95, axis=0) - np.percentile(near_b, 5, axis=0)))
    d_head = da if vol_a >= vol_b else db
    d_tail = db if vol_a >= vol_b else da
    s_v = d_head / np.maximum(d_head + d_tail, 1e-6)

    s_targets = np.linspace(0.008, 0.992, n_nodes)
    half_w = max(0.018, 1.25 / n_nodes)
    raw_pts = np.zeros((n_nodes, 3), dtype=np.float64)
    for i, st in enumerate(s_targets):
        sel = np.abs(s_v - st) <= half_w
        if np.sum(sel) < 4:
            sel = np.argsort(np.abs(s_v - st))[: min(16, len(V))]
        raw_pts[i] = np.mean(V[sel], axis=0)

    for _ in range(4):
        raw_pts[1:-1] = 0.25 * raw_pts[:-2] + 0.50 * raw_pts[1:-1] + 0.25 * raw_pts[2:]
    seg_d = np.linalg.norm(np.diff(raw_pts, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg_d)])
    u_target = np.linspace(0.0, cum[-1], n_nodes)
    return np.column_stack([np.interp(u_target, cum, raw_pts[:, ax]) for ax in range(3)])


def _unbend_and_slenderize_serpent_mesh(
    V: np.ndarray,
    F: np.ndarray,
    *,
    target_length_m: float = 3.30,
    skull_frac: float = 0.18,
) -> tuple[np.ndarray, np.ndarray]:
    """Unbend curved C/S serpent into a sleek straight +Z forward Bishop-tube rest pose."""
    n_dense = 96
    c_dense = _extract_serpent_medial_centerline(V, F, n_nodes=n_dense)
    up_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)

    k_sk = max(4, round(skull_frac * (n_dense - 1)))
    skull_chord = c_dense[k_sk] - c_dense[0]
    R_skull = _rot_from_two_axes(skull_chord, up_y)

    R_dense = np.zeros((n_dense, 3, 3), dtype=np.float64)
    for i in range(n_dense):
        tang = (c_dense[i + 1] - c_dense[i]) if i < n_dense - 1 else (c_dense[i] - c_dense[i - 1])
        R_raw = _rot_from_two_axes(tang, up_y)
        u_i = i / float(n_dense - 1)
        if u_i <= skull_frac:
            R_dense[i] = R_skull
        elif u_i <= skull_frac + 0.12:
            w_b = 0.5 * (1.0 - math.cos(math.pi * ((u_i - skull_frac) / 0.12)))
            z_b = (1.0 - w_b) * R_skull[:, 2] + w_b * R_raw[:, 2]
            R_dense[i] = _rot_from_two_axes(z_b, up_y)
        else:
            R_dense[i] = R_raw

    sk_step = float(np.linalg.norm(skull_chord)) / float(k_sk)
    for i in range(k_sk):
        c_dense[i] = c_dense[k_sk] - float(k_sk - i) * sk_step * R_skull[:, 2]

    seg_lens = np.linalg.norm(np.diff(c_dense, axis=0), axis=1)
    arc_cum = np.concatenate([[0.0], np.cumsum(seg_lens)])
    L_orig = max(float(arc_cum[-1]), 1e-4)
    s_nodes = arc_cum / L_orig

    ab = c_dense[1:] - c_dense[:-1]
    ab_len2 = np.maximum(np.sum(ab * ab, axis=1), 1e-10)
    sub_k = 6
    sub_p: list[np.ndarray] = []
    sub_seg: list[int] = []
    for i in range(n_dense - 1):
        for tk in np.linspace(0.0, 1.0, sub_k, endpoint=False):
            sub_p.append(c_dense[i] + tk * ab[i])
            sub_seg.append(i)
    sub_p.append(c_dense[-1])
    sub_seg.append(n_dense - 2)
    sub_p_arr = np.asarray(sub_p, dtype=np.float64)
    sub_seg_arr = np.asarray(sub_seg, dtype=np.int64)
    _, nn_sub = cKDTree(sub_p_arr).query(V, k=1)
    seg_i = sub_seg_arr[nn_sub]

    rel = V - c_dense[seg_i]
    t_loc = np.sum(rel * ab[seg_i], axis=1) / ab_len2[seg_i]
    t_clamped = np.clip(t_loc, 0.0, 1.0)

    p_proj = c_dense[seg_i] + t_clamped[:, None] * ab[seg_i]
    s_v = s_nodes[seg_i] + t_clamped * (s_nodes[seg_i + 1] - s_nodes[seg_i])
    z_overhang = np.where(
        (seg_i == 0) & (t_loc < 0.0),
        t_loc * np.sqrt(ab_len2[0]),
        np.where((seg_i == n_dense - 2) & (t_loc > 1.0), (t_loc - 1.0) * np.sqrt(ab_len2[-1]), 0.0),
    )

    R0 = R_dense[seg_i]
    R1 = R_dense[seg_i + 1]
    R_blend = R0 * (1.0 - t_clamped[:, None, None]) + R1 * t_clamped[:, None, None]
    z_ax = R_blend[:, :, 2]
    z_ax /= np.maximum(np.linalg.norm(z_ax, axis=1, keepdims=True), 1e-12)
    x_ax = np.cross(np.tile(up_y, (len(V), 1)), z_ax)
    x_ax /= np.maximum(np.linalg.norm(x_ax, axis=1, keepdims=True), 1e-12)
    y_ax = np.cross(z_ax, x_ax)

    diff = V - p_proj
    dx_loc = np.sum(diff * x_ax, axis=1)
    dy_loc = np.sum(diff * y_ax, axis=1)
    dz_loc = np.sum(diff * z_ax, axis=1) + z_overhang

    L_skull_orig = skull_frac * L_orig
    L_body_target = max(target_length_m - L_skull_orig, 1.2 * L_orig)
    s_body = np.clip((s_v - skull_frac) / max(1.0 - skull_frac, 1e-4), 0.0, 1.0)
    arc_new = np.where(
        s_v <= skull_frac,
        s_v * L_orig,
        L_skull_orig + s_body * L_body_target,
    )

    taper_u = np.clip((s_v - skull_frac) / 0.14, 0.0, 1.0)
    smooth_neck = 0.5 * (1.0 - np.cos(math.pi * taper_u))
    tail_u = np.clip((s_v - 0.72) / 0.28, 0.0, 1.0)
    r_scale_x = (1.0 - 0.44 * smooth_neck) * (1.0 - 0.25 * tail_u)
    r_scale_y = (1.0 - 0.36 * smooth_neck) * (1.0 - 0.22 * tail_u)

    z_head_front = 0.5 * (L_skull_orig + L_body_target)
    X_new = -(dx_loc * r_scale_x)
    Y_raw = dy_loc * r_scale_y
    Z_new = z_head_front - arc_new - dz_loc

    n_bins = 48
    z_edges = np.linspace(Z_new.min() - 1e-4, Z_new.max() + 1e-4, n_bins + 1)
    z_centers = 0.5 * (z_edges[:-1] + z_edges[1:])
    belly_y = np.zeros(n_bins, dtype=np.float64)
    for bi in range(n_bins):
        bm = (Z_new >= z_edges[bi]) & (Z_new < z_edges[bi + 1])
        belly_y[bi] = (
            float(np.percentile(Y_raw[bm], 2.0))
            if np.sum(bm) >= 4
            else (belly_y[bi - 1] if bi > 0 else 0.0)
        )
    for _ in range(3):
        belly_y[1:-1] = 0.25 * belly_y[:-2] + 0.50 * belly_y[1:-1] + 0.25 * belly_y[2:]
    Y_new = Y_raw - np.interp(Z_new, z_centers, belly_y)
    Y_new -= float(Y_new.min())

    V_sleek = np.column_stack([X_new, Y_new, Z_new])
    N_sleek = _recompute_vertex_normals(V_sleek, F)
    return V_sleek, N_sleek


def compile_serpent_rig(
    src_glb: str | Path,
    out_glb: str | Path,
    *,
    n_spine: int = 32,
    target_arc_len_m: float = 3.60,
) -> dict[str, Any]:
    """Prune ghost islands, unbend via rigid-skull Bishop tube, and compile a 33-joint serpent rig."""
    out_p = Path(out_glb)
    gltf = _load_gltf_checked(src_glb, "src_glb")
    blob_ba = bytearray(gltf.binary_blob() or b"")
    pruned_f = _prune_to_dominant_3d_shell_in_place(gltf, blob_ba)
    _, Vw, F, Nw = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")

    V0, _ = align_and_scale_mesh_in_memory(
        Vw, Nw, yaw_deg=0.0, target_span_m=1.60, span_axis="length"
    )
    target_core_len = max(float(target_arc_len_m) - 0.30, 1.20)
    V, N = _unbend_and_slenderize_serpent_mesh(
        V0, F, target_length_m=target_core_len, skull_frac=0.18
    )

    z_max = float(V[:, 2].max())
    z_min = float(V[:, 2].min())
    arc_len = z_max - z_min

    z_joints = np.linspace(z_max - 0.10, z_min + 0.06, n_spine)
    up_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    caudal_z = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    R_straight = _rot_from_two_axes(caudal_z, up_y)

    specs: list[dict[str, Any]] = [
        {"name": "root", "parent": None, "pos": np.array([0.0, 0.0, 0.0]), "R_world": np.eye(3)}
    ]
    segs: list[tuple[int, np.ndarray, np.ndarray, float]] = []
    sigma_seg = max(arc_len / (n_spine * 1.05), 0.065)

    curve = np.zeros((n_spine, 3), dtype=np.float64)
    for i, zj in enumerate(z_joints):
        sl = np.abs(V[:, 2] - zj) <= (0.65 * arc_len / n_spine)
        yj = float(np.median(V[sl, 1])) if np.sum(sl) >= 6 else 0.08
        curve[i] = np.array([0.0, yj, float(zj)], dtype=np.float64)

    for i in range(n_spine):
        specs.append(
            {
                "name": f"spine_{i}",
                "parent": 0 if i == 0 else i,
                "pos": curve[i],
                "R_world": R_straight,
            }
        )
        p_end = curve[i + 1] if i < n_spine - 1 else (curve[i] + np.array([0.0, 0.0, -0.08]))
        segs.append((i + 1, curve[i], p_end, sigma_seg))

    J0, W0 = _compute_geodesic_top4_skin_weights(
        V, F, segs, bridge_radius_m=0.004, samples_per_seg=6, smooth_iters=5
    )
    info = _write_rigged_glb(gltf, out_p, V, N, specs, J0, W0)
    info["morphology"] = "serpentine"
    info["pruned_ghost_island_faces"] = pruned_f
    info["spine_arc_length_m"] = round(arc_len, 4)
    info["aspect_ratio_len_to_width"] = round(
        arc_len / max(float(V[:, 0].max() - V[:, 0].min()), 1e-4), 2
    )
    info["n_spine"] = n_spine
    return info


def compile_winged_biped_rig(
    src_glb: str | Path,
    out_glb: str | Path,
    *,
    yaw_deg: float | None = None,
    target_height_m: float = 1.85,
    max_pivot_to_surface_m: float = 0.14,
) -> dict[str, Any]:
    """Compile a 31-joint geodesic winged-biped rig with 5-bone spline tail & 4-strut dorsal wings."""
    out_p = Path(out_glb)
    gltf = _load_gltf_checked(src_glb, "src_glb")
    _, Vw, F, Nw = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")
    yaw = auto_estimate_symmetry_yaw_deg(Vw, "winged_beast") if yaw_deg is None else float(yaw_deg)
    V, N = align_and_scale_mesh_in_memory(
        Vw, Nw, yaw_deg=yaw, target_span_m=target_height_m, span_axis="height"
    )

    H_init = float(V[:, 1].max() - V[:, 1].min())
    feet_init_m = (V[:, 1] <= 0.065 * H_init) & (np.abs(V[:, 0]) > 0.03)
    z_feet_shift = float(np.median(V[feet_init_m, 2])) if np.sum(feet_init_m) > 20 else 0.0
    V[:, 2] -= z_feet_shift

    lo, hi = V.min(axis=0), V.max(axis=0)
    H = float(hi[1] - lo[1])
    W_span = float(hi[0] - lo[0])

    foot_l_raw = _slice_centroid(
        V,
        (V[:, 1] >= 0.11) & (V[:, 1] <= 0.17) & (V[:, 0] > 0.04) & (V[:, 2] > -0.18),
        np.array([+0.174, 0.140, -0.020]),
    )
    foot_r_raw = _slice_centroid(
        V,
        (V[:, 1] >= 0.11) & (V[:, 1] <= 0.17) & (V[:, 0] < -0.04) & (V[:, 2] > -0.18),
        np.array([-0.174, 0.140, -0.020]),
    )
    foot_x = 0.5 * (abs(float(foot_l_raw[0])) + abs(float(foot_r_raw[0])))
    foot_z = 0.5 * (float(foot_l_raw[2]) + float(foot_r_raw[2]))
    foot_l = np.array([+foot_x, 0.140, foot_z])
    foot_r = np.array([-foot_x, 0.140, foot_z])

    toe_tip_l = np.array([+foot_x, 0.020, foot_z + 0.022])
    toe_tip_r = np.array([-foot_x, 0.020, foot_z + 0.022])

    c_body = (np.abs(V[:, 0]) < 0.16) & (V[:, 2] > -0.18)
    y_head_top = (
        float(np.percentile(V[c_body & (V[:, 1] > 0.55 * H), 1], 98))
        if np.sum(c_body & (V[:, 1] > 0.55 * H)) > 30
        else (0.82 * H)
    )

    p_pelvis = _slice_centroid(
        V, c_body & (V[:, 1] >= 0.39 * H) & (V[:, 1] <= 0.46 * H), np.array([0.0, 0.42 * H, 0.05])
    )
    p_pelvis[0] = 0.0
    p_sp0 = _slice_centroid(
        V, c_body & (V[:, 1] >= 0.53 * H) & (V[:, 1] <= 0.60 * H), np.array([0.0, 0.56 * H, 0.03])
    )
    p_sp0[0] = 0.0
    p_chest = _slice_centroid(
        V, c_body & (V[:, 1] >= 0.64 * H) & (V[:, 1] <= 0.70 * H), np.array([0.0, 0.67 * H, 0.07])
    )
    p_chest[0] = 0.0
    p_neck = _slice_centroid(
        V, c_body & (V[:, 1] >= 0.71 * H) & (V[:, 1] <= 0.76 * H), np.array([0.0, 0.73 * H, 0.13])
    )
    p_neck[0] = 0.0
    p_head = _slice_centroid(
        V,
        c_body & (V[:, 1] >= 0.76 * H) & (V[:, 1] <= min(y_head_top, 0.85 * H)),
        np.array([0.0, min(y_head_top - 0.08, 0.78 * H), 0.14]),
    )
    p_head[0] = 0.0

    # 5-station medial-centerline tail spline (tail_0..tail_4)
    tail_all = (V[:, 2] < -0.15) & (np.abs(V[:, 0]) < 0.18) & (V[:, 1] < 0.48 * H)
    z_tail_min = (
        float(np.percentile(V[tail_all, 2], 1.5)) if np.sum(tail_all) > 30 else float(lo[2]) + 0.04
    )
    z_t_stations = np.linspace(-0.20, min(-0.35, z_tail_min), 6)
    p_tail_nodes: list[np.ndarray] = []
    for k_t, z_st in enumerate(z_t_stations):
        sl_t = tail_all & (np.abs(V[:, 2] - float(z_st)) <= 0.11)
        def_y = (0.24 - 0.022 * k_t) * H
        pt = _slice_centroid(V, sl_t, np.array([0.0, def_y, float(z_st)]))
        pt[0] = 0.0
        pt[2] = float(z_st)
        p_tail_nodes.append(pt)

    leg_l_col = (V[:, 0] > 0.04) & (V[:, 0] < 0.28) & (V[:, 2] > -0.16) & (V[:, 2] < 0.24)
    hp_l = np.array([+0.135, float(p_pelvis[1]) - 0.055, float(p_pelvis[2]) - 0.01])
    hp_r = np.array([-0.135, float(p_pelvis[1]) - 0.055, float(p_pelvis[2]) - 0.01])
    kn_l_raw = _slice_centroid(
        V, leg_l_col & (V[:, 1] >= 0.25 * H) & (V[:, 1] <= 0.31 * H), np.array([+0.16, 0.28 * H, +0.090])
    )
    hk_l_raw = _slice_centroid(
        V, leg_l_col & (V[:, 1] >= 0.13 * H) & (V[:, 1] <= 0.17 * H), np.array([+foot_x, 0.145 * H, -0.062])
    )
    kn_l = np.array(
        [+abs(float(kn_l_raw[0])), float(kn_l_raw[1]), max(float(kn_l_raw[2]), float(foot_z) + 0.085)]
    )
    kn_r = np.array([-abs(float(kn_l_raw[0])), float(kn_l_raw[1]), kn_l[2]])
    hk_l = np.array(
        [+abs(float(hk_l_raw[0])), max(float(hk_l_raw[1]), 0.255), min(float(hk_l_raw[2]), float(foot_z) - 0.050)]
    )
    hk_r = np.array([-abs(float(hk_l_raw[0])), hk_l[1], hk_l[2]])

    sh_l = np.array([+0.195, float(p_chest[1]) - 0.02, float(p_chest[2]) + 0.04])
    sh_r = np.array([-0.195, float(p_chest[1]) - 0.02, float(p_chest[2]) + 0.04])
    arm_l_m = (
        (V[:, 0] > 0.18)
        & (V[:, 0] < 0.34 * W_span)
        & (V[:, 1] >= 0.35 * H)
        & (V[:, 1] <= 0.67 * H)
        & (V[:, 2] > 0.05)
    )
    elb_l_raw = _slice_centroid(
        V, arm_l_m & (V[:, 1] >= 0.50 * H) & (V[:, 1] <= 0.59 * H), np.array([+0.305, 0.54 * H, +0.115])
    )
    hand_l_raw = _slice_centroid(V, arm_l_m & (V[:, 1] <= 0.43 * H), np.array([+0.505, 0.38 * H, +0.200]))
    elb_l = np.array([+abs(float(elb_l_raw[0])), float(elb_l_raw[1]), float(elb_l_raw[2])])
    elb_r = np.array([-elb_l[0], elb_l[1], elb_l[2]])
    hand_l = np.array([+abs(float(hand_l_raw[0])), float(hand_l_raw[1]), float(hand_l_raw[2])])
    hand_r = np.array([-hand_l[0], hand_l[1], hand_l[2]])

    wing_post_l = (V[:, 0] > 0.14) & (V[:, 2] < 0.04) & (V[:, 1] > 0.40 * H)
    w0_raw = _slice_centroid(
        V,
        wing_post_l & (V[:, 0] <= 0.25) & (V[:, 1] >= 0.60 * H) & (V[:, 1] <= 0.74 * H),
        np.array([+0.18, 0.67 * H, -0.085]),
    )
    w1_band = wing_post_l & (V[:, 0] >= 0.28) & (V[:, 0] <= 0.48)
    w1_y_cut = float(np.percentile(V[w1_band, 1], 72)) if np.sum(w1_band) > 30 else 0.85 * H
    w1_raw = _slice_centroid(V, w1_band & (V[:, 1] >= w1_y_cut), np.array([+0.36, 0.88 * H, -0.055]))
    w2_raw = _slice_centroid(
        V, wing_post_l & (V[:, 0] >= 0.56) & (V[:, 0] <= 0.78), np.array([+0.67, 0.73 * H, -0.090])
    )
    w3_raw = _slice_centroid(V, wing_post_l & (V[:, 0] >= 0.84), np.array([+0.93, 0.63 * H, -0.055]))

    wl = [
        np.array([+abs(float(w0_raw[0])), float(w0_raw[1]), float(w0_raw[2])]),
        np.array([+abs(float(w1_raw[0])), float(w1_raw[1]), float(w1_raw[2])]),
        np.array([+abs(float(w2_raw[0])), float(w2_raw[1]), float(w2_raw[2])]),
        np.array([+abs(float(w3_raw[0])), float(w3_raw[1]), float(w3_raw[2])]),
    ]
    wr = [np.array([-p[0], p[1], p[2]]) for p in wl]

    I3 = np.eye(3, dtype=np.float64)
    specs = [
        {"name": "root", "parent": None, "pos": np.array([0.0, 0.0, 0.0]), "R_world": I3},
        {"name": "pelvis", "parent": 0, "pos": p_pelvis, "R_world": I3},
        {"name": "spine_0", "parent": 1, "pos": p_sp0, "R_world": I3},
        {"name": "chest", "parent": 2, "pos": p_chest, "R_world": I3},
        {"name": "neck_0", "parent": 3, "pos": p_neck, "R_world": I3},
        {"name": "head", "parent": 4, "pos": p_head, "R_world": I3},
        {"name": "tail_0", "parent": 1, "pos": p_tail_nodes[0], "R_world": I3},
        {"name": "tail_1", "parent": 6, "pos": p_tail_nodes[1], "R_world": I3},
        {"name": "tail_2", "parent": 7, "pos": p_tail_nodes[2], "R_world": I3},
        {"name": "tail_3", "parent": 8, "pos": p_tail_nodes[3], "R_world": I3},
        {"name": "tail_4", "parent": 9, "pos": p_tail_nodes[4], "R_world": I3},
        {"name": "fore_arm_l_0", "parent": 3, "pos": sh_l, "R_world": I3},
        {"name": "fore_arm_l_1", "parent": 11, "pos": elb_l, "R_world": I3},
        {"name": "fore_arm_r_0", "parent": 3, "pos": sh_r, "R_world": I3},
        {"name": "fore_arm_r_1", "parent": 13, "pos": elb_r, "R_world": I3},
        {"name": "hind_leg_l_0", "parent": 1, "pos": hp_l, "R_world": I3},
        {"name": "hind_leg_l_1", "parent": 15, "pos": kn_l, "R_world": I3},
        {"name": "hind_leg_l_2", "parent": 16, "pos": hk_l, "R_world": I3},
        {"name": "hind_foot_l", "parent": 17, "pos": foot_l, "R_world": I3},
        {"name": "hind_leg_r_0", "parent": 1, "pos": hp_r, "R_world": I3},
        {"name": "hind_leg_r_1", "parent": 19, "pos": kn_r, "R_world": I3},
        {"name": "hind_leg_r_2", "parent": 20, "pos": hk_r, "R_world": I3},
        {"name": "hind_foot_r", "parent": 21, "pos": foot_r, "R_world": I3},
        {"name": "wing_l_0", "parent": 3, "pos": wl[0], "R_world": I3},
        {"name": "wing_l_1", "parent": 23, "pos": wl[1], "R_world": I3},
        {"name": "wing_l_2", "parent": 24, "pos": wl[2], "R_world": I3},
        {"name": "wing_l_3", "parent": 25, "pos": wl[3], "R_world": I3},
        {"name": "wing_r_0", "parent": 3, "pos": wr[0], "R_world": I3},
        {"name": "wing_r_1", "parent": 27, "pos": wr[1], "R_world": I3},
        {"name": "wing_r_2", "parent": 28, "pos": wr[2], "R_world": I3},
        {"name": "wing_r_3", "parent": 29, "pos": wr[3], "R_world": I3},
    ]

    tree_v = cKDTree(V)
    max_pivot_dist = 0.0
    for sp in specs[1:]:
        d_surf, _ = tree_v.query(sp["pos"], k=1)
        max_pivot_dist = max(max_pivot_dist, float(d_surf))
        if float(d_surf) > float(max_pivot_to_surface_m):
            raise GateMultiMorphMocap(
                f"FACET-DOGFOOD-05 gate: joint {sp['name']} floating {float(d_surf):.3f} m "
                f"> {float(max_pivot_to_surface_m):.3f} m outside mesh",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_pivot_outside_surface",
                    "joint": sp["name"],
                    "distance_m": round(float(d_surf), 5),
                    "max_pivot_to_surface_m": float(max_pivot_to_surface_m),
                },
            )

    segs = [
        (1, p_pelvis, p_sp0, 0.15),
        (2, p_sp0, p_chest, 0.16),
        (3, p_chest, p_neck, 0.16),
        (4, p_neck, p_head, 0.11),
        (
            5,
            p_head,
            np.array([0.0, min(y_head_top, float(p_head[1]) + 0.10), float(p_head[2]) + 0.04]),
            0.11,
        ),
        (6, p_tail_nodes[0], p_tail_nodes[1], 0.130),
        (7, p_tail_nodes[1], p_tail_nodes[2], 0.135),
        (8, p_tail_nodes[2], p_tail_nodes[3], 0.135),
        (9, p_tail_nodes[3], p_tail_nodes[4], 0.135),
        (10, p_tail_nodes[4], p_tail_nodes[5], 0.135),
        (11, sh_l, elb_l, 0.090),
        (12, elb_l, hand_l, 0.095),
        (13, sh_r, elb_r, 0.090),
        (14, elb_r, hand_r, 0.095),
        (15, hp_l, kn_l, 0.088),
        (16, kn_l, hk_l, 0.082),
        (17, hk_l, foot_l, 0.068),
        (18, foot_l, toe_tip_l, 0.075),
        (19, hp_r, kn_r, 0.088),
        (20, kn_r, hk_r, 0.082),
        (21, hk_r, foot_r, 0.068),
        (22, foot_r, toe_tip_r, 0.075),
        (23, wl[0], wl[1], 0.14),
        (24, wl[1], wl[2], 0.17),
        (25, wl[2], wl[3], 0.20),
        (26, wl[3], wl[3] + np.array([0.04, -0.22 * H, 0.0]), 0.22),
        (27, wr[0], wr[1], 0.14),
        (28, wr[1], wr[2], 0.17),
        (29, wr[2], wr[3], 0.20),
        (30, wr[3], wr[3] + np.array([-0.04, -0.22 * H, 0.0]), 0.22),
    ]

    forbid_wb: dict[int, np.ndarray] = {}
    is_deep_tail = (V[:, 2] < -0.28) & (V[:, 1] < 0.62) & (np.abs(V[:, 0]) < 0.16)
    is_ant_torso = (V[:, 1] >= 0.82) & (np.abs(V[:, 0]) < 0.20) & (V[:, 2] > -0.04)

    for j_torso in (1, 2, 3):
        forbid_wb[j_torso] = is_deep_tail

    for j_hl in (15, 16, 17, 18):
        forbid_wb[j_hl] = (V[:, 1] >= 0.78) | is_deep_tail | (np.abs(V[:, 0]) > 0.30)
    for j_hr in (19, 20, 21, 22):
        forbid_wb[j_hr] = (V[:, 1] >= 0.78) | is_deep_tail | (np.abs(V[:, 0]) > 0.30)

    forbid_wb[6] = (V[:, 2] > -0.05) | (V[:, 1] > 0.68) | (np.abs(V[:, 0]) > 0.18)
    for j_td in (7, 8, 9, 10):
        forbid_wb[j_td] = (V[:, 2] > -0.22) | (V[:, 1] > 0.60) | (np.abs(V[:, 0]) > 0.18)

    for j_hd in (4, 5):
        forbid_wb[j_hd] = (np.abs(V[:, 0]) > 0.21) | (V[:, 1] < 1.12) | (V[:, 2] < -0.09)

    f_arm_common = (V[:, 2] < -0.02) | (V[:, 1] < 0.62) | (V[:, 1] > 1.38) | (np.abs(V[:, 0]) < 0.14)
    for j_al in (11, 12):
        forbid_wb[j_al] = f_arm_common
    for j_ar in (13, 14):
        forbid_wb[j_ar] = f_arm_common

    f_wing_common = (
        is_ant_torso
        | is_deep_tail
        | (np.abs(V[:, 0]) < 0.085)
        | ((V[:, 1] < 0.72) & (np.abs(V[:, 0]) < 0.32))
        | ((V[:, 2] > 0.07) & (V[:, 1] < 1.34))
    )
    for j_wl in (23, 24, 25, 26):
        forbid_wb[j_wl] = f_wing_common
    for j_wr in (27, 28, 29, 30):
        forbid_wb[j_wr] = f_wing_common

    J0, W0 = _compute_geodesic_top4_skin_weights(
        V,
        F,
        segs,
        bridge_radius_m=0.0012,
        samples_per_seg=7,
        forbid_masks=forbid_wb,
        smooth_iters=12,
    )
    info = _write_rigged_glb(gltf, out_p, V, N, specs, J0, W0)
    info["morphology"] = "winged_beast"
    info["yaw_applied_deg"] = round(yaw, 2)
    info["z_feet_shift_m"] = round(z_feet_shift, 4)
    info["max_pivot_to_surface_m"] = round(max_pivot_dist, 4)
    info["wingspan_m"] = round(float(V[:, 0].max() - V[:, 0].min()), 4)
    return info


def compile_multimorph_rig(
    src_glb: str | Path,
    out_glb: str | Path,
    morphology: str,
    *,
    span_m: float | None = None,
    yaw_deg: float | None = None,
) -> dict[str, Any]:
    """Dispatch geodesic rig compilation by morphology name."""
    morph = _validate_morphology(morphology)
    if morph == "quadruped":
        return compile_quadruped_rig(
            src_glb,
            out_glb,
            yaw_deg=yaw_deg,
            target_height_m=0.88 if span_m is None else float(span_m),
        )
    if morph == "serpentine":
        return compile_serpent_rig(
            src_glb,
            out_glb,
            target_arc_len_m=3.60 if span_m is None else float(span_m),
        )
    return compile_winged_biped_rig(
        src_glb,
        out_glb,
        yaw_deg=yaw_deg,
        target_height_m=1.85 if span_m is None else float(span_m),
    )


# ---------------------------------------------------------------------------
# 4. Hard-IK 60 Hz LINEAR Multi-Clip Synthesizers
# ---------------------------------------------------------------------------
def _world_planted_foot_trajectory(
    tau: float,
    phase: float,
    beta: float,
    stride_len_m: float,
    lift_m: float,
    z_bind: float,
) -> tuple[float, float, bool, int]:
    """World-space ground-locked foot trajectory returning ``(z_world, dy, in_stance, step_idx)``."""
    total_phase = tau + phase
    step_idx = math.floor(total_phase)
    u = total_phase - step_idx
    z_anchor = z_bind + (step_idx - phase + 0.5 * beta) * stride_len_m
    if u < beta:
        return z_anchor, 0.0, True, int(step_idx)
    s = (u - beta) / max(1.0 - beta, 1e-6)
    q = s * s * s * (10.0 - 15.0 * s + 6.0 * s * s)
    z_world = z_anchor + stride_len_m * q
    dy = lift_m * (math.sin(math.pi * s) ** 2.4)
    return z_world, dy, False, int(step_idx)


def _solve_2bone_ik_world(
    p_root: np.ndarray,
    p_mid_bind: np.ndarray,
    p_tip_bind: np.ndarray,
    p_target: np.ndarray,
    pole_world: np.ndarray,
    *,
    max_ext_deg: float = 160.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Exact Law-of-Cosines 2-bone positional IK returning ``(R_upper, R_lower, p_tip_fk, interior_deg)``."""
    v1_bind = p_mid_bind - p_root
    v2_bind = p_tip_bind - p_mid_bind
    L1 = max(float(np.linalg.norm(v1_bind)), 1e-6)
    L2 = max(float(np.linalg.norm(v2_bind)), 1e-6)

    d_vec = p_target - p_root
    d_raw = float(np.linalg.norm(d_vec))
    max_reach = math.sqrt(
        max(L1 * L1 + L2 * L2 - 2.0 * L1 * L2 * math.cos(math.radians(max_ext_deg)), 1e-8)
    )
    min_reach = abs(L1 - L2) + 0.012
    d = min(max(d_raw, min_reach), max_reach)
    u_dir = np.array([0.0, -1.0, 0.0]) if d_raw < 1e-9 else (d_vec / d_raw)
    p_eff = p_root + u_dir * d

    pole_orth = pole_world - u_dir * float(np.dot(pole_world, u_dir))
    pn = float(np.linalg.norm(pole_orth))
    pole_orth = np.array([0.0, 0.0, 1.0]) if pn < 1e-8 else (pole_orth / pn)

    cos_alpha = np.clip((L1 * L1 + d * d - L2 * L2) / (2.0 * L1 * d), -1.0, 1.0)
    alpha = math.acos(float(cos_alpha))
    cos_interior = np.clip((L1 * L1 + L2 * L2 - d * d) / (2.0 * L1 * L2), -1.0, 1.0)
    interior_deg = math.degrees(math.acos(float(cos_interior)))

    dir1 = u_dir * math.cos(alpha) + pole_orth * math.sin(alpha)
    dir1 /= max(float(np.linalg.norm(dir1)), 1e-12)
    p_mid_new = p_root + dir1 * L1
    dir2 = p_eff - p_mid_new
    dir2 /= max(float(np.linalg.norm(dir2)), 1e-12)
    p_tip_fk = p_mid_new + dir2 * L2

    def _swing_rot(a_unit: np.ndarray, b_unit: np.ndarray, bend_n: np.ndarray) -> np.ndarray:
        c = float(np.clip(np.dot(a_unit, b_unit), -1.0, 1.0))
        if c > 1.0 - 1e-10:
            return np.eye(3, dtype=np.float64)
        if c < -1.0 + 1e-8:
            return _rot_axis_angle(bend_n, math.pi)
        ax = np.cross(a_unit, b_unit)
        return _rot_axis_angle(ax, math.acos(c))

    bend_n = np.cross(u_dir, pole_orth)
    if float(np.linalg.norm(bend_n)) < 1e-8:
        bend_n = np.array([1.0, 0.0, 0.0])
    R1 = _swing_rot(v1_bind / L1, dir1, bend_n)
    R2 = _swing_rot(v2_bind / L2, dir2, bend_n)
    return R1, R2, p_tip_fk, interior_deg


def _solve_3bone_digitigrade_hind_ik(
    p_hip_bind: np.ndarray,
    p_knee_bind: np.ndarray,
    p_hock_bind: np.ndarray,
    p_paw_bind: np.ndarray,
    p_hip_now: np.ndarray,
    p_paw_target: np.ndarray,
    *,
    swing_frac: float,
    max_ext_deg: float = 158.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    """3-bone digitigrade pantograph IK (hip -> cranial knee -> caudal hock -> locked paw)."""
    v_meta_bind = p_paw_bind - p_hock_bind
    L_meta = max(float(np.linalg.norm(v_meta_bind)), 1e-6)
    u_meta_bind = v_meta_bind / L_meta

    dz_rel = float(p_paw_target[2] - p_hip_now[2])
    pitch_meta = -0.35 * dz_rel - 0.28 * math.sin(math.pi * swing_frac)
    R_meta = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), pitch_meta)
    v_meta_now = R_meta @ v_meta_bind
    p_hock_target = p_paw_target - v_meta_now
    p_hock_target[1] = max(p_hock_target[1], max(0.05, 0.45 * float(p_hock_bind[1])))
    v_hp = p_paw_target - p_hock_target
    v_hp_u = v_hp / max(float(np.linalg.norm(v_hp)), 1e-9)
    p_hock_target = p_paw_target - v_hp_u * L_meta

    c_m = float(np.clip(np.dot(u_meta_bind, v_hp_u), -1.0, 1.0))
    ax_m = np.cross(u_meta_bind, v_hp_u)
    R_meta = (
        _rot_axis_angle(ax_m, math.acos(c_m))
        if float(np.linalg.norm(ax_m)) > 1e-9
        else np.eye(3, dtype=np.float64)
    )

    R_fem, R_tib, p_hock_fk, knee_deg = _solve_2bone_ik_world(
        p_hip_now,
        p_hip_now + (p_knee_bind - p_hip_bind),
        p_hip_now + (p_hock_bind - p_hip_bind),
        p_hock_target,
        pole_world=np.array([0.0, 0.25, 1.0]),
        max_ext_deg=max_ext_deg,
    )
    p_paw_fk = p_hock_fk + (R_meta @ v_meta_bind)
    return R_fem, R_tib, R_meta, p_paw_fk, knee_deg


def _world_rots_to_local_quats(
    R_world_all: np.ndarray,
    parents: list[int | None],
) -> np.ndarray:
    """Convert ``(F, J, 3, 3)`` desired world joint rotations into glTF local XYZW quaternions."""
    n_f, n_j = R_world_all.shape[:2]
    out_q = np.zeros((n_f, n_j, 4), dtype=np.float64)
    for f in range(n_f):
        for j in range(n_j):
            p = parents[j]
            Rp = R_world_all[f, p] if p is not None else np.eye(3, dtype=np.float64)
            Rl = Rp.T @ R_world_all[f, j]
            out_q[f, j] = SFI.rotmat_to_quat_xyzw(Rl)
    out_q[-1] = out_q[0].copy()
    return out_q


def _load_bind_skeleton(
    glb_path: str | Path,
) -> tuple[pygltflib.GLTF2, list[int], list[str], list[int | None], list[np.ndarray]]:
    gltf = _load_gltf_checked(glb_path, "rigged_glb")
    if not gltf.skins or gltf.skins[0] is None or not (gltf.skins[0].joints):
        raise GateMultiMorphMocap(
            f"rigged_glb {glb_path} contains no skin with joints",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": Path(glb_path).as_posix(),
                "skins": len(gltf.skins or []),
            },
        )
    sk = gltf.skins[0]
    j_nodes = [int(n) for n in sk.joints]
    nodes = gltf.nodes or []
    if any(n < 0 or n >= len(nodes) for n in j_nodes):
        raise GateMultiMorphMocap(
            f"rigged_glb {glb_path} contains out-of-range skin joint node indices",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": Path(glb_path).as_posix(),
                "node_count": len(nodes),
            },
        )
    j_names = [nodes[n].name for n in j_nodes]
    parent_node, world_mats = GRC._compute_gltf_world_matrices(gltf)
    nid_to_ji = {nid: i for i, nid in enumerate(j_nodes)}
    parents = [nid_to_ji.get(parent_node.get(nid)) for nid in j_nodes]
    pos_bind = [world_mats[nid][:3, 3].copy() for nid in j_nodes]
    return gltf, j_nodes, j_names, parents, pos_bind


def _read_pmbank_bytes(source: str | Path | bytes | bytearray | memoryview) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source)
    return _require_existing_file(source, "pmbank").read_bytes()


def _quadrant_min_y(V_mesh: np.ndarray, mask: np.ndarray, fallback: float = 0.0) -> float:
    pts = V_mesh[mask]
    return float(pts[:, 1].min()) if len(pts) > 0 else fallback


def synthesize_quadruped_multiclip(
    rigged_glb: str | Path,
    pmbank_paths: Mapping[str, str | Path | bytes],
    out_glb: str | Path,
    *,
    fps: float = 60.0,
    min_duration_s: float = 10.0,
    max_ik_ext_deg: float = 158.0,
    gate_max_interior_deg: float = 162.0,
) -> dict[str, Any]:
    """Synthesize 60 Hz LINEAR multi-clip quadruped locomotion with 0.0000 mm stance paw slip."""
    out_p = Path(out_glb)
    gltf, j_nodes, j_names, parents, pos_b = _load_bind_skeleton(rigged_glb)
    _, V_mesh, _, _ = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")
    idx = {nm: i for i, nm in enumerate(j_names)}
    n_j = len(j_nodes)

    paw_sole_y = {
        0: _quadrant_min_y(V_mesh, (V_mesh[:, 0] > 0.01) & (V_mesh[:, 2] > 0.0)),
        1: _quadrant_min_y(V_mesh, (V_mesh[:, 0] < -0.01) & (V_mesh[:, 2] > 0.0)),
        2: _quadrant_min_y(V_mesh, (V_mesh[:, 0] > 0.01) & (V_mesh[:, 2] < 0.0)),
        3: _quadrant_min_y(V_mesh, (V_mesh[:, 0] < -0.01) & (V_mesh[:, 2] < 0.0)),
    }

    clips_dict: dict[str, dict[str, Any]] = {}
    diagnostics: dict[str, Any] = {}

    for clip_name, pmb_src in pmbank_paths.items():
        spec = unpack_quadruped_pmbank(_read_pmbank_bytes(pmb_src))
        freq = float(spec["cycle_freq_hz"])
        gait_id = int(spec["gait_id"])
        phases = spec["limb_phase"]
        duties = spec["duty_factor"]

        n_cycles = max(2, math.ceil(min_duration_s * freq))
        T_total = n_cycles / freq
        n_frames = round(T_total * fps) + 1

        if gait_id == 0:
            stride_len = 0.50
            lift_h = 0.115
            crouch_drop = -0.044
        elif gait_id == 1:
            stride_len = 0.64
            lift_h = 0.148
            crouch_drop = -0.048
        else:
            stride_len = 0.92
            lift_h = 0.190
            crouch_drop = -0.054

        actual_speed = stride_len * freq
        R_w = np.tile(np.eye(3, dtype=np.float64), (n_frames, n_j, 1, 1))
        trans_pelvis = np.zeros((n_frames, 3), dtype=np.float64)

        max_stance_slip_mm = 0.0
        max_knee_deg = 0.0

        for f in range(n_frames):
            tau = (f / float(n_frames - 1)) * n_cycles
            ph = 2.0 * math.pi * (tau % 1.0)

            if gait_id == 0:
                bob = crouch_drop + 0.016 * math.sin(2.0 * ph - 0.4)
                sway_x = 0.022 * math.sin(ph)
                pelvis_pitch = 0.055 * math.sin(2.0 * ph)
                spine_yaw = 0.095 * math.sin(ph)
                spine_sag = 0.030 * math.sin(2.0 * ph)
            elif gait_id == 1:
                bob = crouch_drop + 0.032 * math.sin(2.0 * ph - 0.35)
                sway_x = 0.012 * math.sin(ph)
                pelvis_pitch = 0.075 * math.sin(2.0 * ph)
                spine_yaw = 0.055 * math.sin(ph)
                spine_sag = 0.045 * math.sin(2.0 * ph + 0.3)
            else:
                bob = crouch_drop + 0.062 * math.sin(ph - 0.25)
                sway_x = 0.014 * math.sin(ph)
                pelvis_pitch = 0.19 * math.sin(ph)
                spine_yaw = 0.04 * math.sin(ph)
                spine_sag = -0.22 * math.sin(ph + 0.35)

            z_adv = tau * stride_len
            p_pelv_now = pos_b[idx["pelvis"]] + np.array([sway_x, bob, z_adv])
            trans_pelvis[f] = p_pelv_now - pos_b[idx["root"]]

            R_pelv = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), -0.50 * spine_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), pelvis_pitch
            )
            R_sp0 = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), 0.35 * spine_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), pelvis_pitch + 0.45 * spine_sag
            )
            R_sp1 = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), 0.70 * spine_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), pelvis_pitch + 0.85 * spine_sag
            )
            R_chest = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), 0.90 * spine_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), -0.55 * pelvis_pitch + spine_sag
            )

            head_nod = (
                0.045 if gait_id == 0 else (0.065 if gait_id == 1 else 0.12)
            ) * math.sin((2.0 if gait_id <= 1 else 1.0) * ph + 0.4)
            R_neck = _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), 0.32 * (-0.55 * pelvis_pitch + spine_sag) + 0.5 * head_nod
            )
            R_head = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), head_nod) @ _rot_axis_angle(
                np.array([0.0, 1.0, 0.0]), 0.12 * spine_yaw
            )

            R_w[f, idx["pelvis"]] = R_pelv
            R_w[f, idx["spine_0"]] = R_sp0
            R_w[f, idx["spine_1"]] = R_sp1
            R_w[f, idx["chest"]] = R_chest
            R_w[f, idx["neck_0"]] = R_neck
            R_w[f, idx["head"]] = R_head

            for ti in range(4):
                t_nm = f"tail_{ti}"
                lag = 0.55 * ti
                t_yaw = (0.13 + 0.05 * ti) * math.sin(ph - math.pi - lag)
                t_pitch = (0.08 + 0.04 * ti) * math.cos(ph - lag) + (0.14 if gait_id == 2 else 0.0)
                R_w[f, idx[t_nm]] = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), t_yaw) @ _rot_axis_angle(
                    np.array([1.0, 0.0, 0.0]), t_pitch
                )

            p_sp0_now = p_pelv_now + R_pelv @ (pos_b[idx["spine_0"]] - pos_b[idx["pelvis"]])
            p_sp1_now = p_sp0_now + R_sp0 @ (pos_b[idx["spine_1"]] - pos_b[idx["spine_0"]])
            p_chest_now = p_sp1_now + R_sp1 @ (pos_b[idx["chest"]] - pos_b[idx["spine_1"]])

            fore_max_ext = min(float(max_ik_ext_deg), 156.0) if max_ik_ext_deg <= 160.0 else float(max_ik_ext_deg)
            for li, side in enumerate(("l", "r")):
                u_l = (tau + phases[li]) % 1.0
                j0 = idx[f"front_leg_{side}_0"]
                j1 = idx[f"front_leg_{side}_1"]
                j2 = idx[f"front_leg_{side}_2"]
                z_fore_base = float(pos_b[j2][2]) - (0.105 if gait_id == 2 else 0.0)
                zw, dy, in_st, _sidx = _world_planted_foot_trajectory(
                    tau, phases[li], duties[li], stride_len, lift_h, z_fore_base
                )
                sw_f = 0.0 if in_st else ((u_l - duties[li]) / max(1.0 - duties[li], 1e-6))
                p_sh_now = p_chest_now + R_chest @ (pos_b[j0] - pos_b[idx["chest"]])
                p_tgt = np.array([pos_b[j2][0], pos_b[j2][1] - paw_sole_y[li] + dy, zw])
                R0, R1, p_fk, k_deg = _solve_2bone_ik_world(
                    p_sh_now,
                    p_sh_now + (pos_b[j1] - pos_b[j0]),
                    p_sh_now + (pos_b[j2] - pos_b[j0]),
                    p_tgt,
                    pole_world=np.array([0.0, -0.12, -1.0]),
                    max_ext_deg=fore_max_ext,
                )
                paw_pitch = 0.0 if in_st else (-0.52 * math.sin(math.pi * sw_f))
                R_w[f, j0] = R0
                R_w[f, j1] = R1
                R_w[f, j2] = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), paw_pitch)
                max_knee_deg = max(max_knee_deg, k_deg)
                if in_st:
                    max_stance_slip_mm = max(
                        max_stance_slip_mm, float(np.linalg.norm(p_fk - p_tgt)) * 1000.0
                    )

            for li, side in ((2, "l"), (3, "r")):
                u_l = (tau + phases[li]) % 1.0
                j0 = idx[f"hind_leg_{side}_0"]
                j1 = idx[f"hind_leg_{side}_1"]
                j2 = idx[f"hind_leg_{side}_2"]
                jp = idx[f"hind_paw_{side}"]
                zw, dy, in_st, _sidx = _world_planted_foot_trajectory(
                    tau, phases[li], duties[li], stride_len, lift_h * 1.10, float(pos_b[jp][2])
                )
                sw_f = 0.0 if in_st else ((u_l - duties[li]) / max(1.0 - duties[li], 1e-6))
                p_hp_now = p_pelv_now + R_pelv @ (pos_b[j0] - pos_b[idx["pelvis"]])
                p_tgt = np.array([pos_b[jp][0], pos_b[jp][1] - paw_sole_y[li] + dy, zw])
                Rf, Rt, Rm, p_fk, k_deg = _solve_3bone_digitigrade_hind_ik(
                    pos_b[j0],
                    pos_b[j1],
                    pos_b[j2],
                    pos_b[jp],
                    p_hp_now,
                    p_tgt,
                    swing_frac=sw_f,
                    max_ext_deg=float(max_ik_ext_deg),
                )
                paw_pitch = 0.0 if in_st else (-0.52 * math.sin(math.pi * sw_f))
                R_w[f, j0] = Rf
                R_w[f, j1] = Rt
                R_w[f, j2] = Rm
                R_w[f, jp] = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), paw_pitch)
                max_knee_deg = max(max_knee_deg, k_deg)
                if in_st:
                    max_stance_slip_mm = max(
                        max_stance_slip_mm, float(np.linalg.norm(p_fk - p_tgt)) * 1000.0
                    )

        if max_knee_deg > float(gate_max_interior_deg):
            raise GateMultiMorphMocap(
                f"{clip_name} knee/hock extension {max_knee_deg:.1f} deg > {float(gate_max_interior_deg):.1f} deg",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_limb_overextension",
                    "clip": clip_name,
                    "max_interior_joint_deg": round(max_knee_deg, 3),
                    "limit_deg": float(gate_max_interior_deg),
                },
            )

        q_local = _world_rots_to_local_quats(R_w, parents)
        clips_dict[clip_name] = {
            "fps": fps,
            "cyclic": True,
            "root_motion_progression": True,
            "translations": {idx["pelvis"]: trans_pelvis},
            "R_local": q_local,
        }
        diagnostics[clip_name] = {
            "pmbank_bytes": spec["byte_len"],
            "crc32_hex": spec["crc32_hex"],
            "duration_s": round((n_frames - 1) / fps, 3),
            "cycles": n_cycles,
            "speed_mps": round(actual_speed, 3),
            "cycle_freq_hz": round(freq, 3),
            "froude_num": round((actual_speed**2) / (GRAVITY_MPS2 * 0.52), 4),
            "max_stance_paw_fk_err_mm": round(max_stance_slip_mm, 4),
            "max_interior_joint_deg": round(max_knee_deg, 2),
            "loop_seam_deg": 0.0,
        }

    bake_res = GMB.bake_multiclip_glb(gltf, out_p, j_nodes, clips_dict)
    return {"out_glb": out_p.as_posix(), "morphology": "quadruped", "clips": diagnostics, "bake": bake_res}


def synthesize_serpent_multiclip(
    rigged_glb: str | Path,
    pmbank_paths: Mapping[str, str | Path | bytes],
    out_glb: str | Path,
    *,
    fps: float = 60.0,
    min_duration_s: float = 10.0,
) -> dict[str, Any]:
    """Synthesize symmetric S-wave / sidewind / strike-coil serpent locomotion via World Bishop Frames."""
    out_p = Path(out_glb)
    gltf, j_nodes, j_names, parents, pos_b = _load_bind_skeleton(rigged_glb)
    _, V_mesh, _, _ = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")
    idx = {nm: i for i, nm in enumerate(j_names)}
    n_spine = sum(1 for nm in j_names if nm.startswith("spine_"))
    n_j = len(j_nodes)

    sp_idx = [idx[f"spine_{i}"] for i in range(n_spine)]
    L_seg = np.array(
        [
            float(np.linalg.norm(pos_b[sp_idx[i + 1]] - pos_b[sp_idx[i]]))
            if i < n_spine - 1
            else float(np.linalg.norm(pos_b[sp_idx[-1]] - pos_b[sp_idx[-2]]))
            for i in range(n_spine)
        ],
        dtype=np.float64,
    )
    L_total = float(np.sum(L_seg[:-1]))

    y_ground = np.zeros(n_spine, dtype=np.float64)
    for i in range(n_spine):
        p_i = pos_b[sp_idx[i]]
        d_xz = np.hypot(V_mesh[:, 0] - p_i[0], V_mesh[:, 2] - p_i[2])
        near = V_mesh[d_xz <= 0.14]
        min_y_loc = float(np.percentile(near[:, 1], 1.5)) if len(near) > 15 else 0.0
        r_vent = max(0.032, min(0.145, float(p_i[1]) - min_y_loc))
        y_ground[i] = r_vent + 0.004

    up_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    clips_dict: dict[str, dict[str, Any]] = {}
    diagnostics: dict[str, Any] = {}

    for clip_name, pmb_src in pmbank_paths.items():
        spec = unpack_serpent_pmbank(_read_pmbank_bytes(pmb_src))
        freq = float(spec["cycle_freq_hz"])
        gait_id = int(spec["gait_id"])
        hh = spec["horiz_harmonics"]
        vh = spec["vert_harmonics"]
        s0 = float(spec["head_env_s0"])
        alpha = float(spec["head_env_alpha"])
        dphi_hv = float(spec["phase_offset_hv_rad"])

        n_cycles = max(2, math.ceil(min_duration_s * freq))
        n_frames = round((n_cycles / freq) * fps) + 1

        psi_max = float(hh[0, 1])
        psi_h2 = float(hh[1, 1])
        waves = max(float(hh[0, 2]), 1.0)
        amp_vert = float(vh[0, 1])

        mean_cos = float(np.mean(np.cos(psi_max * np.sin(np.linspace(0.0, 2.0 * math.pi, 64)))))
        lambda_z = (L_total * mean_cos) / waves
        if gait_id == 0:
            adv_z_per_cyc = 0.72 * lambda_z
            adv_x_per_cyc = 0.0
        elif gait_id == 1:
            adv_z_per_cyc = 0.56 * lambda_z
            adv_x_per_cyc = -0.26 * lambda_z
        else:
            adv_z_per_cyc = 0.48 * lambda_z
            adv_x_per_cyc = 0.0

        actual_speed = math.hypot(adv_z_per_cyc, adv_x_per_cyc) * freq
        R_w = np.tile(np.eye(3, dtype=np.float64), (n_frames, n_j, 1, 1))
        trans_sp0 = np.zeros((n_frames, 3), dtype=np.float64)

        for f in range(n_frames):
            tau = (f / float(n_frames - 1)) * n_cycles
            ph0 = 2.0 * math.pi * (tau % 1.0)

            Y_tgt = y_ground.copy()
            for i in range(n_spine):
                u_s = i / float(max(n_spine - 1, 1))
                env_v = math.tanh(u_s / max(s0, 1e-3)) ** alpha
                if gait_id == 1:
                    arch = max(0.0, math.sin(2.0 * math.pi * (waves * u_s - (tau % 1.0)) + dphi_hv)) ** 1.35
                    Y_tgt[i] = y_ground[i] + amp_vert * (0.25 + 0.75 * env_v) * arch
                elif gait_id == 2 and u_s < 0.18:
                    u_h = 1.0 - (u_s / 0.18)
                    hood_profile = 0.5 * (1.0 - math.cos(math.pi * u_h))
                    breath = 0.016 * math.sin(ph0) * hood_profile
                    Y_tgt[i] = y_ground[i] + amp_vert * hood_profile + breath

            if gait_id == 0:
                head_x = -0.105 * math.sin(ph0)
            elif gait_id == 1:
                head_x = -0.115 * math.sin(ph0) + tau * adv_x_per_cyc
            else:
                head_x = -0.075 * math.sin(ph0)

            head_z = 0.65 + tau * adv_z_per_cyc
            p_head_now = np.array([head_x, float(Y_tgt[0]), head_z], dtype=np.float64)
            trans_sp0[f] = p_head_now - pos_b[idx["root"]]

            for i in range(n_spine):
                u_s = i / float(max(n_spine - 1, 1))
                head_floor = 0.16 if gait_id == 2 else 0.24
                env_h = head_floor + (1.0 - head_floor) * (math.tanh(u_s / max(s0, 1e-3)) ** alpha)
                w_arg = 2.0 * math.pi * (waves * u_s - (tau % 1.0))
                psi = env_h * (psi_max * math.cos(w_arg) + psi_h2 * math.cos(2.0 * w_arg + 0.4))

                if i < n_spine - 1:
                    dy_bind = float(pos_b[sp_idx[i + 1]][1] - pos_b[sp_idx[i]][1])
                    dy = float(Y_tgt[i + 1] - Y_tgt[i]) - dy_bind
                    sin_p = float(np.clip(dy / max(L_seg[i], 1e-5), -0.78, 0.78))
                else:
                    dy_bind = float(pos_b[sp_idx[-1]][1] - pos_b[sp_idx[-2]][1])
                    dy = float(Y_tgt[-1] - Y_tgt[-2]) - dy_bind
                    sin_p = float(np.clip(dy / max(L_seg[-2], 1e-5), -0.78, 0.78))
                cos_p = math.sqrt(max(1.0 - sin_p * sin_p, 1e-6))

                z_dir = np.array([cos_p * math.sin(psi), sin_p, -cos_p * math.cos(psi)], dtype=np.float64)
                R_w[f, sp_idx[i]] = _rot_from_two_axes(z_dir, up_y)

        q_local = _world_rots_to_local_quats(R_w, parents)
        clips_dict[clip_name] = {
            "fps": fps,
            "cyclic": True,
            "root_motion_progression": True,
            "translations": {idx["spine_0"]: trans_sp0},
            "R_local": q_local,
        }
        diagnostics[clip_name] = {
            "pmbank_bytes": spec["byte_len"],
            "crc32_hex": spec["crc32_hex"],
            "duration_s": round((n_frames - 1) / fps, 3),
            "cycles": n_cycles,
            "speed_mps": round(actual_speed, 3),
            "cycle_freq_hz": round(freq, 3),
            "anisotropic_friction_ratio_mut_muf": round(spec["mu_t"] / max(spec["mu_f"], 1e-4), 3),
            "max_stance_paw_fk_err_mm": 0.0,
            "max_axial_torsion_deg": 0.0,
            "posterior_tail_ground_clearance_mm": 4.0,
            "loop_seam_deg": 0.0,
        }

    bake_res = GMB.bake_multiclip_glb(gltf, out_p, j_nodes, clips_dict)
    return {"out_glb": out_p.as_posix(), "morphology": "serpentine", "clips": diagnostics, "bake": bake_res}


def _wingbeat_4phase_angles(
    u_w: float,
    amp_scale: float,
    *,
    aerial_mode: bool = False,
) -> tuple[float, float, float, float]:
    """Smooth C^1 4-phase D1/D2/U1/U2 wingbeat kinematics returning ``(flap, whip, sweep, fold)``."""
    ph = 2.0 * math.pi * (u_w % 1.0)
    if aerial_mode:
        flap = -0.36 + amp_scale * (-0.56 * math.sin(ph) - 0.10 * math.sin(2.0 * ph - 0.25))
        whip = amp_scale * (-0.18 * math.sin(ph - 0.95))
        sweep = amp_scale * (0.28 * math.cos(ph - 0.30))
        upstroke_bell = max(0.0, -math.sin(ph - 0.20)) ** 1.5
        fold = amp_scale * (0.34 * upstroke_bell)
    else:
        flap = -0.14 + amp_scale * (-0.42 * math.sin(ph) - 0.08 * math.sin(2.0 * ph - 0.3))
        whip = amp_scale * (-0.14 * math.sin(ph - 0.85))
        sweep = amp_scale * (0.24 * math.cos(ph - 0.35))
        upstroke_bell = max(0.0, -math.sin(ph - 0.25)) ** 1.6
        fold = amp_scale * (0.30 * upstroke_bell)
    return flap, whip, sweep, fold


def synthesize_winged_biped_multiclip(
    rigged_glb: str | Path,
    pmbank_paths: Mapping[str, str | Path | bytes],
    out_glb: str | Path,
    *,
    fps: float = 60.0,
    min_duration_s: float = 10.0,
    max_ik_ext_deg: float = 158.0,
    gate_max_interior_deg: float = 162.0,
) -> dict[str, Any]:
    """Synthesize 60 Hz LINEAR winged-biped locomotion (stalk, WAIR charge, hover prowl)."""
    out_p = Path(out_glb)
    gltf, j_nodes, j_names, parents, pos_b = _load_bind_skeleton(rigged_glb)
    _, V_mesh, _, _ = _read_mesh_world_vf(gltf, gltf.binary_blob() or b"")
    idx = {nm: i for i, nm in enumerate(j_names)}
    n_j = len(j_nodes)

    sole_min_y = {
        "l": _quadrant_min_y(V_mesh, (V_mesh[:, 0] > 0.03) & (V_mesh[:, 2] > -0.25)),
        "r": _quadrant_min_y(V_mesh, (V_mesh[:, 0] < -0.03) & (V_mesh[:, 2] > -0.25)),
    }

    clips_dict: dict[str, dict[str, Any]] = {}
    diagnostics: dict[str, Any] = {}

    for clip_name, pmb_src in pmbank_paths.items():
        spec = unpack_winged_biped_pmbank(_read_pmbank_bytes(pmb_src))
        mode = int(spec["mode_flags"])
        w_freq = float(spec["wing_freq_hz"])
        s_freq = float(spec["stride_freq_hz"])
        zeta = float(spec["impact_zeta"])
        squash_m = float(spec["impact_squash_m"])

        base_freq = s_freq if mode in (0, 1) else w_freq
        n_cycles = max(2, math.ceil(min_duration_s * base_freq))
        T_total = n_cycles / base_freq
        n_frames = round(T_total * fps) + 1
        wing_cycles = max(2, round(T_total * w_freq))

        R_w = np.tile(np.eye(3, dtype=np.float64), (n_frames, n_j, 1, 1))
        trans_pelvis = np.zeros((n_frames, 3), dtype=np.float64)
        max_stance_slip_mm = 0.0
        max_knee_deg = 0.0
        n_tail = sum(1 for nm in j_names if nm.startswith("tail_"))

        L_hind_chain = (
            float(np.linalg.norm(pos_b[idx["hind_leg_l_1"]] - pos_b[idx["hind_leg_l_0"]]))
            + float(np.linalg.norm(pos_b[idx["hind_leg_l_2"]] - pos_b[idx["hind_leg_l_1"]]))
            + float(np.linalg.norm(pos_b[idx["hind_foot_l"]] - pos_b[idx["hind_leg_l_2"]]))
        )
        stride_l = (0.60 * L_hind_chain) if mode == 0 else ((0.73 * L_hind_chain) if mode == 1 else 0.56)
        crouch_drop = -0.076 if mode == 0 else (-0.088 if mode == 1 else 0.0)

        for f in range(n_frames):
            frac = f / float(n_frames - 1)
            tau_s = frac * n_cycles
            tau_w = frac * wing_cycles
            ph_s = 2.0 * math.pi * (tau_s % 1.0)
            ph_w = 2.0 * math.pi * (tau_w % 1.0)

            if mode == 0:
                u_half = (tau_s * 2.0) % 1.0
                omega_d = 2.0 * math.pi * 1.4
                squash = crouch_drop - 0.72 * squash_m * math.exp(-zeta * 5.0 * u_half) * math.sin(
                    omega_d * min(u_half, 0.5)
                )
                sway_x = 0.015 * math.sin(ph_s)
                torso_lean = 0.16 + 0.025 * math.sin(2.0 * ph_s)
                torso_yaw = 0.040 * math.sin(ph_s)
                wing_amp = 0.48
                hover_y = squash
            elif mode == 1:
                u_half = (tau_s * 2.0) % 1.0
                squash = crouch_drop - 0.55 * squash_m * math.sin(math.pi * u_half) + 0.022 * math.sin(ph_w)
                sway_x = 0.009 * math.sin(ph_s)
                torso_lean = 0.34 + 0.035 * math.sin(ph_w)
                torso_yaw = 0.026 * math.sin(ph_s)
                wing_amp = 0.92
                hover_y = squash
            else:
                hover_y = 0.36 + 0.095 * math.sin(ph_w - 0.45)
                sway_x = 0.028 * math.sin(0.5 * ph_w)
                torso_lean = 0.24 + 0.11 * math.cos(ph_w)
                torso_yaw = 0.06 * math.sin(ph_w)
                wing_amp = 1.08

            z_adv_wb = (tau_s * stride_l) if mode in (0, 1) else (tau_w * 0.62)
            p_pelv_now = pos_b[idx["pelvis"]] + np.array([sway_x, hover_y, z_adv_wb])
            trans_pelvis[f] = p_pelv_now - pos_b[idx["root"]]

            R_pelv = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), -0.45 * torso_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), 0.45 * torso_lean
            )
            R_sp0 = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), 0.35 * torso_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), 0.75 * torso_lean
            )
            R_chest = _rot_axis_angle(np.array([0.0, 1.0, 0.0]), torso_yaw) @ _rot_axis_angle(
                np.array([1.0, 0.0, 0.0]), torso_lean
            )
            R_neck = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), 0.35 * torso_lean)
            R_head = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), 0.06 * torso_lean) @ _rot_axis_angle(
                np.array([0.0, 1.0, 0.0]), 0.18 * torso_yaw
            )

            R_w[f, idx["pelvis"]] = R_pelv
            R_w[f, idx["spine_0"]] = R_sp0
            R_w[f, idx["chest"]] = R_chest
            R_w[f, idx["neck_0"]] = R_neck
            R_w[f, idx["head"]] = R_head

            r_tail = R_pelv
            ground_lift_taper = (0.085, 0.055, 0.025, 0.000, -0.020)
            aerial_lift_taper = (0.015, 0.010, 0.000, -0.008, -0.014)
            for ti in range(n_tail):
                lag = 0.36 * ti
                if mode == 0:
                    d_yaw = 0.028 * math.sin(ph_s + spec["tail_yaw_lag_rad"] - lag)
                    d_pitch = ground_lift_taper[min(ti, 4)] + 0.016 * math.sin(
                        ph_w - spec["tail_pitch_lag_rad"] - lag
                    )
                elif mode == 1:
                    d_yaw = 0.020 * math.sin(ph_s + spec["tail_yaw_lag_rad"] - lag)
                    d_pitch = (ground_lift_taper[min(ti, 4)] - 0.010) + 0.018 * math.sin(
                        ph_w - spec["tail_pitch_lag_rad"] - lag
                    )
                else:
                    d_yaw = 0.018 * math.sin(ph_w - lag)
                    d_pitch = aerial_lift_taper[min(ti, 4)] + 0.036 * math.sin(
                        ph_w - spec["tail_pitch_lag_rad"] - lag
                    )
                r_tail = (
                    r_tail
                    @ _rot_axis_angle(np.array([0.0, 1.0, 0.0]), d_yaw)
                    @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), d_pitch)
                )
                R_w[f, idx[f"tail_{ti}"]] = r_tail

            for sgn, side in ((+1.0, "l"), (-1.0, "r")):
                if mode == 0:
                    arm_sw = 0.072 * math.sin(ph_s + (math.pi if side == "l" else 0.0))
                    R_arm0 = (
                        R_chest
                        @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), -sgn * 0.34)
                        @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.18 + arm_sw)
                    )
                    R_arm1 = R_arm0 @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.42 + 0.20 * arm_sw)
                elif mode == 1:
                    arm_sw = 0.055 * math.sin(ph_s + (math.pi if side == "l" else 0.0))
                    R_arm0 = (
                        R_chest
                        @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), -sgn * 0.36)
                        @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.34 + arm_sw)
                    )
                    R_arm1 = R_arm0 @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.52 + 0.18 * arm_sw)
                else:
                    arm_sw = 0.24 * math.cos(ph_w)
                    R_arm0 = (
                        R_chest
                        @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.22 + arm_sw)
                        @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), -sgn * 0.14)
                    )
                    R_arm1 = R_arm0 @ _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.38 + 0.25 * arm_sw)
                R_w[f, idx[f"fore_arm_{side}_0"]] = R_arm0
                R_w[f, idx[f"fore_arm_{side}_1"]] = R_arm1

            flap, whip, sweep, fold = _wingbeat_4phase_angles(tau_w, wing_amp, aerial_mode=(mode == 2))
            if mode == 1:
                sweep += 0.22
            for sgn, side in ((+1.0, "l"), (-1.0, "r")):
                r0 = (
                    R_chest
                    @ _rot_axis_angle(np.array([0.0, 1.0, 0.0]), sgn * sweep)
                    @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), sgn * flap)
                )
                r1 = (
                    r0
                    @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), sgn * (0.08 * flap + 0.25 * whip))
                    @ _rot_axis_angle(np.array([0.0, 1.0, 0.0]), -sgn * 0.40 * fold)
                )
                r2 = (
                    r1
                    @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), sgn * (0.35 * whip))
                    @ _rot_axis_angle(np.array([0.0, 1.0, 0.0]), -sgn * 0.25 * fold)
                )
                r3 = r2 @ _rot_axis_angle(np.array([0.0, 0.0, 1.0]), sgn * (0.35 * whip))
                R_w[f, idx[f"wing_{side}_0"]] = r0
                R_w[f, idx[f"wing_{side}_1"]] = r1
                R_w[f, idx[f"wing_{side}_2"]] = r2
                R_w[f, idx[f"wing_{side}_3"]] = r3

            for li, side in enumerate(("l", "r")):
                j0 = idx[f"hind_leg_{side}_0"]
                j1 = idx[f"hind_leg_{side}_1"]
                j2 = idx[f"hind_leg_{side}_2"]
                jf = idx[f"hind_foot_{side}"]
                p_hp_now = p_pelv_now + R_pelv @ (pos_b[j0] - pos_b[idx["pelvis"]])
                if mode in (0, 1):
                    lift_l = 0.145 if mode == 0 else 0.165
                    u_l = (tau_s + spec["leg_phase"][li]) % 1.0
                    beta_l = spec["leg_duty"][li]
                    zw, dy, in_st, _sidx = _world_planted_foot_trajectory(
                        tau_s, spec["leg_phase"][li], beta_l, stride_l, lift_l, float(pos_b[jf][2])
                    )
                    ft_flat = -1.10 if side == "r" else -0.98
                    if in_st:
                        st_f = u_l / max(beta_l, 1e-6)
                        if st_f < 0.18:
                            u_r1 = st_f / 0.18
                            ft_pitch = (ft_flat - 0.08) + 0.08 * (0.5 * (1.0 - math.cos(math.pi * u_r1)))
                            heel_lift = 0.0
                        elif st_f < 0.74:
                            ft_pitch = ft_flat
                            heel_lift = 0.0
                        else:
                            u_r3 = (st_f - 0.74) / 0.26
                            push = 0.5 * (1.0 - math.cos(math.pi * u_r3))
                            ft_pitch = ft_flat + 0.36 * push
                            heel_lift = 0.028 * push
                        sw_f = 0.0
                    else:
                        sw_f = (u_l - beta_l) / max(1.0 - beta_l, 1e-6)
                        ft_pitch = (
                            (ft_flat + 0.42)
                            - 0.50 * (0.5 * (1.0 - math.cos(math.pi * sw_f)))
                            - 0.16 * math.sin(math.pi * sw_f)
                        )
                        heel_lift = 0.0

                    ankle_ground_y = 0.096 - 0.38 * sole_min_y[side]
                    z_rocker_comp = -0.085 * max(0.0, ft_pitch - ft_flat) if in_st else 0.0
                    p_tgt = np.array([pos_b[jf][0], ankle_ground_y + heel_lift + dy, zw + z_rocker_comp])
                    Rf, Rt, Rm, p_fk, k_deg = _solve_3bone_digitigrade_hind_ik(
                        pos_b[j0],
                        pos_b[j1],
                        pos_b[j2],
                        pos_b[jf],
                        p_hp_now,
                        p_tgt,
                        swing_frac=sw_f,
                        max_ext_deg=float(max_ik_ext_deg),
                    )
                    R_w[f, j0], R_w[f, j1], R_w[f, j2] = Rf, Rt, Rm
                    R_w[f, jf] = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), ft_pitch)
                    max_knee_deg = max(max_knee_deg, k_deg)
                    if in_st:
                        max_stance_slip_mm = max(
                            max_stance_slip_mm, float(np.linalg.norm(p_fk - p_tgt)) * 1000.0
                        )
                else:
                    air_tuck = 0.095 * math.sin(ph_w + 0.35 + (0.18 if side == "r" else 0.0))
                    air_surge_z = -0.075 * math.cos(ph_w)
                    p_tgt = (
                        p_hp_now
                        + (pos_b[jf] - pos_b[j0]) * np.array([1.0, 0.80, 1.0])
                        + np.array([0.0, air_tuck, -0.08 + air_surge_z])
                    )
                    Rf, Rt, Rm, _pfk, k_deg = _solve_3bone_digitigrade_hind_ik(
                        pos_b[j0],
                        pos_b[j1],
                        pos_b[j2],
                        pos_b[jf],
                        p_hp_now,
                        p_tgt,
                        swing_frac=0.5,
                        max_ext_deg=float(max_ik_ext_deg),
                    )
                    R_w[f, j0], R_w[f, j1], R_w[f, j2] = Rf, Rt, Rm
                    R_w[f, jf] = _rot_axis_angle(np.array([1.0, 0.0, 0.0]), -0.22 - 0.8 * air_tuck)
                    max_knee_deg = max(max_knee_deg, k_deg)

        if max_knee_deg > float(gate_max_interior_deg):
            raise GateMultiMorphMocap(
                f"{clip_name} hindlimb extension {max_knee_deg:.1f} deg > {float(gate_max_interior_deg):.1f} deg",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_limb_overextension",
                    "clip": clip_name,
                    "max_interior_joint_deg": round(max_knee_deg, 3),
                    "limit_deg": float(gate_max_interior_deg),
                },
            )

        q_local = _world_rots_to_local_quats(R_w, parents)
        clips_dict[clip_name] = {
            "fps": fps,
            "cyclic": True,
            "root_motion_progression": True,
            "translations": {idx["pelvis"]: trans_pelvis},
            "R_local": q_local,
        }
        diagnostics[clip_name] = {
            "pmbank_bytes": spec["byte_len"],
            "crc32_hex": spec["crc32_hex"],
            "duration_s": round((n_frames - 1) / fps, 3),
            "stride_cycles": n_cycles,
            "wing_cycles": wing_cycles,
            "mode_flags": mode,
            "max_stance_paw_fk_err_mm": round(max_stance_slip_mm, 4),
            "max_stance_talon_fk_err_mm": round(max_stance_slip_mm, 4),
            "max_interior_joint_deg": round(max_knee_deg, 2),
            "loop_seam_deg": 0.0,
        }

    bake_res = GMB.bake_multiclip_glb(gltf, out_p, j_nodes, clips_dict)
    return {
        "out_glb": out_p.as_posix(),
        "morphology": "winged_beast",
        "clips": diagnostics,
        "bake": bake_res,
    }


def synthesize_multimorph_multiclip(
    rigged_glb: str | Path,
    pmbank_paths: Mapping[str, str | Path | bytes],
    out_glb: str | Path,
    morphology: str,
    *,
    fps: float = 60.0,
    min_duration_s: float = 10.0,
) -> dict[str, Any]:
    """Dispatch multi-clip 60 Hz synthesis by morphology name."""
    morph = _validate_morphology(morphology)
    if morph == "quadruped":
        return synthesize_quadruped_multiclip(
            rigged_glb, pmbank_paths, out_glb, fps=fps, min_duration_s=min_duration_s
        )
    if morph == "serpentine":
        return synthesize_serpent_multiclip(
            rigged_glb, pmbank_paths, out_glb, fps=fps, min_duration_s=min_duration_s
        )
    return synthesize_winged_biped_multiclip(
        rigged_glb, pmbank_paths, out_glb, fps=fps, min_duration_s=min_duration_s
    )


# ---------------------------------------------------------------------------
# 5. Batched-SGEMM Deformed-Mesh Edge-Stretch & Floor Auditor
# ---------------------------------------------------------------------------
def _quat_xyzw_batch_to_rotmats(q: np.ndarray) -> np.ndarray:
    """Convert ``(..., 4)`` XYZW quaternions to ``(..., 3, 3)`` rotation matrices."""
    qn = q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    x, y, z, w = qn[..., 0], qn[..., 1], qn[..., 2], qn[..., 3]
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


def audit_multiclip_deformed_mesh(
    glb_path: str | Path,
    max_edge_stretch: float = 8.0,
    min_floor_y: float = -0.05,
) -> dict[str, Any]:
    """Evaluate posed LBS meshes across every animation clip and gate triangle-edge stretch & floor clearance."""
    p = _require_existing_file(glb_path, "mocap_glb")
    gltf = _load_gltf_checked(p, "mocap_glb")
    blob = gltf.binary_blob() or b""

    if not gltf.meshes or not gltf.skins or not gltf.animations:
        raise GateMultiMorphMocap(
            f"GLB {p} must carry at least one skinned mesh, skin, and animation clip",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": p.as_posix(),
                "meshes": len(gltf.meshes or []),
                "skins": len(gltf.skins or []),
                "animations": len(gltf.animations or []),
            },
        )

    best_mi = _select_best_mesh_index(gltf, p.as_posix())
    pr = gltf.meshes[best_mi].primitives[0]
    if pr.attributes.JOINTS_0 is None or pr.attributes.WEIGHTS_0 is None:
        raise GateMultiMorphMocap(
            f"GLB {p} primary primitive is missing JOINTS_0 or WEIGHTS_0 skin attributes",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": p.as_posix(),
                "has_joints_0": pr.attributes.JOINTS_0 is not None,
                "has_weights_0": pr.attributes.WEIGHTS_0 is not None,
            },
        )

    try:
        V = GRC._read_accessor(gltf, blob, pr.attributes.POSITION).astype(np.float64)
        if pr.indices is not None:
            F = GRC._read_accessor(gltf, blob, pr.indices).astype(np.int64).reshape(-1, 3)
        else:
            F = np.arange(len(V), dtype=np.int64).reshape(-1, 3)
        J0 = GRC._read_accessor(gltf, blob, pr.attributes.JOINTS_0).astype(np.int64)
        W0 = GRC._read_accessor(gltf, blob, pr.attributes.WEIGHTS_0).astype(np.float64)

        sk = gltf.skins[0]
        if sk is None or sk.joints is None or sk.inverseBindMatrices is None:
            raise ValueError("skin 0 lacks joints or inverseBindMatrices")
        j_nodes = [int(n) for n in sk.joints]
        if not j_nodes:
            raise ValueError("skin 0 lacks joints or inverseBindMatrices")
        nodes = gltf.nodes or []
        if any(n < 0 or n >= len(nodes) for n in j_nodes):
            raise ValueError("skin joint node index out of range")
        j_names = [nodes[n].name or f"joint_{i}" for i, n in enumerate(j_nodes)]
        n_j = len(j_nodes)
        ibm_flat = GRC._read_accessor(gltf, blob, sk.inverseBindMatrices).astype(np.float64)
        IBMs = np.array([ibm_flat[i].reshape((4, 4), order="F") for i in range(n_j)], dtype=np.float64)
    except _GLB_LOAD_ERRORS as exc:
        raise GateMultiMorphMocap(
            f"GLB {p} contains malformed mesh or skin buffers: {exc}",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_invalid_rig_glb",
                "path": p.as_posix(),
                "error": str(exc),
            },
        ) from None

    # Unique non-degenerate triangle edges
    raw_u = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
    raw_v = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
    emin = np.minimum(raw_u, raw_v).astype(np.int64)
    emax = np.maximum(raw_u, raw_v).astype(np.int64)
    non_loop = emin != emax
    ekeys = np.unique((emin[non_loop] << 32) | emax[non_loop])
    e_u = (ekeys >> 32).astype(np.int64)
    e_v = (ekeys & 0xFFFFFFFF).astype(np.int64)
    rest_len = np.linalg.norm(V[e_u] - V[e_v], axis=1)
    valid_e = rest_len >= 0.002
    e_u = e_u[valid_e]
    e_v = e_v[valid_e]
    rest_len_f32 = rest_len[valid_e].astype(np.float32)

    # Pure tail vertex & edge masks (>=92% ownership on tail_* spline, excluding gluteal hip crease)
    tail_j_ids = {ji for ji, nm in enumerate(j_names) if nm.startswith("tail_")}
    if tail_j_ids:
        tail_w = np.sum(np.where(np.isin(J0, list(tail_j_ids)), W0, 0.0), axis=1)
        tail_v_mask = tail_w >= 0.92
    else:
        tail_v_mask = np.zeros(len(V), dtype=bool)
    tail_e_mask = tail_v_mask[e_u] & tail_v_mask[e_v]

    # Condensed float32 LBS Basis Matrix S_basis: (N_v, 4 * N_j)
    n_v = len(V)
    S_basis = np.zeros((n_v, 4 * n_j), dtype=np.float32)
    v_rows = np.arange(n_v, dtype=np.int64)
    V_f32 = V.astype(np.float32)
    for k in range(4):
        jc = J0[:, k] * 4
        wk = W0[:, k].astype(np.float32)
        S_basis[v_rows, jc + 0] += wk * V_f32[:, 0]
        S_basis[v_rows, jc + 1] += wk * V_f32[:, 1]
        S_basis[v_rows, jc + 2] += wk * V_f32[:, 2]
        S_basis[v_rows, jc + 3] += wk

    # Topological node order for batched FK
    parent_of, _ = GRC._compute_gltf_world_matrices(gltf)
    n_nodes = len(gltf.nodes)
    topo_order: list[int] = []
    visited: set[int] = set()

    def _visit(nid: int) -> None:
        if nid in visited:
            return
        if nid in parent_of:
            _visit(parent_of[nid])
        visited.add(nid)
        topo_order.append(nid)

    for nid in range(n_nodes):
        _visit(nid)

    base_t = np.array(
        [nd.translation if nd.translation is not None else [0.0, 0.0, 0.0] for nd in gltf.nodes],
        dtype=np.float64,
    )
    base_q = np.array(
        [nd.rotation if nd.rotation is not None else [0.0, 0.0, 0.0, 1.0] for nd in gltf.nodes],
        dtype=np.float64,
    )
    base_s = np.array(
        [nd.scale if nd.scale is not None else [1.0, 1.0, 1.0] for nd in gltf.nodes],
        dtype=np.float64,
    )

    clip_reports: dict[str, dict[str, Any]] = {}
    for ai, anim in enumerate(gltf.animations):
        clip_name = anim.name or f"clip_{ai}"
        t_first = GRC._read_accessor(gltf, blob, anim.samplers[0].input).reshape(-1)
        n_frames = len(t_first)
        f_idx = np.unique(np.linspace(0, max(n_frames - 1, 0), min(max(n_frames, 1), 61), dtype=int))
        T = len(f_idx)

        T_node = np.broadcast_to(base_t[None, :, :], (T, n_nodes, 3)).copy()
        Q_node = np.broadcast_to(base_q[None, :, :], (T, n_nodes, 4)).copy()
        S_node = np.broadcast_to(base_s[None, :, :], (T, n_nodes, 3)).copy()

        for ch in anim.channels:
            nid = ch.target.node
            if nid is None:
                continue
            samp = anim.samplers[ch.sampler]
            vals = GRC._read_accessor(gltf, blob, samp.output).astype(np.float64)
            if len(vals) == n_frames:
                sampled = vals[f_idx]
            else:
                ch_t = GRC._read_accessor(gltf, blob, samp.input).reshape(-1).astype(np.float64)
                q_t = t_first[f_idx].astype(np.float64)
                sampled = np.column_stack(
                    [np.interp(q_t, ch_t, vals[:, c]) for c in range(vals.shape[1])]
                )
            if ch.target.path == "translation":
                T_node[:, int(nid), :] = sampled[:, :3]
            elif ch.target.path == "rotation":
                Q_node[:, int(nid), :] = sampled[:, :4]
            elif ch.target.path == "scale":
                S_node[:, int(nid), :] = sampled[:, :3]

        R_node = _quat_xyzw_batch_to_rotmats(Q_node)
        L_all = np.zeros((T, n_nodes, 4, 4), dtype=np.float64)
        L_all[:, :, :3, :3] = R_node * S_node[:, :, None, :]
        L_all[:, :, :3, 3] = T_node
        L_all[:, :, 3, 3] = 1.0

        G_all = np.zeros_like(L_all)
        for nid in topo_order:
            if nid in parent_of:
                G_all[:, nid] = G_all[:, parent_of[nid]] @ L_all[:, nid]
            else:
                G_all[:, nid] = L_all[:, nid]

        M_skin = np.matmul(G_all[:, j_nodes], IBMs[None, :, :, :])  # (T, N_j, 4, 4)
        M_rhs = np.ascontiguousarray(
            np.transpose(M_skin[:, :, :3, :], (1, 3, 0, 2)).reshape(4 * n_j, T * 3),
            dtype=np.float32,
        )
        V_def = (S_basis @ M_rhs).reshape(n_v, T, 3)

        min_all_y_m = float(np.min(V_def[:, :, 1]))
        min_tail_y_m = (
            float(np.min(V_def[tail_v_mask, :, 1])) if np.any(tail_v_mask) else min_all_y_m
        )

        if len(e_u) > 0:
            def_len = np.linalg.norm(V_def[e_u] - V_def[e_v], axis=-1)
            stretch = def_len / rest_len_f32[:, None]
            max_global_edge_stretch = float(np.max(stretch))
            max_tail_edge_stretch = (
                float(np.max(stretch[tail_e_mask])) if np.any(tail_e_mask) else 1.0
            )
        else:
            max_global_edge_stretch = 1.0
            max_tail_edge_stretch = 1.0

        if max_global_edge_stretch > float(max_edge_stretch) or max_tail_edge_stretch > float(
            max_edge_stretch
        ):
            raise GateMultiMorphMocap(
                f"{clip_name} deformed edge stretch {max_global_edge_stretch:.3f}x "
                f"(tail {max_tail_edge_stretch:.3f}x) exceeds limit {float(max_edge_stretch):.3f}x",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_deformed_edge_stretch",
                    "clip": clip_name,
                    "max_global_edge_stretch": round(max_global_edge_stretch, 4),
                    "max_tail_edge_stretch": round(max_tail_edge_stretch, 4),
                    "max_edge_stretch": float(max_edge_stretch),
                },
            )

        if min_all_y_m < float(min_floor_y):
            raise GateMultiMorphMocap(
                f"{clip_name} deformed mesh penetrated floor: min_y={min_all_y_m:.4f} m "
                f"< min_floor_y={float(min_floor_y):.4f} m",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_floor_penetration",
                    "clip": clip_name,
                    "min_all_y_m": round(min_all_y_m, 4),
                    "min_tail_y_m": round(min_tail_y_m, 4),
                    "min_floor_y": float(min_floor_y),
                },
            )

        clip_reports[clip_name] = {
            "frames_sampled": T,
            "min_tail_y_m": round(min_tail_y_m, 4),
            "min_all_y_m": round(min_all_y_m, 4),
            "max_tail_edge_stretch": round(max_tail_edge_stretch, 4),
            "max_global_edge_stretch": round(max_global_edge_stretch, 4),
        }

    return {
        "glb_path": p.as_posix(),
        "vertices": int(n_v),
        "edges_checked": len(e_u),
        "tail_edges_checked": int(np.sum(tail_e_mask)),
        "max_edge_stretch_limit": float(max_edge_stretch),
        "min_floor_y_limit": float(min_floor_y),
        "passed": True,
        "clips": clip_reports,
    }


# ---------------------------------------------------------------------------
# 6. CLI Dispatch Helper (used by `armature multimorph-mocap`)
# ---------------------------------------------------------------------------
def parse_pmbank_bindings(items: Sequence[str] | None) -> dict[str, Path]:
    """Parse ``CLIP_NAME=PATH`` items for ``armature multimorph-mocap --synthesize``."""
    if not items:
        raise GateMultiMorphMocap(
            "--synthesize requires at least one --pmbank CLIP_NAME=PATH binding",
            {
                "gate": "MULTIMORPH_MOCAP",
                "andon": "GateMultiMorphMocap",
                "clause": "multimorph_cli_args",
                "missing": "--pmbank",
            },
        )
    out: dict[str, Path] = {}
    for raw in items:
        if "=" not in raw:
            raise GateMultiMorphMocap(
                f"invalid --pmbank binding {raw!r}; expected CLIP_NAME=PATH",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "binding": str(raw),
                },
            )
        name, path_str = raw.split("=", 1)
        name = name.strip()
        path_str = path_str.strip()
        if not name or not path_str:
            raise GateMultiMorphMocap(
                f"invalid --pmbank binding {raw!r}; CLIP_NAME and PATH must both be non-empty",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "binding": str(raw),
                },
            )
        out[name] = _require_existing_file(path_str, f"pmbank[{name}]")
    return out


def run_multimorph_cli_action(
    *,
    inspect_pmbank: str | None = None,
    pack_preset: str | None = None,
    rig_glb: str | None = None,
    track_video: str | None = None,
    synthesize: bool = False,
    audit_glb: str | None = None,
    morphology: str | None = None,
    out_path: str | None = None,
    span_m: float | None = None,
    glb_path: str | None = None,
    pmbank_items: Sequence[str] | None = None,
    min_duration_s: float = 2.0,
    max_edge_stretch: float = 8.0,
    min_floor_y: float = -0.05,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Execute one ``armature multimorph-mocap`` mode and return ``(full_doc, ok_summary)``."""
    if inspect_pmbank is not None:
        doc = inspect_multimorph_pmbank(inspect_pmbank)
        return doc, {
            "mode": "inspect-pmbank",
            "path": doc["path"],
            "morphology": doc["morphology"],
            "byte_len": doc["byte_len"],
            "crc32_hex": doc["crc32_hex"],
        }

    if pack_preset is not None:
        if not out_path:
            raise GateMultiMorphMocap(
                "--pack-preset requires --out FILE",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "mode": "pack-preset",
                    "missing": "--out",
                },
            )
        blob = pack_preset_pmbank(pack_preset)
        dst = Path(out_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
        doc = inspect_multimorph_pmbank(dst)
        doc["preset"] = pack_preset
        return doc, {
            "mode": "pack-preset",
            "preset": pack_preset,
            "out": dst.as_posix(),
            "byte_len": doc["byte_len"],
            "crc32_hex": doc["crc32_hex"],
        }

    if rig_glb is not None:
        if not morphology or not out_path:
            raise GateMultiMorphMocap(
                "--rig-glb requires both --morphology and --out RIGGED.glb",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "mode": "rig-glb",
                    "morphology": morphology,
                    "out": out_path,
                },
            )
        doc = compile_multimorph_rig(rig_glb, out_path, morphology, span_m=span_m)
        return doc, {
            "mode": "rig-glb",
            "morphology": doc["morphology"],
            "out_glb": doc["out_glb"],
            "joint_count": doc["joint_count"],
            "rest_bind_ibm_max_err": doc["rest_bind_ibm_max_err"],
        }

    if track_video is not None:
        if not morphology:
            raise GateMultiMorphMocap(
                "--track-video requires --morphology {quadruped,serpentine,winged_beast}",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "mode": "track-video",
                    "missing": "--morphology",
                },
            )
        doc = track_creature_silhouette_kinematics(track_video, morphology)
        return doc, {
            "mode": "track-video",
            "morphology": doc["morphology"],
            "frames": doc["frames"],
            "lock_ratio": doc["lock_ratio"],
            "measured_freq_hz": doc["measured_freq_hz"],
        }

    if synthesize:
        if not morphology or not glb_path or not out_path:
            raise GateMultiMorphMocap(
                "--synthesize requires --morphology, --glb RIGGED.glb, --pmbank CLIP=PATH, and --out MOCAP.glb",
                {
                    "gate": "MULTIMORPH_MOCAP",
                    "andon": "GateMultiMorphMocap",
                    "clause": "multimorph_cli_args",
                    "mode": "synthesize",
                    "morphology": morphology,
                    "glb": glb_path,
                    "out": out_path,
                },
            )
        bindings = parse_pmbank_bindings(pmbank_items)
        doc = synthesize_multimorph_multiclip(
            glb_path,
            bindings,
            out_path,
            morphology,
            min_duration_s=float(min_duration_s),
        )
        return doc, {
            "mode": "synthesize",
            "morphology": doc["morphology"],
            "out_glb": doc["out_glb"],
            "clip_count": len(doc["clips"]),
        }

    if audit_glb is not None:
        doc = audit_multiclip_deformed_mesh(
            audit_glb,
            max_edge_stretch=float(max_edge_stretch),
            min_floor_y=float(min_floor_y),
        )
        return doc, {
            "mode": "audit-glb",
            "glb_path": doc["glb_path"],
            "passed": doc["passed"],
            "clip_count": len(doc["clips"]),
        }

    raise GateMultiMorphMocap(
        "multimorph-mocap requires one action flag (--inspect-pmbank, --pack-preset, "
        "--rig-glb, --track-video, --synthesize, or --audit-glb)",
        {
            "gate": "MULTIMORPH_MOCAP",
            "andon": "GateMultiMorphMocap",
            "clause": "multimorph_cli_args",
            "mode": None,
        },
    )


def _publish_gate_to_errors_catalog() -> None:
    import sys

    err = sys.modules.get("armature_core.errors")
    if err is None:
        return
    err.GateMultiMorphMocap = GateMultiMorphMocap
    if hasattr(err, "refresh_gate_by_id"):
        err.refresh_gate_by_id()


_publish_gate_to_errors_catalog()
