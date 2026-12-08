# 0075. The author states the last allocation tie-break

- **Status:** Proposed
- **Date:** 2026-12-08
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation. Redefines 0013's "then `ticker` ascending" and 0044 rule 4's "then `ticker`". Issue #645.
- **Need:** #33 M3, the all-slots MVP (#267): its confidence is the RS rank and it holds at most 8 positions. When `order_by` is coarse, such as an integer `rs_rating`, ties are common and the platform's fixed A–Z order decides which tied names fill the slots, run after run (`allocation.py` `_sort_key`). The quant review (#645) and the slot review (#625) list it as fixed runtime behaviour.
- **Cost:** none stored; one Spec check, the runtime sort, Studio's allocation editor, examples, and a one-time migration that rewrites every saved version 3 document and its content hash. No run changes behaviour.

## Decision

1. **`order_by` must end in a unique key.** The last key of `portfolio.allocation.order_by` is `row.ticker`, in either direction: the one key the Spec knows is unique per row. Any other last key, or an empty `order_by`, is an `order_by_not_unique` diagnostic. Save accepts it and runs are refused (0027).
2. **`row.ticker` is already there.** Every query must return `ticker` as `row.ticker` (`missing_ticker`, `document.py:524`), so it is a `row` field for members and held non-members (0014, 0041). The build checks that `order_by` can read it.
3. **The runtime adds no key.** Candidates and increases (0044) sort by `order_by` alone, so no tie is left for the platform to break. Unknown values still sort last (0013). The holdings pass keeps every holding, so its order picks nothing.
4. **Choosing a fairer order is the author's.** An author who doesn't want the alphabet to decide puts finer keys first, such as an unrounded score or `row.marketcap`, so `row.ticker` decides only exact ties.

## Why

The tie-break is a choice with no physical reason (principles 3–4), and when it binds it picks positions. Stating it in the document makes it visible in Studio, the trace and the Risk sign-off. Rejected alternatives:
- a seeded random order, which is fair but needs a new node and a seed in the run settings; a later record can add it if tie-driven selection still shows in validation;
- requiring any expression the author asserts is unique, which the Spec can't check;
- keeping the implicit A–Z order and only documenting it, which is the platform choosing for the authors.

## Migration (needs the owner's yes)

When this is built, a one-time migration appends `{expr: row.ticker, direction: asc}` to the allocation `order_by` of every saved version 3 strategy document, and every Spec example states it too. Each document then states today's order, so no run changes, and none stops being runnable. It can run with 0073's migration. Content hashes change, as with 0073.

## Consequences

- **Owner's yes needed** (0066 rule 5), on two grounds:
  - it redefines a complete allocation: without the migration, every saved strategy is refused until its author adds the key;
  - it removes 0013's and 0044 rule 4's implicit `ticker` tie-break.
  If the owner says no, the fallback keeps the implicit order and names it in the contract and on the Portfolio tab (#625). That needs no yes, but it leaves the choice with the platform.
- Spec: the `order_by_not_unique` check; generated documents; examples. Runtime: `_sort_key` drops its trailing `symbol`. Studio: the allocation editor shows the diagnostic and offers `row.ticker` as a key; a blank document leaves `order_by` to the author, as 0073 does. MCP: `set_allocation` is unchanged.
- Index: 0013 and 0044 are refined by 0075.
