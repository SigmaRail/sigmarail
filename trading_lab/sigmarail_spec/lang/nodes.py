"""Typed expression nodes of the SigmaRail expression language (ADR 0004).

Every node is a frozen Pydantic model that validates its own shape, checks its types and
price bases against a :class:`FieldCatalog`, evaluates itself in Python with three-valued
logic (ADR 0003) and describes itself in plain English. SQL lowering is registered in
SigmaRail core by node type (ADR 0018), so this module depends on Pydantic only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from .schema import CheckContext, Typed
from .values import UNKNOWN, Basis, ResultType, Value

_NAME = r"^[a-z][a-z0-9_]{0,62}$"

_NS_LABELS = {
    "param": "parameter ", "pos": "position ", "order": "order ", "acct": "account ",
    "sym": "symbol ", "cand": "candidate ",
}


class EvaluationError(ValueError):
    """An expression cannot be evaluated with the supplied inputs."""


@dataclass(frozen=True)
class EvalContext:
    """Values available to one evaluation, keyed by ``(namespace, field)``.

    ``None`` means the value is unknown, for example too little history. A key that is
    absent means the caller did not supply the field, which is an error, not unknown.
    """

    values: Mapping[tuple[str, str], Any]


class Node(BaseModel):
    """Base class: frozen, extra fields rejected, discriminated by ``type``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    result_hint: ClassVar[ResultType | None] = None

    def children(self) -> tuple[tuple[str, Node], ...]:
        return ()

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        raise NotImplementedError

    def evaluate(self, ctx: EvalContext) -> Value:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


def _join(path: str, part: str) -> str:
    return f"{path}.{part}" if path else part


def _fmt_number(value: float) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value:,}" if isinstance(value, int) else repr(value)


def _wrap(node: Node) -> str:
    text = node.describe()
    return f"({text})" if isinstance(node, (All, Any_, Add, Sub, Mul, Div, If)) else text


def _same_basis(cx: CheckContext, path: str, a: Typed, b: Typed, what: str) -> Basis | None:
    if a.basis == b.basis or b.basis == "none":
        return a.basis
    if a.basis == "none":
        return b.basis
    cx.error("basis_mismatch", path, f"{what} mixes price bases {a.basis!r} and {b.basis!r}")
    return None


# --- leaves ---------------------------------------------------------------------------


class Lit(Node):
    """A typed constant: a number, a string or a boolean."""

    type: Literal["lit"] = "lit"
    value: StrictBool | StrictInt | StrictFloat | StrictStr

    @field_validator("value")
    @classmethod
    def _finite(cls, value: Any) -> Any:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("numeric literal must be finite")
        return value

    @property
    def result_type(self) -> ResultType:
        if isinstance(self.value, bool):
            return "bool"
        if isinstance(self.value, str):
            return "string"
        return "number"

    def check(self, cx: CheckContext, path: str = "") -> Typed:
        return Typed(self.result_type)

    def evaluate(self, ctx: EvalContext) -> Value:
        return self.value

    def describe(self) -> str:
        if isinstance(self.value, bool):
            return "true" if self.value else "false"
        if isinstance(self.value, str):
            return f'"{self.value}"'
        return _fmt_number(self.value)


class Ref(Node):
    """A named value in a namespace, such as ``row.closeunadj`` or ``pos.entry_price``."""

    type: Literal["ref"] = "ref"
    ns: str = Field(pattern=_NAME)
    field: str = Field(pattern=_NAME)

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        if self.ns not in cx.namespaces:
            cx.error("namespace_not_allowed", path, f"namespace {self.ns!r} is not available here")
            return None
        spec = cx.catalog.get(self.ns, self.field)
        if spec is None:
            cx.error("unknown_field", path, f"{self.ns}.{self.field} does not exist")
            return None
        if cx.backend is not None and cx.backend not in spec.backends:
            cx.error("backend_unsupported", path, f"{self.ns}.{self.field} cannot be evaluated in {cx.backend}")
            return None
        return Typed(spec.type, spec.basis)

    def evaluate(self, ctx: EvalContext) -> Value:
        key = (self.ns, self.field)
        if key not in ctx.values:
            raise EvaluationError(f"{self.ns}.{self.field} was not supplied")
        value = ctx.values[key]
        return UNKNOWN if value is None else value

    def describe(self) -> str:
        return _NS_LABELS.get(self.ns, "") + self.field


