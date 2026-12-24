"""`bull notify …` commands (feature phone-notifications).

Thin wiring over `NotifySetup`, `Relay`, `LiveRelayControl`, `NotifyStore` and `LiveOutbox`;
each provider is called only when a command runs. Refusals (`NotifyError`s) are raised for `cli.main` to report,
never printed. The bot token is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from bull.Modules.foundation.Contracts import Clock, Files, Layouts, Runner
from bull.Modules.notify.background import LiveRelayControl
from bull.Modules.notify.Contracts import AppDirectory, NotifyError
from bull.Modules.notify.outbox import LiveOutbox
from bull.Modules.notify.relay import Relay
from bull.Modules.notify.setup import NotifySetup
from bull.Modules.notify.store import NotifyStore
from bull.Modules.notify.telegram import LiveChatApi

_Run = Callable[[argparse.Namespace, TextIO], int]
_DEFAULT_BASE = "https://api.telegram.org"
_BASE_VARIABLE = "BULL_TELEGRAM_API"


def register(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    layouts: Callable[[], Layouts],
    files: Callable[[], Files],
    clock: Callable[[], Clock],
    directory: Callable[[], AppDirectory],
    runner: Callable[[], Runner],
    *,
    api_factory: Callable[[str, str], LiveChatApi] = LiveChatApi,
    environ: Mapping[str, str] | None = None,
    bull_argv: Callable[[], Sequence[str]] = lambda: [sys.executable, "-m", "bull"],
) -> None:
    """Add `notify` and its subcommands; the providers are called only when one runs.

    `api_factory(base_url, token)` builds the chat API. The base URL is
    `https://api.telegram.org`, or `BULL_TELEGRAM_API` from `environ` (default `os.environ`,
    read when a command runs). `bull_argv()` gives the command that runs bull, for the
    background relay control `stop` and `status` build.
    """
    parser = commands.add_parser("notify", help="Phone notifications through Telegram")
    leaves = parser.add_subparsers(dest="notify_command")

    def leaf(name: str, help_: str, run: _Run) -> argparse.ArgumentParser:
        sub = leaves.add_parser(name, help=help_)
        sub.set_defaults(run=run)
        return sub

    def api_for(token: str) -> LiveChatApi:
        env = os.environ if environ is None else environ
        return api_factory(env.get(_BASE_VARIABLE, _DEFAULT_BASE), token)

    def setup(out: TextIO) -> NotifySetup:
        lay, fil = layouts(), files()
        return NotifySetup(
            NotifyStore(lay, fil),
            api_for,
            LiveOutbox(lay, fil, clock()),
            directory(),
            out,
            sys.stderr,
            sys.stdin,
        )

    def run_setup(args: argparse.Namespace, out: TextIO) -> int:
        setup(out).run()
        return 0

    leaf("setup", "Connect a Telegram bot and group (guided)", run_setup)

    def run_relay(args: argparse.Namespace, out: TextIO) -> int:
        lay, fil = layouts(), files()
        store = NotifyStore(lay, fil)
        token = store.read_token()
        if store.read_config() is None or token is None:
            raise NotifyError(
                "phone notifications aren't set up", "run `bull notify setup`"
            )
        relay = Relay(
            store,
            api_for(token),
            LiveOutbox(lay, fil, clock()),
            directory(),
            runner(),
            clock(),
            out,
            sys.stderr,
            pid_file=_pid_file(lay),
        )
        return relay.run()

    leaf("relay", "Send notices and type replies until stopped (foreground)", run_relay)

    def run_test(args: argparse.Namespace, out: TextIO) -> int:
        path = Path.cwd() if args.path is None else args.path
        setup(out).test(path)
        return 0

    leaf("test", "Send a test message to this app's topic", run_test).add_argument(
        "path", nargs="?", type=Path, default=None
    )

    def control() -> LiveRelayControl:
        return LiveRelayControl(layouts(), files(), clock(), bull_argv())

    def run_stop(args: argparse.Namespace, out: TextIO) -> int:
        pid = control().stop()
        if pid is None:
            out.write("no relay is running\n")
        else:
            out.write(f"relay stopped (pid {pid})\n")
        return 0

    leaf("stop", "Stop the running relay", run_stop)

    def run_status(args: argparse.Namespace, out: TextIO) -> int:
        lay, fil, clo = layouts(), files(), clock()
        config = NotifyStore(lay, fil).read_config()
        outbox = LiveOutbox(lay, fil, clo)
        pid = _relay_pid(fil, lay) if outbox.relay_running() else None
        last_log = (
            LiveRelayControl(lay, fil, clo, bull_argv()).last_log_line()
            if pid is None
            else None
        )
        waiting = len(outbox.pending())
        topics = 0 if config is None else len(config.topics)
        if args.json:
            data = {
                "configured": config is not None,
                "bot": None if config is None else config.bot,
                "chat": None if config is None else config.chat,
                "relay": None if pid is None else {"pid": pid},
                "outbox": waiting,
                "topics": topics,
                "last_log": last_log,
            }
            out.write(json.dumps(data, indent=2) + "\n")
            return 0
        if config is None:
            out.write("phone notifications: not set up\n")
            out.write("group: none\n")
        else:
            out.write(f"phone notifications: set up, bot {config.bot}\n")
            out.write(f"group: {config.chat} ({topics} app topics)\n")
        if pid is not None:
            out.write(f"relay: running (pid {pid})\n")
        elif last_log is not None:
            out.write(f"relay: none (last log: {last_log})\n")
        else:
            out.write("relay: none\n")
        out.write(f"outbox: {waiting} notices waiting\n")
        return 0

    leaf("status", "The notification state", run_status).add_argument(
        "--json", action="store_true", help="Print the state as JSON"
    )


def _pid_file(layouts: Layouts) -> Path:
    """`<user data dir>/notify/relay.pid`."""
    return layouts.user_data_dir() / "notify" / "relay.pid"


def _relay_pid(files: Files, layouts: Layouts) -> int | None:
    """The pid relay.pid names, or None when it can't be read as a number."""
    text = files.read_text(_pid_file(layouts))
    raw = "" if text is None else text.strip()
    return int(raw) if raw.isascii() and raw.isdigit() else None
