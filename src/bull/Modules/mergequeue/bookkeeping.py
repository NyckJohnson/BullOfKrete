"""Merging the bookkeeping files (status, backlog, memo) of two branches.

Queued feature branches always clash in bull's own bookkeeping files. `LiveBookkeeping` resolves
those clashes with a three-way merge that knows each file's shape: `.bull/status.json` and
`.bull/backlog.json` are merged as JSON, record by record; `docs/outline.md` is merged section by
section, with the append-only sections (`## Decisions log`, `## Features`) unioned.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.memo.Contracts import Memo, MemoReader
from bull.Modules.mergequeue.Contracts import Bookkeeping, MergedFile

_STATUS = ".bull/status.json"
_BACKLOG = ".bull/backlog.json"
_MEMO = "docs/outline.md"

#: Memo sections both sides only append to; they are unioned instead of text-merged.
_APPEND_SECTIONS = frozenset({"Decisions log", "Features"})

#: Label for the text before the memo's first `## ` heading, when it conflicts.
_PREAMBLE_LABEL = "(before the first heading)"

_Json = dict[str, Any]


class LiveBookkeeping(Bookkeeping):
    """Three-way merges of bull's bookkeeping files.

    `merge` raises `FileFormatError` when a JSON side is not a JSON object, and `BullError` for a
    path that is not one of `paths()`.
    """

    def __init__(self, git: Git, root: Path, memo_reader: MemoReader) -> None:
        self._git = git
        self._root = root
        self._memo_reader = memo_reader

    def paths(self) -> tuple[str, ...]:
        return (_STATUS, _BACKLOG, _MEMO)

    def merge(
        self,
        path: str,
        base: str | None,
        ours: str | None,
        theirs: str | None,
        memo: str | None = None,
    ) -> MergedFile:
        if path == _STATUS:
            return self._merge_status(base, ours, theirs, memo)
        if path == _BACKLOG:
            return self._merge_backlog(base, ours, theirs)
        if path == _MEMO:
            return self._merge_memo(base or "", ours or "", theirs or "")
        raise BullError(
            f"{path} is not a bookkeeping file",
            "bookkeeping merges only " + ", ".join(self.paths()),
        )

    # ------------------------------------------------------------------ backlog.json

    def _merge_backlog(
        self, base: str | None, ours: str | None, theirs: str | None
    ) -> MergedFile:
        b = _load(_BACKLOG, base)
        o = _load(_BACKLOG, ours)
        t = _load(_BACKLOG, theirs)
        by_base = _keyed(_BACKLOG, b.get("items"), "slug")
        by_ours = _keyed(_BACKLOG, o.get("items"), "slug")
        by_theirs = _keyed(_BACKLOG, t.get("items"), "slug")
        items: list[_Json] = []
        for slug in _ordered(by_ours, by_theirs):
            value = _three_way(
                by_base.get(slug), by_ours.get(slug), by_theirs.get(slug)
            )
            if value is not None:
                items.append(value)
        result: _Json = {k: v for k, v in o.items() if k != "items"}
        result.setdefault("format", 1)
        result["items"] = items
        return MergedFile(_dump(result), ())

    # ------------------------------------------------------------------- status.json

    def _merge_status(
        self, base: str | None, ours: str | None, theirs: str | None, memo: str | None
    ) -> MergedFile:
        b = _load(_STATUS, base)
        o = _load(_STATUS, ours)
        t = _load(_STATUS, theirs)
        by_base = _keyed(_STATUS, b.get("modules"), "name")
        by_ours = _keyed(_STATUS, o.get("modules"), "name")
        by_theirs = _keyed(_STATUS, t.get("modules"), "name")
        parsed = self._memo_reader.parse(memo) if memo is not None else None

        conflicts: list[str] = []
        merged: dict[str, _Json] = {}
        for name in _ordered(by_ours, by_theirs):
            mb, mo, mt = by_base.get(name), by_ours.get(name), by_theirs.get(name)
            if mo == mb or mt == mb or mo == mt:
                value = _three_way(mb, mo, mt)
                if value is not None:
                    merged[name] = value
                continue
            rebuilt, problem = _rebuild(name, mo, mt, parsed)
            if problem is not None:
                conflicts.append(problem)
            if rebuilt is not None:
                merged[name] = rebuilt

        order: list[str] = []
        if parsed is not None:
            order = [e.name for e in parsed.build_order if e.name in merged]
        order += [n for n in merged if n not in order]

        result: _Json = {k: v for k, v in o.items() if k != "modules"}
        result.setdefault("format", 1)
        result["modules"] = [merged[n] for n in order]
        return MergedFile(_dump(result), tuple(conflicts))

    # ------------------------------------------------------------------- docs/outline.md

    def _merge_memo(self, base: str, ours: str, theirs: str) -> MergedFile:
        b_pre, b_secs = _split_memo(base)
        o_pre, o_secs = _split_memo(ours)
        t_pre, t_secs = _split_memo(theirs)
        conflicts: list[str] = []

        def text_merge(label: str, b: str, o: str, t: str) -> str:
            if o == t or t == b:
                return o
            if o == b:
                return t
            text, clean = self._git.merge_text(self._root, b, o, t)
            if not clean:
                conflicts.append(f"{_MEMO} § {label}")
            return text

        parts = [text_merge(_PREAMBLE_LABEL, b_pre, o_pre, t_pre)]
        for key in _ordered_sections(o_secs, t_secs):
            heading = key[0]
            b = b_secs.get(key, "")
            o = o_secs.get(key, "")
            t = t_secs.get(key, "")
            if heading in _APPEND_SECTIONS:
                parts.append(_union_section(b, o, t))
            else:
                parts.append(text_merge(heading, b, o, t))
        return MergedFile(_join(parts), tuple(conflicts))


# ---------------------------------------------------------------------- JSON helpers


def _load(path: str, text: str | None) -> _Json:
    """Parses one side of a JSON bookkeeping file; a missing side is an empty object."""
    if text is None or not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FileFormatError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise FileFormatError(f"{path} is not a JSON object")
    return data


def _keyed(path: str, records: object, key: str) -> dict[str, _Json]:
    """Indexes a list of JSON records by their `key` field, keeping the list's order."""
    if records is None:
        return {}
    if not isinstance(records, list):
        raise FileFormatError(f"{path}: expected a list of records")
    out: dict[str, _Json] = {}
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get(key), str):
            raise FileFormatError(f"{path}: a record has no {key!r}")
        out[record[key]] = record
    return out


