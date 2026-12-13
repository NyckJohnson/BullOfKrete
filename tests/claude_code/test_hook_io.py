"""Tests for `parse_hook` and `hook_output` (`bull.Modules.claude_code.hook_io`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bull.Modules.claude_code.Contracts import HookOutput
from bull.Modules.claude_code.plugin import LiveProvider
from bull.Modules.hooks.Contracts import HookDecision, HookEvent, HookKind
from bull.Modules.plugin_text.mocks import MockPluginText


def _provider() -> LiveProvider:
    return LiveProvider(MockPluginText())


def _raw(**fields: object) -> str:
    return json.dumps(fields)


def test_parse_hook_reads_cwd_into_the_event() -> None:
    event = _provider().parse_hook(HookKind.SESSION_START, _raw(cwd="/work/app"))
    assert event.cwd == Path("/work/app")
    assert event.kind is HookKind.SESSION_START


@pytest.mark.parametrize("kind", list(HookKind))
def test_parse_hook_keeps_the_requested_kind(kind: HookKind) -> None:
    event = _provider().parse_hook(kind, _raw(cwd="/work/app"))
    assert event.kind is kind


def test_parse_hook_reads_calling_subagent_type_as_agent() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_SHELL,
        _raw(
            cwd="/work/app",
            agent_type="bull:code-writer",
            tool_name="Bash",
            tool_input={"command": "ls"},
        ),
    )
    assert event.agent == "bull:code-writer"


def test_parse_hook_agent_is_none_when_not_called_from_a_subagent() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_SHELL,
        _raw(cwd="/work/app", tool_name="Bash", tool_input={"command": "ls"}),
    )
    assert event.agent is None


def test_parse_hook_reads_launched_subagent_type_and_prompt() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_AGENT,
        _raw(
            cwd="/work/app",
            tool_name="Task",
            tool_input={"subagent_type": "bull:test-writer", "prompt": "TASK: x"},
        ),
    )
    assert event.target_agent == "bull:test-writer"
    assert event.prompt == "TASK: x"


def test_parse_hook_reads_bash_command() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_SHELL,
        _raw(cwd="/work/app", tool_name="Bash", tool_input={"command": "git merge x"}),
    )
    assert event.command == "git merge x"


def test_parse_hook_reads_file_path_into_paths() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_EDIT,
        _raw(cwd="/work/app", tool_name="Edit", tool_input={"file_path": "/work/a.py"}),
    )
    assert event.paths == (Path("/work/a.py"),)


def test_parse_hook_reads_path_into_paths() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_READ,
        _raw(cwd="/work/app", tool_name="Grep", tool_input={"path": "/work/src"}),
    )
    assert event.paths == (Path("/work/src"),)


def test_parse_hook_reads_notebook_path_into_paths() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_EDIT,
        _raw(
            cwd="/work/app",
            tool_name="NotebookEdit",
            tool_input={"notebook_path": "/work/n.ipynb"},
        ),
    )
    assert event.paths == (Path("/work/n.ipynb"),)


def test_parse_hook_collects_every_path_field_present() -> None:
    event = _provider().parse_hook(
        HookKind.BEFORE_EDIT,
        _raw(
            cwd="/work/app",
            tool_input={"file_path": "/work/a.py", "notebook_path": "/work/n.ipynb"},
        ),
    )
    assert set(event.paths) == {Path("/work/a.py"), Path("/work/n.ipynb")}


def test_parse_hook_without_tool_input_has_empty_fields() -> None:
    event = _provider().parse_hook(HookKind.SESSION_START, _raw(cwd="/work/app"))
    assert event.paths == ()
    assert event.command is None
    assert event.prompt is None
    assert event.target_agent is None


@pytest.mark.parametrize("raw", ["", "not json", "{", "[1, 2"])
def test_parse_hook_malformed_json_gives_allow_everything_event(raw: str) -> None:
    event = _provider().parse_hook(HookKind.BEFORE_SHELL, raw)
    assert event == HookEvent(
        kind=HookKind.BEFORE_SHELL,
        cwd=Path("."),
        agent=None,
        target_agent=None,
        prompt=None,
        command=None,
        paths=(),
    )


def test_parse_hook_malformed_json_keeps_the_kind() -> None:
    event = _provider().parse_hook(HookKind.AGENT_END, "}{")
    assert event.kind is HookKind.AGENT_END
    assert event.cwd == Path(".")


def test_hook_output_block_exits_2_with_message_on_stderr() -> None:
    out = _provider().hook_output(
        HookKind.BEFORE_SHELL, HookDecision(allow=False, message="no merging")
    )
    assert out == HookOutput(stdout="", stderr="no merging", exit_code=2)


_NEVER_EXIT_2 = [HookKind.HUMAN_REPLY, HookKind.STOP]
_OUTPUT_NEVER_BLOCK = [*_NEVER_EXIT_2, HookKind.NOTIFICATION]
_BLOCKABLE_KINDS = [k for k in HookKind if k not in _OUTPUT_NEVER_BLOCK]


@pytest.mark.parametrize("kind", _BLOCKABLE_KINDS)
def test_hook_output_block_exits_2_for_every_kind(kind: HookKind) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=False, message="stop"))
    assert out.exit_code == 2
    assert out.stderr == "stop"


_NON_SESSION_KINDS = [k for k in HookKind if k is not HookKind.SESSION_START]


@pytest.mark.parametrize("kind", _NON_SESSION_KINDS)
def test_hook_output_allow_with_empty_message_prints_nothing(kind: HookKind) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=True, message=""))
    assert out == HookOutput(stdout="", stderr="", exit_code=0)


@pytest.mark.parametrize("kind", _NON_SESSION_KINDS)
def test_hook_output_allow_with_message_prints_it_on_stderr_and_exits_0(
    kind: HookKind,
) -> None:
    out = _provider().hook_output(
        kind, HookDecision(allow=True, message="unknown usage: proceeding")
    )
    assert out == HookOutput(stdout="", stderr="unknown usage: proceeding", exit_code=0)


@pytest.mark.parametrize("kind", [HookKind.BEFORE_AGENT, HookKind.BEFORE_SHELL])
def test_hook_output_allow_message_leaves_stdout_empty(kind: HookKind) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=True, message="warn"))
    assert out.stdout == ""
    assert out.exit_code == 0


def test_hook_output_session_start_prints_message_on_stdout() -> None:
    out = _provider().hook_output(
        HookKind.SESSION_START, HookDecision(allow=True, message="resume here")
    )
    assert out.stdout == "resume here"
    assert out.stderr == ""
    assert out.exit_code == 0


def test_hook_output_session_start_with_empty_message_prints_nothing() -> None:
    out = _provider().hook_output(
        HookKind.SESSION_START, HookDecision(allow=True, message="")
    )
    assert out == HookOutput(stdout="", stderr="", exit_code=0)


@pytest.mark.parametrize("kind", _NEVER_EXIT_2)
def test_parse_hook_reply_and_stop_read_cwd(kind: HookKind) -> None:
    event = _provider().parse_hook(kind, _raw(cwd="/work/app"))
    assert event.cwd == Path("/work/app")
    assert event.kind is kind


@pytest.mark.parametrize("kind", _NEVER_EXIT_2)
def test_parse_hook_reply_and_stop_read_the_submitted_prompt(kind: HookKind) -> None:
    event = _provider().parse_hook(kind, _raw(cwd="/work/app", prompt="go ahead"))
    assert event.prompt == "go ahead"


@pytest.mark.parametrize("kind", _NEVER_EXIT_2)
def test_parse_hook_reply_and_stop_without_prompt_have_none(kind: HookKind) -> None:
    event = _provider().parse_hook(kind, _raw(cwd="/work/app"))
    assert event.prompt is None
    assert event.agent is None
    assert event.target_agent is None
    assert event.command is None
    assert event.paths == ()


@pytest.mark.parametrize("kind", _NEVER_EXIT_2)
def test_parse_hook_reply_and_stop_malformed_json_allow_everything(
    kind: HookKind,
) -> None:
    event = _provider().parse_hook(kind, "{")
    assert event == HookEvent(
        kind=kind,
        cwd=Path("."),
        agent=None,
        target_agent=None,
        prompt=None,
        command=None,
        paths=(),
    )


@pytest.mark.parametrize("kind", _OUTPUT_NEVER_BLOCK)
def test_hook_output_reply_and_stop_with_message_use_stderr_only(
    kind: HookKind,
) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=True, message="note"))
    assert out == HookOutput(stdout="", stderr="note", exit_code=0)


@pytest.mark.parametrize("kind", _OUTPUT_NEVER_BLOCK)
def test_hook_output_reply_and_stop_without_message_print_nothing(
    kind: HookKind,
) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=True, message=""))
    assert out == HookOutput(stdout="", stderr="", exit_code=0)


@pytest.mark.parametrize("kind", _OUTPUT_NEVER_BLOCK)
def test_hook_output_reply_and_stop_block_decision_still_exits_0(
    kind: HookKind,
) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=False, message="nope"))
    assert out == HookOutput(stdout="", stderr="nope", exit_code=0)


@pytest.mark.parametrize("kind", _OUTPUT_NEVER_BLOCK)
def test_hook_output_reply_and_stop_block_without_message_is_silent(
    kind: HookKind,
) -> None:
    out = _provider().hook_output(kind, HookDecision(allow=False, message=""))
    assert out == HookOutput(stdout="", stderr="", exit_code=0)


def _stop(tmp_path: Path, **fields: object) -> HookEvent:
    return _provider().parse_hook(HookKind.STOP, _raw(cwd="/work/app", **fields))


def _transcript(tmp_path: Path, entries: list[object]) -> Path:
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return path


def _assistant(text: str) -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def test_parse_stop_message_is_last_assistant_message_field() -> None:
    event = _provider().parse_hook(
        HookKind.STOP, _raw(cwd="/work/app", last_assistant_message="all done")
    )
    assert event.message == "all done"


def test_parse_stop_field_wins_over_the_transcript(tmp_path: Path) -> None:
    path = _transcript(tmp_path, [_assistant("from file")])
    event = _stop(
        tmp_path, last_assistant_message="from json", transcript_path=str(path)
    )
    assert event.message == "from json"


def test_parse_stop_reads_last_assistant_entry_of_transcript(tmp_path: Path) -> None:
    path = _transcript(
        tmp_path,
        [
            {"type": "user", "message": {"role": "user", "content": "hi"}},
            _assistant("first"),
            {"type": "user", "message": {"role": "user", "content": "more"}},
            _assistant("the last one"),
            {"type": "user", "message": {"role": "user", "content": "thanks"}},
        ],
    )
    event = _stop(tmp_path, transcript_path=str(path))
    assert event.message == "the last one"


def test_parse_stop_non_string_field_falls_back_to_transcript(tmp_path: Path) -> None:
    path = _transcript(tmp_path, [_assistant("fallback text")])
    event = _stop(tmp_path, last_assistant_message=42, transcript_path=str(path))
    assert event.message == "fallback text"


def test_parse_stop_missing_transcript_gives_none(tmp_path: Path) -> None:
    event = _stop(tmp_path, transcript_path=str(tmp_path / "absent.jsonl"))
    assert event.message is None


def test_parse_stop_without_field_or_path_gives_none(tmp_path: Path) -> None:
    assert _stop(tmp_path).message is None


def test_parse_stop_transcript_without_assistant_entry_gives_none(
    tmp_path: Path,
) -> None:
    path = _transcript(
        tmp_path, [{"type": "user", "message": {"role": "user", "content": "x"}}]
    )
    assert _stop(tmp_path, transcript_path=str(path)).message is None


def test_parse_stop_unreadable_transcript_gives_none(tmp_path: Path) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(b"\xff\xfe not json\n{{{\n")
    assert _stop(tmp_path, transcript_path=str(path)).message is None


def test_parse_stop_transcript_path_that_is_a_folder_gives_none(tmp_path: Path) -> None:
    assert _stop(tmp_path, transcript_path=str(tmp_path)).message is None


def test_parse_notification_reads_the_message_field() -> None:
    event = _provider().parse_hook(
        HookKind.NOTIFICATION,
        _raw(cwd="/work/app", message="Claude needs your permission to use Bash"),
    )
    assert event.message == "Claude needs your permission to use Bash"
    assert event.cwd == Path("/work/app")
    assert event.kind is HookKind.NOTIFICATION


def test_parse_notification_without_message_has_none() -> None:
    event = _provider().parse_hook(HookKind.NOTIFICATION, _raw(cwd="/work/app"))
    assert event.message is None


def test_parse_notification_lists_a_question_with_its_options() -> None:
    event = _provider().parse_hook(
        HookKind.NOTIFICATION,
        _raw(
            cwd="/work/app",
            tool_name="AskUserQuestion",
            tool_input={
                "questions": [
                    {
                        "question": "Which database?",
                        "options": [{"label": "SQLite"}, {"label": "Postgres"}],
                    }
                ]
            },
        ),
    )
    assert (
        event.message
        == "Which database?\n  - SQLite\n  - Postgres\nanswer it at the Mac"
    )
    assert event.cwd == Path("/work/app")


def test_parse_notification_lists_every_question_in_order() -> None:
    event = _provider().parse_hook(
        HookKind.NOTIFICATION,
        _raw(
            cwd="/work/app",
            tool_name="AskUserQuestion",
            tool_input={
                "questions": [
                    {"question": "First?", "options": [{"label": "a"}]},
                    {
                        "question": "Second?",
                        "options": [{"label": "b"}, {"label": "c"}],
                    },
                ]
            },
        ),
    )
    assert event.message == (
        "First?\n  - a\nSecond?\n  - b\n  - c\nanswer it at the Mac"
    )


def test_parse_notification_malformed_json_allow_everything() -> None:
    event = _provider().parse_hook(HookKind.NOTIFICATION, "{")
    assert event == HookEvent(
        kind=HookKind.NOTIFICATION,
        cwd=Path("."),
        agent=None,
        target_agent=None,
        prompt=None,
        command=None,
        paths=(),
    )


def _tool_only() -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [{"type": "tool_use", "name": "Bash", "input": {}}],
        },
    }


def test_parse_stop_skips_a_last_assistant_entry_without_text(tmp_path: Path) -> None:
    path = _transcript(tmp_path, [_assistant("earlier words"), _tool_only()])
    assert _stop(tmp_path, transcript_path=str(path)).message == "earlier words"


def test_parse_stop_no_assistant_entry_has_text_gives_none(tmp_path: Path) -> None:
    path = _transcript(tmp_path, [_tool_only(), _tool_only()])
    assert _stop(tmp_path, transcript_path=str(path)).message is None


def test_parse_stop_reads_assistant_content_given_as_a_plain_string(
    tmp_path: Path,
) -> None:
    entry = {"type": "assistant", "message": {"role": "assistant", "content": "plain"}}
    path = _transcript(tmp_path, [entry])
    assert _stop(tmp_path, transcript_path=str(path)).message == "plain"


@pytest.mark.parametrize("bad_message", ["text", 5, ["x"], None])
def test_parse_stop_skips_an_entry_whose_message_is_not_an_object(
    tmp_path: Path, bad_message: object
) -> None:
    bad = {"type": "assistant", "message": bad_message}
    with_earlier = _transcript(tmp_path, [_assistant("earlier"), bad])
    assert _stop(tmp_path, transcript_path=str(with_earlier)).message == "earlier"
    only_bad = tmp_path / "only.jsonl"
    only_bad.write_text(json.dumps(bad) + "\n")
    assert _stop(tmp_path, transcript_path=str(only_bad)).message is None


@pytest.mark.parametrize("bad_content", [5, {"a": 1}, None])
def test_parse_stop_skips_an_entry_whose_content_is_not_a_string_or_list(
    tmp_path: Path, bad_content: object
) -> None:
    bad = {
        "type": "assistant",
        "message": {"role": "assistant", "content": bad_content},
    }
    with_earlier = _transcript(tmp_path, [_assistant("earlier"), bad])
    assert _stop(tmp_path, transcript_path=str(with_earlier)).message == "earlier"
    only_bad = tmp_path / "only.jsonl"
    only_bad.write_text(json.dumps(bad) + "\n")
    assert _stop(tmp_path, transcript_path=str(only_bad)).message is None


def test_parse_notification_skips_a_question_that_is_not_an_object() -> None:
    event = _provider().parse_hook(
        HookKind.NOTIFICATION,
        _raw(
            cwd="/work/app",
            tool_name="AskUserQuestion",
            tool_input={
                "questions": [
                    "just a string",
                    {"question": "Which?", "options": [{"label": "a"}]},
                    7,
                    {"question": "Then?", "options": [{"label": "b"}]},
                ]
            },
        ),
    )
    assert event.message == "Which?\n  - a\nThen?\n  - b\nanswer it at the Mac"


def test_parse_hook_too_deeply_nested_json_gives_allow_everything_event() -> None:
    event = _provider().parse_hook(HookKind.BEFORE_SHELL, "[" * 100000)
    assert event == HookEvent(
        kind=HookKind.BEFORE_SHELL,
        cwd=Path("."),
        agent=None,
        target_agent=None,
        prompt=None,
        command=None,
        paths=(),
    )


def test_parse_stop_too_deeply_nested_transcript_line_is_skipped(
    tmp_path: Path,
) -> None:
    path = tmp_path / "session.jsonl"
    path.write_text(json.dumps(_assistant("kept")) + "\n" + "[" * 100000 + "\n")
    assert _stop(tmp_path, transcript_path=str(path)).message == "kept"
