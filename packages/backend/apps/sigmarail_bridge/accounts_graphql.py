"""The GraphQL types of ``sigmarailAccounts`` (issue 1659). The reads and rules are in ``accounts``."""

from __future__ import annotations

import graphene


class SigmaRailAccountSession(graphene.ObjectType):
    date = graphene.String(required=True, description="The session's date.")
    total_equity = graphene.Float(
        required=True,
        description="The account's whole value at the session's close, in US dollars, as the brokerage reports it.",
    )
    net_deposits = graphene.Float(
        description=(
            "Deposits minus withdrawals since the session before, in US dollars. Null when the account has an "
            "activity whose kind or date isn't known, or a transfer with no cash amount, in that time: the "
            "session's return is then unknown."
        ),
    )
    spy_close = graphene.Float(
        description="SPY's close on the session, adjusted for splits. Null when it isn't stored.",
    )
    supported = graphene.Boolean(
        required=True,
        description=(
            "Whether the account's own records support totalEquity: it is within 1% of the latest holdings walked "
            "back through the account's activities and priced at this session's close, plus cash. A return over a "
            "session that isn't supported is unknown."
        ),
    )


class SigmaRailAccountHolding(graphene.ObjectType):
    symbol = graphene.String(description="The holding's symbol. Null when the brokerage gives none.")
    value = graphene.Float(
        description=(
            "Its value in US dollars: the shares held at snapshotAt times the price priceSource names. Negative "
            "for a short position. Null for an option, for a holding in another currency and when no price is "
            "known."
        )
    )
    price_source = graphene.String(
        description=(
            "Which price valued it. closeunadj: SigmaRail's stored unadjusted close. brokerage: the brokerage's "
            "own price, used only when no close is stored. Null when the holding has no value."
        )
    )
    price_date = graphene.String(
        description=(
            "The date of that price: the session of the close, or the New York date of the snapshot the "
            "brokerage's price came with. Null when the holding has no value."
        )
    )
    ret_1d = graphene.Float(
        name="ret1d",
        description=(
            "The symbol's return on priceDate, as a fraction: its adjusted close on priceDate over its adjusted "
            "close on the session before, minus 1. Null unless priceSource is closeunadj, and when either close "
            "isn't stored."
        ),
    )
    cost = graphene.Float(
        description=(
            "What was paid for it, in US dollars: the shares held times the brokerage's average purchase price. "
            "Null when the brokerage doesn't say."
        )
    )
    bought_on = graphene.String(description="The session it was bought. Null: this isn't stored yet.")
    spy_close_at_buy = graphene.Float(
        description="SPY's close on the session it was bought. Null without that session."
    )
    yearly_dividends = graphene.Float(
        description="A year of dividends at its current rate, in US dollars. Null: this isn't stored yet."
    )


class SigmaRailAccount(graphene.ObjectType):
    account_id = graphene.String(
        required=True, description="An ID for this account in Studio. It isn't the brokerage's account number."
    )
    name = graphene.String(required=True, description="The account's name at the brokerage.")
    institution_name = graphene.String(
        description="The brokerage's name. Null for a paper account or when it isn't known."
    )
    paper = graphene.Boolean(
        required=True, description="True for a paper account, which holds no real money and belongs in no total."
    )
    snapshot_at = graphene.String(
        description=(
            "When this account's holdings and cash were last read from the brokerage, in UTC: the newer of the "
            "two snapshots. Null if never."
        )
    )
    sessions = graphene.List(
        graphene.NonNull(SigmaRailAccountSession),
        required=True,
        description=(
            "The account's value at each market session, oldest first. The newest is the last close the brokerage "
            "has reported, which can be older than snapshotAt. Empty when the account isn't in US dollars."
        ),
    )
    cash_outside_holdings = graphene.Float(
        description=(
            "Cash outside every holding at snapshotAt, in US dollars: the brokerage's cash figure minus the value "
            "of the holdings it marks as cash equivalent, which that figure already contains. Negative when the "
            "account has borrowed. Null when it isn't known."
        )
    )
    holdings = graphene.List(
        graphene.NonNull(SigmaRailAccountHolding),
        required=True,
        description="Everything the account held at snapshotAt. Empty when it held nothing.",
    )


class SigmaRailAccounts(graphene.ObjectType):
    refusal = graphene.String(description="Why the accounts aren't given to you. Null when they are.")
    snapshot_at = graphene.String(
        description="When any account was last read from the brokerage, in UTC: the newest snapshotAt. Null if never."
    )
    priced_on = graphene.String(
        description=(
            "The latest session with stored prices: the priceDate of every holding valued at a stored close. Null "
            "when no price is stored."
        )
    )
    accounts = graphene.List(
        graphene.NonNull(SigmaRailAccount),
        description=(
            "The stored brokerage accounts that are kept up to date. An empty list means none is stored. "
            "Null when refused."
        ),
    )


ACCOUNTS_FIELD = graphene.Field(
    SigmaRailAccounts,
    tenant_id=graphene.ID(required=True, description="The tenant to read as."),
    description=(
        "The stored brokerage accounts with their value per session, cash and holdings. Only the owner of the "
        "workspace the accounts belong to gets them. A null figure is unknown, not zero."
    ),
)
