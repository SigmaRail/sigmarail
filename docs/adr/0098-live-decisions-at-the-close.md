# 0098. Live at the close: decide on stand-in rows cut at 15:45 ET, send market-on-close orders by 15:48:30

- **Status:** Proposed. The real-time data plan in rule 3 is a monthly cost the owner subscribes to.
- **Date:** 2026-12-09
- **Context doc:** [contracts.md](../architecture/contracts.md), "Timing, price basis, stops and order types" and "Run settings, costs and input capture"; `src/sigmarail_lab/v3/lean_algorithm.py` (`_decision_time_rule`, `_decide_session`, `_place`, `_sync_after_placement`, `OnOrderEvent`), `src/sigmarail_lab/v3/runtime.py` (`Capture`), `src/sigmarail/v3_capture.py`, `packages/backend/apps/sigmarail_bridge/promotion_gate.py` (`LIVE_DECIDE`). Decides [0096](0096-decide-and-trade-at-the-close.md) rule 7. Refines, for live `at_close` only:
  - [0014](0014-run-input-capture.md): the appended session may hold stand-in rows;
  - [0028](0028-resting-session-orders.md) rule 6: when live orders are sent;
  - [0033](0033-market-regime-and-drawdown-pause.md): the live market row is a stand-in;
  - [0082](0082-field-and-action-text.md): a field's live source.
  
  Builds on [0015](0015-timing-price-basis-stops.md), [0042](0042-unpriced-symbols.md), [0043](0043-as-raw-conversion.md) and [0061](0061-run-facts-and-tab-readers.md). Issue #819.
- **Need:** #33 M3, paper trading of the all-slots MVP (#267). The owner's direction on #816, 2026-12-09: "Trades should happen at a set time in the day, normally the close … intraday data can approximate the close live." Today a live deployment of every `at_close` document is refused (0096 rule 7).
- **Depends on:** #883, the live version 3 path, including the daily capture append (0014) and 0028 rule 6's confirmed cancel, neither of which is built (#883 has the details).
- **Cost:**
  - Stored: the capture's appended sessions (0014), as for any live run.
  - Money: real-time SIP market data, Alpaca's Algo Trader Plus plan, $99 a month.
  - Build: a stand-in producer in the data area, one Spec attribute and its test, a deploy check, the harness's live at-close branch and its order timing, and measurements on paper before the first deployment (Consequences).

## Decision

Everything here applies to live deployments of `at_close` documents. Backtests and live `before_open` are unchanged. Live `at_close` is refused today, so nothing here changes what an existing run or deployment does. Every rule is an addition (0066).

