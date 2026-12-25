#!/usr/bin/env python3
"""Daily pre-market / post-market briefing generator.

Synthesizes the Macro+Micro Liquidity Thermometer (this repo) and the
Right-Side TA terminal (sibling repo ``right-side-ta``) into one dated
Markdown digest.

Privacy: this file contains NO personal positions or balances. Personal
positions / stops are read at runtime from an OPTIONAL local JSON file
(default ``investment-kb/portfolio/watchlist.json``, which is gitignored).

Usage:
    python3 scripts/daily_briefing.py               # use current snapshots
    python3 scripts/daily_briefing.py --refresh     # re-run both ETLs first
    python3 scripts/daily_briefing.py --stdout      # print, don't write

Pure Python 3 stdlib.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, date, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TA_ROOT = ROOT.parent / "right-side-ta"
DEFAULT_MACRO = ROOT / "public" / "data" / "dashboard.json"
DEFAULT_TA = TA_ROOT / "public" / "data" / "dashboard.json"
DEFAULT_WATCH = ROOT / "investment-kb" / "portfolio" / "watchlist.json"
DEFAULT_OUT_DIR = ROOT / "investment-kb" / "briefings"

LIGHT_ICON = {"green": "🟢", "yellow": "🟡", "orange": "🟠", "red": "🔴"}


# --------------------------------------------------------------------------- utils
def load_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[warn] cannot load {path}: {exc}", file=sys.stderr)
        return None


def fnum(v, nd=2, suffix=""):
    if v is None:
        return "—"
    try:
        return f"{float(v):,.{nd}f}{suffix}"
    except (TypeError, ValueError):
        return str(v)


def money(v, nd=2):
    # backticks so the literal $ never triggers KaTeX in rendered markdown
    if v is None:
        return "—"
    sign = "-" if v < 0 else ""
    return f"`{sign}${abs(v):,.{nd}f}`"


def run_refresh() -> list[str]:
    notes = []
    for script in (ROOT / "scripts" / "fetch_data.py", TA_ROOT / "scripts" / "fetch_data.py"):
        if not script.exists():
            notes.append(f"skip refresh: {script} missing")
            continue
        try:
            proc = subprocess.run(
                [sys.executable, str(script)], cwd=str(script.parent.parent),
                capture_output=True, text=True, timeout=900,
            )
            status = "ok" if proc.returncode == 0 else f"exit {proc.returncode}"
            notes.append(f"refresh {script.parent.parent.name}: {status}")
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
                notes.extend(f"  {line}" for line in tail)
        except subprocess.TimeoutExpired:
            notes.append(f"refresh {script.parent.parent.name}: timeout")
    return notes


# --------------------------------------------------------------------------- alerts
def metric_val(macro: dict, key: str):
    m = (macro.get("metrics") or {}).get(key) or {}
    return m.get("latest_value")


def plumbing_alerts(macro: dict) -> list[tuple[str, str]]:
    """Return list of (level, message). level in {"🔴", "🟡", "🟢"}."""
    out: list[tuple[str, str]] = []
    srf = (macro.get("macro_extra") or {}).get("srf_summary") or {}
    lens = macro.get("liquidity_lens") or {}
    structure = lens.get("structure") or {}

    sofr_iorb = srf.get("sofr_iorb_bps", structure.get("sofr_iorb_bps"))
    if sofr_iorb is not None:
        if sofr_iorb >= 5:
            out.append(("🔴", f"SOFR−IORB = {sofr_iorb:+.1f}bp ≥ 5bp：回购融资明显穿顶，准备金稀缺"))
        elif sofr_iorb >= 0:
            out.append(("🟡", f"SOFR−IORB = {sofr_iorb:+.1f}bp ≥ 0：担保融资成本已高于准备金利率"))
        else:
            out.append(("🟢", f"SOFR−IORB = {sofr_iorb:+.1f}bp < 0：回购管道顺畅"))

    rb = srf.get("reserve_buffer_pct")
    if rb is not None:
        lvl = "🔴" if rb < 11.5 else ("🟡" if rb < 12.5 else "🟢")
        out.append((lvl, f"准备金/银行资产缓冲 = {rb:.2f}%（< 12% 视为偏薄，< 11% 接近 2019 年回购危机水位）"))

    peak20 = srf.get("peak_20d_usd_b")
    if peak20 is not None:
        lvl = "🔴" if peak20 >= 25 else ("🟡" if peak20 >= 10 else "🟢")
        out.append((lvl, f"SRF 20 日峰值 = ${peak20:,.1f}B · 90 日非零占比 {fnum(srf.get('nonzero_ratio_90d_pct'), 1)}%"))

    rrp = srf.get("rrp_latest_usd_b")
    if rrp is not None:
        lvl = "🔴" if rrp < 50 else ("🟡" if rrp < 200 else "🟢")
        out.append((lvl, f"ON RRP = ${rrp:,.2f}B（< $50B = 缓冲耗尽；存量枯竭≠宽松）"))

    hy = metric_val(macro, "hy_oas")
    if hy is not None:
        lvl = "🔴" if hy >= 4.0 else ("🟡" if hy >= 3.5 else "🟢")
        pct = ((macro.get("metrics") or {}).get("hy_oas") or {}).get("percentile")
        out.append((lvl, f"HY OAS = {hy:.2f}%（5Y 分位 {fnum(pct, 0)}%；≥ 4.0% 信用压力显性化）"))
    return out


def regime_flip(macro: dict, out_dir: Path, today: str) -> str | None:
    """Compare with the most recent previous briefing's recorded light."""
    th = macro.get("thermometer") or {}
    light = th.get("light")
    if not out_dir.exists() or not light:
        return None
    prev = sorted(p for p in out_dir.glob("*.md") if p.stem < today)
    if not prev:
        return None
    try:
        text = prev[-1].read_text(encoding="utf-8")
    except OSError:
        return None
    marker = "<!-- light:"
    if marker in text:
        prev_light = text.split(marker, 1)[1].split("-->", 1)[0].strip()
        if prev_light and prev_light != light:
            return f"⚠️ 温度计档位切换：{prev_light} → {light}（对比 {prev[-1].stem}）"
    return None


