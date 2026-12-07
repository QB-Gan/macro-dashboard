import React, { useState } from 'react';
import { ArrowDownUp } from 'lucide-react';
import {
  DashboardData,
  HistoryFile,
  ModuleId,
} from '../../types/dashboard';
import { MetricChartCard } from '../common/MetricChartCard';

interface GoldViewProps {
  dashboard: DashboardData;
  histories: Partial<Record<ModuleId, HistoryFile>>;
  isDark: boolean;
}

export const GoldView: React.FC<GoldViewProps> = ({
  dashboard,
  histories,
  isDark,
}) => {
  // Inverted TIPS enabled by default per design plan
  const [invertTips, setInvertTips] = useState(true);
  const [showTipsOverlay, setShowTipsOverlay] = useState(true);

  const gold = histories.gold;
  const m = dashboard.metrics;

  return (
    <div className="space-y-4">
      {/* Hero Row: GLD vs 10Y TIPS + TIPS Standalone */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricChartCard
          metric={m.gld}
          series={gold?.gld}
          isDark={isDark}
          defaultExpandedMobile
          defaultTimeframe="3Y"
          lineColor="#f59e0b"
          heightClass="h-64 sm:h-72"
          overlay={
            showTipsOverlay && gold?.tips_10y
              ? {
                  name: invertTips ? '10Y TIPS 倒序 (右轴)' : '10Y TIPS 正序 (右轴)',
                  series: gold.tips_10y,
                  unit: '%',
                  color: '#f43f5e',
                  invert: invertTips,
                }
              : null
          }
          headerAction={
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  if (!showTipsOverlay) {
                    setShowTipsOverlay(true);
                    setInvertTips(true);
                  } else {
                    setInvertTips((v) => !v);
                  }
                }}
                className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition-colors ${
                  showTipsOverlay && invertTips
                    ? 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300'
                    : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
                }`}
              >
                <ArrowDownUp className="h-3 w-3" />
                <span>{invertTips ? '倒序叠加 TIPS ✓' : '正序叠加 TIPS'}</span>
              </button>
              <button
                type="button"
                onClick={() => setShowTipsOverlay((v) => !v)}
                className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800"
              >
                {showTipsOverlay ? '隐藏 TIPS' : '显示 TIPS'}
              </button>
            </div>
          }
        />

        <MetricChartCard
          metric={m.tips_10y}
          series={gold?.tips_10y}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f43f5e"
          inverseDeltaColor
          heightClass="h-64 sm:h-72"
          referenceLines={[
            { value: 2.0, label: '高实际利率 2.0%', color: '#f59e0b' },
            { value: 0, label: '零实际利率', color: '#10b981' },
          ]}
        />
      </div>

      {/* Breakeven + GLD/TLT + Copper/Gold */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <MetricChartCard
          metric={m.breakeven_10y}
          series={gold?.breakeven_10y}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#06b6d4"
          referenceLines={[
            { value: 2.5, label: '再通胀警戒 2.5%', color: '#f59e0b' },
          ]}
        />
        <MetricChartCard
          metric={m.gld_tlt_ratio}
          series={gold?.gld_tlt_ratio}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#10b981"
          movingAverages={[
            { window: 50, label: 'MA50', color: '#f59e0b' },
          ]}
        />
        <MetricChartCard
          metric={m.copper_gold_ratio}
          series={gold?.copper_gold_ratio}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#8b5cf6"
          movingAverages={[
            { window: 50, label: 'MA50', color: '#94a3b8' },
          ]}
        />
      </div>
    </div>
  );
};
