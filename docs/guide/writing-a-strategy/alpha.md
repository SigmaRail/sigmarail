# Alpha

The Alpha step marks which universe stocks show the setup you trade today. It does this with an
insight: a note that the stock is a candidate. An insight buys nothing. Portfolio rules read it
and decide what to hold.

## Emit an insight

Alpha has one action, **Emit an insight**, with these fields:

- **Direction**: up, down or flat. Only up is accepted, since strategies are long only.
- **Life in sessions**: how many decisions the insight lives, counting the one that made it.
- **Confidence** and **Suggested weight**: optional numbers. Only Portfolio rules that read them
  use them; the allocation ignores the weight.
- **Setup name**: the setup's name. Left empty, the setup is named after the rule that gave the
  insight.

When an insight expires, nothing is sold. A new insight on the same stock replaces the old one.

## The worked example

The worked example has one rule, "Breakout": when the session high is at a new 90-day high, emit
an up insight that lives 5 sessions, with a confidence of the relative strength rating ÷ 100. A
stock at a rating of 92 gets a confidence of 0.92.

Emitting an insight is terminal: the first matching rule, by priority, gives the stock its
insight, and lower rules are skipped. To trade two setups, write one rule each and put the one you
prefer higher. A stock that matches no rule gets no new insight, and any insight it already has
keeps living until it expires.

See [Insight](../glossary.md#insight), [Setup](../glossary.md#setup) and
[Candidate](../glossary.md#candidate) in the glossary.

Back to [Writing a strategy](README.md). Next: [Portfolio](portfolio.md).
