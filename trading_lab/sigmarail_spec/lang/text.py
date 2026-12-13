"""The one text form of version 3 expressions: parse, print and check (ADR 0107).

The tree is stored; text is a view of it. :func:`parse_text` reads text into a tree,
:func:`print_text` writes a tree as text and returns it only when the text reads back to an
equal tree, and :func:`check_text` parses and then runs the check the document already runs at
a site. Nothing here rewrites a tree. Spelling (rule 2):

- ``lit``: ``5``, ``5.0``, ``1e-07``, ``"text"``, ``true``, ``false``. A ``-`` directly before a
  number, where an operand is expected, belongs to the literal; after an operand it subtracts.
- ``ref``: a ``row`` field is written with its source table's prefix (``px.close``; rule 9); any
  other namespace as the tree names it (``param.n``, ``def.trend``).
- ``> >= < <= == !=``, ``x in (1, "a")``, ``a and b``, ``a or b``, ``not a``, ``+ - * /``, and
  calls in field order (``pow(base, exponent)``, ``rank(of, desc, within=px.sector)``,
  ``window(mean, of, sessions)``). A single ``=`` reads as ``==``.

Precedence, loosest first: ``or``, ``and``, ``not``, comparison and ``in``, ``+ -``, ``* /``.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .nodes import (
    WINDOW_FUNCTIONS,
    Abs,
    Add,
    All,
    Any_,
    AsRaw,
    Coalesce,
    Count,
    Div,
    Eq,
    Expr,
    Gt,
    Gte,
    If,
    In,
    IsKnown,
    Lag,
    Lit,
    Lt,
    Lte,
    Max,
    Min,
    Mul,
    Neq,
    Node,
    Not,
    Pow,
    Rank,
    Ref,
    Since,
    Sub,
    ValueAt,
    Window,
)
from .schema import Diagnostic
from .screener import SCREENER_TABLE_PREFIXES, screener_field_tables
from .values import ResultType

Span = tuple[int, int]
"""``(start, end)`` character offsets into the text, end exclusive."""

_ADAPTER: TypeAdapter[Expr] = TypeAdapter(Expr)

MAX_DEPTH = 100
"""The most levels an expression may nest: brackets open at once, or levels of its tree.

Far above any real condition, and low enough that every walk of the tree (printing, checking,
validating and dumping it) stays well inside Python's recursion limit and pydantic's depth limit
(about 255 levels).
"""
_TOO_DEEP = (f"This expression is more than {MAX_DEPTH} levels deep. Write it with fewer brackets, calls or "
             "operators inside one another.")
_TOO_DEEP_WITH_DEFS = (f"With its definitions written in, this expression is more than {MAX_DEPTH} levels deep. "
                       "Use fewer definitions inside one another, or shorten them.")
_TOO_DEEP_TO_PRINT = f"This expression is more than {MAX_DEPTH} levels deep, so it has no text form. It opens read-only."


# --- field prefixes (rule 9) ----------------------------------------------------------------


@lru_cache(maxsize=1)
def _table_prefix() -> dict[str, str]:
    return {table: prefix for prefix, table in SCREENER_TABLE_PREFIXES.items()}


def field_prefix(field_name: str) -> str | None:
    """The text prefix of a ``row`` field: its source table's (rule 9), or None when it has none."""
    table = screener_field_tables().get(field_name)
    return None if table is None else _table_prefix().get(table)


# --- errors ---------------------------------------------------------------------------------


class TextError(ValueError):
    """Text that does not read as an expression. ``diagnostic`` carries the span."""

    def __init__(self, code: str, message: str, span: Span) -> None:
        super().__init__(message)
        self.diagnostic = Diagnostic(code, "$", message, span=span)


# --- tokens ---------------------------------------------------------------------------------

_TOKEN = re.compile(
    r"""(?P<ws>\s+)
      | (?P<num>(?:\d+\.\d+|\d+)(?:[eE][+-]?\d+)?)
      | (?P<str>")
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<op>==|!=|>=|<=|>|<|=|\+|-|\*|/|\(|\)|,|\.)
    """,
    re.VERBOSE,
)
_ESCAPES = {'"': '"', "\\": "\\", "n": "\n"}


@dataclass(frozen=True)
class _Tok:
    kind: str  # num, str, name, op, end
    text: str
    start: int
    end: int
    value: Any = None