# --------------------------------------------------------------------------- sections
def section_macro(macro: dict) -> list[str]:
    th = macro.get("thermometer") or {}
    light = th.get("light", "?")
    icon = LIGHT_ICON.get(light, "⚪")
    lines = [
        "## 一、宏观 + 微观流动性温度计 v2.0",
        "",
        f"**{icon} {fnum(th.get('score'), 1)} / 100 · {th.get('regime_label', '—')}**"
        f"（基础 {fnum(th.get('base_score'), 1)} − 叠加扣分 {fnum(th.get('penalty_total'), 1)}；"
        f"5D {fnum(th.get('score_change_5d'), 1)} / 20D {fnum(th.get('score_change_20d'), 1)} · {th.get('momentum_label', '')}）",
        "",
    ]
    if th.get("capped_by_guardrail"):
        lines += [f"> 结构性紧缩护栏触发：{th.get('guardrail_reason')}", ""]
    lines += ["| 支柱 | 得分 | 信号 | 读数 |", "| :--- | ---: | :---: | :--- |"]
    for c in th.get("components") or []:
        lines.append(
            f"| {c.get('name')} | {fnum(c.get('score'), 1)} | {LIGHT_ICON.get(c.get('signal'), '⚪')} | {c.get('value_display', '')} |"
        )
    adjs = [a for a in th.get("adjustments") or [] if a.get("active")]
    if adjs:
        lines += ["", "**叠加扣分：** " + "；".join(f"{a['name']} −{fnum(a.get('penalty'), 1)}" for a in adjs)]
    drivers = th.get("top_drivers") or []
    if drivers:
        lines += ["", "**Top Drivers：** " + " · ".join(
            f"{d.get('name')} {d.get('value_display')}（5Y {fnum(d.get('percentile_5y'), 0)}%）" for d in drivers[:4]
        )]
    syn = (macro.get("liquidity_lens") or {}).get("synthesis") or {}
    if syn:
        lines += ["", f"**Q/P/S 合成矩阵：** {syn.get('cell_label', '—')}"]
    if th.get("regime_advice"):
        lines += ["", f"> {th['regime_advice']}"]
    return lines