def _ordered(ours: dict[str, Any], theirs: dict[str, Any]) -> list[str]:
    """Ours' keys in order, then the keys only theirs has, in their order."""
    return list(ours) + [k for k in theirs if k not in ours]


def _three_way(
    base: _Json | None, ours: _Json | None, theirs: _Json | None
) -> _Json | None:
    """The side that changed from base; ours when both did. None means the record is gone."""
    if ours == base:
        return theirs
    return ours


def _rebuild(
    name: str, ours: _Json | None, theirs: _Json | None, memo: Memo | None
) -> tuple[_Json | None, str | None]:
    """Rebuilds a module both sides changed from the merged memo.

    Returns the module's entry (ours' as a fallback when it can't be rebuilt) and a conflict
    message, or None when the rebuild is clean.
    """
    if (
        ours is None
        or theirs is None
        or ours.get("state") != "done"
        or theirs.get("state") != "done"
    ):
        return (
            ours if ours is not None else theirs,
            f"module {name} is not done on both sides",
        )
    if memo is None:
        return ours, f"module {name} changed on both sides and no merged memo was given"
    entry = next((m for m in memo.modules if m.name == name), None)
    if entry is None:
        return (
            ours,
            f"module {name} changed on both sides and is not in the merged memo",
        )
    kinds = _unit_kinds(ours)
    units = [
        {
            "number": number,
            "files": list(files),
            "kind": kinds.get(number, "code"),
            "state": "done",
            "attempts": 1,
        }
        for number, files in enumerate(entry.units, start=1)
    ]
    rebuilt = dict(ours)
    rebuilt["state"] = "done"
    rebuilt["units"] = units
    return rebuilt, None


def _unit_kinds(module: _Json) -> dict[int, str]:
    """Each unit number's kind in a module entry (so a switch-over unit stays one)."""
    kinds: dict[int, str] = {}
    units = module.get("units")
    if isinstance(units, list):
        for u in units:
            if (
                isinstance(u, dict)
                and isinstance(u.get("number"), int)
                and isinstance(u.get("kind"), str)
            ):
                kinds[u["number"]] = u["kind"]
    return kinds


def _dump(data: object) -> str:
    """bull's JSON layout: two-space indent, sorted keys, trailing newline."""
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


# ---------------------------------------------------------------------- memo helpers

_SectionKey = tuple[
    str, int
]  # (heading, occurrence) so a repeated heading stays distinct


def _split_memo(text: str) -> tuple[str, dict[_SectionKey, str]]:
    """Splits the memo into the text before the first `## ` heading and its `## ` sections.

    Each section's text runs from its heading line up to the next `## ` heading; headings inside
    fenced code blocks don't count.
    """
    preamble: list[str] = []
    sections: dict[_SectionKey, list[str]] = {}
    seen: dict[str, int] = {}
    current: list[str] = preamble
    in_fence = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            heading = line[3:].strip()
            count = seen.get(heading, 0)
            seen[heading] = count + 1
            current = []
            sections[(heading, count)] = current
        current.append(line)
    return "".join(preamble), {k: "".join(v) for k, v in sections.items()}


def _ordered_sections(
    ours: dict[_SectionKey, str], theirs: dict[_SectionKey, str]
) -> list[_SectionKey]:
    """Ours' sections in order; each section only theirs has goes after its predecessor there."""
    order = list(ours)
    previous: _SectionKey | None = None
    for key in theirs:
        if key not in order:
            at = order.index(previous) + 1 if previous is not None else 0
            order.insert(at, key)
        previous = key
    return order


def _union_section(base: str, ours: str, theirs: str) -> str:
    """Base's lines, then the lines ours added, then the lines theirs added that ours lacks."""
    source = ours or theirs or base
    heading = source.splitlines(keepends=True)[0]
    b_body = _body(base)
    o_body = _body(ours)
    t_body = _body(theirs)
    b_set = set(b_body)
    o_set = set(o_body)
    ours_added = [ln for ln in o_body if ln not in b_set]
    theirs_added = [ln for ln in t_body if ln not in b_set and ln not in o_set]
    lines = _trim(b_body) + _trim(ours_added) + _trim(theirs_added)
    trailing = len(o_body) - len(_trim(o_body)) if ours else 1
    return heading + "".join(f"{ln}\n" for ln in lines) + "\n" * trailing


def _body(section: str) -> list[str]:
    """A section's lines after its heading, without line ends."""
    return section.splitlines()[1:]


def _trim(lines: list[str]) -> list[str]:
    """Drops trailing blank lines."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return lines[:end]


def _join(parts: list[str]) -> str:
    """Concatenates memo parts, making sure each starts on its own line."""
    out = ""
    for part in parts:
        if not part:
            continue
        if out and not out.endswith("\n"):
            out += "\n"
        out += part
    return out
