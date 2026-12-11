"""Night records (`.bull/run/night/<name>.json`): reading and writing (feature night-run).

The format is the memo's Data models › Night record. Besides its listed fields, a written record
also carries `app` (the app folder), so a record read back from any folder is equal to the one
written; a record without it (written by hand) takes its app from its place in the app folder.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TypeVar

from bull.Modules.foundation.Contracts import FileFormatError, Files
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
from bull.Modules.status.Contracts import ActiveFeature, Track

_FORMAT = 1
_NIGHT_PARTS = (".bull", "run", "night")
_T = TypeVar("_T")


def record_name(folder: Path, day: date) -> str:
    """The name for a new record of `day`: `YYYY-MM-DD`, then `-2`, `-3`, … when taken."""
    base = day.isoformat()
    name = base
    n = 1
    while (folder / f"{name}.json").exists():
        n += 1
        name = f"{base}-{n}"
    return name


def write_record(files: Files, folder: Path, record: NightRecord) -> Path:
    """Write `<name>.json` and its Markdown report `<name>.md` atomically; return the JSON path."""
    from bull.Modules.night.report import render_report  # report imports this file

    path = folder / f"{record.name}.json"
    files.write_atomic(path, json.dumps(_to_json(record), indent=2) + "\n")
    files.write_atomic(folder / f"{record.name}.md", render_report(record))
    return path


def read_record(files: Files, path: Path) -> NightRecord:
    """Read the record at `path`.

    Raises `FileFormatError` naming the file when it is missing, not JSON, or not a record.
    """
    data = files.read_json(path)
    if data is None:
        raise FileFormatError(f"{path}: night record not found")
    obj = _Obj(path, data)
    return NightRecord(
        name=obj.str_("name"),
        app=Path(obj.str_("app")) if obj.has("app") else _app_of(path),
        started=obj.time("started"),
        finished=obj.opt("finished", lambda o, k: o.time(k)),
        outcome=obj.enum("outcome", NightOutcome),
        reason=obj.str_("reason"),
        night_branch=obj.opt("night_branch", lambda o, k: o.str_(k)),
        main_moved=obj.bool_("main_moved"),
        main_reason=obj.str_("main_reason"),
        merged=obj.objs("merged", _read_merged),
        fixed=obj.strs("fixed"),
        fixes_used=obj.int_("fixes_used"),
        waiting=obj.objs("waiting", _read_waiting),
        questions=obj.objs("questions", _read_question),
        session=obj.opt("session", lambda o, k: _read_session(o.obj(k))),
        worktree_kept=obj.opt("worktree_kept", lambda o, k: Path(o.str_(k))),
        after_merge=obj.opt("after_merge", lambda o, k: _read_after_merge(o.obj(k))),
        set_aside=obj.opt("set_aside", lambda o, k: _read_feature(o.obj(k))),
        # feature push-after-merge: older records have no `push` (missing → None)
        push=obj.opt("push", lambda o, k: _read_push(o.obj(k)))
        if obj.has("push")
        else None,
    )


def _app_of(path: Path) -> Path:
    """The app folder of a record at `<app>/.bull/run/night/<name>.json`, else the folder above."""
    folder = path.parent
    if folder.parts[-3:] == _NIGHT_PARTS:
        return folder.parents[2]
    return folder.parent


# writing


def _time_text(time: datetime) -> str:
    return time.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _to_json(r: NightRecord) -> dict[str, object]:
    return {
        "format": _FORMAT,
        "name": r.name,
        "app": str(r.app),
        "started": _time_text(r.started),
        "finished": None if r.finished is None else _time_text(r.finished),
        "outcome": r.outcome.value,
        "reason": r.reason,
        "night_branch": r.night_branch,
        "main_moved": r.main_moved,
        "main_reason": r.main_reason,
        "merged": [{"slug": m.slug, "sha": m.sha, "tag": m.tag} for m in r.merged],
        "fixed": list(r.fixed),
        "fixes_used": r.fixes_used,
        "waiting": [
            {"slug": w.slug, "outcome": w.outcome, "detail": list(w.detail)}
            for w in r.waiting
        ],
        "questions": [{"slug": q.slug, "text": q.text} for q in r.questions],
        "session": None
        if r.session is None
        else {"outcome": r.session.outcome.value, "detail": r.session.detail},
        "worktree_kept": None if r.worktree_kept is None else str(r.worktree_kept),
        "after_merge": None
        if r.after_merge is None
        else {
            "argv": list(r.after_merge.argv),
            "exit_code": r.after_merge.exit_code,
            "output": r.after_merge.output,
        },
        "set_aside": None if r.set_aside is None else _feature_to_json(r.set_aside),
        "push": None
        if r.push is None
        else {
            "outcome": r.push.outcome.value,
            "remote": r.push.remote,
            "refs": list(r.push.refs),
            "detail": list(r.push.detail),
        },
    }


def _feature_to_json(feature: ActiveFeature) -> dict[str, object]:
    """status.json's feature object (status' own conversion is not in its contract)."""
    data: dict[str, object] = {
        "slug": feature.slug,
        "stage": feature.track.stage,
        "checkpoints": list(feature.track.checkpoints),
        "applied_contracts": list(feature.applied_contracts),
    }
    if feature.standalone_tweak:  # status.json writes it only when true
        data["standalone_tweak"] = True
    return data


# reading


class _Obj:
    """A JSON object of a record; every accessor raises `FileFormatError` naming the file."""

    def __init__(self, path: Path, data: object, where: str = "") -> None:
        if not isinstance(data, dict):
            raise FileFormatError(
                f"{path}: {where or 'the record'} is not a JSON object",
                "fix or delete the file",
            )
        self._path = path
        self._data: dict[str, object] = data
        self._where = where

    def bad(self, key: str, what: str) -> FileFormatError:
        place = f"{self._where}.{key}" if self._where else key
        return FileFormatError(
            f"{self._path}: `{place}` {what}", "fix or delete the file"
        )

    def has(self, key: str) -> bool:
        return key in self._data

    def _get(self, key: str) -> object:
        if key not in self._data:
            raise self.bad(key, "is missing")
        return self._data[key]

    def str_(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str):
            raise self.bad(key, "is not a string")
        return value

    def bool_(self, key: str) -> bool:
        value = self._get(key)
        if not isinstance(value, bool):
            raise self.bad(key, "is not true or false")
        return value

    def int_(self, key: str) -> int:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise self.bad(key, "is not a whole number")
        return value

    def time(self, key: str) -> datetime:
        text = self.str_(key)
        try:
            value = datetime.fromisoformat(text)
        except ValueError as e:
            raise self.bad(key, "is not a time") from e
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    def enum(self, key: str, kind: type[NightOutcome]) -> NightOutcome:
        text = self.str_(key)
        try:
            return kind(text)
        except ValueError as e:
            raise self.bad(key, f"is not a known value: {text!r}") from e

    def list_(self, key: str) -> list[object]:
        value = self._get(key)
        if not isinstance(value, list):
            raise self.bad(key, "is not a list")
        return value

    def strs(self, key: str) -> tuple[str, ...]:
        items = self.list_(key)
        if not all(isinstance(i, str) for i in items):
            raise self.bad(key, "is not a list of strings")
        return tuple(str(i) for i in items)

    def obj(self, key: str) -> _Obj:
        place = f"{self._where}.{key}" if self._where else key
        return _Obj(self._path, self._get(key), place)

    def objs(self, key: str, read: Callable[[_Obj], _T]) -> tuple[_T, ...]:
        place = f"{self._where}.{key}" if self._where else key
        return tuple(
            read(_Obj(self._path, item, f"{place}[{i}]"))
            for i, item in enumerate(self.list_(key))
        )

    def opt(self, key: str, read: Callable[[_Obj, str], _T]) -> _T | None:
        if self._get(key) is None:
            return None
        return read(self, key)


def _read_merged(o: _Obj) -> Merged:
    return Merged(slug=o.str_("slug"), sha=o.str_("sha"), tag=o.str_("tag"))


def _read_waiting(o: _Obj) -> Waiting:
    return Waiting(
        slug=o.str_("slug"), outcome=o.str_("outcome"), detail=o.strs("detail")
    )


def _read_question(o: _Obj) -> Question:
    return Question(slug=o.str_("slug"), text=o.str_("text"))


def _read_session(o: _Obj) -> SessionRun:
    text = o.str_("outcome")
    try:
        outcome = SessionOutcome(text)
    except ValueError as e:
        raise o.bad("outcome", f"is not a known value: {text!r}") from e
    return SessionRun(outcome=outcome, detail=o.str_("detail"))


def _read_after_merge(o: _Obj) -> AfterMerge:
    return AfterMerge(
        argv=o.strs("argv"), exit_code=o.int_("exit_code"), output=o.str_("output")
    )


def _read_push(o: _Obj) -> PushResult:
    text = o.str_("outcome")
    try:
        outcome = PushOutcome(text)
    except ValueError as e:
        raise o.bad("outcome", f"is not a known value: {text!r}") from e
    return PushResult(
        outcome=outcome,
        remote=o.opt("remote", lambda o2, k: o2.str_(k)),
        refs=o.strs("refs"),
        detail=o.strs("detail"),
    )


def _read_feature(o: _Obj) -> ActiveFeature:
    return ActiveFeature(
        slug=o.str_("slug"),
        track=Track(stage=o.int_("stage"), checkpoints=o.strs("checkpoints")),
        applied_contracts=o.strs("applied_contracts"),
        standalone_tweak=o.bool_("standalone_tweak")
        if o.has("standalone_tweak")
        else False,
    )
