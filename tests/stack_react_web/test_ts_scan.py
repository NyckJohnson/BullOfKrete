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


# --- escapes in strings ---------------------------------------------------------------------


def test_backslash_escapes_in_strings_do_not_change_the_output(tmp_path: Path) -> None:
    plain = _decls(
        tmp_path,
        "export const A: string = 'x';\nexport interface After { a: number }\n",
    )
    escaped = _decls(
        tmp_path,
        "export const A: string = 'it\\'s // not a comment }';\n"
        "export interface After { a: number }\n",
    )
    assert escaped == plain


def test_backslash_escapes_in_template_literals_do_not_change_the_output(
    tmp_path: Path,
) -> None:
    plain = _decls(
        tmp_path,
        "export const T: string = `x`;\nexport interface After { a: number }\n",
    )
    escaped = _decls(
        tmp_path,
        "export const T: string = `a \\` b \\\\ export interface Fake {}`;\n"
        "export interface After { a: number }\n",
    )
    assert escaped == plain
    assert not _has(escaped, r"Fake")


def test_an_escaped_quote_does_not_end_a_double_quoted_string(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        'export const S: string = "say \\"export interface Fake {}\\"";\n'
        "export const AFTER: number = 1;\n",
    )
    assert not _has(out, r"Fake")
    assert _has(out, r"AFTER")


# --- a stray `<` is not generics ------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "1 < 2",
        "1 << 2",
        "a <\n  b",
        "x < y; ",
        "a < b ? 1 : 2",
    ],
)
def test_a_stray_less_than_does_not_swallow_later_declarations(
    tmp_path: Path, value: str
) -> None:
    out = _decls(
        tmp_path,
        f"export const X: boolean = {value};\n"
        "export interface After {\n  a: number;\n}\n"
        "export type Last = string;\n",
    )
    assert _has(out, r"\bX\b")
    assert _has(out, r"interface After")
    assert _has(out, r"a: number")
    assert _has(out, r"type Last = string")


# --- statements ending without `;` ----------------------------------------------------------


def test_types_and_consts_ending_at_a_line_break_are_each_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export type A = string\n"
        "export type B = number\n"
        "export const C: number = 1\n"
        "export const D: string = 'd'\n"
        "export interface After { z: number }\n",
    )
    assert _has(out, r"type A = string$")
    assert _has(out, r"type B = number$")
    assert _has(out, r"\bC: number$")
    assert _has(out, r"\bD: string$")
    assert _has(out, r"interface After")


def test_types_and_consts_ending_at_a_semicolon_on_one_line_are_each_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export type A = string; export type B = number; export const C: number = 1;\n",
    )
    assert _has(out, r"type A = string$")
    assert _has(out, r"type B = number$")
    assert _has(out, r"\bC: number$")


def test_a_type_ending_at_a_closer_is_listed_and_the_next_one_too(
    tmp_path: Path,
) -> None:
    out = _decls(tmp_path, "export type A = string }\nexport type B = number\n")
    assert _has(out, r"type A = string$")
    assert _has(out, r"type B = number")


def test_bracketed_values_do_not_end_a_statement_early(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export const X: Record<string, number[]> = { a: [1, 2], b: [3] }\n"
        "export type T = { a: number; b: [string, number] }\n"
        "export type U = string\n",
    )
    assert _has(out, r"\bX: Record<string, number\[\]>$")
    assert not _has(out, r"\[1, 2\]")
    assert _has(out, r"type T = \{.*a: number.*b: \[string, number\].*\}")
    assert _has(out, r"type U = string")


def test_generics_in_a_value_do_not_end_a_statement_early(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export type G = Map<string, Array<number>>\n"
        "export type H = string\n"
        "export const K: Map<string, number> = new Map<string, number>()\n"
        "export const L: number = 1\n",
    )
    assert _has(out, r"type G = Map<string, Array<number>>$")
    assert _has(out, r"type H = string")
    assert _has(out, r"\bK: Map<string, number>$")
    assert _has(out, r"\bL: number$")


