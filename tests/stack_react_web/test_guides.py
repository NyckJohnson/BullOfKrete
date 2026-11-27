"""Tests for the react_web stack's `rules.md`, `setup.md`, `DESIGN.md` and fallback ESLint config.

Only required facts and headings are checked, never exact prose.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import bull.Modules.stack_react_web as pkg

_FOLDER = Path(pkg.__file__).parent / "react_web"

_OTHER_STACK_WORDS = ["pytest", "ruff", "xcode", "swift", "mypy"]

_DEV_DEPENDENCIES = [
    "typescript",
    "vite",
    "vitest",
    "@vitest/coverage-v8",
    "@testing-library/react",
    "jsdom",
    "eslint",
    "typescript-eslint",
    "eslint-plugin-react-hooks",
    "@playwright/test",
    "openapi-typescript",
    "openapi-fetch",
]


def _read(name: str) -> str:
    return (_FOLDER / name).read_text()


def _flat(name: str) -> str:
    return " ".join(_read(name).split())


def _headings(text: str) -> list[str]:
    return [
        m.group(1).strip().lower()
        for m in re.finditer(r"^## (.+)$", text, re.MULTILINE)
    ]


def _agents() -> list[str]:
    data = tomllib.loads((_FOLDER / "stack.toml").read_text())
    return list(data["stack"]["agents"])


# --- rules.md -----------------------------------------------------------------------------


def test_rules_has_common_outline_and_one_section_per_agent() -> None:
    headings = _headings(_read("rules.md"))
    assert "common" in headings
    assert "outline" in headings
    for agent in _agents():
        assert agent in headings


@pytest.mark.parametrize(
    "needle",
    [
        "Contracts/index.ts",
        "mocks/index.ts",
        "Modules/<module>/Views/",
        "view-model",
        "src/wiring.ts",
        "VITE_BULL_MOCKS=1",
        "openapi-fetch",
        "fetch",
        "Contracts/<interface stem>.openapi.ts",
        "npm run gen:api",
        "Vitest",
        "React Testing Library",
        "role",
        "label",
        "Playwright",
        "vite preview",
        "tests/journey",
        "chromium",
        "strict",
        "any",
        "@ts-ignore",
        "vite.config.ts",
        "/api",
        "BULL_API_URL",
        "tsconfig.json",
        "strict: true",
        "format",
        "lint",
    ],
)
def test_rules_state_the_required_fact(needle: str) -> None:
    assert needle in _read("rules.md")


def test_rules_say_contracts_have_no_implementation() -> None:
    text = _flat("rules.md").lower()
    assert "interface" in text
    assert "implementation" in text


def test_rules_say_function_types_are_declared_explicitly() -> None:
    text = _flat("rules.md").lower()
    assert "arrow" in text
    assert "declared type" in text or "declare" in text


def test_rules_say_wiring_is_the_only_file_importing_implementations() -> None:
    text = _flat("rules.md").lower()
    assert "only file" in text
    assert "implementation" in text


def test_rules_do_not_mark_declaration_only_contracts_coverage_exempt() -> None:
    for line in _read("rules.md").splitlines():
        assert not (
            "coverage-exempt-file" in line and "declarations only" in line.lower()
        )


def test_rules_forbid_hand_written_fetch() -> None:
    text = _flat("rules.md").lower()
    assert "hand-written" in text


@pytest.mark.parametrize("word", _OTHER_STACK_WORDS)
def test_rules_contain_no_other_stack_words(word: str) -> None:
    assert word not in _read("rules.md").lower()


def test_rules_do_not_mention_uv() -> None:
    assert not re.search(r"\buv\b", _read("rules.md").lower())


def test_rules_contain_no_absolute_paths() -> None:
    assert "/Users/" not in _read("rules.md")


# --- setup.md -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "needle",
    ["Node", "npm", "npm create vite", "react-ts", "gen:api"],
)
def test_setup_states_the_required_step(needle: str) -> None:
    assert needle in _read("setup.md")


@pytest.mark.parametrize("dependency", _DEV_DEPENDENCIES)
def test_setup_names_every_dev_dependency_gates_requires(dependency: str) -> None:
    assert dependency in _read("setup.md")


def test_setup_installs_playwright_chromium() -> None:
    assert "npx playwright install chromium" in _read("setup.md")


def test_setup_names_the_remaining_tools() -> None:
    text = _read("setup.md")
    assert "Playwright" in text
    assert "React Testing Library" in text or "@testing-library/react" in text


def test_setup_ends_with_a_for_a_feature_section() -> None:
    headings = _headings(_read("setup.md"))
    assert headings
    assert headings[-1] == "for a feature"


def test_setup_for_a_feature_section_comes_after_the_steps() -> None:
    text = _read("setup.md")
    marker = re.search(r"^## For a feature\s*$", text, re.MULTILINE)
    assert marker is not None
    before = text[: marker.start()]
    assert "npm create vite" in before
    assert "gen:api" in before


@pytest.mark.parametrize("word", _OTHER_STACK_WORDS)
def test_setup_contains_no_other_stack_words(word: str) -> None:
    assert word not in _read("setup.md").lower()


def test_setup_does_not_mention_uv() -> None:
    assert not re.search(r"\buv\b", _read("setup.md").lower())


# --- DESIGN.md ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "needle",
    [
        "React",
        "TypeScript",
        "Vite",
        "Vitest",
        "ESLint",
        "Playwright",
        "openapi",
        "Node",
    ],
)
def test_design_states_the_required_fact(needle: str) -> None:
    assert needle in _read("DESIGN.md")


def test_design_says_node_is_for_development_not_for_running() -> None:
    text = _flat("DESIGN.md").lower()
    assert "node" in text
    assert "built files" in text or "built output" in text or "ship" in text


def test_design_explains_the_openapi_consumer_check() -> None:
    text = _flat("DESIGN.md").lower()
    assert "consumer" in text or "consume" in text
    assert "openapi-typescript" in text or "generated types" in text


@pytest.mark.parametrize("word", _OTHER_STACK_WORDS)
def test_design_contains_no_other_stack_words(word: str) -> None:
    assert word not in _read("DESIGN.md").lower()


def test_design_does_not_mention_uv() -> None:
    assert not re.search(r"\buv\b", _read("DESIGN.md").lower())


# --- lint/eslint.config.js ----------------------------------------------------------------


def test_fallback_eslint_config_exists() -> None:
    assert (_FOLDER / "lint" / "eslint.config.js").is_file()


def test_fallback_eslint_config_is_a_flat_config_with_a_default_export() -> None:
    text = (_FOLDER / "lint" / "eslint.config.js").read_text()
    assert re.search(r"export\s+default|module\.exports\s*=", text)


def test_fallback_eslint_config_uses_typescript_eslint_and_react_hooks() -> None:
    text = (_FOLDER / "lint" / "eslint.config.js").read_text()
    assert "typescript-eslint" in text
    assert "react-hooks" in text


def test_fallback_eslint_config_resolves_packages_from_the_apps_working_directory() -> (
    None
):
    text = (_FOLDER / "lint" / "eslint.config.js").read_text()
    assert "createRequire" in text
    assert "process.cwd()" in text
