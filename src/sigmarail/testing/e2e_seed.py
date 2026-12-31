"""Build the synthetic test database in the end-to-end stack's ClickHouse.

    python -m sigmarail.testing.e2e_seed generate DIR
    python -m sigmarail.testing.e2e_seed load DIR --container ID --http-port P --native-port Q

`generate` writes the provider-free CSVs that deploy/compose.e2e.yml mounts as the
ClickHouse container's user_files. `load` then builds `sigmarail_test` exactly as
pytest's managed fixture does (conftest.py, `sigmarail_test_database`): schema, Studio
schema, CSV load, the metric populate and the divided price tables, or a restore of SIGMARAIL_TEST_DB_CACHE.

It refuses to run against any database but `sigmarail_test` on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def generate(fixture_dir: Path) -> dict:
    from sigmarail.testing import generate_synthetic_dataset

    fixture_dir.mkdir(parents=True, exist_ok=True)
    manifest = generate_synthetic_dataset(fixture_dir)
    # ClickHouse's entrypoint takes ownership of user_files; keep them readable.
    for path in fixture_dir.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    fixture_dir.chmod(0o755)
    return manifest


def wait_for_clickhouse(http_port: int, timeout: float = 90.0) -> None:
    """Wait until ClickHouse answers several times in a row.

    The image's entrypoint creates the database with a temporary server, which already
    passes the healthcheck, then restarts; a connection in between is dropped.
    """
    import urllib.request

    deadline, streak = time.monotonic() + timeout, 0
    while streak < 3:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{http_port}/?query=SELECT%201", timeout=5) as r:
                streak = streak + 1 if r.read().strip() == b"1" else 0
        except OSError:
            streak = 0
        if time.monotonic() > deadline:
            sys.exit(f"ClickHouse on port {http_port} did not become ready")
        time.sleep(1)


def load(fixture_dir: Path, container: str, http_port: int, native_port: int) -> None:
    wait_for_clickhouse(http_port)
    manifest = json.loads((fixture_dir / "synthetic-manifest.json").read_text())
    from sigmarail.testing.db_snapshot import build_env, restore, save, snapshot_key

    populate_env = build_env(manifest["end_date"])
    os.environ.update({
        "SIGMARAIL_MODE": "test",
        "SIGMARAIL_TEST_CLICKHOUSE_CONTAINER": container,
        "SIGMARAIL_TEST_CLICKHOUSE_USER_FILES": "/var/lib/clickhouse/user_files",
        **populate_env,
    })

    from sigmarail import config as config_module

    config_module.app_config.mode = "test"
    config_module.app_config._config_cache = {
        "database": {
            "host": "127.0.0.1",
            "port": native_port,
            "http_port": http_port,
            "user": "default",
            "password": "",
            "database": "sigmarail_test",
            "production_database": "sigmarail",
        },
        "data": {"root": str(fixture_dir), "test": str(fixture_dir), "backups": None},
        "sharadar": {"api_key": "", "base_url": "https://api.sharadar.com/v1.0"},
    }
    config_module._root_config_cache = None

    from sigmarail.database import get_client, initialize_database_command
    from sigmarail.load import DataLoader
    from sigmarail.populate import DataPopulator

    client = get_client()
    active = client.query("SELECT currentDatabase()").result_rows[0][0]
    if active != "sigmarail_test":
        sys.exit(f"Refusing to seed unexpected database {active!r}")
    if not initialize_database_command():
        sys.exit("Could not initialize the sigmarail_test schema")
    from screens.schema import apply_studio_schema

    apply_studio_schema(client)

    root = Path(__file__).resolve().parents[3]
    cache_value = os.environ.get("SIGMARAIL_TEST_DB_CACHE", "").strip()
    cache_root = Path(cache_value) if cache_value else None
    key = snapshot_key(root) if cache_root else None
    if cache_root and restore(client, "sigmarail_test", cache_root, key):
        print(f"Restored synthetic test database snapshot {key}", flush=True)
        return
    if not DataLoader().load_csv_files():
        sys.exit("Could not load the synthetic source CSVs")
    if not DataPopulator().populate_metrics(
        start_date=populate_env["SIGMARAIL_TEST_POPULATE_START"],
        end_date=populate_env["SIGMARAIL_TEST_POPULATE_END"],
        metrics_to_process=["all"],
    ):
        sys.exit("Could not populate the synthetic test database")
    from sigmarail.testing.component_tables import fill_component_tables

    fill_component_tables(populate_env["SIGMARAIL_TEST_POPULATE_START"], populate_env["SIGMARAIL_TEST_POPULATE_END"])
    if cache_root:
        save(client, "sigmarail_test", cache_root, key)
        print(f"Saved synthetic test database snapshot {key}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("generate")
    g.add_argument("fixture_dir", type=Path)
    s = sub.add_parser("load")
    s.add_argument("fixture_dir", type=Path)
    s.add_argument("--container", required=True)
    s.add_argument("--http-port", required=True, type=int)
    s.add_argument("--native-port", required=True, type=int)
    args = parser.parse_args()
    if args.command == "generate":
        manifest = generate(args.fixture_dir)
        print(f"Generated synthetic dataset through {manifest['end_date']} in {args.fixture_dir}")
    else:
        load(args.fixture_dir, args.container, args.http_port, args.native_port)
        print("Synthetic test database ready")


if __name__ == "__main__":
    main()
