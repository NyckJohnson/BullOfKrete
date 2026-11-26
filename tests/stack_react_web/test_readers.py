"""Tests for `react_web/readers.py`.

Choices where the spec is open:
- The seams are faked by replacing the delegate function on its module (`ts_scan`, `results`,
  `openapi_check`), whether `readers` calls it as `module.fn` or imported `fn`; a delegate module
  that does not exist yet is replaced by a stand-in module.
- `check` runs against a fake PATH holding tiny `node`, `npm` and `npx` shell scripts (no real
  node, npm or network). `node --version` prints the version in `node_version`. Playwright's
  Chromium counts as installed when `PLAYWRIGHT_BROWSERS_PATH` holds a `chromium-*` folder.
- `check` returns one item per requirement, found by words in the item text.
"""

from __future__ import annotations

import importlib
import json
import stat
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.stacks.Contracts import CheckItem, Role

_PKG = "bull.Modules.stack_react_web.react_web"
_SETTINGS = {"source_dir": "src", "test_dir": "tests"}


def _seam(
    monkeypatch: pytest.MonkeyPatch, module: str, name: str, fake: Callable[..., Any]
) -> None:
    """Replace `<pkg>.<module>.<name>` with `fake`; readers is imported afterwards."""
    full = f"{_PKG}.{module}"
    try:
        real = importlib.import_module(full)
    except ImportError:
        real = types.ModuleType(full)
        monkeypatch.setitem(sys.modules, full, real)
        monkeypatch.setattr(importlib.import_module(_PKG), module, real, raising=False)
        monkeypatch.delitem(sys.modules, f"{_PKG}.readers", raising=False)
    monkeypatch.setattr(real, name, fake, raising=False)
    readers = importlib.import_module(f"{_PKG}.readers")
    if hasattr(readers, name):
        monkeypatch.setattr(readers, name, fake)


def _readers() -> Any:
    return importlib.import_module(f"{_PKG}.readers")


# --- delegation -----------------------------------------------------------------------------


def test_contract_declarations_delegates_to_ts_scan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[Path] = []

    def fake(path: Path) -> list[str]:
        seen.append(path)
        return ["interface Faked"]

    _seam(monkeypatch, "ts_scan", "contract_declarations", fake)
    f = tmp_path / "index.ts"
    assert _readers().contract_declarations(f) == ["interface Faked"]
    assert seen == [f]


