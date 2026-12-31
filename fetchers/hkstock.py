"""Hong Kong Stock Connect (港股通) data collector with dual tax channels (港股通 & 香港账户)."""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import config
from fetchers.fundamentals import clean_company_profile, compute_growth_and_margins, fetch_hk_mainop_batch
from fetchers.ownership import classify_ownership, fetch_hk_a_crossref_batch, pick_hk_top_holder
from fetchers.quotes import fetch_hk_quotes_gtimg

logger = logging.getLogger(__name__)


def _build_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.4, status_forcelist=(429, 500, 502, 503, 504))
    adapter = HTTPAdapter(max_retries=retry, pool_connections=32, pool_maxsize=32)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update(config.HTTP_HEADERS)
    return s


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or val == "" or val == "-":
        return default
    try:
        f = float(val)
        return f if f == f else default
    except (ValueError, TypeError):
        return default


def _fetch_hk_dc(
    session: requests.Session,
    report_name: str,
    filt: str,
    page_size: int = 80,
    sort_col: str = "REPORT_DATE",
    sort_types: str = "-1",
) -> list[dict[str, Any]]:
    url = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
    params = {
        "reportName": report_name,
        "columns": "ALL",
        "pageSize": str(page_size),
        "pageNumber": "1",
        "filter": filt,
        "sortColumns": sort_col,
        "sortTypes": sort_types,
    }
    try:
        r = session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        if r.status_code != 200:
            return []
        return (r.json().get("result") or {}).get("data") or []
    except Exception:
        return []


def _fetch_hk_monthly_prices(session: requests.Session, code: str, limit: int = 60) -> list[float]:
    """Fetch unadjusted (不复权) monthly close prices so cash dividends don't distort historical yields."""
    sym = f"hk{code.zfill(5)}"
    url = f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={sym},month,,,{limit},"
    try:
        r = session.get(url, timeout=8)
        d = (r.json().get("data") or {}).get(sym) or {}
        klines = d.get("month") or d.get("qfqmonth") or []
        return [float(row[2]) for row in klines if len(row) >= 3]
    except Exception:
        return []


def _is_financial(industry: str, org_type: str = "") -> bool:
    txt = f"{industry} {org_type}"
    return any(kw in txt for kw in config.FINANCIAL_INDUSTRY_KEYWORDS)


def _is_cyclical(industry: str) -> bool:
    return any(kw in (industry or "") for kw in config.CYCLICAL_INDUSTRY_KEYWORDS)


def _compute_cagr(values_chrono: list[float]) -> float | None:
    clean = [v for v in values_chrono if v is not None]
    if len(clean) < 2:
        return None
    start, end = clean[0], clean[-1]
    n = len(clean) - 1
    if start <= 0 or end <= 0 or n <= 0:
        return None
    return round(((end / start) ** (1.0 / n) - 1.0) * 100.0, 2)


def fetch_hk_full_market_spot(session: requests.Session) -> tuple[dict[str, dict[str, Any]], int]:
    """Fetch ALL HKEX Main Board stocks from EastMoney SECURITYINFO (with official Stock Connect flags) + live quotes via qt.gtimg.cn."""
    sec_url = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
    all_codes: set[str] = set()
    sc_codes: set[str] = set()

    # 1. Paginate RPT_HKF10_INFO_SECURITYINFO for all HKEX Main Board equities (~2,650 stocks in ~2.5s)
    page = 1
    while page <= 12:
        try:
            r = session.get(sec_url, params={
                "reportName": "RPT_HKF10_INFO_SECURITYINFO",
                "columns": "SECURITY_CODE,GANGGUTONGBIAODIHU,GANGGUTONGBIAODISHEN",
                "filter": '(BOARD="主板")',
                "pageSize": "500",
                "pageNumber": str(page),
            }, timeout=config.REQUEST_TIMEOUT)
            r.raise_for_status()
            res = r.json().get("result") or {}
            rows = res.get("data") or []
            if not rows:
                break
            for row in rows:
                c = str(row.get("SECURITY_CODE") or "").strip().zfill(5)
                if c.isdigit() and len(c) == 5 and c.startswith("0"):
                    all_codes.add(c)
                    if row.get("GANGGUTONGBIAODIHU") == "是" or row.get("GANGGUTONGBIAODISHEN") == "是":
                        sc_codes.add(c)
            if page >= int(res.get("pages") or 1):
                break
            page += 1
        except Exception as exc:
            logger.warning("HK SECURITYINFO page %d failed: %s", page, exc)
            break

    # Fallback / supplement Stock Connect codes from RPT_MUTUAL_STOCK_HOLDRANKS if SECURITYINFO returned few SC flags
    if len(sc_codes) < 300:
        web_url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
        try:
            r0 = session.get(web_url, params={
                "reportName": "RPT_MUTUAL_STOCK_HOLDRANKS",
                "columns": "TRADE_DATE",
                "pageSize": "1",
                "pageNumber": "1",
                "filter": '(INTERVAL_TYPE="1")(RN=1)',
                "sortColumns": "TRADE_DATE",
                "sortTypes": "-1",
                "source": "WEB",
                "client": "WEB",
            }, timeout=config.REQUEST_TIMEOUT)
            rows0 = (r0.json().get("result") or {}).get("data") or []
            latest_dt = str(rows0[0]["TRADE_DATE"])[:10] if rows0 else ""
            if latest_dt:
                for p in range(1, 5):
                    rp = session.get(web_url, params={
                        "reportName": "RPT_MUTUAL_STOCK_HOLDRANKS",
                        "columns": "SECURITY_CODE",
                        "pageSize": "500",
                        "pageNumber": str(p),
                        "filter": f'(INTERVAL_TYPE="1")(RN=1)(TRADE_DATE=\'{latest_dt}\')',
                        "source": "WEB",
                        "client": "WEB",
                    }, timeout=config.REQUEST_TIMEOUT)
                    res_p = rp.json().get("result") or {}
                    for row in res_p.get("data") or []:
                        c = str(row.get("SECURITY_CODE") or "").strip().zfill(5)
                        if c.isdigit():
                            sc_codes.add(c)
                            all_codes.add(c)
                    if p >= int(res_p.get("pages") or 1):
                        break
        except Exception as exc:
            logger.warning("HK Stock Connect fallback failed: %s", exc)

    # 2. Live quotes for ALL HKEX Main Board equities via qt.gtimg.cn (~4s)
    raw_quotes = fetch_hk_quotes_gtimg(sorted(all_codes))
    stocks: dict[str, dict[str, Any]] = {}
    sc_investable_count = 0
    for code, q in raw_quotes.items():
        if q["price"] < config.HK_MIN_PRICE_HKD:
            continue
        is_sc = code in sc_codes
        mcap = q["market_cap"]
        turn = q["turnover"]
        # Investable criteria: >=30亿港元 & 日成交>=100万 (or >=100亿大蓝筹 & >=30万防半日市误杀)
        ok_turn = (turn >= config.HK_ALL_MIN_TURNOVER_HKD) or (mcap >= 10_000_000_000 and turn >= 300_000)
        if mcap < config.HK_ALL_MIN_MCAP_HKD or not ok_turn:
            continue
        # Count SC investable under standard 50亿 threshold for macro display consistency
        if is_sc and mcap >= config.HK_MIN_MCAP_HKD and ok_turn:
            sc_investable_count += 1
        stocks[code] = {
            **q,
            "secucode": f"{code}.HK",
            "market": "HK",
            "industry": "其他",
            "is_stock_connect": is_sc,
        }

    non_sc_cnt = sum(1 for x in stocks.values() if not x["is_stock_connect"])
    logger.info(
        "HK full Main Board investable universe (>=30亿港元 & 活跃): %d stocks (SC=%d, non-SC=%d; SC>=50亿=%d)",
        len(stocks), len(stocks) - non_sc_cnt, non_sc_cnt, sc_investable_count,
    )
    return stocks, sc_investable_count


