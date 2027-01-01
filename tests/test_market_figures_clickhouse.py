"""The Market page's stored figures and its rotation reader, on a real ClickHouse with made-up stocks (ADR 0164).

Every stock returns nothing on every session but the ones a test names, so a line is flat with one step. A
step of ``x`` (a logarithm) that is ``m`` sessions old, counting its own, makes the strength
``(exp(x * (min(m, 5) / 5 - m / 50)) - 1) * 100``: the 5-session average less the 50-session one.
"""
from __future__ import annotations

import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail import market_figures as mf
from sigmarail import populate, ticker_gate
from sigmarail.condition_counts import CALENDAR_TABLE
from sigmarail.market_rotation import leader_state, market_rotation
from sigmarail.query import query_dataset
from sigmarail.sql_script import split_sql_statements
from tests.support.clickhouse_server import own_database, private_server
from tests.support.ticker_gate import gate_statements, raw_table_ddl

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
GROUP, STOCK, LEADERS = mf.TABLES
CORE, SPLIT, RETURNS = mf.SOURCES


def sessions(count: int) -> list[date]:
    """``count`` weekdays from 2025-11-03, so they cross a year."""
    found, day = [], date(2025, 11, 3)
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day += timedelta(days=1)
    return found


#: DAYS[n - 1] is session n.
DAYS = sessions(75)
#: The four stocks every test starts with: two in Technology, two in Energy.
SECTORS = {"A": "Technology", "B": "Technology", "C": "Energy", "D": "Energy"}


class Market:
    """The source tables. A stock's facts on a session are ``BASE`` with what the test changes."""

    BASE = {"return": 0.0, "member": True, "industry": "Widgets", "marketcap": 5000.0, "rs_rating": 50.0,
            "close": 10.0, "high": 11.0, "low": 9.0, "sma50d": 9.0, "sma200d": 9.0, "ema21d": 9.0, "atr_14": 1.0,
            "high_52w": 20.0, "low_52w": 5.0, "adv20_dollar": 5e7}

    def __init__(self, client):
        self.client, self.facts = client, {}

    def stock(self, ticker: str, sector: str, days=DAYS, **facts) -> None:
        for day in days:
            self.facts[ticker, day] = {**self.BASE, "sector": sector, **facts}

    def on(self, ticker: str, *numbers: int, **facts) -> None:
        for number in numbers:
            self.facts[ticker, DAYS[number - 1]].update(facts)

    def load(self) -> None:
        names = sorted({ticker for ticker, _ in self.facts})
        self._insert("tickers", ["table", "permaticker", "ticker", "name"],
                     [["SEP", f"10{t}", t, f"{t} Company"] for t in names])
        ticker_gate.write_gate(self.client)
        rows = [(t, f"10{t}", d, f) for (t, d), f in self.facts.items()]
        self._insert("broad_market_constituents", ["ticker", "date"], [[t, d] for t, _, d, f in rows if f["member"]])
        core = ["sector", "industry", "marketcap", "rs_rating"]
        self._insert(CORE, ["ticker", "permaticker", "company_name", "date", *core],
                     [[t, p, f"{t} Company", d, *(f[c] for c in core)] for t, p, d, f in rows])
        split = ["close", "high", "low", "sma50d", "sma200d", "ema21d", "atr_14", "high_52w", "low_52w", "adv20_dollar"]
        self._insert(SPLIT, ["ticker", "permaticker", "date", *split],
                     [[t, p, d, *(f[c] for c in split)] for t, p, d, f in rows])
        self._insert(RETURNS, ["ticker", "permaticker", "date", "total_return"],
                     [[t, p, d, f["return"]] for t, p, d, f in rows])

    def _insert(self, table, columns, rows) -> None:
        self.client.insert(table, rows, column_names=columns)

    def fill(self, first: int, last: int) -> None:
        mf.fill(self.client, DAYS[first - 1], DAYS[last - 1], build_id=7, settings={})

    def delete(self, table: str, where: str) -> None:
        self.client.command(f"ALTER TABLE {table} DELETE WHERE {where} SETTINGS mutations_sync = 2")

    def group(self, level: str, name: str, number: int, *columns: str):
        return self._one(GROUP, f"level = '{level}' AND group_name = '{name}'", number, columns)

    def held(self, ticker: str, number: int, *columns: str):
        return self._one(STOCK, f"ticker = '{ticker}'", number, columns)

    def leaders(self, number: int, *columns: str):
        return self._one(LEADERS, "1", number, columns)

    def _one(self, table, where, number, columns):
        rows = self.client.query(
            f"SELECT {', '.join(columns)} FROM {table} FINAL WHERE {where} AND date = '{DAYS[number - 1]}'").result_rows
        if not rows:
            return None
        ((*values,),) = rows
        return values[0] if len(values) == 1 else tuple(values)


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


