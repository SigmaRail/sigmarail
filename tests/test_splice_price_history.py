"""Test-first: 4-for-1 splice across 5y window vs frozen older closeunadj."""

import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from sigmarail.splice_price_history import (
    DEFAULT_MAX_QUERY_SIZE,
    MONTHS_PER_INSERT,
    SpliceError,
    SpliceFactor,
    apply_splice_factors,
    build_splice_insert_sql,
    compute_splice_factor,
    factors_from_download_vs_ch,
    month_windows,
    query_size_settings,
)


def test_compute_splice_factor_four_for_one():
    """After a 4-for-1, restated close is 1/4 of the pre-restatement CH close."""
    fac = compute_splice_factor(
        ch_close=400.0,
        ch_closeadj=400.0,
        new_close=100.0,
        new_closeadj=100.0,
        ticker="AAPL",
        splice_date="2021-01-04",
    )
    assert fac is not None
    assert fac.needs_splice
    assert fac.px_factor == pytest.approx(0.25)
    assert fac.tr_factor == pytest.approx(0.25)


def test_compute_splice_factor_noop_when_aligned():
    fac = compute_splice_factor(
        ch_close=100.0,
        ch_closeadj=99.0,
        new_close=100.0,
        new_closeadj=99.0,
        ticker="AAPL",
        splice_date="2021-01-04",
    )
    assert fac is not None
    assert not fac.needs_splice


def test_factors_from_download_vs_ch_uses_oldest_date_per_ticker():
    new_df = pd.DataFrame(
        [
            {"ticker": "AAPL", "date": "2021-01-05", "close": 101.0, "closeadj": 101.0},
            {"ticker": "AAPL", "date": "2021-01-04", "close": 100.0, "closeadj": 100.0},
            {"ticker": "MSFT", "date": "2021-01-04", "close": 50.0, "closeadj": 50.0},
        ]
    )
    # CH still on pre-split basis at the overlap date for AAPL only.
    ch_rows = [
        ("AAPL", "2021-01-04", 400.0, 400.0),
        ("MSFT", "2021-01-04", 50.0, 50.0),
    ]
    factors = factors_from_download_vs_ch(new_df, ch_rows)
    assert len(factors) == 1
    assert factors[0].ticker == "AAPL"
    assert factors[0].splice_date == "2021-01-04"
    assert factors[0].px_factor == pytest.approx(0.25)


def test_build_splice_insert_sql_scales_ohlc_leaves_closeunadj():
    sql = build_splice_insert_sql(
        "sep",
        [
            SpliceFactor(
                ticker="AAPL",
                splice_date="2021-01-04",
                px_factor=0.25,
                tr_factor=0.25,
            )
        ],
    )
    assert sql is not None
    assert "INSERT INTO sep" in sql
    assert "p.open * f.px_factor" in sql
    assert "p.volume / f.px_factor" in sql
    assert "p.closeadj * f.tr_factor" in sql
    assert "p.closeunadj" in sql
    assert "p.closeunadj *" not in sql
    assert "p.date < f.splice_date" in sql
    assert "'AAPL'" in sql


def test_four_for_one_older_bar_math():
    """Older split-adj close scales; closeunadj frozen (exchange print)."""
    fac = compute_splice_factor(
        ch_close=400.0,
        ch_closeadj=380.0,
        new_close=100.0,
        new_closeadj=95.0,
        ticker="AAPL",
        splice_date="2021-01-04",
    )
    assert fac is not None
    older_close = 800.0
    older_closeunadj = 800.0
    older_closeadj = 760.0
    older_volume = 1_000_000.0

    scaled_close = older_close * fac.px_factor
    scaled_vol = older_volume / fac.px_factor
    scaled_adj = older_closeadj * fac.tr_factor

    assert scaled_close == pytest.approx(200.0)
    assert scaled_vol == pytest.approx(4_000_000.0)
    assert scaled_adj == pytest.approx(190.0)
    # closeunadj must not be multiplied by px_factor
    assert older_closeunadj == pytest.approx(800.0)


