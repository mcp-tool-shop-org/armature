"""Unit and CLI tests for armature_core.arachnid_mocap (ARACHNID_PMBANK_v1 & 6-Gate Claw IK)."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from armature_core import arachnid_mocap as AM
from armature_core import cli
from armature_core.errors import GATE_BY_ID, GateArachnidMocap
from conftest import REPO, TOOLS, assert_gate, load_ok_payload


def _build_synthetic_spider_rig() -> tuple[dict, dict]:
    """Build a synthetic 8-leg spider rig + skinned mesh with realistic non-sequential leg names."""
    # Intentionally scramble rig names (leg_1..4 vs Z order) to exercise anatomical_leg_map
    specs: list[tuple[str, str | None, list[float]]] = [
        ("root", None, [0.0, 0.0, 0.0]),
        ("core_0", "root", [0.0, 0.22, 0.0]),
        ("spine_0", "core_0", [0.0, 0.02, 0.14]),
        ("spine_1", "spine_0", [0.0, 0.01, 0.12]),
        ("leg_0_l_0", "spine_1", [+0.06, -0.02, 0.08]),
        ("leg_0_r_0", "spine_1", [-0.06, -0.02, 0.08]),
    ]
    # Anatomical Z order front (+Z) -> rear (-Z) mapped to scrambled rig numbers
    z_by_prefix = {
        "leg_1_l": +0.36,
        "leg_4_l": +0.13,
        "leg_2_l": -0.11,
        "leg_3_l": -0.35,
        "leg_1_r": +0.36,
        "leg_4_r": +0.13,
        "leg_3_r": -0.11,
        "leg_2_r": -0.35,
    }
    root_z_by_prefix = {
        "leg_1_l": +0.14,
        "leg_4_l": +0.05,
        "leg_2_l": -0.05,
        "leg_3_l": -0.14,
        "leg_1_r": +0.14,
        "leg_4_r": +0.05,
        "leg_3_r": -0.05,
        "leg_2_r": -0.14,
    }
    for pf, tip_z in z_by_prefix.items():
        sgn = +1.0 if pf.endswith("_l") else -1.0
        rz = root_z_by_prefix[pf]
        dz = tip_z - rz
        # Coxa -> elevated knee (femur) -> tibia -> distal claw at y=0
        specs.append((f"{pf}_0", "core_0", [sgn * 0.10, -0.02, rz]))
        specs.append((f"{pf}_1", f"{pf}_0", [sgn * 0.16, +0.20, 0.35 * dz]))
        specs.append((f"{pf}_2", f"{pf}_1", [sgn * 0.14, -0.16, 0.35 * dz]))

    names: list[str] = []
    ni: dict[str, int] = {}
    parent_of: dict[int, int] = {}
    wb: list[np.ndarray] = []
    for idx, (nm, par, t_loc) in enumerate(specs):
        names.append(nm)
        ni[nm] = idx
        M = np.eye(4, dtype=np.float64)
        if par is None:
            M[:3, 3] = np.asarray(t_loc, dtype=np.float64)
        else:
            p_idx = ni[par]
            parent_of[idx] = p_idx
            M[:3, 3] = wb[p_idx][:3, 3] + np.asarray(t_loc, dtype=np.float64)
        wb.append(M)

    # Skinned claw tip vertices at y = 0.000 m for every leg's distal bone (_2)
    V_list: list[list[float]] = []
    J_list: list[list[int]] = []
    W_list: list[list[float]] = []
    for pf, tip_z in z_by_prefix.items():
        sgn = +1.0 if pf.endswith("_l") else -1.0
        j2 = ni[f"{pf}_2"]
        p2 = wb[j2][:3, 3]
        tip_x = sgn * 0.45
        for dx, dy, dz in ((0.0, 0.0, 0.0), (0.003, 0.002, 0.0), (-0.003, 0.002, 0.0), (0.0, float(p2[1]), 0.0)):
            V_list.append([tip_x + dx, dy, tip_z + dz])
            J_list.append([j2, 0, 0, 0])
            W_list.append([1.0, 0.0, 0.0, 0.0])

    rig_meta = {
        "joint_names": names,
        "joint_node_ids": list(range(len(names))),
        "parent_of": parent_of,
        "world_bind_matrices": wb,
    }
    geometry = {
        "V": np.asarray(V_list, dtype=np.float64),
        "J": np.asarray(J_list, dtype=np.int32),
        "W": np.asarray(W_list, dtype=np.float64),
    }
    return rig_meta, geometry


def _make_sample_pmbank() -> bytes:
    beta = np.array([0.62, 0.64, 0.61, 0.65, 0.63, 0.62, 0.64, 0.61], dtype=np.float64)
    phi = np.array([0.00, 0.45, 0.91, 0.36, 0.50, 0.95, 0.41, 0.86], dtype=np.float64)
    harm = np.zeros((28, 17), dtype=np.float64)
    harm[0, 1] = 0.005
    harm[2, 2] = 0.006
    harm[3, 1] = 0.015
    for li in range(8):
        harm[4 + li, 1] = 0.01
        harm[12 + li, 1] = 0.04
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


def _write_synthetic_overhead_spider_video(
    mp4_path: Path, cam_json_path: Path, *, n_frames: int = 44, fps: float = 16.0
) -> tuple[Path, Path]:
    """Render a clean synthetic overhead 8-leg dark spider walking over a light checkered floor."""
    W, H = 640, 480
    # Linear pixel <-> metric ground mapping: u = 320 + 250 * x_left, v = 240 - 250 * z_fwd
    # Recall Blender (bx, by) maps to glTF (x_left=bx, z_fwd=-by), so v = 240 + 250 * by
    floor_grid_2d = {
        "-1.0,-0.8": [320.0 - 250.0, 240.0 - 200.0],
        "1.0,-0.8": [320.0 + 250.0, 240.0 - 200.0],
        "1.0,0.8": [320.0 + 250.0, 240.0 + 200.0],
        "-1.0,0.8": [320.0 - 250.0, 240.0 + 200.0],
    }

    z_by_anat = {
        "L1": +0.34, "L2": +0.12, "L3": -0.10, "L4": -0.32,
        "R1": +0.34, "R2": +0.12, "R3": -0.10, "R4": -0.32,
    }
    prefix_map = {
        "L1": "leg_1_l", "L2": "leg_4_l", "L3": "leg_2_l", "L4": "leg_3_l",
        "R1": "leg_1_r", "R2": "leg_4_r", "R3": "leg_3_r", "R4": "leg_2_r",
    }

    bones_2d: dict[str, list[float]] = {"core_0": [320.0, 240.0, 0.0]}
    for anat, z_m in z_by_anat.items():
        pf = prefix_map[anat]
        sgn = -1.0 if anat.startswith("L") else +1.0
        # Remember: image x right = +u; left side of spider on screen is left (-u)
        u1 = 320.0 + sgn * 80.0
        u2 = 320.0 + sgn * 125.0
        v1 = 240.0 - z_m * 200.0
        v2 = 240.0 - z_m * 250.0
        bones_2d[f"{pf}_1"] = [u1, v1, 0.0]
        bones_2d[f"{pf}_2"] = [u2, v2, 0.0]

    cam_json_path.write_text(
        json.dumps({"views": {"spider_seed_top75": {"floor_grid_2d": floor_grid_2d, "bones_2d": bones_2d}}}),
        encoding="utf-8",
    )

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vw = cv2.VideoWriter(str(mp4_path), fourcc, fps, (W, H))
    period_f = 12.0
    for t in range(n_frames):
        # Light studio floor with scrolling grid dots for LK optical flow
        img = np.full((H, W, 3), 228, dtype=np.uint8)
        scroll_y = int((t * 6) % 48)
        for gy in range(scroll_y, H, 48):
            for gx in range(24, W, 48):
                cv2.rectangle(img, (gx - 3, gy - 3), (gx + 3, gy + 3), (185, 185, 185), -1)

        # Dark spider trunk (elongated vertical oval so PCA heading points up -v)
        cv2.ellipse(img, (320, 240), (34, 72), 0, 0, 360, (25, 25, 30), -1)
        # 8 clearly separated dark legs oscillating with alternating tetrapod phase
        for idx, anat in enumerate(AM.ANAT_LEG_ORDER):
            sgn = -1.0 if anat.startswith("L") else +1.0
            base_z = z_by_anat[anat]
            ph = 2.0 * math.pi * (t / period_f) + (math.pi if (idx % 2 == 1) else 0.0)
            sweep_v = 18.0 * math.cos(ph)
            p_root = (int(320 + sgn * 28), int(240 - base_z * 110.0))
            p_knee = (int(320 + sgn * 88), int(240 - base_z * 185.0 - 0.5 * sweep_v))
            p_tip = (int(320 + sgn * 145), int(240 - base_z * 245.0 - sweep_v))
            cv2.line(img, p_root, p_knee, (22, 22, 26), 11)
            cv2.line(img, p_knee, p_tip, (22, 22, 26), 8)
            cv2.circle(img, p_tip, 5, (20, 20, 24), -1)
        vw.write(img)
    vw.release()
    return mp4_path, cam_json_path


def test_arachnid_pmbank_codec_roundtrip_and_all_validation_gates(tmp_path: Path) -> None:
    assert GATE_BY_ID["ARACHNID_MOCAP"] is GateArachnidMocap
    raw = _make_sample_pmbank()
    assert len(raw) == AM.ARACHNID_PMBANK_BYTES == 1052

    unp = AM.unpack_arachnid_pmbank(raw)
    assert unp["harm"].shape == (28, 17)
    assert unp["beta"].shape == (8,)

    pm_path = tmp_path / "spider.pmbank"
    pm_path.write_bytes(raw)
    info_path = AM.inspect_arachnid_pmbank(pm_path)
    info_bytes = AM.inspect_arachnid_pmbank(raw)
    assert info_path["byte_len"] == 1052
    assert info_path["crc32_ok"] is True
    assert info_path["crc32_hex"] == info_bytes["crc32_hex"]
    assert set(info_path["per_leg_beta"]) == set(AM.ANAT_LEG_ORDER)

    # Gate clauses: bad magic, truncated, CRC mismatch, non-finite/out-of-range
    with pytest.raises(GateArachnidMocap) as exc_magic:
        AM.unpack_arachnid_pmbank(b"BADMAGIC" + b"\x00" * 1044)
    assert_gate(exc_magic, "ARACHNID_MOCAP", clause="arachnid_pmbank_magic")
    assert exc_magic.value.evidence["clause"] == "arachnid_pmbank_magic"

    with pytest.raises(GateArachnidMocap) as exc_trunc:
        AM.unpack_arachnid_pmbank(AM.ARACHNID_PMBANK_MAGIC + b"\x00" * 20)
    assert_gate(exc_trunc, "ARACHNID_MOCAP", clause="arachnid_pmbank_truncated")
    assert exc_trunc.value.evidence["clause"] == "arachnid_pmbank_truncated"

    with pytest.raises(GateArachnidMocap) as exc_miss:
        AM.inspect_arachnid_pmbank(tmp_path / "missing.pmbank")
    assert_gate(exc_miss, "ARACHNID_MOCAP", clause="arachnid_pmbank_truncated")
    assert exc_miss.value.evidence["clause"] == "arachnid_pmbank_truncated"

    flipped = bytearray(raw)
    flipped[50] ^= 0xFF
    with pytest.raises(GateArachnidMocap) as exc_crc:
        AM.unpack_arachnid_pmbank(bytes(flipped))
    assert_gate(exc_crc, "ARACHNID_MOCAP", clause="arachnid_pmbank_crc")
    assert exc_crc.value.evidence["clause"] == "arachnid_pmbank_crc"

    with pytest.raises(GateArachnidMocap) as exc_nf:
        AM.pack_arachnid_pmbank(
            L_span=float("nan"), T_stride=0.6, L_stride=0.4, v_fwd=0.5,
            swing_lift=0.05, ac_peak=0.5, beta=np.full(8, 0.6), phi=np.zeros(8), harm=np.zeros((28, 17)),
        )
    assert_gate(exc_nf, "ARACHNID_MOCAP", clause="arachnid_pmbank_non_finite")
    assert exc_nf.value.evidence["clause"] == "arachnid_pmbank_non_finite"

    bad_beta = AM.pack_arachnid_pmbank(
        L_span=0.9, T_stride=0.6, L_stride=0.4, v_fwd=0.5,
        swing_lift=0.05, ac_peak=0.5, beta=np.full(8, 1.2), phi=np.zeros(8), harm=np.zeros((28, 17)),
    )
    with pytest.raises(GateArachnidMocap) as exc_bb:
        AM.unpack_arachnid_pmbank(bad_beta)
    assert_gate(exc_bb, "ARACHNID_MOCAP", clause="arachnid_pmbank_non_finite")
    assert exc_bb.value.evidence["clause"] == "arachnid_pmbank_non_finite"


def test_anatomical_leg_map_sorts_by_side_and_z_and_refuses_wrong_count() -> None:
    claws = {
        "leg_3_l": {"tip_mesh_centroid": np.array([0.4, 0.0, -0.35])},
        "leg_1_l": {"tip_mesh_centroid": np.array([0.4, 0.0, +0.35])},
        "leg_2_l": {"tip_mesh_centroid": np.array([0.4, 0.0, -0.10])},
        "leg_4_l": {"tip_mesh_centroid": np.array([0.4, 0.0, +0.12])},
        "leg_2_r": {"tip_mesh_centroid": np.array([-0.4, 0.0, -0.35])},
        "leg_1_r": {"tip_mesh_centroid": np.array([-0.4, 0.0, +0.35])},
        "leg_3_r": {"tip_mesh_centroid": np.array([-0.4, 0.0, -0.10])},
        "leg_4_r": {"tip_mesh_centroid": np.array([-0.4, 0.0, +0.12])},
    }
    amap = AM.anatomical_leg_map(claws)
    assert amap == {
        "L1": "leg_1_l", "L2": "leg_4_l", "L3": "leg_2_l", "L4": "leg_3_l",
        "R1": "leg_1_r", "R2": "leg_4_r", "R3": "leg_3_r", "R4": "leg_2_r",
    }

    with pytest.raises(GateArachnidMocap) as exc_cnt:
        AM.anatomical_leg_map({"leg_1_l": claws["leg_1_l"]})
    assert_gate(exc_cnt, "ARACHNID_MOCAP", clause="arachnid_leg_count")
    assert exc_cnt.value.evidence["clause"] == "arachnid_leg_count"


def test_overhead_tracker_distiller_and_short_video_gate(tmp_path: Path) -> None:
    mp4, cam_json = _write_synthetic_overhead_spider_video(
        tmp_path / "spider_overhead.mp4", tmp_path / "cam.json", n_frames=48, fps=16.0
    )
    overlay = tmp_path / "overlay.mp4"
    track = AM.track_spider_overhead_video(mp4, cam_json, debug_overlay_mp4=overlay)
    assert track["frames"] == 48
    assert track["match_ratio"] >= 0.70
    assert overlay.is_file() and overlay.stat().st_size > 0

    dist = AM.distill_arachnid_pmbank(track, clip_name="spider_patrol")
    assert dist["byte_len"] == 1052
    assert dist["closed_seam_mm"] == 0.0
    assert dist["cycles_averaged"] >= 1

    # Short video refused by GateArachnidMocap
    short_mp4, cam2 = _write_synthetic_overhead_spider_video(
        tmp_path / "short.mp4", tmp_path / "cam2.json", n_frames=8, fps=16.0
    )
    with pytest.raises(GateArachnidMocap) as exc_short:
        AM.track_spider_overhead_video(short_mp4, cam2)
    assert_gate(exc_short, "ARACHNID_MOCAP", clause="arachnid_video_short")
    assert exc_short.value.evidence["clause"] == "arachnid_video_short"


def test_six_gate_radial_claw_ik_synthesis_and_negative_gate_refusals() -> None:
    rig_meta, geom = _build_synthetic_spider_rig()
    raw = _make_sample_pmbank()

    synth = AM.synthesize_arachnid_from_pmbank(
        raw,
        rig_meta,
        geom,
        clip_name="spider_boss_patrol",
        duration_s=2.4,
        fps=60.0,
        target_stride_m=0.20,
        target_cadence_hz=1.68,
        abdomen_threat_pitch_deg=6.0,
        enforce_gates=True,
    )
    d = synth["diagnostics"]
    assert d["pmbank_bytes"] == 1052, d
    assert d["max_stance_slip_mm"] < 0.01, d
    assert d["max_coxa_detach_mm"] < 0.1, d
    assert d["max_knee_angle_deg"] <= 155.0, d
    assert d["min_inter_leg_gap_mm"] >= 40.0, d
    assert d["min_adj_dz_mm"] >= 20.0, d
    assert d["min_planted_legs"] >= 3, d
    assert d["loop_seam_deg"] < 0.01, d
    assert d["ik_gates"]["passed"] is True, d["ik_gates"]
    assert d["ik_gates"]["gates_passed"] == 6, d["ik_gates"]

    # Verify each of the 6 gates fires GateArachnidMocap cleanly when violated
    for key, bad_val, expected_gate in (
        ("max_stance_slip_mm", 2.5, "stance_slip"),
        ("max_coxa_detach_mm", 9.0, "coxa_detach"),
        ("max_knee_angle_deg", 175.0, "knee_angle"),
        ("min_inter_leg_gap_mm", 10.0, "inter_leg_gap"),
        ("min_adj_dz_mm", -5.0, "adjacent_dz"),
        ("min_planted_legs", 1, "support_and_seam"),
        ("loop_seam_deg", 1.5, "support_and_seam"),
    ):
        bad_diag = dict(d, **{key: bad_val})
        with pytest.raises(GateArachnidMocap) as exc_g:
            AM.verify_arachnid_ik_gates(bad_diag)
        assert_gate(exc_g, "ARACHNID_MOCAP", clause="arachnid_ik_gate_failed")
        assert expected_gate in exc_g.value.evidence["failed_gates"]


def test_cli_arachnid_inspect_and_verify(tmp_path: Path, capsys) -> None:
    pm_file = tmp_path / "boss.pmbank"
    pm_file.write_bytes(_make_sample_pmbank())

    rc = cli.main(["arachnid", "inspect", str(pm_file)])
    out = capsys.readouterr().out
    assert rc == 0
    ok = load_ok_payload(out, "ARACHNID_OK")
    assert ok["byte_len"] == 1052

    rc_v = cli.main(["arachnid", "verify", str(pm_file), "--json"])
    assert rc_v == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["crc32_ok"] is True

    # Corrupted file exits 2 with ARACHNID_HALT
    bad_file = tmp_path / "corrupt.pmbank"
    bad_file.write_bytes(b"corrupt")
    rc_bad = cli.main(["arachnid", "verify", str(bad_file)])
    out_bad = capsys.readouterr().out
    assert rc_bad == 2
    assert "ARACHNID_HALT " in out_bad
    halt_bad = json.loads(out_bad.split("ARACHNID_HALT ", 1)[1])
    assert halt_bad["evidence"]["clause"] == "arachnid_pmbank_magic", halt_bad
    assert "magic" in halt_bad["message"].lower(), halt_bad

    # Real subprocess check
    proc = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "arachnid", "inspect", str(pm_file)],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert load_ok_payload(proc.stdout, "ARACHNID_OK")["byte_len"] == 1052
