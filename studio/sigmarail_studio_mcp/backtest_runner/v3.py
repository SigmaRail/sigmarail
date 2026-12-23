"""Version 3 backtest jobs: capture, run package, LEAN project and command (issue #33 M1).

A version 3 job carries a run spec without ``data_snapshot`` (ADR 0007). The worker
captures the document's Universe rows for every decision date (ADR 0014), completes
the run spec with a data snapshot naming the ClickHouse source and the capture hash,
and builds the run package. The staged LEAN project runs ``sigmarail_lab.v3`` and
reads everything from the package; LEAN receives only the package path and hash.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sigmarail_studio_mcp.backtest_runner.project_staging import (
    StagedProject,
    stage_lean_project,
)

#: Worker -> runner hand-off of the job's stated run spec (JSON).
V3_RUN_SPEC_ENV = "SIGMARAIL_V3_RUN_SPEC"
STRATEGY_SCHEMA_VERSION_ENV = "SIGMARAIL_STRATEGY_SCHEMA_VERSION"
STRATEGY_BASE64_ENV = "SIGMARAIL_STRATEGY_BASE64"
RUN_PACKAGE_FILE = "run-package.json"
SESSIONS_ARTIFACT = "sigmarail-v3-sessions.json"
#: #861: the harness rewrites this as each session is recorded (``sigmarail_lab.v3.lean_algorithm``).
PROGRESS_ARTIFACT = "sigmarail-progress.json"
ALGORITHM_TYPE = "SigmaRailV3Algorithm"
#: The fields a queued job states; the worker adds ``data_snapshot``.
STATED_RUN_SPEC_FIELDS = frozenset({"start", "end", "cash", "benchmark", "costs", "brokerage"})


class V3JobError(ValueError):
    """The queued version 3 job cannot be run as stated."""


def is_v3_job(extra_env: Mapping[str, Any] | None) -> bool:
    """A job takes the version 3 path when the worker handed it a v3 run spec.

    The schema version alone does not decide it: legacy specs also use version 3.
    """
    env = extra_env or {}
    return bool(str(env.get(V3_RUN_SPEC_ENV) or "").strip())


def v3_job_inputs(extra_env: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The pinned strategy document and the stated run spec of a version 3 job."""
    import base64

    encoded = str(extra_env.get(STRATEGY_BASE64_ENV) or "").strip()
    raw_spec = str(extra_env.get(V3_RUN_SPEC_ENV) or "").strip()
    if not encoded or not raw_spec:
        raise V3JobError("A version 3 job needs its pinned strategy document and its run spec (ADR 0007).")
    try:
        strategy = json.loads(base64.b64decode(encoded, validate=True).decode("utf-8"))
        run_spec = json.loads(raw_spec)
    except (ValueError, UnicodeDecodeError) as exc:
        raise V3JobError(f"Queued version 3 job inputs are not valid JSON: {exc}") from exc
    if not isinstance(strategy, dict) or not isinstance(run_spec, dict):
        raise V3JobError("Queued version 3 strategy and run spec must be JSON objects.")
    if strategy.get("kind") != "sigmarail.strategy" or strategy.get("version") != 3:
        raise V3JobError("Queued version 3 job does not pin a version 3 strategy document.")
    stated = set(run_spec)
    if stated != STATED_RUN_SPEC_FIELDS:
        problems = []
        if STATED_RUN_SPEC_FIELDS - stated:
            problems.append("missing " + ", ".join(sorted(STATED_RUN_SPEC_FIELDS - stated)))
        if stated - STATED_RUN_SPEC_FIELDS:
            problems.append("unexpected " + ", ".join(sorted(stated - STATED_RUN_SPEC_FIELDS)))
        raise V3JobError("Queued version 3 run spec is " + "; ".join(problems) + ".")
    return strategy, run_spec


def data_snapshot(source: str, capture_hash: str) -> str:
    """The run spec's data snapshot: the ClickHouse source plus the capture's content hash."""
    return f"{source};capture={capture_hash}"


