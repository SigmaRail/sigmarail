"""E2E for ticker_classification_daily PIT snapshots (VeraProjects#164).

`tickers` is current-state, so joining it stamps today's labels onto all
history. ticker_classification_daily snapshots labels per (ticker, date); a
1970-01-01 seed carries the earliest-known values and daily snapshots accrue
true PIT going forward. Tests assert ASOF joins resolve the last-known label
per date and that the transform writes each newest data date's snapshot once and
never rewrites it (ADR 0047 rule 3).

CLS_HIST never appears in daily_metrics, so the transform cannot overwrite its
seeded label history — ASOF assertions stay order-independent.
"""

from datetime import date, datetime
from pathlib import Path

import pytest

from sigmarail.database import execute_sql_file, get_project_root

CLS_DATE1 = date(1990, 1, 4)
CLS_DATE2 = date(1990, 1, 5)
CHUNK = ("1990-01-01", "1990-01-31")
TICKER = "CLS_TEST_A"
TICKER2 = "CLS_TEST_B"
HIST = "CLS_HIST"


def _transform_path() -> Path:
    root = Path(get_project_root())
    return root / "src" / "sigmarail" / "sql" / "schema" / "205-schema-ticker_classification_daily.sql"


@pytest.fixture(scope="module")
def seeded(global_client):
    client = global_client
    root = Path(get_project_root())
    schema = root / "src" / "sigmarail" / "sql" / "schema" / "205-schema-ticker_classification_daily.sql"
    assert schema.is_file(), "missing 205 schema"
    assert execute_sql_file(schema, description=schema.name)

    for table in ("tickers", "daily_metrics", "ticker_classification_daily"):
        client.command(
            f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s",
            parameters={"t": (TICKER, TICKER2, HIST)},
        )
    stamp = datetime(1990, 1, 3)
    old_stamp = datetime(1990, 1, 1)
    client.insert(
        "tickers",
        [
            ("stocks", TICKER, TICKER, "N", "Domestic", "Technology", "Semiconductors",
             "Semiconductors", "Manufacturing", "Semiconductor & Related"),
            ("stocks", TICKER2, TICKER2, "N", "Domestic", "Energy", "Oil & Gas",
             "Petroleum", "Mining", "Crude Petroleum"),
        ],
        column_names=[
            "table", "ticker", "permaticker", "isdelisted", "category",
            "sector", "industry", "famaindustry", "sicsector", "sicindustry",
        ],
    )
    client.insert(
        "daily_metrics",
        [
            (TICKER, CLS_DATE1, 10.0, stamp),
            (TICKER, CLS_DATE2, 10.5, stamp),
            (TICKER2, CLS_DATE2, 20.0, stamp),
        ],
        column_names=["ticker", "date", "close", "lastupdated"],
    )
    # Label history for CLS_HIST: 1970 seed, then a reclassification between
    # the two snapshot days (sector Energy -> Technology).
    client.insert(
        "ticker_classification_daily",
        [
            (HIST, date(1970, 1, 1), "Materials", "Minerals", "Other",
             "Mining", "Metal Mining", old_stamp),
            (HIST, CLS_DATE1, "Energy", "Oil & Gas", "Petroleum",
             "Mining", "Crude Petroleum", old_stamp),
            (HIST, CLS_DATE2, "Technology", "Semiconductors", "Semiconductors",
             "Manufacturing", "Semiconductor & Related", old_stamp),
        ],
        column_names=[
            "ticker", "date", "sector", "industry", "famaindustry",
            "sicsector", "sicindustry", "lastupdated",
        ],
    )
    return client


def test_schema_seed_covers_unknown_history(global_client) -> None:
    """The 1970-01-01 seed row gives ASOF joins a label for any date."""
    res = global_client.query(
        "SELECT count() FROM ticker_classification_daily FINAL "
        "WHERE date = toDate('1970-01-01')"
    )
    assert res.result_rows[0][0] > 0, "backfill seed missing"


def test_asof_join_returns_last_known_label(seeded) -> None:
    """ASOF join picks the most recent snapshot <= query date."""
    res = seeded.query(
        """
        SELECT d.date, c.sector
        FROM (SELECT %(t)s AS ticker, toDate(%(d1)s) AS date
              UNION ALL SELECT %(t)s, toDate(%(d2)s)) d
        ASOF LEFT JOIN ticker_classification_daily c
            ON c.ticker = d.ticker AND d.date >= c.date
        ORDER BY d.date
        """,
        parameters={"t": HIST, "d1": CLS_DATE1, "d2": CLS_DATE2},
    )
    rows = res.result_rows
    assert rows[0][1] == "Energy", f"d1 sector={rows[0][1]}"
    assert rows[1][1] == "Technology", f"d2 sector={rows[1][1]}"


