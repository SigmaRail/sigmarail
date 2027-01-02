"""A backtest's Universe rows are one file per data date, in the format paper reads (ADR 0159).

``AlgorithmImports`` is stubbed: the harness's own ``Initialize`` and decision run here, not LEAN.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.runtime import CaptureFileError
from sigmarail_lab.v3.session_record_file import RecordFile
from tests.test_v3_capture import FAKE_ROWS
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_session_capture import COSTS, DATES, FAKE_BARS, _Warehouse, market_document, produce
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

TINY = {
    "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"],
    "members": {"2032-03-01": [{"ticker": "B"}, {"ticker": "A"}], "2032-03-02": []},
    "others": {"2032-03-01": {"C": {"ticker": "C"}}},
    "classification": {"2032-03-01": {"rows": 2, "not_pit": 1}, "2032-03-02": {"rows": 0, "not_pit": 0}},
    "query_sql_hash": "sha256:q",
}
FIRST = (b'{"classification":{"2032-03-01":{"not_pit":1,"rows":2}},"fields":["ticker"],'
         b'"kind":"sigmarail.universe_capture","members":{"2032-03-01":[{"ticker":"B"},{"ticker":"A"}]},'
         b'"others":{"2032-03-01":{"C":{"ticker":"C"}}},"query_sql_hash":"sha256:q","version":2}')
SECOND = (b'{"classification":{"2032-03-02":{"not_pit":0,"rows":0}},"fields":["ticker"],'
          b'"kind":"sigmarail.universe_capture","members":{"2032-03-02":[]},'
          b'"others":{},"query_sql_hash":"sha256:q","version":2}')


def _sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _capture():
    from sigmarail.v3_capture import build_capture

    return build_capture(market_document(), {}, start="2032-03-02", end="2032-03-04",
                         client=_Warehouse(FAKE_ROWS), cost_fields=COSTS)


# ----- what is written -----------------------------------------------------------------------------


def test_each_date_is_a_canonical_file_and_the_index_has_its_hash(tmp_path):
    from sigmarail.v3_session_capture import index_hash, without_dates, write_run_files

    returned = write_run_files(tmp_path, TINY)

    assert sorted(p.name for p in (tmp_path / "capture").iterdir()) == [
        "2032-03-01.json", "2032-03-02.json", "index.jsonl"]
    assert (tmp_path / "capture/2032-03-01.json").read_bytes() == FIRST
    assert (tmp_path / "capture/2032-03-02.json").read_bytes() == SECOND
    index = (f'{{"date":"2032-03-01","sha256":"{_sha(FIRST)}"}}\n'
             f'{{"date":"2032-03-02","sha256":"{_sha(SECOND)}"}}\n').encode()
    assert (tmp_path / "capture/index.jsonl").read_bytes() == index
    assert returned == index_hash(tmp_path) == _sha(index)
    assert without_dates(TINY) == {
        "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"], "members": {}, "others": {},
        "classification": {}, "query_sql_hash": "sha256:q"}


def test_a_backtests_file_has_papers_values_for_the_stocks_the_universe_lists(tmp_path):
    """What is paper's only: the load's time and the stocks it follows off the list (rule 8 has those)."""
    from sigmarail.v3_session_capture import write_run_files

    for day in DATES:
        produce(tmp_path / "paper", _Warehouse(FAKE_ROWS), day)
    write_run_files(tmp_path, _capture())

    paper = json.loads((tmp_path / "paper/capture/2032-03-03.json").read_bytes())
    backtest = json.loads((tmp_path / "capture/2032-03-03.json").read_bytes())
    assert backtest["members"]["2032-03-03"][1] == {"ticker": "D", "closeunadj": 40.0, "adv20_dollar": 40e6}
    assert set(paper) - set(backtest) == {"loaded"} and set(backtest) - set(paper) == {"next_splits"}
    assert backtest["bars"] == {"2032-03-03": {
        "A": {"open": 11.0, "high": 12.5, "low": 11.0, "closeunadj": 12.0, "volume": 8e6},
        "D": {"open": 39.0, "high": 41.0, "low": 38.0, "closeunadj": 40.0, "volume": 1e6}}}
    for name in ("bars", "cost_rows"):
        assert backtest[name]["2032-03-03"] == {t: paper[name]["2032-03-03"][t] for t in ("A", "D")}
    assert backtest["others"] == {}
    by_ticker = ("bars", "cost_rows", "others")
    assert {n: v for n, v in backtest.items() if n not in (*by_ticker, "next_splits")} == {
        n: v for n, v in paper.items() if n not in (*by_ticker, "loaded")}


# ----- what the algorithm reads --------------------------------------------------------------------


class _Symbol(str):
    """LEAN's symbol of a ticker."""

    @property
    def Value(self):
        return self.removeprefix("sym-")


