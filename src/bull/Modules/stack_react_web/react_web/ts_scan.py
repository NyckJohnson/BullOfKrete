"""Token scanner for TypeScript `Contracts/` declarations (stdlib only).

Not a TypeScript parser: it drops comments, keeps each string literal as one opaque token, and
walks the brackets. At file level only `export`ed declarations count; each gives one line, and
interfaces, enums and classes add one line per (public) member, prefixed with the owner's name.
Function bodies and initial values are skipped. Lines are rebuilt from tokens with fixed spacing,
so formatting and comments never change the result; a changed type, parameter or member does.
Malformed source never raises: an unclosed bracket simply runs to the end of the file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_OPEN = {"(": ")", "[": "]", "{": "}"}
_CLOSE = frozenset(_OPEN.values())
_QUOTES = frozenset("'\"`")
_MULTI = ("...", "=>")

# A newline after one of these tokens continues the statement.
_CONT_AFTER = frozenset(
    {
        "=",
        "|",
        "&",
        ",",
        ":",
        "=>",
        "(",
        "[",
        "{",
        "<",
        ".",
        "?",
        "extends",
        "implements",
        "keyof",
        "typeof",
        "new",
        "export",
        "declare",
        "default",
        "abstract",
        "async",
    }
)
# A newline before one of these tokens continues the statement.
_CONT_BEFORE = frozenset(
    {"|", "&", "=>", ".", "?", ":", "=", ">", ",", "{", "extends", "implements", "as"}
)
# A `{` after one of these tokens opens a type literal, not a body.
_TYPE_BRACE_AFTER = frozenset({":", "|", "&", "=>", "<", ",", "(", "=", "["})

_NO_SPACE_BEFORE = frozenset({")", "]", ",", ";", ":", "?", ".", ">", "!"})
_NO_SPACE_AFTER = frozenset({"(", "[", "<", ".", "..."})
_HEAD_MODIFIERS = frozenset({"declare", "default", "abstract", "async"})
_KEPT_HEAD_MODIFIERS = frozenset({"default", "abstract", "async"})
_MEMBER_MODIFIERS = frozenset(
    {
        "public",
        "private",
        "protected",
        "static",
        "readonly",
        "abstract",
        "async",
        "declare",
        "override",
        "get",
        "set",
    }
)
_DROPPED_MEMBER_MODIFIERS = frozenset({"public", "declare"})


@dataclass(frozen=True)
class _Tok:
    text: str
    newline: bool
    """Whether a line break precedes the token."""


def contract_declarations(path: Path) -> list[str]:
    """One line per exported declaration (and per public member) in the `.ts` file at `path`.

    Raises `OSError` when the file can't be read.
    """
    return _declarations(_tokenize(path.read_text(encoding="utf-8")))


# --- tokens ---------------------------------------------------------------------------------


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch in "_$#"


def _string_end(src: str, i: int) -> int:
    """Index just past the string literal starting at `i` (end of text if unclosed)."""
    quote = src[i]
    j = i + 1
    n = len(src)
    while j < n:
        ch = src[j]
        if ch == "\\":
            j += 2
            continue
        if ch == quote:
            return j + 1
        if ch == "\n" and quote != "`":
            return j
        j += 1
    return n


def _tokenize(src: str) -> list[_Tok]:
    toks: list[_Tok] = []
    i = 0
    n = len(src)
    newline = False
    while i < n:
        ch = src[i]
        if ch == "\n":
            newline = True
            i += 1
        elif ch.isspace():
            i += 1
        elif src.startswith("//", i):
            end = src.find("\n", i)
            i = n if end < 0 else end
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            stop = n if end < 0 else end + 2
            newline = newline or "\n" in src[i:stop]
            i = stop
        else:
            if ch in _QUOTES:
                j = _string_end(src, i)
            elif _is_word(ch):
                j = i + 1
                while j < n and (_is_word(src[j]) or (ch.isdigit() and src[j] == ".")):
                    j += 1
            else:
                multi = next((m for m in _MULTI if src.startswith(m, i)), ch)
                j = i + len(multi)
            toks.append(_Tok(src[i:j], newline))
            newline = False
            i = j
    return toks


def _render(toks: list[_Tok]) -> str:
    """Tokens joined with canonical spacing."""
    out: list[str] = []
    prev = ""
    for tok in toks:
        text = tok.text
        if out:
            glue = (
                text in _NO_SPACE_BEFORE
                or prev in _NO_SPACE_AFTER
                or (
                    text in ("(", "[", "<")
                    and (prev in (")", "]", ">") or _is_word(prev[-1]))
                )
            )
            if not glue:
                out.append(" ")
        out.append(text)
        prev = text
    return "".join(out)


# --- structure ------------------------------------------------------------------------------


def _match(toks: list[_Tok], i: int) -> int:
    """Index of the bracket closing the one at `i` (len(toks) if unclosed)."""
    depth = 0
    for j in range(i, len(toks)):
        text = toks[j].text
        if text in _OPEN:
            depth += 1
        elif text in _CLOSE:
            depth -= 1
            if depth == 0:
                return j
    return len(toks)


def _breaks(toks: list[_Tok], j: int) -> bool:
    """Whether the line break before token `j` ends the statement."""
    if j == 0 or not toks[j].newline:
        return False
    return toks[j - 1].text not in _CONT_AFTER and toks[j].text not in _CONT_BEFORE


def _is_body(toks: list[_Tok], j: int, start: int) -> bool:
    """Whether the `{` at `j` opens a body (function, class) rather than a type literal."""
    return j > start and toks[j - 1].text not in _TYPE_BRACE_AFTER


def _angle_end(toks: list[_Tok], j: int, start: int, end: int) -> int | None:
    """Index of the `>` closing a type-argument list opened by the `<` at `j`, else None.

    A `<` opens type arguments only right after a name or a `>` (`Map<`, `f<`, `A<B><C>`);
    numbers never (`1 << 2`). `=>` is its own token, so arrows never close the list. The scan
    gives up (None: a comparison, not generics) at a `;`, an unmatched closer, or a line break
    that ends the statement, so a stray `<` can never swallow what follows.
    """
    if toks[j].text != "<" or j <= start:
        return None
    prev = toks[j - 1].text
    if prev != ">" and not (_is_word(prev[0]) and not prev[0].isdigit()):
        return None
    depth = 0
    k = j
    while k < end:
        text = toks[k].text
        if k > j and _breaks(toks, k):
            return None
        if text == "<":
            depth += 1
        elif text == ">":
            depth -= 1
            if depth == 0:
                return k
        elif text == ";" or text in _CLOSE:
            return None
        elif text in _OPEN:
            k = _match(toks, k) + 1
            continue
        k += 1
    return None


def _statement_end(toks: list[_Tok], i: int, end: int) -> int:
    """Index just past the statement starting at `i` (bounded by `end`)."""
    j = i
    while j < end:
        text = toks[j].text
        if j > i and _breaks(toks, j):
            return j
        if text == ";":
            return j + 1
        if text in _CLOSE:
            return j
        if text in _OPEN:
            j = _match(toks, j) + 1
            continue
        angle = _angle_end(toks, j, i, end)
        j = j + 1 if angle is None else angle + 1
    return end


def _split_members(toks: list[_Tok], start: int, end: int) -> list[list[_Tok]]:
    """Members of the body `toks[start:end]`, with method bodies left out."""
    members: list[list[_Tok]] = []
    current: list[_Tok] = []

    def flush() -> None:
        if current:
            members.append(list(current))
            current.clear()

    j = start
    while j < end:
        tok = toks[j]
        if current and _breaks(toks, j):
            flush()
        if tok.text in (";", ","):
            flush()
            j += 1
        elif tok.text == "{" and current and _is_body(toks, j, start):
            flush()
            j = _match(toks, j) + 1
        elif tok.text in _OPEN:
            close = min(_match(toks, j), end - 1)
            current.extend(toks[j : close + 1])
            j = close + 1
        elif current and (angle := _angle_end(toks, j, start, end)) is not None:
            current.extend(toks[j : angle + 1])
            j = angle + 1
        else:
            current.append(tok)
            j += 1
    flush()
    return members


def _until_body(toks: list[_Tok], i: int, end: int) -> tuple[int, int]:
    """(header end, statement end) for a declaration that may have a `{` body."""
    j = i
    while j < end:
        text = toks[j].text
        if j > i and _breaks(toks, j):
            return j, j
        if text == ";":
            return j, j + 1
        if text in _CLOSE:
            return j, j
        if text == "{" and _is_body(toks, j, i):
            return j, _match(toks, j) + 1
        if text in _OPEN:
            j = _match(toks, j) + 1
            continue
        angle = _angle_end(toks, j, i, end)
        j = j + 1 if angle is None else angle + 1
    return end, end


def _cut_initializer(toks: list[_Tok]) -> list[_Tok]:
    """`toks` up to a top-level `=` (an initial value), if any.

    An `=` inside brackets or type arguments (`<T = string>`) is not an initial value.
    """
    k = 0
    n = len(toks)
    while k < n:
        text = toks[k].text
        if text == "=":
            return toks[:k]
        if text in _OPEN:
            k = _match(toks, k) + 1
            continue
        angle = _angle_end(toks, k, 0, n)
        k = k + 1 if angle is None else angle + 1
    return toks


def _member_line(
    owner: str, member: list[_Tok], public_only: bool, keep_value: bool
) -> str | None:
    """`owner.member`, modifiers first; None for a non-public member when `public_only`.

    An initial value is dropped unless `keep_value` (enum members keep theirs).
    """
    mods: list[str] = []
    k = 0
    while (
        k + 1 < len(member)
        and member[k].text in _MEMBER_MODIFIERS
        and (_is_word(member[k + 1].text[0]) or member[k + 1].text[0] in "['\"")
    ):
        mods.append(member[k].text)
        k += 1
    rest = member[k:] if keep_value else _cut_initializer(member[k:])
    if not rest:
        return None
    if public_only and (
        "private" in mods or "protected" in mods or rest[0].text.startswith("#")
    ):
        return None
    shown = [m for m in mods if m not in _DROPPED_MEMBER_MODIFIERS]
    prefix = " ".join(shown) + " " if shown else ""
    return f"{prefix}{owner}.{_render(rest)}"


def _owner_name(toks: list[_Tok], k: int, end: int) -> str:
    if k < end and toks[k].text and _is_word(toks[k].text[0]):
        return toks[k].text
    return ""


def _container(
    toks: list[_Tok], head: list[_Tok], kw: int, end: int, public_only: bool
) -> tuple[list[str], int]:
    """An interface, enum or class: its header line and one line per member."""
    kind = toks[kw].text
    name = _owner_name(toks, kw + 1, end)
    j = kw
    while j < end and toks[j].text != "{":
        if j > kw and (_breaks(toks, j) or toks[j].text == ";"):
            break
        if toks[j].text in ("(", "["):
            j = _match(toks, j) + 1
            continue
        angle = _angle_end(toks, j, kw, end)
        j = j + 1 if angle is None else angle + 1
    lines = [_render(head + toks[kw:j])]
    if j >= end or toks[j].text != "{":
        return lines, j
    close = _match(toks, j)
    for member in _split_members(toks, j + 1, min(close, end)):
        line = _member_line(name, member, public_only, keep_value=kind == "enum")
        if line is not None:
            lines.append(line)
    return lines, min(close + 1, end)


def _variable(
    toks: list[_Tok], head: list[_Tok], kw: int, end: int
) -> tuple[list[str], int]:
    """`const`/`let`/`var`: name and declared type, never the value."""
    stop = _statement_end(toks, kw, end)
    decl = [t for t in toks[kw:stop] if t.text != ";"]
    return [_render(head + _cut_initializer(decl))], stop


def _export(toks: list[_Tok], i: int, end: int) -> tuple[list[str], int]:
    """Lines for the `export` statement at `i`, and the index just past it."""
    j = i + 1
    head: list[_Tok] = []
    while j < end and toks[j].text in _HEAD_MODIFIERS:
        if toks[j].text in _KEPT_HEAD_MODIFIERS:
            head.append(toks[j])
        j += 1
    kind = toks[j].text if j < end else ""
    if kind == "const" and j + 1 < end and toks[j + 1].text == "enum":
        head.append(toks[j])
        j += 1
        kind = "enum"
    if kind in ("interface", "enum"):
        return _container(toks, head, j, end, public_only=False)
    if kind == "class":
        return _container(toks, head, j, end, public_only=True)
    if kind in ("const", "let", "var"):
        return _variable(toks, head, j, end)
    if kind in ("function", "namespace", "module"):
        header_end, stop = _until_body(toks, j, end)
        decl = [t for t in toks[j:header_end] if t.text != ";"]
        return [_render(head + decl)], max(stop, j + 1)
    if kind == "type":
        stop = _statement_end(toks, j, end)
        decl = [t for t in toks[j:stop] if t.text != ";"]
        return [_render(head + decl)], max(stop, j + 1)
    stop = _statement_end(toks, j, end)
    decl = [t for t in toks[i:stop] if t.text != ";"]
    return ([_render(decl)] if decl else []), max(stop, i + 1)


def _declarations(toks: list[_Tok]) -> list[str]:
    lines: list[str] = []
    end = len(toks)
    depth = 0
    i = 0
    while i < end:
        text = toks[i].text
        if text == "export" and depth == 0 and (i == 0 or toks[i - 1].text != "."):
            found, i = _export(toks, i, end)
            lines.extend(found)
            continue
        if text in _OPEN:
            depth += 1
        elif text in _CLOSE:
            depth = max(depth - 1, 0)
        i += 1
    return lines
