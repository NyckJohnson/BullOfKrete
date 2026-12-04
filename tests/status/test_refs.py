"""Tests for `bull.Modules.status.refs`: branch and tag names per mode."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.status.Contracts import Mode, StatusError
from bull.Modules.status.mocks import MockStatusStore, sample_status
from bull.Modules.status.refs import LiveRefs


def make(
    mode: str = "app", trunk: str | None = None
) -> tuple[LiveRefs, MockStatusStore, MockSettings]:
    settings = MockSettings()
    if trunk is not None:
        settings.app["base_branch"] = trunk
    store = MockStatusStore(sample_status())
    if mode == "feature":
        store.start_feature("dark-mode")
    elif mode == "adopt":
        store.start_adoption()
    # signature updated (feature reopen-finished-units)
    return LiveRefs(settings, store, MockGit(), Path("/apps/tally")), store, settings


def test_trunk_is_the_base_branch_setting() -> None:
    refs, _, _ = make(trunk="develop")
    assert refs.trunk() == "develop"


def test_trunk_defaults_to_main() -> None:
    refs, _, _ = make()
    assert refs.trunk() == "main"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_trunk_is_the_same_in_every_mode(mode: str) -> None:
    refs, _, _ = make(mode, trunk="develop")
    assert refs.trunk() == "develop"


def test_base_in_app_mode_is_the_trunk() -> None:
    refs, _, _ = make(trunk="develop")
    assert refs.base() == "develop"


def test_base_in_feature_mode_is_the_feature_main() -> None:
    refs, _, _ = make("feature")
    assert refs.base() == "feature/dark-mode/main"


def test_base_in_adopt_mode_is_adopt_main() -> None:
    refs, _, _ = make("adopt")
    assert refs.base() == "adopt/main"


def test_module_branch_in_app_mode_has_no_prefix() -> None:
    refs, _, _ = make()
    assert refs.module_branch("Counter") == "module/Counter"


def test_module_branch_in_feature_mode_has_the_feature_prefix() -> None:
    refs, _, _ = make("feature")
    assert refs.module_branch("Counter") == "feature/dark-mode/module/Counter"


def test_module_branch_in_adopt_mode_has_the_adopt_prefix() -> None:
    refs, _, _ = make("adopt")
    assert refs.module_branch("Counter") == "adopt/module/Counter"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("app", "skeleton"),
        ("feature", "feature/dark-mode/skeleton"),
        ("adopt", "adopt/skeleton"),
    ],
)
def test_tag_gets_the_mode_prefix(mode: str, expected: str) -> None:
    refs, _, _ = make(mode)
    assert refs.tag("skeleton") == expected


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_adopted_tag_is_never_prefixed(mode: str) -> None:
    refs, _, _ = make(mode)
    assert refs.tag("adopted") == "adopted"


def test_tag_for_a_module_label_is_prefixed_in_feature_mode() -> None:
    refs, _, _ = make("feature")
    assert refs.tag("module/Store") == "feature/dark-mode/module/Store"


def test_adoption_wins_over_feature_for_the_prefix() -> None:
    refs, store, _ = make("adopt")
    store.status = replace(
        store.status, feature=MockStatusStore().start_feature("x").feature
    )
    assert refs.base() == "adopt/main"


def test_feature_slug_follows_the_store() -> None:
    refs, store, _ = make("feature")
    store.end_feature()
    store.start_feature("other")
    assert refs.base() == "feature/other/main"


def test_module_for_branch_in_app_mode() -> None:
    refs, _, _ = make()
    assert refs.module_for_branch("module/Counter") == "Counter"


@pytest.mark.parametrize(
    "branch",
    [
        "main",
        "feature/dark-mode/module/Counter",
        "adopt/module/Counter",
        "feature/dark-mode/main",
        "",
    ],
)
def test_module_for_branch_in_app_mode_ignores_other_branches(branch: str) -> None:
    refs, _, _ = make()
    assert refs.module_for_branch(branch) is None


def test_module_for_branch_in_feature_mode() -> None:
    refs, _, _ = make("feature")
    assert refs.module_for_branch("feature/dark-mode/module/Counter") == "Counter"


@pytest.mark.parametrize(
    "branch",
    [
        "module/Counter",
        "feature/other/module/Counter",
        "adopt/module/Counter",
        "feature/dark-mode/main",
        "main",
    ],
)
def test_module_for_branch_in_feature_mode_ignores_other_branches(branch: str) -> None:
    refs, _, _ = make("feature")
    assert refs.module_for_branch(branch) is None


def test_module_for_branch_in_adopt_mode() -> None:
    refs, _, _ = make("adopt")
    assert refs.module_for_branch("adopt/module/Counter") == "Counter"


@pytest.mark.parametrize(
    "branch",
    ["module/Counter", "feature/dark-mode/module/Counter", "adopt/main", "main"],
)
def test_module_for_branch_in_adopt_mode_ignores_other_branches(branch: str) -> None:
    refs, _, _ = make("adopt")
    assert refs.module_for_branch(branch) is None


# --- coverage triage: other modes' branches, bad branch names, base_branch guard ----------


@pytest.mark.parametrize("branch", ["module/Counter", "main", "adopt/module/Counter"])
def test_module_for_branch_in_feature_mode_is_none_for_a_branch_of_another_mode(
    branch: str,
) -> None:
    refs, _, _ = make("feature")
    assert refs.module_for_branch(branch) is None


@pytest.mark.parametrize("branch", ["module/", "module/Counter/extra"])
def test_module_for_branch_without_a_single_module_name_is_none(branch: str) -> None:
    refs, _, _ = make()
    assert refs.module_for_branch(branch) is None


@pytest.mark.parametrize("value", ["", 5, True])
def test_trunk_refuses_an_empty_or_non_string_base_branch(value: object) -> None:
    refs, _, settings = make()
    settings.app["base_branch"] = value  # type: ignore[assignment]
    with pytest.raises(StatusError) as caught:
        refs.trunk()
    assert "base_branch" in caught.value.message


class DisagreeingStore(MockStatusStore):
    """`mode()` claims FEATURE while `load()` has neither a feature nor an adoption."""

    def mode(self) -> Mode:
        return Mode.FEATURE


def test_refs_follow_the_loaded_status_when_mode_disagrees() -> None:
    # signature updated (feature reopen-finished-units)
    refs = LiveRefs(
        MockSettings(),
        DisagreeingStore(sample_status()),
        MockGit(),
        Path("/apps/tally"),
    )
    assert refs.base() == "main"
    assert refs.module_branch("Counter") == "module/Counter"
    assert refs.tag("skeleton") == "skeleton"
    assert refs.module_for_branch("module/Counter") == "Counter"


# --- fix branches (feature reopen-finished-units) ------------------------------------------

PREFIXES = {"app": "", "feature": "feature/dark-mode/", "adopt": "adopt/"}


def make_with_git(
    mode: str = "app", tags: list[str] | None = None
) -> tuple[LiveRefs, MockGit]:
    git = MockGit()
    for name in tags or []:
        git.tag_names.append(name)
    store = MockStatusStore(sample_status())
    if mode == "feature":
        store.start_feature("dark-mode")
    elif mode == "adopt":
        store.start_adoption()
    return LiveRefs(MockSettings(), store, git, Path("/apps/tally")), git


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_fix_branch_is_number_one_when_no_fixed_tag_exists(mode: str) -> None:
    refs, _ = make_with_git(mode)
    assert refs.fix_branch("Counter") == f"{PREFIXES[mode]}fix/Counter/1"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_fix_branch_is_one_more_than_the_highest_fixed_tag(mode: str) -> None:
    p = PREFIXES[mode]
    refs, _ = make_with_git(
        mode, [f"{p}fixed/Counter/1", f"{p}fixed/Counter/3", f"{p}fixed/Counter/2"]
    )
    assert refs.fix_branch("Counter") == f"{p}fix/Counter/4"


def test_fix_branch_numbers_past_ten_numerically() -> None:
    refs, _ = make_with_git("app", ["fixed/Counter/9", "fixed/Counter/10"])
    assert refs.fix_branch("Counter") == "fix/Counter/11"


def test_fix_branch_ignores_other_modules_tags() -> None:
    refs, _ = make_with_git("app", ["fixed/Store/5", "fixed/Counter/2"])
    assert refs.fix_branch("Counter") == "fix/Counter/3"
    assert refs.fix_branch("Store") == "fix/Store/6"


@pytest.mark.parametrize(
    "tag",
    [
        "fixed/Counter/0",
        "fixed/Counter/x",
        "fixed/Counter/-2",
        "fixed/Counter/",
        "fixed/Counter/1/extra",
        "fixed/Counter/1.5",
        "done/Counter",
        "module/Counter",
        "fix/Counter/7",
        "feature/dark-mode/fixed/Counter/9",
        "adopt/fixed/Counter/9",
    ],
)
def test_fix_branch_ignores_other_and_malformed_tags(tag: str) -> None:
    refs, _ = make_with_git("app", [tag])
    assert refs.fix_branch("Counter") == "fix/Counter/1"


def test_fix_branch_in_feature_mode_ignores_unprefixed_fixed_tags() -> None:
    refs, _ = make_with_git("feature", ["fixed/Counter/4"])
    assert refs.fix_branch("Counter") == "feature/dark-mode/fix/Counter/1"


def test_fix_branch_stays_the_same_until_the_fix_is_tagged() -> None:
    refs, git = make_with_git("app", ["fixed/Counter/1"])
    assert refs.fix_branch("Counter") == "fix/Counter/2"
    assert refs.fix_branch("Counter") == "fix/Counter/2"
    git.tag_names.append("fixed/Counter/2")
    assert refs.fix_branch("Counter") == "fix/Counter/3"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_the_fixed_tag_is_the_prefixed_fixed_label(mode: str) -> None:
    refs, _ = make_with_git(mode)
    assert refs.tag("fixed/Counter/2") == f"{PREFIXES[mode]}fixed/Counter/2"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_work_branch_is_the_module_branch_without_a_done_tag(mode: str) -> None:
    refs, _ = make_with_git(mode)
    assert refs.work_branch("Counter") == f"{PREFIXES[mode]}module/Counter"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_work_branch_is_the_fix_branch_when_the_done_tag_exists(mode: str) -> None:
    p = PREFIXES[mode]
    refs, _ = make_with_git(mode, [f"{p}done/Counter", f"{p}fixed/Counter/1"])
    assert refs.work_branch("Counter") == f"{p}fix/Counter/2"


def test_work_branch_with_a_done_tag_and_no_fixed_tag_is_fix_number_one() -> None:
    refs, _ = make_with_git("app", ["done/Counter"])
    assert refs.work_branch("Counter") == "fix/Counter/1"


def test_work_branch_ignores_another_modules_done_tag() -> None:
    refs, _ = make_with_git("app", ["done/Store"])
    assert refs.work_branch("Counter") == "module/Counter"


def test_work_branch_in_feature_mode_ignores_an_unprefixed_done_tag() -> None:
    refs, _ = make_with_git("feature", ["done/Counter"])
    assert refs.work_branch("Counter") == "feature/dark-mode/module/Counter"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_module_for_branch_parses_a_fix_branch(mode: str) -> None:
    refs, _ = make_with_git(mode)
    assert refs.module_for_branch(f"{PREFIXES[mode]}fix/Counter/12") == "Counter"


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_module_for_branch_still_parses_a_module_branch(mode: str) -> None:
    refs, _ = make_with_git(mode)
    assert refs.module_for_branch(f"{PREFIXES[mode]}module/Counter") == "Counter"


@pytest.mark.parametrize(
    "branch",
    [
        "fix/Counter/0",
        "fix/Counter/00",
        "fix/Counter/x",
        "fix/Counter/",
        "fix/Counter",
        "fix//1",
        "fix/Counter/1/extra",
        "fix/Counter/1a",
        "fix/Counter/-1",
        "feature/dark-mode/fix/Counter/1",
        "adopt/fix/Counter/1",
    ],
)
def test_module_for_branch_in_app_mode_ignores_bad_or_foreign_fix_branches(
    branch: str,
) -> None:
    refs, _ = make_with_git("app")
    assert refs.module_for_branch(branch) is None


@pytest.mark.parametrize(
    "branch",
    [
        "fix/Counter/1",
        "feature/other/fix/Counter/1",
        "adopt/fix/Counter/1",
        "feature/dark-mode/fix/Counter/0",
    ],
)
def test_module_for_branch_in_feature_mode_ignores_other_fix_branches(
    branch: str,
) -> None:
    refs, _ = make_with_git("feature")
    assert refs.module_for_branch(branch) is None


def test_module_for_branch_in_adopt_mode_ignores_unprefixed_fix_branches() -> None:
    refs, _ = make_with_git("adopt")
    assert refs.module_for_branch("fix/Counter/1") is None


class PatternIgnoringGit(MockGit):
    """A Git whose `tags()` returns every tag, whatever pattern is asked."""

    def tags(self, root: Path, pattern: str = "*") -> list[str]:
        return sorted(self.tag_names)


@pytest.mark.parametrize("mode", ["app", "feature", "adopt"])
def test_fix_and_work_branch_ignore_stray_tags_the_pattern_did_not_filter(
    mode: str,
) -> None:
    p = PREFIXES[mode]
    git = PatternIgnoringGit()
    git.tag_names.extend([f"{p}fixed/status/2", "done/status", f"{p}done/status"])
    if p:
        git.tag_names.append("fixed/status/7")
    store = MockStatusStore(sample_status())
    if mode == "feature":
        store.start_feature("dark-mode")
    elif mode == "adopt":
        store.start_adoption()
    refs = LiveRefs(MockSettings(), store, git, Path("/apps/tally"))
    assert refs.fix_branch("status") == f"{p}fix/status/3"
    assert refs.work_branch("status") == f"{p}fix/status/3"
