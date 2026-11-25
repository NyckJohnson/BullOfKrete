"""Placeholder for unit 4: the react_web stack's `openapi` consumer check.

Only the signature `readers` delegates to exists so far; unit 4 replaces this file.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bull.Modules.stacks.Contracts import CheckItem


def interface_check(
    part_root: Path, settings: Mapping[str, object], interface: Path, module: str
) -> list[CheckItem]:
    """The consumer module's generated types and client calls against `interface`."""
    raise NotImplementedError("react_web openapi_check.interface_check (unit 4)")
