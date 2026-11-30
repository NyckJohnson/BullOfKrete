"""`bull queue …` commands.

Thin wiring over `MergeQueue`; the provider is called only when a command runs.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

from bull.Modules.mergequeue.Contracts import MergeQueue


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    queue: Callable[[], MergeQueue],
) -> None:
    """Add `queue` and its subcommands; `queue` is called only when one runs."""
    raise NotImplementedError("register (feature merge-queue-and-night-run)")
