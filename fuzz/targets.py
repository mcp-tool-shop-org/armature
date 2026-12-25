"""Pure-CPU fuzz targets for armature_core parsers, validators, gates, and math.

No GPU, PyTorch, CUDA, Blender (bpy), Ollama, GUI, or network calls.
Shared between the Atheris harness (`fuzz/fuzz_armature.py`) and the
deterministic offline corpus tests (`tests/test_fuzz_corpus.py`).
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
import zlib

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS_DIR = os.path.join(_REPO_ROOT, "tools")
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import numpy as np
from armature_core import (
    arachnid_mocap,
    canon,
    channels,
    cli,
    framing,
    glb,
    glb_clip_scanner,
    multimorph_mocap,
    openpose,
    pngio,
    resample,
    route_gates,
    shotspec,
    so3_flow_and_inertializer,
)
from armature_core.errors import ArmatureError


class ByteConsumer:
    """Deterministic fallback FuzzedDataProvider for offline corpus tests."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def remaining_bytes(self) -> int:
        return max(0, len(self._data) - self._pos)

    def ConsumeBytes(self, count: int) -> bytes:
        if count <= 0 or self._pos >= len(self._data):
            return b""
        chunk = self._data[self._pos : self._pos + count]
        self._pos += len(chunk)
        return chunk

    def ConsumeIntInRange(self, lo: int, hi: int) -> int:
        if lo >= hi:
            return lo
        raw = self.ConsumeBytes(4)
        val = int.from_bytes(raw.ljust(4, b"\x00"), "little")
        return lo + (val % (hi - lo + 1))

    def ConsumeBool(self) -> bool:
        b = self.ConsumeBytes(1)
        return bool(b[0] & 1) if b else False

    def ConsumeUnicodeNoSurrogates(self, max_len: int) -> str:
        raw = self.ConsumeBytes(max_len)
        return raw.decode("utf-8", errors="ignore")

    def ConsumeFloat(self) -> float:
        raw = self.ConsumeBytes(8)
        if len(raw) < 8:
            return 0.0
        val = struct.unpack("<d", raw)[0]
        return val


def _safe_json_loads(text: str) -> object | None:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def fuzz_glb(raw: bytes, tmpdir: str) -> None:
    """Fuzz GLB chunk parsing and bufferView image extraction."""
    path = os.path.join(tmpdir, "fuzz.glb")
    with open(path, "wb") as fh:
        fh.write(raw)
    try:
        glb.read_chunks(path)
        glb.embedded_images(path)
    except ArmatureError:
        pass


