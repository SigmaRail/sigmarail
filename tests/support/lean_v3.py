"""Helpers for v3 harness tests that run the real custom LEAN image.

Each test seeds its own database in the disposable test ClickHouse with only the
Sharadar tables the custom image reads, so the shared ``sigmarail_test`` data is
untouched:

- ``daily_prices`` (SEP/SFP): split-adjusted ``open``/``high``/``low``/``close``/``volume``
  plus ``closeadj`` and ``closeunadj``. The provider gives LEAN raw bars from these.
- ``actions``: splits and cash dividends, from which the provider builds LEAN factor files.
- ``tickers``: price date range and delisting flag, from which ``ClickHouseMapFileProvider``
  builds LEAN map files.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import requests

from sigmarail_lab.v3.run_package import LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256, write_run_package
from sigmarail_lab.v3.session_record_file import RecordFile
from sigmarail_studio_mcp.backtest_runner.project_staging import stage_lean_project

#: LEAN's market hours and symbol files, the same committed copies the backtest worker uses (#1541).
LEAN_DATA = Path(__file__).resolve().parents[2] / "deploy" / "lean" / "data"

#: Column order of the seeded ``daily_prices`` rows (Sharadar SEP/SFP field names).
PRICE_COLUMNS = ("ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj")


def trade_at_the_open(doc: dict[str, Any]) -> dict[str, Any]:
    """The document under schedule.decide before_open, its market orders at the close moved to
    the open: the examples trade at the close (ADR 0096), and these LEAN cases were written for
    the decision before the open (ADR 0015)."""
    doc["schedule"] = {"decide": "before_open", "minutes": 30}
    for rule in doc["execution"]["rules"]:
        for action in rule["then"]:
            if action.get("type") == "order" and action.get("session") == "close":
                action["session"] = "open"
    return doc


def clickhouse(ch: Mapping[str, Any], sql: str) -> str:
    response = requests.post(
        f"http://127.0.0.1:{ch['http_port']}/",
        params={"user": "default"},
        data=sql.encode("utf-8"),
        timeout=30,
    )
    assert response.ok, f"{response.status_code}: {response.text}\n{sql}"
    return response.text


def _literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(float(value)) if isinstance(value, float) else str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def seed_database(
    ch: Mapping[str, Any],
    database: str,
    prices: Iterable[Mapping[str, Any]],
    actions: Iterable[Mapping[str, Any]] = (),
    tickers: Iterable[Mapping[str, Any]] = (),
) -> None:
    """(Re)create ``database`` with the provider's tables and insert the given rows."""
    clickhouse(ch, f"DROP DATABASE IF EXISTS {database}")
    clickhouse(ch, f"CREATE DATABASE {database}")
    # Engines match the warehouse: the provider reads daily_prices and tickers with FINAL.
    clickhouse(
        ch,
        f"""CREATE TABLE {database}.daily_prices (
            ticker String, date Date, lastupdated DateTime DEFAULT now(), source_table LowCardinality(String) DEFAULT 'SEP',
            open Nullable(Float64), high Nullable(Float64), low Nullable(Float64), close Nullable(Float64),
            volume Nullable(Float64), closeadj Nullable(Float64), closeunadj Nullable(Float64)
        ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
    )
    clickhouse(
        ch,
        f"""CREATE TABLE {database}.actions (
            date Date, action LowCardinality(String), ticker LowCardinality(String), name String,
            value Nullable(Float64), contraticker String, contraname String, lastupdated DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (date, ticker, action, contraticker, contraname, name)""",
    )
    clickhouse(
        ch,
        f"""CREATE TABLE {database}.tickers (
            `table` String, permaticker String, ticker LowCardinality(String), isdelisted String,
            firstpricedate String, lastpricedate String, lastupdated DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (`table`, permaticker)""",
    )
    price_rows = list(prices)
    values = ", ".join("(" + ", ".join(_literal(r[c]) for c in PRICE_COLUMNS) + ")" for r in price_rows)
    clickhouse(ch, f"INSERT INTO {database}.daily_prices ({', '.join(PRICE_COLUMNS)}) VALUES {values}")
    count = clickhouse(ch, f"SELECT count() FROM {database}.daily_prices").strip()
    assert count == str(len(price_rows))

    action_rows = list(actions)
    if action_rows:
        columns = ("date", "action", "ticker", "name", "value", "contraticker", "contraname")
        values = ", ".join("(" + ", ".join(_literal(r.get(c, "")) for c in columns) + ")" for r in action_rows)
        clickhouse(ch, f"INSERT INTO {database}.actions ({', '.join(columns)}) VALUES {values}")
    ticker_rows = list(tickers)
    if ticker_rows:
        columns = ("table", "permaticker", "ticker", "isdelisted", "firstpricedate", "lastpricedate")
        values = ", ".join("(" + ", ".join(_literal(r[c]) for c in columns) + ")" for r in ticker_rows)
        quoted = ", ".join(f"`{c}`" for c in columns)
        clickhouse(ch, f"INSERT INTO {database}.tickers ({quoted}) VALUES {values}")


@dataclass(frozen=True)
class LeanRun:
    artifact: dict[str, Any]
    engine_log: str
    cli_log: str


def lean_workspace(tmp_path: Path, job_id: str) -> Path:
    """A new LEAN workspace whose data folder holds the committed market hours and symbol files."""
    workspace = tmp_path / "lean-workspace"
    shutil.copytree(LEAN_DATA, workspace / "data", ignore=shutil.ignore_patterns("README.md"))
    (workspace / "lean.json").write_text(
        json.dumps({"organization-id": "00000000000000000000000000000000", "data-folder": "data", "id": job_id}),
        encoding="utf-8",
    )
    return workspace


def lean_environment(home: Path) -> dict[str, str]:
    """This process's environment for the LEAN CLI, with ``home`` as its home folder.

    LEAN CLI 1.0.229 reads ``~/.lean/config`` and skips its daily download of the market hours
    and symbol files when ``database-update-frequency`` is not a time, as the backtest worker's
    entrypoint sets it. It also fetches its announcements (from GitHub) and its newest version once
    a day; the times in ``~/.lean/cache`` say both were just done. Docker keeps the real home's
    settings, so its login and context still apply.
    """
    settings = home / ".lean"
    settings.mkdir(parents=True)
    (settings / "config").write_text(json.dumps({"database-update-frequency": "_"}), encoding="utf-8")
    now = time.time()
    (settings / "cache").write_text(
        json.dumps({"last-update-check-announcements": now, "last-update-check-cli": now}), encoding="utf-8")
    return {
        "DOCKER_CONFIG": str(Path.home() / ".docker"),
        **os.environ,
        "HOME": str(home),
        "PYTHONUNBUFFERED": "1",
    }


def assert_no_download(workspace: Path, log: str) -> None:
    """The LEAN CLI did not download the market hours and symbol files.

    It prints the address only when a download fails. Before each download it writes the time
    into its LEAN config file, which shows a download that worked.
    """
    assert "raw.githubusercontent.com" not in log, log[-12000:]
    stamped = [path.name for path in sorted(workspace.glob("*.json"))
               if "file-database-last-update" in json.loads(path.read_text(encoding="utf-8"))]
    assert stamped == [], f"the LEAN CLI downloaded its market hours and symbol files: {stamped}"


def run_lean(command: list[str], workspace: Path, tmp_path: Path) -> LeanRun:
    """Run a LEAN CLI command in ``workspace`` without downloads and read the session artifact."""
    run = subprocess.run(
        command, cwd=workspace, env=lean_environment(tmp_path / "home"),
        capture_output=True, text=True, timeout=1200, check=False,
    )
    log = run.stdout + "\n" + run.stderr
    (tmp_path / "lean-backtest.log").write_text(log, encoding="utf-8")
    assert run.returncode == 0, f"LEAN run failed (see {tmp_path / 'lean-backtest.log'}):\n{log[-12000:]}"
    assert_no_download(workspace, log)
    output = workspace / command[command.index("--output") + 1]
    engine_log = output / "log.txt"
    engine_text = engine_log.read_text(encoding="utf-8", errors="replace") if engine_log.is_file() else ""
    artifact_path = output / "sigmarail-v3-sessions.json"
    assert artifact_path.is_file(), f"no session artifact; engine log:\n{engine_text[-12000:]}\n{log[-6000:]}"
    return LeanRun(RecordFile.of_text(artifact_path.read_text(encoding="utf-8")).whole(), engine_text, log)


def run_v3_package(
    *,
    pytestconfig,
    ch: Mapping[str, Any],
    tmp_path: Path,
    database: str,
    package: dict[str, Any],
    package_hash: str,
    job_id: str,
    strategy_id: str,
    history_pad_days: int = 5,
) -> LeanRun:
    """Stage the v3 harness with ``package`` and run it in the custom LEAN image."""
    root = Path(pytestconfig.rootpath)
    trading_lab_root = Path(os.environ.get("SIGMARAIL_TRADING_LAB_SOURCE", str(root / "trading_lab")))
    lean_python = Path(os.environ.get("SIGMARAIL_LEAN_PYTHON", sys.executable))
    image = os.environ.get("SIGMARAIL_LEAN_IMAGE", "lean-local:latest")
    assert lean_python.is_file(), f"LEAN CLI Python not found: {lean_python}"

    workspace = lean_workspace(tmp_path, job_id)
    staged = stage_lean_project(workspace, job_id=job_id, strategy_id=strategy_id)
    project = staged.root
    project_config_path = project / "config.json"
    project_config = json.loads(project_config_path.read_text(encoding="utf-8"))
    project_config["algorithm-type-name"] = "SigmaRailV3Algorithm"
    project_config["parameters"] = {}
    project_config_path.write_text(json.dumps(project_config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_run_package(project / "run-package.json", package)

    run_spec = package["run_spec"]
    lean_config = {
        "data-folder": "data",
        "python-additional-paths": ["/LeanCLI"],
        "clickhouse-host": "host.docker.internal",
        "clickhouse-http-port": ch["http_port"],
        "clickhouse-user": "default",
        "clickhouse-password": "",
        "clickhouse-database": database,
        "clickhouse-data-mode": "in_memory",
        "clickhouse-backtest-start": run_spec["start"],
        "clickhouse-backtest-end": run_spec["end"],
        "clickhouse-history-pad-days": history_pad_days,
        "clickhouse-timeout-seconds": 60,
        "clickhouse-trace": True,
    }
    config_path = workspace / "lean-v3.json"
    config_path.write_text(json.dumps(lean_config), encoding="utf-8")
    output = workspace / "backtests" / job_id
    command = [
        str(lean_python),
        str(trading_lab_root / "scripts/lean_backtest_composite.py"),
        str(project),
        "--output", str(output),
        "--image", image,
        "--no-update",
        "--lean-config", str(config_path),
        # ADR 0007: parameters carry only the run package identity.
        "--parameter", LEAN_PARAMETER_PATH, "run-package.json",
        "--parameter", LEAN_PARAMETER_SHA256, package_hash,
        "--extra-docker-config", json.dumps({"environment": {"PYTHONPATH": "/LeanCLI"}}),
    ]
    return run_lean(command, workspace, tmp_path)


def session_record(artifact: Mapping[str, Any], day: str) -> dict[str, Any]:
    matches = [s for s in artifact["sessions"] if s["session"] == day]
    assert len(matches) == 1, f"expected one {day} session record, got {matches}"
    return matches[0]
