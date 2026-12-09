"""SPY buy-and-hold reference, Case 1, in the real LEAN engine (milestone M1, issue #33).

The acceptance test is docs/architecture/reference/spy-buy-and-hold.md. LEAN reads
SPY bars the same way as the LEAN smoke: the custom image's ClickHouseDataProvider
queries ``daily_prices`` over ClickHouse HTTP and serves raw (``closeunadj``) bars.
This test seeds exactly the four reference bars into a separate database in the
disposable test ClickHouse, so the shared ``sigmarail_test`` data is untouched.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_spy_reference.py``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import clickhouse, run_v3_package, seed_database, session_record, trade_at_the_open

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN reference test",
)

DATABASE = "sigmarail_v3_spy_reference"
SPY_DOCUMENT = Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3" / "spy-buy-and-hold.json"

# Reference prices (raw). D0..D3 are consecutive NYSE sessions.
D0, D1, D2, D3 = "2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05"
BARS = {
    D0: (500.00, 500.00),
    D1: (502.00, 505.00),
    D2: (506.00, 504.00),
    D3: (503.00, 508.00),
}

RUN_SPEC = {
    "start": D0,
    "end": D3,
    "cash": 100000.0,
    "benchmark": "SPY",
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


def _reference_prices() -> list[dict]:
    """The four reference bars. SPY had no split or dividend in the window, so every
    Sharadar basis (``close``, ``closeadj``, ``closeunadj``) equals the traded price."""
    return [
        {"ticker": "SPY", "date": day, "open": o, "high": max(o, c), "low": min(o, c),
         "close": c, "volume": 1000000.0, "closeadj": c, "closeunadj": c}
        for day, (o, c) in BARS.items()
    ]


def _seed_reference_screener(ch: dict) -> None:
    """A screener with SPY on every reference session, for the Universe capture."""
    clickhouse(
        ch,
        f"""CREATE TABLE {DATABASE}.screener_price_tech_daily (
            ticker String, date Date, lastupdated DateTime,
            classification_pit Bool DEFAULT false
        ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
    )
    rows = ", ".join(f"('SPY', '{day}', '2024-12-06 00:00:00')" for day in BARS)
    # The capture counts members without a point-in-time classification (ADR 0047).
    clickhouse(ch, f"INSERT INTO {DATABASE}.screener_price_tech_daily (ticker, date, lastupdated) VALUES {rows}")


def test_spy_buy_and_hold_case_1_in_lean(pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _reference_prices())

    strategy = trade_at_the_open(json.loads(SPY_DOCUMENT.read_text(encoding="utf-8")))
    # ADR 0014: the Universe rows for every decision date travel in the run package.
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": "SPY"}] for day in (D0, D1, D2)}}
    package = build_run_package(strategy, {"target": 0.95}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

    run = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE,
        package=package, package_hash=package_hash, job_id="sigmarail-v3-spy", strategy_id="spy-buy-and-hold",
    )
    _assert_case_1(run.artifact, run.engine_log, package_hash)


def test_spy_buy_and_hold_at_the_close_in_lean(pytestconfig, sigmarail_clickhouse_service, tmp_path):
    """ADR 0096: the example as written, trading at the close. Each decision runs at its
    session's close on that session's bar; the market order at the close fills at D0's close
    in D0's own step (the SigmaRail LEAN image), dated at that close."""
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _reference_prices())

    strategy = json.loads(SPY_DOCUMENT.read_text(encoding="utf-8"))
    assert strategy["schedule"]["decide"] == "at_close"
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": "SPY"}] for day in BARS}}
    package = build_run_package(strategy, {"target": 0.95}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

    run = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE,
        package=package, package_hash=package_hash, job_id="sigmarail-v3-spy-at-close",
        strategy_id="spy-buy-and-hold",
    )
    artifact = run.artifact
    assert artifact["decide"] == "at_close" and artifact["decision_minutes_before_open"] is None
    decisions = {d["session"]: d for d in artifact["decisions"]}
    # No session is skipped: each decides on its own session's bar.
    assert [(day, decisions[day]["skipped"], decisions[day]["data_through"]) for day in BARS] == [
        (day, False, day) for day in BARS]
    assert [i["quantity"] for i in decisions[D0]["intents"]] == [190]
    assert all(decisions[day]["intents"] == [] for day in (D1, D2, D3))

    (order,) = artifact["orders"]
    assert (order["order_type"], order["status"], order["submitted_for"]) == ("moc", "filled", D0)
    assert (order["fill_quantity"], order["fees"]) == (190, 0.0)
    assert order["fill_price"] == pytest.approx(500.00, abs=1e-9)  # D0's close
    fill = [e for e in order["events"] if e["fill_quantity"]]
    assert [(e["time"], e["processed_at"]) for e in fill] == [(f"{D0}T16:00:00", f"{D0}T16:00:00")], fill

    expected = {
        D0: (5000.00, 190, 100000.00),
        D1: (5000.00, 190, 100950.00),
        D2: (5000.00, 190, 100760.00),
        D3: (5000.00, 190, 101520.00),
    }
    for day, (cash, quantity, equity) in expected.items():
        session = session_record(artifact, day)
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert session["equity"] == pytest.approx(equity, abs=0.005), (day, session)
        assert session["positions"]["SPY"]["quantity"] == quantity, (day, session)


