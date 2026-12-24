"""Tests for `bull.Modules.cli.wiring`: the composition root and the command table."""

from __future__ import annotations

import argparse
import inspect
import io
import json
import os
import socket
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

import pytest

import bull
from bull.Modules.adoption.adopt import LiveAdoption
from bull.Modules.api.snapshots import LiveApiSnapshots
from bull.Modules.appinit.doctor import LiveDoctor
from bull.Modules.appinit.init import LiveAppInit
from bull.Modules.appinit.mocks import MockTmux
from bull.Modules.claude_code.headless import LiveHeadless
from bull.Modules.claude_code.mocks import MockProvider
from bull.Modules.cli import wiring
from bull.Modules.cli.main import main
from bull.Modules.events.event_log import LiveEventLog
from bull.Modules.features.backlog import LiveBacklog
from bull.Modules.features.cycle import LiveFeatureCycle
from bull.Modules.features.park import LiveFeatureParker
from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.gates.driver import LiveGates
from bull.Modules.hooks.Contracts import HookDecision, HookEvent, HookKind
from bull.Modules.hooks.dispatch import LiveHooks
from bull.Modules.hooks.mocks import MockHooks
from bull.Modules.interfaces.interfaces import LiveInterfaces
from bull.Modules.mergequeue.lock import LiveQueueLock
from bull.Modules.mergequeue.queue import LiveMergeQueue
from bull.Modules.night.report import LiveNightReports
from bull.Modules.night.runner import LiveNight
from bull.Modules.night.session_cmds import LiveNightSession
from bull.Modules.notify.Contracts import AppDirectory, NotifyApp
from bull.Modules.notify.outbox import LiveOutbox
from bull.Modules.restart.Contracts import Handoff, HandoffVerdict
from bull.Modules.restart.restarter import LiveRestarts
from bull.Modules.settings.loader import LiveSettingsLoader
from bull.Modules.stackflow.mocks import MockStackWorkflow
from bull.Modules.stacks.Contracts import Stack
from bull.Modules.stacks.mocks import MockStackRegistry, sample_stack
from bull.Modules.stacktest.mocks import MockStackTester
from bull.Modules.status.refs import LiveRefs
from bull.Modules.status.store import LiveStatusStore
from bull.Modules.status.summary import LiveProgress
from bull.Modules.tweak.tweaks import LiveTweaks
from bull.Modules.usage.usage import LiveUsage

_COMMANDS = [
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
    "stack",
    "part",
    "config",
    "migrate",
    "template",
    "hook",
    "statusline",
]

_STACK_LEAVES = [
    "select",
    "rules",
    "setup",
    "check",
    "run",
    "install",
    "test",
    "detect",
]


def _table() -> argparse._SubParsersAction[argparse.ArgumentParser]:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)
    return commands


# --- building ---------------------------------------------------------------------------


def test_the_real_implementations_are_built_once_per_process() -> None:
    assert wiring.get_wiring() is wiring.get_wiring()


def test_the_wiring_provides_what_main_needs() -> None:
    built = wiring.get_wiring()

    for name in (
        "layouts",
        "formats",
        "settings_loader",
        "stack_layer",
        "register_commands",
        "provider",
        "hooks",
    ):
        assert hasattr(built, name), name


def test_builtin_stack_roots_are_the_stack_folders_under_modules() -> None:
    modules = Path(bull.__file__).resolve().parent / "Modules"

    roots = [Path(p).resolve() for p in wiring.builtin_stack_roots()]

    assert roots
    for root in roots:
        assert root.is_dir()
        assert root.parent.parent == modules
        assert root.parent.name.startswith("stack_")
    names = {root.name for root in roots}
    assert {"fixture", "fixture_service", "ios", "python_cli"} <= names


def test_builtin_stack_roots_hold_no_folder_outside_the_stack_modules() -> None:
    roots = [Path(p).resolve() for p in wiring.builtin_stack_roots()]

    assert all(root.parent.name.startswith("stack_") for root in roots)
    assert len(roots) == len(set(roots))


# --- the command table ------------------------------------------------------------------


@pytest.mark.parametrize("command", _COMMANDS)
def test_the_command_table_holds_every_command_of_the_commands_table(
    command: str,
) -> None:
    assert command in _table().choices


