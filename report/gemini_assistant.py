"""Self-contained Gemini Research Assistant UI & Interactions API client injected into the dashboard."""

from __future__ import annotations

ASSISTANT_STYLE = """
    .ai-md{line-height:1.65;word-break:break-word}
    .ai-md h1,.ai-md h2,.ai-md h3,.ai-md h4{font-weight:700;color:var(--foreground);margin:.75em 0 .35em;line-height:1.35}
    .ai-md h1{font-size:15px}.ai-md h2{font-size:14px}.ai-md h3,.ai-md h4{font-size:13px}
    .ai-md p{margin:.45em 0}
    .ai-md p:first-child,.ai-md h1:first-child,.ai-md h2:first-child,.ai-md h3:first-child{margin-top:0}
    .ai-md p:last-child{margin-bottom:0}
    .ai-md ul,.ai-md ol{margin:.4em 0 .45em 1.25em;padding:0}
    .ai-md ul{list-style:disc}.ai-md ol{list-style:decimal}
    .ai-md li{margin:.2em 0}
    .ai-md code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;padding:1px 5px;border-radius:4px;background:color-mix(in srgb,var(--muted-foreground) 13%,transparent)}
    .ai-md pre{margin:.55em 0;padding:10px 12px;border-radius:10px;background:var(--card);border:1px solid var(--border);overflow-x:auto}
    .ai-md pre code{padding:0;background:transparent;font-size:11.5px;line-height:1.5}
    .ai-md blockquote{margin:.5em 0;padding:4px 10px;border-left:3px solid var(--primary);color:var(--muted-foreground);background:color-mix(in srgb,var(--primary) 5%,transparent);border-radius:0 6px 6px 0}
    .ai-md table{width:100%;border-collapse:collapse;margin:.6em 0;font-size:11.5px;display:block;overflow-x:auto}
    .ai-md th,.ai-md td{border:1px solid var(--border);padding:5px 8px;text-align:left;white-space:nowrap}
    .ai-md th{background:color-mix(in srgb,var(--muted-foreground) 8%,transparent);font-weight:600}
    .ai-md a{color:var(--primary);text-decoration:underline;text-underline-offset:2px}
    .ai-md hr{border:none;border-top:1px solid var(--border);margin:.75em 0}
    .ai-pulse{display:inline-block;width:6px;height:6px;border-radius:9999px;background:var(--primary);animation:aiBlink 1.1s infinite ease-in-out}
    @keyframes aiBlink{0%,100%{opacity:.25;transform:scale(.85)}50%{opacity:1;transform:scale(1.1)}}
"""

ASSISTANT_DRAWER_HTML = """
  <button id="btn-ai-fab" class="fixed bottom-5 right-5 z-40 inline-flex items-center gap-2 px-4 py-2.5 rounded-full shadow-lg border border-[var(--primary)] bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold cursor-pointer hover:opacity-95 transition" title="打开 Gemini AI 研究助手，随时询问页面数据来源与个股分析">
    <span>✨</span><span>Gemini 研究助手</span>
  </button>

  <div id="ai-drawer" class="fixed inset-0 z-[60] hidden items-center justify-end bg-black/45 backdrop-blur-[2px]">
    <div id="ai-backdrop" class="absolute inset-0"></div>
    <aside class="relative z-10 w-full sm:w-[560px] max-w-full h-full max-h-screen bg-[var(--card)] border-l border-[var(--border)] shadow-2xl flex flex-col">
      <div class="px-4 py-3.5 border-b border-[var(--border)] flex items-center justify-between gap-2 shrink-0">
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span class="text-sm font-bold tracking-tight">✨ Gemini 研究助手</span>
            <span id="ai-model-badge" class="text-[11px] font-mono px-1.5 py-0.5 rounded pill-info">gemini-helium</span>
            <span id="ai-key-dot" class="w-2 h-2 rounded-full bg-[var(--warning)]" title="尚未配置 Gemini API Key"></span>
          </div>
          <div class="text-[11px] text-[var(--muted-foreground)] mt-0.5 truncate">自动同步当前榜单、数据来源口径与全池 800+ 公司实时数据</div>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <button id="ai-btn-settings" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer font-medium" title="配置 Gemini API Key、模型与代理地址">⚙ 设置</button>
          <button id="ai-btn-clear" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer font-medium" title="清空当前对话开始新话题">新对话</button>
          <button id="ai-btn-close" class="text-xs px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:border-[var(--primary)] cursor-pointer font-medium">✕</button>
        </div>
      </div>

      <div id="ai-context-bar" class="px-4 py-2 border-b border-[var(--border)] bg-[var(--background)] flex flex-wrap items-center justify-between gap-2 text-[11px] shrink-0"></div>

      <div id="ai-settings-panel" class="hidden px-4 py-3.5 border-b border-[var(--border)] bg-[var(--background)] space-y-2.5 text-xs shrink-0">
        <div class="flex items-center justify-between">
          <span class="font-semibold text-[var(--foreground)]">Gemini API 连接配置</span>
          <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer" class="text-[11px] text-[var(--primary)] hover:underline">前往 Google AI Studio 获取 Key ↗</a>
        </div>
        <div class="space-y-1">
          <label class="text-[11px] text-[var(--muted-foreground)] block">Gemini API Key（仅存于本机浏览器 localStorage，直连 Gemini API）</label>
          <div class="flex gap-1.5">
            <input id="ai-input-key" type="password" autocomplete="off" placeholder="粘贴你的 Gemini API Key (AIza...)" class="flex-1 h-8 text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)] focus:outline-none focus:border-[var(--primary)] font-mono" />
            <button id="ai-btn-toggle-key" type="button" class="h-8 px-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)] text-[11px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">显示</button>
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--muted-foreground)] block">模型选择</label>
            <select id="ai-select-model" class="w-full h-8 text-xs px-2 rounded-lg border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)]">
              <option value="gemini-helium">gemini-helium（推荐 · 快速均衡）</option>
              <option value="gemini-4-neon">gemini-4-neon（旗舰深度分析）</option>
              <option value="gemini-4-carbon">gemini-4-carbon（最强深度推理）</option>
              <option value="gemini-3.5-flash-lite">gemini-3.5-flash-lite（极速轻量）</option>
            </select>
          </div>
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--muted-foreground)] block">API 地址（可选，留空直连官方）</label>
            <input id="ai-input-base" type="text" placeholder="https://generativelanguage.googleapis.com" class="w-full h-8 text-xs px-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)] focus:outline-none focus:border-[var(--primary)] font-mono" />
          </div>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
          <label class="inline-flex items-center gap-1.5 text-[11px] text-[var(--muted-foreground)] cursor-pointer select-none" title="开启后 Gemini 可实时调用 Google 搜索核查最新公告、新闻与行业动态">
            <input id="ai-chk-search" type="checkbox" class="accent-[var(--primary)]" />
            <span>启用 Google 联网检索（附来源引用）</span>
          </label>
          <div class="flex items-center gap-1.5">
            <button id="ai-btn-test" type="button" class="h-7 px-2.5 rounded-lg border border-[var(--border)] bg-[var(--card)] hover:border-[var(--primary)] text-[11px] font-medium cursor-pointer">测试连接</button>
            <button id="ai-btn-save" type="button" class="h-7 px-3 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)] text-[11px] font-semibold cursor-pointer">保存配置</button>
          </div>
        </div>
        <div id="ai-settings-status" class="hidden text-[11px] px-2.5 py-1.5 rounded-lg"></div>
      </div>

      <div id="ai-messages" class="flex-1 overflow-y-auto px-4 py-4 space-y-3.5 text-xs"></div>

      <div id="ai-quick-prompts" class="px-4 py-2 border-t border-[var(--border)] bg-[var(--background)] flex flex-wrap gap-1.5 shrink-0"></div>

      <div class="p-3 border-t border-[var(--border)] bg-[var(--card)] space-y-2 shrink-0">
        <div class="flex items-end gap-2">
          <textarea id="ai-input" rows="2" placeholder="问任何关于数据来源、评分口径、榜单对比或某家公司的问题...（Enter 发送，Shift+Enter 换行）" class="flex-1 resize-none text-xs px-3 py-2 rounded-xl border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] placeholder:text-[var(--placeholder)] focus:outline-none focus:border-[var(--primary)] max-h-32"></textarea>
          <button id="ai-btn-send" class="h-9 px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold cursor-pointer hover:opacity-95 shrink-0">发送</button>
          <button id="ai-btn-stop" class="hidden h-9 px-3 rounded-xl border border-[var(--error)] text-[var(--error)] bg-[var(--background)] text-xs font-semibold cursor-pointer shrink-0">停止</button>
        </div>
        <div class="flex items-center justify-between text-[11px] text-[var(--muted-foreground)]">
          <span>输入任意股票代码/名称（如 000807、中海油、AAPL）将自动注入完整数据</span>
          <span id="ai-status-text" class="tabular-nums"></span>
        </div>
      </div>
    </aside>
  </div>
"""

