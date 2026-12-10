"""Shared fixtures for the settings tests."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_bull_base_branch(monkeypatch):
    """Keep a BULL_BASE_BRANCH set in the outer environment out of every test."""
    monkeypatch.delenv("BULL_BASE_BRANCH", raising=False)
