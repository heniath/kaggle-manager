"""
store.py — Account credential storage.
Reads/writes accounts to accounts.json in the same directory.
"""
import json
import uuid
import threading
from pathlib import Path

STORE_PATH = Path(__file__).parent / "accounts.json"
_lock = threading.RLock()  # Re-entrant: load_accounts() is called from within add/remove while holding lock


def load_accounts() -> list[dict]:
    """Return list of all stored accounts."""
    with _lock:
        if not STORE_PATH.exists():
            return []
        try:
            with open(STORE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return []


def _save(accounts: list[dict]) -> None:
    """Write accounts list to disk (must be called under lock)."""
    with open(STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(accounts, f, indent=2)


def add_account(label: str, username: str, api_key: str) -> dict:
    """Add a new account and return it."""
    account = {
        "id": str(uuid.uuid4()),
        "label": label,
        "username": username,
        "api_key": api_key,
    }
    with _lock:
        accounts = load_accounts()
        accounts.append(account)
        _save(accounts)
    return account


def remove_account(account_id: str) -> None:
    """Remove an account by id."""
    with _lock:
        accounts = [a for a in load_accounts() if a["id"] != account_id]
        _save(accounts)


def get_account(account_id: str) -> dict | None:
    """Return a single account dict or None."""
    return next((a for a in load_accounts() if a["id"] == account_id), None)