1. **Market-on-close orders, so live fills where the backtest fills.**
   - A live `at_close` decision sends `market` at `close` as a market-on-close order (Alpaca `time_in_force: cls`). It fills in the closing auction, at the official close, which is the price the backtest uses (0096 rule 2).
   - These facts come from outside the code; the build confirms them on paper:
     - Alpaca rejects `cls` orders sent from 15:50 to 19:00 ET (Alpaca's "Orders at Alpaca" page).
     - LEAN refuses a market-on-close order inside `MarketOnCloseOrder.SubmissionTimeBuffer`, 15.5 minutes by default. The harness sets the buffer to rule 2's deadline.
   - Rejected: a plain `market` order at about 15:55. It would read later data (the #816 measurement: 11.6% of breakout decisions flip at 15:55 against 17.3% at 15:45). But it fills at a continuous-trading price across the spread, not at the official close, so every live fill would differ from the backtest's fill rule.
2. **The times.** On a normal session, all in ET:
   - **Data cut T = 15:45.** The stand-in rows read trades up to 15:45 (rule 3).
   - **Decision at 15:47.** The decision event is `BeforeMarketClose(anchor, 13)`, so early closes keep the offsets. It needs the stand-ins appended by then, or the session is skipped (rule 6).
   - **Submission deadline 15:48:30.** Every market-on-close order, including closing sales whose stop cancel has confirmed (rule 5), is sent by then. That leaves 90 seconds before Alpaca's 15:50 cutoff. `SubmissionTimeBuffer` is 11.5 minutes.
   - **Early closes.** The same offsets apply from that day's close, which LEAN takes from the MarketHoursDatabase: a 13:00 close gives 12:45, 12:47 and 12:48:30. Alpaca doesn't document its early-close `cls` cutoff. Until the build confirms it on paper, a live `at_close` deployment skips early-close sessions with an alert. Its resting orders and stops keep working.
   - **Measured cost of 15:45** (#816, SIP bars 2024-11 → 2025): the median gap to the close is 24 bp (p90 76 bp). A "close above the prior 20-day high" rule disagrees with the close on 15.8% of the days it is true at either time.
   - The times are what the cutoff forces (principle 4), not a document setting. If, measured on paper at p99, the stand-ins take more than 2 minutes, or the decision and submissions more than 90 seconds, all three times move earlier together in 5-minute steps. That is an amendment to this record, with the measurement.
3. **The stand-in rows.** The data area's stand-in producer starts at T. For data date D, it appends to the deployment's capture (0014) the Universe query's members and others, the market row, and D's bar for each of those symbols.
   - **The provisional bar.** D's open, high, low and volume up to T, with the last trade at or before T as its close, from **real-time SIP**. IEX alone carries about 2–3% of volume and can be stale for thinner names, so it isn't used.
   - **The stored basis.** The bar is put on the stored basis of D−1's history (0043).
   - **No row.** A symbol with no trade by T, or with a corporate action effective on D that the producer can't apply, has no stand-in row and reads as having no price (0042).
   - **Each field has a live source.** A new `FieldSpec` attribute, `live_source`, with one of three values (refining 0082). 0082's completeness test also fails on a field without one.
     - **`recomputed`:** the field's own SQL definition, run over the stored history through D−1 plus one provisional row per symbol for D, in a scratch database. That covers cross-sectional fields: the RS-rating pool (0017), breadth and ranks are computed over the whole provisional population, the same way. It is one definition, not a second formula (principles 6 and 7).
     - **`carried`:** a fact that doesn't move during a session, such as fundamentals, estimates, ownership or classification. It takes its latest stored value, which is what the market knows at T. A backtest reads D's stored value, so the two differ only when a value is first stored for D itself.
     - **`none`:** a value that moves during the session but has no live source at T. That is the VIX close and the scores built on it (`mkt.s_vix`, `mkt.s_vix_raw`, `mkt.s_risk_off`, `mkt.s_risk_off_raw`). It also covers any field that reads D's own volume, because volume to T isn't D's volume and its effect on decisions is unmeasured, and any `recomputed` field the producer can't finish by the decision time.
   - **Classifying fields.** The data area gives each field its value from the field's lineage (`src/sigmarail/spec/lineage-manifest.json`). The Architect reviews the list in the build's pull request.
   - **Deploy check.** A live deployment of an `at_close` document is refused when any expression the document holds reads a field whose `live_source` is `none`: query, defs, params, setups, rules, sort and rank, allocation limits, regime block or cost expressions (0046).
     - The promotion gate runs the check and names each field. Studio shows it before any account field (#869).
     - Check doesn't run it, because it concerns deploying, not the document.
     - A field leaves `none` only by a record that names its live source or its measurement.
   - **Live values.** Equity, positions and `acct` facts are LEAN's live values at the decision: holdings marked at their last trade, not at D's close. Orders are sized from those values and D's stand-in prices. They fill at the close, so a buy can cost more than its sizing assumed. Buying power is checked when the order is sent.
4. **Orders for later sessions are sent after the close** (refining 0028 rule 6, which sends live orders "before the open"). Under `at_close` they work from D+1 (0096 rule 2), so live sends them after D's close:
   - `limit`, `stop` and `stop_limit` day orders after 16:00, which Alpaca queues for the next regular session;
   - `market` at `open` after 19:00, Alpaca's `opg` window;
   - the attached stop of an entry filled at the close, once the fill is reported. It works from D+1, as in the backtest (0096 rule 5).
   
   A day order sent at 15:48 would work in D's last minutes, which no backtest models.
5. **Closing sales and the stop.** 0028 rule 6 (live) holds: a sale that closes a position with a resting stop is sent only after the broker confirms the stop's cancel. #883 builds that, because both timings need it live. Under `at_close`:
   - The cancel is requested at the decision. The sale is sent once the cancel is confirmed, and no later than the submission deadline.
   - **No confirmation by the deadline:** the sale isn't sent and the stop keeps working. The trace records it, and the next decision decides again.
   - **The stop fills during the cancel:** the sale isn't sent (`stop_filled_first`).
   - **The market-on-close sale is rejected:** the stop is placed again at once, at its price.
   - **The sale's state is unknown at the deadline** (no acknowledgement): no stop is placed while the sale might still execute, which avoids a double sale.
   - **After the close, reconcile.** Shares a sale didn't sell, whether it was unknown, unfilled or partly filled, get their stop again before the next open. The trace records each step.
   - **The time with no stop** runs from the confirmed cancel, at about 15:47–15:48:30, to the acknowledgement of the market-on-close sale, a few seconds. After that the sale is committed in the auction; on NYSE it can't be canceled after 15:58. The shares are sold at the close whatever the price does, so a stop beside the sale would add only a risk of selling twice.
   - A partial sale keeps the stop, resized as today (`_sync_after_placement`).
6. **Late stand-ins skip the session.** If the stand-in rows aren't appended by the decision time, the session is skipped with an alert naming what was late. No order is sent, and resting orders and stops keep working. The next decision is D+1's, on D+1's stand-ins. D's stored row arrives that night and is part of D+1's history.
7. **The record says what live read and how it filled.**
   - The capture becomes version 3: a session can carry `stand_in: {t, feed}`, which marks its rows as stand-ins. The stored row that arrives that night doesn't replace it, so the run keeps what it read (principle 6). `Capture` reads versions 1–3.
   - The session record (0061) carries the same `stand_in` and the skip reasons of rules 2 and 6.
   - Each market-on-close fill is dated D in `OnOrderEvent`, though it arrives after the auction. It records the official close beside the fill price, so the run reports the gap. This is #819's measure of how optimistic the backtest's close fills are (0096 Amended).
   - Alpaca paper simulates market-on-close fills against quotes and may not fill at the official close. A paper deployment's fills are therefore not evidence of close fills, and its report says so.
8. **The live refusal lifts when this is built.** 0096 rule 7's refusal of every `at_close` document becomes rule 3's deploy check once #883 and this build are done and the paper measurements in Consequences hold. Both refusals go: `LIVE_DECIDE` in the promotion gate and the live raise in `_decision_time_rule`.

## Why

The owner wants trades at the close. The backtest already fills at the official close (0096), and a market-on-close order is the one live order that fills there, so both use the same fill rule. The decision can't wait for D's close: the auction cutoff is ten minutes before it, and LEAN's buffer is stricter still. So the decision reads a stand-in, cut as late as the cutoff and the build time allow. The #816 measurement prices that cut: the price is close, but threshold rules flip on about one day in six where they matter.

Fields keep one definition. A recomputed field is the stored field's own SQL over one provisional session. A carried field is a fact that doesn't move within a session, so its latest value is what the market knows. A value that moves during the session with no live source is refused at deploy rather than taken from yesterday, so a rule never reads a value no record describes (principle 3).

Rejected:
- **Plain market orders at about 15:55:** see rule 1.
- **Reading the IEX feed:** too little of the volume, and stale prices on thin names.
- **D−1's value for a field of kind `none`,** such as yesterday's VIX: it moves during the session, so a stale value is a platform default the document didn't state.
- **Keeping the stop and selling only the shares it doesn't cover:** a stop on the whole position leaves none, and the broker reserves held shares for open sell orders.
- **Placing the stop again 30 seconds after an unacknowledged sale:** if the sale then executes, both sell.
- **Backtests on a 15:45 stand-in for parity:** LATER. It needs the stand-in fields computed over all history from the intraday archive, which covers fewer symbols in early years. It returns as its own record when live results disagree with backtests by more than the #816 measurement predicts.

## Consequences

- **Prerequisite:** #883, the live version 3 path, with the daily capture append and 0028 rule 6's confirmed cancel. #819 doesn't start until both are built.
- **Spec:**
  - `FieldSpec.live_source` and its completeness test;
  - the classified field list, from the data area;
  - capture version 3 in `Capture`;
  - the `schedule.decide` `at_close` value text and the Learn timing topic say that live decides on rows cut at 15:45, and why.
- **Data area:**
  - the stand-in producer at T, on real-time SIP (the owner subscribes to the plan);
  - the scratch-database run of the recomputed fields' SQL;
  - a measured build time inside rule 2's times at p99.
- **Runtime:**
  - the live `at_close` branch, with the stand-in bar in place of LEAN's incomplete daily bar;
  - the decision event at close − 13 minutes, and `SubmissionTimeBuffer`;
  - rule 4's order timing and rule 5's sequence;
  - fill dating in `OnOrderEvent`;
  - rule 7's record.
- **Backend:** rule 3's deploy check in the promotion gate, and the removal of the `LIVE_DECIDE` refusal for `at_close`.
- **Before the first paper deployment, measure on paper and post on #819:**
  - Alpaca's early-close `cls` cutoff;
  - stop-cancel confirmation times near 15:47;
  - the stand-in build time;
  - the time from the decision to the last submission;
  - whether paper fills market-on-close orders at the official close.
- **Records:** this record adds "Refined by 0098" lines to 0014, 0028, 0033, 0082 and 0096.
