"""A paper deployment's LEAN project and run package (ADR 0099 rule 5, ADR 0100 rule 2).

Each deployment has one folder under the runner's root, ``<root>/<deployment id>/``:

* ``project/``: the maintained lab source (``trading_lab/`` and ``src/sigmarail_lab``), the
  version 3 entry point and the run package. The per-session capture files are written into
  ``project/capture/`` (ADR 0099 rule 2), where the harness reads them.
* ``output/``: LEAN's results folder, where the harness writes ``sessions/`` (rule 6).

The project is staged and its package built once, at the first start. A restart reuses both,
so the package hash, which names the deployment's state, never changes; the broker's cash is
read only then (rule 5).
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping

from sigmarail_lab.v3.run_package import PAPER_MODE, build_run_package

RUN_PACKAGE_FILE = "sigmarail-run-package.json"
ALGORITHM_TYPE = "SigmaRailV3Algorithm"
_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".DS_Store")


class DeploymentSetupError(RuntimeError):
    """A deployment can't be staged: its record lacks what the paper run spec needs."""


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
    def package_path(self) -> Path:
        return self.project / RUN_PACKAGE_FILE

    def package(self) -> dict[str, Any] | None:
        if not self.package_path.is_file():
            return None
        return json.loads(self.package_path.read_text(encoding="utf-8"))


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
    """Rule 5: benchmark and costs from the approval run; cash and account type from the broker."""
    missing = [k for k in ("benchmark", "costs") if k not in approval_spec]
    if missing:
        raise DeploymentSetupError(f"the approval run's spec lacks {', '.join(missing)}")
    return {
        "mode": PAPER_MODE,
        "start": start.isoformat(),
        "cash": float(cash),
        "benchmark": approval_spec["benchmark"],
        "costs": approval_spec["costs"],
        "brokerage": {"model": "alpaca", "account_type": account_type},
    }


def initial_capture(document: Mapping[str, Any], costs: Mapping[str, Any]) -> dict[str, Any]:
    """The query's fields and no dates (ADR 0099, amended): every date comes from a session's
    file, so a deployment never reads a backtest's capture. It states the market rows and cost
    fields the files will carry, so each file is checked against them."""
    from sigmarail_spec.document import load_document, reads_market
    from sigmarail_spec.run_costs import ExpressionCosts, parse_run_costs

    doc = load_document(dict(document))
    parsed = parse_run_costs(dict(costs))
    cost_fields = list(parsed.row_fields()) if isinstance(parsed, ExpressionCosts) else []
    return {
        "kind": "sigmarail.universe_capture",
        "version": 2,
        "fields": list(doc.universe.query.fields),
        "members": {},
        **({"market": {}} if reads_market(dict(document)) else {}),
        **({"cost_fields": cost_fields} if cost_fields else {}),
    }


def stage(folder: DeploymentFolder, *, repo_root: Path, package: Mapping[str, Any]) -> None:
    """Copy the lab source into the deployment's project and write its package. Only once:
    an existing project is the deployment's, with its capture files."""
    if folder.package_path.exists():
        raise DeploymentSetupError(f"{folder.project} is already staged")
    project = folder.project
    tmp = folder.root / "project.staging"
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(repo_root / "trading_lab", tmp, ignore=_IGNORE)
    shutil.copytree(repo_root / "src" / "sigmarail_lab", tmp / "sigmarail_lab", ignore=_IGNORE)
    shutil.copyfile(tmp / "sigmarail_lab" / "v3" / "lean_main.py", tmp / "main.py")
    template = tmp / "config.json.template"
    config = json.loads(template.read_text(encoding="utf-8")) if template.is_file() else {}
    # ADR 0007: LEAN parameters carry only run identity, given on the command line.
    config.update({"algorithm-language": "Python", "algorithm-location": "main.py",
                   "algorithm-type-name": ALGORITHM_TYPE, "parameters": {}})
    (tmp / "config.json").write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (tmp / RUN_PACKAGE_FILE).write_text(json.dumps(dict(package), indent=2, sort_keys=True), encoding="utf-8")
    (tmp / "capture").mkdir(exist_ok=True)
    folder.output.mkdir(parents=True, exist_ok=True)
    tmp.replace(project)


def build_package(document: Mapping[str, Any], params: Mapping[str, Any], approval_spec: Mapping[str, Any], *,
                  cash: float, account_type: str, today: date) -> dict[str, Any]:
    from sigmarail_spec.document import load_document, param_values

    values = param_values(load_document(dict(document)), dict(params or {}))
    spec = paper_run_spec(approval_spec, cash=cash, account_type=account_type, start=first_session(today))
    return build_run_package(document, values, spec, initial_capture(document, approval_spec["costs"]))


__all__ = ["ALGORITHM_TYPE", "DeploymentFolder", "DeploymentSetupError", "RUN_PACKAGE_FILE", "build_package",
           "deployment_folder", "first_session", "initial_capture", "paper_run_spec", "stage"]