def section_alerts(macro: dict, flip: str | None) -> list[str]:
    lines = ["", "## 二、微观管道警报", ""]
    if flip:
        lines += [f"- {flip}"]
    for lvl, msg in plumbing_alerts(macro):
        lines.append(f"- {lvl} {msg}")
    ds = macro.get("data_status") or {}
    stale = ds.get("stale_sources") or []
    if stale:
        lines.append(f"- ⚪ 数据沿用快照（stale）：{', '.join(stale)}")
    return lines


def section_ta(ta: dict) -> list[str]:
    lines = ["", "## 三、右侧技术面信号", ""]
    tickers = ta.get("tickers") or {}
    order = ta.get("primaryOrder") or list(tickers.keys())
    lines += ["| 标的 | 收盘 | 1D | 周/日趋势 | 信号 | 压力 / 支撑 | 失效线 |", "| :--- | ---: | ---: | :--- | :--- | :--- | :--- |"]
    for tid in order:
        t = tickers.get(tid)
        if not t:
            continue
        kl = t.get("keyLevels") or {}
        inv = (t.get("invalidationLine") or {}).get("price")
        lines.append(
            f"| `{t.get('symbol')}` | {fnum(t.get('price'))} | {fnum(t.get('change1dPct'), 2, '%')} | "
            f"{t.get('weeklyTrend', '?')} / {t.get('dailyTrend', '?')} | {t.get('signalLabel', '')} | "
            f"{fnum(kl.get('resistance'))} / {fnum(kl.get('support'))} | {fnum(inv)} |"
        )
    for tid in order:
        t = tickers.get(tid)
        if t and t.get("forbiddenAction"):
            lines.append(f"- `{t.get('symbol')}` 禁忌：{t['forbiddenAction']}")
    return lines


def ta_price(ta: dict, symbol: str):
    for t in (ta.get("tickers") or {}).values():
        if str(t.get("symbol", "")).upper() == symbol.upper():
            return t.get("price")
    return None


def _to_tencent_code(sym: str) -> str | None:
    s = sym.strip().upper()
    if s.endswith(".SS"):
        return "sh" + s[:-3]
    if s.endswith(".SZ"):
        return "sz" + s[:-3]
    if s.endswith(".HK"):
        code = s[:-3].zfill(5)
        return "hk" + code
    return None


def fetch_tencent_spot(symbols: list[str]) -> dict[str, dict]:
    """Fetch latest A/HK spot close prices from Tencent HQ (pure stdlib, fast fallback/overlay)."""
    code_map = {}
    for sym in symbols:
        tc = _to_tencent_code(sym)
        if tc:
            code_map[tc] = sym
    if not code_map:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(code_map.keys())
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    out: dict[str, dict] = {}
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("gbk", errors="ignore")
        for line in raw.splitlines():
            if "~" not in line or "v_" not in line:
                continue
            key = line.split("=", 1)[0].split("v_", 1)[-1].strip()
            sym = code_map.get(key)
            if not sym:
                continue
            parts = line.split("~")
            if len(parts) < 33:
                continue
            try:
                px = float(parts[3])
                prev = float(parts[4]) if parts[4] else None
                chg_pct = float(parts[32]) if parts[32] else None
                if px > 0:
                    t_raw = parts[30] if len(parts) > 30 else ""
                    # Normalize YYYYMMDD... or YYYY/MM/DD...
                    dt_str = None
                    digits = "".join(ch for ch in t_raw if ch.isdigit())
                    if len(digits) >= 8:
                        dt_str = f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}"
                    out[sym] = {"price": px, "prev": prev, "chg_pct": chg_pct, "date": dt_str}
            except ValueError:
                continue
    except Exception as exc:
        print(f"[warn] tencent spot fetch failed: {exc}", file=sys.stderr)
    return out


