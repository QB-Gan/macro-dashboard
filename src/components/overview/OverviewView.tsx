import React from 'react';
import { FlaskConical, ArrowRight } from 'lucide-react';
import {
  DashboardData,
  HistoryFile,
  LiveRefreshState,
  ModuleId,
  TabId,
} from '../../types/dashboard';
import { MetricChartCard } from '../common/MetricChartCard';
import { AssetMatrix } from './AssetMatrix';
import { LiquidityBacktestPanel } from './LiquidityBacktestPanel';
import { LiquidityLensPanel } from './LiquidityLensPanel';
import { ThermometerBanner } from './ThermometerBanner';

interface OverviewViewProps {
  dashboard: DashboardData;
  histories: Partial<Record<ModuleId, HistoryFile>>;
  live: LiveRefreshState;
  isDark: boolean;
  onNavigate: (tab: TabId) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  dashboard,
  histories,
  live,
  isDark,
  onNavigate,
}) => {
  const macroHist = histories.macro;
  const eqHist = histories.equities;
  const goldHist = histories.gold;
  const cryptoHist = histories.crypto;

  return (
    <div className="space-y-5">
      <ThermometerBanner thermometer={dashboard.thermometer} />

      {dashboard.liquidity_lens && (
        <LiquidityLensPanel lens={dashboard.liquidity_lens} />
      )}

      <LiquidityBacktestPanel
        macroHistory={macroHist}
        backtest={dashboard.cross_asset_backtest}
        isDark={isDark}
      />

      <AssetMatrix matrix={dashboard.matrix} onNavigate={onNavigate} />

      {/* Dual-Axis Lab Banner */}
      <div className="flex flex-col items-start justify-between gap-3 rounded-xl border border-cyan-500/25 bg-gradient-to-r from-cyan-500/10 via-emerald-500/5 to-transparent p-4 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-cyan-500/20 text-cyan-600 dark:text-cyan-300">
            <FlaskConical className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              跨资产双轴叠加实验室
            </h3>
            <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">
              自由对比任意两条曲线（如净流动性 vs SPY/BTC、GLD vs 10Y 实际利率倒序、MSTR/BTC vs 稳定币增速），支持右轴倒序与相关性测算。
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => onNavigate('lab')}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-cyan-500"
        >
          <span>进入叠加实验室</span>
          <ArrowRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Quick 2x2 Key Curves Comparison */}
      <section>
        <div className="mb-2.5 flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            核心顺势曲线同屏对比
          </h3>
        </div>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <MetricChartCard
            metric={dashboard.metrics.net_liquidity}
            series={macroHist?.net_liquidity}
            isDark={isDark}
            defaultExpandedMobile
            lineColor="#06b6d4"
            overlay={
              eqHist?.spy
                ? {
                    name: 'SPY (右轴)',
                    series: eqHist.spy,
                    unit: '$',
                    color: '#10b981',
                  }
                : null
            }
          />
          <MetricChartCard
            metric={dashboard.metrics.soxx_spy_ratio}
            series={eqHist?.soxx_spy_ratio}
            isDark={isDark}
            lineColor="#8b5cf6"
            movingAverages={[
              { window: 50, label: 'MA50', color: '#f59e0b' },
            ]}
          />
          <MetricChartCard
            metric={dashboard.metrics.gld}
            series={goldHist?.gld}
            isDark={isDark}
            lineColor="#f59e0b"
            overlay={
              goldHist?.tips_10y
                ? {
                    name: '10Y TIPS 倒序 (右轴)',
                    series: goldHist.tips_10y,
                    unit: '%',
                    color: '#f43f5e',
                    invert: true,
                  }
                : null
            }
          />
          <MetricChartCard
            metric={dashboard.metrics.mstr_mnav_basic}
            series={cryptoHist?.mstr_mnav_basic}
            isDark={isDark}
            lineColor="#f43f5e"
            referenceLines={[
              { value: 2.2, label: '高溢价 2.2x', color: '#f43f5e' },
              { value: 1.3, label: '安全垫 1.3x', color: '#10b981' },
            ]}
          />
        </div>
      </section>

      {live.updatedSources.length > 0 && (
        <div className="rounded-xl border border-cyan-500/25 bg-cyan-500/5 px-4 py-2.5 font-mono text-xs text-cyan-700 dark:text-cyan-300">
          实时微调已更新: {live.updatedSources.join(' · ')}
          {live.fearGreedValue !== null && ` | 恐慌贪婪: ${live.fearGreedValue}`}
          {live.stablecoinMcapUsdB !== null &&
            ` | 稳定币市值: $${live.stablecoinMcapUsdB.toFixed(1)}B`}
          {live.btcPrice !== null && ` | BTC: $${live.btcPrice.toLocaleString()}`}
        </div>
      )}
    </div>
  );
};
