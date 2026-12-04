"""The T2V fetcher's andons — the order discriminator, the downloader, and the command.

Wave 3, F-2770135b / F-f7ba7452. The module docstring calls the 7.6x array-order vs
hash-order discriminator *the only evidence in the run directory that the order is right*
and then never compared it to anything: `main` wrote it to `frame_order_evidence.json`,
printed the ratio inside the FETCH_T2V_OK line, and returned 0. The zero-length-frame check
three lines above it raises, so the file already knew the difference between reporting and
gating. A shuffled clip would be written, FETCH_T2V_OK printed, and a ratio near 1.0 noticed
only if a human opened the JSON.

The second defect is in the same file's downloader: `curl.exe -sSL -o $x.out $x.url` put a
value read straight out of an operator-pasted dump in OPTION position with no `--`
terminator, and the sibling `fetch_run.py` had one.

Every fixture here asks docs/engineering-rules.md#fixture-falsification-question's question of a fixture — what would this look like if
the code were wrong in the specific way this check exists to catch — so the ratios below
are E09's own measured numbers on one side and their degenerate cases on the other.
"""

import json
import os
import subprocess

import pytest

from conftest import TOOLS, load_ok_payload  # noqa: F401
import fetch_t2v_run as T


#: E09's probe: 0.703 in the results-array order, 5.314 sorted by content hash, 7.6x apart.
E09_ARRAY, E09_HASH = 0.703, 5.314


def _ev(array_mean, hash_mean):
    return {"results_array_order": {"mean": array_mean},
            "hash_sorted_order": {"mean": hash_mean}}


# ------------------------------------------------------------------ the order discriminator


def test_e09s_own_measurement_passes_the_gate():
    ev = T.gate_order_evidence(_ev(E09_ARRAY, E09_HASH))
    assert ev["ratio"] == pytest.approx(E09_HASH / E09_ARRAY)
    assert "verdict" in ev


def test_two_orderings_that_agree_do_not_print_fetch_ok():
    """The defect. A hash-sorted permutation that differences the SAME as the array order
    is a run whose order this tool cannot vouch for, and the docstring says so — while the
    code printed FETCH_T2V_OK and exit 0."""
    with pytest.raises(T.FetchHalt) as exc:
        T.gate_order_evidence(_ev(2.0, 2.0))
    assert "FETCH_ORDER_UNVOUCHED" in str(exc.value)
    assert exc.value.evidence["ratio"] == pytest.approx(1.0)


def test_a_hash_order_that_is_tighter_than_the_array_order_halts():
    """The inverted case: the array order is the WORSE ordering. Nothing in the old code
    could tell this apart from the good one."""
    with pytest.raises(T.FetchHalt,
                       match=r"\[FETCH\] FETCH_ORDER_UNVOUCHED: differencing the"):
        T.gate_order_evidence(_ev(5.314, 0.703))


def test_an_undefined_ratio_halts_rather_than_reporting_null():
    """`main` divided by the array mean and wrote `None` when it was zero — a null in the
    FETCH_T2V_OK line rather than a halt. All-identical frames decide nothing."""
    with pytest.raises(T.FetchHalt) as exc:
        T.gate_order_evidence(_ev(0.0, 0.0))
    assert exc.value.evidence["ratio"] is None


def test_the_boundary_is_the_sign_of_the_comparison_not_an_invented_floor():
    """No calibrated floor for this ratio has been measured on any provider, so the gate
    may not carry a magnitude: a pass condition invented while looking at the results it
    judges is the thing docs/engineering-rules.md#diagnostics-versus-gates forbids. Just above 1 passes; just below refuses."""
    assert T.gate_order_evidence(_ev(1.0, 1.0001))["ratio"] > 1.0
    with pytest.raises(T.FetchHalt,
                       match=r"\[FETCH\] FETCH_ORDER_UNVOUCHED: differencing the"):
        T.gate_order_evidence(_ev(1.0, 0.9999))


# ------------------------------------------------------------------ the downloader


def _jobs(tmp_path, n=2):
    return [{"url": f"-oevil{i}", "cloud_name": f"{i:064x}.png", "array_index": i,
             "out": os.path.join(str(tmp_path), "lossless", f"{i:05d}.png")}
            for i in range(n)]


