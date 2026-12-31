"""Screen membership rollup and bucketed reads (ADR 0051, 0052, 0053), on synthetic rows."""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from sigmarail import screen_store as ss
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

SCHEMA = (Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema" / "210-schema-screen_metrics.sql").read_text()

# Sessions 2024-01-01 (Mon) .. 2024-01-05 (Fri); D0 is the prior session of the range start.
D0, D1, D2, D3, D4 = (date(2024, 1, d) for d in range(1, 6))

FIXTURE = """
CREATE TABLE screener_price_tech_daily (ticker String, date Date, closeadj Nullable(Float64),
  rs_rating Nullable(Float64), sector String, security_type LowCardinality(String),
  classification_pit Bool, lastupdated DateTime) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32) ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence VALUES ('2024-01-01',1),('2024-01-02',2),('2024-01-03',3),('2024-01-04',4),('2024-01-05',5);
INSERT INTO screener_price_tech_daily VALUES
  ('A','2024-01-01',10,50,'Technology','common_stock',true,now()),
  ('A','2024-01-02',11,60,'Technology','common_stock',true,now()),
  ('A','2024-01-03',12.1,70,'Technology','common_stock',false,now()),
  ('B','2024-01-01',20,40,'Energy','common_stock',true,now()),
  ('B','2024-01-02',NULL,NULL,'Energy','common_stock',true,now()),
  ('C','2024-01-01',5,80,'','etf',false,now()),
  ('C','2024-01-02',5,90,'','etf',false,now()),
  ('C','2024-01-03',5.5,95,'','etf',false,now()),
  ('C','2024-01-04',6.05,99,'','etf',false,now());
INSERT INTO screen_membership VALUES
  ('h','2024-01-01','A',1),('h','2024-01-01','B',2),
  ('h','2024-01-02','A',1),('h','2024-01-02','C',2),
  ('h','2024-01-03','C',1);
"""

_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


def _ch(script: str, params: dict) -> list[list[str]]:
    args = ["clickhouse", "local", "--multiquery"] + [f"--param_{k}={v}" for k, v in params.items()]
    out = subprocess.run(args + ["--query", script], capture_output=True, text=True, timeout=120,
                         stdin=subprocess.DEVNULL, check=True).stdout
    return [line.split("\t") for line in out.strip().splitlines() if line]


def _rollup(select: str) -> list[list[str]]:
    script = (SCHEMA + FIXTURE + ss.METRICS_SQL.strip() + ";\n" + ss.SECTORS_SQL.strip() + ";\n"
              + select + " FORMAT TSV;")
    return _ch(script, {"h": "h", "lo": "2024-01-02", "hi": "2024-01-05"})


@_needs_local
def test_the_daily_rollup_counts_flows_and_the_equal_weight_return():
    rows = _rollup("SELECT date, members, entries, exits, round(ew_return, 6), ew_unpriced, rs_rating_p50, "
                   "rs_rating_known, classification_pit_members FROM screen_metrics_daily FINAL ORDER BY date")
    assert rows == [
        # D1: A stays, C enters, B exits. Of D0's members A gained 10%; B has no price on D1.
        ["2024-01-02", "2", "1", "1", "0.1", "1", "75", "2", "1"],
        # D2: C stays, A exits. D1's members: A +10%, C +10%.
        ["2024-01-03", "1", "0", "1", "0.1", "0", "95", "1", "0"],
        # D3: no members; C exits and returned +10% from D2.
        ["2024-01-04", "0", "0", "1", "0.1", "0", "\\N", "0", "0"],
        # D4: no members on either session: the return is unknown.
        ["2024-01-05", "0", "0", "0", "\\N", "0", "\\N", "0", "0"],
    ]


@_needs_local
def test_the_sector_rollup_uses_each_rows_point_in_time_classification():
    rows = _rollup("SELECT date, sector, security_type, members, entries, exits FROM screen_metrics_sector_daily FINAL "
                   "ORDER BY date, sector, security_type")
    assert rows == [
        ["2024-01-02", "", "etf", "1", "1", "0"],
        ["2024-01-02", "Energy", "common_stock", "0", "0", "1"],
        ["2024-01-02", "Technology", "common_stock", "1", "0", "0"],
        ["2024-01-03", "", "etf", "1", "0", "0"],
        ["2024-01-03", "Technology", "common_stock", "0", "0", "1"],
        ["2024-01-04", "", "etf", "0", "0", "1"],
    ]


@_needs_local
def test_a_week_bucket_aggregates_every_session():
    rows = _rollup(ss.bucket_sql("week").strip().replace("{h:String}", "'h'").replace("{lo:Date}", "'2024-01-02'")
                   .replace("{hi:Date}", "'2024-01-05'"))
    (row,) = rows
    bucket_start, bucket_end, last, sessions, members, mn, mx, entries, exits, unpriced, ew, known, pit = row
    assert (bucket_start, bucket_end, last, sessions) == ("2024-01-01", "2024-01-07", "2024-01-05", "4")
    assert float(members) == pytest.approx(0.75) and (mn, mx) == ("0", "2")
    assert (entries, exits, unpriced) == ("1", "3", "1")
    assert float(ew) == pytest.approx(1.1 ** 3 - 1) and known == "3", "compounded over known sessions"
    assert float(pit) == pytest.approx(1 / 3), "member-days with the flag / member-days"


def test_pick_bucket_is_the_finest_with_at_most_260_points():
    assert ss.pick_bucket(200) == "session"
    assert ss.pick_bucket(1000) == "week"
    assert ss.pick_bucket(5000) == "month"
    assert ss.pick_bucket(7300) == "quarter", "29 years is 348 months"
    assert ss.bucket_sql("quarter").count("toStartOfQuarter(t.date)") == 2
    with pytest.raises(ValueError):
        ss.bucket_sql("day")


def test_year_chunks_split_a_backfill_at_calendar_years():
    assert ss.year_chunks(date(1997, 12, 31), date(1999, 3, 1)) == [
        (date(1997, 12, 31), date(1997, 12, 31)), (date(1998, 1, 1), date(1998, 12, 31)),
        (date(1999, 1, 1), date(1999, 3, 1))]


# --- the registry, with an in-memory client ---------------------------------------------------


class _Registry:
    """screen_registry and screen_refs as dicts, answering ScreenStore's reads and inserts."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.refs: dict[tuple, dict] = {}
        self.inserts: list[str] = []

    def insert(self, table, rows, column_names=None):
        self.inserts.append(table)
        for row in rows:
            record = dict(zip(column_names, row))
            if table == ss.REGISTRY:
                assert "saved_refs" not in record, "references are never written to the registry row"
                self.rows[record["screen_hash"]] = record
            else:
                assert table == ss.REFS
                self.refs[(record["screen_hash"], record["ref"], record["run"])] = record

    def query(self, sql, parameters=None, settings=None):
        from types import SimpleNamespace
        if "FROM screen_refs" in sql:
            out = []
            for h in sorted({k[0] for k in self.refs}):
                rows = [r for k, r in self.refs.items() if k[0] == h]
                saved = [r["ref"] for r in rows if not r["run"] and r["referenced"]]
                runs = [r["ref"] for r in rows if r["run"]]
                ended = [r["ended_at"] for r in rows if not r["run"] and not r["referenced"]]
                out.append((h, saved, runs, len(ended), max(ended) if ended else datetime(1970, 1, 1)))
            return SimpleNamespace(result_rows=out)
        assert "FROM screen_registry" in sql
        out = [(r["screen_hash"], r["mask"], r["sql_hash"], r["first_session"], r["last_session"])
               for _, r in sorted(self.rows.items())]
        return SimpleNamespace(result_rows=out)


QUERY = {"type": "query", "version": 3, "from": "screener", "fields": {"t": {"type": "ref", "ns": "row", "field": "ticker"}},
         "where": {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
                   "right": {"type": "ref", "ns": "param", "field": "min_rs"}},
         "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "rs_rating"}, "direction": "desc"}],
         "limit": {"type": "lit", "value": 50}}


def test_a_mask_is_shared_and_dropped_30_days_after_its_last_saved_reference():
    store = ss.ScreenStore(_Registry())
    h = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    # The same mask with other fields is the same hash and gains a reference.
    other = {**QUERY, "fields": {"x": {"type": "ref", "ns": "row", "field": "close"}}}
    assert store.register(other, ref="strategy:7@3", params={"min_rs": 80}) == h
    assert store.get(h).saved_refs == ("screen:1", "strategy:7@3")
    assert store.get(h).first_session is None, "queued for its backfill"
    store.unreference(h, "screen:1", now=datetime(2026, 1, 1))
    store.unreference(h, "strategy:7@3", now=datetime(2026, 1, 1))
    assert store.expired(now=datetime(2026, 1, 30)) == []
    assert store.expired(now=datetime(2026, 1, 31)) == [h]
    # A mask a run references is never dropped.
    store.register(QUERY, ref="strategy:7@3", run=True, params={"min_rs": 80})
    assert store.expired(now=datetime(2027, 1, 1)) == []


def test_registering_a_known_reference_again_writes_nothing():
    reg = _Registry()
    store = ss.ScreenStore(reg)
    h = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    store.register(QUERY, ref="strategy:7@3", run=True, params={"min_rs": 80})
    reg.inserts.clear()
    assert store.register(QUERY, ref="screen:1", params={"min_rs": 80}) == h
    assert store.register(QUERY, ref="strategy:7@3", run=True, params={"min_rs": 80}) == h
    assert reg.inserts == [], "idempotent: the one-time command can run again"
    store.register(QUERY, ref="strategy:7@3", params={"min_rs": 80})
    assert reg.inserts == [ss.REFS], "the same ref as a saved reference is new, and only a ref row is written"


def test_references_never_rewrite_a_known_registry_row_or_its_span():
    reg = _Registry()
    store = ss.ScreenStore(reg)
    h = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    assert reg.inserts == [ss.REGISTRY, ss.REFS], "a new mask: its queued registry row, then the ref"
    store._span(store.get(h), date(2020, 1, 2), date(2024, 6, 28))
    store.invalidate_from(date(2024, 3, 4))  # populate shrinks the span
    reg.inserts.clear()
    store.register(QUERY, ref="screen:2", params={"min_rs": 80})
    store.unreference(h, "screen:1", now=datetime(2026, 1, 1))
    assert reg.inserts == [ss.REFS, ss.REFS], "the backend writes only reference rows"
    assert store.get(h).last_session == date(2024, 3, 3), "the shrunk span stands"


def test_a_new_saved_reference_clears_the_unreferenced_clock():
    store = ss.ScreenStore(_Registry())
    h = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    store.unreference(h, "screen:1", now=datetime(2026, 1, 1))
    store.register(QUERY, ref="screen:2", params={"min_rs": 80})
    assert store.get(h).unreferenced_since is None
    assert store.expired(now=datetime(2027, 1, 1)) == []


def test_masks_read_as_referenced_by_nothing_until_screen_refs_exists():
    class _NoRefsTable(_Registry):
        def query(self, sql, parameters=None, settings=None):
            if "FROM screen_refs" in sql:
                raise RuntimeError("Code: 60. DB::Exception: Unknown table expression identifier "
                                   "'screen_refs'. (UNKNOWN_TABLE)")
            return super().query(sql, parameters, settings)

    reg = _NoRefsTable()
    reg.insert(ss.REGISTRY, [["h", "{}", "s", "ticker", date(2020, 1, 2), date(2024, 6, 28), datetime(2026, 1, 1)]],
               column_names=["screen_hash", "mask", "sql_hash", "grain", "first_session", "last_session", "updated_at"])
    store = ss.ScreenStore(reg)
    (only,) = store.registered()
    assert (only.saved_refs, only.run_refs, only.unreferenced_since) == ((), (), None)
    assert store.expired(now=datetime(2030, 1, 1)) == [], "nothing is dropped before the table exists"

    class _Down(_Registry):
        def query(self, sql, parameters=None, settings=None):
            raise RuntimeError("Code: 210. Connection refused")

    with pytest.raises(RuntimeError, match="Connection refused"):
        ss.ScreenStore(_Down()).registered()


def _bound(sql: str) -> str:
    return (sql.strip().replace("{h:String}", "'h'").replace("{lo:Date}", "'2024-01-02'")
            .replace("{hi:Date}", "'2024-01-05'"))


@_needs_local
def test_bucket_sector_shares_weigh_member_days_and_quantiles_pool_them():
    shares = _rollup(_bound(ss.bucket_sectors_sql("week")))
    # Member-days in the week: A once (Technology), C twice (blank sector, etf): 3 in all.
    got = {(r[1], r[2]): (float(r[3]), float(r[4])) for r in shares}
    assert got[("", "etf")] == (pytest.approx(2 / 4), pytest.approx(2 / 3)), "mean over the 4 sessions"
    assert got[("Technology", "common_stock")][1] == pytest.approx(1 / 3)
    assert got.get(("Energy", "common_stock"), (0, 0))[1] == 0, "an exit adds no member-day"
    (q,) = _rollup(_bound(ss.bucket_quantiles_sql("week")))
    # Member-days' rs_rating: A 60 on D1, C 90 on D1 and 95 on D2.
    assert q[0] == "2024-01-01" and q[2] == "3"
    assert [float(v) for v in q[1].strip("[]").split(",")][2] == pytest.approx(90)


# --- populate follows the screener (ADR 0051 rule 6) ------------------------------------------


def test_invalidate_from_ends_every_span_before_the_rewritten_date():
    store = ss.ScreenStore(_Registry())
    a = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    b = store.register(QUERY, ref="screen:2", params={"min_rs": 90})
    queued = store.register(QUERY, ref="screen:3", params={"min_rs": 70})
    store._span(store.get(a), date(2020, 1, 2), date(2024, 6, 28))
    store._span(store.get(b), date(2024, 3, 4), date(2024, 6, 28))
    assert sorted(store.invalidate_from(date(2024, 3, 4))) == sorted([a, b])
    assert (store.get(a).first_session, store.get(a).last_session) == (date(2020, 1, 2), date(2024, 3, 3))
    assert store.get(b).first_session is None and store.get(b).last_session is None, "nothing valid is left"
    assert store.get(queued).last_session is None
    assert store.invalidate_from(date(2024, 3, 4)) == [], "already before the date"


def test_a_sibling_rewrite_ends_the_spans_of_the_masks_that_read_it():
    """ADR 0071 rule 2: a sibling table's rewrite is a screener rewrite for the masks reading it."""
    store = ss.ScreenStore(_Registry())
    stage = {**QUERY, "where": {"type": "eq", "left": {"type": "ref", "ns": "row", "field": "stage_primary"},
                                 "right": {"type": "lit", "value": "2"}}}
    spine = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    reads = store.register(stage, ref="screen:2")
    for h in (spine, reads):
        store._span(store.get(h), date(2020, 1, 2), date(2024, 6, 28))
    assert store.invalidate_from(date(2024, 3, 4), "screener_ownership_daily") == [], "no mask reads ownership"
    assert store.invalidate_from(date(2024, 3, 4), "screener_stage_weekly_daily") == [reads]
    assert store.get(reads).last_session == date(2024, 3, 3)
    assert store.get(spine).last_session == date(2024, 6, 28), "a mask that doesn't read it keeps its span"
    assert sorted(store.invalidate_from(date(2024, 2, 1))) == sorted([spine, reads]), "a spine rewrite ends every span"


def test_registry_versions_grow_with_every_write():
    reg = _Registry()
    store = ss.ScreenStore(reg)
    h = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    stamps = []
    for _ in range(5):
        store._span(store.get(h), date(2024, 1, 2), date(2024, 1, 5))
        stamps.append(reg.rows[h]["updated_at"])
    assert stamps == sorted(stamps) and len(set(stamps)) == 5


def test_one_failing_mask_is_reported_and_the_others_still_refresh(monkeypatch):
    store = ss.ScreenStore(_Registry())
    a = store.register(QUERY, ref="screen:1", params={"min_rs": 80})
    b = store.register(QUERY, ref="screen:2", params={"min_rs": 90})
    monkeypatch.setattr(store, "screener_span", lambda: (date(2024, 1, 2), date(2024, 1, 5)))
    rebuilt = []

    def rebuild(h, start, end):
        if h == a:
            raise MemoryError("MEMORY_LIMIT_EXCEEDED")
        rebuilt.append((h, start, end))
        return 0

    monkeypatch.setattr(store, "rebuild", rebuild)
    outcome = store.refresh()
    assert outcome[a].startswith("failed: MemoryError")
    assert outcome[b] == "rebuilt 2024-01-02..2024-01-05" and rebuilt == [(b, date(2024, 1, 2), date(2024, 1, 5))]


# --- populate follows the screener (ADR 0051 rule 6) ------------------------------------------


class _Tables:
    def __init__(self, found):
        self.found = found

    def query(self, sql, parameters=None, settings=None):
        from types import SimpleNamespace
        assert "system.tables" in sql and set(parameters["names"]) == {ss.REGISTRY, ss.REFS, ss.MEMBERSHIP, ss.METRICS, ss.SECTORS}
        return SimpleNamespace(result_rows=[(self.found,)])


def _populator(found):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator.__new__(DataPopulator)
    pop._populate_query_settings = lambda *a, **k: {}
    pop.client = _Tables(found)
    return pop


def test_populate_writes_the_screener_rewrite_to_the_registry_before_the_screener_runs(monkeypatch):
    calls = []

    class _Store:
        def __init__(self, client, settings=None):
            pass

        def invalidate_from(self, day, table):
            calls.append((day, table))

    monkeypatch.setattr(ss, "ScreenStore", _Store)
    pop = _populator(5)
    pop._note_screener_rewrite("daily_metrics", "1997-12-31")
    pop._note_screener_rewrite("screener_forecast_models_daily", "1997-12-31")
    assert calls == [], "only the screener's and its joined siblings' rewrites count (ADR 0071 rule 6)"
    pop._note_screener_rewrite("screener_price_tech_daily", "2024-03-01")
    assert calls == [(date(2024, 3, 1), "screener_price_tech_daily")], "persisted at once, not held until the refresh"
    pop._note_screener_rewrite("screener_stage_weekly_daily", "2024-03-08")
    assert calls[-1] == (date(2024, 3, 8), "screener_stage_weekly_daily"), "a joined sibling's rewrite counts (ADR 0071)"
    _populator(4)._note_screener_rewrite("screener_price_tech_daily", "2024-03-01")
    assert len(calls) == 2, "skipped until all four screen tables exist"


def test_populate_reports_screen_failures_without_failing_the_nightly(monkeypatch, capsys):
    class _Store:
        outcome = {"a" * 64: "failed: MemoryError: too big", "b" * 64: "rebuilt 2024-01-02..2024-01-05", "c" * 64: "current"}

        def __init__(self, client, settings=None):
            pass

        def refresh(self):
            return self.outcome

    monkeypatch.setattr(ss, "ScreenStore", _Store)
    _populator(4)._refresh_screens()
    assert capsys.readouterr().out == "", "skipped until the screen tables exist"
    _populator(5)._refresh_screens()
    out = capsys.readouterr().out
    assert "Stored screens: 1 current, 1 failed, 1 rebuilt" in out
    assert "STORED SCREEN FAILED aaaaaaaaaaaa: failed: MemoryError" in out

    def boom(self):
        raise RuntimeError("registry unreadable")

    monkeypatch.setattr(_Store, "refresh", boom)
    _populator(5)._refresh_screens()  # does not raise
    assert "STORED SCREENS FAILED: RuntimeError: registry unreadable" in capsys.readouterr().out


# --- end to end on the test ClickHouse ---------------------------------------------------------


@pytest.mark.integration
def test_register_backfill_refresh_and_drop_on_the_test_clickhouse(global_client, monkeypatch):
    import os

    import clickhouse_connect
    from sigmarail_spec.lang import parse_query
    from sigmarail_spec.lang.screen_mask import mask_query, screen_mask

    import sigmarail.ch_deletes as ch
    from sigmarail.lang.query_sql import query_to_sql
    from sigmarail.sql_script import split_sql_statements

    monkeypatch.setattr(ch, "DELETE_POLL_SECONDS", 0.2)
    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t257_screen_store"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="", database=database)
        script = SCHEMA + """
CREATE TABLE screener_price_tech_daily (ticker String, date Date, closeadj Nullable(Float64),
  rs_rating Nullable(Float64), sector String, security_type LowCardinality(String),
  classification_pit Bool, lastupdated DateTime) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32) ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence SELECT d, toUInt32(row_number() OVER (ORDER BY d)) FROM
  (SELECT toDate('2023-12-20') + number AS d FROM numbers(30) WHERE toDayOfWeek(toDate('2023-12-20') + number) <= 5);
INSERT INTO screener_price_tech_daily SELECT t, d, 10 + (cityHash64(t, d) % 100) / 10, (cityHash64(t, d, 'rs') % 99) + 1,
  if(t IN ('AAA','BBB'), 'Technology', 'Energy'), 'common_stock', true, toDateTime('2024-01-01 00:00:00')
FROM (SELECT arrayJoin(['AAA','BBB','CCC','DDD','EEE','FFF']) AS t) AS tt
CROSS JOIN (SELECT date AS d FROM daily_price_sequence) AS dd;
"""
        for statement in split_sql_statements(script):
            client.command(statement)
        store = ss.ScreenStore(client)
        query = {"type": "query", "version": 3, "from": "screener", "fields": {"t": {"type": "ref", "ns": "row", "field": "ticker"}},
                 "where": {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"}, "right": {"type": "lit", "value": 20}},
                 "order_by": [{"expr": {"type": "ref", "ns": "row", "field": "rs_rating"}, "direction": "desc"}],
                 "limit": {"type": "lit", "value": 3}}
        h = store.register(query, ref="screen:1")
        assert store.refresh()[h].startswith("rebuilt"), "a queued mask is backfilled"
        days = [r[0] for r in client.query("SELECT date FROM daily_price_sequence ORDER BY date").result_rows]
        compiled = parse_query(mask_query(screen_mask(query)))

        def members(day):
            return [r[0] for r in client.query(
                "SELECT ticker FROM screen_membership WHERE screen_hash = {h:String} AND date = {d:Date} ORDER BY position",
                parameters={"h": h, "d": day}).result_rows]

        # The stored facts equal on-demand membership and components, row for row (ADR 0052).
        from sigmarail.screen_components import components_sql, sector_components_sql

        lo, hi = days[1], days[-1]
        cols = ("date, members, entries, exits, ew_return, ew_unpriced, rs_rating_p10, rs_rating_p25, rs_rating_p50, "
                "rs_rating_p75, rs_rating_p90, rs_rating_known, classification_pit_members")

        def assert_stored_equals_on_demand():
            for day in days:
                sql, values = query_to_sql(compiled, as_of=day)
                assert members(day) == [r[0] for r in client.query(sql, parameters=values).result_rows], day
            assert client.query("SELECT count() FROM screen_metrics_daily FINAL WHERE screen_hash = {h:String}",
                                parameters={"h": h}).result_rows[0][0] == len(days), "one rollup row per session"
            stored = client.query(f"SELECT {cols} FROM screen_metrics_daily FINAL WHERE screen_hash = {{h:String}} "
                                  "AND date BETWEEN {lo:Date} AND {hi:Date} ORDER BY date",
                                  parameters={"h": h, "lo": lo, "hi": hi}).result_rows
            sql, values = components_sql(compiled, start=lo, end=hi)
            assert [tuple(r) for r in stored] == [tuple(r) for r in client.query(sql, parameters=values).result_rows]
            stored = client.query("SELECT date, sector, security_type, members, entries, exits FROM screen_metrics_sector_daily "
                                  "FINAL WHERE screen_hash = {h:String} AND date BETWEEN {lo:Date} AND {hi:Date} "
                                  "ORDER BY date, sector, security_type", parameters={"h": h, "lo": lo, "hi": hi}).result_rows
            sql, values = sector_components_sql(compiled, start=lo, end=hi)
            assert [tuple(r) for r in stored] == [tuple(r) for r in client.query(sql, parameters=values).result_rows]

        assert_stored_equals_on_demand()
        assert (store.get(h).first_session, store.get(h).last_session) == (days[0], days[-1])
        assert store.refresh()[h] == "current", "nothing new, nothing rewritten"

        # The Universe read path: exact daily shares, and returns compounded per calendar bucket (ADR 0053).
        import json as _json
        from pathlib import Path as _Path
        doc = _json.loads((_Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3"
                           / "liquid-rs-leaders.json").read_text())
        # Keep the example's output fields (its rules read them); the mask is where, order_by and limit.
        doc["universe"]["query"] = {**doc["universe"]["query"], **{k: query[k] for k in ("where", "order_by", "limit")}}
        daily = ss.screen_facts(doc, lo, hi, bucket="session", client=client)
        assert daily["stored"] and daily["screen_hash"] == h and daily["bucket"] == "session"
        member_count = {p["bucket_start"]: p["members"] for p in daily["points"]}
        for row in daily["sectors"]:
            if member_count[row["bucket_start"]]:
                assert row["share"] == pytest.approx(row["members_mean"] / member_count[row["bucket_start"]])
        weekly = ss.screen_facts(doc, lo, hi, bucket="week", client=client)
        by_week: dict = {}
        for p in daily["points"]:
            if p["ew_return"] is not None:
                week = date.fromisoformat(p["bucket_start"]) - timedelta(days=date.fromisoformat(p["bucket_start"]).weekday())
                by_week[week.isoformat()] = by_week.get(week.isoformat(), 1.0) * (1 + p["ew_return"])
        for p in weekly["points"]:
            assert p["ew_return"] == pytest.approx(by_week[p["bucket_start"]] - 1), "compounded, never one sampled day"
            assert p["sessions"] >= 1
        assert sum(p["sessions"] for p in weekly["points"]) == len(daily["points"]), "every session counts"

        # The screener rewrites one session: the mask follows it from that date.
        day = days[10]
        client.command("INSERT INTO screener_price_tech_daily SELECT ticker, date, closeadj, if(ticker = 'FFF', 100, 1), "
                       "sector, security_type, classification_pit, toDateTime('2024-02-01 00:00:00') "
                       "FROM screener_price_tech_daily FINAL WHERE date = {d:Date}", parameters={"d": day})
        store.invalidate_from(day)  # populate does this before the screener writes
        assert store.refresh()[h] == f"rebuilt {day}..{days[-1]}"
        assert members(day) == ["FFF"], "only FFF passes rs_rating >= 20 on the rewritten date"
        assert client.query("SELECT members FROM screen_metrics_daily FINAL WHERE screen_hash = {h:String} AND date = {d:Date}",
                            parameters={"h": h, "d": day}).result_rows[0][0] == 1
        assert_stored_equals_on_demand()

        # A rebuild that stops in its second year leaves the first year valid and the rest for
        # the next refresh, which repairs it (the sessions span 2023 and 2024).
        assert days[0].year == 2023 and days[-1].year == 2024
        real_rollup = store._rollup

        def rollup_then_stop(span):
            if span["lo"].year == 2024:
                client.command("ALTER TABLE screen_metrics_daily DELETE WHERE screen_hash = {h:String} AND date >= {d:Date} "
                               "SETTINGS mutations_sync = 2", parameters={"h": h, "d": span["lo"]})
                raise MemoryError("stopped mid-rebuild")
            real_rollup(span)

        monkeypatch.setattr(store, "_rollup", rollup_then_stop)
        with pytest.raises(MemoryError):
            store.rebuild(h, days[0], days[-1])
        assert (store.get(h).first_session, store.get(h).last_session) == (days[0], date(2023, 12, 31))
        monkeypatch.setattr(store, "_rollup", real_rollup)
        first_2024 = next(d for d in days if d.year == 2024)
        assert store.refresh()[h] == f"rebuilt {date(2024, 1, 1)}..{days[-1]}" and first_2024 >= date(2024, 1, 1)
        assert_stored_equals_on_demand()

        # An expired mask is dropped with its rows.
        from datetime import datetime as dt
        store.unreference(h, "screen:1", now=dt(2026, 1, 1))
        assert store.refresh(now=dt(2026, 2, 1))[h] == "dropped"
        for table in (ss.MEMBERSHIP, ss.METRICS, ss.SECTORS, ss.REFS, ss.REGISTRY):
            assert client.query(f"SELECT count() FROM {table} WHERE screen_hash = {{h:String}}",
                                parameters={"h": h}).result_rows[0][0] == 0, table
        client.close()
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def test_stored_screens_stay_off_while_screen_refs_is_missing(capsys):
    """Four of the five tables: screen_refs not created yet (an Operator step, #339)."""
    pop = _populator(4)
    assert pop._screen_store() is None
    pop._note_screener_rewrite("screener_price_tech_daily", "2024-03-01")  # nothing is invalidated
    pop._refresh_screens()  # nothing is refreshed or dropped
    assert capsys.readouterr().out == "", "no stored-screen table was read"
    assert isinstance(_populator(5)._screen_store(), ss.ScreenStore)


def test_a_scoped_run_defers_the_stored_screen_refresh(monkeypatch, capsys):
    refreshed = []

    class _Store:
        def __init__(self, client, settings=None):
            pass

        def refresh(self):
            refreshed.append(True)
            return {}

    monkeypatch.setattr(ss, "ScreenStore", _Store)
    pop = _populator(5)
    pop._manual_scope = ["AAPL", "MSFT"]
    pop._refresh_screens()
    assert refreshed == [], "a --tickers run leaves the rebuild to the next unscoped refresh (#388)"
    assert "Stored screens: deferred" in capsys.readouterr().out
    pop._manual_scope = None
    pop._refresh_screens()
    assert refreshed == [True], "an unscoped run still refreshes"
