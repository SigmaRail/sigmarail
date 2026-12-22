---
name: write-docs
description: How to write or review SigmaRail's user guide and teaching content (guide pages, Learn topics, glossary entries, worked examples, tours). Use it whenever a goal changes what a person can see or do, when a guide page or topic is written or reviewed, or when asked to improve documentation or help. For short text inside a screen, a refusal or a field description, use served-text alone.
---

# Writing documentation and teaching content

Wording rules are in [served-text](../served-text/SKILL.md); they apply to all of this and are not repeated here. This skill covers what comes before the wording: what to say, where, with what evidence. Two companions:

- [templates.md](templates.md): a prompt for each kind of piece. Answer it before you draft.
- [trading.md](trading.md): how to make a trading claim, the arithmetic to get right, and the ideas readers most often misread. Read it before you write about any slot, a backtest, or a field.

## The reader

One person, investing their own money, comfortable with charts and orders. They know what a stop is. They don't know the five slots, have never written a rule, and may never have doubted a backtest. They arrive with a task ("I want to buy strong stocks that pull back") and leave as soon as they can do it. They are clever and busy: explain ideas new to them, not ideas they trade with.

## The bar

A piece is good enough when that reader can, without asking anyone:

1. **do** the task, on the screens as they are today;
2. **predict** what SigmaRail will do in a case the page didn't show;
3. **explain** why a trader would choose this setting over its neighbour, and what each costs;
4. **doubt** the result in the right places.

Most drafts reach 1 and stop. Numbers 2 to 4 are what this role is for.

## One place for each fact

| The fact | Its home | Elsewhere |
|---|---|---|
| What a term means | glossary entry (`packages/sigmarail-spec/glossary.json`) | use the term and link it |
| What a field, action or setting is | text the Spec serves beside it | don't restate it |
| How to do a task in Studio or from an agent | one page in `docs/guide/` | link to it |
| Why a slot exists, and the trade-offs in it | the slot's page in `docs/guide/writing-a-strategy/`, in short form in its Learn topic | one sentence and a link |
| How to doubt a result | `docs/guide/backtests.md` | the one doubt that matters here, and a link |
| How the code works | `docs/architecture/` and the records | link only when a user needs it |

If your fact already has a home, improve it there. Two copies will disagree within a month.

## Method

1. **Find the change.** Fetch `main`, check your claims against it, and name the commit: a branch that is behind behaves differently. Read the issue, its agreed words and the pull request's diff summary. Write one sentence: "Before, a person …; now they …". If you can't, there may be nothing to document.
2. **Find every place that explains it.** Search the guide, the glossary, `packages/webapp/src/sigmaRail/learn/` and the examples for the old behaviour as well as the new name. Slot teaching text is in `packages/sigmarail-spec/src/sigmarail_spec/rules/slot_profiles.py`; the role file says how to change it.
3. **Use it.** Do the task in Studio on port 4300, or through the MCP tool, before you describe it. Write down each label exactly as shown. If the brief rules out signing in, take each label from the component or its test, cite file and line, and list it as not seen on screen. Say which route reaches the feature; when only an agent can use it, say what Studio offers instead.
4. **Answer the template's questions** in notes, not prose. A blank answer is something to go and find out, never something to write around.
5. **Work the example** with real numbers. When a number is something SigmaRail does, run the runtime on synthetic data (`run()` in `tests/test_v3_examples_runtime.py`): arithmetic by hand misses a limit you forgot. Include one case where the setting disappoints.
6. **Draft.** Start with what the reader gets. Put the common case first, the exceptions after it, and the reason beside the instruction.
7. **Cut.** Remove every sentence the reader could have guessed, and every one that only describes the page.
8. **Check** with the list below, then hand over the sentences others must check.

## Evidence for every claim

Keep a table in your notes, one line per claim. Put the claims a checker could doubt in your report, and the rest on the issue:

| Kind of claim | What it needs |
|---|---|
| What SigmaRail does | file and line, or what you saw on 4300, on the revision you name |
| Arithmetic | the calculation, run |
| A result from a backtest | an existing run, its dates, its costs, and what it does not show |
| A published finding | author, year, market and period studied, opened and read, not remembered |
| What traders commonly do | worded as practice ("many trend followers …"), never as proof |

A claim with no line in the table comes out. "It is well known that" is not evidence.

## What good looks like

Weak: "Set a stop loss to manage your risk. The stop is an important part of any strategy and should be chosen carefully."

It is true of every platform, tells the reader nothing to do, and hides the part that hurts.

Better: "A stop sets the price at which you admit the trade is wrong. Say you buy at $50.00 with a stop at $46.00, and size the position to lose $1,000 if it is hit: that is 250 shares. If bad news opens the stock at $41.00, you lose about $2,250, not $1,000. A stop limits an ordinary loss. It can't limit a gap, so the size of the position has to."

It gives a number to check, a case that goes wrong, and the reason the next setting exists.

## Self-check

Read the piece once as the reader, from the top, following only what it says.

- [ ] The first two sentences say what the reader will be able to do or understand.
- [ ] Every term new to the reader is explained or linked where it first appears.
- [ ] Each step names the control as it appears on screen, and says what the reader sees next.
- [ ] There is a worked example with units, and a case where the setting disappoints.
- [ ] Each choice says what it costs, not only what it gives.
- [ ] Unknown values, missing data and "nothing happened" are covered wherever the reader can meet them.
- [ ] Nothing planned is described as working. Nothing that works is missing because the page is old.
- [ ] No sentence tells the reader what to buy, or suggests a rule makes money.
- [ ] Every example value was entered and accepted by Check, and a claim about what a run does was run, not only checked.
- [ ] An example of sharing, cutting or skipping uses unequal sizes. Equal ones hide the rule.
- [ ] Each protection says when it starts, and what is unprotected before then.
- [ ] Each role or approval says who does it when the reader works alone, and where it is recorded.
- [ ] One thing has one name throughout.
- [ ] Every claim has its line of evidence.
- [ ] Links work and lead to a finished page. If the page is still planned, say what works today instead. Generated pages were regenerated, not edited.

## Independent checks

You can't see what you left out, so three others look:

1. **A fresh reader.** The Lead launches a subagent that is given only the finished piece and the reader description above. It says what it would do next, predicts one case the piece doesn't show, and lists every sentence it had to read twice. A wrong prediction is a fault in the piece.
2. **The Architect** checks the sentences that state what the runtime does.
3. **The slot's research role** checks that the trading is sound.

When a check finds the same kind of fault twice, report it to the Lead, so the Architect changes this skill.
