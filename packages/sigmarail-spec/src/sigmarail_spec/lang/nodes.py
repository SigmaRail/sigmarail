"""Typed expression nodes of the SigmaRail expression language (ADR 0004).

Every node is a frozen Pydantic model that validates its own shape, checks its types and
price bases against a :class:`FieldCatalog`, evaluates itself in Python with three-valued
logic (ADR 0003) and describes itself in plain English. SQL lowering is registered in
SigmaRail core by node type (ADR 0018), so this module depends on Pydantic only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal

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

from .schema import CheckContext, Typed, Unit
from .values import UNKNOWN, Basis, ResultType, Value, type_words

_NAME = r"^[a-z][a-z0-9_]{0,62}$"

_NS_LABELS = {
    "param": "parameter ", "pos": "position ", "order": "order ", "acct": "account ",
    "sym": "symbol ", "cand": "candidate ", "grp": "group ",
}

#: Plain titles for field references, keyed by ``(ns, field)``, while a description for a person
#: is built (#671): a reference with a title describes itself by it. Unset, ``describe()`` names
#: fields by namespace and name, as every other caller expects.
FIELD_TITLES: ContextVar[Mapping[tuple[str, str], str] | None] = ContextVar("sigmarail_field_titles",
                                                                           default=None)


class EvaluationError(ValueError):
    """An expression cannot be evaluated with the supplied inputs."""


@dataclass(frozen=True)
class EvalContext:
    """Values available to one evaluation, keyed by ``(namespace, field)``.

    ``None`` means the value is unknown, for example too little history. A key that is
    absent means the caller did not supply the field, which is an error, not unknown.
    """

    values: Mapping[tuple[str, str], Any]


def _text(title: str, meaning: str, unit: Unit | None = None,
          values: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    """A node field's plain text for a person (ADR 0088 rule 2): its title and meaning, as Pydantic
    ``title`` and ``description``, and a unit where the field holds one kind of quantity. Enum and
    expression fields have none. ``values`` gives each choice of an enum its own title (ADR 0096).
    """
    extra: dict[str, Any] = {}
    if unit:
        extra["unit"] = unit
    if values:
        extra["values"] = values
    return {"title": title, "description": meaning, **({"json_schema_extra": extra} if extra else {})}


class Node(BaseModel):
    """Base class: frozen, extra fields rejected, discriminated by ``type``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    result_hint: ClassVar[ResultType | None] = None
    #: Plain text for a person (ADR 0088 rule 1): a short name, what the node returns with its
    #: price basis and when it is unknown, and one sentence that shows it as ``describe()`` writes it.
    title: ClassVar[str] = ""
    meaning: ClassVar[str] = ""
    example: ClassVar[str] = ""
    #: The node's group in :data:`NODE_GROUPS`, whose other members a Learn topic shows beside it
    #: (ADR 0088, amended 2026-12-14).
    group: ClassVar[str] = ""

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
    return f"({text})" if isinstance(node, (All, Any_, Add, Sub, Mul, Div, If, _History)) else text


def _same_basis(cx: CheckContext, path: str, a: Typed, b: Typed, what: str) -> Basis | None:
    if a.basis == b.basis or b.basis == "none":
        return a.basis
    if a.basis == "none":
        return b.basis
    cx.error("basis_mismatch", path, f"{what} mixes price bases {a.basis!r} and {b.basis!r}")
    return None


@dataclass(frozen=True)
class NodeGroup:
    """A group of nodes a person learns side by side (ADR 0088, amended 2026-12-14)."""

    id: str
    title: str
    meaning: str


#: Node groups in the order an editor lists them.
NODE_GROUPS: tuple[NodeGroup, ...] = (
    NodeGroup("compare", "Compare",
              "Tests that compare two values, or a value with a list, and give true or false."),
    NodeGroup("combine", "Combine conditions",
              "Join true-or-false conditions: all must hold, any one may hold, or one must not hold."),
    NodeGroup("arithmetic", "Arithmetic",
              "Add, subtract, multiply and divide numbers, keeping track of their price basis."),
    NodeGroup("math", "Math",
              "The smaller or larger of several numbers, a number without its sign, and powers."),
    NodeGroup("unknown", "Unknown values",
              "Test whether a value is known, take the first known value, or choose a value by a condition."),
    NodeGroup("history", "History",
              "Read a stock's own earlier sessions: a value some sessions ago, a figure over recent sessions, "
              "or when a condition last held."),
    NodeGroup("rank", "Rank",
              "Place a stock's value among the other stocks the Universe query passes on the same date."),
    NodeGroup("values", "Values",
              "The building blocks: a value you write, a field, and an adjusted price in traded share terms."),
)


# --- leaves ---------------------------------------------------------------------------


