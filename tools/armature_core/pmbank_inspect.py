# SPDX-License-Identifier: MIT
"""Unified binary ``.pmbank`` inspector and CRC32 verifier across all studio formats.

Supports every studio ``.pmbank`` container under Gate ``PMBANK`` (``PmbankCodecError``):
- Humanoid ``v0x0086`` Core (``1,414 B``) and Extended (``1,584 B``), magic ``PMBK``
- Modular ``v0x0087`` (16-byte aligned, 10-class taxonomy), magic ``PMBK``
- Arachnid ``ARACHNID_PMBANK_v1`` (``1,052 B``), magic ``PMBA8V1\\x00``
- Quadruped ``QUADRUPED_PMBANK_v1`` (``1,280 B``), magic ``QUADB01\\x00``
- Serpent ``SERPENT_PMBANK_v1`` (``1,184 B``), magic ``SERPB01\\x00``
- Winged Biped ``WINGED_BIPED_PMBANK_v1`` (``1,408 B``), magic ``WINGB01\\x00``
- Facial ``FACE_PMBANK_v1`` (``1,200 B``), magic ``FACEB01\\x00``
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from . import arachnid_mocap as AM
from . import multimorph_mocap as MM
from . import so3_flow_and_inertializer as SFI
from .so3_flow_and_inertializer import PmbankCodecError

FACE_PMBANK_MAGIC = b"FACEB01\x00"
FACE_PMBANK_BYTES = 1200
FACE_PMBANK_HEADER_FMT = "<8sHHffI"
FACE_PMBANK_HEADER_BYTES = 24
FACE_PMBANK_VERSION = 1
FACE_PMBANK_CHANNELS = 32


def unpack_facial_pmbank(blob: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Validate and unpack a ``FACE_PMBANK_v1`` (``FACEB01\\x00``, exact ``1,200 B``) binary blob."""
    raw = bytes(blob)
    if len(raw) < 8 or raw[:8] != FACE_PMBANK_MAGIC:
        raise PmbankCodecError(
            f"invalid FACE_PMBANK_v1 magic: got {raw[:8]!r}, expected {FACE_PMBANK_MAGIC!r}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_unknown_magic",
                "got_magic": repr(raw[:8]),
                "expected_magic": repr(FACE_PMBANK_MAGIC),
            },
        )
    if len(raw) != FACE_PMBANK_BYTES:
        raise PmbankCodecError(
            f"FACE_PMBANK_v1 byte length mismatch: expected {FACE_PMBANK_BYTES}, got {len(raw)}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_byte_len",
                "format": "facial_v1",
                "byte_len": len(raw),
                "expected_bytes": FACE_PMBANK_BYTES,
            },
        )
    magic, version, n_channels, fps, duration_s, flags = struct.unpack_from(
        FACE_PMBANK_HEADER_FMT, raw, 0
    )
    if version != FACE_PMBANK_VERSION or n_channels != FACE_PMBANK_CHANNELS:
        raise PmbankCodecError(
            f"FACE_PMBANK_v1 header mismatch: version={version} (expected {FACE_PMBANK_VERSION}), "
            f"n_channels={n_channels} (expected {FACE_PMBANK_CHANNELS})",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_header_invalid",
                "format": "facial_v1",
                "version": int(version),
                "n_channels": int(n_channels),
            },
        )
    if not (math.isfinite(fps) and fps > 0.0) or not (math.isfinite(duration_s) and duration_s > 0.0):
        raise PmbankCodecError(
            f"FACE_PMBANK_v1 requires finite positive fps and duration_s (got fps={fps!r}, duration_s={duration_s!r})",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_non_finite",
                "format": "facial_v1",
                "fps": float(fps) if math.isfinite(fps) else None,
                "duration_s": float(duration_s) if math.isfinite(duration_s) else None,
            },
        )
    (crc_stored,) = struct.unpack_from("<I", raw, FACE_PMBANK_BYTES - 4)
    crc_calc = zlib.crc32(raw[: FACE_PMBANK_BYTES - 4]) & 0xFFFFFFFF
    if crc_calc != crc_stored:
        raise PmbankCodecError(
            f"FACE_PMBANK_v1 CRC32 mismatch: calculated 0x{crc_calc:08x} != stored 0x{crc_stored:08x}",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_crc_mismatch",
                "format": "facial_v1",
                "crc_calc": f"0x{crc_calc:08x}",
                "crc_stored": f"0x{crc_stored:08x}",
            },
        )
    return {
        "format": "facial_v1",
        "morphology": "facial",
        "magic": magic.rstrip(b"\x00").decode("ascii"),
        "version": int(version),
        "n_channels": int(n_channels),
        "fps": float(fps),
        "duration_s": float(duration_s),
        "flags": int(flags),
        "byte_len": FACE_PMBANK_BYTES,
        "crc32": int(crc_stored),
        "crc32_hex": f"0x{crc_stored:08x}",
        "crc32_ok": True,
    }


