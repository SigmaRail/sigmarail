"""The GraphQL types of ``sigmarailStockSummary`` and what a request selects from it (ADR 0069).

Every field has its source name, which Graphene serves in camelCase. The texts are the ones agreed
in #507 and, for ``listing``, #1441; the webapp and the MCP tool both serve them from here.
"""

from __future__ import annotations

import graphene
from graphql import GraphQLError
from graphql.execution.collect_fields import collect_sub_fields
from graphql.execution.values import get_argument_values
from rest_framework.exceptions import ValidationError
from sigmarail.stock_summary import PARTS

#: What is served on a part whose read failed.
PART_FAILED = {
    "names": "Couldn't load the company's name and industry. They aren't unknown: the read failed. Try again.",
    "listing": (
        "Couldn't load whether the stock is delisted, or its website and SEC filings addresses. They aren't "
        "unknown: the read failed. Try again."
    ),
    "price": "Couldn't load the price facts. They aren't unknown: the read failed. Try again.",
    "strength": "Couldn't load the returns and strength ranks. They aren't unknown: the read failed. Try again.",
    "ratings": "Couldn't load the ratings. They aren't unknown: the read failed. Try again.",
    "valuation": "Couldn't load the valuation. It isn't unknown: the read failed. Try again.",
    "growth": "Couldn't load the growth figures. They aren't unknown: the read failed. Try again.",
    "restated": (
        "Couldn't load the profitability and liabilities figures. They aren't unknown: the read failed. Try again."
    ),
    "ownership": "Couldn't load the institutional holders. They aren't unknown: the read failed. Try again.",
    "quarters": "Couldn't load the filed quarters. This doesn't mean none were filed: the read failed. Try again.",
    "years": "Couldn't load the filed years. This doesn't mean none were filed: the read failed. Try again.",
    "bars": (
        "Couldn't load the price bars. This doesn't mean there are none: the read failed. Try again, or ask "
        "for fewer sessions."
    ),
}


def _answered(key):
    """A field the reader returns under ``key``."""
    return lambda answer, info: answer[key]


def _part(name):
    """A part of the answer, or its own error when its read failed."""

    def resolve(answer, info, **_arguments):
        if name in answer["errors"]:
            raise GraphQLError(PART_FAILED[name])
        return answer[name]

    return resolve


class SigmaRailStockSummaryNames(graphene.ObjectType):
    company_name = graphene.String(
        description=("The company's name today, whichever session you ask for. Null when none is stored.")
    )
    exchange = graphene.String(
        description=(
            "The exchange the stock is listed on. On a past session it may not be the one it had then. Null "
            "when none is stored."
        )
    )
    sector = graphene.String(
        description=(
            "The company's sector. On a past session it may not be the one it had then. Null when none is stored."
        )
    )
    industry = graphene.String(
        description=(
            "The company's industry. On a past session it may not be the one it had then. Null when none is stored."
        )
    )
    classification_pit = graphene.Boolean(
        description=(
            "False means the sector, industry and exchange were not recorded at the time of this session, so "
            "they may differ from the ones it had then. True does not prove that they were: many older "
            "sessions are marked true by mistake. Don't rely on true for a past session. It says nothing about"
            " companyName."
        )
    )


class SigmaRailStockSummaryListing(graphene.ObjectType):
    isdelisted = graphene.Boolean(
        description=("True when the stock is no longer listed on an exchange. Null when not known.")
    )
    companysite = graphene.String(
        description=("The address of the company's website. Null when none is stored.")
    )
    secfilings = graphene.String(
        description=("The address of the company's filings on the SEC's website. Null when none is stored.")
    )


class SigmaRailStockSummaryPrice(graphene.ObjectType):
    close = graphene.Float(description="The closing price, in US dollars, adjusted for splits.")
    sma50d = graphene.Float(
        description=(
            "The average close of the last 50 sessions, in US dollars. Null when the stock has fewer than 50 "
            "sessions."
        )
    )
    sma200d = graphene.Float(
        description=(
            "The average close of the last 200 sessions, in US dollars. Null when the stock has fewer than 200"
            " sessions."
        )
    )
    high_52w = graphene.Float(
        description=(
            "The highest price of the last 252 sessions, about 52 weeks, in US dollars. Null when the stock "
            "has fewer than 252 sessions."
        )
    )
    low_52w = graphene.Float(
        description=(
            "The lowest price of the last 252 sessions, about 52 weeks, in US dollars. Null when the stock has"
            " fewer than 252 sessions."
        )
    )
    avg_vol_50d = graphene.Float(
        description=(
            "The average number of shares traded a day over the last 50 sessions, adjusted for splits. Null "
            "when the stock has fewer than 50 sessions."
        )
    )
    atr_14_pct = graphene.Float(
        description=(
            "The average of the last 14 sessions' true range, as a percent of the closing price: 2.5 means "
            "2.5%. A session's true range runs from its high to its low and includes any gap from the previous"
            " close. Null when the stock has fewer than 15 sessions."
        )
    )
    price_vs_52w_high = graphene.Float(
        description=(
            "The close as a percent of the 52-week high: 100 means at the high, and 90 means 10% below it. "
            "Null when the stock has fewer than 252 sessions."
        )
    )


