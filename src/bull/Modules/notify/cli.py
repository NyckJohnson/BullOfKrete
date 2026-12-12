"""`bull notify …` commands (feature phone-notifications)."""

from __future__ import annotations

import argparse


def register(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add `notify` and its subcommands; the code-writer adds the providers it needs."""
    raise NotImplementedError("register (feature phone-notifications)")
