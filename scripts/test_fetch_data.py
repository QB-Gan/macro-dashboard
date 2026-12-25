#!/usr/bin/env python3
"""
Automated unit & regression tests for Macro + Micro Liquidity Dashboard ETL v2.0.
Verifies:
  1. Dec 2026 severe tightening scenario (scarce reserves, depleted ON RRP, SOFR>IORB,
     2.84% TIPS, 95th-pct HY OAS, hawkish 2Y-EFFR) ALWAYS scores RED (<35), never YELLOW.
  2. Missing pillars are dynamically renormalized out of the denominator (NO 50.0 fake neutral).
  3. SRF 10-day cliff bug is fixed: 11 days after a $41.7B spike with ongoing non-zero SRF &
     positive SOFR-IORB still triggers plumbing penalty.
  4. Depleted ON RRP (<$50B) never scores as "loose" (fixes stock-vs-flow bug).
  5. Post-hike tightening regime stays RED even if 2Y-EFFR narrows slightly after a hike.
  6. Offline-seed pipeline runs end-to-end and generates valid v2.0 schema with backtest & lens.
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

import fetch_data as fd

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG = json.loads((SCRIPT_DIR / "scoring_config.json").read_text(encoding="utf-8"))
BASELINE = json.loads((SCRIPT_DIR / "mstr_baseline.json").read_text(encoding="utf-8"))


def _make_daily(start: str, n: int, val_fn) -> list[list]:
    d = dt.date.fromisoformat(start)
    out = []
    cur = d
    while len(out) < n:
        if cur.weekday() < 5:
            out.append([cur.isoformat(), round(float(val_fn(len(out))), 4)])
        cur += dt.timedelta(days=1)
    return out


class TestLiquidityThermometerV2(unittest.TestCase):
    def _build_dec2026_squeeze_inputs(self):
        # 500 business days ending ~2026-12-18
        n = 500
        start = "2025-01-15"
        macro = {
            "net_liquidity": _make_daily(start, n, lambda i: 6150.0 - 0.65 * i),
            "walcl": _make_daily(start, n, lambda i: 6750.0),
            "tga": _make_daily(start, n, lambda i: 550.0 + 0.7 * i),
            "rrp": _make_daily(start, n, lambda i: max(0.47, 300.0 - 0.7 * i)),
            "reserve_buffer": _make_daily(start, n, lambda i: 14.8 - 0.007 * i),  # ends ~11.3%
            "bank_cash_buffer": _make_daily(start, n, lambda i: 14.3 - 0.005 * i),  # ends ~11.8%
            "sofr_iorb_spread": _make_daily(start, n, lambda i: -7.0 if i < n - 30 else 2.0),
            # Spike 14 business days ago ($41.7B) + intermittent $1B usage (tests non-cliff!)
            "srf_daily": _make_daily(
                start,
                n,
                lambda i: 41.7 if i == n - 14 else (1.0 if i >= n - 50 and i % 5 == 0 else 0.0),
            ),
            "cp_tbill_spread": _make_daily(start, n, lambda i: 3.0),
            "hy_oas": _make_daily(start, n, lambda i: 2.95 + (0.76 if i > n - 25 else 0.0)),  # 3.71% = 96th pct
            "dxy": _make_daily(start, n, lambda i: 100.0 + 0.0126 * i),  # ends 106.3
            "us10y": _make_daily(start, n, lambda i: 4.10 + 0.0018 * i),  # ends 5.00%
            "dgs2_minus_dff": _make_daily(start, n, lambda i: 0.67),  # post-hike still +67bp!
            "vix": _make_daily(start, n, lambda i: 17.4),
        }
        gold = {
            "tips_10y": _make_daily(start, n, lambda i: 1.75 + 0.0022 * i),  # ends 2.85%
        }
        crypto = {
            "stablecoin_30d_growth": _make_daily(start, n, lambda i: -2.0),
        }
        as_of = macro["net_liquidity"][-1][0]
        return as_of, macro, gold, crypto

    def test_dec2026_squeeze_is_unmistakably_red_not_yellow(self):
        as_of, macro, gold, crypto = self._build_dec2026_squeeze_inputs()
        res = fd._score_point_in_time(as_of, macro, gold, crypto, CONFIG, next_hike_prob=83.6)
        self.assertEqual(res["light"], "red", f"Expected RED during squeeze, got {res}")
        self.assertLess(res["score"], 25.0)
        # Verify SRF 14-day-old spike + non-zero freq + SOFR-IORB STILL triggers plumbing penalty!
        self.assertGreaterEqual(res["penalties"]["plumbing_fragility"], 4.0)
        # Verify post-hike hawkish curve + high TIPS triggers policy penalty!
        self.assertGreaterEqual(res["penalties"]["policy_expectation"], 4.0)

    def test_missing_pillars_never_inject_50_neutral_padding(self):
        as_of, macro, gold, crypto = self._build_dec2026_squeeze_inputs()
        # Simulate FRED/Fed outage wiping Pillar 1 and Pillar 4 completely
        broken_macro = {
            "dxy": macro["dxy"],
            "us10y": macro["us10y"],
            "dgs2_minus_dff": macro["dgs2_minus_dff"],
            "sofr_iorb_spread": macro["sofr_iorb_spread"],
            "bank_cash_buffer": macro["bank_cash_buffer"],
            "srf_daily": macro["srf_daily"],
        }
        res = fd._score_point_in_time(as_of, broken_macro, gold, {}, CONFIG, next_hike_prob=83.6)
        self.assertEqual(res["coverage_active"], 2)
        self.assertIsNone(res["pillars"]["reserves_quantity"])
        self.assertIsNone(res["pillars"]["credit_risk"])
        # Remaining 2 tight pillars keep score deep RED instead of getting diluted toward 50!
        self.assertEqual(res["light"], "red")
        self.assertLess(res["score"], 25.0)

    def test_depleted_on_rrp_never_scores_loose(self):
        as_of, macro, gold, crypto = self._build_dec2026_squeeze_inputs()
        # Even if net liquidity 4W flow ticks slightly positive (+0.5%), depleted RRP + 11.3% reserves must stay capped
        macro["net_liquidity"][-1][1] = macro["net_liquidity"][-20][1] * 1.006
        res = fd._score_point_in_time(as_of, macro, gold, crypto, CONFIG)
        self.assertLessEqual(res["pillars"]["reserves_quantity"], 45.0)

    def test_genuinely_loose_regime_scores_green(self):
        n = 300
        start = "2025-08-01"
        macro = {
            "net_liquidity": _make_daily(start, n, lambda i: 5800.0 + 2.5 * i),
            "rrp": _make_daily(start, n, lambda i: max(120.0, 500.0 - 1.2 * i)),
            "reserve_buffer": _make_daily(start, n, lambda i: 14.8),
            "bank_cash_buffer": _make_daily(start, n, lambda i: 14.9),
            "sofr_iorb_spread": _make_daily(start, n, lambda i: -8.0),
            "srf_daily": _make_daily(start, n, lambda i: 0.0),
            "cp_tbill_spread": _make_daily(start, n, lambda i: 6.0),
            "hy_oas": _make_daily(start, n, lambda i: 2.75),
            "dxy": _make_daily(start, n, lambda i: 102.0 - 0.02 * i),
            "us10y": _make_daily(start, n, lambda i: 3.70),
            "dgs2_minus_dff": _make_daily(start, n, lambda i: -0.55),
            "vix": _make_daily(start, n, lambda i: 13.0),
        }
        gold = {"tips_10y": _make_daily(start, n, lambda i: 1.20)}
        crypto = {"stablecoin_30d_growth": _make_daily(start, n, lambda i: 5.0)}
        as_of = macro["net_liquidity"][-1][0]
        res = fd._score_point_in_time(as_of, macro, gold, crypto, CONFIG, next_hike_prob=0.5)
        self.assertEqual(res["light"], "green", f"Expected GREEN during easing, got {res}")
        self.assertGreaterEqual(res["score"], 75.0)
        self.assertEqual(res["penalty_total"], 0.0)

    def test_offline_seed_end_to_end_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "data"
            fd.run_pipeline(
                output_dir=out_dir,
                config_path=SCRIPT_DIR / "scoring_config.json",
                baseline_path=SCRIPT_DIR / "mstr_baseline.json",
                offline_seed=True,
            )
            dash = json.loads((out_dir / "dashboard.json").read_text(encoding="utf-8"))
            self.assertEqual(dash["schema_version"], "2.0.0")
            self.assertIn("liquidity_lens", dash)
            self.assertIn("cross_asset_backtest", dash)
            self.assertGreater(len(dash["cross_asset_backtest"]["assets"]), 0)
            self.assertEqual(len(dash["thermometer"]["components"]), 4)
            macro_hist = json.loads((out_dir / "history" / "macro.json").read_text(encoding="utf-8"))
            for key in ("liq_score_total", "sofr_iorb_spread", "reserve_buffer", "bank_cash_buffer", "srf_daily"):
                self.assertIn(key, macro_hist)
                self.assertGreater(len(macro_hist[key]["points"]), 20)


if __name__ == "__main__":
    unittest.main()
