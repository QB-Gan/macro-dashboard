#!/usr/bin/env python3
"""
Macro + Micro USD Liquidity & Industry Cycle Trend-Following Dashboard ETL Pipeline (v2.0).

Pure Python 3 standard library implementation (no pandas, yfinance, or requests).
Primary sources use Akamai-proof official first-party US government & market APIs:
  - Federal Reserve Board Data Download Program (H.4.1, H.8, H.15)
  - New York Fed Markets API (SOFR, EFFR, ON RRP, SRF)
  - US Treasury Daily Yield Curves (Nominal & Real TIPS) + Fiscal Data API (Daily TGA, MSPD Bills Share)
  - Chicago Fed Direct NFCI CSV
  - Optional FRED REST API (when FRED_API_KEY env var is set) + FRED CSV fallback
  - Yahoo Finance v8 (Equities, Gold, Crypto, DXY, VIX, HYG/LQD/IEF credit proxy)
  - DefiLlama, Alternative.me, CoinGecko, Polymarket Gamma API

Resilience guarantees:
  - Carries forward previous valid series from existing history snapshots on single-source outages
    (tagged explicitly in data_status.stale_sources).
  - Never silently injects fake 50.0 neutral scores for missing pillars; dynamically renormalizes
    available pillar weights instead.
  - Computes 5Y historical Liquidity Thermometer v2.0 + 4-pillar curves and real 20D/60D
    cross-asset forward-return backtests across SPY, QQQ, GLD, and BTC.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import io
import json
import math
import os
import random
import re
import shutil
import ssl
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "Mozilla/5.0"

M7_SHARES_B: dict[str, float] = {
    "AAPL": 15.10,
    "MSFT": 7.43,
    "NVDA": 24.50,
    "AMZN": 10.52,
    "GOOGL": 12.22,
    "META": 2.53,
    "TSLA": 3.21,
}
SPY_EQUIV_SHARES_B = 85.50

# Canonical NBER US Recession periods since 1976 (fallback when FRED USREC is unavailable)
CANONICAL_NBER_RECESSIONS: list[list[str]] = [
    ["1980-02-01", "1980-08-01"],
    ["1981-08-01", "1982-12-01"],
    ["1990-08-01", "1991-04-01"],
    ["2001-04-01", "2001-12-01"],
    ["2008-01-01", "2009-07-01"],
    ["2020-03-01", "2020-05-01"],
]

DIFF_CHANGE_SERIES = {
    "srf_daily",
    "sofr_iorb_spread",
    "sofr_tail_spread",
    "cp_tbill_spread",
    "reserve_buffer",
    "bank_cash_buffer",
    "bank_cash_tiering",
    "bills_share",
    "hy_oas",
    "us10y",
    "us2y",
    "dff",
    "dgs2_minus_dff",
    "t10y2y",
    "nfci",
    "erp",
    "household_equity_share",
    "m7_sp500_share",
    "tips_10y",
    "breakeven_10y",
    "stablecoin_30d_growth",
    "mstr_rv20",
    "fear_greed",
    "liq_score_total",
}

WEEKLY_SERIES = {
    "walcl",
    "bank_reserves",
    "reserve_buffer",
    "bank_cash_buffer",
    "bank_cash_tiering",
    "fed_swap_lines",
    "foreign_repo_pool",
    "cp_tbill_spread",
    "nfci",
}
MONTHLY_SERIES = {"bills_share"}
QUARTERLY_SERIES = {"household_equity_share"}

# Official Federal Reserve Board Data Download Program (DDP) package hashes
FED_H41_FACTORS_HASH = "f52e72511be65e16f71d4f5858951312"
FED_H41_ASSETS_HASH = "ccfdc0c8cb86be87af324da79a6f8826"
FED_H8_ALL_SA_HASH = "17951c643555bee48d63bb6957a4a92e"
FED_H8_DOMESTIC_SA_HASH = "3845f7f8fa5ffb8ccca80e7ca3510f05"
FED_H8_LARGE_SA_HASH = "d7a872039e4918ab519dcbf857c36e47"
FED_H15_RATES_HASH = "bf17364827e38702b42a58cf8eaa3f78"
FED_H15_CP_HASH = "c3ec77dedd37c9aa112f71c9eba34b50"

_CURL_BIN = shutil.which("curl")


# ---------------------------------------------------------------------------
# Generic Math, Date & HTTP Helpers
# ---------------------------------------------------------------------------

def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def lerp_score(value: float, x0: float, y0: float, x1: float, y1: float) -> float:
    """Linearly interpolate score between (x0, y0) and (x1, y1), clamped to [0, 100]."""
    if math.isclose(x1, x0):
        return clamp((y0 + y1) / 2.0, 0.0, 100.0)
    t = (value - x0) / (x1 - x0)
    return clamp(y0 + t * (y1 - y0), 0.0, 100.0)


def parse_date(date_str: str) -> dt.date:
    return dt.date.fromisoformat(date_str[:10])


def http_get(
    url: str,
    timeout: int = 20,
    retries: int = 2,
    headers: dict[str, str] | None = None,
    user_agent: str | None = USER_AGENT,
) -> bytes:
    req_headers: dict[str, str] = {}
    if user_agent:
        req_headers["User-Agent"] = user_agent
    if headers:
        req_headers.update(headers)

    ctx = ssl.create_default_context()
    last_exc: Exception | None = None

    for attempt in range(retries + 1):
        try:
            if _CURL_BIN:
                cmd = [
                    _CURL_BIN,
                    "-gfsSL",
                    "--http1.1",
                    "--max-time",
                    str(timeout),
                    "--connect-timeout",
                    str(min(10, timeout)),
                ]
                if "User-Agent" in req_headers:
                    cmd.extend(["-A", req_headers["User-Agent"]])
                for hk, hv in req_headers.items():
                    if hk.lower() != "user-agent":
                        cmd.extend(["-H", f"{hk}: {hv}"])
                cmd.append(url)
                proc = subprocess.run(cmd, capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:
                    return proc.stdout
                err_msg = (
                    proc.stderr.decode("utf-8", errors="replace").strip()
                    or f"curl exit {proc.returncode}"
                )
                # Fallback to Python urllib on TLS/curl transport errors (e.g. Multpl LibreSSL)
                if proc.returncode in (35, 56, 7):
                    try:
                        req = urllib.request.Request(url, headers=req_headers)
                        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                            data = resp.read()
                            if data:
                                return data
                    except Exception:  # noqa: BLE001
                        pass
                raise RuntimeError(err_msg)
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                time.sleep(0.8 + attempt * 0.6)
    assert last_exc is not None
    raise last_exc


def clean_points(
    raw_points: list[tuple[str, float]],
    min_date: str | None = None,
    decimals: int = 4,
) -> list[list[Any]]:
    """Deduplicate by date (keeping later values), filter non-finite, sort ascending."""
    by_date: dict[str, float] = {}
    for date_str, val in raw_points:
        if not date_str or val is None or not math.isfinite(val):
            continue
        d_clean = str(date_str)[:10]
        if len(d_clean) != 10:
            continue
        if min_date and d_clean < min_date:
            continue
        by_date[d_clean] = round(float(val), decimals)
    return [[d, by_date[d]] for d in sorted(by_date)]


def merge_points(
    base_pts: list[list[Any]],
    overlay_pts: list[list[Any]],
    min_date: str | None = None,
    decimals: int = 4,
) -> list[list[Any]]:
    """Merge two series so overlay_pts takes precedence on overlapping dates."""
    raw: list[tuple[str, float]] = [(str(p[0]), float(p[1])) for p in base_pts]
    raw.extend((str(p[0]), float(p[1])) for p in overlay_pts)
    return clean_points(raw, min_date=min_date, decimals=decimals)


def build_date_map(points: list[list[Any]]) -> dict[str, float]:
    return {str(p[0]): float(p[1]) for p in points}


def find_value_on_or_before(
    points: list[list[Any]], target_date: dt.date, max_lag_days: int = 3650
) -> tuple[str, float] | None:
    if not points:
        return None
    target_str = target_date.isoformat()
    # Binary search for efficiency across 5Y daily backtest loops
    lo, hi = 0, len(points) - 1
    ans = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        if points[mid][0] <= target_str:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1
    if ans == -1:
        return None
    date_str = str(points[ans][0])
    lag = (target_date - parse_date(date_str)).days
    if lag <= max_lag_days:
        return date_str, float(points[ans][1])
    return None


def forward_fill_on_dates(
    target_dates: list[str],
    source_points: list[list[Any]],
    max_lag_days: int = 14,
) -> dict[str, float]:
    if not source_points or not target_dates:
        return {}
    result: dict[str, float] = {}
    src_idx = 0
    n = len(source_points)
    last_date: dt.date | None = None
    last_val: float | None = None

    for t_str in target_dates:
        while src_idx < n and source_points[src_idx][0] <= t_str:
            last_date = parse_date(source_points[src_idx][0])
            last_val = float(source_points[src_idx][1])
            src_idx += 1
        if last_date is not None and last_val is not None:
            t_date = parse_date(t_str)
            if (t_date - last_date).days <= max_lag_days:
                result[t_str] = last_val
    return result


def compute_ma(points: list[list[Any]], window: int) -> float | None:
    if len(points) < window:
        return None
    vals = [float(p[1]) for p in points[-window:]]
    return sum(vals) / window


def compute_percentile(
    points: list[list[Any]],
    lookback_years: int | None = None,
    as_of_date: str | None = None,
) -> float | None:
    if not points:
        return None
    pts = points
    if as_of_date is not None:
        pts = [p for p in points if p[0] <= as_of_date]
        if not pts:
            return None
    subset = pts
    if lookback_years is not None:
        latest_d = parse_date(pts[-1][0])
        cutoff = (latest_d - dt.timedelta(days=int(lookback_years * 365.25))).isoformat()
        filtered = [p for p in pts if p[0] >= cutoff]
        if len(filtered) >= 8:
            subset = filtered
    vals = [float(p[1]) for p in subset]
    latest = vals[-1]
    if len(vals) == 1:
        return 50.0
    below_or_eq = sum(1 for v in vals if v <= latest)
    return round((below_or_eq / len(vals)) * 100.0, 1)


def compute_zscore(
    points: list[list[Any]],
    lookback_days: int = 365,
    as_of_date: str | None = None,
) -> float | None:
    if not points:
        return None
    pts = points if as_of_date is None else [p for p in points if p[0] <= as_of_date]
    if len(pts) < 10:
        return None
    latest_d = parse_date(pts[-1][0])
    cutoff = (latest_d - dt.timedelta(days=lookback_days)).isoformat()
    subset = [float(p[1]) for p in pts if p[0] >= cutoff]
    if len(subset) < 8:
        subset = [float(p[1]) for p in pts[-min(len(pts), 60) :]]
    if len(subset) < 5:
        return None
    mean_v = statistics.mean(subset)
    std_v = statistics.pstdev(subset)
    if std_v < 1e-9:
        return 0.0
    return round(clamp((subset[-1] - mean_v) / std_v, -4.5, 4.5), 2)


def compute_changes(
    series_key: str, points: list[list[Any]]
) -> tuple[float | None, float | None, float | None]:
    if len(points) < 2:
        return None, None, None

    latest_date = parse_date(points[-1][0])
    latest_val = float(points[-1][1])
    use_diff = series_key in DIFF_CHANGE_SERIES

    def calc(prev_val: float | None) -> float | None:
        if prev_val is None:
            return None
        if use_diff:
            return round(latest_val - prev_val, 3)
        if math.isclose(prev_val, 0.0, abs_tol=1e-9):
            return None
        return round(((latest_val - prev_val) / abs(prev_val)) * 100.0, 2)

    c1d: float | None = None
    if series_key not in WEEKLY_SERIES and series_key not in MONTHLY_SERIES and series_key not in QUARTERLY_SERIES:
        prev_d = parse_date(points[-2][0])
        if (latest_date - prev_d).days <= 10:
            c1d = calc(float(points[-2][1]))

    c4w: float | None = None
    if series_key not in QUARTERLY_SERIES:
        p4w = find_value_on_or_before(
            points,
            latest_date - dt.timedelta(days=28),
            max_lag_days=45 if series_key in MONTHLY_SERIES else 21,
        )
        if p4w is not None:
            c4w = calc(p4w[1])

    p13w = find_value_on_or_before(
        points,
        latest_date - dt.timedelta(days=91),
        max_lag_days=120 if series_key in (QUARTERLY_SERIES | MONTHLY_SERIES) else 45,
    )
    c13w = calc(p13w[1]) if p13w is not None else None

    return c1d, c4w, c13w


def load_previous_histories(output_dir: Path) -> dict[str, dict[str, list[list[Any]]]]:
    """Load previously saved history JSON files for safe carry-forward on upstream outages."""
    out: dict[str, dict[str, list[list[Any]]]] = {}
    hist_dir = output_dir / "history"
    for mod in ("macro", "equities", "gold", "crypto"):
        path = hist_dir / f"{mod}.json"
        mod_map: dict[str, list[list[Any]]] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k, v in data.items():
                        pts = v.get("points") if isinstance(v, dict) else None
                        if isinstance(pts, list) and pts:
                            mod_map[k] = pts
            except Exception:  # noqa: BLE001
                pass
        out[mod] = mod_map
    return out


# ---------------------------------------------------------------------------
# First-Party Official US Government & Public Market Fetchers
# ---------------------------------------------------------------------------

def fetch_fed_ddp_table(rel: str, series_hash: str, lastobs: int = 1200) -> dict[str, list[tuple[str, float]]]:
    """Fetch an official Federal Reserve Board DDP CSV package and map column code -> [(YYYY-MM-DD, float)]."""
    url = (
        f"https://www.federalreserve.gov/datadownload/Output.aspx"
        f"?rel={urllib.parse.quote(rel)}&series={urllib.parse.quote(series_hash)}"
        f"&lastobs={lastobs}&from=&to=&filetype=csv&label=include&layout=seriescolumn"
    )
    raw = http_get(url, timeout=28, retries=2).decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(raw)))
    if len(rows) < 7:
        raise ValueError(f"Fed DDP {rel}/{series_hash} returned too few rows ({len(rows)})")

    # Row 5 (0-indexed) has "Time Period" + short series codes (e.g. RESPPMA_N.WW, B1048NCBA);
    # fallback to stripping prefix from "Unique Identifier:" row if needed.
    code_row_idx = 5
    for idx in range(min(8, len(rows))):
        c0 = rows[idx][0].strip().lower() if rows[idx] else ""
        if c0.startswith("time period"):
            code_row_idx = idx
            break

    codes = [c.strip().split("/")[-1] for c in rows[code_row_idx]]
    series_map: dict[str, list[tuple[str, float]]] = {c: [] for c in codes[1:] if c}
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    for row in rows[code_row_idx + 1 :]:
        if len(row) < 2:
            continue
        d_str = row[0].strip()[:10]
        if not date_re.match(d_str):
            continue
        for col_i in range(1, min(len(codes), len(row))):
            code = codes[col_i]
            if not code:
                continue
            v_str = row[col_i].strip()
            if v_str in ("", "ND", "NA", "NaN", "nan", "."):
                continue
            try:
                val = float(v_str)
                if math.isfinite(val):
                    series_map[code].append((d_str, val))
            except ValueError:
                continue
    return series_map


def fetch_nyfed_rate(endpoint: str, start_date: str = "2018-04-01") -> list[dict[str, Any]]:
    """Fetch official NY Fed reference rate JSON (SOFR, EFFR, etc.) via search.json."""
    url = f"https://markets.newyorkfed.org/api/rates/{endpoint}/search.json?startDate={start_date}"
    raw = http_get(url, timeout=22, retries=2, user_agent=None).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    rates = payload.get("refRates") or []
    if not rates:
        raise ValueError(f"NY Fed {endpoint} returned empty refRates")
    return rates


def fetch_nyfed_repo_ops(op_family: str, op_type_filter: str, last_n: int = 1000) -> list[tuple[str, float]]:
    """Fetch NY Fed Repo (SRF) or Reverse Repo (ON RRP) daily accepted totals ($B)."""
    capped_n = min(int(last_n), 1000)
    url = f"https://markets.newyorkfed.org/api/rp/{op_family}/all/results/last/{capped_n}.json"
    raw = http_get(url, timeout=24, retries=2, user_agent=None).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    ops = payload.get("repo", {}).get("operations") or []
    if not ops:
        raise ValueError(f"NY Fed {op_family} returned empty operations")
    by_day: dict[str, float] = {}
    want = op_type_filter.lower()
    for op in ops:
        if str(op.get("operationType") or "").lower() != want:
            continue
        d_str = str(op.get("operationDate") or "").strip()[:10]
        if len(d_str) != 10:
            continue
        try:
            amt_b = float(op.get("totalAmtAccepted") or 0.0) / 1e9
            if math.isfinite(amt_b) and amt_b >= 0:
                by_day[d_str] = by_day.get(d_str, 0.0) + amt_b
        except (TypeError, ValueError):
            continue
    if not by_day:
        raise ValueError(f"NY Fed {op_family} yielded zero valid daily rows")
    return sorted((d, round(v, 3)) for d, v in by_day.items())


def fetch_treasury_daily_curves(
    curve_type: str, years: list[int]
) -> dict[str, list[tuple[str, float]]]:
    """Fetch official US Treasury daily nominal or real (TIPS) yield curve CSV across multiple years."""
    out: dict[str, list[tuple[str, float]]] = {}

    def _one_year(yr: int) -> tuple[int, list[list[str]]]:
        url = (
            f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"daily-treasury-rates.csv/{yr}/all?type={curve_type}&field_tdr_date_value={yr}&page&_format=csv"
        )
        raw = http_get(url, timeout=18, retries=1).decode("utf-8", errors="replace")
        return yr, list(csv.reader(io.StringIO(raw)))

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_one_year, yr) for yr in years]
        for fut in concurrent.futures.as_completed(futs):
            try:
                _, rows = fut.result()
            except Exception:  # noqa: BLE001
                continue
            if len(rows) < 2:
                continue
            headers = [h.strip().strip('"').upper() for h in rows[0]]
            for row in rows[1:]:
                if len(row) < 2:
                    continue
                d_raw = row[0].strip()
                try:
                    d_iso = dt.datetime.strptime(d_raw, "%m/%d/%Y").date().isoformat()
                except ValueError:
                    continue
                for col_i in range(1, min(len(headers), len(row))):
                    v_str = row[col_i].strip()
                    if not v_str or v_str.upper() == "N/A":
                        continue
                    try:
                        val = float(v_str)
                        if math.isfinite(val):
                            out.setdefault(headers[col_i], []).append((d_iso, val))
                    except ValueError:
                        continue
    return out


def fetch_treasury_daily_tga(page_size: int = 2000) -> list[tuple[str, float]]:
    """Fetch official Daily TGA Closing Balance ($B) from US Treasury Fiscal Data DTS API."""
    url = (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/"
        "operating_cash_balance?filter=account_type:in:(Treasury%20General%20Account%20(TGA)%20Closing%20Balance,"
        "Federal%20Reserve%20Account)&sort=-record_date&page[size]=" + str(page_size)
    )
    raw = http_get(url, timeout=22, retries=2).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    data = payload.get("data") or []
    out: list[tuple[str, float]] = []
    for row in data:
        d_str = str(row.get("record_date") or "")[:10]
        if len(d_str) != 10:
            continue
        # Modern DTS rows put Closing Balance value in open_today_bal; legacy rows use close_today_bal
        raw_val = row.get("close_today_bal")
        if raw_val in (None, "", "null"):
            raw_val = row.get("open_today_bal")
        if raw_val in (None, "", "null"):
            continue
        try:
            val_b = float(raw_val) / 1000.0
            if math.isfinite(val_b) and val_b > 0:
                out.append((d_str, val_b))
        except (TypeError, ValueError):
            continue
    if not out:
        raise ValueError("Treasury Fiscal Data TGA returned zero rows")
    return out


def fetch_treasury_bills_share(page_size: int = 2500) -> list[tuple[str, float]]:
    """Fetch official Monthly Treasury Bills % of Total Marketable Debt from MSPD Table 1."""
    url = (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/debt/mspd/"
        "mspd_table_1?filter=security_type_desc:in:(Marketable,Total%20Marketable)&sort=-record_date&page[size]="
        + str(page_size)
    )
    raw = http_get(url, timeout=22, retries=2).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    rows = payload.get("data") or []
    bills_by_date: dict[str, float] = {}
    total_by_date: dict[str, float] = {}
    for row in rows:
        d_str = str(row.get("record_date") or "")[:10]
        stype = str(row.get("security_type_desc") or "").strip()
        sclass = str(row.get("security_class_desc") or "").strip()
        amt_raw = row.get("total_mil_amt")
        if not d_str or amt_raw in (None, "", "null"):
            continue
        try:
            amt = float(amt_raw)
        except ValueError:
            continue
        if stype == "Marketable" and sclass == "Bills":
            bills_by_date[d_str] = amt
        elif stype == "Total Marketable":
            total_by_date[d_str] = amt
    out: list[tuple[str, float]] = []
    for d_str, bills_amt in bills_by_date.items():
        tot = total_by_date.get(d_str)
        if tot and tot > 0:
            out.append((d_str, (bills_amt / tot) * 100.0))
    if not out:
        raise ValueError("Treasury MSPD Bills Share yielded zero rows")
    return out


def fetch_chicagofed_nfci() -> list[tuple[str, float]]:
    """Fetch Chicago Fed NFCI directly from chicagofed.org."""
    url = "https://www.chicagofed.org/-/media/publications/nfci/nfci-data-series-csv.csv"
    raw = http_get(url, timeout=18, retries=1).decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(raw)))
    if len(rows) < 2:
        raise ValueError("Chicago Fed NFCI returned empty CSV")
    out: list[tuple[str, float]] = []
    for row in rows[1:]:
        if len(row) < 2:
            continue
        try:
            d_iso = dt.datetime.strptime(row[0].strip(), "%m/%d/%Y").date().isoformat()
            val = float(row[1].strip())
            if math.isfinite(val):
                out.append((d_iso, val))
        except ValueError:
            continue
    if not out:
        raise ValueError("Chicago Fed NFCI had zero valid rows")
    return out


def fetch_fred_series(series_id: str) -> list[tuple[str, float]]:
    """Fetch FRED series via official FRED REST API (if FRED_API_KEY set) else fredgraph CSV."""
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if api_key:
        url = (
            f"https://api.stlouisfed.org/fred/series/observations"
            f"?series_id={urllib.parse.quote(series_id)}&api_key={urllib.parse.quote(api_key)}&file_type=json"
        )
        raw = http_get(url, timeout=20, retries=1).decode("utf-8", errors="replace")
        payload = json.loads(raw)
        obs = payload.get("observations") or []
        out: list[tuple[str, float]] = []
        for item in obs:
            d_str = str(item.get("date") or "")[:10]
            v_str = str(item.get("value") or "").strip()
            if not d_str or v_str in ("", ".", "NaN", "nan"):
                continue
            try:
                val = float(v_str)
                if math.isfinite(val):
                    out.append((d_str, val))
            except ValueError:
                continue
        if out:
            return out

    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={urllib.parse.quote(series_id)}"
    raw = http_get(url, timeout=15, retries=0).decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw))
    rows = list(reader)
    if len(rows) < 2:
        raise ValueError(f"FRED {series_id} returned empty CSV")
    out = []
    for row in rows[1:]:
        if len(row) < 2:
            continue
        date_str = row[0].strip()
        val_str = row[1].strip()
        if not date_str or val_str in ("", ".", "NaN", "nan"):
            continue
        try:
            val = float(val_str)
            if math.isfinite(val):
                out.append((date_str, val))
        except ValueError:
            continue
    if not out:
        raise ValueError(f"FRED {series_id} had zero valid numeric rows")
    return out


def fetch_yahoo_series(symbol: str, range_str: str = "10y") -> tuple[list[tuple[str, float]], dict[str, Any]]:
    encoded = urllib.parse.quote(symbol, safe="")
    raw = ""
    last_err: Exception | None = None
    for host in ("query2.finance.yahoo.com", "query1.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{encoded}?range={range_str}&interval=1d"
        try:
            raw = http_get(url, timeout=20, retries=1).decode("utf-8", errors="replace")
            break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(0.4)
    if not raw:
        assert last_err is not None
        raise last_err
    payload = json.loads(raw)
    results = payload.get("chart", {}).get("result") or []
    if not results:
        err = payload.get("chart", {}).get("error")
        raise ValueError(f"Yahoo {symbol} returned no result: {err}")
    res = results[0]
    meta = res.get("meta") or {}
    timestamps = res.get("timestamp") or []
    quotes = (res.get("indicators", {}).get("quote") or [{}])[0]
    closes = quotes.get("close") or []
    out: list[tuple[str, float]] = []
    for ts, close in zip(timestamps, closes):
        if ts is None or close is None:
            continue
        try:
            val = float(close)
            if not math.isfinite(val):
                continue
            d_str = dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc).strftime("%Y-%m-%d")
            out.append((d_str, val))
        except (TypeError, ValueError):
            continue
    if not out:
        raise ValueError(f"Yahoo {symbol} had zero valid close prices")
    return out, meta


def fetch_multpl_pe() -> list[tuple[str, float]]:
    url = "https://www.multpl.com/s-p-500-pe-ratio/table/by-month"
    html = http_get(url, timeout=15, retries=1).decode("utf-8", errors="replace")
    row_pattern = re.compile(
        r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>",
        re.DOTALL | re.IGNORECASE,
    )
    tag_re = re.compile(r"<[^>]+>")
    num_re = re.compile(r"([0-9]+(?:\.[0-9]+)?)")

    out: list[tuple[str, float]] = []
    for d_cell, v_cell in row_pattern.findall(html):
        d_clean = tag_re.sub("", d_cell).replace("\xa0", " ").strip()
        v_clean = tag_re.sub("", v_cell).replace("\xa0", " ").strip()
        m = num_re.search(v_clean)
        if not m:
            continue
        try:
            parsed_d = dt.datetime.strptime(d_clean, "%b %d, %Y").date().isoformat()
            val = float(m.group(1))
            if math.isfinite(val) and val > 0:
                out.append((parsed_d, val))
        except ValueError:
            continue
    if not out:
        raise ValueError("Multpl HTML table yielded zero rows")
    out.sort(key=lambda x: x[0])
    return out


def fetch_defillama_stablecoins() -> list[tuple[str, float]]:
    url = "https://stablecoins.llama.fi/stablecoincharts/all"
    raw = http_get(url, timeout=15, retries=1).decode("utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, list) or not data:
        raise ValueError("DefiLlama stablecoincharts returned invalid payload")
    out: list[tuple[str, float]] = []
    for entry in data:
        ts_raw = entry.get("date")
        circ = entry.get("totalCirculatingUSD") or entry.get("totalCirculating") or {}
        usd = circ.get("peggedUSD")
        if ts_raw is None or usd is None:
            continue
        try:
            ts = int(ts_raw)
            val_b = float(usd) / 1e9
            if math.isfinite(val_b) and val_b > 0:
                d_str = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")
                out.append((d_str, val_b))
        except (TypeError, ValueError):
            continue
    if not out:
        raise ValueError("DefiLlama stablecoincharts had zero valid rows")
    return out


def fetch_fear_greed() -> tuple[list[tuple[str, float]], str]:
    url = "https://api.alternative.me/fng/?limit=365"
    raw = http_get(url, timeout=15, retries=1).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    items = payload.get("data") or []
    if not items:
        raise ValueError("Alternative.me FnG returned empty data")
    out: list[tuple[str, float]] = []
    latest_label = ""
    latest_ts = -1
    for item in items:
        try:
            ts = int(item["timestamp"])
            val = float(item["value"])
            d_str = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")
            out.append((d_str, val))
            if ts > latest_ts:
                latest_ts = ts
                latest_label = str(item.get("value_classification") or "")
        except (KeyError, TypeError, ValueError):
            continue
    if not out:
        raise ValueError("Alternative.me FnG had zero valid items")
    return out, latest_label


def fetch_coingecko_btc_dominance() -> float:
    url = "https://api.coingecko.com/api/v3/global"
    raw = http_get(url, timeout=15, retries=1).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    pct = payload.get("data", {}).get("market_cap_percentage", {}).get("btc")
    if pct is None:
        raise ValueError("CoinGecko global missing btc dominance")
    return round(float(pct), 2)


def normalize_fomc_outcome_label(raw_label: str) -> str:
    s = raw_label.lower().strip()
    is_cut = any(k in s for k in ("decrease", "cut", "lower", "down", "降息"))
    is_hike = any(k in s for k in ("increase", "hike", "raise", "up", "加息"))
    is_hold = any(k in s for k in ("no change", "unchanged", "hold", "same", "0 bp", "维持"))

    if is_hold:
        return "维持不变"
    if is_cut:
        if any(k in s for k in ("50", "75", "100")):
            return "降息 50bp+"
        return "降息 25bp"
    if is_hike:
        return "加息 25bp+"
    return raw_label.strip()


def _parse_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def _extract_event_outcomes(event: dict[str, Any]) -> list[dict[str, Any]]:
    markets = event.get("markets") or []
    outcomes: list[dict[str, Any]] = []

    if len(markets) > 1:
        for m in markets:
            if m.get("closed"):
                continue
            raw_label = str(m.get("groupItemTitle") or m.get("question") or "").strip()
            if not raw_label:
                continue
            m_outcomes = [str(x).lower() for x in _parse_json_list(m.get("outcomes"))]
            m_prices = _parse_json_list(m.get("outcomePrices"))
            yes_prob: float | None = None
            if m_prices:
                if "yes" in m_outcomes:
                    idx = m_outcomes.index("yes")
                    if idx < len(m_prices):
                        yes_prob = float(m_prices[idx]) * 100.0
                else:
                    yes_prob = float(m_prices[0]) * 100.0
            if yes_prob is None or not math.isfinite(yes_prob):
                continue
            outcomes.append(
                {
                    "label": normalize_fomc_outcome_label(raw_label),
                    "raw_label": raw_label,
                    "probability": round(yes_prob, 1),
                }
            )
    elif len(markets) == 1:
        m = markets[0]
        m_outcomes = _parse_json_list(m.get("outcomes"))
        m_prices = _parse_json_list(m.get("outcomePrices"))
        for lbl, prc in zip(m_outcomes, m_prices):
            try:
                prob = float(prc) * 100.0
                raw_label = str(lbl).strip()
                outcomes.append(
                    {
                        "label": normalize_fomc_outcome_label(raw_label),
                        "raw_label": raw_label,
                        "probability": round(prob, 1),
                    }
                )
            except (TypeError, ValueError):
                continue

    order_priority = {"降息 50bp+": 0, "降息 25bp": 1, "维持不变": 2, "加息 25bp+": 3}
    merged: dict[str, dict[str, Any]] = {}
    for o in outcomes:
        lbl = o["label"]
        if lbl in merged:
            merged[lbl]["probability"] = round(merged[lbl]["probability"] + o["probability"], 1)
            merged[lbl]["raw_label"] = f"{merged[lbl]['raw_label']} / {o['raw_label']}"
        else:
            merged[lbl] = dict(o)

    return sorted(
        merged.values(),
        key=lambda x: (order_priority.get(x["label"], 99), -x["probability"]),
    )


def fetch_polymarket_fomc() -> list[dict[str, Any]]:
    urls = [
        "https://gamma-api.polymarket.com/events?tag_slug=fed-rates&active=true&closed=false&limit=30",
        "https://gamma-api.polymarket.com/events?active=true&closed=false&limit=100",
    ]
    events_by_key: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for url in urls:
        try:
            raw = http_get(url, timeout=15, retries=1).decode("utf-8", errors="replace")
            data = json.loads(raw)
            if isinstance(data, list):
                for ev in data:
                    key = str(ev.get("id") or ev.get("slug") or ev.get("title") or "")
                    if key:
                        events_by_key[key] = ev
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    if not events_by_key and errors:
        raise ValueError(f"Polymarket fetch failed: {'; '.join(errors)}")

    today_str = dt.datetime.now(dt.timezone.utc).date().isoformat()
    candidates: list[dict[str, Any]] = []

    for ev in events_by_key.values():
        if ev.get("closed"):
            continue
        title = str(ev.get("title") or "")
        slug = str(ev.get("slug") or "")
        text = f"{title} {slug}".lower()

        if not any(k in text for k in ("fed", "fomc", "interest rate", "rate cut", "rate decision")):
            continue
        if any(
            bad in text
            for bad in ("chair", "nominate", "fired", "resign", "how many", "emergency", "dissent", "decisions")
        ):
            continue

        end_date_raw = str(ev.get("endDate") or ev.get("end_date_iso") or "")
        end_date = end_date_raw[:10] if len(end_date_raw) >= 10 else ""
        if end_date and end_date < today_str:
            continue

        outcomes = _extract_event_outcomes(ev)
        normalized_set = {o["label"] for o in outcomes}
        if "维持不变" not in normalized_set or not (normalized_set & {"降息 50bp+", "降息 25bp", "加息 25bp+"}):
            continue

        vol_raw = ev.get("volume") or ev.get("volume24hr") or 0.0
        try:
            vol_usd = round(float(vol_raw), 0)
        except (TypeError, ValueError):
            vol_usd = 0.0

        candidates.append(
            {
                "title": title,
                "end_date": end_date or "TBD",
                "volume_usd": vol_usd,
                "url": f"https://polymarket.com/event/{slug}" if slug else "https://polymarket.com",
                "outcomes": outcomes,
            }
        )

    candidates.sort(key=lambda x: (x["end_date"], -x["volume_usd"]))
    return candidates[:2]


# ---------------------------------------------------------------------------
# Derived Series Computations
# ---------------------------------------------------------------------------

def compute_net_liquidity_series(
    walcl_pts: list[list[Any]],
    tga_pts: list[list[Any]],
    rrp_pts: list[list[Any]],
    min_date: str,
) -> list[list[Any]]:
    if not walcl_pts or not tga_pts or not rrp_pts:
        return []
    target_dates = sorted({p[0] for p in rrp_pts if p[0] >= min_date} | {p[0] for p in tga_pts if p[0] >= min_date})
    if not target_dates:
        return []
    walcl_ff = forward_fill_on_dates(target_dates, walcl_pts, max_lag_days=21)
    tga_ff = forward_fill_on_dates(target_dates, tga_pts, max_lag_days=21)
    rrp_ff = forward_fill_on_dates(target_dates, rrp_pts, max_lag_days=14)

    raw: list[tuple[str, float]] = []
    for d in target_dates:
        if d in walcl_ff and d in tga_ff and d in rrp_ff:
            raw.append((d, walcl_ff[d] - tga_ff[d] - rrp_ff[d]))
    return clean_points(raw, min_date=min_date, decimals=2)


def compute_ratio_series(
    num_pts: list[list[Any]],
    den_pts: list[list[Any]],
    multiplier: float = 1.0,
    decimals: int = 4,
    max_lag_days: int = 0,
) -> list[list[Any]]:
    if not num_pts or not den_pts:
        return []
    if max_lag_days > 0:
        den_map = forward_fill_on_dates([p[0] for p in num_pts], den_pts, max_lag_days=max_lag_days)
    else:
        den_map = build_date_map(den_pts)
    raw: list[tuple[str, float]] = []
    for d_str, n_val in num_pts:
        d_val = den_map.get(d_str)
        if d_val is not None and d_val > 0:
            raw.append((d_str, (float(n_val) / d_val) * multiplier))
    return clean_points(raw, decimals=decimals)


def extrapolate_hy_oas_with_etf(
    base_hy_pts: list[list[Any]],
    hyg_pts: list[list[Any]],
    ief_pts: list[list[Any]],
) -> tuple[list[list[Any]], bool]:
    """
    When FRED BAMLH0A0HYM2 is stale/unavailable, smoothly extend HY OAS forward
    using daily HYG/IEF credit-ratio excess return divided by effective HY spread duration (~3.8y).
    """
    if not base_hy_pts or not hyg_pts or not ief_pts:
        return base_hy_pts, False
    ratio_pts = compute_ratio_series(hyg_pts, ief_pts, multiplier=1.0, decimals=6)
    if not ratio_pts:
        return base_hy_pts, False
    last_hy_date = str(base_hy_pts[-1][0])
    last_hy_val = float(base_hy_pts[-1][1])
    anchor = find_value_on_or_before(ratio_pts, parse_date(last_hy_date), max_lag_days=10)
    if anchor is None or anchor[1] <= 0:
        return base_hy_pts, False

    anchor_ratio = anchor[1]
    extra: list[tuple[str, float]] = []
    # Empirical effective spread duration of HYG relative to IEF is ~3.8 years
    for d_str, r_val in ratio_pts:
        if d_str <= last_hy_date or r_val <= 0:
            continue
        log_ret = math.log(r_val / anchor_ratio)
        # HYG outperforming IEF -> spreads tighten (-); HYG underperforming -> spreads widen (+)
        est_oas = clamp(last_hy_val - (log_ret * 100.0) / 3.8, 2.0, 15.0)
        extra.append((d_str, est_oas))
    if not extra:
        return base_hy_pts, False
    merged = merge_points(base_hy_pts, [[d, v] for d, v in extra], decimals=2)
    return merged, True


def compute_sp500_pe_and_erp(
    multpl_raw: list[tuple[str, float]],
    prev_pe_pts: list[list[Any]],
    spy_pts: list[list[Any]],
    us10y_pts: list[list[Any]],
    min_date: str,
    warnings: list[str],
) -> tuple[list[list[Any]], list[list[Any]]]:
    if not spy_pts:
        return [], []

    spy_dates = [p[0] for p in spy_pts]
    spy_map = build_date_map(spy_pts)

    pe_daily_raw: list[tuple[str, float]] = []
    if multpl_raw:
        multpl_sorted = sorted(multpl_raw, key=lambda x: x[0])
        anchors: list[tuple[str, float, float]] = []
        for m_date, m_pe in multpl_sorted:
            if m_date < "2010-01-01":
                continue
            spy_match = find_value_on_or_before(spy_pts, parse_date(m_date), max_lag_days=14)
            if spy_match is not None and spy_match[1] > 0:
                anchors.append((m_date, m_pe, spy_match[1]))
        if anchors:
            a_idx = 0
            for d_str in spy_dates:
                if d_str < min_date:
                    continue
                while a_idx + 1 < len(anchors) and anchors[a_idx + 1][0] <= d_str:
                    a_idx += 1
                _, base_pe, base_spy = anchors[a_idx]
                cur_spy = spy_map[d_str]
                pe_est = base_pe * (cur_spy / base_spy)
                if 5.0 <= pe_est <= 120.0:
                    pe_daily_raw.append((d_str, pe_est))
    elif prev_pe_pts:
        # Smoothly anchor-extrapolate from previously captured Multpl/SPY P/E snapshot
        last_pe_d, last_pe_v = str(prev_pe_pts[-1][0]), float(prev_pe_pts[-1][1])
        spy_anchor = find_value_on_or_before(spy_pts, parse_date(last_pe_d), max_lag_days=10)
        pe_daily_raw.extend((str(p[0]), float(p[1])) for p in prev_pe_pts if str(p[0]) >= min_date)
        if spy_anchor and spy_anchor[1] > 0:
            for d_str in spy_dates:
                if d_str > last_pe_d:
                    pe_daily_raw.append((d_str, clamp(last_pe_v * (spy_map[d_str] / spy_anchor[1]), 8.0, 80.0)))
        warnings.append("Multpl S&P 500 P/E unavailable; anchor-extrapolated from prior snapshot + live SPY.")

    if not pe_daily_raw:
        warnings.append("Multpl S&P 500 P/E unavailable; using SPY price-implied P/E fallback.")
        for d_str in spy_dates:
            if d_str >= min_date:
                pe_daily_raw.append((d_str, clamp(spy_map[d_str] / 21.8, 12.0, 45.0)))

    pe_pts = clean_points(pe_daily_raw, min_date=min_date, decimals=2)

    if not us10y_pts:
        return pe_pts, []

    us10y_ff = forward_fill_on_dates([p[0] for p in pe_pts], us10y_pts, max_lag_days=7)
    erp_raw: list[tuple[str, float]] = []
    for d_str, pe_val in pe_pts:
        y10 = us10y_ff.get(d_str)
        if y10 is not None and pe_val > 0:
            erp_raw.append((d_str, (100.0 / pe_val) - y10))
    erp_pts = clean_points(erp_raw, min_date=min_date, decimals=2)
    return pe_pts, erp_pts


def compute_m7_share_series(
    yahoo_series: dict[str, list[list[Any]]],
    spy_pts: list[list[Any]],
    m7_shares: dict[str, float],
) -> list[list[Any]]:
    if not spy_pts:
        return []
    m7_maps: dict[str, dict[str, float]] = {}
    for sym in M7_SHARES_B:
        pts = yahoo_series.get(sym)
        if not pts:
            return []
        m7_maps[sym] = build_date_map(pts)

    raw: list[tuple[str, float]] = []
    for d_str, spy_p in spy_pts:
        if spy_p <= 0:
            continue
        m7_mcap_b = 0.0
        complete = True
        for sym, sh_b in m7_shares.items():
            px = m7_maps[sym].get(d_str)
            if px is None:
                complete = False
                break
            m7_mcap_b += px * sh_b
        if complete:
            sp500_mcap_b = spy_p * SPY_EQUIV_SHARES_B
            share_pct = (m7_mcap_b / sp500_mcap_b) * 100.0
            if 1.0 <= share_pct <= 85.0:
                raw.append((d_str, share_pct))
    return clean_points(raw, decimals=2)


def compute_mstr_mnav_series(
    mstr_pts: list[list[Any]],
    btc_pts: list[list[Any]],
    baseline: dict[str, Any],
) -> tuple[list[list[Any]], list[list[Any]]]:
    if not mstr_pts or not btc_pts:
        return [], []
    btc_map = build_date_map(btc_pts)

    milestones = sorted(
        baseline.get("historical_milestones") or [],
        key=lambda x: str(x["date"]),
    )
    latest_params = (
        float(baseline["holdings_btc"]),
        float(baseline["basic_shares_m"]),
        float(baseline["diluted_shares_m"]),
        float(baseline["net_debt_pref_usd_b"]),
    )

    def params_for_date(d_str: str) -> tuple[float, float, float, float]:
        if not milestones or d_str >= str(baseline.get("holdings_as_of", "")):
            return latest_params
        if d_str <= str(milestones[0]["date"]):
            m0 = milestones[0]
            return (
                float(m0["holdings_btc"]),
                float(m0["basic_shares_m"]),
                float(m0["diluted_shares_m"]),
                float(m0["net_debt_pref_usd_b"]),
            )
        for idx in range(len(milestones) - 1):
            a, b = milestones[idx], milestones[idx + 1]
            if str(a["date"]) <= d_str <= str(b["date"]):
                da = parse_date(str(a["date"]))
                db = parse_date(str(b["date"]))
                span = max(1, (db - da).days)
                t = (parse_date(d_str) - da).days / span
                return (
                    float(a["holdings_btc"]) + t * (float(b["holdings_btc"]) - float(a["holdings_btc"])),
                    float(a["basic_shares_m"]) + t * (float(b["basic_shares_m"]) - float(a["basic_shares_m"])),
                    float(a["diluted_shares_m"]) + t * (float(b["diluted_shares_m"]) - float(a["diluted_shares_m"])),
                    float(a["net_debt_pref_usd_b"]) + t * (float(b["net_debt_pref_usd_b"]) - float(a["net_debt_pref_usd_b"])),
                )
        return latest_params

    basic_raw: list[tuple[str, float]] = []
    diluted_raw: list[tuple[str, float]] = []
    for d_str, mstr_p in mstr_pts:
        if d_str < "2021-01-01":
            continue
        btc_p = btc_map.get(d_str)
        if btc_p is None or btc_p <= 0 or mstr_p <= 0:
            continue
        holdings_btc, basic_sh_m, diluted_sh_m, net_debt_b = params_for_date(d_str)
        btc_nav = holdings_btc * btc_p
        if btc_nav <= 0:
            continue
        mnav_b = (mstr_p * basic_sh_m * 1e6) / btc_nav
        mnav_d = (mstr_p * diluted_sh_m * 1e6 + net_debt_b * 1e9) / btc_nav
        basic_raw.append((d_str, mnav_b))
        diluted_raw.append((d_str, mnav_d))

    return clean_points(basic_raw, decimals=3), clean_points(diluted_raw, decimals=3)


def compute_rv20_series(price_pts: list[list[Any]]) -> list[list[Any]]:
    if len(price_pts) < 22:
        return []
    log_rets: list[tuple[str, float]] = []
    for i in range(1, len(price_pts)):
        p_prev = float(price_pts[i - 1][1])
        p_cur = float(price_pts[i][1])
        if p_prev > 0 and p_cur > 0:
            log_rets.append((str(price_pts[i][0]), math.log(p_cur / p_prev)))

    raw: list[tuple[str, float]] = []
    for i in range(19, len(log_rets)):
        window = [r for _, r in log_rets[i - 19 : i + 1]]
        if len(window) == 20:
            rv = statistics.stdev(window) * math.sqrt(252.0) * 100.0
            raw.append((log_rets[i][0], rv))
    return clean_points(raw, decimals=2)


def compute_recession_bands(
    usrec_raw: list[tuple[str, float]],
    min_date: str = "1976-01-01",
) -> list[list[str]]:
    if not usrec_raw:
        return list(CANONICAL_NBER_RECESSIONS)
    rows = sorted((d[:10], float(v)) for d, v in usrec_raw if d[:10] >= min_date)
    bands: list[list[str]] = []
    start: str | None = None
    last_in: str | None = None
    for d_str, val in rows:
        is_rec = val >= 0.5
        if is_rec:
            if start is None:
                start = d_str
            last_in = d_str
        else:
            if start is not None and last_in is not None:
                bands.append([start, d_str])
                start = None
                last_in = None
    if start is not None and last_in is not None:
        bands.append([start, last_in])
    return bands or list(CANONICAL_NBER_RECESSIONS)


# ---------------------------------------------------------------------------
# Macro + Micro Dual-Layer Liquidity Thermometer v2.0 & Lens Engine
# ---------------------------------------------------------------------------

def score_to_light(score: float, green_min: float = 65.0, yellow_min: float = 35.0) -> str:
    if score >= green_min:
        return "green"
    if score >= yellow_min:
        return "yellow"
    return "red"


def compute_srf_summary(
    srf_pts: list[list[Any]],
    rrp_pts: list[list[Any]],
    sofr_iorb_pts: list[list[Any]],
    reserve_buf_pts: list[list[Any]],
    bank_cash_pts: list[list[Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    plumb_cfg = config.get("thermometer", {}).get("overlays", {}).get("plumbing_fragility", {})
    warn_b = float(plumb_cfg.get("srf_peak_20d_warn_usd_b", 10.0))
    severe_b = float(plumb_cfg.get("srf_peak_20d_severe_usd_b", 25.0))
    rrp_dep_thr = float(plumb_cfg.get("rrp_depleted_usd_b", 50.0))
    nonzero_warn = float(plumb_cfg.get("srf_nonzero_90d_warn_pct", 6.0))

    rrp_latest = round(float(rrp_pts[-1][1]), 2) if rrp_pts else None
    rrp_depleted = bool(rrp_latest is not None and rrp_latest < rrp_dep_thr)
    sofr_iorb_latest = round(float(sofr_iorb_pts[-1][1]), 1) if sofr_iorb_pts else None
    reserve_buf_latest = round(float(reserve_buf_pts[-1][1]), 2) if reserve_buf_pts else None
    bank_cash_latest = round(float(bank_cash_pts[-1][1]), 2) if bank_cash_pts else None

    if not srf_pts:
        return {
            "latest_usd_b": None,
            "latest_date": "",
            "peak_5d_usd_b": None,
            "peak_10d_usd_b": None,
            "peak_20d_usd_b": None,
            "active_days_20d": 0,
            "nonzero_days_90d": 0,
            "nonzero_ratio_90d_pct": 0.0,
            "rrp_latest_usd_b": rrp_latest,
            "rrp_depleted": rrp_depleted,
            "sofr_iorb_bps": sofr_iorb_latest,
            "reserve_buffer_pct": reserve_buf_latest,
            "bank_cash_buffer_pct": bank_cash_latest,
            "status_label": "暂无数据",
            "status_tone": "neutral",
        }

    latest_date = str(srf_pts[-1][0])
    latest_val = round(float(srf_pts[-1][1]), 3)
    vals_5 = [float(p[1]) for p in srf_pts[-5:]]
    vals_10 = [float(p[1]) for p in srf_pts[-10:]]
    vals_20 = [float(p[1]) for p in srf_pts[-20:]]

    # 90-calendar-day non-zero frequency (captures persistent plumbing friction without a 10-day cliff!)
    cutoff_90 = (parse_date(latest_date) - dt.timedelta(days=90)).isoformat()
    vals_90 = [float(p[1]) for p in srf_pts if str(p[0]) >= cutoff_90]
    nonzero_days_90 = sum(1 for v in vals_90 if v >= 0.05)
    nonzero_ratio_90 = round((nonzero_days_90 / max(1, len(vals_90))) * 100.0, 1)

    peak_5 = round(max(vals_5), 2)
    peak_10 = round(max(vals_10), 2)
    peak_20 = round(max(vals_20), 2)
    active_days_20 = sum(1 for v in vals_20 if v >= 0.5)

    sofr_stress = sofr_iorb_latest is not None and sofr_iorb_latest >= 0.0
    if (
        peak_20 >= severe_b
        or (nonzero_ratio_90 >= nonzero_warn and rrp_depleted and sofr_stress)
        or (sofr_iorb_latest is not None and sofr_iorb_latest >= 2.0 and rrp_depleted)
    ):
        status_label = "短端管道吃紧 · 缓冲偏薄"
        status_tone = "red"
    elif peak_20 >= warn_b or active_days_20 >= 3 or nonzero_ratio_90 >= nonzero_warn or sofr_stress:
        status_label = "短端资金脉冲 · 留意摩擦"
        status_tone = "yellow"
    else:
        status_label = "短端资金面平稳"
        status_tone = "green"

    return {
        "latest_usd_b": latest_val,
        "latest_date": latest_date,
        "peak_5d_usd_b": peak_5,
        "peak_10d_usd_b": peak_10,
        "peak_20d_usd_b": peak_20,
        "active_days_20d": active_days_20,
        "nonzero_days_90d": nonzero_days_90,
        "nonzero_ratio_90d_pct": nonzero_ratio_90,
        "rrp_latest_usd_b": rrp_latest,
        "rrp_depleted": rrp_depleted,
        "sofr_iorb_bps": sofr_iorb_latest,
        "reserve_buffer_pct": reserve_buf_latest,
        "bank_cash_buffer_pct": bank_cash_latest,
        "status_label": status_label,
        "status_tone": status_tone,
    }


def build_trend_aware_advice(
    overall_light: str,
    matrix: dict[str, dict[str, Any]] | None,
    adjustments: list[dict[str, Any]],
    guardrail_reason: str | None = None,
) -> str:
    green_assets: list[str] = []
    yellow_assets: list[str] = []
    label_map = {
        "equities": "美股/半导体",
        "gold": "黄金",
        "crypto": "BTC",
    }
    if matrix:
        for k in ("equities", "gold", "crypto"):
            card = matrix.get(k)
            if not card:
                continue
            if card.get("light") == "green":
                green_assets.append(label_map[k])
            elif card.get("light") == "yellow":
                yellow_assets.append(label_map[k])

    active_penalties = [a["name"] for a in adjustments if float(a.get("penalty", 0.0)) > 0]
    tags = list(active_penalties)
    if guardrail_reason:
        tags.append(guardrail_reason)
    pressure_prefix = f"（叠加{' + '.join(tags)}）" if tags else ""

    if overall_light == "red":
        if green_assets:
            return (
                f"宏观与微观美元流动性同步收紧{pressure_prefix}，严控总仓位与杠杆；"
                f"严禁逆势抄底空头资产，仅可极轻仓跟踪少数仍维持右侧多头的方向（{'、'.join(green_assets)}）。"
            )
        return (
            f"宏观利率与微观融资管道共振紧缩{pressure_prefix}，当前美股、黄金、加密均处空头/回调趋势，"
            "严禁逆势左侧抄底；优先持有美元现金与超短债防守并降杠杆，耐心等待流动性拐点或均线右侧站稳。"
        )

    if overall_light == "yellow":
        if green_assets:
            return (
                f"宏观总量与微观融资呈现分化{pressure_prefix}，严控杠杆与追高，"
                f"仅顺势聚焦右侧多头排列板块（{'、'.join(green_assets)}），严格回避空头下跌标的。"
            )
        if yellow_assets:
            return (
                f"宏观流动性中性偏弱{pressure_prefix}，暂无明确多头主线（{'、'.join(yellow_assets)}处于震荡），"
                "切忌逆势抄底空头板块，建议轻仓观望并等待价格右侧站稳均线。"
            )
        return (
            f"宏观流动性中性偏弱{pressure_prefix}，且美股、黄金、加密均处空头/弱势回调，"
            "严禁逆势接飞刀；以现金防守观望为主，待均线重新转多后再做右侧介入。"
        )

    if green_assets:
        return (
            f"宏观总闸与微观融资同步顺风，可围绕当前已形成右侧多头的主线（{'、'.join(green_assets)}）顺势布局。"
        )
    return (
        "宏观与微观流动性已转向宽松顺风，但资产价格尚处筑底修复期，等待核心标的重新站稳 MA20/MA50 形成右侧确认后再分批介入。"
    )


def _score_point_in_time(
    as_of: str,
    macro: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    config: dict[str, Any],
    next_hike_prob: float | None = None,
) -> dict[str, Any]:
    """
    Core point-in-time Macro + Micro Liquidity v2.0 scoring function.
    Used BOTH for today's live dashboard AND for 5Y daily historical curve backtesting.
    Returns 0-100 where HIGHER = LOOSER (green >= 65, yellow 35-65, red < 35).
    """
    t_cfg = config["thermometer"]
    weights_cfg = t_cfg["weights"]
    rules = t_cfg["rules"]
    overlays_cfg = t_cfg.get("overlays") or {}
    guard_cfg = t_cfg.get("guardrails") or {}
    green_min = float(t_cfg["lights"].get("green_min", 65))
    yellow_min = float(t_cfg["lights"].get("yellow_min", 35))

    as_of_d = parse_date(as_of)

    def latest_val(pts: list[list[Any]], max_lag: int = 35) -> float | None:
        res = find_value_on_or_before(pts, as_of_d, max_lag_days=max_lag)
        return res[1] if res is not None else None

    def delta_pct(pts: list[list[Any]], days: int, max_lag: int = 21) -> float | None:
        cur = find_value_on_or_before(pts, as_of_d, max_lag_days=30)
        prev = find_value_on_or_before(pts, as_of_d - dt.timedelta(days=days), max_lag_days=max_lag)
        if cur is None or prev is None or abs(prev[1]) < 1e-9:
            return None
        return ((cur[1] - prev[1]) / abs(prev[1])) * 100.0

    def delta_diff(pts: list[list[Any]], days: int, max_lag: int = 21) -> float | None:
        cur = find_value_on_or_before(pts, as_of_d, max_lag_days=30)
        prev = find_value_on_or_before(pts, as_of_d - dt.timedelta(days=days), max_lag_days=max_lag)
        if cur is None or prev is None:
            return None
        return cur[1] - prev[1]

    # ------------------------------------------------------------------
    # Pillar 1: Reserves & Quantity (Net Liq Flow+Stock + Reserve Buffer + ON RRP Fragility)
    # ------------------------------------------------------------------
    r1 = rules["reserves_quantity"]
    nl_pts = macro.get("net_liquidity", [])
    rb_pts = macro.get("reserve_buffer", [])
    rrp_pts = macro.get("rrp", [])

    nl_val = latest_val(nl_pts, 35)
    nl_4w = delta_pct(nl_pts, 28, 21)
    nl_13w = delta_pct(nl_pts, 91, 45)
    nl_pct5 = compute_percentile(nl_pts, lookback_years=5, as_of_date=as_of) if nl_val is not None else None
    rb_val = latest_val(rb_pts, 45)
    rb_pct5 = compute_percentile(rb_pts, lookback_years=5, as_of_date=as_of) if rb_val is not None else None
    rrp_val = latest_val(rrp_pts, 21)
    rrp_depleted = bool(rrp_val is not None and rrp_val < float(r1["rrp_depleted_usd_b"]))

    p1_parts: list[tuple[float, float]] = []  # (score, weight)
    if nl_val is not None:
        s_4w = lerp_score(nl_4w if nl_4w is not None else 0.0, r1["pct_4w_bear"], 12.0, r1["pct_4w_bull"], 94.0)
        s_13w = lerp_score(nl_13w if nl_13w is not None else 0.0, r1["pct_13w_bear"], 12.0, r1["pct_13w_bull"], 94.0)
        flow_s = 0.55 * s_4w + 0.45 * s_13w
        stock_s = nl_pct5 if nl_pct5 is not None else 50.0
        # Combine flow + 5Y stock rank so "flat at a dry bottom" never looks neutral-bullish!
        p1_parts.append((0.55 * flow_s + 0.45 * stock_s, 0.45))
    if rb_val is not None:
        rb_lvl = lerp_score(rb_val, r1["reserve_buffer_scarce"], 10.0, r1["reserve_buffer_ample"], 92.0)
        rb_rank = rb_pct5 if rb_pct5 is not None else rb_lvl
        p1_parts.append((0.60 * rb_lvl + 0.40 * rb_rank, 0.40))
    if rrp_val is not None:
        # Stock-vs-flow fix: falling RRP > $100B releases buffer, but DEPLETED RRP (<$50B) is FRAGILE, NOT loose!
        if rrp_depleted:
            rrp_s = lerp_score(rrp_val, 0.0, 18.0, float(r1["rrp_depleted_usd_b"]), 42.0)
        else:
            rrp_4w = delta_diff(rrp_pts, 28, 21) or 0.0
            rrp_s = lerp_score(rrp_4w, 80.0, 25.0, -80.0, 88.0)
        p1_parts.append((rrp_s, 0.15))

    p1_score: float | None = None
    if p1_parts:
        w_sum = sum(w for _, w in p1_parts)
        p1_score = sum(s * w for s, w in p1_parts) / w_sum
        if rrp_depleted and rb_val is not None and rb_val < 12.2:
            p1_score = min(p1_score, float(r1["rrp_depleted_score_cap"]))
        p1_score = round(clamp(p1_score, 0.0, 100.0), 1)

    p1_disp_bits: list[str] = []
    if nl_val is not None:
        p1_disp_bits.append(f"净流 ${nl_val:,.0f}B ({nl_4w:+.1f}%/4W)" if nl_4w is not None else f"净流 ${nl_val:,.0f}B")
    if rb_val is not None:
        p1_disp_bits.append(f"准备金缓冲 {rb_val:.1f}%")
    if rrp_val is not None:
        p1_disp_bits.append(f"RRP ${rrp_val:.1f}B{'(枯竭)' if rrp_depleted else ''}")
    p1_disp = " · ".join(p1_disp_bits) if p1_disp_bits else "数据缺失"

    # ------------------------------------------------------------------
    # Pillar 2: Micro Funding Plumbing & Banking Intermediation
    # ------------------------------------------------------------------
    r2 = rules["micro_plumbing"]
    si_pts = macro.get("sofr_iorb_spread", [])
    bc_pts = macro.get("bank_cash_buffer", [])
    srf_pts = macro.get("srf_daily", [])
    cp_pts = macro.get("cp_tbill_spread", [])

    si_val = latest_val(si_pts, 21)
    si_pct5 = compute_percentile(si_pts, lookback_years=5, as_of_date=as_of) if si_val is not None else None
    si_z = compute_zscore(si_pts, lookback_days=365, as_of_date=as_of) if si_val is not None else None
    bc_val = latest_val(bc_pts, 45)
    bc_pct5 = compute_percentile(bc_pts, lookback_years=5, as_of_date=as_of) if bc_val is not None else None
    cp_val = latest_val(cp_pts, 30)

    # SRF 90D non-zero ratio & 20D peak as of `as_of`
    srf_slice = [p for p in srf_pts if p[0] <= as_of]
    srf_peak_20: float | None = None
    srf_nonzero_90: float | None = None
    if srf_slice:
        srf_peak_20 = max(float(p[1]) for p in srf_slice[-20:])
        c90 = (as_of_d - dt.timedelta(days=90)).isoformat()
        w90 = [float(p[1]) for p in srf_slice if p[0] >= c90]
        if w90:
            srf_nonzero_90 = (sum(1 for v in w90 if v >= 0.05) / len(w90)) * 100.0

    p2_parts: list[tuple[float, float]] = []
    if si_val is not None:
        si_lvl = lerp_score(si_val, r2["sofr_iorb_tight_bps"], 12.0, r2["sofr_iorb_loose_bps"], 92.0)
        si_rank_loose = (100.0 - si_pct5) if si_pct5 is not None else si_lvl
        si_z_s = lerp_score(si_z, 2.5, 8.0, -1.5, 92.0) if si_z is not None else si_lvl
        p2_parts.append((0.45 * si_lvl + 0.30 * si_rank_loose + 0.25 * si_z_s, 0.35))
    if bc_val is not None:
        bc_lvl = lerp_score(bc_val, r2["bank_cash_thin_pct"], 12.0, r2["bank_cash_ample_pct"], 92.0)
        bc_rank = bc_pct5 if bc_pct5 is not None else bc_lvl
        p2_parts.append((0.55 * bc_lvl + 0.45 * bc_rank, 0.30))
    if srf_nonzero_90 is not None and srf_peak_20 is not None:
        srf_freq_s = lerp_score(srf_nonzero_90, r2["srf_90d_stress_pct"], 14.0, r2["srf_90d_calm_pct"], 92.0)
        srf_pk_s = lerp_score(srf_peak_20, 30.0, 10.0, 0.0, 92.0)
        p2_parts.append((0.55 * srf_freq_s + 0.45 * srf_pk_s, 0.25))
    if cp_val is not None:
        cp_s = lerp_score(cp_val, r2["cp_tbill_stress_bps"], 12.0, r2["cp_tbill_calm_bps"], 88.0)
        p2_parts.append((cp_s, 0.10))

    p2_score: float | None = None
    if p2_parts:
        p2_score = round(clamp(sum(s * w for s, w in p2_parts) / sum(w for _, w in p2_parts), 0.0, 100.0), 1)

    p2_disp_bits: list[str] = []
    if si_val is not None:
        p2_disp_bits.append(f"SOFR-IORB {si_val:+.1f}bp")
    if bc_val is not None:
        p2_disp_bits.append(f"银行现金 {bc_val:.1f}%")
    if srf_nonzero_90 is not None:
        p2_disp_bits.append(f"SRF 90D活跃 {srf_nonzero_90:.0f}%")
    p2_disp = " · ".join(p2_disp_bits) if p2_disp_bits else "数据缺失"

    # ------------------------------------------------------------------
    # Pillar 3: Real Rates, Policy Path & USD Pressure
    # ------------------------------------------------------------------
    r3 = rules["rates_dollar"]
    tips_pts = gold.get("tips_10y", [])
    y10_pts = macro.get("us10y", [])
    dxy_pts = macro.get("dxy", [])
    sp2y_pts = macro.get("dgs2_minus_dff", [])

    tips_val = latest_val(tips_pts, 21)
    tips_pct5 = compute_percentile(tips_pts, lookback_years=5, as_of_date=as_of) if tips_val is not None else None
    y10_val = latest_val(y10_pts, 21)
    y10_4w = delta_diff(y10_pts, 28, 21)
    dxy_val = latest_val(dxy_pts, 21)
    dxy_4w = delta_pct(dxy_pts, 28, 21)
    dxy_pct5 = compute_percentile(dxy_pts, lookback_years=5, as_of_date=as_of) if dxy_val is not None else None
    sp2y_val = latest_val(sp2y_pts, 21)

    p3_parts: list[tuple[float, float]] = []
    if tips_val is not None:
        tips_lvl = lerp_score(tips_val, r3["tips_tight"], 8.0, r3["tips_loose"], 90.0)
        tips_rank_loose = (100.0 - tips_pct5) if tips_pct5 is not None else tips_lvl
        p3_parts.append((0.65 * tips_lvl + 0.35 * tips_rank_loose, 0.35))
    if dxy_val is not None:
        dxy_lvl = lerp_score(dxy_val, r3["dxy_high"], 12.0, r3["dxy_low"], 88.0)
        dxy_mom = lerp_score(dxy_4w if dxy_4w is not None else 0.0, r3["dxy_4w_bear"], 15.0, r3["dxy_4w_bull"], 88.0)
        dxy_rank_loose = (100.0 - dxy_pct5) if dxy_pct5 is not None else dxy_lvl
        p3_parts.append((0.45 * dxy_lvl + 0.30 * dxy_rank_loose + 0.25 * dxy_mom, 0.25))
    if y10_val is not None:
        y10_lvl = lerp_score(y10_val, r3["us10y_high"], 12.0, r3["us10y_low"], 86.0)
        y10_s = clamp(y10_lvl - (y10_4w or 0.0) * 28.0, 0.0, 100.0)
        p3_parts.append((y10_s, 0.20))
    if sp2y_val is not None:
        sp_s = lerp_score(sp2y_val, r3["spread_2y_effr_hawkish"], 10.0, r3["spread_2y_effr_dovish"], 90.0)
        p3_parts.append((sp_s, 0.20))

    p3_score: float | None = None
    if p3_parts:
        p3_score = round(clamp(sum(s * w for s, w in p3_parts) / sum(w for _, w in p3_parts), 0.0, 100.0), 1)

    p3_disp_bits: list[str] = []
    if tips_val is not None:
        p3_disp_bits.append(f"TIPS {tips_val:.2f}%")
    if dxy_val is not None:
        p3_disp_bits.append(f"DXY {dxy_val:.1f}")
    if y10_val is not None:
        p3_disp_bits.append(f"10Y {y10_val:.2f}%")
    if sp2y_val is not None:
        p3_disp_bits.append(f"2Y-EFFR {sp2y_val:+.2f}%")
    p3_disp = " · ".join(p3_disp_bits) if p3_disp_bits else "数据缺失"

    # ------------------------------------------------------------------
    # Pillar 4: Credit Spreads (Regime-Relative!), On-Chain Stablecoins & VIX
    # ------------------------------------------------------------------
    r4 = rules["credit_risk"]
    hy_pts = macro.get("hy_oas", [])
    hyg_lqd_pts = macro.get("hyg_lqd_ratio", [])
    sc_g_pts = crypto.get("stablecoin_30d_growth", [])
    vix_pts = macro.get("vix", [])

    hy_val = latest_val(hy_pts, 35)
    hy_4w = delta_diff(hy_pts, 28, 21)
    hy_pct5 = compute_percentile(hy_pts, lookback_years=5, as_of_date=as_of) if hy_val is not None else None
    hy_z = compute_zscore(hy_pts, lookback_days=365, as_of_date=as_of) if hy_val is not None else None
    hyg_lqd_val = latest_val(hyg_lqd_pts, 21)
    hyg_lqd_4w = delta_pct(hyg_lqd_pts, 28, 21)
    sc_g = latest_val(sc_g_pts, 21)
    vix_val = latest_val(vix_pts, 21)

    p4_parts: list[tuple[float, float]] = []
    if hy_val is not None:
        if hy_val <= r4["hy_very_loose"]:
            abs_hy = 92.0
        elif hy_val <= r4["hy_loose"]:
            abs_hy = lerp_score(hy_val, r4["hy_very_loose"], 92.0, r4["hy_loose"], 72.0)
        elif hy_val <= r4["hy_neutral"]:
            abs_hy = lerp_score(hy_val, r4["hy_loose"], 72.0, r4["hy_neutral"], 35.0)
        elif hy_val <= r4["hy_tight"]:
            abs_hy = lerp_score(hy_val, r4["hy_neutral"], 35.0, r4["hy_tight"], 12.0)
        else:
            abs_hy = 6.0
        rel_hy = (100.0 - hy_pct5) if hy_pct5 is not None else abs_hy
        z_hy = lerp_score(hy_z, 2.2, 10.0, -1.2, 90.0) if hy_z is not None else abs_hy
        hy_s = clamp(0.35 * abs_hy + 0.35 * rel_hy + 0.30 * z_hy - (hy_4w or 0.0) * float(r4["hy_change_4w_penalty_scale"]), 0.0, 100.0)
        p4_parts.append((hy_s, 0.45))
    elif hyg_lqd_val is not None:
        hl_pct5 = compute_percentile(hyg_lqd_pts, lookback_years=5, as_of_date=as_of) or 50.0
        hl_mom = lerp_score(hyg_lqd_4w or 0.0, -2.5, 15.0, 2.0, 85.0)
        p4_parts.append((0.5 * hl_pct5 + 0.5 * hl_mom, 0.40))

    if sc_g is not None:
        sc_s = lerp_score(sc_g, r4["stablecoin_30d_bear"], 12.0, r4["stablecoin_30d_bull"], 92.0)
        p4_parts.append((sc_s, 0.30))
    if vix_val is not None:
        if vix_val <= r4["vix_calm"]:
            vix_s = 90.0
        elif vix_val <= r4["vix_elevated"]:
            vix_s = lerp_score(vix_val, r4["vix_calm"], 90.0, r4["vix_elevated"], 42.0)
        elif vix_val <= r4["vix_stress"]:
            vix_s = lerp_score(vix_val, r4["vix_elevated"], 42.0, r4["vix_stress"], 10.0)
        else:
            vix_s = 6.0
        p4_parts.append((vix_s, 0.25))

    p4_score: float | None = None
    if p4_parts:
        p4_score = round(clamp(sum(s * w for s, w in p4_parts) / sum(w for _, w in p4_parts), 0.0, 100.0), 1)

    p4_disp_bits: list[str] = []
    if hy_val is not None:
        pct_tag = f" ({hy_pct5:.0f}%分位)" if hy_pct5 is not None else ""
        p4_disp_bits.append(f"HY OAS {hy_val:.2f}%{pct_tag}")
    if sc_g is not None:
        p4_disp_bits.append(f"稳定币 {sc_g:+.1f}%")
    if vix_val is not None:
        p4_disp_bits.append(f"VIX {vix_val:.1f}")
    p4_disp = " · ".join(p4_disp_bits) if p4_disp_bits else "数据缺失"

    # ------------------------------------------------------------------
    # Dynamic Weight Renormalization (NEVER pad missing pillars with 50.0!)
    # ------------------------------------------------------------------
    pillar_defs = [
        ("reserves_quantity", p1_score),
        ("micro_plumbing", p2_score),
        ("rates_dollar", p3_score),
        ("credit_risk", p4_score),
    ]
    active_pillars = [(pid, sc, float(weights_cfg[pid])) for pid, sc in pillar_defs if sc is not None]
    coverage_active = len(active_pillars)
    if active_pillars:
        total_w = sum(w for _, _, w in active_pillars)
        base_score = round(sum(sc * (w / total_w) for _, sc, w in active_pillars), 1)
    else:
        base_score = 50.0

    # ------------------------------------------------------------------
    # Asymmetric Stress Overlays (Non-Cliff, Post-Hike Aware!)
    # ------------------------------------------------------------------
    pol_cfg = overlays_cfg.get("policy_expectation") or {}
    pol_max = float(pol_cfg.get("max_penalty", 12.0))
    sp_warn = float(pol_cfg.get("spread_warn", 0.25))
    sp_sev = float(pol_cfg.get("spread_severe", 0.65))
    hk_warn = float(pol_cfg.get("hike_prob_warn", 50.0))
    hk_sev = float(pol_cfg.get("hike_prob_severe", 80.0))
    tips_tight = float(pol_cfg.get("tips_tight_level", 2.35))
    tips_sev = float(pol_cfg.get("tips_severe_level", 2.75))

    sp_pen = 0.0
    if sp2y_val is not None and sp2y_val > sp_warn:
        sp_pen = clamp((sp2y_val - sp_warn) / max(0.05, sp_sev - sp_warn), 0.0, 1.0) * 5.0
    hk_pen = 0.0
    if next_hike_prob is not None and next_hike_prob >= hk_warn:
        hk_pen = clamp((next_hike_prob - hk_warn) / max(5.0, hk_sev - hk_warn), 0.0, 1.0) * 4.0
    tips_pen = 0.0
    if tips_val is not None and tips_val >= tips_tight:
        tips_pen = clamp((tips_val - tips_tight) / max(0.1, tips_sev - tips_tight), 0.0, 1.0) * 5.0
    pol_penalty = round(min(pol_max, sp_pen + hk_pen + tips_pen), 1)

    pl_cfg = overlays_cfg.get("plumbing_fragility") or {}
    pl_max = float(pl_cfg.get("max_penalty", 12.0))
    srf_pk_pen = 0.0
    if srf_peak_20 is not None and srf_peak_20 >= float(pl_cfg.get("srf_peak_20d_warn_usd_b", 10.0)):
        srf_pk_pen = lerp_score(
            srf_peak_20,
            float(pl_cfg.get("srf_peak_20d_warn_usd_b", 10.0)),
            2.0,
            float(pl_cfg.get("srf_peak_20d_severe_usd_b", 25.0)),
            4.5,
        )
    srf_freq_pen = 0.0
    if srf_nonzero_90 is not None and srf_nonzero_90 >= float(pl_cfg.get("srf_nonzero_90d_warn_pct", 6.0)):
        srf_freq_pen = lerp_score(
            srf_nonzero_90,
            float(pl_cfg.get("srf_nonzero_90d_warn_pct", 6.0)),
            1.5,
            float(pl_cfg.get("srf_nonzero_90d_severe_pct", 12.0)),
            4.0,
        )
    sofr_pen = 0.0
    if si_val is not None and si_val >= float(pl_cfg.get("sofr_iorb_warn_bps", -1.0)):
        sofr_pen = lerp_score(
            si_val,
            float(pl_cfg.get("sofr_iorb_warn_bps", -1.0)),
            1.0,
            float(pl_cfg.get("sofr_iorb_severe_bps", 2.0)),
            4.0,
        )
    buf_pen = 0.0
    if rrp_depleted and rb_val is not None and rb_val < float(pl_cfg.get("reserve_buffer_thin_pct", 12.2)):
        buf_pen = lerp_score(
            rb_val,
            float(pl_cfg.get("reserve_buffer_thin_pct", 12.2)),
            1.5,
            float(pl_cfg.get("reserve_buffer_scarce_pct", 11.2)),
            3.5,
        )
    plumb_penalty = round(min(pl_max, srf_pk_pen + srf_freq_pen + sofr_pen + buf_pen), 1)

    penalty_total = round(pol_penalty + plumb_penalty, 1)
    raw_total = round(clamp(base_score - penalty_total, 0.0, 100.0), 1)

    # Structural Regime Guardrail: prevent false "中性分化" when >=3 pillars are RED or buffers+real-rates squeeze together
    red_pillars = sum(1 for _, sc, _ in active_pillars if sc < yellow_min)
    capped = False
    guardrail_reason: str | None = None
    cap_val = float(guard_cfg.get("structural_tight_cap", 32.0))

    if red_pillars >= int(guard_cfg.get("min_red_pillars_for_cap", 3)) and raw_total > cap_val:
        capped = True
        guardrail_reason = f"{red_pillars}/4 支柱同时处于红灯紧缩"
        raw_total = cap_val
    elif (
        rb_val is not None
        and rb_val < float(guard_cfg.get("fragile_squeeze_reserve_pct", 12.0))
        and tips_val is not None
        and tips_val >= float(guard_cfg.get("fragile_squeeze_tips_pct", 2.5))
        and sp2y_val is not None
        and sp2y_val >= float(guard_cfg.get("fragile_squeeze_spread_2y_effr", 0.35))
        and raw_total > cap_val
    ):
        capped = True
        guardrail_reason = "稀缺准备金 + 高实际利率 + 鹰派路径共振"
        raw_total = cap_val

    return {
        "score": raw_total,
        "base_score": base_score,
        "penalty_total": penalty_total,
        "capped_by_guardrail": capped,
        "guardrail_reason": guardrail_reason,
        "coverage_active": coverage_active,
        "coverage_total": 4,
        "light": score_to_light(raw_total, green_min, yellow_min),
        "pillars": {
            "reserves_quantity": p1_score,
            "micro_plumbing": p2_score,
            "rates_dollar": p3_score,
            "credit_risk": p4_score,
        },
        "displays": {
            "reserves_quantity": p1_disp,
            "micro_plumbing": p2_disp,
            "rates_dollar": p3_disp,
            "credit_risk": p4_disp,
        },
        "penalties": {
            "policy_expectation": pol_penalty,
            "plumbing_fragility": plumb_penalty,
        },
        "snapshot_vals": {
            "nl_val": nl_val,
            "rb_val": rb_val,
            "rrp_val": rrp_val,
            "rrp_depleted": rrp_depleted,
            "si_val": si_val,
            "bc_val": bc_val,
            "srf_peak_20": srf_peak_20,
            "srf_nonzero_90": srf_nonzero_90,
            "tips_val": tips_val,
            "y10_val": y10_val,
            "dxy_val": dxy_val,
            "sp2y_val": sp2y_val,
            "hy_val": hy_val,
            "sc_g": sc_g,
            "vix_val": vix_val,
        },
    }


def compute_historical_thermometer_series(
    macro: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    equities: dict[str, list[list[Any]]],
    config: dict[str, Any],
) -> dict[str, list[list[Any]]]:
    """Compute 5-year weekly/3-day-sampled + recent daily historical Liquidity Thermometer v2.0 curves."""
    ref_pts = equities.get("spy") or macro.get("us10y") or macro.get("dxy") or []
    if not ref_pts:
        return {
            "liq_score_total": [],
            "liq_pillar_quantity": [],
            "liq_pillar_plumbing": [],
            "liq_pillar_rates": [],
            "liq_pillar_credit": [],
        }

    latest_d = parse_date(str(ref_pts[-1][0]))
    cutoff_5y = (latest_d - dt.timedelta(days=365 * 5)).isoformat()
    cutoff_recent = (latest_d - dt.timedelta(days=90)).isoformat()
    dates_5y = [str(p[0]) for p in ref_pts if str(p[0]) >= cutoff_5y]

    # Sample every 3rd trading day for 5Y history and EVERY trading day for the last 90 days (fast + smooth!)
    eval_dates: list[str] = []
    for idx, d_str in enumerate(dates_5y):
        if d_str >= cutoff_recent or idx % 3 == 0 or idx == len(dates_5y) - 1:
            eval_dates.append(d_str)

    tot_raw: list[tuple[str, float]] = []
    p1_raw: list[tuple[str, float]] = []
    p2_raw: list[tuple[str, float]] = []
    p3_raw: list[tuple[str, float]] = []
    p4_raw: list[tuple[str, float]] = []

    for d_str in eval_dates:
        res = _score_point_in_time(d_str, macro, gold, crypto, config, next_hike_prob=None)
        tot_raw.append((d_str, res["score"]))
        if res["pillars"]["reserves_quantity"] is not None:
            p1_raw.append((d_str, res["pillars"]["reserves_quantity"]))
        if res["pillars"]["micro_plumbing"] is not None:
            p2_raw.append((d_str, res["pillars"]["micro_plumbing"]))
        if res["pillars"]["rates_dollar"] is not None:
            p3_raw.append((d_str, res["pillars"]["rates_dollar"]))
        if res["pillars"]["credit_risk"] is not None:
            p4_raw.append((d_str, res["pillars"]["credit_risk"]))

    return {
        "liq_score_total": clean_points(tot_raw, decimals=1),
        "liq_pillar_quantity": clean_points(p1_raw, decimals=1),
        "liq_pillar_plumbing": clean_points(p2_raw, decimals=1),
        "liq_pillar_rates": clean_points(p3_raw, decimals=1),
        "liq_pillar_credit": clean_points(p4_raw, decimals=1),
    }


def compute_top_drivers(
    macro: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
) -> list[dict[str, Any]]:
    """
    Transparent z-score × weight attribution showing WHICH exact indicators
    are pushing liquidity tighter (negative score impact) vs looser (positive).
    Fixes the tooltip weight bug by exposing true_weight AND signed_impact separately!
    """
    specs: list[tuple[str, str, str, list[list[Any]], int, float, str]] = [
        # (id, name, pillar, pts, sign_higher_is_looser, nominal_weight, fmt_unit)
        ("sofr_iorb_spread", "SOFR − IORB 利差", "微观管道", macro.get("sofr_iorb_spread", []), -1, 0.09, "bps"),
        ("reserve_buffer", "银行准备金缓冲", "总量缓冲", macro.get("reserve_buffer", []), +1, 0.10, "%"),
        ("bank_cash_buffer", "商业银行现金缓冲", "微观管道", macro.get("bank_cash_buffer", []), +1, 0.08, "%"),
        ("tips_10y", "10Y 实际利率 (TIPS)", "利率美元", gold.get("tips_10y", []), -1, 0.09, "%"),
        ("dgs2_minus_dff", "2Y − EFFR 政策路径", "利率美元", macro.get("dgs2_minus_dff", []), -1, 0.08, "%"),
        ("hy_oas", "高收益债利差 HY OAS", "信用风险", macro.get("hy_oas", []), -1, 0.11, "%"),
        ("dxy", "美元指数 DXY", "利率美元", macro.get("dxy", []), -1, 0.07, "pts"),
        ("us10y", "10Y 美债名义利率", "利率美元", macro.get("us10y", []), -1, 0.06, "%"),
        ("tga", "财政部账户 TGA", "总量缓冲", macro.get("tga", []), -1, 0.08, "$B"),
        ("stablecoin_30d_growth", "稳定币 30D 增速", "信用风险", crypto.get("stablecoin_30d_growth", []), +1, 0.08, "%"),
        ("vix", "VIX 波动率", "信用风险", macro.get("vix", []), -1, 0.06, "pts"),
        ("net_liquidity", "美联储净流动性", "总量缓冲", macro.get("net_liquidity", []), +1, 0.10, "$B"),
    ]

    drivers: list[dict[str, Any]] = []
    for sid, name, pillar, pts, sign, w, unit in specs:
        if not pts:
            continue
        val = float(pts[-1][1])
        z = compute_zscore(pts, lookback_days=365)
        pct5 = compute_percentile(pts, lookback_years=5)
        if z is None:
            continue
        # Signed impact: negative = tightening pressure, positive = easing tailwind
        signed_z = round(z * sign, 2)
        impact = round(signed_z * w * 10.0, 2)  # scaled for intuitive reading
        direction = "tightening" if impact <= -0.15 else ("easing" if impact >= 0.15 else "neutral")

        if unit == "bps":
            disp = f"{val:+.1f} bps"
        elif unit == "$B":
            disp = f"${val:,.0f}B"
        elif unit == "%":
            disp = f"{val:.2f}%"
        else:
            disp = f"{val:.1f}"

        drivers.append(
            {
                "id": sid,
                "name": name,
                "pillar": pillar,
                "value_display": disp,
                "weight_pct": round(w * 100, 1),
                "z_score": z,
                "percentile_5y": pct5,
                "impact": impact,
                "direction": direction,
            }
        )

    drivers.sort(key=lambda x: abs(x["impact"]), reverse=True)
    return drivers[:8]


def compute_liquidity_lens(
    macro: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    fomc: dict[str, Any],
    srf_summary: dict[str, Any],
    pillar_scores: dict[str, float | None],
) -> dict[str, Any]:
    """Build independent 3-axis Liquidity Lens (Q量 / P价 / S构) + 3×3 Dual-Engine Synthesis Matrix."""

    def latest(pts: list[list[Any]]) -> float | None:
        return float(pts[-1][1]) if pts else None

    def diff_6m(pts: list[list[Any]]) -> float | None:
        if not pts:
            return None
        ld = parse_date(str(pts[-1][0]))
        prev = find_value_on_or_before(pts, ld - dt.timedelta(days=182), max_lag_days=35)
        return round(float(pts[-1][1]) - prev[1], 1) if prev else None

    walcl_6m = diff_6m(macro.get("walcl", []))
    tga_6m = diff_6m(macro.get("tga", []))
    rrp_6m = diff_6m(macro.get("rrp", []))
    # Tactical fiscal+RRP liquidity impulse: falling TGA/RRP injects cash (+), rising drains (-)
    tactical_6m: float | None = None
    if tga_6m is not None or rrp_6m is not None:
        tactical_6m = round(-(tga_6m or 0.0) - (rrp_6m or 0.0), 1)

    rb = latest(macro.get("reserve_buffer", []))
    reserves_b = latest(macro.get("bank_reserves", []))
    rrp_b = latest(macro.get("rrp", []))
    rrp_dep = bool(srf_summary.get("rrp_depleted"))
    srf_90 = float(srf_summary.get("nonzero_ratio_90d_pct") or 0.0)

    q_score = pillar_scores.get("reserves_quantity")
    if rb is not None and rb < 12.0 and rrp_dep:
        q_status, q_tone = "缓冲偏薄 · 脆弱度高", "red"
    elif q_score is not None and q_score >= 65:
        q_status, q_tone = "总量扩张 · 缓冲充裕", "green"
    elif q_score is not None and q_score < 35:
        q_status, q_tone = "存量偏紧 · 吸收垫薄", "red"
    else:
        q_status, q_tone = "总量持平 · 关注缓冲", "yellow"

    effr = fomc.get("dff")
    sp2y = fomc.get("spread_2y_dff")
    sp2y_bps = round(sp2y * 100) if sp2y is not None else None
    tips = latest(gold.get("tips_10y", []))
    us10y = latest(macro.get("us10y", []))
    curve = latest(macro.get("t10y2y", []))
    curve_bps = round(curve * 100) if curve is not None else None
    next_hike: float | None = None
    if fomc.get("meetings"):
        for o in fomc["meetings"][0].get("outcomes") or []:
            if "加息" in str(o.get("label") or ""):
                next_hike = float(o.get("probability") or 0.0)
                break

    if (sp2y is not None and sp2y >= 0.35) or (tips is not None and tips >= 2.5) or (next_hike is not None and next_hike >= 60):
        p_status, p_tone = "定价加息 · 实际利率高压", "red"
    elif (sp2y is not None and sp2y <= -0.25) and (tips is None or tips < 1.8):
        p_status, p_tone = "定价降息 · 资金成本友好", "green"
    else:
        p_status, p_tone = "利率高位僵持", "yellow"

    sofr_iorb = latest(macro.get("sofr_iorb_spread", []))
    sofr_tail = latest(macro.get("sofr_tail_spread", []))
    bc = latest(macro.get("bank_cash_buffer", []))
    tier = latest(macro.get("bank_cash_tiering", []))
    tga_b = latest(macro.get("tga", []))
    bills = latest(macro.get("bills_share", []))
    cp_tbill = latest(macro.get("cp_tbill_spread", []))
    hy_oas = latest(macro.get("hy_oas", []))

    if (sofr_iorb is not None and sofr_iorb >= 0.0) or (bc is not None and bc < 12.2):
        s_status, s_tone = "融资管道摩擦 · 现金缓冲薄", "red"
    elif (hy_oas is not None and hy_oas >= 4.0) or (cp_tbill is not None and cp_tbill >= 25.0):
        s_status, s_tone = "信用与中介分层走阔", "yellow"
    else:
        s_status, s_tone = "传导管道顺畅", "green"

    # 3×3 Synthesis Matrix: Structural Stance (WALCL 6M + Real Rate/Reserve Regime) × Tactical Pulse (TGA+RRP 6M)
    if (walcl_6m is not None and walcl_6m >= 120.0) and p_tone != "red":
        struct_stance, struct_lbl = "easing", "宽松"
    elif (walcl_6m is not None and walcl_6m <= -120.0) or (p_tone == "red" and q_tone == "red"):
        struct_stance, struct_lbl = "tightening", "紧缩"
    else:
        struct_stance, struct_lbl = "neutral", "中性"

    if tactical_6m is not None and tactical_6m >= 100.0:
        tact_pulse, tact_lbl = "injecting", "注入"
    elif tactical_6m is not None and tactical_6m <= -100.0:
        tact_pulse, tact_lbl = "draining", "抽走"
    else:
        tact_pulse, tact_lbl = "neutral", "持平"

    cell_label = f"{struct_lbl} · {tact_lbl}"
    w6_txt = f"{walcl_6m:+.0f}B" if walcl_6m is not None else "N/A"
    t6_txt = f"{tactical_6m:+.0f}B" if tactical_6m is not None else "N/A"
    if struct_stance == "tightening":
        syn_summary = (
            f"结构立场「{struct_lbl}」× 战术脉冲「{tact_lbl}」：尽管美联储 6M 资产变动 {w6_txt}、财政+RRP 6M 净脉冲 {t6_txt} 表面持平，"
            "但 ON RRP 缓冲已耗尽且准备金逼近 11% 红线，叠加高实际利率与加息预期，系统对任何抽水冲击高度敏感。"
        )
    elif struct_stance == "easing":
        syn_summary = (
            f"结构立场「{struct_lbl}」× 战术脉冲「{tact_lbl}」：联储 6M 扩表 {w6_txt}、财政+RRP 净脉冲 {t6_txt}，流动性顺风明确。"
        )
    else:
        syn_summary = (
            f"结构立场「{struct_lbl}」× 战术脉冲「{tact_lbl}」：联储 6M 变动 {w6_txt}、财政+RRP 净脉冲 {t6_txt}，关注微观融资管道与利率方向的突破。"
        )

    return {
        "quantity": {
            "status_label": q_status,
            "tone": q_tone,
            "score": q_score,
            "walcl_6m_usd_b": walcl_6m,
            "reserve_buffer_pct": round(rb, 2) if rb is not None else None,
            "bank_reserves_usd_b": round(reserves_b, 1) if reserves_b is not None else None,
            "rrp_usd_b": round(rrp_b, 2) if rrp_b is not None else None,
            "rrp_depleted": rrp_dep,
            "srf_nonzero_90d_pct": srf_90,
            "summary": "衡量池子里美元流动性总量及安全垫厚度——重点防止 ON RRP 耗尽被误判为宽松。",
        },
        "price": {
            "status_label": p_status,
            "tone": p_tone,
            "effr_pct": effr,
            "spread_2y_effr_bps": sp2y_bps,
            "tips_10y_pct": round(tips, 2) if tips is not None else None,
            "us10y_pct": round(us10y, 2) if us10y is not None else None,
            "next_hike_prob_pct": next_hike,
            "curve_10y2y_bps": curve_bps,
            "summary": "衡量借美元的真实资金成本——从隔夜 EFFR、2Y 政策预期到 10Y 实际利率 TIPS。",
        },
        "structure": {
            "status_label": s_status,
            "tone": s_tone,
            "sofr_iorb_bps": round(sofr_iorb, 1) if sofr_iorb is not None else None,
            "sofr_tail_bps": round(sofr_tail, 1) if sofr_tail is not None else None,
            "bank_cash_buffer_pct": round(bc, 2) if bc is not None else None,
            "bank_cash_tiering_pp": round(tier, 2) if tier is not None else None,
            "tga_usd_b": round(tga_b, 1) if tga_b is not None else None,
            "tga_rrp_6m_flow_usd_b": tactical_6m,
            "bills_share_pct": round(bills, 2) if bills is not None else None,
            "cp_tbill_bps": round(cp_tbill, 1) if cp_tbill is not None else None,
            "hy_oas_pct": round(hy_oas, 2) if hy_oas is not None else None,
            "summary": "追踪美元现金在美联储、财政部与大小银行之间的传导拥堵与信用分层。",
        },
        "synthesis": {
            "structural_stance": struct_stance,
            "tactical_pulse": tact_pulse,
            "structural_label": struct_lbl,
            "tactical_label": tact_lbl,
            "walcl_6m_usd_b": walcl_6m,
            "tactical_6m_usd_b": tactical_6m,
            "cell_label": cell_label,
            "summary": syn_summary,
        },
    }


def compute_cross_asset_backtest(
    score_pts: list[list[Any]],
    equities: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Compute real 5Y historical forward 20D/60D return & win-rate backtest by Liquidity Thermometer regime."""
    if len(score_pts) < 30:
        return {"window_start": "", "window_end": "", "sample_points": 0, "assets": []}

    green_min = float(config["thermometer"]["lights"].get("green_min", 65))
    yellow_min = float(config["thermometer"]["lights"].get("yellow_min", 35))

    asset_defs = [
        ("SPY", "标普 500", equities.get("spy", [])),
        ("QQQ", "纳指 100", equities.get("qqq", [])),
        ("GLD", "黄金 ETF", gold.get("gld", [])),
        ("BTC", "比特币", crypto.get("btc", [])),
    ]

    def pearson(xs: list[float], ys: list[float]) -> float | None:
        if len(xs) < 12 or len(xs) != len(ys):
            return None
        mx = statistics.mean(xs)
        my = statistics.mean(ys)
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
        if den < 1e-12:
            return None
        return round(num / den, 2)

    assets_out: list[dict[str, Any]] = []
    for sym, label, px_pts in asset_defs:
        if len(px_pts) < 60:
            continue
        regimes_20d: dict[str, list[float]] = {"green": [], "yellow": [], "red": []}
        regimes_60d: dict[str, list[float]] = {"green": [], "yellow": [], "red": []}
        corr_pairs_60: list[tuple[float, float]] = []
        corr_pairs_180: list[tuple[float, float]] = []

        latest_score_d = parse_date(str(score_pts[-1][0]))
        c60 = (latest_score_d - dt.timedelta(days=90)).isoformat()
        c180 = (latest_score_d - dt.timedelta(days=270)).isoformat()

        for d_str, sc in score_pts:
            d_obj = parse_date(str(d_str))
            p0 = find_value_on_or_before(px_pts, d_obj, max_lag_days=5)
            if p0 is None or p0[1] <= 0:
                continue
            if str(d_str) >= c60:
                corr_pairs_60.append((float(sc), p0[1]))
            if str(d_str) >= c180:
                corr_pairs_180.append((float(sc), p0[1]))

            light = score_to_light(float(sc), green_min, yellow_min)
            p20 = find_value_on_or_before(px_pts, d_obj + dt.timedelta(days=28), max_lag_days=7)
            if p20 is not None and p20[0] > p0[0]:
                regimes_20d[light].append(((p20[1] - p0[1]) / p0[1]) * 100.0)
            p60 = find_value_on_or_before(px_pts, d_obj + dt.timedelta(days=84), max_lag_days=10)
            if p60 is not None and p60[0] > p0[0]:
                regimes_60d[light].append(((p60[1] - p0[1]) / p0[1]) * 100.0)

        def summarize(vals20: list[float], vals60: list[float]) -> dict[str, Any]:
            n20 = len(vals20)
            return {
                "n": n20,
                "avg_20d_pct": round(statistics.mean(vals20), 2) if n20 else None,
                "win_20d_pct": round((sum(1 for v in vals20 if v > 0) / n20) * 100.0, 0) if n20 else None,
                "avg_60d_pct": round(statistics.mean(vals60), 2) if vals60 else None,
            }

        assets_out.append(
            {
                "symbol": sym,
                "label": label,
                "corr_90d": pearson([x for x, _ in corr_pairs_60], [y for _, y in corr_pairs_60]),
                "corr_270d": pearson([x for x, _ in corr_pairs_180], [y for _, y in corr_pairs_180]),
                "regimes": {
                    "green": summarize(regimes_20d["green"], regimes_60d["green"]),
                    "yellow": summarize(regimes_20d["yellow"], regimes_60d["yellow"]),
                    "red": summarize(regimes_20d["red"], regimes_60d["red"]),
                },
            }
        )

    return {
        "window_start": str(score_pts[0][0]),
        "window_end": str(score_pts[-1][0]),
        "sample_points": len(score_pts),
        "assets": assets_out,
    }