# --- comparisons ----------------------------------------------------------------------


class _Compare(Node):
    left: Expr
    right: Expr
    word: ClassVar[str]
    numeric_only: ClassVar[bool] = True

    def children(self):
        return (("left", self.left), ("right", self.right))

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        a = self.left.check(cx, _join(path, "left"))
        b = self.right.check(cx, _join(path, "right"))
        if a is None or b is None:
            return None
        if self.numeric_only and (a.type != "number" or b.type != "number"):
            cx.error("type_mismatch", path, f"{self.type} compares numbers, got {a.type} and {b.type}")
            return None
        if a.type != b.type:
            cx.error("type_mismatch", path, f"{self.type} compares values of one type, got {a.type} and {b.type}")
            return None
        if a.type == "number" and _same_basis(cx, path, a, b, "comparison") is None:
            return None
        return Typed("bool")

    def evaluate(self, ctx: EvalContext) -> Value:
        a = self.left.evaluate(ctx)
        b = self.right.evaluate(ctx)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        return self._op(a, b)

    def _op(self, a: Any, b: Any) -> bool:
        raise NotImplementedError

    def describe(self) -> str:
        return f"{_wrap(self.left)} {self.word} {_wrap(self.right)}"


class Gt(_Compare):
    type: Literal["gt"] = "gt"
    word: ClassVar[str] = "is above"

    def _op(self, a, b):
        return a > b


class Gte(_Compare):
    type: Literal["gte"] = "gte"
    word: ClassVar[str] = "is at least"

    def _op(self, a, b):
        return a >= b


class Lt(_Compare):
    type: Literal["lt"] = "lt"
    word: ClassVar[str] = "is below"

    def _op(self, a, b):
        return a < b


class Lte(_Compare):
    type: Literal["lte"] = "lte"
    word: ClassVar[str] = "is at most"

    def _op(self, a, b):
        return a <= b


class Eq(_Compare):
    type: Literal["eq"] = "eq"
    word: ClassVar[str] = "equals"
    numeric_only: ClassVar[bool] = False

    def _op(self, a, b):
        return a == b


class Neq(_Compare):
    type: Literal["neq"] = "neq"
    word: ClassVar[str] = "does not equal"
    numeric_only: ClassVar[bool] = False

    def _op(self, a, b):
        return a != b


class In(Node):
    """True when ``value`` equals one of the listed constants."""

    type: Literal["in"] = "in"
    value: Expr
    items: list[StrictBool | StrictInt | StrictFloat | StrictStr] = Field(min_length=1, max_length=1000)

    def children(self):
        return (("value", self.value),)

    def _item_type(self, item: Any) -> ResultType:
        return Lit(value=item).result_type

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        t = self.value.check(cx, _join(path, "value"))
        if t is None:
            return None
        bad = sorted({self._item_type(i) for i in self.items} - {t.type})
        if bad:
            cx.error("type_mismatch", _join(path, "items"), f"items must all be {t.type}, found {', '.join(bad)}")
            return None
        return Typed("bool")

    def evaluate(self, ctx: EvalContext) -> Value:
        v = self.value.evaluate(ctx)
        return UNKNOWN if v is UNKNOWN else v in self.items

    def describe(self) -> str:
        return f"{_wrap(self.value)} is one of " + ", ".join(Lit(value=i).describe() for i in self.items)


# --- boolean logic --------------------------------------------------------------------


class _BoolList(Node):
    items: list[Expr] = Field(min_length=1, max_length=200)

    def children(self):
        return tuple((f"items[{i}]", n) for i, n in enumerate(self.items))

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        ok = True
        for part, node in self.children():
            t = node.check(cx, _join(path, part))
            if t is None:
                ok = False
            elif t.type != "bool":
                cx.error("type_mismatch", _join(path, part), f"{self.type} needs true/false items, got {t.type}")
                ok = False
        return Typed("bool") if ok else None


