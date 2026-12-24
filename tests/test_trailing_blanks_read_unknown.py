"""A trailing-year figure the source left blank reads unknown, not 0 (ADR 0139).

Synthetic SF1 rows go through the transforms as a populate run applies them: the ``art`` and
``mrt`` views, the ranks in ``mrt_derived`` and ``art_derived_restated``, and the ratings. Every
field has a blank that reads unknown beside a filed zero that stays 0, and a non-zero value
beside a blank marker that is served as stored.

The SQL runs in ``clickhouse local`` when the binary is installed, and on the test container
with ``pytest --sigmarail-clickhouse``: the same checks on both.
"""
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
from typing import Callable

import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform
from tests.support.fundamentals_local import SCHEMA
from tests.support.ticker_gate import gate_sql, gate_write_sql, raw_table_ddl

ART_FILE, MRT_FILE = "174-schema-art.sql", "13-schema-mrt.sql"
PERIOD, FILED_ON, DAY = "2024-03-31", "2024-05-01", "2024-06-03"
CHUNK = {"chunk_start_date": "2024-01-01", "chunk_end_date": "2024-12-31"}

#: The value columns both tables serve, as the views name them.
FIELDS = (
    "roa", "roe", "roic", "revenue", "ebit", "netinccmn", "assetsavg", "equityavg", "invcapavg",
    "currentratio", "de", "grossmargin", "netmargin", "gp", "ebitda", "epsdil", "fcf", "ncfo",
    "capex", "depamor", "fxusd", "capex_abs",
)

#: A company that filed everything: 1,000,000 of sales, 400,000 gross profit, 100,000 profit on
#: 100,000 shares (1.00 a share), 30,000 depreciation, 120,000 operating cash flow less 40,000
#: capital spending. ``None`` is a NULL in one of SF1's Nullable dollar columns.
FILED: dict[str, float | None] = {
    "revenue": 1_000_000.0, "revenueusd": 1_000_000.0, "cor": 600_000.0, "gp": 400_000.0,
    "grossmargin": 0.4, "netinccmn": 100_000.0, "netinccmnusd": 100_000.0, "netmargin": 0.1,
    "ebit": 150_000.0, "ebitusd": 150_000.0, "ebitda": 180_000.0, "ebitdausd": 180_000.0, "depamor": 30_000.0,
    "epsdil": 1.0, "shareswadil": 100_000.0, "shareswa": 100_000.0, "sharefactor": 1.0,
    "roe": 0.2, "roa": 0.1, "roic": 0.15,
    "equityavg": 500_000.0, "assetsavg": 1_000_000.0, "invcapavg": 1_000_000.0,
    "equity": 500_000.0, "equityusd": 500_000.0, "de": 0.5, "assets": 1_000_000.0,
    "ncfo": 120_000.0, "ncfi": -50_000.0, "ncff": -20_000.0, "capex": -40_000.0, "fcf": 80_000.0,
    "currentratio": 1.5, "fxusd": 1.0,
}
#: SF1's Nullable dollar columns: NULL in a row the source left blank.
MARKERS = ("revenueusd", "netinccmnusd", "ebitusd", "ebitdausd", "equityusd")
NO_STATEMENT = {name: None if name in MARKERS else 0.0 for name in FILED}
BLANK_CASH_FLOW = {"ncfo": 0.0, "ncfi": 0.0, "ncff": 0.0, "capex": 0.0, "fcf": 0.0}

