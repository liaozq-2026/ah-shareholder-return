"""Dual-track (Non-Financial vs Financial) 100-point shareholder return scoring and red-flag engine."""

from __future__ import annotations

from typing import Any

import config


def _interp(val: float | None, points: list[tuple[float, float]], default: float = 50.0) -> float:
    """Smooth piecewise-linear interpolation to prevent rank jitter around hard thresholds."""
    if val is None:
        return default
    if val <= points[0][0]:
        return points[0][1]
    if val >= points[-1][0]:
        return points[-1][1]
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        if x0 <= val <= x1:
            t = (val - x0) / (x1 - x0) if x1 != x0 else 0.0
            return y0 + t * (y1 - y0)
    return default


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _grade(score: float) -> str:
    if score >= 85.0:
        return "S"
    if score >= 75.0:
        return "A"
    if score >= 65.0:
        return "B"
    return "C"


def _score_return_quality(
    stock: dict[str, Any],
    regular_yield: float,
    anchor_yield: float,
) -> float:
    """Dimension 1: Shareholder Return Level, Structure (Buyback quality), and 5Y Historical Percentile (0-100)."""
    ratio = (regular_yield / anchor_yield) if anchor_yield > 0 else 0.0
    level_pts = _interp(ratio, [(0.3, 10), (0.7, 35), (1.0, 58), (1.4, 78), (2.0, 94), (2.6, 100)], default=30.0)

    buyback_y = stock.get("buyback_yield_ttm") or 0.0
    dilution = stock.get("dilution_ratio") or 0.0
    # Buyback quality: true cancellation / net buyback adds strong bonus (tax-free & EPS accretive)
    bb_pts = _interp(buyback_y, [(0.0, 42), (0.3, 58), (1.0, 76), (2.0, 90), (3.5, 100)], default=42.0)
    if dilution > 0.5:
        bb_pts = _clamp(bb_pts - min(35.0, dilution * 8.0))

    hist_pct = stock.get("hist_yield_percentile")
    hist_pts = _interp(hist_pct, [(0, 20), (30, 45), (55, 65), (80, 88), (95, 100)], default=55.0)

    return round(_clamp(0.55 * level_pts + 0.25 * bb_pts + 0.20 * hist_pts), 1)


def _score_cashflow(stock: dict[str, Any]) -> float:
    """Dimension 2: Cash Flow & Return Coverage Sustainability (0-100), dual-track."""
    if not stock.get("is_financial"):
        cov = stock.get("fcf_coverage")
        cov_pts = _interp(cov, [(-0.5, 5), (0.3, 25), (0.8, 55), (1.0, 72), (1.4, 88), (2.0, 100)], default=45.0)

        ocf_np = stock.get("ocf_to_np_3y")
        conv_pts = _interp(ocf_np, [(0.2, 15), (0.6, 45), (0.85, 70), (1.05, 86), (1.35, 100)], default=50.0)

        pos_yrs = stock.get("fcf_positive_years", 0)
        cons_pts = _interp(float(pos_yrs), [(0, 10), (1, 38), (2, 72), (3, 100)], default=50.0)

        # Modest cushion for net-cash companies returning surplus cash via accelerated buybacks/dividends
        nd_eq = stock.get("net_debt_to_equity")
        net_cash_bonus = 6.0 if (nd_eq is not None and nd_eq <= -10.0 and cov is not None and cov >= 0.70) else 0.0

        return round(_clamp(0.50 * cov_pts + 0.30 * conv_pts + 0.20 * cons_pts + net_cash_bonus), 1)

    # Financial track (Banks, Insurance, Brokers)
    roe = stock.get("roe_3y_avg") or stock.get("roe_latest")
    roe_pts = _interp(roe, [(4.0, 20), (8.0, 58), (11.0, 80), (14.5, 96), (17.0, 100)], default=50.0)

    fm = stock.get("fin_metrics") or {}
    ct1 = fm.get("core_tier1_ratio")
    prov = fm.get("provision_coverage")
    payout = stock.get("payout_ratio")

    if ct1 is not None:
        cap_pts = _interp(ct1, [(7.5, 25), (9.5, 60), (11.5, 82), (13.5, 95), (15.0, 100)], default=60.0)
    else:
        # Non-bank financials or HK banks without CT1 field: evaluate payout headroom
        cap_pts = _interp(payout, [(15, 55), (30, 82), (55, 85), (75, 65), (95, 35)], default=68.0)

    if prov is not None:
        prov_pts = _interp(prov, [(130, 25), (200, 62), (300, 85), (420, 100)], default=60.0)
    else:
        ocf_pos = 82.0 if (stock.get("ocf_ttm_b") or 0) > 0 else 45.0
        prov_pts = ocf_pos

    return round(_clamp(0.45 * roe_pts + 0.30 * cap_pts + 0.25 * prov_pts), 1)


