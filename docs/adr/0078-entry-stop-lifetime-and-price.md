# 0078. An entry stop rests one session at an authored raw price, and the trace states gap fills

- **Status:** Accepted (2026-12-08, #654), by the Lead (ADR 0065, 0066): scope-critic BUILD NOW, spec check acceptable, no owner's yes needed
- **Date:** 2026-12-08
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): under `at_close` an entry stop is decided at D's close, rests for D+1 and expires at D+1's close, still one session (rule 1); rule 3's "at or below D's open" reads D+1's open (0096 rule 2).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6 (Execution). Builds on 0028 (resting orders), 0043 (`as_raw`), 0050 (`order.side`) and 0072 (coverage). Issue #651.
- **Need:** #33 M3, the all-slots MVP (#267). Its Execution row is "buy stop at the pivot, valid one session, at most 3% chase". The quant review found breakout entries filling at gap-up opens, and #651 asks how long an entry stop lives and where its price comes from.
- **Cost:** none stored; one trace field in the runtime, synthetic fill tests, and a new version of one method and the MVP fixture

## Decision

1. **Lifetime: one session.** An entry stop is 0028's `stop` or `stop_limit` with session `day`. It rests for session D and expires at D's close. A stop that waits several sessions for a breakout is the author's rules placing it again at each decision while the Portfolio target stands. The rules end it, for example when the insight lapses (`period_days`) or the setup fails. There is no good-till-canceled order and no expiry field.
2. **Price: an expression the author writes, in the `raw` basis.** The platform has no `pivot` field or default pivot. The author defines the pivot as a Universe query field and converts it with `as_raw` (0043), as the MVP fixture does: `pivot_raw` is `as_raw` of the highest `high` over `param.pivot_len` sessions (a `window` node). A stored pivot fact (#305) is one more input when it exists; it is converted the same way.
3. **Resting above the market is the author's condition, placed before Execution.** A buy stop at or below D's open fills at the open (0028 rule 4), as a broker's stop does. An author who wants only resting stops targets a candidate only while its last close is below the pivot, in the Alpha or Portfolio rule. The condition doesn't go in the Execution buy rule, because then that rule doesn't match every buy (0072). The chase is bounded with `stop_limit` at `limit = stop × (1 + param.chase)`.
4. **A fact in the trace.** Each filled entry stop is traced as `entry_fill`: `at_open` (the open met the stop, `fills.Fill.at_open`) or `in_session`, with `fill_price − stop`. This adds one field to the run trace contract (the resting order's `run.trace` entry, 0028 consequences). It is an addition, with the Need above (ADR 0066), and changes no existing field. Report counts are not added here.

## Why

0028 already places a buy stop at a pivot for a day, and the MVP fixture's `buy_pivot` rule uses it. The gap-up fills come from two sources. One is entries written as a market order at the open after a close above the pivot. The other is a pivot that is already below the open. Neither is a missing order type. A breakout gap is physical: a resting stop fills at the open too. What authors lack is the size of that cost on each entry, so rule 4 records it.

Rejected:
- **Good-till-canceled entry stops.** Decisions are daily (0011), so re-placing each morning reaches the same broker state. It also re-sizes the stop to the day's equity and applies split rescaling. A GTC order would make pending orders normal at every decision, which #630 / 0079 would then have to handle for every entry.
- **A platform pivot.** Which high counts as the pivot is a setup choice (principle 3).

## Consequences

- Runtime: trace `entry_fill` (`at_open` or `in_session`) and the gap. Synthetic tests: a gap above the stop, a gap above a stop-limit's limit, an in-session fill.
- The method `pivot_buy_stop_limit` and the MVP fixture keep their rules. Their Alpha or Portfolio gains the "close below the pivot" condition, as a new version.
- Section 4.6 gains an entry-stop recipe that shows rules 1–3.
- No owner's yes is needed. Nothing existing is removed or redefined: 0028's day lifetime stands, and rule 4 adds a trace field.