#: ticker -> (what its SF1 row changes from FILED, the fields that must read unknown).
#: Every other field must be served exactly as SF1 stores it.
CASES: dict[str, tuple[dict[str, float | None], tuple[str, ...]]] = {
    "FILED": ({}, ()),
    # An empty trailing row: every figure is a blank. currentratio and fxusd are not in the record.
    "EMPTY": (NO_STATEMENT, tuple(f for f in FIELDS if f not in ("currentratio", "fxusd"))),
    # Sales filed, the profit lines blank.
    "SALES": ({"netinccmn": 0.0, "netinccmnusd": None, "netmargin": 0.0, "ebit": 0.0, "ebitusd": None,
               "ebitda": 0.0, "ebitdausd": None, "depamor": 0.0, "epsdil": 0.0, "roe": 0.0, "roa": 0.0, "roic": 0.0},
              ("netinccmn", "netmargin", "ebit", "ebitda", "depamor", "epsdil", "roe", "roa", "roic")),
    # Sales written as 0: they stay 0, and so does gross profit (sales equal cost); no margin exists.
    "NOSALE": ({"revenue": 0.0, "revenueusd": 0.0, "cor": 0.0, "gp": 0.0, "grossmargin": 0.0, "netmargin": 0.0},
               ("grossmargin", "netmargin")),
    "GPZERO": ({"cor": 1_000_000.0, "gp": 0.0, "grossmargin": 0.0}, ()),
    "GPBLNK": ({"cor": 0.0, "gp": 0.0, "grossmargin": 0.0}, ("gp", "grossmargin")),
    # Gross profit filed and too small to show in a margin of three decimals: 400 on 1,000,000 is
    # 0.0004. Sales and cost differ, and the margin of 0 is the margin, so it stays 0.
    "GMRNDZ": ({"cor": 999_600.0, "gp": 400.0, "grossmargin": 0.0}, ()),
    "GPNUSD": ({"revenueusd": None, "cor": 1_000_000.0, "gp": 0.0, "grossmargin": 0.0, "netmargin": 0.0},
               ("gp", "grossmargin", "netmargin")),
    # A return with profit filed and no average to divide by: the average and the return are unknown.
    # A bare column name in the view would read the average's alias, already NULL, and keep the 0.
    "AVGZRO": ({"roe": 0.0, "equityavg": 0.0, "roa": 0.0, "assetsavg": 0.0, "roic": 0.0, "invcapavg": 0.0},
               ("roe", "equityavg", "roa", "assetsavg", "roic", "invcapavg")),
    # A return that rounds to 0: profit of 1 on averages in the billions.
    "RNDZRO": ({"roe": 0.0, "roa": 0.0, "roic": 0.0, "equityavg": 5e9, "assetsavg": 1e10, "invcapavg": 1e10,
                "netinccmn": 1.0, "netinccmnusd": 1.0, "ebit": 1.0, "ebitusd": 1.0, "ebitda": 1.0, "ebitdausd": 1.0,
                "depamor": 0.0, "epsdil": 0.0, "netmargin": 0.0}, ()),
    "DEZERO": ({"de": 0.0}, ()),
    "DENUSD": ({"de": 0.0, "equityusd": None}, ("de",)),
    "DENOEQ": ({"de": 0.0, "equity": 0.0, "equityusd": 0.0}, ("de",)),
    # No cash-flow statement beside filed profit.
    "CFNONE": (BLANK_CASH_FLOW, ("ncfo", "capex", "fcf", "capex_abs")),
    # Capital spending of 0 is real when free cash flow equals operating cash flow.
    "CXZERO": ({"capex": 0.0, "fcf": 120_000.0}, ()),
    # Operating cash flow filed; capital spending and free cash flow blank. A bare column name in the
    # view would read capex's alias, already NULL, and keep free cash flow at 0.
    "CXBLNK": ({"capex": 0.0, "fcf": 0.0}, ("capex", "fcf", "capex_abs")),
    # Free cash flow of 0 is real when capital spending uses all the operating cash flow.
    "FCZERO": ({"capex": -120_000.0, "fcf": 0.0}, ()),
    "CFOZRO": ({"ncfo": 0.0, "capex": 0.0, "fcf": 0.0}, ()),
    # Depreciation of 0 is real when EBITDA equals EBIT, or differs by no more than the tolerance:
    # 1,000, or a millionth of assets or sales when that is more.
    "DAZERO": ({"depamor": 0.0, "ebitda": 150_000.0, "ebitdausd": 150_000.0}, ()),
    "DABLNK": ({"depamor": 0.0}, ("depamor",)),
    "DANUSD": ({"depamor": 0.0, "ebitda": 150_000.0, "ebitdausd": 150_000.0, "ebitusd": None}, ("depamor",)),
    "DATOLR": ({"depamor": 0.0, "ebitda": 151_000.0, "ebitdausd": 151_000.0}, ()),
    "DAOVER": ({"depamor": 0.0, "ebitda": 151_001.0, "ebitdausd": 151_001.0}, ("depamor",)),
    "DAASST": ({"depamor": 0.0, "ebitda": 152_000.0, "ebitdausd": 152_000.0, "assets": 2e9}, ()),
    "DASALE": ({"depamor": 0.0, "ebitda": 152_000.0, "ebitdausd": 152_000.0, "revenue": 2e9, "revenueusd": 2e9,
                "cor": 1.2e9, "gp": 8e8}, ()),
    # Earnings per share of 0 is real when profit over shares is under half a cent: 100 on 100,000.
    "EPZERO": ({"epsdil": 0.0, "netinccmn": 100.0, "netinccmnusd": 100.0}, ()),
    "EPNONE": ({"epsdil": 0.0, "netinccmn": 0.0, "netinccmnusd": 0.0, "netmargin": 0.0, "roe": 0.0, "roa": 0.0}, ()),
    # 1,000 on 100,000 shares is a cent a share, in profit or in loss: the 0 is a blank.
    "EPCENT": ({"epsdil": 0.0, "netinccmn": 1_000.0, "netinccmnusd": 1_000.0}, ("epsdil",)),
    "EPLOSS": ({"epsdil": 0.0, "netinccmn": -1_000.0, "netinccmnusd": -1_000.0}, ("epsdil",)),
    "EPHALF": ({"epsdil": 0.0, "netinccmn": 500.0, "netinccmnusd": 500.0}, ("epsdil",)),
    "EPNUSD": ({"epsdil": 0.0, "netinccmn": 100.0, "netinccmnusd": None}, ("epsdil",)),
    "EPNOSH": ({"epsdil": 0.0, "shareswadil": 0.0, "shareswa": 0.0}, ("epsdil",)),
    # No diluted count: the basic count is used. 100 on 100,000 basic shares stays 0.
    "EPBASC": ({"epsdil": 0.0, "netinccmn": 100.0, "netinccmnusd": 100.0, "shareswadil": 0.0}, ()),
    # A share factor of 10 makes 1,000 on 100,000 shares a tenth of a cent: the 0 stays.
    "EPFACT": ({"epsdil": 0.0, "netinccmn": 1_000.0, "netinccmnusd": 1_000.0, "sharefactor": 10.0}, ()),
    # A share factor of 0.1 makes 100 on 100,000 shares a cent: the 0 is a blank.
    "EPFAC2": ({"epsdil": 0.0, "netinccmn": 100.0, "netinccmnusd": 100.0, "sharefactor": 0.1}, ("epsdil",)),
    # A share factor of 0 is a blank factor, so the shares are unknown. No factor is assumed: at 1,
    # 100 on 100,000 shares would keep the 0. A profit of 0 is no exception.
    "EPNOFC": ({"epsdil": 0.0, "netinccmn": 100.0, "netinccmnusd": 100.0, "sharefactor": 0.0}, ("epsdil",)),
    "EPNOF0": ({"epsdil": 0.0, "netinccmn": 0.0, "netinccmnusd": 0.0, "netmargin": 0.0, "roe": 0.0, "roa": 0.0,
                "sharefactor": 0.0}, ("epsdil",)),
    # Every value non-zero beside every blank marker: all served as stored.
    "NOUSD": ({"revenueusd": None, "netinccmnusd": None, "ebitusd": None, "ebitdausd": None, "equityusd": None,
               "equity": 0.0, "cor": 0.0, "shareswadil": 0.0, "shareswa": 0.0, "sharefactor": 0.0, "ncfi": 0.0, "ncff": 0.0,
               "fcf": 5.0, "ebitda": 900_000.0}, ()),
    "CFONLY": ({"ncfo": 0.0, "ncfi": 0.0, "ncff": 0.0, "fcf": 7.0}, ("ncfo",)),
}


