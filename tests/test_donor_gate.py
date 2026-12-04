"""Gate DONOR, checked against the run that made it necessary.

The strongest fixture available is the 2026-08-11 probe itself: a clip that passed every
other gate in this pipeline and was a near-still figure with its feet outside the frame. If
this gate does not fire on that clip, it does not exist. Those frames are banked under
`outputs/E09/b2-probe/`, so the check is run against the real thing rather than a mock of
what the real thing was believed to be.

The synthetic fixtures cover the directions the probe does not: a clip that moves but is
cropped, a clip framed correctly but static, and a clip that is fine — because a gate that
has only ever seen one failure cannot be shown to discriminate.
"""

import json
import os

import numpy as np
import pytest

from conftest import TOOLS, REPO  # noqa: F401
from armature_core import donor_gate as DG
from armature_core import lift_solve as LS


PROBE = os.path.join(REPO, "outputs", "E09", "b2-probe")
PROBE_MEASURE = os.path.join(REPO, "outputs", "E09", "b2-measure", "measurement.json")

needs_probe = pytest.mark.skipif(
    not os.path.isdir(os.path.join(PROBE, "lossless")),
    reason="the 2026-08-11 probe frames are not present; outputs/ is out of git")


def _rows(ankle_xy, n=6, fired=True):
    """Detection rows with both ankles at a given image position on every frame."""
    rows = []
    for i in range(n):
        image = [(0.5, 0.5)] * 33
        for a in ("left_ankle", "right_ankle"):
            image[LS.POSE_LANDMARKS.index(a)] = ankle_xy
        rows.append({"frame": i, "fired": fired, "image": image})
    return rows


def _clip(tmp_path, n=6, step=0.0, size=(8, 8)):
    """A synthetic clip whose per-frame difference is exactly `step` in 0-255 units."""
    d = tmp_path / "lossless"
    d.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    for i in range(n):
        arr = np.full((size[1], size[0], 3), i * step, dtype=np.uint8)
        Image.fromarray(arr).save(d / f"{i:05d}.png")
    return str(d)


# --------------------------------------------------------------------- the thresholds

def test_the_thresholds_are_the_amendments_and_name_where_they_came_from():
    assert DG.THRESHOLDS["min_mean_consecutive_frame_difference_over_255"] == 2.0
    assert DG.THRESHOLDS["min_fraction_of_frames_with_ankles_in_image"] == 0.80
    assert "A3" in DG.THRESHOLDS["source"]


def test_the_landmark_names_this_module_assumes_still_exist():
    """WAVE 22 (core-gates, F-0d00378d): this used to be the guard's ONLY caller — a
    predicate returning a bool that no code path in `tools/` invoked, so in production the
    protection was whatever `POSE_LANDMARKS.index()` did (a `ValueError`, not an
    `ArmatureError`, raised after `ankle_framing` had been entered). It is an andon now and
    it returns the ankle index map, so there is one construction rather than a check beside
    a separate read."""
    assert DG._require_landmark_table() == {"left_ankle": 27, "right_ankle": 28}


# ------------------------------------------------------------ the clip that made it necessary

@needs_probe
def test_it_fires_on_the_probe_that_made_it_necessary():
    """The whole point. The probe passed DETECT on 65/65 frames and was not a baseline."""
    motion = DG.mean_consecutive_frame_difference(
        DG.frame_paths(os.path.join(PROBE, "lossless")))
    with pytest.raises(DG.DonorGate) as e:
        DG.gate_donor(motion, DG.ankle_framing(_rows((0.5, 1.4), n=motion["n_frames"])))
    assert "motion" in str(e.value) and "framing" in str(e.value)


