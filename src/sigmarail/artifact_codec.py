"""Store large run artifacts compressed, and read every artifact the same way (#187).

``strategy_run_artifacts.artifact_json`` holds JSON. An artifact up to :data:`INLINE_BYTES`
is stored as it is. A larger one, such as a two-year run's ``v3_sessions``, is stored as a
small JSON envelope holding its gzip-compressed bytes in base64::

    {"kind": "sigmarail.compressed_artifact", "version": 1, "encoding": "gzip+base64",
     "json_bytes": <n>, "sha256": "<hex of the JSON bytes>", "data": "<base64>"}

A backtest's session record file (:mod:`sigmarail_lab.v3.session_record_file`) is compressed
already and is stored as it is, whatever its size. :mod:`.features.session_record` reads it.

Readers call :func:`loads` (or :func:`decode`) for every artifact, so both forms read back to
the same JSON. The envelope's key order is fixed so it is recognised without parsing a large
artifact twice.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from typing import Any

from sigmarail_lab.v3.limits import SESSION_RECORD_MAX_JSON_BYTES, SESSION_RECORD_MAX_STORED_BYTES
from sigmarail_lab.v3.session_record_file import is_record_file

COMPRESSED_KIND = "sigmarail.compressed_artifact"
#: Artifacts up to this many bytes of JSON are stored uncompressed.
INLINE_BYTES = 4_000_000
#: Largest artifact JSON stored, before compression: the largest session record SigmaRail
#: supports (#206). Other artifacts are far smaller.
MAX_JSON_BYTES = SESSION_RECORD_MAX_JSON_BYTES

_PREFIX = '{"kind":"' + COMPRESSED_KIND + '"'


class ArtifactCodecError(ValueError):
    """A compressed artifact is malformed or does not match its digest."""


def encode(text: str, *, inline_bytes: int = INLINE_BYTES) -> str:
    """The stored form of an artifact's JSON text."""
    raw = text.encode("utf-8")
    if is_record_file(text):
        if len(raw) > SESSION_RECORD_MAX_STORED_BYTES:
            raise ArtifactCodecError(
                f"the session record is {len(raw)} bytes, above the supported {SESSION_RECORD_MAX_STORED_BYTES}")
        return text
    if len(raw) > MAX_JSON_BYTES:
        raise ArtifactCodecError(f"artifact JSON is {len(raw)} bytes, above the supported {MAX_JSON_BYTES}")
    if len(raw) <= inline_bytes:
        return text
    envelope = {
        "kind": COMPRESSED_KIND,
        "version": 1,
        "encoding": "gzip+base64",
        "json_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "data": base64.b64encode(gzip.compress(raw, compresslevel=6, mtime=0)).decode("ascii"),
    }
    return json.dumps(envelope, separators=(",", ":"))


def is_compressed(text: Any) -> bool:
    return isinstance(text, str) and text.startswith(_PREFIX)


def decode(text: Any) -> Any:
    """The artifact's JSON text, from either stored form. Other values pass through."""
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8", errors="replace")
    if not is_compressed(text):
        return text
    try:
        envelope = json.loads(text)
        if envelope.get("version") != 1 or envelope.get("encoding") != "gzip+base64":
            raise ArtifactCodecError("unsupported compressed artifact")
        raw = gzip.decompress(base64.b64decode(envelope["data"]))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise ArtifactCodecError(f"malformed compressed artifact: {exc}") from exc
    if len(raw) != envelope.get("json_bytes") or hashlib.sha256(raw).hexdigest() != envelope.get("sha256"):
        raise ArtifactCodecError("compressed artifact does not match its digest")
    return raw.decode("utf-8")


def loads(text: Any, **kwargs: Any) -> Any:
    """``json.loads`` of an artifact in either stored form; dicts and lists pass through."""
    if isinstance(text, (dict, list)):
        return text
    return json.loads(decode(text), **kwargs)