class SigmaRailStockSummaryStrength(graphene.ObjectType):
    perf_5d = graphene.Float(
        description=(
            "Price change over the last 5 sessions, as a fraction: 0.05 means 5%. Null when the stock's "
            "history is too short."
        )
    )
    perf_1m = graphene.Float(
        description=(
            "Price change over the last 21 sessions, about one month, as a fraction: 0.05 means 5%. Null when "
            "the stock's history is too short."
        )
    )
    perf_3m = graphene.Float(
        description=(
            "Price change over the last 63 sessions, about three months, as a fraction: 0.05 means 5%. Null "
            "when the stock's history is too short."
        )
    )
    perf_6m = graphene.Float(
        description=(
            "Price change over the last 126 sessions, about six months, as a fraction: 0.05 means 5%. Null "
            "when the stock's history is too short."
        )
    )
    perf_1y = graphene.Float(
        description=(
            "Price change over the last 252 sessions, about one year, as a fraction: 0.05 means 5%. Null when "
            "the stock's history is too short."
        )
    )
    rs_rating = graphene.Float(
        description=(
            "Relative strength, from 0 to 100: how the stock's returns over 1, 3, 6 and 12 months rank against"
            " all stocks and ETFs that session. Higher is stronger. A stock listed for less than a year is "
            "ranked on the periods it has. Null when it can't be ranked."
        )
    )
    industry_group_rank = graphene.Float(
        description=(
            "How the stock's industry group ranks against other groups that session, from 0 to 100, by the "
            "average relative strength of its stocks. Higher is stronger, so 1 is weak, not first. The group "
            "comes from the stock's SIC code, a US government industry code, so it can differ from the "
            "industry field under names. On a past session, this rank may use industries that some stocks "
            "didn't have on that date. Null when it can't be ranked."
        )
    )


class SigmaRailStockSummaryRatings(graphene.ObjectType):
    technical_rating = graphene.Float(
        description=(
            "A 0 to 100 score for the strength of the price trend: relative strength, price against its 50-day"
            " and 200-day averages, place in the 52-week range, and volume. With less than a year of history, "
            "the averages and the range cover only the sessions the stock has, and a missing relative strength"
            " scores no points, so the score can be too high or too low. Null when no score is stored for this"
            " session."
        )
    )
    setup_quality_rating = graphene.Float(
        description=(
            "A 0 to 100 score for how tight the price is: narrow daily ranges over the last 30 sessions, a "
            "5-session range that is small next to the 90-session range, and volume that is drying up. Being "
            "near the 90-day high adds nothing. Up to 10 of the points go only to a stock at least 85% below "
            "that high, so any other stock scores 90 at most. A missing input scores no points. With less than"
            " 90 sessions of history, the score uses the sessions the stock has. Null when no score is stored "
            "for this session."
        )
    )
    growth_rating = graphene.Float(
        description=(
            "A 0 to 100 score: the average of yearly sales growth and yearly EPS growth over three years, in "
            "percent. An average below 0 scores 0, and one above 100 scores 100. Null when either growth rate "
            "is unknown, which includes a loss now or three years ago."
        )
    )
    overall_score = graphene.Float(
        description=(
            "A 0 to 100 score that is 60% technical and 40% fundamental. Its technical part is the average of "
            "technicalRating and setupQualityRating. Its fundamental part always counts dividends as 0, so the"
            " highest score possible is 92. Null when either part is unknown."
        )
    )


class SigmaRailStockSummaryValuation(graphene.ObjectType):
    marketcap = graphene.Float(
        description=("Market value, in millions of US dollars: 2500 means $2.5 billion. Null when unknown.")
    )
    pe = graphene.Float(
        description=(
            "Price to earnings: market value divided by net income. A negative figure means the company made a"
            " loss, not that the stock is cheap. Null when unknown."
        )
    )
    ps = graphene.Float(
        description=(
            "Price to sales: market value divided by sales, rounded to one decimal. 0 is a real ratio below "
            "0.05, not a missing one. Null when unknown."
        )
    )


