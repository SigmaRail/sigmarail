"""A screen's mask and hash (ADR 0051 rule 2)."""

from __future__ import annotations

import hashlib
import json

import pytest

from sigmarail_spec.lang.screen_mask import MaskError, canonical_mask, mask_query, screen_hash, screen_mask


def ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


BASE = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"t": ref("ticker"), "rs": ref("rs_rating")},
    "where": {"type": "all", "items": [
        {"type": "gte", "left": ref("rs_rating"), "right": ref("min_rs", "param")},
        ref("liquid", "def"),
    ]},
    "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}],
    "limit": ref("n", "param"),
}
DEFS = {"liquid": {"type": "gte", "left": ref("adv20_dollar"), "right": lit(1e7)}}
PARAMS = {"min_rs": 80, "n": 50}


def test_the_mask_inlines_defs_binds_params_drops_fields_and_appends_the_tie_break():
    mask = screen_mask(BASE, defs=DEFS, params=PARAMS)
    assert set(mask) == {"from", "where", "order_by", "limit"}
    assert mask["where"]["items"][0]["right"] == {"type": "lit", "value": 80}
    assert mask["where"]["items"][1]["left"] == ref("adv20_dollar")
    assert mask["limit"] == {"type": "lit", "value": 50}
    assert [k["expr"]["field"] for k in mask["order_by"]] == ["rs_rating", "ticker"]
    assert mask["order_by"][-1]["direction"] == "asc"


def test_the_hash_is_sha256_of_the_canonical_json():
    mask = screen_mask(BASE, defs=DEFS, params=PARAMS)
    text = json.dumps(mask, sort_keys=True, separators=(",", ":"))
    assert canonical_mask(mask) == text
    assert screen_hash(mask) == hashlib.sha256(text.encode()).hexdigest()


def test_fields_do_not_change_the_hash_but_values_and_order_do():
    h = screen_hash(screen_mask(BASE, defs=DEFS, params=PARAMS))
    other_fields = {**BASE, "fields": {"x": ref("close")}}
    assert screen_hash(screen_mask(other_fields, defs=DEFS, params=PARAMS)) == h
    assert screen_hash(screen_mask(BASE, defs=DEFS, params={**PARAMS, "n": 51})) != h
    # all/any operand order is not normalised (ADR 0051 rule 2).
    swapped = {**BASE, "where": {"type": "all", "items": list(reversed(BASE["where"]["items"]))}}
    assert screen_hash(screen_mask(swapped, defs=DEFS, params=PARAMS)) != h


def test_an_explicit_ticker_key_is_not_doubled():
    q = {**BASE, "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}, {"expr": ref("ticker"), "direction": "desc"}]}
    mask = screen_mask(q, defs=DEFS, params=PARAMS)
    assert [(k["expr"]["field"], k["direction"]) for k in mask["order_by"]] == [("rs_rating", "desc"), ("ticker", "desc")]


def test_unknown_defs_params_and_cycles_are_errors():
    with pytest.raises(MaskError, match="unknown def"):
        screen_mask(BASE, defs={}, params=PARAMS)
    with pytest.raises(MaskError, match="was not supplied"):
        screen_mask(BASE, defs=DEFS, params={"min_rs": 80})
    with pytest.raises(MaskError, match="cycle"):
        screen_mask({**BASE, "where": ref("a", "def")}, defs={"a": ref("b", "def"), "b": ref("a", "def")}, params=PARAMS)


def test_mask_query_selects_the_mask_rows():
    mask = screen_mask(BASE, defs=DEFS, params=PARAMS)
    q = mask_query(mask)
    assert q["fields"] == {"ticker": ref("ticker")} and q["where"] == mask["where"] and q["limit"] == mask["limit"]
