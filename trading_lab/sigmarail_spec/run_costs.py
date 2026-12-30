"""Trading costs for a run spec (ADR 0007: every run states fees and slippage; ADR 0046).

A run states its costs explicitly; there is no default. Zero is a valid,
stated value. The same object is validated at submit time, carried to the
runtime as JSON, applied to the LEAN fee and slippage models, and echoed in
the run report as the effective cost model.

Version 1 (three numbers):
Commission per order = max(commission_minimum, commission_per_share * |shares|).
Slippage moves every fill price against the order by slippage_bps / 10,000.

Version 2 (ADR 0046, ``{"schema_version": 2, ...}``): four expressions evaluated per fill, in
order, over the ``fill`` namespace, the symbol's captured ``row`` and literals:
``max_fill_quantity`` (most shares the fill may take), ``slippage_bps`` (adverse move of the
price), ``commission`` (dollars per order) and ``fees`` (dollars per fill). Each result must be
a known number >= 0, and slippage at most 1,000 bps; otherwise the run fails, naming the
term and the symbol. A version 1 object means ``commission = max(commission_minimum,
commission_per_share × fill.quantity)``, its slippage, ``fees = 0`` and no fill limit.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from typing import Any

RUN_COSTS_SCHEMA_VERSION = 1
#: ADR 0046: expression costs.
EXPRESSION_COSTS_SCHEMA_VERSION = 2
COST_TERMS = ("max_fill_quantity", "slippage_bps", "commission", "fees")
MAX_SLIPPAGE_BPS = 1000.0

#: Field name -> (description, upper bound). Bounds reject typos such as
#: entering dollars where basis points are meant, not legitimate costs.
RUN_COSTS_FIELDS: dict[str, tuple[str, float]] = {
    "commission_per_share": ("Commission in account currency per share traded.", 1.0),
    "commission_minimum": ("Minimum commission in account currency per order.", 1000.0),
    "slippage_bps": ("Adverse fill-price slippage in basis points of price.", 1000.0),
}

RUN_COSTS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Trading costs applied to the run. All fields are required; there are no defaults.",
    "additionalProperties": False,
    "required": sorted(RUN_COSTS_FIELDS),
    "properties": {
        name: {"type": "number", "minimum": 0, "maximum": bound, "description": text}
        for name, (text, bound) in RUN_COSTS_FIELDS.items()
    },
}


#: A run's settings as a person reads them on its results (#855): each is set when the backtest is
#: queued, not in the strategy. Words from the #865 domain verdict (ADR 0046, 0087, 0089).
RUN_SETTING_TEXT: dict[str, dict[str, str]] = {
    "costs": {
        "title": "Run costs",
        "meaning": (
            "What each fill pays in this run, set when you run the backtest, not in the strategy: a commission "
            "per share, with a minimum per order, and slippage in basis points (5 bps is 0.05%). The form needs "
            "all three; enter 0 for none. Slippage is "
            "the price given up on each fill: buys fill higher and sells lower than the price before costs. "
            "It never takes a limit or stop-limit fill past its limit. Both are already in the returns. A "
            "run's trading cost is its fees plus its slippage, in dollars, summed over its fills. A run that "
            "stated slippage without recording its dollars still paid it in its fill prices."),
    },
}


class RunCostsError(ValueError):
    """A run's stated costs are missing or invalid."""


@dataclass(frozen=True)
class RunCosts:
    commission_per_share: float
    commission_minimum: float
    slippage_bps: float

    def commission(self, quantity: float) -> float:
        return max(self.commission_minimum, self.commission_per_share * abs(float(quantity)))

    @property
    def slippage_fraction(self) -> float:
        return self.slippage_bps / 10_000.0

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def describe(self) -> dict[str, Any]:
        """Effective cost model as reported with a run."""
        return {
            "schema_version": RUN_COSTS_SCHEMA_VERSION,
            "stated": True,
            **self.to_dict(),
            "fee_model": "max(commission_minimum, commission_per_share * shares) per order",
            "slippage_model": "constant fraction of price against the order",
        }


