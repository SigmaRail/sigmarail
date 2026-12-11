"""Start a paper deployment's LEAN engine directly, through the Docker SDK (ADR 0100, amended in #898).

No LEAN CLI, no QuantConnect account, no OAuth, no module download. The container runs the
pinned LEAN fork image's own launcher with ``--config`` at a file the runner writes:

* the stack's engine settings, the ClickHouse providers backtests use
  (``trading_lab/lean_config_template.json``), with the warehouse's connection;
* the live environment block: the brokerage, the transaction handler and the data queue handler;
* the paper account's key, secret and paper setting, under the names the brokerage reads;
* the algorithm, and the run identity as its ``parameters`` (from the staged project).

The file is mode 600 in the deployment's mode-700 folder under the runner's root, mounted
read-only into that deployment's container alone, written at every start and deleted when the
container stops. Nothing logs it.

Mounts are the ones the LEAN CLI gives a backtest: the project at ``/LeanCLI`` (with
``PYTHONPATH=/LeanCLI``), the output folder at ``/Results``, the data folder at ``/Lean/Data``
and the object store at ``/Storage``, which holds the live state across restarts (ADR 0012).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PURPOSE_LABEL = "org.sigmarail.purpose"
DEPLOYMENT_LABEL = "org.sigmarail.deployment"
CONFIG_FILE = "engine-config.json"
CONFIG_IN_CONTAINER = "/Lean/Launcher/config.json"
ENVIRONMENT = "live-paper"
#: Seconds a stop gives the engine before it is killed (ADR 0100 rule 2, amended).
STOP_TIMEOUT = 60

#: The brokerage's names, as SigmaRail/Lean.Brokerages.Alpaca reads them: its factory takes the
#: key, secret and paper setting from these config keys, and LEAN finds the brokerage and data
#: queue handler by the class name. The LEAN fork's image check starts the image with this
#: config against a stand-in for Alpaca (sigmarail-brokerages/probe, #914).
BROKERAGE = "AlpacaBrokerage"
DATA_QUEUE_HANDLER = "AlpacaBrokerage"
KEY_NAMES = {"key_id": "alpaca-api-key", "secret_key": "alpaca-api-secret"}
PAPER_SETTING = "alpaca-paper-trading"

#: The engine settings backtests use, without secrets (as the backtest worker copies them).
ENGINE_KEYS = (
    "data-provider", "composite-data-providers", "data-channel-provider", "data-aggregator",
    "factor-file-provider", "map-file-provider", "cache-timeout-seconds", "initialization-timeout",
    "clickhouse-timeout-seconds", "clickhouse-data-mode", "clickhouse-materialize", "clickhouse-trace",
    "clickhouse-history-pad-days",
)
#: The live handlers, as the LEAN CLI's live environment has them.
LIVE_HANDLERS = {
    "live-mode": True,
    "setup-handler": "QuantConnect.Lean.Engine.Setup.BrokerageSetupHandler",
    "result-handler": "QuantConnect.Lean.Engine.Results.LiveTradingResultHandler",
    "data-feed-handler": "QuantConnect.Lean.Engine.DataFeeds.LiveTradingDataFeed",
    "real-time-handler": "QuantConnect.Lean.Engine.RealTime.LiveTradingRealTimeHandler",
    "history-provider": ["SubscriptionDataReaderHistoryProvider"],
    "transaction-handler": "QuantConnect.Lean.Engine.TransactionHandlers.BrokerageTransactionHandler",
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


def engine_config(template: Mapping[str, Any], *, keys: Any, clickhouse: ClickHouse, deployment_id: str,
                  parameters: Mapping[str, str], algorithm_type: str) -> dict[str, Any]:
    """The engine's whole config: nothing is merged in later."""
    config: dict[str, Any] = {k: template[k] for k in ENGINE_KEYS if k in template}
    live = {**LIVE_HANDLERS, "live-mode-brokerage": BROKERAGE, "data-queue-handler": [DATA_QUEUE_HANDLER]}
    for key in ("data-provider", "composite-data-providers"):
        if key in config:
            live[key] = config[key]  # the active environment's providers, as backtests set them
    config.update({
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
        KEY_NAMES["key_id"]: keys.key_id,
        KEY_NAMES["secret_key"]: keys.secret_key,
        PAPER_SETTING: True,  # paper only (ADR 0099); the first cut has no live account
    })
    return config


def redact(text: str, secrets: list[str]) -> str:
    """A saved log never holds a key, whatever the engine printed."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def write_config(tmp: Path, config: Mapping[str, Any]) -> Path:
    """Mode 600 from its creation; replaced whole at every start."""
    path = tmp / CONFIG_FILE
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    return path


#: Where the engine writes what Studio's monitor reads (#883): alerts and a copy of the
#: sessions index, nothing else. The backend mounts the monitor tree read-only; it never mounts
#: the deployments' folders, beside the engine configs that hold the keys.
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
            "environment": {"PYTHONPATH": "/LeanCLI", "DOTNET_NOLOGO": "true", "DOTNET_CLI_TELEMETRY_OPTOUT": "true"},
            "volumes": {
                str(self.project): {"bind": "/LeanCLI", "mode": "rw"},  # Python writes __pycache__
                str(self.output): {"bind": "/Results", "mode": "rw"},
                str(self.data_folder): {"bind": "/Lean/Data", "mode": "rw"},
                str(self.storage): {"bind": "/Storage", "mode": "rw"},
                str(self.config): {"bind": CONFIG_IN_CONTAINER, "mode": "ro"},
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
]
