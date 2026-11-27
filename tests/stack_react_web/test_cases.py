"""Tests for the react_web stack's `cases.json`.

Spec gaps filled here (the fixture and cases must follow):
- The fixture app's one module is `counter`; `settings` are `source_dir = "src"`, `test_dir = "tests"`.
- `interface-drift` writes two parts into `.bull/parts/`: the consumer on `react_web`, the provider on
  `python_service`. The interface is `openapi`, listed with `Provider:` and `Consumers:`.
- `failing-test`, `build-warning` and `lint` name an `output`; `uncovered` names the `coverage` gate.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import bull.Modules.stack_react_web as pkg
from bull.Modules.stacks.Contracts import Stack
from bull.Modules.stacks.registry import LiveStackRegistry
from bull.Modules.stacktest.Contracts import Case
from bull.Modules.stacktest.runner import LiveStackTester

_FOLDER = Path(pkg.__file__).parent / "react_web"
_CASES = _FOLDER / "cases.json"
_BULL = (sys.executable, "-m", "bull")

# journeys and [interfaces] are set; no [run]; no detect.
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
    return json.dumps(case.change)


def test_cases_json_declares_format_1(raw: dict[str, object]) -> None:
    assert raw["format"] == 1


def test_layout_maps_the_app_folder_to_the_root(raw: dict[str, object]) -> None:
    assert raw["layout"] == {"app/": "."}


def test_settings_name_the_source_and_test_folders(raw: dict[str, object]) -> None:
    settings = raw["settings"]
    assert isinstance(settings, dict)
    assert settings["source_dir"] == "src"
    assert settings["test_dir"] == "tests"


def test_cases_cover_every_required_id(cases: list[Case]) -> None:
    assert _REQUIRED_IDS <= {c.id for c in cases}


@pytest.mark.parametrize("case_id", ["run-lifecycle", "adopt-mode"])
def test_cases_omit_ids_the_stack_does_not_need(
    cases: list[Case], case_id: str
) -> None:
    assert case_id not in {c.id for c in cases}


def test_case_ids_are_unique(cases: list[Case]) -> None:
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids))


def test_every_case_runs_a_bull_command(cases: list[Case]) -> None:
    assert all(c.run for c in cases)


def test_failing_test_case_reruns_failed_and_expects_one_test(
    cases: list[Case],
) -> None:
    case = _case(cases, "failing-test")
    assert case.expect["verdict"] == "fail"
    assert case.expect["gate"] == "tests"
    assert case.expect.get("output")
    assert case.then is not None
    assert case.then.run[:2] == ("gates", "--failed")
    assert case.then.expect["verdict"] == "fail"
    assert case.then.expect["ran"] == 1


def test_clean_case_expects_a_recorded_pass(cases: list[Case]) -> None:
    case = _case(cases, "clean")
    assert case.run[:2] == ("gates", "counter")
    assert case.expect["verdict"] == "pass"
    assert case.expect["recorded"] is True


def test_fast_case_expects_an_unrecorded_pass(cases: list[Case]) -> None:
    case = _case(cases, "fast")
    assert "--fast" in case.run
    assert case.expect["verdict"] == "pass"
    assert case.expect["recorded"] is False


@pytest.mark.parametrize(
    "case_id",
    [
        "no-tests",
        "failing-test",
        "build-warning",
        "lint",
        "contract-change",
        "uncovered",
        "setup-broken",
        "journey-failing",
        "interface-drift",
    ],
)
def test_failing_cases_expect_a_fail_verdict(cases: list[Case], case_id: str) -> None:
    assert _case(cases, case_id).expect["verdict"] == "fail"


@pytest.mark.parametrize("case_id", ["clean", "fast", "exemption", "journey"])
def test_passing_cases_expect_a_pass_verdict(cases: list[Case], case_id: str) -> None:
    assert _case(cases, case_id).expect["verdict"] == "pass"


def test_build_warning_case_expects_a_tsc_label(cases: list[Case]) -> None:
    output = str(_case(cases, "build-warning").expect["output"])
    assert output.startswith("tsc ")
    assert ":" in output.removeprefix("tsc ")


def test_lint_case_expects_a_lint_label(cases: list[Case]) -> None:
    case = _case(cases, "lint")
    output = str(case.expect["output"])
    assert output.startswith("lint ")
    assert ":" in output.removeprefix("lint ")
    assert case.expect.get("gate") == "lint"


def test_contract_change_case_expects_the_api_gate(cases: list[Case]) -> None:
    case = _case(cases, "contract-change")
    assert case.expect["gate"] == "api"
    assert "Contracts/index.ts" in _changed_text(case)


def test_uncovered_case_expects_the_coverage_gate(cases: list[Case]) -> None:
    assert _case(cases, "uncovered").expect["gate"] == "coverage"


def test_exemption_case_passes_recorded(cases: list[Case]) -> None:
    case = _case(cases, "exemption")
    assert case.expect["recorded"] is True
    assert "coverage-exempt" in _changed_text(case)


def test_setup_broken_case_expects_the_setup_gate(cases: list[Case]) -> None:
    assert _case(cases, "setup-broken").expect["gate"] == "setup"


def test_no_tests_case_expects_the_tests_gate(cases: list[Case]) -> None:
    assert _case(cases, "no-tests").expect["gate"] == "tests"


def test_journey_case_runs_the_journeys(cases: list[Case]) -> None:
    assert "--journeys" in _case(cases, "journey").run


def test_journey_failing_case_names_the_journeys_gate(cases: list[Case]) -> None:
    case = _case(cases, "journey-failing")
    assert case.expect.get("gate") == "journeys"
    assert "--journeys" in case.run


def test_interface_drift_case_fails_the_interface_gate(cases: list[Case]) -> None:
    expect = _case(cases, "interface-drift").expect
    assert expect["verdict"] == "fail"
    assert expect["gate"] == "interface"
    assert expect.get("output")


def test_interface_drift_uses_an_openapi_interface(cases: list[Case]) -> None:
    text = _changed_text(_case(cases, "interface-drift"))
    assert "openapi" in text
    assert "Provider:" in text
    assert "Consumers:" in text


def _parts(case: Case) -> dict[str, str]:
    changes: dict[str, object] = {}
    for key in ("add", "replace"):
        section = case.change.get(key)
        if isinstance(section, dict):
            changes.update(section)
    return {
        path: str(text)
        for path, text in changes.items()
        if path.startswith(".bull/parts/") and path.endswith(".toml")
    }


def test_interface_drift_provider_part_is_on_the_python_service_stack(
    cases: list[Case],
) -> None:
    parts = _parts(_case(cases, "interface-drift"))
    assert any('stack = "python_service"' in t for t in parts.values())


def test_interface_drift_consumer_part_is_on_the_react_web_stack(
    cases: list[Case],
) -> None:
    parts = _parts(_case(cases, "interface-drift"))
    assert any('stack = "react_web"' in t for t in parts.values())
    assert len(parts) == 2
