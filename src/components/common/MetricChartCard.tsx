import React, { useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import { ChevronDown, ChevronUp, LineChart } from 'lucide-react';
import {
  HistorySeries,
  MetricSnapshot,
  TimeframeKey,
} from '../../types/dashboard';
import {
  formatDelta,
  formatValue,
  getDeltaTextColor,
} from '../../utils/format';
import {
  alignDualSeries,
  computeMovingAverage,
  filterSeriesByTimeframe,
} from '../../utils/series';
import { EChartBox } from './EChartBox';
import { TimeframeSelector } from './TimeframeSelector';
import { ToneTag } from './TrafficBadge';

export interface ReferenceLineConfig {
  value: number;
  label: string;
  color: string;
}

export interface OverlaySeriesConfig {
  name: string;
  series?: HistorySeries;
  unit?: string;
  color?: string;
  invert?: boolean;
  sameAxis?: boolean;
}

interface MetricChartCardProps {
  metric?: MetricSnapshot;
  series?: HistorySeries;
  isDark: boolean;
  defaultTimeframe?: TimeframeKey;
  defaultExpandedMobile?: boolean;
  lineColor?: string;
  chartType?: 'line' | 'bar';
  barColorMode?: 'sign' | 'stress';
  zeroSplitColors?: boolean;
  recessionBands?: [string, string][];
  referenceLines?: ReferenceLineConfig[];
  overlay?: OverlaySeriesConfig | null;
  movingAverages?: { window: number; label: string; color: string }[];
  dateBadge?: string;
  liveBadgeValue?: number | null;
  liveBadgeLabel?: string;
  inverseDeltaColor?: boolean;
  headerAction?: React.ReactNode;
  heightClass?: string;
  extraFooter?: React.ReactNode;
}

export const MetricChartCard: React.FC<MetricChartCardProps> = ({
  metric,
  series,
  isDark,
  defaultTimeframe = '1Y',
  defaultExpandedMobile = false,
  lineColor = '#06b6d4',
  chartType = 'line',
  barColorMode = 'sign',
  zeroSplitColors = false,
  recessionBands = [],
  referenceLines = [],
  overlay = null,
  movingAverages = [],
  dateBadge,
  liveBadgeValue,
  liveBadgeLabel,
  inverseDeltaColor = false,
  headerAction,
  heightClass = 'h-56 sm:h-64',
  extraFooter,
}) => {
  const [timeframe, setTimeframe] = useState<TimeframeKey>(defaultTimeframe);
  const [expanded, setExpanded] = useState<boolean>(() => {
    if (defaultExpandedMobile) return true;
    if (typeof window !== 'undefined') {
      return window.innerWidth >= 1024;
    }
    return true;
  });

  const points = series?.points ?? [];

  const option = useMemo<EChartsOption>(() => {
    const textColor = isDark ? '#94a3b8' : '#64748b';
    const gridColor = isDark ? 'rgba(30, 41, 59, 0.7)' : 'rgba(226, 232, 240, 0.9)';
    const tooltipBg = isDark ? 'rgba(15, 23, 42, 0.95)' : 'rgba(255, 255, 255, 0.96)';
    const tooltipBorder = isDark ? '#334155' : '#cbd5e1';

    const hasOverlay = Boolean(overlay?.series?.points?.length);

    if (hasOverlay && overlay?.series) {
      const aligned = alignDualSeries(points, overlay.series.points, timeframe);
      const primaryUnit = metric?.unit || series?.unit || '';
      const secUnit = overlay.unit ?? overlay.series.unit ?? '';

      return {
        animationDuration: 300,
        tooltip: {
          trigger: 'axis',
          backgroundColor: tooltipBg,
          borderColor: tooltipBorder,
          textStyle: {
            color: isDark ? '#e2e8f0' : '#0f172a',
            fontSize: 12,
          },
          axisPointer: {
            type: 'cross',
            lineStyle: { color: isDark ? '#475569' : '#94a3b8', width: 1 },
          },
        },
        legend: {
          top: 0,
          right: 4,
          textStyle: { color: textColor, fontSize: 11 },
          itemWidth: 14,
          itemHeight: 8,
        },
        grid: {
          left: 8,
          right: overlay.sameAxis ? 10 : 10,
          top: 30,
          bottom: 22,
          containLabel: true,
        },
        xAxis: {
          type: 'category',
          data: aligned.dates,
          axisLine: { lineStyle: { color: gridColor } },
          axisLabel: {
            color: textColor,
            fontSize: 10,
            formatter: (val: string) => val.slice(2, 7),
          },
        },
        yAxis: overlay.sameAxis
          ? [
              {
                type: 'value',
                scale: true,
                splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
                axisLabel: {
                  color: textColor,
                  fontSize: 10,
                  formatter: (v: number) => `${v}${primaryUnit === '%' ? '%' : ''}`,
                },
              },
            ]
          : [
              {
                type: 'value',
                scale: true,
                splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
                axisLabel: {
                  color: textColor,
                  fontSize: 10,
                  formatter: (v: number) => `${v}${primaryUnit === '%' ? '%' : ''}`,
                },
              },
              {
                type: 'value',
                scale: true,
                inverse: Boolean(overlay.invert),
                splitLine: { show: false },
                axisLabel: {
                  color: overlay.color ?? '#f59e0b',
                  fontSize: 10,
                  formatter: (v: number) => `${v}${secUnit === '%' ? '%' : ''}`,
                },
              },
            ],
        series: [
          {
            name: metric?.title ?? series?.label ?? '主序列',
            type: 'line',
            data: aligned.leftValues,
            showSymbol: false,
            smooth: false,
            lineStyle: { width: 2, color: lineColor },
            itemStyle: { color: lineColor },
            areaStyle: {
              color: {
                type: 'linear',
                x: 0,
                y: 0,
                x2: 0,
                y2: 1,
                colorStops: [
                  { offset: 0, color: `${lineColor}33` },
                  { offset: 1, color: `${lineColor}02` },
                ],
              },
            },
          },
          {
            name: overlay.name,
            type: 'line',
            yAxisIndex: overlay.sameAxis ? 0 : 1,
            data: aligned.rightValues,
            showSymbol: false,
            smooth: false,
            lineStyle: {
              width: 1.8,
              color: overlay.color ?? '#f59e0b',
              type: overlay.sameAxis ? 'dashed' : 'solid',
            },
            itemStyle: { color: overlay.color ?? '#f59e0b' },
          },
        ],
      };
    }

    const filtered = filterSeriesByTimeframe(points, timeframe);
    const dates = filtered.map(([d]) => d);
    const values = filtered.map(([, v]) => v);
    const unit = metric?.unit || series?.unit || '';
    const spanYears =
      dates.length >= 2
        ? Number(dates[dates.length - 1].slice(0, 4)) - Number(dates[0].slice(0, 4))
        : 0;

    // Map NBER recession [start, end] bands onto nearest visible category dates
    const markAreaData: [{ xAxis: string }, { xAxis: string }][] = [];
    if (recessionBands.length > 0 && dates.length > 1) {
      const firstDate = dates[0];
      const lastDate = dates[dates.length - 1];
      for (const [rStart, rEnd] of recessionBands) {
        if (rEnd < firstDate || rStart > lastDate) continue;
        const clampedStart = rStart < firstDate ? firstDate : rStart;
        const clampedEnd = rEnd > lastDate ? lastDate : rEnd;
        const sIdx = dates.findIndex((d) => d >= clampedStart);
        let eIdx = dates.length - 1;
        for (let i = dates.length - 1; i >= 0; i -= 1) {
          if (dates[i] <= clampedEnd) {
            eIdx = i;
            break;
          }
        }
        if (sIdx !== -1 && eIdx > sIdx) {
          markAreaData.push([{ xAxis: dates[sIdx] }, { xAxis: dates[eIdx] }]);
        }
      }
    }

    const maSeriesList = movingAverages.map((ma) => ({
      name: ma.label,
      type: 'line' as const,
      data: computeMovingAverage(filtered, ma.window),
      showSymbol: false,
      lineStyle: { width: 1.4, color: ma.color, type: 'dashed' as const },
      itemStyle: { color: ma.color },
    }));

    const markLineData = referenceLines.map((rl) => ({
      yAxis: rl.value,
      name: rl.label,
      lineStyle: { color: rl.color, type: 'dashed' as const, width: 1.2 },
      label: {
        show: true,
        position: 'insideEndTop' as const,
        formatter: rl.label,
        color: rl.color,
        fontSize: 10,
      },
    }));

    return {
      animationDuration: 300,
      tooltip: {
        trigger: 'axis',
        backgroundColor: tooltipBg,
        borderColor: tooltipBorder,
        textStyle: {
          color: isDark ? '#e2e8f0' : '#0f172a',
          fontSize: 12,
        },
        axisPointer: {
          type: 'cross',
          lineStyle: { color: isDark ? '#475569' : '#94a3b8', width: 1 },
        },
      },
      visualMap:
        zeroSplitColors && chartType === 'line'
          ? {
              show: false,
              seriesIndex: 0,
              dimension: 1,
              pieces: [
                { min: -20, max: 0, color: '#f43f5e' },
                { min: 0, max: 20, color: '#10b981' },
              ],
              outOfRange: { color: '#10b981' },
            }
          : undefined,
      legend:
        movingAverages.length > 0
          ? {
              top: 0,
              right: 4,
              textStyle: { color: textColor, fontSize: 11 },
              itemWidth: 12,
              itemHeight: 8,
            }
          : undefined,
      grid: {
        left: 8,
        right: 12,
        top: movingAverages.length > 0 ? 28 : 16,
        bottom: 22,
        containLabel: true,
      },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: gridColor } },
        axisLabel: {
          color: textColor,
          fontSize: 10,
          formatter: (val: string) => (spanYears >= 12 ? val.slice(0, 4) : val.slice(2, 7)),
        },
      },
      yAxis: {
        type: 'value',
        scale: chartType === 'line',
        splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
        axisLabel: {
          color: textColor,
          fontSize: 10,
          formatter: (v: number) => `${v}${unit === '%' ? '%' : unit === '$B' ? 'B' : ''}`,
        },
      },
      series: [
        {
          name: metric?.title ?? series?.label ?? '数值',
          type: chartType,
          barMaxWidth: chartType === 'bar' ? 8 : undefined,
          data:
            chartType === 'bar'
              ? values.map((v) => ({
                  value: v,
                  itemStyle: {
                    color:
                      barColorMode === 'stress'
                        ? v >= 25
                          ? '#f43f5e'
                          : v >= 10
                          ? '#f59e0b'
                          : '#06b6d4'
                        : v >= 0
                        ? '#10b981'
                        : '#f43f5e',
                    borderRadius: v >= 0 ? [2, 2, 0, 0] : [0, 0, 2, 2],
                  },
                }))
              : values,
          showSymbol: false,
          lineStyle:
            chartType === 'line'
              ? { width: 1.8, ...(zeroSplitColors ? {} : { color: lineColor }) }
              : undefined,
          itemStyle: zeroSplitColors ? undefined : { color: lineColor },
          areaStyle:
            chartType === 'line' && !zeroSplitColors
              ? {
                  color: {
                    type: 'linear',
                    x: 0,
                    y: 0,
                    x2: 0,
                    y2: 1,
                    colorStops: [
                      { offset: 0, color: `${lineColor}30` },
                      { offset: 1, color: `${lineColor}02` },
                    ],
                  },
                }
              : undefined,
          markLine:
            markLineData.length > 0
              ? {
                  symbol: ['none', 'none'],
                  silent: true,
                  data: markLineData,
                }
              : undefined,
        },
        ...(markAreaData.length > 0
          ? [
              {
                name: 'NBER 衰退期',
                type: 'line' as const,
                data: [],
                silent: true,
                tooltip: { show: false },
                markArea: {
                  silent: true,
                  itemStyle: {
                    color: isDark
                      ? 'rgba(148, 163, 184, 0.18)'
                      : 'rgba(100, 116, 139, 0.16)',
                  },
                  data: markAreaData,
                },
              },
            ]
          : []),
        ...maSeriesList,
      ],
    };
  }, [
    points,
    timeframe,
    isDark,
    metric,
    series,
    lineColor,
    chartType,
    barColorMode,
    zeroSplitColors,
    recessionBands,
    referenceLines,
    overlay,
    movingAverages,
  ]);

  const title = metric?.title ?? series?.label ?? '指标走势';
  const unit = metric?.unit ?? series?.unit ?? '';
  const displayVal =
    liveBadgeValue !== null && liveBadgeValue !== undefined
      ? liveBadgeValue
      : metric?.latest_value ??
        (points.length ? points[points.length - 1][1] : null);
  const percentile = metric?.percentile ?? null;

  return (
    <div className="flex flex-col rounded-xl border border-slate-200/90 bg-white p-4 shadow-sm transition-colors dark:border-slate-800 dark:bg-[#131a26]">
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              {title}
            </h3>
            {metric && <ToneTag label={metric.tag} tone={metric.tag_tone} />}
            {liveBadgeValue !== null && liveBadgeValue !== undefined && (
              <span className="inline-flex items-center gap-1 rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-600 dark:text-cyan-400">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-400" />
                LIVE {liveBadgeLabel ?? ''}
              </span>
            )}
          </div>
          {metric?.subtitle && (
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              {metric.subtitle}
            </p>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {headerAction}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 lg:hidden"
            aria-label={expanded ? '收起走势图' : '展开走势图'}
          >
            <LineChart className="h-3.5 w-3.5" />
            <span>{expanded ? '收起' : '走势'}</span>
            {expanded ? (
              <ChevronUp className="h-3 w-3" />
            ) : (
              <ChevronDown className="h-3 w-3" />
            )}
          </button>
        </div>
      </div>

      {/* Hero Numbers & Deltas */}
      <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-2xl font-bold tracking-tight text-slate-900 tabular-nums dark:text-white">
            {formatValue(displayVal, unit)}
          </span>
          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 dark:bg-slate-800/90 dark:text-slate-400">
            {dateBadge ?? metric?.latest_date ?? '--'}
          </span>
        </div>

        {metric && (
          <div className="flex flex-wrap items-center gap-3 font-mono text-xs tabular-nums">
            {(() => {
              const deltaUnit =
                unit === '$B'
                  ? '$B'
                  : unit === 'bps'
                  ? 'bp'
                  : unit === 'pp'
                  ? 'pp'
                  : unit === 'idx'
                  ? ''
                  : '%';
              const dec = unit === 'bps' ? 1 : 2;
              return (
                <>
                  <span className="text-slate-500 dark:text-slate-400">
                    1D{' '}
                    <span className={getDeltaTextColor(metric.change_1d, inverseDeltaColor)}>
                      {formatDelta(metric.change_1d, deltaUnit, dec)}
                    </span>
                  </span>
                  <span className="text-slate-500 dark:text-slate-400">
                    4W{' '}
                    <span className={getDeltaTextColor(metric.change_4w, inverseDeltaColor)}>
                      {formatDelta(metric.change_4w, deltaUnit, dec)}
                    </span>
                  </span>
                  <span className="text-slate-500 dark:text-slate-400">
                    13W{' '}
                    <span className={getDeltaTextColor(metric.change_13w, inverseDeltaColor)}>
                      {formatDelta(metric.change_13w, deltaUnit, dec)}
                    </span>
                  </span>
                </>
              );
            })()}
          </div>
        )}
      </div>

      {/* Historical Percentile Bar */}
      {percentile !== null && (
        <div className="mt-3">
          <div className="mb-1 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
            <span>历史分位 ({metric?.percentile_window ?? '样本区间'})</span>
            <span className="font-mono font-semibold text-slate-700 tabular-nums dark:text-slate-200">
              {percentile.toFixed(1)}%
            </span>
          </div>
          <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-gradient-to-r from-emerald-500 via-amber-400 to-rose-500 opacity-85"
              style={{ width: `${Math.min(100, Math.max(2, percentile))}%` }}
            />
          </div>
        </div>
      )}

      {/* Interactive ECharts Area */}
      {expanded && (
        <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800/80">
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] text-slate-400 dark:text-slate-500">
              数据源: {metric?.source ?? series?.source ?? '--'}
            </span>
            <TimeframeSelector value={timeframe} onChange={setTimeframe} />
          </div>
          <EChartBox
            option={option}
            heightClass={heightClass}
            isDark={isDark}
            hasData={points.length > 0}
          />
        </div>
      )}

      {/* Concise Trading Note */}
      {metric?.note && (
        <p className="mt-2.5 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
          {metric.note}
        </p>
      )}
      {extraFooter}
    </div>
  );
};
