"""SigmaRail strategy document, version 3 (ADR 0009, design section 4.7).

A document has ``params``, ``defs``, a ``schedule`` and the five fixed slots. Every slot is
a rule list (ADR 0005); Universe adds its SQL query and Portfolio its allocation block
(ADR 0013). Every field is required: there are no defaults (ADR 0007), and ``risk`` states
``{"mode": "none"}`` explicitly when the strategy has no risk rules.

``defs`` are named expressions referenced as ``{"type": "ref", "ns": "def", "field": ...}``.
They are inlined before validation and execution, so SQL and Python see one tree.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .lang import (
    HISTORY_TYPES,
    MAX_HISTORY_SESSIONS,
    CheckContext,
    Diagnostic,
    FieldCatalog,
    FieldSpec,
    Node,
    Ref,
    check_expr,
    history_lookback,
    parse_expr,
)
from .lang.query import Query, check_query
from .lang.screener import screener_catalog
from .lang.nodes import In, Lit, Ref
from .rules import InsightAction, Rule, validate_rules

DOCUMENT_KIND = "sigmarail.strategy"
DOCUMENT_VERSION = 3

#: State fields rules may read (ADR 0012). Prices are raw (ADR 0015). Python backend only:
#: state never reaches SQL.
_PY = frozenset({"python"})
STATE_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("pos", "is_open", "bool", backends=_PY),
    FieldSpec("pos", "quantity", "number", backends=_PY),
    FieldSpec("pos", "entry_price", "number", "raw", _PY),
    FieldSpec("pos", "entry_date", "string", backends=_PY),
    FieldSpec("pos", "days_held", "number", backends=_PY),
    FieldSpec("pos", "last_price", "number", "raw", _PY),
    FieldSpec("pos", "highest_price", "number", "raw", _PY),
    FieldSpec("pos", "lowest_price", "number", "raw", _PY),
    FieldSpec("pos", "return", "number", backends=_PY),
    FieldSpec("pos", "weight", "number", backends=_PY),
    FieldSpec("pos", "initial_stop", "number", "raw", _PY),
    FieldSpec("pos", "stop", "number", "raw", _PY),
    FieldSpec("pos", "r", "number", backends=_PY),
    # ADR 0040: the setup of the candidate whose entry opened the position.
    FieldSpec("pos", "entry_setup", "string", backends=_PY),
    # ADR 0044: the position's entries, each one order that increased it. Prices are raw and
    # rescale with splits; a position without recorded entries reads as one entry.
    FieldSpec("pos", "entry_count", "number", backends=_PY),
    FieldSpec("pos", "first_entry_price", "number", "raw", _PY),
    FieldSpec("pos", "last_entry_price", "number", "raw", _PY),
    FieldSpec("pos", "sessions_since_entry", "number", backends=_PY),
    FieldSpec("pos", "last_entry_setup", "string", backends=_PY),
    FieldSpec("sym", "cooldown_active", "bool", backends=_PY),
    FieldSpec("sym", "days_since_exit", "number", backends=_PY),
    FieldSpec("sym", "exit_count", "number", backends=_PY),
    # ADR 0042: whether the symbol has a close for the decision's data date, and sessions
    # since its last close (0 when known, unknown if it never had one in the run).
    FieldSpec("sym", "price_known", "bool", backends=_PY),
    FieldSpec("sym", "sessions_since_price", "number", backends=_PY),
    FieldSpec("order", "is_pending", "bool", backends=_PY),
    FieldSpec("order", "pending_quantity", "number", backends=_PY),
    FieldSpec("order", "last_status", "string", backends=_PY),
    FieldSpec("order", "days_since_reject", "number", backends=_PY),
    # ADR 0050: buy or sell, the side of the order an Execution rule decides; unknown before
    # targets exist (Portfolio, Risk).
    FieldSpec("order", "side", "string", backends=_PY),
    # Account money is in dollars at traded prices, the same basis as position prices (ADR 0015).
    FieldSpec("acct", "equity", "number", "raw", _PY),
    FieldSpec("acct", "cash", "number", "raw", _PY),
    FieldSpec("acct", "cash_pct", "number", backends=_PY),
    FieldSpec("acct", "buying_power", "number", "raw", _PY),
    FieldSpec("acct", "invested_weight", "number", backends=_PY),
    FieldSpec("acct", "positions_count", "number", backends=_PY),
    FieldSpec("acct", "slots_free", "number", backends=_PY),
    # ADR 0033: peak and drawdown on settled equity at each decision; paused while
    # a pause_entries effect is in force.
    FieldSpec("acct", "peak_equity", "number", "raw", _PY),
    FieldSpec("acct", "drawdown", "number", backends=_PY),
    FieldSpec("acct", "paused", "bool", backends=_PY),
    # ADR 0042: holdings without a close for the data date, by count and by weight at their
    # last known close.
    FieldSpec("acct", "stale_positions", "number", backends=_PY),
    FieldSpec("acct", "stale_weight", "number", backends=_PY),
    # The candidate's latest Alpha insight, for Portfolio rules. Not named in ADR 0012;
    # these are the Insight effect's fields (ADR 0005), with its setup (ADR 0040).
    FieldSpec("cand", "direction", "string", backends=_PY),
    FieldSpec("cand", "period_days", "number", backends=_PY),
    FieldSpec("cand", "confidence", "number", backends=_PY),
    FieldSpec("cand", "weight", "number", backends=_PY),
    FieldSpec("cand", "setup", "string", backends=_PY),
)

#: Fields that hold a setup name (ADR 0040).
SETUP_FIELDS = frozenset({("cand", "setup"), ("pos", "entry_setup"), ("pos", "last_entry_setup")})

#: Market fields (ADR 0033): one row per decision from ``regime_signals_canonical``, the
#: macro columns of its SPY row, read as of the screener's data date (ADR 0015). Names
#: are the source columns (ADR 0021). The per-ticker ``*_self`` columns are not market data.
MARKET_TABLE = "regime_signals_canonical"
MARKET_TICKER = "SPY"
MARKET_FIELDS: tuple[FieldSpec, ...] = tuple(
    FieldSpec("mkt", name, "number", backends=_PY)
    for base in ("s_ma200_macro", "s_breadth200", "s_breadth50", "s_vix", "s_thrust", "s_risk_off")
    for name in (base, f"{base}_raw")
)

#: Suffixes of the ``grp`` fields each group limit adds (ADR 0045): ``grp.<by>_positions``
#: and ``grp.<by>_weight``, the holdings and their current weights in the symbol's group.
GROUP_FIELD_SUFFIXES = ("positions", "weight")

#: The confirmed regime state a document's ``regime`` block declares (ADR 0033).
REGIME_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("regime", "score", "number", backends=_PY),
    FieldSpec("regime", "on", "bool", backends=_PY),
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ParamSpec(_Model):
    """A declared, tunable value (design section 4.10). Optimization varies only these."""

    type: Literal["number", "bool", "string"]
    value: float | bool | str
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _consistent(self) -> ParamSpec:
        check_param_value(self, self.value, "value")
        if self.type != "number" and (self.min is not None or self.max is not None):
            raise ValueError("min and max apply only to number parameters")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min is above max")
        return self


def check_param_value(spec: ParamSpec, value: Any, what: str) -> None:
    if spec.type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{what} must be a finite number")
        if spec.min is not None and value < spec.min:
            raise ValueError(f"{what} {value} is below min {spec.min}")
        if spec.max is not None and value > spec.max:
            raise ValueError(f"{what} {value} is above max {spec.max}")
    elif spec.type == "bool" and not isinstance(value, bool):
        raise ValueError(f"{what} must be true or false")
    elif spec.type == "string" and not isinstance(value, str):
        raise ValueError(f"{what} must be a string")


class Schedule(_Model):
    """Decision timing (ADR 0015): before the session's open, on the prior session's data."""

    decide: Literal["before_open"]
    minutes: int = Field(ge=1, le=360)


class UniverseSlot(_Model):
    query: Query
    rules: list[Rule]


class RuleSlot(_Model):
    rules: list[Rule]


class AllocationKey(_Model):
    expr: Any
    direction: Literal["asc", "desc"]


class GroupLimit(_Model):
    """A cap on positions and weight per group of symbols, such as a sector (ADR 0045).

    ``by`` names a string field of the Universe query. The limits are expressions over
    literals and ``param``. ``overflow`` decides what happens to a candidate that would take
    the group past ``max_weight``: ``skip`` it, or ``clip`` it to the room left.
    """

    by: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    max_positions: Any
    max_weight: Any
    overflow: Literal["skip", "clip"]


class Allocation(_Model):
    """The Portfolio allocation step (ADR 0013). Every field is required except ``groups``.

    ``groups`` (ADR 0045) is the one optional field: absent means no group limits, and an
    empty list is invalid, so a document has one canonical form.
    """

    order_by: list[AllocationKey]
    max_positions: Any
    max_weight: Any
    max_exposure: Any
    cash_buffer: Any
    overflow: Literal["skip", "scale"]
    groups: list[GroupLimit] | None = Field(default=None, min_length=1)

    def limits_json(self) -> dict[str, Any]:
        """The allocation as JSON, without ``groups`` when it is absent."""
        data = self.model_dump(mode="json")
        if data["groups"] is None:
            del data["groups"]
        return data


class PortfolioSlot(_Model):
    rules: list[Rule]
    allocation: Allocation


class NoRisk(_Model):
    mode: Literal["none"]


class RegimeBlock(_Model):
    """A confirmed market regime state (ADR 0033), read by rules as ``regime.score`` and ``regime.on``.

    The score is the weighted mean of ``mkt`` fields; a missing field counts as 0. A day is
    on when the score is at or above ``threshold``; the state switches on after
    ``confirm_on`` consecutive on days and off after ``confirm_off`` consecutive off days.
    With no market row, ``block`` counts the day as off and ``allow`` leaves the state
    unchanged and reads ``on`` as true for that day.
    """

    weights: dict[str, float] = Field(min_length=1)
    threshold: float
    confirm_on: int = Field(ge=1)
    confirm_off: int = Field(ge=1)
    missing: Literal["block", "allow"]

    @model_validator(mode="after")
    def _weights(self) -> RegimeBlock:
        known = {f.name for f in MARKET_FIELDS}
        unknown = sorted(set(self.weights) - known)
        if unknown:
            raise ValueError(f"regime weights name unknown mkt fields: {', '.join(unknown)}")
        if any(not math.isfinite(w) or w < 0 for w in self.weights.values()) or sum(self.weights.values()) <= 0:
            raise ValueError("regime weights must be non-negative and sum to more than 0")
        return self


class StrategyDocument(_Model):
    kind: Literal["sigmarail.strategy"]
    version: Literal[3]
    name: str = Field(min_length=1, max_length=200)
    params: dict[str, ParamSpec]
    defs: dict[str, Any]
    schedule: Schedule
    universe: UniverseSlot
    alpha: RuleSlot
    portfolio: PortfolioSlot
    risk: RuleSlot | NoRisk
    execution: RuleSlot
    #: Optional (ADR 0033). Rules may read ``regime`` only when it is declared.
    regime: RegimeBlock | None = None


class DocumentError(ValueError):
    def __init__(self, message: str, diagnostics: list[Diagnostic] | None = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or []


# ----- defs -----------------------------------------------------------------------------

MAX_DEF_DEPTH = 16


def inline_defs(data: Any, defs: dict[str, Any]) -> Any:
    """Return ``data`` with every ``def`` reference replaced by its expression."""

    def walk(node: Any, stack: tuple[str, ...]) -> Any:
        if isinstance(node, dict):
            if node.get("type") == "ref" and node.get("ns") == "def":
                name = node.get("field")
                if name not in defs:
                    raise DocumentError(f"unknown def {name!r}",
                                        [Diagnostic("unknown_def", "$", f"def {name!r} is not declared")])
                if name in stack or len(stack) >= MAX_DEF_DEPTH:
                    raise DocumentError(f"def cycle through {' -> '.join(stack + (name,))}",
                                        [Diagnostic("def_cycle", f"defs.{name}", "defs refer to each other in a cycle")])
                return walk(copy.deepcopy(defs[name]), stack + (name,))
            return {k: walk(v, stack) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, stack) for v in node]
        return node

    return walk(data, ())


# ----- parsing and validation -------------------------------------------------------------

def parse_document(data: dict[str, Any]) -> StrategyDocument:
    """Validate a raw document, inlining ``defs`` first. Raises DocumentError."""
    if not isinstance(data, dict):
        raise DocumentError("a strategy document must be a JSON object")
    defs = data.get("defs")
    if not isinstance(defs, dict):
        raise DocumentError("defs is required and must be an object (use {} for none)")
    body = {k: v for k, v in data.items() if k != "defs"}
    try:
        resolved = inline_defs(body, defs)
        return StrategyDocument.model_validate({**resolved, "defs": defs})
    except DocumentError:
        raise
    except ValueError as exc:
        raise DocumentError(f"invalid strategy document: {exc}") from exc


def param_values(doc: StrategyDocument, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """The run's parameter values: declared values, replaced by valid overrides only."""
    overrides = dict(overrides or {})
    unknown = sorted(set(overrides) - set(doc.params))
    if unknown:
        raise DocumentError(f"undeclared parameters: {', '.join(unknown)}")
    values: dict[str, Any] = {}
    limit = limit_param(doc.universe.query)
    for name, spec in doc.params.items():
        value = overrides.get(name, spec.value)
        try:
            check_param_value(spec, value, f"param.{name}")
        except ValueError as exc:
            raise DocumentError(str(exc)) from exc
        if name == limit and not _whole_count(value):
            # The Universe limit is a row count: refuse a fractional or negative override here,
            # before any capture compiles the query (#273).
            raise DocumentError(f"param.{name} sets the Universe limit, so it must be a whole number of at least 0, "
                                f"got {value!r}")
        values[name] = value
    return values


