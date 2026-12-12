#!/usr/bin/env python3
"""PostToolUse hook for Edit: text the end-to-end tests still look for (#1062, A7).

After an edit to a file under packages/webapp/src/, it finds each string literal or JSX text
of 12 or more characters the edit removed, and lists the files in packages/webapp/e2e/ that
still contain it. The finding goes to the agent as `additionalContext` in the hook's JSON
output (plain output never reaches it). It reports and never blocks: it always exits 0, and
prints nothing when there is nothing to report. Standard library only; runs on Python 3.9.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SOURCE = Path("packages/webapp/src")
E2E = Path("packages/webapp/e2e")
MIN_LENGTH = 12
LITERAL = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`([^`$]*)`")
JSX_TEXT = re.compile(r">([^<>{}]+)<")
INTRO = ("The edit removed text the end-to-end tests in packages/webapp/e2e/ still look for. "
         "Change those tests in the same commit, or keep the text:\n")


def texts(source: str) -> set[str]:
    found = {next(g for g in m.groups() if g is not None) for m in LITERAL.finditer(source)}
    found |= {" ".join(m.group(1).split()) for m in JSX_TEXT.finditer(source)}
    return {t for t in found if len(t) >= MIN_LENGTH}


def find_root(path: Path) -> Path | None:
    for parent in path.parents:
        if (parent / E2E).is_dir():
            return parent
    return None


def report(root: Path, removed: set[str]) -> list[str]:
    e2e_files: dict[str, str] = {}
    for f in sorted((root / E2E).rglob("*")):
        if f.is_file():
            try:
                e2e_files[f.relative_to(root).as_posix()] = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    lines = []
    for text in sorted(removed):
        hits = [name for name, body in e2e_files.items() if text in body]
        if hits:
            lines.append(f"- {json.dumps(text, ensure_ascii=False)}: {', '.join(hits)}")
    return lines


def edits(tool_input: dict) -> list[dict]:
    if isinstance(tool_input.get("edits"), list):  # MultiEdit
        return [e for e in tool_input["edits"] if isinstance(e, dict)]
    return [tool_input]


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    tool_input = call.get("tool_input") or {}
    file_path = tool_input.get("file_path")
    if not isinstance(file_path, str) or not file_path:
        return 0
    path = Path(file_path)
    root = find_root(path) if path.is_absolute() else None
    if root is None or SOURCE not in path.relative_to(root).parents:
        return 0
    removed: set[str] = set()
    for edit in edits(tool_input):
        old, new = edit.get("old_string") or "", edit.get("new_string") or ""
        removed |= texts(old) - texts(new)
    lines = report(root, removed) if removed else []
    if lines:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": INTRO + "\n".join(lines),
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
