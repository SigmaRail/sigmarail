"""Completion of version 3 expression text at the caret (ADR 0107 rule 6).

An editor asks what the word under the caret could be. :func:`complete_text` reads the text with
the text form's own tokens (:mod:`.text`), so the word, a dotted prefix and the inside of a
quoted value are decided by the grammar and not by a client's copy of it. The candidates are the
fields the site's check reads (the same catalog and namespaces as :func:`.text.check_text`) and
the document's defs, and each suggestion carries its exact spelling from :func:`.text.print_text`.
Nothing here checks or rewrites an expression.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from .screener import SCREENER_TABLE_PREFIXES
from .text import _KEYWORDS, _QUERY_SITE, _RULE_SITE, _TOKEN, Span, TextError, _context, _tokens, print_text

#: How many suggestions an answer holds at most.
MAX_SUGGESTIONS = 8


class UnknownSiteError(ValueError):
    """``site`` names no expression place this module completes: no names can be offered there."""


@dataclass(frozen=True)
class Suggestion:
    """One name the word could be: ``text`` is its exact spelling, inserted in place of the word."""

    text: str
    ns: str
    name: str
    title: str | None = None
    meaning: str | None = None


@dataclass(frozen=True)
class Completion:
    """``word`` is the part of the text a suggestion replaces, or None when the caret is not on a
    name (inside a quoted value, on a number or an operator)."""

    word: Span | None
    suggestions: list[Suggestion] = field(default_factory=list)


def _tokens_before(text: str, caret: int) -> list[Any] | None:
    """The tokens of ``text[:caret]``; None when the caret is inside a quoted value.

    A character the grammar can't read is stepped over, so a typo earlier in the text doesn't stop
    completion later on; any other error (an unclosed or badly escaped value) means the caret is
    inside a quoted value.
    """
    start = 0
    while True:
        try:
            tokens = _tokens(text[start:caret])
        except TextError as exc:
            if exc.diagnostic.code != "unexpected_character" or exc.diagnostic.span is None:
                return None
            start += exc.diagnostic.span[1]
            continue
        return [replace(t, start=t.start + start, end=t.end + start) for t in tokens[:-1]]


def word_at(text: str, caret: int) -> tuple[Span, str | None, str] | None:
    """The name under the caret: its span, the prefix before its dot (``px`` in ``px.clo``) and
    the part typed before the caret after that dot. None when the caret is not on a name."""
    caret = max(0, min(caret, len(text)))
    tokens = _tokens_before(text, caret)
    if not tokens or tokens[-1].end != caret:
        return None
    last = tokens[-1]
    if last.kind == "name":
        rest_start, rest = last.start, last.text
        before = tokens[:-1]
    elif last.kind == "op" and last.text == ".":
        rest_start, rest = caret, ""
        before = tokens
    else:
        return None
    prefix = None
    start = rest_start
    if before and before[-1].kind == "op" and before[-1].text == "." and before[-1].end == rest_start:
        if len(before) < 2 or before[-2].kind != "name" or before[-2].end != before[-1].start:
            return None
        prefix, start = before[-2].text, before[-2].start
    # The name runs on past the caret to the end of its token.
    m = _TOKEN.match(text, rest_start)
    end = m.end() if m is not None and m.lastgroup == "name" else caret
    return (start, max(end, caret)), prefix, rest


def _site(site: str, document: Mapping[str, Any]) -> tuple[list[Any], frozenset[str], dict[str, Any]]:
    """The fields the check at ``site`` reads, the namespaces it allows, and the document's defs."""
    from ..document import _param_specs, rules_catalog
    from ..rules.slots import SLOT_RULES
    from .query import QUERY_NAMESPACES
    from .screener import screener_catalog

    doc = _context(document)
    if _QUERY_SITE.match(site):
        return list(screener_catalog()) + _param_specs(doc), QUERY_NAMESPACES, doc.defs
    rule_site = _RULE_SITE.match(site)
    if rule_site is None:
        raise UnknownSiteError(f"unknown expression site {site!r}")
    return list(rules_catalog(doc)), SLOT_RULES[rule_site.group(1)].namespaces, doc.defs


@lru_cache(maxsize=4096)
def _spelling(ns: str, name: str) -> str | None:
    printed = print_text({"type": "ref", "ns": ns, "field": name})
    return printed.text if printed.writable else None


def complete_text(text: str, caret: int, site: str, document: Mapping[str, Any], *,
                  limit: int = MAX_SUGGESTIONS) -> Completion:
    """What the name under ``caret`` could be at ``site`` in ``document``.

    A source table's prefix (``px.``) offers ``row`` fields, each spelled with its own table's
    prefix; a namespace's (``param.``, ``def.``, ``pos.``) offers that namespace's names when the
    site reads it; any other prefix offers nothing. A word matches a name that starts with it, or, from
    two characters, a name or title that holds it. A whole keyword (``and``, ``true``) is not
    completed. Names whose spelling starts with the word come first, then names that start with
    it; otherwise the catalog's order is kept. ``site`` is as :func:`.text.check_text` takes it;
    an unknown site raises :class:`UnknownSiteError`.
    """
    specs, namespaces, defs = _site(site, document)
    found = word_at(text, caret)
    if found is None:
        return Completion(None)
    span, prefix, rest = found
    if prefix is None and rest in _KEYWORDS:
        return Completion(span)
    typed = text[span[0]:caret]
    want = rest.lower()

    candidates: list[tuple[str, str, str | None, str | None]] = []
    candidates += [(s.ns, s.name, s.title or None, s.meaning or s.description or None)
                   for s in specs if s.ns == "param"]
    candidates += [("def", name, None, None) for name in defs]
    candidates += [(s.ns, s.name, s.title or None, s.meaning or s.description or None)
                   for s in specs if s.ns != "param"]
    if prefix is not None:
        # A source table's prefix names row fields (rule 9); any other names its namespace.
        ns_named = "row" if prefix in SCREENER_TABLE_PREFIXES else prefix
        candidates = [c for c in candidates if c[0] == ns_named]

    ranked: list[tuple[int, Suggestion]] = []
    for ns, name, title, meaning in candidates:
        if ns not in namespaces:
            continue
        lowered = name.lower()
        if not (lowered.startswith(want)
                or (len(want) >= 2 and (want in lowered or want in (title or "").lower()))):
            continue
        spelled = _spelling(ns, name)
        if spelled is None:
            continue
        rank = 0 if spelled.startswith(typed) else 1 if lowered.startswith(want) else 2
        ranked.append((rank, Suggestion(spelled, ns, name, title, meaning)))
    ranked.sort(key=lambda item: item[0])
    return Completion(span, [s for _, s in ranked[:limit]])


__all__ = ["MAX_SUGGESTIONS", "Completion", "Suggestion", "UnknownSiteError", "complete_text", "word_at"]
