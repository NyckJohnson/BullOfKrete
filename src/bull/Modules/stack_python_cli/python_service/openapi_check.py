"""The `openapi` provider check: the app's generated OpenAPI against an interface file.

Stdlib only (plus bull's `CheckItem`): it runs on bull's interpreter. The app's OpenAPI document is
exported by running `uv run python -c <code> <asgi_app>` in the part root, which imports the
FastAPI object and prints `app.openapi()` as JSON. The provider module's operations are the ones
tagged with the module's name (each module's `APIRouter(tags=["<module>"])`); every operation in
the interface file counts.

Compared: the set of `(method, path)` both ways; per common operation, the JSON request body
schema and the JSON body schema of each response status code the interface declares. Schemas are compared after resolving
`$ref`s within their own document, on `type`, `properties`, `required`, `items`, `enum`, `format`
and nullability (`anyOf` with `{"type": "null"}`, a `"null"` in a `type` list, or 3.0's
`nullable`). Titles, descriptions, examples, `operationId` and the like are ignored, as is
FastAPI's automatic `422` response (and so its validation schemas) on either side. An empty
`required` list counts as no `required`. Each difference is one
failing item naming the operation and the field path.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bull.Modules.stacks.Contracts import CheckItem

DEFAULT_ASGI_APP = "myapp.main:app"
"""The manifest's default `asgi_app` setting (`stack.toml`)."""

_EXPORT = (
    "import importlib, json, sys; m, _, a = sys.argv[1].partition(':'); "
    "print(json.dumps(getattr(importlib.import_module(m), a).openapi()))"
)
"""`python -c` code printing the OpenAPI of the `module:attribute` given as its argument."""
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_JSON = "application/json"
_AUTOMATIC_STATUS = "422"
_INTERFACE_FIX = (
    "fix the interface file: it must be OpenAPI 3.x JSON with a `paths` object"
)
_ROUTE_FIX = (
    "make the provider's routes and the interface file agree "
    "(changing the interface file is a contract change that needs approval)"
)
_SCHEMA_FIX = (
    "make the provider's pydantic models and the interface file agree "
    "(changing the interface file is a contract change that needs approval)"
)

_Op = tuple[str, str]
"""(METHOD, path) of one operation."""


def asgi_app(settings: Mapping[str, object]) -> str:
    """The `asgi_app` setting, or `myapp.main:app` when it is unset or not a string."""
    value = settings.get("asgi_app")
    return value if isinstance(value, str) and value else DEFAULT_ASGI_APP


