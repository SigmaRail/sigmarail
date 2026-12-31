"""Compare the SQL two versions of the code compile for the same screener queries (#1682).

    PYTHONPATH=src:packages/sigmarail-spec/src python scripts/compare-compiled-statements.py [BASE] [NEW]

BASE is a commit; it defaults to the last one before queries could read component tables. NEW is
another commit, or this checkout when it is left out. The queries are this checkout's, the same
for both sides:

* every version 3 screener query inside a JSON file the repository tracks;
* the queries of ``tests/test_screen_range_sql.py``;
* for each screener field, one query that returns it and orders by it;
* five queries with look-backs, ``as_raw`` and a rank within a sector.

Each is compiled by each side's own code into its five statements (one day, held stocks on a day, a
range's members, a range's columns, held stocks over a range), with every parameter given a fixed
value. A statement is the same when its text and its bound values are; a query a side refuses is
compared by the refusal's text. It prints the counts and each difference, and exits 1 when there is
one. It reads no database.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: The last commit before the component joins.
BEFORE_COMPONENTS = "240d4ef9"
SOURCES = ("src", "packages/sigmarail-spec/src")
START, END, TICKERS = date(2024, 1, 1), date(2024, 3, 1), ["AAA", "BBB"]
#: Every parameter reads 20, except the look-back length.
PARAMS = {"n": 4}


def ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def screener_query(**parts):
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}, **parts}


def _written_queries():
    def lag(field, n):
        return {"type": "lag", "of": ref(field), "sessions": lit(n)}

    def window(field, n, fn):
        return {"type": "window", "fn": fn, "of": ref(field), "sessions": lit(n)}

    def above(left, right):
        return {"type": "gt", "left": left, "right": right}

    def every(*items):
        return {"type": "all", "items": list(items)}

    strong = above(ref("rs_rating"), lit(70))
    counted = {"type": "count", "when": above(ref("close"), lag("closeunadj", 1)), "sessions": ref("n", "param")}
    ranked = {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc", "within": ref("sector")}
    return [
        screener_query(where=every(above(ref("close"), lag("close", 5)), strong)),
        screener_query(where=every(above(ref("close"), ref("sma50d")),
                                   {"type": "lte", "left": lag("close", 1), "right": lag("sma50d", 1)}, strong)),
        screener_query(where=above(ref("closeadj"), window("high", 20, "max")),
                       order_by=[{"expr": window("rs_rating", 10, "mean"), "direction": "desc"}], limit=lit(5)),
        screener_query(fields={"ticker": ref("ticker"), "c": counted,
                               "raw": {"type": "as_raw", "of": window("low", 10, "min")}},
                       where=above(ref("marketcap"), lit(1))),
        screener_query(fields={"ticker": ref("ticker"), "raw": {"type": "as_raw", "of": ref("closeadj")}, "k": ranked},
                       where=every(above(ref("adv20_dollar"), lit(5)),
                                   {"type": "eq", "left": ref("security_type"), "right": lit("common_stock")})),
    ]


def screener_queries(found: object) -> list[dict]:
    """Every screener query inside a JSON value."""
    if isinstance(found, dict):
        own = [found] if found.get("type") == "query" and found.get("from") == "screener" else []
        return own + [q for value in found.values() for q in screener_queries(value)]
    return [q for value in found for q in screener_queries(value)] if isinstance(found, list) else []


def collect() -> dict[str, dict]:
    """This checkout's queries, by their JSON text."""
    from sigmarail_spec.lang.screener import screener_field_tables

    queries = _written_queries()
    queries += [screener_query(fields={"ticker": ref("ticker"), "x": ref(field)},
                               order_by=[{"expr": ref(field), "direction": "desc"}], limit=lit(9))
                for field in screener_field_tables()]
    spec = importlib.util.spec_from_file_location("range_queries", REPO / "tests" / "test_screen_range_sql.py")
    tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tests)
    queries += screener_queries([query for query, _ in tests.QUERIES.values()])
    for name in _git("ls-files", "-z", "*.json").decode().split("\0"):
        try:
            queries += screener_queries(json.loads((REPO / name).read_text(encoding="utf-8"))) if name else []
        except (OSError, ValueError):
            continue  # a template or a deleted file: no query document
    return {json.dumps(q, sort_keys=True): q for q in queries}


