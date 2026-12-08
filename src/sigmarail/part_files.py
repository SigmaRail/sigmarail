"""Check that every active ClickHouse part has the files its checksums.txt names (#618).

On 2026-12-08, 135,968 checksums.txt entries in production named hashed column-file names
that were not on disk, so queries failed with Code 107/228. This check finds that state
without changing anything: for each active part it lists the part directory, reads
checksums.txt, and reports every entry whose file is missing.

It runs in one pass. A small shell script, sent to ``bash -s`` inside the ClickHouse
container, asks ``system.parts`` for the active parts once, then for each part prints its
directory listing and its checksums body (decompressed there with
``clickhouse-compressor``, which ships with the server image). This module parses that
output on the caller's machine. Nothing is written: the only query is a SELECT on
``system.parts``, and the only file access is ``ls`` and reading checksums.txt.

checksums.txt layout (ClickHouse ``MergeTreeDataPartChecksums``):

- a 28-byte header line, ``checksums format version: N\\n``;
- version 4: the rest is one ClickHouse-compressed stream holding the version 3 body;
- version 3 body: varint count, then per entry varint name length, name, varint size,
  16-byte hash, 1-byte is_compressed flag and, if set, varint uncompressed size plus a
  16-byte hash.

Run it with ``scripts/check-part-files.sh``; ``docs/PRODUCTION_COORDINATOR.md`` says when.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import shlex
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import IO, Iterable, Iterator, Sequence

HEADER_PREFIX = b"checksums format version: "
HEADER_LENGTH = 28
SUPPORTED_VERSIONS = (3, 4)
SYSTEM_DATABASES = ("system", "INFORMATION_SCHEMA", "information_schema")
DEFAULT_CONTAINER = "sigmarail-db-clickhouse-1"
DEFAULT_SSH_HOST = os.environ.get("SIGMARAIL_CLICKHOUSE_ADDR", "10.77.0.2")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")
_CONTAINER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_HASHED_NAME = re.compile(r"^[0-9a-f]{32}\.")

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_UNCHECKED = 2

# Runs inside the ClickHouse container. $1 is the WHERE clause on system.parts. It prints
# one tab-separated line per active part:
#   P  database  table  part  base64(header)  base64(listing)  base64(checksums body)
#   G  database  table  part           (gone: dropped or merged away and removed during the scan)
#   E  database  table  part  message  (still active, but could not be read)
# A part whose directory is missing is asked about again; only a part that is no longer
# active counts as gone, so a wrong container or data mount fails the check instead. That
# Every clickhouse-client reads /dev/null: stdin is this script (bash -s), and inside the
# loop it is the part list.
COLLECTOR = r"""
set -u -o pipefail
still_active() {
  [ "$(clickhouse-client --param_d="$1" --param_t="$2" --param_p="$3" --query \
    "SELECT count() FROM system.parts WHERE active AND database = {d:String} AND table = {t:String} AND name = {p:String}" </dev/null)" != 0 ]
}
clickhouse-client --query "SELECT database, table, name, path FROM system.parts WHERE active AND ($1) ORDER BY database, table, name FORMAT TSV" </dev/null |
while IFS="$(printf '\t')" read -r db tbl part dir; do
  sums="$dir/checksums.txt"
  status=P
  listing= header= body= message=
  if ! listing=$(ls -A "$dir" | base64 -w0); then
    status=E; message="cannot list the part directory $dir"
  elif [ ! -f "$sums" ]; then
    status=E; message="checksums.txt is missing"
  elif ! header=$(head -c 28 "$sums" | base64 -w0); then
    status=E; message="cannot read checksums.txt"
  elif [ "$(head -c 28 "$sums")" = "checksums format version: 4" ]; then
    body=$(tail -c +29 "$sums" | clickhouse-compressor --decompress 2>/dev/null | base64 -w0) ||
      { status=E; message="clickhouse-compressor could not decompress checksums.txt"; }
  else
    body=$(tail -c +29 "$sums" | base64 -w0) || { status=E; message="cannot read checksums.txt"; }
  fi
  if [ ! -d "$dir" ] && ! still_active "$db" "$tbl" "$part"; then
    status=G
  fi
  case $status in
    P) printf 'P\t%s\t%s\t%s\t%s\t%s\t%s\n' "$db" "$tbl" "$part" "$header" "$listing" "$body" ;;
    G) printf 'G\t%s\t%s\t%s\n' "$db" "$tbl" "$part" ;;
    E) printf 'E\t%s\t%s\t%s\t%s\n' "$db" "$tbl" "$part" "$message" ;;
  esac
