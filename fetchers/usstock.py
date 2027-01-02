"""US Stocks (NYSE / NASDAQ / AMEX) data collector using free Nasdaq Screener + EastMoney US F10 APIs."""

from __future__ import annotations

import logging
import math
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any

import requests

import config
from fetchers.fundamentals import clean_company_profile

logger = logging.getLogger(__name__)

EM_DC_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
NASDAQ_SCREENER_URL = "https://api.nasdaq.com/api/screener/stocks"

# Curated US stock dual-class pairs: keep preferred liquid ticker, drop sibling
_US_DUAL_CLASS_DROP = {
    "GOOG",    # keep GOOGL
    "BRK_A",   # keep BRK_B
    "FOX",     # keep FOXA
    "NWS",     # keep NWSA
    "BF_A",    # keep BF_B
    "LEN_B",   # keep LEN
    "HEI_A",   # keep HEI
    "UHAL_B",  # keep UHAL
    "LBTYK",   # keep LBTYA
    "FWONA",   # keep FWONK
    "ZG",      # keep Z
    "PARAA",   # keep PARA
    "CWEN_A",  # keep CWEN
    "MOG_B",   # keep MOG_A
    "BATRA",   # keep BATRK
}

# Curated US prominent founder/controlling-family labels for cleaner governance display
US_OWNERSHIP_OVERRIDES: dict[str, tuple[str, str]] = {
    "BABA": ("民企", "阿里巴巴(合伙人/机构分散)"),
    "PDD": ("民企", "黄峥"),
    "JD": ("民企", "刘强东"),
    "NTES": ("民企", "丁磊"),
    "BIDU": ("民企", "李彦宏"),
    "TCOM": ("民企", "梁建章/携程管理层"),
    "ZTO": ("民企", "赖梅松"),
    "HTHT": ("民企", "季琦"),
    "TME": ("民企", "腾讯控股"),
    "EDU": ("民企", "俞敏洪"),
    "BEKE": ("民企", "彭永东/左晖家族信托"),
    "VIPS": ("民企", "沈亚"),
    "FUTU": ("民企", "李华"),
    "BZ": ("民企", "赵鹏"),
    "WB": ("民企", "新浪/曹国伟"),
    "LI": ("民企", "李想"),
    "NIO": ("民企", "李斌"),
    "XPEV": ("民企", "何小鹏"),
    "YUMC": ("外资", "美资注册(机构分散持股)"),
    "BRK.B": ("外资", "巴菲特(Berkshire Hathaway)"),
    "META": ("外资", "Mark Zuckerberg"),
    "AMZN": ("外资", "Jeff Bezos / 机构分散"),
    "ORCL": ("外资", "Larry Ellison"),
    "WMT": ("外资", "Walton 家族"),
    "TSLA": ("外资", "Elon Musk"),
    "NVDA": ("外资", "Jensen Huang / 机构分散"),
    "GOOGL": ("外资", "Larry Page & Sergey Brin"),
    "MSFT": ("外资", "美资公众(机构分散持股)"),
    "AAPL": ("外资", "美资公众(机构分散持股)"),
    "DELL": ("外资", "Michael Dell"),
    "TSM": ("外资", "台积电(外资/机构分散持股)"),
}

# Approximate static FX-to-USD fallbacks for non-USD ADR financial statements (live CNY/HKD overridden from macro)
_STATIC_FX_PER_USD = {
    "USD": 1.0,
    "美元": 1.0,
    "EUR": 0.92,
    "欧元": 0.92,
    "GBP": 0.78,
    "英镑": 0.78,
    "JPY": 152.0,
    "日元": 152.0,
    "CAD": 1.38,
    "加元": 1.38,
    "加拿大元": 1.38,
    "CHF": 0.88,
    "瑞士法郎": 0.88,
    "AUD": 1.54,
    "澳元": 1.54,
    "澳大利亚元": 1.54,
    "TWD": 32.0,
    "新台币": 32.0,
    "台币": 32.0,
    "DKK": 6.88,
    "丹麦克朗": 6.88,
    "SEK": 10.6,
    "瑞典克朗": 10.6,
    "NOK": 10.8,
    "挪威克朗": 10.8,
    "KRW": 1380.0,
    "韩元": 1380.0,
    "韩国元": 1380.0,
    "BRL": 5.5,
    "巴西雷亚尔": 5.5,
    "INR": 84.0,
    "印度卢比": 84.0,
    "MXN": 19.5,
    "墨西哥比索": 19.5,
    "ZAR": 18.0,
    "南非兰特": 18.0,
    "ILS": 3.7,
    "以色列新谢克尔": 3.7,
    "SGD": 1.33,
    "新加坡元": 1.33,
}

# English Nasdaq Sector -> concise Chinese industry fallback
_EN_SECTOR_ZH = {
    "Technology": "信息技术",
    "Health Care": "医疗保健",
    "Finance": "金融服务",
    "Consumer Discretionary": "可选消费",
    "Consumer Staples": "必需消费",
    "Industrials": "工业制造",
    "Energy": "能源油气",
    "Utilities": "公用事业",
    "Real Estate": "房地产",
    "Telecommunications": "电信通讯",
    "Basic Materials": "原材料",
}


def _safe_float(v: Any, default: float | None = None) -> float | None:
    if v is None or v == "" or v == "--" or v == "N/A":
        return default
    try:
        f = float(str(v).replace(",", "").replace("$", "").replace("%", "").strip())
        return default if (math.isnan(f) or math.isinf(f)) else f
    except (ValueError, TypeError):
        return default


def _fx_to_usd(currency: str | None, macro: dict[str, Any]) -> float:
    """Return multiplier that converts 1 unit of `currency` into USD."""
    c = (currency or "USD").strip()
    if c in ("USD", "美元", ""):
        return 1.0
    usd_hkd = float(macro.get("usd_to_hkd") or config.DEFAULT_USD_TO_HKD)
    cny_hkd = float(macro.get("cny_to_hkd") or config.DEFAULT_CNY_TO_HKD)
    if c in ("HKD", "港元", "港币"):
        return 1.0 / usd_hkd if usd_hkd > 0 else 1.0 / 7.80
    if c in ("CNY", "RMB", "人民币"):
        return (cny_hkd / usd_hkd) if usd_hkd > 0 else 0.14
    per_usd = _STATIC_FX_PER_USD.get(c)
    if per_usd and per_usd > 0:
        return 1.0 / per_usd
    return 1.0


def _is_financial(industry: str, org_type: str = "", sector: str = "") -> bool:
    if org_type in ("银行", "保险", "证券"):
        return True
    txt = f"{industry} {sector}"
    return any(k.lower() in txt.lower() for k in config.FINANCIAL_INDUSTRY_KEYWORDS)


def _is_cyclical(industry: str, sector: str = "") -> bool:
    txt = f"{industry} {sector}"
    return any(k.lower() in txt.lower() for k in config.CYCLICAL_INDUSTRY_KEYWORDS)


def _fetch_us_dc(
    session: requests.Session,
    report_name: str,
    filter_expr: str,
    page_size: int = 30,
    sort_col: str = "",
    sort_type: str = "-1",
    columns: str = "ALL",
) -> list[dict[str, Any]]:
    params: dict[str, str] = {
        "reportName": report_name,
        "columns": columns,
        "filter": filter_expr,
        "pageSize": str(page_size),
        "pageNumber": "1",
    }
    if sort_col:
        params["sortColumns"] = sort_col
        params["sortTypes"] = sort_type
    for attempt in range(2):
        try:
            r = session.get(EM_DC_URL, params=params, timeout=config.REQUEST_TIMEOUT)
            r.raise_for_status()
            data = r.json()
            if data.get("success") and data.get("result"):
                return data["result"].get("data") or []
            return []
        except Exception:
            if attempt == 0:
                time.sleep(0.35)
    return []


def _classify_us_tax(country: str, reg_place: str, sec_type: str) -> tuple[float, float, str]:
    """Return (cn_w8ben_tax_rate, std_non_treaty_tax_rate, label) for a US-listed equity."""
    ctry = (country or "").strip()
    if ctry in config.US_COUNTRY_TAX_RULES:
        return config.US_COUNTRY_TAX_RULES[ctry]
    rp = f"{reg_place} {ctry}"
    if "美国" in rp or "United States" in rp or "Delaware" in rp or "特拉华" in rp:
        return config.US_COUNTRY_TAX_RULES["United States"]
    if "中国" in rp or "China" in rp:
        return config.US_COUNTRY_TAX_RULES["China"]
    if "香港" in rp or "开曼" in rp or "百慕大" in rp or "英国" in rp or "新加坡" in rp:
        return (0.00, 0.00, "境外零预扣税(0%)")
    if "台湾" in rp:
        return config.US_COUNTRY_TAX_RULES["Taiwan"]
    if "加拿大" in rp:
        return config.US_COUNTRY_TAX_RULES["Canada"]
    if "瑞士" in rp:
        return config.US_COUNTRY_TAX_RULES["Switzerland"]
    if "爱尔兰" in rp:
        return config.US_COUNTRY_TAX_RULES["Ireland"]
    if "荷兰" in rp:
        return config.US_COUNTRY_TAX_RULES["Netherlands"]
    if sec_type == "美国存托凭证":
        return (0.15, 0.15, "海外ADR(约15%预扣税)")
    return config.US_COUNTRY_TAX_RULES["United States"]


def _parse_us_dps_usd(plan_explain: str, macro: dict[str, Any]) -> tuple[float, bool]:
    """Parse USD cash dividend per share/ADR from EastMoney PLAN_EXPLAIN. Returns (dps_usd, is_special)."""
    txt = str(plan_explain or "").strip()
    if not txt:
        return 0.0, False
    is_special = ("特别" in txt) or ("Special" in txt) or ("special" in txt)

    # Skip stock-only distributions
    if ("股息" not in txt and "派" not in txt and "现金" not in txt) and ("送" in txt or "转增" in txt or "拆股" in txt):
        return 0.0, is_special

    # Match "每1股派0.27美元" or "每1份ADR派2.11美元" or "每10股派..."
    m = re.search(r"每\s*(\d+(?:\.\d+)?)\s*(?:股|份ADR|份|单位).*?派\s*(\d+(?:\.\d+)?)\s*(美元|港元|港币|欧元|英镑|加元|加拿大元|瑞士法郎|人民币|日元|澳元|丹麦克朗|新台币|USD|HKD|EUR|GBP|CAD|CHF|CNY|RMB)?", txt)
    if m:
        denom = float(m.group(1))
        amt = float(m.group(2))
        curr = m.group(3) or "USD"
        if denom > 0 and amt > 0:
            return (amt / denom) * _fx_to_usd(curr, macro), is_special

    # Fallback: "派0.27美元"
    m2 = re.search(r"派\s*(\d+(?:\.\d+)?)\s*(美元|港元|港币|欧元|英镑|加元|人民币|USD|HKD|EUR|GBP)?", txt)
    if m2:
        amt = float(m2.group(1))
        curr = m2.group(2) or "USD"
        return amt * _fx_to_usd(curr, macro), is_special

    return 0.0, is_special


