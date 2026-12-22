"""Which CI jobs a pull request runs (scripts/ci_changed_areas.py; issue #177)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("ci_changed_areas", ROOT / "scripts" / "ci_changed_areas.py")
ci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci)

NONE = {"python": False, "webapp": False, "lean": False, "e2e": False, "e2e_lean": False}


def on(*names: str) -> dict[str, bool]:
    return {**NONE, **{n: True for n in names}}


@pytest.mark.parametrize(("paths", "expected"), [
    # Documentation only: no job beyond the summary.
    (["docs/adr/0047-point-in-time-classification.md", "docs/adr/README.md"], NONE),
    # Studio only: web checks and the GitHub-hosted e2e, never the workstation's LEAN jobs.
    (["packages/webapp/src/sigmaRail/components/strategyV3/V3ExprEditor.tsx"], on("webapp", "e2e")),
    # Spec editing helpers, docs and tests are not loaded by a LEAN run.
    (["packages/sigmarail-spec/src/sigmarail_spec/edits.py",
      "packages/sigmarail-spec/tests/test_edits.py",
      "packages/sigmarail-spec/docs/language.md"], on("python", "e2e")),
    # Backend views other than run admission.
    (["packages/backend/apps/sigmarail_bridge/strategy_v3.py"], on("python", "e2e")),
    # The MCP's bundled schema and operations, which the backend's tests check (#910).
    (["packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql"], on("python", "webapp", "e2e")),
    # The webapp checks its generated GraphQL types against the bundled schema (#928).
    (["packages/webapp-libs/webapp-api-client/src/graphql/__generated/gql/graphql.ts"], on("webapp", "e2e")),
    (["packages/mcp-server/operations/get-sigmarail-glossary.graphql"], on("python")),
    # The unit job checks the staging stack and the frontend container (#1344).
    (["deploy/compose.primary.yml"], on("python")),
    (["deploy/frontend-dev.Dockerfile"], on("python")),
    (["packages/webapp/package.json"], on("python", "webapp", "e2e")),
    # The unit job regenerates the lineage manifests and checks the extension contracts (#928):
    # their tools, inputs and outputs all run it.
    (["tools/generate_lineage_manifest.py", "tools/generate_extension_contracts.py",
      "spec/lineage-manifest.json", "spec/module-manifest.json"], on("python")),
    (["src/sigmarail/spec/lineage-manifest.json"], on("python", "e2e")),
    (["src/sigmarail/sql/schema/01-schema-data-tables.sql"], on("python", "lean", "e2e", "e2e_lean")),
    (["src/sigmarail/sql/extensions/etf/manifest.json",
      "src/sigmarail/sql/extensions/etf/contract.json"], on("python", "lean", "e2e", "e2e_lean")),
    # What a LEAN run loads.
    (["packages/sigmarail-spec/src/sigmarail_spec/lang/nodes.py"], on("python", "lean", "e2e", "e2e_lean")),
    # A LEAN run loads the examples, and the Studio tests render with them (#730).
    (["packages/sigmarail-spec/examples/v3/liquid-rs-leaders.json"], on("python", "webapp", "lean", "e2e", "e2e_lean")),
    # The Studio tests read the Spec's editing fixtures, such as the served authoring (#730).
    (["packages/sigmarail-spec/tests/fixtures/editing/authoring.json"], on("python", "webapp", "e2e")),
    (["src/sigmarail/v3_capture.py"], on("python", "lean", "e2e", "e2e_lean")),
    (["src/sigmarail_lab/v3/runtime.py"], on("python", "lean", "e2e", "e2e_lean")),
    (["studio/sigmarail_studio_mcp/backtest_runner/runner.py"], on("python", "lean", "e2e", "e2e_lean")),
    (["trading_lab/sigmarail_spec/lang/nodes.py"], on("python", "lean", "e2e", "e2e_lean")),
    # The LEAN e2e scenario and its stack, without lean-smoke.
    (["packages/webapp/e2e/strategy-run.e2e.ts"], on("webapp", "e2e", "e2e_lean")),
    (["deploy/compose.e2e.yml"], on("e2e", "e2e_lean")),
    # The Docker slot the workstation's LEAN jobs and live backtests share (#197).
    (["scripts/docker-slot.sh"], on("python", "lean", "e2e", "e2e_lean")),
    (["packages/backend/apps/sigmarail_bridge/backtest_runs.py"], on("python", "e2e", "e2e_lean")),
    # The agents' hooks and the table of generated files they read: the unit job tests them (#1062).
    ([".claude/hooks/bash_guard.py"], on("python")),
    ([".claude/settings.json"], on("python")),
    (["docs/architecture/contracts.md"], on("python")),
    # Text a person or agent reads runs no job (#1067): role and skill files, guidance, records.
    ([".claude/agents/reviewer.md"], NONE),
    ([".agents/skills/cycle/SKILL.md", ".claude/skills/served-text/SKILL.md"], NONE),
    (["packages/sigmarail-spec/AGENTS.md"], NONE),
    (["studio/README.md", "packages/backend/README.md", "trading_lab/README.md"], NONE),
    (["src/sigmarail/README.md", "packages/webapp/README.md", ".github/pull_request_template.md"], NONE),
    # The changes job checks the headings the hooks cite in these, without the test jobs.
    (["AGENTS.md", "docs/architecture/working-rules.md"], NONE),
    # Markdown a test or check reads runs that test.
    (["studio/AGENTS.md"], on("python")),
    (["packages/sigmarail-spec/README.md"], on("python")),
    (["packages/sigmarail-spec/docs/EXPRESSIONS.md"], on("python")),
    (["docs/architecture/data-sources.md"], on("python")),
    # Markdown generated from source (contracts.md, "Generated and copied files") runs its check.
    (["packages/sigmarail-spec/src/sigmarail_spec/data/fields/README.md"],
     on("python", "webapp", "lean", "e2e", "e2e_lean")),
    (["trading_lab/sigmarail_spec/README.md"], on("python", "lean", "e2e", "e2e_lean")),
    # Text alongside code: the code decides.
    ([".claude/agents/reviewer.md", "packages/backend/apps/sigmarail_bridge/strategy_v3.py"],
     on("python", "e2e")),
    # Workflow, shared test configuration and this classifier: everything.
    ([".github/workflows/ci.yml"], {k: True for k in NONE}),
    (["scripts/ci_changed_areas.py"], {k: True for k in NONE}),
    ([], NONE),
])
def test_changed_areas(paths, expected):
    assert ci.changed_areas(paths) == expected


def test_main_prints_one_line_per_area(tmp_path, capsys):
    changed = tmp_path / "changed.txt"
    changed.write_text("docs/adr/README.md\n\n", encoding="utf-8")
    assert ci.main(["ci_changed_areas.py", str(changed)]) == 0
    assert capsys.readouterr().out.splitlines() == [f"{k}=false" for k in NONE]


def test_markdown_generated_from_source_comes_from_the_contracts_table():
    # The generated rows of docs/architecture/contracts.md, "Generated and copied files", with a
    # "Regenerate with" command; rows written by hand are not among them.
    assert ci.generated_patterns() == [
        "packages/sigmarail-spec/src/sigmarail_spec/data/**",
        "docs/guide/glossary.md",
        "packages/sigmarail-spec/spec/sources.lock.json",
        "trading_lab/sigmarail_spec/**",
        "packages/sigmarail-spec/tests/fixtures/editing/**",
        "packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql",
        "packages/webapp-libs/webapp-api-client/src/graphql/__generated/**",
        "spec/lineage-manifest.json",
        "spec/module-manifest.json",
        "src/sigmarail/spec/**",
        "src/sigmarail/sql/extensions/*/contract.json",
        "pnpm-lock.yaml",
        "packages/backend/uv.lock",
    ]


def test_ci_runs_the_citation_check_and_reports_on_every_pull_request():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    # Jobs are skipped through the changes job, never by path filters on the trigger: a workflow
    # that never starts leaves the required ci-ok check waiting (#1067).
    triggers = workflow[True]  # YAML 1.1 reads the key `on` as true.
    assert [key for event in triggers.values() if event for key in event
            if key in ("paths", "paths-ignore")] == []
    jobs = workflow["jobs"]
    runs = [step.get("run") for step in jobs["changes"]["steps"]]
    assert "python3 scripts/check_hook_citations.py" in runs
    # A rename lists both names, so a .py renamed to .md still runs the jobs for the .py.
    lines = [line.strip() for run in runs if run for line in run.splitlines()]
    assert 'git diff --no-renames --name-only "$BASE_SHA"...HEAD > changed.txt' in lines
    assert "if" not in jobs["changes"]
    assert jobs["ci-ok"]["if"] == "always()"
    assert sorted(jobs["ci-ok"]["needs"]) == sorted(
        name for name, job in jobs.items() if name not in ("ci-ok", "publish-spec"))
