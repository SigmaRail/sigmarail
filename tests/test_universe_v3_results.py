"""Studio's Universe tab results for a version 3 query (issue #193)."""

from __future__ import annotations

import copy
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from tests.test_universe_v3 import lit, ref
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

EXAMPLE = Path(__file__).resolve().parents[1] / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json"
DAYS = ["2031-02-03", "2031-02-04", "2031-02-05"]  # outside the synthetic baseline


def document(limit: int | None = None) -> dict:
    doc = copy.deepcopy(json.loads(EXAMPLE.read_text()))
    query = {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), "rs_rating": ref("rs_rating")},
        "where": {"type": "gte", "left": ref("closeunadj"), "right": lit(10)},
        "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}],
    }
    if limit is not None:
        query["limit"] = lit(limit)
    doc["universe"]["query"] = query
    return doc


def test_sample_sessions_keeps_ends_and_spacing():
    from sigmarail.universe_v3_results import sample_sessions

    sessions = [f"d{i:03d}" for i in range(250)]
    picked = sample_sessions(sessions, 60)
    assert len(picked) == 60 and picked[0] == "d000" and picked[-1] == "d249"
    assert picked == sorted(picked)
    assert sample_sessions(sessions[:10], 60) == sessions[:10]


def test_document_query_uses_declared_params():
    from sigmarail.universe_v3_results import document_query

    query, params = document_query(document(limit=2))
    assert query["fields"] == {"ticker": ref("ticker"), "rs_rating": ref("rs_rating")}
    assert isinstance(params, dict)


def test_document_query_reads_the_universe_of_a_draft_whose_other_slots_are_unfinished():
    """#441: the Universe previews while Portfolio, Alpha and the rest are still blank."""
    from sigmarail.universe_v3_results import document_query

    doc = document(limit=2)
    doc["portfolio"]["allocation"].pop("overflow", None)
    doc["portfolio"]["allocation"]["max_positions"] = None
    doc["alpha"] = {"rules": []}
    doc["execution"] = {"rules": []}
    doc.pop("schedule")
    doc["name"] = ""

    query, params = document_query(doc)
    assert query["fields"] == {"ticker": ref("ticker"), "rs_rating": ref("rs_rating")}
    assert query["limit"] == lit(2)
    assert isinstance(params, dict)


def test_document_query_inlines_defs_and_uses_declared_param_values():
    from sigmarail.universe_v3_results import document_query

    doc = document()
    doc["params"] = {"floor": {"type": "number", "value": 12, "min": 0, "max": 100}}
    doc["defs"] = {"price_floor": {"type": "gte", "left": ref("closeunadj"), "right": {"type": "ref", "ns": "param", "field": "floor"}}}
    doc["universe"]["query"]["where"] = {"type": "ref", "ns": "def", "field": "price_floor"}

    query, params = document_query(doc)
    assert query["where"]["type"] == "gte"
    assert params == {"floor": 12}


@pytest.mark.parametrize(
    ("change", "path", "words"),
    [
        (lambda d: d["universe"].pop("query"), "universe.query", "no query yet"),
        (lambda d: d["universe"]["query"]["fields"].pop("ticker"), "universe.query.fields", "must return ticker"),
        (lambda d: d["universe"]["query"].update(where={"type": "ref", "ns": "def", "field": "nope"}), "universe.query",
         "def 'nope' is not declared"),
        (lambda d: d.update(params={"floor": {"type": "number", "value": "ten"}}), "params.floor", "finite number"),
        (lambda d: d["universe"]["query"]["fields"].update(score=ref("no_such_column")), "universe.query.fields.score",
         "no_such_column"),
    ],
)
def test_document_query_problems_are_plain_messages_about_the_query(change, path, words):
    from sigmarail.universe_v3 import UniverseQueryError
    from sigmarail.universe_v3_results import document_query

    doc = document()
    change(doc)
    with pytest.raises(UniverseQueryError) as raised:
        document_query(doc)
    first = raised.value.diagnostics[0]
    assert first["path"] == path
    assert words in first["message"]
    assert "pydantic" not in str(raised.value) and "errors.pydantic.dev" not in str(raised.value)


# --- ClickHouse ---------------------------------------------------------------------------