def _tokens(text: str) -> list[_Tok]:
    out: list[_Tok] = []
    i = 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if m is None:
            raise TextError("unexpected_character", f"The character {text[i]!r} can't be read here. Remove it, or "
                            "put text inside double quotes.", (i, i + 1))
        kind = m.lastgroup
        if kind == "ws":
            i = m.end()
            continue
        if kind == "str":
            j, chars = i + 1, []
            while True:
                if j >= len(text) or text[j] == "\n":
                    raise TextError("unclosed_text", 'This text value has no closing quote. Add " at its end.',
                                    (i, j))
                c = text[j]
                if c == '"':
                    break
                if c == "\\":
                    nxt = text[j + 1] if j + 1 < len(text) else ""
                    if nxt not in _ESCAPES:
                        raise TextError("bad_escape", f"\\{nxt} is not an escape in a text value. Use \\\", \\\\ "
                                        "or \\n.", (j, j + 2))
                    chars.append(_ESCAPES[nxt])
                    j += 2
                    continue
                chars.append(c)
                j += 1
            out.append(_Tok("str", text[i:j + 1], i, j + 1, "".join(chars)))
            i = j + 1
            continue
        out.append(_Tok(kind, m.group(), m.start(), m.end()))
        i = m.end()
    out.append(_Tok("end", "", len(text), len(text)))
    return out


# --- parser ---------------------------------------------------------------------------------

_COMPARE = {">": Gt, ">=": Gte, "<": Lt, "<=": Lte, "==": Eq, "=": Eq, "!=": Neq}
_KEYWORDS = frozenset({"and", "or", "not", "in", "true", "false"})
_ARITY = {
    "abs": ("arg",), "is_known": ("arg",), "as_raw": ("of",), "pow": ("base", "exponent"),
    "if": ("when", "then", "otherwise"), "lag": ("of", "sessions"), "count": ("when", "sessions"),
    "since": ("when", "sessions"), "value_at": ("when", "of", "sessions"),
}
_CALL_CLASSES: dict[str, type[Node]] = {
    "abs": Abs, "is_known": IsKnown, "as_raw": AsRaw, "pow": Pow, "if": If, "lag": Lag, "count": Count,
    "since": Since, "value_at": ValueAt,
}
_LIST_CALLS: dict[str, type[Node]] = {"min": Min, "max": Max, "coalesce": Coalesce}
_FUNCTIONS = frozenset({*_ARITY, *_LIST_CALLS, "rank", "window", "all", "any"})


def _build(cls: type[Node], span: Span, **data: Any) -> Node:
    try:
        return cls.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise TextError("invalid_expression", f"This {data.get('type', cls.__name__.lower())} is not valid"
                        f"{' at ' + where if where else ''}: {first.get('msg', 'invalid')}.", span) from None