@needs_probe
def test_the_motion_statistic_is_the_probes_statistic_to_the_bit():
    """The number this gate reads has to be the SAME number the probe was described by, or
    2.0176 and 0.7035 are not comparable and the A3 report is quoting two different things.

    The committed implementation accumulates in float64 and lands 1.3e-9 away from the
    0.7034705802798271 recorded last session. That residual was MEASURED, not assumed:
    re-running the identical arithmetic in float32 reproduces the recorded mean and max
    bit-for-bit, so last session's ad-hoc pass accumulated in float32 and the statistic
    itself is unchanged. Both are pinned here — the exact float32 identity is what proves
    it is the same statistic, and the float64 agreement is what shows the choice of
    precision cannot move a gate whose threshold is 2.0.
    """
    import numpy as np
    from PIL import Image

    recorded = json.load(open(os.path.join(PROBE, "frame_order_evidence.json"),
                              encoding="utf-8"))["results_array_order"]
    paths = DG.frame_paths(os.path.join(PROBE, "lossless"))

    got = DG.mean_consecutive_frame_difference(paths)
    assert got["mean"] == pytest.approx(recorded["mean"], rel=1e-6)
    assert got["max"] == pytest.approx(recorded["max"], rel=1e-6)
    assert abs(got["mean"] - recorded["mean"]) < 1e-8

    prev, per_pair = None, []
    for p in paths:
        arr = np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)
        if prev is not None:
            per_pair.append(float(np.abs(arr - prev).mean()))
        prev = arr
    assert sum(per_pair) / len(per_pair) == recorded["mean"]      # bit-for-bit
    assert max(per_pair) == recorded["max"]


@needs_probe
def test_the_probes_measured_ankle_framing_is_what_the_gate_would_have_read():
    """0% in-image on both ankles, from the probe's own measurement record."""
    m = json.load(open(PROBE_MEASURE, encoding="utf-8"))
    outside = m["gates"]["DETECT"]["fraction_of_frames_landmark_lies_outside_the_image"]
    assert outside["left_ankle"] == 1.0 and outside["right_ankle"] == 1.0


# ----------------------------------------------------------------- discrimination

def test_it_passes_a_clip_that_moves_enough_and_is_framed(tmp_path):
    frames = _clip(tmp_path, n=6, step=10)
    ev = DG.gate_donor(DG.mean_consecutive_frame_difference(DG.frame_paths(frames)),
                       DG.ankle_framing(_rows((0.5, 0.9))))
    assert ev["motion"]["passes"] and ev["framing"]["passes"]
    assert "FAILED" not in ev["verdict"]


def test_it_fires_on_a_clip_that_moves_but_is_cropped(tmp_path):
    frames = _clip(tmp_path, n=6, step=10)
    with pytest.raises(DG.DonorGate) as e:
        DG.gate_donor(DG.mean_consecutive_frame_difference(DG.frame_paths(frames)),
                      DG.ankle_framing(_rows((0.5, 1.2))))
    assert "framing" in str(e.value) and "motion" not in str(e.value)


def test_it_fires_on_a_clip_that_is_framed_but_static(tmp_path):
    frames = _clip(tmp_path, n=6, step=0)
    with pytest.raises(DG.DonorGate) as e:
        DG.gate_donor(DG.mean_consecutive_frame_difference(DG.frame_paths(frames)),
                      DG.ankle_framing(_rows((0.5, 0.9))))
    assert "motion" in str(e.value) and "framing" not in str(e.value)


def test_the_motion_threshold_bites_at_the_stated_number(tmp_path):
    """Just under fails, just over passes. A gate whose boundary is somewhere else than
    its documented number is a gate nobody can predict."""
    below = _clip(tmp_path / "a", n=6, step=1)      # 1.0/255 per pair
    (tmp_path / "a").mkdir(exist_ok=True)
    with pytest.raises(DG.DonorGate,
                       match=r"\[DONOR\] motion: mean consecutive-frame difference"):
        DG.gate_donor(DG.mean_consecutive_frame_difference(DG.frame_paths(below)),
                      DG.ankle_framing(_rows((0.5, 0.9))))
    above = _clip(tmp_path / "b", n=6, step=3)      # 3.0/255 per pair
    DG.gate_donor(DG.mean_consecutive_frame_difference(DG.frame_paths(above)),
                  DG.ankle_framing(_rows((0.5, 0.9))))


