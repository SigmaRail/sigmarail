"""Artifact redaction keeps its answers while working out each key once (#604)."""

from __future__ import annotations

from sigmarail.features import artifact_redaction as ar
from sigmarail.features.artifact_redaction import REDACTED, SAFE_ERROR, sanitize_artifact


def test_credentials_errors_and_configuration_are_still_redacted():
    out = sanitize_artifact({
        "api_key": "abc", "Password": "p", "token": "t",
        "error": "boom with details",
        "algorithmConfiguration": "opaque settings",
        "orders": [{"symbol": "AAPL", "quantity": 10}],
        "note": "DB_PASSWORD=hunter2",
    })
    assert out["api_key"] == out["Password"] == out["token"] == REDACTED
    assert out["error"] == SAFE_ERROR
    assert out["algorithmConfiguration"] == REDACTED  # opaque configuration is withheld
    assert out["orders"] == [{"symbol": "AAPL", "quantity": 10}]
    assert out["note"] == f"DB_PASSWORD={REDACTED}"


def test_a_repeated_key_is_worked_out_once():
    ar._normalized.cache_clear()
    ar._credential.cache_clear()
    sessions = [{"session": f"2026-01-{i % 28 + 1:02d}", "orders": [{"symbol": "X", "qty": 1}]} for i in range(500)]
    out = sanitize_artifact({"sessions": sessions})
    assert out == {"sessions": sessions}
    # Five distinct keys, visited about 1,500 times: nearly every check is a cache hit.
    assert ar._credential.cache_info().misses <= 6
    assert ar._credential.cache_info().hits >= 1000
