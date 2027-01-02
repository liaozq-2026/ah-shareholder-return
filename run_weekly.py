#!/usr/bin/env python3
"""Weekly runner for the A-Share & Hong Kong Shareholder Return Analysis System."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config
from fetchers.macro import fetch_macro_snapshot
from fetchers.ashare import collect_ashare_dataset
from fetchers.hkstock import collect_hk_dataset
from fetchers.usstock import collect_us_dataset
from engine.scoring import score_and_rank_datasets
from engine.diff import compute_weekly_diff_and_save

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("run_weekly")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run A-Share, HK & US Shareholder Return Weekly Pipeline")
    parser.add_argument("--skip-fetch", action="store_true", help="Re-render dashboard from existing data/latest.json")
    parser.add_argument("--skip-render", action="store_true", help="Only fetch, score, and save data/latest.json")
    args = parser.parse_args()

    t0 = time.time()
    # Use Asia/Hong_Kong (UTC+8) date for A/H/US market alignment
    hk_now = datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)
    run_date = hk_now.strftime("%Y-%m-%d")

    if args.skip_fetch:
        latest_path = config.DATA_DIR / "latest.json"
        if not latest_path.exists():
            logger.error("No existing dataset found at %s", latest_path)
            return 1
        dataset = json.loads(latest_path.read_text(encoding="utf-8"))
        logger.info("Loaded existing dataset from %s (run_date=%s)", latest_path, dataset.get("run_date"))
    else:
        logger.info("=== [1/5] Fetching macro benchmarks (10Y China/US bond yields & HKD FX) ===")
        macro = fetch_macro_snapshot()
        logger.info(
            "Macro: CN 10Y=%.4f%% (2x=%.4f%%), US 10Y=%.4f%%, CNY/HKD=%.4f, USD/HKD=%.4f",
            macro["cn_10y_yield"], macro["cn_10y_double"], macro["us_10y_yield"],
            macro["cny_to_hkd"], macro["usd_to_hkd"],
        )

        logger.info("=== [2/5] Collecting A-share universe, TTM dividends, true-cancel buybacks & 5Y financials ===")
        ashare_raw = collect_ashare_dataset(macro, as_of=hk_now)

        logger.info("=== [3/5] Collecting full HK Main Board & Stock Connect universe, dual-tax returns, buybacks & 5Y financials ===")
        hk_raw = collect_hk_dataset(macro, as_of=hk_now)

        logger.info("=== [4/5] Collecting US stocks (>=$5B NYSE/NASDAQ/AMEX), dual-tax returns, net buybacks & 5Y financials ===")
        us_raw = collect_us_dataset(macro, as_of=hk_now)

        # Safety fallback: never wipe an existing market pool if an upstream fetch fails completely
        prev_path = config.DATA_DIR / "latest.json"
        if prev_path.exists():
            try:
                prev_ds = json.loads(prev_path.read_text(encoding="utf-8"))
                if not us_raw.get("candidates") and prev_ds.get("us_pool"):
                    logger.warning("US fetch returned 0 candidates; carrying forward %d US stocks from %s", len(prev_ds["us_pool"]), prev_ds.get("run_date"))
                    us_raw = {
                        "universe_count": prev_ds.get("stats", {}).get("us_universe", len(prev_ds["us_pool"])),
                        "deep_analyzed_count": len(prev_ds["us_pool"]),
                        "candidates": prev_ds["us_pool"],
                    }
                if not hk_raw.get("candidates") and prev_ds.get("hk_pool"):
                    logger.warning("HK fetch returned 0 candidates; carrying forward %d HK stocks from %s", len(prev_ds["hk_pool"]), prev_ds.get("run_date"))
                    hk_raw = {
                        "universe_count": prev_ds.get("stats", {}).get("hk_universe", len(prev_ds["hk_pool"])),
                        "deep_analyzed_count": len(prev_ds["hk_pool"]),
                        "all_universe_count": prev_ds.get("stats", {}).get("hk_all_universe", len(prev_ds["hk_pool"])),
                        "all_deep_analyzed_count": len(prev_ds["hk_pool"]),
                        "candidates": prev_ds["hk_pool"],
                    }
                if not ashare_raw.get("candidates") and prev_ds.get("a_pool"):
                    logger.warning("A-share fetch returned 0 candidates; carrying forward %d A-share stocks from %s", len(prev_ds["a_pool"]), prev_ds.get("run_date"))
                    ashare_raw = {
                        "universe_count": prev_ds.get("stats", {}).get("a_universe", len(prev_ds["a_pool"])),
                        "qualified_2x_cgb_count": prev_ds.get("stats", {}).get("a_qualified_2x_cgb", 0),
                        "deep_analyzed_count": len(prev_ds["a_pool"]),
                        "candidates": prev_ds["a_pool"],
                    }
            except Exception as exc:
                logger.warning("Fallback snapshot check failed: %s", exc)

        logger.info("=== [5/5] Running dual-track scoring, risk flags & weekly diff ===")
        dataset = score_and_rank_datasets(ashare_raw, hk_raw, macro, us_raw=us_raw)
        dataset["generated_at_hk"] = hk_now.strftime("%Y-%m-%d %H:%M HKT")
        dataset = compute_weekly_diff_and_save(dataset, run_date)

    if not args.skip_render:
        from report.render_dashboard import render_all_outputs
        out_html, out_md = render_all_outputs(dataset)
        logger.info("Dashboard rendered -> %s", out_html)
        logger.info("Weekly markdown brief -> %s", out_md)

    logger.info("Pipeline completed in %.1fs", time.time() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
