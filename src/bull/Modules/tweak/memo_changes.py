"""Writes a feature's `- Changes (<slug>):` lines into the memo (feature tweak-flow)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def add_changes(memo_text: str, slug: str, files: Mapping[str, Sequence[str]]) -> str:
    raise NotImplementedError("add_changes (feature tweak-flow)")
