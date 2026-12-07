import React from 'react';
import {
  DashboardData,
  HistoryFile,
  ModuleId,
} from '../../types/dashboard';
import { formatQuarterTag, formatValue } from '../../utils/format';
import { MetricChartCard } from '../common/MetricChartCard';
import { EquitiesTrendTable } from './EquitiesTrendTable';

interface EquitiesViewProps {
  dashboard: DashboardData;
  histories: Partial<Record<ModuleId, HistoryFile>>;
  isDark: boolean;
}

export const EquitiesView: React.FC<EquitiesViewProps> = ({
  dashboard,
  histories,
  isDark,
}) => {
  const eq = histories.equities;
  const m = dashboard.metrics;

  const hhDate = m.household_equity_share?.latest_date ?? '';

  return (
    <div className="space-y-4">
      <EquitiesTrendTable rows={dashboard.equities_trend} />

      {/* Valuation & Crowding */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricChartCard
          metric={m.erp}
          series={eq?.erp}
          isDark={isDark}
          defaultExpandedMobile
          defaultTimeframe="5Y"
          lineColor="#10b981"
          referenceLines={[
            { value: 0, label: '股债无溢价 0%', color: '#f43f5e' },
            { value: 1.5, label: '偏贵警戒 1.5%', color: '#f59e0b' },
          ]}
          extraFooter={
            m.sp500_pe && (
              <div className="mt-2.5 flex items-center justify-between rounded-lg bg-slate-100/80 px-3 py-1.5 text-xs dark:bg-slate-900/70">
                <span className="text-slate-500 dark:text-slate-400">
                  S&amp;P 500 隐含市盈率 (SPY P/E)
                </span>
                <span className="font-mono font-bold text-slate-900 tabular-nums dark:text-white">
                  {formatValue(m.sp500_pe.latest_value, 'x')}
                </span>
              </div>
            )
          }
        />

        <MetricChartCard
          metric={m.household_equity_share}
          series={eq?.household_equity_share}
          isDark={isDark}
          defaultTimeframe="MAX"
          lineColor="#f59e0b"
          inverseDeltaColor
          dateBadge={hhDate ? `季度滞后: ${formatQuarterTag(hhDate)}` : undefined}
          referenceLines={[
            { value: 40, label: '历史拥挤高位 ~40%', color: '#f43f5e' },
          ]}
        />
      </div>

      {/* Market Breadth & Concentration */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricChartCard
          metric={m.rsp_spy_ratio}
          series={eq?.rsp_spy_ratio}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#06b6d4"
          movingAverages={[
            { window: 50, label: 'MA50', color: '#f59e0b' },
          ]}
        />
        <MetricChartCard
          metric={m.m7_sp500_share}
          series={eq?.m7_sp500_share}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#f43f5e"
          inverseDeltaColor
          referenceLines={[
            { value: 30, label: '抱团高位 30%', color: '#f59e0b' },
          ]}
        />
      </div>

      {/* Semiconductor Cycle */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <MetricChartCard
          metric={m.soxx_spy_ratio}
          series={eq?.soxx_spy_ratio}
          isDark={isDark}
          defaultTimeframe="3Y"
          lineColor="#8b5cf6"
          movingAverages={[
            { window: 50, label: 'MA50', color: '#10b981' },
          ]}
        />
        <MetricChartCard
          metric={m.nvda_qqq_ratio}
          series={eq?.nvda_qqq_ratio}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#10b981"
          movingAverages={[
            { window: 20, label: 'MA20', color: '#f59e0b' },
          ]}
        />
        <MetricChartCard
          metric={m.smh}
          series={eq?.smh}
          isDark={isDark}
          defaultTimeframe="1Y"
          lineColor="#06b6d4"
          movingAverages={[
            { window: 50, label: 'MA50', color: '#f59e0b' },
          ]}
        />
      </div>
    </div>
  );
};
