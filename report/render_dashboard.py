"""Render self-contained interactive HTML Top 50 dashboard (compact columnar payload) and Markdown weekly brief."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from report.gemini_assistant import ASSISTANT_DRAWER_HTML, ASSISTANT_SCRIPT, ASSISTANT_STYLE


def render_markdown_brief(dataset: dict[str, Any]) -> str:
    """Generate a concise weekly Markdown briefing summarizing macro anchors, Top 15 A/HK/US, and weekly diff."""
    m = dataset["macro"]
    st = dataset["stats"]
    a_map = {x["code"]: x for x in dataset["a_pool"]}
    hk_map = {x["code"]: x for x in dataset["hk_pool"]}
    us_map = {x["code"]: x for x in dataset.get("us_pool", [])}

    a_top = [a_map[c] for c in dataset["top50_codes"]["a_qualified"][:15] if c in a_map]
    hk_all_top = [hk_map[c] for c in (dataset["top50_codes"].get("hk_all_score") or dataset["top50_codes"]["hk_score_hk"])[:15] if c in hk_map]
    hk_top_hk = [hk_map[c] for c in dataset["top50_codes"]["hk_score_hk"][:15] if c in hk_map]
    us_top_cn = [us_map[c] for c in dataset["top50_codes"].get("us_score_cn", [])[:15] if c in us_map]
    a_soe_top = [a_map[c] for c in dataset["top50_codes"].get("a_soe", [])[:20] if c in a_map]
    hk_soe_top = [hk_map[c] for c in dataset["top50_codes"].get("hk_soe_hk", [])[:20] if c in hk_map]

    hk_all_u = st.get("hk_all_universe", st["hk_universe"])
    hk_all_d = st.get("hk_all_deep_analyzed", st["hk_deep_analyzed"])
    us_u = st.get("us_universe", 0)
    us_d = st.get("us_deep_analyzed", 0)

    lines = [
        f"# A股 · 港股 · 美股股东回报周度分析简报（{dataset.get('run_date', '')}）",
        "",
        f"> 更新时间：{dataset.get('generated_at_hk', '')} | 数据来源：东方财富数据中心、Nasdaq、腾讯行情、公开财报与回购公告",
        "",
        "## 一、宏观无风险定价锚点",
        f"- **中国 10 年期国债收益率**：`{m['cn_10y_yield']:.2f}%`（截至 {m['cn_10y_date']}）→ **A 股严选 2× 门槛：`{m['cn_10y_double']:.2f}%`**",
        f"- **美国 10 年期国债收益率**：`{m['us_10y_yield']:.2f}%`（截至 {m['us_10y_date']}）→ **美股定价锚：`{m['us_10y_yield']:.2f}%`** / **港股中/美混合锚：`{m['hk_blended_anchor']:.2f}%`**",
        f"- **参考汇率**：`1 CNY = {m['cny_to_hkd']:.4f} HKD`，`1 USD = {m['usd_to_hkd']:.4f} HKD`",
        f"- **覆盖范围**：A 股活跃标的 `{st['a_universe']}` 只（超 2× 国债 `{st['a_qualified_2x_cgb']}` 只，深度体检 `{st['a_deep_analyzed']}` 只，其中央企 `{st.get('a_soe_count', 0)}` 只）；全部港股主板 `{hk_all_u}` 只（深度体检 `{hk_all_d}` 只，港股通 `{st['hk_universe']}` 只，央企 `{st.get('hk_soe_count', 0)}` 只）；美股(≥$50亿) `{us_u}` 只（深度体检 `{us_d}` 只）",
        "",
        "## 二、A 股达标严选 Top 15（完整 Top 50 见交互看板）",
        "| 排名 | 代码 | 名称 | 性质 | 大股东持股 | 行业 | 评级/总分 | TTM股东回报 (股息+注销回购) | 分红率 | FCF覆盖 | 有息负债率 | 10年派息 | 象限标签 |",
        "| :---: | :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for i, s in enumerate(a_top, 1):
        fcf_str = f"{s['fcf_coverage']:.2f}x" if s.get("fcf_coverage") is not None else ("金融分轨" if s["is_financial"] else "-")
        debt_str = f"{s['interest_debt_ratio']:.1f}%" if s.get("interest_debt_ratio") is not None else (f"负债{s['debt_asset_ratio']:.1f}%" if s.get("debt_asset_ratio") else "-")
        pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
        own_str = s.get("ownership_type") or "-"
        hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
        lines.append(
            f"| {i} | `{s['code']}` | {s['name']} | {own_str} | {hp_str} | {s['industry']} | **{s['grade']} ({s['score']})** | "
            f"**{s['shareholder_return_ttm']:.2f}%** ({s['div_yield_ttm']:.2f}%+{s['buyback_yield_ttm']:.2f}%) | "
            f"{pr_str} | {fcf_str} | {debt_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 | {s['quadrant']} |"
        )

    lines += [
        "",
        "## 三、全部港股综合打分 Top 15（香港账户税后，含非港股通）",
        "| 排名 | 代码 | 名称 | 港股通 | 性质 | 大股东持股 | 税务类型 | 香港账户得分 | 香港账户回报 | 净回购率 | 分红率 | 10年派息 |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for i, s in enumerate(hk_all_top, 1):
        pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
        own_str = s.get("ownership_type") or "-"
        hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
        sc_str = "是" if s.get("is_stock_connect", True) else "非港股通"
        lines.append(
            f"| {i} | `{s['code']}.HK` | {s['name']} | {sc_str} | {own_str} | {hp_str} | {s['tax_label']} | **{s['grade_hk']} ({s['score_hk']})** | "
            f"**{s['shareholder_return_hk']:.2f}%** | {s['buyback_yield_ttm']:.2f}% | {pr_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
        )

    lines += [
        "",
        "## 四、港股通综合打分 Top 15（香港账户 vs 港股通税后对照）",
        "| 排名 | 代码 | 名称 | 性质 | 大股东持股 | 税务类型 | 香港账户得分 | 港股通得分 | 香港账户回报 | 港股通回报 | 净回购率 | 分红率 | 10年派息 |",
        "| :---: | :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for i, s in enumerate(hk_top_hk, 1):
        pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
        own_str = s.get("ownership_type") or "-"
        hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
        lines.append(
            f"| {i} | `{s['code']}.HK` | {s['name']} | {own_str} | {hp_str} | {s['tax_label']} | **{s['grade_hk']} ({s['score_hk']})** | "
            f"{s['grade_sc']} ({s['score_sc']}) | **{s['shareholder_return_hk']:.2f}%** | "
            f"{s['shareholder_return_sc']:.2f}% | {s['buyback_yield_ttm']:.2f}% | {pr_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
        )

    if us_top_cn:
        lines += [
            "",
            "## 五、美股综合打分 Top 15（W-8BEN 10% 协定 vs 标准 30% 税后对照）",
            "| 排名 | 代码 | 名称 | 性质 | 大股东持股 | 税务类型 | W-8BEN得分 | 标准30%得分 | W-8BEN回报 | 标准30%回报 | 净缩股回购 | 分红率 | 10年派息 |",
            "| :---: | :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for i, s in enumerate(us_top_cn, 1):
            pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
            own_str = s.get("ownership_type") or "-"
            hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
            lines.append(
                f"| {i} | `{s['code']}` | {s['name']} | {own_str} | {hp_str} | {s['tax_label']} | **{s['grade_hk']} ({s['score_hk']})** | "
                f"{s['grade_sc']} ({s['score_sc']}) | **{s['shareholder_return_hk']:.2f}%** | "
                f"{s['shareholder_return_sc']:.2f}% | {s['buyback_yield_ttm']:.2f}% | {pr_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
            )

    if a_soe_top or hk_soe_top:
        lines += ["", "## 六、A股与港股央企股东回报 Top 20"]
    if a_soe_top:
        lines += [
            "",
            "### 6.1 A 股央企股东回报 Top 20（按 TTM 股东回报排序）",
            "| 排名 | 代码 | 名称 | 实际控制人 | 大股东持股 | 行业 | TTM股东回报 (股息+注销回购) | 评级/总分 | 分红率 | FCF覆盖 | 10年派息 |",
            "| :---: | :--- | :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: |",
        ]
        for i, s in enumerate(a_soe_top, 1):
            fcf_str = f"{s['fcf_coverage']:.2f}x" if s.get("fcf_coverage") is not None else ("金融分轨" if s["is_financial"] else "-")
            pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
            hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
            ctrl_str = s.get("actual_controller") or "-"
            lines.append(
                f"| {i} | `{s['code']}` | {s['name']} | {ctrl_str} | {hp_str} | {s['industry']} | "
                f"**{s['shareholder_return_ttm']:.2f}%** ({s['div_yield_ttm']:.2f}%+{s['buyback_yield_ttm']:.2f}%) | "
                f"**{s['grade']} ({s['score']})** | {pr_str} | {fcf_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
            )
    if hk_soe_top:
        lines += [
            "",
            "### 6.2 港股央企股东回报 Top 20（按香港账户税后 TTM 股东回报排序，含港股通对照）",
            "| 排名 | 代码 | 名称 | 港股通 | 实际控制人 | 大股东持股 | 香港账户回报 | 港股通回报 | 净回购率 | 评级/总分 | 分红率 | 10年派息 |",
            "| :---: | :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for i, s in enumerate(hk_soe_top, 1):
            pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
            hp_str = f"{s['top_holder_pct']:.1f}%" if s.get("top_holder_pct") is not None else "-"
            ctrl_str = s.get("actual_controller") or "-"
            sc_str = "是" if s.get("is_stock_connect", True) else "非港股通"
            sc_ret = f"{s['shareholder_return_sc']:.2f}%" if s.get("is_stock_connect", True) else "-"
            lines.append(
                f"| {i} | `{s['code']}.HK` | {s['name']} | {sc_str} | {ctrl_str} | {hp_str} | "
                f"**{s['shareholder_return_hk']:.2f}%** | {sc_ret} | {s['buyback_yield_ttm']:.2f}% | "
                f"**{s['grade_hk']} ({s['score_hk']})** | {pr_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
            )

    diff = dataset.get("weekly_diff", {})
    lines += ["", "## 七、周度变动雷达"]
    if not diff.get("has_previous"):
        lines.append(f"- {diff.get('note', '首次建库快照')}")
    else:
        lines.append(f"- 对比上一期快照：`{diff.get('previous_date')}`")
        a_ent = diff["a_qualified"]["entered"]
        a_drp = diff["a_qualified"]["dropped"]
        hk_all_diff = diff.get("hk_all_score") or diff["hk_score_hk"]
        hk_all_ent = hk_all_diff["entered"]
        hk_all_drp = hk_all_diff["dropped"]
        hk_ent = diff["hk_score_hk"]["entered"]
        hk_drp = diff["hk_score_hk"]["dropped"]
        us_diff = diff.get("us_score_cn") or {"entered": [], "dropped": []}
        a_soe_diff = diff.get("a_soe") or {"entered": [], "dropped": []}
        hk_soe_diff = diff.get("hk_soe_hk") or {"entered": [], "dropped": []}
        lines.append(f"- **A 股严选 Top 50**：新进 `{len(a_ent)}` 只，调出 `{len(a_drp)}` 只")
        for x in a_ent[:5]:
            lines.append(f"  - 新进：`{x['code']}` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")
        lines.append(f"- **全部港股 Top 50（香港账户）**：新进 `{len(hk_all_ent)}` 只，调出 `{len(hk_all_drp)}` 只")
        for x in hk_all_ent[:5]:
            lines.append(f"  - 新进：`{x['code']}.HK` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")
        lines.append(f"- **港股通 Top 50（香港账户）**：新进 `{len(hk_ent)}` 只，调出 `{len(hk_drp)}` 只")
        for x in hk_ent[:5]:
            lines.append(f"  - 新进：`{x['code']}.HK` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")
        if us_diff["entered"] or us_diff["dropped"]:
            lines.append(f"- **美股 Top 50（W-8BEN）**：新进 `{len(us_diff['entered'])}` 只，调出 `{len(us_diff['dropped'])}` 只")
            for x in us_diff["entered"][:5]:
                lines.append(f"  - 新进：`{x['code']}` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")
        if a_soe_diff["entered"] or a_soe_diff["dropped"]:
            lines.append(f"- **A 股央企 Top 20**：新进 `{len(a_soe_diff['entered'])}` 只，调出 `{len(a_soe_diff['dropped'])}` 只")
            for x in a_soe_diff["entered"][:5]:
                lines.append(f"  - 新进：`{x['code']}` {x['name']}（回报{x['yield']:.2f}% / {x['score']}分）— {x['reason']}")
        if hk_soe_diff["entered"] or hk_soe_diff["dropped"]:
            lines.append(f"- **港股央企 Top 20（香港账户）**：新进 `{len(hk_soe_diff['entered'])}` 只，调出 `{len(hk_soe_diff['dropped'])}` 只")
            for x in hk_soe_diff["entered"][:5]:
                lines.append(f"  - 新进：`{x['code']}.HK` {x['name']}（回报{x['yield']:.2f}% / {x['score']}分）— {x['reason']}")

    return "\n".join(lines) + "\n"


def _pack_stock(s: dict[str, Any]) -> list[Any]:
    """Pack one stock dict into a compact positional tuple for minimal HTML payload."""
    is_dual = s["market"] in ("HK", "US")
    sub = s["subscores"]
    sub_arr = [sub["return_quality"], sub["cashflow"], sub["balance_sheet"], sub["dividend_history"], sub["growth_ceiling"]]
    if is_dual:
        sub_arr.append(s["subscores_sc"]["return_quality"])
    fm = s.get("fin_metrics") or {}
    fm_arr = [fm.get("core_tier1_ratio"), fm.get("npl_ratio"), fm.get("provision_coverage")] if s.get("is_financial") else None
    return [
        s["code"],                                          # 0
        s["name"],                                          # 1
        s["industry"],                                      # 2
        round(s["price"], 2),                               # 3
        round(s["market_cap"] / 1e8, 1),                    # 4 mcap (亿 RMB/HKD/USD)
        round(s["pe_ttm"], 1) if s.get("pe_ttm") else None, # 5
        round(s["pb"], 2) if s.get("pb") else None,         # 6
        1 if s.get("is_financial") else 0,                  # 7
        1 if s.get("beats_2x_cgb") else 0,                  # 8
        s["shareholder_return_ttm"],                        # 9 (A total / HK acct / US W-8BEN 10%)
        s["shareholder_return_regular"],                    # 10
        s["div_yield_ttm"],                                 # 11 (A total / HK & US pretax div)
        s["buyback_yield_ttm"],                             # 12 (A cancel / HK & US true net)
        s.get("special_div_yield_ttm", 0),                  # 13
        s.get("other_buyback_yield_ttm", 0) if not is_dual else s["shareholder_return_sc"],  # 14
        s.get("shareholder_return_pretax", s["shareholder_return_ttm"]),                     # 15
        s.get("div_yield_hk", s["div_yield_ttm"]),          # 16
        s.get("div_yield_sc", s["div_yield_ttm"]),          # 17
        s.get("tax_label", ""),                             # 18
        s.get("hk_tax_rate", 0),                            # 19
        s.get("sc_tax_rate", 0),                            # 20
        s.get("fcf_coverage"),                              # 21
        s.get("ocf_ttm_b"),                                 # 22
        s.get("fcf_ttm_b"),                                 # 23
        s.get("ocf_to_np_3y"),                              # 24
        s.get("interest_debt_ratio"),                       # 25
        s.get("debt_asset_ratio"),                          # 26
        s.get("net_debt_to_equity"),                        # 27
        s.get("cash_to_short_debt"),                        # 28
        [round(x["dps"], 3) for x in (s.get("div_10y") or s.get("div_5y") or [])],  # 29 dps 10y
        s.get("div_years_paid", 0),                         # 30 (5y)
        s.get("div_cuts_5y", 0),                            # 31
        s.get("dps_cagr_5y"),                               # 32
        s.get("roic_3y_avg"),                               # 33
        s.get("roe_3y_avg"),                                # 34
        s.get("rev_cagr_5y"),                               # 35
        s.get("np_cagr_5y"),                                # 36
        s.get("rev_yoy_latest"),                            # 37
        s.get("np_yoy_latest"),                             # 38
        s.get("hist_yield_percentile"),                     # 39
        sub_arr,                                            # 40
        s.get("risk_penalty", 0),                           # 41
        [[f["label"], f["penalty"], f["detail"]] for f in (s.get("red_flags") or [])],  # 42
        s.get("quadrant", ""),                              # 43
        s.get("ceiling_note", ""),                          # 44
        [[h["year"], h["ocf"], h["fcf"], h["capex"]] for h in (s.get("fcf_history") or [])],  # 45
        fm_arr,                                             # 46
        1 if s.get("wow_new_entry") else 0,                 # 47
        s.get("report_date", ""),                           # 48
        round(s.get("ttm_total_dps", 0), 3),                # 49
        s.get("buyback_note", "") if not is_dual else s.get("reg_place", ""),  # 50
        s.get("fcf_3y_avg_b"),                              # 51
        s.get("capex_ttm_b"),                               # 52
        s.get("div_years_paid_10y", s.get("div_years_paid", 0)),  # 53
        s.get("dps_cagr_10y"),                              # 54
        s.get("buyback_note", "") if is_dual else "",       # 55 HK/US buyback audit note
        s.get("payout_ratio"),                              # 56 annual payout ratio (%)
        s.get("ownership_type", ""),                        # 57 ownership category
        s.get("actual_controller", ""),                     # 58 actual controller
        s.get("top_holder_name", ""),                       # 59 #1 real entity shareholder
        s.get("top_holder_pct"),                            # 60 #1 shareholder pct (%)
        s.get("holder_report_date", ""),                    # 61 shareholder report date
        s.get("company_profile", ""),                       # 62 concise company profile
        s.get("gross_margin"),                              # 63 gross margin (%)
        s.get("net_margin"),                                # 64 net margin (%)
        s.get("latest_q_label", ""),                        # 65 latest quarter/period label
        s.get("latest_q_rev_yoy"),                          # 66 latest quarter/period rev YoY (%)
        s.get("latest_q_np_yoy"),                           # 67 latest quarter/period net profit YoY (%)
        s.get("ttm_rev_yoy"),                               # 68 rolling TTM rev YoY (%)
        s.get("ttm_np_yoy"),                                # 69 rolling TTM net profit YoY (%)
        [[x["name"], x["pct"], x.get("gm")] for x in (s.get("rev_breakdown") or [])],  # 70 main revenue breakdown
        s.get("rev_breakdown_period", ""),                  # 71 revenue breakdown period
        1 if s.get("is_stock_connect", True) else 0,        # 72 HK: Stock Connect / US: ordinary (non-ADR)
        (
            [[x["amt"], x["shares"]] for x in (s.get("buyback_10y") or [])]
            if any((x.get("amt") or 0) > 0 or (x.get("shares") or 0) > 0 for x in (s.get("buyback_10y") or []))
            else []
        ),                                                  # 73 10Y buyback [[amt_yi, shares_wan], ...]
        s.get("ttm_buyback_amt", 0),                        # 74 TTM buyback amt (亿)
        s.get("ttm_buyback_shares", 0),                     # 75 TTM cancelled/net-shrunk shares (万股)
        s.get("buyback_10y_amt_total", 0),                  # 76 10Y+YTD cumulative buyback amt (亿)
        s.get("buyback_10y_shares_total", 0),               # 77 10Y+YTD cumulative cancelled/shrunk shares (万股)
        s.get("buyback_years_10y", 0),                      # 78 active buyback years in 10Y (0..10)
        s.get("shares_chg_10y_pct"),                        # 79 10Y split-adjusted net share count change (%)
        s.get("cancel_pct_10y", 0),                         # 80 10Y+YTD cancelled/shrunk shares as % of current shares
        s.get("buyback_10y_other_amt", 0),                  # 81 A-share excluded non-cancel ESOP buyback amt (亿)
        s.get("buyback_10y_basis", ""),                     # 82 buyback audit basis note
    ]


def build_compact_payload(dataset: dict[str, Any]) -> dict[str, Any]:
    """Build compact payload containing full deep-analyzed A/HK/US pools for filtering & deep search."""
    from datetime import datetime, timedelta
    a_sorted = sorted(dataset["a_pool"], key=lambda x: (x["score"], x["shareholder_return_regular"]), reverse=True)
    hk_sorted = sorted(dataset["hk_pool"], key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)
    us_sorted = sorted(dataset.get("us_pool", []), key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)

    run_dt_str = str(dataset.get("run_date") or "")[:10]
    try:
        dt_end = datetime.strptime(run_dt_str, "%Y-%m-%d")
        ttm_window = f"{(dt_end - timedelta(days=365)).strftime('%Y-%m-%d')} ~ {run_dt_str}"
    except ValueError:
        ttm_window = f"近365天 ~ {run_dt_str}"

    sample_div = (dataset["a_pool"][0].get("div_10y") or dataset["a_pool"][0].get("div_5y") or []) if dataset["a_pool"] else []
    div_years = [x["year"] for x in sample_div] or [str(y) for y in range(2016, 2026)]
    macro = {k: v for k, v in dataset["macro"].items() if k not in ("cn_history", "us_history")}
    return {
        "run_date": run_dt_str,
        "ttm_window": ttm_window,
        "generated_at_hk": dataset.get("generated_at_hk"),
        "div_years": div_years,
        "macro": macro,
        "stats": dataset["stats"],
        "weekly_diff": dataset.get("weekly_diff", {}),
        "a": [_pack_stock(s) for s in a_sorted],
        "hk": [_pack_stock(s) for s in hk_sorted],
        "us": [_pack_stock(s) for s in us_sorted],
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>A股 · 港股 · 美股股东回报 Top 50 动态分析系统</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <style>
    *{box-sizing:border-box}
    .tabular-nums{font-variant-numeric:tabular-nums}
    .no-scrollbar::-webkit-scrollbar{display:none}
    .no-scrollbar{-ms-overflow-style:none;scrollbar-width:none}
    .grade-S{background:color-mix(in srgb,var(--success) 16%,transparent);color:var(--success);border:1px solid color-mix(in srgb,var(--success) 42%,transparent)}
    .grade-A{background:color-mix(in srgb,var(--primary) 14%,transparent);color:var(--primary);border:1px solid color-mix(in srgb,var(--primary) 38%,transparent)}
    .grade-B{background:color-mix(in srgb,var(--warning) 16%,transparent);color:var(--warning);border:1px solid color-mix(in srgb,var(--warning) 42%,transparent)}
    .grade-C{background:color-mix(in srgb,var(--error) 14%,transparent);color:var(--error);border:1px solid color-mix(in srgb,var(--error) 38%,transparent)}
    .pill-muted{background:color-mix(in srgb,var(--muted-foreground) 11%,transparent);color:var(--muted-foreground)}
    .pill-warn{background:color-mix(in srgb,var(--error) 13%,transparent);color:var(--error)}
    .pill-good{background:color-mix(in srgb,var(--success) 14%,transparent);color:var(--success)}
    .pill-info{background:color-mix(in srgb,var(--primary) 13%,transparent);color:var(--primary)}
    .own-central{background:color-mix(in srgb,var(--primary) 14%,transparent);color:var(--primary)}
    .own-local{background:color-mix(in srgb,var(--chart-4) 15%,transparent);color:var(--chart-4)}
    .own-private{background:color-mix(in srgb,var(--success) 14%,transparent);color:var(--success)}
    .own-foreign{background:color-mix(in srgb,var(--warning) 16%,transparent);color:var(--warning)}
    .own-public{background:color-mix(in srgb,var(--muted-foreground) 12%,transparent);color:var(--muted-foreground)}
    .tab-active{background:var(--primary);color:var(--primary-foreground);box-shadow:0 1px 2px rgba(0,0,0,.12)}
    .tab-inactive{background:transparent;color:var(--muted-foreground)}
    .tab-inactive:hover{color:var(--foreground);background:color-mix(in srgb,var(--muted-foreground) 9%,transparent)}
    .seg-active{background:var(--primary);color:var(--primary-foreground)}
    .seg-inactive{background:var(--background);color:var(--muted-foreground);border:1px solid var(--border)}
    .seg-inactive:hover{color:var(--foreground);border-color:var(--primary)}
    .rank-top{background:color-mix(in srgb,var(--primary) 14%,transparent);color:var(--primary)}
    .tbl-wrap{max-height:76vh;overflow:auto;scrollbar-width:thin}
    .tbl-head th{position:sticky;top:0;z-index:20;background:var(--background);box-shadow:inset 0 -1px 0 var(--border)}
    .sticky-rank{position:sticky;left:0;z-index:10;width:44px;min-width:44px;max-width:44px;background:var(--card)}
    .sticky-name{position:sticky;left:44px;z-index:10;background:var(--card);box-shadow:inset -1px 0 0 var(--border)}
    .tbl-head th.sticky-rank{z-index:30;background:var(--background);box-shadow:inset 0 -1px 0 var(--border)}
    .tbl-head th.sticky-name{z-index:30;background:var(--background);box-shadow:inset 0 -1px 0 var(--border),inset -1px 0 0 var(--border)}
    tbody td{border-bottom:1px solid var(--border)}
    tbody tr.row-zebra,tbody tr.row-zebra .sticky-rank,tbody tr.row-zebra .sticky-name{background:color-mix(in srgb,var(--muted-foreground) 3%,var(--card))}
    tbody tr.row-hover:hover,tbody tr.row-hover:hover .sticky-rank,tbody tr.row-hover:hover .sticky-name{background:color-mix(in srgb,var(--primary) 7%,var(--card))}
    .ctl-h{height:34px}
    select.ctl-h{appearance:auto}
    /*__ASSISTANT_STYLE__*/
  </style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased min-h-screen m-0 p-0 text-sm">
  <div class="max-w-[1560px] mx-auto px-3 sm:px-6 py-4 sm:py-5 space-y-4">
    <header class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
        <div class="space-y-1.5">
          <div class="flex flex-wrap items-center gap-2.5">
            <h1 class="text-lg sm:text-2xl font-bold tracking-tight">A股 · 港股 · 美股股东回报 Top 50 分析系统</h1>
            <span class="inline-flex items-center gap-1.5 text-xs px-2.5 py-0.5 rounded-full pill-good font-medium">
              <span class="w-1.5 h-1.5 rounded-full bg-[var(--success)]"></span>每周末自动更新
            </span>
          </div>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]">
            <span>滚动 TTM 窗口：<span id="hdr-ttm-win" class="font-mono text-[var(--foreground)] font-medium"></span></span>
            <span class="opacity-40">|</span>
            <span>近365天实时除息 + A股真注销 / 港美股真实净缩股</span>
            <span class="opacity-40">|</span>
            <span>更新于 <span id="hdr-updated" class="font-mono"></span></span>
          </div>
        </div>
        <!--__HEADER_ACTIONS__-->
      </div>
      <div id="macro-cards" class="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3"></div>
    </header>

    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <nav id="main-tabs" class="inline-flex flex-wrap items-center gap-1 p-1 bg-[var(--card)] border border-[var(--border)] rounded-xl max-w-full"></nav>
    </div>

    <section id="controls-bar" class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-3.5 sm:p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-[var(--muted-foreground)]">打分风格</span>
          <div id="preset-buttons" class="inline-flex flex-wrap gap-1.5"></div>
          <span id="preset-desc" class="text-xs text-[var(--muted-foreground)] hidden 2xl:inline pl-1"></span>
        </div>
        <div id="soe-rank-wrap" class="hidden flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-[var(--muted-foreground)]">央企排榜</span>
          <div id="soe-rank-buttons" class="inline-flex flex-wrap gap-1.5"></div>
        </div>
        <div id="hk-channel-wrap" class="hidden flex flex-wrap items-center gap-2">
          <span id="tax-channel-title" class="text-xs font-semibold text-[var(--muted-foreground)]">港股税务</span>
          <div id="hk-channel-buttons" class="inline-flex flex-wrap gap-1.5"></div>
          <span id="hk-channel-note" class="text-xs text-[var(--muted-foreground)] hidden sm:inline"></span>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2 pt-3 border-t border-[var(--border)]">
        <div class="relative">
          <input id="search-input" type="text" placeholder="搜索代码 / 名称 / 业务 / 股东..." class="ctl-h text-xs pl-3 pr-7 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] placeholder:text-[var(--placeholder)] w-52 sm:w-60 focus:outline-none focus:border-[var(--primary)]" />
          <button id="btn-clear-search" class="hidden absolute right-2 top-1/2 -translate-y-1/2 text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer px-1" title="清除搜索">✕</button>
        </div>
        <select id="filter-ownership" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">性质：全部</option>
          <option value="央企">仅央企</option>
          <option value="地方国企">仅地方国企</option>
          <option value="SOE">央企 + 地方国企</option>
          <option value="民企">仅民企</option>
          <option value="外资">仅外资</option>
          <option value="公众/无实控">公众 / 无实控</option>
        </select>
        <select id="filter-mcap" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="0">市值：全部 (≥50亿)</option>
          <option value="100">市值：百亿以上 (≥100亿)</option>
          <option value="300">市值：中大盘 (≥300亿)</option>
          <option value="1000">市值：千亿蓝筹 (≥1000亿)</option>
        </select>
        <select id="filter-grade" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">评级：全部 (S/A/B/C)</option>
          <option value="S">仅 S 级 (≥85 核心底仓)</option>
          <option value="A">仅 A 级 (75–84 优选)</option>
          <option value="B">仅 B 级 (65–74 周期/博弈)</option>
          <option value="C">仅 C 级 (&lt;65 预警)</option>
        </select>
        <select id="filter-quadrant" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">象限：全部</option>
          <option value="稳健现金牛">稳健现金牛</option>
          <option value="红利+成长">红利+成长</option>
          <option value="Capex拐点潜伏">Capex拐点潜伏</option>
          <option value="强周期/择时型">强周期/择时型</option>
          <option value="高息排雷预警">高息排雷预警</option>
        </select>
        <select id="filter-sector" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">板块：金融 + 实业</option>
          <option value="NON_FIN">仅非金融实业</option>
          <option value="FIN">仅金融股(分轨)</option>
        </select>
        <label class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] inline-flex items-center gap-1.5 text-[var(--muted-foreground)] hover:border-[var(--primary)] cursor-pointer select-none">
          <input id="filter-clean" type="checkbox" class="accent-[var(--primary)]" />
          <span>仅无红灯</span>
        </label>
        <label id="filter-non-sc-wrap" class="hidden ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] inline-flex items-center gap-1.5 text-[var(--muted-foreground)] hover:border-[var(--primary)] cursor-pointer select-none" title="仅显示未纳入港股通、需通过香港账户交易的港股主板标的">
          <input id="filter-non-sc" type="checkbox" class="accent-[var(--primary)]" />
          <span>仅非港股通</span>
        </label>
        <button id="btn-reset-filters" class="hidden ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] text-[var(--primary)] hover:border-[var(--primary)] cursor-pointer font-medium">重置筛选</button>
        <span id="row-counter" class="text-xs px-2.5 py-1 rounded-full pill-muted ml-auto tabular-nums font-medium"></span>
      </div>
    </section>

    <main id="table-panel" class="bg-[var(--card)] border border-[var(--border)] rounded-2xl overflow-hidden">
      <div id="tab-subtitle" class="px-4 py-2.5 border-b border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap items-center justify-between gap-2 bg-[var(--background)]"></div>
      <div class="tbl-wrap">
        <table class="w-full text-left border-collapse min-w-[1380px]">
          <thead id="table-head" class="tbl-head text-xs text-[var(--muted-foreground)]"></thead>
          <tbody id="table-body" class="text-xs"></tbody>
        </table>
      </div>
    </main>

    <section id="radar-panel" class="hidden space-y-4"></section>
  </div>

  <div id="detail-modal" class="fixed inset-0 z-50 hidden items-center justify-end bg-black/50 backdrop-blur-[2px]">
    <div id="detail-backdrop" class="absolute inset-0"></div>
    <div class="relative z-10 w-full max-w-2xl h-full max-h-screen overflow-y-auto bg-[var(--card)] border-l border-[var(--border)] shadow-2xl flex flex-col">
      <div class="sticky top-0 z-20 flex items-start justify-between gap-3 px-5 py-4 bg-[var(--card)] border-b border-[var(--border)]">
        <div id="detail-header" class="min-w-0"></div>
        <div class="flex items-center gap-1.5 shrink-0">
          <button id="detail-ask-ai" class="text-xs px-3 py-1.5 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-95 cursor-pointer font-semibold" title="带入该公司完整体检与10年分红回购数据向 Gemini 问询">✨ 问 Gemini</button>
          <button id="detail-close" class="text-xs px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer font-medium">关闭 ✕</button>
        </div>
      </div>
      <div id="detail-content" class="p-5 space-y-4"></div>
    </div>
  </div>
  <!--__ASSISTANT_DRAWER__-->

  <script>
    const RAW = __PAYLOAD_JSON__;
    const PRESETS = __PRESETS_JSON__;

    function unpack(arr, mkt) {
      const yrs = RAW.div_years || ['2016','2017','2018','2019','2020','2021','2022','2023','2024','2025'];
      return arr.map(r => {
        const isDual = mkt === 'HK' || mkt === 'US';
        const sub = { return_quality: r[40][0], cashflow: r[40][1], balance_sheet: r[40][2], dividend_history: r[40][3], growth_ceiling: r[40][4] };
        const subSc = isDual ? { ...sub, return_quality: r[40][5] } : sub;
        return {
          market: mkt, code: r[0], name: r[1], industry: r[2], price: r[3], mcap_yi: r[4], pe_ttm: r[5], pb: r[6],
          is_financial: !!r[7], beats_2x_cgb: !!r[8],
          sr_primary: r[9], sr_regular: r[10], div_yield: r[11], buyback_yield: r[12], special_div: r[13],
          other_bb: isDual ? 0 : r[14], sr_sc: isDual ? r[14] : r[9], sr_pretax: r[15],
          div_hk: r[16], div_sc: r[17], tax_label: r[18], hk_tax: r[19], sc_tax: r[20],
          fcf_cov: r[21], ocf_b: r[22], fcf_b: r[23], ocf_np: r[24],
          idebt: r[25], debt_asset: r[26], net_debt_eq: r[27], cash_sd: r[28],
          div_10y: (r[29] || []).map((v, i) => ({ year: yrs[i] || '', dps: v })),
          div_yrs: r[30], div_cuts: r[31], dps_cagr: r[32],
          roic: r[33], roe: r[34], rev_cagr: r[35], np_cagr: r[36], rev_yoy: r[37], np_yoy: r[38],
          hist_pct: r[39], sub, sub_sc: subSc, penalty: r[41] || 0,
          flags: (r[42] || []).map(f => ({ label: f[0], penalty: f[1], detail: f[2] })),
          quadrant: r[43], ceiling_note: r[44],
          fcf_hist: (r[45] || []).map(h => ({ year: h[0], ocf: h[1], fcf: h[2], capex: h[3] })),
          fm: r[46] ? { ct1: r[46][0], npl: r[46][1], prov: r[46][2] } : {},
          wow_new: !!r[47], report_date: r[48], ttm_dps: r[49], extra_note: r[50] || '', fcf_3y_b: r[51] ?? null, capex_b: r[52] ?? null,
          div_yrs_10: r[53] ?? r[30], dps_cagr_10: r[54] ?? null, hk_bb_note: r[55] || '',
          payout: r[56] ?? null,
          payout_ttm: (r[5] !== null && r[5] > 0 && r[11] > 0) ? Number((r[11] * r[5]).toFixed(1)) : null,
          own_type: r[57] || '',
          controller: r[58] || '',
          top_holder: r[59] || '',
          top_holder_pct: r[60] ?? null,
          holder_date: r[61] || '',
          profile: r[62] || '',
          gm: r[63] ?? null,
          nm: r[64] ?? null,
          q_label: r[65] || '',
          q_rev_yoy: r[66] ?? null,
          q_np_yoy: r[67] ?? null,
          ttm_rev_yoy: r[68] ?? null,
          ttm_np_yoy: r[69] ?? null,
          rev_segs: (r[70] || []).map(x => ({ name: x[0], pct: x[1], gm: x[2] ?? null })),
          rev_segs_period: r[71] || '',
          is_sc: r[72] === undefined ? true : !!r[72],
          bb_10y: (r[73] && r[73].length ? r[73] : yrs.map(() => [0, 0])).map((v, i) => ({ year: yrs[i] || '', amt: v[0] || 0, shares: v[1] || 0 })),
          ttm_bb_amt: r[74] || 0,
          ttm_bb_sh: r[75] || 0,
          bb_tot_amt: r[76] || 0,
          bb_tot_sh: r[77] || 0,
          bb_yrs_10: r[78] || 0,
          sh_chg_10y: r[79] ?? null,
          cancel_pct_10y: r[80] || 0,
          bb_other_amt: r[81] || 0,
          bb_basis: r[82] || '',
        };
      });
    }

    const A_POOL = unpack(RAW.a, 'A');
    const HK_POOL = unpack(RAW.hk, 'HK');
    const US_POOL = unpack(RAW.us || [], 'US');
    const state = { tab: 'a_qualified', preset: 'balanced', hkChannel: 'hk', usChannel: 'cn', soeRank: 'yield', search: '', ownership: 'ALL', mcap: 0, grade: 'ALL', quadrant: 'ALL', sector: 'ALL', cleanOnly: false, nonScOnly: false, sortBy: 'default', sortAsc: false };

    const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const HK_CHANNELS = [
      { id: 'hk', label: '香港账户', note: 'H股/红筹 10% · 本地 0% · 回购 0%' },
      { id: 'sc', label: '港股通个人', note: 'H股/本地 20% · 红筹 28% · 回购 0%' },
      { id: 'pretax', label: '税前口径', note: '未扣红利税 (0%)' },
    ];
    const US_CHANNELS = [
      { id: 'cn', label: 'W-8BEN (10%)', note: '中国居民协定：美股本土股息 10% · 净缩股回购 0%' },
      { id: 'std', label: '标准/港户 (30%)', note: '非协定/香港居民：美股本土股息 30% · 净缩股回购 0%' },
      { id: 'pretax', label: '税前口径', note: '未扣红利税 (0%)' },
    ];
    const SOE_RANKS = [
      { id: 'yield', label: '按股东回报 Top 20', note: '按近365天 TTM 总股东回报率排序（同回报按综合得分）' },
      { id: 'score', label: '按综合打分 Top 20', note: '按当前风格五维综合打分排序（同分按 TTM 回报）' },
    ];
    const chObj = () => HK_CHANNELS.find(c => c.id === state.hkChannel) || HK_CHANNELS[0];
    const usChObj = () => US_CHANNELS.find(c => c.id === state.usChannel) || US_CHANNELS[0];
    const soeRankObj = () => SOE_RANKS.find(r => r.id === state.soeRank) || SOE_RANKS[0];
    const shortTax = s => {
      if (s.market === 'US') {
        if (s.hk_tax === 0 && s.sc_tax === 0) return '零税 0%';
        return s.hk_tax === s.sc_tax ? `源税 ${s.hk_tax}%` : `美股 ${s.hk_tax}/${s.sc_tax}%`;
      }
      return s.is_sc
        ? (s.hk_tax === 0 ? '本地 0/20%' : (s.sc_tax >= 28 ? '红筹 10/28%' : 'H股 10/20%'))
        : (s.hk_tax === 0 ? '本地 0%' : (s.sc_tax >= 28 ? '红筹 10%' : 'H股 10%'));
    };
    const ownBadge = (t, full = false) => {
      if (!t) return '<span class="px-1.5 py-0.5 rounded own-public">-</span>';
      const cls = t === '央企' ? 'own-central' : t === '地方国企' ? 'own-local' : t === '民企' ? 'own-private' : t === '外资' ? 'own-foreign' : 'own-public';
      const lbl = (!full && t === '公众/无实控') ? '公众' : t;
      return `<span class="px-1.5 py-0.5 rounded font-medium whitespace-nowrap ${cls}" title="${esc(t)}">${esc(lbl)}</span>`;
    };
    const TABS = [
      { id: 'a_qualified', label: 'A股 · 达标严选 Top 50', desc: () => `满足 TTM 股东回报 > 2×10Y中债 (${RAW.macro.cn_10y_double.toFixed(2)}%)，按「${PRESETS[state.preset].label}」得分取前 50` },
      { id: 'a_yield', label: 'A股 · 纯回报 Top 50', desc: () => 'A股全市场按 TTM 股东回报率（近365天股息 + 真注销回购）排前 50，附百分制体检与红灯排雷' },
      { id: 'hk_all_score', label: '全部港股 · 综合打分 Top 50', desc: () => `港股主板全市场 (≥30亿港元，含非港股通) 按「${chObj().label}」与「${PRESETS[state.preset].label}」得分取前 50` },
      { id: 'hk_all_yield', label: '全部港股 · 纯回报 Top 50', desc: () => `港股主板全市场 (≥30亿港元，含非港股通) 按「${chObj().label}」近365天 TTM 总股东回报率排前 50` },
      { id: 'hk_score', label: '港股通 · 综合打分 Top 50', desc: () => `港股通标的按「${chObj().label}」与「${PRESETS[state.preset].label}」得分取前 50（含联交所真实净缩股回购）` },
      { id: 'hk_yield', label: '港股通 · 纯回报 Top 50', desc: () => `港股通标的按「${chObj().label}」近365天 TTM 总股东回报率排前 50，附 FCF/负债/分红率与 10年+TTM 派息` },
      { id: 'us_score', label: '美股 · 综合打分 Top 50', desc: () => `美股全市场 (≥$50亿，税前总回报≥3%，锚定 10Y美债 ${RAW.macro.us_10y_yield.toFixed(2)}%) 按「${usChObj().label}」与「${PRESETS[state.preset].label}」得分取前 50` },
      { id: 'us_yield', label: '美股 · 纯回报 Top 50', desc: () => `美股全市场 (≥$50亿) 按「${usChObj().label}」近365天 TTM 总股东回报率（股息 + 扣SBC真实净缩股）排前 50` },
      { id: 'a_soe', label: 'A股 · 央企回报 Top 20', desc: () => `A股央企专榜（国务院国资委/财政部/汇金等直属央企），${state.soeRank === 'score' ? `按「${PRESETS[state.preset].label}」得分取前 20` : '按 TTM 股东回报率（股息 + 真注销回购）排前 20'}，附百分制体检与红灯排雷` },
      { id: 'hk_soe', label: '港股 · 央企回报 Top 20', desc: () => `港股央企专榜（${state.hkChannel === 'sc' ? '港股通央企' : '含非港股通主板央企'}），按「${chObj().label}」${state.soeRank === 'score' ? `与「${PRESETS[state.preset].label}」得分取前 20` : '近365天 TTM 总股东回报率排前 20'}` },
      { id: 'radar', label: '周度雷达 & 方法论', desc: () => '周度进出榜归因、企业性质与四象限分布、双轨评分与港美股红利税规则透明说明' },
    ];

    const fmtN = (v, d = 2, suf = '') => (v === null || v === undefined) ? '<span class="text-[var(--muted-foreground)]">-</span>' : `${Number(v).toFixed(d)}${suf}`;
    const fmtS = (v, d = 1, suf = '%') => {
      if (v === null || v === undefined) return '<span class="text-[var(--muted-foreground)]">-</span>';
      const n = Number(v), c = n > 0 ? 'text-[var(--success)]' : (n < 0 ? 'text-[var(--error)]' : 'text-[var(--muted-foreground)]');
      return `<span class="${c} tabular-nums">${n > 0 ? '+' : ''}${n.toFixed(d)}${suf}</span>`;
    };
    const fmtCap = (yi, u = '亿') => yi >= 10000 ? `${(yi / 10000).toFixed(2)}万${u}` : `${yi.toFixed(0)}${u}`;
    const fmtYiShort = v => v === null || v === undefined ? '-' : (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));
    const fmtShares = (wan, compact = false) => {
      if (!wan || wan <= 0) return compact ? '0' : '0万股';
      if (wan >= 10000) return `${(wan / 10000).toFixed(wan >= 100000 ? 1 : 2)}${compact ? '亿' : '亿股'}`;
      return `${wan >= 100 ? wan.toFixed(0) : wan.toFixed(1)}${compact ? '万' : '万股'}`;
    };
    const fmtBbAmt = (yi, mkt, compact = false) => {
      if (!yi || yi <= 0) return compact ? '0' : (mkt === 'US' ? '$0亿' : (mkt === 'HK' ? '0亿港' : '0亿'));
      const pre = mkt === 'US' ? '$' : '';
      const suf = compact ? '' : (mkt === 'US' ? '亿美元' : (mkt === 'HK' ? '亿港元' : '亿元'));
      if (yi >= 10000) return `${pre}${(yi / 10000).toFixed(2)}万${compact ? '亿' : (mkt === 'US' ? '亿美元' : (mkt === 'HK' ? '亿港元' : '亿元'))}`;
      return `${pre}${yi >= 100 ? yi.toFixed(0) : (yi >= 10 ? yi.toFixed(1) : yi.toFixed(2))}${suf}`;
    };
    const gradeOf = sc => sc >= 85 ? 'S' : sc >= 75 ? 'A' : sc >= 65 ? 'B' : 'C';

    function calcMetrics(s, forceChannel = null) {
      const w = PRESETS[state.preset].weights;
      let subs = s.sub, totalR = s.sr_primary, regR = s.sr_regular, divY = s.div_yield;
      if (s.market === 'HK') {
        const ch = forceChannel || (state.hkChannel === 'sc' && !s.is_sc ? 'hk' : state.hkChannel);
        if (ch === 'sc') { subs = s.sub_sc; totalR = s.sr_sc; divY = s.div_sc; }
        else if (ch === 'hk') { subs = s.sub; totalR = s.sr_primary; divY = s.div_hk; }
        else { subs = s.sub; totalR = s.sr_pretax; divY = s.div_yield; }
      } else if (s.market === 'US') {
        const ch = forceChannel || state.usChannel;
        if (ch === 'std') { subs = s.sub_sc; totalR = s.sr_sc; divY = s.div_sc; }
        else if (ch === 'cn') { subs = s.sub; totalR = s.sr_primary; divY = s.div_hk; }
        else { subs = s.sub; totalR = s.sr_pretax; divY = s.div_yield; }
      }
      const raw = (subs.return_quality * w.return_quality + subs.cashflow * w.cashflow + subs.balance_sheet * w.balance_sheet + subs.dividend_history * w.dividend_history + subs.growth_ceiling * w.growth_ceiling) / 100;
      const score = Math.max(0, Math.min(100, Number((raw - s.penalty).toFixed(1))));
      return { subs, score, grade: gradeOf(score), totalR, regR, divY, bbY: s.buyback_yield || 0 };
    }

    function spark10Y(d10, ttmDps) {
      if (!d10 || !d10.length) return '-';
      const series = [...d10.map(x => ({ y: x.year, v: x.dps || 0, ttm: false })), { y: 'TTM(近12月)', v: ttmDps || 0, ttm: true }];
      const max = Math.max(...series.map(x => x.v), 0.001);
      const w = series.length * 6 + 2;
      return `<svg width="${w}" height="24" viewBox="0 0 ${w} 24" class="shrink-0 inline-block align-middle">${series.map((d, i) => {
        const h = Math.max(2, Math.round((d.v / max) * 21));
        const fill = d.v <= 0 ? 'var(--border)' : (d.ttm ? 'var(--chart-2)' : 'var(--chart-1)');
        return `<rect x="${i * 6 + 1}" y="${24 - h}" width="4" height="${h}" rx="1" fill="${fill}"><title>${d.y}: ${d.v}</title></rect>`;
      }).join('')}</svg>`;
    }

    function renderMacro() {
      const m = RAW.macro, st = RAW.stats;
      document.getElementById('hdr-updated').textContent = RAW.generated_at_hk || RAW.run_date;
      document.getElementById('hdr-ttm-win').textContent = RAW.ttm_window || `近365天 ~ ${RAW.run_date}`;
      const hkAllAvg = st.hk_all_avg_return_top50 ?? st.hk_avg_return_hk_top50;
      const hkAllUni = st.hk_all_universe ?? st.hk_universe;
      const usCnAvg = st.us_avg_return_cn_top50 ?? 0;
      const usStdAvg = st.us_avg_return_std_top50 ?? 0;
      const cards = [
        ['A股锚点 · 2×10Y中债', `${m.cn_10y_double.toFixed(2)}%`, `10Y中债 ${m.cn_10y_yield.toFixed(2)}%（${m.cn_10y_date}）`, 'var(--primary)', 'text-[var(--primary)]'],
        ['美债锚点 · 10Y美债', `${m.us_10y_yield.toFixed(2)}%`, `港股混合锚 ${m.hk_blended_anchor.toFixed(2)}% · CNY/HKD ${m.cny_to_hkd.toFixed(3)}`, 'var(--chart-2)', 'text-[var(--chart-2)]'],
        ['A股达标严选 (>2×国债)', `${st.a_qualified_2x_cgb} 只`, `活跃 ${st.a_universe} 只 · Top 50 均回报 ${st.a_avg_return_top50.toFixed(2)}%`, 'var(--success)', 'text-[var(--success)]'],
        ['港股 Top 50 税后均回报', `${hkAllAvg.toFixed(2)}% / ${st.hk_avg_return_sc_top50.toFixed(2)}%`, `主板(${hkAllUni}只)港户 / 港股通(${st.hk_universe}只)`, 'var(--warning)', 'text-[var(--warning)]'],
        ['美股 Top 50 税后均回报', `${usCnAvg.toFixed(2)}% / ${usStdAvg.toFixed(2)}%`, `W-8BEN 10% / 标准30% · 覆盖 ${st.us_universe || 0} 只`, 'var(--chart-4)', 'text-[var(--chart-4)]'],
      ];
      document.getElementById('macro-cards').innerHTML = cards.map(([t, v, s, barC, txtC]) => `
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-xl px-3.5 py-3" style="border-left:3px solid ${barC}">
          <div class="text-xs text-[var(--muted-foreground)] font-medium">${t}</div>
          <div class="text-lg sm:text-xl font-bold tabular-nums tracking-tight mt-1 ${txtC}">${v}</div>
          <div class="text-xs text-[var(--muted-foreground)] mt-1 truncate">${s}</div>
        </div>`).join('');
    }

    function renderTabs() {
      document.getElementById('main-tabs').innerHTML = TABS.map(t => `<button data-tab="${t.id}" class="text-xs font-semibold px-3 py-1.5 rounded-lg whitespace-nowrap cursor-pointer transition ${state.tab === t.id ? 'tab-active' : 'tab-inactive'}">${t.label}</button>`).join('');
      document.querySelectorAll('#main-tabs button').forEach(b => b.onclick = () => { state.tab = b.dataset.tab; state.sortBy = 'default'; renderAll(); });
    }

    function renderControls() {
      const isRadar = state.tab === 'radar', isHK = state.tab.startsWith('hk_'), isHKAll = state.tab.startsWith('hk_all_'), isUS = state.tab.startsWith('us_'), isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe';
      const allowNonSc = isHKAll || (state.tab === 'hk_soe' && state.hkChannel !== 'sc');
      if (isHKAll && state.hkChannel === 'sc') state.hkChannel = 'hk';
      if (!allowNonSc && state.nonScOnly) { state.nonScOnly = false; document.getElementById('filter-non-sc').checked = false; }

      document.getElementById('controls-bar').classList.toggle('hidden', isRadar);
      document.getElementById('table-panel').classList.toggle('hidden', isRadar);
      document.getElementById('radar-panel').classList.toggle('hidden', !isRadar);
      document.getElementById('soe-rank-wrap').classList.toggle('hidden', !isSOE);
      document.getElementById('hk-channel-wrap').classList.toggle('hidden', !(isHK || isUS));
      document.getElementById('filter-ownership').classList.toggle('hidden', isSOE);
      document.getElementById('filter-non-sc-wrap').classList.toggle('hidden', !allowNonSc);
      document.getElementById('btn-export').textContent = isSOE ? '导出 Top 20 CSV' : '导出 Top 50 CSV';

      const mcapOpts = document.querySelectorAll('#filter-mcap option');
      if (mcapOpts.length >= 4) {
        mcapOpts[0].textContent = isUS ? '市值：全部 (≥$50亿)' : (allowNonSc ? '市值：全部 (≥30亿港)' : '市值：全部 (≥50亿)');
        mcapOpts[1].textContent = isUS ? '市值：百亿美元 (≥$100亿)' : '市值：百亿以上 (≥100亿)';
        mcapOpts[2].textContent = isUS ? '市值：中大盘 (≥$300亿)' : '市值：中大盘 (≥300亿)';
        mcapOpts[3].textContent = isUS ? '市值：千亿美元 (≥$1000亿)' : '市值：千亿蓝筹 (≥1000亿)';
      }

      document.getElementById('preset-buttons').innerHTML = Object.entries(PRESETS).map(([k, p]) => `<button data-preset="${k}" title="${p.desc}" class="text-xs px-2.5 py-1.5 rounded-lg cursor-pointer font-medium transition ${state.preset === k ? 'seg-active' : 'seg-inactive'}">${p.label.replace('（默认）', '')}</button>`).join('');
      document.getElementById('preset-desc').textContent = PRESETS[state.preset].desc;
      document.querySelectorAll('#preset-buttons button').forEach(b => b.onclick = () => { state.preset = b.dataset.preset; renderAll(); });

      if (isSOE) {
        document.getElementById('soe-rank-buttons').innerHTML = SOE_RANKS.map(r => `<button data-sr="${r.id}" title="${r.note}" class="text-xs px-2.5 py-1.5 rounded-lg cursor-pointer font-medium transition ${state.soeRank === r.id ? 'seg-active' : 'seg-inactive'}">${r.label}</button>`).join('');
        document.querySelectorAll('#soe-rank-buttons button').forEach(b => b.onclick = () => { state.soeRank = b.dataset.sr; state.sortBy = 'default'; renderAll(); });
      }

      if (isHK) {
        document.getElementById('tax-channel-title').textContent = '港股税务';
        const availCh = isHKAll ? HK_CHANNELS.filter(c => c.id !== 'sc') : HK_CHANNELS;
        document.getElementById('hk-channel-buttons').innerHTML = availCh.map(c => `<button data-ch="${c.id}" title="${c.note}" class="text-xs px-2.5 py-1.5 rounded-lg cursor-pointer font-medium transition ${state.hkChannel === c.id ? 'seg-active' : 'seg-inactive'}">${c.label}</button>`).join('');
        document.getElementById('hk-channel-note').textContent = isHKAll
          ? (state.hkChannel === 'pretax' ? '全部港股主板(≥30亿港) · 未扣红利税' : '全部港股主板(≥30亿港) · 非港股通仅支持香港账户')
          : (state.tab === 'hk_soe'
              ? (state.hkChannel === 'sc' ? '仅港股通央企 · ' + chObj().note : '全部港股央企(含非港股通) · ' + chObj().note)
              : chObj().note);
        document.querySelectorAll('#hk-channel-buttons button').forEach(b => b.onclick = () => { state.hkChannel = b.dataset.ch; renderAll(); });
      } else if (isUS) {
        document.getElementById('tax-channel-title').textContent = '美股税务';
        document.getElementById('hk-channel-buttons').innerHTML = US_CHANNELS.map(c => `<button data-ch="${c.id}" title="${c.note}" class="text-xs px-2.5 py-1.5 rounded-lg cursor-pointer font-medium transition ${state.usChannel === c.id ? 'seg-active' : 'seg-inactive'}">${c.label}</button>`).join('');
        document.getElementById('hk-channel-note').textContent = usChObj().note;
        document.querySelectorAll('#hk-channel-buttons button').forEach(b => b.onclick = () => { state.usChannel = b.dataset.ch; renderAll(); });
      }
      updateFilterChrome();
    }

    function updateFilterChrome() {
      const isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe';
      const hasSearch = !!state.search.trim();
      const hasAny = hasSearch || (!isSOE && state.ownership !== 'ALL') || state.mcap > 0 || state.grade !== 'ALL' || state.quadrant !== 'ALL' || state.sector !== 'ALL' || state.cleanOnly || state.nonScOnly || state.sortBy !== 'default';
      document.getElementById('btn-clear-search').classList.toggle('hidden', !hasSearch);
      document.getElementById('btn-reset-filters').classList.toggle('hidden', !hasAny);
    }

    function getRows() {
      const isHK = state.tab.startsWith('hk_'), isHKAll = state.tab.startsWith('hk_all_'), isUS = state.tab.startsWith('us_'), isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe';
      const allowNonSc = isHKAll || (state.tab === 'hk_soe' && state.hkChannel !== 'sc');
      const basePool = isUS
        ? US_POOL
        : (isHK
            ? (isSOE
                ? HK_POOL.filter(s => s.own_type === '央企' && (state.hkChannel !== 'sc' || s.is_sc))
                : (isHKAll ? HK_POOL : HK_POOL.filter(s => s.is_sc)))
            : (isSOE ? A_POOL.filter(s => s.own_type === '央企') : A_POOL));
      let items = basePool.map(s => ({ s, m: calcMetrics(s) }));
      if (isSOE) {
        if (state.soeRank === 'score') items.sort((a, b) => (b.m.score - a.m.score) || (b.m.totalR - a.m.totalR));
        else items.sort((a, b) => (b.m.totalR - a.m.totalR) || (b.m.score - a.m.score));
      } else if (state.tab === 'a_qualified') { items = items.filter(x => x.s.beats_2x_cgb); items.sort((a, b) => (b.m.score - a.m.score) || (b.m.regR - a.m.regR)); }
      else if (state.tab === 'us_score') items.sort((a, b) => (Number(b.s.beats_2x_cgb) - Number(a.s.beats_2x_cgb)) || (b.m.score - a.m.score) || (b.m.totalR - a.m.totalR));
      else if (state.tab === 'a_yield' || state.tab === 'hk_all_yield' || state.tab === 'hk_yield' || state.tab === 'us_yield') items.sort((a, b) => (b.m.totalR - a.m.totalR) || (b.m.score - a.m.score));
      else items.sort((a, b) => (b.m.score - a.m.score) || (b.m.totalR - a.m.totalR));

      if (state.mcap > 0) items = items.filter(x => x.s.mcap_yi >= state.mcap);

      const topN = isSOE ? 20 : 50;
      const fullRanked = items.map((x, i) => ({ ...x, rank: i + 1 }));
      const top50 = fullRanked.slice(0, topN);

      const q = state.search.trim().toLowerCase();
      let out = q ? fullRanked.filter(x =>
        x.s.code.toLowerCase().includes(q) ||
        x.s.name.toLowerCase().includes(q) ||
        x.s.industry.toLowerCase().includes(q) ||
        x.s.own_type.toLowerCase().includes(q) ||
        x.s.controller.toLowerCase().includes(q) ||
        x.s.top_holder.toLowerCase().includes(q) ||
        x.s.profile.toLowerCase().includes(q) ||
        x.s.rev_segs.some(seg => seg.name.toLowerCase().includes(q)) ||
        (isHK && ((q === '非港股通' && !x.s.is_sc) || (q === '港股通' && x.s.is_sc))) ||
        (isUS && q === 'adr' && !x.s.is_sc)
      ) : top50;
      if (!isSOE) {
        if (state.ownership === 'SOE') out = out.filter(x => x.s.own_type === '央企' || x.s.own_type === '地方国企');
        else if (state.ownership !== 'ALL') out = out.filter(x => x.s.own_type === state.ownership);
      }
      if (state.grade !== 'ALL') out = out.filter(x => x.m.grade === state.grade);
      if (state.quadrant !== 'ALL') out = out.filter(x => x.s.quadrant === state.quadrant);
      if (state.sector === 'FIN') out = out.filter(x => x.s.is_financial);
      if (state.sector === 'NON_FIN') out = out.filter(x => !x.s.is_financial);
      if (state.cleanOnly) out = out.filter(x => !x.s.flags.length);
      if (allowNonSc && state.nonScOnly) out = out.filter(x => !x.s.is_sc);

      if (state.sortBy !== 'default') {
        const dir = state.sortAsc ? 1 : -1;
        const val = x => ({ holder: x.s.top_holder_pct ?? -1, score: x.m.score, return: x.m.totalR, payout: x.s.payout ?? x.s.payout_ttm ?? -1, fcf: x.s.fcf_cov ?? -99, debt: x.s.idebt ?? x.s.debt_asset ?? 999, growth: x.s.ttm_np_yoy ?? x.s.q_np_yoy ?? -999, cagr: x.s.dps_cagr ?? -99, roic: (x.s.is_financial ? x.s.roe : x.s.roic) ?? -99 }[state.sortBy] ?? x.rank);
        out = [...out].sort((a, b) => (val(a) - val(b)) * dir);
      }
      return { top50, topN, fullCount: fullRanked.length, isSearching: !!q, filtered: out };
    }

    function renderTable() {
      if (state.tab === 'radar') return;
      updateFilterChrome();
      const isHK = state.tab.startsWith('hk_'), isHKAll = state.tab.startsWith('hk_all_'), isUS = state.tab.startsWith('us_'), isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe';
      const allowNonSc = isHKAll || (state.tab === 'hk_soe' && state.hkChannel !== 'sc');
      const tabObj = TABS.find(t => t.id === state.tab), { top50, topN, fullCount, isSearching, filtered } = getRows();
      const sC = top50.filter(x => x.m.grade === 'S').length, aC = top50.filter(x => x.m.grade === 'A').length;
      const avgY = top50.reduce((a, x) => a + x.m.totalR, 0) / Math.max(1, top50.length);
      const nonScTag = allowNonSc ? ` · 非港股通 <b class="text-[var(--warning)]">${top50.filter(x => !x.s.is_sc).length}</b> 家` : '';
      const mcapTag = state.mcap > 0 ? ` · 市值 ≥${isUS ? '$' : ''}${state.mcap}亿` : '';
      document.getElementById('tab-subtitle').innerHTML = `<span>${tabObj.desc()}${mcapTag}</span><span class="tabular-nums">Top ${top50.length} 统计：S级 <b class="text-[var(--success)]">${sC}</b> · A级 <b class="text-[var(--primary)]">${aC}</b>${nonScTag} · 均回报 <b class="text-[var(--foreground)]">${avgY.toFixed(2)}%</b> · 点击任意行看公司简介与完整体检卡</span>`;
      document.getElementById('row-counter').textContent = isSearching ? `${isSOE ? '央企池' : '深度池'}命中 ${filtered.length} / ${fullCount}` : `显示 ${filtered.length} / ${top50.length} · ${isSOE ? '央企池共' : '池共'} ${fullCount} 家`;

      const retColLabel = isUS ? `TTM 回报 (${usChObj().label})` : (isHK ? `TTM 回报 (${chObj().label})` : 'TTM 股东回报');
      const sth = (k, l, align = 'left') => `<th data-sort="${k}" class="py-2.5 px-2.5 font-semibold cursor-pointer select-none hover:text-[var(--foreground)] whitespace-nowrap ${align === 'right' ? 'text-right' : ''}">${l}${state.sortBy === k ? (state.sortAsc ? ' ▲' : ' ▼') : ''}</th>`;
      document.getElementById('table-head').innerHTML = `<tr>
        <th class="sticky-rank py-2.5 px-2 font-semibold w-[44px] text-center">#</th>
        <th class="sticky-name py-2.5 px-3 font-semibold min-w-[195px]">公司 / 行业</th>
        ${sth('holder', '性质 / 大股东')}
        ${sth('score', '综合评分')}
        ${sth('return', retColLabel, 'right')}
        ${sth('payout', '分红率', 'right')}
        ${sth('fcf', '现金流 / FCF', 'right')}
        ${sth('debt', '负债健康', 'right')}
        ${sth('growth', '毛净利 / 增长', 'right')}
        ${sth('cagr', '10年 + TTM 分红')}
        ${sth('roic', '经营天花板')}
      </tr>`;
      document.querySelectorAll('#table-head th[data-sort]').forEach(th => th.onclick = () => {
        const k = th.dataset.sort;
        if (state.sortBy === k) state.sortAsc = !state.sortAsc; else { state.sortBy = k; state.sortAsc = (k === 'debt'); }
        renderTable();
      });

      const tbody = document.getElementById('table-body');
      if (!filtered.length) { tbody.innerHTML = '<tr><td colspan="11" class="py-12 text-center text-[var(--muted-foreground)]">当前筛选条件下无匹配公司，可点击上方「重置筛选」查看全部标的</td></tr>'; return; }

      tbody.innerHTML = filtered.map(({ s, m, rank }, idx) => {
        const badges = [
          rank > topN ? `<span class="px-1.5 py-0.5 rounded pill-muted">${topN + 1}+</span>` : '',
          isHK && !s.is_sc ? '<span class="px-1.5 py-0.5 rounded own-foreign font-medium" title="非港股通标的，需通过香港本地账户交易">非港股通</span>' : '',
          isUS && !s.is_sc ? '<span class="px-1.5 py-0.5 rounded own-foreign font-medium" title="美国存托凭证 (ADR)">ADR</span>' : '',
          s.is_financial ? '<span class="px-1.5 py-0.5 rounded pill-info">金融</span>' : '',
          isHK ? `<span class="px-1.5 py-0.5 rounded pill-muted" title="${esc(s.tax_label)}（${s.is_sc ? '香港账户' + s.hk_tax + '% / 港股通' + s.sc_tax + '%' : '香港账户' + s.hk_tax + '% · 非港股通'}）">${shortTax(s)}</span>` : '',
          isUS ? `<span class="px-1.5 py-0.5 rounded pill-muted" title="${esc(s.tax_label)}">${shortTax(s)}</span>` : '',
          s.wow_new ? '<span class="px-1.5 py-0.5 rounded pill-good">新进</span>' : '',
          ...s.flags.slice(0, 1).map(f => `<span class="px-1.5 py-0.5 rounded pill-warn" title="${esc(s.flags.map(x => x.label + '：' + x.detail).join('；'))}">⚠ ${esc(f.label)}${s.flags.length > 1 ? '+' + (s.flags.length - 1) : ''}</span>`),
        ].filter(Boolean).join('');

        const segSummary = s.rev_segs.length ? s.rev_segs.slice(0, 3).map(x => `${x.name} ${x.pct.toFixed(1)}%`).join(' · ') : '';
        const nameTip = esc([s.profile ? `简介：${s.profile}` : '', segSummary ? `主营构成：${segSummary}` : ''].filter(Boolean).join('\n'));

        const ownTip = esc(`性质：${s.own_type || '-'}\n实际控制人：${s.controller || '-'}\n第一大实体股东：${s.top_holder || '-'}${s.top_holder_pct !== null ? ' (' + s.top_holder_pct.toFixed(2) + '%)' : ''}${s.holder_date ? '\n截止日期：' + s.holder_date : ''}`);
        const ownHtml = `<div class="flex items-center gap-1.5 tabular-nums">${ownBadge(s.own_type)}<span class="font-semibold text-[var(--foreground)]">${s.top_holder_pct !== null ? s.top_holder_pct.toFixed(1) + '%' : '-'}</span></div>
          <div class="text-[var(--muted-foreground)] truncate max-w-[126px] mt-0.5">${esc(s.top_holder || s.controller || '-')}</div>`;

        const retHtml = isHK
          ? (() => {
              const altTag = !s.is_sc ? '仅港户' : (state.hkChannel === 'sc' ? `港 ${s.sr_primary.toFixed(2)}%` : `通 ${s.sr_sc.toFixed(2)}%`);
              return `<div class="flex items-baseline justify-end gap-1.5 tabular-nums"><span class="text-sm font-bold text-[var(--foreground)]">${m.totalR.toFixed(2)}%</span><span class="text-xs px-1.5 py-0.5 rounded pill-muted">${altTag}</span></div>
                <div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">息 ${m.divY.toFixed(2)}% · 净缩股 <span class="${m.bbY >= 1 ? 'text-[var(--success)] font-medium' : ''}">${m.bbY.toFixed(2)}%</span></div>`;
            })()
          : isUS
            ? (() => {
                const altTag = s.hk_tax === s.sc_tax
                  ? `税前 ${s.sr_pretax.toFixed(2)}%`
                  : (state.usChannel === 'std' ? `协 ${s.sr_primary.toFixed(2)}%` : `30% ${s.sr_sc.toFixed(2)}%`);
                return `<div class="flex items-baseline justify-end gap-1.5 tabular-nums"><span class="text-sm font-bold text-[var(--foreground)]">${m.totalR.toFixed(2)}%</span><span class="text-xs px-1.5 py-0.5 rounded pill-muted">${altTag}</span></div>
                  <div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">息 ${m.divY.toFixed(2)}% · 净缩股 <span class="${m.bbY >= 1 ? 'text-[var(--success)] font-medium' : ''}">${m.bbY.toFixed(2)}%</span></div>`;
              })()
            : `<div class="flex items-baseline justify-end gap-1.5 tabular-nums"><span class="text-sm font-bold text-[var(--foreground)]">${m.totalR.toFixed(2)}%</span>${s.hist_pct !== null ? `<span class="text-xs text-[var(--muted-foreground)]" title="5年不复权历史回报分位">分位${s.hist_pct.toFixed(0)}%</span>` : ''}</div>
                <div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">息 ${s.div_yield.toFixed(2)}% · 注销 <span class="${s.buyback_yield > 0 ? 'text-[var(--success)] font-medium' : ''}">${s.buyback_yield.toFixed(2)}%</span>${s.special_div > 0 ? ' <span class="text-[var(--warning)]" title="含特别分红 ' + s.special_div.toFixed(2) + '%">含特</span>' : ''}</div>`;

        const prCls = s.payout === null ? '' : (s.payout > 100 ? 'text-[var(--warning)]' : (s.payout >= 30 && s.payout <= 85 ? 'text-[var(--success)]' : (s.payout < 30 ? 'text-[var(--primary)]' : '')));
        const prMain = s.payout !== null
          ? `<span class="${prCls}" title="最新完整年报分红率 = 年度每股分红 ÷ 年度EPS${s.payout > 100 ? '（超100%：含特别息或透支当年盈利）' : ''}">${s.payout > 999 ? '>999' : s.payout.toFixed(1)}%</span>`
          : (s.div_yield > 0 ? '<span class="text-[var(--error)]" title="最新年报盈利为负但仍派息">亏损分红</span>' : '<span class="text-[var(--muted-foreground)]">-</span>');
        const prSub = s.payout_ttm !== null
          ? `TTM ${s.payout_ttm > 999 ? '>999' : s.payout_ttm.toFixed(1)}%`
          : (s.pe_ttm !== null && s.pe_ttm < 0 && s.div_yield > 0 ? 'TTM 亏损' : (s.payout !== null ? '年报口径' : '-'));
        const payoutHtml = `<div class="tabular-nums font-semibold">${prMain}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">${prSub}</div>`;

        const cfUnit = isUS ? '$' : '';
        const cfHtml = s.is_financial
          ? `<div class="tabular-nums font-semibold">ROE ${fmtN(s.roe, 1, '%')}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">${s.fm.ct1 ? `核心一级 ${s.fm.ct1.toFixed(1)}%` : `OCF ${cfUnit}${fmtYiShort(s.ocf_b)}亿`}</div>`
          : `<div class="tabular-nums font-semibold ${s.fcf_cov >= 1.2 ? 'text-[var(--success)]' : (s.fcf_cov !== null && s.fcf_cov < 0.8 ? 'text-[var(--error)]' : '')}">覆盖 ${s.fcf_cov !== null ? s.fcf_cov.toFixed(2) + 'x' : '-'}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">OCF ${cfUnit}${fmtYiShort(s.ocf_b)} · FCF ${cfUnit}${fmtYiShort(s.fcf_3y_b ?? s.fcf_b)}亿</div>`;

        const debtHtml = s.is_financial
          ? `<div class="tabular-nums font-medium">${s.fm.npl ? `不良 ${s.fm.npl.toFixed(2)}%` : `总负 ${fmtN(s.debt_asset, 1, '%')}`}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">${s.fm.prov ? `拨备 ${s.fm.prov.toFixed(0)}%` : `PB ${fmtN(s.pb, 2, 'x')}`}</div>`
          : `<div class="tabular-nums font-semibold ${s.idebt !== null && s.idebt <= 15 ? 'text-[var(--success)]' : (s.idebt > 35 ? 'text-[var(--error)]' : '')}">有息 ${fmtN(s.idebt, 1, '%')}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">总负 ${s.debt_asset !== null ? s.debt_asset.toFixed(0) + '%' : '-'} · ${s.net_debt_eq !== null ? (s.net_debt_eq < 0 ? '净现金' : '净债' + s.net_debt_eq.toFixed(0) + '%') : '-'}</div>`;

        const mgLine = s.gm !== null ? `毛 ${s.gm.toFixed(1)}% · 净 ${s.nm !== null ? s.nm.toFixed(1) + '%' : '-'}` : `净利率 ${s.nm !== null ? s.nm.toFixed(1) + '%' : '-'}`;
        const gTip = esc(`毛利率：${s.gm !== null ? s.gm.toFixed(2) + '%' : '金融/未披露'} · 净利率：${s.nm !== null ? s.nm.toFixed(2) + '%' : '-'}\n最新(${s.q_label || '-'})：营收 ${s.q_rev_yoy !== null ? (s.q_rev_yoy > 0 ? '+' : '') + s.q_rev_yoy.toFixed(1) + '%' : '-'} / 净利 ${s.q_np_yoy !== null ? (s.q_np_yoy > 0 ? '+' : '') + s.q_np_yoy.toFixed(1) + '%' : '-'}\n滚动TTM：营收 ${s.ttm_rev_yoy !== null ? (s.ttm_rev_yoy > 0 ? '+' : '') + s.ttm_rev_yoy.toFixed(1) + '%' : '-'} / 净利 ${s.ttm_np_yoy !== null ? (s.ttm_np_yoy > 0 ? '+' : '') + s.ttm_np_yoy.toFixed(1) + '%' : '-'}`);
        const growthHtml = `<div class="tabular-nums font-medium text-[var(--foreground)]">${mgLine}</div><div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">TTM 营${fmtS(s.ttm_rev_yoy, 0)} · 利${fmtS(s.ttm_np_yoy, 0)}</div>`;

        const effV = s.is_financial ? s.roe : (s.roic ?? s.roe), effL = s.is_financial ? 'ROE' : (s.roic !== null ? 'ROIC' : 'ROE');
        const qCls = s.quadrant === '高息排雷预警' ? 'pill-warn' : (s.quadrant === '红利+成长' ? 'pill-good' : (s.quadrant === 'Capex拐点潜伏' ? 'pill-info' : 'pill-muted'));
        const rankBadge = rank <= 3 ? `<span class="inline-flex items-center justify-center w-6 h-6 rounded-full rank-top font-bold">${rank}</span>` : `${rank}`;
        const capStr = isUS ? `$${fmtCap(s.mcap_yi, '亿')}` : fmtCap(s.mcap_yi, isHK ? '亿港' : '亿');

        const retTip = (s.bb_tot_amt > 0 || s.bb_tot_sh > 0 || s.sh_chg_10y !== null)
          ? esc(`10年+最新累计回购：${fmtBbAmt(s.bb_tot_amt, s.market)} · ${isUS ? '净缩股' : (isHK ? '回购股数' : '真注销')} ${fmtShares(s.bb_tot_sh)}${s.sh_chg_10y !== null ? ` · 10年总股本变动 ${s.sh_chg_10y > 0 ? '+' : ''}${s.sh_chg_10y.toFixed(1)}%` : ''}（点击查看10年逐年明细）`)
          : '';
        return `<tr class="row-hover cursor-pointer ${idx % 2 === 1 ? 'row-zebra' : ''}" data-code="${s.code}" data-mkt="${s.market}">
          <td class="sticky-rank py-3 px-2 text-center font-mono font-semibold text-[var(--muted-foreground)]">${rankBadge}</td>
          <td class="sticky-name py-3 px-3" title="${nameTip}">
            <div class="flex items-baseline gap-1.5">
              <span class="font-semibold text-[13px] text-[var(--foreground)] whitespace-nowrap">${esc(s.name)}</span>
              <span class="font-mono text-[var(--muted-foreground)]">${isHK ? s.code + '.HK' : s.code}</span>
            </div>
            <div class="flex flex-wrap items-center gap-1 mt-1 text-[var(--muted-foreground)]">
              <span class="truncate max-w-[82px]" title="${esc(s.industry)}">${esc(s.industry)}</span>
              <span>·</span>
              <span class="tabular-nums">${capStr}</span>
              ${badges}
            </div>
          </td>
          <td class="py-3 px-2.5 whitespace-nowrap" title="${ownTip}">${ownHtml}</td>
          <td class="py-3 px-2.5 whitespace-nowrap">
            <div class="flex items-center gap-1.5"><span class="px-1.5 py-0.5 rounded font-bold grade-${m.grade}">${m.grade}</span><span class="font-bold text-sm tabular-nums">${m.score.toFixed(1)}</span></div>
            <div class="w-16 h-1.5 rounded-full bg-[var(--border)] mt-1.5 overflow-hidden"><div class="h-full rounded-full" style="width:${m.score}%;background:${m.grade === 'S' ? 'var(--success)' : m.grade === 'A' ? 'var(--primary)' : m.grade === 'B' ? 'var(--warning)' : 'var(--error)'}"></div></div>
          </td>
          <td class="py-3 px-2.5 text-right whitespace-nowrap" title="${retTip}">${retHtml}</td>
          <td class="py-3 px-2.5 text-right whitespace-nowrap">${payoutHtml}</td>
          <td class="py-3 px-2.5 text-right whitespace-nowrap">${cfHtml}</td>
          <td class="py-3 px-2.5 text-right whitespace-nowrap">${debtHtml}</td>
          <td class="py-3 px-2.5 text-right whitespace-nowrap" title="${gTip}">${growthHtml}</td>
          <td class="py-3 px-2.5 whitespace-nowrap">
            <div class="flex items-center gap-2">
              ${spark10Y(s.div_10y, s.ttm_dps)}
              <div>
                <div class="tabular-nums font-medium flex items-center gap-1">${s.div_yrs_10}/10年${s.div_cuts === 0 && s.div_yrs >= 4 ? '<span class="px-1 py-0.5 rounded pill-good" title="5年未降派息：近5个财年每股分红(送转股复权后)从未比上年减少超5%">未降</span>' : ''}</div>
                <div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">TTM ${isUS ? '$' : ''}${s.ttm_dps.toFixed(2)} · 5Y ${fmtS(s.dps_cagr, 0)}</div>
              </div>
            </div>
          </td>
          <td class="py-3 px-2.5 whitespace-nowrap" title="${esc(s.ceiling_note)}">
            <div class="flex items-center gap-1.5"><span class="px-1.5 py-0.5 rounded font-medium ${qCls}">${esc(s.quadrant)}</span><span class="tabular-nums text-[var(--muted-foreground)]">${effL} ${fmtN(effV, 1, '%')}</span></div>
            <div class="text-[var(--muted-foreground)] tabular-nums mt-0.5">5Y营收 ${fmtS(s.rev_cagr, 1)} · 价 ${isUS ? '$' : ''}${s.price.toFixed(2)}</div>
          </td>
        </tr>`;
      }).join('');
      tbody.querySelectorAll('tr[data-code]').forEach(tr => tr.onclick = () => openDetail(tr.dataset.mkt, tr.dataset.code));
    }

    function openDetail(mkt, code) {
      const s = (mkt === 'US' ? US_POOL : (mkt === 'HK' ? HK_POOL : A_POOL)).find(x => x.code === code);
      if (!s) return;
      const m = calcMetrics(s), isHK = mkt === 'HK', isUS = mkt === 'US', w = PRESETS[state.preset].weights;
      const mktBadge = isHK
        ? (s.is_sc ? '<span class="px-2 py-0.5 rounded-md text-xs pill-muted font-medium">港股通</span>' : '<span class="px-2 py-0.5 rounded-md text-xs own-foreign font-medium">非港股通</span>')
        : isUS
          ? (s.is_sc ? '<span class="px-2 py-0.5 rounded-md text-xs pill-muted font-medium">美股普通股</span>' : '<span class="px-2 py-0.5 rounded-md text-xs own-foreign font-medium">ADR</span>')
          : '';
      const pxStr = isUS ? `$${s.price.toFixed(2)} USD` : `${s.price.toFixed(2)} ${isHK ? 'HKD' : 'RMB'}`;
      const mcStr = isUS ? `$${fmtCap(s.mcap_yi, '亿')}` : fmtCap(s.mcap_yi, isHK ? '亿港元' : '亿元');
      document.getElementById('detail-header').innerHTML = `
        <div class="flex flex-wrap items-center gap-2"><span class="px-2 py-0.5 rounded-md font-bold text-xs grade-${m.grade}">${m.grade} 级 · ${m.score.toFixed(1)} 分</span>${ownBadge(s.own_type, true)}${mktBadge}<h2 class="text-base sm:text-lg font-bold tracking-tight">${esc(s.name)} <span class="font-mono text-[var(--muted-foreground)] text-sm font-normal">${isHK ? s.code + '.HK' : s.code}</span></h2></div>
        <div class="text-xs text-[var(--muted-foreground)] mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-0.5"><span>${esc(s.industry)}</span><span>·</span><span class="tabular-nums">现价 ${pxStr}</span><span>·</span><span class="tabular-nums">市值 ${mcStr}</span><span>·</span><span>PE ${fmtN(s.pe_ttm, 1, 'x')}</span><span>·</span><span>财报 ${s.report_date || '-'}</span></div>`;
      const askBtn = document.getElementById('detail-ask-ai');
      if (askBtn) askBtn.onclick = () => { if (typeof openAssistant === 'function') openAssistant(s); };

      const kpiChLabel = isUS ? usChObj().label : (isHK ? (state.hkChannel === 'sc' && !s.is_sc ? '香港账户' : chObj().label) : 'TTM 总回报');
      const kpiStrip = `<div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-center">
        <div class="p-2.5 rounded-xl bg-[var(--background)] border border-[var(--border)]"><div class="text-xs text-[var(--muted-foreground)]">${kpiChLabel}</div><div class="text-base font-bold tabular-nums text-[var(--primary)] mt-0.5">${m.totalR.toFixed(2)}%</div></div>
        <div class="p-2.5 rounded-xl bg-[var(--background)] border border-[var(--border)]"><div class="text-xs text-[var(--muted-foreground)]">年报 / TTM 分红率</div><div class="text-base font-bold tabular-nums mt-0.5">${s.payout !== null ? (s.payout > 999 ? '>999' : s.payout.toFixed(1)) + '%' : (s.div_yield > 0 ? '亏损' : '-')} <span class="text-xs font-normal text-[var(--muted-foreground)]">/ ${s.payout_ttm !== null ? (s.payout_ttm > 999 ? '>999' : s.payout_ttm.toFixed(0)) + '%' : '-'}</span></div></div>
        <div class="p-2.5 rounded-xl bg-[var(--background)] border border-[var(--border)]"><div class="text-xs text-[var(--muted-foreground)]">${s.is_financial ? '3年均 ROE' : '平滑 FCF 覆盖'}</div><div class="text-base font-bold tabular-nums mt-0.5">${s.is_financial ? fmtN(s.roe, 1, '%') : fmtN(s.fcf_cov, 2, 'x')}</div></div>
        <div class="p-2.5 rounded-xl bg-[var(--background)] border border-[var(--border)]"><div class="text-xs text-[var(--muted-foreground)]">${s.is_financial ? '不良贷款率' : '有息负债率'}</div><div class="text-base font-bold tabular-nums mt-0.5">${s.is_financial ? (s.fm.npl ? s.fm.npl.toFixed(2) + '%' : fmtN(s.debt_asset, 1, '%')) : fmtN(s.idebt, 1, '%')}</div></div>
      </div>`;

      const segCols = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)'];
      const segSum = s.rev_segs.reduce((a, x) => a + x.pct, 0) || 100;
      const segBlock = s.rev_segs.length
        ? `<div class="space-y-2 pt-2.5 border-t border-[var(--border)]">
            <div class="flex items-center justify-between text-xs"><span class="font-medium text-[var(--foreground)]">主要收入占比</span><span class="text-[var(--muted-foreground)]">${esc(s.rev_segs_period || '最新披露')}</span></div>
            <div class="w-full h-2.5 rounded-full bg-[var(--border)] overflow-hidden flex gap-px">${s.rev_segs.map((seg, i) => `<div style="width:${Math.max(2, seg.pct / Math.max(100, segSum) * 100).toFixed(1)}%;background:${segCols[i % 4]}" title="${esc(seg.name)} ${seg.pct.toFixed(1)}%"></div>`).join('')}</div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">${s.rev_segs.map((seg, i) => `<div class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><span class="flex items-center gap-1.5 min-w-0"><i class="w-2 h-2 rounded-sm shrink-0" style="background:${segCols[i % 4]}"></i><span class="truncate text-[var(--foreground)]" title="${esc(seg.name)}">${esc(seg.name)}</span></span><span class="tabular-nums font-semibold shrink-0">${seg.pct.toFixed(1)}%${seg.gm !== null ? `<span class="font-normal text-[var(--muted-foreground)]"> · 毛${seg.gm.toFixed(0)}%</span>` : ''}</span></div>`).join('')}</div>
          </div>`
        : '';

      const profileBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-1"><span class="font-semibold">公司简介与经营快照</span><span class="text-[var(--muted-foreground)]">财报期 ${s.report_date || '-'}</span></div>
        ${s.profile ? `<div class="leading-relaxed text-[var(--foreground)]">${esc(s.profile)}</div>` : ''}
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-2 text-center">
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">销售毛利率</div><div class="text-sm font-bold tabular-nums mt-0.5">${s.gm !== null ? s.gm.toFixed(1) + '%' : (s.is_financial ? '<span class="text-xs font-normal text-[var(--muted-foreground)]">金融不适用</span>' : '-')}</div></div>
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">销售净利率</div><div class="text-sm font-bold tabular-nums mt-0.5">${s.nm !== null ? s.nm.toFixed(1) + '%' : '-'}</div></div>
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">最新营收 (${esc(s.q_label || '单季')})</div><div class="text-sm font-bold tabular-nums mt-0.5">${fmtS(s.q_rev_yoy, 1)}</div></div>
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">最新净利 (${esc(s.q_label || '单季')})</div><div class="text-sm font-bold tabular-nums mt-0.5">${fmtS(s.q_np_yoy, 1)}</div></div>
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">TTM 营收增长</div><div class="text-sm font-bold tabular-nums mt-0.5">${fmtS(s.ttm_rev_yoy, 1)}</div></div>
          <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">TTM 净利增长</div><div class="text-sm font-bold tabular-nums mt-0.5">${fmtS(s.ttm_np_yoy, 1)}</div></div>
        </div>
        ${segBlock}
      </div>`;

      const govBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-1"><span class="font-semibold">公司性质与大股东持股</span><span class="text-[var(--muted-foreground)]">${s.holder_date ? '截至 ' + s.holder_date : '公开披露口径'} · ${isUS ? '13F机构及大股东申报' : '剔除名义账户/离岸信托'}</span></div>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">企业性质 / 实际控制人</div><div class="mt-1 flex flex-wrap items-center gap-1.5">${ownBadge(s.own_type, true)}<span class="font-medium text-[var(--foreground)]">${esc(s.controller || '-')}</span></div></div>
          <div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)] sm:col-span-2"><div class="text-[var(--muted-foreground)]">第一大股东及持股比例</div><div class="mt-1 flex items-baseline justify-between gap-2"><span class="font-medium text-[var(--foreground)] truncate" title="${esc(s.top_holder || '-')}">${esc(s.top_holder || '-')}</span><span class="text-sm font-bold tabular-nums text-[var(--primary)] shrink-0">${s.top_holder_pct !== null ? s.top_holder_pct.toFixed(2) + '%' : '-'}</span></div></div>
        </div>
      </div>`;

      const scCardHtml = s.is_sc
        ? `<div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">港股通(税${s.sc_tax}%)</div><div class="text-base font-bold tabular-nums mt-0.5">${s.sr_sc.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_sc.toFixed(2)}%+0税${s.buyback_yield.toFixed(2)}%</div></div>`
        : `<div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">港股通通道</div><div class="text-base font-bold text-[var(--muted-foreground)] mt-0.5">非港股通</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">需香港账户交易</div></div>`;
      const hkRetFoot = s.is_sc
        ? `港股通税耗：<b>${(s.sr_primary - s.sr_sc).toFixed(2)} 个百分点</b> · 5年不复权分位：<b>${fmtN(s.hist_pct, 0, '%')}</b>`
        : `交易通道：<b>香港本地账户（非港股通）</b> · 5年不复权分位：<b>${fmtN(s.hist_pct, 0, '%')}</b>`;
      const retBox = isHK
        ? `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2.5">
            <div class="flex flex-wrap justify-between gap-1 text-xs"><span class="font-semibold">港股 TTM ${s.is_sc ? '双通道' : '股东'}回报（${RAW.ttm_window} · ${esc(s.tax_label)}）</span><span class="text-[var(--muted-foreground)]">注册地：${esc(s.extra_note || '-')}</span></div>
            <div class="grid grid-cols-3 gap-2.5 text-center">
              <div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">税前 TTM</div><div class="text-base font-bold tabular-nums mt-0.5">${s.sr_pretax.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_yield.toFixed(2)}%+缩股${s.buyback_yield.toFixed(2)}%</div></div>
              <div class="p-2.5 rounded-lg border border-[var(--primary)] bg-[var(--card)]"><div class="text-xs text-[var(--primary)] font-medium">香港账户(税${s.hk_tax}%)</div><div class="text-base font-bold tabular-nums text-[var(--primary)] mt-0.5">${s.sr_primary.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_hk.toFixed(2)}%+0税${s.buyback_yield.toFixed(2)}%</div></div>
              ${scCardHtml}
            </div>
            <div class="text-xs text-[var(--muted-foreground)]">${hkRetFoot}</div>
            ${s.hk_bb_note ? `<div class="text-xs px-2.5 py-1.5 rounded-lg bg-[var(--card)] border border-[var(--border)] text-[var(--foreground)]">近1年回购核验：${esc(s.hk_bb_note)}</div>` : ''}
          </div>`
        : isUS
          ? `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2.5">
              <div class="flex flex-wrap justify-between gap-1 text-xs"><span class="font-semibold">美股 TTM 股东回报（${RAW.ttm_window} · ${esc(s.tax_label)}）</span><span class="text-[var(--muted-foreground)]">注册地：${esc(s.extra_note || '-')}</span></div>
              <div class="grid grid-cols-3 gap-2.5 text-center">
                <div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">税前 TTM</div><div class="text-base font-bold tabular-nums mt-0.5">${s.sr_pretax.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_yield.toFixed(2)}%+缩股${s.buyback_yield.toFixed(2)}%</div></div>
                <div class="p-2.5 rounded-lg border border-[var(--primary)] bg-[var(--card)]"><div class="text-xs text-[var(--primary)] font-medium">W-8BEN(税${s.hk_tax}%)</div><div class="text-base font-bold tabular-nums text-[var(--primary)] mt-0.5">${s.sr_primary.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_hk.toFixed(2)}%+0税${s.buyback_yield.toFixed(2)}%</div></div>
                <div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">标准/港户(税${s.sc_tax}%)</div><div class="text-base font-bold tabular-nums mt-0.5">${s.sr_sc.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">息${s.div_sc.toFixed(2)}%+0税${s.buyback_yield.toFixed(2)}%</div></div>
              </div>
              <div class="text-xs text-[var(--muted-foreground)]">税率差异：<b>${(s.sr_primary - s.sr_sc).toFixed(2)} 个百分点</b> · 锚定 10Y 美债 <b>${RAW.macro.us_10y_yield.toFixed(2)}%</b>（净缩股回购两通道均 0% 税）</div>
              ${s.hk_bb_note ? `<div class="text-xs px-2.5 py-1.5 rounded-lg bg-[var(--card)] border border-[var(--border)] text-[var(--foreground)]">近1年回购与SBC核验：${esc(s.hk_bb_note)}</div>` : ''}
            </div>`
          : `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2.5">
              <div class="text-xs font-semibold">A股 TTM 股东回报拆解（${RAW.ttm_window} · 2×10Y中债 ${RAW.macro.cn_10y_double.toFixed(2)}% · 5年分位 ${fmtN(s.hist_pct, 0, '%')}）</div>
              <div class="grid grid-cols-3 gap-2.5 text-center">
                <div class="p-2.5 rounded-lg border border-[var(--primary)] bg-[var(--card)]"><div class="text-xs text-[var(--primary)] font-medium">TTM 总回报</div><div class="text-base font-bold tabular-nums text-[var(--primary)] mt-0.5">${s.sr_primary.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">常态化 ${s.sr_regular.toFixed(2)}%</div></div>
                <div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">TTM 股息率</div><div class="text-base font-bold tabular-nums mt-0.5">${s.div_yield.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">近12月每股 ${s.ttm_dps.toFixed(3)} 元</div></div>
                <div class="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">真注销回购</div><div class="text-base font-bold tabular-nums text-[var(--success)] mt-0.5">${s.buyback_yield.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)] mt-0.5">另激励回购 ${s.other_bb.toFixed(2)}%</div></div>
              </div>
              ${s.extra_note ? `<div class="text-xs px-2.5 py-1.5 rounded-lg bg-[var(--card)] border border-[var(--border)] text-[var(--muted-foreground)]">近1年回购明细：${esc(s.extra_note)}</div>` : ''}
            </div>`;

      const dims = [['return_quality', '股东回报与含金量'], ['cashflow', s.is_financial ? '盈利与资本充足(金融)' : '现金流与FCF覆盖'], ['balance_sheet', s.is_financial ? '资产质量与杠杆(金融)' : '资产负债表健康度'], ['dividend_history', isUS ? '分红与回购持续基因' : '历史分红基因(稳定/增长)'], ['growth_ceiling', '未来经营天花板与效率']];
      const divSeries = [...s.div_10y.map(x => ({ label: "'" + String(x.year).slice(-2), fullYear: x.year, dps: x.dps, isTtm: false })), { label: 'TTM', fullYear: 'TTM(近12月)', dps: s.ttm_dps, isTtm: true }];
      const maxD = Math.max(...divSeries.map(x => x.dps), 0.01);
      const divGrid = `<line x1="6" y1="22" x2="544" y2="22" stroke="var(--border)" stroke-dasharray="3 3" stroke-width="1"/><line x1="6" y1="62" x2="544" y2="62" stroke="var(--border)" stroke-dasharray="3 3" stroke-width="1"/><line x1="6" y1="102" x2="544" y2="102" stroke="var(--border)" stroke-width="1"/>`;
      const divSvg = `<svg viewBox="0 0 550 132" class="w-full h-32">${divGrid}${divSeries.map((d, i) => {
        const h = Math.max(2, Math.round((d.dps / maxD) * 80)), x = 8 + i * 49;
        const fill = d.isTtm ? 'var(--chart-2)' : 'var(--chart-1)';
        const lblVal = d.dps > 0 ? (d.dps >= 10 ? d.dps.toFixed(1) : d.dps.toFixed(2)) : '0';
        return `<rect x="${x}" y="${102 - h}" width="32" height="${h}" rx="4" fill="${fill}" opacity="${d.dps > 0 ? 0.92 : 0.2}"><title>${d.fullYear}: ${d.dps}</title></rect><text x="${x + 16}" y="${97 - h}" text-anchor="middle" font-size="12" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--foreground)'}">${lblVal}</text><text x="${x + 16}" y="122" text-anchor="middle" font-size="12" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--muted-foreground)'}">${d.label}</text>`;
      }).join('')}</svg>`;

      const bbCurr = isUS ? '亿美元' : (isHK ? '亿港元' : '亿元');
      const bbShName = isUS ? '复权净缩股' : (isHK ? '回购股数' : '真注销股数');
      const bbShShort = isUS ? '净缩股' : (isHK ? '回购股' : '注销股');
      const bbTitle = isUS ? '过去 10 年及最新 TTM 现金回购金额与净缩股数' : (isHK ? '过去 10 年及最新 TTM 回购金额与股数' : '过去 10 年及最新 TTM 真注销回购金额与股数');
      const shChgStr = s.sh_chg_10y === null ? '<span class="text-[var(--muted-foreground)]">-</span>' : `<span class="${s.sh_chg_10y < -0.5 ? 'text-[var(--success)]' : (s.sh_chg_10y > 5 ? 'text-[var(--warning)]' : 'text-[var(--foreground)]')} tabular-nums">${s.sh_chg_10y > 0 ? '+' : ''}${s.sh_chg_10y.toFixed(1)}%</span>`;
      const hasBb10 = s.bb_tot_amt > 0 || s.bb_tot_sh > 0 || s.ttm_bb_amt > 0 || s.ttm_bb_sh > 0;
      let bbBox = '';
      if (hasBb10) {
        const bbSeries = [...s.bb_10y.map(x => ({ label: "'" + String(x.year).slice(-2), fullYear: x.year, amt: x.amt, shares: x.shares, isTtm: false })), { label: 'TTM', fullYear: 'TTM(近12月)', amt: s.ttm_bb_amt, shares: s.ttm_bb_sh, isTtm: true }];
        const maxBbA = Math.max(...bbSeries.map(x => x.amt), 0.01);
        const maxBbS = Math.max(...bbSeries.map(x => x.shares), 0.01);
        const bbSvg = `<svg viewBox="0 0 550 132" class="w-full h-32">${divGrid}${bbSeries.map((d, i) => {
          const x = 8 + i * 49;
          const hA = d.amt > 0 ? Math.max(3, Math.round((d.amt / maxBbA) * 78)) : 2;
          const hS = d.shares > 0 ? Math.max(3, Math.round((d.shares / maxBbS) * 78)) : 2;
          const fA = d.isTtm ? 'var(--chart-2)' : 'var(--chart-1)';
          const fS = d.isTtm ? 'var(--primary)' : 'var(--chart-4)';
          const topLbl = d.amt > 0 ? (d.amt >= 100 ? d.amt.toFixed(0) : (d.amt >= 10 ? d.amt.toFixed(1) : d.amt.toFixed(2))) : '';
          const tip = `${d.fullYear} · 回购金额 ${fmtBbAmt(d.amt, s.market)} · ${bbShName} ${fmtShares(d.shares)}`;
          return `${d.isTtm ? `<rect x="${x - 4}" y="6" width="42" height="122" rx="5" fill="var(--primary)" opacity="0.06"/>` : ''}<rect x="${x}" y="${102 - hA}" width="15" height="${hA}" rx="3" fill="${fA}" opacity="${d.amt > 0 ? 0.92 : 0.16}"><title>${tip}</title></rect><rect x="${x + 17}" y="${102 - hS}" width="15" height="${hS}" rx="3" fill="${fS}" opacity="${d.shares > 0 ? 0.88 : 0.16}"><title>${tip}</title></rect>${topLbl ? `<text x="${x + 16}" y="${97 - Math.max(hA, hS)}" text-anchor="middle" font-size="11" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--foreground)'}">${topLbl}</text>` : ''}<text x="${x + 16}" y="122" text-anchor="middle" font-size="12" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--muted-foreground)'}">${d.label}</text>`;
        }).join('')}</svg>`;
        const bbTblRows = `<div class="overflow-x-auto pt-1"><table class="w-full text-[11px] tabular-nums border-collapse text-center">
          <thead><tr class="border-b border-[var(--border)] text-[var(--muted-foreground)]"><th class="py-1 pr-1.5 text-left font-medium whitespace-nowrap">年度</th>${bbSeries.map(d => `<th class="py-1 px-1 font-medium ${d.isTtm ? 'text-[var(--success)] font-bold' : ''}">${d.label}</th>`).join('')}</tr></thead>
          <tbody>
            <tr class="border-b border-[var(--border)]"><td class="py-1 pr-1.5 text-left text-[var(--muted-foreground)] whitespace-nowrap">金额(${bbCurr})</td>${bbSeries.map(d => `<td class="py-1 px-1 ${d.amt > 0 ? (d.isTtm ? 'text-[var(--success)] font-semibold' : 'text-[var(--foreground)] font-medium') : 'text-[var(--muted-foreground)] opacity-50'}">${d.amt > 0 ? fmtBbAmt(d.amt, s.market, true) : '-'}</td>`).join('')}</tr>
            <tr><td class="py-1 pr-1.5 text-left text-[var(--muted-foreground)] whitespace-nowrap">${bbShShort}</td>${bbSeries.map(d => `<td class="py-1 px-1 ${d.shares > 0 ? (d.isTtm ? 'text-[var(--primary)] font-semibold' : 'text-[var(--foreground)]') : 'text-[var(--muted-foreground)] opacity-50'}">${d.shares > 0 ? fmtShares(d.shares, true) : '-'}</td>`).join('')}</tr>
          </tbody>
        </table></div>`;
        bbBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2.5">
          <div class="flex flex-wrap justify-between items-center gap-1 text-xs">
            <span class="font-semibold">${bbTitle}（${bbCurr} / 万股）</span>
            <span class="text-[var(--muted-foreground)]"><i class="inline-block w-2 h-2 rounded-sm mr-1" style="background:var(--chart-1)"></i>回购金额 <i class="inline-block w-2 h-2 rounded-sm mx-1" style="background:var(--chart-4)"></i>${bbShShort}</span>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs text-center">
            <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">10年+最新回购额</div><div class="text-sm font-bold tabular-nums text-[var(--foreground)] mt-0.5">${fmtBbAmt(s.bb_tot_amt, s.market)}</div><div class="text-[11px] text-[var(--muted-foreground)] tabular-nums mt-0.5">TTM ${fmtBbAmt(s.ttm_bb_amt, s.market)}</div></div>
            <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">10年+最新${bbShName}</div><div class="text-sm font-bold tabular-nums text-[var(--primary)] mt-0.5">${fmtShares(s.bb_tot_sh)}</div><div class="text-[11px] text-[var(--muted-foreground)] tabular-nums mt-0.5">占缩股前股本 ${s.cancel_pct_10y.toFixed(1)}%</div></div>
            <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">10年总股本变动</div><div class="text-sm font-bold mt-0.5">${shChgStr}</div><div class="text-[11px] text-[var(--muted-foreground)] mt-0.5">${s.sh_chg_10y !== null && s.sh_chg_10y < 0 ? '净缩股增厚EPS' : '拆股/送转复权口径'}</div></div>
            <div class="p-2 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">10年回购频率</div><div class="text-sm font-bold tabular-nums text-[var(--foreground)] mt-0.5">${s.bb_yrs_10}/10年${s.ttm_bb_amt > 0 ? ' + TTM' : ''}</div><div class="text-[11px] text-[var(--muted-foreground)] tabular-nums mt-0.5">TTM缩股 ${fmtShares(s.ttm_bb_sh, true)}</div></div>
          </div>
          ${bbSvg}
          ${bbTblRows}
          <div class="text-[11px] text-[var(--muted-foreground)] pt-1 border-t border-[var(--border)] leading-relaxed">口径：${esc(s.bb_basis || '近10年完整财年 + TTM')}${s.bb_other_amt > 0 ? ` · 另剔除非注销用途（股权激励/员工持股等）回购 <b class="text-[var(--foreground)]">${s.bb_other_amt.toFixed(1)} 亿元</b>` : ''}</div>
        </div>`;
      } else {
        bbBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="text-[var(--muted-foreground)]"><b class="text-[var(--foreground)]">过去 10 年回购注销：</b>无实质注销回购记录${s.bb_other_amt > 0 ? `（另含非注销股权激励/员工持股回购 ${s.bb_other_amt.toFixed(1)} 亿元，已剔除）` : ''}</span>
          <span class="text-[var(--muted-foreground)] tabular-nums">10年总股本复权变动：<b>${shChgStr}</b></span>
        </div>`;
      }

      const cfCurrNote = isUS ? '亿美元' : (isHK ? '亿元·RMB' : '亿元');
      const cfU = isUS ? '亿美元' : '亿';
      let cfBox = '';
      if (!s.is_financial && (s.fcf_hist.length || s.ocf_b !== null)) {
        const cfSeries = [...s.fcf_hist.map(h => ({ ...h, isTtm: false }))];
        if (s.ocf_b !== null) cfSeries.push({ year: 'TTM(最新)', ocf: s.ocf_b, fcf: s.fcf_b ?? 0, capex: s.capex_b ?? 0, isTtm: true });
        const maxV = Math.max(...cfSeries.flatMap(h => [Math.abs(h.ocf), Math.abs(h.fcf), Math.abs(h.capex)]), 1);
        const step = Math.floor(340 / Math.max(1, cfSeries.length));
        const cfGrid = `<line x1="8" y1="18" x2="352" y2="18" stroke="var(--border)" stroke-dasharray="3 3"/><line x1="8" y1="53" x2="352" y2="53" stroke="var(--border)" stroke-dasharray="3 3"/><line x1="8" y1="88" x2="352" y2="88" stroke="var(--border)"/>`;
        cfBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2">
          <div class="flex flex-wrap justify-between gap-1 text-xs"><span class="font-semibold">近年及最新 TTM 现金流（截至 ${s.report_date || '最新'}，${cfCurrNote}）</span><span class="text-[var(--muted-foreground)]"><i class="inline-block w-2 h-2 rounded-sm mr-1" style="background:var(--chart-1)"></i>OCF <i class="inline-block w-2 h-2 rounded-sm mx-1" style="background:var(--chart-2)"></i>FCF <i class="inline-block w-2 h-2 rounded-sm mx-1" style="background:var(--chart-3)"></i>Capex</span></div>
          <svg viewBox="0 0 360 116" class="w-full h-28">${cfGrid}${cfSeries.map((h, i) => {
            const bx = 12 + i * step, h1 = Math.max(2, Math.round(Math.max(0, h.ocf) / maxV * 70)), h2 = Math.max(2, Math.round(Math.max(0, h.fcf) / maxV * 70)), h3 = Math.max(2, Math.round(Math.max(0, h.capex) / maxV * 70));
            return `${h.isTtm ? `<rect x="${bx - 3}" y="6" width="52" height="106" rx="4" fill="var(--primary)" opacity="0.07"/>` : ''}<rect x="${bx}" y="${88 - h1}" width="13" height="${h1}" rx="2" fill="var(--chart-1)"><title>${h.year} OCF: ${h.ocf}${cfU}</title></rect><rect x="${bx + 15}" y="${88 - h2}" width="13" height="${h2}" rx="2" fill="${h.fcf < 0 ? 'var(--error)' : 'var(--chart-2)'}"><title>${h.year} FCF: ${h.fcf}${cfU}</title></rect><rect x="${bx + 30}" y="${88 - h3}" width="13" height="${h3}" rx="2" fill="var(--chart-3)"><title>${h.year} Capex: ${h.capex}${cfU}</title></rect><text x="${bx + 21}" y="106" text-anchor="middle" font-size="12" font-weight="${h.isTtm ? '700' : '400'}" fill="${h.isTtm ? 'var(--primary)' : 'var(--muted-foreground)'}">${h.year}</text>`;
          }).join('')}</svg>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-[var(--border)] text-xs text-center tabular-nums"><div>平滑FCF覆盖：<b>${fmtN(s.fcf_cov, 2, 'x')}</b></div><div>TTM / 3Y均FCF：<b>${fmtN(s.fcf_b, 1, '')} / ${fmtN(s.fcf_3y_b, 1, cfU)}</b></div><div>3年净现比：<b>${fmtN(s.ocf_np, 2, 'x')}</b></div><div>现金/短债：<b>${s.cash_sd !== null ? (s.cash_sd >= 9 ? '>9x' : s.cash_sd.toFixed(2) + 'x') : '-'}</b></div></div>
        </div>`;
      } else {
        cfBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5"><div class="text-xs font-semibold mb-2.5">金融分轨指标（截至 ${s.report_date || '最新'}）</div><div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs text-center"><div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">3Y ROE</div><b class="text-sm tabular-nums">${fmtN(s.roe, 1, '%')}</b></div><div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">核心一级资本</div><b class="text-sm tabular-nums">${fmtN(s.fm.ct1, 2, '%')}</b></div><div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">不良贷款率</div><b class="text-sm tabular-nums">${fmtN(s.fm.npl, 2, '%')}</b></div><div class="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">拨备覆盖率</div><b class="text-sm tabular-nums">${fmtN(s.fm.prov, 0, '%')}</b></div></div></div>`;
      }

      const flBox = s.flags.length
        ? `<div class="bg-[var(--background)] border rounded-xl p-3.5 space-y-1 text-xs" style="border-color:color-mix(in srgb,var(--error) 42%,transparent)"><div class="font-semibold text-[var(--error)]">风控红灯扣分（共 -${s.penalty} 分）</div>${s.flags.map(f => `<div>• <b>${esc(f.label)} (-${f.penalty}分)</b>：${esc(f.detail)}</div>`).join('')}</div>`
        : `<div class="bg-[var(--background)] border rounded-xl px-3.5 py-2.5 text-xs text-[var(--success)] font-medium" style="border-color:color-mix(in srgb,var(--success) 42%,transparent)">✓ 未触发任何风控红灯扣分项</div>`;

      const divCurr = isUS ? 'USD' : (isHK ? 'HKD' : 'RMB');
      document.getElementById('detail-content').innerHTML = `${kpiStrip}${profileBox}${govBox}${retBox}${flBox}
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2.5">
          <div class="flex justify-between items-center text-xs"><span class="font-semibold">五维评分拆解（${PRESETS[state.preset].label}）</span><span class="px-2 py-0.5 rounded-md pill-info font-medium">${esc(s.quadrant)}</span></div>
          ${dims.map(([k, l]) => `<div class="space-y-1"><div class="flex justify-between text-xs"><span>${l} <span class="text-[var(--muted-foreground)]">(${w[k]}%)</span></span><span class="font-mono font-semibold">${m.subs[k].toFixed(1)}</span></div><div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden"><div class="h-full rounded-full" style="width:${m.subs[k]}%;background:${m.subs[k] >= 80 ? 'var(--success)' : m.subs[k] >= 60 ? 'var(--primary)' : 'var(--warning)'}"></div></div></div>`).join('')}
        </div>
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-1.5">
          <div class="flex flex-wrap justify-between gap-1 text-xs"><span class="font-semibold">过去 10 年及最新 TTM 每股分红（${divCurr}）</span><span class="text-[var(--muted-foreground)]">10年派息 ${s.div_yrs_10}/10年 · ${s.div_cuts === 0 && s.div_yrs >= 4 ? '5年未降派息' : '5年降派息' + s.div_cuts + '次'} · 5Y/10Y CAGR ${fmtS(s.dps_cagr)} / ${fmtS(s.dps_cagr_10)}</span></div>
          <div class="text-xs text-[var(--muted-foreground)] tabular-nums">年报分红率：<b class="text-[var(--foreground)]">${s.payout !== null ? (s.payout > 999 ? '>999' : s.payout.toFixed(1)) + '%' : (s.div_yield > 0 ? '亏损分红' : '-')}</b> · TTM分红率：<b class="text-[var(--foreground)]">${s.payout_ttm !== null ? (s.payout_ttm > 999 ? '>999' : s.payout_ttm.toFixed(1)) + '%' : (s.pe_ttm !== null && s.pe_ttm < 0 && s.div_yield > 0 ? 'TTM亏损' : '-')}</b></div>
          ${divSvg}
        </div>
        ${bbBox}
        ${cfBox}
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-xl p-3.5 space-y-2 text-xs"><div class="font-semibold">未来经营天花板评估</div><div class="leading-relaxed">${esc(s.ceiling_note)}</div><div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-[var(--border)] text-[var(--muted-foreground)]"><div>5Y营收 ${fmtS(s.rev_cagr)}</div><div>5Y净利 ${fmtS(s.np_cagr)}</div><div>累计营收 ${fmtS(s.rev_yoy)}</div><div>累计净利 ${fmtS(s.np_yoy)}</div></div></div>`;

      const md = document.getElementById('detail-modal'); md.classList.remove('hidden'); md.classList.add('flex');
    }

    function renderRadar() {
      const diff = RAW.weekly_diff || {}, quads = ['稳健现金牛', '红利+成长', 'Capex拐点潜伏', '强周期/择时型', '高息排雷预警'];
      const owns = [['央企', 'var(--primary)'], ['地方国企', 'var(--chart-4)'], ['民企', 'var(--success)'], ['外资', 'var(--warning)'], ['公众/无实控', 'var(--muted-foreground)']];
      const a50 = A_POOL.filter(s => s.beats_2x_cgb).sort((a, b) => calcMetrics(b).score - calcMetrics(a).score).slice(0, 50);
      const hkAll50 = [...HK_POOL].sort((a, b) => calcMetrics(b, 'hk').score - calcMetrics(a, 'hk').score).slice(0, 50);
      const hkSc50 = HK_POOL.filter(s => s.is_sc).sort((a, b) => calcMetrics(b, 'hk').score - calcMetrics(a, 'hk').score).slice(0, 50);
      const us50 = [...US_POOL].sort((a, b) => (Number(b.beats_2x_cgb) - Number(a.beats_2x_cgb)) || (calcMetrics(b, 'cn').score - calcMetrics(a, 'cn').score)).slice(0, 50);
      const qCard = (t, arr) => `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-5 space-y-3"><div class="text-sm font-semibold">${t}（四象限分布）</div>${quads.map(q => {
        const cnt = arr.filter(x => x.quadrant === q).length, pct = Math.round(cnt / Math.max(1, arr.length) * 100);
        return `<div class="space-y-1 text-xs"><div class="flex justify-between"><span>${q}</span><span class="font-mono font-medium">${cnt} 家 (${pct}%)</span></div><div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden"><div class="h-full rounded-full" style="width:${pct}%;background:${q === '高息排雷预警' ? 'var(--error)' : q === '红利+成长' ? 'var(--success)' : q === 'Capex拐点潜伏' ? 'var(--primary)' : 'var(--chart-4)'}"></div></div></div>`;
      }).join('')}</div>`;
      const oCard = (t, arr) => `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-5 space-y-3"><div class="text-sm font-semibold">${t}（企业性质分布）</div>${owns.map(([o, col]) => {
        const cnt = arr.filter(x => x.own_type === o).length, pct = Math.round(cnt / Math.max(1, arr.length) * 100);
        return `<div class="space-y-1 text-xs"><div class="flex justify-between"><span>${o}</span><span class="font-mono font-medium">${cnt} 家 (${pct}%)</span></div><div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden"><div class="h-full rounded-full" style="width:${pct}%;background:${col}"></div></div></div>`;
      }).join('')}</div>`;
      const dCard = (t, obj) => !diff.has_previous
        ? `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-5 text-xs text-[var(--muted-foreground)]"><div class="text-sm font-semibold text-[var(--foreground)] mb-1.5">${t}</div>${diff.note || '首次快照已存档，下周末更新后自动呈现周度进出榜与分子/分母归因。'}</div>`
        : `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-5 space-y-3 text-xs"><div class="text-sm font-semibold">${t}（对比 ${diff.previous_date}）</div><div class="grid md:grid-cols-2 gap-4"><div><div class="font-semibold text-[var(--success)] mb-1.5">新进榜 (${obj.entered.length})</div>${obj.entered.map(x => `<div class="py-1.5 border-b border-[var(--border)]"><b>${x.name} (${x.code})</b> · ${x.score}分 · ${x.yield.toFixed(2)}%<div class="text-[var(--muted-foreground)] mt-0.5">${x.reason}</div></div>`).join('') || '无'}</div><div><div class="font-semibold text-[var(--error)] mb-1.5">调出榜 (${obj.dropped.length})</div>${obj.dropped.map(x => `<div class="py-1.5 border-b border-[var(--border)]"><b>${x.name} (${x.code})</b> · 原${x.prev_score}分<div class="text-[var(--muted-foreground)] mt-0.5">${x.reason}</div></div>`).join('') || '无'}</div></div></div>`;

      document.getElementById('radar-panel').innerHTML = `
        <div class="grid md:grid-cols-2 gap-4">${dCard('A股严选 Top 50 周度变动', diff.a_qualified || { entered: [], dropped: [] })}${dCard('全部港股 Top 50 周度变动', diff.hk_all_score || diff.hk_score_hk || { entered: [], dropped: [] })}${dCard('港股通 Top 50 周度变动', diff.hk_score_hk || { entered: [], dropped: [] })}${dCard('美股 Top 50 周度变动', diff.us_score_cn || { entered: [], dropped: [] })}${dCard('A股央企回报 Top 20 周度变动', diff.a_soe || { entered: [], dropped: [] })}${dCard('港股央企回报 Top 20 周度变动', diff.hk_soe_hk || { entered: [], dropped: [] })}</div>
        <div class="grid md:grid-cols-2 gap-4">${oCard('A股达标严选 Top 50', a50)}${oCard('全部港股综合打分 Top 50', hkAll50)}${oCard('港股通综合打分 Top 50', hkSc50)}${oCard('美股综合打分 Top 50', us50)}</div>
        <div class="grid md:grid-cols-2 gap-4">${qCard('A股达标严选 Top 50', a50)}${qCard('全部港股综合打分 Top 50', hkAll50)}${qCard('港股通综合打分 Top 50', hkSc50)}${qCard('美股综合打分 Top 50', us50)}</div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-5 space-y-3 text-xs">
          <div class="text-sm font-semibold">核心方法论与口径说明</div>
          <div class="grid md:grid-cols-2 lg:grid-cols-4 gap-4 text-[var(--muted-foreground)] leading-relaxed">
            <div class="p-3.5 rounded-xl bg-[var(--background)] border border-[var(--border)] space-y-1.5"><div class="font-semibold text-[var(--primary)]">1. A股回报与分红率</div><div>总回报 = TTM 股息率 + TTM 真注销回购率（自动剔除股权激励/员工持股回购）。5 年历史回报分位采用<b>不复权价格</b>对比历史派息。分红率同步呈现<b>最新年报分红率</b>与 <b>TTM 分红率</b>。</div></div>
            <div class="p-3.5 rounded-xl bg-[var(--background)] border border-[var(--border)] space-y-1.5"><div class="font-semibold text-[var(--primary)]">2. 全部港股与港股通双池·双税率</div><div><b>全部港股</b>覆盖主板全市场 (≥30亿港元，含二次上市及 -SS 商业信托，不含 REITs)，按<b>香港账户</b>核算（H股/红筹 10%，本地/境外 0%）；<b>港股通</b>单独对照 20%/28% 税率。净回购按联交所真实净缩股率核算（0%税）。</div></div>
            <div class="p-3.5 rounded-xl bg-[var(--background)] border border-[var(--border)] space-y-1.5"><div class="font-semibold text-[var(--primary)]">3. 美股锚定10Y美债·扣SBC净缩股</div><div>覆盖 NYSE/NASDAQ/AMEX 活跃美股 (≥$50亿)，支持 <b>W-8BEN 10%</b>（中国税务居民协定）与 <b>标准/港户 30%</b> 双税率对照；回购按现金回购与<b>拆股复权后真实总股本缩减率</b>取保守值，自动剔除 SBC 股权激励稀释与 mREIT 债券回购噪声。</div></div>
            <div class="p-3.5 rounded-xl bg-[var(--background)] border border-[var(--border)] space-y-1.5"><div class="font-semibold text-[var(--primary)]">4. 10年分红与回购注销轨迹</div><div>个股详情同步展示过去 <b>10 年（2016–2025）+ 最新 TTM</b> 拆股复权每股分红与<b>回购金额/注销(净缩)股数</b>及 10 年总股本复权变动；A股仅计入注销减资回购，港美同步对照总股本净变动剔除 SBC 稀释。</div></div>
          </div>
        </div>`;
    }

    function exportCSV() {
      if (state.tab === 'radar') return;
      const isHK = state.tab.startsWith('hk_'), isUS = state.tab.startsWith('us_'), isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe', { filtered } = getRows();
      const hdr = isHK
        ? ['排名','代码','名称','是否港股通','行业','市值(亿港元)','企业性质','实际控制人','第一大股东','大股东持股%','税务类型','评级','总分','当前回报%','香港账户%','港股通%','税前股息%','净回购%','年报分红率%','TTM分红率%','平滑FCF覆盖','有息负债%','总负债%','毛利率%','净利率%','最新报告期','单季营收增长%','单季净利增长%','TTM营收增长%','TTM净利增长%','主要收入占比','公司简介','10年派息年数','5Y分红CAGR%','10Y分红CAGR%','10年+最新回购额(亿港元)','10年+最新回购股数(万股)','10年总股本变动%','10年回购年数','象限','红灯']
        : isUS
          ? ['排名','代码','名称','是否ADR','行业','市值(亿美元)','企业性质','实际控制人','第一大股东','大股东持股%','税务类型','评级','总分','当前回报%','W-8BEN 10%回报%','标准30%回报%','税前股息%','净缩股回购%','年报分红率%','TTM分红率%','平滑FCF覆盖','OCF(亿美元)','3年均FCF(亿美元)','有息负债%','总负债%','毛利率%','净利率%','最新报告期','单季营收增长%','单季净利增长%','TTM营收增长%','TTM净利增长%','主要收入占比','公司简介','10年派息年数','5Y分红CAGR%','10Y分红CAGR%','10年+最新回购额(亿美元)','10年+最新净缩股(万股)','10年总股本变动%','10年回购年数','象限','红灯']
          : ['排名','代码','名称','行业','市值(亿)','企业性质','实际控制人','第一大股东','大股东持股%','评级','总分','TTM回报%','股息%','真注销回购%','年报分红率%','TTM分红率%','平滑FCF覆盖','OCF(亿)','3年均FCF(亿)','有息负债%','总负债%','毛利率%','净利率%','最新报告期','单季营收增长%','单季净利增长%','TTM营收增长%','TTM净利增长%','主要收入占比','公司简介','10年派息年数','5Y分红CAGR%','10Y分红CAGR%','10年+最新注销回购额(亿)','10年+最新注销股数(万股)','10年总股本变动%','10年回购年数','ROIC/ROE%','象限','红灯'];
      const rows = filtered.map(({ s, m, rank }) => {
        const fl = s.flags.map(f => f.label).join(';');
        const segStr = s.rev_segs.map(x => `${x.name} ${x.pct.toFixed(1)}%`).join(' / ');
        return isHK
          ? [rank, s.code + '.HK', s.name, s.is_sc ? '是' : '否', s.industry, s.mcap_yi, s.own_type, s.controller, s.top_holder, s.top_holder_pct ?? '', s.tax_label, m.grade, m.score, m.totalR, s.sr_primary, s.is_sc ? s.sr_sc : '', s.div_yield, s.buyback_yield, s.payout ?? '', s.payout_ttm ?? '', s.fcf_cov ?? '', s.idebt ?? '', s.debt_asset ?? '', s.gm ?? '', s.nm ?? '', s.q_label, s.q_rev_yoy ?? '', s.q_np_yoy ?? '', s.ttm_rev_yoy ?? '', s.ttm_np_yoy ?? '', segStr, s.profile, s.div_yrs_10, s.dps_cagr ?? '', s.dps_cagr_10 ?? '', s.bb_tot_amt, s.bb_tot_sh, s.sh_chg_10y ?? '', s.bb_yrs_10, s.quadrant, fl]
          : isUS
            ? [rank, s.code, s.name, s.is_sc ? '否' : '是', s.industry, s.mcap_yi, s.own_type, s.controller, s.top_holder, s.top_holder_pct ?? '', s.tax_label, m.grade, m.score, m.totalR, s.sr_primary, s.sr_sc, s.div_yield, s.buyback_yield, s.payout ?? '', s.payout_ttm ?? '', s.fcf_cov ?? '', s.ocf_b ?? '', s.fcf_3y_b ?? s.fcf_b ?? '', s.idebt ?? '', s.debt_asset ?? '', s.gm ?? '', s.nm ?? '', s.q_label, s.q_rev_yoy ?? '', s.q_np_yoy ?? '', s.ttm_rev_yoy ?? '', s.ttm_np_yoy ?? '', segStr, s.profile, s.div_yrs_10, s.dps_cagr ?? '', s.dps_cagr_10 ?? '', s.bb_tot_amt, s.bb_tot_sh, s.sh_chg_10y ?? '', s.bb_yrs_10, s.quadrant, fl]
            : [rank, s.code, s.name, s.industry, s.mcap_yi, s.own_type, s.controller, s.top_holder, s.top_holder_pct ?? '', m.grade, m.score, m.totalR, s.div_yield, s.buyback_yield, s.payout ?? '', s.payout_ttm ?? '', s.fcf_cov ?? '', s.ocf_b ?? '', s.fcf_3y_b ?? s.fcf_b ?? '', s.idebt ?? '', s.debt_asset ?? '', s.gm ?? '', s.nm ?? '', s.q_label, s.q_rev_yoy ?? '', s.q_np_yoy ?? '', s.ttm_rev_yoy ?? '', s.ttm_np_yoy ?? '', segStr, s.profile, s.div_yrs_10, s.dps_cagr ?? '', s.dps_cagr_10 ?? '', s.bb_tot_amt, s.bb_tot_sh, s.sh_chg_10y ?? '', s.bb_yrs_10, s.roic ?? s.roe ?? '', s.quadrant, fl];
      });
      const csv = '\uFEFF' + [hdr, ...rows].map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n');
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' })); a.download = `shareholder_return_${state.tab}${isSOE ? '_' + state.soeRank : ''}_${RAW.run_date}.csv`; a.click();
    }

    function resetFilters() {
      state.search = ''; state.ownership = 'ALL'; state.mcap = 0; state.grade = 'ALL'; state.quadrant = 'ALL'; state.sector = 'ALL'; state.cleanOnly = false; state.nonScOnly = false; state.sortBy = 'default'; state.sortAsc = false;
      document.getElementById('search-input').value = '';
      document.getElementById('filter-ownership').value = 'ALL';
      document.getElementById('filter-mcap').value = '0';
      document.getElementById('filter-grade').value = 'ALL';
      document.getElementById('filter-quadrant').value = 'ALL';
      document.getElementById('filter-sector').value = 'ALL';
      document.getElementById('filter-clean').checked = false;
      document.getElementById('filter-non-sc').checked = false;
      renderTable();
    }

    function renderAll() { renderTabs(); renderControls(); renderTable(); if (state.tab === 'radar') renderRadar(); if (typeof updateAiChrome === 'function') updateAiChrome(); }
    document.getElementById('search-input').oninput = e => { state.search = e.target.value; renderTable(); };
    document.getElementById('btn-clear-search').onclick = () => { state.search = ''; document.getElementById('search-input').value = ''; renderTable(); };
    document.getElementById('filter-ownership').onchange = e => { state.ownership = e.target.value; renderTable(); };
    document.getElementById('filter-mcap').onchange = e => { state.mcap = Number(e.target.value) || 0; renderTable(); };
    document.getElementById('filter-grade').onchange = e => { state.grade = e.target.value; renderTable(); };
    document.getElementById('filter-quadrant').onchange = e => { state.quadrant = e.target.value; renderTable(); };
    document.getElementById('filter-sector').onchange = e => { state.sector = e.target.value; renderTable(); };
    document.getElementById('filter-clean').onchange = e => { state.cleanOnly = e.target.checked; renderTable(); };
    document.getElementById('filter-non-sc').onchange = e => { state.nonScOnly = e.target.checked; renderTable(); };
    document.getElementById('btn-reset-filters').onclick = resetFilters;
    document.getElementById('btn-export').onclick = exportCSV;
    const closeM = () => { const m = document.getElementById('detail-modal'); m.classList.add('hidden'); m.classList.remove('flex'); };
    document.getElementById('detail-close').onclick = closeM;
    document.getElementById('detail-backdrop').onclick = closeM;
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        if (typeof aiState !== 'undefined' && aiState.open) { closeAssistant(); return; }
        closeM();
      }
    });
    renderMacro(); renderAll();
    /*__ASSISTANT_SCRIPT__*/
  </script>
</body>
</html>
"""


