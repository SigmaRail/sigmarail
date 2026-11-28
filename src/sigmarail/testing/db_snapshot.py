"""Snapshot and restore the synthetic test database so unrelated changes skip rebuilding it.

The snapshot key hashes every file that can change the database's contents: SigmaRail
core (schema SQL, load, populate, the synthetic generator), the Studio schema, the test
fixtures and the test ClickHouse image, plus the populate range. Any change to those
rebuilds the data; anything else, such as a web app or Studio API edit, restores it.

Only the test fixture uses this, and only when ``SIGMARAIL_TEST_DB_CACHE`` names a
directory. The schema has tables and plain views only (no materialized views or
dictionaries), so restoring rows has no side effects.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

FORMAT_VERSION = 1
KEY_PATHS = (
    "src/sigmarail",
    "studio/screens/schema.py",
    "studio/screens/sql/schema",
    "conftest.py",
    "docker-compose.test.yml",
)
KEY_ENV = (
    "SIGMARAIL_TEST_POPULATE_START",
    "SIGMARAIL_TEST_POPULATE_END",
    "SIGMARAIL_POPULATE_CHUNK_SIZE",
)
_SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache"}


def snapshot_key(root: Path) -> str:
    """Hash the inputs that determine the populated test database."""
    digest = hashlib.sha256(f"format={FORMAT_VERSION}\0".encode())
    for item in KEY_PATHS:
        path = root / item
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            rel = file.relative_to(root)
            if not file.exists() or file.suffix == ".pyc" or _SKIP_PARTS & set(rel.parts):
                continue
            digest.update(rel.as_posix().encode() + b"\0" + file.read_bytes() + b"\0")
    for name in KEY_ENV:
        digest.update(f"{name}={os.environ.get(name, '')}\0".encode())
    return digest.hexdigest()[:32]


def _tables(client: Any, database: str) -> list[tuple[str, str]]:
    rows = client.query(
        "SELECT name, create_table_query FROM system.tables "
        "WHERE database = {db:String} AND engine NOT LIKE '%View' AND NOT is_temporary ORDER BY name",
        parameters={"db": database},
    ).result_rows
    return [(str(name), str(create)) for name, create in rows]


def _columns(client: Any, database: str, table: str) -> list[str]:
    rows = client.query(
        "SELECT name FROM system.columns WHERE database = {db:String} AND table = {t:String} "
        "AND default_kind NOT IN ('MATERIALIZED', 'ALIAS', 'EPHEMERAL') ORDER BY position",
        parameters={"db": database, "t": table},
    ).result_rows
    return [str(r[0]) for r in rows]


def _quote(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def save(client: Any, database: str, cache_root: Path, key: str) -> Path:
    """Write every table's rows as ClickHouse Native files under ``cache_root/key``."""
    cache_root.mkdir(parents=True, exist_ok=True)
    staging = cache_root / f".{key}.partial"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    manifest: dict[str, Any] = {"format": FORMAT_VERSION, "key": key, "database": database, "tables": []}
    for table, create in _tables(client, database):
        columns = _columns(client, database, table)
        select = ", ".join(_quote(c) for c in columns)
        data = client.raw_query(f"SELECT {select} FROM {_quote(database)}.{_quote(table)} FORMAT Native")
        (staging / f"{table}.native").write_bytes(data)
        rows = int(client.query(f"SELECT count() FROM {_quote(database)}.{_quote(table)}").result_rows[0][0])
        manifest["tables"].append({"name": table, "create": create, "columns": columns, "rows": rows,
                                   "sha256": hashlib.sha256(data).hexdigest()})
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    final = cache_root / key
    shutil.rmtree(final, ignore_errors=True)
    staging.rename(final)
    for other in cache_root.iterdir():  # keep only the current snapshot
        if other != final and other.is_dir():
            shutil.rmtree(other, ignore_errors=True)
    return final


def restore(client: Any, database: str, cache_root: Path, key: str) -> bool:
    """Load a matching snapshot into the freshly initialized database; False if none."""
    folder = cache_root / key
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT_VERSION or manifest.get("key") != key:
        return False
    existing = {name for name, _ in _tables(client, database)}
    for entry in manifest["tables"]:
        data = (folder / f"{entry['name']}.native").read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"test database snapshot is corrupt: {entry['name']}")
    for entry in manifest["tables"]:
        table = entry["name"]
        if table not in existing:
            client.command(entry["create"])
        client.command(f"TRUNCATE TABLE {_quote(database)}.{_quote(table)}")
        if entry["rows"]:
            data = (folder / f"{table}.native").read_bytes()
            summary = client.raw_insert(f"{_quote(database)}.{_quote(table)}", column_names=entry["columns"], insert_block=data, fmt="Native")
            written = int(getattr(summary, "written_rows", entry["rows"]))
            if written != entry["rows"]:
                raise RuntimeError(f"restored {written} of {entry['rows']} rows into {table}")
    return True


__all__ = ["KEY_ENV", "KEY_PATHS", "restore", "save", "snapshot_key"]