def test_test_results_delegates_to_results(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sentinel = object()
    seen: list[Path] = []

    def fake(results: Path) -> object:
        seen.append(results)
        return sentinel

    _seam(monkeypatch, "results", "test_results", fake)
    assert _readers().test_results(tmp_path) is sentinel
    assert seen == [tmp_path]


def test_uncovered_delegates_to_results(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sentinel = object()
    seen: list[tuple[Any, ...]] = []

    def fake(*args: Any, **kwargs: Any) -> object:
        seen.append((*args, *kwargs.values()))
        return sentinel

    _seam(monkeypatch, "results", "uncovered", fake)
    sources = [tmp_path / "src" / "a.ts"]
    results = tmp_path / "res"
    assert _readers().uncovered(tmp_path, sources, results) == sentinel
    assert len(seen) == 1
    assert tmp_path in seen[0] and results in seen[0]


# --- interface_check ------------------------------------------------------------------------


def test_interface_check_as_consumer_delegates_to_openapi_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sentinel = [CheckItem(False, "from openapi_check", "fix it")]
    seen: list[tuple[Any, ...]] = []

    def fake(*args: Any, **kwargs: Any) -> list[CheckItem]:
        seen.append((*args, *kwargs.values()))
        return sentinel

    _seam(monkeypatch, "openapi_check", "interface_check", fake)
    iface = tmp_path / "counts.json"
    out = _readers().interface_check(
        tmp_path, _SETTINGS, iface, "openapi", Role.CONSUMER, "board"
    )
    assert out == sentinel
    assert len(seen) == 1
    assert iface in seen[0]
    assert "board" in seen[0]


def test_interface_check_as_provider_fails_with_one_item(tmp_path: Path) -> None:
    out = _readers().interface_check(
        tmp_path, _SETTINGS, tmp_path / "counts.json", "openapi", Role.PROVIDER, "board"
    )
    assert len(out) == 1
    assert not out[0].ok
    assert out[0].item == (
        "react_web consumes openapi interfaces; it does not provide them"
    )


# --- check ----------------------------------------------------------------------------------


def _script(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    node: bool = True,
    npm: bool = True,
    node_version: str = "v20.11.0",
    chromium: bool = True,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if node:
        _script(bin_dir / "node", f'echo "{node_version}"\n')
    if npm:
        _script(bin_dir / "npm", 'echo "10.2.0"\n')
    _script(bin_dir / "npx", "exit 0\n")
    browsers = tmp_path / "browsers"
    browsers.mkdir()
    if chromium:
        (browsers / "chromium-1140").mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(browsers))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def _part(
    tmp_path: Path,
    *,
    package_json: bool = True,
    node_modules: bool = True,
    tsconfig: str | None = None,
) -> Path:
    part = tmp_path / "part"
    part.mkdir()
    if package_json:
        (part / "package.json").write_text(json.dumps({"name": "app"}))
    if node_modules:
        (part / "node_modules").mkdir()
    if tsconfig is None:
        tsconfig = json.dumps({"compilerOptions": {"strict": True}})
    if tsconfig:
        (part / "tsconfig.json").write_text(tsconfig)
    return part


def _run(part: Path, adopting: bool = False) -> list[CheckItem]:
    return _readers().check(part, dict(_SETTINGS), adopting)


def _about(items: list[CheckItem], *words: str) -> list[CheckItem]:
    return [i for i in items if any(w in i.item.lower() for w in words)]


def _failing(items: list[CheckItem], *words: str) -> list[CheckItem]:
    return [i for i in _about(items, *words) if not i.ok]


def test_check_of_a_valid_part_passes_every_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    items = _run(_part(tmp_path))
    assert items
    assert all(i.ok for i in items), [i for i in items if not i.ok]


@pytest.mark.parametrize(
    "words",
    [
        ("npm",),
        ("package.json",),
        ("node_modules",),
        ("tsconfig", "strict"),
        ("playwright", "chromium"),
    ],
)
def test_check_reports_each_requirement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: tuple[str, ...]
) -> None:
    _env(tmp_path, monkeypatch)
    assert _about(_run(_part(tmp_path)), *words)


def test_check_reports_node_and_its_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    items = _run(_part(tmp_path))
    plain = [i for i in _about(items, "node") if "node_modules" not in i.item]
    assert len(plain) >= 2  # `node` present, and its version


def test_check_fails_when_node_is_missing_with_a_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, node=False)
    bad = [
        i
        for i in _run(_part(tmp_path))
        if not i.ok and "node" in i.item.lower() and "node_modules" not in i.item
    ]
    assert bad
    assert all(i.fix.strip() for i in bad)


def test_check_fails_when_npm_is_missing_with_a_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, npm=False)
    bad = _failing(_run(_part(tmp_path)), "npm")
    assert bad
    assert all(i.fix.strip() for i in bad)


@pytest.mark.parametrize("version", ["v18.19.0", "v19.9.0", "v16.0.0"])
def test_check_requires_node_20_or_newer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    _env(tmp_path, monkeypatch, node_version=version)
    items = _run(_part(tmp_path))
    bad = [i for i in items if not i.ok]
    assert bad
    assert all(i.fix.strip() for i in bad)


@pytest.mark.parametrize("version", ["v20.0.0", "v22.3.1", "v24.1.0"])
def test_check_accepts_node_20_and_newer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    _env(tmp_path, monkeypatch, node_version=version)
    assert all(i.ok for i in _run(_part(tmp_path)))


def test_check_fails_when_package_json_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    bad = _failing(_run(_part(tmp_path, package_json=False)), "package.json")
    assert bad
    assert all(i.fix.strip() for i in bad)


def test_check_fails_when_node_modules_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    bad = _failing(_run(_part(tmp_path, node_modules=False)), "node_modules")
    assert bad
    assert all(i.fix.strip() for i in bad)