def test_the_framing_threshold_bites_at_the_stated_number():
    """8 of 10 frames in-image passes; 7 of 10 fails."""
    def rows_with(n_in, n=10):
        rows = _rows((0.5, 0.9), n=n)
        for i in range(n_in, n):
            for a in ("left_ankle", "right_ankle"):
                rows[i]["image"][LS.POSE_LANDMARKS.index(a)] = (0.5, 1.3)
        return rows
    good = _clip_free_motion(n=10)
    DG.gate_donor(good, DG.ankle_framing(rows_with(8)))
    with pytest.raises(DG.DonorGate, match=r"\[DONOR\] framing: ankles inside the image on at most 70\.0%"):
        DG.gate_donor(good, DG.ankle_framing(rows_with(7)))


def _clip_free_motion(n=6):
    """A motion record that comfortably passes, so framing is the only variable."""
    return {"unit": "test", "n_frames": n, "n_pairs": max(0, n - 1), "mean": 9.0, "max": 9.0,
            "min": 9.0, "per_pair": [9.0] * max(0, n - 1)}


# ------------------------------------------------------------------ the two readings

def test_one_ankle_in_frame_is_not_enough():
    """The per-frame reading is the one that gates. A clip where the left ankle is always
    in and the right always out reads 50% per-landmark and 0% per-frame; the looser
    reading would let it through."""
    rows = _rows((0.5, 0.9), n=10)
    for r in rows:
        r["image"][LS.POSE_LANDMARKS.index("right_ankle")] = (0.5, 1.3)
    f = DG.ankle_framing(rows)
    assert f["per_ankle_fraction_of_frames_in_image"]["left_ankle"] == 1.0
    assert f["per_ankle_fraction_of_frames_in_image"]["right_ankle"] == 0.0
    assert f["both_ankles_in_image"] == 0.0
    assert f["either_ankle_in_image"] == 1.0
    with pytest.raises(DG.DonorGate, match=r"\[DONOR\] framing: ankles inside the image on at most 0\.0%"):
        DG.gate_donor(_clip_free_motion(n=10), f)


def test_the_exact_count_is_reported_not_an_arithmetic_bound():
    """Alternating ankles: each is in-image on half the frames, and they never coincide.
    The per-landmark rates alone would allow anything from 0% to 50%; only counting
    per frame gives the truth, which is 0%."""
    rows = _rows((0.5, 0.9), n=10)
    for i, r in enumerate(rows):
        out = "left_ankle" if i % 2 == 0 else "right_ankle"
        r["image"][LS.POSE_LANDMARKS.index(out)] = (0.5, 1.3)
    f = DG.ankle_framing(rows)
    assert f["per_ankle_fraction_of_frames_in_image"] == {"left_ankle": 0.5,
                                                          "right_ankle": 0.5}
    assert f["both_ankles_in_image"] == 0.0
    b = f["arithmetic_bounds_as_a_cross_check"]
    assert b["lower"] == 0.0 and b["upper"] == 0.5 and b["exact_lies_between"]


def test_a_landmark_off_the_left_or_right_edge_counts_as_outside_too():
    """Cropping is not only vertical. A dancer who steps out of a narrow frame sideways
    is as unobserved as one whose feet are below the bottom edge."""
    rows = _rows((1.4, 0.5), n=10)
    assert DG.ankle_framing(rows)["both_ankles_in_image"] == 0.0


# ---------------------------------------------------------------- refusals, not guesses

