# LEAN's symbol and market hours files

Both files are unchanged copies from [QuantConnect/Lean](https://github.com/QuantConnect/Lean), under its [Apache 2.0 licence](https://github.com/QuantConnect/Lean/blob/master/LICENSE). They were downloaded from its `master` branch on 2026-12-24.

| File | Copied from | SHA-256 |
|---|---|---|
| `symbol-properties/symbol-properties-database.csv` | `Data/symbol-properties/` | `44dc6576f3e888fed52187a10484af2dafe630d0f11f50f01ea6aa40861a8c9e` |
| `market-hours/market-hours-database.json` | `Data/market-hours/` | `4a3ae2ce060a3e80baa29adc6675266732b522438ae185ae0a925073aba56ad1` |

The backtest worker's image holds both files. Starting the worker puts them in the LEAN workspace, replacing whatever is there, and switches off the LEAN CLI's own download of them.

## Refresh them

Refresh them by hand when LEAN's copy has a change you need, such as a new US market holiday.

1. Download both files from `Data/` in QuantConnect/Lean and replace the ones here.
2. Run `shasum -a 256` on each. Put the new checksums and the download date above, and the checksums in `tests/test_backtest_worker_lean_files.py`.
3. Rebuild and restart the backtest worker.