class _Securities(dict):
    """LEAN's: an addition never replaces a security that is there."""

    def Add(self, symbol, security):
        self.setdefault(symbol, security)


def _started(harness, monkeypatch, project, capture, staged=None):  # noqa: F811
    """The algorithm after its own ``Initialize``, ready to decide 03-02 to 03-04 before the open."""
    monkeypatch.setattr(harness, "_PROJECT_ROOT", project)
    for name in ("AccountType", "Resolution", "DataNormalizationMode", "_security_initializer_for",
                 "_brokerage_name", "_enable_close_fills", "_decision_time_rule"):
        monkeypatch.setattr(harness, name, MagicMock(), raising=False)
    monkeypatch.setattr(harness, "_trading_sessions", lambda *args: 3)
    document = market_document()
    document["schedule"] = {"decide": "before_open", "minutes": 30}
    document["execution"]["rules"][0]["then"][0]["session"] = "open"
    package = SimpleNamespace(
        strategy=document, params={"target": 0.5, "min_adv": 20e6}, package_hash="sha256:p", hashes={}, capture=capture,
        run_spec=MagicMock(is_paper=False, cash=100_000, benchmark="SPY", start=date(2032, 3, 2),
                           end=date(2032, 3, 4)))
    monkeypatch.setattr(harness, "load_run_package", lambda *args, **kwargs: package)
    monkeypatch.setattr(harness, "resolve_package_path", lambda *args: "x")
    algorithm = harness.SigmaRailV3Algorithm()
    for name in ("SetStartDate", "SetEndDate", "SetCash", "SetTimeZone", "SetBrokerageModel",
                 "SetSecurityInitializer", "SetBenchmark", "Schedule", "DateRules", "TimeRules",
                 "Settings", "_restore_splits", "_place"):
        setattr(algorithm, name, MagicMock())
    algorithm.GetParameter = {"sigmarail-capture-index-sha256": staged}.get
    algorithm.logged, algorithm.subscribed = [], []
    algorithm.Log = algorithm.Debug = algorithm.logged.append
    algorithm.AddEquity = lambda ticker, resolution, **options: (
        algorithm.subscribed.append(ticker) or MagicMock(Symbol=_Symbol(f"sym-{ticker}")))
    monkeypatch.setattr(harness, "TradeBar", lambda *values: values, raising=False)
    hours = SimpleNamespace(GetPreviousTradingDay=lambda at: at - timedelta(days=1),
                            GetNextMarketClose=lambda at, extended: datetime(at.year, at.month, at.day, 16),
                            GetNextMarketOpen=lambda at, extended: datetime(at.year, at.month, at.day, 9, 30))
    security = SimpleNamespace(Exchange=SimpleNamespace(Hours=hours), Price=10.0,
                               SetMarginInterestRateModel=lambda model: None, SetMarketPrice=lambda bar: None,
                               Holdings=MagicMock(TotalFees=0, TotalSaleVolume=0))
    algorithm.Securities = _Securities({_Symbol(f"sym-{t}"): security for t in ("A", "B", "C", "D", "SPY")})
    holding = SimpleNamespace(Quantity=0, AveragePrice=0.0, HoldingsValue=0.0)
    algorithm.Portfolio = type("P", (), {"Cash": 100_000.0, "TotalPortfolioValue": 100_000.0, "TotalFees": 0.0,
                                         "__getitem__": lambda self, symbol: holding})()
    algorithm.Initialize()
    algorithm._pending_splits = {}
    return algorithm


#: The splits of ``FAKE_ACTIONS`` that take effect the session after each date.
NEXT_SPLITS = {"2032-03-01": {"B": 2.0}, "2032-03-02": {"C": 2.0}, "2032-03-03": {}}