class All(_BoolList):
    """True when every item is true (three-valued AND)."""

    type: Literal["all"] = "all"

    def evaluate(self, ctx: EvalContext) -> Value:
        unknown = False
        for node in self.items:
            v = node.evaluate(ctx)
            if v is False:
                return False
            unknown = unknown or v is UNKNOWN
        return UNKNOWN if unknown else True

    def describe(self) -> str:
        return " and ".join(_wrap(n) for n in self.items)


class Any_(_BoolList):
    """True when any item is true (three-valued OR)."""

    type: Literal["any"] = "any"

    def evaluate(self, ctx: EvalContext) -> Value:
        unknown = False
        for node in self.items:
            v = node.evaluate(ctx)
            if v is True:
                return True
            unknown = unknown or v is UNKNOWN
        return UNKNOWN if unknown else False

    def describe(self) -> str:
        return " or ".join(_wrap(n) for n in self.items)


class Not(Node):
    """Negation; ``not UNKNOWN`` is ``UNKNOWN``."""

    type: Literal["not"] = "not"
    item: Expr

    def children(self):
        return (("item", self.item),)

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        t = self.item.check(cx, _join(path, "item"))
        if t is None:
            return None
        if t.type != "bool":
            cx.error("type_mismatch", path, f"not needs a true/false item, got {t.type}")
            return None
        return Typed("bool")

    def evaluate(self, ctx: EvalContext) -> Value:
        v = self.item.evaluate(ctx)
        return UNKNOWN if v is UNKNOWN else not v

    def describe(self) -> str:
        return f"not ({self.item.describe()})"


# --- arithmetic -----------------------------------------------------------------------


class _Arith(Node):
    left: Expr
    right: Expr
    symbol: ClassVar[str]

    def children(self):
        return (("left", self.left), ("right", self.right))

    def _numbers(self, cx: CheckContext, path: str) -> tuple[Typed, Typed] | None:
        a = self.left.check(cx, _join(path, "left"))
        b = self.right.check(cx, _join(path, "right"))
        if a is None or b is None:
            return None
        if a.type != "number" or b.type != "number":
            cx.error("type_mismatch", path, f"{self.type} needs numbers, got {a.type} and {b.type}")
            return None
        return a, b

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        pair = self._numbers(cx, path)
        if pair is None:
            return None
        basis = _same_basis(cx, path, *pair, what=self.type)
        return None if basis is None else Typed("number", basis)

    def evaluate(self, ctx: EvalContext) -> Value:
        a = self.left.evaluate(ctx)
        b = self.right.evaluate(ctx)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        return self._op(float(a), float(b))

    def _op(self, a: float, b: float) -> Value:
        raise NotImplementedError

    def describe(self) -> str:
        return f"{_wrap(self.left)} {self.symbol} {_wrap(self.right)}"


class Add(_Arith):
    type: Literal["add"] = "add"
    symbol: ClassVar[str] = "+"

    def _op(self, a, b):
        return a + b


class Sub(_Arith):
    type: Literal["sub"] = "sub"
    symbol: ClassVar[str] = "-"

    def _op(self, a, b):
        return a - b


class Mul(_Arith):
    """Multiplication. At most one side may carry a price basis."""

    type: Literal["mul"] = "mul"
    symbol: ClassVar[str] = "×"

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        pair = self._numbers(cx, path)
        if pair is None:
            return None
        a, b = pair
        if a.basis != "none" and b.basis != "none":
            cx.error("basis_mismatch", path, "mul of two priced values has no meaningful basis")
            return None
        return Typed("number", a.basis if a.basis != "none" else b.basis)

    def _op(self, a, b):
        return a * b


class Div(_Arith):
    """Division; dividing by zero is ``UNKNOWN``. A ratio of two same-basis values is scale-free."""

    type: Literal["div"] = "div"
    symbol: ClassVar[str] = "/"

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        pair = self._numbers(cx, path)
        if pair is None:
            return None
        a, b = pair
        if b.basis == "none":
            return Typed("number", a.basis)
        if a.basis == b.basis:
            return Typed("number", "none")
        cx.error("basis_mismatch", path, f"div of {a.basis!r} by {b.basis!r} mixes price bases")
        return None

    def _op(self, a, b):
        return UNKNOWN if b == 0 else a / b


