"""Allocation group limits (ADR 0045): per-group position and weight caps, and the ``grp`` facts."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail_lab.v3.allocation import AllocationConfig, AllocationError, Desired, allocate
from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())


def lit(value):
    return {"type": "lit", "value": value}


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


BASE = {
    "order_by": [{"expr": ref("row", "rs_rating"), "direction": "desc"}],
    "max_positions": lit(10), "max_weight": lit(0.5), "max_exposure": lit(1.0), "cash_buffer": lit(0),
    "overflow": "skip",
}


def cfg(*groups, **limits):
    return AllocationConfig.from_json({**BASE, **limits, **({"groups": list(groups)} if groups else {})})


def sector(max_positions=10, max_weight=1.0, overflow="skip"):
    return {"by": "sector", "max_positions": lit(max_positions), "max_weight": lit(max_weight), "overflow": overflow}


def rows(**symbols):
    """``rows(AAA=("Tech", 90))``: each symbol's sector (None for unknown) and rs_rating."""
    return {s: {("row", "ticker"): s, ("row", "sector"): sec, ("row", "rs_rating"): rs}
            for s, (sec, rs) in symbols.items()}


def run(config, desired, holdings=None, **symbols):
    return allocate(config, desired={s: Desired(weight=w) for s, w in desired.items()},
                    holdings=holdings or {}, rows=rows(**symbols), params={})


def statuses(result):
    return [(d.symbol, d.status, d.limit) for d in result.decisions]


# ----- allocation -----------------------------------------------------------------------------


def test_top_n_per_sector_skips_the_rest_of_a_full_sector_and_considers_later_candidates():
    result = run(cfg(sector(max_positions=2)), {"T1": 0.1, "T2": 0.1, "T3": 0.1, "E1": 0.1},
                 T1=("Tech", 99), T2=("Tech", 98), T3=("Tech", 97), E1=("Energy", 50))
    assert result.targets == {"T1": 0.1, "T2": 0.1, "E1": 0.1}
    skipped = next(d for d in result.decisions if d.symbol == "T3")
    assert (skipped.status, skipped.limit, skipped.group) == ("skipped", "group_limit", {"by": "sector", "value": "Tech"})
    assert "holds 2 of max_positions 2" in skipped.reason
    assert result.limits["groups"] == [{"by": "sector", "max_positions": 2, "max_weight": 1.0, "overflow": "skip"}]


def test_holdings_seed_the_group_and_are_never_reduced():
    # Three Tech holdings already exceed both caps; they keep their weights, and a new Tech
    # candidate finds no room.
    holdings = {"H1": 0.2, "H2": 0.2, "H3": 0.2}
    result = run(cfg(sector(max_positions=2, max_weight=0.3)), {"T1": 0.1, "E1": 0.1}, holdings,
                 H1=("Tech", 1), H2=("Tech", 2), H3=("Tech", 3), T1=("Tech", 99), E1=("Energy", 50))
    assert result.targets == {"E1": 0.1}
    assert [s for s, st, _ in statuses(result) if st == "kept"] == ["H1", "H2", "H3"]
    assert ("T1", "skipped", "group_limit") in statuses(result)


@pytest.mark.parametrize("overflow, expected", [("skip", {"E1": 0.2}), ("clip", {"T1": 0.1, "E1": 0.2})])
def test_a_weight_breach_follows_the_limits_overflow(overflow, expected):
    # Tech holds 0.2 of its 0.3 cap. T1 wants 0.2: skip drops it, clip gives it the 0.1 left.
    # T2 then finds no room either way; E1 is still considered and added.
    result = run(cfg(sector(max_weight=0.3, overflow=overflow)), {"T1": 0.2, "T2": 0.2, "E1": 0.2}, {"H1": 0.2},
                 H1=("Tech", 1), T1=("Tech", 99), T2=("Tech", 98), E1=("Energy", 50))
    assert result.targets == pytest.approx(expected)  # a kept holding gets no new target
    t1 = next(d for d in result.decisions if d.symbol == "T1")
    assert t1.limit == "group_limit" and t1.status == ("skipped" if overflow == "skip" else "clipped")
    assert t1.weight == pytest.approx(0.0 if overflow == "skip" else 0.1)
    t2 = next(d for d in result.decisions if d.symbol == "T2")
    assert (t2.status, t2.limit) == ("skipped", "group_limit")