def _score_balance_sheet(stock: dict[str, Any]) -> float:
    """Dimension 3: Balance Sheet Health (0-100), dual-track."""
    if not stock.get("is_financial"):
        id_ratio = stock.get("interest_debt_ratio")
        if id_ratio is not None:
            debt_pts = _interp(id_ratio, [(0, 100), (10, 92), (20, 78), (35, 52), (50, 25), (65, 5)], default=55.0)
        else:
            dar = stock.get("debt_asset_ratio")
            debt_pts = _interp(dar, [(20, 95), (40, 80), (55, 62), (70, 35), (85, 10)], default=55.0)

        nd_eq = stock.get("net_debt_to_equity")
        nd_pts = _interp(nd_eq, [(-30, 100), (-5, 92), (15, 76), (45, 50), (85, 22), (130, 5)], default=55.0)

        c_sd = stock.get("cash_to_short_debt")
        liq_pts = _interp(c_sd, [(0.3, 10), (0.8, 45), (1.2, 72), (2.0, 92), (3.5, 100)], default=60.0)

        return round(_clamp(0.45 * debt_pts + 0.30 * nd_pts + 0.25 * liq_pts), 1)

    # Financial track
    fm = stock.get("fin_metrics") or {}
    npl = fm.get("npl_ratio")
    car = fm.get("capital_adequacy_ratio")
    dar = stock.get("debt_asset_ratio")

    if npl is not None:
        npl_pts = _interp(npl, [(0.75, 100), (1.0, 88), (1.3, 72), (1.6, 52), (2.2, 20)], default=65.0)
    else:
        npl_pts = _interp(stock.get("roe_3y_avg"), [(6, 45), (10, 72), (14, 90)], default=68.0)

    if car is not None:
        car_pts = _interp(car, [(11.0, 35), (13.5, 68), (15.5, 86), (17.5, 100)], default=70.0)
    else:
        car_pts = _interp(dar, [(50, 95), (75, 85), (88, 72), (93, 55), (96, 30)], default=68.0)

    return round(_clamp(0.50 * npl_pts + 0.50 * car_pts), 1)


def _score_dividend_history(stock: dict[str, Any]) -> float:
    """Dimension 4: 5-Year Dividend Consistency & Growth DNA (0-100)."""
    yrs = stock.get("div_years_paid", 0)
    yr_pts = _interp(float(yrs), [(0, 0), (1, 10), (2, 28), (3, 52), (4, 78), (5, 100)], default=0.0)

    cuts = stock.get("div_cuts_5y", 0)
    grows = stock.get("div_grows_5y", 0)
    stab_pts = _clamp(72.0 - cuts * 20.0 + grows * 8.0)
    if yrs < 3:
        stab_pts = min(stab_pts, 45.0)

    cagr = stock.get("dps_cagr_5y")
    cagr_pts = _interp(cagr, [(-15, 10), (-5, 30), (0, 56), (5, 76), (12, 92), (20, 100)], default=45.0)
    payout = stock.get("payout_ratio")
    if payout is not None and payout > 95.0:
        cagr_pts = _clamp(cagr_pts - min(25.0, (payout - 95.0) * 0.6))

    base = _clamp(0.35 * yr_pts + 0.35 * stab_pts + 0.30 * cagr_pts)
    # US stocks frequently return cash via tax-free net share buybacks instead of dividends (e.g. AZO, ORLY, BRK.B)
    bb_y = stock.get("buyback_yield_ttm") or 0.0
    if stock.get("market") == "US" and bb_y >= 1.5 and yrs < 4:
        bb_floor = _interp(bb_y, [(1.5, 55), (3.0, 72), (5.0, 84)], default=55.0)
        base = max(base, bb_floor)
    return round(base, 1)