_Rule = Generator[Callable[[], Any], Node, Node]
"""A grammar rule. It yields the rule it descends into and receives that rule's node back, so
:meth:`_Parser.parse` runs the descent on its own stack: nesting costs no Python stack."""


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.toks = _tokens(text)
        self.i = 0
        self.spans: dict[int, Span] = {}
        self.depths: dict[int, int] = {}
        self.open = 0

    # helpers
    @property
    def tok(self) -> _Tok:
        return self.toks[self.i]

    def _next(self) -> _Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def _is(self, kind: str, text: str | None = None) -> bool:
        t = self.tok
        return t.kind == kind and (text is None or t.text == text)

    def _unexpected(self, t: _Tok | None = None) -> TextError:
        t = t or self.tok
        if t.kind == "end":
            return TextError("incomplete", "The expression ends before it is complete. Finish it, or remove the "
                             "last operator.", (t.start, t.end))
        return TextError("unexpected", f"{t.text} can't go here. Check the operator or value before it.",
                         (t.start, t.end))

    def _expect(self, text: str) -> _Tok:
        if not self._is("op", text):
            raise self._unexpected()
        return self._next()

    def _open(self) -> _Tok:
        t = self._expect("(")
        self.open += 1
        if self.open > MAX_DEPTH:
            raise TextError("too_deep", _TOO_DEEP, (t.start, t.end))
        return t

    def _close(self) -> _Tok:
        t = self._expect(")")
        self.open -= 1
        return t

    def _mark(self, node: Node, start: int, end: int) -> Node:
        depth = 1 + max((self.depths.get(id(child), 1) for _, child in node.children()), default=0)
        if depth > MAX_DEPTH:
            raise TextError("too_deep", _TOO_DEEP, (start, end))
        self.spans[id(node)] = (start, end)
        self.depths[id(node)] = depth
        return node

    def _start(self, node: Node) -> int:
        return self.spans[id(node)][0]

    def _end(self, node: Node) -> int:
        return self.spans[id(node)][1]

    # grammar
    def parse(self) -> Node:
        node = self._run(self.or_)
        if self.tok.kind != "end":
            t = self.tok
            raise TextError("unexpected", f"{t.text} can't follow a complete expression. Join it with an operator, "
                            "or remove it.", (t.start, t.end))
        return node

    @staticmethod
    def _run(rule: Callable[[], _Rule]) -> Node:
        """Run ``rule`` and the rules it yields on a list, not the Python stack."""
        stack = [rule()]
        value: Any = None
        while True:
            try:
                sub = stack[-1].send(value)
            except StopIteration as done:
                stack.pop()
                if not stack:
                    return done.value
                value = done.value
                continue
            stack.append(sub())
            value = None

    def _chain(self, word: str, sub: Callable[[], _Rule], cls: type[Node]) -> _Rule:
        first = yield sub
        items = [first]
        while self._is("name", word):
            self._next()
            items.append((yield sub))
        if len(items) == 1:
            return first
        span = (self._start(items[0]), self._end(items[-1]))
        return self._mark(_build(cls, span, type=cls.model_fields["type"].default, items=items), *span)

    def or_(self) -> _Rule:
        return self._chain("or", self.and_, Any_)

    def and_(self) -> _Rule:
        return self._chain("and", self.not_, All)

    def not_(self) -> _Rule:
        if self._is("name", "not"):
            start = self._next().start
            item = yield self.not_
            return self._mark(Not(item=item), start, self._end(item))
        return (yield self.compare)

    def compare(self) -> _Rule:
        left = yield self.additive
        if self._is("op") and self.tok.text in _COMPARE:
            cls = _COMPARE[self._next().text]
            right = yield self.additive
            node = self._mark(cls(left=left, right=right), self._start(left), self._end(right))
        elif self._is("name", "in"):
            self._next()
            self._open()
            items = [self._literal_item()]
            while self._is("op", ","):
                self._next()
                items.append(self._literal_item())
            end = self._close().end
            node = self._mark(_build(In, (self._start(left), end), type="in", value=left, items=items),
                              self._start(left), end)
        else:
            return left
        if (self._is("op") and self.tok.text in _COMPARE) or self._is("name", "in"):
            t = self.tok
            raise TextError("chained_comparison", "Comparisons can't be chained. Join them with and, such as "
                            "px.close > 10 and px.close < 50.", (t.start, t.end))
        return node

    def _literal_item(self) -> Any:
        t = self.tok
        node = self._number_or_literal()
        if node is None:
            raise TextError("in_literals", "in takes a list of numbers, text or true/false in brackets, such as "
                            'rt.rating in ("A", "B").', (t.start, t.end))
        return node.value

    def _number_or_literal(self) -> Lit | None:
        t = self.tok
        if t.kind == "op" and t.text == "-":
            nxt = self.toks[self.i + 1]
            if nxt.kind == "num" and nxt.start == t.end:
                self.i += 2
                return self._mark(Lit(value=-_number(nxt.text)), t.start, nxt.end)
            return None
        if t.kind == "num":
            self._next()
            return self._mark(Lit(value=_number(t.text)), t.start, t.end)
        if t.kind == "str":
            self._next()
            return self._mark(Lit(value=t.value), t.start, t.end)
        if t.kind == "name" and t.text in ("true", "false"):
            self._next()
            return self._mark(Lit(value=t.text == "true"), t.start, t.end)
        return None

    def _binary(self, sub: Callable[[], _Rule], ops: Mapping[str, type[Node]]) -> _Rule:
        left = yield sub
        while self._is("op") and self.tok.text in ops:
            cls = ops[self._next().text]
            right = yield sub
            left = self._mark(cls(left=left, right=right), self._start(left), self._end(right))
        return left

    def additive(self) -> _Rule:
        return self._binary(self.multiplicative, {"+": Add, "-": Sub})

    def multiplicative(self) -> _Rule:
        return self._binary(self.atom, {"*": Mul, "/": Div})

    def atom(self) -> _Rule:
        t = self.tok
        lit = self._number_or_literal()
        if lit is not None:
            return lit
        if t.kind == "op" and t.text == "-":
            self._next()
            operand = yield self.atom
            shown = self.text[self._start(operand):self._end(operand)]
            raise TextError("unary_minus", f"A minus sign can't stand alone before {shown}: write 0 - {shown}.",
                            (t.start, self._end(operand)))
        if t.kind == "op" and t.text == "(":
            self._open()
            node = yield self.or_
            self._close()
            return node
        if t.kind == "name" and t.text not in _KEYWORDS:
            self._next()
            if self._is("op", "("):
                return (yield lambda: self.call(t))
            if self._is("op", "."):
                self._next()
                f = self.tok
                if f.kind != "name":
                    raise self._unexpected()
                self._next()
                return self.ref(t, f)
            raise self._bare(t)
        raise self._unexpected()

    def _bare(self, t: _Tok) -> TextError:
        prefix = field_prefix(t.text)
        if prefix is not None:
            return TextError("bare_name", _needs_table(t.text, prefix), (t.start, t.end))
        return TextError("unknown_name", f"{t.text} is not a field or a function. Write a field with its table "
                         "name, such as px.close, or a parameter with param., such as param.n.", (t.start, t.end))

    def ref(self, ns: _Tok, f: _Tok) -> Node:
        span = (ns.start, f.end)
        if ns.text in SCREENER_TABLE_PREFIXES or ns.text == "row":
            prefix = field_prefix(f.text)
            if prefix is None:
                raise TextError("unknown_field", f"There is no field called {f.text}. Check the spelling.", span)
            if ns.text != prefix:
                message = (_needs_table(f.text, prefix) if ns.text == "row"
                           else f"{f.text} is in another table. Write it as {prefix}.{f.text}.")
                raise TextError("wrong_prefix", message, span)
            return self._mark(_build(Ref, span, type="ref", ns="row", field=f.text), *span)
        return self._mark(_build(Ref, span, type="ref", ns=ns.text, field=f.text), *span)

    def _args(self) -> Generator[Callable[[], Any], Node, tuple[list[Node], int]]:
        self._open()
        args: list[Node] = []
        if not self._is("op", ")"):
            args.append((yield self.or_))
            while self._is("op", ","):
                self._next()
                args.append((yield self.or_))
        end = self._close().end
        return args, end

    def _word(self, allowed: tuple[str, ...], what: str) -> str:
        t = self.tok
        if t.kind != "name" or t.text not in allowed:
            raise TextError("bad_argument", f"{what} is one of {', '.join(allowed)}.", (t.start, t.end))
        self._next()
        return t.text

    def call(self, name: _Tok) -> _Rule:
        fn = name.text
        start = name.start
        if fn == "window":
            self._open()
            word = self._word(WINDOW_FUNCTIONS, "The first input of window")
            self._expect(",")
            of = yield self.or_
            self._expect(",")
            sessions = yield self.or_
            end = self._close().end
            return self._mark(_build(Window, (start, end), type="window", fn=word, of=of, sessions=sessions),
                              start, end)
        if fn == "rank":
            self._open()
            of = yield self.or_
            self._expect(",")
            direction = self._word(("asc", "desc"), "The second input of rank")
            within = None
            if self._is("op", ","):
                self._next()
                if not self._is("name", "within"):
                    raise self._unexpected()
                self._next()
                self._expect("=")
                within = yield self.atom
                if not isinstance(within, Ref):
                    raise TextError("bad_argument", "within is a field, such as within=px.sector.",
                                    (self._start(within), self._end(within)))
            end = self._close().end
            return self._mark(_build(Rank, (start, end), type="rank", of=of, direction=direction, within=within),
                              start, end)
        if fn not in _FUNCTIONS:
            raise TextError("unknown_function", f"{fn} is not a function. Check its name.", (name.start, name.end))
        args, end = yield self._args
        span = (start, end)
        if fn in ("all", "any"):
            if len(args) != 1:
                word = "and" if fn == "all" else "or"
                raise TextError("bad_arguments", f"{fn}( ) takes one condition. Join more conditions with {word}.",
                                span)
            return self._mark(_build(All if fn == "all" else Any_, span, type=fn, items=args), *span)
        if fn in _LIST_CALLS:
            return self._mark(_build(_LIST_CALLS[fn], span, type=fn, args=args), *span)
        names = _ARITY[fn]
        if len(args) != len(names):
            raise TextError("bad_arguments", f"{fn} takes {len(names)} input{'s' if len(names) > 1 else ''}: "
                            f"{', '.join(names)}.", span)
        return self._mark(_build(_CALL_CLASSES[fn], span, type=fn, **dict(zip(names, args))), *span)


