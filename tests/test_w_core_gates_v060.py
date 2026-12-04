"""Wave 18 (`v0.6.0`) tests for `core-gates-cli` (`F-4d6e8b62`, `F-eeb81702`, `F-58aa8f98`, `F-bead7c33`)."""

import ast
import hashlib
import json
import os

import cv2
import numpy as np
import pytest

from conftest import TOOLS, load_ok_payload

from armature_core import cli
from armature_core import gates as G
from armature_core import measure_weights as MW
from armature_core import pngio
from armature_core import route_gates as RG
from armature_core import shotdiag as SD
from armature_core import shotspec as SS
from armature_core.measure_weights import MeasureWeightGate
from armature_core.shotdiag import ShotDiagError
import encode_control as EC
import measure_shot as MS


def _parse_halt(output, prefix):
    marker = f"{prefix}_HALT "
    halts = [ln for ln in output.splitlines() if ln.startswith(marker)]
    assert len(halts) == 1, output
    return json.loads(
        halts[0][len(marker):],
        parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
    )


def _cli_help(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


def _write_textured_static_shot(root, *, n_frames=3, width=160, height=120, include_mask=True):
    rng = np.random.default_rng(2026)
    base = np.full((height, width, 3), 120, dtype=np.uint8)
    for _ in range(90):
        cx = int(rng.integers(8, width - 8))
        cy = int(rng.integers(8, height - 8))
        rad = int(rng.integers(3, 8))
        col = tuple(int(c) for c in rng.integers(25, 235, size=3))
        cv2.circle(base, (cx, cy), rad, col, thickness=-1, lineType=cv2.LINE_AA)

    frames_dir = root / "frames"
    masks_dir = root / "masks"
    frames_dir.mkdir(parents=True, exist_ok=True)
    if include_mask:
        masks_dir.mkdir(parents=True, exist_ok=True)

    mask = np.zeros((height, width, 3), dtype=np.uint8)
    mask[30:90, 50:110] = 255
    for idx in range(n_frames):
        frame = base.copy()
        frame[36:84, 56:104] = (200, 70 + idx * 10, 60)
        pngio.write_png(str(frames_dir / f"{idx:05d}.png"), frame)
        if include_mask:
            pngio.write_png(str(masks_dir / f"{idx:05d}.png"), mask)
    return frames_dir, (masks_dir if include_mask else None)


def _write_rgba_tile(path, rgb):
    arr = np.zeros((64, 64, 4), dtype=np.uint8)
    arr[12:52, 12:52, :3] = np.asarray(rgb, dtype=np.uint8)
    arr[12:52, 12:52, 3] = 255
    pngio.write_png(str(path), arr)


def _minimal_graph(*, lora_name=None):
    graph = {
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
    if lora_name is not None:
        graph["11"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"lora_name": lora_name, "strength_model": 0.6},
        }
    return graph


# ---------------------------------------------------------------------------
# Help wrapping invariant (F-c36abe5c parity across new v0.6.0 subcommands)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["weights", "--help"],
        ["weights", "check", "--help"],
        ["weights", "list", "--help"],
        ["shot", "--help"],
        ["shot", "measure", "--help"],
        ["routes", "--help"],
        ["routes", "check-weight", "--help"],
        ["routes", "profiles", "--help"],
        ["routes", "rulings", "--help"],
        ["routes", "attribution", "--help"],
        ["spec", "schema", "--help"],
    ],
)
def test_v060_cli_help_halt_contract_wraps_at_78_cols(argv, capsys):
    out = _cli_help(argv, capsys)
    halt_idx = out.index("Halt contract:")
    halt_lines = out[halt_idx:].strip("\n").splitlines()
    assert len(halt_lines) >= 2, (argv, halt_lines)
    assert all(len(ln) <= 78 for ln in halt_lines), (argv, halt_lines)


# ---------------------------------------------------------------------------
# F-4d6e8b62: `armature weights check` and `armature weights list`
# ---------------------------------------------------------------------------


