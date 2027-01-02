"""Enterprise ownership classification (央企/地方国企/民企/外资/公众) and major shareholder extraction for A-share & HK."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

import config

logger = logging.getLogger(__name__)

EM_SEC_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"

# Omnibus clearinghouse / cross-border nominee accounts to exclude when identifying the #1 real shareholder
NOMINEE_KEYWORDS = (
    "香港中央结算(代理人)",
    "香港中央结算代理人",
    "香港中央结算有限公司",
    "HKSCC NOMINEES",
    "中国证券登记结算",
    "中央结算系统",
)

# Offshore / corporate family-trust trustees to skip in HK SDI filings when a beneficial founder/entity exists
HK_TRUSTEE_NAME_KEYWORDS = (
    "汇丰国际信托",
    "恒泰信托",
    "方舟信托",
    "信托(香港)",
    "国际信托有限公司",
    "TRUSTEES",
    "TRUST LIMITED",
    "TRUST COMPANY",
    "TRUSTEE COMPANY",
    "TRUSTEE CORPORATION",
    "TRUSTCORP",
    "PRIVATE TRUST",
    "TMF (CAYMAN)",
    "TMF(CAYMAN)",
    "VISTRA",
    "TRICOR",
    "CANTRUST",
    "HARNEYS TRUST",
    "BUTTERFIELD TRUST",
    "JTC PRIVATE",
    "STANDARD CHARTERED TRUST",
    "UNIT TRUST",
    "INTEGRITY TRUST",
    "OCEAN STAR MANAGEMENT",
)

# Central SOE (央企) controller / parent keywords
CENTRAL_SOE_KEYWORDS = (
    "国务院国有资产",
    "国务院国资委",
    "中华人民共和国财政部",
    "财政部",
    "中央汇金",
    "中国投资有限责任公司",
    "中国石油天然气",
    "中国石油化工",
    "中国海洋石油",
    "中国移动通信",
    "中国移动香港",
    "中国电信集团",
    "中国联合网络通信",
    "中国联通",
    "国家能源投资",
    "国家电网",
    "中国南方电网",
    "中国华能",
    "中国大唐",
    "中国华电",
    "国家电力投资",
    "中国长江三峡",
    "中国核工业",
    "中国广核",
    "中国华润",
    "华润集团",
    "华润股份",
    "招商局集团",
    "招商局轮船",
    "中国中信",
    "中信集团",
    "中国光大",
    "中国保利",
    "中国建筑集团",
    "中国建筑股份",
    "中国海外集团",
    "中国中铁",
    "中国铁路工程",
    "中国铁建",
    "中国交通建设",
    "中国建材",
    "中国建筑材料",
    "中国铝业",
    "中国宝武",
    "宝钢集团",
    "鞍钢集团",
    "中国五矿",
    "中国远洋海运",
    "中国远洋运输",
    "中国中化",
    "中化集团",
    "中粮集团",
    "中国国家铁路",
    "中国铁路投资",
    "中国邮政",
    "中国烟草",
    "中国电子科技",
    "中国电子信息",
    "中国兵器",
    "中国航空工业",
    "中国航空集团",
    "中国航天",
    "中国中车",
    "中国中煤",
    "中国煤炭",
    "中国医药集团",
    "中国通用技术",
    "中国机械工业",
    "中国国新",
    "中国诚通",
    "国家开发投资",
    "中国旅游集团",
    "中国人寿",
    "中国人民保险",
    "中国太平",
    "中国再保险",
    "中国一汽",
    "东风汽车集团",
    "中国东方航空",
    "中国南方航空",
    "华侨城集团",
    "中国节能",
    "中国化学工程",
    "中国能源建设",
    "中国电力建设",
    "中国黄金",
    "中国稀土",
    "中国物流",
    "中国中免",
    "中国中冶",
    "中国外运长航",
    "中国航空油料",
    "中煤能源集团",
    "新兴际华",
    "中国有色矿业",
    "中国航发",
    "中国商用飞机",
    "中国盐业",
    "中国矿产资源",
    "中国铁塔",
    "中国东方资产",
    "中国信达",
    "中国长城资产",
    "中国华融",
    "中储粮",
)

# Local SOE (地方国企) explicit institutional / governmental keywords (avoid bare province names!)
LOCAL_SOE_KEYWORDS = (
    "国有资产监督管理",
    "国资委",
    "国有资产管理",
    "国有资产经营",
    "国有资本运营",
    "国有资本投资",
    "国有资产投资",
    "人民政府",
    "财政厅",
    "财政局",
    "广播电视台",
    "出版发行集团",
    "出版传媒集团",
    "上海国际集团",
    "上海汽车工业",
    "上海国有资产",
    "上海实业",
    "申能(集团)",
    "申能集团",
    "北京控股",
    "首钢集团",
    "北京国有资本",
    "粤海控股",
    "粤海集团",
    "越秀集团",
    "广州越秀",
    "深圳市投资控股",
    "深圳地铁",
    "深圳市地铁",
    "深圳国际",
    "华鲁控股",
    "山东重工",
    "山东能源",
    "山东高速",
    "陕西投资集团",
    "陕西煤业化工",
    "山西焦煤",
    "晋能控股",
    "淮北矿业",
    "平煤神马",
    "兖矿集团",
    "徐州工程机械集团",
    "苏州国际发展",
    "杭州市财开",
    "宁波开发投资",
    "福建省金融投资",
    "江苏省国信",
    "江苏交通控股",
    "江苏省国际信托",
    "安徽海螺集团",
    "浙江省海港",
    "浙江省交通投资",
    "浙江省创新投资",
    "浙江省能源",
    "四川省投资集团",
    "四川新华",
    "四川发展",
    "蜀道投资",
    "闽西兴杭",
    "云南冶金",
    "云南省投资",
    "中国贵州茅台酒厂",
    "宜宾发展控股",
    "成都交子金融",
    "重庆渝富",
    "广西投资集团",
    "广东省广晟",
    "广东恒健",
    "广东省交通集团",
    "广东省能源集团",
    "广州工业投资",
    "广州汽车工业",
    "天津泰达",
    "天津市医药集团",
    "湖北宏泰",
    "湖南钢铁",
    "江西铜业集团",
    "河南能源",
    "河北钢铁",
    "河钢集团",
    "开滦集团",
    "冀中能源",
    "开封",
    "中国重型汽车集团",
    "潍柴控股",
    "青岛啤酒集团",
    "泸州老窖集团",
    "山西杏花村汾酒集团",
    "古井集团",
    "江苏洋河集团",
)

# Foreign institution / multinational keywords
FOREIGN_ENTITY_KEYWORDS = (
    "嘉士伯",
    "CARLSBERG",
    "SEB S.A",
    "SEB INTERNATIONALE",
    "日本津上",
    "TSUGAMI",
    "MGM ",
    "美高梅国际",
    "WYNN RESORTS",
    "LAS VEGAS SANDS",
    "BLACKROCK",
    "JPMORGAN",
    "CITIGROUP",
    "BANK OF NEW YORK MELLON",
    "TEMASEK",
    "ING BANK",
    "PRINCIPAL GLOBAL",
    "SCHRODERS",
    "CAPITAL GROUP",
    "SILCHESTER",
    "STANDARD CHARTERED",
    "HSBC",
    "PRUDENTIAL",
    "AIA ",
    "SAMSONITE",
    "YUM CHINA",
    "DCP PARTNERS",
    "DCP,LTD",
    "CARECAPITAL",
    "ANHEUSER",
    "BUDWEISER",
    "HEINEKEN",
    "SIEMENS",
    "BOSCH",
    "TOYOTA",
    "HONDA",
    "SOFTBANK",
    "NASPERS",
    "PROSUS",
    "澳洲联邦银行",
    "法国巴黎银行",
    "新加坡华侨银行",
    "HONG LEONG BANK",
    "大新银行",
    "欧力士",
)

# Explicit curated overrides for well-known HK / A+H / special governance stocks
# Keys: (market, code) -> (ownership_type, controller_label_override_or_None)
OWNERSHIP_OVERRIDES: dict[tuple[str, str], tuple[str, str | None]] = {
    # HK Central SOE Red-chips / H-shares / subsidiaries (often hidden behind BVI holding shells)
    ("HK", "00941"): ("央企", "中国移动通信集团"),
    ("HK", "00883"): ("央企", "中国海洋石油集团"),
    ("HK", "00762"): ("央企", "中国联通集团"),
    ("HK", "00836"): ("央企", "中国华润集团"),
    ("HK", "01109"): ("央企", "中国华润集团"),
    ("HK", "00291"): ("央企", "中国华润集团"),
    ("HK", "01193"): ("央企", "中国华润集团"),
    ("HK", "01313"): ("央企", "中国华润集团"),
    ("HK", "03320"): ("央企", "中国华润集团"),
    ("HK", "01209"): ("央企", "中国华润集团"),
    ("HK", "00688"): ("央企", "中国建筑集团"),
    ("HK", "03311"): ("央企", "中国建筑集团"),
    ("HK", "00267"): ("央企", "中国中信集团"),
    ("HK", "01883"): ("央企", "中国中信集团"),
    ("HK", "00144"): ("央企", "招商局集团"),
    ("HK", "00135"): ("央企", "中国石油集团"),
    ("HK", "01199"): ("央企", "中国远洋海运集团"),
    ("HK", "00966"): ("央企", "财政部/中国太平"),
    ("HK", "00257"): ("央企", "中国光大集团"),
    ("HK", "00165"): ("央企", "中国光大集团"),
    ("HK", "00817"): ("央企", "中国中化集团"),
    ("HK", "00570"): ("央企", "中国医药集团"),
    ("HK", "00297"): ("央企", "中国中化集团"),
    ("HK", "00598"): ("央企", "招商局集团"),
    ("HK", "02328"): ("央企", "财政部/中国人保"),
    ("HK", "01339"): ("央企", "财政部/中国人保"),
    ("HK", "00788"): ("央企", "三大电信运营商(央企)"),
    ("HK", "00916"): ("央企", "国家能源集团"),
    ("HK", "00857"): ("央企", "中国石油集团"),
    ("HK", "00386"): ("央企", "中国石化集团"),
    ("HK", "01088"): ("央企", "国家能源集团"),
    ("HK", "00939"): ("央企", "中央汇金/中投"),
    ("HK", "01398"): ("央企", "中央汇金/财政部"),
    ("HK", "01288"): ("央企", "中央汇金/财政部"),
    ("HK", "03988"): ("央企", "中央汇金/中投"),
    ("HK", "03328"): ("央企", "中华人民共和国财政部"),
    ("HK", "01658"): ("央企", "中国邮政集团"),
    ("HK", "00998"): ("央企", "中国中信集团"),
    ("HK", "02628"): ("央企", "财政部/中国人寿"),
    ("HK", "01336"): ("央企", "中央汇金投资"),
    ("HK", "01359"): ("央企", "中华人民共和国财政部"),
    ("HK", "01800"): ("央企", "中交集团"),
    ("HK", "00390"): ("央企", "中国中铁"),
    ("HK", "01186"): ("央企", "中国铁建"),
    ("HK", "00902"): ("央企", "中国华能集团"),
    ("HK", "00991"): ("央企", "中国大唐集团"),
    ("HK", "01071"): ("央企", "中国华电集团"),
    ("HK", "02380"): ("央企", "国家电投集团"),
    ("HK", "01816"): ("央企", "中国广核集团"),
    ("HK", "01898"): ("央企", "中国中煤能源集团"),
    ("HK", "03969"): ("央企", "中国通号集团"),
    ("HK", "01766"): ("央企", "中国中车集团"),
    ("HK", "00753"): ("央企", "中航集团"),
    ("HK", "01055"): ("央企", "南航集团"),
    ("HK", "00670"): ("央企", "东航集团"),
    ("HK", "01919"): ("央企", "中国远洋海运集团"),
    ("HK", "01138"): ("央企", "中国远洋海运集团"),
    ("HK", "02600"): ("央企", "中国铝业集团"),
    ("HK", "01208"): ("央企", "中国五矿集团"),
    ("HK", "03323"): ("央企", "中国建材集团"),
    ("HK", "02319"): ("央企", "中粮集团(第一大股东)"),
    # HK Local SOEs
    ("HK", "00270"): ("地方国企", "广东省国资委/粤海控股"),
    ("HK", "00392"): ("地方国企", "北京市国资委/北控集团"),
    ("HK", "00371"): ("地方国企", "北京市国资委/北控集团"),
    ("HK", "00363"): ("地方国企", "上海市国资委/上实集团"),
    ("HK", "00123"): ("地方国企", "广州市国资委/越秀集团"),
    ("HK", "01052"): ("地方国企", "广州市国资委/越秀集团"),
    ("HK", "00604"): ("地方国企", "深圳市国资委/深业集团"),
    ("HK", "00152"): ("地方国企", "深圳市国资委/深投控"),
    ("HK", "00639"): ("地方国企", "北京市国资委/首钢集团"),
    ("HK", "00697"): ("地方国企", "北京市国资委/首钢集团"),
    ("HK", "03808"): ("地方国企", "山东省国资委/山东重工"),
    ("HK", "02602"): ("地方国企", "深圳市国资委/万科系"),
    ("HK", "00576"): ("地方国企", "浙江省国资委/浙江交投"),
    ("HK", "00177"): ("地方国企", "江苏省国资委/江苏交控"),
    ("HK", "00995"): ("地方国企", "安徽省国资委/安徽交控"),
    ("HK", "00548"): ("地方国企", "深圳市国资委/深圳国际"),
    ("HK", "00107"): ("地方国企", "四川省国资委/蜀道集团"),
    ("HK", "01171"): ("地方国企", "山东省国资委/山东能源"),
    ("HK", "00358"): ("地方国企", "江西省国资委/江铜集团"),
    ("HK", "00914"): ("地方国企", "安徽省国资委/海螺集团"),
    ("HK", "00168"): ("地方国企", "青岛市国资委/青啤集团"),
    ("HK", "02238"): ("地方国企", "广州市国资委/广汽集团"),
    ("HK", "00960"): ("民企", "吴亚军家族"),
    ("HK", "03900"): ("央企", "中交集团(第一大股东)"),
    # A+H consistency overrides (matching A-share governance classifications)
    ("HK", "03968"): ("公众/无实控", "无实控人(招商局系第一大股东)"),
    ("HK", "02318"): ("公众/无实控", "无实控人(股权分散)"),
    ("HK", "00921"): ("公众/无实控", "无实控人(海信混改)"),
    ("HK", "01988"): ("公众/无实控", "无实控人(股权分散)"),
    ("HK", "01776"): ("公众/无实控", "无实控人(吉林敖东等并列)"),
    ("HK", "02601"): ("地方国企", "上海国资/申能系(无实控人)"),
    ("HK", "03618"): ("地方国企", "重庆渝富(无实控人)"),
    ("HK", "02016"): ("地方国企", "浙江国资/省创投(无实控人)"),
    ("HK", "01963"): ("地方国企", "重庆渝富(无实控人)"),
    ("HK", "06690"): ("民企", "海尔集团(集体/民营化)"),
    ("HK", "02202"): ("地方国企", "深圳市国资委/深圳地铁"),
    ("HK", "01378"): ("民企", "张波家族(魏桥创业)"),
    # HK Prominent Private (incl. Mainland Tech & HK/TW Family Enterprises)
    ("HK", "00700"): ("民企", "马化腾等创始团队(Prosus大股东)"),
    ("HK", "09988"): ("民企", "阿里巴巴合伙人(股权分散)"),
    ("HK", "09999"): ("民企", "丁磊"),
    ("HK", "03690"): ("民企", "王兴"),
    ("HK", "09618"): ("民企", "刘强东"),
    ("HK", "01810"): ("民企", "雷军"),
    ("HK", "09888"): ("民企", "李彦宏"),
    ("HK", "01024"): ("民企", "宿华/程一笑"),
    ("HK", "09961"): ("民企", "携程管理层(股权分散)"),
    ("HK", "00992"): ("民企", "联想控股(第一大股东)"),
    ("HK", "00241"): ("民企", "阿里巴巴集团"),
    ("HK", "02020"): ("民企", "丁世忠家族"),
    ("HK", "02331"): ("民企", "李宁家族"),
    ("HK", "02313"): ("民企", "马建荣家族"),
    ("HK", "09633"): ("民企", "钟睒睒"),
    ("HK", "00220"): ("民企", "台湾统一企业"),
    ("HK", "00151"): ("民企", "蔡衍明家族"),
    ("HK", "00322"): ("民企", "顶新魏氏家族"),
    ("HK", "00551"): ("民企", "台湾宝成工业"),
    ("HK", "01836"): ("民企", "九兴创始团队"),
    ("HK", "02510"): ("民企", "陈德胜家族"),
    ("HK", "00288"): ("民企", "兴泰集团/万隆系"),
    ("HK", "00001"): ("民企", "李嘉诚/李泽钜家族"),
    ("HK", "01113"): ("民企", "李嘉诚/李泽钜家族"),
    ("HK", "00006"): ("民企", "李嘉诚/李泽钜家族"),
    ("HK", "01038"): ("民企", "李嘉诚/李泽钜家族"),
    ("HK", "00008"): ("民企", "李泽楷"),
    ("HK", "00016"): ("民企", "郭氏家族"),
    ("HK", "00012"): ("民企", "李兆基家族"),
    ("HK", "00003"): ("民企", "李兆基家族(恒基系)"),
    ("HK", "00002"): ("民企", "嘉道理家族"),
    ("HK", "00101"): ("民企", "陈启宗/陈文博家族"),
    ("HK", "00683"): ("民企", "郭鹤年家族(嘉里系)"),
    ("HK", "00659"): ("民企", "郑裕彤家族(周大福系)"),
    ("HK", "01929"): ("民企", "郑裕彤家族(周大福系)"),
    ("HK", "00019"): ("外资", "英国太古集团(Swire)"),
    ("HK", "00293"): ("外资", "英国太古集团(Swire)第一大股东/国航第二"),
    ("HK", "00087"): ("外资", "英国太古集团(Swire)"),
    ("HK", "01972"): ("外资", "英国太古集团(Swire)"),
    ("HK", "00027"): ("民企", "吕志和家族"),
    ("HK", "00066"): ("地方国企", "香港特区政府(港铁)"),
    ("HK", "00388"): ("公众/无实控", "香港特区政府(6.2%·无控股)"),
    ("HK", "00823"): ("公众/无实控", "机构分散持股(REIT)"),
    ("HK", "03360"): ("公众/无实控", "无实控人(管理层/中化并列)"),
    # Prominent non-Stock-Connect HK blue chips & dividend stocks
    ("HK", "06823"): ("民企", "李泽楷(电讯盈科系)"),
    ("HK", "02638"): ("民企", "李嘉诚/李泽钜家族(电能系)"),
    ("HK", "00517"): ("央企", "中国远洋海运集团"),
    ("HK", "00579"): ("地方国企", "北京市国资委/京能集团"),
    ("HK", "00807"): ("地方国企", "上海市国资委/上实集团"),
    ("HK", "02722"): ("地方国企", "重庆市国资委/重庆机电集团"),
    ("HK", "01508"): ("央企", "中央汇金/财政部"),
    ("HK", "01606"): ("央企", "国家开发银行"),
    ("HK", "03983"): ("央企", "中国海洋石油集团"),
    ("HK", "01179"): ("民企", "季琦"),
    ("HK", "01698"): ("民企", "腾讯控股"),
    ("HK", "09901"): ("民企", "俞敏洪"),
    ("HK", "00116"): ("民企", "周氏家族"),
    ("HK", "00341"): ("民企", "罗氏家族"),
    # HK Foreign Enterprises
    ("HK", "00005"): ("外资", "英资银行(机构分散持股)"),
    ("HK", "00011"): ("外资", "汇丰控股"),
    ("HK", "02888"): ("外资", "英资银行(淡马锡19.8%)"),
    ("HK", "01299"): ("外资", "泛亚险企(机构分散持股)"),
    ("HK", "02378"): ("外资", "英国保诚集团"),
    ("HK", "09987"): ("外资", "美资注册(机构分散持股)"),
    ("HK", "01910"): ("外资", "卢森堡注册(机构分散持股)"),
    ("HK", "02282"): ("外资", "美国美高梅国际酒店"),
    ("HK", "01128"): ("外资", "美国永利度假村"),
    ("HK", "01928"): ("外资", "美国拉斯维加斯金沙"),
    ("HK", "01651"): ("外资", "日本津上株式会社"),
    ("HK", "00669"): ("外资", "Horst Julius Pudwill"),
    ("HK", "06808"): ("外资", "德弘资本(DCP)"),
    ("HK", "06699"): ("外资", "松柏投资(CareCapital)"),
    ("HK", "01876"): ("外资", "百威英博(AB InBev)"),
    ("HK", "01913"): ("外资", "意大利Prada家族"),
    ("HK", "00945"): ("外资", "加拿大险企(机构分散持股)"),
    # A-share special / collective / tricky cases
    ("A", "600690"): ("民企", "海尔集团(集体/民营化)"),
    ("A", "002056"): ("民企", "横店社团经济联合会"),
    ("A", "600219"): ("民企", "南山村委会/南山集团"),
    ("A", "600295"): ("民企", "鄂尔多斯投资控股"),
    ("A", "300685"): ("民企", "郑立谋(LI-MOU ZHENG)"),
    ("A", "600329"): ("民企", "津药集团(混改/无实控)"),
    ("A", "600036"): ("公众/无实控", "无实控人(招商局系第一大股东)"),
    ("A", "601318"): ("公众/无实控", "无实控人(股权分散)"),
    ("A", "000651"): ("公众/无实控", "无实控人(珠海明骏第一大股东)"),
    ("A", "600887"): ("公众/无实控", "无实控人(股权分散)"),
    ("A", "000921"): ("公众/无实控", "无实控人(海信混改)"),
    ("A", "600016"): ("公众/无实控", "无实控人(股权分散)"),
    ("A", "000776"): ("公众/无实控", "无实控人(吉林敖东等并列)"),
    ("A", "601601"): ("地方国企", "上海国资/申能系(无实控人)"),
    ("A", "600000"): ("地方国企", "上海国际集团(无实控人)"),
    ("A", "601166"): ("地方国企", "福建省财政厅/金投(无实控人)"),
    ("A", "600926"): ("地方国企", "杭州国资/财开(无实控人)"),
    ("A", "002142"): ("地方国企", "宁波国资/开投(无实控人)"),
    ("A", "601577"): ("地方国企", "长沙市财政局(无实控人)"),
    ("A", "600919"): ("地方国企", "江苏国资联合持股(无实控人)"),
    ("A", "601009"): ("地方国企", "南京国资/法巴并列(无实控人)"),
    ("A", "601229"): ("地方国企", "上海联和投资(无实控人)"),
    ("A", "601825"): ("地方国企", "上海国资系(无实控人)"),
    ("A", "601077"): ("地方国企", "重庆渝富(无实控人)"),
    ("A", "601916"): ("地方国企", "浙江国资/省创投(无实控人)"),
    ("A", "601963"): ("地方国企", "重庆渝富(无实控人)"),
    ("A", "601169"): ("地方国企", "北京国资/ING并列(无实控人)"),
    ("A", "600015"): ("地方国企", "北京首钢/国网(无实控人)"),
    ("A", "601665"): ("地方国企", "济南国资/澳联邦(无实控人)"),
    ("A", "601997"): ("地方国企", "贵阳国资(无实控人)"),
    ("A", "601528"): ("公众/无实控", "无实控人(农商行股权分散)"),
    ("A", "601860"): ("地方国企", "南京紫金投资(无实控人)"),
}


def _safe_float(val: Any) -> float | None:
    if val is None or val == "" or val == "-":
        return None
    try:
        f = float(val)
        return f if f == f else None
    except (ValueError, TypeError):
        return None


def _is_nominee(name: str) -> bool:
    u = (name or "").upper().replace(" ", "")
    return any(kw.replace(" ", "").upper() in u for kw in NOMINEE_KEYWORDS)


def _is_hk_trustee(name: str, identity: str) -> bool:
    id_s = (identity or "").strip()
    if id_s == "受托人":
        return True
    if "受托人" in id_s and not any(k in id_s for k in ("成立人", "实益拥有人", "受益人", "受控制")):
        return True
    u = (name or "").upper()
    return any(kw.upper() in u for kw in HK_TRUSTEE_NAME_KEYWORDS)


def _is_chinese_person_names(text: str) -> bool:
    s = (text or "").strip()
    if not s or s in ("无", "None", "-"):
        return False
    parts = [p.strip() for p in re.split(r"[,，、;/]", s) if p.strip()]
    if not parts:
        return False
    return all(2 <= len(p) <= 4 and all("\u4e00" <= ch <= "\u9fff" for ch in p) for p in parts)


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def _shorten_controller(text: str) -> str:
    """Shorten verbose statutory controller names for clean UI display."""
    s = (text or "").strip()
    if not s or s in ("None", "无"):
        return "无实控人"
    replacements = [
        ("国务院国有资产监督管理委员会", "国务院国资委"),
        ("人民政府国有资产监督管理委员会", "国资委"),
        ("政府国有资产监督管理委员会", "国资委"),
        ("国有资产监督管理委员会", "国资委"),
        ("国有资产监督管理局", "国资局"),
        ("国有资产管理中心", "国资中心"),
        ("中华人民共和国财政部", "财政部"),
        ("有限责任公司", ""),
        ("股份有限公司", ""),
    ]
    for old, new in replacements:
        if old in s and len(s) > len(old) + 1:
            s = s.replace(old, new)
        elif s == old:
            s = new or s
    return s


def classify_ownership(
    market: str,
    code: str,
    actual_controller: str | None = None,
    controlling_holder: str | None = None,
    top_holder_name: str | None = None,
    top_holder_pct: float | None = None,
    reg_place: str | None = None,
    tied_holders: list[str] | None = None,
) -> tuple[str, str]:
    """Return (ownership_type, clean_controller_label) in {央企, 地方国企, 民企, 外资, 公众/无实控}."""
    key = (market, code)
    act = str(actual_controller or "").strip()
    ctrl_h = str(controlling_holder or "").strip()
    top_h = str(top_holder_name or "").strip()

    if key in OWNERSHIP_OVERRIDES:
        ov_type, ov_ctrl = OWNERSHIP_OVERRIDES[key]
        return ov_type, ov_ctrl or (_shorten_controller(act) if act and act != "无" else _shorten_controller(top_h))

    # Build combined text layers in strict precedence
    def _match_any(txt: str, kws: tuple[str, ...]) -> bool:
        if not txt:
            return False
        u = txt.upper()
        return any(k.upper() in u for k in kws)

    # 1. Explicit actual controller present (A-share or A+H cross-ref)
    if act and act not in ("无", "None", "-"):
        if _match_any(act, CENTRAL_SOE_KEYWORDS):
            return "央企", _shorten_controller(act)
        if _match_any(act, LOCAL_SOE_KEYWORDS):
            return "地方国企", _shorten_controller(act)
        if _is_chinese_person_names(act):
            return "民企", act
        if _match_any(act, FOREIGN_ENTITY_KEYWORDS):
            return "外资", act
        # Check controlling_holder as secondary hint
        if _match_any(ctrl_h, CENTRAL_SOE_KEYWORDS):
            return "央企", _shorten_controller(act)
        if _match_any(ctrl_h, LOCAL_SOE_KEYWORDS):
            return "地方国企", _shorten_controller(act)
        # Non-Chinese foreign name / entity (unless clearly Chinese corporate)
        if not _has_chinese(act):
            return "外资", act
        # Other Chinese private / collective / partnership entity
        return "民企", _shorten_controller(act)

    # 2. No explicit actual controller (or HK non-A+H): check controlling_holder first
    if ctrl_h and ctrl_h not in ("无", "None", "-"):
        if _match_any(ctrl_h, CENTRAL_SOE_KEYWORDS):
            return "央企", _shorten_controller(ctrl_h)
        if _match_any(ctrl_h, LOCAL_SOE_KEYWORDS):
            return "地方国企", _shorten_controller(ctrl_h)

    # 3. Inspect top holder + ONLY same-chain tied holders (never minority shareholders!)
    tied_joined = " ".join([top_h] + (tied_holders or []))
    if market == "HK":
        if _match_any(tied_joined, CENTRAL_SOE_KEYWORDS):
            return "央企", _shorten_controller(top_h)
        if _match_any(tied_joined, LOCAL_SOE_KEYWORDS):
            return "地方国企", _shorten_controller(top_h)
        # Foreign registration (US/UK/EU/JP/SG) or foreign corporate controller
        rp = (reg_place or "").upper()
        is_foreign_reg = any(k in rp for k in ("UNITED STATES", "美国", "UNITED KINGDOM", "英国", "LUXEMBOURG", "卢森堡", "JAPAN", "日本", "FRANCE", "法国", "GERMANY", "德国", "SWITZERLAND", "瑞士", "SINGAPORE", "新加坡", "ITALY", "意大利", "AUSTRALIA", "澳大利亚"))
        if _match_any(top_h, FOREIGN_ENTITY_KEYWORDS) or is_foreign_reg:
            return "外资", _shorten_controller(top_h) if top_h else "外资/机构持股"
        if _is_chinese_person_names(top_h):
            return "民企", top_h
        if top_holder_pct is not None and top_holder_pct < 15.0:
            return "公众/无实控", "无实控人(股权分散)"
        if top_h and _has_chinese(top_h):
            return "民企", _shorten_controller(top_h)
        if top_h:
            return "民企", _shorten_controller(top_h)
        return "公众/无实控", "无实控人"

    # A-share with ACTUAL_HOLDER == "无"
    if top_holder_pct is not None and top_holder_pct >= 15.0:
        if _match_any(top_h, CENTRAL_SOE_KEYWORDS):
            return "央企", f"{_shorten_controller(top_h)}(无实控)"
        if _match_any(top_h, LOCAL_SOE_KEYWORDS):
            return "地方国企", f"{_shorten_controller(top_h)}(无实控)"
    return "公众/无实控", "无实控人"


def _pick_a_top_holder(
    holder_rows: list[dict[str, Any]],
    rel_rows: list[dict[str, Any]],
) -> tuple[str, float | None, str]:
    """Pick the #1 real entity shareholder for an A-share (skipping HKSCC/Stock Connect nominees)."""
    if holder_rows:
        # Restrict to latest report date
        dates = [str(r.get("END_DATE") or "")[:10] for r in holder_rows if r.get("END_DATE")]
        latest_dt = max(dates) if dates else ""
        lat = [r for r in holder_rows if not latest_dt or str(r.get("END_DATE") or "")[:10] == latest_dt]
        lat.sort(key=lambda x: int(x.get("RANK") or x.get("HOLDER_RANK") or 999))
        for r in lat:
            nm = str(r.get("HOLDER_NAME") or "").strip()
            pct = _safe_float(r.get("HOLD_RATIO"))
            if pct is None:
                pct = _safe_float(r.get("HOLD_NUM_RATIO"))
            if not nm or pct is None or pct <= 0 or _is_nominee(nm):
                continue
            return nm, round(pct, 2), latest_dt

    # Fallback to 控股股东 from RPT_F10_EH_RELATION
    for r in rel_rows:
        if r.get("RELATED_RELATION") == "控股股东" and r.get("HOLDER_NAME"):
            pct = _safe_float(r.get("HOLD_RATIO"))
            return str(r["HOLDER_NAME"]).strip(), (round(pct, 2) if pct is not None else None), str(r.get("END_DATE") or "")[:10]
    return "", None, ""