def _score_growth_ceiling(stock: dict[str, Any]) -> tuple[float, str]:
    """Dimension 5: Future Business Ceiling, ROIC/ROE Quality & Operating Momentum (0-100)."""
    is_fin = stock.get("is_financial", False)
    if not is_fin:
        eff = stock.get("roic_3y_avg") or stock.get("roe_3y_avg")
        eff_pts = _interp(eff, [(2, 15), (6, 48), (10, 72), (15, 88), (22, 100)], default=50.0)
    else:
        eff = stock.get("roe_3y_avg") or stock.get("roe_latest")
        eff_pts = _interp(eff, [(5, 25), (9, 60), (12, 82), (16, 100)], default=52.0)

    rev_cagr = stock.get("rev_cagr_5y")
    np_cagr = stock.get("knp_cagr_5y") if stock.get("knp_cagr_5y") is not None else stock.get("np_cagr_5y")
    rev_pts = _interp(rev_cagr, [(-10, 10), (-2, 35), (3, 62), (8, 82), (15, 96), (22, 100)], default=48.0)
    np_pts = _interp(np_cagr, [(-12, 10), (-2, 35), (3, 62), (8, 82), (15, 96), (22, 100)], default=48.0)
    growth_pts = 0.50 * rev_pts + 0.50 * np_pts

    rev_yoy = stock.get("rev_yoy_latest")
    np_yoy = stock.get("knp_yoy_latest") if stock.get("knp_yoy_latest") is not None else stock.get("np_yoy_latest")
    mom_rev = _interp(rev_yoy, [(-20, 12), (-5, 38), (2, 65), (8, 84), (18, 100)], default=50.0)
    mom_np = _interp(np_yoy, [(-25, 10), (-5, 38), (2, 65), (10, 85), (20, 100)], default=50.0)
    mom_pts = 0.50 * mom_rev + 0.50 * mom_np

    # Bonus for Capex inflection (investment peak passed while revenue holds steady -> rising FCF runway)
    capex_bonus = 8.0 if (stock.get("capex_trend_down") and (rev_yoy is None or rev_yoy >= -3.0)) else 0.0

    # Slight penalty if severe cyclical volatility weakens long-term compounding predictability
    cv_pen = 6.0 if (stock.get("is_cyclical") and (stock.get("profit_cv_5y") or 0) > 0.45) else 0.0

    score = round(_clamp(0.35 * eff_pts + 0.35 * growth_pts + 0.30 * mom_pts + capex_bonus - cv_pen), 1)

    # Generate concise structured qualitative business-ceiling note
    tags: list[str] = []
    if (eff or 0) >= (12 if not is_fin else 11):
        tags.append(f"高资本效率({'ROIC' if not is_fin else 'ROE'} {eff:.1f}%)")
    if (rev_cagr or 0) >= 6 and (np_cagr or 0) >= 6:
        tags.append(f"5年稳健扩张(营收CAGR {rev_cagr:+.1f}%)")
    elif (rev_cagr or 0) >= 0 and (np_cagr or 0) >= 0:
        tags.append("成熟稳健经营")
    elif rev_cagr is not None and rev_cagr < 0:
        tags.append(f"规模收缩需关注天花板({rev_cagr:+.1f}%)")

    if stock.get("capex_trend_down") and not is_fin:
        tags.append("Capex见顶回落释放FCF")
    if (stock.get("buyback_yield_ttm") or 0) >= 1.5:
        tags.append(f"积极回购增厚EPS({stock['buyback_yield_ttm']:.1f}%)")
    if (rev_yoy or 0) >= 8 and (np_yoy or 0) >= 8:
        tags.append("最新财报景气上行")
    elif (rev_yoy or 0) < -10 or (np_yoy or 0) < -15:
        tags.append("近期业绩承压")

    note = "；".join(tags[:3]) if tags else "经营基本面中性，持续跟踪业绩兑现"
    return score, note