# ticker, sector, closeunadj, rs_rating, atr_14_pct per day index; None = no row that day
SEED = {
    "V3RA": ("Technology", 50.0, 95.0, 3.0),
    "V3RB": ("Technology", 20.0, 90.0, 5.0),
    "V3RC": ("Energy", 15.0, 80.0, 4.0),
    "V3RD": ("", 12.0, 70.0, None),          # no sector: counted as unclassified
    "V3RLOW": ("Energy", 5.0, 99.0, 2.0),    # below the price floor
}


@pytest.fixture
def seeded(global_client):
    table = "screener_price_tech_daily"

    def clear():
        for d in DAYS:
            global_client.command(f"ALTER TABLE {table} DELETE WHERE date = %(d)s SETTINGS mutations_sync = 2",
                                  parameters={"d": d})

    clear()
    rows = []
    for i, d in enumerate(DAYS):
        for ticker, (sector, close, rs, atr) in SEED.items():
            if ticker == "V3RC" and i == 0:
                continue  # joins on the second day
            rows.append((ticker, date.fromisoformat(d), "common_stock", sector, close, close, rs, atr,
                         datetime(2031, 2, 5, 18, 0)))
    global_client.insert(table, rows, column_names=[
        "ticker", "date", "security_type", "sector", "closeunadj", "close", "rs_rating", "atr_14_pct", "lastupdated"])
    yield global_client
    clear()


@pytest.mark.integration
def test_members_are_the_capture_rows_with_a_complete_sector_summary(seeded):
    from sigmarail.universe_v3 import run_universe_query
    from sigmarail.universe_v3_results import document_query, universe_members

    doc = document()
    result = universe_members(doc, "2031-02-07", client=seeded)  # a weekend: the last session is used

    query, params = document_query(doc)
    assert result["as_of"] == DAYS[-1]
    assert result["fields"] == ["ticker", "rs_rating"]
    assert result["rows"] == run_universe_query(query, DAYS[-1], params, client=seeded)
    assert [r["ticker"] for r in result["rows"]] == ["V3RA", "V3RB", "V3RC", "V3RD"]
    summary = result["sectors"]
    assert summary["count"] == 4
    by_sector = {s["sector"]: s for s in summary["sectors"]}
    assert {k: v["count"] for k, v in by_sector.items()} == {
        "Technology": 2, "Energy": 1, "Unknown / unclassified": 1}
    assert by_sector["Technology"]["rs_rating"]["mean"] == pytest.approx(92.5)
    assert by_sector["Unknown / unclassified"]["atr_14_pct"] is None
    # The query returns no sector, yet each sector names its members, so a filter by sector
    # on these rows keeps exactly the count shown (#1207).
    assert {k: v["tickers"] for k, v in by_sector.items()} == {
        "Technology": ["V3RA", "V3RB"], "Energy": ["V3RC"], "Unknown / unclassified": ["V3RD"]}
    assert "tickers" not in summary["universe"]


@pytest.mark.integration
def test_sector_counts_follow_the_query_limit(seeded):
    from sigmarail.universe_v3_results import universe_members

    result = universe_members(document(limit=2), DAYS[-1], client=seeded)
    assert [r["ticker"] for r in result["rows"]] == ["V3RA", "V3RB"]
    assert [(s["sector"], s["count"]) for s in result["sectors"]["sectors"]] == [("Technology", 2)]


@pytest.mark.integration
def test_history_counts_members_and_sectors_per_session(seeded, monkeypatch):
    from sigmarail import universe_v3_results
    from sigmarail.universe_v3_results import universe_history

    monkeypatch.setattr(universe_v3_results, "WORKERS", 1)  # one shared test client, one session at a time

    result = universe_history(document(), DAYS[0], DAYS[-1], client=seeded, client_factory=lambda: seeded)

    assert result["dates"] == DAYS
    assert result["member_counts"] == [3, 4, 4]
    first = {r["sector"]: r["count"] for r in result["sector_counts"] if r["date"] == DAYS[0]}
    assert first == {"Technology": 2, "Unknown / unclassified": 1}
    assert result["summary"]["trading_days"] == 3 and result["summary"]["sampled"] is False

    sampled = universe_history(document(), DAYS[0], DAYS[-1], max_points=2, client=seeded,
                               client_factory=lambda: seeded)
    assert sampled["dates"] == [DAYS[0], DAYS[-1]] and sampled["summary"]["sampled"] is True