def _param_specs(doc: StrategyDocument) -> list[FieldSpec]:
    return [FieldSpec("param", n, p.type) for n, p in doc.params.items()]


def row_catalog(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[FieldSpec]:
    """``row`` fields rules can read: the query's declared fields plus ``in_universe``."""
    screener = screener or screener_catalog()
    catalog = FieldCatalog(list(screener) + _param_specs(doc))
    specs = []
    for name, expr in doc.universe.query.fields.items():
        typed = expr.check(CheckContext(catalog, frozenset({"row", "param"}), "sql"), f"fields.{name}")
        if typed is not None:
            specs.append(FieldSpec("row", name, typed.type, typed.basis, frozenset({"python"})))
    specs.append(FieldSpec("row", "in_universe", "bool", backends=frozenset({"python"})))
    return specs


def group_fields(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[FieldSpec]:
    """``grp`` fields Portfolio and Risk rules can read (ADR 0045).

    Each group limit whose ``by`` is a string field of the query adds ``grp.<by>_positions``
    and ``grp.<by>_weight``: the holdings in the symbol's group and their current weights,
    before this decision's targets. Both are unknown when the symbol's ``by`` is unknown.
    """
    groups = doc.portfolio.allocation.groups or []
    strings = {f.name for f in row_catalog(doc, screener) if f.type == "string"}
    names = dict.fromkeys(g.by for g in groups if g.by in strings)
    return [FieldSpec("grp", f"{by}_{suffix}", "number", backends=_PY) for by in names for suffix in GROUP_FIELD_SUFFIXES]


def check_groups(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[Diagnostic]:
    """Each group limit's ``by`` is a string field of the query and appears once; its limits are
    numbers over literals and ``param`` (ADR 0045)."""
    groups = doc.portfolio.allocation.groups or []
    rows = {f.name: f for f in row_catalog(doc, screener) if f.name != "in_universe"}
    limit_catalog = FieldCatalog(_param_specs(doc))
    out: list[Diagnostic] = []
    seen: set[str] = set()
    for i, group in enumerate(groups):
        path = f"portfolio.allocation.groups[{i}]"
        field = rows.get(group.by)
        if field is None:
            out.append(Diagnostic("group_by_unknown", f"{path}.by",
                                  f"{group.by!r} is not one of the query's fields; add it to universe.query.fields"))
        elif field.type != "string":
            out.append(Diagnostic("group_by_type", f"{path}.by",
                                  f"row.{group.by} is a {field.type}; a group is named by a string field, such as sector"))
        if group.by in seen:
            out.append(Diagnostic("group_by_duplicate", f"{path}.by",
                                  f"{group.by!r} already has a group limit; each by appears once"))
        seen.add(group.by)
        for name in ("max_positions", "max_weight"):
            try:
                node = parse_expr(getattr(group, name))
            except ValueError as exc:
                out.append(Diagnostic("invalid_expression", f"{path}.{name}", str(exc)))
                continue
            out += [Diagnostic(d.code, f"{path}.{name}" if d.path in ("", "$") else f"{path}.{name}.{d.path}", d.message)
                    for d in check_expr(node, limit_catalog, namespaces={"param"}, expected="number", backend="python")]
    return out


def _query_roots(query: Query) -> list[Node]:
    return [*query.fields.values(), *([query.where] if query.where is not None else []),
            *(k.expr for k in query.order_by)]


def _query_nodes(query: Query):
    stack = _query_roots(query)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for _, child in node.children())


def check_history_params(query: Query, params: dict[str, ParamSpec]) -> list[Diagnostic]:
    """A parameter used as ``sessions`` keeps the lookback bounded (ADR 0039).

    It must be a number with a whole-number value and declared ``min`` and ``max`` from 1 to
    504, and each nesting path, at the parameters' ``max``, looks back at most 504 sessions.
    """
    out: list[Diagnostic] = []
    used = sorted({n.sessions.field for n in _query_nodes(query)
                   if isinstance(n, HISTORY_TYPES) and isinstance(n.sessions, Ref) and n.sessions.ns == "param"})
    bounded = True
    for name in used:
        spec = params.get(name)
        if spec is None or spec.type != "number":
            continue  # check_query reports an unknown or non-number parameter
        whole = isinstance(spec.value, (int, float)) and float(spec.value).is_integer()
        if not (whole and spec.min is not None and spec.max is not None
                and spec.min >= 1 and spec.max <= MAX_HISTORY_SESSIONS):
            out.append(Diagnostic("history_param_unbounded", f"params.{name}",
                                  f"param.{name} sets history sessions, so it needs a whole-number value and "
                                  f"min and max from 1 to {MAX_HISTORY_SESSIONS}"))
            bounded = False
    if bounded and used:
        def at_max(ref: Ref) -> int:
            spec = params.get(ref.field)
            return int(spec.max) if spec is not None and spec.max is not None else 1

        longest = max(history_lookback(r, at_max) for r in _query_roots(query))
        if longest > MAX_HISTORY_SESSIONS:
            out.append(Diagnostic("history_too_long", "universe.query",
                                  f"at their max, the parameters make history look back {longest} sessions; "
                                  f"the most is {MAX_HISTORY_SESSIONS}"))
    return out


def limit_param(query: Query) -> str | None:
    """The parameter that sets the Universe ``limit``, when it is one: a bare ``param`` reference."""
    limit = query.limit
    return limit.field if isinstance(limit, Ref) and limit.ns == "param" else None


def _whole_count(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and float(value).is_integer() and value >= 0)


def check_limit_params(query: Query, params: dict[str, ParamSpec]) -> list[Diagnostic]:
    """The Universe ``limit`` is a row count the compiler binds before reading rows
    (``resolve_limit``; ADR 0051 rule 4 ranks rows up to it on each date). A parameter may set
    it only as the whole ``limit``, a bare ``param`` reference, so every value the parameter can
    take is a valid count: it is a number with declared ``min`` and ``max``, its value, ``min``
    and ``max`` are whole, and ``min`` is at least 0. A run's override is checked whole too
    (``param_values``)."""
    if query.limit is None:
        return []
    used = sorted({n.field for n in _walk(query.limit) if isinstance(n, Ref) and n.ns == "param"})
    if not used:
        return []
    name = limit_param(query)
    if name is None:
        return [Diagnostic("limit_param_expression", "universe.query.limit",
                           "a parameter may set the Universe limit only as the whole limit "
                           "({type: ref, ns: param}); an expression of it can give a fraction or a negative count")]
    spec = params.get(name)
    if spec is None or spec.type != "number":
        return []  # check_query reports an unknown or non-number parameter
    if not (spec.min is not None and spec.max is not None
            and all(_whole_count(b) for b in (spec.value, spec.min, spec.max))):
        return [Diagnostic("limit_param_not_whole", f"params.{name}",
                           f"param.{name} sets the Universe limit, a row count, so it needs a whole-number value "
                           "and whole-number min and max, with min at least 0")]
    return []


def _walk(node: Node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(child for _, child in current.children())


def validate_document(doc: StrategyDocument, *, screener: FieldCatalog | None = None) -> list[Diagnostic]:
    """Every problem with a parsed document; an empty list means it can run."""
    screener = screener or screener_catalog()
    params = _param_specs(doc)
    out: list[Diagnostic] = []

    def prefixed(prefix: str, diags: list[Diagnostic]) -> list[Diagnostic]:
        return [Diagnostic(d.code, prefix if d.path in ("", "$") else f"{prefix}.{d.path}", d.message, d.rule_id)
                for d in diags]

    query = doc.universe.query
    out += prefixed("universe.query", check_query(query, FieldCatalog(list(screener) + params)))
    out += check_history_params(query, doc.params)
    out += check_limit_params(query, doc.params)
    ticker = query.fields.get("ticker")
    if ticker is None or not (getattr(ticker, "type", None) == "ref" and ticker.ns == "row" and ticker.field == "ticker"):
        out.append(Diagnostic("missing_ticker", "universe.query.fields",
                              "the query must return ticker as {type: ref, ns: row, field: ticker}"))

    regime = list(REGIME_FIELDS) if doc.regime is not None else []
    rules_catalog = FieldCatalog(row_catalog(doc, screener) + list(STATE_FIELDS) + list(MARKET_FIELDS)
                                 + regime + group_fields(doc, screener) + params)
    slots = {"universe": doc.universe.rules, "alpha": doc.alpha.rules, "portfolio": doc.portfolio.rules,
             "execution": doc.execution.rules}
    if isinstance(doc.risk, RuleSlot):
        slots["risk"] = doc.risk.rules
    for slot, rules in slots.items():
        out += prefixed(slot, validate_rules(rules, slot, rules_catalog))
    for slot in ("universe", "alpha", "portfolio", "execution"):
        if not slots[slot]:
            out.append(Diagnostic("empty_slot", f"{slot}.rules",
                                  "every slot needs at least one rule; defaults exist only when written"))

    out += setup_diagnostics(slots)
    out += side_diagnostics(slots.get("execution", []))
    out += runtime_diagnostics(doc)

    alloc = doc.portfolio.allocation
    limit_catalog = FieldCatalog(params)
    for name in ("max_positions", "max_weight", "max_exposure", "cash_buffer"):
        try:
            node = parse_expr(getattr(alloc, name))
        except ValueError as exc:
            out.append(Diagnostic("invalid_expression", f"portfolio.allocation.{name}", str(exc)))
            continue
        out += prefixed(f"portfolio.allocation.{name}",
                        check_expr(node, limit_catalog, namespaces={"param"}, expected="number", backend="python"))
    order_catalog = FieldCatalog(row_catalog(doc, screener) + params)
    for i, key in enumerate(alloc.order_by):
        try:
            node = parse_expr(key.expr)
        except ValueError as exc:
            out.append(Diagnostic("invalid_expression", f"portfolio.allocation.order_by[{i}].expr", str(exc)))
            continue
        out += prefixed(f"portfolio.allocation.order_by[{i}].expr",
                        check_expr(node, order_catalog, namespaces={"row", "param"}, backend="python"))
    out += check_groups(doc, screener)
    return out


#: Order types that only buy (ADR 0028 rule 1).
BUY_ONLY_ORDER_TYPES = frozenset({"stop", "stop_limit"})


def _requires_buy(when: Node) -> bool:
    """True when ``when`` is ``order.side = "buy"`` or has it as a term of its top-level ``all``."""
    def is_buy(node: Node) -> bool:
        if node.type != "eq":
            return False
        for a, b in ((node.left, node.right), (node.right, node.left)):
            if isinstance(a, Ref) and (a.ns, a.field) == ("order", "side") and isinstance(b, Lit) and b.value == "buy":
                return True
        return False

    if is_buy(when):
        return True
    return when.type == "all" and any(is_buy(item) for item in when.items)


def side_diagnostics(execution_rules: list[Rule]) -> list[Diagnostic]:
    """``buy_only_order`` where an Execution rule places a ``stop`` or ``stop_limit`` order without
    requiring ``order.side = "buy"`` (ADR 0050 rule 4): a sell reaching it would fail the run."""
    out: list[Diagnostic] = []
    for i, rule in enumerate(execution_rules):
        buy_only = sorted({a.order_type for a in rule.then if getattr(a, "type", None) == "order"
                           and a.order_type in BUY_ONLY_ORDER_TYPES})
        if buy_only and not _requires_buy(rule.when):
            out.append(Diagnostic(
                "buy_only_order", f"execution.rules[{i}].when",
                f"rule {rule.id} places a {buy_only[0]} order, which only buys; require order.side = \"buy\" in its "
                "condition and add a rule for sells", rule.id))
    return out


#: The (order type, session) pairs the v3 runtime places (ADR 0028 rule 4 states fills for
#: market orders at the open and for day orders). The order schema accepts more; Validate
#: refuses the rest so a run never fails on them (#665).
RUNTIME_ORDERS = frozenset({("market", "open"), ("limit", "day"), ("stop", "day"), ("stop_limit", "day")})
RUNTIME_ORDERS_TEXT = "a market order at the open, or a limit, stop or stop_limit order for the day"

#: The v3 runtime decides this many minutes before the open (ADR 0015); the schedule must say so (#666).
RUNTIME_DECISION_MINUTES = 30


def runtime_diagnostics(doc: StrategyDocument) -> list[Diagnostic]:
    """What the document asks for that the v3 runtime can't run (#665, #666).

    ``unsupported_order`` at an Execution ``order`` action whose type and session the runtime
    doesn't place, and ``unsupported_schedule`` at ``schedule.minutes`` other than the runtime's
    fixed decision time. Each names what is supported.
    """
    out: list[Diagnostic] = []
    for i, rule in enumerate(doc.execution.rules):
        for j, action in enumerate(rule.then):
            if getattr(action, "type", None) != "order":
                continue
            if (action.order_type, action.session) not in RUNTIME_ORDERS:
                out.append(Diagnostic(
                    "unsupported_order", f"execution.rules[{i}].then[{j}].session",
                    f"rule {rule.id} places a {action.order_type} order at the {action.session}; the runtime places "
                    f"{RUNTIME_ORDERS_TEXT}, and this one is not built yet (ADR 0028 rule 4)", rule.id))
    if doc.schedule.minutes != RUNTIME_DECISION_MINUTES:
        out.append(Diagnostic(
            "unsupported_schedule", "schedule.minutes",
            f"the runtime decides {RUNTIME_DECISION_MINUTES} minutes before the open; other decision times are "
            f"not built yet, so set minutes to {RUNTIME_DECISION_MINUTES} (ADR 0015)"))
    return out


def document_setups(alpha_rules: list[Rule]) -> set[str]:
    """Setup names the Alpha rules' insights produce: each ``setup``, else the rule's id (ADR 0040)."""
    return {action.setup or rule.id for rule in alpha_rules for action in rule.then
            if isinstance(action, InsightAction)}


def setup_diagnostics(slots: dict[str, list[Rule]]) -> list[Diagnostic]:
    """``unknown_setup`` where a rule compares ``cand.setup`` or ``pos.entry_setup`` with a name
    that no insight in the document produces (ADR 0040)."""
    known = document_setups(slots.get("alpha", []))
    out: list[Diagnostic] = []

    def setup_ref(node: Node) -> str | None:
        if isinstance(node, Ref) and (node.ns, node.field) in SETUP_FIELDS:
            return f"{node.ns}.{node.field}"
        return None

    def report(path: str, ref: str, name: Any) -> None:
        if isinstance(name, str) and name not in known:
            produced = ", ".join(sorted(known)) or "none"
            out.append(Diagnostic("unknown_setup", path,
                                  f"{ref} is compared with {name!r}, which no insight produces (setups: {produced})"))

    def walk(node: Node, path: str) -> None:
        if node.type in ("eq", "neq"):
            for ref_side, lit_side in (("left", "right"), ("right", "left")):
                ref, lit = setup_ref(getattr(node, ref_side)), getattr(node, lit_side)
                if ref is not None and isinstance(lit, Lit):
                    report(f"{path}.{lit_side}", ref, lit.value)
        elif isinstance(node, In):
            ref = setup_ref(node.value)
            if ref is not None:
                for i, item in enumerate(node.items):
                    report(f"{path}.items[{i}]", ref, item)
        for part, child in node.children():
            walk(child, f"{path}.{part}")

    for slot, rules in slots.items():
        for i, rule in enumerate(rules):
            walk(rule.when, f"{slot}.rules[{i}].when")
            for j, action in enumerate(rule.then):
                for name, node, _ in action.inputs():
                    walk(node, f"{slot}.rules[{i}].then[{j}].{name}")
    return out


def load_document(data: dict[str, Any], *, screener: FieldCatalog | None = None) -> StrategyDocument:
    """Parse and validate; raise DocumentError listing every problem."""
    doc = parse_document(data)
    diags = validate_document(doc, screener=screener)
    if diags:
        raise DocumentError("; ".join(f"{d.path}: {d.message}" for d in diags[:20]), diags)
    return doc


def reads_market(data: Any) -> bool:
    """True when a raw document declares ``regime`` or references the ``mkt`` namespace (ADR 0033)."""
    def walk(node: Any) -> bool:
        if isinstance(node, dict):
            if node.get("type") == "ref" and node.get("ns") == "mkt":
                return True
            return any(walk(v) for v in node.values())
        if isinstance(node, list):
            return any(walk(v) for v in node)
        return False

    return isinstance(data, dict) and (data.get("regime") is not None or walk(data))


def document_hash(data: dict[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


__all__ = [
    "DOCUMENT_KIND", "DOCUMENT_VERSION", "MARKET_FIELDS", "MARKET_TABLE", "MARKET_TICKER", "REGIME_FIELDS",
    "SETUP_FIELDS", "STATE_FIELDS", "GROUP_FIELD_SUFFIXES", "Allocation", "DocumentError", "GroupLimit", "NoRisk",
    "ParamSpec", "PortfolioSlot", "RegimeBlock", "RuleSlot", "Schedule", "StrategyDocument", "UniverseSlot",
    "check_groups", "check_history_params", "check_limit_params", "limit_param", "document_hash", "document_setups", "group_fields", "inline_defs",
    "load_document", "param_values", "side_diagnostics",
    "parse_document", "reads_market", "row_catalog", "setup_diagnostics",
    "validate_document",
]