def parse_run_costs(value: Any) -> RunCosts | ExpressionCosts:
    """Validate a stated cost object; raise RunCostsError with every problem found."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise RunCostsError(f"costs must be a JSON object: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise RunCostsError("costs must be an object with " + ", ".join(sorted(RUN_COSTS_FIELDS)) + ".")
    if "schema_version" in value:
        if value["schema_version"] != EXPRESSION_COSTS_SCHEMA_VERSION:
            raise RunCostsError(f"costs schema_version must be {EXPRESSION_COSTS_SCHEMA_VERSION} (expressions) "
                                "or absent (version 1 numbers).")
        problems = _check_expression_costs(value)
        if problems:
            raise RunCostsError("Invalid costs: " + "; ".join(problems) + ".")
        return ExpressionCosts({t: value[t] for t in COST_TERMS})
    problems: list[str] = []
    unknown = sorted(set(value) - set(RUN_COSTS_FIELDS))
    if unknown:
        problems.append("unknown cost fields: " + ", ".join(unknown))
    parsed: dict[str, float] = {}
    for name, (_text, bound) in RUN_COSTS_FIELDS.items():
        if name not in value:
            problems.append(f"{name} is required")
            continue
        raw = value[name]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            problems.append(f"{name} must be a number")
            continue
        number = float(raw)
        if not math.isfinite(number) or number < 0 or number > bound:
            problems.append(f"{name} must be between 0 and {bound:g}")
            continue
        parsed[name] = number
    if problems:
        raise RunCostsError("Invalid costs: " + "; ".join(problems) + ".")
    return RunCosts(**parsed)


# ----- version 2: expressions over each fill (ADR 0046) ------------------------------------------

#: ``fill`` fields every term reads: (name, type, basis).
_FILL_COMMON = (("side", "string", "none"), ("opens", "bool", "none"), ("order_type", "string", "none"),
                ("session", "string", "none"), ("ordered_quantity", "number", "none"))
#: What each term adds to the fields of the terms before it (ADR 0046 rule 1).
_FILL_ADDED = {
    "max_fill_quantity": (),
    "slippage_bps": (("quantity", "number", "none"), ("price", "number", "raw"), ("notional", "number", "none")),
    "commission": (("fill_price", "number", "raw"),),
    "fees": (),
}
#: The price bases each term's result may carry: shares and basis points are scale-free;
#: dollars may be computed from raw prices.
_RESULT_BASES = {"max_fill_quantity": {"none"}, "slippage_bps": {"none"}, "commission": {"none", "raw"},
                 "fees": {"none", "raw"}}
FILL_NAMESPACE = "fill"
#: Each ``fill`` field's title, for a cost written out for a person (#1557).
FILL_FIELD_TITLES = {
    "side": "Order side",
    "opens": "Opens or adds to a position",
    "order_type": "Order type",
    "session": "Order session",
    "ordered_quantity": "Shares to fill",
    "quantity": "Shares filled",
    "price": "Price before slippage",
    "notional": "Dollar value before slippage",
    "fill_price": "Price after slippage",
}


def fill_fields(term: str) -> tuple[tuple[str, str, str], ...]:
    """The ``fill`` fields ``term`` may read, in evaluation order."""
    fields = list(_FILL_COMMON)
    for name in COST_TERMS[: COST_TERMS.index(term) + 1]:
        fields.extend(_FILL_ADDED[name])
    return tuple(fields)


class CostEvaluationError(RunCostsError):
    """A cost term's result can't be used for a fill (ADR 0046 rule 2)."""


@dataclass(frozen=True)
class FillCosts:
    """One fill after the costs: its shares, price after slippage, and dollars charged."""

    quantity: int
    fill_price: float
    slippage_bps: float
    commission: float
    fees: float


@dataclass(frozen=True)
class ExpressionCosts:
    """Version 2 run costs: one expression per term (ADR 0046)."""

    terms: dict[str, Any]  # term -> expression JSON

    def _nodes(self):
        from .lang import parse_expr

        return {term: parse_expr(self.terms[term]) for term in COST_TERMS}

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": EXPRESSION_COSTS_SCHEMA_VERSION, **{t: self.terms[t] for t in COST_TERMS}}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def describe(self) -> dict[str, Any]:
        nodes = self._nodes()
        return {"schema_version": EXPRESSION_COSTS_SCHEMA_VERSION, "stated": True,
                "terms": {t: {"expression": self.terms[t], "describe": nodes[t].describe()} for t in COST_TERMS},
                "fee_model": "commission per order plus fees per fill, as stated",
                "slippage_model": "slippage_bps per fill, as stated, against the order"}

    def row_fields(self) -> list[str]:
        """The ``row`` fields the terms read: the capture must hold them (ADR 0014)."""
        found: set[str] = set()
        stack = list(self._nodes().values())
        while stack:
            node = stack.pop()
            if node.type == "ref" and node.ns == "row":
                found.add(node.field)
            stack.extend(child for _, child in node.children())
        return sorted(found)

    def apply(self, *, symbol: str, side: str, opens: bool, order_type: str, session: str,
              ordered_quantity: int, price: float, row: dict[str, Any],
              limit: float | None = None) -> FillCosts:
        """Evaluate the terms for one fill of ``ordered_quantity`` shares (absolute) at the fill
        model's raw ``price``. Raises CostEvaluationError naming the term and the symbol.

        ``limit`` is a limit or stop-limit order's limit price (ADR 0087): slippage never moves the
        fill past it, so a buy pays at most the limit and a sale gets at least it. The cap comes
        before commission and fees, which read the capped ``fill.fill_price``; ``slippage_bps`` is
        still the evaluated value, and ``fill.price`` the fill model's price."""
        from .lang import evaluate, is_unknown

        nodes = self._nodes()
        values: dict[tuple[str, str], Any] = {("row", k): v for k, v in row.items()}
        values.update({("fill", "side"): side, ("fill", "opens"): bool(opens), ("fill", "order_type"): order_type,
                       ("fill", "session"): session, ("fill", "ordered_quantity"): float(abs(ordered_quantity))})

        def term(name: str) -> float:
            value = evaluate(nodes[name], values)
            if is_unknown(value) or value is None or isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(float(value)) or float(value) < 0:
                raise CostEvaluationError(f"cost {name} for {symbol} gave {value!r}; it must be a known number >= 0 "
                                          "(use coalesce for missing inputs)")
            if name == "slippage_bps" and float(value) > MAX_SLIPPAGE_BPS:
                raise CostEvaluationError(f"cost slippage_bps for {symbol} gave {value}; the most is {MAX_SLIPPAGE_BPS:g}")
            return float(value)

        quantity = int(min(abs(ordered_quantity), math.floor(term("max_fill_quantity") + 1e-9)))
        values.update({("fill", "quantity"): float(quantity), ("fill", "price"): float(price),
                       ("fill", "notional"): quantity * float(price)})
        bps = term("slippage_bps")
        fill_price = float(price) * (1 + bps / 10_000.0) if side == "buy" else float(price) * (1 - bps / 10_000.0)
        if limit is not None:
            fill_price = min(fill_price, float(limit)) if side == "buy" else max(fill_price, float(limit))
        values[("fill", "fill_price")] = fill_price
        return FillCosts(quantity, fill_price, bps, term("commission"), term("fees"))


