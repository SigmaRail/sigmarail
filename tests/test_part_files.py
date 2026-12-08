"""The read-only part-file check (#618): checksums.txt parsing and the per-table report."""

from __future__ import annotations

import base64
import io
import os
import subprocess
import uuid

import pytest

from sigmarail import part_files
from sigmarail.part_files import (
    ChecksumsFormatError,
    check_lines,
    collector_command,
    format_report,
    main,
    parse_checksums_body,
    parse_header,
    where_clause,
)

HEADER_V4 = b"checksums format version: 4\n"


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _entry(name: str, size: int, *, uncompressed: int | None = None) -> bytes:
    raw = name.encode()
    body = _varint(len(raw)) + raw + _varint(size) + bytes(range(16))
    if uncompressed is None:
        return body + b"\x00"
    return body + b"\x01" + _varint(uncompressed) + bytes(range(16, 32))


def _body(*entries: bytes) -> bytes:
    return _varint(len(entries)) + b"".join(entries)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _part_line(database, table, part, files, body, header=HEADER_V4) -> str:
    listing = "".join(f"{name}\n" for name in files).encode()
    return "\t".join(["P", database, table, part, _b64(header), _b64(listing), _b64(body)]) + "\n"


HASHED = "021e6c321f34b75e3197a8d7a3494dec"
SYNTHETIC_BODY = _body(
    _entry("checksums.txt", 0),  # never listed in itself, but harmless if it were
    _entry("columns.txt", 120),
    _entry("count.txt", 3),
    _entry("close.bin", 400_000, uncompressed=1_048_576),  # multi-byte varints
    _entry("close.cmrk2", 96, uncompressed=320),
    _entry(f"{HASHED}.bin", 12, uncompressed=40),
    _entry("p_close.proj", 2048),
)


def test_varint_encoding_used_by_the_synthetic_body_is_little_endian_leb128():
    assert _varint(0) == b"\x00"
    assert _varint(300) == b"\xac\x02"
    assert part_files._read_varint(b"\xac\x02", 0) == (300, 2)


def test_parses_every_entry_of_a_synthetic_checksums_body():
    entries = parse_checksums_body(SYNTHETIC_BODY)

    assert [entry.name for entry in entries] == [
        "checksums.txt", "columns.txt", "count.txt", "close.bin", "close.cmrk2",
        f"{HASHED}.bin", "p_close.proj",
    ]
    close = entries[3]
    assert (close.size, close.is_compressed, close.uncompressed_size) == (400_000, True, 1_048_576)
    assert close.file_hash == bytes(range(16))
    assert close.uncompressed_hash == bytes(range(16, 32))
    count = entries[2]
    assert (count.size, count.is_compressed, count.uncompressed_size, count.uncompressed_hash) == (
        3, False, None, None,
    )


def test_an_empty_body_has_no_entries():
    assert parse_checksums_body(_varint(0)) == []


@pytest.mark.parametrize(
    "body, message",
    [
        (SYNTHETIC_BODY[:-5], "ends inside"),
        (SYNTHETIC_BODY + b"\x00", "bytes left"),
        (_varint(1) + _varint(3) + b"a.b" + _varint(1) + bytes(16) + b"\x07", "is_compressed flag"),
        (b"\xff" * 10, "varint"),
    ],
)
def test_a_damaged_body_is_a_format_error(body, message):
    with pytest.raises(ChecksumsFormatError, match=message):
        parse_checksums_body(body)


def test_header_gives_the_format_version():
    assert parse_header(HEADER_V4) == 4
    assert parse_header(b"checksums format version: 3\n") == 3
    with pytest.raises(ChecksumsFormatError):
        parse_header(b"not a checksums file at all\n")


