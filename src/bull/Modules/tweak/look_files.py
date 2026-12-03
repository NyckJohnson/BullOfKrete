"""The look files of a part: its stack's `tweak_glob` (feature tweak-flow)."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.parts.Contracts import Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.stacks.Contracts import StackRegistry
from bull.Modules.tweak.Contracts import LookFiles


class LiveLookFiles(LookFiles):
    def __init__(
        self, registry: StackRegistry, parts: Parts, settings: Settings
    ) -> None:
        self.registry = registry
        self.parts = parts
        self.settings = settings

    def patterns(self, app: AppLayout, part: str) -> tuple[str, ...]:
        raise NotImplementedError(
            f"{type(self).__name__}.patterns (feature tweak-flow)"
        )

    def is_look_file(self, app: AppLayout, path: Path, part: str) -> bool:
        raise NotImplementedError(
            f"{type(self).__name__}.is_look_file (feature tweak-flow)"
        )
