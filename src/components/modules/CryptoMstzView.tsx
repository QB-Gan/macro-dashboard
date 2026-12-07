import React, { useState } from 'react';
import {
  DashboardData,
  HistoryFile,
  LiveRefreshState,
  ModuleId,
} from '../../types/dashboard';
import { formatValue } from '../../utils/format';
import { MetricChartCard } from '../common/MetricChartCard';
import { MstzHeroPanel } from './MstzHeroPanel';

interface CryptoMstzViewProps {
  dashboard: DashboardData;
  histories: Partial<Record<ModuleId, HistoryFile>>;
  live: LiveRefreshState;
  isDark: boolean;
}

export const CryptoMstzView: React.FC<CryptoMstzViewProps> = ({
  dashboard,
  histories,
  live,
  isDark,
}) => {
  const [mnavMode, setMnavMode] = useState<'basic' | 'diluted'>('basic');

  const crypto = histories.crypto;
  const m = dashboard.metrics;

  const btcDom = live.btcDominance ?? dashboard.crypto_extra.btc_dominance;
  const fgVal = live.fearGreedValue ?? dashboard.crypto_extra.fear_greed_value;
  const fgLabel = live.fearGreedLabel ?? dashboard.crypto_extra.fear_greed_label;
  const stable30dUsdB =
    live.stablecoin30dChangeUsdB ??
    dashboard.crypto_extra.stablecoin_30d_change_usd_b;

  const primaryMnavMetric =
    mnavMode === 'basic' ? m.mstr_mnav_basic : m.mstr_mnav_diluted;
  const primaryMnavSeries =
    mnavMode === 'basic' ? crypto?.mstr_mnav_basic : crypto?.mstr_mnav_diluted;
  const secondaryMnavSeries =
    mnavMode === 'basic' ? crypto?.mstr_mnav_diluted : crypto?.mstr_mnav_basic;

  return (
    <div className="space-y-4">
      {/* Dedicated MSTZ Hero Panel */}
      <MstzHeroPanel
        panel={dashboard.mstz_panel}
        mnavMode={mnavMode}
        onChangeMnavMode={setMnavMode}
      />

      {/* Stablecoins: Total Mcap & 30D Growth */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricChartCard
          metric={m.stablecoin_mcap}
          series={crypto?.stablecoin_mcap}
          isDark={isDark}
          defaultExpandedMobile
          defaultTimeframe="3Y"
          lineColor="#10b981"
          liveBadgeValue={live.stablecoinMcapUsdB}
          liveBadgeLabel={
            stable30dUsdB !== null
              ? `(30D ${stable30dUsdB >= 0 ? '+' : ''}${stable30dUsdB.toFixed(1)}B)`
              : undefined
          }
          extraFooter={
            stable30dUsdB !== null && (
              <div className="mt-2.5 flex items-center justify-between rounded-lg bg-slate-100/80 px-3 py-1.5 text-xs dark:bg-slate-900/70">
                <span className="text-slate-500 dark:text-slate-400">
                  稳定币近 30 日净增减额
                </span>
                <span
                  className={`font-mono font-bold tabular-nums ${
                    stable30dUsdB >= 0
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-rose-600 dark:text-rose-400'
                  }`}
                >
                  {stable30dUsdB >= 0 ? '+' : ''}
                  {stable30dUsdB.toFixed(2)}B USD
                </span>
              </div>
            )
          }
        />

        <MetricChartCard
          metric={m.stablecoin_30d_growth}
          series={crypto?.stablecoin_30d_growth}
          isDark={isDark}
          defaultTimeframe="3Y"
          chartType="bar"
          lineColor="#10b981"
          liveBadgeValue={live.stablecoin30dGrowthPct}
          referenceLines={[
            { value: 0, label: '资金净流入/流出分界 0%', color: '#94a3b8' },
          ]}
        />
      </div>

      {/* MSTR mNAV History & MSTR/BTC Ratio with MA10/MA20 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricChartCard
          metric={primaryMnavMetric}
          series={primaryMnavSeries}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f43f5e"
          inverseDeltaColor
          overlay={
            secondaryMnavSeries
              ? {
                  name:
                    mnavMode === 'basic' ? '完全稀释 EV mNAV' : '简易 Basic mNAV',
                  series: secondaryMnavSeries,
                  unit: 'x',
                  color: '#06b6d4',
                  sameAxis: true,
                }
              : null
          }
          referenceLines={[
            { value: 2.2, label: '高溢价区 2.2x', color: '#f43f5e' },
            { value: 1.3, label: '低溢价区 1.3x', color: '#10b981' },
          ]}
        />

        <MetricChartCard
          metric={m.mstr_btc_ratio}
          series={crypto?.mstr_btc_ratio}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#8b5cf6"
          movingAverages={[
            { window: 10, label: 'MA10', color: '#f59e0b' },
            { window: 20, label: 'MA20', color: '#06b6d4' },
          ]}
        />
      </div>

      {/* BTC, Fear & Greed (+ BTC.D), MSTR 20D Realized Volatility */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <MetricChartCard
          metric={m.btc}
          series={crypto?.btc}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f59e0b"
          liveBadgeValue={live.btcPrice}
          movingAverages={[
            { window: 50, label: 'MA50', color: '#06b6d4' },
          ]}
        />

        <MetricChartCard
          metric={m.fear_greed}
          series={crypto?.fear_greed}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#06b6d4"
          liveBadgeValue={fgVal}
          liveBadgeLabel={fgLabel ? `(${fgLabel})` : undefined}
          referenceLines={[
            { value: 80, label: '极度贪婪 80', color: '#f43f5e' },
            { value: 25, label: '极度恐慌 25', color: '#10b981' },
          ]}
          extraFooter={
            <div className="mt-2.5 flex items-center justify-between rounded-lg bg-slate-100/80 px-3 py-1.5 text-xs dark:bg-slate-900/70">
              <span className="text-slate-500 dark:text-slate-400">
                BTC 市占率 (BTC.D)
              </span>
              <span className="font-mono font-bold text-slate-900 tabular-nums dark:text-white">
                {formatValue(btcDom, '%', 2)}
              </span>
            </div>
          }
        />

        <MetricChartCard
          metric={m.mstr_rv20}
          series={crypto?.mstr_rv20}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#f43f5e"
          inverseDeltaColor
          referenceLines={[
            { value: 90, label: '高损耗警戒 90%', color: '#f43f5e' },
          ]}
        />
      </div>
    </div>
  );
};