STANDALONE_THEME_STYLE = """
  <style>
    :root {
      --background: #f8fafc;
      --card: #ffffff;
      --border: #e2e8f0;
      --foreground: #0f172a;
      --muted-foreground: #64748b;
      --placeholder: #94a3b8;
      --primary: #2563eb;
      --primary-foreground: #ffffff;
      --success: #16a34a;
      --warning: #d97706;
      --error: #dc2626;
      --chart-1: #2563eb;
      --chart-2: #10b981;
      --chart-3: #f59e0b;
      --chart-4: #6366f1;
    }
    @media (prefers-color-scheme: dark) {
      :root:not([data-theme="light"]) {
        --background: #0b1120;
        --card: #111827;
        --border: #1f2937;
        --foreground: #f1f5f9;
        --muted-foreground: #94a3b8;
        --placeholder: #64748b;
        --primary: #3b82f6;
        --primary-foreground: #ffffff;
        --success: #22c55e;
        --warning: #f59e0b;
        --error: #f87171;
        --chart-1: #60a5fa;
        --chart-2: #34d399;
        --chart-3: #fbbf24;
        --chart-4: #818cf8;
      }
    }
    :root[data-theme="dark"] {
      --background: #0b1120;
      --card: #111827;
      --border: #1f2937;
      --foreground: #f1f5f9;
      --muted-foreground: #94a3b8;
      --placeholder: #64748b;
      --primary: #3b82f6;
      --primary-foreground: #ffffff;
      --success: #22c55e;
      --warning: #f59e0b;
      --error: #f87171;
      --chart-1: #60a5fa;
      --chart-2: #34d399;
      --chart-3: #fbbf24;
      --chart-4: #818cf8;
    }
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; }
  </style>
  <script>
    (function(){
      var t = localStorage.getItem('sr-theme');
      if (t) document.documentElement.setAttribute('data-theme', t);
    })();
  </script>
"""

