from pathlib import Path

import pytest

from nexus3d.settings import Settings


def test_binds_to_loopback_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("NEXUS3D_HOST", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env file

    assert Settings().host == "127.0.0.1"
