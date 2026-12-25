# Project Governance

`armature` (`mcp-tool-shop-org/armature`) is maintained under the
`mcp-tool-shop-org` organization as an open-source, MIT-licensed GLB staging and
control-sequence pipeline.

## Roles & Decision Authority

- **Maintainers (`mcp-tool-shop-org`):** Hold final merge, release-tag, and
  security-advisory authority across `armature-studio` (PyPI) and
  `@mcptoolshop/armature-studio` (npm).
- **Contributors:** Submit issues, pull requests, and documentation improvements
  under the MIT License and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Experimental Governance:** Non-trivial pipeline or visual-route changes are
  recorded under `docs/experiments/` following the `spec -> report -> ruling`
  workflow described in [docs/engineering-rules.md](docs/engineering-rules.md).
  Human visual inspection of `control | output | reference | provenance` sheets
  is the final verdict for character identity.

## Contribution & Review Process

1. Changes arrive via topic branches and pull requests targeting `main`.
2. Automated checks in `.github/workflows/ci.yml` must pass across Python `3.11`
   and `3.13` (including `>=80%` line coverage and `-O` assert-stripping legs),
   Node `18` and `22`, `@dogfood-lab/atlas@1.29.0 check`, `pip-audit`,
   `npm audit --audit-level=high`, clean-room wheel/sdist/npm installs, and
   `site/` build.
3. CodeQL static analysis runs on pushes and pull requests targeting `main`.
4. Contributions must keep zero third-party networking library imports in
   `tools/` (`tests/test_packaging.py:34` carries one metadata-only exception,
   `import requests.utils` for `NETRC_FILES`, with zero network calls; only
   opt-in `127.0.0.1` stdlib HTTP in
   `review_desk.py` and `wan22_local_driver.py`, plus native `curl` HTTPS for
   explicitly invoked cloud egress), raise typed `ArmatureError` subclasses
   instead of bare `assert`s, and pass `tests/test_public_hygiene.py`.

## Security Disclosure & Release Authority

- **Vulnerability reporting:** Private reports go to GitHub Security Advisories
  (`https://github.com/mcp-tool-shop-org/armature/security/advisories/new`) or
  `64996768+mcp-tool-shop@users.noreply.github.com` per [SECURITY.md](SECURITY.md).
- **Response targets:** 48 hours acknowledge, 7 days assess, 30 days fix.
- **Release authority:** Only `mcp-tool-shop-org` maintainers push public
  release tags (`v*`). `.github/workflows/release.yml` publishes to PyPI and npm
  via **OIDC Trusted Publishing** with zero long-lived registry tokens,
  SHA-pinned actions, provenance attestations, and a CycloneDX SBOM
  (`.github/actions/clean-room/sbom_emit.py`).

## Access Continuity & Bus Factor

- All source, workflow definitions, documentation, and decision records live in
  the public `mcp-tool-shop-org/armature` repository with zero private build
  secrets required for CI or local verification (`verify.py` / `verify.ps1`).
- PyPI and npm trusted publishing are bound to GitHub organization ownership
  (`mcp-tool-shop-org`) and `.github/workflows/release.yml` rather than any
  individual developer token.
- The codebase is licensed under MIT ([LICENSE](LICENSE)) so downstream users
  and contributors can fork and continue maintenance without restriction.

## OpenSSF Best Practices (`projects/17830`) & OSPS Baseline Evidence Map

Registry entry: `https://www.bestpractices.dev/en/projects/17830`
Implementation languages: `Python, JavaScript`

