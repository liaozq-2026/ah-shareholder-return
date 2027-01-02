"""Weekly snapshot persistence and week-over-week Diff + Numerator/Denominator attribution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def _load_previous_snapshot(current_date: str) -> tuple[str | None, dict[str, Any] | None]:
    """Find the most recent historical snapshot strictly older than current_date."""
    files = sorted(config.HISTORY_DIR.glob("*.json"), reverse=True)
    for fp in files:
        dt = fp.stem
        if dt < current_date:
            try:
                return dt, json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
    return None, None


def _attribute_change(prev: dict[str, Any] | None, curr: dict[str, Any], yield_key: str) -> str:
    """Attribute yield/rank changes to Numerator (higher dividend/buyback) vs Denominator (price move)."""
    if not prev:
        return "首次入榜"
    p_old = prev.get("price") or 0
    p_new = curr.get("price") or 0
    y_old = prev.get(yield_key) or 0
    y_new = curr.get(yield_key) or 0
    price_chg = ((p_new - p_old) / p_old * 100.0) if p_old > 0 else 0.0
    y_diff = y_new - y_old

    if abs(y_diff) < 0.15 and abs(price_chg) < 2.0:
        return "基本面/评分微调"
    if y_diff >= 0.25 and price_chg >= -1.0:
        return f"分子驱动(分红/回购提升，股价{price_chg:+.1f}%)"
    if y_diff >= 0.25 and price_chg < -3.0:
        return f"分母驱动(股价回调{price_chg:+.1f}%推高回报率，需排查基本面)"
    if y_diff <= -0.25 and price_chg > 3.0:
        return f"分母驱动(股价上涨{price_chg:+.1f}%消化估值)"
    if y_diff <= -0.25:
        return f"分子回落(分红/回购力度减弱，股价{price_chg:+.1f}%)"
    return f"股价变动{price_chg:+.1f}% / 评分变动{curr.get('score',0) - prev.get('score',0):+.1f}"


def _diff_list(
    prev_codes: list[str],
    curr_codes: list[str],
    prev_map: dict[str, dict[str, Any]],
    curr_map: dict[str, dict[str, Any]],
    yield_key: str,
    score_key: str,
) -> dict[str, Any]:
    prev_set = set(prev_codes)
    curr_set = set(curr_codes)
    entered = []
    for c in curr_codes:
        if c not in prev_set:
            s = curr_map[c]
            entered.append({
                "code": c,
                "name": s["name"],
                "industry": s["industry"],
                "score": s[score_key],
                "yield": s[yield_key],
                "reason": _attribute_change(prev_map.get(c), s, yield_key),
            })

    dropped = []
    for c in prev_codes:
        if c not in curr_set:
            s_old = prev_map[c]
            s_new = curr_map.get(c)
            dropped.append({
                "code": c,
                "name": s_old["name"],
                "industry": s_old["industry"],
                "prev_score": s_old.get(score_key),
                "curr_score": s_new.get(score_key) if s_new else None,
                "prev_yield": s_old.get(yield_key),
                "curr_yield": s_new.get(yield_key) if s_new else None,
                "reason": _attribute_change(s_old, s_new, yield_key) if s_new else "跌出深度跟踪池/停牌",
            })

    movers = []
    for idx, c in enumerate(curr_codes, 1):
        if c in prev_set:
            prev_rank = prev_codes.index(c) + 1
            rank_delta = prev_rank - idx  # positive = moved up
            s_old = prev_map[c]
            s_new = curr_map[c]
            price_chg = round(((s_new["price"] - s_old["price"]) / s_old["price"]) * 100.0, 2) if s_old.get("price") else 0.0
            score_delta = round(s_new[score_key] - s_old.get(score_key, s_new[score_key]), 1)
            if abs(rank_delta) >= 3 or abs(score_delta) >= 2.0 or abs(price_chg) >= 5.0:
                movers.append({
                    "code": c,
                    "name": s_new["name"],
                    "rank": idx,
                    "rank_delta": rank_delta,
                    "score": s_new[score_key],
                    "score_delta": score_delta,
                    "yield": s_new[yield_key],
                    "price_chg_pct": price_chg,
                    "attribution": _attribute_change(s_old, s_new, yield_key),
                })

    movers.sort(key=lambda x: abs(x["rank_delta"]), reverse=True)
    return {
        "entered": entered[:15],
        "dropped": dropped[:15],
        "movers": movers[:15],
    }


def compute_weekly_diff_and_save(dataset: dict[str, Any], run_date: str) -> dict[str, Any]:
    """Compare current dataset against previous weekly snapshot and persist both latest.json and history."""
    prev_date, prev_data = _load_previous_snapshot(run_date)

    if prev_data is None:
        weekly_diff = {
            "has_previous": False,
            "previous_date": None,
            "note": "首次建库快照（下周末自动更新后将开启周度进出榜追踪与分子/分母归因）",
            "a_qualified": {"entered": [], "dropped": [], "movers": []},
            "hk_all_score": {"entered": [], "dropped": [], "movers": []},
            "hk_score_hk": {"entered": [], "dropped": [], "movers": []},
            "hk_score_sc": {"entered": [], "dropped": [], "movers": []},
            "us_score_cn": {"entered": [], "dropped": [], "movers": []},
            "a_soe": {"entered": [], "dropped": [], "movers": []},
            "hk_soe_hk": {"entered": [], "dropped": [], "movers": []},
        }
    else:
        prev_a_map = {x["code"]: x for x in prev_data.get("a_pool", [])}
        curr_a_map = {x["code"]: x for x in dataset.get("a_pool", [])}
        prev_hk_map = {x["code"]: x for x in prev_data.get("hk_pool", [])}
        curr_hk_map = {x["code"]: x for x in dataset.get("hk_pool", [])}
        prev_us_map = {x["code"]: x for x in prev_data.get("us_pool", [])}
        curr_us_map = {x["code"]: x for x in dataset.get("us_pool", [])}

        prev_hk_all_codes = prev_data.get("top50_codes", {}).get("hk_all_score") or prev_data.get("top50_codes", {}).get("hk_score_hk", [])
        prev_hk_all_set = set(prev_hk_all_codes)
        prev_us_codes = prev_data.get("top50_codes", {}).get("us_score_cn", [])
        prev_us_set = set(prev_us_codes)
        prev_a_soe_codes = prev_data.get("top50_codes", {}).get("a_soe", [])
        prev_hk_soe_codes = prev_data.get("top50_codes", {}).get("hk_soe_hk", [])

        # Annotate per-stock week-over-week deltas directly onto pool records
        for c, s in curr_a_map.items():
            if c in prev_a_map:
                old = prev_a_map[c]
                s["wow_price_pct"] = round((s["price"] - old["price"]) / old["price"] * 100.0, 2) if old.get("price") else None
                s["wow_score_delta"] = round(s["score"] - old.get("score", s["score"]), 1)
                s["wow_new_entry"] = c not in set(prev_data.get("top50_codes", {}).get("a_qualified", []))
            else:
                s["wow_new_entry"] = True
        for c, s in curr_hk_map.items():
            if c in prev_hk_map:
                old = prev_hk_map[c]
                s["wow_price_pct"] = round((s["price"] - old["price"]) / old["price"] * 100.0, 2) if old.get("price") else None
                s["wow_score_delta"] = round(s["score_hk"] - old.get("score_hk", s["score_hk"]), 1)
                s["wow_new_entry"] = c not in prev_hk_all_set
            else:
                s["wow_new_entry"] = True
        for c, s in curr_us_map.items():
            if c in prev_us_map:
                old = prev_us_map[c]
                s["wow_price_pct"] = round((s["price"] - old["price"]) / old["price"] * 100.0, 2) if old.get("price") else None
                s["wow_score_delta"] = round(s["score_hk"] - old.get("score_hk", s["score_hk"]), 1)
                s["wow_new_entry"] = c not in prev_us_set
            else:
                s["wow_new_entry"] = bool(prev_us_codes)

        weekly_diff = {
            "has_previous": True,
            "previous_date": prev_date,
            "note": f"对比上一期快照 ({prev_date})，自动区分分子驱动(分红/回购)与分母驱动(股价波动)",
            "a_qualified": _diff_list(
                prev_data.get("top50_codes", {}).get("a_qualified", []),
                dataset["top50_codes"]["a_qualified"],
                prev_a_map, curr_a_map, "shareholder_return_ttm", "score",
            ),
            "hk_all_score": _diff_list(
                prev_hk_all_codes,
                dataset["top50_codes"]["hk_all_score"],
                prev_hk_map, curr_hk_map, "shareholder_return_hk", "score_hk",
            ),
            "hk_score_hk": _diff_list(
                prev_data.get("top50_codes", {}).get("hk_score_hk", []),
                dataset["top50_codes"]["hk_score_hk"],
                prev_hk_map, curr_hk_map, "shareholder_return_hk", "score_hk",
            ),
            "hk_score_sc": _diff_list(
                prev_data.get("top50_codes", {}).get("hk_score_sc", []),
                dataset["top50_codes"]["hk_score_sc"],
                prev_hk_map, curr_hk_map, "shareholder_return_sc", "score_sc",
            ),
            "us_score_cn": (
                _diff_list(
                    prev_us_codes,
                    dataset["top50_codes"].get("us_score_cn", []),
                    prev_us_map, curr_us_map, "shareholder_return_hk", "score_hk",
                )
                if prev_us_codes
                else {"entered": [], "dropped": [], "movers": []}
            ),
            "a_soe": (
                _diff_list(
                    prev_a_soe_codes,
                    dataset["top50_codes"].get("a_soe", []),
                    prev_a_map, curr_a_map, "shareholder_return_ttm", "score",
                )
                if prev_a_soe_codes
                else {"entered": [], "dropped": [], "movers": []}
            ),
            "hk_soe_hk": (
                _diff_list(
                    prev_hk_soe_codes,
                    dataset["top50_codes"].get("hk_soe_hk", []),
                    prev_hk_map, curr_hk_map, "shareholder_return_hk", "score_hk",
                )
                if prev_hk_soe_codes
                else {"entered": [], "dropped": [], "movers": []}
            ),
        }

    dataset["run_date"] = run_date
    dataset["weekly_diff"] = weekly_diff

    # Save snapshot and latest pointer
    hist_path = config.HISTORY_DIR / f"{run_date}.json"
    latest_path = config.DATA_DIR / "latest.json"
    payload = json.dumps(dataset, ensure_ascii=False, indent=2)
    hist_path.write_text(payload, encoding="utf-8")
    latest_path.write_text(payload, encoding="utf-8")
    return dataset
