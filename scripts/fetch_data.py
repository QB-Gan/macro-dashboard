#!/usr/bin/env python3
"""
Macro Liquidity & Industry Cycle Trend-Following Dashboard ETL Pipeline.

Pure Python 3 standard library implementation (no pandas, yfinance, or requests).
Fetches free public macro, equity, gold, crypto, and Polymarket FOMC data,
computes derived indicators and transparent trend/liquidity scores, and writes:
  - <output-dir>/dashboard.json
  - <output-dir>/history/macro.json
  - <output-dir>/history/equities.json
  - <output-dir>/history/gold.json
  - <output-dir>/history/crypto.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import io
import json
import math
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

# Split-adjusted share count baseline (in billions) + effective S&P 500 SPY divisor (in billions)
# Calibrated so M7 combined share of S&P 500 tracks ~32-35% in 2025-2026.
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

# Rate-change vs percentage-change classification for metrics cards
DIFF_CHANGE_SERIES = {
    "srf_daily",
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
}

WEEKLY_SERIES = {"walcl", "tga", "nfci"}
QUARTERLY_SERIES = {"household_equity_share"}


# ---------------------------------------------------------------------------
# Generic helpers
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


_CURL_BIN = shutil.which("curl")


def http_get(
    url: str,
    timeout: int = 20,
    retries: int = 1,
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
                    "-fsSL",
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
                err_msg = proc.stderr.decode("utf-8", errors="replace").strip() or f"curl exit {proc.returncode}"
                raise RuntimeError(err_msg)
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                time.sleep(1.0 + attempt * 0.5)
    assert last_exc is not None
    raise last_exc


def clean_points(
    raw_points: list[tuple[str, float]],
    min_date: str | None = None,
    decimals: int = 4,
) -> list[list[Any]]:
    """Deduplicate by date (keeping latest), filter non-finite, sort ascending."""
    by_date: dict[str, float] = {}
    for date_str, val in raw_points:
        if not date_str or val is None or not math.isfinite(val):
            continue
        if min_date and date_str < min_date:
            continue
        by_date[date_str] = round(float(val), decimals)
    return [[d, by_date[d]] for d in sorted(by_date)]


def build_date_map(points: list[list[Any]]) -> dict[str, float]:
    return {str(p[0]): float(p[1]) for p in points}


def find_value_on_or_before(
    points: list[list[Any]], target_date: dt.date, max_lag_days: int = 3650
) -> tuple[str, float] | None:
    """Binary-like reverse scan on sorted points for latest point <= target_date."""
    if not points:
        return None
    target_str = target_date.isoformat()
    for date_str, val in reversed(points):
        if date_str <= target_str:
            lag = (target_date - parse_date(date_str)).days
            if lag <= max_lag_days:
                return str(date_str), float(val)
            return None
    return None


def forward_fill_on_dates(
    target_dates: list[str],
    source_points: list[list[Any]],
    max_lag_days: int = 14,
) -> dict[str, float]:
    """Align source_points onto target_dates by forward-filling within max_lag_days."""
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
) -> float | None:
    if not points:
        return None
    subset = points
    if lookback_years is not None:
        latest_d = parse_date(points[-1][0])
        cutoff = (latest_d - dt.timedelta(days=int(lookback_years * 365.25))).isoformat()
        filtered = [p for p in points if p[0] >= cutoff]
        if len(filtered) >= 10:
            subset = filtered
    vals = [float(p[1]) for p in subset]
    latest = vals[-1]
    if len(vals) == 1:
        return 50.0
    below_or_eq = sum(1 for v in vals if v <= latest)
    return round((below_or_eq / len(vals)) * 100.0, 1)


def compute_changes(
    series_key: str, points: list[list[Any]]
) -> tuple[float | None, float | None, float | None]:
    """Compute (change_1d, change_4w, change_13w) as % change or absolute diff."""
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
    if series_key not in WEEKLY_SERIES and series_key not in QUARTERLY_SERIES:
        prev_d = parse_date(points[-2][0])
        if (latest_date - prev_d).days <= 10:
            c1d = calc(float(points[-2][1]))

    c4w: float | None = None
    if series_key not in QUARTERLY_SERIES:
        p4w = find_value_on_or_before(
            points, latest_date - dt.timedelta(days=28), max_lag_days=21
        )
        if p4w is not None:
            c4w = calc(p4w[1])

    p13w = find_value_on_or_before(
        points, latest_date - dt.timedelta(days=91), max_lag_days=45 if series_key not in QUARTERLY_SERIES else 120
    )
    c13w = calc(p13w[1]) if p13w is not None else None

    return c1d, c4w, c13w


# ---------------------------------------------------------------------------
# Data source fetchers (live)
# ---------------------------------------------------------------------------

def fetch_fred_series(series_id: str) -> list[tuple[str, float]]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={urllib.parse.quote(series_id)}"
    raw = http_get(url, timeout=20, retries=1, user_agent=None).decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw))
    rows = list(reader)
    if len(rows) < 2:
        raise ValueError(f"FRED {series_id} returned empty CSV")
    out: list[tuple[str, float]] = []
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


def fetch_nyfed_srf(last_n: int = 500) -> list[tuple[str, float]]:
    """Fetch official New York Fed Standing Repo Facility (Repo) daily accepted total ($B)."""
    url = f"https://markets.newyorkfed.org/api/rp/repo/all/results/last/{last_n}.json"
    raw = http_get(url, timeout=20, retries=1, user_agent=None).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    ops = payload.get("repo", {}).get("operations") or []
    if not ops:
        raise ValueError("NY Fed Repo API returned empty operations")
    by_day: dict[str, float] = {}
    for op in ops:
        if str(op.get("operationType") or "").lower() != "repo":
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
        raise ValueError("NY Fed Repo API yielded zero valid daily rows")
    return sorted((d, round(v, 3)) for d, v in by_day.items())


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
    row_pattern = re.compile(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>", re.DOTALL | re.IGNORECASE)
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
        if "25" in s:
            return "降息 25bp"
        return "降息 25bp"
    if is_hike:
        if any(k in s for k in ("25", "50", "75")):
            return "加息 25bp+"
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

    # Merge duplicate normalized labels if e.g. 50 bps + 75+ bps both map to "降息 50bp+"
    order_priority = {"降息 50bp+": 0, "降息 25bp": 1, "维持不变": 2, "加息 25bp+": 3}
    merged: dict[str, dict[str, Any]] = {}
    for o in outcomes:
        lbl = o["label"]
        if lbl in merged:
            merged[lbl]["probability"] = round(merged[lbl]["probability"] + o["probability"], 1)
            merged[lbl]["raw_label"] = f"{merged[lbl]['raw_label']} / {o['raw_label']}"
        else:
            merged[lbl] = dict(o)

    sorted_outcomes = sorted(
        merged.values(),
        key=lambda x: (order_priority.get(x["label"], 99), -x["probability"]),
    )
    return sorted_outcomes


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
        if any(bad in text for bad in ("chair", "nominate", "fired", "resign", "how many", "emergency", "dissent", "decisions")):
            continue

        end_date_raw = str(ev.get("endDate") or ev.get("end_date_iso") or "")
        end_date = end_date_raw[:10] if len(end_date_raw) >= 10 else ""
        if end_date and end_date < today_str:
            continue

        outcomes = _extract_event_outcomes(ev)
        normalized_set = {o["label"] for o in outcomes}
        # Confirm this event actually carries standard single-meeting rate-decision buckets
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
# Offline synthetic demo data generator (--offline-seed)
# ---------------------------------------------------------------------------

def generate_offline_seed_data() -> dict[str, Any]:
    """Generate deterministic, realistic multi-year synthetic datasets for offline verification."""
    rng = random.Random(42)
    end_date = dt.date(2026, 12, 4)
    start_date = dt.date(2016, 12, 5)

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
                shock += (target - val) * speed
                val = val + shock
            else:
                val = val * math.exp(shock)
            if floor is not None:
                val = max(floor, val)
            if ceil is not None:
                val = min(ceil, val)
            out.append((d, val))
        return out

    # Weekly Wednesdays for WALCL / WTREGEN / NFCI
    weekly_dates = [d for d in daily_dates if parse_date(d).weekday() == 2]
    walcl_raw = [(d, 6850000.0 + 180000.0 * math.sin(i / 35.0) + rng.gauss(0, 18000.0)) for i, d in enumerate(weekly_dates)]
    tga_raw = [(d, 720000.0 + 160000.0 * math.cos(i / 22.0) + rng.gauss(0, 22000.0)) for i, d in enumerate(weekly_dates)]
    rrp_raw = [(d, max(80.0, 420.0 - 0.12 * i + 160.0 * math.sin(i / 180.0) + rng.gauss(0, 12.0))) for i, d in enumerate(daily_dates)]

    hy_oas_raw = gen_walk(daily_dates, 3.65, 0.0, 0.045, floor=2.45, ceil=8.5, mean_revert=(3.28, 0.015))
    us10y_raw = gen_walk(daily_dates, 2.40, 0.0, 0.04, floor=0.65, ceil=5.10, mean_revert=(4.22, 0.008))
    us2y_raw = gen_walk(daily_dates, 1.35, 0.0, 0.04, floor=0.15, ceil=5.20, mean_revert=(4.05, 0.009))
    dff_raw = [(d, round(max(0.08, min(5.33, us2y_raw[i][1] + 0.28 + 0.15 * math.sin(i / 250.0))), 2)) for i, d in enumerate(daily_dates)]
    t10y2y_raw = [(d, us10y_raw[i][1] - us2y_raw[i][1]) for i, d in enumerate(daily_dates)]
    nfci_raw = gen_walk(weekly_dates, -0.35, 0.0, 0.04, floor=-0.85, ceil=1.20, mean_revert=(-0.42, 0.04))
    tips_10y_raw = gen_walk(daily_dates, 0.55, 0.0, 0.03, floor=-1.10, ceil=2.55, mean_revert=(1.88, 0.008))
    breakeven_10y_raw = [(d, max(1.10, us10y_raw[i][1] - tips_10y_raw[i][1])) for i, d in enumerate(daily_dates)]

    # Quarterly household equity share (35Y)
    q_dates: list[str] = []
    for y in range(1991, 2027):
        for m in (1, 4, 7, 10):
            d = dt.date(y, m, 1)
            if d <= end_date:
                q_dates.append(d.isoformat())
    household_eq_raw = [
        (d, clamp(22.0 + 0.16 * i + 3.2 * math.sin(i / 6.0) + rng.gauss(0, 0.8), 16.0, 45.5))
        for i, d in enumerate(q_dates)
    ]

    # Yahoo Equities & Macro
    dxy_raw = gen_walk(daily_dates, 99.5, 0.0, 0.004, floor=88.0, ceil=114.0, mean_revert=(103.8, 0.006))
    vix_raw = gen_walk(daily_dates, 15.2, 0.0, 0.95, floor=10.5, ceil=65.0, mean_revert=(16.4, 0.045))
    spy_raw = gen_walk(daily_dates, 225.0, 0.00042, 0.0095)
    qqq_raw = gen_walk(daily_dates, 120.0, 0.00058, 0.0125)
    soxx_raw = gen_walk(daily_dates, 42.0, 0.00072, 0.0175)
    nvda_raw = gen_walk(daily_dates, 2.4, 0.00165, 0.0265)
    smh_raw = gen_walk(daily_dates, 36.0, 0.00074, 0.0175)
    rsp_raw = gen_walk(daily_dates, 88.0, 0.00030, 0.0095)

    # Mag 7 (relative to SPY, calibrated to ~33% modern combined share)
    aapl_raw = gen_walk(daily_dates, 30.0, 0.00072, 0.0145)
    msft_raw = gen_walk(daily_dates, 64.0, 0.00068, 0.0140)
    amzn_raw = gen_walk(daily_dates, 40.0, 0.00060, 0.0165)
    googl_raw = gen_walk(daily_dates, 41.0, 0.00056, 0.0155)
    meta_raw = gen_walk(daily_dates, 120.0, 0.00058, 0.0205)
    tsla_raw = gen_walk(daily_dates, 15.0, 0.00095, 0.0310)

    # Gold & Commodities
    gld_raw = gen_walk(daily_dates, 112.0, 0.00033, 0.0088)
    tlt_raw = gen_walk(daily_dates, 118.0, -0.00010, 0.0092)
    gc_raw = [(d, gld_raw[i][1] * 10.65) for i, d in enumerate(daily_dates)]
    hg_raw = [(d, (gc_raw[i][1] / 1000.0) * clamp(1.78 + 0.32 * math.sin(i / 180.0) + rng.gauss(0, 0.03), 1.25, 2.45)) for i, d in enumerate(daily_dates)]

    # Crypto & MSTR/MSTZ
    btc_raw = gen_walk(calendar_dates, 800.0, 0.00130, 0.032)
    btc_map = dict(btc_raw)
    # MSTR correlated to BTC with beta + cyclical mNAV premium wave
    mstr_raw: list[tuple[str, float]] = []
    premium_wave = 1.65
    for i, d in enumerate(daily_dates):
        btc_p = btc_map.get(d, 95000.0)
        premium_wave = clamp(premium_wave + rng.gauss(0, 0.035) + (1.85 - premium_wave) * 0.012, 1.05, 3.15)
        # Approximate MSTR share price tied to BTC & mNAV baseline (649870 / 287.4e6 ~= 0.00226 BTC/sh)
        btc_per_sh = 0.00074 if d < "2023-01-01" else (0.00155 if d < "2024-12-31" else 0.00226)
        mstr_raw.append((d, btc_p * btc_per_sh * premium_wave))

    # MSTZ launched in Aug 2024 as -2x daily inverse MSTR
    mstz_dates = [d for d in daily_dates if d >= "2024-08-15"]
    mstz_raw: list[tuple[str, float]] = []
    mstz_val = 28.0
    mstr_map = dict(mstr_raw)
    prev_mstr: float | None = None
    for d in mstz_dates:
        cur_mstr = mstr_map[d]
        if prev_mstr is not None and prev_mstr > 0:
            ret = (cur_mstr - prev_mstr) / prev_mstr
            mstz_val = max(0.5, mstz_val * max(0.05, 1.0 - 2.0 * ret))
        mstz_raw.append((d, mstz_val))
        prev_mstr = cur_mstr

    ibit_dates = [d for d in daily_dates if d >= "2024-01-11"]
    ibit_raw = [(d, btc_map[d] / 1755.0) for d in ibit_dates]

    # Multpl monthly P/E
    multpl_raw: list[tuple[str, float]] = []
    spy_map = dict(spy_raw)
    for y in range(2016, 2027):
        for m in range(1, 13):
            d_obj = dt.date(y, m, 1)
            if start_date <= d_obj <= end_date - dt.timedelta(days=15):
                d_str = d_obj.isoformat()
                # Find nearest SPY price
                spy_near = next((spy_map[k] for k in sorted(spy_map) if k >= d_str), spy_raw[-1][1])
                pe = clamp(18.5 + (spy_near / spy_raw[-1][1]) * 9.5 + rng.gauss(0, 0.4), 15.0, 34.0)
                multpl_raw.append((d_str, pe))

    # DefiLlama Stablecoins (2018+)
    sc_dates = [d for d in calendar_dates if d >= "2018-01-01"]
    sc_raw = gen_walk(sc_dates, 2.2, 0.00145, 0.0045, floor=1.5, ceil=320.0)

    # Alternative.me Fear & Greed (last 365 days)
    fng_dates = calendar_dates[-365:]
    fng_raw = gen_walk(fng_dates, 58.0, 0.0, 3.8, floor=10.0, ceil=95.0, mean_revert=(66.0, 0.06))
    latest_fng_val = fng_raw[-1][1]
    fng_label = (
        "Extreme Greed" if latest_fng_val >= 75
        else "Greed" if latest_fng_val >= 55
        else "Neutral" if latest_fng_val >= 45
        else "Fear" if latest_fng_val >= 25
        else "Extreme Fear"
    )

    fomc_meetings = [
        {
            "title": "Fed decision in December? (Demo)",
            "end_date": "2026-12-16",
            "volume_usd": 42850000.0,
            "url": "https://polymarket.com",
            "outcomes": [
                {"label": "降息 50bp+", "raw_label": "50+ bps decrease", "probability": 4.2},
                {"label": "降息 25bp", "raw_label": "25 bps decrease", "probability": 71.5},
                {"label": "维持不变", "raw_label": "No change", "probability": 23.1},
                {"label": "加息 25bp+", "raw_label": "25+ bps increase", "probability": 1.2},
            ],
        },
        {
            "title": "Fed decision in January? (Demo)",
            "end_date": "2027-01-27",
            "volume_usd": 14620000.0,
            "url": "https://polymarket.com",
            "outcomes": [
                {"label": "降息 50bp+", "raw_label": "50+ bps decrease", "probability": 3.0},
                {"label": "降息 25bp", "raw_label": "25 bps decrease", "probability": 38.4},
                {"label": "维持不变", "raw_label": "No change", "probability": 56.8},
                {"label": "加息 25bp+", "raw_label": "25+ bps increase", "probability": 1.8},
            ],
        },
    ]

    return {
        "fred": {
            "WALCL": walcl_raw,
            "WTREGEN": tga_raw,
            "RRPONTSYD": rrp_raw,
            "BAMLH0A0HYM2": hy_oas_raw,
            "DGS10": us10y_raw,
            "DGS2": us2y_raw,
            "DFF": dff_raw,
            "T10Y2Y": t10y2y_raw,
            "NFCI": nfci_raw,
            "BOGZ1FL153064486Q": household_eq_raw,
            "DFII10": tips_10y_raw,
            "T10YIE": breakeven_10y_raw,
        },
        "yahoo": {
            "DX-Y.NYB": dxy_raw,
            "^VIX": vix_raw,
            "SPY": spy_raw,
            "QQQ": qqq_raw,
            "SOXX": soxx_raw,
            "NVDA": nvda_raw,
            "SMH": smh_raw,
            "RSP": rsp_raw,
            "AAPL": aapl_raw,
            "MSFT": msft_raw,
            "AMZN": amzn_raw,
            "GOOGL": googl_raw,
            "META": meta_raw,
            "TSLA": tsla_raw,
            "GLD": gld_raw,
            "TLT": tlt_raw,
            "HG=F": hg_raw,
            "GC=F": gc_raw,
            "BTC-USD": btc_raw,
            "MSTR": mstr_raw,
            "MSTZ": mstz_raw,
            "IBIT": ibit_raw,
        },
        "multpl_pe": multpl_raw,
        "stablecoins": sc_raw,
        "fear_greed": (fng_raw, fng_label),
        "btc_dominance": 57.84,
        "fomc_meetings": fomc_meetings,
    }


# ---------------------------------------------------------------------------
# Derived series computation
# ---------------------------------------------------------------------------

def compute_net_liquidity_series(
    walcl_pts: list[list[Any]],
    tga_pts: list[list[Any]],
    rrp_pts: list[list[Any]],
    min_date: str,
) -> list[list[Any]]:
    if not walcl_pts or not tga_pts or not rrp_pts:
        return []
    target_dates = sorted({p[0] for p in rrp_pts if p[0] >= min_date})
    if not target_dates:
        return []
    walcl_ff = forward_fill_on_dates(target_dates, walcl_pts, max_lag_days=21)
    tga_ff = forward_fill_on_dates(target_dates, tga_pts, max_lag_days=21)
    rrp_map = build_date_map(rrp_pts)

    raw: list[tuple[str, float]] = []
    for d in target_dates:
        if d in walcl_ff and d in tga_ff and d in rrp_map:
            raw.append((d, walcl_ff[d] - tga_ff[d] - rrp_map[d]))
    return clean_points(raw, min_date=min_date, decimals=2)


def compute_ratio_series(
    num_pts: list[list[Any]],
    den_pts: list[list[Any]],
    multiplier: float = 1.0,
    decimals: int = 4,
) -> list[list[Any]]:
    if not num_pts or not den_pts:
        return []
    den_map = build_date_map(den_pts)
    raw: list[tuple[str, float]] = []
    for d_str, n_val in num_pts:
        d_val = den_map.get(d_str)
        if d_val is not None and d_val > 0:
            raw.append((d_str, (float(n_val) / d_val) * multiplier))
    return clean_points(raw, decimals=decimals)


def compute_sp500_pe_and_erp(
    multpl_raw: list[tuple[str, float]],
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
        # Build anchor map: for each monthly date, find SPY close on or before that date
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
        else:
            warnings.append("Multpl P/E anchors could not align with SPY; using SPY-implied fallback.")
    else:
        warnings.append("Multpl S&P 500 P/E unavailable; using SPY price-implied P/E fallback.")

    if not pe_daily_raw:
        # Calibrated fallback: SPY ~600 corresponds to ~27.5x P/E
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


# ---------------------------------------------------------------------------
# Scoring, signals & dashboard synthesis
# ---------------------------------------------------------------------------

def score_to_light(score: float, green_min: float = 65.0, yellow_min: float = 35.0) -> str:
    if score >= green_min:
        return "green"
    if score >= yellow_min:
        return "yellow"
    return "red"


def compute_recession_bands(
    usrec_raw: list[tuple[str, float]],
    min_date: str = "1976-01-01",
) -> list[list[str]]:
    """Convert FRED USREC (0/1 monthly) into contiguous [start_date, end_date] spans."""
    if not usrec_raw:
        return []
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
    return bands


def compute_srf_summary(
    srf_pts: list[list[Any]],
    rrp_pts: list[list[Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    srf_cfg = config.get("thermometer", {}).get("overlays", {}).get("srf_stress", {})
    warn_b = float(srf_cfg.get("peak_warn_usd_b", 10.0))
    severe_b = float(srf_cfg.get("peak_severe_usd_b", 25.0))
    rrp_dep = float(srf_cfg.get("rrp_depleted_usd_b", 50.0))

    rrp_latest = round(float(rrp_pts[-1][1]), 2) if rrp_pts else None
    if not srf_pts:
        return {
            "latest_usd_b": None,
            "latest_date": "",
            "peak_5d_usd_b": None,
            "peak_10d_usd_b": None,
            "peak_20d_usd_b": None,
            "active_days_20d": 0,
            "rrp_latest_usd_b": rrp_latest,
            "rrp_depleted": bool(rrp_latest is not None and rrp_latest < rrp_dep),
            "status_label": "暂无数据",
            "status_tone": "neutral",
        }

    latest_date = str(srf_pts[-1][0])
    latest_val = round(float(srf_pts[-1][1]), 3)
    vals_5 = [float(p[1]) for p in srf_pts[-5:]]
    vals_10 = [float(p[1]) for p in srf_pts[-10:]]
    vals_20 = [float(p[1]) for p in srf_pts[-20:]]
    peak_5 = round(max(vals_5), 2)
    peak_10 = round(max(vals_10), 2)
    peak_20 = round(max(vals_20), 2)
    active_days_20 = sum(1 for v in vals_20 if v >= 1.0)
    rrp_depleted = bool(rrp_latest is not None and rrp_latest < rrp_dep)

    if peak_5 >= severe_b or (peak_10 >= severe_b and rrp_depleted):
        status_label = "SRF 显著脉冲 · 短端吃紧"
        status_tone = "red"
    elif peak_10 >= warn_b or active_days_20 >= 4:
        status_label = "短端资金脉冲 · 留意波动"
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
        "rrp_latest_usd_b": rrp_latest,
        "rrp_depleted": rrp_depleted,
        "status_label": status_label,
        "status_tone": status_tone,
    }


def build_trend_aware_advice(
    overall_light: str,
    matrix: dict[str, dict[str, Any]] | None,
    adjustments: list[dict[str, Any]],
) -> str:
    """Build strictly trend-following advice aligned with actual asset trends (never counter-trend)."""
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
    pressure_prefix = f"（叠加{' + '.join(active_penalties)}扣分）" if active_penalties else ""

    if overall_light == "red":
        if green_assets:
            return (
                f"宏观流动性偏紧{pressure_prefix}，严控总仓位与杠杆；"
                f"切勿逆势抄底空头资产，仅可轻仓跟踪少数仍维持右侧多头的方向（{'、'.join(green_assets)}）。"
            )
        return (
            f"宏观流动性偏紧且预期压力未解{pressure_prefix}，当前主要风险资产均处于空头/回调趋势，"
            "严禁逆势左侧抄底；优先现金防守与降杠杆，耐心等待流动性拐点或均线右侧重新站稳。"
        )

    if overall_light == "yellow":
        if green_assets:
            return (
                f"宏观流动性中性分化{pressure_prefix}，严控杠杆与追高，"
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

    # Green light
    if green_assets:
        return (
            f"宏观总闸开启，流动性处于扩张顺风，可围绕当前已形成右侧多头的主线（{'、'.join(green_assets)}）顺势布局。"
        )
    return (
        "宏观流动性已转向宽松顺风，但资产价格尚处筑底修复期，等待核心标的重新站稳 MA20/MA50 形成右侧确认后再分批介入。"
    )


def compute_thermometer(
    macro: dict[str, list[list[Any]]],
    crypto: dict[str, list[list[Any]]],
    config: dict[str, Any],
    fomc: dict[str, Any] | None = None,
    srf_summary: dict[str, Any] | None = None,
    matrix: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    t_cfg = config["thermometer"]
    weights = t_cfg["weights"]
    lights_cfg = t_cfg["lights"]
    rules = t_cfg["rules"]
    green_min = float(lights_cfg.get("green_min", 65))
    yellow_min = float(lights_cfg.get("yellow_min", 35))

    # 1. Net Liquidity 4W/13W momentum
    nl_pts = macro.get("net_liquidity", [])
    nl_r = rules["net_liquidity"]
    if nl_pts:
        nl_latest = float(nl_pts[-1][1])
        _, nl_4w, nl_13w = compute_changes("net_liquidity", nl_pts)
        s_4w = lerp_score(nl_4w if nl_4w is not None else 0.0, nl_r["pct_4w_bear"], 15.0, nl_r["pct_4w_bull"], 95.0)
        s_13w = lerp_score(nl_13w if nl_13w is not None else 0.0, nl_r["pct_13w_bear"], 15.0, nl_r["pct_13w_bull"], 95.0)
        nl_score = round(nl_r["weight_4w_mom"] * s_4w + nl_r["weight_13w_mom"] * s_13w, 1)
        nl_disp = f"${nl_latest:,.0f}B ({nl_4w:+.2f}% / 4W)" if nl_4w is not None else f"${nl_latest:,.0f}B"
    else:
        nl_score = 50.0
        nl_disp = "N/A"

    # 2. HY OAS level & 4W change
    hy_pts = macro.get("hy_oas", [])
    hy_r = rules["hy_oas"]
    if hy_pts:
        hy_latest = float(hy_pts[-1][1])
        _, hy_4w, _ = compute_changes("hy_oas", hy_pts)
        if hy_latest <= hy_r["level_very_loose"]:
            base_s = 92.0
        elif hy_latest <= hy_r["level_loose"]:
            base_s = lerp_score(hy_latest, hy_r["level_very_loose"], 92.0, hy_r["level_loose"], 72.0)
        elif hy_latest <= hy_r["level_neutral"]:
            base_s = lerp_score(hy_latest, hy_r["level_loose"], 72.0, hy_r["level_neutral"], 40.0)
        elif hy_latest <= hy_r["level_tight"]:
            base_s = lerp_score(hy_latest, hy_r["level_neutral"], 40.0, hy_r["level_tight"], 15.0)
        else:
            base_s = 8.0
        adj = -(hy_4w or 0.0) * float(hy_r["change_4w_penalty_scale"])
        hy_score = round(clamp(base_s + adj, 0.0, 100.0), 1)
        hy_disp = f"{hy_latest:.2f}% ({hy_4w:+.2f}pp / 4W)" if hy_4w is not None else f"{hy_latest:.2f}%"
    else:
        hy_score = 50.0
        hy_disp = "N/A"

    # 3. DXY & US10Y trend
    dxy_pts = macro.get("dxy", [])
    y10_pts = macro.get("us10y", [])
    du_r = rules["dxy_us10y"]
    if dxy_pts or y10_pts:
        if dxy_pts:
            dxy_latest = float(dxy_pts[-1][1])
            _, dxy_4w, _ = compute_changes("dxy", dxy_pts)
            dxy_ma20 = compute_ma(dxy_pts, 20)
            dxy_s = lerp_score(dxy_4w if dxy_4w is not None else 0.0, du_r["dxy_4w_bull"], 90.0, du_r["dxy_4w_bear"], 15.0)
            if dxy_ma20 is not None and dxy_latest < dxy_ma20:
                dxy_s = clamp(dxy_s + 8.0, 0.0, 100.0)
            elif dxy_ma20 is not None and dxy_latest > dxy_ma20:
                dxy_s = clamp(dxy_s - 6.0, 0.0, 100.0)
        else:
            dxy_latest = None
            dxy_s = 50.0

        if y10_pts:
            y10_latest = float(y10_pts[-1][1])
            _, y10_4w, _ = compute_changes("us10y", y10_pts)
            y10_s = lerp_score(y10_latest, du_r["us10y_low"], 85.0, du_r["us10y_high"], 20.0)
            y10_s = clamp(y10_s - (y10_4w or 0.0) * float(du_r["us10y_4w_penalty_scale"]), 0.0, 100.0)
        else:
            y10_latest = None
            y10_s = 50.0

        du_score = round(du_r["dxy_weight"] * dxy_s + du_r["us10y_weight"] * y10_s, 1)
        dxy_txt = f"DXY {dxy_latest:.1f}" if dxy_latest is not None else "DXY N/A"
        y10_txt = f"10Y {y10_latest:.2f}%" if y10_latest is not None else "10Y N/A"
        du_disp = f"{dxy_txt} · {y10_txt}"
    else:
        du_score = 50.0
        du_disp = "N/A"

    # 4. Stablecoin 30D growth & VIX pressure
    sc_g_pts = crypto.get("stablecoin_30d_growth", [])
    vix_pts = macro.get("vix", [])
    sv_r = rules["stablecoin_vix"]
    if sc_g_pts or vix_pts:
        if sc_g_pts:
            sc_g = float(sc_g_pts[-1][1])
            sc_s = lerp_score(sc_g, sv_r["stablecoin_30d_bear"], 15.0, sv_r["stablecoin_30d_bull"], 92.0)
        else:
            sc_g = None
            sc_s = 50.0

        if vix_pts:
            vix_val = float(vix_pts[-1][1])
            if vix_val <= sv_r["vix_calm"]:
                vix_s = 92.0
            elif vix_val <= sv_r["vix_elevated"]:
                vix_s = lerp_score(vix_val, sv_r["vix_calm"], 92.0, sv_r["vix_elevated"], 50.0)
            elif vix_val <= sv_r["vix_stress"]:
                vix_s = lerp_score(vix_val, sv_r["vix_elevated"], 50.0, sv_r["vix_stress"], 12.0)
            else:
                vix_s = 8.0
        else:
            vix_val = None
            vix_s = 50.0

        sv_score = round(sv_r["stablecoin_weight"] * sc_s + sv_r["vix_weight"] * vix_s, 1)
        sc_txt = f"SC 30D {sc_g:+.2f}%" if sc_g is not None else "SC N/A"
        vix_txt = f"VIX {vix_val:.1f}" if vix_val is not None else "VIX N/A"
        sv_disp = f"{sc_txt} · {vix_txt}"
    else:
        sv_score = 50.0
        sv_disp = "N/A"

    base_score = round(
        weights["net_liquidity"] * nl_score
        + weights["hy_oas"] * hy_score
        + weights["dxy_us10y"] * du_score
        + weights["stablecoin_vix"] * sv_score,
        1,
    )

    # Non-symmetric stress overlay penalties (0 when calm, deducts when tightening/funding stress triggers)
    overlays_cfg = t_cfg.get("overlays") or {}
    pol_cfg = overlays_cfg.get("policy_expectation") or {}
    srf_cfg = overlays_cfg.get("srf_stress") or {}
    adjustments: list[dict[str, Any]] = []

    # Overlay A: Forward policy rate tightening expectation (2Y-DFF spread + Polymarket hike pricing)
    spread_2y_dff = fomc.get("spread_2y_dff") if fomc else None
    next_hike_prob: float | None = None
    if fomc and fomc.get("meetings"):
        for outcome in fomc["meetings"][0].get("outcomes") or []:
            if "加息" in str(outcome.get("label") or ""):
                next_hike_prob = float(outcome.get("probability") or 0.0)
                break

    pol_max = float(pol_cfg.get("max_penalty", 10.0))
    sp_warn = float(pol_cfg.get("spread_warn", 0.35))
    sp_sev = float(pol_cfg.get("spread_severe", 0.75))
    hk_warn = float(pol_cfg.get("hike_prob_warn", 50.0))
    hk_sev = float(pol_cfg.get("hike_prob_severe", 80.0))

    sp_pen = 0.0
    if spread_2y_dff is not None and spread_2y_dff > sp_warn:
        sp_pen = clamp((spread_2y_dff - sp_warn) / max(0.05, sp_sev - sp_warn), 0.0, 1.0) * (pol_max * 0.6)
    hk_pen = 0.0
    if next_hike_prob is not None and next_hike_prob >= hk_warn:
        hk_pen = clamp((next_hike_prob - hk_warn) / max(5.0, hk_sev - hk_warn), 0.0, 1.0) * (pol_max * 0.4)
    pol_penalty = round(min(pol_max, sp_pen + hk_pen), 1)
    pol_parts: list[str] = []
    if spread_2y_dff is not None:
        pol_parts.append(f"2Y-DFF {spread_2y_dff:+.2f}%")
    if next_hike_prob is not None:
        pol_parts.append(f"下次加息 {next_hike_prob:.1f}%")
    adjustments.append(
        {
            "id": "policy_expectation",
            "name": "政策利率前瞻收紧",
            "penalty": pol_penalty,
            "active": pol_penalty > 0,
            "value_display": " · ".join(pol_parts) if pol_parts else "N/A",
            "rule_summary": f"平时不扣分；仅当 2Y-DFF > +{sp_warn:.2f}% 或市场高概率定价加息(>={hk_warn:.0f}%) 时触发扣分（最高 -{pol_max:.0f} 分）。",
            "signal": "red" if pol_penalty >= 6.0 else ("yellow" if pol_penalty > 0 else "green"),
        }
    )

    # Overlay B: NY Fed SRF short-end repo stress + ON RRP buffer depletion
    srf_max = float(srf_cfg.get("max_penalty", 10.0))
    srf_warn = float(srf_cfg.get("peak_warn_usd_b", 10.0))
    srf_sev = float(srf_cfg.get("peak_severe_usd_b", 25.0))
    srf_peak_5 = srf_summary.get("peak_5d_usd_b") if srf_summary else None
    srf_peak_10 = srf_summary.get("peak_10d_usd_b") if srf_summary else None
    rrp_dep = bool(srf_summary.get("rrp_depleted")) if srf_summary else False
    rrp_val = srf_summary.get("rrp_latest_usd_b") if srf_summary else None

    srf_pen = 0.0
    if srf_peak_10 is not None and srf_peak_10 >= srf_warn:
        if srf_peak_10 >= srf_sev:
            srf_pen = 6.0 if (srf_peak_5 is None or srf_peak_5 < srf_warn) else 8.0
        else:
            srf_pen = round(
                3.0 + 3.0 * clamp((srf_peak_10 - srf_warn) / max(1.0, srf_sev - srf_warn), 0.0, 1.0),
                1,
            )
        if rrp_dep:
            srf_pen = min(srf_max, srf_pen + 2.0)
    srf_penalty = round(min(srf_max, srf_pen), 1)
    srf_disp_parts: list[str] = []
    if srf_peak_10 is not None:
        srf_disp_parts.append(f"10D峰值 ${srf_peak_10:.1f}B")
    if rrp_val is not None:
        srf_disp_parts.append(f"RRP ${rrp_val:.1f}B")
    adjustments.append(
        {
            "id": "srf_stress",
            "name": "SRF 短端脉冲预警",
            "penalty": srf_penalty,
            "active": srf_penalty > 0,
            "value_display": " · ".join(srf_disp_parts) if srf_disp_parts else "N/A",
            "rule_summary": f"非对称风控器：平时为 $0B 不占权重；近10日 SRF 峰值 >=${srf_warn:.0f}B/${srf_sev:.0f}B（叠加 RRP 枯竭）触发扣分（最高 -{srf_max:.0f} 分）。",
            "signal": "red" if srf_penalty >= 6.0 else ("yellow" if srf_penalty > 0 else "green"),
        }
    )

    penalty_total = round(sum(a["penalty"] for a in adjustments), 1)
    total_score = round(clamp(base_score - penalty_total, 0.0, 100.0), 1)
    overall_light = score_to_light(total_score, green_min, yellow_min)
    regime_info = t_cfg["regime_labels"][overall_light]
    dynamic_advice = build_trend_aware_advice(overall_light, matrix, adjustments)

    components = [
        {
            "id": "net_liquidity",
            "name": "美联储净流动性动量",
            "weight": float(weights["net_liquidity"]),
            "score": nl_score,
            "value_display": nl_disp,
            "rule_summary": "4W/13W 净流动性（WALCL - TGA - RRP）变化率加权评分，扩张 >=+2.5% 得高分。",
            "signal": score_to_light(nl_score, green_min, yellow_min),
        },
        {
            "id": "hy_oas",
            "name": "高收益债信用利差 (HY OAS)",
            "weight": float(weights["hy_oas"]),
            "score": hy_score,
            "value_display": hy_disp,
            "rule_summary": "<3.5% 为宽松顺风；突破 4.5% 进入收紧警戒，叠加 4W 利差走阔扣分。",
            "signal": score_to_light(hy_score, green_min, yellow_min),
        },
        {
            "id": "dxy_us10y",
            "name": "美元指数与 10Y 美债压力",
            "weight": float(weights["dxy_us10y"]),
            "score": du_score,
            "value_display": du_disp,
            "rule_summary": "DXY 走弱且低于 MA20、10Y 美债回落为顺风；强美元与利率飙升压制估值。",
            "signal": score_to_light(du_score, green_min, yellow_min),
        },
        {
            "id": "stablecoin_vix",
            "name": "稳定币增速与 VIX 波动",
            "weight": float(weights["stablecoin_vix"]),
            "score": sv_score,
            "value_display": sv_disp,
            "rule_summary": "稳定币 30D 净扩张 >=+4% 与低 VIX (<18) 共振构成强风险偏好环境。",
            "signal": score_to_light(sv_score, green_min, yellow_min),
        },
    ]

    return {
        "score": total_score,
        "base_score": base_score,
        "penalty_total": penalty_total,
        "light": overall_light,
        "regime_label": regime_info["label"],
        "regime_advice": dynamic_advice,
        "components": components,
        "adjustments": adjustments,
    }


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

    # Verdict for MSTZ shorting window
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
    # 1. Equities card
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

    # 2. Gold card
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

    g_summary = f"黄金{g_lbl}，{'实物避险相对美债占优。' if (gld_tlt_val and gld_tlt_ma20 and gld_tlt_val >= gld_tlt_ma20) else '关注实际利率边际变化。'}"

    # 3. Crypto BTC card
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

    # 4. MSTR / MSTZ card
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
    return f"2Y 美债高于 EFFR {spread:+.2f}%，利率市场定价偏鹰或再通胀风险。"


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

    # Contextual tag and tone
    tag = "中性观察"
    tone = "neutral"

    if key == "net_liquidity":
        if c4w is not None and c4w >= 1.0:
            tag, tone = "流动性扩张", "green"
        elif c4w is not None and c4w <= -1.0:
            tag, tone = "流动性收缩", "red"
        else:
            tag, tone = "流动性平稳", "yellow"
    elif key == "srf_daily":
        peak_10 = max(float(p[1]) for p in pts[-10:]) if pts else 0.0
        if latest_val >= 25.0 or peak_10 >= 25.0:
            tag, tone = f"近期脉冲峰值 ${peak_10:.1f}B", "red"
        elif latest_val >= 10.0 or peak_10 >= 10.0:
            tag, tone = f"短端偏紧 (峰值 ${peak_10:.1f}B)", "yellow"
        else:
            tag, tone = "短端资金平稳", "green"
    elif key == "hy_oas":
        if latest_val < 3.5:
            tag, tone = "信用宽松", "green"
        elif latest_val < 4.5:
            tag, tone = "中性警戒", "yellow"
        else:
            tag, tone = "信用压力报警", "red"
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
# Main ETL pipeline
# ---------------------------------------------------------------------------

def run_pipeline(
    output_dir: Path,
    config_path: Path,
    baseline_path: Path,
    offline_seed: bool = False,
) -> None:
    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)
    with baseline_path.open("r", encoding="utf-8") as f:
        mstr_baseline = json.load(f)

    ok_sources: list[str] = []
    warnings: list[str] = []

    now_utc = dt.datetime.now(dt.timezone.utc)
    min_date_10y = (now_utc.date() - dt.timedelta(days=3652)).isoformat()
    min_date_35y = (now_utc.date() - dt.timedelta(days=365 * 35)).isoformat()

    fred_ids = [
        "WALCL",
        "WTREGEN",
        "RRPONTSYD",
        "RPONTSYD",
        "BAMLH0A0HYM2",
        "DGS10",
        "DGS2",
        "DFF",
        "T10Y2Y",
        "USREC",
        "NFCI",
        "BOGZ1FL153064486Q",
        "DFII10",
        "T10YIE",
    ]
    yahoo_symbols = [
        "DX-Y.NYB",
        "^VIX",
        "SPY",
        "QQQ",
        "SOXX",
        "NVDA",
        "SMH",
        "RSP",
        "AAPL",
        "MSFT",
        "AMZN",
        "GOOGL",
        "META",
        "TSLA",
        "GLD",
        "TLT",
        "HG=F",
        "GC=F",
        "BTC-USD",
        "MSTR",
        "MSTZ",
        "IBIT",
    ]

    fred_raw: dict[str, list[tuple[str, float]]] = {}
    nyfed_srf_raw: list[tuple[str, float]] = []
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
        fred_raw = seed["fred"]
        yahoo_raw = seed["yahoo"]
        multpl_raw = seed["multpl_pe"]
        sc_raw = seed["stablecoins"]
        fng_raw, fng_label = seed["fear_greed"]
        btc_dominance = seed["btc_dominance"]
        fomc_meetings = seed["fomc_meetings"]
        ok_sources.extend(["Offline Seed (FRED/Yahoo/Multpl/DefiLlama/Alt.me/CoinGecko/Polymarket)"])
        warnings.append("Generated with --offline-seed synthetic demo data.")
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            fred_futs = {pool.submit(fetch_fred_series, sid): sid for sid in fred_ids}
            nyfed_srf_fut = pool.submit(fetch_nyfed_srf, 500)
            yahoo_futs = {pool.submit(fetch_yahoo_series, sym, "10y"): sym for sym in yahoo_symbols}
            multpl_fut = pool.submit(fetch_multpl_pe)
            sc_fut = pool.submit(fetch_defillama_stablecoins)
            fng_fut = pool.submit(fetch_fear_greed)
            cg_fut = pool.submit(fetch_coingecko_btc_dominance)
            pm_fut = pool.submit(fetch_polymarket_fomc)

            for fut, sid in fred_futs.items():
                try:
                    fred_raw[sid] = fut.result()
                    ok_sources.append(f"FRED:{sid}")
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"FRED:{sid} failed: {exc}")

            try:
                nyfed_srf_raw = nyfed_srf_fut.result()
                ok_sources.append("NYFed:SRF")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"NYFed:SRF failed: {exc}")

            for fut, sym in yahoo_futs.items():
                try:
                    pts, _ = fut.result()
                    yahoo_raw[sym] = pts
                    ok_sources.append(f"Yahoo:{sym}")
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Yahoo:{sym} failed: {exc}")

            # Copper fallback to CPER if HG=F failed
            if "HG=F" not in yahoo_raw:
                try:
                    cper_pts, _ = fetch_yahoo_series("CPER", "10y")
                    yahoo_raw["CPER"] = cper_pts
                    used_cper_fallback = True
                    ok_sources.append("Yahoo:CPER")
                    warnings.append("Yahoo:HG=F unavailable; using CPER fallback for copper/gold ratio.")
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Yahoo:CPER fallback failed: {exc}")

            try:
                multpl_raw = multpl_fut.result()
                ok_sources.append("Multpl:SP500_PE")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Multpl:SP500_PE failed: {exc}")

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
                if not fomc_meetings:
                    warnings.append("Polymarket returned 0 matching active FOMC events.")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Polymarket:FOMC failed: {exc}")

    # Clean base series
    walcl_pts = clean_points([(d, v / 1000.0) for d, v in fred_raw.get("WALCL", [])], min_date=min_date_10y, decimals=2)
    tga_pts = clean_points([(d, v / 1000.0) for d, v in fred_raw.get("WTREGEN", [])], min_date=min_date_10y, decimals=2)
    rrp_pts = clean_points(fred_raw.get("RRPONTSYD", []), min_date=min_date_10y, decimals=2)
    net_liq_pts = compute_net_liquidity_series(walcl_pts, tga_pts, rrp_pts, min_date=min_date_10y)

    hy_oas_pts = clean_points(fred_raw.get("BAMLH0A0HYM2", []), min_date=min_date_10y, decimals=2)
    us10y_pts = clean_points(fred_raw.get("DGS10", []), min_date=min_date_10y, decimals=2)
    us2y_pts = clean_points(fred_raw.get("DGS2", []), min_date=min_date_10y, decimals=2)
    dff_pts = clean_points(fred_raw.get("DFF", []), min_date=min_date_10y, decimals=2)
    t10y2y_pts = clean_points(fred_raw.get("T10Y2Y", []), min_date="1976-06-01", decimals=2)
    recession_bands = compute_recession_bands(fred_raw.get("USREC", []), min_date="1976-01-01")
    # Standing Repo Facility (SRF): FRED RPONTSYD baseline since launch (2021-07-28) overlaid with NY Fed official daily totals
    srf_combined_raw: list[tuple[str, float]] = list(fred_raw.get("RPONTSYD", []))
    srf_combined_raw.extend(nyfed_srf_raw)
    srf_pts = clean_points(srf_combined_raw, min_date="2021-07-28", decimals=3)
    nfci_pts = clean_points(fred_raw.get("NFCI", []), min_date=min_date_10y, decimals=3)
    household_eq_pts = clean_points(fred_raw.get("BOGZ1FL153064486Q", []), min_date=min_date_35y, decimals=2)
    tips_10y_pts = clean_points(fred_raw.get("DFII10", []), min_date=min_date_10y, decimals=2)
    breakeven_10y_pts = clean_points(fred_raw.get("T10YIE", []), min_date=min_date_10y, decimals=2)

    # DGS2 - DFF spread
    dgs2_minus_dff_pts: list[list[Any]] = []
    if us2y_pts and dff_pts:
        dff_ff = forward_fill_on_dates([p[0] for p in us2y_pts], dff_pts, max_lag_days=5)
        dgs2_minus_dff_pts = clean_points(
            [(p[0], float(p[1]) - dff_ff[p[0]]) for p in us2y_pts if p[0] in dff_ff],
            decimals=2,
        )

    yahoo_clean: dict[str, list[list[Any]]] = {
        sym: clean_points(pts, min_date=min_date_10y, decimals=2)
        for sym, pts in yahoo_raw.items()
    }

    # Equities derived series
    spy_pts = yahoo_clean.get("SPY", [])
    qqq_pts = yahoo_clean.get("QQQ", [])
    soxx_pts = yahoo_clean.get("SOXX", [])
    nvda_pts = yahoo_clean.get("NVDA", [])
    smh_pts = yahoo_clean.get("SMH", [])
    rsp_pts = yahoo_clean.get("RSP", [])

    sp500_pe_pts, erp_pts = compute_sp500_pe_and_erp(
        multpl_raw, spy_pts, us10y_pts, min_date=min_date_10y, warnings=warnings
    )
    rsp_spy_pts = compute_ratio_series(rsp_pts, spy_pts, multiplier=1.0, decimals=4)
    soxx_spy_pts = compute_ratio_series(soxx_pts, spy_pts, multiplier=1.0, decimals=4)
    nvda_qqq_pts = compute_ratio_series(nvda_pts, qqq_pts, multiplier=1.0, decimals=4)
    m7_share_pts = compute_m7_share_series(yahoo_clean, spy_pts, M7_SHARES_B)

    # Gold derived series
    gld_pts = yahoo_clean.get("GLD", [])
    tlt_pts = yahoo_clean.get("TLT", [])
    gld_tlt_pts = compute_ratio_series(gld_pts, tlt_pts, multiplier=1.0, decimals=4)
    if "HG=F" in yahoo_clean and "GC=F" in yahoo_clean:
        copper_gold_pts = compute_ratio_series(yahoo_clean["HG=F"], yahoo_clean["GC=F"], multiplier=1000.0, decimals=3)
    elif used_cper_fallback and "CPER" in yahoo_clean and "GC=F" in yahoo_clean:
        copper_gold_pts = compute_ratio_series(yahoo_clean["CPER"], yahoo_clean["GC=F"], multiplier=165.0, decimals=3)
    elif used_cper_fallback and "CPER" in yahoo_clean and gld_pts:
        copper_gold_pts = compute_ratio_series(yahoo_clean["CPER"], gld_pts, multiplier=15.0, decimals=3)
    else:
        copper_gold_pts = []

    # Crypto derived series
    btc_pts = yahoo_clean.get("BTC-USD", [])
    mstr_pts = yahoo_clean.get("MSTR", [])
    mstz_pts = yahoo_clean.get("MSTZ", [])
    ibit_pts = yahoo_clean.get("IBIT", [])
    sc_mcap_pts = clean_points(sc_raw, min_date=min_date_10y, decimals=2)

    sc_30d_growth_raw: list[tuple[str, float]] = []
    for d_str, val in sc_mcap_pts:
        prev = find_value_on_or_before(sc_mcap_pts, parse_date(d_str) - dt.timedelta(days=30), max_lag_days=5)
        if prev is not None and prev[1] > 0:
            sc_30d_growth_raw.append((d_str, ((float(val) - prev[1]) / prev[1]) * 100.0))
    sc_30d_growth_pts = clean_points(sc_30d_growth_raw, min_date=min_date_10y, decimals=2)

    stablecoin_30d_change_usd_b: float | None = None
    if sc_mcap_pts:
        sc_latest_d = parse_date(sc_mcap_pts[-1][0])
        sc_prev = find_value_on_or_before(sc_mcap_pts, sc_latest_d - dt.timedelta(days=30), max_lag_days=5)
        if sc_prev is not None:
            stablecoin_30d_change_usd_b = round(float(sc_mcap_pts[-1][1]) - sc_prev[1], 2)

    mstr_mnav_basic_pts, mstr_mnav_diluted_pts = compute_mstr_mnav_series(mstr_pts, btc_pts, mstr_baseline)
    mstr_btc_ratio_pts = compute_ratio_series(mstr_pts, btc_pts, multiplier=1000.0, decimals=3)
    mstr_rv20_pts = compute_rv20_series(mstr_pts)
    fng_pts = clean_points(fng_raw, min_date=min_date_10y, decimals=0)

    # Assemble history modules
    macro_history: dict[str, dict[str, Any]] = {
        "net_liquidity": {"label": "美联储净流动性", "unit": "$B", "frequency": "daily", "source": "FRED (WALCL/WTREGEN/RRPONTSYD)", "points": net_liq_pts},
        "walcl": {"label": "美联储总资产 (WALCL)", "unit": "$B", "frequency": "weekly", "source": "FRED WALCL", "points": walcl_pts},
        "tga": {"label": "财政部一般账户 (TGA)", "unit": "$B", "frequency": "weekly", "source": "FRED WTREGEN", "points": tga_pts},
        "rrp": {"label": "隔夜逆回购 (ON RRP)", "unit": "$B", "frequency": "daily", "source": "FRED RRPONTSYD", "points": rrp_pts},
        "srf_daily": {"label": "纽约联储常备回购 (SRF)", "unit": "$B", "frequency": "daily", "source": "NY Fed Markets API + FRED RPONTSYD", "points": srf_pts},
        "hy_oas": {"label": "高收益债信用利差 (HY OAS)", "unit": "%", "frequency": "daily", "source": "FRED BAMLH0A0HYM2", "points": hy_oas_pts},
        "dxy": {"label": "美元指数 (DXY)", "unit": "pts", "frequency": "daily", "source": "Yahoo DX-Y.NYB", "points": yahoo_clean.get("DX-Y.NYB", [])},
        "vix": {"label": "恐慌指数 (VIX)", "unit": "pts", "frequency": "daily", "source": "Yahoo ^VIX", "points": yahoo_clean.get("^VIX", [])},
        "us10y": {"label": "10 年期美债收益率", "unit": "%", "frequency": "daily", "source": "FRED DGS10", "points": us10y_pts},
        "us2y": {"label": "2 年期美债收益率", "unit": "%", "frequency": "daily", "source": "FRED DGS2", "points": us2y_pts},
        "dff": {"label": "有效联邦基金利率 (EFFR)", "unit": "%", "frequency": "daily", "source": "FRED DFF", "points": dff_pts},
        "dgs2_minus_dff": {"label": "2Y 美债 - EFFR 利差", "unit": "%", "frequency": "daily", "source": "FRED (DGS2 - DFF)", "points": dgs2_minus_dff_pts},
        "t10y2y": {"label": "10Y - 2Y 期限利差", "unit": "%", "frequency": "daily", "source": "FRED T10Y2Y", "points": t10y2y_pts},
        "nfci": {"label": "芝加哥联储金融条件指数 (NFCI)", "unit": "idx", "frequency": "weekly", "source": "FRED NFCI", "points": nfci_pts},
    }

    equities_history: dict[str, dict[str, Any]] = {
        "spy": {"label": "标普 500 ETF (SPY)", "unit": "USD", "frequency": "daily", "source": "Yahoo SPY", "points": spy_pts},
        "qqq": {"label": "纳斯达克 100 ETF (QQQ)", "unit": "USD", "frequency": "daily", "source": "Yahoo QQQ", "points": qqq_pts},
        "soxx": {"label": "费城半导体 ETF (SOXX)", "unit": "USD", "frequency": "daily", "source": "Yahoo SOXX", "points": soxx_pts},
        "nvda": {"label": "英伟达 (NVDA)", "unit": "USD", "frequency": "daily", "source": "Yahoo NVDA", "points": nvda_pts},
        "smh": {"label": "半导体龙头 ETF (SMH)", "unit": "USD", "frequency": "daily", "source": "Yahoo SMH", "points": smh_pts},
        "rsp": {"label": "标普 500 等权 ETF (RSP)", "unit": "USD", "frequency": "daily", "source": "Yahoo RSP", "points": rsp_pts},
        "erp": {"label": "美股股债风险溢价 (ERP)", "unit": "%", "frequency": "daily", "source": "Multpl + SPY + FRED DGS10", "points": erp_pts},
        "sp500_pe": {"label": "标普 500 市盈率 (TTM P/E)", "unit": "x", "frequency": "daily", "source": "Multpl + SPY", "points": sp500_pe_pts},
        "household_equity_share": {"label": "美国居民股票资产配置占比", "unit": "%", "frequency": "quarterly", "source": "FRED BOGZ1FL153064486Q", "points": household_eq_pts},
        "rsp_spy_ratio": {"label": "市场广度 (RSP / SPY)", "unit": "ratio", "frequency": "daily", "source": "Yahoo RSP / SPY", "points": rsp_spy_pts},
        "m7_sp500_share": {"label": "Mag 7 占标普 500 市值比例", "unit": "%", "frequency": "daily", "source": "Yahoo M7 / SPY Baseline", "points": m7_share_pts},
        "soxx_spy_ratio": {"label": "半导体相对强弱 (SOXX / SPY)", "unit": "ratio", "frequency": "daily", "source": "Yahoo SOXX / SPY", "points": soxx_spy_pts},
        "nvda_qqq_ratio": {"label": "AI 龙头相对强弱 (NVDA / QQQ)", "unit": "ratio", "frequency": "daily", "source": "Yahoo NVDA / QQQ", "points": nvda_qqq_pts},
    }

    gold_history: dict[str, dict[str, Any]] = {
        "gld": {"label": "黄金 ETF (GLD)", "unit": "USD", "frequency": "daily", "source": "Yahoo GLD", "points": gld_pts},
        "tlt": {"label": "20Y+ 长债 ETF (TLT)", "unit": "USD", "frequency": "daily", "source": "Yahoo TLT", "points": tlt_pts},
        "tips_10y": {"label": "10 年期实际利率 (TIPS)", "unit": "%", "frequency": "daily", "source": "FRED DFII10", "points": tips_10y_pts},
        "breakeven_10y": {"label": "10 年期通胀预期 (Breakeven)", "unit": "%", "frequency": "daily", "source": "FRED T10YIE", "points": breakeven_10y_pts},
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

    # Build lightweight point maps for scoring helpers
    macro_pts_map = {k: v["points"] for k, v in macro_history.items()}
    equities_pts_map = {k: v["points"] for k, v in equities_history.items()}
    gold_pts_map = {k: v["points"] for k, v in gold_history.items()}
    crypto_pts_map = {k: v["points"] for k, v in crypto_history.items()}

    equities_trend = compute_equities_trend(equities_pts_map)
    mstz_panel = compute_mstz_panel(crypto_pts_map, mstr_baseline, config)

    crypto_extra = {
        "btc_dominance": btc_dominance,
        "fear_greed_value": int(round(fng_pts[-1][1])) if fng_pts else None,
        "fear_greed_label": fng_label or "N/A",
        "stablecoin_30d_change_usd_b": stablecoin_30d_change_usd_b,
    }

    matrix = compute_matrix(
        equities_pts_map,
        gold_pts_map,
        crypto_pts_map,
        equities_trend,
        mstz_panel,
        crypto_extra,
    )

    dgs2_latest = float(us2y_pts[-1][1]) if us2y_pts else None
    dff_latest = float(dff_pts[-1][1]) if dff_pts else None
    spread_2y_dff = round(dgs2_latest - dff_latest, 2) if (dgs2_latest is not None and dff_latest is not None) else None

    fomc = {
        "source": "Polymarket Gamma API + FRED (DGS2/DFF)",
        "updated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dgs2": round(dgs2_latest, 2) if dgs2_latest is not None else None,
        "dff": round(dff_latest, 2) if dff_latest is not None else None,
        "spread_2y_dff": spread_2y_dff,
        "spread_interpretation": interpret_2y_dff_spread(spread_2y_dff),
        "meetings": fomc_meetings,
    }

    srf_summary = compute_srf_summary(srf_pts, rrp_pts, config)
    macro_extra = {
        "recessions": recession_bands,
        "srf_summary": srf_summary,
    }

    thermometer = compute_thermometer(
        macro_pts_map,
        crypto_pts_map,
        config,
        fomc=fomc,
        srf_summary=srf_summary,
        matrix=matrix,
    )

    # Build full metrics dictionary
    metric_specs: list[tuple[str, str, str, str, str, str, int | None]] = [
        # Macro
        ("net_liquidity", "macro", "美联储净流动性", "WALCL - TGA - RRP（十亿美元）", "扩张周期风险资产胜率最高，4W/13W 变化率决定总闸方向。", "10Y", 10),
        ("walcl", "macro", "美联储总资产 (WALCL)", "Fed 资产负债表总规模", "衡量基础流动性扩张/缩表节奏。", "10Y", 10),
        ("tga", "macro", "财政部一般账户 (TGA)", "美国财政部现金余额", "TGA 攀升等同抽水流动性，回落等同释放流动性。", "10Y", 10),
        ("rrp", "macro", "隔夜逆回购 (ON RRP)", "货币基金停泊美联储规模", "ON RRP 回落可缓冲 TGA 抽水与 QT 压力。", "10Y", 10),
        ("srf_daily", "macro", "纽约联储常备回购 (SRF)", "Standing Repo Facility 每日操作规模", "平时趋近 $0B；叠加 RRP 枯竭出现 >$10B/$25B 脉冲，代表银行准备金逼近红线与短端美元融资吃紧。", "All", None),
        ("hy_oas", "macro", "高收益债信用利差", "ICE BofA US High Yield OAS", "流动性危机总报警器：<3.5% 顺风，突破 4.5% 强制降杠杆。", "10Y", 10),
        ("dxy", "macro", "美元指数 (DXY)", "美元兑一篮子货币强弱", "强美元压制黄金与加密资产估值，走弱则形成流动性顺风。", "10Y", 10),
        ("vix", "macro", "VIX 波动率指数", "标普 500 隐含波动率", "衡量股权市场避险与杠杆去化压力。", "10Y", 10),
        ("us10y", "macro", "10 年期美债收益率", "全球无风险资产定价锚", "长端利率上行压制长久期科技股估值与 ERP。", "10Y", 10),
        ("us2y", "macro", "2 年期美债收益率", "政策利率路径预期锚", "通常领先美联储实际利率决议 1-2 个季度。", "10Y", 10),
        ("dff", "macro", "有效联邦基金利率", "当前隔夜政策基准利率", "与 DGS2 对比用于判断市场抢跑降息或加息幅度。", "10Y", 10),
        ("dgs2_minus_dff", "macro", "2Y 美债 - EFFR 利差", "利率市场抢跑利差", "深度负值代表债券市场抢跑定价未来降息周期。", "10Y", 10),
        ("t10y2y", "macro", "10Y - 2Y 期限利差", "美债收益率曲线斜率（含 1976 以来衰退阴影）", "由负转正陡峭化常伴随降息周期或衰退交易启动；灰色阴影为 NBER 官方美国经济衰退期。", "50Y", 50),
        ("nfci", "macro", "金融条件指数 (NFCI)", "芝加哥联储全美金融条件", "低于 0 代表整体金融条件宽松，大于 0 代表偏紧。", "10Y", 10),
        # Equities
        ("spy", "equities", "标普 500 (SPY)", "美股核心大盘趋势标杆", "结合 MA20/MA50/MA200 判断大盘多空排列。", "10Y", 10),
        ("qqq", "equities", "纳指 100 (QQQ)", "大型科技成长指数", "对美债利率与美联储净流动性高度敏感。", "10Y", 10),
        ("soxx", "equities", "半导体 (SOXX)", "AI 与硬科技产业先锋", "产业周期领涨核心标的。", "10Y", 10),
        ("nvda", "equities", "英伟达 (NVDA)", "AI 算力周期核心龙头", "观察 AI 资本开支周期是否维持右侧强势。", "10Y", 10),
        ("smh", "equities", "半导体龙头 (SMH)", "高权重半导体龙头 ETF", "与 SOXX 相互印证半导体行业动量。", "10Y", 10),
        ("rsp", "equities", "标普等权 (RSP)", "剔除巨头权重的市场广度代表", "用于与 SPY 对比评估上涨是否依赖少数巨头。", "10Y", 10),
        ("erp", "equities", "股债风险溢价 (ERP)", "100 / P/E - US 10Y 收益率", "逼近 0% 或转负提示股票相对美债缺乏超额赔率。", "10Y", 10),
        ("sp500_pe", "equities", "标普 500 市盈率", "Multpl 月度基线 + SPY 日频外推", "衡量美股绝对估值水位与历史分位。", "10Y", 10),
        ("household_equity_share", "equities", "美国居民股票配置占比", "FRED Z.1 季度金融资产结构", "90%+ 分位意味着居民部门买盘拥挤，增量边际变薄。", "30Y+", 30),
        ("rsp_spy_ratio", "equities", "市场广度 (RSP / SPY)", "等权相对市值加权强弱", "持续走低说明资金抱团大市值巨头，广度收窄。", "10Y", 10),
        ("m7_sp500_share", "equities", "Mag 7 占比", "七大科技巨头占 S&P 500 市值%", "基于流通股本基线动态校准，追踪巨头抱团极值。", "10Y", 10),
        ("soxx_spy_ratio", "equities", "SOXX / SPY 强弱比", "半导体相对标普超额收益", "站上 50 日均线且创阶段新高为明确右侧景气信号。", "10Y", 10),
        ("nvda_qqq_ratio", "equities", "NVDA / QQQ 强弱比", "AI 核心龙头相对纳指强弱", "观察 AI 主线是否继续领跑科技大盘。", "10Y", 10),
        # Gold
        ("gld", "gold", "黄金 ETF (GLD)", "现货黄金价格趋势", "结合实际利率与美元走势判断主升/震荡阶段。", "10Y", 10),
        ("tlt", "gold", "20Y+ 长债 (TLT)", "超长期美债价格", "用于与黄金比价判断避险偏好实物还是美债信用。", "10Y", 10),
        ("tips_10y", "gold", "10Y 实际利率 (TIPS)", "黄金经典宏观定价锚", "支持与 GLD 倒序叠加，识别主权信用/央行购金脱锚逻辑。", "10Y", 10),
        ("breakeven_10y", "gold", "10Y 通胀预期", "名义美债 - TIPS 隐含通胀", "区分黄金上涨源自降息预期还是再通胀/滞胀交易。", "10Y", 10),
        ("gld_tlt_ratio", "gold", "黄金 / 长债比 (GLD/TLT)", "实物黄金相对美债信用强弱", "持续走强代表市场更偏爱实物避险资产。", "10Y", 10),
        ("copper_gold_ratio", "gold", "铜金比 (Copper/Gold)", "全球经济周期温度计 (×1000)", "下行反映需求放缓利好黄金，上行代表再通胀扩张。", "10Y", 10),
        # Crypto & MSTZ
        ("btc", "crypto", "比特币 (BTC-USD)", "加密流动性总舵主", "对净流动性与全球稳定币增量最为敏感。", "10Y", 10),
        ("mstr", "crypto", "Strategy (MSTR)", "高杠杆 BTC 资产代理标的", "净资产溢价与期权/可转债结构使其弹性远超 BTC。", "10Y", 10),
        ("mstz", "crypto", "2x 做空 MSTR (MSTZ)", "每日 -2x 杠杆反向 ETF", "仅适合 MSTR/BTC 破位下行期顺势交易，忌高波横盘久拿。", "All", 10),
        ("ibit", "crypto", "现货 BTC ETF (IBIT)", "传统机构资金配置通道", "作为现货与 MSTR 相对溢价的参照锚。", "All", 10),
        ("stablecoin_mcap", "crypto", "稳定币总市值", "链上美元存量规模", "加密市场最直接的链上流动性蓄水池。", "10Y", 10),
        ("stablecoin_30d_growth", "crypto", "稳定币 30 日增速", "30D 链上净印钞斜率", "增速放缓或转负时 BTC 失去增量推力，利好 MSTZ。", "10Y", 10),
        ("mstr_mnav_basic", "crypto", "MSTR 基础 mNAV", "基础市值 / 持仓 BTC 净值", "做空赔率锚：>2.2x 回归空间大，逼近 1.0x~1.3x 赔率变差。", "All", 10),
        ("mstr_mnav_diluted", "crypto", "MSTR 稀释 mNAV", "完全稀释企业价值 / BTC 净值", "计入可转债、优先股与稀释股本后的真实溢价倍数。", "All", 10),
        ("mstr_btc_ratio", "crypto", "MSTR / BTC 强弱比", "MSTR 溢价扩张/收敛拐点 (×1000)", "跌破 MA10/MA20 为做空 MSTZ 的右侧顺势触发器。", "10Y", 10),
        ("mstr_rv20", "crypto", "MSTR 20D 实现波动率", "年化 20 日波动率 (%)", "波动率极高但无单边下跌时，2x 反向 ETF 每日再平衡损耗严重。", "10Y", 10),
        ("fear_greed", "crypto", "加密恐慌贪婪指数", "Alternative.me 市场情绪", ">80 叠加高 mNAV 观察做空窗口；<25 警惕暴力反弹轧空。", "1Y", 1),
    ]

    all_series_by_module = {
        "macro": macro_history,
        "equities": equities_history,
        "gold": gold_history,
        "crypto": crypto_history,
    }

    metrics: dict[str, Any] = {}
    for key, mod, title, subtitle, note, pct_win, lookback_y in metric_specs:
        s_obj = all_series_by_module[mod][key]
        metrics[key] = build_metric_entry(
            key=key,
            module=mod,
            title=title,
            subtitle=subtitle,
            series_obj=s_obj,
            note=note,
            percentile_window=pct_win,
            lookback_years=lookback_y,
        )

    dashboard = {
        "generated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_status": {
            "ok_sources": ok_sources,
            "warnings": warnings,
            "is_demo": bool(offline_seed),
        },
        "thermometer": thermometer,
        "matrix": matrix,
        "metrics": metrics,
        "fomc": fomc,
        "macro_extra": macro_extra,
        "equities_trend": equities_trend,
        "crypto_extra": crypto_extra,
        "mstz_panel": mstz_panel,
    }

    history_dir = output_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)

    outputs = {
        output_dir / "dashboard.json": dashboard,
        history_dir / "macro.json": macro_history,
        history_dir / "equities.json": equities_history,
        history_dir / "gold.json": gold_history,
        history_dir / "crypto.json": crypto_history,
    }
    for path, obj in outputs.items():
        with path.open("w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main() -> None:
    script_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Fetch macro liquidity & cycle dashboard data.")
    parser.add_argument("--output-dir", default="public/data", help="Output directory for JSON files (default: public/data)")
    parser.add_argument("--offline-seed", action="store_true", help="Generate deterministic synthetic data for offline testing")
    parser.add_argument("--config", default=str(script_dir / "scoring_config.json"), help="Path to scoring_config.json")
    parser.add_argument("--mstr-baseline", default=str(script_dir / "mstr_baseline.json"), help="Path to mstr_baseline.json")
    args = parser.parse_args()

    run_pipeline(
        output_dir=Path(args.output_dir),
        config_path=Path(args.config),
        baseline_path=Path(args.mstr_baseline),
        offline_seed=args.offline_seed,
    )
    print(f"Dashboard JSON written to {args.output_dir}")


if __name__ == "__main__":
    main()
