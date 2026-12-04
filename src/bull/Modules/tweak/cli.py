"""`bull tweak …` commands (feature tweak-flow).

Thin wiring over `Tweaks`; the provider is called only when a command runs. Refusals
(`BullError`s) are raised for `cli.main` to report, never printed here.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence
from typing import TextIO

from bull.Modules.tweak.Contracts import TweakAccepted, TweakInfo, Tweaks

_Run = Callable[[argparse.Namespace, TextIO], int]


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    tweaks: Callable[[], Tweaks],
) -> None:
    """Add `tweak` and its subcommands; `tweaks` is called only when one runs."""
    parser = commands.add_parser(
        "tweak", help="Look-only rounds with no gates between them"
    )
    leaves = parser.add_subparsers(dest="tweak_command", required=True)

    def leaf(name: str, help_: str, run: _Run) -> argparse.ArgumentParser:
        sub = leaves.add_parser(name, help=help_)
        sub.set_defaults(run=run)
        return sub

    def run_start(args: argparse.Namespace, out: TextIO) -> int:
        info = tweaks().start(args.title, args.part)
        if info.slug is None:
            out.write(
                f"Tweak rounds open: the first build, on the trunk (part {info.part})\n"
            )
        else:
            out.write(
                f"Tweak rounds open: {info.slug} on feature/{info.slug}/main "
                f"(part {info.part})\n"
            )
        return 0

    start = leaf("start", "Open tweak rounds", run_start)
    start.add_argument("title", nargs="?", default=None, help="A stand-alone tweak")
    start.add_argument("--part", default=None, help="The part to tweak")

    def run_round(args: argparse.Namespace, out: TextIO) -> int:
        info = tweaks().round(args.what)
        out.write(f"Round {len(info.rounds)} committed.\n")
        out.write(_files("Touched", info.touched))
        return 0

    leaf("round", "Commit one round", run_round).add_argument(
        "what", help="What the round changed"
    )

    def run_undo(args: argparse.Namespace, out: TextIO) -> int:
        info = tweaks().undo()
        out.write(f"Undid the last round; {_rounds(info)} left.\n")
        out.write(_files("Touched", info.touched))
        return 0

    leaf("undo", "Put the look files back as before the last round", run_undo)

    def run_restart(args: argparse.Namespace, out: TextIO) -> int:
        info = tweaks().restart()
        out.write(f"Started over; {_rounds(info)} left.\n")
        return 0

    leaf("restart", "Put the look files back as when the rounds opened", run_restart)

    def run_accept(args: argparse.Namespace, out: TextIO) -> int:
        out.write(_accepted_text(tweaks().accept()))
        return 0

    leaf("accept", "Accept the rounds and reopen their units", run_accept)

    def run_discard(args: argparse.Namespace, out: TextIO) -> int:
        out.write(f"Discarded the tweak rounds of {_owner(tweaks().discard())}.\n")
        return 0

    leaf("discard", "Put everything back and close the rounds", run_discard)

    def run_status(args: argparse.Namespace, out: TextIO) -> int:
        info = tweaks().info()
        if args.json:
            json.dump(_status_json(info), out, indent=2)
            out.write("\n")
        elif info is None:
            out.write("No tweak rounds are open.\n")
        else:
            out.write(_status_text(info))
        return 0

    leaf("status", "The open rounds", run_status).add_argument(
        "--json", action="store_true", help="Print as JSON"
    )


def _owner(slug: str | None) -> str:
    """The feature slug, or "the first build" when there is none."""
    return slug if slug is not None else "the first build"


def _rounds(info: TweakInfo) -> str:
    count = len(info.rounds)
    return f"{count} round{'' if count == 1 else 's'}"


def _files(label: str, paths: Sequence[str]) -> str:
    if not paths:
        return f"{label}: none\n"
    return f"{label}:\n" + "".join(f"  {p}\n" for p in paths)


def _accepted_text(done: TweakAccepted) -> str:
    lines = [f"Accepted the tweak rounds of {_owner(done.slug)} (stage {done.stage})."]
    text = "\n".join(lines) + "\n" + _files("Touched", done.touched)
    if done.reopened:
        text += "Reopened:\n" + "".join(
            f"  {module}: {', '.join(f'unit {n}' for n in units)}\n"
            for module, units in done.reopened.items()
        )
    else:
        text += "Reopened: none\n"
    if done.outside_modules:
        text += _files("Outside modules", done.outside_modules)
    return text


def _status_text(info: TweakInfo) -> str:
    if info.slug is None:
        head = "Tweak in the first build"
    else:
        kind = "stand-alone" if info.standalone else "inside the feature"
        head = f"Tweak {info.slug} ({kind})"
    text = f"{head}, part {info.part}, started at {info.start[:7]}\n"
    if info.rounds:
        text += "Rounds:\n" + "".join(
            f"  {n}. {r.what}\n" for n, r in enumerate(info.rounds, start=1)
        )
    else:
        text += "Rounds: none\n"
    return text + _files("Touched", info.touched)


def _status_json(info: TweakInfo | None) -> dict[str, object]:
    if info is None:
        keys = ("slug", "part", "standalone", "start", "rounds", "touched")
        return {"open": False, **dict.fromkeys(keys)}
    return {
        "open": True,
        "slug": info.slug,
        "part": info.part,
        "standalone": info.standalone,
        "start": info.start,
        "rounds": [{"before": r.before, "what": r.what} for r in info.rounds],
        "touched": list(info.touched),
    }
