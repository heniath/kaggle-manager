"""
poller.py — Background polling service.
Polls each Kaggle account on configurable intervals and broadcasts
structured updates to all connected SSE clients via a callback.

Polling intervals:
  SESSION_INTERVAL  — how often to re-fetch kernel list + statuses  (default 30 s)
  QUOTA_INTERVAL    — how often to re-scrape quota (default 60 s)
"""
import logging
import threading
import time
from typing import Callable

from kaggle_client import list_kernels, get_kernel_statuses_batch, get_quota
import store

logger = logging.getLogger(__name__)

SESSION_INTERVAL = 30   # seconds
QUOTA_INTERVAL   = 60   # seconds
MAX_KERNELS      = 12   # max kernels to check status for


class AccountPoller:
    """
    Manages a single background thread that polls all stored accounts.
    Supports manual immediate-poll triggers via poll_all_now() / poll_account_now().
    """

    def __init__(self, broadcast_fn: Callable[[dict], None]):
        self._broadcast = broadcast_fn
        self._stop = threading.Event()
        self._trigger = threading.Event()  # set to wake up the loop early
        self._thread: threading.Thread | None = None
        self._quota_last: dict[str, float] = {}   # account_id → timestamp

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="KagglePoller")
        self._thread.start()
        logger.info("AccountPoller started")

    def stop(self) -> None:
        self._stop.set()
        self._trigger.set()

    def poll_all_now(self) -> None:
        """Wake the poll loop immediately (e.g. after /api/refresh)."""
        self._trigger.set()

    def poll_account_now(self, account: dict) -> None:
        """Poll a single account immediately in a fire-and-forget thread."""
        threading.Thread(
            target=self._poll_one,
            args=(account, True),
            daemon=True,
        ).start()

    # ------------------------------------------------------------------
    # Internal loop
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            accounts = store.load_accounts()
            now = time.time()
            for account in accounts:
                if self._stop.is_set():
                    break
                force_quota = (
                    now - self._quota_last.get(account["id"], 0) >= QUOTA_INTERVAL
                )
                self._poll_one(account, force_quota=force_quota)
                if force_quota:
                    self._quota_last[account["id"]] = now

            # Wait for either the trigger or the next session interval
            self._trigger.wait(timeout=SESSION_INTERVAL)
            self._trigger.clear()

    def _poll_one(self, account: dict, force_quota: bool = False) -> None:
        account_id = account["id"]
        username   = account["username"]
        api_key    = account["api_key"]
        label      = account["label"]

        try:
            # ── Kernel list ────────────────────────────────────────────
            kernels, list_err = list_kernels(username, api_key, page_size=MAX_KERNELS)

            # ── Kernel statuses (batch, limited concurrency) ───────────
            refs = [k["ref"] for k in kernels if k.get("ref")]
            statuses = {}
            if refs:
                statuses = get_kernel_statuses_batch(username, api_key, refs)

            # ── Merge status into each kernel ──────────────────────────
            sessions = []
            for k in kernels:
                ref = k.get("ref", "")
                st  = statuses.get(ref, {"status": "unknown", "failure_message": None})
                sessions.append({**k, **st})

            # Sort: running first, then by last_run_time descending
            STATUS_ORDER = {"running": 0, "complete": 1, "error": 2, "unknown": 3}
            sessions.sort(key=lambda s: (
                STATUS_ORDER.get(s.get("status", "unknown"), 9),
                s.get("last_run_time", ""),
            ), reverse=True)
            # Fix: primary sort should be ascending by status, secondary desc by time
            sessions.sort(key=lambda s: STATUS_ORDER.get(s.get("status", "unknown"), 9))

            event: dict = {
                "type": "account_update",
                "account_id": account_id,
                "label": label,
                "username": username,
                "sessions": sessions,
                "session_error": list_err,
                "timestamp": time.time(),
            }

            # ── Quota (conditional) ────────────────────────────────────
            if force_quota:
                quota_data, quota_err = get_quota(username, api_key)
                event["quota"]       = quota_data
                event["quota_error"] = quota_err

            self._broadcast(event)

        except Exception as exc:
            logger.exception("Unhandled error polling account '%s': %s", label, exc)
            self._broadcast({
                "type": "account_error",
                "account_id": account_id,
                "label": label,
                "username": username,
                "error": str(exc),
                "timestamp": time.time(),
            })
