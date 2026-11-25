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


# --- failure reasons of the export (defensive) -----------------------------------------


def _one_failure(items: list[CheckItem]) -> CheckItem:
    assert len(items) == 1
    assert not items[0].ok
    return items[0]


def test_uv_that_cannot_launch_is_one_failing_item(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **kw: Any) -> None:
        raise FileNotFoundError(2, "No such file or directory", "uv")

    monkeypatch.setattr(subprocess, "run", boom)
    f = env.part / "iface.json"
    f.write_text(json.dumps(_doc({})))
    item = _one_failure(openapi_check.check(env.part, _SETTINGS, f, "counter"))
    assert "uv" in item.item


def test_an_export_that_is_not_json_is_one_failing_item(env: Env) -> None:
    f = env.part / "iface.json"
    f.write_text(json.dumps(_doc({})))
    env.stdout = "Traceback? no, just words"
    _one_failure(openapi_check.check(env.part, _SETTINGS, f, "counter"))


@pytest.mark.parametrize("out", ["[]", '"text"', "3", '{"paths": []}'])
def test_an_export_that_is_not_an_openapi_object_is_one_failing_item(
    env: Env, out: str
) -> None:
    f = env.part / "iface.json"
    f.write_text(json.dumps(_doc({})))
    env.stdout = out
    _one_failure(openapi_check.check(env.part, _SETTINGS, f, "counter"))


# --- bodies one side lacks, field paths, items -----------------------------------------


def _ops(
    env: Env,
    app_op: dict[str, Any],
    iface_op: dict[str, Any],
    app_schemas: dict[str, Any] | None = None,
    iface_schemas: dict[str, Any] | None = None,
) -> list[str]:
    app = _doc({"/x": {"post": app_op}}, app_schemas)
    iface = _doc({"/x": {"post": iface_op}}, iface_schemas)
    return _bad(env.run(app, iface))


def _obj(**props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props}


def test_a_response_schema_only_the_provider_has_is_a_difference(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], responses={"200": _json({"type": "integer"})}),
        _op(["counter"], responses={"200": {"description": "ok"}}),
    )
    assert bad
    assert any("POST /x" in b and "200" in b for b in bad)


def test_a_response_schema_only_the_interface_has_is_a_difference(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], responses={"200": {"description": "ok"}}),
        _op(["counter"], responses={"200": _json({"type": "integer"})}),
    )
    assert bad
    assert any("POST /x" in b for b in bad)


def test_operations_with_no_json_body_on_either_side_have_no_difference(
    env: Env,
) -> None:
    plain = {"200": {"description": "ok"}}
    assert not _ops(
        env, _op(["counter"], responses=plain), _op(["counter"], responses=plain)
    )


def test_a_property_only_the_provider_has_is_reported_with_its_field_path(
    env: Env,
) -> None:
    bad = _ops(
        env,
        _op(["counter"], body=_obj(a={"type": "string"}, b={"type": "string"})),
        _op(["counter"], body=_obj(a={"type": "string"})),
    )
    assert any("body.b" in b for b in bad)


def test_a_nested_difference_is_reported_with_its_full_field_path(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body=_obj(a=_obj(c={"type": "integer"}))),
        _op(["counter"], body=_obj(a=_obj(c={"type": "string"}))),
    )
    assert any("body.a.c" in b for b in bad)


def test_items_declared_by_one_side_only_is_a_difference(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"type": "array", "items": {"type": "integer"}}),
        _op(["counter"], body={"type": "array"}),
    )
    assert any("items" in b for b in bad)
    bad = _ops(
        env,
        _op(["counter"], body={"type": "array"}),
        _op(["counter"], body={"type": "array", "items": {"type": "integer"}}),
    )
    assert any("items" in b for b in bad)


def test_items_that_differ_are_reported_under_the_array_path(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"type": "array", "items": {"type": "integer"}}),
        _op(["counter"], body={"type": "array", "items": {"type": "string"}}),
    )
    assert any("body[]" in b and "type" in b for b in bad)


# --- recursion -------------------------------------------------------------------------


