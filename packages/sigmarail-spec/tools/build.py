#!/usr/bin/env python3
"""Build deterministic, source-derived SigmaRail contract artifacts."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
LOCK_PATH = ROOT / "spec" / "sources.lock.json"
OUTPUT_ROOT = ROOT / "src" / "sigmarail_spec" / "data"
EXAMPLES = "examples/v3"
METHODS = "methods"

SOURCES: dict[str, dict[str, Any]] = {
    "sigmarail": {
        "path": ".",
        "paths": ["tools/generate_lineage_manifest.py", "src/sigmarail/query.py", "src/sigmarail/universe.py", "src/sigmarail/sql/schema-manifest.json", "src/sigmarail/sql/schema", "spec/lineage-manifest.json", "src/sigmarail/spec/module-manifest.json"],
        "git": False,
    },
    "studio": {
        "path": ".",
        "paths": ["studio/api/lean_universe.py", "studio/config/urls.py", "studio/sigmarail_studio_mcp/domains/strategy.py", "studio/sigmarail_studio_mcp/domains/core.py", "studio/sigmarail_studio_mcp/server.py", "studio/sigmarail_studio_mcp/data/module-catalog.json", "studio/AGENTS.md"],
        "git": False,
    },
}

MCP_TOOL_DOMAINS = {
    "data_query": ("core_",),
    "screening": ("screen_",),
    "strategy_authoring": ("strategy_",),
    "backtesting": ("backtest_", "regime_", "optimize_"),
    "live_deployment": ("deploy_",),
    "studio": ("chart_", "studio_"),
}


def _canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _hash_files(root: Path, paths: list[str]) -> str:
    digest = hashlib.sha256()
    excluded_dirs = {"__pycache__", ".git", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
    for item in sorted(paths):
        path = root / item
        if not path.exists():
            raise FileNotFoundError(f"locked source path is absent: {path}")
        candidates = (
            sorted(
                p for p in path.rglob("*")
                if p.is_file()
                and not any(part in excluded_dirs for part in p.relative_to(path).parts)
                and p.suffix != ".pyc"
                and ".egg-info" not in p.parts
            )
            if path.is_dir() else [path]
        )
        for candidate in candidates:
            rel = candidate.relative_to(root).as_posix()
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            digest.update(candidate.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _git_revision(root: Path) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def source_lock(workspace: Path) -> dict[str, Any]:
    rows: dict[str, Any] = {}
    for key, cfg in SOURCES.items():
        source_root = workspace
        rows[key] = {
            "path": cfg["path"],
            "revision": _git_revision(source_root) if cfg["git"] else None,
            "content_sha256": _hash_files(source_root, cfg["paths"]),
            "hashed_paths": cfg["paths"],
        }
    return {"lock_version": 1, "sources": rows}


def verify_lock(workspace: Path, expected: dict[str, Any]) -> None:
    actual = source_lock(workspace)
    for key, row in actual["sources"].items():
        pinned = expected.get("sources", {}).get(key)
        if not pinned:
            raise ValueError(f"source lock is missing {key}")
        if pinned.get("path") != row["path"]:
            raise ValueError(f"source lock path changed for {key}")
        if pinned.get("revision") != row["revision"]:
            raise ValueError(
                f"source revision drift for {key}: locked={pinned.get('revision')!r}, current={row['revision']!r}; review and refresh the lock"
            )
        if pinned.get("content_sha256") != row["content_sha256"]:
            raise ValueError(f"source content drift for {key}; review and refresh the lock")


def _sigmarail_lineage(workspace: Path) -> dict[str, Any]:
    """Run the existing SigmaRail generator in a disposable copy, never in its checkout."""
    source = workspace
    with tempfile.TemporaryDirectory(prefix="sigmarail-spec-sql-") as temp:
        temp_root = Path(temp)
        shutil.copytree(source / "src/sigmarail/sql/schema", temp_root / "src/sigmarail/sql/schema")
        shutil.copy2(source / "src/sigmarail/sql/schema-manifest.json", temp_root / "src/sigmarail/sql/schema-manifest.json")
        (temp_root / "tools").mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "tools/generate_lineage_manifest.py", temp_root / "tools/generate_lineage_manifest.py")
        run = subprocess.run(
            [sys.executable, str(temp_root / "tools/generate_lineage_manifest.py")],
            cwd=temp_root,
            text=True,
            capture_output=True,
            check=False,
        )
        if run.returncode:
            raise RuntimeError(f"SigmaRail lineage generation failed:\n{run.stdout}\n{run.stderr}")
        return json.loads((temp_root / "spec/lineage-manifest.json").read_text(encoding="utf-8"))


def _annotation_json_schema(annotation: ast.expr | None) -> dict[str, Any]:
    """Translate the intentionally small annotation subset used by Studio MCP tools."""
    if annotation is None:
        return {}
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        arms = [_annotation_json_schema(annotation.left), _annotation_json_schema(annotation.right)]
        if any(arm.get("type") == "null" for arm in arms):
            return {"anyOf": arms}
        return {"anyOf": arms}
    if isinstance(annotation, ast.Constant) and annotation.value is None:
        return {"type": "null"}
    if isinstance(annotation, ast.Name):
        return {
            "str": {"type": "string"},
            "int": {"type": "integer"},
            "float": {"type": "number"},
            "bool": {"type": "boolean"},
            "Any": {},
        }.get(annotation.id, {})
    if isinstance(annotation, ast.Subscript):
        base = ast.unparse(annotation.value)
        inner = annotation.slice
        if base in ("list", "List", "Sequence"):
            return {"type": "array", "items": _annotation_json_schema(inner)}
        if base in ("dict", "Dict", "Mapping"):
            value_annotation = inner.elts[1] if isinstance(inner, ast.Tuple) and len(inner.elts) == 2 else None
            value_schema = _annotation_json_schema(value_annotation)
            if value_schema == {}:
                value_schema = True
            return {
                "type": "object",
                "additionalProperties": value_schema,
            }
        if base in ("Optional", "Union") and isinstance(inner, ast.Tuple):
            return {"anyOf": [_annotation_json_schema(item) for item in inner.elts]}
    if isinstance(annotation, ast.Tuple):
        return {"anyOf": [_annotation_json_schema(item) for item in annotation.elts]}
    return {}


def _studio_mcp_tools(workspace: Path, data_query_schema: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Generate MCP tool contracts from Studio's decorated function signatures and docs."""
    path = workspace / "studio/sigmarail_studio_mcp/server.py"
    module = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    tools: dict[str, list[dict[str, Any]]] = {domain: [] for domain in MCP_TOOL_DOMAINS}
    for node in ast.walk(module):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        tool_decorator = next(
            (decorator for decorator in node.decorator_list
             if isinstance(decorator, ast.Call)
             and isinstance(decorator.func, ast.Name)
             and decorator.func.id == "_tool"),
            None,
        )
        if tool_decorator is None or not tool_decorator.args or not isinstance(tool_decorator.args[0], ast.Constant):
            continue
        module_id = str(tool_decorator.args[0].value)
        # FastMCP skips the injected Context parameter from client-facing input schemas.
        args = [arg for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
                if arg.arg not in ("self", "cls", "ctx", "context")]
        domain = next(
            (domain for domain, prefixes in MCP_TOOL_DOMAINS.items()
             if node.name.startswith(prefixes)),
            None,
        )
        if domain is None:
            continue

        positional_defaults = [None] * (len(node.args.posonlyargs) + len(node.args.args) - len(node.args.defaults)) + list(node.args.defaults)
        defaults_by_name = {
            arg.arg: default for arg, default in zip(
                [*node.args.posonlyargs, *node.args.args], positional_defaults
            )
        }
        defaults_by_name.update(
            {arg.arg: default for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults)}
        )
        properties: dict[str, Any] = {}
        required: list[str] = []
        for arg in args:
            if arg.arg in ("self", "cls"):
                continue
            schema = (
                data_query_schema
                if arg.annotation is not None and ast.unparse(arg.annotation) == "core.DataQueryV1"
                else _annotation_json_schema(arg.annotation)
            )
            schema["title"] = arg.arg.replace("_", " ").title()
            properties[arg.arg] = schema
            if arg.arg not in defaults_by_name:
                required.append(arg.arg)

        input_schema: dict[str, Any] = {
            "type": "object",
            "title": f"{node.name}Arguments",
            "properties": properties,
        }
        if required:
            input_schema["required"] = required
        output_schema = _annotation_json_schema(node.returns)
        if output_schema.get("type") == "object":
            output_schema.setdefault("title", f"{node.name}DictOutput")
            if output_schema.get("additionalProperties") is True:
                output_schema["description"] = "Object result; return keys depend on the operation and runtime data."
        tools[domain].append(
            {
                "id": f"studio.mcp.tool.{node.name}",
                "name": node.name,
                "module": module_id,
                "description": ast.get_docstring(node) or "",
                "input_schema": input_schema,
                "output_schema": output_schema,
            }
        )
    for entries in tools.values():
        entries.sort(key=lambda item: item["name"])
    return tools


