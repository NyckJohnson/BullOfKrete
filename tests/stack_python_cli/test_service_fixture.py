"""Tests for the python_service stack's sample app (`fixture/app/`) and the end-to-end self-test."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import bull.Modules.stack_python_cli as pkg
from bull.Modules.memo.Contracts import SideRef
from bull.Modules.memo.parser import LiveMemoReader
from bull.Modules.stacks.Contracts import Stack
from bull.Modules.stacks.registry import LiveStackRegistry
from bull.Modules.stacktest.Contracts import CaseVerdict
from bull.Modules.stacktest.runner import LiveStackTester
from bull.Modules.stacktest.static import static

_FOLDER = Path(pkg.__file__).parent / "python_service"
_APP = _FOLDER / "fixture" / "app"
_BULL = (sys.executable, "-m", "bull")

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")


def _package_dir() -> Path:
    """The one package folder under the fixture's `src/`."""
    folders = [
        p
        for p in (_APP / "src").iterdir()
        if p.is_dir() and (p / "__init__.py").is_file()
    ]
    assert len(folders) == 1, folders
    return folders[0]


def _module() -> Path:
    return _package_dir() / "Modules" / "counter"


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text())


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    return LiveStackRegistry([], tmp_path_factory.mktemp("userdata")).load_path(_FOLDER)


@pytest.mark.parametrize(
    "relative",
    [
        "docs/outline.md",
        "pyproject.toml",
        "interfaces/count.json",
        "docs/api/counter.md",
        "tests/counter",
        "tests/journey/conftest.py",
    ],
)
def test_fixture_app_has_the_file(relative: str) -> None:
    assert (_APP / relative).exists(), relative


@pytest.mark.parametrize(
    "relative",
    [
        "__init__.py",
        "main.py",
        "Modules/counter/Contracts/__init__.py",
        "Modules/counter/routes.py",
        "Modules/counter/counter.py",
    ],
)
def test_fixture_package_has_the_file(relative: str) -> None:
    assert (_package_dir() / relative).is_file(), relative


def test_counter_has_unit_tests_and_a_journey_test() -> None:
    assert list((_APP / "tests" / "counter").glob("test_*.py"))
    assert list((_APP / "tests" / "journey").glob("test_*.py"))


def test_pyproject_depends_on_fastapi_and_uvicorn_with_httpx_for_dev() -> None:
    data = tomllib.loads((_APP / "pyproject.toml").read_text())
    deps = " ".join(data["project"]["dependencies"])
    assert "fastapi" in deps
    assert "uvicorn" in deps
    dev = " ".join(data["dependency-groups"]["dev"])
    assert "httpx" in dev
    assert "pytest" in dev


def test_pyproject_names_the_fixture_package() -> None:
    text = (_APP / "pyproject.toml").read_text()
    assert _package_dir().name in text


def test_outline_parses_without_problems() -> None:
    reader = LiveMemoReader()
    memo = reader.parse((_APP / "docs" / "outline.md").read_text())
    assert memo.parse_problems == ()
    assert reader.problems(memo, ["app"], 8) == []


def test_outline_has_the_counter_module_and_build_order() -> None:
    memo = LiveMemoReader().parse((_APP / "docs" / "outline.md").read_text())
    assert [m.name for m in memo.modules] == ["counter"]
    assert [b.name for b in memo.build_order] == ["counter"]


def test_outline_has_one_journey() -> None:
    memo = LiveMemoReader().parse((_APP / "docs" / "outline.md").read_text())
    assert len(memo.journeys) == 1


def test_outline_declares_the_count_interface_provided_by_counter() -> None:
    memo = LiveMemoReader().parse((_APP / "docs" / "outline.md").read_text())
    (interface,) = memo.interfaces
    assert interface.name == "Count"
    assert interface.file == "interfaces/count.json"
    assert interface.format == "json-schema"
    assert interface.provider == SideRef("app", "counter")
    assert interface.consumers == ()


def test_count_schema_has_title_and_required_integer_value() -> None:
    schema = json.loads((_APP / "interfaces" / "count.json").read_text())
    assert schema["title"] == "Count"
    assert schema["properties"]["value"]["type"] == "integer"
    assert schema["required"] == ["value"]


