"""Stage A regression tests for all 18 instruments domain findings."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
TOOLS = os.path.join(REPO, "tools")

sys.path.insert(0, TESTS)
sys.path.insert(0, TOOLS)

import analyze_p3 as AP3  # noqa: E402
import build_animate_payload as BAP  # noqa: E402
import build_assembly_payload as BAS  # noqa: E402
import build_camera_i2v_payload as BCAM  # noqa: E402
import build_cascade_payload as BCAS  # noqa: E402
import build_i2v_payload as BI2V  # noqa: E402
import build_r2v_payload as BR2V  # noqa: E402
import build_submit_payload as BSUB  # noqa: E402
import build_uploads_payload as BUP  # noqa: E402
import encode_control as EC  # noqa: E402
import extract_clip_frames as ECF  # noqa: E402
import fetch_run as FR  # noqa: E402
import fetch_t2v_run as FT2V  # noqa: E402
import fit_reference as FIT  # noqa: E402
import make_e13_sheet as ME13  # noqa: E402
import make_overlay_sheet as MOS  # noqa: E402
import make_pick_sheet as MPS  # noqa: E402
import make_plate as MP  # noqa: E402
import make_review_clip as MRC  # noqa: E402
import make_sheet as MSH  # noqa: E402
import make_startframe_sheet as SFS  # noqa: E402
import make_zoom_sheet as MZS  # noqa: E402
import measure_cascade_clip as MCC  # noqa: E402
import measure_lift as ML  # noqa: E402
import measure_smoothness as MS  # noqa: E402
import pack_pose_pack as PPP  # noqa: E402
import sheet_compose as SC  # noqa: E402
from blender_stub import load_tool  # noqa: E402


def _write_json(path: Path, doc) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _write_png(path: Path, size=(64, 48), colour=(30, 40, 50), mode="RGB") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "1":
        arr = np.full((size[1], size[0]), bool(colour), dtype=bool)
        Image.fromarray(arr).save(path)
    elif mode == "RGBA":
        arr = np.full((size[1], size[0], 4), colour, dtype=np.uint8)
        Image.fromarray(arr, mode="RGBA").save(path)
    else:
        arr = np.full((size[1], size[0], 3), colour, dtype=np.uint8)
        Image.fromarray(arr, mode="RGB").save(path)
    return path


def _minimal_keypoints(n=5, width=64, height=48, fps=16.0):
    names = [f"kp{i}" for i in range(20)]
    body = [[[float(10 + i), float(12 + i), 1.0] for i in range(20)] for _ in range(n)]
    hands = [[[float(10 + i), float(12 + i), 1.0] for i in range(21)] for _ in range(n)]
    return {
        "resolution": [width, height],
        "fps": fps,
        "frames": n,
        "camera": {"radius": 2.0, "target": [0.0, 0.0, 1.0]},
        "keypoint_names": names,
        "body": body,
        "left_hand": hands,
        "right_hand": hands,
    }


# --------------------------------------------------------------------------- F-050ff889


def test_submit_and_upload_pass_api_key_via_stdin_config_and_bound_curl(tmp_path, monkeypatch):
    seen = []

    def fake_run(cmd, **kw):
        seen.append({"cmd": list(cmd), "kw": kw})
        return subprocess.CompletedProcess(
            cmd, 0, json.dumps({"prompt_id": "abc-123_XYZ", "name": "uploaded.png"}), "")

    monkeypatch.setattr(BSUB.subprocess, "run", fake_run)
    monkeypatch.setattr(BUP.subprocess, "run", fake_run)

    secret = "secret-cloud-token-value"
    body = tmp_path / "prompt.json"
    res = BSUB.post_prompt({"1": {"class_type": "SaveImage", "inputs": {}}},
                           base_url="https://cloud.comfy.org/", api_key=secret,
                           body_path=str(body))
    assert res["prompt_id"] == "abc-123_XYZ"

    img = _write_png(tmp_path / "frame.png", size=(16, 16))
    uploaded = BUP.curl_upload(str(img), base_url="https://cloud.comfy.org", api_key=secret)
    assert uploaded == "uploaded.png"

    BSUB._curl_get_json("https://cloud.comfy.org/api/history/abc-123_XYZ", api_key=secret)
    assert len(seen) == 3
    for call in seen:
        cmd = call["cmd"]
        kw = call["kw"]
        assert secret not in " ".join(cmd)
        assert "-K" in cmd and cmd[cmd.index("-K") + 1] == "-"
        assert "--proto" in cmd and cmd[cmd.index("--proto") + 1] == "=https"
        assert "--proto-redir" in cmd and cmd[cmd.index("--proto-redir") + 1] == "=https"
        assert "--connect-timeout" in cmd and "--max-time" in cmd
        assert "--" in cmd
        assert kw.get("timeout", 0) > 0
        assert f"X-API-Key: {secret}" in (kw.get("input") or "")


@pytest.mark.parametrize("bad_url", [
    "http://cloud.comfy.org",
    "file:///etc/passwd",
    "-o/tmp/evil",
    "https://cloud.comfy.org\nevil",
    "https://user:pass@cloud.comfy.org",
])
def test_submit_and_upload_reject_unsafe_base_urls(tmp_path, bad_url):
    with pytest.raises(BSUB.SubmitGate) as ei1:
        BSUB.post_prompt({}, base_url=bad_url, api_key="k",
                         body_path=str(tmp_path / "body.json"))
    assert ei1.value.evidence["clause"] == "base_url_not_https"

    with pytest.raises(BSUB.SubmitGate) as ei2:
        BSUB._curl_get_json(bad_url, api_key="k")
    assert ei2.value.evidence["clause"] == "base_url_not_https"

    img = _write_png(tmp_path / "a.png", size=(8, 8))
    with pytest.raises(BUP.UploadGate) as ei3:
        BUP.curl_upload(str(img), base_url=bad_url, api_key="k")
    assert ei3.value.evidence["clause"] == "base_url_not_https"


def test_submit_and_upload_validate_prompt_id_api_key_timeout_and_non_dict(tmp_path, monkeypatch):
    with pytest.raises(BSUB.SubmitGate) as ei_pid:
        BSUB.poll_history("../admin?x=1", base_url="https://cloud.comfy.org",
                          api_key="k", timeout_s=1, interval_s=1)
    assert ei_pid.value.evidence["clause"] == "prompt_id_invalid"

    with pytest.raises(BSUB.SubmitGate) as ei_key:
        BSUB.post_prompt({}, base_url="https://cloud.comfy.org",
                         api_key="bad\nheader", body_path=str(tmp_path / "b.json"))
    assert ei_key.value.evidence["clause"] == "api_key_invalid"

    img = _write_png(tmp_path / "a.png", size=(8, 8))
    with pytest.raises(BUP.UploadGate) as ei_ukey:
        BUP.curl_upload(str(img), base_url="https://cloud.comfy.org", api_key="bad\r\nkey")
    assert ei_ukey.value.evidence["clause"] == "api_key_invalid"

    def raise_timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 1))

    monkeypatch.setattr(BSUB.subprocess, "run", raise_timeout)
    monkeypatch.setattr(BUP.subprocess, "run", raise_timeout)
    with pytest.raises(BSUB.SubmitGate) as ei_pt:
        BSUB.post_prompt({}, base_url="https://cloud.comfy.org", api_key="k",
                         body_path=str(tmp_path / "b.json"))
    assert ei_pt.value.evidence["clause"] == "cloud_post_timed_out"

    with pytest.raises(BSUB.SubmitGate) as ei_gt:
        BSUB._curl_get_json("https://cloud.comfy.org/api/history/abc", api_key="k")
    assert ei_gt.value.evidence["clause"] == "cloud_history_get_timed_out"

    with pytest.raises(BUP.UploadGate) as ei_ut:
        BUP.curl_upload(str(img), base_url="https://cloud.comfy.org", api_key="k")
    assert ei_ut.value.evidence["clause"] == "cloud_upload_timed_out"

    monkeypatch.setattr(BSUB.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "[1,2]", ""))
    monkeypatch.setattr(BUP.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "[1,2]", ""))
    with pytest.raises(BSUB.SubmitGate) as ei_pm:
        BSUB.post_prompt({}, base_url="https://cloud.comfy.org", api_key="k",
                         body_path=str(tmp_path / "b.json"))
    assert ei_pm.value.evidence["clause"] == "cloud_post_not_a_mapping"

    with pytest.raises(BUP.UploadGate) as ei_um:
        BUP.curl_upload(str(img), base_url="https://cloud.comfy.org", api_key="k")
    assert ei_um.value.evidence["clause"] == "cloud_upload_not_a_mapping"


# --------------------------------------------------------------------------- F-318e3f64


def test_submit_records_spend_in_ledger_before_poll_history_times_out(tmp_path, monkeypatch):
    api_path = _write_json(tmp_path / "g.api.json", {"1": {"class_type": "K", "inputs": {}}})
    saved_path = _write_json(tmp_path / "g.saved.json", {"nodes": []})
    admission_path = _write_json(tmp_path / "adm.json", {
        "api_file": {"sha256": BSUB._file_sha256(str(api_path))},
        "saved_file": {"sha256": BSUB._file_sha256(str(saved_path))},
        "route_facts": {"payload_sha256": BAS.canonical_payload_digest({"1": {"class_type": "K", "inputs": {}}})},
    })
    seeds_path = _write_json(tmp_path / "seeds.json", {
        "seeds": [1], "allocation": {"1": "A1"},
        "ceiling": {"submissions": 1, "note": "single live spend cap"},
    })
    ledger_path = tmp_path / "ledger.json"

    monkeypatch.setattr(BSUB.RG, "verify", lambda *a, **kw: {"verdict": "PASS"})
    monkeypatch.setattr(BSUB.RG, "gate_s_registration", lambda *a, **kw: {"verdict": "PASS"})
    monkeypatch.setattr(BSUB, "post_prompt",
                        lambda *a, **kw: {"prompt_id": "spent-pid-001"})

    def poll_times_out(pid, **_kw):
        raise BSUB.SubmitGate(
            "timed out",
            {"gate": "SUBMIT", "andon": "SubmitGate",
             "clause": "wait_exceeded_the_time_bound", "prompt_id": pid})

    monkeypatch.setattr(BSUB, "poll_history", poll_times_out)
    monkeypatch.setenv("TEST_SUBMIT_API_KEY", "test-key-value")

    with pytest.raises(BSUB.SubmitGate) as ei:
        BSUB.main([
            f"--api={api_path}", f"--saved={saved_path}", f"--admission={admission_path}",
            f"--seeds={seeds_path}", f"--ledger={ledger_path}",
            "--wait", "--api-key-env=TEST_SUBMIT_API_KEY",
        ])
    assert ei.value.evidence["clause"] == "wait_exceeded_the_time_bound"

    ledger_doc = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert len(ledger_doc["submissions"]) == 1
    assert ledger_doc["submissions"][0]["prompt_id"] == "spent-pid-001"
    receipt = tmp_path / "spend-spent-pid-001.json"
    assert receipt.is_file()

    with pytest.raises(BSUB.CeilingBudget) as ei_cap:
        BSUB.main([
            f"--api={api_path}", f"--saved={saved_path}", f"--admission={admission_path}",
            f"--seeds={seeds_path}", f"--ledger={ledger_path}",
            "--api-key-env=TEST_SUBMIT_API_KEY",
        ])
    assert ei_cap.value.evidence["clause"] == "ceiling_exhausted"


# --------------------------------------------------------------------------- F-0a5790f8


def test_render_turnaround_roster_validates_prefix_and_json(tmp_path):
    rt = load_tool("render_turnaround.py")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(rt.RenderTurnaroundGate) as ei_bad:
        rt.load_roster(str(bad_json))
    assert ei_bad.value.evidence["clause"] == "roster_unreadable"

    missing = tmp_path / "missing.json"
    with pytest.raises(rt.RenderTurnaroundGate) as ei_miss:
        rt.load_roster(str(missing))
    assert ei_miss.value.evidence["clause"] == "roster_unreadable"

    traversal = _write_json(tmp_path / "trav.json", [{"glb": "a.glb", "prefix": "../escape"}])
    with pytest.raises(rt.RenderTurnaroundGate) as ei_trav:
        rt.load_roster(str(traversal))
    assert ei_trav.value.evidence["clause"] == "output_name_is_not_a_name"

    empty_pref = _write_json(tmp_path / "empty_p.json", [{"glb": "a.glb", "prefix": ""}])
    with pytest.raises(rt.RenderTurnaroundGate) as ei_empty:
        rt.load_roster(str(empty_pref))
    assert ei_empty.value.evidence["clause"] == "output_name_is_not_a_name"

    default_pref = _write_json(tmp_path / "ok.json", [{"glb": "a.glb"}])
    assert rt.load_roster(str(default_pref))[0]["prefix"] == "cast0"


# --------------------------------------------------------------------------- F-0f69aa46


def test_render_performer_subprocess_timeouts_and_missing_review_clip(tmp_path, monkeypatch):
    rp = load_tool("render_performer.py")
    frames = tmp_path / "frames"
    frames.mkdir()
    missing_out = tmp_path / "review_out"

    orig_isfile = os.path.isfile
    monkeypatch.setattr(
        os.path, "isfile",
        lambda p: False if os.path.basename(str(p)) == "make_review_clip.py" else orig_isfile(p),
    )
    with pytest.raises(rp.ArmatureError) as ei_miss:
        rp.maybe_run_review_clip(str(frames), enabled=True, out_dir=str(missing_out))
    assert ei_miss.value.evidence["clause"] == "review_clip_script_missing"
    assert not missing_out.exists()

    monkeypatch.undo()
    monkeypatch.setattr(rp, "DEFAULT_SUBPROCESS_TIMEOUT_S", 1)

    import subprocess as _sp

    def fake_timeout(cmd, **_kw):
        raise _sp.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(_sp, "run", fake_timeout)
    with pytest.raises(rp.ArmatureError) as ei_rev_to:
        rp.maybe_run_review_clip(str(frames), enabled=True, out_dir=str(tmp_path / "out2"), timeout_s=1)
    assert ei_rev_to.value.evidence["clause"] == "review_clip_timed_out"

    panels = _write_json(tmp_path / "panels.json", {"rows": []})
    with pytest.raises(rp.ArmatureError) as ei_cmp_to:
        rp.maybe_compose_panels(str(panels), compose=True, timeout_s=1)
    assert ei_cmp_to.value.evidence["clause"] == "compose_panels_timed_out"


# --------------------------------------------------------------------------- F-6bb9aaa7


def test_analyze_p3_handles_empty_masks_and_rejects_bad_frame_count(tmp_path):
    run_bad = tmp_path / "run_bad"
    _write_json(run_bad / "manifest.json", {"frame_count": 0})
    with pytest.raises(AP3.AnalyzeP3Error) as ei0:
        AP3.analyze(str(run_bad))
    assert ei0.value.evidence["clause"] == "frame_count_not_positive"

    run_empty_all = tmp_path / "run_empty"
    _write_json(run_empty_all / "manifest.json", {"frame_count": 1})
    _write_png(run_empty_all / "mask" / "00000.png", size=(8, 8), colour=0, mode="1")
    _write_png(run_empty_all / "depth_perframe" / "00000.png", size=(8, 8), colour=(50, 50, 50))
    _write_png(run_empty_all / "depth_pershot" / "00000.png", size=(8, 8), colour=(55, 55, 55))
    with pytest.raises(AP3.AnalyzeP3Error) as ei_empty:
        AP3.analyze(str(run_empty_all))
    assert ei_empty.value.evidence["clause"] == "no_masked_pixels_to_analyze"

    run_mixed = tmp_path / "run_mixed"
    _write_json(run_mixed / "manifest.json", {"frame_count": 2})
    _write_png(run_mixed / "mask" / "00000.png", size=(8, 8), colour=0, mode="1")
    _write_png(run_mixed / "depth_perframe" / "00000.png", size=(8, 8), colour=(50, 50, 50))
    _write_png(run_mixed / "depth_pershot" / "00000.png", size=(8, 8), colour=(55, 55, 55))
    _write_png(run_mixed / "mask" / "00001.png", size=(8, 8), colour=1, mode="1")
    dpf = np.arange(64, dtype=np.uint8).reshape(8, 8)
    dps = np.clip(dpf.astype(np.int16) + 5, 0, 255).astype(np.uint8)
    Image.fromarray(dpf).save(run_mixed / "depth_perframe" / "00001.png")
    Image.fromarray(dps).save(run_mixed / "depth_pershot" / "00001.png")
    report = AP3.analyze(str(run_mixed))
    assert report["per_frame"][0]["median_d_perframe"] is None
    assert report["per_frame"][0]["max_abs_levels"] is None
    assert report["per_frame"][1]["n_px"] == 64


# --------------------------------------------------------------------------- F-8e666a70 & F-db241f91


@pytest.mark.parametrize("bad_uploads,expected_clause", [
    ({}, "no_frames_to_gate"),
    ([], "uploads_not_a_nonempty_mapping"),
    (["00000.png"], "uploads_not_a_nonempty_mapping"),
    ("not-a-dict", "uploads_not_a_nonempty_mapping"),
])
def test_frame_order_rejects_empty_or_non_dict_uploads(bad_uploads, expected_clause):
    with pytest.raises(BAS.AS.AssemblyGate) as ei:
        BAS.frame_order(bad_uploads)
    assert ei.value.evidence["clause"] == expected_clause


def test_builders_halt_on_unreadable_or_malformed_operator_json(tmp_path):
    missing = tmp_path / "missing.json"
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{bad", encoding="utf-8")
    list_json = _write_json(tmp_path / "list.json", ["a"])

    with pytest.raises(BAS.AS.AssemblyGate) as ei_asm:
        BAS.main([f"--uploads={missing}", f"--out={tmp_path / 'asm_out'}"])
    assert ei_asm.value.evidence["clause"] == "input_json_unreadable"

    with pytest.raises(BAS.AS.AssemblyGate) as ei_cas:
        BCAS.main([f"--uploads={bad_json}", f"--out={tmp_path / 'cas_out'}"])
    assert ei_cas.value.evidence["clause"] == "input_json_unreadable"

    with pytest.raises(BAP.PayloadError) as ei_anim:
        BAP.main([f"--uploads={list_json}", f"--out={tmp_path / 'anim_out'}"])
    assert ei_anim.value.evidence["clause"] == "input_json_not_a_mapping"

    with pytest.raises(BI2V.PayloadError) as ei_i2v:
        BI2V.main([
            f"--uploads={bad_json}", f"--out={tmp_path / 'i2v_out'}",
            f"--e08-record={missing}",
        ])
    assert ei_i2v.value.evidence["clause"] == "input_json_unreadable"

    with pytest.raises(BCAM.PayloadError) as ei_cam:
        BCAM.main([
            f"--uploads={list_json}", f"--out={tmp_path / 'cam_out'}",
            f"--w1-record={missing}",
        ])
    assert ei_cam.value.evidence["clause"] == "input_json_not_a_mapping"

    seeds = _write_json(tmp_path / "seeds.json", {"seeds": [1]})
    incomplete_prompt = _write_json(tmp_path / "prompt.json", {"prompt": "hi"})
    with pytest.raises(BR2V.RG.RouteGate) as ei_r2v_p:
        BR2V.main([
            "--arm=A1", f"--seeds={seeds}", f"--prompt-file={incomplete_prompt}",
            f"--refs={missing}", "--seed=1", f"--out={tmp_path / 'r2v_out'}", "--no-canon",
        ])
    assert ei_r2v_p.value.evidence["clause"] == "input_json_missing_keys"

    good_prompt = _write_json(tmp_path / "prompt_ok.json", {"prompt": "hi", "negative_prompt": "no"})
    with pytest.raises(BR2V.RG.RouteGate) as ei_r2v_r:
        BR2V.main([
            "--arm=A1", f"--seeds={seeds}", f"--prompt-file={good_prompt}",
            f"--refs={missing}", "--seed=1", f"--out={tmp_path / 'r2v_out2'}",
            "--subject=PERFORMER", "--no-canon",
        ])
    assert ei_r2v_r.value.evidence["clause"] == "input_json_unreadable"


# --------------------------------------------------------------------------- F-d5354e2c


def test_camera_i2v_cfg_finite_positive_and_strict_json_dominance(tmp_path, monkeypatch):
    bad_up = _write_json(tmp_path / "up.json", {"start_frame": "srv.png"})
    w1_rec = tmp_path / "w1.json"
    for bad_cfg in ("nan", "inf", "0", "-1.5"):
        with pytest.raises(BCAM.PayloadError) as ei:
            BCAM.main([
                f"--uploads={bad_up}", f"--out={tmp_path / 'out'}",
                f"--w1-record={w1_rec}", "--no-canon", f"--cfg={bad_cfg}",
            ])
        assert ei.value.evidence["clause"] == "value_not_finite"

    with pytest.raises(BCAM.PayloadError) as ei_bool:
        BCAM.effective_trajectory({"cfg": {"value": True, "source": "test"}})
    assert ei_bool.value.evidence["clause"] == "value_not_finite"

    monkeypatch.setattr(BCAM.E08, "call_identity_clause",
                        lambda: ("ident", "ident", [], "test"))
    monkeypatch.setattr(BCAM, "SET_DRESSING_CLAUSE", "")
    _pos, log = BCAM.build_prompt()
    assert log["dominance"]["ratio"] is None
    assert "ratio_note" in log["dominance"]
    json.dumps(log, allow_nan=False)


# --------------------------------------------------------------------------- F-d089f76d, F-dce06612, F-f2d530f1


@pytest.mark.parametrize("bad_map", [
    "302=../../escape",
    "302=/abs/path",
    "302=.",
    "302=sub/dir",
    "",
])
def test_fetch_run_rejects_traversal_and_empty_node_map(tmp_path, bad_map):
    with pytest.raises(FR.FetchHalt) as ei:
        FR.parse_node_map(bad_map)
    expected = "node_map_empty" if bad_map == "" else "output_name_is_not_a_name"
    assert ei.value.evidence["clause"] == expected

    if bad_map:
        with pytest.raises(FR.FetchHalt) as ei_plan:
            FR.plan([{"source_node_id": "302", "filename": "a.png",
                      "url": "https://example.invalid/a.png"}],
                    str(tmp_path), "r", {"302": bad_map.split("=", 1)[1]}, ())
        assert ei_plan.value.evidence["clause"] == "output_name_is_not_a_name"

    with pytest.raises(FR.FetchHalt) as ei_esc:
        FR.plan([{"source_node_id": "114", "filename": "a.mp4",
                  "url": "https://example.invalid/a.mp4"}],
                str(tmp_path / "run"), "../../escape", {}, ("114",))
    assert ei_esc.value.evidence["clause"] == "plan_path_escapes_base"


@pytest.mark.parametrize("bad_url", [
    "file:///etc/passwd",
    "ftp://example.com/a.png",
    "http://example.com/a.png",
    "u",
    "-o/tmp/evil",
    "https://example.invalid/bad url",
    123,
])
def test_fetchers_reject_unsafe_urls_and_bad_filenames(tmp_path, bad_url):
    dump = _write_json(tmp_path / "dump.json", {"results": [
        {"source_node_id": "302", "filename": "00000.png", "url": bad_url},
    ]})
    with pytest.raises(FR.FetchHalt) as ei_u:
        FR.read_results_dump(str(dump))
    assert ei_u.value.evidence["clause"] == "result_url_invalid"

    bad_fn = _write_json(tmp_path / "bad_fn.json", {"results": [
        {"source_node_id": "302", "filename": 123, "url": "https://example.invalid/a.png"},
    ]})
    with pytest.raises(FR.FetchHalt) as ei_fn:
        FR.read_results_dump(str(bad_fn))
    assert ei_fn.value.evidence["clause"] == "result_filename_invalid"

    assert FR.validate_result_url("http://127.0.0.1:8188/view?filename=a.png")[0] is True
    assert FR.validate_result_url("http://localhost:8188/view")[0] is True
    assert "--proto '=https,http'" in FR.DOWNLOAD_PS
    assert "--proto-redir '=https'" in FR.DOWNLOAD_PS
    assert "--proto '=https,http'" in FR.DOWNLOAD_PS_NO_URLS
    assert "--proto-redir '=https'" in FR.DOWNLOAD_PS_NO_URLS


def test_fetch_run_and_t2v_force_cleans_prior_contents(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    stale_run = root / "r"
    (stale_run / "lossless").mkdir(parents=True)
    (stale_run / "lossless" / "00099.png").write_bytes(b"\x89PNG")
    (stale_run / "old_video.mp4").write_bytes(b"\x00\x00\x00 ftyp")

    def fake_run(cmd, **kw):
        env = kw.get("env") or {}
        manifest = env.get(FR.MANIFEST_ENV)
        rows = []
        if manifest and os.path.isfile(manifest):
            for job in json.loads(Path(manifest).read_text(encoding="utf-8")):
                os.makedirs(os.path.dirname(job["out"]), exist_ok=True)
                Path(job["out"]).write_bytes(FR.PNG_SIGNATURE + b"\x00" * 16)
                rows.append({"out": job["out"], "url": job["url"], "code": 0, "message": ""})
        exits = env.get(FR.EXITS_ENV)
        if exits:
            Path(exits).write_text(json.dumps(rows), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(FR.subprocess, "run", fake_run)
    dump1 = _write_json(tmp_path / "d1.json", {"results": [
        {"source_node_id": "302", "filename": "00000.png", "url": "https://example.invalid/0.png"},
    ]})
    assert FR.main([f"--dump={dump1}", "--run=r", f"--root={root}", "--force"]) == 0
    assert sorted(os.listdir(stale_run / "lossless")) == ["00000.png"]
    assert not (stale_run / "old_video.mp4").exists()

    t2v_out = tmp_path / "t2v_out"
    (t2v_out / "lossless").mkdir(parents=True)
    (t2v_out / "lossless" / "00009.png").write_bytes(b"\x89PNG")
    (t2v_out / "donor.webm").write_bytes(b"stale")
    dump2 = _write_json(tmp_path / "d2.json", {"results": [
        {"source_node_id": 70, "filename": "a.png", "url": "https://example.invalid/0.png"},
    ]})

    def fake_t2v_download(jobs, out=None):
        rows = [{"out": j["out"], "code": 0, "message": ""} for j in jobs]
        for j in jobs:
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            Path(j["out"]).write_bytes(FT2V.PNG_SIGNATURE + b"\x00" * 16)
        return None, {"gate": "FETCH", "clause": "downloader_job_exits",
                      "record": "download_exits.json", "jobs": len(rows),
                      "n_recorded": len(rows), "n_unrecorded": 0, "verdict": "ok"}

    monkeypatch.setattr(FT2V, "download", fake_t2v_download)
    monkeypatch.setattr(FT2V, "order_evidence", lambda _o: {
        "ratio": 2.0, "verdict": "PASS",
        "results_array_order": {"mean": 1.0, "n": 1},
        "hash_sorted_order": {"mean": 2.0, "n": 1},
    })
    assert FT2V.main([f"--dump={dump2}", f"--out={t2v_out}", "--force"]) == 0
    assert sorted(os.listdir(t2v_out / "lossless")) == ["00000.png"]
    assert not (t2v_out / "donor.webm").exists()


# --------------------------------------------------------------------------- F-d86f4068 & F-eab395f3


def test_video_tools_abspath_paths_and_guard_ffprobe_and_sources(tmp_path, monkeypatch):
    seen_cmds = []

    def fake_ffmpeg(cmd, **kw):
        seen_cmds.append(list(cmd))
        msg = "Stream #0:0: Video: h264, yuv420p, 64x48, tbr, bad fps, 24 tbn\n"
        if kw.get("text"):
            return subprocess.CompletedProcess(cmd, 0, "", msg)
        return subprocess.CompletedProcess(cmd, 0, b"", msg.encode("utf-8"))

    monkeypatch.setattr(MCC, "gate_ffmpeg_binary", lambda: None)
    monkeypatch.setattr(MCC, "run_ffmpeg", fake_ffmpeg)
    monkeypatch.chdir(tmp_path)
    info = MCC.ffprobe_stream("-clip.mp4")
    assert seen_cmds[-1][seen_cmds[-1].index("-i") + 1] == os.path.abspath("-clip.mp4")
    assert "fps" not in info

    monkeypatch.setattr(EC, "gate_ffmpeg_binary", lambda: None)
    monkeypatch.setattr(EC, "run_ffmpeg", lambda cmd, **kw: (
        seen_cmds.append(list(cmd)),
        subprocess.CompletedProcess(cmd, 0, b"\x00" * (4 * 4 * 3), b"")
    )[1])
    EC.decode("-dec.mkv", 4, 4)
    assert seen_cmds[-1][seen_cmds[-1].index("-i") + 1] == os.path.abspath("-dec.mkv")

    frames = [np.zeros((4, 4, 3), dtype=np.uint8)]
    rel_out = "-enc.mkv"
    abs_out = os.path.abspath(rel_out)
    Path(abs_out).write_bytes(b"stub")
    EC.encode(frames, rel_out, "ffv1-gbrp")
    assert seen_cmds[-1][-1] == abs_out

    monkeypatch.setattr(ECF, "gate_ffmpeg_binary", lambda: None)
    monkeypatch.setattr(ECF, "run_ffmpeg", lambda cmd, **kw: (
        seen_cmds.append(list(cmd)),
        subprocess.CompletedProcess(cmd, 0, "", "Stream #0:0: Video: h264, 64x48, 16 fps\n")
    )[1])
    ECF.probe("-probe.mp4")
    assert seen_cmds[-1][seen_cmds[-1].index("-i") + 1] == os.path.abspath("-probe.mp4")

    with pytest.raises(MCC.ClipShapeError) as ei_dir:
        MCC.load_sources(str(tmp_path / "no_such_dir"))
    assert ei_dir.value.evidence["clause"] == "source_frames_dir_missing"

    bracket_dir = tmp_path / "frames[1]"
    bracket_dir.mkdir()
    with pytest.raises(MCC.ClipShapeError) as ei_empty:
        MCC.load_sources(str(bracket_dir))
    assert ei_empty.value.evidence["clause"] == "source_frames_empty"

    _write_png(bracket_dir / "00000.png", size=(8, 8))
    paths, arrs = MCC.load_sources(str(bracket_dir))
    assert len(paths) == 1 and len(arrs) == 1


# --------------------------------------------------------------------------- F-aa8ae658


def test_image_and_sheet_cli_tools_enforce_numeric_and_path_bounds(tmp_path):
    src = _write_png(tmp_path / "src.png", size=(32, 24))
    with pytest.raises(FIT.FitReferenceError) as ei_fit_sz:
        FIT.main([f"--src={src}", f"--out={tmp_path / 'fit'}", "--width=0", "--height=16"])
    assert ei_fit_sz.value.evidence["clause"] == "target_size_not_positive"

    with pytest.raises(FIT.FitReferenceError) as ei_fit_pad:
        FIT.main([f"--src={src}", f"--out={tmp_path / 'fit'}", "--pad="])
    assert ei_fit_pad.value.evidence["clause"] == "plate_not_three_components"

    with pytest.raises(MP.PlateError) as ei_pl_sz:
        MP.main([f"--src={src}", f"--out={tmp_path / 'pl'}", "--why=ok", "--width=-10", "--height=24"])
    assert ei_pl_sz.value.evidence["clause"] == "target_size_not_positive"

    with pytest.raises(MP.PlateError) as ei_pl_nan:
        MP.parse_anchor("nan,0.5")
    assert ei_pl_nan.value.evidence["clause"] == "anchor_not_a_number"

    with pytest.raises(MP.PlateError) as ei_pl_rng:
        MP.parse_anchor("1.5,0.5")
    assert ei_pl_rng.value.evidence["clause"] == "anchor_outside_unit_interval"

    with pytest.raises(MP.PlateError) as ei_pl_dir:
        MP.resolve_source(None, str(tmp_path / "no_frames"), 0)
    assert ei_pl_dir.value.evidence["clause"] == "frames_dir_missing"

    kp_path = _write_json(tmp_path / "kp.json", _minimal_keypoints(n=2, width=32, height=24))
    frames_dir = tmp_path / "zoom_frames"
    _write_png(frames_dir / "00000.png", size=(32, 24))
    _write_png(frames_dir / "00001.png", size=(32, 24))

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_pos:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=0", f"--out={tmp_path / 'z.png'}", "--crop=0"])
    assert ei_zs_pos.value.evidence["clause"] == "zoom_size_not_positive"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_dir:
        MZS.main([f"--frames={tmp_path / 'missing_dir'}", f"--keypoints={kp_path}",
                  "--site=kp0", "--at=0", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_dir.value.evidence["clause"] == "frames_dir_is_not_a_directory"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_kp:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={tmp_path / 'missing_kp.json'}",
                  "--site=kp0", "--at=0", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_kp.value.evidence["clause"] == "keypoints_unreadable"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_site:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=NOPE",
                  "--at=0", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_site.value.evidence["clause"] == "unknown_site"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_empty:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_empty.value.evidence["clause"] == "frame_list_is_empty"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_int:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=abc", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_int.value.evidence["clause"] == "frame_index_not_an_integer"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_oob:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=99", f"--out={tmp_path / 'z.png'}"])
    assert ei_zs_oob.value.evidence["clause"] == "frame_index_outside_the_record"

    with pytest.raises(MZS.ZoomSheetError) as ei_zs_big:
        MZS.main([f"--frames={frames_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=0", f"--out={tmp_path / 'z.png'}", "--crop=64"])
    assert ei_zs_big.value.evidence["clause"] == "crop_exceeds_frame_size"

    bad_frame_dir = tmp_path / "bad_frame"
    bad_frame_dir.mkdir()
    (bad_frame_dir / "00000.png").write_bytes(b"not a png")
    with pytest.raises(MZS.ZoomSheetError) as ei_zs_unr:
        MZS.main([f"--frames={bad_frame_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=0", f"--out={tmp_path / 'z.png'}", "--crop=8"])
    assert ei_zs_unr.value.evidence["clause"] == "frame_unreadable"

    wrong_res_dir = tmp_path / "wrong_res"
    _write_png(wrong_res_dir / "00000.png", size=(16, 16))
    with pytest.raises(MZS.ZoomSheetError) as ei_zs_res:
        MZS.main([f"--frames={wrong_res_dir}", f"--keypoints={kp_path}", "--site=kp0",
                  "--at=0", f"--out={tmp_path / 'z.png'}", "--crop=8"])
    assert ei_zs_res.value.evidence["clause"] == "frame_resolution_mismatch"

    with pytest.raises(MOS.OverlaySheetError) as ei_mos_nan:
        MOS.main([f"--keypoints={kp_path}", f"--render={frames_dir}",
                  f"--out={tmp_path / 'ov.png'}", "--frames=0", "--scale=nan"])
    assert ei_mos_nan.value.evidence["clause"] == "value_not_finite"

    with pytest.raises(MOS.OverlaySheetError) as ei_mos_dot:
        MOS.main([f"--keypoints={kp_path}", f"--render={frames_dir}",
                  f"--out={tmp_path / 'ov.png'}", "--frames=0", "--dot=-1"])
    assert ei_mos_dot.value.evidence["clause"] == "dot_radius_negative"

    with pytest.raises(MOS.OverlaySheetError) as ei_mos_tile:
        MOS.main([f"--keypoints={kp_path}", f"--render={frames_dir}",
                  f"--out={tmp_path / 'ov.png'}", "--frames=0", "--scale=0.001"])
    assert ei_mos_tile.value.evidence["clause"] == "scaled_tile_not_positive"

    with pytest.raises(MOS.OverlaySheetError) as ei_mos_dir:
        MOS.main([f"--keypoints={kp_path}", f"--render={tmp_path / 'missing_r'}",
                  f"--out={tmp_path / 'ov.png'}", "--frames=0"])
    assert ei_mos_dir.value.evidence["clause"] == "frames_dir_is_not_a_directory"

    with pytest.raises(MOS.OverlaySheetError) as ei_mos_kp:
        MOS.main([f"--keypoints={tmp_path / 'missing_kp.json'}", f"--render={frames_dir}",
                  f"--out={tmp_path / 'ov.png'}", "--frames=0"])
    assert ei_mos_kp.value.evidence["clause"] == "keypoints_unreadable"

    rev_out = tmp_path / "rev_out"
    with pytest.raises(MRC.ReviewClipError) as ei_mrc_neg:
        MRC.main([f"--frames={frames_dir}", f"--out={rev_out}", "--stills=0", "--crop=0"])
    assert ei_mrc_neg.value.evidence["clause"] == "crop_size_not_positive"

    with pytest.raises(MRC.ReviewClipError) as ei_mrc_dir:
        MRC.main([f"--frames={tmp_path / 'no_frames_dir'}", f"--out={rev_out}", "--stills=0"])
    assert ei_mrc_dir.value.evidence["clause"] == "frames_dir_is_not_a_directory"

    with pytest.raises(MRC.ReviewClipError) as ei_mrc_empty:
        MRC.main([f"--frames={frames_dir}", f"--out={rev_out}", "--stills="])
    assert ei_mrc_empty.value.evidence["clause"] == "frame_list_is_empty"

    with pytest.raises(MRC.ReviewClipError) as ei_mrc_int:
        MRC.main([f"--frames={frames_dir}", f"--out={rev_out}", "--stills=abc"])
    assert ei_mrc_int.value.evidence["clause"] == "frame_index_not_an_integer"

    with pytest.raises(MRC.ReviewClipError) as ei_mrc_big:
        MRC.main([f"--frames={frames_dir}", f"--out={rev_out}", "--stills=0", "--crop=64"])
    assert ei_mrc_big.value.evidence["clause"] == "crop_exceeds_frame_size"
    assert not rev_out.exists()


# --------------------------------------------------------------------------- F-b5175287


def test_sheet_compose_e13_sheet_and_make_sheet_input_and_path_guards(tmp_path):
    with pytest.raises(SC.SheetPopulationError) as ei_noarg:
        SC.main([])
    assert ei_noarg.value.evidence["clause"] == "sheet_spec_path_missing"

    with pytest.raises(SC.SheetPopulationError) as ei_miss:
        SC.main([str(tmp_path / "missing_spec.json")])
    assert ei_miss.value.evidence["clause"] == "sheet_spec_unreadable"

    list_spec = _write_json(tmp_path / "list_spec.json", [])
    with pytest.raises(SC.SheetPopulationError) as ei_notmap:
        SC.main([str(list_spec)])
    assert ei_notmap.value.evidence["clause"] == "sheet_spec_not_a_mapping"

    empty_rows = _write_json(tmp_path / "empty_rows.json", {"title": "T", "out": str(tmp_path), "rows": []})
    with pytest.raises(SC.SheetPopulationError) as ei_rows:
        SC.main([str(empty_rows)])
    assert ei_rows.value.evidence["clause"] == "sheet_rows_empty"

    missing_keys = _write_json(tmp_path / "no_title.json", {
        "out": str(tmp_path),
        "rows": [{"title": "R", "panels": [{"body": "a.png"}]}],
    })
    with pytest.raises(SC.SheetPopulationError) as ei_mk:
        SC.main([str(missing_keys)])
    assert ei_mk.value.evidence["clause"] == "sheet_spec_missing_keys"

    escape_spec = _write_json(tmp_path / "escape_spec.json", {
        "title": "T", "out": str(tmp_path / "sheet_out"), "filename": "../escape.png",
        "rows": [{"title": "R", "panels": [{"body": "a.png"}]}],
    })
    with pytest.raises(SC.SheetPopulationError) as ei_fn:
        SC.main([str(escape_spec)])
    assert ei_fn.value.evidence["clause"] == "output_name_is_not_a_name"

    with pytest.raises(ME13.E13SheetError) as ei_e13:
        ME13.main([
            "--arm=A2", "--seed=1", f"--frames={tmp_path / 'no_frames'}",
            f"--payload={tmp_path / 'no_payload.json'}", f"--out={tmp_path / 'e13.png'}",
        ])
    assert ei_e13.value.evidence["clause"] == "e13_input_unreadable"

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("control_dir = [unclosed", encoding="utf-8")
    with pytest.raises(MSH.MakeSheetError) as ei_toml:
        MSH.load_dailies_manifest(str(bad_toml))
    assert ei_toml.value.evidence["clause"] == "dailies_manifest_not_toml"

    dailies_escape = _write_json(tmp_path / "dailies.json", {
        "control_dir": str(tmp_path), "frames_dir": str(tmp_path),
        "reference": str(tmp_path / "ref.png"), "meta": str(tmp_path / "meta.json"),
        "out_dir": str(tmp_path / "dailies_out"),
        "gate0_name": "../escape.png",
    })
    with pytest.raises(MSH.MakeSheetError) as ei_de:
        MSH.run_dailies(str(dailies_escape))
    assert ei_de.value.evidence["clause"] == "output_name_is_not_a_name"
    assert not (tmp_path / "dailies_out").exists()


# --------------------------------------------------------------------------- F-de3a338c


def test_measure_smoothness_validates_inputs_fps_and_allow_nan(tmp_path):
    with pytest.raises(MS.SmoothnessInputError) as ei_miss:
        MS.main([f"--a={tmp_path / 'missing.json'}", f"--b={tmp_path / 'b.json'}",
                 f"--out={tmp_path / 'out.json'}"])
    assert ei_miss.value.evidence["clause"] == "smoothness_input_unreadable"

    no_keys = _write_json(tmp_path / "nokeys.json", {"fps": 16})
    good = _write_json(tmp_path / "good.json", _minimal_keypoints(n=5, fps=16.0))
    with pytest.raises(MS.SmoothnessInputError) as ei_mk:
        MS.main([f"--a={no_keys}", f"--b={good}", f"--out={tmp_path / 'out.json'}"])
    assert ei_mk.value.evidence["clause"] == "smoothness_input_missing_keys"

    for bad_fps in (0, -8, float("nan"), float("inf"), True):
        bad_rec = _write_json(tmp_path / "bad_fps.json",
                              _minimal_keypoints(n=5, fps=16.0) | {"fps": bad_fps}
                              if isinstance(bad_fps, (int, bool)) else _minimal_keypoints(n=5))
        if isinstance(bad_fps, float):
            # JSON cannot parse standard NaN in strict producers; inject raw token directly
            raw_doc = _minimal_keypoints(n=5)
            raw_doc["fps"] = bad_fps
            (tmp_path / "bad_fps.json").write_text(json.dumps(raw_doc), encoding="utf-8")
        with pytest.raises(MS.SmoothnessInputError) as ei_fps:
            MS.main([f"--a={tmp_path / 'bad_fps.json'}", f"--b={good}",
                     f"--out={tmp_path / 'out.json'}"])
        assert ei_fps.value.evidence["clause"] == "value_not_finite"


# --------------------------------------------------------------------------- F-ef914bdc


def test_pack_pose_pack_stages_from_motion_before_out_creation(tmp_path, monkeypatch):
    with pytest.raises(PPP.PosePackError) as ei_dir:
        PPP.frame_paths(str(tmp_path / "missing_frames"))
    assert ei_dir.value.evidence["clause"] == "frames_dir_is_not_a_directory"

    out_dir = tmp_path / "pose_out"

    def fake_pipeline(motion, manifest, stage_dir, fps, width, height):
        sticks = Path(stage_dir) / "sticks"
        _write_png(sticks / "00000.png", size=(16, 16), mode="RGBA", colour=(10, 20, 30, 128))
        _write_json(Path(stage_dir) / "keypoints.json", {"fps": fps, "resolution": [width, height]})
        return {"keypoints": str(Path(stage_dir) / "keypoints.json"),
                "sticks": str(sticks), "keypoints_record": {}}

    monkeypatch.setattr(PPP, "from_motion_pipeline", fake_pipeline)
    with pytest.raises(PPP.PosePackError, match=r"carries an alpha channel") as ei_alpha:
        PPP.main([
            "--from-motion=m.json", "--manifest=rig.json", f"--out={out_dir}",
            "--width=16", "--height=16", "--fps=16",
        ])
    assert "alpha" in str(ei_alpha.value).lower()
    assert not out_dir.exists()

    def fake_pipeline_drift(motion, manifest, stage_dir, fps, width, height):
        sticks = Path(stage_dir) / "sticks"
        _write_png(sticks / "00000.png", size=(32, 32))
        _write_json(Path(stage_dir) / "keypoints.json", {"fps": fps, "resolution": [width, height]})
        return {"keypoints": str(Path(stage_dir) / "keypoints.json"),
                "sticks": str(sticks), "keypoints_record": {}}

    monkeypatch.setattr(PPP, "from_motion_pipeline", fake_pipeline_drift)
    with pytest.raises(PPP.PosePackError) as ei_drift:
        PPP.main([
            "--from-motion=m.json", "--manifest=rig.json", f"--out={out_dir}",
            "--width=16", "--height=16", "--fps=16",
        ])
    assert ei_drift.value.evidence["clause"] == "from_motion_stick_size_drift"
    assert not out_dir.exists()


# --------------------------------------------------------------------------- F-fba1fd24


def test_measure_lift_accepts_argv_and_uses_run_tool_main(tmp_path):
    ns = ML.parse_args([
        "--render=r", "--motion=m", "--manifest=man", "--model=mod", "--out=o",
    ])
    assert ns.render == "r"

    src = Path(TOOLS, "measure_lift.py").read_text(encoding="utf-8")
    assert "run_tool_main(main, \"MEASURE_LIFT\")" in src

    proc = subprocess.run(
        [sys.executable, os.path.join(TOOLS, "measure_lift.py"),
         f"--render={tmp_path / 'r'}", f"--motion={tmp_path / 'm'}",
         f"--manifest={tmp_path / 'man'}", f"--model={tmp_path / 'mod'}",
         f"--out={tmp_path / 'o'}", "--fps=0"],
        capture_output=True, text=True, check=False,
        timeout=120,
    )
    assert proc.returncode == 2
    halt_line = [ln for ln in proc.stdout.splitlines() if ln.startswith("MEASURE_LIFT_HALT ")][0]
    payload = json.loads(halt_line.split(" ", 1)[1], parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    assert payload["tool"] == "measure_lift"
    assert payload["gate"] == "DETECT"
    assert payload["evidence"]["clause"] == "source_rate_not_positive"


# --------------------------------------------------------------------------- F-7dd4ae13


def test_encode_stream_png_sequence_normalizes_output_path(tmp_path, monkeypatch):
    frames_dir = tmp_path / "stream_frames"
    _write_png(frames_dir / "00000.png", size=(4, 4), colour=(12, 34, 56))
    seen_cmds = []

    monkeypatch.setattr(EC, "gate_ffmpeg_binary", lambda: None)
    monkeypatch.setattr(EC, "ffmpeg_version", lambda: "ffmpeg version test")
    monkeypatch.chdir(tmp_path)

    rel_out = "-stream.mkv"
    abs_out = os.path.abspath(rel_out)

    def fake_ffmpeg(cmd, **kw):
        seen_cmds.append((list(cmd), dict(kw)))
        if kw.get("subject") == "encode":
            Path(abs_out).write_bytes(b"stub-video")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        return subprocess.CompletedProcess(cmd, 0, bytes([12, 34, 56] * (4 * 4)), b"")

    monkeypatch.setattr(EC, "run_ffmpeg", fake_ffmpeg)
    receipt = EC.encode_stream_png_sequence(str(frames_dir), rel_out, "ffv1-gbrp")

    enc_cmd, enc_kw = seen_cmds[0]
    dec_cmd, _ = seen_cmds[1]
    assert enc_cmd[-1] == abs_out
    assert enc_kw["output_path"] == abs_out
    assert dec_cmd[dec_cmd.index("-i") + 1] == abs_out
    assert receipt["video"] == abs_out
    assert Path(abs_out + ".receipt.json").is_file()

    def failing_ffmpeg(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, b"", b"encode error")

    monkeypatch.setattr(EC, "run_ffmpeg", failing_ffmpeg)
    with pytest.raises(EC.EncodeFailure) as ei_fail:
        EC.encode_stream_png_sequence(str(frames_dir), "-fail.mkv", "ffv1-gbrp")
    assert ei_fail.value.evidence["clause"] == "ffmpeg_refused_the_stream_encode"
    assert ei_fail.value.evidence["out"] == os.path.abspath("-fail.mkv")


# --------------------------------------------------------------------------- F-b6a950cc


def test_make_sheet_guards_manifest_empty_population_and_frames_flag(tmp_path):
    missing_run = tmp_path / "missing_run"
    missing_run.mkdir()
    with pytest.raises(MSH.MakeSheetError) as ei_miss:
        MSH.build_sheet(str(missing_run))
    assert ei_miss.value.evidence["clause"] == "run_manifest_unreadable"

    bad_run = tmp_path / "bad_run"
    bad_run.mkdir()
    (bad_run / "manifest.json").write_text("{bad json", encoding="utf-8")
    with pytest.raises(MSH.MakeSheetError) as ei_bad_json:
        MSH.build_sheet(str(bad_run))
    assert ei_bad_json.value.evidence["clause"] == "run_manifest_unreadable"

    invalid_run = tmp_path / "invalid_run"
    _write_json(invalid_run / "manifest.json", {"unexpected": 1})
    with pytest.raises(MSH.MakeSheetError) as ei_invalid:
        MSH.build_sheet(str(invalid_run))
    assert ei_invalid.value.evidence["clause"] == "run_manifest_invalid"

    zero_frames_run = tmp_path / "zero_frames_run"
    _write_json(zero_frames_run / "manifest.json", {"frame_count": 0, "channel_dirs": ["depth"]})
    (zero_frames_run / "depth").mkdir()
    with pytest.raises(MSH.MakeSheetError) as ei_frames:
        MSH.build_sheet(str(zero_frames_run))
    assert ei_frames.value.evidence["clause"] == "sheet_frames_empty"

    no_chan_run = tmp_path / "no_chan_run"
    _write_json(no_chan_run / "manifest.json", {"frame_count": 2, "channel_dirs": ["missing_chan"]})
    with pytest.raises(MSH.MakeSheetError) as ei_chan:
        MSH.build_sheet(str(no_chan_run))
    assert ei_chan.value.evidence["clause"] == "sheet_channels_empty"

    out_dir = tmp_path / "sheet_out"
    with pytest.raises(MSH.MakeSheetError) as ei_flag:
        MSH.main([f"--run={no_chan_run}", f"--out={out_dir / 'sheet.png'}", "--frames=0,bad"])
    assert ei_flag.value.evidence["clause"] == "frames_flag_not_integers"
    assert not out_dir.exists()


# --------------------------------------------------------------------------- F-2b4aa918


@pytest.mark.parametrize("bad_scale", ["nan", "inf", "-inf", "0", "-0.5"])
def test_pick_and_startframe_sheets_require_finite_positive_scale(tmp_path, bad_scale):
    frames_dir = tmp_path / "frames"
    _write_png(frames_dir / "00000.png", size=(32, 24))
    _write_png(frames_dir / "00001.png", size=(32, 24))

    pick_out_dir = tmp_path / "pick_out"
    with pytest.raises(MPS.PickSheetError) as ei_pick:
        MPS.main([
            f"--frames={frames_dir}", "--at=0,1", "--target=64x48",
            "--visible-rows=0,24", f"--scale={bad_scale}",
            f"--out={pick_out_dir / 'pick.png'}",
        ])
    assert ei_pick.value.evidence["clause"] == "value_not_finite"
    assert not pick_out_dir.exists()

    start_png = _write_png(tmp_path / "start.png", size=(32, 24))
    meta_path = _write_json(tmp_path / "meta.json", {"experiment": "T"})
    sf_out_dir = tmp_path / "sf_out"
    with pytest.raises(SFS.SheetPopulationError) as ei_sf:
        SFS.main([
            f"--start={start_png}", f"--frames={frames_dir}",
            f"--meta={meta_path}", "--at=0,1", f"--scale={bad_scale}",
            f"--out={sf_out_dir / 'sf.png'}",
        ])
    assert ei_sf.value.evidence["clause"] == "value_not_finite"
    assert not sf_out_dir.exists()


def test_pick_and_startframe_build_validate_scale_and_no_stranded_outdir(tmp_path):
    frames_dir = tmp_path / "frames"
    _write_png(frames_dir / "00000.png", size=(32, 24))
    start_png = _write_png(tmp_path / "start.png", size=(32, 24))
    meta_path = _write_json(tmp_path / "meta.json", {"experiment": "T"})

    with pytest.raises(MPS.PickSheetError) as ei_pick_build:
        MPS.build([], {}, scale=float("nan"))
    assert ei_pick_build.value.evidence["clause"] == "value_not_finite"

    with pytest.raises(SFS.SheetPopulationError) as ei_sf_build:
        SFS.build(str(start_png), [str(frames_dir / "00000.png")], [0], {"experiment": "T"}, scale=0.0)
    assert ei_sf_build.value.evidence["clause"] == "value_not_finite"

    stranded_dir = tmp_path / "stranded_sf"
    with pytest.raises(SFS.SheetPopulationError, match=r"are not among them"):
        SFS.main([
            f"--start={start_png}", f"--frames={frames_dir}",
            f"--meta={meta_path}", "--at=99", "--scale=0.5",
            f"--out={stranded_dir / 'sf.png'}",
        ])
    assert not stranded_dir.exists()
