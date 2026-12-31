"""Schema-bound, read-only queries over the SigmaRail core module and the module datasets that
optional data modules declare in their manifests."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from sigmarail_spec.data_query import (
    DataQueryV1,
    QueryAliasExpression,
    QueryArithmeticExpression,
    QueryComputedField,
    QueryFieldExpression,
    QueryLiteralExpression,
    QueryPredicate,
)
from sigmarail_spec.lang.screener import STOCK_ID, shipped_transforms

_SPEC_DIR = Path(__file__).resolve().parent / "spec"
_EXTENSIONS_DIR = Path(__file__).resolve().parent / "sql" / "extensions"
CORE_MODULE_ID = "sigmarail.core"
_IDENTIFIER = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_MAX_QUERY_LIMIT = 1000
_PUBLISHED_AFTER_DATE = (
    "This dataset's values are published after the date they are for, so an as-of date would return values"
    " not known on that date. Use start_date and end_date, and filter available_date to dates before your"
    " decision date."
)


# #604: the lineage manifest is about 1 MB and one screen compile looked it up hundreds of times,
# parsing the file each time (2.4 s of CPU for the template list). Each file is parsed once per
# version on disk. Callers read these documents and never change them.
_JSON_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def _read_json(name: str, base: Path | None = None) -> dict[str, Any]:
    path = (_SPEC_DIR if base is None else base) / name
    key = name if base is None else str(path)
    version = path.stat().st_mtime_ns
    cached = _JSON_CACHE.get(key)
    if cached is not None and cached[0] == version:
        return cached[1]
    document = json.loads(path.read_text(encoding="utf-8"))
    _JSON_CACHE[key] = (version, document)
    return document


def _core_tables() -> dict[str, dict[str, Any]]:
    return {row["name"]: row for row in _read_json("lineage-manifest.json")["tables"]}


def _module_manifest() -> dict[str, Any]:
    return _read_json("module-manifest.json")


def _datasets() -> dict[str, dict[str, Any]]:
    return {row["dataset_id"]: row for row in _module_manifest()["datasets"]}


def _extension_catalogs() -> dict[str, dict[str, Any]]:
    """Queryable datasets of the optional modules, keyed by module ID (``sigmarail.<module>``).

    A module offers a table to the query API only by listing it under ``datasets`` in its
    manifest, with the time key, as-of semantics, source IDs and a classification for every
    column; names and types come from the module's generated contract. Module datasets have
    no declared joins. A dataset whose values are published after the date they are for
    names the column holding the publication date as ``available_key`` (ADR 0120).
    """
    modules = _read_json("modules.json", _EXTENSIONS_DIR)["modules"]
    catalogs: dict[str, dict[str, Any]] = {}
    for module, entry in sorted(modules.items()):
        manifest = _read_json(f"{module}/{entry['manifest']}", _EXTENSIONS_DIR)
        declared = manifest.get("datasets") or []
        if not declared:
            continue
        contract = {row["name"]: row for row in _read_json(f"{module}/{entry['contract']}", _EXTENSIONS_DIR)["tables"]}
        module_id = f"sigmarail.{module}"
        datasets: dict[str, dict[str, Any]] = {}
        tables: dict[str, dict[str, Any]] = {}
        for item in declared:
            table = contract.get(item["table"])
            if table is None:
                raise RuntimeError(f"module {module!r} declares dataset table {item['table']!r} missing from its contract")
            available_key = item.get("available_key")
            if available_key is not None and all(column["name"] != available_key for column in table["columns"]):
                raise RuntimeError(
                    f"module {module!r} gives available_key {available_key!r}, which is not a column of {item['table']}"
                )
            classification = item["classification"]
            roots = list(item["source_ids"])
            columns = []
            for column in table["columns"]:
                kind = classification.get(column["name"])
                if kind is None:
                    raise RuntimeError(f"module {module!r} gives no classification for {item['table']}.{column['name']}")
                columns.append(
                    {
                        "id": f"sigmarail.field.{table['name']}.{column['name']}.{column['name']}",
                        "name": column["name"],
                        "type": column["type"],
                        "comment": column.get("comment", ""),
                        "classification": kind,
                        "lineage_roots": [] if kind == "operational_metadata" else roots,
                    }
                )
            dataset_id = f"{module_id}.{table['name']}"
            datasets[dataset_id] = {
                **{key: value for key, value in item.items() if key != "classification"},
                "dataset_id": dataset_id,
            }
            tables[table["name"]] = {
                "name": table["name"],
                "kind": table["kind"],
                "direct_inputs": [],
                "lineage_roots": roots,
                "columns": columns,
            }
        catalogs[module_id] = {"datasets": datasets, "tables": tables, "joins": []}
    return catalogs


def _catalog(module_id: str) -> dict[str, Any]:
    """Datasets, tables and declared joins one query module may read."""
    if module_id == CORE_MODULE_ID:
        return {"datasets": _datasets(), "tables": _core_tables(), "joins": _module_manifest()["joins"]}
    catalog = _extension_catalogs().get(module_id)
    if catalog is None:
        raise ValueError(f"unknown query module {module_id!r}")
    return catalog


def offered_columns(table: dict[str, Any]) -> list[dict[str, Any]]:
    """The columns of a declared table a person may read.

    ``permaticker`` is left out of a table keyed by it and the date: there it joins tables and is not
    a value (ADR 0071 rule 5). ``tickers`` keeps it, as the vendor's own field.
    """
    key = shipped_transforms().get(table["name"], {}).get("key", ())
    joins_only = {STOCK_ID} if {STOCK_ID, "date"} <= set(key) else set()
    return [column for column in table["columns"] if column["name"] not in joins_only]


def _table_roots(table: dict[str, Any]) -> list[str]:
    return table["sharadar_roots"] if "sharadar_roots" in table else table["lineage_roots"]


def list_datasets() -> dict[str, Any]:
    """Return compact table inventory and owning module IDs for MCP catalog use."""
    rows = []
    catalogs = {CORE_MODULE_ID: _catalog(CORE_MODULE_ID), **_extension_catalogs()}
    for module_id, catalog in catalogs.items():
        for dataset_id, item in sorted(catalog["datasets"].items()):
            table = catalog["tables"][item["table"]]
            rows.append(
                {
                    "module_id": module_id,
                    "dataset_id": dataset_id,
                    "table": item["table"],
                    "kind": table["kind"],
                    "frequency": item["frequency"],
                    "entity_grain": item["entity_grain"],
                    "column_count": len(offered_columns(table)),
                    "lineage_roots": _table_roots(table),
                }
            )
    return {"module_id": CORE_MODULE_ID, "count": len(rows), "datasets": rows}


def _find_dataset(dataset_id: str) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    for module_id, catalog in {CORE_MODULE_ID: _catalog(CORE_MODULE_ID), **_extension_catalogs()}.items():
        item = catalog["datasets"].get(dataset_id)
        if item is not None:
            return module_id, item, catalog["tables"]
    return None


def describe_dataset(dataset_id: str) -> dict[str, Any]:
    """Describe one core or module dataset and its SQL-generated columns/lineage."""
    found = _find_dataset(str(dataset_id).strip())
    if found is None:
        raise ValueError(f"unknown core dataset: {dataset_id!r}")
    module_id, item, tables = found
    table = tables.get(item["table"])
    if table is None:
        raise RuntimeError(f"{module_id} references missing SQL table {item['table']!r}")
    fields = [
        {
            "field_id": column["id"],
            "name": column["name"],
            "type": column["type"],
            "description": column.get("comment", ""),
            "classification": column["classification"],
            "lineage_roots": column["lineage_roots"],
        }
        for column in offered_columns(table)
    ]
    described = {
        "module_id": module_id,
        "dataset_id": dataset_id,
        "table": table["name"],
        "frequency": item["frequency"],
        "entity_grain": item["entity_grain"],
        "time_key": item["time_key"],
        "as_of_semantics": item["as_of_semantics"],
    }
    if "available_key" in item:
        described["available_key"] = item["available_key"]
    return {
        **described,
        "direct_inputs": table["direct_inputs"],
        "lineage_roots": _table_roots(table),
        "fields": fields,
    }


def explain_field(table_name: str, field_name: str) -> dict[str, Any]:
    """Explain a declared field using the SQL-generated table lineage manifest."""
    table = _core_tables().get(str(table_name).strip())
    if table is None:
        raise ValueError(f"unknown core table: {table_name!r}")
    field = next((row for row in table["columns"] if row["name"] == field_name), None)
    if field is None:
        raise ValueError(f"unknown field {field_name!r} on {table_name!r}")
    return {
        "table": table["name"],
        "schema_file": table["schema_file"],
        "direct_inputs": table["direct_inputs"],
        "table_lineage_roots": table["sharadar_roots"],
        "column_lineage_roots": field.get("lineage_roots", []),
        "column_lineage_method": field.get("lineage_method", ""),
        "column_lineage_basis": table.get("column_lineage_basis", ""),
        "field": {
            "field_id": field["id"],
            "name": field["name"],
            "type": field["type"],
            "description": field.get("comment", ""),
            "classification": field.get("classification", ""),
        },
    }


def _column_index() -> dict[str, tuple[str, str, dict[str, Any]]]:
    return _catalog_columns(_datasets(), _core_tables())


def _catalog_columns(
    datasets: dict[str, dict[str, Any]], tables: dict[str, dict[str, Any]]
) -> dict[str, tuple[str, str, dict[str, Any]]]:
    out: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for dataset_id, dataset in datasets.items():
        table = tables[dataset["table"]]
        for column in offered_columns(table):
            out[column["id"]] = (dataset_id, column["name"], column)
            # The physical name is accepted as a convenience only when unique
            # in the selected query datasets; resolution checks the join scope.
            out.setdefault(column["name"], (dataset_id, column["name"], column))
    return out


def _quote_identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid schema identifier {value!r}")
    return f"`{value}`"


def _is_numeric_type(value: str) -> bool:
    schema_type = value.strip()
    while schema_type.startswith(("Nullable(", "LowCardinality(")) and schema_type.endswith(")"):
        schema_type = schema_type[schema_type.index("(") + 1 : -1].strip()
    return bool(re.match(r"^(U?Int|Float|Decimal)", schema_type, re.IGNORECASE))


def _field_ref(
    reference: str,
    scope: set[str],
    columns: dict[str, tuple[str, str, dict[str, Any]]],
) -> tuple[str, str, dict[str, Any]]:
    item = columns.get(reference)
    if item is None or item[0] not in scope:
        raise ValueError(f"field {reference!r} is not available in the selected dataset scope")
    return item


def _compile_where(
    item: QueryPredicate,
    scope: set[str],
    aliases: dict[str, str],
    columns: dict[str, tuple[str, str, dict[str, Any]]],
    params: dict[str, Any],
    *,
    allowed_aliases: set[str] | None = None,
    field_outputs: dict[str, str] | None = None,
) -> str:
    if item.op == "all":
        return "(" + " AND ".join(_compile_where(x, scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs) for x in item.items) + ")"
    if item.op == "any":
        return "(" + " OR ".join(_compile_where(x, scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs) for x in item.items) + ")"
    if item.op == "not":
        return f"NOT ({_compile_where(item.item, scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs)})"
    if item.left is not None:
        left = _compile_expression(item.left, scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs)
        if item.op in {"is_null", "is_not_null"}:
            return f"isNull({left})" if item.op == "is_null" else f"isNotNull({left})"
        right = _compile_expression(item.right, scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs)
    else:
        if field_outputs is not None:
            output = field_outputs.get(item.field_id)
            if output is None:
                raise ValueError(f"post_where field {item.field_id!r} must be selected")
            left = _quote_identifier(output)
            if item.op in {"is_null", "is_not_null"}:
                return f"isNull({left})" if item.op == "is_null" else f"isNotNull({left})"
            parameter = f"p{len(params)}"
            params[parameter] = item.value
            right = f"%({parameter})s"
            operators = {"eq": "=", "neq": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
            return f"({left} {operators[item.op]} {right})"
        dataset_id, physical, _ = _field_ref(item.field_id, scope, columns)
        left = f"{aliases[dataset_id]}.{_quote_identifier(physical)}"
        if item.op in {"is_null", "is_not_null"}:
            return f"isNull({left})" if item.op == "is_null" else f"isNotNull({left})"
        parameter = f"p{len(params)}"
        params[parameter] = item.value
        right = f"%({parameter})s"
    if item.op in {"is_null", "is_not_null"}:
        return f"isNull({left})" if item.op == "is_null" else f"isNotNull({left})"
    operators = {"eq": "=", "neq": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    return f"({left} {operators[item.op]} {right})"


def _compile_expression(
    expression: Any,
    scope: set[str],
    aliases: dict[str, str],
    columns: dict[str, tuple[str, str, dict[str, Any]]],
    params: dict[str, Any],
    *,
    allowed_aliases: set[str] | None = None,
    field_outputs: dict[str, str] | None = None,
) -> str:
    if isinstance(expression, QueryFieldExpression):
        if field_outputs is not None:
            output = field_outputs.get(expression.field_id)
            if output is None:
                raise ValueError(f"post_where field {expression.field_id!r} must be selected")
            return _quote_identifier(output)
        dataset_id, physical, _ = _field_ref(expression.field_id, scope, columns)
        return f"{aliases[dataset_id]}.{_quote_identifier(physical)}"
    if isinstance(expression, QueryLiteralExpression):
        key = f"p{len(params)}"
        params[key] = expression.value
        return f"%({key})s"
    if isinstance(expression, QueryAliasExpression):
        if allowed_aliases is None or expression.alias not in allowed_aliases:
            raise ValueError(f"computed alias {expression.alias!r} is not available here")
        return _quote_identifier(expression.alias)
    if isinstance(expression, QueryArithmeticExpression):
        left = _compile_expression(expression.args[0], scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs)
        right = _compile_expression(expression.args[1], scope, aliases, columns, params, allowed_aliases=allowed_aliases, field_outputs=field_outputs)
        return f"({left} {expression.op} {right})"
    raise TypeError(f"unsupported query expression {type(expression).__name__}")


def compile_query(
    request: DataQueryV1 | dict[str, Any],
    *,
    total_limit: int | None = None,
    limit_per_date: int | None = None,
    include_ordering: bool = True,
    include_limits: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Validate IDs against the query module's catalog and compile bounded SELECT SQL."""
    query = request if isinstance(request, DataQueryV1) else DataQueryV1.model_validate(request)
    catalog = _catalog(query.module_id)
    datasets = catalog["datasets"]
    if query.dataset_id not in datasets:
        if query.module_id == CORE_MODULE_ID:
            raise ValueError(f"unknown core dataset {query.dataset_id!r}")
        raise ValueError(f"unknown dataset {query.dataset_id!r} in module {query.module_id!r}")

    relations = {row["id"]: row for row in catalog["joins"]}
    selected_datasets = [query.dataset_id]
    for join in query.joins:
        relation = relations.get(join.relationship_id)
        if relation is None or relation["from_dataset"] not in selected_datasets:
            raise ValueError(f"join {join.relationship_id!r} is not declared from the selected dataset scope")
        if relation["to_dataset"] in selected_datasets:
            raise ValueError(f"join {join.relationship_id!r} repeats a dataset")
        selected_datasets.append(relation["to_dataset"])

    aliases = {dataset_id: f"d{index}" for index, dataset_id in enumerate(selected_datasets)}
    allowed = set(selected_datasets)
    columns = _column_index() if query.module_id == CORE_MODULE_ID else _catalog_columns(datasets, catalog["tables"])
    params: dict[str, Any] = {}
    projections: list[str] = []
    result_names: set[str] = set()
    selected_outputs: dict[str, str] = {}
    for field in query.select:
        dataset_id, physical, _ = _field_ref(field.field_id, allowed, columns)
        output = field.alias or physical
        if output in result_names:
            raise ValueError(f"duplicate result field {output!r}; provide a unique alias")
        result_names.add(output)
        selected_outputs[field.field_id] = output
        selected_outputs.setdefault(physical, output)
        projections.append(f"{aliases[dataset_id]}.{_quote_identifier(physical)} AS {_quote_identifier(output)}")

    available_aliases: set[str] = set(result_names)
    for computed in query.computed:
        if computed.alias in result_names:
            raise ValueError(f"duplicate result field {computed.alias!r}")
        if computed.where is not None:
            expression_sql = _compile_where(
                computed.where, allowed, aliases, columns, params, allowed_aliases=available_aliases
            )
            expression_sql = f"toUInt8(ifNull(({expression_sql}), 0))"
        elif computed.expr is not None:
            expression_sql = _compile_expression(
                computed.expr, allowed, aliases, columns, params, allowed_aliases=available_aliases
            )
        elif computed.sum_aliases is not None:
            expression_sql = "(" + " + ".join(_quote_identifier(name) for name in computed.sum_aliases) + ")"
        elif computed.mean_available is not None:
            fields = []
            for field_id in computed.mean_available:
                _, _, column = _field_ref(field_id, allowed, columns)
                if not _is_numeric_type(str(column.get("type", ""))):
                    raise ValueError(f"mean_available field {field_id!r} must have a numeric schema type")
                fields.append(
                    _compile_expression(QueryFieldExpression(field_id=field_id), allowed, aliases, columns, params)
                )
            numerator = " + ".join(f"toFloat64(ifNull({field}, 0))" for field in fields)
            denominator = " + ".join(f"toUInt32(isNotNull({field}))" for field in fields)
            expression_sql = f"if(({denominator}) = 0, NULL, ({numerator}) / ({denominator}))"
        else:
            raise ValueError(f"computed field {computed.alias!r} has no expression")
        projections.append(f"{expression_sql} AS {_quote_identifier(computed.alias)}")
        result_names.add(computed.alias)
        available_aliases.add(computed.alias)

    first = datasets[query.dataset_id]
    # ClickHouse expects the alias before the FINAL modifier (``table AS d0 FINAL``).
    from_sql = f"{_quote_identifier(first['table'])} AS {aliases[query.dataset_id]} FINAL"
    for join in query.joins:
        relation = relations[join.relationship_id]
        target_id = relation["to_dataset"]
        target = datasets[target_id]
        join_terms = []
        for key in relation["keys"]:
            left_id = relation["from_dataset"]
            join_terms.append(
                f"{aliases[left_id]}.{_quote_identifier(key['from'])} = "
                f"{aliases[target_id]}.{_quote_identifier(key['to'])}"
            )
        join_type = relation.get("join_type", "left_any").upper().replace("_", " ")
        if join_type not in {"LEFT ANY", "INNER"}:
            raise ValueError(f"unsupported declared core join type {join_type!r}")
        from_sql += (
            f" {join_type} JOIN {_quote_identifier(target['table'])} AS {aliases[target_id]} FINAL"
            f" ON {' AND '.join(join_terms)}"
        )

    predicates: list[str] = []
    if query.as_of_date and first.get("available_key"):
        # ADR 0120: the value for a date is published after the close of its available_date.
        raise ValueError(_PUBLISHED_AFTER_DATE)
    if query.as_of_date or query.start_date:
        time_key = first.get("time_key")
        if not time_key or first.get("as_of_semantics") == "unspecified":
            raise ValueError("this dataset has no reviewed as-of semantics; filter its time field explicitly")
        time_column = f"{aliases[query.dataset_id]}.{_quote_identifier(time_key)}"
        if query.as_of_date:
            params["as_of_date"] = query.as_of_date.isoformat()
            predicates.append(f"{time_column} = toDate(%(as_of_date)s)")
        else:
            params["start_date"] = query.start_date.isoformat()
            params["end_date"] = query.end_date.isoformat()
            predicates.append(f"{time_column} BETWEEN toDate(%(start_date)s) AND toDate(%(end_date)s)")
    if query.where is not None:
        predicates.append(_compile_where(query.where, allowed, aliases, columns, params))
    if not predicates:
        raise ValueError("a core query needs an as-of/date range or a filter to bound the read")

    sql = f"SELECT {', '.join(projections)} FROM {from_sql} WHERE {' AND '.join(predicates)}"
    if query.post_where is not None:
        post = _compile_where(
            query.post_where,
            allowed,
            aliases,
            columns,
            params,
            allowed_aliases=available_aliases,
            field_outputs=selected_outputs,
        )
        sql = f"SELECT * FROM ({sql}) AS q WHERE {post}"
    order: list[str] = []
    for item in query.order_by:
        if item.expr is not None:
            expression_sql = _compile_expression(
                item.expr,
                allowed,
                aliases,
                columns,
                params,
                allowed_aliases=available_aliases,
                field_outputs=selected_outputs if query.post_where is not None else None,
            )
        else:
            dataset_id, physical, _ = _field_ref(item.field_id, allowed, columns)
            if query.post_where is not None:
                output = selected_outputs.get(item.field_id) or selected_outputs.get(physical)
                if output is None:
                    raise ValueError("post_where queries may order by selected fields or computed aliases only")
                expression_sql = _quote_identifier(output)
            else:
                expression_sql = f"{aliases[dataset_id]}.{_quote_identifier(physical)}"
        order.append(f"{expression_sql} {item.direction.upper()}")
    if order and include_ordering:
        sql += " ORDER BY " + ", ".join(order)
    if include_limits:
        limit = min(total_limit if total_limit is not None else query.limit, 500_000 if total_limit is not None else _MAX_QUERY_LIMIT)
        if limit_per_date is not None:
            if not 1 <= limit_per_date <= 5000:
                raise ValueError("limit_per_date must be between 1 and 5000")
            sql += f" LIMIT {limit_per_date} BY {_quote_identifier('date')} LIMIT {limit}"
        else:
            sql += f" LIMIT {limit}"
    return sql, params


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def query_dataset(
    request: DataQueryV1 | dict[str, Any],
    client: Any | None = None,
    *,
    total_limit: int | None = None,
    limit_per_date: int | None = None,
) -> dict[str, Any]:
    """Execute a parameterized SELECT through ClickHouse's query-only client method."""
    try:
        query = request if isinstance(request, DataQueryV1) else DataQueryV1.model_validate(request)
    except ValidationError as exc:
        return {
            "error": str(exc),
            "code": "invalid_query",
            "error_code": "INVALID_SPEC",
            "action": "Correct the DataQueryV1 fields using sigmarail_core_query_schema, then retry.",
        }
    try:
        sql, params = compile_query(query, total_limit=total_limit, limit_per_date=limit_per_date)
    except (TypeError, ValueError) as exc:
        return {
            "error": str(exc),
            "code": "invalid_query",
            "error_code": "INVALID_SPEC",
            "action": "Correct the DataQueryV1 fields using sigmarail_core_query_schema, then retry.",
        }
    try:
        if client is None:
            from sigmarail.database import get_client

            client = get_client()
        result = client.query(sql, parameters=params)
        rows = [
            {name: _json_value(value) for name, value in zip(result.column_names, row)}
            for row in result.result_rows
        ]
        query_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        return {
            "module_id": query.module_id,
            "dataset_id": query.dataset_id,
            "query_hash": query_hash,
            "columns": list(result.column_names),
            "row_count": len(rows),
            "rows": rows,
            "limit": query.limit,
        }
    except Exception:  # returned as MCP/API envelope; no mutation method is called
        import logging

        logging.getLogger(__name__).exception("SigmaRail core data query failed")
        return {
            "error": "The SigmaRail data query could not be completed.",
            "code": "query_failed",
            "error_code": "QUERY_FAILED",
            "action": (
                "Check sigmarail_readiness. If the data service is available, inspect the query "
                "and retry only after correcting its inputs."
            ),
        }