def compute_thermometer(
    macro: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    config: dict[str, Any],
    fomc: dict[str, Any] | None = None,
    srf_summary: dict[str, Any] | None = None,
    matrix: dict[str, dict[str, Any]] | None = None,
    score_history: list[list[Any]] | None = None,
) -> dict[str, Any]:
    t_cfg = config["thermometer"]
    weights_cfg = t_cfg["weights"]
    green_min = float(t_cfg["lights"].get("green_min", 65))
    yellow_min = float(t_cfg["lights"].get("yellow_min", 35))

    # Determine latest common observation date across macro/gold/crypto
    latest_dates = [
        str(pts[-1][0])
        for d in (macro, gold, crypto)
        for pts in d.values()
        if pts
    ]
    as_of = max(latest_dates) if latest_dates else dt.datetime.now(dt.timezone.utc).date().isoformat()

    next_hike_prob: float | None = None
    if fomc and fomc.get("meetings"):
        for outcome in fomc["meetings"][0].get("outcomes") or []:
            if "加息" in str(outcome.get("label") or ""):
                next_hike_prob = float(outcome.get("probability") or 0.0)
                break

    res = _score_point_in_time(as_of, macro, gold, crypto, config, next_hike_prob=next_hike_prob)
    sv = res["snapshot_vals"]

    # Momentum vs 5D / 20D ago using historical thermometer curve
    score_chg_5d: float | None = None
    score_chg_20d: float | None = None
    if score_history and len(score_history) >= 5:
        as_of_d = parse_date(as_of)
        p5 = find_value_on_or_before(score_history, as_of_d - dt.timedelta(days=7), max_lag_days=14)
        p20 = find_value_on_or_before(score_history, as_of_d - dt.timedelta(days=28), max_lag_days=14)
        if p5 is not None:
            score_chg_5d = round(res["score"] - p5[1], 1)
        if p20 is not None:
            score_chg_20d = round(res["score"] - p20[1], 1)

    if score_chg_5d is not None and score_chg_5d >= 2.5:
        mom_label = "边际改善"
    elif score_chg_5d is not None and score_chg_5d <= -2.5:
        mom_label = "边际走弱"
    else:
        mom_label = "低位钝化" if res["light"] == "red" else "短期走平"

    pol_parts: list[str] = []
    if sv["sp2y_val"] is not None:
        pol_parts.append(f"2Y-EFFR {sv['sp2y_val']:+.2f}%")
    if next_hike_prob is not None:
        pol_parts.append(f"下次加息 {next_hike_prob:.1f}%")
    if sv["tips_val"] is not None:
        pol_parts.append(f"10Y TIPS {sv['tips_val']:.2f}%")

    pl_parts: list[str] = []
    if sv["si_val"] is not None:
        pl_parts.append(f"SOFR-IORB {sv['si_val']:+.1f}bp")
    if sv["srf_peak_20"] is not None:
        pl_parts.append(f"SRF 20D峰 ${sv['srf_peak_20']:.1f}B")
    if sv["srf_nonzero_90"] is not None:
        pl_parts.append(f"90D活跃 {sv['srf_nonzero_90']:.0f}%")
    if sv["rb_val"] is not None:
        pl_parts.append(f"准备金 {sv['rb_val']:.1f}%")

    pol_pen = res["penalties"]["policy_expectation"]
    pl_pen = res["penalties"]["plumbing_fragility"]
    adjustments = [
        {
            "id": "policy_expectation",
            "name": "鹰派政策与高实际利率压制",
            "penalty": pol_pen,
            "active": pol_pen > 0,
            "value_display": " · ".join(pol_parts) if pol_parts else "N/A",
            "rule_summary": "整合 2Y-EFFR 利差、Polymarket 加息概率与 10Y TIPS 实际利率绝对高度（加息落地后不会因利差收窄而误撤警报，最高 -12 分）。",
            "signal": "red" if pol_pen >= 6.0 else ("yellow" if pol_pen > 0 else "green"),
        },
        {
            "id": "plumbing_fragility",
            "name": "微观融资管道与缓冲脆弱度",
            "penalty": pl_pen,
            "active": pl_pen > 0,
            "value_display": " · ".join(pl_parts) if pl_parts else "N/A",
            "rule_summary": "取代 10 日悬崖窗口：连续监测 SRF 20D 峰值、90D 非零频率、SOFR-IORB 突破及 RRP 枯竭下的准备金缓冲（最高 -12 分）。",
            "signal": "red" if pl_pen >= 6.0 else ("yellow" if pl_pen > 0 else "green"),
        },
    ]

    overall_light = res["light"]
    regime_info = t_cfg["regime_labels"][overall_light]
    dynamic_advice = build_trend_aware_advice(overall_light, matrix, adjustments, res["guardrail_reason"])

    comp_meta = [
        (
            "reserves_quantity",
            "央行总量与准备金缓冲",
            "净流动性 4W/13W 动量 + 5Y 存量分位 + 准备金/银行资产缓冲；ON RRP 耗尽(<$50B)锁定脆弱上限，不再误判为宽松。",
        ),
        (
            "micro_plumbing",
            "微观融资管道与银行现金",
            "SOFR-IORB 利差(bps + 1Y z-score)、商业银行现金缓冲、SRF 90D 非零活跃度与 CP-Tbill 利差。",
        ),
        (
            "rates_dollar",
            "实际利率、政策路径与美元",
            "10Y TIPS 实际利率(水平+5Y分位)、DXY 强弱水平与动量、10Y 名义利率与 2Y-EFFR 前瞻路径。",
        ),
        (
            "credit_risk",
            "信用利差、稳定币与波动率",
            "HY OAS 采用 5Y 分位 + Z-score + 绝对水位混合打分（杜绝静态旧阈值误判），叠加稳定币 30D 增速与 VIX。",
        ),
    ]

    components: list[dict[str, Any]] = []
    active_w_sum = sum(
        float(weights_cfg[cid]) for cid, _, _ in comp_meta if res["pillars"][cid] is not None
    ) or 1.0
    for cid, cname, crule in comp_meta:
        sc = res["pillars"][cid]
        eff_w = round(float(weights_cfg[cid]) / active_w_sum, 3) if sc is not None else 0.0
        components.append(
            {
                "id": cid,
                "name": cname,
                "weight": eff_w,
                "score": sc if sc is not None else 0.0,
                "available": sc is not None,
                "value_display": res["displays"][cid],
                "rule_summary": crule if sc is not None else "数据源暂时缺失：已从分母降权排除（不填 50 分假中性）。",
                "signal": score_to_light(sc, green_min, yellow_min) if sc is not None else "yellow",
            }
        )

    return {
        "score": res["score"],
        "base_score": res["base_score"],
        "penalty_total": res["penalty_total"],
        "capped_by_guardrail": res["capped_by_guardrail"],
        "guardrail_reason": res["guardrail_reason"],
        "score_change_5d": score_chg_5d,
        "score_change_20d": score_chg_20d,
        "momentum_label": mom_label,
        "coverage_active": res["coverage_active"],
        "coverage_total": res["coverage_total"],
        "light": overall_light,
        "regime_label": regime_info["label"],
        "regime_advice": dynamic_advice,
        "components": components,
        "adjustments": adjustments,
        "top_drivers": compute_top_drivers(macro, gold, crypto),
    }


