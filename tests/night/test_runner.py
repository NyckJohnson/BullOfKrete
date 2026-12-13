"""Tests for `bull.Modules.night.runner` (`LiveNight.run`), feature night-run.

Steps 1-4 and 7-12 of the memo's run(apps, scheduled); the worktree steps (5, 6, 11) are in
test_worktree.py. The rig (rig.py) holds the real temporary folders and the fakes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.gitrepo.Contracts import GitError, Worktree
from bull.Modules.gitrepo.mocks import SAMPLE_SHA
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.night.Contracts import (
    Merged,
    NightOutcome,
    NightRecord,
    Question,
    SessionOutcome,
    SessionRun,
    Waiting,
)
from bull.Modules.night.mocks import MockNightReports
from bull.Modules.night.record import read_record, write_record
from bull.Modules.night.report import render_report
from bull.Modules.night.runner import LiveNight
from bull.Modules.notify.Contracts import NoticeKind
from bull.Modules.notify.mocks import MockOutbox
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    SessionState,
    Track,
)
from bull.Modules.usage.Contracts import UsageCheck, UsageVerdict
from bull.Modules.usage.mocks import SAMPLE_USAGE, MockUsage

from .rig import BULL, SHA1, SHA2, Rig, result

NIGHT = "night/2026-12-08"


# apps and their order


def test_runs_the_apps_given_one_record_each_in_order(rig: Rig) -> None:
    b = rig.make_app("b")
    rig.set_queue([])
    records = rig.night.run([rig.app, b])
    assert [r.app for r in records] == [rig.app, b]
    assert all(r.outcome is NightOutcome.NOTHING for r in records)


def test_runs_apps_with_after_merge_set_last(rig: Rig) -> None:
    bull_app = rig.make_app("bull-itself", night__after_merge="uv tool install .")
    other = rig.make_app("other")
    rig.set_queue([])
    records = rig.night.run([bull_app, rig.app, other])
    assert [r.app for r in records] == [rig.app, other, bull_app]


def test_an_app_without_after_merge_is_not_skipped_for_a_settings_problem(
    rig: Rig,
) -> None:
    rig.settings[rig.app].unset.add("night.after_merge")
    merged_alpha(rig)
    record = rig.run()
    assert record.outcome is not NightOutcome.SKIPPED
    assert "has no value" not in record.reason
    assert len(rig.runner.queue_calls) == 1


def test_apps_with_after_merge_unset_run_before_those_with_it_set(rig: Rig) -> None:
    bull_app = rig.make_app("bull-itself", night__after_merge="uv tool install .")
    rig.settings[rig.app].unset.add("night.after_merge")
    rig.set_queue([])
    records = rig.night.run([bull_app, rig.app])
    assert [r.app for r in records] == [rig.app, bull_app]
    assert all(r.outcome is NightOutcome.NOTHING for r in records)


def test_takes_the_night_list_when_no_apps_are_given(rig: Rig) -> None:
    b = rig.make_app("b")
    rig.write_night_list([b, rig.app])
    rig.set_queue([])
    records = rig.night.run()
    assert [r.app for r in records] == [b, rig.app]


def test_apps_given_replace_the_night_list(rig: Rig) -> None:
    b = rig.make_app("b")
    rig.write_night_list([b])
    rig.set_queue([])
    records = rig.night.run([rig.app])
    assert [r.app for r in records] == [rig.app]


# the scheduled window


def test_scheduled_start_after_the_stop_hour_is_missed_with_the_reason(
    rig: Rig,
) -> None:
    rig.at(7, 30)
    record = rig.run(scheduled=True)
    assert record.outcome is NightOutcome.MISSED
    assert record.reason == "started at 07:30, after the night's stop at 06:00"


def test_a_missed_night_does_nothing_else(rig: Rig) -> None:
    rig.at(7, 30)
    rig.run(scheduled=True)
    assert rig.lock.calls == []
    assert rig.called("worktree_add") == []
    assert rig.runner.calls == []
    assert rig.launcher.calls == []


def test_a_missed_night_still_leaves_its_record(rig: Rig) -> None:
    rig.at(7, 30)
    record = rig.run(scheduled=True)
    assert rig.on_disk() == record


def test_scheduled_start_before_the_hour_is_missed(rig: Rig) -> None:
    rig.at(0, 30)
    record = rig.run(scheduled=True)
    assert record.outcome is NightOutcome.MISSED
    assert record.reason == "started at 00:30, after the night's stop at 06:00"


@pytest.mark.parametrize(("hour", "minute"), [(1, 0), (3, 0), (5, 59)])
def test_scheduled_start_inside_the_window_runs(
    rig: Rig, hour: int, minute: int
) -> None:
    rig.at(hour, minute)
    rig.set_queue([])
    assert rig.run(scheduled=True).outcome is NightOutcome.NOTHING


@pytest.mark.parametrize(("hour", "minute"), [(22, 0), (23, 30), (0, 15), (3, 59)])
def test_a_window_wrapping_past_midnight_includes_both_sides(
    rig: Rig, hour: int, minute: int
) -> None:
    rig.settings[rig.app].values.update({"night.hour": 22, "night.stop_at": 4})
    rig.at(hour, minute)
    rig.set_queue([])
    assert rig.run(scheduled=True).outcome is NightOutcome.NOTHING


def test_a_window_wrapping_past_midnight_misses_the_daytime(rig: Rig) -> None:
    rig.settings[rig.app].values.update({"night.hour": 22, "night.stop_at": 4})
    rig.at(12, 0)
    record = rig.run(scheduled=True)
    assert record.outcome is NightOutcome.MISSED
    assert record.reason == "started at 12:00, after the night's stop at 04:00"


def test_by_hand_there_is_no_window(rig: Rig) -> None:
    rig.at(12, 0)
    rig.set_queue([])
    assert rig.run(scheduled=False).outcome is NightOutcome.NOTHING


# step 1: the app


def test_skips_an_app_whose_folder_is_missing(rig: Rig) -> None:
    gone = rig.make_app("gone", exists=False)
    record = rig.night.run([gone])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert record.reason
    assert rig.called("worktree_add") == []


def test_skips_a_folder_that_is_not_a_bull_app(rig: Rig) -> None:
    plain = rig.make_app("plain", bull=False)
    record = rig.night.run([plain])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert "bull app" in record.reason
    assert rig.called("worktree_add") == []


def test_skips_an_app_that_is_not_accepted(rig: Rig) -> None:
    unfinished = rig.make_app("unfinished", accepted=False)
    record = rig.night.run([unfinished])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert "accepted" in record.reason


def test_skips_an_app_with_an_adoption_active(rig: Rig) -> None:
    adopting = rig.make_app("adopting", adoption=True)
    record = rig.night.run([adopting])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert "adoption" in record.reason


def test_skips_an_app_whose_settings_are_broken_naming_the_problem(rig: Rig) -> None:
    rig.settings[rig.app].error = BullError("night.hour must be an integer 0-23")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "night.hour must be an integer 0-23" in record.reason


def test_a_non_bull_folder_with_broken_settings_gets_the_step_one_reason(
    rig: Rig,
) -> None:
    plain = rig.make_app("plain", bull=False)
    rig.settings[plain].error = BullError("night.hour must be an integer 0-23")
    record = rig.night.run([plain])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert "bull app" in record.reason
    assert "night.hour" not in record.reason


def test_a_missing_folder_with_broken_settings_gets_the_step_one_reason(
    rig: Rig,
) -> None:
    gone = rig.make_app("gone", exists=False)
    rig.settings[gone].error = BullError("night.hour must be an integer 0-23")
    record = rig.night.run([gone])[0]
    assert record.outcome is NightOutcome.SKIPPED
    assert "night.hour" not in record.reason


def test_an_unaccepted_app_with_broken_settings_gets_the_step_one_reason(
    rig: Rig,
) -> None:
    unfinished = rig.make_app("unfinished", accepted=False)
    rig.settings[unfinished].error = BullError("night.hour must be an integer 0-23")
    record = rig.night.run([unfinished])[0]
    assert "accepted" in record.reason
    assert "night.hour" not in record.reason


def test_a_skipped_app_leaves_its_record(rig: Rig) -> None:
    plain = rig.make_app("plain", bull=False)
    record = rig.night.run([plain])[0]
    assert rig.on_disk(app=plain) == record


# step 2: usage


def test_usage_pause_skips_the_app_with_the_reason(rig: Rig) -> None:
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 90% ≥ 85%", None)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert record.reason == "usage 5-hour usage 90% ≥ 85%"
    assert rig.called("worktree_add") == []


def test_unknown_usage_runs_without_a_session_and_says_so(rig: Rig) -> None:
    rig.usage.sample = None
    rig.script([result("alpha", "failed", detail=("tests failed",))])
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert [c for c in rig.launcher.calls if c[0] == "run"] == []
    assert "no usage sample: no fixes tried" in render_report(record)


def test_only_this_apps_own_usage_is_checked(rig: Rig) -> None:
    from datetime import timedelta

    other = rig.make_app("other")
    paused = MockUsage(now=rig.clock.time)
    paused.sample = replace(
        SAMPLE_USAGE,
        time=rig.clock.time + timedelta(minutes=5),
        five_hour=99.0,
        five_hour_resets=rig.clock.time + timedelta(hours=2),
    )
    rig.usages[other] = paused
    rig.script([result("alpha", "merged", SHA1)])
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert ("check", ()) in rig.usage.calls
    assert paused.calls == []


def test_the_night_never_writes_a_usage_sample(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    rig.run()
    assert [c for c in rig.usage.calls if c[0] == "record"] == []


def test_ok_usage_does_not_stop_the_night(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    assert rig.run().outcome is NightOutcome.RAN


# step 3: an empty queue


def test_an_empty_queue_is_nothing_and_makes_no_worktree(rig: Rig) -> None:
    rig.set_queue([])
    record = rig.run()
    assert record.outcome is NightOutcome.NOTHING
    assert rig.called("worktree_add") == []
    assert rig.runner.queue_calls == []


def test_features_already_tagged_are_not_queued(rig: Rig) -> None:
    rig.git.tag_names.append("feature/alpha/accepted")
    assert rig.run().outcome is NightOutcome.NOTHING


def test_only_accepted_features_count_as_queued(rig: Rig) -> None:
    rig.set_queue([("alpha", "queued"), ("beta", "active"), ("gamma", "merged")])
    assert rig.run().outcome is NightOutcome.NOTHING


# step 4: the lock


def test_takes_the_queue_lock_as_night_on_the_app_root(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    rig.run()
    assert ("acquire", (rig.app, "night")) in rig.lock.calls


def test_a_held_lock_skips_the_app_with_the_locks_message(rig: Rig) -> None:
    from bull.Modules.mergequeue.mocks import sample_lock_info

    rig.lock.held = sample_lock_info()
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "a queue run is in progress" in record.reason
    assert rig.called("worktree_add") == []


def test_the_lock_is_released_when_the_night_ends(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    rig.run()
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


def test_the_lock_is_released_when_an_error_ends_the_night(rig: Rig) -> None:
    rig.launcher.fail_prepare_for[rig.app] = BullError("boom")
    rig.run()
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


def test_the_lock_is_released_when_the_checkout_cannot_be_prepared(rig: Rig) -> None:
    from bull.Modules.stacks.Contracts import CheckItem

    rig.stacks.prepared = [CheckItem(False, "npm ci", "npm exited 1")]
    rig.run()
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


# step 7: the queue run


def test_runs_the_queue_in_the_worktree_with_the_night_environment(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    record = rig.run()
    call = rig.runner.queue_calls[0]
    assert call.argv == (*BULL, "queue", "run", "--no-tag", "--json")
    assert call.cwd == rig.worktree_path()
    assert call.env["BULL_BASE_BRANCH"] == NIGHT
    assert call.env["BULL_NIGHT_RECORD"] == str(rig.record_dir() / "2026-12-08.json")
    assert call.env["BULL_QUEUE_LOCK"] == rig.lock.token
    assert record.night_branch == NIGHT


def test_merged_entries_go_to_merged_with_the_accepted_tag(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script([result("alpha", "merged", SHA1), result("beta", "merged", SHA2)])
    record = rig.run()
    assert record.merged == (
        Merged("alpha", SHA1, "feature/alpha/accepted"),
        Merged("beta", SHA2, "feature/beta/accepted"),
    )
    assert record.waiting == ()


def test_other_entries_go_to_waiting_with_their_outcome_and_detail(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted"), ("gamma", "accepted")])
    rig.settings[rig.app].values["night.max_fixes"] = 0
    rig.script(
        [
            result("alpha", "failed", detail=("gates failed", "test_x")),
            result("beta", "conflict", detail=("docs/outline.md",)),
            result("gamma", "held", detail=("its base alpha failed",)),
        ]
    )
    record = rig.run()
    assert record.merged == ()
    assert record.waiting == (
        Waiting("alpha", "failed", ("gates failed", "test_x")),
        Waiting("beta", "conflict", ("docs/outline.md",)),
        Waiting("gamma", "held", ("its base alpha failed",)),
    )


# step 8: the session


def failed_night(rig: Rig, outcome: str = "failed") -> None:
    rig.script([result("alpha", outcome, detail=("gates failed",))])


@pytest.mark.parametrize("outcome", ["failed", "conflict"])
def test_a_failed_or_conflicting_branch_starts_the_session(
    rig: Rig, outcome: str
) -> None:
    failed_night(rig, outcome)
    rig.run()
    runs = [c for c in rig.launcher.calls if c[0] == "run"]
    assert len(runs) == 1
    worktree, command, env, _ = runs[0][1]
    assert worktree == rig.worktree_path()
    assert command == "/bull:night"
    assert isinstance(env, dict)
    assert env["BULL_BASE_BRANCH"] == NIGHT
    assert env["BULL_NIGHT_RECORD"] == str(rig.record_dir() / "2026-12-08.json")
    assert env["BULL_QUEUE_LOCK"] == rig.lock.token


def test_a_held_branch_alone_does_not_start_a_session(rig: Rig) -> None:
    rig.script([result("alpha", "held", detail=("its base failed",))])
    rig.run()
    assert [c for c in rig.launcher.calls if c[0] == "run"] == []


def test_a_night_with_everything_merged_starts_no_session(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    rig.run()
    assert [c for c in rig.launcher.calls if c[0] == "run"] == []


def test_the_fix_cap_stops_the_session_and_the_report_says_so(rig: Rig) -> None:
    rig.settings[rig.app].values["night.max_fixes"] = 0
    failed_night(rig)
    record = rig.run()
    assert [c for c in rig.launcher.calls if c[0] == "run"] == []
    assert "fix cap reached" in render_report(record)


def test_scheduled_session_before_the_stop_hour_times_out_one_hour_after_it(
    rig: Rig,
) -> None:
    rig.at(3, 0)
    failed_night(rig)
    rig.run(scheduled=True)
    run = next(c for c in rig.launcher.calls if c[0] == "run")
    assert run[1][3] == 4 * 3600.0  # 03:00 to 07:00


def test_a_wrapped_window_times_out_one_hour_after_the_stop_hour(rig: Rig) -> None:
    rig.settings[rig.app].values.update({"night.hour": 22, "night.stop_at": 4})
    rig.at(23, 0)
    failed_night(rig)
    rig.run(scheduled=True)
    run = next(c for c in rig.launcher.calls if c[0] == "run")
    assert run[1][3] == 6 * 3600.0  # 23:00 to 05:00


def test_a_scheduled_session_gets_the_stop_time_in_its_environment(rig: Rig) -> None:
    rig.at(3, 0)
    failed_night(rig)
    rig.run(scheduled=True)
    run = next(c for c in rig.launcher.calls if c[0] == "run")
    stop = datetime.fromisoformat(run[1][2]["BULL_NIGHT_STOP"])
    assert stop.replace(tzinfo=None) == datetime(2026, 12, 8, 6, 0)


def test_a_session_by_hand_has_no_stop_time(rig: Rig) -> None:
    failed_night(rig)
    rig.run()
    run = next(c for c in rig.launcher.calls if c[0] == "run")
    assert "BULL_NIGHT_STOP" not in run[1][2]


def test_a_session_by_hand_times_out_after_five_hours(rig: Rig) -> None:
    failed_night(rig)
    rig.run()
    run = next(c for c in rig.launcher.calls if c[0] == "run")
    assert run[1][3] == 5 * 3600.0


def test_no_session_starts_once_the_stop_hour_has_come(rig: Rig) -> None:
    rig.at(5, 30)
    failed_night(rig)
    rig.runner.on_queue_run = lambda n: rig.at(6, 10)
    rig.run(scheduled=True)
    assert [c for c in rig.launcher.calls if c[0] == "run"] == []


def test_by_hand_the_stop_hour_does_not_stop_a_session(rig: Rig) -> None:
    rig.at(6, 10)
    failed_night(rig)
    rig.run(scheduled=False)
    assert len([c for c in rig.launcher.calls if c[0] == "run"]) == 1


def test_the_session_outcome_goes_to_the_record(rig: Rig) -> None:
    rig.launcher.result = SessionRun(SessionOutcome.USAGE_LIMIT, "usage limit reached")
    failed_night(rig)
    record = rig.run()
    assert record.session == SessionRun(
        SessionOutcome.USAGE_LIMIT, "usage limit reached"
    )


def test_a_night_without_a_session_has_no_session_in_its_record(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])
    assert rig.run().session is None


def test_the_record_exists_before_the_session_starts(rig: Rig) -> None:
    failed_night(rig)
    rig.run()
    assert len(rig.launcher.snapshots) == 1
    assert rig.launcher.snapshots[0].night_branch == NIGHT


def beta_fixed(rig: Rig) -> None:
    """What `bull night merge` leaves in the record when the session fixed and merged beta."""

    def effect(path: Path) -> None:
        record = read_record(rig.files, path)
        rig.git.heads[NIGHT] = SHA2
        write_record(
            rig.files,
            path.parent,
            replace(
                record,
                merged=(*record.merged, Merged("beta", SHA2, "feature/beta/accepted")),
                fixed=("beta",),
                fixes_used=1,
                waiting=tuple(w for w in record.waiting if w.slug != "beta"),
            ),
        )

    rig.launcher.effect = effect


def test_what_the_session_wrote_to_the_record_is_kept(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )
    beta_fixed(rig)
    record = rig.run()
    assert record.fixed == ("beta",)
    assert record.fixes_used == 1
    assert [m.slug for m in record.merged] == ["alpha", "beta"]


def test_a_session_that_merged_something_reruns_the_queue_once(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted"), ("gamma", "accepted")])
    rig.script(
        [
            result("alpha", "merged", SHA1),
            result("beta", "failed", detail=("red",)),
            result("gamma", "held", detail=("its base beta failed",)),
        ],
        [result("gamma", "merged", "c3" * 20)],
    )
    beta_fixed(rig)
    record = rig.run()
    assert len(rig.runner.queue_calls) == 2
    assert rig.runner.queue_calls[1].argv == rig.runner.queue_calls[0].argv
    assert [m.slug for m in record.merged] == ["alpha", "beta", "gamma"]
    assert record.waiting == ()


def test_a_session_that_merged_nothing_does_not_rerun_the_queue(rig: Rig) -> None:
    failed_night(rig)
    record = rig.run()
    assert len(rig.runner.queue_calls) == 1
    assert [w.slug for w in record.waiting] == ["alpha"]


# step 9: moving the trunk


def merged_alpha(rig: Rig) -> None:
    rig.script([result("alpha", "merged", SHA1)])


def test_fast_forwards_the_trunk_to_the_night_branch_and_tags_at_the_shas(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script([result("alpha", "merged", SHA1), result("beta", "merged", SHA2)])
    record = rig.run()
    assert record.main_moved is True
    assert [c[1:] for c in rig.called("fast_forward")] == [("main", NIGHT)]
    tags = {c[1]: c[2] for c in rig.called("tag")}
    assert tags == {"feature/alpha/accepted": SHA1, "feature/beta/accepted": SHA2}
    assert rig.git.heads["main"] == SHA2


def test_the_trunk_does_not_move_when_the_night_branch_is_where_it_started(
    rig: Rig,
) -> None:
    rig.settings[rig.app].values["night.max_fixes"] = 0
    failed_night(rig)
    record = rig.run()
    assert record.main_moved is False
    assert rig.called("fast_forward") == []
    assert rig.called("tag") == []


def test_the_trunk_does_not_move_when_it_moved_during_the_night(rig: Rig) -> None:
    merged_alpha(rig)
    rig.git.ancestor = False
    record = rig.run()
    assert record.main_moved is False
    assert "main moved during the night" in record.main_reason
    assert rig.called("fast_forward") == []
    assert rig.called("tag") == []
    assert [m.slug for m in record.merged] == ["alpha"]


def test_the_trunk_does_not_move_while_checked_out_elsewhere_with_changes(
    rig: Rig, tmp_path: Path
) -> None:
    other = rig.tmp / "elsewhere"
    rig.git.worktree_list = [
        Worktree(rig.app, SAMPLE_SHA, "feature/alpha/main"),
        Worktree(other, SAMPLE_SHA, "main"),
    ]
    rig.git.clean_paths[other] = False
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is False
    assert (
        f"main is checked out with uncommitted changes in {other}" in record.main_reason
    )
    assert rig.called("fast_forward") == []
    assert rig.called("tag") == []


def test_the_trunk_does_not_move_while_dirty_in_the_app_folder(rig: Rig) -> None:
    rig.git.clean_paths[rig.app] = False
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is False
    assert (
        f"main is checked out with uncommitted changes in {rig.app}"
        in record.main_reason
    )


def test_the_trunk_does_not_move_while_a_session_works_in_the_app_folder(
    rig: Rig,
) -> None:
    rig.sessions[rig.app].state = SessionState(None, Activity.WORKING, None)
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is False
    assert "a session is working in the app folder" in record.main_reason
    assert rig.called("fast_forward") == []
    assert rig.called("tag") == []


def test_a_working_session_does_not_matter_when_the_trunk_is_not_in_the_app_folder(
    rig: Rig,
) -> None:
    rig.sessions[rig.app].state = SessionState(None, Activity.WORKING, None)
    rig.git.worktree_list = [Worktree(rig.app, SAMPLE_SHA, "feature/alpha/main")]
    merged_alpha(rig)
    assert rig.run().main_moved is True


def test_the_trunk_moves_when_checked_out_clean_and_idle_in_the_app_folder(
    rig: Rig,
) -> None:
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is True
    assert [c[1:] for c in rig.called("fast_forward")] == [("main", NIGHT)]


def test_an_unmoved_trunk_leaves_the_features_untagged_in_the_record(rig: Rig) -> None:
    rig.git.ancestor = False
    merged_alpha(rig)
    record = rig.run()
    assert record.merged == (Merged("alpha", SHA1, "feature/alpha/accepted"),)
    assert "feature/alpha/accepted" not in rig.git.tag_names


def test_the_trunk_is_the_apps_base_branch(rig: Rig) -> None:
    rig.settings[rig.app].values["base_branch"] = "trunk"
    rig.git.branches.add("trunk")
    rig.git.heads["trunk"] = SAMPLE_SHA
    rig.git.worktree_list = [Worktree(rig.app, SAMPLE_SHA, "trunk")]
    rig.set_queue([("alpha", "accepted")])
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is True
    assert [c[1:] for c in rig.called("fast_forward")] == [("trunk", NIGHT)]


# step 9 (feature push-after-merge): the push


def test_a_moved_trunk_is_pushed_once_from_the_app_root_and_the_result_recorded(
    rig: Rig,
) -> None:
    pusher = rig.with_pusher()
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is True
    assert rig.pusher_roots == [rig.app]
    assert [c for c in pusher.calls if c[0] == "push"] == [("push", (rig.app,))]
    assert record.push == pusher.result
    assert rig.on_disk().push == pusher.result


def test_the_push_comes_after_the_tags_and_before_after_merge(rig: Rig) -> None:
    rig.settings[rig.app].values["night.after_merge"] = AFTER
    pusher = rig.with_pusher()
    merged_alpha(rig)
    rig.run()
    assert pusher.tags_at_push == ["feature/alpha/accepted"]
    assert pusher.after_merge_runs_at_push == 0
    assert len(rig.runner.other) == 1


def test_a_failed_push_is_recorded_and_changes_neither_outcome_nor_the_merge(
    rig: Rig,
) -> None:
    pusher = rig.with_pusher()
    pusher.result = PushResult(PushOutcome.FAILED, "origin", (), ("rejected",))
    merged_alpha(rig)
    record = rig.run()
    assert record.push == pusher.result
    assert record.outcome is NightOutcome.RAN
    assert record.main_moved is True
    assert rig.git.heads["main"] == SHA1
    assert "feature/alpha/accepted" in rig.git.tag_names


def test_after_merge_still_runs_when_the_push_failed(rig: Rig) -> None:
    rig.settings[rig.app].values["night.after_merge"] = AFTER
    pusher = rig.with_pusher()
    pusher.result = PushResult(PushOutcome.FAILED, "origin", (), ("rejected",))
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is not None
    assert record.after_merge.exit_code == 0


@pytest.mark.parametrize(
    "outcome", [PushOutcome.UP_TO_DATE, PushOutcome.NO_REMOTE, PushOutcome.PUSHED]
)
def test_any_push_result_is_stored_as_given(rig: Rig, outcome: PushOutcome) -> None:
    pusher = rig.with_pusher()
    pusher.result = PushResult(outcome, None, (), ())
    merged_alpha(rig)
    assert rig.run().push == pusher.result


def test_a_disabled_pusher_pushes_nothing(rig: Rig) -> None:
    pusher = rig.with_pusher()
    pusher.is_enabled = False
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is True
    assert record.push is None
    assert [c for c in pusher.calls if c[0] == "push"] == []


def test_without_a_pusher_the_night_never_pushes(rig: Rig) -> None:
    merged_alpha(rig)
    record = rig.run()
    assert record.main_moved is True
    assert record.push is None


@pytest.mark.parametrize("case", ["ancestor", "dirty", "working", "where-it-started"])
def test_a_trunk_that_did_not_move_is_not_pushed(rig: Rig, case: str) -> None:
    pusher = rig.with_pusher()
    if case == "ancestor":
        rig.git.ancestor = False
        merged_alpha(rig)
    elif case == "dirty":
        rig.git.clean_paths[rig.app] = False
        merged_alpha(rig)
    elif case == "working":
        rig.sessions[rig.app].state = SessionState(None, Activity.WORKING, None)
        merged_alpha(rig)
    else:
        rig.settings[rig.app].values["night.max_fixes"] = 0
        failed_night(rig)
    record = rig.run()
    assert record.main_moved is False
    assert record.push is None
    assert [c for c in pusher.calls if c[0] == "push"] == []


def test_an_empty_queue_is_not_pushed(rig: Rig) -> None:
    pusher = rig.with_pusher()
    rig.set_queue([])
    record = rig.run()
    assert record.push is None
    assert [c for c in pusher.calls if c[0] == "push"] == []


# step 10: after_merge


AFTER = 'uv tool install --reinstall "my app"'


def test_runs_after_merge_in_the_worktree_when_the_trunk_moved(rig: Rig) -> None:
    rig.settings[rig.app].values["night.after_merge"] = AFTER
    merged_alpha(rig)
    record = rig.run()
    argv = ("uv", "tool", "install", "--reinstall", "my app")
    assert (argv, rig.worktree_path()) in rig.runner.other
    assert record.after_merge is not None
    assert record.after_merge.argv == argv
    assert record.after_merge.exit_code == 0


def test_after_merge_does_not_run_when_the_trunk_did_not_move(rig: Rig) -> None:
    rig.settings[rig.app].values["night.after_merge"] = AFTER
    rig.git.ancestor = False
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is None
    assert rig.runner.other == []


def test_unset_after_merge_runs_nothing_when_the_trunk_moved(rig: Rig) -> None:
    rig.settings[rig.app].unset.add("night.after_merge")
    merged_alpha(rig)
    record = rig.run()
    assert record.outcome is not NightOutcome.SKIPPED
    assert record.after_merge is None
    assert rig.runner.other == []


def test_after_merge_does_not_run_when_nothing_merged(rig: Rig) -> None:
    rig.settings[rig.app].values["night.after_merge"] = AFTER
    rig.settings[rig.app].values["night.max_fixes"] = 0
    failed_night(rig)
    assert rig.run().after_merge is None


def test_no_after_merge_setting_runs_nothing(rig: Rig) -> None:
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is None
    assert rig.runner.other == []


def test_after_merge_keeps_its_exit_code_and_the_last_twenty_output_lines(
    rig: Rig,
) -> None:
    from bull.Modules.foundation.Contracts import RunResult

    lines = [f"line {i}" for i in range(1, 31)]
    rig.runner.results["uv"] = RunResult(("uv",), 3, "\n".join(lines) + "\n", "", 1.0)
    rig.settings[rig.app].values["night.after_merge"] = "uv tool install ."
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is not None
    assert record.after_merge.exit_code == 3
    assert record.after_merge.output.splitlines() == lines[-20:]
    assert record.outcome is NightOutcome.RAN


def test_after_merge_with_short_output_keeps_all_of_it(rig: Rig) -> None:
    from bull.Modules.foundation.Contracts import RunResult

    rig.runner.results["uv"] = RunResult(("uv",), 0, "one\ntwo\n", "", 1.0)
    rig.settings[rig.app].values["night.after_merge"] = "uv tool install ."
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is not None
    assert record.after_merge.output.splitlines() == ["one", "two"]


# step 12: the record


def test_the_finished_record_is_written_and_equals_the_one_returned(rig: Rig) -> None:
    merged_alpha(rig)
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert record.name == "2026-12-08"
    assert record.app == rig.app
    assert record.started == rig.clock.time
    assert record.finished is not None
    assert rig.on_disk() == record
    assert (rig.record_dir() / "2026-12-08.md").exists()


def test_a_second_night_the_same_day_gets_the_next_record_name(rig: Rig) -> None:
    rig.set_queue([])
    first = rig.run()
    second = rig.run()
    assert (first.name, second.name) == ("2026-12-08", "2026-12-08-2")
    assert rig.on_disk("2026-12-08-2") == second


def test_the_night_branch_is_named_for_the_day_of_the_night(rig: Rig) -> None:
    merged_alpha(rig)
    assert rig.run().night_branch == NIGHT


# errors inside one app


def test_an_error_in_one_app_skips_it_with_the_message_and_the_next_app_runs(
    rig: Rig,
) -> None:
    second = rig.make_app("second")
    rig.launcher.fail_prepare_for[rig.app] = BullError("claude is not installed")
    records = rig.night.run([rig.app, second])
    assert records[0].outcome is NightOutcome.SKIPPED
    assert "claude is not installed" in records[0].reason
    assert records[1].app == second
    assert records[1].outcome is NightOutcome.RAN


def test_an_app_skipped_by_an_error_still_has_its_record_on_disk(rig: Rig) -> None:
    rig.launcher.fail_prepare_for[rig.app] = BullError("boom")
    record = rig.run()
    assert rig.on_disk() == record
    assert record.finished is not None


def test_a_queue_run_that_raises_skips_the_app_and_releases_the_lock(rig: Rig) -> None:
    def explode(n: int) -> None:
        raise BullError("queue exploded")

    rig.runner.on_queue_run = explode
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "queue exploded" in record.reason
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


# what the night already did stays in the record


def noted(record: NightRecord) -> str:
    """Every place a failure may be noted: the reasons and the rendered report."""
    return "\n".join([record.reason, record.main_reason, render_report(record)])


def test_a_bull_error_after_the_trunk_moved_skips_with_what_was_done_kept(
    rig: Rig,
) -> None:
    rig.git.clean_errors[rig.worktree_path()] = BullError("cannot look at the worktree")
    merged_alpha(rig)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "cannot look at the worktree" in record.reason
    assert [m.slug for m in record.merged] == ["alpha"]
    assert record.main_moved is True
    assert rig.on_disk() == record
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


def test_a_bull_error_after_the_session_merged_keeps_what_the_session_merged(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted"), ("gamma", "accepted")])
    rig.script(
        [
            result("alpha", "merged", SHA1),
            result("beta", "failed", detail=("red",)),
            result("gamma", "held", detail=("its base beta failed",)),
        ]
    )
    beta_fixed(rig)

    def explode_on_rerun(n: int) -> None:
        if n == 1:
            raise BullError("rerun exploded")

    rig.runner.on_queue_run = explode_on_rerun
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "rerun exploded" in record.reason
    assert [m.slug for m in record.merged] == ["alpha", "beta"]
    assert record.fixed == ("beta",)


def test_a_failing_worktree_removal_keeps_it_and_notes_the_failure(rig: Rig) -> None:
    rig.git.remove_error = GitError("worktree remove failed: busy")
    merged_alpha(rig)
    record = rig.run()
    assert record.worktree_kept == rig.worktree_path()
    assert "worktree remove failed: busy" in noted(record)
    assert [m.slug for m in record.merged] == ["alpha"]
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls
    assert rig.on_disk() == record


def test_a_failing_worktree_removal_does_not_hide_the_earlier_reason(rig: Rig) -> None:
    from bull.Modules.stacks.Contracts import CheckItem

    rig.stacks.prepared = [CheckItem(False, "npm ci", "no network")]
    rig.git.remove_error = GitError("worktree remove failed: busy")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert record.reason.startswith("preparing the checkout failed: npm ci")
    assert record.worktree_kept == rig.worktree_path()
    assert "worktree remove failed: busy" in noted(record)
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


def test_a_failing_worktree_removal_after_a_bull_error_keeps_the_error_reason(
    rig: Rig,
) -> None:
    def explode(n: int) -> None:
        raise BullError("queue exploded")

    rig.runner.on_queue_run = explode
    rig.git.remove_error = GitError("worktree remove failed: busy")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "queue exploded" in record.reason
    assert record.worktree_kept == rig.worktree_path()
    assert "worktree remove failed: busy" in noted(record)


def corrupt_record(rig: Rig) -> None:
    def effect(path: Path) -> None:
        path.write_text("{ this is not json")

    rig.launcher.effect = effect


def test_a_record_the_session_left_unreadable_is_noted_and_the_night_carries_on(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )
    corrupt_record(rig)
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert [m.slug for m in record.merged] == ["alpha"]
    assert [w.slug for w in record.waiting] == ["beta"]
    text = noted(record)
    assert "2026-12-08.json" in text or "unreadable" in text


def test_the_night_moves_the_trunk_after_an_unreadable_session_record(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )
    corrupt_record(rig)
    record = rig.run()
    assert record.main_moved is True
    assert "feature/alpha/accepted" in rig.git.tag_names
    assert rig.on_disk() == record


def test_one_failing_tag_is_noted_by_name_and_the_other_tags_are_still_made(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script([result("alpha", "merged", SHA1), result("beta", "merged", SHA2)])
    rig.git.tag_errors["feature/alpha/accepted"] = GitError("tag failed: locked")
    record = rig.run()
    assert record.main_moved is True
    assert record.outcome is NightOutcome.RAN
    assert "feature/beta/accepted" in rig.git.tag_names
    assert "feature/alpha/accepted" not in rig.git.tag_names
    assert "feature/alpha/accepted" in noted(record)
    assert [m.slug for m in record.merged] == ["alpha", "beta"]


def test_a_failing_first_tag_does_not_stop_the_later_ones(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted"), ("gamma", "accepted")])
    rig.script(
        [
            result("alpha", "merged", SHA1),
            result("beta", "merged", SHA2),
            result("gamma", "merged", "c3" * 20),
        ]
    )
    rig.git.tag_errors["feature/beta/accepted"] = GitError("tag failed: locked")
    record = rig.run()
    assert record.main_moved is True
    assert {"feature/alpha/accepted", "feature/gamma/accepted"} <= set(
        rig.git.tag_names
    )
    assert "feature/beta/accepted" in noted(record)


# coverage triage: missed behaviors


def test_a_trunk_without_a_backlog_file_is_nothing_and_makes_no_worktree(
    rig: Rig,
) -> None:
    for key in [k for k in rig.git.files_at if k[1] == ".bull/backlog.json"]:
        del rig.git.files_at[key]
    record = rig.run()
    assert record.outcome is NightOutcome.NOTHING
    assert rig.called("worktree_add") == []
    assert rig.runner.queue_calls == []


def test_a_repeated_queue_run_replaces_a_waiting_entry_without_duplicating_it(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted"), ("gamma", "accepted")])
    rig.script(
        [
            result("alpha", "merged", SHA1),
            result("beta", "failed", detail=("red",)),
            result("gamma", "held", detail=("its base beta failed",)),
        ],
        [result("gamma", "failed", detail=("still red",))],
    )
    beta_fixed(rig)
    record = rig.run()
    assert len(rig.runner.queue_calls) == 2
    assert record.waiting == (Waiting("gamma", "failed", ("still red",)),)


def test_a_session_record_that_went_missing_is_noted_and_the_night_carries_on(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )
    rig.launcher.effect = lambda path: path.unlink()
    record = rig.run()
    assert record.outcome is NightOutcome.RAN
    assert [m.slug for m in record.merged] == ["alpha"]
    assert [w.slug for w in record.waiting] == ["beta"]
    assert record.main_moved is True
    assert "2026-12-08.json" in noted(record) or "unreadable" in noted(record)


# coverage triage: defensive cases


def two_entries(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )


@pytest.mark.parametrize(
    "key,bad",
    [
        ("base_branch", 5),
        ("night.hour", "one"),
        ("night.stop_at", "six"),
        ("night.max_fixes", "three"),
        ("night.after_merge", 5),
    ],
)
def test_a_wrong_typed_setting_skips_the_app_with_the_error(
    rig: Rig, key: str, bad: object
) -> None:
    rig.settings[rig.app].values[key] = bad
    two_entries(rig)
    record = rig.run(scheduled=True)
    assert record.outcome is NightOutcome.SKIPPED
    assert record.reason != ""
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls or (
        rig.lock.calls == []
    )


def set_backlog(rig: Rig, text: str) -> None:
    for key in [k for k in rig.git.files_at if k[1] == ".bull/backlog.json"]:
        rig.git.files_at[key] = text


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[]",
        '{"format": 1}',
        '{"format": 1, "items": "alpha"}',
        '{"format": 1, "items": ["alpha"]}',
    ],
)
def test_a_trunk_backlog_that_is_not_a_backlog_skips_the_app_naming_it(
    rig: Rig, text: str
) -> None:
    set_backlog(rig, text)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "main:.bull/backlog.json" in record.reason
    assert rig.called("worktree_add") == []


def raw_queue_output(rig: Rig, stdout: str, code: int = 0, stderr: str = "") -> None:
    from bull.Modules.foundation.Contracts import RunResult

    def answer(args: tuple[str, ...], cwd: Path, env: object) -> RunResult:
        return RunResult(args, code, stdout, stderr, 0.01)

    rig.runner._queue_run = answer  # type: ignore[method-assign,assignment]


@pytest.mark.parametrize(
    "stdout",
    [
        "not json at all",
        "",
        "[]",
        "{}",
        '{"results": "none"}',
        '{"results": ["alpha"]}',
        '{"results": [{"slug": "alpha"}]}',
        '{"results": [{"slug": "alpha", "outcome": "merged", "sha": null, "detail": []}]}',
    ],
)
def test_a_queue_run_output_that_cannot_be_read_skips_with_exit_code_and_stderr(
    rig: Rig, stdout: str
) -> None:
    raw_queue_output(rig, stdout, code=7, stderr="first\nsecond\nboom: it broke")
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "7" in record.reason
    assert "boom: it broke" in record.reason
    assert record.merged == ()
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


@pytest.mark.parametrize("command", ['uv "tool install', "   "])
def test_an_after_merge_that_cannot_be_used_is_minus_one_and_the_night_carries_on(
    rig: Rig, command: str
) -> None:
    rig.settings[rig.app].values["night.after_merge"] = command
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is not None
    assert record.after_merge.exit_code == -1
    assert record.after_merge.output != ""
    assert rig.runner.other == []
    assert record.outcome is NightOutcome.RAN
    assert record.main_moved is True
    assert record.finished is not None


def test_an_after_merge_that_cannot_start_is_minus_one_with_the_reason(
    rig: Rig,
) -> None:
    error = BullError("cannot start uv")
    rig.settings[rig.app].values["night.after_merge"] = "uv tool install ."
    rig.runner.other_error = error
    merged_alpha(rig)
    record = rig.run()
    assert record.after_merge is not None
    assert record.after_merge.exit_code == -1
    assert "uv" in record.after_merge.output
    assert record.outcome is NightOutcome.RAN
    assert record.main_moved is True
    assert "feature/alpha/accepted" in rig.git.tag_names


@pytest.mark.parametrize(
    "text",
    ["[]", '{"format": 1}', '{"format": 1, "apps": "a"}', '{"format": 1, "apps": [3]}'],
)
def test_a_night_list_that_is_not_a_night_list_is_a_format_error_in_the_run(
    rig: Rig, text: str
) -> None:
    rig.set_queue([])
    rig.files.write_atomic(rig.tmp / "config" / "night.json", text)
    with pytest.raises(FileFormatError, match="night.json") as caught:
        rig.night.run()
    assert "fix or delete the file" in f"{caught.value.message} {caught.value.fix}"


# step 8: a fix the session left open

CUT_OFF = "the night session ended mid-fix"
GAMMA = ActiveFeature("gamma", Track(4, ()), (), False)


def calls_log(rig: Rig) -> list[str]:
    return [n for n, _ in rig.git.calls]


def watch_store(rig: Rig) -> None:
    """Logs the status store's feature changes into the git call list, to check the order."""
    store = rig.worktree_store()
    for name in ("end_feature", "restore_feature"):
        original = getattr(store, name)

        def wrapper(*args: object, _o=original, _n=name):  # type: ignore[no-untyped-def]
            rig.git.calls.append((_n, args))
            return _o(*args)

        setattr(store, name, wrapper)


