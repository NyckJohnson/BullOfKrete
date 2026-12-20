"""Tests for `bull.Modules.notify.telegram` (feature phone-notifications).

The memo names `LiveChatApi(base_url, token)` and its methods; this file fixes their types:

- `get_me() -> str`: the bot's `@name`.
- `updates(offset: int | None) -> list[dict]`: the raw update objects.
- `send(chat: int, thread: int | None, text: str) -> None`.
- `create_topic(chat: int, name: str) -> int`: the new thread id.
- `chat_member(chat: int, user: int) -> tuple[str, bool]`: status, can_manage_topics.
- `compose_message(app: str, reason: str, detail: str) -> str`: the one message-text rule
  (a module-level function in telegram.py that the relay reuses).

Telegram is a local `http.server` on 127.0.0.1, passed as `base_url`. The fake accepts
parameters as a query string, a form body or a JSON body.
"""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest

from bull.Modules.notify import telegram as telegram_module
from bull.Modules.notify.Contracts import (
    NotifyError,
    NotifyRateLimited,
    NotifyUnreachable,
)

TOKEN = "123456:SECRET-abcDEF_ghi"


def LiveChatApi(*args: Any, **kwargs: Any) -> Any:
    """Looked up lazily so this file loads while telegram.py is still a stub."""
    return telegram_module.LiveChatApi(*args, **kwargs)


def compose_message(app: str, reason: str, detail: str) -> str:
    fn: Any = telegram_module.compose_message  # type: ignore[attr-defined]
    result: str = fn(app, reason, detail)
    return result


class FakeTelegram:
    """A local Bot API: scripted answers per method, every request recorded."""

    def __init__(self) -> None:
        self.requests: list[
            tuple[str, str, dict[str, str]]
        ] = []  # path, method, params
        self.answers: dict[str, tuple[int, Any]] = {}
        self.url = ""

    def answer(self, method: str, status: int, body: Any) -> None:
        self.answers[method] = (status, body)

    def params(self, method: str) -> dict[str, str]:
        found = [p for _path, m, p in self.requests if m == method]
        assert found, f"no {method} request was made"
        return found[-1]


