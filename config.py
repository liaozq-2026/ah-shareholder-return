"""Configuration for A-Share & Hong Kong Shareholder Return Analysis System."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
HISTORY_DIR = DATA_DIR / "history"
OUTPUT_DIR = BASE_DIR / "output"
ARTIFACT_DASHBOARD_PATH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "a114f49b-4efe-4d32-b4b8-817dc46d8b5e/shareholder_return_dashboard.html"
)

# Ensure directories exist
for _d in (DATA_DIR, HISTORY_DIR, OUTPUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Universe & investability filters
A_SHARE_MIN_MCAP_RMB = 5_000_000_000      # 50 亿人民币 (剔除微盘流动性失真)
A_SHARE_MIN_TURNOVER_RMB = 10_000_000     # 日成交额 >= 1000 万元
A_SHARE_DEEP_CANDIDATES = 280             # 深度财务抓取候选数量 (覆盖全部高息 + 大市值达标蓝筹)
A_SHARE_TOP_N = 50

HK_MIN_MCAP_HKD = 5_000_000_000           # 50 亿港元 (港股通池内)
HK_MIN_PRICE_HKD = 0.50                   # 剔除仙股
HK_MIN_TURNOVER_HKD = 3_000_000           # 港股通日成交额 >= 300 万港元
HK_ALL_MIN_MCAP_HKD = 3_000_000_000       # 30 亿港元 (全部港股主板门槛，剔除微盘老千股)
HK_ALL_MIN_TURNOVER_HKD = 1_000_000       # 全部港股日成交额 >= 100 万港元 (百亿以上蓝筹放宽至 30 万防半日市误杀)
HK_DEEP_CANDIDATES = 210                  # 港股通深度财务抓取候选数量
HK_DEEP_CANDIDATES_NON_SC = 110           # 非港股通主板深度财务抓取候选数量
HK_TOP_N = 50

US_MIN_MCAP_USD = 5_000_000_000           # 50 亿美元 (聚焦流动美股中大盘蓝筹)
US_MIN_PRICE_USD = 2.0                    # 剔除低价股
US_MIN_DOLLAR_VOL_USD = 5_000_000         # 日成交额 >= 500 万美元
US_DEEP_CANDIDATES = 260                  # 深度财务抓取候选数量 (全市场高回报 + 大盘蓝筹高回报 + 强回购 + 头部大市值)
US_TOP_N = 50
SOE_TOP_N = 20

# Macro fallback defaults (overridden live on every run)
DEFAULT_CN_10Y_YIELD = 1.60               # %
DEFAULT_US_10Y_YIELD = 4.50               # %
DEFAULT_CNY_TO_HKD = 1.10
DEFAULT_USD_TO_HKD = 7.80

# Strategy weight presets (sum to 100)
WEIGHT_PRESETS = {
    "balanced": {
        "label": "均衡模式（默认）",
        "desc": "兼顾股东回报力度、现金流安全垫、5年分红基因与未来经营空间",
        "weights": {
            "return_quality": 25,
            "cashflow": 25,
            "balance_sheet": 15,
            "dividend_history": 15,
            "growth_ceiling": 20,
        },
    },
    "defensive": {
        "label": "极度防守（吃息养老）",
        "desc": "重仓自由现金流覆盖、低有息负债与近5年未降派息纪录",
        "weights": {
            "return_quality": 20,
            "cashflow": 30,
            "balance_sheet": 20,
            "dividend_history": 20,
            "growth_ceiling": 10,
        },
    },
    "growth_dividend": {
        "label": "红利成长（戴维斯双击）",
        "desc": "提高ROIC、营收盈利成长弹性、经营天花板与注销式回购权重",
        "weights": {
            "return_quality": 25,
            "cashflow": 20,
            "balance_sheet": 10,
            "dividend_history": 10,
            "growth_ceiling": 35,
        },
    },
}

# Known PRC-resident-enterprise Red-Chip stocks (红筹股，境外注册但认定为中国居民企业)
# Stock Connect personal dividend tax = 28% (10% enterprise withholding + 20% IIT, unless company bears the 10%)
# HK local broker account dividend tax = 10% (enterprise withholding)
PRC_RESIDENT_RED_CHIPS = {
    "00941": "中国移动",
    "00883": "中国海洋石油",
    "00762": "中国联通",
    "00836": "华润电力",
    "01109": "华润置地",
    "00291": "华润啤酒",
    "01193": "华润燃气",
    "01313": "华润建材科技",
    "03320": "华润医药",
    "01209": "华润万象生活",
    "00688": "中国海外发展",
    "03311": "中国建筑国际",
    "00267": "中信股份",
    "00144": "招商局港口",
    "00270": "粤海投资",
    "00135": "昆仑能源",
    "00392": "北京控股",
    "00363": "上海实业控股",
    "01199": "中远海运港口",
    "00517": "中远海运国际",
    "00966": "中国太平",
    "00257": "光大环境",
    "00165": "中国光大控股",
    "00151": "中国旺旺",
    "00817": "中国金茂",
    "00992": "联想集团",
    "00123": "越秀地产",
    "01052": "越秀交通基建",
    "00570": "中国中药",
    "00604": "深圳控股",
    "00152": "深圳国际",
    "00297": "中化化肥",
    "03808": "中国重汽",
    "00598": "中国外运",
}

# Hong Kong stock dividend tax table (buybacks are 0% in both channels)
# Tuple: (stock_connect_div_tax, hk_account_div_tax, tax_category_label)
HK_TAX_RULES = {
    "h_share": (0.20, 0.10, "H股(内地注册)"),
    "red_chip_prc": (0.28, 0.10, "红筹股(居民企业)"),
    "hk_non_prc": (0.20, 0.00, "港股本地/境外非红筹"),
}

# US-listed stock dividend withholding tax by domicile (buybacks are 0% for foreign investors)
# Tuple: (china_w8ben_div_tax, non_treaty_std_div_tax, label)
US_COUNTRY_TAX_RULES = {
    "United States": (0.10, 0.30, "美国本土(协定10%/标准30%)"),
    "United Kingdom": (0.00, 0.00, "英国ADR(0%股息税)"),
    "Hong Kong": (0.00, 0.00, "香港注册(0%股息税)"),
    "Singapore": (0.00, 0.00, "新加坡注册(0%股息税)"),
    "Cayman Islands": (0.00, 0.00, "开曼注册(0%股息税)"),
    "Bermuda": (0.00, 0.00, "百慕大注册(0%股息税)"),
    "Jersey": (0.00, 0.00, "泽西注册(0%股息税)"),
    "China": (0.10, 0.10, "中概ADR(10%预扣税)"),
    "Taiwan": (0.21, 0.21, "台湾ADR(21%预扣税)"),
    "Canada": (0.15, 0.15, "加拿大(15%预扣税)"),
    "Netherlands": (0.15, 0.15, "荷兰ADR(15%预扣税)"),
    "Japan": (0.153, 0.153, "日本ADR(15.3%预扣税)"),
    "Switzerland": (0.35, 0.35, "瑞士注册(35%预扣税)"),
    "Ireland": (0.25, 0.25, "爱尔兰注册(25%预扣税)"),
    "Germany": (0.264, 0.264, "德国ADR(26.4%预扣税)"),
    "France": (0.25, 0.25, "法国ADR(25%预扣税)"),
    "Denmark": (0.27, 0.27, "丹麦ADR(27%预扣税)"),
    "South Korea": (0.22, 0.22, "韩国ADR(22%预扣税)"),
    "Israel": (0.25, 0.25, "以色列(25%预扣税)"),
    "Brazil": (0.15, 0.15, "巴西ADR(15%预扣税)"),
    "Australia": (0.15, 0.15, "澳洲ADR(15%预扣税)"),
}

# Financial sector keywords (triggers dual-track Financial scoring model)
FINANCIAL_INDUSTRY_KEYWORDS = (
    "银行", "保险", "证券", "多元金融", "其他金融", "金融服务",
    "信托", "期货", "租赁", "资产管理", "投行", "消费金融", "资本市场",
    "Bank", "Insurance", "Financial", "Finance", "Investment Bankers",
)

# Cyclical industry keywords (for cyclical peak warning)
CYCLICAL_INDUSTRY_KEYWORDS = (
    "煤炭", "航运", "港口", "海运", "石油", "石化", "油气", "炼油",
    "有色", "钢铁", "化工", "化肥", "采掘", "贵金属", "建材", "水泥",
    "造纸", "养殖", "能源", "原材料", "金属", "矿业", "天然气",
    "Energy", "Oil", "Mining", "Chemicals", "Steel",
)

# HTTP defaults
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://data.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
}
REQUEST_TIMEOUT = 12
MAX_WORKERS = 12
