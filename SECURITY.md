# Security Policy

## What armature is, for the purposes of this policy

armature is a set of local Python instruments plus headless Blender scenes that stage a
canonical character mesh, render per-frame control sequences and reference plates from it,
and measure what comes back from a video model. The experiment record is a repository you
clone and run — not a service, not a daemon. Every instrument is invoked as
`python tools/<name>.py` (or `blender -b -P tools/<name>.py -- …`) against paths the
operator types. The measured pieces also install: `armature_core` ships as
`armature-studio` on PyPI and `@mcptoolshop/armature-studio` on npm (latest **0.11.0**).
*(Manifest target `v0.11.0`, pending tag cut; latest cut and published git tag is `v0.10.0`.)*
*The prior sentence read "not a published package"; that expired on 2026-08-15.*

Generation itself runs on Comfy Cloud and is submitted only when the operator invokes it
explicitly (`tools/build_uploads_payload.py` and `tools/build_submit_payload.py --live`, or
outside these scripts). **No credential for that service, or any other, lives in this repo.**

That shapes the whole policy below: the attack surface is the surface of *running these
scripts on your own machine against your own files*, and this document's job is to say
exactly what they do.

## Supported versions

| Version | Supported |
|---------|-----------|
| `main` | Yes — the record is the product; `main` is the only supported state |

`main` carries the current state of every instrument and the evidence behind it. There is
no backport policy and no SLA; tagged releases exist (`v0.11.0` is current in manifests,
pending tag cut; `v0.10.0` is the latest cut git tag — see [CHANGELOG.md](CHANGELOG.md)) and
`main` remains the only supported state.

**Published packages.** `armature-studio` (PyPI) and `@mcptoolshop/armature-studio` (npm)
are built and published by GitHub Actions from a tagged release, authenticated by **OIDC
Trusted Publishing**: no long-lived registry token exists in this repository, in its secrets,
or on any developer machine. npm provenance is attested only when the repository is public
(`release.yml` branches on `github.event.repository.private`; this repository is public, so
v0.11.0 carries provenance once tagged and published; `v0.10.0` is the latest published
tag). A release is gated on the suite passing — including under `-O`,
where a check written as `assert` would vanish — on the classifier gate (the Trove rows the
artifact actually carries), and on the git tag, `pyproject.toml` and `npm/package.json`
agreeing on the version.

## Reporting a vulnerability

Email: **64996768+mcp-tool-shop@users.noreply.github.com**

Include:

- Description of the vulnerability
- Steps to reproduce
- The commit sha affected
- Potential impact

### Response timeline

| Action | Target |
|--------|--------|
| Acknowledge report | 48 hours |
| Assess severity | 7 days |
| Release fix | 30 days |

## Threat model — measured, not asserted

Every claim below was checked against the tree rather than assumed (originally 2026-08-13;
network-import claims re-verified 2026-12-25). The
commands are given where a reader would want to re-run them.

### Data touched

- **Meshes, renders, videos, images and JSON on local disk**, at paths the operator passes
  on the command line. The tools read and write freely inside whatever directory you name.
  Generated artifacts land under `outputs/`, which is git-ignored — the record this repo
  keeps is specs, reports, provenance JSON and sha256 manifests, never the binaries.
- **`docs/index/armature.db`** — a SQLite+FTS5 index *derived* from this repo's own
  markdown, with its sidecar certificate. It holds no input that did not come from files
  already in this repo, and `tools/armature_index.py` regenerates it from scratch.
- **Read-only sibling trees.** Canonical assets are consumed from `<repo>/../facet/` and
  `<repo>/../training/` and are never written to.

### Data NOT touched

- **No stored credentials of any kind.** None are present in the tree, and none are ever
  written to disk or argv. Swept every tracked file for
  provider-prefixed keys, `ghp_` / `github_pat_`, Slack tokens, AWS access-key ids, private
  key blocks, bearer tokens and inline `api_key` / `password` assignments: **zero matches**.
  `git ls-files` carries no `.env`, `.pem`, `.key` or credential-shaped file, and those
  patterns are git-ignored besides. Only when the operator explicitly invokes live cloud
  upload/submission (`tools/build_uploads_payload.py` or `tools/build_submit_payload.py --live`)
  do those two tools read `COMFY_CLOUD_API_KEY` (or `--api-key-env`) from the environment and
  feed it to `curl -K -` (`curl.exe` on Windows, `curl` on POSIX) over stdin for that single HTTPS request.
- **No telemetry, analytics, crash reporting or usage counting.** None is collected and
  none is sent. There is no opt-out because there is nothing to opt out of.

### Network egress

