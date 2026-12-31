"""A paper deployment's LEAN project and run package (ADR 0099 rule 5, ADR 0100 rule 2).

Each deployment has one folder under the runner's root, ``<root>/<deployment id>/``:

* ``project/``: the version 3 source (``sigmarail_lab.v3.project_source``), its entry point
  and the run package. The per-session capture files are written into
  ``project/capture/`` (ADR 0099 rule 2), where the harness reads them.
* ``output/``: LEAN's results folder, where the harness writes ``sessions/`` (rule 6).

The project is staged and its package built once, at the first start. A restart reuses both,
so the package hash, which names the deployment's state, never changes. The cash and account type
are the ones the person stated at the start (ADR 0150 rule 2).
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.project_source import stage_v3_source
from sigmarail_lab.v3.run_package import (
    LEAN_PARAMETER_PATH,
    LEAN_PARAMETER_SHA256,
    PAPER_MODE,
    build_run_package,
    write_run_package,
)

RUN_PACKAGE_FILE = "sigmarail-run-package.json"
ALGORITHM_TYPE = "SigmaRailV3Algorithm"


class DeploymentSetupError(RuntimeError):
    """A deployment can't be prepared to run: its record lacks what the paper run spec needs, or its
    saved run package can't be read."""


@dataclass(frozen=True)
class DeploymentFolder:
    root: Path

    @property
    def project(self) -> Path:
        return self.root / "project"

    @property
    def output(self) -> Path:
        return self.root / "output"

    @property
    def storage(self) -> Path:
        """LEAN's object store, ``/Storage``: the live state kept across restarts (ADR 0012)."""
        return self.root / "storage"

    @property
    def engine_log(self) -> Path:
        """Each stopped container's exit and log, appended (ADR 0100, amended in #898)."""
        return self.output / "engine.log"

    @property
    def package_path(self) -> Path:
        return self.project / RUN_PACKAGE_FILE

    def package(self) -> dict[str, Any] | None:
        """The run package the deployment was staged with, or None before that. Raises
        :class:`DeploymentSetupError` for one that is there and isn't a run package any more."""
        if not self.package_path.is_file():
            return None
        try:
            package = json.loads(self.package_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise DeploymentSetupError(f"{RUN_PACKAGE_FILE} can't be read: {exc}") from exc
        hashes = package.get("hashes") if isinstance(package, dict) else None
        if not isinstance(hashes, dict) or not isinstance(hashes.get("package"), str):
            raise DeploymentSetupError(f"{RUN_PACKAGE_FILE} can't be read: it has no package hash")
        return package


def deployment_folder(root: Path, deployment_id: str) -> DeploymentFolder:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", deployment_id):
        raise DeploymentSetupError(f"deployment id {deployment_id!r} has unsupported characters")
    return DeploymentFolder(Path(root) / deployment_id)


def first_session(today: date) -> date:
    """The paper run's start: the next weekday after ``today`` (LEAN skips a holiday itself)."""
    day = today + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def paper_run_spec(approval_spec: Mapping[str, Any], *, cash: float, account_type: str, start: date) -> dict[str, Any]:
    """Benchmark and costs from the approval run; cash and account type as stated at the start.
    The brokerage model is ``default``: with a broker's own model the algorithm ignores the
    account type."""
    missing = [k for k in ("benchmark", "costs") if k not in approval_spec]
    if missing:
        raise DeploymentSetupError(f"the approval run's spec lacks {', '.join(missing)}")
    return {
        "mode": PAPER_MODE,
        "start": start.isoformat(),
        "cash": float(cash),
        "benchmark": approval_spec["benchmark"],
        "costs": approval_spec["costs"],
        "brokerage": {"model": "default", "account_type": account_type},
    }


def initial_capture(document: Mapping[str, Any], params: Mapping[str, Any],
                    costs: Mapping[str, Any]) -> dict[str, Any]:
    """The query's fields and no dates, under the compiled statement's hash (ADR 0099, amended):
    the data area's :func:`sigmarail.v3_capture.initial_capture`, so every session file the
    producer writes is checked against it. It states the cost fields the files will carry."""
    from sigmarail_spec.run_costs import ExpressionCosts, parse_run_costs

    from sigmarail.v3_capture import initial_capture as data_initial_capture

    parsed = parse_run_costs(dict(costs))
    cost_fields = list(parsed.row_fields()) if isinstance(parsed, ExpressionCosts) else []
    return data_initial_capture(document, params, cost_fields=cost_fields)


def stage(folder: DeploymentFolder, *, repo_root: Path, package: Mapping[str, Any], deployment_id: str) -> None:
    """Copy the lab source into the deployment's project and write its package. Only once:
    an existing project is the deployment's, with its capture files."""
    if folder.package_path.exists():
        raise DeploymentSetupError(f"{folder.project} is already staged")
    project = folder.project
    tmp = folder.root / "project.staging"
    if tmp.exists():
        shutil.rmtree(tmp)
    stage_v3_source(repo_root, tmp)
    template = tmp / "config.json.template"
    config = json.loads(template.read_text(encoding="utf-8")) if template.is_file() else {}
    # ADR 0007: LEAN parameters carry only the run identity, fixed per deployment. The runner
    # copies them from here into the engine's config at every start (ADR 0100, amended in #898).
    config.update({"algorithm-language": "Python", "algorithm-location": "main.py",
                   "algorithm-type-name": ALGORITHM_TYPE,
                   "parameters": {LEAN_PARAMETER_PATH: RUN_PACKAGE_FILE,
                                  LEAN_PARAMETER_SHA256: package["hashes"]["package"],
                                  "deployment-id": deployment_id}})
    (tmp / "config.json").write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_run_package(tmp / RUN_PACKAGE_FILE, package)
    (tmp / "capture").mkdir(exist_ok=True)
    folder.output.mkdir(parents=True, exist_ok=True)
    folder.storage.mkdir(parents=True, exist_ok=True)
    tmp.replace(project)


def build_package(document: Mapping[str, Any], params: Mapping[str, Any], approval_spec: Mapping[str, Any], *,
                  cash: float, account_type: str, today: date) -> dict[str, Any]:
    from sigmarail_spec.document import load_document, param_values

    try:
        values = param_values(load_document(dict(document)), dict(params or {}))
        spec = paper_run_spec(approval_spec, cash=cash, account_type=account_type, start=first_session(today))
        # The package file sorts every key, and the order of the query's fields is part of its
        # statement. Each session's capture is made from the strategy in that file, so the initial
        # capture they are checked against is too.
        document = json.loads(json.dumps(document, sort_keys=True))
        return build_run_package(document, values, spec, initial_capture(document, params, approval_spec["costs"]))
    except (KeyError, TypeError, ValueError) as exc:
        # The recorded strategy or approval run can't make a paper package: retrying won't help.
        raise DeploymentSetupError(f"the deployment's package can't be built: {exc!r}") from exc


__all__ = [
    "ALGORITHM_TYPE",
    "RUN_PACKAGE_FILE",
    "DeploymentFolder",
    "DeploymentSetupError",
    "build_package",
    "deployment_folder",
    "first_session",
    "initial_capture",
    "paper_run_spec",
    "stage",
]
