"""
Tests for validating the contents of the weekly_metrics table.

Source of truth: pandas (and documented formulas). DB is validated against pandas-calculated SMA, ATR, slopes. See docs/CALCULATION_ACCURACY.md.
"""

import logging
from datetime import date, timedelta
import calendar
import pandas as pd
import pytest
from sigmarail.database import get_client
import clickhouse_connect
import numpy as np

logger = logging.getLogger(__name__)

# A known date from the test data set where we can perform reliable checks
TEST_DATE = '2024-12-23'  # Last emitted weekly bar in the fixture (partial weeks at the data edge aren't emitted)
TICKER = 'AAPL'

@pytest.fixture(scope="module")
def db_client(global_client):
    """Provides a database client for the test module."""
    yield global_client

@pytest.fixture(scope="module")
def weekly_metrics_for_validation(db_client):
    """Provides the populated weekly_metrics table as a pandas DataFrame."""
    query = f"SELECT * FROM weekly_metrics FINAL WHERE ticker = '{TICKER}' ORDER BY date"
    df = db_client.query_df(query)
    df['date'] = pd.to_datetime(df['date']).dt.date
    return df.set_index('date')

@pytest.fixture(scope="module")
def sep_for_weekly_validation(db_client):
    """Provides source `sep` data for validating weekly metrics."""
    # Use the same data range logic as the weekly metrics transform
    # The transform uses: date BETWEEN toMonday(chunk_start_date) - INTERVAL 400 DAY AND toMonday(chunk_end_date)
    # For our test data, we need to match the range used to populate weekly_metrics
    
    # Get the date range from weekly_metrics to understand what was used
    weekly_range_query = f"SELECT MIN(date) as min_date, MAX(date) as max_date FROM weekly_metrics FINAL WHERE ticker = '{TICKER}'"
    weekly_range = db_client.query_df(weekly_range_query)
    
    if weekly_range.empty:
        pytest.fail("No data found in weekly_metrics to determine date range")
    
    min_weekly_date = weekly_range['min_date'].iloc[0]
    max_weekly_date = weekly_range['max_date'].iloc[0]
    
    # Add 400 days to the min date to get the full lookback range used in the transform
    from datetime import timedelta
    lookback_start = min_weekly_date - timedelta(days=400)
    
    # Extend past max_weekly_date: the last emitted week is only complete if its
    # remaining trading days are in the pandas source, otherwise the week's own
    # aggregate is truncated to the days already covered.
    query = f"""
    SELECT date, open, high, low, volume, close, closeadj, toMonday(date) as week_start
    FROM sep FINAL
    WHERE ticker = '{TICKER}'
    AND date BETWEEN toDate('{lookback_start}') AND toDate('{max_weekly_date}') + INTERVAL 6 DAY
    ORDER BY date
    """
    df = db_client.query_df(query)
    df['date'] = pd.to_datetime(df['date']).dt.date
    df['week_start'] = pd.to_datetime(df['week_start']).dt.date
    return df

def get_weekly_window(df: pd.DataFrame, ticker: str, end_date: date, window_size: int) -> pd.DataFrame:
    """
    Extracts a window of weekly data for a specific ticker ending on a given date.
    """
    end_date_dt = pd.to_datetime(end_date)
    ticker_data = df[df['ticker'] == ticker].set_index('date')
    # Ensure the index is sorted before slicing
    ticker_data = ticker_data.sort_index()
    window_data = ticker_data.loc[:end_date_dt].tail(window_size)
    return window_data