def committing_cleans(rig: Rig) -> None:
    """A real commit leaves the folder clean."""
    original = rig.git.commit_all

    def commit_all(root: Path, message: str) -> str | None:
        sha = original(root, message)
        rig.git.clean_paths[root] = True
        return sha

    rig.git.commit_all = commit_all  # type: ignore[method-assign]


def commits(rig: Rig) -> list[str]:
    return [str(a[1]) for n, a in rig.git.calls if n == "commit_all"]


def fix_opened(
    rig: Rig,
    slug: str = "alpha",
    aside: ActiveFeature | None = None,
    dirty: bool = True,
) -> None:
    """The session ran `night fix <slug>` (the feature is active on its branch) and stopped."""
    watch_store(rig)
    committing_cleans(rig)
    rig.git.branches.add(f"feature/{slug}/main")
    backlog = rig.worktree_path() / ".bull" / "backlog.json"

    def effect(path: Path) -> None:
        record = read_record(rig.files, path)
        rig.git.branch = f"feature/{slug}/main"
        rig.git.clean_paths[rig.worktree_path()] = not dirty
        store = rig.worktree_store()
        store.status = replace(
            store.status, feature=ActiveFeature(slug, Track(4, ()), (), False)
        )
        items = [
            {
                "slug": slug,
                "title": slug,
                "description": "",
                "state": "active",
                "added": "2026-12-01T09:00:00Z",
                "brief": f"docs/features/{slug}.md",
                "base": None,
                "tweak": False,
            }
        ]
        rig.files.write_atomic(backlog, json.dumps({"format": 1, "items": items}))
        write_record(
            rig.files, path.parent, replace(record, fixes_used=1, set_aside=aside)
        )

    rig.launcher.effect = effect