def _evaluate_red_flags(stock: dict[str, Any]) -> tuple[list[dict[str, Any]], float]:
    """Identify Red Flag traps and compute total penalty (capped at 20 pts)."""
    flags: list[dict[str, Any]] = []
    is_fin = stock.get("is_financial", False)

    if not is_fin:
        cov = stock.get("fcf_coverage")
        nd_eq = stock.get("net_debt_to_equity")
        fcf = stock.get("fcf_ttm_b")
        if fcf is not None and fcf < 0:
            flags.append({"code": "NEG_FCF", "label": "自由现金流为负", "penalty": 7, "detail": f"TTM FCF={fcf:.1f}亿，派息/回购缺乏内生现金覆盖"})
        elif cov is not None and cov < 0.75 and (nd_eq is None or nd_eq > 15):
            flags.append({"code": "DEBT_DIV", "label": "借债/超额派息风险", "penalty": 7, "detail": f"FCF覆盖倍数仅{cov:.2f}x且存在净负债"})

        gw = stock.get("goodwill_ratio")
        if gw is not None and gw >= 30.0:
            flags.append({"code": "HIGH_GW", "label": "高商誉隐患", "penalty": 4, "detail": f"商誉占净资产{gw:.1f}%，存在减值风险"})

    spec_y = stock.get("special_div_yield_ttm") or 0.0
    if spec_y >= 1.5:
        flags.append({"code": "SPECIAL_DIV", "label": "含大额特别股息", "penalty": 6, "detail": f"特别股息贡献{spec_y:.2f}%，常态化回报需剔除评估"})

    if stock.get("is_cyclical") and (stock.get("profit_at_peak") or (stock.get("profit_cv_5y") or 0) > 0.45):
        flags.append({"code": "CYCLICAL_PEAK", "label": "强周期波动预警", "penalty": 5, "detail": "强周期板块且近5年盈利波动较大/处景气高位"})

    dil = stock.get("dilution_ratio") or 0.0
    if dil >= 2.0:
        flags.append({"code": "DILUTION", "label": "股权稀释警示", "penalty": 5, "detail": f"近1年增发/配股融资占市值{dil:.1f}%"})

    rev_yoy = stock.get("rev_yoy_latest")
    np_yoy = stock.get("knp_yoy_latest") if stock.get("knp_yoy_latest") is not None else stock.get("np_yoy_latest")
    if rev_yoy is not None and np_yoy is not None and rev_yoy < -15.0 and np_yoy < -20.0:
        flags.append({"code": "EARN_DROP", "label": "业绩显著下滑", "penalty": 5, "detail": f"最新营收{rev_yoy:+.1f}%/净利{np_yoy:+.1f}%，防分母驱动型高息"})

    total_pen = min(20.0, float(sum(f["penalty"] for f in flags)))
    return flags, total_pen


def _assign_quadrant(stock: dict[str, Any], score: float, subscores: dict[str, float], flags: list[dict[str, Any]]) -> str:
    if score < 65.0 or sum(f["penalty"] for f in flags) >= 10:
        return "高息排雷预警"
    if stock.get("is_cyclical") and any(f["code"] == "CYCLICAL_PEAK" for f in flags):
        return "强周期/择时型"
    if subscores["growth_ceiling"] >= 72.0 and ((stock.get("rev_cagr_5y") or 0) >= 4.0 or (stock.get("buyback_yield_ttm") or 0) >= 1.5):
        return "红利+成长"
    if stock.get("capex_trend_down") and not stock.get("is_financial") and subscores["cashflow"] >= 65.0:
        return "Capex拐点潜伏"
    return "稳健现金牛"


def compute_weighted_score(subscores: dict[str, float], penalty: float, preset_key: str = "balanced") -> float:
    weights = config.WEIGHT_PRESETS[preset_key]["weights"]
    raw = sum(subscores[k] * (w / 100.0) for k, w in weights.items())
    return round(_clamp(raw - penalty), 1)


