"""Python and ClickHouse must agree on every expression, including unknown values (ADR 0003, 0010).

Runs with ``pytest --sigmarail-clickhouse``. Rows are synthetic literals in a ``values()``
table function; nothing is read from or written to any table.
"""

from __future__ import annotations

import math
import random

import pytest
from sigmarail_spec.lang import UNKNOWN, evaluate, parse_expr
from sqlglot import exp

from sigmarail.lang import SqlParams, lower

NUMBER_FIELDS = ("a", "b", "c")
ROWS = [
    # a,    b,    c,     s,     t
    (1.0, 2.0, 0.0, "x", True),
    (-3.5, None, 4.0, "y", False),
    (None, None, None, None, None),
    (0.0, 0.0, -1.0, "z", True),
    (2.5, -2.5, None, "x", None),
    (10.0, 3.0, 3.0, None, False),
    (None, 7.0, -7.0, "y", True),
]
NUMBER_LITERALS = (0, 1, -1, 2.5, 3)


def ref(field: str) -> dict:
    return {"type": "ref", "ns": "row", "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def number(rng: random.Random, depth: int) -> dict:
    if depth <= 0 or rng.random() < 0.3:
        return ref(rng.choice(NUMBER_FIELDS)) if rng.random() < 0.7 else lit(rng.choice(NUMBER_LITERALS))
    kind = rng.choice(["add", "sub", "mul", "div", "min", "max", "abs", "pow", "coalesce", "if"])
    if kind in ("add", "sub", "mul", "div"):
        return {"type": kind, "left": number(rng, depth - 1), "right": number(rng, depth - 1)}
    if kind in ("min", "max", "coalesce"):
        return {"type": kind, "args": [number(rng, depth - 1) for _ in range(rng.randint(2, 3))]}
    if kind == "abs":
        return {"type": "abs", "arg": number(rng, depth - 1)}
    if kind == "pow":  # ADR 0046: negative bases with fractional exponents are UNKNOWN on both sides
        return {"type": "pow", "base": number(rng, depth - 1), "exponent": lit(rng.choice([0.5, 2, -1, 1.5, 0]))}
    return {"type": "if", "when": boolean(rng, depth - 1), "then": number(rng, depth - 1),
            "otherwise": number(rng, depth - 1)}


def boolean(rng: random.Random, depth: int) -> dict:
    if depth <= 0 or rng.random() < 0.25:
        choice = rng.random()
        if choice < 0.6:
            return {"type": rng.choice(["gt", "gte", "lt", "lte", "eq", "neq"]),
                    "left": number(rng, 0), "right": number(rng, 0)}
        if choice < 0.75:
            return {"type": rng.choice(["eq", "neq"]), "left": ref("s"), "right": lit(rng.choice(["x", "y"]))}
        if choice < 0.9:
            return ref("t")
        return lit(rng.choice([True, False]))
    kind = rng.choice(["cmp", "all", "any", "not", "in_s", "in_a", "is_known"])
    if kind == "cmp":
        return {"type": rng.choice(["gt", "gte", "lt", "lte", "eq", "neq"]),
                "left": number(rng, depth - 1), "right": number(rng, depth - 1)}
    if kind in ("all", "any"):
        return {"type": kind, "items": [boolean(rng, depth - 1) for _ in range(rng.randint(1, 3))]}
    if kind == "not":
        return {"type": "not", "item": boolean(rng, depth - 1)}
    if kind == "in_s":
        return {"type": "in", "value": ref("s"), "items": ["x", "z"]}
    if kind == "in_a":
        return {"type": "in", "value": number(rng, depth - 1), "items": [0, 1, 2.5]}
    return {"type": "is_known", "arg": number(rng, depth - 1)}


def expressions() -> list[dict]:
    rng = random.Random(20261128)
    fixed = [
        {"type": "not", "item": {"type": "gt", "left": ref("a"), "right": ref("b")}},
        {"type": "div", "left": ref("a"), "right": ref("c")},
        {"type": "all", "items": [ref("t"), {"type": "gt", "left": ref("a"), "right": lit(0)}]},
        {"type": "any", "items": [ref("t"), {"type": "gt", "left": ref("a"), "right": lit(0)}]},
        {"type": "if", "when": ref("t"), "then": ref("a"), "otherwise": ref("b")},
        {"type": "in", "value": ref("s"), "items": ["x"]},
        # (b × c) - a is -0.0 on row 3; ClickHouse IN would not match it to 0.
        {"type": "in", "value": {"type": "sub", "left": {"type": "mul", "left": ref("b"), "right": ref("c")},
                                 "right": ref("a")}, "items": [0, 1, 2.5]},
    ]
    generated = [boolean(rng, 3) if i % 2 else number(rng, 3) for i in range(300)]
    return fixed + generated


def _sql_value(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return "'" + v + "'"
    return repr(float(v))


def _same(py, ch) -> bool:
    if py is UNKNOWN:
        return ch is None
    if ch is None:
        return False
    if isinstance(py, bool):
        return bool(ch) is py
    if isinstance(py, (int, float)):
        return math.isclose(float(py), float(ch), rel_tol=1e-9, abs_tol=1e-9)
    return py == ch


@pytest.fixture(scope="module")
def ch_client(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("requires --sigmarail-clickhouse")
    import time

    import clickhouse_connect

    deadline = time.monotonic() + 60
    while True:
        try:
            client = clickhouse_connect.get_client(
                host=sigmarail_clickhouse_service["host"], port=sigmarail_clickhouse_service["http_port"],
                username="default", password="",
            )
            client.command("SELECT 1")
            return client
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def test_python_and_clickhouse_agree(ch_client):
    nodes = [parse_expr(d) for d in expressions()]
    params = SqlParams()
    columns = []
    for i, node in enumerate(nodes):
        tree, _ = lower(node, column=lambda r: exp.column(r.field), params=params)
        columns.append(f"{tree.sql(dialect='clickhouse')} AS r{i}")
    rows = ", ".join(f"({i}, " + ", ".join(_sql_value(v) for v in row) + ")" for i, row in enumerate(ROWS))
    structure = "id UInt32, a Nullable(Float64), b Nullable(Float64), c Nullable(Float64), s Nullable(String), t Nullable(Bool)"
    query = f"SELECT {', '.join(columns)} FROM values('{structure}', {rows}) ORDER BY id"
    result = ch_client.query(query, parameters=params.values).result_rows

    mismatches = []
    for r, row in enumerate(ROWS):
        values = {("row", k): v for k, v in zip(("a", "b", "c", "s", "t"), row)}
        for i, node in enumerate(nodes):
            py = evaluate(node, values)
            if not _same(py, result[r][i]):
                mismatches.append((r, node.describe(), py, result[r][i]))
    assert not mismatches, f"{len(mismatches)} mismatches, first: {mismatches[:5]}"
