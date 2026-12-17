"""`bull restart …` commands (feature auto-resume-after-usage-pause).

Thin wiring over `Restarts`; the provider is called only when a command runs. Refusals
(`RestartError`s) are raised for `cli.main` to report, never printed.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import TextIO

from bull.Modules.restart.Contracts import HandoffVerdict, PendingRestart, Restarts

_Run = Callable[[argparse.Namespace, TextIO], int]


def _local_today() -> date:
    """The local date today."""
    return datetime.now().astimezone().date()


#: Today's local date; looked up at call time so tests can pin it.
_today: Callable[[], date] = _local_today

_RESTART_NEXT = (
    "End your turn now: the session restarts with `/clear` and `/bull:resume`."
)
_STOP_NEXT = "Good point to start a fresh session; run `/bull:resume` there."


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    restarts: Callable[[Path | None], Restarts],
    out: TextIO,
    err: TextIO,
) -> None:
    """Add `restart` and its subcommands; `restarts` is called only when one runs."""
    parser = commands.add_parser("restart", help="Automatic session restarts")
    parser.add_argument("--json", action="store_true", help="Print the state as JSON")

    def run_status(args: argparse.Namespace, out: TextIO) -> int:
        pending = restarts(None).pending()
        if args.json:
            data = {"pending": None if pending is None else _as_json(pending)}
            out.write(json.dumps(data, indent=2) + "\n")
            return 0
        out.write(_as_text(pending))
        return 0

    parser.set_defaults(run=run_status)
    leaves = parser.add_subparsers(dest="restart_command")

    def run_handoff(args: argparse.Namespace, out: TextIO) -> int:
        result = restarts(None).handoff(args.reason)
        if result.verdict is HandoffVerdict.RESTART:
            out.write(f"RESTART: {result.reason}\n{_RESTART_NEXT}\n")
        else:
            out.write(f"STOP: {result.reason}\n{_STOP_NEXT}\n")
        return 0

    handoff = leaves.add_parser(
        "handoff", help="Record a restart at the end of the turn"
    )
    handoff.add_argument("reason", type=_reason, help="Why the session restarts")
    handoff.set_defaults(run=run_handoff)

    def run_run(args: argparse.Namespace, out: TextIO) -> int:
        out.write(restarts(args.app).run() + "\n")
        return 0

    run = leaves.add_parser("run", help="Restart the app's session now")
    run.add_argument(
        "--app", type=Path, default=None, help="The app folder (default: this one)"
    )
    run.set_defaults(run=run_run)


def _reason(text: str) -> str:
    """argparse type for the handoff reason: an empty one is a usage error (exit 2)."""
    if not text.strip():
        raise argparse.ArgumentTypeError("the reason must not be empty")
    return text


def _as_json(pending: PendingRestart) -> dict[str, str | None]:
    return {
        "kind": pending.kind.value,
        "reason": pending.reason,
        "since": pending.since.isoformat(),
        "at": None if pending.at is None else pending.at.isoformat(),
    }


def _as_text(pending: PendingRestart | None) -> str:
    if pending is None:
        return "nothing pending\n"
    text = f"{pending.kind.value} restart pending: {pending.reason}\n"
    if pending.at is not None:
        text += f"  at {_time(pending.at)}\n"
    return text


def _time(at: datetime) -> str:
    """Local HH:MM, with the date in front when `at` isn't today."""
    local = at.astimezone()
    if local.date() == _today():
        return local.strftime("%H:%M")
    return local.strftime("%Y-%m-%d %H:%M")