def test_weights_check_and_list_cli(tmp_path, monkeypatch, capsys):
    # 0. No bypass flags anywhere under `weights`.
    assert "--allow" not in _cli_help(["weights", "check", "--help"], capsys)

    # 1. Missing file / zero-byte file / banned stem / unpinned shipped weight -> exit 2 MEASURE_WEIGHT_HALT.
    assert cli.main(["weights", "check", str(tmp_path / "missing.safetensors")]) == 2
    assert _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"] == "weight_path_not_a_file"

    empty_file = tmp_path / "empty.safetensors"
    empty_file.write_bytes(b"")
    assert cli.main(["weights", "check", str(empty_file)]) == 2
    assert _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"] == "weight_file_empty"

    banned_stem = tmp_path / "monst3r_demo.safetensors"
    banned_stem.write_bytes(b"monst3r-bytes")
    assert cli.main(["weights", "check", str(banned_stem)]) == 2
    assert _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"] == "weight_banned"

    unpinned = tmp_path / "model.safetensors"
    unpinned.write_bytes(b"unpinned-dinov2-demo")
    assert (
        cli.main([
            "weights", "check", str(unpinned),
            "--repo-id", "facebook/dinov2-base",
            "--revision", "f9e44c81",
        ])
        == 2
    )
    assert _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"] == "weight_hash_unverified"

    # 2. Synthetic ALLOWED + CONDITIONAL rows to test passing `--json`, `--ruling`, and failure modes.
    allowed_bytes = b"synthetic-allowed-measurement-weight"
    cond_bytes = b"synthetic-conditional-measurement-weight"
    allowed_path = tmp_path / "allowed" / "model.safetensors"
    allowed_path.parent.mkdir()
    allowed_path.write_bytes(allowed_bytes)
    cond_path = tmp_path / "cond" / "custom_cond.safetensors"
    cond_path.parent.mkdir()
    cond_path.write_bytes(cond_bytes)

    synth_table = (
        {
            "repo_id": "example-org/allowed-w",
            "revision": "rev-allowed",
            "filename": "model.safetensors",
            "sha256": hashlib.sha256(allowed_bytes).hexdigest(),
            "verdict": "ALLOWED",
            "licence": "Apache-2.0",
            "fetched": "2026-11-11",
            "source": "https://example.invalid/allowed",
        },
        {
            "repo_id": "example-org/cond-w",
            "revision": "rev-cond",
            "filename": "custom_cond.safetensors",
            "sha256": hashlib.sha256(cond_bytes).hexdigest(),
            "verdict": "CONDITIONAL",
            "licence": "Custom-A",
            "fetched": "2026-11-11",
            "source": "https://example.invalid/cond",
        },
    )
    monkeypatch.setattr(MW, "MEASUREMENT_WEIGHTS", synth_table)

    # Pure JSON stdout on `--json`, MEASURE_WEIGHT_OK on human mode.
    assert (
        cli.main([
            "weights", "check", str(allowed_path),
            "--repo-id", "example-org/allowed-w",
            "--revision", "rev-allowed",
            "--json",
        ])
        == 0
    )
    doc_allowed = json.loads(capsys.readouterr().out)
    assert doc_allowed["verdict"] == "ALLOWED"
    assert doc_allowed["gate"] == "MEASURE_WEIGHT"

    assert (
        cli.main([
            "weights", "check", str(allowed_path),
            "--repo-id", "example-org/allowed-w",
            "--revision", "rev-allowed",
        ])
        == 0
    )
    ok_allowed = load_ok_payload(capsys.readouterr().out, "MEASURE_WEIGHT_OK")
    assert ok_allowed["cmd"] == "check"
    assert ok_allowed["verdict"] == "ALLOWED"

    # CONDITIONAL without ruling -> weight_conditional_unaccepted; malformed ruling -> invalid_conditional_ruling.
    assert cli.main(["weights", "check", str(cond_path)]) == 2
    assert (
        _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"]
        == "weight_conditional_unaccepted"
    )

    for bad_ruling in ("{not-json", '["wrong"]', '{"by":"release-signoff"}', '{"by":"x","date":"2026-11-15","scope":"example-org/cond-w","licence_clause":"MIT","nan":NaN}'):
        assert (
            cli.main([
                "weights", "check", str(cond_path),
                "--ruling", bad_ruling,
            ])
            == 2
        )
        assert (
            _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"]
            == "invalid_conditional_ruling"
        )

    bad_scope = json.dumps({
        "by": "release-signoff",
        "date": "2026-11-15",
        "scope": "other/repo",
        "licence_clause": "Custom-A section 2",
    })
    assert cli.main(["weights", "check", str(cond_path), "--ruling", bad_scope]) == 2
    assert (
        _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"]
        == "ruling_out_of_scope"
    )

    good_ruling = json.dumps({
        "by": "release-signoff",
        "date": "2026-11-15",
        "scope": "example-org/cond-w",
        "licence_clause": "Custom-A section 2",
    })
    assert (
        cli.main(["weights", "check", str(cond_path), "--ruling", good_ruling, "--json"])
        == 0
    )
    doc_cond = json.loads(capsys.readouterr().out)
    assert doc_cond["verdict"] == "CONDITIONAL"
    assert doc_cond["ruling"]["scope"] == "example-org/cond-w"

    # 3. `armature weights list` in JSON, human (<=80 cols), past-advisory, and bad `--as-of`.
    monkeypatch.undo()
    assert cli.main(["weights", "list", "--as-of", "2026-11-15", "--json"]) == 0
    cat_in = json.loads(capsys.readouterr().out)
    assert len(cat_in["weights"]) == len(MW.MEASUREMENT_WEIGHTS)
    assert len(cat_in["distinctive_banned_stems"]) == len(MW.DISTINCTIVE_BANNED_STEMS)
    assert cat_in["advisory_days"] == 90
    assert all(row["past_advisory_days"] is False for row in cat_in["weights"])
    assert all(row["licence_advisory_after"] == "2027-02-09" for row in cat_in["weights"])

    assert cli.main(["weights", "list", "--as-of", "2027-03-01", "--json"]) == 0
    cat_past = json.loads(capsys.readouterr().out)
    assert all(row["past_advisory_days"] is True for row in cat_past["weights"])
    assert all(row["past_advisory_days"] is True for row in cat_past["distinctive_banned_stems"])

    assert cli.main(["weights", "list", "--as-of", "2027-03-01"]) == 0
    list_out = capsys.readouterr().out
    ok_list = load_ok_payload(list_out, "MEASURE_WEIGHT_OK")
    assert ok_list["cmd"] == "list"
    assert ok_list["n_weights"] == len(MW.MEASUREMENT_WEIGHTS)
    body_lines = [ln for ln in list_out.splitlines() if not ln.startswith("MEASURE_WEIGHT_OK ")]
    assert all(len(ln) <= 80 for ln in body_lines), [ln for ln in body_lines if len(ln) > 80]
    assert "PAST_ADVISORY" in list_out

    for bad_date in ("not-a-date", "2026-13-40", "1999-12-31"):
        assert cli.main(["weights", "list", "--as-of", bad_date]) == 2
        assert (
            _parse_halt(capsys.readouterr().out, "MEASURE_WEIGHT")["evidence"]["clause"]
            == "invalid_as_of_date"
        )


