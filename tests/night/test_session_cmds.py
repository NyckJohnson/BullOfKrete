"""Tests for `bull.Modules.night.session_cmds` (`LiveNightSession`), feature night-run.

The session's commands run inside a night worktree: `BULL_NIGHT_RECORD` names the record they
load and save. Dependencies are the module mocks; the record and the backlog are real files in a
temporary folder.

Shapes chosen here: the trunk is `settings.get("base_branch")` (inside a night that is the night
branch); the work is committed and switched in `app.root`; whether the feature is active comes
from `StatusStore.load()`; the backlog item goes back to `accepted` through
`Backlog.set_state(slug, ItemState.ACCEPTED)`; the stop time is `BULL_NIGHT_STOP` (ISO).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.features.Contracts import ItemState
from bull.Modules.features.mocks import MockBacklog, sample_item
from bull.Modules.foundation.mocks import MockClock, sample_layout
from bull.Modules.mergequeue.Contracts import EntryResult, FixResult, Outcome, QueueRun
from bull.Modules.mergequeue.mocks import MockMergeQueue
from bull.Modules.night.Contracts import (
    Merged,
    NightError,
    NightOutcome,
    NightRecord,
    Question,
    Waiting,
)
from bull.Modules.night.record import read_record, write_record
from bull.Modules.night.session_cmds import LiveNightSession
from bull.Modules.status.Contracts import ActiveFeature, Track
from bull.Modules.status.mocks import MockStatusStore
from tests.night.rig import DiskFiles, RigGit, RigSettings

TRUNK = "night/2026-12-08"
SHA = "c3" * 20
BETA = ActiveFeature("beta", Track(2, ("outline-approved",)), ("night",), False)


class LoggedQueue(MockMergeQueue):
    """Logs its calls into the git mock's call list so the order of both can be checked."""

    def __init__(self, git: RigGit) -> None:
        super().__init__()
        self.git = git

    def fix(self, slug: str) -> FixResult:
        self.git.calls.append(("queue.fix", (slug,)))
        return super().fix(slug)

    def run(self, slug: str | None = None, tag: bool = True) -> QueueRun:
        self.git.calls.append(("queue.run", (slug, tag)))
        return super().run(slug, tag)


