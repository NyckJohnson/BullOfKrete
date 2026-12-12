"""The Telegram Bot API over `urllib` (feature phone-notifications)."""

from __future__ import annotations


class LiveChatApi:
    """Calls the Bot API at `base_url` with `token`; the token appears in no message or error.

    The memo names the methods but not their exact types; the code-writer settles them.
    """

    def __init__(self, base_url: str, token: str) -> None:
        self._base_url = base_url
        self._token = token

    def get_me(self) -> str:
        raise NotImplementedError(
            f"{type(self).__name__}.get_me (feature phone-notifications)"
        )

    def updates(self, offset: int | None) -> list[dict[str, object]]:
        raise NotImplementedError(
            f"{type(self).__name__}.updates (feature phone-notifications)"
        )

    def send(self, chat: int, thread: int | None, text: str) -> None:
        raise NotImplementedError(
            f"{type(self).__name__}.send (feature phone-notifications)"
        )

    def create_topic(self, chat: int, name: str) -> int:
        raise NotImplementedError(
            f"{type(self).__name__}.create_topic (feature phone-notifications)"
        )

    def chat_member(self, chat: int, user: int) -> tuple[str, bool]:
        raise NotImplementedError(
            f"{type(self).__name__}.chat_member (feature phone-notifications)"
        )
