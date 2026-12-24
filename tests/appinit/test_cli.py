"""Tests for `bull.Modules.appinit.cli` (the 2026-11-08 `register(commands, <providers>)` convention).

Providers assumed (keyword): `app_init`, `doctor` (zero-argument, typed by protocol) and
`stack_init` (zero-argument provider of a `Callable[[Path], InitResult]`, i.e. the live
`LiveAppInit.init_stack`) and, feature gui, `registry` (zero-argument provider of an
`AppRegistry`; the spec left the name open).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shlex
from collections.abc import Callable
from pathlib import Path

import pytest

from bull.Modules.appinit.cli import register
from bull.Modules.appinit.Contracts import DoctorReport, InitResult
from bull.Modules.appinit.mocks import (
    MockAppInit,
    MockAppRegistry,
    MockDoctor,
)
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.stacks.Contracts import CheckItem


class Harness:
    def __init__(self, before_open: Callable[[], str | None] | None = None) -> None:
        self.app_init = MockAppInit()
        self.doctor = MockDoctor()
        self.registry = MockAppRegistry()
        self.stack_calls: list[Path] = []
        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        extra: dict[str, Callable[[], str | None]] = {}
        if before_open is not None:
            extra["before_open"] = before_open
        register(
            commands,
            app_init=lambda: self.app_init,
            doctor=lambda: self.doctor,
            registry=lambda: self.registry,
            stack_init=lambda: self._stack_init,
            **extra,
        )

    def _stack_init(self, path: Path) -> InitResult:
        self.stack_calls.append(path)
        return InitResult(path, created=True, relinked=False, adopting=False)

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(list(argv))
        out = io.StringIO()
        code = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def h() -> Harness:
    return Harness()


# --- init ------------------------------------------------------------------------------


def test_init_calls_app_init_with_the_path_and_no_adopt(
    h: Harness, tmp_path: Path
) -> None:
    code, _ = h.run("init", str(tmp_path))
    assert code == 0
    assert h.app_init.calls == [("init", (tmp_path, False))]


def test_init_prints_the_app_root(h: Harness, tmp_path: Path) -> None:
    _, out = h.run("init", str(tmp_path))
    assert str(tmp_path) in out


def test_init_adopt_passes_adopt_true(h: Harness, tmp_path: Path) -> None:
    code, _ = h.run("init", str(tmp_path), "--adopt")
    assert code == 0
    assert h.app_init.calls == [("init", (tmp_path, True))]


def test_init_defaults_to_the_current_folder(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    h.run("init")
    ((_, (path, adopt)),) = h.app_init.calls
    assert isinstance(path, Path)
    assert path.resolve() == tmp_path.resolve()
    assert adopt is False


def test_init_stack_uses_the_stack_initializer_not_app_init(
    h: Harness, tmp_path: Path
) -> None:
    code, out = h.run("init", str(tmp_path / "go_cli"), "--stack")
    assert code == 0
    assert h.stack_calls == [tmp_path / "go_cli"]
    assert h.app_init.calls == []
    assert str(tmp_path / "go_cli") in out


def test_init_lets_a_bull_error_propagate(h: Harness, tmp_path: Path) -> None:
    class Refusing(MockAppInit):
        def init(self, path: Path, adopt: bool = False) -> InitResult:
            raise BullError("not empty", "use --adopt")

    h.app_init = Refusing()
    with pytest.raises(BullError):
        h.run("init", str(tmp_path))


# --- open ------------------------------------------------------------------------------


def test_open_print_command_prints_the_argv_and_does_not_exec(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execs: list[object] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    code, out = h.run("open", str(tmp_path), "--print-command")
    assert code == 0
    assert shlex.split(out) == [
        "claude",
        "--plugin-dir",
        str(tmp_path / ".bull" / "plugin"),
    ]
    assert execs == []


def test_open_passes_the_path_and_claude_args_after_double_dash(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "execvp", lambda *a: None)
    h.run("open", str(tmp_path), "--print-command", "--", "--resume", "x")
    assert h.app_init.calls == [("open_argv", (tmp_path, ("--resume", "x")))]


def test_open_print_command_includes_the_extra_args(h: Harness, tmp_path: Path) -> None:
    _, out = h.run("open", str(tmp_path), "--print-command", "--", "--resume", "x")
    assert shlex.split(out)[-2:] == ["--resume", "x"]


def test_open_without_extra_args_passes_an_empty_list(
    h: Harness, tmp_path: Path
) -> None:
    h.run("open", str(tmp_path), "--print-command")
    assert h.app_init.calls == [("open_argv", (tmp_path, ()))]


def test_open_replaces_the_process_with_the_argv(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execs: list[tuple[object, ...]] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    _, out = h.run("open", str(tmp_path), "--", "--resume", "x")
    argv = [
        "claude",
        "--plugin-dir",
        str(tmp_path / ".bull" / "plugin"),
        "--resume",
        "x",
    ]
    assert execs == [("claude", argv)]
    assert out == ""


def test_open_lets_a_bull_error_propagate_without_exec(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Refusing(MockAppInit):
        def open_argv(self, path: Path, extra: object, tmux: bool = False) -> list[str]:
            raise BullError("not a bull app", "run bull init")

    execs: list[object] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    h.app_init = Refusing()
    with pytest.raises(BullError):
        h.run("open", str(tmp_path))
    assert execs == []


# --- doctor ----------------------------------------------------------------------------


def test_doctor_ok_exits_zero_and_prints_the_items(h: Harness) -> None:
    code, out = h.run("doctor")
    assert code == 0
    assert "python 3.12.4" in out
    assert "git 2.47.0" in out
    assert h.doctor.calls == [("run", ())]


def test_doctor_not_ok_exits_one_and_prints_each_fix(h: Harness) -> None:
    h.doctor.report = DoctorReport(
        items=(
            CheckItem(True, "python 3.12.4", ""),
            CheckItem(False, "uv not found", "install uv: https://docs.astral.sh/uv/"),
            CheckItem(False, "git not found", "install git: https://git-scm.com/"),
        ),
        stacks=(),
    )
    code, out = h.run("doctor")
    assert code == 1
    assert "install uv: https://docs.astral.sh/uv/" in out
    assert "install git: https://git-scm.com/" in out


def test_doctor_with_only_stack_tools_missing_still_exits_zero(h: Harness) -> None:
    code, out = h.run("doctor")
    assert h.doctor.report.stacks[1][1][0].ok is False
    assert code == 0
    assert "go_cli" in out


def test_doctor_json_writes_only_json_with_ok_items_and_stacks(h: Harness) -> None:
    code, out = h.run("doctor", "--json")
    data = json.loads(out)
    assert code == 0
    assert data["ok"] is True
    assert {"item": "uv 0.13.1", "ok": True, "fix": ""} in data["items"]
    assert [s["name"] for s in data["stacks"]] == ["python_cli", "go_cli"]
    go = data["stacks"][1]["items"][0]
    assert go == {"item": "go", "ok": False, "fix": "install Go: https://go.dev/dl/"}


def test_doctor_json_exits_one_when_not_ok(h: Harness) -> None:
    h.doctor.report = DoctorReport(
        items=(CheckItem(False, "git not found", "install git"),), stacks=()
    )
    code, out = h.run("doctor", "--json")
    assert code == 1
    assert json.loads(out)["ok"] is False


# --- open: argument splitting ----------------------------------------------------------


@pytest.mark.parametrize("extra", [("-p", "hi"), ("--model", "x")])
def test_open_without_a_path_sends_args_after_double_dash_to_claude(
    h: Harness, extra: tuple[str, ...]
) -> None:
    _, out = h.run("open", "--print-command", "--", *extra)
    assert h.app_init.calls == [("open_argv", (Path("."), extra))]
    assert shlex.split(out)[-len(extra) :] == list(extra)


def test_open_with_a_path_does_not_pass_the_double_dash_on(
    h: Harness,
) -> None:
    h.run("open", "app", "--print-command", "--", "hi")
    assert h.app_init.calls == [("open_argv", (Path("app"), ("hi",)))]


def test_open_without_a_path_reads_a_doubled_double_dash_as_one_separator(
    h: Harness,
) -> None:
    h.run("open", "--print-command", "--", "--", "x")
    assert h.app_init.calls == [("open_argv", (Path("."), ("x",)))]


def test_open_with_a_path_reads_a_doubled_double_dash_as_one_separator(
    h: Harness,
) -> None:
    h.run("open", "app", "--print-command", "--", "--", "x")
    assert h.app_init.calls == [("open_argv", (Path("app"), ("x",)))]


# --- init: relinked message ------------------------------------------------------------


def test_init_on_an_existing_app_prints_the_relinked_message(
    h: Harness, tmp_path: Path
) -> None:
    class Relinking(MockAppInit):
        def init(self, path: Path, adopt: bool = False) -> InitResult:
            return InitResult(path, created=False, relinked=True, adopting=False)

    h.app_init = Relinking()
    code, out = h.run("init", str(tmp_path))
    assert code == 0
    assert f"relinked the bull app at {tmp_path}" in out


# --- open --tmux (feature gui) ---------------------------------------------------------

TMUX_ARGV = [
    "tmux",
    "new-session",
    "-s",
    "bull-app-9e8d7c",
    "-c",
]


def test_plain_open_passes_tmux_false(h: Harness, tmp_path: Path) -> None:
    h.run("open", str(tmp_path), "--print-command")
    assert h.app_init.tmux_flags == [False]


def test_open_tmux_passes_tmux_true(h: Harness, tmp_path: Path) -> None:
    h.run("open", str(tmp_path), "--tmux", "--print-command")
    assert h.app_init.tmux_flags == [True]


def test_open_tmux_print_command_prints_the_tmux_argv_as_one_quoted_line(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execs: list[object] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    code, out = h.run("open", str(tmp_path), "--tmux", "--print-command")
    assert code == 0
    assert out.count("\n") == 1
    argv = shlex.split(out)
    assert argv[:2] == ["tmux", "new-session"]
    assert str(tmp_path) in argv
    assert execs == []


def test_open_tmux_passes_the_claude_args_through(h: Harness, tmp_path: Path) -> None:
    _, out = h.run("open", str(tmp_path), "--tmux", "--print-command", "--", "-p", "x")
    assert h.app_init.calls == [("open_argv", (tmp_path, ("-p", "x")))]
    assert shlex.split(out)[-2:] == ["-p", "x"]


def test_open_tmux_replaces_the_process_with_the_tmux_argv(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execs: list[tuple[object, ...]] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    h.run("open", str(tmp_path), "--tmux")
    ((program, argv),) = execs
    assert program == "tmux"
    assert isinstance(argv, list)
    assert argv[:2] == ["tmux", "new-session"]


def test_open_tmux_lets_a_bull_error_propagate_without_exec(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NoTmux(MockAppInit):
        def open_argv(self, path: Path, extra: object, tmux: bool = False) -> list[str]:
            raise BullError("tmux is not installed", "install tmux")

    execs: list[object] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    h.app_init = NoTmux()
    with pytest.raises(BullError) as raised:
        h.run("open", str(tmp_path), "--tmux")
    assert raised.value.message == "tmux is not installed"
    assert execs == []


# --- doctor: optional items (feature gui) ----------------------------------------------


def test_doctor_prints_the_optional_items_under_an_optional_heading(
    h: Harness,
) -> None:
    code, out = h.run("doctor")
    assert code == 0
    assert "Optional:" in out
    assert out.index("Optional:") < out.index("tmux 3.5a")


def test_doctor_prints_a_missing_optional_tool_with_its_fix_and_exits_zero(
    h: Harness,
) -> None:
    h.doctor.report = DoctorReport(
        items=(CheckItem(True, "python 3.12.4", ""),),
        stacks=(),
        optional=(
            CheckItem(False, "tmux not found", "install tmux: brew install tmux"),
        ),
    )
    code, out = h.run("doctor")
    assert code == 0
    assert "tmux not found" in out
    assert "install tmux: brew install tmux" in out


def test_doctor_json_adds_optional_items_like_items(h: Harness) -> None:
    _, out = h.run("doctor", "--json")
    data = json.loads(out)
    assert data["optional"] == [{"item": "tmux 3.5a", "ok": True, "fix": ""}]
    assert data["ok"] is True


def test_doctor_json_optional_is_empty_when_there_are_none(h: Harness) -> None:
    h.doctor.report = DoctorReport(
        items=(CheckItem(True, "python 3.12.4", ""),), stacks=()
    )
    _, out = h.run("doctor", "--json")
    assert json.loads(out)["optional"] == []


def test_doctor_json_exit_code_ignores_a_failing_optional_item(h: Harness) -> None:
    h.doctor.report = DoctorReport(
        items=(CheckItem(True, "python 3.12.4", ""),),
        stacks=(),
        optional=(CheckItem(False, "tmux not found", "install tmux"),),
    )
    code, out = h.run("doctor", "--json")
    assert code == 0
    assert json.loads(out)["optional"][0]["ok"] is False


# --- apps (feature gui) ----------------------------------------------------------------

TALLY = "/Users/sam/code/tally"
RECIPES = "/Users/sam/code/recipes"
STACKS = "/Users/sam/code/python_cli_stacks"


NIGHT = (
    "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
    " — `.bull/run/night/2026-12-08.md`; `bull night seen` when read"
)


def _line(out: str, path: str) -> str:
    lines = [ln for ln in out.splitlines() if path in ln]
    assert len(lines) == 1, out
    return lines[0]


def test_apps_prints_one_line_per_entry_sorted_by_name(h: Harness) -> None:
    code, out = h.run("apps")
    assert code == 0
    lines = [ln for ln in out.splitlines() if ln.strip() and not ln[0].isspace()]
    assert len(lines) == 3
    assert [STACKS in lines[0], RECIPES in lines[1], TALLY in lines[2]] == [True] * 3


def test_apps_line_names_the_app_its_kind_path_and_tmux_session(h: Harness) -> None:
    _, out = h.run("apps")
    tally = _line(out, TALLY)
    assert tally.split()[0] == "tally"
    assert "app" in tally.split()
    assert "bull-tally-3f9a2c" in tally
    stacks = _line(out, STACKS)
    assert "stack" in stacks.split()
    assert "bull-python_cli_stacks-0c5d9b" in stacks


def test_apps_marks_a_missing_folder(h: Harness) -> None:
    _, out = h.run("apps")
    assert "missing" in _line(out, RECIPES)
    assert "missing" not in _line(out, TALLY)
    assert "missing" not in _line(out, STACKS)


def test_apps_marks_a_running_session(h: Harness) -> None:
    _, out = h.run("apps")
    assert "running" in _line(out, TALLY)
    assert "running" not in _line(out, RECIPES)
    assert "running" not in _line(out, STACKS)


def test_apps_with_nothing_registered_says_so(h: Harness) -> None:
    h.registry.kinds.clear()
    code, out = h.run("apps")
    assert code == 0
    assert out.strip() == "no apps registered"


def test_apps_json_has_the_public_shape(h: Harness) -> None:
    code, out = h.run("apps", "--json")
    assert code == 0
    data = json.loads(out)
    assert set(data) == {"schema_version", "apps"}
    assert data["schema_version"] == 1
    assert data["apps"] == [
        {
            "name": "python_cli_stacks",
            "path": STACKS,
            "kind": "stack",
            "exists": True,
            "tmux_session": "bull-python_cli_stacks-0c5d9b",
            "running": False,
            "night": None,
        },
        {
            "name": "recipes",
            "path": RECIPES,
            "kind": "app",
            "exists": False,
            "tmux_session": "bull-recipes-a71e04",
            "running": False,
            "night": None,
        },
        {
            "name": "tally",
            "path": TALLY,
            "kind": "app",
            "exists": True,
            "tmux_session": "bull-tally-3f9a2c",
            "running": True,
            "night": NIGHT,
        },
    ]


def test_apps_json_with_nothing_registered_is_an_empty_list(h: Harness) -> None:
    h.registry.kinds.clear()
    _, out = h.run("apps", "--json")
    assert json.loads(out) == {"schema_version": 1, "apps": []}


def test_apps_json_writes_only_json_to_stdout(h: Harness) -> None:
    _, out = h.run("apps", "--json")
    json.loads(out)


def test_apps_forget_removes_the_entry_and_prints_forgot(h: Harness) -> None:
    code, out = h.run("apps", "forget", TALLY)
    assert code == 0
    assert out.strip() == f"forgot {TALLY}"
    assert Path(TALLY) not in h.registry.kinds
    assert ("forget", (Path(TALLY),)) in h.registry.calls


def test_apps_forget_of_an_unregistered_path_raises_the_bull_error(
    h: Harness,
) -> None:
    with pytest.raises(BullError) as raised:
        h.run("apps", "forget", "/nowhere/else")
    assert "is not registered" in raised.value.message
    assert raised.value.fix == "see `bull apps`"


def test_apps_forget_leaves_the_other_entries(h: Harness) -> None:
    h.run("apps", "forget", RECIPES)
    assert set(h.registry.kinds) == {Path(TALLY), Path(STACKS)}


def test_apps_prints_the_night_line_indented_under_the_apps_line(h: Harness) -> None:
    _, out = h.run("apps")
    lines = out.splitlines()
    i = lines.index(_line(out, TALLY))
    assert lines[i + 1].startswith((" ", "\t"))
    assert lines[i + 1].strip() == NIGHT


def test_apps_prints_no_night_line_for_entries_without_one(h: Harness) -> None:
    _, out = h.run("apps")
    lines = out.splitlines()
    assert sum("Night" in ln for ln in lines) == 1
    for path in (STACKS, RECIPES):
        i = lines.index(_line(out, path))
        assert i + 1 == len(lines) or not lines[i + 1].startswith((" ", "\t"))


def test_apps_without_any_night_lines_prints_only_the_app_lines(h: Harness) -> None:
    h.registry.nights.clear()
    _, out = h.run("apps")
    assert len([ln for ln in out.splitlines() if ln.strip()]) == 3
    assert "Night" not in out


def test_apps_json_night_is_null_when_there_is_none(h: Harness) -> None:
    h.registry.nights.clear()
    _, out = h.run("apps", "--json")
    data = json.loads(out)
    assert data["schema_version"] == 1
    assert all(a["night"] is None for a in data["apps"])


# --- open: before_open provider (feature bull-open-starts-the-telegram-relay) ----------


class OrderedAppInit(MockAppInit):
    def __init__(self, events: list[str]) -> None:
        super().__init__()
        self.events = events

    def open_argv(self, path: Path, extra: object, tmux: bool = False) -> list[str]:
        self.events.append("open_argv")
        return super().open_argv(path, extra, tmux)  # type: ignore[arg-type]


def _ordered(
    events: list[str],
    before_open: Callable[[], str | None],
) -> Harness:
    h = Harness(before_open)
    h.app_init = OrderedAppInit(events)
    return h


def test_register_without_before_open_still_opens(
    h: Harness, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = h.run("open", str(tmp_path), "--print-command")
    assert code == 0
    assert out.startswith("claude")
    assert capsys.readouterr().err == ""


def test_before_open_runs_once_after_open_argv_under_print_command(
    tmp_path: Path,
) -> None:
    events: list[str] = []

    def before() -> str | None:
        events.append("before_open")
        return None

    _ordered(events, before).run("open", str(tmp_path), "--print-command")
    assert events == ["open_argv", "before_open"]


def test_before_open_line_goes_to_stderr_and_stdout_holds_only_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    h = Harness(lambda: "Telegram relay started (pid 42)")
    _, out = h.run("open", str(tmp_path), "--print-command")
    assert "Telegram relay started (pid 42)" in capsys.readouterr().err
    assert "Telegram" not in out
    assert shlex.split(out)[0] == "claude"


def test_before_open_returning_none_prints_nothing_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    Harness(lambda: None).run("open", str(tmp_path), "--print-command")
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("flags", [(), ("--tmux",)])
def test_before_open_runs_before_the_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]
) -> None:
    events: list[str] = []
    monkeypatch.setattr(os, "execvp", lambda *a: events.append("execvp"))

    def before() -> str | None:
        events.append("before_open")
        return None

    _ordered(events, before).run("open", str(tmp_path), *flags)
    assert events == ["open_argv", "before_open", "execvp"]


def test_before_open_line_goes_to_stderr_on_a_plain_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(os, "execvp", lambda *a: None)
    Harness(lambda: "relay started").run("open", str(tmp_path))
    assert "relay started" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [("--print-command",), (), ("--tmux",)])
def test_a_refused_open_does_not_call_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]
) -> None:
    class Refusing(MockAppInit):
        def open_argv(self, path: Path, extra: object, tmux: bool = False) -> list[str]:
            raise BullError("not a bull app", "run bull init")

    calls: list[str] = []
    monkeypatch.setattr(os, "execvp", lambda *a: None)
    h = Harness(lambda: calls.append("x"))
    h.app_init = Refusing()
    with pytest.raises(BullError):
        h.run("open", str(tmp_path), *flags)
    assert calls == []


def _failing() -> str | None:
    raise BullError("could not start the relay", "run bull telegram setup")


def test_before_open_bull_error_becomes_a_warning_with_its_fix_and_open_carries_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = Harness(_failing).run("open", str(tmp_path), "--print-command")
    assert code == 0
    assert shlex.split(out)[0] == "claude"
    lines = capsys.readouterr().err.splitlines()
    i = lines.index("warning: could not start the relay")
    assert "run bull telegram setup" in lines[i + 1]


@pytest.mark.parametrize("flags", [(), ("--tmux",)])
def test_before_open_bull_error_still_launches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: tuple[str, ...],
) -> None:
    execs: list[object] = []
    monkeypatch.setattr(os, "execvp", lambda *a: execs.append(a))
    Harness(_failing).run("open", str(tmp_path), *flags)
    assert len(execs) == 1
    assert "warning: could not start the relay" in capsys.readouterr().err
