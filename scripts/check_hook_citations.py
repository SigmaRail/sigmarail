#!/usr/bin/env python3
"""Each rule a hook in .claude/hooks/ cites by file and heading is a heading in that file.

    python3 scripts/check_hook_citations.py [ROOT]

A blocked tool call names its rule as (file, "heading"), for example (AGENTS.md, "Hard rules");
a heading that moved would point the agent nowhere. Prints one line per citation whose file has
no such `## ` heading and exits 1; prints nothing and exits 0 when every one is there.

CI's `changes` job runs this on every pull request, so a change to AGENTS.md or
docs/architecture/working-rules.md is checked without starting the test jobs (#1067).
Standard library only: the job runs it before installing anything.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

CITATION = re.compile(r'\(([\w./-]+\.md), "([^"]+)"\)')
MESSAGE = ('{path} has no heading "## {heading}", which a hook in .claude/hooks/ cites. '
           "Keep the heading, or change the hook's citation in the same pull request.")


def cited(root: Path) -> set[tuple[str, str]]:
    """The (file, heading) pairs in the string constants of each hook."""
    found: set[tuple[str, str]] = set()
    for hook in sorted((root / ".claude" / "hooks").glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"hook_{hook.stem}", hook)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for value in vars(module).values():
            if isinstance(value, str):
                found |= set(CITATION.findall(value))
    return found


def missing(root: Path) -> list[tuple[str, str]]:
    """The cited pairs whose file is absent or has no `## <heading>` line."""
    absent = []
    for path, heading in sorted(cited(root)):
        file = root / path
        lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
        if not any(line.startswith(f"## {heading}") for line in lines):
            absent.append((path, heading))
    return absent


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    absent = missing(root)
    for path, heading in absent:
        print(MESSAGE.format(path=path, heading=heading), file=sys.stderr)
    return 1 if absent else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