def fetch_cn_hk_history(symbols: list[str]) -> dict[str, dict]:
    """Fetch ~90 trading days of daily closes (Yahoo Finance) overlaid with Tencent latest close.

    Returns {symbol: {"price": float, "chg_pct": float|None, "closes": list[float],
                      "dates": list[str], "ma20": float|None, "ma60": float|None}}.
    """
    unique = sorted(set(symbols))
    if not unique:
        return {}
    spot = fetch_tencent_spot(unique)
    out: dict[str, dict] = {}
    for sym in unique:
        rows: list[tuple[str, float]] = []
        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/"
            f"{urllib.parse.quote(sym)}?range=6mo&interval=1d"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read())
            res = (data.get("chart") or {}).get("result", [None])[0]
            if res:
                tz_off = res.get("meta", {}).get("gmtoffset", 28800)
                ts = res.get("timestamp") or []
                closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
                dedup: dict[str, float] = {}
                for i, t in enumerate(ts):
                    if i < len(closes) and closes[i] is not None:
                        dt = datetime.fromtimestamp(t + tz_off, timezone.utc).strftime("%Y-%m-%d")
                        dedup[dt] = float(closes[i])
                rows = sorted(dedup.items())
        except Exception as exc:
            print(f"[warn] yahoo history fetch failed for {sym}: {exc}", file=sys.stderr)

        sp = spot.get(sym)
        if sp:
            sp_dt = sp.get("date")
            if rows and sp_dt and sp_dt > rows[-1][0]:
                rows.append((sp_dt, sp["price"]))
            elif rows and sp_dt and sp_dt == rows[-1][0]:
                rows[-1] = (sp_dt, sp["price"])
            elif not rows and sp_dt:
                rows.append((sp_dt, sp["price"]))

        if not rows:
            continue
        dates = [r[0] for r in rows]
        closes = [r[1] for r in rows]
        px = sp["price"] if sp else closes[-1]
        chg_pct = sp.get("chg_pct") if sp else (
            (closes[-1] / closes[-2] - 1) * 100 if len(closes) >= 2 and closes[-2] else None
        )
        out[sym] = {
            "price": px,
            "date": dates[-1],
            "chg_pct": chg_pct,
            "dates": dates,
            "closes": closes,
            "ma20": sum(closes[-20:]) / 20 if len(closes) >= 20 else None,
            "ma60": sum(closes[-60:]) / 60 if len(closes) >= 60 else None,
        }
    return out


def _consecutive_breach_days(closes: list[float], direction: str, level: float) -> int:
    """Count trailing consecutive daily closes breaching level."""
    cnt = 0
    for c in reversed(closes):
        hit = (direction == "below" and c <= level) or (direction == "above" and c >= level)
        if hit:
            cnt += 1
        else:
            break
    return cnt


