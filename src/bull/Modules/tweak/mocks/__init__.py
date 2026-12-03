"""Mocks of the tweak contract, for tests and previews (feature tweak-flow)."""

from __future__ import annotations

import fnmatch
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


class MockLookFiles(LookFiles):
    """Look files by `patterns` (fnmatch, relative to `source_dir`), the same for every part."""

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
        text = path.as_posix()
        prefix = f"{self.source_dir}/"
        if not text.startswith(prefix):
            return False
        rest = text[len(prefix) :]
        return any(fnmatch.fnmatchcase(rest, glob) for glob in self.globs)


class MockTweaks(Tweaks):
    """Keeps a `TweakInfo` in memory; `error` makes every call raise it."""

    def __init__(self, info: TweakInfo | None = None) -> None:
        self.current: TweakInfo | None = info if info is not None else sample_info()
        self.accepted = sample_accepted()
        self.error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _raise(self) -> None:
        if self.error is not None:
            raise self.error

    def _open(self) -> TweakInfo:
        return self.current if self.current is not None else sample_info()

    def start(self, title: str | None = None, part: str | None = None) -> TweakInfo:
        self.calls.append(("start", (title, part)))
        self._raise()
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
        self.current = replace(info, rounds=info.rounds[:-1])
        return self.current

    def restart(self) -> TweakInfo:
        self.calls.append(("restart", ()))
        self._raise()
        self.current = replace(self._open(), rounds=(), touched=())
        return self.current

    def accept(self) -> TweakAccepted:
        self.calls.append(("accept", ()))
        self._raise()
        self.current = None
        return self.accepted

    def discard(self) -> str:
        self.calls.append(("discard", ()))
        self._raise()
        slug = self._open().slug
        self.current = None
        return slug

    def info(self) -> TweakInfo | None:
        self.calls.append(("info", ()))
        self._raise()
        return self.current
