"""Which CI jobs a pull request runs (scripts/ci_changed_areas.py; issue #177)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "ci_changed_areas", Path(__file__).resolve().parents[1] / "scripts" / "ci_changed_areas.py")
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
    (["packages/sigmarail-spec/examples/v3/liquid-rs-leaders.json"], on("python", "lean", "e2e", "e2e_lean")),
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
