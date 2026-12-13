"""The night run: each opted-in app's queue run in a fresh worktree (feature night-run).

`LiveNight.run` follows the memo's steps 1-12 for each app, one after another. The worktree steps
(5, 6 and 11) live in worktree.py. A `BullError` inside one app ends that app's night as SKIPPED
with its message, keeping what the night did so far; the next app still runs. The queue lock is
always released and the worktree always removed or kept, whatever happens.
"""

from __future__ import annotations

import json
import shlex
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from bull.Modules.features.Contracts import ItemState
from bull.Modules.foundation.Contracts import (
    BullError,
    Clock,
    FileFormatError,
    Files,
    Layouts,
    Runner,
)
from bull.Modules.gitrepo.Contracts import Git, GitError
from bull.Modules.mergequeue.Contracts import PushResult, QueueLock, TrunkPusher
from bull.Modules.night.Contracts import (
    AfterMerge,
    HeadlessLauncher,
    Merged,
    Night,
    NightError,
    NightOutcome,
    NightRecord,
    NightReports,
    Question,
    SessionRun,
    Waiting,
)
from bull.Modules.night.record import read_record, record_name, write_record
from bull.Modules.night.worktree import (
    LEFTOVER_REASON,
    add_worktree,
    clear_leftover,
    close_worktree,
    leave_open_fix,
    open_fix,
    start_night_branch,
    worktree_path,
)
from bull.Modules.notify.Contracts import Notice, NoticeKind, Outbox
from bull.Modules.settings.Contracts import Settings
from bull.Modules.stacks.Contracts import StackOps
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    SessionStore,
    StatusStore,
)
from bull.Modules.usage.Contracts import Usage, UsageVerdict

_ACCEPTED = "app-accepted"
_SESSION_COMMAND = "/bull:night"
_BY_HAND_TIMEOUT = 5 * 3600.0
_AFTER_MERGE_LINES = 20
_NEEDS_FIX = ("failed", "conflict")
_MERGED = "merged"
_CUT_OFF = "the night session ended mid-fix"


@dataclass
class _Draft:
    """The night record of one app while its night runs."""

    name: str
    app: Path
    started: datetime
    outcome: NightOutcome = NightOutcome.RAN
    reason: str = ""
    night_branch: str | None = None
    main_moved: bool = False
    main_reason: str = ""
    merged: list[Merged] = field(default_factory=list)
    fixed: tuple[str, ...] = ()
    fixes_used: int = 0
    waiting: list[Waiting] = field(default_factory=list)
    questions: tuple[Question, ...] = ()
    session: SessionRun | None = None
    worktree_kept: Path | None = None
    after_merge: AfterMerge | None = None
    set_aside: ActiveFeature | None = None
    push: PushResult | None = None

    def skip(self, reason: str) -> None:
        self.outcome = NightOutcome.SKIPPED
        self.reason = reason

    def note(self, text: str) -> None:
        """Add a note for the report; a RAN record's reason holds its notes."""
        self.reason = text if not self.reason else f"{self.reason}; {text}"

    def record(self, finished: datetime | None) -> NightRecord:
        return NightRecord(
            name=self.name,
            app=self.app,
            started=self.started,
            finished=finished,
            outcome=self.outcome,
            reason=self.reason,
            night_branch=self.night_branch,
            main_moved=self.main_moved,
            main_reason=self.main_reason,
            merged=tuple(self.merged),
            fixed=self.fixed,
            fixes_used=self.fixes_used,
            waiting=tuple(self.waiting),
            questions=self.questions,
            session=self.session,
            worktree_kept=self.worktree_kept,
            after_merge=self.after_merge,
            set_aside=self.set_aside,
            push=self.push,
        )

    def absorb(self, written: NightRecord) -> None:
        """Take what the session's `night` commands wrote to the record."""
        self.merged = list(written.merged)
        self.fixed = written.fixed
        self.fixes_used = written.fixes_used
        self.waiting = list(written.waiting)
        self.questions = written.questions
        self.set_aside = written.set_aside

    def mark_cut_off(self, slug: str) -> None:
        """`slug` waits with the detail that the night session ended mid-fix (first, once)."""
        at = next((i for i, w in enumerate(self.waiting) if w.slug == slug), None)
        if at is None:
            if any(m.slug == slug for m in self.merged):
                return
            self.waiting.append(Waiting(slug, "failed", (_CUT_OFF,)))
            return
        old = self.waiting[at]
        rest = tuple(x for x in old.detail if x != _CUT_OFF)
        self.waiting[at] = Waiting(slug, old.outcome, (_CUT_OFF, *rest))

    def add_results(self, results: list[_Result]) -> None:
        """Queue-run results: merged ones to `merged`, the others replace or join `waiting`."""
        for r in results:
            at = next((i for i, w in enumerate(self.waiting) if w.slug == r.slug), None)
            if r.outcome == _MERGED:
                if at is not None:
                    del self.waiting[at]
                if all(m.slug != r.slug for m in self.merged):
                    self.merged.append(
                        Merged(r.slug, r.sha or "", f"feature/{r.slug}/accepted")
                    )
                continue
            entry = Waiting(r.slug, r.outcome, r.detail)
            if at is None:
                self.waiting.append(entry)
            else:
                self.waiting[at] = entry


