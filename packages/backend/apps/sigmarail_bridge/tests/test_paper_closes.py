"""A paper deployment's closes, one row per session, and what is worked out from them (ADR 0161, #1654)."""

import pytest
from django.db import IntegrityError, transaction

from apps.sigmarail_bridge.models import PaperSessionClose, WorkspaceDeploymentReference
from apps.sigmarail_bridge.paper_closes import paper_closes
from sigmarail.features.run_facts import get_paper_run_facts

pytestmark = pytest.mark.django_db

DOCUMENT = {"schema_version": 3, "name": "Leaders"}


def _line(session, equity, closeunadj):
    # Keys out of alphabetical order, and whole amounts as decimals, as the engine writes them.
    return {"session": session, "cash": equity, "equity": equity, "total_fees": 0.0, "positions": {}, "fills": [],
            "benchmark": {"dividend": 0.0, "closeunadj": closeunadj}, "net_cash_added": 0.0}


FIRST, SECOND = _line("2027-01-11", 1100.0, 400.0), _line("2027-01-12", 990.0, 500.0)


@pytest.fixture
def deployment(tenant_factory, user):
    def make(deployment_id="dep-1", **configuration):
        return WorkspaceDeploymentReference.objects.create(
            tenant=tenant_factory(), created_by=user, deployment_id=deployment_id, ir_id="leaders",
            strategy_snapshot=DOCUMENT, configuration=configuration)

    return make


def _save(row, *lines):
    for line in lines:
        PaperSessionClose.objects.create(deployment=row, session=line["session"], line=line)


def test_the_closes_read_back_as_written_in_session_order_for_their_own_deployment(deployment):
    row = deployment(starting_cash=1000.0, benchmark="SPY")
    _save(row, SECOND, FIRST)
    _save(deployment("dep-2"), _line("2027-01-11", 7.0, 1.0))

    read = paper_closes(row)

    assert read == {"closes": [FIRST, SECOND], "starting_cash": 1000.0, "benchmark": "SPY", "strategy": DOCUMENT}
    assert [list(line) for line in read["closes"]] == [list(FIRST), list(SECOND)]


def test_a_deployment_with_no_close_and_nothing_configured_reads_unknown(deployment):
    assert paper_closes(deployment()) == {
        "closes": [], "starting_cash": None, "benchmark": None, "strategy": DOCUMENT}


def test_a_second_close_for_a_session_is_refused_and_the_first_stands(deployment):
    row = deployment()
    _save(row, FIRST)

    with pytest.raises(IntegrityError), transaction.atomic():
        _save(row, _line("2027-01-11", 5.0, 1.0))

    assert paper_closes(row)["closes"] == [FIRST]


def test_the_table_can_be_emptied_and_filled_again(deployment):
    row = deployment()
    _save(row, FIRST, SECOND)

    row.closes.all().delete()
    _save(row, FIRST, SECOND)

    assert paper_closes(row)["closes"] == [FIRST, SECOND]


def test_the_series_view_is_worked_out_from_the_stored_closes(deployment):
    row = deployment(starting_cash=1000.0, benchmark="SPY")
    _save(row, FIRST, SECOND)

    facts = get_paper_run_facts(None, "series", run_id="paper:dep-1", **paper_closes(row))

    # 1100 / 1000 and 990 / 1000; the benchmark goes from 400 to 500.
    assert [r["strategy_line"] for r in facts["rows"]] == pytest.approx([110.0, 99.0])
    assert [r["benchmark_line"] for r in facts["rows"]] == pytest.approx([100.0, 125.0])
    assert facts["benchmark"] == {"ticker": "SPY", "reason": None}
