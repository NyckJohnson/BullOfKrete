"""Placeholder for unit 3: JUnit and v8 coverage parsing for the react_web stack.

Only the signatures `readers` delegates to exist so far; unit 3 replaces this file.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from bull.Modules.stacks.Contracts import CoverageData, TestRun


def test_results(results: Path) -> TestRun | None:
    """Test count and failed ids from `{results}/junit.xml` (not implemented yet)."""
    raise NotImplementedError("react_web results.test_results (unit 3)")


def uncovered(part_root: Path, sources: Sequence[Path], results: Path) -> CoverageData:
    """Uncovered lines of `sources` from the v8 coverage in `results` (not implemented yet)."""
    raise NotImplementedError("react_web results.uncovered (unit 3)")
