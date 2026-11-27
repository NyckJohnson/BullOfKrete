"""Tests for the react_web stack's sample app (`fixture/app/`) and the end-to-end self-test.

Spec gaps filled here (the fixture must follow):
- The sample app lives in `fixture/app/` (the `layout` of `cases.json` maps `app/` to the root);
  its one module is `counter` (a counter board: one screen, one journey), `source_dir = src`.
- Files: `src/Modules/counter/Contracts/index.ts`, `mocks/index.ts`, `Views/*View.tsx`,
  `use*.ts`, `src/wiring.ts`, `tests/counter/*.test.ts(x)`, `tests/journey/*.spec.ts`,
  `docs/api/counter.md`.
- TypeScript is pinned to major 5; the `gen:api` script exists (`echo no interfaces`-style is fine).
- The app has no interface of its own; the memo has one module and one journey.
- The end-to-end tests run `npm install`/`npm ci`, so they need the network.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import bull.Modules.stack_react_web as pkg
from bull.Modules.memo.parser import LiveMemoReader
from bull.Modules.stacks.Contracts import Stack
from bull.Modules.stacks.registry import LiveStackRegistry
from bull.Modules.stacktest.Contracts import CaseVerdict
from bull.Modules.stacktest.runner import LiveStackTester
from bull.Modules.stacktest.static import static

_FOLDER = Path(pkg.__file__).parent / "react_web"
_APP = _FOLDER / "fixture" / "app"
_MODULE = _APP / "src" / "Modules" / "counter"
_BULL = (sys.executable, "-m", "bull")

# The dev dependencies gates.py's `setup` requires.
_DEV_DEPENDENCIES = (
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
)


def _chromium_installed() -> bool:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if configured == "0":
        return False
    if configured:
        folder = Path(configured).expanduser()
    elif sys.platform == "darwin":
        folder = Path.home() / "Library" / "Caches" / "ms-playwright"
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        folder = Path(base) / "ms-playwright"
    else:
        folder = Path.home() / ".cache" / "ms-playwright"
    try:
        return any(p.is_dir() for p in folder.glob("chromium-*"))
    except OSError:
        return False


needs_browser_tools = pytest.mark.skipif(
    shutil.which("node") is None
    or shutil.which("npm") is None
    or not _chromium_installed(),
    reason="node, npm and Playwright's Chromium are needed",
)


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Stack:
    return LiveStackRegistry([], tmp_path_factory.mktemp("userdata")).load_path(_FOLDER)


def _package_json() -> dict[str, object]:
    data = json.loads((_APP / "package.json").read_text())
    assert isinstance(data, dict)
    return data


def _all_dependencies() -> dict[str, str]:
    data = _package_json()
    merged: dict[str, str] = {}
    for key in ("dependencies", "devDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            merged.update(section)
    return merged


@pytest.mark.parametrize(
    "relative",
    [
        "package.json",
        "package-lock.json",
        "tsconfig.json",
        "vite.config.ts",
        "playwright.config.ts",
        "docs/outline.md",
        "docs/api/counter.md",
        "src/wiring.ts",
        "src/Modules/counter/Contracts/index.ts",
        "src/Modules/counter/mocks/index.ts",
        "src/Modules/counter/Views",
        "tests/counter",
        "tests/journey",
    ],
)
def test_fixture_app_has_the_file(relative: str) -> None:
    assert (_APP / relative).exists(), relative


def test_counter_has_a_view_in_the_views_folder() -> None:
    assert list((_MODULE / "Views").glob("*View.tsx"))


def test_counter_has_a_view_model_hook() -> None:
    assert list(_MODULE.glob("use*.ts"))


def test_counter_has_unit_tests_and_a_journey_test() -> None:
    tests = (_APP / "tests" / "counter").iterdir()
    assert [p for p in tests if re.search(r"\.test\.tsx?$", p.name)]
    assert list((_APP / "tests" / "journey").glob("*.spec.ts"))


@pytest.mark.parametrize("name", _DEV_DEPENDENCIES)
def test_package_json_lists_the_dev_dependency(name: str) -> None:
    assert name in _all_dependencies()


def test_package_json_pins_typescript_to_major_5() -> None:
    assert re.match(r"^[\^~]?5(\.|$)", _all_dependencies()["typescript"])


def test_package_json_has_a_gen_api_script() -> None:
    scripts = _package_json()["scripts"]
    assert isinstance(scripts, dict)
    assert scripts.get("gen:api")


def test_package_json_depends_on_react() -> None:
    deps = _all_dependencies()
    assert "react" in deps
    assert "react-dom" in deps


def test_package_lock_is_valid_json_listing_the_packages() -> None:
    lock = json.loads((_APP / "package-lock.json").read_text())
    assert lock["lockfileVersion"] >= 2
    assert "node_modules/typescript" in lock["packages"]


def test_tsconfig_is_a_strict_plain_project() -> None:
    config = json.loads((_APP / "tsconfig.json").read_text())
    assert config["compilerOptions"]["strict"] is True
    assert not config.get("references")
    assert config.get("files") != []
    assert "src" in config["include"]
    assert "tests" in config["include"]


def test_playwright_config_has_a_chromium_project() -> None:
    source = (_APP / "playwright.config.ts").read_text()
    assert re.search(r"name:\s*[\"']chromium[\"']", source)
    assert "tests/journey" in source


def test_vite_config_proxies_api_to_the_service_url() -> None:
    source = (_APP / "vite.config.ts").read_text()
    assert "BULL_API_URL" in source
    assert "/api" in source


def test_wiring_switches_to_mocks_under_the_bull_mocks_variable() -> None:
    assert "VITE_BULL_MOCKS" in (_APP / "src" / "wiring.ts").read_text()


def test_contract_exports_a_counter_interface() -> None:
    source = (_MODULE / "Contracts" / "index.ts").read_text()
    assert re.search(r"export\s+interface\s+\w+", source)


def test_mock_implements_the_contract() -> None:
    source = (_MODULE / "mocks" / "index.ts").read_text()
    assert re.search(r"class\s+Mock\w+", source)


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


def test_static_check_passes_for_the_react_web_stack(stack: Stack) -> None:
    report = static(stack)
    assert report.static is True
    assert report.problems == ()
    assert report.ok


def test_bull_stack_test_static_passes_without_node() -> None:
    done = subprocess.run(
        [*_BULL, "stack", "test", str(_FOLDER), "--static", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(done.stdout)
    assert data["stack"] == "react_web"
    assert data["problems"] == []
    assert done.returncode == 0


@needs_browser_tools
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


@needs_browser_tools
def test_bull_stack_test_command_passes_for_react_web() -> None:
    done = subprocess.run(
        [*_BULL, "stack", "test", "react_web", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(done.stdout)
    assert data["stack"] == "react_web"
    assert data["problems"] == []
    assert [c for c in data["cases"] if c["verdict"] != "pass"] == []
    assert done.returncode == 0