def score_stock(stock: dict[str, Any], macro: dict[str, Any]) -> dict[str, Any]:
    """Score a single A-share or HK stock across all dimensions, presets, and HK tax channels."""
    market = stock["market"]
    cf_score = _score_cashflow(stock)
    bs_score = _score_balance_sheet(stock)
    div_score = _score_dividend_history(stock)
    ceil_score, ceil_note = _score_growth_ceiling(stock)
    flags, penalty = _evaluate_red_flags(stock)

    if market == "A":
        anchor = macro["cn_10y_double"]
        ret_score = _score_return_quality(stock, stock["shareholder_return_regular"], anchor)
        subscores = {
            "return_quality": ret_score,
            "cashflow": cf_score,
            "balance_sheet": bs_score,
            "dividend_history": div_score,
            "growth_ceiling": ceil_score,
        }
        scores_by_preset = {k: compute_weighted_score(subscores, penalty, k) for k in config.WEIGHT_PRESETS}
        primary = scores_by_preset["balanced"]
        quadrant = _assign_quadrant(stock, primary, subscores, flags)
        return {
            **stock,
            "subscores": subscores,
            "scores": scores_by_preset,
            "score": primary,
            "grade": _grade(primary),
            "risk_penalty": penalty,
            "red_flags": flags,
            "ceiling_note": ceil_note,
            "quadrant": quadrant,
        }

    # HK & US stocks: compute full scores under BOTH primary tax channel (HK Account / US W-8BEN 10%)
    # and secondary tax channel (Stock Connect / US Standard 30%)
    if market == "US":
        dual_anchor = round(macro["us_10y_yield"], 2)
    else:
        dual_anchor = round(0.5 * macro["cn_10y_double"] + 0.5 * macro["us_10y_yield"], 2)
    ret_hk = _score_return_quality(stock, stock["shareholder_return_hk_regular"], dual_anchor)
    ret_sc = _score_return_quality(stock, stock["shareholder_return_sc_regular"], dual_anchor)

    sub_hk = {
        "return_quality": ret_hk,
        "cashflow": cf_score,
        "balance_sheet": bs_score,
        "dividend_history": div_score,
        "growth_ceiling": ceil_score,
    }
    sub_sc = {**sub_hk, "return_quality": ret_sc}

    scores_hk = {k: compute_weighted_score(sub_hk, penalty, k) for k in config.WEIGHT_PRESETS}
    scores_sc = {k: compute_weighted_score(sub_sc, penalty, k) for k in config.WEIGHT_PRESETS}
    primary_hk = scores_hk["balanced"]
    primary_sc = scores_sc["balanced"]
    quadrant = _assign_quadrant(stock, primary_hk, sub_hk, flags)

    return {
        **stock,
        "subscores": sub_hk,
        "subscores_hk": sub_hk,
        "subscores_sc": sub_sc,
        "scores": scores_hk,
        "scores_hk": scores_hk,
        "scores_sc": scores_sc,
        "score": primary_hk,
        "score_hk": primary_hk,
        "score_sc": primary_sc,
        "grade": _grade(primary_hk),
        "grade_hk": _grade(primary_hk),
        "grade_sc": _grade(primary_sc),
        "risk_penalty": penalty,
        "red_flags": flags,
        "ceiling_note": ceil_note,
        "quadrant": quadrant,
    }


