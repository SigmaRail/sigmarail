-- Breadth per universe and S&P 500 membership per company: the rebuild's checks (ADR 0130;
-- #1104, #1106, #467). Step 4 of breadth_universe_1104.sql. Read only: every statement is a
-- SELECT. Each check's comment says what it should show; anything else is a finding for the
-- issue before the rebuild is kept.
--
-- Run with the latest session the populate wrote, for check 8:
--
--   clickhouse-client --multiquery --param_check_date=YYYY-MM-DD < breadth_universe_1104_check.sql
--
-- Checks 2 and 3 repeat the membership view's mapping (21-schema-sp500_membership_periods.sql,
-- from first_daily_list through company) word for word; a test holds them to it.

-- Check 1. Membership totals: periods, periods still open (unknown end), companies. At the
-- dry run of 2026-12-18 these were 1208, 503 and 1169.
SELECT count() AS periods, countIf(member_end_date IS NULL) AS still_members, uniqExact(permaticker) AS companies
FROM sp500_membership_periods FINAL;

-- Check 2. Every mapping the data didn't settle alone (ADR 0130 rule 3, "Membership periods"),
-- one row each, with the step it was made in (1-5, as in the view) and how many stocks rows
-- that step had:
--   unknown           no step mapped the ticker on the date: it opens no period. At the dry
--                     run: VRMK 2026-08-20 and NWSA 2013-06-30.
--   step found none   a step had several candidates that neither the name nor the S&P 500
--                     ticker narrowed to one, so the next step ran (or none did).
--   tie-broken        the step that mapped it had several candidates, narrowed by the list's
--                     name or by the one stocks row whose own ticker is in the S&P 500 source.
--   last step         mapped by step 5: a stocks row whose prices begin after the date.
--   skipped list      a list naming fewer than half the names of the list kept before it; the
--                     count is the names it gives. At the dry run: 2026-08-24 and 2026-08-25.
WITH
    first_daily_list AS (
        SELECT min(date) AS first_date FROM sp500 FINAL WHERE action = 'current'
    ),
    all_list_rows AS (
        SELECT ticker, date AS list_date, any(name) AS name
        FROM sp500 FINAL
        WHERE action = 'current'
           OR (action = 'historical'
               AND (date < (SELECT first_date FROM first_daily_list)
                    OR (SELECT count() FROM sp500 FINAL WHERE action = 'current') = 0))
        GROUP BY ticker, date
    ),
    -- The lists kept, in date order: a list naming fewer than half as many tickers as the
    -- last list kept before it is truncated and skipped.
    list_dates AS (
        SELECT arrayJoin(arrayFold(
                   (acc, x) -> if(x.2 * 2 >= acc.1, (x.2, arrayPushBack(acc.2, x.1)), acc),
                   arraySort(groupArray((list_date, n))),
                   (toUInt64(0), CAST([], 'Array(Date)'))).2) AS list_date
        FROM (SELECT list_date, count() AS n FROM all_list_rows GROUP BY list_date)
    ),
    list_rows AS (
        SELECT ticker, list_date, name FROM all_list_rows
        WHERE list_date IN (SELECT list_date FROM list_dates)
    ),
    -- One flag per ticker and date; an add and a removal on one date read as a removal.
    event_rows AS (
        SELECT ticker, date AS event_date, any(name) AS name,
               toUInt8(countIf(action = 'removed') = 0) AS is_member
        FROM sp500 FINAL
        WHERE action IN ('added', 'removed')
          AND date >= (SELECT min(list_date) FROM list_dates)
        GROUP BY ticker, date
    ),
    -- Every ticker and date to map, with the name the sp500 row gives it.
    named AS (
        SELECT ticker, on_date, any(name) AS name
        FROM (SELECT ticker, list_date AS on_date, name FROM list_rows
              UNION ALL
              SELECT ticker, event_date AS on_date, name FROM event_rows)
        GROUP BY ticker, on_date
    ),
    stock_rows AS (
        SELECT ticker AS stock_ticker, permaticker, name AS stock_name, relatedtickers,
               toDateOrNull(firstpricedate) AS first_price, toDateOrNull(lastpricedate) AS last_price
        FROM admitted_tickers
        WHERE `table` IN ('SEP', 'stocks')
    ),
    sp500_tickers AS (
        SELECT DISTINCT ticker AS stock_ticker, toUInt8(1) AS in_sp500 FROM sp500 FINAL
    ),
    -- Every stocks row each ticker could name on each date, with its step.
    candidates AS (
        SELECT n.ticker AS ticker, n.on_date AS on_date, s.permaticker AS permaticker,
               s.stock_ticker AS stock_ticker, toUInt8(s.stock_name = n.name) AS same_name,
               multiIf(n.on_date < s.first_price, 5,
                       n.on_date <= s.last_price, if(s.own = 1, 1, 2),
                       if(s.own = 1, 3, 4)) AS step
        FROM named AS n
        INNER JOIN (SELECT stock_ticker AS link, stock_ticker, permaticker, stock_name,
                           first_price, last_price, toUInt8(1) AS own
                    FROM stock_rows
                    UNION ALL
                    SELECT related AS link, stock_ticker, permaticker, stock_name,
                           first_price, last_price, toUInt8(0) AS own
                    FROM stock_rows ARRAY JOIN splitByChar(' ', relatedtickers) AS related
                    WHERE related != '' AND related != stock_ticker) AS s ON s.link = n.ticker
    ),
    -- Within a step: the only candidate; else the only one with the sp500 name; else, among
    -- those with it (or all, when none has it), the only one whose own ticker is in sp500.
    step_chosen AS (
        SELECT ticker, on_date, step,
               multiIf(length(all_rows) = 1, all_rows,
                       length(by_name) = 1, by_name,
                       arrayFilter(x -> x.2 = 1, if(length(by_name) > 1, by_name, all_rows))) AS chosen
        FROM (
            SELECT c.ticker AS ticker, c.on_date AS on_date, c.step AS step,
                   groupUniqArray((c.permaticker, ifNull(sp.in_sp500, 0), c.same_name)) AS all_rows,
                   arrayFilter(x -> x.3 = 1, all_rows) AS by_name
            FROM candidates AS c
            LEFT JOIN sp500_tickers AS sp ON sp.stock_ticker = c.stock_ticker
            GROUP BY c.ticker, c.on_date, c.step
        )
    ),
    -- The company of each ticker on each date: the first step that gives exactly one.
    company AS (
        SELECT ticker, on_date, argMin(chosen[1].1, step) AS permaticker
        FROM step_chosen
        WHERE length(chosen) = 1
        GROUP BY ticker, on_date
    ),
    step_counts AS (
        SELECT ticker, on_date, step, uniqExact(permaticker) AS n, countIf(same_name = 1) AS named_n
        FROM candidates
        GROUP BY ticker, on_date, step
    ),
    settled AS (
        SELECT ticker, on_date, min(step) AS step
        FROM step_chosen
        WHERE length(chosen) = 1
        GROUP BY ticker, on_date
    ),
    settled_flag AS (
        SELECT ticker, on_date, step, toUInt8(1) AS hit FROM settled
    ),
    findings AS (
        SELECT 'unknown' AS finding, n.ticker AS ticker, n.on_date AS on_date, toUInt8(0) AS step,
               toUInt64(0) AS candidates, '' AS permaticker
        FROM named AS n
        LEFT JOIN settled_flag AS s ON s.ticker = n.ticker AND s.on_date = n.on_date
        WHERE ifNull(s.hit, 0) = 0
        UNION ALL
        SELECT 'step found none', sc.ticker, sc.on_date, sc.step, c.n, ''
        FROM step_chosen AS sc
        INNER JOIN step_counts AS c ON c.ticker = sc.ticker AND c.on_date = sc.on_date AND c.step = sc.step
        LEFT JOIN settled_flag AS s ON s.ticker = sc.ticker AND s.on_date = sc.on_date
        WHERE length(sc.chosen) != 1 AND (ifNull(s.hit, 0) = 0 OR sc.step < s.step)
        UNION ALL
        SELECT if(s.step = 5, 'last step', if(c.named_n = 1, 'tie-broken by name', 'tie-broken by S&P 500 ticker')),
               s.ticker, s.on_date, s.step, c.n, co.permaticker
        FROM settled AS s
        INNER JOIN step_counts AS c ON c.ticker = s.ticker AND c.on_date = s.on_date AND c.step = s.step
        INNER JOIN company AS co ON co.ticker = s.ticker AND co.on_date = s.on_date
        WHERE s.step = 5 OR c.n > 1
        UNION ALL
        SELECT 'skipped list', '', list_date, toUInt8(0), count(), ''
        FROM all_list_rows
        WHERE list_date NOT IN (SELECT list_date FROM list_dates)
        GROUP BY list_date
    )
