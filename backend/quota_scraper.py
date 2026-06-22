"""
quota_scraper.py — Best-effort GPU/TPU quota scraping from Kaggle.
Since Kaggle has no official quota API endpoint, this module tries several
strategies and gracefully returns None values when scraping fails.

Strategies (in order):
  1. Parse __NEXT_DATA__ JSON blob from https://www.kaggle.com/code
  2. Look for inline Kaggle JS config objects in the page HTML
  3. Return None values (UI will show "N/A")
"""
import json
import logging
import re

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

KAGGLE_BASE = "https://www.kaggle.com"
TIMEOUT = 25

_QUOTA_DEFAULT = {
    "gpu_used": None,
    "gpu_total": 30,
    "tpu_used": None,
    "tpu_total": 20,
}


def _make_session(username: str, api_key: str) -> requests.Session:
    s = requests.Session()
    s.auth = (username, api_key)
    s.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    })
    return s


def _extract_next_data(html: str) -> dict:
    """Try to extract quota from Next.js __NEXT_DATA__ blob."""
    match = re.search(
        r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        html, re.DOTALL
    )
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
        props = data.get("props", {}).get("pageProps", {})
        # Try common quota key paths
        for key in ("quotaInfo", "quota", "resourceUsage", "kernelQuota"):
            if key in props:
                return props[key]
        # Recurse into initialReduxState if present
        redux = props.get("initialReduxState", {})
        for sub in redux.values():
            if isinstance(sub, dict):
                for k in ("gpuQuota", "quota", "gpuHours"):
                    if k in sub:
                        return sub
    except (json.JSONDecodeError, AttributeError):
        pass
    return {}


def _extract_kaggle_config(html: str) -> dict:
    """Try to extract quota from inline Kaggle JS config blobs."""
    patterns = [
        r'window\.Kaggle\s*=\s*(\{.*?\});',
        r'Kaggle\.State\.push\((\{.*?\})\)',
        r'"gpuQuotaSeconds"\s*:\s*(\d+)',
        r'"cpuQuotaSeconds"\s*:\s*(\d+)',
    ]
    for pat in patterns:
        match = re.search(pat, html, re.DOTALL)
        if match:
            try:
                blob = json.loads(match.group(1))
                if isinstance(blob, dict):
                    return blob
            except (json.JSONDecodeError, IndexError):
                # Pattern matched a number, not a dict
                pass
    return {}


def _parse_quota_from_dict(data: dict) -> dict | None:
    """
    Try to extract GPU/TPU hours from various possible dict shapes.
    Returns structured quota dict or None.
    """
    if not data:
        return None

    # Normalize key names (camelCase & snake_case variants)
    def get(d, *keys):
        for k in keys:
            if k in d:
                return d[k]
        return None

    gpu_used = get(data, "gpuUsed", "gpu_used", "gpuHoursUsed", "gpuSecondsUsed")
    gpu_total = get(data, "gpuTotal", "gpu_total", "gpuHoursTotal", "gpuQuotaSeconds", "gpuSeconds")
    tpu_used = get(data, "tpuUsed", "tpu_used", "tpuHoursUsed", "tpuSecondsUsed")
    tpu_total = get(data, "tpuTotal", "tpu_total", "tpuHoursTotal", "tpuQuotaSeconds", "tpuSeconds")

    if gpu_used is None and gpu_total is None:
        return None

    # Convert seconds → hours if values look like seconds (>1000)
    def to_hours(v):
        if v is None:
            return None
        return round(v / 3600, 2) if v > 1000 else round(float(v), 2)

    return {
        "gpu_used": to_hours(gpu_used),
        "gpu_total": to_hours(gpu_total) or 30,
        "tpu_used": to_hours(tpu_used),
        "tpu_total": to_hours(tpu_total) or 20,
    }


def get_quota(username: str, api_key: str) -> tuple[dict, str | None]:
    """
    Try to fetch GPU/TPU quota for the given Kaggle account.
    Returns (quota_dict, error_message | None).
    quota_dict always has gpu_used, gpu_total, tpu_used, tpu_total keys.
    Any value may be None if unavailable.
    """
    session = _make_session(username, api_key)
    error_msg = None

    try:
        # Attempt 1: hit the /code page and look for embedded data
        resp = session.get(f"{KAGGLE_BASE}/code", timeout=TIMEOUT, allow_redirects=True)
        html = resp.text

        # Strategy A: __NEXT_DATA__
        raw = _extract_next_data(html)
        quota = _parse_quota_from_dict(raw)
        if quota:
            logger.info("quota(%s): extracted from __NEXT_DATA__", username)
            return quota, None

        # Strategy B: inline JS config
        raw = _extract_kaggle_config(html)
        quota = _parse_quota_from_dict(raw)
        if quota:
            logger.info("quota(%s): extracted from JS config", username)
            return quota, None

        error_msg = "Quota data not found in page HTML (Kaggle may have updated their UI)"
        logger.info("quota(%s): %s", username, error_msg)

    except Exception as e:
        error_msg = str(e)
        logger.warning("quota(%s): scrape failed: %s", username, e)

    return dict(_QUOTA_DEFAULT), error_msg
