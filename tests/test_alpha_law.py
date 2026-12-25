"""The authored-RGBA law, over every tool that produces an image a route SUBMITS.

The maintainer's decision (2026-08-12): every reference or start-frame render of the character
is authored RGBA with a real alpha channel, and **the RGB composite each route actually
submits is a deliberate, recorded choice** — because video VAEs are RGB and raw transparency
cannot reach the model. A grey previz void is never again an accidental part of a submitted
input.

Two tools carried that law after wave 3 (`composite_reference.gate_alpha` +
`composite_over`, and `encode_control.read_frames`'s `--alpha-over` refusal) and three did
not. Measured 2026-09-03 on `fit_reference`: a 128x256 RGBA master with alpha extrema
(0, 255) over a hidden RGB of (128, 128, 128) produced an RGB fit whose pad pixel was
(128, 128, 128), with `"pad_source": "median of the source's own outer 4% border"` in the
provenance and the word `alpha` nowhere in the record. The pad was read out from behind
transparency — the part the author made invisible — and `fit_reference` output is the
reference image E08 and E10 both submitted.

This file is the FAMILY test: every producer of a submitted image input refuses a 4-channel
source with no plate named, and composites over the named plate when there is one. It is
parametrized rather than written four times so a new producer joins it by being listed.
"""

import ast
import json
import os
import sys

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools"))

import composite_reference as CREF  # noqa: E402
import encode_control as EC  # noqa: E402
import fit_reference as FR  # noqa: E402
import make_plate as MP  # noqa: E402
import pack_pose_pack as PPP  # noqa: E402

import _census_nodes as CN  # noqa: E402

#: The RGB hiding under alpha=0 in every fixture below. If it reaches an output, the tool
#: read the part the author made invisible.
HIDDEN = (128, 128, 128)
PLATE = (10, 20, 30)


