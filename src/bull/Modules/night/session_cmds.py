"""The commands `/bull:night` runs inside a night worktree (feature night-run)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from bull.Modules.features.Contracts import Backlog, ItemState
from bull.Modules.foundation.Contracts import AppLayout, Clock, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import FixResult, MergeQueue, Outcome, QueueRun
from bull.Modules.night.Contracts import (
    Merged,
    NightError,
    NightRecord,
    NightSession,
    Question,
    Waiting,
)
from bull.Modules.night.record import read_record, write_record
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import StatusStore

_RECORD_VAR = "BULL_NIGHT_RECORD"
_STOP_VAR = "BULL_NIGHT_STOP"
_OUTSIDE = "only the night run uses this"
_STOP_HOUR = "the night's stop hour has come"


class LiveNightSession(NightSession):
    """`bull night budget|fix|merge|ask`, on the record named by `BULL_NIGHT_RECORD`.

    Every command raises `NightError` "only the night run uses this" when that variable is not
    set, before touching git, the queue or the status. Git work happens in `app.root` (the night
    worktree); the trunk is `base_branch`, which inside a night is the night branch.
    """

    def __init__(
        self,
        app: AppLayout,
        env: Mapping[str, str],
        files: Files,
        clock: Clock,
        settings: Settings,
        store: StatusStore,
        queue: MergeQueue,
        git: Git,
        backlog: Backlog,
    ) -> None:
        self._app = app
        self._env = env
        self._files = files
        self._clock = clock
        self._settings = settings
        self._store = store
        self._queue = queue
        self._git = git
        self._backlog = backlog

    # --- the record ------------------------------------------------------------------------

    def _path(self) -> Path:
        value = self._env.get(_RECORD_VAR)
        if not value:
            raise NightError(_OUTSIDE)
        return Path(value)

    def _load(self) -> NightRecord:
        return read_record(self._files, self._path())

    def _save(self, record: NightRecord) -> None:
        write_record(self._files, self._path().parent, record)

    # --- the commands ----------------------------------------------------------------------

    def budget(self) -> str | None:
        return self._why_stop(self._load())

    def fix(self, slug: str) -> FixResult:
        record = self._load()
        why = self._why_stop(record)
        if why is not None:
            raise NightError(why)
        record = replace(record, fixes_used=record.fixes_used + 1)
        aside = self._store.set_aside_feature()
        if aside is not None:
            record = replace(record, set_aside=aside)
        self._save(record)
        if aside is not None:
            self._git.commit_all(
                self._app.root, f"chore: night: set aside {aside.slug}"
            )
        return self._queue.fix(slug)

    def merge(self, slug: str) -> QueueRun:
        self._path()
        run = self._queue.run(slug, tag=False)
        record = self._load()
        seen = {r.slug for r in run.results}
        merged = list(record.merged)
        waiting = [w for w in record.waiting if w.slug not in seen]
        for result in run.results:
            if result.outcome is Outcome.MERGED:
                merged = [m for m in merged if m.slug != result.slug]
                merged.append(
                    Merged(
                        result.slug, result.sha or "", f"feature/{result.slug}/accepted"
                    )
                )
            else:
                waiting.append(
                    Waiting(result.slug, result.outcome.value, result.detail)
                )
        fixed = record.fixed if slug in record.fixed else (*record.fixed, slug)
        record = replace(
            record, merged=tuple(merged), fixed=fixed, waiting=tuple(waiting)
        )
        self._save(self._restore(record, None))
        return run

    def ask(self, slug: str, text: str) -> None:
        record = self._load()
        root = self._app.root
        trunk = self._trunk()
        if self._git.current_branch(root) != trunk:
            if not self._git.is_clean(root):
                self._git.commit_all(root, f"wip(night): {slug} waits for a decision")
            self._git.switch(root, trunk)
        active = self._store.load().feature
        if active is not None and active.slug == slug:
            self._store.end_feature()
            self._backlog.set_state(slug, ItemState.ACCEPTED)
        record = replace(
            record,
            questions=(*record.questions, Question(slug, text)),
            waiting=(
                *(w for w in record.waiting if w.slug != slug),
                Waiting(slug, "asks", ()),
            ),
        )
        record = self._restore(record, f"chore: night: {slug} waits for a decision")
        self._save(record)

    # --- helpers ---------------------------------------------------------------------------

    def _restore(self, record: NightRecord, message: str | None) -> NightRecord:
        """Put the set-aside feature back and commit; `message` overrides the commit message.

        With nothing set aside, commits only when `message` is given.
        """
        aside = record.set_aside
        if aside is not None:
            self._store.restore_feature(aside)
            record = replace(record, set_aside=None)
            if message is None:
                message = f"chore: night: restore {aside.slug}"
        if message is not None:
            self._git.commit_all(self._app.root, message)
        return record

    def _why_stop(self, record: NightRecord) -> str | None:
        stop = self._stop_time()
        if stop is not None and self._clock.now() >= stop:
            return _STOP_HOUR
        cap = self._max_fixes()
        if record.fixes_used >= cap:
            return f"the fix cap ({cap}) is reached"
        return None

    def _stop_time(self) -> datetime | None:
        raw = self._env.get(_STOP_VAR)
        if not raw:
            return None
        try:
            stop = datetime.fromisoformat(raw)
        except ValueError as e:
            raise NightError(f"{_STOP_VAR} is not an ISO time: {raw}") from e
        if stop.tzinfo is None:
            stop = stop.astimezone()
        return stop

    def _max_fixes(self) -> int:
        value = self._settings.get("night.max_fixes")
        if isinstance(value, bool) or not isinstance(value, int):
            raise NightError(f"night.max_fixes is not a whole number: {value!r}")
        return value

    def _trunk(self) -> str:
        value = self._settings.get("base_branch")
        if not isinstance(value, str):
            raise NightError(f"base_branch is not a branch name: {value!r}")
        return value
