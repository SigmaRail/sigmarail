import importlib.util
import json
from pathlib import Path
import sys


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
