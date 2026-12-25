"""Unit and CLI tests for armature_core.wan22_local_driver (Split-Expert Wan 2.2 A14B)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from armature_core import cli
from armature_core import wan22_local_driver as W22
from conftest import REPO, TOOLS, load_ok_payload


def test_frame_spec_validation_enforces_16px_and_4n_plus_1_bounds() -> None:
    for length in (5, 81, 129, 161):
        spec = W22.validate_wan22_frame_spec(832, 480, length, steps=4, split_step=2)
        assert spec["length"] == length

    # Invalid frame count 80 (not 4n+1), width not div by 16, height <= 0, bad split_step
    for kwargs in (
        {"width": 832, "height": 480, "length": 80},
        {"width": 832, "height": 480, "length": 4},
        {"width": 830, "height": 480, "length": 81},
        {"width": 832, "height": 0, "length": 81},
        {"width": 832, "height": 480, "length": 81, "steps": 4, "split_step": 4},
        {"width": 832, "height": 480, "length": 81, "steps": 1, "split_step": 0},
        {"width": True, "height": 480, "length": 81},
    ):
        with pytest.raises(W22.Wan22DriverError) as exc:
            W22.validate_wan22_frame_spec(**kwargs)
        assert exc.value.evidence["clause"] == "wan22_invalid_frame_spec"


def test_graph_builders_and_emit_bundle_defaults_t2v_shift8_and_i2v_shift5() -> None:
    t2v_hi = W22.build_t2v_high_graph("walking figure")
    assert t2v_hi["7"]["inputs"]["shift"] == 8.0
    assert t2v_hi["13"]["class_type"] == "SaveLatent"

    t2v_lo = W22.build_t2v_low_graph("walking figure", "lat.latent")
    assert t2v_lo["8"]["inputs"]["shift"] == 8.0
    assert t2v_lo["11"]["class_type"] == "LoadLatent"
    assert t2v_lo["14"]["class_type"] == "VAEDecodeTiled"

    i2v_hi = W22.build_i2v_high_graph("start.png", "spider walking")
    assert i2v_hi["7"]["inputs"]["shift"] == 5.0
    assert i2v_hi["11"]["inputs"]["image"] == "start.png"

    i2v_lo = W22.build_i2v_low_graph("start.png", "spider walking", "lat.latent")
    assert i2v_lo["8"]["inputs"]["shift"] == 5.0

    # Bundle: t2v_10s has pass 1 shift=8.0 (T2V) and pass 2 shift=5.0 (I2V bridge), 161 frames
    b10 = W22.emit_split_expert_bundle("t2v_10s", "full body walk cycle", length=81)
    assert b10["expected_frames"] == 161
    assert b10["cfg1_ignores_negative_prompt"] is True
    assert len(b10["passes"]) == 2
    assert b10["passes"][0]["shift"] == 8.0
    assert b10["passes"][1]["shift"] == 5.0

    # Bundle: i2v uses shift=5.0
    b_i2v = W22.emit_split_expert_bundle("i2v", "full body walk", start_image="seed.png")
    assert b_i2v["passes"][0]["shift"] == 5.0
    assert b_i2v["expected_frames"] == 81

    # Refusal clauses
    with pytest.raises(W22.Wan22DriverError) as exc_mode:
        W22.emit_split_expert_bundle("bad_mode", "prompt")
    assert exc_mode.value.evidence["clause"] == "wan22_invalid_mode"

    with pytest.raises(W22.Wan22DriverError) as exc_img:
        W22.emit_split_expert_bundle("i2v", "prompt", start_image="   ")
    assert exc_img.value.evidence["clause"] == "wan22_missing_start_image"


def test_split_expert_driver_mock_http_t2v_i2v_10s_and_error_handling(tmp_path: Path) -> None:
    comfy_root = tmp_path / "comfy"
    (comfy_root / "input").mkdir(parents=True)
    (comfy_root / "output" / "latents").mkdir(parents=True)
    start_img = tmp_path / "seed.png"
    start_img.write_bytes(b"PNGDATA")

    calls: list[tuple[str, str]] = []
    counter = {"n": 0}

    def fake_http(method: str, path: str, payload, timeout: float):
        calls.append((method, path))
        if path == "/system_stats":
            return {"system": {"comfyui_version": "0.49"}, "devices": [{"name": "MockGPU"}]}
        if path == "/free":
            return {}
        if path == "/prompt":
            counter["n"] += 1
            pid = f"p{counter['n']}"
            wf = payload["prompt"]
            # Check whether this is a high-noise SaveLatent or low-noise SaveImage graph
            if any(n.get("class_type") == "SaveLatent" for n in wf.values()):
                lat_file = comfy_root / "output" / "latents" / f"{pid}.latent"
                lat_file.write_bytes(b"LATENT")
                fake_http._outputs[pid] = {
                    "13": {"latents": [{"subfolder": "latents", "filename": f"{pid}.latent"}]}
                }
            else:
                imgs = []
                for i in range(3):
                    fn = f"{pid}_f{i:02d}.png"
                    (comfy_root / "output" / fn).write_bytes(b"FRAME")
                    imgs.append({"subfolder": "", "filename": fn})
                fake_http._outputs[pid] = {"15": {"images": imgs}}
            return {"prompt_id": pid}
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            return {pid: {"status": {"status_str": "success"}, "outputs": fake_http._outputs[pid]}}
        raise AssertionError(f"unexpected path {path}")

    fake_http._outputs = {}

    encoded_counts: list[int] = []

    def fake_encode(frames: list[Path], out_mp4: Path, fps: int) -> Path:
        encoded_counts.append(len(frames))
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        out_mp4.write_bytes(b"MP4")
        return out_mp4

    # 1. t2v_10s chains 2 passes (3 frames + 3-1 = 5 frames) and calls /free after each stage
    r_t2v = W22.run_wan22_generation(
        "t2v_10s",
        "walk",
        output_mp4=tmp_path / "out_t2v.mp4",
        comfy_root=comfy_root,
        cleanup_raw_frames=True,
        encode_fn=fake_encode,
        http_fn=fake_http,
        sleep_fn=lambda _s: None,
        poll_s=0.0,
        settle_s=0.0,
    )
    assert r_t2v["raw_frames"] == 5
    assert encoded_counts[-1] == 5
    assert sum(1 for m, p in calls if p == "/free") == 4

    # 2. i2v_10s chains 2 passes cleanly
    r_i2v = W22.run_wan22_generation(
        "i2v_10s",
        "spider",
        output_mp4=tmp_path / "out_i2v.mp4",
        comfy_root=comfy_root,
        start_image=start_img,
        encode_fn=fake_encode,
        http_fn=fake_http,
        sleep_fn=lambda _s: None,
        poll_s=0.0,
        settle_s=0.0,
    )
    assert r_i2v["raw_frames"] == 5

    # 3. Missing start image for i2v raises wan22_missing_start_image
    with pytest.raises(W22.Wan22DriverError) as exc_si:
        W22.run_wan22_generation(
            "i2v",
            "spider",
            output_mp4=tmp_path / "bad.mp4",
            comfy_root=comfy_root,
            start_image=tmp_path / "missing.png",
            http_fn=fake_http,
            sleep_fn=lambda _s: None,
            poll_s=0.0,
        )
    assert exc_si.value.evidence["clause"] == "wan22_missing_start_image"

    # 4. Invalid mode in run_wan22_generation
    with pytest.raises(W22.Wan22DriverError) as exc_im:
        W22.run_wan22_generation(
            "bad", "p", output_mp4=tmp_path / "x.mp4", comfy_root=comfy_root, http_fn=fake_http
        )
    assert exc_im.value.evidence["clause"] == "wan22_invalid_mode"

    # 5. ComfyUI error paths (timeout, no prompt_id, status error, missing latent)
    with pytest.raises(W22.Wan22DriverError) as exc_to:
        W22.wait_for_comfy(
            max_attempts=2,
            poll_s=0.0,
            http_fn=lambda *_a: (_ for _ in ()).throw(OSError("down")),
            sleep_fn=lambda _s: None,
        )
    assert exc_to.value.evidence["clause"] == "wan22_comfy_error"

    with pytest.raises(W22.Wan22DriverError) as exc_nopid:
        W22.run_prompt({}, "lbl", poll_s=0.0, http_fn=lambda *_a: {}, sleep_fn=lambda _s: None)
    assert exc_nopid.value.evidence["clause"] == "wan22_comfy_error"

    def err_http(method, path, payload, timeout):
        if path == "/prompt":
            return {"prompt_id": "err1"}
        return {"err1": {"status": {"status_str": "error", "messages": ["oom"]}}}

    with pytest.raises(W22.Wan22DriverError) as exc_err:
        W22.run_prompt({}, "lbl", poll_s=0.0, http_fn=err_http, sleep_fn=lambda _s: None)
    assert exc_err.value.evidence["clause"] == "wan22_comfy_error"

    def empty_lat_http(method, path, payload, timeout):
        if path == "/prompt":
            return {"prompt_id": "nl1"}
        return {"nl1": {"status": {"status_str": "success"}, "outputs": {}}}

    with pytest.raises(W22.Wan22DriverError) as exc_nl:
        W22.run_split_t2v("p", comfy_root=comfy_root, http_fn=empty_lat_http, poll_s=0.0, settle_s=0.0)
    assert exc_nl.value.evidence["clause"] == "wan22_comfy_error"

    with pytest.raises(W22.Wan22DriverError) as exc_nli:
        W22.run_split_i2v("s.png", "p", comfy_root=comfy_root, http_fn=empty_lat_http, poll_s=0.0, settle_s=0.0)
    assert exc_nli.value.evidence["clause"] == "wan22_comfy_error"


def test_http_json_and_encode_frames_to_mp4(tmp_path: Path, monkeypatch) -> None:
    # Real stdlib localhost HTTP round-trip for http_json
    class _H(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            return

        def do_GET(self):
            body = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        res = W22.http_json(f"http://127.0.0.1:{srv.server_port}", "GET", "/ping")
        assert res == {"ok": True}
    finally:
        srv.shutdown()
        srv.server_close()

    # Missing ffmpeg raises wan22_ffmpeg_missing
    monkeypatch.delenv("ARMATURE_FFMPEG", raising=False)
    monkeypatch.setattr(W22.shutil, "which", lambda _name: None)
    with pytest.raises(W22.Wan22DriverError) as exc_ff:
        W22.encode_frames_to_mp4([], tmp_path / "out.mp4")
    assert exc_ff.value.evidence["clause"] == "wan22_ffmpeg_missing"

    # Mocked ffmpeg happy path
    f0 = tmp_path / "a.png"
    f0.write_bytes(b"PNG")
    ran = {}

    def fake_run(cmd, **kw):
        ran["cmd"] = cmd
        Path(cmd[-1]).write_bytes(b"MP4")

    monkeypatch.setattr(W22.subprocess, "run", fake_run)
    out = W22.encode_frames_to_mp4([f0], tmp_path / "vid.mp4", ffmpeg_bin="fake_ffmpeg")
    assert out.is_file()
    assert ran["cmd"][0] == "fake_ffmpeg"


def test_cli_wan22_emit_graph_subcommand(tmp_path: Path, capsys) -> None:
    out_json = tmp_path / "graph.json"
    rc = cli.main(["wan22", "emit-graph", "--mode", "t2v_10s", "--out", str(out_json)])
    out = capsys.readouterr().out
    assert rc == 0
    ok = load_ok_payload(out, "WAN22_OK")
    assert ok["expected_frames"] == 161
    assert ok["passes"] == 2
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["passes"][0]["shift"] == 8.0
    assert saved["passes"][1]["shift"] == 5.0

    rc_j = cli.main(["wan22", "emit-graph", "--mode", "i2v", "--json"])
    assert rc_j == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["passes"][0]["shift"] == 5.0

    # Invalid 4n+1 length halts cleanly at exit 2
    rc_bad = cli.main(["wan22", "emit-graph", "--mode", "t2v", "--length", "80"])
    out_bad = capsys.readouterr().out
    assert rc_bad == 2
    assert "WAN22_HALT " in out_bad
    halt_bad = json.loads(out_bad.split("WAN22_HALT ", 1)[1])
    assert halt_bad["evidence"]["clause"] == "wan22_invalid_frame_spec", halt_bad
    assert "4n+1" in halt_bad["message"], halt_bad

    # Real subprocess check
    proc = subprocess.run(
        [sys.executable, "-m", "armature_core.cli", "wan22", "emit-graph", "--mode", "t2v"],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": TOOLS},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert load_ok_payload(proc.stdout, "WAN22_OK")["expected_frames"] == 81