SELECT finding, ticker, on_date, step, candidates, permaticker
FROM findings
ORDER BY finding, on_date, ticker, step;

-- Check 3. Members per list kept: the names the list gives and the companies the rebuilt
-- periods count as members on its date. Since 2021-09-30 every list should give 500-505
-- members (502 on 2026-08-20); a ticker that maps to a company whose prices ended the day
-- before (routine, about 240) still counts here.

WITH
    first_daily_list AS (
        SELECT min(date) AS first_date FROM sp500 FINAL WHERE action = 'current'
    ),
    all_list_rows AS (
        SELECT ticker, date AS list_date, any(name) AS name
        FROM sp500 FINAL
        WHERE action = 'current'
           OR (action = 'historical'
               AND (date < (SELECT first_date FROM first_daily_list)
                    OR (SELECT count() FROM sp500 FINAL WHERE action = 'current') = 0))
        GROUP BY ticker, date
    ),
    -- The lists kept, in date order: a list naming fewer than half as many tickers as the
    -- last list kept before it is truncated and skipped.
    list_dates AS (
        SELECT arrayJoin(arrayFold(
                   (acc, x) -> if(x.2 * 2 >= acc.1, (x.2, arrayPushBack(acc.2, x.1)), acc),
                   arraySort(groupArray((list_date, n))),
                   (toUInt64(0), CAST([], 'Array(Date)'))).2) AS list_date
        FROM (SELECT list_date, count() AS n FROM all_list_rows GROUP BY list_date)
    ),
    names AS (
        SELECT list_date, count() AS names FROM all_list_rows
        WHERE list_date IN (SELECT list_date FROM list_dates)
        GROUP BY list_date
    )