def _lean_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "lean-workspace"
    (workspace / "data").mkdir(parents=True)
    (workspace / "lean.json").write_text(
        json.dumps({"organization-id": "00000000000000000000000000000000", "data-folder": "data", "id": "sigmarail-v3-spy"}),
        encoding="utf-8",
    )
    return workspace


def _lean_config(workspace: Path, ch: dict) -> Path:
    lean_config = {
        "data-folder": "data",
        "python-additional-paths": ["/LeanCLI"],
        "clickhouse-host": "host.docker.internal",
        "clickhouse-http-port": ch["http_port"],
        "clickhouse-user": "default",
        "clickhouse-password": "",
        "clickhouse-database": DATABASE,
        "clickhouse-data-mode": "in_memory",
        "clickhouse-backtest-start": RUN_SPEC["start"],
        "clickhouse-backtest-end": RUN_SPEC["end"],
        "clickhouse-history-pad-days": 5,
        "clickhouse-timeout-seconds": 60,
        "clickhouse-trace": True,
    }
    config_path = workspace / "lean-v3.json"
    config_path.write_text(json.dumps(lean_config), encoding="utf-8")
    return config_path


def _lean_paths() -> tuple[Path, Path, str]:
    root = Path(__file__).resolve().parents[1]
    trading_lab_root = Path(os.environ.get("SIGMARAIL_TRADING_LAB_SOURCE", str(root / "trading_lab")))
    lean_python = Path(os.environ.get("SIGMARAIL_LEAN_PYTHON", sys.executable))
    image = os.environ.get("SIGMARAIL_LEAN_IMAGE", "lean-local:latest")
    assert lean_python.is_file(), f"LEAN CLI Python not found: {lean_python}"
    return trading_lab_root, lean_python, image


def _run_lean(command: list[str], workspace: Path, tmp_path: Path) -> tuple[dict, str]:
    run = subprocess.run(
        command, cwd=workspace, env={**os.environ, "PYTHONUNBUFFERED": "1"},
        capture_output=True, text=True, timeout=1200, check=False,
    )
    log = run.stdout + "\n" + run.stderr
    (tmp_path / "lean-backtest.log").write_text(log, encoding="utf-8")
    assert run.returncode == 0, f"LEAN run failed (see {tmp_path / 'lean-backtest.log'}):\n{log[-12000:]}"
    output = workspace / command[command.index("--output") + 1]
    engine_log = output / "log.txt"
    engine_text = engine_log.read_text(encoding="utf-8", errors="replace") if engine_log.is_file() else ""
    artifact_path = output / "sigmarail-v3-sessions.json"
    assert artifact_path.is_file(), f"no session artifact; engine log:\n{engine_text[-12000:]}\n{log[-6000:]}"
    return json.loads(artifact_path.read_text(encoding="utf-8")), engine_text


