"""LEAN entry point for the version 3 harness; staged as the project's main.py."""

from pathlib import Path
import sys

# LEAN may start Python with its engine directory as the working directory. The
# staged project is mounted at /LeanCLI; put it first so its bundled packages load.
_project_root = str(Path(__file__).resolve().parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from sigmarail_lab.v3.lean_algorithm import SigmaRailV3Algorithm as _SigmaRailV3Algorithm


class SigmaRailV3Algorithm(_SigmaRailV3Algorithm):
    """LEAN-discoverable entry point delegating behavior to sigmarail_lab.v3."""

    pass


__all__ = ["SigmaRailV3Algorithm"]
