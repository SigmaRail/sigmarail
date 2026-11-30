"""Secure operating-system credential storage used by SigmaRail local installs."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import uuid
from pathlib import Path
from typing import Any


CLICKHOUSE_KEYRING_SERVICE = "sigmarail/clickhouse"
CLICKHOUSE_KEYRING_ACCOUNT = "local"
SHARADAR_KEYRING_SERVICE = "sigmarail/sharadar"
SHARADAR_KEYRING_ACCOUNT = "api_key"
STUDIO_BROKER_KEYRING_SERVICE_PREFIX = "sigmarail-studio/broker/"
STUDIO_BROKER_KEYRING_ACCOUNT = "credentials"
ALPACA_CREDENTIALS_FILE_ENV = "SIGMARAIL_ALPACA_CREDENTIALS_FILE"
_SECURE_BACKENDS = (
    "keyring.backends.macOS",
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.kwallet",
)


class CredentialStoreError(RuntimeError):
    """Raised when a supported secure credential backend is unavailable."""


def _keyring() -> Any:
    try:
        import keyring
    except ImportError as exc:
        raise CredentialStoreError("Install SigmaRail's keyring support to use Keychain") from exc
    try:
        backend = keyring.get_keyring()
    except Exception as exc:
        raise CredentialStoreError("Could not access the operating-system credential store") from exc
    module = backend.__class__.__module__
    if getattr(backend, "priority", 0) <= 0 or not module.startswith(_SECURE_BACKENDS):
        raise CredentialStoreError("No supported secure operating-system credential store is available")
    return keyring


def get_clickhouse_credentials() -> dict[str, str] | None:
    """Return the local ClickHouse username/password from the native OS vault."""
    keyring = _keyring()
    try:
        stored = keyring.get_password(CLICKHOUSE_KEYRING_SERVICE, CLICKHOUSE_KEYRING_ACCOUNT)
    except Exception as exc:
        raise CredentialStoreError("Could not read ClickHouse credentials from the OS vault") from exc
    if not stored:
        return None
    try:
        value = json.loads(stored)
    except json.JSONDecodeError as exc:
        raise CredentialStoreError("Stored ClickHouse credential entry is invalid") from exc
    if not isinstance(value, dict):
        raise CredentialStoreError("Stored ClickHouse credential entry is invalid")
    username = value.get("username")
    password = value.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        raise CredentialStoreError("Stored ClickHouse credential entry is incomplete")
    return {"user": username.strip(), "password": password}


def set_clickhouse_credentials(username: str, password: str) -> None:
    """Store local ClickHouse credentials without writing them to SigmaRail config files."""
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        raise ValueError("ClickHouse username and password must both be non-empty")
    keyring = _keyring()
    try:
        keyring.set_password(
            CLICKHOUSE_KEYRING_SERVICE,
            CLICKHOUSE_KEYRING_ACCOUNT,
            json.dumps({"username": username.strip(), "password": password}, separators=(",", ":")),
        )
    except Exception as exc:
        raise CredentialStoreError("Could not save ClickHouse credentials to the OS vault") from exc


def delete_clickhouse_credentials() -> None:
    """Remove the local ClickHouse credential entry from the native OS vault."""
    keyring = _keyring()
    try:
        keyring.delete_password(CLICKHOUSE_KEYRING_SERVICE, CLICKHOUSE_KEYRING_ACCOUNT)
    except keyring.errors.PasswordDeleteError:
        return
    except Exception as exc:
        raise CredentialStoreError("Could not delete ClickHouse credentials from the OS vault") from exc


def get_sharadar_api_key() -> str | None:
    """Read the Sharadar API key from the local operating-system credential vault."""
    keyring = _keyring()
    try:
        value = keyring.get_password(SHARADAR_KEYRING_SERVICE, SHARADAR_KEYRING_ACCOUNT)
    except Exception as exc:
        raise CredentialStoreError("Could not read Sharadar credentials from the OS vault") from exc
    return value if value and value.strip() else None


def set_sharadar_api_key(api_key: str) -> None:
    """Store the Sharadar API key in the local operating-system credential vault."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("Sharadar API key must be non-empty")
    keyring = _keyring()
    try:
        keyring.set_password(SHARADAR_KEYRING_SERVICE, SHARADAR_KEYRING_ACCOUNT, api_key.strip())
    except Exception as exc:
        raise CredentialStoreError("Could not save Sharadar credentials to the OS vault") from exc