def _parse_split_events(split_rows: list[dict[str, Any]]) -> list[tuple[datetime, float]]:
    """Parse executed US stock splits as [(ex_date, share_multiplier)], e.g. 1:4 split -> multiplier=4.0."""
    events: list[tuple[datetime, float]] = []
    for r in split_rows:
        proc = str(r.get("PLAN_PROCESS") or "")
        if proc and ("取消" in proc or "未通过" in proc):
            continue
        dt_str = str(r.get("EX_DIVIDEND_DATE") or r.get("LISTING_TRADE_DATE") or "")[:10]
        if len(dt_str) != 10:
            continue
        try:
            dt = datetime.strptime(dt_str, "%Y-%m-%d")
        except ValueError:
            continue
        ratio = str(r.get("SPLIT_RATIO") or "").strip()
        stype = str(r.get("SPLIT_TYPE") or "")
        m = re.match(r"^(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)$", ratio)
        if not m:
            continue
        a, b = float(m.group(1)), float(m.group(2))
        if a <= 0 or b <= 0:
            continue
        factor = b / a
        if "合股" in stype and factor > 1.0:
            factor = 1.0 / factor
        elif "拆股" in stype and factor < 1.0:
            factor = 1.0 / factor
        if 0.01 <= factor <= 100.0 and abs(factor - 1.0) > 1e-4:
            events.append((dt, factor))
    return events


def _split_factor_after(dt: datetime, split_events: list[tuple[datetime, float]]) -> float:
    """Cumulative share multiplier for all splits strictly AFTER `dt`."""
    mult = 1.0
    for s_dt, fac in split_events:
        if s_dt > dt:
            mult *= fac
    return mult


def fetch_us_universe_spot(session: requests.Session) -> dict[str, dict[str, Any]]:
    """Build investable US equity universe (NYSE/NASDAQ/AMEX >= $5B, active) with Chinese names & indicators."""
    # 1. Fetch Nasdaq Official Screener (live USD price, mcap, volume, sector, country; excludes OTC & ETFs)
    nq_map: dict[str, dict[str, Any]] = {}
    try:
        r = requests.get(
            NASDAQ_SCREENER_URL,
            params={"tableonly": "true", "limit": "25", "offset": "0", "download": "true"},
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=15,
        )
        r.raise_for_status()
        nq_rows = (r.json().get("data") or {}).get("rows") or []
        for row in nq_rows:
            sym = str(row.get("symbol") or "").strip().upper()
            if not sym or "^" in sym or len(sym) > 8:
                continue
            em_sym = sym.replace("/", "_").replace(".", "_")
            if em_sym in _US_DUAL_CLASS_DROP:
                continue
            px = _safe_float(row.get("lastsale"), 0.0) or 0.0
            mc = _safe_float(row.get("marketCap"), 0.0) or 0.0
            vol = _safe_float(row.get("volume"), 0.0) or 0.0
            dvol = px * vol
            if px < config.US_MIN_PRICE_USD or mc < config.US_MIN_MCAP_USD:
                continue
            # Relax volume threshold on half-day / low-vol sessions for >=$20B blue chips
            if dvol < config.US_MIN_DOLLAR_VOL_USD and not (mc >= 20_000_000_000 and dvol >= 1_000_000):
                continue
            nq_map[em_sym] = {
                "code": sym.replace("/", "."),
                "em_code": em_sym,
                "en_name": str(row.get("name") or "").strip(),
                "price": px,
                "market_cap": mc,
                "turnover": dvol,
                "country": str(row.get("country") or "").strip(),
                "en_sector": str(row.get("sector") or "").strip(),
                "en_industry": str(row.get("industry") or "").strip(),
            }
    except Exception as exc:
        logger.warning("Nasdaq Screener fetch failed (%s), falling back to EastMoney-only US universe", exc)

    # 2. Paginate EastMoney RPT_USF10_DATA_MAININDICATOR (>= $4B) for Chinese names, ORG_TYPE, PE, PB, DPS, DIV_RATE
    em_rows: list[dict[str, Any]] = []
    cols = (
        "SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,ORG_TYPE,SECURITY_TYPE,"
        "TOTAL_MARKET_CAP,DIVIDEND_RATE,DPS_USD,PE_TTM,PB,SALE_GPR,SALE_NPR,"
        "TURNOVER,HOLDER_PROFIT,ISSUED_COMMON_SHARES"
    )
    for page in range(1, 7):
        try:
            r = session.get(
                EM_DC_URL,
                params={
                    "reportName": "RPT_USF10_DATA_MAININDICATOR",
                    "columns": cols,
                    "filter": "(TOTAL_MARKET_CAP>=4000000000)",
                    "pageSize": "500",
                    "pageNumber": str(page),
                    "sortColumns": "TOTAL_MARKET_CAP",
                    "sortTypes": "-1",
                },
                timeout=config.REQUEST_TIMEOUT,
            )
            r.raise_for_status()
            res = r.json().get("result") or {}
            rows = res.get("data") or []
            em_rows.extend(rows)
            if page >= int(res.get("pages") or 1) or not rows:
                break
        except Exception as exc:
            logger.warning("EastMoney US main indicator page %d failed: %s", page, exc)
            break

    em_map: dict[str, dict[str, Any]] = {}
    for row in em_rows:
        ec = str(row.get("SECURITY_CODE") or "").strip().upper()
        if ec and ec not in em_map:
            em_map[ec] = row

    # 3. Intersect Nasdaq + EastMoney (or EastMoney-only fallback if Nasdaq failed)
    universe: dict[str, dict[str, Any]] = {}
    if nq_map:
        for em_code, nq in nq_map.items():
            em = em_map.get(em_code)
            if not em:
                continue
            sec_code = str(em.get("SECUCODE") or f"{em_code}.N")
            zh_name = str(em.get("SECURITY_NAME_ABBR") or nq["en_name"] or nq["code"]).strip()
            org_type = str(em.get("ORG_TYPE") or "一般企业").strip()
            sec_type = str(em.get("SECURITY_TYPE") or "美股").strip()
            em_div_rate = _safe_float(em.get("DIVIDEND_RATE"), 0.0) or 0.0
            # EastMoney DIVIDEND_RATE is sometimes in % (e.g. 5.63) or occasionally decimal; cross-check with DPS_USD/price
            dps_usd = _safe_float(em.get("DPS_USD"), 0.0) or 0.0
            est_div_y = (dps_usd / nq["price"] * 100.0) if (dps_usd > 0 and nq["price"] > 0) else em_div_rate
            if em_div_rate > 0 and est_div_y > 0 and abs(em_div_rate - est_div_y) < 3.0:
                est_div_y = max(est_div_y, em_div_rate)
            elif em_div_rate > 0 and est_div_y == 0:
                est_div_y = em_div_rate

            ind_fallback = _EN_SECTOR_ZH.get(nq["en_sector"], nq["en_sector"] or "美股综合")
            universe[nq["code"]] = {
                "market": "US",
                "code": nq["code"],
                "em_code": em_code,
                "secucode": sec_code,
                "name": zh_name,
                "en_name": nq["en_name"],
                "industry": ind_fallback,
                "en_sector": nq["en_sector"],
                "en_industry": nq["en_industry"],
                "country": nq["country"],
                "org_type": org_type,
                "sec_type": sec_type,
                "is_adr": sec_type == "美国存托凭证",
                "price": nq["price"],
                "market_cap": nq["market_cap"],
                "turnover": nq["turnover"],
                "pe_ttm": _safe_float(em.get("PE_TTM")),
                "pb": _safe_float(em.get("PB")),
                "em_div_yield": round(min(est_div_y, 30.0), 2),
                "em_gpr": _safe_float(em.get("SALE_GPR")),
                "em_npr": _safe_float(em.get("SALE_NPR")),
                "issued_shares": _safe_float(em.get("ISSUED_COMMON_SHARES")),
            }
    else:
        for em_code, em in em_map.items():
            if em_code in _US_DUAL_CLASS_DROP or len(em_code) > 6:
                continue
            mc = _safe_float(em.get("TOTAL_MARKET_CAP"), 0.0) or 0.0
            sh = _safe_float(em.get("ISSUED_COMMON_SHARES"), 0.0) or 0.0
            if mc < config.US_MIN_MCAP_USD or sh <= 0:
                continue
            px = mc / sh
            if px < config.US_MIN_PRICE_USD:
                continue
            code = em_code.replace("_", ".")
            universe[code] = {
                "market": "US",
                "code": code,
                "em_code": em_code,
                "secucode": str(em.get("SECUCODE") or f"{em_code}.N"),
                "name": str(em.get("SECURITY_NAME_ABBR") or code).strip(),
                "en_name": code,
                "industry": "美股综合",
                "en_sector": "",
                "en_industry": "",
                "country": "United States",
                "org_type": str(em.get("ORG_TYPE") or "一般企业").strip(),
                "sec_type": str(em.get("SECURITY_TYPE") or "美股").strip(),
                "is_adr": str(em.get("SECURITY_TYPE") or "") == "美国存托凭证",
                "price": round(px, 2),
                "market_cap": mc,
                "turnover": 0.0,
                "pe_ttm": _safe_float(em.get("PE_TTM")),
                "pb": _safe_float(em.get("PB")),
                "em_div_yield": round(min(_safe_float(em.get("DIVIDEND_RATE"), 0.0) or 0.0, 30.0), 2),
                "em_gpr": _safe_float(em.get("SALE_GPR")),
                "em_npr": _safe_float(em.get("SALE_NPR")),
                "issued_shares": sh,
            }

    logger.info(
        "US investable universe (>=$5B & active): %d stocks (ordinary=%d, ADR=%d)",
        len(universe),
        sum(1 for x in universe.values() if not x["is_adr"]),
        sum(1 for x in universe.values() if x["is_adr"]),
    )
    return universe


