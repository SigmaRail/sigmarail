"""Shared validation and readiness service for Studio, MCP, and run admission."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def validate_pipeline_document(document: Mapping[str, Any]) -> dict[str, Any]:
    """Migrate, validate, bind and classify one authored strategy document.

    This function intentionally does not turn a canonical draft into a compiled
    artifact. It gives every authoring transport the same normalized document,
    catalog identity and structured readiness diagnostics.
    """
    from .. import DEFAULT_IMPLEMENTATION_CATALOG
    from . import (
        PipelineDocument,
        compile_pipeline,
        normalize_pipeline_document,
        pipeline_slot_runtime_diagnostics,
        pipeline_slot_warnings,
    )
    from ..versioning import migrate_pipeline_document

    if not isinstance(document, Mapping):
        return {
            "valid": False,
            "code": "validation_failed",
            "error": "pipeline document must be a JSON object",
            "diagnostics": [{
                "code": "document_type_invalid",
                "path": "",
                "severity": "error",
                "message": "pipeline document must be a JSON object",
            }],
        }

    try:
        migrated, migration = migrate_pipeline_document(dict(document))
        parsed = PipelineDocument.model_validate(migrated)
        catalog_digest = None
        if parsed.slot_rules_version == 1:
            try:
                DEFAULT_IMPLEMENTATION_CATALOG.bind_pipeline_document(parsed)
            except Exception as exc:
                return {
                    "valid": False,
                    "code": "slot_rule_invalid",
                    "error": str(exc),
                    "diagnostics": [{
                        "code": "slot_rule_invalid",
                        "slot": "slots",
                        "path": "slots",
                        "severity": "error",
                        "message": str(exc),
                    }],
                }
            catalog_digest = DEFAULT_IMPLEMENTATION_CATALOG.digest
        else:
            # Legacy documents must still pass the actual compiler validation.
            compile_pipeline(parsed)

        warnings = pipeline_slot_warnings(migrated)
        runtime_errors = pipeline_slot_runtime_diagnostics(migrated)
        canonical = parsed.slot_rules_version == 1
        migration_data = dict(migration.__dict__)
        migration_data["operations"] = list(migration.operations)
        diagnostics = [
            *runtime_errors,
            *[
                {**warning, "severity": "warning", "path": f"slots.{warning['slot']}"}
                for warning in warnings
            ],
        ]
        return {
            "valid": True,
            "warnings": warnings,
            "normalized_document": normalize_pipeline_document(migrated),
            "migration": migration_data,
            "catalog_digest": catalog_digest,
            "runnable": not warnings and not runtime_errors and not canonical,
            "compile_supported": not canonical,
            "diagnostics": diagnostics,
        }
    except Exception as exc:
        return {
            "valid": False,
            "code": "validation_failed",
            "error": str(exc),
            "diagnostics": [{
                "code": "validation_failed",
                "path": "",
                "severity": "error",
                "message": str(exc),
            }],
        }
