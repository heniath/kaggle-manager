"""
kaggle_client.py — Thread-safe Kaggle API wrapper.

Uses the kaggle Python package with per-account KAGGLE_CONFIG_DIR isolation
to list kernels and check kernel status. Each account's credentials are written
to a temp directory so concurrent calls don't interfere via env vars.
"""
import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

logger = logging.getLogger(__name__)

QUOTA_URL = "https://api.kaggle.com/v1/kernels/quota"
TIMEOUT   = 20

# Cache of temp dirs per (username, api_key) to avoid recreating on every call
_tmpdir_cache: dict[str, str] = {}
_tmpdir_lock = threading.Lock()


def _get_config_dir(username: str, api_key: str) -> str:
    """Return (and cache) a temp directory containing kaggle.json for this account."""
    key = f"{username}:{api_key}"
    with _tmpdir_lock:
        if key not in _tmpdir_cache:
            d = tempfile.mkdtemp(prefix=f"kaggle_{username}_")
            creds = {"username": username, "key": api_key}
            Path(d, "kaggle.json").write_text(json.dumps(creds), encoding="utf-8")
            _tmpdir_cache[key] = d
    return _tmpdir_cache[key]


def _get_api(username: str, api_key: str):
    """Return an authenticated KaggleApi instance for the given credentials."""
    from kaggle.api.kaggle_api_extended import KaggleApi

    cfg_dir = _get_config_dir(username, api_key)
    # Temporarily set env var for this call (protected by caller's logic)
    old = os.environ.get("KAGGLE_CONFIG_DIR")
    os.environ["KAGGLE_CONFIG_DIR"] = cfg_dir
    try:
        api = KaggleApi()
        api.authenticate()
    finally:
        if old is None:
            os.environ.pop("KAGGLE_CONFIG_DIR", None)
        else:
            os.environ["KAGGLE_CONFIG_DIR"] = old
    return api


# Per-account lock so concurrent calls for the same account don't race on KAGGLE_CONFIG_DIR
_account_locks: dict[str, threading.Lock] = {}
_account_locks_mu = threading.Lock()


def _account_lock(username: str) -> threading.Lock:
    with _account_locks_mu:
        if username not in _account_locks:
            _account_locks[username] = threading.Lock()
        return _account_locks[username]


def list_kernels(username: str, api_key: str, page_size: int = 20) -> tuple[list, str | None]:
    """
    Fetch the most recent kernels for the given account.
    Returns (kernels_list, error | None).
    """
    try:
        with _account_lock(username):
            api = _get_api(username, api_key)
            raw = api.kernels_list(mine=True, page_size=page_size)

        kernels = []
        for k in raw:
            ref  = k.ref or ""
            slug = ref.split("/")[-1] if "/" in ref else ref
            kernels.append({
                "ref":           ref,
                "title":         k.title or slug or "Untitled",
                "slug":          slug,
                "language":      getattr(k, "language", "") or "python",
                "last_run_time": str(k.last_run_time) if k.last_run_time else "",
                "enable_gpu":    bool(getattr(k, "enable_gpu", False)),
                "enable_tpu":    bool(getattr(k, "enable_tpu", False)),
                "total_votes":   getattr(k, "total_votes", 0),
                "is_private":    getattr(k, "is_private", True),
            })
        return kernels, None

    except Exception as e:
        logger.warning("list_kernels(%s): %s", username, e)
        return [], str(e)


def get_kernel_status(username: str, api_key: str, kernel_ref: str) -> tuple[dict, str | None]:
    """
    Fetch the run status of a specific kernel.
    kernel_ref: full ref like 'username/slug' or just 'slug'.
    Returns ({"status": ..., "failure_message": ...}, error | None).
    """
    ref = kernel_ref if "/" in kernel_ref else f"{username}/{kernel_ref}"
    try:
        with _account_lock(username):
            api = _get_api(username, api_key)
            result = api.kernels_status(ref)

        # result.status is a KernelWorkerStatus enum, e.g. KernelWorkerStatus.COMPLETE
        raw_status = result.status
        if raw_status is None:
            status_str = "unknown"
        elif hasattr(raw_status, 'name'):           # enum: use .name
            status_str = raw_status.name.lower()
        elif hasattr(raw_status, 'value'):          # enum with value
            status_str = str(raw_status.value).lower()
        else:
            # string-like: strip "KernelWorkerStatus." prefix if present
            status_str = str(raw_status).split(".")[-1].lower()

        return {
            "status":          status_str,
            "failure_message": result.failure_message,
        }, None

    except Exception as e:
        logger.warning("kernel_status(%s, %s): %s", username, kernel_ref, e)
        return {"status": "unknown", "failure_message": str(e)}, str(e)


def get_kernel_statuses_batch(
    username: str, api_key: str, refs: list[str], max_workers: int = 4
) -> dict[str, dict]:
    """
    Fetch statuses for multiple kernels concurrently.
    Returns {ref: status_dict}.
    """
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(get_kernel_status, username, api_key, ref): ref
            for ref in refs
        }
        for future in as_completed(futures):
            ref = futures[future]
            try:
                status, _ = future.result()
            except Exception:
                status = {"status": "unknown", "failure_message": None}
            results[ref] = status
    return results


def get_quota(username: str, api_key: str) -> tuple[dict, str | None]:
    """
    Fetch GPU/TPU quota from the official Kaggle API.
    The KGAT_ API key is used directly as a Bearer token.
    Returns (quota_dict, error | None).
    quota_dict keys: gpu_used, gpu_total, tpu_used, tpu_total, quota_refresh_time
    """
    _DEFAULT = {
        "gpu_used": None, "gpu_total": 30,
        "tpu_used": None, "tpu_total": 20,
        "quota_refresh_time": None,
    }
    try:
        resp = requests.get(
            QUOTA_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()

        def to_hours(obj: dict | None) -> float | None:
            if not obj:
                return None
            s = obj.get("seconds", 0) or 0
            n = obj.get("nanos", 0) or 0
            return round((s + n / 1e9) / 3600, 2)

        gpu = data.get("gpuQuota", {})
        tpu = data.get("tpuQuota", {})

        return {
            "gpu_used":           to_hours(gpu.get("timeUsed")),
            "gpu_total":          to_hours(gpu.get("totalTimeAllowed")) or 30,
            "tpu_used":           to_hours(tpu.get("timeUsed")),
            "tpu_total":          to_hours(tpu.get("totalTimeAllowed")) or 20,
            "quota_refresh_time": data.get("quotaRefreshTime"),
        }, None

    except Exception as e:
        logger.warning("get_quota(%s): %s", username, e)
        return dict(_DEFAULT), str(e)
