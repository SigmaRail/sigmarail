#!/usr/bin/env python3
"""PreToolUse hook for Edit and Write: no hand edits to generated or copied files (#1062, A4).

The files are the rows of the table "Generated and copied files" in
docs/architecture/contracts.md, so there is no second list. A row is refused when its
"Regenerate with" cell names a command; a row whose cell starts with "—" is written by hand
and stays editable. The paths are the backticked paths in the row's first cell: `**` and a
trailing `/` cover a folder, `<name>` stands for any one name.

A refused edit exits 2 with the file, what it is made from and the command, on stderr.
Anything else exits 0 and prints nothing. Standard library only; runs on Python 3.9.
"""

from __future__ import annotations

import fnmatch
import json
import re
import sys
from pathlib import Path

TABLE_FILE = Path("docs/architecture/contracts.md")
SECTION = "## Generated and copied files"
MESSAGE = ('Blocked by the generated-files rule (docs/architecture/contracts.md, "Generated and copied files"): '
           "{path} is made from {made_from}. Change its source, then run: {command}")

Row = tuple[list[str], str, str]  # (path patterns, made from, regenerate command)


def find_root(path: Path) -> Path | None:
    for parent in path.parents:
        if (parent / TABLE_FILE).is_file():
            return parent
    return None


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def patterns(first_cell: str) -> list[str]:
    found = []
    for span in re.findall(r"`([^`]+)`", first_cell):
        if "/" not in span and "." not in span:
            continue
        span = re.sub(r"<[^>]+>", "*", span)
        found.append(span + "**" if span.endswith("/") else span)
    return found


def regenerated_rows(table_file: Path) -> list[Row]:
    rows: list[Row] = []
    header: list[str] | None = None
    in_section = False
    for line in table_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_section = line.startswith(SECTION)
            continue
        if not in_section or not line.startswith("|"):
            continue
        row = cells(line)
        if header is None:
            header = row
            continue
        if set("".join(row)) <= set("-: "):
            continue
        if "Regenerate with" not in header or len(row) != len(header):
            continue
        command = row[header.index("Regenerate with")]
        if command and not command.startswith("—"):
            rows.append((patterns(row[0]), row[header.index("Made from")], command))
    return rows


def check(file_path: str) -> str | None:
    path = Path(file_path)
    if not path.is_absolute():
        return None
    root = find_root(path)
    if root is None:
        return None
    relative = path.relative_to(root).as_posix()
    for globs, made_from, command in regenerated_rows(root / TABLE_FILE):
        if any(fnmatch.fnmatchcase(relative, g) for g in globs):
            return MESSAGE.format(path=relative, made_from=made_from, command=command)
    return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    tool_input = call.get("tool_input") or {}
    file_path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    found = check(file_path) if isinstance(file_path, str) and file_path else None
    if found:
        sys.stderr.write(found + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
