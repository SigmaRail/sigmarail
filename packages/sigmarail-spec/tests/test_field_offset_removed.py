"""The field offset was removed (#369): a stored 0 still reads; anything else is an error."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from sigmarail_spec.data_query import QueryFieldExpression
from sigmarail_spec.expr import ColRef as ExprColRef
from sigmarail_spec.universe_query import ColRef as UniverseColRef


@pytest.mark.parametrize("model", [ExprColRef, UniverseColRef])
def test_col_reads_a_stored_zero_offset_and_drops_it(model) -> None:
    col = model.model_validate({"type": "col", "name": "close", "offset": 0})
    assert col.model_dump() == {"type": "col", "name": "close"}
    assert "offset" not in model.model_json_schema()["properties"]


@pytest.mark.parametrize("model", [ExprColRef, UniverseColRef])
@pytest.mark.parametrize("offset", [-1, 1, 5, True])
def test_col_rejects_any_other_offset_and_points_to_lag(model, offset) -> None:
    with pytest.raises(ValidationError, match=r"offsets were removed; use lag\(field, n\)"):
        model.model_validate({"type": "col", "name": "close", "offset": offset})


def test_core_query_field_has_no_offset() -> None:
    assert QueryFieldExpression.model_validate({"field_id": "price.close", "offset": 0}).model_dump() == {
        "type": "field",
        "field_id": "price.close",
    }
    assert "offset" not in QueryFieldExpression.model_json_schema()["properties"]
    with pytest.raises(ValidationError, match="offsets were removed"):
        QueryFieldExpression.model_validate({"field_id": "price.close", "offset": -21})
