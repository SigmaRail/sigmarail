"""``ema50d``, the stored 50-session EMA, as an author field (ADR 0057, issue #269).

The 50-day EMA is a stored metric read as ``row.ema50d``, not an ``ema`` history node: 0039's five
nodes and ``window``'s five functions are unchanged (0057 rule 4).
"""

import copy
import json
from pathlib import Path

import pytest

from sigmarail_spec.document import DocumentError, parse_document, validate_document
from sigmarail_spec.lang import parse_expr
from sigmarail_spec.lang.screener import SCREENER_BASIS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "sigmarail_spec" / "data"
SPY = json.loads((ROOT / "examples" / "v3" / "spy-buy-and-hold.json").read_text())


def ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


def ema_trail_document() -> dict:
    """Names above their 50-day EMA; a stop trails the EMA (R6 on #267) and a close below it exits."""
    doc = copy.deepcopy(SPY)
    doc["name"] = "Trail the 50-day EMA"
    query = doc["universe"]["query"]
    query["fields"] = {
        "ticker": ref("ticker"),
        "close": ref("close"),
        "ema50d": ref("ema50d"),
        # A stop is a traded price: the split-adjusted EMA is converted on the data date (0043).
        "ema50d_raw": {"type": "as_raw", "of": ref("ema50d")},
    }
    query["where"] = {"type": "gt", "left": ref("close"), "right": ref("ema50d")}
    doc["risk"] = {"rules": [
        {"id": "r_trail", "label": "Trail the stop at the 50-day EMA",
         "when": {"type": "is_known", "arg": ref("ema50d_raw")},
         "then": [{"type": "set_stop", "price": ref("ema50d_raw")}]},
        {"id": "r_exit", "label": "Close below the 50-day EMA",
         "when": {"type": "lt", "left": ref("close"), "right": ref("ema50d")},
         "then": [{"type": "exit_fraction", "fraction": {"type": "lit", "value": 1}}]},
    ]}
    return doc


def test_ema50d_is_a_split_adjusted_field_of_ema_daily_and_the_screener():
    # ADR 0126: the stored EMAs live in ema_daily; daily_metrics no longer has them.
    fields = json.loads((DATA / "fields.json").read_text())["fields"]
    rows = {f["table"]: f for f in fields if f["name"] == "ema50d"}
    assert {"ema_daily", "screener_price_tech_daily"} <= set(rows)
    assert "daily_metrics" not in rows
    for f in rows.values():
        assert "50-session EMA of split-adjusted close" in f["description"]
        assert "alpha 2/51" in f["description"]
    assert SCREENER_BASIS["ema50d"] == "split_adjusted"
    # The same transform populates ema21d (0057 rule 2; 0022's definition).
    ema21d = {f["table"]: f for f in fields if f["name"] == "ema21d"}
    for f in (ema21d["ema_daily"], ema21d["screener_price_tech_daily"]):
        assert "21-session EMA of split-adjusted close" in f["description"] and "alpha 2/22" in f["description"]
    assert SCREENER_BASIS["ema21d"] == "split_adjusted"
    lineage = (DATA / "lineage.json").read_text()
    assert "screener_price_tech_daily.ema50d" in lineage


def test_the_unbuilt_daily_emas_leave_daily_metrics_and_stay_on_the_screener():
    # ADR 0126 rule 4: daily_metrics.ema30d and ema130d (never built) are removed from the Spec;
    # the screener still serves its always-unknown columns.
    fields = json.loads((DATA / "fields.json").read_text())["fields"]
    tables = {(f["table"], f["name"]) for f in fields}
    for name in ("ema21d", "ema50d", "ema30d", "ema130d"):
        assert ("daily_metrics", name) not in tables
    for name in ("ema12w", "ema20w", "ema26w"):
        assert ("weekly_metrics", name) not in tables
        assert ("ema_weekly", name) in tables
    assert {("screener_price_tech_daily", "ema30d"), ("screener_price_tech_daily", "ema130d")} <= tables


def test_a_strategy_screens_and_trails_on_ema50d():
    doc = parse_document(ema_trail_document())
    assert [d.code for d in validate_document(doc)] == []


def test_a_rule_reads_ema50d_only_as_a_query_field():
    data = ema_trail_document()
    del data["universe"]["query"]["fields"]["ema50d"]
    found = [(d.code, d.message) for d in validate_document(parse_document(data))]
    assert ("unknown_field", "row.ema50d does not exist") in found


def test_there_is_no_ema_history_node_or_window_function():
    with pytest.raises(ValueError, match="tagged-union"):
        parse_expr({"type": "ema", "of": ref("close"), "sessions": {"type": "lit", "value": 50}})
    window = {"type": "window", "fn": "ema", "of": ref("close"), "sessions": {"type": "lit", "value": 50}}
    data = copy.deepcopy(SPY)
    data["universe"]["query"]["fields"]["ema"] = window
    with pytest.raises(DocumentError, match=r"fields\.ema\.window\.fn"):
        parse_document(data)