@pytest.fixture
def market(port, request):
    name = re.sub(r"\W", "_", request.node.name)[:60]
    with own_database(port, name) as client:
        client.command(raw_table_ddl("tickers").strip().rstrip(";"))
        for statement in gate_statements(admit_all=True):
            client.command(statement.strip().rstrip(";"))
        ddl = {m[1]: s for path in SCHEMA.glob("*.sql") for s in split_sql_statements(path.read_text())
               if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}
        for table in (mf.MEMBERS, *mf.SOURCES, *mf.TABLES, CALENDAR_TABLE):
            client.command(ddl[table])
        client.insert(CALENDAR_TABLE, [[day] for day in DAYS], column_names=["date"])
        made = Market(client)
        for ticker, sector in SECTORS.items():
            made.stock(ticker, sector)
        yield made


def strength(step: float, age: int) -> float:
    """The strength ``age`` sessions into a line that stepped once by the factor ``step``."""
    return (step ** (min(age, 5) / 5 - age / 50) - 1) * 100


# --- rotation ------------------------------------------------------------------------------------------------


def test_a_groups_rotation_is_its_line_against_the_market_over_50_sessions(market) -> None:
    """On session 61 A gains 20%: Technology averages 10%, the market 5% and Energy nothing."""
    market.on("A", 61, **{"return": 0.2})
    market.load()
    market.fill(61, 75)

    assert market.group("sector", "Technology", 61, "average_return") == pytest.approx(0.10)
    assert market.group("market", "Broad market", 61, "average_return", "rotation_strength") == (
        pytest.approx(0.05), 0.0)
    for name, step in (("Technology", 1.10 / 1.05), ("Energy", 1 / 1.05)):
        # Session 65 is the fifth with the step: (1.10 / 1.05) ** 0.9 is 4.275684% above the 50-session average.
        now = market.group("sector", name, 65, "rotation_strength", "rotation_change")
        assert now == (pytest.approx(strength(step, 5)), pytest.approx(strength(step, 5)))
        later = market.group("sector", name, 75, "rotation_strength", "rotation_change")
        assert later == (pytest.approx(strength(step, 15)), pytest.approx(strength(step, 15) - strength(step, 5)))
    assert market.group("sector", "Technology", 65, "rotation_strength") == pytest.approx(4.275684, abs=1e-6)


def test_rotation_is_unknown_until_there_are_50_sessions_and_its_change_10_later(market) -> None:
    market.load()
    market.fill(1, 75)
    assert [market.group("sector", "Energy", n, "rotation_strength") for n in (1, 49, 50)] == [None, None, 0.0]
    assert [market.held("C", n, "rotation_strength") for n in (1, 49, 50)] == [None, None, 0.0]
    assert [market.group("sector", "Energy", n, "rotation_change") for n in (59, 60)] == [None, 0.0]
    assert [market.held("C", n, "rotation_change") for n in (59, 60)] == [None, 0.0]
    assert market.group("sector", "Energy", 1, "member_count", "average_return") == (2, None)