def section_cn_hk(watch: dict, today: date) -> list[str]:
    positions = watch.get("cn_hk_positions") or []
    triggers = watch.get("cn_hk_triggers") or []
    if not positions and not triggers:
        return []

    syms = [p["symbol"] for p in positions if p.get("symbol")] + [
        t["symbol"] for t in triggers if t.get("symbol")
    ]
    market = fetch_cn_hk_history(syms)
    lines = ["", "## 四-B、A 股 / 港股持仓与策略触发监控（本地私有 watchlist）", ""]

    if positions:
        lines += [
            "| 标的 | 数量 | 成本 | 最新 | 当日 | 浮盈亏 | 止损/条件 | 策略备注 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | :--- | :--- |",
        ]
        tot_mv_cny = 0.0
        tot_pnl_cny = 0.0
        for p in positions:
            sym = p.get("symbol", "")
            name = p.get("name", sym)
            qty = float(p.get("qty", 0))
            cost = p.get("cost")
            cur = p.get("currency", "CNY")
            m = market.get(sym) or {}
            px = m.get("price")
            chg = m.get("chg_pct")
            pnl = (px - cost) * qty if (px is not None and cost is not None) else None
            if cur == "CNY" and px is not None:
                tot_mv_cny += px * qty
                if pnl is not None:
                    tot_pnl_cny += pnl
            stop = p.get("stop")
            stop_days = p.get("stop_consecutive_days")
            if stop is not None:
                stop_str = f"`{stop:.2f}`"
                if stop_days:
                    br = _consecutive_breach_days(m.get("closes") or [], "below", float(stop))
                    stop_str += f" ({br}/{stop_days}日)"
                    if br >= stop_days:
                        stop_str = "🚨 " + stop_str
                    elif br > 0:
                        stop_str = "⚠️ " + stop_str
            else:
                stop_str = "—"
            pnl_s = f"{pnl:+,.0f} {cur}" if pnl is not None else "—"
            chg_s = f"{chg:+.2f}%" if chg is not None else "—"
            lines.append(
                f"| {name} (`{sym}`) | {qty:g} | {fnum(cost, 3)} | {fnum(px, 2)} | {chg_s} | {pnl_s} | {stop_str} | {p.get('note', '')} |"
            )
        if tot_mv_cny > 0:
            lines += ["", f"- A 股持仓最新市值：`{tot_mv_cny:,.0f} CNY` · 累计浮盈亏：`{tot_pnl_cny:+,.0f} CNY`"]

    if triggers:
        lines += ["", "**A 股 / 港股策略触发位监控：**"]
        for tr in triggers:
            sym = tr.get("symbol", "")
            name = tr.get("name", sym)
            direction = tr.get("direction", "")
            m = market.get(sym) or {}
            px = m.get("price")
            closes = m.get("closes") or []
            if direction in ("above_ma", "below_ma"):
                period = int(tr.get("ma_period", 20))
                ma_val = m.get(f"ma{period}") or (
                    sum(closes[-period:]) / period if len(closes) >= period else None
                )
                if px is None or ma_val is None:
                    state = "无数据"
                else:
                    dist = (px - ma_val) / ma_val * 100
                    hit = (direction == "above_ma" and px >= ma_val) or (direction == "below_ma" and px <= ma_val)
                    tag = "🎯 已触发" if hit else "未触发"
                    state = f"{tag}（现价 {fnum(px, 3)} vs MA{period} {fnum(ma_val, 3)}，偏离 {dist:+.2f}%）"
                lines.append(f"- {name} (`{sym}`) {direction}(MA{period})：{tr.get('note', '')} → {state}")
            else:
                lvl = tr.get("level")
                req_days = int(tr.get("consecutive_days", 1))
                if px is None or lvl is None:
                    state = "无价格"
                else:
                    dist = (px - float(lvl)) / float(lvl) * 100
                    br = _consecutive_breach_days(closes, direction, float(lvl))
                    if req_days > 1:
                        if br >= req_days:
                            tag = f"🚨 已确认触发（连续 {br}/{req_days} 日）"
                        elif br > 0:
                            tag = f"⚠️ 警戒中（已连续 {br}/{req_days} 日）"
                        else:
                            tag = f"未触发（0/{req_days} 日）"
                    else:
                        tag = "🎯 已触发" if br >= 1 else "未触发"
                    state = f"{tag}（现价 {fnum(px, 2)}，距触发位 {dist:+.2f}%）"
                lines.append(f"- {name} (`{sym}`) {direction} {fnum(lvl, 2)}：{tr.get('note', '')} → {state}")

    if watch.get("reverse_repo_reminder"):
        wd = today.weekday()  # 0=Mon .. 3=Thu .. 4=Fri
        if wd == 3:
            lines.append("- 💰 **周四逆回购提醒**：A 股闲置资金今日做 1 天期（`GC001`/`R-001`）可自动吃满周五+周末 3 天利息。")
        elif wd < 5:
            lines.append("- 💰 逆回购日常提示：A 股闲置资金每个交易日滚 1 天期（`GC001`/`R-001`），可无缝覆盖所有周末与法定长假。")
    return lines