class Lit(Node):
    """A typed constant: a number, a string or a boolean."""

    type: Literal["lit"] = "lit"
    group: ClassVar[str] = "values"
    title: ClassVar[str] = "A value"
    meaning: ClassVar[str] = (
        "A number, text or yes/no value written into the rule. It is always known and has no price basis.")
    value: StrictBool | StrictInt | StrictFloat | StrictStr = Field(**_text(
        "Value", "The number, text or yes/no value, as written."))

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
    group: ClassVar[str] = "values"
    title: ClassVar[str] = "A field"
    meaning: ClassVar[str] = (
        "A value the strategy reads, such as a stock's close or a position's entry price. It keeps the "
        "field's own price basis and is unknown when the field has no value.")
    ns: str = Field(pattern=_NAME, **_text(
        "Namespace", "Which part of the strategy the field belongs to, such as the stock's row, its "
        "position, the account or a parameter. Each slot reads only some of them.", "text"))
    field: str = Field(pattern=_NAME, **_text(
        "Field", "The field's name within its namespace, such as close or entry_price.", "text"))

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
        titles = FIELD_TITLES.get()
        title = titles.get((self.ns, self.field)) if titles else None
        return title or _NS_LABELS.get(self.ns, "") + self.field


# --- comparisons ----------------------------------------------------------------------


def _not_numbers(symbol: str, left: ResultType, right: ResultType) -> str:
    """The message when ``symbol`` (``>``, ``>=``, ``<``, ``<=``) is given a side that is not a number."""
    if left != "number" and right != "number":
        sides = (f"both sides are {type_words(left)}" if left == right
                 else f"the left side is {type_words(left)} and the right side is {type_words(right)}")
        return f"The comparison {symbol} works on two numbers, but {sides}. Use numbers there."
    side, other = ("left", left) if left != "number" else ("right", right)
    return f"The comparison {symbol} works on two numbers, but the {side} side is {type_words(other)}. Use a number there."


class _Compare(Node):
    left: Expr = Field(**_text(
        "Left side", "The first value compared, written on the left. Is above, is at least, is below "
        "and is at most take numbers; equals and does not equal also take text or yes/no values."))
    right: Expr = Field(**_text(
        "Right side", "The value the left side is compared with: the same kind of value, and on the "
        "same price basis when both are prices."))
    word: ClassVar[str]
    symbol: ClassVar[str]
    numeric_only: ClassVar[bool] = True

    def children(self):
        return (("left", self.left), ("right", self.right))

    def check(self, cx: CheckContext, path: str = "") -> Typed | None:
        a = self.left.check(cx, _join(path, "left"))
        b = self.right.check(cx, _join(path, "right"))
        if a is None or b is None:
            return None
        if self.numeric_only and (a.type != "number" or b.type != "number"):
            cx.error("type_mismatch", path, _not_numbers(self.symbol, a.type, b.type))
            return None
        if a.type != b.type:
            cx.error("type_mismatch", path, f"The comparison {self.symbol} needs the same kind of value on both sides, "
                     f"but the left is {type_words(a.type)} and the right is {type_words(b.type)}. Make them "
                     "match.")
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
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Is above"
    meaning: ClassVar[str] = (
        "True when the left number is greater than the right one. Both sides are numbers on the same "
        "price basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“close is above sma50d” is true when the close on the data date is greater than its 50-day "
        "moving average.")
    symbol: ClassVar[str] = ">"
    word: ClassVar[str] = "is above"

    def _op(self, a, b):
        return a > b


class Gte(_Compare):
    type: Literal["gte"] = "gte"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Is at least"
    meaning: ClassVar[str] = (
        "True when the left number is greater than or equal to the right one. Both sides are numbers on "
        "the same price basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“rs_rating is at least 80” is true when the relative strength rating on the data date is 80 or "
        "more.")
    symbol: ClassVar[str] = ">="
    word: ClassVar[str] = "is at least"

    def _op(self, a, b):
        return a >= b


class Lt(_Compare):
    type: Literal["lt"] = "lt"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Is below"
    meaning: ClassVar[str] = (
        "True when the left number is less than the right one. Both sides are numbers on the same price "
        "basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“close is below sma200d” is true when the close on the data date is less than its 200-day moving "
        "average.")
    symbol: ClassVar[str] = "<"
    word: ClassVar[str] = "is below"

    def _op(self, a, b):
        return a < b


class Lte(_Compare):
    type: Literal["lte"] = "lte"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Is at most"
    meaning: ClassVar[str] = (
        "True when the left number is less than or equal to the right one. Both sides are numbers on the "
        "same price basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“sma200d_trend is at most 0.25” is true when the close is no more than 25% above its 200-day "
        "moving average.")
    symbol: ClassVar[str] = "<="
    word: ClassVar[str] = "is at most"

    def _op(self, a, b):
        return a <= b


class Eq(_Compare):
    type: Literal["eq"] = "eq"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Equals"
    meaning: ClassVar[str] = (
        "True when both sides are the same value. Both sides are the same kind of value, numbers on the "
        "same price basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“sector equals \"Technology\"” is true for a stock whose sector on the data date is Technology.")
    symbol: ClassVar[str] = "=="
    word: ClassVar[str] = "equals"
    numeric_only: ClassVar[bool] = False

    def _op(self, a, b):
        return a == b