ASIDES = [None, GAMMA]
ASIDE_IDS = ["no feature set aside", "a feature set aside"]


@pytest.mark.parametrize("aside", ASIDES, ids=ASIDE_IDS)
def test_an_open_fix_has_its_uncommitted_work_committed_as_cut_off(
    rig: Rig, aside: ActiveFeature | None
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=aside)
    rig.run()
    assert "wip(night): alpha cut off mid-fix" in commits(rig)
    names = calls_log(rig)
    wip = commits(rig).index("wip(night): alpha cut off mid-fix")
    assert wip == 0
    assert names.index("commit_all") < names.index("switch", names.index("commit_all"))


def test_an_open_fix_with_nothing_uncommitted_makes_no_wip_commit(rig: Rig) -> None:
    failed_night(rig)
    fix_opened(rig, dirty=False)
    rig.run()
    assert "wip(night): alpha cut off mid-fix" not in commits(rig)
    assert "chore: night: alpha cut off mid-fix" in commits(rig)


@pytest.mark.parametrize("aside", ASIDES, ids=ASIDE_IDS)
def test_an_open_fix_puts_the_worktree_back_on_the_night_branch_with_a_chore_commit(
    rig: Rig, aside: ActiveFeature | None
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=aside)
    rig.run()
    switches = [a for n, a in rig.git.calls if n == "switch"]
    assert (rig.worktree_path(), NIGHT) in switches
    assert commits(rig)[-1] == "chore: night: alpha cut off mid-fix"
    assert rig.git.branch == NIGHT


