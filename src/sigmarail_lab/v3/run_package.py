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
from typing import Any, Iterator, Mapping

from sigmarail_spec.run_costs import RunCosts, RunCostsError, parse_run_costs

from .package_reader import NotCanonical, read_canonical_package
from .session_rows import CANONICAL, SessionRows

RUN_PACKAGE_KIND = "sigmarail.run_package"
RUN_PACKAGE_VERSION = 1

#: LEAN parameters carry only run identity (ADR 0007, section 4.10).
LEAN_PARAMETER_PATH = "sigmarail-run-package"
LEAN_PARAMETER_SHA256 = "sigmarail-run-package-sha256"
#: The hash of a backtest's capture/index.jsonl as the worker staged it (ADR 0159).
LEAN_PARAMETER_INDEX_SHA256 = "sigmarail-capture-index-sha256"

PACKAGE_FIELDS = frozenset({"kind", "version", "strategy", "params", "run_spec", "capture", "hashes"})
RUN_SPEC_FIELDS = frozenset(
    {"start", "end", "cash", "benchmark", "data_snapshot", "costs", "brokerage"}
)
#: ADR 0099 rule 5 (amended): a paper deployment's spec. Only it carries ``mode``, whose one
#: value is ``paper``; it has no ``end`` (the run is open-ended) and no ``data_snapshot`` (the
#: per-session capture files stand in for one). A backtest spec has no ``mode``.
PAPER_RUN_SPEC_FIELDS = frozenset({"mode", "start", "cash", "benchmark", "costs", "brokerage"})
PAPER_MODE = "paper"
HASH_FIELDS = frozenset({"strategy", "params", "run_spec", "capture", "package"})
BROKERAGE_FIELDS = frozenset({"model", "account_type"})
#: Brokerage models the harness can map to LEAN. Extend deliberately: ``alpaca`` is the
#: paper broker (ADR 0099 rule 5).
BROKERAGE_MODELS = frozenset({"default", "alpaca"})
ACCOUNT_TYPES = frozenset({"cash", "margin"})


class RunPackageError(ValueError):
    """The run package is missing, malformed, or does not match its hashes."""


#: Containers this deep are encoded in one piece; shallower ones are walked (issue #1234). Depth
#: counts from the value being hashed: in a whole package, depth 3 is one decision date's rows
#: (package, capture, members, date); a capture hashed on its own is walked to one row.
_CANONICAL_PIECE_DEPTH = 3


def canonical_json(value: Any) -> str:
    """Canonical JSON used for every run package hash."""
    return "".join(canonical_json_pieces(value))


def canonical_json_pieces(value: Any, _depth: int = 0) -> Iterator[str]:
    """``canonical_json(value)`` in pieces that join to exactly that text.

    A wide run's capture is hundreds of MB as one string, and more as its encoded copy
    (issue #1234); hashing and writing it piece by piece keeps only one decision date's
    text in memory. Dicts with only string keys and lists are walked down to
    ``_CANONICAL_PIECE_DEPTH``; anything else is encoded whole, as ``json.dumps`` would.
    Captured rows kept on disk are already canonical text and are copied (issue #1331).
    """
    if isinstance(value, SessionRows):
        yield from value.pieces()
    elif _depth < _CANONICAL_PIECE_DEPTH and value and isinstance(value, dict) and all(isinstance(k, str) for k in value):
        opener = "{"
        for key in sorted(value):
            yield opener + CANONICAL.encode(key) + ":"
            yield from canonical_json_pieces(value[key], _depth + 1)
            opener = ","
        yield "}"
    elif _depth < _CANONICAL_PIECE_DEPTH and value and isinstance(value, (list, tuple)):
        opener = "["
        for item in value:
            yield opener
            yield from canonical_json_pieces(item, _depth + 1)
            opener = ","
        yield "]"
    else:
        yield CANONICAL.encode(value)


def content_hash(value: Any) -> str:
    digest = hashlib.sha256()
    for piece in canonical_json_pieces(value):
        digest.update(piece.encode("utf-8"))
    return "sha256:" + digest.hexdigest()


def write_run_package(path: Path, package: Mapping[str, Any]) -> None:
    """Write a run package as its canonical JSON, piece by piece (issue #1234).

    The text is the one its hashes are over: compact, keys sorted. ``load_run_package``
    reads it as it read the indented form; only the whitespace differs.
    """
    with path.open("w", encoding="utf-8") as handle:
        for piece in canonical_json_pieces(dict(package)):
            handle.write(piece)


@dataclass(frozen=True)
class Brokerage:
    model: str
    account_type: str

    def to_dict(self) -> dict[str, str]:
        return {"model": self.model, "account_type": self.account_type}