def test_check_fails_when_tsconfig_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    bad = _failing(_run(_part(tmp_path, tsconfig="")), "tsconfig")
    assert bad
    assert all(i.fix.strip() for i in bad)


@pytest.mark.parametrize(
    "tsconfig",
    [
        json.dumps({"compilerOptions": {"strict": False}}),
        json.dumps({"compilerOptions": {}}),
        json.dumps({}),
    ],
)
def test_check_fails_when_tsconfig_is_not_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tsconfig: str
) -> None:
    _env(tmp_path, monkeypatch)
    bad = _failing(_run(_part(tmp_path, tsconfig=tsconfig)), "tsconfig", "strict")
    assert bad
    assert all(i.fix.strip() for i in bad)


def test_check_turns_an_unreadable_tsconfig_into_a_failing_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    items = _run(_part(tmp_path, tsconfig="{ not json"))
    assert _failing(items, "tsconfig", "strict")


def test_check_fails_when_playwright_chromium_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, chromium=False)
    bad = _failing(_run(_part(tmp_path)), "playwright", "chromium")
    assert bad
    assert any("npx playwright install chromium" in i.fix for i in bad)


def test_check_gives_the_same_requirements_while_adopting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, chromium=False)
    part = _part(tmp_path)
    assert [i.item for i in _run(part, True)] == [i.item for i in _run(part, False)]


# --- the wrappers run their own bodies (only the scanners behind them are faked) ----------------


def test_contract_declarations_wrapper_passes_the_path_to_ts_scan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from bull.Modules.stack_react_web.react_web import ts_scan

    seen: list[Path] = []

    def fake(path: Path) -> list[str]:
        seen.append(path)
        return ["interface Faked"]

    monkeypatch.setattr(ts_scan, "contract_declarations", fake)
    f = tmp_path / "index.ts"
    assert _readers().contract_declarations(f) == ["interface Faked"]
    assert seen == [f]


def test_contract_declarations_wrapper_reads_a_real_file(tmp_path: Path) -> None:
    f = tmp_path / "index.ts"
    f.write_text("export interface Counter { id: string }\n")
    out = _readers().contract_declarations(f)
    assert any("Counter" in line for line in out)


def test_interface_check_consumer_wrapper_calls_openapi_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from bull.Modules.stack_react_web.react_web import openapi_check

    sentinel = [CheckItem(False, "from openapi_check", "fix it")]
    seen: list[tuple[Any, ...]] = []

    def fake(*args: Any, **kwargs: Any) -> list[CheckItem]:
        seen.append((*args, *kwargs.values()))
        return sentinel

    monkeypatch.setattr(openapi_check, "interface_check", fake)
    iface = tmp_path / "counts.json"
    out = _readers().interface_check(
        tmp_path, _SETTINGS, iface, "openapi", Role.CONSUMER, "board"
    )
    assert out == sentinel
    assert len(seen) == 1 and iface in seen[0] and "board" in seen[0]


@pytest.mark.parametrize("fmt", ["json-schema", "graphql", ""])
def test_interface_check_with_another_format_is_one_failing_item(
    tmp_path: Path, fmt: str
) -> None:
    for role in (Role.CONSUMER, Role.PROVIDER):
        out = _readers().interface_check(
            tmp_path, _SETTINGS, tmp_path / "x.json", fmt, role, "board"
        )
        assert len(out) == 1
        assert not out[0].ok


# --- Node version probe ---------------------------------------------------------------------


def test_check_gives_a_failing_node_item_when_node_version_hangs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    _env(tmp_path, monkeypatch)
    _script(tmp_path / "bin" / "node", "exec /bin/sleep 30\n")
    monkeypatch.setattr(_readers(), "_VERSION_TIMEOUT", 0.5, raising=False)
    start = time.monotonic()
    items = _run(_part(tmp_path))
    assert time.monotonic() - start < 15
    bad = [
        i
        for i in items
        if not i.ok and "node" in i.item.lower() and "node_modules" not in i.item
    ]
    assert bad
    assert all(i.fix.strip() for i in bad)


