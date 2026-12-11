"""Tests of push.py (LiveTrunkPusher): pushing the trunk and its accepted tags."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.gitrepo.Contracts import GitError, PushedRef
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.mergequeue.push import LiveTrunkPusher
from bull.Modules.settings.Contracts import SettingValue
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.status.mocks import MockRefs

ROOT = Path("/app")
TRUNK = "refs/heads/main"


class PushSettings(MockSettings):
    """MockSettings whose schema lacks push.enabled: answers it from `push_enabled`."""

    def __init__(self, enabled: bool | None = None) -> None:
        super().__init__()
        self.push_enabled = enabled

    def get(self, key: str, part: str | None = None) -> SettingValue:
        if key == "push.enabled":
            return False if self.push_enabled is None else self.push_enabled
        return super().get(key, part)


def make(
    enabled: bool = True,
) -> tuple[LiveTrunkPusher, MockGit, MockRefs, PushSettings]:
    git = MockGit()
    refs = MockRefs()
    settings = PushSettings(enabled)
    return LiveTrunkPusher(git, settings, refs), git, refs, settings


def push_calls(git: MockGit) -> list[tuple[object, ...]]:
    return [args for name, args in git.calls if name == "push"]


def pushed_refs(git: MockGit) -> list[str]:
    refs = push_calls(git)[0][2]
    assert isinstance(refs, list)
    return [str(r) for r in refs]


class RemoteFailsGit(MockGit):
    """MockGit whose push_remote raises a GitError."""

    def push_remote(self, root: Path, branch: str) -> str | None:
        raise GitError("not a git repository\nsecond line")


class TagsFailGit(MockGit):
    """MockGit whose tags raises a GitError."""

    def tags(self, root: Path, pattern: str = "*") -> list[str]:
        raise GitError("could not list tags\nsecond line")


def result(
    outcome: PushOutcome,
    remote: str | None = "origin",
    refs: tuple[str, ...] = (),
    detail: tuple[str, ...] = (),
) -> PushResult:
    return PushResult(outcome, remote, refs, detail)


def test_enabled_is_false_by_default() -> None:
    pusher, _, _, _ = make(enabled=False)
    assert pusher.enabled() is False


def test_enabled_is_true_when_setting_is_true() -> None:
    pusher, _, _, _ = make(enabled=True)
    assert pusher.enabled() is True


def test_push_without_remote_reports_no_remote_and_runs_nothing() -> None:
    pusher, git, _, _ = make()
    git.remote_names = []
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.NO_REMOTE
    assert out.remote is None
    assert push_calls(git) == []


def test_push_sends_trunk_then_accepted_tags_in_one_call_with_timeout() -> None:
    pusher, git, _, _ = make()
    git.tag_names = [
        "outline-approved",
        "feature/b/accepted",
        "feature/a/accepted",
        "done/x",
    ]
    pusher.push(ROOT)
    calls = push_calls(git)
    assert len(calls) == 1
    root, remote, refs, timeout = calls[0]
    assert root == ROOT
    assert remote == "origin"
    assert refs == [
        TRUNK,
        "refs/tags/feature/a/accepted",
        "refs/tags/feature/b/accepted",
    ]
    assert timeout == 120


def test_push_never_sends_other_tags_or_branches() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["setup", "feature/a/done", "fixed/x/1", "feature/a/accepted"]
    git.branches = {"main", "other"}
    pusher.push(ROOT)
    refs = pushed_refs(git)
    assert refs == [TRUNK, "refs/tags/feature/a/accepted"]
    assert all(not str(r).startswith("+") for r in refs)


def test_push_uses_the_refs_trunk_name() -> None:
    pusher, git, refs, _ = make()
    refs.trunk_name = "trunk"
    git.remote_names = ["origin"]
    pusher.push(ROOT)
    assert pushed_refs(git)[0] == "refs/heads/trunk"


def test_push_uses_the_trunks_upstream_remote() -> None:
    pusher, git, _, _ = make()
    git.upstream = {"main": "upstream"}
    out = pusher.push(ROOT)
    assert push_calls(git)[0][1] == "upstream"
    assert out.remote == "upstream"


def test_push_reports_pushed_with_trunk_first_then_tags() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "updated", ""),
        PushedRef("refs/tags/feature/a/accepted", "new", ""),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.PUSHED
    assert out.remote == "origin"
    assert out.refs == ("main", "feature/a/accepted")
    assert out.detail == ()


def test_push_lists_only_changed_refs_when_some_are_up_to_date() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "up-to-date", ""),
        PushedRef("refs/tags/feature/a/accepted", "new", ""),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.PUSHED
    assert out.refs == ("feature/a/accepted",)


def test_push_reports_up_to_date_when_nothing_changed() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "up-to-date", ""),
        PushedRef("refs/tags/feature/a/accepted", "up-to-date", ""),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.UP_TO_DATE
    assert out.remote == "origin"
    assert out.refs == ()


def test_push_rejected_ref_fails_with_one_detail_per_rejection() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted", "feature/b/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "rejected", "non-fast-forward"),
        PushedRef("refs/tags/feature/a/accepted", "new", ""),
        PushedRef("refs/tags/feature/b/accepted", "rejected", "already exists"),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.remote == "origin"
    assert out.detail == (
        "main (rejected: non-fast-forward)",
        "feature/b/accepted (rejected: already exists)",
    )
    assert out.refs == ()


def test_push_failure_leaves_out_refs_rejected_only_by_the_atomic_push() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted", "feature/b/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "rejected", "non-fast-forward"),
        PushedRef("refs/tags/feature/a/accepted", "rejected", "atomic push failed"),
        PushedRef("refs/tags/feature/b/accepted", "new", ""),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.detail == ("main (rejected: non-fast-forward)",)
    assert out.refs == ()


def test_push_failure_lists_all_when_every_rejection_is_atomic_push_failed() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted"]
    git.pushed = [
        PushedRef(TRUNK, "rejected", "atomic push failed"),
        PushedRef("refs/tags/feature/a/accepted", "rejected", "atomic push failed"),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.detail == (
        "main (rejected: atomic push failed)",
        "feature/a/accepted (rejected: atomic push failed)",
    )
    assert out.refs == ()


def test_render_failed_without_a_remote_says_the_remote() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.FAILED, remote=None, detail=("not a git repository",))
    assert pusher.render(out) == (
        "push to the remote failed: not a git repository; "
        "the merge and tags stay local, `bull queue push` retries"
    )


def test_render_pushed_main_and_one_tag() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.PUSHED, refs=("main", "feature/a/accepted"))
    assert pusher.render(out) == "pushed main and 1 tag to origin"


def test_render_pushed_only_three_tags() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.PUSHED, refs=("a/accepted", "b/accepted", "c/accepted"))
    assert pusher.render(out) == "pushed 3 tags to origin"


def test_push_reports_names_without_a_ref_prefix_unchanged() -> None:
    pusher, git, _, _ = make()
    git.tag_names = ["feature/a/accepted"]
    git.pushed = [
        PushedRef("main", "new", ""),
        PushedRef("v1", "rejected", "already exists"),
        PushedRef("refs/tags/feature/a/accepted", "updated", ""),
    ]
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.refs == ()
    assert out.detail == ("v1 (rejected: already exists)",)


def test_push_git_error_fails_with_first_line_and_does_not_raise() -> None:
    pusher, git, _, _ = make()
    git.push_error = GitError("could not resolve host\nsecond line\nthird")
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.remote == "origin"
    assert out.detail == ("could not resolve host",)
    assert out.refs == ()


def test_render_pushed_with_trunk_and_tags() -> None:
    pusher, _, _, _ = make()
    out = result(
        PushOutcome.PUSHED, refs=("main", "feature/a/accepted", "feature/b/accepted")
    )
    assert pusher.render(out) == "pushed main and 2 tags to origin"


def test_render_pushed_trunk_only() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.PUSHED, refs=("main",))
    assert pusher.render(out) == "pushed main to origin"


def test_render_pushed_tags_only() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.PUSHED, refs=("feature/a/accepted",))
    assert pusher.render(out) == "pushed 1 tag to origin"


def test_render_up_to_date() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.UP_TO_DATE)
    assert pusher.render(out) == "origin already has main and its tags"


def test_render_no_remote() -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.NO_REMOTE, remote=None)
    assert pusher.render(out) == "not pushed: no remote"


@pytest.mark.parametrize(
    ("detail", "joined"),
    [
        (("main (rejected: non-fast-forward)",), "main (rejected: non-fast-forward)"),
        (("a (rejected: x)", "b (rejected: y)"), "a (rejected: x); b (rejected: y)"),
        (("could not resolve host",), "could not resolve host"),
    ],
)
def test_render_failed_joins_details_and_states_what_stays_local(
    detail: tuple[str, ...], joined: str
) -> None:
    pusher, _, _, _ = make()
    out = result(PushOutcome.FAILED, detail=detail)
    assert pusher.render(out) == (
        f"push to origin failed: {joined}; "
        "the merge and tags stay local, `bull queue push` retries"
    )


def test_push_remote_git_error_fails_with_first_line_and_pushes_nothing() -> None:
    git = RemoteFailsGit()
    pusher = LiveTrunkPusher(git, PushSettings(True), MockRefs())
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.remote is None
    assert out.detail == ("not a git repository",)
    assert push_calls(git) == []


def test_tags_git_error_fails_with_first_line_and_pushes_nothing() -> None:
    git = TagsFailGit()
    pusher = LiveTrunkPusher(git, PushSettings(True), MockRefs())
    out = pusher.push(ROOT)
    assert out.outcome is PushOutcome.FAILED
    assert out.remote == "origin"
    assert out.detail == ("could not list tags",)
    assert push_calls(git) == []


def test_render_pushed_uses_the_refs_trunk_name() -> None:
    pusher, _, refs, _ = make()
    refs.trunk_name = "trunk"
    out = result(PushOutcome.PUSHED, refs=("trunk", "feature/a/accepted"))
    assert pusher.render(out) == "pushed trunk and 1 tag to origin"


def test_render_up_to_date_uses_the_refs_trunk_name() -> None:
    pusher, _, refs, _ = make()
    refs.trunk_name = "trunk"
    out = result(PushOutcome.UP_TO_DATE)
    assert pusher.render(out) == "origin already has trunk and its tags"