def test_a_group_counts_30_percent_of_a_larger_move_and_a_stocks_own_line_counts_all_of_it(market) -> None:
    """A gains 50% and C loses 40%: Technology averages 15%, Energy -15% and the market nothing."""
    market.on("A", 61, **{"return": 0.5})
    market.on("C", 61, **{"return": -0.4})
    market.load()
    market.fill(61, 65)
    assert market.group("sector", "Technology", 61, "average_return") == pytest.approx(0.15)
    assert market.group("sector", "Energy", 61, "average_return") == pytest.approx(-0.15)
    assert market.group("market", "Broad market", 61, "average_return") == pytest.approx(0.0)
    assert market.held("A", 65, "rotation_strength") == pytest.approx(strength(1.5, 5))
    assert market.held("C", 65, "rotation_strength") == pytest.approx(strength(0.6, 5))


def test_a_groups_return_uses_the_members_and_groups_of_the_session_before(market) -> None:
    """On session 61 E joins after doubling, B moves to Energy after gaining 10%, and D leaves after losing 20%."""
    market.stock("E", "Technology", member=False)
    market.on("E", 61, **{"return": 1.0, "member": True})
    market.on("B", 61, **{"return": 0.1, "sector": "Energy"})
    market.on("D", 61, **{"return": -0.2, "member": False})
    market.load()
    market.fill(61, 61)
    assert market.group("sector", "Technology", 61, "member_count", "average_return") == (2, pytest.approx(0.05))
    assert market.group("sector", "Energy", 61, "member_count", "average_return") == (2, pytest.approx(-0.10))
    assert market.group("market", "Broad market", 61, "member_count", "average_return") == (4, pytest.approx(-0.025))


def test_an_unknown_return_is_left_out_of_the_group_and_makes_the_stocks_rotation_unknown(market) -> None:
    """D's return on session 30 is unknown: it is in the 50 sessions up to 78 and its change is unknown with it."""
    market.on("C", 30, **{"return": 0.1})
    market.on("D", 30, **{"return": None})
    market.load()
    market.fill(30, 75)
    # Energy is C alone that day, and the market three stocks. Counting D as 0 would give 5% and 2.5%.
    assert market.group("sector", "Energy", 30, "average_return") == pytest.approx(0.1)
    assert market.group("market", "Broad market", 30, "average_return") == pytest.approx(0.1 / 3)
    assert market.held("D", 75, "rotation_strength", "rotation_change") == (None, None)
    # The step is 46 sessions old for Energy, whose own figures stay known.
    assert market.group("sector", "Energy", 75, "rotation_strength") == pytest.approx(strength(1.1 / (1 + 0.1 / 3), 46))


# --- groups and breadth ----------------------------------------------------------------------------------------


def test_sizes_are_read_from_the_market_value_of_that_session(market) -> None:
    """Market value is in millions. A has $200 billion, then more; D's is unknown, so it has no size."""
    market.on("A", 60, marketcap=200_000.0)
    market.on("A", 61, marketcap=200_001.0)
    market.on("B", 60, 61, marketcap=9_999.0)
    market.on("C", 60, marketcap=2_000.0)
    market.on("C", 61, marketcap=1_999.0)
    market.on("D", 60, 61, marketcap=None)
    market.load()
    market.fill(60, 61)
    found = market.client.query(
        f"SELECT date, group_name, member_count FROM {GROUP} FINAL WHERE level = 'size' "
        "ORDER BY date, group_name").result_rows
    assert found == [
        (DAYS[59], "$10 to $200 billion", 1), (DAYS[59], "$2 to $10 billion", 2),
        (DAYS[60], "$2 to $10 billion", 1), (DAYS[60], "Over $200 billion", 1), (DAYS[60], "Under $2 billion", 1),
    ]


def test_breadth_counts_closes_above_known_averages_and_new_highs_and_lows(market) -> None:
    """A close at its average is not above it, and B, whose 200-day average is unknown, is left out of that share."""
    market.on("A", 61, close=12.0, high=20.0, sma50d=12.0)
    market.on("B", 61, sma200d=None, high=21.0)
    market.on("C", 61, close=8.0, low=5.0)
    market.load()
    market.fill(61, 61)
    columns = ("pct_above_ema21d", "pct_above_sma50d", "pct_above_sma200d", "new_highs_52w", "new_lows_52w")
    assert market.group("market", "Broad market", 61, *columns) == (0.75, 0.5, pytest.approx(2 / 3), 2, 1)
    assert market.group("sector", "Technology", 61, *columns) == (1.0, 0.5, 1.0, 2, 0)
    assert market.group("industry", "Widgets", 61, "member_count") == 4


