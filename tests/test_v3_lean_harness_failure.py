"""A raising v3 decision writes the partial sessions artifact before LEAN stops (#148).

``AlgorithmImports`` is stubbed: only the failure wrapper runs here.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import datetime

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
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def test_a_raising_decision_writes_the_partial_artifact_and_raises(harness):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.Time = datetime(2025, 9, 9, 9, 0)
    written = []
    algorithm._write_sessions_artifact = lambda failure=None: written.append(failure)

    def decide():
        raise RuntimeError("AAA: no raw close for the decision date")

    algorithm._decide_session = decide
    with pytest.raises(RuntimeError, match="no raw close"):
        algorithm._decide_session_or_record_failure()
    assert written == [{"session": "2025-09-09", "error": "RuntimeError: AAA: no raw close for the decision date"}]


def test_a_decision_that_succeeds_writes_nothing_early(harness):
    algorithm = harness.SigmaRailV3Algorithm()
    written = []
    algorithm._write_sessions_artifact = lambda failure=None: written.append(failure)
    algorithm._decide_session = lambda: None

    algorithm._decide_session_or_record_failure()

    assert written == []
