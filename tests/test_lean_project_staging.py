"""Fast checks for the SigmaRail-generated LEAN project snapshot."""

from __future__ import annotations

import json
from pathlib import Path

from sigmarail_studio_mcp.backtest_runner.project_staging import stage_lean_project
from sigmarail_studio_mcp.backtest_runner.project_registry import default_project_id, get_project


REPO_ROOT = Path(__file__).resolve().parents[1]


def _tree(root: Path) -> set[str]:
    """The staged project's top-level entries and its ``sigmarail_lab`` package's."""
    return {p.name for p in root.iterdir()} | {
        f"sigmarail_lab/{p.name}" for p in (root / "sigmarail_lab").iterdir() if p.name != "__pycache__"}


#: A version 3 project holds this source and nothing of schema 2 (#1007); a backtest adds its
#: metadata files, and a paper deployment its package and capture folder.
V3_SOURCE = {"main.py", "config.json.template", "scripts", "sigmarail_spec", "sigmarail_lab",
             "sigmarail_lab/__init__.py", "sigmarail_lab/v3", "sigmarail_lab/models", "sigmarail_lab/live"}

#: Of the live package, only the paper price source and what it imports (ADR 0156), not the runner.
LIVE_SOURCE = {"__init__.py", "alpaca.py", "minute_prices.py"}


def test_stages_isolated_project_with_lab_code_and_selected_strategy(tmp_path: Path) -> None:
    first = stage_lean_project(tmp_path, job_id="job-001", strategy_id="strategy-abc")

    assert first.project_name == str(first.root)
    assert (first.root / "main.py").read_bytes() == (REPO_ROOT / "src/sigmarail_lab/v3/lean_main.py").read_bytes()
    assert (first.root / "sigmarail_lab" / "v3" / "lean_algorithm.py").is_file()
    assert (first.root / "sigmarail_spec" / "strategy" / "compiler.py").is_file()
    assert (first.root / "scripts" / "lean_backtest_composite.py").is_file()
    assert _tree(first.root) == V3_SOURCE | {"config.json", "sigmarail-run.json"}

    config = json.loads((first.root / "config.json").read_text(encoding="utf-8"))
    assert config["algorithm-type-name"] == "SigmaRailV3Algorithm"
    assert config["parameters"]["sigmarail-strategy-id"] == "strategy-abc"
    assert "CLICKHOUSE_PASSWORD" not in json.dumps(config)

    manifest = json.loads((first.root / "sigmarail-run.json").read_text(encoding="utf-8"))
    assert manifest == {
        "job_id": "job-001",
        "strategy_id": "strategy-abc",
        "source_sha256": first.source_sha256,
    }