def delete_sharadar_api_key() -> None:
    """Remove the Sharadar API key from the local operating-system credential vault."""
    keyring = _keyring()
    try:
        keyring.delete_password(SHARADAR_KEYRING_SERVICE, SHARADAR_KEYRING_ACCOUNT)
    except keyring.errors.PasswordDeleteError:
        return
    except Exception as exc:
        raise CredentialStoreError("Could not delete Sharadar credentials from the OS vault") from exc


def main() -> None:
    """Manage local Keychain credentials without writing secrets to config files."""
    parser = argparse.ArgumentParser(description="Manage SigmaRail credentials in the OS vault")
    parser.add_argument(
        "action",
        choices=("set-clickhouse", "set-sharadar"),
    )
    args = parser.parse_args()
    try:
        if args.action == "set-clickhouse":
            username = input("ClickHouse username: ").strip()
            password = getpass.getpass("ClickHouse password: ")
            set_clickhouse_credentials(username, password)
        else:
            api_key = getpass.getpass("Sharadar API key: ")
            set_sharadar_api_key(api_key)
    except (CredentialStoreError, ValueError) as exc:
        parser.exit(2, f"Credential operation failed: {exc}\n")
    print("Credential operation completed.")


def get_studio_alpaca_credentials(profile_id: str) -> dict[str, str] | None:
    """Read an Alpaca profile saved by SigmaRail Studio from the OS credential vault.

    Studio keeps profile metadata in its local database and stores the API key pair
    under ``sigmarail-studio/broker/<profile UUID>`` in the native OS vault. This
    reader intentionally accepts only a profile UUID, never credentials in argv or
    a SigmaRail configuration file.
    """
    try:
        normalized_profile_id = str(uuid.UUID(str(profile_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Studio credential profile id must be a UUID") from exc

    keyring = _keyring()
    service = f"{STUDIO_BROKER_KEYRING_SERVICE_PREFIX}{normalized_profile_id}"
    try:
        stored = keyring.get_password(service, STUDIO_BROKER_KEYRING_ACCOUNT)
    except Exception as exc:
        raise CredentialStoreError("Could not read Alpaca credentials from the OS vault") from exc
    if not stored:
        return None
    try:
        value = json.loads(stored)
    except json.JSONDecodeError as exc:
        raise CredentialStoreError("Stored Alpaca credential entry is invalid") from exc
    if not isinstance(value, dict):
        raise CredentialStoreError("Stored Alpaca credential entry is invalid")

    return _alpaca_key_pair(value)


def _alpaca_key_pair(value: dict) -> dict[str, str]:
    # Studio's canonical saved-profile keys, with compatibility for its original
    # generic Alpaca form. Neither form is returned or logged by the CLI.
    api_key = value.get("alpaca-api-key", value.get("api_key"))
    api_secret = value.get("alpaca-api-secret", value.get("api_secret"))
    if not isinstance(api_key, str) or not api_key or not isinstance(api_secret, str) or not api_secret:
        raise CredentialStoreError("Stored Alpaca credentials are incomplete")
    return {"api_key": api_key, "api_secret": api_secret}


def get_studio_alpaca_credentials_json(profile_id: str) -> str:
    """Return a saved Studio Alpaca profile as JSON for a container secret, or ``{}``.

    Used only by ``scripts/data-updater.sh``, which passes the value to Docker
    Compose as a secret file. It is never written to a log or a configuration file.
    """
    credentials = get_studio_alpaca_credentials(profile_id)
    return json.dumps(credentials or {}, separators=(",", ":"))


def get_runtime_alpaca_credentials() -> dict[str, str] | None:
    """Read the Alpaca key pair a container received as a mounted secret file.

    ``SIGMARAIL_ALPACA_CREDENTIALS_FILE`` names the file. A missing variable, an
    empty file or ``{}`` means Alpaca is not configured for this runtime.
    """
    secret_path = os.environ.get(ALPACA_CREDENTIALS_FILE_ENV, "").strip()
    if not secret_path:
        return None
    try:
        text = Path(secret_path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise CredentialStoreError("Could not read the Alpaca credentials secret file") from exc
    if not text:
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CredentialStoreError("Alpaca credentials secret file is invalid") from exc
    if not isinstance(value, dict):
        raise CredentialStoreError("Alpaca credentials secret file is invalid")
    if not value:
        return None
    return _alpaca_key_pair(value)


if __name__ == "__main__":
    main()