def test_reports_entries_whose_file_is_missing_per_table():
    on_disk = ["checksums.txt", "columns.txt", "count.txt", "close.bin", "close.cmrk2", "p_close.proj"]
    lines = [
        _part_line("sigmarail", "daily_prices", "all_1_1_0", on_disk + [f"{HASHED}.bin"], SYNTHETIC_BODY),
        # The 2026-12-08 failure: checksums name a hashed file, the disk has a plain name.
        _part_line("sigmarail", "screener_ratings", "199801_1_1_0", on_disk + ["revenue.bin"], SYNTHETIC_BODY),
        "G\tsigmarail\tscreener_ratings\t199801_1_2_1\n",
    ]

    report = check_lines(lines)

    clean = report.tables[("sigmarail", "daily_prices")]
    broken = report.tables[("sigmarail", "screener_ratings")]
    assert (clean.parts, clean.entries, clean.missing) == (1, 7, [])
    assert broken.missing == [("199801_1_1_0", f"{HASHED}.bin")]
    assert broken.vanished == 1
    assert report.missing_count == 1
    assert report.exit_code() == part_files.EXIT_MISSING
    text = format_report(report)
    assert "sigmarail.daily_prices: 1 parts, 7 entries, 0 missing" in text
    assert f"missing 199801_1_1_0/{HASHED}.bin (hashed name)" in text
    assert "1 gone during the scan" in text


def test_a_clean_scan_exits_zero():
    files = [entry.name for entry in parse_checksums_body(SYNTHETIC_BODY)]
    report = check_lines([_part_line("sigmarail", "t", "all_1_1_0", files, SYNTHETIC_BODY)])
    assert report.exit_code() == part_files.EXIT_OK


def test_a_part_that_cannot_be_read_is_reported_unchecked_and_fails_the_run():
    lines = [
        _part_line("db", "t", "all_1_1_0", [], SYNTHETIC_BODY, header=b"checksums format version: 2\n"),
        _part_line("db", "t", "all_2_2_0", [], b"\x05"),
        "E\tdb\tt\tall_3_3_0\tclickhouse-compressor could not decompress checksums.txt\n",
    ]
    report = check_lines(lines)
    result = report.tables[("db", "t")]
    assert [part for part, _ in result.unchecked] == ["all_1_1_0", "all_2_2_0", "all_3_3_0"]
    assert "version 2" in result.unchecked[0][1]
    assert report.exit_code() == part_files.EXIT_UNCHECKED


def test_a_version_3_body_is_read_uncompressed():
    files = [entry.name for entry in parse_checksums_body(SYNTHETIC_BODY)][1:]
    line = _part_line("db", "t", "all_1_1_0", files, SYNTHETIC_BODY, header=b"checksums format version: 3\n")
    report = check_lines([line])
    assert report.tables[("db", "t")].missing == [("all_1_1_0", "checksums.txt")]


def test_a_scan_where_every_part_is_gone_or_unreadable_is_not_a_pass():
    gone = check_lines(["G\tdb\tt\tall_1_1_0\n", "G\tdb\tt\tall_2_2_0\n"])
    assert gone.exit_code() == part_files.EXIT_UNCHECKED
    assert "no part was read" in format_report(gone)
    unreadable = check_lines(["E\tdb\tt\tall_1_1_0\tchecksums.txt is missing\n"])
    assert unreadable.exit_code() == part_files.EXIT_UNCHECKED
    assert "unchecked all_1_1_0: checksums.txt is missing" in format_report(unreadable)


def test_unexpected_collector_output_is_reported_and_fails_the_run_without_losing_the_rest():
    files = [entry.name for entry in parse_checksums_body(SYNTHETIC_BODY)]
    report = check_lines(["warning: something\n", _part_line("db", "t", "all_1_1_0", files, SYNTHETIC_BODY)])
    assert report.tables[("db", "t")].parts == 1
    assert report.exit_code() == part_files.EXIT_UNCHECKED
    assert "unexpected collector output: warning: something" in format_report(report)


def test_a_bad_listing_marks_only_that_part_unchecked():
    line = "\t".join(["P", "db", "t", "all_1_1_0", _b64(HEADER_V4), "!!", _b64(SYNTHETIC_BODY)])
    report = check_lines([line])
    assert [part for part, _ in report.tables[("db", "t")].unchecked] == ["all_1_1_0"]