def test_the_staged_run_recorder_imports_from_the_project(tmp_path: Path) -> None:
    """The runner records a backtest with the project's own ``scripts/insert_strategy_run.py``;
    its ``sigmarail_lab`` imports must resolve inside the staged project (#1007)."""
    import subprocess
    import sys

    staged = stage_lean_project(tmp_path, job_id="job-rec", strategy_id="strategy-abc")
    assert sorted(p.name for p in (staged.root / "scripts").iterdir()) == [
        "insert_strategy_run.py", "lean_backtest_composite.py"]
    probe = (
        "import runpy, sys; sys.argv = ['insert_strategy_run.py', '--help']; "
        f"runpy.run_path({str(staged.root / 'scripts' / 'insert_strategy_run.py')!r}, run_name='__main__')"
    )
    # Run from the project with only the project (and the installed packages) importable.
    result = subprocess.run([sys.executable, "-I", "-c", probe], cwd=staged.root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "sigmarail_lab" not in result.stderr


def test_a_paper_project_stages_the_same_source(tmp_path: Path) -> None:
    from sigmarail_lab.live import project

    folder = project.deployment_folder(tmp_path, "dep-1")
    project.stage(folder, repo_root=REPO_ROOT, package={"hashes": {"package": "p" * 64}}, deployment_id="dep-1")

    assert _tree(folder.project) == V3_SOURCE | {"config.json", project.RUN_PACKAGE_FILE, "capture"}
    assert {p.name for p in (folder.project / "sigmarail_lab" / "live").iterdir()} == LIVE_SOURCE
    assert not any(p.name in {"ir", "runtime", "lean"} for p in folder.project.rglob("*") if p.is_dir())


_OWN_PACKAGES = ("sigmarail_lab", "sigmarail_spec")


def _unresolved_own_imports(root: Path) -> list[str]:
    """Every ``sigmarail_lab``/``sigmarail_spec`` import in the staged project, lazy ones included,
    that names no module inside it. A LEAN container runs ``main.py`` with only the project on
    ``PYTHONPATH`` (``live.engine``, the LEAN CLI), so these must all resolve here."""
    import ast

    def exists(dotted: str) -> bool:
        path = root.joinpath(*dotted.split("."))
        return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()

    missing = []
    for file in sorted(root.rglob("*.py")):
        rel = file.relative_to(root)
        package = list(rel.parent.parts)
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    base = ".".join(package[: len(package) - node.level + 1] + ([base] if base else []))
                # ``from pkg import name``: name is a submodule or an attribute of pkg.
                names = [f"{base}.{alias.name}" if exists(f"{base}.{alias.name}") else base
                         for alias in node.names]
            else:
                continue
            for name in names:
                if name.split(".")[0] in _OWN_PACKAGES and not exists(name):
                    missing.append(f"{rel}:{node.lineno} {name}")
    return missing


def test_a_staged_backtest_project_imports_only_what_it_holds(tmp_path: Path) -> None:
    staged = stage_lean_project(tmp_path, job_id="job-imports", strategy_id="strategy-abc")
    assert _unresolved_own_imports(staged.root) == []


def test_a_staged_paper_project_imports_only_what_it_holds(tmp_path: Path) -> None:
    from sigmarail_lab.live import project

    folder = project.deployment_folder(tmp_path, "dep-imports")
    project.stage(folder, repo_root=REPO_ROOT, package={"hashes": {"package": "p" * 64}},
                  deployment_id="dep-imports")
    assert (folder.project / "main.py").read_bytes() == (
        REPO_ROOT / "src/sigmarail_lab/v3/lean_main.py").read_bytes()
    assert _unresolved_own_imports(folder.project) == []


def test_the_import_check_sees_a_missing_module(tmp_path: Path) -> None:
    (tmp_path / "sigmarail_lab").mkdir()
    (tmp_path / "sigmarail_lab" / "__init__.py").write_text("")
    (tmp_path / "main.py").write_text("def f():\n    from sigmarail_lab.runtime import ch_http\n")
    assert _unresolved_own_imports(tmp_path) == ["main.py:2 sigmarail_lab.runtime"]


def test_rejects_path_traversal_in_job_id(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(ValueError, match="job_id"):
        stage_lean_project(tmp_path, job_id="../escape", strategy_id="strategy-abc")


def test_registry_resolves_canonical_project_id(tmp_path: Path) -> None:
    (tmp_path / "lean.json").write_text("{}", encoding="utf-8")
    assert default_project_id() == "SigmaRailTradingLab"

    project = get_project("SigmaRailTradingLab", root=tmp_path)

    assert project["id"] == "SigmaRailTradingLab"
    assert project["generated_project"] is True
    assert Path(project["composite_wrapper"]).is_file()


def test_lean_workspace_defaults_inside_sigma_rail_checkout(
    monkeypatch, tmp_path: Path
) -> None:
    from sigmarail_studio_mcp.backtest_runner.project_registry import lean_workspace_root

    root = tmp_path / ".sigmarail" / "lean"
    monkeypatch.setenv("SIGMARAIL_LEAN_WORKSPACE_ROOT", str(root))
    workspace = lean_workspace_root()

    assert workspace == root
    assert json.loads((workspace / "lean.json").read_text(encoding="utf-8")) == {
        "id": "sigmarail-local",
        "job-organization-id": "sigmarail-local",
        "data-folder": "data",
    }