class Neq(_Compare):
    type: Literal["neq"] = "neq"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Does not equal"
    meaning: ClassVar[str] = (
        "True when the two sides are different values. Both sides are the same kind of value, numbers on "
        "the same price basis, and the result is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“sector does not equal \"Utilities\"” is true for a stock in any sector other than Utilities.")
    symbol: ClassVar[str] = "!="
    word: ClassVar[str] = "does not equal"
    numeric_only: ClassVar[bool] = False

    def _op(self, a, b):
        return a != b


class In(Node):
    """True when ``value`` equals one of the listed constants."""

    type: Literal["in"] = "in"
    group: ClassVar[str] = "compare"
    title: ClassVar[str] = "Is one of"
    meaning: ClassVar[str] = (
        "True when the value equals one of the listed values, which are all the same kind as the value. "
        "The result is unknown when the value is unknown.")
    example: ClassVar[str] = "“sector is one of \"Technology\", \"Healthcare\"” is true for a stock in either sector."
    value: Expr = Field(**_text("Value", "The value looked for in the list."))
    items: list[StrictBool | StrictInt | StrictFloat | StrictStr] = Field(min_length=1, max_length=1000, **_text(
        "Listed values", "The values it may equal, from 1 to 1,000, all the same kind as the value: "
        "numbers, text or yes/no values."))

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
    items: list[Expr] = Field(min_length=1, max_length=200, **_text(
        "Conditions", "The true-or-false conditions it joins, from 1 to 200."))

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
    group: ClassVar[str] = "combine"
    title: ClassVar[str] = "All of"
    meaning: ClassVar[str] = (
        "True when every condition is true. One false condition makes it false even when others are "
        "unknown; otherwise any unknown condition makes it unknown.")
    example: ClassVar[str] = (
        "“close is above sma50d and rs_rating is at least 80” is true only when both hold on the data "
        "date.")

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
    group: ClassVar[str] = "combine"
    title: ClassVar[str] = "Any of"
    meaning: ClassVar[str] = (
        "True when at least one condition is true, even when others are unknown. It is false when every "
        "condition is false and unknown otherwise.")
    example: ClassVar[str] = (
        "“rs_rating is at least 90 or close is above sma50d” is true when either holds on the data date.")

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
    group: ClassVar[str] = "combine"
    title: ClassVar[str] = "Not"
    meaning: ClassVar[str] = (
        "True when the condition is false and false when it is true. An unknown condition stays unknown.")
    example: ClassVar[str] = (
        "“not (close is above sma50d)” is true when the close is at or below its 50-day moving average.")
    item: Expr = Field(**_text("Condition", "The true-or-false condition it turns around."))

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
    left: Expr = Field(**_text("First number", "The first number, written on the left."))
    right: Expr = Field(**_text(
        "Second number", "The second number, written on the right. With plus and minus the two numbers "
        "are on one price basis or one has none; with times at most one is a price; with divided by "
        "the second is a plain number or a price on the first number's basis."))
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
    group: ClassVar[str] = "arithmetic"
    title: ClassVar[str] = "Plus"
    meaning: ClassVar[str] = (
        "The sum of two numbers. Both are on the same price basis, or one has none, and the result keeps "
        "that basis; it is unknown when either side is unknown.")
    example: ClassVar[str] = "“high + atr_14” is the high plus one average true range, a split-adjusted price."
    symbol: ClassVar[str] = "+"

    def _op(self, a, b):
        return a + b


class Sub(_Arith):
    type: Literal["sub"] = "sub"
    group: ClassVar[str] = "arithmetic"
    title: ClassVar[str] = "Minus"
    meaning: ClassVar[str] = (
        "The first number minus the second. Both are on the same price basis, or one has none, and the "
        "result keeps that basis; it is unknown when either side is unknown.")
    example: ClassVar[str] = (
        "“close - sma50d” is how far the close is above its 50-day moving average, a split-adjusted "
        "price.")
    symbol: ClassVar[str] = "-"

    def _op(self, a, b):
        return a - b