def _needs_table(field_name: str, prefix: str) -> str:
    return f"{field_name} needs its table name. Write it as {prefix}.{field_name}."


def _number(text: str) -> int | float:
    if "." in text or "e" in text or "E" in text:
        value = float(text)
        if not math.isfinite(value):
            raise ValueError(text)
        return value
    return int(text)


def _parse(text: str) -> tuple[Node, dict[int, Span]]:
    parser = _Parser(text)
    try:
        node = parser.parse()
    except ValueError as exc:
        if isinstance(exc, TextError):
            raise
        raise TextError("invalid_expression", f"This number is too large to use: {exc}.", (0, len(text))) from None
    return node, parser.spans


def parse_text(text: str) -> Node:
    """Read text into an expression tree. Raises :class:`TextError` with a spanned diagnostic."""
    return _parse(text)[0]


def text_spans(text: str) -> tuple[Node, dict[str, Span]]:
    """The tree of ``text`` and each node's span, keyed by its path in the tree (``""`` is the root)."""
    node, by_id = _parse(text)
    out: dict[str, Span] = {}

    def walk(n: Node, path: str) -> None:
        out[path] = by_id[id(n)]
        for part, child in n.children():
            walk(child, f"{path}.{part}" if path else part)

    walk(node, "")
    return node, out