# ---------------------------------------------------------------------------
# F-eeb81702: `armature shot measure` and `tools/measure_shot.py --weight-ruling`
# ---------------------------------------------------------------------------


def test_shotdiag_has_zero_non_armature_core_imports():
    """Verify tools/armature_core/shotdiag.py imports nothing from tools/*.py outside armature_core."""
    shotdiag_path = os.path.join(TOOLS, "armature_core", "shotdiag.py")
    tree = ast.parse(open(shotdiag_path, encoding="utf-8").read())
    top_tools = {
        fn[:-3] for fn in os.listdir(TOOLS) if fn.endswith(".py")
    }
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    leaks = sorted(imported & top_tools)
    assert leaks == [], f"shotdiag imports non-package tools: {leaks}"


def test_armature_shot_measure_and_measure_shot_weight_ruling(tmp_path, monkeypatch, capsys):
    frames_dir, masks_dir = _write_textured_static_shot(tmp_path / "scene")
    floor_dir, _ = _write_textured_static_shot(tmp_path / "floor")
    out_json = tmp_path / "shot.json"

    # 1. Clean `armature shot measure --static` with masks & floor-frames; preserves NO THRESHOLD.
    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--masks", str(masks_dir),
            "--floor-frames", str(floor_dir),
            "--static",
            "--lens-mm", "35",
            "--sensor-mm", "36",
            "--label", "v060-static",
            "--out", str(out_json),
        ])
        == 0
    )
    ok = load_ok_payload(capsys.readouterr().out, "MEASURE_SHOT_OK")
    assert ok["summary"]["followed"] == SD.FOLLOWED_NO_THRESHOLD
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["label"] == "v060-static"
    assert saved["camera"]["gt_source"] == "static"
    assert saved["camera"]["followed"] == SD.FOLLOWED_NO_THRESHOLD
    assert "instrument_floor" in saved["camera"]
    assert saved["python_executable"]
    assert "numpy" in saved["libraries"]

    # 2. Overwrite refused without `--overwrite` (`output_already_exists`), allowed with `--overwrite`.
    sentinel = out_json.read_text(encoding="utf-8")
    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--static",
            "--out", str(out_json),
        ])
        == 2
    )
    assert _parse_halt(capsys.readouterr().out, "MEASURE_SHOT")["evidence"]["clause"] == "output_already_exists"
    assert out_json.read_text(encoding="utf-8") == sentinel

    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--static",
            "--out", str(out_json),
            "--overwrite",
            "--json",
        ])
        == 0
    )
    pure_doc = json.loads(capsys.readouterr().out)
    assert pure_doc["camera"]["followed"] == SD.FOLLOWED_NO_THRESHOLD
    assert pure_doc["out"] == os.path.abspath(str(out_json))

    # 3. CLI halt cases: missing camera GT, directory --out, missing dinov2 weights, malformed --weight-ruling.
    assert cli.main(["shot", "measure", "--frames", str(frames_dir), "--out", str(tmp_path / "no_cam.json")]) == 2
    assert _parse_halt(capsys.readouterr().out, "MEASURE_SHOT")["evidence"]["clause"] == "no_ground_truth_camera"

    out_dir = tmp_path / "existing_dir"
    out_dir.mkdir()
    assert cli.main(["shot", "measure", "--frames", str(frames_dir), "--static", "--out", str(out_dir)]) == 2
    assert _parse_halt(capsys.readouterr().out, "MEASURE_SHOT")["evidence"]["clause"] == "out_path_is_a_directory"

    subj_ref = tmp_path / "subj.png"
    decoy_ref = tmp_path / "decoy.png"
    _write_rgba_tile(subj_ref, (200, 60, 60))
    _write_rgba_tile(decoy_ref, (60, 200, 60))

    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--masks", str(masks_dir),
            "--static",
            "--reference", str(subj_ref),
            "--decoy-reference", str(decoy_ref),
            "--out", str(tmp_path / "no_weights.json"),
        ])
        == 2
    )
    assert _parse_halt(capsys.readouterr().out, "MEASURE_SHOT")["evidence"]["clause"] == "weights_not_present"

    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--masks", str(masks_dir),
            "--static",
            "--reference", str(subj_ref),
            "--decoy-reference", str(decoy_ref),
            "--weight-ruling", "{bad-json",
            "--out", str(tmp_path / "bad_ruling.json"),
        ])
        == 2
    )
    assert _parse_halt(capsys.readouterr().out, "MEASURE_SHOT")["evidence"]["clause"] == "invalid_conditional_ruling"

    # 4. Forward `--weight-ruling` in both `armature shot measure` and `tools/measure_shot.py`.
    seen_rulings = []

    def _fake_embedder(weights_path, *, ruling=None):
        seen_rulings.append((weights_path, ruling))
        return lambda _rgb224: {
            "cls": np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64),
            "patches": np.tile(np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64), (256, 1)),
        }

    monkeypatch.setattr(SD, "load_dinov2_vitb14_embedder", _fake_embedder)
    fake_weights = tmp_path / "dinov2.safetensors"
    fake_weights.write_bytes(b"fake-checkpoint")
    ruling_payload = {
        "by": "release-signoff",
        "date": "2026-11-15",
        "scope": "facebook/dinov2-base",
        "licence_clause": "Apache-2.0",
    }
    ruling_str = json.dumps(ruling_payload)

    shot_id_out = tmp_path / "shot_id.json"
    assert (
        cli.main([
            "shot", "measure",
            "--frames", str(frames_dir),
            "--masks", str(masks_dir),
            "--static",
            "--reference", str(subj_ref),
            "--decoy-reference", str(decoy_ref),
            "--decoy-label", "alt-hero",
            "--dinov2-weights", str(fake_weights),
            "--weight-ruling", ruling_str,
            "--out", str(shot_id_out),
        ])
        == 0
    )
    ok_id = load_ok_payload(capsys.readouterr().out, "MEASURE_SHOT_OK")
    assert "identity_fired_frames" in ok_id["summary"]
    doc_id = json.loads(shot_id_out.read_text(encoding="utf-8"))
    assert doc_id["identity"]["decoy_label"] == "alt-hero"

    ms_out = tmp_path / "ms_id.json"
    assert (
        MS.main([
            "--frames", str(frames_dir),
            "--masks", str(masks_dir),
            "--static",
            "--reference", str(subj_ref),
            "--decoy-reference", str(decoy_ref),
            "--decoy-label", "alt-hero",
            "--dinov2-weights", str(fake_weights),
            "--weight-ruling", ruling_str,
            "--out", str(ms_out),
        ])
        == 0
    )
    load_ok_payload(capsys.readouterr().out, "MEASURE_SHOT_OK")
    ms_doc = json.loads(ms_out.read_text(encoding="utf-8"))
    ec_prov = EC.runtime_provenance()
    for lib_k in ec_prov["libraries"]:
        assert lib_k in ms_doc["libraries"]
    assert seen_rulings == [
        (str(fake_weights), ruling_payload),
        (str(fake_weights), ruling_payload),
    ]

    with pytest.raises(MeasureWeightGate) as ms_ruling_exc:
        MS.main([
            "--frames", str(frames_dir),
            "--static",
            "--weight-ruling", '{"by": ""}',
            "--out", str(tmp_path / "ms_bad_ruling.json"),
        ])
    assert ms_ruling_exc.value.evidence["clause"] == "invalid_conditional_ruling"