def _stub_pwsh(monkeypatch, seen, returncode=0, code=0):
    """A downloader stub that records the command AND writes the per-job exit record.

    Wave 14 (F-a3ba416b): this fetcher no longer builds a command of its own — it calls
    `fetch_run.download`, whose gate refuses a run with no per-job exit record, because a
    `foreach` loop's process code reports only the LAST job (measured on this rig). A stub
    that writes nothing is a downloader that observed nothing, and that is now a halt.
    """
    import fetch_run as F

    def fake_run(cmd, **kw):
        seen["cmd"] = list(cmd)
        seen["env"] = kw.get("env") or {}
        env = seen["env"]
        with open(env[F.MANIFEST_ENV], encoding="utf-8") as fh:
            jobs = json.load(fh)
        target = env.get(F.EXITS_ENV)
        if target and returncode == 0:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                json.dump([{"out": j["out"], "code": code, "message": ""} for j in jobs], fh)
        return subprocess.CompletedProcess(cmd, returncode, "", "")

    monkeypatch.setattr(T.subprocess, "run", fake_run)
    return seen


def test_the_url_sits_behind_a_terminator_and_errors_are_visible(tmp_path, monkeypatch):
    """A dump entry whose url begins with a dash is read by curl as an option, and both
    -o and -K (read a config file) are reachable that way.

    Wave 14 (F-a3ba416b): the terminator is `fetch_run`'s now, because this fetcher calls
    the sibling's downloader instead of building a second command string. The property is
    still asserted HERE, on the command this fetcher's `download` actually causes to run —
    a claim about the sibling checked from this side, not assumed."""
    seen = _stub_pwsh(monkeypatch, {})
    T.download(_jobs(tmp_path), out=str(tmp_path))
    script = seen["cmd"][-1]
    assert "-- $_.url" in script, script
    assert "--fail-with-body" in script, script
    assert "$LASTEXITCODE" in script, (
        "the per-job exit this fetcher was left without; a foreach loop's process code "
        "reports only the last job")


def test_the_manifest_path_never_reaches_the_command_string(tmp_path, monkeypatch):
    """Same quoting defect as fetch_run.py's: an apostrophe in the path closed the
    single-quoted literal. The path travels in the environment instead."""
    seen = _stub_pwsh(monkeypatch, {})
    odd = tmp_path / "it's a run"
    (odd / "lossless").mkdir(parents=True)
    jobs = [{"url": "https://example.invalid/0.png", "cloud_name": "a.png",
             "array_index": 0, "out": str(odd / "lossless" / "00000.png")}]
    T.download(jobs, out=str(odd))
    assert str(odd) not in " ".join(seen["cmd"])
    assert T.MANIFEST_ENV in seen["cmd"][-1]
    assert seen["env"][T.MANIFEST_ENV].endswith("_urls.json")


def test_a_downloader_that_exits_nonzero_raises_with_its_output(tmp_path, monkeypatch):
    monkeypatch.setattr(T.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 7, "", "boom"))
    with pytest.raises(T.FetchHalt) as exc:
        T.download(_jobs(tmp_path))
    assert exc.value.evidence["returncode"] == 7
    assert "boom" in exc.value.evidence["stderr"]


# ------------------------------------------------------------------ the plan


def test_a_source_node_this_graph_does_not_emit_halts():
    """Wave 6, F-e3af7342: this raised a bare `SystemExit`, which carries no gate id, no
    evidence dict, and walks straight past any caller catching `GateFailure`. The sibling
    `fetch_run.plan` raises a typed FetchHalt for the same clause."""
    with pytest.raises(T.FetchHalt,
                       match=r"\[FETCH\] unexpected source node 99; this graph emits only"):
        T.plan([{"source_node_id": 99, "filename": "a.png", "url": "https://example.invalid/u"}], "out")


def test_the_array_position_is_the_frame_index():
    results = [{"source_node_id": 70, "filename": f"{i:064x}.png", "url": f"https://example.invalid/u{i}"}
               for i in range(3)]
    jobs = T.plan(results, "out")
    assert [j["array_index"] for j in jobs] == [0, 1, 2]
    assert [os.path.basename(j["out"]) for j in jobs] == [
        "00000.png", "00001.png", "00002.png"]


