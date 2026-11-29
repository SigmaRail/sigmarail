# Reference strategy: liquid universe, expected results

**Status:** Accepted acceptance test for implementation steps 3 and 5. A Universe-only strategy: it proves screening, point-in-time price basis and missing-history handling, and that an incomplete strategy cannot run.

## Document

Only the Universe slot is configured. Alpha, Portfolio, Risk and Execution are empty.

```json
"universe": {
  "query": {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": {"type":"ref","ns":"row","field":"ticker"},
               "dollar_volume_20d": {"type":"ref","ns":"metric","field":"dollar_volume_20d"}},
    "where": {"type": "all", "items": [
      {"type":"gte","left":{"type":"ref","ns":"row","field":"closeunadj"},"right":{"type":"lit","value":10}},
      {"type":"gte","left":{"type":"ref","ns":"metric","field":"dollar_volume_20d"},"right":{"type":"lit","value":20000000}}]},
    "order_by": [{"expr":{"type":"ref","ns":"metric","field":"dollar_volume_20d"},"direction":"desc"},
                 {"expr":{"type":"ref","ns":"row","field":"ticker"},"direction":"asc"}],
    "limit": {"type":"lit","value":500}
  },
  "rules": [{"id":"u1","label":"Include query rows","when":{"type":"lit","value":true},"then":[{"type":"include"}]}]
}
```

`dollar_volume_20d` is the 20-session mean of raw close × raw volume, with a minimum history of 20 sessions (raw basis, [ADR 0015](../../adr/0015-timing-price-basis-stops.md)).

## Fixture: one decision date

| Ticker | `closeunadj` | Sessions of history | `dollar_volume_20d` | Expected |
|---|---|---|---|---|
| AAA | 120.00 | 400 | 90,000,000 | included, rank 1 |
| BBB | 35.00 | 400 | 25,000,000 | included, rank 2 |
| CCC | 8.00 | 400 | 60,000,000 | excluded: `closeunadj` below 10 |
| DDD | 15.00 | 400 | 5,000,000 | excluded: dollar volume below 20M |
| EEE | 40.00 | 12 | unknown | excluded: insufficient history; counted as one `dollar_volume_20d` unknown in diagnostics |
| FFF | 12.00 (split-adjusted later to 1.20) | 400 | 30,000,000 | included, rank 3: the filter uses the raw close as traded that day |

## Checks

- Query preview returns AAA, BBB, FFF in that order, with `dollar_volume_20d` as the only metric field.
- Diagnostics report one unknown for `dollar_volume_20d` (EEE). No error is raised for it.
- Replacing `closeunadj` with a misspelled field fails validation before any query runs ([ADR 0003](../../adr/0003-three-valued-logic.md)).
- Validation returns four warnings, one each for Alpha, Portfolio, Risk and Execution.
- Backtest, optimization and live admission reject the strategy with those four slot errors, before any job or deployment record is created.
