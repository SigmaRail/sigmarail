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
        # A check that also returns what it read: ``return {}, (code, detail)``.
        if (isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and len(node.value.elts) == 2
                and isinstance(node.value.elts[1], ast.Tuple) and isinstance(node.value.elts[1].elts[0], ast.Constant)):
            codes.add(node.value.elts[1].elts[0].value)
    return codes


def test_every_refusal_code_has_words():
    codes = (_codes(deployments, "_refused") | _codes(promotion_gate, "_denied") | {"gate_unavailable"}
             | promotion_gate.PROMOTION_CODES)
    assert {"cash_missing", "sale_not_available", "deployment_limit", "not_allowed"} <= codes  # the scan sees them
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

    code, _ = promotion_records.refusal(None, promotion_records.PAPER)  # a record that can't be read
    assert code == "not_promoted" and code in promotion_gate.PROMOTION_CODES


def test_each_promotion_refusal_says_what_to_do_next():
    """#1574's agreed words: Studio shows a refused start as this one sentence, so it carries its next
    step. Paper's sentences never name Risk; Risk's are for real money (ADR 0149)."""
    from apps.sigmarail_bridge.deployments import RUN_BEFORE_SIGN_OFF

    assert {code: REFUSAL_WORDS[code] for code in (
        "validator_accept_missing", "validator_rejected", "costs_not_stated", "job_not_done", "ir_mismatch",
        "risk_sign_off_missing", "risk_sign_off_withdrawn")} == {
        "validator_accept_missing": "Not approved for paper yet: this version has no Validator review. Have someone "
                                    "try to prove this version's backtest wrong, then record an accept or a reject. "
                                    "If you work alone, that can be you. It is recorded outside Studio, through an "
                                    "AI assistant connected to SigmaRail MCP.",
        "validator_rejected": "Not approved for paper: the Validator review rejected this version. Change the "
                              "strategy, run a new backtest and have the new version reviewed. Or, while this is "
                              "still the strategy's saved version, the workspace's owner can override the rejection "
                              "in the editor, under Sign-offs and decisions.",
        "costs_not_stated": "Not approved for paper yet: this run's trading costs haven't been stated. Run a new "
                            "backtest of this version; every new run states its trading costs.",
        "job_not_done": "Only a finished backtest can go to paper, and this run isn't one. Choose a finished run of "
                        "this strategy, or run a new backtest.",
        "ir_mismatch": "This run belongs to a different strategy. Choose a finished run of this strategy.",
        "risk_sign_off_missing": "Not approved for real money: this run wasn't made under a Risk sign-off on its "
                                 "version. Once Risk signs off, run a new backtest of it.",
        "risk_sign_off_withdrawn": "Not approved for real money: Risk withdrew its sign-off on this run's limits. "
                                   "Ask Risk to sign off on this version again, then run a new backtest of it.",
    }
    assert RUN_BEFORE_SIGN_OFF["refusal"] == ("Not approved for real money: this run started before Risk signed off "
                                              "on this version. Run a new backtest of it.")
    assert RUN_BEFORE_SIGN_OFF["next"] == ("Run a new backtest of this version, so that it is made under Risk's "
                                           "sign-off.")