@pytest.mark.parametrize("leaf", ["move", "remove", "run", "fix"])
def test_the_queue_command_has_every_subcommand_of_the_commands_table(
    leaf: str, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(["queue", leaf, "--help"])

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


def test_building_the_queue_command_does_not_build_the_queue(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)
    built: list[object] = []
    original = LiveMergeQueue.__init__

    def recording(self: LiveMergeQueue, *args: object, **kwargs: object) -> None:
        built.append(self)
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args to the real __init__

    monkeypatch.setattr(LiveMergeQueue, "__init__", recording)

    _table()

    assert built == []


@pytest.mark.parametrize(
    "leaf", ["start", "round", "undo", "restart", "accept", "discard", "status"]
)
def test_the_tweak_command_has_every_subcommand_of_the_commands_table(
    leaf: str, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(["tweak", leaf, "--help"])

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


def test_building_the_tweak_command_does_not_build_the_tweaks(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)
    built: list[object] = []
    original = LiveTweaks.__init__

    def recording(self: LiveTweaks, *args: object, **kwargs: object) -> None:
        built.append(self)
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args to the real __init__

    monkeypatch.setattr(LiveTweaks, "__init__", recording)

    _table()

    assert built == []


@pytest.mark.parametrize("leaf", _STACK_LEAVES)
def test_the_stack_command_has_every_subcommand_of_the_commands_table(
    leaf: str, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(["stack", leaf, "--help"])

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


@pytest.mark.parametrize(
    "argv",
    [
        ["status", "usage-check", "--help"],
        ["status", "ref", "trunk", "--help"],
        ["feature", "add", "--help"],
        ["adopt", "start", "--help"],
        ["part", "list", "--help"],
        ["config", "show", "--help"],
        ["open", "--help"],
        ["gates", "--help"],
        ["api", "--help"],
    ],
)
def test_subcommands_of_the_commands_table_parse(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(argv)

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


def test_every_registered_leaf_command_has_a_run_function() -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    args = parser.parse_args(["config", "show"])

    assert callable(args.run)


# --- hook entry points ------------------------------------------------------------------


class _Hooks(MockHooks):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[HookEvent] = []

    def handle(self, event: HookEvent) -> HookDecision:
        self.events.append(event)
        return super().handle(event)


class _BadHooks(MockHooks):
    def handle(self, event: HookEvent) -> HookDecision:
        raise RuntimeError("safeguard exploded")


class _BadParse(MockProvider):
    def parse_hook(self, kind: HookKind, raw: str) -> HookEvent:
        raise ValueError("not json")


def _hook(
    kind: str,
    raw: str = "{}",
    *,
    provider: MockProvider | None = None,
    hooks: MockHooks | None = None,
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = wiring.run_hook(
        kind,
        raw,
        out,
        err,
        provider=provider or MockProvider(),
        hooks=hooks or MockHooks(),
    )
    return code, out.getvalue(), err.getvalue()


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("session-start", HookKind.SESSION_START),
        ("before-agent", HookKind.BEFORE_AGENT),
        ("before-shell", HookKind.BEFORE_SHELL),
        ("before-edit", HookKind.BEFORE_EDIT),
        ("before-read", HookKind.BEFORE_READ),
        ("agent-end", HookKind.AGENT_END),
        ("human-reply", HookKind.HUMAN_REPLY),
        ("stop", HookKind.STOP),
        ("notification", HookKind.NOTIFICATION),
    ],
)
def test_a_hook_is_parsed_by_the_provider_and_handled_as_its_kind(
    name: str, kind: HookKind
) -> None:
    provider, hooks = MockProvider(), _Hooks()

    code, _, _ = _hook(name, '{"x": 1}', provider=provider, hooks=hooks)

    assert code == 0
    assert ("parse_hook", (kind, '{"x": 1}')) in provider.calls
    assert [event.kind for event in hooks.events] == [kind]


@pytest.mark.parametrize("name", ["human-reply", "stop"])
def test_a_gui_hook_that_raises_allows_with_empty_stdout(name: str) -> None:
    code, out, err = _hook(name, hooks=_BadHooks())

    assert code == 0
    assert out == ""
    assert "safeguard exploded" in err


def test_a_hook_decision_goes_out_through_the_provider() -> None:
    hooks = MockHooks()

    code, out, _ = _hook("session-start", hooks=hooks)

    assert code == 0
    assert "stage 5" in out


def test_a_blocking_hook_decision_uses_the_providers_exit_code_and_stderr() -> None:
    hooks = MockHooks()
    hooks.decision = HookDecision(False, "blocked: merge needs a gate pass")

    code, out, err = _hook("before-shell", hooks=hooks)

    assert code == 2
    assert out == ""
    assert "blocked: merge needs a gate pass" in err


def test_a_hook_whose_input_cannot_be_parsed_allows_and_reports_on_stderr() -> None:
    code, out, err = _hook("before-shell", provider=_BadParse())

    assert code == 0
    assert out == ""
    assert "not json" in err


def test_a_hook_that_raises_allows_and_reports_on_stderr() -> None:
    code, out, err = _hook("before-edit", hooks=_BadHooks())

    assert code == 0
    assert out == ""
    assert "safeguard exploded" in err


def test_a_hook_that_raises_still_allows_session_start() -> None:
    code, _, err = _hook("session-start", hooks=_BadHooks())

    assert code == 0
    assert "safeguard exploded" in err


# --- stack repo routing -----------------------------------------------------------------

_STACK_STATUS = {
    "format": 1,
    "kind": "stack",
    "name": "demo",
    "stage": 1,
    "checkpoints": [],
}
_APP_STATUS = {"format": 1, "kind": "app"}


def _folder(root: Path, status: object | None, *, raw: str | None = None) -> Path:
    """A folder with `.bull/status.json` holding `status` (or the text `raw`)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / ".bull").mkdir(exist_ok=True)
    if raw is not None:
        (root / ".bull" / "status.json").write_text(raw, encoding="utf-8")
    elif status is not None:
        (root / ".bull" / "status.json").write_text(
            json.dumps(status), encoding="utf-8"
        )
    return root


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Keep user-level folders inside the test's temporary directory."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    return tmp_path


def test_status_in_a_stack_repo_is_the_stack_workflow_status(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    monkeypatch.chdir(repo)

    code = main(["status"])

    captured = capsys.readouterr()
    assert code == 0
    assert "demo" in captured.out


@pytest.mark.parametrize(
    "argv",
    [
        ["part", "list"],
        ["feature", "list"],
        ["gates", "--all"],
        ["api", "Counter"],
        ["config", "show"],
    ],
)
def test_app_commands_refuse_in_a_stack_repo(
    argv: list[str],
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    monkeypatch.chdir(repo)

    code = main(argv)

    captured = capsys.readouterr()
    assert code == 1
    assert "bull: this is a stack repo" in captured.err
    assert "fix:" in captured.err


def test_the_formats_check_is_skipped_in_a_stack_repo(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = wiring.get_wiring()
    checked: list[AppLayout] = []
    monkeypatch.setattr(built.app_formats, "check", checked.append)
    repo = _folder(isolated / "repo", _STACK_STATUS)

    built.formats.check(built.layouts.at(repo))

    assert checked == []


def test_the_formats_check_runs_in_an_app(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = wiring.get_wiring()
    checked: list[AppLayout] = []
    monkeypatch.setattr(built.app_formats, "check", checked.append)
    app = built.layouts.at(_folder(isolated / "app", _APP_STATUS))

    built.formats.check(app)

    assert checked == [app]


@pytest.mark.parametrize(
    ("status", "raw"),
    [
        (None, None),
        (None, "{this is not json"),
        (None, "[1, 2, 3]"),
        (None, '"stack"'),
        ({"format": 1}, None),
        ({"format": 1, "kind": "app"}, None),
    ],
    ids=["missing", "unreadable", "list", "string", "no-kind", "app-kind"],
)
def test_a_missing_unreadable_or_non_object_status_file_is_not_a_stack_repo(
    status: object | None,
    raw: str | None,
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = wiring.get_wiring()
    checked: list[AppLayout] = []
    monkeypatch.setattr(built.app_formats, "check", checked.append)
    folder = _folder(isolated / "folder", status, raw=raw)
    layout = built.layouts.at(folder)

    built.formats.check(layout)

    assert checked == [layout]


def test_statusline_in_a_stack_repo_prints_a_plain_line_and_records_nothing(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    monkeypatch.chdir(repo)
    payload = {
        "cwd": str(repo),
        "rate_limits": {"five_hour": {"used_percentage": 50}},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))

    code = main(["statusline"])

    assert code == 0
    assert capsys.readouterr().out == "bull\n"
    assert not (repo / ".bull" / "usage.json").exists()


class _HomeRegistry(MockStackRegistry):
    """`load_path` returns a stack whose home is the folder asked for."""

    def load_path(self, path: Path) -> Stack:
        return replace(sample_stack(path.name), home=path.resolve())


class _RecordingSetup:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        built = wiring.get_wiring()
        self.workflow = MockStackWorkflow()
        self.tester = MockStackTester()
        monkeypatch.setattr(built, "registry", _HomeRegistry())
        monkeypatch.setattr(built, "tester", self.tester)
        monkeypatch.setattr(built, "workflow", self.workflow)

    @property
    def recorded(self) -> list[Path]:
        return [
            call[1][0]  # type: ignore[misc]
            for call in self.workflow.calls
            if call[0] == "record_test"
        ]


@pytest.mark.parametrize(
    "extra", [["--static"], []], ids=["static-run", "whole-suite-run"]
)
def test_stack_test_on_the_stack_repo_root_records_the_result(
    extra: list[str], isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    monkeypatch.chdir(repo)
    setup = _RecordingSetup(monkeypatch)

    code = main(["stack", "test", ".", *extra])

    assert code == 0
    assert setup.recorded == [repo.resolve()]


def test_stack_test_with_a_case_does_not_record(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    monkeypatch.chdir(repo)
    setup = _RecordingSetup(monkeypatch)

    code = main(["stack", "test", ".", "--case", "clean"])

    assert code == 0
    assert setup.recorded == []


def test_stack_test_on_a_folder_inside_the_stack_repo_does_not_record(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    inner = repo / "stacks" / "inner"
    inner.mkdir(parents=True)
    monkeypatch.chdir(repo)
    setup = _RecordingSetup(monkeypatch)

    code = main(["stack", "test", "stacks/inner", "--static"])

    assert code == 0
    assert setup.recorded == []


def test_stack_test_on_a_folder_outside_any_stack_repo_does_not_record(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)
    elsewhere = isolated / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(repo)
    setup = _RecordingSetup(monkeypatch)

    code = main(["stack", "test", str(elsewhere), "--static"])

    assert code == 0
    assert setup.recorded == []


def test_stack_test_in_an_app_does_not_record(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)
    setup = _RecordingSetup(monkeypatch)

    main(["stack", "test", ".", "--static"])

    assert setup.recorded == []


# --- settings load lazily ----------------------------------------------------------------


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[AppLayout | None]:
    """Every call to the real settings loader, recorded."""
    seen: list[AppLayout | None] = []
    original = LiveSettingsLoader.load

    def counting(
        self: LiveSettingsLoader, app: AppLayout | None, layer: object
    ) -> object:
        seen.append(app)
        return original(self, app, layer)  # type: ignore[arg-type]

    monkeypatch.setattr(LiveSettingsLoader, "load", counting)
    return seen


def test_building_the_commands_in_an_app_reads_no_settings(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, loads: list[AppLayout | None]
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)

    _table()

    assert loads == []


def test_a_command_loads_the_apps_settings_once(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    loads: list[AppLayout | None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)

    code = main(["config", "show"])

    assert code == 0
    assert capsys.readouterr().out != ""
    assert len(loads) == 1


# --- the hook command reads stdin -------------------------------------------------------


def test_the_hook_command_reads_stdin_and_runs_the_hook(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = wiring.get_wiring()
    hooks = _Hooks()
    monkeypatch.setattr(built, "hooks", hooks)
    monkeypatch.setattr(built, "provider", MockProvider())
    monkeypatch.chdir(isolated)
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))

    code = main(["hook", "before-shell"])

    assert code == 0
    assert len(hooks.events) == 1
    assert hooks.events[0].kind is HookKind.BEFORE_SHELL


# --- finding the app --------------------------------------------------------------------


def test_app_outside_an_app_raises_not_a_bull_app_with_a_fix(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)

    with pytest.raises(BullError) as raised:
        wiring.get_wiring()._app()  # private: no public route to the bare lookup

    assert "not a bull app" in raised.value.message
    assert raised.value.fix


def test_app_inside_an_app_returns_its_layout(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)

    found = wiring.get_wiring()._app()  # private: no public route to the bare lookup

    assert found.root.resolve() == app.resolve()


def test_a_command_outside_an_app_reports_not_a_bull_app(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(isolated)

    code = main(["gates", "--all"])

    err = capsys.readouterr().err
    assert code == 1
    assert "not a bull app" in err
    assert "fix:" in err


def test_the_stack_settings_accessor_returns_the_registry_stacks_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = wiring.get_wiring()
    registry = MockStackRegistry()
    monkeypatch.setattr(built, "registry", registry)

    layer = built.stack_layer("fixture")

    assert layer == registry.get("fixture").manifest.settings


# --- factories over a real app ----------------------------------------------------------
# These builders are private; there is no public route to each, so they are called directly
# (or, where a command reaches them, through main) and checked for what they build.


@pytest.fixture
def real_app(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> AppLayout:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)
    return wiring.get_wiring().layouts.at(app)


@pytest.mark.parametrize(
    ("builder", "kind"),
    [
        ("_events", LiveEventLog),
        ("_store", LiveStatusStore),
        ("_refs", LiveRefs),
        ("_progress", LiveProgress),
        ("_usage", LiveUsage),
        ("_interfaces", LiveInterfaces),
        ("live_hooks", LiveHooks),
    ],
)
def test_per_app_builders_return_the_real_implementation(
    builder: str, kind: type, real_app: AppLayout
) -> None:
    built = wiring.get_wiring()

    made = getattr(built, builder)(real_app)

    assert isinstance(made, kind)


def test_memo_parses_the_apps_outline_and_is_empty_when_missing(
    real_app: AppLayout,
) -> None:
    built = wiring.get_wiring()

    empty = built._memo(real_app)
    real_app.memo_file.parent.mkdir(parents=True, exist_ok=True)
    real_app.memo_file.write_text(
        "# Demo outline\n\n## Purpose\nx\n\n## Purpose\ny\n", encoding="utf-8"
    )
    parsed = built._memo(real_app)

    assert empty == built.memo_reader.parse("")
    assert empty.parse_problems == ()
    assert empty != parsed
    assert parsed.parse_problems  # the duplicate `## Purpose` section was read
    assert parsed == built.memo_reader.parse(real_app.memo_file.read_text("utf-8"))


@pytest.mark.parametrize(
    ("builder", "kind"),
    [
        ("_app_init", LiveAppInit),
        ("_doctor", LiveDoctor),
        ("_adoption", LiveAdoption),
        ("_backlog", LiveBacklog),
        ("_cycle", LiveFeatureCycle),
        ("_parker", LiveFeatureParker),
        ("_queue", LiveMergeQueue),
        ("_tweaks", LiveTweaks),
        ("_gates", LiveGates),
        ("_snapshots", LiveApiSnapshots),
    ],
)
def test_command_providers_return_the_real_implementation(
    builder: str, kind: type, real_app: AppLayout
) -> None:
    made = getattr(wiring.get_wiring(), builder)()

    assert isinstance(made, kind)


def test_the_stack_init_provider_is_the_app_inits_init_stack(
    real_app: AppLayout,
) -> None:
    init = wiring.get_wiring()._stack_init()

    assert callable(init)
    assert isinstance(init.__self__, LiveAppInit)  # type: ignore[attr-defined]
    assert init.__name__ == "init_stack"


def test_ops_builds_stack_operations(real_app: AppLayout) -> None:
    ops = wiring.get_wiring()._ops()

    assert isinstance(ops, wiring._AppOps)


# --- adapters ---------------------------------------------------------------------------
# The adapters are private classes with no public constructor route; each is built here
# around a recording fake to check that it forwards.


class _Schema:
    pass


def test_lazy_settings_forwards_schema_get_and_set_to_the_loaded_settings() -> None:
    from bull.Modules.settings.Contracts import Layer
    from bull.Modules.settings.mocks import MockSettings

    inner = MockSettings()
    lazy = wiring._LazySettings(lambda: inner)

    expected_value = inner.get("base_branch", "p")
    schema = lazy.schema()
    value = lazy.get("base_branch", "p")
    resolved = lazy.set("base_branch", "dev", Layer.APP, "p")

    assert schema == inner.schema()
    assert value == expected_value
    assert resolved.key == "base_branch"
    assert ("set", ("base_branch", "dev", Layer.APP, "p")) in inner.calls


def test_app_ops_forwards_each_operation_with_the_settings_of_the_app_it_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bull.Modules.foundation.mocks import MockRunner, sample_layout
    from bull.Modules.settings.mocks import MockSettings
    from bull.Modules.stacks.mocks import MockStackOps

    ops = MockStackOps()
    made: list[object] = []

    def factory(registry: object, settings: object, runner: object) -> MockStackOps:
        made.append(settings)
        return ops

    monkeypatch.setattr(wiring, "LiveStackOps", factory)
    asked: list[AppLayout | None] = []
    settings = MockSettings()

    def settings_for(app: AppLayout | None) -> MockSettings:
        asked.append(app)
        return settings

    app = sample_layout()
    stack = sample_stack()
    adapter = wiring._AppOps(MockStackRegistry(), MockRunner(), settings_for)

    adapter.select(app, "fixture")
    rules = adapter.rules(stack, "coder")
    guide = adapter.setup_guide(stack, "mac")
    items = adapter.check(app, "p")
    code = adapter.run_command(app, "build", "p")

    assert ops.calls == [
        ("select", (app, "fixture")),
        ("rules", (stack, "coder")),
        ("setup_guide", (stack, "mac")),
        ("check", (app, "p")),
        ("run_command", (app, "build", "p")),
    ]
    assert rules.startswith("# ")
    assert guide.startswith("# Setup")
    assert items == ops.items
    assert code == 0
    assert asked == [app, None, None, app, app]
    assert all(s is settings for s in made)


def test_app_formats_forwards_current_inspect_and_migrate() -> None:
    from bull.Modules.formats.mocks import MockFormats
    from bull.Modules.foundation.mocks import sample_layout

    inner = MockFormats()
    inner.found = 0
    inner.migrated = [Path("/tmp/x")]
    app = sample_layout()
    formats = wiring._AppFormats(inner, lambda a: True)

    expected = inner.inspect(app)
    current = formats.current()
    inspected = formats.inspect(app)
    migrated = formats.migrate(app)

    assert current == inner.current_format
    assert inspected == expected
    assert migrated == [Path("/tmp/x")]
    assert ("migrate", (app,)) in inner.calls


def test_apps_only_forwards_at_and_user_folders_and_ignores() -> None:
    from bull.Modules.foundation.mocks import MockLayouts

    inner = MockLayouts()
    layouts = wiring._AppsOnly(inner, lambda a: False)

    assert layouts.at(Path("/tmp/a")) == inner.at(Path("/tmp/a"))
    assert layouts.user_config_dir() == inner.user_config_dir()
    assert layouts.user_data_dir() == inner.user_data_dir()
    assert layouts.machine_local_ignores() == inner.machine_local_ignores()


def test_apps_only_find_returns_the_app_and_none_in_a_stack_repo() -> None:
    from bull.Modules.foundation.mocks import MockLayouts

    inner = MockLayouts()

    assert wiring._AppsOnly(inner, lambda a: False).find(Path("/x")) == inner.found
    assert wiring._AppsOnly(inner, lambda a: True).find(Path("/x")) is None


def test_apps_only_find_returns_none_when_no_app_is_found() -> None:
    from bull.Modules.foundation.mocks import MockLayouts

    inner = MockLayouts()
    inner.found = None

    assert wiring._AppsOnly(inner, lambda a: False).find(Path("/x")) is None


def test_templates_list_design_among_the_memo_templates_sorted() -> None:
    names = wiring.get_wiring().templates.names()

    assert "design" in names
    assert names == sorted(names)
    assert {"outline", "backlog"} <= set(names)


def test_the_design_template_is_the_stackflow_design_template() -> None:
    from bull.Modules.stackflow import cli as stackflow_cli

    text = wiring.get_wiring().templates.text("design")

    assert text == stackflow_cli.design_template()


def test_other_template_names_come_from_the_memo_templates() -> None:
    from bull.Modules.memo.mocks import MockTemplates

    inner = MockTemplates()
    templates = wiring._Templates(inner)

    assert templates.text("backlog") == inner.texts["backlog"]
    assert templates.names() == ["backlog", "design", "outline"]


def test_recording_tester_forwards_load_cases() -> None:
    tester = MockStackTester()
    stack = sample_stack()
    recorder = wiring._RecordingTester(tester, lambda s, r: None)

    cases = recorder.load_cases(stack)

    assert cases == tester.cases
    assert ("load_cases", (stack,)) in tester.calls


def test_the_hook_handler_allows_when_no_app_is_found_for_the_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bull.Modules.foundation.mocks import MockLayouts

    built = wiring.get_wiring()
    layouts = MockLayouts()
    layouts.found = None
    monkeypatch.setattr(built, "layouts", layouts)
    monkeypatch.setattr(
        built, "live_hooks", lambda app: pytest.fail("no app: no safeguards")
    )

    decision = built.hooks.handle(_event())

    assert decision == HookDecision(True, "")


def test_the_hook_handler_hands_the_event_to_the_found_apps_live_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bull.Modules.foundation.mocks import MockLayouts

    built = wiring.get_wiring()
    layouts = MockLayouts()
    hooks = _Hooks()
    hooks.decision = HookDecision(False, "no")
    built_for: list[AppLayout] = []

    def live(app: AppLayout) -> _Hooks:
        built_for.append(app)
        return hooks

    monkeypatch.setattr(built, "layouts", layouts)
    monkeypatch.setattr(built, "live_hooks", live)
    event = _event()

    decision = built.hooks.handle(event)

    assert decision == HookDecision(False, "no")
    assert built_for == [layouts.found]
    assert hooks.events == [event]


def test_the_hook_handler_finds_merge_targets_in_a_command() -> None:
    hooks = wiring.get_wiring().hooks

    assert hooks.merge_targets("git merge --no-ff feature-x") == ["feature-x"]
    assert hooks.merge_targets("ls -la") == []


def _event() -> HookEvent:
    return HookEvent(
        kind=HookKind.BEFORE_SHELL,
        cwd=Path("/tmp/apps/tally"),
        agent=None,
        target_agent=None,
        prompt=None,
        command="ls",
        paths=(),
    )


# --- feature gui: the session store, the app registry and tmux ---------------------------


def _session_file(app: Path) -> Path:
    return app / ".bull" / "run" / "session.json"


def _session(app: Path) -> dict[str, object]:
    data = json.loads(_session_file(app).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_status_asking_reaches_the_session_store_of_the_app_found(
    real_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["status", "asking", "approve the memo"])

    assert code == 0
    assert "asking: approve the memo" in capsys.readouterr().out
    asking = _session(real_app.root)["asking"]
    assert isinstance(asking, dict)
    assert asking["what"] == "approve the memo"


def test_status_asking_clear_clears_the_open_question(
    real_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["status", "asking", "approve the memo"])
    capsys.readouterr()

    code = main(["status", "asking", "--clear"])

    assert code == 0
    assert "no open question" in capsys.readouterr().out
    assert _session(real_app.root)["asking"] is None


def test_status_asking_with_neither_a_question_nor_clear_is_a_usage_error(
    real_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    try:
        code = main(["status", "asking"])
    except SystemExit as stop:  # argparse reports a usage error this way
        code = stop.code if isinstance(stop.code, int) else 1

    capsys.readouterr()
    assert code == 2


def _run_real_hook(
    name: str, app: Path, monkeypatch: pytest.MonkeyPatch, prompt: str | None = None
) -> int:
    payload: dict[str, object] = {"cwd": str(app)}
    if prompt is not None:
        payload["prompt"] = prompt
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    return main(["hook", name])


def test_the_human_reply_hook_clears_the_question_and_records_working(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["status", "asking", "approve the memo"])
    capsys.readouterr()

    code = _run_real_hook("human-reply", real_app.root, monkeypatch, "yes")

    assert code == 0
    assert capsys.readouterr().out == ""
    state = _session(real_app.root)
    assert state["asking"] is None
    assert state["activity"] == "working"


def test_the_stop_hook_records_idle_and_keeps_the_open_question(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["status", "asking", "approve the memo"])
    capsys.readouterr()

    code = _run_real_hook("stop", real_app.root, monkeypatch)

    assert code == 0
    assert capsys.readouterr().out == ""
    state = _session(real_app.root)
    assert state["activity"] == "idle"
    assert isinstance(state["asking"], dict)


def test_apps_outside_an_app_lists_nothing_in_a_fresh_registry(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(isolated)

    code = main(["apps"])

    assert code == 0
    assert "no apps registered" in capsys.readouterr().out


def test_apps_json_outside_an_app_is_the_public_format(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(isolated)

    code = main(["apps", "--json"])

    assert code == 0
    assert json.loads(capsys.readouterr().out) == {"schema_version": 1, "apps": []}


def test_apps_lists_even_when_the_app_found_has_broken_formats_and_settings(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _folder(isolated / "app", {"format": 99, "kind": "app"})
    (app / ".bull" / "config.toml").write_text("pause_5h = [[[\n", encoding="utf-8")
    monkeypatch.chdir(app)
    assert main(["config", "show"]) == 1  # the app really is broken
    capsys.readouterr()

    code = main(["apps", "--json"])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["schema_version"] == 1


def test_apps_forget_of_an_unregistered_path_is_refused(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(isolated)

    code = main(["apps", "forget", str(isolated / "nowhere")])

    captured = capsys.readouterr()
    assert code == 1
    assert "not registered" in captured.err


def _before_edit(app: Path, target: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    payload = {"cwd": str(app), "tool_input": {"file_path": str(target)}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    return main(["hook", "before-edit"])


def _open_tweak_app(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    status = {
        **_APP_STATUS,
        "stage": 0,
        "checkpoints": [],
        "modules": [],
        "pause": None,
        "waiting": None,
        "approvals": [],
        "plan": None,
        "feature": None,
        "adoption": None,
        "tweak": {"start": "abc", "part": "app", "rounds": []},
    }
    app = _folder(isolated / "app", status)
    (app / ".bull" / "config.toml").write_text(
        'format = 1\nstack = "fixture"\n', encoding="utf-8"
    )
    monkeypatch.chdir(app)
    return app


def test_the_before_edit_hook_blocks_a_non_look_file_while_tweak_rounds_are_open(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _open_tweak_app(isolated, monkeypatch)

    code = _before_edit(app, app / "src/Modules/counter/counter.fx", monkeypatch)

    assert code == 2
    assert "a tweak edits only view and style files" in capsys.readouterr().err


def test_the_before_edit_hook_allows_the_memo_while_tweak_rounds_are_open(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _open_tweak_app(isolated, monkeypatch)

    code = _before_edit(app, app / "docs" / "outline.md", monkeypatch)

    assert code == 0
    assert capsys.readouterr().err == ""


def test_the_before_edit_hook_allows_any_file_when_no_tweak_rounds_are_open(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _open_tweak_app(isolated, monkeypatch)
    status = json.loads((app / ".bull" / "status.json").read_text("utf-8"))
    del status["tweak"]
    (app / ".bull" / "status.json").write_text(json.dumps(status), encoding="utf-8")

    code = _before_edit(app, app / "src/Modules/counter/counter.fx", monkeypatch)

    assert code == 0


# --- feature reopen-finished-units ------------------------------------------------------

_UNIT = {"number": 1, "attempts": 1, "files": ["a.py"], "kind": "code", "state": "done"}
_MODULE = {
    "name": "cli",
    "depends": [],
    "part": "app",
    "reference_tests": False,
    "scan": None,
    "state": "done",
    "units": [_UNIT],
}
_PROGRESS_STATUS = {
    **_APP_STATUS,
    "stage": 5,
    "checkpoints": [],
    "approvals": [],
    "adoption": None,
    "feature": None,
    "pause": None,
    "plan": None,
    "waiting": None,
    "modules": [_MODULE],
}


@pytest.fixture
def progress_app(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> AppLayout:
    app = _folder(isolated / "app", _PROGRESS_STATUS)
    monkeypatch.chdir(app)
    return wiring.get_wiring().layouts.at(app)


def test_status_ref_fix_reaches_refs_built_with_the_git_and_the_app_root(
    progress_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    subprocess.run(
        ["git", "init", "-q"], cwd=progress_app.root, check=True
    )  # fix branches are counted from the repo's tags
    code = main(["status", "ref", "fix", "cli"])

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.out.strip() == "fix/cli/1"


def test_status_reopen_reaches_the_status_store_of_the_app_found(
    progress_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["status", "reopen", "cli", "1", "a fix"])

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "reopened cli unit 1" in captured.out
    saved = json.loads(
        (progress_app.root / ".bull" / "status.json").read_text(encoding="utf-8")
    )
    assert saved["modules"][0]["units"][0]["state"] != "done"


def test_feature_resume_reaches_the_live_resumer_for_the_app_found(
    progress_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["feature", "resume", "no-such-feature"])

    captured = capsys.readouterr()
    assert code == 1  # a refusal from the real resumer is surfaced
    assert captured.err != ""
    assert "Traceback" not in captured.err


def test_feature_park_reaches_the_live_parker_for_the_app_found(
    progress_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["feature", "park"])

    captured = capsys.readouterr()
    assert code == 1  # the real parker refuses: no active feature / not a repo
    assert captured.err != ""
    assert "Traceback" not in captured.err


def test_feature_unpark_reaches_the_live_parker_for_the_app_found(
    progress_app: AppLayout, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["feature", "unpark", "--no-stash"])

    captured = capsys.readouterr()
    assert code == 1  # the real parker refuses: nothing is parked
    assert captured.err != ""
    assert "Traceback" not in captured.err


def _list_app(isolated: Path, monkeypatch: pytest.MonkeyPatch, parked: object) -> Path:
    app = _folder(isolated / "app", {**_PROGRESS_STATUS, "parked": parked})
    item = {
        "slug": "dark-mode",
        "title": "Dark mode",
        "description": "d",
        "state": "active",
        "added": "2026-11-07T12:00:00Z",
        "brief": "docs/features/dark-mode.md",
    }
    (app / ".bull" / "backlog.json").write_text(
        json.dumps({"format": 1, "items": [item]}), encoding="utf-8"
    )
    monkeypatch.chdir(app)
    return app


_PARKED = {
    "slug": "dark-mode",
    "stage": 5,
    "checkpoints": [],
    "applied_contracts": [],
    "standalone_tweak": False,
    "branch": "main",
    "stash": None,
}


def test_feature_list_marks_the_parked_feature_from_the_status(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _list_app(isolated, monkeypatch, _PARKED)

    assert main(["feature", "list"]) == 0
    assert "active (parked)" in capsys.readouterr().out

    assert main(["feature", "list", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert items[0]["slug"] == "dark-mode"
    assert items[0]["parked"] is True


def test_feature_list_marks_nothing_parked_when_the_status_has_no_parked_feature(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _list_app(isolated, monkeypatch, None)

    assert main(["feature", "list"]) == 0
    assert "(parked)" not in capsys.readouterr().out

    assert main(["feature", "list", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert items[0]["parked"] is False


# --- feature night-run ------------------------------------------------------------------


def _all_args(args: tuple[object, ...], kwargs: dict[str, object]) -> list[object]:
    return [*args, *kwargs.values()]


@pytest.mark.parametrize(
    "argv",
    [
        ["night", "--help"],
        ["night", "report", "--help"],
        ["night", "seen", "--help"],
        ["night", "budget", "--help"],
        ["night", "fix", "--help"],
        ["night", "merge", "--help"],
        ["night", "ask", "--help"],
        ["queue", "schedule", "--help"],
    ],
)
def test_the_night_commands_and_queue_schedule_are_registered(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(argv)

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


def test_night_takes_app_and_scheduled_options() -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    args = parser.parse_args(["night", "--app", "/tmp/x", "--scheduled"])

    assert callable(args.run)
    assert args.scheduled is True
    assert Path(args.app) == Path("/tmp/x")


def test_building_the_night_commands_does_not_build_the_night(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    monkeypatch.chdir(app)
    built: list[object] = []
    original_night = LiveNight.__init__
    original_session = LiveNightSession.__init__

    def night_init(self: LiveNight, *args: object, **kwargs: object) -> None:
        built.append(self)
        original_night(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    def session_init(self: LiveNightSession, *args: object, **kwargs: object) -> None:
        built.append(self)
        original_session(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(LiveNight, "__init__", night_init)
    monkeypatch.setattr(LiveNightSession, "__init__", session_init)

    _table()

    assert built == []


def _patch_night(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[tuple[tuple[object, ...], dict[str, object]]], list[object]]:
    """Record what `LiveNight` is built with and what its `run` is asked; `run` does nothing."""
    built: list[tuple[tuple[object, ...], dict[str, object]]] = []
    runs: list[object] = []

    def init(self: LiveNight, *args: object, **kwargs: object) -> None:
        built.append((args, kwargs))

    def run(
        self: LiveNight, apps: object = None, scheduled: bool = False
    ) -> list[object]:
        runs.append((apps, scheduled))
        return []

    monkeypatch.setattr(LiveNight, "__init__", init)
    monkeypatch.setattr(LiveNight, "run", run)
    return built, runs


def test_the_night_command_runs_the_live_night_for_the_apps_it_names(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    built, runs = _patch_night(monkeypatch)
    target = isolated / "tally"

    code = main(["night", "--app", str(target), "--scheduled"])

    assert code == 0
    assert len(built) == 1
    assert runs == [([target], True)]


def test_the_night_command_without_app_runs_every_opted_in_app(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    _, runs = _patch_night(monkeypatch)

    code = main(["night"])

    assert code == 0
    assert runs == [(None, False)]


def test_the_night_is_given_the_headless_launcher_of_claude_code_and_a_queue_lock(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    built, _ = _patch_night(monkeypatch)

    main(["night"])

    args, kwargs = built[0]
    given = _all_args(args, kwargs)
    assert any(isinstance(value, LiveHeadless) for value in given)
    assert any(isinstance(value, LiveQueueLock) for value in given)


def test_the_merge_queue_is_given_the_queue_lock(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[tuple[tuple[object, ...], dict[str, object]]] = []
    original = LiveMergeQueue.__init__

    def recording(self: LiveMergeQueue, *args: object, **kwargs: object) -> None:
        built.append((args, kwargs))
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(LiveMergeQueue, "__init__", recording)
    wiring.get_wiring()._queue()

    given = _all_args(*built[0])
    assert any(isinstance(value, LiveQueueLock) for value in given)


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )


def test_queue_run_is_refused_while_a_night_holds_the_queue_lock(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _folder(isolated / "app", _APP_STATUS)
    _git(app, "init", "-q", "-b", "main")
    _git(app, "add", "-A")
    _git(app, "commit", "-q", "-m", "start")
    monkeypatch.chdir(app)
    monkeypatch.delenv("BULL_QUEUE_LOCK", raising=False)
    lock = app / ".git" / "bull-queue.lock"
    lock.write_text(
        json.dumps(
            {
                "format": 1,
                "token": "t0k3n",
                "holder": "night",
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "since": "2026-12-09T01:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    code = main(["queue", "run"])

    assert code == 1
    assert "night run is merging" in capsys.readouterr().err
    assert lock.exists()


_FULL_STATUS = {
    **_APP_STATUS,
    "stage": 0,
    "checkpoints": [],
    "modules": [],
    "pause": None,
    "waiting": None,
    "approvals": [],
    "plan": None,
    "feature": None,
    "adoption": None,
}

_NIGHT_RECORD = {
    "format": 1,
    "name": "2026-12-08",
    "started": "2026-12-08T01:00:00+00:00",
    "finished": "2026-12-08T01:20:00+00:00",
    "outcome": "ran",
    "reason": "",
    "night_branch": "night/2026-12-08",
    "main_moved": True,
    "main_reason": "",
    "merged": [{"slug": "reset-button", "sha": "abc1234", "tag": "t"}],
    "fixed": [],
    "fixes_used": 0,
    "waiting": [],
    "questions": [],
    "session": None,
    "worktree_kept": None,
    "after_merge": None,
    "set_aside": None,
}


def _night_app(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """An app with an unseen night record, opted in and registered; its summary line."""
    app = _folder(isolated / "app", _FULL_STATUS)
    _git(app, "init", "-q", "-b", "main")
    monkeypatch.chdir(app)
    folder = app / ".bull" / "run" / "night"
    folder.mkdir(parents=True)
    record = {**_NIGHT_RECORD, "app": str(app)}
    (folder / "2026-12-08.json").write_text(json.dumps(record), encoding="utf-8")
    layouts = wiring.get_wiring().layouts
    config = layouts.user_config_dir()
    config.mkdir(parents=True, exist_ok=True)
    (config / "night.json").write_text(
        json.dumps({"format": 1, "apps": [str(app)]}), encoding="utf-8"
    )
    (config / "apps.json").write_text(
        json.dumps(
            {
                "format": 1,
                "apps": [
                    {
                        "path": str(app),
                        "kind": "app",
                        "added": "2026-12-01T00:00:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    line = LiveNightReports(layouts, wiring.get_wiring().files).unseen_line(app)
    assert line
    return app, line


def test_the_session_start_hook_shows_the_nights_line(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, line = _night_app(isolated, monkeypatch)

    code = _run_real_hook("session-start", app, monkeypatch)

    assert code == 0
    assert line in capsys.readouterr().out.replace('\\"', '"')


def test_status_shows_the_nights_line_among_its_notices(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, line = _night_app(isolated, monkeypatch)

    code = main(["status"])

    assert code == 0
    assert line in capsys.readouterr().out


def test_status_json_carries_the_night_object_and_apps_json_its_unseen_line(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _app, line = _night_app(isolated, monkeypatch)

    assert main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert main(["apps", "--json"]) == 0
    apps = json.loads(capsys.readouterr().out)

    assert status["night"] == {
        "name": "2026-12-08",
        "line": "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting",
        "seen": False,
    }
    assert [entry["night"] for entry in apps["apps"]] == [line]


def test_night_report_lists_the_app_and_night_seen_clears_it_everywhere(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, line = _night_app(isolated, monkeypatch)

    assert main(["night", "report"]) == 0
    report = capsys.readouterr().out
    assert main(["night", "seen"]) == 0
    capsys.readouterr()
    assert main(["night", "report"]) == 0
    after = capsys.readouterr().out
    assert main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert main(["apps", "--json"]) == 0
    apps = json.loads(capsys.readouterr().out)

    assert line in report or app.name in report
    assert "no unread night reports" in after
    assert status["night"] == {
        "name": "2026-12-08",
        "line": "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting",
        "seen": True,
    }
    assert [entry["night"] for entry in apps["apps"]] == [None]


def test_night_seen_from_a_subfolder_marks_the_apps_report(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)
    sub = app / "src" / "deep"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)

    code = main(["night", "seen"])
    captured = capsys.readouterr()
    monkeypatch.chdir(app)
    assert main(["night", "report"]) == 0
    after = capsys.readouterr().out

    assert code == 0
    assert "marked 2026-12-08 as read" in captured.out
    assert "no night report" not in captured.out + captured.err
    assert "no unread night reports" in after


def test_status_json_has_no_night_object_without_a_record(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _folder(isolated / "app", _FULL_STATUS)
    _git(app, "init", "-q", "-b", "main")
    monkeypatch.chdir(app)

    assert main(["status", "--json"]) == 0

    assert json.loads(capsys.readouterr().out)["night"] is None


def test_status_json_night_line_carries_the_missed_flag_before_and_after_seen(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)
    record = {**_NIGHT_RECORD, "app": str(app), "outcome": "missed", "merged": []}
    record["main_moved"] = False
    record["reason"] = "started at 7"
    path = app / ".bull" / "run" / "night" / "2026-12-08.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    expected = "Night 2026-12-08: 0 merged, 0 fixed, 0 waiting, missed"

    assert main(["status", "--json"]) == 0
    before = json.loads(capsys.readouterr().out)["night"]
    assert main(["night", "seen"]) == 0
    capsys.readouterr()
    assert main(["status", "--json"]) == 0
    after = json.loads(capsys.readouterr().out)["night"]

    assert before["line"] == expected and before["seen"] is False
    assert after["line"] == expected and after["seen"] is True


def test_status_json_with_an_unreadable_night_record_has_null_night_and_a_warning(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)
    (app / ".bull" / "run" / "night" / "2026-12-08.json").write_text(
        "{oops", encoding="utf-8"
    )

    code = main(["status", "--json"])

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["night"] is None
    assert captured.err.strip() != ""
    assert "night" in captured.err.lower()


def test_night_report_runs_outside_an_app_and_in_a_broken_app(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(isolated)
    assert main(["night", "report"]) == 0
    assert "no unread night reports" in capsys.readouterr().out
    app = _folder(isolated / "broken", {"format": 99, "kind": "app"})
    (app / ".bull" / "config.toml").write_text("pause_5h = [[[\n", encoding="utf-8")
    monkeypatch.chdir(app)
    assert main(["config", "show"]) == 1  # the app really is broken
    capsys.readouterr()

    code = main(["night", "report", "--json"])

    assert code == 0
    assert "apps" in json.loads(capsys.readouterr().out)


def test_queue_schedule_shows_the_night_list(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)

    code = main(["queue", "schedule", "--json"])

    assert code == 0
    assert str(app) in capsys.readouterr().out


# --- feature night-run: coverage triage -------------------------------------------------


def test_status_with_an_unreadable_night_record_shows_no_notice_and_warns_once(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)
    (app / ".bull" / "run" / "night" / "2026-12-08.json").write_text(
        "{oops", encoding="utf-8"
    )

    code = main(["status"])

    captured = capsys.readouterr()
    assert code == 0
    assert "reset-button" not in captured.out
    assert "night" in captured.err.lower()
    assert len(captured.err.strip().splitlines()) == 1


def test_status_json_with_an_unreadable_night_record_warns_only_once(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, _ = _night_app(isolated, monkeypatch)
    (app / ".bull" / "run" / "night" / "2026-12-08.json").write_text(
        "{oops", encoding="utf-8"
    )

    code = main(["status", "--json"])

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["night"] is None
    assert len(captured.err.strip().splitlines()) == 1


def test_the_night_reads_each_apps_own_settings(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built, _ = _patch_night(monkeypatch)
    here = _folder(isolated / "here", _FULL_STATUS)
    other = _folder(isolated / "other", _FULL_STATUS)
    (other / ".bull" / "config.toml").write_text(
        "format = 1\nmax_attempts = 7\n", encoding="utf-8"
    )
    monkeypatch.chdir(here)
    main(["night"])

    settings_for = built[0][1]["settings_for"]

    assert settings_for(other).get("max_attempts") == 7  # type: ignore[operator]
    assert settings_for(here).get("max_attempts") != 7  # type: ignore[operator]


def test_the_night_cli_session_is_a_live_night_session_over_the_app_found(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _folder(isolated / "wt", _FULL_STATUS)
    _git(app, "init", "-q", "-b", "main")
    monkeypatch.chdir(app)
    seen: list[object] = []
    original = LiveNightSession.__init__

    def init(self: LiveNightSession, *args: object, **kwargs: object) -> None:
        seen.append(args[0])
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(LiveNightSession, "__init__", init)

    session = wiring.get_wiring()._night_session()

    assert isinstance(session, LiveNightSession)
    assert [Path(str(a.root)).resolve() for a in seen] == [app.resolve()]  # type: ignore[attr-defined]


def test_the_queue_locks_liveness_check_sees_this_process_as_alive() -> None:
    assert wiring._pid_alive(os.getpid()) is True


def test_the_queue_locks_liveness_check_sees_a_missing_process_as_dead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def kill(pid: int, sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", kill)

    assert wiring._pid_alive(999_999) is False


def test_the_queue_locks_liveness_check_counts_an_unsignallable_process_as_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def kill(pid: int, sig: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "kill", kill)

    assert wiring._pid_alive(1) is True


def test_app_ops_prepare_checkout_delegates_to_the_stack_and_returns_its_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bull.Modules.foundation.mocks import MockRunner, sample_layout
    from bull.Modules.settings.mocks import MockSettings
    from bull.Modules.stacks.mocks import MockStackOps

    ops = MockStackOps()
    monkeypatch.setattr(wiring, "LiveStackOps", lambda *a: ops)
    app = sample_layout()
    adapter = wiring._AppOps(
        MockStackRegistry(), MockRunner(), lambda a: MockSettings()
    )

    items = adapter.prepare_checkout(app, "web")

    assert items == ops.prepared
    assert ops.calls == [("prepare_checkout", (app, "web"))]


# --- feature push-after-merge -----------------------------------------------------------


def _push_app(root: Path, enabled: bool | None) -> Path:
    app = _folder(root, _APP_STATUS)
    text = "format = 1\n"
    if enabled is not None:
        text += f"[push]\nenabled = {'true' if enabled else 'false'}\n"
    (app / ".bull" / "config.toml").write_text(text, encoding="utf-8")
    return app


def test_queue_push_is_registered(capsys: pytest.CaptureFixture[str]) -> None:
    parser = argparse.ArgumentParser(prog="bull")
    commands = parser.add_subparsers(dest="command")
    wiring.get_wiring().register_commands(commands)

    with pytest.raises(SystemExit) as raised:
        parser.parse_args(["queue", "push", "--help"])

    assert raised.value.code == 0
    assert capsys.readouterr().out != ""


@pytest.mark.parametrize(("enabled", "expected"), [(None, False), (True, True)])
def test_the_merge_queue_pusher_follows_the_apps_push_enabled_setting(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool | None,
    expected: bool,
) -> None:
    app = _push_app(isolated / "app", enabled)
    monkeypatch.chdir(app)
    built: list[tuple[tuple[object, ...], dict[str, object]]] = []
    original = LiveMergeQueue.__init__

    def recording(self: LiveMergeQueue, *args: object, **kwargs: object) -> None:
        built.append((args, kwargs))
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(LiveMergeQueue, "__init__", recording)
    wiring.get_wiring()._queue()

    pushers = [v for v in _all_args(*built[0]) if hasattr(v, "enabled")]
    assert len(pushers) == 1
    assert pushers[0].enabled() is expected  # type: ignore[attr-defined]  # duck-typed pusher


def test_the_night_gets_a_pusher_for_each_app_with_that_apps_settings(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on = _push_app(isolated / "on", True)
    off = _push_app(isolated / "off", None)
    monkeypatch.chdir(on)
    built, _ = _patch_night(monkeypatch)

    main(["night"])

    pusher_for = built[0][1]["pusher_for"]
    assert callable(pusher_for)
    assert pusher_for(on).enabled() is True  # type: ignore[operator]  # taken from kwargs
    assert pusher_for(off).enabled() is False  # type: ignore[operator]  # taken from kwargs


def test_queue_push_without_a_remote_says_not_pushed_and_succeeds(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = _push_app(isolated / "app", None)
    _git(app, "init", "-q", "-b", "main")
    _git(app, "add", "-A")
    _git(app, "commit", "-q", "-m", "start")
    monkeypatch.chdir(app)
    monkeypatch.delenv("BULL_QUEUE_LOCK", raising=False)

    code = main(["queue", "push"])

    assert code == 0
    assert "not pushed: no remote" in capsys.readouterr().out


# --- feature phone-notifications --------------------------------------------------------


def test_the_notify_command_has_every_subcommand_of_the_commands_table() -> None:
    notify = _table().choices["notify"]
    leaves = [
        action
        for action in notify._actions
        if isinstance(action, argparse._SubParsersAction)
    ]

    assert len(leaves) == 1
    assert {"setup", "relay", "test", "status"} <= set(leaves[0].choices)


def test_the_night_is_given_a_live_outbox(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    built, _ = _patch_night(monkeypatch)

    main(["night"])

    _, kwargs = built[0]
    assert isinstance(kwargs["outbox"], LiveOutbox)


def test_the_hooks_get_stop_notices_for_the_apps_root_over_a_live_outbox(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[object, ...]] = []
    original = wiring.StopNotices.__init__

    def init(self: object, *args: object, **kwargs: object) -> None:
        seen.append((*args, *kwargs.values()))
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(wiring.StopNotices, "__init__", init)

    wiring.get_wiring().live_hooks(real_app)

    assert len(seen) == 1
    assert seen[0][0] == real_app.root
    assert any(isinstance(value, LiveOutbox) for value in seen[0])


def _directory(monkeypatch: pytest.MonkeyPatch) -> AppDirectory:
    """The `AppDirectory` the composition root hands to notify's command registration."""
    from bull.Modules.notify import cli as notify_cli

    captured: list[object] = []

    def register(*args: object, **kwargs: object) -> None:
        captured.append(kwargs["directory"] if "directory" in kwargs else args[4])

    monkeypatch.setattr(notify_cli, "register", register)
    _table()
    assert len(captured) == 1
    provider = captured[0]
    assert callable(provider)
    directory: AppDirectory = provider()
    return directory


def _register(isolated: Path, *entries: tuple[Path, str]) -> None:
    config = wiring.get_wiring().layouts.user_config_dir()
    config.mkdir(parents=True, exist_ok=True)
    (config / "apps.json").write_text(
        json.dumps(
            {
                "format": 1,
                "apps": [
                    {
                        "path": str(path),
                        "kind": kind,
                        "added": "2026-12-01T00:00:00+00:00",
                    }
                    for path, kind in entries
                ],
            }
        ),
        encoding="utf-8",
    )


def test_the_directory_lists_registered_apps_whose_folder_exists(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    tally = _folder(isolated / "tally", _FULL_STATUS)
    stack = _folder(isolated / "mystack", _STACK_STATUS)
    _register(
        isolated,
        (tally, "app"),
        (isolated / "gone", "app"),
        (stack, "stack"),
    )

    apps = _directory(monkeypatch).apps()

    assert [app.path for app in apps] == [tally]
    assert apps[0].name == "tally"
    assert isinstance(apps[0], NotifyApp)


def test_the_directory_names_the_tmux_session_as_appinit_does_and_says_if_it_runs(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    tally = _folder(isolated / "tally", _FULL_STATUS)
    _register(isolated, (tally, "app"))
    built = wiring.get_wiring()
    expected = built._tmux().session_name(tally)

    stopped = _directory(monkeypatch).apps()[0]

    assert stopped.tmux_session == expected
    assert stopped.running is False

    tmux = MockTmux()
    tmux.running_names = {tmux.session_name(tally)}
    monkeypatch.setattr(built, "_tmux", lambda: tmux)

    running = _directory(monkeypatch).apps()[0]

    assert running.running is True
    assert running.tmux_session == tmux.session_name(tally)


def test_the_directory_session_is_the_apps_session_store_state(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(isolated)
    tally = _folder(isolated / "tally", _FULL_STATUS)
    _register(isolated, (tally, "app"))
    _run_real_hook("stop", tally, monkeypatch)
    directory = _directory(monkeypatch)

    state = directory.session(tally)

    assert state.asking is None
    assert state.activity is not None
    assert state.activity.value == "idle"


def _summary(isolated: Path, monkeypatch: pytest.MonkeyPatch, tally: Path) -> str:
    _register(isolated, (tally, "app"))
    return _directory(monkeypatch).summary(tally)


def test_the_directory_summary_gives_the_stage_and_next_step_with_the_open_question(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tally = _folder(isolated / "tally", {**_FULL_STATUS, "stage": 3})
    monkeypatch.chdir(tally)
    main(["status", "asking", "approve the memo"])
    capsys.readouterr()

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 3, next: ")
    assert text.endswith("; asks: approve the memo")


def test_the_directory_summary_says_working_while_the_agent_works(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tally = _folder(isolated / "tally", {**_FULL_STATUS, "stage": 3})
    monkeypatch.chdir(tally)
    _run_real_hook("human-reply", tally, monkeypatch, "go")

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 3, next: ")
    assert text.endswith("; working")


def test_the_directory_summary_says_idle_when_the_agent_stopped(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tally = _folder(isolated / "tally", {**_FULL_STATUS, "stage": 3})
    monkeypatch.chdir(tally)
    _run_real_hook("stop", tally, monkeypatch)

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 3, next: ")
    assert text.endswith("; idle")


def test_the_directory_summary_reports_an_unreadable_status(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tally = _folder(isolated / "tally", None, raw="{not json")
    monkeypatch.chdir(tally)

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: can't read status: ")
    assert len(text) > len("tally: can't read status: ")


def test_the_directory_summary_uses_the_adoptions_stage_when_one_is_in_progress(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = {
        **_FULL_STATUS,
        "stage": 6,
        "adoption": {"stage": 4, "checkpoints": ["outline-approved", "setup"]},
    }
    tally = _folder(isolated / "tally", status)
    monkeypatch.chdir(tally)

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 4, next: ")


def test_the_directory_summary_uses_the_features_stage_when_there_is_no_adoption(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = {
        **_FULL_STATUS,
        "stage": 6,
        "feature": {
            "slug": "dark-mode",
            "stage": 2,
            "checkpoints": ["outline-approved"],
            "applied_contracts": [],
        },
    }
    tally = _folder(isolated / "tally", status)
    monkeypatch.chdir(tally)

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 2, next: ")


def test_the_directory_summary_has_no_suffix_without_question_or_activity(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tally = _folder(isolated / "tally", {**_FULL_STATUS, "stage": 3})
    monkeypatch.chdir(tally)

    text = _summary(isolated, monkeypatch, tally)

    assert text.startswith("tally: stage 3, next: ")
    assert "; " not in text
    assert not text.endswith(("working", "idle"))


def test_the_directory_summary_of_a_git_repo_still_works_out_the_next_step(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tally = _folder(isolated / "tally", {**_FULL_STATUS, "stage": 3})
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    for args in (
        ["init", "-q", "-b", "trunk-x"],
        ["add", "-A"],
        ["commit", "-q", "-m", "first"],
    ):
        subprocess.run(["git", *args], cwd=tally, env=env, check=True)
    monkeypatch.chdir(tally)

    text = _summary(isolated, monkeypatch, tally)

    assert "can't read status" not in text
    assert text.startswith("tally: stage 3, next: ")


# --- feature auto-resume-after-usage-pause ----------------------------------------------


def _record_restarts(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[LiveRestarts], list[dict[str, object]]]:
    """Record every `LiveRestarts` built (the object and its named arguments)."""
    instances: list[LiveRestarts] = []
    arguments: list[dict[str, object]] = []
    original = LiveRestarts.__init__

    def init(self: LiveRestarts, *args: object, **kwargs: object) -> None:
        bound = inspect.signature(original).bind(self, *args, **kwargs)
        named = dict(bound.arguments)
        named.pop("self")
        instances.append(self)
        arguments.append(named)
        original(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(LiveRestarts, "__init__", init)
    return instances, arguments


def _restart_driver(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmux: MockTmux
) -> object:
    """The `SessionDriver` the wiring gives `LiveRestarts` for the hooks' app."""
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(wiring.get_wiring(), "_tmux", lambda: tmux)

    wiring.get_wiring().live_hooks(real_app)

    assert len(arguments) >= 1
    return arguments[0]["driver"]


def test_the_restart_command_has_every_subcommand() -> None:
    restart = _table().choices["restart"]
    leaves = [
        action
        for action in restart._actions
        if isinstance(action, argparse._SubParsersAction)
    ]

    assert len(leaves) == 1
    assert {"handoff", "run"} <= set(leaves[0].choices)


def test_the_hooks_are_built_with_live_restarts_for_the_apps_root(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    instances, arguments = _record_restarts(monkeypatch)

    wiring.get_wiring().live_hooks(real_app)

    assert len(instances) >= 1
    assert arguments[0]["root"] == real_app.root


def test_live_hooks_and_stop_notices_both_get_the_same_live_restarts(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    instances, _ = _record_restarts(monkeypatch)
    seen: dict[str, list[object]] = {"hooks": [], "notices": []}
    original_hooks = wiring.LiveHooks.__init__
    original_notices = wiring.StopNotices.__init__

    def hooks_init(self: object, *args: object, **kwargs: object) -> None:
        seen["hooks"].extend([*args, *kwargs.values()])
        original_hooks(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    def notices_init(self: object, *args: object, **kwargs: object) -> None:
        seen["notices"].extend([*args, *kwargs.values()])
        original_notices(self, *args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(wiring.LiveHooks, "__init__", hooks_init)
    monkeypatch.setattr(wiring.StopNotices, "__init__", notices_init)

    wiring.get_wiring().live_hooks(real_app)

    in_hooks = [v for v in seen["hooks"] if isinstance(v, LiveRestarts)]
    in_notices = [v for v in seen["notices"] if isinstance(v, LiveRestarts)]
    assert len(in_hooks) == 1
    assert len(in_notices) == 1
    assert in_hooks[0] is in_notices[0]
    assert in_hooks[0] in instances


def test_status_gets_the_restarts_after_pause_and_after_resume(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bull.Modules.status import cli as status_cli

    _, arguments = _record_restarts(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(
        LiveRestarts, "after_pause", lambda self: calls.append("pause") or "LINE"
    )
    monkeypatch.setattr(
        LiveRestarts, "after_resume", lambda self: calls.append("resume")
    )
    captured: list[dict[str, object]] = []
    original = status_cli.register

    def register(*args: object, **kwargs: object) -> None:
        captured.append(kwargs)
        original(*args, **kwargs)  # type: ignore[arg-type]  # forwarding untyped *args

    monkeypatch.setattr(status_cli, "register", register)

    _table()

    assert len(captured) == 1
    after_pause = captured[0]["after_pause"]
    after_resume = captured[0]["after_resume"]
    assert callable(after_pause)
    assert callable(after_resume)
    assert after_pause() == "LINE"
    after_resume()
    assert calls == ["pause", "resume"]
    assert arguments[-1]["root"] == real_app.root


def test_bull_restart_shows_the_pending_restart_of_the_app_found(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(LiveRestarts, "pending", lambda self: None)

    code = main(["restart"])

    assert code == 0
    assert "nothing pending" in capsys.readouterr().out
    assert arguments[-1]["root"] == real_app.root


def test_bull_restart_handoff_runs_the_live_restarts_handoff(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reasons: list[str] = []

    def handoff(self: LiveRestarts, reason: str) -> Handoff:
        reasons.append(reason)
        return Handoff(HandoffVerdict.RESTART, reason)

    monkeypatch.setattr(LiveRestarts, "handoff", handoff)

    code = main(["restart", "handoff", "Counter merged"])

    assert code == 0
    assert reasons == ["Counter merged"]
    assert "RESTART: Counter merged" in capsys.readouterr().out


def test_bull_restart_run_restarts_the_app_found_from_the_current_folder(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(LiveRestarts, "run", lambda self: "restarted app: x")

    code = main(["restart", "run"])

    assert code == 0
    assert "restarted app: x" in capsys.readouterr().out
    assert arguments[-1]["root"] == real_app.root


def test_bull_restart_run_with_app_restarts_that_app(
    real_app: AppLayout,
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    other = _folder(isolated / "other", _APP_STATUS)
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(LiveRestarts, "run", lambda self: "restarted other: x")

    code = main(["restart", "run", "--app", str(other)])

    assert code == 0
    assert "restarted other: x" in capsys.readouterr().out
    assert Path(str(arguments[-1]["root"])).resolve() == other.resolve()


def test_bull_restart_run_with_app_outside_any_app_is_refused(
    real_app: AppLayout,
    isolated: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bare = isolated / "bare"
    bare.mkdir()

    code = main(["restart", "run", "--app", str(bare)])

    err = capsys.readouterr().err
    assert code == 1
    assert "not a bull app" in err
    assert "fix:" in err


def test_bull_restart_run_with_app_naming_a_stack_repo_is_refused(
    real_app: AppLayout,
    isolated: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _folder(isolated / "repo", _STACK_STATUS)

    code = main(["restart", "run", "--app", str(repo)])

    err = capsys.readouterr().err
    assert code == 1
    assert "is a stack repo" in err


@pytest.mark.parametrize("available", [True, False])
def test_the_session_driver_is_available_when_tmux_is(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, available: bool
) -> None:
    tmux = MockTmux()
    tmux.is_available = available
    driver = _restart_driver(real_app, monkeypatch, tmux)

    assert driver.available() is available  # type: ignore[attr-defined]


def test_the_session_driver_runs_when_the_apps_tmux_session_does(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmux = MockTmux()
    tmux.running_names = set()
    driver = _restart_driver(real_app, monkeypatch, tmux)

    stopped = driver.running(real_app.root)  # type: ignore[attr-defined]
    tmux.running_names = {tmux.session_name(real_app.root)}
    running = driver.running(real_app.root)  # type: ignore[attr-defined]

    assert stopped is False
    assert running is True


def test_the_session_driver_is_inside_when_the_current_session_has_the_apps_name(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmux = MockTmux()
    driver = _restart_driver(real_app, monkeypatch, tmux)
    results: dict[str, bool] = {}

    tmux.current = tmux.session_name(real_app.root)
    results["same"] = driver.inside(real_app.root)  # type: ignore[attr-defined]
    tmux.current = "bull-elsewhere-123456"
    results["other"] = driver.inside(real_app.root)  # type: ignore[attr-defined]
    tmux.current = None
    results["outside"] = driver.inside(real_app.root)  # type: ignore[attr-defined]

    assert results == {"same": True, "other": False, "outside": False}


def test_the_session_driver_types_a_line_into_the_apps_session(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmux = MockTmux()
    driver = _restart_driver(real_app, monkeypatch, tmux)

    driver.type_line(real_app.root, "/clear")  # type: ignore[attr-defined]

    assert tmux.sent == [(tmux.session_name(real_app.root), "/clear")]


def test_the_session_driver_type_line_lets_the_tmux_error_through(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmux = MockTmux()
    tmux.send_error = BullError("no such session")
    driver = _restart_driver(real_app, monkeypatch, tmux)

    with pytest.raises(BullError, match="no such session"):
        driver.type_line(real_app.root, "/clear")  # type: ignore[attr-defined]


def test_the_session_driver_starts_the_session_detached_with_the_prompt(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[tuple[Path, list[str]]] = []

    def start_detached(self: LiveAppInit, path: Path, extra: object) -> str:
        started.append((path, list(extra)))  # type: ignore[call-overload]
        return "bull-app-9e8d7c"

    monkeypatch.setattr(LiveAppInit, "start_detached", start_detached)
    driver = _restart_driver(real_app, monkeypatch, MockTmux())

    driver.start(real_app.root, "/bull:resume")  # type: ignore[attr-defined]

    assert started == [(real_app.root, ["/bull:resume"])]


def test_the_restart_names_the_session_as_appinits_tmux_does(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmux = MockTmux()
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(wiring.get_wiring(), "_tmux", lambda: tmux)

    wiring.get_wiring().live_hooks(real_app)

    name_for = arguments[-1]["name_for"]
    assert callable(name_for)
    assert name_for(real_app.root) == tmux.session_name(real_app.root)


# --- bull_argv given to LiveRestarts (verify review fix) ---------------------------------


def _bull_argv_for(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, argv0: str
) -> object:
    """The `bull_argv` the wiring gives `LiveRestarts` when `sys.argv[0]` is `argv0`."""
    _, arguments = _record_restarts(monkeypatch)
    monkeypatch.setattr(sys, "argv", [argv0, "status"])

    wiring.get_wiring().live_hooks(real_app)

    return tuple(arguments[-1]["bull_argv"])  # type: ignore[call-overload]


def _script(path: Path, *, executable: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755 if executable else 0o644)
    return path


def test_bull_argv_is_the_executable_script_path_without_py(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = _script(tmp_path / "bin" / "bull", executable=True)

    result = _bull_argv_for(real_app, monkeypatch, str(script))

    assert result == (str(script.resolve()),)


def test_bull_argv_runs_the_module_for_a_dunder_main_path(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_py = _script(tmp_path / "bull" / "__main__.py", executable=True)

    result = _bull_argv_for(real_app, monkeypatch, str(main_py))

    assert result == (sys.executable, "-m", "bull")


def test_bull_argv_runs_the_module_when_the_script_does_not_exist(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = _bull_argv_for(real_app, monkeypatch, str(tmp_path / "nowhere" / "bull"))

    assert result == (sys.executable, "-m", "bull")


def test_bull_argv_runs_the_module_when_the_script_is_not_executable(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = _script(tmp_path / "bin" / "bull", executable=False)

    result = _bull_argv_for(real_app, monkeypatch, str(script))

    assert result == (sys.executable, "-m", "bull")


def test_bull_argv_resolves_a_relative_script_path_to_absolute(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = _script(tmp_path / "bin" / "bull", executable=True)
    monkeypatch.chdir(tmp_path)

    result = _bull_argv_for(real_app, monkeypatch, "bin/bull")

    assert result == (str(script.resolve()),)


# --- feature bull-open-starts-the-telegram-relay ----------------------------------------


class _FakeRelayControl:
    """Stands in for `LiveRelayControl` as wiring sees it; records how it was built."""

    built: ClassVar[list[tuple[tuple[object, ...], dict[str, object]]]] = []
    pid: ClassVar[int | None] = None

    def __init__(self, *args: object, **kwargs: object) -> None:
        type(self).built.append((args, kwargs))

    def start_background(self) -> int | None:
        return type(self).pid

    def stop(self) -> int | None:
        return None

    def last_log_line(self) -> str | None:
        return None


@pytest.fixture
def fake_relay(monkeypatch: pytest.MonkeyPatch) -> type[_FakeRelayControl]:
    _FakeRelayControl.built = []
    _FakeRelayControl.pid = None
    monkeypatch.setattr(wiring, "LiveRelayControl", _FakeRelayControl)
    return _FakeRelayControl


def _registered_kwargs(
    monkeypatch: pytest.MonkeyPatch, module: object
) -> dict[str, object]:
    """Build the command table and return the keywords `module.register` was given."""
    seen: dict[str, object] = {}
    original = module.register  # type: ignore[attr-defined]

    def register(*args: object, **kwargs: object) -> object:
        seen.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "register", register)
    _table()
    return seen


def test_open_is_wired_with_a_before_open_that_reports_the_started_relay(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    fake_relay: type[_FakeRelayControl],
) -> None:
    fake_relay.pid = 4321
    before_open = _registered_kwargs(monkeypatch, wiring.appinit_cli)["before_open"]

    line = before_open()  # type: ignore[operator]  # taken from kwargs

    log = wiring.get_wiring().layouts.user_data_dir() / "notify" / "relay.log"
    assert line == f"Telegram relay started (pid 4321); log: {log}"


def test_open_is_wired_with_a_before_open_that_says_nothing_without_a_relay_start(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    fake_relay: type[_FakeRelayControl],
) -> None:
    fake_relay.pid = None
    before_open = _registered_kwargs(monkeypatch, wiring.appinit_cli)["before_open"]

    assert before_open() is None  # type: ignore[operator]  # taken from kwargs


def test_the_relay_control_is_built_with_restarts_bull_argv(
    real_app: AppLayout,
    monkeypatch: pytest.MonkeyPatch,
    fake_relay: type[_FakeRelayControl],
    tmp_path: Path,
) -> None:
    script = _script(tmp_path / "bin" / "bull", executable=True)
    monkeypatch.setattr(sys, "argv", [str(script), "open"])
    before_open = _registered_kwargs(monkeypatch, wiring.appinit_cli)["before_open"]

    before_open()  # type: ignore[operator]  # taken from kwargs

    args, kwargs = fake_relay.built[-1]
    values = [*args, *kwargs.values()]
    assert any(
        isinstance(value, (tuple, list)) and tuple(value) == (str(script.resolve()),)
        for value in values
    )


def test_notify_is_registered_with_the_same_bull_argv(
    real_app: AppLayout, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = _script(tmp_path / "bin" / "bull", executable=True)
    monkeypatch.setattr(sys, "argv", [str(script), "notify"])

    bull_argv = _registered_kwargs(monkeypatch, wiring.notify_cli)["bull_argv"]

    assert tuple(bull_argv()) == (str(script.resolve()),)  # type: ignore[operator]


def test_notify_stop_is_registered_and_says_no_relay_is_running(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(isolated)
    leaves = [
        action
        for action in _table().choices["notify"]._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    assert "stop" in leaves[0].choices

    code = main(["notify", "stop"])

    assert code == 0
    assert "no relay is running" in capsys.readouterr().out
