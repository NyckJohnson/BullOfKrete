"""Tests for `python_service/openapi_check.py`.

Interface chosen where the spec is open:
`openapi_check.check(part_root, settings, interface, module) -> list[CheckItem]`. The app's
OpenAPI is exported by calling `subprocess.run(argv, ...)` (looked up on the `subprocess` module
at call time) with `argv` starting `["uv", "run", "python", "-c", ...]`, `cwd=part_root`, and the
`asgi_app` setting (default `myapp.main:app`) somewhere in the argv; its JSON is read from the
completed process's stdout, and a non-zero return code is a failed export (stderr's last line
goes in the item). Tests fake `subprocess.run`. A difference is found by its text in a failing
item's `item` + `fix`.
"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from bull.Modules.stack_python_cli.python_service import openapi_check

from bull.Modules.stacks.Contracts import CheckItem

_SETTINGS = {"asgi_app": "svc.web:app"}


def _json(schema: dict[str, Any]) -> dict[str, Any]:
    return {"content": {"application/json": {"schema": schema}}}


def _op(
    tags: list[str] | None = None,
    body: dict[str, Any] | None = None,
    responses: dict[str, dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    op: dict[str, Any] = {"responses": responses or {"200": _json({"type": "integer"})}}
    if tags is not None:
        op["tags"] = tags
    if body is not None:
        op["requestBody"] = _json(body)
    op.update(extra)
    return op


def _doc(
    paths: dict[str, dict[str, Any]], schemas: dict[str, Any] | None = None
) -> dict[str, Any]:
    doc: dict[str, Any] = {"openapi": "3.1.0", "paths": paths}
    if schemas is not None:
        doc["components"] = {"schemas": schemas}
    return doc


class Env:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.part = tmp_path
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.stdout = "{}"
        self.stderr = ""
        self.code = 0
        monkeypatch.setattr(subprocess, "run", self._run)

    def _run(
        self, argv: list[str], *a: Any, **kw: Any
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)

    def run(
        self,
        app: dict[str, Any],
        iface: dict[str, Any] | str,
        module: str = "counter",
        settings: dict[str, object] | None = None,
    ) -> list[CheckItem]:
        self.stdout = json.dumps(app)
        f = self.part / "iface.json"
        f.write_text(iface if isinstance(iface, str) else json.dumps(iface))
        return openapi_check.check(
            self.part, _SETTINGS if settings is None else settings, f, module
        )


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    return Env(tmp_path, monkeypatch)


def _bad(items: list[CheckItem]) -> list[str]:
    return [f"{i.item} {i.fix}" for i in items if not i.ok]


# --- export ----------------------------------------------------------------------------


def test_export_runs_uv_run_python_in_the_part_root_with_the_asgi_app(
    env: Env,
) -> None:
    doc = _doc({"/count": {"get": _op(["counter"])}})
    env.run(doc, doc)
    argv, kw = env.calls[0]
    assert argv[:4] == ["uv", "run", "python", "-c"]
    assert "svc.web" in " ".join(argv)
    assert Path(kw["cwd"]) == env.part


def test_export_uses_myapp_main_app_by_default(env: Env) -> None:
    doc = _doc({"/count": {"get": _op(["counter"])}})
    env.run(doc, doc, settings={})
    assert "myapp.main" in " ".join(env.calls[0][0])


def test_failed_export_is_one_failing_item_with_the_errors_last_line(env: Env) -> None:
    env.code = 1
    env.stderr = (
        "Traceback (most recent call last):\n  File x\nImportError: cannot import app\n"
    )
    f = env.part / "iface.json"
    f.write_text(json.dumps(_doc({"/count": {"get": _op(["counter"])}})))
    items = openapi_check.check(env.part, _SETTINGS, f, "counter")
    bad = _bad(items)
    assert len(bad) == 1
    assert "ImportError: cannot import app" in bad[0]
    assert "Traceback" not in bad[0]


# --- operations ------------------------------------------------------------------------


def test_matching_provider_and_interface_pass(env: Env) -> None:
    doc = _doc({"/count": {"get": _op(["counter"])}})
    assert _bad(env.run(doc, copy.deepcopy(doc))) == []


def test_only_operations_tagged_with_the_module_are_compared(env: Env) -> None:
    app = _doc(
        {
            "/count": {"get": _op(["counter"])},
            "/other": {"get": _op(["other"]), "post": _op()},
        }
    )
    iface = _doc({"/count": {"get": _op(["counter"])}})
    assert _bad(env.run(app, iface)) == []


def test_operation_with_several_tags_belongs_to_each_tagged_module(env: Env) -> None:
    app = _doc({"/count": {"get": _op(["x", "counter"])}})
    iface = _doc({"/count": {"get": _op(["counter"])}})
    assert _bad(env.run(app, iface)) == []


def test_provider_operation_missing_from_interface_is_reported(env: Env) -> None:
    app = _doc({"/count": {"get": _op(["counter"])}, "/x": {"post": _op(["counter"])}})
    iface = _doc({"/count": {"get": _op(["counter"])}})
    bad = _bad(env.run(app, iface))
    assert len(bad) == 1
    assert "provider has `POST /x` not in the interface" in bad[0]


def test_interface_operation_missing_from_provider_is_reported(env: Env) -> None:
    app = _doc({"/count": {"get": _op(["counter"])}})
    iface = _doc({"/count": {"get": _op(["counter"])}, "/y": {"get": _op()}})
    bad = _bad(env.run(app, iface))
    assert len(bad) == 1
    assert "interface declares `GET /y`; the provider has no such route" in bad[0]


def test_same_path_with_a_different_method_is_both_differences(env: Env) -> None:
    app = _doc({"/count": {"put": _op(["counter"])}})
    iface = _doc({"/count": {"get": _op()}})
    bad = " | ".join(_bad(env.run(app, iface)))
    assert "provider has `PUT /count` not in the interface" in bad
    assert "interface declares `GET /count`; the provider has no such route" in bad


def test_untagged_provider_operations_do_not_count(env: Env) -> None:
    app = _doc({"/count": {"get": _op(["counter"])}, "/loose": {"get": _op()}})
    iface = _doc({"/count": {"get": _op()}})
    assert _bad(env.run(app, iface)) == []


# --- schemas ---------------------------------------------------------------------------


def _pair(
    app_schema: dict[str, Any],
    iface_schema: dict[str, Any],
    where: str = "response",
) -> tuple[dict[str, Any], dict[str, Any]]:
    def build(schema: dict[str, Any]) -> dict[str, Any]:
        if where == "request":
            return _doc({"/x": {"post": _op(["counter"], body=schema)}})
        return _doc({"/x": {"get": _op(["counter"], responses={"200": _json(schema)})}})

    return build(app_schema), build(iface_schema)


@pytest.mark.parametrize("where", ["request", "response"])
def test_equal_object_schemas_pass(env: Env, where: str) -> None:
    schema = {
        "type": "object",
        "properties": {
            "total": {"type": "integer"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["total"],
    }
    app, iface = _pair(schema, copy.deepcopy(schema), where)
    assert _bad(env.run(app, iface)) == []


@pytest.mark.parametrize("where", ["request", "response"])
def test_property_type_difference_is_one_item_naming_operation_and_field(
    env: Env, where: str
) -> None:
    app, iface = _pair(
        {"type": "object", "properties": {"total": {"type": "integer"}}},
        {"type": "object", "properties": {"total": {"type": "string"}}},
        where,
    )
    bad = _bad(env.run(app, iface))
    assert len(bad) == 1
    method = "POST" if where == "request" else "GET"
    assert f"{method} /x" in bad[0]
    assert "total" in bad[0]


def test_missing_property_is_reported(env: Env) -> None:
    app, iface = _pair(
        {"type": "object", "properties": {"a": {"type": "integer"}}},
        {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        },
    )
    bad = _bad(env.run(app, iface))
    assert bad
    assert any("b" in b for b in bad)


def test_required_difference_is_reported(env: Env) -> None:
    props = {"a": {"type": "integer"}}
    app, iface = _pair(
        {"type": "object", "properties": props, "required": ["a"]},
        {"type": "object", "properties": props},
    )
    assert _bad(env.run(app, iface))


def test_items_difference_is_reported(env: Env) -> None:
    app, iface = _pair(
        {"type": "array", "items": {"type": "integer"}},
        {"type": "array", "items": {"type": "string"}},
    )
    assert _bad(env.run(app, iface))


def test_enum_difference_is_reported(env: Env) -> None:
    app, iface = _pair(
        {"type": "string", "enum": ["a", "b"]},
        {"type": "string", "enum": ["a", "c"]},
    )
    assert _bad(env.run(app, iface))


def test_format_difference_is_reported(env: Env) -> None:
    app, iface = _pair({"type": "string", "format": "date-time"}, {"type": "string"})
    assert _bad(env.run(app, iface))


def test_nullability_anyof_null_equals_3_0_nullable(env: Env) -> None:
    app, iface = _pair(
        {"anyOf": [{"type": "string"}, {"type": "null"}]},
        {"type": "string", "nullable": True},
    )
    assert _bad(env.run(app, iface)) == []


def test_nullable_versus_not_nullable_is_reported(env: Env) -> None:
    app, iface = _pair(
        {"anyOf": [{"type": "string"}, {"type": "null"}]}, {"type": "string"}
    )
    assert _bad(env.run(app, iface))


def test_refs_resolve_within_each_document(env: Env) -> None:
    model = {"type": "object", "properties": {"n": {"type": "integer"}}}
    app = _doc(
        {
            "/x": {
                "get": _op(
                    ["counter"],
                    responses={"200": _json({"$ref": "#/components/schemas/Count"})},
                )
            }
        },
        {"Count": model},
    )
    iface = _doc(
        {
            "/x": {
                "get": _op(["counter"], responses={"200": _json(copy.deepcopy(model))})
            }
        }
    )
    assert _bad(env.run(app, iface)) == []
    iface_ref = _doc(
        {
            "/x": {
                "get": _op(
                    ["counter"],
                    responses={"200": _json({"$ref": "#/components/schemas/Other"})},
                )
            }
        },
        {"Other": {"type": "object", "properties": {"n": {"type": "string"}}}},
    )
    assert _bad(env.run(app, iface_ref))


def test_request_body_present_on_one_side_only_is_reported(env: Env) -> None:
    app = _doc({"/x": {"post": _op(["counter"], body={"type": "object"})}})
    iface = _doc({"/x": {"post": _op(["counter"])}})
    assert _bad(env.run(app, iface))


def test_declared_response_status_missing_from_provider_is_reported(env: Env) -> None:
    app = _doc({"/x": {"get": _op(["counter"])}})
    iface = _doc(
        {
            "/x": {
                "get": _op(
                    ["counter"],
                    responses={
                        "200": _json({"type": "integer"}),
                        "404": _json({"type": "object"}),
                    },
                )
            }
        }
    )
    bad = _bad(env.run(app, iface))
    assert bad
    assert any("404" in b for b in bad)


def test_response_schema_difference_is_attributed_to_its_status(env: Env) -> None:
    app = _doc(
        {
            "/x": {
                "get": _op(
                    ["counter"],
                    responses={
                        "200": _json({"type": "integer"}),
                        "404": _json({"type": "string"}),
                    },
                )
            }
        }
    )
    iface = copy.deepcopy(app)
    iface["paths"]["/x"]["get"]["responses"]["404"] = _json({"type": "integer"})
    bad = _bad(env.run(app, iface))
    assert len(bad) == 1
    assert "404" in bad[0]


# --- ignored fields --------------------------------------------------------------------


def test_titles_descriptions_examples_and_operation_ids_are_ignored(env: Env) -> None:
    app = _doc(
        {
            "/x": {
                "get": _op(
                    ["counter"],
                    responses={
                        "200": _json(
                            {
                                "type": "integer",
                                "title": "Count",
                                "description": "the count",
                                "examples": [1],
                                "example": 1,
                            }
                        )
                    },
                    operationId="get_x_x_get",
                    summary="Get x",
                )
            }
        }
    )
    iface = _doc({"/x": {"get": _op(["counter"], operationId="getX")}})
    assert _bad(env.run(app, iface)) == []


def test_fastapis_automatic_422_and_validation_schemas_are_ignored(env: Env) -> None:
    validation = {
        "HTTPValidationError": {
            "type": "object",
            "properties": {
                "detail": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/ValidationError"},
                }
            },
        },
        "ValidationError": {
            "type": "object",
            "properties": {"msg": {"type": "string"}},
        },
    }
    app = _doc(
        {
            "/x": {
                "post": _op(
                    ["counter"],
                    body={"type": "object"},
                    responses={
                        "200": _json({"type": "integer"}),
                        "422": _json(
                            {"$ref": "#/components/schemas/HTTPValidationError"}
                        ),
                    },
                )
            }
        },
        validation,
    )
    iface = _doc({"/x": {"post": _op(["counter"], body={"type": "object"})}})
    assert _bad(env.run(app, iface)) == []


# --- the interface file ----------------------------------------------------------------


@pytest.mark.parametrize("text", ["not json {", "", "[]", '{"openapi": "3.0.0"}'])
def test_unreadable_or_pathless_interface_file_is_one_fix_the_interface_item(
    env: Env, text: str
) -> None:
    app = _doc({"/count": {"get": _op(["counter"])}})
    bad = _bad(env.run(app, text))
    assert len(bad) == 1
    assert "fix the interface file" in bad[0]


def test_missing_interface_file_is_one_fix_the_interface_item(env: Env) -> None:
    env.stdout = json.dumps(_doc({}))
    items = openapi_check.check(env.part, _SETTINGS, env.part / "nope.json", "counter")
    bad = _bad(items)
    assert len(bad) == 1
    assert "fix the interface file" in bad[0]
