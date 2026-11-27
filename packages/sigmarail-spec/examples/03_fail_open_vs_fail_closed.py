"""A missing filter and a missing rule have different boundary defaults.

Unknown serialized node IDs are rejected during binding. Context-aware nodes
also require a handler for their declared site; they never silently pass rows.

    python3 examples/03_fail_open_vs_fail_closed.py
"""

from sigmarail_spec import evaluate_slot_bool, evaluate_slot_number, evaluate_where_ast

ROW = {"ticker": "SPY", "close": 100.0, "rs_rating": 91}

KNOWN = {"type": "gte", "left": {"type": "col", "name": "rs_rating"},
         "right": {"type": "lit", "value": 85}}

# A context-requiring node: it needs a regime/signal context, not a plain row.
UNKNOWN_HERE = {"type": "regime", "field": "is_bear_market_active", "eq": 1}


def main() -> None:
    print("known filter node          :", evaluate_where_ast(ROW, KNOWN))
    print("known slot node            :", evaluate_slot_bool(ROW, KNOWN))
    print()
    for label, evaluate in (("context node in `where`", evaluate_where_ast),
                            ("context node in a slot", evaluate_slot_bool)):
        try:
            print(label, ":", evaluate(ROW, UNKNOWN_HERE))
        except ValueError as exc:
            print(label, ": refused without declared context —", exc)
    print()
    print("empty `where` node         :", evaluate_where_ast(ROW, None), "(no filter = keep)")
    print("empty slot node            :", evaluate_slot_bool(ROW, None), "(no rule = refuse)")
    print()
    # Numbers come back as floats, or None when the expression cannot be evaluated.
    print("slot number (col)          :", evaluate_slot_number(ROW, {"type": "col", "name": "close"}))
    print("slot number (missing col)  :", evaluate_slot_number(ROW, {"type": "col", "name": "nope"}))
    print("slot number (divide by 0)  :",
          evaluate_slot_number(ROW, {"type": "formula", "op": "/",
                                     "args": [{"type": "col", "name": "close"},
                                              {"type": "lit", "value": 0}]}))


if __name__ == "__main__":
    main()
