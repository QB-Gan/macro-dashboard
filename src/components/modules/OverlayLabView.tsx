import React, { useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import { ArrowDownUp, FlaskConical, Scale } from 'lucide-react';
import {
  HistoryFile,
  HistorySeries,
  ModuleId,
  TimeframeKey,
} from '../../types/dashboard';
import {
  alignDualSeries,
  computePearsonCorrelation,
  normalizeSeriesTo100,
} from '../../utils/series';
import { EChartBox } from '../common/EChartBox';
import { TimeframeSelector } from '../common/TimeframeSelector';

interface OverlayLabViewProps {
  histories: Partial<Record<ModuleId, HistoryFile>>;
  isDark: boolean;
}

interface MetricOption {
  id: string;
  module: ModuleId;
  moduleLabel: string;
  key: string;
  label: string;
  series: HistorySeries;
}

interface PresetConfig {
  label: string;
  leftId: string;
  rightId: string;
  invertRight: boolean;
  timeframe: TimeframeKey;
}

const MODULE_LABELS: Record<ModuleId, string> = {
  macro: '宏观流动性',
  equities: '美股与产业',
  gold: '黄金定价锚',
  crypto: '加密 · MSTR',
};

const PRESETS: PresetConfig[] = [
  {
    label: '流动性温度计 v2.0 vs SPY',
    leftId: 'macro:liq_score_total',
    rightId: 'equities:spy',
    invertRight: false,
    timeframe: '3Y',
  },
  {
    label: 'SOFR−IORB vs 准备金缓冲(倒序)',
    leftId: 'macro:sofr_iorb_spread',
    rightId: 'macro:reserve_buffer',
    invertRight: true,
    timeframe: '3Y',
  },
  {
    label: '净流动性 vs BTC',
    leftId: 'macro:net_liquidity',
    rightId: 'crypto:btc',
    invertRight: false,
    timeframe: '3Y',
  },
  {
    label: 'SOXX/SPY vs 净流动性',
    leftId: 'equities:soxx_spy_ratio',
    rightId: 'macro:net_liquidity',
    invertRight: false,
    timeframe: '3Y',
  },
  {
    label: 'GLD vs 10Y 实际利率(倒序)',
    leftId: 'gold:gld',
    rightId: 'gold:tips_10y',
    invertRight: true,
    timeframe: '3Y',
  },
  {
    label: 'MSTR/BTC vs 稳定币30D增速',
    leftId: 'crypto:mstr_btc_ratio',
    rightId: 'crypto:stablecoin_30d_growth',
    invertRight: false,
    timeframe: '1Y',
  },
  {
    label: 'Daily TGA vs ON RRP',
    leftId: 'macro:tga',
    rightId: 'macro:rrp',
    invertRight: false,
    timeframe: '3Y',
  },
  {
    label: '10Y-2Y 利差 vs SPY',
    leftId: 'macro:t10y2y',
    rightId: 'equities:spy',
    invertRight: false,
    timeframe: '5Y',
  },
];

export const OverlayLabView: React.FC<OverlayLabViewProps> = ({
  histories,
  isDark,
}) => {
  const [leftId, setLeftId] = useState('macro:net_liquidity');
  const [rightId, setRightId] = useState('equities:spy');
  const [invertRight, setInvertRight] = useState(false);
  const [normalizeMode, setNormalizeMode] = useState(false);
  const [timeframe, setTimeframe] = useState<TimeframeKey>('3Y');

  const allOptions = useMemo<MetricOption[]>(() => {
    const list: MetricOption[] = [];
    (['macro', 'equities', 'gold', 'crypto'] as ModuleId[]).forEach((mod) => {
      const file = histories[mod];
      if (!file) return;
      Object.entries(file).forEach(([key, series]) => {
        if (series?.points?.length) {
          list.push({
            id: `${mod}:${key}`,
            module: mod,
            moduleLabel: MODULE_LABELS[mod],
            key,
            label: series.label || key,
            series,
          });
        }
      });
    });
    return list;
  }, [histories]);

  const leftMetric =
    allOptions.find((o) => o.id === leftId) ?? allOptions[0] ?? null;
  const rightMetric =
    allOptions.find((o) => o.id === rightId) ??
    allOptions[1] ??
    allOptions[0] ??
    null;

  const { dates, leftVals, rightVals, correlation } = useMemo(() => {
    if (!leftMetric || !rightMetric) {
      return {
        dates: [] as string[],
        leftVals: [] as (number | null)[],
        rightVals: [] as (number | null)[],
        correlation: null as number | null,
      };
    }

    const aligned = alignDualSeries(
      leftMetric.series.points,
      rightMetric.series.points,
      timeframe
    );

    const finalLeft = normalizeMode
      ? normalizeSeriesTo100(aligned.leftValues)
      : aligned.leftValues;
    const finalRight = normalizeMode
      ? normalizeSeriesTo100(aligned.rightValues)
      : aligned.rightValues;

    const corr = computePearsonCorrelation(
      aligned.leftValues,
      aligned.rightValues
    );

    return {
      dates: aligned.dates,
      leftVals: finalLeft,
      rightVals: finalRight,
      correlation: corr,
    };
  }, [leftMetric, rightMetric, timeframe, normalizeMode]);

  const option = useMemo<EChartsOption>(() => {
    if (!leftMetric || !rightMetric || !dates.length) return {};

    const textColor = isDark ? '#94a3b8' : '#64748b';
    const gridColor = isDark
      ? 'rgba(30, 41, 59, 0.7)'
      : 'rgba(226, 232, 240, 0.9)';

    const leftLabel = normalizeMode
      ? `${leftMetric.label} (基准=100)`
      : `${leftMetric.label} (${leftMetric.series.unit || '数值'})`;
    const rightLabel = `${rightMetric.label}${
      invertRight ? ' [倒序]' : ''
    }${normalizeMode ? ' (基准=100)' : ` (${rightMetric.series.unit || '数值'})`}`;

    return {
      animationDuration: 300,
      tooltip: {
        trigger: 'axis',
        backgroundColor: isDark ? 'rgba(15, 23, 42, 0.95)' : '#ffffff',
        borderColor: isDark ? '#334155' : '#cbd5e1',
        textStyle: { color: isDark ? '#e2e8f0' : '#0f172a', fontSize: 12 },
        axisPointer: {
          type: 'cross',
          lineStyle: { color: isDark ? '#475569' : '#94a3b8', width: 1 },
        },
      },
      legend: {
        top: 0,
        textStyle: { color: textColor, fontSize: 11 },
      },
      grid: {
        left: 10,
        right: 10,
        top: 34,
        bottom: 24,
        containLabel: true,
      },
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
      yAxis: [
        {
          type: 'value',
          scale: true,
          splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
          axisLabel: { color: '#06b6d4', fontSize: 10 },
        },
        {
          type: 'value',
          scale: true,
          inverse: invertRight,
          splitLine: { show: false },
          axisLabel: { color: '#f59e0b', fontSize: 10 },
        },
      ],
      series: [
        {
          name: leftLabel,
          type: 'line',
          yAxisIndex: 0,
          data: leftVals,
          showSymbol: false,
          lineStyle: { width: 2.2, color: '#06b6d4' },
          itemStyle: { color: '#06b6d4' },
        },
        {
          name: rightLabel,
          type: 'line',
          yAxisIndex: 1,
          data: rightVals,
          showSymbol: false,
          lineStyle: { width: 2, color: '#f59e0b' },
          itemStyle: { color: '#f59e0b' },
        },
      ],
    };
  }, [leftMetric, rightMetric, dates, leftVals, rightVals, isDark, invertRight, normalizeMode]);

  const groupedModules: ModuleId[] = ['macro', 'equities', 'gold', 'crypto'];

  const applyPreset = (p: PresetConfig) => {
    setLeftId(p.leftId);
    setRightId(p.rightId);
    setInvertRight(p.invertRight);
    setTimeframe(p.timeframe);
    setNormalizeMode(false);
  };

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <FlaskConical className="h-5 w-5 text-cyan-500" />
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                跨资产双轴叠加实验室
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                支持跨模块任意两指标同图对比、右轴倒序叠加、起点归一化与相关性测算
              </p>
            </div>
          </div>

          <TimeframeSelector
            value={timeframe}
            onChange={setTimeframe}
            size="sm"
          />
        </div>

        {/* Preset Buttons */}
        <div className="mt-4 flex flex-wrap gap-1.5">
          {PRESETS.map((preset) => {
            const isActive =
              leftId === preset.leftId &&
              rightId === preset.rightId &&
              invertRight === preset.invertRight;
            return (
              <button
                key={preset.label}
                type="button"
                onClick={() => applyPreset(preset)}
                className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  isActive
                    ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-700 dark:text-cyan-300'
                    : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-300 dark:hover:bg-slate-800'
                }`}
              >
                {preset.label}
              </button>
            );
          })}
        </div>

        {/* Axis Selectors & Controls */}
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-4">
            <label className="mb-1 block font-mono text-[11px] font-semibold text-cyan-600 dark:text-cyan-400">
              左轴曲线 (Left Y-Axis)
            </label>
            <select
              value={leftId}
              onChange={(e) => setLeftId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-900 outline-none focus:border-cyan-500 dark:border-slate-700 dark:bg-[#0b0f17] dark:text-slate-100"
            >
              {groupedModules.map((mod) => {
                const modOpts = allOptions.filter((o) => o.module === mod);
                if (!modOpts.length) return null;
                return (
                  <optgroup key={mod} label={MODULE_LABELS[mod]}>
                    {modOpts.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        {opt.label}
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </select>
          </div>

          <div className="md:col-span-4">
            <label className="mb-1 block font-mono text-[11px] font-semibold text-amber-600 dark:text-amber-400">
              右轴曲线 (Right Y-Axis)
            </label>
            <select
              value={rightId}
              onChange={(e) => setRightId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-900 outline-none focus:border-amber-500 dark:border-slate-700 dark:bg-[#0b0f17] dark:text-slate-100"
            >
              {groupedModules.map((mod) => {
                const modOpts = allOptions.filter((o) => o.module === mod);
                if (!modOpts.length) return null;
                return (
                  <optgroup key={mod} label={MODULE_LABELS[mod]}>
                    {modOpts.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        {opt.label}
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </select>
          </div>

          <div className="flex flex-wrap items-end gap-2 md:col-span-4">
            <button
              type="button"
              onClick={() => setInvertRight((v) => !v)}
              className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition-colors ${
                invertRight
                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300'
                  : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <ArrowDownUp className="h-3.5 w-3.5" />
              <span>{invertRight ? '右轴倒序 ✓' : '右轴倒序'}</span>
            </button>

            <button
              type="button"
              onClick={() => setNormalizeMode((v) => !v)}
              className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition-colors ${
                normalizeMode
                  ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-700 dark:text-cyan-300'
                  : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <Scale className="h-3.5 w-3.5" />
              <span>{normalizeMode ? '起点=100 ✓' : '归一化对比'}</span>
            </button>
          </div>
        </div>

        {/* Correlation & Sample Stats */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2 font-mono text-xs dark:border-slate-800 dark:bg-[#0e141f]">
          <div className="flex flex-wrap items-center gap-4">
            <span className="text-slate-500 dark:text-slate-400">
              窗口样本点数:{' '}
              <strong className="text-slate-900 dark:text-white">
                {dates.length}
              </strong>
            </span>
            <span className="text-slate-500 dark:text-slate-400">
              皮尔逊相关系数 (r):{' '}
              <strong
                className={
                  correlation === null
                    ? 'text-slate-400'
                    : Math.abs(correlation) >= 0.6
                    ? 'text-emerald-600 dark:text-emerald-400'
                    : 'text-amber-600 dark:text-amber-400'
                }
              >
                {correlation !== null ? correlation.toFixed(3) : '--'}
              </strong>
            </span>
          </div>
          <span className="text-[11px] text-slate-400">
            低频序列（如周更/季更）已按交易日历自动前向对齐
          </span>
        </div>

        {/* Chart */}
        <div className="mt-4">
          <EChartBox
            option={option}
            heightClass="h-72 sm:h-96"
            isDark={isDark}
            hasData={dates.length > 0}
            emptyText="正在加载全模块历史序列或暂无重叠区间..."
          />
        </div>
      </section>
    </div>
  );
};
