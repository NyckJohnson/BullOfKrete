"""Journey 24: open starts the relay (feature bull-open-starts-the-telegram-relay).

Once phone notifications are set up, ``bull open`` starts ``bull notify relay`` in the background,
so Dana never has to keep a second terminal open for it. Journey 22's stand-in Telegram Bot API
plays Telegram (``BULL_TELEGRAM_API``); XDG folders are temporary. Every relay a test starts in
the background is stopped in teardown.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.journey.test_j22_phone_notifications import (  # noqa: F401
    DASH,
    LAST_MESSAGE,
    Phone,
    phone,
    wait_for,
)

STARTED = re.compile(r"Telegram relay started \(pid (\d+)\); log: (.+)")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill_background_relays(world: Phone) -> None:
    """Teardown: stop the relay through bull, then kill whatever pid file is left."""
    world.run("notify", "stop")
    for pid_file in world.data_home.rglob("relay.pid"):
        text = pid_file.read_text(encoding="utf-8", errors="replace").strip()
        if text.isdigit() and _pid_alive(int(text)):
            try:
                os.kill(int(text), signal.SIGKILL)
            except OSError:
                pass


@pytest.fixture
def world(phone: Phone) -> Iterator[Phone]:  # noqa: F811
    phone.init_app()
    try:
        yield phone
    finally:
        _kill_background_relays(phone)


@pytest.fixture
def connected(world: Phone) -> Phone:
    """``tally`` initialised and the bot connected (``bull notify setup`` done)."""
    world.setup()
    return world


def open_print(
    world: Phone, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return world.run("open", "--print-command", cwd=cwd or world.app)


def relay_pid(world: Phone) -> int | None:
    relay = world.status_json()["relay"]
    return None if relay is None else int(relay["pid"])


def test_open_starts_the_relay_and_notify_stop_ends_it(connected: Phone) -> None:
    world = connected
    assert world.status_json()["relay"] is None

    first = open_print(world)
    assert first.returncode == 0, f"{first.stdout}{first.stderr}"
    # stdout holds only the command, as before.
    assert first.stdout.strip() and len(first.stdout.strip().splitlines()) == 1
    assert "Telegram relay started" not in first.stdout
    found = STARTED.search(first.stderr)
    assert found, first.stderr
    pid = int(found.group(1))
    log_path = Path(found.group(2).strip())
    assert log_path.name == "relay.log"
    assert log_path.parent.name == "notify"
    assert str(world.data_home) in str(log_path)

    status = world.status_json()
    assert status["relay"] == {"pid": pid}
    wait_for(
        lambda: (
            log_path.exists()
            and "relay running; Ctrl-C stops" in log_path.read_text(errors="replace")
        ),
        "the relay's banner in relay.log",
    )

    # A second open finds the relay running: nothing on stderr, the same pid.
    second = open_print(world)
    assert second.returncode == 0, f"{second.stdout}{second.stderr}"
    assert second.stderr == ""
    assert second.stdout.strip() == first.stdout.strip()
    assert relay_pid(world) == pid

    # The background relay does the relay's job.
    world.run_ok("status", "asking", "approve the memo", cwd=world.app)
    world.stop()
    wait_for(lambda: world.server.topics() != [], "createForumTopic")
    assert [c.get("name") for c in world.server.calls_to("createForumTopic")] == [
        "tally"
    ]
    thread = world.server.topics()[0]
    wait_for(lambda: bool(world.server.texts(thread)), "the notice in the topic")
    notice = world.server.texts(thread)[0]
    assert notice.startswith(f"tally {DASH} asks: approve the memo")
    assert LAST_MESSAGE in notice

    stopped = world.run("notify", "stop")
    assert stopped.returncode == 0, f"{stopped.stdout}{stopped.stderr}"
    assert f"relay stopped (pid {pid})" in stopped.stdout + stopped.stderr
    assert not _pid_alive(pid) or _wait_gone(pid)
    status = world.status_json()
    assert status["relay"] is None
    assert status["last_log"] == "relay stopped"


def _wait_gone(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_open_notify_stop_with_no_relay_says_so(connected: Phone) -> None:
    done = connected.run("notify", "stop")
    assert done.returncode == 0, f"{done.stdout}{done.stderr}"
    assert "no relay is running" in done.stdout + done.stderr
    assert connected.status_json()["relay"] is None


def test_open_before_setup_starts_no_relay(world: Phone) -> None:
    done = open_print(world)
    assert done.returncode == 0, f"{done.stdout}{done.stderr}"
    assert done.stdout.strip()
    assert done.stderr == ""
    status = json.loads(world.run_ok("notify", "status", "--json").stdout)
    assert status["configured"] is False
    assert status["relay"] is None


def test_open_relay_refused_token_stops_itself_and_next_open_restarts_it(
    connected: Phone,
) -> None:
    world = connected
    first = open_print(world)
    assert first.returncode == 0, f"{first.stdout}{first.stderr}"
    found = STARTED.search(first.stderr)
    assert found, first.stderr
    old_pid = int(found.group(1))

    # Telegram stops accepting the token while the relay runs: the relay ends on its own.
    world.server.refuse_token = True
    wait_for(lambda: relay_pid(world) is None, "the relay to stop on its own", 30)
    text = world.run_ok("notify", "status").stdout
    assert re.search(
        r"relay: none \(last log: .*the bot token was refused.*\)", text
    ), text

    # Telegram accepts the token again: the next open starts a new relay.
    world.server.refuse_token = False
    again = open_print(world)
    assert again.returncode == 0, f"{again.stdout}{again.stderr}"
    restarted = STARTED.search(again.stderr)
    assert restarted, again.stderr
    new_pid = int(restarted.group(1))
    assert new_pid != old_pid
    assert relay_pid(world) == new_pid


def test_open_that_fails_its_checks_starts_no_relay(
    connected: Phone, tmp_path: Path
) -> None:
    plain = tmp_path / "not-an-app"
    plain.mkdir()
    done = open_print(connected, cwd=plain)
    assert done.returncode != 0
    assert STARTED.search(done.stdout + done.stderr) is None
    assert connected.status_json()["relay"] is None
    assert not list(connected.data_home.rglob("relay.pid"))
