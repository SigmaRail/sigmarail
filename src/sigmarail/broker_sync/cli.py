"""``python -m sigmarail.broker_sync fetch --out DIR`` and ``... load --from DIR [--write]``."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from sigmarail.broker_sync import bundle
from sigmarail.broker_sync.bundle import BrokerSyncError


def _fetch(args: argparse.Namespace) -> bool:
    from sigmarail.broker_sync import fetch

    directory = bundle.prepare_directory(Path(args.out))
    client, user = fetch.build_client()
    saved = fetch.fetch(client, user, now=datetime.now(timezone.utc))
    bundle.write(directory, saved)
    lines, complete = fetch.summary(saved)
    print("\n".join(lines))
    return complete


def _load(args: argparse.Namespace) -> bool:
    # Here and not above, so a fetch needs no ClickHouse driver or settings.
    from sigmarail.broker_sync import load
    from sigmarail.database import get_client

    saved = bundle.read(args.source, sys.stdin)
    client = get_client()
    made = load.plan(client, saved)
    if args.write:
        load.insert(client, made, args.new_accounts)
    else:
        print("Dry run: nothing was written. Add --write to write.")
    print("\n".join(load.summary(made, args.write)))
    refused = None if args.write else load.refusal(made, args.new_accounts)
    if refused:
        print(f"A write would be refused. {refused}")
    return not made.failures


def main(argv: Optional[List[str]] = None) -> int:
    """0 when everything was read or loaded, 1 when anything was left out or stopped."""
    parser = argparse.ArgumentParser(prog="sigmarail.broker_sync", description="Bring the broker tables up to date.")
    commands = parser.add_subparsers(required=True)
    fetch = commands.add_parser("fetch", help="save what SnapTrade holds; needs no ClickHouse")
    fetch.add_argument("--out", required=True, metavar="DIR", help="a new folder outside any git checkout")
    fetch.set_defaults(run=_fetch)
    load = commands.add_parser("load", help="add a saved fetch to the broker tables; a dry run unless --write")
    load.add_argument(
        "--from", required=True, dest="source", metavar="DIR", help=f"the fetch's folder, or - for {bundle.FILE_NAME} on stdin"
    )
    load.add_argument("--write", action="store_true", help="write the rows; without it only the counts are printed")
    load.add_argument(
        "--new-accounts", type=int, metavar="N", help="how many accounts may be stored for the first time; needed if any are"
    )
    load.set_defaults(run=_load)
    args = parser.parse_args(argv)
    try:
        return 0 if args.run(args) else 1
    except BrokerSyncError as error:
        print(error, file=sys.stderr)
    except Exception as error:
        # The text of an exception can hold account data or the user secret; ClickHouse's code cannot.
        from_driver = type(error).__module__.startswith("clickhouse_connect")
        code = re.search(r"\bcode:? (\d+)", str(error), re.IGNORECASE) if from_driver else None
        print(f"Stopped: {type(error).__name__}{f' (code {code[1]})' if code else ''}", file=sys.stderr)
    return 1