def expected(ticker: str) -> dict[str, float | None]:
    changed, unknown = CASES[ticker]
    row = {**FILED, **changed}
    row["capex_abs"] = abs(row["capex"])
    return {field: None if field in unknown else row[field] for field in FIELDS}


# --- the script -----------------------------------------------------------------------------------

def _literal(value: object) -> str:
    return "NULL" if value is None else repr(value)


def sf1_insert(ticker: str, dimension: str, values: dict[str, float | None], *, filed: str = PERIOD) -> str:
    """One SF1 row. ``filed`` is ``sf1.date``: the filing date of an as-reported row."""
    row = {"ticker": ticker, "dimension": dimension, "date": filed, "reportperiod": PERIOD,
           "calendardate": PERIOD, **values}
    return f"INSERT INTO sf1 ({', '.join(row)}) VALUES ({', '.join(_literal(v) for v in row.values())});\n"


def tickers_insert(groups: dict[str, tuple[str, str]]) -> str:
    """``ticker -> (sector, industry)``, each listed as a stock."""
    return "INSERT INTO tickers (`table`, permaticker, ticker, name, sector, industry, lastupdated) VALUES " + ", ".join(
        f"('SEP', '{n}', '{t}', '{t} Inc', '{sector}', '{industry}', now())"
        for n, (t, (sector, industry)) in enumerate(groups.items(), 1)) + ";\n"