def fuzz_png(raw: bytes, tmpdir: str) -> None:
    """Fuzz PNG chunk/IHDR/IDAT decoding and small-array round-trip writing."""
    path = os.path.join(tmpdir, "fuzz.png")
    with open(path, "wb") as fh:
        fh.write(raw)
    try:
        pngio.read_png(path)
    except ArmatureError:
        pass

    if len(raw) >= 4:
        w = (raw[0] % 8) + 1
        h = (raw[1] % 8) + 1
        c = (1, 3, 4)[raw[2] % 3]
        needed = w * h * c
        body = (raw[3:] * ((needed // max(1, len(raw[3:]))) + 1))[:needed]
        arr = np.frombuffer(body, dtype=np.uint8)
        arr = arr.reshape((h, w)) if c == 1 else arr.reshape((h, w, c))
        out_path = os.path.join(tmpdir, "fuzz_out.png")
        try:
            pngio.write_png(out_path, arr, bit_depth=8)
            loaded, _ = pngio.read_png(out_path)
            if loaded.shape != arr.shape:
                raise RuntimeError(
                    f"PNG round-trip shape mismatch: wrote {arr.shape}, loaded {loaded.shape}"
                )
        except ArmatureError:
            pass


def fuzz_shotspec(text: str, tmpdir: str) -> None:
    """Fuzz shot-spec JSON normalization, file loading, and serialization."""
    parsed = _safe_json_loads(text)
    if parsed is not None:
        try:
            norm = shotspec.normalise_spec(parsed)
            out_path = os.path.join(tmpdir, "fuzz_spec_out.json")
            shotspec.dump_spec(norm, out_path)
        except ArmatureError:
            pass

    path = os.path.join(tmpdir, "fuzz_spec.json")
    with open(path, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    try:
        shotspec.load_spec(path)
    except ArmatureError:
        pass


def fuzz_canon(text: str, prompt: str, tmpdir: str) -> None:
    """Fuzz canon surfaces file loading, coverage, and forward/reverse cover."""
    path = os.path.join(tmpdir, "fuzz_canon.json")
    with open(path, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    try:
        doc = canon.load(path)
        canon.coverage(doc)
        canon.cover(doc, prompt)
    except ArmatureError:
        pass


def fuzz_route_gates(text: str, date_text: str, tmpdir: str) -> None:
    """Fuzz Comfy graph normalization, verification, date parsing, and frame legality."""
    parsed = _safe_json_loads(text)
    if parsed is not None:
        for fn in (route_gates.normalise_graph, route_gates.is_api_format, route_gates.verify):
            try:
                fn(parsed)
            except ArmatureError:
                pass

    path = os.path.join(tmpdir, "fuzz_graph.json")
    with open(path, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    try:
        route_gates.load_graph(path)
    except ArmatureError:
        pass

    try:
        route_gates.parse_as_of_date(date_text)
    except ArmatureError:
        pass


def fuzz_framing_and_resample(fdp) -> None:
    """Fuzz camera projection geometry, path keys, and quaternion/rotation algebra."""
    vals = [fdp.ConsumeFloat() for _ in range(8)]
    width = fdp.ConsumeIntInRange(-16, 2048)
    height = fdp.ConsumeIntInRange(-16, 2048)
    try:
        framing.half_fovs(vals[0], vals[1], width, height)
    except ArmatureError:
        pass
    try:
        framing.ortho_half_spans(vals[2], width, height)
    except ArmatureError:
        pass
    try:
        framing.project(
            (vals[0], vals[1], vals[2]),
            (vals[3], vals[4], vals[5]),
            vals[6],
            vals[7],
            vals[0],
            vals[1],
            vals[2],
            width,
            height,
        )
    except ArmatureError:
        pass

    # Rotation / quaternion algebra
    mat = [[fdp.ConsumeFloat() for _ in range(3)] for _ in range(3)]
    if all(math.isfinite(x) for row in mat for x in row):
        try:
            resample.is_rotation(mat)
            resample.require_rotation(mat, "fuzz")
        except ArmatureError:
            pass

    q1 = [fdp.ConsumeFloat() for _ in range(4)]
    q2 = [fdp.ConsumeFloat() for _ in range(4)]
    t = fdp.ConsumeFloat()
    try:
        resample.quat_normalise(q1)
    except ArmatureError:
        pass
    try:
        resample.slerp(q1, q2, t)
    except ArmatureError:
        pass


def fuzz_openpose_and_channels(fdp) -> None:
    """Fuzz OpenPose drawing convention & alpha/depth channel maths."""
    w = fdp.ConsumeIntInRange(1, 32)
    h = fdp.ConsumeIntInRange(1, 32)
    pts = np.array(
        [[fdp.ConsumeFloat(), fdp.ConsumeFloat(), fdp.ConsumeFloat()] for _ in range(18)],
        dtype=np.float64,
    )
    try:
        openpose.draw_body(w, h, pts)
    except ArmatureError:
        pass

    alpha = np.array(
        [[fdp.ConsumeFloat() for _ in range(4)] for _ in range(4)],
        dtype=np.float64,
    )
    try:
        channels.mask_from_alpha(alpha, threshold=fdp.ConsumeFloat())
    except ArmatureError:
        pass


def fuzz_cli(text: str) -> None:
    """Fuzz pure-CPU CLI helpers and argparse handling."""
    try:
        cli._parse_frame(text)
    except ArmatureError:
        pass

    try:
        cli._parse_attribution_json(text, label="fuzz", RG=route_gates)
    except ArmatureError:
        pass


def fuzz_glb_clip_scanner(raw: bytes, tmpdir: str) -> None:
    """Fuzz glb_clip_scanner context preparation and intersection scan on arbitrary GLB bytes."""
    path = os.path.join(tmpdir, "fuzz_scan.glb")
    with open(path, "wb") as fh:
        fh.write(raw)
    try:
        ctx = glb_clip_scanner.prepare_glb_scanner_context(path)
        g = ctx.get("gltf")
        if g is not None and getattr(g, "animations", None):
            glb_clip_scanner.scan_clip_intersections(ctx, 0, frame_stride=1)
    except (
        ArmatureError,
        AttributeError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        struct.error,
        OSError,
    ):
        pass


def fuzz_pmbank(raw: bytes) -> None:
    """Fuzz binary .pmbank decoders (arachnid, multi-morphology, sprint86, modular v2)."""
    for fn in (
        arachnid_mocap.unpack_arachnid_pmbank,
        multimorph_mocap.inspect_multimorph_pmbank,
        so3_flow_and_inertializer.unpack_sprint86_pmbank,
        so3_flow_and_inertializer.unpack_modular_pmbank_v2,
    ):
        try:
            fn(raw)
        except (ArmatureError, ValueError):
            pass


def build_valid_glb(js_obj: object, bin_bytes: bytes = b"") -> bytes:
    """Helper to construct a syntactically framed GLB container for corpus tests."""
    jbytes = json.dumps(js_obj).encode("utf-8")
    while len(jbytes) % 4:
        jbytes += b" "
    while len(bin_bytes) % 4:
        bin_bytes += b"\x00"
    total = 12 + 8 + len(jbytes) + (8 + len(bin_bytes) if bin_bytes else 0)
    out = struct.pack("<III", glb.GLB_MAGIC, 2, total)
    out += struct.pack("<II", len(jbytes), glb.CHUNK_JSON) + jbytes
    if bin_bytes:
        out += struct.pack("<II", len(bin_bytes), glb.CHUNK_BIN) + bin_bytes
    return out


def build_valid_png(width: int, height: int, bit_depth: int, color_type: int, payload: bytes) -> bytes:
    """Helper to construct a syntactically framed PNG container for corpus tests."""
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    idat = zlib.compress(payload)
    return (
        b"\x89PNG\r\n\x1a\n"
        + pngio._chunk(b"IHDR", ihdr)
        + pngio._chunk(b"IDAT", idat)
        + pngio._chunk(b"IEND", b"")
    )


def dispatch_fuzz_input(fdp, tmpdir: str) -> None:
    """Route a FuzzedDataProvider / ByteConsumer into all pure-CPU fuzz targets."""
    selector = fdp.ConsumeIntInRange(0, 9)
    if selector == 0:
        fuzz_glb(fdp.ConsumeBytes(512), tmpdir)
    elif selector == 1:
        fuzz_png(fdp.ConsumeBytes(512), tmpdir)
    elif selector == 2:
        fuzz_shotspec(fdp.ConsumeUnicodeNoSurrogates(512), tmpdir)
    elif selector == 3:
        prompt = fdp.ConsumeUnicodeNoSurrogates(128)
        doc_text = fdp.ConsumeUnicodeNoSurrogates(512)
        fuzz_canon(doc_text, prompt, tmpdir)
    elif selector == 4:
        date_text = fdp.ConsumeUnicodeNoSurrogates(32)
        graph_text = fdp.ConsumeUnicodeNoSurrogates(512)
        fuzz_route_gates(graph_text, date_text, tmpdir)
    elif selector == 5:
        fuzz_framing_and_resample(fdp)
    elif selector == 6:
        fuzz_openpose_and_channels(fdp)
    elif selector == 7:
        fuzz_cli(fdp.ConsumeUnicodeNoSurrogates(256))
    elif selector == 8:
        fuzz_glb_clip_scanner(fdp.ConsumeBytes(512), tmpdir)
    else:
        fuzz_pmbank(fdp.ConsumeBytes(2048))
