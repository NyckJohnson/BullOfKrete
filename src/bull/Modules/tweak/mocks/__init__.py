"""Mocks of the tweak contract, for tests and previews (feature tweak-flow)."""

from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path

from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.status.Contracts import TweakRound
from bull.Modules.tweak.Contracts import LookFiles, TweakAccepted, TweakInfo, Tweaks

SAMPLE_START = "9b2e4c7a1f0d3e6b8a5c2f9e7d4b1a0c3e6f8d2b"
SAMPLE_ROUND_2 = "4d7a1c9e2b5f8a3d6c0e9b2f5a8d1c4e7b0a3f6d"
SAMPLE_HEAD = "c81f5e2a9d3b7c4e0a6f1d8b2e5c9a3f7d0b4e61"


def sample_info() -> TweakInfo:
    """A stand-alone tweak of `display`'s board view, two rounds in."""
    return TweakInfo(
        slug="bolder-board",
        part="app",
        standalone=True,
        start=SAMPLE_START,
        rounds=(
            TweakRound(SAMPLE_START, "bold title"),
            TweakRound(SAMPLE_ROUND_2, "wider margins"),
        ),
        touched=(
            "src/app/Modules/display/Views/board.fx",
            "src/app/Modules/display/Views/legend.fx",
        ),
    )


def sample_accepted() -> TweakAccepted:
    """The sample tweak accepted: `display` unit 2 reopened, one shared asset outside modules."""
    return TweakAccepted(
        slug="bolder-board",
        touched=(
            "src/app/Assets/colors.fx",
            "src/app/Modules/display/Views/board.fx",
            "src/app/Modules/display/Views/legend.fx",
        ),
        reopened={"display": (2,)},
        outside_modules=("src/app/Assets/colors.fx",),
        stage=5,
    )


def _segment_matches(glob: str, name: str) -> bool:
    """One path segment against one glob segment: `*` within the segment, case-sensitive."""
    pattern = "".join(".*" if ch == "*" else re.escape(ch) for ch in glob)
    return re.fullmatch(pattern, name) is not None


def _glob_matches(globs: list[str], parts: list[str]) -> bool:
    """Segment-by-segment match; `**` stands for any number of segments, none included."""
    if not globs:
        return not parts
    first, rest = globs[0], globs[1:]
    if first == "**":
        return any(_glob_matches(rest, parts[i:]) for i in range(len(parts) + 1))
    if not parts:
        return False
    return _segment_matches(first, parts[0]) and _glob_matches(rest, parts[1:])


def _app_relative(root: Path, path: Path) -> Path | None:
    """`path` (absolute, or relative to `root`) with `..` resolved lexically, relative to `root`.

    None when it lies outside `root`. No filesystem access, so symlinks are not followed.
    """
    full = path if path.is_absolute() else root / path
    normal = Path(os.path.normpath(full))
    base = Path(os.path.normpath(root))
    try:
        return normal.relative_to(base)
    except ValueError:
        return None


class MockLookFiles(LookFiles):
    """Look files by `globs`, relative to `source_dir` (app-relative), the same for every part.

    A path may be absolute or relative to the app root; `..` is resolved lexically against the
    app root first, and a path outside the app is never a look file.

    Matching follows the spec: segment by segment, `*` within one segment, `**` any number of
    segments (none included), case-sensitive. No patterns, or a path outside `source_dir`, is
    never a look file. `error`, when set, is raised by every call first.
    """

    def __init__(self) -> None:
        self.globs: tuple[str, ...] = ("Modules/*/Views/*.fx",)
        self.source_dir = "src/app"
        self.error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def patterns(self, app: AppLayout, part: str) -> tuple[str, ...]:
        self.calls.append(("patterns", (app, part)))
        if self.error is not None:
            raise self.error
        return self.globs

    def is_look_file(self, app: AppLayout, path: Path, part: str) -> bool:
        self.calls.append(("is_look_file", (app, path, part)))
        if self.error is not None:
            raise self.error
        rel = _app_relative(app.root, path)
        if rel is None:
            return False
        parts = list(rel.parts)
        prefix = list(Path(self.source_dir).parts)
        if parts[: len(prefix)] != prefix:
            return False
        rest = parts[len(prefix) :]
        return any(_glob_matches(glob.split("/"), rest) for glob in self.globs)


_NOT_OPEN = ("no tweak rounds are open", "`bull tweak start`")


class MockTweaks(Tweaks):
    """Keeps a `TweakInfo` in memory and applies the spec's state refusals.

    `MockTweaks(info)` opens that tweak; `MockTweaks()` opens `sample_info()`;
    `MockTweaks(open=False)` starts with no tweak open. Commands refuse as the spec says when no
    tweak is open, when `start` finds one already open, when `undo` or `restart` find no rounds,
    and when `accept` finds nothing touched. It doesn't model refusals that depend on app or git
    state (an adoption, a title during an active feature, a dirty tree, unknown parts, non-look
    files in a round). `error`, when set, is raised by every call before anything else.
    """

    def __init__(self, info: TweakInfo | None = None, open: bool = True) -> None:
        self.current: TweakInfo | None = None
        if open:
            self.current = info if info is not None else sample_info()
        self.accepted = sample_accepted()
        self.error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _raise(self) -> None:
        if self.error is not None:
            raise self.error

    def _open(self) -> TweakInfo:
        if self.current is None:
            raise BullError(*_NOT_OPEN)
        return self.current

    def start(self, title: str | None = None, part: str | None = None) -> TweakInfo:
        self.calls.append(("start", (title, part)))
        self._raise()
        if self.current is not None:
            raise BullError(
                "tweak rounds are already open: accept or discard them first"
            )
        base = sample_info()
        self.current = replace(
            base,
            part=part or base.part,
            standalone=title is not None,
            rounds=(),
            touched=(),
        )
        return self.current

    def round(self, what: str) -> TweakInfo:
        self.calls.append(("round", (what,)))
        self._raise()
        info = self._open()
        self.current = replace(
            info, rounds=(*info.rounds, TweakRound(SAMPLE_HEAD, what))
        )
        return self.current

    def undo(self) -> TweakInfo:
        self.calls.append(("undo", ()))
        self._raise()
        info = self._open()
        if not info.rounds:
            raise BullError("no round to undo")
        self.current = replace(info, rounds=info.rounds[:-1])
        return self.current

    def restart(self) -> TweakInfo:
        self.calls.append(("restart", ()))
        self._raise()
        info = self._open()
        if not info.rounds:
            raise BullError("nothing to start over")
        self.current = replace(info, rounds=(), touched=())
        return self.current

    def accept(self) -> TweakAccepted:
        self.calls.append(("accept", ()))
        self._raise()
        info = self._open()
        if not info.touched:
            raise BullError(
                "nothing changed since the tweak started: run `bull tweak discard`"
            )
        self.current = None
        return self.accepted

    def discard(self) -> str | None:
        self.calls.append(("discard", ()))
        self._raise()
        slug = self._open().slug
        self.current = None
        return slug

    def info(self) -> TweakInfo | None:
        self.calls.append(("info", ()))
        self._raise()
        return self.current
