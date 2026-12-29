"""Fetch live macro benchmarks: 10Y China & US treasury yields and HKD FX rates."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import requests
import yfinance as yf

import config

logger = logging.getLogger(__name__)


def fetch_bond_yields() -> dict[str, Any]:
    """Fetch latest 10Y China Government Bond yield and 10Y US Treasury yield from EastMoney."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    params = {
        "reportName": "RPTA_WEB_TREASURYYIELD",
        "columns": "SOLAR_DATE,EMM00588704,EMM00166462,EMM00166466,EMM00166469,EMG00001306,EMG00001308,EMG00001310,EMG00001312",
        "pageSize": "15",
        "pageNumber": "1",
        "sortColumns": "SOLAR_DATE",
        "sortTypes": "-1",
    }
    cn_10y = None
    us_10y = None
    cn_date = None
    us_date = None
    history_cn = []
    history_us = []

    try:
        resp = requests.get(url, params=params, headers=config.HTTP_HEADERS, timeout=config.REQUEST_TIMEOUT)
        resp.raise_for_status()
        rows = (resp.json().get("result") or {}).get("data") or []
        for row in rows:
            dt = str(row.get("SOLAR_DATE") or "")[:10]
            if row.get("EMM00166466") is not None:
                val = float(row["EMM00166466"])
                history_cn.append({"date": dt, "yield": val})
                if cn_10y is None:
                    cn_10y = val
                    cn_date = dt
            if row.get("EMG00001310") is not None:
                val = float(row["EMG00001310"])
                history_us.append({"date": dt, "yield": val})
                if us_10y is None:
                    us_10y = val
                    us_date = dt
    except Exception as exc:
        logger.warning("Failed to fetch bond yields from EastMoney: %s", exc)

    if cn_10y is None:
        cn_10y = config.DEFAULT_CN_10Y_YIELD
        cn_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if us_10y is None:
        us_10y = config.DEFAULT_US_10Y_YIELD
        us_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return {
        "cn_10y_yield": round(cn_10y, 4),
        "cn_10y_double": round(cn_10y * 2.0, 4),
        "cn_10y_date": cn_date,
        "us_10y_yield": round(us_10y, 4),
        "us_10y_date": us_date,
        "cn_history": list(reversed(history_cn[:10])),
        "us_history": list(reversed(history_us[:10])),
    }


def fetch_fx_rates() -> dict[str, float]:
    """Fetch live CNY->HKD, USD->HKD, and GBP->HKD exchange rates via Yahoo Finance with safe fallbacks."""
    cny_hkd = config.DEFAULT_CNY_TO_HKD
    usd_hkd = config.DEFAULT_USD_TO_HKD
    gbp_hkd = 9.95
    for ticker, key in (("CNYHKD=X", "cny"), ("USDHKD=X", "usd"), ("GBPHKD=X", "gbp")):
        try:
            hist = yf.Ticker(ticker).history(period="5d")
            if hist is not None and not hist.empty:
                val = float(hist["Close"].dropna().iloc[-1])
                if val > 0:
                    if key == "cny":
                        cny_hkd = val
                    elif key == "usd":
                        usd_hkd = val
                    else:
                        gbp_hkd = val
        except Exception as exc:
            logger.warning("FX fetch failed for %s: %s", ticker, exc)
    return {
        "cny_to_hkd": round(cny_hkd, 4),
        "usd_to_hkd": round(usd_hkd, 4),
        "gbp_to_hkd": round(gbp_hkd, 4),
    }


def fetch_macro_snapshot() -> dict[str, Any]:
    bonds = fetch_bond_yields()
    fx = fetch_fx_rates()
    return {**bonds, **fx}
