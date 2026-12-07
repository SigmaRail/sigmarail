"""The Universe funnel served by PreviewSigmaRailScreen's ``document`` form (ADR 0054 rule 3, #272).

The one service function behind the GraphQL field, so Studio and SigmaRail MCP get the same
answer (ADR 0038). The evaluation is SigmaRail core's ``sigmarail.universe_funnel``: one live
screener scan, lowered by the run's SQL lowering. The scan shares the screen time limit (#420).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .core_data import _screen_query_client, is_query_time_limit_error, screen_query_time_limit


def document_funnel(document: dict[str, Any], as_of: date, *, client: Any | None = None) -> dict[str, Any]:
    """The funnel of ``document``'s Universe ``where`` on ``as_of``, or ``{error, code, ...}``."""
    from sigmarail.universe_funnel import universe_funnel
    from sigmarail.universe_v3 import UniverseQueryError

    owned = client is None
    client = client or _screen_query_client()
    try:
        return universe_funnel(document, as_of, client=client)
    except UniverseQueryError as exc:
        return {"error": str(exc), "code": "invalid_universe_query", "diagnostics": exc.diagnostics}
    except Exception as exc:
        if is_query_time_limit_error(exc):
            limit = screen_query_time_limit()
            return {"error": f"The funnel scan ran past its {limit}-second limit and was stopped.",
                    "code": "query_time_limit", "time_limit_seconds": limit}
        raise
    finally:
        if owned:
            client.close()