def fetch_ashare_ownership_batch(
    session: requests.Session,
    secucodes: list[str],
) -> dict[str, dict[str, Any]]:
    """Batch-fetch A-share actual controller, controlling shareholder, and #1 real entity holder."""
    if not secucodes:
        return {}

    org_map: dict[str, dict[str, Any]] = {}
    rel_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    dmsk_map: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for i in range(0, len(secucodes), 50):
        chunk = ",".join(f'"{c}"' for c in secucodes[i:i + 50])
        try:
            r1 = session.get(EM_SEC_URL, params={
                "reportName": "RPT_F10_BASIC_ORGINFO",
                "columns": "SECUCODE,ACTUAL_HOLDER",
                "filter": f"(SECUCODE in ({chunk}))",
                "pageSize": "100",
            }, timeout=config.REQUEST_TIMEOUT)
            for x in (r1.json().get("result") or {}).get("data") or []:
                org_map[x["SECUCODE"]] = x
        except Exception as exc:
            logger.debug("A batch ORGINFO failed: %s", exc)

        try:
            r2 = session.get(EM_SEC_URL, params={
                "reportName": "RPT_F10_EH_RELATION",
                "columns": "SECUCODE,HOLDER_NAME,RELATED_RELATION,HOLD_RATIO,END_DATE",
                "filter": f"(SECUCODE in ({chunk}))",
                "pageSize": "250",
            }, timeout=config.REQUEST_TIMEOUT)
            for x in (r2.json().get("result") or {}).get("data") or []:
                rel_map[x["SECUCODE"]].append(x)
        except Exception as exc:
            logger.debug("A batch EH_RELATION failed: %s", exc)

        try:
            r3 = session.get(EM_SEC_URL, params={
                "reportName": "RPT_DMSK_HOLDERS",
                "columns": "SECUCODE,END_DATE,RANK,HOLDER_NAME,HOLD_RATIO",
                "filter": f'(SECUCODE in ({chunk}))(IS_MAX_REPORTDATE="1")(RANK<=5)',
                "pageSize": "300",
                "sortColumns": "SECUCODE,RANK",
                "sortTypes": "1,1",
            }, timeout=config.REQUEST_TIMEOUT)
            for x in (r3.json().get("result") or {}).get("data") or []:
                dmsk_map[x["SECUCODE"]].append(x)
        except Exception as exc:
            logger.debug("A batch DMSK_HOLDERS failed: %s", exc)

    # Fallback per-stock RPT_F10_EH_HOLDERS only for the rare stocks missing in RPT_DMSK_HOLDERS
    missing_holders = [sc for sc in secucodes if not dmsk_map.get(sc)]
    if missing_holders:
        def _fetch_one_eh(sc: str) -> tuple[str, list[dict[str, Any]]]:
            try:
                r = session.get(EM_SEC_URL, params={
                    "reportName": "RPT_F10_EH_HOLDERS",
                    "columns": "SECUCODE,END_DATE,HOLDER_RANK,HOLDER_NAME,HOLD_NUM_RATIO",
                    "filter": f'(SECUCODE="{sc}")',
                    "pageSize": "12",
                    "sortColumns": "END_DATE,HOLDER_RANK",
                    "sortTypes": "-1,1",
                }, timeout=config.REQUEST_TIMEOUT)
                return sc, (r.json().get("result") or {}).get("data") or []
            except Exception:
                return sc, []

        with ThreadPoolExecutor(max_workers=8) as pool:
            for sc, rows in pool.map(_fetch_one_eh, missing_holders):
                if rows:
                    dmsk_map[sc] = rows

    result: dict[str, dict[str, Any]] = {}
    for sc in secucodes:
        code = sc.split(".")[0]
        act = str((org_map.get(sc) or {}).get("ACTUAL_HOLDER") or "").strip()
        rels = rel_map.get(sc) or []
        ctrl_h = ""
        for r in rels:
            if r.get("RELATED_RELATION") == "控股股东" and r.get("HOLDER_NAME"):
                ctrl_h = str(r["HOLDER_NAME"]).strip()
                break
        if (not act or act == "无"):
            for r in rels:
                if r.get("RELATED_RELATION") == "实际控制人" and r.get("HOLDER_NAME"):
                    act = str(r["HOLDER_NAME"]).strip()
                    break

        top_name, top_pct, holder_dt = _pick_a_top_holder(dmsk_map.get(sc) or [], rels)
        own_type, ctrl_label = classify_ownership(
            market="A",
            code=code,
            actual_controller=act,
            controlling_holder=ctrl_h,
            top_holder_name=top_name,
            top_holder_pct=top_pct,
        )
        result[sc] = {
            "ownership_type": own_type,
            "actual_controller": ctrl_label,
            "top_holder_name": top_name,
            "top_holder_pct": top_pct,
            "holder_report_date": holder_dt,
        }

    logger.info(
        "A-share ownership & major holders loaded: %d/%d (holder pct coverage: %d)",
        len(result), len(secucodes), sum(1 for v in result.values() if v["top_holder_pct"] is not None),
    )
    return result