SELECT l.list_date AS list_date, l.names AS names,
       countIf(p.member_start_date <= l.list_date
               AND (p.member_end_date IS NULL OR l.list_date <= p.member_end_date)) AS members
FROM names AS l
CROSS JOIN (SELECT member_start_date, member_end_date FROM sp500_membership_periods FINAL) AS p
GROUP BY l.list_date, l.names
ORDER BY l.list_date;

-- Check 4. The broad market's breadth against its snapshot, by session: each session only one
-- side has, and each whose values differ. The share near the 52-week high and low and above
-- the 20-, 50- and 200-day averages should equal the snapshot on every session: none listed
-- as 'differs'. Their 5-session averages change on the first sessions of each 12-month
-- populate chunk only (#467, ADR 0130 rule 3, "Chunk starts"): each 'differs in a 5-session
-- average only' row should show session_of_year 1-4.
WITH
    rebuilt AS (
        SELECT date, toUInt8(1) AS has, pct_near_52w_high, pct_near_52w_low, pct_above_sma20d,
               pct_above_sma50d, pct_above_sma200d, pct_above_sma20d_sma5, pct_above_sma50d_sma5,
               pct_above_sma200d_sma5
        FROM broad_market_breadth FINAL
        WHERE universe = 'broad_market'
    ),
    before AS (
        SELECT date, toUInt8(1) AS has, pct_near_52w_high, pct_near_52w_low, pct_above_sma20d,
               pct_above_sma50d, pct_above_sma200d, pct_above_sma20d_sma5, pct_above_sma50d_sma5,
               pct_above_sma200d_sma5,
               row_number() OVER (PARTITION BY toYear(date) ORDER BY date) AS session_of_year
        FROM broad_market_breadth_before_1104 FINAL
    ),
    compared AS (
        SELECT if(r.has = 1, r.date, b.date) AS date, b.session_of_year AS session_of_year,
               multiIf(b.has = 0, 'only after the rebuild',
                       r.has = 0, 'only in the snapshot',
                       abs(r.pct_near_52w_high - b.pct_near_52w_high) > 1e-9
                           OR abs(r.pct_near_52w_low - b.pct_near_52w_low) > 1e-9
                           OR abs(r.pct_above_sma20d - b.pct_above_sma20d) > 1e-9
                           OR abs(r.pct_above_sma50d - b.pct_above_sma50d) > 1e-9
                           OR abs(r.pct_above_sma200d - b.pct_above_sma200d) > 1e-9, 'differs',
                       abs(r.pct_above_sma20d_sma5 - b.pct_above_sma20d_sma5) > 1e-9
                           OR abs(r.pct_above_sma50d_sma5 - b.pct_above_sma50d_sma5) > 1e-9
                           OR abs(r.pct_above_sma200d_sma5 - b.pct_above_sma200d_sma5) > 1e-9,
                           'differs in a 5-session average only',
                       '') AS finding
        FROM rebuilt AS r
        FULL OUTER JOIN before AS b ON r.date = b.date
    )
SELECT finding, date, session_of_year
FROM compared
WHERE finding != ''
ORDER BY finding, date;

-- Check 5. Each reader against its snapshot, by session: the sessions whose rows differ, every
-- column but the write time and build_id compared. Grounds for a difference (ADR 0130 rule 3):
--   enhanced_bear_market_signals, regime_signals_canonical: the sessions check 4 lists as
--     'differs in a 5-session average only', and only those.
--   broad_market_breadth_weekly: weeks whose S&P 500 members changed with the rebuilt
--     membership (#1106).
--   market_regime_signals: those weeks, and the weeks of check 4's sessions.
--   market_regime_signals_daily, market_context_daily: check 4's sessions, and the sessions of
--     the weeks market_regime_signals lists.
-- A table with no differing session shows no row.
WITH
    differing AS (
        SELECT 'broad_market_breadth_weekly' AS reader, date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM broad_market_breadth_weekly FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM broad_market_breadth_weekly_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
        UNION ALL
        SELECT 'market_regime_signals', date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (last_populated, build_id))) AS h, count() AS n
              FROM market_regime_signals FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (last_populated, build_id))) AS h, count() AS n
              FROM market_regime_signals_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
        UNION ALL
        SELECT 'market_regime_signals_daily', date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM market_regime_signals_daily FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM market_regime_signals_daily_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
        UNION ALL
        SELECT 'enhanced_bear_market_signals', date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM enhanced_bear_market_signals FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM enhanced_bear_market_signals_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
        UNION ALL
        SELECT 'regime_signals_canonical', date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM regime_signals_canonical FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM regime_signals_canonical_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
        UNION ALL
        SELECT 'market_context_daily', date
        FROM (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM market_context_daily FINAL GROUP BY date) AS r
        FULL OUTER JOIN (SELECT date, sum(cityHash64(* EXCEPT (lastupdated, build_id))) AS h, count() AS n
              FROM market_context_daily_before_1104 FINAL GROUP BY date) AS b USING (date)
        WHERE r.h != b.h OR r.n != b.n
    )