class Mul(_Arith):
    """Multiplication. At most one side may carry a price basis."""

    type: Literal["mul"] = "mul"
    group: ClassVar[str] = "arithmetic"
    title: ClassVar[str] = "Times"
    meaning: ClassVar[str] = (
        "The product of two numbers. At most one side is a price, the result keeps that side's price "
        "basis, and it is unknown when either side is unknown.")
    example: ClassVar[str] = "“atr_14 × 2” is twice the average true range, a split-adjusted price."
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
    group: ClassVar[str] = "arithmetic"
    title: ClassVar[str] = "Divided by"
    meaning: ClassVar[str] = (
        "The first number divided by the second. Two prices on the same basis give a ratio with no price "
        "basis, and a price divided by a plain number stays a price; the result is unknown when either "
        "side is unknown or the second is zero.")
    example: ClassVar[str] = (
        "“close / sma200d” is the close as a ratio of its 200-day moving average, with no price basis.")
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
    args: list[Expr] = Field(min_length=2, max_length=50, **_text(
        "Values", "The values, from 2 to 50, in order. They are all the same kind, and the prices "
        "among them are on one price basis."))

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
    group: ClassVar[str] = "math"
    title: ClassVar[str] = "Smaller of"
    meaning: ClassVar[str] = (
        "The smallest of two or more numbers on one price basis, which the result keeps. It is unknown "
        "when any of them is unknown.")
    example: ClassVar[str] = "“the smaller of low, sma20d” is the low or the 20-day moving average, whichever is lower."

    def check(self, cx, path=""):
        return self._common(cx, path, want="number")

    def evaluate(self, ctx):
        values = [n.evaluate(ctx) for n in self.args]
        return UNKNOWN if any(v is UNKNOWN for v in values) else min(float(v) for v in values)

    def describe(self):
        return "the smaller of " + ", ".join(_wrap(n) for n in self.args)


class Max(_NumberList):
    type: Literal["max"] = "max"
    group: ClassVar[str] = "math"
    title: ClassVar[str] = "Larger of"
    meaning: ClassVar[str] = (
        "The largest of two or more numbers on one price basis, which the result keeps. It is unknown "
        "when any of them is unknown.")
    example: ClassVar[str] = (
        "“the larger of high, sma20d” is the high or the 20-day moving average, whichever is higher.")

    def check(self, cx, path=""):
        return self._common(cx, path, want="number")

    def evaluate(self, ctx):
        values = [n.evaluate(ctx) for n in self.args]
        return UNKNOWN if any(v is UNKNOWN for v in values) else max(float(v) for v in values)

    def describe(self):
        return "the larger of " + ", ".join(_wrap(n) for n in self.args)


class Abs(Node):
    type: Literal["abs"] = "abs"
    group: ClassVar[str] = "math"
    title: ClassVar[str] = "Absolute value"
    meaning: ClassVar[str] = (
        "The number without its sign, so a negative number becomes positive. It keeps the price basis and "
        "is unknown when the number is unknown.")
    example: ClassVar[str] = (
        "“the absolute value of sma200d_slope_20d” is how much the 200-day moving average changed over 20 "
        "sessions, up or down.")
    arg: Expr = Field(**_text("Number", "The number whose sign is dropped."))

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


class Pow(Node):
    """``base`` raised to ``exponent`` (ADR 0046 rule 3), for impact models such as the square root
    of ``fill.ordered_quantity × fill.price ÷ row.adv20_dollar``. The result carries no price
    basis: a power of a price is no price. A negative base with a non-integer exponent, or zero
    to a negative power, is ``UNKNOWN``."""

    type: Literal["pow"] = "pow"
    group: ClassVar[str] = "math"
    title: ClassVar[str] = "Power"
    meaning: ClassVar[str] = (
        "The first number raised to the power of the second, with no price basis. It is unknown when "
        "either is unknown, when a negative number is raised to a fractional power, when zero is raised "
        "to a negative power, or when the result is too large.")
    example: ClassVar[str] = (
        "“adv20_dollar to the power 0.5” is the square root of the average daily dollar volume over 20 "
        "sessions.")
    base: Expr = Field(**_text(
        "Base", "The number raised to a power. It may be a price, and the result has no price basis."))
    exponent: Expr = Field(**_text(
        "Exponent", "The power to raise the base to, such as 2 to square it or 0.5 for its square root."))

    def children(self):
        return (("base", self.base), ("exponent", self.exponent))

    def check(self, cx, path=""):
        ok = True
        for name in ("base", "exponent"):
            t = getattr(self, name).check(cx, _join(path, name))
            if t is None:
                ok = False
            elif t.type != "number":
                cx.error("type_mismatch", _join(path, name), f"pow needs a number, got {t.type}")
                ok = False
        return Typed("number", "none") if ok else None

    def evaluate(self, ctx):
        base, exponent = self.base.evaluate(ctx), self.exponent.evaluate(ctx)
        if base is UNKNOWN or exponent is UNKNOWN:
            return UNKNOWN
        base, exponent = float(base), float(exponent)
        if (base < 0 and not exponent.is_integer()) or (base == 0 and exponent < 0):
            return UNKNOWN
        try:
            value = base ** exponent
        except OverflowError:
            return UNKNOWN
        return value if math.isfinite(value) else UNKNOWN

    def describe(self):
        return f"{_wrap(self.base)} to the power {_wrap(self.exponent)}"


# --- handling unknown values ----------------------------------------------------------


