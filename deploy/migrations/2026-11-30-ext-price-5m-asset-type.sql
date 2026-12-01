-- ext_price_5m was created on 2026-11-30 without asset_type in its key, so a stock bar and an ETF
-- bar with the same MarketParquet symbol and time replaced one another (75 symbols, 2019 to 2026).
-- The table then held only archive rows, all reloadable from the files, so it is rebuilt:
-- drop it, clear the load log, apply the extension schema again, and load the archive again.
--
--   sigmarail-intraday-schema --mode prod --apply
--   sigmarail-load-intraday marketparquet --mode prod --adjusted-as-of 2026-11-30 --write
--
-- Do not run this after Alpaca bars have been loaded: they are not in the archive files.
DROP TABLE IF EXISTS ext_price_5m;
TRUNCATE TABLE IF EXISTS ext_price_5m_load_log;
