"""Writes a feature's `- Changes (<slug>):` lines into the memo (feature tweak-flow)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from bull.Modules.foundation.Contracts import BullError

_CHANGES = "- Changes ("
_FILES = "- Files:"


def add_changes(memo_text: str, slug: str, files: Mapping[str, Sequence[str]]) -> str:
    """Record `files` as changed by feature `slug` in each module's memo block.

    In each `### <module>` block under `## Modules`, an existing `- Changes (<slug>):`
    line gains the new files (sorted, no duplicates); otherwise a new line goes after
    the block's last `- Changes (` item, else after its `- Files:` item. Raises
    `BullError` naming a module whose block is missing, or that has neither line.
    The rest of the text is kept.
    """
    lines = memo_text.split("\n")
    for module in files:
        if not files[module]:
            continue
        span = _module_block(lines, module)
        if span is None:
            raise BullError(
                f"the memo has no module block `### {module}` under `## Modules`",
                "add the module to docs/outline.md, then run the command again",
            )
        _update_block(lines, span, module, slug, files[module])
    return "\n".join(lines)


def _headings(lines: list[str]) -> list[int]:
    """Indexes of markdown headings: `#` at column 0, outside ``` code fences."""
    found: list[int] = []
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("#"):
            found.append(i)
    return found


def _module_block(lines: list[str], module: str) -> tuple[int, int] | None:
    """The `[start, end)` line span of `### <module>` under `## Modules`, if any."""
    heads = _headings(lines)
    in_modules = False
    for n, i in enumerate(heads):
        text = lines[i].rstrip()
        level = len(text) - len(text.lstrip("#"))
        if level <= 2:
            in_modules = level == 2 and text[level:].strip() == "Modules"
            continue
        if in_modules and level == 3 and text[level:].strip() == module:
            end = heads[n + 1] if n + 1 < len(heads) else len(lines)
            return i, end
    return None


def _item_end(lines: list[str], i: int, end: int) -> int:
    """The index after list item `i` and its indented continuation lines."""
    j = i + 1
    while j < end and lines[j][:1] in (" ", "\t") and lines[j].strip():
        j += 1
    return j


def _update_block(
    lines: list[str],
    span: tuple[int, int],
    module: str,
    slug: str,
    new: Sequence[str],
) -> None:
    start, end = span
    own = f"{_CHANGES}{slug}):"
    last_changes: int | None = None
    files_line: int | None = None
    for i in range(start + 1, end):
        line = lines[i]
        if line.startswith(own):
            stop = _item_end(lines, i, end)
            text = " ".join(part.strip() for part in lines[i:stop])[len(own) :]
            old = [f.strip() for f in text.split(",") if f.strip()]
            lines[i:stop] = [_line(slug, [*old, *new])]
            return
        if line.startswith(_CHANGES):
            last_changes = i
        elif line.startswith(_FILES) and files_line is None:
            files_line = i
    anchor = last_changes if last_changes is not None else files_line
    if anchor is None:
        raise BullError(
            f"the memo's module block `### {module}` has no `- Files:` line",
            f"add a `- Files:` line to `### {module}` in docs/outline.md, "
            "then run the command again",
        )
    lines.insert(_item_end(lines, anchor, end), _line(slug, new))


def _line(slug: str, files: Sequence[str]) -> str:
    return f"{_CHANGES}{slug}): {', '.join(sorted(set(files)))}"