def _check_expression_costs(value: dict[str, Any], screener=None) -> list[str]:
    from .lang import CheckContext, FieldCatalog, FieldSpec, parse_expr
    from .lang.screener import screener_catalog

    problems: list[str] = []
    unknown = sorted(set(value) - set(COST_TERMS) - {"schema_version"})
    if unknown:
        problems.append("unknown cost fields: " + ", ".join(unknown))
    rows = [FieldSpec("row", f.name, f.type, f.basis, frozenset({"python"})) for f in (screener or screener_catalog())]
    for term in COST_TERMS:
        if term not in value:
            problems.append(f"{term} is required")
            continue
        try:
            node = parse_expr(value[term])
        except (ValueError, TypeError) as exc:
            problems.append(f"{term} is not an expression: {exc}")
            continue
        fills = [FieldSpec(FILL_NAMESPACE, n, t, b, frozenset({"python"})) for n, t, b in fill_fields(term)]
        cx = CheckContext(FieldCatalog(rows + fills), frozenset({FILL_NAMESPACE, "row"}), "python")
        typed = node.check(cx, term)
        problems += [f"{d.path}: {d.message}" for d in cx.diagnostics]
        if typed is not None and not cx.diagnostics:
            if typed.type != "number":
                problems.append(f"{term} must be a number, not a {typed.type}")
            elif typed.basis not in _RESULT_BASES[term]:
                problems.append(f"{term} gives a {typed.basis} price; it must be "
                                + " or ".join(sorted(_RESULT_BASES[term])))
    return problems
