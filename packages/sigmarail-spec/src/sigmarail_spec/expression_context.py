"""Explicit, site-scoped data access for executable expression nodes.

The context is deliberately independent of LEAN and storage clients. LEAN adapters
may attach native objects to ``lean`` and provide already-resolved row/context data;
SQL compilation remains a separate backend.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Callable, Mapping


class ExpressionEvaluationError(ValueError):
    """An expression cannot be evaluated in the requested site or context."""


@dataclass(frozen=True)
class ExpressionContext:
    row: Mapping[str, Any] = field(default_factory=dict)
    position: Mapping[str, Any] = field(default_factory=dict)
    contexts: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    site: str = "slot"
    allowed_namespaces: frozenset[str] = frozenset(
        {"pos", "hold", "cand", "acct", "pyr", "regime"}
    )
    special_evaluators: Mapping[str, Callable[[Any, "ExpressionContext"], Any]] = field(
        default_factory=dict
    )
    lean: Any | None = None

    def numeric(self, value: Any) -> float | None:
        """Return a finite numeric value without coercing bools or strings."""
        if value is None:
            return None
        if type(value) not in (int, float):
            return None
        result = float(value)
        return result if isfinite(result) else None

    def column(self, name: str, offset: int = 0) -> float | None:
        if offset != 0:
            raise ExpressionEvaluationError(
                f"column offset {offset} is unsupported at {self.site}; use a history-capable site"
            )
        return self.numeric(self.row.get(name))

    def binding(self, namespace: str, name: str) -> float | None:
        if namespace not in self.allowed_namespaces:
            raise ExpressionEvaluationError(
                f"namespace {namespace!r} is not supported at {self.site}"
            )
        values: Mapping[str, Any]
        if namespace == "pos":
            values = self.position or self.contexts.get("pos", {})
        else:
            values = self.contexts.get(namespace, {})
        return self.numeric(values.get(name))

    def special(self, expression: Any) -> bool | None:
        evaluator = self.special_evaluators.get(expression.type)
        if evaluator is None:
            raise ExpressionEvaluationError(
                f"expression {expression.type!r} requires an injected evaluator at {self.site}"
            )
        value = evaluator(expression, self)
        if value is None:
            return None
        if type(value) is not bool:
            raise ExpressionEvaluationError(
                f"evaluator for {expression.type!r} must return bool or None, got {type(value).__name__}"
            )
        return value