# --- #394: write within the partition limit -------------------------------

def _months(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month)


def test_month_windows_cover_the_range_in_windows_under_the_limit():
    windows = month_windows(date(1997, 12, 31), date(2026, 11, 27))
    assert windows[0][0] == date(1997, 12, 1)
    assert windows[-1][1] == date(2026, 12, 1)
    assert all(a[1] == b[0] for a, b in zip(windows, windows[1:])), "contiguous, no gap or overlap"
    assert all(_months(s, e) <= MONTHS_PER_INSERT < 100 for s, e in windows)
    assert sum(_months(s, e) for s, e in windows) == 348
    assert month_windows(date(2026, 11, 3), date(2026, 11, 20)) == [(date(2026, 11, 1), date(2026, 12, 1))]
    assert month_windows(date(2026, 11, 3), date(2026, 10, 20)) == []


class _FakeClient:
    def __init__(self, first, fail_on=None):
        self.first, self.fail_on, self.commands = first, fail_on, []

    def query(self, sql, parameters=None):
        assert "min(date)" in sql
        return SimpleNamespace(result_rows=[(self.first,)])

    def command(self, sql):
        if self.fail_on is not None and len(self.commands) == self.fail_on:
            raise RuntimeError("Code: 252. DB::Exception: Too many partitions for single INSERT block")
        self.commands.append(sql)


FACTORS = [
    SpliceFactor("LAB", "2026-11-27", px_factor=35.0, tr_factor=35.0),
    SpliceFactor("AAPL", "2021-11-29", px_factor=1.0, tr_factor=0.998),
    SpliceFactor("SAME", "2021-11-29", px_factor=1.0, tr_factor=1.0),  # no drift: skipped
]


def test_factors_spanning_more_than_100_partitions_are_written_in_month_windows():
    client = _FakeClient(date(1998, 1, 2))
    written = apply_splice_factors(client, "sep", FACTORS)
    assert written == len(client.commands) == len(month_windows(date(1998, 1, 2), date(2026, 11, 27)))
    assert written > 1
    for sql, (start, end) in zip(client.commands, month_windows(date(1998, 1, 2), date(2026, 11, 27))):
        assert f"p.date >= toDate('{start}')" in sql and f"p.date < toDate('{end}')" in sql
        assert "p.date < f.splice_date" in sql
        assert "('LAB', '2026-11-27', 35.0, 35.0)" in sql and "('AAPL', '2021-11-29', 1.0, 0.998)" in sql
        assert "p.ticker IN (SELECT ticker FROM factors)" in sql
        assert "'SAME'" not in sql
        assert "max_partitions_per_insert_block" not in sql, "fits the limit rather than raising it"


def test_a_failed_window_names_the_windows_already_written():
    client = _FakeClient(date(1998, 1, 2), fail_on=2)
    with pytest.raises(SpliceError) as err:
        apply_splice_factors(client, "sfp", FACTORS, target="sfp")
    assert len(err.value.windows_written) == 2
    assert len(err.value.windows) > 2 and err.value.factors == FACTORS[:2]
    assert "snapshot" not in str(err.value)
    assert "Code: 252" in str(err.value)


def test_nothing_to_splice_writes_nothing():
    client = _FakeClient(date(1998, 1, 2))
    assert apply_splice_factors(client, "sep", [FACTORS[2]]) == 0
    assert apply_splice_factors(client, "daily", FACTORS) == 0
    assert apply_splice_factors(_FakeClient(None), "sep", FACTORS) == 0
    assert client.commands == []


def _weekdays(start: date, end: date):
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


