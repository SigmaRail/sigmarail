---
tables: [relative_strength_base, relative_strength_ranks, relative_strength]
---

# Relative strength

A stock's relative strength rating says how its price change compares with every other stock and
fund on the same day. The rating runs from 0 to 100. At 80, the stock has done better than about
80% of them.

It is different from the relative strength index (RSI), which compares a stock's recent gains with
its own recent losses.

## How it is calculated

1. Measure each security's price change over the past year, six months, three months and one month.
   Splits are adjusted for; dividends are not counted.
2. For each period, rank every security from the weakest to the strongest that day.
3. Combine the four ranks. The year counts for 40%, and each shorter period for 20%.
4. Rank that combined result again, from 0 to 100. This is the rating.

If a shorter period is unknown, its share uses the year's rank. If the year is unknown too, that
period is left out and the others count for more. With no period known, the rating is unknown.

## What to watch for

- **The rating is a rank, not a return.** In a falling market, a stock can rate 95 and still be down.
- **Stocks and funds are ranked together.** SigmaRail has decided to rank them separately, but this
  is not built yet. See [the decision](../adr/0017-rs-rating-pool.md).
- **One stock's correction can move others.** The rating compares everything on a day, so corrected
  prices for one stock can change the ratings around it.

## Use it

- [Find leaders with a screen](../guide/screening.md#screener)
- [Use the rating to choose a strategy's stocks](../guide/writing-a-strategy/universe.md#the-screen)

## Where the numbers come from

| Step | Table | Level |
|---|---|---|
| Price changes | [`relative_strength_base`](../data-model/tables/relative_strength_base.md) | L4 |
| Ranks and rating | [`relative_strength_ranks`](../data-model/tables/relative_strength_ranks.md) | L5 |
| Rating with its moving averages | [`relative_strength`](../data-model/tables/relative_strength.md) | L6 |

In a query, the rating is the field `rs_rating`.
[Show the trail on the map](../data-model/map.md#relative_strength).