@dataclass(frozen=True)
class RunSpec:
    """A backtest's spec (``mode`` None, with ``end`` and ``data_snapshot``) or a paper
    deployment's (``mode`` ``paper``, without them)."""

    start: date
    end: date | None
    cash: float
    benchmark: str
    data_snapshot: str | None
    costs: RunCosts
    brokerage: Brokerage
    mode: str | None = None

    @property
    def is_paper(self) -> bool:
        return self.mode == PAPER_MODE

    def to_dict(self) -> dict[str, Any]:
        if self.is_paper:
            return {
                "mode": PAPER_MODE,
                "start": self.start.isoformat(),
                "cash": self.cash,
                "benchmark": self.benchmark,
                "costs": self.costs.to_dict(),
                "brokerage": self.brokerage.to_dict(),
            }
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),  # type: ignore[union-attr]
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


def _hashes_for(strategy: Any, params: Any, run_spec: Any, capture: Any, digests: Any = None) -> dict[str, str]:
    """A package's hashes. ``digests`` are ``read_canonical_package``'s, when it has read the capture."""
    if digests is None:
        digests = (hashlib.sha256(), hashlib.sha256(b'{"capture":'))
        for piece in canonical_json_pieces(capture):
            data = piece.encode("utf-8")
            for digest in digests:
                digest.update(data)
    # The package hash is over {"capture", "params", "run_spec", "strategy"}: the capture's text
    # once for both. The capture has the query's fields and statement hash; its rows are in one file
    # per date, outside these hashes (ADR 0099, ADR 0159). Only a package from before 0159 has rows.
    capture_digest, package = digests
    for name, value in (("params", params), ("run_spec", run_spec), ("strategy", strategy)):
        package.update(f',"{name}":'.encode())
        for piece in canonical_json_pieces(value):
            package.update(piece.encode("utf-8"))
    package.update(b"}")
    return {
        "strategy": content_hash(strategy),
        "params": content_hash(params),
        "run_spec": content_hash(run_spec),
        "capture": "sha256:" + capture_digest.hexdigest(),
        "package": "sha256:" + package.hexdigest(),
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
    # ADR 0099 rule 5 (amended): ``mode`` names a paper spec; a backtest spec has none, so
    # ``mode: backtest`` (or any other value) is refused rather than read as a backtest.
    paper = isinstance(value, dict) and "mode" in value
    if paper and value["mode"] != PAPER_MODE:
        raise RunPackageError(
            f"Invalid run spec: run_spec.mode must be {PAPER_MODE!r}; a backtest spec has no mode."
        )
    if not _check_fields("run_spec", value, PAPER_RUN_SPEC_FIELDS if paper else RUN_SPEC_FIELDS, problems):
        raise RunPackageError("Invalid run spec: " + "; ".join(problems) + ".")
    start = _parse_date("run_spec.start", value["start"], problems)
    end = None if paper else _parse_date("run_spec.end", value["end"], problems)
    if start and end and end < start:
        problems.append("run_spec.end is before run_spec.start")
    cash = value["cash"]
    if isinstance(cash, bool) or not isinstance(cash, (int, float)) or not math.isfinite(cash) or cash <= 0:
        problems.append("run_spec.cash must be a positive number")
    for name in ("benchmark",) if paper else ("benchmark", "data_snapshot"):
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
        data_snapshot=None if paper else value["data_snapshot"].strip(),
        costs=costs,  # type: ignore[arg-type]
        brokerage=brokerage,  # type: ignore[arg-type]
        mode=PAPER_MODE if paper else None,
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
    return _checked_package(value, expected_package_hash, None)


def _checked_package(value: Any, expected_package_hash: str | None, digests: Any) -> RunPackage:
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
    actual = _hashes_for(value["strategy"], value["params"], value["run_spec"], value["capture"], digests)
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
    """Read and verify a run package file. The expected hash is required.

    A file ``write_run_package`` wrote is read one date at a time and its captured rows stay in
    it (issue #1331); one with other spacing, such as the indented files before issue #1234, is
    read whole.
    """
    if not expected_package_hash or not expected_package_hash.strip():
        raise RunPackageError(f"The {LEAN_PARAMETER_SHA256} parameter is not set (ADR 0007).")
    expected = expected_package_hash.strip()
    try:
        package = _load_canonical(path, expected)
        raw = None if package else path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RunPackageError(f"Cannot read run package {path}: {exc}") from exc
    if package:
        return package
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RunPackageError(f"Run package {path} is not JSON: {exc.msg}") from exc
    return parse_run_package(document, expected_package_hash=expected)


def _load_canonical(path: Path, expected_package_hash: str) -> RunPackage | None:
    """The package of a canonical file, or ``None`` when the file is laid out another way."""
    file = path.open("rb")
    keep = False
    try:
        try:
            document, digests = read_canonical_package(file)
        except NotCanonical:
            return None
        except ValueError as exc:
            raise RunPackageError(f"Run package {path} is not JSON: {getattr(exc, 'msg', exc)}") from exc
        package = _checked_package(document, expected_package_hash, digests)
        on_disk = [name for name, value in document["capture"].items() if isinstance(value, SessionRows)]
        if package.run_spec.is_paper:
            # A deployment's capture gains a date each session (ADR 0099 rule 2).
            for name in on_disk:
                document["capture"][name] = dict(document["capture"][name])
        else:
            keep = bool(on_disk)
        return package
    finally:
        if not keep:
            file.close()
