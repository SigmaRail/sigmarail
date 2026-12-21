"""The screener reads classification as of the data date and says when it can't (ADR 0047).

Synthetic snapshots for a few test tickers, then the screener transform for those tickers
only: a reclassification shows the old label before its date and the new one from it,
``security_type`` follows the point-in-time category, and ``classification_pit`` is true
only for a snapshot observed within one session of its date.

Each test ticker has a ticker-list row with a kept category, so the ticker gate admits it
(ADR 0135); the labels asserted come from the snapshots, not from that row.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from sigmarail.database import execute_sql_file, get_project_root
from tests.support.lineage_work import create_lineage_work, work_params

SCHEMA = Path(get_project_root()) / "src" / "sigmarail" / "sql" / "schema"
# A Friday, so the next weekday is three days on.
D0 = date(2098, 6, 6)
DAYS = [D0 + timedelta(days=i) for i in (0, 3, 4, 5)]  # Fri, Mon, Tue, Wed
RECL, LATE, NONE, SEED = "PIT_RECL", "PIT_LATE", "PIT_NONE", "PIT_SEED"
TICKERS = (RECL, LATE, NONE, SEED)
SNAPSHOT_COLUMNS = ["ticker", "date", "sector", "industry", "famaindustry", "sicsector", "sicindustry",
                    "exchange", "category", "observed_on", "lastupdated"]
#: Tables the fixture writes its tickers' rows to, and clears before and after.
WRITTEN = ("tickers", "daily_metrics", "ticker_classification_daily", "screener_price_tech_daily")


def _snapshot(ticker, day, sector, category, observed_on):
    return (ticker, day, sector, "Ind " + sector, "Fama " + sector, "SIC " + sector, "SICIND " + sector,
            "NYSE", category, observed_on, datetime(2098, 1, 1))


@pytest.fixture(scope="module")
def screener(global_client):
    client = global_client
    create_lineage_work(client)
    for name in ("205-schema-ticker_classification_daily.sql", "176-schema-screener_price_tech_daily.sql"):
        assert execute_sql_file(SCHEMA / name, description=name)
    for table in WRITTEN:
        client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s", parameters={"t": TICKERS},
                       settings={"mutations_sync": 2})
    # The gate admits a ticker by its ticker-list row; these labels are today's, not the snapshots'.
    client.insert("tickers", [("stocks", "P_" + t, t, "Domestic Common Stock", datetime(2098, 7, 1)) for t in TICKERS],
                  column_names=["table", "permaticker", "ticker", "category", "lastupdated"])
    client.insert("daily_metrics", [(t, d, 10.0, datetime(2098, 7, 1)) for t in TICKERS for d in DAYS],
                  column_names=["ticker", "date", "close", "lastupdated"])
    client.insert("ticker_classification_daily", [
        # Reclassified on Tuesday DAYS[2]: Energy before, Technology from it. The Friday
        # snapshot was read on Monday, within one session; Tuesday's on Tuesday.
        _snapshot(RECL, DAYS[0], "Energy", "Domestic Common Stock", DAYS[1]),
        _snapshot(RECL, DAYS[2], "Technology", "ETF", DAYS[2]),
        # Written a week after its date, like the rows a refresh rewrote before ADR 0047.
        _snapshot(LATE, DAYS[0], "Utilities", "Domestic Common Stock", DAYS[0] + timedelta(days=7)),
        # Only the seed, whose labels were read long after 1970.
        _snapshot(SEED, date(1970, 1, 1), "Materials", "Domestic Common Stock", date(2026, 12, 2)),
    ], column_names=SNAPSHOT_COLUMNS)
    from sigmarail import ticker_gate
    from sigmarail.transform_sql import run_transform_file

    # A run writes the stored gate before its first transform (ADR 0135 rule 12).
    ticker_gate.write_gate(client)
    run_transform_file(client, SCHEMA / "176-schema-screener_price_tech_daily.sql", {
        "chunk_start_date": DAYS[0].isoformat(), "chunk_end_date": DAYS[-1].isoformat(),
        **work_params(client, TICKERS, DAYS[0], DAYS[-1])})
    # A second chunk starting after the reclassification reads the earlier snapshot through
    # each ticker's latest one before the chunk.
    run_transform_file(client, SCHEMA / "176-schema-screener_price_tech_daily.sql", {
        "chunk_start_date": DAYS[1].isoformat(), "chunk_end_date": DAYS[1].isoformat(),
        **work_params(client, TICKERS, DAYS[1], DAYS[1])})
    rows = client.query(
        "SELECT ticker, date, sector, sicindustry, category, security_type, classification_pit "
        "FROM screener_price_tech_daily FINAL WHERE ticker IN %(t)s",
        parameters={"t": TICKERS}).result_rows
    yield {(r[0], r[1]): r[2:] for r in rows}
    for table in WRITTEN:
        client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s", parameters={"t": TICKERS},
                       settings={"mutations_sync": 2})


def test_a_reclassification_shows_the_old_label_before_its_date_and_the_new_one_from_it(screener):
    assert [screener[(RECL, d)][0] for d in DAYS] == ["Energy", "Energy", "Technology", "Technology"]
    assert [screener[(RECL, d)][1] for d in DAYS] == ["SICIND Energy"] * 2 + ["SICIND Technology"] * 2
    # security_type comes from the point-in-time category (ADR 0016 mapping).
    assert [screener[(RECL, d)][3] for d in DAYS] == ["common_stock", "common_stock", "etf", "etf"]


def test_classification_pit_is_true_only_for_a_snapshot_observed_within_one_session(screener):
    assert all(screener[(RECL, d)][4] is True for d in DAYS)
    assert all(screener[(LATE, d)][4] is False for d in DAYS)
    assert all(screener[(SEED, d)][4] is False and screener[(SEED, d)][0] == "Materials" for d in DAYS)


def test_a_ticker_without_a_snapshot_has_unknown_labels(screener):
    # No snapshot, so no point-in-time category: security_type is the ticker list's current type
    # (ADR 0135 rule 2). `unknown` is never returned (rule 6): it was the type of a ticker the
    # gate now holds out.
    assert all(screener[(NONE, d)] == ("", "", "", "common_stock", False) for d in DAYS)
