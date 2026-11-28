"""The version is reported in several places; none of them may drift."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import plexcleaner

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+([-+].+)?$")


def test_version_is_semver():
    assert SEMVER.match(plexcleaner.__version__), plexcleaner.__version__


def test_pyproject_does_not_declare_its_own_version():
    """It must read the package attribute, or the two silently diverge."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert "version" not in project, "pyproject hardcodes a version; it should be dynamic"
    assert "version" in project.get("dynamic", [])
    assert data["tool"]["setuptools"]["dynamic"]["version"] == {
        "attr": "plexcleaner.__version__"}


def test_installed_metadata_matches_the_package():
    import importlib.metadata as metadata
    try:
        installed = metadata.version("plexcleaner")
    except metadata.PackageNotFoundError:
        return      # running from a source tree without an install
    assert installed == plexcleaner.__version__


def test_changelog_documents_the_current_version():
    """A release that is not written down may as well not have happened."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {plexcleaner.__version__}" in changelog, (
        f"CHANGELOG.md has no '## {plexcleaner.__version__}' section")


def test_the_api_reports_the_same_version():
    from plexcleaner.web import app as web_app
    assert web_app.__version__ == plexcleaner.__version__