# ------------------------------------------------------------------ main, end to end


def _run_main(tmp_path, monkeypatch, ev):
    results = [{"source_node_id": 70, "filename": f"{i:064x}.png", "url": f"https://example.invalid/u{i}"}
               for i in range(3)]
    dump = tmp_path / "dump.json"
    dump.write_text(json.dumps({"results": results}), encoding="utf-8")

    def fake_download(jobs, out=None):   # `out` since wave 14 (F-a3ba416b)
        for j in jobs:
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            with open(j["out"], "wb") as fh:
                fh.write(T.PNG_SIGNATURE)
        return None, _exits_receipt(jobs)   # wave 22, F-894dffb2

    monkeypatch.setattr(T, "download", fake_download)
    monkeypatch.setattr(T, "order_evidence", lambda out: ev)
    return T.main([f"--dump={dump}", f"--out={tmp_path / 'run'}"])


def test_main_prints_fetch_ok_when_the_order_evidence_supports_the_order(
        tmp_path, monkeypatch, capsys):
    rc = _run_main(tmp_path, monkeypatch, _ev(E09_ARRAY, E09_HASH))
    assert rc == 0
    assert "FETCH_T2V_OK" in capsys.readouterr().out


def test_main_does_not_print_fetch_ok_on_an_unvouched_order(tmp_path, monkeypatch, capsys):
    """The whole finding in one fixture: the frames are all present and non-empty, every
    count is right, and the only thing wrong is that the order cannot be vouched for."""
    with pytest.raises(T.FetchHalt,
                       match=r"\[FETCH\] FETCH_ORDER_UNVOUCHED: differencing the"):
        _run_main(tmp_path, monkeypatch, _ev(2.0, 2.0))
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_the_evidence_file_is_still_written_when_the_order_gate_fires(
        tmp_path, monkeypatch):
    """The halt must leave the evidence behind. A gate that deletes what fired it makes
    the next session re-run a paid generation to see it."""
    with pytest.raises(T.FetchHalt,
                       match=r"\[FETCH\] FETCH_ORDER_UNVOUCHED: differencing the"):
        _run_main(tmp_path, monkeypatch, _ev(2.0, 2.0))
    p = tmp_path / "run" / "frame_order_evidence.json"
    assert p.exists()
    assert json.loads(p.read_text(encoding="utf-8"))["results_array_order"]["mean"] == 2.0


