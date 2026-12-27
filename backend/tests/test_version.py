"""One version (finding 5 of 2026-11-05): ``backend/pyproject.toml`` is the source; the
running console, the web console's ``package.json`` and the changelog follow it."""

import json
import re
import tomllib
from pathlib import Path

from nexus3d import __version__

ROOT = Path(__file__).resolve().parents[2]


def _pyproject() -> str:
    return str(
        tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text())["project"]["version"]
    )


def _plain(version: str) -> str:
    """1.0.0.dev0 and 1.0.0-dev.0 are the same release: 1.0.0."""
    found = re.match(r"\d+\.\d+\.\d+", version)
    assert found, version
    return found.group(0)


def test_the_console_reports_the_projects_version() -> None:
    assert __version__ == _pyproject()


def test_the_web_console_and_the_changelog_have_the_same_version() -> None:
    web = json.loads((ROOT / "web" / "package.json").read_text())["version"]
    assert _plain(web) == _plain(_pyproject())
    assert ("dev" in web) == ("dev" in _pyproject())
    changelog = (ROOT / "CHANGELOG.md").read_text()
    first = next(line for line in changelog.splitlines() if line.startswith("## "))
    if "dev" in web:
        assert first == "## Unreleased", first
    else:
        assert first == f"## {web}" or first.startswith(f"## {web} "), first
