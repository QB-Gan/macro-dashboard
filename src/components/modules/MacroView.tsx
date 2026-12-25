import React, { useState } from 'react';
import {
  DashboardData,
  HistoryFile,
  LiveRefreshState,
  ModuleId,
} from '../../types/dashboard';
import { formatValue } from '../../utils/format';
import { MetricChartCard, OverlaySeriesConfig } from '../common/MetricChartCard';
import { FomcPanel } from './FomcPanel';

interface MacroViewProps {
  dashboard: DashboardData;
  histories: Partial<Record<ModuleId, HistoryFile>>;
  live: LiveRefreshState;
  isDark: boolean;
}

type NetLiqOverlayOption = 'none' | 'spy' | 'btc';

export const MacroView: React.FC<MacroViewProps> = ({
  dashboard,
  histories,
  live,
  isDark,
}) => {
  const [netLiqOverlay, setNetLiqOverlay] = useState<NetLiqOverlayOption>('spy');

  const macro = histories.macro;
  const equities = histories.equities;
  const crypto = histories.crypto;
  const m = dashboard.metrics;

  let overlayConfig: OverlaySeriesConfig | null = null;
  if (netLiqOverlay === 'spy' && equities?.spy) {
    overlayConfig = {
      name: 'SPY (右轴)',
      series: equities.spy,
      unit: '$',
      color: '#10b981',
    };
  } else if (netLiqOverlay === 'btc' && crypto?.btc) {
    overlayConfig = {
      name: 'BTC (右轴)',
      series: crypto.btc,
      unit: '$',
      color: '#f59e0b',
    };
  }

  return (
    <div className="space-y-4">
      {/* Top Grid: Net Liquidity + FOMC */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <div className="xl:col-span-7">
          <MetricChartCard
            metric={m.net_liquidity}
            series={macro?.net_liquidity}
            isDark={isDark}
            defaultExpandedMobile
            defaultTimeframe="3Y"
            lineColor="#06b6d4"
            heightClass="h-64 sm:h-72"
            overlay={overlayConfig}
            headerAction={
              <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100/80 p-0.5 dark:border-slate-700 dark:bg-slate-900">
                {(
                  [
                    { id: 'none', label: '纯净流动性' },
                    { id: 'spy', label: '+ SPY' },
                    { id: 'btc', label: '+ BTC' },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setNetLiqOverlay(opt.id)}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors ${
                      netLiqOverlay === opt.id
                        ? 'bg-white text-slate-900 shadow-sm dark:bg-cyan-500/20 dark:text-cyan-300'
                        : 'text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            }
            extraFooter={
              <div className="mt-3 grid grid-cols-3 gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-[#0e141f]">
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    联储总资产 WALCL
                  </div>
                  <div className="mt-0.5 font-mono text-xs font-bold text-slate-900 tabular-nums dark:text-white">
                    {formatValue(m.walcl?.latest_value, '$B')}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    财政部账户 TGA (-)
                  </div>
                  <div className="mt-0.5 font-mono text-xs font-bold text-slate-900 tabular-nums dark:text-white">
                    {formatValue(m.tga?.latest_value, '$B')}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    隔夜逆回购 RRP (-)
                  </div>
                  <div className="mt-0.5 font-mono text-xs font-bold text-slate-900 tabular-nums dark:text-white">
                    {formatValue(m.rrp?.latest_value, '$B')}
                  </div>
                </div>
              </div>
            }
          />
        </div>

        <div className="xl:col-span-5">
          <FomcPanel
            fomc={dashboard.fomc}
            liveMeetings={live.fomcMeetings}
            isDark={isDark}
          />
        </div>
      </div>

      {/* Micro USD Funding Plumbing Section (v2.0) */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            微观美元融资管道与银行缓冲 (Micro Plumbing)
          </h3>
          <span className="font-mono text-[11px] text-slate-400">
            直连纽约联储 Markets API + 美联储 H.4.1 / H.8 / H.15 + 美国财政部 DTS
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-6">
            <MetricChartCard
              metric={m.sofr_iorb_spread}
              series={macro?.sofr_iorb_spread}
              isDark={isDark}
              defaultExpandedMobile
              defaultTimeframe="1Y"
              lineColor="#f43f5e"
              inverseDeltaColor
              heightClass="h-60 sm:h-64"
              referenceLines={[
                { value: 0, label: '穿透 IORB 上限 (0 bp)', color: '#f43f5e' },
                { value: -5, label: '宽松基准 (-5 bp)', color: '#10b981' },
              ]}
            />
          </div>

          <div className="xl:col-span-6">
            <MetricChartCard
              metric={m.reserve_buffer}
              series={macro?.reserve_buffer}
              isDark={isDark}
              defaultExpandedMobile
              defaultTimeframe="3Y"
              lineColor="#06b6d4"
              heightClass="h-60 sm:h-64"
              referenceLines={[
                { value: 12, label: '稀缺准备金警戒线 12%', color: '#f43f5e' },
                { value: 14, label: '充裕区 14%', color: '#10b981' },
              ]}
              overlay={
                macro?.bank_cash_buffer
                  ? {
                      name: '商业银行现金缓冲 %',
                      series: macro.bank_cash_buffer,
                      unit: '%',
                      color: '#f59e0b',
                      sameAxis: true,
                    }
                  : null
              }
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          <MetricChartCard
            metric={m.tga}
            series={macro?.tga}
            isDark={isDark}
            defaultTimeframe="1Y"
            lineColor="#f59e0b"
            inverseDeltaColor
          />
          <MetricChartCard
            metric={m.bills_share}
            series={macro?.bills_share}
            isDark={isDark}
            defaultTimeframe="5Y"
            lineColor="#8b5cf6"
            inverseDeltaColor
            referenceLines={[
              { value: 20, label: 'TBAC 建议上限 20%', color: '#f59e0b' },
            ]}
          />
          <MetricChartCard
            metric={m.cp_tbill_spread}
            series={macro?.cp_tbill_spread}
            isDark={isDark}
            defaultTimeframe="3Y"
            lineColor="#0ea5e9"
            inverseDeltaColor
            referenceLines={[
              { value: 25, label: '商票摩擦警戒 25bp', color: '#f43f5e' },
            ]}
          />
        </div>
      </div>

      {/* Featured Row: 10Y-2Y Treasury Spread (50Y + NBER Recession) + NY Fed SRF Daily Repo */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <div className="xl:col-span-6">
          <MetricChartCard
            metric={m.t10y2y}
            series={macro?.t10y2y}
            isDark={isDark}
            defaultExpandedMobile
            defaultTimeframe="MAX"
            lineColor="#10b981"
            zeroSplitColors
            recessionBands={dashboard.macro_extra?.recessions ?? []}
            heightClass="h-60 sm:h-64"
            referenceLines={[{ value: 0, label: '倒挂零轴 0%', color: '#94a3b8' }]}
            headerAction={
              <span className="hidden rounded-md border border-slate-200 bg-slate-100/80 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 sm:inline-block">
                灰区 = NBER 衰退期 · 1976 至今
              </span>
            }
          />
        </div>

        <div className="xl:col-span-6">
          <MetricChartCard
            metric={m.srf_daily}
            series={macro?.srf_daily}
            isDark={isDark}
            defaultExpandedMobile
            defaultTimeframe="1Y"
            chartType="bar"
            barColorMode="stress"
            lineColor="#06b6d4"
            inverseDeltaColor
            heightClass="h-60 sm:h-64"
            referenceLines={[
              { value: 10, label: '偏紧脉冲 $10B', color: '#f59e0b' },
              { value: 25, label: '美元短端告警 $25B', color: '#f43f5e' },
            ]}
            extraFooter={
              dashboard.macro_extra?.srf_summary ? (
                <div className="mt-3 grid grid-cols-2 gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-[#0e141f] sm:grid-cols-4">
                  <div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      近 20 日峰值
                    </div>
                    <div
                      className={`mt-0.5 font-mono text-xs font-bold tabular-nums ${
                        (dashboard.macro_extra.srf_summary.peak_20d_usd_b ?? 0) >= 25
                          ? 'text-rose-500'
                          : (dashboard.macro_extra.srf_summary.peak_20d_usd_b ?? 0) >= 10
                          ? 'text-amber-500'
                          : 'text-slate-900 dark:text-white'
                      }`}
                    >
                      {formatValue(dashboard.macro_extra.srf_summary.peak_20d_usd_b, '$B')}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      90D 非零活跃
                    </div>
                    <div
                      className={`mt-0.5 font-mono text-xs font-bold tabular-nums ${
                        (dashboard.macro_extra.srf_summary.nonzero_ratio_90d_pct ?? 0) >= 6
                          ? 'text-amber-500'
                          : 'text-slate-900 dark:text-white'
                      }`}
                    >
                      {(dashboard.macro_extra.srf_summary.nonzero_ratio_90d_pct ?? 0).toFixed(1)}% ({dashboard.macro_extra.srf_summary.nonzero_days_90d ?? 0}天)
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      SOFR − IORB
                    </div>
                    <div
                      className={`mt-0.5 font-mono text-xs font-bold tabular-nums ${
                        (dashboard.macro_extra.srf_summary.sofr_iorb_bps ?? -99) >= 0
                          ? 'text-rose-500'
                          : 'text-emerald-500'
                      }`}
                    >
                      {dashboard.macro_extra.srf_summary.sofr_iorb_bps !== null &&
                      dashboard.macro_extra.srf_summary.sofr_iorb_bps !== undefined
                        ? `${dashboard.macro_extra.srf_summary.sofr_iorb_bps >= 0 ? '+' : ''}${dashboard.macro_extra.srf_summary.sofr_iorb_bps.toFixed(1)} bp`
                        : '--'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      ON RRP 缓冲垫
                    </div>
                    <div
                      className={`mt-0.5 font-mono text-xs font-bold tabular-nums ${
                        dashboard.macro_extra.srf_summary.rrp_depleted
                          ? 'text-rose-500'
                          : 'text-emerald-500'
                      }`}
                    >
                      {formatValue(dashboard.macro_extra.srf_summary.rrp_latest_usd_b, '$B')}
                      {dashboard.macro_extra.srf_summary.rrp_depleted ? ' (枯竭)' : ''}
                    </div>
                  </div>
                </div>
              ) : undefined
            }
          />
        </div>
      </div>

      {/* HY OAS + DXY + VIX */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <MetricChartCard
          metric={m.hy_oas}
          series={macro?.hy_oas}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f43f5e"
          inverseDeltaColor
          referenceLines={[
            { value: 3.5, label: '宽松边界 3.5%', color: '#f59e0b' },
            { value: 4.5, label: '危机警戒 4.5%', color: '#f43f5e' },
          ]}
        />
        <MetricChartCard
          metric={m.dxy}
          series={macro?.dxy}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#3b82f6"
          inverseDeltaColor
        />
        <MetricChartCard
          metric={m.vix}
          series={macro?.vix}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#a855f7"
          inverseDeltaColor
          referenceLines={[
            { value: 20, label: '常态 20', color: '#f59e0b' },
            { value: 30, label: '恐慌 30', color: '#f43f5e' },
          ]}
        />
      </div>

      {/* NFCI + US10Y */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <MetricChartCard
          metric={m.nfci}
          series={macro?.nfci}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#06b6d4"
          inverseDeltaColor
          referenceLines={[
            { value: 0, label: '宽松/收紧分界 0', color: '#f59e0b' },
          ]}
        />
        <MetricChartCard
          metric={m.us10y}
          series={macro?.us10y}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f59e0b"
          inverseDeltaColor
        />
      </div>
    </div>
  );
};