def pick_hk_top_holder(rows: list[dict[str, Any]]) -> tuple[str, float | None, str, list[str]]:
    """Extract #1 real shareholder for an HK stock from RPT_HKF10_EQUITYCHG_HOLDER.

    Handles:
      - Director-only latest dates (e.g. Standard Chartered) by stepping back to the latest shareholder date.
      - Omnibus clearinghouse nominees (HKSCC / 香港中央结算).
      - Corporate family-trust trustees (UBS Trustees / TMF / 汇丰国际信托) when real founder/entity rows exist.
      - Multi-class holdings by the same holder (e.g. 普通股 + H股 for Nongfu Spring, A类 + B类 for JD).
      - Holding-chain ties (identical ratio): prefers readable Chinese/founder name over BVI shell.
    """
    valid = []
    for r in rows:
        nm = str(r.get("HOLDER_NAME") or "").strip()
        pct = _safe_float(r.get("TOTAL_SHARES_RATIO"))
        dt = str(r.get("REPORT_DATE") or "")[:10]
        if not nm or not dt or pct is None or pct <= 0 or _is_nominee(nm):
            continue
        valid.append((dt, nm, pct, str(r.get("SHARES_TYPE") or "普通股"), str(r.get("EQUITY_TYPE") or ""), str(r.get("HOLD_IDENTITY") or "")))

    if not valid:
        return "", None, "", []

    by_dt: dict[str, list[tuple]] = defaultdict(list)
    for rec in valid:
        by_dt[rec[0]].append(rec)

    sorted_dts = sorted(by_dt.keys(), reverse=True)
    chosen_dt = sorted_dts[0]
    for dt in sorted_dts:
        dt_rows = by_dt[dt]
        has_major_sh = any(("股东" in r[4]) or (r[2] >= 5.0) for r in dt_rows)
        if has_major_sh:
            chosen_dt = dt
            break

    # Aggregate by HOLDER_NAME across distinct SHARES_TYPE (e.g. 普通股 + H股 or A类 + B类)
    by_holder: dict[str, dict[str, Any]] = {}
    for _, nm, pct, sh_type, eq_type, hold_id in by_dt[chosen_dt]:
        ent = by_holder.setdefault(nm, {"types": {}, "eq": set(), "id": set(), "trustee": True})
        ent["types"][sh_type] = max(ent["types"].get(sh_type, 0.0), pct)
        if eq_type:
            ent["eq"].add(eq_type)
        if hold_id:
            ent["id"].add(hold_id)
        if not _is_hk_trustee(nm, hold_id):
            ent["trustee"] = False

    candidates = []
    for nm, info in by_holder.items():
        tot_pct = min(99.99, sum(info["types"].values()))
        candidates.append({
            "name": nm,
            "pct": tot_pct,
            "trustee": info["trustee"],
            "eq": ",".join(info["eq"]),
            "id": ",".join(info["id"]),
        })

    if not candidates:
        return "", None, chosen_dt, []

    non_trustees = [c for c in candidates if not c["trustee"]]
    pool = non_trustees if any(c["pct"] >= 5.0 for c in non_trustees) else (non_trustees or candidates)
    pool.sort(key=lambda c: c["pct"], reverse=True)
    max_pct = pool[0]["pct"]

    # Collect top-tied chain (within 0.25 percentage points of max_pct — same parent/founder holding chain)
    tied = [c for c in pool if c["pct"] >= max_pct - 0.25]
    tied_names = [c["name"] for c in tied]

    def _readability_score(c: dict[str, Any]) -> tuple[int, int, int, int, float]:
        nm = c["name"]
        has_zh = 1 if _has_chinese(nm) else 0
        is_bvi = 1 if any(k in nm.upper() for k in ("(BVI)", "B.V.I", "HOLDING LIMITED", "HOLDINGS LIMITED", "ASSETS LIMITED", "INTERNATIONAL LIMITED", "MANAGEMENT LIMITED", "INVESTMENTS LIMITED")) else 0
        is_director = 1 if "董事" in c["eq"] else 0
        is_settlor = 1 if "信托成立人" in c["id"] else 0
        # Prefer Chinese non-BVI, then director, then trust settlor (founder), then higher pct
        return (has_zh, 1 - is_bvi, is_director, is_settlor, round(c["pct"], 2))

    tied.sort(key=_readability_score, reverse=True)
    best = tied[0]
    return best["name"], round(best["pct"], 2), chosen_dt, tied_names