def _decided(algorithm):
    """Decide the three sessions; return each one's rows as the rules read them, and its orders."""
    read = []
    decide = algorithm._runtime.decide

    def reading(context):
        capture, day = algorithm._runtime.capture, context.data_through
        intents = decide(context)
        read.append({
            "date": day.isoformat(), "members": [dict(r) for r in capture.rows(day)],
            "bars": {r["ticker"]: capture.bar(day, r["ticker"]) for r in capture.rows(day)},
            "costs": {r["ticker"]: capture.cost_row(day.isoformat(), r["ticker"]) for r in capture.rows(day)},
            "market": capture.market_row(day),
            "held in memory": len(capture.members),
            "orders": [(i.symbol, i.quantity, i.order_type) for i in intents]})
        return []

    algorithm._decide = reading
    for day in DATES:
        data_date = date.fromisoformat(day)
        # LEAN gives each stock it has subscribed the day's bar and the splits before the next open.
        algorithm._pending_splits = {t: ratio for t, ratio in NEXT_SPLITS[day].items() if t in algorithm._symbols}
        algorithm._last_bars = {
            t: Bar(data_date, *(row[3] if v is None else v for v in row[:4]), row[4])
            for t, row in FAKE_BARS[day].items() if t in algorithm._symbols}
        algorithm._benchmark["closes"] = [{"session": day, "close": 500.0}]
        algorithm.Time = datetime(2032, 3, data_date.day + 1, 9, 0)
        algorithm._decide_session()
    return read


def _recorded(algorithm):
    """Every slot record and decision of the run: those already in its file, and the last, still in memory."""
    algorithm._record_file.finish({}, {"slot_records": algorithm._runtime.records,
                                       "decisions": algorithm._decisions})
    whole = RecordFile.of_text(algorithm._record_file._path.read_text()).whole()
    return whole["slot_records"], whole["decisions"]


def test_the_rules_get_the_same_rows_from_the_files_as_from_the_package(harness, tmp_path, monkeypatch):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files

    capture = _capture()
    staged = write_run_files(tmp_path, capture)
    (tmp_path / "none").mkdir()  # the run writes its record there as it goes
    in_package = {name: dict(value) if hasattr(value, "keys") else value for name, value in capture.items()}
    before = _started(harness, monkeypatch, tmp_path / "none", in_package)
    after = _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)

    old, new = _decided(before), _decided(after)

    assert [r.pop("held in memory") for r in old] == [3, 3, 3]
    assert [r.pop("held in memory") for r in new] == [1, 1, 1]
    assert new == old
    assert new[1]["members"] == [{"ticker": "A", "closeunadj": 11.0, "adv20_dollar": 100e6},
                                 {"ticker": "C", "closeunadj": 31.0, "adv20_dollar": 60e6}]
    assert new[1]["bars"] == {"A": Bar(date(2032, 3, 2), 10.0, 11.5, 10.0, 11.0, 9e6),
                              "C": Bar(date(2032, 3, 2), 30.0, 32.0, 29.5, 31.0, 2e6)}
    assert new[1]["costs"]["C"] == {"adv20_dollar": 60e6, "closeunadj": 31.0}
    (slots_before, decisions_before), (slots_after, decisions_after) = _recorded(before), _recorded(after)
    assert slots_after == slots_before and len(slots_after) == 3
    assert before.subscribed == ["A", "B", "C", "D", "SPY"]  # a package made before the files
    assert after.subscribed == ["SPY"]  # the others when they are ordered: test_v3_followed.py
    assert after._classification == before._classification == {"rows": 6, "not_pit": 1}
    assert after._runtime._data_dates == before._runtime._data_dates == DATES
    assert not [line for line in after.logged if "the capture has" in line]  # 3 data dates for 3 sessions
    # Each decision also names its file's hash, as a paper session's does.
    hashes = [json.loads(line)["sha256"] for line in (tmp_path / "capture/index.jsonl").read_text().splitlines()]
    assert [d.pop("capture_sha256") for d in decisions_after] == hashes
    assert decisions_after == decisions_before


@pytest.mark.parametrize("break_it, error", [
    (lambda folder: (folder / "2032-03-02.json").write_bytes(b"{}"), CaptureFileError),
    (lambda folder: (folder / "2032-03-02.json").unlink(), FileNotFoundError),
    (lambda folder: (folder / "index.jsonl").unlink(), FileNotFoundError),
    (lambda folder: (folder / "index.jsonl").write_text((folder / "index.jsonl").read_text() * 2), CaptureFileError),
    # The lost line is the last date's: every file still in the index is good.
    (lambda folder: (folder / "index.jsonl").write_text(
        "".join((folder / "index.jsonl").read_text().splitlines(keepends=True)[:-1])), CaptureFileError),
])
def test_a_damaged_or_missing_file_stops_the_run_before_it_starts(harness, tmp_path, monkeypatch, break_it, error):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files

    capture = _capture()
    staged = write_run_files(tmp_path, capture)
    break_it(tmp_path / "capture")

    with pytest.raises(error):
        _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)