def test_new_highs_and_lows_are_unknown_when_no_stock_has_the_figures(market) -> None:
    for ticker in "ABCD":
        market.on(ticker, 61, 62, high_52w=None, low_52w=None)
    market.on("A", 62, high_52w=20.0, low_52w=5.0)
    market.load()
    market.fill(61, 62)
    columns = ("new_highs_52w", "new_lows_52w")
    assert market.group("market", "Broad market", 61, *columns) == (None, None)
    assert market.group("market", "Broad market", 62, *columns) == (0, 0)


def test_a_stocks_row_holds_its_figures_of_the_session(market) -> None:
    market.on("A", 61, rs_rating=97.0, close=12.5, ema21d=10.0, atr_14=2.0, adv20_dollar=3e8, sma50d=None)
    market.on("B", 61, rs_rating=None, atr_14=None)
    market.load()
    market.fill(61, 61)
    columns = ("permaticker", "sector", "industry", "rs_rating", "adv20_dollar", "ext21d_atr",
               "above_sma50d")
    assert market.held("A", 61, *columns) == ("10A", "Technology", "Widgets", 97.0, 3e8, 1.25, None)
    assert market.held("B", 61, *columns) == ("10B", "Technology", "Widgets", None, 5e7, None, True)


# --- leaders ---------------------------------------------------------------------------------------------------

#: The close with a 50-day average of 9, a 21-day average of 10 and a true range of 1, and the state it gives.
STATES = {
    "L1": ({"close": 8.0}, "below_sma50d"),
    "L2": ({"close": 9.0}, "below_sma50d"),
    "L3": ({"close": 9.5}, "near_ema21d"),
    "L4": ({"close": 11.0}, "near_ema21d"),
    "L5": ({"close": 11.25}, "trending"),
    "L6": ({"close": 13.0}, "trending"),
    "L7": ({"close": 13.25}, "extended"),
    "L8": ({"close": 13.25, "atr_14": None}, None),
    "L9": ({"close": 13.25, "sma50d": None}, None),
    "N1": ({"close": 13.25, "rs_rating": 89.9}, None),
    "N2": ({"close": 13.25, "adv20_dollar": 99_999_999.0}, None),
    "N3": ({"close": 13.25, "rs_rating": None}, None),
}


def test_leaders_are_counted_by_state_and_the_reader_names_the_same_states(market) -> None:
    leading = {"ema21d": 10.0, "rs_rating": 90.0, "adv20_dollar": 1e8}
    for ticker, (facts, _) in STATES.items():
        market.stock(ticker, "Energy", **{**leading, **facts})
    market.load()
    market.fill(61, 61)
    assert market.leaders(61, "leaders", "below_sma50d", "near_ema21d", "trending", "extended") == (7, 2, 2, 2, 1)
    rows = market_rotation(market.client, as_of_date=DAYS[60], level="stock", weeks=1)["rows"]
    assert {r["ticker"]: r["leader_state"] for r in rows} == {
        **dict.fromkeys(SECTORS), **{ticker: state for ticker, (_, state) in STATES.items()}}


def test_leaders_of_20_sessions_earlier_are_followed_wherever_they_went(market) -> None:
    """Four led on session 41. On 61 E is above, F below, G out of the broad market but above, H unknown.
    D led on sessions 40 and 42 only, so it is no leader of session 41. I's place was unknown on 41, so it
    was not counted then and is not followed, although it is above its average on 61."""
    for ticker in "EFGHI":
        market.stock(ticker, "Energy", rs_rating=95.0, adv20_dollar=2e8)
    for n in (40, 42):
        market.on("D", n, rs_rating=95.0, adv20_dollar=2e8)
    market.on("I", 41, atr_14=None)
    market.on("I", 61, rs_rating=40.0)
    market.on("F", 61, close=8.0)
    market.on("G", 61, member=False, rs_rating=40.0)
    market.on("H", 61, sma50d=None)
    market.load()
    market.fill(1, 61)
    assert market.leaders(41, "leaders") == 4
    assert market.leaders(61, "leaders", "leaders_20d_ago", "held_sma50d") == (2, 3, 2)
    assert market.leaders(20, "leaders", "leaders_20d_ago", "held_sma50d") == (5, None, None)
    assert market.leaders(21, "leaders_20d_ago", "held_sma50d") == (5, 5)


