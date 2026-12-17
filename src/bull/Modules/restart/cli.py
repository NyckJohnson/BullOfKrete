"""`bull restart …` commands (feature auto-resume-after-usage-pause).

Thin wiring over `Restarts`; the provider is called only when a command runs.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from bull.Modules.restart.Contracts import Restarts


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    restarts: Callable[[Path | None], Restarts],
    out: TextIO,
    err: TextIO,
) -> None:
    """Add `restart` and its subcommands; `restarts` is called only when one runs."""
    raise NotImplementedError("register (feature auto-resume-after-usage-pause)")