SELECT reader, count() AS sessions, min(date) AS first, max(date) AS last, arraySort(groupArray(date)) AS dates
FROM differing
GROUP BY reader
ORDER BY reader;

-- Check 6. Breadth per universe: sessions, first and last session, and over the last year the
-- fewest and most stocks with a move counted (advancers + decliners + unchanged). The S&P 500
-- should count at most about 505 on any session, and both universes should end on the same
-- session.
SELECT universe, count() AS sessions, min(date) AS first, max(date) AS last,
       minIf(advancers + decliners + unchanged, date >= max_date - INTERVAL 1 YEAR) AS fewest_moved,
       maxIf(advancers + decliners + unchanged, date >= max_date - INTERVAL 1 YEAR) AS most_moved
FROM broad_market_breadth FINAL
CROSS JOIN (SELECT max(date) AS max_date FROM broad_market_breadth FINAL) AS m
GROUP BY universe
ORDER BY universe;

-- Check 7. The McClellan series per universe (ADR 0130 rules 1-2): sessions, and how many
-- sessions each series is unknown on. mco_net is unknown on the first 38 sessions with
-- counts; mco and mcsi on the first 38 sessions with a known ratio and on sessions with no
-- movers; the z-scores below 504 sessions. The latest values are for a person to read
-- against a chart of the index; each is the last session's own value, unknown if it is unknown
-- there (argMax over a tuple: argMax alone skips unknown values and would show an older one).
SELECT universe, sessions, last, mco_net_unknown, mco_unknown, mcsi_unknown, mco_z_unknown,
       latest.1 AS latest_mco, latest.2 AS latest_mco_net, latest.3 AS latest_mcsi, latest.4 AS latest_mco_z
