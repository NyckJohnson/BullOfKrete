"""Branch and tag names for the current mode.

Prefix per mode: none (APP), `feature/<slug>/` (FEATURE), `adopt/` (ADOPT). The trunk is the
`base_branch` setting; the base branch is the trunk, `feature/<slug>/main` or `adopt/main`.
"""

from __future__ import annotations

import re
from pathlib import Path

from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import Refs, StatusError, StatusStore

_MODULE = "module/"
_FIX = "fix/"
_FIXED = "fixed/"
_DONE = "done/"
# A fix number: a positive integer without leading zeros.
_NUMBER = re.compile(r"[1-9][0-9]*")
_UNPREFIXED_TAGS = frozenset({"adopted"})


class LiveRefs(Refs):
    """Names derived from the settings and the mode of the stored status."""

    def __init__(
        self, settings: Settings, store: StatusStore, git: Git, root: Path
    ) -> None:
        self._settings = settings
        self._store = store
        self._git = git
        self._root = root

    def _prefix(self) -> str:
        """The prefix for the mode, read from one `store.load()` (not `store.mode()`, so
        the mode and the feature slug always come from the same status)."""
        status = self._store.load()
        if status.adoption is not None:
            return "adopt/"
        if status.feature is not None:
            return f"feature/{status.feature.slug}/"
        return ""

    def trunk(self) -> str:
        value = self._settings.get("base_branch", None)
        if not isinstance(value, str) or not value:
            raise StatusError(
                f"setting base_branch must be a branch name, not {value!r}"
            )
        return value

    def base(self) -> str:
        prefix = self._prefix()
        return f"{prefix}main" if prefix else self.trunk()

    def module_branch(self, module: str) -> str:
        return f"{self._prefix()}{_MODULE}{module}"

    def tag(self, label: str) -> str:
        if label in _UNPREFIXED_TAGS:
            return label
        return f"{self._prefix()}{label}"

    def module_for_branch(self, branch: str) -> str | None:
        """The module whose branch this is: `<prefix>module/<M>` or `<prefix>fix/<M>/<k>`."""
        prefix = self._prefix()
        start = f"{prefix}{_MODULE}"
        if branch.startswith(start):
            name = branch[len(start) :]
            if not name or "/" in name:
                return None
            return name
        start = f"{prefix}{_FIX}"
        if branch.startswith(start):
            return _split_numbered(branch[len(start) :])[0]
        return None

    def _highest_fix(self, prefix: str, module: str) -> int:
        """The highest k among the tags `<prefix>fixed/<module>/<k>`, 0 when there is none."""
        start = f"{prefix}{_FIXED}"
        highest = 0
        for tag in self._git.tags(self._root, f"{start}*"):
            if not tag.startswith(start):
                continue
            name, number = _split_numbered(tag[len(start) :])
            if name == module and number is not None:
                highest = max(highest, number)
        return highest

    def _fix_branch(self, prefix: str, module: str) -> str:
        return f"{prefix}{_FIX}{module}/{self._highest_fix(prefix, module) + 1}"

    def fix_branch(self, module: str) -> str:
        return self._fix_branch(self._prefix(), module)

    def work_branch(self, module: str) -> str:
        prefix = self._prefix()
        done = f"{prefix}{_DONE}{module}"
        if done in self._git.tags(self._root, done):
            return self._fix_branch(prefix, module)
        return f"{prefix}{_MODULE}{module}"


def _split_numbered(rest: str) -> tuple[str | None, int | None]:
    """Split `<M>/<k>` into (M, k); (None, None) unless M has no `/` and k is a fix number."""
    name, sep, number = rest.rpartition("/")
    if not sep or not name or "/" in name or not _NUMBER.fullmatch(number):
        return None, None
    return name, int(number)