class SigmaRailStockSummaryGrowth(graphene.ObjectType):
    arq_revenue_growth_yoy = graphene.Float(
        description=(
            "Sales in the latest filed quarter against the same quarter a year earlier, as a fraction: 0.05 "
            "means 5%. Null when the earlier quarter is unknown or had no sales."
        )
    )
    arq_eps_growth_yoy = graphene.Float(
        description=(
            "Diluted EPS in the latest filed quarter against the same quarter a year earlier, as a fraction: "
            "0.05 means 5%. When the earlier quarter was a loss, the change is measured against the size of "
            "that loss, so a positive figure can still be a loss. Null when the earlier quarter is unknown or "
            "was zero."
        )
    )
    ary_revenue_yoy_growth = graphene.Float(
        description=(
            "Sales in the latest filed fiscal year against the year before, as a fraction: 0.05 means 5%. Null"
            " when the year before is unknown or had no sales."
        )
    )
    ary_eps_growth_yoy = graphene.Float(
        description=(
            "Diluted EPS in the latest filed fiscal year against the year before, as a fraction: 0.05 means "
            "5%. Null when the year before is unknown, zero or a loss."
        )
    )


class SigmaRailStockSummaryRestated(graphene.ObjectType):
    mrt_grossmargin = graphene.Float(
        description=(
            "Gross profit divided by sales over the last twelve months, as a fraction: 0.4 means 40%. Null on "
            "any session before latestLoadedDate, or when there are no twelve-month sales."
        )
    )
    mrt_netmargin = graphene.Float(
        description=(
            "Net income divided by sales over the last twelve months, as a fraction: 0.1 means 10%. Null on "
            "any session before latestLoadedDate, or when there are no twelve-month sales."
        )
    )
    mrt_roe = graphene.Float(
        description=(
            "Return on equity: net income over the last twelve months divided by average shareholders' equity,"
            " as a fraction: 0.15 means 15%. Null on any session before latestLoadedDate, or when twelve-month"
            " figures or average equity are missing."
        )
    )
    mrt_roic = graphene.Float(
        description=(
            "Return on invested capital: earnings before interest and tax over the last twelve months divided "
            "by average invested capital, as a fraction: 0.15 means 15%. Null on any session before "
            "latestLoadedDate, or when twelve-month figures or average invested capital are missing."
        )
    )
    mrq_de = graphene.Float(
        description=(
            "Liabilities to equity: total liabilities divided by shareholders' equity at the latest quarter "
            "end. It is a ratio: 1.5 means $1.50 of liabilities for each $1 of equity. It counts all "
            "liabilities, not only borrowings. A negative figure means the company owes more than it owns. "
            "Null on any session before latestLoadedDate, or when it is unknown."
        )
    )


class SigmaRailStockSummaryOwnership(graphene.ObjectType):
    inst_shrholders = graphene.Float(
        description=(
            "The number of institutions holding the stock at the end of the quarter in instCalendardate. Null "
            "when no holders are on file."
        )
    )
    inst_shrholders_qoq_pct = graphene.Float(
        description=(
            "The change in the number of institutions from the last earlier quarter that counts, in percent: 5"
            " means 5% more holders. That is usually the quarter before, but can be older. It counts holders, "
            "not shares. Null when either quarter is missing."
        )
    )
    inst_calendardate = graphene.String(
        description=(
            "The last day of the quarter these holdings are for. It is not the date they were filed, which is "
            "later. Null when no holders are on file."
        )
    )


class SigmaRailStockSummaryYear(graphene.ObjectType):
    reportperiod = graphene.String(description="The last day of the fiscal period.")
    datekey = graphene.String(description="The date this filing was made. Its figures count from the next session.")
    revenueusd = graphene.Float(
        description=(
            "Sales for the period, in US dollars. Null when unknown. A 0 can mean the company didn't report sales."
        )
    )
    epsdil_usd = graphene.Float(
        description=(
            "Diluted earnings per share for the period, in US dollars. It is the filed figure divided by the "
            "filing's exchange rate to the dollar, adjusted for later splits. Null when the diluted figure or "
            "the exchange rate is missing."
        )
    )


class SigmaRailStockSummaryQuarter(SigmaRailStockSummaryYear):
    grossmargin = graphene.Float(
        description=(
            "Gross profit divided by sales for the quarter, as a fraction: 0.4 means 40%. Null when the "
            "quarter has no sales."
        )
    )
    netmargin = graphene.Float(
        description=(
            "Net income divided by sales for the quarter, as a fraction: 0.1 means 10%. Null when the quarter "
            "has no sales."
        )
    )