class Rig:
    def __init__(self, tmp: Path, **settings: object) -> None:
        self.tmp = tmp.resolve()
        self.root = self.tmp / "wt"
        self.root.mkdir()
        self.app = sample_layout(self.root)
        self.files = DiskFiles()
        self.clock = MockClock(datetime(2026, 12, 8, 3, 0, 0, tzinfo=UTC))
        self.settings = RigSettings(base_branch=TRUNK, **settings)
        self.store = MockStatusStore()
        self.store.status = replace(self.store.status, feature=None)
        self.git = RigGit()
        self.git.branches.add(TRUNK)
        self.queue = LoggedQueue(self.git)
        self.backlog = MockBacklog()
        self.record_path = self.tmp / "records" / "2026-12-08.json"
        self.env: dict[str, str] = {"BULL_NIGHT_RECORD": str(self.record_path)}
        self.save(self.record())
        self.session = self.make()

    def make(self) -> LiveNightSession:
        return LiveNightSession(
            self.app,
            self.env,
            self.files,
            self.clock,
            self.settings,
            self.store,
            self.queue,
            self.git,
            self.backlog,
        )

    def record(self, **over: object) -> NightRecord:
        base = NightRecord(
            name="2026-12-08",
            app=self.tmp / "app",
            started=datetime(2026, 12, 8, 1, 0, 0, tzinfo=UTC),
            finished=None,
            outcome=NightOutcome.RAN,
            reason="",
            night_branch=TRUNK,
            main_moved=False,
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

    def save(self, record: NightRecord) -> None:
        write_record(self.files, self.record_path.parent, record)

    def saved(self) -> NightRecord:
        return read_record(self.files, self.record_path)

    def commits(self) -> list[str]:
        return [str(a[1]) for n, a in self.git.calls if n == "commit_all"]

    def names(self) -> list[str]:
        return [n for n, _ in self.git.calls]

    def store_names(self) -> list[str]:
        return [n for n, _ in self.store.calls]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def run_of(*results: EntryResult) -> QueueRun:
    return QueueRun(tuple(results))


# --- outside a night -----------------------------------------------------------------------


@pytest.mark.parametrize("command", ["budget", "fix", "merge", "ask"])
def test_each_command_refuses_without_the_record_variable(
    rig: Rig, command: str
) -> None:
    rig.env.pop("BULL_NIGHT_RECORD")
    with pytest.raises(NightError, match="only the night run uses this"):
        if command == "budget":
            rig.make().budget()
        elif command == "fix":
            rig.make().fix("beta")
        elif command == "merge":
            rig.make().merge("beta")
        else:
            rig.make().ask("beta", "question")
    assert rig.queue.calls == []
    assert rig.git.calls == []


# --- budget --------------------------------------------------------------------------------


def test_budget_allows_a_fix_while_fixes_are_left(rig: Rig) -> None:
    rig.save(rig.record(fixes_used=2))
    assert rig.session.budget() is None


def test_budget_stops_at_the_fix_cap(rig: Rig) -> None:
    rig.save(rig.record(fixes_used=3))
    assert rig.session.budget() == "the fix cap (3) is reached"


def test_budget_names_the_configured_cap(tmp_path: Path) -> None:
    rig = Rig(tmp_path, night__max_fixes=1)
    rig.save(rig.record(fixes_used=1))
    assert rig.session.budget() == "the fix cap (1) is reached"


def test_budget_stops_when_fixes_exceed_the_cap(rig: Rig) -> None:
    rig.save(rig.record(fixes_used=7))
    assert rig.session.budget() == "the fix cap (3) is reached"


def stop_at(rig: Rig, hour: int, minute: int = 0) -> None:
    rig.env["BULL_NIGHT_STOP"] = datetime(
        2026, 12, 8, hour, minute, tzinfo=UTC
    ).isoformat()


def test_budget_stops_when_the_stop_time_is_past(rig: Rig) -> None:
    stop_at(rig, 2)
    assert rig.make().budget() == "the night's stop hour has come"


def test_budget_stops_at_exactly_the_stop_time(rig: Rig) -> None:
    stop_at(rig, 3)
    assert rig.make().budget() == "the night's stop hour has come"


def test_budget_allows_a_fix_before_the_stop_time(rig: Rig) -> None:
    stop_at(rig, 6)
    assert rig.make().budget() is None


def test_budget_without_a_stop_time_has_no_stop_even_late(rig: Rig) -> None:
    rig.clock.time = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)
    assert rig.make().budget() is None


def test_budget_does_not_change_the_record(rig: Rig) -> None:
    before = rig.saved()
    rig.session.budget()
    assert rig.saved() == before


# --- fix -----------------------------------------------------------------------------------


def test_fix_counts_one_fix_and_returns_the_queue_result(rig: Rig) -> None:
    rig.save(rig.record(fixes_used=1))
    result = rig.session.fix("alpha")
    assert result == rig.queue.fix_result
    assert rig.saved().fixes_used == 2
    assert ("fix", ("alpha",)) in rig.queue.calls


def test_fix_is_refused_with_the_budgets_reason(rig: Rig) -> None:
    rig.save(rig.record(fixes_used=3))
    with pytest.raises(NightError, match=r"the fix cap \(3\) is reached"):
        rig.session.fix("alpha")
    assert rig.queue.calls == []
    assert rig.saved().fixes_used == 3
    assert rig.git.calls == []


def test_fix_sets_the_active_feature_aside_and_commits_it_first(rig: Rig) -> None:
    rig.store.status = replace(rig.store.status, feature=BETA)
    rig.session.fix("alpha")
    assert rig.saved().set_aside == BETA
    assert rig.store.status.feature is None
    assert "set_aside_feature" in rig.store_names()
    assert rig.commits() == ["chore: night: set aside beta"]
    assert rig.names().index("commit_all") < rig.names().index("queue.fix")


def test_fix_with_no_active_feature_sets_nothing_aside(rig: Rig) -> None:
    rig.session.fix("alpha")
    assert rig.saved().set_aside is None
    assert rig.commits() == []
    assert ("fix", ("alpha",)) in rig.queue.calls


