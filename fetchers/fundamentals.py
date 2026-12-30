"""Company profile, main revenue breakdown, gross/net margins, single-quarter YoY & TTM YoY helpers for A-share & HK."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import requests
from bs4 import BeautifulSoup

import config

logger = logging.getLogger(__name__)

EM_WEB_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def _safe_float(val: Any) -> float | None:
    if val is None or val == "" or val == "-":
        return None
    try:
        f = float(val)
        return f if f == f else None
    except (ValueError, TypeError):
        return None


def _yoy_pct(cur: float | None, prev: float | None) -> float | None:
    """Compute YoY growth % only when prior-period denominator is strictly positive (avoids loss-base sign flip)."""
    if cur is None or prev is None or prev <= 0:
        return None
    val = (cur - prev) / prev * 100.0
    if val > 999.9:
        val = 999.9
    elif val < -999.9:
        val = -999.9
    return round(val, 2)


def clean_company_profile(org_profile: str | None, main_business: str | None = None, max_len: int = 125) -> str:
    """Build a crisp 1-2 sentence Chinese company overview for the detail drawer."""
    mb = re.sub(r"\s+", " ", str(main_business or "")).strip(" ，。;；、")
    op = re.sub(r"\s+", " ", str(org_profile or "")).strip()
    # Strip verbose legal boilerplate from ORG_PROFILE
    op = re.sub(r"[（(](?:以下简称|下称|连同其附属公司|包括子公司|「本公司」)[^)）]{0,45}[)）]", "", op)
    op = re.sub(r"「[^」]{1,8}」", "", op)
    op = re.sub(r"\s+", " ", op).strip()

    # Prefer concise MAIN_BUSINESS if informative (>=14 chars); otherwise pick business sentence from ORG_PROFILE
    text = mb if len(mb) >= 14 else ""
    if not text and op:
        sents = [s.strip() for s in re.split(r"(?<=。)", op) if s.strip()]
        biz_sent = next((s for s in sents if any(k in s for k in ("主营", "主要从事", "主要业务", "核心业务", "主导产品", "致力于", "业务涵盖", "从事"))), "")
        text = biz_sent or op
    if not text:
        text = mb or op
    if not text:
        return ""
    if len(text) <= max_len:
        return text

    # Trim cleanly at sentence/clause boundary
    cut = text[:max_len]
    for sep in ("。", "；", ";", "，", ","):
        idx = cut.rfind(sep)
        if idx >= int(max_len * 0.55):
            return cut[:idx + 1].rstrip("，,") + ("…" if sep in ("，", ",") else "")
    return cut.rstrip(" ，,；;、") + "…"


def _shift_year(dt_str: str, delta_years: int) -> str:
    if not dt_str or len(dt_str) < 10:
        return ""
    try:
        return f"{int(dt_str[:4]) + delta_years}{dt_str[4:10]}"
    except ValueError:
        return ""


def compute_growth_and_margins(
    rows: list[dict[str, Any]],
    rev_key: str,
    np_key: str,
    rev_yoy_key: str,
    np_yoy_key: str,
    gm_key: str,
    nm_key: str,
    period_code_fn: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    """Compute gross/net margins, latest single-quarter (or half-year) YoY, and Rolling TTM YoY.

    period_code_fn returns standardized period code:
      '001' = Annual (12M), '002' = Interim H1 (6M), '003' = Q1 (3M), '004' = Q3 (9M).
    Works identically for Dec-31 FY (A-shares & most HK) and non-Dec FY (e.g. Alibaba/Bosideng Mar-31 FY).
    """
    if not rows:
        return {
            "gross_margin": None,
            "net_margin": None,
            "latest_q_label": "",
            "latest_q_rev_yoy": None,
            "latest_q_np_yoy": None,
            "ttm_rev_yoy": None,
            "ttm_np_yoy": None,
        }

    # Normalize & index by (date_str) descending
    recs: list[dict[str, Any]] = []
    by_dt: dict[str, dict[str, Any]] = {}
    for r in rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        if not dt:
            continue
        pcode = period_code_fn(r)
        if pcode not in ("001", "002", "003", "004"):
            continue
        rec = {
            "dt": dt,
            "code": pcode,
            "rev": _safe_float(r.get(rev_key)),
            "np": _safe_float(r.get(np_key)),
            "rev_yoy": _safe_float(r.get(rev_yoy_key)),
            "np_yoy": _safe_float(r.get(np_yoy_key)),
            "gm": _safe_float(r.get(gm_key)),
            "nm": _safe_float(r.get(nm_key)),
        }
        if dt not in by_dt:
            by_dt[dt] = rec
            recs.append(rec)

    recs.sort(key=lambda x: x["dt"], reverse=True)
    if not recs:
        return {
            "gross_margin": None,
            "net_margin": None,
            "latest_q_label": "",
            "latest_q_rev_yoy": None,
            "latest_q_np_yoy": None,
            "ttm_rev_yoy": None,
            "ttm_np_yoy": None,
        }

    lat = recs[0]
    # Margins: latest report preferred; fallback to most recent annual
    ann_recs = [x for x in recs if x["code"] == "001"]
    lat_ann = ann_recs[0] if ann_recs else lat
    gm = lat["gm"] if lat["gm"] is not None else lat_ann["gm"]
    nm = lat["nm"] if lat["nm"] is not None else lat_ann["nm"]
    # Guard extreme garbage values
    if gm is not None and not (-200.0 <= gm <= 100.0):
        gm = None
    if nm is not None and not (-300.0 <= nm <= 300.0):
        nm = None

    def _find_prev_in_fy(target_rec: dict[str, Any], want_code: str) -> dict[str, Any] | None:
        """Find the earlier cumulative report within the same fiscal year (<target_dt, within 220 days)."""
        t_dt = target_rec["dt"]
        for cand in recs:
            if cand["code"] == want_code and cand["dt"] < t_dt:
                # Must be within ~7 months (same fiscal year)
                try:
                    y_diff = (int(t_dt[:4]) - int(cand["dt"][:4])) * 12 + (int(t_dt[5:7]) - int(cand["dt"][5:7]))
                    if 1 <= y_diff <= 7:
                        return cand
                except ValueError:
                    pass
        return None

    def _find_yoy(target_rec: dict[str, Any], years_back: int = 1) -> dict[str, Any] | None:
        want_dt = _shift_year(target_rec["dt"], -years_back)
        cand = by_dt.get(want_dt)
        if cand and cand["code"] == target_rec["code"]:
            return cand
        # Handle leap-year Feb 28/29 or minor day shifts (same YYYY-MM & same code)
        ym = want_dt[:7]
        for r in recs:
            if r["dt"][:7] == ym and r["code"] == target_rec["code"]:
                return r
        return None

    # 1. Latest single-quarter (or semi-annual) YoY
    yy = lat["dt"][2:4]
    mm = lat["dt"][5:7]
    q_label = f"{yy}/{mm}"
    q_rev_yoy: float | None = None
    q_np_yoy: float | None = None

    if lat["code"] == "003":
        # Q1 is already a single quarter
        q_label = f"{yy}Q1单季" if mm == "03" else f"{yy}财Q1单季"
        q_rev_yoy = round(lat["rev_yoy"], 2) if lat["rev_yoy"] is not None else _yoy_pct(lat["rev"], (_find_yoy(lat) or {}).get("rev"))
        q_np_yoy = round(lat["np_yoy"], 2) if lat["np_yoy"] is not None else _yoy_pct(lat["np"], (_find_yoy(lat) or {}).get("np"))
    elif lat["code"] == "004":
        # Q3 (9M): subtract H1 (6M) for exact Q3 single quarter
        prev_h1 = _find_prev_in_fy(lat, "002")
        lat_yoy = _find_yoy(lat)
        prev_h1_yoy = _find_yoy(prev_h1) if prev_h1 else None
        if prev_h1 and lat_yoy and prev_h1_yoy:
            q_label = f"{yy}Q3单季" if mm == "09" else f"{yy}财Q3单季"
            if lat["rev"] is not None and prev_h1["rev"] is not None and lat_yoy["rev"] is not None and prev_h1_yoy["rev"] is not None:
                q_rev_yoy = _yoy_pct(lat["rev"] - prev_h1["rev"], lat_yoy["rev"] - prev_h1_yoy["rev"])
            if lat["np"] is not None and prev_h1["np"] is not None and lat_yoy["np"] is not None and prev_h1_yoy["np"] is not None:
                q_np_yoy = _yoy_pct(lat["np"] - prev_h1["np"], lat_yoy["np"] - prev_h1_yoy["np"])
        else:
            q_label = f"{yy}前三季"
            q_rev_yoy = round(lat["rev_yoy"], 2) if lat["rev_yoy"] is not None else None
            q_np_yoy = round(lat["np_yoy"], 2) if lat["np_yoy"] is not None else None
    elif lat["code"] == "002":
        # H1 (6M): if Q1 exists -> exact Q2 single quarter; else semi-annual H1 reporter
        prev_q1 = _find_prev_in_fy(lat, "003")
        lat_yoy = _find_yoy(lat)
        prev_q1_yoy = _find_yoy(prev_q1) if prev_q1 else None
        if prev_q1 and lat_yoy and prev_q1_yoy:
            q_label = f"{yy}Q2单季" if mm == "06" else f"{yy}财Q2单季"
            if lat["rev"] is not None and prev_q1["rev"] is not None and lat_yoy["rev"] is not None and prev_q1_yoy["rev"] is not None:
                q_rev_yoy = _yoy_pct(lat["rev"] - prev_q1["rev"], lat_yoy["rev"] - prev_q1_yoy["rev"])
            if lat["np"] is not None and prev_q1["np"] is not None and lat_yoy["np"] is not None and prev_q1_yoy["np"] is not None:
                q_np_yoy = _yoy_pct(lat["np"] - prev_q1["np"], lat_yoy["np"] - prev_q1_yoy["np"])
        else:
            q_label = f"{yy}H1半年" if mm == "06" else f"{yy}财H1"
            q_rev_yoy = round(lat["rev_yoy"], 2) if lat["rev_yoy"] is not None else _yoy_pct(lat["rev"], (lat_yoy or {}).get("rev"))
            q_np_yoy = round(lat["np_yoy"], 2) if lat["np_yoy"] is not None else _yoy_pct(lat["np"], (lat_yoy or {}).get("np"))
    elif lat["code"] == "001":
        # Annual (12M): if Q3 exists -> Q4 single quarter; else if H1 exists -> H2 half-year; else FY
        prev_q3 = _find_prev_in_fy(lat, "004")
        prev_h1 = _find_prev_in_fy(lat, "002")
        lat_yoy = _find_yoy(lat)
        if prev_q3 and lat_yoy and _find_yoy(prev_q3):
            p_yoy = _find_yoy(prev_q3)
            q_label = f"{yy}Q4单季" if mm == "12" else f"{yy}财Q4单季"
            if lat["rev"] is not None and prev_q3["rev"] is not None and lat_yoy["rev"] is not None and p_yoy["rev"] is not None:
                q_rev_yoy = _yoy_pct(lat["rev"] - prev_q3["rev"], lat_yoy["rev"] - p_yoy["rev"])
            if lat["np"] is not None and prev_q3["np"] is not None and lat_yoy["np"] is not None and p_yoy["np"] is not None:
                q_np_yoy = _yoy_pct(lat["np"] - prev_q3["np"], lat_yoy["np"] - p_yoy["np"])
        elif prev_h1 and lat_yoy and _find_yoy(prev_h1):
            p_yoy = _find_yoy(prev_h1)
            q_label = f"{yy}H2半年" if mm == "12" else f"{yy}财H2"
            if lat["rev"] is not None and prev_h1["rev"] is not None and lat_yoy["rev"] is not None and p_yoy["rev"] is not None:
                q_rev_yoy = _yoy_pct(lat["rev"] - prev_h1["rev"], lat_yoy["rev"] - p_yoy["rev"])
            if lat["np"] is not None and prev_h1["np"] is not None and lat_yoy["np"] is not None and p_yoy["np"] is not None:
                q_np_yoy = _yoy_pct(lat["np"] - prev_h1["np"], lat_yoy["np"] - p_yoy["np"])
        else:
            q_label = f"{yy}年报"
            q_rev_yoy = round(lat["rev_yoy"], 2) if lat["rev_yoy"] is not None else _yoy_pct(lat["rev"], (lat_yoy or {}).get("rev"))
            q_np_yoy = round(lat["np_yoy"], 2) if lat["np_yoy"] is not None else _yoy_pct(lat["np"], (lat_yoy or {}).get("np"))

    # 2. Rolling TTM YoY (Latest 12M vs Prior 12M)
    ttm_rev_yoy: float | None = None
    ttm_np_yoy: float | None = None

    if lat["code"] == "001":
        lat_yoy = _find_yoy(lat)
        ttm_rev_yoy = round(lat["rev_yoy"], 2) if lat["rev_yoy"] is not None else _yoy_pct(lat["rev"], (lat_yoy or {}).get("rev"))
        ttm_np_yoy = round(lat["np_yoy"], 2) if lat["np_yoy"] is not None else _yoy_pct(lat["np"], (lat_yoy or {}).get("np"))
    else:
        # Most recent annual strictly before lat
        fy_cur = next((a for a in ann_recs if a["dt"] < lat["dt"]), None)
        fy_prev = _find_yoy(fy_cur) if fy_cur else None
        lat_yoy1 = _find_yoy(lat, 1)
        lat_yoy2 = _find_yoy(lat, 2)
        if fy_cur and fy_prev and lat_yoy1 and lat_yoy2:
            if all(x["rev"] is not None for x in (fy_cur, fy_prev, lat, lat_yoy1, lat_yoy2)):
                ttm_rev_cur = fy_cur["rev"] + lat["rev"] - lat_yoy1["rev"]
                ttm_rev_prev = fy_prev["rev"] + lat_yoy1["rev"] - lat_yoy2["rev"]
                ttm_rev_yoy = _yoy_pct(ttm_rev_cur, ttm_rev_prev)
            if all(x["np"] is not None for x in (fy_cur, fy_prev, lat, lat_yoy1, lat_yoy2)):
                ttm_np_cur = fy_cur["np"] + lat["np"] - lat_yoy1["np"]
                ttm_np_prev = fy_prev["np"] + lat_yoy1["np"] - lat_yoy2["np"]
                ttm_np_yoy = _yoy_pct(ttm_np_cur, ttm_np_prev)

    return {
        "gross_margin": round(gm, 2) if gm is not None else None,
        "net_margin": round(nm, 2) if nm is not None else None,
        "latest_q_label": q_label,
        "latest_q_rev_yoy": q_rev_yoy,
        "latest_q_np_yoy": q_np_yoy,
        "ttm_rev_yoy": ttm_rev_yoy,
        "ttm_np_yoy": ttm_np_yoy,
    }


def _select_mainop_segments(rows: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """From EastMoney RPT_F10_FN_MAINOP rows for one stock, pick top 4 product/business segments."""
    if not rows:
        return "", []

    def _clean_group(mtype: str) -> tuple[str, list[dict[str, Any]]]:
        typed = [r for r in rows if str(r.get("MAINOP_TYPE") or "") == mtype]
        if not typed:
            return "", []
        dates = [str(r.get("REPORT_DATE") or "")[:10] for r in typed if r.get("REPORT_DATE")]
        latest_dt = max(dates) if dates else ""
        lat_rows = [r for r in typed if not latest_dt or str(r.get("REPORT_DATE") or "")[:10] == latest_dt]
        rep_name = str(lat_rows[0].get("REPORT_NAME") or latest_dt) if lat_rows else ""
        out = []
        for r in lat_rows:
            nm = str(r.get("ITEM_NAME") or "").strip()
            ratio = _safe_float(r.get("MBI_RATIO"))
            gm = _safe_float(r.get("GROSS_RPOFIT_RATIO"))
            if not nm or ratio is None or ratio <= 0.005:
                continue
            # Skip sub-breakdowns ("其中:...", "(...)") and eliminations/totals
            if nm.startswith(("其中", "(", "（")) or any(k in nm for k in ("抵销", "抵消", "合计", "总计", "合并抵")):
                continue
            pct = round(ratio * 100.0, 1)
            gm_pct = round(gm * 100.0, 1) if (gm is not None and -2.0 <= gm <= 1.0) else None
            out.append({"name": nm, "pct": pct, "gm": gm_pct})
        out.sort(key=lambda x: x["pct"], reverse=True)
        return rep_name, out

    # Prefer 按产品 ('2') if >=2 segments; else 按行业 ('1'); else fallback to 按地区 ('3', e.g. banks only reporting by region)
    rep2, by_prod = _clean_group("2")
    rep1, by_ind = _clean_group("1")
    rep3, by_reg = _clean_group("3")
    if len(by_prod) >= 2:
        return rep2, by_prod[:4]
    if len(by_ind) > len(by_prod):
        return rep1, by_ind[:4]
    if by_prod:
        return rep2, by_prod[:4]
    if by_ind:
        return rep1, by_ind[:4]
    if by_reg:
        return f"{rep3}·按地区", by_reg[:4]
    return "", []


def fetch_ashare_mainop_batch(
    session: requests.Session,
    secucodes: list[str],
) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """Batch-fetch latest main business revenue breakdown (RPT_F10_FN_MAINOP) for A-shares."""
    if not secucodes:
        return {}
    by_sc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for i in range(0, len(secucodes), 25):
        chunk = ",".join(f'"{c}"' for c in secucodes[i:i + 25])
        try:
            r = session.get(EM_WEB_URL, params={
                "reportName": "RPT_F10_FN_MAINOP",
                "columns": "SECUCODE,REPORT_DATE,REPORT_NAME,MAINOP_TYPE,ITEM_NAME,MBI_RATIO,GROSS_RPOFIT_RATIO,RANK",
                "filter": f"(SECUCODE in ({chunk}))(IS_NEW=1)",
                "pageSize": "500",
            }, timeout=config.REQUEST_TIMEOUT)
            res = r.json().get("result") or {}
            rows = res.get("data") or []
            for x in rows:
                by_sc[x["SECUCODE"]].append(x)
            # Fetch page 2 if truncated
            pages = int(res.get("pages") or 1)
            for p in range(2, min(pages, 4) + 1):
                rp = session.get(EM_WEB_URL, params={
                    "reportName": "RPT_F10_FN_MAINOP",
                    "columns": "SECUCODE,REPORT_DATE,REPORT_NAME,MAINOP_TYPE,ITEM_NAME,MBI_RATIO,GROSS_RPOFIT_RATIO,RANK",
                    "filter": f"(SECUCODE in ({chunk}))(IS_NEW=1)",
                    "pageSize": "500",
                    "pageNumber": str(p),
                }, timeout=config.REQUEST_TIMEOUT)
                for x in (rp.json().get("result") or {}).get("data") or []:
                    by_sc[x["SECUCODE"]].append(x)
        except Exception as exc:
            logger.debug("A batch RPT_F10_FN_MAINOP failed: %s", exc)

    out = {sc: _select_mainop_segments(by_sc.get(sc) or []) for sc in secucodes}
    cov = sum(1 for _, segs in out.values() if segs)
    logger.info("A-share main revenue breakdown loaded: %d/%d", cov, len(secucodes))
    return out


def _fetch_hk_mainop_10jqka(session: requests.Session, code: str) -> tuple[str, list[dict[str, Any]]]:
    """Parse latest 按业务分 revenue breakdown from 10jqka HK F10 operate.html."""
    hk4 = code.lstrip("0").zfill(4)
    url = f"https://basic.10jqka.com.cn/HK{hk4}/operate.html"
    try:
        r = session.get(url, timeout=10, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "Referer": "https://basic.10jqka.com.cn/",
        })
        if r.status_code != 200 or len(r.text) < 200:
            return "", []
        r.encoding = "utf-8"
        dts = sorted(set(re.findall(r"20\d{2}-\d{2}-\d{2}", r.text)), reverse=True)
        rep_dt = dts[0] if dts else ""
        soup = BeautifulSoup(r.text, "html.parser")

        # Locate the active (non-hidden) company main-business table
        target_tbl = None
        for tb in soup.find_all("table"):
            cls = tb.get("class") or []
            if "company" in cls and "none" not in cls:
                target_tbl = tb
                break
        if target_tbl is None:
            for tb in soup.find_all("table"):
                if "按业务分" in tb.get_text():
                    target_tbl = tb
                    break
        if target_tbl is None:
            return rep_dt, []

        items: list[dict[str, Any]] = []
        in_business = True
        for tr in target_tbl.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if not cells:
                continue
            head = cells[0]
            if "按业务分" in head or "项目名称" in head:
                in_business = True
                continue
            if "按地区分" in head or "按产品分" in head:
                if items:
                    break
                in_business = True
                continue
            if not in_business:
                continue
            # Total / summary row ends the business section
            if head in ("营业额", "合计", "总计", "主营业务收入", "总收入", "收入合计", "营业收入"):
                if items:
                    break
                continue
            # Skip sub-breakdowns in parentheses & eliminations
            if head.startswith(("(", "（", "其中")) or any(k in head for k in ("抵销", "抵消", "分部间", "未分配")):
                continue
            # Last numeric cell is 占比(%)
            pct = None
            for cell in reversed(cells[1:]):
                m = re.search(r"-?\d+(?:\.\d+)?", cell.replace(",", ""))
                if m:
                    pct = float(m.group(0))
                    break
            if pct is None or pct <= 0.5 or pct > 100.5:
                continue
            items.append({"name": head, "pct": round(pct, 1), "gm": None})

        # Deduplicate preserving highest pct and sort descending
        dedup: dict[str, dict[str, Any]] = {}
        for it in items:
            if it["name"] not in dedup or it["pct"] > dedup[it["name"]]["pct"]:
                dedup[it["name"]] = it
        clean = sorted(dedup.values(), key=lambda x: x["pct"], reverse=True)[:4]
        return rep_dt, clean
    except Exception:
        return "", []


def fetch_hk_mainop_batch(
    session: requests.Session,
    hk_records: list[dict[str, Any]],
) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """Fetch HK main revenue breakdown: EastMoney RPT_F10_FN_MAINOP for A+H (via ORG_CODE) + 10jqka for pure HK."""
    out: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    # 1. Batch EastMoney RPT_F10_FN_MAINOP by ORG_CODE (covers all A+H / A+红筹 with exact official segments & gross margins)
    org_to_codes: dict[str, list[str]] = defaultdict(list)
    for rec in hk_records:
        oc = rec.get("org_code") or ""
        if oc:
            org_to_codes[oc].append(rec["code"])

    org_list = list(org_to_codes.keys())
    by_org: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for i in range(0, len(org_list), 25):
        chunk = ",".join(f'"{c}"' for c in org_list[i:i + 25])
        try:
            r = session.get(EM_WEB_URL, params={
                "reportName": "RPT_F10_FN_MAINOP",
                "columns": "ORG_CODE,REPORT_DATE,REPORT_NAME,MAINOP_TYPE,ITEM_NAME,MBI_RATIO,GROSS_RPOFIT_RATIO,RANK",
                "filter": f"(ORG_CODE in ({chunk}))(IS_NEW=1)",
                "pageSize": "500",
            }, timeout=config.REQUEST_TIMEOUT)
            res = r.json().get("result") or {}
            for x in res.get("data") or []:
                by_org[x["ORG_CODE"]].append(x)
            pages = int(res.get("pages") or 1)
            for p in range(2, min(pages, 4) + 1):
                rp = session.get(EM_WEB_URL, params={
                    "reportName": "RPT_F10_FN_MAINOP",
                    "columns": "ORG_CODE,REPORT_DATE,REPORT_NAME,MAINOP_TYPE,ITEM_NAME,MBI_RATIO,GROSS_RPOFIT_RATIO,RANK",
                    "filter": f"(ORG_CODE in ({chunk}))(IS_NEW=1)",
                    "pageSize": "500",
                    "pageNumber": str(p),
                }, timeout=config.REQUEST_TIMEOUT)
                for x in (rp.json().get("result") or {}).get("data") or []:
                    by_org[x["ORG_CODE"]].append(x)
        except Exception as exc:
            logger.debug("HK A+H RPT_F10_FN_MAINOP failed: %s", exc)

    for oc, rows in by_org.items():
        rep, segs = _select_mainop_segments(rows)
        if segs:
            for code in org_to_codes[oc]:
                out[code] = (rep, segs)

    # 2. Fetch remaining pure HK stocks from 10jqka HK F10 operate.html
    need_10jqka = [rec["code"] for rec in hk_records if rec["code"] not in out]
    if need_10jqka:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(_fetch_hk_mainop_10jqka, session, code): code for code in need_10jqka}
            for fut, code in futs.items():
                try:
                    rep, segs = fut.result()
                    if segs:
                        out[code] = (rep, segs)
                except Exception:
                    pass

    logger.info(
        "HK main revenue breakdown loaded: %d/%d (A+H EM=%d, pure HK 10jqka=%d)",
        len(out), len(hk_records), len(hk_records) - len(need_10jqka), len(out) - (len(hk_records) - len(need_10jqka)),
    )
    return out