def test_a_zero_length_frame_still_halts(tmp_path, monkeypatch, capsys):
    results = [{"source_node_id": 70, "filename": "a.png", "url": "https://example.invalid/u"}]
    dump = tmp_path / "dump.json"
    dump.write_text(json.dumps({"results": results}), encoding="utf-8")

    def fake_download(jobs, out=None):   # `out` since wave 14 (F-a3ba416b)
        for j in jobs:
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            open(j["out"], "wb").close()
        return None, _exits_receipt(jobs)   # wave 22, F-894dffb2

    monkeypatch.setattr(T, "download", fake_download)
    monkeypatch.setattr(T, "order_evidence", lambda out: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        T.main([f"--dump={dump}", f"--out={tmp_path / 'run'}"])
    # Wave 6: the zero-length clause now fires inside the shared `verify_downloads` andon,
    # above the sha256 manifest rather than below it, so the halt names the planned file.
    assert "zero length" in str(exc.value)
    assert [os.path.basename(p) for p in exc.value.evidence["empty"]] == ["00000.png"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


# ------------------------------------- the plan-to-disk andon (wave 6, F-7e59f719/F-e3af7342)


def _dump_of(tmp_path, n_frames=3, video=False):
    results = [{"source_node_id": 70, "filename": f"{i:064x}.png", "url": f"https://example.invalid/u{i}"}
               for i in range(n_frames)]
    if video:
        results.append({"source_node_id": 81, "filename": "clip.mp4", "url": "https://example.invalid/uv"})
    dump = tmp_path / "dump.json"
    dump.write_text(json.dumps({"results": results}), encoding="utf-8")
    return dump


def _body_for(path):
    """Bytes that satisfy `fetch_run.CONTENT_SIGNATURES` for this path's suffix.

    Wave 18 (F-0124c714). This stub wrote `PNG_SIGNATURE` into every planned output, the
    `donor<ext>` VIDEO job included, because the content clause read only `.png` — the very
    gap `download`'s docstring named in prose and this wave closed. The clause reaches every
    planned suffix now, so the stand-in lands what a downloader would.
    """
    import fetch_run as F

    suffix = os.path.splitext(path)[1].lower()
    rules = F.CONTENT_SIGNATURES.get(suffix)
    if rules is None:
        return b"\x00\x01\x02\x03 arbitrary bytes for a suffix with no signature"
    body = bytearray(b"\x00" * 32)
    for offset, magic, _name in rules:
        body[offset:offset + len(magic)] = magic
    return bytes(body)


#: What `fetch_t2v_run.download` HANDS BACK — `(proc, gate_exits)`, where `gate_exits` is
#: `fetch_run.download`'s Gate FETCH receipt for the per-job download exits. A stub that
#: returns `None` is a stub of a function this tool does not have: `download` has returned
#: the pair since wave 14 (F-a3ba416b) and `main` DISCARDED it, which is the wave-22 finding
#: F-894dffb2 — the FETCH_T2V_OK line and the run directory carried no record that the
#: per-job exit gate had run at all, on the fetcher whose own docstring explains that the
#: pwsh process code cannot see a failed curl in a `-Parallel` runspace and that the per-job
#: record is therefore the only evidence the gate decides on. `main` binds the pair now, so
#: these fixtures return it.
def _exits_receipt(jobs):
    return {"gate": "FETCH", "clause": "downloader_job_exits",
            "record": "download_exits.json", "jobs": len(jobs),
            "n_recorded": len(jobs), "n_unrecorded": 0,
            "verdict": (f"{len(jobs)} download(s), each recording its own exit, "
                        f"all zero")}


def _writer(skip=(), monkeypatch=None):
    def fake_download(jobs, out=None):   # `out` since wave 14 (F-a3ba416b)
        for j in jobs:
            if os.path.basename(j["out"]) in skip:
                continue
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            with open(j["out"], "wb") as fh:
                fh.write(_body_for(j["out"]))
        return None, _exits_receipt(jobs)   # wave 22, F-894dffb2 — see `_exits_receipt`
    return fake_download


def test_a_stale_frame_from_a_previous_run_halts_rather_than_being_counted(
        tmp_path, monkeypatch, capsys):
    """The finding. `frames` came from `os.listdir(lossless)`, so a 4-frame dump fetched
    into an --out whose lossless/ already held one 00009.png from an earlier, longer run
    printed FETCH_T2V_OK {"frames": 5} and returned 0 — with the stale frame in the sha256
    manifest, differenced by BOTH arms of Gate ORDER, and `_hash_name` falling back to its
    local basename for it, so the hash-sorted arm was a mix of cloud hashes and filenames."""
    out = tmp_path / "run"
    (out / "lossless").mkdir(parents=True)
    (out / "lossless" / "00009.png").write_bytes(b"\x89PNG\r\n")
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        # --resume: skip output_already_exists without deleting prior files so verify catches strays
        T.main([f"--dump={_dump_of(tmp_path, 4)}", f"--out={out}", "--resume"])
    assert [os.path.basename(p) for p in exc.value.evidence["extra"]] == ["00009.png"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_a_planned_frame_that_never_landed_halts(tmp_path, monkeypatch, capsys):
    """Measured on today's tree: frame index 3 never landing printed FETCH_T2V_OK
    {"frames": 4} with 00000,00001,00002,00004 differenced AS IF CONSECUTIVE and Gate
    ORDER reporting a healthy 1.75x."""
    monkeypatch.setattr(T, "download", _writer(skip=("00003.png",)))
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        T.main([f"--dump={_dump_of(tmp_path, 5)}", f"--out={tmp_path / 'run'}"])
    assert [os.path.basename(p) for p in exc.value.evidence["missing"]] == ["00003.png"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_the_video_job_that_never_landed_halts(tmp_path, monkeypatch, capsys):
    """The VIDEO job was never checked at all — not for presence, not for length."""
    monkeypatch.setattr(T, "download", _writer(skip=("donor.mp4",)))
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        T.main([f"--dump={_dump_of(tmp_path, 3, video=True)}", f"--out={tmp_path / 'run'}"])
    assert [os.path.basename(p) for p in exc.value.evidence["missing"]] == ["donor.mp4"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_a_complete_fetch_still_prints_fetch_ok(tmp_path, monkeypatch, capsys):
    """The mutation that must NOT fire any of the three clauses."""
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    rc = T.main([f"--dump={_dump_of(tmp_path, 3, video=True)}", f"--out={tmp_path / 'run'}"])
    assert rc == 0
    line = load_ok_payload(capsys.readouterr().out, "FETCH_T2V_OK")
    assert line["frames"] == 3


def test_the_frame_population_comes_from_the_plan(tmp_path, monkeypatch):
    """`frames` is built from `plan()`, never from a directory listing."""
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    out = tmp_path / "run"
    T.main([f"--dump={_dump_of(tmp_path, 3)}", f"--out={out}"])
    manifest = json.loads((out / "lossless_manifest.json").read_text(encoding="utf-8"))
    assert sorted(manifest) == ["00000.png", "00001.png", "00002.png"]


def test_an_unexpected_source_node_raises_a_typed_halt_with_evidence():
    """It raised `SystemExit` with a bare string where the sibling `fetch_run.plan` raises
    a typed FetchHalt with an evidence dict — and a SystemExit walks straight past any
    caller catching GateFailure."""
    with pytest.raises(T.FetchHalt) as exc:
        T.plan([{"source_node_id": 99, "filename": "a.png", "url": "https://example.invalid/u"}], "out")
    assert exc.value.evidence["unexpected_node"] == "99"
    assert exc.value.evidence["known"] == [T.LOSSLESS_NODE, T.VIDEO_NODE]


def test_both_downloaders_shell_to_the_same_interpreter(tmp_path, monkeypatch):
    """The comment above `download` claims "Same fix, same day, as fetch_run.py's" while
    one shelled to `powershell` (Windows PowerShell 5.1) and the other to `pwsh` (the only
    cross-platform one). A claim of sameness is checked here rather than asserted there,
    and the two tools now share ONE FetchHalt and ONE plan-to-disk andon."""
    import fetch_run as F

    seen = _stub_pwsh(monkeypatch, {})
    T.download(_jobs(tmp_path, 1), out=str(tmp_path))
    assert seen["cmd"][0] == "pwsh"
    assert T.FetchHalt is F.FetchHalt, "one FetchHalt, not two"
    assert T.verify_downloads is F.verify_downloads, "one plan-to-disk andon, not two"
    # Wave 14, F-a3ba416b: one DOWNLOADER as well. The comment this test was written for
    # claimed sameness while the two shapes differed; there is one shape now, and the
    # sibling's is it.
    assert T.fetch_download is F.download, "one downloader, not two"


# ---- the sweep reaches the --out ROOT too (wave 8, F-d85dafd9, the sibling's half)


def test_a_stale_donor_video_in_the_out_root_halts(tmp_path, monkeypatch, capsys):
    """`fetch_t2v_run` passed the single lossless directory and left `donor<ext>` in the
    root unswept for the same reason `fetch_run` left the video tap unswept: `directories`
    named only the mapped frame subdirectory. A re-fetch into a used `--out` therefore left
    a prior run's donor in place, and a downstream measurement would be taken on a
    population that is not this run while the receipt read green."""
    out = tmp_path / "run"
    out.mkdir(parents=True)
    (out / "donor.webm").write_bytes(b"\x1a\x45\xdf\xa3")
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        T.main([f"--dump={_dump_of(tmp_path, 3, video=True)}", f"--out={out}", "--resume"])
    assert [os.path.basename(p) for p in exc.value.evidence["extra"]] == ["donor.webm"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_a_stale_differently_cased_frame_halts_here_too(tmp_path, monkeypatch, capsys):
    """Case-insensitive, the way `encode_control` and `invert_frames` read the same
    directory. One population rule across the producer andon and its consumers."""
    out = tmp_path / "run"
    (out / "lossless").mkdir(parents=True)
    (out / "lossless" / "00009.PNG").write_bytes(b"\x89PNG\r\n")
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    with pytest.raises(T.FetchHalt) as exc:
        T.main([f"--dump={_dump_of(tmp_path, 3)}", f"--out={out}", "--resume"])
    assert [os.path.basename(p) for p in exc.value.evidence["extra"]] == ["00009.PNG"]
    assert "FETCH_T2V_OK" not in capsys.readouterr().out


def test_the_tools_own_manifests_in_the_root_are_not_strays(tmp_path, monkeypatch, capsys):
    """The mutation that must NOT fire it: this tool writes four JSON files into the root
    it now sweeps, and a clause that called them unplanned would refuse every clean run."""
    monkeypatch.setattr(T, "download", _writer())
    monkeypatch.setattr(T, "order_evidence", lambda o: _ev(E09_ARRAY, E09_HASH))
    rc = T.main([f"--dump={_dump_of(tmp_path, 3, video=True)}", f"--out={tmp_path / 'run'}"])
    assert rc == 0
    assert "FETCH_T2V_OK" in capsys.readouterr().out


def test_both_fetchers_sweep_the_run_root_through_the_one_andon():
    """family: derived by AST over every `tools/*.py` call to `verify_downloads` -> 2 sites
    — tools/fetch_run.py, tools/fetch_t2v_run.py. Both must pass a `root`, and both must
    reach the SAME function object (the sibling imports it rather than re-writing it)."""
    import ast

    import fetch_run as F
    from conftest import TOOLS

    sites = []
    for name in sorted(os.listdir(TOOLS)):
        if not name.endswith(".py"):
            continue
        src = open(os.path.join(TOOLS, name), encoding="utf-8").read()
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "verify_downloads"):
                sites.append((name, sorted(kw.arg for kw in node.keywords)))
    assert [s[0] for s in sites] == ["fetch_run.py", "fetch_t2v_run.py"], sites
    for name, kwargs in sites:
        assert "root" in kwargs, f"{name} sweeps no run root"
        assert "directories" in kwargs, f"{name} sweeps no mapped directory"
    assert T.verify_downloads is F.verify_downloads


# ============================================================ wave 12, F-4421d98f
# An operator pastes a get_output dump for a job that has returned nothing yet. `download`
# computed `tmp = os.path.join(os.path.dirname(jobs[0]["out"]), "_urls.json")` with no
# clause on `jobs` being non-empty, and `main` created `--out` and wrote
# `download_manifest.json` before calling it. Measured in this worktree with
# `{"results": []}`: `IndexError: list index out of range`, and `run/` left on disk holding
# `download_manifest.json` — a half-built run directory a later session reads as a run that
# happened, contradicting the invariant five other builders in this domain state and enforce
# ("a refuse leaves no output directory"), under a halt line carrying `error: "IndexError"`
# and `evidence: null` where this file's own FetchHalt clauses carry a gate id and a
# measurement. `fetch_run` had the same blind spot one step later: the same empty dump raised
# `FileNotFoundError` on `urls.json`, because the loop that creates the directories never ran.
#
# family: keyed on BEHAVIOUR — a planner that returns without refusing an EMPTY population,
# whose caller then writes — via a read of both fetchers' `plan`/`main` pairs -> 2 sites,
# both fixed here (fetch_t2v_run.plan and fetch_run.plan), one clause each, same words.


def test_an_empty_results_array_is_REFUSED_BY_NAME(tmp_path):
    with pytest.raises(T.FetchHalt, match=r"carries no results") as exc:
        T.plan([], str(tmp_path / "run"))
    assert exc.value.evidence["clause"] == "empty_results"
    assert exc.value.evidence["n_results"] == 0


def test_an_empty_dump_leaves_NO_run_directory(tmp_path):
    """The invariant this file's siblings state: a refuse leaves no output directory. It
    used to leave one holding `download_manifest.json`, and to halt with an IndexError."""
    dump = tmp_path / "dump.json"
    dump.write_text(json.dumps({"results": []}), encoding="utf-8")
    run = tmp_path / "run"
    with pytest.raises(T.FetchHalt, match=r"carries no results") as exc:
        T.main([f"--dump={dump}", f"--out={run}"])
    assert exc.value.evidence["dump"] == os.path.abspath(str(dump))
    assert not run.exists(), sorted(p.name for p in run.iterdir())


# ============================================================ wave 12, F-8ccedf71
# `os.remove(tmp)` sat AFTER the `if proc.returncode != 0: raise FetchHalt(...)` block rather
# than in a `finally`, so a halt on a non-zero downloader left `_urls.json` — every result
# URL the operator pasted, signed download links included — in the run directory, where this
# tool's own root sweep does not call it a stray (`root_suffixes` is VIDEO_SUFFIXES only) and
# nothing later removes it. The sibling `fetch_run` writes its manifest as the DURABLE
# `urls.json` by design and keeps it deliberately; this file's `_urls.json` is a temporary
# whose deletion is the intended behaviour on every path.


def test_the_temporary_url_file_is_removed_when_the_downloader_HALTS(tmp_path, monkeypatch):
    monkeypatch.setattr(T.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "boom"))
    jobs = T.plan([{"source_node_id": 70, "filename": "a.png", "url": "https://example.invalid/u"}],
                  str(tmp_path / "run"))
    # wave 14: the wording is the sibling's now ("the downloader process exited 1"), because
    # this fetcher calls the sibling's downloader (F-a3ba416b).
    with pytest.raises(T.FetchHalt, match=r"the downloader process exited 1"):
        T.download(jobs, out=str(tmp_path / "run"))
    strays = [p for p in (tmp_path / "run" / "lossless").iterdir()]
    assert strays == [], (
        f"{[p.name for p in strays]} left behind; _urls.json carries every signed URL the "
        f"operator pasted and nothing downstream removes it")


def test_the_temporary_url_file_is_removed_when_the_download_SUCCEEDS(tmp_path, monkeypatch):
    """The direction that already worked, pinned so the `finally` is not mistaken for a
    behaviour change.

    Wave 14 (F-a3ba416b): the per-job exit record IS kept — it is the evidence Gate FETCH
    decides on — and it lands in the run ROOT, not in the frame directory. It carries no
    urls: `record_urls=False`, because this fetcher's manifest is deleted on every path
    precisely to keep signed links off disk, and a record naming the same links would
    reopen what that fix closed."""
    _stub_pwsh(monkeypatch, {})
    jobs = T.plan([{"source_node_id": 70, "filename": "a.png", "url": "https://example.invalid/u"}],
                  str(tmp_path / "run"))
    T.download(jobs, out=str(tmp_path / "run"))
    assert not (tmp_path / "run" / "lossless" / "_urls.json").exists()
    record = tmp_path / "run" / T.EXITS_NAME
    assert record.exists()
    assert "url" not in json.loads(record.read_text(encoding="utf-8"))[0]


def test_the_temporary_url_file_is_removed_when_the_downloader_RAISES(tmp_path, monkeypatch):
    """The third path — an exception from `subprocess.run` itself, which neither the old
    ordering nor a `raise`-only clause covers. This is what `finally` buys over moving the
    remove above the refusal.

    ⚠ CORRECTED 2026-09-05 (wave 25, F-edf3a80b). The raise this drove was a bare `OSError`
    reaching the operator as `{"error": "OSError", ..., "evidence": null}` at exit 1 — the
    code this tree reserves for a crash — and the launch is a typed FETCH refusal now. The
    property under test is UNCHANGED and is the `finally`: `_urls.json` holds signed
    download links (wave 12, F-8ccedf71) and must not survive any path. What is asserted
    alongside it is stronger, because the halt now names the clause a reader keys on.
    """
    def boom(cmd, **kw):
        raise OSError("pwsh is not on PATH")

    monkeypatch.setattr(T.subprocess, "run", boom)
    jobs = T.plan([{"source_node_id": 70, "filename": "a.png", "url": "https://example.invalid/u"}],
                  str(tmp_path / "run"))
    with pytest.raises(T.FetchHalt) as caught:
        T.download(jobs, out=str(tmp_path / "run"))
    assert caught.value.evidence["clause"] == "downloader_shell_not_found",         caught.value.evidence
    assert caught.value.evidence["error"] == "OSError", caught.value.evidence
    assert isinstance(caught.value.__cause__, OSError), caught.value.__cause__
    assert not (tmp_path / "run" / "lossless" / "_urls.json").exists()


# ============================================================ wave 12, F-bd2ace34
# `by_hash = sorted(array_order, key=lambda p: _hash_name(p, out))` called `_hash_name` once
# per comparison, and `_hash_name` OPENED and `json.loads`-ed `download_manifest.json` on
# every call — on the 81-frame clip this tool is written for, several hundred parses of one
# file. Worse, `_hash_name` ended `return os.path.basename(path)` when no manifest row
# matched: since the local frames are named `00000.png` onward, a lookup that fails for
# EVERY frame makes the hash-sorted permutation byte-identical to the array order, ratio
# exactly 1.0, and Gate ORDER raises FETCH_ORDER_UNVOUCHED — it fails closed, but the halt
# names an unvouched ORDER when the real fault is an unreadable manifest.


def _frames(out, n=3):
    import numpy as np

    from armature_core import pngio

    d = os.path.join(out, "lossless")
    os.makedirs(d, exist_ok=True)
    paths = []
    for i in range(n):
        p = os.path.join(d, f"{i:05d}.png")
        pngio.write_png(p, np.full((4, 4, 3), i * 40, dtype="uint8"))
        paths.append(p)
    return paths


def test_the_manifest_is_read_ONCE_per_order_evidence(tmp_path, monkeypatch):
    out = str(tmp_path / "run")
    paths = _frames(out)
    with open(os.path.join(out, "download_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"files": [{"out": os.path.abspath(p), "cloud_name": f"{i:064x}.png",
                              "array_index": i} for i, p in enumerate(paths)]}, fh)

    reads = []
    real_open = open

    def counting_open(path, *a, **kw):
        if str(path).endswith("download_manifest.json"):
            reads.append(str(path))
        return real_open(path, *a, **kw)

    monkeypatch.setattr("builtins.open", counting_open)
    T.order_evidence(out)
    assert len(reads) == 1, (
        f"the manifest was parsed {len(reads)} times for {len(paths)} frames; the sort key "
        f"re-reads it on every comparison")


def test_a_frame_the_manifest_does_not_name_HALTS_instead_of_falling_back(tmp_path):
    """The fallback made the two orderings identical, so an unreadable manifest arrived as
    FETCH_ORDER_UNVOUCHED — a halt naming the wrong problem. The two failures are
    distinguishable now."""
    out = str(tmp_path / "run")
    paths = _frames(out)
    with open(os.path.join(out, "download_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"files": [{"out": os.path.abspath(paths[0]),
                              "cloud_name": "0" * 64 + ".png", "array_index": 0}]}, fh)
    with pytest.raises(T.FetchHalt, match=r"names no cloud filename for") as exc:
        T.order_evidence(out)
    ev = exc.value.evidence
    assert ev["clause"] == "frame_absent_from_manifest"
    assert os.path.basename(ev["unnamed"][0]) == "00001.png"
    assert "UNVOUCHED" not in str(exc.value), (
        "an unreadable manifest must not be reported as an unvouched ORDER")


def test_the_hash_sorted_arm_is_a_REAL_permutation_when_the_manifest_is_complete(tmp_path):
    """The mutation that must not fire it, and the property the discriminator needs: the
    two orderings differ because the cloud names sort differently from the local ones."""
    out = str(tmp_path / "run")
    paths = _frames(out)
    names = ["f" * 64 + ".png", "0" * 64 + ".png", "9" * 64 + ".png"]
    with open(os.path.join(out, "download_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"files": [{"out": os.path.abspath(p), "cloud_name": n, "array_index": i}
                             for i, (p, n) in enumerate(zip(paths, names))]}, fh)
    ev = T.order_evidence(out)
    assert ev["hash_sorted_order"]["mean"] != ev["results_array_order"]["mean"]
