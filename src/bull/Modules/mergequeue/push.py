"""Pushing the trunk and its accepted tags after a queue or night run moved it."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.gitrepo.Contracts import Git, GitError
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult, TrunkPusher
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import Refs


class LiveTrunkPusher(TrunkPusher):
    """Pushes the trunk and its `feature/*/accepted` tags to the trunk's remote."""

    def __init__(self, git: Git, settings: Settings, refs: Refs) -> None:
        self._git = git
        self._settings = settings
        self._refs = refs

    def enabled(self) -> bool:
        """The `push.enabled` setting (default false)."""
        return self._settings.get(_SETTING) is True

    def push(self, root: Path) -> PushResult:
        """Push the trunk and every `feature/*/accepted` tag to the trunk's remote.

        Never forced, never undoes anything, never raises a `GitError`: a git failure
        or a rejected ref comes back as a FAILED result.
        """
        trunk = self._refs.trunk()
        remote: str | None = None
        try:
            remote = self._git.push_remote(root, trunk)
            if remote is None:
                return PushResult(PushOutcome.NO_REMOTE, None, (), ())
            refspecs = [_HEADS + trunk] + [
                _TAGS + tag for tag in self._git.tags(root, _ACCEPTED_TAGS)
            ]
            pushed = self._git.push(root, remote, refspecs, _TIMEOUT_SECONDS)
        except GitError as error:
            # remote stays None when push_remote itself failed.
            return PushResult(PushOutcome.FAILED, remote, (), (_first_line(error),))
        rejected = [p for p in pushed if p.status == "rejected"]
        if rejected:
            # The push is atomic: one rejection means nothing went. Refs git rejected
            # only because the atomic push failed are noise, unless they are all there is.
            causes = [p for p in rejected if p.detail != _ATOMIC_FAILED] or rejected
            detail = tuple(f"{_short(p.ref)} (rejected: {p.detail})" for p in causes)
            return PushResult(PushOutcome.FAILED, remote, (), detail)
        went = tuple(_short(p.ref) for p in pushed if p.status in _CHANGED)
        if went:
            return PushResult(PushOutcome.PUSHED, remote, went, ())
        return PushResult(PushOutcome.UP_TO_DATE, remote, (), ())

    def render(self, result: PushResult) -> str:
        """One line describing `result`, as the memo words it."""
        trunk = self._refs.trunk()
        remote = result.remote or "the remote"
        if result.outcome is PushOutcome.PUSHED:
            tags = [ref for ref in result.refs if ref != trunk]
            has_trunk = len(tags) != len(result.refs)
            if has_trunk and tags:
                return f"pushed {trunk} and {_tags(len(tags))} to {remote}"
            if has_trunk:
                return f"pushed {trunk} to {remote}"
            return f"pushed {_tags(len(tags))} to {remote}"
        if result.outcome is PushOutcome.UP_TO_DATE:
            return f"{remote} already has {trunk} and its tags"
        if result.outcome is PushOutcome.NO_REMOTE:
            return "not pushed: no remote"
        return (
            f"push to {remote} failed: {'; '.join(result.detail)}; "
            "the merge and tags stay local, `bull queue push` retries"
        )


_SETTING = "push.enabled"
_HEADS = "refs/heads/"
_TAGS = "refs/tags/"
_ACCEPTED_TAGS = "feature/*/accepted"
_TIMEOUT_SECONDS = 120
_CHANGED = frozenset({"new", "updated"})
_ATOMIC_FAILED = "atomic push failed"


def _tags(count: int) -> str:
    """ "1 tag" or "<count> tags"."""
    return "1 tag" if count == 1 else f"{count} tags"


def _short(ref: str) -> str:
    """`refs/heads/x` or `refs/tags/x` → `x`; anything else unchanged."""
    for prefix in (_HEADS, _TAGS):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _first_line(error: GitError) -> str:
    """The first line of `error`'s message, or "" when it has none."""
    lines = str(error).splitlines()
    return lines[0] if lines else ""