@pytest.mark.parametrize("unknown", ["rs_rating", "adv20_dollar", "sma50d", "ema21d", "atr_14"])
def test_leaders_are_unknown_when_no_stock_can_be_judged_and_none_when_all_fall_short(market, unknown) -> None:
    """Session 40 has figures and no leader: 0. On session 41 one of the figures is unknown for every stock."""
    for ticker in SECTORS:
        market.on(ticker, 41, **{unknown: None})
    market.load()
    market.fill(40, 61)
    counts = ("leaders", "below_sma50d", "near_ema21d", "trending", "extended")
    assert market.leaders(40, *counts) == (0, 0, 0, 0, 0)
    assert market.leaders(41, *counts) == (None, None, None, None, None)
    assert market.leaders(60, "leaders", "leaders_20d_ago", "held_sma50d") == (0, 0, 0)
    assert market.leaders(61, "leaders", "leaders_20d_ago", "held_sma50d") == (0, None, None)


@pytest.mark.parametrize("unknown", range(4))
def test_a_leader_state_needs_every_figure(unknown) -> None:
    figures = [95.0, 2e8, True, 2.0]
    assert leader_state(*figures) == "trending"
    figures[unknown] = None
    assert leader_state(*figures) is None


# --- the fill --------------------------------------------------------------------------------------------------


def _stored(client) -> dict:
    return {table: client.query(f"SELECT * EXCEPT (lastupdated) FROM {table} FINAL ORDER BY ALL").result_rows
            for table in mf.TABLES}


def test_a_refill_gives_the_same_rows_whatever_range_it_covers(market) -> None:
    for number, ticker in enumerate("ABCD" * 15, start=1):
        market.on(ticker, number, **{"return": number / 700})
    market.load()
    market.fill(1, 75)
    first = _stored(market.client)
    assert [len(rows) for rows in first.values()] == [75 * 5, 75 * 4, 75]
    market.fill(1, 75)
    assert _stored(market.client) == first
    market.fill(64, 64)
    assert _stored(market.client) == first


def test_a_refill_removes_the_rows_of_a_stock_that_left_and_only_inside_its_range(market) -> None:
    market.load()
    market.fill(60, 61)
    market.delete(mf.MEMBERS, "ticker = 'D'")
    market.fill(61, 61)
    assert market.held("D", 61, "ticker") is None
    assert market.held("D", 60, "ticker") == "D"
    assert market.group("sector", "Energy", 61, "member_count") == 1


def test_a_refill_removes_the_row_of_a_group_that_lost_its_last_member(market) -> None:
    market.load()
    market.fill(60, 61)
    market.delete(mf.MEMBERS, f"ticker IN ('C', 'D') AND date = '{DAYS[60]}'")
    market.fill(61, 61)
    assert market.group("sector", "Energy", 60, "member_count") == 2
    assert market.group("sector", "Energy", 61, "member_count") is None
    assert market.group("sector", "Technology", 61, "member_count") == 2


def test_a_range_is_cut_into_months_newest_first() -> None:
    assert mf.months(date(2025, 12, 30), date(2026, 2, 3)) == [
        (date(2026, 2, 1), date(2026, 2, 3)), (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2025, 12, 30), date(2025, 12, 31))]


def _command(market, monkeypatch, tmp_path, *argv: str) -> int:
    monkeypatch.setattr(populate, "get_client", lambda: market.client)
    monkeypatch.setattr(mf, "process_shared_args", lambda args: None)
    monkeypatch.setattr(populate.DataPopulator, "_lineage_lock_path", lambda self: tmp_path / "populate.lock")
    return mf.main(list(argv))


