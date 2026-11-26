"""The `openapi` consumer check: a react_web module's generated types and client calls.

Stdlib only (plus bull's `CheckItem`): it runs on bull's interpreter. Two checks, against one
interface file:

1. Generated types. The module's committed types live in
   `<source_dir>/Modules/<module>/Contracts/<interface file stem>.openapi.ts`. The check runs
   `npx --no-install openapi-typescript <interface> -o <temporary file>` in the part root and
   compares the result with the committed file (line endings and trailing blank lines aside).
2. Client calls. Every non-test source file under the module's folder is scanned for
   `openapi-fetch` calls (`.GET(`, `.POST(`, `.PUT(`, `.PATCH(`, `.DELETE(` whose first argument
   is a string literal without interpolation); each `(method, path)` the interface file doesn't
   declare is one failing item.

An interface file that is missing, isn't JSON or has no `paths` object stops the check with one
failing item ("fix the interface file").
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from bull.Modules.stacks.Contracts import CheckItem

_DEFAULT_SOURCE_DIR = "src"
_TEST_GLOBS = ("*.test.ts", "*.test.tsx", "*.spec.ts")
"""The stack's `test_glob` (`stack.toml`): files whose calls are not scanned."""
_SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts")
_GENERATED_SUFFIX = ".openapi.ts"
_INTERFACE_FIX = (
    "fix the interface file: it must be OpenAPI 3.x JSON with a `paths` object"
)
_REGENERATE_FIX = "regenerate them with `npm run gen:api`"
_CALL_FIX = (
    "call only the interface's operations, or change the interface file "
    "(a contract change that needs approval)"
)
_UNREADABLE_SOURCE_FIX = (
    "check the file's permissions and that it is saved as UTF-8 text"
)
_NPX_FIX = (
    "run `npm ci` in the part folder and check `openapi-typescript` is in "
    "package.json's devDependencies"
)
_CALL = re.compile(
    r"\.(GET|POST|PUT|PATCH|DELETE)\(\s*"
    r"(?:\"([^\"\n]*)\"|'([^'\n]*)'|`([^`]*)`)"
)
"""An `openapi-fetch` call with a literal path: the method, then the path in one of three quotes."""


def interface_check(
    part_root: Path, settings: Mapping[str, object], interface: Path, module: str
) -> list[CheckItem]:
    """The consumer module's generated types and client calls against `interface`.

    A missing or unreadable interface, or one without a `paths` object, is exactly one failing
    item and nothing else runs. Otherwise: one item for the generated types (failing when they
    are missing, differ, or can't be generated), then one failing item per undeclared
    `(method, path)` call. When nothing fails the result holds the passing types item.
    Never raises on bad input.
    """
    doc = _read_interface(interface)
    if doc is None:
        return [
            CheckItem(
                ok=False,
                item=f"interface {interface.name} is not an OpenAPI document",
                fix=_INTERFACE_FIX,
            )
        ]
    module_dir = part_root / _source_dir(settings) / "Modules" / module
    items = [_types_item(part_root, module_dir, interface)]
    items.extend(_call_items(part_root, module_dir, doc, interface.name))
    return items


# --- input -------------------------------------------------------------------------------


def _source_dir(settings: Mapping[str, object]) -> str:
    value = settings.get("source_dir")
    return value if isinstance(value, str) and value else _DEFAULT_SOURCE_DIR


def _read_interface(path: Path) -> dict[str, Any] | None:
    """The interface file as an OpenAPI document; None if unreadable or without `paths`."""
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("paths"), dict):
        return None
    return data


def _show(part_root: Path, path: Path) -> str:
    try:
        return path.relative_to(part_root).as_posix()
    except ValueError:
        return str(path)


# --- generated types ---------------------------------------------------------------------


