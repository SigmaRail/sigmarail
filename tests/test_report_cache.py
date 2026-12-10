"""A finished run's report is built once and kept until its inputs change (#882, #860)."""

from __future__ import annotations

import copy
import json
import os

import pytest

from sigmarail.features import backtest_report, report_cache
from sigmarail.features.backtest_report import get_backtest_report, v3_captured_benchmark
from tests.test_backtest_report_v3 import DIVIDEND_SESSIONS, RUN_ID, V3_SESSIONS, _Client, _Rows


class _CountingClient(_Client):
    """The v3 report's synthetic run, answering the cache's fingerprint queries too."""

    def __init__(self, artifacts, **kwargs):
        super().__init__(artifacts, **kwargs)
        self.record_reads = 0
        self.run_row_extra = None
        self.fail_benchmark = False

    def query(self, sql, parameters=None):
        if "cityHash64(artifact_json)" in sql:
            return _Rows(["artifact_type", "hash"], [(t, hash(j)) for t, j in sorted(self.artifacts.items())])
        if "artifact_json" in sql:
            self.record_reads += 1
        if "FROM daily_prices" in sql and self.fail_benchmark:
            raise RuntimeError("ClickHouse unavailable")
        result = super().query(sql, parameters)
        if "FROM strategy_runs" in sql and self.run_row_extra is not None:
            return _Rows(result.column_names + ["extra"], [row + (self.run_row_extra,) for row in result.result_rows])
        return result


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    directory = tmp_path / "reports"
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(directory))
    return directory


def _client(record=V3_SESSIONS):
    return _CountingClient({"v3_sessions": json.dumps(record)})


def test_without_a_cache_directory_every_view_builds(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    client = _client()

    first = get_backtest_report(client, RUN_ID)
    reads = client.record_reads
    assert get_backtest_report(client, RUN_ID) == first
    assert client.record_reads == 2 * reads


def test_a_repeat_view_serves_the_stored_copy_unchanged(cache_dir):
    client = _client()

    built = get_backtest_report(client, RUN_ID)
    reads = client.record_reads
    served = get_backtest_report(client, RUN_ID)

    assert served == built
    assert client.record_reads == reads  # no artifact was read again
    assert len(list(cache_dir.glob("backtest_report-*.json"))) == 1
    assert os.stat(cache_dir).st_mode & 0o077 == 0


def test_a_rewritten_artifact_invalidates_the_copy(cache_dir):
    client = _client()
    before = get_backtest_report(client, RUN_ID)
    client.artifacts["v3_sessions"] = json.dumps(DIVIDEND_SESSIONS)

    after = get_backtest_report(client, RUN_ID)

    assert after != before
    assert after == get_backtest_report(_client(DIVIDEND_SESSIONS), RUN_ID)
    assert float(after["accounting_evidence"]["cash_bridge"]["dividends"]) == pytest.approx(50.0)


def test_an_added_artifact_invalidates_the_copy(cache_dir):
    client = _client()
    get_backtest_report(client, RUN_ID)
    reads = client.record_reads
    client.artifacts["summary"] = json.dumps({"statistics": {"Profit-Loss Ratio": "1.5"}})

    report = get_backtest_report(client, RUN_ID)

    assert client.record_reads > reads
    assert report["metrics"]["average_win_loss_ratio"] == 1.5


def test_a_changed_run_row_invalidates_the_copy(cache_dir):
    client = _client()
    get_backtest_report(client, RUN_ID)
    reads = client.record_reads
    client.run_row_extra = "rewritten"

    get_backtest_report(client, RUN_ID)

    assert client.record_reads > reads


def test_a_code_change_invalidates_every_copy(cache_dir, monkeypatch):
    client = _client()
    get_backtest_report(client, RUN_ID)
    reads = client.record_reads
    monkeypatch.setattr(report_cache, "code_version", lambda: "another build")

    get_backtest_report(client, RUN_ID)

    assert client.record_reads > reads


def test_a_benchmark_read_at_report_time_is_checked_on_every_view(cache_dir, monkeypatch):
    """The run captured no benchmark, so its report reads daily_prices: a changed price, or a
    new day (the report states the day it read), rebuilds it."""
    client = _client()
    built = get_backtest_report(client, RUN_ID)
    assert built["metric_metadata"]["benchmark"]["captured_with_run"] is False
    reads = client.record_reads

    assert get_backtest_report(client, RUN_ID) == built and client.record_reads == reads

    client.benchmark_closes = {**client.benchmark_closes, "2025-06-16": 110.0}
    revised = get_backtest_report(client, RUN_ID)
    assert client.record_reads > reads
    assert revised["metrics"]["benchmark_return"] == pytest.approx(110.0 / 101.0 - 1)

    reads = client.record_reads
    monkeypatch.setattr(report_cache, "_today", lambda: "2099-01-01")
    get_backtest_report(client, RUN_ID)
    assert client.record_reads > reads


def test_a_failed_benchmark_read_is_not_kept(cache_dir):
    client = _client()
    client.fail_benchmark = True

    report = get_backtest_report(client, RUN_ID)

    assert report["metric_metadata"]["benchmark"]["reason"] == "benchmark_read_failed"
    assert list(cache_dir.glob("*.json")) == []
    client.fail_benchmark = False
    assert get_backtest_report(client, RUN_ID)["metric_metadata"]["benchmark"]["status"] == "available"


def test_an_error_is_not_kept(cache_dir, monkeypatch):
    monkeypatch.setattr(backtest_report, "v3_cost_totals", lambda *_: 1 / 0)

    report = get_backtest_report(_client(), RUN_ID)

    assert report["code"] == "query_failed"
    assert list(cache_dir.glob("*.json")) == []


def test_a_directory_others_can_write_is_not_used(tmp_path, monkeypatch):
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o777)
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(directory))

    get_backtest_report(_client(), RUN_ID)

    assert list(directory.iterdir()) == []


def test_a_damaged_copy_is_rebuilt(cache_dir):
    client = _client()
    built = get_backtest_report(client, RUN_ID)
    (path,) = cache_dir.glob("backtest_report-*.json")
    path.write_text("{not json")

    assert get_backtest_report(client, RUN_ID) == built
    assert json.loads(path.read_text())["value"] == built


def test_the_captured_benchmark_is_kept_and_follows_its_record(cache_dir):
    record = copy.deepcopy(DIVIDEND_SESSIONS)
    record["benchmark"] = {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                           "closes": [{"session": s["session"], "close": 100.0 + i}
                                      for i, s in enumerate(record["sessions"])]}
    client = _client(record)

    built = v3_captured_benchmark(client, RUN_ID)
    reads = client.record_reads
    assert v3_captured_benchmark(client, RUN_ID) == built and client.record_reads == reads

    record["benchmark"]["closes"][-1]["close"] = 120.0
    client.artifacts["v3_sessions"] = json.dumps(record)
    assert v3_captured_benchmark(client, RUN_ID)["index"][-1]["close"] == 120.0
