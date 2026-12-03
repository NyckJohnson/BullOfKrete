"""Tests for `bull.Modules.tweak.memo_changes` (feature tweak-flow)."""

from __future__ import annotations

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.tweak.memo_changes import add_changes

MEMO = """# Memo

## Modules

### display
- Purpose: show things.
- Depends on: counter
- Files: Contracts/__init__.py, Views/board.fx
- Contract: see docs/api/display.md

### counter
- Purpose: count.
- Files: Contracts/__init__.py, counter.fx
- Changes (older): counter.fx
- Contract changes (older): none
- Reference tests: none

## Decisions
- Files: not a module line
"""


def _block(text: str, name: str) -> list[str]:
    lines = text.splitlines()
    start = lines.index(f"### {name}")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("#"):
            end = i
            break
    return lines[start:end]


def test_adds_changes_line_after_files_line() -> None:
    out = add_changes(MEMO, "tweak-a", {"display": ["Views/board.fx"]})
    block = _block(out, "display")
    i = block.index("- Files: Contracts/__init__.py, Views/board.fx")
    assert block[i + 1] == "- Changes (tweak-a): Views/board.fx"
    assert block[i + 2] == "- Contract: see docs/api/display.md"


def test_new_line_lists_files_sorted() -> None:
    out = add_changes(
        MEMO, "s", {"display": ["Views/z.fx", "Views/a.fx", "Views/m.fx"]}
    )
    assert "- Changes (s): Views/a.fx, Views/m.fx, Views/z.fx" in _block(out, "display")


def test_adds_after_last_changes_line_of_the_block() -> None:
    out = add_changes(MEMO, "new", {"counter": ["counter.fx"]})
    block = _block(out, "counter")
    i = block.index("- Changes (older): counter.fx")
    assert block[i + 1] == "- Changes (new): counter.fx"
    assert block[i + 2] == "- Contract changes (older): none"


def test_adds_after_last_of_several_changes_lines() -> None:
    memo = MEMO.replace(
        "- Changes (older): counter.fx\n",
        "- Changes (a): x.fx\n- Changes (b): y.fx\n",
    )
    block = _block(add_changes(memo, "c", {"counter": ["z.fx"]}), "counter")
    assert block.index("- Changes (c): z.fx") == block.index("- Changes (b): y.fx") + 1


def test_inserts_after_files_when_other_lines_follow() -> None:
    block = _block(add_changes(MEMO, "s", {"display": ["a.fx"]}), "display")
    assert (
        block.index("- Changes (s): a.fx")
        == block.index("- Files: Contracts/__init__.py, Views/board.fx") + 1
    )


def test_existing_line_for_slug_gains_new_files_sorted_without_duplicates() -> None:
    memo = MEMO.replace("- Changes (older): counter.fx", "- Changes (s): m.fx, b.fx")
    out = add_changes(memo, "s", {"counter": ["z.fx", "b.fx", "a.fx"]})
    block = _block(out, "counter")
    assert "- Changes (s): a.fx, b.fx, m.fx, z.fx" in block
    assert sum(1 for line in block if line.startswith("- Changes (s)")) == 1


def test_existing_line_not_last_still_updated_in_place() -> None:
    memo = MEMO.replace(
        "- Changes (older): counter.fx\n",
        "- Changes (s): b.fx\n- Changes (t): q.fx\n",
    )
    block = _block(add_changes(memo, "s", {"counter": ["a.fx"]}), "counter")
    assert block.index("- Changes (s): a.fx, b.fx") + 1 == block.index(
        "- Changes (t): q.fx"
    )


def test_several_modules_each_get_their_line() -> None:
    out = add_changes(MEMO, "s", {"display": ["d.fx"], "counter": ["c.fx"]})
    assert "- Changes (s): d.fx" in _block(out, "display")
    assert "- Changes (s): c.fx" in _block(out, "counter")


def test_other_modules_and_rest_of_text_unchanged() -> None:
    out = add_changes(MEMO, "s", {"display": ["d.fx"]})
    assert _block(out, "counter") == _block(MEMO, "counter")
    without = [line for line in out.splitlines() if line != "- Changes (s): d.fx"]
    assert without == MEMO.splitlines()
    assert out.endswith("\n")


def test_empty_files_mapping_leaves_memo_unchanged() -> None:
    assert add_changes(MEMO, "s", {}) == MEMO


def test_missing_module_block_is_an_error_naming_it() -> None:
    with pytest.raises(BullError, match="ghost"):
        add_changes(MEMO, "s", {"ghost": ["x.fx"]})


def test_module_missing_under_its_name_is_an_error() -> None:
    memo = MEMO.replace("### counter", "### other")
    with pytest.raises(BullError, match="counter"):
        add_changes(memo, "s", {"counter": ["x.fx"]})
