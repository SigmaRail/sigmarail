"""The v3 LEAN harness ignores a repeated scheduled decision for a session (#138).

LEAN fires a scheduled event again at the next time step when its callback raised. Run
2143c3bd decided 2025-09-09 at 09:00, raised, and was called again at 16:00; the repeat
must not decide the session a second time. ``AlgorithmImports`` is stubbed: the guard runs
before the harness touches LEAN.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import date, datetime

import pytest


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.__all__ = ["QCAlgorithm", "FeeModel"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    module = importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    yield module
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def test_a_repeated_decision_event_for_a_decided_session_is_ignored(harness):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.Time = datetime(2025, 9, 9, 16, 0)
    algorithm._decided_sessions = {date(2025, 9, 9)}
    logged = []
    algorithm.Log = logged.append

    # Nothing else is set up: deciding again would fail on the missing anchor and decisions.
    assert algorithm._decide_session() is None
    assert logged == ["SigmaRail v3: session 2025-09-09 was already decided; ignoring the repeat"]


def test_a_new_session_is_marked_before_deciding(harness):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.Time = datetime(2025, 9, 10, 9, 0)
    algorithm._decided_sessions = {date(2025, 9, 9)}

    # The decision itself needs LEAN; it fails here, after the session is marked, as a
    # raising decision does in LEAN, so the repeat at the next time step is ignored.
    with pytest.raises(AttributeError):
        algorithm._decide_session()
    assert date(2025, 9, 10) in algorithm._decided_sessions