@pytest.fixture
def telegram() -> Iterator[FakeTelegram]:
    fake = FakeTelegram()

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            parts = urlsplit(self.path)
            method = parts.path.rsplit("/", 1)[-1]
            params = dict(parse_qsl(parts.query))
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if raw:
                text = raw.decode()
                try:
                    body = json.loads(text)
                    if isinstance(body, dict):
                        params.update({k: str(v) for k, v in body.items()})
                except ValueError:
                    params.update(dict(parse_qsl(text)))
            fake.requests.append((parts.path, method, params))
            status, payload = fake.answers.get(
                method, (200, {"ok": True, "result": True})
            )
            data = (
                payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = _handle
        do_POST = _handle

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def api(fake: FakeTelegram) -> Any:
    return LiveChatApi(fake.url, TOKEN)


def assert_token_hidden(exc: BaseException) -> None:
    message = getattr(exc, "message", "")
    fix = getattr(exc, "fix", "")
    for text in (str(exc), repr(exc), message, fix):
        assert TOKEN not in text
        assert "SECRET" not in text


def test_get_me_returns_the_bots_at_name(telegram: FakeTelegram) -> None:
    telegram.answer(
        "getMe",
        200,
        {"ok": True, "result": {"id": 1, "is_bot": True, "username": "bull_bot"}},
    )
    assert api(telegram).get_me() == "@bull_bot"
    path = telegram.requests[0][0]
    assert path.startswith(f"/bot{TOKEN}/")


def test_updates_passes_the_offset_and_returns_the_updates(
    telegram: FakeTelegram,
) -> None:
    updates = [{"update_id": 11, "message": {"text": "hi"}}, {"update_id": 12}]
    telegram.answer("getUpdates", 200, {"ok": True, "result": updates})
    assert api(telegram).updates(11) == updates
    assert telegram.params("getUpdates")["offset"] == "11"


def test_updates_without_an_offset_returns_the_updates(telegram: FakeTelegram) -> None:
    telegram.answer("getUpdates", 200, {"ok": True, "result": [{"update_id": 3}]})
    assert api(telegram).updates(None) == [{"update_id": 3}]


def test_updates_returns_an_empty_list_when_there_are_none(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("getUpdates", 200, {"ok": True, "result": []})
    assert api(telegram).updates(5) == []


def test_send_to_a_thread_passes_chat_thread_and_plain_text(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("sendMessage", 200, {"ok": True, "result": {"message_id": 9}})
    api(telegram).send(-1001234, 7, "pomodoro — stopped")
    params = telegram.params("sendMessage")
    assert params["chat_id"] == "-1001234"
    assert params["message_thread_id"] == "7"
    assert params["text"] == "pomodoro — stopped"
    assert "parse_mode" not in params


def test_send_without_a_thread_leaves_the_thread_out(telegram: FakeTelegram) -> None:
    telegram.answer("sendMessage", 200, {"ok": True, "result": {"message_id": 9}})
    api(telegram).send(-1001234, None, "bull is connected")
    params = telegram.params("sendMessage")
    assert params["chat_id"] == "-1001234"
    assert params["text"] == "bull is connected"
    assert "message_thread_id" not in params


def test_create_topic_returns_the_thread_id(telegram: FakeTelegram) -> None:
    telegram.answer(
        "createForumTopic",
        200,
        {"ok": True, "result": {"message_thread_id": 42, "name": "pomodoro"}},
    )
    assert api(telegram).create_topic(-1001234, "pomodoro") == 42
    params = telegram.params("createForumTopic")
    assert params["chat_id"] == "-1001234"
    assert params["name"] == "pomodoro"


def test_chat_member_returns_status_and_topic_right(telegram: FakeTelegram) -> None:
    telegram.answer(
        "getChatMember",
        200,
        {
            "ok": True,
            "result": {"status": "administrator", "can_manage_topics": True},
        },
    )
    assert api(telegram).chat_member(-1001234, 99) == ("administrator", True)
    params = telegram.params("getChatMember")
    assert params["chat_id"] == "-1001234"
    assert params["user_id"] == "99"


def test_chat_member_admin_without_topic_right(telegram: FakeTelegram) -> None:
    telegram.answer(
        "getChatMember",
        200,
        {
            "ok": True,
            "result": {"status": "administrator", "can_manage_topics": False},
        },
    )
    assert api(telegram).chat_member(-1001234, 99) == ("administrator", False)


def test_chat_member_plain_member_cannot_manage_topics(telegram: FakeTelegram) -> None:
    telegram.answer("getChatMember", 200, {"ok": True, "result": {"status": "member"}})
    assert api(telegram).chat_member(-1001234, 99) == ("member", False)


def test_ok_false_raises_notify_error_with_description_and_code(
    telegram: FakeTelegram,
) -> None:
    telegram.answer(
        "sendMessage",
        400,
        {
            "ok": False,
            "error_code": 400,
            "description": "Bad Request: message thread not found",
        },
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).send(-1001234, 7, "hello")
    assert "Bad Request: message thread not found" in caught.value.message
    assert "400" in caught.value.message
    assert not isinstance(caught.value, NotifyUnreachable)
    assert_token_hidden(caught.value)


def test_ok_false_with_http_200_still_raises_notify_error(
    telegram: FakeTelegram,
) -> None:
    telegram.answer(
        "createForumTopic",
        200,
        {"ok": False, "error_code": 403, "description": "Forbidden: not enough rights"},
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).create_topic(-1001234, "pomodoro")
    assert "Forbidden: not enough rights" in caught.value.message
    assert "403" in caught.value.message


def test_a_refused_token_says_so_and_names_the_fix(telegram: FakeTelegram) -> None:
    telegram.answer(
        "getMe",
        401,
        {"ok": False, "error_code": 401, "description": "Unauthorized"},
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).get_me()
    assert "the bot token was refused" in caught.value.message
    assert caught.value.fix == "run `bull notify setup` again"
    assert not isinstance(caught.value, NotifyUnreachable)
    assert_token_hidden(caught.value)


def test_a_refused_token_is_reported_for_every_method(telegram: FakeTelegram) -> None:
    body = {"ok": False, "error_code": 401, "description": "Unauthorized"}
    telegram.answer("sendMessage", 401, body)
    with pytest.raises(NotifyError) as caught:
        api(telegram).send(-1, None, "x")
    assert "the bot token was refused" in caught.value.message


def test_a_server_error_is_unreachable(telegram: FakeTelegram) -> None:
    telegram.answer("getMe", 502, b"<html>Bad Gateway</html>")
    with pytest.raises(NotifyUnreachable) as caught:
        api(telegram).get_me()
    assert_token_hidden(caught.value)


def test_a_500_with_a_telegram_body_is_unreachable(telegram: FakeTelegram) -> None:
    telegram.answer(
        "sendMessage",
        500,
        {"ok": False, "error_code": 500, "description": "Internal Server Error"},
    )
    with pytest.raises(NotifyUnreachable):
        api(telegram).send(-1, None, "x")


def test_no_connection_is_unreachable_and_hides_the_token() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # The probe socket is closed, so nothing listens on the port.
    with pytest.raises(NotifyUnreachable) as caught:
        LiveChatApi(f"http://127.0.0.1:{port}", TOKEN).get_me()
    assert_token_hidden(caught.value)


def test_errors_never_show_the_token_even_with_it_in_the_url(
    telegram: FakeTelegram,
) -> None:
    telegram.answer(
        "getUpdates",
        409,
        {"ok": False, "error_code": 409, "description": "Conflict: terminated"},
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).updates(1)
    assert_token_hidden(caught.value)


def test_message_text_is_app_dash_reason_for_an_empty_detail() -> None:
    assert compose_message("pomodoro", "needs you at the Mac", "") == (
        "pomodoro — needs you at the Mac"
    )


def test_message_text_adds_a_blank_line_and_the_detail() -> None:
    text = compose_message("pomodoro", "asks: approve the memo", "Approve it?")
    assert text == "pomodoro — asks: approve the memo\n\nApprove it?"


def test_a_detail_of_exactly_3000_characters_is_kept_whole() -> None:
    detail = "x" * 3000
    assert compose_message("a", "r", detail) == f"a — r\n\n{detail}"


def test_a_longer_detail_keeps_its_last_3000_characters_after_an_ellipsis() -> None:
    detail = "HEAD" + "".join(chr(97 + i % 26) for i in range(3996))
    text = compose_message("a", "r", detail)
    head, _, kept = text.partition("\n\n")
    assert head == "a — r"
    assert kept.startswith("…")
    assert kept.endswith(detail[-2990:])
    assert 3000 <= len(kept) <= 3001
    assert detail[:4] not in kept


# --- malformed tokens and dropped connections ---


@pytest.mark.parametrize(
    "bad_token",
    [
        "123:ABC DEF",
        "123:ABC\nDEF",
        "123:ABC\x00DEF",
        "123:ABC\rDEF",
        "123:ABC\tDEF",
    ],
    ids=["space", "newline", "nul", "carriage-return", "tab"],
)
def test_a_token_with_a_space_or_control_character_raises_notify_error_without_it(
    telegram: FakeTelegram, bad_token: str
) -> None:
    with pytest.raises(NotifyError) as caught:
        LiveChatApi(telegram.url, bad_token).get_me()
    exc = caught.value
    message = getattr(exc, "message", "")
    fix = getattr(exc, "fix", "")
    for text in (str(exc), repr(exc), message, fix):
        assert bad_token not in text
        assert "DEF" not in text or "ABC" not in text


class RawServer:
    """A socket server that sends fixed bytes for every request, then closes."""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            try:
                conn.settimeout(2)
                try:
                    conn.recv(65536)
                except OSError:
                    pass
                conn.sendall(self.payload)
            except OSError:
                pass
            finally:
                conn.close()

    def close(self) -> None:
        self.listener.close()
        self.thread.join(timeout=5)


@pytest.fixture
def raw_server_for() -> Iterator[Any]:
    servers: list[RawServer] = []

    def make(payload: bytes) -> RawServer:
        server = RawServer(payload)
        servers.append(server)
        return server

    try:
        yield make
    finally:
        for server in servers:
            server.close()


def test_a_connection_dropped_mid_body_is_unreachable(raw_server_for: Any) -> None:
    server = raw_server_for(
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 500\r\n\r\n" + b'{"ok": tr'
    )
    with pytest.raises(NotifyUnreachable) as caught:
        LiveChatApi(server.url, TOKEN).get_me()
    assert_token_hidden(caught.value)


def test_a_garbage_status_line_is_unreachable(raw_server_for: Any) -> None:
    server = raw_server_for(b"this is not http\r\n\r\n")
    with pytest.raises(NotifyUnreachable) as caught:
        LiveChatApi(server.url, TOKEN).get_me()
    assert_token_hidden(caught.value)


# --- coverage triage: repr, wrong shapes, unreadable bodies, unformable URLs ---


def test_repr_hides_the_token(telegram: FakeTelegram) -> None:
    assert TOKEN not in repr(api(telegram))
    assert "SECRET" not in repr(api(telegram))


@pytest.mark.parametrize("status", [200, 400, 403])
def test_an_ok_false_body_with_error_code_401_means_the_token_was_refused(
    telegram: FakeTelegram, status: int
) -> None:
    telegram.answer(
        "getMe",
        status,
        {"ok": False, "error_code": 401, "description": "Unauthorized"},
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).get_me()
    assert "the bot token was refused" in caught.value.message
    assert caught.value.fix == "run `bull notify setup` again"
    assert_token_hidden(caught.value)


@pytest.mark.parametrize(
    ("method", "call", "result"),
    [
        ("getMe", lambda a: a.get_me(), ["not", "an", "object"]),
        ("getMe", lambda a: a.get_me(), {"id": 1}),
        ("getMe", lambda a: a.get_me(), {"username": 5}),
        ("getUpdates", lambda a: a.updates(None), {"not": "a list"}),
        ("createForumTopic", lambda a: a.create_topic(-1, "x"), {"name": "x"}),
        (
            "createForumTopic",
            lambda a: a.create_topic(-1, "x"),
            {"message_thread_id": True},
        ),
        (
            "createForumTopic",
            lambda a: a.create_topic(-1, "x"),
            {"message_thread_id": "7"},
        ),
        ("createForumTopic", lambda a: a.create_topic(-1, "x"), [1]),
        ("getChatMember", lambda a: a.chat_member(-1, 2), "administrator"),
        ("getChatMember", lambda a: a.chat_member(-1, 2), {"status": 3}),
        ("getChatMember", lambda a: a.chat_member(-1, 2), {"can_manage_topics": True}),
    ],
)
def test_an_ok_true_answer_of_the_wrong_shape_is_an_error_naming_the_method(
    telegram: FakeTelegram, method: str, call: Any, result: Any
) -> None:
    telegram.answer(method, 200, {"ok": True, "result": result})
    with pytest.raises(NotifyError) as caught:
        call(api(telegram))
    assert (
        f"Telegram sent an answer to {method} bull can't read" in caught.value.message
    )
    assert not isinstance(caught.value, NotifyUnreachable)
    assert_token_hidden(caught.value)


def test_a_json_answer_that_is_not_an_object_is_an_unreadable_answer(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("sendMessage", 200, [1, 2, 3])
    with pytest.raises(NotifyError) as caught:
        api(telegram).send(-1, None, "x")
    assert "Telegram sent an answer to sendMessage bull can't read" in (
        caught.value.message
    )


def test_a_non_json_answer_with_status_200_is_an_unreadable_answer(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("getMe", 200, b"<html>hello</html>")
    with pytest.raises(NotifyError) as caught:
        api(telegram).get_me()
    assert "Telegram sent an answer to getMe bull can't read" in caught.value.message


@pytest.mark.parametrize("status", [400, 403, 404, 409])
def test_a_non_json_answer_with_status_400_or_more_says_telegram_refused(
    telegram: FakeTelegram, status: int
) -> None:
    telegram.answer("sendMessage", status, b"not json at all")
    with pytest.raises(NotifyError) as caught:
        api(telegram).send(-1, None, "x")
    assert caught.value.message == f"Telegram refused sendMessage (HTTP {status})"
    assert not isinstance(caught.value, NotifyUnreachable)


def test_a_non_json_401_still_means_the_token_was_refused(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("getMe", 401, b"nope")
    with pytest.raises(NotifyError) as caught:
        api(telegram).get_me()
    assert "the bot token was refused" in caught.value.message


def test_an_unreadable_error_body_counts_as_empty_and_the_status_decides(
    raw_server_for: Any,
) -> None:
    server = raw_server_for(
        b"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\n"
        b"Content-Length: 500\r\n\r\n" + b'{"ok": fa'
    )
    with pytest.raises(NotifyError) as caught:
        LiveChatApi(server.url, TOKEN).get_me()
    assert caught.value.message == "Telegram refused getMe (HTTP 404)"


def test_an_unreadable_401_body_still_means_the_token_was_refused(
    raw_server_for: Any,
) -> None:
    server = raw_server_for(
        b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 500\r\n\r\n" + b'{"ok'
    )
    with pytest.raises(NotifyError) as caught:
        LiveChatApi(server.url, TOKEN).get_me()
    assert "the bot token was refused" in caught.value.message


def test_a_url_that_cannot_be_formed_is_refused_and_quotes_no_url() -> None:
    with pytest.raises(NotifyError) as caught:
        LiveChatApi("http://localhost:notaport", TOKEN).get_me()
    assert "the bot token was refused" in caught.value.message
    assert not isinstance(caught.value, NotifyUnreachable)
    assert_token_hidden(caught.value)
    for text in (str(caught.value), caught.value.message, caught.value.fix):
        assert "localhost" not in text
        assert "notaport" not in text


# --- feature relay-waits-out-telegram-rate-limits: a 429 is NotifyRateLimited ---


def _too_many(retry_after: Any = 7, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ok": False,
        "error_code": 429,
        "description": f"Too Many Requests: retry after {retry_after}",
    }
    if retry_after is not None:
        body["parameters"] = {"retry_after": retry_after}
    body.update(extra)
    return body


def test_an_http_429_raises_rate_limited_with_the_wait_telegram_gave(
    telegram: FakeTelegram,
) -> None:
    telegram.answer("getUpdates", 429, _too_many(7))
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).updates(1)
    assert caught.value.retry_after == 7
    assert caught.value.message == "Telegram asks to wait 7 s (too many requests)"
    assert isinstance(caught.value, NotifyUnreachable)
    assert_token_hidden(caught.value)


def test_a_rate_limit_on_send_is_also_rate_limited(telegram: FakeTelegram) -> None:
    telegram.answer("sendMessage", 429, _too_many(12))
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).send(-1, None, "x")
    assert caught.value.retry_after == 12
    assert caught.value.message == "Telegram asks to wait 12 s (too many requests)"
    assert_token_hidden(caught.value)


@pytest.mark.parametrize("status", [200, 400, 429])
def test_error_code_429_in_the_body_is_rate_limited_whatever_the_http_status(
    telegram: FakeTelegram, status: int
) -> None:
    telegram.answer("getMe", status, _too_many(3))
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).get_me()
    assert caught.value.retry_after == 3
    assert_token_hidden(caught.value)


@pytest.mark.parametrize(
    "retry_after",
    ["x", "7", 2.5, True, False, 0, -3, None, [7], {"a": 1}],
    ids=[
        "word",
        "numeric-string",
        "float",
        "true",
        "false",
        "zero",
        "negative",
        "missing",
        "list",
        "object",
    ],
)
def test_a_missing_or_unusable_retry_after_becomes_5(
    telegram: FakeTelegram, retry_after: Any
) -> None:
    body = _too_many(retry_after)
    if retry_after is None:
        body.pop("parameters", None)
    telegram.answer("sendMessage", 429, body)
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).send(-1, None, "x")
    assert caught.value.retry_after == 5
    assert caught.value.message == "Telegram asks to wait 5 s (too many requests)"


def test_a_retry_after_of_1_is_kept(telegram: FakeTelegram) -> None:
    telegram.answer("getUpdates", 429, _too_many(1))
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).updates(None)
    assert caught.value.retry_after == 1


def test_parameters_that_are_not_an_object_give_5(telegram: FakeTelegram) -> None:
    telegram.answer("getUpdates", 429, _too_many(7, parameters="soon"))
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).updates(None)
    assert caught.value.retry_after == 5