def build_v3_run_package(
    strategy: Mapping[str, Any], stated_run_spec: Mapping[str, Any], *, client: Any, source: str,
    params: Mapping[str, Any] | None = None, progress: Any = None,
) -> dict[str, Any]:
    """Capture the Universe rows and assemble the run package (validates the run spec).

    ``progress`` is passed to ``sigmarail.v3_capture.build_capture``. The captured rows are in a
    temporary file (issue #1331): call ``close_v3_run_package`` once the package is written.
    """
    from sigmarail_spec.document import load_document, param_values

    from sigmarail.v3_capture import build_capture
    from sigmarail_lab.v3.run_package import build_run_package, content_hash
    from sigmarail_lab.v3.session_rows import close_sessions

    from sigmarail_spec.run_costs import ExpressionCosts, parse_run_costs

    values = param_values(load_document(dict(strategy)), dict(params or {}))
    # ADR 0046: the capture holds the row fields expression costs read.
    costs = parse_run_costs(stated_run_spec["costs"]) if "costs" in stated_run_spec else None
    cost_fields = costs.row_fields() if isinstance(costs, ExpressionCosts) else ()
    capture = build_capture(strategy, values, start=stated_run_spec["start"], end=stated_run_spec["end"],
                            client=client, progress=progress, cost_fields=cost_fields)
    try:
        run_spec = {**dict(stated_run_spec), "data_snapshot": data_snapshot(source, content_hash(capture))}
        return build_run_package(strategy, values, run_spec, capture)
    except BaseException:
        close_sessions(capture)
        raise


def close_v3_run_package(package: Mapping[str, Any]) -> None:
    """Free the temporary file behind a package's captured rows."""
    from sigmarail_lab.v3.session_rows import close_sessions

    close_sessions(package["capture"])


def stage_v3_project(lean_root: Path, *, job_id: str, ir_id: str, package: Mapping[str, Any]) -> StagedProject:
    """Stage the maintained lab source as a version 3 project with its run package."""
    from sigmarail_lab.v3.run_package import write_run_package

    staged = stage_lean_project(lean_root, job_id=job_id, strategy_id=ir_id)
    project = staged.root
    config_path = project / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["algorithm-type-name"] = ALGORITHM_TYPE
    # ADR 0007: LEAN parameters carry only run identity, given on the command line.
    config["parameters"] = {}
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Issue #1234: written piece by piece; indented, the text was built whole at several times its size.
    write_run_package(project / RUN_PACKAGE_FILE, package)
    return staged


def configure_v3_lean_config(path: Path, run_spec: Mapping[str, Any]) -> None:
    """Bound the ClickHouse provider's in-memory bar range to the run's dates."""
    config = json.loads(path.read_text(encoding="utf-8"))
    config["clickhouse-backtest-start"] = str(run_spec["start"])
    config["clickhouse-backtest-end"] = str(run_spec["end"])
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def build_v3_lean_cmd(
    *, python: str, wrapper: Path, project: str, output_rel: str, image: str, lean_config: Path,
    package_hash: str,
) -> list[str]:
    """argv for lean_backtest_composite.py with only the two run-package parameters."""
    from sigmarail_lab.v3.run_package import LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256

    if not package_hash:
        raise V3JobError("The run package hash is required.")
    docker: dict[str, Any] = {"environment": {"PYTHONPATH": "/LeanCLI"}}
    return [
        python, str(wrapper), project,
        "--output", output_rel,
        "--image", image,
        "--no-update",
        "--lean-config", str(lean_config),
        "--parameter", LEAN_PARAMETER_PATH, RUN_PACKAGE_FILE,
        "--parameter", LEAN_PARAMETER_SHA256, package_hash,
        "--extra-docker-config", json.dumps(docker, sort_keys=True),
    ]


__all__ = [
    "RUN_PACKAGE_FILE",
    "PROGRESS_ARTIFACT",
    "SESSIONS_ARTIFACT",
    "V3_RUN_SPEC_ENV",
    "V3JobError",
    "build_v3_lean_cmd",
    "build_v3_run_package",
    "close_v3_run_package",
    "configure_v3_lean_config",
    "data_snapshot",
    "is_v3_job",
    "stage_v3_project",
    "v3_job_inputs",
]