def test_the_command_fills_its_range_and_a_plan_writes_nothing(market, monkeypatch, tmp_path, capsys) -> None:
    market.load()
    days = ["--start", str(DAYS[60]), "--end", str(DAYS[64])]
    assert _command(market, monkeypatch, tmp_path, *days, "--plan") == 0
    assert [len(rows) for rows in _stored(market.client).values()] == [0, 0, 0]
    assert _command(market, monkeypatch, tmp_path, *days) == 0
    assert [len(rows) for rows in _stored(market.client).values()] == [25, 20, 5]
    assert "market_stock_daily: 20 rows, 0 removed" in capsys.readouterr().out


@pytest.mark.parametrize("source", mf.SOURCES)
def test_the_command_refuses_a_partly_loaded_session_and_keeps_what_is_stored(
        market, monkeypatch, tmp_path, capsys, source) -> None:
    """Session 61 reads 10 and 12 too. One of the four stocks has no row on 10, and none has on 12."""
    market.load()
    market.fill(61, 61)
    before = _stored(market.client)
    market.delete(source, f"(date = '{DAYS[9]}' AND ticker = 'D') OR date = '{DAYS[11]}'")
    assert _command(market, monkeypatch, tmp_path, "--start", str(DAYS[60]), "--end", str(DAYS[60])) == 2
    assert (f"{source} has rows for 75.0% of the broad-market stocks of {DAYS[9]}, the first of 2 sessions with too "
            "few; at least 99% is needed. Nothing was written.") in capsys.readouterr().err
    assert _stored(market.client) == before


def test_a_session_passes_at_99_percent_of_its_members_and_not_below(market) -> None:
    for n in range(96):
        market.stock(f"S{n}", "Energy", days=DAYS[:2])
    market.load()
    market.delete(SPLIT, f"ticker = 'S0' AND date = '{DAYS[0]}'")
    assert mf.refuse_missing_sessions(market.client, DAYS[0], DAYS[1]) == 2
    market.delete(SPLIT, f"ticker = 'S1' AND date = '{DAYS[0]}'")
    with pytest.raises(mf.FillError, match=f"{SPLIT} has rows for 98.0% of the broad-market stocks of {DAYS[0]};"):
        mf.refuse_missing_sessions(market.client, DAYS[0], DAYS[1])


@pytest.mark.parametrize(("start", "end", "reason"), [
    ("2026-02-02", "2026-02-01", "--start is after --end"),
    ("2024-01-01", "2026-03-11", "longer than 800 days"),
    ("2020-01-01", "2020-01-31", "no session from 2020-01-01 to 2020-01-31"),
])
def test_the_command_refuses_a_range_it_cannot_fill(market, monkeypatch, tmp_path, capsys, start, end, reason) -> None:
    market.load()
    assert _command(market, monkeypatch, tmp_path, "--start", start, "--end", end) == 2
    assert reason in capsys.readouterr().err


# --- the reads -------------------------------------------------------------------------------------------------


def test_the_core_query_serves_the_group_figures(market) -> None:
    market.on("A", 61, **{"return": 0.2})
    market.load()
    market.fill(61, 65)
    field = "sigmarail.field.market_group_daily.{0}.{0}".format
    answer = query_dataset({
        "module_id": "sigmarail.core", "dataset_id": "sigmarail.core.market_group_daily",
        "select": [{"field_id": field(c), "alias": c} for c in ("group_name", "member_count", "rotation_strength")],
        "where": {"op": "all", "items": [
            {"op": "eq", "field_id": field("level"), "value": "sector"},
            {"op": "eq", "field_id": field("date"), "value": str(DAYS[64])}]},
        "order_by": [{"field_id": field("group_name")}], "limit": 10}, market.client)
    assert "rows" in answer, answer
    assert [(r["group_name"], r["member_count"]) for r in answer["rows"]] == [("Energy", 2), ("Technology", 2)]
    assert answer["rows"][1]["rotation_strength"] == pytest.approx(strength(1.10 / 1.05, 5))


