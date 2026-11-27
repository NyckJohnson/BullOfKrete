"""Tests for the `python_service` stack's `stack.toml`, loaded through the stacks module's contract."""

from __future__ import annotations

from pathlib import Path

import pytest

import bull.Modules.stack_python_cli as pkg
from bull.Modules.stacks.Contracts import Maturity, Stack, StackKind
from bull.Modules.stacks.registry import LiveStackRegistry

_ROOT = Path(pkg.__file__).parent
_GATES = "{stack_dir}/../python_cli/gates.py"


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    registry = LiveStackRegistry([], tmp_path_factory.mktemp("userdata"))
    return registry.load_path(_ROOT / "python_service")


@pytest.fixture(scope="module")
def cli(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    registry = LiveStackRegistry([], tmp_path_factory.mktemp("userdata_cli"))
    return registry.load_path(_ROOT / "python_cli")


def test_manifest_has_expected_identity(stack: Stack) -> None:
    m = stack.manifest
    assert m.name == "python_service"
    assert m.title == "Python service"
    assert m.language == "python"
    assert m.kind is StackKind.SERVICE
    assert m.maturity is Maturity.EXPERIMENTAL
    assert stack.home == _ROOT / "python_service"


def test_manifest_shares_python_cli_globs_scaffold_and_gitignore(
    stack: Stack, cli: Stack
) -> None:
    a, b = stack.manifest, cli.manifest
    assert a.source_glob == b.source_glob
    assert a.test_glob == b.test_glob
    assert a.comment == b.comment
    assert a.scaffold == b.scaffold
    assert a.gitignore == b.gitignore


def test_manifest_agents_include_journey_test_writer(stack: Stack, cli: Stack) -> None:
    assert "journey-test-writer" in stack.manifest.agents
    assert set(stack.manifest.agents) == set(cli.manifest.agents)


def test_manifest_requires_uv(stack: Stack) -> None:
    assert [r.tool for r in stack.manifest.requires] == ["uv"]


@pytest.mark.parametrize(
    ("field", "step"),
    [
        ("preflight", "preflight"),
        ("setup", "setup"),
        ("build_test", "build-test"),
        ("build_test_fast", "build-test-fast"),
        ("lint", "lint"),
        ("rerun_failed", "rerun"),
        ("journeys", "journeys"),
    ],
)
def test_every_gate_step_runs_python_clis_gates_py(
    stack: Stack, cli: Stack, field: str, step: str
) -> None:
    argv = getattr(stack.manifest.gates, field)
    assert argv is not None
    assert argv[0] == "{python}"
    assert argv[1] == _GATES
    assert argv[2] == step
    # the remaining arguments are python_cli's
    assert tuple(argv[3:]) == tuple(getattr(cli.manifest.gates, field)[3:])


def test_run_section_starts_readies_and_stops_through_serve_py(stack: Stack) -> None:
    run = stack.manifest.run
    assert run is not None
    assert tuple(run.start) == ("{python}", "{stack_dir}/serve.py", "start", "{port}")
    assert tuple(run.ready) == ("{python}", "{stack_dir}/serve.py", "ready", "{port}")
    assert tuple(run.stop) == ("{python}", "{stack_dir}/serve.py", "stop", "{port}")


def test_ready_timeout_is_thirty_seconds(stack: Stack) -> None:
    assert stack.manifest.run is not None
    assert stack.manifest.run.ready_timeout == 30


def test_interface_formats_are_json_schema_and_openapi(stack: Stack) -> None:
    assert stack.manifest.interface_formats == ("json-schema", "openapi")


def test_python_clis_settings_are_present_with_the_same_defaults(
    stack: Stack, cli: Stack
) -> None:
    keys = {s.key for s in stack.manifest.settings.schema}
    assert {"source_dir", "test_dir", "package"} <= keys
    values = stack.manifest.settings.values
    for key in ("source_dir", "test_dir", "package", "coverage.exclude"):
        assert values[key] == cli.manifest.settings.values[key]


def test_coverage_exclude_default_leaves_out_mocks_and_views(stack: Stack) -> None:
    assert stack.manifest.settings.values["coverage.exclude"] == (
        "*/mocks/*",
        "*/Views/*",
    )


def test_asgi_app_setting_defaults_to_myapp_main_app(stack: Stack) -> None:
    assert "asgi_app" in {s.key for s in stack.manifest.settings.schema}
    assert stack.manifest.settings.values["asgi_app"] == "myapp.main:app"


def test_readers_define_every_required_function_and_interface_check(
    stack: Stack,
) -> None:
    for fn in ("contract_declarations", "test_results", "uncovered", "check"):
        assert callable(getattr(stack.readers, fn))
    assert stack.optional.interface_check is not None