class IsKnown(Node):
    """True when the argument can be computed; never ``UNKNOWN``."""

    type: Literal["is_known"] = "is_known"
    group: ClassVar[str] = "unknown"
    title: ClassVar[str] = "Is known"
    meaning: ClassVar[str] = "True when the value is known and false when it is unknown, so it is never unknown itself."
    example: ClassVar[str] = "“position stop is known” is false until a stop has been set on the position."
    arg: Expr = Field(**_text("Value", "The value tested, of any kind."))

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
    group: ClassVar[str] = "unknown"
    title: ClassVar[str] = "First known"
    meaning: ClassVar[str] = (
        "The first of its values, read in order, that is known. The values are all the same kind, prices "
        "on one basis, and the result is unknown only when every value is unknown.")
    example: ClassVar[str] = (
        "“rs_rating_1m, or else rs_rating” is the 1-month relative strength rating, or the overall rating "
        "when the 1-month one is unknown.")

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
    group: ClassVar[str] = "unknown"
    title: ClassVar[str] = "If, then, otherwise"
    meaning: ClassVar[str] = (
        "The first value when the condition is true and the second when it is false. Both values are the "
        "same kind, prices on one basis, and the result is unknown when the condition is unknown.")
    example: ClassVar[str] = (
        "“if close is above sma50d then 1 otherwise 0.5” is 1 when the close is above its 50-day moving "
        "average and 0.5 when it is not.")
    when: Expr = Field(**_text("Condition", "The true-or-false condition that chooses the value."))
    then: Expr = Field(**_text(
        "Value if true", "The value when the condition is true: the same kind as the value if false, and "
        "on the same price basis when both are prices."))
    otherwise: Expr = Field(**_text("Value if false", "The value when the condition is false."))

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
    group: ClassVar[str] = "rank"
    title: ClassVar[str] = "Percentile rank"
    meaning: ClassVar[str] = (
        "Where a stock's number stands among the stocks the Universe query passes on the data date, as a "
        "fraction up to 1 for the top stock, optionally within each group such as each sector. Ties share "
        "their average rank, a stock whose number is unknown gets an unknown rank, and only the Universe "
        "query computes it.")
    example: ClassVar[str] = (
        "“the percentile rank of rs_rating (highest = 1)” gives 1 to the stock with the highest relative "
        "strength rating among those the query passes.")
    of: Expr = Field(**_text(
        "Number ranked", "The number each stock is ranked by. It can't contain another percentile rank."))
    direction: Literal["asc", "desc"] = Field(**_text(
        "Direction", "Which end ranks 1: desc gives 1 to the highest number, asc to the lowest.",
        values={"desc": {"title": "Highest = 1"}, "asc": {"title": "Lowest = 1"}}))
    within: Ref | None = Field(None, **_text(
        "Within each group", "Optionally, a field of the stock's row, such as its sector, whose groups are "
        "each ranked on their own. Left empty, every stock the query passes is ranked together."))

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


# --- converting between price bases (ADR 0043) ----------------------------------------

AS_RAW_RATIO: dict[str, tuple[str, str]] = {
    "split_adjusted": ("closeunadj", "close"),
    "total_return": ("closeunadj", "closeadj"),
}
"""For each basis ``as_raw`` converts from, the row fields of its ratio: traded ÷ adjusted close."""


class AsRaw(Node):
    """``of``, an adjusted price, in the traded share terms of the data date (ADR 0043).

    A ``split_adjusted`` value is multiplied by ``closeunadj ÷ close`` and a ``total_return``
    value by ``closeunadj ÷ closeadj``, both read from the row the value is computed for, so
    one warehouse vintage gives both sides. The result has the ``raw`` basis. An ``of`` that is
    already ``raw`` or has no basis is an error; an unknown input or a zero close gives unknown.
    Computed in SQL only: rules read the result as a row field.
    """

    type: Literal["as_raw"] = "as_raw"
    group: ClassVar[str] = "values"
    title: ClassVar[str] = "In traded share terms"
    meaning: ClassVar[str] = (
        "A split-adjusted or total-return price converted to the price as traded on the data date, by the "
        "ratio of that date's raw close to its adjusted close. The result is a raw price, unknown when "
        "the price is unknown or the close is zero, and only the Universe query computes it.")
    example: ClassVar[str] = (
        "“sma50d in the data date's traded share terms” is the 50-day moving average on the same share "
        "terms as the raw close, so it can be compared with a stop or an entry price.")
    of: Expr = Field(**_text(
        "Adjusted price", "A split-adjusted or total-return price to convert. A raw price, or a number "
        "with no price basis, can't be used."))

    def children(self):
        return (("of", self.of),)

    def check(self, cx, path=""):
        if cx.backend != "sql":
            cx.error("as_raw_sql_only", path,
                     "as_raw is computed in the Universe query; read its result as a row field")
            return None
        typed = self.of.check(cx, _join(path, "of"))
        if typed is None:
            return None
        if typed.type != "number" or typed.basis not in AS_RAW_RATIO:
            got = typed.type if typed.type != "number" else f"a {typed.basis!r} value"
            cx.error("as_raw_basis", _join(path, "of"),
                     f"as_raw converts a split_adjusted or total_return price, got {got}")
            return None
        for name, basis in zip(AS_RAW_RATIO[typed.basis], ("raw", typed.basis)):
            spec = cx.catalog.get("row", name)
            if spec is None or spec.basis != basis:
                cx.error("unknown_field", path, f"as_raw needs row.{name} ({basis}) to convert a {typed.basis} price")
                return None
        return Typed("number", "raw")

    def evaluate(self, ctx):
        raise EvaluationError("as_raw is computed in SQL; read its result as a row field")

    def describe(self):
        return f"{_wrap(self.of)} in the data date's traded share terms"