def test_a_non_json_429_body_is_rate_limited_with_5(telegram: FakeTelegram) -> None:
    telegram.answer("getUpdates", 429, b"<html>slow down</html>")
    with pytest.raises(NotifyRateLimited) as caught:
        api(telegram).updates(None)
    assert caught.value.retry_after == 5
    assert caught.value.message == "Telegram asks to wait 5 s (too many requests)"
    assert_token_hidden(caught.value)


def test_an_unreadable_429_body_is_rate_limited_with_5(raw_server_for: Any) -> None:
    server = raw_server_for(
        b"HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\n"
        b"Content-Length: 500\r\n\r\n" + b'{"ok": fa'
    )
    with pytest.raises(NotifyRateLimited) as caught:
        LiveChatApi(server.url, TOKEN).get_me()
    assert caught.value.retry_after == 5
    assert_token_hidden(caught.value)


def test_other_refusals_are_still_plain_errors_not_rate_limited(
    telegram: FakeTelegram,
) -> None:
    telegram.answer(
        "sendMessage",
        400,
        {"ok": False, "error_code": 400, "description": "Bad Request: no"},
    )
    with pytest.raises(NotifyError) as caught:
        api(telegram).send(-1, None, "x")
    assert not isinstance(caught.value, NotifyRateLimited)
    assert not isinstance(caught.value, NotifyUnreachable)