def fetch_us_batch_buybacks(
    session: requests.Session, as_of: datetime
) -> dict[str, float]:
    """Batch-fetch USD share repurchases from RPT_USSK_FN_CASHFLOW for stage-1 buyback king discovery."""
    start_ann = (as_of - timedelta(days=560)).strftime("%Y-%m-%d")
    start_ytd = (as_of - timedelta(days=260)).strftime("%Y-%m-%d")
    bb_usd: dict[str, float] = {}

    queries = [
        (f'(ITEM_NAME="回购股份")(CURRENCY="美元")(DATE_TYPE_CODE="001")(REPORT_DATE>=\'{start_ann}\')(AMOUNT<0)', 1.0, 6),
        (f'(ITEM_NAME="回购股份")(CURRENCY="美元")(DATE_TYPE_CODE="004")(REPORT_DATE>=\'{start_ytd}\')(AMOUNT<0)', 4.0 / 3.0, 5),
    ]
    for flt, scale, max_pages in queries:
        for page in range(1, max_pages + 1):
            try:
                r = session.get(
                    EM_DC_URL,
                    params={
                        "reportName": "RPT_USSK_FN_CASHFLOW",
                        "columns": "SECURITY_CODE,REPORT_DATE,AMOUNT",
                        "filter": flt,
                        "pageSize": "500",
                        "pageNumber": str(page),
                        "sortColumns": "AMOUNT",
                        "sortTypes": "1",
                    },
                    timeout=config.REQUEST_TIMEOUT,
                )
                r.raise_for_status()
                res = r.json().get("result") or {}
                rows = res.get("data") or []
                for row in rows:
                    ec = str(row.get("SECURITY_CODE") or "").strip().upper()
                    amt = abs(_safe_float(row.get("AMOUNT"), 0.0) or 0.0) * scale
                    if ec and amt > 0:
                        # Prefer latest/annualized figure, ignoring obvious repo-financing spikes (> $200B)
                        if amt < 200_000_000_000:
                            bb_usd[ec] = max(bb_usd.get(ec, 0.0), amt)
                if page >= int(res.get("pages") or 1) or not rows:
                    break
            except Exception:
                break

    logger.info("US batch stage-1 USD buyback records loaded for %d stocks", len(bb_usd))
    return bb_usd


def _pivot_us_statement(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, float]]:
    """Group EastMoney US statement rows by (REPORT_DATE, DATE_TYPE_CODE) -> {ITEM_NAME: AMOUNT}."""
    by_key: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for r in rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        dtc = str(r.get("DATE_TYPE_CODE") or "001").strip()
        name = str(r.get("ITEM_NAME") or r.get("STD_ITEM_NAME") or "").strip()
        amt = _safe_float(r.get("AMOUNT"))
        if dt and name and amt is not None:
            by_key[(dt, dtc)][name] = amt
    return dict(by_key)


def _compute_us_cf_ttm(
    piv: dict[tuple[str, str], dict[str, float]],
    keys: tuple[str, ...],
    take_abs: bool = False,
) -> float | None:
    """Compute exact rolling TTM cashflow item from cumulative periods (001/004/002/003)."""
    def _pick(d: dict[str, float]) -> float | None:
        for k in keys:
            if k in d:
                return abs(d[k]) if take_abs else d[k]
        return None

    cum_keys = sorted(
        [(dt, dtc) for (dt, dtc) in piv if dtc in ("001", "004", "002", "003") and _pick(piv[(dt, dtc)]) is not None],
        key=lambda x: x[0],
        reverse=True,
    )
    if not cum_keys:
        return None

    latest_dt, latest_dtc = cum_keys[0]
    latest_val = _pick(piv[(latest_dt, latest_dtc)])
    if latest_val is None:
        return None
    if latest_dtc == "001":
        return latest_val

    # Latest is interim (004=9M, 002=6M, 003=3M): TTM = curr_cum + prev_annual - prev_same_cum
    try:
        dt_obj = datetime.strptime(latest_dt, "%Y-%m-%d")
    except ValueError:
        return latest_val

    prev_ann = None
    for dt, dtc in cum_keys:
        if dtc == "001" and dt < latest_dt:
            prev_ann = _pick(piv[(dt, dtc)])
            break
    prev_same = None
    for dt, dtc in cum_keys:
        if dtc == latest_dtc and dt < latest_dt:
            try:
                gap = (dt_obj - datetime.strptime(dt, "%Y-%m-%d")).days
            except ValueError:
                continue
            if 300 <= gap <= 430:
                prev_same = _pick(piv[(dt, dtc)])
                break

    if prev_ann is not None and prev_same is not None:
        return latest_val + prev_ann - prev_same
    if prev_ann is not None:
        return prev_ann
    return latest_val


def _compute_us_margins_and_growth(
    main_rows: list[dict[str, Any]],
    org_type: str,
    em_gpr: float | None,
    em_npr: float | None,
) -> dict[str, Any]:
    """Compute gross/net margin, latest single-quarter YoY, and rolling TTM YoY from EastMoney US main indicators."""
    out: dict[str, Any] = {
        "gross_margin": round(em_gpr, 2) if em_gpr is not None and -50 <= em_gpr <= 100 else None,
        "net_margin": round(em_npr, 2) if em_npr is not None and -200 <= em_npr <= 100 else None,
        "latest_q_label": "",
        "latest_q_rev_yoy": None,
        "latest_q_np_yoy": None,
        "ttm_rev_yoy": None,
        "ttm_np_yoy": None,
    }
    if not main_rows:
        return out

    # Cumulative periods only (001=12M, 004=9M, 002=6M, 003=3M)
    # Note: EastMoney US main indicator rows have REPORT_DATE, DATE_TYPE_CODE, OPERATE_INCOME / TOTAL_INCOME, PARENT_HOLDER_NETPROFIT
    by_cum: dict[tuple[str, str], dict[str, Any]] = {}
    for r in main_rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        dtc = str(r.get("DATE_TYPE_CODE") or "").strip()
        if dt and dtc in ("001", "004", "002", "003") and (dt, dtc) not in by_cum:
            by_cum[(dt, dtc)] = r

    if not by_cum:
        return out

    def _rev(r: dict[str, Any]) -> float | None:
        return _safe_float(r.get("OPERATE_INCOME")) or _safe_float(r.get("TOTAL_INCOME"))

    def _np(r: dict[str, Any]) -> float | None:
        return _safe_float(r.get("PARENT_HOLDER_NETPROFIT"))

    sorted_keys = sorted(by_cum.keys(), key=lambda x: x[0], reverse=True)
    latest_dt, latest_dtc = sorted_keys[0]
    latest_r = by_cum[(latest_dt, latest_dtc)]

    # Margins from latest report if missing
    gpr = _safe_float(latest_r.get("GROSS_PROFIT_RATIO"))
    npr = _safe_float(latest_r.get("NET_PROFIT_RATIO"))
    if out["gross_margin"] is None and gpr is not None and -50 <= gpr <= 100:
        out["gross_margin"] = round(gpr, 2)
    if out["net_margin"] is None and npr is not None and -200 <= npr <= 100:
        out["net_margin"] = round(npr, 2)
    if out["net_margin"] is None:
        rv, npv = _rev(latest_r), _np(latest_r)
        if rv and rv > 0 and npv is not None:
            nm = npv / rv * 100.0
            if -200 <= nm <= 100:
                out["net_margin"] = round(nm, 2)

    # Helper to find record matching dtc roughly `days_back` earlier
    def _find_prev(ref_dt: str, target_dtc: str, min_d: int, max_d: int) -> dict[str, Any] | None:
        try:
            ref_d = datetime.strptime(ref_dt, "%Y-%m-%d")
        except ValueError:
            return None
        for dt, dtc in sorted_keys:
            if dtc != target_dtc or dt >= ref_dt:
                continue
            try:
                gap = (ref_d - datetime.strptime(dt, "%Y-%m-%d")).days
            except ValueError:
                continue
            if min_d <= gap <= max_d:
                return by_cum[(dt, dtc)]
        return None

    q_num_map = {"003": "Q1", "002": "Q2", "004": "Q3", "001": "Q4"}
    prev_step_map = {"002": "003", "004": "002", "001": "004"}
    yr2 = latest_dt[2:4]
    out["latest_q_label"] = f"{yr2}{q_num_map.get(latest_dtc, 'Q')}单季"

    # Compute standalone single-quarter rev & NP for latest period and YoY-prior period
    def _standalone(dt: str, dtc: str) -> tuple[float | None, float | None]:
        cur = by_cum.get((dt, dtc))
        if not cur:
            return None, None
        if dtc == "003":
            return _rev(cur), _np(cur)
        prev_c = _find_prev(dt, prev_step_map[dtc], 60, 130)
        if not prev_c:
            return None, None
        r1, n1 = _rev(cur), _np(cur)
        r0, n0 = _rev(prev_c), _np(prev_c)
        return (
            (r1 - r0) if (r1 is not None and r0 is not None) else None,
            (n1 - n0) if (n1 is not None and n0 is not None) else None,
        )

    def _yoy(curr_v: float | None, prev_v: float | None) -> float | None:
        if curr_v is None or prev_v is None or prev_v <= 0:
            return None
        val = (curr_v - prev_v) / abs(prev_v) * 100.0
        return round(max(-500.0, min(999.0, val)), 2)

    q_rev, q_np = _standalone(latest_dt, latest_dtc)
    prev_y_r = _find_prev(latest_dt, latest_dtc, 320, 410)
    if prev_y_r is not None:
        prev_y_dt = str(prev_y_r.get("REPORT_DATE") or "")[:10]
        pq_rev, pq_np = _standalone(prev_y_dt, latest_dtc)
        out["latest_q_rev_yoy"] = _yoy(q_rev, pq_rev)
        out["latest_q_np_yoy"] = _yoy(q_np, pq_np)

    # Fallback if single-quarter unavailable: use cumulative YoY
    if out["latest_q_rev_yoy"] is None:
        yoy_r = _safe_float(latest_r.get("OPERATE_INCOME_YOY")) or _safe_float(latest_r.get("TOTAL_INCOME_YOY"))
        if yoy_r is not None:
            out["latest_q_rev_yoy"] = round(yoy_r, 2)
            out["latest_q_label"] = f"{yr2}{q_num_map.get(latest_dtc, 'FY')}"
    if out["latest_q_np_yoy"] is None:
        yoy_n = _safe_float(latest_r.get("PARENT_HOLDER_NETPROFIT_YOY"))
        if yoy_n is not None:
            out["latest_q_np_yoy"] = round(yoy_n, 2)

    # Rolling TTM YoY: TTM_curr = curr_cum + prev_ann - prev_same_cum (or curr_ann if 001)
    def _ttm_pair(dt: str, dtc: str) -> tuple[float | None, float | None]:
        cur = by_cum.get((dt, dtc))
        if not cur:
            return None, None
        if dtc == "001":
            return _rev(cur), _np(cur)
        p_ann = _find_prev(dt, "001", 30, 330)
        p_same = _find_prev(dt, dtc, 320, 410)
        if not p_ann or not p_same:
            return None, None
        rc, nc = _rev(cur), _np(cur)
        ra, na = _rev(p_ann), _np(p_ann)
        rs, ns = _rev(p_same), _np(p_same)
        return (
            (rc + ra - rs) if (rc is not None and ra is not None and rs is not None) else None,
            (nc + na - ns) if (nc is not None and na is not None and ns is not None) else None,
        )

    ttm_rev, ttm_np = _ttm_pair(latest_dt, latest_dtc)
    if prev_y_r is not None:
        prev_y_dt = str(prev_y_r.get("REPORT_DATE") or "")[:10]
        pttm_rev, pttm_np = _ttm_pair(prev_y_dt, latest_dtc)
        out["ttm_rev_yoy"] = _yoy(ttm_rev, pttm_rev)
        out["ttm_np_yoy"] = _yoy(ttm_np, pttm_np)

    return out


