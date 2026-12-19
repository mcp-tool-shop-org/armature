"""Keep root front-door docs, manifests, site config, and governance files in lockstep."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _pyproject_version() -> str:
    with (REPO / "pyproject.toml").open("rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


def test_front_door_versions_match_pyproject():
    version = _pyproject_version()

    npm_pkg = json.loads((REPO / "npm" / "package.json").read_text(encoding="utf-8"))
    assert npm_pkg["version"] == version

    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    m_cl = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert m_cl is not None and m_cl.group(1) == version

    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert f"| Status | **v{version}**" in readme
    assert f"Tagged releases exist (`v{version}`" in readme

    security = (REPO / "SECURITY.md").read_text(encoding="utf-8")
    assert f"(latest **{version}**)." in security
    assert f"`v{version}` is current" in security
    assert f"v{version} carries provenance" in security

    ship_gate = (REPO / "SHIP_GATE.md").read_text(encoding="utf-8")
    assert f"current **v{version}**" in ship_gate
    assert f"now both declare **{version}**" in ship_gate

    site_cfg = (REPO / "site" / "src" / "site-config.ts").read_text(encoding="utf-8")
    assert f"badge: 'v{version} " in site_cfg
    assert f"columns: ['Counter', 'As of v{version}']" in site_cfg


def test_governance_and_cross_platform_verifier_files_exist():
    for rel in ("CODE_OF_CONDUCT.md", "GOVERNANCE.md", "verify.py"):
        path = REPO / rel
        assert path.is_file(), f"missing required file: {rel}"

    gov = (REPO / "GOVERNANCE.md").read_text(encoding="utf-8")
    assert "Python, JavaScript" in gov
    assert "projects/17830" in gov
    assert "OSPS-" in gov
