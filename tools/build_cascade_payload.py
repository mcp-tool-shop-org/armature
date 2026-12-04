#!/usr/bin/env python
"""build_cascade_payload — the frames->VIDEO chain, batched in a cascade. E13 re-arm, Stage 0.

    <venv-python> tools\\build_cascade_payload.py --uploads=<uploads.json> \\
        --out=<dir> [--fps=16] [--group=27] [--prefix=video/E13_cascade]

S03 built the flat chain and measured it executing at 8 frames and failing at 81:

    BatchImagesNode.execute() got an unexpected keyword argument 'images.image50'

The E13 RE-ARM amendment's probe is the re-shape that failure allows — batch the batches,
with no single node loaded above the observed cap:

    81 x LoadImage -> 3 x BatchImagesNode(27) -> BatchImagesNode(3)
                   -> CreateVideo(fps=16) -> SaveVideo

Nothing here submits anything, and nothing here is new to the catalog: the five classes are
the same five S03 measured `api_node: false` with `get_node`, re-measured again on
2026-08-13 for this run. **A served template is a reference, never a route** — the graph is
built here and gated here.

`--uploads` is the JSON written by an upload step: local frame filename -> the server's
content-addressed name. Frames are ordered by their LOCAL name, which is the frame order;
the server's names are content-addressed and sort into a meaningless order. Sorting by them
would assemble the clip in an arbitrary sequence while every count in every gate still read
correctly — the reason `gate_cascade_topology` checks group ORDER and not only group counts.

--------------------------------------------------------------------------------
Three corrections, 2026-09-03, all measured on this tool

* **The local sort was not a frame order.** An 81-entry map keyed `0.png` .. `80.png`
  built, printed "81 distinct LoadImage nodes -> 3 group batch(es) … groups in frame
  order, every link resolved" and BUILD_CASCADE_OK, while the recorded frame order ran
  `0.png, 1.png, 10.png, …` with `10.png` in slot 2; a 4-frame map plus one
  `reference.png` key was absorbed as a fifth frame. `frame_order` (in
  `build_assembly_payload`) now refuses any key that is not `NNNNN.png` and any gap.
* **No gate related a slot index to a frame index.** `gate_cascade_topology` checks that
  the GROUP nodes appear in order over whatever list `names` happens to be; two slots
  swapped INSIDE a group keeps every count right. `gate_slot_frame_index` is the clause
  that fires on it, and the ordered per-frame source ids go to the shared gate as well.
* **The slot ceiling was the CLI's number, not the module's.** `gate_slot_ceiling` was
  called with `cap=max(--group, 1)`, i.e. the same value that produced the group nodes, so
  for group nodes it checked a direction the construction already bounds: `--group=81`
  built ONE `BatchImagesNode` with 81 auto-grow slots and the gate printed "ceiling 81".
  `assembly.py` states the intended contract — `MAX_SLOTS_PER_NODE` equals `GROUP_SIZE`
  so a widening is a deliberate diff in both places — and the CLI defeated it at runtime
  with no diff. The gate now owns its ceiling; `--group` is passed for it to check
  against that constant, never as the ceiling itself.

Compensator (NAMED_COMPENSATORS): writes JSON under `outputs/`. Compensator: delete the
directory; owner: the executor session. The uploads it references have **no delete
endpoint** on this API surface — they are content-addressed and inert unless a graph names
them, and they persist service-side (the E12 w2/w3 §7 convention).
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from armature_core import assembly as AS  # noqa: E402
from armature_core import route_gates as RG  # noqa: E402
# WAVE 25, F-af838b99: this file's `__main__` block named `GateFailure` and
# `ArmatureError` to pick its own exit code. That choice belongs to
# `armature_core.parts.halt_outcome` now and no other line here names either,
# so the import is dropped rather than left dangling.
from build_assembly_payload import (  # noqa: E402
    FRAME_KEY, assembly_leave_disclosure, canonical_payload_digest, disclosure_lines,
    fetch_recipe, frame_order, frame_source_ids, gate_create_video_fps,
    gate_output_not_overwritten, gate_slot_frame_index, read_json_doc,
    route_report_lines, subject_provenance)

TOOL_VERSION = "E13.2"

__all__ = ["FRAME_KEY", "frame_order", "frame_source_ids", "gate_create_video_fps",
           "gate_slot_frame_index", "build", "build_and_write", "main"]

#: The shared gates own their own ceiling and their own ordering clause:
#: `gate_slot_ceiling(graph, group_size=..., cap=...)` compares the caller's group size
#: against `MAX_SLOTS_PER_NODE` and raises above it, and both topology gates take
#: `expected_sources` — the ordered LoadImage node ids, one per frame, in frame order —
#: and compare slot k to frame k. This tool supplies both. `gate_slot_frame_index` above
#: is this tool's own copy of the slot-to-frame clause, kept because the builder is the
#: tool that authors the payload and the check belongs inside it.

#: Node ids. LoadImages from 200 as S03's flat chain used; the cascade's own nodes are
#: numbered so a group, the final batch and the tail are distinguishable at a glance in a
#: payload record.
FIRST_IMAGE_ID = 200
FIRST_GROUP_ID = 400
FINAL_BATCH_ID = 410
VIDEO_ID = 420
SAVE_ID = 421

#: The frame the uploaded clip actually is — 1024x576, 81 frames, measured off the PNGs by
#: S03 rather than carried from a spec. Supplied to Gate L so its clause is decided rather
#: than INDETERMINATE; what that clause does and does not examine here is in the report.
WIDTH, HEIGHT = 1024, 576


def build(names, fps=16.0, group_size=AS.GROUP_SIZE, prefix="video/E13_cascade"):
    """The API-format cascade. `names` is the server-side upload name per frame, IN ORDER."""
    # `--fps` was written straight into `CreateVideo.fps` with no clause while this tool's
    # OWN record stated the node's measured contract as fps FLOAT (1-120). The gate lives
    # here, inside the function that emits the node, beside the `--group` clause that was
    # already bounded in both directions. One implementation, in `build_assembly_payload`,
    # imported by all five builders that take the flag.
    gate_create_video_fps(fps)
    plan = AS.cascade_plan(len(names), group_size)
    wf = {}

    for i, name in enumerate(names):
        wf[str(FIRST_IMAGE_ID + i)] = {"class_type": "LoadImage", "inputs": {"image": name}}

    group_ids = []
    for gi, (start, stop) in enumerate(plan):
        gid = str(FIRST_GROUP_ID + gi)
        group_ids.append(gid)
        wf[gid] = {"class_type": "BatchImagesNode", "inputs": {
            f"images.image{j}": [str(FIRST_IMAGE_ID + start + j), 0]
            for j in range(stop - start)}}

    wf[str(FINAL_BATCH_ID)] = {"class_type": "BatchImagesNode", "inputs": {
        f"images.image{i}": [gid, 0] for i, gid in enumerate(group_ids)}}
    wf[str(VIDEO_ID)] = {"class_type": "CreateVideo", "inputs": {
        "fps": float(fps), "bit_depth": 8, "images": [str(FINAL_BATCH_ID), 0]}}
    wf[str(SAVE_ID)] = {"class_type": "SaveVideo", "inputs": {
        "filename_prefix": prefix, "format": "auto", "codec": "auto",
        "video": [str(VIDEO_ID), 0]}}
    return wf, group_ids


def build_and_write(argv=None):
    """Build, gate, write — and hand the GRAPH back to an in-process caller.

    Split out of `main` in wave 10 (F-4d6b26ec). `main` used to end `return wf` under
    `raise SystemExit(main())`, so a successful build exited 1: measured as a subprocess on
    an 81-entry padded map, stdout ended `BUILD_CASCADE_OK <path>` with seven green gate
    lines, stderr received 9,673 bytes of the graph dict, and the exit code was 1. This is
    the builder whose cascade helpers the E13 A2 spend arm shares.
    """
    ap = argparse.ArgumentParser(
        description=(
            "Build and gate the CASCADED frames->VIDEO chain (LoadImage x N -> "
            "BatchImagesNode x G -> BatchImagesNode -> CreateVideo -> SaveVideo) from an "
            "upload map. Writes the API graph and its payload record; submits nothing and "
            "loads no weights."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
                "ROUTE: E13's re-arm, Stage 0. This is the supported route for a clip of any length - build_assembly_payload's flat chain was measured executing at 8 slots and failing at 81. The cascade's helpers are the ones the paid E13 A2 arm shares: the same construction is wired into build_r2v_payload's graph to make the reference VIDEO.\n"
                "\n"
                "WHAT A REFUSAL COSTS: nothing but your time, and it is spent here rather than on a submission that bills per attempt."))
    build_opts = ap.add_argument_group("build")
    output_opts = ap.add_argument_group("output")
    build_opts.add_argument("--uploads", required=True,
                       help="the upload step's JSON: local frame filename -> the server's "
                            "content-addressed name. Keys must be zero-padded frame names "
                            "with no gaps; the LOCAL name is the frame order")
    output_opts.add_argument("--out", required=True,
                        help="the directory the graph and its payload record are written into. "
                             "Created below the last gate, so a refusal leaves nothing behind; "
                             "an existing build there is refused unless --overwrite is passed")
    output_opts.add_argument("--overwrite", action="store_true",
                        help="replace an existing graph/record pair in --out. Without it a "
                             "rebuild over an earlier build refuses by name "
                             "(`output_already_exists`) and names both digests")
    build_opts.add_argument("--fps", type=float, default=16.0,
                       help="the CreateVideo rate, inside its measured 1-120 contract "
                            "(default: %(default)s). Presentation only - it is downstream of "
                            "the frames and changes no pixel")
    build_opts.add_argument("--group", type=int, default=AS.GROUP_SIZE,
                       help="frames per group BatchImagesNode; the slot ceiling gate checks it "
                            "against the cascade's own constant (default: %(default)s)")
    build_opts.add_argument("--prefix", default="video/E13_cascade",
                       help="the server-side filename prefix for the saved video "
                            "(default: %(default)s)")
    build_opts.add_argument("--subject", default=None, help="the character whose frames these are. This chain authors no generation, so Gate CANON is not armed here (see the note above `--out`) - but the record is the provenance of the artefact a reviewer opens, and until wave 22 it could not say whose frames it held. Optional: omitted, the record states `subject: null` and WHY, which is a recorded fact rather than a silence")
    a = ap.parse_args(argv)

    out = os.path.abspath(a.out)
    # ⚠ **Not a PARTNER-CREDIT spend, which is narrower than "not a spend"** (wave 22,
    # F-27f76c43, second half; the same correction as `build_assembly_payload`, one
    # wording). This read "Not a spend: same frames->VIDEO pack as assembly, batched."
    # MEASURED: `armature_core.assembly.gate_no_paid_nodes` returns a verdict about
    # allowlisted classes and their recorded `api_node` receipts — a proof about
    # PARTNER-CREDIT nodes. Ordinary Comfy Cloud workflow compute is outside everything it
    # measures. So: no partner-credit node (allowlist-enforced); ordinary Comfy Cloud
    # compute still bills. Gate CANON is not armed here because there is no generation to
    # refuse; the subject rides the record instead (below).
    #
    # `os.makedirs` used to sit HERE, above --uploads being read and above every gate. A
    # refused build therefore left an empty run directory beside real ones. It now sits
    # below the last in-tool gate.

    # ---- wave 22, F-27f76c43. See `build_assembly_payload.subject_provenance`: this
    # record and its sibling's are the two this repo writes for the artefact a maintainer
    # opens, and neither could say whose frames it held.
    subject_block = subject_provenance(a.subject)

    uploads, err = read_json_doc(a.uploads, flag="--uploads", expect_dict=False)
    if err is not None:
        raise AS.AssemblyGate(
            err["message"],
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "input_json_unreadable",
             "flag": err["flag"], "path": err["path"], "error": err["error"]})
    order = frame_order(uploads)             # LOCAL names: 00000.png .. 00080.png
    names = [uploads[k] for k in order]
    if len(set(names)) != len(names):
        raise AS.AssemblyGate(
            f"the upload map carries {len(names)} frames but only {len(set(names))} "
            f"distinct server names: two local frames uploaded to the same object, so the "
            f"cascade would carry a duplicate while every count still read right",
            {"gate": "ASSEMBLY", "andon": "AssemblyGate",
             "clause": "two_frames_share_one_server_name",
             "n": len(names), "distinct": len(set(names))})

    wf, group_ids = build(names, fps=a.fps, group_size=a.group, prefix=a.prefix)

    # ---- the gates, in code, before anything is submitted.
    gate_paid = AS.gate_no_paid_nodes(wf)
    # Re-run for the RECORD; `build` already raised on an illegal rate.
    gate_fps = gate_create_video_fps(a.fps)
    # The gate owns the ceiling. `cap` is NOT passed: handing it the same --group value
    # that produced the group nodes made it check a direction the construction already
    # bounds. `group_size` is offered for the gate to check against its own constant.
    gate_ceiling = AS.gate_slot_ceiling(wf, group_size=int(a.group))
    ordered_ids = frame_source_ids(names, FIRST_IMAGE_ID)
    gate_topo = AS.gate_cascade_topology(wf, len(names), group_ids, FINAL_BATCH_ID,
                                         VIDEO_ID, SAVE_ID, "video", group_size=a.group,
                                         expected_sources=list(ordered_ids))
    # `strict=True`: an un-strict zip truncates to the shorter of the two, so a plan one
    # group short is silently produced and `gate_slot_frame_index` used to return its green
    # sentence having inspected 54 of 81 slots (wave 8, F-ad45bc42). The gate carries its
    # own coverage clause now; this is the pairing refusing to build the short plan at all.
    slot_plan = [(gid, start, stop) for (start, stop), gid
                 in zip(AS.cascade_plan(len(names), a.group), group_ids, strict=True)]
    gate_index = gate_slot_frame_index(wf, names, slot_plan, FIRST_IMAGE_ID)
    # Gate ROUTE. `carries_no_sampler=True` is the CHECKED form of the sentence this
    # comment used to make with `require_pinned_seeds=False` (wave 12, F-60a1222b) — the same
    # swap as in `build_assembly_payload`, one wording. The assertion is checked, not obeyed:
    # a sampler in this graph refuses here rather than riding a green "NOT CHECKED".
    gate_route = RG.verify(wf, family="wan", carries_no_sampler=True,
                           frame=(WIDTH, HEIGHT, len(names)))

    record = {
        "tool": "build_cascade_payload", "tool_version": TOOL_VERSION,
        # whose frames these are — or an explicit null with its reason (wave 22, F-27f76c43)
        "subject": subject_block,
        "chain": ("LoadImage x N -> BatchImagesNode x G (group) -> BatchImagesNode (final) "
                  "-> CreateVideo -> SaveVideo"),
        "n_frames": len(names), "fps": float(a.fps),
        "group_size": int(a.group),
        "plan": [list(p) for p in AS.cascade_plan(len(names), a.group)],
        "inferred_slot_cap": AS.INFERRED_SLOT_CAP,
        "inferred_slot_cap_note": (
            "INFERRED from S03's single error message naming images.image50 as unexpected, "
            "with 8 slots executing. No submission was made at 49, 50 or 51 slots, so the "
            "boundary is not located and this number is not a measurement."),
        "resolution": [WIDTH, HEIGHT],
        "filename_prefix": a.prefix,
        "frame_order": order,
        "uploads": {k: uploads[k] for k in order},
        "node_ids": {"first_image": FIRST_IMAGE_ID, "groups": group_ids,
                     "final_batch": FINAL_BATCH_ID, "video": VIDEO_ID, "save": SAVE_ID},
        "node_contracts_measured": {
            "when": "2026-08-13, get_node (re-measured for the E13 re-arm)",
            "BatchImagesNode": "images COMFY_AUTOGROW_V3 -> IMAGE; api_node false",
            "CreateVideo": ("images IMAGE + fps FLOAT (1-120, default 30), optional audio "
                            "and bit_depth INT (8-10) -> VIDEO; api_node false, "
                            "output_node false"),
            "SaveVideo": ("video VIDEO + filename_prefix STRING + format COMBO(auto,mp4) + "
                          "codec dynamic COMBO(auto,h264) -> VIDEO; api_node false, "
                          "output_node TRUE"),
            "LoadImage": "image COMBO -> IMAGE, MASK; api_node false",
        },
        "frame_source_ids": list(ordered_ids),
        "gates": {"ASSEMBLY_paid": gate_paid, "CREATE_VIDEO_fps": gate_fps,
                  "CASCADE_ceiling": gate_ceiling,
                  "CASCADE_topology": gate_topo,
                  "CASCADE_slot_frame_index": gate_index, "ROUTE": gate_route},
        # Wave 20, F-dba1bcd8. The tie between THIS record and the graph beside it.
        "payload_sha256": canonical_payload_digest(wf),
    }
    # Wave 34, F-d092c186 / F-dc84b444 — leave-the-rig disclosure + fetch recipe.
    disc = assembly_leave_disclosure(route_verdict=gate_route.get("verdict"))
    record["disclosure"] = disc
    recipe = fetch_recipe(
        node_map={}, video_nodes=(str(SAVE_ID),),
        root_hint="outputs/E13/runs",
        taps=[{"node": str(SAVE_ID), "class_type": "SaveVideo", "subdir": None}])
    record.update(recipe)

    # Below the last in-tool gate: a refuse leaves no output directory.
    graph_path = os.path.join(out, "E13-cascade.api.json")
    record_path = os.path.join(out, "E13-cascade-payload-record.json")
    # ---- Gate PAYLOAD · ANDON, wave 28 (F-5fd16451). Both filenames are FIXED, so a rebuild
    # into the same `--out` always lands on the prior pair. ONE implementation, imported from
    # the module this builder already imports eight names from. ABOVE `os.makedirs`, like
    # every other refusal here: a refuse leaves no output directory.
    gate_overwrite = gate_output_not_overwritten(
        [graph_path, record_path], out, a.overwrite, AS.AssemblyGate, gate="PAYLOAD")
    record["gates"]["PAYLOAD_overwrite"] = gate_overwrite
    record["out_dir_pre_existed"] = gate_overwrite["out_dir_pre_existed"]
    record["overwrote"] = gate_overwrite["overwrote"]

    os.makedirs(out, exist_ok=True)          # scripts create their own output directories
    with open(graph_path, "w", encoding="utf-8") as fh:
        json.dump(wf, fh, indent=2, ensure_ascii=False)
    with open(record_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, ensure_ascii=False)

    print(f"nodes            {len(wf)}")
    print(f"groups           {len(group_ids)} of at most {a.group}")
    print(f"paid-node gate   {gate_paid['verdict']}")
    print(f"slot ceiling     {gate_ceiling['verdict']}")
    print(f"topology gate    {gate_topo['verdict']}")
    print(f"slot->frame gate {gate_index['verdict']}")
    for line in route_report_lines(gate_route):
        print(line)
    # Wave 28, F-5fd16451: the digest that ties this record to this graph, and the overwrite
    # receipt, so two runs into one `--out` are distinguishable in a scrollback.
    print(f"payload sha256   {record['payload_sha256']}")
    print(f"overwrite        {gate_overwrite['verdict']}")
    for line in disclosure_lines(disc):
        print(line)
    print("BUILD_CASCADE_OK " + json.dumps({"path": graph_path}, ensure_ascii=False))
    return wf


def main(argv=None):
    """The process exit code, and nothing else. 0 = built; a gate raises."""
    build_and_write(argv)
    return 0


if __name__ == "__main__":
    # The exit convention, wave 8 (F-3f642bd9), through the ONE handler wave 22 built and
    # wave 25 adopted here (F-af838b99): 2 = a gate refused (any `ArmatureError`;
    # `GateFailure` is one), 1 = this tool crashed, and the record is the six keys
    # `run_tool_main` prints — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —
    # as strict JSON (`allow_nan=False`) with `halt_keysafe` applied to the evidence.
    # ⚠ argparse's own usage errors ALSO exit 2, so a wrapper keys on the
    # `BUILD_CASCADE_HALT` sentinel this handler prints, never on the code alone.
    # The local three-key copy this replaces, and what it cost, are described in full at
    # `gate_saved_graph.py`'s block — one description, thirteen adopters, no second spelling.
    from armature_core.parts import run_tool_main  # noqa: E402

    run_tool_main(main, "BUILD_CASCADE")