# ---------------------------------------------------------------------------
# F-58aa8f98: `armature routes ...` and `armature verify --attribution-file`
# ---------------------------------------------------------------------------


def test_routes_subcommands_and_verify_attribution_file(tmp_path, capsys):
    # 1. `armature routes check-weight` (banned + class, conditional, unclassified gated family, <=80 cols).
    assert (
        cli.main([
            "routes", "check-weight", "causvid_1_3b.safetensors",
            "--class", "DWPreprocessor",
            "--json",
        ])
        == 0
    )
    cw_banned = json.loads(capsys.readouterr().out)
    assert cw_banned["verdict"] == "BANNED"
    assert cw_banned["rulings"] and cw_banned["class_rulings"]
    assert cw_banned["licence_advisory_after"]

    assert cli.main(["routes", "check-weight", "da3_unlisted_variant.safetensors", "--json"]) == 0
    cw_unclass = json.loads(capsys.readouterr().out)
    assert cw_unclass["verdict"] == "UNCLASSIFIED_GATED_FAMILY"
    assert cw_unclass["unclassified_gated_families"] == ["da3"]

    assert cli.main(["routes", "check-weight", "technically_color.safetensors"]) == 0
    cw_human = capsys.readouterr().out
    assert load_ok_payload(cw_human, "ROUTE_OK")["verdict"] == "CONDITIONAL"
    cw_lines = [ln for ln in cw_human.splitlines() if not ln.startswith("ROUTE_OK ")]
    assert all(len(ln) <= 80 for ln in cw_lines), [ln for ln in cw_lines if len(ln) > 80]

    # 2. `armature routes profiles`
    assert cli.main(["routes", "profiles", "--json"]) == 0
    prof_doc = json.loads(capsys.readouterr().out)
    assert len(prof_doc["generator_profiles"]) == len(G.GENERATOR_PROFILES)
    assert set(prof_doc["generator_rules"]) == set(RG.GENERATOR_RULES)
    assert set(prof_doc["hosted_tier_rules"]) == set(RG.HOSTED_TIER_RULES)

    assert cli.main(["routes", "profiles"]) == 0
    prof_human = capsys.readouterr().out
    assert load_ok_payload(prof_human, "ROUTE_OK")["cmd"] == "profiles"
    prof_lines = [ln for ln in prof_human.splitlines() if not ln.startswith("ROUTE_OK ")]
    assert all(len(ln) <= 80 for ln in prof_lines), [ln for ln in prof_lines if len(ln) > 80]

    # 3. `armature routes rulings` (default, `--advisory-only`, `--as-of`, bad `--as-of`).
    assert cli.main(["routes", "rulings", "--json"]) == 0
    rul_all = json.loads(capsys.readouterr().out)
    assert len(rul_all["ruled_components"]) == len(RG.RULED_COMPONENTS)
    assert len(rul_all["gated_weight_families"]) == len(RG.GATED_WEIGHT_FAMILIES)

    assert cli.main(["routes", "rulings", "--advisory-only", "--as-of", "2026-10-01", "--json"]) == 0
    rul_early = json.loads(capsys.readouterr().out)
    assert rul_early["ruled_components"] == []

    assert cli.main(["routes", "rulings", "--advisory-only", "--as-of", "2026-12-04", "--json"]) == 0
    rul_mid = json.loads(capsys.readouterr().out)
    assert len(rul_mid["ruled_components"]) > 0
    assert all(r["past_advisory_days"] is True for r in rul_mid["ruled_components"])

    assert cli.main(["routes", "rulings", "--advisory-only", "--as-of", "2027-03-01", "--json"]) == 0
    rul_late = json.loads(capsys.readouterr().out)
    assert len(rul_late["ruled_components"]) == len(RG.RULED_COMPONENTS)

    assert cli.main(["routes", "rulings"]) == 0
    rul_human = capsys.readouterr().out
    assert load_ok_payload(rul_human, "ROUTE_OK")["cmd"] == "rulings"
    rul_lines = [ln for ln in rul_human.splitlines() if not ln.startswith("ROUTE_OK ")]
    assert all(len(ln) <= 80 for ln in rul_lines), [ln for ln in rul_lines if len(ln) > 80]

    assert cli.main(["routes", "rulings", "--as-of", "bad-date"]) == 2
    assert _parse_halt(capsys.readouterr().out, "ROUTE")["evidence"]["clause"] == "invalid_as_of_date"

    # 4. `armature routes attribution <graph>` + `armature verify --attribution-file <path>`.
    cond_graph = tmp_path / "cond_graph.json"
    cond_graph.write_text(
        json.dumps(_minimal_graph(lora_name="technically_color.safetensors")),
        encoding="utf-8",
    )
    clean_graph = tmp_path / "clean_graph.json"
    clean_graph.write_text(json.dumps(_minimal_graph()), encoding="utf-8")

    # Verify rejects the CONDITIONAL graph when attribution is omitted.
    assert cli.main(["verify", str(cond_graph)]) == 2
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "uncredited_conditional_component"

    assert cli.main(["routes", "attribution", str(clean_graph), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert cli.main(["routes", "attribution", str(cond_graph), "--json"]) == 0
    attr_list = json.loads(capsys.readouterr().out)
    assert attr_list == [RG.attribution_entry_for("technically_color")]

    assert cli.main(["routes", "attribution", str(cond_graph)]) == 0
    attr_human = capsys.readouterr().out
    assert load_ok_payload(attr_human, "ROUTE_OK")["conditional_keys"] == ["technically_color"]
    attr_lines = [ln for ln in attr_human.splitlines() if not ln.startswith("ROUTE_OK ")]
    assert all(len(ln) <= 80 for ln in attr_lines), [ln for ln in attr_lines if len(ln) > 80]

    attr_list_file = tmp_path / "attr_list.json"
    attr_list_file.write_text(json.dumps(attr_list), encoding="utf-8")
    assert cli.main(["verify", str(cond_graph), "--attribution-file", str(attr_list_file)]) == 0
    verify_ok = load_ok_payload(capsys.readouterr().out, "VERIFY_OK")
    assert verify_ok["frame_legality_verdict"] == "PROVEN"

    attr_obj_file = tmp_path / "attr_obj.json"
    attr_obj_file.write_text(json.dumps(attr_list[0]), encoding="utf-8")
    assert cli.main(["verify", str(cond_graph), "--attribution-file", str(attr_obj_file), "--json"]) == 0
    verify_doc = json.loads(capsys.readouterr().out)
    assert verify_doc["components_conditional_credited"] == 1

    # Mutual exclusion and unreadable / malformed --attribution-file refuse at exit 2.
    assert (
        cli.main([
            "verify", str(cond_graph),
            "--attribution", json.dumps(attr_list),
            "--attribution-file", str(attr_list_file),
        ])
        == 2
    )
    assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "unreadable_attribution"

    for bad_path, content in (
        (tmp_path / "missing_attr.json", None),
        (tmp_path / "corrupt_attr.json", "{bad"),
        (tmp_path / "scalar_attr.json", "42"),
        (tmp_path / "nan_attr.json", '{"component": "technically_color", "x": NaN}'),
    ):
        if content is not None:
            bad_path.write_text(content, encoding="utf-8")
        assert cli.main(["verify", str(cond_graph), "--attribution-file", str(bad_path)]) == 2
        assert _parse_halt(capsys.readouterr().out, "VERIFY")["evidence"]["clause"] == "unreadable_attribution"


# ---------------------------------------------------------------------------
# F-bead7c33: `armature spec check` full summary & `armature spec schema`
# ---------------------------------------------------------------------------


def test_spec_check_full_summary_and_spec_schema(tmp_path, capsys):
    asset = tmp_path / "char.glb"
    asset.write_bytes(b"glb-bytes")
    spec_file = tmp_path / "shot.json"
    spec_file.write_text(
        json.dumps({
            "spec_version": 1,
            "name": "v060-shot",
            "generator": "wan-vace",
            "asset": {"path": str(asset)},
            "resolution": {"width": 512, "height": 768},
            "frames": {"count": 33, "fps": 16},
            "channels": ["depth", "mask"],
            "camera": {"type": "static"},
            "render": {"engine": "CYCLES"},
            "subject": {"animation": "static"},
            "_note": "keep-passthrough",
        }),
        encoding="utf-8",
    )

    assert cli.main(["spec", "check", str(spec_file), "--show-normalised", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["camera_type"] == "static"
    assert doc["channels"] == ["depth", "mask"]
    assert doc["render_engine"] == "CYCLES"
    assert doc["animation"] == "static"
    assert doc["passthrough_keys"] == {"spec": ["_note"]}
    assert "normalised" in doc
    assert not any(k.startswith("_") for k in doc["normalised"])

    assert cli.main(["spec", "check", str(spec_file)]) == 0
    ok_check = load_ok_payload(capsys.readouterr().out, "SPEC_OK")
    assert ok_check["camera_type"] == "static"
    assert ok_check["channels"] == ["depth", "mask"]
    assert ok_check["render_engine"] == "CYCLES"
    assert ok_check["animation"] == "static"
    assert ok_check["passthrough_keys"] == {"spec": ["_note"]}

    assert cli.main(["spec", "schema", "--json"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert set(schema["spec_keys"]) == set(SS.SPEC_KEYS)
    assert schema["known_channels"] == list(SS.KNOWN_CHANNELS)
    assert schema["known_camera_types"] == list(SS.KNOWN_CAMERA_TYPES)
    assert schema["known_engines"] == list(SS.KNOWN_ENGINES)
    assert schema["animation_modes"] == list(SS.ANIMATION_MODES)
    assert schema["defaults"] == SS.DEFAULTS

    assert cli.main(["spec", "schema"]) == 0
    schema_human = capsys.readouterr().out
    ok_schema = load_ok_payload(schema_human, "SPEC_OK")
    assert ok_schema["cmd"] == "schema"
    schema_lines = [ln for ln in schema_human.splitlines() if not ln.startswith("SPEC_OK ")]
    assert all(len(ln) <= 80 for ln in schema_lines), [ln for ln in schema_lines if len(ln) > 80]
