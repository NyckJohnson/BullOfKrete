"""Tests for `bull.Modules.hooks.merge_guard`: `git merge` parsing and the gate-pass guard."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.events.Contracts import EventKind
from bull.Modules.events.mocks import MockEventLog
from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.gates.Contracts import PassScope
from bull.Modules.gates.mocks import MockPassRecords
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.hooks.merge_guard import MergeGuard, merge_targets
from bull.Modules.status.Contracts import ActiveFeature, ScanRecord, Track
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

SHA_A = "a" * 40
SHA_B = "b" * 40


# --- merge_targets


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git merge feature", ["feature"]),
        ("git merge --no-ff module/Counter", ["module/Counter"]),
        ("git merge --no-ff -m 'merge counter' module/Counter", ["module/Counter"]),
        ("git merge -m message feature", ["feature"]),
        ("git merge feature -m message", ["feature"]),
        ("git merge --no-ff --message=hello feature", ["feature"]),
        ("git merge -s ours feature", ["feature"]),
        ("git merge -m 'a; b && c' feature", ["feature"]),
        ("git -C /tmp/some/app merge feature", ["feature"]),
        ("git -C ../app merge --no-ff module/Store", ["module/Store"]),
        ("git merge a b", ["a", "b"]),
        ("git merge a && git merge b", ["a", "b"]),
        ("git merge a || git merge b", ["a", "b"]),
        ("git merge a; git merge b", ["a", "b"]),
        ("git merge a | git merge b", ["a", "b"]),
        ("git merge a\ngit merge b", ["a", "b"]),
        ("git switch main && git merge --no-ff module/Counter", ["module/Counter"]),
        ("echo hi; git merge feature; echo done", ["feature"]),
        ("git merge feature > out.txt", ["feature"]),
        ("git merge feature 2>&1", ["feature"]),
        ("git merge feature 2>/dev/null", ["feature"]),
        ("git merge feature >> log.txt 2>&1", ["feature"]),
        ("git -c k=v merge x", ["x"]),
        ("git merge -- x", ["x"]),
        ("a & git merge x", ["x"]),
        ("git merge x &", ["x"]),
        ("(git merge x)", ["x"]),
        ("$(git merge x)", ["x"]),
        ("git merge -mmsg x", ["x"]),
        ("git merge --into-name=a x", ["x"]),
        ("git merge -m 'a & b' x", ["x"]),
        ('git merge -m "a ; b" x', ["x"]),
        ("git merge --continue x", []),
        ("git merge --cleanup strip x", ["x"]),
        ("git merge --abort", []),
        ("git merge --continue", []),
        ("git merge --quit", []),
        ("git -C /x merge --abort", []),
        ("git merge --abort && git merge feature", ["feature"]),
        ("git status", []),
        ("git commit -m done", []),
        ("echo merge", []),
        ("", []),
        ("   ", []),
    ],
)
def test_merge_targets_parses_git_merge_commands(
    command: str, expected: list[str]
) -> None:
    assert merge_targets(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("GIT_EDITOR=true git merge feature/a/main", ["feature/a/main"]),
        ("env X=1 git merge x", ["x"]),
        ("command git merge x", ["x"]),
        ("exec git merge x", ["x"]),
        ("time git merge x", ["x"]),
        ("nohup git merge x", ["x"]),
        ("sudo git merge x", ["x"]),
        ("{ git merge x; }", ["x"]),
        ("! git merge x", ["x"]),
        ("if true; then git merge x; fi", ["x"]),
        ("for b in a; do git merge x; done", ["x"]),
        ("if false; then :; else git merge x; fi", ["x"]),
        ("sh -c 'git merge x'", ["x"]),
        ('bash -c "git merge x && git merge y"', ["x", "y"]),
        ('echo "git merge fake"', []),
        ("git log --merges", []),
        ("git mergetool", []),
    ],
)
def test_merge_targets_sees_through_wrappers_and_ignores_quoted_text(
    command: str, expected: list[str]
) -> None:
    assert merge_targets(command) == expected


# --- the guard


@dataclasses.dataclass
class Rig:
    app: AppLayout
    git: MockGit
    passes: MockPassRecords
    store: MockStatusStore
    events: MockEventLog
    guard: MergeGuard


def _layout(root: Path) -> AppLayout:
    values = {f.name: root / f.name for f in dataclasses.fields(AppLayout)}
    values["root"] = root
    return AppLayout(**values)


def _rig(tmp_path: Path) -> Rig:
    git = MockGit()
    git.heads["module/Counter"] = SHA_A
    git.heads["refs/heads/module/Counter"] = SHA_A
    git.branches.add("module/Counter")
    git.heads["feature/x"] = SHA_B
    passes = MockPassRecords()
    # A feature is active, so `module/Counter` is a real module branch of it.
    active = Track(5, ("outline-approved",))
    status = dataclasses.replace(
        sample_status(), feature=ActiveFeature("x", active, ())
    )
    store = MockStatusStore(status)
    events = MockEventLog()
    events.events.clear()
    guard = MergeGuard(git, passes, MockRefs(), store, events)
    return Rig(_layout(tmp_path), git, passes, store, events, guard)


def _record(rig: Rig, sha: str, branch: str) -> None:
    rig.passes.record(rig.app, sha, branch, "bull gates", ("app",))


def _needs_scan(rig: Rig, scan: ScanRecord | None) -> None:
    status = rig.store.status
    modules = tuple(
        dataclasses.replace(m, reference_tests=True, scan=scan)
        if m.name == "Counter"
        else m
        for m in status.modules
    )
    rig.store.status = dataclasses.replace(status, modules=modules)


STATUS_PATH = ".bull/status.json"
SCAN_JSON = {
    "time": "2026-11-07T00:00:00+00:00",
    "covered": 3,
    "missed": 1,
    "contradicts": 0,
    "not_in_spec": 0,
}


def _branch_status(
    rig: Rig, sha: str, *, reference_tests: bool, scan: bool, text: str | None = None
) -> None:
    """Put a `.bull/status.json` at `sha` as the module branch committed it."""
    if text is None:
        text = json.dumps(
            {
                "format": 1,
                "kind": "app",
                "stage": 5,
                "checkpoints": [],
                "modules": [
                    {
                        "name": "Counter",
                        "part": "app",
                        "depends": [],
                        "state": "in_progress",
                        "reference_tests": reference_tests,
                        "scan": SCAN_JSON if scan else None,
                        "units": [],
                    }
                ],
                "pause": None,
                "waiting": None,
                "approvals": [],
                "plan": None,
                "feature": None,
                "adoption": None,
            }
        )
    rig.git.files_at[(sha, STATUS_PATH)] = text


def _blocks(rig: Rig) -> list[str]:
    return [e.kind.value for e in rig.events.events if e.kind is EventKind.HOOK_BLOCK]


def test_command_without_a_merge_is_allowed(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(rig.app, "git status && ls")
    assert decision.allow
    assert decision.message == ""
    assert _blocks(rig) == []


def test_merge_of_a_branch_with_a_recorded_pass_is_allowed(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_B, "feature/x")
    decision = rig.guard.check(rig.app, "git merge --no-ff feature/x")
    assert decision.allow
    assert _blocks(rig) == []


def test_merge_of_an_unknown_ref_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(rig.app, "git merge nonexistent")
    assert not decision.allow
    assert "nonexistent" in decision.message


def test_merge_without_a_pass_record_is_blocked_naming_ref_and_sha(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(rig.app, "git merge feature/x")
    assert not decision.allow
    assert f"no recorded full gate pass for feature/x at {SHA_B}" in decision.message
    assert "bull gates" in decision.message


def test_a_pass_for_another_sha_does_not_allow_the_merge(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "feature/x")
    decision = rig.guard.check(rig.app, "git merge feature/x")
    assert not decision.allow


def test_module_branch_with_reference_tests_and_no_scan_is_blocked(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=False)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert not decision.allow
    assert "record the reference-test scan for Counter first" in decision.message


def test_module_branch_with_reference_tests_and_a_scan_is_allowed(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=True)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


def test_scan_recorded_only_on_the_branch_head_allows_the_merge(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _needs_scan(rig, None)
    _branch_status(rig, SHA_A, reference_tests=True, scan=True)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


def test_branch_without_a_scan_blocks_even_when_the_working_tree_has_one(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _needs_scan(rig, ScanRecord(datetime(2026, 11, 7, tzinfo=UTC), 3, 1, 0, 0))
    _branch_status(rig, SHA_A, reference_tests=True, scan=False)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert not decision.allow
    assert "record the reference-test scan for Counter first" in decision.message


def test_branch_status_is_read_at_the_head_sha_of_the_target(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=True)
    rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    asked = [c for c in rig.git.calls if c[0] == "show_file"]
    assert asked
    assert all(c[1][1] == SHA_A and c[1][2] == STATUS_PATH for c in asked)


def test_status_file_at_another_sha_is_not_used(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _needs_scan(rig, None)
    _branch_status(rig, SHA_B, reference_tests=True, scan=True)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert not decision.allow


@pytest.mark.parametrize("scan_in_working_tree", [True, False])
def test_branch_without_a_status_file_falls_back_to_the_working_tree(
    tmp_path: Path, scan_in_working_tree: bool
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    scan = (
        ScanRecord(datetime(2026, 11, 7, tzinfo=UTC), 3, 1, 0, 0)
        if scan_in_working_tree
        else None
    )
    _needs_scan(rig, scan)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert decision.allow is scan_in_working_tree


def _one_module(**overrides: object) -> str:
    module: dict[str, object] = {
        "name": "Counter",
        "part": "app",
        "depends": [],
        "state": "in_progress",
        "reference_tests": True,
        "scan": None,
        "units": [],
    }
    module.update(overrides)
    return json.dumps({"format": 1, "modules": [module]})


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json {",
        "[1, 2]",
        '{"unrelated": true}',
        json.dumps({"format": 1, "modules": [1]}),
        _one_module(name=5),
        _one_module(reference_tests="yes"),
        _one_module(scan=5),
    ],
)
@pytest.mark.parametrize("scan_in_working_tree", [True, False])
def test_branch_status_that_is_not_valid_status_json_falls_back_to_the_working_tree(
    tmp_path: Path, text: str, scan_in_working_tree: bool
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    scan = (
        ScanRecord(datetime(2026, 11, 7, tzinfo=UTC), 3, 1, 0, 0)
        if scan_in_working_tree
        else None
    )
    _needs_scan(rig, scan)
    _branch_status(rig, SHA_A, reference_tests=True, scan=False, text=text)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert decision.allow is scan_in_working_tree


def test_branch_without_reference_tests_needs_no_scan_even_if_working_tree_does(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _needs_scan(rig, None)
    _branch_status(rig, SHA_A, reference_tests=False, scan=False)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


def test_branch_status_blocking_leaves_a_hook_block_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=False)
    rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert len(_blocks(rig)) == 1


def test_module_branch_without_reference_tests_needs_no_scan(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


def test_every_target_in_the_command_is_checked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_B, "feature/x")
    decision = rig.guard.check(rig.app, "git merge feature/x && git merge ghost")
    assert not decision.allow
    assert "ghost" in decision.message


def test_a_second_target_without_a_pass_blocks_the_whole_command(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_B, "feature/x")
    decision = rig.guard.check(rig.app, "git merge feature/x; git merge module/Counter")
    assert not decision.allow
    assert SHA_A in decision.message


def test_aborting_a_merge_is_never_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    assert rig.guard.check(rig.app, "git merge --abort").allow


def test_a_block_appends_a_hook_block_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.guard.check(rig.app, "git merge feature/x")
    assert len(_blocks(rig)) == 1


def test_each_kind_of_block_appends_a_hook_block_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.guard.check(rig.app, "git merge ghost")
    _record(rig, SHA_A, "module/Counter")
    _needs_scan(rig, None)
    rig.guard.check(rig.app, "git merge module/Counter")
    assert len(_blocks(rig)) == 2


def test_an_allowed_merge_appends_no_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_B, "feature/x")
    rig.guard.check(rig.app, "git merge feature/x")
    assert rig.events.events == []


def test_unknown_ref_message_says_unknown_ref_and_names_it(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(rig.app, "git merge ghost")
    assert not decision.allow
    assert "unknown ref ghost" in decision.message


def test_block_message_never_contains_shell_redirection_fragments(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(
        rig.app, "git merge --no-ff module/Counter 2>&1 | tail -3"
    )
    assert not decision.allow
    assert "module/Counter" in decision.message
    assert "2>&1" not in decision.message


# --- coverage triage: quoting, comments, wrappers


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("echo ok # git merge x", []),
        ("git merge \\\nfeature/x", ["feature/x"]),
        ("git merge feat\\ x", ["feat x"]),
        ("git merge x\\", ["x"]),
        ('git merge "a\\"b"', ['a"b']),
        ('echo "x\\"; git merge y"', []),
        ("sudo -- git merge x", ["x"]),
        ("env -- git merge x", ["x"]),
        ("sudo -u root git merge x", ["x"]),
        ("sudo -E git merge x", ["x"]),
        ("sudo", []),
        ("env FOO=1", []),
        ("sudo -u root", []),
        ("bash -x script.sh", []),
        ("bash -c", []),
    ],
)
def test_merge_targets_handles_escapes_comments_and_wrapper_options(
    command: str, expected: list[str]
) -> None:
    assert merge_targets(command) == expected


def test_trailing_lone_backslash_does_not_crash() -> None:
    assert isinstance(merge_targets("git merge x \\"), list)


def test_module_branch_absent_from_status_with_a_pass_is_allowed(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.heads["module/Ghost"] = SHA_A
    _record(rig, SHA_A, "module/Ghost")
    assert rig.guard.check(rig.app, "git merge --no-ff module/Ghost").allow


# --- a name that is both a branch and a tag; explicit refs/heads/<name>


def _branch_and_tag(rig: Rig, name: str) -> None:
    """Make `name` both a branch and (exactly) a tag, with a pass recorded for its head."""
    rig.git.branches.add(name)
    rig.git.tag_names.append(name)
    _record(rig, rig.git.heads[name], name)


@pytest.mark.parametrize("name", ["feature/x", "module/Counter"])
def test_name_that_is_both_a_branch_and_a_tag_is_blocked(
    tmp_path: Path, name: str
) -> None:
    rig = _rig(tmp_path)
    _branch_and_tag(rig, name)
    decision = rig.guard.check(rig.app, f"git merge --no-ff {name}")
    assert not decision.allow
    assert (
        f"{name} names both a branch and a tag; git would merge the tag: "
        f"use `git merge refs/heads/{name}`"
    ) in decision.message


def test_ambiguous_name_block_leaves_a_hook_block_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _branch_and_tag(rig, "feature/x")
    rig.guard.check(rig.app, "git merge feature/x")
    assert len(_blocks(rig)) == 1


def test_ambiguous_name_is_blocked_without_a_pass_record_lookup_deciding(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("feature/x")
    rig.git.tag_names.append("feature/x")
    decision = rig.guard.check(rig.app, "git merge feature/x")
    assert not decision.allow
    assert "names both a branch and a tag" in decision.message
    assert "no recorded full gate pass" not in decision.message


def test_a_tag_that_only_starts_with_the_name_is_not_ambiguous(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("feature/x")
    rig.git.tag_names.extend(["feature/x-old", "feature/x/v1"])
    _record(rig, SHA_B, "feature/x")
    assert rig.guard.check(rig.app, "git merge feature/x").allow


def test_a_branch_with_no_tag_of_its_name_is_not_ambiguous(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("feature/x")
    _record(rig, SHA_B, "feature/x")
    assert rig.guard.check(rig.app, "git merge feature/x").allow


def test_a_tag_that_is_not_a_branch_is_not_reported_as_ambiguous(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.tag_names.append("feature/x")
    decision = rig.guard.check(rig.app, "git merge feature/x")
    assert "names both a branch and a tag" not in decision.message


def test_ambiguity_in_a_later_target_blocks_the_whole_command(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record(rig, SHA_A, "module/Counter")
    _branch_and_tag(rig, "feature/x")
    decision = rig.guard.check(
        rig.app, "git merge module/Counter && git merge feature/x"
    )
    assert not decision.allow
    assert "feature/x names both a branch and a tag" in decision.message


def test_explicit_refs_heads_is_allowed_when_the_name_is_also_a_tag(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _branch_and_tag(rig, "feature/x")
    rig.git.heads["refs/heads/feature/x"] = SHA_B
    rig.git.heads["feature/x"] = SHA_A  # what the tag would resolve to
    _record(rig, SHA_B, "feature/x")
    decision = rig.guard.check(rig.app, "git merge --no-ff refs/heads/feature/x")
    assert decision.allow
    assert _blocks(rig) == []


def test_explicit_refs_heads_resolves_the_head_through_that_ref(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("feature/x")
    rig.git.heads["refs/heads/feature/x"] = SHA_B
    rig.git.heads["feature/x"] = SHA_A
    _record(rig, SHA_A, "feature/x")  # a pass for the tag's sha must not count
    decision = rig.guard.check(rig.app, "git merge refs/heads/feature/x")
    assert not decision.allow
    assert SHA_B in decision.message
    heads_asked = [c[1][1] for c in rig.git.calls if c[0] == "head"]
    assert "refs/heads/feature/x" in heads_asked


def test_explicit_refs_heads_without_a_pass_record_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("feature/x")
    rig.git.heads["refs/heads/feature/x"] = SHA_B
    decision = rig.guard.check(rig.app, "git merge refs/heads/feature/x")
    assert not decision.allow
    assert "no recorded full gate pass" in decision.message
    assert "names both a branch and a tag" not in decision.message


def test_explicit_refs_heads_of_an_unknown_branch_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    decision = rig.guard.check(rig.app, "git merge refs/heads/ghost")
    assert not decision.allow
    assert "ghost" in decision.message


def test_explicit_refs_heads_of_a_module_branch_still_needs_the_scan(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("module/Counter")
    rig.git.tag_names.append("module/Counter")
    rig.git.heads["refs/heads/module/Counter"] = SHA_A
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=False)
    decision = rig.guard.check(rig.app, "git merge --no-ff refs/heads/module/Counter")
    assert not decision.allow
    assert "record the reference-test scan for Counter first" in decision.message


def test_explicit_refs_heads_of_a_module_branch_with_a_scan_is_allowed(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.add("module/Counter")
    rig.git.tag_names.append("module/Counter")
    rig.git.heads["refs/heads/module/Counter"] = SHA_A
    _record(rig, SHA_A, "module/Counter")
    _branch_status(rig, SHA_A, reference_tests=True, scan=True)
    assert rig.guard.check(rig.app, "git merge --no-ff refs/heads/module/Counter").allow


# --- module-only passes (feature faster-gates-for-low-risk-changes)


def _record_scope(rig: Rig, sha: str, branch: str, scope: PassScope) -> None:
    rig.passes.record(rig.app, sha, branch, "bull gates", ("app",), scope)


def test_module_pass_is_refused_when_merging_into_the_trunk(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "main"
    _record_scope(rig, SHA_B, "feature/x", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge --no-ff feature/x")
    assert not decision.allow
    assert (
        f"feature/x at {SHA_B} has only a module pass; only a module branch can "
        "merge on one: run `bull gates --all` on feature/x"
    ) in decision.message


def test_module_pass_refusal_leaves_a_hook_block_event(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    _record_scope(rig, SHA_B, "feature/x", PassScope.MODULE)
    rig.guard.check(rig.app, "git merge feature/x")
    assert len(_blocks(rig)) == 1


def test_full_pass_is_allowed_when_merging_into_the_trunk(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "main"
    _record_scope(rig, SHA_B, "feature/x", PassScope.FULL)
    decision = rig.guard.check(rig.app, "git merge --no-ff feature/x")
    assert decision.allow
    assert _blocks(rig) == []


@pytest.mark.parametrize("base", ["feature/x/main", "adopt/main", "feature/other/main"])
def test_module_pass_is_allowed_when_merging_into_a_feature_or_adoption_base(
    tmp_path: Path, base: str
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = base
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert decision.allow
    assert _blocks(rig) == []


@pytest.mark.parametrize("base", ["feature/x/main", "adopt/main"])
def test_full_pass_is_allowed_when_merging_into_a_feature_or_adoption_base(
    tmp_path: Path, base: str
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = base
    _record_scope(rig, SHA_A, "module/Counter", PassScope.FULL)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


def test_module_pass_on_a_module_branch_is_allowed_on_a_detached_head(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = None
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow


@pytest.mark.parametrize("current", ["main", "feature/x/main", "other", None])
def test_module_pass_on_a_module_branch_is_allowed_whatever_branch_is_checked_out(
    tmp_path: Path, current: str | None
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = current
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    assert rig.guard.check(rig.app, "git merge --no-ff module/Counter").allow
    assert _blocks(rig) == []


def test_module_branch_of_a_feature_prefix_counts_as_a_module_branch(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.guard = MergeGuard(
        rig.git, rig.passes, MockRefs(prefix="feature/x/"), rig.store, rig.events
    )
    rig.git.heads["feature/x/module/Counter"] = SHA_A
    rig.git.heads["refs/heads/feature/x/module/Counter"] = SHA_A
    rig.git.branches.add("feature/x/module/Counter")
    rig.git.branch = "main"
    _record_scope(rig, SHA_A, "feature/x/module/Counter", PassScope.MODULE)
    assert rig.guard.check(rig.app, "git merge feature/x/module/Counter").allow


def test_refs_heads_of_a_module_branch_counts_as_the_module_branch(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "main"
    rig.git.branches.add("module/Counter")
    rig.git.heads["refs/heads/module/Counter"] = SHA_A
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge refs/heads/module/Counter")
    assert decision.allow


@pytest.mark.parametrize("current", ["main", "feature/x/main", "other", None])
@pytest.mark.parametrize(
    "command",
    [
        "git merge --no-ff feature/x/main",
        "git switch main && git merge --no-ff feature/x/main",
        "git -C /some/dir merge --no-ff feature/x/main",
        "cd /app && git switch main && git merge feature/x/main",
    ],
)
def test_module_pass_on_a_non_module_target_is_blocked_whatever_branch_is_checked_out(
    tmp_path: Path, current: str | None, command: str
) -> None:
    rig = _rig(tmp_path)
    rig.git.heads["feature/x/main"] = SHA_B
    rig.git.branches.add("feature/x/main")
    rig.git.branch = current
    _record_scope(rig, SHA_B, "feature/x/main", PassScope.MODULE)
    decision = rig.guard.check(rig.app, command)
    assert not decision.allow
    assert (
        f"feature/x/main at {SHA_B} has only a module pass; only a module branch "
        "can merge on one: run `bull gates --all` on feature/x/main"
    ) in decision.message
    assert len(_blocks(rig)) == 1


def _only_module_pass(ref: str, sha: str) -> str:
    return (
        f"{ref} at {sha} has only a module pass; only a module branch can "
        f"merge on one: run `bull gates --all` on {ref}"
    )


def test_module_pass_on_a_sha_target_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "feature/x/main"
    rig.git.heads[SHA_B] = SHA_B
    _record_scope(rig, SHA_B, "feature/x", PassScope.MODULE)
    decision = rig.guard.check(rig.app, f"git merge {SHA_B}")
    assert not decision.allow
    assert _only_module_pass(SHA_B, SHA_B) in decision.message


def test_module_pass_on_a_tag_target_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "feature/x/main"
    rig.git.heads["v1"] = SHA_B
    _record_scope(rig, SHA_B, "feature/x", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge v1")
    assert not decision.allow
    assert _only_module_pass("v1", SHA_B) in decision.message


def test_full_pass_on_a_non_module_target_is_allowed_whatever_branch_is_checked_out(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "other"
    _record_scope(rig, SHA_B, "feature/x", PassScope.FULL)
    assert rig.guard.check(rig.app, "git merge feature/x").allow


def test_missing_pass_still_blocks_with_the_no_pass_message_on_a_feature_base(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "feature/x/main"
    decision = rig.guard.check(rig.app, "git merge module/Counter")
    assert not decision.allow
    assert f"no recorded full gate pass for module/Counter at {SHA_A}" in (
        decision.message
    )
    assert "only a module pass" not in decision.message


def test_missing_pass_on_the_trunk_gives_the_no_pass_message(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "main"
    decision = rig.guard.check(rig.app, "git merge feature/x")
    assert not decision.allow
    assert f"no recorded full gate pass for feature/x at {SHA_B}" in decision.message
    assert "only a module pass" not in decision.message


def test_module_pass_on_a_module_branch_still_needs_the_scan_on_a_feature_base(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "feature/x/main"
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    _branch_status(rig, SHA_A, reference_tests=True, scan=False)
    decision = rig.guard.check(rig.app, "git merge --no-ff module/Counter")
    assert not decision.allow
    assert "record the reference-test scan for Counter first" in decision.message


def test_one_module_pass_target_blocks_the_whole_command_on_the_trunk(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.git.branch = "main"
    _record_scope(rig, SHA_A, "module/Counter", PassScope.FULL)
    _record_scope(rig, SHA_B, "feature/x", PassScope.MODULE)
    decision = rig.guard.check(
        rig.app, "git merge module/Counter && git merge feature/x"
    )
    assert not decision.allow
    assert "feature/x" in decision.message
    assert "only a module pass" in decision.message


# --- a module pass counts only for a real module branch of the active track


@pytest.mark.parametrize("suffix", ["~1", "^", "@{1}"])
def test_module_pass_on_a_revision_of_a_module_branch_is_blocked(
    tmp_path: Path, suffix: str
) -> None:
    rig = _rig(tmp_path)
    target = f"module/Counter{suffix}"
    rig.git.heads[target] = SHA_B
    _record_scope(rig, SHA_B, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, f"git merge {target}")
    assert not decision.allow
    assert _only_module_pass(target, SHA_B) in decision.message
    assert len(_blocks(rig)) == 1


def test_module_pass_on_a_tag_only_module_name_is_blocked(tmp_path: Path) -> None:
    rig = _rig(tmp_path)
    rig.git.branches.discard("module/Counter")
    del rig.git.heads["refs/heads/module/Counter"]
    rig.git.tag_names.append("module/Counter")
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge module/Counter")
    assert not decision.allow
    assert _only_module_pass("module/Counter", SHA_A) in decision.message


def test_module_pass_on_a_revision_of_an_explicit_branch_ref_is_blocked(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    target = "refs/heads/module/Counter~1"
    rig.git.heads[target] = SHA_B
    _record_scope(rig, SHA_B, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, f"git merge {target}")
    assert not decision.allow
    assert _only_module_pass(target, SHA_B) in decision.message


def test_module_pass_on_a_module_branch_is_blocked_when_no_track_is_active(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.store.status = dataclasses.replace(
        rig.store.status, feature=None, adoption=None
    )
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge module/Counter")
    assert not decision.allow
    assert _only_module_pass("module/Counter", SHA_A) in decision.message


def test_module_pass_on_a_module_branch_is_allowed_while_an_adoption_is_active(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.store.status = dataclasses.replace(
        rig.store.status, feature=None, adoption=Track(5, ("outline-approved",))
    )
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    assert rig.guard.check(rig.app, "git merge module/Counter").allow


def test_module_pass_on_a_leftover_feature_module_branch_is_blocked(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.store.status = dataclasses.replace(rig.store.status, feature=None)
    rig.git.heads["feature/x/module/Counter"] = SHA_B
    rig.git.heads["refs/heads/feature/x/module/Counter"] = SHA_B
    rig.git.branches.add("feature/x/module/Counter")
    _record_scope(rig, SHA_B, "feature/x/module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge feature/x/module/Counter")
    assert not decision.allow
    assert _only_module_pass("feature/x/module/Counter", SHA_B) in decision.message


def test_module_pass_on_an_unprefixed_module_branch_is_blocked_during_a_feature(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    rig.guard = MergeGuard(
        rig.git, rig.passes, MockRefs(prefix="feature/x/"), rig.store, rig.events
    )
    _record_scope(rig, SHA_A, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge module/Counter")
    assert not decision.allow
    assert _only_module_pass("module/Counter", SHA_A) in decision.message


# --- a module pass needs the branch's module listed in the status


def _only_counter_listed(rig: Rig) -> None:
    status = rig.store.status
    modules = tuple(m for m in status.modules if m.name == "Counter")
    assert len(modules) == 1
    rig.store.status = dataclasses.replace(status, modules=modules)


@pytest.mark.parametrize("target", ["module/Counter~1", "refs/heads/module/Counter~1"])
def test_module_pass_on_a_revision_is_blocked_when_git_resolves_revisions(
    tmp_path: Path, target: str
) -> None:
    rig = _rig(tmp_path)
    _only_counter_listed(rig)
    # Like real git: a revision expression of a branch exists and has a head.
    rig.git.branches.add("module/Counter~1")
    rig.git.heads["module/Counter~1"] = SHA_B
    rig.git.heads["refs/heads/module/Counter~1"] = SHA_B
    _record_scope(rig, SHA_B, "module/Counter", PassScope.MODULE)
    decision = rig.guard.check(rig.app, f"git merge {target}")
    assert not decision.allow
    assert _only_module_pass(target, SHA_B) in decision.message


def test_module_pass_on_a_module_branch_not_listed_in_the_status_is_blocked(
    tmp_path: Path,
) -> None:
    rig = _rig(tmp_path)
    _only_counter_listed(rig)
    rig.git.branches.add("module/Ghost")
    rig.git.heads["module/Ghost"] = SHA_B
    rig.git.heads["refs/heads/module/Ghost"] = SHA_B
    _record_scope(rig, SHA_B, "module/Ghost", PassScope.MODULE)
    decision = rig.guard.check(rig.app, "git merge module/Ghost")
    assert not decision.allow
    assert _only_module_pass("module/Ghost", SHA_B) in decision.message
