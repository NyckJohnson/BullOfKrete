"""Tests for `bull.Modules.night.worktree` (steps 5, 6 and 11 of the night run), feature night-run.

The memo names no construction for worktree.py, so its steps are tested through `LiveNight.run`
with the rig (rig.py): the git mock records the worktree calls, the stack mock answers the
checkout preparation.
"""

from __future__ import annotations

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.gitrepo.Contracts import GitError
from bull.Modules.night.Contracts import NightOutcome
from bull.Modules.stacks.Contracts import CheckItem

from .rig import SHA1, Rig, result

NIGHT = "night/2026-12-08"


def merged_alpha(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])


# step 5: a leftover worktree


def test_a_clean_leftover_worktree_is_removed_before_a_new_one_is_made(
    rig: Rig,
) -> None:
    path = rig.leftover(clean=True)
    merged_alpha(rig)
    record = rig.run()
    names = [
        name for name, _ in rig.git.calls if name in ("worktree_remove", "worktree_add")
    ]
    assert names[:2] == ["worktree_remove", "worktree_add"]
    assert rig.called("worktree_remove")[0] == (rig.app, path)
    assert record.outcome is NightOutcome.RAN


def test_a_leftover_worktree_with_changes_skips_the_app_and_is_kept(rig: Rig) -> None:
    path = rig.leftover(clean=False)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert (
        record.reason == "a night worktree from an earlier night has uncommitted work"
    )
    assert record.worktree_kept == path
    assert rig.called("worktree_remove") == []
    assert rig.called("worktree_add") == []
    assert rig.runner.queue_calls == []


def test_a_kept_leftover_is_in_the_report_and_the_lock_is_released(rig: Rig) -> None:
    rig.leftover(clean=False)
    rig.run()
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls
    assert rig.on_disk().worktree_kept == rig.worktree_path()


def test_a_leftover_of_another_app_is_not_this_apps(rig: Rig) -> None:
    other = rig.make_app("other")
    rig.leftover(app=other, clean=False)
    merged_alpha(rig)
    assert rig.run().outcome is NightOutcome.RAN


# step 6: the worktree and its night branch


def test_the_worktree_is_in_the_user_data_folder_named_with_the_session_hash(
    rig: Rig,
) -> None:
    merged_alpha(rig)
    rig.run()
    path = rig.worktree_path()
    assert path.parent == rig.tmp / "data" / "night"
    assert path.name.startswith("tally-")
    assert len(path.name) == len("tally-") + 6
    assert rig.called("worktree_add")[0][:2] == (rig.app, path)


def test_the_worktree_name_replaces_odd_characters_in_the_folder_name(rig: Rig) -> None:
    odd = rig.make_app("my app!")
    rig.git.worktree_list = []
    rig.script([result("alpha", "merged", SHA1)])
    rig.night.run([odd])
    added = rig.called("worktree_add")[0]
    assert added[1] == rig.worktree_path(odd)
    assert rig.worktree_path(odd).name.startswith("my-app--")


def test_two_folders_of_the_same_name_get_different_worktrees(rig: Rig) -> None:
    clone = rig.make_app("tally2")
    assert rig.worktree_path(rig.app) != rig.worktree_path(clone)


def test_the_worktree_starts_at_the_trunk(rig: Rig) -> None:
    merged_alpha(rig)
    rig.run()
    assert rig.called("worktree_add")[0][2] == "main"


def test_the_night_branch_is_made_in_the_worktree_from_the_trunk_and_switched_to(
    rig: Rig,
) -> None:
    merged_alpha(rig)
    record = rig.run()
    root, name, start, switch = rig.called("create_branch")[0]
    assert root == rig.worktree_path()
    assert (name, switch) == (NIGHT, True)
    assert start in ("main", "HEAD")
    assert record.night_branch == NIGHT


def test_a_taken_night_branch_name_gets_a_number(rig: Rig) -> None:
    rig.git.branches.add(NIGHT)
    merged_alpha(rig)
    record = rig.run()
    assert record.night_branch == f"{NIGHT}-2"
    assert rig.runner.queue_calls[0].env["BULL_BASE_BRANCH"] == f"{NIGHT}-2"


def test_taken_night_branch_names_count_up(rig: Rig) -> None:
    rig.git.branches.update({NIGHT, f"{NIGHT}-2"})
    merged_alpha(rig)
    assert rig.run().night_branch == f"{NIGHT}-3"