class SigmaRailStockSummaryBar(graphene.ObjectType):
    date = graphene.String(description="The session's date.")
    open = graphene.Float(description="The opening price, in US dollars, adjusted for splits.")
    high = graphene.Float(description="The highest price of the session, in US dollars, adjusted for splits.")
    low = graphene.Float(description="The lowest price of the session, in US dollars, adjusted for splits.")
    close = graphene.Float(description="The closing price, in US dollars, adjusted for splits.")
    volume = graphene.Float(description="The number of shares traded, adjusted for splits.")
    sma50d = graphene.Float(
        description=(
            "The average close of the 50 sessions ending here, in US dollars. Null before the stock's 50th session."
        )
    )
    sma200d = graphene.Float(
        description=(
            "The average close of the 200 sessions ending here, in US dollars. Null before the stock's 200th "
            "session."
        )
    )
    ema21d = graphene.Float(
        description=(
            "The 21-session exponential average of the close, in US dollars. It gives recent sessions more "
            "weight. Null before the stock's 21st session."
        )
    )
    spy_close = graphene.Float(
        description=(
            "The closing price of SPY, the S&P 500 ETF, that session, in US dollars, adjusted for splits. Null"
            " when SPY has no price that session."
        )
    )


class SigmaRailStockSummary(graphene.ObjectType):
    ticker = graphene.String(
        required=True,
        resolver=_answered("ticker"),
        description="The ticker this answer is for.",
    )
    as_of_date = graphene.String(
        resolver=_answered("asOfDate"),
        description=(
            "The session the figures are for. Null when the stock has no session on or before the date asked for."
        ),
    )
    requested_as_of_date = graphene.String(
        resolver=_answered("requestedAsOfDate"),
        description="The date asked for. Null when no date was given.",
    )
    latest_available_date = graphene.String(
        resolver=_answered("latestAvailableDate"),
        description=(
            "This stock's own latest session, even when it is after the date asked for. Null when no prices "
            "are stored for the ticker."
        ),
    )
    latest_loaded_date = graphene.String(
        resolver=_answered("latestLoadedDate"),
        description=(
            "The latest session stored for any stock. When asOfDate is earlier than this, the figures are not "
            "current. Null only when no prices are stored at all."
        ),
    )
    availability_status = graphene.String(
        required=True,
        resolver=_answered("availabilityStatus"),
        description=(
            "How asOfDate relates to the date asked for. latest_available: no date was given, so this is the "
            "stock's own latest session, which can be long ago if it stopped trading. exact: the date asked "
            "for. prior_available: the stock has no session on the date asked for, so this is the latest one "
            "before it. no_data: no date was given and no prices are stored for the ticker. "
            "no_data_on_or_before_as_of: the stock has no session on or before the date asked for. With the "
            "last two, every part except listing is null."
        ),
    )
    has_earlier_bars = graphene.Boolean(
        resolver=_answered("hasEarlierBars"),
        description=(
            "True when the stock has sessions earlier than the ones asked for in bars. False when it has none,"
            " or when the whole history was asked for. Null when there is no session or bars wasn't requested."
            " Use this, not the number of bars, to tell whether the history is complete."
        ),
    )
    names = graphene.Field(
        SigmaRailStockSummaryNames,
        resolver=_part("names"),
        description=(
            "The company's name, exchange, sector and industry. On a past session, these may not be the ones "
            "it had on that date."
        ),
    )
    listing = graphene.Field(
        SigmaRailStockSummaryListing,
        resolver=_part("listing"),
        description=(
            "Whether the stock is delisted, and addresses for reading about the company elsewhere. All are "
            "today's, whichever session you ask for."
        ),
    )
    price = graphene.Field(
        SigmaRailStockSummaryPrice,
        resolver=_part("price"),
        description=(
            "The closing price and what it is measured against. Prices and volumes are adjusted for splits up "
            "to the last data load, so on a past session they can differ from the prices traded that day. They"
            " are not adjusted for dividends."
        ),
    )
    strength = graphene.Field(
        SigmaRailStockSummaryStrength,
        resolver=_part("strength"),
        description=(
            "The stock's returns and how they rank. Returns are fractions: 0.05 means 5%. They are price "
            "change only. Dividends and spin-offs are not included."
        ),
    )
    ratings = graphene.Field(
        SigmaRailStockSummaryRatings,
        resolver=_part("ratings"),
        description=(
            "SigmaRail's scores for the stock, from 0 to 100. Higher is better. They are scores, not ranks: 80"
            " does not mean better than 80% of stocks."
        ),
    )
    valuation = graphene.Field(
        SigmaRailStockSummaryValuation,
        resolver=_part("valuation"),
        description=(
            "The company's market value and what the price pays for. On a filing date, the ratios can already "
            "use that day's filing. The filed quarters and years show it from the next session."
        ),
    )
    growth = graphene.Field(
        SigmaRailStockSummaryGrowth,
        resolver=_part("growth"),
        description=(
            "Sales and earnings growth, as filed by this session, as fractions: 0.05 means 5%. A filing counts"
            " from the session after its filing date."
        ),
    )
    restated = graphene.Field(
        SigmaRailStockSummaryRestated,
        resolver=_part("restated"),
        description=(
            "Profitability and liabilities from the company's latest filings, including any later changes to "
            "what it first reported. Known only when asOfDate is the same as latestLoadedDate. On any earlier "
            "session every figure here is null."
        ),
    )
    ownership = graphene.Field(
        SigmaRailStockSummaryOwnership,
        resolver=_part("ownership"),
        description=(
            "How many institutions held the stock, from the latest quarter that counts by this session. A "
            "quarter counts from 45 days after it ends. One with fewer than 50 institutions, or fewer than "
            "half as many as the quarter before, counts only from 180 days after it ends, so a small company's"
            " figures can be about six months old."
        ),
    )
    quarters = graphene.Field(
        graphene.List(graphene.NonNull(SigmaRailStockSummaryQuarter)),
        resolver=_part("quarters"),
        description=(
            "The latest 8 fiscal quarters filed before this session, oldest first, as filed by then. Empty "
            "when none had been filed. Null when there is no session."
        ),
    )
    years = graphene.Field(
        graphene.List(graphene.NonNull(SigmaRailStockSummaryYear)),
        resolver=_part("years"),
        description=(
            "The latest 6 fiscal years filed before this session, oldest first, as filed by then. Empty when "
            "none had been filed. Null when there is no session."
        ),
    )
    bars = graphene.Field(
        graphene.List(graphene.NonNull(SigmaRailStockSummaryBar)),
        sessions=graphene.Int(
            description=(
                "How many sessions the bars cover, ending at asOfDate: 1 or more. 252 is about one year and "
                "1260 about five. In the API, leave it out for the whole history. The MCP tool always needs a "
                "number. Ask for the fewest you need: a long history can be too large for an AI client to "
                "read."
            )
        ),
        resolver=_part("bars"),
        description=(
            "Daily price bars, oldest first, ending at asOfDate. Prices and volumes are adjusted for splits up"
            " to the last data load, and not for dividends. A session without a complete price has no bar, but"
            " still counts toward the sessions asked for and the averages. So fewer bars than you asked for "
            "doesn't mean the history is complete: read hasEarlierBars. Null when there is no session."
        ),
    )