def test_frames_that_are_not_numerically_named_halt(tmp_path):
    """Content-addressed filenames sorted alphabetically are a shuffled clip, and E09's
    first download did exactly that."""
    d = tmp_path / "lossless"
    d.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    for name in ("00f09b64", "0211117d", "9d7a4fcf"):
        Image.fromarray(np.zeros((4, 4, 3), dtype=np.uint8)).save(d / f"{name}.png")
    with pytest.raises(DG.DonorGate) as e:
        DG.frame_paths(str(d))
    assert "temporal order" in str(e.value)


def test_a_single_frame_has_no_pair_to_difference(tmp_path):
    frames = _clip(tmp_path, n=1, step=0)
    with pytest.raises(DG.DonorGate, match=r"\[DONOR\] a clip of 1 frame\(s\) has no consecutive pair to"):
        DG.mean_consecutive_frame_difference(DG.frame_paths(frames))


def test_frames_of_different_sizes_halt(tmp_path):
    d = tmp_path / "lossless"
    d.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(d / "00000.png")
    Image.fromarray(np.zeros((9, 9, 3), dtype=np.uint8)).save(d / "00001.png")
    with pytest.raises(DG.DonorGate, match=r"\[DONOR\] frame 00001\.png is \(9, 9, 3\) where the previous"):
        DG.mean_consecutive_frame_difference(DG.frame_paths(str(d)))


def test_no_fired_frames_halts_rather_than_passing():
    with pytest.raises(DG.DonorGate,
                       match=r"\[DONOR\] no frame carries image landmarks, so the framing"):
        DG.ankle_framing(_rows((0.5, 0.9), fired=False))


def test_the_gate_is_a_raise_and_not_an_assert():
    """docs/engineering-rules.md#gates-raise-inside-the-step: an `assert` is deleted by -O. This gate must survive PYTHONOPTIMIZE."""
    src = open(os.path.join(TOOLS, "armature_core", "donor_gate.py"),
               encoding="utf-8").read()
    body = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    assert "assert " not in body
    assert "raise DonorGate" in body


def test_the_lift_tool_calls_the_gate_before_it_solves_anything():
    """Wiring, checked as wiring. A gate that exists in a module nobody calls is not a
    gate, and the order matters: after DETECT, before the first solve_frame."""
    src = open(os.path.join(TOOLS, "lift_clip.py"), encoding="utf-8").read()
    assert "DG.gate_donor(" in src
    assert src.index("DG.gate_donor(") > src.index("gate = gate_detection(rows)")
    assert src.index("DG.gate_donor(") < src.index("LS.solve_frame(")
    assert "skip" not in src[src.index("DG.gate_donor("):src.index("DG.gate_donor(") + 400]


# =====================================================================================
# W3 amend — the door in the andon, and the denominator that was not the clip.
# =====================================================================================


def test_gate_donor_takes_no_thresholds_argument():
    """The module's own docstring rules that the thresholds "are not tuned here and they
    are not tunable here". The signature said otherwise: `gate_donor(motion, framing,
    thresholds=None)` used the caller's dict verbatim, so
    `thresholds={'min_mean_consecutive_frame_difference_over_255': 0,
    'min_fraction_of_frames_with_ankles_in_image': 0}` returned a green verdict on a
    dead-still, ankles-never-in-frame clip — a skip flag inside an andon, which
    docs/engineering-rules.md#gates-raise-inside-the-step forbids outright. A test that needs a different number monkeypatches
    `DG.THRESHOLDS`; a different experiment writes a different module constant with its
    own amendment reference."""
    import inspect

    params = list(inspect.signature(DG.gate_donor).parameters)
    assert params == ["motion", "framing"]


def test_the_2026_08_11_failure_cannot_be_argued_past_by_a_caller():
    """The exact call the old signature admitted, on the exact clip the gate exists for."""
    still = {"unit": "test", "n_frames": 6, "n_pairs": 5, "mean": 0.0, "max": 0.0,
             "min": 0.0, "per_pair": [0.0] * 5}
    cropped = DG.ankle_framing(_rows((0.5, 1.4)))
    with pytest.raises(DG.DonorGate,
                       match=r"\[DONOR\] motion: mean consecutive-frame difference"):
        DG.gate_donor(still, cropped)
    with pytest.raises(TypeError):
        DG.gate_donor(still, cropped,
                      {"min_mean_consecutive_frame_difference_over_255": 0.0,
                       "min_fraction_of_frames_with_ankles_in_image": 0.0})