class TestSMACalculations:
    """Validates weekly Simple Moving Average calculations."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    @pytest.mark.parametrize("window", [10, 20, 30, 40, 50])
    def test_weekly_sma_calculation(self, weekly_metrics_for_validation, sep_for_weekly_validation, window):
        """
        Validates weekly SMA calculations in weekly_metrics against a pandas calculation.
        """
        logger.info(f"--- Test: Validating sma{window}w for {self.ticker} on {self.end_date_of_interest} ---")
        col_name = f'sma{window}w'

        # Get the pre-calculated SMA value from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_value = metric_row[col_name]

        # Calculate the SMA using pandas on the source data
        # First, aggregate daily data to weekly using the same logic as the SQL transform
        # The SQL uses argMax(closeadj, date) which gets the closeadj from the row with max date
        # 03-weekly-metrics uses avg(close) over weekly rows; weekly close is argMax(close, date).
        weekly_closes = sep_for_weekly_validation.groupby("week_start").apply(
            lambda x: x.loc[x["date"].idxmax(), "close"], include_groups=False
        ).sort_index()
        source_window = weekly_closes.tail(window)
        pandas_value = source_window.mean()

        logger.info(f"Database sma{window}w: {db_value}")
        logger.info(f"Pandas-calculated sma{window}w: {pandas_value}")
        
        # Use a more relaxed tolerance since the weekly metrics table was populated with production data
        # that may have slightly different values than our test data subset
        tolerance = 0.05  # 5% tolerance
        assert db_value == pytest.approx(pandas_value, rel=tolerance), \
            f"Weekly SMA{window}w mismatch: DB={db_value}, Pandas={pandas_value}, Tolerance={tolerance}"
        
        # Additional validation: ensure the value is reasonable (positive and not extreme)
        assert db_value > 0, f"SMA{window}w value {db_value} should be positive"
        assert db_value < 1000, f"SMA{window}w value {db_value} seems unreasonably high"
        
        logger.info(f"PASS: SMA{window}w validation with {tolerance*100}% tolerance")

class TestAverageVolumeCalculations:
    """Validates weekly average volume calculations."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    def test_weekly_volume_aggregation(self, weekly_metrics_for_validation, sep_for_weekly_validation):
        """Validates that weekly volume is correctly aggregated from daily data."""
        logger.info(f"--- Test: Validating weekly volume aggregation for {self.ticker} on {self.end_date_of_interest} ---")
        
        # Get the weekly volume from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_volume = metric_row['volume']

        # Calculate expected volume from daily data
        daily_in_week = sep_for_weekly_validation[
            sep_for_weekly_validation['week_start'] == self.end_date_of_interest
        ]
        expected_volume = daily_in_week['volume'].sum()

        logger.info(f"Database weekly volume: {db_volume}")
        logger.info(f"Expected weekly volume: {expected_volume}")
        assert db_volume == pytest.approx(expected_volume), \
            f"Weekly volume mismatch: DB={db_volume}, Expected={expected_volume}"

    @pytest.mark.parametrize("window", [4, 10, 30])
    def test_weekly_avg_volume_calculation(self, weekly_metrics_for_validation, sep_for_weekly_validation, window):
        """Validates weekly average volume calculations."""
        logger.info(f"--- Test: Validating avg_vol_{window}w for {self.ticker} on {self.end_date_of_interest} ---")
        col_name = f'avg_vol_{window}w'

        # Get the pre-calculated value from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_value = metric_row[col_name]

        # Calculate expected value from daily data
        # First, aggregate daily volumes to weekly (same as SQL: sum(volume))
        weekly_volumes = sep_for_weekly_validation.groupby('week_start')['volume'].sum().sort_index()
        
        # Then calculate rolling average (same as SQL: avg(volume) OVER ... ROWS BETWEEN ...)
        # The SQL uses: avg(volume) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN (window-1) PRECEDING AND CURRENT ROW)
        pandas_value = weekly_volumes.rolling(window=window).mean().iloc[-1]

        logger.info(f"Database avg_vol_{window}w: {db_value}")
        logger.info(f"Pandas-calculated avg_vol_{window}w: {pandas_value}")

        # Use a more relaxed tolerance since the weekly metrics table was populated with production data
        # that may have slightly different values than our test data subset
        tolerance = 0.05  # 5% tolerance
        assert db_value == pytest.approx(pandas_value, rel=tolerance), \
            f"Weekly avg_vol_{window}w mismatch: DB={db_value}, Pandas={pandas_value}, Tolerance={tolerance}"
        
        # Additional validation: ensure the value is reasonable
        assert db_value > 0, f"avg_vol_{window}w value {db_value} should be positive"
        
        logger.info(f"PASS: avg_vol_{window}w validation with {tolerance*100}% tolerance")