# --- depth (MAX_DEPTH) ----------------------------------------------------------------------


def too_deep(node: Node) -> bool:
    """Whether ``node``'s tree is more than :data:`MAX_DEPTH` levels deep. Walks on a list, not the stack."""
    stack = [(node, 1)]
    while stack:
        n, depth = stack.pop()
        if depth > MAX_DEPTH:
            return True
        stack.extend((child, depth + 1) for _, child in n.children())
    return False


def _first_too_deep_def(data: Any, defs: Mapping[str, Any]) -> str | None:
    """The path of the first ``def`` reference through which ``data``, with its defs written in,
    is more than :data:`MAX_DEPTH` levels deep; ``""`` when it is that deep without one; None when
    it is not. Each JSON object is a level. A def the document lacks, or a cycle, is left to
    ``inline_defs`` to report. Walks on a list, not the stack."""
    stack: list[tuple[Any, int, tuple[str, ...], str, str | None]] = [(data, 1, (), "", None)]
    while stack:
        item, depth, seen, path, via = stack.pop()
        if isinstance(item, list):
            stack.extend((v, depth, seen, f"{path}[{i}]", via) for i, v in reversed(list(enumerate(item))))
            continue
        if not isinstance(item, Mapping):
            continue
        if item.get("type") == "ref" and item.get("ns") == "def":
            name = item.get("field")
            if isinstance(name, str) and name in defs and name not in seen:
                stack.append((defs[name], depth, (*seen, name), path, path if via is None else via))
            continue
        if depth > MAX_DEPTH:
            return "" if via is None else via
        stack.extend((v, depth + 1, seen, _join(path, str(k)), via) for k, v in reversed(list(item.items())))
    return None


# --- printer --------------------------------------------------------------------------------

_OR, _AND, _NOT, _CMP, _ADD, _MUL, _ATOM = range(1, 8)
_CMP_SYMBOL = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "==", "neq": "!="}
_ARITH = {"add": ("+", _ADD), "sub": ("-", _ADD), "mul": ("*", _MUL), "div": ("/", _MUL)}


class _Unwritable(Exception):
    pass


def _level(node: Node) -> int:
    t = node.type
    if t == "any" and len(node.items) > 1:
        return _OR
    if t == "all" and len(node.items) > 1:
        return _AND
    if t == "not":
        return _NOT
    if t in _CMP_SYMBOL or t == "in":
        return _CMP
    if t in _ARITH:
        return _ARITH[t][1]
    return _ATOM


