import React, { useState } from 'react';
import {
  AlertOctagon,
  AlertTriangle,
  CalendarClock,
  ShieldAlert,
  TrendingDown,
} from 'lucide-react';
import { MstzPanelData } from '../../types/dashboard';
import { formatValue } from '../../utils/format';
import { TrafficBadge } from '../common/TrafficBadge';

interface MstzHeroPanelProps {
  panel: MstzPanelData;
  mnavMode: 'basic' | 'diluted';
  onChangeMnavMode: (mode: 'basic' | 'diluted') => void;
}

export const MstzHeroPanel: React.FC<MstzHeroPanelProps> = ({
  panel,
  mnavMode,
  onChangeMnavMode,
}) => {
  const [showFormula, setShowFormula] = useState(false);

  const activeMnav =
    mnavMode === 'basic' ? panel.mnav_basic : panel.mnav_diluted;
  const activeSharesM =
    mnavMode === 'basic' ? panel.basic_shares_m : panel.diluted_shares_m;
  const pct = panel.mnav_percentile ?? 0;

  const decayColors =
    panel.decay_risk_level === 'high'
      ? 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300'
      : panel.decay_risk_level === 'medium'
      ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
      : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
      {/* Top Verdict Banner */}
      <div className="flex flex-col justify-between gap-3 border-b border-slate-100 pb-4 dark:border-slate-800/80 lg:flex-row lg:items-center">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-md bg-rose-500/15 px-2 py-0.5 font-mono text-xs font-bold text-rose-600 dark:text-rose-400">
              <TrendingDown className="h-3.5 w-3.5" />
              MSTZ 2x 做空观察专窗
            </span>
            <TrafficBadge
              light={panel.short_window_light}
              label={panel.short_window_verdict}
              size="md"
              pulse
            />
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1 font-mono">
              <CalendarClock className="h-3.5 w-3.5 text-cyan-500" />
              持仓基线日期: <strong className="text-slate-700 dark:text-slate-200">{panel.holdings_as_of}</strong>
            </span>
            <span className="font-mono text-[11px]">
              来源: {panel.holdings_source}
            </span>
          </div>
        </div>

        {/* Spot Price Trio */}
        <div className="grid grid-cols-3 gap-2 sm:gap-3">
          <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 px-3 py-1.5 dark:border-slate-800 dark:bg-[#0e141f]">
            <div className="text-[10px] text-slate-500 dark:text-slate-400">MSTR 现价</div>
            <div className="font-mono text-sm font-bold text-slate-900 tabular-nums dark:text-white">
              {formatValue(panel.mstr_price, '$')}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 px-3 py-1.5 dark:border-slate-800 dark:bg-[#0e141f]">
            <div className="text-[10px] text-slate-500 dark:text-slate-400">BTC 现价</div>
            <div className="font-mono text-sm font-bold text-slate-900 tabular-nums dark:text-white">
              {formatValue(panel.btc_price, '$', 0)}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 px-3 py-1.5 dark:border-slate-800 dark:bg-[#0e141f]">
            <div className="text-[10px] text-slate-500 dark:text-slate-400">MSTZ 现价</div>
            <div className="font-mono text-sm font-bold text-rose-600 tabular-nums dark:text-rose-400">
              {formatValue(panel.mstz_price, '$')}
            </div>
          </div>
        </div>
      </div>

      {/* 3 Sub-cards: mNAV Odds Anchor / MSTR-BTC Inflection / MSTZ Trend & RV20 */}
      <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-3">
        {/* Card 1: mNAV Anchor */}
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
              MSTR mNAV 溢价锚（赔率）
            </span>
            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 dark:border-slate-700 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => onChangeMnavMode('basic')}
                className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                  mnavMode === 'basic'
                    ? 'bg-cyan-600 text-white'
                    : 'text-slate-500 dark:text-slate-400'
                }`}
              >
                简易 Basic
              </button>
              <button
                type="button"
                onClick={() => onChangeMnavMode('diluted')}
                className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                  mnavMode === 'diluted'
                    ? 'bg-cyan-600 text-white'
                    : 'text-slate-500 dark:text-slate-400'
                }`}
              >
                完全稀释 EV
              </button>
            </div>
          </div>

          <div className="mt-2.5 flex items-baseline justify-between">
            <span className="font-mono text-3xl font-extrabold text-slate-900 tabular-nums dark:text-white">
              {formatValue(activeMnav, 'x', 2)}
            </span>
            <button
              type="button"
              onClick={() => setShowFormula((v) => !v)}
              className="text-[11px] font-medium text-cyan-600 hover:underline dark:text-cyan-400"
            >
              {showFormula ? '收起参数' : '查看计算参数'}
            </button>
          </div>

          {panel.mnav_percentile !== null && (
            <div className="mt-2.5">
              <div className="mb-1 flex justify-between text-[11px] text-slate-500 dark:text-slate-400">
                <span>mNAV 历史分位</span>
                <span className="font-mono font-semibold text-slate-800 dark:text-slate-200">
                  {pct.toFixed(1)}%
                </span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-emerald-500 via-amber-400 to-rose-500"
                  style={{ width: `${Math.min(100, Math.max(3, pct))}%` }}
                />
              </div>
            </div>
          )}

          {showFormula && (
            <div className="mt-2.5 space-y-1 rounded-lg border border-slate-200 bg-white p-2 font-mono text-[10px] text-slate-600 dark:border-slate-700/80 dark:bg-slate-900 dark:text-slate-300">
              <div>BTC 持仓: {panel.holdings_btc.toLocaleString()} BTC</div>
              <div>
                {mnavMode === 'basic' ? '基本股本' : '完全稀释股本'}:{' '}
                {activeSharesM.toFixed(2)}M 股
              </div>
              <div>
                净债务+优先股:{' '}
                {mnavMode === 'diluted'
                  ? `$${panel.net_debt_pref_usd_b.toFixed(2)}B`
                  : '未计入 (Basic 口径)'}
              </div>
            </div>
          )}
        </div>

        {/* Card 2: MSTR / BTC Relative Strength Inflection */}
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
              MSTR / BTC 溢价拐点（右侧触发）
            </span>
            <TrafficBadge
              light={panel.mstr_btc_light}
              label={panel.mstr_btc_inflection}
            />
          </div>

          <div className="mt-2.5 font-mono text-2xl font-bold text-slate-900 tabular-nums dark:text-white">
            {formatValue(panel.mstr_btc_ratio, '', 5)}
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs tabular-nums">
            <div className="rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] text-slate-400">MA10 均线</div>
              <div className="font-semibold text-slate-800 dark:text-slate-200">
                {formatValue(panel.mstr_btc_ma10, '', 5)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[10px] text-slate-400">MA20 均线</div>
              <div className="font-semibold text-slate-800 dark:text-slate-200">
                {formatValue(panel.mstr_btc_ma20, '', 5)}
              </div>
            </div>
          </div>

          <p className="mt-2 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
            当 MSTR/BTC 跌破 MA10 与 MA20 且无法收复时，代表溢价收敛启动，做空胜率显著高于左侧摸顶。
          </p>
        </div>

        {/* Card 3: MSTZ Trend & RV20 */}
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
              MSTZ 趋势与 MSTR 20D 实现波动率
            </span>
            <span className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
              {panel.mstz_trend_label}
            </span>
          </div>

          <div className="mt-2.5 flex items-baseline justify-between">
            <div>
              <div className="text-[10px] text-slate-400">MSTR 20D 年化波动率</div>
              <div className="font-mono text-2xl font-bold text-amber-600 tabular-nums dark:text-amber-400">
                {formatValue(panel.mstr_rv20_pct, '%', 1)}
              </div>
            </div>
            <div className="text-right font-mono text-[11px] text-slate-500 dark:text-slate-400">
              <div>MA10: {formatValue(panel.mstz_ma10, '$')}</div>
              <div>MA20: {formatValue(panel.mstz_ma20, '$')}</div>
              <div>MA50: {formatValue(panel.mstz_ma50, '$')}</div>
            </div>
          </div>

          <p className="mt-2 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
            2x 每日再平衡反向 ETF 数学损耗正比于标的方差（σ²）；高 RV 震荡市严控持仓周期。
          </p>
        </div>
      </div>

      {/* High-contrast 2x Inverse ETF Decay Warning Banner */}
      <div
        className={`mt-4 flex items-start gap-2.5 rounded-xl border p-3 text-xs ${decayColors}`}
      >
        {panel.decay_risk_level === 'high' ? (
          <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0" />
        ) : panel.decay_risk_level === 'medium' ? (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        ) : (
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        )}
        <div>
          <span className="font-bold">
            2x 反向 ETF 波动损耗预警（
            {panel.decay_risk_level === 'high'
              ? '高损耗 · 忌久拿'
              : panel.decay_risk_level === 'medium'
              ? '中度损耗 · 快进快出'
              : '低损耗环境'}
            ）：
          </span>
          <span className="leading-relaxed">{panel.decay_warning}</span>
        </div>
      </div>
    </section>
  );
};