def test_the_reader_gives_every_fifth_session_back_and_lines_the_figures_up(market) -> None:
    """A Saturday reads the Friday before. Session 45 has no 50 sessions up to it, so its figures are unknown."""
    for ticker in "EFG":
        market.stock(ticker, "Energy", industry="Oil")
    market.on("A", 62, **{"return": 0.4})
    market.load()
    market.fill(1, 75)
    answer = market_rotation(market.client, as_of_date=DAYS[69] + timedelta(days=1), level="sector", weeks=6)
    shown = [45, 50, 55, 60, 65, 70]
    assert answer["as_of"] == str(DAYS[69])
    assert answer["sessions"] == [str(DAYS[n - 1]) for n in shown]
    # Technology has two stocks, fewer than five, so only Energy is listed.
    (energy,) = answer["rows"]
    assert {k: v for k, v in energy.items() if k not in ("strength", "change")} == {
        "id": "Energy", "ticker": None, "name": "Energy", "sector": "Energy", "industry": None, "member_count": 5}
    stored = [market.group("sector", "Energy", n, "rotation_strength", "rotation_change") for n in shown]
    assert (energy["strength"], energy["change"]) == ([s for s, _ in stored], [c for _, c in stored])
    # A's 40% counts as 30%: it makes the market's average of seven stocks 0.3 / 7 on session 62.
    assert energy["strength"] == [None, 0.0, 0.0, 0.0, pytest.approx(strength(1 / (1 + 0.3 / 7), 4)),
                                  pytest.approx(strength(1 / (1 + 0.3 / 7), 9))]


def test_a_gap_in_the_stored_sessions_leaves_its_figures_unknown_and_the_weeks_in_place(market) -> None:
    market.stock("E", "Energy")
    market.stock("F", "Energy")
    market.stock("G", "Energy")
    market.load()
    market.fill(50, 59)
    market.fill(63, 70)
    answer = market_rotation(market.client, as_of_date=DAYS[74], level="sector", weeks=5)
    assert (answer["as_of"], answer["sessions"]) == (str(DAYS[69]), [str(DAYS[n - 1]) for n in (50, 55, 60, 65, 70)])
    assert answer["rows"][0]["strength"] == [0.0, 0.0, None, 0.0, 0.0]
    assert answer["rows"][0]["change"] == [None, None, None, 0.0, 0.0]


def test_a_stock_without_a_company_name_is_called_by_its_ticker(market) -> None:
    market.load()
    market.fill(61, 61)
    market.delete(CORE, f"ticker = 'B' AND date = '{DAYS[60]}'")
    rows = market_rotation(market.client, as_of_date=DAYS[60], level="stock", weeks=1)["rows"]
    assert [r["name"] for r in rows] == ["A Company", "B", "C Company", "D Company"]


def test_the_reader_gives_an_industry_its_sector_and_a_stock_its_figures(market) -> None:
    for ticker in "EFGHI":
        market.stock(ticker, "Energy", industry="Oil")
    market.on("E", 61, rs_rating=95.0, adv20_dollar=2e8, **{"return": 0.02})
    market.on("E", 56, member=False)
    market.load()
    market.fill(50, 61)
    (oil,) = [r for r in market_rotation(market.client, as_of_date=DAYS[60], level="industry", weeks=2)["rows"]]
    assert (oil["id"], oil["sector"], oil["industry"], oil["member_count"]) == ("Oil", "Energy", "Oil", 5)
    answer = market_rotation(market.client, as_of_date=DAYS[60], level="stock", weeks=2)
    assert [r["ticker"] for r in answer["rows"]] == list("ABCDEFGHI")
    now, change = market.held("E", 61, "rotation_strength", "rotation_change")
    assert answer["rows"][4] == {
        "id": "10E", "ticker": "E", "name": "E Company", "sector": "Energy", "industry": "Oil", "member_count": None,
        "rs_rating": 95.0, "adv20_dollar": 2e8, "ext21d_atr": 1.0, "above_sma50d": True,
        "total_return": pytest.approx(0.02), "leader_state": "near_ema21d",
        "strength": [None, now], "change": [None, change]}
    assert now > 0


def test_the_reader_has_no_session_before_the_first_stored_one(market) -> None:
    market.load()
    market.fill(61, 61)
    assert market_rotation(market.client, as_of_date=DAYS[59], level="stock") == {
        "as_of": None, "level": "stock", "sessions": [], "rows": []}
