"""A screen's mask and its hash (ADR 0051 rule 2).

A screen is a mask over the screener: for each session, a version 3 query's ``where``,
``order_by`` and ``limit`` select a set of tickers. A saved screen and a strategy's Universe
query are the same object, so they share one mask and one stored membership.

The mask is the query's ``from``, ``where``, ``order_by`` and ``limit``, normalised:

* ``def`` references are inlined and each ``param`` reference is replaced by its value;
* the compiler's implicit ``ticker asc`` tie-break is appended when the last key is not
  ``row.ticker`` (``query_to_sql`` does the same, so ``position`` includes it);
* ``fields`` are left out, because they don't decide membership.

The order of ``all``/``any`` operands is not normalised (ADR 0051 rule 2), so equal masks
written differently don't share rows. ``screen_hash`` is the sha256 of the mask's canonical
JSON: sorted keys, compact separators.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from .query import dump_query, parse_query

MASK_KEYS = ("from", "where", "order_by", "limit")
TIE_BREAK = {"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"}
MAX_DEF_DEPTH = 16


class MaskError(ValueError):
    """A query that cannot become a mask: an unknown def or param, or a def cycle."""


def _resolve(node: Any, defs: dict[str, Any], params: dict[str, Any], stack: tuple[str, ...]) -> Any:
    if isinstance(node, dict):
        if node.get("type") == "ref" and node.get("ns") == "def":
            name = node.get("field")
            if name not in defs:
                raise MaskError(f"unknown def {name!r}")
            if name in stack or len(stack) >= MAX_DEF_DEPTH:
                raise MaskError(f"def cycle through {' -> '.join(stack + (name,))}")
            return _resolve(copy.deepcopy(defs[name]), defs, params, stack + (name,))
        if node.get("type") == "ref" and node.get("ns") == "param":
            name = node.get("field")
            if name not in params:
                raise MaskError(f"parameter {name!r} was not supplied")
            return {"type": "lit", "value": params[name]}
        return {k: _resolve(v, defs, params, stack) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(v, defs, params, stack) for v in node]
    return node


def screen_mask(
    query: dict[str, Any], *, defs: dict[str, Any] | None = None, params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The normalised mask of a version 3 query (JSON data), as JSON data."""
    resolved = _resolve(copy.deepcopy(query), defs or {}, params or {}, ())
    data = dump_query(parse_query(resolved))
    order_by = list(data.get("order_by") or [])
    if not order_by or order_by[-1]["expr"] != TIE_BREAK["expr"]:
        order_by.append(copy.deepcopy(TIE_BREAK))
    mask = {key: data.get(key) for key in MASK_KEYS}
    mask["order_by"] = order_by
    return mask


def canonical_mask(mask: dict[str, Any]) -> str:
    """The mask's canonical JSON: sorted keys, compact separators."""
    return json.dumps(mask, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def screen_hash(mask: dict[str, Any]) -> str:
    """``screen_hash``: the sha256 hex digest of the mask's canonical JSON."""
    return hashlib.sha256(canonical_mask(mask).encode("utf-8")).hexdigest()


def mask_query(mask: dict[str, Any]) -> dict[str, Any]:
    """A query (JSON data) that selects exactly the mask's rows, for the SQL compilers.

    A query needs at least one field; ``ticker`` is the one every caller reads.
    """
    return {"type": "query", "version": 3, **mask, "fields": {"ticker": {"type": "ref", "ns": "row", "field": "ticker"}}}


__all__ = ["MASK_KEYS", "MaskError", "canonical_mask", "mask_query", "screen_hash", "screen_mask"]
