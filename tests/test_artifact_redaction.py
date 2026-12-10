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


# #860: sanitize_json_text gives sanitize_artifact(json.loads(text)) and skips the walk only when
# the text proves the walk would change nothing.
import json

import pytest

from sigmarail.features.artifact_redaction import sanitize_json_text

PLAIN = {"kind": "sigmarail.v3.sessions", "run_spec": {"data_snapshot": "clickhouse:8123/db;capture=sha256:ab"},
         "slot_records": [{"session": "2025-06-02", "alpha": [{"symbol": "KEY", "status": "matched",
                                                               "message": "fill: market on close", "v": 1.5,
                                                               "flags": [True, None, 3]}]}]}
TRICKY = [
    {"slot_records": [{"token": "abc"}]},                      # credential key
    {"orders": [{"error": "boom"}]},                           # error key
    {"run": {"parameters": "opaque"}}, {"env": ["A=1"]},       # configuration keys
    {"note": "DB_PASSWORD=hunter2"}, {"note": "mode=fast"},    # name=value strings
    {"note": "{\"token\": \"x\"}"}, {"note": "[1, 2]"}, {"note": "  {x"}, {"note": "\"q\""},
    {"note": "été"}, {"password": 1}, {"note": "[REDACTED]"}, {"api_key": None},
    {"deep": json.loads("[" * 70 + "]" * 70)},
]
# Values that only look like keys, a tab inside a string, nesting within the limit: unchanged.
UNCHANGED = [{"name": "password"}, {"symbol": "KEY"}, {"note": "tab\tinside"},
             {"ok": json.loads("[" * 63 + "1" + "]" * 63)}]
# JSON text whose escapes hide a credential key or an assignment from a plain text search.
ESCAPED = ['{"p\\u0061ssword":"x"}', '{"note":"token\\u003dx"}', '{"note":"a\\u003db"}', '{"ok":"caf\\u00e9"}']


@pytest.mark.parametrize("value", [PLAIN, *TRICKY, *UNCHANGED])
@pytest.mark.parametrize("compact", [True, False])
def test_sanitize_json_text_matches_the_walk(value, compact):
    text = json.dumps(value, separators=(",", ":") if compact else None, ensure_ascii=compact)

    assert sanitize_json_text(text) == sanitize_artifact(json.loads(text))


@pytest.mark.parametrize("text", ESCAPED)
def test_escaped_text_matches_the_walk(text):
    assert sanitize_json_text(text) == sanitize_artifact(json.loads(text))


def test_a_plain_record_is_proved_unchanged_without_the_walk(monkeypatch):
    text = json.dumps(PLAIN, separators=(",", ":"))
    monkeypatch.setattr(ar, "sanitize_artifact", lambda *a, **k: pytest.fail("walked a plain record"))

    assert sanitize_json_text(text) == PLAIN


@pytest.mark.parametrize("value", TRICKY)
def test_a_record_redaction_could_change_is_walked(value):
    assert ar._changes_nothing(json.dumps(value, separators=(",", ":"))) is False


@pytest.mark.parametrize("value", [PLAIN, UNCHANGED[0], UNCHANGED[1], UNCHANGED[3]])
def test_a_value_that_only_looks_like_a_key_is_not_walked(value):
    assert ar._changes_nothing(json.dumps(value, separators=(",", ":"))) is True


def test_an_escaped_credential_key_or_assignment_is_walked():
    assert [ar._changes_nothing(text) for text in ESCAPED[:3]] == [False, False, False]


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 64])
@pytest.mark.parametrize("value", [PLAIN, *TRICKY, *UNCHANGED])
def test_the_proof_reads_the_text_in_pieces_with_the_same_answer(value, chunk):
    text = json.dumps(value, separators=(",", ":"))

    assert ar._changes_nothing(text, chunk) is ar._changes_nothing(text, 1 << 30)


def test_a_credential_key_cut_at_a_piece_boundary_is_found():
    text = json.dumps({"a": "KEY", "b": [{"x": 1}, {"KEY": 2}]}, separators=(",", ":"))

    assert [ar._changes_nothing(text, chunk) for chunk in range(1, len(text) + 1)] == [False] * len(text)
