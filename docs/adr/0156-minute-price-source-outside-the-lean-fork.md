# 0156. The once-a-minute price source is Python in this repository, not code in the LEAN fork

- **Status:** Proposed
- **Date:** 2026-12-28
- **Context doc:** [contracts.md](../architecture/contracts.md), "Timing, price basis, stops and order types". Supersedes [0150](0150-always-on-paper-container.md) only where it says the price source is in the LEAN fork: its **Cost** line, and "Left to build" in the table under "How live prices reach the containers".
- **Need:** [#1577](https://github.com/SigmaRail/sigmarail/issues/1577) builds the price source of 0150 rule 3, which the owner accepted on 2026-12-27 ([#1543](https://github.com/SigmaRail/sigmarail/pull/1543)), for [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3, paper trading. The accepted record names the wrong place for it.
- **Cost:** none beyond 0150's. It saves a fork change and a new LEAN image.

## Decision

1. **The price source is a Python module in this repository's runtime, `src/sigmarail_lab/`.** It runs inside each strategy's container, which makes its own call, as 0150 says. The LEAN fork doesn't change for it.
2. **LEAN runs with no price feed of its own** (`data-queue-handler: []`). The algorithm hands each new one-minute bar to its security with `SetMarketPrice`, and LEAN's paper broker then asks the security's fill model, which reads that bar.
3. **Everything else in 0150 stands as accepted.** Rule 3's price source is still a named setting, `alpaca_iex` at first, with one call a minute for every ticker held or with a waiting order, and no stream. No price still means no fill. The session file still comes from ClickHouse alone; no live price goes into it.

## Why

0150 was written before anything had run, and listed the live price source as not proven. [#1572](https://github.com/SigmaRail/sigmarail/issues/1572) then ran LEAN's paper broker in the pinned image with no feed (merged in [#1596](https://github.com/SigmaRail/sigmarail/pull/1596)):
- **Seen in CI:** bars made up in Python and handed over with `set_market_price` filled a market-on-open order and two stops, once each. Scheduled events kept running with no price arriving, and the ticker stayed tradable.
- **Read in LEAN's source at the pinned commit, `b1fb2e2513fb`:** `SetMarketPrice` puts the bar in the security's cache. The paper broker calls whichever fill model the security has, and LEAN's market-on-open rule and our own stop and limit rules read the cached bar.

**Not proven:** that proof used made-up bars and LEAN's default fill model, not `SigmaRailDailyFillModel`. [#1579](https://github.com/SigmaRail/sigmarail/issues/1579) builds and tests our fills on minute bars. How soon Alpaca's bar appears is still to be measured in #1577.

Rejected: a small price handler in the fork. It would do the same job in C#, and every change would need a new image.

## Consequences

- Where 0150 describes LEAN's hidden one-minute feed, that feed delivers nothing on paper: the bars are the ones the algorithm hands over. The price each order gets is unchanged.
- A paper container's project holds only `v3` and `models` from `src/sigmarail_lab/` today (`v3/project_source.py`). A module placed elsewhere, such as `live/`, must be added to what is copied, or the algorithm can't import it.
- If the once-a-minute call proves too slow, 0150's fallback, a stream through a shared container, still goes to the owner. This record doesn't decide how that would reach LEAN.