@pytest.mark.parametrize("output", ["hello world", "", "node"])
def test_check_gives_a_failing_node_item_when_the_version_is_unparseable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str
) -> None:
    _env(tmp_path, monkeypatch, node_version=output)
    items = _run(_part(tmp_path))
    assert [
        i
        for i in items
        if not i.ok and "node" in i.item.lower() and "node_modules" not in i.item
    ]


def test_check_gives_a_failing_node_item_when_node_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    node = tmp_path / "bin" / "node"
    node.write_text("#!/nonexistent/interpreter\n")
    node.chmod(0o755)
    items = _run(_part(tmp_path))
    assert [
        i
        for i in items
        if not i.ok and "node" in i.item.lower() and "node_modules" not in i.item
    ]


# --- Playwright's browser folder -----------------------------------------------------------


def _set_platform(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    """Pretend to be on `platform`; `shutil.which` keeps seeing the real one."""
    import shutil

    real_platform = sys.platform
    real_which = shutil.which

    def which(*args: Any, **kwargs: Any) -> str | None:
        sys.platform = real_platform
        try:
            return real_which(*args, **kwargs)
        finally:
            sys.platform = platform

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(sys, "platform", platform)


def _chromium_item(items: list[CheckItem]) -> CheckItem:
    found = _about(items, "playwright", "chromium")
    assert len(found) == 1
    return found[0]


def _browser_dirs(tmp_path: Path, part: Path) -> dict[str, Path]:
    home = tmp_path / "home"
    local = tmp_path / "localappdata"
    return {
        "zero": part / "node_modules" / "playwright-core" / ".local-browsers",
        "darwin": home / "Library" / "Caches" / "ms-playwright",
        "win": local / "ms-playwright",
        "winhome": home / "AppData" / "Local" / "ms-playwright",
        "linux": home / ".cache" / "ms-playwright",
    }


@pytest.mark.parametrize(
    ("platform", "configured", "expected"),
    [
        ("darwin", "0", "zero"),
        ("linux", "0", "zero"),
        ("darwin", None, "darwin"),
        ("win32", None, "win"),
        ("linux", None, "linux"),
        ("freebsd13", None, "linux"),
    ],
)
def test_check_looks_for_chromium_where_playwright_keeps_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    configured: str | None,
    expected: str,
) -> None:
    _env(tmp_path, monkeypatch, chromium=False)
    part = _part(tmp_path)
    dirs = _browser_dirs(tmp_path, part)
    if configured is None:
        monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")
    else:
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", configured)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    _set_platform(monkeypatch, platform)
    # chromium in every other place: still not found
    for name, folder in dirs.items():
        if name != expected:
            (folder / "chromium-1140").mkdir(parents=True)
    assert not _chromium_item(_run(part)).ok
    (dirs[expected] / "chromium-1140").mkdir(parents=True)
    assert _chromium_item(_run(part)).ok


def test_check_on_windows_falls_back_to_appdata_local_without_localappdata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, chromium=False)
    part = _part(tmp_path)
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    _set_platform(monkeypatch, "win32")
    assert not _chromium_item(_run(part)).ok
    folder = _browser_dirs(tmp_path, part)["winhome"]
    (folder / "chromium-1140").mkdir(parents=True)
    assert _chromium_item(_run(part)).ok


def test_check_counts_only_chromium_folders_not_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch, chromium=False)
    (tmp_path / "browsers" / "chromium-1140").write_text("a file, not a folder")
    assert not _chromium_item(_run(_part(tmp_path))).ok


def test_check_treats_an_unreadable_browsers_folder_as_chromium_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(tmp_path, monkeypatch)
    real_glob = Path.glob

    def deny(self: Path, pattern: str, *args: object, **kwargs: object) -> object:
        if pattern.startswith("chromium"):
            raise PermissionError(13, "Permission denied")
        return real_glob(self, pattern, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "glob", deny)
    item = _chromium_item(_run(_part(tmp_path)))
    assert not item.ok
    assert item.fix.strip()
