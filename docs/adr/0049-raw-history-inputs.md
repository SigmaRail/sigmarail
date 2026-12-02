# 0049. A history input may read raw prices when its result carries no price basis

- **Status:** Accepted (2026-12-02, #182; [Lead acceptance](https://github.com/SigmaRail/sigmarail/pull/219#issuecomment-7342140888))
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2. Refines [0039](0039-history-functions.md) §4; builds on [0015](0015-timing-price-basis-stops.md). Issue #182, item 5.

## Decision

1. A history node's input (`of`, `when`) is checked on its **result's** basis, not on the fields it reads.
2. An input whose result is a `raw` price stays rejected (`raw_history_input`). Examples: `window(mean, closeunadj, 20)`, `lag(closeunadj, 5)`, `value_at(setup, closeunadj, 10)` and `window(max, closeunadj - 1, 5)`. A split inside the window puts their sessions on different share bases.
3. An input whose result carries no basis may read `raw` fields, because it is computed within one session. Examples:
   - a comparison: `count(closeunadj >= 5, 20)` or `since(closeunadj < 1, 30)`;
   - a ratio of two values on the same raw basis, such as a raw close over a raw open once the screener has one.
4. Each history node nested in an input checks its own inputs by the same rule, so `count(closeunadj > lag(closeunadj, 1), 5)` is still rejected at the `lag`.

Everything else in 0039 stands.

## Why

0039 rejected any input that read a `raw` field, to keep a split from distorting a window. That also rejected same-session comparisons. Such a comparison is a fact about that one session as traded, and the window only counts or finds those facts.

The ban also forced price-level history onto adjusted prices. 0015 says price-level filters must use `raw`, because adjusted history shows prices the stock never traded at. A test such as "traded at $5 or more on each of the last 20 sessions" is a fact about each session as traded. Only the `raw` field states it.

Checking the result's basis keeps the protection that matters: a raw price is never aggregated, lagged or carried across sessions. The author's rule chooses the threshold or comparison, and the platform supplies the fact (0048).

## Consequences

- Spec: `raw_history_input` is decided on the checked input's basis. The tests cover the allowed comparisons and ratios and the rejected raw results, and the vendored subset is regenerated.
- `example-strategies.md` §7 states the narrower rule.
- 0039's status notes that §4 is refined by this record.
