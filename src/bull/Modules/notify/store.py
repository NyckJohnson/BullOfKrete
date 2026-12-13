"""notify.json and the bot token file (feature phone-notifications)."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from bull.Modules.foundation.Contracts import FileFormatError, Files, Layouts
from bull.Modules.notify.Contracts import NotifyError

_FORMAT = 1
_CONFIG_NAME = "notify.json"
_TOKEN_NAME = "notify-token"


@dataclass(frozen=True)
class Topic:
    """One app's forum topic: the app's absolute path and the topic's thread id."""

    app: str
    thread: int


@dataclass(frozen=True)
class NotifyConfig:
    """The contents of notify.json: the bot's @name, the group, its owner and the topics."""

    bot: str
    chat: int
    owner: int
    topics: list[Topic] = field(default_factory=list)


class NotifyStore:
    """Reads and writes `<user config dir>/notify.json` and `notify-token` (0600).

    The token is never put into a message, fix or log line.
    """

    def __init__(self, layouts: Layouts, files: Files) -> None:
        self._layouts = layouts
        self._files = files

    @property
    def config_path(self) -> Path:
        """`<user config dir>/notify.json`."""
        return self._layouts.user_config_dir() / _CONFIG_NAME

    @property
    def token_path(self) -> Path:
        """`<user config dir>/notify-token`."""
        return self._layouts.user_config_dir() / _TOKEN_NAME

    def read_config(self) -> NotifyConfig | None:
        """notify.json, or None when it is missing (not set up).

        Raises `FileFormatError` when the file isn't JSON or doesn't have the data model's shape.
        """
        path = self.config_path
        data = self._files.read_json(path)
        if data is None:
            return None
        try:
            return _parse_config(data)
        except (KeyError, TypeError, ValueError) as exc:
            raise FileFormatError(
                f"{path} is not a valid notify.json",
                "run `bull notify setup` again",
            ) from exc

    def write_config(self, config: NotifyConfig) -> None:
        """Writes notify.json atomically, replacing any earlier one."""
        self._files.write_json(
            self.config_path,
            {
                "format": _FORMAT,
                "bot": config.bot,
                "chat": config.chat,
                "owner": config.owner,
                "topics": [{"app": t.app, "thread": t.thread} for t in config.topics],
            },
        )

    def read_token(self) -> str | None:
        """The bot token without its newline, or None when the file is missing or empty.

        Raises `NotifyError` (fix `chmod 600 <path>`) when group or others have any access.
        """
        path = self.token_path
        try:
            st = path.stat()
        except FileNotFoundError:
            return None
        if stat.S_IMODE(st.st_mode) & 0o077:
            raise NotifyError(
                f"the bot token file {path} can be read by others",
                f"chmod 600 {path}",
            )
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        token = text.strip()
        return token or None

    def write_token(self, token: str) -> None:
        """Writes the token as one line, mode 0600 from creation, replacing any earlier file."""
        path = self.token_path
        path.parent.mkdir(parents=True, exist_ok=True)
        # mkstemp creates the file 0600, so the token is never readable by others, even briefly.
        fd, temp = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(token.strip() + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp)
            raise


def _parse_config(data: object) -> NotifyConfig:
    """Builds a `NotifyConfig` from notify.json's data; raises on a wrong shape."""
    if not isinstance(data, dict):
        raise TypeError("not an object")
    if data["format"] != _FORMAT:
        raise ValueError("unknown format")
    topics_data = data["topics"]
    if not isinstance(topics_data, list):
        raise TypeError("topics is not a list")
    topics = [Topic(app=_str(t["app"]), thread=_int(t["thread"])) for t in topics_data]
    return NotifyConfig(
        bot=_str(data["bot"]),
        chat=_int(data["chat"]),
        owner=_int(data["owner"]),
        topics=topics,
    )


def _str(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("expected a string")
    return value


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("expected an integer")
    return value
