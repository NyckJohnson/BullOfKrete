"""Tests for `LiveHeadless` in `bull.Modules.claude_code.headless` (feature night-run)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bull.Modules.claude_code.headless import LiveHeadless
from bull.Modules.foundation.Contracts import RunResult, ToolMissing
from bull.Modules.foundation.mocks import MockFiles, MockRunner
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.night.Contracts import SessionOutcome
from bull.Modules.plugin_text.mocks import MockPluginText
from bull.Modules.settings.mocks import MockSettings

LOCAL = ".claude/settings.local.json"


class _Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.app = tmp_path / "app"
        self.worktree = tmp_path / "worktree"
        self.app.mkdir()
        self.worktree.mkdir()
        self.runner = MockRunner()
        self.files = MockFiles()
        self.git = MockGit()
        self.settings = MockSettings()
        self.settings_paths: list[Path] = []
        self.headless = LiveHeadless(
            MockPluginText(), self.runner, self.files, self.git, self._settings_for
        )

    def _settings_for(self, path: Path) -> MockSettings:
        self.settings_paths.append(path)
        return self.settings

    def ignored(self, yes: bool) -> None:
        self.runner.results["git"] = RunResult(
            argv=("git",), returncode=0 if yes else 1, stdout="", stderr="", seconds=0.0
        )

    def claude_calls(self) -> list[tuple[object, ...]]:
        return [
            c[1]
            for c in self.runner.calls
            if c[0] == "run" and c[1][0] and c[1][0][0] == "claude"  # type: ignore[index]
        ]

    def answer(self, stdout: str, code: int = 0, stderr: str = "") -> None:
        self.runner.results["claude"] = RunResult(
            argv=("claude",), returncode=code, stdout=stdout, stderr=stderr, seconds=1.0
        )

    def run(self, timeout: float = 60.0, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
        return self.headless.run(self.worktree, "/bull:night", env or {}, timeout)

    def exclude_lines(self) -> list[str]:
        path = self.git.git_dir / "info" / "exclude"
        return self.files.texts.get(path, "").splitlines()


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


def _ok(result: str) -> str:
    return json.dumps({"type": "result", "is_error": False, "result": result})


# ---- prepare ----


def test_prepare_renders_plugin_into_worktree(rig: _Rig) -> None:
    rig.headless.prepare(rig.app, rig.worktree)
    plugin = rig.worktree / ".bull" / "plugin"
    assert (plugin / ".claude-plugin" / "plugin.json").is_file()
    assert (plugin / "commands" / "status.md").is_file()
    assert (plugin / "orchestrator.md").is_file()


def test_prepare_uses_the_worktrees_settings(rig: _Rig) -> None:
    rig.settings.values["models.reviewer"] = "haiku"
    rig.headless.prepare(rig.app, rig.worktree)
    assert rig.worktree in rig.settings_paths
    text = (rig.worktree / ".bull" / "plugin" / "agents" / "reviewer.md").read_text(
        "utf-8"
    )
    assert "model: haiku" in text.split("---")[1]


def test_prepare_copies_local_settings_into_worktree(rig: _Rig) -> None:
    body = '{"permissions": {"allow": ["Bash(ls)"]}}\n'
    rig.files.texts[rig.app / LOCAL] = body
    rig.headless.prepare(rig.app, rig.worktree)
    assert rig.files.texts[rig.worktree / LOCAL] == body


def test_prepare_without_local_settings_copies_nothing(rig: _Rig) -> None:
    rig.headless.prepare(rig.app, rig.worktree)
    assert rig.worktree / LOCAL not in rig.files.texts
    assert (rig.worktree / ".bull" / "plugin" / "orchestrator.md").is_file()


def test_prepare_excludes_copy_when_git_does_not_ignore_it(rig: _Rig) -> None:
    rig.files.texts[rig.app / LOCAL] = "{}\n"
    rig.ignored(False)
    rig.headless.prepare(rig.app, rig.worktree)
    assert any(line.strip().lstrip("/") == LOCAL for line in rig.exclude_lines())


def test_prepare_leaves_exclude_alone_when_git_already_ignores_it(rig: _Rig) -> None:
    rig.files.texts[rig.app / LOCAL] = "{}\n"
    rig.ignored(True)
    rig.headless.prepare(rig.app, rig.worktree)
    assert rig.exclude_lines() == []


# ---- run: the call ----


def test_run_calls_claude_headless_in_the_worktree(rig: _Rig) -> None:
    rig.answer(_ok("done"))
    rig.run(timeout=123.0, env={"BULL_NIGHT": "1"})
    (call,) = rig.claude_calls()
    argv, cwd, env, timeout = call
    assert argv == (
        "claude",
        "-p",
        "/bull:night",
        "--plugin-dir",
        str(rig.worktree / ".bull" / "plugin"),
        "--output-format",
        "json",
    )
    assert cwd == rig.worktree
    assert env is not None and env["BULL_NIGHT"] == "1"  # type: ignore[index]
    assert timeout == 123.0


def test_run_passes_no_permission_flags(rig: _Rig) -> None:
    rig.answer(_ok("done"))
    rig.run()
    argv = rig.claude_calls()[0][0]
    options = [a for a in argv if str(a).startswith("-")]  # type: ignore[attr-defined]
    assert not any("permission" in a or "dangerously" in a for a in options)


def test_run_looks_claude_up_on_path_at_call_time(rig: _Rig) -> None:
    rig.answer(_ok("done"))
    rig.run()
    assert ("which", ("claude",)) in rig.runner.calls


# ---- run: outcomes ----


def test_finished_detail_is_last_line_of_result(rig: _Rig) -> None:
    rig.answer(_ok("first\nsecond\nall merged"))
    out = rig.run()
    assert out.outcome is SessionOutcome.FINISHED
    assert out.detail == "all merged"


@pytest.mark.parametrize(
    "text",
    ["usage limit reached", "Rate Limit exceeded", "LIMIT REACHED for today"],
)
def test_limit_text_in_output_gives_usage_limit(rig: _Rig, text: str) -> None:
    rig.answer(json.dumps({"is_error": True, "result": text}), code=1, stderr="")
    assert rig.run().outcome is SessionOutcome.USAGE_LIMIT


def test_limit_text_on_stderr_gives_usage_limit(rig: _Rig) -> None:
    rig.answer("", code=1, stderr="Error: Claude usage limit reached")
    assert rig.run().outcome is SessionOutcome.USAGE_LIMIT


def test_timeout_gives_cut_off(rig: _Rig) -> None:
    rig.answer("partial", code=124, stderr="timed out after 60s")
    assert rig.run(timeout=60.0).outcome is SessionOutcome.CUT_OFF


def test_nonzero_exit_fails_with_exit_code(rig: _Rig) -> None:
    rig.answer("", code=7, stderr="boom")
    out = rig.run()
    assert out.outcome is SessionOutcome.FAILED
    assert "7" in out.detail
    assert "boom" in out.detail


def test_failed_detail_keeps_only_last_20_lines(rig: _Rig) -> None:
    rig.answer("\n".join(f"line{i}" for i in range(1, 31)), code=2)
    out = rig.run()
    assert out.outcome is SessionOutcome.FAILED
    assert "line30" in out.detail
    assert "line11" in out.detail
    assert "line10\n" not in out.detail + "\n"
    assert "line1\n" not in out.detail + "\n"


def test_is_error_true_fails_even_with_exit_zero(rig: _Rig) -> None:
    rig.answer(json.dumps({"is_error": True, "result": "tool exploded"}))
    assert rig.run().outcome is SessionOutcome.FAILED


def test_unparseable_output_fails(rig: _Rig) -> None:
    rig.answer("this is not json")
    out = rig.run()
    assert out.outcome is SessionOutcome.FAILED
    assert "this is not json" in out.detail


def test_empty_output_with_exit_zero_fails(rig: _Rig) -> None:
    rig.answer("")
    assert rig.run().outcome is SessionOutcome.FAILED


# ---- run: the session's own failure never raises ----


def test_claude_not_on_path_fails_without_starting_a_process(rig: _Rig) -> None:
    del rig.runner.tools["claude"]
    out = rig.run()
    assert out.outcome is SessionOutcome.FAILED
    assert rig.claude_calls() == []
    assert not rig.runner.spawned


def test_runner_raising_tool_missing_fails_instead_of_raising(rig: _Rig) -> None:
    def boom(*args: object, **kwargs: object) -> RunResult:
        raise ToolMissing("claude is not installed")

    rig.runner.run = boom  # type: ignore[method-assign]
    out = rig.run()
    assert out.outcome is SessionOutcome.FAILED
    assert "claude" in out.detail


# ---- prepare: the info/exclude entry ----


@pytest.mark.parametrize("pad", ["", "  "])
def test_prepare_does_not_duplicate_an_existing_exclude_entry(
    rig: _Rig, pad: str
) -> None:
    rig.files.texts[rig.app / LOCAL] = "{}\n"
    rig.ignored(False)
    rig.headless.prepare(rig.app, rig.worktree)  # writes the entry once
    (entry,) = [
        line for line in rig.exclude_lines() if line.strip().lstrip("/") == LOCAL
    ]
    path = rig.git.git_dir / "info" / "exclude"
    rig.files.texts[path] = pad + entry + pad + "\n"
    rig.headless.prepare(rig.app, rig.worktree)
    entries = [
        line for line in rig.exclude_lines() if line.strip().lstrip("/") == LOCAL
    ]
    assert len(entries) == 1


def test_prepare_appends_entry_on_its_own_line_after_unterminated_text(
    rig: _Rig,
) -> None:
    rig.files.texts[rig.app / LOCAL] = "{}\n"
    rig.files.texts[rig.git.git_dir / "info" / "exclude"] = "*.log"
    rig.ignored(False)
    rig.headless.prepare(rig.app, rig.worktree)
    lines = rig.exclude_lines()
    assert lines[0] == "*.log"
    assert len(lines) == 2
    assert lines[1].strip().lstrip("/") == LOCAL


def test_prepare_treats_a_git_error_from_check_ignore_as_not_ignored(
    rig: _Rig,
) -> None:
    rig.files.texts[rig.app / LOCAL] = "{}\n"
    rig.runner.results["git"] = RunResult(
        argv=("git",), returncode=128, stdout="", stderr="fatal: error", seconds=0.0
    )
    rig.headless.prepare(rig.app, rig.worktree)
    assert any(line.strip().lstrip("/") == LOCAL for line in rig.exclude_lines())


@pytest.mark.parametrize(
    "payload",
    [
        {"is_error": False},
        {"is_error": False, "result": None},
        {"is_error": False, "result": 42},
    ],
)
def test_finished_with_empty_detail_when_result_is_missing_or_not_a_string(
    rig: _Rig, payload: dict[str, object]
) -> None:
    rig.answer(json.dumps(payload))
    out = rig.run()
    assert out.outcome is SessionOutcome.FINISHED
    assert out.detail == ""
