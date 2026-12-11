"""`bull queue …` commands.

Thin wiring over `MergeQueue`; the provider is called only when a command runs. Refusals
(`BullError`s) are raised for `cli.main` to report, never printed here.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from bull.Modules.mergequeue.Contracts import (
    MergeQueue,
    Outcome,
    PushOutcome,
    PushResult,
    QueueEntry,
    QueueRun,
    QueueSchedule,
    ScheduleInfo,
    TrunkPusher,
)

_Run = Callable[[argparse.Namespace, TextIO], int]
_EMPTY = "The merge queue is empty."


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    queue: Callable[[], MergeQueue],
    schedule: Callable[[], QueueSchedule],
    app_root: Callable[[], Path] = Path.cwd,
    pusher: Callable[[], TrunkPusher] | None = None,
) -> None:
    """Add `queue` and its subcommands; the providers are called only when one runs.

    `app_root` gives the app's root folder for `queue schedule on|off` and `queue push`
    (default: the current folder; the caller passes the app it found, refusing when there is
    none). `queue push` is registered only when `pusher` is given.
    """
    parser = commands.add_parser("queue", help="The merge queue")
    parser.add_argument("--json", action="store_true", help="Print the queue as JSON")
    leaves = parser.add_subparsers(dest="queue_command")

    def leaf(name: str, help_: str, run: _Run) -> argparse.ArgumentParser:
        sub = leaves.add_parser(name, help=help_)
        sub.set_defaults(run=run)
        return sub

    def run_list(args: argparse.Namespace, out: TextIO) -> int:
        entries = queue().entries()
        if args.json:
            data = [
                {
                    "position": e.position,
                    "slug": e.slug,
                    "title": e.title,
                    "branch": e.branch,
                    "from": e.base,
                }
                for e in entries
            ]
            out.write(json.dumps({"entries": data}, indent=2) + "\n")
            return 0
        if not entries:
            out.write(_EMPTY + "\n")
            return 0
        width = max(len(e.slug) for e in entries)
        from_width = max(len(e.base or "-") for e in entries)
        for e in entries:
            base = e.base or "-"
            out.write(
                f"{e.position:>3}  {e.slug:<{width}}  {base:<{from_width}}  {e.title}\n"
            )
        return 0

    parser.set_defaults(run=run_list)

    def run_move(args: argparse.Namespace, out: TextIO) -> int:
        provider = queue()
        provider.move(args.slug, args.position)
        out.write(
            f"Moved {args.slug} to position {args.position} in the merge queue.\n"
        )
        out.writelines(
            f"{slug} still runs after its base {base}\n"
            for slug, base in _before_their_base(provider.entries())
        )
        return 0

    move = leaf("move", "Move a queued feature to a position", run_move)
    move.add_argument("slug")
    move.add_argument("position", type=int)

    def run_remove(args: argparse.Namespace, out: TextIO) -> int:
        held = queue().remove(args.slug)
        out.write(
            f"Removed {args.slug} from the merge queue (abandoned; its branch is kept).\n"
        )
        if held:
            out.write(f"Now held, their base left the queue: {', '.join(held)}\n")
        out.write(f"bring it back with `bull queue fix {args.slug}`\n")
        return 0

    remove = leaf("remove", "Take a feature out of the merge queue", run_remove)
    remove.add_argument("slug")

    def run_run(args: argparse.Namespace, out: TextIO) -> int:
        provider = queue()
        result = (
            provider.run(args.slug, False) if args.no_tag else provider.run(args.slug)
        )
        if args.json:
            out.write(json.dumps(_run_json(result), indent=2) + "\n")
        else:
            out.write(provider.render(result))
        merged = all(r.outcome is Outcome.MERGED for r in result.results)
        push_failed = result.push is not None and _failed(result.push)
        return 0 if merged and not push_failed else 1

    run = leaf("run", "Test and merge the queued features onto the trunk", run_run)
    run.add_argument("slug", nargs="?", default=None)
    run.add_argument("--json", action="store_true", help="Print the run as JSON")
    run.add_argument(
        "--no-tag",
        action="store_true",
        help="Merge without making the feature/<slug>/accepted tags (the night run)",
    )

    def run_fix(args: argparse.Namespace, out: TextIO) -> int:
        result = queue().fix(args.slug)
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

    fix = leaf("fix", "Reopen a queued feature to fix it", run_fix)
    fix.add_argument("slug")

    def run_schedule(args: argparse.Namespace, out: TextIO) -> int:
        provider = schedule()
        if args.switch == "on":
            info = provider.on(app_root())
        elif args.switch == "off":
            info = provider.off(app_root())
        else:
            info = provider.show()
        if args.json:
            out.write(json.dumps(_schedule_json(info), indent=2) + "\n")
        else:
            out.write(_render_schedule(info))
        return 0

    sched = leaf(
        "schedule", "Show the night run, or opt this app in or out", run_schedule
    )
    sched.add_argument("switch", nargs="?", choices=("on", "off"), default=None)
    sched.add_argument("--json", action="store_true", help="Print the schedule as JSON")

    if pusher is None:
        return
    push_provider = pusher

    def run_push(args: argparse.Namespace, out: TextIO) -> int:
        # By hand, whatever `push.enabled` says; no lock: it pushes refs, not the tree.
        provider = push_provider()
        result = provider.push(app_root())
        if args.json:
            out.write(json.dumps(_push_json(result), indent=2) + "\n")
        else:
            out.write(provider.render(result).rstrip("\n") + "\n")
        return 1 if _failed(result) else 0

    push = leaf("push", "Push the trunk and the accepted tags to its remote", run_push)
    push.add_argument("--json", action="store_true", help="Print the push as JSON")


def _before_their_base(entries: list[QueueEntry]) -> list[tuple[str, str]]:
    """`(slug, base)` for each entry listed before a base that is still in the queue."""
    position = {e.slug: e.position for e in entries}
    return [
        (e.slug, e.base)
        for e in entries
        if e.base is not None and e.base in position and position[e.base] > e.position
    ]


def _run_json(run: QueueRun) -> dict[str, object]:
    return {
        "results": [
            {
                "slug": r.slug,
                "outcome": r.outcome.value,
                "queue_branch": r.queue_branch,
                "sha": r.sha,
                "detail": list(r.detail),
            }
            for r in run.results
        ],
        "push": None if run.push is None else _push_json(run.push),
    }


def _failed(result: PushResult) -> bool:
    return result.outcome is PushOutcome.FAILED


def _push_json(result: PushResult) -> dict[str, object]:
    return {
        "outcome": result.outcome.value,
        "remote": result.remote,
        "refs": list(result.refs),
        "detail": list(result.detail),
    }


def _render_schedule(info: ScheduleInfo) -> str:
    lines = [
        f"night run at {info.hour:02d}:00, no new work from {info.stop_at:02d}:00",
        *(str(app) for app in info.apps),
    ]
    if not info.apps:
        lines.append("no app takes part")
        if not info.installed:
            lines.append("launchd job not installed")
    return "\n".join(lines) + "\n"


def _schedule_json(info: ScheduleInfo) -> dict[str, object]:
    return {
        "hour": info.hour,
        "stop_at": info.stop_at,
        "apps": [str(app) for app in info.apps],
        "installed": info.installed,
    }