def fill(file_name: str, **params: str) -> str:
    """One transform's INSERT over the chunk, as a populate run writes it."""
    spec = parse_transform((SCHEMA / file_name).read_text(encoding="utf-8"))
    return chunk_insert_sql(spec, {**CHUNK, **params}) + ";\n"


def base(groups: dict[str, tuple[str, str]], *files: str) -> str:
    """The raw tables, the gate admitting every listed ticker, and the transform files."""
    return (raw_table_ddl("tickers") + raw_table_ddl("sf1") + gate_sql(admit_all=True)
            + "".join((SCHEMA / name).read_text(encoding="utf-8") + "\n" for name in files)
            + tickers_insert(groups) + gate_write_sql())


def read(table: str, columns: tuple[str, ...]) -> str:
    return f"SELECT ticker, {', '.join(columns)} FROM {table} FINAL ORDER BY ticker"


# --- running it: clickhouse local, or the test container ------------------------------------------

Rows = dict[str, dict[str, dict[str, object]]]
Run = Callable[[str, dict[str, tuple[str, tuple[str, ...]]]], Rows]


def _value(value: object) -> object:
    if value is None or value == "\\N":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _rows(reads, results) -> Rows:
    return {name: {str(row[0]): dict(zip(reads[name][1], map(_value, row[1:]))) for row in rows}
            for name, rows in results.items()}


def run_local(script: str, reads) -> Rows:
    results = {}
    for name, (sql, _columns) in reads.items():  # one process a read keeps each read's rows apart
        done = subprocess.run(["clickhouse", "local", "--multiquery"], input=script + sql + " FORMAT TSV;",
                              capture_output=True, text=True, timeout=300, check=False)
        assert done.returncode == 0, done.stderr[-3000:]
        results[name] = [line.split("\t") for line in done.stdout.splitlines()]
    return _rows(reads, results)


