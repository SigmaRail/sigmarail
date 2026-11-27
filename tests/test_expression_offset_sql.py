from __future__ import annotations

from sigmarail.features.ir import sigmarail_bool_expr as compiler
from sigmarail_spec import parse_bool_expr


def test_positive_expression_offset_lowers_to_prior_trading_bar(monkeypatch) -> None:
    monkeypatch.setattr(compiler, "_col_sql", lambda _name: ("px.close", "px"))
    expression = parse_bool_expr({
        "type": "gte",
        "left": {"type": "col", "name": "close", "offset": 2},
        "right": {"type": "lit", "value": 100},
    })
    parameters: dict[str, object] = {}

    sql = compiler.compile_bool_expr_sql(expression, parameters)

    assert "px2.date < px.date" in sql
    assert "ORDER BY px2.date DESC LIMIT 1 OFFSET 1" in sql
    assert "INTERVAL" not in sql
    assert parameters  # the numeric literal remains parameterized
