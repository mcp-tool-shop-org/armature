"""Wave 12 Stage C (`health-amend-c`) regressions for `core-gates-cli`.

Covers all 10 approved findings:
- F-254e7d78: `armature canon` / `canon_gate.py` mutual exclusion, check missing-subject
  messaging, `known` subjects on `resolve`, `canon_gate.py subjects`, help descriptions,
  and `--roots`/`--census` accepted after subcommands.
- F-25791a90: `route_gates.verify` maps G1 profile names through `PROFILE_FAMILY` before
  checking `families_read`, and `_family_rules` includes `(known: ...)` in prose.
- F-43762cee: `canon spend --out` help accurately states directory preflight semantics and
  `canon._gate_out_dir` uses plain operator prose on existing files.
- F-6f8d1ebe: `check_donor_clip` and `gate_donor` refuse mismatched frame vs detection
  counts; `donor_gate.frame_paths` reports empty `.png` directory with non-PNG count.
- F-972887ac: `gate_saved_graph.py` help strips wave/finding tags, trims internal plumbing
  lectures across gates, renders `SAVED_ADMISSION_OK` body via `printable_halt_line`
  before printing the sentinel, and `gate_b_frames` records skipped non-numeric `.png`s.
- F-98a910a4: `measure_shot.py` upfront reference/weight validation before camera SIFT,
  refuses `--dinov2-weights` without `--reference`, parses `--lens-mm`/`--sensor-mm` into
  `MEASURE_SHOT_HALT`, distinguishes `missing_decoy_reference` and frame flag names, and
  prints full 64-char SHA-256 + unpinned note in `measure_weights.py`.
- F-a0edfd4a: `armature_index.py` resolves `ARMATURE_RECORD_INDEX` / `../record-index`,
  serves `--help` without `record_index`, emits `ARMATURE_INDEX_HALT` (`record_index_unavailable`)
  when `record_index` is absent, and documents exit codes and env vars.
- F-a22c91e0: `gates.resolve_generator` lists known G1 profiles and explains family `'wan'`,
  `armature spec check --asset` runs `shotspec.resolve_asset`, and `armature check` prints
  PyPI package hints for `cv2` and `PIL`.
- F-eef74149: `HALT_EPILOG` on `armature` and gate subcommands, `verify --hosted-tier`
  emits `VERIFY_HALT` (`unknown_hosted_tier`), `_normalise_allow` rejects unknown or
  non-EXCLUDED keys (`invalid_allow_argument`), and `route_gates` refusal messages include
  CLI flag spellings.
- F-fdde8a23: `armature gates --gate NOPE --json` emits valid JSON at exit 2, and `--json`
  is supported on `where`, `canon resolve|coverage|check|spend`, `verify`, `spec check`,
  and `donor check` while preserving default `*_OK` output when omitted.
"""

import hashlib
import io
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from conftest import REPO, TOOLS, load_ok_payload
import canon_gate as CG
import gate_b_frames as GBF
import gate_saved_graph as GSG
import measure_shot as MS
from armature_core import (
    canon as C,
    canon_census,
    cli,
    donor_gate as DG,
    gates as G,
    lift_solve as LS,
    measure_weights as MW,
    pngio,
    rig_gates as RIG,
    route_gates as RG,
    shotdiag as SD,
)
from armature_core.errors import (
    ArmatureError,
    G1GeneratorLegality,
    GateBBatching,
    GateCanon,
    GateDDeterminism,
    GatePRestPose,
    MeasureWeightGate,
)
from armature_core.shotdiag import ShotDiagError


def _clean_api_graph():
    return {
        "10": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"},
        },
        "49": {
            "class_type": "EmptyHunyuanLatentVideo",
            "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1},
        },
        "3": {
            "class_type": "KSampler",
            "inputs": {"seed": 42, "control_after_generate": "fixed"},
        },
    }


COVERED_PROMPT = (
    "a wire figure with a featureless head in an empty studio, even lighting"
)


def _write_canon_fixture(tmp_path):
    src_probe = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "fixtures",
        "canon",
        "probe.surfaces.json",
    )
    roots = tmp_path / "canon_roots"
    roots.mkdir(parents=True, exist_ok=True)
    surfaces_file = roots / "hero.surfaces.json"
    surfaces_file.write_text(
        open(src_probe, encoding="utf-8").read(), encoding="utf-8"
    )
    census_file = tmp_path / "census.json"
    census_doc = {
        "HERO": {"surfaces": "hero.surfaces.json"},
        "GHOST": {"surfaces": None, "reason": "identity-only placeholder"},
    }
    census_file.write_text(json.dumps(census_doc), encoding="utf-8")
    return str(roots), str(census_file), str(surfaces_file)


