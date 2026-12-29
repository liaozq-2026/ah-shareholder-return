"""Fast, rock-solid batch live quote fetcher using Tencent Finance (qt.gtimg.cn) with EastMoney industry enrichment."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import config

logger = logging.getLogger(__name__)


def _build_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.3, status_forcelist=(429, 500, 502, 503, 504))
    adapter = HTTPAdapter(max_retries=retry, pool_connections=24, pool_maxsize=24)
    s.mount("https://", adapter)
    s.headers.update({"User-Agent": config.HTTP_HEADERS["User-Agent"]})
    return s


def _f(val: str) -> float | None:
    if not val or val == "-":
        return None
    try:
        v = float(val)
        return v if v == v else None
    except ValueError:
        return None


def _a_prefix(code: str) -> str:
    if code.startswith("6"):
        return f"sh{code}"
    if code.startswith(("0", "3")):
        return f"sz{code}"
    return f"bj{code}"


def fetch_ashare_quotes_gtimg(codes: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-fetch live A-share spot quotes from qt.gtimg.cn (80 symbols per request)."""
    session = _build_session()
    unique_codes = sorted(set(codes))
    chunks = [unique_codes[i : i + 80] for i in range(0, len(unique_codes), 80)]
    results: dict[str, dict[str, Any]] = {}

    def _fetch_chunk(chunk: list[str]) -> list[dict[str, Any]]:
        q = ",".join(_a_prefix(c) for c in chunk)
        r = session.get(f"https://qt.gtimg.cn/q={q}", timeout=config.REQUEST_TIMEOUT)
        r.encoding = "gbk"
        out = []
        for line in r.text.strip().splitlines():
            if '="' not in line:
                continue
            body = line.split('="', 1)[1].rstrip('";')
            parts = body.split("~")
            if len(parts) < 47:
                continue
            name = parts[1].strip()
            code = parts[2].strip()
            price = _f(parts[3])
            mcap_yi = _f(parts[45])
            float_yi = _f(parts[44])
            turnover_wan = _f(parts[37]) or 0.0
            if not code or not price or price <= 0 or not mcap_yi:
                continue
            if any(flag in name.upper() for flag in ("ST", "退")):
                continue
            out.append({
                "code": code,
                "name": name,
                "price": price,
                "change_pct": _f(parts[32]) or 0.0,
                "market_cap": mcap_yi * 1e8,
                "float_mcap": (float_yi or mcap_yi) * 1e8,
                "turnover": turnover_wan * 1e4,
                "pe_ttm": _f(parts[39]),
                "pb": _f(parts[46]),
                "gtimg_div_yield": _f(parts[64]) if len(parts) > 64 else None,
            })
        return out

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_fetch_chunk, ch) for ch in chunks]
        for fut in as_completed(futs):
            try:
                for row in fut.result():
                    results[row["code"]] = row
            except Exception as exc:
                logger.warning("gtimg A-share chunk error: %s", exc)

    return results


def fetch_hk_quotes_gtimg(codes: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-fetch live HK spot quotes from qt.gtimg.cn (80 symbols per request)."""
    session = _build_session()
    unique_codes = sorted({c.zfill(5) for c in codes})
    chunks = [unique_codes[i : i + 80] for i in range(0, len(unique_codes), 80)]
    results: dict[str, dict[str, Any]] = {}

    def _fetch_chunk(chunk: list[str]) -> list[dict[str, Any]]:
        q = ",".join(f"hk{c}" for c in chunk)
        r = session.get(f"https://qt.gtimg.cn/q={q}", timeout=config.REQUEST_TIMEOUT)
        r.encoding = "gbk"
        out = []
        for line in r.text.strip().splitlines():
            if '="' not in line:
                continue
            body = line.split('="', 1)[1].rstrip('";')
            parts = body.split("~")
            if len(parts) < 58:
                continue
            name = parts[1].strip()
            code = parts[2].strip().zfill(5)
            price = _f(parts[3])
            mcap_yi = _f(parts[45])
            turnover_hkd = _f(parts[37]) or 0.0
            if not code or not price or price <= 0 or not mcap_yi:
                continue
            out.append({
                "code": code,
                "name": name,
                "price": price,
                "change_pct": _f(parts[32]) or 0.0,
                "market_cap": mcap_yi * 1e8,   # HKD
                "turnover": turnover_hkd,       # HKD
                "pe_ttm": _f(parts[57]) or _f(parts[39]),
                "pb": _f(parts[58]) if len(parts) > 58 else None,
                "gtimg_div_yield": _f(parts[47]),
                "total_shares": _f(parts[69]) if len(parts) > 69 else None,
                "hk_shares": _f(parts[70]) if len(parts) > 70 else None,
            })
        return out

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_fetch_chunk, ch) for ch in chunks]
        for fut in as_completed(futs):
            try:
                for row in fut.result():
                    results[row["code"]] = row
            except Exception as exc:
                logger.warning("gtimg HK chunk error: %s", exc)

    return results