def test_a_monkeypatched_constant_is_how_a_fixture_moves_a_threshold(monkeypatch):
    """The replacement door, and it is the module's own constant rather than a
    parameter: it cannot be reached from a production call site."""
    monkeypatch.setattr(DG, "THRESHOLDS", dict(DG.THRESHOLDS,
                                               min_mean_consecutive_frame_difference_over_255=0.0))
    ev = DG.gate_donor({"unit": "test", "n_frames": 6, "n_pairs": 5, "mean": 0.0,
                        "max": 0.0, "min": 0.0, "per_pair": [0.0] * 5},
                       DG.ankle_framing(_rows((0.5, 0.9))))
    assert ev["thresholds"]["min_mean_consecutive_frame_difference_over_255"] == 0.0


# --- the framing denominator is the clip, not the frames the detector liked ---------


def _mostly_unfired(n=65, n_fired=3):
    """A 65-frame clip the detector fired on 3 times, perfectly framed on those 3."""
    rows = _rows((0.5, 0.5), n=n)
    for i, r in enumerate(rows):
        r["fired"] = i < n_fired
        if not r["fired"]:
            r["image"] = None
    return rows


def test_a_clip_observed_on_three_of_sixty_five_frames_fails_the_framing_clause():
    """The amendment's clause is "ankle landmarks inside the image on >= 80 % of
    frames" — a population of CLIP frames. Every fraction was computed over
    `[r for r in rows if r.get('fired') and r.get('image')]`, so 3 perfect frames out of
    65 read 1.0 and the clause passed; `n_frames_considered=3` was honest and gated
    nothing. A donor whose ankles were observed on a small minority of frames was
    admitted as a baseline and the lift numbers were quoted against it."""
    f = DG.ankle_framing(_mostly_unfired())
    assert f["n_frames_considered"] == 65
    assert f["n_frames_detector_fired"] == 3
    assert f["both_ankles_in_image"] == pytest.approx(3 / 65)
    with pytest.raises(DG.DonorGate) as exc:
        DG.gate_donor(_clip_free_motion(n=65), f)
    assert "framing" in str(exc.value)


def test_the_fired_only_fraction_is_kept_beside_it_as_a_diagnostic():
    f = DG.ankle_framing(_mostly_unfired())
    assert f["both_ankles_in_image_over_fired_frames_only"] == 1.0
    assert "diagnostic" in f["why_the_fired_only_fraction_is_not_the_gate"].lower()


def test_the_cross_check_still_holds_on_the_new_population():
    """The per-ankle rates and the exact both-ankles fraction must be computed off the
    SAME population or the bounds check raises — which is what it is for."""
    f = DG.ankle_framing(_mostly_unfired())
    assert f["per_ankle_fraction_of_frames_in_image"] == {
        "left_ankle": pytest.approx(3 / 65), "right_ankle": pytest.approx(3 / 65)}
    assert f["arithmetic_bounds_as_a_cross_check"]["exact_lies_between"]


def test_a_fully_fired_clip_is_unchanged():
    """The other direction: on a clip the detector fired on everywhere, the two
    denominators are the same number and no reading moves."""
    f = DG.ankle_framing(_rows((0.5, 0.9), n=10))
    assert f["n_frames_considered"] == f["n_frames_detector_fired"] == 10
    assert f["both_ankles_in_image"] == 1.0


# --- W10 amend: the frame population matches `.png` the way its 25 siblings do --------
# (F-bc6bfa96)


