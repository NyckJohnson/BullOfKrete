"""Journey 22: phone notifications (feature phone-notifications).

Dana connects a Telegram bot, starts the relay and gets notices of her app's sessions on her phone;
her replies are typed into the app's tmux session. A stand-in Telegram Bot API (an HTTP server on
127.0.0.1, reached through ``BULL_TELEGRAM_API``) plays Telegram. tmux runs on a private socket
folder (``TMUX_TMPDIR``), so the developer's own tmux sessions are never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from tests.journey.conftest import BullRunner, bull_executable

TOKEN = "555:journey-secret-token"
BOT = "tally_bull_bot"
CHAT = -100
OWNER = 42
DASH = "—"
RELAY_BANNER = "relay running; Ctrl-C stops"
LAST_MESSAGE = "Here is the memo diff…"


# --------------------------------------------------------------------------------------------
# The stand-in Telegram Bot API
# --------------------------------------------------------------------------------------------


class StandInTelegram(ThreadingHTTPServer):
    """A tiny Telegram Bot API the test controls: it records every call and queues updates."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.lock = threading.Lock()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.updates: list[dict[str, Any]] = []
        self.next_update = 1
        self.next_thread = 100
        self.next_message = 1
        self.max_offset = 0
        self.refuse_token = False
        self.down = False
        self.rate_limited = False
        self.rate_limit_hits = 0
        self.dead_threads: set[int] = set()
        self.created_threads: list[int] = []
        self.thread_started = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread_started.start()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Dropped connections are expected (``down``); stay quiet."""

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def stop(self) -> None:
        self.shutdown()
        self.server_close()

    # -- what the test plays -------------------------------------------------------------

    def say(
        self,
        text: str,
        sender: int = OWNER,
        thread: int | None = None,
        name: str = "Dana",
    ) -> None:
        """Queue a group message from ``sender`` (in ``thread``, or the main thread)."""
        message: dict[str, Any] = {
            "message_id": 0,
            "date": int(time.time()),
            "from": {"id": sender, "is_bot": False, "first_name": name},
            "chat": {
                "id": CHAT,
                "type": "supergroup",
                "title": "Tally Group",
                "is_forum": True,
            },
            "text": text,
        }
        if thread is not None:
            message["message_thread_id"] = thread
            message["is_topic_message"] = True
        with self.lock:
            message["message_id"] = self.next_message
            self.next_message += 1
            self.updates.append({"update_id": self.next_update, "message": message})
            self.next_update += 1

    # -- what the test reads -------------------------------------------------------------

    def calls_to(self, method: str) -> list[dict[str, Any]]:
        with self.lock:
            return [body for name, body in self.calls if name == method]

    def texts(self, thread: int | None = None) -> list[str]:
        """The text of every message sent to ``thread`` (None: the group's main thread)."""
        return [
            str(body.get("text", ""))
            for body in self.calls_to("sendMessage")
            if body.get("message_thread_id") == thread
        ]

    def all_texts(self) -> list[tuple[int | None, str]]:
        return [
            (body.get("message_thread_id"), str(body.get("text", "")))
            for body in self.calls_to("sendMessage")
        ]

    def topics(self) -> list[int]:
        """Thread ids handed out by ``createForumTopic``, in order."""
        with self.lock:
            return list(self.created_threads)


class _Handler(BaseHTTPRequestHandler):
    server: StandInTelegram

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the test output quiet."""

    def _reply(self, payload: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _fail(self, code: int, description: str) -> None:
        self._reply({"ok": False, "error_code": code, "description": description}, code)

    def do_GET(self) -> None:
        self.do_POST()

    def do_POST(self) -> None:
        srv = self.server
        if srv.down:
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        parsed = urlparse(self.path)
        method = parsed.path.rsplit("/", 1)[-1]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode() if length else ""
        body: dict[str, Any] = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        if raw:
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    body.update(loaded)
            except json.JSONDecodeError:
                body.update({k: v[-1] for k, v in parse_qs(raw).items()})
        # Numbers sent as form fields arrive as strings; normalise the ones the test compares.
        for key in ("chat_id", "message_thread_id", "offset", "user_id"):
            if isinstance(body.get(key), str):
                try:
                    body[key] = int(body[key])
                except ValueError:
                    pass
        with srv.lock:
            srv.calls.append((method, body))
        if srv.refuse_token:
            self._fail(401, "Unauthorized")
            return
        handler = getattr(self, f"_m_{method}", None)
        if handler is None:
            self._fail(404, f"Not Found: {method}")
            return
        handler(body)

    # -- the Bot API methods bull uses ---------------------------------------------------

    def _m_getMe(self, body: dict[str, Any]) -> None:
        self._reply(
            {
                "ok": True,
                "result": {
                    "id": 555,
                    "is_bot": True,
                    "first_name": "Bull",
                    "username": BOT,
                },
            }
        )

    def _m_getUpdates(self, body: dict[str, Any]) -> None:
        srv = self.server
        offset = int(body.get("offset") or 0)
        with srv.lock:
            srv.max_offset = max(srv.max_offset, offset)
            # Like Telegram: an offset confirms (drops) every earlier update.
            srv.updates = [u for u in srv.updates if u["update_id"] >= offset]
        deadline = (
            time.monotonic() + 0.5
        )  # a short "long poll", whatever timeout bull asks for
        while True:
            with srv.lock:
                due = [u for u in srv.updates if u["update_id"] >= offset]
            if due or time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        self._reply({"ok": True, "result": due})

    def _m_getChat(self, body: dict[str, Any]) -> None:
        self._reply(
            {
                "ok": True,
                "result": {
                    "id": CHAT,
                    "type": "supergroup",
                    "title": "Tally Group",
                    "is_forum": True,
                },
            }
        )

    def _m_getChatMember(self, body: dict[str, Any]) -> None:
        user = int(body.get("user_id") or 0)
        self._reply(
            {
                "ok": True,
                "result": {
                    "status": "administrator",
                    "can_manage_topics": True,
                    "user": {"id": user, "is_bot": user == 555, "first_name": "Bull"},
                },
            }
        )

    def _m_createForumTopic(self, body: dict[str, Any]) -> None:
        srv = self.server
        with srv.lock:
            thread = srv.next_thread
            srv.next_thread += 1
            srv.created_threads.append(thread)
        self._reply(
            {
                "ok": True,
                "result": {
                    "message_thread_id": thread,
                    "name": body.get("name"),
                    "icon_color": 7322096,
                },
            }
        )

    def _m_sendMessage(self, body: dict[str, Any]) -> None:
        srv = self.server
        thread = body.get("message_thread_id")
        if thread in srv.dead_threads:
            # Telegram's answer for a deleted topic; the call is not recorded as delivered.
            with srv.lock:
                srv.calls.pop()
            self._fail(400, "Bad Request: message thread not found")
            return
        if srv.rate_limited:
            # Telegram's flood control: not delivered, so the call is not recorded as a send.
            with srv.lock:
                srv.calls.pop()
                srv.rate_limit_hits += 1
            self._reply(
                {
                    "ok": False,
                    "error_code": 429,
                    "description": "Too Many Requests: retry after 1",
                    "parameters": {"retry_after": 1},
                },
                429,
            )
            return
        with srv.lock:
            number = srv.next_message
            srv.next_message += 1
        self._reply(
            {
                "ok": True,
                "result": {
                    "message_id": number,
                    "date": int(time.time()),
                    "chat": {"id": CHAT, "type": "supergroup", "title": "Tally Group"},
                    "text": body.get("text", ""),
                },
            }
        )


# --------------------------------------------------------------------------------------------
# The journey's world: environment, app, relay, tmux
# --------------------------------------------------------------------------------------------


def wait_for(
    check: Callable[[], bool], what: str, timeout: float = 20.0, interval: float = 0.05
) -> None:
    """Poll ``check`` until true; fail with ``what`` after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(interval)
    assert check(), f"timed out after {timeout}s waiting for {what}"


class Phone:
    """Everything a phone-notification journey needs, cleaned up by the fixture."""

    def __init__(
        self,
        bull: BullRunner,
        tmp_path: Path,
        base_env: dict[str, str],
        server: StandInTelegram,
        tmux: str | None,
        socket_dir: str,
    ) -> None:
        self.bull = bull
        self.tmp_path = tmp_path
        self.server = server
        self.tmux = tmux
        self.config_home = tmp_path / "xdg-config"
        self.data_home = tmp_path / "xdg-data"
        self.config_home.mkdir()
        self.data_home.mkdir()
        path_dirs = base_env["PATH"].split(os.pathsep)
        if tmux is not None:
            tools = tmp_path / "tmux-bin"
            tools.mkdir()
            (tools / "tmux").symlink_to(tmux)
            path_dirs.insert(0, str(tools))
        self.env = {
            **base_env,
            "PATH": os.pathsep.join(path_dirs),
            "XDG_CONFIG_HOME": str(self.config_home),
            "XDG_DATA_HOME": str(self.data_home),
            "BULL_TELEGRAM_API": server.url,
            "TMUX_TMPDIR": socket_dir,
        }
        self.env.pop("TMUX", None)
        self.env.pop("BULL_NIGHT_RECORD", None)
        self.relays: list[subprocess.Popen[str]] = []
        self.relay_out: dict[int, Path] = {}
        self.sessions: list[str] = []
        self.app = tmp_path / "tally"

    # -- bull ----------------------------------------------------------------------------

    def run(
        self, *args: str, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.bull(*args, cwd=cwd or self.tmp_path, stdin=stdin, env=self.env)

    def run_ok(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        done = self.run(*args, cwd=cwd)
        assert done.returncode == 0, (
            f"bull {' '.join(args)}: {done.stdout}{done.stderr}"
        )
        return done

    def init_app(self) -> Path:
        self.run_ok("init", str(self.app))
        return self.app

    def hook(self, name: str, payload: dict[str, Any]) -> None:
        body = {"cwd": str(self.app), **payload}
        done = self.run("hook", name, cwd=self.app, stdin=json.dumps(body))
        assert done.returncode == 0, f"bull hook {name}: {done.stdout}{done.stderr}"

    def stop(self, last: str = LAST_MESSAGE) -> None:
        self.hook(
            "stop",
            {
                "hook_event_name": "Stop",
                "last_assistant_message": last,
                "session_id": "s1",
            },
        )

    def human_reply(self, prompt: str = "go") -> None:
        self.hook(
            "human-reply", {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
        )

    def status_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = json.loads(
            self.run_ok("notify", "status", "--json").stdout
        )
        return payload

    def setup(self) -> subprocess.CompletedProcess[str]:
        """Queue Dana's group message, then run ``bull notify setup`` with the token on stdin."""
        self.server.say("hello bot")
        done = self.run("notify", "setup", stdin=TOKEN + "\ny\n")
        assert done.returncode == 0, f"notify setup: {done.stdout}{done.stderr}"
        return done

    # -- relay ---------------------------------------------------------------------------

    def start_relay(self) -> subprocess.Popen[str]:
        out = self.tmp_path / f"relay-{len(self.relays)}.log"
        sink = out.open("w")
        proc = subprocess.Popen(
            [bull_executable(), "notify", "relay"],
            cwd=self.tmp_path,
            env=self.env,
            stdout=sink,
            stderr=subprocess.STDOUT,
            text=True,
        )
        sink.close()
        self.relays.append(proc)
        self.relay_out[proc.pid] = out
        wait_for(
            lambda: RELAY_BANNER in self.relay_log(proc) or proc.poll() is not None,
            "the relay banner",
        )
        assert proc.poll() is None, f"relay exited early: {self.relay_log(proc)}"
        assert RELAY_BANNER in self.relay_log(proc)
        return proc

    def relay_log(self, proc: subprocess.Popen[str]) -> str:
        return self.relay_out[proc.pid].read_text(encoding="utf-8", errors="replace")

    # -- tmux ----------------------------------------------------------------------------

    def require_tmux(self) -> str:
        if self.tmux is None:
            pytest.skip("tmux is not installed")
        return self.tmux

    def tmux_run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.require_tmux(), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def session_name(self) -> str:
        apps = json.loads(self.run_ok("apps", "--json").stdout)["apps"]
        entry = next(a for a in apps if a["path"] == str(self.app.resolve()))
        return str(entry["tmux_session"])

    def start_session(self) -> str:
        """Start the app's tmux session running ``cat`` (what the journey says)."""
        name = self.session_name()
        started = self.tmux_run(
            "new-session", "-d", "-s", name, "-c", str(self.app), "cat"
        )
        assert started.returncode == 0, started.stderr
        self.sessions.append(name)
        return name

    def kill_session(self, name: str) -> None:
        self.tmux_run("kill-session", "-t", f"={name}")

    def pane(self, name: str) -> str:
        return self.tmux_run("capture-pane", "-p", "-t", f"={name}:").stdout

    # -- topics --------------------------------------------------------------------------

    def open_topic(self) -> int:
        """Make the relay create tally's topic (via a stop notice); return its thread id."""
        known = len(self.server.topics())
        self.stop()
        wait_for(lambda: len(self.server.topics()) > known, "the topic to be created")
        thread = self.server.topics()[-1]
        wait_for(
            lambda: any(
                t.startswith(f"tally {DASH}") for t in self.server.texts(thread)
            ),
            "the notice in the topic",
        )
        return thread

    def close(self) -> None:
        for proc in self.relays:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
        if self.tmux is not None:
            subprocess.run(
                [self.tmux, "kill-server"],
                env=self.env,
                capture_output=True,
                check=False,
            )


@pytest.fixture
def phone(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> Iterator[Phone]:
    server = StandInTelegram()
    # Socket paths are length-limited, so keep the tmux folder short.
    socket_dir = tempfile.mkdtemp(prefix="bj22")
    world = Phone(bull, tmp_path, journey_env, server, shutil.which("tmux"), socket_dir)
    try:
        yield world
    finally:
        world.close()
        server.stop()
        shutil.rmtree(socket_dir, ignore_errors=True)


@pytest.fixture
def tally_phone(phone: Phone) -> Phone:
    """A phone world with ``tally`` initialised and the bot connected (setup done)."""
    phone.init_app()
    phone.setup()
    return phone


# --------------------------------------------------------------------------------------------
# Journey 22
# --------------------------------------------------------------------------------------------


def test_phone_notifications_setup_relay_notice_and_reply(phone: Phone) -> None:
    phone.require_tmux()
    app = phone.init_app()

    # Dana connects the bot: the stand-in has her message from the supergroup waiting.
    phone.server.say("hello bot")
    done = phone.run("notify", "setup", stdin=TOKEN + "\ny\n")
    assert done.returncode == 0, f"{done.stdout}{done.stderr}"
    out = done.stdout + done.stderr
    assert "use these?" in out
    assert BOT in out
    assert "Tally Group" in out
    assert "Dana" in out
    assert TOKEN not in out
    assert "bull is connected" in phone.server.texts(None)
    assert phone.server.calls_to("getMe")
    assert phone.server.max_offset >= 2, "setup must confirm the updates it read"

    status = phone.status_json()
    assert status["configured"] is True
    assert status["relay"] is None
    assert status["outbox"] == 0

    # Without a relay a Stop sends nothing and the outbox stays empty.
    phone.stop()
    assert phone.status_json()["outbox"] == 0
    assert phone.server.topics() == []
    assert phone.server.texts(None) == ["bull is connected"]

    # The relay starts, with tally's tmux session running `cat`.
    relay = phone.start_relay()
    assert phone.status_json()["relay"]["pid"] == relay.pid
    session = phone.start_session()

    phone.run_ok("status", "asking", "approve the memo", cwd=app)
    phone.stop()
    wait_for(lambda: phone.server.topics() != [], "createForumTopic")
    create = phone.server.calls_to("createForumTopic")
    assert [c.get("name") for c in create] == ["tally"]
    thread = phone.server.topics()[0]
    wait_for(lambda: bool(phone.server.texts(thread)), "the notice in the topic")
    notice = phone.server.texts(thread)[0]
    assert notice.startswith(f"tally {DASH} asks: approve the memo")
    assert LAST_MESSAGE in notice
    assert phone.status_json()["topics"] == 1

    # Dana's reply in the topic is typed into the session and acknowledged.
    phone.server.say("approved", thread=thread)
    wait_for(
        lambda: "sent to tally" in phone.server.texts(thread),
        "the 'sent to tally' answer",
    )
    wait_for(lambda: "approved" in phone.pane(session), "'approved' in the tmux pane")

    # Ctrl-C stops the relay cleanly.
    relay.send_signal(signal.SIGINT)
    assert relay.wait(timeout=15) == 0, phone.relay_log(relay)
    assert phone.status_json()["relay"] is None
    assert TOKEN not in phone.relay_log(relay)


def test_phone_notifications_other_account_is_ignored(tally_phone: Phone) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()
    thread = phone.open_topic()
    before = len(phone.server.all_texts())

    phone.server.say("intruder text", sender=7, name="Eve", thread=thread)
    phone.server.say(
        "owner text", thread=thread
    )  # handled after the intruder's, in order
    wait_for(
        lambda: "sent to tally" in phone.server.texts(thread), "the owner's answer"
    )
    wait_for(lambda: "owner text" in phone.pane(session), "the owner's text typed")

    assert "intruder text" not in phone.pane(session)
    # The only answer in the whole group since is the owner's "sent to tally".
    assert [t for _, t in phone.server.all_texts()[before:]] == ["sent to tally"]


def test_phone_notifications_dash_and_semicolon_replies_are_typed_as_written(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()
    thread = phone.open_topic()

    phone.server.say("-1 apples", thread=thread)
    wait_for(
        lambda: phone.server.texts(thread).count("sent to tally") == 1,
        "the answer to '-1 apples'",
    )
    wait_for(lambda: "-1 apples" in phone.pane(session), "'-1 apples' in the pane")

    # Claude Code would now work on the reply and go idle again (its hooks fire).
    phone.human_reply("-1 apples")
    phone.stop("handled it")

    phone.server.say("done;", thread=thread)
    wait_for(
        lambda: phone.server.texts(thread).count("sent to tally") == 2,
        "the answer to 'done;'",
    )
    wait_for(
        lambda: any(
            line.strip() == "done;" for line in phone.pane(session).splitlines()
        ),
        "'done;' typed exactly in the pane",
    )


def test_phone_notifications_refuses_commands_and_shell_text(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()
    thread = phone.open_topic()

    phone.server.say("/compact", thread=thread)
    wait_for(
        lambda: (
            "only plain text, /clear, /bull:resume and /bull:status"
            in phone.server.texts(thread)
        ),
        "the refusal of /compact",
    )
    phone.server.say("!ls", thread=thread)
    wait_for(
        lambda: (
            "text starting with ! is a shell command: not allowed"
            in phone.server.texts(thread)
        ),
        "the refusal of !ls",
    )
    pane = phone.pane(session)
    assert "/compact" not in pane
    assert "!ls" not in pane
    assert "sent to tally" not in phone.server.texts(thread)


def test_phone_notifications_busy_session_queues_the_reply_until_idle(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()
    thread = phone.open_topic()

    phone.human_reply("work on it")  # the session is working now
    phone.server.say("yes", thread=thread)
    queued = "queued: tally is busy; it goes in when tally is idle"
    wait_for(lambda: queued in phone.server.texts(thread), "the queued answer")
    assert "yes" not in phone.pane(session)
    assert "sent to tally" not in phone.server.texts(thread)

    phone.stop("done for now")  # idle again: the held reply goes in
    wait_for(
        lambda: "sent to tally" in phone.server.texts(thread), "the held reply sent"
    )
    wait_for(lambda: "yes" in phone.pane(session), "'yes' in the tmux pane")


def test_phone_notifications_reply_without_tmux_session_is_refused(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()
    thread = phone.open_topic()
    phone.kill_session(session)
    assert phone.tmux_run("has-session", "-t", f"={session}").returncode != 0

    phone.server.say("are you there", thread=thread)
    refusal = "tally isn't running in tmux: open it with `bull open --tmux`"
    wait_for(lambda: refusal in phone.server.texts(thread), "the not-running answer")


def test_phone_notifications_permission_prompt_notice_holds_replies(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.require_tmux()
    phone.start_relay()
    session = phone.start_session()

    phone.human_reply("run the build")  # a turn is under way
    phone.hook(
        "notification",
        {
            "hook_event_name": "Notification",
            "notification_type": "permission_prompt",
            "message": "Claude needs your permission to use Bash",
        },
    )
    wait_for(lambda: phone.server.topics() != [], "the topic for the prompt notice")
    thread = phone.server.topics()[0]
    wait_for(lambda: bool(phone.server.texts(thread)), "the prompt notice")
    notice = phone.server.texts(thread)[0]
    assert notice.startswith(f"tally {DASH} needs you at the Mac")
    assert "Claude needs your permission to use Bash" in notice

    phone.server.say("allow it", thread=thread)
    wait_for(
        lambda: (
            "queued: tally is busy; it goes in when tally is idle"
            in phone.server.texts(thread)
        ),
        "the queued answer",
    )
    assert "allow it" not in phone.pane(session)


def test_phone_notifications_status_command_in_the_main_thread(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    phone.start_relay()
    phone.run_ok("status", "asking", "approve the memo", cwd=phone.app)
    phone.stop()
    wait_for(lambda: phone.server.topics() != [], "the notice to go out")

    phone.server.say("/status")  # no thread: the group's main thread
    wait_for(
        lambda: any(
            "tally" in t for t in phone.server.texts(None) if t != "bull is connected"
        ),
        "the /status answer",
    )
    answer = next(t for t in phone.server.texts(None) if t != "bull is connected")
    assert "tally" in answer
    assert "asks: approve the memo" in answer
    assert len([line for line in answer.splitlines() if line.strip()]) == 1

    # With the question answered, the same line says whether the session works or idles.
    phone.run_ok("status", "asking", "--clear", cwd=phone.app)
    phone.server.say("/status")
    wait_for(
        lambda: (
            len([t for t in phone.server.texts(None) if t.startswith("tally")]) == 2
        ),
        "the second /status answer",
    )
    second = [t for t in phone.server.texts(None) if t.startswith("tally")][1]
    assert "asks:" not in second
    assert "idle" in second


def test_phone_notifications_deleted_topic_is_recreated(tally_phone: Phone) -> None:
    phone = tally_phone
    phone.start_relay()
    first = phone.open_topic()

    phone.server.dead_threads.add(first)  # Dana deleted the topic
    phone.stop("after the topic was deleted")
    wait_for(lambda: len(phone.server.topics()) == 2, "a new topic to be created")
    second = phone.server.topics()[1]
    assert second != first
    assert [c.get("name") for c in phone.server.calls_to("createForumTopic")] == [
        "tally",
        "tally",
    ]
    wait_for(
        lambda: any(
            "after the topic was deleted" in t for t in phone.server.texts(second)
        ),
        "the notice in the new topic",
    )


def test_phone_notifications_unreachable_telegram_keeps_the_notice_and_retries(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    relay = phone.start_relay()

    phone.server.down = True
    phone.stop("sent while Telegram is away")
    wait_for(
        lambda: "Telegram unreachable, retrying" in phone.relay_log(relay),
        "the relay's retry line",
    )
    assert phone.status_json()["outbox"] == 1
    assert not any(
        "sent while Telegram is away" in t for _, t in phone.server.all_texts()
    )

    phone.server.down = False
    wait_for(
        lambda: any(
            "sent while Telegram is away" in t for _, t in phone.server.all_texts()
        ),
        "the notice to arrive once Telegram is back",
        timeout=60,
    )
    wait_for(lambda: phone.status_json()["outbox"] == 0, "the outbox to empty")


def test_phone_notifications_rate_limited_send_waits_and_then_sends(
    tally_phone: Phone,
) -> None:
    phone = tally_phone
    relay = phone.start_relay()
    phone.open_topic()

    # Telegram answers every send with 429 (retry after 1 s) until the test lets it through.
    phone.server.rate_limited = True
    phone.stop("sent while Telegram rate-limits")
    wait_for(
        lambda: (
            "Telegram asks to wait 1 s (too many requests)" in phone.relay_log(relay)
        ),
        "the relay's wait line",
    )
    assert relay.poll() is None
    assert phone.status_json()["outbox"] == 1
    assert not any(
        "sent while Telegram rate-limits" in t for _, t in phone.server.all_texts()
    )

    phone.server.rate_limited = False
    wait_for(
        lambda: any(
            "sent while Telegram rate-limits" in t for _, t in phone.server.all_texts()
        ),
        "the notice to arrive once Telegram lets sends through",
        timeout=60,
    )
    wait_for(lambda: phone.status_json()["outbox"] == 0, "the outbox to empty")
    assert phone.server.rate_limit_hits >= 1

    relay.send_signal(signal.SIGINT)
    assert relay.wait(timeout=15) == 0, phone.relay_log(relay)


def test_phone_notifications_second_relay_is_refused(tally_phone: Phone) -> None:
    phone = tally_phone
    relay = phone.start_relay()

    second = phone.run("notify", "relay")
    assert second.returncode != 0
    assert (
        f"a relay is already running (pid {relay.pid})" in second.stdout + second.stderr
    )
    assert relay.poll() is None
    assert phone.status_json()["relay"]["pid"] == relay.pid


def test_phone_notifications_setup_with_refused_token_writes_nothing(
    phone: Phone,
) -> None:
    phone.init_app()
    phone.server.refuse_token = True
    phone.server.say("hello bot")

    done = phone.run("notify", "setup", stdin=TOKEN + "\n")
    assert done.returncode != 0
    text = done.stdout + done.stderr
    assert "the bot token was refused" in text
    assert TOKEN not in text
    written = [
        p.name
        for home in (phone.config_home, phone.data_home)
        for p in home.rglob("*")
        if p.name in ("notify.json", "notify-token")
    ]
    assert written == []
    assert phone.status_json()["configured"] is False


def test_phone_notifications_relay_before_setup_explains_how_to_set_up(
    phone: Phone,
) -> None:
    phone.init_app()

    done = phone.run("notify", "relay")
    assert done.returncode != 0
    text = done.stdout + done.stderr
    assert "phone notifications aren't set up" in text
    assert "bull notify setup" in text
    assert phone.status_json()["configured"] is False
    assert phone.status_json()["relay"] is None


def test_phone_notifications_setup_cancelled_writes_nothing(phone: Phone) -> None:
    phone.init_app()
    phone.server.say("hello bot")

    done = phone.run("notify", "setup", stdin=TOKEN + "\nn\n")
    assert done.returncode == 1
    text = done.stdout + done.stderr
    assert "setup cancelled; nothing written" in text
    assert TOKEN not in text
    written = [
        p.name
        for home in (phone.config_home, phone.data_home)
        for p in home.rglob("*")
        if p.name in ("notify.json", "notify-token")
    ]
    assert written == []
    assert phone.status_json()["configured"] is False