def test_fix_errors_from_the_queue_propagate(rig: Rig) -> None:
    rig.queue.errors["fix"] = NightError("no such feature")
    with pytest.raises(NightError, match="no such feature"):
        rig.session.fix("alpha")


# --- merge ---------------------------------------------------------------------------------


def merged(slug: str, sha: str = SHA) -> EntryResult:
    return EntryResult(slug, Outcome.MERGED, f"queue/2026-12-08/{slug}", sha, ())


def test_merge_runs_the_queue_for_the_slug_without_tagging(rig: Rig) -> None:
    rig.queue.queue_run = run_of(merged("alpha"))
    result = rig.session.merge("alpha")
    assert result == rig.queue.queue_run
    assert ("run", ("alpha", False)) in rig.queue.calls


def test_merge_records_merged_entries_with_their_tag_and_the_slug_as_fixed(
    rig: Rig,
) -> None:
    rig.queue.queue_run = run_of(merged("alpha"))
    rig.session.merge("alpha")
    saved = rig.saved()
    assert saved.merged == (Merged("alpha", SHA, "feature/alpha/accepted"),)
    assert saved.fixed == ("alpha",)
    assert saved.waiting == ()


def test_merge_keeps_what_the_record_already_holds(rig: Rig) -> None:
    rig.save(
        rig.record(
            merged=(Merged("zeta", "d4" * 20, "feature/zeta/accepted"),),
            fixed=("zeta",),
        )
    )
    rig.queue.queue_run = run_of(merged("alpha"))
    rig.session.merge("alpha")
    saved = rig.saved()
    assert [m.slug for m in saved.merged] == ["zeta", "alpha"]
    assert saved.fixed == ("zeta", "alpha")


def test_merge_puts_the_other_entries_in_waiting(rig: Rig) -> None:
    rig.queue.queue_run = run_of(
        merged("alpha"),
        EntryResult(
            "beta", Outcome.FAILED, "queue/2026-12-08/beta", None, ("test: x",)
        ),
        EntryResult("gamma", Outcome.HELD, None, None, ("waits for beta",)),
    )
    rig.session.merge("alpha")
    saved = rig.saved()
    assert [m.slug for m in saved.merged] == ["alpha"]
    assert saved.waiting == (
        Waiting("beta", "failed", ("test: x",)),
        Waiting("gamma", "held", ("waits for beta",)),
    )


def test_merge_restores_the_set_aside_feature_and_clears_it(rig: Rig) -> None:
    rig.save(rig.record(set_aside=BETA))
    rig.queue.queue_run = run_of(merged("alpha"))
    rig.session.merge("alpha")
    assert ("restore_feature", (BETA,)) in rig.store.calls
    assert rig.store.status.feature == BETA
    assert rig.commits() == ["chore: night: restore beta"]
    assert rig.saved().set_aside is None
    assert rig.names().index("queue.run") < rig.names().index("commit_all")


def test_merge_with_nothing_set_aside_restores_nothing(rig: Rig) -> None:
    rig.queue.queue_run = run_of(merged("alpha"))
    rig.session.merge("alpha")
    assert "restore_feature" not in rig.store_names()
    assert rig.commits() == []


# --- ask -----------------------------------------------------------------------------------

QUESTION = "Where we are: fixing beta.\nWhat happened: it needs a contract change."


def on_feature_branch(rig: Rig, slug: str = "beta") -> None:
    branch = f"feature/{slug}/main"
    rig.git.branches.add(branch)
    rig.git.branch = branch