def _param_values(found: object) -> dict[str, object]:
    if isinstance(found, dict):
        own = {found["field"]: PARAMS.get(found["field"], 20)} if found.get("type") == "ref" and found.get("ns") == "param" else {}
        return {**own, **{k: v for value in found.values() for k, v in _param_values(value).items()}}
    return {k: v for value in found for k, v in _param_values(value).items()} if isinstance(found, list) else {}


def compile_all(queries: dict[str, dict]) -> dict[str, dict[str, list]]:
    """``query -> statement -> [text, values]``, or ``["refused", reason]``, by the code on the path."""
    from sigmarail_spec.lang import parse_query

    from sigmarail.lang.query_range_sql import held_rows_range_to_sql, query_range_columns_sql, query_range_to_sql
    from sigmarail.lang.query_sql import held_rows_to_sql, query_to_sql

    kinds = {
        "one day": lambda q, p: query_to_sql(q, as_of=END, params=p),
        "held, one day": lambda q, p: held_rows_to_sql(q, as_of=END, tickers=TICKERS, params=p),
        "range members": lambda q, p: query_range_to_sql(q, start=START, end=END, params=p),
        "range columns": lambda q, p: query_range_columns_sql(q, dict(q.fields), start=START, end=END, params=p),
        "held, range": lambda q, p: held_rows_range_to_sql(q, start=START, end=END, tickers=TICKERS, params=p),
    }
    out: dict[str, dict[str, list]] = {}
    for key, document in queries.items():
        params, out[key] = _param_values(document), {}
        for kind, statement in kinds.items():
            try:
                sql, values = statement(parse_query(document), params)
                out[key][kind] = [sql, json.loads(json.dumps(values, default=str))]
            except Exception as exc:  # a refusal is compared too
                out[key][kind] = ["refused", f"{type(exc).__name__}: {exc}"]
    return out


def differences(before: dict, after: dict) -> list[tuple[str, str, list, list]]:
    """``(query, statement, before, after)`` for each statement that isn't the same."""
    return [(key, kind, was, after[key][kind]) for key, kinds in before.items() for kind, was in kinds.items()
            if was != after[key][kind]]


def _git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True).stdout


def _compiled_by(commit: str | None, queries: Path, scratch: Path) -> dict:
    """The statements ``commit``'s code compiles, in a process that can import nothing newer."""
    tree = REPO
    if commit is not None:
        tree = scratch / commit
        with tarfile.open(fileobj=io.BytesIO(_git("archive", commit, *SOURCES))) as archive:
            archive.extractall(tree, filter="data")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(str(tree / s) for s in SOURCES)}
    done = subprocess.run([sys.executable, __file__, "--compile", str(queries), str(tree)], env=env, cwd=scratch,
                          check=True, stdout=subprocess.PIPE)
    return json.loads(done.stdout)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--compile"]:
        import sigmarail_spec

        import sigmarail

        for package in (sigmarail, sigmarail_spec):  # an installed copy must not answer for the commit
            if not Path(package.__file__).resolve().is_relative_to(Path(argv[2]).resolve()):
                raise SystemExit(f"{package.__name__} was imported from {package.__file__}, not {argv[2]}")
        json.dump(compile_all(json.loads(Path(argv[1]).read_text(encoding="utf-8"))), sys.stdout)
        return 0
    base, new = (argv + [None, None])[:2]
    base = base or BEFORE_COMPONENTS
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        queries = scratch / "queries.json"
        queries.write_text(json.dumps(collect()), encoding="utf-8")
        before, after = _compiled_by(base, queries, scratch), _compiled_by(new, queries, scratch)
    changed = differences(before, after)
    for key, kind, was, now in changed:
        print(f"DIFFERENT {kind}: {key}\n  {base}: {was}\n  {new or 'this checkout'}: {now}")
    statements = [s for kinds in before.values() for s in kinds.values()]
    refused = sum(s[0] == "refused" for s in statements)
    print(f"{len(before)} queries, {len(statements)} statements ({refused} refused by {base}), {len(changed)} different")
    return 1 if changed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