def _node(name: str = "Node", child_ref: str | None = None) -> dict[str, Any]:
    ref = child_ref or f"#/components/schemas/{name}"
    return {
        "type": "object",
        "properties": {"next": {"$ref": ref}, "v": {"type": "integer"}},
    }


def test_a_recursive_ref_is_compared_by_name_and_the_check_ends(env: Env) -> None:
    ref = {"$ref": "#/components/schemas/Node"}
    schemas = {"Node": _node()}
    assert not _ops(
        env,
        _op(["counter"], body=ref),
        _op(["counter"], body=ref),
        schemas,
        copy.deepcopy(schemas),
    )


def test_a_renamed_recursive_model_is_reported(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"$ref": "#/components/schemas/Node"}),
        _op(["counter"], body={"$ref": "#/components/schemas/Tree"}),
        {"Node": _node("Node")},
        {"Tree": _node("Tree")},
    )
    assert any("recursive" in b for b in bad)


def test_a_changed_recursive_model_is_reported(env: Env) -> None:
    other = _node()
    other["properties"]["v"] = {"type": "string"}
    bad = _ops(
        env,
        _op(["counter"], body={"$ref": "#/components/schemas/Node"}),
        _op(["counter"], body={"$ref": "#/components/schemas/Node"}),
        {"Node": _node()},
        {"Node": other},
    )
    assert any("body.v" in b for b in bad)


def test_a_cyclic_ref_chain_is_treated_as_an_empty_schema(env: Env) -> None:
    cyc = {
        "A": {"$ref": "#/components/schemas/B"},
        "B": {"$ref": "#/components/schemas/A"},
    }
    body = {"$ref": "#/components/schemas/A"}
    assert not _ops(
        env,
        _op(["counter"], body=body),
        _op(["counter"], body={}),
        cyc,
    )


@pytest.mark.parametrize(
    "ref",
    ["http://example.com/s.json", "other.json#/x", "#/components/schemas/Missing"],
)
def test_a_non_local_or_unresolvable_ref_is_treated_as_an_empty_schema(
    env: Env, ref: str
) -> None:
    assert not _ops(
        env, _op(["counter"], body={"$ref": ref}), _op(["counter"], body={})
    )


@pytest.mark.parametrize("schema", ["text", 5, ["x"], True])
def test_a_non_object_schema_is_treated_as_an_empty_schema(
    env: Env, schema: Any
) -> None:
    assert not _ops(env, _op(["counter"], body=schema), _op(["counter"], body={}))


# --- variants and nullability ----------------------------------------------------------


@pytest.mark.parametrize("key", ["anyOf", "oneOf", "allOf"])
def test_variants_that_differ_are_reported(env: Env, key: str) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={key: [{"type": "integer"}, {"type": "string"}]}),
        _op(["counter"], body={key: [{"type": "integer"}, {"type": "boolean"}]}),
    )
    assert any("variants differ" in b for b in bad)


def test_equal_variants_have_no_difference(env: Env) -> None:
    body = {"anyOf": [{"type": "integer"}, {"type": "string"}]}
    assert not _ops(
        env, _op(["counter"], body=body), _op(["counter"], body=copy.deepcopy(body))
    )


def test_variants_only_one_side_has_are_reported(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"oneOf": [{"type": "integer"}, {"type": "string"}]}),
        _op(["counter"], body={}),
    )
    assert any("variants differ" in b for b in bad)


def test_a_one_item_all_of_equals_its_member(env: Env) -> None:
    assert not _ops(
        env,
        _op(["counter"], body={"allOf": [{"type": "integer"}]}),
        _op(["counter"], body={"type": "integer"}),
    )


def test_a_one_item_all_of_that_wraps_a_ref_equals_the_model(env: Env) -> None:
    schemas = {"M": _obj(a={"type": "string"})}
    assert not _ops(
        env,
        _op(["counter"], body={"allOf": [{"$ref": "#/components/schemas/M"}]}),
        _op(["counter"], body={"$ref": "#/components/schemas/M"}),
        schemas,
        copy.deepcopy(schemas),
    )