**Zero third-party networking libraries (`requests`, `aiohttp`, `httpx`) are imported anywhere in `tools/`** (`tests/test_packaging.py:34` carries one metadata-only exception, `import requests.utils` for `NETRC_FILES`, with zero network calls — matching `GOVERNANCE.md`) — cloud-route egress runs strictly via native `curl` (`curl.exe` on Windows, `curl` on POSIX) over HTTPS when explicitly invoked by the operator. Two opt-in local studio modules use Python stdlib HTTP bound to `127.0.0.1` by default when explicitly invoked: `tools/armature_core/review_desk.py` (`http.server` / `http` / `urllib.parse`, localhost review server) and `tools/armature_core/wan22_local_driver.py` (`urllib.request`, local ComfyUI HTTP client).

Egress exists in exactly one shape, and it is worth naming precisely rather than claiming
it away:

| tool | what it does |
|---|---|
| `tools/fetch_run.py` | shells out to `pwsh` → native `curl` (`curl.exe` on Windows, `curl` on POSIX, resolved via `ARMATURE_CURL_BIN`, `--proto =https`) to download the files listed in an operator-supplied `get_output` dump |
| `tools/fetch_t2v_run.py` | delegates to `fetch_run.download` (one shared downloader; no second command builder) |
| `tools/build_uploads_payload.py` | when invoked to upload, shells out to native `curl` (`curl.exe` on Windows, `curl` on POSIX, `--proto =https -K -`) to upload planned input assets to the operator's validated HTTPS Comfy Cloud endpoint |
| `tools/build_submit_payload.py` | dry-run by default; only with `--live` shells out to native `curl` (`curl.exe` on Windows, `curl` on POSIX, `--proto =https -K -`) to submit a re-armed graph (and optionally `--wait` poll `/api/history/<prompt_id>`) against the operator's spend ceiling |

`tools/build_routes_payload.py` dispatches to the builders and tools above and adds no separate
network egress path. All four egress tools contact **only HTTPS endpoints or URLs the operator explicitly supplied**, with bounded
connect and request timeouts (`--connect-timeout`, `--max-time`). Aside from the two opt-in
`127.0.0.1` stdlib HTTP modules named above (`review_desk.py` and `wan22_local_driver.py`),
nothing in `armature_core` or the test suite makes a network call.

### Other processes invoked

`blender` (18 call sites — headless only, `-b -P`), `ffmpeg` (encode/decode of control
video, with a round-trip gate on the result), and `pwsh` / `powershell` for the two fetch
tools above. All are expected on `PATH` or given as absolute paths by the operator.

### Permissions required

Ordinary user permissions. No elevation, no service installation, no registry or
system-settings writes, no scheduled tasks. The tools need read/write on the directories
you point them at, a GPU for the render stage, and Blender for the staging and render
stages.

### Known sharp edges, disclosed rather than claimed away

- **File operations are not sandboxed.** There is no allow-list of directories and no
  confinement — a tool writes wherever its arguments say. Treat these as research
  instruments you are running deliberately, not as a hardened CLI. Point them at scratch
  trees.
- **Tools assume sibling checkouts and Windows default paths.** Operational tools assume sibling checkouts (`facet`, `training`, `record-index`), and `ARMATURE_BLENDER` defaults to a Windows program path (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`), so most tools will not run unmodified on another machine without overriding those environment levers.
- **Unexpected failures surface as Python tracebacks.** Deliberate refusals do not: every
  gate raises a typed `ArmatureError` subclass carrying the measurement that fired it
  (`tools/armature_core/errors.py`), and **none of them is an `assert`** — an `assert` is
  deleted by `-O` or `PYTHONOPTIMIZE=1`, so the suite is run a second time under `-O` in CI
  to prove the gates still raise. Deliberate refusals use typed `ArmatureError` gates and the
  exit `0`/`1`/`2` `<TOOL>_HALT` contract, while unexpected exceptions in research scripts
  (and unhandled crashes) print a raw traceback with no `--debug` flag gating them.
- **No `--allow-*` escape hatches, and that is the ruling, not an omission.** Where a tool
  performs an irreversible step, the gate lives *inside* that tool and raises — no shell
  chain separation, no skip flag. An opt-in override would be a regression against that
  ruling rather than an improvement.
- **Third-party generation tiers carry their own terms.** Any route that sends assets
  through a hosted tier documents what rides with it — the providers' data-use and training
  posture, AI-content disclosure duties and watermark policy — in that route's spec and
  route docs, grounded in the fetched documents in `docs/license-map.md`. Fully-local routes
  state that nothing leaves the rig.

## Scope

In scope: the instruments in `tools/`, the test suite in `tests/`, the site under `site/`,
and the CI workflows.

Out of scope: the third-party models, services and runtimes the pipeline invokes (Blender,
ComfyUI / Comfy Cloud, ffmpeg, and every generation model). Their commercial-use and
licence positions are tracked in `docs/license-map.md`; their security is theirs.