@pytest.mark.parametrize("aside", ASIDES, ids=ASIDE_IDS)
def test_an_open_fix_ends_the_fixed_feature_and_requeues_its_backlog_item(
    rig: Rig, aside: ActiveFeature | None
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=aside)
    rig.run()
    assert "end_feature" in calls_log(rig)
    backlog = rig.worktree_path() / ".bull" / "backlog.json"
    states = {i["slug"]: i["state"] for i in json.loads(backlog.read_text())["items"]}
    assert states["alpha"] == "accepted"
    if aside is None:
        assert rig.worktree_store().status.feature is None
    assert (
        rig.stores[rig.app].status.feature is None
    )  # the app's own store is untouched


def test_an_open_fix_restores_the_set_aside_feature_and_clears_the_record(
    rig: Rig,
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=GAMMA)
    record = rig.run()
    assert rig.worktree_store().status.feature == GAMMA
    assert (
        rig.stores[rig.app].status.feature is None
    )  # the app's own store is untouched
    assert ("restore_feature", (GAMMA,)) in rig.git.calls
    assert record.set_aside is None
    assert rig.on_disk().set_aside is None
    names = calls_log(rig)
    assert names.index("end_feature") < names.index("restore_feature")


def test_an_open_fix_without_a_set_aside_feature_restores_nothing(rig: Rig) -> None:
    failed_night(rig)
    fix_opened(rig)
    rig.run()
    assert "restore_feature" not in calls_log(rig)