def _inspect_pmbk(raw: bytes, path_label: str) -> dict[str, Any]:
    if len(raw) < 16:
        raise PmbankCodecError(
            f"PMBK file truncated ({len(raw)} bytes < 16-byte header)",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_truncated",
                "path": path_label,
                "byte_len": len(raw),
            },
        )
    version = struct.unpack_from("<H", raw, 4)[0]
    if version == SFI.PMBK_V86_VERSION:
        try:
            unp = SFI.unpack_sprint86_pmbank(raw)
        except ValueError as exc:
            msg = str(exc)
            if "CRC32" in msg:
                raise PmbankCodecError(
                    msg,
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_crc_mismatch",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            if "Expected 1414 or 1584" in msg:
                raise PmbankCodecError(
                    msg,
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_byte_len",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            raise PmbankCodecError(
                msg,
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_header_invalid",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            ) from None
        base_19 = unp["baseline_19"]
        harm = unp["harmonic_40x17"]
        deltas = unp["canon_deltas_5x17"]
        if (
            not np.all(np.isfinite(base_19))
            or not np.all(np.isfinite(harm))
            or (deltas is not None and not np.all(np.isfinite(deltas)))
        ):
            raise PmbankCodecError(
                "PMBK v0x0086 contains non-finite baseline, harmonic, or preset values",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_non_finite",
                    "path": path_label,
                    "format": "humanoid_v0x0086",
                },
            )
        variant = "extended" if unp["byte_len"] == SFI.PMBK_V86_EXTENDED_BYTES else "core"
        return {
            "ok": True,
            "path": path_label,
            "format": "humanoid_v0x0086",
            "variant": variant,
            "morphology": "humanoid",
            "magic": "PMBK",
            "version": int(unp["version"]),
            "version_hex": f"0x{int(unp['version']):04x}",
            "flags": int(unp["flags"]),
            "n_channels": int(unp["n_channels"]),
            "n_harmonics": int(unp["n_harmonics"]),
            "byte_len": int(unp["byte_len"]),
            "simd_16b_aligned": bool(unp["simd_16b_aligned"]),
            "crc32": int(unp["crc32"]),
            "crc32_hex": f"0x{int(unp['crc32']):08x}",
            "crc32_ok": True,
            "v_ref_mps": round(float(base_19[7]), 6),
            "l_step0_m": round(float(base_19[8]), 6),
            "has_canon_deltas": deltas is not None,
        }
    if version == SFI.PMBK_V87_VERSION:
        if len(raw) < 32:
            raise PmbankCodecError(
                f"PMBK v0x0087 file truncated ({len(raw)} bytes < 32-byte header)",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_truncated",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            )
        (
            _m, _ver, _fl, _mid, m_cnt, c_cnt, n_ch, _nh, n_presets, _pad, total_bytes, _crc, _sh
        ) = struct.unpack("<4sHHBBBBBBHIIQ", raw[:32])
        harm_raw_len = 34 * n_ch
        harm_aligned = ((harm_raw_len + 15) // 16) * 16
        expected_total = 32 + 48 + m_cnt * 32 + c_cnt * 32 + harm_aligned + n_presets * 48
        if expected_total != len(raw) or total_bytes != len(raw):
            raise PmbankCodecError(
                f"PMBK v0x0087 byte length mismatch: actual={len(raw)}, declared={total_bytes}, expected={expected_total}",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_byte_len",
                    "path": path_label,
                    "byte_len": len(raw),
                    "declared_bytes": int(total_bytes),
                    "expected_bytes": int(expected_total),
                },
            )
        try:
            unp = SFI.unpack_modular_pmbank_v2(raw)
        except ValueError as exc:
            msg = str(exc)
            if "CRC32" in msg:
                raise PmbankCodecError(
                    msg,
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_crc_mismatch",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            if "length" in msg.lower():
                raise PmbankCodecError(
                    msg,
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_byte_len",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            raise PmbankCodecError(
                msg,
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_header_invalid",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            ) from None
        if not np.all(np.isfinite(unp["harmonics"])):
            raise PmbankCodecError(
                "PMBK v0x0087 contains non-finite harmonic values",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_non_finite",
                    "path": path_label,
                    "format": "modular_v0x0087",
                },
            )
        return {
            "ok": True,
            "path": path_label,
            "format": "modular_v0x0087",
            "morphology": str(unp["morph_class_key"]),
            "magic": "PMBK",
            "version": int(unp["version"]),
            "version_hex": f"0x{int(unp['version']):04x}",
            "flags": int(unp["flags"]),
            "morph_class_id": int(unp["morph_class_id"]),
            "morph_class_key": str(unp["morph_class_key"]),
            "n_limbs": int(unp["n_limbs"]),
            "n_chains": int(unp["n_chains"]),
            "n_channels": int(unp["n_channels"]),
            "n_harmonics": int(unp["n_harmonics"]),
            "n_presets": int(unp["n_presets"]),
            "byte_len": int(unp["total_bytes"]),
            "simd_16b_aligned": bool(unp["simd_16b_aligned"]),
            "crc32": int(unp["crc32"]),
            "crc32_hex": f"0x{int(unp['crc32']):08x}",
            "crc32_ok": True,
        }
    raise PmbankCodecError(
        f"unsupported PMBK version 0x{version:04x} (expected 0x0086 or 0x0087)",
        {
            "gate": "PMBANK",
            "andon": "PmbankCodecError",
            "clause": "pmbank_header_invalid",
            "path": path_label,
            "version": int(version),
        },
    )


def _inspect_multimorph(raw: bytes, path_label: str) -> dict[str, Any]:
    try:
        info = MM.inspect_multimorph_pmbank(raw)
    except MM.GateMultiMorphMocap as exc:
        src_clause = (exc.evidence or {}).get("clause", "")
        if src_clause == "multimorph_pmbank_crc":
            raise PmbankCodecError(
                str(exc),
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_crc_mismatch",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            ) from None
        if src_clause == "multimorph_pmbank_byte_len":
            raise PmbankCodecError(
                str(exc),
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_byte_len",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            ) from None
        raise PmbankCodecError(
            str(exc),
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_header_invalid",
                "path": path_label,
                "byte_len": len(raw),
            },
        ) from None
    speed = float(info.get("nominal_speed_mps", float("nan")))
    freq = float(info.get("cycle_freq_hz", float("nan")))
    if not math.isfinite(speed) or not (math.isfinite(freq) and freq > 0.0):
        raise PmbankCodecError(
            f"multi-morphology .pmbank has non-finite speed or non-positive cycle_freq_hz (speed={speed!r}, freq={freq!r})",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_non_finite",
                "path": path_label,
                "morphology": info.get("morphology"),
            },
        )
    for k, v in info.items():
        if isinstance(v, float) and not math.isfinite(v):
            raise PmbankCodecError(
                f"multi-morphology .pmbank field {k!r} is non-finite",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_non_finite",
                    "path": path_label,
                    "field": k,
                },
            )
    fmt_map = {
        "QUADB01": "quadruped_v1",
        "SERPB01": "serpent_v1",
        "WINGB01": "winged_v1",
    }
    return {
        "ok": True,
        **info,
        "path": path_label,
        "format": fmt_map.get(str(info.get("magic")), "multimorph_v1"),
    }


def inspect_pmbank(source: Path | str | bytes | bytearray | memoryview) -> dict[str, Any]:
    """Auto-detect magic/version, verify schema/size/finiteness/CRC32, and return a JSON-safe receipt."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        path_label = "<bytes>"
    else:
        p = Path(source)
        if not p.is_file():
            raise PmbankCodecError(
                f".pmbank file does not exist: {p}",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_file_missing",
                    "path": str(p),
                },
            )
        try:
            raw = p.read_bytes()
        except OSError as exc:
            raise PmbankCodecError(
                f"unable to read .pmbank file {p}: {exc}",
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_file_unreadable",
                    "path": str(p),
                    "error": str(exc),
                },
            ) from None
        path_label = p.as_posix()

    if len(raw) < 8:
        raise PmbankCodecError(
            f".pmbank blob truncated ({len(raw)} bytes < 8-byte magic)",
            {
                "gate": "PMBANK",
                "andon": "PmbankCodecError",
                "clause": "pmbank_truncated",
                "path": path_label,
                "byte_len": len(raw),
            },
        )

    if raw[:4] == SFI.PMBK_V86_MAGIC:
        return _inspect_pmbk(raw, path_label)

    magic8 = raw[:8]
    if magic8 == AM.ARACHNID_PMBANK_MAGIC:
        try:
            unp = AM.unpack_arachnid_pmbank(raw)
        except AM.GateArachnidMocap as exc:
            src_clause = (exc.evidence or {}).get("clause", "")
            if src_clause == "arachnid_pmbank_crc":
                raise PmbankCodecError(
                    str(exc),
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_crc_mismatch",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            if src_clause == "arachnid_pmbank_truncated":
                raise PmbankCodecError(
                    str(exc),
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_byte_len",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            if src_clause == "arachnid_pmbank_non_finite":
                raise PmbankCodecError(
                    str(exc),
                    {
                        "gate": "PMBANK",
                        "andon": "PmbankCodecError",
                        "clause": "pmbank_non_finite",
                        "path": path_label,
                        "byte_len": len(raw),
                    },
                ) from None
            raise PmbankCodecError(
                str(exc),
                {
                    "gate": "PMBANK",
                    "andon": "PmbankCodecError",
                    "clause": "pmbank_header_invalid",
                    "path": path_label,
                    "byte_len": len(raw),
                },
            ) from None
        return {
            "ok": True,
            "path": path_label,
            "format": "arachnid_v1",
            "morphology": "arachnid",
            "magic": "PMBA8V1",
            "byte_len": AM.ARACHNID_PMBANK_BYTES,
            "crc32": int(unp["crc32"]),
            "crc32_hex": f"0x{int(unp['crc32']):08x}",
            "crc32_ok": True,
            "L_span": float(unp["L_span"]),
            "T_stride": float(unp["T_stride"]),
            "cadence_hz": round(1.0 / max(float(unp["T_stride"]), 1e-6), 4),
            "L_stride": float(unp["L_stride"]),
            "v_fwd": float(unp["v_fwd"]),
            "swing_lift": float(unp["swing_lift"]),
            "ac_peak": float(unp["ac_peak"]),
            "beta": [round(float(x), 4) for x in unp["beta"]],
            "phi": [round(float(x), 4) for x in unp["phi"]],
        }

    if magic8 in (MM.QUAD_MAGIC, MM.SERP_MAGIC, MM.WING_MAGIC):
        return _inspect_multimorph(raw, path_label)

    if magic8 == FACE_PMBANK_MAGIC:
        rec = unpack_facial_pmbank(raw)
        return {"ok": True, "path": path_label, **rec}

    raise PmbankCodecError(
        f"unrecognized .pmbank magic {magic8!r}",
        {
            "gate": "PMBANK",
            "andon": "PmbankCodecError",
            "clause": "pmbank_unknown_magic",
            "path": path_label,
            "byte_len": len(raw),
            "got_magic": repr(magic8),
        },
    )


def verify_pmbank(source: Path | str | bytes | bytearray | memoryview) -> dict[str, Any]:
    """Alias for ``inspect_pmbank`` emphasizing strict Gate PMBANK verification."""
    return inspect_pmbank(source)
