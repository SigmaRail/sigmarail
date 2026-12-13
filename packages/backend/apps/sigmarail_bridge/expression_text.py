"""Version 3 expressions as text, served from the Spec (ADR 0107 rule 6).

The backend parses, checks and prints nothing itself: it calls ``sigmarail_spec.lang.text`` and
turns the answer into JSON for the GraphQL fields ``sigmarailExpressionParse``,
``sigmarailExpressionPrint`` and ``sigmarailExpressionComplete``. All three only read.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError as PydanticValidationError

#: The answer when ``site`` names no expression place in the document (check_text raises ValueError).
UNKNOWN_SITE_MESSAGE = (
    "This strategy has no expression at that place, so the text was not checked. "
    "Name a place the strategy has, written as the tool's description shows."
)


def _diagnostic(diagnostic) -> dict[str, Any]:
    span = list(diagnostic.span) if diagnostic.span is not None else None
    return {
        "code": diagnostic.code,
        "path": diagnostic.path,
        "message": diagnostic.message,
        **({"rule_id": diagnostic.rule_id} if diagnostic.rule_id else {}),
        "span": span,
    }


def parse_expression(text: str, site: str, document: dict[str, Any]) -> dict[str, Any]:
    """Read ``text`` and run the check ``document`` runs at ``site`` (ADR 0107 rule 5).

    Returns ``{tree, result_type, diagnostics, sentence}``: the tree as stored JSON, or None when
    the text does not read; the result type when the check could type it; each diagnostic with its
    ``span``, ``[start, end)`` character offsets into ``text``, or None; and, when the text checks
    with no diagnostics, the tree's sentence as the strategy's rows read it (``describe_expressions``),
    else None.
    """
    from sigmarail_spec.edits import plain_field_titles
    from sigmarail_spec.lang import dump_expr
    from sigmarail_spec.lang.text import check_text

    try:
        checked = check_text(text, site, document)
    except PydanticValidationError:
        raise
    except ValueError:
        return {
            "tree": None,
            "result_type": None,
            "diagnostics": [{"code": "unknown_site", "path": "$", "message": UNKNOWN_SITE_MESSAGE, "span": None}],
            "sentence": None,
        }
    sentence = None
    if checked.tree is not None and not checked.diagnostics:
        with plain_field_titles():
            sentence = checked.tree.describe()
    return {
        "tree": dump_expr(checked.tree) if checked.tree is not None else None,
        "result_type": checked.result_type,
        "diagnostics": [_diagnostic(d) for d in checked.diagnostics],
        "sentence": sentence,
    }


def print_expression(expression: Any) -> dict[str, Any]:
    """Write a stored expression as text, exactly (ADR 0107 rule 3): ``{writable, text, reason}``."""
    from sigmarail_spec.lang.text import print_text

    printed = print_text(expression)
    return {"writable": printed.writable, "text": printed.text, "reason": printed.reason}


def complete_expression(text: str, caret: int, site: str, document: dict[str, Any]) -> dict[str, Any]:
    """The names the word under ``caret`` could be at ``site`` (ADR 0107 rule 6).

    Returns ``{word, suggestions}``: ``word`` is the ``[start, end)`` characters a suggestion
    replaces, or None when the caret is not on a name (inside a quoted value, on a number); each
    suggestion is ``{text, ns, name, title, meaning}``, ``text`` being its exact spelling. An
    unknown site has no names to offer, so it gives no word.
    """
    from sigmarail_spec.lang.complete import UnknownSiteError, complete_text

    # Only an unknown site means "nothing to offer"; any other error is a fault and reaches the
    # caller as a GraphQL error.
    try:
        completion = complete_text(text, caret, site, document)
    except UnknownSiteError:
        return {"word": None, "suggestions": []}
    return {
        "word": list(completion.word) if completion.word is not None else None,
        "suggestions": [
            {"text": s.text, "ns": s.ns, "name": s.name, "title": s.title, "meaning": s.meaning}
            for s in completion.suggestions
        ],
    }