def _load_entities(workspace: Path) -> dict[str, dict[str, Any]]:
    try:
        import yaml
    except ImportError:
        return {}
    root = workspace / "src/sigmarail/sql/schema"
    result: dict[str, dict[str, Any]] = {}
    for path in sorted(root.glob("*.entities.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for item in doc.get("entities") or []:
            binds = item.get("binds") or {}
            table, column = binds.get("table"), binds.get("column")
            if table and column:
                result[f"{table}.{column}"] = {
                    key: item[key] for key in ("id", "title", "unit", "definition", "kind", "computability") if key in item
                }
    return result


def _declared_reads(reads: Any) -> dict[str, list[str]]:
    """``{source: [column, ...]}`` from a view's ``reads``; a ``{"columns": [...]}`` entry is its columns."""
    out: dict[str, list[str]] = {}
    for source, value in (reads or {}).items():
        columns = value.get("columns", []) if isinstance(value, dict) else value
        out[str(source)] = sorted({str(c) for c in columns or []})
    return dict(sorted(out.items()))


def _declared_key(sql: str, table: str) -> list[str]:
    """The columns of ``table``'s sort key, from its ``CREATE TABLE`` in ``sql``."""
    # Drop comments and quoted text together: each may hold the other's marks, or a semicolon.
    text = re.sub(r"--[^\n]*|'(?:''|\\.|[^'\\])*'", " ", sql)
    created = re.search(rf"(?is)CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?{re.escape(table)}`?[\s(][^;]*", text)
    order = re.findall(r"(?i)\)\s*ENGINE\b[^;]*?\bORDER\s+BY\s*(\([^()]*\)|[A-Za-z0-9_`]+)", created.group(0)) if created else []
    if len(order) != 1:
        raise ValueError(f"{table}: expected one ORDER BY of plain columns in its CREATE TABLE")
    return [item.strip().strip("`") for item in order[0].strip("()").split(",")]


def _transforms(workspace: Path, lineage: dict[str, Any]) -> dict[str, Any]:
    schema_root = workspace / "src/sigmarail/sql/schema"
    tables = {table["name"]: table for table in lineage.get("tables", [])}
    records: list[dict[str, Any]] = []
    view_head = re.compile(
        r"(?is)CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>`?xform_[A-Za-z0-9_]+`?)\s*(?:\((?P<columns>.*?)\)\s*)?COMMENT\s+'(?P<comment>(?:''|[^'])*)'\s*AS\b"
    )
    for path in sorted(schema_root.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        for match in view_head.finditer(sql):
            view = match.group("name").strip("`")
            meta = json.loads(match.group("comment").replace("''", "'"))
            target = str(meta["target"])
            table = tables.get(target)
            if table is None:
                raise ValueError(f"xform view {view} targets missing schema object {target}")
            # A view written without a column list still declares its sources and reads.
            declared = match.group("columns") or ""
            columns = [re.sub(r"--[^\n]*", "", item).strip().strip("`") for item in declared.split(",")]
            columns = [item for item in columns if item]
            records.append(
                {
                    "id": f"sigmarail.transform.{target}",
                    "view": view,
                    "target": target,
                    # The compiler joins two tables on the key both declare (ADR 0071 rule 4).
                    "key": _declared_key((workspace / table["schema_file"]).read_text(encoding="utf-8"), target),
                    "order": int(meta.get("order", 0)),
                    "inputs": sorted(set(meta.get("sources") or [])),
                    "outputs": columns,
                    "chunk_size": meta.get("chunk_size"),
                    # ADR 0068 rule 4 declarations, which ADR 0071 rule 5 walks column by column.
                    "reads": _declared_reads(meta.get("reads")),
                    "lookahead_sessions": meta.get("lookahead_sessions", 0),
                    "sql_file": path.relative_to(workspace).as_posix(),
                    "sql_sha256": hashlib.sha256(sql.encode("utf-8")).hexdigest(),
                    "lineage_roots": table.get("sharadar_roots", []),
                    "source_list_verified_by_sigmarail_generator": True,
                }
            )
    return {"version": 1, "transforms": sorted(records, key=lambda row: (row["order"], row["target"]))}


def _source_models(workspace: Path) -> dict[str, Any]:
    """Load source Pydantic models from the locked checkout and export JSON schemas."""
    sys.path[:0] = [
        str(ROOT / "src"),
        str(workspace / "src"),
    ]
    from pydantic import TypeAdapter
    from sigmarail_spec.data_query import DataQueryV1
    import sigmarail_spec.expr as expr
    from sigmarail_spec.expr import BoolExprItem, SpecExpr
    from sigmarail_spec.universe_query import UniverseQueryV1
    from sigmarail_spec.strategy import PipelineDocument

    classes: dict[str, type] = {}
    for value in vars(expr).values():
        fields = getattr(value, "model_fields", None)
        discriminator = fields.get("type") if fields else None
        name = getattr(discriminator, "default", None)
        if isinstance(name, str):
            classes[name] = value
    expressions = {
        "version": "C-SIGMARAIL-EXPR-V1",
        "boolean_schema": TypeAdapter(BoolExprItem).json_schema(),
        "spec_schema": TypeAdapter(SpecExpr).json_schema(),
        "nodes": [
            {
                "id": f"expression.node.{name}",
                "type": name,
                "fields": list(cls.model_fields),
                "summary": ((cls.__doc__ or "").strip().splitlines() or [""])[0],
            }
            for name, cls in sorted(classes.items())
        ],
        "limits": {"max_boolean_depth": expr.MAX_BOOL_DEPTH, "max_formula_depth": expr.MAX_FORMULA_DEPTH},
    }
    return {
        "expressions": expressions,
        "strategy": {
            "studio_authoring_schema": PipelineDocument.model_json_schema(),
            "universe_query_schema": UniverseQueryV1.model_json_schema(),
            "data_query_schema": DataQueryV1.model_json_schema(),
        },
        "mcp_tools": _studio_mcp_tools(workspace, DataQueryV1.model_json_schema()),
    }


def _field_catalog(lineage: dict[str, Any], entities: dict[str, Any]) -> dict[str, Any]:
    included = {table["name"]: table for table in lineage.get("tables", [])}
    fields: list[dict[str, Any]] = []
    for table_name, table in included.items():
        for col in table["columns"]:
            name = col["name"]
            fields.append({
                "id": col.get("id") or f"sigmarail.field.{table_name}.{name}.{name}",
                "name": name,
                "table": table_name,
                "column": name,
                "type": col["type"],
                "description": col.get("comment", ""),
                "sql": f"{table_name}.{name}",
                "lineage_roots": col.get("lineage_roots", []),
                "metadata": entities.get(f"{table_name}.{name}", {}),
            })
    return {"version": 1, "fields": sorted(fields, key=lambda row: (row["table"], row["name"]))}


FIELD_DOMAINS = {
    "price_technical": {
        "screener_price_tech_daily", "symbol_technical_features_daily",
        "screener_vcp_pivot_daily", "screener_stage_weekly_daily", "ticker_rvab_daily",
    },
    "fundamentals": {"screener_fundamentals_daily"},
    "institutional": {"screener_ownership_daily"},
}


def _served_examples() -> dict[str, bytes]:
    """ADR 0074: the manifest and each example it lists, copied as they are written."""
    source = ROOT / EXAMPLES
    listed = [entry["id"] for entry in json.loads((source / "manifest.json").read_text(encoding="utf-8"))["examples"]]
    return {f"{EXAMPLES}/{name}.json": (source / f"{name}.json").read_bytes() for name in ["manifest", *listed]}


def _served_methods() -> dict[str, bytes]:
    """ADR 0054 rule 5: every method in the catalog, copied as it is written."""
    return {f"{METHODS}/{path.name}": path.read_bytes() for path in sorted((ROOT / METHODS).glob("*.json"))}


def _render_documents(workspace: Path, lock: dict[str, Any]) -> dict[str, bytes]:
    lineage = _sigmarail_lineage(workspace)
    core_module = json.loads(
        (workspace / "src/sigmarail/spec/module-manifest.json").read_text(encoding="utf-8")
    )
    studio_modules = json.loads(
        (workspace / "studio/sigmarail_studio_mcp/data/module-catalog.json").read_text(encoding="utf-8")
    )
    module_schema = json.loads((ROOT / "spec/modules/module-manifest-v1.schema.json").read_text(encoding="utf-8"))
    entities = _load_entities(workspace)
    transforms = _transforms(workspace, lineage)
    models = _source_models(workspace)
    declared_studio_modules = {row["name"] for row in studio_modules["modules"]}
    emitted_studio_modules = {
        tool["module"] for tools in models["mcp_tools"].values() for tool in tools
    }
    if not emitted_studio_modules <= declared_studio_modules:
        raise ValueError(f"MCP tools reference undeclared Studio modules: {sorted(emitted_studio_modules - declared_studio_modules)}")
    fields = _field_catalog(lineage, entities)
    annotations_path = ROOT / "metadata/annotations.json"
    annotations_text = annotations_path.read_text(encoding="utf-8")
    annotations = json.loads(annotations_text)

    # Link derived transform outputs to the declared schema columns; this remains table-level
    # lineage because no claim of exact expression-level SQL provenance is made here.
    transform_by_target = {item["target"]: item for item in transforms["transforms"]}
    for table in lineage.get("tables", []):
        transform = transform_by_target.get(table["name"])
        if transform:
            table["transform_id"] = transform["id"]

    strategy = {
        "studio_authoring_schema": models["strategy"]["studio_authoring_schema"],
        "universe_query_schema": models["strategy"]["universe_query_schema"],
    }
    expressions_by_domain = {
        domain: {
            "version": models["expressions"]["version"],
            "domain": domain,
            "core_uri": "sigmarail-spec://v1/expressions/core",
            "scope": "Current consumer contract slice. SigmaRail SQL does not currently parse or evaluate this AST.",
            "field_ids": [field["id"] for field in fields["fields"] if field["table"] in domain_tables],
        }
        for domain, domain_tables in FIELD_DOMAINS.items()
    }
    data = {
        "lineage.json": lineage,
        "modules/core.json": core_module,
        "modules/studio.json": studio_modules,
        "modules/module-manifest-v1.schema.json": module_schema,
        "transforms.json": transforms,
        "fields.json": fields,
        "expressions.json": models["expressions"],
        **{
            f"fields/{domain}.json": {"version": 1, "domain": domain, "fields": [field for field in fields["fields"] if field["table"] in tables]}
            for domain, tables in FIELD_DOMAINS.items()
        },
        "fields/other.json": {"version": 1, "domain": "other", "fields": [field for field in fields["fields"] if field["table"] not in set().union(*FIELD_DOMAINS.values())]},
        **{f"expressions/{domain}.json": value for domain, value in expressions_by_domain.items()},
        "strategy/authoring.json": {
            "version": 1,
            "pipeline_document_schema": strategy["studio_authoring_schema"],
            "universe_query_schema": strategy["universe_query_schema"],
            "authoring_flow": ["PipelineDocument", "SigmaRailStrategyV1 with five fixed SigmaRail slots"],
        },
        "strategy/universe-query.json": strategy["universe_query_schema"],
        # ADR 0101: one decision session's timeline per decide value, authored in the package.
        "strategy/decision-timeline.json": importlib.import_module("sigmarail_spec.decision_timeline").decision_timelines(),
        "data/query-v1.json": models["strategy"]["data_query_schema"],
        "annotations.json": annotations,
        # ADR 0083: the glossary is authored at the package root and shipped as package data.
        "glossary.json": json.loads((ROOT / "glossary.json").read_text(encoding="utf-8")),
        "mcp/index.json": {
            "version": 1,
            "source": "sigmarail/studio/sigmarail_studio_mcp/server.py",
            "domains": {
                domain: {
                    "document_uri": f"sigmarail-spec://v1/mcp/tools/{domain}",
                    "tool_count": len(tools),
                    "tools": [tool["name"] for tool in tools],
                }
                for domain, tools in models["mcp_tools"].items()
            },
            "activation_catalog": "sigmarail-spec://v1/modules/studio",
            "default_modules": studio_modules["default_enabled"],
            "optional_modules": [row["name"] for row in studio_modules["modules"] if not row["default_enabled"]],
        },
        **{
            f"mcp/tools/{domain}.json": {
                "version": 1,
                "domain": domain,
                "tools": tools,
            }
            for domain, tools in models["mcp_tools"].items()
        },
    }
    index_rows = [
        ("index", "sigmarail-spec://v1/index", "Contract index", "index.json"),
        ("data.schema", "sigmarail-spec://v1/data/schema", "SigmaRail SQL schema and lineage", "lineage.json"),
        ("semantics.annotations", "sigmarail-spec://v1/semantics/annotations", "Reviewed semantic annotations", "annotations.json"),
        ("semantics.glossary", "sigmarail-spec://v1/semantics/glossary", "Glossary of strategy concepts", "glossary.json"),
        ("data.transforms", "sigmarail-spec://v1/data/transforms", "SigmaRail SQL transform catalog", "transforms.json"),
        ("data.fields", "sigmarail-spec://v1/data/fields", "SigmaRail queryable field catalog", "fields.json"),
        ("data.query", "sigmarail-spec://v1/data/query/v1", "Module-aware data query request schema", "data/query-v1.json"),
        ("modules.core", "sigmarail-spec://v1/modules/core", "Built-in SigmaRail core module manifest", "modules/core.json"),
        ("modules.studio", "sigmarail-spec://v1/modules/studio", "Studio module activation catalog", "modules/studio.json"),
        ("modules.schema", "sigmarail-spec://v1/modules/schema", "SigmaRail module manifest schema v1", "modules/module-manifest-v1.schema.json"),
        *((f"data.fields.{domain}", f"sigmarail-spec://v1/data/fields/{domain}", f"SigmaRail {domain.replace('_', ' ')} fields", f"fields/{domain}.json") for domain in (*FIELD_DOMAINS, "other")),
        ("expressions.core", "sigmarail-spec://v1/expressions/core", "Expression AST and semantics", "expressions.json"),
        *((f"expressions.{domain}", f"sigmarail-spec://v1/expressions/{domain}", f"Expression contract for {domain.replace('_', ' ')}", f"expressions/{domain}.json") for domain in FIELD_DOMAINS),
        ("strategy.authoring", "sigmarail-spec://v1/strategy/authoring", "Studio authoring contract", "strategy/authoring.json"),
        ("strategy.universe-query", "sigmarail-spec://v1/strategy/universe-query", "SigmaRail universe query schema", "strategy/universe-query.json"),
        ("strategy.decision-timeline", "sigmarail-spec://v1/strategy/decision-timeline", "Decision timeline by stage", "strategy/decision-timeline.json"),
        ("mcp.index", "sigmarail-spec://v1/mcp", "MCP tool catalog", "mcp/index.json"),
        *((f"mcp.tools.{domain}", f"sigmarail-spec://v1/mcp/tools/{domain}", f"MCP {domain.replace('_', ' ')} tools", f"mcp/tools/{domain}.json") for domain in MCP_TOOL_DOMAINS),
    ]
    descriptions = {
        "index": "Compact entry point with retrieval guidance for the versioned SigmaRail contract.",
        "data.schema": "Sharadar-only SigmaRail tables, columns, types, comments, and lineage.",
        "semantics.annotations": "Reviewed semantic annotations not derivable from source code.",
        "semantics.glossary": "Plain definitions of strategy concepts and run-result words, each with its records (ADR 0083).",
        "data.transforms": "Generated xform view targets, dependencies, outputs, and SQL provenance.",
        "data.fields": "Queryable SigmaRail fields matched to schema columns and current query mappings.",
        "data.query": "Versioned bounded query AST over registered module datasets and declared joins.",
        "modules.core": "SQL-generated module manifest for SigmaRail core datasets, fields, joins, and capabilities.",
        "modules.schema": "JSON Schema for installing and describing SigmaRail core and optional modules.",
        "expressions.core": "Canonical expression AST, JSON schemas, evaluation semantics, and limits.",
        "strategy.authoring": "Studio PipelineDocument and universe-query authoring schemas.",
        "strategy.universe-query": "SigmaRail universe query JSON schema.",
        "strategy.decision-timeline": (
            "One decision session per decide value, step by step for backtest, paper and live, with every paper "
            "difference and the record that allows it (ADR 0101)."
        ),
        "mcp.index": "Compact catalog of the SigmaRail-aligned MCP tool operations and their resource URIs.",
    }
    for domain in (*FIELD_DOMAINS, "other"):
        descriptions[f"data.fields.{domain}"] = f"SigmaRail {domain.replace('_', ' ')} field slice."
    for domain in FIELD_DOMAINS:
        descriptions[f"expressions.{domain}"] = (
            f"Expression core reference and field IDs for {domain.replace('_', ' ')}."
        )
    for domain in MCP_TOOL_DOMAINS:
        descriptions[f"mcp.tools.{domain}"] = (
            f"Generated MCP input and output schemas for the current {domain.replace('_', ' ')} tool surface."
        )
    documents = [
        {
            "id": row[0], "uri": row[1], "title": row[2], "path": row[3],
            "description": descriptions.get(row[0], row[2]),
        }
        for row in index_rows
    ]
    index = {
        "spec_id": "sigmarail-spec",
        "spec_version": "0.2.0",
        "description": "Compact index for SigmaRail data, expressions and Studio authoring.",
        "documents": documents,
        "retrieval_order": ["index", "modules.core", "data.schema", "data.fields", "data.query", "expressions.core", "strategy.authoring"],
        "retrieval_profiles": {
            "sharadar_query": ["index", "modules.core", "data.schema", "data.fields/{domain}", "data.query", "data.transforms", "mcp.tools.screening"],
            "strategy_authoring": [
                "index", "expressions.core", "data.fields/{domain}",
                "strategy.authoring",
                "mcp.tools.strategy_authoring",
            ],
        },
    }
    data["index.json"] = index
    provenance = {
        "version": 1,
        "sources": lock["sources"],
        "generator": {"path": "tools/build.py", "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        "runtime_provenance": json.loads((ROOT / "metadata/runtime-provenance.json").read_text(encoding="utf-8")),
        "annotations_sha256": hashlib.sha256(annotations_text.encode("utf-8")).hexdigest(),
    }
    data["provenance.json"] = provenance
    return {name: _canonical_bytes(value) for name, value in data.items()} | _served_examples() | _served_methods()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=REPO_ROOT, help="SigmaRail repository root")
    parser.add_argument("--check", action="store_true", help="Compare generated outputs without writing")
    parser.add_argument("--write-lock", action="store_true", help="Refresh pinned source revisions and digests")
    args = parser.parse_args(argv)
    workspace = args.workspace.resolve()
    lock = source_lock(workspace)
    if args.write_lock:
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOCK_PATH.write_bytes(_canonical_bytes(lock))
        print(f"Updated source lock: {LOCK_PATH.relative_to(ROOT)}")
        return 0
    expected_lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    verify_lock(workspace, expected_lock)
    outputs = _render_documents(workspace, expected_lock)
    mismatches: list[str] = []
    for name, body in sorted(outputs.items()):
        destination = OUTPUT_ROOT / name
        if args.check:
            if not destination.is_file() or destination.read_bytes() != body:
                mismatches.append(name)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(body)
    # An example dropped from the manifest, or a method removed from the catalog, must not stay in the package.
    for folder in (EXAMPLES, METHODS):
        for leftover in sorted((OUTPUT_ROOT / folder).glob("*.json")):
            name = f"{folder}/{leftover.name}"
            if name in outputs:
                continue
            if args.check:
                mismatches.append(name)
            else:
                leftover.unlink()
    if args.check:
        if mismatches:
            print("Generated artifacts are stale, missing or left over:")
            print("\n".join(f"  {name}" for name in mismatches))
            return 1
        print(f"Generated artifacts are current ({len(outputs)} files)")
        return 0
    print(f"Wrote {len(outputs)} generated documents to {OUTPUT_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
