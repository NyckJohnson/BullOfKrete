"""Tests for the appinit contract types."""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path

import pytest

from bull.Modules.appinit.Contracts import (
    AppEntry,
    AppInit,
    AppKind,
    AppRegistry,
    Doctor,
    DoctorReport,
    InitResult,
    Tmux,
)
from bull.Modules.stacks.Contracts import CheckItem

_OK = CheckItem(True, "thing", "")
_BAD = CheckItem(False, "thing", "install it")


def test_init_result_holds_root_and_flags() -> None:
    r = InitResult(Path("/x"), created=True, relinked=False, adopting=True)
    assert (r.root, r.created, r.relinked, r.adopting) == (
        Path("/x"),
        True,
        False,
        True,
    )


def test_init_result_is_frozen() -> None:
    r = InitResult(Path("/x"), True, False, False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.created = False  # type: ignore[misc]


def test_init_result_equality_is_by_value() -> None:
    assert InitResult(Path("/x"), True, False, False) == InitResult(
        Path("/x"), True, False, False
    )
    assert InitResult(Path("/x"), True, False, False) != InitResult(
        Path("/x"), False, True, False
    )


def test_doctor_report_holds_items_and_stacks() -> None:
    report = DoctorReport(items=(_OK,), stacks=(("s", (_BAD,)),))
    assert report.items == (_OK,)
    assert report.stacks == (("s", (_BAD,)),)


def test_doctor_report_is_frozen() -> None:
    report = DoctorReport((), ())
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.items = (_OK,)  # type: ignore[misc]


def test_doctor_report_ok_when_every_core_item_passes() -> None:
    assert DoctorReport((_OK, _OK), ()).ok is True


def test_doctor_report_not_ok_when_a_core_item_fails() -> None:
    assert DoctorReport((_OK, _BAD, _OK), ()).ok is False


def test_doctor_report_ok_ignores_failing_stack_items() -> None:
    report = DoctorReport((_OK,), (("go_cli", (_BAD,)),))
    assert report.ok is True


def test_doctor_report_not_ok_with_failing_core_despite_passing_stacks() -> None:
    report = DoctorReport((_BAD,), (("py", (_OK,)),))
    assert report.ok is False


def test_doctor_report_with_no_items_is_ok() -> None:
    assert DoctorReport((), ()).ok is True


def test_app_init_protocol_has_init_and_open_argv() -> None:
    assert callable(AppInit.init)
    assert callable(AppInit.open_argv)
    assert list(inspect.signature(AppInit.init).parameters) == [
        "self",
        "path",
        "adopt",
    ]
    assert inspect.signature(AppInit.init).parameters["adopt"].default is False
    assert list(inspect.signature(AppInit.open_argv).parameters) == [
        "self",
        "path",
        "extra",
        "tmux",
    ]
    assert inspect.signature(AppInit.open_argv).parameters["tmux"].default is False


def test_doctor_protocol_has_run() -> None:
    assert list(inspect.signature(Doctor.run).parameters) == ["self"]


def test_app_kind_values_are_app_and_stack() -> None:
    assert AppKind.APP.value == "app"
    assert AppKind.STACK.value == "stack"
    assert {k.value for k in AppKind} == {"app", "stack"}


def test_app_entry_holds_its_fields() -> None:
    e = AppEntry(
        "tally", Path("/x/tally"), AppKind.APP, True, "bull-tally-abc123", False
    )
    assert (e.name, e.path, e.kind, e.exists, e.tmux_session, e.running) == (
        "tally",
        Path("/x/tally"),
        AppKind.APP,
        True,
        "bull-tally-abc123",
        False,
    )


def test_app_entry_is_frozen() -> None:
    e = AppEntry("tally", Path("/x/tally"), AppKind.APP, True, "s", False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.running = True  # type: ignore[misc]


def test_app_entry_fields_are_in_the_contract_order() -> None:
    assert [f.name for f in dataclasses.fields(AppEntry)] == [
        "name",
        "path",
        "kind",
        "exists",
        "tmux_session",
        "running",
        "night",  # signature updated (feature night-run)
    ]


def test_app_entry_night_defaults_to_none() -> None:
    e = AppEntry("tally", Path("/x/tally"), AppKind.APP, True, "s", False)
    assert e.night is None


def test_app_entry_holds_an_explicit_night_line() -> None:
    e = AppEntry(
        "tally", Path("/x/tally"), AppKind.APP, True, "s", False, night="Night: ok"
    )
    assert e.night == "Night: ok"


def test_app_entry_night_is_the_last_field_with_a_none_default() -> None:
    last = dataclasses.fields(AppEntry)[-1]
    assert last.name == "night"
    assert last.default is None


def test_doctor_report_optional_defaults_to_empty() -> None:
    assert DoctorReport((_OK,), ()).optional == ()


def test_doctor_report_optional_is_the_last_field() -> None:
    assert [f.name for f in dataclasses.fields(DoctorReport)][-1] == "optional"


def test_doctor_report_holds_optional_items() -> None:
    report = DoctorReport((_OK,), (), (_BAD,))
    assert report.optional == (_BAD,)


def test_doctor_report_ok_ignores_failing_optional_items() -> None:
    assert DoctorReport((_OK,), (), (_BAD,)).ok is True


def test_doctor_report_not_ok_when_core_fails_despite_passing_optional() -> None:
    assert DoctorReport((_BAD,), (), (_OK,)).ok is False


def test_app_registry_protocol_methods() -> None:
    assert list(inspect.signature(AppRegistry.record).parameters) == [
        "self",
        "root",
        "kind",
    ]
    assert list(inspect.signature(AppRegistry.entries).parameters) == ["self"]
    assert list(inspect.signature(AppRegistry.forget).parameters) == ["self", "path"]


def test_tmux_protocol_methods() -> None:
    assert list(inspect.signature(Tmux.available).parameters) == ["self"]
    assert list(inspect.signature(Tmux.session_name).parameters) == ["self", "root"]
    assert list(inspect.signature(Tmux.running).parameters) == ["self", "name"]


def test_tmux_current_session_signature_returns_optional_str() -> None:
    sig = inspect.signature(Tmux.current_session)
    assert list(sig.parameters) == ["self"]
    assert "str" in str(sig.return_annotation)
    assert "None" in str(sig.return_annotation)


def test_tmux_send_line_signature_takes_name_and_text() -> None:
    sig = inspect.signature(Tmux.send_line)
    assert list(sig.parameters) == ["self", "name", "text"]
    assert str(sig.return_annotation) == "None"


def test_app_init_start_detached_signature_takes_path_and_extra() -> None:
    sig = inspect.signature(AppInit.start_detached)
    assert list(sig.parameters) == ["self", "path", "extra"]
    assert str(sig.return_annotation) == "str"


def test_existing_tmux_and_app_init_members_are_still_declared() -> None:
    for name in ("available", "session_name", "running"):
        assert callable(getattr(Tmux, name))
    for name in ("init", "open_argv"):
        assert callable(getattr(AppInit, name))