def _pick_us_top_holder(
    stock_holder_rows: list[dict[str, Any]],
    org_holder_rows: list[dict[str, Any]],
    as_of: datetime,
) -> tuple[str, float | None, str]:
    """Select the #1 shareholder & pct from EastMoney US insider/5%+ filings + 13F institutional holdings."""
    cutoff = (as_of - timedelta(days=540)).strftime("%Y-%m-%d")
    best_name, best_pct, best_dt = "", None, ""

    # 1. Check 13F institutional holdings (fresh quarterly data, e.g. BlackRock / Vanguard / Berkshire)
    if org_holder_rows:
        latest_org_dt = str(org_holder_rows[0].get("REPORT_DATE") or "")[:10]
        for r in org_holder_rows:
            dt = str(r.get("REPORT_DATE") or "")[:10]
            if dt != latest_org_dt:
                break
            pct = _safe_float(r.get("HOLD_RATIO"))
            name = str(r.get("ORG_NAME") or "").strip()
            if name and pct is not None and 0 < pct <= 100:
                if best_pct is None or pct > best_pct:
                    best_name, best_pct, best_dt = name, round(pct, 2), dt

    # 2. Check beneficial owners / 5%+ & insider filings (prefer if higher pct and reasonably fresh)
    if stock_holder_rows:
        recent_sh = [r for r in stock_holder_rows if str(r.get("END_DATE") or "")[:10] >= cutoff]
        if recent_sh:
            latest_sh_dt = str(recent_sh[0].get("END_DATE") or "")[:10]
            for r in recent_sh:
                dt = str(r.get("END_DATE") or "")[:10]
                if dt < (datetime.strptime(latest_sh_dt, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d"):
                    continue
                pct = _safe_float(r.get("TOTAL_EQUITY_RATIO"))
                name = str(r.get("HOLDER_NAME") or "").strip()
                if name and pct is not None and 0 < pct <= 100:
                    if best_pct is None or pct > best_pct:
                        best_name, best_pct, best_dt = name, round(pct, 2), dt

    return best_name, best_pct, best_dt


def _classify_us_ownership(
    code: str,
    country: str,
    top_holder_name: str,
    top_holder_pct: float | None,
) -> tuple[str, str]:
    """Classify US-listed company ownership type & controller label cleanly."""
    if code in US_OWNERSHIP_OVERRIDES:
        return US_OWNERSHIP_OVERRIDES[code]
    ctry = (country or "").strip()
    if ctry == "China":
        return "民企", (top_holder_name[:18] if top_holder_name else "中概民企")
    # Institutional asset managers -> widely held public company
    inst_kw = (
        "vanguard", "blackrock", "state street", "fmr ", "fidelity", "capital world",
        "capital research", "geode", "t. rowe", "morgan stanley", "jpmorgan", "bank of america",
        "norges bank", "invesco", "wellington", "goldman sachs", "ubs ", "northern trust",
    )
    h_low = (top_holder_name or "").lower()
    is_inst = any(k in h_low for k in inst_kw)
    if top_holder_name and (top_holder_pct or 0) >= 20.0 and not is_inst:
        return "外资", top_holder_name[:22]
    if ctry == "United States":
        return "外资", "美资公众(机构分散持股)"
    return "外资", f"{ctry or '境外'}公众(机构分散持股)"


def fetch_us_buyback_10y(
    session: requests.Session,
    secucode: str,
    market_cap: float,
    price: float,
    macro: dict[str, Any],
    as_of: datetime,
    split_events: list[tuple[datetime, float]] | None = None,
    eq_pts: list[tuple[datetime, float]] | None = None,
    gross_buyback_usd: float = 0.0,
    net_buyback_yield: float = 0.0,
) -> dict[str, Any]:
    """Fetch 10-year (2016..2025) + TTM US cash buybacks (亿美元) & split-adjusted net share reduction (万股)."""
    target_years = [str(as_of.year - i) for i in range(10, 0, -1)]
    flt_code = f'(SECUCODE="{secucode}")'

    # 1. Split events (needed if called standalone during backfill)
    if split_events is None:
        split_rows = _fetch_us_dc(session, "RPT_USF10_SH_SPLIT", flt_code, page_size=15, sort_col="EX_DIVIDEND_DATE")
        split_events = _parse_split_events(split_rows)

    # 2. 10+ years of annual cash buybacks + latest YTD current-year buyback (RPT_USSK_FN_CASHFLOW)
    bb_rows = _fetch_us_dc(
        session,
        "RPT_USSK_FN_CASHFLOW",
        f'{flt_code}(DATE_TYPE_CODE in ("001","004","002","003"))(ITEM_NAME in ("回购股份","购回股份","回购普通股"))',
        page_size=60,
        sort_col="REPORT_DATE",
        columns="REPORT_DATE,DATE_TYPE_CODE,ITEM_NAME,AMOUNT,CURRENCY",
    )
    amt_by_yr: dict[str, float] = {}
    ytd_cur_candidates: list[tuple[int, str, float]] = []
    dtc_rank = {"001": 4, "004": 3, "002": 2, "003": 1}
    cur_yr_str = str(as_of.year)
    for r in bb_rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        dtc = str(r.get("DATE_TYPE_CODE") or "")
        amt_raw = abs(_safe_float(r.get("AMOUNT"), 0.0) or 0.0)
        if len(dt) != 10 or amt_raw <= 0:
            continue
        amt_usd = amt_raw * _fx_to_usd(r.get("CURRENCY"), macro)
        # Filter mREIT repo-financing cashflow anomalies (e.g. AGNC)
        if market_cap > 0 and amt_usd > market_cap * 0.45:
            continue
        yr = dt[:4]
        if dtc == "001" and yr in target_years:
            amt_by_yr[yr] = max(amt_by_yr.get(yr, 0.0), amt_usd / 1e8)
        elif yr == cur_yr_str and dtc in dtc_rank:
            ytd_cur_candidates.append((dtc_rank[dtc], dt, amt_usd / 1e8))

    ytd_extra_amt = 0.0
    if ytd_cur_candidates:
        ytd_cur_candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        ytd_extra_amt = ytd_cur_candidates[0][2]

    # 3. 10+ years of split-adjusted issued share counts (RPT_US10_INFO_EQUITY)
    if eq_pts is None:
        eq_rows = _fetch_us_dc(
            session,
            "RPT_US10_INFO_EQUITY",
            flt_code,
            page_size=140,
            sort_col="CHANGE_DATE",
            columns="CHANGE_DATE,ISSUED_COMMON_SHARES",
        )
        eq_pts = []
        for r in eq_rows:
            dt_s = str(r.get("CHANGE_DATE") or "")[:10]
            sh = _safe_float(r.get("ISSUED_COMMON_SHARES"))
            if len(dt_s) == 10 and sh and sh > 0:
                try:
                    dt_o = datetime.strptime(dt_s, "%Y-%m-%d")
                    eq_pts.append((dt_o, sh * _split_factor_after(dt_o, split_events)))
                except ValueError:
                    continue
        eq_pts.sort(key=lambda x: x[0], reverse=True)

    # Latest split-adjusted share count per calendar year (2014..2026)
    yr_end_sh: dict[str, float] = {}
    for dt_o, sh_adj in eq_pts:
        y = str(dt_o.year)
        if y not in yr_end_sh:
            yr_end_sh[y] = sh_adj

    sh_by_yr: dict[str, float] = {}
    for y in target_years:
        sh_curr = yr_end_sh.get(y)
        sh_prev = yr_end_sh.get(str(int(y) - 1))
        if sh_curr and sh_prev and sh_prev > 0:
            diff = sh_prev - sh_curr
            red_pct = diff / sh_prev * 100.0
            # Guard against corporate spin-offs (>25% single-year jump) and only credit positive net shrinkage
            if diff > 0 and red_pct <= 25.0 and (amt_by_yr.get(y, 0.0) > 0 or red_pct <= 12.0):
                sh_by_yr[y] = round(diff / 1e4, 1)
            else:
                sh_by_yr[y] = 0.0
        else:
            sh_by_yr[y] = 0.0

    ytd_extra_sh = 0.0
    if cur_yr_str in yr_end_sh and str(as_of.year - 1) in yr_end_sh:
        sh_p = yr_end_sh[str(as_of.year - 1)]
        sh_c = yr_end_sh[cur_yr_str]
        if sh_p > 0 and sh_p > sh_c and (sh_p - sh_c) / sh_p <= 0.25:
            ytd_extra_sh = round((sh_p - sh_c) / 1e4, 1)

    # TTM net share reduction (aligned with net_buyback_yield so SBC-offset stocks show 0 net shrinkage)
    cur_shares = eq_pts[0][1] if eq_pts else (market_cap / price if (market_cap > 0 and price > 0) else 0.0)
    ttm_sh_wan = 0.0
    if net_buyback_yield > 0 and cur_shares > 0:
        if len(eq_pts) >= 2:
            dt_now, sh_now = eq_pts[0]
            best_prev = None
            best_diff = 9999
            for dt_p, sh_p in eq_pts[1:]:
                span = (dt_now - dt_p).days
                if 220 <= span <= 500 and abs(span - 365) < best_diff:
                    best_diff = abs(span - 365)
                    best_prev = (sh_p, span)
            if best_prev and best_prev[0] > sh_now:
                ann_sh = (best_prev[0] - sh_now) * (365.0 / best_prev[1])
                if ann_sh / best_prev[0] <= 0.22:
                    ttm_sh_wan = round(ann_sh / 1e4, 1)
        if ttm_sh_wan <= 0:
            ttm_sh_wan = round(cur_shares * (net_buyback_yield / 100.0) / 1e4, 1)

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

    # 4. 10-year split-adjusted net total share count change % (baseline 2015..2019 -> latest)
    shares_chg_10y_pct: float | None = None
    if yr_end_sh and eq_pts:
        old_cands = sorted(y for y in yr_end_sh if str(as_of.year - 11) <= y <= str(as_of.year - 7))
        if old_cands:
            sh_start = yr_end_sh[old_cands[0]]
            sh_latest = eq_pts[0][1]
            if sh_start > 0 and sh_latest > 0:
                chg = (sh_latest - sh_start) / sh_start * 100.0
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
        "ttm_buyback_amt": round(gross_buyback_usd / 1e8, 2),
        "ttm_buyback_shares": round(ttm_sh_wan, 1),
        "buyback_10y_amt_total": round(amt_10y_tot + ytd_extra_amt, 2),
        "buyback_10y_shares_total": round(sh_10y_tot + ytd_extra_sh, 1),
        "buyback_years_10y": bb_years_10y,
        "shares_chg_10y_pct": shares_chg_10y_pct,
        "cancel_pct_10y": cancel_pct_10y,
        "buyback_10y_other_amt": 0.0,
        "buyback_10y_basis": "年报现金回购额 + 拆股复权后真实净缩股数（已扣SBC股权激励稀释）",
    }


def fetch_us_deep_detail(
    session: requests.Session,
    item: dict[str, Any],
    macro: dict[str, Any],
    as_of: datetime,
) -> dict[str, Any]:
    """Fetch complete 10Y dividends, split-adjusted true net share reduction, cashflows, BS, profile & segments."""
    code = item["code"]
    em_code = item["em_code"]
    org_type = item.get("org_type") or "一般企业"
    flt_code = f'(SECURITY_CODE="{em_code}")'

    # 1. Company profile (Chinese)
    prof_rows = _fetch_us_dc(session, "RPT_USF10_INFO_ORGPROFILE", flt_code, page_size=1)
    prof = prof_rows[0] if prof_rows else {}
    raw_ind = str(prof.get("BELONG_INDUSTRY") or "").strip()
    industry = raw_ind.split("、")[0].split(",")[0].strip() if raw_ind else item["industry"]
    if len(industry) > 14:
        industry = industry[:14]
    reg_place = str(prof.get("REG_PLACE") or prof.get("COUNTRY") or item.get("country") or "").strip()
    org_name = str(prof.get("ORG_NAME") or item["name"]).strip()
    company_profile = clean_company_profile(prof.get("ORG_PROFILE") or "")

    fin_flag = _is_financial(industry, org_type=org_type, sector=item.get("en_sector", ""))
    cyc_flag = _is_cyclical(industry, sector=item.get("en_sector", ""))

    # 2. Tax tier by domicile
    cn_tax_rate, std_tax_rate, tax_label = _classify_us_tax(item.get("country", ""), reg_place, item.get("sec_type", ""))

    # 3. Main financial indicators (General / Bank / Insurance)
    if org_type == "银行":
        main_tbl = "RPT_USF10_FN_BMAININDICATOR"
    elif org_type == "保险":
        main_tbl = "RPT_USF10_FN_IMAININDICATOR"
    else:
        main_tbl = "RPT_USF10_FN_GMAININDICATOR"
    main_rows = _fetch_us_dc(session, main_tbl, flt_code, page_size=28, sort_col="REPORT_DATE")
    if not main_rows and main_tbl != "RPT_USF10_FN_GMAININDICATOR":
        main_rows = _fetch_us_dc(session, "RPT_USF10_FN_GMAININDICATOR", flt_code, page_size=28, sort_col="REPORT_DATE")

    annuals = [r for r in main_rows if str(r.get("DATE_TYPE_CODE")) == "001"][:6]
    latest_any = main_rows[0] if main_rows else {}
    latest_ann = annuals[0] if annuals else latest_any
    fin_currency = str(latest_any.get("CURRENCY") or latest_any.get("CURRENCY_ABBR") or "USD")
    fx_usd = _fx_to_usd(fin_currency, macro)

    # 4. Stock splits (for post-split 10Y DPS & 1Y share count alignment)
    split_rows = _fetch_us_dc(session, "RPT_USF10_SH_SPLIT", flt_code, page_size=15, sort_col="EX_DIVIDEND_DATE")
    split_events = _parse_split_events(split_rows)

    # 5. 10-year Dividend History + Exact 365-day Rolling TTM Dividends
    div_rows = _fetch_us_dc(session, "RPT_USF10_INFO_DIVIDEND", flt_code, page_size=80, sort_col="EX_DIVIDEND_DATE")
    cutoff_365 = as_of - timedelta(days=365)
    target_years = [str(y) for y in range(as_of.year - 10, as_of.year)]  # e.g. 2016..2025
    target_years_5 = target_years[-5:]

    dps_by_year: dict[str, float] = defaultdict(float)
    ttm_reg_dps = 0.0
    ttm_spec_dps = 0.0
    seen_div_keys: set[tuple[str, str]] = set()

    for r in div_rows:
        atype = str(r.get("ASSIGN_TYPE") or "").lower()
        aperiod = str(r.get("ASSIGN_PERIOD") or "")
        if atype and atype not in ("cash", "special cash", "dividend", "现金", "分红", "股息") and "cash" not in atype and "息" not in atype:
            continue
        ex_str = str(r.get("EX_DIVIDEND_DATE") or r.get("BONUS_PAY_DATE") or "")[:10]
        if len(ex_str) != 10:
            continue
        plan = str(r.get("PLAN_EXPLAIN") or "")
        dk = (ex_str, plan)
        if dk in seen_div_keys:
            continue
        seen_div_keys.add(dk)

        dps_raw, is_spec = _parse_us_dps_usd(plan, macro)
        is_spec = is_spec or ("special" in atype) or ("特殊" in aperiod) or ("特别" in aperiod)
        if dps_raw <= 0:
            continue
        try:
            ex_dt = datetime.strptime(ex_str, "%Y-%m-%d")
        except ValueError:
            continue
        # Adjust historical DPS for any stock splits strictly after ex_dt
        adj_dps = dps_raw / _split_factor_after(ex_dt, split_events)

        if cutoff_365 <= ex_dt <= as_of + timedelta(days=5):
            if is_spec:
                ttm_spec_dps += adj_dps
            else:
                ttm_reg_dps += adj_dps

        yr = ex_str[:4]
        if yr in target_years:
            dps_by_year[yr] += adj_dps

    ttm_total_dps = ttm_reg_dps + ttm_spec_dps
    price = item["price"]
    gross_div_yield = (ttm_total_dps / price * 100.0) if price > 0 else 0.0
    reg_div_yield = (ttm_reg_dps / price * 100.0) if price > 0 else 0.0
    spec_div_yield = (ttm_spec_dps / price * 100.0) if price > 0 else 0.0

    # Sanity cap for corrupted split/ADR dividend records
    if gross_div_yield > 25.0 and item.get("em_div_yield", 0.0) > 0 and item["em_div_yield"] < 18.0:
        gross_div_yield = item["em_div_yield"]
        reg_div_yield = gross_div_yield
        spec_div_yield = 0.0
        ttm_total_dps = price * gross_div_yield / 100.0
        ttm_reg_dps = ttm_total_dps

    div_10y = [{"year": y, "dps": round(dps_by_year.get(y, 0.0), 4)} for y in target_years]
    div_5y = div_10y[-5:]
    dps_vals_5 = [x["dps"] for x in div_5y]
    div_years_paid = sum(1 for v in dps_vals_5 if v > 0)
    div_years_paid_10y = sum(1 for x in div_10y if x["dps"] > 0)
    div_cuts = 0
    div_grows = 0
    for i in range(1, len(dps_vals_5)):
        if dps_vals_5[i - 1] > 0:
            if dps_vals_5[i] < dps_vals_5[i - 1] * 0.95:
                div_cuts += 1
            elif dps_vals_5[i] > dps_vals_5[i - 1] * 1.01:
                div_grows += 1

    dps_cagr = None
    if dps_vals_5[0] > 0 and dps_vals_5[-1] > 0:
        dps_cagr = round(((dps_vals_5[-1] / dps_vals_5[0]) ** (1.0 / 4.0) - 1.0) * 100.0, 2)
    dps_cagr_10y = None
    if div_10y[0]["dps"] > 0 and div_10y[-1]["dps"] > 0:
        dps_cagr_10y = round(((div_10y[-1]["dps"] / div_10y[0]["dps"]) ** (1.0 / 9.0) - 1.0) * 100.0, 2)

    # Latest annual payout ratio: for ADRs avoid ordinary-share EPS vs ADR DPS mismatch by using PE_TTM * div_yield
    payout_ratio = None
    if item.get("is_adr"):
        if item.get("pe_ttm") and item["pe_ttm"] > 0 and gross_div_yield > 0:
            pr = gross_div_yield * item["pe_ttm"]
            if 0 < pr <= 1500:
                payout_ratio = round(pr, 1)
    else:
        ann_eps_raw = _safe_float(latest_ann.get("BASIC_EPS")) or _safe_float(latest_ann.get("BASIC_EPS_CS")) or _safe_float(latest_ann.get("DILUTED_EPS"))
        ann_eps_usd = ann_eps_raw * fx_usd if ann_eps_raw is not None else None
        ann_rep_str = str(latest_ann.get("REPORT_DATE") or "")[:10]
        if ann_eps_usd is not None and ann_eps_usd > 0 and len(ann_rep_str) == 10 and split_events:
            try:
                sf = _split_factor_after(datetime.strptime(ann_rep_str, "%Y-%m-%d"), split_events)
                if sf != 1.0 and item.get("pe_ttm") and item["pe_ttm"] > 0 and price > 0:
                    implied_eps = price / item["pe_ttm"]
                    if abs(ann_eps_usd / sf - implied_eps) < abs(ann_eps_usd - implied_eps):
                        ann_eps_usd /= sf
            except ValueError:
                pass
        ann_yr = ann_rep_str[:4]
        ann_dps_for_pr = dps_by_year.get(ann_yr, 0.0) or (dps_vals_5[-1] if dps_vals_5 else 0.0) or ttm_total_dps
        if ann_eps_usd is not None and ann_eps_usd > 0 and ann_dps_for_pr > 0:
            pr = ann_dps_for_pr / ann_eps_usd * 100.0
            if 0 < pr <= 1500:
                payout_ratio = round(pr, 1)
        elif item.get("pe_ttm") and item["pe_ttm"] > 0 and gross_div_yield > 0:
            pr = gross_div_yield * item["pe_ttm"]
            if 0 < pr <= 1500:
                payout_ratio = round(pr, 1)

    # 6. Cash Flow Statement (RPT_USSK_FN_CASHFLOW) -> TTM & 3Y Annual OCF, Capex, FCF, Buybacks, Dividends
    cf_rows = _fetch_us_dc(
        session,
        "RPT_USSK_FN_CASHFLOW",
        f'{flt_code}(DATE_TYPE_CODE in ("001","004","002","003"))',
        page_size=320,
        sort_col="REPORT_DATE",
        columns="REPORT_DATE,DATE_TYPE_CODE,ITEM_NAME,AMOUNT,CURRENCY",
    )
    cf_currency = str(cf_rows[0].get("CURRENCY") or fin_currency) if cf_rows else fin_currency
    cf_fx = _fx_to_usd(cf_currency, macro)
    cf_piv = _pivot_us_statement(cf_rows)

    ocf_keys = ("经营活动产生的现金流量净额",)
    capex_keys = ("购买固定资产", "购建固定资产", "资本支出", "购置物业、厂房及设备")
    bb_keys = ("回购股份", "购回股份", "回购普通股")
    iss_keys = ("发行股份", "发行普通股")
    div_cf_keys = ("股息支付", "支付股利", "派发股息", "普通股股息支付")

    ocf_ttm_raw = _compute_us_cf_ttm(cf_piv, ocf_keys, take_abs=False)
    capex_ttm_raw = _compute_us_cf_ttm(cf_piv, capex_keys, take_abs=True)
    bb_ttm_raw = _compute_us_cf_ttm(cf_piv, bb_keys, take_abs=True) or 0.0
    iss_ttm_raw = max(0.0, _compute_us_cf_ttm(cf_piv, iss_keys, take_abs=False) or 0.0)
    div_cf_ttm_raw = _compute_us_cf_ttm(cf_piv, div_cf_keys, take_abs=True) or 0.0

    ocf_ttm_usd = ocf_ttm_raw * cf_fx if ocf_ttm_raw is not None else None
    capex_ttm_usd = capex_ttm_raw * cf_fx if capex_ttm_raw is not None else None
    fcf_ttm_usd = (ocf_ttm_usd - (capex_ttm_usd or 0.0)) if ocf_ttm_usd is not None else None
    gross_buyback_usd = bb_ttm_raw * cf_fx
    issuance_usd = 0.0 if fin_flag else (iss_ttm_raw * cf_fx)
    div_paid_usd = div_cf_ttm_raw * cf_fx

    # 3-year Annual Cashflow history
    ann_cf_dates = sorted({dt for (dt, dtc) in cf_piv if dtc == "001"}, reverse=True)[:4]
    fcf_history: list[dict[str, Any]] = []
    fcf_ann_vals: list[float] = []
    ocf_ann_vals: list[float] = []
    capex_ann_vals: list[float] = []
    for dt in reversed(ann_cf_dates):
        dmap = cf_piv[(dt, "001")]
        ocf_v = next((dmap[k] * cf_fx for k in ocf_keys if k in dmap), None)
        cap_v = next((abs(dmap[k]) * cf_fx for k in capex_keys if k in dmap), 0.0)
        if ocf_v is not None:
            fcf_v = ocf_v - cap_v
            fcf_ann_vals.append(fcf_v)
            ocf_ann_vals.append(ocf_v)
            capex_ann_vals.append(cap_v)
            fcf_history.append({
                "year": dt[:4],
                "ocf": round(ocf_v / 1e8, 2),
                "fcf": round(fcf_v / 1e8, 2),
                "capex": round(cap_v / 1e8, 2),
            })

    fcf_3y_avg = (sum(fcf_ann_vals[-3:]) / len(fcf_ann_vals[-3:])) if fcf_ann_vals else fcf_ttm_usd
    fcf_positive_years = sum(1 for v in fcf_ann_vals[-3:] if v > 0)
    capex_trend_down = len(capex_ann_vals) >= 2 and capex_ann_vals[-1] < capex_ann_vals[-2] * 0.92

    # 7. True Net Share Reduction via RPT_US10_INFO_EQUITY (10+ yr history: deducts SBC/RSU dilution & destroys mREIT repo noise!)
    eq_rows = _fetch_us_dc(
        session,
        "RPT_US10_INFO_EQUITY",
        flt_code,
        page_size=140,
        sort_col="CHANGE_DATE",
        columns="CHANGE_DATE,ISSUED_COMMON_SHARES",
    )
    eq_pts: list[tuple[datetime, float]] = []
    for r in eq_rows:
        dt_s = str(r.get("CHANGE_DATE") or "")[:10]
        sh = _safe_float(r.get("ISSUED_COMMON_SHARES"))
        if len(dt_s) == 10 and sh and sh > 0:
            try:
                dt_o = datetime.strptime(dt_s, "%Y-%m-%d")
                # Put on current post-split basis
                eq_pts.append((dt_o, sh * _split_factor_after(dt_o, split_events)))
            except ValueError:
                continue
    eq_pts.sort(key=lambda x: x[0], reverse=True)

    mcap = item["market_cap"]
    # Filter absurd repo-agreement cashflow anomalies (e.g. mREITs like AGNC)
    if gross_buyback_usd > mcap * 0.35:
        gross_buyback_usd = 0.0
    gross_buyback_yield = (gross_buyback_usd / mcap * 100.0) if mcap > 0 else 0.0
    cash_net_buyback_yield = (max(0.0, gross_buyback_usd - issuance_usd) / mcap * 100.0) if mcap > 0 else 0.0
    dilution_ratio = (issuance_usd / mcap * 100.0) if (issuance_usd > 0 and mcap > 0) else 0.0

    net_buyback_yield = 0.0
    buyback_note = ""
    net_sh_red: float | None = None

    if len(eq_pts) >= 2:
        dt_now, sh_now = eq_pts[0]
        # Find share count ~365 days before dt_now (accept 220..500 days)
        best_prev = None
        best_diff = 9999
        for dt_p, sh_p in eq_pts[1:]:
            span = (dt_now - dt_p).days
            if 220 <= span <= 500 and abs(span - 365) < best_diff:
                best_diff = abs(span - 365)
                best_prev = (dt_p, sh_p, span)
        if best_prev:
            _, sh_old, span = best_prev
            if sh_old > 0:
                raw_red = (sh_old - sh_now) / sh_old * 100.0
                # Annualize gently if span differs from 365d
                ann_red = raw_red * (365.0 / span)
                # Guard against corporate spin-off / restructuring jump (> 22% shrink in 1 yr)
                if ann_red <= 22.0:
                    net_sh_red = max(0.0, ann_red)

    if gross_buyback_usd > 0 and gross_buyback_yield >= 0.05:
        amt_b = gross_buyback_usd / 1e9
        if net_sh_red is not None:
            # Strict institutional rule: net buyback yield cannot exceed actual net share shrinkage or cash gross rate
            net_buyback_yield = min(net_sh_red, gross_buyback_yield, 18.0)
            if net_buyback_yield >= 0.05:
                buyback_note = (
                    f"TTM现金回购${amt_b:.1f}B(毛回购率{gross_buyback_yield:.2f}%)，"
                    f"扣SBC/增发后真实净缩股{net_buyback_yield:.2f}%"
                )
            else:
                net_buyback_yield = 0.0
                buyback_note = (
                    f"TTM现金回购${amt_b:.1f}B(毛回购率{gross_buyback_yield:.2f}%)，"
                    f"但总股本未净缩减(被SBC股权激励抵消)，计入净回购0.00%"
                )
        else:
            # Fallback if equity history unavailable (mostly foreign ADRs): conservative cash net capped at 12%
            net_buyback_yield = min(cash_net_buyback_yield, 12.0)
            buyback_note = f"TTM现金回购${amt_b:.1f}B(毛回购率{gross_buyback_yield:.2f}%)，计入净回购{net_buyback_yield:.2f}%"

    # 8. Dual-channel after-tax Shareholder Returns (US W-8BEN 10% vs Non-Treaty/HK 30%; Buybacks 0% in ALL channels!)
    cn_reg_div = reg_div_yield * (1.0 - cn_tax_rate)
    cn_tot_div = gross_div_yield * (1.0 - cn_tax_rate)
    cn_sr_reg = cn_reg_div + net_buyback_yield
    cn_sr_tot = cn_tot_div + net_buyback_yield

    std_reg_div = reg_div_yield * (1.0 - std_tax_rate)
    std_tot_div = gross_div_yield * (1.0 - std_tax_rate)
    std_sr_reg = std_reg_div + net_buyback_yield
    std_sr_tot = std_tot_div + net_buyback_yield

    pretax_sr_reg = reg_div_yield + net_buyback_yield
    pretax_sr_tot = gross_div_yield + net_buyback_yield

    # Smoothed FCF coverage against total shareholder payout (cash div + net buyback)
    div_payout_est = div_paid_usd if div_paid_usd > 0 else (mcap * gross_div_yield / 100.0)
    bb_payout_est = mcap * net_buyback_yield / 100.0
    total_payout_usd = div_payout_est + bb_payout_est
    fcf_for_cov = None
    if fcf_ttm_usd is not None and fcf_3y_avg is not None:
        fcf_for_cov = 0.5 * fcf_ttm_usd + 0.5 * fcf_3y_avg
    elif fcf_ttm_usd is not None:
        fcf_for_cov = fcf_ttm_usd
    elif fcf_3y_avg is not None:
        fcf_for_cov = fcf_3y_avg
    fcf_coverage = None
    if not fin_flag and fcf_for_cov is not None and total_payout_usd > 0:
        fcf_coverage = round(max(-10.0, min(15.0, fcf_for_cov / total_payout_usd)), 2)

    # 9. Balance Sheet (RPT_USF10_FN_BALANCE)
    bs_rows = _fetch_us_dc(
        session,
        "RPT_USF10_FN_BALANCE",
        flt_code,
        page_size=140,
        sort_col="REPORT_DATE",
        columns="REPORT_DATE,DATE_TYPE_CODE,ITEM_NAME,AMOUNT,CURRENCY",
    )
    bs_piv = _pivot_us_statement(bs_rows)
    bs_latest = bs_piv[sorted(bs_piv.keys(), key=lambda x: x[0], reverse=True)[0]] if bs_piv else {}
    bs_fx = _fx_to_usd(bs_rows[0].get("CURRENCY") if bs_rows else fin_currency, macro)

    total_assets = bs_latest.get("总资产") or bs_latest.get("资产总计") or bs_latest.get("资产合计")
    total_liab = bs_latest.get("总负债") or bs_latest.get("负债合计") or bs_latest.get("负债总计")
    total_equity = (
        bs_latest.get("股东权益合计")
        or bs_latest.get("归属于母公司股东权益")
        or bs_latest.get("所有者权益合计")
    )
    cash_val = (bs_latest.get("现金及现金等价物") or 0.0) + (bs_latest.get("短期投资") or 0.0)
    short_debt = (
        (bs_latest.get("短期债务") or 0.0)
        + (bs_latest.get("短期借款") or 0.0)
        + (bs_latest.get("长期负债(本期部分)") or 0.0)
        + (bs_latest.get("资本租赁债务(流动)") or 0.0)
        + (bs_latest.get("应付票据(流动)") or 0.0)
    )
    long_debt = (
        (bs_latest.get("长期负债") or 0.0)
        + (bs_latest.get("长期借款") or 0.0)
        + (bs_latest.get("应付债券") or 0.0)
        + (bs_latest.get("资本租赁债务(非流动)") or 0.0)
    )
    interest_debt = short_debt + long_debt
    goodwill = bs_latest.get("商誉") or 0.0

    debt_asset_ratio = _safe_float(latest_any.get("DEBT_ASSET_RATIO")) or _safe_float(latest_any.get("DEBT_RATIO"))
    if debt_asset_ratio is None and total_assets and total_assets > 0 and total_liab is not None:
        debt_asset_ratio = total_liab / total_assets * 100.0
    interest_debt_ratio = (
        round(interest_debt / total_assets * 100.0, 2)
        if (not fin_flag and total_assets and total_assets > 0)
        else None
    )
    net_debt_to_equity = (
        round((interest_debt - cash_val) / total_equity * 100.0, 1)
        if (not fin_flag and total_equity and total_equity > 0)
        else None
    )
    cash_to_short_debt = (
        round(min(9.99, cash_val / short_debt), 2)
        if (not fin_flag and short_debt > 0)
        else (9.99 if (not fin_flag and cash_val > 0) else None)
    )
    goodwill_ratio = (
        round(goodwill / total_equity * 100.0, 1)
        if (not fin_flag and goodwill > 0 and total_equity and total_equity > 0)
        else None
    )

    # 10. Multi-year growth, ROE, ROIC, OCF/NP, profit stability
    ann_revs = [_safe_float(r.get("OPERATE_INCOME")) or _safe_float(r.get("TOTAL_INCOME")) for r in annuals]
    ann_nps = [_safe_float(r.get("PARENT_HOLDER_NETPROFIT")) for r in annuals]
    ann_roes = [_safe_float(r.get("ROE_AVG")) or _safe_float(r.get("ROE")) for r in annuals]
    ann_revs = [x for x in ann_revs if x is not None and x > 0]
    ann_nps_valid = [x for x in ann_nps if x is not None]
    ann_roes_valid = [x for x in ann_roes if x is not None and -100 <= x <= 200]

    rev_cagr = None
    if len(ann_revs) >= 3 and ann_revs[-1] > 0 and ann_revs[0] > 0:
        span_y = len(ann_revs) - 1
        rev_cagr = round(((ann_revs[0] / ann_revs[-1]) ** (1.0 / span_y) - 1.0) * 100.0, 2)
    np_cagr = None
    if len(ann_nps_valid) >= 3 and ann_nps_valid[-1] > 0 and ann_nps_valid[0] > 0:
        span_y = len(ann_nps_valid) - 1
        np_cagr = round(((ann_nps_valid[0] / ann_nps_valid[-1]) ** (1.0 / span_y) - 1.0) * 100.0, 2)

    roe_latest = ann_roes_valid[0] if ann_roes_valid else (_safe_float(latest_any.get("ROE_AVG")) or _safe_float(latest_any.get("ROE")))
    roe_3y_avg = round(sum(ann_roes_valid[:3]) / len(ann_roes_valid[:3]), 2) if ann_roes_valid else (round(roe_latest, 2) if roe_latest is not None else None)

    # Approximate ROIC = NP_latest / (Equity + InterestDebt - Cash)
    roic_3y_avg = None
    if not fin_flag and ann_nps_valid and total_equity is not None:
        ic = (total_equity + max(0.0, interest_debt - cash_val)) * bs_fx
        np_avg_usd = (sum(ann_nps_valid[:3]) / len(ann_nps_valid[:3])) * fx_usd
        if ic > 0 and np_avg_usd is not None:
            r_val = np_avg_usd / ic * 100.0
            if -50 <= r_val <= 150:
                roic_3y_avg = round(r_val, 2)

    ocf_to_np_3y = None
    if ocf_ann_vals and ann_nps_valid:
        n_m = min(3, len(ocf_ann_vals), len(ann_nps_valid))
        sum_ocf = sum(ocf_ann_vals[-n_m:])
        sum_np = sum(ann_nps_valid[:n_m]) * fx_usd
        if sum_np > 0:
            ocf_to_np_3y = round(max(-5.0, min(10.0, sum_ocf / sum_np)), 2)

    profit_cv = None
    profit_at_peak = False
    if len(ann_nps_valid) >= 3:
        mean_np = sum(ann_nps_valid) / len(ann_nps_valid)
        if mean_np > 0:
            var = sum((x - mean_np) ** 2 for x in ann_nps_valid) / len(ann_nps_valid)
            profit_cv = round(math.sqrt(var) / mean_np, 2)
            profit_at_peak = ann_nps_valid[0] >= max(ann_nps_valid) * 0.95 and (ann_nps_valid[0] > mean_np * 1.45)

    latest_rev_yoy = _safe_float(latest_any.get("OPERATE_INCOME_YOY")) or _safe_float(latest_any.get("TOTAL_INCOME_YOY"))
    latest_np_yoy = _safe_float(latest_any.get("PARENT_HOLDER_NETPROFIT_YOY"))
    gm_growth = _compute_us_margins_and_growth(main_rows, org_type, item.get("em_gpr"), item.get("em_npr"))

    # 11. Main Revenue Breakdown (RPT_USF10_INFO_PRODUCTSTRUCTURE, fallback REGIONSTRUCTURE)
    rev_segs: list[dict[str, Any]] = []
    rev_segs_period = ""
    prod_rows = _fetch_us_dc(
        session,
        "RPT_USF10_INFO_PRODUCTSTRUCTURE",
        flt_code,
        page_size=24,
        sort_col="REPORT_DATE,MBI_RATIO",
        sort_type="-1,-1",
        columns="REPORT_DATE,REPORT_NAME,PRODUCT_NAME,MBI_RATIO,IS_TOTAL",
    )
    if prod_rows:
        latest_pdt = str(prod_rows[0].get("REPORT_DATE") or "")[:10]
        rev_segs_period = str(prod_rows[0].get("REPORT_NAME") or latest_pdt)
        for r in prod_rows:
            if str(r.get("REPORT_DATE") or "")[:10] != latest_pdt:
                continue
            if str(r.get("IS_TOTAL") or "0") == "1":
                continue
            pname = str(r.get("PRODUCT_NAME") or "").strip()
            pct = (_safe_float(r.get("MBI_RATIO"), 0.0) or 0.0) * 100.0
            if pname and pname not in ("总计", "合计", "抵消", "分部间抵消") and 1.0 <= pct <= 105.0:
                rev_segs.append({"name": pname[:22], "pct": round(pct, 1), "gm": None})
        rev_segs.sort(key=lambda x: x["pct"], reverse=True)
        rev_segs = rev_segs[:5]

    if not rev_segs:
        reg_rows = _fetch_us_dc(
            session,
            "RPT_USF10_INFO_REGIONSTRUCTURE",
            flt_code,
            page_size=18,
            sort_col="REPORT_DATE,MBI_RATIO",
            sort_type="-1,-1",
            columns="REPORT_DATE,REPORT_NAME,REGION_NAME,MBI_RATIO,IS_TOTAL",
        )
        if reg_rows:
            latest_rdt = str(reg_rows[0].get("REPORT_DATE") or "")[:10]
            rev_segs_period = str(reg_rows[0].get("REPORT_NAME") or latest_rdt)
            for r in reg_rows:
                if str(r.get("REPORT_DATE") or "")[:10] != latest_rdt or str(r.get("IS_TOTAL") or "0") == "1":
                    continue
                rname = str(r.get("REGION_NAME") or "").strip()
                pct = (_safe_float(r.get("MBI_RATIO"), 0.0) or 0.0) * 100.0
                if rname and rname not in ("总计", "合计") and 1.0 <= pct <= 105.0:
                    rev_segs.append({"name": rname[:22], "pct": round(pct, 1), "gm": None})
            rev_segs.sort(key=lambda x: x["pct"], reverse=True)
            rev_segs = rev_segs[:5]

    # 12. Major / Institutional Shareholders
    org_h_rows = _fetch_us_dc(
        session,
        "RPT_USF10_SH_ORGHOLDDETAILS",
        flt_code,
        page_size=5,
        sort_col="REPORT_DATE,HOLD_RATIO",
        sort_type="-1,-1",
        columns="REPORT_DATE,ORG_NAME,HOLD_RATIO",
    )
    sh_rows = _fetch_us_dc(
        session,
        "RPT_PCUSF10_STOCK_HOLDERS",
        f'{flt_code}(TOTAL_EQUITY_RATIO>0)',
        page_size=5,
        sort_col="END_DATE,TOTAL_EQUITY_RATIO",
        sort_type="-1,-1",
        columns="END_DATE,HOLDER_NAME,TOTAL_EQUITY_RATIO",
    )
    top_holder_name, top_holder_pct, holder_report_date = _pick_us_top_holder(sh_rows, org_h_rows, as_of)
    ownership_type, actual_controller = _classify_us_ownership(
        code, item.get("country", ""), top_holder_name, top_holder_pct
    )

    bb10 = fetch_us_buyback_10y(
        session,
        item.get("secucode") or f"{em_code}.N",
        mcap,
        price,
        macro,
        as_of,
        split_events=split_events,
        eq_pts=eq_pts,
        gross_buyback_usd=gross_buyback_usd,
        net_buyback_yield=net_buyback_yield,
    )

    return {
        **item,
        **bb10,
        "industry": industry,
        "org_name": org_name,
        "reg_place": reg_place,
        "ownership_type": ownership_type,
        "actual_controller": actual_controller,
        "top_holder_name": top_holder_name,
        "top_holder_pct": top_holder_pct,
        "holder_report_date": holder_report_date,
        "tax_label": tax_label,
        "hk_tax_rate": round(cn_tax_rate * 100.0, 1),      # Primary channel: China W-8BEN (10% for US)
        "sc_tax_rate": round(std_tax_rate * 100.0, 1),     # Secondary channel: Standard/HK (30% for US)
        "us_tax_cn": round(cn_tax_rate * 100.0, 1),
        "us_tax_std": round(std_tax_rate * 100.0, 1),
        "is_financial": fin_flag,
        "is_cyclical": cyc_flag,
        "is_stock_connect": not item["is_adr"],            # Repurposed on US tab: True=US Ordinary, False=ADR
        "report_date": str(latest_any.get("REPORT_DATE") or "")[:10],
        "ttm_regular_dps": round(ttm_reg_dps, 4),
        "ttm_special_dps": round(ttm_spec_dps, 4),
        "ttm_total_dps": round(ttm_total_dps, 4),
        "div_yield_ttm": round(gross_div_yield, 2),
        "regular_div_yield_ttm": round(reg_div_yield, 2),
        "special_div_yield_ttm": round(spec_div_yield, 2),
        "gross_buyback_usd": round(gross_buyback_usd, 2),
        "gross_buyback_yield_ttm": round(gross_buyback_yield, 2),
        "buyback_yield_ttm": round(net_buyback_yield, 2),
        "buyback_note": buyback_note,
        "beats_2x_cgb": pretax_sr_tot >= 3.0 or pretax_sr_reg >= 2.5,
        # Pre-tax & dual-channel after-tax yields (mirrors HK naming so scoring & packing are unified)
        "shareholder_return_pretax": round(pretax_sr_tot, 2),
        "shareholder_return_pretax_regular": round(pretax_sr_reg, 2),
        "shareholder_return_hk": round(cn_sr_tot, 2),          # Primary: W-8BEN 10%
        "shareholder_return_hk_regular": round(cn_sr_reg, 2),
        "shareholder_return_sc": round(std_sr_tot, 2),         # Secondary: Standard 30%
        "shareholder_return_sc_regular": round(std_sr_reg, 2),
        "div_yield_hk": round(cn_tot_div, 2),
        "div_yield_sc": round(std_tot_div, 2),
        "shareholder_return_ttm": round(cn_sr_tot, 2),
        "shareholder_return_regular": round(cn_sr_reg, 2),
        "rev_cagr_5y": rev_cagr,
        "np_cagr_5y": np_cagr,
        "knp_cagr_5y": np_cagr,
        "rev_yoy_latest": round(latest_rev_yoy, 2) if latest_rev_yoy is not None else None,
        "np_yoy_latest": round(latest_np_yoy, 2) if latest_np_yoy is not None else None,
        "knp_yoy_latest": round(latest_np_yoy, 2) if latest_np_yoy is not None else None,
        "roe_latest": round(roe_latest, 2) if roe_latest is not None else None,
        "roe_3y_avg": roe_3y_avg,
        "roic_latest": roic_3y_avg,
        "roic_3y_avg": roic_3y_avg,
        "debt_asset_ratio": round(debt_asset_ratio, 2) if debt_asset_ratio is not None else None,
        "interest_debt_ratio": interest_debt_ratio,
        "net_debt_to_equity": net_debt_to_equity,
        "cash_to_short_debt": cash_to_short_debt,
        "contract_liab_ratio": None,
        "goodwill_ratio": goodwill_ratio,
        "ocf_ttm_b": round(ocf_ttm_usd / 1e8, 2) if ocf_ttm_usd is not None else None,     # 亿美元
        "fcf_ttm_b": round(fcf_ttm_usd / 1e8, 2) if fcf_ttm_usd is not None else None,
        "fcf_3y_avg_b": round(fcf_3y_avg / 1e8, 2) if fcf_3y_avg is not None else None,
        "capex_ttm_b": round(capex_ttm_usd / 1e8, 2) if capex_ttm_usd is not None else None,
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
        "hist_yield_percentile": None,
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
        "rev_breakdown": rev_segs,
        "rev_breakdown_period": rev_segs_period,
    }


def collect_us_dataset(macro: dict[str, Any], as_of: datetime | None = None) -> dict[str, Any]:
    """End-to-end collection of US investable universe + deep-analyzed shareholder return candidates."""
    t0 = time.time()
    as_of = as_of or datetime.now()
    session = requests.Session()
    session.headers.update(config.HTTP_HEADERS)

    spot = fetch_us_universe_spot(session)
    batch_bb = fetch_us_batch_buybacks(session, as_of)
    spot_list = list(spot.values())

    for x in spot_list:
        bb_amt = batch_bb.get(x["em_code"], 0.0)
        est_bb_y = (bb_amt / x["market_cap"] * 100.0) if x["market_cap"] > 0 else 0.0
        # Guard stage-1 against mREIT repo-agreement spikes (> 30% of mcap)
        x["_est_bb_y"] = est_bb_y if est_bb_y <= 30.0 else 0.0

    # Build balanced 260-stock deep candidate pool across large-cap blue chips & all-cap yield/buyback leaders:
    # 1. Top 75 large-cap (>=$30B) high-return US blue chips (guarantees MPC, VLO, MO, AZO, GM, LOW, KR, HCA, CB, EOG, etc.)
    large_by_total = sorted(
        [x for x in spot_list if x["market_cap"] >= 30_000_000_000 and x["em_div_yield"] <= 20.0 and (x["em_div_yield"] + x["_est_bb_y"]) >= 2.0],
        key=lambda x: x["em_div_yield"] + x["_est_bb_y"],
        reverse=True,
    )
    # 2. Top 75 all-cap (>=$5B) by combined dividend + buyback yield
    by_total = sorted(
        [x for x in spot_list if x["em_div_yield"] <= 20.0 and (x["em_div_yield"] + x["_est_bb_y"]) >= 2.0],
        key=lambda x: x["em_div_yield"] + x["_est_bb_y"],
        reverse=True,
    )
    # 3. Top 55 pure/heavy buyback kings (>=$5B)
    by_bb = sorted(
        [x for x in spot_list if x["_est_bb_y"] >= 2.5],
        key=lambda x: x["_est_bb_y"],
        reverse=True,
    )
    # 4. Mega-cap blue chips by market cap (fills remaining slots up to US_DEEP_CANDIDATES=260)
    by_mcap = sorted(spot_list, key=lambda x: x["market_cap"], reverse=True)

    cand_map: dict[str, dict[str, Any]] = {}
    for x in large_by_total[:75]:
        cand_map[x["code"]] = x
    for x in by_total[:75]:
        cand_map[x["code"]] = x
    for x in by_bb[:55]:
        cand_map[x["code"]] = x
    for x in by_mcap[:220]:
        if len(cand_map) >= config.US_DEEP_CANDIDATES:
            break
        cand_map[x["code"]] = x

    pre_candidates = list(cand_map.values())
    logger.info(
        "US deep candidates selected: %d (from %d investable >=$5B stocks)",
        len(pre_candidates), len(spot_list),
    )

    detailed: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        futs = {pool.submit(fetch_us_deep_detail, session, c, macro, as_of): c["code"] for c in pre_candidates}
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res["shareholder_return_pretax"] <= 25.0:
                    detailed.append(res)
            except Exception as exc:
                logger.warning("US deep fetch failed for %s: %s", futs[fut], exc)

    logger.info(
        "US deep collection finished: %d stocks in %.1fs (profile=%d, holder=%d, mainop=%d, net_bb>0=%d)",
        len(detailed),
        time.time() - t0,
        sum(1 for x in detailed if x.get("company_profile")),
        sum(1 for x in detailed if x.get("top_holder_pct") is not None),
        sum(1 for x in detailed if x.get("rev_breakdown")),
        sum(1 for x in detailed if (x.get("buyback_yield_ttm") or 0) > 0),
    )
    return {
        "universe_count": len(spot_list),
        "deep_analyzed_count": len(detailed),
        "candidates": detailed,
    }
