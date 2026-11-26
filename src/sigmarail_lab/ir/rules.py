"""Backward-compatible import path for the canonical SigmaRail Spec rule AST.

Rule/action shapes, slot eligibility, and metadata are owned by ``sigmarail-spec``.
Runtime adapters may import this module while consumers migrate to the canonical
namespace; it contains no independent rule semantics.
"""

from sigmarail_spec.strategy.rules import *  # noqa: F403
from sigmarail_spec.strategy.rules import __all__
