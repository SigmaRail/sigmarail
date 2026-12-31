"""One private ClickHouse server for a test module, run from the ``clickhouse`` binary.

``clickhouse local`` starts a process and loads every table again for each statement, which costs a test
with fifty statements ten seconds. This server starts once, listens on 127.0.0.1 only, keeps its files in
a temporary folder and stops with the module. Each test takes a database of its own.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

import clickhouse_connect

START_SECONDS = 60

# No system logs and no other port: nothing outlives the module or meets another server on the machine.
# ``loader`` has a password because a program that finds none looks for the machine's own.
# async_insert is off because it makes each insert wait for others to join it, and the tests insert one row at a time.
CONFIG = """<clickhouse>
  <logger><level>warning</level><console>true</console></logger>
  <listen_host>127.0.0.1</listen_host>
  <http_port>{port}</http_port>{native}
  <path>{folder}/data/</path>
  <tmp_path>{folder}/tmp/</tmp_path>
  <user_files_path>{folder}/user_files/</user_files_path>
  <format_schema_path>{folder}/format_schemas/</format_schema_path>
  <mark_cache_size>67108864</mark_cache_size>
  <max_server_memory_usage>2000000000</max_server_memory_usage>
  <users><default>
    <password></password><networks><ip>127.0.0.1</ip></networks>
    <profile>default</profile><quota>default</quota><access_management>1</access_management>
  </default><loader>
    <password>for-tests</password><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota>
  </loader></users>
  <profiles><default><max_threads>1</max_threads><async_insert>0</async_insert></default></profiles>
  <quotas><default/></quotas>
</clickhouse>
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _connect(port: int, database: str = "default") -> Any:
    return clickhouse_connect.get_client(
        host="127.0.0.1", port=port, username="default", password="", database=database, autogenerate_session_id=False)


@contextmanager
def private_server(folder: Path, native_port: Optional[int] = None) -> Iterator[int]:
    """Run a server on ``folder`` and give its HTTP port. ``clickhouse-client``, which a load runs, needs ``native_port``."""
    port = free_port()
    config = folder / "config.xml"
    config.write_text(CONFIG.format(
        port=port, folder=folder, native=f"<tcp_port>{native_port}</tcp_port>" if native_port else ""), encoding="utf-8")
    log = folder / "server.log"
    # Without the watchdog the process started here is the server, so stopping it stops the server; its
    # fork also crashes the server on macOS.
    environment = {**os.environ, "CLICKHOUSE_WATCHDOG_ENABLE": "0"}
    with log.open("wb") as out:
        process = subprocess.Popen(
            ["clickhouse", "server", f"--config-file={config}"],
            cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + START_SECONDS
            while True:
                # Checked first: another program on the port must not pass for this server.
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"clickhouse server did not start:\n{log.read_text(errors='replace')[-3000:]}")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=5):
                        break
                except (urllib.error.URLError, OSError):
                    time.sleep(0.1)
            yield port
        finally:
            # Nothing here is kept, and an orderly stop waits up to 20 seconds for open connections.
            process.kill()
            process.wait()


@contextmanager
def own_database(port: int, name: str) -> Iterator[Any]:
    """A client on a new, empty database, dropped at the end.

    The drop does not wait for the files to go (``SYNC``): a table with a partition for each day took nine
    seconds, and the files go with the server's folder."""
    admin = _connect(port)
    try:
        admin.command(f"CREATE DATABASE {name}")
        client = _connect(port, name)
        try:
            yield client
        finally:
            client.close()
            admin.command(f"DROP DATABASE {name}")
    finally:
        admin.close()


def copy_tables(port: int, source: str, target: str) -> None:
    """Give the empty database ``target`` the tables, rows and views of ``source``.

    The parts are linked, not written again, and keep their order; a change in either database does not
    reach the other. Views name their tables with the database, so their text is changed to ``target``."""
    admin = _connect(port)
    try:
        # Tables first: a view is checked against the tables it reads.
        tables = admin.query(
            "SELECT name, engine, create_table_query FROM system.tables WHERE database = {source:String} "
            "ORDER BY engine = 'View', name", parameters={"source": source}).result_rows
        views = {}
        for name, engine, ddl in tables:
            if engine == "View":
                views[name] = re.sub(rf"\b{source}\.", f"{target}.", ddl)
                continue
            if not engine.endswith("MergeTree"):
                raise ValueError(f"{source}.{name} is a {engine} table, which this cannot copy")
            admin.command(f"CREATE TABLE {target}.`{name}` AS {source}.`{name}`")
            admin.command(f"ALTER TABLE {target}.`{name}` ATTACH PARTITION ALL FROM {source}.`{name}`")
        for ddl in views.values():
            admin.command(ddl)
    finally:
        admin.close()
