"""Tests for `bull.Modules.cli.help`: the command list grouped as in the Commands table."""

from __future__ import annotations

import pytest

from bull.Modules.cli.help import render_help

# Top-level commands in the order the Commands table lists them (first appearance).
_TABLE_ORDER = [
    "init",
    "open",
    "apps",
    "doctor",
    "status",
    "feature",
    "queue",
    "night",
    "notify",
    "restart",
    "tweak",
    "adopt",
    "gates",
    "coverage",
    "api",
    "stacks",
    "part",
    "config",
    "migrate",
    "template",
    "hook",
    "statusline",
    "help",
]


def _first_tokens(text: str) -> list[str]:
    """The first word of every non-empty line, with a leading `bull` dropped."""
    tokens: list[str] = []
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "bull" and len(words) > 1:
            words = words[1:]
        tokens.append(words[0])
    return tokens


def test_help_is_non_empty_text_ending_in_a_newline() -> None:
    text = render_help()

    assert text.strip() != ""
    assert text.endswith("\n")


@pytest.mark.parametrize("command", _TABLE_ORDER + ["stack"])
def test_help_lists_every_command(command: str) -> None:
    assert command in _first_tokens(render_help())


def test_help_lists_commands_in_the_order_of_the_commands_table() -> None:
    tokens = _first_tokens(render_help())

    positions = [tokens.index(command) for command in _TABLE_ORDER]

    assert positions == sorted(positions)


@pytest.mark.parametrize(
    "fragment",
    ["--version", "--json", "--print-command", "usage-check", "init-modules", "forget"],
)
def test_help_mentions_the_options_and_subcommands_of_the_table(fragment: str) -> None:
    assert fragment in render_help()


def test_help_open_line_lists_the_tmux_option() -> None:
    open_lines = [
        line.strip()
        for line in render_help().splitlines()
        if line.strip().startswith("bull open")
    ]

    assert open_lines == [
        "bull open [path] [--tmux] [--print-command] [-- <provider args>]"
    ]


def test_help_mentions_the_stack_subcommands() -> None:
    text = render_help()

    for word in ("select", "rules", "setup", "check", "install", "test"):
        assert word in text


def test_help_is_the_same_every_time() -> None:
    assert render_help() == render_help()


def test_help_groups_apps_between_open_and_doctor() -> None:
    tokens = _first_tokens(render_help())

    assert tokens.index("open") < tokens.index("apps") < tokens.index("doctor")


def test_help_lists_queue_right_after_feature() -> None:
    tokens = _first_tokens(render_help())

    last_feature = len(tokens) - 1 - tokens[::-1].index("feature")
    assert last_feature < tokens.index("queue") < tokens.index("adopt")


def test_help_lists_tweak_right_after_queue() -> None:
    tokens = _first_tokens(render_help())

    last_queue = len(tokens) - 1 - tokens[::-1].index("queue")
    assert last_queue < tokens.index("tweak") < tokens.index("adopt")


def test_help_lists_status_reopen() -> None:
    assert 'bull status reopen <M> <n> "<reason>"' in render_help()


def test_help_lists_status_ref_fix() -> None:
    ref_lines = [line for line in render_help().splitlines() if "status ref" in line]

    assert any("fix <M>" in line for line in ref_lines)


def test_help_lists_feature_resume() -> None:
    feature_lines = [
        line for line in render_help().splitlines() if "bull feature" in line
    ]

    assert any("resume <slug>" in line for line in feature_lines)


def test_help_lists_feature_park_and_unpark() -> None:
    feature_lines = [
        line for line in render_help().splitlines() if "bull feature" in line
    ]

    assert any(
        "park" in line and "unpark [--no-stash]" in line for line in feature_lines
    )


def test_help_lists_queue_schedule() -> None:
    queue_lines = [line for line in render_help().splitlines() if "bull queue" in line]

    assert any("schedule [on|off]" in line for line in queue_lines)


def test_help_lists_a_night_line_right_after_queue() -> None:
    tokens = _first_tokens(render_help())

    last_queue = len(tokens) - 1 - tokens[::-1].index("queue")
    assert tokens.index("night") == last_queue + 1
    assert tokens.index("night") < tokens.index("tweak")


def test_help_night_line_lists_its_options_and_subcommands() -> None:
    night_lines = [line for line in render_help().splitlines() if "bull night" in line]
    text = "\n".join(night_lines)

    for word in ("--app", "--scheduled", "report", "seen"):
        assert word in text


def test_help_lists_queue_push() -> None:
    queue_lines = [line for line in render_help().splitlines() if "bull queue" in line]

    assert any("push" in line.split("queue", 1)[1] for line in queue_lines)


def test_help_lists_notify_with_its_subcommands_and_the_commands_row_text() -> None:
    text = render_help()

    for leaf in ("setup", "relay", "test [path]", "status"):
        assert leaf in text
    assert "bull notify" in text
    assert "Phone notifications through a Telegram bot" in text


def test_help_lists_notify_right_after_night() -> None:
    tokens = _first_tokens(render_help())

    last_night = max(i for i, token in enumerate(tokens) if token == "night")

    assert tokens[last_night + 1] == "notify"


# --- feature auto-resume-after-usage-pause ----------------------------------------------


def test_help_lists_restart_with_its_subcommands_and_the_commands_row_text() -> None:
    text = render_help()

    assert "bull restart" in text
    for leaf in ("handoff", "run"):
        assert leaf in text.split("bull restart", 1)[1].splitlines()[0]
    assert "Automatic session restarts" in text


def test_help_lists_restart_right_after_notify() -> None:
    tokens = _first_tokens(render_help())

    last_notify = max(i for i, token in enumerate(tokens) if token == "notify")

    assert tokens[last_notify + 1] == "restart"


# --- feature bull-open-starts-the-telegram-relay ----------------------------------------


def test_help_notify_line_lists_stop_between_relay_and_test() -> None:
    text = render_help()

    assert "bull notify setup | relay | stop | test [path] | status [--json]" in text