IFRAME_HEADER_ACTIONS = """<div class="flex flex-wrap items-center gap-2 self-start md:self-auto shrink-0">
          <button id="btn-ai-open" class="ctl-h text-xs px-3 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-95 font-semibold cursor-pointer inline-flex items-center gap-1" title="打开 Gemini AI 研究助手，随时询问数据来源与公司分析">
            <span>✨</span><span>AI 研究助手</span>
          </button>
          <button id="btn-export" class="ctl-h text-xs px-3 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] font-medium cursor-pointer">
            导出 Top 50 CSV
          </button>
        </div>"""

STANDALONE_HEADER_ACTIONS = """<div class="flex flex-wrap items-center gap-2 self-start md:self-auto shrink-0">
          <button id="btn-ai-open" class="ctl-h text-xs px-3 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-95 font-semibold cursor-pointer inline-flex items-center gap-1" title="打开 Gemini AI 研究助手，随时询问数据来源与公司分析">
            <span>✨</span><span>AI 研究助手</span>
          </button>
          <button id="btn-theme" onclick="(function(){var r=document.documentElement;var cur=r.getAttribute('data-theme')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');var nxt=cur==='dark'?'light':'dark';r.setAttribute('data-theme',nxt);localStorage.setItem('sr-theme',nxt);})()" class="ctl-h text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer" title="切换浅色/深色模式">🌗 主题</button>
          <button id="btn-export" class="ctl-h text-xs px-3 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] font-medium cursor-pointer">
            导出 Top 50 CSV
          </button>
        </div>"""


