"""The Telegram Bot API over `urllib` (feature phone-notifications)."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any

from bull.Modules.notify.Contracts import (
    NotifyError,
    NotifyRateLimited,
    NotifyUnreachable,
)

_TIMEOUT = 40.0  # seconds, for every request
_LONG_POLL = 25  # seconds Telegram holds a getUpdates call open
_DETAIL_LIMIT = 3000
_REFUSED = "the bot token was refused"
_REFUSED_FIX = "run `bull notify setup` again"
_TOO_MANY = 429
_DEFAULT_WAIT = 5  # seconds, when a 429 names no usable retry_after


def token_is_well_formed(token: str) -> bool:
    """Whether `token` can go into a Bot API URL: printable ASCII, no space or control character.

    A token that fails this is refused before any request, so it never reaches `http.client`
    (whose errors would quote it).
    """
    return bool(token) and all("!" <= ch <= "~" for ch in token)


def compose_message(app: str, reason: str, detail: str) -> str:
    """The one message-text rule: `<app> — <reason>`, then a blank line and the detail.

    A detail longer than 3000 characters keeps its last 3000, after a leading "…".
    """
    head = f"{app} — {reason}"
    if not detail:
        return head
    if len(detail) > _DETAIL_LIMIT:
        detail = "…" + detail[-_DETAIL_LIMIT:]
    return f"{head}\n\n{detail}"


class LiveChatApi:
    """Calls the Bot API at `base_url` with `token`; the token appears in no message or error.

    Every method raises `NotifyError` when Telegram answers `ok: false` (its description and
    error code in the message; a 401 says "the bot token was refused"), `NotifyRateLimited` on
    a 429 (HTTP status or `error_code`), and `NotifyUnreachable` on no connection, a timeout or
    a 5xx.
    """

    def __init__(self, base_url: str, token: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token

    def __repr__(self) -> str:
        return f"LiveChatApi({self._base_url!r}, token=…)"

    def get_me(self) -> str:
        """The bot's `@name`."""
        result = self._call("getMe", {})
        username = result.get("username") if isinstance(result, dict) else None
        if not isinstance(username, str):
            raise self._unreadable("getMe")
        return f"@{username}"

    def updates(self, offset: int | None) -> list[dict[str, object]]:
        """The raw update objects from `offset` on (a 25 s long poll); confirms earlier ones."""
        params: dict[str, object] = {"timeout": _LONG_POLL}
        if offset is not None:
            params["offset"] = offset
        result = self._call("getUpdates", params)
        if not isinstance(result, list):
            raise self._unreadable("getUpdates")
        return [item for item in result if isinstance(item, dict)]

    def send(self, chat: int, thread: int | None, text: str) -> None:
        """Sends `text` as plain text to `chat`, in topic `thread` or the main thread (None)."""
        params: dict[str, object] = {"chat_id": chat, "text": text}
        if thread is not None:
            params["message_thread_id"] = thread
        self._call("sendMessage", params)

    def create_topic(self, chat: int, name: str) -> int:
        """Creates a forum topic named `name` in `chat`; returns its thread id."""
        result = self._call("createForumTopic", {"chat_id": chat, "name": name})
        thread = result.get("message_thread_id") if isinstance(result, dict) else None
        if isinstance(thread, bool) or not isinstance(thread, int):
            raise self._unreadable("createForumTopic")
        return thread

    def chat_member(self, chat: int, user: int) -> tuple[str, bool]:
        """`user`'s status in `chat` and whether it may manage topics (absent → False)."""
        result = self._call("getChatMember", {"chat_id": chat, "user_id": user})
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise self._unreadable("getChatMember")
        return str(result["status"]), result.get("can_manage_topics") is True

    def _call(self, method: str, params: dict[str, object]) -> Any:
        """POSTs `params` as JSON to `method`; returns Telegram's `result`."""
        if not token_is_well_formed(self._token):
            raise NotifyError(_REFUSED, _REFUSED_FIX)
        url = f"{self._base_url}/bot{self._token}/{method}"
        request = urllib.request.Request(
            url,
            data=json.dumps(params).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read()
            except (OSError, http.client.HTTPException):
                raw = b""
            finally:
                exc.close()
        except (http.client.InvalidURL, ValueError):
            # The URL couldn't be formed; the exception text would quote the token.
            raise NotifyError(_REFUSED, _REFUSED_FIX) from None
        except OSError as exc:  # URLError, a refused connection or a timeout
            reason = getattr(exc, "reason", exc)
            raise NotifyUnreachable(
                self._redact(f"Telegram unreachable ({method}): {reason}"),
                "check the network connection",
            ) from None
        except (
            http.client.HTTPException
        ) as exc:  # a dropped body or a garbage status line
            raise NotifyUnreachable(
                self._redact(
                    f"Telegram unreachable ({method}): broken answer"
                    f" ({type(exc).__name__})"
                ),
                "check the network connection",
            ) from None
        return self._answer(method, status, raw)

    def _answer(self, method: str, status: int, raw: bytes) -> Any:
        """Turns an HTTP status and body into the result, or the matching error."""
        if status == 401:
            raise NotifyError(_REFUSED, _REFUSED_FIX)
        if status >= 500:
            raise NotifyUnreachable(
                f"Telegram unreachable ({method}): HTTP {status}",
                "try again later",
            )
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            body = None
        if status == _TOO_MANY or (
            isinstance(body, dict)
            and body.get("ok") is not True
            and body.get("error_code") == _TOO_MANY
        ):
            raise self._rate_limited(body)
        if not isinstance(body, dict):
            if status >= 400:
                raise NotifyError(f"Telegram refused {method} (HTTP {status})")
            raise self._unreadable(method)
        if body.get("ok") is not True:
            code = body.get("error_code", status)
            if code == 401:
                raise NotifyError(_REFUSED, _REFUSED_FIX)
            description = self._redact(str(body.get("description", "unknown error")))
            raise NotifyError(
                f"Telegram refused {method}: {description} (error {code})"
            )
        return body.get("result")

    @staticmethod
    def _rate_limited(body: object) -> NotifyRateLimited:
        """The 429 error, waiting `parameters.retry_after` seconds.

        A missing, non-integer (a bool or a numeric string included) or below-1 value gives 5.
        """
        wait: object = None
        if isinstance(body, dict):
            parameters = body.get("parameters")
            if isinstance(parameters, dict):
                wait = parameters.get("retry_after")
        if isinstance(wait, bool) or not isinstance(wait, int) or wait < 1:
            wait = _DEFAULT_WAIT
        return NotifyRateLimited(
            f"Telegram asks to wait {wait} s (too many requests)", wait
        )

    def _unreadable(self, method: str) -> NotifyError:
        return NotifyError(f"Telegram sent an answer to {method} bull can't read")

    def _redact(self, text: str) -> str:
        """`text` with the token hidden (`bot<token>` shown as `bot…`)."""
        if not self._token:
            return text  # coverage-exempt: _call refuses an empty token first
        return text.replace(f"bot{self._token}", "bot…").replace(self._token, "…")
