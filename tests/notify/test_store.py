"""Tests for `bull.Modules.notify.store` (feature phone-notifications).

The memo names only the constructor (`NotifyStore(layouts, files)`), so this file
fixes the methods the code-writer must provide:

- `NotifyStore.config_path` / `token_path` (properties, `Path`): `<user config dir>/notify.json`
  and `<user config dir>/notify-token`.
- `read_config() -> NotifyConfig | None`: None when notify.json is missing (not set up).
- `write_config(config: NotifyConfig) -> None`: writes `{format: 1, bot, chat, owner, topics}`.
- `read_token() -> str | None`: None when missing; the one line, without the newline.
  A file readable by group or others raises `NotifyError` with fix `chmod 600 <path>`.
- `write_token(token: str) -> None`: one line, mode 0600.
- `NotifyConfig(bot: str, chat: int, owner: int, topics: list[Topic])` and
  `Topic(app: str, thread: int)`: dataclasses defined in store.py.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockLayouts
from bull.Modules.notify import store as store_module
from bull.Modules.notify.Contracts import NotifyError
from bull.Modules.notify.store import NotifyStore


def NotifyConfig(*args: Any, **kwargs: Any) -> Any:
    """Looked up lazily so this file loads while store.py is still a stub."""
    return store_module.NotifyConfig(*args, **kwargs)  # type: ignore[attr-defined]


def Topic(*args: Any, **kwargs: Any) -> Any:
    return store_module.Topic(*args, **kwargs)  # type: ignore[attr-defined]


TOKEN = "123456:SECRET-abcDEF_ghi"


class TmpLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__()
        self.base = base

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


@pytest.fixture
def store(tmp_path: Path) -> NotifyStore:
    return NotifyStore(TmpLayouts(tmp_path), LiveFiles())


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_paths_live_in_the_user_config_dir(store: NotifyStore, tmp_path: Path) -> None:
    assert store.config_path == tmp_path / "config" / "notify.json"
    assert store.token_path == tmp_path / "config" / "notify-token"


def test_config_missing_means_not_set_up(store: NotifyStore) -> None:
    assert store.read_config() is None


def test_write_config_uses_the_data_model_format(store: NotifyStore) -> None:
    store.write_config(
        NotifyConfig(
            bot="@bull_bot",
            chat=-1001234,
            owner=777,
            topics=[Topic(app="/apps/pomodoro", thread=5)],
        )
    )
    data = json.loads(store.config_path.read_text())
    assert data == {
        "format": 1,
        "bot": "@bull_bot",
        "chat": -1001234,
        "owner": 777,
        "topics": [{"app": "/apps/pomodoro", "thread": 5}],
    }


def test_config_roundtrips(store: NotifyStore) -> None:
    config = NotifyConfig(
        bot="@bull_bot",
        chat=-1001234,
        owner=777,
        topics=[Topic("/apps/a", 3), Topic("/apps/b", 9)],
    )
    store.write_config(config)
    assert store.read_config() == config


def test_config_roundtrips_with_no_topics(store: NotifyStore) -> None:
    config = NotifyConfig(bot="@b", chat=1, owner=2, topics=[])
    store.write_config(config)
    assert store.read_config() == config


def test_write_config_replaces_the_old_one(store: NotifyStore) -> None:
    store.write_config(NotifyConfig("@old", 1, 2, [Topic("/a", 1)]))
    new = NotifyConfig("@new", 3, 4, [])
    store.write_config(new)
    assert store.read_config() == new


def test_token_missing_reads_as_none(store: NotifyStore) -> None:
    assert store.read_token() is None


def test_token_file_is_written_mode_0600(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    assert mode(store.token_path) == 0o600


def test_token_file_stays_0600_when_rewritten(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    store.write_token("999:other")
    assert mode(store.token_path) == 0o600
    assert store.read_token() == "999:other"


def test_token_file_is_one_line(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    assert store.token_path.read_text().strip() == TOKEN
    assert len(store.token_path.read_text().strip().splitlines()) == 1


def test_token_roundtrips_without_the_newline(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    assert store.read_token() == TOKEN


def test_token_is_not_written_into_notify_json(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    store.write_config(NotifyConfig("@b", 1, 2, []))
    assert TOKEN not in store.config_path.read_text()


@pytest.mark.parametrize("bits", [0o644, 0o640, 0o604, 0o666, 0o660])
def test_token_readable_by_others_is_refused_with_a_chmod_fix(
    store: NotifyStore, bits: int
) -> None:
    store.write_token(TOKEN)
    os.chmod(store.token_path, bits)
    with pytest.raises(NotifyError) as caught:
        store.read_token()
    assert str(store.token_path) in caught.value.fix
    assert "chmod 600" in caught.value.fix


def test_refusal_never_contains_the_token(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    os.chmod(store.token_path, 0o644)
    with pytest.raises(NotifyError) as caught:
        store.read_token()
    assert TOKEN not in caught.value.message
    assert TOKEN not in caught.value.fix
    assert TOKEN not in str(caught.value)
    assert "SECRET" not in repr(caught.value)


def test_token_with_owner_only_modes_is_accepted(store: NotifyStore) -> None:
    store.write_token(TOKEN)
    os.chmod(store.token_path, 0o400)
    assert store.read_token() == TOKEN
