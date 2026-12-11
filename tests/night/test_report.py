"""Tests for `bull.Modules.night.report` (`LiveNightReports`), feature night-run.

The disk is real (a temporary folder holds the apps and the user config folder, where the night
list lives); records are written as JSON by hand, as Data models fixes them.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import AppLayout, FileFormatError, Files
from bull.Modules.foundation.mocks import MockLayouts, sample_layout
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.night.Contracts import (
    AfterMerge,
    Merged,
    NightOutcome,
    NightRecord,
    Question,
    SessionOutcome,
    SessionRun,
    Waiting,
)
from bull.Modules.night.report import LiveNightReports, render_report

TAIL = " — `.bull/run/night/{name}.md`; `bull night seen` when read"


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise FileFormatError(f"{path}: invalid JSON: {e.msg}") from e

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")


class DiskLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__(base)
        self.base = base

    def at(self, root: Path) -> AppLayout:
        return sample_layout(root)

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


def record(name: str = "2026-12-08", **over: object) -> dict[str, object]:
    data: dict[str, object] = {
        "format": 1,
        "name": name,
        "started": f"{name[:10]}T09:00:04Z",
        "finished": None,
        "outcome": "ran",
        "reason": "",
        "night_branch": None,
        "main_moved": True,
        "main_reason": "",
        "merged": [],
        "fixed": [],
        "fixes_used": 0,
        "waiting": [],
        "questions": [],
        "session": None,
        "worktree_kept": None,
        "after_merge": None,
        "set_aside": None,
    }
    data.update(over)
    return data


class Rig:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.reports = LiveNightReports(DiskLayouts(base), DiskFiles())

    def app(self, name: str = "pomodoro") -> Path:
        root = self.base / "apps" / name
        root.mkdir(parents=True, exist_ok=True)
        return root

    def night(self, app: Path) -> Path:
        return app / ".bull" / "run" / "night"

    def write(self, app: Path, data: dict[str, object]) -> None:
        d = self.night(app)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{data['name']}.json").write_text(json.dumps(data))

    def seen_name(self, app: Path) -> object:
        data = json.loads((self.night(app) / "seen.json").read_text())
        assert data["format"] == 1
        return data["seen"]

    def set_list(self, apps: list[Path]) -> None:
        cfg = self.base / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "night.json").write_text(
            json.dumps({"format": 1, "apps": [str(a) for a in apps]})
        )


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def merged(slug: str) -> dict[str, str]:
    return {"slug": slug, "sha": "c4e1a7f9b2d8", "tag": f"feature/{slug}/accepted"}


# latest


def test_latest_is_none_without_records(rig: Rig) -> None:
    assert rig.reports.latest(rig.app()) is None


def test_latest_is_none_for_a_missing_night_folder_but_seen_file_alone(
    rig: Rig,
) -> None:
    app = rig.app()
    rig.night(app).mkdir(parents=True)
    (rig.night(app) / "seen.json").write_text('{"format": 1, "seen": "x"}')
    assert rig.reports.latest(app) is None


def test_latest_picks_the_newest_by_started_not_by_name(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-08", started="2026-12-08T09:00:00Z"))
    rig.write(app, record("2026-12-08-2", started="2026-12-08T13:00:00Z"))
    rig.write(app, record("2026-12-07", started="2026-12-07T09:00:00Z"))
    latest = rig.reports.latest(app)
    assert latest is not None and latest.name == "2026-12-08-2"


def test_latest_picks_by_started_even_when_name_sorts_earlier(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-09", started="2026-12-08T01:00:00Z"))
    rig.write(app, record("2026-12-08", started="2026-12-08T09:00:00Z"))
    latest = rig.reports.latest(app)
    assert latest is not None and latest.name == "2026-12-08"


def test_latest_ignores_seen_json_and_markdown_reports(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-08"))
    (rig.night(app) / "seen.json").write_text('{"format": 1, "seen": "2026-12-08"}')
    (rig.night(app) / "2026-12-09.md").write_text("# report")
    latest = rig.reports.latest(app)
    assert latest is not None and latest.name == "2026-12-08"


def test_latest_raises_for_a_malformed_record(rig: Rig) -> None:
    app = rig.app()
    rig.night(app).mkdir(parents=True)
    (rig.night(app) / "2026-12-08.json").write_text("{oops")
    with pytest.raises(FileFormatError):
        rig.reports.latest(app)


# unseen_line


def test_unseen_line_is_none_without_records(rig: Rig) -> None:
    assert rig.reports.unseen_line(rig.app()) is None


def test_unseen_line_counts_merged_fixed_and_waiting(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app,
        record(
            merged=[merged("a"), merged("b")],
            fixed=["b"],
            waiting=[{"slug": "c", "outcome": "asks", "detail": []}],
        ),
    )
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_for_a_quiet_night_has_zero_counts(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(outcome="nothing-queued"))
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_says_trunk_not_moved(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app,
        record(
            main_moved=False,
            main_reason="main moved during the night",
            merged=[merged("a")],
        ),
    )
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting, trunk not moved"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_says_missed(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(outcome="missed", main_moved=False, reason="started at 7"))
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, missed"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_says_skipped_with_the_reason(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app,
        record(outcome="skipped", main_moved=False, reason="a session is running"),
    )
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, skipped: a session is running"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_is_none_once_the_latest_is_seen(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record())
    rig.reports.mark_seen(app)
    assert rig.reports.unseen_line(app) is None


def test_unseen_line_returns_for_a_newer_record_after_seen(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-08"))
    rig.reports.mark_seen(app)
    rig.write(app, record("2026-12-09"))
    line = rig.reports.unseen_line(app)
    assert line is not None and line.startswith("Night 2026-12-09:")


# summary_line


def test_summary_line_is_none_without_records(rig: Rig) -> None:
    assert rig.reports.summary_line(rig.app()) is None


def test_summary_line_counts_merged_fixed_and_waiting_without_the_tail(
    rig: Rig,
) -> None:
    app = rig.app()
    rig.write(
        app,
        record(
            merged=[merged("a"), merged("b")],
            fixed=["b"],
            waiting=[{"slug": "c", "outcome": "asks", "detail": []}],
        ),
    )
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
    )


def test_summary_line_is_the_unseen_line_up_to_its_tail(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(merged=[merged("a")]))
    unseen = rig.reports.unseen_line(app)
    assert unseen is not None
    assert unseen.split(" \u2014 ")[0] == rig.reports.summary_line(app)


def test_summary_line_stays_the_same_after_mark_seen(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(merged=[merged("a")]))
    before = rig.reports.summary_line(app)
    rig.reports.mark_seen(app)
    assert rig.reports.unseen_line(app) is None
    assert rig.reports.summary_line(app) == before
    assert before == "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"


def test_summary_line_says_trunk_not_moved(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app,
        record(
            main_moved=False,
            main_reason="main moved during the night",
            merged=[merged("a")],
        ),
    )
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting, trunk not moved"
    )


def test_summary_line_says_missed(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(outcome="missed", main_moved=False, reason="started at 7"))
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, missed"
    )


def test_summary_line_says_skipped_with_the_reason(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app,
        record(outcome="skipped", main_moved=False, reason="a session is running"),
    )
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, skipped: a session is running"
    )


def test_summary_line_uses_the_newest_record_after_seen(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-08"))
    rig.reports.mark_seen(app)
    rig.write(app, record("2026-12-09"))
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-09: 0 merged, 0 fixed, 0 waiting"
    )


def test_summary_line_raises_for_a_malformed_record(rig: Rig) -> None:
    app = rig.app()
    rig.night(app).mkdir(parents=True)
    (rig.night(app) / "2026-12-08.json").write_text("{oops")
    with pytest.raises(FileFormatError):
        rig.reports.summary_line(app)


# mark_seen


def test_mark_seen_returns_none_without_records(rig: Rig) -> None:
    app = rig.app()
    assert rig.reports.mark_seen(app) is None
    assert not (rig.night(app) / "seen.json").exists()


def test_mark_seen_writes_seen_json_and_returns_the_name(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-07", started="2026-12-07T09:00:00Z"))
    rig.write(app, record("2026-12-08"))
    assert rig.reports.mark_seen(app) == "2026-12-08"
    assert rig.seen_name(app) == "2026-12-08"


def test_mark_seen_twice_keeps_the_same_name(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record())
    rig.reports.mark_seen(app)
    assert rig.reports.mark_seen(app) == "2026-12-08"
    assert rig.seen_name(app) == "2026-12-08"


# machine_summary


def test_machine_summary_is_empty_without_a_night_list(rig: Rig) -> None:
    assert rig.reports.machine_summary() == []


def test_machine_summary_lists_unseen_apps_in_list_order(rig: Rig) -> None:
    zed, abe = rig.app("zed"), rig.app("abe")
    rig.write(zed, record(merged=[merged("a")]))
    rig.write(abe, record(outcome="missed"))
    rig.set_list([zed, abe])
    assert rig.reports.machine_summary() == [
        "zed: Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"
        + TAIL.format(name="2026-12-08"),
        "abe: Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, missed"
        + TAIL.format(name="2026-12-08"),
    ]


def test_machine_summary_leaves_out_seen_apps_and_apps_without_records(
    rig: Rig,
) -> None:
    a, b, c = rig.app("a"), rig.app("b"), rig.app("c")
    rig.write(a, record())
    rig.write(b, record())
    rig.set_list([a, b, c])
    rig.reports.mark_seen(a)
    lines = rig.reports.machine_summary()
    assert len(lines) == 1 and lines[0].startswith("b: Night ")


def test_machine_summary_is_empty_when_everything_is_seen(rig: Rig) -> None:
    a = rig.app("a")
    rig.write(a, record())
    rig.set_list([a])
    rig.reports.mark_seen(a)
    assert rig.reports.machine_summary() == []


def test_machine_summary_leaves_out_apps_not_in_the_list(rig: Rig) -> None:
    a, b = rig.app("a"), rig.app("b")
    rig.write(a, record())
    rig.write(b, record())
    rig.set_list([a])
    lines = rig.reports.machine_summary()
    assert [ln.split(":")[0] for ln in lines] == ["a"]


# render_report


def rec(**over: object) -> NightRecord:
    base = NightRecord(
        name="2026-12-08",
        app=Path("/Users/sam/apps/pomodoro"),
        started=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
        finished=None,
        outcome=NightOutcome.RAN,
        reason="",
        night_branch="night/2026-12-08",
        main_moved=True,
        main_reason="",
        merged=(),
        fixed=(),
        fixes_used=0,
        waiting=(),
        questions=(),
        session=None,
        worktree_kept=None,
        after_merge=None,
        set_aside=None,
    )
    return replace(base, **over)  # type: ignore[arg-type]


def test_report_title_has_the_app_and_the_night(rig: Rig) -> None:
    text = render_report(rec())
    first = text.splitlines()[0]
    assert first.startswith("#")
    assert "pomodoro" in first and "2026-12-08" in first


def test_report_gives_the_outcome_and_reason() -> None:
    text = render_report(
        rec(outcome=NightOutcome.SKIPPED, reason="a session is running")
    )
    assert "skipped" in text
    assert "a session is running" in text


def test_report_merged_lists_slug_short_sha_and_tag() -> None:
    m = Merged("dark-mode", "9a2b4c6d8e0f1a3b5c7d", "feature/dark-mode/accepted")
    text = render_report(rec(merged=(m,)))
    assert "Merged" in text
    assert "dark-mode" in text
    assert "9a2b4c6" in text
    assert "9a2b4c6d8e0f1a3b5c7d" not in text
    assert "feature/dark-mode/accepted" in text


def test_report_merged_says_not_tagged_when_the_trunk_did_not_move() -> None:
    m = Merged("dark-mode", "9a2b4c6d8e0f", "")
    text = render_report(rec(merged=(m,), main_moved=False, main_reason="main moved"))
    assert "not tagged: the trunk not moved" in text


def test_report_fixed_lists_the_slugs() -> None:
    text = render_report(rec(fixed=("dark-mode", "reset")))
    assert "Fixed" in text
    assert "dark-mode" in text and "reset" in text


def test_report_says_why_the_trunk_did_not_move() -> None:
    text = render_report(
        rec(main_moved=False, main_reason="the trunk moved during the night")
    )
    assert "the trunk moved during the night" in text


def test_report_waiting_has_detail_and_the_queue_fix_command() -> None:
    w = Waiting("export-csv", "failed", ("gates failed", "tests: 2 failed"))
    text = render_report(rec(waiting=(w,)))
    assert "Waiting" in text
    assert "export-csv" in text
    assert "gates failed" in text and "tests: 2 failed" in text
    assert "bull queue fix export-csv" in text


def test_report_questions_are_written_as_given() -> None:
    q = Question("export-csv", "Where we are: night run\nRecommendation: 1.")
    text = render_report(rec(questions=(q,)))
    assert "Questions" in text
    assert "export-csv" in text
    assert "Where we are: night run\nRecommendation: 1." in text


def test_report_session_usage_limit() -> None:
    text = render_report(rec(session=SessionRun(SessionOutcome.USAGE_LIMIT, "d")))
    assert "stopped: usage limit" in text


def test_report_session_cut_off() -> None:
    text = render_report(rec(session=SessionRun(SessionOutcome.CUT_OFF, "d")))
    assert "cut off at the stop hour" in text


def test_report_kept_worktree_has_path_and_remove_advice() -> None:
    text = render_report(rec(worktree_kept=Path("/data/night/pomodoro-5e1a9c")))
    assert "/data/night/pomodoro-5e1a9c" in text
    assert "git worktree remove /data/night/pomodoro-5e1a9c" in text
    assert "once you have kept what you need" in text


def test_report_after_merge_result() -> None:
    text = render_report(
        rec(after_merge=AfterMerge(("make", "deploy"), 3, "deploy exploded"))
    )
    assert "make deploy" in text
    assert "3" in text
    assert "deploy exploded" in text


def test_report_leaves_out_empty_sections() -> None:
    text = render_report(rec())
    for word in ("Waiting", "Questions", "worktree remove"):
        assert word not in text


# coverage triage


def test_latest_returns_a_record_whose_stored_app_differs_with_the_app_asked_about(
    rig: Rig,
) -> None:
    app = rig.app()
    rig.write(app, record("2026-12-08", app="/somewhere/else/entirely"))
    latest = rig.reports.latest(app)
    assert latest is not None
    assert latest.app == app


@pytest.mark.parametrize(
    "text",
    ['{"format": 1}', '{"format": 1, "seen": 5}', '{"format": 1, "seen": null}', "[]"],
)
def test_a_seen_file_without_a_string_seen_is_a_format_error_naming_it(
    rig: Rig, text: str
) -> None:
    app = rig.app()
    rig.write(app, record())
    (rig.night(app) / "seen.json").write_text(text)
    with pytest.raises(FileFormatError, match="seen.json"):
        rig.reports.unseen_line(app)


def test_a_seen_file_that_is_not_json_is_a_format_error_naming_it(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record())
    (rig.night(app) / "seen.json").write_text("{oops")
    with pytest.raises(FileFormatError, match="seen.json"):
        rig.reports.unseen_line(app)


@pytest.mark.parametrize(
    "text",
    ["[]", '{"format": 1}', '{"format": 1, "apps": "a"}', '{"format": 1, "apps": [3]}'],
)
def test_a_night_list_that_is_not_a_night_list_is_a_format_error_in_the_summary(
    rig: Rig, text: str
) -> None:
    cfg = rig.base / "config"
    cfg.mkdir(exist_ok=True)
    (cfg / "night.json").write_text(text)
    with pytest.raises(FileFormatError, match="night.json"):
        rig.reports.machine_summary()


def test_report_waiting_detail_without_a_gate_prefix_is_printed_as_is() -> None:
    w = Waiting("export-csv", "failed", ("branch feature/export-csv/main is missing",))
    text = render_report(rec(waiting=(w,)))
    assert "branch feature/export-csv/main is missing" in text


# feature push-after-merge: the "Pushed" section and ", push failed"


def pushed(
    outcome: PushOutcome,
    remote: str | None = "origin",
    refs: tuple[str, ...] = (),
    detail: tuple[str, ...] = (),
) -> PushResult:
    return PushResult(outcome, remote, refs, detail)


def test_report_has_no_pushed_section_without_a_push() -> None:
    text = render_report(rec(push=None))
    assert "Pushed" not in text
    assert "bull queue push" not in text


def test_report_pushed_trunk_and_tags() -> None:
    push = pushed(
        PushOutcome.PUSHED,
        refs=("main", "feature/a/accepted", "feature/b/accepted"),
    )
    text = render_report(rec(push=push))
    assert "Pushed" in text
    assert "pushed main and 2 tags to origin" in text


def test_report_finds_the_trunk_as_the_ref_that_is_not_an_accepted_tag() -> None:
    push = pushed(PushOutcome.PUSHED, refs=("feature/a/accepted", "trunk"))
    text = render_report(rec(push=push))
    assert "pushed trunk and 1 tag to origin" in text


def test_report_pushed_trunk_only() -> None:
    text = render_report(rec(push=pushed(PushOutcome.PUSHED, refs=("main",))))
    assert "pushed main to origin" in text
    assert "tag" not in text


def test_report_pushed_tags_only() -> None:
    push = pushed(PushOutcome.PUSHED, refs=("feature/a/accepted", "feature/b/accepted"))
    text = render_report(rec(push=push))
    assert "pushed 2 tags to origin" in text


def test_report_up_to_date() -> None:
    text = render_report(rec(push=pushed(PushOutcome.UP_TO_DATE)))
    assert "Pushed" in text
    assert "origin already has the trunk and its tags" in text


def test_report_no_remote() -> None:
    text = render_report(rec(push=pushed(PushOutcome.NO_REMOTE, remote=None)))
    assert "not pushed: no remote" in text


def test_report_failed_push_has_the_details_and_says_to_run_queue_push() -> None:
    push = pushed(
        PushOutcome.FAILED,
        refs=("feature/a/accepted",),
        detail=("main (rejected: non-fast-forward)", "second problem"),
    )
    text = render_report(rec(push=push))
    assert (
        "push to origin failed: main (rejected: non-fast-forward); second problem; "
        "the merge and tags stay local, `bull queue push` retries"
    ) in text
    assert "once the cause is fixed" not in text
    assert text.count("bull queue push") == 1


def test_report_pushed_one_tag_is_singular() -> None:
    push = pushed(PushOutcome.PUSHED, refs=("feature/a/accepted",))
    assert "pushed 1 tag to origin" in render_report(rec(push=push))


def test_report_main_and_one_tag() -> None:
    push = pushed(PushOutcome.PUSHED, refs=("main", "feature/a/accepted"))
    assert "pushed main and 1 tag to origin" in render_report(rec(push=push))


def test_report_failed_push_without_a_remote_names_the_remote_generically() -> None:
    push = pushed(PushOutcome.FAILED, remote=None, detail=("boom",))
    text = render_report(rec(push=push))
    assert (
        "push to the remote failed: boom; "
        "the merge and tags stay local, `bull queue push` retries"
    ) in text


def test_report_pushed_and_up_to_date_do_not_tell_to_run_queue_push() -> None:
    for push in (
        pushed(PushOutcome.PUSHED, refs=("main",)),
        pushed(PushOutcome.UP_TO_DATE),
        pushed(PushOutcome.NO_REMOTE, remote=None),
    ):
        assert "once the cause is fixed" not in render_report(rec(push=push))


def test_unseen_line_says_push_failed(rig: Rig) -> None:
    app = rig.app()
    push = {"outcome": "failed", "remote": "origin", "refs": [], "detail": ["no"]}
    rig.write(app, record(merged=[merged("a")], push=push))
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting, push failed"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_puts_push_failed_after_trunk_not_moved(rig: Rig) -> None:
    app = rig.app()
    push = {"outcome": "failed", "remote": "origin", "refs": [], "detail": ["no"]}
    rig.write(app, record(main_moved=False, main_reason="moved", push=push))
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, trunk not moved, push failed"
        + TAIL.format(name="2026-12-08")
    )


@pytest.mark.parametrize("outcome", ["pushed", "up-to-date", "no-remote"])
def test_unseen_line_does_not_mention_a_push_that_did_not_fail(
    rig: Rig, outcome: str
) -> None:
    app = rig.app()
    push = {"outcome": outcome, "remote": "origin", "refs": ["main"], "detail": []}
    rig.write(app, record(push=push))
    assert rig.reports.unseen_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting"
        + TAIL.format(name="2026-12-08")
    )


def test_unseen_line_without_a_push_has_no_push_text(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record())
    line = rig.reports.unseen_line(app)
    assert line is not None and "push" not in line


def failed_push_json() -> dict[str, object]:
    return {"outcome": "failed", "remote": "origin", "refs": [], "detail": ["no"]}


def test_summary_line_says_push_failed_after_trunk_not_moved(rig: Rig) -> None:
    app = rig.app()
    rig.write(
        app, record(main_moved=False, main_reason="moved", push=failed_push_json())
    )
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, trunk not moved, push failed"
    )


def test_summary_line_says_push_failed_whether_seen_or_not(rig: Rig) -> None:
    app = rig.app()
    rig.write(app, record(merged=[merged("a")], push=failed_push_json()))
    expected = "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting, push failed"
    assert rig.reports.summary_line(app) == expected
    rig.reports.mark_seen(app)
    assert rig.reports.summary_line(app) == expected


@pytest.mark.parametrize("push", [None, "pushed", "up-to-date", "no-remote"])
def test_summary_line_has_no_push_text_unless_the_push_failed(
    rig: Rig, push: str | None
) -> None:
    app = rig.app()
    body = (
        None
        if push is None
        else {"outcome": push, "remote": "origin", "refs": ["main"], "detail": []}
    )
    rig.write(app, record(push=body))
    assert rig.reports.summary_line(app) == (
        "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting"
    )