def _parse_hk_dividend_hkd(plan_explain: str, cny_to_hkd: float, usd_to_hkd: float) -> tuple[float, bool]:
    """Parse HK dividend announcement string into HKD per share and detect special dividend."""
    if not plan_explain:
        return 0.0, False
    is_special = ("特别" in plan_explain) or ("特別" in plan_explain)

    # Ignore non-cash / stock-only plans unless cash dividend is stated
    if "不派息" in plan_explain or "不分配" in plan_explain:
        return 0.0, is_special

    # 1. Explicit HKD equivalent inside parentheses: "(相当于港币2.9003元)" or "每股派港元0.783194元"
    m_equiv = re.search(r"相当于(?:港币|港元)\s*([0-9]+(?:\.[0-9]+)?)\s*元", plan_explain)
    if m_equiv:
        return float(m_equiv.group(1)), is_special

    # Sum all explicit HKD payouts in the same announcement (e.g. final + special in one line, split if possible)
    hkd_matches = re.findall(r"(?:每股|每[十百千万]?股)?派(?:发|现金|特别股息)?(?:港币|港元)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:元|仙)?", plan_explain)
    if hkd_matches:
        # Handle "仙" (cents) if explicitly written right after
        total = 0.0
        for m in re.finditer(r"派(?:发|现金|特别股息|息)?(?:港币|港元)\s*([0-9]+(?:\.[0-9]+)?)\s*(元|仙)?", plan_explain):
            val = float(m.group(1))
            unit = m.group(2) or "元"
            total += val / 100.0 if unit == "仙" else val
        if total > 0:
            return total, is_special

    # 2. Fallback: RMB dividend -> convert with live CNY->HKD
    rmb_matches = re.findall(r"派(?:发|现金|特别股息|息)?(?:人民币)\s*([0-9]+(?:\.[0-9]+)?)\s*元", plan_explain)
    if rmb_matches:
        return sum(float(x) for x in rmb_matches) * cny_to_hkd, is_special

    # 3. Fallback: USD dividend -> convert with live USD->HKD
    usd_matches = re.findall(r"派(?:发|现金|特别股息|息)?(?:美元)\s*([0-9]+(?:\.[0-9]+)?)\s*元", plan_explain)
    if usd_matches:
        return sum(float(x) for x in usd_matches) * usd_to_hkd, is_special

    # 4. Fallback: GBP / EUR / JPY rare cases
    gbp_matches = re.findall(r"派(?:发|现金|息)?(?:英镑)\s*([0-9]+(?:\.[0-9]+)?)\s*元", plan_explain)
    if gbp_matches:
        return sum(float(x) for x in gbp_matches) * (usd_to_hkd * 1.26), is_special

    return 0.0, is_special


def _classify_hk_tax_tier(code: str, reg_place: str, org_name: str) -> str:
    """Classify HK stock into h_share / red_chip_prc / hk_non_prc for Stock Connect vs HK Account tax."""
    if code in config.PRC_RESIDENT_RED_CHIPS:
        return "red_chip_prc"

    rp = (reg_place or "").strip()
    # Mainland China incorporated -> H-share
    offshore_markers = ("香港", "澳门", "台湾", "开曼", "百慕大", "英属", "维尔京", "新加坡", "英国", "美国", "泽西", "加拿大", "卢森堡", "日本", "瑞士")
    if ("中国" in rp or "中华人民" in rp or "北京" in rp or "上海" in rp or "广东" in rp or "深圳" in rp or "浙江" in rp or "江苏" in rp or "山东" in rp or "福建" in rp or "四川" in rp) and not any(m in rp for m in offshore_markers):
        return "h_share"
    if "股份有限公司" in (org_name or "") and not any(m in rp for m in offshore_markers):
        return "h_share"

    return "hk_non_prc"


def _fetch_stage1_indicator(session: requests.Session, base: dict[str, Any]) -> dict[str, Any]:
    """Quick stage-1 fetch of HK main financial indicators for candidate pre-screening."""
    rows = _fetch_hk_dc(
        session,
        "RPT_HKF10_FN_MAININDICATOR",
        f'(SECUCODE="{base["secucode"]}")',
        page_size=22,
        sort_col="REPORT_DATE",
    )
    annuals = [x for x in rows if str(x.get("DATE_TYPE_CODE")) == "001"][:6]
    latest_any = rows[0] if rows else {}
    latest_ann = annuals[0] if annuals else latest_any

    div_rate = _safe_float(latest_any.get("DIVIDEND_RATE"), 0.0) or _safe_float(latest_ann.get("DIVIDEND_RATE"), 0.0) or 0.0
    return {
        **base,
        "_main_rows": rows,
        "_main_annuals": annuals,
        "org_type": str(latest_any.get("ORG_TYPE") or ""),
        "em_div_rate": round(div_rate, 2),
        "em_dps_hkd": _safe_float(latest_any.get("DPS_HKD"), 0.0) or 0.0,
    }


def _pivot_hk_statement(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Group EastMoney HK vertical statement rows by REPORT_DATE -> {STD_ITEM_NAME: AMOUNT}."""
    by_dt: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        name = str(r.get("STD_ITEM_NAME") or "").strip()
        amt = _safe_float(r.get("AMOUNT"))
        if dt and name and amt is not None:
            by_dt[dt][name] = amt
    return dict(by_dt)


def fetch_hk_batch_ttm_buybacks(
    session: requests.Session, macro: dict[str, Any], as_of: datetime
) -> dict[str, dict[str, Any]]:
    """Batch-fetch ALL Hong Kong daily share repurchases (RPT_HK_BUYBACK) over the exact past 365 days."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    start_str = (as_of - timedelta(days=365)).strftime("%Y-%m-%d")
    end_str = as_of.strftime("%Y-%m-%d")
    fx_map = {
        "HKD": 1.0,
        "CNY": macro.get("cny_to_hkd", 1.15),
        "RMB": macro.get("cny_to_hkd", 1.15),
        "USD": macro.get("usd_to_hkd", 7.80),
        "GBP": macro.get("gbp_to_hkd", 9.95),
        "EUR": macro.get("usd_to_hkd", 7.80) * 1.08,
    }

    def _fetch_page(page_num: int) -> tuple[int, list[dict[str, Any]]]:
        r = session.get(url, params={
            "reportName": "RPT_HK_BUYBACK",
            "columns": "SECURITY_CODE,TRADE_DATE,REPO_AMT,REPO_NUM,REPO_NUM_PCG,CURRENCY",
            "pageSize": "500",
            "pageNumber": str(page_num),
            "filter": f"(TRADE_DATE>='{start_str}')(TRADE_DATE<='{end_str}')",
            "sortColumns": "TRADE_DATE",
            "sortTypes": "-1",
        }, timeout=config.REQUEST_TIMEOUT)
        r.raise_for_status()
        res = r.json().get("result") or {}
        return int(res.get("pages") or 1), (res.get("data") or [])

    agg: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "amt_hkd": 0.0,
        "repo_num": 0.0,
        "days": 0,
        "first_date": "",
        "latest_date": "",
        "first_implied_shares": 0.0,
        "last_implied_shares": 0.0,
        "share_pct": 0.0,
        "currencies": set(),
    })
    try:
        total_pages, rows1 = _fetch_page(1)
        all_rows = list(rows1)
        if total_pages > 1:
            with ThreadPoolExecutor(max_workers=10) as pool:
                futs = [pool.submit(_fetch_page, p) for p in range(2, min(total_pages, 60) + 1)]
                for fut in as_completed(futs):
                    try:
                        _, rows_p = fut.result()
                        all_rows.extend(rows_p)
                    except Exception:
                        pass
        for row in all_rows:
            code = str(row.get("SECURITY_CODE") or "").strip().zfill(5)
            amt = _safe_float(row.get("REPO_AMT"), 0.0) or 0.0
            repo_num = _safe_float(row.get("REPO_NUM"), 0.0) or 0.0
            repo_pcg = _safe_float(row.get("REPO_NUM_PCG"), 0.0) or 0.0
            if not code or (amt <= 0 and repo_num <= 0):
                continue
            cur = str(row.get("CURRENCY") or "HKD").upper().strip()
            fx = fx_map.get(cur, 1.0)
            dt = str(row.get("TRADE_DATE") or "")[:10]
            rec = agg[code]
            rec["amt_hkd"] += amt * fx
            rec["repo_num"] += repo_num
            rec["days"] += 1
            rec["share_pct"] += repo_pcg
            rec["currencies"].add(cur)
            implied_sh = (repo_num / (repo_pcg / 100.0)) if (repo_num > 0 and repo_pcg > 0) else 0.0
            if dt:
                if not rec["first_date"] or dt < rec["first_date"]:
                    rec["first_date"] = dt
                    if implied_sh > 0:
                        rec["first_implied_shares"] = implied_sh
                elif dt == rec["first_date"] and rec["first_implied_shares"] <= 0 and implied_sh > 0:
                    rec["first_implied_shares"] = implied_sh
                if not rec["latest_date"] or dt > rec["latest_date"]:
                    rec["latest_date"] = dt
                    if implied_sh > 0:
                        rec["last_implied_shares"] = implied_sh
                elif dt == rec["latest_date"] and rec["last_implied_shares"] <= 0 and implied_sh > 0:
                    rec["last_implied_shares"] = implied_sh
    except Exception as exc:
        logger.warning("HK batch daily buybacks fetch failed: %s", exc)

    logger.info("HK batch 365-day daily buybacks loaded for %d stocks (%s ~ %s)", len(agg), start_str, end_str)
    return dict(agg)