def test_a_file_changed_during_the_run_stops_it(harness, tmp_path, monkeypatch):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files

    capture = _capture()
    staged = write_run_files(tmp_path, capture)
    algorithm = _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)
    (tmp_path / "capture/2032-03-02.json").write_bytes(b"{}")

    with pytest.raises(CaptureFileError, match="2032-03-02"):
        _decided(algorithm)
    assert [d["session"] for d in algorithm._decisions] == ["2032-03-02"]


def test_a_session_whose_data_date_has_no_file_is_recorded_as_not_captured(harness, tmp_path, monkeypatch):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files

    capture = _capture()
    capture["members"] = {d: capture["members"][d] for d in ("2032-03-01", "2032-03-03")}
    staged = write_run_files(tmp_path, capture)
    algorithm = _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)
    algorithm._last_bars = {"A": Bar(date(2032, 3, 2), 10.0, 10.0, 10.0, 10.0, 1e6)}
    algorithm.Time = datetime(2032, 3, 3, 9, 0)

    algorithm._decide_session()

    assert algorithm._runtime.records[-1]["skipped"] == "no captured universe for 2032-03-02"
    assert "capture_sha256" not in algorithm._decisions[-1]


def test_a_run_given_no_index_hash_is_refused(harness, tmp_path, monkeypatch):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files

    capture = _capture()
    write_run_files(tmp_path, capture)

    with pytest.raises(CaptureFileError, match="the run was staged with no hash"):
        _started(harness, monkeypatch, tmp_path, without_dates(capture))


# ----- the hash a finished run records -------------------------------------------------------------


def test_the_hash_is_added_to_the_record_the_harness_writes(harness, tmp_path, monkeypatch):  # noqa: F811
    from sigmarail.v3_session_capture import without_dates, write_run_files
    from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs

    capture = _capture()
    staged = write_run_files(tmp_path, capture)
    algorithm = _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)
    algorithm._package.run_spec = SimpleNamespace(to_dict=lambda: {"benchmark": "SPY"})
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else type(tmp_path)(p))
    algorithm._write_sessions_artifact()
    (path,) = tmp_path.rglob(v3_jobs.SESSIONS_ARTIFACT)
    written = RecordFile.of_text(path.read_text()).whole()

    v3_jobs.record_capture_hash(tmp_path, path, staged)

    index = (tmp_path / "capture/index.jsonl").read_bytes()
    assert RecordFile.of_text(path.read_text()).whole() == {**written, "capture_index_sha256": _sha(index)}
    assert written["universe_classification"] == {"rows": 6, "not_pit": 1}


def test_a_record_cut_short_gets_no_hash(tmp_path):
    from sigmarail.v3_session_capture import write_run_files
    from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs

    staged = write_run_files(tmp_path, TINY)
    record = tmp_path / "sessions.json"
    record.write_text('{"decisions":[')

    with pytest.raises(v3_jobs.V3JobError, match="sessions.json does not end as a JSON object"):
        v3_jobs.record_capture_hash(tmp_path, record, staged)
    assert record.read_text() == '{"decisions":['


def test_a_backtest_starts_with_the_benchmarks_prices_and_no_other(harness, tmp_path, monkeypatch):  # noqa: F811
    """The stocks are loaded as they are ordered (#1669)."""
    from sigmarail.v3_session_capture import without_dates, write_run_files

    queries, seen = [], []
    provider = SimpleNamespace(PreHydrate=lambda tickers: queries.append(tickers) or len(tickers))
    monkeypatch.setattr(harness, "lean_provider", lambda: provider)
    monkeypatch.setattr(harness, "check_actions_loaded", lambda provider: seen.append(list(queries)))
    capture = _capture()
    staged = write_run_files(tmp_path, capture)

    algorithm = _started(harness, monkeypatch, tmp_path, without_dates(capture), staged)

    assert queries == [["SPY"]]
    assert algorithm.subscribed == ["SPY"]
    assert seen == [[["SPY"]]]  # the splits and dividends are checked after the loading