| Control / Criterion | Tier | Status | Repository Evidence |
| --- | --- | --- | --- |
| `implementation_languages` | Gold | Ready | `Python, JavaScript` (`pyproject.toml`, `npm/package.json`) |
| `code_of_conduct` / `OSPS-DO-01.01` | Silver / L1 | Ready | [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |
| `governance` / `OSPS-GV-01.01` | Silver / L2 | Ready | [GOVERNANCE.md](GOVERNANCE.md) |
| `roles_responsibilities` / `OSPS-GV-01.02` | Silver / L2 | Ready | [GOVERNANCE.md](GOVERNANCE.md), [README.md](README.md) |
| `access_continuity` / `bus_factor` | Silver / Gold | Ready | Organization-owned OIDC publishing in `.github/workflows/release.yml`; MIT license |
| `contribution_requirements` / `OSPS-GV-02.01` | Passing / L1 | Ready | [CONTRIBUTING.md](CONTRIBUTING.md), [docs/engineering-rules.md](docs/engineering-rules.md) |
| `documentation_security` / `OSPS-VM-01.01` | Silver / L2 | Ready | [SECURITY.md](SECURITY.md) |
| `vulnerability_response_process` / `OSPS-VM-02.01` | Silver / L1 | Ready | [SECURITY.md](SECURITY.md) (48h / 7d / 30d targets) |
| `documentation_architecture` | Silver | Ready | [README.md](README.md), [docs/tools.md](docs/tools.md), `atlas/` |
| `documentation_roadmap` | Silver | Ready | [docs/ROADMAP.md](docs/ROADMAP.md), `site/src/content/docs/handbook/roadmap.md` |
| `documentation_quick_start` | Silver | Ready | [README.md](README.md), [site/src/content/docs/handbook/cli-and-workflow.md](site/src/content/docs/handbook/cli-and-workflow.md) |
| `documentation_current` | Silver | Ready | `tests/test_front_door_parity.py` enforcing manifest-to-front-door version parity |
| `internationalization` | Silver | Ready | `README.es.md`, `README.fr.md`, `README.hi.md`, `README.it.md`, `README.ja.md`, `README.pt-BR.md`, `README.zh.md` |
| `coding_standards` / `coding_standards_enforced` | Silver | Ready | [docs/engineering-rules.md](docs/engineering-rules.md), `tests/test_public_hygiene.py`, `tests/test_ci_workflows.py` |
| `build_repeatable` / `OSPS-BR-01.01` | Silver / L1 | Ready | SHA-pinned actions in `.github/workflows/*.yml`, locked `site/package-lock.json`, `MANIFEST.in` |
| `external_dependencies` / `OSPS-BR-04.01` | Silver / L2 | Ready | `pyproject.toml`, `npm/package.json`, `docs/license-map.md`, `.github/actions/clean-room/sbom_emit.py` |
| `dependency_monitoring` / `OSPS-VM-05.01` | Silver / L3 | Ready | `.github/dependabot.yml`, `pip-audit`, `npm audit --audit-level=high` in `.github/workflows/ci.yml` |
| `test_statement_coverage80` | Silver | Ready | `.github/workflows/ci.yml` Python `3.13` coverage gate (`--fail-under=80`, measured `>=83%`) |
| `test_policy_mandated` / `OSPS-QA-06.01` | Silver / L2 | Ready | [CONTRIBUTING.md](CONTRIBUTING.md), [verify.py](verify.py), [verify.ps1](verify.ps1) |
| `implement_secure_design` / `OSPS-SA-01.01` | Silver / L2 | Ready | Zero third-party Python network imports in `tools/` (metadata-only test exception at `tests/test_packaging.py:34` for `NETRC_FILES`; opt-in `127.0.0.1` stdlib HTTP in `review_desk.py` and `wan22_local_driver.py`), `-O`-safe `ArmatureError` gates, cross-platform `curl -K -` stdin auth |
| `input_validation` / `OSPS-SA-03.01` | Silver / L2 | Ready | `fuzz/fuzz_armature.py`, `fuzz/targets.py`, `tests/test_fuzz_corpus.py`, strict `shotspec`/`canon` validation |
| `signed_releases` / `OSPS-BR-07.01` | Silver / L1 | Ready | OIDC Trusted Publishing + provenance attestation in `.github/workflows/release.yml` |
| `dynamic_analysis` / `static_analysis` / `OSPS-QA-07.01` | Passing / L3 | Ready | CodeQL, `.github/workflows/scorecard.yml`, Python/Atheris fuzz harness in `fuzz/` |
| `OSPS-LE-01.01` / `OSPS-LE-02.01` / `OSPS-LE-03.01` | L1 / L2 | Ready | MIT [LICENSE](LICENSE), SPDX `license = "MIT"` in `pyproject.toml`, [docs/license-map.md](docs/license-map.md) |
| `OSPS-DO-06.01` / `OSPS-DO-07.01` | L2 / L3 | Ready | [docs/license-map.md](docs/license-map.md) and `.github/actions/clean-room/sbom_emit.py` |
