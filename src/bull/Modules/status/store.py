"""The status store: reads, validates and writes `.bull/status.json`.

`LiveStatusStore` owns create, load, mode and the write path. Every other change goes
load → apply → validate (read back) → atomic write → one `status` event (`what` = the method name).
The apply step is a pure function in `transitions` or `modules`, called through the module
(not imported by name) so it can be replaced in tests. A refusal raises `StatusError` from
that function before anything is written or logged. A change that leaves the status as it
was (a no-op) writes and logs nothing. The one refusal that saves its change is `attempt`
at the limit: the unit is saved `blocked`, then `StatusError` is raised.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace

from bull.Modules.events.Contracts import EventKind, EventLog, EventValue
from bull.Modules.foundation.Contracts import AppLayout, Clock, Files
from bull.Modules.memo.Contracts import Memo, MemoReader, ModuleEntry
from bull.Modules.parts.Contracts import Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status import model, modules, transitions
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Approval,
    Mode,
    ModuleState,
    Status,
    StatusError,
    StatusStore,
    Track,
    Tweak,
    TweakRound,
    Unit,
    UnitState,
)


class LiveStatusStore(StatusStore):
    """The real `StatusStore`, over the app's `.bull/status.json`."""

    def __init__(
        self,
        app: AppLayout,
        files: Files,
        events: EventLog,
        clock: Clock,
        settings: Settings,
        parts: Parts,
        memo_reader: MemoReader,
    ) -> None:
        self._app = app
        self._files = files
        self._events = events
        self._clock = clock
        self._settings = settings
        self._parts = parts
        self._memo_reader = memo_reader

    # --- reading, creating, mode ------------------------------------------------------

    def load(self) -> Status:
        """The stored status.

        Raises `StatusError` when the file is missing or belongs to a stack repo, and
        `FileFormatError` when it is malformed.
        """
        data = self._files.read_json(self._app.status_file)
        if data is None:
            raise StatusError(
                "not a bull app (no .bull/status.json)",
                "run `bull init` in the app's folder, or cd into a bull app",
            )
        if isinstance(data, dict) and data.get("kind") == "stack":
            raise StatusError(
                "this is a stack repo", "use the stack commands here, not the app's"
            )
        return model.status_from_json(data)

    def create(self) -> Status:
        """Write a new app status (stage 0); refused when the file already exists."""
        if self._files.read_text(self._app.status_file) is not None:
            raise StatusError(
                ".bull/status.json already exists",
                "this folder is already a bull app; run `bull status` to see it",
            )
        status = Status(
            model.FORMAT, Track(0, ()), (), None, None, (), None, None, None
        )
        return self._write(status, "create", {})

    def mode(self) -> Mode:
        """ADOPT while an adoption is active, else FEATURE while a feature is, else APP."""
        return model.mode_of(self.load())

    # --- the write path ---------------------------------------------------------------

    def _write(self, status: Status, what: str, data: dict[str, EventValue]) -> Status:
        """Validate, write atomically and log; returns the status as it now reads back.

        Validation is the read side: what is written must read back through
        `model.status_from_json` (which raises `FileFormatError` naming a bad field) before
        anything is written. The status read back is returned, so callers see what a later
        `load` will (e.g. a naive clock time comes back as UTC).
        """
        payload = model.status_to_json(status)
        saved = model.status_from_json(payload)
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        self._files.write_atomic(self._app.status_file, text)
        self._events.append(EventKind.STATUS, what=what, **data)
        return saved

    def _apply(
        self,
        what: str,
        apply: Callable[[Status], Status],
        **data: EventValue,
    ) -> tuple[Status, bool]:
        """Apply, and write and log unless nothing changed; returns (new, written)."""
        old = self.load()
        new = apply(old)
        if new == old:
            return old, False
        return self._write(new, what, data), True

    def _change(
        self,
        what: str,
        apply: Callable[[Status], Status],
        **data: EventValue,
    ) -> Status:
        return self._apply(what, apply, **data)[0]

    def _int_setting(self, key: str) -> int:
        value = self._settings.get(key, None)
        if isinstance(value, bool) or not isinstance(value, int):
            raise StatusError(f"setting {key} must be an integer, not {value!r}")
        return value

    def _known_parts(self) -> list[str]:
        return [part.name for part in self._parts.all(self._app)]

    # --- delegated changes ------------------------------------------------------------

    def set_stage(self, stage: int) -> Status:
        return self._change(
            "set_stage", lambda s: transitions.set_stage(s, stage), stage=stage
        )

    def checkpoint(self, name: str) -> Status:
        return self._change(
            "checkpoint", lambda s: transitions.checkpoint(s, name), checkpoint=name
        )

    def init_modules(self, memo: Memo, replace: bool = False) -> Status:
        known_parts = self._known_parts()
        problems = self._memo_reader.problems(
            memo, known_parts, self._int_setting("max_files_per_unit")
        )
        return self._change(
            "init_modules",
            lambda s: modules.init_modules(
                s, memo, replace, known_parts=known_parts, problems=problems
            ),
            replace=replace,
        )

    def set_module(self, name: str, state: ModuleState) -> Status:
        return self._change(
            "set_module",
            lambda s: modules.set_module(s, name, state),
            module=name,
            state=state.value,
        )

    def set_unit(self, name: str, number: int, state: UnitState) -> Status:
        return self._change(
            "set_unit",
            lambda s: transitions.set_unit(s, name, number, state),
            module=name,
            unit=number,
            state=state.value,
        )

    def attempt(self, name: str, number: int) -> Unit:
        """Start another attempt at a unit and return it.

        At `max_attempts` the unit is saved `blocked` (written and logged) and then
        `StatusError` "unit n blocked after <max_attempts> attempts; ask the human" is raised.
        """
        max_attempts = self._int_setting("max_attempts")
        old = self.load()
        new, unit = transitions.attempt(old, name, number, max_attempts=max_attempts)
        if new != old:
            self._write(
                new,
                "attempt",
                {
                    "module": name,
                    "unit": number,
                    "state": unit.state.value,
                    "attempts": unit.attempts,
                },
            )
        if unit.state == UnitState.BLOCKED:
            raise StatusError(
                f"unit {number} blocked after {max_attempts} attempts; ask the human",
                f"once the human decides, `bull status unblock {name} {number}` "
                "starts it again",
            )
        return unit

    def unblock(self, name: str, number: int) -> Status:
        return self._change(
            "unblock",
            lambda s: transitions.unblock(s, name, number),
            module=name,
            unit=number,
        )

    def pause(self, reason: str) -> Status:
        now = self._clock.now()
        new, written = self._apply(
            "pause", lambda s: transitions.pause(s, reason, now=now), reason=reason
        )
        if written:
            self._events.append(
                EventKind.PAUSE,
                reason=reason,
                unit=None if new.pause is None else new.pause.unit,
            )
        return new

    def resume(self) -> Status:
        new, written = self._apply("resume", transitions.resume)
        if written:
            self._events.append(EventKind.RESUME)
        return new

    def wait(self, module: str, what: str) -> Status:
        now = self._clock.now()
        return self._change(
            "wait",
            lambda s: transitions.wait(s, module, what, now=now),
            module=module,
            detail=what,
        )

    def approve(self, module: str, note: str) -> Status:
        now = self._clock.now()
        new, written = self._apply(
            "approve",
            lambda s: transitions.approve(s, module, note, now=now),
            module=module,
        )
        if written:
            self._events.append(
                EventKind.DECISION, what="approve", module=module, note=note
            )
        return new

    def take_approval(self, module: str) -> Approval | None:
        old = self.load()
        new, approval = transitions.take_approval(old, module)
        if new != old:
            self._write(new, "take_approval", {"module": module})
        return approval

    def record_scan(
        self, module: str, covered: int, missed: int, contradicts: int, not_in_spec: int
    ) -> Status:
        now = self._clock.now()
        return self._change(
            "record_scan",
            lambda s: transitions.record_scan(
                s, module, covered, missed, contradicts, not_in_spec, now=now
            ),
            module=module,
            covered=covered,
            missed=missed,
            contradicts=contradicts,
            not_in_spec=not_in_spec,
        )

    def set_plan(self, label: str, items: Sequence[str]) -> Status:
        items = tuple(items)
        return self._change(
            "set_plan", lambda s: transitions.set_plan(s, label, items), label=label
        )

    def tick(self, item: str) -> Status:
        return self._change("tick", lambda s: transitions.tick(s, item), item=item)

    def clear_plan(self) -> Status:
        return self._change("clear_plan", transitions.clear_plan)

    def start_feature(self, slug: str, tweak: bool = False) -> Status:
        """Start feature `slug`; with `tweak`, as a stand-alone tweak at stage 4."""
        if not tweak:
            return self._change(
                "start_feature",
                lambda s: transitions.start_feature(s, slug),
                slug=slug,
            )
        return self._change(
            "start_feature",
            lambda s: _start_tweak_feature(s, slug),
            slug=slug,
            tweak=True,
        )

    def end_feature(self) -> Status:
        """Clear the active feature; refused while tweak rounds are open."""
        return self._change(
            "end_feature", lambda s: transitions.end_feature(_check_no_tweak(s))
        )

    def resume_feature(self, slug: str) -> Status:
        return self._change(
            "resume_feature", lambda s: transitions.resume_feature(s, slug), slug=slug
        )

    def mark_contract_applied(self, module: str) -> Status:
        return self._change(
            "mark_contract_applied",
            lambda s: transitions.mark_contract_applied(s, module),
            module=module,
        )

    def reopen(self, module: str, files: Sequence[str]) -> Status:
        files = tuple(files)
        return self._change(
            "reopen", lambda s: modules.reopen(s, module, files), module=module
        )

    def add_modules(self, entries: Sequence[ModuleEntry]) -> Status:
        entries = tuple(entries)
        known_parts = self._known_parts()
        return self._change(
            "add_modules",
            lambda s: modules.add_modules(s, entries, known_parts=known_parts),
            modules=",".join(e.name for e in entries),
        )

    def start_adoption(self) -> Status:
        return self._change("start_adoption", transitions.start_adoption)

    def finish_adoption(self) -> Status:
        return self._change("finish_adoption", transitions.finish_adoption)

    def abandon_adoption(self) -> Status:
        return self._change("abandon_adoption", transitions.abandon_adoption)

    # feature tweak-flow:
    def open_tweak(self, start: str, part: str) -> Status:
        """Open tweak rounds from head `start` in `part` (see `_open_tweak` for refusals)."""
        return self._change(
            "open_tweak",
            lambda s: _open_tweak(s, start, part),
            start=start,
            part=part,
        )

    def set_rounds(self, rounds: Sequence[TweakRound]) -> Status:
        """Replace the open tweak's rounds; refused when no tweak is open."""
        rounds = tuple(rounds)
        return self._change(
            "set_rounds", lambda s: _set_rounds(s, rounds), rounds=len(rounds)
        )

    def close_tweak(self) -> Status:
        """Clear the open tweak; refused when no tweak is open."""
        return self._change("close_tweak", _close_tweak)


