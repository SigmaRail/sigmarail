#!/usr/bin/env python3
"""Warn about likely Python mistakes on the lines a change adds or edits (#1688).

    python3 scripts/check_changed_lines.py BASE HEAD [--github]

Runs ruff's `F` and `E9` rules on each Python file that differs between HEAD and its merge base
with BASE, and prints the findings that start on an added or edited line. The files are read from
the HEAD commit, so HEAD need not be checked out. `--github` prints them as workflow warnings.

It only warns: it exits 0 with findings, without ruff, without the network and when it fails
itself. `scripts/merge-to-staging.sh` runs it on each branch and CI's `changes` job on each pull
request. Standard library only. What it skips is in SETTINGS and nowhere else.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RUFF_VERSION = "0.17.0"
RUFF_SECONDS = 60  # Includes the download when this version is not installed.

# The ruff settings of this check; paths are relative to the repository's root.
SETTINGS = """
target-version = "py311"
respect-gitignore = false
extend-exclude = [
    "trading_lab/sigmarail_spec",  # Copied from packages/sigmarail-spec.
    "packages/backend/**/migrations",  # Written by makemigrations.
]

[lint]
select = ["F", "E9"]

[lint.per-file-ignores]
# A test parameter named after an imported fixture is how pytest passes it.
"**/tests/**" = ["F811"]
"**/test_*.py" = ["F811"]
"**/conftest.py" = ["F811"]
# LEAN algorithms take their names from `from AlgorithmImports import *`.
"src/sigmarail_lab/v3/lean_algorithm.py" = ["F403", "F405"]
"tests/support/lean_*.py" = ["F403", "F405"]
"""

HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class CheckUnavailable(Exception):
    """The check cannot run here; the message says why."""


def git(*args: str) -> bytes:
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode:
        raise CheckUnavailable(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def changed_lines(diff: str) -> dict[str, set[int]]:
    """The added or edited line numbers of each file in a `git diff --unified=0`."""
    changed: dict[str, set[int]] = {}
    path = ""
    body = 0  # Lines left in the current hunk, whose text can itself look like a header.
    for line in diff.split("\n"):
        if body and line[:1] in ("+", "-"):
            body -= 1
        elif line.startswith("+++ b/"):
            path = line[len("+++ b/"):].rstrip("\t")
        else:
            hunk = HUNK.match(line)
            if hunk:
                removed, start, added = (int(part) if part else 1 for part in hunk.groups())
                body = removed + added
                if added:
                    changed.setdefault(path, set()).update(range(start, start + added))
    return changed


def ruff_command() -> list[str]:
    """Ruff at the pinned version: the installed one, or a cached copy uv or pipx fetches."""
    installed = shutil.which("ruff")
    if installed:
        version = subprocess.run([installed, "--version"], capture_output=True, text=True, timeout=RUFF_SECONDS)
        if version.stdout.split()[1:2] == [RUFF_VERSION]:
            return [installed]
    if shutil.which("uv"):
        return ["uv", "tool", "run", "--from", f"ruff=={RUFF_VERSION}", "ruff"]
    if shutil.which("pipx"):
        return ["pipx", "run", "--spec", f"ruff=={RUFF_VERSION}", "ruff"]
    raise CheckUnavailable(f"ruff {RUFF_VERSION} is not installed, and neither uv nor pipx is here to fetch it")


def ruff_findings(tree: Path) -> list[dict]:
    command = [*ruff_command(), "check", "--config", "ruff.toml", "--no-cache", "--exit-zero",
               "--output-format", "json", "."]
    # Output goes to files: a pipe held open by a child of uv or pipx would outlast the timeout.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        code = subprocess.run(command, cwd=tree, stdout=out, stderr=err, timeout=RUFF_SECONDS).returncode
        out.seek(0)
        err.seek(0)
        if code:
            raise CheckUnavailable(f"ruff did not run: {err.read().decode(errors='replace').strip()[-500:]}")
        return json.loads(out.read())


def findings(base: str, head: str) -> list[tuple[str, int, str]]:
    """(path, line, message) of each finding that starts on a line HEAD adds or edits."""
    merge_base = git("merge-base", base, head).decode().strip()
    diff = git("-c", "core.quotePath=false", "diff", "--unified=0", "--no-color", "--no-ext-diff",
               "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", merge_base, head, "--", "*.py")
    changed = changed_lines(diff.decode(errors="surrogateescape"))
    if not changed:
        return []
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder).resolve()
        for path in changed:
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_bytes(git("show", f"{head}:{path}"))
        (tree / "ruff.toml").write_text(SETTINGS, encoding="utf-8")
        found = []
        for item in ruff_findings(tree):
            path = Path(item["filename"]).resolve().relative_to(tree).as_posix()
            line = item["location"]["row"]
            if line in changed.get(path, ()):
                found.append((path, line, f"{item['code'] or 'syntax'} {item['message']}"))
    return sorted(found)


def escaped(message: str) -> str:
    """A message as a GitHub workflow command takes it."""
    return message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def warning(path: str, line: int, text: str) -> str:
    file = escaped(path).replace(":", "%3A").replace(",", "%2C")
    return f"::warning file={file},line={line}::{escaped(text)}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Warn about likely Python mistakes on changed lines.")
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--github", action="store_true", help="print findings as workflow warnings")
    args = parser.parse_args(argv)
    try:
        found = findings(args.base, args.head)
        for path, line, message in found:
            text = f"{path}:{line}: {message}"
            print(warning(path, line, text) if args.github else text)
        print(f"Python check on changed lines: {len(found)} to look at. It only warns.")
    except Exception as error:  # Whatever goes wrong here must not stop a merge or fail CI.
        reason = f"Python check on changed lines did not run: {error or type(error).__name__}"
        print(f"::warning::{escaped(reason)}" if args.github else reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
