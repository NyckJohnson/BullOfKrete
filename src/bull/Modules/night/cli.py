"""`bull night …` commands (feature night-run).

Thin wiring over `Night`, `NightReports` and `NightSession`; each provider is called only
when a command runs. Refusals (`BullError`s) are raised for `cli.main` to report, never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    Outcome,
    PushOutcome,
    QueueRun,
)
from bull.Modules.night.Contracts import (
    Night,
    NightError,
    NightOutcome,
    NightRecord,
    NightReports,
    NightSession,
)

_Run = Callable[[argparse.Namespace, TextIO], int]


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    night: Callable[[], Night],
    reports: Callable[[], NightReports],
    session: Callable[[], NightSession],
    app_root: Callable[[], Path] = Path.cwd,
) -> None:
    """Add `night` and its subcommands; the providers are called only when one runs.

    `app_root` gives the app's root folder that `night seen` marks (default: the current
    folder).
    """
    parser = commands.add_parser("night", help="The night run and its morning report")
    parser.add_argument(
        "--app", type=Path, default=None, help="Run the night for this app only"
    )
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="Run as the scheduled job does (within the night's hours)",
    )
    leaves = parser.add_subparsers(dest="night_command")

    def leaf(name: str, help_: str, run: _Run) -> argparse.ArgumentParser:
        sub = leaves.add_parser(name, help=help_)
        sub.set_defaults(run=run)
        return sub

    def run_night(args: argparse.Namespace, out: TextIO) -> int:
        apps = None if args.app is None else [args.app]
        records = night().run(apps, args.scheduled)
        provider = reports()
        for record in records:
            line = provider.unseen_line(record.app)
            if line is not None:
                out.write(line + "\n")
        return 0 if all(_clean(r) for r in records) else 1

    parser.set_defaults(run=run_night)

    def run_report(args: argparse.Namespace, out: TextIO) -> int:
        summary = reports().machine_summary()
        if args.json:
            apps = [_summary_json(entry) for entry in summary]
            out.write(json.dumps({"apps": apps}, indent=2) + "\n")
        elif summary:
            out.writelines(entry + "\n" for entry in summary)
        else:
            out.write("no unread night reports\n")
        return 0

    report = leaf("report", "The unread night reports of every app", run_report)
    report.add_argument("--json", action="store_true", help="Print the reports as JSON")

    def run_seen(args: argparse.Namespace, out: TextIO) -> int:
        name = reports().mark_seen(app_root())
        out.write("no night report\n" if name is None else f"marked {name} as read\n")
        return 0

    leaf("seen", "Mark this app's night report as read", run_seen)

    def run_budget(args: argparse.Namespace, out: TextIO) -> int:
        why = session().budget()
        if why is None:
            out.write("GO\n")
            return 0
        out.write(f"STOP: {why}\n")
        return 1

    leaf("budget", "Whether the night allows another fix (night run only)", run_budget)

    def run_fix(args: argparse.Namespace, out: TextIO) -> int:
        result = session().fix(args.slug)
        out.write(
            f"Reopened {result.slug} on {result.branch}: "
            "the active feature again, at stage 6, with the trunk merged in.\n"
        )
        if result.conflicts:
            out.write("The merge has conflicts:\n")
            out.writelines(f"  {path}\n" for path in result.conflicts)
            out.write("resolve these through their modules, then commit the merge\n")
            return 1
        return 0

    leaf(
        "fix", "Reopen a failed queued feature (night run only)", run_fix
    ).add_argument("slug")

    def run_merge(args: argparse.Namespace, out: TextIO) -> int:
        result = session().merge(args.slug)
        out.write(_render_run(result))
        return 0 if all(r.outcome is Outcome.MERGED for r in result.results) else 1

    leaf(
        "merge",
        "Merge a fixed feature onto the night branch (night run only)",
        run_merge,
    ).add_argument("slug")

    def run_ask(args: argparse.Namespace, out: TextIO) -> int:
        text = sys.stdin.read().strip()
        if not text:
            raise NightError("night ask needs the question on standard input")
        session().ask(args.slug, text)
        out.write(f"{args.slug} waits for a decision\n")
        return 0

    leaf(
        "ask",
        "Leave a question for the human about a feature (night run only)",
        run_ask,
    ).add_argument("slug")


def _clean(record: NightRecord) -> bool:
    """Whether a record lets `bull night` exit 0: it ran with nothing waiting, or had nothing.

    A failed push (feature push-after-merge) makes the record unclean whatever its outcome.
    """
    if record.push is not None and record.push.outcome is PushOutcome.FAILED:
        return False
    if record.outcome is NightOutcome.NOTHING:
        return True
    return record.outcome is NightOutcome.RAN and not record.waiting


def _summary_json(entry: str) -> dict[str, str]:
    """`{path, name, line}` of one machine-summary entry ("<folder>: <unseen line>").

    The summary carries only the folder name, so `path` is that name too: the night list holds
    the full paths but `NightReports` does not expose them.
    """
    name, sep, line = entry.partition(": ")
    if not sep:
        name, line = "", entry
    return {"path": name, "name": name, "line": line}


def _render_run(run: QueueRun) -> str:
    """The run as `bull queue run --no-tag` prints it (nothing is tagged inside a night)."""
    if not run.results:
        return "The merge queue is empty.\n"
    lines = [_render_result(result) for result in run.results]
    merged = sum(1 for r in run.results if r.outcome is Outcome.MERGED)
    lines.append(f"{merged} merged, {len(run.results) - merged} left in the queue")
    return "\n".join(lines) + "\n"


def _render_result(result: EntryResult) -> str:
    slug = result.slug
    detail = ", ".join(result.detail)
    if result.outcome is Outcome.MERGED:
        return f"merged {slug} ({(result.sha or '')[:7]}, not tagged yet)"
    if result.outcome is Outcome.FAILED:
        where = f" on {result.queue_branch}" if result.queue_branch else ""
        return f"failed {slug}{where}: {detail}"
    if result.outcome is Outcome.CONFLICT:
        return f"conflict {slug}: {detail}"
    return f"held {slug}: {detail}"