def _contains(node: Node, cls: type[Node] | tuple[type[Node], ...]) -> bool:
    return isinstance(node, cls) or any(_contains(child, cls) for _, child in node.children())


# --- history over each ticker's own sessions (ADR 0039) -------------------------------

MAX_HISTORY_SESSIONS = 504
"""Largest ``sessions`` of one history node, and of the sum along any nesting path (ADR 0039)."""


#: The text of every history node's ``sessions`` (ADR 0088 rule 2).
_SESSIONS_TEXT = _text(
    "Sessions", "How far back to look, in the stock's own sessions ending at the data date: a whole number "
    "from 1 to 504, or a number parameter. History inside history looks back at most 504 sessions in all.",
    "sessions")


def literal_sessions(node: Node) -> int | None:
    """The whole number 1..504 a ``lit`` gives as ``sessions``, else ``None``."""
    if not isinstance(node, Lit) or isinstance(node.value, (bool, str)):
        return None
    value = float(node.value)
    if not value.is_integer() or not 1 <= value <= MAX_HISTORY_SESSIONS:
        return None
    return int(value)


class _History(Node):
    """A value over the ticker's own screener sessions ending at the data date (ADR 0039).

    ``sessions`` is a whole-number literal or a ``param`` reference, from 1 to 504. The
    result is unknown when the ticker has fewer sessions than the node needs, or when any
    input inside the window is unknown (ADR 0003). Computed in SQL only: rules read the
    result as a row field.
    """

    if TYPE_CHECKING:
        sessions: Node  # declared last in each subclass, so editors show it after the inputs
    #: Input fields, in the order they are declared and checked.
    inputs: ClassVar[tuple[str, ...]]

    def children(self):
        return tuple((name, getattr(self, name)) for name in self.inputs) + (("sessions", self.sessions),)

    def _check_sessions(self, cx: CheckContext, path: str) -> bool:
        where = _join(path, "sessions")
        node = self.sessions
        if isinstance(node, Ref) and node.ns == "param":
            typed = node.check(cx, where)
            if typed is None:
                return False
            if typed.type != "number":
                cx.error("type_mismatch", where, f"sessions must be a number parameter, got {typed.type}")
                return False
            return True
        if isinstance(node, Lit):
            if literal_sessions(node) is None:
                cx.error("sessions_out_of_range", where,
                         f"sessions must be a whole number from 1 to {MAX_HISTORY_SESSIONS}")
                return False
            return True
        cx.error("sessions_not_constant", where, "sessions must be a number literal or a parameter")
        return False

    def _check_inputs(self, cx: CheckContext, path: str) -> dict[str, Typed] | None:
        """Shared checks; returns each input's type, or ``None`` after reporting a problem."""
        if cx.backend != "sql":
            cx.error("history_sql_only", path,
                     f"{self.type} is computed in the Universe query; read its result as a row field")
            return None
        ok = self._check_sessions(cx, path)
        typed: dict[str, Typed] = {}
        for name in self.inputs:
            node = getattr(self, name)
            if _contains(node, Rank):
                cx.error("history_of_rank", _join(path, name),
                         "a rank is taken across rows on one session, so history can't be taken of it")
                ok = False
                continue
            t = node.check(cx, _join(path, name))
            if t is None:
                ok = False
            elif t.basis == "raw":
                # ADR 0049: a raw price carried across sessions is on different share bases after
                # a split. A comparison or same-basis ratio computed within a session is not.
                raw = sorted({f"{r.ns}.{r.field}" for r in _walk_refs(node)
                              if (spec := cx.catalog.get(r.ns, r.field)) is not None and spec.basis == "raw"})
                cx.error("raw_history_input", _join(path, name),
                         f"{', '.join(raw) or 'the input'} is a raw price, which a split inside the window would "
                         "change; compare it within the session, or use a split_adjusted or total_return field")
                ok = False
            else:
                typed[name] = t
        if not ok:
            return None
        if "when" in typed and typed["when"].type != "bool":
            cx.error("type_mismatch", _join(path, "when"),
                     f"{self.type} needs a true/false condition, got {typed['when'].type}")
            return None
        nested = max((history_lookback(getattr(self, n), _one) for n in self.inputs), default=0)
        total = history_lookback(self, _one)
        if nested <= MAX_HISTORY_SESSIONS < total:
            cx.error("history_too_long", path,
                     f"nested history looks back {total} sessions; the most is {MAX_HISTORY_SESSIONS}")
            return None
        return typed

    def _sessions_text(self) -> str:
        n = literal_sessions(self.sessions)
        return str(n) if n is not None else self.sessions.describe()

    def evaluate(self, ctx):
        raise EvaluationError(f"{self.type} is computed in SQL; read its result as a row field")


