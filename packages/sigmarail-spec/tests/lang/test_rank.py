"""The cross-sectional rank node (ADR 0034)."""

from sigmarail_spec.lang import FieldCatalog, FieldSpec, check_expr, check_query, parse_expr, parse_query

CATALOG = FieldCatalog([
    FieldSpec("row", "ticker", "string"), FieldSpec("row", "rs_rating", "number"),
    FieldSpec("row", "sector", "string"),
])
REF = lambda f: {"type": "ref", "ns": "row", "field": f}  # noqa: E731
RANK = {"type": "rank", "of": REF("rs_rating"), "direction": "desc", "within": REF("sector")}


def query(**over):
    q = {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": REF("ticker"), "rs_pct": RANK}}
    q.update(over)
    return parse_query(q)


def codes(diags):
    return sorted({d.code for d in diags})


def test_rank_is_allowed_in_query_fields_and_order_by():
    assert check_query(query(order_by=[{"expr": RANK, "direction": "desc"}]), CATALOG) == []


def test_rank_is_not_allowed_in_where():
    where = {"type": "gte", "left": RANK, "right": {"type": "lit", "value": 0.8}}
    assert codes(check_query(query(where=where), CATALOG)) == ["rank_in_where"]


def test_rank_is_sql_only_so_rules_read_the_field():
    assert codes(check_expr(parse_expr(RANK), CATALOG, namespaces={"row"}, backend="python")) == ["rank_sql_only"]


def test_rank_of_a_rank_and_of_text_are_rejected():
    nested = dict(RANK, of=RANK)
    assert codes(check_expr(parse_expr(nested), CATALOG, namespaces={"row"}, backend="sql")) == ["nested_rank"]
    text = dict(RANK, of=REF("ticker"))
    assert codes(check_expr(parse_expr(text), CATALOG, namespaces={"row"}, backend="sql")) == ["type_mismatch"]


def test_rank_describes_itself():
    assert parse_expr(RANK).describe() == "the percentile rank of rs_rating (highest = 1) within sector"
