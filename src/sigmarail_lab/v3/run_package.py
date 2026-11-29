"""Run package: everything a version 3 run reads, with content hashes.

A run package holds the strategy document, the parameter set and the run spec
(ADR 0007; design section 4.11). The LEAN algorithm reads it from one file named
by one LEAN parameter and verifies its hashes before subscribing to data. There
are no defaults: a missing or unknown field is an error.

Hashes are sha256 over canonical JSON (sorted keys, no whitespace, UTF-8), written
as ``sha256:<hex>``. The package hash covers the strategy, params and run spec.

The strategy document is opaque here; its schema belongs to ``sigmarail-spec``.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from sigmarail_spec.run_costs import RunCosts, RunCostsError, parse_run_costs

RUN_PACKAGE_KIND = "sigmarail.run_package"
RUN_PACKAGE_VERSION = 1

#: LEAN parameters carry only run identity (ADR 0007, section 4.10).
LEAN_PARAMETER_PATH = "sigmarail-run-package"
LEAN_PARAMETER_SHA256 = "sigmarail-run-package-sha256"

PACKAGE_FIELDS = frozenset({"kind", "version", "strategy", "params", "run_spec", "capture", "hashes"})
RUN_SPEC_FIELDS = frozenset(
    {"start", "end", "cash", "benchmark", "data_snapshot", "costs", "brokerage"}
)
HASH_FIELDS = frozenset({"strategy", "params", "run_spec", "capture", "package"})
BROKERAGE_FIELDS = frozenset({"model", "account_type"})
#: Brokerage models the harness can map to LEAN. Extend deliberately.
BROKERAGE_MODELS = frozenset({"default"})
ACCOUNT_TYPES = frozenset({"cash", "margin"})


class RunPackageError(ValueError):
    """The run package is missing, malformed, or does not match its hashes."""


def canonical_json(value: Any) -> str:
    """Canonical JSON used for every run package hash."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_hash(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Brokerage:
    model: str
    account_type: str

    def to_dict(self) -> dict[str, str]:
        return {"model": self.model, "account_type": self.account_type}


@dataclass(frozen=True)
class RunSpec:
    start: date
    end: date
    cash: float
    benchmark: str
    data_snapshot: str
    costs: RunCosts
    brokerage: Brokerage

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "cash": self.cash,
            "benchmark": self.benchmark,
            "data_snapshot": self.data_snapshot,
            "costs": self.costs.to_dict(),
            "brokerage": self.brokerage.to_dict(),
        }


@dataclass(frozen=True)
class RunPackage:
    strategy: Mapping[str, Any]
    params: Mapping[str, Any]
    run_spec: RunSpec
    capture: Mapping[str, Any]
    hashes: Mapping[str, str]

    @property
    def package_hash(self) -> str:
        return self.hashes["package"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": RUN_PACKAGE_KIND,
            "version": RUN_PACKAGE_VERSION,
            "strategy": dict(self.strategy),
            "params": dict(self.params),
            "run_spec": self.run_spec.to_dict(),
            "capture": dict(self.capture),
            "hashes": dict(self.hashes),
        }


def _hashes_for(strategy: Any, params: Any, run_spec: Any, capture: Any) -> dict[str, str]:
    return {
        "strategy": content_hash(strategy),
        "params": content_hash(params),
        "run_spec": content_hash(run_spec),
        # ADR 0014: the captured Universe rows are part of the run's identity.
        "capture": content_hash(capture),
        "package": content_hash({"strategy": strategy, "params": params, "run_spec": run_spec, "capture": capture}),
    }


def _check_fields(where: str, value: Any, required: frozenset[str], problems: list[str]) -> bool:
    if not isinstance(value, dict):
        problems.append(f"{where} must be an object")
        return False
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - required)
    if missing:
        problems.append(f"{where} is missing " + ", ".join(missing))
    if unknown:
        problems.append(f"{where} has unknown fields " + ", ".join(unknown))
    return not missing and not unknown


def _parse_date(where: str, value: Any, problems: list[str]) -> date | None:
    if not isinstance(value, str):
        problems.append(f"{where} must be an ISO date string")
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        problems.append(f"{where} must be an ISO date (YYYY-MM-DD), got {value!r}")
        return None