done
"""


class ChecksumsFormatError(ValueError):
    """checksums.txt is not in a format this check reads."""


@dataclass(frozen=True)
class ChecksumEntry:
    name: str
    size: int
    file_hash: bytes
    is_compressed: bool
    uncompressed_size: int | None = None
    uncompressed_hash: bytes | None = None


def _read_varint(data: bytes, pos: int) -> tuple[int, int]:
    """Read a ClickHouse VarUInt (unsigned LEB128, at most 9 bytes) at ``pos``."""
    value = 0
    for shift_index in range(9):
        if pos >= len(data):
            raise ChecksumsFormatError("checksums body ends inside a varint")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << (7 * shift_index)
        if not byte & 0x80:
            return value, pos
    raise ChecksumsFormatError("varint longer than 9 bytes")


def _take(data: bytes, pos: int, length: int, what: str) -> tuple[bytes, int]:
    end = pos + length
    if end > len(data):
        raise ChecksumsFormatError(f"checksums body ends inside {what}")
    return data[pos:end], end


def parse_header(header: bytes) -> int:
    """Return the format version from the 28-byte header line."""
    if len(header) != HEADER_LENGTH or not header.startswith(HEADER_PREFIX) or not header.endswith(b"\n"):
        raise ChecksumsFormatError(f"unexpected checksums.txt header {header!r}")
    try:
        return int(header[len(HEADER_PREFIX):-1])
    except ValueError as exc:
        raise ChecksumsFormatError(f"unexpected checksums.txt header {header!r}") from exc


def parse_checksums_body(body: bytes) -> list[ChecksumEntry]:
    """Parse an uncompressed version 3 checksums body (the decompressed version 4 body)."""
    count, pos = _read_varint(body, 0)
    entries: list[ChecksumEntry] = []
    for _ in range(count):
        name_length, pos = _read_varint(body, pos)
        raw_name, pos = _take(body, pos, name_length, "a file name")
        size, pos = _read_varint(body, pos)
        file_hash, pos = _take(body, pos, 16, "a file hash")
        flag, pos = _take(body, pos, 1, "the is_compressed flag")
        if flag[0] not in (0, 1):
            raise ChecksumsFormatError(f"is_compressed flag is {flag[0]}, expected 0 or 1")
        uncompressed_size = uncompressed_hash = None
        if flag[0]:
            uncompressed_size, pos = _read_varint(body, pos)
            uncompressed_hash, pos = _take(body, pos, 16, "an uncompressed hash")
        try:
            name = raw_name.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ChecksumsFormatError(f"file name is not UTF-8: {raw_name!r}") from exc
        entries.append(
            ChecksumEntry(name, size, file_hash, bool(flag[0]), uncompressed_size, uncompressed_hash)
        )
    if pos != len(body):
        raise ChecksumsFormatError(f"{len(body) - pos} bytes left after {count} entries")
    return entries


def missing_entries(entries: Iterable[ChecksumEntry], listing: Iterable[str]) -> list[str]:
    """Names in checksums.txt with no file (or projection directory) of that name."""
    present = set(listing)
    return sorted(entry.name for entry in entries if entry.name not in present)


@dataclass
class TableResult:
    parts: int = 0
    entries: int = 0
    vanished: int = 0
    missing: list[tuple[str, str]] = field(default_factory=list)
    unchecked: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Report:
    tables: dict[tuple[str, str], TableResult] = field(default_factory=lambda: defaultdict(TableResult))
    stray: list[str] = field(default_factory=list)

    @property
    def parts_read(self) -> int:
        return sum(result.parts - len(result.unchecked) for result in self.tables.values())

    @property
    def missing_count(self) -> int:
        return sum(len(result.missing) for result in self.tables.values())

    @property
    def unchecked_count(self) -> int:
        return sum(len(result.unchecked) for result in self.tables.values())

    def exit_code(self) -> int:
        if self.missing_count:
            return EXIT_MISSING
        if self.unchecked_count or self.stray or not self.parts_read:
            return EXIT_UNCHECKED
        return EXIT_OK


def _decode(field_value: str) -> bytes:
    return base64.b64decode(field_value, validate=True) if field_value else b""


def check_line(line: str, report: Report) -> None:
    """Add one collector line to ``report``."""
    fields = line.rstrip("\n").split("\t")
    kind = fields[0]
    if kind not in ("P", "G", "E") or len(fields) < 4 or (kind == "P" and len(fields) != 7):
        report.stray.append(line[:200].rstrip("\n"))
        return
    database, table, part = fields[1:4]
    result = report.tables[(database, table)]
    if kind == "G":
        result.vanished += 1
        return
    result.parts += 1
    if kind == "E":
        result.unchecked.append((part, fields[4] if len(fields) > 4 else "collector error"))
        return
    try:
        version = parse_header(_decode(fields[4]))
        if version not in SUPPORTED_VERSIONS:
            raise ChecksumsFormatError(f"checksums format version {version} is not read by this check")
        entries = parse_checksums_body(_decode(fields[6]))
        listing = [name for name in _decode(fields[5]).decode("utf-8").split("\n") if name]
    except (ChecksumsFormatError, ValueError) as exc:
        result.unchecked.append((part, str(exc)))
        return
    result.entries += len(entries)
    result.missing.extend((part, name) for name in missing_entries(entries, listing))


def check_lines(lines: Iterable[str]) -> Report:
    report = Report()
    for line in lines:
        if line.strip():
            check_line(line, report)
    return report


def format_report(report: Report, *, limit: int = 20) -> str:
    """Per-table summary, then the missing entries (at most ``limit`` per table)."""
    out: list[str] = []
    total_parts = sum(result.parts for result in report.tables.values())
    total_entries = sum(result.entries for result in report.tables.values())
    for (database, table), result in sorted(report.tables.items()):
        line = (
            f"{database}.{table}: {result.parts} parts, {result.entries} entries, "
            f"{len(result.missing)} missing"
        )
        if result.vanished:
            line += f", {result.vanished} gone during the scan (dropped or merged away)"
        if result.unchecked:
            line += f", {len(result.unchecked)} parts unchecked"
        out.append(line)
        for part, name in result.missing[:limit]:
            hashed = " (hashed name)" if _HASHED_NAME.match(name) else ""
            out.append(f"  missing {part}/{name}{hashed}")
        if len(result.missing) > limit:
            out.append(f"  ... and {len(result.missing) - limit} more")
        for part, reason in result.unchecked[:limit]:
            out.append(f"  unchecked {part}: {reason}")
    for line in report.stray[:limit]:
        out.append(f"unexpected collector output: {line}")
    vanished = sum(result.vanished for result in report.tables.values())
    out.append(
        f"total: {len(report.tables)} tables, {total_parts} parts, {total_entries} entries, "
        f"{report.missing_count} missing, {report.unchecked_count} parts unchecked, "
        f"{vanished} gone during the scan (dropped or merged away)"
    )
    if not report.parts_read:
        out.append("no part was read: nothing was checked")
    return "\n".join(out)


def where_clause(databases: Sequence[str]) -> str:
    """The system.parts filter: the named databases, or every non-system database."""
    for name in databases:
        if not _IDENTIFIER.match(name):
            raise ValueError(f"database name {name!r} must match {_IDENTIFIER.pattern}")
    if databases:
        return "database IN (" + ", ".join(f"'{name}'" for name in databases) + ")"
    return "database NOT IN (" + ", ".join(f"'{name}'" for name in SYSTEM_DATABASES) + ")"


def collector_command(container: str, ssh_host: str | None, where: str) -> list[str]:
    """``docker exec`` into the container, through ssh when the server is another machine."""
    if not _CONTAINER.match(container):
        raise ValueError(f"container name {container!r} is not a plain name")
    docker_exec = ["docker", "exec", "-i", container, "bash", "-s", "--", where]
    if ssh_host is None:
        return docker_exec
    # Docker Desktop's CLI is not on a non-interactive ssh PATH on macOS.
    remote = 'PATH="$HOME/.docker/bin:$PATH" ' + " ".join(shlex.quote(arg) for arg in docker_exec)
    keepalive = ["-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4"]
    return ["ssh", *keepalive, ssh_host, remote]


def run_collector(command: Sequence[str]) -> Iterator[str]:
    """Send the collector to ``command`` and yield its output lines as they arrive."""
    process = subprocess.Popen(
        list(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert process.stdin is not None and process.stdout is not None
    finished = False
    try:
        process.stdin.write(COLLECTOR)
        process.stdin.close()
        yield from process.stdout
        finished = True
    finally:
        if not finished:
            process.kill()
        returncode = process.wait()
    if returncode:
        raise RuntimeError(f"collector exited with {returncode}: {shlex.join(command)}")


def main(argv: Sequence[str] | None = None, stdout: IO[str] = sys.stdout) -> int:
    parser = argparse.ArgumentParser(
        prog="check-part-files",
        description="Report checksums.txt entries whose file is missing, per table. Read-only.",
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--local", action="store_true", help="the container runs on this machine")
    where.add_argument(
        "--ssh", metavar="HOST", default=DEFAULT_SSH_HOST,
        help=f"ssh to HOST and run docker there (default {DEFAULT_SSH_HOST}, or SIGMARAIL_CLICKHOUSE_ADDR)",
    )
    where.add_argument("--input", metavar="FILE", help="read collector output from FILE ('-' for stdin)")
    parser.add_argument("--container", default=DEFAULT_CONTAINER, help=f"default {DEFAULT_CONTAINER}")
    parser.add_argument(
        "--database", action="append", default=[],
        help="check only this database (repeatable); default every non-system database",
    )
    parser.add_argument("--limit", type=int, default=20, help="missing entries to list per table")
    parser.add_argument("--print-collector", action="store_true", help="print the collector script and exit")
    args = parser.parse_args(argv)

    if args.print_collector:
        stdout.write(COLLECTOR)
        return EXIT_OK
    try:
        if args.input:
            stream = sys.stdin if args.input == "-" else open(args.input, encoding="utf-8")
            with stream:
                report = check_lines(stream)
        else:
            command = collector_command(
                args.container, None if args.local else args.ssh, where_clause(args.database)
            )
            report = check_lines(run_collector(command))
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"check-part-files: {exc}", file=sys.stderr)
        return EXIT_UNCHECKED
    print(format_report(report, limit=args.limit), file=stdout)
    return report.exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
