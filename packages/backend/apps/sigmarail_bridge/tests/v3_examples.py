"""The Spec's example strategies (packages/sigmarail-spec/examples/v3), shared by the backend tests.

The Spec is installed into the backend's environment as a package, which leaves its examples
behind, so they are read from the repository checkout. A test skips only where neither copy
exists, such as inside the backend image.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_CANDIDATES = (
    Path(__file__).resolve().parents[4] / "sigmarail-spec" / "examples" / "v3",
)


def examples_dir() -> Path:
    import sigmarail_spec

    installed = Path(sigmarail_spec.__file__).resolve().parents[2] / "examples" / "v3"
    for path in (installed, *_CANDIDATES):
        if path.is_dir():
            return path
    pytest.skip("the Spec examples are not available")


def example(name: str) -> dict:
    return json.loads((examples_dir() / f"{name}.json").read_text(encoding="utf-8"))


def at_the_open(document: dict) -> dict:
    """A copy of an example that trades at the open (ADR 0096): live paper trading runs only that
    mode (rule 7), so a deployment test needs it. Market orders at the close become market orders
    at the open, which is what before_open places."""
    out = json.loads(json.dumps(document))
    out["schedule"] = {"decide": "before_open", "minutes": 30}
    for rule in out.get("execution", {}).get("rules", []):
        for action in rule.get("then", []):
            if action.get("type") == "order" and action.get("session") == "close":
                action["session"] = "open"
    return out
