"""The `python_service` stack's readers: the functions bull imports from this folder.

A service part is a python_cli part with a FastAPI app on top, so `contract_declarations`,
`test_results` and `uncovered` are python_cli's, re-exported unchanged. `check` adds the
service's own probes (`fastapi`, `uvicorn` and the `asgi_app` import path, each tried with the
app's `.venv` interpreter) to python_cli's items. `interface_check` hands `json-schema` to
python_cli's `schema_check.py` with one opt-in difference (a plain pydantic `BaseModel` is
accepted as well as a `@dataclass`), and `openapi` (provider side only) to `openapi_check.py`.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from bull.Modules.stack_python_cli.python_cli import readers as _cli
from bull.Modules.stack_python_cli.python_cli import schema_check
from bull.Modules.stack_python_cli.python_cli.gates import (
    DEFAULT_PACKAGE,
    valid_package,
)
from bull.Modules.stack_python_cli.python_cli.readers import (
    contract_declarations,
    test_results,
    uncovered,
)
from bull.Modules.stacks.Contracts import CheckItem, Role

from . import openapi_check

__all__ = [
    "check",
    "contract_declarations",
    "interface_check",
    "test_results",
    "uncovered",
]

_OPENAPI = "openapi"
_CONSUMER_REFUSAL = (
    "python_service provides openapi interfaces; it does not consume them"
)
_SYNC_FIX = "add it to pyproject.toml's dependencies, then run `uv sync`"
_IMPORT_MODULE = "import importlib, sys; importlib.import_module(sys.argv[1])"
"""`python -c` code importing the module named by its first argument (never interpolated)."""
_IMPORT_ATTRIBUTE = (
    "import importlib, sys; m, _, a = sys.argv[1].partition(':'); "
    "getattr(importlib.import_module(m), a)"
)
"""`python -c` code importing `module:attribute` given as its first argument."""


def _setting(settings: Mapping[str, object], key: str) -> str:
    value = settings.get(key)
    return value if isinstance(value, str) else ""


def _venv_python(part_root: Path) -> Path | None:
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        candidate = part_root / rel
        if candidate.is_file():
            return candidate
    return None


def _probe(part_root: Path, code: str, target: str) -> str | None:
    """Run `code` with `target` as its argument in the app's venv; None on success.

    On failure, the error's last line (or why the interpreter couldn't run).
    """
    python = _venv_python(part_root)
    if python is None:
        return "the app has no .venv yet: run `uv sync` in the part folder"
    try:
        with subprocess.Popen(
            [str(python), "-c", code, target],
            cwd=part_root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        ) as proc:
            _, err = proc.communicate()
    except OSError as exc:
        return f"can't run {python} ({exc.strerror or exc}); delete .venv and run `uv sync`"
    if proc.returncode == 0:
        return None
    lines = [line for line in err.splitlines() if line.strip()]
    return lines[-1].strip() if lines else "import failed"


def _package_item(part_root: Path, name: str) -> CheckItem:
    item = f"`{name}` importable in the app's environment"
    error = _probe(part_root, _IMPORT_MODULE, name)
    if error is None:
        return CheckItem(ok=True, item=item, fix="")
    return CheckItem(ok=False, item=item, fix=f"{error}; {_SYNC_FIX}")


def _valid_asgi_app(path: str) -> bool:
    module, sep, attribute = path.partition(":")
    return (
        bool(sep)
        and valid_package(module)
        and valid_package(attribute)
        and "." not in attribute
    )


def _asgi_item(part_root: Path, asgi_app: str) -> CheckItem:
    item = f"asgi_app `{asgi_app}` importable"
    if not _valid_asgi_app(asgi_app):
        return CheckItem(
            ok=False,
            item=item,
            fix="the asgi_app setting must be `module:attribute` (e.g. `myapp.main:app`): "
            "run `bull config set asgi_app <module:attribute>`",
        )
    error = _probe(part_root, _IMPORT_ATTRIBUTE, asgi_app)
    if error is None:
        return CheckItem(ok=True, item=item, fix="")
    return CheckItem(
        ok=False,
        item=item,
        fix=f"{error}; build the app object in src/<package>/main.py "
        "(see `bull stack setup`) or fix the asgi_app setting",
    )


def check(
    part_root: Path, settings: Mapping[str, object], adopting: bool
) -> list[CheckItem]:
    """python_cli's setup items, plus `fastapi`, `uvicorn` and `asgi_app` importable.

    The three service probes run with the app's `.venv` interpreter (no venv fails them with the
    `uv sync` fix). `asgi_app` falls back to `myapp.main:app`. `adopting` changes nothing.
    """
    items = _cli.check(part_root, settings, adopting)
    items.append(_package_item(part_root, "fastapi"))
    items.append(_package_item(part_root, "uvicorn"))
    items.append(_asgi_item(part_root, openapi_check.asgi_app(settings)))
    return items


def interface_check(
    part_root: Path,
    settings: Mapping[str, object],
    interface: Path,
    format: str,
    role: Role,
    module: str,
) -> list[CheckItem]:
    """One side's interface check.

    `openapi`: as provider, the app's exported OpenAPI is compared with the interface file
    (`openapi_check.py`); as consumer, one failing item (this stack only provides openapi).
    Any other format (`json-schema`) is python_cli's `schema_check`, reading the same contract
    file, except that the interface type may also be a plain pydantic `BaseModel` named after
    the schema's `title` (field mismatches give the same items as a dataclass's). Never raises
    on bad input.
    """
    if format == _OPENAPI:
        if role is Role.CONSUMER:
            return [
                CheckItem(
                    ok=False,
                    item=_CONSUMER_REFUSAL,
                    fix="put the openapi consumer in a part whose stack consumes openapi "
                    "(such as react_web)",
                )
            ]
        return openapi_check.check(part_root, settings, interface, module)
    package = _setting(settings, "package") or DEFAULT_PACKAGE
    source_dir = _setting(settings, "source_dir") or f"src/{package}"
    contract = part_root / source_dir / "Modules" / module / "Contracts" / "__init__.py"
    findings = schema_check.check(
        contract, interface, format, role.name.lower(), accept_base_model=True
    )
    return [CheckItem(ok=f.ok, item=f.item, fix=f.fix) for f in findings]