def test_a_one_item_all_of_still_differs_from_another_type(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"allOf": [{"type": "integer"}]}),
        _op(["counter"], body={"type": "string"}),
    )
    assert bad


def test_a_31_type_list_with_null_equals_any_of_with_null(env: Env) -> None:
    assert not _ops(
        env,
        _op(["counter"], body={"type": ["string", "null"]}),
        _op(["counter"], body={"anyOf": [{"type": "string"}, {"type": "null"}]}),
    )


def test_a_31_type_list_with_null_equals_30_nullable(env: Env) -> None:
    assert not _ops(
        env,
        _op(["counter"], body={"type": ["integer", "null"]}),
        _op(["counter"], body={"type": "integer", "nullable": True}),
    )


def test_nullability_that_differs_is_reported(env: Env) -> None:
    bad = _ops(
        env,
        _op(["counter"], body={"type": ["integer", "null"]}),
        _op(["counter"], body={"type": "integer"}),
    )
    assert any("nullab" in b for b in bad)


def test_a_type_list_of_several_types_is_compared_as_a_set(env: Env) -> None:
    assert not _ops(
        env,
        _op(["counter"], body={"type": ["string", "integer"]}),
        _op(["counter"], body={"type": ["integer", "string"]}),
    )


# --- malformed documents are skipped, never crash --------------------------------------


@pytest.mark.parametrize(
    "paths",
    [
        {"/x": "text"},
        {"/x": ["post"]},
        {"/x": {"post": "text"}},
        {"/x": {"post": {"tags": ["counter"], "responses": "text"}}},
        {"/x": {"post": {"tags": ["counter"], "responses": {"200": "text"}}}},
        {
            "/x": {
                "post": {"tags": ["counter"], "responses": {"200": {"content": "text"}}}
            }
        },
        {
            "/x": {
                "post": {
                    "tags": ["counter"],
                    "responses": {"200": {"content": {"application/json": "text"}}},
                }
            }
        },
        {"/x": {"post": {"tags": ["counter"], "requestBody": "text", "responses": {}}}},
        {
            "/x": {
                "post": {
                    "tags": ["counter"],
                    "requestBody": {"content": []},
                    "responses": {},
                }
            }
        },
        {"/x": {"post": {"tags": "counter", "responses": {}}}},
    ],
)
def test_malformed_parts_of_the_export_are_skipped_without_a_crash(
    env: Env, paths: dict[str, Any]
) -> None:
    items = env.run({"openapi": "3.1.0", "paths": paths}, _doc({}))
    assert isinstance(items, list)
    assert items


def test_malformed_parts_of_the_interface_are_skipped_without_a_crash(env: Env) -> None:
    items = env.run(
        _doc({}),
        _doc({"/x": "text", "/y": {"get": "text"}, "/z": {"get": {"responses": []}}}),
    )
    assert isinstance(items, list)


def test_a_non_object_requestbody_holder_compares_as_having_no_json_body(
    env: Env,
) -> None:
    app = {"post": {"tags": ["counter"], "requestBody": "text", "responses": {}}}
    iface = {"post": {"tags": ["counter"], "requestBody": ["x"], "responses": {}}}
    assert not _bad(env.run(_doc({"/x": app}), _doc({"/x": iface})))


@pytest.mark.parametrize(
    "responses",
    [
        "text",
        {"200": "text"},
        {"200": {"content": "text"}},
        {"200": {"content": {"application/json": "text"}}},
    ],
)
def test_a_malformed_provider_response_never_crashes_against_a_declared_one(
    env: Env, responses: Any
) -> None:
    app = {"post": {"tags": ["counter"], "responses": responses}}
    iface = {
        "post": {"tags": ["counter"], "responses": {"200": _json({"type": "integer"})}}
    }
    items = env.run(_doc({"/x": app}), _doc({"/x": iface}))
    assert _bad(items)


def test_an_export_without_paths_has_no_operations(env: Env) -> None:
    iface = _doc({"/x": {"get": _op(["counter"])}})
    bad = _bad(env.run({"openapi": "3.1.0"}, iface))
    assert any("GET /x" in b for b in bad)