@dataclass(frozen=True)
class _Result:
    slug: str
    outcome: str
    sha: str | None
    detail: tuple[str, ...]


@dataclass(frozen=True)
class _Config:
    trunk: str
    hour: int
    stop_at: int
    max_fixes: int
    after_merge: str


class LiveNight(Night):
    """Runs the night for each app, one after another, and writes its record."""

    def __init__(
        self,
        layouts: Layouts,
        git: Git,
        files: Files,
        runner: Runner,
        clock: Clock,
        settings_for: Callable[[Path], Settings],
        usage_for: Callable[[Path], Usage],
        store_for: Callable[[Path], StatusStore],
        session_for: Callable[[Path], SessionStore],
        stacks_for: Callable[[Path], StackOps],
        lock: QueueLock,
        launcher: HeadlessLauncher,
        reports: NightReports,
        bull_argv: Sequence[str],
        pusher_for: Callable[[Path], TrunkPusher] | None = None,
        outbox: Outbox | None = None,
    ) -> None:
        self._layouts = layouts
        self._git = git
        self._files = files
        self._runner = runner
        self._clock = clock
        self._settings_for = settings_for
        self._usage_for = usage_for
        self._store_for = store_for
        self._session_for = session_for
        self._stacks_for = stacks_for
        self._lock = lock
        self._launcher = launcher
        self._reports = reports
        self._bull_argv = tuple(bull_argv)
        self._pusher_for = pusher_for
        self._outbox = outbox

    def run(
        self, apps: Sequence[Path] | None = None, scheduled: bool = False
    ) -> list[NightRecord]:
        """Run the night for `apps` (else the night list); one record each, in run order.

        Apps whose `night.after_merge` is set run last. Raises `FileFormatError` when the night
        list doesn't parse; every other `BullError` ends only its app's night.
        """
        listed = self._night_list()
        chosen = [Path(a).resolve() for a in apps] if apps is not None else listed
        ordered = sorted(chosen, key=self._runs_last)
        return [self._run_app(app, scheduled) for app in ordered]

    # the apps

    def _night_list(self) -> list[Path]:
        path = self._layouts.user_config_dir() / "night.json"
        data = self._files.read_json(path)
        if data is None:
            return []
        apps = data.get("apps") if isinstance(data, dict) else None
        if not isinstance(apps, list) or not all(isinstance(a, str) for a in apps):
            raise FileFormatError(
                f"{path} is not a night list", "fix or delete the file"
            )
        return [Path(a) for a in apps]

    def _runs_last(self, app: Path) -> bool:
        # A settings problem here only affects the order: the app's own night reports it.
        try:
            return bool(_after_merge_line(self._settings_for(app)))
        except BullError:
            return False

    def _run_app(self, app: Path, scheduled: bool) -> NightRecord:
        started = self._clock.now()
        day = started.astimezone().date()
        folder = self._layouts.at(app).run_dir / "night"
        exists = app.is_dir()
        name = record_name(folder, day) if exists else day.isoformat()
        draft = _Draft(name=name, app=app, started=started)
        try:
            self._night(draft, folder, day, scheduled)
        except BullError as e:
            draft.skip(e.message)
        record = draft.record(self._clock.now())
        if exists:  # a missing folder is never created
            write_record(self._files, folder, record)
            self._notify(app)  # a notice follows a written record only
        return record

    def _notify(self, app: Path) -> None:
        """Add the app's night notice to the outbox (feature phone-notifications).

        No outbox means nothing is added. A `BullError` or `OSError` from the summary line or
        from adding is one line on stderr; the night's outcome, record and exit code stay as
        they are.
        """
        if self._outbox is None:
            return
        try:
            reason = self._reports.summary_line(app) or "night run finished"
            self._outbox.add(
                Notice(
                    app=app,
                    kind=NoticeKind.NIGHT,
                    reason=reason,
                    detail="",
                    time=self._clock.now(),
                )
            )
        except BullError as e:
            print(f"bull: {app}: night notice not added: {e.message}", file=sys.stderr)
        except OSError as e:
            print(f"bull: {app}: night notice not added: {e}", file=sys.stderr)

    def _night(
        self,
        d: _Draft,
        folder: Path,
        day: date,
        scheduled: bool,
    ) -> None:
        app = d.app
        if not app.is_dir():
            d.skip(f"{app} does not exist")
            return
        problem = self._app_problem(app)  # step 1 comes before the settings are read
        if problem is not None:
            d.skip(problem)
            return
        config = self._config(app)
        if scheduled:
            now = self._clock.now().astimezone()
            if not _in_window(now, config.hour, config.stop_at):
                d.outcome = NightOutcome.MISSED
                d.reason = (
                    f"started at {now:%H:%M}, after the night's stop at "
                    f"{config.stop_at:02d}:00"
                )
                return
        sampled = self._usage_ok(d)
        if sampled is None:
            return
        if not self._queued(app, config.trunk):
            d.outcome = NightOutcome.NOTHING
            return
        token = self._lock.acquire(app, "night")
        try:
            self._in_worktree(d, folder, day, scheduled, config, sampled, token)
        finally:
            self._lock.release(app, token)

    def _config(self, app: Path) -> _Config:
        settings = self._settings_for(app)
        return _Config(
            trunk=_text(settings, "base_branch"),
            hour=_int(settings, "night.hour"),
            stop_at=_int(settings, "night.stop_at"),
            max_fixes=_int(settings, "night.max_fixes"),
            after_merge=_after_merge_line(settings),
        )

    def _app_problem(self, app: Path) -> str | None:
        """Step 1: why the app cannot have a night, or None."""
        if not self._layouts.at(app).status_file.is_file():
            return f"{app} is not a bull app (no .bull/status.json)"
        status = self._store_for(app).load()
        if _ACCEPTED not in status.app.checkpoints:
            return f"the app is not accepted yet (no {_ACCEPTED})"
        if status.adoption is not None:
            return "an adoption is active"
        return None

    def _usage_ok(self, d: _Draft) -> bool | None:
        """Step 2: None when usage says PAUSE (the app skipped); else whether a sample exists.

        Only this app's own sample is checked, with its own thresholds; nothing is written.
        """
        check = self._usage_for(d.app).check()
        if check.verdict is UsageVerdict.PAUSE:
            d.skip(f"usage {check.reason}")
            return None
        return check.verdict is not UsageVerdict.UNKNOWN

    def _queued(self, app: Path, trunk: str) -> bool:
        """Step 3: whether a backlog item on the trunk is accepted and not tagged yet."""
        text = self._git.show_file(app, trunk, ".bull/backlog.json")
        if text is None:
            return False
        where = f"{trunk}:.bull/backlog.json"
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError as e:
            raise FileFormatError(f"{where}: invalid JSON: {e.msg}") from e
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise FileFormatError(f"{where} is not a backlog")
        tagged = set(self._git.tags(app, "feature/*/accepted"))
        for item in items:
            if not isinstance(item, dict):
                raise FileFormatError(f"{where} is not a backlog")
            slug = item.get("slug")
            if (
                item.get("state") == "accepted"
                and isinstance(slug, str)
                and f"feature/{slug}/accepted" not in tagged
            ):
                return True
        return False

    # inside the lock

    def _in_worktree(
        self,
        d: _Draft,
        folder: Path,
        day: date,
        scheduled: bool,
        config: _Config,
        sampled: bool,
        token: str,
    ) -> None:
        app = d.app
        path = worktree_path(self._layouts, app)
        if not clear_leftover(self._git, app, path):
            d.skip(LEFTOVER_REASON)
            d.worktree_kept = path
            return
        add_worktree(self._git, app, path, config.trunk)
        try:
            try:
                d.night_branch = start_night_branch(self._git, path, config.trunk, day)
                if not self._prepare(d, path):
                    return
                env = {
                    "BULL_BASE_BRANCH": d.night_branch,
                    "BULL_NIGHT_RECORD": str(folder / f"{d.name}.json"),
                    "BULL_QUEUE_LOCK": token,
                }
                if scheduled:
                    env["BULL_NIGHT_STOP"] = _stop_time(
                        self._clock.now().astimezone(), config.stop_at
                    ).isoformat()
                self._merge(d, folder, path, env, scheduled, config, sampled)
            except BullError as e:
                d.skip(e.message)
        finally:
            self._close(d, path)

    def _close(self, d: _Draft, path: Path) -> None:
        """Step 11, never hiding an earlier reason.

        A failing removal keeps the worktree and is noted. Any other error while closing keeps
        it too and skips the app, its message added after any earlier reason.
        """
        try:
            d.worktree_kept, failure = close_worktree(self._git, d.app, path)
        except BullError as e:
            d.worktree_kept = path
            d.outcome = NightOutcome.SKIPPED
            d.note(e.message)
            return
        if failure is not None:
            d.note(f"removing the night worktree failed, so it was kept: {failure}")

    def _prepare(self, d: _Draft, path: Path) -> bool:
        """Step 6's checkout preparation; False (the app skipped) when an item failed."""
        self._launcher.prepare(d.app, path)
        layout = self._layouts.at(path)
        parts: list[str | None] = [
            p.stem for p in sorted(layout.parts_dir.glob("*.toml"))
        ]
        stacks = self._stacks_for(d.app)
        for part in parts or [None]:
            for item in stacks.prepare_checkout(layout, part):
                if not item.ok:
                    reason = f"preparing the checkout failed: {item.item}"
                    d.skip(f"{reason}: {item.fix}" if item.fix else reason)
                    return False
        return True

    def _merge(
        self,
        d: _Draft,
        folder: Path,
        path: Path,
        env: Mapping[str, str],
        scheduled: bool,
        config: _Config,
        sampled: bool,
    ) -> None:
        """Steps 7-10: the queue run, the session, moving the trunk (and its push), after_merge."""
        write_record(self._files, folder, d.record(None))
        d.add_results(self._queue_run(path, env))
        self._session(d, folder, path, env, scheduled, config, sampled)
        self._move_trunk(d, config.trunk)
        if d.main_moved:
            d.push = self._push(d.app)
        if d.main_moved and config.after_merge:
            d.after_merge = self._after_merge(config.after_merge, path)

    def _queue_run(self, path: Path, env: Mapping[str, str]) -> list[_Result]:
        """`bull queue run --no-tag --json` in the worktree; its results, whatever its exit code.

        Raises `NightError` when its output is not the run's JSON.
        """
        argv = (*self._bull_argv, "queue", "run", "--no-tag", "--json")
        res = self._runner.run(argv, path, env=env)
        try:
            data: object = json.loads(res.stdout)
        except json.JSONDecodeError as e:
            raise _unreadable_queue_run(res.returncode, res.stderr, "no JSON") from e
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise _unreadable_queue_run(res.returncode, res.stderr, "no results list")
        try:
            return [_result(item) for item in results]
        except _BadResult as e:
            raise _unreadable_queue_run(res.returncode, res.stderr, str(e)) from e

    def _session(
        self,
        d: _Draft,
        folder: Path,
        path: Path,
        env: Mapping[str, str],
        scheduled: bool,
        config: _Config,
        sampled: bool,
    ) -> None:
        """Step 8: the headless session, when a branch failed and the night allows one."""
        if not any(w.outcome in _NEEDS_FIX for w in d.waiting):
            return
        now = self._clock.now().astimezone()
        if not sampled:
            d.note("no usage sample: no fixes tried")
            return
        if d.fixes_used >= config.max_fixes:
            d.note("fix cap reached")
            return
        if scheduled and not _in_window(now, config.hour, config.stop_at):
            d.note("the night's stop hour had come: no fixes tried")
            return
        timeout = _timeout(now, config.stop_at) if scheduled else _BY_HAND_TIMEOUT
        record_path = folder / f"{d.name}.json"
        write_record(self._files, folder, d.record(None))
        merged_before = {m.slug for m in d.merged}
        d.session = self._launcher.run(path, _SESSION_COMMAND, env, timeout)
        try:
            written = read_record(self._files, record_path)
        except BullError as e:
            d.note(f"the session left its night record unreadable: {e.message}")
            assert d.night_branch is not None  # set in step 6, before any session
            if self._fix_left_open(path, d.night_branch):
                d.main_reason = f"{_CUT_OFF} and its record can't be read"
            return
        d.absorb(written)
        assert d.night_branch is not None  # set in step 6, before any session
        cut_off = self._close_open_fix(d, path, d.night_branch)
        if {m.slug for m in d.merged} - merged_before and d.waiting:
            d.add_results(self._queue_run(path, env))
        if cut_off is not None:
            d.mark_cut_off(cut_off)

    def _close_open_fix(self, d: _Draft, path: Path, night: str) -> str | None:
        """Step 8: close a fix the session left open, the way `night ask` does; its slug.

        Runs before the queue rerun, which needs the night branch checked out and clean. Work
        left on the feature branch is committed, the worktree switched to the night branch, the
        feature ended when active there (its backlog item back to `accepted`), the set-aside
        feature restored and the result committed. Everything happens in the worktree: its own
        status and backlog, never the app folder's. Returns None when no fix was open, or when
        an open one names no feature (the set-aside feature is still put back). Raises a
        `BullError` (the app's night ends before the trunk moves) when any of it fails.
        """
        store = self._store_for(path)
        active = store.load().feature
        aside = d.set_aside
        is_open, slug = open_fix(
            self._git,
            path,
            night,
            active.slug if active is not None else None,
            aside.slug if aside is not None else None,
        )
        if not is_open:
            return None
        leave_open_fix(self._git, path, night, slug)
        active = store.load().feature
        if slug is not None and active is not None and active.slug == slug:
            store.end_feature()
            self._requeue(self._layouts.at(path).backlog_file, slug)
        if aside is not None:
            store.restore_feature(aside)
            d.set_aside = None
        if slug is not None:
            message = f"chore: night: {slug} cut off mid-fix"
        elif aside is not None:
            message = f"chore: night: restore {aside.slug}"
        else:
            return None
        self._git.commit_all(path, message)
        if slug is not None:
            d.mark_cut_off(slug)
        return slug

    def _fix_left_open(self, path: Path, night: str) -> bool:
        """Step 8, unreadable record: whether the worktree still shows an open fix.

        Without the record the set-aside feature is unknown, so the worktree alone decides: off
        the night branch, or a feature active in its own store. Such a fix is left as it is and
        the trunk stays (see `_move_trunk`). Raises `GitError` when git fails.
        """
        if self._git.current_branch(path) != night:
            return True
        return self._store_for(path).load().feature is not None

    def _requeue(self, backlog: Path, slug: str) -> None:
        """Put `slug`'s backlog item back to `accepted` in the worktree's backlog file.

        The runner has no `Backlog` of its own (see its construction), so it edits the item's
        `state` in place and keeps every other field. A file that isn't a backlog raises
        `FileFormatError` naming it; a missing file or item is left as it is.
        """
        data = self._files.read_json(backlog)
        if data is None:
            return
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise FileFormatError(
                f"{backlog} is not a backlog", "fix or delete the file"
            )
        for item in items:
            if item.get("slug") == slug:
                item["state"] = ItemState.ACCEPTED.value
        self._files.write_json(backlog, data)

    def _move_trunk(self, d: _Draft, trunk: str) -> None:
        """Step 9: fast-forward the trunk to the night branch and tag, when that is safe."""
        if d.main_reason:
            return  # step 8 kept the trunk: a fix left open with an unreadable record
        night = d.night_branch
        if night is None:
            return  # coverage-exempt: type guard; the caller runs only after the branch exists
        app = d.app
        night_head = self._git.head(app, night)
        if night_head is None or night_head == self._git.head(app, trunk):
            return
        why = self._why_not_move(app, trunk, night)
        if why is not None:
            d.main_reason = (
                f"{why}; finish with `bull queue run` on {trunk} "
                "(it tests and merges them again)"
            )
            return
        self._git.fast_forward(app, trunk, night)
        d.main_moved = True
        for m in d.merged:
            try:
                self._git.tag(app, m.tag, m.sha)
            except GitError as e:
                d.note(f"tagging {m.tag} failed: {e.message}")

    def _push(self, app: Path) -> PushResult | None:
        """Step 9's push (feature push-after-merge): the moved trunk and its tags, when enabled.

        None when no pusher is wired or `push.enabled` is false. The pusher never raises; a
        FAILED result is only recorded and leaves the night's outcome as it is.
        """
        if self._pusher_for is None:
            return None
        pusher = self._pusher_for(app)
        if not pusher.enabled():
            return None
        return pusher.push(app)

    def _why_not_move(self, app: Path, trunk: str, night: str) -> str | None:
        if not self._git.is_ancestor(app, trunk, night):
            return f"{trunk} moved during the night"
        for w in self._git.worktrees(app):
            if w.branch != trunk:
                continue
            if not self._git.is_clean(w.path):
                return f"{trunk} is checked out with uncommitted changes in {w.path}"
            here = w.path == app or w.path.resolve() == app.resolve()
            if here and self._session_for(app).load().activity is Activity.WORKING:
                return "a session is working in the app folder"
        return None

    def _after_merge(self, line: str, path: Path) -> AfterMerge:
        """Step 10: run `night.after_merge` in the worktree, without a shell.

        A line that doesn't split, or a command that cannot start, is recorded as exit code -1
        with the reason as its output (the trunk has already moved, so the night still ran).
        """
        try:
            argv = tuple(shlex.split(line))
        except ValueError as e:
            return AfterMerge((line,), -1, f"night.after_merge does not split: {e}")
        if not argv:
            return AfterMerge((), -1, "night.after_merge is empty")
        try:
            res = self._runner.run(argv, path)
        except BullError as e:
            return AfterMerge(argv, -1, e.message)
        lines = [*res.stdout.splitlines(), *res.stderr.splitlines()]
        return AfterMerge(argv, res.returncode, "\n".join(lines[-_AFTER_MERGE_LINES:]))