@pytest.mark.parametrize("aside", ASIDES, ids=ASIDE_IDS)
def test_an_open_fix_goes_to_waiting_as_ended_mid_fix(
    rig: Rig, aside: ActiveFeature | None
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=aside)
    record = rig.run()
    entries = [w for w in record.waiting if w.slug == "alpha"]
    assert len(entries) == 1
    assert CUT_OFF in entries[0].detail
    assert [w.slug for w in rig.on_disk().waiting] == ["alpha"]


def test_the_report_says_the_night_session_ended_mid_fix(rig: Rig) -> None:
    failed_night(rig)
    fix_opened(rig, aside=GAMMA)
    rig.run()
    report = (rig.record_dir() / "2026-12-08.md").read_text()
    assert CUT_OFF in report
    assert "bull queue fix alpha" in report


def test_an_open_fix_does_not_stop_the_trunk_moving_with_the_nights_other_merges(
    rig: Rig,
) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("beta", "merged", SHA1), result("alpha", "failed", detail=("red",))]
    )
    fix_opened(rig, aside=GAMMA)
    record = rig.run()
    assert record.main_moved is True
    names = calls_log(rig)
    assert "fast_forward" in names
    assert ("tag", (rig.app, "feature/beta/accepted", SHA1)) in rig.git.calls
    assert [m.slug for m in record.merged] == ["beta"]
    # the human's feature is back before the trunk moves, and is still the active one
    assert names.index("restore_feature") < names.index("fast_forward")
    assert rig.worktree_store().status.feature == GAMMA


