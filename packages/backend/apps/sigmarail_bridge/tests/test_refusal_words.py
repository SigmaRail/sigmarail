"""Every refusal of a deployment request has its plain sentence (#883 item 12)."""

import ast
import inspect

import pytest

from apps.sigmarail_bridge import deployments, promotion_gate
from apps.sigmarail_bridge.deployments import REFUSAL_FALLBACK, REFUSAL_WORDS, _refused

# The finances app's autouse fixture reads the database for every test.
pytestmark = pytest.mark.django_db


def _codes(module, function_name):
    """The literal codes ``module`` passes as the first argument of ``function_name``, or returns
    as the first item of a ``(code, detail)`` refusal (``start_refusal``, ``sell_refusal``)."""
    codes = set()
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == function_name
                and node.args and isinstance(node.args[0], ast.Constant)):
            codes.add(node.args[0].value)
        if (isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and node.value.elts
                and isinstance(node.value.elts[0], ast.Constant) and isinstance(node.value.elts[0].value, str)):
            codes.add(node.value.elts[0].value)
    return codes


def test_every_refusal_code_has_words():
    codes = (_codes(deployments, "_refused") | _codes(promotion_gate, "_denied") | {"gate_unavailable"}
             | promotion_gate.PROMOTION_CODES)
    assert {"account_in_use", "already_sold", "deployment_limit", "not_allowed"} <= codes  # the scan sees them
    assert codes <= set(REFUSAL_WORDS), sorted(codes - set(REFUSAL_WORDS))


def test_a_refusal_carries_the_words_and_the_detail():
    refused = _refused("job_not_done", "backtest job status is 'running'; must be 'done'")
    assert refused == {"ok": False, "code": "job_not_done", "message": REFUSAL_WORDS["job_not_done"],
                       "detail": "backtest job status is 'running'; must be 'done'"}
    assert _refused("something_new", "x")["message"] == REFUSAL_FALLBACK


def test_the_words_name_no_codes_or_fields():
    for words in REFUSAL_WORDS.values():
        assert "_" not in words and "Id" not in words, words


def test_the_gate_fails_closed_without_sign_off_records():
    from apps.sigmarail_bridge import promotion_records

    code, _ = promotion_records.refusal(None)  # a record that can't be read
    assert code == "not_promoted" and code in promotion_gate.PROMOTION_CODES
