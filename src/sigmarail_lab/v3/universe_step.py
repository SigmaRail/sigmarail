"""The Universe step of a version 3 decision, shared by runs and the Universe preview (ADR 0097 rule 1).

For one data date, every Universe rule runs on each query row in query order. ``include`` and
``exclude`` are not terminal, so no rule stops another. A row is a member when some matched
rule's effects include it and none exclude it (ADR 0081 rule 2); no match means not a member
(ADR 0006), and an unknown condition doesn't match (ADR 0003).

``StrategyRuntime.decide`` and the backend's after-rules preview both call
:func:`run_universe`, so the preview is the run's own step, not a second implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from sigmarail_spec.document import MARKET_FIELDS
from sigmarail_spec.rules import OnceState, RuleSet, RuleTrace


def row_values(fields: Iterable[str], row: Mapping[str, Any] | None, *, in_universe: bool) -> dict[tuple[str, str], Any]:
    """The ``row`` namespace a rule reads: each query field (``None`` without a row) and ``row.in_universe``."""
    values = {("row", f): (row.get(f) if row is not None else None) for f in fields}
    values[("row", "in_universe")] = in_universe
    return values


def common_values(params: Mapping[str, Any], market: Mapping[str, Any] | None,
                  regime: tuple[float | None, bool] | None) -> dict[tuple[str, str], Any]:
    """What every symbol reads on a data date: ``param``, the ``mkt`` row's fields and, with a regime block, ``regime``."""
    values: dict[tuple[str, str], Any] = {("param", k): v for k, v in params.items()}
    values.update({("mkt", f.name): (market or {}).get(f.name) for f in MARKET_FIELDS})
    if regime is not None:
        values[("regime", "score")], values[("regime", "on")] = regime
    return values


def is_member(trace: RuleTrace) -> bool:
    """A matched include and no matched exclude (ADR 0081 rule 2)."""
    kinds = {e.kind for e in trace.effects}
    return "include" in kinds and "exclude" not in kinds


@dataclass(frozen=True)
class UniverseRow:
    symbol: str
    #: The row's ``row`` values as the rules read them (``row.in_universe`` true).
    values: dict[tuple[str, str], Any]
    trace: RuleTrace
    included: bool


def run_universe(rules: RuleSet, fields: Sequence[str], rows: Iterable[Mapping[str, Any]],
                 common: Mapping[tuple[str, str], Any], once: OnceState) -> tuple[list[UniverseRow], OnceState]:
    """Run the Universe rules on each query row of one data date, in order.

    Returns each row's outcome and the ``once`` state after the last row, which the caller keeps
    for the next data date.
    """
    out: list[UniverseRow] = []
    for row in rows:
        symbol = str(row["ticker"])
        values = row_values(fields, row, in_universe=True)
        trace = rules.evaluate(symbol, {**values, **common}, once)
        once = trace.once_state
        out.append(UniverseRow(symbol, values, trace, is_member(trace)))
    return out, once


__all__ = ["UniverseRow", "common_values", "is_member", "row_values", "run_universe"]