# --- members separated by line breaks only --------------------------------------------------


def test_interface_members_separated_by_line_breaks_only_are_each_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export interface A {\n  a: number\n  b: string\n  c(): void\n  d?: boolean\n}\n",
    )
    for member in (r"a: number$", r"b: string$", r"c\(\): void$", r"d\??: boolean$"):
        assert len([line for line in out if re.search(member, line)]) == 1


def test_class_members_separated_by_line_breaks_only_are_each_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export class A {\n  a: number\n  b: string\n  private c: number\n"
        "  d(): void {}\n}\n",
    )
    assert _has(out, r"a: number$")
    assert _has(out, r"b: string$")
    assert _has(out, r"d\(\): void")
    assert not _has(out, r"\bc\b")


# --- functions, namespaces and modules ------------------------------------------------------


def test_function_signatures_ending_at_a_line_break_are_each_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export declare function f(a: number): string\n"
        "export declare function g(): void\n"
        "export interface After { a: number }\n",
    )
    assert _has(out, r"function f\(a: number\): string$")
    assert _has(out, r"function g\(\): void$")
    assert _has(out, r"interface After")


def test_function_signatures_ending_at_a_semicolon_or_closer_are_listed(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export function f(): void; export function g(): number }\n"
        "export function h(): string\n",
    )
    assert _has(out, r"function f\(\): void$")
    assert _has(out, r"function g\(\): number$")
    assert _has(out, r"function h\(\): string")


def test_generics_in_a_function_header_stay_whole_and_the_body_is_left_out(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export function pick<T extends Record<string, number>, K extends keyof T>"
        "(o: T, k: K): T[K] {\n  return o[k];\n}\n"
        "export type After = string\n",
    )
    assert _has(out, r"pick<T extends Record<string, number>, K extends keyof T>\(")
    assert _has(out, r"T\[K\]$")
    assert not _has(out, r"return")
    assert _has(out, r"type After")


def test_namespaces_and_modules_list_their_header_only(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export declare namespace NS {\n  function inner(): void\n}\n"
        'export declare module "pkg" {\n  const x: number\n}\n'
        "export const AFTER: number = 1\n",
    )
    assert _has(out, r"namespace NS$")
    assert _has(out, r"module \"pkg\"$|module 'pkg'$|module \"pkg\"")
    assert not _has(out, r"inner")
    assert _has(out, r"\bAFTER\b")


