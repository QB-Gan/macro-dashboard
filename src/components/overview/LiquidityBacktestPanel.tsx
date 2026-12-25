import React, { useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import { BarChart3, History } from 'lucide-react';
import {
  CrossAssetBacktestData,
  HistoryFile,
  TimeframeKey,
} from '../../types/dashboard';
import { filterSeriesByTimeframe } from '../../utils/series';
import { EChartBox } from '../common/EChartBox';
import { TimeframeSelector } from '../common/TimeframeSelector';

interface LiquidityBacktestPanelProps {
  macroHistory?: HistoryFile;
  backtest?: CrossAssetBacktestData;
  isDark: boolean;
}

const CURVES = [
  { key: 'liq_score_total', label: '温度计总分', color: '#06b6d4', width: 2.6 },
  { key: 'liq_pillar_quantity', label: 'A 总量缓冲', color: '#10b981', width: 1.5 },
  { key: 'liq_pillar_plumbing', label: 'B 微观管道', color: '#f43f5e', width: 1.6 },
  { key: 'liq_pillar_rates', label: 'C 利率美元', color: '#f59e0b', width: 1.5 },
  { key: 'liq_pillar_credit', label: 'D 信用风险', color: '#a855f7', width: 1.5 },
] as const;

export const LiquidityBacktestPanel: React.FC<LiquidityBacktestPanelProps> = ({
  macroHistory,
  backtest,
  isDark,
}) => {
  const [timeframe, setTimeframe] = useState<TimeframeKey>('3Y');
  const [enabledKeys, setEnabledKeys] = useState<string[]>([
    'liq_score_total',
    'liq_pillar_plumbing',
    'liq_pillar_rates',
  ]);

  const toggleKey = (k: string) => {
    setEnabledKeys((prev) =>
      prev.includes(k)
        ? prev.length > 1
          ? prev.filter((x) => x !== k)
          : prev
        : [...prev, k]
    );
  };

  const totalPoints = macroHistory?.liq_score_total?.points ?? [];

  const option = useMemo<EChartsOption>(() => {
    if (!totalPoints.length) return {};
    const filteredTotal = filterSeriesByTimeframe(totalPoints, timeframe);
    const dates = filteredTotal.map(([d]) => d);
    const dateSet = new Set(dates);

    const textColor = isDark ? '#94a3b8' : '#64748b';
    const gridColor = isDark ? 'rgba(30,41,59,0.7)' : 'rgba(226,232,240,0.9)';

    const series = CURVES.filter((c) => enabledKeys.includes(c.key)).map((c) => {
      const pts = macroHistory?.[c.key]?.points ?? [];
      const ptMap = new Map(pts.filter(([d]) => dateSet.has(d)));
      const data = dates.map((d) => ptMap.get(d) ?? null);
      return {
        name: c.label,
        type: 'line' as const,
        data,
        showSymbol: false,
        connectNulls: true,
        lineStyle: {
          width: c.width,
          color: c.color,
          type: c.key === 'liq_score_total' ? ('solid' as const) : ('dashed' as const),
        },
        itemStyle: { color: c.color },
        markLine:
          c.key === 'liq_score_total'
            ? {
                symbol: ['none', 'none'],
                silent: true,
                data: [
                  {
                    yAxis: 65,
                    lineStyle: { color: '#10b981', type: 'dashed' as const, width: 1 },
                    label: { formatter: '65 扩张顺风', color: '#10b981', fontSize: 10 },
                  },
                  {
                    yAxis: 35,
                    lineStyle: { color: '#f43f5e', type: 'dashed' as const, width: 1 },
                    label: { formatter: '35 紧缩警戒', color: '#f43f5e', fontSize: 10 },
                  },
                ],
              }
            : undefined,
      };
    });

    return {
      animationDuration: 300,
      tooltip: {
        trigger: 'axis',
        backgroundColor: isDark ? 'rgba(15, 23, 42, 0.95)' : '#ffffff',
        borderColor: isDark ? '#334155' : '#cbd5e1',
        textStyle: { color: isDark ? '#e2e8f0' : '#0f172a', fontSize: 12 },
      },
      legend: {
        top: 0,
        right: 4,
        textStyle: { color: textColor, fontSize: 11 },
      },
      grid: { left: 8, right: 12, top: 30, bottom: 22, containLabel: true },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: gridColor } },
        axisLabel: {
          color: textColor,
          fontSize: 10,
          formatter: (val: string) => val.slice(2, 7),
        },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
        axisLabel: { color: textColor, fontSize: 10 },
      },
      series,
    };
  }, [totalPoints, timeframe, enabledKeys, macroHistory, isDark]);

  const fmtRet = (v: number | null | undefined) => {
    if (v === null || v === undefined) return '--';
    return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`;
  };

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <History className="h-4.5 w-4.5 text-cyan-500" />
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              宏微观流动性 5Y 历史曲线 &amp; 跨资产状态回测
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              检验温度计 v2.0 在过去 5 年（{backtest?.window_start || '--'} ~ {backtest?.window_end || '--'}）对 SPY / QQQ / GLD / BTC 未来 20D/60D 收益的真实区分度
            </p>
          </div>
        </div>
        <TimeframeSelector value={timeframe} onChange={setTimeframe} size="sm" />
      </div>

      {/* Sub-pillar curve toggles */}
      <div className="mt-3 flex flex-wrap gap-1.5">
        {CURVES.map((c) => {
          const on = enabledKeys.includes(c.key);
          return (
            <button
              key={c.key}
              type="button"
              onClick={() => toggleKey(c.key)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                on
                  ? 'border-slate-300 bg-slate-100 text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-white'
                  : 'border-slate-200/70 text-slate-400 hover:text-slate-600 dark:border-slate-800 dark:text-slate-500'
              }`}
            >
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: c.color, opacity: on ? 1 : 0.35 }}
              />
              {c.label}
            </button>
          );
        })}
      </div>

      <div className="mt-3">
        <EChartBox
          option={option}
          heightClass="h-60 sm:h-72"
          isDark={isDark}
          hasData={totalPoints.length > 0}
          emptyText="正在加载 5 年历史温度计回测序列..."
        />
      </div>

      {/* Cross-asset regime forward return table */}
      {backtest && backtest.assets.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200/80 dark:border-slate-800">
          <div className="flex items-center gap-1.5 border-b border-slate-200/80 bg-slate-50/70 px-3 py-2 text-xs font-bold text-slate-700 dark:border-slate-800 dark:bg-[#0e141f] dark:text-slate-200">
            <BarChart3 className="h-3.5 w-3.5 text-cyan-500" />
            <span>不同流动性区间下，未来 20D / 60D 平均收益与胜率（5Y 实盘回测）</span>
          </div>
          <table className="w-full min-w-[640px] border-collapse text-left font-mono text-xs tabular-nums">
            <thead>
              <tr className="border-b border-slate-200/80 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
                <th className="px-3 py-2">标的</th>
                <th className="px-3 py-2">90D 相关性</th>
                <th className="px-3 py-2 text-emerald-600 dark:text-emerald-400">
                  绿灯顺风 (&ge;65) 20D / 胜率 / 60D
                </th>
                <th className="px-3 py-2 text-amber-600 dark:text-amber-400">
                  黄灯分化 (35–65) 20D / 胜率
                </th>
                <th className="px-3 py-2 text-rose-600 dark:text-rose-400">
                  红灯紧缩 (&lt;35) 20D / 胜率 / 60D
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
              {backtest.assets.map((row) => (
                <tr key={row.symbol} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30">
                  <td className="px-3 py-2 font-sans font-bold text-slate-900 dark:text-white">
                    {row.symbol}{' '}
                    <span className="font-normal text-slate-400">{row.label}</span>
                  </td>
                  <td className="px-3 py-2 text-slate-600 dark:text-slate-300">
                    {row.corr_90d !== null ? row.corr_90d.toFixed(2) : '--'}
                  </td>
                  <td className="px-3 py-2">
                    <span className="font-bold text-emerald-600 dark:text-emerald-400">
                      {fmtRet(row.regimes.green.avg_20d_pct)}
                    </span>{' '}
                    <span className="text-slate-400">
                      ({row.regimes.green.win_20d_pct ?? '--'}% · n={row.regimes.green.n}) /{' '}
                      {fmtRet(row.regimes.green.avg_60d_pct)}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <span className="font-semibold text-amber-600 dark:text-amber-400">
                      {fmtRet(row.regimes.yellow.avg_20d_pct)}
                    </span>{' '}
                    <span className="text-slate-400">
                      ({row.regimes.yellow.win_20d_pct ?? '--'}% · n={row.regimes.yellow.n})
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <span className="font-bold text-rose-600 dark:text-rose-400">
                      {fmtRet(row.regimes.red.avg_20d_pct)}
                    </span>{' '}
                    <span className="text-slate-400">
                      ({row.regimes.red.win_20d_pct ?? '--'}% · n={row.regimes.red.n}) /{' '}
                      {fmtRet(row.regimes.red.avg_60d_pct)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};
