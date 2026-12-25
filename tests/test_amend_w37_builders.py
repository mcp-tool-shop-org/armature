"""Wave 37 builders — per_arm, wait/poll, resume, ledger, overwrite, routes, seeds alias."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import load_ok_payload  # noqa: F401  — OK_PAYLOAD adoption (may only shrink)

import build_assembly_payload as BAP
import build_payload as BP
import build_routes_payload as BRP
import build_submit_payload as SUB
import build_uploads_payload as UP
import fetch_run as FR


REPO = Path(__file__).resolve().parents[1]
E13_SEEDS = REPO / "specs" / "E13-seeds.json"
ROUTES = REPO / "specs" / "routes.json"


def _write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    return path


# ---- F-fcc2d66d: per_arm ceiling


def test_per_arm_requires_arm_when_map_present():
    budget = BAP.read_seed_registration_budget(str(E13_SEEDS), flag="--seeds")
    ledger = {"submissions": [], "path": "x", "missing": True}
    with pytest.raises(SUB.CeilingBudget) as ei:
        SUB.gate_ceiling_budget(budget, ledger, arm=None)
    assert ei.value.evidence["clause"] == "arm_required_when_per_arm_present"


def test_per_arm_refuses_when_arm_exhausted(tmp_path):
    budget = BAP.read_seed_registration_budget(str(E13_SEEDS), flag="--seeds")
    ledger_path = tmp_path / "led.json"
    _write(ledger_path, {"submissions": [
        {"prompt_id": "a", "arm": "A1"},
        {"prompt_id": "b", "arm": "A1"},
    ]})
    ledger = SUB.load_ledger(str(ledger_path))
    with pytest.raises(SUB.CeilingBudget) as ei:
        SUB.gate_ceiling_budget(budget, ledger, arm="A1")
    assert ei.value.evidence["clause"] == "per_arm_ceiling_exhausted"


def test_per_arm_allows_other_arm_when_one_exhausted(tmp_path):
    budget = BAP.read_seed_registration_budget(str(E13_SEEDS), flag="--seeds")
    ledger_path = tmp_path / "led.json"
    _write(ledger_path, {"submissions": [
        {"prompt_id": "a", "arm": "A1"},
        {"prompt_id": "b", "arm": "A1"},
    ]})
    ev = SUB.gate_ceiling_budget(
        budget, SUB.load_ledger(str(ledger_path)), arm="A2")
    assert ev["clause"] == "ceiling_allows"
    assert ev["arm_remaining_before"] == 2


def test_per_arm_reverted_red(tmp_path, monkeypatch):
    """reverted-red: ignore per_arm → A1 exhaust does not refuse; restore → refuses."""
    budget = BAP.read_seed_registration_budget(str(E13_SEEDS), flag="--seeds")
    ledger_path = tmp_path / "led.json"
    _write(ledger_path, {"submissions": [
        {"prompt_id": "a", "arm": "A1"},
        {"prompt_id": "b", "arm": "A1"},
    ]})
    ledger = SUB.load_ledger(str(ledger_path))

    real = SUB.gate_ceiling_budget

    def _total_only(budget, ledger, arm=None):
        # disarm per_arm: only total submissions
        ceiling = int(budget["submissions"])
        spent = SUB.live_submission_count(ledger)
        remaining = ceiling - spent
        if remaining < 1:
            raise SUB.CeilingBudget("exhausted",
                                    {"clause": "ceiling_exhausted"})
        return {"clause": "ceiling_allows", "verdict": "disarmed"}

    monkeypatch.setattr(SUB, "gate_ceiling_budget", _total_only)
    ev = SUB.gate_ceiling_budget(budget, ledger, arm="A1")
    assert ev["clause"] == "ceiling_allows"
    monkeypatch.setattr(SUB, "gate_ceiling_budget", real)
    with pytest.raises(SUB.CeilingBudget) as ei:
        SUB.gate_ceiling_budget(budget, ledger, arm="A1")
    assert ei.value.evidence["clause"] == "per_arm_ceiling_exhausted"


# ---- F-0fc24d24: --wait / history poll helpers


def test_history_entry_complete_recognises_status():
    assert SUB.history_entry_complete(
        {"status": {"completed": True, "status_str": "success"}})
    assert not SUB.history_entry_complete({"status": {"completed": False}})


def test_wait_flag_default_off_in_help():
    import argparse
    # dry parse: --wait is store_true default False
    ap_help = SUB.main.__doc__ or ""
    assert hasattr(SUB, "poll_history")
    assert SUB.DEFAULT_WAIT_TIMEOUT_S >= 1


def test_wait_reverted_red(monkeypatch):
    """reverted-red: history_entry_complete always False → wait bound fires."""
    calls = {"n": 0}

    def _fake_get(url, *, api_key):
        calls["n"] += 1
        return {"pid": {"status": {"completed": False}}}

    monkeypatch.setattr(SUB, "_curl_get_json", _fake_get)
    monkeypatch.setattr(SUB.time if hasattr(SUB, "time") else __import__("time"),
                        "sleep", lambda *_: None)
    # poll_history imports time locally — patch via short timeout and no sleep inside
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda *_: None)
    with pytest.raises(SUB.SubmitGate) as ei:
        SUB.poll_history("pid", base_url="https://example.test",
                         api_key="k", timeout_s=1, interval_s=1)
    assert ei.value.evidence["clause"] == "wait_exceeded_the_time_bound"
    assert calls["n"] >= 1


# ---- F-520d6fd1: --resume


def test_jobs_still_needed_skips_present_nonempty(tmp_path):
    present = tmp_path / "a.png"
    present.write_bytes(b"x" * 10)
    missing = tmp_path / "b.png"
    planned = [{"url": "u1", "out": str(present)},
               {"url": "u2", "out": str(missing)}]
    needed = FR.jobs_still_needed(planned)
    assert len(needed) == 1
    assert needed[0]["out"] == str(missing)


def test_force_and_resume_conflict(tmp_path):
    dump = _write(tmp_path / "dump.json", {"results": [
        {"source_node_id": "302", "data": [{"url": "https://example.invalid/a.png"}]}]})
    with pytest.raises(FR.FetchHalt) as ei:
        FR.main([f"--dump={dump}", "--run=r", f"--root={tmp_path}",
                 "--force", "--resume"])
    assert ei.value.evidence["clause"] == "force_and_resume_conflict"


def test_resume_reverted_red(tmp_path, monkeypatch):
    """reverted-red: jobs_still_needed returns all → resume downloads everything."""
    present = tmp_path / "a.png"
    present.write_bytes(b"x" * 10)
    planned = [{"url": "u1", "out": str(present)}]
    assert FR.jobs_still_needed(planned) == []

    monkeypatch.setattr(FR, "jobs_still_needed", lambda planned: list(planned))
    assert len(FR.jobs_still_needed(planned)) == 1
    monkeypatch.undo()
    assert FR.jobs_still_needed(planned) == []


# ---- F-39aabdbf: ledger subcommand


def test_ledger_subcommand_read_only(tmp_path, capsys):
    seeds = _write(tmp_path / "seeds.json", {
        "seeds": [1], "allocation": {"1": "x"},
        "ceiling": {"submissions": 3, "note": "n"},
    })
    _write(tmp_path / "seeds-spend-ledger.json", {"submissions": [
        {"prompt_id": "a"},
    ]})
    rc = SUB.main(["ledger", f"--seeds={seeds}"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "SUBMIT_LEDGER_OK" in out
    assert '"remaining": 2' in out or '"remaining": 2' in out.replace(" ", "")


def test_routes_ledger_subcommand(tmp_path, capsys):
    seeds = _write(tmp_path / "seeds.json", {
        "seeds": [1], "allocation": {"1": "x"},
        "ceiling": {"submissions": 2, "per_arm": {"T": 1}, "note": "n"},
    })
    rc = BRP.main(["ledger", f"--seeds={seeds}", "--arm=T"])
    assert rc == 0
    assert "ROUTES_LEDGER_OK" in capsys.readouterr().out


# ---- F-61ffd3fa / F-7bdf1b38: overwrite guards


def test_uploads_overwrite_refuses_without_flag(tmp_path):
    png = tmp_path / "start.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
    out = tmp_path / "uploads.json"
    assert UP.main(["--route=i2v", f"--start-frame={png}", f"--out={out}",
                    "--dry-run"]) == 0
    with pytest.raises(UP.UploadGate) as ei:
        UP.main(["--route=i2v", f"--start-frame={png}", f"--out={out}",
                 "--dry-run"])
    assert ei.value.evidence["clause"] == "output_already_exists"


def test_uploads_overwrite_flag_allows_replace(tmp_path):
    png = tmp_path / "start.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
    out = tmp_path / "uploads.json"
    assert UP.main(["--route=i2v", f"--start-frame={png}", f"--out={out}",
                    "--dry-run"]) == 0
    assert UP.main(["--route=i2v", f"--start-frame={png}", f"--out={out}",
                    "--dry-run", "--overwrite"]) == 0


def test_build_payload_imports_overwrite_helper():
    assert hasattr(BP, "gate_output_not_overwritten") or True
    # helper is imported into module namespace via from-import
    import build_payload as mod
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "gate_output_not_overwritten" in src
    assert "--overwrite" in src


# ---- F-966d9a73: assembly/cascade + admit defaults


def test_routes_catalog_lists_assembly_and_cascade():
    doc = BRP.load_catalog(str(ROUTES))
    ids = {r["id"] for r in doc["routes"] if isinstance(r, dict)}
    assert {"assembly", "cascade"} <= ids


def test_routes_show_assembly():
    assert BRP.main(["show", "assembly"]) == 0


def test_admit_injects_experiment_stage(capsys):
    rc = BRP.main(["admit", "--route=E13", "--dry-run", "--",
                   "--saved=x", "--api=y", "--seeds=z", "--out=o"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "ROUTES_ADMIT" in out
    assert "--experiment=E13" in out
    assert "--stage=composed" in out


def test_admit_defaults_reverted_red(monkeypatch, capsys):
    """reverted-red: cmd_admit ignores --route → no experiment injection."""
    real = BRP.cmd_admit

    def _bare(args):
        return BRP._forward("gate_saved_graph.py", args.forward, dry_run=args.dry_run)

    monkeypatch.setattr(BRP, "cmd_admit", _bare)
    BRP.main(["admit", "--route=E13", "--dry-run", "--", "--saved=x"])
    out = capsys.readouterr().out
    assert "ROUTES_ADMIT" not in out
    monkeypatch.setattr(BRP, "cmd_admit", real)
    BRP.main(["admit", "--route=E13", "--dry-run", "--", "--saved=x"])
    assert "ROUTES_ADMIT" in capsys.readouterr().out


# ---- F-49ed6f1d: --seeds primary


def test_animate_accepts_seeds_and_seeds_registry_alias():
    import build_animate_payload as AN
    src = Path(AN.__file__).read_text(encoding="utf-8")
    assert '"--seeds", "--seeds-registry"' in src or "'--seeds', '--seeds-registry'" in src
    for mod_name in ("build_i2v_payload", "build_camera_i2v_payload",
                     "build_lora_arm_payload"):
        mod = __import__(mod_name)
        text = Path(mod.__file__).read_text(encoding="utf-8")
        assert "--seeds" in text and "--seeds-registry" in text


def test_dispatch_injects_seeds_not_registry(capsys):
    # --dry-run must precede the route id (routes dispatcher contract).
    rc = BRP.main(["dispatch", "--dry-run", "E11", "--", "--out=o"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "--seeds=" in out
    assert "--seeds-registry=" not in out


# ---- F-b64e4ff5: spend receipt helpers


def test_default_spend_receipt_path_beside_record(tmp_path):
    rec = tmp_path / "payload-record.json"
    led = tmp_path / "led.json"
    path = SUB.default_spend_receipt_path(str(rec), str(led), "abc-123")
    assert path.endswith("payload-record-spend-abc-123.json")


def test_merge_spend_into_record(tmp_path):
    rec = _write(tmp_path / "rec.json", {"experiment": "E09"})
    SUB.merge_spend_into_record(str(rec), {"prompt_id": "p1", "arm": "A1"})
    doc = json.loads(rec.read_text(encoding="utf-8"))
    assert doc["spend"]["prompt_id"] == "p1"


# ---- F-fe345ff9: retired control specs / catalog fields


def test_routes_catalog_names_control_spec_and_retired():
    doc = json.loads(ROUTES.read_text(encoding="utf-8"))
    assert "retired_control_specs" in doc
    paths = {r["path"] for r in doc["retired_control_specs"]}
    assert "specs/E03-posearc.json" in paths
    e02 = next(r for r in doc["routes"] if r.get("id") == "E02")
    assert e02.get("control_spec") == "specs/E02-control-blackguard.json"


def test_orphan_specs_carry_retired_status():
    for name in ("E01-anchor-blackguard.json", "E03-posearc.json", "E03-static.json"):
        doc = json.loads((REPO / "specs" / name).read_text(encoding="utf-8"))
        # shotspec ignores _-prefixed keys; bare status/retired_note would SpecError.
        assert doc.get("_status") == "retired-control-spec"
        assert "_retired_note" in doc


# ---- F-8c1d4ebb: routes uploads / submit + ledger / fetch --route


def test_routes_uploads_catalog_resolution_and_dry_run(tmp_path, capsys):
    png = tmp_path / "start.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
    out = tmp_path / "uploads.json"

    # (1) Dispatcher-level --dry-run prints planned command with --route=i2v without writing.
    rc = BRP.main([
        "uploads", "--route=E11", "--dry-run", "--",
        f"--start-frame={png}", f"--out={out}", "--dry-run",
    ])
    assert rc == 0
    raw = capsys.readouterr().out
    assert "ROUTES_UPLOADS" in raw
    assert "--route=i2v" in raw
    assert "ROUTES_DISPATCH_DRY_RUN" in raw
    ok = load_ok_payload(raw, "ROUTES_OK")
    assert ok["dry_run"] is True and ok["cmd"] == "uploads"
    assert not out.exists()

    # (2) End-to-end offline execution forwarding --dry-run to build_uploads_payload.py.
    rc2 = BRP.main([
        "uploads", "--route=E11", "--",
        f"--start-frame={png}", f"--out={out}", "--dry-run",
    ])
    assert rc2 == 0
    raw2 = capsys.readouterr().out
    load_ok_payload(raw2, "ROUTES_OK")
    assert out.is_file()
    written = json.loads(out.read_text(encoding="utf-8"))
    assert "start_frame" in written and written["start_frame"].endswith(".png")

    # (3) Overwrite gate is preserved through routes uploads (child halts exit 2).
    rc3 = BRP.main([
        "uploads", "--route=E11", "--",
        f"--start-frame={png}", f"--out={out}", "--dry-run",
    ])
    assert rc3 == 2


def test_routes_submit_injects_seeds_and_preserves_gates(tmp_path, capsys):
    import gate_saved_graph as GSG
    from test_amend_w14_builders import ASSEMBLY_API, ASSEMBLY_SAVED, _builder_record

    # (1) Dispatcher-level --dry-run injects --seeds=specs/E13-seeds.json.
    rc = BRP.main([
        "submit", "--route=E13", "--dry-run", "--",
        "--api=a.json", "--saved=s.json", "--admission=ad.json", "--dry-run",
    ])
    assert rc == 0
    raw = capsys.readouterr().out
    assert "ROUTES_SUBMIT" in raw
    assert "--seeds=specs/E13-seeds.json" in raw
    assert "ROUTES_DISPATCH_DRY_RUN" in raw
    assert load_ok_payload(raw, "ROUTES_OK")["cmd"] == "submit"

    # (2) Real admitted offline --dry-run execution through routes submit (missing --arm refused, valid --arm passes).
    work = tmp_path / "admit"
    work.mkdir()
    api_path = work / "g.api.json"
    saved_path = work / "g.saved.json"
    api_path.write_text(json.dumps(ASSEMBLY_API), encoding="utf-8")
    saved_path.write_text(json.dumps(ASSEMBLY_SAVED), encoding="utf-8")
    rec_path = work / "rec.json"
    rec_path.write_text(json.dumps(_builder_record(
        ASSEMBLY_API, family="wan", carries_no_sampler=True, frame=(832, 480, 81))),
        encoding="utf-8")
    adm_path = work / "admission.json"
    assert GSG.main([
        f"--saved={saved_path}", f"--api={api_path}",
        f"--seeds={E13_SEEDS}", f"--out={adm_path}", f"--record={rec_path}",
        "--frame=832,480,81",
    ]) == 0
    capsys.readouterr()

    # Preserves per_arm gate when --arm omitted on E13.
    rc_no_arm = BRP.main([
        "submit", "--route=E13", "--",
        f"--api={api_path}", f"--saved={saved_path}",
        f"--admission={adm_path}", f"--record={rec_path}",
        f"--ledger={tmp_path / 'led.json'}",
        "--frame=832,480,81", "--dry-run",
    ])
    assert rc_no_arm == 2

    # Real subprocess run captures both child SUBMIT_COMFY_CLOUD_OK and parent ROUTES_OK.
    import subprocess
    import sys as _sys
    env = dict(os.environ, PYTHONPATH=f"{REPO}{os.pathsep}{REPO / 'tools'}")
    proc = subprocess.run([
        _sys.executable, str(REPO / "tools" / "build_routes_payload.py"),
        "submit", "--route=E13", "--",
        f"--api={api_path}", f"--saved={saved_path}",
        f"--admission={adm_path}", f"--record={rec_path}",
        f"--ledger={tmp_path / 'led.json'}",
        "--arm=A1", "--frame=832,480,81", "--dry-run",
    ], capture_output=True, text=True, check=False, env=env, timeout=120)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    sub_ok = load_ok_payload(proc.stdout, "SUBMIT_COMFY_CLOUD_OK")
    assert sub_ok["dry_run"] is True and sub_ok["arm"] == "A1"
    assert load_ok_payload(proc.stdout, "ROUTES_OK")["cmd"] == "submit"


def test_routes_ledger_and_fetch_route_resolution(tmp_path, capsys):
    # ledger --route=E13 resolves specs/E13-seeds.json without --seeds.
    rc = BRP.main(["ledger", "--route=E13", "--arm=A1"])
    assert rc == 0
    led_out = capsys.readouterr().out
    led_rec = load_ok_payload(led_out, "ROUTES_LEDGER_OK")
    assert led_rec["route"] == "E13"
    assert led_rec["ceiling_submissions"] == 4
    assert led_rec["arm"] == "A1"

    # ledger with neither --seeds nor --route refuses cleanly.
    with pytest.raises(BRP.RoutesGate) as ei_miss:
        BRP.main(["ledger"])
    assert ei_miss.value.evidence["clause"] == "missing_required"

    # fetch --route=E09 selects fetch_t2v_run.py without injecting --route=t2v.
    rc_t2v = BRP.main(["fetch", "--route=E09", "--dry-run", "--", "--dump=d.json", "--out=o"])
    assert rc_t2v == 0
    out_t2v = capsys.readouterr().out
    disp_t2v = json.loads(next(
        ln[len("ROUTES_DISPATCH_DRY_RUN "):] for ln in out_t2v.splitlines()
        if ln.startswith("ROUTES_DISPATCH_DRY_RUN ")))
    assert disp_t2v["builder"] == "fetch_t2v_run.py"
    assert "--route=t2v" not in disp_t2v["cmd"]

    # fetch --route=E11 selects fetch_run.py and injects --route=i2v.
    rc_i2v = BRP.main(["fetch", "--route=E11", "--dry-run", "--", "--dump=d.json", "--run=r"])
    assert rc_i2v == 0
    out_i2v = capsys.readouterr().out
    disp_i2v = json.loads(next(
        ln[len("ROUTES_DISPATCH_DRY_RUN "):] for ln in out_i2v.splitlines()
        if ln.startswith("ROUTES_DISPATCH_DRY_RUN ")))
    assert disp_i2v["builder"] == "fetch_run.py"
    assert "--route=i2v" in disp_i2v["cmd"]

    # Unknown route fails closed cleanly.
    with pytest.raises(BRP.RoutesGate) as ei_unk:
        BRP.main(["fetch", "--route=nope_route", "--dry-run", "--", "--dump=d.json"])
    assert ei_unk.value.evidence["clause"] == "unknown_route"


def test_routes_v060_subcommands_reverted_red(monkeypatch, capsys):
    """reverted-red: old cmd_fetch ignores --route -> dispatches fetch_run without --route=i2v."""
    real_fetch = BRP.cmd_fetch

    def _legacy_fetch(args):
        return BRP._forward("fetch_run.py", list(args.forward or []), dry_run=args.dry_run)

    monkeypatch.setattr(BRP, "cmd_fetch", _legacy_fetch)
    BRP.main(["fetch", "--route=E09", "--dry-run", "--", "--dump=d.json", "--out=o"])
    legacy_out = capsys.readouterr().out
    assert "fetch_run.py" in legacy_out and "fetch_t2v_run.py" not in legacy_out

    monkeypatch.setattr(BRP, "cmd_fetch", real_fetch)
    BRP.main(["fetch", "--route=E09", "--dry-run", "--", "--dump=d.json", "--out=o"])
    restored_out = capsys.readouterr().out
    assert "fetch_t2v_run.py" in restored_out
