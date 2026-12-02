"""Large run artifacts are stored compressed and read back unchanged (#187)."""

from __future__ import annotations

import json

import pytest

from sigmarail.artifact_codec import (
    COMPRESSED_KIND,
    INLINE_BYTES,
    ArtifactCodecError,
    decode,
    encode,
    is_compressed,
    loads,
)


def _big(n_sessions: int = 30_000) -> str:
    return json.dumps({"sessions": [{"session": f"s{i}", "cash": i * 1.5} for i in range(n_sessions)]})


def test_a_small_artifact_is_stored_as_it_is():
    text = json.dumps({"a": 1})
    assert encode(text) == text and not is_compressed(text)
    assert loads(text) == {"a": 1}


def test_a_large_artifact_is_stored_compressed_and_reads_back_unchanged():
    text = _big()
    assert len(text.encode()) > 1_000_000
    stored = encode(text, inline_bytes=1_000_000)

    assert is_compressed(stored) and len(stored) < len(text) / 3
    envelope = json.loads(stored)
    assert (envelope["kind"], envelope["encoding"], envelope["json_bytes"]) == (COMPRESSED_KIND, "gzip+base64", len(text))
    assert decode(stored) == text
    assert loads(stored) == json.loads(text)


def test_the_default_threshold_keeps_ordinary_artifacts_inline():
    assert INLINE_BYTES >= 1_000_000
    assert not is_compressed(encode(json.dumps({"x": "y" * 1000})))


def test_a_tampered_compressed_artifact_is_refused():
    envelope = json.loads(encode(_big(), inline_bytes=1000))
    envelope["sha256"] = "0" * 64
    with pytest.raises(ArtifactCodecError, match="digest"):
        decode(json.dumps(envelope, separators=(",", ":")))


def test_parsed_values_pass_through():
    assert loads({"a": 1}) == {"a": 1} and loads([1]) == [1]
