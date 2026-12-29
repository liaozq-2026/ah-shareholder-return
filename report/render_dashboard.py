"""Render self-contained interactive HTML Top 50 dashboard (compact columnar payload) and Markdown weekly brief."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def render_markdown_brief(dataset: dict[str, Any]) -> str:
    """Generate a concise weekly Markdown briefing summarizing macro anchors, Top 10 A/H, and weekly diff."""
    m = dataset["macro"]
    st = dataset["stats"]
    a_map = {x["code"]: x for x in dataset["a_pool"]}
    hk_map = {x["code"]: x for x in dataset["hk_pool"]}

    a_top = [a_map[c] for c in dataset["top50_codes"]["a_qualified"][:15] if c in a_map]
    hk_top_hk = [hk_map[c] for c in dataset["top50_codes"]["hk_score_hk"][:15] if c in hk_map]

    lines = [
        f"# A股 & 港股股东回报周度分析简报（{dataset.get('run_date', '')}）",
        "",
        f"> 更新时间：{dataset.get('generated_at_hk', '')} | 数据来源：东方财富数据中心、腾讯行情、公开财报与回购公告",
        "",
        "## 一、宏观无风险定价锚点",
        f"- **中国 10 年期国债收益率**：`{m['cn_10y_yield']:.2f}%`（截至 {m['cn_10y_date']}）→ **A 股严选 2× 门槛：`{m['cn_10y_double']:.2f}%`**",
        f"- **美国 10 年期国债收益率**：`{m['us_10y_yield']:.2f}%`（截至 {m['us_10y_date']}）→ **港股中/美混合锚：`{m['hk_blended_anchor']:.2f}%`**",
        f"- **参考汇率**：`1 CNY = {m['cny_to_hkd']:.4f} HKD`，`1 USD = {m['usd_to_hkd']:.4f} HKD`",
        f"- **覆盖范围**：A 股活跃标的 `{st['a_universe']}` 只（超 2× 国债 `{st['a_qualified_2x_cgb']}` 只，深度体检 `{st['a_deep_analyzed']}` 只）；港股通活跃标的 `{st['hk_universe']}` 只（深度体检 `{st['hk_deep_analyzed']}` 只）",
        "",
        "## 二、A 股达标严选 Top 15（完整 Top 50 见交互看板）",
        "| 排名 | 代码 | 名称 | 行业 | 评级/总分 | TTM股东回报 (股息+注销回购) | 分红率 | FCF覆盖 | 有息负债率 | 10年派息 | 象限标签 |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for i, s in enumerate(a_top, 1):
        fcf_str = f"{s['fcf_coverage']:.2f}x" if s.get("fcf_coverage") is not None else ("金融分轨" if s["is_financial"] else "-")
        debt_str = f"{s['interest_debt_ratio']:.1f}%" if s.get("interest_debt_ratio") is not None else (f"负债{s['debt_asset_ratio']:.1f}%" if s.get("debt_asset_ratio") else "-")
        pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
        lines.append(
            f"| {i} | `{s['code']}` | {s['name']} | {s['industry']} | **{s['grade']} ({s['score']})** | "
            f"**{s['shareholder_return_ttm']:.2f}%** ({s['div_yield_ttm']:.2f}%+{s['buyback_yield_ttm']:.2f}%) | "
            f"{pr_str} | {fcf_str} | {debt_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 | {s['quadrant']} |"
        )

    lines += [
        "",
        "## 三、港股通综合打分 Top 15（香港账户 vs 港股通税后对照）",
        "| 排名 | 代码 | 名称 | 税务类型 | 香港账户得分 | 港股通得分 | 香港账户回报 | 港股通回报 | 净回购率 | 分红率 | 10年派息 |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for i, s in enumerate(hk_top_hk, 1):
        pr_str = f"{s['payout_ratio']:.1f}%" if s.get("payout_ratio") is not None else ("亏损分红" if s.get("div_yield_ttm", 0) > 0 else "-")
        lines.append(
            f"| {i} | `{s['code']}.HK` | {s['name']} | {s['tax_label']} | **{s['grade_hk']} ({s['score_hk']})** | "
            f"{s['grade_sc']} ({s['score_sc']}) | **{s['shareholder_return_hk']:.2f}%** | "
            f"{s['shareholder_return_sc']:.2f}% | {s['buyback_yield_ttm']:.2f}% | {pr_str} | {s.get('div_years_paid_10y', s['div_years_paid'])}/10年 |"
        )

    diff = dataset.get("weekly_diff", {})
    lines += ["", "## 四、周度变动雷达"]
    if not diff.get("has_previous"):
        lines.append(f"- {diff.get('note', '首次建库快照')}")
    else:
        lines.append(f"- 对比上一期快照：`{diff.get('previous_date')}`")
        a_ent = diff["a_qualified"]["entered"]
        a_drp = diff["a_qualified"]["dropped"]
        hk_ent = diff["hk_score_hk"]["entered"]
        hk_drp = diff["hk_score_hk"]["dropped"]
        lines.append(f"- **A 股严选 Top 50**：新进 `{len(a_ent)}` 只，调出 `{len(a_drp)}` 只")
        for x in a_ent[:5]:
            lines.append(f"  - 新进：`{x['code']}` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")
        lines.append(f"- **港股通 Top 50（香港账户）**：新进 `{len(hk_ent)}` 只，调出 `{len(hk_drp)}` 只")
        for x in hk_ent[:5]:
            lines.append(f"  - 新进：`{x['code']}.HK` {x['name']}（{x['score']}分 / 回报{x['yield']:.2f}%）— {x['reason']}")

    return "\n".join(lines) + "\n"


def _pack_stock(s: dict[str, Any]) -> list[Any]:
    """Pack one stock dict into a compact positional tuple for minimal HTML payload."""
    is_hk = s["market"] == "HK"
    sub = s["subscores"]
    sub_arr = [sub["return_quality"], sub["cashflow"], sub["balance_sheet"], sub["dividend_history"], sub["growth_ceiling"]]
    if is_hk:
        sub_arr.append(s["subscores_sc"]["return_quality"])
    fm = s.get("fin_metrics") or {}
    fm_arr = [fm.get("core_tier1_ratio"), fm.get("npl_ratio"), fm.get("provision_coverage")] if s.get("is_financial") else None
    return [
        s["code"],                                          # 0
        s["name"],                                          # 1
        s["industry"],                                      # 2
        round(s["price"], 2),                               # 3
        round(s["market_cap"] / 1e8, 1),                    # 4 mcap (亿)
        round(s["pe_ttm"], 1) if s.get("pe_ttm") else None, # 5
        round(s["pb"], 2) if s.get("pb") else None,         # 6
        1 if s.get("is_financial") else 0,                  # 7
        1 if s.get("beats_2x_cgb") else 0,                  # 8
        s["shareholder_return_ttm"],                        # 9 (A total / HK account total)
        s["shareholder_return_regular"],                    # 10
        s["div_yield_ttm"],                                 # 11 (A total / HK pretax div)
        s["buyback_yield_ttm"],                             # 12 (A cancel / HK net)
        s.get("special_div_yield_ttm", 0),                  # 13
        s.get("other_buyback_yield_ttm", 0) if not is_hk else s["shareholder_return_sc"],  # 14
        s.get("shareholder_return_pretax", s["shareholder_return_ttm"]),                   # 15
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
        s.get("buyback_note", "") if not is_hk else s.get("reg_place", ""),  # 50
        s.get("fcf_3y_avg_b"),                              # 51
        s.get("capex_ttm_b"),                               # 52
        s.get("div_years_paid_10y", s.get("div_years_paid", 0)),  # 53
        s.get("dps_cagr_10y"),                              # 54
        s.get("buyback_note", "") if is_hk else "",         # 55 hk buyback audit note
        s.get("payout_ratio"),                              # 56 annual payout ratio (%)
    ]


def build_compact_payload(dataset: dict[str, Any]) -> dict[str, Any]:
    """Build compact payload containing full deep-analyzed A/H pools for large-cap filtering & deep search."""
    from datetime import datetime, timedelta
    a_sorted = sorted(dataset["a_pool"], key=lambda x: (x["score"], x["shareholder_return_regular"]), reverse=True)
    hk_sorted = sorted(dataset["hk_pool"], key=lambda x: (x["score_hk"], x["shareholder_return_hk"]), reverse=True)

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
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>A股 & 港股股东回报 Top 50 动态分析系统</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <style>
    *{box-sizing:border-box}.tabular-nums{font-variant-numeric:tabular-nums}.no-scrollbar::-webkit-scrollbar{display:none}.no-scrollbar{-ms-overflow-style:none;scrollbar-width:none}
    .grade-S{background:color-mix(in srgb,var(--success) 18%,transparent);color:var(--success);border:1px solid color-mix(in srgb,var(--success) 45%,transparent)}
    .grade-A{background:color-mix(in srgb,var(--primary) 16%,transparent);color:var(--primary);border:1px solid color-mix(in srgb,var(--primary) 42%,transparent)}
    .grade-B{background:color-mix(in srgb,var(--warning) 18%,transparent);color:var(--warning);border:1px solid color-mix(in srgb,var(--warning) 45%,transparent)}
    .grade-C{background:color-mix(in srgb,var(--error) 16%,transparent);color:var(--error);border:1px solid color-mix(in srgb,var(--error) 42%,transparent)}
    .pill-muted{background:color-mix(in srgb,var(--muted-foreground) 12%,transparent);color:var(--muted-foreground)}
    .pill-warn{background:color-mix(in srgb,var(--error) 14%,transparent);color:var(--error)}
    .pill-good{background:color-mix(in srgb,var(--success) 14%,transparent);color:var(--success)}
    .pill-info{background:color-mix(in srgb,var(--primary) 14%,transparent);color:var(--primary)}
    tr.row-hover:hover{background:color-mix(in srgb,var(--primary) 6%,transparent)}
    .tab-active{background:var(--primary);color:var(--primary-foreground)}
    .tab-inactive{background:var(--card);color:var(--muted-foreground);border:1px solid var(--border)}
    .tab-inactive:hover{color:var(--foreground);border-color:var(--primary)}
  </style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased min-h-screen m-0 p-0 text-sm">
  <div class="max-w-[1440px] mx-auto px-3 sm:px-5 py-4 space-y-4">
    <header class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-2">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="text-lg sm:text-xl font-bold tracking-tight">A股 & 港股股东回报 Top 50 分析系统</h1>
            <span class="text-xs px-2 py-0.5 rounded-full pill-good font-medium">每周末自动更新</span>
          </div>
          <p class="text-xs text-[var(--muted-foreground)] mt-1">
            滚动 TTM 窗口：<span id="hdr-ttm-win" class="font-mono text-[var(--foreground)] font-medium"></span>（近365天实时除息分红 + 真注销/港交所日度回购）· 更新于 <span id="hdr-updated" class="font-mono"></span>
          </p>
        </div>
        <button id="btn-export" class="text-xs px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] font-medium cursor-pointer self-start md:self-auto">
          导出当前 Top 50 CSV
        </button>
      </div>
      <div id="macro-cards" class="grid grid-cols-2 lg:grid-cols-4 gap-2.5"></div>
    </header>

    <nav class="flex items-center gap-2 overflow-x-auto no-scrollbar pb-1" id="main-tabs"></nav>

    <section id="controls-bar" class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3 space-y-3">
      <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-[var(--muted-foreground)]">打分风格：</span>
          <div id="preset-buttons" class="flex flex-wrap gap-1.5"></div>
        </div>
        <div id="hk-channel-wrap" class="hidden flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-[var(--muted-foreground)]">港股税务口径：</span>
          <div id="hk-channel-buttons" class="flex flex-wrap gap-1.5"></div>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2 pt-2 border-t border-[var(--border)]">
        <input id="search-input" type="text" placeholder="搜索全深度池代码/名称/行业(含51名后)..." class="text-xs px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] placeholder:text-[var(--placeholder)] w-56 sm:w-64 focus:outline-none focus:border-[var(--primary)]" />
        <select id="filter-mcap" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="0">全部市值 (≥50亿)</option>
          <option value="300">中大盘 (≥300亿)</option>
          <option value="1000">千亿核心蓝筹 (≥1000亿)</option>
        </select>
        <select id="filter-grade" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">全部评级 (S/A/B/C)</option>
          <option value="S">仅 S 级 (≥85 核心底仓)</option>
          <option value="A">仅 A 级 (75-84 优选)</option>
          <option value="B">仅 B 级 (65-74 周期/博弈)</option>
          <option value="C">仅 C 级 (&lt;65 预警)</option>
        </select>
        <select id="filter-quadrant" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">全部四象限</option>
          <option value="稳健现金牛">稳健现金牛</option>
          <option value="红利+成长">红利+成长</option>
          <option value="Capex拐点潜伏">Capex拐点潜伏</option>
          <option value="强周期/择时型">强周期/择时型</option>
          <option value="高息排雷预警">高息排雷预警</option>
        </select>
        <select id="filter-sector" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]">
          <option value="ALL">金融 + 非金融</option>
          <option value="NON_FIN">仅看非金融实业</option>
          <option value="FIN">仅看金融股(分轨)</option>
        </select>
        <label class="text-xs flex items-center gap-1.5 text-[var(--muted-foreground)] cursor-pointer select-none ml-1">
          <input id="filter-clean" type="checkbox" class="accent-[var(--primary)]" />
          仅看无红灯标的
        </label>
        <span id="row-counter" class="text-xs text-[var(--muted-foreground)] ml-auto tabular-nums"></span>
      </div>
    </section>

    <main id="table-panel" class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div id="tab-subtitle" class="px-4 py-2.5 border-b border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap items-center justify-between gap-2"></div>
      <div class="overflow-x-auto">
        <table class="w-full text-left border-collapse min-w-[980px]">
          <thead id="table-head" class="text-xs text-[var(--muted-foreground)] border-b border-[var(--border)] bg-[var(--background)]"></thead>
          <tbody id="table-body" class="divide-y divide-[var(--border)] text-xs"></tbody>
        </table>
      </div>
    </main>

    <section id="radar-panel" class="hidden space-y-4"></section>
  </div>

  <div id="detail-modal" class="fixed inset-0 z-50 hidden items-center justify-end bg-black/50 backdrop-blur-[1px]">
    <div id="detail-backdrop" class="absolute inset-0"></div>
    <div class="relative z-10 w-full max-w-2xl h-full max-h-screen overflow-y-auto bg-[var(--card)] border-l border-[var(--border)] p-4 sm:p-6 space-y-4 shadow-2xl">
      <div class="flex items-start justify-between gap-3 pb-3 border-b border-[var(--border)]">
        <div id="detail-header"></div>
        <button id="detail-close" class="text-xs px-2.5 py-1 rounded-lg border border-[var(--border)] hover:border-[var(--primary)] cursor-pointer">关闭 ✕</button>
      </div>
      <div id="detail-content" class="space-y-4"></div>
    </div>
  </div>

  <script>
    const RAW = __PAYLOAD_JSON__;
    const PRESETS = __PRESETS_JSON__;

    function unpack(arr, mkt) {
      const yrs = RAW.div_years || ['2016','2017','2018','2019','2020','2021','2022','2023','2024','2025'];
      return arr.map(r => {
        const isHK = mkt === 'HK';
        const sub = { return_quality: r[40][0], cashflow: r[40][1], balance_sheet: r[40][2], dividend_history: r[40][3], growth_ceiling: r[40][4] };
        const subSc = isHK ? { ...sub, return_quality: r[40][5] } : sub;
        return {
          market: mkt, code: r[0], name: r[1], industry: r[2], price: r[3], mcap_yi: r[4], pe_ttm: r[5], pb: r[6],
          is_financial: !!r[7], beats_2x_cgb: !!r[8],
          sr_primary: r[9], sr_regular: r[10], div_yield: r[11], buyback_yield: r[12], special_div: r[13],
          other_bb: isHK ? 0 : r[14], sr_sc: isHK ? r[14] : r[9], sr_pretax: r[15],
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
        };
      });
    }

    const A_POOL = unpack(RAW.a, 'A');
    const HK_POOL = unpack(RAW.hk, 'HK');
    const state = { tab: 'a_qualified', preset: 'balanced', hkChannel: 'hk', search: '', mcap: 0, grade: 'ALL', quadrant: 'ALL', sector: 'ALL', cleanOnly: false, sortBy: 'default', sortAsc: false };

    const HK_CHANNELS = [
      { id: 'hk', label: '香港账户税后 (H/红筹10% · 本地0%)' },
      { id: 'sc', label: '港股通税后 (H股20% · 红筹28% · 本地20%)' },
      { id: 'pretax', label: '税前口径 (0%)' },
    ];
    const chLabel = () => (HK_CHANNELS.find(c => c.id === state.hkChannel) || HK_CHANNELS[0]).label;
    const TABS = [
      { id: 'a_qualified', label: 'A股 · 达标严选 Top 50', desc: () => `满足 TTM 股东回报 > 2×10Y中债 (${RAW.macro.cn_10y_double.toFixed(2)}%)，按「${PRESETS[state.preset].label}」得分取前 50` },
      { id: 'a_yield', label: 'A股 · 纯股东回报 Top 50', desc: () => '全市场按 TTM 股东回报率（近365天股息 + 真注销回购）排前 50，附百分制体检与红灯排雷' },
      { id: 'hk_score', label: '港股通 · 综合打分 Top 50', desc: () => `港股通池按「${chLabel()}」与「${PRESETS[state.preset].label}」得分取前 50（含港交所近365天日度回购）` },
      { id: 'hk_yield', label: '港股通 · 纯股东回报 Top 50', desc: () => `港股通按「${chLabel()}」近365天 TTM 总股东回报率排前 50，列出 OCF/FCF/负债与 10年+TTM 分红` },
      { id: 'radar', label: '周度变动雷达 & 方法论', desc: () => '周度进出榜归因、四象限分布、双轨评分与港股红利税规则透明说明' },
    ];

    const fmtN = (v, d = 2, suf = '') => (v === null || v === undefined) ? '<span class="text-[var(--muted-foreground)]">-</span>' : `${Number(v).toFixed(d)}${suf}`;
    const fmtS = (v, d = 1, suf = '%') => {
      if (v === null || v === undefined) return '<span class="text-[var(--muted-foreground)]">-</span>';
      const n = Number(v), c = n > 0 ? 'text-[var(--success)]' : (n < 0 ? 'text-[var(--error)]' : 'text-[var(--muted-foreground)]');
      return `<span class="${c} tabular-nums">${n > 0 ? '+' : ''}${n.toFixed(d)}${suf}</span>`;
    };
    const fmtCap = (yi, u = '亿') => yi >= 10000 ? `${(yi / 10000).toFixed(2)}万${u}` : `${yi.toFixed(0)}${u}`;
    const gradeOf = sc => sc >= 85 ? 'S' : sc >= 75 ? 'A' : sc >= 65 ? 'B' : 'C';

    function calcMetrics(s) {
      const w = PRESETS[state.preset].weights;
      const isHK = s.market === 'HK';
      let subs = s.sub, totalR = s.sr_primary, regR = s.sr_regular, divY = s.div_yield;
      if (isHK) {
        if (state.hkChannel === 'sc') { subs = s.sub_sc; totalR = s.sr_sc; divY = s.div_sc; }
        else if (state.hkChannel === 'hk') { subs = s.sub; totalR = s.sr_primary; divY = s.div_hk; }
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
      const w = series.length * 7 + 2;
      return `<svg width="${w}" height="24" viewBox="0 0 ${w} 24" class="inline-block align-middle">${series.map((d, i) => {
        const h = Math.max(2, Math.round((d.v / max) * 22));
        const fill = d.v <= 0 ? 'var(--border)' : (d.ttm ? 'var(--chart-2)' : 'var(--chart-1)');
        return `<rect x="${i * 7 + 1}" y="${24 - h}" width="5" height="${h}" rx="1" fill="${fill}"><title>${d.y}: ${d.v}</title></rect>`;
      }).join('')}</svg>`;
    }

    function renderMacro() {
      const m = RAW.macro, st = RAW.stats;
      document.getElementById('hdr-updated').textContent = RAW.generated_at_hk || RAW.run_date;
      document.getElementById('hdr-ttm-win').textContent = RAW.ttm_window || `近365天 ~ ${RAW.run_date}`;
      const cards = [
        ['A股动态锚点 (2×10Y中债)', `${m.cn_10y_double.toFixed(2)}%`, `10Y中债 ${m.cn_10y_yield.toFixed(2)}% (${m.cn_10y_date})`, 'text-[var(--primary)]'],
        ['港股中/美混合定价锚', `${m.hk_blended_anchor.toFixed(2)}%`, `10Y美债 ${m.us_10y_yield.toFixed(2)}% · CNY/HKD ${m.cny_to_hkd.toFixed(3)}`, 'text-[var(--chart-2)]'],
        ['A股达标严选池 (>2×国债)', `${st.a_qualified_2x_cgb} 只`, `活跃池 ${st.a_universe} 只 · Top 50 均回报 ${st.a_avg_return_top50.toFixed(2)}%`, 'text-[var(--success)]'],
        ['港股通 Top 50 均回报', `${st.hk_avg_return_hk_top50.toFixed(2)}% / ${st.hk_avg_return_sc_top50.toFixed(2)}%`, `香港账户 / 港股通税后 · 覆盖 ${st.hk_universe} 只港股通`, 'text-[var(--warning)]'],
      ];
      document.getElementById('macro-cards').innerHTML = cards.map(([t, v, s, c]) => `
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3">
          <div class="text-xs text-[var(--muted-foreground)]">${t}</div>
          <div class="text-base sm:text-lg font-bold tabular-nums mt-0.5 ${c}">${v}</div>
          <div class="text-xs text-[var(--muted-foreground)] mt-0.5 truncate">${s}</div>
        </div>`).join('');
    }

    function renderTabs() {
      document.getElementById('main-tabs').innerHTML = TABS.map(t => `<button data-tab="${t.id}" class="text-xs font-medium px-3.5 py-2 rounded-lg whitespace-nowrap cursor-pointer transition ${state.tab === t.id ? 'tab-active' : 'tab-inactive'}">${t.label}</button>`).join('');
      document.querySelectorAll('#main-tabs button').forEach(b => b.onclick = () => { state.tab = b.dataset.tab; state.sortBy = 'default'; renderAll(); });
    }

    function renderControls() {
      const isRadar = state.tab === 'radar', isHK = state.tab.startsWith('hk_');
      document.getElementById('controls-bar').classList.toggle('hidden', isRadar);
      document.getElementById('table-panel').classList.toggle('hidden', isRadar);
      document.getElementById('radar-panel').classList.toggle('hidden', !isRadar);
      document.getElementById('hk-channel-wrap').classList.toggle('hidden', !isHK);

      document.getElementById('preset-buttons').innerHTML = Object.entries(PRESETS).map(([k, p]) => `<button data-preset="${k}" title="${p.desc}" class="text-xs px-2.5 py-1 rounded-md cursor-pointer ${state.preset === k ? 'tab-active' : 'tab-inactive'}">${p.label}</button>`).join('');
      document.querySelectorAll('#preset-buttons button').forEach(b => b.onclick = () => { state.preset = b.dataset.preset; renderAll(); });
      if (isHK) {
        document.getElementById('hk-channel-buttons').innerHTML = HK_CHANNELS.map(c => `<button data-ch="${c.id}" class="text-xs px-2.5 py-1 rounded-md cursor-pointer ${state.hkChannel === c.id ? 'tab-active' : 'tab-inactive'}">${c.label}</button>`).join('');
        document.querySelectorAll('#hk-channel-buttons button').forEach(b => b.onclick = () => { state.hkChannel = b.dataset.ch; renderAll(); });
      }
    }

    function getRows() {
      const isHK = state.tab.startsWith('hk_');
      let items = (isHK ? HK_POOL : A_POOL).map(s => ({ s, m: calcMetrics(s) }));
      if (state.tab === 'a_qualified') { items = items.filter(x => x.s.beats_2x_cgb); items.sort((a, b) => (b.m.score - a.m.score) || (b.m.regR - a.m.regR)); }
      else if (state.tab === 'a_yield' || state.tab === 'hk_yield') items.sort((a, b) => (b.m.totalR - a.m.totalR) || (b.m.score - a.m.score));
      else items.sort((a, b) => (b.m.score - a.m.score) || (b.m.totalR - a.m.totalR));

      // Apply market-cap tier filter BEFORE slicing Top 50 so >=300亿 / >=1000亿 shows the true Large/Mega-cap Top 50
      if (state.mcap > 0) items = items.filter(x => x.s.mcap_yi >= state.mcap);

      const fullRanked = items.map((x, i) => ({ ...x, rank: i + 1 }));
      const top50 = fullRanked.slice(0, 50);

      // When user enters a search query, search across the ENTIRE deep-analyzed pool (including rank 51+)
      const q = state.search.trim().toLowerCase();
      let out = q ? fullRanked.filter(x => x.s.code.toLowerCase().includes(q) || x.s.name.toLowerCase().includes(q) || x.s.industry.toLowerCase().includes(q)) : top50;
      if (state.grade !== 'ALL') out = out.filter(x => x.m.grade === state.grade);
      if (state.quadrant !== 'ALL') out = out.filter(x => x.s.quadrant === state.quadrant);
      if (state.sector === 'FIN') out = out.filter(x => x.s.is_financial);
      if (state.sector === 'NON_FIN') out = out.filter(x => !x.s.is_financial);
      if (state.cleanOnly) out = out.filter(x => !x.s.flags.length);

      if (state.sortBy !== 'default') {
        const dir = state.sortAsc ? 1 : -1;
        const val = x => ({ score: x.m.score, return: x.m.totalR, buyback: x.m.bbY, payout: x.s.payout ?? x.s.payout_ttm ?? -1, fcf: x.s.fcf_cov ?? -99, debt: x.s.idebt ?? x.s.debt_asset ?? 999, cagr: x.s.dps_cagr ?? -99, roic: (x.s.is_financial ? x.s.roe : x.s.roic) ?? -99 }[state.sortBy] ?? x.rank);
        out = [...out].sort((a, b) => (val(a) - val(b)) * dir);
      }
      return { top50, fullCount: fullRanked.length, isSearching: !!q, filtered: out };
    }

    function renderTable() {
      if (state.tab === 'radar') return;
      const isHK = state.tab.startsWith('hk_'), tabObj = TABS.find(t => t.id === state.tab), { top50, fullCount, isSearching, filtered } = getRows();
      const sC = top50.filter(x => x.m.grade === 'S').length, aC = top50.filter(x => x.m.grade === 'A').length;
      const avgY = top50.reduce((a, x) => a + x.m.totalR, 0) / Math.max(1, top50.length);
      const mcapTag = state.mcap > 0 ? ` · 市值 ≥${state.mcap}亿` : '';
      document.getElementById('tab-subtitle').innerHTML = `<span>${tabObj.desc()}${mcapTag}</span><span class="tabular-nums">榜单统计 (${top50.length}家)：S级 <b class="text-[var(--success)]">${sC}</b> · A级 <b class="text-[var(--primary)]">${aC}</b> · 均回报 <b>${avgY.toFixed(2)}%</b>（点击行查看体检卡）</span>`;
      document.getElementById('row-counter').textContent = isSearching ? `全深度池命中 ${filtered.length} / ${fullCount} 家` : `显示 ${filtered.length} / ${top50.length} 家 (深度池共${fullCount}家)`;

      const sth = (k, l) => `<th data-sort="${k}" class="py-2.5 px-3 font-semibold cursor-pointer select-none hover:text-[var(--foreground)] whitespace-nowrap">${l}${state.sortBy === k ? (state.sortAsc ? ' ▲' : ' ▼') : ''}</th>`;
      document.getElementById('table-head').innerHTML = `<tr>
        <th class="py-2.5 px-3 font-semibold w-12 text-center">#</th>
        <th class="py-2.5 px-3 font-semibold">公司 / 行业 / 标签</th>
        ${sth('score', '综合评分')}${sth('return', isHK ? 'TTM股东回报(当前)' : 'TTM 股东回报')}
        ${isHK ? '<th class="py-2.5 px-3 font-semibold whitespace-nowrap">双账户 (港账 / 港股通)</th>' : sth('buyback', 'TTM股息 + 注销回购')}
        ${sth('payout', '分红率')}${sth('fcf', '经营现金流 / FCF')}${sth('debt', '负债健康度')}${sth('cagr', '10年+TTM分红')}${sth('roic', '经营天花板与象限')}
      </tr>`;
      document.querySelectorAll('#table-head th[data-sort]').forEach(th => th.onclick = () => {
        const k = th.dataset.sort;
        if (state.sortBy === k) state.sortAsc = !state.sortAsc; else { state.sortBy = k; state.sortAsc = (k === 'debt'); }
        renderTable();
      });

      const tbody = document.getElementById('table-body');
      if (!filtered.length) { tbody.innerHTML = '<tr><td colspan="10" class="py-10 text-center text-[var(--muted-foreground)]">当前筛选无匹配公司</td></tr>'; return; }

      tbody.innerHTML = filtered.map(({ s, m, rank }) => {
        const badges = [
          rank > 50 ? '<span class="px-1.5 py-0.5 rounded pill-muted">51+深度池</span>' : '',
          s.is_financial ? '<span class="px-1.5 py-0.5 rounded pill-info">金融分轨</span>' : '',
          isHK ? `<span class="px-1.5 py-0.5 rounded pill-muted">${s.tax_label}</span>` : '',
          s.wow_new ? '<span class="px-1.5 py-0.5 rounded pill-good">新进</span>' : '',
          ...s.flags.slice(0, 2).map(f => `<span class="px-1.5 py-0.5 rounded pill-warn" title="${f.detail}">⚠ ${f.label}</span>`),
        ].filter(Boolean).join(' ');

        const prCls = s.payout === null ? '' : (s.payout > 100 ? 'text-[var(--warning)]' : (s.payout >= 30 && s.payout <= 85 ? 'text-[var(--success)]' : (s.payout < 30 ? 'text-[var(--primary)]' : '')));
        const prMain = s.payout !== null
          ? `<span class="${prCls}" title="最新完整年报分红率 = 年度每股分红 ÷ 年度EPS${s.payout > 100 ? '（超100%：含特别息或透支当年盈利）' : ''}">${s.payout > 999 ? '>999' : s.payout.toFixed(1)}%</span>`
          : (s.div_yield > 0 ? '<span class="text-[var(--error)]" title="最新年报盈利为负但仍派息">亏损分红</span>' : '<span class="text-[var(--muted-foreground)]">-</span>');
        const prSub = s.payout_ttm !== null
          ? `TTM ${s.payout_ttm > 999 ? '>999' : s.payout_ttm.toFixed(1)}%`
          : (s.pe_ttm !== null && s.pe_ttm < 0 && s.div_yield > 0 ? 'TTM 亏损' : (s.payout !== null ? '年报口径' : '-'));
        const payoutHtml = `<div class="tabular-nums font-medium">${prMain}</div><div class="text-[var(--muted-foreground)] tabular-nums">${prSub}</div>`;

        const cfHtml = s.is_financial
          ? `<div class="tabular-nums font-medium">ROE ${fmtN(s.roe, 1, '%')}</div><div class="text-[var(--muted-foreground)] tabular-nums">${s.fm.ct1 ? `核心一级 ${s.fm.ct1.toFixed(1)}%` : `经营现金 ${s.ocf_b !== null ? s.ocf_b.toFixed(0) + '亿' : '-'}`}</div>`
          : `<div class="tabular-nums font-medium ${s.fcf_cov >= 1.2 ? 'text-[var(--success)]' : (s.fcf_cov !== null && s.fcf_cov < 0.8 ? 'text-[var(--error)]' : '')}">FCF覆盖 ${s.fcf_cov !== null ? s.fcf_cov.toFixed(2) + 'x' : '-'}</div><div class="text-[var(--muted-foreground)] tabular-nums">TTM OCF ${fmtN(s.ocf_b, 1, '亿')} · 均FCF ${fmtN(s.fcf_3y_b ?? s.fcf_b, 1, '亿')}</div>`;

        const debtHtml = s.is_financial
          ? `<div class="tabular-nums">${s.fm.npl ? `不良率 ${s.fm.npl.toFixed(2)}%` : `负债率 ${fmtN(s.debt_asset, 1, '%')}`}</div><div class="text-[var(--muted-foreground)] tabular-nums">${s.fm.prov ? `拨备 ${s.fm.prov.toFixed(0)}%` : `PB ${fmtN(s.pb, 2, 'x')}`}</div>`
          : `<div class="tabular-nums font-medium ${s.idebt !== null && s.idebt <= 15 ? 'text-[var(--success)]' : (s.idebt > 35 ? 'text-[var(--error)]' : '')}">有息 ${fmtN(s.idebt, 1, '%')}</div><div class="text-[var(--muted-foreground)] tabular-nums">总负债 ${fmtN(s.debt_asset, 1, '%')} · ${s.net_debt_eq !== null ? (s.net_debt_eq < 0 ? '净现金' : '净债' + s.net_debt_eq.toFixed(0) + '%') : '-'}</div>`;

        const col5 = isHK
          ? `<div class="tabular-nums"><span class="font-semibold">港账 ${s.sr_primary.toFixed(2)}%</span> / <span class="text-[var(--primary)]">通 ${s.sr_sc.toFixed(2)}%</span></div><div class="text-[var(--muted-foreground)] tabular-nums">息 ${m.divY.toFixed(2)}% + 净缩股 <span class="${m.bbY >= 1 ? 'text-[var(--success)] font-medium' : ''}">${m.bbY.toFixed(2)}%</span></div>`
          : `<div class="tabular-nums">息 <b>${s.div_yield.toFixed(2)}%</b> + 注销 <span class="${s.buyback_yield > 0 ? 'text-[var(--success)] font-semibold' : 'text-[var(--muted-foreground)]'}">${s.buyback_yield.toFixed(2)}%</span></div><div class="text-[var(--muted-foreground)] tabular-nums">${s.special_div > 0 ? `含特别息 ${s.special_div.toFixed(2)}%` : (s.other_bb > 0 ? `激励回购 ${s.other_bb.toFixed(2)}%` : `PE ${fmtN(s.pe_ttm, 1, 'x')} · ${fmtCap(s.mcap_yi)}`)}</div>`;

        const effV = s.is_financial ? s.roe : (s.roic ?? s.roe), effL = s.is_financial ? 'ROE' : (s.roic !== null ? 'ROIC' : 'ROE');
        const qCls = s.quadrant === '高息排雷预警' ? 'pill-warn' : (s.quadrant === '红利+成长' ? 'pill-good' : (s.quadrant === 'Capex拐点潜伏' ? 'pill-info' : 'pill-muted'));

        return `<tr class="row-hover cursor-pointer" data-code="${s.code}" data-mkt="${s.market}">
          <td class="py-2.5 px-3 text-center font-mono font-semibold text-[var(--muted-foreground)]">${rank}</td>
          <td class="py-2.5 px-3"><div class="flex flex-wrap items-center gap-1.5"><span class="font-semibold">${s.name}</span><span class="font-mono text-[var(--muted-foreground)]">${isHK ? s.code + '.HK' : s.code}</span><span class="text-[var(--muted-foreground)]">· ${s.industry}</span></div><div class="flex flex-wrap gap-1 mt-1">${badges}</div></td>
          <td class="py-2.5 px-3 whitespace-nowrap"><div class="flex items-center gap-2"><span class="px-1.5 py-0.5 rounded font-bold grade-${m.grade}">${m.grade}</span><span class="font-bold text-sm tabular-nums">${m.score.toFixed(1)}</span></div><div class="w-20 h-1.5 rounded-full bg-[var(--border)] mt-1 overflow-hidden"><div class="h-full rounded-full" style="width:${m.score}%;background:${m.grade === 'S' ? 'var(--success)' : m.grade === 'A' ? 'var(--primary)' : m.grade === 'B' ? 'var(--warning)' : 'var(--error)'}"></div></div></td>
          <td class="py-2.5 px-3 whitespace-nowrap"><div class="text-sm font-bold tabular-nums">${m.totalR.toFixed(2)}%</div><div class="text-[var(--muted-foreground)] tabular-nums">${s.price.toFixed(2)}${isHK ? ' HKD' : '元'} · ${s.hist_pct !== null ? `5Y分位 ${s.hist_pct.toFixed(0)}%` : fmtCap(s.mcap_yi, isHK ? '亿港' : '亿')}</div></td>
          <td class="py-2.5 px-3 whitespace-nowrap">${col5}</td>
          <td class="py-2.5 px-3 whitespace-nowrap">${payoutHtml}</td>
          <td class="py-2.5 px-3 whitespace-nowrap">${cfHtml}</td>
          <td class="py-2.5 px-3 whitespace-nowrap">${debtHtml}</td>
          <td class="py-2.5 px-3 whitespace-nowrap"><div class="flex items-center gap-2">${spark10Y(s.div_10y, s.ttm_dps)}<div><div class="tabular-nums font-medium">${s.div_yrs_10}/10年 ${s.div_cuts === 0 && s.div_yrs >= 4 ? '<span class="text-[var(--success)]" title="近5个财年每股分红(送转股复权后)从未比上年减少超5%">5年未降派息</span>' : ''}</div><div class="text-[var(--muted-foreground)]">TTM ${s.ttm_dps.toFixed(2)} · 5Y ${fmtS(s.dps_cagr)}</div></div></div></td>
          <td class="py-2.5 px-3"><div class="flex items-center gap-1.5"><span class="px-1.5 py-0.5 rounded font-medium whitespace-nowrap ${qCls}">${s.quadrant}</span><span class="tabular-nums text-[var(--muted-foreground)] whitespace-nowrap">${effL} ${fmtN(effV, 1, '%')}</span></div><div class="text-[var(--muted-foreground)] truncate max-w-[205px] mt-0.5" title="${s.ceiling_note}">5Y营收 ${fmtS(s.rev_cagr)} · ${s.ceiling_note}</div></td>
        </tr>`;
      }).join('');
      tbody.querySelectorAll('tr[data-code]').forEach(tr => tr.onclick = () => openDetail(tr.dataset.mkt, tr.dataset.code));
    }

    function openDetail(mkt, code) {
      const s = (mkt === 'HK' ? HK_POOL : A_POOL).find(x => x.code === code);
      if (!s) return;
      const m = calcMetrics(s), isHK = mkt === 'HK', w = PRESETS[state.preset].weights;
      document.getElementById('detail-header').innerHTML = `
        <div class="flex flex-wrap items-center gap-2"><span class="px-2 py-0.5 rounded font-bold text-sm grade-${m.grade}">${m.grade} 级 · ${m.score.toFixed(1)} 分</span><h2 class="text-base sm:text-lg font-bold">${s.name} <span class="font-mono text-[var(--muted-foreground)] text-sm">${isHK ? s.code + '.HK' : s.code}</span></h2></div>
        <div class="text-xs text-[var(--muted-foreground)] mt-1 flex flex-wrap gap-2"><span>${s.industry}</span>·<span>现价 ${s.price.toFixed(2)} ${isHK ? 'HKD' : 'RMB'}</span>·<span>市值 ${fmtCap(s.mcap_yi, isHK ? '亿港元' : '亿元')}</span>·<span>最新财报 ${s.report_date || '-'}</span></div>`;

      const retBox = isHK
        ? `<div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3 space-y-2">
            <div class="flex justify-between text-xs"><span class="font-semibold">港股 TTM 双通道回报（${RAW.ttm_window} · ${s.tax_label}）</span><span class="text-[var(--muted-foreground)]">注册地：${s.extra_note || '-'}</span></div>
            <div class="grid grid-cols-3 gap-2 text-center">
              <div class="p-2 rounded border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">税前 TTM</div><div class="text-base font-bold tabular-nums">${s.sr_pretax.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">息${s.div_yield.toFixed(2)}%+回购${s.buyback_yield.toFixed(2)}%</div></div>
              <div class="p-2 rounded border border-[var(--primary)] bg-[var(--card)]"><div class="text-xs text-[var(--primary)] font-medium">香港账户(税${s.hk_tax}%)</div><div class="text-base font-bold tabular-nums text-[var(--primary)]">${s.sr_primary.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">息${s.div_hk.toFixed(2)}%+0税回购${s.buyback_yield.toFixed(2)}%</div></div>
              <div class="p-2 rounded border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">港股通(税${s.sc_tax}%)</div><div class="text-base font-bold tabular-nums">${s.sr_sc.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">息${s.div_sc.toFixed(2)}%+0税回购${s.buyback_yield.toFixed(2)}%</div></div>
            </div>
            <div class="text-xs text-[var(--muted-foreground)]">数据基于近365天实时除息 + 港交所日度回购真实净缩股（扣RSU/期权增发）· 港股通税耗：<b>${(s.sr_primary - s.sr_sc).toFixed(2)} 个百分点</b> · 5年分位：<b>${fmtN(s.hist_pct, 0, '%')}</b></div>
            ${s.hk_bb_note ? `<div class="text-xs text-[var(--foreground)]">近1年回购核验：${s.hk_bb_note}</div>` : ''}
          </div>`
        : `<div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3 space-y-2">
            <div class="text-xs font-semibold">A股 TTM 股东回报拆解（${RAW.ttm_window} · 2×10Y中债 = ${RAW.macro.cn_10y_double.toFixed(2)}% · 5年分位 ${fmtN(s.hist_pct, 0, '%')}）</div>
            <div class="grid grid-cols-3 gap-2 text-center">
              <div class="p-2 rounded border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">TTM 总回报</div><div class="text-base font-bold tabular-nums text-[var(--primary)]">${s.sr_primary.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">常态化 ${s.sr_regular.toFixed(2)}%</div></div>
              <div class="p-2 rounded border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">TTM 股息率</div><div class="text-base font-bold tabular-nums">${s.div_yield.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">近12月每股 ${s.ttm_dps.toFixed(3)} 元</div></div>
              <div class="p-2 rounded border border-[var(--border)] bg-[var(--card)]"><div class="text-xs text-[var(--muted-foreground)]">真注销回购</div><div class="text-base font-bold tabular-nums text-[var(--success)]">${s.buyback_yield.toFixed(2)}%</div><div class="text-xs text-[var(--muted-foreground)]">另激励回购 ${s.other_bb.toFixed(2)}%</div></div>
            </div>
            ${s.extra_note ? `<div class="text-xs text-[var(--muted-foreground)]">近1年回购明细：${s.extra_note}</div>` : ''}
          </div>`;

      const dims = [['return_quality', '股东回报与含金量'], ['cashflow', s.is_financial ? '盈利与资本充足(金融)' : '现金流与FCF覆盖'], ['balance_sheet', s.is_financial ? '资产质量与杠杆(金融)' : '资产负债表健康度'], ['dividend_history', '历史分红基因(5年稳定/增长)'], ['growth_ceiling', '未来经营天花板与效率']];
      const divSeries = [...s.div_10y.map(x => ({ label: "'" + String(x.year).slice(-2), fullYear: x.year, dps: x.dps, isTtm: false })), { label: 'TTM', fullYear: 'TTM(近12月)', dps: s.ttm_dps, isTtm: true }];
      const maxD = Math.max(...divSeries.map(x => x.dps), 0.01);
      const divSvg = `<svg viewBox="0 0 550 132" class="w-full h-32">${divSeries.map((d, i) => {
        const h = Math.max(2, Math.round((d.dps / maxD) * 80)), x = 8 + i * 49;
        const fill = d.isTtm ? 'var(--chart-2)' : 'var(--chart-1)';
        const lblVal = d.dps > 0 ? (d.dps >= 10 ? d.dps.toFixed(1) : d.dps.toFixed(2)) : '0';
        return `<rect x="${x}" y="${102 - h}" width="32" height="${h}" rx="4" fill="${fill}" opacity="${d.dps > 0 ? 0.92 : 0.2}"><title>${d.fullYear}: ${d.dps}</title></rect><text x="${x + 16}" y="${97 - h}" text-anchor="middle" font-size="12" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--foreground)'}">${lblVal}</text><text x="${x + 16}" y="122" text-anchor="middle" font-size="12" font-weight="${d.isTtm ? '700' : '400'}" fill="${d.isTtm ? 'var(--success)' : 'var(--muted-foreground)'}">${d.label}</text>`;
      }).join('')}</svg>`;

      let cfBox = '';
      if (!s.is_financial && (s.fcf_hist.length || s.ocf_b !== null)) {
        const cfSeries = [...s.fcf_hist.map(h => ({ ...h, isTtm: false }))];
        if (s.ocf_b !== null) cfSeries.push({ year: 'TTM(最新)', ocf: s.ocf_b, fcf: s.fcf_b ?? 0, capex: s.capex_b ?? 0, isTtm: true });
        const maxV = Math.max(...cfSeries.flatMap(h => [Math.abs(h.ocf), Math.abs(h.fcf), Math.abs(h.capex)]), 1);
        const step = Math.floor(340 / Math.max(1, cfSeries.length));
        cfBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3">
          <div class="flex flex-wrap justify-between gap-1 mb-2 text-xs"><span class="font-semibold">近年及最新 TTM 现金流（截至 ${s.report_date || '最新'}，亿元${isHK ? '·RMB' : ''}）</span><span class="text-[var(--muted-foreground)]"><i class="inline-block w-2 h-2 mr-1" style="background:var(--chart-1)"></i>OCF <i class="inline-block w-2 h-2 mx-1" style="background:var(--chart-2)"></i>FCF <i class="inline-block w-2 h-2 mx-1" style="background:var(--chart-3)"></i>Capex</span></div>
          <svg viewBox="0 0 360 116" class="w-full h-28">${cfSeries.map((h, i) => {
            const bx = 12 + i * step, h1 = Math.max(2, Math.round(Math.max(0, h.ocf) / maxV * 70)), h2 = Math.max(2, Math.round(Math.max(0, h.fcf) / maxV * 70)), h3 = Math.max(2, Math.round(Math.max(0, h.capex) / maxV * 70));
            return `${h.isTtm ? `<rect x="${bx - 3}" y="6" width="52" height="106" rx="4" fill="var(--primary)" opacity="0.07"/>` : ''}<rect x="${bx}" y="${88 - h1}" width="13" height="${h1}" rx="2" fill="var(--chart-1)"><title>${h.year} OCF: ${h.ocf}亿</title></rect><rect x="${bx + 15}" y="${88 - h2}" width="13" height="${h2}" rx="2" fill="${h.fcf < 0 ? 'var(--error)' : 'var(--chart-2)'}"><title>${h.year} FCF: ${h.fcf}亿</title></rect><rect x="${bx + 30}" y="${88 - h3}" width="13" height="${h3}" rx="2" fill="var(--chart-3)"><title>${h.year} Capex: ${h.capex}亿</title></rect><text x="${bx + 21}" y="106" text-anchor="middle" font-size="11" font-weight="${h.isTtm ? '700' : '400'}" fill="${h.isTtm ? 'var(--primary)' : 'var(--muted-foreground)'}">${h.year}</text>`;
          }).join('')}</svg>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-[var(--border)] text-xs text-center tabular-nums"><div>平滑FCF覆盖：<b>${fmtN(s.fcf_cov, 2, 'x')}</b></div><div>TTM / 3Y均FCF：<b>${fmtN(s.fcf_b, 1, '')} / ${fmtN(s.fcf_3y_b, 1, '亿')}</b></div><div>3年净现比：<b>${fmtN(s.ocf_np, 2, 'x')}</b></div><div>现金/短债：<b>${s.cash_sd !== null ? (s.cash_sd >= 9 ? '>9x' : s.cash_sd.toFixed(2) + 'x') : '-'}</b></div></div>
        </div>`;
      } else {
        cfBox = `<div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3"><div class="text-xs font-semibold mb-2">金融分轨指标（截至 ${s.report_date || '最新'}）</div><div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs text-center"><div class="p-2 rounded bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">3Y ROE</div><b>${fmtN(s.roe, 1, '%')}</b></div><div class="p-2 rounded bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">核心一级资本</div><b>${fmtN(s.fm.ct1, 2, '%')}</b></div><div class="p-2 rounded bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">不良贷款率</div><b>${fmtN(s.fm.npl, 2, '%')}</b></div><div class="p-2 rounded bg-[var(--card)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">拨备覆盖率</div><b>${fmtN(s.fm.prov, 0, '%')}</b></div></div></div>`;
      }

      const flBox = s.flags.length
        ? `<div class="bg-[var(--background)] border border-[var(--error)]/40 rounded-lg p-3 space-y-1 text-xs"><div class="font-semibold text-[var(--error)]">风控红灯扣分（共 -${s.penalty} 分）</div>${s.flags.map(f => `<div>• <b>${f.label} (-${f.penalty}分)</b>：${f.detail}</div>`).join('')}</div>`
        : `<div class="bg-[var(--background)] border border-[var(--success)]/40 rounded-lg p-3 text-xs text-[var(--success)] font-medium">✓ 未触发任何风控红灯扣分项</div>`;

      document.getElementById('detail-content').innerHTML = `${retBox}${flBox}
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3 space-y-2">
          <div class="flex justify-between text-xs"><span class="font-semibold">五维评分拆解（${PRESETS[state.preset].label}）</span><span class="px-2 py-0.5 rounded pill-info">${s.quadrant}</span></div>
          ${dims.map(([k, l]) => `<div class="space-y-1"><div class="flex justify-between text-xs"><span>${l} <span class="text-[var(--muted-foreground)]">(${w[k]}%)</span></span><span class="font-mono font-semibold">${m.subs[k].toFixed(1)}</span></div><div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden"><div class="h-full rounded-full" style="width:${m.subs[k]}%;background:${m.subs[k] >= 80 ? 'var(--success)' : m.subs[k] >= 60 ? 'var(--primary)' : 'var(--warning)'}"></div></div></div>`).join('')}
        </div>
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3 space-y-1"><div class="flex flex-wrap justify-between gap-1 text-xs"><span class="font-semibold">过去 10 年及最新 TTM 每股分红（${isHK ? 'HKD' : 'RMB'}）</span><span class="text-[var(--muted-foreground)]">10年派息 ${s.div_yrs_10}/10年 · ${s.div_cuts === 0 && s.div_yrs >= 4 ? '5年未降派息' : '5年降派息' + s.div_cuts + '次'} · 5Y/10Y CAGR ${fmtS(s.dps_cagr)} / ${fmtS(s.dps_cagr_10)}</span></div><div class="text-xs text-[var(--muted-foreground)] tabular-nums">年报分红率：<b class="text-[var(--foreground)]">${s.payout !== null ? (s.payout > 999 ? '>999' : s.payout.toFixed(1)) + '%' : (s.div_yield > 0 ? '亏损分红' : '-')}</b> · TTM分红率：<b class="text-[var(--foreground)]">${s.payout_ttm !== null ? (s.payout_ttm > 999 ? '>999' : s.payout_ttm.toFixed(1)) + '%' : (s.pe_ttm !== null && s.pe_ttm < 0 && s.div_yield > 0 ? 'TTM亏损' : '-')}</b></div>${divSvg}</div>
        ${cfBox}
        <div class="bg-[var(--background)] border border-[var(--border)] rounded-lg p-3 space-y-1 text-xs"><div class="font-semibold">未来经营天花板评估</div><div>${s.ceiling_note}</div><div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-[var(--muted-foreground)]"><div>5Y营收 ${fmtS(s.rev_cagr)}</div><div>5Y净利 ${fmtS(s.np_cagr)}</div><div>最新营收 ${fmtS(s.rev_yoy)}</div><div>最新净利 ${fmtS(s.np_yoy)}</div></div></div>`;

      const md = document.getElementById('detail-modal'); md.classList.remove('hidden'); md.classList.add('flex');
    }

    function renderRadar() {
      const diff = RAW.weekly_diff || {}, quads = ['稳健现金牛', '红利+成长', 'Capex拐点潜伏', '强周期/择时型', '高息排雷预警'];
      const a50 = A_POOL.filter(s => s.beats_2x_cgb).sort((a, b) => calcMetrics(b).score - calcMetrics(a).score).slice(0, 50);
      const hk50 = [...HK_POOL].sort((a, b) => calcMetrics(b).score - calcMetrics(a).score).slice(0, 50);
      const qCard = (t, arr) => `<div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2"><div class="text-sm font-semibold">${t}（四象限分布）</div>${quads.map(q => {
        const cnt = arr.filter(x => x.quadrant === q).length, pct = Math.round(cnt / Math.max(1, arr.length) * 100);
        return `<div class="space-y-1 text-xs"><div class="flex justify-between"><span>${q}</span><span class="font-mono">${cnt} 家 (${pct}%)</span></div><div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden"><div class="h-full rounded-full" style="width:${pct}%;background:${q === '高息排雷预警' ? 'var(--error)' : q === '红利+成长' ? 'var(--success)' : q === 'Capex拐点潜伏' ? 'var(--primary)' : 'var(--chart-4)'}"></div></div></div>`;
      }).join('')}</div>`;
      const dCard = (t, obj) => !diff.has_previous
        ? `<div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 text-xs text-[var(--muted-foreground)]"><div class="text-sm font-semibold text-[var(--foreground)] mb-1">${t}</div>${diff.note || '首次快照已存档，下周末更新后自动呈现周度进出榜与分子/分母归因。'}</div>`
        : `<div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2 text-xs"><div class="text-sm font-semibold">${t}（对比 ${diff.previous_date}）</div><div class="grid md:grid-cols-2 gap-3"><div><div class="font-semibold text-[var(--success)] mb-1">新进榜 (${obj.entered.length})</div>${obj.entered.map(x => `<div class="py-1 border-b border-[var(--border)]"><b>${x.name} (${x.code})</b> · ${x.score}分 · ${x.yield.toFixed(2)}%<div class="text-[var(--muted-foreground)]">${x.reason}</div></div>`).join('') || '无'}</div><div><div class="font-semibold text-[var(--error)] mb-1">调出榜 (${obj.dropped.length})</div>${obj.dropped.map(x => `<div class="py-1 border-b border-[var(--border)]"><b>${x.name} (${x.code})</b> · 原${x.prev_score}分<div class="text-[var(--muted-foreground)]">${x.reason}</div></div>`).join('') || '无'}</div></div></div>`;

      document.getElementById('radar-panel').innerHTML = `
        <div class="grid md:grid-cols-2 gap-4">${dCard('A股严选 Top 50 周度变动', diff.a_qualified || { entered: [], dropped: [] })}${dCard('港股通 Top 50 周度变动', diff.hk_score_hk || { entered: [], dropped: [] })}</div>
        <div class="grid md:grid-cols-2 gap-4">${qCard('A股达标严选 Top 50', a50)}${qCard('港股通综合打分 Top 50', hk50)}</div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3 text-xs">
          <div class="text-sm font-semibold">核心方法论与口径说明</div>
          <div class="grid md:grid-cols-3 gap-4 text-[var(--muted-foreground)]">
            <div><div class="font-semibold text-[var(--primary)] mb-1">1. A股股东回报与历史分位</div>总回报 = TTM 股息率 + TTM 真注销回购率（自动剔除股权激励/员工持股回购）。5 年历史回报分位采用<b>不复权价格</b>对比历史派息，避免高息蓝筹被除息前复权压低分位。</div>
            <div><div class="font-semibold text-[var(--primary)] mb-1">2. 港股双渠道税率与真实净缩股回购</div><b>香港账户</b>：H股/红筹居民企业扣 10%，本地/境外非红筹 0%。<br/><b>港股通个人</b>：H股/本地扣 20%，红筹居民企业扣 28%。<br/><b>净回购率按联交所近365天真实净股本缩减率核算</b>（自动扣除零对价员工RSU/期权增发稀释与高价回购错配，两通道均 0% 税）。</div>
            <div><div class="font-semibold text-[var(--primary)] mb-1">3. 10年分红基因与“5年未降派息”</div>图表展示过去 <b>10 个财年（2016–2025）+ 最新 TTM</b> 复权每股分红；<b>“5年未降派息”</b>指近 5 个财年每股分红从未较上一年减少超过 5%（留 5% 汇率/尾差容差），代表派息稳定或逐年提升。</div>
          </div>
        </div>`;
    }

    function exportCSV() {
      if (state.tab === 'radar') return;
      const isHK = state.tab.startsWith('hk_'), { filtered } = getRows();
      const hdr = isHK ? ['排名','代码','名称','行业','市值(亿港元)','税务类型','评级','总分','当前回报%','香港账户%','港股通%','税前股息%','净回购%','年报分红率%','TTM分红率%','平滑FCF覆盖','有息负债%','总负债%','10年派息年数','5Y分红CAGR%','10Y分红CAGR%','象限','红灯'] : ['排名','代码','名称','行业','市值(亿)','评级','总分','TTM回报%','股息%','真注销回购%','年报分红率%','TTM分红率%','平滑FCF覆盖','OCF(亿)','3年均FCF(亿)','有息负债%','总负债%','10年派息年数','5Y分红CAGR%','10Y分红CAGR%','ROIC/ROE%','象限','红灯'];
      const rows = filtered.map(({ s, m, rank }) => {
        const fl = s.flags.map(f => f.label).join(';');
        return isHK ? [rank, s.code + '.HK', s.name, s.industry, s.mcap_yi, s.tax_label, m.grade, m.score, m.totalR, s.sr_primary, s.sr_sc, s.div_yield, s.buyback_yield, s.payout ?? '', s.payout_ttm ?? '', s.fcf_cov ?? '', s.idebt ?? '', s.debt_asset ?? '', s.div_yrs_10, s.dps_cagr ?? '', s.dps_cagr_10 ?? '', s.quadrant, fl]
          : [rank, s.code, s.name, s.industry, s.mcap_yi, m.grade, m.score, m.totalR, s.div_yield, s.buyback_yield, s.payout ?? '', s.payout_ttm ?? '', s.fcf_cov ?? '', s.ocf_b ?? '', s.fcf_3y_b ?? s.fcf_b ?? '', s.idebt ?? '', s.debt_asset ?? '', s.div_yrs_10, s.dps_cagr ?? '', s.dps_cagr_10 ?? '', s.roic ?? s.roe ?? '', s.quadrant, fl];
      });
      const csv = '\uFEFF' + [hdr, ...rows].map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n');
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' })); a.download = `shareholder_return_${state.tab}_${RAW.run_date}.csv`; a.click();
    }

    function renderAll() { renderTabs(); renderControls(); renderTable(); if (state.tab === 'radar') renderRadar(); }
    document.getElementById('search-input').oninput = e => { state.search = e.target.value; renderTable(); };
    document.getElementById('filter-mcap').onchange = e => { state.mcap = Number(e.target.value) || 0; renderTable(); };
    document.getElementById('filter-grade').onchange = e => { state.grade = e.target.value; renderTable(); };
    document.getElementById('filter-quadrant').onchange = e => { state.quadrant = e.target.value; renderTable(); };
    document.getElementById('filter-sector').onchange = e => { state.sector = e.target.value; renderTable(); };
    document.getElementById('filter-clean').onchange = e => { state.cleanOnly = e.target.checked; renderTable(); };
    document.getElementById('btn-export').onclick = exportCSV;
    const closeM = () => { const m = document.getElementById('detail-modal'); m.classList.add('hidden'); m.classList.remove('flex'); };
    document.getElementById('detail-close').onclick = closeM;
    document.getElementById('detail-backdrop').onclick = closeM;
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeM(); });
    renderMacro(); renderAll();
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

STANDALONE_THEME_TOGGLE_BTN = """<div class="flex items-center gap-2 self-start md:self-auto">
          <button id="btn-theme" onclick="(function(){var r=document.documentElement;var cur=r.getAttribute('data-theme')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');var nxt=cur==='dark'?'light':'dark';r.setAttribute('data-theme',nxt);localStorage.setItem('sr-theme',nxt);})()" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer" title="切换浅色/深色模式">🌗 主题</button>
          <button id="btn-export" class="text-xs px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] font-medium cursor-pointer">
            导出当前 Top 50 CSV
          </button>
        </div>"""


def render_dashboard_html(dataset: dict[str, Any], standalone: bool = False) -> str:
    compact = build_compact_payload(dataset)
    payload_json = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    presets_json = json.dumps(config.WEIGHT_PRESETS, ensure_ascii=False, separators=(",", ":"))
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", payload_json).replace("__PRESETS_JSON__", presets_json)
    if standalone:
        html = html.replace(
            '<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>',
            '<script src="https://cdn.tailwindcss.com"></script>' + STANDALONE_THEME_STYLE,
        )
        html = html.replace(
            '<button id="btn-export" class="text-xs px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] font-medium cursor-pointer self-start md:self-auto">\n          导出当前 Top 50 CSV\n        </button>',
            STANDALONE_THEME_TOGGLE_BTN,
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
