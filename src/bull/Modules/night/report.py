"""Night reports: the Markdown report, unseen lines and the machine summary (feature night-run)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from bull.Modules.foundation.Contracts import FileFormatError, Files, Layouts
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.night.Contracts import (
    NightOutcome,
    NightRecord,
    NightReports,
    SessionOutcome,
)
from bull.Modules.night.record import read_record

_FORMAT = 1
_SEEN = "seen.json"
_SHORT_SHA = 7


class LiveNightReports(NightReports):
    """Reads each app's night records and the night list; marks records seen."""

    def __init__(self, layouts: Layouts, files: Files) -> None:
        self._layouts = layouts
        self._files = files

    def latest(self, app: Path) -> NightRecord | None:
        """The newest record (by `started`) in the app's night folder, or None.

        Raises `FileFormatError` naming a record that doesn't parse.
        """
        folder = self._folder(app)
        if not folder.is_dir():
            return None
        records = [
            read_record(self._files, path)
            for path in sorted(folder.glob("*.json"))
            if path.name != _SEEN
        ]
        if not records:
            return None
        newest = max(records, key=lambda r: r.started)
        return newest if newest.app == app else _with_app(newest, app)

    def unseen_line(self, app: Path) -> str | None:
        """The one-line summary of the latest record when it is not marked seen, else None."""
        record = self.latest(app)
        if record is None or record.name == self._seen(app):
            return None
        return _line(record)

    def summary_line(self, app: Path) -> str | None:
        """The latest record's summary (the unseen line without its tail), seen or not."""
        record = self.latest(app)
        return None if record is None else _summary(record)

    def mark_seen(self, app: Path) -> str | None:
        """Mark the latest record seen (`seen.json`); its name, or None when there is none."""
        record = self.latest(app)
        if record is None:
            return None
        text = json.dumps({"format": _FORMAT, "seen": record.name}) + "\n"
        self._files.write_atomic(self._folder(app) / _SEEN, text)
        return record.name

    def machine_summary(self) -> list[str]:
        """`<folder>: <unseen line>` for each app in the night list with an unseen record."""
        lines: list[str] = []
        for app in self._night_list():
            line = self.unseen_line(app)
            if line is not None:
                lines.append(f"{app.name}: {line}")
        return lines

    def _folder(self, app: Path) -> Path:
        return self._layouts.at(app).run_dir / "night"

    def _seen(self, app: Path) -> str | None:
        path = self._folder(app) / _SEEN
        data = self._files.read_json(path)
        if data is None:
            return None
        seen = data.get("seen") if isinstance(data, dict) else None
        if not isinstance(seen, str):
            raise FileFormatError(
                f"{path} is not a seen marker", "fix or delete the file"
            )
        return seen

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


def _with_app(record: NightRecord, app: Path) -> NightRecord:
    return replace(record, app=app)


def _line(record: NightRecord) -> str:
    """`<summary> — <where>; <how to clear>`: the summary plus where to read and clear it."""
    return (
        f"{_summary(record)}"
        f" — `.bull/run/night/{record.name}.md`; `bull night seen` when read"
    )


def _summary(record: NightRecord) -> str:
    """`Night <name>: <n> merged, <m> fixed, <k> waiting[, …]`; the one place the wording lives."""
    parts = [
        f"{len(record.merged)} merged",
        f"{len(record.fixed)} fixed",
        f"{len(record.waiting)} waiting",
    ]
    if record.outcome is NightOutcome.RAN and not record.main_moved:
        parts.append("trunk not moved")
    if record.push is not None and record.push.outcome is PushOutcome.FAILED:
        parts.append("push failed")
    if record.outcome is NightOutcome.MISSED:
        parts.append("missed")
    elif record.outcome is NightOutcome.SKIPPED:
        parts.append(f"skipped: {record.reason}")
    return f"Night {record.name}: {', '.join(parts)}"


