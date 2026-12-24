"""The Spec's example strategies, read through its loader (ADR 0074), shared by the backend tests."""

from __future__ import annotations

import json

from sigmarail_spec.examples import list_v3_examples


def example(name: str) -> dict:
    return next(row["document"] for row in list_v3_examples() if row["id"] == name)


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
