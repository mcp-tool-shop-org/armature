"""Deterministic fuzz corpus and regression tests for pure-CPU armature_core targets.

Exercises the exact same targets as the PythonAtheris harness (`fuzz/fuzz_armature.py`)
offline with zero GPU, CUDA, Blender, Ollama, or network calls.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import random
import struct
import zlib

import pytest
from armature_core import canon, shotspec
from armature_core.errors import GateCanon, SpecError
from conftest import REPO


def _load_targets():
    path = os.path.join(REPO, "fuzz", "targets.py")
    spec = importlib.util.spec_from_file_location("armature_fuzz_targets", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load_targets()


def test_atheris_harness_parses_and_uses_pure_cpu_targets():
    """Verify fuzz/fuzz_armature.py satisfies PythonAtheris structure without GPU/network imports."""
    harness_path = os.path.join(REPO, "fuzz", "fuzz_armature.py")
    with open(harness_path, encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src, filename=harness_path)

    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])

    assert "atheris" in imported_roots
    forbidden = {"torch", "cuda", "bpy", "ollama", "requests", "urllib", "socket", "httpx"}
    assert imported_roots.isdisjoint(forbidden), imported_roots & forbidden
    assert "atheris.Setup" in src
    assert "atheris.Fuzz" in src
    assert "atheris.FuzzedDataProvider" in src
    assert 'if __name__ == "__main__":' in src


def test_glb_fuzz_corpus(tmp_path):
    """Malformed, truncated, and adversarial GLB containers raise MalformedGLB cleanly."""
    d = str(tmp_path)
    corpus = [
        b"",
        b"not-a-glb",
        struct.pack("<III", 0x46546C67, 1, 12),
        struct.pack("<III", 0x46546C67, 2, 999),
        struct.pack("<III", 0x46546C67, 2, 16) + b"\x00\x00\x00\x00",
        struct.pack("<III", 0x46546C67, 2, 22) + struct.pack("<II", 0xFFFFFFFF, 0x4E4F534A) + b"{}",
        T.build_valid_glb([]),
        # Raw GLB JSON chunk containing non-standard NaN token (json.dumps rejects allow_nan=False).
        (
            struct.pack("<III", 0x46546C67, 2, 32)
            + struct.pack("<II", 12, 0x4E4F534A)
            + b'{"a": NaN}  '
        ),
        T.build_valid_glb({"images": [{"bufferView": True}], "bufferViews": [{"byteLength": 1}]}, b"\x00\x00\x00\x00"),
        T.build_valid_glb({"images": [{"bufferView": -1}], "bufferViews": [{"byteLength": 1}]}, b"\x00\x00\x00\x00"),
        T.build_valid_glb({"images": [{"bufferView": 0}], "bufferViews": [{"byteOffset": 0, "byteLength": 10}]}, b"\x00\x00\x00\x00"),
        T.build_valid_glb({"images": [{"bufferView": 0}], "bufferViews": [{"byteOffset": 0, "byteLength": 2}]}, b"\x89PNG"),
    ]
    for payload in corpus:
        T.fuzz_glb(payload, d)


def test_png_fuzz_corpus(tmp_path):
    """Malformed PNG streams, dimension bombs, and CRC errors raise PngWriteError cleanly."""
    d = str(tmp_path)
    corpus = [
        b"",
        b"\x89PNG\r\n\x1a\n",
        T.build_valid_png(0, 1, 8, 0, b"\x00"),
        T.build_valid_png(1, 0, 8, 0, b"\x00"),
        T.build_valid_png(0xFFFFFFFF, 2, 8, 6, b"\x00"),
        T.build_valid_png(2, 2, 16, 0, b"\x00\x00"),
        T.build_valid_png(2, 2, 8, 3, b"\x00\x00"),
        T.build_valid_png(2, 2, 1, 2, b"\x00\x00"),
        T.build_valid_png(2, 2, 8, 0, b"\x00\x01\x02"),
        T.build_valid_png(2, 2, 8, 0, b"\x00\x01\x02\x00\x03\x04"),
    ]
    for payload in corpus:
        T.fuzz_png(payload, d)

    # Corrupted zlib stream inside valid chunk framing
    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 0)
    bad_zlib = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr
        + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
        + struct.pack(">I", 4) + b"IDAT" + b"xxxx"
        + struct.pack(">I", zlib.crc32(b"IDATxxxx") & 0xFFFFFFFF)
        + struct.pack(">I", 0) + b"IEND"
        + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    )
    T.fuzz_png(bad_zlib, d)


def test_shotspec_and_canon_regression_and_corpus(tmp_path):
    """Verify real bugs uncovered by fuzzing stay fixed and corpus payloads refuse cleanly."""
    # 1. shotspec bool spec_version regression (True == 1 in Python)
    with pytest.raises(SpecError) as spec_exc:
        shotspec.normalise_spec({
            "spec_version": True,
            "name": "fuzz",
            "generator": "wan-vace",
            "asset": {"path": "subject.glb"},
            "resolution": {"width": 64, "height": 64},
            "frames": {"count": 5, "fps": 16},
            "channels": ["depth"],
        })
    assert spec_exc.value.evidence["clause"] == "spec_version_unsupported", (
        spec_exc.value.evidence
    )

    # 2. canon boolean schema regression (int(True) == 1 in Python)
    p_schema = tmp_path / "bool_schema.json"
    p_schema.write_text(
        json.dumps({"schema": True, "surfaces": [], "legal_clauses": []}),
        encoding="utf-8",
    )
    with pytest.raises(GateCanon) as sch_exc:
        canon.load(str(p_schema))
    assert sch_exc.value.evidence["clause"] == "schema", sch_exc.value.evidence

    # 3. canon unhashable / non-string surface id regression (used to crash cover() with TypeError)
    for bad_id in (["unhashable"], None, "", 123, {"k": "v"}):
        p_surf = tmp_path / "bad_surface_id.json"
        p_surf.write_text(
            json.dumps({"schema": 1, "surfaces": [{"id": bad_id}], "legal_clauses": []}),
            encoding="utf-8",
        )
        with pytest.raises(GateCanon) as sid_exc:
            canon.load(str(p_surf))
        assert sid_exc.value.evidence["clause"] == "surface_needs_id", (
            f"{bad_id!r}: {sid_exc.value.evidence}"
        )

    # 4. canon non-string prompt regression (used to crash cover() with AttributeError)
    p_ok = tmp_path / "ok_canon.json"
    p_ok.write_text(
        json.dumps({
            "schema": 1,
            "surfaces": [{"id": "torso", "occupant": {"phrase": "black plate", "ratified": True}}],
            "legal_clauses": [],
        }),
        encoding="utf-8",
    )
    doc = canon.load(str(p_ok))
    for bad_prompt in (123, ["black plate"], {"text": "black plate"}):
        with pytest.raises(GateCanon) as p_exc:
            canon.cover(doc, bad_prompt)
        assert p_exc.value.evidence["clause"] == "missing_prompt", (
            f"{bad_prompt!r}: {p_exc.value.evidence}"
        )

    # Corpus sweep across shotspec, canon, route_gates, and cli
    d = str(tmp_path)
    text_corpus = [
        "",
        "not json",
        "[]",
        "{}",
        '{"spec_version": 1, "gates": {}}',
        '{"spec_version": true}',
        '{"schema": 1, "surfaces": [{"id": ["x"]}], "legal_clauses": []}',
        '{"1": {"class_type": "KSampler", "inputs": {"seed": NaN}}}',
        '{"prompt": {"1": {"class_type": "KSampler"}}, "workflow": {"nodes": []}}',
    ]
    for text in text_corpus:
        T.fuzz_shotspec(text, d)
        T.fuzz_canon(text, "black plate", d)
        T.fuzz_route_gates(text, "2026-13-45", d)
        T.fuzz_cli(text)


def test_glb_clip_scanner_and_pmbank_fuzz_corpus(tmp_path):
    """Malformed GLB scanner inputs and binary .pmbank payloads refuse cleanly without crashes."""
    d = str(tmp_path)
    glb_corpus = [
        b"",
        b"not-a-glb",
        struct.pack("<III", 0x46546C67, 2, 12),
        T.build_valid_glb({"asset": {"version": "2.0"}}),
        T.build_valid_glb({"asset": {"version": "2.0"}, "skins": [], "meshes": [], "nodes": []}),
        T.build_valid_glb(
            {
                "asset": {"version": "2.0"},
                "skins": [{"joints": [0], "inverseBindMatrices": 0}],
                "nodes": [{"name": "hips"}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "MAT4"}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 4}],
                "buffers": [{"byteLength": 4}],
            },
            b"\x00\x00\x00\x00",
        ),
    ]
    for payload in glb_corpus:
        T.fuzz_glb_clip_scanner(payload, d)

    # Malformed, truncated, bad-CRC, and valid-CRC NaN/Inf/out-of-range binary .pmbank blobs
    def _with_tail_crc(body: bytes) -> bytes:
        return body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)

    quad_bad_crc = b"QUADB01\x00" + (b"\x00" * (1280 - 8))
    serp_bad_crc = b"SERPB01\x00" + (b"\x00" * (1184 - 8))
    wing_bad_crc = b"WINGB01\x00" + (b"\x00" * (1408 - 8))
    arach_bad_crc = b"PMBA8V1\x00" + (b"\x00" * (1052 - 8))
    # Valid-CRC NaN/Inf/out-of-range payloads for every Sprint 88-90 .pmbank morphology
    arach_nan = _with_tail_crc(
        b"PMBA8V1\x00"
        + struct.pack("<6f", float("nan"), 1.0, 1.0, 1.0, 0.1, 0.9)
        + (b"\x00" * (1052 - 36))
    )
    quad_nan = _with_tail_crc(
        struct.pack("<8sHHffI", b"QUADB01\x00", 1, 2, float("nan"), float("inf"), 1)
        + (b"\x00" * (1280 - 28))
    )
    quad_bad_schema = _with_tail_crc(
        struct.pack("<8sHHffI", b"QUADB01\x00", 99, 2, 1.5, 1.2, 1)
        + (b"\x00" * (1280 - 28))
    )
    serp_nan = _with_tail_crc(
        struct.pack("<8sHHffI", b"SERPB01\x00", 1, 3, float("nan"), float("-inf"), 1)
        + (b"\x00" * (1184 - 28))
    )
    serp_bad_schema = _with_tail_crc(
        struct.pack("<8sHHffI", b"SERPB01\x00", 7, 3, 0.8, 0.9, 1)
        + (b"\x00" * (1184 - 28))
    )
    wing_nan = _with_tail_crc(
        struct.pack("<8sHHffI", b"WINGB01\x00", 1, 4, float("inf"), float("nan"), 1)
        + (b"\x00" * (1408 - 28))
    )
    wing_bad_schema = _with_tail_crc(
        struct.pack("<8sHHffI", b"WINGB01\x00", 42, 4, 2.0, 1.0, 1)
        + (b"\x00" * (1408 - 28))
    )
    pmbk_v86_bad = b"PMBK" + (b"\x00" * (1584 - 4))
    # Valid-CRC v0x0086 1,584 B payload with NaN/Inf FP16 entries (0x7e00 = NaN, 0x7c00 = +Inf)
    pmbk_v86_body = struct.pack("<2H", 0x7E00, 0x7C00) + (b"\x00" * (1584 - 16 - 4))
    pmbk_v86_nan = (
        struct.pack(
            "<4sHHBBHI",
            b"PMBK",
            0x0086,
            0x0003,
            40,
            8,
            1584,
            zlib.crc32(pmbk_v86_body) & 0xFFFFFFFF,
        )
        + pmbk_v86_body
    )
    # Valid-CRC v2 (0x0087) 336 B payload with NaN FP16 harmonics and out-of-range channel count
    pmbk_v2_body = (b"\x00" * 176) + (struct.pack("<H", 0x7E00) * 40) + (b"\x00" * 48)
    pmbk_v2_crc = zlib.crc32(pmbk_v2_body) & 0xFFFFFFFF
    pmbk_v2_nan = (
        struct.pack(
            "<4sHHBBBBBBHIIQ",
            b"PMBK",
            0x0087,
            1,
            1,
            2,
            2,
            2,
            8,
            1,
            0,
            32 + len(pmbk_v2_body),
            pmbk_v2_crc,
            0x504D424B_30303837,
        )
        + pmbk_v2_body
    )
    pmbk_v2_oor = (
        struct.pack(
            "<4sHHBBBBBBHIIQ",
            b"PMBK",
            0x0087,
            1,
            1,
            2,
            2,
            255,
            8,
            1,
            0,
            32 + len(pmbk_v2_body),
            pmbk_v2_crc,
            0x504D424B_30303837,
        )
        + pmbk_v2_body
    )
    pmbank_corpus = [
        b"",
        b"PMBA8V1\x00short",
        b"QUADB01\x00short",
        quad_bad_crc,
        serp_bad_crc,
        wing_bad_crc,
        arach_bad_crc,
        arach_nan,
        quad_nan,
        quad_bad_schema,
        serp_nan,
        serp_bad_schema,
        wing_nan,
        wing_bad_schema,
        pmbk_v86_bad,
        pmbk_v86_nan,
        pmbk_v2_nan,
        pmbk_v2_oor,
    ]
    for blob in pmbank_corpus:
        T.fuzz_pmbank(blob)


def test_deterministic_prng_fuzz_sweep(tmp_path):
    """Run deterministic pseudo-random byte vectors through all 10 pure-CPU fuzz targets."""
    rng = random.Random(20261208)
    d = str(tmp_path)
    for _ in range(300):
        size = rng.randint(1, 2048)
        payload = rng.randbytes(size)
        fdp = T.ByteConsumer(payload)
        T.dispatch_fuzz_input(fdp, d)

    # Full-size prefixed valid-magic / valid-CRC PRNG mutation sweep across all .pmbank formats
    tail_crc_specs = (
        (b"PMBA8V1\x00", 1052),
        (b"SERPB01\x00", 1184),
        (b"QUADB01\x00", 1280),
        (b"WINGB01\x00", 1408),
    )
    for magic, total_len in tail_crc_specs:
        for _ in range(16):
            body = magic + rng.randbytes(total_len - len(magic) - 4)
            T.fuzz_pmbank(body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF))
    for _ in range(16):
        body = rng.randbytes(1584 - 16)
        hdr = struct.pack(
            "<4sHHBBHI", b"PMBK", 0x0086, 0x0003, 40, 8, 1584, zlib.crc32(body) & 0xFFFFFFFF
        )
        T.fuzz_pmbank(hdr + body)
    # Valid-header / valid-CRC32 PRNG mutation sweep for modular v2 (0x0087, 32 B hdr + 304 B body)
    for _ in range(16):
        body = rng.randbytes(304)
        hdr = struct.pack(
            "<4sHHBBBBBBHIIQ",
            b"PMBK",
            0x0087,
            1,
            1,
            2,
            2,
            2,
            8,
            1,
            0,
            32 + len(body),
            zlib.crc32(body) & 0xFFFFFFFF,
            0x504D424B_30303837,
        )
        T.fuzz_pmbank(hdr + body)
