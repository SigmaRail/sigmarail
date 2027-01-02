# 0164. The Market page reads stored figures, and says Positive, Caution or Negative beside each

- **Status:** Accepted (2026-12-31, after the Architect's review, #1654)
- **Date:** 2026-12-31
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields". Builds on [0023](0023-breadth-by-universe.md), [0016](0016-security-type-universe.md), [0003](0003-three-valued-logic.md) and [0142](0142-vendor-tables-keyed-by-permaticker.md).
- **Need:** the owner asked for the new Market page ("I like it a lot. Let's implement it now") and for it to say "whether something is a positive thing or a cautious thing or a negative thing. Buy, hold, sell, that kind of stuff." Decided on [#1654](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8270703338).
- **Cost:** three tables: about 150 group rows, 1,500 stock rows and one leader row a session. A month takes about 1 to 2 seconds and under 1 GB per table, measured read only on staging. One GraphQL query. The nightly job doesn't fill the tables while their sources are on hold, so the Lead fills them by hand until then.

## Decision

1. **Three stored tables**, over the broad market of 0016: `market_group_daily` (`level`, `group_name`, `date`) for the market, its sectors, industries and sizes; `market_stock_daily` (`permaticker`, `date`); `market_leaders_daily` (`date`). Sector, industry and market value are those of the session. Labels on past sessions are mostly later ones ([0047](0047-pit-classification.md)).
2. **Rotation.** A group's return is the plain average of its members' total returns, by the membership and groups of the session before, with each move counted as at most 30% either way. A stock's own return isn't cut. The line is the running sum of log(1 + return) less log(1 + the market's return). `rotation_strength` is the line's 5-session average against its own 50-session average, in percent. `rotation_change` is the strength less its value 10 sessions earlier, in percentage points.
3. **Leaders** have an `rs_rating` of 90 or more and trade $100 million or more a day, as a 20-session average. Each is below its 50-day average, near its 21-day (up to 1 ATR above it, or under it), trending, or extended (more than 3 ATR above it).
4. **Unknown stays unknown.** A missing input leaves the figure NULL and out of the counts; it is never read as 0 or as "not above". The leader counts are NULL on a session where no stock's rating, dollar volume or place against its averages is known, and 0 only when stocks could be judged and none led.
5. **One query for many weeks.** `sigmarailMarketRotation` returns every fifth session back from a date, counted on the trading calendar; a session that isn't stored has NULL figures. It is its own query because that is more rows than a dataset query returns. Agents read the same strength and change figures through the core data query. Every other figure is read through the core data query.
6. **The page reads the figures out.** This changes the earlier rule that the page gives no reading of its own. Each reading shows its word or state name; its threshold is beside it or in the key:

| Reading | Positive | Caution | Negative |
|---|---|---|---|
| Index against its 21-day and 50-day averages | above both | above one | above neither |
| Stocks above an average | 60% or more | 40% to 60% | under 40% |
| McClellan oscillator above zero; summation index above its 10-day average | both | one | neither |
| Rotation zone | Leading | Improving, Weakening | Lagging |
| A leader's state | trending, or near its 21-day | extended | below its 50-day |
| Leaders of 20 sessions ago still above their 50-day | 60% or more | 40% to 60% | under 40% |

7. **What the readings are not.** There is no combined verdict or score and no stored allocation. No strategy reads the words. Strategy rules can't read these tables yet; people and agents read them through the core data query. A missing figure reads "Unknown".

## Why

A plain average of a fixed number of sessions depends only on those sessions, so any range can be refilled and gives the same rows. An exponential average would depend on every session before it. Without the 30% limit, one small stock's jump would set its industry's line for 50 sessions. Membership from the session before keeps a day's own move from choosing who is counted in it.

## Consequences

- The thresholds in rule 6 are the page's, served as text with each reading. They are not fields and no rule can name them.
- Changing a window, the 30% limit or a leader threshold means refilling the tables.
- The nightly job fills the tables only once their source tables come off hold. Until then the Lead fills a range by hand with `python -m sigmarail.market_figures`. It refuses when a source table has rows for under 99% of the broad-market stocks of any session it reads.
- Groups with fewer than five members are stored, and left out of the rotation query.