# ---------------------------------------------------------------------------
# Equities, MSTZ, Matrix & Metric Cards
# ---------------------------------------------------------------------------

def compute_equities_trend(equities: dict[str, list[list[Any]]]) -> list[dict[str, Any]]:
    targets = [
        ("SPY", "spy", "标普500 ETF"),
        ("QQQ", "qqq", "纳指100 ETF"),
        ("SOXX", "soxx", "半导体 ETF"),
        ("NVDA", "nvda", "英伟达"),
    ]
    out: list[dict[str, Any]] = []
    for symbol, key, name in targets:
        pts = equities.get(key, [])
        if not pts:
            continue
        price = float(pts[-1][1])
        prev_price = float(pts[-2][1]) if len(pts) >= 2 else price
        change_1d_pct = round(((price - prev_price) / prev_price) * 100.0, 2) if prev_price > 0 else 0.0

        p20 = float(pts[-21][1]) if len(pts) >= 21 else float(pts[0][1])
        mom_20d_pct = round(((price - p20) / p20) * 100.0, 2) if p20 > 0 else 0.0

        ma20 = compute_ma(pts, 20) or price
        ma50 = compute_ma(pts, 50) or price
        ma200 = compute_ma(pts, 200) or price

        above_ma20 = price >= ma20
        above_ma50 = price >= ma50
        above_ma200 = price >= ma200

        high_52w = max(float(p[1]) for p in pts[-252:])
        drawdown_52w_pct = round(((price - high_52w) / high_52w) * 100.0, 2) if high_52w > 0 else 0.0

        if above_ma20 and above_ma50 and above_ma200 and ma20 >= ma50:
            trend_state = "多头排列"
            light = "green"
        elif above_ma200 and (above_ma50 or above_ma20):
            trend_state = "震荡整固"
            light = "yellow"
        elif not above_ma50 and not above_ma200:
            trend_state = "空头排列"
            light = "red"
        else:
            trend_state = "跌破中期均线"
            light = "yellow"

        out.append(
            {
                "symbol": symbol,
                "name": name,
                "price": round(price, 2),
                "change_1d_pct": change_1d_pct,
                "mom_20d_pct": mom_20d_pct,
                "ma20": round(ma20, 2),
                "ma50": round(ma50, 2),
                "ma200": round(ma200, 2),
                "above_ma20": above_ma20,
                "above_ma50": above_ma50,
                "above_ma200": above_ma200,
                "drawdown_52w_pct": drawdown_52w_pct,
                "trend_state": trend_state,
                "light": light,
            }
        )
    return out


