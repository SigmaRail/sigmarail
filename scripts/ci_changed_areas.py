#!/usr/bin/env python3
"""Decide which CI areas a pull request touches (the `changes` job in .github/workflows/ci.yml).

    python3 scripts/ci_changed_areas.py changed.txt   # prints name=true|false, one per area

`changed.txt` lists the changed paths, one per line. Workflow and shared test
infrastructure changes test everything. The LEAN jobs are the slowest,
so their areas list only what a LEAN run loads (issue #177):

- `lean` (lean-smoke, lean-paper-minutes): the LEAN integration, the run package and capture, the data path
  the synthetic screener is read through, the backtest worker, and the Spec modules
  the runtime imports. Spec documentation, tests, tools and editing helpers do not count.
- `e2e_lean` (e2e-lean): `lean`, plus the end-to-end stack and the LEAN scenario.

Markdown is text a person or agent reads, so a change to it alone runs no job (#1067), except
Markdown a test reads (`MARKDOWN_READ_BY_TESTS`) and Markdown generated from source (the rows of
docs/architecture/contracts.md, "Generated and copied files", that name a command). The headings
the hooks cite in AGENTS.md and working-rules.md are checked in the `changes` job itself
(scripts/check_hook_citations.py).

Standard library only: the job runs it before installing anything.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EVERYTHING = (".github/*", "conftest.py", "pyproject.toml", "docker-compose.test.yml",
              "scripts/ci_changed_areas.py")

SPEC_RUNTIME = tuple(
    f"packages/sigmarail-spec/{p}"
    for p in (
        "pyproject.toml",
        "src/sigmarail_spec/__init__.py",
        "src/sigmarail_spec/document.py",
        "src/sigmarail_spec/evaluate.py",
        "src/sigmarail_spec/expr.py",
        "src/sigmarail_spec/lang/*",
        "src/sigmarail_spec/lean_framework_parameters.py",
        "src/sigmarail_spec/rules/*",
        "src/sigmarail_spec/run_costs.py",
        "src/sigmarail_spec/strategy/*",
        "src/sigmarail_spec/universe_query*",
        "src/sigmarail_spec/data/*",
        # The LEAN tests run these documents.
        "examples/v3/*",
    )
)

LEAN = (
    "src/sigmarail_lab/*",
    "trading_lab/*",
    "src/sigmarail/sql/*",
    "src/sigmarail/universe.py",
    "src/sigmarail/universe_v3.py",
    "src/sigmarail/v3_capture.py",
    "src/sigmarail/query.py",
    "src/sigmarail/lang/*",
    "src/sigmarail/testing/*",
    "studio/api/lean_universe.py",
    "studio/sigmarail_studio_mcp/backtest_runner/*",
    "deploy/lean/*",
    "tests/test_v3_lean_*.py",
    "tests/support/lean_v3.py",
    "tests/support/lean_paper_broker.py",
    "tests/support/lean_paper_minutes.py",
    "tests/support/lean_paper_restart.py",
    "tests/support/paper_minutes_feed.py",
    "scripts/lean-smoke-local.sh",
    "scripts/docker-slot.sh",
    *SPEC_RUNTIME,
)

AREAS: dict[str, tuple[str, ...]] = {
    "python": ("src/*", "studio/*", "tests/*", "packages/sigmarail-spec/*",
               "trading_lab/*", "packages/backend/*", "packages/workers/*",
               "packages/mcp-gateway/*", "spec/*", "tools/*", "scripts/*",
               # The backend's tests check the MCP's bundled schema and operations (#910).
               "packages/mcp-server/*",
               "packages/webapp-libs/webapp-api-client/graphql/schema/*",
               # The agents' hooks and their wiring, which the unit job tests (#1062, #1067).
               ".claude/hooks/*", ".claude/settings.json",
               # The unit job checks the staging stack, and the frontend container's node_modules
               # list against the packages in the workspace (#1344).
               "deploy/compose.primary.yml", "deploy/frontend-dev.Dockerfile",
               # The backtest worker's startup and the LEAN files it brings (#1541).
               "packages/backtest-worker/*", "deploy/lean/*",
               "packages/*package.json"),
    # webapp-libs: the bundled schema and the types generated from it are checked here (#928).
    "webapp": ("packages/webapp/*", "packages/webapp-libs/*", "packages/internal/*", "package.json",
               "pnpm-lock.yaml", "pnpm-workspace.yaml", "nx.json", "tsconfig*.json",
               "packages/sigmarail-spec/src/sigmarail_spec/data/*",
               # The Studio tests render with the Spec's examples and editing fixtures (#730).
               "packages/sigmarail-spec/examples/*", "packages/sigmarail-spec/tests/fixtures/*"),
    "lean": LEAN,
    # The stack the end-to-end tests build (deploy/compose.e2e.yml).
    "e2e": ("packages/webapp/*", "packages/webapp-libs/*", "packages/internal/*",
            "packages/backend/*", "packages/sigmarail-spec/*", "src/*", "studio/*",
            "deploy/compose.e2e.yml", "scripts/e2e-local.sh", "scripts/docker-slot.sh", "pnpm-lock.yaml",
            "package.json", "packages/backtest-worker/*", "trading_lab/*"),
    # Scenario 6: a backtest queued from Studio runs in LEAN (strategy-run.e2e.ts).
    "e2e_lean": (*LEAN,
                 "deploy/compose.e2e.yml", "scripts/e2e-local.sh", "packages/backtest-worker/*",
                 "packages/backend/apps/sigmarail_bridge/backtest_runs.py",
                 "packages/backend/apps/sigmarail_bridge/models.py",
                 "packages/webapp/e2e/strategy-run.e2e.ts", "packages/webapp/e2e/support.ts",
                 "packages/webapp/playwright.config.ts"),
}

# Markdown a test reads, and the areas whose tests read it.
MARKDOWN_READ_BY_TESTS: dict[str, tuple[str, ...]] = {
    # The generated-files hook reads its table, and tests/test_claude_hooks.py its rows (#1062).
    "docs/architecture/contracts.md": ("python",),
    # test_point_in_time.py compares the "Point in time" table with the code.
    "docs/architecture/data-sources.md": ("python",),
    # test_expression_docs.py runs the README's Python blocks and checks EXPRESSIONS.md.
    "packages/sigmarail-spec/README.md": ("python",),
    "packages/sigmarail-spec/docs/EXPRESSIONS.md": ("python",),
    # A locked Spec source: build.py --check fails when it changes without the lock.
    "studio/AGENTS.md": ("python",),
}


def generated_patterns(root: Path = ROOT) -> list[str]:
    """The paths of the generated rows in contracts.md, read as the generated-files hook reads them."""
    hook = root / ".claude" / "hooks" / "generated_files.py"
    spec = importlib.util.spec_from_file_location("generated_files", hook)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = module.regenerated_rows(root / module.TABLE_FILE)
    return [pattern for patterns, _made_from, _command in rows for pattern in patterns]


def changed_areas(paths: Iterable[str]) -> dict[str, bool]:
    paths = [p for p in paths if p]
    generated = generated_patterns() if any(p.lower().endswith(".md") for p in paths) else []
    matches = lambda path, patterns: any(fnmatch.fnmatch(path, pat) for pat in patterns)
    text = [p for p in paths if p.lower().endswith(".md") and not matches(p, generated)]
    code = [p for p in paths if p not in text]
    read = {area for p in text for area in MARKDOWN_READ_BY_TESTS.get(p, ())}
    hit = lambda patterns: any(matches(p, patterns) for p in code)
    everything = hit(EVERYTHING)
    return {name: everything or name in read or hit(patterns) for name, patterns in AREAS.items()}


def main(argv: list[str]) -> int:
    with open(argv[1], encoding="utf-8") as fh:
        paths = fh.read().split("\n")
    for name, value in changed_areas(paths).items():
        print(f"{name}={'true' if value else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
