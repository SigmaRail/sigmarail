"""Start a paper deployment's LEAN engine directly, through the Docker SDK (ADR 0100, amended in #898).

No LEAN CLI, no QuantConnect account, no OAuth, no module download. The container runs the
pinned LEAN fork image's own launcher with ``--config`` at a file the runner writes:

* the stack's engine settings, the ClickHouse providers backtests use
  (``trading_lab/lean_config_template.json``), with the warehouse's connection;
* the live environment block: LEAN's own paper broker and its transaction handler, and no data
  queue handler, since the strategy asks for its own prices (ADR 0150 rule 2, ADR 0156);
* the account's stated cash. LEAN's paper broker has no setting for the account type, which is
  in the run package;
* the algorithm, and the run identity as its ``parameters`` (from the staged project).

The file is mode 600 in the deployment's mode-700 folder under the runner's root, mounted
read-only into that deployment's container alone, written at every start and deleted when the
container stops. Nothing logs it. It holds no broker key.

The data updater's Alpaca key, for prices, is a file of its own beside the config, kept the same
way. The container's environment holds only its path and the price source's name.

Mounts are the ones the LEAN CLI gives a backtest: the project at ``/LeanCLI`` (with
``PYTHONPATH=/LeanCLI``), the output folder at ``/Results``, the data folder at ``/Lean/Data``
and the object store at ``/Storage``, which holds the live state across restarts (ADR 0012).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sigmarail_lab.live.alpaca import Keys

PURPOSE_LABEL = "org.sigmarail.purpose"
DEPLOYMENT_LABEL = "org.sigmarail.deployment"
CONFIG_FILE = "engine-config.json"
CONFIG_IN_CONTAINER = "/Lean/Launcher/config.json"
ENVIRONMENT = "live-paper"
#: Seconds a stop gives the engine before it is killed (ADR 0100 rule 2, amended).
STOP_TIMEOUT = 60

#: LEAN's own paper broker, which needs no account (ADR 0150 rule 2, proven in #1572).
BROKERAGE = "PaperBrokerage"

#: The data key's file, as the data updater's own secret names and writes it
#: (``sigmarail.credentials``), and the price source's name, in the container's environment.
DATA_KEY_FILE = "alpaca-data-key.json"
DATA_KEY_IN_CONTAINER = "/Lean/Launcher/alpaca-data-key.json"
DATA_KEY_ENV = "SIGMARAIL_ALPACA_CREDENTIALS_FILE"
PRICE_SOURCE_ENV = "SIGMARAIL_PAPER_PRICE_SOURCE"

#: LEAN's files on disk alone, not the backtests' provider, which makes LEAN's split and dividend
#: files from the warehouse. LEAN applies what those files list by itself, so a split or dividend
#: would count twice: on paper only the harness applies them (ADR 0150 rules 3 and 8, #1581).
#: Prices come from the session's file and the price source, so nothing else needs the warehouse here.
DATA_PROVIDER = "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider"
#: The engine settings backtests use, without secrets (as the backtest worker copies them).
ENGINE_KEYS = (
    "data-channel-provider", "data-aggregator",
    "factor-file-provider", "map-file-provider", "cache-timeout-seconds", "initialization-timeout",
    "clickhouse-timeout-seconds", "clickhouse-data-mode", "clickhouse-materialize", "clickhouse-trace",
    "clickhouse-history-pad-days",
)
#: The live handlers, as LEAN's own ``live-paper`` environment has them.
LIVE_HANDLERS = {
    "live-mode": True,
    "setup-handler": "QuantConnect.Lean.Engine.Setup.BrokerageSetupHandler",
    "result-handler": "QuantConnect.Lean.Engine.Results.LiveTradingResultHandler",
    "data-feed-handler": "QuantConnect.Lean.Engine.DataFeeds.LiveTradingDataFeed",
    "real-time-handler": "QuantConnect.Lean.Engine.RealTime.LiveTradingRealTimeHandler",
    "history-provider": ["SubscriptionDataReaderHistoryProvider"],
    "transaction-handler": "QuantConnect.Lean.Engine.TransactionHandlers.BacktestingTransactionHandler",
}


def container_name(deployment_id: str) -> str:
    return f"sigmarail-live-{deployment_id[:8]}"


def deployment_tmp(tmp_root: Path, deployment_id: str) -> Path:
    """The deployment's mode-700 folder for its engine config."""
    tmp_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = tmp_root / deployment_id
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o700)
    return path


def wipe_tmp(tmp_root: Path, deployment_id: str) -> None:
    shutil.rmtree(tmp_root / deployment_id, ignore_errors=True)


@dataclass(frozen=True)
class ClickHouse:
    host: str
    port: int
    database: str
    user: str
    password: str

    def __repr__(self) -> str:  # never the password
        return f"ClickHouse({self.user}@{self.host}:{self.port}/{self.database})"

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> ClickHouse:
        """The warehouse as a backtest's LEAN container reaches it: the worker's variable names."""
        host = (environ.get("CLICKHOUSE_DOCKER_HOST") or "").strip()
        if not host:
            try:
                host = socket.gethostbyname("host.docker.internal")
            except OSError:
                host = "host.docker.internal"
        return cls(host=host, port=int(environ.get("CLICKHOUSE_PORT") or 8123),
                   database=(environ.get("CLICKHOUSE_DATABASE") or "sigmarail").strip(),
                   user=(environ.get("CLICKHOUSE_USER") or "").strip(),
                   password=(environ.get("CLICKHOUSE_PASSWORD") or "").strip())


