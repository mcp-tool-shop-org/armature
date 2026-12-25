# SPDX-License-Identifier: MIT
"""Real subprocess CLI entrypoint integration tests for v0.11 subcommands (F-9060af59).

Invokes ``python -m armature_core.cli ...`` across real process boundaries for:
- ``review`` (``--check``, ``--export-md``, and exit-2 ``REVIEW_HALT``)
- ``arachnid`` (``inspect``, ``verify``, and exit-2 ``ARACHNID_HALT``)
- ``mocap-gate`` (``check`` clean & glitch exit-2 ``MOCAP_GATE_HALT``)
- ``wan22`` (``emit-graph`` T2V/I2V/10s & exit-2 ``WAN22_HALT``)
- ``multimorph-mocap`` (``--pack-preset``, ``--inspect-pmbank``, & exit-2 ``MULTIMORPH_MOCAP_HALT``)
- ``clip-scan`` (valid 2-frame non-clipping GLB exit 0 & missing/corrupt exit-2 ``CLIP_SCAN_HALT``)
- ``pmbank`` (``inspect`` / ``verify`` on valid 1,280 B ``QUADB01\\x00`` bank & tampered exit-2 ``PMBANK_HALT``)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from armature_core import arachnid_mocap as AM
from armature_core import multimorph_mocap as MM
from armature_core import review_desk as RD
from conftest import REPO, TOOLS, load_ok_payload
from test_glb_clip_scanner import _build_synthetic_two_part_glb
from test_mocap_quality_gate import _write_soma77_npz


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([REPO, TOOLS])
    return subprocess.run(
        [sys.executable, "-m", "armature_core.cli", *args],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )


def _parse_halt(stdout: str, prefix: str) -> dict:
    marker = f"{prefix}_HALT "
    lines = [ln for ln in stdout.splitlines() if ln.startswith(marker)]
    assert len(lines) == 1, f"expected one {marker!r} line in stdout:\n{stdout}"
    doc = json.loads(
        lines[0][len(marker) :],
        parse_constant=lambda tok: (_ for _ in ()).throw(ValueError(f"non-finite token {tok!r}")),
    )
    assert isinstance(doc, dict), doc
    for key in ("tool", "outcome", "gate", "evidence", "error", "message"):
        assert key in doc, f"missing halt key {key!r}: {doc}"
    return doc


def _make_arachnid_pmbank_bytes() -> bytes:
    beta = np.array([0.62, 0.64, 0.61, 0.65, 0.63, 0.62, 0.64, 0.61], dtype=np.float64)
    phi = np.array([0.00, 0.45, 0.91, 0.36, 0.50, 0.95, 0.41, 0.86], dtype=np.float64)
    harm = np.zeros((28, 17), dtype=np.float64)
    harm[0, 1] = 0.005
    harm[2, 2] = 0.006
    return AM.pack_arachnid_pmbank(
        L_span=0.90,
        T_stride=0.60,
        L_stride=0.40,
        v_fwd=0.66,
        swing_lift=0.075,
        ac_peak=0.72,
        beta=beta,
        phi=phi,
        harm=harm,
    )


def test_subprocess_cli_review_check_export_md_and_halt(tmp_path: Path) -> None:
    desk = tmp_path / "desk"
    (desk / "clips").mkdir(parents=True)
    (desk / "clips" / "walk_01.mp4").write_bytes(b"FAKE_MP4_PAYLOAD_0123456789")
    catalog = {
        "version": 1,
        "items": [
            {
                "id": "W01c",
                "title": "Hero Walk",
                "sprint": "S88",
                "character": "Warden",
                "category": "Walk",
                "movement_type": "walk",
                "pipeline": "pmbank",
                "mp4_rel": "clips/walk_01.mp4",
            }
        ],
    }
    (desk / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    RD.save_review(desk, "W01c", {"verdict": "PASS", "rating": 5, "notes": "Locked"})

    proc_chk = _run_cli("review", "--desk", str(desk), "--check")
    assert proc_chk.returncode == 0, proc_chk.stderr + proc_chk.stdout
    ok_chk = load_ok_payload(proc_chk.stdout, "REVIEW_OK")
    assert ok_chk["cmd"] == "check"
    assert ok_chk["item_count"] == 1
    assert ok_chk["media_present"] == 1

    proc_chk_json = _run_cli("review", "--desk", str(desk), "--check", "--json")
    assert proc_chk_json.returncode == 0, proc_chk_json.stderr
    assert "REVIEW_OK" not in proc_chk_json.stdout
    chk_doc = json.loads(proc_chk_json.stdout)
    assert chk_doc["item_count"] == 1

    md_path = tmp_path / "out" / "review_summary.md"
    proc_md = _run_cli("review", "--desk", str(desk), "--export-md", "--out", str(md_path))
    assert proc_md.returncode == 0, proc_md.stderr + proc_md.stdout
    ok_md = load_ok_payload(proc_md.stdout, "REVIEW_OK")
    assert ok_md["cmd"] == "export-md"
    assert md_path.is_file()
    assert "`W01c`" in md_path.read_text(encoding="utf-8")

    proc_halt = _run_cli("review", "--desk", str(tmp_path / "missing_desk"), "--check")
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "REVIEW")
    assert halt["evidence"]["clause"] == "review_desk_dir_missing"


def test_subprocess_cli_arachnid_inspect_verify_and_halt(tmp_path: Path) -> None:
    raw = _make_arachnid_pmbank_bytes()
    assert len(raw) == 1052
    pm_path = tmp_path / "spider.pmbank"
    pm_path.write_bytes(raw)

    proc_ins = _run_cli("arachnid", "inspect", str(pm_path))
    assert proc_ins.returncode == 0, proc_ins.stderr + proc_ins.stdout
    ok_ins = load_ok_payload(proc_ins.stdout, "ARACHNID_OK")
    assert ok_ins["cmd"] == "inspect"
    assert ok_ins["byte_len"] == 1052

    proc_ver = _run_cli("arachnid", "verify", str(pm_path), "--json")
    assert proc_ver.returncode == 0, proc_ver.stderr + proc_ver.stdout
    assert "ARACHNID_OK" not in proc_ver.stdout
    ver_doc = json.loads(proc_ver.stdout)
    assert ver_doc["byte_len"] == 1052
    assert ver_doc["crc32_hex"].startswith("0x")

    tampered = bytearray(raw)
    tampered[-1] ^= 0xFF
    bad_path = tmp_path / "spider_tampered.pmbank"
    bad_path.write_bytes(bytes(tampered))
    proc_halt = _run_cli("arachnid", "verify", str(bad_path))
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "ARACHNID")
    assert halt["gate"] == "ARACHNID_MOCAP"
    assert halt["evidence"]["clause"] == "arachnid_pmbank_crc"


def test_subprocess_cli_mocap_gate_check_clean_and_glitch_halt(tmp_path: Path) -> None:
    clean_npz = _write_soma77_npz(tmp_path / "clean_walk.npz", n_frames=120)
    proc_ok = _run_cli("mocap-gate", "check", str(clean_npz))
    assert proc_ok.returncode == 0, proc_ok.stderr + proc_ok.stdout
    ok_doc = load_ok_payload(proc_ok.stdout, "MOCAP_GATE_OK")
    assert ok_doc["cmd"] == "check"
    assert ok_doc["passed_full_clip"] is True

    proc_json = _run_cli("mocap-gate", "check", str(clean_npz), "--json")
    assert proc_json.returncode == 0, proc_json.stderr + proc_json.stdout
    assert "MOCAP_GATE_OK" not in proc_json.stdout
    assert json.loads(proc_json.stdout)["passed_full_clip"] is True

    glitch_npz = _write_soma77_npz(tmp_path / "glitch_walk.npz", n_frames=120, glitch_frame=55)
    proc_halt = _run_cli("mocap-gate", "check", str(glitch_npz))
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "MOCAP_GATE")
    assert halt["gate"] == "MOCAP_QUALITY"
    assert halt["evidence"] and "clause" in halt["evidence"]


def test_subprocess_cli_wan22_emit_graph_and_halt(tmp_path: Path) -> None:
    out_bundle = tmp_path / "wan22" / "bundle_10s.json"
    proc_10s = _run_cli(
        "wan22",
        "emit-graph",
        "--mode",
        "t2v_10s",
        "--length",
        "81",
        "--out",
        str(out_bundle),
    )
    assert proc_10s.returncode == 0, proc_10s.stderr + proc_10s.stdout
    ok_10s = load_ok_payload(proc_10s.stdout, "WAN22_OK")
    assert ok_10s["cmd"] == "emit-graph"
    assert ok_10s["mode"] == "t2v_10s"
    assert ok_10s["expected_frames"] == 161
    assert ok_10s["passes"] == 2
    assert out_bundle.is_file()
    written = json.loads(out_bundle.read_text(encoding="utf-8"))
    assert written["passes"][0]["shift"] == 8.0
    assert written["passes"][1]["shift"] == 5.0

    proc_i2v = _run_cli(
        "wan22",
        "emit-graph",
        "--mode",
        "i2v",
        "--start-image",
        "seed.png",
        "--json",
    )
    assert proc_i2v.returncode == 0, proc_i2v.stderr + proc_i2v.stdout
    assert "WAN22_OK" not in proc_i2v.stdout
    i2v_doc = json.loads(proc_i2v.stdout)
    assert i2v_doc["mode"] == "i2v"
    assert i2v_doc["passes"][0]["shift"] == 5.0

    proc_halt = _run_cli("wan22", "emit-graph", "--mode", "t2v", "--length", "80")
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "WAN22")
    assert halt["evidence"]["clause"] == "wan22_invalid_frame_spec"


def test_subprocess_cli_multimorph_mocap_pack_inspect_and_halt(tmp_path: Path) -> None:
    quad_path = tmp_path / "jackal_walk.pmbank"
    proc_pack = _run_cli(
        "multimorph-mocap",
        "--pack-preset",
        "quadruped_walk",
        "--out",
        str(quad_path),
    )
    assert proc_pack.returncode == 0, proc_pack.stderr + proc_pack.stdout
    ok_pack = load_ok_payload(proc_pack.stdout, "MULTIMORPH_MOCAP_OK")
    assert ok_pack["preset"] == "quadruped_walk"
    raw = quad_path.read_bytes()
    assert len(raw) == 1280
    assert raw[:8] == b"QUADB01\x00"

    proc_ins = _run_cli("multimorph-mocap", "--inspect-pmbank", str(quad_path), "--json")
    assert proc_ins.returncode == 0, proc_ins.stderr + proc_ins.stdout
    assert "MULTIMORPH_MOCAP_OK" not in proc_ins.stdout
    ins_doc = json.loads(proc_ins.stdout)
    assert ins_doc["byte_len"] == 1280

    proc_halt = _run_cli("multimorph-mocap", "--pack-preset", "quadruped_walk")
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "MULTIMORPH_MOCAP")
    assert halt["gate"] == "MULTIMORPH_MOCAP"
    assert halt["evidence"] and "clause" in halt["evidence"]


def test_subprocess_cli_clip_scan_valid_and_halt(tmp_path: Path) -> None:
    """Contract for sibling Wave 14 `armature clip-scan <glb> [--json]` subcommand."""
    import pygltflib

    clean_glb = _build_synthetic_two_part_glb(tmp_path, penetrate_leg_through_coat=False)

    proc_ok = _run_cli("clip-scan", clean_glb)
    assert proc_ok.returncode == 0, proc_ok.stderr + proc_ok.stdout
    ok_doc = load_ok_payload(proc_ok.stdout, "CLIP_SCAN_OK")
    assert isinstance(ok_doc, dict)

    proc_json = _run_cli("clip-scan", clean_glb, "--json")
    assert proc_json.returncode == 0, proc_json.stderr + proc_json.stdout
    assert "CLIP_SCAN_OK" not in proc_json.stdout
    scan_doc = json.loads(proc_json.stdout)
    assert isinstance(scan_doc, dict)

    # Intersection violation
    clip_glb = _build_synthetic_two_part_glb(tmp_path, penetrate_leg_through_coat=True)
    proc_inter = _run_cli("clip-scan", clip_glb)
    assert proc_inter.returncode == 2, proc_inter.stdout + proc_inter.stderr
    halt_inter = _parse_halt(proc_inter.stdout, "CLIP_SCAN")
    assert halt_inter["evidence"]["clause"] == "clip_intersection_violation"

    # Floor clearance violation
    proc_floor = _run_cli("clip-scan", clean_glb, "--min-floor-mm=5000.0")
    assert proc_floor.returncode == 2, proc_floor.stdout + proc_floor.stderr
    halt_floor = _parse_halt(proc_floor.stdout, "CLIP_SCAN")
    assert halt_floor["evidence"]["clause"] == "clip_floor_violation"

    # Invalid threshold
    proc_thr = _run_cli("clip-scan", clean_glb, "--max-tri-pairs=-1")
    assert proc_thr.returncode == 2, proc_thr.stdout + proc_thr.stderr
    halt_thr = _parse_halt(proc_thr.stdout, "CLIP_SCAN")
    assert halt_thr["evidence"]["clause"] == "scanner_invalid_threshold"

    # Zero animations GLB
    no_anim_glb = tmp_path / "no_anim.glb"
    g_static = pygltflib.GLTF2().load(clean_glb)
    g_static.animations = []
    g_static.save_binary(str(no_anim_glb))
    proc_no_anim = _run_cli("clip-scan", str(no_anim_glb))
    assert proc_no_anim.returncode == 2, proc_no_anim.stdout + proc_no_anim.stderr
    halt_no_anim = _parse_halt(proc_no_anim.stdout, "CLIP_SCAN")
    assert halt_no_anim["evidence"]["clause"] == "scanner_no_animations"

    proc_missing = _run_cli("clip-scan", str(tmp_path / "missing.glb"))
    assert proc_missing.returncode == 2, proc_missing.stdout + proc_missing.stderr
    halt_missing = _parse_halt(proc_missing.stdout, "CLIP_SCAN")
    assert halt_missing["evidence"]["clause"] == "scanner_glb_missing"

    corrupt_glb = tmp_path / "corrupt.glb"
    corrupt_glb.write_bytes(b"NOT_A_VALID_GLB_HEADER_0000")
    proc_corrupt = _run_cli("clip-scan", str(corrupt_glb))
    assert proc_corrupt.returncode == 2, proc_corrupt.stdout + proc_corrupt.stderr
    halt_corrupt = _parse_halt(proc_corrupt.stdout, "CLIP_SCAN")
    assert halt_corrupt["evidence"]["clause"] == "scanner_invalid_glb"


def test_subprocess_cli_pmbank_inspect_verify_and_halt(tmp_path: Path) -> None:
    """Contract for sibling Wave 14 `armature pmbank inspect|verify <file> [--json]` subcommand."""
    import struct
    import zlib

    quad_bytes = MM.pack_preset_pmbank("quadruped_walk")
    assert len(quad_bytes) == 1280
    assert quad_bytes[:8] == b"QUADB01\x00"
    quad_path = tmp_path / "quad_walk.pmbank"
    quad_path.write_bytes(quad_bytes)

    proc_ins = _run_cli("pmbank", "inspect", str(quad_path))
    assert proc_ins.returncode == 0, proc_ins.stderr + proc_ins.stdout
    ok_ins = load_ok_payload(proc_ins.stdout, "PMBANK_OK")
    assert isinstance(ok_ins, dict)

    proc_ver_json = _run_cli("pmbank", "verify", str(quad_path), "--json")
    assert proc_ver_json.returncode == 0, proc_ver_json.stderr + proc_ver_json.stdout
    assert "PMBANK_OK" not in proc_ver_json.stdout
    ver_doc = json.loads(proc_ver_json.stdout)
    assert isinstance(ver_doc, dict)

    tampered = bytearray(quad_bytes)
    tampered[-1] ^= 0xFF
    bad_path = tmp_path / "quad_tampered.pmbank"
    bad_path.write_bytes(bytes(tampered))
    proc_halt = _run_cli("pmbank", "verify", str(bad_path))
    assert proc_halt.returncode == 2, proc_halt.stdout + proc_halt.stderr
    halt = _parse_halt(proc_halt.stdout, "PMBANK")
    assert halt["evidence"]["clause"] == "pmbank_crc_mismatch"

    proc_missing = _run_cli("pmbank", "inspect", str(tmp_path / "no_such.pmbank"))
    assert proc_missing.returncode == 2, proc_missing.stdout + proc_missing.stderr
    halt_missing = _parse_halt(proc_missing.stdout, "PMBANK")
    assert halt_missing["evidence"]["clause"] == "pmbank_file_missing"

    if os.name == "nt":
        import msvcrt

        locked_path = tmp_path / "locked.pmbank"
        locked_path.write_bytes(quad_bytes)
        with open(locked_path, "r+b") as fh:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, len(quad_bytes))
            try:
                proc_unreadable = _run_cli("pmbank", "inspect", str(locked_path))
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, len(quad_bytes))
        assert proc_unreadable.returncode == 2, proc_unreadable.stdout + proc_unreadable.stderr
        halt_unreadable = _parse_halt(proc_unreadable.stdout, "PMBANK")
        assert halt_unreadable["evidence"]["clause"] == "pmbank_file_unreadable"
    else:
        from unittest import mock

        from armature_core import pmbank_inspect as PI

        locked_path = tmp_path / "locked_posix.pmbank"
        locked_path.write_bytes(quad_bytes)
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            locked_path.chmod(0o000)
            try:
                proc_unreadable = _run_cli("pmbank", "inspect", str(locked_path))
            finally:
                locked_path.chmod(0o644)
            assert proc_unreadable.returncode == 2, proc_unreadable.stdout + proc_unreadable.stderr
            halt_unreadable = _parse_halt(proc_unreadable.stdout, "PMBANK")
            assert halt_unreadable["evidence"]["clause"] == "pmbank_file_unreadable"
        else:
            with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
                with pytest.raises(PI.PmbankCodecError) as exc_unr:
                    PI.inspect_pmbank(locked_path)
            assert exc_unr.value.evidence["clause"] == "pmbank_file_unreadable"

    unk_path = tmp_path / "unknown.pmbank"
    unk_path.write_bytes(b"BADMAGIC" + b"\x00" * 64)
    proc_unk = _run_cli("pmbank", "inspect", str(unk_path))
    assert proc_unk.returncode == 2, proc_unk.stdout + proc_unk.stderr
    halt_unk = _parse_halt(proc_unk.stdout, "PMBANK")
    assert halt_unk["evidence"]["clause"] == "pmbank_unknown_magic"

    # Valid magic & length FACE_PMBANK_v1 with invalid header version=99
    bad_face = bytearray(1200)
    struct.pack_into("<8sHHffI", bad_face, 0, b"FACEB01\x00", 99, 28, 60.0, 1.0, 0)
    crc_f = zlib.crc32(bytes(bad_face[:1196])) & 0xFFFFFFFF
    struct.pack_into("<I", bad_face, 1196, crc_f)
    bad_hdr_path = tmp_path / "bad_face_hdr.pmbank"
    bad_hdr_path.write_bytes(bytes(bad_face))
    proc_hdr = _run_cli("pmbank", "verify", str(bad_hdr_path))
    assert proc_hdr.returncode == 2, proc_hdr.stdout + proc_hdr.stderr
    halt_hdr = _parse_halt(proc_hdr.stdout, "PMBANK")
    assert halt_hdr["evidence"]["clause"] == "pmbank_header_invalid"
