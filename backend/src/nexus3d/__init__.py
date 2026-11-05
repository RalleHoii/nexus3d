"""Nexus3d backend."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("nexus3d")
    """One source of truth: ``version`` in ``backend/pyproject.toml`` (the web console's
    ``package.json``, the changelog and the release tag follow it, ``test_version``)."""
except PackageNotFoundError:  # run from a source tree that was never installed
    __version__ = "0.0.0"
