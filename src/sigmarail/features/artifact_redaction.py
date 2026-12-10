"""Non-mutating output sanitization for run/report artifacts (never storage)."""
from __future__ import annotations

from functools import lru_cache, wraps
from itertools import compress, repeat
import json
import re
from typing import Any

REDACTED = "[REDACTED]"
SAFE_ERROR = "Unable to load run/report data"


# #604: these key checks are pure and a run's artifact repeats a small set of keys hundreds of
# thousands of times, so each key is worked out once. Same answers; about a third of the time.
@lru_cache(maxsize=8192)
def _normalized(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.casefold())


@lru_cache(maxsize=8192)
def _credential(key: str) -> bool:
    name = _normalized(key)
    return any(part in name for part in (
        "password", "passwd", "secret", "token", "apikey", "accesskey",
        "privatekey", "consumerkey", "authorization", "credential",
    )) or name in {"pwd", "auth", "key"}


@lru_cache(maxsize=8192)
def _configuration(key: str) -> bool:
    return _normalized(key) in {
        "config", "configuration", "configjson", "configurationjson",
        "environment", "env", "extraenv", "artifactjson", "parameters",
        "leanconfig", "dockerconfig", "extradockerconfig",
        "algorithmconfiguration", "algorithmconfigurationjson",
    }


def sanitize_artifact(value: Any, *, configuration: bool = False, _depth: int = 0,
                      _within_configuration: bool = False, _environment: bool = False) -> Any:
    """Copy containers, redact credentials, and retain JSON strings as strings.

    Opaque non-configuration strings are preserved; this is not secret scanning.
    Malformed/opaque configuration is withheld, without logging its contents.
    """
    if _depth > 64:
        return REDACTED
    def visit(item: Any, config: bool = False, environment: bool = False) -> Any:
        return sanitize_artifact(
            item, configuration=config, _depth=_depth + 1,
            _within_configuration=_within_configuration or configuration,
            _environment=environment,
        )

    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            name = _normalized(str(key))
            if _credential(str(key)):
                result[key] = REDACTED
            elif name in {"error", "errormessage", "exception", "traceback"}:
                result[key] = SAFE_ERROR if item else item
            else:
                result[key] = visit(item, _configuration(str(key)), name in {"env", "extraenv", "environment"})
        return result
    if isinstance(value, (list, tuple)):
        items = [visit(item, configuration, _environment) for item in value]
        return tuple(items) if isinstance(value, tuple) else items
    if isinstance(value, str):
        if value == REDACTED:
            return value
        stripped = value.lstrip()
        if stripped.startswith(('{', '[', '"')):
            try:
                decoded = json.loads(value)
            except (ValueError, RecursionError):
                return REDACTED if configuration or _within_configuration else value
            return json.dumps(visit(decoded, configuration, _environment), ensure_ascii=False)
        if "=" in value and (not configuration or _environment):
            key, item = value.split("=", 1)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                return key + "=" + (REDACTED if _credential(key) else visit(item, _configuration(key)))
        if configuration:
            return REDACTED
    return value


_ERROR_OR_ENVIRONMENT = frozenset({"error", "errormessage", "exception", "traceback", "env", "extraenv", "environment"})
_NOT_BRACKETS = bytes(b for b in range(256) if b not in b"[]{}")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _sensitive_key(key: str) -> bool:
    """A key whose value ``sanitize_artifact`` redacts or treats as configuration."""
    return bool(_credential(key) or _configuration(key) or _normalized(key) in _ERROR_OR_ENVIRONMENT)


#: The proof reads the text in pieces of about this many characters, so its memory stays small.
_CHUNK = 1 << 20


def _parts(text: str, chunk: int):
    """``text.split('"')`` a piece at a time, so the proof's memory stays small.

    Yields ``(parts, first)``: the next consecutive parts of the whole split, and the index of the
    first of them in it. Each piece of text starts and ends at a quote, so no part is cut.
    """
    begin, index = 0, 0
    while begin < len(text):
        stop = text.find('"', begin + chunk)
        stop = len(text) if stop < 0 else stop
        parts = text[begin:stop].split('"')
        if begin:
            parts = parts[1:]  # the empty part before the piece's opening quote
        yield parts, index
        index += len(parts)
        begin = stop


def _changes_nothing(text: str, chunk: int = _CHUNK) -> bool:
    """Whether ``sanitize_artifact(json.loads(text))`` equals ``json.loads(text)`` (#860).

    Decided with C-speed string operations rather than a walk of every value. Compact ASCII JSON
    with no escaped quote splits on ``"`` into outside, string, outside, ... parts, and a string
    is a key exactly when the part after it starts with ``:``. Then: no distinct string may be one
    ``sanitize_artifact`` rewrites (it would start with ``{``, ``[``, a space or an escape, or be
    ``name=...``), no key may be one it redacts, and containers nest at most 64 deep. ``False``
    may be overcautious: the caller then walks.
    """
    if not text.isascii() or "\n" in text or "\t" in text or "\r" in text or '\\"' in text:
        return False
    seen: set[str] = set()
    sensitive: set[str] = set()
    brackets = []
    last = None  # the previous piece's last part, a string whose following part comes next
    for parts, first in _parts(text, chunk):
        start = 1 - first % 2  # parts[start::2] are strings, the others lie between them
        outside = "".join(parts[1 - start::2])
        if " " in outside:
            return False
        brackets.append(outside.encode("ascii").translate(None, _NOT_BRACKETS))
        strings = parts[start::2]
        for string in set(strings) - seen:
            if string.startswith(("{", "[", " ", "\\")):
                return False
            value = json.loads('"' + string + '"') if "\\" in string else string
            if "=" in value and _ASSIGNMENT.fullmatch(value.split("=", 1)[0]):
                return False
            if _sensitive_key(value):
                sensitive.add(string)
            seen.add(string)
        if sensitive:
            # Only a key is redacted; a value such as the ticker KEY is not.
            if last is not None and last in sensitive and parts[0].startswith(":"):
                return False
            if set(compress(strings, map(str.startswith, parts[start + 1::2], repeat(":")))) & sensitive:
                return False
        last = parts[-1] if (first + len(parts) - 1) % 2 else None
    # The outside parts hold every bracket; each pass drops the innermost level.
    nesting = b"".join(brackets)
    for _ in range(64):
        if not nesting:
            return True
        nesting = nesting.replace(b"[]", b"").replace(b"{}", b"")
    return not nesting


def sanitize_json_text(text: str) -> Any:
    """``sanitize_artifact(json.loads(text))``, without walking a value it would not change.

    A run's session record is hundreds of thousands of plain numbers and short strings; proving
    from its text that redaction leaves it as decoded takes a small part of the walk (#860).
    """
    value = json.loads(text)
    if isinstance(value, (dict, list)) and _changes_nothing(text):
        return value
    return sanitize_artifact(value)


def safe_artifact_output(function):
    """Sanitize before serialization and suppress boundary exception details."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return sanitize_artifact(function(*args, **kwargs))
        except Exception:
            return {"error": SAFE_ERROR, "code": "query_failed"}
    return wrapped