def compute_mstz_panel(
    crypto: dict[str, list[list[Any]]],
    baseline: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    rules = config["mstz_rules"]
    mstr_pts = crypto.get("mstr", [])
    btc_pts = crypto.get("btc", [])
    mstz_pts = crypto.get("mstz", [])
    mnav_b_pts = crypto.get("mstr_mnav_basic", [])
    mnav_d_pts = crypto.get("mstr_mnav_diluted", [])
    ratio_pts = crypto.get("mstr_btc_ratio", [])
    rv20_pts = crypto.get("mstr_rv20", [])

    mstr_price = round(float(mstr_pts[-1][1]), 2) if mstr_pts else None
    btc_price = round(float(btc_pts[-1][1]), 2) if btc_pts else None
    mstz_price = round(float(mstz_pts[-1][1]), 2) if mstz_pts else None

    holdings_btc = int(baseline["holdings_btc"])
    basic_shares_m = float(baseline["basic_shares_m"])
    diluted_shares_m = float(baseline["diluted_shares_m"])
    net_debt_pref_usd_b = float(baseline["net_debt_pref_usd_b"])

    if mstr_price is not None and btc_price is not None and btc_price > 0 and holdings_btc > 0:
        btc_nav = holdings_btc * btc_price
        mnav_basic = round((mstr_price * basic_shares_m * 1e6) / btc_nav, 3)
        mnav_diluted = round((mstr_price * diluted_shares_m * 1e6 + net_debt_pref_usd_b * 1e9) / btc_nav, 3)
    else:
        mnav_basic = round(float(mnav_b_pts[-1][1]), 3) if mnav_b_pts else None
        mnav_diluted = round(float(mnav_d_pts[-1][1]), 3) if mnav_d_pts else None

    mnav_percentile = compute_percentile(mnav_b_pts) if mnav_b_pts else None

    ratio_val = round(float(ratio_pts[-1][1]), 3) if ratio_pts else None
    ratio_ma10 = round(compute_ma(ratio_pts, 10), 3) if ratio_pts and compute_ma(ratio_pts, 10) is not None else None
    ratio_ma20 = round(compute_ma(ratio_pts, 20), 3) if ratio_pts and compute_ma(ratio_pts, 20) is not None else None

    if ratio_val is not None and ratio_ma10 is not None and ratio_ma20 is not None:
        if ratio_val < ratio_ma10 and ratio_val < ratio_ma20:
            inflection = "跌破 MA10/MA20（溢价收敛拐点）"
            ratio_light = "green"
        elif ratio_val > ratio_ma10 and ratio_val > ratio_ma20:
            inflection = "站上 MA10/MA20（溢价扩张期）"
            ratio_light = "red"
        else:
            inflection = "均线交织震荡（方向未明）"
            ratio_light = "yellow"
    else:
        inflection = "数据不足"
        ratio_light = "yellow"

    mstz_ma10 = round(compute_ma(mstz_pts, 10), 2) if mstz_pts and compute_ma(mstz_pts, 10) is not None else None
    mstz_ma20 = round(compute_ma(mstz_pts, 20), 2) if mstz_pts and compute_ma(mstz_pts, 20) is not None else None
    mstz_ma50 = round(compute_ma(mstz_pts, 50), 2) if mstz_pts and compute_ma(mstz_pts, 50) is not None else None

    if mstz_price is not None and mstz_ma10 is not None and mstz_ma20 is not None:
        if mstz_price > mstz_ma10 and mstz_price > mstz_ma20:
            mstz_trend = "MSTZ 站上 MA10/MA20（空头动量占优）"
        elif mstz_price < mstz_ma10 and mstz_price < mstz_ma20:
            mstz_trend = "MSTZ 低于 MA10/MA20（空头承压）"
        else:
            mstz_trend = "MSTZ 均线附近震荡"
    else:
        mstz_trend = "暂无均线状态"

    rv20 = round(float(rv20_pts[-1][1]), 1) if rv20_pts else None
    if rv20 is not None:
        if rv20 >= float(rules["rv20_high"]):
            decay_level = "high"
            decay_warn = f"MSTR 20D 实现波动率高达 {rv20:.1f}%，无单边下跌时 2x 反向 ETF 每日再平衡损耗极大，忌重仓横盘久拿。"
        elif rv20 >= float(rules["rv20_medium"]):
            decay_level = "medium"
            decay_warn = f"MSTR 20D 波动率 {rv20:.1f}%（中等偏高），注意控制持仓周期与止损纪律。"
        else:
            decay_level = "low"
            decay_warn = f"MSTR 20D 波动率 {rv20:.1f}% 处于相对温和区间，再平衡路径损耗可控。"
    else:
        decay_level = "medium"
        decay_warn = "暂无波动率数据。"

    mnav_ref = mnav_basic if mnav_basic is not None else 1.5
    if ratio_light == "green" and mnav_ref >= float(rules["mnav_high"]):
        verdict = "高溢价 + 溢价拐头向下（MSTZ 右侧顺风窗口）"
        short_light = "green"
    elif ratio_light == "red" or mnav_ref <= float(rules["mnav_low"]):
        if mnav_ref <= float(rules["mnav_low"]):
            verdict = "mNAV 处于低溢价压缩区，向下空间有限（赔率偏低）"
        else:
            verdict = "MSTR/BTC 处于溢价扩张期，警惕轧空风险（忌逆势摸顶）"
        short_light = "red"
    elif decay_level == "high":
        verdict = "高波动横盘/分歧区，2x 反向损耗显著（轻仓观察为主）"
        short_light = "yellow"
    else:
        verdict = "溢价中等且动能中性，等待 MSTR/BTC 明确破位信号"
        short_light = "yellow"

    return {
        "mstr_price": mstr_price,
        "btc_price": btc_price,
        "mstz_price": mstz_price,
        "mnav_basic": mnav_basic,
        "mnav_diluted": mnav_diluted,
        "mnav_percentile": mnav_percentile,
        "holdings_btc": holdings_btc,
        "basic_shares_m": basic_shares_m,
        "diluted_shares_m": diluted_shares_m,
        "net_debt_pref_usd_b": net_debt_pref_usd_b,
        "holdings_as_of": str(baseline["holdings_as_of"]),
        "holdings_source": str(baseline["holdings_source"]),
        "mstr_btc_ratio": ratio_val,
        "mstr_btc_ma10": ratio_ma10,
        "mstr_btc_ma20": ratio_ma20,
        "mstr_btc_inflection": inflection,
        "mstr_btc_light": ratio_light,
        "mstz_ma10": mstz_ma10,
        "mstz_ma20": mstz_ma20,
        "mstz_ma50": mstz_ma50,
        "mstz_trend_label": mstz_trend,
        "mstr_rv20_pct": rv20,
        "decay_risk_level": decay_level,
        "decay_warning": decay_warn,
        "short_window_verdict": verdict,
        "short_window_light": short_light,
    }


def compute_matrix(
    equities: dict[str, list[list[Any]]],
    gold: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    equities_trend: list[dict[str, Any]],
    mstz_panel: dict[str, Any],
    crypto_extra: dict[str, Any],
) -> dict[str, Any]:
    spy_trend = next((x for x in equities_trend if x["symbol"] == "SPY"), None)
    soxx_ratio_pts = equities.get("soxx_spy_ratio", [])
    soxx_ma50 = compute_ma(soxx_ratio_pts, 50)
    soxx_latest = float(soxx_ratio_pts[-1][1]) if soxx_ratio_pts else None
    soxx_arrow = "↗ 半导体跑赢" if (soxx_latest and soxx_ma50 and soxx_latest >= soxx_ma50) else "↘ 半导体走弱"

    erp_pts = equities.get("erp", [])
    erp_latest = float(erp_pts[-1][1]) if erp_pts else None
    m7_pts = equities.get("m7_sp500_share", [])
    m7_latest = float(m7_pts[-1][1]) if m7_pts else None

    eq_badges: list[str] = [soxx_arrow]
    if erp_latest is not None:
        eq_badges.append(f"ERP {erp_latest:+.2f}%" if erp_latest < 0.5 else f"ERP {erp_latest:.2f}%")
    if m7_latest is not None:
        eq_badges.append(f"M7占比 {m7_latest:.1f}%")

    eq_light = spy_trend["light"] if spy_trend else "yellow"
    eq_trend_lbl = spy_trend["trend_state"] if spy_trend else "数据缺失"
    eq_primary = f"SPY ${spy_trend['price']:.2f} (20D {spy_trend['mom_20d_pct']:+.1f}%)" if spy_trend else "N/A"
    eq_summary = (
        f"美股呈{eq_trend_lbl}，{soxx_arrow}；"
        + (f"ERP {erp_latest:.2f}% 偏低需留意估值波动。" if erp_latest is not None and erp_latest < 0.5 else "产业景气与趋势结构良好。")
    )

    gld_pts = gold.get("gld", [])
    tips_pts = gold.get("tips_10y", [])
    gld_tlt_pts = gold.get("gld_tlt_ratio", [])
    if gld_pts:
        gld_p = float(gld_pts[-1][1])
        gld_ma20 = compute_ma(gld_pts, 20) or gld_p
        gld_ma50 = compute_ma(gld_pts, 50) or gld_p
        gld_ma200 = compute_ma(gld_pts, 200) or gld_p
        if gld_p >= gld_ma20 and gld_p >= gld_ma50 and gld_p >= gld_ma200:
            g_light, g_lbl = "green", "多头排列"
        elif gld_p >= gld_ma200:
            g_light, g_lbl = "yellow", "高位震荡"
        else:
            g_light, g_lbl = "red", "偏弱回调"
        g_primary = f"GLD ${gld_p:.2f}"
    else:
        g_light, g_lbl, g_primary = "yellow", "数据缺失", "N/A"

    tips_val = float(tips_pts[-1][1]) if tips_pts else None
    _, tips_4w, _ = compute_changes("tips_10y", tips_pts) if tips_pts else (None, None, None)
    gld_tlt_val = float(gld_tlt_pts[-1][1]) if gld_tlt_pts else None
    gld_tlt_ma20 = compute_ma(gld_tlt_pts, 20)
    g_badges: list[str] = []
    if tips_val is not None:
        tips_dir = "回落利多" if (tips_4w is not None and tips_4w < 0) else "偏高/上行"
        g_badges.append(f"TIPS {tips_val:.2f}% ({tips_dir})")
    if gld_tlt_val is not None and gld_tlt_ma20 is not None:
        g_badges.append("GLD/TLT 走强" if gld_tlt_val >= gld_tlt_ma20 else "GLD/TLT 走弱")

    g_summary = f"黄金{g_lbl}，{'实物避险相对美债占优。' if (gld_tlt_val and gld_tlt_ma20 and gld_tlt_val >= gld_tlt_ma20) else '强美元与高实际利率形成压制。'}"

    btc_pts = crypto.get("btc", [])
    sc_g_pts = crypto.get("stablecoin_30d_growth", [])
    if btc_pts:
        btc_p = float(btc_pts[-1][1])
        btc_ma20 = compute_ma(btc_pts, 20) or btc_p
        btc_ma50 = compute_ma(btc_pts, 50) or btc_p
        btc_ma200 = compute_ma(btc_pts, 200) or btc_p
        if btc_p >= btc_ma20 and btc_p >= btc_ma50 and btc_p >= btc_ma200:
            c_light, c_lbl = "green", "多头趋势"
        elif btc_p >= btc_ma200 or btc_p >= btc_ma50:
            c_light, c_lbl = "yellow", "宽幅震荡"
        else:
            c_light, c_lbl = "red", "空头回调"
        c_primary = f"BTC ${btc_p:,.0f}"
    else:
        c_light, c_lbl, c_primary = "yellow", "数据缺失", "N/A"

    c_badges: list[str] = []
    if sc_g_pts:
        c_badges.append(f"稳定币 30D {float(sc_g_pts[-1][1]):+.2f}%")
    if crypto_extra.get("fear_greed_value") is not None:
        c_badges.append(f"恐慌贪婪 {int(crypto_extra['fear_greed_value'])}")
    if crypto_extra.get("btc_dominance") is not None:
        c_badges.append(f"BTC.D {crypto_extra['btc_dominance']:.1f}%")

    c_summary = f"加密大盘处于{c_lbl}，链上稳定币流动性与市场情绪共同决定上行斜率。"

    mnav_b = mstz_panel.get("mnav_basic")
    mnav_pct = mstz_panel.get("mnav_percentile")
    rv20 = mstz_panel.get("mstr_rv20_pct")
    m_badges: list[str] = []
    if mnav_pct is not None:
        m_badges.append(f"mNAV分位 {mnav_pct:.0f}%")
    if rv20 is not None:
        m_badges.append(f"RV20 {rv20:.1f}%")
    m_badges.append(
        "高损耗预警" if mstz_panel["decay_risk_level"] == "high"
        else "中等波动" if mstz_panel["decay_risk_level"] == "medium"
        else "损耗可控"
    )

    return {
        "equities": {
            "title": "美股与半导体",
            "tickers": "SPY / QQQ / SOXX / NVDA",
            "light": eq_light,
            "trend_label": eq_trend_lbl,
            "primary_metric": eq_primary,
            "secondary_badges": eq_badges,
            "summary": eq_summary,
        },
        "gold": {
            "title": "黄金宏观趋势",
            "tickers": "GLD / TLT / TIPS",
            "light": g_light,
            "trend_label": g_lbl,
            "primary_metric": g_primary,
            "secondary_badges": g_badges,
            "summary": g_summary,
        },
        "crypto": {
            "title": "加密大盘流动性",
            "tickers": "BTC / IBIT / 稳定币",
            "light": c_light,
            "trend_label": c_lbl,
            "primary_metric": c_primary,
            "secondary_badges": c_badges,
            "summary": c_summary,
        },
        "mstz": {
            "title": "MSTR / MSTZ 做空观察",
            "tickers": "MSTZ (2x Short) / MSTR",
            "light": mstz_panel["short_window_light"],
            "trend_label": mstz_panel["mstr_btc_inflection"],
            "primary_metric": f"mNAV {mnav_b:.2f}x" if mnav_b is not None else "N/A",
            "secondary_badges": m_badges,
            "summary": mstz_panel["short_window_verdict"],
        },
    }


def interpret_2y_dff_spread(spread: float | None) -> str:
    if spread is None:
        return "暂无 2Y 美债与 EFFR 利差数据。"
    if spread <= -0.50:
        return f"2Y 美债低于有效联邦基金利率 {abs(spread):.2f}%，市场强烈抢跑降息周期。"
    if spread <= -0.15:
        return f"2Y 美债低于 EFFR {abs(spread):.2f}%，市场温和定价降息预期。"
    if spread <= 0.15:
        return f"2Y 美债与 EFFR 利差仅 {spread:+.2f}%，短期政策利率预期趋于按兵不动。"
    return f"2Y 美债高于 EFFR {spread:+.2f}%，利率市场明确押注继续加息或高利率更久。"


def build_metric_entry(
    key: str,
    module: str,
    title: str,
    subtitle: str,
    series_obj: dict[str, Any],
    note: str,
    percentile_window: str = "10Y",
    lookback_years: int | None = 10,
) -> dict[str, Any]:
    pts = series_obj.get("points") or []
    unit = str(series_obj.get("unit") or "")
    source = str(series_obj.get("source") or "")

    if not pts:
        return {
            "key": key,
            "module": module,
            "title": title,
            "subtitle": subtitle,
            "latest_value": None,
            "latest_date": "",
            "unit": unit,
            "change_1d": None,
            "change_4w": None,
            "change_13w": None,
            "percentile": None,
            "percentile_window": percentile_window,
            "tag": "暂无数据",
            "tag_tone": "neutral",
            "source": source,
            "note": note,
        }

    latest_date = str(pts[-1][0])
    latest_val = float(pts[-1][1])
    c1d, c4w, c13w = compute_changes(key, pts)
    pct = compute_percentile(pts, lookback_years=lookback_years)

    tag = "中性观察"
    tone = "neutral"

    if key == "net_liquidity":
        if c4w is not None and c4w >= 1.0:
            tag, tone = "流动性扩张", "green"
        elif c4w is not None and c4w <= -1.0:
            tag, tone = "流动性收缩", "red"
        else:
            tag, tone = "流量走平 · 看缓冲", "yellow"
    elif key == "sofr_iorb_spread":
        if latest_val >= 1.0:
            tag, tone = f"融资穿透上限 ({latest_val:+.1f}bp)", "red"
        elif latest_val >= -2.0:
            tag, tone = f"短端摩擦抬升 ({latest_val:+.1f}bp)", "yellow"
        else:
            tag, tone = "隔夜融资充裕", "green"
    elif key == "reserve_buffer":
        if latest_val < 11.8:
            tag, tone = "逼近稀缺红线 (<12%)", "red"
        elif latest_val < 13.0:
            tag, tone = "准备金缓冲偏薄", "yellow"
        else:
            tag, tone = "准备金充裕", "green"
    elif key == "bank_cash_buffer":
        if latest_val < 12.2:
            tag, tone = "银行现金极薄", "red"
        elif latest_val < 13.5:
            tag, tone = "银行现金偏低", "yellow"
        else:
            tag, tone = "现金缓冲健康", "green"
    elif key == "bills_share":
        if latest_val >= 22.0:
            tag, tone = "短债依赖高位 (>22%)", "red"
        elif latest_val >= 19.0:
            tag, tone = "短债占比偏高", "yellow"
        else:
            tag, tone = "发债结构均衡", "green"
    elif key == "rrp":
        if latest_val < 50.0:
            tag, tone = "缓冲垫耗尽 (<$50B)", "red"
        elif latest_val < 200.0:
            tag, tone = "缓冲垫偏薄", "yellow"
        else:
            tag, tone = "缓冲垫充足", "green"
    elif key == "srf_daily":
        peak_20 = max(float(p[1]) for p in pts[-20:]) if pts else 0.0
        if latest_val >= 10.0 or peak_20 >= 25.0:
            tag, tone = f"20D峰值 ${peak_20:.1f}B · 吃紧", "red"
        elif latest_val >= 0.5 or peak_20 >= 10.0:
            tag, tone = f"持续非零 (20D峰 ${peak_20:.1f}B)", "yellow"
        else:
            tag, tone = "短端资金平稳", "green"
    elif key == "hy_oas":
        if pct is not None and pct >= 85.0 or latest_val >= 4.5:
            tag, tone = f"信用走阔 ({pct:.0f}%分位)" if pct is not None else "信用压力报警", "red"
        elif latest_val >= 3.4 or (pct is not None and pct >= 60.0):
            tag, tone = "信用中性偏紧", "yellow"
        else:
            tag, tone = "信用宽松", "green"
    elif key == "nfci":
        if latest_val < -0.2:
            tag, tone = "金融条件宽松", "green"
        elif latest_val < 0.0:
            tag, tone = "温和宽松", "yellow"
        else:
            tag, tone = "金融条件偏紧", "red"
    elif key == "t10y2y":
        if latest_val > 0.15:
            tag, tone = "曲线正常/陡峭化", "green"
        elif latest_val >= 0.0:
            tag, tone = "曲线走平", "yellow"
        else:
            tag, tone = "曲线倒挂", "red"
    elif key == "vix":
        if latest_val < 18.0:
            tag, tone = "低波平稳", "green"
        elif latest_val < 25.0:
            tag, tone = "波动抬升", "yellow"
        else:
            tag, tone = "恐慌高波", "red"
    elif key == "erp":
        if latest_val >= 1.5:
            tag, tone = "股债性价比健康", "green"
        elif latest_val >= 0.0:
            tag, tone = "溢价偏薄", "yellow"
        else:
            tag, tone = "负溢价警示", "red"
    elif key == "household_equity_share":
        if pct is not None and pct >= 90.0:
            tag, tone = "极度拥挤 (90%+)", "red"
        elif pct is not None and pct >= 70.0:
            tag, tone = "配置偏高", "yellow"
        else:
            tag, tone = "配置温和", "green"
    elif key == "m7_sp500_share":
        if latest_val >= 32.0:
            tag, tone = "巨头高度集中", "yellow"
        else:
            tag, tone = "集中度适中", "neutral"
    elif key == "stablecoin_30d_growth":
        if latest_val >= 2.0:
            tag, tone = "链上增量加速", "green"
        elif latest_val >= 0.0:
            tag, tone = "温和流入", "yellow"
        else:
            tag, tone = "资金净流出", "red"
    elif key in ("mstr_mnav_basic", "mstr_mnav_diluted"):
        if latest_val >= 2.2:
            tag, tone = "高溢价区", "yellow"
        elif latest_val <= 1.3:
            tag, tone = "低溢价区", "neutral"
        else:
            tag, tone = "中等溢价", "neutral"
    elif key == "mstr_rv20":
        if latest_val >= 95.0:
            tag, tone = "极高波动损耗", "red"
        elif latest_val >= 65.0:
            tag, tone = "高波动注意", "yellow"
        else:
            tag, tone = "波动可控", "green"
    elif key == "fear_greed":
        if latest_val >= 75:
            tag, tone = "极度贪婪", "yellow"
        elif latest_val <= 25:
            tag, tone = "极度恐慌", "red"
        else:
            tag, tone = "情绪中性", "neutral"
    elif key == "tips_10y":
        if latest_val >= 2.35:
            tag, tone = "高实际利率压制", "red"
        elif latest_val >= 1.6:
            tag, tone = "实际利率偏高", "yellow"
        else:
            tag, tone = "实际利率友好", "green"
    elif key == "dgs2_minus_dff":
        if latest_val >= 0.35:
            tag, tone = "市场押注加息", "red"
        elif latest_val <= -0.25:
            tag, tone = "市场押注降息", "green"
        else:
            tag, tone = "政策预期平稳", "yellow"
    else:
        ma20 = compute_ma(pts, 20)
        ma50 = compute_ma(pts, 50)
        if ma20 is not None and ma50 is not None:
            if latest_val >= ma20 and latest_val >= ma50:
                tag, tone = "站稳均线偏强", "green"
            elif latest_val < ma20 and latest_val < ma50:
                tag, tone = "跌破均线偏弱", "red"
            else:
                tag, tone = "均线震荡", "yellow"

    return {
        "key": key,
        "module": module,
        "title": title,
        "subtitle": subtitle,
        "latest_value": round(latest_val, 4) if abs(latest_val) < 10 else round(latest_val, 2),
        "latest_date": latest_date,
        "unit": unit,
        "change_1d": c1d,
        "change_4w": c4w,
        "change_13w": c13w,
        "percentile": pct,
        "percentile_window": percentile_window,
        "tag": tag,
        "tag_tone": tone,
        "source": source,
        "note": note,
    }


# ---------------------------------------------------------------------------
# Offline Seed Generator (--offline-seed, covers ALL v2.0 micro+macro series)
# ---------------------------------------------------------------------------

def generate_offline_seed_data() -> dict[str, Any]:
    rng = random.Random(42)
    end_date = dt.date(2026, 12, 18)
    start_date = dt.date(2016, 12, 19)

    daily_dates: list[str] = []
    cur = start_date
    while cur <= end_date:
        if cur.weekday() < 5:
            daily_dates.append(cur.isoformat())
        cur += dt.timedelta(days=1)

    calendar_dates: list[str] = []
    cur = start_date
    while cur <= end_date:
        calendar_dates.append(cur.isoformat())
        cur += dt.timedelta(days=1)

    weekly_dates = [d for d in daily_dates if parse_date(d).weekday() == 2]

    def gen_walk(
        dates: list[str],
        start_val: float,
        drift: float,
        vol: float,
        floor: float | None = None,
        ceil: float | None = None,
        mean_revert: tuple[float, float] | None = None,
    ) -> list[tuple[str, float]]:
        val = start_val
        out: list[tuple[str, float]] = []
        for d in dates:
            shock = rng.gauss(drift, vol)
            if mean_revert is not None:
                target, speed = mean_revert
                val = val + shock + (target - val) * speed
            else:
                val = val * math.exp(shock)
            if floor is not None:
                val = max(floor, val)
            if ceil is not None:
                val = min(ceil, val)
            out.append((d, val))
        return out

    walcl_raw = [(d, 6750.0 + 180.0 * math.sin(i / 35.0) + rng.gauss(0, 18.0)) for i, d in enumerate(weekly_dates)]
    reserves_raw = [(d, max(2900.0, 3400.0 - 0.8 * i + rng.gauss(0, 25.0))) for i, d in enumerate(weekly_dates)]
    bank_assets_raw = [(d, 20000.0 + 12.5 * i) for i, d in enumerate(weekly_dates)]
    bank_cash_raw = [(d, bank_assets_raw[i][1] * max(0.116, 0.155 - 0.000075 * i)) for i, d in enumerate(weekly_dates)]
    tga_raw = [(d, 720.0 + 180.0 * math.cos(i / 140.0) + rng.gauss(0, 14.0)) for i, d in enumerate(daily_dates)]
    rrp_raw = [(d, max(0.5, 450.0 - 0.2 * i + rng.gauss(0, 6.0))) for i, d in enumerate(daily_dates)]
    srf_raw = [(d, 1.0 if i > len(daily_dates) - 25 and i % 4 == 0 else (38.0 if i == len(daily_dates) - 14 else 0.0)) for i, d in enumerate(daily_dates)]
    sofr_iorb_raw = [(d, -6.0 + 8.0 * (i / max(1, len(daily_dates))) + rng.gauss(0, 0.6)) for i, d in enumerate(daily_dates)]
    sofr_tail_raw = [(d, 8.0 + rng.gauss(0, 1.5)) for d in daily_dates]
    cp_tbill_raw = [(d, max(1.0, 12.0 + rng.gauss(0, 4.0))) for d in weekly_dates]
    swaps_raw = [(d, 0.12) for d in weekly_dates]
    f_repo_raw = [(d, 325.0 + rng.gauss(0, 8.0)) for d in weekly_dates]
    bills_raw = [(d, 16.0 + 7.4 * (i / max(1, len(weekly_dates)))) for i, d in enumerate(weekly_dates[::4])]

    hy_oas_raw = gen_walk(daily_dates, 3.25, 0.0, 0.04, floor=2.55, ceil=8.0, mean_revert=(3.75, 0.015))
    us10y_raw = gen_walk(daily_dates, 3.60, 0.0, 0.03, floor=1.0, ceil=5.20, mean_revert=(4.95, 0.01))
    us2y_raw = gen_walk(daily_dates, 3.40, 0.0, 0.03, floor=0.5, ceil=5.20, mean_revert=(4.80, 0.01))
    dff_raw = [(d, 4.14) for d in daily_dates]
    t10y2y_raw = [(d, us10y_raw[i][1] - us2y_raw[i][1]) for i, d in enumerate(daily_dates)]
    nfci_raw = gen_walk(weekly_dates, -0.40, 0.0, 0.03, floor=-0.85, ceil=1.0, mean_revert=(-0.38, 0.04))
    tips_10y_raw = gen_walk(daily_dates, 1.40, 0.0, 0.025, floor=-1.0, ceil=3.10, mean_revert=(2.85, 0.01))
    breakeven_10y_raw = [(d, max(1.10, us10y_raw[i][1] - tips_10y_raw[i][1])) for i, d in enumerate(daily_dates)]
    household_eq_raw = [(f"{y}-01-01", 26.0 + (y - 1995) * 0.7) for y in range(1995, 2027)]

    dxy_raw = gen_walk(daily_dates, 100.0, 0.0, 0.004, floor=89.0, ceil=114.0, mean_revert=(106.2, 0.008))
    vix_raw = gen_walk(daily_dates, 16.0, 0.0, 0.9, floor=11.0, ceil=60.0, mean_revert=(19.5, 0.04))
    spy_raw = gen_walk(daily_dates, 240.0, 0.0004, 0.0095)
    qqq_raw = gen_walk(daily_dates, 130.0, 0.00055, 0.0125)
    soxx_raw = gen_walk(daily_dates, 45.0, 0.0006, 0.0175)
    nvda_raw = gen_walk(daily_dates, 3.0, 0.0014, 0.026)
    smh_raw = gen_walk(daily_dates, 40.0, 0.00065, 0.0175)
    rsp_raw = gen_walk(daily_dates, 92.0, 0.0003, 0.0095)
    hyg_raw = gen_walk(daily_dates, 80.0, 0.0, 0.004)
    lqd_raw = gen_walk(daily_dates, 110.0, 0.0, 0.004)
    ief_raw = gen_walk(daily_dates, 95.0, 0.0, 0.004)

    gld_raw = gen_walk(daily_dates, 120.0, 0.00035, 0.0088)
    tlt_raw = gen_walk(daily_dates, 118.0, -0.00012, 0.0092)
    gc_raw = [(d, gld_raw[i][1] * 10.65) for i, d in enumerate(daily_dates)]
    hg_raw = [(d, (gc_raw[i][1] / 1000.0) * 1.55) for i, d in enumerate(daily_dates)]
    btc_raw = gen_walk(calendar_dates, 1200.0, 0.0012, 0.032)
    btc_map = dict(btc_raw)
    mstr_raw = [(d, btc_map.get(d, 50000.0) * 0.0022 * 1.3) for d in daily_dates]
    mstz_raw = [(d, 10.5) for d in daily_dates if d >= "2024-08-15"]
    ibit_raw = [(d, btc_map[d] / 1755.0) for d in daily_dates if d >= "2024-01-11"]
    sc_raw = [(d, 280.0 - 0.03 * max(0, i - 2500)) for i, d in enumerate(calendar_dates) if d >= "2018-01-01"]
    fng_raw = [(d, 18.0) for d in calendar_dates[-365:]]

    return {
        "walcl": walcl_raw,
        "bank_reserves": reserves_raw,
        "bank_assets": bank_assets_raw,
        "bank_cash": bank_cash_raw,
        "tga": tga_raw,
        "rrp": rrp_raw,
        "srf": srf_raw,
        "sofr_iorb": sofr_iorb_raw,
        "sofr_tail": sofr_tail_raw,
        "cp_tbill": cp_tbill_raw,
        "swaps": swaps_raw,
        "f_repo": f_repo_raw,
        "bills_share": bills_raw,
        "hy_oas": hy_oas_raw,
        "us10y": us10y_raw,
        "us2y": us2y_raw,
        "dff": dff_raw,
        "t10y2y": t10y2y_raw,
        "nfci": nfci_raw,
        "tips_10y": tips_10y_raw,
        "breakeven_10y": breakeven_10y_raw,
        "household_eq": household_eq_raw,
        "yahoo": {
            "DX-Y.NYB": dxy_raw,
            "^VIX": vix_raw,
            "SPY": spy_raw,
            "QQQ": qqq_raw,
            "SOXX": soxx_raw,
            "NVDA": nvda_raw,
            "SMH": smh_raw,
            "RSP": rsp_raw,
            "AAPL": gen_walk(daily_dates, 30.0, 0.0007, 0.014),
            "MSFT": gen_walk(daily_dates, 64.0, 0.00065, 0.014),
            "AMZN": gen_walk(daily_dates, 40.0, 0.0006, 0.016),
            "GOOGL": gen_walk(daily_dates, 41.0, 0.00055, 0.015),
            "META": gen_walk(daily_dates, 120.0, 0.00055, 0.02),
            "TSLA": gen_walk(daily_dates, 15.0, 0.0009, 0.03),
            "GLD": gld_raw,
            "TLT": tlt_raw,
            "HG=F": hg_raw,
            "GC=F": gc_raw,
            "HYG": hyg_raw,
            "LQD": lqd_raw,
            "IEF": ief_raw,
            "BTC-USD": btc_raw,
            "MSTR": mstr_raw,
            "MSTZ": mstz_raw,
            "IBIT": ibit_raw,
        },
        "stablecoins": sc_raw,
        "fear_greed": (fng_raw, "Extreme Fear"),
        "btc_dominance": 55.2,
        "fomc_meetings": [
            {
                "title": "Fed decision in January? (Demo)",
                "end_date": "2027-01-27",
                "volume_usd": 14620000.0,
                "url": "https://polymarket.com",
                "outcomes": [
                    {"label": "维持不变", "raw_label": "No change", "probability": 22.0},
                    {"label": "加息 25bp+", "raw_label": "25 bps increase", "probability": 76.0},
                ],
            }
        ],
    }


# ---------------------------------------------------------------------------
# Main ETL Pipeline
# ---------------------------------------------------------------------------

def run_pipeline(
    output_dir: Path,
    config_path: Path,
    baseline_path: Path,
    offline_seed: bool = False,
    carry_from: Path | None = None,
) -> None:
    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)
    with baseline_path.open("r", encoding="utf-8") as f:
        mstr_baseline = json.load(f)

    prev_histories = load_previous_histories(carry_from or output_dir)

    ok_sources: list[str] = []
    warnings: list[str] = []
    stale_sources: list[str] = []

    now_utc = dt.datetime.now(dt.timezone.utc)
    min_date_10y = (now_utc.date() - dt.timedelta(days=3652)).isoformat()
    min_date_35y = (now_utc.date() - dt.timedelta(days=365 * 35)).isoformat()
    cur_year = now_utc.year
    curve_years = list(range(cur_year - 10, cur_year + 1))

    yahoo_symbols = [
        "DX-Y.NYB", "^VIX",
        "SPY", "QQQ", "SOXX", "NVDA", "SMH", "RSP",
        "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
        "GLD", "TLT", "HG=F", "GC=F",
        "HYG", "LQD", "IEF",
        "BTC-USD", "MSTR", "MSTZ", "IBIT",
    ]
    # Only try FRED for the few non-Fed/Treasury series (HY OAS, Z.1 Household Equity, USREC, NFCI)
    fred_optional_ids = ["BAMLH0A0HYM2", "NFCI", "USREC", "BOGZ1FL153064486Q"]

    walcl_pts: list[list[Any]] = []
    bank_reserves_pts: list[list[Any]] = []
    reserve_buffer_pts: list[list[Any]] = []
    bank_cash_buffer_pts: list[list[Any]] = []
    bank_cash_tiering_pts: list[list[Any]] = []
    fed_swap_pts: list[list[Any]] = []
    foreign_repo_pts: list[list[Any]] = []
    tga_pts: list[list[Any]] = []
    rrp_pts: list[list[Any]] = []
    srf_pts: list[list[Any]] = []
    sofr_iorb_pts: list[list[Any]] = []
    sofr_tail_pts: list[list[Any]] = []
    cp_tbill_pts: list[list[Any]] = []
    bills_share_pts: list[list[Any]] = []
    us10y_pts: list[list[Any]] = []
    us2y_pts: list[list[Any]] = []
    dff_pts: list[list[Any]] = []
    t10y2y_pts: list[list[Any]] = []
    tips_10y_pts: list[list[Any]] = []
    breakeven_10y_pts: list[list[Any]] = []
    hy_oas_pts: list[list[Any]] = []
    hy_oas_source = "FRED BAMLH0A0HYM2"
    nfci_pts: list[list[Any]] = []
    household_eq_pts: list[list[Any]] = []
    recession_bands: list[list[str]] = list(CANONICAL_NBER_RECESSIONS)

    yahoo_raw: dict[str, list[tuple[str, float]]] = {}
    multpl_raw: list[tuple[str, float]] = []
    sc_raw: list[tuple[str, float]] = []
    fng_raw: list[tuple[str, float]] = []
    fng_label = ""
    btc_dominance: float | None = None
    fomc_meetings: list[dict[str, Any]] = []
    used_cper_fallback = False

    if offline_seed:
        seed = generate_offline_seed_data()
        walcl_pts = clean_points(seed["walcl"], min_date=min_date_10y, decimals=2)
        bank_reserves_pts = clean_points(seed["bank_reserves"], min_date=min_date_10y, decimals=2)
        bank_assets_pts = clean_points(seed["bank_assets"], min_date=min_date_10y, decimals=2)
        bank_cash_pts = clean_points(seed["bank_cash"], min_date=min_date_10y, decimals=2)
        reserve_buffer_pts = compute_ratio_series(bank_reserves_pts, bank_assets_pts, multiplier=100.0, decimals=2, max_lag_days=14)
        bank_cash_buffer_pts = compute_ratio_series(bank_cash_pts, bank_assets_pts, multiplier=100.0, decimals=2, max_lag_days=14)
        bank_cash_tiering_pts = clean_points([(d, 2.2) for d, _ in bank_assets_pts], decimals=2)
        tga_pts = clean_points(seed["tga"], min_date=min_date_10y, decimals=2)
        rrp_pts = clean_points(seed["rrp"], min_date=min_date_10y, decimals=2)
        srf_pts = clean_points(seed["srf"], min_date="2021-07-28", decimals=3)
        sofr_iorb_pts = clean_points(seed["sofr_iorb"], min_date=min_date_10y, decimals=2)
        sofr_tail_pts = clean_points(seed["sofr_tail"], min_date=min_date_10y, decimals=2)
        cp_tbill_pts = clean_points(seed["cp_tbill"], min_date=min_date_10y, decimals=1)
        fed_swap_pts = clean_points(seed["swaps"], min_date=min_date_10y, decimals=3)
        foreign_repo_pts = clean_points(seed["f_repo"], min_date=min_date_10y, decimals=2)
        bills_share_pts = clean_points(seed["bills_share"], min_date=min_date_10y, decimals=2)
        hy_oas_pts = clean_points(seed["hy_oas"], min_date=min_date_10y, decimals=2)
        us10y_pts = clean_points(seed["us10y"], min_date=min_date_10y, decimals=2)
        us2y_pts = clean_points(seed["us2y"], min_date=min_date_10y, decimals=2)
        dff_pts = clean_points(seed["dff"], min_date=min_date_10y, decimals=2)
        t10y2y_pts = clean_points(seed["t10y2y"], min_date="1976-06-01", decimals=2)
        nfci_pts = clean_points(seed["nfci"], min_date=min_date_10y, decimals=3)
        tips_10y_pts = clean_points(seed["tips_10y"], min_date=min_date_10y, decimals=2)
        breakeven_10y_pts = clean_points(seed["breakeven_10y"], min_date=min_date_10y, decimals=2)
        household_eq_pts = clean_points(seed["household_eq"], min_date=min_date_35y, decimals=2)
        yahoo_raw = seed["yahoo"]
        sc_raw = seed["stablecoins"]
        fng_raw, fng_label = seed["fear_greed"]
        btc_dominance = seed["btc_dominance"]
        fomc_meetings = seed["fomc_meetings"]
        ok_sources.append("Offline Seed (Macro+Micro v2.0)")
        warnings.append("Generated with --offline-seed synthetic demo data.")
    else:
        # Fetch Fed Board DDP packages sequentially with a gentle pause to avoid federalreserve.gov burst drops
        def _fetch_fed_ddp_bundle() -> dict[str, Any]:
            bundle: dict[str, Any] = {}
            specs = [
                ("h41_fac", "H41", FED_H41_FACTORS_HASH, 600),
                ("h41_ast", "H41", FED_H41_ASSETS_HASH, 600),
                ("h8_all", "H8", FED_H8_ALL_SA_HASH, 600),
                ("h8_dom", "H8", FED_H8_DOMESTIC_SA_HASH, 600),
                ("h8_lrg", "H8", FED_H8_LARGE_SA_HASH, 600),
                ("h15_cp", "H15", FED_H15_CP_HASH, 600),
            ]
            for name, rel, h, n_obs in specs:
                try:
                    bundle[name] = (fetch_fed_ddp_table(rel, h, n_obs), None)
                except Exception as exc:  # noqa: BLE001
                    bundle[name] = (None, exc)
                time.sleep(0.25)
            return bundle

        # Fetch Yahoo symbols gently (2 threads + stagger) to prevent HTTP 429 rate-limit bursts
        def _fetch_yahoo_bundle() -> dict[str, tuple[list[tuple[str, float]] | None, Exception | None]]:
            res_map: dict[str, tuple[list[tuple[str, float]] | None, Exception | None]] = {}
            for sym in yahoo_symbols:
                try:
                    pts, _ = fetch_yahoo_series(sym, "10y")
                    res_map[sym] = (pts, None)
                except Exception as exc:  # noqa: BLE001
                    res_map[sym] = (None, exc)
                time.sleep(0.18)
            return res_map

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            f_fed_bundle = pool.submit(_fetch_fed_ddp_bundle)
            f_yahoo_bundle = pool.submit(_fetch_yahoo_bundle)
            f_sofr = pool.submit(fetch_nyfed_rate, "secured/sofr", "2018-04-01")
            f_effr = pool.submit(fetch_nyfed_rate, "unsecured/effr", "2016-12-01")
            f_rrp = pool.submit(fetch_nyfed_repo_ops, "reverserepo", "Reverse Repo", 500)
            f_srf = pool.submit(fetch_nyfed_repo_ops, "repo", "Repo", 500)
            f_tga = pool.submit(fetch_treasury_daily_tga, 2000)
            f_bills = pool.submit(fetch_treasury_bills_share, 2500)
            f_nom_curve = pool.submit(fetch_treasury_daily_curves, "daily_treasury_yield_curve", curve_years)
            f_real_curve = pool.submit(fetch_treasury_daily_curves, "daily_treasury_real_yield_curve", curve_years)
            f_nfci = pool.submit(fetch_chicagofed_nfci)

            fred_futs = {pool.submit(fetch_fred_series, sid): sid for sid in fred_optional_ids}
            multpl_fut = pool.submit(fetch_multpl_pe)
            sc_fut = pool.submit(fetch_defillama_stablecoins)
            fng_fut = pool.submit(fetch_fear_greed)
            cg_fut = pool.submit(fetch_coingecko_btc_dominance)
            pm_fut = pool.submit(fetch_polymarket_fomc)

            fed_bundle = f_fed_bundle.result()

            # 1. Fed Board H.4.1 (WALCL, Reserves, Weekly TGA base, Swaps, Foreign Repo)
            tga_weekly_pts: list[list[Any]] = []
            h41_fac, err_fac = fed_bundle["h41_fac"]
            if h41_fac is not None:
                bank_reserves_pts = clean_points([(d, v / 1000.0) for d, v in h41_fac.get("RESH4R_XAW_N.WW", [])], min_date=min_date_10y, decimals=2)
                tga_weekly_pts = clean_points([(d, v / 1000.0) for d, v in h41_fac.get("RESPPLLDT_N.WW", [])], min_date=min_date_10y, decimals=2)
                fed_swap_pts = clean_points([(d, v / 1000.0) for d, v in h41_fac.get("RESH4SCS_N.WW", [])], min_date=min_date_10y, decimals=3)
                foreign_repo_pts = clean_points([(d, v / 1000.0) for d, v in h41_fac.get("RESPPLLRF_N.WW", [])], min_date=min_date_10y, decimals=2)
                if bank_reserves_pts:
                    ok_sources.append("FedBoard:H4.1_Factors")
            else:
                warnings.append(f"FedBoard:H4.1_Factors failed: {err_fac}")

            h41_ast, err_ast = fed_bundle["h41_ast"]
            if h41_ast is not None:
                walcl_pts = clean_points([(d, v / 1000.0) for d, v in h41_ast.get("RESPPMA_N.WW", [])], min_date=min_date_10y, decimals=2)
                if walcl_pts:
                    ok_sources.append("FedBoard:H4.1_WALCL")
            else:
                warnings.append(f"FedBoard:H4.1_WALCL failed: {err_ast}")

            # 2. Fed Board H.8 (Bank Cash Buffer, Reserve Buffer, Large-vs-Small Tiering)
            h8_all, err_h8 = fed_bundle["h8_all"]
            if h8_all is not None:
                all_cash_pts = clean_points(h8_all.get("B1048NCBA", []), min_date=min_date_10y, decimals=2)
                all_assets_pts = clean_points(h8_all.get("B1151NCBA", []), min_date=min_date_10y, decimals=2)
                bank_cash_buffer_pts = compute_ratio_series(all_cash_pts, all_assets_pts, multiplier=100.0, decimals=2)
                # bank_reserves_pts is $B while H.8 total assets is $M -> * 1000 * 100 = 100000
                reserve_buffer_pts = compute_ratio_series(
                    bank_reserves_pts, all_assets_pts, multiplier=100000.0, decimals=2, max_lag_days=14
                )
                if bank_cash_buffer_pts:
                    ok_sources.append("FedBoard:H8_AllBanks")
            else:
                warnings.append(f"FedBoard:H8_AllBanks failed: {err_h8}")

            h8_dom, err_dom = fed_bundle["h8_dom"]
            h8_lrg, err_lrg = fed_bundle["h8_lrg"]
            if h8_dom is not None and h8_lrg is not None:
                dom_cash = build_date_map(clean_points(h8_dom.get("B1048NDMA", []), min_date=min_date_10y, decimals=2))
                dom_tot = build_date_map(clean_points(h8_dom.get("B1151NDMA", []), min_date=min_date_10y, decimals=2))
                lrg_cash = build_date_map(clean_points(h8_lrg.get("B1048NLGA", []), min_date=min_date_10y, decimals=2))
                lrg_tot = build_date_map(clean_points(h8_lrg.get("B1151NLGA", []), min_date=min_date_10y, decimals=2))
                tier_raw: list[tuple[str, float]] = []
                for d_str, lt in lrg_tot.items():
                    dt_v = dom_tot.get(d_str)
                    dc_v = dom_cash.get(d_str)
                    lc_v = lrg_cash.get(d_str)
                    if dt_v and dc_v is not None and lc_v is not None and lt > 0 and (dt_v - lt) > 0:
                        lrg_pct = (lc_v / lt) * 100.0
                        sml_pct = ((dc_v - lc_v) / (dt_v - lt)) * 100.0
                        tier_raw.append((d_str, lrg_pct - sml_pct))
                bank_cash_tiering_pts = clean_points(tier_raw, min_date=min_date_10y, decimals=2)
                if bank_cash_tiering_pts:
                    ok_sources.append("FedBoard:H8_BankTiering")
            else:
                warnings.append(f"FedBoard:H8_BankTiering failed: {err_dom or err_lrg}")

            # 3. Fed Board H.15 (CP 90D - T-Bill 3M)
            h15_cp, err_cp = fed_bundle["h15_cp"]
            if h15_cp is not None:
                cp90 = build_date_map(clean_points(h15_cp.get("RIFSPPFAAD90_N.WF", []), min_date=min_date_10y, decimals=3))
                tb3 = build_date_map(clean_points(h15_cp.get("RIFSGFSM03_N.WF", []), min_date=min_date_10y, decimals=3))
                cp_raw = [(d, (cp90[d] - tb3[d]) * 100.0) for d in cp90 if d in tb3]
                cp_tbill_pts = clean_points(cp_raw, min_date=min_date_10y, decimals=1)
                if cp_tbill_pts:
                    ok_sources.append("FedBoard:H15_CP_TBill")
            else:
                warnings.append(f"FedBoard:H15_CP_TBill failed: {err_cp}")

            # 4. NY Fed Markets API (SOFR, EFFR -> IORB -> SOFR-IORB, ON RRP, SRF)
            sofr_raw_pts: list[tuple[str, float]] = []
            sofr_tail_raw: list[tuple[str, float]] = []
            try:
                sofr_rows = f_sofr.result()
                for row in sofr_rows:
                    d_str = str(row.get("effectiveDate") or "")[:10]
                    r_val = row.get("percentRate")
                    if d_str and r_val not in (None, "", "NA"):
                        try:
                            sofr_raw_pts.append((d_str, float(r_val)))
                        except (TypeError, ValueError):
                            pass
                    p1 = row.get("percentPercentile1")
                    p99 = row.get("percentPercentile99")
                    if d_str and p1 not in (None, "", "NA") and p99 not in (None, "", "NA"):
                        try:
                            sofr_tail_raw.append((d_str, (float(p99) - float(p1)) * 100.0))
                        except (TypeError, ValueError):
                            pass
                sofr_tail_pts = clean_points(sofr_tail_raw, min_date=min_date_10y, decimals=1)
                ok_sources.append("NYFed:SOFR")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"NYFed:SOFR failed: {exc}")

            iorb_map: dict[str, float] = {}
            try:
                effr_rows = f_effr.result()
                effr_raw_pts: list[tuple[str, float]] = []
                for row in effr_rows:
                    d_str = str(row.get("effectiveDate") or "")[:10]
                    r_val = row.get("percentRate")
                    t_from = row.get("targetRateFrom")
                    if d_str and r_val is not None:
                        effr_raw_pts.append((d_str, float(r_val)))
                    if d_str and t_from is not None:
                        # Fed operational corridor: IORB = target lower bound + 15bp (verified 4.00% -> 4.15% in Dec 2026)
                        iorb_map[d_str] = float(t_from) + 0.15
                dff_pts = clean_points(effr_raw_pts, min_date=min_date_10y, decimals=2)
                ok_sources.append("NYFed:EFFR")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"NYFed:EFFR failed: {exc}")

            if sofr_raw_pts and iorb_map:
                si_raw: list[tuple[str, float]] = []
                for d_str, s_val in sofr_raw_pts:
                    ib = iorb_map.get(d_str)
                    if ib is not None:
                        si_raw.append((d_str, (s_val - ib) * 100.0))
                sofr_iorb_pts = clean_points(si_raw, min_date=min_date_10y, decimals=1)

            try:
                rrp_pts = clean_points(f_rrp.result(), min_date=min_date_10y, decimals=3)
                ok_sources.append("NYFed:ON_RRP")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"NYFed:ON_RRP failed: {exc}")

            try:
                srf_pts = clean_points(f_srf.result(), min_date="2021-07-28", decimals=3)
                ok_sources.append("NYFed:SRF")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"NYFed:SRF failed: {exc}")

            # 5. US Treasury Fiscal Data (Daily TGA + MSPD T-Bills Share)
            try:
                daily_tga_pts = clean_points(f_tga.result(), min_date=min_date_10y, decimals=2)
                tga_pts = merge_points(tga_weekly_pts, daily_tga_pts, min_date=min_date_10y, decimals=2)
                ok_sources.append("Treasury:Daily_TGA")
            except Exception as exc:  # noqa: BLE001
                tga_pts = tga_weekly_pts
                warnings.append(f"Treasury:Daily_TGA failed (using weekly H.4.1 TGA): {exc}")

            try:
                bills_share_pts = clean_points(f_bills.result(), min_date=min_date_10y, decimals=2)
                ok_sources.append("Treasury:MSPD_BillsShare")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Treasury:MSPD_BillsShare failed: {exc}")

            # 6. US Treasury Official Daily Yield Curves (Nominal & Real TIPS -> Breakeven)
            try:
                nom_curves = f_nom_curve.result()
                us10y_pts = clean_points(nom_curves.get("10 YR", []), min_date=min_date_10y, decimals=2)
                us2y_pts = clean_points(nom_curves.get("2 YR", []), min_date=min_date_10y, decimals=2)
                if us10y_pts and us2y_pts:
                    ok_sources.append("Treasury:YieldCurve_Nominal")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Treasury:YieldCurve_Nominal failed: {exc}")

            try:
                real_curves = f_real_curve.result()
                tips_10y_pts = clean_points(real_curves.get("10 YR", []), min_date=min_date_10y, decimals=2)
                if tips_10y_pts:
                    ok_sources.append("Treasury:YieldCurve_TIPS")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Treasury:YieldCurve_TIPS failed: {exc}")

            if us10y_pts and tips_10y_pts:
                t10_map = build_date_map(tips_10y_pts)
                breakeven_10y_pts = clean_points(
                    [(d, float(v) - t10_map[d]) for d, v in us10y_pts if d in t10_map],
                    min_date=min_date_10y,
                    decimals=2,
                )

            # 7. Chicago Fed Direct NFCI
            try:
                nfci_pts = clean_points(f_nfci.result(), min_date=min_date_10y, decimals=3)
                ok_sources.append("ChicagoFed:NFCI")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"ChicagoFed:NFCI failed: {exc}")

            # 8. Optional FRED (HY OAS, NFCI latest, USREC, Z.1 Household Equity)
            fred_raw: dict[str, list[tuple[str, float]]] = {}
            for fut, sid in fred_futs.items():
                try:
                    fred_raw[sid] = fut.result()
                    ok_sources.append(f"FRED:{sid}")
                except Exception as exc:  # noqa: BLE001
                    # Downgrade to non-fatal note if we have an official fallback/carry-forward
                    warnings.append(f"FRED:{sid} unavailable ({exc}); using fallback/carry-forward.")

            if "BAMLH0A0HYM2" in fred_raw:
                hy_oas_pts = clean_points(fred_raw["BAMLH0A0HYM2"], min_date=min_date_10y, decimals=2)
            if "NFCI" in fred_raw:
                nfci_pts = merge_points(nfci_pts, clean_points(fred_raw["NFCI"], min_date=min_date_10y, decimals=3), min_date=min_date_10y, decimals=3)
            if "USREC" in fred_raw:
                recession_bands = compute_recession_bands(fred_raw["USREC"], min_date="1976-01-01")
            if "BOGZ1FL153064486Q" in fred_raw:
                household_eq_pts = clean_points(fred_raw["BOGZ1FL153064486Q"], min_date=min_date_35y, decimals=2)

            # 9. Yahoo Finance, Multpl, DefiLlama, Fear&Greed, CoinGecko, Polymarket
            for sym, (pts, y_err) in f_yahoo_bundle.result().items():
                if pts is not None:
                    yahoo_raw[sym] = pts
                    ok_sources.append(f"Yahoo:{sym}")
                else:
                    warnings.append(f"Yahoo:{sym} failed: {y_err}")

            if "HG=F" not in yahoo_raw:
                try:
                    cper_pts, _ = fetch_yahoo_series("CPER", "10y")
                    yahoo_raw["CPER"] = cper_pts
                    used_cper_fallback = True
                    ok_sources.append("Yahoo:CPER")
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Yahoo:CPER fallback failed: {exc}")

            try:
                multpl_raw = multpl_fut.result()
                ok_sources.append("Multpl:SP500_PE")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Multpl:SP500_PE unavailable: {exc}")

            try:
                sc_raw = sc_fut.result()
                ok_sources.append("DefiLlama:Stablecoins")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"DefiLlama:Stablecoins failed: {exc}")

            try:
                fng_raw, fng_label = fng_fut.result()
                ok_sources.append("Alternative.me:FearGreed")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Alternative.me:FearGreed failed: {exc}")

            try:
                btc_dominance = cg_fut.result()
                ok_sources.append("CoinGecko:Global")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"CoinGecko:Global failed: {exc}")

            try:
                fomc_meetings = pm_fut.result()
                ok_sources.append("Polymarket:FOMC")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Polymarket:FOMC failed: {exc}")

    # ------------------------------------------------------------------
    # Carry-Forward & Smart Live Proxy Resilience (NEVER lose history!)
    # ------------------------------------------------------------------
    prev_macro = prev_histories.get("macro", {})
    prev_eq = prev_histories.get("equities", {})
    prev_gold = prev_histories.get("gold", {})
    prev_crypto = prev_histories.get("crypto", {})

    def carry_if_empty(name: str, cur: list[list[Any]], prev_map: dict[str, list[list[Any]]]) -> list[list[Any]]:
        if cur:
            return cur
        old = prev_map.get(name, [])
        if old:
            stale_sources.append(f"{name} (carried {old[-1][0]})")
            return old
        return []

    walcl_pts = carry_if_empty("walcl", walcl_pts, prev_macro)
    tga_pts = carry_if_empty("tga", tga_pts, prev_macro)
    rrp_pts = merge_points(prev_macro.get("rrp", []), rrp_pts, min_date=min_date_10y, decimals=3) if rrp_pts else carry_if_empty("rrp", rrp_pts, prev_macro)
    srf_pts = merge_points(prev_macro.get("srf_daily", []), srf_pts, min_date="2021-07-28", decimals=3) if srf_pts else carry_if_empty("srf_daily", srf_pts, prev_macro)
    us10y_pts = carry_if_empty("us10y", us10y_pts, prev_macro)
    us2y_pts = carry_if_empty("us2y", us2y_pts, prev_macro)
    dff_pts = carry_if_empty("dff", dff_pts, prev_macro)
    tips_10y_pts = carry_if_empty("tips_10y", tips_10y_pts, prev_gold)
    breakeven_10y_pts = carry_if_empty("breakeven_10y", breakeven_10y_pts, prev_gold)
    household_eq_pts = carry_if_empty("household_equity_share", household_eq_pts, prev_eq)
    if prev_macro.get("nfci"):
        nfci_pts = merge_points(prev_macro["nfci"], nfci_pts, min_date=min_date_10y, decimals=3)

    # Preserve 50-year T10Y2Y (1976+) and overlay live Treasury 10Y-2Y!
    live_t10y2y: list[list[Any]] = []
    if us10y_pts and us2y_pts:
        u2_map = build_date_map(us2y_pts)
        live_t10y2y = clean_points([(d, float(v) - u2_map[d]) for d, v in us10y_pts if d in u2_map], decimals=2)
    t10y2y_pts = merge_points(prev_macro.get("t10y2y", []), live_t10y2y, min_date="1976-06-01", decimals=2)

    yahoo_clean: dict[str, list[list[Any]]] = {
        sym: clean_points(pts, min_date=min_date_10y, decimals=2)
        for sym, pts in yahoo_raw.items()
    }

    # HY OAS: carry forward + live extrapolate from Yahoo HYG/IEF when FRED 403s
    hyg_pts = yahoo_clean.get("HYG", [])
    lqd_pts = yahoo_clean.get("LQD", [])
    ief_pts = yahoo_clean.get("IEF", [])
    hyg_lqd_pts = compute_ratio_series(hyg_pts, lqd_pts, multiplier=1.0, decimals=4)

    if not hy_oas_pts and prev_macro.get("hy_oas"):
        hy_oas_pts, extended = extrapolate_hy_oas_with_etf(prev_macro["hy_oas"], hyg_pts, ief_pts)
        if extended:
            hy_oas_source = "FRED BAMLH0A0HYM2 + HYG/IEF Live Proxy"
            ok_sources.append("Proxy:HY_OAS_via_HYG_IEF")
        else:
            stale_sources.append(f"hy_oas (carried {prev_macro['hy_oas'][-1][0]})")

    # Derived macro series
    net_liq_pts = compute_net_liquidity_series(walcl_pts, tga_pts, rrp_pts, min_date=min_date_10y)
    dgs2_minus_dff_pts: list[list[Any]] = []
    if us2y_pts and dff_pts:
        dff_ff = forward_fill_on_dates([p[0] for p in us2y_pts], dff_pts, max_lag_days=5)
        dgs2_minus_dff_pts = clean_points(
            [(p[0], float(p[1]) - dff_ff[p[0]]) for p in us2y_pts if p[0] in dff_ff],
            decimals=2,
        )

    # Equities derived
    spy_pts = carry_if_empty("spy", yahoo_clean.get("SPY", []), prev_eq)
    qqq_pts = carry_if_empty("qqq", yahoo_clean.get("QQQ", []), prev_eq)
    soxx_pts = carry_if_empty("soxx", yahoo_clean.get("SOXX", []), prev_eq)
    nvda_pts = carry_if_empty("nvda", yahoo_clean.get("NVDA", []), prev_eq)
    smh_pts = carry_if_empty("smh", yahoo_clean.get("SMH", []), prev_eq)
    rsp_pts = carry_if_empty("rsp", yahoo_clean.get("RSP", []), prev_eq)

    sp500_pe_pts, erp_pts = compute_sp500_pe_and_erp(
        multpl_raw, prev_eq.get("sp500_pe", []), spy_pts, us10y_pts, min_date=min_date_10y, warnings=warnings
    )
    rsp_spy_pts = compute_ratio_series(rsp_pts, spy_pts, multiplier=1.0, decimals=4)
    soxx_spy_pts = compute_ratio_series(soxx_pts, spy_pts, multiplier=1.0, decimals=4)
    nvda_qqq_pts = compute_ratio_series(nvda_pts, qqq_pts, multiplier=1.0, decimals=4)
    m7_share_pts = compute_m7_share_series(yahoo_clean, spy_pts, M7_SHARES_B)

    # Gold derived
    gld_pts = carry_if_empty("gld", yahoo_clean.get("GLD", []), prev_gold)
    tlt_pts = carry_if_empty("tlt", yahoo_clean.get("TLT", []), prev_gold)
    gld_tlt_pts = compute_ratio_series(gld_pts, tlt_pts, multiplier=1.0, decimals=4)
    if "HG=F" in yahoo_clean and "GC=F" in yahoo_clean:
        copper_gold_pts = compute_ratio_series(yahoo_clean["HG=F"], yahoo_clean["GC=F"], multiplier=1000.0, decimals=3)
    elif used_cper_fallback and "CPER" in yahoo_clean and "GC=F" in yahoo_clean:
        copper_gold_pts = compute_ratio_series(yahoo_clean["CPER"], yahoo_clean["GC=F"], multiplier=165.0, decimals=3)
    else:
        copper_gold_pts = carry_if_empty("copper_gold_ratio", [], prev_gold)

    # Crypto derived
    btc_pts = carry_if_empty("btc", yahoo_clean.get("BTC-USD", []), prev_crypto)
    mstr_pts = carry_if_empty("mstr", yahoo_clean.get("MSTR", []), prev_crypto)
    mstz_pts = carry_if_empty("mstz", yahoo_clean.get("MSTZ", []), prev_crypto)
    ibit_pts = carry_if_empty("ibit", yahoo_clean.get("IBIT", []), prev_crypto)
    sc_mcap_pts = carry_if_empty("stablecoin_mcap", clean_points(sc_raw, min_date=min_date_10y, decimals=2), prev_crypto)

    sc_30d_growth_raw: list[tuple[str, float]] = []
    for d_str, val in sc_mcap_pts:
        prev = find_value_on_or_before(sc_mcap_pts, parse_date(str(d_str)) - dt.timedelta(days=30), max_lag_days=5)
        if prev is not None and prev[1] > 0:
            sc_30d_growth_raw.append((str(d_str), ((float(val) - prev[1]) / prev[1]) * 100.0))
    sc_30d_growth_pts = clean_points(sc_30d_growth_raw, min_date=min_date_10y, decimals=2)

    stablecoin_30d_change_usd_b: float | None = None
    if sc_mcap_pts:
        sc_latest_d = parse_date(str(sc_mcap_pts[-1][0]))
        sc_prev = find_value_on_or_before(sc_mcap_pts, sc_latest_d - dt.timedelta(days=30), max_lag_days=5)
        if sc_prev is not None:
            stablecoin_30d_change_usd_b = round(float(sc_mcap_pts[-1][1]) - sc_prev[1], 2)

    mstr_mnav_basic_pts, mstr_mnav_diluted_pts = compute_mstr_mnav_series(mstr_pts, btc_pts, mstr_baseline)
    mstr_btc_ratio_pts = compute_ratio_series(mstr_pts, btc_pts, multiplier=1000.0, decimals=3)
    mstr_rv20_pts = compute_rv20_series(mstr_pts)
    fng_pts = carry_if_empty("fear_greed", clean_points(fng_raw, min_date=min_date_10y, decimals=0), prev_crypto)

    # Assemble history dicts
    macro_history: dict[str, dict[str, Any]] = {
        "net_liquidity": {"label": "美联储净流动性", "unit": "$B", "frequency": "daily", "source": "Fed H.4.1 + Treasury TGA + NY Fed RRP", "points": net_liq_pts},
        "walcl": {"label": "美联储总资产 (WALCL)", "unit": "$B", "frequency": "weekly", "source": "Fed Board H.4.1", "points": walcl_pts},
        "bank_reserves": {"label": "商业银行准备金 (WRESBAL)", "unit": "$B", "frequency": "weekly", "source": "Fed Board H.4.1", "points": bank_reserves_pts},
        "reserve_buffer": {"label": "银行准备金缓冲 (Reserves/Assets)", "unit": "%", "frequency": "weekly", "source": "Fed Board H.4.1 / H.8", "points": reserve_buffer_pts},
        "bank_cash_buffer": {"label": "商业银行现金缓冲 (Cash/Assets)", "unit": "%", "frequency": "weekly", "source": "Fed Board H.8", "points": bank_cash_buffer_pts},
        "bank_cash_tiering": {"label": "大小银行现金分层 (大行−小行)", "unit": "pp", "frequency": "weekly", "source": "Fed Board H.8", "points": bank_cash_tiering_pts},
        "tga": {"label": "财政部一般账户 (Daily TGA)", "unit": "$B", "frequency": "daily", "source": "US Treasury Fiscal Data DTS", "points": tga_pts},
        "rrp": {"label": "隔夜逆回购 (ON RRP)", "unit": "$B", "frequency": "daily", "source": "NY Fed Markets API", "points": rrp_pts},
        "srf_daily": {"label": "纽约联储常备回购 (SRF)", "unit": "$B", "frequency": "daily", "source": "NY Fed Markets API", "points": srf_pts},
        "sofr_iorb_spread": {"label": "SOFR − IORB 隔夜融资利差", "unit": "bps", "frequency": "daily", "source": "NY Fed SOFR & EFFR Corridor", "points": sofr_iorb_pts},
        "sofr_tail_spread": {"label": "SOFR 99th−1st 尾部分散度", "unit": "bps", "frequency": "daily", "source": "NY Fed Markets API", "points": sofr_tail_pts},
        "cp_tbill_spread": {"label": "90D 商业票据 − 3M 美债利差", "unit": "bps", "frequency": "weekly", "source": "Fed Board H.15", "points": cp_tbill_pts},
        "bills_share": {"label": "美国国库券短债占比 (Bills Share)", "unit": "%", "frequency": "monthly", "source": "US Treasury MSPD", "points": bills_share_pts},
        "fed_swap_lines": {"label": "美联储央行流动性互换额度", "unit": "$B", "frequency": "weekly", "source": "Fed Board H.4.1", "points": fed_swap_pts},
        "foreign_repo_pool": {"label": "海外央行回购池 (Foreign Repo)", "unit": "$B", "frequency": "weekly", "source": "Fed Board H.4.1", "points": foreign_repo_pts},
        "hy_oas": {"label": "高收益债信用利差 (HY OAS)", "unit": "%", "frequency": "daily", "source": hy_oas_source, "points": hy_oas_pts},
        "hyg_lqd_ratio": {"label": "垃圾债 / 投资级强弱 (HYG/LQD)", "unit": "ratio", "frequency": "daily", "source": "Yahoo HYG / LQD", "points": hyg_lqd_pts},
        "dxy": {"label": "美元指数 (DXY)", "unit": "pts", "frequency": "daily", "source": "Yahoo DX-Y.NYB", "points": carry_if_empty("dxy", yahoo_clean.get("DX-Y.NYB", []), prev_macro)},
        "vix": {"label": "恐慌指数 (VIX)", "unit": "pts", "frequency": "daily", "source": "Yahoo ^VIX", "points": carry_if_empty("vix", yahoo_clean.get("^VIX", []), prev_macro)},
        "us10y": {"label": "10 年期美债收益率", "unit": "%", "frequency": "daily", "source": "US Treasury Daily Curve", "points": us10y_pts},
        "us2y": {"label": "2 年期美债收益率", "unit": "%", "frequency": "daily", "source": "US Treasury Daily Curve", "points": us2y_pts},
        "dff": {"label": "有效联邦基金利率 (EFFR)", "unit": "%", "frequency": "daily", "source": "NY Fed Markets API", "points": dff_pts},
        "dgs2_minus_dff": {"label": "2Y 美债 − EFFR 政策利差", "unit": "%", "frequency": "daily", "source": "Treasury 2Y − NY Fed EFFR", "points": dgs2_minus_dff_pts},
        "t10y2y": {"label": "10Y − 2Y 期限利差", "unit": "%", "frequency": "daily", "source": "US Treasury Curve (1976+)", "points": t10y2y_pts},
        "nfci": {"label": "芝加哥联储金融条件指数 (NFCI)", "unit": "idx", "frequency": "weekly", "source": "Chicago Fed + FRED", "points": nfci_pts},
    }

    equities_history: dict[str, dict[str, Any]] = {
        "spy": {"label": "标普 500 ETF (SPY)", "unit": "USD", "frequency": "daily", "source": "Yahoo SPY", "points": spy_pts},
        "qqq": {"label": "纳斯达克 100 ETF (QQQ)", "unit": "USD", "frequency": "daily", "source": "Yahoo QQQ", "points": qqq_pts},
        "soxx": {"label": "费城半导体 ETF (SOXX)", "unit": "USD", "frequency": "daily", "source": "Yahoo SOXX", "points": soxx_pts},
        "nvda": {"label": "英伟达 (NVDA)", "unit": "USD", "frequency": "daily", "source": "Yahoo NVDA", "points": nvda_pts},
        "smh": {"label": "半导体龙头 ETF (SMH)", "unit": "USD", "frequency": "daily", "source": "Yahoo SMH", "points": smh_pts},
        "rsp": {"label": "标普 500 等权 ETF (RSP)", "unit": "USD", "frequency": "daily", "source": "Yahoo RSP", "points": rsp_pts},
        "erp": {"label": "美股股债风险溢价 (ERP)", "unit": "%", "frequency": "daily", "source": "Multpl + SPY + Treasury 10Y", "points": erp_pts},
        "sp500_pe": {"label": "标普 500 市盈率 (TTM P/E)", "unit": "x", "frequency": "daily", "source": "Multpl + SPY", "points": sp500_pe_pts},
        "household_equity_share": {"label": "美国居民股票资产配置占比", "unit": "%", "frequency": "quarterly", "source": "FRED Z.1", "points": household_eq_pts},
        "rsp_spy_ratio": {"label": "市场广度 (RSP / SPY)", "unit": "ratio", "frequency": "daily", "source": "Yahoo RSP / SPY", "points": rsp_spy_pts},
        "m7_sp500_share": {"label": "Mag 7 占标普 500 市值比例", "unit": "%", "frequency": "daily", "source": "Yahoo M7 / SPY Baseline", "points": m7_share_pts},
        "soxx_spy_ratio": {"label": "半导体相对强弱 (SOXX / SPY)", "unit": "ratio", "frequency": "daily", "source": "Yahoo SOXX / SPY", "points": soxx_spy_pts},
        "nvda_qqq_ratio": {"label": "AI 龙头相对强弱 (NVDA / QQQ)", "unit": "ratio", "frequency": "daily", "source": "Yahoo NVDA / QQQ", "points": nvda_qqq_pts},
    }

    gold_history: dict[str, dict[str, Any]] = {
        "gld": {"label": "黄金 ETF (GLD)", "unit": "USD", "frequency": "daily", "source": "Yahoo GLD", "points": gld_pts},
        "tlt": {"label": "20Y+ 长债 ETF (TLT)", "unit": "USD", "frequency": "daily", "source": "Yahoo TLT", "points": tlt_pts},
        "tips_10y": {"label": "10 年期实际利率 (TIPS)", "unit": "%", "frequency": "daily", "source": "US Treasury Real Curve", "points": tips_10y_pts},
        "breakeven_10y": {"label": "10 年期通胀预期 (Breakeven)", "unit": "%", "frequency": "daily", "source": "Treasury Nominal − Real TIPS", "points": breakeven_10y_pts},
        "gld_tlt_ratio": {"label": "黄金 vs 长债 (GLD / TLT)", "unit": "ratio", "frequency": "daily", "source": "Yahoo GLD / TLT", "points": gld_tlt_pts},
        "copper_gold_ratio": {"label": "铜金比 (Copper / Gold × 1000)", "unit": "ratio", "frequency": "daily", "source": "Yahoo HG=F / GC=F", "points": copper_gold_pts},
    }

    crypto_history: dict[str, dict[str, Any]] = {
        "btc": {"label": "比特币 (BTC-USD)", "unit": "USD", "frequency": "daily", "source": "Yahoo BTC-USD", "points": btc_pts},
        "mstr": {"label": "Strategy (MSTR)", "unit": "USD", "frequency": "daily", "source": "Yahoo MSTR", "points": mstr_pts},
        "mstz": {"label": "2x 做空 MSTR ETF (MSTZ)", "unit": "USD", "frequency": "daily", "source": "Yahoo MSTZ", "points": mstz_pts},
        "ibit": {"label": "贝莱德现货 BTC ETF (IBIT)", "unit": "USD", "frequency": "daily", "source": "Yahoo IBIT", "points": ibit_pts},
        "stablecoin_mcap": {"label": "全球稳定币总市值", "unit": "$B", "frequency": "daily", "source": "DefiLlama", "points": sc_mcap_pts},
        "stablecoin_30d_growth": {"label": "稳定币 30 日净增速", "unit": "%", "frequency": "daily", "source": "DefiLlama", "points": sc_30d_growth_pts},
        "mstr_mnav_basic": {"label": "MSTR 隐含净资产溢价 (Basic mNAV)", "unit": "x", "frequency": "daily", "source": "Yahoo + Strategy Baseline", "points": mstr_mnav_basic_pts},
        "mstr_mnav_diluted": {"label": "MSTR 完全稀释溢价 (Diluted mNAV)", "unit": "x", "frequency": "daily", "source": "Yahoo + Strategy Baseline", "points": mstr_mnav_diluted_pts},
        "mstr_btc_ratio": {"label": "MSTR / BTC 相对强弱 (×1000)", "unit": "ratio", "frequency": "daily", "source": "Yahoo MSTR / BTC-USD", "points": mstr_btc_ratio_pts},
        "mstr_rv20": {"label": "MSTR 20 日年化实现波动率", "unit": "%", "frequency": "daily", "source": "Yahoo MSTR (20D RV)", "points": mstr_rv20_pts},
        "fear_greed": {"label": "加密恐慌与贪婪指数", "unit": "pts", "frequency": "daily", "source": "Alternative.me", "points": fng_pts},
    }

    macro_pts_map = {k: v["points"] for k, v in macro_history.items()}
    equities_pts_map = {k: v["points"] for k, v in equities_history.items()}
    gold_pts_map = {k: v["points"] for k, v in gold_history.items()}
    crypto_pts_map = {k: v["points"] for k, v in crypto_history.items()}

    # Compute 5-year historical Thermometer v2.0 curves + Cross-Asset Backtest!
    hist_scores = compute_historical_thermometer_series(
        macro_pts_map, gold_pts_map, crypto_pts_map, equities_pts_map, config
    )
    macro_history["liq_score_total"] = {
        "label": "宏微观流动性温度计总分 (0-100)",
        "unit": "pts",
        "frequency": "daily",
        "source": "Dual-Layer Model v2.0",
        "points": hist_scores["liq_score_total"],
    }
    macro_history["liq_pillar_quantity"] = {
        "label": "支柱A · 央行总量与准备金缓冲",
        "unit": "pts",
        "frequency": "daily",
        "source": "Dual-Layer Model v2.0",
        "points": hist_scores["liq_pillar_quantity"],
    }
    macro_history["liq_pillar_plumbing"] = {
        "label": "支柱B · 微观融资管道与银行现金",
        "unit": "pts",
        "frequency": "daily",
        "source": "Dual-Layer Model v2.0",
        "points": hist_scores["liq_pillar_plumbing"],
    }
    macro_history["liq_pillar_rates"] = {
        "label": "支柱C · 实际利率与美元压力",
        "unit": "pts",
        "frequency": "daily",
        "source": "Dual-Layer Model v2.0",
        "points": hist_scores["liq_pillar_rates"],
    }
    macro_history["liq_pillar_credit"] = {
        "label": "支柱D · 信用利差与风险偏好",
        "unit": "pts",
        "frequency": "daily",
        "source": "Dual-Layer Model v2.0",
        "points": hist_scores["liq_pillar_credit"],
    }

    equities_trend = compute_equities_trend(equities_pts_map)
    mstz_panel = compute_mstz_panel(crypto_pts_map, mstr_baseline, config)
    crypto_extra = {
        "btc_dominance": btc_dominance,
        "fear_greed_value": int(round(fng_pts[-1][1])) if fng_pts else None,
        "fear_greed_label": fng_label or "N/A",
        "stablecoin_30d_change_usd_b": stablecoin_30d_change_usd_b,
    }
    matrix = compute_matrix(equities_pts_map, gold_pts_map, crypto_pts_map, equities_trend, mstz_panel, crypto_extra)

    dgs2_latest = float(us2y_pts[-1][1]) if us2y_pts else None
    dff_latest = float(dff_pts[-1][1]) if dff_pts else None
    spread_2y_dff = round(dgs2_latest - dff_latest, 2) if (dgs2_latest is not None and dff_latest is not None) else None

    fomc = {
        "source": "Polymarket Gamma API + Treasury 2Y / NY Fed EFFR",
        "updated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dgs2": round(dgs2_latest, 2) if dgs2_latest is not None else None,
        "dff": round(dff_latest, 2) if dff_latest is not None else None,
        "spread_2y_dff": spread_2y_dff,
        "spread_interpretation": interpret_2y_dff_spread(spread_2y_dff),
        "meetings": fomc_meetings,
    }

    srf_summary = compute_srf_summary(
        srf_pts, rrp_pts, sofr_iorb_pts, reserve_buffer_pts, bank_cash_buffer_pts, config
    )
    macro_extra = {
        "recessions": recession_bands,
        "srf_summary": srf_summary,
    }

    thermometer = compute_thermometer(
        macro_pts_map,
        gold_pts_map,
        crypto_pts_map,
        config,
        fomc=fomc,
        srf_summary=srf_summary,
        matrix=matrix,
        score_history=hist_scores["liq_score_total"],
    )

    pillar_score_map = {
        c["id"]: (c["score"] if c.get("available", True) else None)
        for c in thermometer["components"]
    }
    liquidity_lens = compute_liquidity_lens(macro_pts_map, gold_pts_map, fomc, srf_summary, pillar_score_map)
    cross_asset_backtest = compute_cross_asset_backtest(
        hist_scores["liq_score_total"], equities_pts_map, gold_pts_map, crypto_pts_map, config
    )

    # Metric snapshots
    metrics: dict[str, Any] = {}
    metric_specs: list[tuple[str, str, str, str, dict[str, Any], str, str, int | None]] = [
        ("net_liquidity", "macro", "美联储净流动性", "WALCL − Daily TGA − ON RRP ($B)", macro_history["net_liquidity"], "需同时观察 4W/13W 流量斜率与底层准备金安全垫厚度。", "10Y", 10),
        ("walcl", "macro", "美联储总资产 (WALCL)", "Fed 资产负债表总规模", macro_history["walcl"], "衡量结构性扩表/缩表总方向。", "10Y", 10),
        ("bank_reserves", "macro", "银行准备金 (WRESBAL)", "存款机构在美联储准备金余额", macro_history["bank_reserves"], "跌破 $3.0T 区间往往意味着银行体系进入稀缺准备金敏感带。", "10Y", 10),
        ("reserve_buffer", "macro", "银行准备金缓冲", "准备金 / 商业银行总资产 (%)", macro_history["reserve_buffer"], "微观流动性核心安全垫：<12% 触发稀缺警示，抗抽水能力显著下降。", "5Y", 5),
        ("bank_cash_buffer", "macro", "商业银行现金缓冲", "银行现金资产 / 总资产 (%)", macro_history["bank_cash_buffer"], "处于 5 年极低分位意味着银行中介扩张与承接美债能力受限。", "5Y", 5),
        ("bank_cash_tiering", "macro", "大小银行现金分层", "大型银行 − 中小银行现金占比 (pp)", macro_history["bank_cash_tiering"], "反映银行体系内部流动性分布是否出现挤兑或分化。", "5Y", 5),
        ("tga", "macro", "财政部一般账户 (Daily TGA)", "美国财政部日频现金余额", macro_history["tga"], "TGA 高位攀升等同抽水流动性；日频 DTS 较周频领先 3–5 天。", "10Y", 10),
        ("rrp", "macro", "隔夜逆回购 (ON RRP)", "货币基金停泊美联储缓冲垫", macro_history["rrp"], "低于 $50B 代表缓冲垫彻底耗尽，此后 TGA/发债抽水将直接冲击银行准备金。", "5Y", 5),
        ("srf_daily", "macro", "纽约联储常备回购 (SRF)", "Standing Repo Facility 每日操作", macro_history["srf_daily"], "连续监测 20D 峰值与 90D 非零活跃占比，捕捉短端美元管道持续摩擦。", "All", None),
        ("sofr_iorb_spread", "macro", "SOFR − IORB 利差", "隔夜担保融资利率 − 准备金利率 (bps)", macro_history["sofr_iorb_spread"], "高于 0 bp 代表货币市场回购利率穿透联储下限，短端美元真实吃紧。", "5Y", 5),
        ("sofr_tail_spread", "macro", "SOFR 99th−1st 尾部分散", "回购市场成交利率离散度 (bps)", macro_history["sofr_tail_spread"], "尾部分散度骤升往往领先广义市场暴露局部资金挤兑。", "5Y", 5),
        ("cp_tbill_spread", "macro", "CP − T-Bill 利差", "90D AA 金融商票 − 3M 美债 (bps)", macro_history["cp_tbill_spread"], "监测企业与金融机构短期无担保美元融资压力。", "5Y", 5),
        ("bills_share", "macro", "国库券短债占比", "T-Bills 占可流通美债总额 (%)", macro_history["bills_share"], "长期高于 20%–22% 意味着财政部高度依赖短债滚续，再融资敏感度抬升。", "10Y", 10),
        ("fed_swap_lines", "macro", "美联储央行互换额度", "离岸美元紧急流动性互换", macro_history["fed_swap_lines"], "平时趋近 $0B，骤升代表离岸美元荒爆发。", "5Y", 5),
        ("foreign_repo_pool", "macro", "海外央行回购池", "Foreign Official Repo Pool", macro_history["foreign_repo_pool"], "追踪海外官方机构在美联储停泊的短期美元现金。", "5Y", 5),
        ("hy_oas", "macro", "高收益债信用利差", "ICE BofA US High Yield OAS", macro_history["hy_oas"], "结合 5 年分位与 Z-score 识别周期内信用恶化，杜绝静态旧阈值钝化。", "5Y", 5),
        ("hyg_lqd_ratio", "macro", "垃圾债 / 投资级 (HYG/LQD)", "高收益相对投资级信用偏好", macro_history["hyg_lqd_ratio"], "持续下行代表资金从高风险信用债撤离至高等级债。", "5Y", 5),
        ("dxy", "macro", "美元指数 (DXY)", "美元兑一篮子货币强弱", macro_history["dxy"], "持续运行于 104+ 高位压制全球美元信用、黄金与加密资产估值。", "10Y", 10),
        ("vix", "macro", "VIX 波动率指数", "标普 500 隐含波动率", macro_history["vix"], "衡量股权市场避险与杠杆去化压力。", "10Y", 10),
        ("us10y", "macro", "10 年期美债收益率", "全球无风险资产定价锚", macro_history["us10y"], "长端利率逼近 5% 严重压制长久期科技股估值与 ERP。", "10Y", 10),
        ("us2y", "macro", "2 年期美债收益率", "政策利率路径预期锚", macro_history["us2y"], "领先美联储实际利率决议 1–2 个季度。", "10Y", 10),
        ("dff", "macro", "有效联邦基金利率 (EFFR)", "隔夜政策基准利率", macro_history["dff"], "与 2Y 美债对比衡量市场定价加息或降息斜率。", "10Y", 10),
        ("dgs2_minus_dff", "macro", "2Y 美债 − EFFR 利差", "利率市场抢跑利差", macro_history["dgs2_minus_dff"], "正值走阔代表市场押注继续加息；深负值代表抢跑降息。", "10Y", 10),
        ("t10y2y", "macro", "10Y − 2Y 期限利差", "收益率曲线斜率（含 1976 衰退阴影）", macro_history["t10y2y"], "由负转正陡峭化常伴随政策转向或衰退交易启动。", "50Y", 50),
        ("nfci", "macro", "金融条件指数 (NFCI)", "芝加哥联储全美金融条件", macro_history["nfci"], "低于 0 代表整体金融条件宽松，但滞后于短端管道与实际利率变化。", "10Y", 10),
        ("spy", "equities", "标普 500 (SPY)", "美股核心大盘趋势标杆", equities_history["spy"], "结合 MA20/MA50/MA200 判断大盘多空排列。", "10Y", 10),
        ("qqq", "equities", "纳指 100 (QQQ)", "大型科技成长指数", equities_history["qqq"], "对实际利率与美联储净流动性高度敏感。", "10Y", 10),
        ("soxx", "equities", "半导体 (SOXX)", "AI 与硬科技产业先锋", equities_history["soxx"], "产业周期领涨/领跌先行指标。", "10Y", 10),
        ("nvda", "equities", "英伟达 (NVDA)", "AI 算力周期核心龙头", equities_history["nvda"], "观察 AI 资本开支周期是否维持右侧强势。", "10Y", 10),
        ("smh", "equities", "半导体龙头 (SMH)", "高权重半导体龙头 ETF", equities_history["smh"], "与 SOXX 相互印证半导体行业动量。", "10Y", 10),
        ("rsp", "equities", "标普等权 (RSP)", "剔除巨头权重的市场广度代表", equities_history["rsp"], "评估行情广度与轮动结构。", "10Y", 10),
        ("erp", "equities", "股债风险溢价 (ERP)", "100 / P/E − US 10Y 收益率", equities_history["erp"], "转负提示美股相对无风险美债缺乏赔率保护。", "10Y", 10),
        ("sp500_pe", "equities", "标普 500 市盈率", "Multpl 月度基线 + SPY 日频外推", equities_history["sp500_pe"], "衡量美股绝对估值水位与历史分位。", "10Y", 10),
        ("household_equity_share", "equities", "美国居民股票配置占比", "FRED Z.1 季度金融资产结构", equities_history["household_equity_share"], "90%+ 分位意味着居民部门买盘极度拥挤。", "30Y+", 35),
        ("rsp_spy_ratio", "equities", "市场广度 (RSP / SPY)", "等权相对市值加权强弱", equities_history["rsp_spy_ratio"], "衡量资金抱团巨头还是扩散广度。", "10Y", 10),
        ("m7_sp500_share", "equities", "Mag 7 占比", "七大科技巨头占 S&P 500 市值%", equities_history["m7_sp500_share"], "追踪巨头抱团极值。", "10Y", 10),
        ("soxx_spy_ratio", "equities", "SOXX / SPY 强弱比", "半导体相对标普超额收益", equities_history["soxx_spy_ratio"], "站上 50 日均线为右侧景气信号。", "10Y", 10),
        ("nvda_qqq_ratio", "equities", "NVDA / QQQ 强弱比", "AI 核心龙头相对纳指强弱", equities_history["nvda_qqq_ratio"], "观察 AI 主线相对纳指超额走势。", "10Y", 10),
        ("gld", "gold", "黄金 ETF (GLD)", "现货黄金价格趋势", gold_history["gld"], "结合实际利率与美元走势判断顺逆风。", "10Y", 10),
        ("tlt", "gold", "20Y+ 长债 (TLT)", "超长期美债价格", gold_history["tlt"], "与黄金比价观察实物避险 vs 美债信用。", "10Y", 10),
        ("tips_10y", "gold", "10Y 实际利率 (TIPS)", "黄金与长久期资产核心定价锚", gold_history["tips_10y"], "接近 3% 历史高位对无息黄金与高估值科技股构成硬压制。", "10Y", 10),
        ("breakeven_10y", "gold", "10Y 通胀预期", "名义美债 − TIPS 隐含通胀", gold_history["breakeven_10y"], "区分名义利率上行源自实际利率紧缩还是再通胀预期。", "10Y", 10),
        ("gld_tlt_ratio", "gold", "黄金 / 长债比 (GLD/TLT)", "实物黄金相对美债信用强弱", gold_history["gld_tlt_ratio"], "衡量主权债务/实物避险溢价。", "10Y", 10),
        ("copper_gold_ratio", "gold", "铜金比 (Copper/Gold)", "全球经济周期温度计 (×1000)", gold_history["copper_gold_ratio"], "下行反映需求放缓，上行代表再通胀扩张。", "10Y", 10),
        ("btc", "crypto", "比特币 (BTC-USD)", "加密流动性总舵主", crypto_history["btc"], "对全球美元流动性与链上稳定币斜率最敏感。", "10Y", 10),
        ("mstr", "crypto", "Strategy (MSTR)", "高杠杆 BTC 资产代理标的", crypto_history["mstr"], "净资产溢价与可转债结构放大双向波动。", "10Y", 10),
        ("mstz", "crypto", "2x 做空 MSTR (MSTZ)", "每日 -2x 杠杆反向 ETF", crypto_history["mstz"], "仅适合 MSTR/BTC 破位下行期顺势交易。", "All", None),
        ("ibit", "crypto", "现货 BTC ETF (IBIT)", "传统机构资金配置通道", crypto_history["ibit"], "作为现货与 MSTR 相对溢价的参照锚。", "All", None),
        ("stablecoin_mcap", "crypto", "稳定币总市值", "链上美元存量规模", crypto_history["stablecoin_mcap"], "加密市场最直接的链上流动性蓄水池。", "10Y", 10),
        ("stablecoin_30d_growth", "crypto", "稳定币 30 日增速", "30D 链上净印钞斜率", crypto_history["stablecoin_30d_growth"], "增速转负代表场内美元失血。", "10Y", 10),
        ("mstr_mnav_basic", "crypto", "MSTR 基础 mNAV", "基础市值 / 持仓 BTC 净值", crypto_history["mstr_mnav_basic"], "做空赔率锚：>2.2x 回归空间大，<1.3x 赔率变差。", "All", None),
        ("mstr_mnav_diluted", "crypto", "MSTR 稀释 mNAV", "完全稀释企业价值 / BTC 净值", crypto_history["mstr_mnav_diluted"], "计入可转债与优先股后的真实溢价倍数。", "All", None),
        ("mstr_btc_ratio", "crypto", "MSTR / BTC 强弱比", "MSTR 溢价扩张/收敛拐点 (×1000)", crypto_history["mstr_btc_ratio"], "跌破 MA10/MA20 为溢价收敛右侧触发器。", "10Y", 10),
        ("mstr_rv20", "crypto", "MSTR 20D 实现波动率", "年化 20 日波动率 (%)", crypto_history["mstr_rv20"], "高波横盘期 2x 反向 ETF 再平衡损耗极大。", "10Y", 10),
        ("fear_greed", "crypto", "加密恐慌贪婪指数", "Alternative.me 市场情绪", crypto_history["fear_greed"], ">80 警惕过热，<25 警惕空头回补暴力反弹。", "1Y", 1),
    ]

    for key, mod, title, subtitle, ser_obj, note, pct_win, lb_yrs in metric_specs:
        metrics[key] = build_metric_entry(key, mod, title, subtitle, ser_obj, note, pct_win, lb_yrs)

    dashboard = {
        "schema_version": "2.0.0",
        "generated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_status": {
            "ok_sources": ok_sources,
            "warnings": warnings,
            "stale_sources": stale_sources,
            "is_demo": offline_seed,
        },
        "thermometer": thermometer,
        "liquidity_lens": liquidity_lens,
        "cross_asset_backtest": cross_asset_backtest,
        "matrix": matrix,
        "metrics": metrics,
        "fomc": fomc,
        "macro_extra": macro_extra,
        "equities_trend": equities_trend,
        "crypto_extra": crypto_extra,
        "mstz_panel": mstz_panel,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    history_dir = output_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)

    (output_dir / "dashboard.json").write_text(
        json.dumps(dashboard, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    for mod_name, mod_data in (
        ("macro", macro_history),
        ("equities", equities_history),
        ("gold", gold_history),
        ("crypto", crypto_history),
    ):
        (history_dir / f"{mod_name}.json").write_text(
            json.dumps(mod_data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Macro + Micro USD Liquidity Dashboard ETL v2.0")
    script_dir = Path(__file__).resolve().parent
    default_out = script_dir.parent / "public" / "data"
    parser.add_argument("--output-dir", type=Path, default=default_out)
    parser.add_argument("--config", type=Path, default=script_dir / "scoring_config.json")
    parser.add_argument("--mstr-baseline", type=Path, default=script_dir / "mstr_baseline.json")
    parser.add_argument("--carry-from", type=Path, default=None, help="Optional snapshot dir to carry forward stale series from")
    parser.add_argument("--offline-seed", action="store_true", help="Generate deterministic offline demo datasets")
    args = parser.parse_args()

    run_pipeline(
        output_dir=args.output_dir,
        config_path=args.config,
        baseline_path=args.mstr_baseline,
        offline_seed=args.offline_seed,
        carry_from=args.carry_from,
    )
    print(f"Dashboard JSON v2.0 written to {args.output_dir}")


if __name__ == "__main__":
    main()