ASSISTANT_SCRIPT = r"""
    /* ==================== Gemini Research Assistant ==================== */
    const AI_STORAGE_KEY = 'sr-gemini-assistant-cfg-v1';
    const AI_DEFAULT_BASE = 'https://generativelanguage.googleapis.com';
    const AI_MODELS = new Set(['gemini-helium', 'gemini-4-neon', 'gemini-4-carbon', 'gemini-3.5-flash-lite']);

    function loadAiConfig() {
      const def = { apiKey: '', model: 'gemini-helium', baseUrl: '', useSearch: true };
      try {
        const raw = localStorage.getItem(AI_STORAGE_KEY);
        if (!raw) return def;
        const parsed = JSON.parse(raw);
        return {
          apiKey: typeof parsed.apiKey === 'string' ? parsed.apiKey : '',
          model: AI_MODELS.has(parsed.model) ? parsed.model : 'gemini-helium',
          baseUrl: typeof parsed.baseUrl === 'string' ? parsed.baseUrl : '',
          useSearch: parsed.useSearch !== false,
        };
      } catch (_) {
        return def;
      }
    }

    function saveAiConfig(cfg) {
      try { localStorage.setItem(AI_STORAGE_KEY, JSON.stringify(cfg)); } catch (_) {}
    }

    const aiCfg = loadAiConfig();
    const aiState = {
      open: false,
      settingsOpen: false,
      pinnedStock: null,
      messages: [],
      prevInteractionId: null,
      lastContextSig: '',
      streaming: false,
      abortCtrl: null,
    };

    function getAiBaseUrl() {
      const raw = (aiCfg.baseUrl || '').trim().replace(/\/+$/, '');
      return raw || AI_DEFAULT_BASE;
    }

    function renderMd(md) {
      if (!md) return '';
      const rawEsc = esc(md);
      const blocks = [];
      let text = rawEsc.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
        const id = blocks.length;
        blocks.push(`<pre><code>${code.replace(/\n$/, '')}</code></pre>`);
        return `\u0000BLOCK${id}\u0000`;
      });

      const inline = s => s
        .replace(/`([^`\n]+)`/g, '<code>$1</code>')
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
        .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\*([^*\n]+)\*/g, '<em>$1</em>');

      const lines = text.split('\n');
      const out = [];
      let i = 0;
      while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();
        if (!trimmed) { i++; continue; }
        const bMatch = trimmed.match(/^\u0000BLOCK(\d+)\u0000$/);
        if (bMatch) { out.push(blocks[Number(bMatch[1])]); i++; continue; }
        if (/^---+$/.test(trimmed)) { out.push('<hr/>'); i++; continue; }
        const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (hMatch) {
          const lvl = hMatch[1].length;
          out.push(`<h${lvl}>${inline(hMatch[2])}</h${lvl}>`);
          i++; continue;
        }
        // Markdown table
        if (trimmed.includes('|') && i + 1 < lines.length && /^\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1].trim())) {
          const parseRow = r => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => inline(c.trim()));
          const hdrCells = parseRow(line);
          i += 2;
          const bodyRows = [];
          while (i < lines.length && lines[i].trim().includes('|')) {
            bodyRows.push(parseRow(lines[i]));
            i++;
          }
          out.push(`<table><thead><tr>${hdrCells.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${bodyRows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
          continue;
        }
        // Blockquote
        if (trimmed.startsWith('&gt;')) {
          const qLines = [];
          while (i < lines.length && lines[i].trim().startsWith('&gt;')) {
            qLines.push(inline(lines[i].trim().replace(/^&gt;\s?/, '')));
            i++;
          }
          out.push(`<blockquote>${qLines.join('<br/>')}</blockquote>`);
          continue;
        }
        // Unordered list
        if (/^[-*+]\s+/.test(trimmed)) {
          const items = [];
          while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
            items.push(`<li>${inline(lines[i].trim().replace(/^[-*+]\s+/, ''))}</li>`);
            i++;
          }
          out.push(`<ul>${items.join('')}</ul>`);
          continue;
        }
        // Ordered list
        if (/^\d+\.\s+/.test(trimmed)) {
          const items = [];
          while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
            items.push(`<li>${inline(lines[i].trim().replace(/^\d+\.\s+/, ''))}</li>`);
            i++;
          }
          out.push(`<ol>${items.join('')}</ol>`);
          continue;
        }
        // Paragraph
        const pLines = [];
        while (i < lines.length) {
          const t = lines[i].trim();
          if (!t || /^#{1,4}\s/.test(t) || /^[-*+]\s+/.test(t) || /^\d+\.\s+/.test(t) || t.startsWith('&gt;') || /^---+$/.test(t) || /^\u0000BLOCK\d+\u0000$/.test(t) || (t.includes('|') && i + 1 < lines.length && /^\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1].trim()))) break;
          pLines.push(inline(t));
          i++;
        }
        if (pLines.length) out.push(`<p>${pLines.join('<br/>')}</p>`);
      }
      return out.join('');
    }

    function buildSystemInstruction() {
      const m = RAW.macro, st = RAW.stats;
      const presetLines = Object.entries(PRESETS).map(([k, p]) =>
        `- ${p.label} (${k}): 回报${p.weights.return_quality}% / 现金流${p.weights.cashflow}% / 负债${p.weights.balance_sheet}% / 历史分红${p.weights.dividend_history}% / 经营天花板${p.weights.growth_ceiling}%`
      ).join('\n');
      return `你是「A股 · 港股 · 美股股东回报分析系统」的内置专业投研与数据溯源助手（由 Gemini 驱动）。
你的核心职责是回答用户关于本页面数据来源、指标计算口径、评分体系、税务规则、榜单对比以及任意标的深度基本面的问题。

【系统与数据来源全貌】
- 数据快照日期：${RAW.run_date}（生成于 ${RAW.generated_at_hk || RAW.run_date}）；滚动 TTM 除息窗口：${RAW.ttm_window || '近365天'}。
- 自动更新机制：GitHub Actions 每周六 UTC 02:00（北京时间周六 10:00）全自动免 API Key 抓取公开数据并重新发布 GitHub Pages。
- 宏观定价锚点来源：中债 10Y 收益率 ${m.cn_10y_yield.toFixed(2)}%（截至 ${m.cn_10y_date}，A股 2× 严选门槛 ${m.cn_10y_double.toFixed(2)}%）、美债 10Y 收益率 ${m.us_10y_yield.toFixed(2)}%（截至 ${m.us_10y_date}，港股中/美混合锚 ${m.hk_blended_anchor.toFixed(2)}%），参考汇率 1 CNY = ${m.cny_to_hkd.toFixed(4)} HKD、1 USD = ${m.usd_to_hkd.toFixed(4)} HKD（来源：东方财富宏观债券与汇率接口）。
- A股数据源与覆盖（活跃池 ${st.a_universe} 只、超 2× 中债 ${st.a_qualified_2x_cgb} 只、深度体检 ${st.a_deep_analyzed} 只，其中央企 ${st.a_soe_count || 0} 只；门槛：市值≥50亿且日成交≥1000万）：
  1) 实时行情与估值：东方财富沪深京全市场行情；
  2) TTM 股息率：东方财富除权除息明细（RPT_SHAREBONUS_DET），按近 365 天实际除息日累加每股现金分红（自动识别特别分红并拆分常态化回报）；5 年历史回报分位按不复权股价对比历史派息；
  3) TTM 与 10 年回购注销：东方财富回购明细（RPTA_WEB_GETHGLIST_NEW），严格剔除股权激励/员工持股回购，仅计入明确用于“注销减资”的真回购（混合用途按 50% 折算）；10 年总股本变动取自 RPT_F10_EH_EQUITY 并经送转股复权；
  4) 财报、股东与主营：东方财富 F10 财报三表、最新单季与滚动 TTM 营收/净利增长、主营业务构成（RPT_F10_FN_MAINOP）、实际控制人与第一大实体股东持股比例。
- 港股数据源与覆盖（全部港股主板 ≥30亿港元共 ${st.hk_all_universe || st.hk_universe} 只，深度体检 ${st.hk_all_deep_analyzed || st.hk_deep_analyzed} 只；港股通 ≥50亿港元共 ${st.hk_universe} 只；港股央企 ${st.hk_soe_count || 0} 只；含二次上市及 -SS 商业信托，剔除 REITs）：
  1) 实时行情、港股通标识与除息明细：东方财富港股数据中心；
  2) 港股双税务通道：香港账户（H股/红筹股息税 10%，香港本地/境外企业 0%）vs 港股通个人（H股/本地 20%，红筹 28%）；净缩股回购两通道均为 0% 税；
  3) 港股 TTM 与 10 年回购：联交所披露回购记录（RPT_HK_BUYBACK）+ 现金流量表回购现金补充，并对照拆股复权后真实总股本缩减率核验（剔除增发/期权稀释）。
- 美股数据源与覆盖（NYSE/NASDAQ/AMEX 市值≥$50亿共 ${st.us_universe || 0} 只，深度体检 ${st.us_deep_analyzed || 0} 只）：
  1) 标的池与行情：Nasdaq Screener + 东方财富美股 F10；
  2) 美股双税务通道：W-8BEN（中国税务居民协定 10%）vs 标准/港户（30%），爱尔兰/英国等非美注册公司按对应源税率；净缩股回购 0% 税；
  3) 扣 SBC 真实净缩股回购：现金流量表回购金额与 RPT_US10_INFO_EQUITY 拆股复权后总股本真实缩减率取保守值，自动剔除 SBC 股权激励稀释与 mREIT 债券回购噪声。

【核心评分与口径规则】
- 五维百分制评分预设权重：
${presetLines}
- 实业 vs 金融双轨体检：非金融实业重点考察平滑 FCF 覆盖倍数（3年均FCF与TTM FCF综合对比派息+回购支出）、3年净现比、有息负债率与现金/短债；金融股（银行/保险/券商/金租等）切换至金融分轨，考察 3 年均 ROE、核心一级资本充足率、不良贷款率与拨备覆盖率。
- 评级与风控：S 级（≥85 核心底仓）、A 级（75–84 优选）、B 级（65–74 周期/博弈）、C 级（<65 预警）；触发风控红灯（如 FCF 覆盖不足、分红率透支、高有息负债、近年大幅降派息等）将在总分中直接扣分并列明扣分细项。
- 10 年+TTM 回购注销比例：占缩股前股本 = 累计注销(净缩)股数 ÷ (当前总股本 + 累计注销股数)，避免高比例缩股公司超过 100%。
- 央企回报 Top 20 专榜：仅筛选实控人属国务院国资委/财政部/中央汇金/中投等中央级机构的企业，支持「按股东回报 Top 20」与「按综合打分 Top 20」切换，港股央企支持香港账户 / 港股通个人 / 税前口径切换。

【回答要求】
1. 严格以本轮注入的页面实时数据与上述口径为准，引用具体公司数据时注明市场、代码、税务通道及精确数值，切勿臆造页面未提供的数据。
2. 如开启了联网搜索且用户问及最新公告、财报事件、行业新闻或估值背景，请明确区分「看板快照数据（${RAW.run_date}）」与「联网检索信息」。
3. 输出结构清晰、重点突出、简洁专业（中文 Markdown，多公司对比优先用紧凑表格）。
4. 若涉及具体标的评价，末尾用一句话客观提示“以上基于公开历史数据与量化模型整理，不构成投资建议”。`;
    }

    function packStockBrief(s, rank) {
      const m = calcMetrics(s);
      const u = s.market === 'US' ? '亿美元' : (s.market === 'HK' ? '亿港元' : '亿元');
      return {
        rank,
        market: s.market,
        code: s.market === 'HK' ? s.code + '.HK' : s.code,
        name: s.name,
        industry: s.industry,
        mcap: `${s.mcap_yi}${u}`,
        own_type: s.own_type,
        controller: s.controller,
        top_holder: `${s.top_holder || '-'}(${s.top_holder_pct !== null ? s.top_holder_pct + '%' : '-'})`,
        is_stock_connect: s.market === 'HK' ? s.is_sc : undefined,
        grade_score: `${m.grade}(${m.score})`,
        return_current_pct: m.totalR,
        div_pct: m.divY,
        buyback_pct: m.bbY,
        hk_vs_sc: s.market === 'HK' ? `港户${s.sr_primary}% / 港股通${s.is_sc ? s.sr_sc + '%' : '非港股通'} / 税前${s.sr_pretax}%` : undefined,
        us_tax: s.market === 'US' ? `W8-${s.hk_tax}%:${s.sr_primary}% / 标准${s.sc_tax}%:${s.sr_sc}%` : undefined,
        payout_annual_ttm: `${s.payout ?? '-'}% / ${s.payout_ttm ?? '-'}%`,
        cf: s.is_financial ? `金融 ROE ${s.roe ?? '-'}%` : `FCF覆盖 ${s.fcf_cov ?? '-'}x`,
        debt: s.is_financial ? `不良 ${s.fm.npl ?? '-'}% 拨备 ${s.fm.prov ?? '-'}%` : `有息债 ${s.idebt ?? '-'}% 总负 ${s.debt_asset ?? '-'}%`,
        margin_growth: `毛${s.gm ?? '-'}% 净${s.nm ?? '-'}% TTM营${s.ttm_rev_yoy ?? '-'}% 利${s.ttm_np_yoy ?? '-'}%`,
        div_10y_yrs: `${s.div_yrs_10}/10年`,
        bb_10y: s.bb_tot_amt > 0 ? `累计${fmtBbAmt(s.bb_tot_amt, s.market)} / ${fmtShares(s.bb_tot_sh)} (占缩股前${s.cancel_pct_10y}%)` : '无注销回购',
        quadrant: s.quadrant,
        red_flags: s.flags.map(f => `${f.label}(-${f.penalty})`),
      };
    }

    function packStockFull(s) {
      const m = calcMetrics(s);
      const u = s.market === 'US' ? '亿美元' : (s.market === 'HK' ? '亿港元' : '亿元');
      const pxU = s.market === 'US' ? 'USD' : (s.market === 'HK' ? 'HKD' : 'RMB');
      // Check A+H sibling if applicable
      let ahSibling = null;
      if (s.market === 'A' || s.market === 'HK') {
        const otherPool = s.market === 'A' ? HK_POOL : A_POOL;
        const cleanName = n => n.replace(/电力股份|石油化工股份|石油股份|集团|股份|有限公司/g, '').trim();
        const me = cleanName(s.name);
        const sib = otherPool.find(x => x.name === s.name || (me.length >= 3 && (cleanName(x.name) === me || x.name.includes(me) || s.name.includes(cleanName(x.name)))));
        if (sib) {
          ahSibling = {
            market: sib.market, code: sib.code, name: sib.name, price: sib.price,
            sr_primary: sib.sr_primary, sr_sc: sib.sr_sc, grade_score: `${calcMetrics(sib).grade}(${calcMetrics(sib).score})`,
          };
        }
      }
      return {
        market: s.market,
        code: s.market === 'HK' ? s.code + '.HK' : s.code,
        name: s.name,
        industry: s.industry,
        price: `${s.price} ${pxU}`,
        market_cap: `${s.mcap_yi}${u}`,
        pe_ttm: s.pe_ttm,
        pb: s.pb,
        report_date: s.report_date,
        is_financial: s.is_financial,
        is_stock_connect_or_common: s.is_sc,
        ownership: { type: s.own_type, controller: s.controller, top_holder: s.top_holder, top_holder_pct: s.top_holder_pct, holder_date: s.holder_date },
        profile: s.profile,
        revenue_segments: s.rev_segs,
        revenue_segments_period: s.rev_segs_period,
        margins_growth: { gross_margin: s.gm, net_margin: s.nm, latest_q: s.q_label, q_rev_yoy: s.q_rev_yoy, q_np_yoy: s.q_np_yoy, ttm_rev_yoy: s.ttm_rev_yoy, ttm_np_yoy: s.ttm_np_yoy, rev_cagr_5y: s.rev_cagr, np_cagr_5y: s.np_cagr },
        score: { preset: PRESETS[state.preset].label, grade: m.grade, total: m.score, subscores: m.subs, penalty: s.penalty, quadrant: s.quadrant, ceiling_note: s.ceiling_note, flags: s.flags },
        returns: {
          current_channel_total: m.totalR, current_div: m.divY, buyback_yield: m.bbY,
          sr_primary: s.sr_primary, sr_regular: s.sr_regular, sr_sc: s.sr_sc, sr_pretax: s.sr_pretax,
          div_pretax: s.div_yield, div_hk_or_cn: s.div_hk, div_sc_or_std: s.div_sc, special_div: s.special_div,
          tax_label: s.tax_label, hk_tax_pct: s.hk_tax, sc_tax_pct: s.sc_tax, hist_5y_pct: s.hist_pct,
          payout_annual: s.payout, payout_ttm: s.payout_ttm,
          extra_note: s.extra_note, hk_bb_note: s.hk_bb_note,
        },
        dividends_10y: {
          years_paid_10y: s.div_yrs_10, cuts_5y: s.div_cuts, dps_cagr_5y: s.dps_cagr, dps_cagr_10y: s.dps_cagr_10,
          ttm_dps: s.ttm_dps, annual_dps: s.div_10y,
        },
        buyback_10y: {
          basis: s.bb_basis, total_amt: fmtBbAmt(s.bb_tot_amt, s.market), total_shares: fmtShares(s.bb_tot_sh),
          ttm_amt: fmtBbAmt(s.ttm_bb_amt, s.market), ttm_shares: fmtShares(s.ttm_bb_sh),
          cancel_pct_of_pre_base: s.cancel_pct_10y, shares_chg_10y_pct: s.sh_chg_10y,
          buyback_years_10y: s.bb_yrs_10, excluded_non_cancel_amt_yi: s.bb_other_amt,
          yearly: s.bb_10y.filter(x => x.amt > 0 || x.shares > 0),
        },
        cashflow_balance: {
          fcf_coverage: s.fcf_cov, ocf_yi: s.ocf_b, fcf_ttm_yi: s.fcf_b, fcf_3y_avg_yi: s.fcf_3y_b, capex_yi: s.capex_b,
          ocf_np_3y: s.ocf_np, interest_debt_ratio: s.idebt, debt_asset_ratio: s.debt_asset, net_debt_eq: s.net_debt_eq,
          cash_to_short_debt: s.cash_sd, roic: s.roic, roe: s.roe, fcf_history: s.fcf_hist, fin_metrics: s.fm,
        },
        ah_counterpart: ahSibling,
      };
    }

    function findMentionedStocks(query) {
      if (!query || query.length < 2) return [];
      const qRaw = query.trim();
      const qUpper = qRaw.toUpperCase();
      const matches = [];
      const seen = new Set();
      const add = s => {
        const k = `${s.market}:${s.code}`;
        if (!seen.has(k) && matches.length < 6) { seen.add(k); matches.push(s); }
      };
      const allPools = [A_POOL, HK_POOL, US_POOL];
      // Pass 1: exact stock code matches (6-digit A, 5-digit HK, uppercase US ticker)
      const tokens = qUpper.match(/[A-Z0-9.]{2,10}/g) || [];
      const tokenSet = new Set(tokens.map(t => t.replace(/\.HK$/, '')));
      for (const pool of allPools) {
        for (const s of pool) {
          if (tokenSet.has(s.code.toUpperCase()) || (s.market === 'HK' && tokenSet.has(s.code.replace(/^0+/, '')) && s.code.replace(/^0+/, '').length >= 3)) {
            add(s);
          }
        }
      }
      // Pass 2: company name substring match across all 3 pools
      for (const pool of allPools) {
        for (const s of pool) {
          if (matches.length >= 6) break;
          const nm = s.name;
          if (nm.length >= 2 && qRaw.includes(nm)) { add(s); continue; }
          const shortNm = nm.replace(/电力股份|石油化工股份|石油股份|股份有限公司|股份|集团|控股|-W|-SW|-S|-B/g, '').trim();
          if (shortNm.length >= 2 && qRaw.includes(shortNm)) add(s);
        }
      }
      return matches;
    }

    function buildLiveContext(userQuery) {
      const tabObj = TABS.find(t => t.id === state.tab) || TABS[0];
      const isHK = state.tab.startsWith('hk_'), isUS = state.tab.startsWith('us_'), isSOE = state.tab === 'a_soe' || state.tab === 'hk_soe';
      const ctx = {
        active_tab: { id: state.tab, label: tabObj.label, description: tabObj.desc() },
        active_controls: {
          preset: PRESETS[state.preset].label,
          tax_channel: isHK ? chObj().label : (isUS ? usChObj().label : 'A股免/常规口径'),
          soe_rank_mode: isSOE ? soeRankObj().label : undefined,
          filters: {
            search: state.search || undefined,
            ownership: (!isSOE && state.ownership !== 'ALL') ? state.ownership : undefined,
            mcap_min_yi: state.mcap || undefined,
            grade: state.grade !== 'ALL' ? state.grade : undefined,
            quadrant: state.quadrant !== 'ALL' ? state.quadrant : undefined,
            sector: state.sector !== 'ALL' ? state.sector : undefined,
            clean_only: state.cleanOnly || undefined,
            non_sc_only: state.nonScOnly || undefined,
          },
        },
        macro_and_stats: { macro: RAW.macro, stats: RAW.stats, run_date: RAW.run_date, ttm_window: RAW.ttm_window },
      };

      if (aiState.pinnedStock) {
        ctx.pinned_stock_full_detail = packStockFull(aiState.pinnedStock);
      }
      if (state.tab !== 'radar') {
        const { filtered, fullCount } = getRows();
        ctx.current_view_summary = { displayed_count: filtered.length, pool_count: fullCount };
        ctx.current_view_rows = filtered.slice(0, 25).map(({ s, rank }) => packStockBrief(s, rank));
      } else {
        ctx.weekly_diff_summary = RAW.weekly_diff || {};
      }

      const mentioned = findMentionedStocks(userQuery).filter(s => !aiState.pinnedStock || s.market !== aiState.pinnedStock.market || s.code !== aiState.pinnedStock.code);
      if (mentioned.length) {
        ctx.mentioned_stocks_full_detail = mentioned.map(s => packStockFull(s));
      }
      return ctx;
    }

    function getQuickPrompts() {
      if (aiState.pinnedStock) {
        const s = aiState.pinnedStock;
        return [
          `详细解读 ${s.name} 的股东回报数据来源、分红与回购含金量`,
          `分析 ${s.name} 过去10年的分红和回购注销轨迹，现金流安全吗？`,
          `${s.name} 有哪些风控红灯或潜在风险？结合最新公开信息评估`,
          `把 ${s.name} 与当前榜单头部标的做横向对比`,
        ];
      }
      if (state.tab === 'a_soe' || state.tab === 'hk_soe') {
        return [
          '央企回报 Top 20 的筛选与数据来源口径是什么？',
          '对比当前央企 Top 20 中高回报但低评分与 S/A 级高分标的，怎么选？',
          '哪些央企既有高股息又在持续真回购注销？',
          '帮我对比 A股央企 Top 20 和 港股央企 Top 20 的税后性价比',
        ];
      }
      if (state.tab.startsWith('hk_')) {
        return [
          '页面上港股的香港账户与港股通红利税、净回购分别是怎么算的？',
          '总结当前港股榜单最值得关注的 5 只高分高回报标的及理由',
          '当前榜单里哪些港股红筹/H股的港股通税耗最大？',
          '排查当前榜单中高回报但触发风控红灯的公司',
        ];
      }
      if (state.tab.startsWith('us_')) {
        return [
          '美股的 W-8BEN 10% 税率和扣 SBC 净缩股回购是如何核算的？',
          '总结当前美股榜单中 10 年回购缩股力度最强的代表公司',
          '对比当前美股高股息股与强回购科技/金融蓝筹的回报质量',
          '排查当前美股榜单的风险红灯与高分红率隐患',
        ];
      }
      return [
        '页面上各项数据（股息、真注销回购、分红率、10年回购）来自哪里、怎么计算？',
        '总结当前榜单 Top 20 的核心特征，挑出最稳健的 S/A 级核心底仓',
        '当前榜单有哪些高回报标的触发了风控红灯，风险点在哪？',
        '解释五维评分体系与金融/实业双轨考核的区别',
      ];
    }

    function updateAiChrome() {
      document.getElementById('ai-model-badge').textContent = aiCfg.model;
      const dot = document.getElementById('ai-key-dot');
      if (aiCfg.apiKey) {
        dot.style.background = 'var(--success)';
        dot.title = '已配置 Gemini API Key（仅存于本机浏览器）';
      } else {
        dot.style.background = 'var(--warning)';
        dot.title = '尚未配置 Gemini API Key，点击「设置」填入';
      }
      const tabObj = TABS.find(t => t.id === state.tab) || TABS[0];
      const pinChip = aiState.pinnedStock
        ? `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md pill-info font-medium">聚焦：${esc(aiState.pinnedStock.name)} (${aiState.pinnedStock.market === 'HK' ? aiState.pinnedStock.code + '.HK' : aiState.pinnedStock.code}) <button id="ai-unpin" class="hover:text-[var(--error)] cursor-pointer ml-0.5" title="取消聚焦该个股">✕</button></span>`
        : '';
      const searchTag = aiCfg.useSearch ? '<span class="px-1.5 py-0.5 rounded pill-good">🌐 联网检索已开</span>' : '<span class="px-1.5 py-0.5 rounded pill-muted">仅看板数据</span>';
      document.getElementById('ai-context-bar').innerHTML = `
        <div class="flex flex-wrap items-center gap-1.5 min-w-0">
          <span class="text-[var(--muted-foreground)]">上下文：</span>
          <span class="px-2 py-0.5 rounded-md pill-muted font-medium truncate max-w-[200px]">${esc(tabObj.label)}</span>
          ${pinChip}
        </div>
        <div class="shrink-0">${searchTag}</div>`;
      const unpinBtn = document.getElementById('ai-unpin');
      if (unpinBtn) unpinBtn.onclick = () => { aiState.pinnedStock = null; updateAiChrome(); };

      const qpEl = document.getElementById('ai-quick-prompts');
      if (!aiState.messages.length || aiState.pinnedStock) {
        qpEl.classList.remove('hidden');
        qpEl.innerHTML = getQuickPrompts().map((q, idx) =>
          `<button data-qidx="${idx}" class="text-[11px] px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)] hover:border-[var(--primary)] hover:text-[var(--primary)] cursor-pointer text-left transition">${esc(q)}</button>`
        ).join('');
        const qs = getQuickPrompts();
        qpEl.querySelectorAll('button[data-qidx]').forEach(b => b.onclick = () => sendAiMessage(qs[Number(b.dataset.qidx)]));
      } else {
        qpEl.classList.add('hidden');
      }
    }

    function renderAiMessages() {
      const box = document.getElementById('ai-messages');
      if (!aiState.messages.length) {
        const keyHint = aiCfg.apiKey
          ? '已就绪，可直接点击下方快捷问题，或输入任何关于数据来源、指标口径、榜单对比或某家公司的问题。'
          : '首次使用请先在上方填入你的 <b>Gemini API Key</b>（仅保存在你当前浏览器本地，直接请求 Google Gemini API，不会上传至任何服务器）。';
        box.innerHTML = `
          <div class="p-4 rounded-2xl bg-[var(--background)] border border-[var(--border)] space-y-2.5">
            <div class="font-semibold text-[var(--foreground)] text-sm">欢迎使用 Gemini 投研与数据溯源助手</div>
            <div class="text-[var(--muted-foreground)] leading-relaxed">${keyHint}</div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1 text-[11px]">
              <div class="p-2.5 rounded-xl bg-[var(--card)] border border-[var(--border)]"><b class="text-[var(--primary)]">数据溯源与口径解释</b><div class="text-[var(--muted-foreground)] mt-0.5">解释任意指标的数据来源、红利税率、扣SBC回购与五维评分公式</div></div>
              <div class="p-2.5 rounded-xl bg-[var(--card)] border border-[var(--border)]"><b class="text-[var(--primary)]">全池 830+ 公司即时问答</b><div class="text-[var(--muted-foreground)] mt-0.5">自动识别 A/H/美股代码名称与 A+H 对照，并支持 Google 联网核查最新动态</div></div>
            </div>
          </div>`;
        return;
      }
      box.innerHTML = aiState.messages.map((m, idx) => {
        if (m.role === 'user') {
          return `<div class="flex justify-end"><div class="max-w-[88%] px-3.5 py-2.5 rounded-2xl rounded-tr-sm bg-[var(--primary)] text-[var(--primary-foreground)] leading-relaxed whitespace-pre-wrap">${esc(m.text)}</div></div>`;
        }
        const statusHtml = m.streaming
          ? `<div class="flex items-center gap-1.5 text-[11px] text-[var(--muted-foreground)] mb-1.5"><span class="ai-pulse"></span><span>${esc(m.status || 'Gemini 正在思考...')}</span></div>`
          : '';
        const errHtml = m.error
          ? `<div class="p-2.5 rounded-xl border text-[var(--error)] bg-[var(--card)]" style="border-color:color-mix(in srgb,var(--error) 45%,transparent)">${esc(m.error)}</div>`
          : '';
        const bodyHtml = m.text ? `<div class="ai-md text-[var(--foreground)]">${renderMd(m.text)}</div>` : (!m.error && m.streaming ? '' : '');
        const cites = (m.citations || []);
        const citeHtml = cites.length
          ? `<div class="mt-2.5 pt-2 border-t border-[var(--border)] space-y-1">
              <div class="text-[11px] font-medium text-[var(--muted-foreground)]">🌐 联网参考来源 (${cites.length})</div>
              <div class="flex flex-wrap gap-1.5">${cites.slice(0, 8).map((c, ci) => `<a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer" class="text-[11px] px-2 py-0.5 rounded-md border border-[var(--border)] bg-[var(--card)] text-[var(--primary)] hover:border-[var(--primary)] max-w-[230px] truncate" title="${esc(c.title || c.url)}">[${ci + 1}] ${esc(c.title || c.url)}</a>`).join('')}</div>
            </div>`
          : '';
        const metaParts = [];
        if (m.queries && m.queries.length) metaParts.push(`检索：${m.queries.slice(0, 2).join(' / ')}`);
        if (m.usage && m.usage.total_tokens) metaParts.push(`${m.usage.total_tokens} tokens`);
        const footHtml = !m.streaming && (m.text || metaParts.length)
          ? `<div class="mt-2 pt-1.5 border-t border-[var(--border)] flex items-center justify-between gap-2 text-[11px] text-[var(--muted-foreground)]">
              <span class="truncate">${esc(metaParts.join(' · '))}</span>
              ${m.text ? `<button data-copy="${idx}" class="hover:text-[var(--primary)] cursor-pointer shrink-0">复制</button>` : ''}
            </div>`
          : '';
        return `<div class="flex justify-start"><div class="w-full px-3.5 py-3 rounded-2xl rounded-tl-sm bg-[var(--background)] border border-[var(--border)]">${statusHtml}${bodyHtml}${errHtml}${citeHtml}${footHtml}</div></div>`;
      }).join('');
      box.querySelectorAll('button[data-copy]').forEach(btn => {
        btn.onclick = () => {
          const msg = aiState.messages[Number(btn.dataset.copy)];
          if (msg && msg.text && navigator.clipboard) {
            navigator.clipboard.writeText(msg.text).then(() => { btn.textContent = '已复制 ✓'; setTimeout(() => btn.textContent = '复制', 1500); });
          }
        };
      });
      box.scrollTop = box.scrollHeight;
    }

    function extractCitationsAndQueries(obj, citeMap, querySet) {
      if (!obj || typeof obj !== 'object') return;
      if (Array.isArray(obj)) { obj.forEach(x => extractCitationsAndQueries(x, citeMap, querySet)); return; }
      if (obj.type === 'url_citation' && obj.url && /^https?:\/\//i.test(obj.url)) {
        if (!citeMap.has(obj.url)) citeMap.set(obj.url, { url: obj.url, title: obj.title || obj.url.replace(/^https?:\/\//, '').split('/')[0] });
      }
      if (obj.url && typeof obj.url === 'string' && /^https?:\/\//i.test(obj.url) && (obj.title || obj.rendered_content)) {
        if (!citeMap.has(obj.url)) citeMap.set(obj.url, { url: obj.url, title: obj.title || obj.url.replace(/^https?:\/\//, '').split('/')[0] });
      }
      if (Array.isArray(obj.queries)) {
        obj.queries.forEach(q => { if (typeof q === 'string' && q.trim()) querySet.add(q.trim()); });
      }
      if (obj.annotations) extractCitationsAndQueries(obj.annotations, citeMap, querySet);
      if (obj.arguments) extractCitationsAndQueries(obj.arguments, citeMap, querySet);
      if (obj.result) extractCitationsAndQueries(obj.result, citeMap, querySet);
      if (obj.content) extractCitationsAndQueries(obj.content, citeMap, querySet);
      if (obj.steps) extractCitationsAndQueries(obj.steps, citeMap, querySet);
    }

    function formatGeminiError(status, rawText) {
      let msg = rawText || '';
      try {
        const j = JSON.parse(rawText);
        msg = j?.error?.message || j?.message || rawText;
      } catch (_) {}
      if (/location is not supported|FAILED_PRECONDITION/i.test(msg)) {
        return `Gemini API 地区限制（HTTP ${status}）：当前网络所在地区暂不支持直连官方 API。请开启代理/VPN，或在「⚙ 设置」中填写自定义中转 API 地址后重试。（原始信息：${msg}）`;
      }
      if (status === 401 || status === 403 || /API_KEY_INVALID|API key not valid/i.test(msg)) {
        return `API Key 无效或无权限（HTTP ${status}）：请在「⚙ 设置」中核对 Gemini API Key。（原始信息：${msg}）`;
      }
      if (status === 429 || /RESOURCE_EXHAUSTED|quota/i.test(msg)) {
        return `请求额度或频次超限（HTTP 429）：请稍后重试，或在「⚙ 设置」中切换为 gemini-helium / gemini-3.5-flash-lite。（原始信息：${msg}）`;
      }
      return `请求失败（HTTP ${status || '网络错误'}）：${msg || '无法连接到 Gemini API，请检查网络连接或自定义 API 地址。'}`;
    }

    async function postInteractions(body, signal) {
      const base = getAiBaseUrl();
      const headers = { 'Content-Type': 'application/json', 'x-goog-api-key': aiCfg.apiKey.trim() };
      let resp = await fetch(`${base}/v1/interactions`, { method: 'POST', headers, body: JSON.stringify(body), signal });
      if (resp.status === 404) {
        resp = await fetch(`${base}/v1beta/interactions`, { method: 'POST', headers, body: JSON.stringify(body), signal });
      }
      return resp;
    }

    async function streamGeminiTurn(userText, assistantMsg, forceStateless = false) {
      const ctx = buildLiveContext(userText);
      const ctxSig = JSON.stringify([state.tab, state.preset, state.hkChannel, state.usChannel, state.soeRank, aiState.pinnedStock?.market, aiState.pinnedStock?.code, (ctx.mentioned_stocks_full_detail || []).map(x => x.code)]);
      const needFullCtx = !aiState.prevInteractionId || forceStateless || ctxSig !== aiState.lastContextSig;

      let composedInput = userText;
      if (forceStateless && aiState.messages.length > 2) {
        const hist = aiState.messages.slice(-8, -2).filter(m => m.text).map(m => `${m.role === 'user' ? '用户' : '助手'}：${m.text.slice(0, 1200)}`).join('\n\n');
        composedInput = `[历史对话摘要]\n${hist}\n\n[当前页面实时数据快照 JSON]\n${JSON.stringify(ctx)}\n\n[用户当前问题]\n${userText}`;
      } else if (needFullCtx) {
        composedInput = `[当前页面实时数据快照 JSON]\n${JSON.stringify(ctx)}\n\n[用户问题]\n${userText}`;
      }

      const body = {
        model: aiCfg.model,
        input: composedInput,
        system_instruction: buildSystemInstruction(),
        stream: true,
        store: true,
      };
      if (aiState.prevInteractionId && !forceStateless) {
        body.previous_interaction_id = aiState.prevInteractionId;
      }
      if (aiCfg.useSearch) {
        body.tools = [{ type: 'google_search' }];
      }

      const resp = await postInteractions(body, aiState.abortCtrl.signal);
      if (!resp.ok) {
        const errTxt = await resp.text().catch(() => '');
        // If chained previous_interaction_id expired/rejected, auto-retry stateless once
        if (aiState.prevInteractionId && !forceStateless && (resp.status === 400 || resp.status === 404)) {
          aiState.prevInteractionId = null;
          return streamGeminiTurn(userText, assistantMsg, true);
        }
        throw new Error(formatGeminiError(resp.status, errTxt));
      }

      aiState.lastContextSig = ctxSig;
      const citeMap = new Map();
      const querySet = new Set();
      const contentType = resp.headers.get('content-type') || '';

      // Handle non-SSE JSON response defensively
      if (contentType.includes('application/json') && !contentType.includes('event-stream')) {
        const data = await resp.json();
        if (data.id) aiState.prevInteractionId = data.id;
        extractCitationsAndQueries(data, citeMap, querySet);
        const texts = [];
        for (const st of (data.steps || [])) {
          if (st.type === 'model_output') {
            for (const c of (st.content || [])) { if (c.type === 'text' && c.text) texts.push(c.text); }
          }
        }
        assistantMsg.text = texts.join('') || data.output_text || '';
        assistantMsg.citations = [...citeMap.values()];
        assistantMsg.queries = [...querySet];
        assistantMsg.usage = data.usage || null;
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      let lastPaint = 0;

      const processLine = rawLine => {
        const line = rawLine.trim();
        if (!line.startsWith('data:')) return;
        const payload = line.slice(5).trim();
        if (!payload || payload === '[DONE]') return;
        let ev;
        try { ev = JSON.parse(payload); } catch (_) { return; }

        if (ev.event_type === 'interaction.created' && ev.interaction?.id) {
          aiState.prevInteractionId = ev.interaction.id;
        } else if (ev.event_type === 'step.start') {
          const stType = ev.step?.type || '';
          if (stType === 'thought') assistantMsg.status = 'Gemini 正在深度分析...';
          else if (stType === 'google_search_call' || stType === 'google_search_result') assistantMsg.status = '正在通过 Google 联网检索...';
          else if (stType === 'model_output') assistantMsg.status = '正在生成回答...';
          extractCitationsAndQueries(ev.step, citeMap, querySet);
        } else if (ev.event_type === 'step.delta' && ev.delta) {
          if (ev.delta.type === 'text' && typeof ev.delta.text === 'string') {
            assistantMsg.text += ev.delta.text;
            assistantMsg.status = '正在生成回答...';
          }
          extractCitationsAndQueries(ev.delta, citeMap, querySet);
        } else if (ev.event_type === 'step.stop') {
          extractCitationsAndQueries(ev.step || ev, citeMap, querySet);
        } else if (ev.event_type === 'interaction.completed') {
          if (ev.interaction?.id) aiState.prevInteractionId = ev.interaction.id;
          if (ev.interaction?.usage) assistantMsg.usage = ev.interaction.usage;
          extractCitationsAndQueries(ev.interaction, citeMap, querySet);
        } else if (ev.event_type === 'error') {
          throw new Error(ev.error?.message || 'Gemini 流式响应返回错误');
        }
        assistantMsg.citations = [...citeMap.values()];
        assistantMsg.queries = [...querySet];
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n');
        buf = parts.pop() || '';
        for (const p of parts) processLine(p);
        const now = Date.now();
        if (now - lastPaint > 60) { renderAiMessages(); lastPaint = now; }
      }
      if (buf.trim()) processLine(buf);
    }

    async function sendAiMessage(presetText = null) {
      if (aiState.streaming) return;
      const inp = document.getElementById('ai-input');
      const text = (presetText !== null ? presetText : inp.value).trim();
      if (!text) return;
      if (!aiCfg.apiKey.trim()) {
        toggleAiSettings(true);
        setAiSettingsStatus('请先填入并保存 Gemini API Key 后再发起问询。', 'warn');
        document.getElementById('ai-input-key').focus();
        return;
      }
      if (presetText === null) inp.value = '';
      if (aiState.settingsOpen) toggleAiSettings(false);

      aiState.messages.push({ role: 'user', text });
      const assistantMsg = { role: 'assistant', text: '', streaming: true, status: '正在连接 Gemini...', citations: [], queries: [], usage: null, error: '' };
      aiState.messages.push(assistantMsg);
      aiState.streaming = true;
      aiState.abortCtrl = new AbortController();
      document.getElementById('ai-btn-send').classList.add('hidden');
      document.getElementById('ai-btn-stop').classList.remove('hidden');
      document.getElementById('ai-status-text').textContent = '生成中...';
      updateAiChrome();
      renderAiMessages();

      try {
        await streamGeminiTurn(text, assistantMsg, false);
        if (!assistantMsg.text && !assistantMsg.error) {
          assistantMsg.error = 'Gemini 未返回文本内容，请重试或尝试切换模型。';
        }
      } catch (err) {
        if (err && err.name === 'AbortError') {
          assistantMsg.text = assistantMsg.text ? (assistantMsg.text + '\n\n*（已手动停止生成）*') : '*（已停止生成）*';
        } else {
          assistantMsg.error = err?.message || formatGeminiError(0, String(err));
        }
      } finally {
        assistantMsg.streaming = false;
        aiState.streaming = false;
        aiState.abortCtrl = null;
        document.getElementById('ai-btn-send').classList.remove('hidden');
        document.getElementById('ai-btn-stop').classList.add('hidden');
        document.getElementById('ai-status-text').textContent = '';
        renderAiMessages();
      }
    }

    function setAiSettingsStatus(msg, kind = 'info') {
      const el = document.getElementById('ai-settings-status');
      el.classList.remove('hidden');
      el.className = `text-[11px] px-2.5 py-1.5 rounded-lg ${kind === 'ok' ? 'pill-good' : (kind === 'err' ? 'pill-warn' : 'pill-info')}`;
      el.textContent = msg;
    }

    function toggleAiSettings(force = null) {
      aiState.settingsOpen = force !== null ? force : !aiState.settingsOpen;
      document.getElementById('ai-settings-panel').classList.toggle('hidden', !aiState.settingsOpen);
      if (aiState.settingsOpen) {
        document.getElementById('ai-input-key').value = aiCfg.apiKey;
        document.getElementById('ai-select-model').value = aiCfg.model;
        document.getElementById('ai-input-base').value = aiCfg.baseUrl;
        document.getElementById('ai-chk-search').checked = aiCfg.useSearch;
      }
    }

    function syncAiFormToConfig() {
      const prevModel = aiCfg.model;
      aiCfg.apiKey = document.getElementById('ai-input-key').value.trim();
      aiCfg.model = document.getElementById('ai-select-model').value;
      aiCfg.baseUrl = document.getElementById('ai-input-base').value.trim();
      aiCfg.useSearch = document.getElementById('ai-chk-search').checked;
      if (aiCfg.model !== prevModel) aiState.prevInteractionId = null;
      saveAiConfig(aiCfg);
      updateAiChrome();
    }

    async function testAiConnection() {
      syncAiFormToConfig();
      if (!aiCfg.apiKey) { setAiSettingsStatus('请先填入 Gemini API Key。', 'err'); return; }
      setAiSettingsStatus(`正在测试连接 ${aiCfg.model}...`, 'info');
      try {
        const resp = await postInteractions({ model: aiCfg.model, input: 'Reply OK', store: false });
        if (!resp.ok) {
          const txt = await resp.text().catch(() => '');
          setAiSettingsStatus(formatGeminiError(resp.status, txt), 'err');
          return;
        }
        setAiSettingsStatus(`✓ 连接成功！模型 ${aiCfg.model} 可正常使用。`, 'ok');
      } catch (err) {
        setAiSettingsStatus(formatGeminiError(0, err?.message || String(err)), 'err');
      }
    }

    function openAssistant(stock = null) {
      if (stock) aiState.pinnedStock = stock;
      aiState.open = true;
      const dr = document.getElementById('ai-drawer');
      dr.classList.remove('hidden'); dr.classList.add('flex');
      if (!aiCfg.apiKey) toggleAiSettings(true);
      updateAiChrome();
      renderAiMessages();
      setTimeout(() => {
        const target = !aiCfg.apiKey ? document.getElementById('ai-input-key') : document.getElementById('ai-input');
        if (target) target.focus();
      }, 40);
    }

    function closeAssistant() {
      aiState.open = false;
      const dr = document.getElementById('ai-drawer');
      dr.classList.add('hidden'); dr.classList.remove('flex');
    }

    function clearAiChat() {
      if (aiState.abortCtrl) aiState.abortCtrl.abort();
      aiState.messages = [];
      aiState.prevInteractionId = null;
      aiState.lastContextSig = '';
      updateAiChrome();
      renderAiMessages();
    }

    (function initAiAssistant() {
      const fab = document.getElementById('btn-ai-fab');
      const hdrBtn = document.getElementById('btn-ai-open');
      if (fab) fab.onclick = () => openAssistant();
      if (hdrBtn) hdrBtn.onclick = () => openAssistant();
      document.getElementById('ai-btn-close').onclick = closeAssistant;
      document.getElementById('ai-backdrop').onclick = closeAssistant;
      document.getElementById('ai-btn-settings').onclick = () => toggleAiSettings();
      document.getElementById('ai-btn-clear').onclick = clearAiChat;
      document.getElementById('ai-btn-toggle-key').onclick = e => {
        const el = document.getElementById('ai-input-key');
        const show = el.type === 'password';
        el.type = show ? 'text' : 'password';
        e.target.textContent = show ? '隐藏' : '显示';
      };
      document.getElementById('ai-btn-save').onclick = () => {
        syncAiFormToConfig();
        setAiSettingsStatus(aiCfg.apiKey ? '✓ 配置已保存到本机浏览器。' : '已保存（尚未填入 API Key）。', aiCfg.apiKey ? 'ok' : 'info');
        if (aiCfg.apiKey) setTimeout(() => { toggleAiSettings(false); renderAiMessages(); }, 650);
      };
      document.getElementById('ai-btn-test').onclick = testAiConnection;
      document.getElementById('ai-btn-send').onclick = () => sendAiMessage();
      document.getElementById('ai-btn-stop').onclick = () => { if (aiState.abortCtrl) aiState.abortCtrl.abort(); };
      document.getElementById('ai-input').addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendAiMessage(); }
      });
      updateAiChrome();
      renderAiMessages();
    })();
"""
