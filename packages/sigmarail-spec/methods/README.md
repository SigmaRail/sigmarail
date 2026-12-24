# Method catalog

Named, parameterised rule modules for version 3 strategies ([ADR 0054](../../../docs/adr/0054-slot-authoring-facts.md) rule 5). One JSON file per method, `<id>.json`, checked by `sigmarail_spec.methods` and `tests/test_methods.py`. `tools/build.py` copies the files into the package data (`src/sigmarail_spec/data/methods/`), which is what `sigmarail_spec.methods` reads and serves: run it after changing a method.

A method declares:
- the slots it fills;
- its params and the query fields its rules and allocation settings read (`reads_fields`); the check refuses a field, param or def that neither it nor a method it requires declares;
- the methods it requires;
- its sources, and how it differs from them;
- the [ADR 0026](../../../docs/adr/0026-shared-strategy-editing.md) operations that insert it.

Every rule id, param and def it writes starts with `<id>_`, so inserting renames nothing. The edit operation `insert_method` applies the operations all or nothing, and refuses a name that is already in the document, a part the document already sets (the query, the regime, an allocation field), or a missing required method. A required id that is not in the catalog is refused with the code `catalog_fault`; `problems()` reports it before a method enters the catalog. A method that adds Risk rules switches Risk from none to rules. `regime_gate` counts as inserted when the document declares a regime, the author's own included. A method's rules go first in their slot.

**Sources.** Before a method enters the catalog, its builder checks each cited source against its text. A method with no checked source ships without a citation and is marked `unverified`. Every method below is `unverified`: the attributions in the [#267 gap list](https://github.com/SigmaRail/sigmarail/issues/267#issuecomment-7386428631) haven't been checked yet.

## Methods

The MVP growth-breakout strategy ([#267](https://github.com/SigmaRail/sigmarail/issues/267)) composes from these. The first column gives the gap list's module numbers.

| #267 | Method | Slot | Requires |
|---|---|---|---|
| U1–U7 | `leaders`: growth leaders universe | Universe | |
| P4 | `regime_gate`: confirmed market regime | (document) | |
| P1, R2, R3 | `stop_distance`: the tighter of a percentage and an ATR multiple | Portfolio, Risk | |
| A1, A2 | `pivot_setup`: pivot breakout setup | Alpha | |
| A1′, A2 | `confirmed_breakout`: breakout confirmed at the close | Alpha | |
| P1, P2, P4, P5 | `pivot_sizing`: risk-based size at the pivot | Portfolio | `stop_distance`, `regime_gate` |
| P1, P2, P4, P5 | `close_sizing`: risk-based size at the last close | Portfolio | `stop_distance`, `regime_gate` |
| P3 | `sector_cap`: at most N per sector | Portfolio | |
| R1 | `dd_pause`: drawdown pause | Risk | |
| R3 | `stop_exit`: exit below the stop at decision time | Risk | `stop_distance` |
| R7 | `time_stop` | Risk | |
| R5 | `ema21_trail`: 21-day EMA trail | Risk | |
| R4 | `partial_profit`: partial profit at a multiple of risk | Risk | |
| R2 | `breakeven_stop`: initial stop, raised to breakeven | Risk | `stop_distance` |
| E1 | `pivot_buy_stop_limit`: buy stop-limit at the pivot | Execution | `pivot_sizing` |
| E2 | `sell_open`: sells at the open | Execution | |
| E1′ | `market_on_open`: every order at the open | Execution | |

- **Target version:** `leaders`, `regime_gate`, `stop_distance`, `pivot_setup`, `pivot_sizing`, `sector_cap`, the Risk methods, `pivot_buy_stop_limit` and `sell_open`.
- **Runnable version:** `confirmed_breakout` and `close_sizing` in place of `pivot_setup` and `pivot_sizing`, and `market_on_open` in place of the two Execution methods.

Both compose without diagnostics, and give back the Researcher's two saved documents except R6 (the test checks this).

The Universe modules are one method because a version 3 query is one value: ADR 0026 sets it whole and has no operation that adds a condition. Each module is its own line of the query's `where`, which ADR 0054 rule 2 shows line by line.

## Not in the catalog yet

| #267 | Module | Blocked by |
|---|---|---|
| R6 | Big-winner trail: exit below the 50-day EMA from +4R | [#269](https://github.com/SigmaRail/sigmarail/issues/269): no 50-day EMA. The saved documents use the 50-day SMA instead, a different rule from its usual form. |
| G6 | Initial stop from the ATR on the entry day | [#271](https://github.com/SigmaRail/sigmarail/issues/271): no row value frozen at entry. `stop_distance` uses the ATR at the first decision after the fill and says so. |
| G7 | Weak-breakout exit and "closed back below the pivot" exit | [#271](https://github.com/SigmaRail/sigmarail/issues/271): needs the entry's pivot |