class _NumberList(Node):
    args: list[Expr] = Field(min_length=2, max_length=50)

    def children(self):
        return tuple((f"args[{i}]", n) for i, n in enumerate(self.args))

    def _common(self, cx: CheckContext, path: str, *, want: ResultType | None) -> Typed | None:
        types: list[Typed] = []
        for part, node in self.children():
            t = node.check(cx, _join(path, part))
            if t is None:
                return None
            types.append(t)
        first = types[0]
        for t in types[1:]:
            if t.type != first.type:
                cx.error("type_mismatch", path, f"{self.type} needs arguments of one type, got {first.type} and {t.type}")
                return None
        if want is not None and first.type != want:
            cx.error("type_mismatch", path, f"{self.type} needs {want} arguments, got {first.type}")
            return None
        basis: Basis = "none"
        for t in types:
            merged = _same_basis(cx, path, Typed(first.type, basis), t, self.type) if first.type == "number" else "none"
            if merged is None:
                return None
            basis = merged
        return Typed(first.type, basis)


class Min(_NumberList):
    type: Literal["min"] = "min"

    def check(self, cx, path=""):
        return self._common(cx, path, want="number")

    def evaluate(self, ctx):
        values = [n.evaluate(ctx) for n in self.args]
        return UNKNOWN if any(v is UNKNOWN for v in values) else min(float(v) for v in values)

    def describe(self):
        return "the smaller of " + ", ".join(_wrap(n) for n in self.args)


class Max(_NumberList):
    type: Literal["max"] = "max"

    def check(self, cx, path=""):
        return self._common(cx, path, want="number")

    def evaluate(self, ctx):
        values = [n.evaluate(ctx) for n in self.args]
        return UNKNOWN if any(v is UNKNOWN for v in values) else max(float(v) for v in values)

    def describe(self):
        return "the larger of " + ", ".join(_wrap(n) for n in self.args)


class Abs(Node):
    type: Literal["abs"] = "abs"
    arg: Expr

    def children(self):
        return (("arg", self.arg),)

    def check(self, cx, path=""):
        t = self.arg.check(cx, _join(path, "arg"))
        if t is None:
            return None
        if t.type != "number":
            cx.error("type_mismatch", path, f"abs needs a number, got {t.type}")
            return None
        return t

    def evaluate(self, ctx):
        v = self.arg.evaluate(ctx)
        return UNKNOWN if v is UNKNOWN else abs(float(v))

    def describe(self):
        return f"the absolute value of {_wrap(self.arg)}"


# --- handling unknown values ----------------------------------------------------------


class IsKnown(Node):
    """True when the argument can be computed; never ``UNKNOWN``."""

    type: Literal["is_known"] = "is_known"
    arg: Expr

    def children(self):
        return (("arg", self.arg),)

    def check(self, cx, path=""):
        return None if self.arg.check(cx, _join(path, "arg")) is None else Typed("bool")

    def evaluate(self, ctx):
        return self.arg.evaluate(ctx) is not UNKNOWN

    def describe(self):
        return f"{_wrap(self.arg)} is known"


class Coalesce(_NumberList):
    """The first argument that is known, else ``UNKNOWN``."""

    type: Literal["coalesce"] = "coalesce"

    def check(self, cx, path=""):
        return self._common(cx, path, want=None)

    def evaluate(self, ctx):
        for node in self.args:
            v = node.evaluate(ctx)
            if v is not UNKNOWN:
                return v
        return UNKNOWN

    def describe(self):
        return ", or else ".join(_wrap(n) for n in self.args)


