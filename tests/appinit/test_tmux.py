"""Tests for `bull.Modules.appinit.tmux` (spec: appinit Behavior spec, "Tmux (feature gui)")."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from bull.Modules.appinit.tmux import LiveTmux
from bull.Modules.foundation.Contracts import BullError, RunResult, ToolMissing
from bull.Modules.foundation.mocks import MockRunner


def make(installed: bool = True) -> tuple[LiveTmux, MockRunner]:
    runner = MockRunner()
    if installed:
        runner.tools["tmux"] = Path("/usr/bin/tmux")
    return LiveTmux(runner, {}), runner


def result(argv: list[str], code: int) -> RunResult:
    return RunResult(
        argv=tuple(argv), returncode=code, stdout="", stderr="", seconds=0.0
    )


def digest(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:6]


def test_available_when_tmux_is_on_path() -> None:
    tmux, runner = make(installed=True)
    assert tmux.available() is True
    assert ("which", ("tmux",)) in runner.calls


def test_unavailable_when_tmux_is_missing() -> None:
    tmux, _ = make(installed=False)
    assert tmux.available() is False


def test_session_name_is_folder_and_short_hash_of_the_path() -> None:
    tmux, _ = make()
    root = Path("/Users/sam/code/tally")
    assert tmux.session_name(root) == f"bull-tally-{digest('/Users/sam/code/tally')}"


def test_session_name_hash_is_six_lowercase_hex_digits() -> None:
    tmux, _ = make()
    name = tmux.session_name(Path("/a/b/app"))
    assert re.fullmatch(r"bull-app-[0-9a-f]{6}", name)


def test_session_name_keeps_letters_digits_underscore_and_dash() -> None:
    tmux, _ = make()
    name = tmux.session_name(Path("/x/My_App-2"))
    assert name == f"bull-My_App-2-{digest('/x/My_App-2')}"


@pytest.mark.parametrize(
    ("folder", "clean"),
    [
        ("my app", "my-app"),
        ("a.b", "a-b"),
        ("a:b", "a-b"),
        ("café", "caf-"),
        ("x/y".replace("/", "+"), "x-y"),
    ],
)
def test_session_name_replaces_unsafe_characters_with_dashes(
    folder: str, clean: str
) -> None:
    tmux, _ = make()
    root = Path("/work") / folder
    assert tmux.session_name(root) == f"bull-{clean}-{digest(str(root))}"


def test_same_named_folders_in_different_places_get_different_names() -> None:
    tmux, _ = make()
    first = tmux.session_name(Path("/one/tally"))
    second = tmux.session_name(Path("/two/tally"))
    assert first != second
    assert first.startswith("bull-tally-") and second.startswith("bull-tally-")


def test_session_name_is_stable_for_the_same_path() -> None:
    tmux, _ = make()
    assert tmux.session_name(Path("/one/tally")) == tmux.session_name(
        Path("/one/tally")
    )


def test_running_asks_tmux_for_the_exact_session_name() -> None:
    tmux, runner = make()
    tmux.running("bull-tally-3f9a2c")
    runs = [c for c in runner.calls if c[0] == "run"]
    assert len(runs) == 1
    argv = runs[0][1][0]
    assert argv == ("tmux", "has-session", "-t", "=bull-tally-3f9a2c")


def test_running_is_true_when_has_session_exits_zero() -> None:
    tmux, runner = make()
    runner.results["tmux"] = result(["tmux"], 0)
    assert tmux.running("bull-tally-3f9a2c") is True


@pytest.mark.parametrize("code", [1, 2, 127])
def test_running_is_false_when_has_session_exits_non_zero(code: int) -> None:
    tmux, runner = make()
    runner.results["tmux"] = result(["tmux"], code)
    assert tmux.running("bull-tally-3f9a2c") is False


def test_running_is_false_when_tmux_is_missing() -> None:
    tmux, runner = make(installed=False)
    runner.results["tmux"] = result(["tmux"], 0)
    assert tmux.running("bull-tally-3f9a2c") is False


def test_running_is_false_when_the_command_cannot_run() -> None:
    class Failing(MockRunner):
        def run(self, argv, cwd, env=None, timeout=None):  # type: ignore[no-untyped-def]
            raise ToolMissing("tmux is not installed", "install tmux")

    runner = Failing()
    runner.tools["tmux"] = Path("/usr/bin/tmux")
    assert LiveTmux(runner, {}).running("bull-tally-3f9a2c") is False


# ---- feature auto-resume-after-usage-pause: current_session and send_line ----


class Scripted(MockRunner):
    """Answers each run with the next scripted result (or raises it)."""

    def __init__(self, *answers: RunResult | Exception) -> None:
        super().__init__()
        self.tools["tmux"] = Path("/usr/bin/tmux")
        self.answers = list(answers)

    def run(self, argv, cwd, env=None, timeout=None):  # type: ignore[no-untyped-def]
        super().run(argv, cwd, env, timeout)
        answer = self.answers.pop(0) if self.answers else result(list(argv), 0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def argvs(self) -> list[tuple[str, ...]]:
        return [call[1][0] for call in self.calls if call[0] == "run"]  # type: ignore[misc]


def out(stdout: str = "", stderr: str = "", code: int = 0) -> RunResult:
    return RunResult(
        argv=("tmux",), returncode=code, stdout=stdout, stderr=stderr, seconds=0.0
    )


def test_current_session_is_none_when_tmux_env_is_unset_and_runs_nothing() -> None:
    runner = Scripted(out("bull-x-1\n"))
    assert LiveTmux(runner, {}).current_session() is None
    assert runner.argvs() == []


def test_current_session_asks_tmux_for_the_session_name() -> None:
    runner = Scripted(out("bull-tally-3f9a2c\n"))
    tmux = LiveTmux(runner, {"TMUX": "/tmp/tmux-501/default,123,0"})
    assert tmux.current_session() == "bull-tally-3f9a2c"
    assert runner.argvs() == [("tmux", "display-message", "-p", "#{session_name}")]


def test_current_session_is_none_when_the_command_fails() -> None:
    runner = Scripted(out("", "no server", 1))
    assert LiveTmux(runner, {"TMUX": "x"}).current_session() is None


@pytest.mark.parametrize(
    "error", [ToolMissing("tmux is not installed", "install tmux"), OSError("boom")]
)
def test_current_session_is_none_when_the_runner_raises(error: Exception) -> None:
    runner = Scripted(error)
    assert LiveTmux(runner, {"TMUX": "x"}).current_session() is None


def test_send_line_types_the_text_then_enter() -> None:
    runner = Scripted()
    LiveTmux(runner, {}).send_line("bull-tally-3f9a2c", "/clear")
    assert runner.argvs() == [
        ("tmux", "send-keys", "-t", "=bull-tally-3f9a2c:", "-l", "--", "/clear"),
        ("tmux", "send-keys", "-t", "=bull-tally-3f9a2c:", "Enter"),
    ]


def test_send_line_passes_a_trailing_semicolon_escaped() -> None:
    runner = Scripted()
    LiveTmux(runner, {}).send_line("s", "echo a;")
    assert runner.argvs()[0][-1] == r"echo a\;"


def test_send_line_passes_a_semicolon_elsewhere_as_is() -> None:
    runner = Scripted()
    LiveTmux(runner, {}).send_line("s", "a; b")
    assert runner.argvs()[0][-1] == "a; b"


def test_send_line_escapes_only_the_last_of_several_trailing_semicolons() -> None:
    runner = Scripted()
    LiveTmux(runner, {}).send_line("s", "a;;")
    assert runner.argvs()[0][-1] == r"a;\;"


def test_send_line_failing_to_type_raises_and_sends_no_enter() -> None:
    runner = Scripted(out("", "can't find session: gone\n", 1))
    with pytest.raises(BullError) as caught:
        LiveTmux(runner, {}).send_line("gone", "/clear")
    assert "couldn't type into gone" in caught.value.message
    assert "can't find session: gone" in caught.value.message
    assert len(runner.argvs()) == 1


def test_send_line_failing_enter_raises() -> None:
    runner = Scripted(out(), out("", "server exited\n", 1))
    with pytest.raises(BullError) as caught:
        LiveTmux(runner, {}).send_line("s1", "/clear")
    assert "couldn't type into s1" in caught.value.message
    assert "server exited" in caught.value.message
