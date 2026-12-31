"""One table's schema file written with the new key, then every generated file made again (#1682).

What a commit after each copy does, in a temporary copy of the tree. No ClickHouse server is needed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sigmarail import database, key_copy
from tests.support.old_key import FILES, old_key_schema

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "src/sigmarail/sql/schema"
SPEC_TOOLS = "packages/sigmarail-spec/tools"
ID_COMMENT = ("The vendor's identifier for the security (tickers.permaticker). "
              "It stays the same when the ticker changes.")
TICKER_COMMENT = "The security's current ticker, on every date"
MODEL = {"screener_forecast_models_daily": ["model_type"]}
KEY = {"screener_forecast_models_daily": "permaticker, date, model_type"}
READ_THE_FILES = """
import json
from sigmarail import database, key_copy
KEYS = {t: "permaticker, date" + ", model_type" * (t == "screener_forecast_models_daily") for t in key_copy.TABLES}
print(json.dumps({
    "contract": [t for t in database.get_schema_contract() if t["name"] in key_copy.TABLES],
    "files": {t: [f.written, [c.strip("`") for c in f.view.columns[:3]], f"ORDER BY ({KEYS[t]})" in f.create_table]
              for t in key_copy.TABLES for f in [key_copy.declared(t)]}}))
"""


@pytest.fixture
def tree(tmp_path):
    """What the generators read and write, with the old key in all five tables' files."""
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", "node_modules", ".venv")
    for part in ("src/sigmarail", "tools", "spec", "packages/sigmarail-spec", "trading_lab/sigmarail_spec", "studio"):
        shutil.copytree(ROOT / part, tmp_path / part, ignore=ignore)
    shutil.rmtree(tmp_path / SCHEMA)
    old_key_schema(tmp_path / SCHEMA)
    return tmp_path


def _python(tree: Path, *argv: str) -> str:
    paths = os.pathsep.join(str(tree / p) for p in ("src", "packages/sigmarail-spec/src"))
    run = subprocess.run([sys.executable, *argv], cwd=tree, env={**os.environ, "PYTHONPATH": paths},
                         text=True, capture_output=True)
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


@pytest.mark.parametrize("table", key_copy.TABLES)
def test_each_table_alone_goes_from_its_file_to_the_schema_check(tree, table):
    _python(tree, "tools/generate_lineage_manifest.py")
    old = {t["name"]: t["columns"] for t in json.loads(_python(tree, "-c", READ_THE_FILES))["contract"]}

    assert _python(tree, "-m", "sigmarail.key_copy", "--write-schema", "--table", table) == (
        f"{FILES[table].name}: {table} keyed ({KEY.get(table, 'permaticker, date')})\n")
    _python(tree, "tools/generate_lineage_manifest.py")
    _python(tree, f"{SPEC_TOOLS}/build.py", "--write-lock")
    _python(tree, f"{SPEC_TOOLS}/build.py")
    _python(tree, f"{SPEC_TOOLS}/sync_lean_vendor.py", "--destination", str(tree / "trading_lab/sigmarail_spec"),
            "--write")
    _python(tree, f"{SPEC_TOOLS}/build.py", "--check")

    found = json.loads(_python(tree, "-c", READ_THE_FILES))
    # The copied table as the database holds it, and the four that are not copied yet.
    actual = [(name, c["name"], c["type"], TICKER_COMMENT if (name, c["name"]) == (table, "ticker") else c["comment"])
              for name, columns in old.items() for c in columns]
    actual.append((table, "permaticker", "String", ID_COMMENT))
    assert database._schema_reconciliation_statements(found["contract"], actual) == ([], [])
    assert found["files"] == {t: [t == table, ["permaticker", "ticker", "date"], True] for t in key_copy.TABLES}
    for shipped in ("packages/sigmarail-spec/src/sigmarail_spec", "trading_lab/sigmarail_spec"):
        transforms = {t["target"]: t for t in json.loads(
            (tree / shipped / "data/transforms.json").read_text())["transforms"]}
        assert {t: transforms[t]["key"] for t in key_copy.TABLES} == {
            t: ["permaticker" if t == table else "ticker", "date", *MODEL.get(t, [])] for t in key_copy.TABLES}
        assert [t for t in key_copy.TABLES if "admitted_tickers" in transforms[t]["inputs"]] == [table]
        assert transforms[table]["reads"]["admitted_tickers"] == ["permaticker", "ticker"]