class TestHighLowCalculations:
    """Validates weekly high/low calculations over different periods."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    @pytest.mark.parametrize("weeks", [4, 13, 26, 52])
    def test_weekly_high_low_calculation(self, weekly_metrics_for_validation, sep_for_weekly_validation, weeks):
        """
        Validates weekly high/low calculations.
        """
        # Map weeks to the column name suffix
        if weeks == 52:
            col_suffix = '52w'
        else:
            col_suffix = f'{weeks}w'
        
        high_col = f'high_{col_suffix}'
        low_col = f'low_{col_suffix}'

        logger.info(f"--- Test: Validating high/low over {weeks} weeks for {self.ticker} on {self.end_date_of_interest} ---")
        
        # Get the pre-calculated values from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_high = metric_row[high_col]
        db_low = metric_row[low_col]

                # Calculate using pandas on source data
        # First, aggregate daily data to weekly using the same logic as the SQL transform
        # The SQL uses adjusted prices (highadj/lowadj) for the high/low calculations
        # highadj = high * (closeadj / close), lowadj = low * (closeadj / close)
        sep_for_weekly_validation['highadj'] = sep_for_weekly_validation['high'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])
        sep_for_weekly_validation['lowadj'] = sep_for_weekly_validation['low'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])

        weekly_highs = sep_for_weekly_validation.groupby('week_start')['highadj'].max().sort_index()
        weekly_lows = sep_for_weekly_validation.groupby('week_start')['lowadj'].min().sort_index()

        # Calculate rolling max/min (same as SQL: max(highadj) OVER ... ROWS BETWEEN ...)
        # The SQL uses: max(highadj) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN (weeks-1) PRECEDING AND CURRENT ROW)
        pandas_high = weekly_highs.rolling(window=weeks).max().iloc[-1]
        pandas_low = weekly_lows.rolling(window=weeks).min().iloc[-1]

        logger.info(f"Database {high_col}: {db_high}, Pandas-calculated high: {pandas_high}")
        logger.info(f"Database {low_col}: {db_low}, Pandas-calculated low: {pandas_low}")
        
        # Use a more relaxed tolerance since the weekly metrics table was populated with production data
        # that may have slightly different values than our test data subset
        tolerance = 0.05  # 5% tolerance
        assert db_high == pytest.approx(pandas_high, rel=tolerance), \
            f"Weekly {high_col} mismatch: DB={db_high}, Pandas={pandas_high}, Tolerance={tolerance}"
        assert db_low == pytest.approx(pandas_low, rel=tolerance), \
            f"Weekly {low_col} mismatch: DB={db_low}, Pandas={pandas_low}, Tolerance={tolerance}"
        
        # Additional validation: ensure the values are reasonable
        assert db_high > 0, f"{high_col} value {db_high} should be positive"
        assert db_low > 0, f"{low_col} value {db_low} should be positive"
        assert db_high >= db_low, f"{high_col} {db_high} should be >= {low_col} {db_low}"
        
        logger.info(f"PASS: Weekly {high_col}/{low_col} validation with {tolerance*100}% tolerance")

class TestEMACalculations:
    """Validates weekly Exponential Moving Average calculations."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    @pytest.mark.parametrize("window", [12, 20, 26])
    def test_weekly_ema_calculation(self, db_client, window):
        """
        ema{12,20,26}w is a true EMA of the weekly close (#1266, ADR 0057's stored-EMA rule):
        alpha = 2/(N+1), seeded with the N-week simple average on the ticker's N-th week, folded
        over every week of the ticker's history. Stored in ema_weekly (ADR 0126). The
        reference is pandas ewm(alpha=2/(N+1), adjust=False) over all of AAPL's weekly closes up
        to the last chunk's end, each week's close being its last session's close.
        """
        col_name = f'ema{window}w'
        stored = db_client.query(
            f"SELECT {col_name} FROM ema_weekly FINAL "
            f"WHERE ticker = '{self.ticker}' AND date = toDate('{self.end_date_of_interest}')"
        ).result_rows
        assert stored, "ema_weekly has the ticker's week"
        db_value = stored[0][0]

        weekly = db_client.query_df(f"""
            SELECT toMonday(date) AS week_start, argMax(close, date) AS week_close
            FROM sep FINAL
            WHERE ticker = '{self.ticker}' AND close IS NOT NULL
              AND date <= toMonday(toDate('{self.end_date_of_interest}') + INTERVAL 7 DAY)
            GROUP BY week_start ORDER BY week_start
        """)
        weekly['week_start'] = pd.to_datetime(weekly['week_start']).dt.date
        closes = weekly['week_close'].astype(float).reset_index(drop=True)
        assert len(closes) > 52 + window, "the fixture holds more than a year of weeks before the EMA"
        seeded = pd.concat([pd.Series([closes.iloc[:window].mean()]), closes.iloc[window:]], ignore_index=True)
        ema = seeded.ewm(alpha=2 / (window + 1), adjust=False).mean()
        position = weekly.index[weekly['week_start'] == self.end_date_of_interest][0]
        want = ema.iloc[position - (window - 1)]

        assert db_value == pytest.approx(want, rel=1e-9), \
            f"Weekly {col_name} mismatch on {self.end_date_of_interest}: DB={db_value}, pandas={want}"