def run_server(script: str, reads) -> Rows:
    import os

    import clickhouse_connect

    connect = functools.partial(
        clickhouse_connect.get_client, host=os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"],
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]), username="default", password="")
    database = "t1346_trailing_blanks"
    admin = connect()
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = connect(database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        results = {name: client.query(sql).result_rows for name, (sql, _columns) in reads.items()}
        client.close()
        return _rows(reads, results)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


@pytest.fixture(params=["clickhouse local", "test container"])
def run(request) -> Run:
    if request.param == "clickhouse local":
        if shutil.which("clickhouse") is None:
            pytest.skip("clickhouse binary not installed")
        return _once(run_local)
    if request.getfixturevalue("sigmarail_clickhouse_service") is None:
        pytest.skip("needs --sigmarail-clickhouse")
    return _once(run_server)


@functools.cache
def _once(runner: Run) -> Run:
    """Each world runs once per runner; the tests read its result."""
    return functools.cache(lambda script, reads: runner(script, dict(reads)))


def world(run: Run, script: str, reads: dict) -> Rows:
    return run(script, tuple(reads.items()))


# --- the engine behaviour the views depend on -----------------------------------------------------

def test_a_bare_name_reads_the_alias_and_a_qualified_name_reads_the_column(run):
    """Why every test in the views is written ``sf1.<column>``: ClickHouse resolves a bare name
    that is also a SELECT alias to the alias, so a test would see the value already made unknown."""
    script = ("CREATE TABLE src (ticker String, x Float64, y Float64) ENGINE = MergeTree ORDER BY ticker;\n"
              "INSERT INTO src VALUES ('A', 0, 7);\n"
              "CREATE VIEW shadow AS SELECT ticker, if(t.x = 0, NULL, t.x) AS x, "
              "if(x = 0, 1, 2) AS bare, if(t.x = 0, 1, 2) AS qualified, "
              "if(y = 7 AND x = 0, -1, y) AS y_bare, if(t.y = 7 AND t.x = 0, -1, t.y) AS y_qualified FROM src AS t;\n")
    got = world(run, script, {"shadow": (
        "SELECT ticker, x, bare, qualified, y_bare, y_qualified FROM shadow",
        ("x", "bare", "qualified", "y_bare", "y_qualified"))})
    # bare: NULL = 0 is unknown, so the else branch; qualified sees the stored 0.
    assert got["shadow"]["A"] == {"x": None, "bare": 2.0, "qualified": 1.0, "y_bare": 7.0, "y_qualified": -1.0}


# --- the views ------------------------------------------------------------------------------------

def _views_world(run: Run) -> Rows:
    script = base({t: ("Tech", "Software") for t in CASES}, ART_FILE, MRT_FILE, "10-schema-arq.sql")
    for ticker, (changed, _unknown) in CASES.items():
        script += sf1_insert(ticker, "MRT", {**FILED, **changed})
        script += sf1_insert(ticker, "ART", {**FILED, **changed}, filed=FILED_ON)
    # The quarter filed beside the empty trailing row, with zeros of its own.
    script += sf1_insert("EMPTY", "ARQ", {"revenue": 250_000.0, "gp": 0.0, "netinccmn": 0.0, "epsdil": 0.0},
                         filed=FILED_ON)
    script += fill(ART_FILE) + fill(MRT_FILE) + fill("10-schema-arq.sql")
    return world(run, script, {
        "art": (read("art", FIELDS), FIELDS), "mrt": (read("mrt", FIELDS), FIELDS),
        "arq": (read("arq", ("revenue", "gp", "netinccmn", "epsdil", "fcf")), ("revenue", "gp", "netinccmn", "epsdil", "fcf")),
        "art_keys": ("SELECT ticker, toString(date), toString(reportperiod), toString(calendardate) FROM art FINAL "
                     "WHERE ticker = 'EMPTY'", ("date", "reportperiod", "calendardate")),
        "mrt_keys": ("SELECT ticker, toString(date) FROM mrt FINAL WHERE ticker = 'EMPTY'", ("date",)),
    })


@pytest.mark.parametrize("ticker", CASES)
@pytest.mark.parametrize("table", ["art", "mrt"])
def test_a_blank_reads_unknown_and_every_other_value_is_served_as_stored(run, table, ticker):
    assert _views_world(run)[table][ticker] == expected(ticker)


def test_every_case_has_one_row_in_each_table(run):
    got = _views_world(run)
    assert sorted(got["art"]) == sorted(got["mrt"]) == sorted(CASES)
    # A row with every figure unknown is still its filing: the keys are served.
    assert got["art_keys"]["EMPTY"] == {"date": FILED_ON, "reportperiod": PERIOD, "calendardate": PERIOD}
    assert got["mrt_keys"]["EMPTY"] == {"date": PERIOD}


def test_the_quarter_beside_an_empty_trailing_row_is_unchanged(run):
    assert _views_world(run)["arq"] == {
        "EMPTY": {"revenue": 250_000.0, "gp": 0.0, "netinccmn": 0.0, "epsdil": 0.0, "fcf": 0.0}}


def _select_block(file_name: str, alias: str) -> str:
    """The view's value expressions, with the source alias taken out."""
    text = (SCHEMA / file_name).read_text(encoding="utf-8")
    body = text[text.index("CREATE VIEW"):]
    block = body[body.index("    -- A stored 0 the source left blank"):body.index("    now() AS lastupdated")]
    return re.sub(rf"\b{alias}\.", "sf1.", block)


def test_art_and_mrt_apply_the_same_tests():
    assert _select_block(ART_FILE, "sf1") == _select_block(MRT_FILE, "s1")


@pytest.mark.parametrize(("file_name", "alias"), [(ART_FILE, "sf1"), (MRT_FILE, "s1")])
def test_each_view_declares_every_sf1_column_it_tests(file_name, alias):
    text = (SCHEMA / file_name).read_text(encoding="utf-8")
    body = text[text.index("CREATE VIEW"):]
    declared = json.loads(re.search(r"COMMENT '(\{.*\})'", body).group(1))["reads"]["sf1"]
    named = set(re.findall(r"\bsf1\.(\w+)", _select_block(file_name, alias)))
    assert named - set(declared) == set()
    # The columns the tests read beyond the served ones.
    assert {"revenueusd", "netinccmnusd", "ebitusd", "ebitdausd", "equityusd", "equity", "cor", "ncfi", "ncff",
            "shareswadil", "shareswa", "sharefactor", "assets"} <= named


# --- ranks ----------------------------------------------------------------------------------------

#: ticker -> ((sector, industry), return, capital spending). Operating cash flow is 100,000, so
#: capital spending over it is 0.1, 0.2, 0.3 and 0.4.
RANKED = {
    "R1": (("Tech", "Software"), 0.10, -10_000.0),
    "R2": (("Tech", "Software"), 0.20, -20_000.0),
    "R3": (("Tech", "Software"), 0.30, -30_000.0),
    "H1": (("Tech", "Hardware"), 0.40, -40_000.0),
    "S1": (("Fin", "Banks"), 0.05, -10_000.0),
}
RETURN_RANKS = tuple(f"{name}_{group}_rank" for name in ("roa", "roe", "roic") for group in ("industry", "sector"))
CAPEX_RANKS = ("capex_to_ocf_industry_rank", "capex_to_ocf_sector_rank")
THIRD = 100 / 3


def _ranks_world(run: Run) -> Rows:
    groups = {t: g for t, (g, _r, _c) in RANKED.items()} | {
        "RB": ("Tech", "Software"), "RZ": ("Tech", "Software"), "SB": ("Fin", "Banks")}
    script = base(groups, ART_FILE, MRT_FILE, "170-schema-mrt_derived.sql", "173-schema-art_derived_restated.sql")
    rows = {t: {**FILED, "roa": r, "roe": r, "roic": r, "ncfo": 100_000.0, "capex": c, "fcf": 100_000.0 + c}
            for t, (_g, r, c) in RANKED.items()}
    # RB and SB filed nothing. RZ has a return of 0.25 and a real operating cash flow of 0, so its
    # capital spending over operating cash flow has no value on any SQL.
    rows["RB"] = rows["SB"] = NO_STATEMENT
    rows["RZ"] = {**FILED, "roa": 0.25, "roe": 0.25, "roic": 0.25, "ncfo": 0.0, "ncfi": -50_000.0, "ncff": 50_000.0,
                  "capex": -5_000.0, "fcf": -5_000.0}
    for ticker, values in rows.items():
        script += sf1_insert(ticker, "MRT", values) + sf1_insert(ticker, "ART", values, filed=FILED_ON)
    script += (fill(ART_FILE) + fill(MRT_FILE) + fill("170-schema-mrt_derived.sql")
               + fill("173-schema-art_derived_restated.sql"))
    return world(run, script, {
        "mrt_derived": (read("mrt_derived", RETURN_RANKS + CAPEX_RANKS), RETURN_RANKS + CAPEX_RANKS),
        "art_derived_restated": (read("art_derived_restated", CAPEX_RANKS), CAPEX_RANKS),
    })


def _ranks(got: dict[str, dict[str, object]], columns: tuple[str, ...]) -> dict[str, tuple]:
    return {ticker: tuple(row[c] if row[c] is None else round(row[c], 6) for c in columns) for ticker, row in got.items()}


def test_a_return_is_ranked_among_known_values_only(run):
    got = _ranks(_ranks_world(run)["mrt_derived"], ("roe_industry_rank", "roe_sector_rank"))
    assert got == {
        # Software has four known returns (0.10, 0.20, 0.25, 0.30); Tech has a fifth (0.40).
        "R1": (0.0, 0.0), "R2": (round(THIRD, 6), 25.0), "RZ": (round(2 * THIRD, 6), 50.0), "R3": (100.0, 75.0),
        "H1": (0.0, 100.0),   # the only known value in Hardware
        "S1": (0.0, 0.0),     # the only known value in Banks, and in Fin
        "RB": (None, None), "SB": (None, None),
    }


@pytest.mark.parametrize("name", ["roa", "roic"])
def test_every_return_ranks_the_same_way(run, name):
    got = _ranks_world(run)["mrt_derived"]
    for ticker, row in got.items():
        for group in ("industry", "sector"):
            assert row[f"{name}_{group}_rank"] == row[f"roe_{group}_rank"], (ticker, group)


@pytest.mark.parametrize("table", ["mrt_derived", "art_derived_restated"])
def test_capital_spending_over_cash_flow_is_ranked_among_known_values_only(run, table):
    got = _ranks(_ranks_world(run)[table], CAPEX_RANKS)
    assert got == {
        # Software has three known values (0.1, 0.2, 0.3); Tech has a fourth (0.4).
        "R1": (0.0, 0.0), "R2": (50.0, round(THIRD, 6)), "R3": (100.0, round(2 * THIRD, 6)),
        "H1": (0.0, 100.0), "S1": (0.0, 0.0),
        "RB": (None, None), "RZ": (None, None), "SB": (None, None),
    }


# --- ratings --------------------------------------------------------------------------------------

RATING_SOURCES = (
    "daily_metrics", "mrt", "mrt_derived", "art", "art_derived", "mrq", "mrq_derived", "arq", "arq_derived", "mry",
    "mry_derived", "ary", "ary_derived", "stage_analysis", "daily_metrics_derived", "market_regime_signals_daily",
    "technical_ratings", "daily", "ticker_classification_daily", "industry_group_strength",
    "accumulation_distribution_rating", "ary_derived_restated", "art_derived_restated",
)
RATING_TRANSFORMS = ("15-schema-daily_fundamentals.sql", "17-screener-ratings.sql")
RATINGS = ("growth_rating", "valuation_rating", "health_rating", "profitability_rating",
           "high_growth_momentum_rating", "fundamental_composite", "overall_score", "classification")
#: The trailing row each ticker filed: all of it; a blank profit line; a blank cost of sales.
RATED = {
    "ALL": {},
    "NOROE": {"roe": 0.0, "netinccmn": 0.0, "netinccmnusd": None, "netmargin": 0.1},
    "NOGM": {"cor": 0.0, "gp": 0.0, "grossmargin": 0.0},
}


def _create_table(name: str) -> str:
    pattern = re.compile(rf"(?m)^CREATE TABLE IF NOT EXISTS {name}\s*$")
    for path in sorted(SCHEMA.glob("*.sql")):
        for statement in split_sql_statements(path.read_text(encoding="utf-8")):
            if pattern.search(statement):
                return statement + ";\n"
    raise AssertionError(f"no CREATE TABLE for {name}")


def _ratings_world(run: Run) -> Rows:
    day = {"chunk_start_date": DAY, "chunk_end_date": DAY}
    script = (raw_table_ddl("tickers") + raw_table_ddl("sf1")
              + "".join(_create_table(name) for name in RATING_SOURCES if name != "art")
              + gate_sql(admit_all=True) + (SCHEMA / ART_FILE).read_text(encoding="utf-8") + "\n"
              + "".join((SCHEMA / name).read_text(encoding="utf-8") + "\n" for name in RATING_TRANSFORMS)
              + tickers_insert({t: ("Tech", "Software") for t in RATED}) + gate_write_sql())
    for ticker, changed in RATED.items():
        script += sf1_insert(ticker, "ART", {**FILED, "roe": 0.15, **changed}, filed=PERIOD)
        # Everything else a rating reads is the same for the three tickers.
        script += (
            f"INSERT INTO daily_metrics (ticker, date) VALUES ('{ticker}', '{DAY}');\n"
            "INSERT INTO art_derived (ticker, date, datekey, reportperiod, calendardate, filings) VALUES "
            f"('{ticker}', '{PERIOD}', '{PERIOD}', '{PERIOD}', '{PERIOD}', 1);\n"
            "INSERT INTO ary_derived (ticker, date, eps_growth_3y_cagr, revenue_growth_3y_cagr) VALUES "
            f"('{ticker}', '{PERIOD}', 0.30, 0.20);\n"
            "INSERT INTO arq_derived (ticker, date, eps_growth_yoy, revenue_growth_yoy, fcf_growth_yoy, "
            "eps_growth_qoq, revenue_growth_qoq, eps_acceleration_qoq, revenue_acceleration_qoq) VALUES "
            f"('{ticker}', '{PERIOD}', 0.50, 0.40, 0.20, 0.30, 0.10, 1, 0);\n"
            f"INSERT INTO daily (ticker, date, pe, pb, ps) VALUES ('{ticker}', '2024-05-31', 18, 4, 3);\n"
            "INSERT INTO technical_ratings (ticker, date, technical_rating, setup_quality_rating, technical_composite) "
            f"VALUES ('{ticker}', '{DAY}', 80, 60, 70);\n")
    script += fill(ART_FILE)
    for name in RATING_TRANSFORMS:
        script += chunk_insert_sql(parse_transform((SCHEMA / name).read_text(encoding="utf-8")), day) + ";\n"
    return world(run, script, {
        "ratings": (read("screener_ratings", RATINGS), RATINGS),
        "inputs": (read("daily_fundamentals", ("art_roe", "art_grossmargin", "art_netmargin", "art_currentratio")),
                   ("art_roe", "art_grossmargin", "art_netmargin", "art_currentratio")),
    })


#: With everything filed: growth (30 + 20) / 2; valuation (70 + 55 + 70) / 3; health 1.5 * 20;
#: profitability 0.15 * 200; momentum 0.4 * 42.5 + 0.3 * 25 + 0.3 * (40 + 20) / 2; composite
#: (25 + 65 + 30 + 30 + 0) / 5; score 70 * 0.6 + 30 * 0.4.
ALL_RATED = {"growth_rating": 25.0, "valuation_rating": 65.0, "health_rating": 30.0, "profitability_rating": 30.0,
             "high_growth_momentum_rating": 33.5, "fundamental_composite": 30.0, "overall_score": 54.0,
             "classification": "WATCHLIST"}


def _rounded(row: dict[str, object]) -> dict[str, object]:
    return {k: round(v, 9) if isinstance(v, float) else v for k, v in row.items()}


def test_the_ratings_inputs_come_from_the_view(run):
    got = _ratings_world(run)["inputs"]
    assert got["ALL"] == {"art_roe": 0.15, "art_grossmargin": 0.4, "art_netmargin": 0.1, "art_currentratio": 1.5}
    assert got["NOROE"] == {"art_roe": None, "art_grossmargin": 0.4, "art_netmargin": 0.1, "art_currentratio": 1.5}
    assert got["NOGM"] == {"art_roe": 0.15, "art_grossmargin": None, "art_netmargin": 0.1, "art_currentratio": 1.5}


def test_a_company_that_filed_everything_has_every_rating(run):
    assert _rounded(_ratings_world(run)["ratings"]["ALL"]) == ALL_RATED


def test_profitability_is_unknown_with_an_unknown_return_on_equity(run):
    assert _rounded(_ratings_world(run)["ratings"]["NOROE"]) == {
        **ALL_RATED, "profitability_rating": None, "fundamental_composite": None, "overall_score": None,
        "classification": None}


def test_momentum_is_unknown_with_an_unknown_margin_and_the_composite_is_unchanged(run):
    assert _rounded(_ratings_world(run)["ratings"]["NOGM"]) == {**ALL_RATED, "high_growth_momentum_rating": None}


# --- yearly growth in mrt_derived (ADR 0139 rule 2) ------------------------------------------------

#: Five trailing rows a company, one a quarter; growth is read on the last. It compares the last
#: value with the one four rows earlier, so only those two decide whether it is known.
GROWTH_DATES = ("2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30")
#: field -> (the value four rows earlier, the last value, the growth worked by hand).
GROWTH: dict[str, tuple[float, float, float]] = {
    "roa": (0.25, 0.375, 0.5),               # (0.375 - 0.25) / 0.25
    "roe": (0.5, 0.625, 0.25),               # (0.625 - 0.5) / 0.5
    "roic": (0.5, 0.375, -0.25),             # (0.375 - 0.5) / 0.5
    "capex_abs": (40_000.0, 100_000.0, 1.5),  # (100,000 - 40,000) / 40,000
}
GROWTH_COLUMNS = ("roa_yoy_growth", "roe_yoy_growth", "roic_yoy_growth", "capex_yoy_growth")
KNOWN_GROWTH = dict(zip(GROWTH_COLUMNS, (worked for _first, _last, worked in GROWTH.values())))
NO_GROWTH = dict.fromkeys(GROWTH_COLUMNS)
#: ticker -> (positions of the five rows left blank, the positions the company has no row for).
GROWTH_CASES: dict[str, tuple[tuple[int, ...], tuple[int, ...]]] = {
    "FULL": ((), ()),
    "MIDONE": ((2,), ()),
    "MIDALL": ((1, 2, 3), ()),
    "NOLAST": ((4,), ()),
    "NOFRST": ((0,), ()),
    "FOUR": ((), (0,)),
}


def _growth_world(run: Run) -> Rows:
    script = base({t: ("Tech", "Software") for t in GROWTH_CASES}, MRT_FILE, "170-schema-mrt_derived.sql")
    for ticker, (blank, missing) in GROWTH_CASES.items():
        for position, day in enumerate(GROWTH_DATES):
            if position in missing:
                continue
            # The three rows between the ends hold another value, so a growth that read one of them is wrong.
            row = {field: None if position in blank else (first if position == 0 else last if position == 4 else 9.0)
                   for field, (first, last, _worked) in GROWTH.items()}
            script += (f"INSERT INTO mrt (ticker, date, {', '.join(row)}) VALUES "
                       f"('{ticker}', '{day}', {', '.join(_literal(v) for v in row.values())});\n")
    script += fill("170-schema-mrt_derived.sql")
    return world(run, script, {"growth": (
        f"SELECT ticker, {', '.join(GROWTH_COLUMNS)} FROM mrt_derived FINAL WHERE date = '{GROWTH_DATES[-1]}'",
        GROWTH_COLUMNS)})


def test_every_growth_case_has_a_last_row(run):
    assert sorted(_growth_world(run)["growth"]) == sorted(GROWTH_CASES)


@pytest.mark.parametrize("ticker", ["FULL", "MIDONE", "MIDALL"])
def test_yearly_growth_is_known_when_both_ends_are_known_whatever_lies_between(run, ticker):
    assert _growth_world(run)["growth"][ticker] == KNOWN_GROWTH


@pytest.mark.parametrize("ticker", ["NOLAST", "NOFRST", "FOUR"])
def test_yearly_growth_is_unknown_without_the_last_value_the_earlier_one_or_a_fifth_row(run, ticker):
    assert _growth_world(run)["growth"][ticker] == NO_GROWTH