def test_the_trunk_moves_after_the_closing_commit_even_with_no_other_merge(
    rig: Rig,
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=GAMMA)
    record = rig.run()
    names = calls_log(rig)
    assert record.main_moved is True
    assert names.index("fast_forward") > max(
        i for i, n in enumerate(names) if n == "commit_all"
    )


def test_a_fix_the_session_closed_with_ask_gets_no_extra_commit(rig: Rig) -> None:
    failed_night(rig)
    watch_store(rig)

    def effect(path: Path) -> None:
        record = read_record(rig.files, path)
        write_record(
            rig.files,
            path.parent,
            replace(
                record,
                fixes_used=1,
                questions=(Question("alpha", "Where we are: fixing alpha."),),
                waiting=(Waiting("alpha", "asks", ()),),
            ),
        )

    rig.launcher.effect = effect
    record = rig.run()
    assert commits(rig) == []
    assert [(w.slug, w.outcome) for w in record.waiting] == [("alpha", "asks")]
    assert CUT_OFF not in (rig.record_dir() / "2026-12-08.md").read_text()


def test_a_fix_the_session_closed_with_merge_gets_no_extra_commit(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("alpha", "merged", SHA1), result("beta", "failed", detail=("red",))]
    )
    watch_store(rig)
    beta_fixed(rig)
    record = rig.run()
    assert commits(rig) == []
    assert record.fixed == ("beta",)
    assert not any(CUT_OFF in w.detail for w in record.waiting)