class If(Node):
    """``then`` when ``when`` is true, ``otherwise`` when false, ``UNKNOWN`` when unknown."""

    type: Literal["if"] = "if"
    when: Expr
    then: Expr
    otherwise: Expr

    def children(self):
        return (("when", self.when), ("then", self.then), ("otherwise", self.otherwise))

    def check(self, cx, path=""):
        w = self.when.check(cx, _join(path, "when"))
        a = self.then.check(cx, _join(path, "then"))
        b = self.otherwise.check(cx, _join(path, "otherwise"))
        if w is None or a is None or b is None:
            return None
        if w.type != "bool":
            cx.error("type_mismatch", _join(path, "when"), f"if needs a true/false condition, got {w.type}")
            return None
        if a.type != b.type:
            cx.error("type_mismatch", path, f"if branches must have one type, got {a.type} and {b.type}")
            return None
        basis = _same_basis(cx, path, a, b, "if") if a.type == "number" else "none"
        return None if basis is None else Typed(a.type, basis)

    def evaluate(self, ctx):
        w = self.when.evaluate(ctx)
        if w is UNKNOWN:
            return UNKNOWN
        return self.then.evaluate(ctx) if w else self.otherwise.evaluate(ctx)

    def describe(self):
        return f"if {self.when.describe()} then {_wrap(self.then)} otherwise {_wrap(self.otherwise)}"


class Rank(Node):
    """Percentile rank, 0 to 1, of ``of`` among the query's rows on the session (ADR 0034).

    Only rows that pass the query's ``where`` count; ``order_by`` and ``limit`` do not change
    it. ``desc`` gives the highest value 1, ``asc`` the lowest. ``within`` ranks inside each
    group of a row field. Ties share their average rank; a row with an unknown ``of`` has an
    unknown rank and is left out of the others' denominator. Computed in SQL only: rules read
    the result as a row field.

    A held symbol that fails ``where`` (``row.in_universe`` false) is ranked against the same
    population: it gets the percentile it would have if it were added to those rows, and no
    member's rank changes (ADR 0041).
    """

    type: Literal["rank"] = "rank"
    of: Expr
    direction: Literal["asc", "desc"]
    within: Ref | None = None

    def children(self):
        out: tuple[tuple[str, Node], ...] = (("of", self.of),)
        return out + ((("within", self.within),) if self.within is not None else ())

    def check(self, cx, path=""):
        if cx.backend != "sql":
            cx.error("rank_sql_only", path, "rank is computed in the Universe query; read its result as a row field")
            return None
        if _contains(self.of, Rank):
            cx.error("nested_rank", _join(path, "of"), "rank can't be taken of another rank")
            return None
        typed = self.of.check(cx, _join(path, "of"))
        if typed is None:
            return None
        if typed.type != "number":
            cx.error("type_mismatch", _join(path, "of"), f"rank needs a number, got {typed.type}")
            return None
        if self.within is not None:
            if self.within.ns != "row":
                cx.error("namespace_not_allowed", _join(path, "within"), "within must be a row field")
                return None
            group = self.within.check(cx, _join(path, "within"))
            if group is None:
                return None
        return Typed("number")

    def evaluate(self, ctx):
        raise EvaluationError("rank is computed in SQL; read its result as a row field")

    def describe(self):
        side = "highest" if self.direction == "desc" else "lowest"
        text = f"the percentile rank of {_wrap(self.of)} ({side} = 1)"
        return text + (f" within {self.within.describe()}" if self.within is not None else "")


def _contains(node: Node, cls: type[Node]) -> bool:
    return isinstance(node, cls) or any(_contains(child, cls) for _, child in node.children())


Expr = Annotated[
    Lit | Ref | Gt | Gte | Lt | Lte | Eq | Neq | In | All | Any_ | Not | Add | Sub | Mul | Div | Min | Max | Abs | IsKnown | Coalesce | If | Rank,
    Field(discriminator="type"),
]
"""Any expression node."""

NODE_TYPES: tuple[type[Node], ...] = (
    Lit, Ref, Gt, Gte, Lt, Lte, Eq, Neq, In, All, Any_, Not,
    Add, Sub, Mul, Div, Min, Max, Abs, IsKnown, Coalesce, If, Rank,
)

for _cls in NODE_TYPES:
    _cls.model_rebuild()

__all__ = [
    "NODE_TYPES",
    "Abs",
    "Add",
    "All",
    "Any_",
    "Coalesce",
    "Div",
    "Eq",
    "EvalContext",
    "EvaluationError",
    "Expr",
    "Gt",
    "Gte",
    "If",
    "In",
    "IsKnown",
    "Lit",
    "Lt",
    "Lte",
    "Max",
    "Min",
    "Mul",
    "Neq",
    "Node",
    "Not",
    "Rank",
    "Ref",
    "Sub",
]
