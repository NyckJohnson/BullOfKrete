"""Fixtures of the night tests: a rig in a temporary folder, on a UTC local clock."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from .rig import Rig


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield Rig(tmp_path)
    monkeypatch.undo()
    time.tzset()