def test_a_group_skip_does_not_stop_later_candidates_under_overflow_skip():
    # The document's overflow=skip stops at the first candidate that misfits the exposure;
    # a group skip is not that, so E1 is added.
    result = run(cfg(sector(max_positions=1), max_exposure=lit(0.3)), {"T1": 0.1, "T2": 0.1, "E1": 0.1},
                 T1=("Tech", 99), T2=("Tech", 98), E1=("Energy", 50))
    assert result.targets == {"T1": 0.1, "E1": 0.1}


def test_a_clipped_candidate_still_goes_through_the_documents_limits():
    result = run(cfg(sector(max_weight=0.3, overflow="clip"), max_positions=lit(1)), {"T1": 0.2, "T2": 0.4},
                 T1=("Tech", 99), T2=("Tech", 98))
    assert result.targets == {"T1": 0.2}
    assert [(d.symbol, d.status, d.limit) for d in result.decisions] == [("T2", "skipped", None), ("T1", "added", None)]


def test_a_symbol_with_an_unknown_group_is_outside_every_group():
    result = run(cfg(sector(max_positions=1, max_weight=0.1)), {"T1": 0.1, "U1": 0.3, "U2": 0.3},
                 T1=("Tech", 99), U1=(None, 98), U2=(None, 97))
    assert result.targets == {"T1": 0.1, "U1": 0.3, "U2": 0.3}
    assert all(d.limit is None for d in result.decisions)


def test_an_increase_counts_toward_group_weight_only_and_is_clipped_by_the_group_room():
    # Tech holds 0.2 + 0.1 of its 0.4 cap and both of its positions. H1's increase needs no
    # position and gets the 0.1 left; T1 then finds the group full.
    result = run(cfg(sector(max_positions=2, max_weight=0.4)), {"H1": 0.35, "T1": 0.1}, {"H1": 0.2, "H2": 0.1},
                 H1=("Tech", 1), H2=("Tech", 2), T1=("Tech", 99))
    assert result.targets == {"H1": pytest.approx(0.3)}
    h1 = next(d for d in result.decisions if d.symbol == "H1")
    assert (h1.status, h1.limit, h1.held, h1.requested) == ("clipped", "group_limit", 0.2, 0.35)
    assert ("T1", "skipped", "group_limit") in statuses(result)


def test_an_increase_capped_by_the_exposure_room_first_stays_capped_room():
    result = run(cfg(sector(max_weight=0.9), max_exposure=lit(0.4)), {"H1": 0.5}, {"H1": 0.2, "H2": 0.1},
                 H1=("Tech", 1), H2=("Energy", 2))
    h1 = next(d for d in result.decisions if d.symbol == "H1")
    assert (h1.status, h1.limit, h1.weight) == ("capped_room", None, pytest.approx(0.3))


def test_group_limits_take_parameters_and_are_checked():
    params = {("param", "per_sector"): 1}
    config = cfg({"by": "sector", "max_positions": ref("param", "per_sector"), "max_weight": lit(1), "overflow": "skip"})
    result = allocate(config, desired={"T1": Desired(weight=0.1), "T2": Desired(weight=0.1)}, holdings={},
                      rows=rows(T1=("Tech", 99), T2=("Tech", 98)), params=params)
    assert result.targets == {"T1": 0.1}
    with pytest.raises(AllocationError, match="whole number"):
        allocate(cfg(sector(max_positions=1.5)), desired={}, holdings={}, rows={}, params={})
    with pytest.raises(AllocationError, match="non-empty"):
        AllocationConfig.from_json({**BASE, "groups": []})
    with pytest.raises(AllocationError, match="once"):
        cfg(sector(), sector())
    with pytest.raises(AllocationError, match="overflow"):
        cfg(sector(overflow="scale"))


