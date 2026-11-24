"""Tests for `python_service/readers.py`.

Choices where the spec is open: `check` probes the app's environment with the app's
`.venv/bin/python` (as python_cli's package probe does); a probe fails when that interpreter
exits non-zero, and each of `fastapi`, `uvicorn` and `asgi_app` is its own item whose text names
it (`fastapi`, `uvicorn`, or `asgi`/the import path). The openapi export is faked by replacing
`subprocess.run` (see test_openapi_check.py).
"""

from __future__ import annotations

import json
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
from bull.Modules.stack_python_cli.python_service import readers

from bull.Modules.stack_python_cli.python_cli import readers as cli_readers
from bull.Modules.stacks.Contracts import CheckItem, Role

_SETTINGS = {"source_dir": "src/svc", "package": "svc", "asgi_app": "svc.web:app"}


@pytest.mark.parametrize("name", ["contract_declarations", "test_results", "uncovered"])
def test_python_clis_readers_are_re_exported(name: str) -> None:
    assert getattr(readers, name) is getattr(cli_readers, name)


def test_re_exported_contract_declarations_reads_a_python_file(tmp_path: Path) -> None:
    f = tmp_path / "c.py"
    f.write_text("def hello(x: int) -> str: ...\n")
    assert readers.contract_declarations(f) == ["def hello(x: int) -> str"]


def _part(tmp_path: Path, fail: str = "") -> Path:
    """A part whose fake venv python fails when any argument contains `fail`."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname='svc'\n")
    pkg = tmp_path / "src" / "svc"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("version = 3.12.1\n")
    (venv / "fail.txt").write_text(fail)
    py = venv / "bin" / "python"
    py.write_text(
        "#!/bin/sh\n"
        'pat="$(cat "$(dirname "$0")/../fail.txt")"\n'
        '[ -z "$pat" ] && exit 0\n'
        'for a in "$@"; do\n'
        '  case "$a" in *"$pat"*)\n'
        '    echo "ModuleNotFoundError: No module named $pat" >&2; exit 1;;\n'
        "  esac\n"
        "done\n"
        "exit 0\n"
    )
    py.chmod(py.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def _about(items: list[CheckItem], *words: str) -> list[CheckItem]:
    return [i for i in items if any(w in i.item.lower() for w in words)]


def test_check_passes_every_service_probe_when_all_import(tmp_path: Path) -> None:
    items = readers.check(_part(tmp_path), _SETTINGS, False)
    for words in (("fastapi",), ("uvicorn",), ("asgi", "svc.web")):
        found = _about(items, *words)
        assert found, words
        assert all(i.ok for i in found)


def test_check_keeps_python_clis_items(tmp_path: Path) -> None:
    items = readers.check(_part(tmp_path), _SETTINGS, False)
    assert _about(items, "pyproject")
    assert _about(items, "uv")


@pytest.mark.parametrize(
    ("fail", "words"),
    [
        ("fastapi", ("fastapi",)),
        ("uvicorn", ("uvicorn",)),
        ("svc.web", ("asgi", "svc.web")),
    ],
)
def test_check_fails_the_probe_that_does_not_import_with_a_fix(
    tmp_path: Path, fail: str, words: tuple[str, ...]
) -> None:
    items = readers.check(_part(tmp_path, fail), _SETTINGS, False)
    bad = [i for i in _about(items, *words) if not i.ok]
    assert bad
    assert all(i.fix.strip() for i in bad)


def test_check_asgi_app_defaults_to_myapp_main_app(tmp_path: Path) -> None:
    part = _part(tmp_path, "myapp.main")
    items = readers.check(part, {"source_dir": "src/svc", "package": "svc"}, False)
    assert [i for i in _about(items, "asgi", "myapp.main") if not i.ok]


# --- interface_check routing -----------------------------------------------------------


def test_interface_check_json_schema_is_python_clis(tmp_path: Path) -> None:
    schema = {
        "title": "Tally",
        "type": "object",
        "properties": {"name": {"type": "string"}, "count": {"type": "integer"}},
        "required": ["name", "count"],
    }
    iface = tmp_path / "tally.json"
    iface.write_text(json.dumps(schema))
    contract = tmp_path / "src" / "svc" / "Modules" / "tally" / "Contracts"
    contract.mkdir(parents=True)
    (contract / "__init__.py").write_text(
        "from dataclasses import dataclass\n\n@dataclass\nclass Tally:\n    name: str\n"
    )  # `count` missing: a mismatch
    for role in (Role.PROVIDER, Role.CONSUMER):
        ours = readers.interface_check(
            tmp_path, _SETTINGS, iface, "json-schema", role, "tally"
        )
        theirs = cli_readers.interface_check(
            tmp_path, _SETTINGS, iface, "json-schema", role, "tally"
        )
        assert ours == theirs
        assert any(not i.ok and "count" in i.item for i in ours)


def _app_spec() -> dict[str, Any]:
    return {
        "openapi": "3.1.0",
        "paths": {
            "/count": {
                "get": {
                    "tags": ["counter"],
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {"schema": {"type": "integer"}}
                            }
                        }
                    },
                }
            }
        },
    }


def _fake_export(
    monkeypatch: pytest.MonkeyPatch, spec: dict[str, Any]
) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(argv: list[str], *a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, json.dumps(spec), "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_interface_check_openapi_provider_runs_the_openapi_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_export(monkeypatch, _app_spec())
    iface = tmp_path / "counter.json"
    iface.write_text(json.dumps(_app_spec()))
    items = readers.interface_check(
        tmp_path, _SETTINGS, iface, "openapi", Role.PROVIDER, "counter"
    )
    assert calls
    assert not [i for i in items if not i.ok]

    other = _app_spec()
    other["paths"]["/extra"] = {"post": {"tags": ["counter"], "responses": {}}}
    _fake_export(monkeypatch, other)
    items = readers.interface_check(
        tmp_path, _SETTINGS, iface, "openapi", Role.PROVIDER, "counter"
    )
    assert [i for i in items if not i.ok]


def test_interface_check_openapi_consumer_is_refused_with_one_item(
    tmp_path: Path,
) -> None:
    iface = tmp_path / "counter.json"
    iface.write_text("{}")
    items = readers.interface_check(
        tmp_path, _SETTINGS, iface, "openapi", Role.CONSUMER, "counter"
    )
    assert len(items) == 1
    assert not items[0].ok
    blob = items[0].item + " " + items[0].fix
    assert (
        "python_service provides openapi interfaces; it does not consume them" in blob
    )
