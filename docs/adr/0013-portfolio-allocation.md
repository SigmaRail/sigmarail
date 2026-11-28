# 0013. Choose among candidates with a declared allocation step

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6

## Decision

The Portfolio slot runs in two stages:

1. **Rules** run per symbol, for candidates with an insight and for holdings. They return desired targets (`target_weight`) or `exit`.
2. **Allocation**, a fixed framework step configured in the document, turns desired targets into final targets:
   - keeps holdings first unless a rule exited them;
   - orders new candidates by `order_by` expressions, then `ticker` ascending;
   - adds them while `max_positions`, `max_weight` and `max_exposure` allow, leaving `cash_buffer`;
   - when weights exceed `max_exposure`, applies the authored `overflow` policy: `skip` the remaining candidates, or `scale` new weights proportionally.

```json
"portfolio": {
  "rules": [ ... ],
  "allocation": {
    "order_by": [{"expr": {"type":"ref","ns":"row","field":"rs_rating"}, "direction":"desc"}],
    "max_positions": {"type":"ref","ns":"param","field":"max_names"},
    "max_weight": {"type":"lit","value":0.10},
    "max_exposure": {"type":"lit","value":0.95},
    "cash_buffer": {"type":"lit","value":0.02},
    "overflow": "skip"
  }
}
```

All limits are expressions, so parameters can optimize them. Every field is required; there are no defaults.

## Why

"Top N within caps" is a decision across the whole candidate list, which per-symbol rules cannot express. A declared step keeps it visible, testable and free of hardcoded sizing logic.

## Consequences

Every held symbol gets a row from the strategy's query fields even when the filter or limit drops it, with `row.in_universe` false, so exit rules can read it.

Displacement, replacing a weak holding with a stronger candidate, is not in version 1; it can be written as an exit rule. The allocation step reports, per candidate, why it was added or skipped.