@pytest.mark.integration
def test_splice_over_348_monthly_partitions_at_the_default_limit(global_client):
    """A real ClickHouse refuses the old single INSERT (Code 252) and accepts the windows."""
    client = global_client
    limit = client.query(
        "SELECT value FROM system.settings WHERE name = 'max_partitions_per_insert_block'"
    ).result_rows[0][0]
    assert limit == "100", "the test ClickHouse must have production's partition limit"
    target = "t394_sep"
    client.command(f"DROP TABLE IF EXISTS {target}")
    client.command(f"CREATE TABLE {target} AS sep")
    try:
        cols = ["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"]
        stamp = pd.Timestamp("2026-11-26 00:00:00").to_pydatetime()
        days = list(_weekdays(date(1997, 12, 31), date(2026, 12, 4)))
        splice_day = date(2026, 11, 27)
        rows = []
        for ticker in ("SPLT", "KEEP"):
            for d in days:
                rows.append([ticker, d, 0.7, 0.8, 0.6, 0.7, 1000.0, 0.69, 0.7, stamp])
        from sigmarail.price_renames import month_chunks
        for chunk in month_chunks(rows, lambda row: row[1]):
            client.insert(target, chunk, column_names=cols)

        factor = SpliceFactor("SPLT", splice_day.isoformat(), px_factor=35.0, tr_factor=36.0)
        old_sql = build_splice_insert_sql("sep", [factor], target=target)
        with pytest.raises(Exception, match="252|TOO_MANY_PARTS|Too many partitions"):
            client.command(old_sql)

        assert apply_splice_factors(client, "sep", [factor], target=target) > 1

        def scalar(sql):
            return client.query(sql).result_rows[0][0]

        older = sum(1 for d in days if d < splice_day)
        assert scalar(f"SELECT count() FROM {target} FINAL WHERE ticker = 'SPLT'") == len(days)
        assert scalar(
            f"SELECT count() FROM {target} FINAL WHERE ticker = 'SPLT' AND date < '{splice_day}' "
            "AND abs(close - 24.5) < 1e-9 AND abs(open - 24.5) < 1e-9 AND abs(high - 28.0) < 1e-9 "
            "AND abs(low - 21.0) < 1e-9 AND abs(volume - 1000.0 / 35) < 1e-6 "
            "AND abs(closeadj - 0.69 * 36) < 1e-9 AND closeunadj = 0.7"
        ) == older
        assert scalar(
            f"SELECT count() FROM {target} FINAL WHERE ticker = 'SPLT' AND date >= '{splice_day}' AND close = 0.7"
        ) == len(days) - older
        assert scalar(f"SELECT count() FROM {target} FINAL WHERE ticker = 'KEEP' AND close = 0.7") == len(days)
    finally:
        client.command(f"DROP TABLE IF EXISTS {target}")


