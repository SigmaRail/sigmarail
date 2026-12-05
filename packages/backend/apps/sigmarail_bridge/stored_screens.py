"""Register stored-screen masks from the backend (ADR 0051 rule 5, #339).

A mask is registered for each saved version 3 screen, for the current revision of each saved
strategy, and for every strategy revision that has run. The references are:

* ``screen:<id>`` for a saved screen;
* ``strategy:<ir_id>@<content_hash>`` for a strategy revision, as a saved reference while it is
  the current revision and as a run reference once it has run.

When a screen or strategy changes, the old reference is marked as no longer referenced, so a
mask nothing references any more is dropped 30 days later by the nightly refresh.

Registration writes to ClickHouse after the PostgreSQL save has succeeded. It never fails the
save: an error is logged, and ``manage.py register_stored_screens`` registers everything again
(it is idempotent).
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from django.conf import settings

logger = logging.getLogger(__name__)


def screen_ref(screen_id: Any) -> str:
    return f"screen:{screen_id}"


def revision_ref(ir_id: str, content_hash: str) -> str:
    return f"strategy:{ir_id}@{content_hash}"


def screen_query(spec: Any) -> Optional[tuple[dict, Optional[dict], Optional[dict]]]:
    """The version 3 query of a saved screen spec, with its defs and params, or None.

    A saved screen is version 3 when its spec is a version 3 query, or holds one under ``query``
    (with optional ``defs`` and ``params``). Schema 2 screens (``UniverseQueryV1``) are read-only
    history and are not registered (ADR 0025, ADR 0051 consequences).
    """
    if not isinstance(spec, dict):
        return None
    if _is_v3_query(spec):
        return spec, None, None
    inner = spec.get("query")
    if _is_v3_query(inner):
        defs, params = spec.get("defs"), spec.get("params")
        return inner, defs if isinstance(defs, dict) else None, params if isinstance(params, dict) else None
    return None


def _is_v3_query(value: Any) -> bool:
    return isinstance(value, dict) and value.get("type") == "query" and value.get("version") == 3


def document_query(document: Any) -> Optional[tuple[dict, dict]]:
    """A version 3 strategy document's Universe query and parameter values, as the capture reads
    them (the same derivation the Universe view's stored facts look up), or None."""
    from .strategy_store import is_v3_document

    if not is_v3_document(document):
        return None
    from sigmarail.universe_v3_results import document_query as universe_query

    try:
        return universe_query(document)
    except Exception:  # an incomplete document has no Universe query to register yet
        logger.info("Stored screens: the document has no Universe query to register", exc_info=True)
        return None


def screen_hash_of(query: dict, defs: Optional[dict] = None, params: Optional[dict] = None) -> str:
    from sigmarail_spec.lang.screen_mask import screen_hash, screen_mask

    return screen_hash(screen_mask(query, defs=defs, params=params))


class _Registrar:
    """One ClickHouse client and ScreenStore for a batch of registrations."""

    def __init__(self, store=None):
        self._store = store
        self._client = None

    def __enter__(self):
        if self._store is None:
            from sigmarail.screen_store import ScreenStore

            from .core_data import _clickhouse_client

            self._client = _clickhouse_client()
            self._store = ScreenStore(self._client)
        return self._store

    def __exit__(self, *exc):
        if self._client is not None:
            self._client.close()
        return False


def _enabled() -> bool:
    return bool(settings.SIGMARAIL_CLICKHOUSE_ENABLED)


def _apply(register: Iterable[tuple[tuple, str, bool]], release: Iterable[tuple[str, str]], *, store=None,
           what: str) -> None:
    """Register ``(query parts, ref, run)`` and release ``(hash, ref)``; log, never raise."""
    register, release = list(register), list(release)
    if not register and not release:
        return
    if store is None and not _enabled():
        return
    try:
        with _Registrar(store) as screens:
            for (query, defs, params), ref, run in register:
                screens.register(query, ref=ref, run=run, defs=defs, params=params)
            for screen_hash_, ref in release:
                screens.unreference(screen_hash_, ref)
    except Exception:
        logger.exception("Stored screens: registration after %s failed; "
                         "`manage.py register_stored_screens` registers it again", what)


def _release_if_moved(old_parts, new_hash: Optional[str], ref: str) -> list[tuple[str, str]]:
    if old_parts is None:
        return []
    old_hash = screen_hash_of(*old_parts)
    return [] if old_hash == new_hash else [(old_hash, ref)]


def screen_saved(screen_id: Any, spec: Any, previous_spec: Any = None, *, store=None) -> None:
    """A screen was created or updated: register its mask, release the mask it no longer has."""
    ref = screen_ref(screen_id)
    parts = screen_query(spec)
    new_hash = screen_hash_of(*parts) if parts else None
    _apply([(parts, ref, False)] if parts else [], _release_if_moved(screen_query(previous_spec), new_hash, ref),
           store=store, what=f"saving {ref}")


def screen_deleted(screen_id: Any, spec: Any, *, store=None) -> None:
    ref = screen_ref(screen_id)
    _apply([], _release_if_moved(screen_query(spec), None, ref), store=store, what=f"deleting {ref}")


def _document_parts(document: Any):
    found = document_query(document)
    return None if found is None else (found[0], None, found[1])


def revision_saved(ir_id: str, document: Any, content_hash: str, previous_document: Any = None,
                   previous_hash: str = "", *, store=None) -> None:
    """A strategy's current revision changed: register the new revision, release the old one."""
    ref = revision_ref(ir_id, content_hash)
    parts = _document_parts(document)
    release = []
    if previous_hash and previous_hash != content_hash:
        old = _document_parts(previous_document)
        if old is not None:
            release = [(screen_hash_of(*old), revision_ref(ir_id, previous_hash))]
    _apply([(parts, ref, False)] if parts else [], release, store=store, what=f"saving {ref}")


def run_admitted(ir_id: str, document: Any, content_hash: str, *, store=None) -> None:
    """A revision was admitted to run: it is referenced for good (ADR 0051 rule 5)."""
    ref = revision_ref(ir_id, content_hash)
    parts = _document_parts(document)
    _apply([(parts, ref, True)] if parts else [], [], store=store, what=f"admitting a run of {ref}")
