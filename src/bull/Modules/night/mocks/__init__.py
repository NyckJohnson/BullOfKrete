"""Mocks of the night contract, for tests and previews."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    Outcome,
    QueueRun,
)
from bull.Modules.night.Contracts import (
    HeadlessLauncher,
    Merged,
    Night,
    NightOutcome,
    NightRecord,
    NightReports,
    NightSession,
    Question,
    SessionOutcome,
    SessionRun,
    Waiting,
)

SAMPLE_APP = Path("/Users/sam/apps/pomodoro")
SAMPLE_WORKTREE = Path("/Users/sam/.local/share/bull/night/pomodoro-5e1a9c")
SAMPLE_SHA = "c4e1a7f9b2d83e6a0f5c9d1b7e4a2f8c6d3b0e91"
SAMPLE_LINE = (
    "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
    " — `.bull/run/night/2026-12-08.md`; `bull night seen` when read"
)


def sample_record(app: Path = SAMPLE_APP) -> NightRecord:
    """A night that merged two features (one after a fix) and left one asking."""
    return NightRecord(
        name="2026-12-08",
        app=app,
        started=datetime(2026, 12, 8, 9, 0, 4, tzinfo=UTC),
        finished=datetime(2026, 12, 8, 11, 42, 37, tzinfo=UTC),
        outcome=NightOutcome.RAN,
        reason="",
        night_branch="night/2026-12-08",
        main_moved=True,
        main_reason="",
        merged=(
            Merged("reset-button", SAMPLE_SHA, "feature/reset-button/accepted"),
            Merged(
                "dark-mode",
                "9a2b4c6d8e0f1a3b5c7d9e1f2a4b6c8d0e2f4a61",
                "feature/dark-mode/accepted",
            ),
        ),
        fixed=("dark-mode",),
        fixes_used=2,
        waiting=(
            Waiting(
                "export-csv",
                "asks",
                ("the fix changes the Exporter contract",),
            ),
        ),
        questions=(
            Question(
                "export-csv",
                "Where we are: the night run, fixing export-csv's failed merge.\n"
                "What happened: the fix needs `Exporter.write` to take a delimiter.\n"
                "Options: 1. approve the contract change; 2. drop the option.\n"
                "Recommendation: 1.",
            ),
        ),
        session=SessionRun(SessionOutcome.FINISHED, "2 branches tried"),
        worktree_kept=None,
        after_merge=None,
        set_aside=None,
    )


class MockHeadlessLauncher(HeadlessLauncher):
    """A session that finishes; set `result` or an error per method."""

    def __init__(self) -> None:
        self.result = SessionRun(SessionOutcome.FINISHED, "1 branch fixed and merged")
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def prepare(self, app: Path, worktree: Path) -> None:
        self._record("prepare", app, worktree)

    def run(
        self, worktree: Path, command: str, env: Mapping[str, str], timeout: float
    ) -> SessionRun:
        self._record("run", worktree, command, dict(env), timeout)
        return self.result


class MockNightReports(NightReports):
    """One app with an unseen record; each answer (or error) can be set.

    `mark_seen` clears `line` and drops that app's `summary` entry; `summary_line`
    keeps answering `brief` (the unseen line without its tail) while there is a record.
    """

    def __init__(self) -> None:
        self.record: NightRecord | None = sample_record()
        self.line: str | None = SAMPLE_LINE
        self.brief: str = SAMPLE_LINE.split(" — ")[0]
        self.summary: list[str] = [
            f"pomodoro: {SAMPLE_LINE}",
            (
                "recipes: Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, missed"
                " — `.bull/run/night/2026-12-08.md`; `bull night seen` when read"
            ),
        ]
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def latest(self, app: Path) -> NightRecord | None:
        self._record("latest", app)
        return self.record

    def unseen_line(self, app: Path) -> str | None:
        self._record("unseen_line", app)
        return self.line

    def summary_line(self, app: Path) -> str | None:
        self._record("summary_line", app)
        # Seen or not: only a missing record makes it None.
        return None if self.record is None else self.brief

    def mark_seen(self, app: Path) -> str | None:
        self._record("mark_seen", app)
        if self.record is None:
            return None
        # Marking seen clears this app's unseen line and its summary entry.
        self.line = None
        prefix = f"{app.name}:"
        self.summary = [entry for entry in self.summary if not entry.startswith(prefix)]
        return self.record.name

    def machine_summary(self) -> list[str]:
        self._record("machine_summary")
        return list(self.summary)


class MockNight(Night):
    """Returns one sample record per app given (or `records` when set)."""

    def __init__(self) -> None:
        self.records: list[NightRecord] | None = None
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def run(
        self, apps: Sequence[Path] | None = None, scheduled: bool = False
    ) -> list[NightRecord]:
        self.calls.append(("run", (None if apps is None else tuple(apps), scheduled)))
        if "run" in self.errors:
            raise self.errors["run"]
        if self.records is not None:
            return list(self.records)
        return [sample_record(app) for app in (apps or [SAMPLE_APP])]


class MockNightSession(NightSession):
    """A night with fixes left; each answer (or error) can be set."""

    def __init__(self) -> None:
        self.stop: str | None = None
        self.fix_result = FixResult("dark-mode", "feature/dark-mode/main", ())
        self.merge_run = QueueRun(
            (
                EntryResult(
                    "dark-mode",
                    Outcome.MERGED,
                    "queue/2026-12-08/dark-mode",
                    SAMPLE_SHA,
                    (),
                ),
            )
        )
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def budget(self) -> str | None:
        self._record("budget")
        return self.stop

    def fix(self, slug: str) -> FixResult:
        self._record("fix", slug)
        return self.fix_result

    def merge(self, slug: str) -> QueueRun:
        self._record("merge", slug)
        return self.merge_run

    def ask(self, slug: str, text: str) -> None:
        self._record("ask", slug, text)
