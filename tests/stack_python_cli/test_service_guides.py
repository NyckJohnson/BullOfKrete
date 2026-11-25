"""Tests for the python_service stack's `rules.md`, `setup.md` and `DESIGN.md`.

Only required facts and headings are checked, never exact prose.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

import bull.Modules.stack_python_cli as pkg
from bull.Modules.stacks import docs
from bull.Modules.stacks.Contracts import Stack, StackError
from bull.Modules.stacks.registry import LiveStackRegistry

_FOLDER = Path(pkg.__file__).parent / "python_service"

_BANNED = ["shellcheck", "ios-pipeline", "xcode", "swift"]


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    return LiveStackRegistry([], tmp_path_factory.mktemp("userdata")).load_path(_FOLDER)


def _headings(text: str) -> list[str]:
    return [
        m.group(1).strip().lower()
        for m in re.finditer(r"^## (.+)$", text, re.MULTILINE)
    ]


def _section(text: str, heading: str) -> str:
    parts = re.split(r"^## .+$", text, flags=re.MULTILINE)
    names = [n.lower() for n in re.findall(r"^## (.+?)\s*$", text, flags=re.MULTILINE)]
    return parts[names.index(heading.lower()) + 1]


def _toml_blocks(text: str) -> list[str]:
    return re.findall(r"```toml\n(.*?)```", text, flags=re.DOTALL)


def _pyproject() -> dict[str, Any]:
    for block in _toml_blocks((_FOLDER / "setup.md").read_text()):
        if "[project]" in block:
            return tomllib.loads(block.replace("<package>", "myapp"))
    raise AssertionError("setup.md has no pyproject.toml template")


# --- rules.md -----------------------------------------------------------------------------


def test_rules_has_common_outline_and_one_section_per_agent(stack: Stack) -> None:
    headings = _headings((_FOLDER / "rules.md").read_text())
    assert "common" in headings
    assert "outline" in headings
    for agent in stack.manifest.agents:
        assert agent in headings


def test_rules_for_each_agent_include_common_and_that_section(stack: Stack) -> None:
    for agent in stack.manifest.agents:
        headings = _headings(docs.rules(stack, agent))
        assert "common" in headings
        assert agent in headings


def test_rules_for_outline_is_only_the_outline_section(stack: Stack) -> None:
    assert _headings(docs.rules(stack, "outline")) == ["outline"]


def test_rules_for_surveyor_is_an_error(stack: Stack) -> None:
    with pytest.raises(StackError):
        docs.rules(stack, "surveyor")


@pytest.mark.parametrize(
    "needle",
    [
        "APIRouter",
        "Modules/<module>/routes.py",
        "tags=",
        "pydantic",
        "Contracts",
        "Depends",
        "main.py",
        "TestClient",
        "uvicorn",
        "tests/journey/conftest.py",
        "httpx",
        "127.0.0.1",
        "free port",
    ],
)
def test_rules_state_the_service_rule(needle: str) -> None:
    assert needle in (_FOLDER / "rules.md").read_text()


def test_rules_say_the_interface_type_may_be_a_plain_base_model() -> None:
    text = " ".join((_FOLDER / "rules.md").read_text().split())
    assert "BaseModel" in text
    assert "title" in text
    assert "json-schema" in text
    assert "@dataclass" in text
    lowered = text.lower()
    assert any(w in lowered for w in ("never", "not ", "no ", "forbid", "don't"))
    assert "plain" in lowered


def test_rules_say_handlers_are_thin_and_call_the_protocol() -> None:
    text = (_FOLDER / "rules.md").read_text().lower()
    assert "thin" in text
    assert "protocol" in text


@pytest.mark.parametrize(
    "needle",
    [
        "Modules/<module>/Contracts/__init__.py",
        "mocks/__init__.py",
        "NotImplementedError",
        "tests/journey/",
        "# coverage-exempt",
        "from __future__ import annotations",
        "mypy --strict",
        "pytest",
        "bull gates",
    ],
)
def test_rules_carry_over_the_python_cli_rule(needle: str) -> None:
    assert needle in (_FOLDER / "rules.md").read_text()


@pytest.mark.parametrize("word", _BANNED)
def test_rules_contain_no_other_stack_words(word: str) -> None:
    assert word not in (_FOLDER / "rules.md").read_text().lower()


def test_rules_contain_no_absolute_paths() -> None:
    assert "/Users/" not in (_FOLDER / "rules.md").read_text()


# --- setup.md -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "needle",
    [
        "uv",
        "pyproject.toml",
        "pytest-cov",
        "hatchling",
        "bull config set package",
        "uv sync",
        "bull stack check",
        "main.py",
        "conftest.py",
        "FastAPI",
    ],
)
def test_setup_states_the_required_step(needle: str) -> None:
    assert needle in (_FOLDER / "setup.md").read_text()


def test_setup_pyproject_template_adds_fastapi_and_uvicorn_as_dependencies() -> None:
    deps = " ".join(_pyproject()["project"]["dependencies"]).lower()
    assert "fastapi" in deps
    assert "uvicorn" in deps


def test_setup_pyproject_template_has_httpx_as_a_dev_dependency() -> None:
    dev = " ".join(_pyproject()["dependency-groups"]["dev"]).lower()
    assert "httpx" in dev
    assert "pytest" in dev
    assert "httpx" not in " ".join(_pyproject()["project"]["dependencies"]).lower()


def test_setup_pyproject_template_keeps_the_python_cli_settings() -> None:
    cfg = _pyproject()
    assert cfg["project"]["requires-python"] == ">=3.11"
    assert cfg["build-system"]["build-backend"] == "hatchling.build"
    assert cfg["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
    assert cfg["tool"]["mypy"]["strict"] is True
    assert cfg["tool"]["mypy"]["mypy_path"] == "src"


def test_setup_has_a_main_py_template_with_a_fastapi_app() -> None:
    blocks = [
        b
        for b in re.findall(
            r"```python\n(.*?)```", (_FOLDER / "setup.md").read_text(), re.DOTALL
        )
        if "FastAPI" in b
    ]
    assert blocks
    assert any(re.search(r"\bapp\s*(:\s*\w+\s*)?=\s*.*FastAPI\(", b) for b in blocks)


def test_setup_has_a_journey_conftest_template_with_uvicorn_and_127() -> None:
    text = (_FOLDER / "setup.md").read_text()
    blocks = [
        b for b in re.findall(r"```python\n(.*?)```", text, re.DOTALL) if "uvicorn" in b
    ]
    assert blocks
    joined = "\n".join(blocks)
    assert "127.0.0.1" in joined
    assert "pytest.fixture" in joined


def test_setup_has_a_feature_section_mentioning_uv_add(stack: Stack) -> None:
    assert "uv add" in docs.setup_guide(stack, "For a feature")


def test_setup_has_no_adoption_or_final_switch_section(stack: Stack) -> None:
    headings = _headings((_FOLDER / "setup.md").read_text())
    assert "for an adoption" not in headings
    assert "final switch" not in headings
    for section in ("For an adoption", "Final switch"):
        with pytest.raises(StackError):
            docs.setup_guide(stack, section)


@pytest.mark.parametrize("word", _BANNED)
def test_setup_contains_no_other_stack_words(word: str) -> None:
    assert word not in (_FOLDER / "setup.md").read_text().lower()


def test_setup_contains_no_absolute_paths() -> None:
    assert "/Users/" not in (_FOLDER / "setup.md").read_text()


# --- DESIGN.md ----------------------------------------------------------------------------


def test_design_is_not_the_placeholder() -> None:
    text = (_FOLDER / "DESIGN.md").read_text()
    assert "placeholder" not in text.lower()
    assert text.startswith("# ")
    assert len(_headings(text)) >= 3


def test_design_title_names_the_stack() -> None:
    first = (_FOLDER / "DESIGN.md").read_text().splitlines()[0].lower()
    assert "python" in first
    assert "service" in first


@pytest.mark.parametrize(
    "needle",
    ["python_cli", "gates.py", "FastAPI", "openapi", "uvicorn", "json-schema", "$ref"],
)
def test_design_covers_the_decision(needle: str) -> None:
    assert needle in (_FOLDER / "DESIGN.md").read_text()


@pytest.mark.parametrize("word", _BANNED + ["detect", "adoption"])
def test_design_has_no_other_stack_or_adoption_words(word: str) -> None:
    assert word not in (_FOLDER / "DESIGN.md").read_text().lower()


@pytest.mark.parametrize("name", ["rules.md", "setup.md"])
def test_guides_do_not_mention_adoption_or_detect(name: str) -> None:
    text = (_FOLDER / name).read_text().lower()
    assert "adoption" not in text
    assert "detect" not in text