# --- tweak transitions (feature tweak-flow) -----------------------------------------------

_TWEAK_FEATURE_STAGE = 4
_TWEAK_FEATURE_CHECKPOINTS = ("outline-approved", "setup", "skeleton")
"""A stand-alone tweak's feature starts at stage 4 with the checkpoints before it."""


def _start_tweak_feature(status: Status, slug: str) -> Status:
    """Start `slug` as a stand-alone tweak: refused as `start_feature` is, then at stage 4."""
    started = transitions.start_feature(status, slug)
    track = Track(_TWEAK_FEATURE_STAGE, _TWEAK_FEATURE_CHECKPOINTS)
    return replace(started, feature=ActiveFeature(slug, track, (), True))


def _check_no_tweak(status: Status) -> Status:
    """Raise `StatusError` while tweak rounds are open; else return `status`."""
    if status.tweak is not None:
        raise StatusError(
            "tweak rounds are open: accept or discard the tweak first",
            "run /bull:tweak to accept or discard them",
        )
    return status


def _open_tweak(status: Status, start: str, part: str) -> Status:
    """Open empty tweak rounds.

    Refused before `app-accepted`, during an adoption, while rounds are already open, and
    with a feature active at a stage other than 4 (or 6 without `accepted`).
    """
    if status.adoption is not None:
        raise StatusError(
            "tweaks cannot run during an adoption", "finish the adoption first"
        )
    if "app-accepted" not in status.app.checkpoints:
        raise StatusError(
            "tweaks need the app-accepted checkpoint first",
            "finish and accept the app in stage 6",
        )
    if status.tweak is not None:
        raise StatusError(
            "tweak rounds are already open",
            "continue /bull:tweak, or accept or discard them",
        )
    feature = status.feature
    if feature is not None:
        stage = feature.track.stage
        at_verify = (
            stage == model.MAX_STAGE and "accepted" not in feature.track.checkpoints
        )
        if stage != _TWEAK_FEATURE_STAGE and not at_verify:
            raise StatusError(
                "tweaks run at a feature's prototype stage (4) or verify (6)",
                f"feature {feature.slug} is at stage {stage}",
            )
    return replace(status, tweak=Tweak(start, part, ()))


def _open(status: Status) -> Tweak:
    if status.tweak is None:
        raise StatusError(
            "no tweak rounds are open", "start them with `bull tweak start`"
        )
    return status.tweak


def _set_rounds(status: Status, rounds: tuple[TweakRound, ...]) -> Status:
    """Replace the open tweak's rounds."""
    return replace(status, tweak=replace(_open(status), rounds=rounds))


def _close_tweak(status: Status) -> Status:
    """Clear the open tweak."""
    _open(status)
    return replace(status, tweak=None)