def test_missing_outranks_unchecked_in_the_exit_code():
    lines = [
        _part_line("db", "t", "all_1_1_0", [], SYNTHETIC_BODY),
        "E\tdb\tt\tall_3_3_0\tbad\n",
    ]
    assert check_lines(lines).exit_code() == part_files.EXIT_MISSING


def test_main_reads_collector_output_from_a_file(tmp_path):
    dump = tmp_path / "dump.tsv"
    dump.write_text(_part_line("sigmarail", "t", "all_1_1_0", ["count.txt"], SYNTHETIC_BODY))
    out = io.StringIO()

    assert main(["--input", str(dump), "--limit", "2"], stdout=out) == part_files.EXIT_MISSING
    assert "6 missing" in out.getvalue()
    assert "... and 4 more" in out.getvalue()


def test_an_empty_scan_is_not_a_pass(tmp_path):
    dump = tmp_path / "dump.tsv"
    dump.write_text("")
    assert main(["--input", str(dump)], stdout=io.StringIO()) == part_files.EXIT_UNCHECKED


def test_where_clause_defaults_to_every_non_system_database_and_rejects_odd_names():
    assert where_clause([]) == "database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')"
    assert where_clause(["sigmarail"]) == "database IN ('sigmarail')"
    with pytest.raises(ValueError):
        where_clause(["x') OR 1=1 --"])


def test_collector_command_runs_docker_locally_or_through_ssh():
    where = where_clause(["sigmarail"])
    assert collector_command("ch-1", None, where) == [
        "docker", "exec", "-i", "ch-1", "bash", "-s", "--", where,
    ]
    ssh = collector_command("ch-1", "10.0.0.9", where)
    assert ssh[0] == "ssh" and "BatchMode=yes" in ssh and ssh[-2] == "10.0.0.9"
    assert ssh[-1].endswith("docker exec -i ch-1 bash -s -- 'database IN ('\"'\"'sigmarail'\"'\"')'")


def test_collector_script_is_valid_shell():
    subprocess.run(["bash", "-n"], input=part_files.COLLECTOR, text=True, check=True)


def _clickhouse(container: str, sql: str) -> str:
    return subprocess.run(
        ["docker", "exec", "-i", container, "clickhouse-client", "--multiquery", "--query", sql],
        capture_output=True, text=True, check=True,
    ).stdout


def test_collector_on_the_test_clickhouse_finds_a_removed_column_file(sigmarail_clickhouse_service):
    """End to end on the pytest ClickHouse container only (never production)."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")

    container = os.environ["SIGMARAIL_TEST_CLICKHOUSE_CONTAINER"]
    database = f"part_files_{uuid.uuid4().hex[:8]}"
    _clickhouse(
        container,
        f"CREATE DATABASE {database};"
        f"CREATE TABLE {database}.t (k UInt32, v Float64) ENGINE = MergeTree ORDER BY k "
        "SETTINGS min_bytes_for_wide_part = 0, min_rows_for_wide_part = 0;"
        f"INSERT INTO {database}.t SELECT number, number / 3 FROM numbers(1000);",
    )
    try:
        command = collector_command(container, None, where_clause([database]))
        clean = check_lines(part_files.run_collector(command))
        result = clean.tables[(database, "t")]
        assert (result.parts, result.missing, result.unchecked) == (1, [], [])
        assert result.entries >= 5

        path = _clickhouse(
            container, f"SELECT path FROM system.parts WHERE database = '{database}' AND active"
        ).strip()
        subprocess.run(["docker", "exec", container, "rm", f"{path}/v.bin"], check=True)

        broken = check_lines(part_files.run_collector(command))
        assert broken.tables[(database, "t")].missing == [("all_1_1_0", "v.bin")]
        assert broken.exit_code() == part_files.EXIT_MISSING
    finally:
        _clickhouse(container, f"DROP DATABASE IF EXISTS {database} SYNC")