def _walk_refs(node: Node):
    if isinstance(node, Ref):
        yield node
    for _, child in node.children():
        yield from _walk_refs(child)


def _one(ref: Ref) -> int:
    """Static checks count a parameter as its smallest allowed value; compilation uses the real one."""
    return 1


def history_lookback(node: Node, resolve_param: Any) -> int:
    """Sessions looked back along ``node``'s deepest nesting path of history nodes (ADR 0039).

    A history node adds its ``sessions`` to the most its inputs look back; any other node
    looks back as far as its deepest child, and a leaf 0. ``resolve_param`` maps a ``param``
    reference used as ``sessions`` to a whole number.
    """
    deepest = max((history_lookback(child, resolve_param) for name, child in node.children()
                   if not (isinstance(node, _History) and name == "sessions")), default=0)
    if not isinstance(node, _History):
        return deepest
    n = literal_sessions(node.sessions)
    if n is None:
        n = resolve_param(node.sessions) if isinstance(node.sessions, Ref) else 1
    return deepest + int(n)


class Lag(_History):
    """``of`` as of ``sessions`` sessions before the data date (ADR 0039). Keeps the basis of ``of``."""

    type: Literal["lag"] = "lag"
    group: ClassVar[str] = "history"
    title: ClassVar[str] = "Value some sessions ago"
    meaning: ClassVar[str] = (
        "A value as it was a given number of the stock's sessions before the data date, keeping its price "
        "basis; a raw price can't be used. It is unknown when the stock has too few earlier sessions or "
        "the value was unknown then, and only the Universe query computes it.")
    example: ClassVar[str] = "“close 5 sessions ago” reads the close 5 sessions before the data date."
    of: Expr = Field(**_text(
        "Value", "The value to read as it was before. A raw price can't be used, since a split in between would change it."))
    sessions: Expr = Field(**_SESSIONS_TEXT)
    inputs: ClassVar[tuple[str, ...]] = ("of",)

    def check(self, cx, path=""):
        typed = self._check_inputs(cx, path)
        return None if typed is None else typed["of"]

    def describe(self):
        return f"{_wrap(self.of)} {self._sessions_text()} sessions ago"


WINDOW_FUNCTIONS = ("mean", "max", "min", "sum", "std")
"""Window functions; ``std`` is the population standard deviation."""

_WINDOW_WORDS = {"mean": "average", "max": "highest", "min": "lowest", "sum": "total",
                 "std": "standard deviation"}


class Window(_History):
    """``fn`` of ``of`` over the ``sessions`` sessions ending at the data date (ADR 0039).

    ``std`` is the population standard deviation. Every function keeps the basis of ``of``,
    since its result is in the units of ``of``.
    """

    type: Literal["window"] = "window"
    group: ClassVar[str] = "history"
    title: ClassVar[str] = "Over the last sessions"
    meaning: ClassVar[str] = (
        "The average, highest, lowest, total or standard deviation of a number over the stock's last "
        "sessions up to and including the data date, keeping its price basis; a raw price can't be used. "
        "It is unknown when the stock has too few sessions or the number is unknown on any of them, and "
        "only the Universe query computes it.")
    example: ClassVar[str] = (
        "“the highest of high over the last 20 sessions” is the highest split-adjusted high of the 20 "
        "sessions ending at the data date.")
    fn: Literal["mean", "max", "min", "sum", "std"] = Field(**_text(
        "Function", "What to take over the sessions: mean, max, min, sum or std (population).",
        values={fn: {"title": word[0].upper() + word[1:]} for fn, word in _WINDOW_WORDS.items()}))
    of: Expr = Field(**_text(
        "Number", "The number taken over the sessions. A raw price can't be used, since a split inside them would change it."))
    sessions: Expr = Field(**_SESSIONS_TEXT)
    inputs: ClassVar[tuple[str, ...]] = ("of",)

    def check(self, cx, path=""):
        typed = self._check_inputs(cx, path)
        if typed is None:
            return None
        if typed["of"].type != "number":
            cx.error("type_mismatch", _join(path, "of"), f"window needs a number, got {typed['of'].type}")
            return None
        return Typed("number", typed["of"].basis)

    def describe(self):
        return f"the {_WINDOW_WORDS[self.fn]} of {_wrap(self.of)} over the last {self._sessions_text()} sessions"


