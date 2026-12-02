"""`bull queue …` commands.

Thin wiring over `MergeQueue`; the provider is called only when a command runs. Refusals
(`BullError`s) are raised for `cli.main` to report, never printed here.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import TextIO

from bull.Modules.mergequeue.Contracts import (
    MergeQueue,
    Outcome,
    QueueEntry,
    QueueRun,
)

_Run = Callable[[argparse.Namespace, TextIO], int]
_EMPTY = "The merge queue is empty."


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    queue: Callable[[], MergeQueue],
) -> None:
    """Add `queue` and its subcommands; `queue` is called only when one runs."""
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
        result = provider.run(args.slug)
        if args.json:
            out.write(json.dumps(_run_json(result), indent=2) + "\n")
        else:
            out.write(provider.render(result))
        merged = all(r.outcome is Outcome.MERGED for r in result.results)
        return 0 if merged else 1

    run = leaf("run", "Test and merge the queued features onto the trunk", run_run)
    run.add_argument("slug", nargs="?", default=None)
    run.add_argument("--json", action="store_true", help="Print the run as JSON")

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
        ]
    }
