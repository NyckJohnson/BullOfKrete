"""Tweak rounds: start, round, undo, restart, accept, discard, info (feature tweak-flow)."""

from __future__ import annotations

from bull.Modules.features.Contracts import Backlog, FeatureCycle
from bull.Modules.foundation.Contracts import AppLayout, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.parts.Contracts import Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import Refs, StatusStore
from bull.Modules.tweak.Contracts import LookFiles, TweakAccepted, TweakInfo, Tweaks


class LiveTweaks(Tweaks):
    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        store: StatusStore,
        refs: Refs,
        backlog: Backlog,
        cycle: FeatureCycle,
        look: LookFiles,
        parts: Parts,
        settings: Settings,
    ) -> None:
        self.app = app
        self.git = git
        self.files = files
        self.store = store
        self.refs = refs
        self.backlog = backlog
        self.cycle = cycle
        self.look = look
        self.parts = parts
        self.settings = settings

    def start(self, title: str | None = None, part: str | None = None) -> TweakInfo:
        raise NotImplementedError(f"{type(self).__name__}.start (feature tweak-flow)")

    def round(self, what: str) -> TweakInfo:
        raise NotImplementedError(f"{type(self).__name__}.round (feature tweak-flow)")

    def undo(self) -> TweakInfo:
        raise NotImplementedError(f"{type(self).__name__}.undo (feature tweak-flow)")

    def restart(self) -> TweakInfo:
        raise NotImplementedError(f"{type(self).__name__}.restart (feature tweak-flow)")

    def accept(self) -> TweakAccepted:
        raise NotImplementedError(f"{type(self).__name__}.accept (feature tweak-flow)")

    def discard(self) -> str:
        raise NotImplementedError(f"{type(self).__name__}.discard (feature tweak-flow)")

    def info(self) -> TweakInfo | None:
        raise NotImplementedError(f"{type(self).__name__}.info (feature tweak-flow)")