def section_portfolio(watch: dict, ta: dict, macro: dict, today: date) -> list[str]:
    lines = ["", "## 四、持仓与触发位检查（本地私有 watchlist）", ""]
    equity = watch.get("net_equity_usd")
    positions = watch.get("positions") or []
    metrics = macro.get("metrics") or {}

    live_cache: dict[str, float | None] = {}

    def live_price(sym):
        key = str(sym).upper()
        if key in live_cache:
            return live_cache[key]
        p = ta_price(ta, sym)
        if p is None:
            m = metrics.get(sym.lower()) or {}
            p = m.get("latest_value")
        if p is None:
            url = (
                f"https://query1.finance.yahoo.com/v8/finance/chart/"
                f"{urllib.parse.quote(sym)}?range=5d&interval=1d"
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    d = json.loads(resp.read())
                res = (d.get("chart") or {}).get("result", [None])[0]
                if res:
                    closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
                    valid = [float(c) for c in closes if c is not None]
                    p = valid[-1] if valid else (res.get("meta") or {}).get("regularMarketPrice")
            except Exception:
                p = None
        live_cache[key] = p
        return p

    if positions:
        lines += ["| 标的 | 数量 | 成本 | 最新 | 浮盈亏 | 止损 | 距止损 | 成本止损风险 |",
                  "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for p in positions:
        sym = p.get("symbol")
        qty = float(p.get("qty", 0))
        cost = p.get("cost")
        px = live_price(sym) if p.get("price_override") is None else p["price_override"]
        stop = p.get("stop")
        pnl = (px - cost) * qty if (px is not None and cost is not None) else None
        dist = entry_risk = None
        if px is not None and stop is not None:
            dist = (stop - px) / px * 100
        if cost is not None and stop is not None:
            # For shorts (qty < 0), adverse stop is stop > cost; for longs (qty > 0), stop < cost
            adverse = (stop - cost) if qty < 0 else (cost - stop)
            entry_risk = max(0.0, adverse * abs(qty))
        risk_pct = f"{entry_risk / equity * 100:.2f}%" if (entry_risk is not None and equity) else "—"
        lines.append(
            f"| `{sym}` | {qty:g} | {fnum(cost, 3)} | {fnum(px)} | {money(pnl, 0) if pnl is not None else '—'} | "
            f"{fnum(stop)} | {fnum(dist, 2, '%')} | {risk_pct} |"
        )
        if equity and entry_risk is not None and entry_risk / equity > 0.03:
            lines.append(f"| ⚠️ | 成本止损风险 {entry_risk / equity * 100:.2f}% 超过 3% 单笔上限，检查仓位 | | | | | | |")

    triggers = watch.get("triggers") or []
    if triggers:
        lines += ["", "**触发位：**"]
        for tr in triggers:
            sym = tr.get("symbol")
            px = live_price(sym)
            lvl = tr.get("level")
            if px is None or lvl is None:
                state = "无价格"
            else:
                d = (px - lvl) / lvl * 100
                hit = (tr.get("direction") == "above" and px >= lvl) or (tr.get("direction") == "below" and px <= lvl)
                state = ("🎯 已触发" if hit else "未触发") + f"（现价 {fnum(px)}，距离 {d:+.2f}%）"
            lines.append(f"- `{sym}` {tr.get('direction')} {fnum(lvl)}：{tr.get('note', '')} → {state}")

    lookahead = int(watch.get("event_lookahead_days", 21))
    events = watch.get("events") or []
    upcoming = []
    for ev in events:
        try:
            d = date.fromisoformat(ev.get("date"))
        except (TypeError, ValueError):
            continue
        delta = (d - today).days
        if -1 <= delta <= lookahead:
            upcoming.append((delta, d, ev.get("note", "")))
    if upcoming:
        lines += ["", f"**事件日历（≤ {lookahead} 天）：**"]
        for delta, d, note in sorted(upcoming):
            tag = "今天" if delta == 0 else ("昨天" if delta < 0 else f"T−{delta}")
            lines.append(f"- {d.isoformat()}（{tag}）：{note}")

    for g in watch.get("guardrails") or []:
        lines.append(f"- 🛡️ {g}")
    return lines


# --------------------------------------------------------------------------- main
def build(macro, ta, watch, out_dir: Path, today: date, refresh_notes) -> str:
    now_local = datetime.now(timezone(timedelta(hours=8)))
    lines = [
        f"# 每日美股宏观与持仓简报 · {today.isoformat()}",
        "",
        f"- 生成时间：{now_local:%Y-%m-%d %H:%M} (UTC+8)",
        f"- 宏观数据：{(macro or {}).get('generated_at', '—')} · 技术面数据：{(ta or {}).get('generatedAt', '—')}",
    ]
    for n in refresh_notes:
        lines.append(f"- {n}")
    lines.append("")
    if macro:
        lines += section_macro(macro)
        lines += section_alerts(macro, regime_flip(macro, out_dir, today.isoformat()))
    else:
        lines += ["## 一、宏观流动性", "", "⚠️ 宏观快照缺失，请运行 `--refresh`。"]
    if ta:
        lines += section_ta(ta)
    if watch:
        lines += section_portfolio(watch, ta or {}, macro or {}, today)
        lines += section_cn_hk(watch, today)
    lines += [
        "",
        "## 五、今日纪律清单",
        "",
        "- 以损定仓：单笔 2%–3%，月度 ≤ 10%，止损只紧不松。",
        "- 单票入场前核对财报 / FOMC / CPI 日期（创作者常忽略事件风险）。",
        "- 卖空冻结资金不得计入可用现金；BOXX/SGOV 只用自有闲钱。",
        "- 防御股 ≤ 20%；警惕回本执念与砍仓后 FOMO。",
        "",
        f"<!-- light:{((macro or {}).get('thermometer') or {}).get('light', '')} -->",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-run both fetch_data.py ETLs first")
    ap.add_argument("--macro-json", type=Path, default=DEFAULT_MACRO)
    ap.add_argument("--ta-json", type=Path, default=DEFAULT_TA)
    ap.add_argument("--watchlist", type=Path, default=DEFAULT_WATCH, help="optional private positions/triggers JSON")
    ap.add_argument("--output", type=Path, default=None)
    ap.add_argument("--date", type=str, default=None, help="override briefing date YYYY-MM-DD")
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args(argv)

    notes = run_refresh() if args.refresh else []
    macro = load_json(args.macro_json)
    ta = load_json(args.ta_json)
    watch = load_json(args.watchlist) if args.watchlist and args.watchlist.exists() else None
    today = date.fromisoformat(args.date) if args.date else datetime.now(timezone(timedelta(hours=8))).date()
    out = args.output or (DEFAULT_OUT_DIR / f"{today.isoformat()}.md")

    text = build(macro, ta, watch, out.parent, today, notes)
    if args.stdout:
        print(text)
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"briefing written: {out}")
    return 0 if macro else 1


if __name__ == "__main__":
    sys.exit(main())