def _types_item(part_root: Path, module_dir: Path, interface: Path) -> CheckItem:
    committed = module_dir / "Contracts" / f"{interface.stem}{_GENERATED_SUFFIX}"
    shown = _show(part_root, committed)
    try:
        current = committed.read_text()
    except FileNotFoundError:
        return CheckItem(
            ok=False,
            item=f"generated types `{shown}` are missing",
            fix="generate them with `npm run gen:api`",
        )
    except (OSError, UnicodeDecodeError) as exc:
        return CheckItem(
            ok=False,
            item=f"generated types `{shown}` can't be read ({exc})",
            fix=_REGENERATE_FIX,
        )
    generated = _generate(part_root, interface)
    if generated.error is not None:
        return CheckItem(
            ok=False,
            item=f"generate types from {interface.name}: {generated.error}",
            fix=_NPX_FIX,
        )
    if _normalize(generated.text) != _normalize(current):
        return CheckItem(
            ok=False,
            item=f"generated types `{shown}` differ from the interface file",
            fix=_REGENERATE_FIX,
        )
    return CheckItem(
        ok=True,
        item=f"generated types `{shown}` match {interface.name}",
        fix="",
    )


class _Generated:
    """`openapi-typescript`'s output, or the reason it couldn't be produced."""

    def __init__(self, text: str = "", error: str | None = None) -> None:
        self.text = text
        self.error = error


def _generate(part_root: Path, interface: Path) -> _Generated:
    """Run `openapi-typescript` into a temporary file (removed afterwards) and read it."""
    with tempfile.TemporaryDirectory(prefix="bull-openapi-") as tmp:
        out = Path(tmp) / f"{interface.stem}{_GENERATED_SUFFIX}"
        argv = [
            "npx",
            "--no-install",
            "openapi-typescript",
            str(interface),
            "-o",
            str(out),
        ]
        try:
            done = subprocess.run(
                argv,
                cwd=part_root,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            return _Generated(error=f"can't run `npx` ({exc.strerror or exc})")
        if done.returncode != 0:
            lines = [line for line in (done.stderr or "").splitlines() if line.strip()]
            reason = lines[-1].strip() if lines else f"exit code {done.returncode}"
            return _Generated(error=f"`openapi-typescript` failed: {reason}")
        try:
            return _Generated(text=out.read_text())
        except (OSError, UnicodeDecodeError):
            return _Generated(error="`openapi-typescript` wrote no output file")


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").rstrip("\n")


# --- client calls ------------------------------------------------------------------------


def _sources(module_dir: Path) -> Iterator[Path]:
    """The module's non-test source files, in a stable order."""
    if not module_dir.is_dir():
        return
    for path in sorted(module_dir.rglob("*")):
        if not path.is_file() or path.suffix not in _SOURCE_SUFFIXES:
            continue
        if any(fnmatch.fnmatch(path.name, glob) for glob in _TEST_GLOBS):
            continue
        yield path


def _calls(text: str) -> Iterator[tuple[str, str]]:
    """(METHOD, path) for each client call with a literal path; interpolated paths are skipped."""
    for match in _CALL.finditer(text):
        method, double, single, backtick = match.groups()
        if backtick is not None and "${" in backtick:
            continue
        path = next(p for p in (double, single, backtick) if p is not None)
        yield method, path


def _declared(doc: dict[str, Any], method: str, path: str) -> bool:
    item = doc["paths"].get(path)
    return isinstance(item, dict) and isinstance(item.get(method.lower()), dict)


def _call_items(
    part_root: Path, module_dir: Path, doc: dict[str, Any], interface_name: str
) -> list[CheckItem]:
    """One failing item per undeclared client call, and one per source that can't be read.

    An unreadable source is reported rather than skipped, so it can't hide an undeclared
    call; the other sources are still scanned.
    """
    unreadable: list[CheckItem] = []
    undeclared: set[tuple[str, str]] = set()
    for source in _sources(module_dir):
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(
                CheckItem(
                    ok=False,
                    item=f"can't read `{_show(part_root, source)}` to check its "
                    "client calls",
                    fix=_UNREADABLE_SOURCE_FIX,
                )
            )
            continue
        undeclared.update(
            (method, path)
            for method, path in _calls(text)
            if not _declared(doc, method, path)
        )
    return unreadable + [
        CheckItem(
            ok=False,
            item=f"module calls `{method} {path}`, which the interface doesn't declare "
            f"({interface_name})",
            fix=_CALL_FIX,
        )
        for method, path in sorted(undeclared)
    ]