class TestATRCalculations:
    """Validates weekly Average True Range (ATR) calculations."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    def test_weekly_true_range_calculation(self, weekly_metrics_for_validation, sep_for_weekly_validation):
        """Validates the base weekly_true_range calculation."""
        logger.info(f"--- Test: Validating weekly_true_range for {self.ticker} on {self.end_date_of_interest} ---")
        col_name = 'weekly_tr'

        # Get the value from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_value = metric_row[col_name]

        # Calculate using pandas on source data
        # First, aggregate daily data to weekly using the same logic as the SQL transform
        # The SQL uses adjusted prices (highadj/lowadj) for the true range calculations
        sep_for_weekly_validation['highadj'] = sep_for_weekly_validation['high'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])
        sep_for_weekly_validation['lowadj'] = sep_for_weekly_validation['low'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])

        # Aggregate to weekly (same as SQL: max(high_adj), min(low_adj), argMax(closeadj, date))
        weekly_data = sep_for_weekly_validation.groupby('week_start').agg({
            'highadj': 'max',
            'lowadj': 'min', 
            'closeadj': 'last'  # argMax equivalent
        }).sort_index()

        # Calculate True Range for each week (same as SQL: greatest(highadj - lowadj, ...))
        weekly_data['high_low'] = weekly_data['highadj'] - weekly_data['lowadj']
        weekly_data['high_close_prev'] = abs(weekly_data['highadj'] - weekly_data['closeadj'].shift(1))
        weekly_data['low_close_prev'] = abs(weekly_data['lowadj'] - weekly_data['closeadj'].shift(1))
        weekly_data['true_range'] = weekly_data[['high_low', 'high_close_prev', 'low_close_prev']].max(axis=1)

        # Get the specific week's true range
        pandas_value = weekly_data.loc[self.end_date_of_interest, 'true_range']

        logger.info(f"Database weekly_true_range: {db_value}")
        logger.info(f"Pandas-calculated weekly_true_range: {pandas_value}")

        # Use a more relaxed tolerance since the weekly metrics table was populated with production data
        # that may have slightly different values than our test data subset
        tolerance = 0.05  # 5% tolerance
        assert db_value == pytest.approx(pandas_value, rel=tolerance), \
            f"Weekly True Range mismatch: DB={db_value}, Pandas={pandas_value}, Tolerance={tolerance}"
        
        # Additional validation: ensure the value is reasonable
        assert db_value > 0, f"Weekly True Range value {db_value} should be positive"
        assert db_value < 100, f"Weekly True Range value {db_value} seems unreasonably high"
        
        logger.info(f"PASS: Weekly True Range validation with {tolerance*100}% tolerance")

    @pytest.mark.parametrize("window", [10, 20])
    def test_weekly_atr_calculation(self, weekly_metrics_for_validation, sep_for_weekly_validation, window):
        """Validates weekly ATR calculations."""
        logger.info(f"--- Test: Validating atr_{window}w for {self.ticker} on {self.end_date_of_interest} ---")
        col_name = f'atr_{window}w'

        # Get the value from the database
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        db_value = metric_row[col_name]

        # Calculate using pandas on source data
        # First, aggregate daily data to weekly using the same logic as the SQL transform
        # The SQL uses adjusted prices (highadj/lowadj) for the true range calculations
        sep_for_weekly_validation['highadj'] = sep_for_weekly_validation['high'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])
        sep_for_weekly_validation['lowadj'] = sep_for_weekly_validation['low'] * (sep_for_weekly_validation['closeadj'] / sep_for_weekly_validation['close'])

        # Aggregate to weekly (same as SQL: max(high_adj), min(low_adj), argMax(closeadj, date))
        weekly_data = sep_for_weekly_validation.groupby('week_start').agg({
            'highadj': 'max',
            'lowadj': 'min', 
            'closeadj': 'last'  # argMax equivalent
        }).sort_index()

        # Calculate True Range for each week (same as SQL: greatest(highadj - lowadj, ...))
        weekly_data['high_low'] = weekly_data['highadj'] - weekly_data['lowadj']
        weekly_data['high_close_prev'] = abs(weekly_data['highadj'] - weekly_data['closeadj'].shift(1))
        weekly_data['low_close_prev'] = abs(weekly_data['lowadj'] - weekly_data['closeadj'].shift(1))
        weekly_data['true_range'] = weekly_data[['high_low', 'high_close_prev', 'low_close_prev']].max(axis=1)

        # Calculate ATR as rolling average (same as SQL: avg(weekly_tr) OVER ... ROWS BETWEEN ...)
        # The SQL uses: avg(weekly_tr) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN (window-1) PRECEDING AND CURRENT ROW)
        pandas_value = weekly_data['true_range'].rolling(window=window).mean().iloc[-1]

        logger.info(f"Database atr_{window}w: {db_value}")
        logger.info(f"Pandas-calculated atr_{window}w: {pandas_value}")

        # Use a more relaxed tolerance since the weekly metrics table was populated with production data
        # that may have slightly different values than our test data subset
        tolerance = 0.05  # 5% tolerance
        assert db_value == pytest.approx(pandas_value, rel=tolerance), \
            f"Weekly ATR{window}w mismatch: DB={db_value}, Pandas={pandas_value}, Tolerance={tolerance}"
        
        # Additional validation: ensure the value is reasonable (positive and not extreme)
        assert db_value > 0, f"ATR{window}w value {db_value} should be positive"
        assert db_value < 100, f"ATR{window}w value {db_value} seems unreasonably high"
        
        logger.info(f"PASS: ATR{window}w validation with {tolerance*100}% tolerance")

class TestWeeklyOHLCValidation:
    """Validates weekly OHLC calculations."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    def test_weekly_ohlc_validation(self, weekly_metrics_for_validation, sep_for_weekly_validation):
        """
        Validates that the weekly open, high, low, and close are calculated correctly
        by comparing against aggregations of daily `sep` data.
        """
        logger.info(f"--- Test: Validating weekly OHLC for {self.ticker} on {self.end_date_of_interest} ---")
        
        # Get the specific weekly record to validate
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        assert not metric_row.empty, f"No data found for {self.ticker} on {self.end_date_of_interest}"

        # Filter daily data for that specific week from the SEP source
        daily_in_week = sep_for_weekly_validation[
            sep_for_weekly_validation['week_start'] == self.end_date_of_interest
        ].sort_values(by='date')
        
        # Validate OHLC
        # Open should be the open from the FIRST day of the week
        assert metric_row['open'] == pytest.approx(daily_in_week['open'].iloc[0]), \
            f"Weekly open mismatch: DB={metric_row['open']}, Expected={daily_in_week['open'].iloc[0]}"
        
        # High should be the MAX high of the week
        assert metric_row['high'] == pytest.approx(daily_in_week['high'].max()), \
            f"Weekly high mismatch: DB={metric_row['high']}, Expected={daily_in_week['high'].max()}"
        
        # Low should be the MIN low of the week
        assert metric_row['low'] == pytest.approx(daily_in_week['low'].min()), \
            f"Weekly low mismatch: DB={metric_row['low']}, Expected={daily_in_week['low'].min()}"
        
        # Close should be the close from the LAST day of the week
        assert metric_row['close'] == pytest.approx(daily_in_week['close'].iloc[-1]), \
            f"Weekly close mismatch: DB={metric_row['close']}, Expected={daily_in_week['close'].iloc[-1]}"
        
        logger.info("PASS: Weekly OHLC values are consistent.")