# step 8: an open fix nobody can name, an unreadable record, a git failure


@pytest.mark.parametrize(
    "branch", [None, "other"], ids=["detached HEAD", "other branch"]
)
def merged_beta_failed_alpha(rig: Rig) -> None:
    """beta merges, alpha fails: the night branch is ahead of the trunk, so it could move."""
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [result("beta", "merged", SHA1), result("alpha", "failed", detail=("red",))]
    )


@pytest.mark.parametrize(
    "branch", [None, "other"], ids=["detached HEAD", "other branch"]
)
def test_a_worktree_left_on_a_stray_branch_goes_back_to_the_night_branch(
    rig: Rig, branch: str | None
) -> None:
    merged_beta_failed_alpha(rig)
    committing_cleans(rig)

    def effect(path: Path) -> None:
        rig.git.branch = branch  # type: ignore[assignment]
        rig.git.clean_paths[rig.worktree_path()] = True

    rig.launcher.effect = effect
    record = rig.run()
    switches = [a for n, a in rig.git.calls if n == "switch"]
    assert (rig.worktree_path(), NIGHT) in switches
    assert rig.git.branch == NIGHT
    assert not any("cut off mid-fix" in m for m in commits(rig))
    assert [w.slug for w in record.waiting] == ["alpha"]
    assert not any(CUT_OFF in w.detail for w in record.waiting)
    assert record.main_moved is True
    assert "fast_forward" in calls_log(rig)


def unreadable_after_open_fix(rig: Rig, aside: ActiveFeature | None) -> None:
    fix_opened(rig, aside=aside)
    opened = rig.launcher.effect
    assert opened is not None

    def effect(path: Path) -> None:
        opened(path)
        path.write_text("{ this is not json")

    rig.launcher.effect = effect


@pytest.mark.parametrize(
    "setup",
    ["branch", "active"],
    ids=["worktree on the feature branch", "feature active in the worktree"],
)
def test_an_open_fix_with_an_unreadable_record_does_not_move_the_trunk(
    rig: Rig, setup: str
) -> None:
    merged_beta_failed_alpha(rig)
    unreadable_after_open_fix(rig, GAMMA)
    if setup == "active":
        inner = rig.launcher.effect
        assert inner is not None

        def effect(path: Path) -> None:
            inner(path)
            rig.git.branch = NIGHT  # on the night branch, but a feature is active

        rig.launcher.effect = effect
    record = rig.run()
    assert record.main_moved is False
    assert "fast_forward" not in calls_log(rig)
    assert rig.git.tag_names == set() or not any(
        t.endswith("/accepted") for t in rig.git.tag_names
    )
    assert "ended mid-fix" in record.main_reason
    assert "record can't be read" in record.main_reason
    report = (rig.record_dir() / "2026-12-08.md").read_text()
    assert "record can't be read" in report
    assert (
        rig.stores[rig.app].status.feature is None
    )  # the app's own store is untouched


@pytest.mark.parametrize("failing", ["switch", "commit_all"])
def test_a_git_failure_closing_an_open_fix_skips_the_app_and_moves_no_trunk(
    rig: Rig, failing: str
) -> None:
    failed_night(rig)
    fix_opened(rig, aside=GAMMA)

    def boom(*args: object, **kwargs: object) -> None:
        raise GitError(f"{failing} failed: no way")

    setattr(rig.git, failing, boom)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert f"{failing} failed: no way" in record.reason
    assert record.main_moved is False
    assert "fast_forward" not in calls_log(rig)
    # step 11: a worktree with changes is kept; a clean one is removed
    dirty = not rig.git.clean_paths[rig.worktree_path()]
    assert (record.worktree_kept == rig.worktree_path()) is dirty
    assert rig.on_disk() == record
    assert ("release", (rig.app, rig.lock.token)) in rig.lock.calls


# coverage triage: closing out an open fix


def backlog_file(rig: Rig) -> Path:
    return rig.worktree_path() / ".bull" / "backlog.json"


def after_open_fix(rig: Rig, extra: Callable[[Path], None], **kwargs: object) -> None:
    """The session opens a fix (see `fix_opened`), then `extra` changes what it left."""
    fix_opened(rig, **kwargs)  # type: ignore[arg-type]
    opened = rig.launcher.effect
    assert opened is not None

    def effect(path: Path) -> None:
        opened(path)
        extra(path)

    rig.launcher.effect = effect


def test_a_fix_left_open_and_missing_from_waiting_gets_a_waiting_entry(
    rig: Rig,
) -> None:
    failed_night(rig)
    rig.set_queue([("alpha", "accepted"), ("delta", "accepted")])

    def drop_waiting(path: Path) -> None:
        record = read_record(rig.files, path)
        write_record(rig.files, path.parent, replace(record, waiting=()))

    after_open_fix(rig, drop_waiting, slug="delta", aside=GAMMA)
    record = rig.run()
    entries = [w for w in record.waiting if w.slug == "delta"]
    assert len(entries) == 1
    assert entries[0].detail == (CUT_OFF,) or CUT_OFF in "".join(entries[0].detail)
    assert "delta" not in [m.slug for m in record.merged]
    report = (rig.record_dir() / "2026-12-08.md").read_text()
    assert CUT_OFF in report


def test_a_set_aside_feature_alone_is_restored_without_a_cut_off_commit(
    rig: Rig,
) -> None:
    failed_night(rig)
    watch_store(rig)
    committing_cleans(rig)

    def effect(path: Path) -> None:
        record = read_record(rig.files, path)
        write_record(rig.files, path.parent, replace(record, set_aside=GAMMA))

    rig.launcher.effect = effect
    record = rig.run()
    assert rig.worktree_store().status.feature == GAMMA
    assert ("restore_feature", (GAMMA,)) in rig.git.calls
    assert "chore: night: restore gamma" in commits(rig)
    assert not any("cut off mid-fix" in m for m in commits(rig))
    assert "end_feature" not in calls_log(rig)
    assert record.set_aside is None
    assert rig.on_disk().set_aside is None
    switches = [a for n, a in rig.git.calls if n == "switch"]
    assert switches == []
    assert [w.slug for w in record.waiting] == ["alpha"]
    assert not any(CUT_OFF in w.detail for w in record.waiting)


