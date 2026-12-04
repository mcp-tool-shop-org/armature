#!/usr/bin/env python
"""analyze_p3 — the sign and shape of the normalization difference.

    <venv-python> tools/analyze_p3.py --run=<run dir> --out=<p3_sign.json>

`stage_render` records P3's magnitude. This records its **direction**: whether the
per-shot window makes near surfaces darker and far surfaces lighter, and where the
crossover sits. Measured in the 8-bit space that actually ships, from the emitted PNGs
— not from the float masters — because 8-bit is what a consumer sees (F19: the
conditioning image is an RGB PNG, hard-capped at 8 bits).

Reports both normalizations. Chooses neither.
Halt contract: exit 0 on success, 2 on a deliberate refusal (one <TOOL>_HALT JSON line; evidence.clause is the branch word), 1 on a crash. See README §"Reading a halt" and armature_core.parts.run_tool_main.
"""

import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from encode_control import runtime_provenance  # noqa: E402

from armature_core.errors import ArmatureError  # noqa: E402
from make_sheet import parse_argv  # noqa: E402


class AnalyzeP3Error(ArmatureError):
    """This analysis cannot be run as asked. One typed refusal for this tool.

    `args["run"]` answered a missing flag with a bare `KeyError: 'run'`, and a token that
    had lost its leading `--` (`run=missing/x`) registered the key `n` — `token[2:]` — before
    dying with the same one-word KeyError, naming neither the flag it wanted nor the token
    it got.

    ⚠ **CORRECTED IN PLACE, wave 25 (F-c66ad0c4).** The filed row named this module as one
    of four in the domain that "contain NO refusal at all", measured by an AST walk for
    `raise` statements — 0 here. The walk is right and the conclusion was not: this module
    holds three refusals, all of them `AnalyzeP3Error`, reached through
    `make_sheet.parse_argv(..., exc=AnalyzeP3Error)` — the delegated-raise edge
    `tests/test_refusal_clauses.py::_raising_parameters` was built in wave 16 to see
    (F-d426d4bd), and the same edge is why `AnalyzeP3Error` is recorded there as
    deliberately single-site. Counting `raise` statements per module is not the same
    question as counting refusals, and this is the module where the two answers differ.

    What the walk DID find, and what wave 25 closes: the argument refusals fired and then
    `analyze(args["run"])` opened `<run>/manifest.json` with a bare `open`, so a `--run`
    naming a directory that is not a run directory — the most likely wrong value the flag
    can take — died as a `FileNotFoundError` on a path the operator had not typed.
    """


def _arr(path):
    with Image.open(path) as img:
        a = np.array(img)
        return a.astype(bool) if img.mode == "1" else a.astype(np.int16)