def test_a_namespace_header_ending_at_a_line_break_is_listed(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export declare namespace NS\nexport type After = string\n")
    assert _has(out, r"namespace NS$")
    assert _has(out, r"type After")


# --- container headers ----------------------------------------------------------------------


def test_parentheses_in_a_class_header_do_not_hide_the_body(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export class A extends mixin(B) {\n  x: number;\n  private y: number;\n}\n",
    )
    assert _has(out, r"class A extends mixin\(B\)$")
    assert _has(out, r"x: number")
    assert not _has(out, r"\by\b")


def test_brackets_in_a_class_header_do_not_hide_the_body(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export class A extends mixin([B, C]) {\n  x: number;\n}\n",
    )
    assert _has(out, r"class A extends mixin\(\[B, C\]\)$")
    assert _has(out, r"x: number")


def test_container_header_cut_by_a_line_break_gives_its_header_line_only(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export interface Broken\nexport const AFTER: number = 1\n",
    )
    assert _has(out, r"interface Broken$")
    assert _has(out, r"\bAFTER\b")
    assert len(out) == 2


def test_container_header_cut_by_a_semicolon_gives_its_header_line_only(
    tmp_path: Path,
) -> None:
    out = _decls(tmp_path, "export class Broken; export const AFTER: number = 1;\n")
    assert _has(out, r"class Broken$")
    assert _has(out, r"\bAFTER\b")
    assert len(out) == 2


def test_container_without_a_body_gives_its_header_line_only(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export interface Broken extends Base")
    assert out == ["interface Broken extends Base"]


def test_a_member_with_nothing_but_an_initial_value_emits_no_fragment_line(
    tmp_path: Path,
) -> None:
    out = _decls(tmp_path, "export class A {\n  = 5;\n  x: number;\n}\n")
    assert out == ["class A", "A.x: number"]


def test_a_lone_modifier_word_is_a_member_name(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export class A {\n  public static;\n  x: number;\n}\n")
    assert _has(out, r"A\.static$")
    assert _has(out, r"x: number")


def test_an_unterminated_string_ends_at_the_line_break(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export const A: string = 'oops\nexport interface After {\n  a: number;\n}\n",
    )
    assert _has(out, r"\bA\b")
    assert _has(out, r"interface After")
    assert _has(out, r"a: number")


def test_an_unterminated_string_ends_at_the_end_of_input(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export const A: string = 'oops")
    assert len(out) == 1
    assert _has(out, r"\bA\b")


# --- `export declare`, `export abstract`, `export const enum` -------------------------------


def test_export_declare_declarations_are_still_listed(tmp_path: Path) -> None:
    out = _decls(
        tmp_path,
        "export declare const X: number;\n"
        "export declare interface I { a: number }\n"
        "export declare class C { m(): void }\n"
        "export declare type T = string;\n",
    )
    assert _has(out, r"\bX: number")
    assert _has(out, r"interface I")
    assert _has(out, r"a: number")
    assert _has(out, r"class C")
    assert _has(out, r"m\(\): void")
    assert _has(out, r"type T = string")


def test_export_abstract_class_is_listed_with_its_public_members(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        "export abstract class Shape {\n  abstract area(): number;\n"
        "  private secret: number;\n}\n",
    )
    assert _has(out, r"abstract class Shape")
    assert _has(out, r"area\(\): number")
    assert not _has(out, r"secret")


def test_export_const_enum_is_listed_as_an_enum_with_members(tmp_path: Path) -> None:
    out = _decls(tmp_path, "export const enum E {\n  A,\n  B = 2,\n}\n")
    assert _has(out, r"enum E")
    assert _has(out, r"\bA\b")
    assert _has(out, r"\bB\b")
    assert len(out) == 3
    assert not _has(out, r"^const [A-Z]\b")


# --- other `export` statements --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("export { a };\n", r"\ba\b"),
        ("export { a, b as c };\n", r"\bb\b.*\bc\b"),
        ('export * from "./x";\n', r"\./x"),
        ("export default foo;\n", r"default.*foo"),
    ],
)
def test_other_export_statements_each_give_a_line(
    tmp_path: Path, text: str, needle: str
) -> None:
    out = _decls(tmp_path, text + "export const AFTER: number = 1;\n")
    assert len(out) == 2
    assert re.search(needle, out[0])
    assert _has(out, r"\bAFTER\b")


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("export { a };\n", "export { b };\n"),
        ('export * from "./x";\n', 'export * from "./y";\n'),
        ("export default foo;\n", "export default bar;\n"),
    ],
)
def test_changing_another_export_statement_changes_the_output(
    tmp_path: Path, one: str, other: str
) -> None:
    assert _decls(tmp_path, one) != _decls(tmp_path, other)


def test_other_export_statements_without_a_semicolon_do_not_swallow_the_next(
    tmp_path: Path,
) -> None:
    out = _decls(
        tmp_path,
        'export { a }\nexport * from "./x"\nexport interface After { z: number }\n',
    )
    assert len(out) == 4
    assert _has(out, r"interface After")


def test_comparison_in_a_const_initializer_is_not_read_as_generics(
    tmp_path: Path,
) -> None:
    lines = _decls(
        tmp_path,
        "export const X: boolean = a < b\nexport interface After {\n  id: string;\n}\n",
    )
    assert _has(lines, r"\bX\b")
    assert _has(lines, r"\bAfter\b")


def test_file_ending_in_an_unclosed_comparison_without_a_newline_is_read(
    tmp_path: Path,
) -> None:
    lines = _decls(tmp_path, "export const X: boolean = a < b")
    assert _has(lines, r"\bX\b")