def engine_config(template: Mapping[str, Any], *, cash: Sequence[Mapping[str, Any]],
                  holdings: Sequence[Mapping[str, Any]], clickhouse: ClickHouse, deployment_id: str,
                  parameters: Mapping[str, str], algorithm_type: str) -> dict[str, Any]:
    """The engine's whole config: nothing is merged in later. ``cash`` and ``holdings`` are the
    account LEAN starts with, in LEAN's own shape."""
    config: dict[str, Any] = {k: template[k] for k in ENGINE_KEYS if k in template}
    # In the environment too, where backtests set it.
    live = {**LIVE_HANDLERS, "live-mode-brokerage": BROKERAGE, "data-queue-handler": [],
            "data-provider": DATA_PROVIDER}
    config.update({
        "data-provider": DATA_PROVIDER,
        "environment": ENVIRONMENT,
        "environments": {ENVIRONMENT: live},
        "algorithm-id": f"L-{deployment_id[:8]}",
        "algorithm-language": "Python",
        "algorithm-location": "/LeanCLI/main.py",
        "algorithm-type-name": algorithm_type,
        "parameters": dict(parameters),
        "data-folder": "/Lean/Data",
        "results-destination-folder": "/Results",
        "object-store-root": "/Storage",
        "storage-limit-mb": "9999999",
        "composer-dll-directory": ".",
        "debugging": False,
        "debugging-method": "LocalCmdline",
        "job-user-id": "0",
        "api-access-token": "",
        "clickhouse-host": clickhouse.host,
        "clickhouse-http-port": clickhouse.port,
        "clickhouse-database": clickhouse.database,
        "clickhouse-user": clickhouse.user,
        "clickhouse-password": clickhouse.password,
        # LEAN reads both as JSON text.
        "live-cash-balance": json.dumps(list(cash)),
        "live-holdings": json.dumps(list(holdings)),
    })
    return config


def redact(text: str, secrets: list[str]) -> str:
    """A saved log never holds a key, whatever the engine printed."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def write_config(tmp: Path, config: Mapping[str, Any]) -> Path:
    return _write_private(tmp / CONFIG_FILE, config)


def write_data_key(tmp: Path, keys: Keys) -> Path:
    return _write_private(tmp / DATA_KEY_FILE, {"api_key": keys.key_id, "api_secret": keys.secret_key})


def _write_private(path: Path, document: Mapping[str, Any]) -> Path:
    """Mode 600 from its creation; replaced whole at every start."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    return path


#: Where the engine writes what Studio's monitor reads (#883): alerts and a copy of the
#: sessions index, nothing else. The backend mounts the monitor tree read-only; it never mounts
#: the deployments' folders, beside the engine configs and the data key.
MONITOR_IN_CONTAINER = "/Monitor"


@dataclass(frozen=True)
class EngineLaunch:
    """What the runner asks Docker for. Host paths: the runner talks to the host's Docker."""

    deployment_id: str
    image: str
    config: Path
    project: Path
    output: Path
    storage: Path
    data_folder: Path
    data_key: Path
    price_source: str
    network: str | None = None
    oom_score_adj: int | None = None
    #: The deployment's own folder of the monitor tree (#883), the only one it can write there.
    monitor: Path | None = None

    @property
    def name(self) -> str:
        return container_name(self.deployment_id)

    def run_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "name": self.name,
            "command": ["--config", CONFIG_IN_CONTAINER],  # the image's entrypoint is the launcher
            "labels": {PURPOSE_LABEL: "live", DEPLOYMENT_LABEL: self.deployment_id},
            "environment": {"PYTHONPATH": "/LeanCLI", "DOTNET_NOLOGO": "true", "DOTNET_CLI_TELEMETRY_OPTOUT": "true",
                            DATA_KEY_ENV: DATA_KEY_IN_CONTAINER, PRICE_SOURCE_ENV: self.price_source},
            "volumes": {
                str(self.project): {"bind": "/LeanCLI", "mode": "rw"},  # Python writes __pycache__
                str(self.output): {"bind": "/Results", "mode": "rw"},
                str(self.data_folder): {"bind": "/Lean/Data", "mode": "rw"},
                str(self.storage): {"bind": "/Storage", "mode": "rw"},
                str(self.config): {"bind": CONFIG_IN_CONTAINER, "mode": "ro"},
                str(self.data_key): {"bind": DATA_KEY_IN_CONTAINER, "mode": "ro"},
            },
            "detach": True,
            "auto_remove": False,  # the runner reads its exit and log, then removes it
            "restart_policy": {"Name": "no"},  # the runner supervises it (rule 2)
        }
        if self.monitor is not None:
            kwargs["volumes"][str(self.monitor)] = {"bind": MONITOR_IN_CONTAINER, "mode": "rw"}
        if self.network:
            kwargs["network"] = self.network
        if self.oom_score_adj is not None:
            kwargs["oom_score_adj"] = self.oom_score_adj  # as backtests (#447)
        return kwargs


__all__ = [
    "BROKERAGE",
    "CONFIG_FILE",
    "STOP_TIMEOUT",
    "ClickHouse",
    "EngineLaunch",
    "container_name",
    "deployment_tmp",
    "engine_config",
    "redact",
    "wipe_tmp",
    "write_config",
    "write_data_key",
]