def test_contract_declares_pydantic_models_and_the_counter_protocol() -> None:
    tree = _tree(_module() / "Contracts" / "__init__.py")
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    models = [
        name
        for name, node in classes.items()
        if any(ast.unparse(b).endswith("BaseModel") for b in node.bases)
    ]
    assert "Count" in models
    protocols = [
        name
        for name, node in classes.items()
        if any(ast.unparse(b).endswith("Protocol") for b in node.bases)
    ]
    assert protocols
    methods = {
        n.name
        for name in protocols
        for n in classes[name].body
        if isinstance(n, ast.FunctionDef)
    }
    assert {"value", "increment"} <= methods


def test_count_model_has_one_integer_value_field() -> None:
    tree = _tree(_module() / "Contracts" / "__init__.py")
    (count,) = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Count"
    ]
    fields = [
        (n.target.id, ast.unparse(n.annotation))
        for n in count.body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    ]
    assert fields == [("value", "int")]


def test_count_is_a_plain_base_model_without_a_dataclass_decorator() -> None:
    tree = _tree(_module() / "Contracts" / "__init__.py")
    (count,) = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Count"
    ]
    assert [ast.unparse(b) for b in count.bases if "BaseModel" in ast.unparse(b)]
    assert count.decorator_list == []


def test_pyproject_lists_pydantic_in_dependencies() -> None:
    data = tomllib.loads((_APP / "pyproject.toml").read_text())
    assert "pydantic" in " ".join(data["project"]["dependencies"])


def test_routes_use_an_api_router_tagged_with_the_module() -> None:
    source = (_module() / "routes.py").read_text()
    assert "APIRouter" in source
    assert 'tags=["counter"]' in source.replace("'", '"')


def test_routes_serve_get_count_and_post_count_increment() -> None:
    source = (_module() / "routes.py").read_text().replace("'", '"')
    assert 'router.get("/count"' in source
    assert 'router.post("/count/increment"' in source


def test_routes_have_no_prefix_that_would_move_the_paths() -> None:
    source = (_module() / "routes.py").read_text()
    assert "prefix=" not in source


def test_main_is_the_app_shell_that_includes_the_counter_router() -> None:
    source = (_package_dir() / "main.py").read_text()
    assert "FastAPI(" in source
    assert "app" in {
        t.id
        for n in _tree(_package_dir() / "main.py").body
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    assert "include_router" in source


def test_journey_conftest_serves_the_app_with_uvicorn_on_localhost() -> None:
    source = (_APP / "tests" / "journey" / "conftest.py").read_text()
    assert "def base_url" in source
    assert "uvicorn" in source
    assert "127.0.0.1" in source
    assert f"{_package_dir().name}.main:app" in source


def test_journey_tests_call_the_service_over_http() -> None:
    sources = [p.read_text() for p in (_APP / "tests" / "journey").glob("test_*.py")]
    assert any("base_url" in s and "httpx" in s for s in sources)


def test_static_check_passes_for_the_python_service_stack(stack: Stack) -> None:
    report = static(stack)
    assert report.static is True
    assert report.problems == ()
    assert report.ok


def test_bull_stack_test_static_passes_without_uv() -> None:
    done = subprocess.run(
        [*_BULL, "stack", "test", str(_FOLDER), "--static", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(done.stdout)
    assert data["stack"] == "python_service"
    assert data["problems"] == []
    assert done.returncode == 0


@needs_uv
def test_every_case_passes_end_to_end(stack: Stack) -> None:
    report = LiveStackTester(_BULL).run(stack, None)
    assert report.problems == ()
    wrong = [
        f"{r.id}: expected {r.expected}, got {r.got}"
        for r in report.cases
        if r.verdict is not CaseVerdict.PASS
    ]
    assert wrong == []
    assert report.ok


@needs_uv
def test_bull_stack_test_command_passes_for_python_service() -> None:
    done = subprocess.run(
        [*_BULL, "stack", "test", "python_service", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(done.stdout)
    assert data["stack"] == "python_service"
    assert data["problems"] == []
    assert [c for c in data["cases"] if c["verdict"] != "pass"] == []
    assert done.returncode == 0
