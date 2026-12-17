"""Tests for the appinit mocks."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bull.Modules.appinit.Contracts import (
    AppInit,
    AppKind,
    AppRegistry,
    Doctor,
    DoctorReport,
    InitResult,
    Tmux,
)
from bull.Modules.appinit.mocks import (
    MockAppInit,
    MockAppRegistry,
    MockDoctor,
    MockTmux,
)
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.stacks.Contracts import CheckItem


def test_mock_app_init_satisfies_protocol() -> None:
    app_init: AppInit = MockAppInit()
    assert app_init.init(Path("/p")).root == Path("/p")


def test_mock_app_init_starts_with_no_calls() -> None:
    assert MockAppInit().calls == []


def test_mock_app_init_returns_created_result_for_path() -> None:
    result = MockAppInit().init(Path("/p"))
    assert result == InitResult(
        Path("/p"), created=True, relinked=False, adopting=False
    )


def test_mock_app_init_adopt_sets_adopting() -> None:
    assert MockAppInit().init(Path("/p"), adopt=True).adopting is True


def test_mock_app_init_records_init_calls() -> None:
    m = MockAppInit()
    m.init(Path("/a"))
    m.init(Path("/b"), adopt=True)
    assert m.calls == [("init", (Path("/a"), False)), ("init", (Path("/b"), True))]


def test_mock_app_init_open_argv_is_claude_plugin_dir_then_extra() -> None:
    argv = MockAppInit().open_argv(Path("/p"), ["--resume", "x"])
    assert argv == [
        "claude",
        "--plugin-dir",
        str(Path("/p") / ".bull" / "plugin"),
        "--resume",
        "x",
    ]


def test_mock_app_init_open_argv_without_extra_has_only_base() -> None:
    assert MockAppInit().open_argv(Path("/p"), []) == [
        "claude",
        "--plugin-dir",
        str(Path("/p") / ".bull" / "plugin"),
    ]


def test_mock_app_init_records_open_argv_calls() -> None:
    m = MockAppInit()
    m.open_argv(Path("/p"), ["a"])
    assert m.calls == [("open_argv", (Path("/p"), ("a",)))]


def test_mock_doctor_satisfies_protocol() -> None:
    doctor: Doctor = MockDoctor()
    assert isinstance(doctor.run(), DoctorReport)


def test_mock_doctor_starts_with_no_calls() -> None:
    assert MockDoctor().calls == []


def test_mock_doctor_records_run_calls() -> None:
    d = MockDoctor()
    d.run()
    d.run()
    assert d.calls == [("run", ()), ("run", ())]


def test_mock_doctor_default_report_core_ok_with_a_failing_stack_tool() -> None:
    report = MockDoctor().run()
    assert report.ok is True
    assert any(not i.ok for _, items in report.stacks for i in items)


def test_mock_doctor_returns_configured_report() -> None:
    d = MockDoctor()
    d.report = DoctorReport((CheckItem(False, "git", "install git"),), ())
    assert d.run() is d.report
    assert d.run().ok is False


def test_mock_app_init_open_argv_records_the_tmux_flag() -> None:
    m = MockAppInit()
    m.open_argv(Path("/p"), [])
    m.open_argv(Path("/p"), [], tmux=True)
    assert m.tmux_flags == [False, True]


def test_mock_app_init_open_argv_with_tmux_runs_a_tmux_session() -> None:
    argv = MockAppInit().open_argv(Path("/p"), ["x"], tmux=True)
    assert argv[:2] == ["tmux", "new-session"]
    assert "claude" in argv
    assert argv[-1] == "x"


def test_mock_doctor_default_report_lists_tmux_as_optional() -> None:
    report = MockDoctor().run()
    assert len(report.optional) == 1
    assert "tmux" in report.optional[0].item


def test_mock_tmux_satisfies_protocol() -> None:
    tmux: Tmux = MockTmux()
    assert tmux.available() is True


def test_mock_tmux_availability_is_configurable() -> None:
    t = MockTmux()
    t.is_available = False
    assert t.available() is False


def test_mock_tmux_session_name_has_folder_and_six_hex_digits() -> None:
    name = MockTmux().session_name(Path("/some/where/zzz_unknown"))
    assert re.fullmatch(r"bull-zzz_unknown-[0-9a-f]{6}", name)


def test_mock_tmux_session_name_is_stable_for_a_path() -> None:
    t = MockTmux()
    assert t.session_name(Path("/a/b")) == t.session_name(Path("/a/b"))


def test_mock_tmux_reports_a_configured_session_as_running() -> None:
    t = MockTmux()
    name = t.session_name(Path("/a/live"))
    t.running_names = {name}
    assert t.running(name) is True
    assert t.running("bull-other-000000") is False


def test_mock_tmux_nothing_runs_when_unavailable() -> None:
    t = MockTmux()
    name = t.session_name(Path("/a/live"))
    t.running_names = {name}
    t.is_available = False
    assert t.running(name) is False


def test_mock_app_registry_satisfies_protocol() -> None:
    registry: AppRegistry = MockAppRegistry()
    assert isinstance(registry.entries(), list)


def test_mock_app_registry_record_of_a_new_path_writes() -> None:
    r = MockAppRegistry()
    assert r.record(Path("/n/new_app"), AppKind.APP) is True
    assert Path("/n/new_app") in [e.path for e in r.entries()]


def test_mock_app_registry_record_of_same_path_and_kind_writes_nothing() -> None:
    r = MockAppRegistry()
    r.record(Path("/n/new_app"), AppKind.APP)
    assert r.record(Path("/n/new_app"), AppKind.APP) is False


def test_mock_app_registry_record_with_another_kind_updates_the_kind() -> None:
    r = MockAppRegistry()
    r.record(Path("/n/new_app"), AppKind.APP)
    assert r.record(Path("/n/new_app"), AppKind.STACK) is True
    (entry,) = [e for e in r.entries() if e.path == Path("/n/new_app")]
    assert entry.kind is AppKind.STACK
    assert len([e for e in r.entries() if e.path == Path("/n/new_app")]) == 1


def test_mock_app_registry_entries_are_sorted_by_name_then_path() -> None:
    r = MockAppRegistry()
    r.record(Path("/z/aaa_first"), AppKind.APP)
    r.record(Path("/b/aaa_first"), AppKind.APP)
    entries = r.entries()
    keys = [(e.name, str(e.path)) for e in entries]
    assert keys == sorted(keys)
    assert all(e.name == e.path.name for e in entries)


def test_mock_app_registry_entry_carries_the_tmux_session_and_running_state() -> None:
    tmux = MockTmux()
    r = MockAppRegistry(tmux)
    root = Path("/n/live_app")
    r.record(root, AppKind.APP)
    session = tmux.session_name(root)
    tmux.running_names = {session}
    (entry,) = [e for e in r.entries() if e.path == root]
    assert entry.tmux_session == session
    assert entry.running is True


def test_mock_app_registry_forget_removes_only_the_entry() -> None:
    r = MockAppRegistry()
    r.record(Path("/n/gone_app"), AppKind.APP)
    r.forget(Path("/n/gone_app"))
    assert Path("/n/gone_app") not in [e.path for e in r.entries()]


def test_mock_app_registry_forget_of_unregistered_path_raises_bull_error() -> None:
    r = MockAppRegistry()
    with pytest.raises(BullError) as err:
        r.forget(Path("/never/registered"))
    assert "is not registered" in str(err.value)


def test_mock_app_registry_records_its_calls() -> None:
    r = MockAppRegistry()
    r.record(Path("/n/x"), AppKind.APP)
    r.entries()
    assert r.calls[0] == ("record", (Path("/n/x"), AppKind.APP))
    assert r.calls[1] == ("entries", ())


def test_mock_app_registry_entry_carries_the_unseen_night_line_of_its_app() -> None:
    r = MockAppRegistry()
    (entry,) = [e for e in r.entries() if e.name == "tally"]
    assert entry.night is not None
    assert entry.night.startswith("Night ")


def test_mock_app_registry_entry_without_a_night_record_has_no_night_line() -> None:
    r = MockAppRegistry()
    (entry,) = [e for e in r.entries() if e.name == "recipes"]
    assert entry.night is None


def test_mock_app_registry_newly_recorded_app_has_no_night_line() -> None:
    r = MockAppRegistry()
    r.record(Path("/n/fresh_app"), AppKind.APP)
    (entry,) = [e for e in r.entries() if e.path == Path("/n/fresh_app")]
    assert entry.night is None


def test_mock_tmux_current_session_returns_the_configured_name() -> None:
    t = MockTmux()
    t.current = "bull-x-111111"
    assert t.current_session() == "bull-x-111111"


def test_mock_tmux_current_session_is_none_outside_tmux() -> None:
    t = MockTmux()
    t.current = None
    assert t.current_session() is None


def test_mock_tmux_current_session_is_recorded() -> None:
    t = MockTmux()
    t.current_session()
    assert ("current_session", ()) in t.calls


def test_mock_tmux_send_line_records_name_and_text_in_order() -> None:
    t = MockTmux()
    t.send_line("bull-a-1", "/clear")
    t.send_line("bull-a-1", "/bull:resume")
    assert t.sent == [("bull-a-1", "/clear"), ("bull-a-1", "/bull:resume")]
    assert ("send_line", ("bull-a-1", "/clear")) in t.calls


def test_mock_tmux_send_line_raises_the_configured_error() -> None:
    t = MockTmux()
    t.send_error = BullError("couldn't type into x: boom", "")
    with pytest.raises(BullError) as err:
        t.send_line("x", "hi")
    assert "couldn't type into x" in str(err.value)
    assert t.sent == []


def test_mock_app_init_start_detached_returns_a_session_name() -> None:
    name = MockAppInit().start_detached(Path("/p/tally"), ["/bull:resume"])
    assert re.fullmatch(r"bull-tally-[0-9a-f]{6}", name)


def test_mock_app_init_start_detached_records_the_call() -> None:
    m = MockAppInit()
    m.start_detached(Path("/p"), ["a", "b"])
    assert m.calls == [("start_detached", (Path("/p"), ("a", "b")))]


def test_mock_app_init_start_detached_raises_the_configured_error() -> None:
    m = MockAppInit()
    m.start_error = BullError("bull-p-1 is already running", "")
    with pytest.raises(BullError) as err:
        m.start_detached(Path("/p"), [])
    assert "is already running" in str(err.value)
    assert m.calls == [("start_detached", (Path("/p"), ()))]
