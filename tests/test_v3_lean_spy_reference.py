"""SPY buy-and-hold reference, Case 1, in the real LEAN engine (milestone M1, issue #33).

The acceptance test is docs/architecture/reference/spy-buy-and-hold.md. LEAN reads
SPY bars the same way as the LEAN smoke: the custom image's ClickHouseDataProvider
queries ``daily_metrics`` over ClickHouse HTTP. This test seeds exactly the four
reference bars into a separate database in the disposable test ClickHouse, so the
shared ``sigmarail_test`` data is untouched.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_spy_reference.py``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import requests

from sigmarail_lab.v3.run_package import (
    LEAN_PARAMETER_PATH,
    LEAN_PARAMETER_SHA256,
    build_run_package,
    parse_run_package,
)
from sigmarail_studio_mcp.backtest_runner.project_staging import stage_lean_project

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
    "data_snapshot": f"clickhouse:{DATABASE}.daily_metrics",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


def _clickhouse(ch: dict, sql: str) -> str:
    response = requests.post(
        f"http://127.0.0.1:{ch['http_port']}/",
        params={"user": "default"},
        data=sql.encode("utf-8"),
        timeout=30,
    )
    assert response.ok, f"{response.status_code}: {response.text}\n{sql}"
    return response.text


def _seed_reference_bars(ch: dict) -> None:
    """Create the reference database with only the columns the provider reads."""
    _clickhouse(ch, f"DROP DATABASE IF EXISTS {DATABASE}")
    _clickhouse(ch, f"CREATE DATABASE {DATABASE}")
    _clickhouse(
        ch,
        f"""CREATE TABLE {DATABASE}.daily_metrics (
            ticker String, date Date,
            open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
            close Nullable(Float64), volume Nullable(Float64)
        ) ENGINE = MergeTree ORDER BY (ticker, date)""",
    )
    rows = ", ".join(
        f"('SPY', '{day}', {o:.2f}, {max(o, c):.2f}, {min(o, c):.2f}, {c:.2f}, 1000000)"
        for day, (o, c) in BARS.items()
    )
    _clickhouse(ch, f"INSERT INTO {DATABASE}.daily_metrics VALUES {rows}")
    count = _clickhouse(ch, f"SELECT count() FROM {DATABASE}.daily_metrics").strip()
    assert count == str(len(BARS))


def _seed_reference_screener(ch: dict) -> None:
    """A screener with SPY on every reference session, for the Universe capture."""
    _clickhouse(
        ch,
        f"""CREATE TABLE {DATABASE}.screener_price_tech_daily (
            ticker String, date Date, lastupdated DateTime
        ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
    )
    rows = ", ".join(f"('SPY', '{day}', '2024-12-06 00:00:00')" for day in BARS)
    _clickhouse(ch, f"INSERT INTO {DATABASE}.screener_price_tech_daily VALUES {rows}")


def _stage_project(workspace: Path, package: dict) -> Path:
    staged = stage_lean_project(workspace, job_id="sigmarail-v3-spy", strategy_id="spy-buy-and-hold")
    project = staged.root
    shutil.copyfile(project / "sigmarail_lab" / "v3" / "lean_main.py", project / "main.py")
    config_path = project / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["algorithm-type-name"] = "SigmaRailV3Algorithm"
    config["parameters"] = {}
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (project / "run-package.json").write_text(json.dumps(package, indent=2, sort_keys=True), encoding="utf-8")
    return project


def _session(artifact: dict, day: str) -> dict:
    matches = [s for s in artifact["sessions"] if s["session"] == day]
    assert len(matches) == 1, f"expected one {day} session record, got {matches}"
    return matches[0]


def test_spy_buy_and_hold_case_1_in_lean(sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    _seed_reference_bars(ch)

    strategy = json.loads(SPY_DOCUMENT.read_text(encoding="utf-8"))
    # ADR 0014: the Universe rows for every decision date travel in the run package.
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": "SPY"}] for day in (D0, D1, D2)}}
    package = build_run_package(strategy, {"target": 0.95}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

    workspace = _lean_workspace(tmp_path)
    project = _stage_project(workspace, package)
    command = _lean_command(workspace, project, package_hash, ch)
    artifact, engine_text = _run_lean(command, workspace, tmp_path)
    _assert_case_1(artifact, engine_text, package_hash)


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


def _lean_command(workspace: Path, project: Path, package_hash: str, ch: dict) -> list[str]:
    trading_lab_root, lean_python, image = _lean_paths()
    return [
        str(lean_python),
        str(trading_lab_root / "scripts/lean_backtest_composite.py"),
        str(project),
        "--output", "backtests/sigmarail-v3-spy",
        "--image", image,
        "--no-update",
        "--lean-config", str(_lean_config(workspace, ch)),
        # ADR 0007: parameters carry only the run package identity.
        "--parameter", LEAN_PARAMETER_PATH, "run-package.json",
        "--parameter", LEAN_PARAMETER_SHA256, package_hash,
        "--extra-docker-config", json.dumps({"environment": {"PYTHONPATH": "/LeanCLI"}}),
    ]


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

    expected = {
        D0: (100000.00, 0, 100000.00),
        D1: (4620.00, 190, 100570.00),
        D2: (4620.00, 190, 100380.00),
        D3: (4620.00, 190, 101140.00),
    }
    for day, (cash, quantity, equity) in expected.items():
        session = _session(artifact, day)
        spy = session["positions"]["SPY"]
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert spy["quantity"] == quantity, (day, session)
        assert session["equity"] == pytest.approx(equity, abs=0.005), (day, session)
        assert session["total_fees"] == 0.0
        # Cash + position value reconciles to equity within $0.01, without balancing entries.
        assert spy["close_session"] == day
        assert abs(session["cash"] + spy["quantity"] * spy["close"] - session["equity"]) <= 0.01, (day, session)


def test_spy_buy_and_hold_case_1_through_the_v3_job_path(sigmarail_clickhouse_service, tmp_path):
    """The worker's v3 path: capture from ClickHouse, run package, staged project, two-parameter LEAN."""
    import clickhouse_connect

    from sigmarail_studio_mcp.backtest_runner import v3 as v3_jobs

    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    _seed_reference_bars(ch)
    _seed_reference_screener(ch)
    strategy = json.loads(SPY_DOCUMENT.read_text(encoding="utf-8"))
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
