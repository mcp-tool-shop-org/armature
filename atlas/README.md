# armature: how it works

Mapped at 2026-12-19 from commit ccf97c3 by Atlas 1.29.0.

## What this is

9 parts, mostly Python (345 files), Astro (5), CSS (2), JavaScript (2), TypeScript (2) and PowerShell (1). Work enters through 6 doors; the busiest is ci, which reaches 6 parts. It publishes to PyPI and @mcptoolshop/armature-studio to npm. It deploys a site to GitHub Pages. People run armature.

## What changed since 2026-12-08 (bc9b848)

- tests now imports the repository root.
- ci's pull request trigger now also names `CODE_OF_CONDUCT.md`, `GOVERNANCE.md` and `verify.py`.
- ci's push trigger now also names `CODE_OF_CONDUCT.md`, `GOVERNANCE.md` and `verify.py`.
- outputs/verify is now written by verify.py.
- .github/actions/clean-room/classifier_gate.py is now also read by verify.py.
- .github/actions/clean-room/lazy_import_probe.py is now also read by verify.py.
- And 12 more new writers and readers of places.
- 6 files added and 19 changed content, across 6 parts.

## What comes in

1. **ci.** On a pull request touching 51 paths; on a push touching 51 paths; or by hand. Runs npm/bin/armature.mjs, tests/, tools/armature_core/cli.py and 3 more; checks tools/.
2. **release.** When a release is published; or by hand. Runs tools/armature_core/cli.py and tests/; checks tools/.
3. **pages.** On a push to main touching 2 paths; or by hand. Runs site/astro.config.mjs and site/src/.
4. **OpenSSF Scorecard.** On a `branch_protection_rule` event; on a schedule (`37 21 * * 1`), Monday at 21:37 UTC; or by hand. Runs no file this map can see.
5. **armature** (a command people run, from npm/package.json). Runs npm/bin/armature.mjs.
6. **armature** (a command people run, from pyproject.toml). Runs tools/armature_core/cli.py.

## What happens through ci

1. The workflow runs npm/bin/armature.mjs in npm, site/astro.config.mjs and site/src/ in the site, tests/ in tests, and tools/armature_core/cli.py in tools; it checks tools/ in tools.
   1. Inside tests/test_amend_w12_core_gates.py, `test_the_three_gate_p_clauses_refuse_an_infinite_diagonal_too` does, in order: `__init__.py` (tools, 3 steps).
   2. Inside tests/test_amend_w6_andons.py, `test_load_pinned_camera_refuses_to_run_with_no_expectation` does, in order: `__init__.py` (tools, 3 steps).
   3. Inside tests/test_assembly.py, `test_the_slot_index_gate_catches_a_permuted_slot_that_topology_calls_clean` does, in order: `build` (tools), `gate_batch_topology`, `gate_slot_frame_index`, `gate_batch_topology` and `gate_slot_frame_index`.
   4. Inside tests/test_cascade.py, `test_a_within_group_slot_swap_is_caught_by_the_index_gate` does, in order: `build` (tools), `cascade_plan`, `gate_slot_frame_index`, `gate_cascade_topology` and `gate_slot_frame_index`.
   5. **`build`** (tools) runs, in order: `gate_create_video_fps` and `cascade_plan`.
   6. Inside tests/test_donor_gate.py, `test_the_motion_threshold_bites_at_the_stated_number` does, in order: `__init__.py` (tools, 8 steps).
   7. Inside tests/test_instruments_amend_w18_optics.py, `test_every_float_flag_in_both_parsers_is_bounded_by_name` does, in order: `_fn` and `read_source`.
   8. Inside tools/armature_core/cli.py, `main` does, in order: `add_spend_flags`, `known_hosted_tiers` and `items`.
   9. Or, when `a.cmd == "canon"`, `main` does `emit_halt` instead.
2. That reaches fuzz (1 file) and the repository root (1 file).

## Who reads the results

ci writes nothing this map can see.

## The other doors

**release** runs tools/armature_core/cli.py and tests/, checks tools/, reaches fuzz and the repository root, and publishes to PyPI and @mcptoolshop/armature-studio to npm (on a run by hand, only with rehearse false).

**pages** runs site/astro.config.mjs and site/src/, and deploys the site on main.

**OpenSSF Scorecard** runs no file this map can see and uploads a SARIF report to code scanning.

**armature** (a command people run, from npm/package.json) runs npm/bin/armature.mjs.

**armature** (a command people run, from pyproject.toml) runs tools/armature_core/cli.py.

## What breaks what

- **tools** is imported by 2 parts (.github, fuzz), and by 1 more only from tests; it sits on the path of 3 doors.
- **fuzz** is imported only from tests, by 1 part (tests), and sits on the path of 2 doors.
- **the repository root** is imported only from tests, by 1 part (tests), and sits on the path of 2 doors.
- **npm** is imported by no other part and sits on the path of 2 doors.
- **the site** is imported by no other part and sits on the path of 2 doors.
- **tests** is imported by no other part and sits on the path of 2 doors.

## What tends to change together

- **tools/author_walk.py** and **tools/lift_solve.py** changed together in 16 of 20 commits, inside the tools part.
- **tools/make_binding_sheet.py** and **tools/make_parts_sheet.py** changed together in 16 of 20 commits, inside the tools part.
- **tools/build_camera_i2v_payload.py** and **tools/build_i2v_payload.py** changed together in 22 of 28 commits, inside the tools part.
- **tools/preview_walk.py** and **tools/render_performer.py** changed together in 16 of 22 commits, inside the tools part.
- **tools/rig_bake.py** and **tools/rig_repair.py** changed together in 13 of 19 commits, inside the tools part.

Window: 180 days; a pair counts from 10 shared commits, since 102 source files reach 10 revisions; the floor falls to 3 when fewer than 20 do.

## What no test touches

Every code part is touched by at least one test.

npm is tested only by its package's own test script, which a workflow runs.

verify.py runs in no workflow.

## Written but never read

No place this map can see is written, so none goes unread.

## Helpers that look duplicated

No two parts export a helper that looks alike.

## Generated, never hand-edited

Nothing in this repository writes to a tracked place this map can see.

## Hand-authored

People write .github/, docs/, the repository root and site/. The data in specs/ is written by no code this map names; 113 writes with paths built at run time may land here.

## Where to start

.github/workflows/ci.yml → tools/armature_core/cli.py → tools/armature_core/route_gates.py → tools/armature_core/canon.py → tools/armature_core/canon_census.py → tools/armature_core/errors.py

Read those in order to follow one pull request end to end.

Beside the path, tools/armature_core/cli.py also calls tools/armature_core/parts.py.

## What this map cannot see

- 44 imports could not be resolved: `tests/blender/test_check_pack.py` imports `conftest`, which is no module on its import path and no declared dependency; `tests/blender_stub.py` imports a path built at run time; `tests/conftest.py` imports a path built at run time; and 41 more.
- 113 writes and 60 reads use paths built at run time and are not named here.
- 1 write goes to places this repository does not track, so it is not listed as generated.
- 86 writes and 174 reads go to a path their caller passes, not to this repository.
- 4 writes go to the directory the command is run in, not to this repository.
- 4 commands are built at run time and not followed.

Regenerate with `npx --yes @dogfood-lab/atlas map`.