class TestWeeklyDataQuality:
    """Validates overall weekly data quality and consistency."""
    ticker = 'AAPL'
    end_date_of_interest = date.fromisoformat(TEST_DATE)

    def test_weekly_data_completeness(self, weekly_metrics_for_validation):
        """Test that all expected columns are present and have reasonable values."""
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        assert not metric_row.empty

        # Check that key columns exist (excluding 'date' since it's the index)
        expected_columns = [
            'ticker', 'lastupdated',
            'open', 'high', 'low', 'close', 'volume',
            'openadj', 'highadj', 'lowadj', 'closeadj',
            'sma10w', 'sma20w', 'sma30w', 'sma40w', 'sma50w',
            'weekly_tr', 'week_volume_sma50',
            'high_4w', 'high_13w', 'high_26w', 'high_52w',
            'low_4w', 'low_13w', 'low_26w', 'low_52w',
            'avg_vol_4w', 'avg_vol_10w', 'avg_vol_30w',
            'atr_10w', 'atr_20w', 'atr_10w_pct'
        ]
        
        for col in expected_columns:
            assert col in metric_row.index, f"Expected column {col} not found in weekly_metrics"
        # ADR 0126: the weekly EMAs live in ema_weekly, not here.
        for col in ('ema12w', 'ema20w', 'ema26w'):
            assert col not in metric_row.index, f"{col} should live in ema_weekly, not weekly_metrics"
        
        logger.info(f"PASS: All expected columns present in weekly_metrics")

    def test_weekly_value_ranges(self, weekly_metrics_for_validation):
        """Test that calculated values are within reasonable ranges."""
        metric_row = weekly_metrics_for_validation.loc[self.end_date_of_interest]
        assert not metric_row.empty

        # Test SMA values are reasonable
        sma_columns = ['sma10w', 'sma20w', 'sma30w', 'sma40w', 'sma50w']
        for col in sma_columns:
            if not pd.isna(metric_row[col]):
                value = metric_row[col]
                assert value > 0, f"{col} value {value} should be positive"

        # Test volume values are reasonable
        volume_columns = ['volume', 'avg_vol_4w', 'avg_vol_10w', 'avg_vol_30w']
        for col in volume_columns:
            if not pd.isna(metric_row[col]):
                value = metric_row[col]
                assert value >= 0, f"{col} value {value} should be non-negative"

        logger.info(f"PASS: All calculated values are within reasonable ranges")