def _rgba(path, w=32, h=48, figure=(200, 40, 40)):
    """An opaque figure on a fully transparent field whose hidden RGB is HIDDEN."""
    a = np.zeros((h, w, 4), dtype=np.uint8)
    a[..., :3] = HIDDEN
    a[h // 4:3 * h // 4, w // 4:3 * w // 4, :3] = figure
    a[h // 4:3 * h // 4, w // 4:3 * w // 4, 3] = 255
    Image.fromarray(a, mode="RGBA").save(path)
    return path


# ------------------------------------------------------------------ the family, refusing


def _fit_reference(tmp, alpha_over):
    src = _rgba(str(tmp / "twin.png"))
    argv = [f"--src={src}", f"--out={tmp / 'out'}", "--width=64", "--height=64"]
    if alpha_over:
        argv.append("--alpha-over=%d,%d,%d" % alpha_over)
    return FR.main(argv)


def _make_plate(tmp, alpha_over):
    src = _rgba(str(tmp / "still.png"))
    argv = [f"--src={src}", f"--out={tmp / 'out'}", "--width=64", "--height=64",
            "--why=the family test"]
    if alpha_over:
        argv.append("--alpha-over=%d,%d,%d" % alpha_over)
    return MP.main(argv)


def _pack_pose_pack(tmp, alpha_over):
    d = tmp / "sticks"
    d.mkdir()
    for i in range(2):
        # distinct per frame: an APNG writer drops a frame identical to its predecessor,
        # and Gate R would then fire on the pack rather than on the alpha law
        _rgba(str(d / f"{i:05d}.png"), figure=(200, 40 + 60 * i, 40))
    argv = [f"--frames={d}", f"--out={tmp / 'out'}"]
    if alpha_over:
        argv.append("--alpha-over=%d,%d,%d" % alpha_over)
    return PPP.main(argv)


def _encode_control(tmp, alpha_over):
    """The sibling that already carried the law — in the family test so it stays carried."""
    d = tmp / "frames"
    d.mkdir()
    _rgba(str(d / "00000.png"))
    return EC.load_frames(str(d), alpha_over=alpha_over)


# ------------------------------------------- reading back what each producer COMPOSITED
#
# WAVE 23, F-d105ab5e. `test_a_named_plate_makes_the_composite_the_choice_it_records`
# named a property in its own title and asserted nothing: it was `run(tmp_path, PLATE)` and
# ended there — no return value read, no output file opened, no pixel compared. The
# ACCEPTING half is the direction that carries the E11 disease: a producer may name the
# plate and still composite over the hidden RGB behind alpha 0 (`HIDDEN`, :43), and the
# test was green either way. Measured 2026-09-05 by running all four producers with
# `--alpha-over=10,20,30` and reading the artifacts the test discarded: the correct value
# was sitting in every one of them and nothing looked at it. The refusing half beside it
# reads `e.value.evidence` and asserts three keys, so the file's two halves were not held
# to the same standard; nor did the property live anywhere else for three of the four —
# `grep -c alpha` over `tests/test_fit_reference.py`, `tests/test_make_plate.py` and
# `tests/test_pack_pose_pack.py` returned 0, 0, 0, and only `encode_control` kept a real
# pixel assertion (`tests/test_encode_control.py:111-124`), which is the shape this family
# test was written to generalise.
#
# So each producer names the ARTIFACT it wrote and how to read one composited pixel out of
# it. The pixel read is a LETTERBOX/FIELD pixel — the part of the frame that was alpha 0 in
# the source — because that is the only place the two candidate values differ.


# TWO samples where a producer LETTERBOXES, because the two are reached by different code
# and only one of them was ever measured. Every sample below is a pixel that was alpha 0 in
# the source; `field` is one the COMPOSITE writes, `pad` one the letterbox writes.
#
# Measured 2026-09-05 with `compose_over_named_plate` mutated to `a[..., :3]` (the E11
# disease): `fit_reference`'s `pad` stayed the plate — its letterbox reads `plate_bgr`
# directly at `fit_reference.py:197` — and only `field` moved to HIDDEN. A readback that
# sampled the corner alone would have reported that producer clean while the composite it
# submits was the RGB behind the alpha.
#
# The geometry, from each tool's own record on the 32x48 master these fixtures write:
#   fit_reference  fits to 64x64 at scale 4/3, so content is x in [11, 53) and the figure
#                  (the source's centre quarter) lands at x in [21, 43), y in [16, 48).
#                  (1, 1) is letterbox; (15, 5) is content that was transparent.
#   make_plate     FILLS 64x64 at scale 2.0 with a crop offset of (0, 16) — no letterbox
#                  at all, so it has no `pad`. The figure lands at x in [16, 48),
#                  y in [8, 56); (3, 3) is transparent field clear of the resample blend.


def _bgr_file_samples(path, points):
    """Named (x, y) samples of a written image, as RGB. `cv2` writes BGR."""
    import cv2

    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    assert img is not None, f"nothing was written at {path}"
    assert img.ndim == 3 and img.shape[2] == 3, (path, img.shape)
    return {name: tuple(int(v) for v in img[y, x][::-1]) for name, (x, y) in points.items()}


def _pixel_fit_reference(tmp, _result):
    return _bgr_file_samples(tmp / "out" / "twin_fit_64x64.png",
                             {"pad": (1, 1), "field": (15, 5)})


def _pixel_make_plate(tmp, _result):
    return _bgr_file_samples(tmp / "out" / "plate.png", {"field": (3, 3)})


def _pixel_pack_pose_pack(tmp, _result):
    """The first frame of the APNG this tool UPLOADS. No fit, so no letterbox: (1, 1) is
    itself a field pixel that was alpha 0 in the source."""
    with Image.open(tmp / "out" / "E08_pose_sticks.apng.png") as im:
        im.seek(0)
        return {"field": tuple(int(v) for v in im.convert("RGB").getpixel((1, 1)))}


def _pixel_encode_control(_tmp, result):
    """`load_frames` returns `(names, frames)`; the frames are (H, W, 3) uint8 RGB."""
    names, frames = result
    assert names and len(frames) == len(names), (names, len(frames))
    return {"field": tuple(int(v) for v in frames[0][1, 1])}


#: `name -> (drive, the typed error it raises with no plate, read one composited pixel)`.
PRODUCERS = {
    "fit_reference": (_fit_reference, FR.FitReferenceError, _pixel_fit_reference),
    "make_plate": (_make_plate, MP.PlateError, _pixel_make_plate),
    "pack_pose_pack": (_pack_pose_pack, PPP.PosePackError, _pixel_pack_pose_pack),
    "encode_control": (_encode_control, EC.EncodeFailure, _pixel_encode_control),
}


@pytest.mark.parametrize("name", sorted(PRODUCERS))
def test_every_producer_of_a_submitted_input_refuses_alpha_with_no_plate_named(
        name, tmp_path):
    run, exc, _ = PRODUCERS[name]
    with pytest.raises(exc) as e:
        run(tmp_path, None)
    ev = e.value.evidence
    assert ev.get("alpha_present") is True, ev
    assert ev.get("alpha_max") == 255 and ev.get("alpha_min") == 0, ev


@pytest.mark.parametrize("name", sorted(PRODUCERS))
def test_a_named_plate_makes_the_composite_the_choice_it_records(name, tmp_path):
    """The other half of the law: the drop is allowed once the plate is NAMED — and the
    plate is what actually reaches the artifact.

    What this looks like if the code were wrong in the specific way this check exists to
    catch: the producer accepts `--alpha-over`, records it in its provenance, and
    composites over `img[..., :3]` — the RGB the author hid behind alpha 0 — so the pixel
    read back is `HIDDEN` and the run that was told which plate to use used another.
    """
    run, _, pixel = PRODUCERS[name]
    result = run(tmp_path, PLATE)
    got = pixel(tmp_path, result)
    assert "field" in got, (name, got)
    for where, px in sorted(got.items()):
        assert px == PLATE, (name, where, px,
                             "this pixel is not the named plate")
        assert px != HIDDEN, (name, where, px,
                              "the RGB behind alpha 0 reached the artifact")


@pytest.mark.parametrize("name", sorted(PRODUCERS))
def test_the_readback_can_tell_the_plate_from_the_hidden_rgb(name, tmp_path):
    """The decoy, so the assertion above is known to be able to fail.

    Rule 2's red proof, kept in the tree rather than run once: the SAME producer, driven
    with `HIDDEN` as its named plate, reads back `HIDDEN`. A reader that returned a
    constant, opened the wrong file, or sampled a pixel the plate never reaches would pass
    the accepting test above and fail here.
    """
    run, _, pixel = PRODUCERS[name]
    d = tmp_path / "decoy"
    d.mkdir()
    result = run(d, HIDDEN)
    got = pixel(d, result)
    assert got and set(got.values()) == {HIDDEN}, (name, got)


# WAVE 8, F-be95e51f — the two censuses in this file typed their populations and read
# their property as a substring. `'compose_over_named_plate' in src` is satisfied by the
# comment that explains the call: measured 2026-09-04, fit_reference, make_plate,
# pack_pose_pack and encode_control each carry the token two or three times and each has
# exactly ONE real call site (fit_reference:186, make_plate:211, pack_pose_pack:115,
# encode_control:209), so deleting the call and leaving the prose kept the test green. The
# sibling census iterated a typed five-module tuple rather than deriving which tools take
# part in the law at all.

ALPHA_HELPER = "compose_over_named_plate"
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(TOOLS, "tools")


# WAVE 26, F-f893634d — `_calls` was this walk, written out; `tests/test_render_visibility.py`
# held a byte-identical copy under the name `_call_lines`, and both re-inlined the callee
# resolution that `_census_nodes.called_name` owns. ONE home now, aliased here; the identity
# is asserted in `tests/test_amend_w26_suite.py`.
_calls = CN.call_lines


def _defines(tree, name):
    return any(isinstance(n, ast.FunctionDef) and n.name == name for n in ast.walk(tree))


def _imports(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == name for a in node.names):
            return True
        if isinstance(node, ast.Import) and any(a.name == name for a in node.names):
            return True
    return False


def alpha_law_tools():
    """THE DERIVATION: every tool that takes part in the alpha law.

    Two ways in, both read off the tree rather than typed: a module that IMPORTS (or
    defines) `compose_over_named_plate`, and a module that decodes an image
    alpha-aware — `cv2.IMREAD_UNCHANGED` is the only way a fourth channel enters at all,
    so a producer that reads that way is one this law governs whether or not it has
    adopted the helper yet.
    """
    out = []
    for name in sorted(os.listdir(TOOLS)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(TOOLS, name), encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        if _imports(tree, ALPHA_HELPER) or _defines(tree, ALPHA_HELPER) \
                or "IMREAD_UNCHANGED" in src:
            out.append(name[:-3])
    return out


#: Derived 2026-09-04. Equality, so a fifth producer joins the law's census the day it
#: imports the helper or reads a fourth channel.
RECORDED_ALPHA_TOOLS = ["composite_reference", "encode_control", "fit_reference",
                        "make_plate", "pack_pose_pack"]


def test_the_alpha_law_population_is_derived_and_has_not_grown_silently():
    pop = alpha_law_tools()
    assert pop == RECORDED_ALPHA_TOOLS, {
        "appeared": sorted(set(pop) - set(RECORDED_ALPHA_TOOLS)),
        "vanished": sorted(set(RECORDED_ALPHA_TOOLS) - set(pop)),
    }


def test_no_producer_of_a_submitted_input_decodes_with_imread_color():
    """The census. `cv2.IMREAD_COLOR` returns 3-channel BGR and drops the 4th silently —
    the exact mechanism, and it may not come back into any of these files. Over the
    DERIVED population now, not the five names that used to be typed here."""
    offenders = []
    for mod in alpha_law_tools():
        with open(os.path.join(TOOLS, f"{mod}.py"), encoding="utf-8") as fh:
            src = fh.read()
        for line in src.splitlines():
            stripped = line.strip()
            # naming it in prose is how the defect is RECORDED; DECODING with it is the bug
            if "cv2.imread(" in stripped and "IMREAD_COLOR" in stripped:
                offenders.append(f"{mod}: {stripped}")
    assert offenders == [], offenders


# --------------------------------------------------------------- fit_reference, in detail


def test_the_pad_is_the_named_plate_and_never_the_rgb_behind_alpha(tmp_path):
    """THE measured defect: the letterbox pad was the median of the source's outer border,
    which on an authored master is the RGB sitting under alpha=0."""
    import cv2

    _fit_reference(tmp_path, PLATE)
    dst = tmp_path / "out" / "twin_fit_64x64.png"
    out = cv2.imread(str(dst), cv2.IMREAD_UNCHANGED)
    assert out is not None and out.shape[2] == 3
    corner = tuple(int(v) for v in out[1, 1])
    assert corner == PLATE[::-1], corner            # cv2 writes BGR
    assert corner != HIDDEN


def test_the_provenance_says_what_happened_to_the_alpha(tmp_path):
    _fit_reference(tmp_path, PLATE)
    rec = json.loads((tmp_path / "out" / "twin_fit_provenance.json").read_text(
        encoding="utf-8"))
    src = rec["source"]
    assert src["alpha_present"] is True
    assert [src["alpha_min"], src["alpha_max"]] == [0, 255]
    assert "composited" in rec["transform"]["alpha_disposition"]
    assert rec["transform"]["pad_source"].startswith("the named plate")


def test_pad_auto_on_an_rgba_source_never_samples_the_hidden_border(tmp_path):
    """`--pad=auto` is the DEFAULT, and the border it samples on an RGBA master is by
    definition the part the author made invisible."""
    _fit_reference(tmp_path, PLATE)
    rec = json.loads((tmp_path / "out" / "twin_fit_provenance.json").read_text(
        encoding="utf-8"))
    assert rec["transform"]["pad_bgr"] == list(PLATE[::-1])
    assert "median of the source" not in rec["transform"]["pad_source"]
    assert rec["transform"]["pad_source"].startswith("the named plate")


def test_an_opaque_rgb_source_is_untouched_by_the_law(tmp_path):
    """The guard the other way: a 3-channel source still letterboxes on its own border."""
    import cv2

    src = str(tmp_path / "rgb.png")
    img = np.full((48, 32, 3), 77, np.uint8)
    img[12:36, 8:24] = (200, 40, 40)
    cv2.imwrite(src, img)
    FR.main([f"--src={src}", f"--out={tmp_path / 'o'}", "--width=64", "--height=64"])
    rec = json.loads((tmp_path / "o" / "rgb_fit_provenance.json").read_text(
        encoding="utf-8"))
    assert rec["source"]["alpha_present"] is False
    assert rec["transform"]["pad_bgr"] == [77, 77, 77]
    assert "border" in rec["transform"]["pad_source"]


def test_the_law_survives_python_optimize(tmp_path):
    """It raises; it is not an `assert`. `-O` deletes an assert and this must survive."""
    import subprocess

    src = _rgba(str(tmp_path / "twin.png"))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = (
        "import sys; sys.path.insert(0, r'%s')\n"
        "import fit_reference as FR\n"
        "try:\n"
        "    FR.main([r'--src=%s', r'--out=%s', '--width=64', '--height=64'])\n"
        "except FR.FitReferenceError:\n"
        "    print('RAISED')\n"
    ) % (os.path.join(root, "tools"), src, tmp_path / "o2")
    out = subprocess.run([sys.executable, "-O", "-c", code], capture_output=True, text=True, timeout=120)
    assert "RAISED" in out.stdout, out.stderr


def test_the_shared_law_is_one_implementation():
    """Not four copies: the tools that lacked it CALL the module that had it.

    Asserted as an `ast.Call`, over the derived population. `'compose_over_named_plate'
    in src` was satisfied by the comment above the call — and a producer that reverted to
    parsing its own `--alpha-over` while keeping the name in prose satisfied it too. One
    module is exempt and the exemption is checked, not stated: `composite_reference`
    DEFINES the helper, and a definition is not a call.
    """
    without = {}
    for mod in alpha_law_tools():
        with open(os.path.join(TOOLS, f"{mod}.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        if _defines(tree, ALPHA_HELPER):
            assert not _calls(tree, ALPHA_HELPER) or mod == "composite_reference"
            continue
        sites = _calls(tree, ALPHA_HELPER)
        if not sites:
            without[mod] = "names it, never calls it" if _imports(tree, ALPHA_HELPER) \
                else "reads a fourth channel and never goes through the law"
    assert without == {}, (
        f"these producers do not CALL {ALPHA_HELPER}: {without}. The alpha ruling is that "
        f"an authored input carries alpha and the RGB composite is a RECORDED choice; a "
        f"producer that drops the fourth channel silently is the thing the law forbids.")
    assert callable(CREF.compose_over_named_plate)
    assert _defines(ast.parse(open(os.path.join(TOOLS, "composite_reference.py"),
                                   encoding="utf-8").read()), ALPHA_HELPER)


def test_the_call_site_check_is_not_satisfied_by_the_comment_above_the_call():
    """Rule 3, on the exact substitution that used to pass: a module naming the helper in
    a docstring and a comment, and calling nothing."""
    prose_only = ast.parse(
        '"""Composites through compose_over_named_plate, as the law requires."""\n'
        "from composite_reference import compose_over_named_plate\n"
        "def main(arr):\n"
        "    # compose_over_named_plate(arr, plate, label='x')\n"
        "    return arr[:, :, :3]\n")
    real = ast.parse(
        "from composite_reference import compose_over_named_plate\n"
        "def main(arr):\n"
        "    return compose_over_named_plate(arr, 'plate', label='x')\n")
    assert _imports(prose_only, ALPHA_HELPER) and _calls(prose_only, ALPHA_HELPER) == []
    assert _calls(real, ALPHA_HELPER) == [3]




# --------------------------------------- one flag parser, not three, for --alpha-over
#
# `compose_over_named_plate`'s docstring states the contract the wave-6 sweep delivered:
# "there is one refusal, one composite and one record shape". The COMPOSITE and the RECORD
# were one implementation; the FLAG PARSER was three. `fit_reference`, `make_plate` and
# `pack_pose_pack` all called `composite_reference.parse_plate` and got a typed error with
# an evidence dict; `encode_control.main` reimplemented the same three-integer check inline
# and raised `SystemExit("--alpha-over takes three 0-255 integers, ...")` — a bare string
# with no evidence dict and no `EncodeFailure`, in the one tool of the four whose output is
# UPLOADED. And `composite_reference.main` was a third variant with no range check at all.
#
# `test_the_shared_law_is_one_implementation` above asserts only that the string
# `compose_over_named_plate` appears in each of the four sources, so the divergent flag
# parsers were invisible to it.

#: The flag each member of the alpha population parses its plate from. `--alpha-over` is
#: the default; `composite_reference` is the one member whose flag is `--plate`
#: (tools/composite_reference.py:211 — `parse_plate(a.plate, ReferenceGate, flag="--plate")`).
#:
#: WAVE 10, F-fd0ad544 — this used to be a hand-typed four beside a derived five, with the
#: one-member gap unwritten anywhere. `composite_reference` — which this file's own comment
#: above records as "a third variant with no range check at all" — was in the derived
#: population and absent from the behavioural one, with no assertion tying them together, so
#: a fifth producer joining the derived census would not have joined this one and nobody
#: would have learned that from a green suite. The reason for the gap was real and is
#: recorded here; the member is no longer excluded, it is driven under its own flag.
PLATE_FLAG = {
    "composite_reference": "--plate",
    "encode_control": "--alpha-over",
    "fit_reference": "--alpha-over",
    "make_plate": "--alpha-over",
    "pack_pose_pack": "--alpha-over",
}


def plate_producers():
    """DERIVED: every member of the alpha population, each with its own plate flag."""
    return tuple(sorted(alpha_law_tools()))


PLATE_PRODUCERS = plate_producers()


def test_the_behavioural_population_is_the_derived_one_and_names_every_flag():
    """The two populations in this file must be the same population.

    Size, membership and the property: every derived alpha tool is driven below, and each
    has a flag named here. A member with no flag recorded fails HERE, saying which, rather
    than being silently absent from the refusal test.
    """
    assert set(PLATE_PRODUCERS) == set(RECORDED_ALPHA_TOOLS), {
        "derived but not driven": sorted(set(RECORDED_ALPHA_TOOLS) - set(PLATE_PRODUCERS)),
        "driven but not derived": sorted(set(PLATE_PRODUCERS) - set(RECORDED_ALPHA_TOOLS)),
    }
    assert set(PLATE_FLAG) == set(PLATE_PRODUCERS), {
        "no flag recorded": sorted(set(PLATE_PRODUCERS) - set(PLATE_FLAG)),
        "flag recorded for a non-member": sorted(set(PLATE_FLAG) - set(PLATE_PRODUCERS)),
    }
    # …and the one member that differs is the one the reason names, read off its source
    assert [m for m, f in sorted(PLATE_FLAG.items()) if f != "--alpha-over"] ==         ["composite_reference"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "tools", "composite_reference.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    declared = {a.value for node in ast.walk(tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"
                for a in node.args
                if isinstance(a, ast.Constant) and isinstance(a.value, str)}
    assert "--plate" in declared and "--alpha-over" not in declared, sorted(declared)


def _alpha_kit(tmp_path):
    """A minimal `turn_rgba` kit with its manifest — `composite_reference`'s only input.

    Valid on purpose, for the reason `_drive_with_bad_plate` states: the plate flag is
    parsed after the kit is read, so an invalid kit would be refused by a different andon
    and this test would pass without reaching the parser it exists for.
    """
    import composite_reference as CR

    kit = tmp_path / "turn_rgba"
    kit.mkdir(exist_ok=True)
    arr = np.zeros((12, 8, 4), dtype=np.uint8)
    arr[3:9, 2:6] = (136, 98, 79, 255)
    p = kit / "turn_0.png"
    Image.fromarray(arr, mode="RGBA").save(p)
    (kit / "turnaround_manifest.json").write_text(
        json.dumps({"source": {"glb": "x.glb", "sha256": "deadbeef"},
                    "views": [{"file": "turn_0.png", "azimuth_deg": 270.0,
                               "sha256": CR.sha256_file(str(p))}]}),
        encoding="utf-8")
    return kit


def _drive_with_bad_plate(mod_name, tmp_path):
    """Each producer's `main`, given VALID inputs and an invalid `--alpha-over`.

    Valid inputs on purpose: three of the four parse the flag only after reading their
    source image, so a fake path would be refused by a different andon and the test would
    pass without ever reaching the parser it exists for.
    """
    import importlib

    mod = importlib.import_module(mod_name)
    out = str(tmp_path / mod_name)
    src = str(tmp_path / "src.png")
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(src)
    frames = tmp_path / "frames"
    frames.mkdir(exist_ok=True)
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(frames / "00000.png")
    argv = {
        "fit_reference": [f"--src={src}", f"--out={out}", "--width=8", "--height=8"],
        "make_plate": [f"--src={src}", f"--out={out}", "--width=8", "--height=8",
                       "--why=a reason"],
        "pack_pose_pack": [f"--frames={frames}", f"--out={out}"],
        "encode_control": [f"--frames={frames}", f"--out={out}/v.mkv"],
        "composite_reference": [f"--kit={_alpha_kit(tmp_path)}", "--views=turn_0",
                                f"--out={out}"],
    }[mod_name] + [f"{PLATE_FLAG[mod_name]}=1,2"]
    return mod, argv


@pytest.mark.parametrize("mod_name", PLATE_PRODUCERS)
def test_every_producer_refuses_a_malformed_alpha_over_through_the_one_parser(
        mod_name, tmp_path):
    """The refusal is the TOOL's own typed error carrying `supplied` — never a bare
    `SystemExit` string, and never a different shape in the tool that uploads."""
    import armature_core.errors as errors

    mod, argv = _drive_with_bad_plate(mod_name, tmp_path)
    with pytest.raises(errors.ArmatureError) as e:
        mod.main(argv)
    assert e.value.evidence["supplied"] == "1,2", (mod_name, e.value.evidence)
    # each tool names ITS OWN flag, which is the thing the reader has to retype
    assert PLATE_FLAG[mod_name] in str(e.value), (mod_name, str(e.value))


def test_the_flag_parser_is_one_implementation_read_off_the_ast():
    """The census `test_the_shared_law_is_one_implementation` could not see: every producer
    CALLS `parse_plate`, and none of them splits the flag itself. Read off the AST so a
    comment recording the defect cannot satisfy it."""
    import ast

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for mod in PLATE_PRODUCERS + ("composite_reference",):
        tree = ast.parse(open(os.path.join(root, "tools", f"{mod}.py"),
                              encoding="utf-8").read())
        calls, splits = set(), []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                calls.add(name)
                if (name == "split" and isinstance(f, ast.Attribute)
                        and isinstance(f.value, ast.Attribute)
                        and f.value.attr in ("alpha_over", "plate")):
                    splits.append(mod)
        assert "parse_plate" in calls, mod
        assert splits == [], splits
