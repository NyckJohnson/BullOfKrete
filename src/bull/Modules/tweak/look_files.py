"""The look files of a part: its stack's `tweak_glob` (feature tweak-flow)."""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.parts.Contracts import Part, Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.stacks.Contracts import StackRegistry
from bull.Modules.tweak.Contracts import LookFiles


class LiveLookFiles(LookFiles):
    """Look files come from the part's stack manifest `tweak_glob`, relative to its `source_dir`."""

    def __init__(
        self, registry: StackRegistry, parts: Parts, settings: Settings
    ) -> None:
        self.registry = registry
        self.parts = parts
        self.settings = settings

    def patterns(self, app: AppLayout, part: str) -> tuple[str, ...]:
        """The part's stack `tweak_glob`; an unknown part raises `BullError`."""
        found = self._part(app, part)
        return tuple(self.registry.get(found.stack).manifest.tweak_glob)

    def is_look_file(self, app: AppLayout, path: Path, part: str) -> bool:
        """Whether `path` (absolute or app-relative) is a look file of `part`.

        `..` is resolved lexically against the app root; a path outside the app or
        outside the part's `source_dir` is never a look file.
        """
        found = self._part(app, part)
        globs = tuple(self.registry.get(found.stack).manifest.tweak_glob)
        if not globs:
            return False
        root = _normalize(app.root)
        full = _normalize(path if path.is_absolute() else app.root / path)
        src_base = found.root if found.root.is_absolute() else app.root / found.root
        src = _normalize(src_base / found.source_dir)
        if not (_is_within(full, root) and _is_within(full, src)) or full == src:
            return False
        segments = full.relative_to(src).parts
        return any(
            _match(PurePosixPath(glob).parts, segments) for glob in globs if glob
        )

    def _part(self, app: AppLayout, name: str) -> Part:
        """The named part, from the parts list (so an unknown name is a clean error)."""
        known = self.parts.all(app)
        for candidate in known:
            if candidate.name == name:
                return candidate
        names = ", ".join(p.name for p in known) or "none"
        raise BullError(
            f"no part named {name!r} (known parts: {names})",
            "use one of the known parts (`bull part list`)",
        )


def _normalize(path: Path) -> Path:
    """`path` with `.` and `..` resolved lexically (no filesystem access)."""
    return Path(os.path.normpath(path))


def _is_within(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def _match(pattern: tuple[str, ...], segments: tuple[str, ...]) -> bool:
    """Segment-by-segment glob match: `**` spans zero or more segments."""
    if not pattern:
        return not segments
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        return any(_match(rest, segments[i:]) for i in range(len(segments) + 1))
    if not segments:
        return False
    return _segment_match(head, segments[0]) and _match(rest, segments[1:])


def _segment_match(pattern: str, segment: str) -> bool:
    """`*` matches any run of characters within one segment; the rest is literal."""
    regex = ".*".join(re.escape(piece) for piece in pattern.split("*"))
    return re.fullmatch(regex, segment) is not None
