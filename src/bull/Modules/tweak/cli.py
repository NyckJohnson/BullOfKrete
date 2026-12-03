"""`bull tweak …` commands (feature tweak-flow).

Thin wiring over `Tweaks`; the provider is called only when a command runs. Refusals
(`BullError`s) are raised for `cli.main` to report, never printed here.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import TextIO

from bull.Modules.tweak.Contracts import Tweaks

_Run = Callable[[argparse.Namespace, TextIO], int]


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    tweaks: Callable[[], Tweaks],
) -> None:
    """Add `tweak` and its subcommands; `tweaks` is called only when one runs."""
    parser = commands.add_parser(
        "tweak", help="Look-only rounds with no gates between them"
    )
    leaves = parser.add_subparsers(dest="tweak_command")

    def not_implemented(name: str) -> _Run:
        def run(args: argparse.Namespace, out: TextIO) -> int:
            raise NotImplementedError(f"tweak cli.{name} (feature tweak-flow)")

        return run

    start = leaves.add_parser("start", help="Open tweak rounds")
    start.add_argument("title", nargs="?", default=None, help="A stand-alone tweak")
    start.add_argument("--part", default=None, help="The part to tweak")
    start.set_defaults(run=not_implemented("start"))

    round_ = leaves.add_parser("round", help="Commit one round")
    round_.add_argument("what", help="What the round changed")
    round_.set_defaults(run=not_implemented("round"))

    for name, help_ in (
        ("undo", "Put the look files back as before the last round"),
        ("restart", "Put the look files back as when the rounds opened"),
        ("accept", "Accept the rounds and reopen their units"),
        ("discard", "Put everything back and close the rounds"),
    ):
        leaves.add_parser(name, help=help_).set_defaults(run=not_implemented(name))

    status = leaves.add_parser("status", help="The open rounds")
    status.add_argument("--json", action="store_true", help="Print as JSON")
    status.set_defaults(run=not_implemented("status"))
