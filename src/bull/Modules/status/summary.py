"""Progress: the next step, the summary, the JSON view and the pipeline's tags."""

from __future__ import annotations

import fnmatch
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.status.Contracts import (
    Mode,
    ModuleState,
    NextStep,
    Parked,
    Progress,
    Refs,
    SessionState,
    SessionStore,
    Status,
    StatusStore,
    UnitState,
)
from bull.Modules.status.model import mode_of, status_to_json, time_to_text, track_of
from bull.Modules.status.next_step import next_step
from bull.Modules.usage.Contracts import Usage, UsageSample

# `bull status --json` is a public format; see the memo's "Public JSON".
_SCHEMA_VERSION = 1

# Every checkpoint name of every mode (app, feature, adopt).
_CHECKPOINTS = frozenset(
    {
        "outline-approved",
        "setup",
        "skeleton",
        "ui-approved",
        "app-accepted",
        "accepted",
        "baseline",
        "scaffold",
        "adopted",
    }
)
# `fixed/*` covers verify fixes (feature reopen-finished-units); its prefixed forms
# already match `feature/*` and `adopt/*`.
_TAG_PATTERNS = ("done/*", "module/*", "fixed/*", "feature/*", "adopt/*")


def _is_pipeline_tag(name: str) -> bool:
    return name in _CHECKPOINTS or any(
        fnmatch.fnmatchcase(name, pattern) for pattern in _TAG_PATTERNS
    )


def _unit_counts(status: Status) -> tuple[int, int]:
    """(units done, units total) across every module."""
    units = [u for m in status.modules for u in m.units]
    return sum(1 for u in units if u.state == UnitState.DONE), len(units)


def _optional_time(time: datetime | None) -> str | None:
    return None if time is None else time_to_text(time)


def _usage_to_json(sample: UsageSample | None) -> dict[str, object] | None:
    """usage.json's fields without `format`, or None when there is no sample."""
    if sample is None:
        return None
    return {
        "time": time_to_text(sample.time),
        "five_hour": sample.five_hour,
        "weekly": sample.weekly,
        "five_hour_resets": _optional_time(sample.five_hour_resets),
        "weekly_resets": _optional_time(sample.weekly_resets),
        "context": sample.context,
    }


def _session_to_json(state: SessionState) -> dict[str, object]:
    """`{asking, activity, activity_since}` as in session.json; never None."""
    asking = (
        None
        if state.asking is None
        else {"what": state.asking.what, "since": time_to_text(state.asking.since)}
    )
    return {
        "asking": asking,
        "activity": None if state.activity is None else state.activity.value,
        "activity_since": _optional_time(state.activity_since),
    }


def _mode_label(status: Status, mode: Mode) -> str:
    if mode == Mode.FEATURE and status.feature is not None:
        return f"feature {status.feature.slug}"
    return mode.value


def _no_notices() -> Sequence[str]:
    return ()


def _no_extra_json() -> Mapping[str, object]:
    return {}


def _parked_line(parked: Parked) -> str:
    """The summary's line for a parked feature: where it stopped, what was stashed, and
    how to bring it back."""
    feature = parked.feature
    stash = "nothing stashed" if parked.stash is None else f"stash `{parked.stash}`"
    return (
        f"Parked: feature {feature.slug} at stage {feature.track.stage} on "
        f"{parked.branch}, {stash}: `bull feature unpark` brings it back"
    )


class LiveProgress(Progress):
    """Reads the status through `store`, the current branch and tags through `git`, the
    latest usage sample through `usage` and the open question through `session`.

    `notices` gives extra lines the summary prints after the next step (a source that
    raises is skipped); `extra_json` gives extra top-level keys for `as_json`, which
    never overwrite the existing ones."""

    def __init__(
        self,
        app: AppLayout,
        store: StatusStore,
        refs: Refs,
        git: Git,
        usage: Usage,
        session: SessionStore,
        notices: Callable[[], Sequence[str]] = _no_notices,
        extra_json: Callable[[], Mapping[str, object]] = _no_extra_json,
    ) -> None:
        self._app = app
        self._store = store
        self._refs = refs
        self._git = git
        self._usage = usage
        self._session = session
        self._notices = notices
        self._extra_json = extra_json

    def _notice_lines(self) -> list[str]:
        """The notice source's lines, or none when it raises `BullError` or `OSError`: a
        notice is an extra, so a source that cannot read its state must never stop the
        summary from printing. Any other error is a bug and propagates."""
        try:
            return list(self._notices())
        except (BullError, OSError):
            return []

    def _current(self) -> tuple[Status, Mode, NextStep]:
        # One load; the mode comes from that status, never a second read.
        status = self._store.load()
        mode = mode_of(status)
        branch = self._git.current_branch(self._app.root)
        return (
            status,
            mode,
            next_step(
                status,
                mode,
                self._refs,
                branch,
                work_branch_exists=self._work_branch_exists(status),
            ),
        )

    def _work_branch_exists(self, status: Status) -> bool:
        """Whether the work branch of the module in progress exists; True (nothing to
        create) when no module is in progress, so git is asked only when it matters."""
        module = next(
            (m for m in status.modules if m.state == ModuleState.IN_PROGRESS), None
        )
        if module is None:
            return True
        return self._git.branch_exists(
            self._app.root, self._refs.work_branch(module.name)
        )

    def next_step(self) -> NextStep:
        return self._current()[2]

    def summary(self) -> str:
        status, mode, step = self._current()
        track = track_of(status)
        done, total = _unit_counts(status)
        lines = [
            f"stage {track.stage} ({_mode_label(status, mode)}) · units {done}/{total}",
            "checkpoints: "
            + (", ".join(track.checkpoints) if track.checkpoints else "none"),
        ]
        if status.pause is not None:
            lines.append(f"paused: {status.pause.reason}")
        if status.waiting is not None:
            lines.append(f"waiting: {status.waiting.module}: {status.waiting.what}")
        asking = self._session.load().asking
        if asking is not None:
            lines.append(f"Asking: {asking.what} (since {time_to_text(asking.since)})")
        if status.parked is not None:
            lines.append(_parked_line(status.parked))
        if status.modules:
            width = max(len(m.name) for m in status.modules)
            state_width = max(len(m.state.value) for m in status.modules)
            for module in status.modules:
                units = ", ".join(
                    f"unit {u.number} {u.state.value}" for u in module.units
                )
                lines.append(
                    f"  {module.name:<{width}}  {module.state.value:<{state_width}}"
                    f"  {units}".rstrip()
                )
        if status.plan is not None:
            items = ", ".join(
                f"[{'x' if i.done else ' '}] {i.name}" for i in status.plan.items
            )
            lines.append(f"plan {status.plan.label}: {items}")
        lines.append(f"next: {step.text}")
        lines.extend(self._notice_lines())
        return "\n".join(lines) + "\n"

    def as_json(self) -> dict[str, object]:
        status, mode, step = self._current()
        done, total = _unit_counts(status)
        data = status_to_json(status)
        data.update(
            {
                "mode": mode.value,
                "next": step.text,
                "units_done": done,
                "units_total": total,
                "schema_version": _SCHEMA_VERSION,
                "usage": _usage_to_json(self._usage.latest()),
                "session": _session_to_json(self._session.load()),
            }
        )
        # Extra keys only add fields; an existing key always wins on a clash.
        for key, value in self._extra_json().items():
            data.setdefault(key, value)
        return data

    def tags(self) -> list[str]:
        names = self._git.tags(self._app.root, "*")
        return sorted({name for name in names if _is_pipeline_tag(name)})