def test_a_feature_active_on_the_night_branch_is_the_open_fix(rig: Rig) -> None:
    failed_night(rig)

    def stay_on_night(path: Path) -> None:
        rig.git.branch = NIGHT

    after_open_fix(rig, stay_on_night, slug="delta", aside=GAMMA)
    record = rig.run()
    assert "end_feature" in calls_log(rig)
    states = {
        i["slug"]: i["state"]
        for i in json.loads(backlog_file(rig).read_text())["items"]
    }
    assert states["delta"] == "accepted"
    assert any("cut off mid-fix" in m for m in commits(rig))
    assert rig.worktree_store().status.feature == GAMMA
    assert record.set_aside is None
    assert any(w.slug == "delta" and CUT_OFF in w.detail for w in record.waiting)


def test_a_cut_off_slug_the_queue_rerun_merged_stays_merged(rig: Rig) -> None:
    rig.set_queue([("alpha", "accepted"), ("beta", "accepted")])
    rig.script(
        [
            result("alpha", "failed", detail=("red",)),
            result("beta", "failed", detail=("red",)),
        ],
        [result("alpha", "merged", SHA1)],
    )

    def session_merged_beta(path: Path) -> None:
        record = read_record(rig.files, path)
        write_record(
            rig.files,
            path.parent,
            replace(
                record,
                merged=(*record.merged, Merged("beta", SHA2, "feature/beta/accepted")),
                waiting=tuple(w for w in record.waiting if w.slug != "beta"),
            ),
        )

    after_open_fix(rig, session_merged_beta, slug="alpha", aside=GAMMA)
    record = rig.run()
    assert len(rig.runner.queue_calls) == 2
    assert "alpha" in [m.slug for m in record.merged]
    assert not any(w.slug == "alpha" for w in record.waiting)


def test_a_worktree_without_a_backlog_file_requeues_nothing_and_still_closes(
    rig: Rig,
) -> None:
    failed_night(rig)

    def remove_backlog(path: Path) -> None:
        backlog_file(rig).unlink()

    after_open_fix(rig, remove_backlog, aside=GAMMA)
    record = rig.run()
    assert not backlog_file(rig).exists()
    assert "end_feature" in calls_log(rig)
    assert "chore: night: alpha cut off mid-fix" in commits(rig)
    assert record.outcome is not NightOutcome.SKIPPED
    assert rig.worktree_store().status.feature == GAMMA
    assert any(w.slug == "alpha" and CUT_OFF in w.detail for w in record.waiting)


def test_a_worktree_backlog_that_is_not_a_backlog_skips_the_app_naming_it(
    rig: Rig,
) -> None:
    failed_night(rig)
    junk = '{"format": 1, "items": "alpha"}'

    def break_backlog(path: Path) -> None:
        backlog_file(rig).write_text(junk)

    after_open_fix(rig, break_backlog, aside=GAMMA)
    record = rig.run()
    assert record.outcome is NightOutcome.SKIPPED
    assert "backlog.json" in record.reason
    assert backlog_file(rig).read_text() == junk
    assert record.main_moved is False
    assert "fast_forward" not in calls_log(rig)


# feature phone-notifications: one notice per app, after its record is written


class _RecordFirstReports(MockNightReports):
    """Its `summary_line` notes whether the app's record file already exists on disk."""

    def __init__(self, rig: Rig) -> None:
        super().__init__()
        self._rig = rig
        self.records_seen: list[bool] = []

    def summary_line(self, app: Path) -> str | None:
        folder = self._rig.record_dir(app)
        self.records_seen.append(folder.is_dir() and any(folder.glob("*.json")))
        return super().summary_line(app)


def notifying_night(rig: Rig, outbox: MockOutbox | None) -> None:
    rig.night = LiveNight(
        layouts=rig.layouts,
        git=rig.git,
        files=rig.files,
        runner=rig.runner,
        clock=rig.clock,
        settings_for=lambda p: rig.settings[p],
        usage_for=lambda p: rig.usages.get(p, rig.usage),
        store_for=rig._store_for,
        session_for=lambda p: rig.sessions[p],
        stacks_for=lambda p: rig.stacks,
        lock=rig.lock,
        launcher=rig.launcher,
        reports=rig.reports,
        bull_argv=BULL,
        outbox=outbox,
    )


def test_adds_one_night_notice_with_the_summary_line_after_the_record(
    rig: Rig,
) -> None:
    outbox = MockOutbox()
    reports = _RecordFirstReports(rig)
    rig.reports = reports
    notifying_night(rig, outbox)
    rig.run()
    assert len(outbox.notices) == 1
    notice = outbox.notices[0][1]
    assert notice.kind is NoticeKind.NIGHT
    assert notice.app == rig.app
    assert notice.reason == reports.brief
    assert notice.detail == ""
    assert reports.records_seen == [True]


def test_the_notice_says_night_run_finished_when_there_is_no_summary_line(
    rig: Rig,
) -> None:
    outbox = MockOutbox()
    rig.reports.record = None
    notifying_night(rig, outbox)
    rig.run()
    assert [n.reason for _, n in outbox.notices] == ["night run finished"]


def test_adds_one_notice_for_each_app_that_runs(rig: Rig) -> None:
    b = rig.make_app("b")
    outbox = MockOutbox()
    notifying_night(rig, outbox)
    rig.night.run([rig.app, b])
    assert [n.app for _, n in outbox.notices] == [rig.app, b]
    assert all(n.kind is NoticeKind.NIGHT for _, n in outbox.notices)


def test_a_night_that_found_nothing_to_do_still_adds_its_notice(rig: Rig) -> None:
    rig.set_queue([])
    outbox = MockOutbox()
    notifying_night(rig, outbox)
    assert rig.run().outcome is NightOutcome.NOTHING
    assert len(outbox.notices) == 1


def test_a_skipped_night_still_adds_its_notice(rig: Rig) -> None:
    gone = rig.make_app("gone", exists=False)
    outbox = MockOutbox()
    notifying_night(rig, outbox)
    assert rig.night.run([gone])[0].outcome is NightOutcome.SKIPPED
    assert [n.app for _, n in outbox.notices] == [gone]


def test_a_missed_night_still_adds_its_notice(rig: Rig) -> None:
    rig.at(7, 30)
    outbox = MockOutbox()
    notifying_night(rig, outbox)
    assert rig.run(scheduled=True).outcome is NightOutcome.MISSED
    assert len(outbox.notices) == 1


def test_no_outbox_means_no_notices_and_the_night_runs_as_before(rig: Rig) -> None:
    notifying_night(rig, None)
    record = rig.run()
    assert record.outcome is not NightOutcome.SKIPPED
    assert rig.on_disk().app == rig.app


def test_no_relay_means_the_outbox_takes_nothing_and_the_night_runs(rig: Rig) -> None:
    outbox = MockOutbox(running=False)
    notifying_night(rig, outbox)
    record = rig.run()
    assert record.outcome is not NightOutcome.SKIPPED
    assert outbox.notices == []


@pytest.mark.parametrize(
    "error", [BullError("outbox is broken"), OSError("disk full")], ids=["bull", "os"]
)
def test_a_failure_to_add_a_notice_is_one_stderr_line_and_changes_nothing(
    rig: Rig, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    baseline = Rig(rig.tmp / "baseline")
    expected = baseline.run()
    outbox = MockOutbox()
    outbox.error = error
    notifying_night(rig, outbox)
    record = rig.run()
    assert record.outcome is expected.outcome
    assert record.reason == expected.reason
    assert rig.on_disk().outcome is expected.outcome
    err = capsys.readouterr().err
    assert len([line for line in err.splitlines() if line.strip()]) == 1


def test_a_failed_notice_for_one_app_does_not_stop_the_next_app(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    b = rig.make_app("b")
    outbox = MockOutbox()
    outbox.error = OSError("disk full")
    notifying_night(rig, outbox)
    records = rig.night.run([rig.app, b])
    assert [r.app for r in records] == [rig.app, b]
    assert len(capsys.readouterr().err.strip().splitlines()) == 2
