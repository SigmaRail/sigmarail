# 0058. Positions keep values the author names, frozen at each entry

- **Status:** Accepted (2026-12-04, #277), by the Lead (ADR 0048)
- **Date:** 2026-12-03
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): rule 2's "D−1 (0015)" is the data date: under `at_close` entry values are captured on D (0096 rule 3). Rule 7's "that decision's data date is the fill session" is `before_open`'s: under `at_close` an entry filled at D's close has its entry session at D (0096 rule 3), so `sessions_since_entry` and `days_held` read 1 at D+1's decision; an entry filled during D+1 reads 0 there. Rule 7's recipe then matches only entries filled during a session; a `market`-at-`close` entry puts the check in its entry condition (0096 amendment, rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.5. Adds state fields, as [0012](0012-strategy-state.md) requires. Builds on [0044](0044-pyramid-fields.md) (entries), [0015](0015-timing-price-basis-stops.md), [0028](0028-resting-session-orders.md) and [0043](0043-as-raw-conversion.md). Issue #271 (MVP gaps G6 and G7 on #267).

## Decision

1. **The document declares `entry_values`**, a map from a name to an expression. The expression may read `row`, `def`, `param` and `cand`, and the data date's market facts, `mkt`, `regime` and `scr`. It may not read state that the strategy's own actions change: `pos`, `order`, `sym`, `acct` or `grp`. History nodes, `rank` and `as_raw` stay in the Universe query (0039, 0043), and an entry value reads their results as `row` fields. Names are identifiers, as in `defs`. An empty map is omitted, so documents without values keep their hash. The map is document-level, like `defs`, and is not a sixth slot.
2. **The values are captured when the entry is decided.** When a decision places a buy order that would be an entry (0044 rule 1), each expression is evaluated for that symbol on that decision's data, D−1 (0015). The values travel with the order, as `attach_stop` does (0028 rule 3). They are committed to the position only when the order fills. Partial fills of the order use the same values. An order that expires unfilled leaves nothing behind. A split that takes effect before the fill rescales the order's values as it rescales `attach_stop` (rule 4).
3. **Rules read the first entry and the latest one** through two namespaces, `first_entry.<name>` and `last_entry.<name>`. They are readable wherever `pos` is. An add updates `last_entry` and leaves `first_entry` unchanged. Trims leave both unchanged, and a full close clears both (0012 resets).
4. **Basis.** A value must be `raw` or carry no basis (a count, ratio, rank, boolean or string). A `split_adjusted` or `total_return` value is a validation error, `entry_value_basis`, because later adjustments move its scale. Price levels and price distances are captured with `as_raw` (0043): for example, `as_raw(row.atr_14)` is valid because an ATR scales with the price. The state service treats every `raw` value as a per-share price. On a split, it rescales the value by the split factor, as it does `entry_price` (0015). A `raw` amount that a split leaves unchanged, such as dollar volume, would be rescaled wrongly. Capture it as a ratio instead.
5. **Unknown, never guessed** (0003). A value is unknown if its expression was unknown at the decision, or if it reads `cand` for an entry with no insight. It is also unknown for a position with no recorded entry: one opened before this record, or adopted from the broker (0044 rule 1). The same goes for a fill that no order carrying values explains, such as a broker quantity change. Authors handle these cases with `coalesce`.
6. **Live** (0012). Values are persisted with the rest of the position after each fill, and restored on restart. The broker can't supply them. This record doesn't change when a mismatch halts the deployment (0012). A position that is adopted (0044 rule 1) has unknown values. A new strategy version reads only the names it declares. A name it adds is unknown for positions that are already open.
7. **What `pos.sessions_since_entry` reads, as built and unchanged.** At the first decision after a fill, both `sessions_since_entry` and `days_held` are 0. That decision's data date is the fill session, so `row` holds the entry day's bar. The recipe for "closed back below the pivot on the breakout day" is `pos.sessions_since_entry = 0 and row.closeunadj < first_entry.pivot_raw`, with `entry_values: {pivot_raw: row.pivot_raw}`. 0044's add recipe (`≥ 1`) waits one full session after the fill session.

## Why

Weak-breakout exits and "back below the pivot" exits need the pivot the entry was decided on. An initial stop needs the ATR on the day the entry was decided. `pos.first_entry_price` is the fill price, not the pivot. Rejected alternatives:
- **Specific fields such as `pos.entry_pivot`:** the pivot is the author's own query field, so the platform can't know it. A fixed field list would choose for authors (0048's guidelines).
- **Capture at the first decision after the fill:** the exit above needs the value on that same decision. It would also record the fill day's row instead of the values the order was decided on.
- **History nodes (`value_at`):** the Universe query has no position state.
- **Fallbacks for adopted positions (the 0044 style):** an arbitrary expression has no sensible fallback.
- **Freezing adjusted values and tracking each adjustment:** this adds state the warehouse already owns, and `as_raw` covers price levels.

This is the state-driven memory 0039 deferred "until a strategy needs it". The MVP now needs it.

## Consequences

- **Spec:** an `entry_values` document field. The `first_entry` and `last_entry` namespaces have fields taken from the declared names. Validation covers the allowed namespaces and `entry_value_basis`. Generated schemas, the authoring tool and the Studio editor change, and the LEAN subset is regenerated.
- **Runtime:** `state.py` carries values on `OrderState` and commits them in `_record_entry`, rescales `raw` values in `split`, and clears them on close. The run trace records each entry's values (0014). The #224 live state store persists them.
- **Transforms and the SOURCES lock:** no change.
- **Tests:** synthetic tests cover an add, a trim, a split after the fill and one between decision and fill, partial fills, an unfilled order, an adopted position, a fill with no order, `entry_value_basis`, and the 0 that rule 7 reads for both `sessions_since_entry` and `days_held`.