def _in_window(now: datetime, hour: int, stop_at: int) -> bool:
    """Whether `now` (local) is from `hour` to before `stop_at`, wrapping past midnight."""
    if hour < stop_at:
        return hour <= now.hour < stop_at
    return now.hour >= hour or now.hour < stop_at


def _stop_time(now: datetime, stop_at: int) -> datetime:
    """The next stop hour from `now` (local): what a scheduled session's `budget` stops at."""
    stop = now.replace(hour=stop_at, minute=0, second=0, microsecond=0)
    if stop <= now:
        stop += timedelta(days=1)
    return stop


def _timeout(now: datetime, stop_at: int) -> float:
    """Seconds from `now` (local) to one hour after the next stop hour."""
    end = now.replace(hour=(stop_at + 1) % 24, minute=0, second=0, microsecond=0)
    if end <= now:
        end += timedelta(days=1)
    return (end - now).total_seconds()


def _int(settings: Settings, key: str) -> int:
    value = settings.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise NightError(f"{key} must be a whole number, not {value!r}")
    return value


def _text(settings: Settings, key: str) -> str:
    value = settings.get(key)
    if not isinstance(value, str):
        raise NightError(f"{key} must be text, not {value!r}")
    return value


_AFTER_MERGE = "night.after_merge"