def test_the_step_error_lists_the_downloads_already_spliced(tmp_path, monkeypatch):
    import sigmarail.splice_price_history as sp

    for name in ("SHARADAR_SEP_a.csv", "SHARADAR_SEP_b.csv", "SHARADAR_SFP_a.csv"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    def fake(client, table, path, dry_run=False):
        if table == "sfp":
            raise sp.SpliceError("boom", table=table, windows_written=[])
        return 0 if path.name.endswith("b.csv") else 2

    monkeypatch.setattr(sp, "splice_older_bars_from_csv", fake)
    with pytest.raises(sp.SpliceStepError) as err:
        sp.splice_downloaded_price_csvs(object(), tmp_path)
    assert err.value.spliced == [("sep", tmp_path / "SHARADAR_SEP_a.csv")]


# --- any number of factors (#1020) ----------------------------------------------


def _many_factors(n, splice_date="2020-06-01"):
    return [
        # Ticker i has factor 1 + i/10,000, so none is 1 (a factor of 1 needs no splice).
        SpliceFactor(f"T{i:05d}.XYZW", splice_date, px_factor=1.0 + i / 1e4, tr_factor=1.0 + i / 2e4)
        for i in range(1, n + 1)
    ]


class _SettingsClient(_FakeClient):
    """Records the settings each statement is sent with."""

    def __init__(self, first, fail_on=None):
        super().__init__(first, fail_on)
        self.settings = []

    def query(self, sql, parameters=None, settings=None):
        return super().query(sql, parameters)

    def command(self, sql, settings=None):
        super().command(sql)
        self.settings.append(settings or {})


def test_three_thousand_factors_fit_one_statement_per_window_under_the_default_query_size():
    sql = build_splice_insert_sql("sfp", _many_factors(3000), window=(date(1997, 12, 1), date(2001, 12, 1)))
    # 2,077 SFP factors passed 256 KiB on 2026-12-11 when each was its own SELECT.
    assert len(sql.encode()) < DEFAULT_MAX_QUERY_SIZE
    assert query_size_settings(sql) == {}
    assert "UNION ALL" not in sql
    assert sql.count("'T0") == 3000, "each ticker is named once, in the values() table"


def test_a_statement_past_the_default_is_sent_with_a_max_query_size_that_holds_it():
    client = _SettingsClient(date(1998, 1, 2))
    written = apply_splice_factors(client, "sfp", _many_factors(12000), months_per_insert=48)
    assert written == len(client.commands) > 1
    for sql, settings in zip(client.commands, client.settings):
        assert len(sql.encode()) > DEFAULT_MAX_QUERY_SIZE
        assert settings["max_query_size"] > len(sql.encode())


def test_a_failed_window_among_many_factors_still_names_exactly_the_windows_written():
    # One statement per window, whatever the factor count: a window is written whole or not at all.
    client = _SettingsClient(date(1998, 1, 2), fail_on=2)
    with pytest.raises(SpliceError) as caught:
        apply_splice_factors(client, "sfp", _many_factors(12000))
    windows = month_windows(date(1998, 1, 2), date(2020, 6, 1))
    assert caught.value.windows_written == windows[:2]
    assert len(caught.value.factors) == 12000


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
def test_three_thousand_factors_scale_each_ticker_by_its_own_factor_in_clickhouse_local():
    factors = _many_factors(3000)
    sql = build_splice_insert_sql("sfp", factors, window=(date(1997, 12, 1), date(2021, 12, 1)))
    setup = (
        "CREATE TABLE sfp (ticker String, date Date, open Float64, high Float64, low Float64, close Float64, "
        "volume Float64, closeadj Float64, closeunadj Float64, lastupdated DateTime) "
        "ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);\n"
        # Each ticker: one bar before its splice date and one on it.
        "INSERT INTO sfp SELECT concat('T', leftPad(toString(number % 3000 + 1), 5, '0'), '.XYZW'), "
        "if(number < 3000, toDate('1999-01-04'), toDate('2020-06-01')), 10, 10, 10, 10, 100, 10, 10, "
        "toDateTime('2020-01-01') FROM numbers(6000);\n"
    )
    query = (
        "SELECT date, count(), round(sum(close), 4), round(sum(closeadj), 4), round(sum(volume * close), 2), "
        "sum(closeunadj) FROM sfp FINAL GROUP BY date ORDER BY date FORMAT TSV"
    )
    done = subprocess.run(
        # On stdin: 3,000 factors exceed Linux's 128 KiB limit on one argument (#1030).
        ["clickhouse", "local", "--multiquery"], input=setup + sql + ";\n" + query,
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    before, on = [line.split("\t") for line in done.stdout.splitlines()]
    px = sum(f.px_factor for f in factors) * 10
    tr = sum(f.tr_factor for f in factors) * 10
    assert before[:2] == ["1999-01-04", "3000"]
    assert float(before[2]) == pytest.approx(px) and float(before[3]) == pytest.approx(tr)
    assert float(before[4]) == pytest.approx(3000 * 100 * 10), "volume scales inversely to price"
    assert before[5] == "30000", "closeunadj is never scaled"
    assert on[:4] == ["2020-06-01", "3000", "30000", "30000"], "bars on the splice date are left as they are"