def parse_run_spec(value: Any) -> RunSpec:
    """Validate a run spec; raise RunPackageError listing every problem."""
    problems: list[str] = []
    if not _check_fields("run_spec", value, RUN_SPEC_FIELDS, problems):
        raise RunPackageError("Invalid run spec: " + "; ".join(problems) + ".")
    start = _parse_date("run_spec.start", value["start"], problems)
    end = _parse_date("run_spec.end", value["end"], problems)
    if start and end and end < start:
        problems.append("run_spec.end is before run_spec.start")
    cash = value["cash"]
    if isinstance(cash, bool) or not isinstance(cash, (int, float)) or not math.isfinite(cash) or cash <= 0:
        problems.append("run_spec.cash must be a positive number")
    for name in ("benchmark", "data_snapshot"):
        if not isinstance(value[name], str) or not value[name].strip():
            problems.append(f"run_spec.{name} must be a non-empty string")
    costs: RunCosts | None = None
    try:
        costs = parse_run_costs(value["costs"])
    except RunCostsError as exc:
        problems.append(f"run_spec.costs: {exc}")
    brokerage: Brokerage | None = None
    raw_brokerage = value["brokerage"]
    if _check_fields("run_spec.brokerage", raw_brokerage, BROKERAGE_FIELDS, problems):
        model, account = raw_brokerage["model"], raw_brokerage["account_type"]
        if model not in BROKERAGE_MODELS:
            problems.append(f"run_spec.brokerage.model must be one of {sorted(BROKERAGE_MODELS)}")
        if account not in ACCOUNT_TYPES:
            problems.append(f"run_spec.brokerage.account_type must be one of {sorted(ACCOUNT_TYPES)}")
        brokerage = Brokerage(model=model, account_type=account)
    if problems:
        raise RunPackageError("Invalid run spec: " + "; ".join(problems) + ".")
    return RunSpec(
        start=start,  # type: ignore[arg-type]
        end=end,  # type: ignore[arg-type]
        cash=float(cash),
        benchmark=value["benchmark"].strip(),
        data_snapshot=value["data_snapshot"].strip(),
        costs=costs,  # type: ignore[arg-type]
        brokerage=brokerage,  # type: ignore[arg-type]
    )


def build_run_package(
    strategy: Mapping[str, Any], params: Mapping[str, Any], run_spec: Mapping[str, Any], capture: Mapping[str, Any]
) -> dict[str, Any]:
    """Assemble a run package document with its hashes (validates the run spec)."""
    if not isinstance(strategy, Mapping) or not isinstance(params, Mapping) or not isinstance(capture, Mapping):
        raise RunPackageError("strategy, params and capture must be objects")
    spec = parse_run_spec(dict(run_spec)).to_dict()
    strategy_doc, params_doc = dict(strategy), dict(params)
    return {
        "kind": RUN_PACKAGE_KIND,
        "version": RUN_PACKAGE_VERSION,
        "strategy": strategy_doc,
        "params": params_doc,
        "run_spec": spec,
        "capture": dict(capture),
        "hashes": _hashes_for(strategy_doc, params_doc, spec, dict(capture)),
    }


def parse_run_package(value: Any, *, expected_package_hash: str | None = None) -> RunPackage:
    """Validate a run package document and verify every stated hash."""
    problems: list[str] = []
    if not _check_fields("run package", value, PACKAGE_FIELDS, problems):
        raise RunPackageError("Invalid run package: " + "; ".join(problems) + ".")
    if value["kind"] != RUN_PACKAGE_KIND or value["version"] != RUN_PACKAGE_VERSION:
        raise RunPackageError(
            f"Unsupported run package {value['kind']!r} version {value['version']!r}; "
            f"expected {RUN_PACKAGE_KIND!r} version {RUN_PACKAGE_VERSION}."
        )
    for name in ("strategy", "params", "capture"):
        if not isinstance(value[name], dict):
            problems.append(f"{name} must be an object")
    _check_fields("hashes", value["hashes"], HASH_FIELDS, problems)
    if problems:
        raise RunPackageError("Invalid run package: " + "; ".join(problems) + ".")
    run_spec = parse_run_spec(value["run_spec"])
    actual = _hashes_for(value["strategy"], value["params"], value["run_spec"], value["capture"])
    stated = value["hashes"]
    mismatched = sorted(k for k in HASH_FIELDS if stated.get(k) != actual[k])
    if mismatched:
        raise RunPackageError(
            "Run package hashes do not match its content: " + ", ".join(mismatched) + "."
        )
    if expected_package_hash is not None and expected_package_hash != actual["package"]:
        raise RunPackageError(
            f"Run package hash {actual['package']} does not match the run identity "
            f"{expected_package_hash}."
        )
    return RunPackage(
        strategy=value["strategy"], params=value["params"], run_spec=run_spec,
        capture=value["capture"], hashes=actual
    )


def resolve_package_path(project_root: Path, relative: str) -> Path:
    """Resolve the package file inside the LEAN project; refuse paths that leave it."""
    if not relative or not relative.strip():
        raise RunPackageError(f"The {LEAN_PARAMETER_PATH} parameter is not set (ADR 0007).")
    root = project_root.resolve()
    path = (root / relative.strip()).resolve()
    if path != root and root not in path.parents:
        raise RunPackageError(f"Run package path {relative!r} is outside the project.")
    return path


def load_run_package(path: Path, *, expected_package_hash: str | None) -> RunPackage:
    """Read and verify a run package file. The expected hash is required."""
    if not expected_package_hash or not expected_package_hash.strip():
        raise RunPackageError(f"The {LEAN_PARAMETER_SHA256} parameter is not set (ADR 0007).")
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RunPackageError(f"Cannot read run package {path}: {exc}") from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RunPackageError(f"Run package {path} is not JSON: {exc.msg}") from exc
    return parse_run_package(document, expected_package_hash=expected_package_hash.strip())
