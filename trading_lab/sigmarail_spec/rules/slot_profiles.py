"""Each slot's profile: what it does, what its rules can use, what they can do, what comes out (ADR 0090).

Studio's Learn sidecar and the MCP read these, and neither writes slot text of its own
(principle 8). The text is the learning designer's, checked for runtime truth; it says what
the code does (ADR 0082 rule 5).

- ``does``: the slot's first topic, under its question (ADR 0054 rule 1).
- ``inputs``: what the slot's rules can use, in plain words, each with the namespaces it means.
- ``capabilities``: one topic each, in teaching order. Each carries the accepted records that
  decide it (rule 3) and the example strategy's rule ids its example names (rule 4).
- ``outputs``: what the slot hands on, with records.
- ``rules_run``: this slot's line of "How rules run", including what happens when no rule matches.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProfileInput:
    """One thing a slot's rules can use, as a person names it."""

    id: str
    text: str
    #: The namespaces this item means, so a reader can link to their fields; empty for a note.
    namespaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProfileItem:
    """One capability or output of a slot: one sidecar topic.

    ``records`` are the accepted records that decide it (ADR 0090 rule 3). ``rules`` are the
    rule ids of the example strategy its ``example`` names (rule 4).
    """

    id: str
    title: str
    text: str
    records: tuple[str, ...]
    example: str = ""
    rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class SlotProfile:
    does: str
    inputs: tuple[ProfileInput, ...]
    rules_run: str
    capabilities: tuple[ProfileItem, ...] = ()
    outputs: tuple[ProfileItem, ...] = ()


#: The sentence every slot after Universe repeats on how to reach a value that isn't there.
_REACH = ("Your rules see only the stock values the Universe screen returns. To use another, add it under "
          "Returned fields.")

PROFILES: dict[str, SlotProfile] = {
    "universe": SlotProfile(
        does=("Universe builds today's watchlist. A screen picks stocks from the market data, then your rules "
              "look at each one and keep or drop it. The stocks it keeps are the only new candidates the later "
              "slots see. Stocks you already hold are looked at anyway."),
        inputs=(
            ProfileInput("row", "The stock's values from the screen: price, RS rating, averages and the rest, as "
                         "of yesterday's close.", ("row",)),
            ProfileInput("market", "The market's state: SPY's trend, breadth and volatility.", ("mkt", "regime")),
            ProfileInput("named", "Numbers and formulas you named at the top of the strategy.", ("param", "def")),
            ProfileInput("reach", "Anything the screen can filter on can go in the screen. Your rules, and every "
                         "later slot, see only the fields the screen returns. To use another, add it under "
                         "Returned fields."),
        ),
        rules_run=("A stock is on the watchlist if a rule keeps it and no rule drops it. Drop wins. A stock no rule "
                   "keeps is left off."),
    ),
    "alpha": SlotProfile(
        does=("Alpha looks at each watchlist stock, and each one you hold, and flags the ones your setup rule "
              "matches. A flag doesn't buy anything: it makes the stock a candidate for Portfolio for a few days."),
        inputs=(
            ProfileInput("row", "The stock's screen values (yesterday's close).", ("row",)),
            ProfileInput("position", "Your position in it, if you hold it, for add-on or re-entry setups.",
                         ("pos",)),
            ProfileInput("market", "The market's state.", ("mkt", "regime")),
            ProfileInput("named", "Your named numbers and formulas.", ("param", "def")),
            ProfileInput("reach", _REACH),
        ),
        rules_run=("The first rule that flags a stock wins; the rules below it don't run for that stock. A stock no "
                   "rule flags gets no new flag today, but an earlier flag still lasts its days."),
    ),
    "portfolio": SlotProfile(
        does=("Portfolio looks at each candidate and each holding, and sets how many shares or what share of the "
              "account to hold. Then the allocation fits the new buys into the room left, best candidates first."),
        inputs=(
            ProfileInput("account", "The account: equity, cash and drawdown. Equity, to size from risk.", ("acct",)),
            ProfileInput("row", "The stock's screen values.", ("row",)),
            ProfileInput("position", "Your position. Whether it's open, to buy only once.", ("pos",)),
            ProfileInput("order", "Whether an order is still working.", ("order",)),
            ProfileInput("history", "Whether Risk sold it recently (cooldown).", ("sym",)),
            ProfileInput("candidate", "The candidate's flag: its confidence and weight.", ("cand",)),
            ProfileInput("group", "The holdings in its sector, for group limits.", ("grp",)),
            ProfileInput("market", "The market and your named values.", ("mkt", "regime", "param", "def")),
            ProfileInput("reach", _REACH),
        ),
        rules_run=("Every rule runs. When two set a target for the same stock, the lower-priority one wins, so write "
                   "the general rule higher and the exception lower. Exit stops the rules below it. If no rule sets "
                   "a target, the holding and its working orders stay as they are: only a rule sells."),
    ),
    "risk": SlotProfile(
        does=("For each stock you hold, Risk can set or move its stop, sell some or all of it, keep it from being "
              "bought back for a while, and pause new buying for the whole account."),
        inputs=(
            ProfileInput("position", "Your position: entry, stop, R, return and days held.", ("pos",)),
            ProfileInput("row", "The stock's screen values.", ("row",)),
            ProfileInput("account", "The account: drawdown and equity.", ("acct",)),
            ProfileInput("history", "Whether the stock was sold recently.", ("sym",)),
            ProfileInput("market", "The market and your named values.", ("mkt", "regime", "param", "def")),
            ProfileInput("reach", _REACH),
        ),
        rules_run=("Rules run highest priority first, and a sale of the whole position stops the rest. Rules in one "
                   "pass all read the stop as it was when the pass started, and the last stop set wins. When a rule "
                   "sets a new stop, the rules that haven't matched yet run again on it. If no rule matches, "
                   "nothing changes: the stop stays where it was."),
    ),
    "execution": SlotProfile(
        does=("For every stock whose target differs from what you hold, Execution picks the order: at the open, a "
              "limit for the day, or a buy stop. It can also attach a protective stop to a buy."),
        inputs=(
            ProfileInput("side", "The order's side (buy or sell), known only here.", ("order",)),
            ProfileInput("account", "The account.", ("acct",)),
            ProfileInput("row", "The stock's screen values. For a stock that left the watchlist, a sell priced from "
                         "them can place nothing. Use a market order to be sure it sells.", ("row",)),
            ProfileInput("market", "The market and your named values.", ("mkt", "regime", "param", "def")),
            ProfileInput("costs", "The run's costs: set when you run a backtest, not here."),
        ),
        rules_run=("The first rule that places an order wins. Every change must match a rule, or the run stops. Keep "
                   "one rule that always matches, like the example's Market on open."),
    ),
}


def profile_json(profile: SlotProfile) -> dict:
    """A profile as served: ``v3_authoring().slots[].profile`` (ADR 0090 rule 1)."""

    def item(i: ProfileItem) -> dict:
        return {"id": i.id, "title": i.title, "text": i.text, "example": i.example or None,
                "rules": list(i.rules), "records": list(i.records)}

    return {
        "does": profile.does,
        "inputs": [{"id": i.id, "text": i.text, "namespaces": list(i.namespaces)} for i in profile.inputs],
        "capabilities": [item(i) for i in profile.capabilities],
        "outputs": [item(i) for i in profile.outputs],
        "rules_run": profile.rules_run,
    }


__all__ = ["PROFILES", "ProfileInput", "ProfileItem", "SlotProfile", "profile_json"]
