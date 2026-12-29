"""Files that must survive a crash (#1651): what is on disk, and in which order it was synced."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from sigmarail_lab.v3 import durable_files
from sigmarail_lab.v3.durable_files import append_line, replace_file, sync_folder


def record_syncs(monkeypatch, folder):
    """Each sync from now on, in order: a file's size, or the names ``folder`` had when it was synced."""
    seen, fsync = [], os.fsync

    def record(fd):
        fd = fd if isinstance(fd, int) else fd.fileno()
        status = os.fstat(fd)
        if not stat.S_ISDIR(status.st_mode):
            seen.append(status.st_size)
        elif os.path.samestat(status, os.stat(folder)):
            seen.append(sorted(os.listdir(folder)))
        fsync(fd)

    monkeypatch.setattr(os, "fsync", record)
    return seen


def test_a_replaced_file_is_synced_then_renamed_then_its_folder_synced(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    path.write_bytes(b"the old and longer document")
    syncs = record_syncs(monkeypatch, tmp_path)

    replace_file(path, b"new")

    assert syncs == [3, ["status.json"]]  # the new bytes, then the folder without the temporary name
    assert path.read_bytes() == b"new"


def test_a_replace_that_fails_leaves_the_old_file_whole(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    path.write_bytes(b"old")

    def crash(fd):
        raise OSError("the power went out")

    monkeypatch.setattr(os, "fsync", crash)
    with pytest.raises(OSError, match="the power went out"):
        replace_file(path, b"new")
    assert path.read_bytes() == b"old"


def test_a_new_files_folder_is_synced_and_a_later_lines_is_not(tmp_path, monkeypatch):
    folder = tmp_path / "made" / "here"
    folder.mkdir(parents=True)
    path = folder / "alerts.jsonl"
    syncs = record_syncs(monkeypatch, folder)

    assert append_line(path, b'{"n":1}') == b""
    assert syncs == [8, ["alerts.jsonl"]]
    assert append_line(path, b'{"n":2}') == b""
    assert syncs == [8, ["alerts.jsonl"], 16]
    assert path.read_bytes() == b'{"n":1}\n{"n":2}\n'


@pytest.mark.parametrize(("before", "torn", "after"), [
    (b'{"n":1}\n{"n":2', b'{"n":2', b'{"n":1}\n{"n":3}\n'),
    (b'{"n":1}\n{"n":2}', b'{"n":2}', b'{"n":1}\n{"n":3}\n'),  # whole but for its newline
    (b'{"n":', b'{"n":', b'{"n":3}\n'),  # the first line
], ids=["cut short", "no newline", "only line"])
def test_a_torn_last_line_is_cut_before_the_next_append(tmp_path, before, torn, after):
    path = tmp_path / "alerts.jsonl"
    path.write_bytes(before)
    assert append_line(path, b'{"n":3}') == torn
    assert path.read_bytes() == after


def test_missing_folders_are_made(tmp_path):
    replace_file(tmp_path / "a" / "status.json", b"{}")
    append_line(tmp_path / "b" / "alerts.jsonl", b"{}")
    assert (tmp_path / "a" / "status.json").read_bytes() == b"{}"
    assert (tmp_path / "b" / "alerts.jsonl").read_bytes() == b"{}\n"


def test_a_folder_is_synced_and_closed(tmp_path, monkeypatch):
    syncs, closed, close = record_syncs(monkeypatch, tmp_path), [], os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), close(fd)))
    sync_folder(tmp_path)
    assert syncs == [[]] and len(closed) == 1


def test_the_module_loads_only_the_standard_library():
    """The engine's container and the runner's both import it."""
    code = ("import sys; import sigmarail_lab.v3.durable_files; "
            "print(sorted({n.split('.')[0] for n in sys.modules if '.' in n or n == 'AlgorithmImports'}"
            " - set(sys.stdlib_module_names)))")
    done = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True, check=True,
                          env={**os.environ, "PYTHONPATH": str(Path(durable_files.__file__).parents[2])})
    assert done.stdout.strip() == "['sigmarail_lab']"