def fetch_hk_buyback_10y(
    session: requests.Session,
    secucode: str,
    market_cap: float,
    price: float,
    total_shares: float | None,
    macro: dict[str, Any],
    as_of: datetime,
    cf_ann_map: dict[str, dict[str, float]] | None = None,
    annuals: list[dict[str, Any]] | None = None,
    ttm_fallback_amt_hkd: float = 0.0,
) -> dict[str, Any]:
    """Fetch 10-year (2016..2025) + TTM HK buyback amounts (亿港元), repurchased shares (万股) & 10Y net share change."""
    cny_to_hkd = macro.get("cny_to_hkd", 1.15)
    usd_to_hkd = macro.get("usd_to_hkd", 7.80)
    gbp_to_hkd = macro.get("gbp_to_hkd", 9.95)
    fx_map = {
        "HKD": 1.0,
        "CNY": cny_to_hkd,
        "RMB": cny_to_hkd,
        "USD": usd_to_hkd,
        "GBP": gbp_to_hkd,
        "EUR": usd_to_hkd * 1.08,
    }

    target_years = [str(as_of.year - i) for i in range(10, 0, -1)]
    start_10y = f"{target_years[0]}-01-01"
    ttm_start = (as_of - timedelta(days=365)).strftime("%Y-%m-%d")
    today_str = as_of.strftime("%Y-%m-%d")

    amt_by_yr: dict[str, float] = defaultdict(float)
    sh_by_yr: dict[str, float] = defaultdict(float)
    ttm_amt_hkd = 0.0
    ttm_sh = 0.0
    ytd_extra_amt = 0.0
    ytd_extra_sh = 0.0

    # 1. Exact HKEX daily repurchase disclosures (RPT_HK_BUYBACK) over 2016..today
    url_web = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    try:
        page = 1
        max_pages = 12
        while page <= max_pages:
            r = session.get(
                url_web,
                params={
                    "reportName": "RPT_HK_BUYBACK",
                    "columns": "TRADE_DATE,REPO_AMT,REPO_NUM,CURRENCY",
                    "pageSize": "500",
                    "pageNumber": str(page),
                    "filter": f'(SECUCODE="{secucode}")(TRADE_DATE>=\'{start_10y}\')(TRADE_DATE<=\'{today_str}\')',
                    "sortColumns": "TRADE_DATE",
                    "sortTypes": "-1",
                },
                timeout=config.REQUEST_TIMEOUT,
            )
            res = (r.json().get("result") or {})
            rows = res.get("data") or []
            if not rows:
                break
            pages = int(res.get("pages") or 1)
            max_pages = min(pages, 12)
            for row in rows:
                dt = str(row.get("TRADE_DATE") or "")[:10]
                if len(dt) != 10:
                    continue
                amt = _safe_float(row.get("REPO_AMT"), 0.0) or 0.0
                num = _safe_float(row.get("REPO_NUM"), 0.0) or 0.0
                curr = str(row.get("CURRENCY") or "HKD").upper()
                amt_hkd = amt * fx_map.get(curr, 1.0)
                yr = dt[:4]
                if yr in target_years:
                    amt_by_yr[yr] += amt_hkd / 1e8
                    sh_by_yr[yr] += num / 1e4
                elif yr == str(as_of.year):
                    ytd_extra_amt += amt_hkd / 1e8
                    ytd_extra_sh += num / 1e4
                if ttm_start <= dt <= today_str:
                    ttm_amt_hkd += amt_hkd
                    ttm_sh += num
            if page >= max_pages:
                break
            page += 1
    except Exception:
        pass

    # 2. Implied annual weighted shares (2015..2025) from RPT_HKF10_FN_MAININDICATOR (HOLDER_PROFIT / BASIC_EPS)
    ann_rows = annuals or []
    have_old = any(str(r.get("REPORT_DATE") or "")[:4] <= str(as_of.year - 9) for r in ann_rows)
    if not have_old:
        try:
            ann_rows = _fetch_hk_dc(
                session,
                "RPT_HKF10_FN_MAININDICATOR",
                f'(SECUCODE="{secucode}")(DATE_TYPE_CODE="001")',
                page_size=13,
                sort_col="REPORT_DATE",
            ) or ann_rows
        except Exception:
            pass

    implied_sh_by_yr: dict[str, float] = {}
    for r in ann_rows:
        yr = str(r.get("REPORT_DATE") or "")[:4]
        hp = _safe_float(r.get("HOLDER_PROFIT"))
        eps = _safe_float(r.get("BASIC_EPS"))
        if yr and hp and eps and hp > 0 and eps > 0:
            sh_est = hp / eps
            if sh_est > 1e5:
                implied_sh_by_yr[yr] = sh_est

    # 3. Supplement annual cashflow buybacks (e.g. secondary/dual-listed ADS buybacks on NYSE/NASDAQ before HK primary)
    cf_bb_by_yr: dict[str, float] = {}
    if cf_ann_map:
        for dt, dmap in cf_ann_map.items():
            v = abs(dmap.get("回购股份", 0.0))
            if v > 0:
                cf_bb_by_yr[dt[:4]] = v * cny_to_hkd / 1e8
    # Query targeted 10Y annual cashflow buybacks (tiny 12-row call) to reach back to 2016
    try:
        cf_bb_rows = _fetch_hk_dc(
            session,
            "RPT_HKF10_FN_CASHFLOW_PC",
            f'(SECUCODE="{secucode}")(DATE_TYPE_CODE="001")(STD_ITEM_NAME="回购股份")',
            page_size=12,
            sort_col="REPORT_DATE",
        )
        for r in cf_bb_rows:
            yr = str(r.get("REPORT_DATE") or "")[:4]
            amt = abs(_safe_float(r.get("AMOUNT"), 0.0) or 0.0)
            if yr and amt > 0:
                cf_bb_by_yr[yr] = amt * cny_to_hkd / 1e8
    except Exception:
        pass

    used_cf_supp = False
    for y in target_years:
        cf_yi = cf_bb_by_yr.get(y, 0.0)
        if cf_yi > 0.1 and amt_by_yr.get(y, 0.0) < cf_yi * 0.5:
            amt_by_yr[y] = cf_yi
            used_cf_supp = True
            if sh_by_yr.get(y, 0.0) <= 0:
                prev_y = str(int(y) - 1)
                sh_p = implied_sh_by_yr.get(prev_y)
                sh_c = implied_sh_by_yr.get(y)
                if sh_p and sh_c and sh_p > sh_c > 0 and (sh_p - sh_c) / sh_p <= 0.22:
                    sh_by_yr[y] = (sh_p - sh_c) / 1e4

    # Fallback TTM amount from cashflow if RPT_HK_BUYBACK had none (e.g. secondary-listed US ADS buybacks)
    if ttm_amt_hkd <= 0 and ttm_fallback_amt_hkd > 0:
        ttm_amt_hkd = ttm_fallback_amt_hkd
        if price > 0:
            ttm_sh = ttm_amt_hkd / price

    buyback_10y = [
        {
            "year": y,
            "amt": round(amt_by_yr.get(y, 0.0), 2),
            "shares": round(sh_by_yr.get(y, 0.0), 1),
        }
        for y in target_years
    ]
    amt_10y_tot = round(sum(x["amt"] for x in buyback_10y), 2)
    sh_10y_tot = round(sum(x["shares"] for x in buyback_10y), 1)
    bb_years_10y = sum(1 for x in buyback_10y if x["amt"] > 0 or x["shares"] > 0)

    # 4. 10-year net total share count change %
    cur_shares = total_shares if (total_shares and total_shares > 0) else (market_cap / price if (market_cap > 0 and price > 0) else 0.0)
    shares_chg_10y_pct: float | None = None
    if implied_sh_by_yr:
        old_candidates = sorted(y for y in implied_sh_by_yr if str(as_of.year - 11) <= y <= str(as_of.year - 7))
        new_candidates = sorted(implied_sh_by_yr.keys(), reverse=True)
        if old_candidates and new_candidates:
            sh_old = implied_sh_by_yr[old_candidates[0]]
            sh_ann_new = implied_sh_by_yr[new_candidates[0]]
            # Prefer current issued shares if currency/class aligned with annual HP/EPS (within 15%)
            sh_end = cur_shares if (cur_shares > 0 and sh_ann_new > 0 and abs(cur_shares - sh_ann_new) / sh_ann_new < 0.15) else sh_ann_new
            if sh_old > 0 and sh_end > 0:
                chg = (sh_end - sh_old) / sh_old * 100.0
                if -85.0 <= chg <= 250.0:
                    shares_chg_10y_pct = round(chg, 1)

    cur_shares_wan = cur_shares / 1e4 if cur_shares > 0 else 0.0
    tot_sh_wan = sh_10y_tot + ytd_extra_sh
    cancel_pct_10y = (
        round(tot_sh_wan / (cur_shares_wan + tot_sh_wan) * 100.0, 2)
        if cur_shares_wan > 0 and tot_sh_wan > 0
        else 0.0
    )

    return {
        "buyback_10y": buyback_10y,
        "ttm_buyback_amt": round(ttm_amt_hkd / 1e8, 2),
        "ttm_buyback_shares": round(ttm_sh / 1e4, 1),
        "buyback_10y_amt_total": round(amt_10y_tot + ytd_extra_amt, 2),
        "buyback_10y_shares_total": round(sh_10y_tot + ytd_extra_sh, 1),
        "buyback_years_10y": bb_years_10y,
        "shares_chg_10y_pct": shares_chg_10y_pct,
        "cancel_pct_10y": cancel_pct_10y,
        "buyback_10y_other_amt": 0.0,
        "buyback_10y_basis": (
            "联交所逐日回购 + 年报现金流补齐(含海外ADR回购) · 对照10年总股本净变动"
            if used_cf_supp
            else "联交所逐日回购库(港交所回购通常注销) · 对照10年总股本净变动"
        ),
    }