def check(
    part_root: Path,
    settings: Mapping[str, object],
    interface: Path,
    module: str,
) -> list[CheckItem]:
    """Compare the provider module's operations with the interface file.

    An interface file that isn't readable JSON or has no `paths` object is one failing item
    ("fix the interface file"); a failed export is one failing item with the error's last line.
    Otherwise one failing item per difference, or one passing item when there is none.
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
    app = asgi_app(settings)
    exported = _export(part_root, app)
    if isinstance(exported, str):
        return [
            CheckItem(
                ok=False,
                item=f"export the provider's OpenAPI from `{app}`: {exported}",
                fix="make the app importable (`uv sync`, the asgi_app setting) "
                "and its OpenAPI generation work",
            )
        ]
    items = _compare(exported, doc, module)
    if not items:
        return [
            CheckItem(
                ok=True,
                item=f"provider `{module}` matches the interface {interface.name}",
                fix="",
            )
        ]
    return items


# --- input -------------------------------------------------------------------------------


def _read_interface(path: Path) -> dict[str, Any] | None:
    """The interface file as an OpenAPI document; None if unreadable or without `paths`."""
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("paths"), dict):
        return None
    return data


def _export(part_root: Path, app: str) -> dict[str, Any] | str:
    """The app's OpenAPI document, or the reason the export failed."""
    try:
        done = subprocess.run(
            ["uv", "run", "python", "-c", _EXPORT, app],
            cwd=part_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return f"can't run `uv` ({exc.strerror or exc})"
    if done.returncode != 0:
        lines = [line for line in (done.stderr or "").splitlines() if line.strip()]
        return lines[-1].strip() if lines else f"exit code {done.returncode}"
    try:
        data = json.loads(done.stdout)
    except json.JSONDecodeError:
        return "the export did not print JSON"
    if not isinstance(data, dict) or not isinstance(data.get("paths", {}), dict):
        return "the export is not an OpenAPI document"
    return data


# --- operations --------------------------------------------------------------------------


def _operations(doc: dict[str, Any], tag: str | None) -> dict[_Op, dict[str, Any]]:
    """The document's operations, only those tagged `tag` when it is given."""
    out: dict[_Op, dict[str, Any]] = {}
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        return out
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method in _METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            tags = op.get("tags")
            if tag is not None and not (isinstance(tags, list) and tag in tags):
                continue
            out[(method.upper(), str(path))] = op
    return out


def _name(op: _Op) -> str:
    return f"{op[0]} {op[1]}"


def _compare(
    app: dict[str, Any], iface: dict[str, Any], module: str
) -> list[CheckItem]:
    provided = _operations(app, module)
    declared = _operations(iface, None)
    items: list[CheckItem] = []
    for op in sorted(provided.keys() - declared.keys()):
        items.append(
            CheckItem(
                ok=False,
                item=f"provider has `{_name(op)}` not in the interface",
                fix=_ROUTE_FIX,
            )
        )
    for op in sorted(declared.keys() - provided.keys()):
        items.append(
            CheckItem(
                ok=False,
                item=f"interface declares `{_name(op)}`; the provider has no such route",
                fix=_ROUTE_FIX,
            )
        )
    for op in sorted(provided.keys() & declared.keys()):
        for where, message in _compare_operation(
            app, provided[op], iface, declared[op]
        ):
            items.append(
                CheckItem(
                    ok=False, item=f"`{_name(op)}` {where}: {message}", fix=_SCHEMA_FIX
                )
            )
    return items


_Missing = object()
"""Marks a body that one side doesn't have at all."""


def _json_schema(holder: object) -> object:
    """The JSON schema under `content.application/json.schema`; None when there's no JSON body."""
    if not isinstance(holder, dict):
        return None
    content = holder.get("content")
    if not isinstance(content, dict):
        return None
    media = content.get(_JSON)
    if not isinstance(media, dict):
        return None
    return media.get("schema", {})


def _compare_operation(
    app: dict[str, Any],
    app_op: dict[str, Any],
    iface: dict[str, Any],
    iface_op: dict[str, Any],
) -> list[tuple[str, str]]:
    """(where, message) for each difference in one operation's bodies."""
    out: list[tuple[str, str]] = []
    app_body = app_op.get("requestBody", _Missing)
    iface_body = iface_op.get("requestBody", _Missing)
    if (app_body is _Missing) != (iface_body is _Missing):
        side = "provider" if app_body is not _Missing else "interface"
        out.append(("request body", f"only the {side} has one"))
    elif app_body is not _Missing:
        out.extend(
            _compare_bodies(
                "request body",
                app,
                _json_schema(_resolve(app, app_body)),
                iface,
                _json_schema(_resolve(iface, iface_body)),
            )
        )

    app_responses = _responses(app, app_op)
    app_responses.pop(_AUTOMATIC_STATUS, None)
    iface_responses = _responses(iface, iface_op)
    iface_responses.pop(_AUTOMATIC_STATUS, None)
    for status in sorted(iface_responses):
        where = f"response {status}"
        if status not in app_responses:
            out.append((where, "declared by the interface; the provider has none"))
        else:
            out.extend(
                _compare_bodies(
                    where,
                    app,
                    _json_schema(app_responses[status]),
                    iface,
                    _json_schema(iface_responses[status]),
                )
            )
    return out


def _responses(doc: dict[str, Any], op: dict[str, Any]) -> dict[str, object]:
    responses = op.get("responses")
    if not isinstance(responses, dict):
        return {}
    return {str(code): _resolve(doc, value) for code, value in responses.items()}


def _compare_bodies(
    where: str,
    app: dict[str, Any],
    app_schema: object,
    iface: dict[str, Any],
    iface_schema: object,
) -> list[tuple[str, str]]:
    if (app_schema is None) != (iface_schema is None):
        side = "provider" if app_schema is not None else "interface"
        return [(where, f"only the {side} has a JSON body")]
    if app_schema is None:
        return []
    a = _normalize(app, app_schema, ())
    b = _normalize(iface, iface_schema, ())
    return [(where, message) for message in _diff(a, b, "body")]


# --- schemas -----------------------------------------------------------------------------


def _resolve(doc: dict[str, Any], value: object, seen: tuple[str, ...] = ()) -> object:
    """Follow a local `$ref` (`#/a/b`) within `doc`; unresolvable refs give `{}`."""
    while isinstance(value, dict) and isinstance(value.get("$ref"), str):
        ref: str = value["$ref"]
        if ref in seen or not ref.startswith("#/"):
            return {}
        seen = (*seen, ref)
        target: object = doc
        for part in ref[2:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            target = target.get(key) if isinstance(target, dict) else None
        value = target if target is not None else {}
    return value


def _normalize(doc: dict[str, Any], schema: object, refs: tuple[str, ...]) -> Any:
    """A schema reduced to the compared keywords, `$ref`s resolved, nullability folded in.

    `refs` holds the `$ref`s being expanded, so a recursive model stops at `{"recursive": ref}`.
    """
    if isinstance(schema, dict) and isinstance(schema.get("$ref"), str):
        ref = schema["$ref"]
        if ref in refs:
            return {"recursive": ref.rsplit("/", 1)[-1]}
        return _normalize(doc, _resolve(doc, schema), (*refs, ref))
    if not isinstance(schema, dict):
        return {}
    nullable = schema.get("nullable") is True
    variants_key = next((k for k in ("anyOf", "oneOf") if k in schema), None)
    variants = schema.get(variants_key) if variants_key else None
    base: dict[str, Any] = dict(schema)
    if isinstance(variants, list):
        rest = [v for v in variants if not _is_null(v)]
        nullable = nullable or len(rest) < len(variants)
        base.pop(variants_key or "", None)
        if len(rest) == 1:
            inner = _normalize(doc, rest[0], refs)
            merged = dict(inner)
            merged["nullable"] = nullable or inner.get("nullable", False)
            return merged
        base[variants_key or ""] = rest
    all_of = schema.get("allOf")
    if isinstance(all_of, list) and len(all_of) == 1:
        inner = _normalize(doc, all_of[0], refs)
        merged = dict(inner)
        merged["nullable"] = nullable or inner.get("nullable", False)
        return merged

    out: dict[str, Any] = {"nullable": nullable}
    kind = base.get("type")
    if isinstance(kind, list):
        if "null" in kind:
            out["nullable"] = True
        kinds = sorted(str(k) for k in kind if k != "null")
        kind = kinds[0] if len(kinds) == 1 else kinds
    if kind is not None:
        out["type"] = kind
    if "format" in base:
        out["format"] = base["format"]
    if isinstance(base.get("enum"), list):
        out["enum"] = sorted(json.dumps(e, sort_keys=True) for e in base["enum"])
    if isinstance(base.get("required"), list) and base["required"]:
        out["required"] = sorted(str(r) for r in base["required"])  # [] same as missing
    props = base.get("properties")
    if isinstance(props, dict):
        out["properties"] = {str(k): _normalize(doc, v, refs) for k, v in props.items()}
    if "items" in base:
        out["items"] = _normalize(doc, base["items"], refs)
    for key in ("anyOf", "oneOf", "allOf"):
        if isinstance(base.get(key), list):
            out[key] = [_normalize(doc, v, refs) for v in base[key]]
    return out


def _is_null(schema: object) -> bool:
    return (
        isinstance(schema, dict) and schema.get("type") == "null" and len(schema) == 1
    )


def _show(value: object) -> str:
    if value is None:
        return "none"
    return json.dumps(value, sort_keys=True)


def _diff(app: Any, iface: Any, path: str) -> list[str]:
    """One message per differing keyword, naming the field path (`body.total`, `body[]`)."""
    out: list[str] = []
    for key in ("type", "format", "enum", "required", "recursive"):
        if app.get(key) != iface.get(key):
            out.append(
                f"`{path}` {key} differs: provider {_show(app.get(key))}, "
                f"interface {_show(iface.get(key))}"
            )
    if bool(app.get("nullable")) != bool(iface.get("nullable")):
        out.append(
            f"`{path}` nullability differs: provider "
            f"{'nullable' if app.get('nullable') else 'not nullable'}, interface "
            f"{'nullable' if iface.get('nullable') else 'not nullable'}"
        )
    app_props: dict[str, Any] = app.get("properties") or {}
    iface_props: dict[str, Any] = iface.get("properties") or {}
    for name in sorted(app_props.keys() - iface_props.keys()):
        out.append(f"`{path}.{name}` is only in the provider")
    for name in sorted(iface_props.keys() - app_props.keys()):
        out.append(f"`{path}.{name}` is only in the interface")
    for name in sorted(app_props.keys() & iface_props.keys()):
        out.extend(_diff(app_props[name], iface_props[name], f"{path}.{name}"))
    if ("items" in app) != ("items" in iface):
        side = "provider" if "items" in app else "interface"
        out.append(f"`{path}[]` items are only declared by the {side}")
    elif "items" in app:
        out.extend(_diff(app["items"], iface["items"], f"{path}[]"))
    for key in ("anyOf", "oneOf", "allOf"):
        if app.get(key) != iface.get(key):
            out.append(f"`{path}` {key} variants differ")
    return out
