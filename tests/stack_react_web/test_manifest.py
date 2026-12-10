"""Tests for the `react_web` stack's `stack.toml`, loaded through the stacks module's contract."""

from __future__ import annotations

from pathlib import Path

import pytest

import bull.Modules.stack_react_web as pkg
from bull.Modules.stacks.Contracts import Maturity, Stack, StackKind
from bull.Modules.stacks.registry import LiveStackRegistry

_ROOT = Path(pkg.__file__).parent


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    registry = LiveStackRegistry([], tmp_path_factory.mktemp("userdata"))
    return registry.load_path(_ROOT / "react_web")


def test_manifest_has_expected_identity(stack: Stack) -> None:
    m = stack.manifest
    assert m.name == "react_web"
    assert m.title == "React web frontend"
    assert m.language == "typescript"
    assert m.kind is StackKind.APP
    assert m.maturity is Maturity.EXPERIMENTAL
    assert stack.home == _ROOT / "react_web"


def test_manifest_globs_comment_scaffold_and_gitignore(stack: Stack) -> None:
    m = stack.manifest
    assert m.source_glob == "*.ts*"
    assert m.test_glob == ("*.test.ts", "*.test.tsx", "*.spec.ts")
    assert m.comment == "//"
    assert m.scaffold == ("src", "tests")
    assert m.gitignore == (
        "node_modules/",
        "dist/",
        "test-results/",
        "playwright-report/",
    )


def test_manifest_lists_the_stack_agents(stack: Stack) -> None:
    assert set(stack.manifest.agents) == {
        "skeleton-builder",
        "screen-builder",
        "test-writer",
        "code-writer",
        "reviewer",
        "coverage-analyst",
        "journey-test-writer",
    }


def test_manifest_requires_node_and_npm_with_hints_to_nodejs(stack: Stack) -> None:
    reqs = {r.tool: r.hint for r in stack.manifest.requires}
    assert set(reqs) == {"node", "npm"}
    assert all("nodejs.org" in hint for hint in reqs.values())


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
def test_every_gate_step_runs_gates_py(stack: Stack, field: str, step: str) -> None:
    argv = getattr(stack.manifest.gates, field)
    assert argv is not None
    assert tuple(argv[:3]) == ("{python}", "{stack_dir}/gates.py", step)


def test_prepare_step_runs_gates_py_prepare(stack: Stack) -> None:
    argv = stack.manifest.gates.prepare
    assert argv is not None
    assert tuple(argv[:3]) == ("{python}", "{stack_dir}/gates.py", "prepare")


def test_dev_command_is_declared(stack: Stack) -> None:
    assert "dev" in stack.manifest.commands
    assert stack.manifest.commands["dev"]


def test_interface_formats_are_openapi_only(stack: Stack) -> None:
    assert stack.manifest.interface_formats == ("openapi",)


def test_there_is_no_run_section(stack: Stack) -> None:
    assert stack.manifest.run is None


def test_source_and_test_dir_settings_default_to_src_and_tests(stack: Stack) -> None:
    keys = {s.key for s in stack.manifest.settings.schema}
    assert {"source_dir", "test_dir"} <= keys
    assert stack.manifest.settings.values["source_dir"] == "src"
    assert stack.manifest.settings.values["test_dir"] == "tests"


def test_coverage_exclude_default_leaves_out_only_mocks(stack: Stack) -> None:
    assert stack.manifest.settings.values["coverage.exclude"] == ("*/mocks/*",)


def test_readers_define_every_required_function_and_interface_check(
    stack: Stack,
) -> None:
    for fn in ("contract_declarations", "test_results", "uncovered", "check"):
        assert callable(getattr(stack.readers, fn))
    assert stack.optional.interface_check is not None


def test_manifest_tweak_glob_names_view_and_css_look_files(stack: Stack) -> None:
    assert stack.manifest.tweak_glob == (
        "Modules/*/Views/**/*.tsx",
        "Modules/*/Views/**/*.css",
        "**/*.css",
    )