def fetch_hk_deep_detail(
    session: requests.Session,
    item: dict[str, Any],
    macro: dict[str, Any],
    as_of: datetime,
    daily_buybacks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch full 5Y dividends, live 365d HKEX buybacks, 4Y+TTM cashflows, balance sheet, tax tier & 5Y prices."""
    code = item["code"]
    secucode = item["secucode"]
    cny_to_hkd = macro["cny_to_hkd"]
    usd_to_hkd = macro["usd_to_hkd"]

    main_rows = item.pop("_main_rows", [])
    annuals = item.pop("_main_annuals", [])
    latest_any = main_rows[0] if main_rows else {}
    latest_ann = annuals[0] if annuals else latest_any

    # 1. Org profile (for tax classification, clean industry & ORG_CODE for A+H controller cross-ref)
    prof_rows = _fetch_hk_dc(session, "RPT_HKF10_INFO_ORGPROFILE", f'(SECUCODE="{secucode}")', page_size=1, sort_col="LISTING_DATE")
    prof = prof_rows[0] if prof_rows else {}
    org_code = str(prof.get("ORG_CODE") or "").strip()
    reg_place = str(prof.get("REG_PLACE") or "")
    org_name = str(prof.get("ORG_NAME") or item["name"])
    belong_ind = str(prof.get("BELONG_INDUSTRY") or item["industry"]).strip()
    if belong_ind:
        item["industry"] = belong_ind
    company_profile = clean_company_profile(prof.get("ORG_PROFILE"), prof.get("MAIN_BUSINESS"))

    # 1b. Major shareholder disclosure (RPT_HKF10_EQUITYCHG_HOLDER)
    holder_rows = _fetch_hk_dc(
        session,
        "RPT_HKF10_EQUITYCHG_HOLDER",
        f'(SECUCODE="{secucode}")',
        page_size=35,
        sort_col="REPORT_DATE,TOTAL_SHARES_RATIO",
        sort_types="-1,-1",
    )
    top_holder_name, top_holder_pct, holder_report_date, tied_holders = pick_hk_top_holder(holder_rows)

    fin_flag = _is_financial(item["industry"], item.get("org_type", ""))
    tax_tier = _classify_hk_tax_tier(code, reg_place, org_name)
    sc_tax_rate, hk_tax_rate, tax_label = config.HK_TAX_RULES[tax_tier]

    # 2. 5-year revenue, profit, ROE, ROIC & Q/TTM growth + margins from MAININDICATOR (all in CNY)
    gm_growth = compute_growth_and_margins(
        main_rows,
        "OPERATE_INCOME",
        "HOLDER_PROFIT",
        "OPERATE_INCOME_YOY",
        "HOLDER_PROFIT_YOY",
        "GROSS_PROFIT_RATIO",
        "NET_PROFIT_RATIO",
        lambda r: str(r.get("DATE_TYPE_CODE") or ""),
    )
    ann_chrono = list(reversed(annuals[:5]))
    rev_series = [_safe_float(x.get("OPERATE_INCOME")) for x in ann_chrono]
    np_series = [_safe_float(x.get("HOLDER_PROFIT")) for x in ann_chrono]
    roe_series = [_safe_float(x.get("ROE_YEARLY")) or _safe_float(x.get("ROE_AVG")) for x in ann_chrono]
    roe_series = [v for v in roe_series if v is not None]
    roic_series = [_safe_float(x.get("ROIC_YEARLY")) for x in ann_chrono if _safe_float(x.get("ROIC_YEARLY")) is not None]

    rev_cagr = _compute_cagr([v for v in rev_series if v is not None])
    np_cagr = _compute_cagr([v for v in np_series if v is not None])
    latest_rev_yoy = _safe_float(latest_any.get("OPERATE_INCOME_YOY"))
    latest_np_yoy = _safe_float(latest_any.get("HOLDER_PROFIT_YOY"))
    roe_latest = _safe_float(latest_ann.get("ROE_YEARLY")) or _safe_float(latest_ann.get("ROE_AVG"))
    roe_3y_avg = round(sum(roe_series[-3:]) / len(roe_series[-3:]), 2) if roe_series else roe_latest
    roic_latest = _safe_float(latest_ann.get("ROIC_YEARLY"))
    roic_3y_avg = round(sum(roic_series[-3:]) / len(roic_series[-3:]), 2) if roic_series else roic_latest
    debt_asset_ratio = _safe_float(latest_any.get("DEBT_ASSET_RATIO")) or _safe_float(latest_ann.get("DEBT_ASSET_RATIO"))

    # Profit volatility & peak check
    np_valid = [v for v in np_series if v is not None]
    profit_cv = None
    profit_at_peak = False
    if len(np_valid) >= 4:
        mean_np = sum(np_valid) / len(np_valid)
        if mean_np > 0:
            std_np = (sum((v - mean_np) ** 2 for v in np_valid) / len(np_valid)) ** 0.5
            profit_cv = round(std_np / mean_np, 3)
            if np_valid[-1] >= max(np_valid) * 0.95 and (max(np_valid) / max(min(np_valid), 1.0) > 2.2):
                profit_at_peak = True

    # 3. 10-year Dividend History + Exact 365-day Rolling TTM Dividends (RPT_HKF10_INFO_DIVIDEND)
    div_rows = _fetch_hk_dc(session, "RPT_HKF10_INFO_DIVIDEND", f'(SECUCODE="{secucode}")', page_size=80, sort_col="EX_DIVIDEND_DATE")
    ttm_start = (as_of - timedelta(days=365)).strftime("%Y-%m-%d")
    today_str = as_of.strftime("%Y-%m-%d")
    target_years_10y = [str(as_of.year - i) for i in range(10, 0, -1)]  # e.g. 2016..2025
    target_years = target_years_10y[-5:]                                # e.g. 2021..2025

    ttm_reg_dps_hkd = 0.0
    ttm_spec_dps_hkd = 0.0
    dps_by_fy: dict[str, float] = defaultdict(float)

    for dr in div_rows:
        ex_d = str(dr.get("EX_DIVIDEND_DATE") or "")[:10]
        plan = str(dr.get("PLAN_EXPLAIN") or "")
        period = str(dr.get("ASSIGN_PERIOD") or "")
        if not ex_d or ex_d > today_str:
            continue

        hkd_amt, is_spec = _parse_hk_dividend_hkd(plan, cny_to_hkd, usd_to_hkd)
        if "特别" in period or "特別" in period:
            is_spec = True
        if hkd_amt <= 0:
            continue

        if ex_d >= ttm_start:
            if is_spec:
                ttm_spec_dps_hkd += hkd_amt
            else:
                ttm_reg_dps_hkd += hkd_amt

        m_yr = re.search(r"(20\d{2})", period)
        fy = m_yr.group(1) if m_yr else ex_d[:4]
        dps_by_fy[fy] += hkd_amt

    if ttm_reg_dps_hkd + ttm_spec_dps_hkd == 0 and item.get("em_dps_hkd", 0) > 0:
        ttm_reg_dps_hkd = item["em_dps_hkd"]

    ttm_total_dps_hkd = ttm_reg_dps_hkd + ttm_spec_dps_hkd
    reg_div_yield = (ttm_reg_dps_hkd / item["price"]) * 100.0 if item["price"] > 0 else 0.0
    spec_div_yield = (ttm_spec_dps_hkd / item["price"]) * 100.0 if item["price"] > 0 else 0.0
    gross_div_yield = reg_div_yield + spec_div_yield

    div_10y = [{"year": y, "dps": round(dps_by_fy.get(y, 0.0), 4)} for y in target_years_10y]
    div_5y = div_10y[-5:]
    div_years_paid = sum(1 for x in div_5y if x["dps"] > 0)
    div_years_paid_10y = sum(1 for x in div_10y if x["dps"] > 0)
    dps_vals = [x["dps"] for x in div_5y]
    dps_vals_10y = [x["dps"] for x in div_10y]
    div_cuts = sum(1 for i in range(1, len(dps_vals)) if dps_vals[i - 1] > 0 and dps_vals[i] < dps_vals[i - 1] * 0.95)
    div_grows = sum(1 for i in range(1, len(dps_vals)) if dps_vals[i] > dps_vals[i - 1] * 1.02)
    dps_cagr = _compute_cagr([v for v in dps_vals if v > 0]) if div_years_paid >= 3 else None
    dps_cagr_10y = _compute_cagr([v for v in dps_vals_10y if v > 0]) if div_years_paid_10y >= 6 else None

    payout_ratio_raw = _safe_float(latest_ann.get("DIVI_RATIO"))
    # EastMoney HK DIVI_RATIO is always a decimal ratio (e.g. 0.511 = 51.1%, 3.5 = 350%); <=0 indicates loss-making/no payout
    payout_ratio = round(payout_ratio_raw * 100.0, 1) if (payout_ratio_raw is not None and payout_ratio_raw > 0) else None

    # 4. Cash Flow Statement: fetch annuals (001) separately so we ALWAYS get full 4-year history, plus recent interims for TTM
    cf_ann_rows = _fetch_hk_dc(session, "RPT_HKF10_FN_CASHFLOW_PC", f'(SECUCODE="{secucode}")(DATE_TYPE_CODE="001")', page_size=260, sort_col="REPORT_DATE")
    cf_recent_rows = _fetch_hk_dc(session, "RPT_HKF10_FN_CASHFLOW_PC", f'(SECUCODE="{secucode}")', page_size=200, sort_col="REPORT_DATE")
    cf_ann_map = _pivot_hk_statement(cf_ann_rows)
    cf_all_map = _pivot_hk_statement(cf_recent_rows + cf_ann_rows)

    ann_dates = sorted(cf_ann_map.keys(), reverse=True)[:4]
    ocf_3y_list: list[float] = []
    fcf_3y_list: list[float] = []
    fcf_history: list[dict[str, Any]] = []

    def _extract_cf_metrics(d: dict[str, float]) -> tuple[float | None, float, float, float, float]:
        ocf = d.get("经营业务现金净额")
        capex = abs(d.get("购建固定资产", 0.0)) + abs(d.get("购建无形资产及其他资产", 0.0))
        buyback = abs(d.get("回购股份", 0.0))
        issuance = max(0.0, d.get("发行股份", 0.0))
        div_paid = abs(d.get("已付股息(融资)", 0.0))
        return ocf, capex, buyback, issuance, div_paid

    for dt in reversed(ann_dates):
        ocf, capex, _, _, _ = _extract_cf_metrics(cf_ann_map[dt])
        if ocf is not None:
            fcf = ocf - capex
            ocf_3y_list.append(ocf)
            fcf_3y_list.append(fcf)
            fcf_history.append({"year": dt[:4], "ocf": round(ocf / 1e8, 2), "fcf": round(fcf / 1e8, 2), "capex": round(capex / 1e8, 2)})

    capex_trend_down = False
    if len(fcf_history) >= 3:
        capexes = [h["capex"] for h in fcf_history]
        if max(capexes[:-1]) > 0 and capexes[-1] < max(capexes[:-1]) * 0.85:
            capex_trend_down = True

    ocf_ttm = _safe_float(latest_ann.get("NETCASH_OPERATE"))
    capex_ttm = None
    fcf_ttm = None
    buyback_cf_ttm_cny = 0.0
    issuance_ttm_cny = 0.0
    div_paid_ttm_cny = 0.0

    if ann_dates:
        lat_ann_dt = ann_dates[0]
        ocf_a, cap_a, bb_a, iss_a, div_a = _extract_cf_metrics(cf_ann_map[lat_ann_dt])
        ocf_ttm, capex_ttm = ocf_a, cap_a
        buyback_cf_ttm_cny, issuance_ttm_cny, div_paid_ttm_cny = bb_a, iss_a, div_a

        # Check ALL interim/Q3 dates newer than latest annual (handles Q3 omitting Capex/Div while H1 discloses them!)
        newer_dates = [d for d in sorted(cf_all_map.keys(), reverse=True) if d > lat_ann_dt]
        ocf_updated = False
        cap_updated = False
        bb_updated = False
        iss_updated = False
        div_updated = False
        for d_cur in newer_dates:
            d_prev = f"{int(d_cur[:4]) - 1}{d_cur[4:]}"
            if d_prev not in cf_all_map:
                continue
            ocf_c, cap_c, bb_c, iss_c, div_c = _extract_cf_metrics(cf_all_map[d_cur])
            ocf_p, cap_p, bb_p, iss_p, div_p = _extract_cf_metrics(cf_all_map[d_prev])
            if not ocf_updated and ocf_a is not None and ocf_c is not None and ocf_p is not None:
                ocf_ttm = ocf_a + ocf_c - ocf_p
                ocf_updated = True
            if not cap_updated and cap_c > 0 and cap_p > 0:
                capex_ttm = max(0.0, cap_a + cap_c - cap_p)
                cap_updated = True
            if not bb_updated and bb_c > 0 and bb_p > 0:
                buyback_cf_ttm_cny = max(0.0, bb_a + bb_c - bb_p)
                bb_updated = True
            if not iss_updated and iss_c > 0 and iss_p > 0:
                issuance_ttm_cny = max(0.0, iss_a + iss_c - iss_p)
                iss_updated = True
            if not div_updated and div_c > 0 and div_p > 0:
                div_paid_ttm_cny = max(0.0, div_a + div_c - div_p)
                div_updated = True

        if ocf_ttm is not None and capex_ttm is not None:
            fcf_ttm = ocf_ttm - capex_ttm

    # Prefer LIVE 365-day HKEX daily repurchase disclosures (RPT_HK_BUYBACK) for exact rolling TTM buybacks.
    # Compute TRUE NET SHARE REDUCTION (真实净缩股率) whenever HKEX share-count history is verifiable,
    # which automatically deducts zero-cash employee RSU/option dilution AND removes high-price-buyback / low-mcap distortion.
    db_info = daily_buybacks.get(code) if daily_buybacks is not None else None
    if daily_buybacks is not None:
        gross_buyback_hkd = db_info["amt_hkd"] if db_info else 0.0
        buyback_ttm_cny = gross_buyback_hkd / cny_to_hkd if cny_to_hkd > 0 else 0.0
    else:
        buyback_ttm_cny = buyback_cf_ttm_cny
        gross_buyback_hkd = buyback_ttm_cny * cny_to_hkd

    # For HK banks/insurers, IFRS "发行股份" commonly includes perpetual AT1 capital securities, not common equity dilution
    effective_issuance_cny = 0.0 if fin_flag else issuance_ttm_cny
    net_buyback_hkd = max(0.0, gross_buyback_hkd - (effective_issuance_cny * cny_to_hkd))
    gross_buyback_yield = (gross_buyback_hkd / item["market_cap"]) * 100.0 if item["market_cap"] > 0 else 0.0
    cash_net_buyback_yield = (net_buyback_hkd / item["market_cap"]) * 100.0 if item["market_cap"] > 0 else 0.0
    dilution_ratio = ((effective_issuance_cny * cny_to_hkd) / item["market_cap"]) * 100.0 if (effective_issuance_cny > 0 and item["market_cap"] > 0) else 0.0

    net_buyback_yield = cash_net_buyback_yield
    buyback_note = ""
    if db_info and db_info["amt_hkd"] > 0:
        sh_now = item.get("total_shares") or (item["market_cap"] / item["price"] if item["price"] > 0 else 0.0)
        hk_sh_now = item.get("hk_shares") or sh_now
        repo_num = db_info.get("repo_num", 0.0)
        gross_share_yield = (repo_num / sh_now * 100.0) if (repo_num > 0 and sh_now > 0) else cash_net_buyback_yield
        first_dt_str = db_info.get("first_date") or ""
        last_dt_str = db_info.get("latest_date") or ""
        sh_start = db_info.get("first_implied_shares", 0.0)
        sh_end = db_info.get("last_implied_shares", 0.0)
        currs = db_info.get("currencies") or set()
        amt_yi = gross_buyback_hkd / 1e8

        age_first = 0
        if first_dt_str:
            try:
                age_first = (as_of - datetime.strptime(first_dt_str, "%Y-%m-%d")).days
            except ValueError:
                age_first = 0

        is_single_class = sh_now > 0 and hk_sh_now > 0 and abs(sh_now - hk_sh_now) / sh_now < 0.01
        is_wvr_hk = (not is_single_class) and ("-W" in item["name"] or "-SW" in item["name"]) and ("CNY" not in currs) and hk_sh_now > 0 and sh_now > 0

        used_net_sh = False
        if is_single_class and sh_start > 0 and sh_end > 0 and abs(sh_end - sh_now) / sh_now < 0.04 and age_first >= 60:
            net_sh_red = max(0.0, (sh_start - sh_now) / sh_start * 100.0)
            if net_sh_red <= gross_share_yield * 1.15 + 0.25:
                net_buyback_yield = min(net_sh_red, gross_share_yield)
                used_net_sh = True
        elif is_wvr_hk and sh_start > 0 and sh_end > 0 and abs(sh_end - hk_sh_now) / hk_sh_now < 0.05 and age_first >= 60 and db_info.get("days", 0) >= 5:
            net_sh_red = max(0.0, (sh_start - hk_sh_now) / sh_now * 100.0)
            if net_sh_red <= gross_share_yield * 1.15 + 0.25:
                net_buyback_yield = min(net_sh_red, gross_share_yield)
                used_net_sh = True

        if not used_net_sh:
            # A+H dual-listed or very recent (<60d) buybacks pending cancellation: cap by gross_share_yield to remove price/A-H mismatch
            net_buyback_yield = min(cash_net_buyback_yield, gross_share_yield)

        if used_net_sh:
            buyback_note = f"近1年回购{amt_yi:.1f}亿港元(毛缩股{gross_share_yield:.2f}%)，扣RSU/增发后真实净缩股{net_buyback_yield:.2f}% · 末次回购{last_dt_str}"
        else:
            buyback_note = f"近1年回购{amt_yi:.1f}亿港元(毛缩股{gross_share_yield:.2f}%)，计入净回购{net_buyback_yield:.2f}% · 末次回购{last_dt_str}"
    elif ("-S" in item["name"] or "-SW" in item["name"]) and buyback_cf_ttm_cny > 0:
        buyback_note = "美股二次上市(-S/-SW)，美股回购不在联交所逐日披露，暂不计入TTM净缩股"

    # Dual-channel after-tax Shareholder Returns (Buybacks are 0% tax in BOTH channels!)
    # Stock Connect (港股通)
    sc_reg_div_yield = reg_div_yield * (1.0 - sc_tax_rate)
    sc_tot_div_yield = gross_div_yield * (1.0 - sc_tax_rate)
    sc_sr_regular = sc_reg_div_yield + net_buyback_yield
    sc_sr_total = sc_tot_div_yield + net_buyback_yield

    # HK Local Account (香港本地证券账户)
    hk_reg_div_yield = reg_div_yield * (1.0 - hk_tax_rate)
    hk_tot_div_yield = gross_div_yield * (1.0 - hk_tax_rate)
    hk_sr_regular = hk_reg_div_yield + net_buyback_yield
    hk_sr_total = hk_tot_div_yield + net_buyback_yield

    # Pre-tax
    pretax_sr_regular = reg_div_yield + net_buyback_yield
    pretax_sr_total = gross_div_yield + net_buyback_yield

    # 5. Balance Sheet (non-financial interest-bearing debt, cash, contract liabilities)
    interest_debt_ratio = None
    net_debt_to_equity = None
    cash_to_short_debt = None
    contract_liab_ratio = None
    goodwill_ratio = None

    if not fin_flag:
        bs_rows = _fetch_hk_dc(session, "RPT_HKF10_FN_BALANCE_PC", f'(SECUCODE="{secucode}")', page_size=140, sort_col="REPORT_DATE")
        bs_map = _pivot_hk_statement(bs_rows)
        if bs_map:
            lat_bs = bs_map[sorted(bs_map.keys(), reverse=True)[0]]
            tot_assets = lat_bs.get("总资产") or _safe_float(latest_any.get("TOTAL_ASSETS"))
            tot_liab = lat_bs.get("总负债") or _safe_float(latest_any.get("TOTAL_LIABILITIES"))
            tot_eq = (tot_assets - tot_liab) if (tot_assets and tot_liab is not None) else _safe_float(latest_any.get("TOTAL_PARENT_EQUITY"))

            cash = (lat_bs.get("现金及等价物", 0.0) or 0.0) + (lat_bs.get("短期存款", 0.0) or 0.0)
            short_debt = (
                (lat_bs.get("短期贷款", 0.0) or 0.0)
                + (lat_bs.get("融资租赁负债(流动)", 0.0) or 0.0)
                + (lat_bs.get("一年内到期长期负债", 0.0) or 0.0)
            )
            long_debt = (
                (lat_bs.get("长期贷款", 0.0) or 0.0)
                + (lat_bs.get("应付票据(非流动)", 0.0) or 0.0)
                + (lat_bs.get("应付债券", 0.0) or 0.0)
                + (lat_bs.get("融资租赁负债(非流动)", 0.0) or 0.0)
                + (lat_bs.get("可换股债券", 0.0) or 0.0)
            )
            interest_debt = short_debt + long_debt
            contract_liab = (lat_bs.get("合同负债", 0.0) or 0.0) + (lat_bs.get("预收款项", 0.0) or 0.0)
            goodwill = lat_bs.get("商誉", 0.0) or 0.0

            if tot_assets and tot_assets > 0:
                if debt_asset_ratio is None and tot_liab is not None:
                    debt_asset_ratio = round(tot_liab / tot_assets * 100.0, 2)
                interest_debt_ratio = round(interest_debt / tot_assets * 100.0, 2)
                contract_liab_ratio = round(contract_liab / tot_assets * 100.0, 2)
            if tot_eq and tot_eq > 0:
                net_debt_to_equity = round((interest_debt - cash) / tot_eq * 100.0, 2)
                goodwill_ratio = round(goodwill / tot_eq * 100.0, 2)
            cash_to_short_debt = round(cash / short_debt, 2) if short_debt > 0 else 9.99

    # 6. Return coverage & OCF/NP (all in CNY -> currency cancels out cleanly; 50% TTM + 50% 3Y avg FCF)
    implied_div_cny = (item["market_cap"] / cny_to_hkd) * (gross_div_yield / 100.0)
    est_div_cny = max(div_paid_ttm_cny, implied_div_cny)
    tot_return_cash_cny = est_div_cny + buyback_ttm_cny
    fcf_3y_avg = (sum(fcf_3y_list[-3:]) / len(fcf_3y_list[-3:])) if fcf_3y_list else None
    fcf_blended = None
    if fcf_ttm is not None and fcf_3y_avg is not None:
        fcf_blended = 0.5 * fcf_ttm + 0.5 * fcf_3y_avg
    elif fcf_ttm is not None:
        fcf_blended = fcf_ttm
    elif fcf_3y_avg is not None:
        fcf_blended = fcf_3y_avg

    fcf_coverage = None
    if not fin_flag and fcf_blended is not None and tot_return_cash_cny > 0:
        fcf_coverage = round(min(20.0, max(-20.0, fcf_blended / tot_return_cash_cny)), 2)

    np_3y_list = [v for v in np_series[-3:] if v is not None]
    ocf_to_np_3y = None
    if not fin_flag and ocf_3y_list and np_3y_list:
        n_min = min(len(ocf_3y_list), len(np_3y_list))
        sum_np = sum(np_3y_list[-n_min:])
        if sum_np > 0:
            ocf_to_np_3y = round(sum(ocf_3y_list[-n_min:]) / sum_np, 2)

    fcf_positive_years = sum(1 for f in fcf_3y_list[-3:] if f > 0)

    # 7. Historical 5-year yield percentile (unadjusted prices vs annual DPS; includes net buyback in current yield)
    monthly_prices = _fetch_hk_monthly_prices(session, code, limit=60)
    hist_yield_percentile = None
    if monthly_prices and (ttm_total_dps_hkd > 0 or net_buyback_yield > 0):
        yields_hist = []
        n_p = len(monthly_prices)
        for idx, p in enumerate(monthly_prices):
            if p <= 0:
                continue
            yr_idx = min(4, int(idx / max(1, n_p / 5)))
            yr_dps = dps_vals[yr_idx] if dps_vals[yr_idx] > 0 else ttm_total_dps_hkd
            yields_hist.append(yr_dps / p * 100.0)
        if len(yields_hist) >= 12:
            below = sum(1 for y in yields_hist if y <= pretax_sr_regular)
            hist_yield_percentile = round(below / len(yields_hist) * 100.0, 1)

    bb10 = fetch_hk_buyback_10y(
        session,
        secucode,
        item["market_cap"],
        item["price"],
        item.get("total_shares"),
        macro,
        as_of,
        cf_ann_map=cf_ann_map,
        annuals=annuals,
        ttm_fallback_amt_hkd=(buyback_cf_ttm_cny * cny_to_hkd) if (gross_buyback_hkd <= 0 and buyback_cf_ttm_cny > 0) else 0.0,
    )

    return {
        **item,
        **bb10,
        "org_code": org_code,
        "org_name": org_name,
        "reg_place": reg_place,
        "top_holder_name": top_holder_name,
        "top_holder_pct": top_holder_pct,
        "holder_report_date": holder_report_date,
        "_tied_holders": tied_holders,
        "tax_tier": tax_tier,
        "tax_label": tax_label,
        "sc_tax_rate": round(sc_tax_rate * 100.0, 1),
        "hk_tax_rate": round(hk_tax_rate * 100.0, 1),
        "is_financial": fin_flag,
        "is_cyclical": _is_cyclical(item["industry"]),
        "report_date": str(latest_any.get("REPORT_DATE") or "")[:10],
        "ttm_regular_dps": round(ttm_reg_dps_hkd, 4),
        "ttm_special_dps": round(ttm_spec_dps_hkd, 4),
        "ttm_total_dps": round(ttm_total_dps_hkd, 4),
        "div_yield_ttm": round(gross_div_yield, 2),
        "regular_div_yield_ttm": round(reg_div_yield, 2),
        "special_div_yield_ttm": round(spec_div_yield, 2),
        "gross_buyback_hkd": round(gross_buyback_hkd, 2),
        "net_buyback_hkd": round(net_buyback_hkd, 2),
        "gross_buyback_yield_ttm": round(gross_buyback_yield, 2),
        "buyback_yield_ttm": round(net_buyback_yield, 2),
        "buyback_note": buyback_note,
        # Pre-tax & dual-channel after-tax yields
        "shareholder_return_pretax": round(pretax_sr_total, 2),
        "shareholder_return_pretax_regular": round(pretax_sr_regular, 2),
        "shareholder_return_sc": round(sc_sr_total, 2),             # 港股通税后
        "shareholder_return_sc_regular": round(sc_sr_regular, 2),
        "shareholder_return_hk": round(hk_sr_total, 2),             # 香港账户税后
        "shareholder_return_hk_regular": round(hk_sr_regular, 2),
        "div_yield_sc": round(sc_tot_div_yield, 2),
        "div_yield_hk": round(hk_tot_div_yield, 2),
        # Default primary field (HK account after-tax; UI & scorer support both SC and HK seamlessly)
        "shareholder_return_ttm": round(hk_sr_total, 2),
        "shareholder_return_regular": round(hk_sr_regular, 2),
        "rev_cagr_5y": rev_cagr,
        "np_cagr_5y": np_cagr,
        "knp_cagr_5y": np_cagr,
        "rev_yoy_latest": round(latest_rev_yoy, 2) if latest_rev_yoy is not None else None,
        "np_yoy_latest": round(latest_np_yoy, 2) if latest_np_yoy is not None else None,
        "knp_yoy_latest": round(latest_np_yoy, 2) if latest_np_yoy is not None else None,
        "roe_latest": round(roe_latest, 2) if roe_latest is not None else None,
        "roe_3y_avg": roe_3y_avg,
        "roic_latest": round(roic_latest, 2) if roic_latest is not None else None,
        "roic_3y_avg": roic_3y_avg,
        "debt_asset_ratio": round(debt_asset_ratio, 2) if debt_asset_ratio is not None else None,
        "interest_debt_ratio": interest_debt_ratio,
        "net_debt_to_equity": net_debt_to_equity,
        "cash_to_short_debt": cash_to_short_debt,
        "contract_liab_ratio": contract_liab_ratio,
        "goodwill_ratio": goodwill_ratio,
        "ocf_ttm_b": round(ocf_ttm / 1e8, 2) if ocf_ttm is not None else None,     # 亿元(RMB口径)
        "fcf_ttm_b": round(fcf_ttm / 1e8, 2) if fcf_ttm is not None else None,
        "fcf_3y_avg_b": round(fcf_3y_avg / 1e8, 2) if fcf_3y_avg is not None else None,
        "capex_ttm_b": round(capex_ttm / 1e8, 2) if capex_ttm is not None else None,
        "fcf_coverage": fcf_coverage,
        "ocf_to_np_3y": ocf_to_np_3y,
        "fcf_positive_years": fcf_positive_years,
        "fcf_history": fcf_history,
        "capex_trend_down": capex_trend_down,
        "div_10y": div_10y,
        "div_5y": div_5y,
        "div_years_paid": div_years_paid,
        "div_years_paid_10y": div_years_paid_10y,
        "div_cuts_5y": div_cuts,
        "div_grows_5y": div_grows,
        "dps_cagr_5y": dps_cagr,
        "dps_cagr_10y": dps_cagr_10y,
        "payout_ratio": payout_ratio,
        "hist_yield_percentile": hist_yield_percentile,
        "profit_cv_5y": profit_cv,
        "profit_at_peak": profit_at_peak,
        "dilution_ratio": round(dilution_ratio, 2),
        "fin_metrics": {},
        "company_profile": company_profile,
        "gross_margin": gm_growth["gross_margin"],
        "net_margin": gm_growth["net_margin"],
        "latest_q_label": gm_growth["latest_q_label"],
        "latest_q_rev_yoy": gm_growth["latest_q_rev_yoy"],
        "latest_q_np_yoy": gm_growth["latest_q_np_yoy"],
        "ttm_rev_yoy": gm_growth["ttm_rev_yoy"],
        "ttm_np_yoy": gm_growth["ttm_np_yoy"],
    }


def collect_hk_dataset(macro: dict[str, Any], as_of: datetime | None = None) -> dict[str, Any]:
    """Run full HK Main Board scan (SC + non-SC) + 365d live HKEX buybacks -> pre-screen -> deep fundamental collection."""
    as_of = as_of or datetime.now()
    t0 = time.time()
    session = _build_session()

    spot, sc_universe_count = fetch_hk_full_market_spot(session)
    daily_buybacks = fetch_hk_batch_ttm_buybacks(session, macro, as_of)
    spot_list = list(spot.values())

    for x in spot_list:
        bb_hkd = (daily_buybacks.get(x["code"]) or {}).get("amt_hkd", 0.0)
        x["_est_bb_y"] = (bb_hkd / x["market_cap"] * 100.0) if x["market_cap"] > 0 else 0.0

    # 1. Stock Connect deep candidates (up to HK_DEEP_CANDIDATES = 210, preserving full SC Top 50 quality)
    sc_list = [x for x in spot_list if x["is_stock_connect"] and x["market_cap"] >= config.HK_MIN_MCAP_HKD]
    sc_by_div = sorted(
        [x for x in sc_list if (x.get("gtimg_div_yield") or 0) <= 25.0],
        key=lambda x: (x.get("gtimg_div_yield") or 0.0) + x["_est_bb_y"],
        reverse=True,
    )
    sc_by_bb = sorted([x for x in sc_list if x["_est_bb_y"] >= 0.3], key=lambda x: x["_est_bb_y"], reverse=True)
    sc_by_mcap = sorted(sc_list, key=lambda x: x["market_cap"], reverse=True)

    sc_cand_map: dict[str, dict[str, Any]] = {}
    for x in sc_by_div[:130]:
        sc_cand_map[x["code"]] = x
    for x in sc_by_bb[:45]:
        sc_cand_map[x["code"]] = x
    for x in sc_by_mcap[:100]:
        sc_cand_map[x["code"]] = x
        if len(sc_cand_map) >= config.HK_DEEP_CANDIDATES:
            break

    # 2. Non-Stock-Connect Main Board candidates (prioritized) + 30-50亿 SC fallback (up to HK_DEEP_CANDIDATES_NON_SC = 110)
    non_sc_list = [x for x in spot_list if not x["is_stock_connect"]]
    nsc_by_div = sorted(
        [x for x in non_sc_list if (x.get("gtimg_div_yield") or 0) <= 25.0 and ((x.get("gtimg_div_yield") or 0.0) + x["_est_bb_y"]) > 0],
        key=lambda x: (x.get("gtimg_div_yield") or 0.0) + x["_est_bb_y"],
        reverse=True,
    )
    nsc_by_bb = sorted([x for x in non_sc_list if x["_est_bb_y"] >= 0.3], key=lambda x: x["_est_bb_y"], reverse=True)
    nsc_by_mcap = sorted(non_sc_list, key=lambda x: x["market_cap"], reverse=True)

    non_sc_cand_map: dict[str, dict[str, Any]] = {}
    for x in nsc_by_div[:80]:
        non_sc_cand_map[x["code"]] = x
    for x in nsc_by_bb[:25]:
        non_sc_cand_map[x["code"]] = x
    for x in nsc_by_mcap[:40]:
        if len(non_sc_cand_map) >= config.HK_DEEP_CANDIDATES_NON_SC:
            break
        non_sc_cand_map[x["code"]] = x

    # If capacity remains under HK_DEEP_CANDIDATES_NON_SC, include 30-50亿 SC high-yield/buyback stocks
    if len(non_sc_cand_map) < config.HK_DEEP_CANDIDATES_NON_SC:
        sc_small = [
            x for x in spot_list
            if x["is_stock_connect"] and x["code"] not in sc_cand_map and (x.get("gtimg_div_yield") or 0) <= 25.0
            and ((x.get("gtimg_div_yield") or 0.0) + x["_est_bb_y"]) > 0
        ]
        sc_small.sort(key=lambda x: (x.get("gtimg_div_yield") or 0.0) + x["_est_bb_y"], reverse=True)
        for x in sc_small:
            if len(non_sc_cand_map) >= config.HK_DEEP_CANDIDATES_NON_SC:
                break
            non_sc_cand_map[x["code"]] = x

    cand_map = {**sc_cand_map, **non_sc_cand_map}
    pre_candidates = list(cand_map.values())
    logger.info(
        "HK deep candidates: total=%d (SC=%d, non-SC/extra=%d) from full Main Board=%d",
        len(pre_candidates), len(sc_cand_map), len(non_sc_cand_map), len(spot_list),
    )

    def _full_one(base: dict[str, Any]) -> dict[str, Any]:
        s1 = _fetch_stage1_indicator(session, base)
        return fetch_hk_deep_detail(session, s1, macro, as_of, daily_buybacks=daily_buybacks)

    detailed: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        futs = {pool.submit(_full_one, c): c["code"] for c in pre_candidates}
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res["shareholder_return_pretax"] <= 25.0:
                    detailed.append(res)
            except Exception as exc:
                logger.warning("HK deep fetch failed for %s: %s", futs[fut], exc)

    # Batch cross-reference A+H ORG_CODE for official actual controllers + fetch main revenue breakdown
    a_xref = fetch_hk_a_crossref_batch(session, [x.get("org_code", "") for x in detailed])
    mainop_map = fetch_hk_mainop_batch(session, detailed)
    for rec in detailed:
        tied = rec.pop("_tied_holders", [])
        xr = a_xref.get(rec.get("org_code", "")) or {}
        own_type, ctrl_label = classify_ownership(
            market="HK",
            code=rec["code"],
            actual_controller=xr.get("actual_holder"),
            controlling_holder=xr.get("controlling_holder"),
            top_holder_name=rec.get("top_holder_name"),
            top_holder_pct=rec.get("top_holder_pct"),
            reg_place=rec.get("reg_place"),
            tied_holders=tied,
        )
        rec["ownership_type"] = own_type
        rec["actual_controller"] = ctrl_label
        rb_period, rb_segs = mainop_map.get(rec["code"], ("", []))
        rec["rev_breakdown_period"] = rb_period
        rec["rev_breakdown"] = rb_segs

    sc_deep_cnt = sum(1 for x in detailed if x.get("is_stock_connect"))
    logger.info(
        "HK deep collection finished: %d stocks (SC=%d, non-SC=%d) in %.1fs (holder=%d, mainop=%d)",
        len(detailed), sc_deep_cnt, len(detailed) - sc_deep_cnt, time.time() - t0,
        sum(1 for x in detailed if x.get("top_holder_pct") is not None),
        sum(1 for x in detailed if x.get("rev_breakdown")),
    )
    return {
        "universe_count": sc_universe_count,
        "all_universe_count": len(spot_list),
        "deep_analyzed_count": sc_deep_cnt,
        "all_deep_analyzed_count": len(detailed),
        "candidates": detailed,
    }
