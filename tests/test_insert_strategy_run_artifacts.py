import importlib.util
import json
from pathlib import Path
import sys

import pytest


SCRIPT = Path(__file__).parents[1] / "trading_lab" / "scripts" / "insert_strategy_run.py"
SPEC = importlib.util.spec_from_file_location("insert_strategy_run", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
_sys_path = sys.path[:]
_module_prefixes = ("sigmarail_lab", "sigmarail_spec")
_modules = {
    name: module
    for name, module in sys.modules.items()
    if any(name == prefix or name.startswith(f"{prefix}.") for prefix in _module_prefixes)
}
try:
    SPEC.loader.exec_module(MODULE)
finally:
    # The CLI makes its generated TradingLab tree importable at startup. Keep
    # its import path and module cache from shadowing installed packages in pytest.
    sys.path[:] = _sys_path
    for name in list(sys.modules):
        if any(name == prefix or name.startswith(f"{prefix}.") for prefix in _module_prefixes):
            sys.modules.pop(name, None)
    sys.modules.update(_modules)


def test_oversized_optional_day_snapshots_are_skipped_with_notice(tmp_path, capsys):
    snapshot = tmp_path / "backtest_day_snapshots.json"
    snapshot.write_text('{"snapshots": []}', encoding="utf-8")

    result = MODULE.read_optional_artifact(
        str(snapshot), artifact_type="backtest_day_snapshots", max_bytes=4
    )

    assert result == ""
    assert "Omitting optional backtest_day_snapshots artifact" in capsys.readouterr().err


def test_optional_artifacts_within_limit_are_read(tmp_path):
    snapshot = tmp_path / "backtest_day_snapshots.json"
    snapshot.write_text('{"snapshots": []}', encoding="utf-8")

    assert MODULE.read_optional_artifact(
        str(snapshot), artifact_type="backtest_day_snapshots", max_bytes=100
    ) == '{"snapshots": []}'


def test_a_failed_run_is_recorded_as_artifacts_without_a_run_row(tmp_path, monkeypatch):
    failure = tmp_path / "sigmarail-run-failure.json"
    failure.write_text('{"kind": "sigmarail.run_failure", "status": "failed"}', encoding="utf-8")
    events = tmp_path / "1-order-events.json"
    events.write_text("[]", encoding="utf-8")
    posted = []
    monkeypatch.setattr(MODULE, "post_jsoneachrow", lambda *args: posted.append((args[5], args[6])))

    inserted = MODULE.record_failed_run(
        ("h", "8123", "db", "u", "p"), run_id="r", strategy_id="s", failure_json=str(failure),
        order_events_json=str(events), v3_sessions_json=str(tmp_path / "absent.json"),
    )

    assert inserted == ["algorithm_log", "order_events"]
    assert [table for table, _ in posted] == ["strategy_run_artifacts", "strategy_run_artifacts"]
    assert posted[0][1]["artifact_type"] == "algorithm_log" and posted[0][1]["run_id"] == "r"


def test_a_large_artifact_is_recorded_compressed(tmp_path, monkeypatch):
    """#187: a two-year run's sessions artifact is above the old 15 MB cap; it is stored gzip-compressed."""
    from sigmarail.artifact_codec import INLINE_BYTES, decode, is_compressed

    failure = tmp_path / "sigmarail-run-failure.json"
    failure.write_text('{"kind": "sigmarail.run_failure"}', encoding="utf-8")
    sessions = tmp_path / "sigmarail-v3-sessions.json"
    text = json.dumps({"sessions": [{"session": f"s{i}", "note": "x" * 80} for i in range(INLINE_BYTES // 90 + 1000)]})
    sessions.write_text(text, encoding="utf-8")
    posted = []
    monkeypatch.setattr(MODULE, "post_jsoneachrow", lambda *args: posted.append(args[6]))

    MODULE.record_failed_run(("h", "8123", "db", "u", "p"), run_id="r", strategy_id="s",
                             failure_json=str(failure), v3_sessions_json=str(sessions))

    stored = {row["artifact_type"]: row["artifact_json"] for row in posted}
    assert not is_compressed(stored["algorithm_log"])
    assert is_compressed(stored["v3_sessions"]) and decode(stored["v3_sessions"]) == text


def test_a_backtests_record_file_is_recorded_as_it_is_up_to_its_own_limit(tmp_path, monkeypatch):
    """#1669: it is compressed already, and its limit is not the one for plain JSON."""
    from tests.test_session_record_file import _small, in_parts

    failure = tmp_path / "sigmarail-run-failure.json"
    failure.write_text('{"kind": "sigmarail.run_failure"}', encoding="utf-8")
    sessions = tmp_path / "sigmarail-v3-sessions.json"
    text = in_parts(_small())
    sessions.write_text(text, encoding="utf-8")
    posted = []
    monkeypatch.setattr(MODULE, "post_jsoneachrow", lambda *args: posted.append(args[6]))
    monkeypatch.setattr(MODULE, "SESSION_RECORD_MAX_STORED_BYTES", len(text))
    arguments = {"run_id": "r", "strategy_id": "s", "failure_json": str(failure), "v3_sessions_json": str(sessions)}

    MODULE.record_failed_run(("h", "8123", "db", "u", "p"), **arguments)
    assert {row["artifact_type"]: row["artifact_json"] for row in posted}["v3_sessions"] == text

    monkeypatch.setattr(MODULE, "SESSION_RECORD_MAX_STORED_BYTES", len(text) - 1)
    with pytest.raises(RuntimeError, match="Artifact too large"):
        MODULE.record_failed_run(("h", "8123", "db", "u", "p"), **arguments)


@pytest.mark.integration
def test_a_row_of_a_long_runs_record_is_stored(sigmarail_clickhouse_service):
    """#1669: ClickHouse's parallel parser refuses a row above 10 chunks of 10 MiB, 104,857,600 bytes."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("Use --sigmarail-clickhouse")
    from clickhouse_connect import get_client

    port = str(sigmarail_clickhouse_service["http_port"])
    client = get_client(host="127.0.0.1", port=int(port), username="default", password="")
    client.command("CREATE DATABASE long_record")
    try:
        client.command("CREATE TABLE long_record.record (run_id String, artifact_json String) "
                       "ENGINE = MergeTree ORDER BY run_id")
        MODULE.post_jsoneachrow("127.0.0.1", port, "long_record", "default", "", "record",
                                {"run_id": "r", "artifact_json": "x" * 110_000_000})
        rows = client.query("SELECT run_id, length(artifact_json) FROM long_record.record").result_rows
        assert rows == [("r", 110_000_000)]
    finally:
        client.command("DROP DATABASE long_record")
        client.close()
