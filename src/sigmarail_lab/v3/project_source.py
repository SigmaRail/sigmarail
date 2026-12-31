"""The maintained source a version 3 LEAN project holds, for backtests and paper alike (#1007).

A project gets the version 3 package and what it reads, nothing else: ``sigmarail_lab/v3`` with
an empty package root, the generated ``sigmarail_spec`` subset and the config template, plus the
two scripts a backtest runs from the project: the LEAN CLI wrapper, and the script that records
the run, with the ``sigmarail_lab/models`` it imports. ``v3/lean_main.py`` is the project's
``main.py``. A paper run also asks for its prices, so the price source is copied with the Alpaca
module it imports (ADR 0156); the rest of ``sigmarail_lab/live`` is the runner's and stays out.
"""

from __future__ import annotations

import shutil
from pathlib import Path

#: Copied from ``trading_lab/``: the generated Spec subset, the config template, and the scripts
#: the backtest runner launches from the project (the LEAN CLI wrapper, the run recorder).
LAB_PATHS = ("sigmarail_spec", "config.json.template", "scripts/lean_backtest_composite.py",
             "scripts/insert_strategy_run.py")
#: Copied from ``src/sigmarail_lab/``: the empty package root, the version 3 package, the run
#: records ``scripts/insert_strategy_run.py`` imports, and the paper price source.
PACKAGE_PATHS = ("__init__.py", "v3", "models", "live/__init__.py", "live/alpaca.py", "live/minute_prices.py")
ENTRY_POINT = "v3/lean_main.py"

_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".DS_Store")


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, ignore=_IGNORE)
    else:
        shutil.copyfile(source, target)


def stage_v3_source(repo_root: Path, destination: Path) -> None:
    """Copy the version 3 source into ``destination``, a folder that must not exist yet."""
    lab, package = repo_root / "trading_lab", repo_root / "src" / "sigmarail_lab"
    missing = [str(p) for p in [*(lab / x for x in LAB_PATHS), *(package / x for x in PACKAGE_PATHS)]
               if not p.exists()]
    if missing:
        raise FileNotFoundError(f"the version 3 project source is incomplete: {', '.join(missing)}")
    destination.mkdir(parents=True)
    for path in LAB_PATHS:
        _copy(lab / path, destination / path)
    for path in PACKAGE_PATHS:
        _copy(package / path, destination / "sigmarail_lab" / path)
    shutil.copyfile(package / ENTRY_POINT, destination / "main.py")


__all__ = ["ENTRY_POINT", "LAB_PATHS", "PACKAGE_PATHS", "stage_v3_source"]
