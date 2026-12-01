-- ext_price_5m was created on 2026-11-30 without asset_type in its key, so a stock bar and an ETF
-- bar with the same MarketParquet symbol and time replaced one another (75 symbols, 2019 to 2026).
-- Everything in the table can be loaded again, so it is rebuilt: drop it, clear the load log, apply
-- the extension schema again, load the archive again, and load the Alpaca sessions again.
--
--   sigmarail-intraday-schema --mode prod --apply
--   sigmarail-load-intraday marketparquet --mode prod --adjusted-as-of 2026-11-30 --write
--   sigmarail-load-intraday alpaca --mode prod --start-date 2026-11-23 --end-date 2026-11-30 --write
--
-- When this was written the table held the archive rows and the five Alpaca sessions that the
-- 2026-11-30 daily update loaded (2026-11-23 to 2026-11-30). Do not run it once the Alpaca backfill
-- has started: those bars take days to fetch again.
DROP TABLE IF EXISTS ext_price_5m;
TRUNCATE TABLE IF EXISTS ext_price_5m_load_log;