def test_ask_commits_uncommitted_work_then_switches_to_the_trunk(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.git.clean_paths[rig.root] = False
    rig.session.ask("beta", QUESTION)
    commits = rig.commits()
    assert commits[0] == "wip(night): beta waits for a decision"
    assert commits[-1] == "chore: night: beta waits for a decision"
    assert (rig.root, TRUNK) in [a for n, a in rig.git.calls if n == "switch"]
    names = rig.names()
    assert names.index("commit_all") < names.index("switch")
    assert rig.git.branch == TRUNK


def test_ask_makes_no_wip_commit_when_the_branch_is_clean(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.session.ask("beta", QUESTION)
    assert "wip(night): beta waits for a decision" not in rig.commits()
    assert rig.commits() == ["chore: night: beta waits for a decision"]


def test_ask_ends_the_feature_active_on_the_trunk_and_requeues_it(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.store.status = replace(rig.store.status, feature=BETA)
    rig.backlog.backlog.append(
        replace(sample_item("beta", "Beta"), state=ItemState.ACTIVE)
    )
    rig.session.ask("beta", QUESTION)
    assert "end_feature" in rig.store_names()
    assert rig.store.status.feature is None
    assert ("set_state", ("beta", ItemState.ACCEPTED, None)) in rig.backlog.calls


def test_ask_does_not_requeue_when_that_feature_is_not_active(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.session.ask("beta", QUESTION)
    assert not [c for c in rig.backlog.calls if c[0] == "set_state"]


def test_ask_does_not_end_a_feature_when_that_feature_is_not_active(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.session.ask("beta", QUESTION)
    assert "end_feature" not in rig.store_names()


def test_ask_restores_the_set_aside_feature(rig: Rig) -> None:
    on_feature_branch(rig, "alpha")
    other = ActiveFeature("gamma", Track(4, ()), ())
    rig.save(rig.record(set_aside=other))
    rig.session.ask("alpha", QUESTION)
    assert ("restore_feature", (other,)) in rig.store.calls
    assert rig.store.status.feature == other
    assert rig.saved().set_aside is None


def test_ask_records_the_question_and_the_waiting_entry(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.session.ask("beta", QUESTION)
    saved = rig.saved()
    assert saved.questions == (Question("beta", QUESTION),)
    assert [(w.slug, w.outcome) for w in saved.waiting] == [("beta", "asks")]


def test_ask_keeps_earlier_questions(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.save(rig.record(questions=(Question("alpha", "first"),)))
    rig.session.ask("beta", QUESTION)
    assert [q.slug for q in rig.saved().questions] == ["alpha", "beta"]


def test_ask_leaves_the_branch_in_the_queue(rig: Rig) -> None:
    on_feature_branch(rig)
    rig.session.ask("beta", QUESTION)
    assert rig.queue.calls == []


# --- coverage triage: defensive cases ------------------------------------------------------


@pytest.fixture
def new_york_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield  # type: ignore[misc]
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("bad", ["tomorrow", "6", "2026-13-45T99:00:00"])
def test_budget_with_a_stop_time_that_is_not_iso_is_an_error(
    rig: Rig, bad: str
) -> None:
    rig.env["BULL_NIGHT_STOP"] = bad
    with pytest.raises(NightError):
        rig.make().budget()


@pytest.mark.usefixtures("new_york_clock")
def test_budget_reads_a_stop_time_without_a_timezone_as_local_time(rig: Rig) -> None:
    # the clock says 03:00 UTC = 22:00 the evening before in New York
    rig.env["BULL_NIGHT_STOP"] = "2026-12-07T23:00:00"
    assert rig.make().budget() is None
    rig.env["BULL_NIGHT_STOP"] = "2026-12-07T21:00:00"
    assert rig.make().budget() == "the night's stop hour has come"


@pytest.mark.parametrize("bad", ["three", ("3",)])
def test_budget_with_a_wrong_typed_max_fixes_is_an_error(
    tmp_path: Path, bad: object
) -> None:
    rig = Rig(tmp_path)
    rig.settings.values["night.max_fixes"] = bad
    with pytest.raises(NightError):
        rig.session.budget()


def test_ask_with_a_wrong_typed_base_branch_is_an_error_and_changes_nothing(
    rig: Rig,
) -> None:
    rig.settings.values["base_branch"] = 7
    with pytest.raises(NightError):
        rig.session.ask("beta", "a question")
    assert rig.saved().questions == ()


def test_a_missing_record_file_is_a_format_error(rig: Rig) -> None:
    from bull.Modules.foundation.Contracts import FileFormatError

    rig.record_path.unlink()
    with pytest.raises(FileFormatError):
        rig.session.budget()
