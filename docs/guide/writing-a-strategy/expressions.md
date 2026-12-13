# Expressions

An expression is how a strategy says a condition or computes a value: a screen's condition, a
rule's condition, a target's size, a stop's price or a definition. Studio shows each one in plain
words. To change one, use its pencil to open the Expression editor.

## The Expression editor

The editor shows the expression as text you can type, such as:

```
px.rs_rating >= 80
```

Below the box, **Result** says what the expression gives, such as true or false, and **Reads**
repeats it in plain words: "Relative strength rating (percentile 0-100) is at least 80". If the
text can't be read, the editor says what is wrong and what to do, for example "The expression
ends before it is complete. Finish it, or remove the last operator.", and won't save it.

## Names

A name starts with where its value comes from:

| Start | The value comes from | Example |
|---|---|---|
| `px.` | the stock's data on the data date, as in the Screener | `px.closeunadj` |
| `pos.` | the open position | `pos.stop`, `pos.r` |
| `order.` | the stock's working order | `order.is_pending` |
| `sym.` | the stock's state in the strategy | `sym.cooldown_active` |
| `cand.` | the stock's live insight, in Portfolio rules | `cand.confidence` |
| `acct.` | the account | `acct.equity` |
| `param.` | a parameter from Settings | `param.max_names` |
| `def.` | a definition from Settings | `def.stop_distance` |

The **Reads** line gives each field's title and unit. Use it to check that you picked the field
you meant.

## Writing an expression

- Compare with `>`, `>=`, `<`, `<=`, `==` and `!=`. A single `=` reads as `==`.
- Test a list with `in`: `px.sector in ("Technology", "Energy")`.
- Join tests with `and` and `or`, and turn one round with `not`.
- Compute with `+`, `-`, `*` and `/`, and group with parentheses.
- Use `min(a, b)`, `max(a, b)`, `abs(x)`, `pow(base, exponent)` and
  `if(test, then, otherwise)`.

Without parentheses, `*` and `/` bind tightest, then `+` and `-`, then comparisons, then `not`,
then `and`, then `or`.

Percent fields and fraction fields differ: an average true range of 3% is written `3`, while a
3-month return of 3% is `0.03`. The **Reads** line names the unit. Studio won't run a strategy that
compares prices on different bases, such as a raw close with an adjusted average.

## Unknown values

A value is unknown when the data is missing, a stop isn't set yet, or a division is by zero. A
test that reads an unknown value is neither true nor false. A rule fires only when its whole
condition is exactly true: under `or`, one true test is enough; under `and`, one false test
already makes it false.

To act on a missing value, say so:

- `is_known(pos.stop)` is true when the position has a stop.
- `coalesce(px.perf_5d, 0)` reads as "or else": the 5-session return, or else 0.

## Looking back in time

In the Universe screen, and in definitions it uses, five functions read the stock's own earlier
sessions. Each takes a number of sessions from 1 to 504:

| Function | Gives | Example |
|---|---|---|
| `lag(x, n)` | `x` as of `n` sessions ago | `lag(px.close, 1)` |
| `window(fn, x, n)` | the `mean`, `max`, `min`, `sum` or `std` of `x` over the last `n` sessions | `window(max, px.highadj, 20)` |
| `count(test, n)` | how many of the last `n` sessions the test was true | `count(px.price_above_sma50d, 3) = 3` |
| `since(test, n)` | sessions since the test was last true, 0 for today | `since(px.price_above_sma50d, 10)` |
| `value_at(test, x, n)` | `x` on the latest of the last `n` sessions the test was true | |

A stock with fewer sessions than a function needs reads unknown. A crossover is
`px.close > px.sma50d and lag(px.close, 1) <= lag(px.sma50d, 1)`.

See [Condition](../glossary.md#condition), [Unknown](../glossary.md#unknown),
[Price basis](../glossary.md#price_basis) and
[Percent or fraction](../glossary.md#percent_fraction) in the glossary.

Back to [Writing a strategy](README.md).
