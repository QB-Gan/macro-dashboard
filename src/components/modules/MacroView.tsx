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

      {/* 10Y-2Y + NFCI + US10Y */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <MetricChartCard
          metric={m.t10y2y}
          series={macro?.t10y2y}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#10b981"
          referenceLines={[{ value: 0, label: '倒挂零轴 0%', color: '#94a3b8' }]}
        />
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