def fetch_hk_a_crossref_batch(
    session: requests.Session,
    org_codes: list[str],
) -> dict[str, dict[str, Any]]:
    """For HK stocks sharing an ORG_CODE with A-share listings, batch-fetch official A-share controller info."""
    uniq = sorted({oc for oc in org_codes if oc})
    if not uniq:
        return {}
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"actual_holder": "", "controlling_holder": ""})
    for i in range(0, len(uniq), 50):
        chunk = ",".join(f'"{c}"' for c in uniq[i:i + 50])
        try:
            r1 = session.get(EM_SEC_URL, params={
                "reportName": "RPT_F10_BASIC_ORGINFO",
                "columns": "ORG_CODE,ACTUAL_HOLDER",
                "filter": f"(ORG_CODE in ({chunk}))",
                "pageSize": "100",
            }, timeout=config.REQUEST_TIMEOUT)
            for x in (r1.json().get("result") or {}).get("data") or []:
                oc = str(x.get("ORG_CODE") or "")
                if oc and x.get("ACTUAL_HOLDER"):
                    out[oc]["actual_holder"] = str(x["ACTUAL_HOLDER"]).strip()
        except Exception:
            pass
        try:
            r2 = session.get(EM_SEC_URL, params={
                "reportName": "RPT_F10_EH_RELATION",
                "columns": "ORG_CODE,HOLDER_NAME,RELATED_RELATION",
                "filter": f"(ORG_CODE in ({chunk}))",
                "pageSize": "250",
            }, timeout=config.REQUEST_TIMEOUT)
            for x in (r2.json().get("result") or {}).get("data") or []:
                oc = str(x.get("ORG_CODE") or "")
                rel = x.get("RELATED_RELATION")
                hn = str(x.get("HOLDER_NAME") or "").strip()
                if not oc or not hn:
                    continue
                if rel == "控股股东" and not out[oc]["controlling_holder"]:
                    out[oc]["controlling_holder"] = hn
                elif rel == "实际控制人" and not out[oc]["actual_holder"]:
                    out[oc]["actual_holder"] = hn
        except Exception:
            pass
    return dict(out)