def test_no_groups_reads_as_before():
    plain = AllocationConfig.from_json(BASE)
    assert plain.groups == ()
    result = allocate(plain, desired={"T1": Desired(weight=0.1)}, holdings={}, rows=rows(T1=("Tech", 1)), params={})
    assert "groups" not in result.limits


# ----- the runtime: grp facts and the trim recipe ------------------------------------------------

DAYS = [date(2025, 3, 3) + timedelta(days=i) for i in range(6)]
SECTORS = {"AAA": "Tech", "BBB": "Tech", "CCC": None}


def _doc() -> dict:
    doc = json.loads(json.dumps(SPY_DOC))
    doc["params"]["target"] = {"type": "number", "value": 0.3, "min": 0.0, "max": 1.0}
    doc["universe"]["query"]["fields"]["sector"] = ref("row", "sector")
    doc["portfolio"]["allocation"].update({
        "max_positions": lit(5), "max_weight": lit(0.5),
        "groups": [{"by": "sector", "max_positions": lit(3), "max_weight": lit(1), "overflow": "skip"}]})
    # ADR 0045 rule 4: trim a holding when its group is over the author's cap.
    doc["risk"] = {"rules": [{"id": "r_trim", "label": "Trim half when the sector is over 0.5",
                              "when": {"type": "gt", "left": ref("grp", "sector_weight"), "right": lit(0.5)},
                              "then": [{"type": "exit_fraction", "fraction": lit(0.5)}]}]}
    return doc


def _run(doc):
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "sector"],
        "members": {d.isoformat(): [{"ticker": s, "sector": sec} for s, sec in SECTORS.items()] for d in DAYS},
    })
    rt = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    cash, qty, last, next_id, fills = 100_000.0, {}, {}, 1, []
    price = 100.0
    for i in range(1, len(DAYS)):
        session, through = DAYS[i], DAYS[i - 1]
        context = DecisionContext(
            session=session, data_through=through, strategy=doc, params={}, cash=cash,
            equity=cash + sum(qty.values()) * price,
            bars={s: Bar(through, price, price, price, price, 1e6) for s in SECTORS},
            positions={s: Position(s, q, price) for s, q in qty.items() if q},
            open_orders=(), last_orders=dict(last))
        for intent in rt.decide(context):
            cash -= intent.quantity * price
            qty[intent.symbol] = qty.get(intent.symbol, 0) + intent.quantity
            last[intent.symbol] = OrderState(next_id, intent.symbol, intent.quantity, "moo", "filled", session)
            next_id += 1
            fills.append((i, intent.symbol, intent.quantity))
    return rt, fills


def test_the_trim_recipe_reads_grp_sector_weight_and_an_unknown_sector_is_never_trimmed():
    rt, fills = _run(_doc())
    # Session 1 enters all three at 0.3. Session 2 sees Tech at 0.6 > 0.5 and trims AAA and BBB
    # by half; Tech is then 0.3 and nothing more happens. CCC's sector is unknown: so is its
    # grp.sector_weight, and the rule doesn't match.
    assert fills == [(1, "AAA", 300), (1, "BBB", 300), (1, "CCC", 300), (2, "AAA", -150), (2, "BBB", -150)]


def test_grp_facts_count_holdings_in_the_symbols_group_before_targets():
    rt, _ = _run(_doc())
    facts = rt._group_facts(sorted(rt.book.positions), {s: {("row", "sector"): sec} for s, sec in SECTORS.items()})
    assert facts("AAA") == {("grp", "sector_positions"): 2, ("grp", "sector_weight"): pytest.approx(0.3, abs=1e-3)}
    assert facts("CCC") == {("grp", "sector_positions"): None, ("grp", "sector_weight"): None}
    # A symbol in a group with no holdings reads zero, not unknown.
    facts = rt._group_facts(sorted(rt.book.positions), {"AAA": {("row", "sector"): "Tech"},
                                                         "NEW": {("row", "sector"): "Energy"}})
    assert facts("NEW") == {("grp", "sector_positions"): 0, ("grp", "sector_weight"): 0.0}