# ---------------------------------------------------------------------------
# F-254e7d78: canon CLI & canon_gate.py usability fixes
# ---------------------------------------------------------------------------


def test_canon_check_conflicts_omitted_known_subjects_and_subparser_flags(
    tmp_path, capsys
):
    roots, census_path, surfaces_path = _write_canon_fixture(tmp_path)

    # (1) Conflicting --subject + --canon refused on both `armature canon check` and `canon_gate.py`
    rc = cli.main(
        [
            "canon",
            "check",
            "--subject",
            "NO_SUCH",
            "--canon",
            surfaces_path,
            "--prompt",
            "navy wool coat",
        ]
    )
    assert rc == 2
    out = capsys.readouterr().out
    halt = json.loads(out.split("CANON_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "subject_and_canon_both_set"

    with pytest.raises(GateCanon) as cg_both:
        CG.main(
            [
                "check",
                "--subject",
                "NO_SUCH",
                "--canon",
                surfaces_path,
                "--prompt",
                "navy wool coat",
            ]
        )
    assert cg_both.value.evidence["clause"] == "subject_and_canon_both_set"

    # (2) Omitting both --subject and --canon mentions --subject (with known) and --canon, not 'a spend'
    rc = cli.main(["canon", "check", "--census", census_path, "--prompt", "hello"])
    assert rc == 2
    out = capsys.readouterr().out
    halt = json.loads(out.split("CANON_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "missing_subject"
    assert halt["evidence"]["known"] == ["GHOST", "HERO"]
    assert "--canon" in halt["message"]
    assert "a spend" not in halt["message"]

    with pytest.raises(GateCanon) as cg_missing:
        CG.main(["check", "--census", census_path, "--prompt", "hello"])
    assert cg_missing.value.evidence["clause"] == "missing_subject"
    assert cg_missing.value.evidence["known"] == ["GHOST", "HERO"]
    assert "--canon" in str(cg_missing.value)
    assert "a spend" not in str(cg_missing.value)

    # (3) Unknown subject on `resolve` carries `known` in message and evidence; `canon_gate.py subjects` works
    rc = cli.main(
        ["canon", "resolve", "--subject", "NOPE", "--census", census_path]
    )
    assert rc == 2
    out = capsys.readouterr().out
    halt = json.loads(out.split("CANON_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "unknown_subject"
    assert halt["evidence"]["known"] == ["GHOST", "HERO"]
    assert "HERO" in halt["message"]

    with pytest.raises(GateCanon) as cg_unk:
        CG.main(["resolve", "--subject", "NOPE", "--census", census_path])
    assert cg_unk.value.evidence["clause"] == "unknown_subject"
    assert cg_unk.value.evidence["known"] == ["GHOST", "HERO"]

    assert CG.main(["subjects", "--census", census_path, "--json"]) == 0
    subj_rows = json.loads(capsys.readouterr().out)
    assert [r["subject"] for r in subj_rows] == ["GHOST", "HERO"]

    assert CG.main(["subjects", "--census", census_path]) == 0
    subj_txt = capsys.readouterr().out
    ok = load_ok_payload(subj_txt, "CANON_GATE_OK")
    assert ok["cmd"] == "subjects"

    # (4) --roots and --census work AFTER the subcommand, and help text describes --subject/--prompt
    assert (
        cli.main(
            [
                "canon",
                "resolve",
                "--subject",
                "HERO",
                "--roots",
                roots,
                "--census",
                census_path,
            ]
        )
        == 0
    )
    res_ok = load_ok_payload(capsys.readouterr().out, "CANON_OK")
    assert res_ok["verdict"] == "RESOLVED"

    assert (
        CG.main(
            [
                "resolve",
                "--subject",
                "HERO",
                "--roots",
                roots,
                "--census",
                census_path,
            ]
        )
        == 0
    )
    capsys.readouterr()

    with pytest.raises(SystemExit) as help_exit:
        cli.main(["canon", "check", "--help"])
    assert help_exit.value.code == 0
    help_txt = " ".join(capsys.readouterr().out.split())
    assert "mutually exclusive with --canon" in help_txt
    assert "prompt text to check" in help_txt
    assert "_SUB_ROOTS" not in help_txt


# ---------------------------------------------------------------------------
# F-25791a90: route_gates.verify maps G1 profile names via PROFILE_FAMILY
# ---------------------------------------------------------------------------


def test_verify_maps_g1_profile_family_and_family_rules_lists_known(tmp_path, capsys):
    g = _clean_api_graph()
    ev = RG.verify(g, family="wan-vace")
    assert ev["generator_family"]["declared"] == "wan-vace"
    assert ev["generator_family"]["resolved"] == "wan"
    assert "clause" not in ev

    g_path = tmp_path / "clean_graph.json"
    g_path.write_text(json.dumps(g), encoding="utf-8")
    assert cli.main(["verify", str(g_path), "--family", "wan-vace"]) == 0
    ver_ok = load_ok_payload(capsys.readouterr().out, "VERIFY_OK")
    assert ver_ok["family"] == "wan-vace"

    with pytest.raises(RG.RouteGate) as unk_fam:
        RG._family_rules("no-such-family")
    assert unk_fam.value.evidence["clause"] == "unknown_generator_family"
    assert "wan-vace" in str(unk_fam.value)


# ---------------------------------------------------------------------------
# F-43762cee: canon spend --out help & plain operator refusal on existing file
# ---------------------------------------------------------------------------


def test_canon_spend_out_help_and_plain_file_refusal(tmp_path, capsys):
    f = tmp_path / "receipt.json"
    f.write_text("{}", encoding="utf-8")
    with pytest.raises(GateCanon) as exc:
        C.gate_write("PERFORMER", "a prompt", no_canon=True, out_dir=str(f))
    assert exc.value.evidence["clause"] == "out_dir_is_not_a_directory"
    msg = str(exc.value)
    assert "exists and is a file, not a spend directory" in msg
    assert "NotADirectoryError" not in msg
    assert "ArmatureError" not in msg

    for fn, argv in (
        (cli.main, ["canon", "spend", "--help"]),
        (CG.main, ["spend", "--help"]),
    ):
        with pytest.raises(SystemExit) as h_exc:
            fn(argv)
        assert h_exc.value.code == 0
        htxt = capsys.readouterr().out
        assert "writes nothing to disk" in htxt


# ---------------------------------------------------------------------------
# F-6f8d1ebe: donor frame/detection count reconciliation & 0-PNG message
# ---------------------------------------------------------------------------


def test_donor_frame_detection_count_mismatch_and_zero_png_refusal(tmp_path, capsys):
    frames_dir = tmp_path / "frames4"
    frames_dir.mkdir()
    for i in range(4):
        arr = np.full((6, 6, 3), i * 30, dtype=np.uint8)
        Image.fromarray(arr).save(frames_dir / f"{i:05d}.png")

    one_row = [
        {
            "frame": 0,
            "fired": True,
            "image": [(0.5, 0.5)] * len(LS.POSE_LANDMARKS),
        }
    ]
    det_json = tmp_path / "det1.json"
    det_json.write_text(json.dumps(one_row), encoding="utf-8")

    with pytest.raises(DG.DonorGate) as chk_exc:
        DG.check_donor_clip(str(frames_dir), str(det_json))
    assert chk_exc.value.evidence["clause"] == "unreadable_gate_input"
    assert chk_exc.value.evidence["n_frames"] == 4
    assert chk_exc.value.evidence["n_detection_rows"] == 1

    rc = cli.main(
        ["donor", "check", "--frames", str(frames_dir), "--detection", str(det_json)]
    )
    assert rc == 2
    halt = json.loads(capsys.readouterr().out.split("DONOR_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "unreadable_gate_input"

    motion4 = DG.mean_consecutive_frame_difference(DG.frame_paths(str(frames_dir)))
    framing1 = DG.ankle_framing(one_row)
    with pytest.raises(DG.DonorGate) as gd_exc:
        DG.gate_donor(motion4, framing1)
    assert gd_exc.value.evidence["clause"] == "unreadable_gate_input"
    assert gd_exc.value.evidence["motion_n_frames"] == 4
    assert gd_exc.value.evidence["framing_n_frames_considered"] == 1

    jpg_dir = tmp_path / "only_jpgs"
    jpg_dir.mkdir()
    (jpg_dir / "00000.jpg").write_bytes(b"fake")
    (jpg_dir / "00001.jpg").write_bytes(b"fake")
    with pytest.raises(DG.DonorGate) as empty_exc:
        DG.frame_paths(str(jpg_dir))
    assert empty_exc.value.evidence["clause"] == "empty_frames"
    assert empty_exc.value.evidence["n_not_png"] == 2
    assert str(jpg_dir) in str(empty_exc.value)
    assert "2 non-.png entries" in str(empty_exc.value)


# ---------------------------------------------------------------------------
# F-972887ac: stranger-readability, cp1252 SAVED_ADMISSION_OK, Gate B skipped PNGs
# ---------------------------------------------------------------------------


def test_saved_graph_help_clean_refusal_prose_cp1252_and_gate_b_skipped(
    tmp_path, monkeypatch, capsys
):
    with pytest.raises(SystemExit) as gsg_help:
        GSG.main(["--help"])
    assert gsg_help.value.code == 0
    help_out = capsys.readouterr().out
    assert "F-e5e57a59" not in help_out
    assert "F-2da88c51" not in help_out
    assert "wave 35" not in help_out
    assert "wave 14" not in help_out

    seeds_file = tmp_path / "seeds.json"
    seeds_file.write_text("[42]", encoding="utf-8")
    with pytest.raises(GSG.SavedAdmission) as miss_graph:
        GSG.main(
            [
                "--saved",
                str(tmp_path / "missing_saved.json"),
                "--api",
                str(tmp_path / "missing_api.json"),
                "--seeds",
                str(seeds_file),
                "--experiment",
                "E09",
                "--stage",
                "B2",
                "--out",
                str(tmp_path / "adm.json"),
            ]
        )
    assert miss_graph.value.evidence["clause"] == "graph_file_missing"
    assert "FileNotFoundError" not in str(miss_graph.value)

    with pytest.raises(GateCanon) as bad_row:
        canon_census.gate_census_table({"HERO": "hero.json"})
    assert bad_row.value.evidence["clause"] == "row_is_not_a_mapping"
    assert "AttributeError" not in str(bad_row.value)

    with pytest.raises(GatePRestPose) as bad_num:
        RIG._require_numeric("bbox_diagonal", "bad", GatePRestPose, {"gate": "P", "andon": "GatePRestPose", "clause": "bbox_diagonal_is_degenerate"})
    assert "TypeError" not in str(bad_num.value)

    with pytest.raises(GateDDeterminism) as bad_diag:
        RIG.gate_d_determinism({"bones": {}, "weights": {}}, {"bones": {}, "weights": {}}, 0.0)
    assert bad_diag.value.evidence["clause"] == "bbox_diagonal_is_degenerate"
    assert "Gate P clauses on this page" not in str(bad_diag.value)

    # `printable_halt_line` keeps non-cp1252 characters from crashing cp1252 streams
    raw_bytes = io.BytesIO()
    cp1252_stream = io.TextIOWrapper(raw_bytes, encoding="cp1252", errors="strict")
    from armature_core.parts import printable_halt_line

    safe_line = printable_halt_line(
        json.dumps({"path": "out_\u2603.json"}, indent=2, ensure_ascii=False),
        stream=cp1252_stream,
    )
    cp1252_stream.write(safe_line)
    cp1252_stream.flush()
    assert "\\u2603" in safe_line

    # `gate_b_frames`: skipped non-numeric PNGs recorded in `empty_frames` and `GateBBatching`
    unnumbered = tmp_path / "comfy_raw"
    unnumbered.mkdir()
    Image.fromarray(np.zeros((4, 4, 3), dtype=np.uint8)).save(
        unnumbered / "ComfyUI_00001_.png"
    )
    with pytest.raises(ArmatureError) as gbf_empty:
        GBF.frame_paths(str(unnumbered))
    assert gbf_empty.value.evidence["clause"] == "empty_frames"
    assert gbf_empty.value.evidence["skipped_non_numeric_png_count"] == 1
    assert gbf_empty.value.evidence["skipped_non_numeric_png_examples"] == [
        "ComfyUI_00001_.png"
    ]

    sticks = tmp_path / "sticks2"
    batch = tmp_path / "batch1"
    sticks.mkdir()
    batch.mkdir()
    for idx in range(2):
        Image.fromarray(np.zeros((4, 4, 3), dtype=np.uint8)).save(
            sticks / f"{idx:05d}.png"
        )
    Image.fromarray(np.zeros((4, 4, 3), dtype=np.uint8)).save(batch / "00000.png")
    Image.fromarray(np.zeros((4, 4, 3), dtype=np.uint8)).save(
        batch / "ComfyUI_00001_.png"
    )
    with pytest.raises(GateBBatching) as gbf_cnt:
        GBF.main(
            [
                "--sticks",
                str(sticks),
                "--batchprobe",
                str(batch),
                "--out",
                str(tmp_path / "gb_out.json"),
            ]
        )
    assert gbf_cnt.value.evidence["clause"] == "batch_image_count_disagrees"
    assert gbf_cnt.value.evidence["batchprobe_skipped_non_numeric_png_count"] == 1
    assert gbf_cnt.value.evidence["batchprobe_skipped_non_numeric_png_examples"] == [
        "ComfyUI_00001_.png"
    ]


# ---------------------------------------------------------------------------
# F-98a910a4: measure_shot upfront checks, lens-mm halt, decoy clause, full sha256
# ---------------------------------------------------------------------------


def test_measure_shot_upfront_checks_intrinsics_halt_decoy_clause_and_full_digest(
    tmp_path, monkeypatch
):
    frames_dir = tmp_path / "frames"
    masks_dir = tmp_path / "masks"
    frames_dir.mkdir()
    masks_dir.mkdir()
    rgb = np.zeros((16, 16, 3), dtype=np.uint8)
    mask_rgb = np.full((16, 16, 3), 255, dtype=np.uint8)
    for i in range(2):
        pngio.write_png(str(frames_dir / f"{i:05d}.png"), rgb)
        pngio.write_png(str(masks_dir / f"{i:05d}.png"), mask_rgb)

    rgba_subj = np.zeros((16, 16, 4), dtype=np.uint8)
    rgba_subj[2:14, 2:14] = (200, 40, 40, 255)
    subj_png = tmp_path / "subj.png"
    pngio.write_png(str(subj_png), rgba_subj)

    # (1) Upfront validation: missing --decoy-reference or missing weights halts BEFORE SIFT camera pass
    sift_calls = []
    monkeypatch.setattr(
        SD,
        "measure_camera_from_frames",
        lambda *a, **k: sift_calls.append(1),
    )

    with pytest.raises(ShotDiagError) as decoy_miss:
        MS.main(
            [
                "--frames",
                str(frames_dir),
                "--static",
                "--masks",
                str(masks_dir),
                "--reference",
                str(subj_png),
                "--decoy-reference",
                str(tmp_path / "no_decoy.png"),
                "--out",
                str(tmp_path / "out.json"),
            ]
        )
    assert decoy_miss.value.evidence["clause"] == "missing_decoy_reference"
    assert decoy_miss.value.evidence["flag"] == "--decoy-reference"
    assert "--decoy-reference" in str(decoy_miss.value)
    assert sift_calls == []

    # (2) --dinov2-weights without --reference is refused; bad --lens-mm emits MEASURE_SHOT_HALT JSON
    with pytest.raises(ShotDiagError) as weights_alone:
        MS.main(
            [
                "--frames",
                str(frames_dir),
                "--static",
                "--dinov2-weights",
                str(tmp_path / "model.safetensors"),
                "--out",
                str(tmp_path / "out.json"),
            ]
        )
    assert weights_alone.value.evidence["clause"] == "missing_subject_reference"
    assert sift_calls == []

    proc = subprocess.run(
        [
            sys.executable,
            os.path.join(TOOLS, "measure_shot.py"),
            "--frames",
            str(frames_dir),
            "--static",
            "--lens-mm",
            "abc",
            "--out",
            str(tmp_path / "out.json"),
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=dict(os.environ, PYTHONPATH=TOOLS),
        timeout=120,
    )
    assert proc.returncode == 2
    halt_lines = [
        ln for ln in proc.stdout.splitlines() if ln.startswith("MEASURE_SHOT_HALT ")
    ]
    assert len(halt_lines) == 1, proc.stdout + proc.stderr
    rec = json.loads(halt_lines[0][len("MEASURE_SHOT_HALT ") :])
    assert rec["evidence"]["clause"] == "invalid_camera_intrinsics"
    assert rec["evidence"]["flag"] == "--lens-mm"

    # (3) `load_numbered_rgb_frames` names `--masks` when `--masks` fails
    with pytest.raises(ShotDiagError) as mask_miss:
        MS.main(
            [
                "--frames",
                str(frames_dir),
                "--static",
                "--masks",
                str(tmp_path / "no_masks"),
                "--out",
                str(tmp_path / "out.json"),
            ]
        )
    assert mask_miss.value.evidence["clause"] == "empty_frames"
    assert mask_miss.value.evidence["flag"] == "--masks"
    assert "--masks" in str(mask_miss.value)

    # (4) Full 64-char digest and explicit `sha256: None` note on unpinned ALLOWED checkpoint
    weights_file = tmp_path / "model.safetensors"
    raw = b"dinov2-local-test-bytes"
    weights_file.write_bytes(raw)
    full_sha = hashlib.sha256(raw).hexdigest()
    with pytest.raises(MeasureWeightGate) as mw_exc:
        MW.gate_measurement_weight(
            str(weights_file),
            repo_id=SD.DINOV2_REPO_ID,
            revision=SD.DINOV2_REVISION,
        )
    assert mw_exc.value.evidence["clause"] == "weight_hash_unverified"
    assert full_sha in str(mw_exc.value)
    assert "sha256: None" in str(mw_exc.value)
    assert SD.DINOV2_REPO_ID in str(mw_exc.value)


# ---------------------------------------------------------------------------
# F-a0edfd4a: armature_index.py standalone --help & structured HALT without record_index
# ---------------------------------------------------------------------------


def test_armature_index_help_and_halt_when_record_index_unavailable(tmp_path):
    # Subprocess with isolated PYTHONPATH (only tools/) and ARMATURE_RECORD_INDEX pointing to empty dir,
    # plus a blocked `record_index` finder via a sitecustomize shim in tmp_path so even if the sibling
    # repo exists on disk, the missing-dependency path is exercised deterministically.
    shim_dir = tmp_path / "block_ri"
    shim_dir.mkdir()
    (shim_dir / "sitecustomize.py").write_text(
        "import importlib.abc, sys\n"
        "class _BlockRecordIndex(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname == 'record_index' or fullname.startswith('record_index.'):\n"
        "            raise ModuleNotFoundError(\"No module named 'record_index'\")\n"
        "        return None\n"
        "sys.meta_path.insert(0, _BlockRecordIndex())\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(shim_dir), TOOLS])
    env["ARMATURE_RECORD_INDEX"] = str(tmp_path / "no_record_index_here")

    help_proc = subprocess.run(
        [sys.executable, os.path.join(TOOLS, "armature_index.py"), "--help"],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=env,
        timeout=120,
    )
    assert help_proc.returncode == 0, help_proc.stdout + help_proc.stderr
    assert "ARMATURE_INDEX_DB" in help_proc.stdout
    assert "ARMATURE_RECORD_INDEX" in help_proc.stdout
    assert "4 on an index or certificate refusal" in " ".join(
        help_proc.stdout.split()
    )

    halt_proc = subprocess.run(
        [sys.executable, os.path.join(TOOLS, "armature_index.py"), "health"],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=env,
        timeout=120,
    )
    assert halt_proc.returncode == 2, halt_proc.stdout + halt_proc.stderr
    assert "Traceback" not in halt_proc.stderr
    lines = [
        ln
        for ln in halt_proc.stdout.splitlines()
        if ln.startswith("ARMATURE_INDEX_HALT ")
    ]
    assert len(lines) == 1, halt_proc.stdout
    payload = json.loads(lines[0][len("ARMATURE_INDEX_HALT ") :])
    assert payload["evidence"]["clause"] == "record_index_unavailable"
    assert "ARMATURE_RECORD_INDEX" in payload["message"]
    assert "<repo>/../record-index" in payload["message"]


# ---------------------------------------------------------------------------
# F-a22c91e0: resolve_generator('wan') clarity, spec check --asset, check PyPI hints
# ---------------------------------------------------------------------------


def test_resolve_generator_wan_spec_check_asset_and_check_pypi_hints(
    tmp_path, monkeypatch, capsys
):
    with pytest.raises(G1GeneratorLegality) as g1_exc:
        G.resolve_generator("wan")
    assert g1_exc.value.evidence["clause"] == "unknown_generator_profile"
    assert "wan-vace" in str(g1_exc.value)
    assert "Gate L generator family name" in str(g1_exc.value)

    glb_file = tmp_path / "dummy.glb"
    glb_bytes = b"glTF-dummy-bytes"
    glb_file.write_bytes(glb_bytes)
    glb_sha = hashlib.sha256(glb_bytes).hexdigest()

    spec_unpinned = tmp_path / "shot_unpinned.json"
    spec_doc = {
        "spec_version": 1,
        "name": "probe_shot",
        "generator": "wan-vace",
        "asset": {"path": str(glb_file)},
        "resolution": {"width": 512, "height": 768},
        "frames": {"count": 33, "fps": 16},
        "channels": ["depth", "mask"],
    }
    spec_unpinned.write_text(json.dumps(spec_doc), encoding="utf-8")

    # Without --asset, spec check succeeds; with --asset, unpinned sha256 halts cleanly
    assert cli.main(["spec", "check", str(spec_unpinned)]) == 0
    load_ok_payload(capsys.readouterr().out, "SPEC_OK")

    assert cli.main(["spec", "check", str(spec_unpinned), "--asset"]) == 2
    spec_halt = json.loads(capsys.readouterr().out.split("SPEC_HALT ", 1)[1])
    assert spec_halt["evidence"]["clause"] == "asset_sha256_absent"

    spec_pinned = tmp_path / "shot_pinned.json"
    spec_doc["asset"]["sha256"] = glb_sha
    spec_pinned.write_text(json.dumps(spec_doc), encoding="utf-8")
    assert cli.main(["spec", "check", str(spec_pinned), "--asset"]) == 0
    pinned_ok = load_ok_payload(capsys.readouterr().out, "SPEC_OK")
    assert pinned_ok["asset_checked"] is True
    assert pinned_ok["asset_sha256"] == glb_sha

    # `armature check` human output prints PyPI hints for cv2 and PIL while keeping status intact
    real_probe = cli._probe

    def _fake_probe(name):
        if name == "aapose":
            return {
                "module": "aapose",
                "status": "needs-cv2/matplotlib",
                "error": None,
                "message": None,
                "missing_root": None,
            }
        if name == "donor_gate":
            return {
                "module": "donor_gate",
                "status": "needs-PIL",
                "error": None,
                "message": None,
                "missing_root": None,
            }
        return real_probe(name)

    monkeypatch.setattr(cli, "_probe", _fake_probe)
    assert cli.main(["check"]) == 1
    chk_out = capsys.readouterr().out
    assert "opencv-python-headless" in chk_out
    assert "Pillow" in chk_out


# ---------------------------------------------------------------------------
# F-eef74149: HALT_EPILOG, verify --hosted-tier halt, --allow validation, CLI flags in prose
# ---------------------------------------------------------------------------


def test_cli_halt_epilog_hosted_tier_halt_allow_validation_and_flag_prose(
    tmp_path, capsys
):
    for argv in (
        ["--help"],
        ["verify", "--help"],
        ["canon", "--help"],
        ["spec", "--help"],
        ["donor", "--help"],
        ["check", "--help"],
        ["review", "--help"],
        ["wan22", "--help"],
        ["multimorph-mocap", "--help"],
        ["arachnid", "--help"],
    ):
        with pytest.raises(SystemExit) as h_exc:
            cli.main(argv)
        assert h_exc.value.code == 0
        out = capsys.readouterr().out
        assert "Halt contract:" in out, argv

    with pytest.raises(SystemExit):
        cli.main(["verify", "--help"])
    ver_help = " ".join(capsys.readouterr().out.split())
    assert "lightx2v" in ver_help
    assert "component, creditor, source, text" in ver_help

    g_path = tmp_path / "g.json"
    g_path.write_text(json.dumps(_clean_api_graph()), encoding="utf-8")

    # --hosted-tier bogus emits VERIFY_HALT (clause: unknown_hosted_tier) on stdout
    rc = cli.main(["verify", str(g_path), "--hosted-tier", "bogus"])
    assert rc == 2
    captured = capsys.readouterr()
    halt = json.loads(captured.out.split("VERIFY_HALT ", 1)[1])
    assert halt["evidence"]["clause"] == "unknown_hosted_tier"

    # Misspelled / non-EXCLUDED --allow refuses with invalid_allow_argument; BANNED keeps conditional_allow_on_a_banned_row
    rc_bad_allow = cli.main(["verify", str(g_path), "--allow", "lightx2v_typo"])
    assert rc_bad_allow == 2
    allow_halt = json.loads(capsys.readouterr().out.split("VERIFY_HALT ", 1)[1])
    assert allow_halt["evidence"]["clause"] == "invalid_allow_argument"
    assert allow_halt["evidence"]["invalid_keys"] == ["lightx2v_typo"]
    assert "lightx2v" in allow_halt["evidence"]["valid_excluded"]

    with pytest.raises(RG.RouteGate) as banned_allow:
        RG.verify(_clean_api_graph(), allow=("causvid",))
    assert (
        banned_allow.value.evidence["clause"] == "conditional_allow_on_a_banned_row"
    )

    # CLI flag spellings appear alongside Python kwargs in route_gates refusal messages
    no_seed_graph = {
        "10": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": "wan2.1_t2v_14b_bf16.safetensors"},
        },
        "49": {
            "class_type": "EmptyHunyuanLatentVideo",
            "inputs": {"width": 832, "height": 480, "length": 81, "batch_size": 1},
        },
    }
    with pytest.raises(RG.RouteGate) as ns_exc:
        RG.verify(no_seed_graph)
    assert "--carries-no-sampler" in str(ns_exc.value)
    assert "carries_no_sampler=True" in str(ns_exc.value)


# ---------------------------------------------------------------------------
# F-fdde8a23: --json consistency across gates, where, canon, verify, spec, donor
# ---------------------------------------------------------------------------


def test_cli_json_flags_emit_single_parseable_json_documents(tmp_path, capsys):
    # (1) `armature gates --gate NOPE --json` emits valid JSON at exit 2; plain text kept without --json
    assert cli.main(["gates", "--gate", "NO_SUCH_GATE", "--json"]) == 2
    err_doc = json.loads(capsys.readouterr().out)
    assert err_doc["error"] == "unknown_gate"
    assert err_doc["gate"] == "NO_SUCH_GATE"
    assert "ROUTE" in err_doc["known"]

    assert cli.main(["gates", "--gate", "NO_SUCH_GATE"]) == 2
    assert "unknown gate" in capsys.readouterr().out

    # (2) `where --json`, `canon resolve|coverage|check|spend --json`, `verify --json`,
    #     `spec check --json`, and `donor check --json` all parse cleanly under `json.loads`
    assert cli.main(["where", "--json"]) == 0
    where_doc = json.loads(capsys.readouterr().out)
    assert where_doc["repo"] == cli.REPO

    roots, census_path, surfaces_path = _write_canon_fixture(tmp_path)
    assert (
        cli.main(
            [
                "canon",
                "resolve",
                "--subject",
                "HERO",
                "--roots",
                roots,
                "--census",
                census_path,
                "--json",
            ]
        )
        == 0
    )
    res_doc = json.loads(capsys.readouterr().out)
    assert res_doc["verdict"] == "RESOLVED"

    assert (
        cli.main(
            [
                "canon",
                "resolve",
                "--subject",
                "GHOST",
                "--census",
                census_path,
                "--json",
            ]
        )
        == 0
    )
    ghost_doc = json.loads(capsys.readouterr().out)
    assert ghost_doc["verdict"] == "IDENTITY_ONLY"

    assert cli.main(["canon", "coverage", "--canon", surfaces_path, "--json"]) == 0
    cov_doc = json.loads(capsys.readouterr().out)
    assert "ratified" in cov_doc

    assert (
        cli.main(
            [
                "canon",
                "check",
                "--canon",
                surfaces_path,
                "--prompt",
                COVERED_PROMPT,
                "--json",
            ]
        )
        == 0
    )
    chk_doc = json.loads(capsys.readouterr().out)
    assert chk_doc["verdict"] == "COVERED"

    assert (
        cli.main(
            [
                "canon",
                "spend",
                "--subject",
                "GHOST",
                "--no-canon",
                "--census",
                census_path,
                "--prompt",
                "anything",
                "--json",
            ]
        )
        == 0
    )
    spend_doc = json.loads(capsys.readouterr().out)
    assert spend_doc["verdict"] == "UNGATED"

    g_path = tmp_path / "clean.json"
    g_path.write_text(json.dumps(_clean_api_graph()), encoding="utf-8")
    assert cli.main(["verify", str(g_path), "--json"]) == 0
    ver_doc = json.loads(capsys.readouterr().out)
    assert ver_doc["receipt"] == "verify"

    spec_path = tmp_path / "spec.json"
    spec_path.write_text(
        json.dumps(
            {
                "spec_version": 1,
                "name": "json_shot",
                "generator": "wan-vace",
                "asset": {"path": "assets/hero.glb"},
                "resolution": {"width": 512, "height": 768},
                "frames": {"count": 33, "fps": 16},
                "channels": ["depth", "mask"],
            }
        ),
        encoding="utf-8",
    )
    assert cli.main(["spec", "check", str(spec_path), "--json"]) == 0
    spec_doc = json.loads(capsys.readouterr().out)
    assert spec_doc["name"] == "json_shot"

    frames_dir = tmp_path / "donor_frames"
    frames_dir.mkdir()
    rows = []
    for i in range(4):
        Image.fromarray(np.full((6, 6, 3), i * 30, dtype=np.uint8)).save(
            frames_dir / f"{i:05d}.png"
        )
        rows.append(
            {
                "frame": i,
                "fired": True,
                "image": [(0.5, 0.5)] * len(LS.POSE_LANDMARKS),
            }
        )
    det_path = tmp_path / "donor_det.json"
    det_path.write_text(json.dumps(rows), encoding="utf-8")
    assert (
        cli.main(
            [
                "donor",
                "check",
                "--frames",
                str(frames_dir),
                "--detection",
                str(det_path),
                "--json",
            ]
        )
        == 0
    )
    donor_doc = json.loads(capsys.readouterr().out)
    assert donor_doc["gate"] == "DONOR"