def render_report(record: NightRecord) -> str:
    """The Markdown report of a night record; sections with nothing in them are left out."""
    out: list[str] = [f"# Night {record.name}: {record.app.name}", ""]
    outcome = f"Outcome: {record.outcome.value}"
    if record.reason:
        outcome += f" ({record.reason})"
    out += [outcome, ""]

    if record.merged:
        out += ["## Merged", ""]
        for m in record.merged:
            tag = f"`{m.tag}`" if m.tag else "not tagged: the trunk not moved"
            out.append(f"- {m.slug} `{m.sha[:_SHORT_SHA]}`: {tag}")
        out.append("")

    if record.fixed or record.fixes_used:
        out += ["## Fixed", ""]
        out += [f"- {slug}" for slug in record.fixed]
        out += ["", f"Fix sessions used: {record.fixes_used}", ""]

    if record.outcome is NightOutcome.RAN or record.main_reason:
        if record.main_moved:
            out += ["The trunk moved to the night's merges.", ""]
        else:
            why = f": {record.main_reason}" if record.main_reason else ""
            out += [f"The trunk was not moved{why}.", ""]

    if record.waiting:
        out += ["## Waiting", ""]
        for w in record.waiting:
            out.append(f"- {w.slug} ({w.outcome}); run `bull queue fix {w.slug}`")
            out += [f"  - {d}" for d in w.detail]
        out.append("")

    if record.questions:
        out += ["## Questions", ""]
        for q in record.questions:
            out += [f"### {q.slug}", "", q.text, ""]

    if record.session is not None:
        out += [f"Session: {_session(record.session.outcome)}", ""]
        if record.session.detail:
            out += [record.session.detail, ""]

    if record.worktree_kept is not None:
        path = record.worktree_kept
        kept = (
            f"The night's worktree was kept at `{path}`: remove it with "
            f"`git worktree remove {path}` once you have kept what you need."
        )
        out += [kept, ""]

    if record.push is not None:
        out += ["## Pushed", "", _pushed(record.push), ""]

    if record.after_merge is not None:
        am = record.after_merge
        out += [
            f"After merge: `{' '.join(am.argv)}` exited with {am.exit_code}.",
            "",
            "````text",
            am.output,
            "````",
            "",
        ]

    return "\n".join(out).rstrip("\n") + "\n"


def _pushed(push: PushResult) -> str:
    """The push line in the pusher's `render` wording, written from the record alone.

    The record holds no trunk name: the trunk is the pushed name that isn't a
    `feature/*/accepted` tag, and UP_TO_DATE says "the trunk" instead of naming it.
    """
    remote = push.remote if push.remote is not None else "the remote"
    if push.outcome is PushOutcome.NO_REMOTE:
        return "not pushed: no remote"
    if push.outcome is PushOutcome.UP_TO_DATE:
        return f"{remote} already has the trunk and its tags"
    if push.outcome is PushOutcome.FAILED:
        return (
            f"push to {remote} failed: {'; '.join(push.detail)}; the merge and tags "
            "stay local, `bull queue push` retries"
        )
    tags = [r for r in push.refs if _is_accepted_tag(r)]
    trunks = [r for r in push.refs if not _is_accepted_tag(r)]
    if not trunks:
        return f"pushed {_tag_count(len(tags))} to {remote}"
    if not tags:
        return f"pushed {trunks[0]} to {remote}"
    return f"pushed {trunks[0]} and {_tag_count(len(tags))} to {remote}"


def _tag_count(n: int) -> str:
    """ "1 tag" or "<n> tags"."""
    return "1 tag" if n == 1 else f"{n} tags"


def _is_accepted_tag(name: str) -> bool:
    """Whether `name` is a `feature/<slug>/accepted` tag (as opposed to the trunk)."""
    parts = name.split("/")
    return len(parts) == 3 and parts[0] == "feature" and parts[2] == "accepted"


def _session(outcome: SessionOutcome) -> str:
    return {
        SessionOutcome.FINISHED: "finished",
        SessionOutcome.USAGE_LIMIT: "stopped: usage limit",
        SessionOutcome.CUT_OFF: "cut off at the stop hour",
        SessionOutcome.FAILED: "failed",
    }[outcome]
