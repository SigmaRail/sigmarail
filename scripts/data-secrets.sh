# Sourced by scripts/data-updater.sh, scripts/data-dev.sh and scripts/data-rebuild.sh; expects REPO_ROOT.
# The settings Docker Compose needs for the data containers, and the Keychain reads that hand
# them their secrets. Compose grants the secrets only as files under /run/secrets.
case "$REPO_ROOT" in
  */.worktrees/*) WORKSPACE_ROOT="${REPO_ROOT%%/.worktrees/*}" ;;
  *) WORKSPACE_ROOT="$(cd "$REPO_ROOT/.." && pwd)" ;;
esac
PYTHON_BIN="${SIGMARAIL_CREDENTIALS_PYTHON:-$REPO_ROOT/.venv/bin/python}"
# Optional five-minute bar inputs: the MarketParquet archive folder and the saved Alpaca profile.
ALPACA_PROFILE_FILE="${SIGMARAIL_ALPACA_PROFILE_FILE:-$HOME/Library/Application Support/sigmarail/alpaca-profile-id}"
EMPTY_JSON='{}'
export SIGMARAIL_MARKETPARQUET_DIR="${SIGMARAIL_MARKETPARQUET_DIR:-$WORKSPACE_ROOT/data/marketparquet}"
export SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS="${SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS:-$EMPTY_JSON}"
export SIGMARAIL_WORKSPACE_ROOT="$WORKSPACE_ROOT"

load_keychain_secrets() {
  local PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
  export PYTHONPATH
  local clickhouse_json
  clickhouse_json="$("$PYTHON_BIN" -c 'import json; from sigmarail.credentials import get_clickhouse_credentials; value=get_clickhouse_credentials(); print(json.dumps(value or {}))')"
  export SIGMARAIL_DATA_UPDATER_DATABASE_USER="$("$PYTHON_BIN" -c 'import json,sys; value=json.load(sys.stdin); print(value.get("user", ""))' <<<"$clickhouse_json")"
  export SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD="$("$PYTHON_BIN" -c 'import json,sys; value=json.load(sys.stdin); print(value.get("password", ""))' <<<"$clickhouse_json")"
  export SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY="$("$PYTHON_BIN" -c 'from sigmarail.credentials import get_sharadar_api_key; print(get_sharadar_api_key() or "")')"
  unset clickhouse_json

  if [[ -z "$SIGMARAIL_DATA_UPDATER_DATABASE_USER" || -z "$SIGMARAIL_DATA_UPDATER_CLICKHOUSE_PASSWORD" ]]; then
    echo "ClickHouse credentials are missing from the SigmaRail Keychain entry." >&2
    echo "Store them with: $PYTHON_BIN -m sigmarail.credentials set-clickhouse" >&2
    exit 2
  fi
  if [[ -z "$SIGMARAIL_DATA_UPDATER_SHARADAR_API_KEY" ]]; then
    echo "Sharadar API key is missing from the SigmaRail Keychain." >&2
    echo "Store it with: $PYTHON_BIN -m sigmarail.credentials set-sharadar" >&2
    exit 2
  fi

  local alpaca_profile="${SIGMARAIL_ALPACA_PROFILE_ID:-}"
  if [[ -z "$alpaca_profile" && -f "$ALPACA_PROFILE_FILE" ]]; then
    alpaca_profile="$(tr -d '[:space:]' < "$ALPACA_PROFILE_FILE")"
  fi
  if [[ -n "$alpaca_profile" ]]; then
    SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS="$("$PYTHON_BIN" -c 'import sys; from sigmarail.credentials import get_studio_alpaca_credentials_json; print(get_studio_alpaca_credentials_json(sys.argv[1]))' "$alpaca_profile")"
    export SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS
    if [[ "$SIGMARAIL_DATA_UPDATER_ALPACA_CREDENTIALS" == "$EMPTY_JSON" ]]; then
      echo "No Alpaca credentials are saved for the configured Studio profile; five-minute updates will be skipped." >&2
    fi
  fi
}
