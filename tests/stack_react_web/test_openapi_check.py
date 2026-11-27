"""Tests for `react_web/openapi_check.py`.

Choices where the spec is open:
- Entry point: `interface_check(part_root, settings, interface, module) -> list[CheckItem]`.
- `openapi-typescript` runs through `subprocess.run(argv, ...)` (looked up on the `subprocess`
  module at call time), with `cwd=part_root` and an argv holding `npx`, `--no-install`,
  `openapi-typescript`, the interface file, and the output file after `-o` (or `--output`).
  The fake writes the generated text to that output file.
- Source folder comes from the `source_dir` setting. Generated types live in
  `<source_dir>/Modules/<module>/Contracts/<interface stem>.openapi.ts`.
- Test files are `*.test.ts`, `*.test.tsx` and `*.spec.ts` (the stack's test_glob).
- A problem is found by its text in a failing item's `item` + `fix`; a clean module has no
  failing item.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.stack_react_web.react_web import openapi_check
from bull.Modules.stacks.Contracts import CheckItem

_GENERATED = "export interface paths { '/count': {} }\n"
_IFACE = {
    "openapi": "3.1.0",
    "paths": {
        "/count": {
            "get": {"responses": {"200": {}}},
            "post": {"responses": {"200": {}}},
        },
        "/items/{id}": {"put": {"responses": {"200": {}}}},
    },
}


class Env:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.part = tmp_path
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.generated = _GENERATED
        monkeypatch.setattr(subprocess, "run", self._run)

    def _run(
        self, argv: list[str], *a: Any, **kw: Any
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(argv), kw))
        for flag in ("-o", "--output"):
            if flag in argv:
                Path(argv[argv.index(flag) + 1]).write_text(self.generated)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def iface(self, doc: object = _IFACE, name: str = "tally-api.json") -> Path:
        f = self.part / "interfaces" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(doc if isinstance(doc, str) else json.dumps(doc))
        return f

    def types(
        self,
        text: str = _GENERATED,
        module: str = "board",
        stem: str = "tally-api",
        source_dir: str = "src",
    ) -> Path:
        f = (
            self.part
            / source_dir
            / "Modules"
            / module
            / "Contracts"
            / f"{stem}.openapi.ts"
        )
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def source(
        self, rel: str, text: str, module: str = "board", source_dir: str = "src"
    ) -> Path:
        f = self.part / source_dir / "Modules" / module / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def run(
        self,
        iface: Path | None = None,
        module: str = "board",
        settings: dict[str, object] | None = None,
    ) -> list[CheckItem]:
        return openapi_check.interface_check(
            self.part,
            {"source_dir": "src"} if settings is None else settings,
            iface if iface is not None else self.iface(),
            module,
        )


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    return Env(tmp_path, monkeypatch)


def _bad(items: list[CheckItem]) -> list[str]:
    return [f"{i.item} {i.fix}" for i in items if not i.ok]


# --- generated types -------------------------------------------------------------------


def test_clean_module_has_no_failing_item(env: Env) -> None:
    env.types()
    env.source("Views/Board.tsx", 'client.GET("/count");\n')
    items = env.run()
    assert items and all(i.ok for i in items)


def test_runs_openapi_typescript_through_npx_no_install_in_the_part_root(
    env: Env,
) -> None:
    env.types()
    f = env.iface()
    env.run(f)
    argv, kw = env.calls[0]
    assert argv[0] == "npx"
    assert "--no-install" in argv
    assert "openapi-typescript" in argv
    assert str(f) in argv
    assert Path(kw["cwd"]) == env.part


def test_generates_into_a_temporary_file_not_the_committed_one(env: Env) -> None:
    committed = env.types()
    env.run()
    argv, _ = env.calls[0]
    out = Path(argv[argv.index("-o" if "-o" in argv else "--output") + 1])
    assert out != committed
    assert committed.read_text() == _GENERATED


def test_differing_generated_types_is_a_failing_item_naming_the_file(env: Env) -> None:
    committed = env.types("export interface paths {}\n")
    bad = _bad(env.run())
    assert len(bad) == 1
    assert "generated types" in bad[0]
    assert committed.name in bad[0]
    assert "differ from the interface file" in bad[0]
    assert "regenerate them with `npm run gen:api`" in bad[0]


def test_missing_generated_types_is_a_failing_item_naming_the_file(env: Env) -> None:
    bad = _bad(env.run())
    assert len(bad) == 1
    assert "tally-api.openapi.ts" in bad[0]


def test_generated_types_path_uses_the_interface_file_stem(env: Env) -> None:
    f = env.iface(name="other-api.json")
    env.types(stem="tally-api")  # wrong stem: the other file is the one expected
    bad = _bad(env.run(f))
    assert len(bad) == 1
    assert "other-api.openapi.ts" in bad[0]


def test_generated_types_path_follows_the_module_name(env: Env) -> None:
    env.types(module="board")
    bad = _bad(env.run(module="stats"))
    assert len(bad) == 1
    assert "stats" in bad[0]


def test_generated_types_path_follows_the_source_dir_setting(env: Env) -> None:
    env.types(source_dir="web/src")
    assert not _bad(env.run(settings={"source_dir": "web/src"}))
    bad = _bad(env.run(settings={"source_dir": "src"}))
    assert len(bad) == 1


# --- client calls ----------------------------------------------------------------------


def test_undeclared_call_is_a_failing_item(env: Env) -> None:
    env.types()
    env.source("api.ts", 'client.DELETE("/counts");\n')
    bad = _bad(env.run())
    assert len(bad) == 1
    assert "calls `DELETE /counts`, which the interface doesn't declare" in bad[0]


def test_declared_calls_produce_nothing(env: Env) -> None:
    env.types()
    env.source(
        "api.ts",
        'client.GET("/count"); client.POST("/count", {});\n'
        'client.PUT("/items/{id}", {});\n',
    )
    assert not _bad(env.run())


def test_right_path_with_wrong_method_is_undeclared(env: Env) -> None:
    env.types()
    env.source("api.ts", 'client.PATCH("/count", {});\n')
    bad = _bad(env.run())
    assert len(bad) == 1
    assert "`PATCH /count`" in bad[0]


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_each_of_the_five_methods_is_scanned(env: Env, method: str) -> None:
    env.types()
    env.source("api.ts", f'client.{method}("/nope");\n')
    bad = _bad(env.run())
    assert len(bad) == 1
    assert f"`{method} /nope`" in bad[0]


@pytest.mark.parametrize(
    "call",
    [
        "client.GET('/nope')",
        'client.GET("/nope")',
        "client.GET(`/nope`)",
        'client.GET(\n    "/nope",\n  )',
        "client.GET(  \n\t'/nope'\n)",
    ],
)
def test_string_literal_quote_styles_and_whitespace_are_scanned(
    env: Env, call: str
) -> None:
    env.types()
    env.source("api.tsx", f"export const f = () => {call};\n")
    bad = _bad(env.run())
    assert len(bad) == 1
    assert "`GET /nope`" in bad[0]


def test_backtick_path_with_interpolation_is_not_scanned(env: Env) -> None:
    env.types()
    env.source("api.ts", "client.GET(`/items/${id}`);\n")
    assert not _bad(env.run())


def test_lowercase_and_other_method_names_are_ignored(env: Env) -> None:
    env.types()
    env.source(
        "api.ts",
        'map.get("/nope"); axios.post("/nope"); client.OPTIONS("/nope");\n',
    )
    assert not _bad(env.run())


@pytest.mark.parametrize(
    "name", ["api.test.ts", "Board.test.tsx", "api.spec.ts", "Views/Board.test.tsx"]
)
def test_calls_in_test_files_are_ignored(env: Env, name: str) -> None:
    env.types()
    env.source(name, 'client.DELETE("/counts");\n')
    assert not _bad(env.run())


def test_calls_in_nested_non_test_sources_are_scanned(env: Env) -> None:
    env.types()
    env.source("Views/deep/Board.tsx", 'client.DELETE("/counts");\n')
    bad = _bad(env.run())
    assert len(bad) == 1


def test_calls_in_other_modules_are_not_scanned(env: Env) -> None:
    env.types()
    env.source("api.ts", 'client.DELETE("/counts");\n', module="stats")
    assert not _bad(env.run())


def test_each_undeclared_call_is_listed_once_per_method_and_path(env: Env) -> None:
    env.types()
    env.source("a.ts", 'client.DELETE("/counts"); client.GET("/other");\n')
    env.source("b.ts", 'client.POST("/other");\n')
    bad = _bad(env.run())
    assert len(bad) == 3
    text = "\n".join(bad)
    for call in ("`DELETE /counts`", "`GET /other`", "`POST /other`"):
        assert call in text


# --- the interface file ----------------------------------------------------------------


@pytest.mark.parametrize(
    "doc",
    ["not json at all {", "[1, 2]", json.dumps({"openapi": "3.1.0"}), ""],
)
def test_unreadable_or_pathless_interface_is_exactly_one_fix_item(
    env: Env, doc: str
) -> None:
    env.types()
    env.source("api.ts", 'client.DELETE("/counts");\n')
    f = env.iface(doc)
    items = env.run(f)
    assert len(items) == 1
    assert not items[0].ok
    assert "fix the interface file" in f"{items[0].item} {items[0].fix}"


def test_missing_interface_file_is_exactly_one_failing_item(env: Env) -> None:
    items = env.run(env.part / "interfaces" / "gone.json")
    assert len(items) == 1
    assert not items[0].ok


# --- newly specified: an unreadable source is a failing item --------------------------------


def test_unreadable_module_source_is_a_failing_item_naming_the_file(env: Env) -> None:
    env.types()
    src = env.source("api.ts", 'client.GET("/count");\n')
    src.chmod(0)
    try:
        bad = _bad(env.run())
    finally:
        src.chmod(0o644)
    assert len(bad) == 1
    assert "can't read" in bad[0]
    assert "api.ts" in bad[0]
    assert "to check its client calls" in bad[0]


def test_one_unreadable_source_does_not_hide_an_undeclared_call_elsewhere(
    env: Env,
) -> None:
    env.types()
    broken = env.source("a.ts", 'client.GET("/count");\n')
    env.source("b.ts", 'client.DELETE("/counts");\n')
    broken.chmod(0)
    try:
        bad = _bad(env.run())
    finally:
        broken.chmod(0o644)
    assert any("can't read" in b for b in bad)
    assert any("DELETE /counts" in b for b in bad)


# --- error handling -------------------------------------------------------------------------


def test_committed_types_that_cannot_be_read_give_a_failing_item_with_the_fix(
    env: Env,
) -> None:
    types = env.types()
    types.chmod(0)
    try:
        bad = _bad(env.run())
    finally:
        types.chmod(0o644)
    assert bad
    assert any("npm run gen:api" in b for b in bad)


def test_npx_that_cannot_run_gives_one_failing_item_naming_the_interface(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.types()
    iface = env.iface()

    def boom(*a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, "No such file or directory", "npx")

    monkeypatch.setattr(subprocess, "run", boom)
    items = env.run(iface)
    assert len(items) == 1
    assert not items[0].ok
    assert "generate types from" in items[0].item
    assert iface.name in items[0].item


def test_openapi_typescript_failure_shows_the_last_stderr_line(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.types()

    def fail(argv: list[str], *a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, "", "warning\nboom: bad schema\n")

    monkeypatch.setattr(subprocess, "run", fail)
    items = env.run()
    assert len(items) == 1
    assert not items[0].ok
    assert "generate types from" in items[0].item
    assert "boom: bad schema" in items[0].item
    assert "warning" not in items[0].item


def test_openapi_typescript_failure_without_stderr_shows_the_exit_code(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.types()

    def fail(argv: list[str], *a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 7, "", "")

    monkeypatch.setattr(subprocess, "run", fail)
    items = env.run()
    assert len(items) == 1
    assert not items[0].ok
    assert "generate types from" in items[0].item
    assert "7" in items[0].item


def test_openapi_typescript_that_writes_no_output_gives_one_failing_item(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.types()

    def quiet(argv: list[str], *a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", quiet)
    items = env.run()
    assert len(items) == 1
    assert not items[0].ok
    assert "generate types from" in items[0].item


def test_a_generated_types_path_outside_the_part_root_is_shown_in_full(
    env: Env, tmp_path_factory: pytest.TempPathFactory
) -> None:
    other = tmp_path_factory.mktemp("elsewhere")
    types = other / "Modules" / "board" / "Contracts" / "tally-api.openapi.ts"
    types.parent.mkdir(parents=True)
    types.write_text("export interface paths { '/other': {} }\n")
    items = env.run(settings={"source_dir": str(other)})
    differ = [i for i in items if not i.ok]
    assert differ
    assert any(str(types) in f"{i.item} {i.fix}" for i in differ)
