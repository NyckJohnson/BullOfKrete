"""Tests for the python_service stack's `cases.json`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import bull.Modules.stack_python_cli as pkg
from bull.Modules.stacks.Contracts import Stack
from bull.Modules.stacks.registry import LiveStackRegistry
from bull.Modules.stacktest.Contracts import Case
from bull.Modules.stacktest.runner import LiveStackTester

_FOLDER = Path(pkg.__file__).parent / "python_service"
_CASES = _FOLDER / "cases.json"
_BULL = (sys.executable, "-m", "bull")

# journeys, [run] and [interfaces] are set; no detect.
_REQUIRED_IDS = {
    "clean",
    "fast",
    "no-tests",
    "failing-test",
    "build-warning",
    "lint",
    "contract-change",
    "uncovered",
    "exemption",
    "setup-broken",
    "journey",
    "journey-failing",
    "run-lifecycle",
    "interface-drift",
}


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    return LiveStackRegistry([], tmp_path_factory.mktemp("userdata")).load_path(_FOLDER)


@pytest.fixture(scope="module")
def cases(stack: Stack) -> list[Case]:
    return LiveStackTester(_BULL).load_cases(stack)


@pytest.fixture(scope="module")
def raw() -> dict[str, object]:
    data = json.loads(_CASES.read_text())
    assert isinstance(data, dict)
    return data


def _case(cases: list[Case], case_id: str) -> Case:
    return next(c for c in cases if c.id == case_id)


def _changed_text(case: Case) -> str:
    """Every path and text the case's `change` writes, as one string."""
    return json.dumps(case.change)


def test_cases_json_declares_format_1(raw: dict[str, object]) -> None:
    assert raw["format"] == 1


def test_layout_maps_the_app_folder_to_the_root(raw: dict[str, object]) -> None:
    assert raw["layout"] == {"app/": "."}


def test_settings_name_the_package_and_the_asgi_app(raw: dict[str, object]) -> None:
    settings = raw["settings"]
    assert isinstance(settings, dict)
    package = settings["package"]
    assert settings["source_dir"] == f"src/{package}"
    assert settings["test_dir"] == "tests"
    assert settings["asgi_app"] == f"{package}.main:app"


def test_cases_cover_every_required_id(cases: list[Case]) -> None:
    assert _REQUIRED_IDS <= {c.id for c in cases}


def test_cases_omit_the_adopt_mode_id(cases: list[Case]) -> None:
    assert "adopt-mode" not in {c.id for c in cases}


def test_case_ids_are_unique(cases: list[Case]) -> None:
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids))


def test_failing_test_case_has_a_then_step_rerunning_failed(cases: list[Case]) -> None:
    case = _case(cases, "failing-test")
    assert case.then is not None
    assert case.then.run[:2] == ("gates", "--failed")
    assert case.then.expect["verdict"] == "fail"


def test_clean_case_expects_a_recorded_pass(cases: list[Case]) -> None:
    case = _case(cases, "clean")
    assert case.expect["verdict"] == "pass"
    assert case.expect["recorded"] is True


def test_fast_case_expects_an_unrecorded_pass(cases: list[Case]) -> None:
    case = _case(cases, "fast")
    assert case.expect["verdict"] == "pass"
    assert case.expect["recorded"] is False


@pytest.mark.parametrize(
    "case_id",
    [
        "no-tests",
        "failing-test",
        "build-warning",
        "lint",
        "uncovered",
        "setup-broken",
        "journey-failing",
        "interface-drift",
    ],
)
def test_failing_cases_expect_a_fail_verdict(cases: list[Case], case_id: str) -> None:
    assert _case(cases, case_id).expect["verdict"] == "fail"


@pytest.mark.parametrize(
    "case_id", ["clean", "fast", "exemption", "journey", "run-lifecycle"]
)
def test_passing_cases_expect_a_pass_verdict(cases: list[Case], case_id: str) -> None:
    assert _case(cases, case_id).expect["verdict"] == "pass"


def test_build_warning_case_expects_a_mypy_label(cases: list[Case]) -> None:
    assert "mypy" in str(_case(cases, "build-warning").expect["output"])


def test_journey_failing_case_names_the_journeys_gate(cases: list[Case]) -> None:
    case = _case(cases, "journey-failing")
    assert case.expect.get("gate") == "journeys"
    assert "--journeys" in case.run


def test_journey_case_runs_the_journeys(cases: list[Case]) -> None:
    assert "--journeys" in _case(cases, "journey").run


def test_run_lifecycle_runs_the_journeys_with_a_second_part(
    cases: list[Case],
) -> None:
    case = _case(cases, "run-lifecycle")
    assert "--journeys" in case.run
    assert ".bull/parts/" in _changed_text(case)


def test_interface_drift_case_fails_the_interface_gate(cases: list[Case]) -> None:
    expect = _case(cases, "interface-drift").expect
    assert expect["verdict"] == "fail"
    assert expect["gate"] == "interface"
    assert expect.get("output")


def test_interface_drift_uses_a_json_schema_interface(cases: list[Case]) -> None:
    text = _changed_text(_case(cases, "interface-drift"))
    assert "json-schema" in text


def test_interface_drift_consumer_part_is_on_the_fixture_stack(
    cases: list[Case],
) -> None:
    case = _case(cases, "interface-drift")
    added = case.change.get("add")
    assert isinstance(added, dict)
    parts = {
        path: text
        for path, text in added.items()
        if path.startswith(".bull/parts/") and path.endswith(".toml")
    }
    assert any('stack = "fixture"' in str(text) for text in parts.values())
    assert "Consumers:" in _changed_text(case)


def test_every_case_runs_a_bull_command(cases: list[Case]) -> None:
    assert all(c.run for c in cases)