FROM (
    SELECT universe, count() AS sessions, max(date) AS last,
           countIf(mco_net IS NULL) AS mco_net_unknown, countIf(mco IS NULL) AS mco_unknown,
           countIf(mcsi IS NULL) AS mcsi_unknown, countIf(mco_z IS NULL) AS mco_z_unknown,
           argMax(tuple(mco, mco_net, mcsi, mco_z), date) AS latest
    FROM breadth_mcclellan_daily FINAL
    GROUP BY universe
)
ORDER BY universe;

-- Check 8. One recent session recomputed from the view and compared with the stored row, per
-- universe: every count and share (within 1e-9) should be equal, unknown where the other is
-- unknown ('equal' = 1 for both universes). The view names the session calc_date.
SELECT v.universe AS universe, v.calc_date AS date,
       toUInt8(v.advancers = s.advancers AND v.decliners = s.decliners AND v.unchanged = s.unchanged
               AND v.net_advances = s.net_advances AND v.up4 = s.up4 AND v.down4 = s.down4
               AND v.new_highs_52w = s.new_highs_52w AND v.new_lows_52w = s.new_lows_52w
               AND (v.up_volume = s.up_volume OR (v.up_volume IS NULL AND s.up_volume IS NULL))
               AND (v.down_volume = s.down_volume OR (v.down_volume IS NULL AND s.down_volume IS NULL))
               AND ifNull(abs(v.pct_near_52w_high - s.pct_near_52w_high) <= 1e-9, v.pct_near_52w_high IS NULL AND s.pct_near_52w_high IS NULL)
               AND ifNull(abs(v.pct_near_52w_low - s.pct_near_52w_low) <= 1e-9, v.pct_near_52w_low IS NULL AND s.pct_near_52w_low IS NULL)
               AND ifNull(abs(v.pct_above_sma20d - s.pct_above_sma20d) <= 1e-9, v.pct_above_sma20d IS NULL AND s.pct_above_sma20d IS NULL)
               AND ifNull(abs(v.pct_above_sma50d - s.pct_above_sma50d) <= 1e-9, v.pct_above_sma50d IS NULL AND s.pct_above_sma50d IS NULL)
               AND ifNull(abs(v.pct_above_sma200d - s.pct_above_sma200d) <= 1e-9, v.pct_above_sma200d IS NULL AND s.pct_above_sma200d IS NULL)
               AND ifNull(abs(v.pct_above_sma20d_sma5 - s.pct_above_sma20d_sma5) <= 1e-9, v.pct_above_sma20d_sma5 IS NULL AND s.pct_above_sma20d_sma5 IS NULL)
               AND ifNull(abs(v.pct_above_sma50d_sma5 - s.pct_above_sma50d_sma5) <= 1e-9, v.pct_above_sma50d_sma5 IS NULL AND s.pct_above_sma50d_sma5 IS NULL)
               AND ifNull(abs(v.pct_above_sma200d_sma5 - s.pct_above_sma200d_sma5) <= 1e-9, v.pct_above_sma200d_sma5 IS NULL AND s.pct_above_sma200d_sma5 IS NULL)) AS equal
FROM xform_broad_market_breadth(chunk_start_date = {check_date:String}, chunk_end_date = {check_date:String}) AS v
INNER JOIN (SELECT * FROM broad_market_breadth FINAL WHERE date = toDate({check_date:String})) AS s
    ON s.universe = v.universe AND s.date = v.calc_date
ORDER BY universe;