def analyze(run_dir):
    # ---- ANDON, before a frame is opened: `--run` names a run directory `stage_render`
    #      wrote, and that directory's manifest states its frame count. Each of the three
    #      was a bare subscript or a bare `open` one line below this comment.
    manifest_path = os.path.join(run_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise AnalyzeP3Error(
            f"no manifest at {manifest_path}; --run names the run directory "
            f"`stage_render` wrote, and every number this tool publishes is read out of "
            f"that run's own frames",
            {"gate": "INPUT", "andon": "AnalyzeP3Error",
             "clause": "run_manifest_is_not_on_disk",
             "flag": "--run", "run": run_dir, "file": manifest_path})
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    if "frame_count" not in manifest:
        raise AnalyzeP3Error(
            f"{manifest_path} carries no frame_count; the sweep below is `range(count)` "
            f"and a run whose length is not stated cannot be swept",
            {"gate": "INPUT", "andon": "AnalyzeP3Error",
             "clause": "run_manifest_is_missing_a_key",
             "run": run_dir, "file": manifest_path, "missing": ["frame_count"],
             "given": sorted(manifest) if isinstance(manifest, dict) else None})
    count = manifest["frame_count"]
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise AnalyzeP3Error(
            f"{manifest_path} declares frame_count={count!r}; must be a positive integer",
            {"gate": "INPUT", "andon": "AnalyzeP3Error",
             "clause": "frame_count_not_positive",
             "run": run_dir, "file": manifest_path, "frame_count": repr(count)})

    frames, all_signed, all_dpf = [], [], []
    for i in range(count):
        name = f"{i:05d}.png"
        mask = _arr(os.path.join(run_dir, "mask", name))
        d_pf = _arr(os.path.join(run_dir, "depth_perframe", name))[mask]
        d_ps = _arr(os.path.join(run_dir, "depth_pershot", name))[mask]
        signed = (d_ps - d_pf).astype(np.int32)

        if d_pf.size:
            med = int(np.median(d_pf))
            near, far = d_pf > med, d_pf < med
            at_med = d_pf == med
            n_near = int(near.sum())
            n_far = int(far.sum())
            n_at = int(at_med.sum())
            frac_at = float(n_at) / float(d_pf.size)
            mean_near = float(signed[near].mean()) if near.any() else None
            mean_far = float(signed[far].mean()) if far.any() else None
            mean_abs = float(np.abs(signed).mean())
            max_abs = int(np.abs(signed).max())
            frac_darker = float((signed < 0).mean())
            frac_lighter = float((signed > 0).mean())
        else:
            med = None
            n_near = n_far = n_at = 0
            frac_at = mean_near = mean_far = None
            mean_abs = max_abs = frac_darker = frac_lighter = None
        frames.append({
            "frame": i,
            "n_px": int(mask.sum()),
            "median_d_perframe": med,
            "n_near_half": n_near,
            "n_far_half": n_far,
            "n_at_median": n_at,
            "frac_at_median": frac_at,
            "mean_signed_near_half": mean_near,
            "mean_signed_far_half": mean_far,
            "mean_abs_levels": mean_abs,
            "max_abs_levels": max_abs,
            "frac_darker": frac_darker,
            "frac_lighter": frac_lighter,
        })
        if d_pf.size:
            all_signed.append(signed)
            all_dpf.append(d_pf)

    if not all_signed:
        raise AnalyzeP3Error(
            f"{run_dir} contains 0 masked pixels across {count} frame(s); cannot compute P3 statistics",
            {"gate": "INPUT", "andon": "AnalyzeP3Error",
             "clause": "no_masked_pixels_to_analyze",
             "run": os.path.abspath(run_dir), "n_frames": count})

    signed = np.concatenate(all_signed)
    dpf = np.concatenate(all_dpf)

    crossover = None
    # ---- WAVE 25 (F-78852870): three dead lines are DELETED, and the comment that stood
    #      above them moves to the code that actually derives `crossover`.
    #
    #      They read:
    #          # crossover: the per-frame depth level at which the sign flips
    #          order = np.argsort(dpf)
    #          dpf_s, signed_s = dpf[order], signed[order]
    #          flips = np.flatnonzero(np.diff(np.sign(np.maximum.accumulate(
    #              np.where(signed_s > 0, 1, -1)))))
    #
    #      `flips` was computed and never used: measured on `580af47` in this worktree,
    #      `grep -n 'flips' tools/analyze_p3.py` returned the comment and that one line and
    #      nothing else, and `dpf_s` - the sorted array the expression consumes - was
    #      likewise assigned and read nowhere. The `crossover` this tool publishes is
    #      derived instead from the 8-level binned means below, which is a DIFFERENT
    #      quantity from a monotone accumulate over signs. The dead expression sat directly
    #      under the comment describing what the crossover IS, so a reader reasonably took
    #      it for the crossover's implementation and a later maintainer could "restore" it
    #      and publish a different number under the same key.
    bins = np.arange(0, 257, 8)
    means = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        sel = (dpf >= lo) & (dpf < hi)
        means.append({"d_perframe_bin": [int(lo), int(hi)],
                      "n_px": int(sel.sum()),
                      "mean_signed_levels": float(signed[sel].mean()) if sel.any() else None})
    # crossover: the per-frame depth LEVEL at which the binned mean signed difference
    # changes sign - the first bin boundary where the per-shot normalisation stops making
    # surfaces lighter and starts making them darker. This sweep is the derivation; there
    # is no second one.
    for a, b in zip(means[:-1], means[1:]):
        if a["mean_signed_levels"] is None or b["mean_signed_levels"] is None:
            continue
        if a["mean_signed_levels"] > 0 >= b["mean_signed_levels"]:
            crossover = int(b["d_perframe_bin"][0])
            break

    per_frame_dir = {
        "frames_where_near_half_is_darker": sum(
            1 for f in frames if f["mean_signed_near_half"] is not None and f["mean_signed_near_half"] < 0
        ),
        "frames_where_far_half_is_lighter": sum(
            1 for f in frames if f["mean_signed_far_half"] is not None and f["mean_signed_far_half"] > 0
        ),
        # A count with no denominator is the thing this repo refuses. These two counts are
        # over frames whose respective half was NON-EMPTY, and the excluded population is
        # named beside them: a frame with no near half and a frame whose near half is not
        # darker used to be the same number.
        "frames_with_no_near_half": sum(
            1 for f in frames if f["mean_signed_near_half"] is None),
        "frames_with_no_far_half": sum(
            1 for f in frames if f["mean_signed_far_half"] is None),
        "n_px_at_median_excluded_from_both_halves": sum(
            f["n_at_median"] for f in frames),
        "n_px_masked_total": sum(f["n_px"] for f in frames),
        "n_frames": count,
    }

    return {
        "run": os.path.abspath(run_dir),
        "unit": ("8-bit levels of the emitted PNG; positive = per-shot is lighter. The "
                 "near/far split is STRICT about each frame's own median (near = d_pf > "
                 "median, far = d_pf < median), so pixels AT the median are in NEITHER "
                 "half; `n_near_half` / `n_far_half` / `n_at_median` per frame sum to "
                 "`n_px` and are the denominators of the two signed means."),
        "n_geometry_px_total": int(signed.size),
        "mean_abs_levels": float(np.abs(signed).mean()),
        "max_abs_levels": int(np.abs(signed).max()),
        "mean_signed_levels": float(signed.mean()),
        "frac_darker_under_per_shot": float((signed < 0).mean()),
        "frac_lighter_under_per_shot": float((signed > 0).mean()),
        "frac_identical": float((signed == 0).mean()),
        "crossover_d_perframe_level": crossover,
        "direction": per_frame_dir,
        "binned_mean_signed": means,
        "per_frame": frames,
    }


def help_text():
    """`--help` output for analyze_p3 (F-f31fc12f)."""
    headline = ((__doc__ or "").strip().splitlines() or [None])[0]
    return "\n".join([
        "usage: <venv-python> tools/analyze_p3.py --run=<run dir> [--out=<p3_sign.json>]",
        "",
        headline,
        "",
        "arguments:",
        "  --run=<dir>   stage_render run directory holding manifest.json and depth/mask PNGs",
        "  --out=<path>  optional JSON path where the full P3 sign report is written",
    ])


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv[1:])
    if any(t in ("--help", "-h") for t in argv):
        print(help_text())
        raise SystemExit(0)
    # The refusal `make_sheet.parse_argv` carries, called rather than copied: two
    # hand-rolled parsers, one implementation, and both name the flag they wanted.
    # `--out` stays OPTIONAL here (the tool prints its P3_SIGN summary either way and only
    # writes the record when asked) -- the refusal added is the one for a MISSING --run and
    # for a token that is not `--key=value`, not a new requirement.
    args = parse_argv(argv, required=("run",), optional=("out",), help_fn=help_text,
                      tool="analyze_p3", exc=AnalyzeP3Error)
    report = analyze(args["run"])
    if "out" in args:
        os.makedirs(os.path.dirname(os.path.abspath(args["out"])), exist_ok=True)
        with open(args["out"], "w", encoding="utf-8") as fh:
            report.update(runtime_provenance())
            json.dump(report, fh, indent=2, allow_nan=False)
    print("P3_SIGN " + json.dumps({
        k: report[k] for k in (
            "mean_abs_levels", "max_abs_levels", "mean_signed_levels",
            "frac_darker_under_per_shot", "frac_lighter_under_per_shot",
            "crossover_d_perframe_level", "direction",
        )
    }, allow_nan=False))
    return 0


if __name__ == "__main__":
    # WAVE 25 (F-68f3fb4b): the ONE `__main__` halt handler, adopted BY IMPORT from
    # `armature_core.parts` (wave 22, SEAM 1 — core-solvers' file). This tool was one of
    # the 29 in `tests/test_instrument_exits.py::CPYTHON_HALT_CONTRACT_PENDING`: its
    # typed refusals reached the operator as a stdlib traceback at exit 1 — the code this
    # repo reserves for a crash — and the evidence dict naming the clause reached nothing.
    # Never copied; the point of the seam is that this block is one function with one home.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "ANALYZE_P3")