def test_asof_falls_back_to_seed_for_early_dates(seeded) -> None:
    res = seeded.query(
        """
        SELECT c.sector
        FROM (SELECT %(t)s AS ticker, toDate(%(d)s) AS date) d
        ASOF LEFT JOIN ticker_classification_daily c
            ON c.ticker = d.ticker AND d.date >= c.date
        """,
        parameters={"t": HIST, "d": date(1990, 1, 2)},
    )
    assert res.result_rows[0][0] == "Materials", res.result_rows


# ----- ADR 0047: snapshots are written once, for the newest data date ---------------------------

# A far-future data date keeps these rows the newest in the shared test database.
NEW_D1 = date(2099, 1, 2)
NEW_D2 = date(2099, 1, 5)
NEW_CHUNK = ("2099-01-01", "2099-01-31")
NEW_A, NEW_B = "CLS_NEW_A", "CLS_NEW_B"
NEW_TICKERS = (NEW_A, NEW_B)
TICKER_COLUMNS = ["table", "ticker", "permaticker", "isdelisted", "category", "exchange", "sector",
                  "industry", "famaindustry", "sicsector", "sicindustry", "lastupdated"]


def _delete(client, tickers) -> None:
    for table in ("tickers", "daily_metrics", "ticker_classification_daily"):
        client.command(f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s", parameters={"t": tickers},
                       settings={"mutations_sync": 2})


def _tickers(client, sector: str, stamp: datetime) -> None:
    client.insert("tickers", [
        ("stocks", NEW_A, "P_" + NEW_A, "N", "Domestic Common Stock", "NASDAQ", sector, "Semis", "Chips",
         "Manufacturing", "Semiconductor & Related", stamp),
        ("stocks", NEW_B, "P_" + NEW_B, "N", "ETF", "NYSEARCA", "Energy", "Oil & Gas", "Petroleum",
         "Mining", "Crude Petroleum", stamp),
    ], column_names=TICKER_COLUMNS)


@pytest.fixture
def newest(global_client):
    client = global_client
    assert execute_sql_file(_transform_path(), description="205")
    _delete(client, NEW_TICKERS)
    _tickers(client, "Technology", datetime(2099, 1, 1))
    stamp = datetime(2099, 1, 6)
    client.insert("daily_metrics", [(NEW_A, NEW_D1, 10.0, stamp), (NEW_A, NEW_D2, 10.5, stamp),
                                    (NEW_B, NEW_D2, 20.0, stamp)],
                  column_names=["ticker", "date", "close", "lastupdated"])
    yield client
    _delete(client, NEW_TICKERS)


def _run(client, chunk=NEW_CHUNK) -> None:
    from sigmarail import ticker_gate
    from sigmarail.transform_sql import run_transform_file

    # A run writes the stored gate before its first transform (ADR 0135 rule 12).
    ticker_gate.write_gate(client)
    run_transform_file(client, _transform_path(), {"chunk_start_date": chunk[0], "chunk_end_date": chunk[1]})


def _snapshots(client) -> dict:
    res = client.query(
        "SELECT ticker, date, sector, exchange, category, observed_on, lastupdated "
        "FROM ticker_classification_daily FINAL WHERE ticker IN %(t)s AND date > '1970-01-01' ORDER BY ticker, date",
        parameters={"t": NEW_TICKERS})
    return {(r[0], r[1]): r[2:] for r in res.result_rows}


def test_the_transform_writes_the_newest_date_once_from_todays_tickers(newest) -> None:
    _run(newest)
    rows = _snapshots(newest)
    # Only the newest data date, every ticker that has it, and never an older date.
    assert sorted(rows) == [(NEW_A, NEW_D2), (NEW_B, NEW_D2)]
    today = newest.query("SELECT toDate(now('America/New_York'))").result_rows[0][0]
    sector, exchange, category, observed_on, _ = rows[(NEW_A, NEW_D2)]
    assert (sector, exchange, category, observed_on) == ("Technology", "NASDAQ", "Domestic Common Stock", today)
    assert rows[(NEW_B, NEW_D2)][:3] == ("Energy", "NYSEARCA", "ETF")


def test_a_rerun_restatement_or_relabel_never_rewrites_a_snapshot(newest) -> None:
    _run(newest)
    before = _snapshots(newest)
    # Sharadar relabels the ticker and restates its prices; every refresh path runs again.
    _tickers(newest, "Health Care", datetime(2099, 1, 7))
    newest.insert("daily_metrics", [(NEW_A, NEW_D1, 9.0, datetime(2099, 1, 8)), (NEW_A, NEW_D2, 9.5, datetime(2099, 1, 8))],
                  column_names=["ticker", "date", "close", "lastupdated"])
    _run(newest)
    _run(newest, ("2099-01-01", "2099-01-04"))  # a past date only
    assert _snapshots(newest) == before


def test_rebuilding_a_past_chunk_writes_nothing(newest) -> None:
    _run(newest, ("2099-01-01", "2099-01-04"))
    assert _snapshots(newest) == {}
