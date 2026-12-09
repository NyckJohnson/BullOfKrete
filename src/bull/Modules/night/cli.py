"""`bull night …` commands (feature night-run).

Thin wiring over `Night`, `NightReports` and `NightSession`; each provider is called only
when a command runs.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

from bull.Modules.night.Contracts import Night, NightReports, NightSession


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    night: Callable[[], Night],
    reports: Callable[[], NightReports],
    session: Callable[[], NightSession],
) -> None:
    """Add `night` and its subcommands; the providers are called only when one runs."""
    raise NotImplementedError("register (feature night-run)")
