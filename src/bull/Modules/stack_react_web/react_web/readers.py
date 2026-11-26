"""The `react_web` stack's readers: the functions bull imports from this folder.

Contracts are read by `ts_scan`; test results and coverage come from `results` (Vitest's JUnit
file and v8 `coverage-final.json`); `openapi` interfaces are checked on the consumer side by
`openapi_check`. `check` probes the part's setup without running npm: the tools on PATH,
`node --version`, the files on disk and Playwright's browser cache.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from bull.Modules.stacks.Contracts import CheckItem, CoverageData, Role, TestRun

from . import openapi_check, ts_scan
from . import results as _results

_MIN_NODE = 20
_NODE_FIX = "Install Node.js 20 or later from https://nodejs.org"
_CHROMIUM_FIX = "Run `npx playwright install chromium` in the part folder."
_PROVIDER_REFUSAL = "react_web consumes openapi interfaces; it does not provide them"
_VERSION_TIMEOUT = 10.0
_NODE_VERSION = re.compile(r"v?(\d+)\.")
# JSON with comments and trailing commas (tsconfig files): strings are kept as they are.
_JSONC_NOISE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
_TRAILING_COMMA = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')

__all__ = [
    "check",
    "contract_declarations",
    "interface_check",
    "test_results",
    "uncovered",
]


def contract_declarations(path: Path) -> list[str]:
    """One line per exported declaration in the TypeScript file at `path` (see `ts_scan`)."""
    return ts_scan.contract_declarations(path)


def test_results(results: Path) -> TestRun | None:
    """Test count and failed ids from Vitest's JUnit file in `results`."""
    return _results.test_results(results)


def uncovered(part_root: Path, sources: Sequence[Path], results: Path) -> CoverageData:
    """Uncovered lines of `sources` from the v8 coverage in `results`."""
    return _results.uncovered(part_root, sources, results)


def check(
    part_root: Path, settings: Mapping[str, object], adopting: bool
) -> list[CheckItem]:
    """One item per requirement of the part's setup; never raises.

    `node` and `npm` on PATH, Node 20 or later, `package.json`, `node_modules` installed,
    `tsconfig.json` with `strict: true`, and Playwright's Chromium installed. `adopting` changes
    nothing (react_web parts are never adopted).
    """
    node = shutil.which("node")
    npm = shutil.which("npm")
    items = [
        CheckItem(
            ok=node is not None,
            item="Node.js is installed (node on PATH)",
            fix="" if node else _NODE_FIX,
        ),
        _node_version_item(node),
        CheckItem(
            ok=npm is not None,
            item="npm is installed (npm on PATH)",
            fix="" if npm else f"npm comes with Node.js: {_NODE_FIX}",
        ),
    ]
    has_package = (part_root / "package.json").is_file()
    items.append(
        CheckItem(
            ok=has_package,
            item="package.json exists in the part folder",
            fix=""
            if has_package
            else "Create the app with `npm create vite@latest . -- --template react-ts` "
            "(see `bull stack setup`).",
        )
    )
    installed = (part_root / "node_modules").is_dir()
    items.append(
        CheckItem(
            ok=installed,
            item="Dependencies are installed (node_modules)",
            fix="" if installed else "Run `npm install` in the part folder.",
        )
    )
    items.append(_tsconfig_item(part_root / "tsconfig.json"))
    items.append(_chromium_item(part_root))
    return items


def interface_check(
    part_root: Path,
    settings: Mapping[str, object],
    interface: Path,
    format: str,
    role: Role,
    module: str,
) -> list[CheckItem]:
    """One side's interface check; never raises on bad input.

    `openapi` as consumer: the module's generated types and client calls against the interface
    file (`openapi_check`). As provider: one failing item, since this stack only consumes
    openapi. Any other format: one failing item.
    """
    if format != "openapi":
        return [
            CheckItem(
                ok=False,
                item=f"react_web does not support {format} interfaces",
                fix="Use an openapi interface between this part and its service.",
            )
        ]
    if role is Role.PROVIDER:
        return [
            CheckItem(
                ok=False,
                item=_PROVIDER_REFUSAL,
                fix="Put the openapi provider in a service part (such as python_service).",
            )
        ]
    return openapi_check.interface_check(part_root, settings, interface, module)


def _node_version_item(node: str | None) -> CheckItem:
    item = f"Node.js version is {_MIN_NODE} or later"
    if node is None:
        return CheckItem(ok=False, item=f"{item} (node not found)", fix=_NODE_FIX)
    version = _node_version(node)
    if version is None:
        return CheckItem(
            ok=False,
            item=f"{item} (`node --version` gave no version)",
            fix=f"Check that `node --version` works; reinstall if not. {_NODE_FIX}",
        )
    match = _NODE_VERSION.match(version)
    major = int(match.group(1)) if match else 0
    ok = major >= _MIN_NODE
    return CheckItem(
        ok=ok,
        item=f"{item} (found {version})",
        fix="" if ok else _NODE_FIX,
    )


def _node_version(node: str) -> str | None:
    """`node --version`'s first line, or None when it can't run or prints nothing."""
    try:
        with subprocess.Popen(
            [node, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            text=True,
        ) as proc:
            try:
                out, _ = proc.communicate(timeout=_VERSION_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return None
    except OSError:
        return None
    lines = out.strip().splitlines()
    return lines[0].strip() if lines else None


def _read_jsonc(path: Path) -> object:
    """Parse a JSON file that may hold comments and trailing commas.

    Raises `OSError`, `UnicodeDecodeError` or `ValueError` (a `json.JSONDecodeError`).
    """
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cleaned = _JSONC_NOISE.sub(lambda m: m.group(1) or "", text)
        cleaned = _TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), cleaned)
        return json.loads(cleaned)


def _tsconfig_item(path: Path) -> CheckItem:
    item = "tsconfig.json exists with compilerOptions.strict true"
    fix = 'Set "strict": true under "compilerOptions" in tsconfig.json.'
    if not path.is_file():
        return CheckItem(
            ok=False,
            item=item,
            fix='Create tsconfig.json with "compilerOptions": { "strict": true } '
            "(see `bull stack setup`).",
        )
    try:
        data = _read_jsonc(path)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return CheckItem(
            ok=False,
            item=f"{item} (it can't be read: {error})",
            fix=f"Fix tsconfig.json so it parses, then: {fix}",
        )
    options = data.get("compilerOptions") if isinstance(data, dict) else None
    strict = isinstance(options, dict) and options.get("strict") is True
    return CheckItem(ok=strict, item=item, fix="" if strict else fix)


def _browsers_dir(part_root: Path) -> Path:
    """Where Playwright keeps its browsers (`PLAYWRIGHT_BROWSERS_PATH`, else its default cache)."""
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if configured == "0":
        return part_root / "node_modules" / "playwright-core" / ".local-browsers"
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def _chromium_item(part_root: Path) -> CheckItem:
    folder = _browsers_dir(part_root)
    try:
        found = any(p.is_dir() for p in folder.glob("chromium-*"))
    except OSError:
        found = False
    return CheckItem(
        ok=found,
        item="Playwright's Chromium is installed",
        fix="" if found else f"{_CHROMIUM_FIX} (looked in {folder})",
    )
