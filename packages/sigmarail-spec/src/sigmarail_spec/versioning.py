"""Deterministic, data-only migrations for strategy contract envelopes.

Migrations never import implementations or execute strategy nodes. They preserve
all payload data and refuse legacy expression cases whose behavior cannot be
translated without guessing.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class MigrationReport:
    source_hash_sha256: str
    source_kind: str
    source_schema_version: int
    target_kind: str
    target_schema_version: int
    operations: tuple[str, ...]


def migrate_pipeline_document(data: Mapping[str, Any]) -> tuple[dict[str, Any], MigrationReport]:
    """Stamp a legacy unversioned authoring document as PipelineDocument schema 1."""
    # The conversion pass can rewrite nested offsets; keep the caller's source
    # document byte-for-byte equivalent for audit and retry purposes.
    migrated = deepcopy(dict(data))
    original = json.dumps(migrated, sort_keys=True, separators=(",", ":"), default=str)
    version = migrated.get("schema_version", 1)
    dialect = migrated.get("expression_dialect_version", 2)
    if version != 1:
        raise ValueError(f"unsupported PipelineDocument schema_version: {version!r}")
    if dialect not in (1, 2):
        raise ValueError(f"unsupported expression_dialect_version: {dialect!r}")
    migrated["schema_version"] = 1
    migrated["expression_dialect_version"] = 2
    operations = []
    if "schema_version" not in data:
        operations.append("stamped authoring schema_version=1")
    if dialect != 2:
        _validate_v2_expression_semantics(migrated, operations, skip_paths={("universe",)})
        operations.append("upgraded expression_dialect_version to 2")
    else:
        operations.append("normalized authoring version fields")
    report = MigrationReport(
        hashlib.sha256(original.encode()).hexdigest(),
        "PipelineDocument", int(version), "PipelineDocument", 1, tuple(operations),
    )
    return migrated, report


def migrate_strategy_v1_to_v2(data: Mapping[str, Any]) -> tuple[dict[str, Any], MigrationReport]:
    """Migrate the compiled v1/v3 envelope to SigmaRailStrategyV2/schema 1.

    Legacy negative offsets represented prior rows in the SQL emitter and are
    converted to positive bars-ago offsets. Positive legacy offsets represented
    future rows, so the migration refuses them rather than silently reversing
    their meaning. Text/bool ``lit`` values are likewise refused because v2
    operands are numeric-only.
    """
    migrated = json.loads(json.dumps(dict(data)))
    original = json.dumps(migrated, sort_keys=True, separators=(",", ":"))
    if migrated.get("Kind") != "SigmaRailStrategyV1" or migrated.get("SchemaVersion") != 3:
        raise ValueError("expected SigmaRailStrategyV1 with SchemaVersion 3")
    operations: list[str] = []
    _validate_v2_expression_semantics(
        migrated,
        operations,
        skip_paths={("Framework", "UniverseSelection", "Parameters", "query")},
    )
    migrated["Kind"] = "SigmaRailStrategyV2"
    migrated["SchemaVersion"] = 1
    migrated["ExpressionDialectVersion"] = 2
    operations.append("changed strategy envelope to SigmaRailStrategyV2/schema 1")
    report = MigrationReport(
        hashlib.sha256(original.encode()).hexdigest(),
        "SigmaRailStrategyV1", 3, "SigmaRailStrategyV2", 1, tuple(operations),
    )
    return migrated, report


def _validate_v2_expression_semantics(
    value: Any,
    operations: list[str] | None = None,
    *,
    path: tuple[str, ...] = (),
    skip_paths: set[tuple[str, ...]] | None = None,
) -> None:
    if skip_paths and path in skip_paths:
        return
    if isinstance(value, Mapping):
        if value.get("type") == "lit" and type(value.get("value")) not in (int, float):
            raise ValueError("cannot migrate non-numeric lit value without changing expression semantics")
        if value.get("type") == "col" and "offset" in value:
            offset = value["offset"]
            if type(offset) is not int:
                raise ValueError("cannot migrate a non-integer column offset")
            if offset > 0:
                raise ValueError("cannot migrate a positive legacy offset: it may reference future data")
            if offset < 0:
                if operations is not None:
                    operations.append(f"converted legacy offset {offset} to {abs(offset)} bars ago")
                # Mutate only ordinary dicts created by this module's migration copies.
                if isinstance(value, dict):
                    value["offset"] = abs(offset)
        if value.get("type") in {"all", "any"} and not value.get("items"):
            raise ValueError("cannot migrate an empty boolean combinator; v2 rejects vacuous logic")
        for key, child in value.items():
            _validate_v2_expression_semantics(
                child, operations, path=path + (str(key),), skip_paths=skip_paths
            )
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_v2_expression_semantics(
                child, operations, path=path + (str(index),), skip_paths=skip_paths
            )


__all__ = ["MigrationReport", "migrate_pipeline_document", "migrate_strategy_v1_to_v2"]
