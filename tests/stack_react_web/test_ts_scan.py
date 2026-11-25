"""Tests for `react_web/ts_scan.py`.

Choices where the spec is open: `contract_declarations(path: Path) -> list[str]` returns one
string per declaration or member; the exact wording is the scanner's, so tests match by regex
on names, types and kinds, and compare outputs of differently formatted sources for equality.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bull.Modules.stack_react_web.react_web import ts_scan


def _decls(tmp_path: Path, text: str) -> list[str]:
    f = tmp_path / "index.ts"
    f.write_text(text)
    return ts_scan.contract_declarations(f)


def _has(lines: list[str], pattern: str) -> bool:
    return any(re.search(pattern, line) for line in lines)


def test_empty_file_gives_no_declarations(tmp_path: Path) -> None:
    assert _decls(tmp_path, "") == []


def test_interface_lists_name_and_each_member_on_its_own_line(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export interface Counter {\n"
        "  id: string;\n"
        "  count: number;\n"
        "  label?: string;\n"
        "  increment(by: number): number;\n"
        "}\n",
    )
    assert _has(out, r"interface Counter")
    for member in (r"id\??: string", r"count\??: number", r"label\??: string"):
        assert [line for line in out if re.search(member, line)]
    assert _has(out, r"increment\(by: number\): number")
    # one member per line: no line holds two members
    assert not _has(out, r"id: string.*count: number")
    assert not _has(out, r"count: number.*label")


def test_optional_member_is_distinguishable_from_required(tmp_path: Path) -> None:
    a = _decls(tmp_path, "export interface A { x?: number }\n")
    b = _decls(tmp_path, "export interface A { x: number }\n")
    assert a != b


def test_type_alias_collapses_whitespace_of_its_right_hand_side(
    tmp_path: Path,
) -> None:
    spread = _decls(
        tmp_path,
        "export type Status =\n    | 'idle'\n    |   'busy'\n    | 'done';\n",
    )
    tight = _decls(tmp_path, "export type Status = | 'idle' | 'busy' | 'done';\n")
    assert _has(spread, r"type Status")
    assert spread == tight
    assert not _has(spread, r"\n|  ")


def test_enum_lists_name_and_members(tmp_path: Path) -> None:
    out = _decls(
        tmp_path, "export enum Colour {\n  Red,\n  Green = 'g',\n  Blue = 3,\n}\n"
    )
    assert _has(out, r"enum Colour")
    assert _has(out, r"\bRed\b")
    assert _has(out, r"\bGreen\b")
    assert _has(out, r"\bBlue\b")


def test_function_gives_its_signature_not_its_body(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export function add(a: number, b: number): number {\n"
        "  const secret = a + b;\n  return secret;\n}\n",
    )
    assert _has(out, r"function add\(a: number, b: number\): number")
    assert not _has(out, r"secret")


def test_function_declaration_without_body_is_listed(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export declare function ping(): void;\n")
    assert _has(out, r"ping\(\): void")


def test_const_gives_name_and_declared_type_not_value(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export const LIMIT: number = 42;\n")
    assert _has(out, r"LIMIT")
    assert _has(out, r"number")
    assert not _has(out, r"42")


def test_class_lists_public_members_only(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export class Store {\n"
        "  public total: number = 0;\n"
        "  name: string = '';\n"
        "  private hidden: number = 1;\n"
        "  protected guarded = 2;\n"
        "  add(n: number): number { return n; }\n"
        "  public reset(): void {}\n"
        "  private secretMethod(): void {}\n"
        "}\n",
    )
    assert _has(out, r"class Store")
    assert _has(out, r"total")
    assert _has(out, r"\bname\b")
    assert _has(out, r"add\(n: number\): number")
    assert _has(out, r"reset\(\): void")
    assert not _has(out, r"hidden")
    assert not _has(out, r"guarded")
    assert not _has(out, r"secretMethod")


def test_non_exported_names_are_skipped(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "interface Hidden { a: number }\n"
        "type Local = string;\n"
        "enum Inner { A }\n"
        "function helper(): void {}\n"
        "const internal: number = 1;\n"
        "class Private { x = 1 }\n"
        "export interface Shown { b: number }\n",
    )
    assert _has(out, r"Shown")
    for name in ("Hidden", "Local", "Inner", "helper", "internal", "Private"):
        assert not _has(out, rf"\b{name}\b")


def test_comments_do_not_change_the_output(tmp_path: Path) -> None:
    plain = _decls(
        tmp_path, "export interface A {\n  x: number;\n}\nexport type B = string;\n"
    )
    commented = _decls(
        tmp_path,
        "// leading\n/* block\n   export interface Ghost { z: number } */\n"
        "export interface A {\n  // note\n  x: number; // trailing\n  /* inner */\n}\n"
        "/** doc */\nexport type B = string; // done\n",
    )
    assert commented == plain
    assert not _has(commented, r"Ghost")


def test_exports_inside_strings_are_ignored(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export const NOTE: string = 'export interface Fake { a: number }';\n"
        'export const OTHER: string = "export type Fake2 = string";\n'
        "export const TPL: string = `export enum Fake3 { A }`;\n",
    )
    for name in ("Fake", "Fake2", "Fake3"):
        assert not _has(out, rf"\b{name}\b")
    assert _has(out, r"NOTE") and _has(out, r"OTHER") and _has(out, r"TPL")


def test_string_contents_do_not_change_the_output(tmp_path: Path) -> None:
    a = _decls(tmp_path, "export const X: string = 'one';\n")
    b = _decls(tmp_path, "export const X: string = 'two // /* }';\n")
    assert a == b


def test_formatting_does_not_change_the_output(tmp_path: Path) -> None:
    tidy = _decls(
        tmp_path,
        "export interface P {\n  a: number;\n  b: string;\n}\n"
        "export function f(x: number): string {\n  return '';\n}\n",
    )
    messy = _decls(
        tmp_path,
        "export   interface   P{a:number;\n\n\n b :  string}\n"
        "export function   f( x : number )  :  string{return ''}\n",
    )
    assert messy == tidy


def test_declaration_order_is_the_file_order(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export interface First { a: number }\nexport interface Second { b: number }\n",
    )
    first = next(i for i, line in enumerate(out) if "First" in line)
    second = next(i for i, line in enumerate(out) if "Second" in line)
    assert first < second


def test_changed_member_type_changes_the_output(tmp_path: Path) -> None:
    a = _decls(tmp_path, "export interface P { a: number }\n")
    b = _decls(tmp_path, "export interface P { a: string }\n")
    assert a != b


def test_changed_function_signature_changes_the_output(tmp_path: Path) -> None:
    a = _decls(tmp_path, "export function f(x: number): void {}\n")
    b = _decls(tmp_path, "export function f(x: number, y: number): void {}\n")
    assert a != b


@pytest.mark.parametrize(
    "text",
    [
        "export interface Open {\n  a: number;\n",
        "export type = ;\n",
        "export class {\n",
    ],
)
def test_malformed_source_does_not_raise(tmp_path: Path, text: str) -> None:
    assert isinstance(_decls(tmp_path, text), list)


def _fragments(lines: list[str]) -> list[str]:
    return [
        line for line in lines if re.search(r"^\s*[\w.]*\s*(number|string|U)>", line)
    ]


def test_interface_member_with_generic_commas_is_one_member(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export interface A { m: Record<string, number>; }\n")
    members = [line for line in out if re.search(r"\bm\b", line)]
    assert len(members) == 1
    assert re.search(r"Record<string,\s*number>", members[0])
    assert not _has(out, r"^number>")
    assert not _has(out, r"Record<string$")
    assert not _fragments(out)


def test_generic_method_with_two_parameters_is_one_member(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export interface A { f<T, U>(a: T): U; }\n")
    members = [line for line in out if re.search(r"\bf\b", line)]
    assert len(members) == 1
    assert re.search(r"f<T,\s*U>\(a: T\): U", members[0])
    assert not _has(out, r"f<T$")
    assert not _has(out, r"^U>")


def test_interface_with_several_generic_members_keeps_each_whole(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export interface A { m: Record<string, number>; f<T, U>(a: T): U; n: number }\n",
    )
    assert len([line for line in out if re.search(r"\bm\b", line)]) == 1
    assert len([line for line in out if re.search(r"\bf\b", line)]) == 1
    assert _has(out, r"\bn: number")
    assert not _has(out, r"Record<string$")
    assert not _has(out, r"number>\s*$") or _has(out, r"Record<string,\s*number>")
    assert not _fragments(out)


def test_class_member_with_generic_default_value_keeps_declared_type(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export class C { x: Map<string, number> = new Map(); }\n",
    )
    members = [line for line in out if re.search(r"\bx\b", line)]
    assert len(members) == 1
    assert re.search(r"Map<string,\s*number>", members[0])
    assert not _has(out, r"new Map")
    assert not _fragments(out)


def test_generic_default_type_parameter_survives(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export interface A<T = string> { v: T }\n")
    assert _has(out, r"A<T = string>")
    assert _has(out, r"\bv: T")


def test_interface_header_with_braces_in_generics_still_yields_body_members(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export interface X<T extends { a: 1 }> { b: number; c: string }\n",
    )
    assert _has(out, r"\bb: number")
    assert _has(out, r"\bc: string")
    assert not _has(out, r"^a: 1")


def test_class_header_with_braces_in_generics_still_yields_body_members(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export class A extends B<{ x: number }> { y: string = ''; go(): void {} }\n",
    )
    assert _has(out, r"\by: string")
    assert _has(out, r"go\(\): void")
    assert not _has(out, r"^x: number")


def test_changed_second_type_argument_changes_the_output(tmp_path: Path) -> None:
    a = _decls(tmp_path, "export interface A { m: Record<string, number> }\n")
    b = _decls(tmp_path, "export interface A { m: Record<string, string> }\n")
    assert a != b