def _assert_case_1(artifact: dict, engine_text: str, package_hash: str) -> None:
    assert f"SigmaRail v3 run package {package_hash}" in engine_text
    # Bars came from the seeded database through the custom ClickHouse provider.
    assert f"db={DATABASE}" in engine_text, engine_text[-12000:]
    assert "ClickHouseDataProvider.Fetch(): cache MISS live ClickHouse SPY" in engine_text, engine_text[-12000:]
    assert artifact["run_package"]["package"] == package_hash
    assert [s["session"] for s in artifact["sessions"]] == [D0, D1, D2, D3]
    # The benchmark's raw closes are captured with the run, one per session.
    benchmark = artifact["benchmark"]
    assert (benchmark["symbol"], benchmark["price_basis"]) == ("SPY", "raw")
    assert [c["session"] for c in benchmark["closes"]] == [D0, D1, D2, D3]
    closes = {c["session"]: c["close"] for c in benchmark["closes"]}
    # Sessions list held positions only (#188); SPY is held from D1.
    assert all(closes[day] == session_record(artifact, day)["positions"]["SPY"]["close"] for day in (D1, D2, D3))

    # Decisions: D0 has no completed prior session; D1 buys; D2 and D3 hold.
    decisions = {d["session"]: d for d in artifact["decisions"]}
    assert decisions[D0]["skipped"] is True
    assert [i["quantity"] for i in decisions[D1]["intents"]] == [190]
    assert decisions[D1]["intents"][0]["reason"]["target_quantity"] == 190
    # The five-slot runtime decided it: Portfolio rule p1 matched, allocation gave 0.95.
    slots = {r["session"]: r for r in artifact["slot_records"]}
    assert slots[D1]["portfolio"][0]["rules"][0] == {**slots[D1]["portfolio"][0]["rules"][0], "id": "p1", "status": "matched"}
    assert slots[D1]["allocation"]["targets"] == {"SPY": 0.95}
    assert slots[D2]["portfolio"][0]["rules"][0]["status"] == "false"
    assert [e["rules"][0]["id"] for e in slots[D1]["execution"]] == ["e1"]
    assert decisions[D2]["intents"] == [] and decisions[D3]["intents"] == []

    # Exactly one order, filled at D1's open, with zero stated fees.
    orders = artifact["orders"]
    assert len(orders) == 1, orders
    order = orders[0]
    assert order["status"] == "filled", order
    assert order["submitted_for"] == D1
    assert order["fill_quantity"] == 190
    assert order["fill_price"] == pytest.approx(502.00, abs=1e-9)
    assert order["fees"] == 0.0
    # The fill executed at D1's open (ADR 0015); LEAN processed it when the daily bar closed.
    fill = [e for e in order["events"] if e["fill_quantity"]]
    assert [(e["time"], e["processed_at"]) for e in fill] == [(f"{D1}T09:30:00", f"{D1}T16:00:00")], fill

    expected = {
        D0: (100000.00, 0, 100000.00),
        D1: (4620.00, 190, 100570.00),
        D2: (4620.00, 190, 100380.00),
        D3: (4620.00, 190, 101140.00),
    }
    for day, (cash, quantity, equity) in expected.items():
        session = session_record(artifact, day)
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert session["equity"] == pytest.approx(equity, abs=0.005), (day, session)
        assert session["total_fees"] == 0.0
        if quantity == 0:
            # Sessions list held positions only (#188).
            assert "SPY" not in session["positions"], (day, session)
            continue
        spy = session["positions"]["SPY"]
        assert spy["quantity"] == quantity, (day, session)
        # Cash + position value reconciles to equity within $0.01, without balancing entries.
        assert spy["close_session"] == day
        assert abs(session["cash"] + spy["quantity"] * spy["close"] - session["equity"]) <= 0.01, (day, session)


def test_spy_buy_and_hold_case_1_through_the_v3_job_path(sigmarail_clickhouse_service, tmp_path):
    """The worker's v3 path: capture from ClickHouse, run package, staged project, two-parameter LEAN."""
    import clickhouse_connect

    from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs

    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _reference_prices())
    _seed_reference_screener(ch)
    strategy = trade_at_the_open(json.loads(SPY_DOCUMENT.read_text(encoding="utf-8")))
    stated = {k: v for k, v in RUN_SPEC.items() if k != "data_snapshot"}
    client = clickhouse_connect.get_client(host="127.0.0.1", port=ch["http_port"], username="default",
                                           database=DATABASE)
    try:
        package = v3_jobs.build_v3_run_package(strategy, stated, client=client,
                                               source=f"clickhouse:test/{DATABASE}")
    finally:
        client.close()
    # Session D0 has no earlier screener session, so the capture covers D0..D2.
    assert package["capture"]["members"] == {day: [{"ticker": "SPY"}] for day in (D0, D1, D2)}
    assert package["run_spec"]["data_snapshot"] == (
        f"clickhouse:test/{DATABASE};capture={package['hashes']['capture']}")
    package_hash = package["hashes"]["package"]

    workspace = _lean_workspace(tmp_path)
    staged = v3_jobs.stage_v3_project(workspace, job_id="sigmarail-v3-job", ir_id="spy-v3", package=package)
    trading_lab_root, lean_python, image = _lean_paths()
    command = v3_jobs.build_v3_lean_cmd(
        python=str(lean_python), wrapper=trading_lab_root / "scripts/lean_backtest_composite.py",
        project=str(staged.root), output_rel="backtests/sigmarail-v3-job", image=image,
        lean_config=_lean_config(workspace, ch), package_hash=package_hash,
    )
    artifact, engine_text = _run_lean(command, workspace, tmp_path)
    _assert_case_1(artifact, engine_text, package_hash)
