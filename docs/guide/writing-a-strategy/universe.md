# Universe

The Universe step picks which stocks the strategy may consider at each decision. It has two parts:
a screen, written as in the [Screener](../screening.md), and rules that keep or drop what the
screen returns.

## The screen

**Screen for** lists the conditions a stock must meet, joined by "and". The worked example asks
for:

- Trend Template, all 8 conditions met;
- [Relative strength](../../concepts/relative-strength.md) rating (percentile 0-100) is at least 80;
- Close within 25% of the 52-week high;
- Close, unadjusted as traded (price) is at least 10;
- Average daily dollar volume, 20 sessions (USD) is at least 10,000,000.

Above the list, Studio says how many stocks it scanned and for which day. Under each condition it
counts the stocks still left after it, how many it alone removes, and how many have no value for
it (unknown). A stock with an unknown value for a condition doesn't pass it. Use these counts to
find the condition that does the most work, or one that removes too much.

Use the pencil to edit a condition in the [Expression editor](expressions.md), the arrows to
reorder, × to remove it, and **+ Condition** to add one. You can also
[start a strategy from a screen](README.md#start-from-a-screen) you already have.

**Sort by** orders what passed: the worked example sorts by relative strength rating, highest
first, then by ticker. **Keep** sets how many to take from the top: the example keeps the top 50.
The limit comes first: it is applied before your rules, so rules only see the stocks it kept.

## Universe rules

Universe rules have two actions, **Include** and **Exclude**. A stock no rule includes is left
out. The worked example has one rule, "Include query rows": when true, include. Every stock the
screen kept is a member.

Leaving the universe doesn't sell anything by itself. A stock you hold stays held until a Portfolio
or Risk rule sells it. Such a rule can read whether the stock is still a member, as the
[starting sell rule](README.md#start-from-a-screen) of a strategy begun from a screen does. An
insight Alpha gave also stays live after its stock leaves the universe.

## Check the members

**Membership over time** shows the members for the strategy as edited, read on each data date. It
doesn't show holdings that left the universe. This is a preview, not a run. The table beside it
shows, for each stock, whether it was included and which rule decided: for example, "Kept by:
Include query rows".

See [Universe member](../glossary.md#universe_member) and
[Data date](../glossary.md#data_date) in the glossary.

Back to [Writing a strategy](README.md). Next: [Alpha](alpha.md).