def _lit(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    raise _Unwritable("This value is not a number, text or true/false, so it has no text form.")


def _ref(node: Ref) -> str:
    if node.ns == "row":
        prefix = field_prefix(node.field)
        if prefix is None:
            raise _Unwritable(f"{node.field} is not a field of a source table, so this condition has no text form. "
                              "It opens read-only.")
        return f"{prefix}.{node.field}"
    return f"{node.ns}.{node.field}"


def _sub(node: Node, minimum: int) -> str:
    text = _write(node)
    return f"({text})" if _level(node) < minimum else text


def _write(node: Node) -> str:
    t = getattr(node, "type", None)
    if t == "lit":
        return _lit(node.value)
    if t == "ref":
        return _ref(node)
    if t in ("all", "any"):
        if len(node.items) == 1:
            return f"{t}({_write(node.items[0])})"
        word, minimum = (" and ", _NOT) if t == "all" else (" or ", _AND)
        return word.join(_sub(item, minimum) for item in node.items)
    if t == "not":
        return f"not {_sub(node.item, _NOT)}"
    if t in _CMP_SYMBOL:
        return f"{_sub(node.left, _ADD)} {_CMP_SYMBOL[t]} {_sub(node.right, _ADD)}"
    if t == "in":
        return f"{_sub(node.value, _ADD)} in ({', '.join(_lit(i) for i in node.items)})"
    if t in _ARITH:
        symbol, level = _ARITH[t]
        return f"{_sub(node.left, level)} {symbol} {_sub(node.right, level + 1)}"
    if t in _LIST_CALLS:
        return f"{t}({', '.join(_write(a) for a in node.args)})"
    if t in _ARITY:
        return f"{t}({', '.join(_write(getattr(node, n)) for n in _ARITY[t])})"
    if t == "window":
        return f"window({node.fn}, {_write(node.of)}, {_write(node.sessions)})"
    if t == "rank":
        within = f", within={_write(node.within)}" if node.within is not None else ""
        return f"rank({_write(node.of)}, {node.direction}{within})"
    raise _Unwritable(f"A {t or type(node).__name__} expression has no text form yet, so it opens read-only.")


@dataclass(frozen=True)
class Printed:
    """What :func:`print_text` gives: the text when the tree is writable, else the reason it isn't."""

    writable: bool
    text: str | None = None
    reason: str | None = None


def tree_key(node: Node) -> str:
    """A comparison key that keeps ``1``, ``1.0`` and ``true`` apart, as the stored JSON does."""
    return json.dumps(node.model_dump(mode="json"), sort_keys=True)


def print_text(tree: Node | Mapping[str, Any]) -> Printed:
    """Write a tree as text, exactly (rule 3).

    The text is returned only when it reads back to an equal tree. A tree with no spelling, a
    document value that is not a valid expression or text that would read back differently gives
    ``writable=False`` and a reason; the tree is never changed.
    """
    if not isinstance(tree, Node):
        if _first_too_deep_def(tree, {}) is not None:
            return Printed(False, reason=_TOO_DEEP_TO_PRINT)
        try:
            tree = _ADAPTER.validate_python(tree)
        except (ValidationError, TypeError, ValueError):
            return Printed(False, reason="This value is not a valid expression, so it opens read-only.")
    if too_deep(tree):
        return Printed(False, reason=_TOO_DEEP_TO_PRINT)
    try:
        text = _write(tree)
    except _Unwritable as exc:
        return Printed(False, reason=str(exc))
    try:
        again = parse_text(text)
    except TextError:
        again = None
    if again is None or tree_key(again) != tree_key(tree):
        return Printed(False, reason="Its text would read back as a different expression, so it opens read-only.")
    return Printed(True, text=text)


# --- checking (rule 5) ----------------------------------------------------------------------

_QUERY_SITE = re.compile(r"^universe\.query\.(where|limit|fields\.([a-z][a-z0-9_]{0,62})|order_by\[(\d+)\]\.expr)$")
_RULE_SITE = re.compile(r"^(universe|alpha|portfolio|risk|execution)\.rules\[(\d+)\]\.when$")
_PART = re.compile(r"[^.\[]+|\[\d+\]")


@dataclass(frozen=True)
class Checked:
    """What :func:`check_text` gives: the tree (None when the text does not parse), its result type
    when the check could type it, and every diagnostic, each with a span into the text."""

    tree: Node | None
    result_type: ResultType | None
    diagnostics: list[Diagnostic] = field(default_factory=list)


def _span_for(path: str, spans: Mapping[str, Span]) -> Span | None:
    parts = [p for p in _PART.findall(path)]
    while True:
        key = "".join(p if p.startswith("[") or not i else "." + p for i, p in enumerate(parts))
        if key in spans:
            return spans[key]
        if not parts:
            return None
        parts.pop()


def _relative(path: str, site: str) -> str | None:
    if path == site:
        return ""
    if path.startswith(site + "."):
        return path[len(site) + 1:]
    return None


def check_text(text: str, site: str, document: Mapping[str, Any]) -> Checked:
    """Parse ``text`` and run the check ``document`` runs at ``site`` (ADR 0107 rule 5).

    ``site`` is a document path: ``universe.query.where``, ``universe.query.limit``,
    ``universe.query.fields.<name>``, ``universe.query.order_by[<i>].expr`` or
    ``<slot>.rules[<i>].when``. A Universe site runs :func:`check_query`; a rule ``when`` runs
    :func:`validate_rules` with the slot's namespaces and the catalog the document gives its rules.
    No rule is added here. Each diagnostic carries the span of the node it names.

    The document is read only as the site's context: its defs, the params' types, the query's
    fields, whether it has a regime, the group limits' ``by`` and the site itself. An unfinished
    draft elsewhere in the document is not this site's problem, so it is not reported here
    (``validate_document`` reports it). A def or param the text names that the document lacks is.
    """
    from ..document import DocumentError, inline_defs  # the document imports this package

    query_site = _QUERY_SITE.match(site)
    rule_site = _RULE_SITE.match(site)
    if query_site is None and rule_site is None:
        raise ValueError(f"unknown expression site {site!r}")
    try:
        tree, spans = text_spans(text)
    except TextError as exc:
        return Checked(None, None, [exc.diagnostic])

    def spanned(diags: list[Diagnostic]) -> list[Diagnostic]:
        out = []
        for d in diags:
            rel = _relative(d.path, site)
            out.append(replace(d, span=_span_for(rel, spans) if rel is not None else None))
        return out

    doc = _context(document)
    deep = _first_too_deep_def(tree.model_dump(mode="json"), doc.defs)
    if deep is not None:
        return Checked(tree, None, spanned([Diagnostic("too_deep", _join(site, deep) if deep else site, _TOO_DEEP_WITH_DEFS)]))
    try:
        expanded = _ADAPTER.validate_python(inline_defs(tree.model_dump(mode="json"), doc.defs))
    except DocumentError as exc:
        # A def the document doesn't declare, or a cycle: name the first def reference that causes it.
        refs = [p for p, n in _walk(tree) if isinstance(n, Ref) and n.ns == "def"]
        missing = [p for p, n in _walk(tree) if isinstance(n, Ref) and n.ns == "def" and n.field not in doc.defs]
        where = (missing or refs or [""])[0]
        return Checked(tree, None, spanned([replace(d, path=_join(site, where)) for d in exc.diagnostics]))

    if query_site is not None:
        return _check_query_site(tree, expanded, doc, site, query_site, spanned)
    return _check_rule_site(tree, expanded, doc, site, rule_site, spanned)


def _get(data: Any, *keys: str) -> Any:
    for key in keys:
        data = data.get(key) if isinstance(data, Mapping) else None
    return data


def _context(document: Mapping[str, Any]) -> Any:
    """The parts of ``document`` a site's check reads, each kept only where the document states it.

    The result has the attributes :func:`rules_catalog` and ``_param_specs`` read, so the check
    uses the same catalog as ``validate_document``; nothing is filled in. A query field that
    isn't a valid expression yet, a param without a type and a group limit without a ``by`` are
    left out, so a site that reads one gets that site's own unknown-field diagnostic.
    """
    from types import SimpleNamespace

    from ..document import DocumentError, inline_defs

    def mapping(*keys: str) -> Mapping[str, Any]:
        value = _get(document, *keys)
        return value if isinstance(value, Mapping) else {}

    def items(*keys: str) -> list[Any]:
        value = _get(document, *keys)
        return value if isinstance(value, list) else []

    defs = dict(mapping("defs"))
    params = {name: SimpleNamespace(type=spec.get("type")) for name, spec in mapping("params").items()
              if isinstance(spec, Mapping) and spec.get("type") in ("number", "bool", "string")}
    fields: dict[str, Node] = {}
    for name, raw in mapping("universe", "query", "fields").items():
        if _first_too_deep_def(raw, defs) is not None:
            continue
        try:
            fields[name] = _ADAPTER.validate_python(inline_defs(raw, defs))
        except (DocumentError, ValidationError):
            continue
    groups = [SimpleNamespace(by=g["by"]) for g in items("portfolio", "allocation", "groups")
              if isinstance(g, Mapping) and isinstance(g.get("by"), str)]
    rules = {slot: len(items(slot, "rules")) for slot in ("universe", "alpha", "portfolio", "risk", "execution")}
    order_by = items("universe", "query", "order_by")
    return SimpleNamespace(
        defs=defs,
        params=params,
        universe=SimpleNamespace(query=SimpleNamespace(
            fields=fields, order_by_count=len(order_by))),
        regime=_get(document, "regime"),
        portfolio=SimpleNamespace(allocation=SimpleNamespace(groups=groups)),
        rule_count=rules,
    )


def _walk(node: Node, path: str = ""):
    yield path, node
    for part, child in node.children():
        yield from _walk(child, _join(path, part))


def _join(path: str, part: str) -> str:
    return f"{path}.{part}" if path else part


def _check_query_site(tree, expanded, doc, site, m, spanned) -> Checked:
    from ..document import _param_specs, prefixed
    from .query import QUERY_NAMESPACES, OrderKey, Query, check_query
    from .schema import CheckContext, FieldCatalog
    from .screener import screener_catalog

    # Only the site's own expression is checked, so the rest of the query may be unfinished.
    kind = m.group(1)
    if kind == "where":
        query = Query.model_construct(fields={}, where=expanded, order_by=[], limit=None)
    elif kind == "limit":
        query = Query.model_construct(fields={}, where=None, order_by=[], limit=expanded)
    elif m.group(2) is not None:
        query = Query.model_construct(fields={m.group(2): expanded}, where=None, order_by=[], limit=None)
    else:
        i = int(m.group(3))
        if i > doc.universe.query.order_by_count:
            raise ValueError(f"no sort key at {site!r}")
        # check_query names a key by its index; the keys before it are this one again, and filtered out below.
        query = Query.model_construct(fields={}, where=None, order_by=[OrderKey(expr=expanded)] * (i + 1), limit=None)
    catalog = FieldCatalog(list(screener_catalog()) + _param_specs(doc))
    diags = prefixed("universe.query", check_query(query, catalog))
    diags = [d for d in diags if _relative(d.path, site) is not None]
    typed = expanded.check(CheckContext(catalog, QUERY_NAMESPACES, "sql"), "")
    return Checked(tree, typed.type if typed is not None else None, spanned(diags))


def _check_rule_site(tree, expanded, doc, site, m, spanned) -> Checked:
    from ..document import prefixed, rules_catalog
    from ..rules.slots import SLOT_RULES
    from ..rules.validate import _check as check_when
    from .schema import CheckContext

    slot, i = m.group(1), int(m.group(2))
    if i >= doc.rule_count[slot]:
        raise ValueError(f"no rule at {site!r}")
    # validate_rules' check of one when: this rule's label and actions, and the other rules, may be unfinished.
    catalog = rules_catalog(doc)
    diags = prefixed(slot, check_when(expanded, catalog, SLOT_RULES[slot].namespaces, f"rules[{i}].when", "bool"))
    diags = [d for d in diags if _relative(d.path, site) is not None]
    typed = expanded.check(CheckContext(catalog, SLOT_RULES[slot].namespaces, "python"), "")
    return Checked(tree, typed.type if typed is not None else None, spanned(diags))


__all__ = [
    "MAX_DEPTH",
    "Checked",
    "Printed",
    "Span",
    "TextError",
    "check_text",
    "field_prefix",
    "parse_text",
    "print_text",
    "text_spans",
    "too_deep",
    "tree_key",
]