def render_dashboard_html(dataset: dict[str, Any], standalone: bool = False) -> str:
    compact = build_compact_payload(dataset)
    payload_json = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    presets_json = json.dumps(config.WEIGHT_PRESETS, ensure_ascii=False, separators=(",", ":"))
    html = (
        HTML_TEMPLATE
        .replace("__PAYLOAD_JSON__", payload_json)
        .replace("__PRESETS_JSON__", presets_json)
        .replace("<!--__HEADER_ACTIONS__-->", STANDALONE_HEADER_ACTIONS if standalone else IFRAME_HEADER_ACTIONS)
        .replace("/*__ASSISTANT_STYLE__*/", ASSISTANT_STYLE)
        .replace("<!--__ASSISTANT_DRAWER__-->", ASSISTANT_DRAWER_HTML)
        .replace("/*__ASSISTANT_SCRIPT__*/", ASSISTANT_SCRIPT)
    )
    if standalone:
        html = html.replace(
            '<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>',
            '<script src="https://cdn.tailwindcss.com"></script>' + STANDALONE_THEME_STYLE,
        )
    return html


def render_all_outputs(dataset: dict[str, Any]) -> tuple[Path, Path]:
    iframe_html = render_dashboard_html(dataset, standalone=False)
    pages_html = render_dashboard_html(dataset, standalone=True)
    md = render_markdown_brief(dataset)

    out_html = config.OUTPUT_DIR / "dashboard.html"
    out_md = config.OUTPUT_DIR / "weekly_brief.md"
    out_html.write_text(iframe_html, encoding="utf-8")
    out_md.write_text(md, encoding="utf-8")

    dated_md = config.OUTPUT_DIR / f"weekly_brief_{dataset.get('run_date', 'latest')}.md"
    dated_md.write_text(md, encoding="utf-8")

    docs_dir = config.BASE_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "index.html").write_text(pages_html, encoding="utf-8")
    (docs_dir / "weekly_brief.md").write_text(md, encoding="utf-8")

    return out_html, out_md