STOCK_SUMMARY_FIELD = graphene.Field(
    SigmaRailStockSummary,
    tenant_id=graphene.ID(required=True, description="The tenant to read as."),
    ticker=graphene.String(required=True, description="One ticker, such as AAPL."),
    as_of_date=graphene.String(
        description=(
            "The date to read, as YYYY-MM-DD. The answer is for the stock's latest session on or before it. "
            "Leave it out for the stock's own latest session."
        )
    ),
    description=(
        "One stock's facts, filed periods and price bars for one session. A null value is unknown, not zero. A"
        " part that couldn't be loaded is null and has its own error."
    ),
)


def requested_parts(info) -> tuple[list[str], int | None]:
    """The parts this request selects, and how many sessions its ``bars`` cover (``None`` is all).

    Aliases can select ``bars`` more than once. The reader reads one length, so two are refused.
    """
    fields = info.return_type.fields
    selected = collect_sub_fields(info.schema, info.fragments, info.variable_values, info.return_type, info.field_nodes)
    # GraphQL has already checked that nodes under one response name have the same arguments.
    nodes = [same_name[0] for same_name in selected.values()]
    names = {node.name.value for node in nodes}
    lengths = {
        get_argument_values(fields["bars"], node, info.variable_values).get("sessions")
        for node in nodes
        if node.name.value == "bars"
    }
    if len(lengths) > 1:
        raise ValidationError(
            "This request asks for bars twice with different numbers of sessions. "
            "Ask for bars once, for the longer history, or send two requests."
        )
    return [part for part in PARTS if part in names], next(iter(lengths), None)