def _after_merge_line(settings: Settings) -> str:
    """The `night.after_merge` command line, or "" when the key is unset.

    The key has no default, and `Settings.get` reports an unset key with the `BullError`
    "<key> has no value". That one error means "none", not a settings problem; any other
    error, or a value that is not text, still raises.
    """
    try:
        return _text(settings, _AFTER_MERGE)
    except BullError as e:
        if e.message == f"{_AFTER_MERGE} has no value":
            return ""
        raise


def _tail(text: str, n: int) -> str:
    return " | ".join(text.strip().splitlines()[-n:])


class _BadResult(ValueError):
    """A `queue run --json` result entry that cannot be read; the message says why."""


def _unreadable_queue_run(code: int, stderr: str, why: str) -> NightError:
    """The `NightError` for `queue run --json` output that cannot be read.

    Every unreadable case names the exit code and the last stderr lines, so the night's
    SKIPPED reason shows what the run said before it failed.
    """
    tail = _tail(stderr, 5) or "no stderr"
    return NightError(
        f"`bull queue run` exited {code} with unreadable output ({why}): {tail}"
    )


def _result(item: object) -> _Result:
    """One entry of `queue run --json`; raises `_BadResult` when it isn't one."""
    if not isinstance(item, dict):
        raise _BadResult("a result that is not an object")
    slug = item.get("slug")
    outcome = item.get("outcome")
    sha = item.get("sha")
    detail = item.get("detail", [])
    if (
        not isinstance(slug, str)
        or not isinstance(outcome, str)
        or not (sha is None or isinstance(sha, str))
        or not isinstance(detail, list)
        or not all(isinstance(x, str) for x in detail)
    ):
        raise _BadResult(f"an unreadable result: {item!r}")
    if outcome == _MERGED and sha is None:
        raise _BadResult(f"{slug} merged without a sha")
    return _Result(slug, outcome, sha, tuple(str(x) for x in detail))