def test_the_launcher_and_the_stack_prepare_the_checkout(rig: Rig) -> None:
    merged_alpha(rig)
    rig.run()
    prepare = [args for name, args in rig.launcher.calls if name == "prepare"]
    assert prepare == [(rig.app, rig.worktree_path())]
    stack_calls = [
        args for name, args in rig.stacks.calls if name == "prepare_checkout"
    ]
    assert len(stack_calls) >= 1
    layout = stack_calls[0][0]
    assert layout.root == rig.worktree_path()  # type: ignore[attr-defined]


def test_the_queue_does_not_run_before_the_checkout_is_prepared(rig: Rig) -> None:
    seen: list[int] = []
    rig.runner.on_queue_run = lambda n: seen.append(
        len([c for c in rig.stacks.calls if c[0] == "prepare_checkout"])
    )
    merged_alpha(rig)
    rig.run()
    assert seen and seen[0] >= 1


def test_a_failed_checkout_preparation_skips_the_app_and_removes_the_worktree(
    rig: Rig,
) -> None:
    rig.stacks.prepared = [
        CheckItem(True, "prepare app (fixture)", ""),
        CheckItem(False, "npm ci", "npm ERR! network unreachable"),
    ]
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert record.reason.startswith("preparing the checkout failed: npm ci")
    assert "npm ERR! network unreachable" in record.reason
    assert rig.runner.queue_calls == []
    assert rig.called("worktree_remove")[-1] == (rig.app, rig.worktree_path())
    assert record.worktree_kept is None


def test_a_failed_checkout_preparation_is_in_the_record_on_disk(rig: Rig) -> None:
    rig.stacks.prepared = [CheckItem(False, "npm ci", "no network")]
    record = rig.run()
    assert rig.on_disk() == record


def test_a_launcher_that_fails_to_prepare_skips_the_app_with_its_message(
    rig: Rig,
) -> None:
    rig.launcher.fail_prepare_for[rig.app] = BullError("no .claude/settings.local.json")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "no .claude/settings.local.json" in record.reason
    assert rig.runner.queue_calls == []


def test_a_git_error_making_the_worktree_skips_the_app_with_its_message(
    rig: Rig,
) -> None:
    rig.git.worktree_error = GitError("worktree add failed: disk full")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "worktree add failed: disk full" in record.reason


# step 11: the worktree at the end


@pytest.mark.parametrize("session", [False, True])
def test_a_clean_worktree_is_removed_at_the_end(rig: Rig, session: bool) -> None:
    if session:
        rig.script([result("alpha", "failed", detail=("red",))])
    else:
        merged_alpha(rig)
    record = rig.run()
    assert rig.called("worktree_remove")[-1] == (rig.app, rig.worktree_path())
    assert record.worktree_kept is None


def test_the_worktree_is_removed_after_the_trunk_is_moved(rig: Rig) -> None:
    merged_alpha(rig)
    rig.run()
    names = [name for name, _ in rig.git.calls]
    assert names.index("fast_forward") < len(names) - 1 - names[::-1].index(
        "worktree_remove"
    )


def test_a_worktree_with_changes_after_the_night_is_kept(rig: Rig) -> None:
    merged_alpha(rig)
    rig.runner.on_queue_run = lambda n: rig.git.clean_paths.update(
        {rig.worktree_path(): False}
    )
    record = rig.run()
    assert record.worktree_kept == rig.worktree_path()
    assert rig.called("worktree_remove") == []
    assert rig.on_disk().worktree_kept == rig.worktree_path()


def test_a_session_cut_off_mid_fix_leaves_its_worktree_kept(rig: Rig) -> None:
    rig.script([result("alpha", "failed", detail=("red",))])

    def cut_off(path: object) -> None:
        rig.git.clean_paths[rig.worktree_path()] = False

    rig.launcher.effect = cut_off
    record = rig.run()
    assert record.worktree_kept == rig.worktree_path()
    assert rig.called("worktree_remove") == []


def test_night_and_queue_branches_are_never_deleted(rig: Rig) -> None:
    merged_alpha(rig)
    rig.run()
    assert not any(
        name.startswith(("delete", "remove_branch")) for name, _ in rig.git.calls
    )
    assert NIGHT in rig.git.branches


def test_the_worktree_is_removed_when_the_night_has_nothing_to_do_after_prepare(
    rig: Rig,
) -> None:
    rig.script([])
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert rig.called("worktree_remove")[-1] == (rig.app, rig.worktree_path())