def _png(path, value=0):
    from PIL import Image
    Image.new("RGB", (4, 4), (value, value, value)).save(path)


def test_the_frame_population_is_case_insensitive_like_every_other_consumer(tmp_path):
    """Measured 2026-09-04 on a directory holding 0.png, 1.PNG, 2.png: `frame_paths`
    returned ['0.png', '2.png'] with no complaint, so `mean_consecutive_frame_difference`
    then differenced frame 0 against frame 2 as a CONSECUTIVE pair and the clip's motion
    mean — the number `gate_donor` compares against DONOR_THRESHOLDS — was computed over
    the wrong pairs."""
    for name, value in (("0.png", 0), ("1.PNG", 40), ("2.png", 80)):
        _png(tmp_path / name, value)
    got = [os.path.basename(p) for p in DG.frame_paths(str(tmp_path))]
    assert got == ["0.png", "1.PNG", "2.png"]


def test_the_unnumbered_name_refusal_can_see_a_name_it_was_filtering_out(tmp_path):
    """The andon's own population was being filtered before it was examined: on a
    directory holding only 0.PNG and notanumber.PNG, `frame_paths` returned [] and the
    unnumbered-name refusal at lines 80-88 never fired — because the name it exists to
    catch had been dropped by the suffix test two lines above it."""
    _png(tmp_path / "0.PNG")
    _png(tmp_path / "notanumber.PNG")
    with pytest.raises(DG.DonorGate, match=r"not numerically named"):
        DG.frame_paths(str(tmp_path))


def test_a_dropped_file_is_visible_in_the_evidence_rather_than_inferred(tmp_path):
    """`n_total` counted the SURVIVORS of the suffix filter, so nothing in the evidence
    said a file had been dropped. The raw directory count rides beside it."""
    _png(tmp_path / "0.png")
    _png(tmp_path / "notanumber.png")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(DG.DonorGate) as exc:
        DG.frame_paths(str(tmp_path))
    ev = exc.value.evidence
    assert ev["n_total"] == 2
    assert ev["n_in_directory"] == 3
    assert ev["n_not_png"] == 1


def test_the_motion_mean_is_measured_over_consecutive_pairs_after_the_fix(tmp_path):
    """The consequence the finding names, in the positive direction: with the middle
    frame back in the population the clip differences 0-1 and 1-2 rather than 0-2, and
    the number `gate_donor` compares against DONOR_THRESHOLDS changes."""
    for name, value in (("0.png", 0), ("1.PNG", 40), ("2.png", 80)):
        _png(tmp_path / name, value)
    stats = DG.mean_consecutive_frame_difference(DG.frame_paths(str(tmp_path)))
    assert stats["n_frames"] == 3 and stats["n_pairs"] == 2
    assert stats["mean"] == pytest.approx(40.0)


def test_the_png_population_rule_is_the_one_its_producer_and_consumers_use():
    """The family census, derived by walking `tools/` for every `.png` suffix test rather
    than typed: the node it keys on is the `endswith` call itself. `fetch_run.
    verify_downloads` — the PRODUCER andon — was made case-insensitive at the wave-8
    merge and its comment names `encode_control.py::frame_population` and `invert_frames.py:70` as
    consumers sharing one reading. Gate DONOR decides whether a clip may be a baseline at
    all, so it was the one on the wrong side of that contract inside this package."""
    import ast

    tools = os.path.join(REPO, "tools")
    case_sensitive, case_insensitive = [], []
    for dirpath, _dirs, files in os.walk(tools):
        for fname in sorted(files):
            if not fname.endswith(".py"):
                continue
            path = os.path.join(dirpath, fname)
            tree = ast.parse(open(path, encoding="utf-8").read())
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "endswith"
                        and len(node.args) == 1
                        and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value == ".png"):
                    continue
                rel = os.path.relpath(path, tools).replace("\\", "/")
                inner = node.func.value
                lowered = (isinstance(inner, ast.Call)
                           and isinstance(inner.func, ast.Attribute)
                           and inner.func.attr == "lower")
                (case_insensitive if lowered else case_sensitive).append(
                    f"{rel}:{node.lineno}")

    assert "armature_core/donor_gate.py" not in " ".join(case_sensitive)
    # WAVE-10 MERGE (coordinator, 2026-09-04): the two survivors this list named — `render_performer.py:359`
    # (instruments, F-ffdb6d4d) and `render_pose_sticks.py::_written_frames` (instruments-measure, F-83998c09) —
    # both landed in wave 10, so the ratchet reads EMPTY and a new case-sensitive site fails here.
    assert sorted(case_sensitive) == [], case_sensitive
    assert len(case_insensitive) >= 25, len(case_insensitive)