def score_and_rank_datasets(
    ashare_raw: dict[str, Any],
    hk_raw: dict[str, Any],
    macro: dict[str, Any],
    us_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score all candidates and assemble Top 50 rankings for A-shares, HK stocks, and US stocks."""
    a_scored = [score_stock(s, macro) for s in ashare_raw["candidates"]]
    hk_scored = [score_stock(s, macro) for s in hk_raw["candidates"]]
    us_scored = [score_stock(s, macro) for s in (us_raw or {}).get("candidates", [])]

    # A-share List 1: Qualified (> 2x 10Y CGB regular or total) ranked by Composite Score Top 50
    a_qualified = [s for s in a_scored if s["beats_2x_cgb"]]
    a_qualified_top50 = sorted(
        a_qualified,
        key=lambda x: (x["score"], x["shareholder_return_regular"]),
        reverse=True,
    )[: config.A_SHARE_TOP_N]

    # A-share List 2: Pure TTM Shareholder Return Top 50 (with full scores & risk flags)
    a_yield_top50 = sorted(
        a_scored,
        key=lambda x: (x["shareholder_return_ttm"], x["score"]),
        reverse=True,
    )[: config.A_SHARE_TOP_N]

    # Store full deep-analyzed pools so frontend market-cap filters (>=300亿/1000亿) and full-pool search never miss blue chips
    a_pool_map: dict[str, dict[str, Any]] = {s["code"]: s for s in a_scored}
    hk_pool_map: dict[str, dict[str, Any]] = {s["code"]: s for s in hk_scored}
    us_pool_map: dict[str, dict[str, Any]] = {s["code"]: s for s in us_scored}

    # Full HK Main Board Top 50 (evaluated under HK Local Account after-tax, since non-SC stocks require HK broker)
    hk_all_score_top50 = sorted(hk_scored, key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)[: config.HK_TOP_N]
    hk_all_yield_top50 = sorted(hk_scored, key=lambda x: (x["shareholder_return_hk"], x["score_hk"]), reverse=True)[: config.HK_TOP_N]

    # Stock Connect (港股通) Top 50 (strictly is_stock_connect == True)
    hk_sc_scored = [s for s in hk_scored if s.get("is_stock_connect", True)]
    hk_score_top50_hk = sorted(hk_sc_scored, key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)[: config.HK_TOP_N]
    hk_score_top50_sc = sorted(hk_sc_scored, key=lambda x: (x["score_sc"], x["shareholder_return_sc"]), reverse=True)[: config.HK_TOP_N]
    hk_yield_top50_hk = sorted(hk_sc_scored, key=lambda x: (x["shareholder_return_hk"], x["score_hk"]), reverse=True)[: config.HK_TOP_N]
    hk_yield_top50_sc = sorted(hk_sc_scored, key=lambda x: (x["shareholder_return_sc"], x["score_sc"]), reverse=True)[: config.HK_TOP_N]

    # Central SOE (央企) Shareholder Return Top 20 — ranked by pure TTM shareholder return (score as tiebreaker)
    soe_n = getattr(config, "SOE_TOP_N", 20)
    a_soe_top20 = sorted(
        [s for s in a_scored if s.get("ownership_type") == "央企"],
        key=lambda x: (x["shareholder_return_ttm"], x["score"]),
        reverse=True,
    )[:soe_n]
    hk_soe = [s for s in hk_scored if s.get("ownership_type") == "央企"]
    hk_soe_top20_hk = sorted(hk_soe, key=lambda x: (x["shareholder_return_hk"], x["score_hk"]), reverse=True)[:soe_n]
    hk_soe_top20_sc = sorted(
        [s for s in hk_soe if s.get("is_stock_connect", True)],
        key=lambda x: (x["shareholder_return_sc"], x["score_sc"]),
        reverse=True,
    )[:soe_n]

    # US Stocks Top 50 (Score Top 50 requires meaningful >=3% pretax shareholder return floor; Yield Top 50 is unfiltered)
    us_qualified = [s for s in us_scored if s.get("beats_2x_cgb", True)]
    if len(us_qualified) < config.US_TOP_N:
        us_qualified = us_scored
    us_score_top50_cn = sorted(us_qualified, key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)[: config.US_TOP_N]
    us_score_top50_std = sorted(us_qualified, key=lambda x: (x["score_sc"], x["shareholder_return_sc"]), reverse=True)[: config.US_TOP_N]
    us_yield_top50_cn = sorted(us_scored, key=lambda x: (x["shareholder_return_hk"], x["score_hk"]), reverse=True)[: config.US_TOP_N]
    us_yield_top50_std = sorted(us_scored, key=lambda x: (x["shareholder_return_sc"], x["score_sc"]), reverse=True)[: config.US_TOP_N]

    # Assign initial ranks
    for idx, s in enumerate(a_qualified_top50, 1):
        s["rank_qualified"] = idx
    for idx, s in enumerate(a_yield_top50, 1):
        s["rank_yield"] = idx
    for idx, s in enumerate(hk_all_score_top50, 1):
        s["rank_all_score_hk"] = idx
    for idx, s in enumerate(hk_all_yield_top50, 1):
        s["rank_all_yield_hk"] = idx
    for idx, s in enumerate(hk_score_top50_hk, 1):
        s["rank_score_hk"] = idx
    for idx, s in enumerate(hk_score_top50_sc, 1):
        s["rank_score_sc"] = idx
    for idx, s in enumerate(hk_yield_top50_hk, 1):
        s["rank_yield_hk"] = idx
    for idx, s in enumerate(hk_yield_top50_sc, 1):
        s["rank_yield_sc"] = idx
    for idx, s in enumerate(a_soe_top20, 1):
        s["rank_soe"] = idx
    for idx, s in enumerate(hk_soe_top20_hk, 1):
        s["rank_soe_hk"] = idx
    for idx, s in enumerate(hk_soe_top20_sc, 1):
        s["rank_soe_sc"] = idx
    for idx, s in enumerate(us_score_top50_cn, 1):
        s["rank_us_score_cn"] = idx
    for idx, s in enumerate(us_yield_top50_cn, 1):
        s["rank_us_yield_cn"] = idx

    return {
        "macro": {
            **macro,
            "hk_blended_anchor": round(0.5 * macro["cn_10y_double"] + 0.5 * macro["us_10y_yield"], 2),
        },
        "stats": {
            "a_universe": ashare_raw["universe_count"],
            "a_qualified_2x_cgb": ashare_raw["qualified_2x_cgb_count"],
            "a_deep_analyzed": ashare_raw["deep_analyzed_count"],
            "a_s_grade": sum(1 for x in a_qualified_top50 if x["grade"] == "S"),
            "a_avg_return_top50": round(sum(x["shareholder_return_ttm"] for x in a_qualified_top50) / max(1, len(a_qualified_top50)), 2),
            "hk_universe": hk_raw["universe_count"],
            "hk_deep_analyzed": hk_raw["deep_analyzed_count"],
            "hk_all_universe": hk_raw.get("all_universe_count", hk_raw["universe_count"]),
            "hk_all_deep_analyzed": hk_raw.get("all_deep_analyzed_count", hk_raw["deep_analyzed_count"]),
            "hk_all_s_grade": sum(1 for x in hk_all_score_top50 if x["grade_hk"] == "S"),
            "hk_all_avg_return_top50": round(sum(x["shareholder_return_hk"] for x in hk_all_score_top50) / max(1, len(hk_all_score_top50)), 2),
            "hk_s_grade_hk": sum(1 for x in hk_score_top50_hk if x["grade_hk"] == "S"),
            "hk_s_grade_sc": sum(1 for x in hk_score_top50_sc if x["grade_sc"] == "S"),
            "hk_avg_return_hk_top50": round(sum(x["shareholder_return_hk"] for x in hk_score_top50_hk) / max(1, len(hk_score_top50_hk)), 2),
            "hk_avg_return_sc_top50": round(sum(x["shareholder_return_sc"] for x in hk_score_top50_sc) / max(1, len(hk_score_top50_sc)), 2),
            "a_soe_count": sum(1 for x in a_scored if x.get("ownership_type") == "央企"),
            "hk_soe_count": len(hk_soe),
            "a_soe_avg_return_top20": round(sum(x["shareholder_return_ttm"] for x in a_soe_top20) / max(1, len(a_soe_top20)), 2),
            "hk_soe_avg_return_hk_top20": round(sum(x["shareholder_return_hk"] for x in hk_soe_top20_hk) / max(1, len(hk_soe_top20_hk)), 2),
            "us_universe": (us_raw or {}).get("universe_count", 0),
            "us_deep_analyzed": (us_raw or {}).get("deep_analyzed_count", 0),
            "us_s_grade_cn": sum(1 for x in us_score_top50_cn if x["grade_hk"] == "S"),
            "us_s_grade_std": sum(1 for x in us_score_top50_std if x["grade_sc"] == "S"),
            "us_avg_return_cn_top50": round(sum(x["shareholder_return_hk"] for x in us_score_top50_cn) / max(1, len(us_score_top50_cn)), 2),
            "us_avg_return_std_top50": round(sum(x["shareholder_return_sc"] for x in us_score_top50_std) / max(1, len(us_score_top50_std)), 2),
        },
        "a_pool": list(a_pool_map.values()),
        "hk_pool": list(hk_pool_map.values()),
        "us_pool": list(us_pool_map.values()),
        "top50_codes": {
            "a_qualified": [x["code"] for x in a_qualified_top50],
            "a_yield": [x["code"] for x in a_yield_top50],
            "hk_all_score": [x["code"] for x in hk_all_score_top50],
            "hk_all_yield": [x["code"] for x in hk_all_yield_top50],
            "hk_score_hk": [x["code"] for x in hk_score_top50_hk],
            "hk_score_sc": [x["code"] for x in hk_score_top50_sc],
            "hk_yield_hk": [x["code"] for x in hk_yield_top50_hk],
            "hk_yield_sc": [x["code"] for x in hk_yield_top50_sc],
            "a_soe": [x["code"] for x in a_soe_top20],
            "hk_soe_hk": [x["code"] for x in hk_soe_top20_hk],
            "hk_soe_sc": [x["code"] for x in hk_soe_top20_sc],
            "us_score_cn": [x["code"] for x in us_score_top50_cn],
            "us_score_std": [x["code"] for x in us_score_top50_std],
            "us_yield_cn": [x["code"] for x in us_yield_top50_cn],
            "us_yield_std": [x["code"] for x in us_yield_top50_std],
        },
    }
