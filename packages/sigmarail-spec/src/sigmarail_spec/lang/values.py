"""Result types, price bases and the ``UNKNOWN`` value of the SigmaRail expression language.

See ``docs/adr/0003-three-valued-logic.md``: a value that cannot be computed yet is
``UNKNOWN``, which propagates through comparisons and arithmetic and follows
three-valued logic in ``all``, ``any`` and ``not``.
"""

from __future__ import annotations

from typing import Literal

ResultType = Literal["bool", "number", "string"]
"""What an expression produces."""

Basis = Literal["raw", "split_adjusted", "total_return", "none"]
"""Price basis of a numeric value (ADR 0015). ``none`` marks literals and scale-free ratios."""

Backend = Literal["python", "sql"]
"""Where an expression can be evaluated."""


class _Unknown:
    """Singleton for a value that cannot be computed, such as an average with too little history."""

    _instance: _Unknown | None = None

    def __new__(cls) -> _Unknown:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __bool__(self) -> bool:
        raise TypeError("UNKNOWN has no truth value; compare with `is UNKNOWN` or use is_known()")

    def __repr__(self) -> str:
        return "UNKNOWN"

    def __reduce__(self) -> str:
        return "UNKNOWN"


UNKNOWN = _Unknown()
"""The single unknown value."""

Value = bool | int | float | str | _Unknown
"""Anything an expression can evaluate to."""


def is_unknown(value: object) -> bool:
    return value is UNKNOWN


_GIVES = {"bool": "true or false", "number": "a number", "string": "text"}
_EXAMPLE = {"number": "adding >= and a number", "string": "adding == and text in double quotes"}


def type_words(result: ResultType) -> str:
    """A result type as a person reads it: ``true or false``, ``a number`` or ``text``."""
    return _GIVES[result]


def expected_type_message(expected: ResultType, got: ResultType) -> str:
    """The message when an expression gives ``got`` where its place needs ``expected``."""
    if expected == "bool":
        return (f"A condition must be true or false, but this gives {_GIVES[got]}. Compare it with a value, "
                f"for example by {_EXAMPLE[got]}.")
    return (f"This must be {_GIVES[expected]}, but it gives {_GIVES[got]}. Change it to something that gives "
            f"{_GIVES[expected]}.")


__all__ = ["UNKNOWN", "Backend", "Basis", "ResultType", "Value", "expected_type_message", "is_unknown", "type_words"]
