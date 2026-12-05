# 0062. Per-ticker condition results are stored per session like screen membership, for previews before a run

- **Status:** Accepted (2026-12-04, #325); deferred by 0064
- **Date:** 2026-12-04
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) §2–3 (pipeline line, condition evaluation). Builds on [0051](0051-stored-screen-membership.md), [0053](0053-bucket-aggregation.md), [0054](0054-slot-authoring-facts.md) rule 3, [0055](0055-screen-metric-facts.md), [0003](0003-three-valued-logic.md), [0032](0032-refresh-from-action-date.md). Issue #324.

## Context

Before a run, the Universe and Alpha tabs show live counts and per-condition funnels (0054 rule 3, slot-authoring §3): for each condition under a rule's top-level `all`, how many rows pass it, and how many it alone removes. Today that is a scan of the screener per date and per request, the per-date re-run that 0053 removed for membership. Screen membership (0051) is stored once per session. Conditions over a ticker's row can be stored the same way, because their result is fixed until the data changes. Conditions over run state (`pos`, `cand`, `sym`, `acct`, `order`, `grp`) cannot, and which insight wins depends on earlier sessions, so a preview shows condition results, never insights. This record decides what is stored for the preview and how it stays correct.

## Decision

1. **Three kinds of condition** (a leaf under a rule's top-level `all`, or the whole `when` when it has no `all`), decided by the compiler from the paths it reads:
   - **per-ticker:** reads only `row`, `param` and `def`;
   - **per-date:** also reads `mkt`, `regime` or `scr` (0055), which have one value per date;
   - **run-only:** reads any run-state namespace.

   Market-only, in slot-authoring §3's sense, is per-ticker or per-date.
2. **Only per-ticker conditions are stored.** `condition_hash` is the sha256 of the canonical leaf, normalised as 0051 rule 2 (defs inlined, metrics resolved, params replaced by values). `condition_results (screen_hash, condition_hash, date, ticker, value)` holds the three-valued result (0003) for every row of the mask after `limit`, keyed independently of the document's Universe rules. `condition_registry` mirrors `screen_registry`.
3. **Per-date conditions are evaluated live**: one value per date, `regime` by running the document's regime block over market history. A funnel combines them with the stored per-ticker results.
4. **Lowering, lifecycle and grain** follow 0051 rules 4–6. A condition's grain is its mask's grain combined with its own (0032). Param values are part of the hash, so a parameter sweep stores one set per value until 0051's 30-day drop.
5. **What the preview says.** Counts are "condition true on the query's rows", before Universe rules and without held non-members (0041); Alpha counts are restricted to Universe members when the Universe rules are themselves market-only, and are labelled "partial" otherwise. They are shown in 0053 buckets and never called insights or entries. Run-only conditions show "known only in a run".
6. **Runs are unchanged.** A run evaluates its rules itself and never reads `condition_results` (as 0051 rule 7).

## Why

The per-condition funnel is what authors use to tune rules, and it is the expensive part of the preview. Storing per-ticker leaves makes it a join, like membership. Per-date leaves are cheap live and, for `regime`, depend on a state the document defines, so storing them would add keys without saving work.

Rejected:
- **Storing whole rules:** a rule mixing market and state leaves would show nothing, and funnels need each leaf.
- **Storing per-date leaves too:** one value per date doesn't need storage, and `regime` would need its block in the key.

## Consequences

- Builds after 0051's `screen_membership` exists; slot-authoring §3's live scan reads stored results where they exist.
- The Spec exposes each condition's read namespaces so Studio and the compiler classify it the same way.
