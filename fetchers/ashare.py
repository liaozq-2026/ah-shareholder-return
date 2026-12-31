"""A-Share market data collector using free EastMoney public endpoints."""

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
from fetchers.fundamentals import clean_company_profile, compute_growth_and_margins, fetch_ashare_mainop_batch
from fetchers.ownership import fetch_ashare_ownership_batch
from fetchers.quotes import fetch_ashare_quotes_gtimg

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
        return f if f == f else default  # guard NaN
    except (ValueError, TypeError):
        return default


def _to_secucode(code: str) -> str:
    if code.startswith("6"):
        return f"{code}.SH"
    if code.startswith(("0", "3")):
        return f"{code}.SZ"
    return f"{code}.BJ"


def _to_secid(code: str) -> str:
    if code.startswith("6"):
        return f"1.{code}"
    return f"0.{code}"


def is_financial_industry(industry: str, org_type: str = "") -> bool:
    txt = f"{industry} {org_type}"
    return any(kw in txt for kw in config.FINANCIAL_INDUSTRY_KEYWORDS)


def is_cyclical_industry(industry: str) -> bool:
    return any(kw in (industry or "") for kw in config.CYCLICAL_INDUSTRY_KEYWORDS)


def fetch_ashare_spot_for_codes(codes: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch live A-share prices, market caps, turnovers, valuations via qt.gtimg.cn."""
    raw = fetch_ashare_quotes_gtimg(codes)
    stocks: dict[str, dict[str, Any]] = {}
    for code, q in raw.items():
        if q["market_cap"] < config.A_SHARE_MIN_MCAP_RMB or q["turnover"] < config.A_SHARE_MIN_TURNOVER_RMB:
            continue
        stocks[code] = {
            **q,
            "secucode": _to_secucode(code),
            "market": "A",
            "industry": "其他",
        }
    logger.info("A-share investable universe (>=50亿 & 活跃, 有分红/回购记录): %d stocks", len(stocks))
    return stocks


def fetch_ashare_batch_ttm_dividends(
    session: requests.Session, as_of: datetime
) -> dict[str, dict[str, Any]]:
    """Batch-fetch all A-share dividends ex-dividend within the last 365 days."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    start_str = (as_of - timedelta(days=365)).strftime("%Y-%m-%d")
    end_str = as_of.strftime("%Y-%m-%d")

    per_stock: dict[str, list[dict[str, Any]]] = defaultdict(list)
    page = 1
    while page <= 30:
        params = {
            "reportName": "RPT_SHAREBONUS_DET",
            "columns": "SECURITY_CODE,REPORT_DATE,EX_DIVIDEND_DATE,PRETAX_BONUS_RMB,BONUS_RATIO,IT_RATIO,ASSIGN_PROGRESS,IMPL_PLAN_PROFILE",
            "pageSize": "500",
            "pageNumber": str(page),
            "filter": f"(EX_DIVIDEND_DATE>='{start_str}')(EX_DIVIDEND_DATE<='{end_str}')",
            "sortColumns": "EX_DIVIDEND_DATE",
            "sortTypes": "-1",
        }
        r = session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        r.raise_for_status()
        res = r.json().get("result") or {}
        rows = res.get("data") or []
        if not rows:
            break
        for row in rows:
            code = str(row.get("SECURITY_CODE") or "")
            dps_10 = _safe_float(row.get("PRETAX_BONUS_RMB"), 0.0) or 0.0
            if not code or dps_10 <= 0:
                continue
            profile = str(row.get("IMPL_PLAN_PROFILE") or "")
            per_stock[code].append({
                "ex_date": str(row.get("EX_DIVIDEND_DATE") or "")[:10],
                "report_date": str(row.get("REPORT_DATE") or "")[:10],
                "dps": dps_10 / 10.0,
                "bonus_share_ratio": ((_safe_float(row.get("BONUS_RATIO"), 0.0) or 0.0) + (_safe_float(row.get("IT_RATIO"), 0.0) or 0.0)) / 10.0,
                "is_special": "特别" in profile,
                "profile": profile,
            })
        pages = int(res.get("pages") or 1)
        if page >= pages:
            break
        page += 1

    # Aggregate split-adjusted TTM DPS per stock (regular vs special)
    summary: dict[str, dict[str, Any]] = {}
    for code, events in per_stock.items():
        # Sort chronological so later stock-splits dilute earlier DPS on a per-current-share basis
        events.sort(key=lambda x: x["ex_date"])
        cum_factor = 1.0
        reg_dps = 0.0
        spec_dps = 0.0
        # Traverse from latest to earliest to apply subsequent split dilution
        for ev in reversed(events):
            adj_dps = ev["dps"] / cum_factor
            if ev["is_special"]:
                spec_dps += adj_dps
            else:
                reg_dps += adj_dps
            if ev["bonus_share_ratio"] > 0:
                cum_factor *= (1.0 + ev["bonus_share_ratio"])
        summary[code] = {
            "ttm_regular_dps": round(reg_dps, 5),
            "ttm_special_dps": round(spec_dps, 5),
            "ttm_total_dps": round(reg_dps + spec_dps, 5),
            "ttm_div_count": len(events),
        }

    logger.info("A-share batch TTM dividends loaded for %d stocks", len(summary))
    return summary


def _classify_buyback_objective(text: str) -> tuple[bool, str]:
    """Return (is_true_cancel, label) for an A-share repurchase plan objective."""
    if not text:
        return False, "未披露用途"

    # Strip boilerplate fallback clause ("如未能在规定期限内使用/转让，未使用的部分将依法予以注销")
    cleaned = re.sub(r"(?:如|若)[^。；;]{0,50}?(?:未能|未在|期限届满)[^。；;]{0,60}?注销", "", text)

    has_cancel = bool(re.search(r"减少[^，。,；;]{0,6}注册资本", cleaned)) or ("依法注销" in cleaned) or ("全部用于注销" in cleaned) or ("予以注销" in cleaned)
    has_incentive = any(k in cleaned for k in ("股权激励", "员工持股", "可转债", "转换公司可转债"))
    has_mv_maint = "维护公司价值及股东权益" in cleaned and "出售" in cleaned

    if has_cancel and not has_incentive and not has_mv_maint:
        return True, "注销减少注册资本"
    if has_cancel and has_incentive:
        # Mixed purpose (e.g., partly cancellation, partly employee incentive): conservative 50% credit handled separately
        return True, "部分注销/混合用途"
    if has_mv_maint:
        return False, "市值维护(拟择机出售)"
    if has_incentive:
        return False, "股权激励/员工持股"
    if "注销" in cleaned:
        return True, "注销用途"
    return False, "其他用途"


def fetch_ashare_batch_buybacks(
    session: requests.Session, as_of: datetime
) -> dict[str, dict[str, Any]]:
    """Batch-fetch A-share executed buybacks updated within the last 15 months, separating true cancellation."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    cutoff_str = (as_of - timedelta(days=400)).strftime("%Y-%m-%d")
    ttm_cutoff_dt = as_of - timedelta(days=365)

    per_stock: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "cancel_buyback_rmb": 0.0,
        "other_buyback_rmb": 0.0,
        "planned_cancel_rmb": 0.0,
        "buyback_notes": [],
        "seen_codes": set(),
    })

    page = 1
    while page <= 25:
        params = {
            "reportName": "RPTA_WEB_GETHGLIST_NEW",
            "columns": "DIM_SCODE,REPURCODE,REPURPROGRESS,REPURAMOUNT,REPURAMOUNTLOWER,REPURAMOUNTLIMIT,REPURSTARTDATE,REPURENDDATE,UPD,REPUROBJECTIVE",
            "pageSize": "500",
            "pageNumber": str(page),
            "filter": f"(UPD>='{cutoff_str}')",
            "sortColumns": "UPD",
            "sortTypes": "-1",
            "source": "WEB",
        }
        r = session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        r.raise_for_status()
        res = r.json().get("result") or {}
        rows = res.get("data") or []
        if not rows:
            break

        for row in rows:
            code = str(row.get("DIM_SCODE") or "")
            plan_id = str(row.get("REPURCODE") or "")
            prog = str(row.get("REPURPROGRESS") or "")
            if not code or plan_id in per_stock[code]["seen_codes"]:
                continue
            per_stock[code]["seen_codes"].add(plan_id)

            upd_str = str(row.get("UPD") or "")[:10]
            try:
                upd_dt = datetime.strptime(upd_str, "%Y-%m-%d")
            except ValueError:
                continue
            if upd_dt < ttm_cutoff_dt:
                continue

            obj = str(row.get("REPUROBJECTIVE") or "")
            is_cancel, label = _classify_buyback_objective(obj)
            executed = _safe_float(row.get("REPURAMOUNT"), 0.0) or 0.0
            plan_mid = (
                (_safe_float(row.get("REPURAMOUNTLOWER"), 0.0) or 0.0)
                + (_safe_float(row.get("REPURAMOUNTLIMIT"), 0.0) or 0.0)
            ) / 2.0

            # Annualize if plan duration > 14 months so multi-year cumulative executed doesn't distort TTM
            start_str = str(row.get("REPURSTARTDATE") or "")[:10]
            scale = 1.0
            if start_str:
                try:
                    span_days = max(1, (upd_dt - datetime.strptime(start_str, "%Y-%m-%d")).days)
                    if span_days > 420:
                        scale = 365.0 / span_days
                except ValueError:
                    pass

            if prog in ("004", "006") and executed > 0:
                amt = executed * scale
                if is_cancel:
                    credit = amt * (0.5 if "混合" in label else 1.0)
                    per_stock[code]["cancel_buyback_rmb"] += credit
                    if "混合" in label:
                        per_stock[code]["other_buyback_rmb"] += amt * 0.5
                else:
                    per_stock[code]["other_buyback_rmb"] += amt
                per_stock[code]["buyback_notes"].append(f"{label}({executed/1e8:.2f}亿)")
            elif prog in ("001", "002") and is_cancel and plan_mid > 0:
                per_stock[code]["planned_cancel_rmb"] += plan_mid

        pages = int(res.get("pages") or 1)
        if page >= pages:
            break
        page += 1

    # Clean internal set before returning
    result: dict[str, dict[str, Any]] = {}
    for code, info in per_stock.items():
        result[code] = {
            "cancel_buyback_rmb": round(info["cancel_buyback_rmb"], 2),
            "other_buyback_rmb": round(info["other_buyback_rmb"], 2),
            "planned_cancel_rmb": round(info["planned_cancel_rmb"], 2),
            "buyback_note": "；".join(info["buyback_notes"][:2]),
        }
    logger.info("A-share batch buybacks loaded for %d stocks", len(result))
    return result


def fetch_ashare_buyback_10y(
    session: requests.Session,
    code: str,
    market_cap: float,
    price: float,
    as_of: datetime,
    div_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch 10-year (2016..2025) + TTM true-cancellation buyback amount (亿元) and cancelled shares (万股) for an A-share."""
    target_years = [str(as_of.year - i) for i in range(10, 0, -1)]
    ttm_cutoff = as_of - timedelta(days=365)
    amt_by_yr: dict[str, float] = defaultdict(float)
    sh_by_yr: dict[str, float] = defaultdict(float)
    ttm_amt = 0.0
    ttm_sh = 0.0
    ytd_extra_amt = 0.0
    ytd_extra_sh = 0.0
    other_10y_amt = 0.0
    seen_codes: set[str] = set()

    try:
        r = session.get(
            "https://datacenter-web.eastmoney.com/api/data/v1/get",
            params={
                "reportName": "RPTA_WEB_GETHGLIST_NEW",
                "columns": "DIM_SCODE,REPURCODE,REPURPROGRESS,REPURAMOUNT,REPURNUM,REPURSTARTDATE,REPURENDDATE,UPD,REPUROBJECTIVE",
                "pageSize": "80",
                "pageNumber": "1",
                "filter": f'(DIM_SCODE="{code}")',
                "sortColumns": "UPD",
                "sortTypes": "-1",
                "source": "WEB",
            },
            timeout=config.REQUEST_TIMEOUT,
        )
        rows = ((r.json().get("result") or {}).get("data")) or []
    except Exception:
        rows = []

    for row in rows:
        plan_id = str(row.get("REPURCODE") or "")
        prog = str(row.get("REPURPROGRESS") or "")
        if not plan_id or plan_id in seen_codes or prog not in ("004", "006"):
            continue
        seen_codes.add(plan_id)

        executed = _safe_float(row.get("REPURAMOUNT"), 0.0) or 0.0
        repurnum = _safe_float(row.get("REPURNUM"), 0.0) or 0.0
        if executed <= 0 and repurnum <= 0:
            continue

        upd_str = str(row.get("UPD") or "")[:10]
        start_str = str(row.get("REPURSTARTDATE") or "")[:10]
        end_str = str(row.get("REPURENDDATE") or "")[:10]
        upd_dt = None
        start_dt = None
        end_dt = None
        for s_val, attr in ((upd_str, "u"), (start_str, "s"), (end_str, "e")):
            if len(s_val) == 10:
                try:
                    dt_v = datetime.strptime(s_val, "%Y-%m-%d")
                    if attr == "u":
                        upd_dt = dt_v
                    elif attr == "s":
                        start_dt = dt_v
                    else:
                        end_dt = dt_v
                except ValueError:
                    pass

        if upd_dt is None and end_dt is None and start_dt is None:
            continue
        # Guard against later administrative notice updates shifting old plans into recent years
        if upd_dt and end_dt and (start_dt is None or end_dt >= start_dt):
            exec_dt = min(upd_dt, end_dt)
        else:
            exec_dt = upd_dt or end_dt or start_dt
        if exec_dt is None or exec_dt > as_of + timedelta(days=5):
            continue

        obj = str(row.get("REPUROBJECTIVE") or "")
        is_cancel, label = _classify_buyback_objective(obj)
        weight = (0.5 if "混合" in label else 1.0) if is_cancel else 0.0

        cancel_amt_yi = executed * weight / 1e8
        cancel_sh_wan = repurnum * weight / 1e4
        other_amt_yi = executed * (1.0 - weight) / 1e8

        yr = str(exec_dt.year)
        in_10y = yr in target_years
        if in_10y:
            amt_by_yr[yr] += cancel_amt_yi
            sh_by_yr[yr] += cancel_sh_wan
            other_10y_amt += other_amt_yi
        elif exec_dt.year == as_of.year:
            ytd_extra_amt += cancel_amt_yi
            ytd_extra_sh += cancel_sh_wan
            other_10y_amt += other_amt_yi

        # TTM bucket (annualize multi-year plans > 420 days, matching fetch_ashare_batch_buybacks)
        if exec_dt >= ttm_cutoff:
            scale = 1.0
            if start_dt:
                span_days = max(1, (exec_dt - start_dt).days)
                if span_days > 420:
                    scale = 365.0 / span_days
            ttm_amt += cancel_amt_yi * scale
            ttm_sh += cancel_sh_wan * scale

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

    # Split-adjusted 10Y total share count change via RPT_F10_EH_EQUITY (earliest >= 2015-01-01 vs latest)
    shares_chg_10y_pct: float | None = None
    secucode = f"{code}.SH" if code.startswith(("6", "9")) else (f"{code}.BJ" if code.startswith(("8", "4", "92")) else f"{code}.SZ")
    try:
        r_old = session.get(
            "https://datacenter.eastmoney.com/securities/api/data/v1/get",
            params={
                "reportName": "RPT_F10_EH_EQUITY",
                "columns": "END_DATE,TOTAL_SHARES",
                "filter": f'(SECUCODE="{secucode}")(END_DATE>=\'2015-01-01\')',
                "pageSize": "1",
                "pageNumber": "1",
                "sortColumns": "END_DATE",
                "sortTypes": "1",
            },
            timeout=config.REQUEST_TIMEOUT,
        ).json()
        r_new = session.get(
            "https://datacenter.eastmoney.com/securities/api/data/v1/get",
            params={
                "reportName": "RPT_F10_EH_EQUITY",
                "columns": "END_DATE,TOTAL_SHARES",
                "filter": f'(SECUCODE="{secucode}")',
                "pageSize": "1",
                "pageNumber": "1",
                "sortColumns": "END_DATE",
                "sortTypes": "-1",
            },
            timeout=config.REQUEST_TIMEOUT,
        ).json()
        d_old = ((r_old.get("result") or {}).get("data")) or []
        d_new = ((r_new.get("result") or {}).get("data")) or []
        if d_old and d_new:
            dt_old_str = str(d_old[0].get("END_DATE") or "")[:10]
            sh_old = _safe_float(d_old[0].get("TOTAL_SHARES"))
            sh_new = _safe_float(d_new[0].get("TOTAL_SHARES"))
            if sh_old and sh_new and sh_old > 0 and len(dt_old_str) == 10 and int(dt_old_str[:4]) <= as_of.year - 6:
                ev_list = div_events
                if ev_list is None:
                    try:
                        dr_rows = _fetch_datacenter(
                            session,
                            "RPT_SHAREBONUS_DET",
                            f'(SECURITY_CODE="{code}")',
                            page_size=40,
                            sort_col="EX_DIVIDEND_DATE",
                        )
                        ev_list = []
                        for dr in dr_rows:
                            ex_d = str(dr.get("EX_DIVIDEND_DATE") or "")[:10]
                            sr = ((_safe_float(dr.get("BONUS_RATIO"), 0.0) or 0.0) + (_safe_float(dr.get("IT_RATIO"), 0.0) or 0.0)) / 10.0
                            if ex_d and sr > 0 and ex_d <= as_of.strftime("%Y-%m-%d"):
                                ev_list.append({"ex_date": ex_d, "split_ratio": sr})
                    except Exception:
                        ev_list = []
                split_mult = 1.0
                for ev in ev_list:
                    if ev.get("ex_date", "") > dt_old_str and (ev.get("split_ratio") or 0) > 0:
                        split_mult *= (1.0 + ev["split_ratio"])
                adj_old = sh_old * split_mult
                if adj_old > 0:
                    chg = (sh_new - adj_old) / adj_old * 100.0
                    if -80.0 <= chg <= 250.0:
                        shares_chg_10y_pct = round(chg, 1)
    except Exception:
        pass

    # Cumulative cancelled shares (10Y + YTD) as % of pre-cancellation share base
    cur_shares_wan = (market_cap / price / 1e4) if (market_cap > 0 and price > 0) else 0.0
    tot_cancel_wan = sh_10y_tot + ytd_extra_sh
    cancel_pct_10y = (
        round(tot_cancel_wan / (cur_shares_wan + tot_cancel_wan) * 100.0, 2)
        if cur_shares_wan > 0 and tot_cancel_wan > 0
        else 0.0
    )

    return {
        "buyback_10y": buyback_10y,
        "ttm_buyback_amt": round(ttm_amt, 2),
        "ttm_buyback_shares": round(ttm_sh, 1),
        "buyback_10y_amt_total": round(amt_10y_tot + ytd_extra_amt, 2),
        "buyback_10y_shares_total": round(sh_10y_tot + ytd_extra_sh, 1),
        "buyback_years_10y": bb_years_10y,
        "shares_chg_10y_pct": shares_chg_10y_pct,
        "cancel_pct_10y": cancel_pct_10y,
        "buyback_10y_other_amt": round(other_10y_amt, 2),
        "buyback_10y_basis": "仅计入注销减资用途（已剔除股权激励/员工持股回购）",
    }


def _fetch_datacenter(session: requests.Session, report_name: str, filt: str, page_size: int = 12, sort_col: str = "REPORT_DATE") -> list[dict[str, Any]]:
    url = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
    params = {
        "reportName": report_name,
        "columns": "ALL",
        "pageSize": str(page_size),
        "pageNumber": "1",
        "filter": filt,
        "sortColumns": sort_col,
        "sortTypes": "-1",
    }
    try:
        r = session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        if r.status_code != 200:
            return []
        return (r.json().get("result") or {}).get("data") or []
    except Exception:
        return []


def _fetch_monthly_prices(session: requests.Session, code: str, limit: int = 60) -> list[float]:
    """Fetch unadjusted (不复权) monthly close prices so cash dividends don't artificially inflate past yields."""
    sym = f"sh{code}" if code.startswith("6") else (f"sz{code}" if code.startswith(("0", "3")) else f"bj{code}")
    url = f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={sym},month,,,{limit},"
    try:
        r = session.get(url, timeout=8)
        d = (r.json().get("data") or {}).get(sym) or {}
        klines = d.get("month") or d.get("qfqmonth") or []
        return [float(row[2]) for row in klines if len(row) >= 3]
    except Exception:
        return []


def _compute_cagr(values_chrono: list[float]) -> float | None:
    """Compute CAGR from chronological positive series (oldest -> newest)."""
    clean = [v for v in values_chrono if v is not None]
    if len(clean) < 2:
        return None
    start, end = clean[0], clean[-1]
    n = len(clean) - 1
    if start <= 0 or end <= 0 or n <= 0:
        return None
    return round(((end / start) ** (1.0 / n) - 1.0) * 100.0, 2)


def fetch_ashare_deep_detail(session: requests.Session, base: dict[str, Any], as_of: datetime) -> dict[str, Any]:
    """Fetch 5-year financials, cash flows, balance sheet, 5-year dividends, and 5Y price range for one A-share."""
    code = base["code"]
    secucode = base["secucode"]

    # 0. Exact industry classification (EM2016) & concise company profile
    org_rows = _fetch_datacenter(session, "RPT_F10_BASIC_ORGINFO", f'(SECUCODE="{secucode}")', page_size=1, sort_col="SECUCODE")
    company_profile = ""
    if org_rows:
        em_ind = str(org_rows[0].get("EM2016") or "").strip()
        if em_ind:
            parts = [p.strip() for p in em_ind.split("-") if p.strip()]
            base = {**base, "industry": parts[-1] if len(parts) <= 2 else f"{parts[0]}-{parts[-1]}"}
        company_profile = clean_company_profile(org_rows[0].get("ORG_PROFILE"), org_rows[0].get("MAIN_BUSINESS"))

    fin_flag = is_financial_industry(base["industry"])

    # 1. Main financial indicators (annual + latest interim/Q3)
    main_all = _fetch_datacenter(session, "RPT_F10_FINANCE_MAINFINADATA", f'(SECUCODE="{secucode}")', page_size=24)
    annuals = [x for x in main_all if x.get("REPORT_TYPE") == "年报"][:6]
    latest_any = main_all[0] if main_all else {}
    latest_ann = annuals[0] if annuals else latest_any

    _a_pcode = {"年报": "001", "中报": "002", "一季报": "003", "三季报": "004"}
    gm_growth = compute_growth_and_margins(
        main_all,
        "TOTALOPERATEREVE",
        "PARENTNETPROFIT",
        "TOTALOPERATEREVETZ",
        "PARENTNETPROFITTZ",
        "XSMLL",
        "XSJLL",
        lambda r: _a_pcode.get(str(r.get("REPORT_TYPE") or ""), ""),
    )

    if latest_any and is_financial_industry(base["industry"], str(latest_any.get("ORG_TYPE") or "")):
        fin_flag = True

    # 5-year revenue, net profit, deducted profit, ROE, ROIC
    ann_chrono = list(reversed(annuals[:5]))
    rev_series = [_safe_float(x.get("TOTALOPERATEREVE")) for x in ann_chrono]
    np_series = [_safe_float(x.get("PARENTNETPROFIT")) for x in ann_chrono]
    knp_series = [_safe_float(x.get("KCFJCXSYJLR")) for x in ann_chrono]
    roe_series = [_safe_float(x.get("ROEJQ")) for x in ann_chrono if _safe_float(x.get("ROEJQ")) is not None]
    roic_series = [_safe_float(x.get("ROIC")) for x in ann_chrono if _safe_float(x.get("ROIC")) is not None]

    rev_cagr = _compute_cagr([v for v in rev_series if v is not None])
    np_cagr = _compute_cagr([v for v in np_series if v is not None])
    knp_cagr = _compute_cagr([v for v in knp_series if v is not None])

    latest_rev_yoy = _safe_float(latest_any.get("TOTALOPERATEREVETZ"))
    latest_np_yoy = _safe_float(latest_any.get("PARENTNETPROFITTZ"))
    latest_knp_yoy = _safe_float(latest_any.get("KCFJCXSYJLRTZ"))
    roe_latest = _safe_float(latest_ann.get("ROEJQ"))
    roe_3y_avg = round(sum(roe_series[-3:]) / len(roe_series[-3:]), 2) if roe_series else roe_latest
    roic_latest = _safe_float(latest_ann.get("ROIC"))
    roic_3y_avg = round(sum(roic_series[-3:]) / len(roic_series[-3:]), 2) if roic_series else roic_latest
    debt_asset_ratio = _safe_float(latest_any.get("ZCFZL")) or _safe_float(latest_ann.get("ZCFZL"))

    # Profit volatility (coefficient of variation over 5 years) -> cyclical trap detector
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

    # Financial-sector specific metrics
    fin_metrics = {}
    if fin_flag:
        fin_metrics = {
            "core_tier1_ratio": _safe_float(latest_any.get("HXYJBCZL")) or _safe_float(latest_ann.get("HXYJBCZL")),
            "capital_adequacy_ratio": _safe_float(latest_any.get("NEWCAPITALADER")) or _safe_float(latest_ann.get("NEWCAPITALADER")),
            "npl_ratio": _safe_float(latest_any.get("NONPERLOAN")) or _safe_float(latest_ann.get("NONPERLOAN")),
            "provision_coverage": _safe_float(latest_any.get("BLDKBBL")) or _safe_float(latest_ann.get("BLDKBBL")),
            "nim": _safe_float(latest_any.get("NET_INTEREST_MARGIN")) or _safe_float(latest_ann.get("NET_INTEREST_MARGIN")),
        }

    # 2. Cash Flow Statement (for non-financials; financials use NETCASH_OPERATE_PK from MAINFINA)
    ocf_ttm = _safe_float(latest_ann.get("NETCASH_OPERATE_PK"))
    capex_ttm = None
    fcf_ttm = None
    fcf_3y_list: list[float] = []
    ocf_3y_list: list[float] = []
    np_3y_list: list[float] = [v for v in np_series[-3:] if v is not None]
    div_paid_cf = None
    equity_issuance_rmb = 0.0
    capex_trend_down = False
    fcf_history: list[dict[str, Any]] = []

    if not fin_flag:
        cf_rows = _fetch_datacenter(session, "RPT_F10_FINANCE_GCASHFLOW", f'(SECUCODE="{secucode}")', page_size=16)
        cf_ann = [x for x in cf_rows if x.get("REPORT_TYPE") == "年报"][:4]
        cf_by_date = {str(x.get("REPORT_DATE") or "")[:10]: x for x in cf_rows}

        # Compute 3-4 year annual OCF & FCF history
        for row in reversed(cf_ann[:4]):
            yr = str(row.get("REPORT_DATE") or "")[:4]
            ocf = _safe_float(row.get("NETCASH_OPERATE"))
            capex = _safe_float(row.get("CONSTRUCT_LONG_ASSET"), 0.0) or 0.0
            if ocf is not None:
                fcf = ocf - abs(capex)
                ocf_3y_list.append(ocf)
                fcf_3y_list.append(fcf)
                fcf_history.append({"year": yr, "ocf": round(ocf / 1e8, 2), "fcf": round(fcf / 1e8, 2), "capex": round(abs(capex) / 1e8, 2)})

        # Capex peaking & rolling over (latest annual Capex < 3Y peak * 0.85 while revenue stable)
        if len(fcf_history) >= 3:
            capexes = [h["capex"] for h in fcf_history]
            if max(capexes[:-1]) > 0 and capexes[-1] < max(capexes[:-1]) * 0.85:
                capex_trend_down = True

        # Compute TTM cash flow if interim/Q3 exists, else latest annual
        if cf_ann:
            lat_cf_ann = cf_ann[0]
            ocf_a = _safe_float(lat_cf_ann.get("NETCASH_OPERATE"))
            cap_a = abs(_safe_float(lat_cf_ann.get("CONSTRUCT_LONG_ASSET"), 0.0) or 0.0)
            div_paid_cf = abs(_safe_float(lat_cf_ann.get("ASSIGN_DIVIDEND_PORFIT"), 0.0) or 0.0)
            equity_issuance_rmb = _safe_float(lat_cf_ann.get("ACCEPT_INVEST_CASH"), 0.0) or 0.0

            lat_any_cf = cf_rows[0] if cf_rows else None
            if lat_any_cf and lat_any_cf.get("REPORT_TYPE") != "年报":
                d_cur = str(lat_any_cf.get("REPORT_DATE") or "")[:10]
                d_prev = f"{int(d_cur[:4]) - 1}{d_cur[4:]}" if len(d_cur) == 10 else ""
                prev_cf = cf_by_date.get(d_prev)
                if prev_cf and ocf_a is not None:
                    ocf_c = _safe_float(lat_any_cf.get("NETCASH_OPERATE"))
                    ocf_p = _safe_float(prev_cf.get("NETCASH_OPERATE"))
                    cap_c = abs(_safe_float(lat_any_cf.get("CONSTRUCT_LONG_ASSET"), 0.0) or 0.0)
                    cap_p = abs(_safe_float(prev_cf.get("CONSTRUCT_LONG_ASSET"), 0.0) or 0.0)
                    if ocf_c is not None and ocf_p is not None:
                        ocf_ttm = ocf_a + ocf_c - ocf_p
                        capex_ttm = max(0.0, cap_a + cap_c - cap_p)
                        fcf_ttm = ocf_ttm - capex_ttm
            if fcf_ttm is None and ocf_a is not None:
                ocf_ttm = ocf_a
                capex_ttm = cap_a
                fcf_ttm = ocf_a - cap_a

    # 3. Balance Sheet (non-financial interest-bearing debt, cash, contract liabilities)
    interest_debt_ratio = None
    net_debt_to_equity = None
    cash_to_short_debt = None
    contract_liab_ratio = None
    goodwill_ratio = None

    if not fin_flag:
        bs_rows = _fetch_datacenter(session, "RPT_F10_FINANCE_GBALANCE", f'(SECUCODE="{secucode}")', page_size=2)
        if bs_rows:
            bs = bs_rows[0]
            tot_assets = _safe_float(bs.get("TOTAL_ASSETS"))
            tot_liab = _safe_float(bs.get("TOTAL_LIABILITIES"))
            tot_eq = (tot_assets - tot_liab) if (tot_assets and tot_liab is not None) else _safe_float(bs.get("TOTAL_EQUITY"))
            cash = _safe_float(bs.get("MONETARYFUNDS"), 0.0) or 0.0
            s_loan = _safe_float(bs.get("SHORT_LOAN"), 0.0) or 0.0
            l_loan = _safe_float(bs.get("LONG_LOAN"), 0.0) or 0.0
            bonds = _safe_float(bs.get("BOND_PAYABLE"), 0.0) or 0.0
            nc_1y = _safe_float(bs.get("NONCURRENT_LIAB_1YEAR"), 0.0) or 0.0
            lease = _safe_float(bs.get("LEASE_LIAB"), 0.0) or 0.0
            contract_liab = _safe_float(bs.get("CONTRACT_LIAB"), 0.0) or 0.0
            goodwill = _safe_float(bs.get("GOODWILL"), 0.0) or 0.0

            short_debt = s_loan + nc_1y
            interest_debt = short_debt + l_loan + bonds + lease
            if tot_assets and tot_assets > 0:
                if debt_asset_ratio is None and tot_liab is not None:
                    debt_asset_ratio = round(tot_liab / tot_assets * 100.0, 2)
                interest_debt_ratio = round(interest_debt / tot_assets * 100.0, 2)
                contract_liab_ratio = round(contract_liab / tot_assets * 100.0, 2)
            if tot_eq and tot_eq > 0:
                net_debt_to_equity = round((interest_debt - cash) / tot_eq * 100.0, 2)
                goodwill_ratio = round(goodwill / tot_eq * 100.0, 2)
            if short_debt > 0:
                cash_to_short_debt = round(cash / short_debt, 2)
            else:
                cash_to_short_debt = 9.99  # zero short-term interest debt

    # 4. 10-year Dividend History (RPT_SHAREBONUS_DET per stock)
    div_rows = _fetch_datacenter(
        session,
        "RPT_SHAREBONUS_DET",
        f'(SECURITY_CODE="{code}")',
        page_size=60,
        sort_col="EX_DIVIDEND_DATE",
    )
    # Build split-adjusted annual DPS by fiscal year (last 10 completed years: 2016..2025)
    target_years_10y = [str(as_of.year - i) for i in range(10, 0, -1)]  # e.g. 2016..2025
    target_years = target_years_10y[-5:]                                # e.g. 2021..2025
    div_events = []
    for dr in div_rows:
        ex_d = str(dr.get("EX_DIVIDEND_DATE") or "")[:10]
        rep_d = str(dr.get("REPORT_DATE") or "")[:10]
        dps_10 = _safe_float(dr.get("PRETAX_BONUS_RMB"), 0.0) or 0.0
        split_ratio = ((_safe_float(dr.get("BONUS_RATIO"), 0.0) or 0.0) + (_safe_float(dr.get("IT_RATIO"), 0.0) or 0.0)) / 10.0
        if not ex_d or (dps_10 <= 0 and split_ratio <= 0) or ex_d > as_of.strftime("%Y-%m-%d"):
            continue
        div_events.append({
            "ex_date": ex_d,
            "fiscal_year": rep_d[:4] if len(rep_d) >= 4 else ex_d[:4],
            "dps": dps_10 / 10.0,
            "split_ratio": split_ratio,
            "is_special": "特别" in str(dr.get("IMPL_PLAN_PROFILE") or ""),
        })

    div_events.sort(key=lambda x: x["ex_date"])
    cum_split = 1.0
    dps_by_fy: dict[str, float] = defaultdict(float)
    raw_dps_by_fy: dict[str, float] = defaultdict(float)
    for ev in reversed(div_events):
        dps_by_fy[ev["fiscal_year"]] += ev["dps"] / cum_split
        raw_dps_by_fy[ev["fiscal_year"]] += ev["dps"]
        if ev["split_ratio"] > 0:
            cum_split *= (1.0 + ev["split_ratio"])

    div_10y = [{"year": y, "dps": round(dps_by_fy.get(y, 0.0), 4)} for y in target_years_10y]
    div_5y = div_10y[-5:]
    raw_dps_vals = [round(raw_dps_by_fy.get(y, 0.0), 4) for y in target_years]
    div_years_paid = sum(1 for item in div_5y if item["dps"] > 0)
    div_years_paid_10y = sum(1 for item in div_10y if item["dps"] > 0)
    dps_vals = [item["dps"] for item in div_5y]
    dps_vals_10y = [item["dps"] for item in div_10y]
    div_cuts = sum(1 for i in range(1, len(dps_vals)) if dps_vals[i - 1] > 0 and dps_vals[i] < dps_vals[i - 1] * 0.95)
    div_grows = sum(1 for i in range(1, len(dps_vals)) if dps_vals[i] > dps_vals[i - 1] * 1.02)
    dps_cagr = _compute_cagr([v for v in dps_vals if v > 0]) if div_years_paid >= 3 else None
    dps_cagr_10y = _compute_cagr([v for v in dps_vals_10y if v > 0]) if div_years_paid_10y >= 6 else None

    # Payout ratio (latest annual fiscal year DPS / latest annual EPS)
    latest_eps = _safe_float(latest_ann.get("EPSJB"))
    ann_fy = str(latest_ann.get("REPORT_DATE") or "")[:4] or target_years[-1]
    latest_fy_dps = dps_by_fy.get(ann_fy, 0.0)
    payout_ratio = round((latest_fy_dps / latest_eps) * 100.0, 1) if (latest_eps and latest_eps > 0 and latest_fy_dps > 0) else None

    # 5. Historical 5-year yield percentile using unadjusted 5Y monthly prices vs raw historical DPS
    monthly_prices = _fetch_monthly_prices(session, code, limit=60)
    hist_yield_percentile = None
    if monthly_prices and (base["ttm_total_dps"] > 0 or base["buyback_yield_ttm"] > 0):
        avg_dps_by_idx = []
        n_p = len(monthly_prices)
        for idx, p in enumerate(monthly_prices):
            if p <= 0:
                continue
            yr_idx = min(4, int(idx / max(1, n_p / 5)))
            yr_dps = raw_dps_vals[yr_idx] if raw_dps_vals[yr_idx] > 0 else base["ttm_total_dps"]
            avg_dps_by_idx.append(yr_dps / p * 100.0)
        if len(avg_dps_by_idx) >= 12:
            cur_y = base["shareholder_return_regular"]
            below = sum(1 for y in avg_dps_by_idx if y <= cur_y)
            hist_yield_percentile = round(below / len(avg_dps_by_idx) * 100.0, 1)

    # 6. Return coverage multiples: smooth 50% TTM FCF + 50% 3Y Avg FCF to avoid single-quarter WC noise
    est_cash_div_rmb = base["market_cap"] * (base["div_yield_ttm"] / 100.0)
    total_shareholder_cash_rmb = est_cash_div_rmb + base["cancel_buyback_rmb"]
    fcf_3y_avg = (sum(fcf_3y_list[-3:]) / len(fcf_3y_list[-3:])) if fcf_3y_list else None
    fcf_blended = None
    if fcf_ttm is not None and fcf_3y_avg is not None:
        fcf_blended = 0.5 * fcf_ttm + 0.5 * fcf_3y_avg
    elif fcf_ttm is not None:
        fcf_blended = fcf_ttm
    elif fcf_3y_avg is not None:
        fcf_blended = fcf_3y_avg

    fcf_coverage = None
    if not fin_flag and fcf_blended is not None and total_shareholder_cash_rmb > 0:
        fcf_coverage = round(min(20.0, max(-20.0, fcf_blended / total_shareholder_cash_rmb)), 2)

    # 3-year OCF / Net Profit ratio (净现比)
    ocf_to_np_3y = None
    if not fin_flag and ocf_3y_list and np_3y_list:
        n_min = min(len(ocf_3y_list), len(np_3y_list))
        sum_np = sum(np_3y_list[-n_min:])
        if sum_np > 0:
            ocf_to_np_3y = round(sum(ocf_3y_list[-n_min:]) / sum_np, 2)

    fcf_positive_years = sum(1 for f in fcf_3y_list[-3:] if f > 0)
    dilution_ratio = round(equity_issuance_rmb / base["market_cap"] * 100.0, 2) if (equity_issuance_rmb > 0 and base["market_cap"] > 0) else 0.0

    bb10 = fetch_ashare_buyback_10y(session, code, base["market_cap"], base["price"], as_of, div_events=div_events)

    return {
        **base,
        **bb10,
        "is_financial": fin_flag,
        "is_cyclical": is_cyclical_industry(base["industry"]),
        "report_date": str(latest_any.get("REPORT_DATE") or "")[:10],
        "rev_cagr_5y": rev_cagr,
        "np_cagr_5y": np_cagr,
        "knp_cagr_5y": knp_cagr,
        "rev_yoy_latest": round(latest_rev_yoy, 2) if latest_rev_yoy is not None else None,
        "np_yoy_latest": round(latest_np_yoy, 2) if latest_np_yoy is not None else None,
        "knp_yoy_latest": round(latest_knp_yoy, 2) if latest_knp_yoy is not None else None,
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
        "ocf_ttm_b": round(ocf_ttm / 1e8, 2) if ocf_ttm is not None else None,   # 亿元
        "fcf_ttm_b": round(fcf_ttm / 1e8, 2) if fcf_ttm is not None else None,   # 亿元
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
        "dilution_ratio": dilution_ratio,
        "fin_metrics": fin_metrics,
        "company_profile": company_profile,
        "gross_margin": gm_growth["gross_margin"],
        "net_margin": gm_growth["net_margin"],
        "latest_q_label": gm_growth["latest_q_label"],
        "latest_q_rev_yoy": gm_growth["latest_q_rev_yoy"],
        "latest_q_np_yoy": gm_growth["latest_q_np_yoy"],
        "ttm_rev_yoy": gm_growth["ttm_rev_yoy"],
        "ttm_np_yoy": gm_growth["ttm_np_yoy"],
    }


def collect_ashare_dataset(macro: dict[str, Any], as_of: datetime | None = None) -> dict[str, Any]:
    """Run full A-share scan -> candidate selection -> deep fundamental collection."""
    as_of = as_of or datetime.now()
    t0 = time.time()
    session = _build_session()

    ttm_divs = fetch_ashare_batch_ttm_dividends(session, as_of)
    buybacks = fetch_ashare_batch_buybacks(session, as_of)
    all_codes = sorted(set(ttm_divs.keys()) | set(buybacks.keys()))
    spot = fetch_ashare_spot_for_codes(all_codes)

    threshold = macro["cn_10y_double"]  # 2 × 10Y China Government Bond yield
    enriched: list[dict[str, Any]] = []

    for code, s in spot.items():
        d_info = ttm_divs.get(code, {})
        b_info = buybacks.get(code, {})
        reg_dps = d_info.get("ttm_regular_dps", 0.0)
        spec_dps = d_info.get("ttm_special_dps", 0.0)
        tot_dps = d_info.get("ttm_total_dps", 0.0)

        reg_div_yield = (reg_dps / s["price"]) * 100.0 if s["price"] > 0 else 0.0
        spec_div_yield = (spec_dps / s["price"]) * 100.0 if s["price"] > 0 else 0.0
        div_yield = reg_div_yield + spec_div_yield

        cancel_rmb = b_info.get("cancel_buyback_rmb", 0.0)
        other_rmb = b_info.get("other_buyback_rmb", 0.0)
        buyback_yield = (cancel_rmb / s["market_cap"]) * 100.0 if s["market_cap"] > 0 else 0.0
        other_buyback_yield = (other_rmb / s["market_cap"]) * 100.0 if s["market_cap"] > 0 else 0.0

        # Regular TTM Shareholder Return excludes one-time special dividends; total includes them for audit
        regular_sr = reg_div_yield + buyback_yield
        total_sr = div_yield + buyback_yield

        # Filter out obvious distorted extreme yields (>25% usually corporate restructuring / error)
        if total_sr > 25.0:
            continue

        enriched.append({
            **s,
            "ttm_regular_dps": round(reg_dps, 4),
            "ttm_special_dps": round(spec_dps, 4),
            "ttm_total_dps": round(tot_dps, 4),
            "div_yield_ttm": round(div_yield, 2),
            "regular_div_yield_ttm": round(reg_div_yield, 2),
            "special_div_yield_ttm": round(spec_div_yield, 2),
            "cancel_buyback_rmb": cancel_rmb,
            "other_buyback_rmb": other_rmb,
            "buyback_yield_ttm": round(buyback_yield, 2),
            "other_buyback_yield_ttm": round(other_buyback_yield, 2),
            "buyback_note": b_info.get("buyback_note", ""),
            "planned_cancel_rmb": b_info.get("planned_cancel_rmb", 0.0),
            "shareholder_return_ttm": round(total_sr, 2),
            "shareholder_return_regular": round(regular_sr, 2),
            "beats_2x_cgb": total_sr > threshold,
            "beats_2x_cgb_regular": regular_sr > threshold,
        })

    # Candidate pool: union of top 160 by total SR + top 100 qualified (>2x CGB) by market cap
    by_sr = sorted(enriched, key=lambda x: x["shareholder_return_ttm"], reverse=True)
    qualified_all = [x for x in enriched if x["beats_2x_cgb"]]
    by_mcap_qual = sorted(qualified_all, key=lambda x: x["market_cap"], reverse=True)

    cand_map: dict[str, dict[str, Any]] = {}
    for item in by_sr[:150]:
        cand_map[item["code"]] = item
    for item in by_mcap_qual[:140]:
        cand_map[item["code"]] = item
        if len(cand_map) >= config.A_SHARE_DEEP_CANDIDATES:
            break

    candidates = list(cand_map.values())
    logger.info(
        "A-share stats: investable=%d, beats_2x_cgb(>%.2f%%)=%d, deep_candidates=%d",
        len(enriched), threshold, len(qualified_all), len(candidates),
    )

    # Batch-fetch enterprise ownership type (央企/地方国企/民企/外资/公众), top real shareholder & main revenue breakdown
    cand_scs = [c["secucode"] for c in candidates]
    ownership_map = fetch_ashare_ownership_batch(session, cand_scs)
    mainop_map = fetch_ashare_mainop_batch(session, cand_scs)

    # Concurrent deep fetch
    detailed: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        futs = {pool.submit(fetch_ashare_deep_detail, session, c, as_of): c["code"] for c in candidates}
        for fut in as_completed(futs):
            try:
                rec = fut.result()
                own = ownership_map.get(rec["secucode"]) or {}
                rec["ownership_type"] = own.get("ownership_type") or "其他"
                rec["actual_controller"] = own.get("actual_controller") or ""
                rec["top_holder_name"] = own.get("top_holder_name") or ""
                rec["top_holder_pct"] = own.get("top_holder_pct")
                rec["holder_report_date"] = own.get("holder_report_date") or ""
                rb_period, rb_segs = mainop_map.get(rec["secucode"], ("", []))
                rec["rev_breakdown_period"] = rb_period
                rec["rev_breakdown"] = rb_segs
                detailed.append(rec)
            except Exception as exc:
                logger.warning("A-share deep fetch failed for %s: %s", futs[fut], exc)

    logger.info("A-share deep collection finished: %d stocks in %.1fs", len(detailed), time.time() - t0)
    return {
        "universe_count": len(enriched),
        "qualified_2x_cgb_count": len(qualified_all),
        "deep_analyzed_count": len(detailed),
        "candidates": detailed,
    }