def test_donor_gate_wraps_missing_dirs_corrupt_pngs_and_bad_detection_files(tmp_path):
    """F-53847d45: frame_paths, mean_consecutive_frame_difference, and load_detection_rows raise DonorGate."""
    with pytest.raises(DG.DonorGate) as missing_dir:
        DG.frame_paths(str(tmp_path / "no_frames_dir"))
    assert missing_dir.value.evidence["clause"] == "unreadable_gate_input"

    bad_frames = tmp_path / "bad_frames"
    bad_frames.mkdir()
    p0 = bad_frames / "00000.png"
    p1 = bad_frames / "00001.png"
    _png(p0, 0)
    p1.write_bytes(b"not-a-png")
    with pytest.raises(DG.DonorGate) as bad_img:
        DG.mean_consecutive_frame_difference([str(p0), str(p1)])
    assert bad_img.value.evidence["clause"] == "unreadable_gate_input"

    with pytest.raises(DG.DonorGate) as miss_det:
        DG.load_detection_rows(str(tmp_path / "missing_det.json"))
    assert miss_det.value.evidence["clause"] == "unreadable_gate_input"

    bad_utf8 = tmp_path / "bad_utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe")
    with pytest.raises(DG.DonorGate) as utf_det:
        DG.load_detection_rows(str(bad_utf8))
    assert utf_det.value.evidence["clause"] == "unreadable_gate_input"

    bad_json = tmp_path / "bad_json.json"
    bad_json.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(DG.DonorGate) as json_det:
        DG.load_detection_rows(str(bad_json))
    assert json_det.value.evidence["clause"] == "unreadable_gate_input"


def test_donor_gate_defensive_none_generator_superscript_and_pathlike(tmp_path):
    """F-7fbd792c & F-e62b5874: frame_paths(None), Unicode superscripts, generator rows, and Path detection."""
    for bad_dir in (None, "", 123):
        with pytest.raises(DG.DonorGate) as dir_exc:
            DG.frame_paths(bad_dir)
        assert dir_exc.value.evidence["clause"] == "unreadable_gate_input"

    sup_dir = tmp_path / "sup_frames"
    sup_dir.mkdir()
    _png(sup_dir / "00000.png", 0)
    _png(sup_dir / "\u00b2.png", 10)
    with pytest.raises(DG.DonorGate) as sup_exc:
        DG.frame_paths(sup_dir)
    assert sup_exc.value.evidence["clause"] == "frames_not_numerically_named"

    rows = _rows((0.5, 0.5), n=5)
    framing_gen = DG.ankle_framing(r for r in rows)
    assert framing_gen["n_frames_considered"] == 5
    assert framing_gen["both_ankles_in_image"] == 1.0

    clip_dir = tmp_path / "clip_frames"
    clip_dir.mkdir()
    for i in range(4):
        _png(clip_dir / f"{i:05d}.png", i * 40)
    det_path = tmp_path / "det_path.json"
    det_path.write_text(json.dumps(_rows((0.5, 0.5), n=4)), encoding="utf-8")
    ev = DG.check_donor_clip(clip_dir, det_path)
    assert ev["gate"] == "DONOR"