class Count(_History):
    """How many of the ``sessions`` sessions ending at the data date ``when`` was true (ADR 0039)."""

    type: Literal["count"] = "count"
    group: ClassVar[str] = "history"
    title: ClassVar[str] = "Sessions where true"
    meaning: ClassVar[str] = (
        "How many of the stock's last sessions, up to and including the data date, a condition was true "
        "on. It is unknown when the stock has too few sessions or the condition is unknown on any of "
        "them, and only the Universe query computes it.")
    example: ClassVar[str] = (
        "“the number of the last 10 sessions where close is above sma20d” counts the sessions out of the "
        "last 10 on which the close ended above its 20-day moving average.")
    when: Expr = Field(**_text("Condition", "The true-or-false condition counted on each session."))
    sessions: Expr = Field(**_SESSIONS_TEXT)
    inputs: ClassVar[tuple[str, ...]] = ("when",)

    def check(self, cx, path=""):
        return None if self._check_inputs(cx, path) is None else Typed("number")

    def describe(self):
        return f"the number of the last {self._sessions_text()} sessions where {self.when.describe()}"


class Since(_History):
    """Sessions since ``when`` was last true, 0 for the data date (ADR 0039).

    Unknown when ``when`` was not true on any of the ``sessions`` sessions ending at the
    data date.
    """

    type: Literal["since"] = "since"
    group: ClassVar[str] = "history"
    title: ClassVar[str] = "Sessions since true"
    meaning: ClassVar[str] = (
        "How many sessions ago a condition was last true, counting the data date as 0, within a given "
        "number of the stock's sessions. It is unknown when the condition was not true in that span, the "
        "stock has too few sessions or the condition is unknown on any of them, and only the Universe "
        "query computes it.")
    example: ClassVar[str] = (
        "“sessions since sma20d_crossover_up was last true, within 30” is how many sessions ago the close "
        "last crossed above its 20-day average, looking back 30 sessions.")
    when: Expr = Field(**_text(
        "Condition", "The true-or-false condition looked for, from the data date back."))
    sessions: Expr = Field(**_SESSIONS_TEXT)
    inputs: ClassVar[tuple[str, ...]] = ("when",)

    def check(self, cx, path=""):
        return None if self._check_inputs(cx, path) is None else Typed("number")

    def describe(self):
        return f"sessions since {self.when.describe()} was last true, within {self._sessions_text()}"


class ValueAt(_History):
    """``of`` on the latest session within ``sessions`` where ``when`` was true (ADR 0039).

    The sessions are those ending at the data date. Unknown when ``when`` was not true on
    any of them. Keeps the basis of ``of``.
    """

    type: Literal["value_at"] = "value_at"
    group: ClassVar[str] = "history"
    title: ClassVar[str] = "Value when last true"
    meaning: ClassVar[str] = (
        "A value on the latest session, within a given number of the stock's sessions up to the data "
        "date, on which a condition was true, keeping its price basis; a raw price can't be used. It is "
        "unknown when the condition was not true in that span, the stock has too few sessions or the "
        "condition or value is unknown on any of them, and only the Universe query computes it.")
    example: ClassVar[str] = (
        "“low on the latest of the last 20 sessions where sma20d_crossover_up” is the low of the most "
        "recent of the last 20 sessions on which the close crossed above its 20-day average.")
    when: Expr = Field(**_text("Condition", "The true-or-false condition that picks the session."))
    of: Expr = Field(**_text(
        "Value", "The value read on that session. A raw price can't be used, since a split since then would change it."))
    sessions: Expr = Field(**_SESSIONS_TEXT)
    inputs: ClassVar[tuple[str, ...]] = ("when", "of")

    def check(self, cx, path=""):
        typed = self._check_inputs(cx, path)
        return None if typed is None else typed["of"]

    def describe(self):
        return (f"{_wrap(self.of)} on the latest of the last {self._sessions_text()} sessions "
                f"where {self.when.describe()}")


HISTORY_TYPES: tuple[type[Node], ...] = (Lag, Window, Count, Since, ValueAt)
"""Nodes computed over each ticker's own sessions (ADR 0039)."""


Expr = Annotated[
    Lit | Ref | Gt | Gte | Lt | Lte | Eq | Neq | In | All | Any_ | Not | Add | Sub | Mul | Div | Min | Max | Abs
    | Pow | IsKnown | Coalesce | If | Rank | AsRaw | Lag | Window | Count | Since | ValueAt,
    Field(discriminator="type"),
]
"""Any expression node."""

NODE_TYPES: tuple[type[Node], ...] = (
    Lit, Ref, Gt, Gte, Lt, Lte, Eq, Neq, In, All, Any_, Not,
    Add, Sub, Mul, Div, Min, Max, Abs, Pow, IsKnown, Coalesce, If, Rank, AsRaw,
    Lag, Window, Count, Since, ValueAt,
)

for _cls in NODE_TYPES:
    _cls.model_rebuild()

__all__ = [
    "AS_RAW_RATIO",
    "NODE_GROUPS",
    "NodeGroup",
    "HISTORY_TYPES",
    "MAX_HISTORY_SESSIONS",
    "NODE_TYPES",
    "WINDOW_FUNCTIONS",
    "Abs",
    "Pow",
    "Add",
    "AsRaw",
    "All",
    "Any_",
    "Coalesce",
    "Count",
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
    "Lag",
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
    "Since",
    "Sub",
    "ValueAt",
    "Window",
    "history_lookback",
    "literal_sessions",
]
