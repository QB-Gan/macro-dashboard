import React, { useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import { ExternalLink, Landmark } from 'lucide-react';
import { FomcData, FomcMeeting } from '../../types/dashboard';
import { formatUsdCompact, formatValue } from '../../utils/format';
import { EChartBox } from '../common/EChartBox';

interface FomcPanelProps {
  fomc: FomcData;
  liveMeetings?: FomcMeeting[] | null;
  isDark: boolean;
}

export const FomcPanel: React.FC<FomcPanelProps> = ({
  fomc,
  liveMeetings,
  isDark,
}) => {
  const meetings =
    liveMeetings && liveMeetings.length > 0 ? liveMeetings : fomc.meetings;
  const [selectedIdx, setSelectedIdx] = useState(0);
  const activeMeeting = meetings[selectedIdx] ?? meetings[0];
  const isLive = Boolean(liveMeetings && liveMeetings.length > 0);

  const chartOption = useMemo<EChartsOption>(() => {
    if (!activeMeeting) return {};
    const outcomes = [...activeMeeting.outcomes].reverse();
    const labels = outcomes.map((o) => o.label);
    const probs = outcomes.map((o) => o.probability);
    const textColor = isDark ? '#94a3b8' : '#64748b';
    const gridColor = isDark ? 'rgba(30, 41, 59, 0.7)' : 'rgba(226, 232, 240, 0.9)';

    return {
      animationDuration: 300,
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: isDark ? 'rgba(15, 23, 42, 0.95)' : '#ffffff',
        borderColor: isDark ? '#334155' : '#cbd5e1',
        textStyle: { color: isDark ? '#e2e8f0' : '#0f172a', fontSize: 12 },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const item = arr[0] as { name?: string; value?: number };
          return `${item?.name ?? ''}: <b>${item?.value ?? 0}%</b>`;
        },
      },
      grid: {
        left: 8,
        right: 36,
        top: 10,
        bottom: 12,
        containLabel: true,
      },
      xAxis: {
        type: 'value',
        max: 100,
        splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
        axisLabel: {
          color: textColor,
          fontSize: 10,
          formatter: '{value}%',
        },
      },
      yAxis: {
        type: 'category',
        data: labels,
        axisLine: { lineStyle: { color: gridColor } },
        axisLabel: {
          color: isDark ? '#e2e8f0' : '#1e293b',
          fontSize: 11,
        },
      },
      series: [
        {
          type: 'bar',
          data: probs.map((p, idx) => {
            const label = labels[idx] ?? '';
            let color = '#06b6d4';
            if (label.includes('降息')) color = '#10b981';
            else if (label.includes('加息')) color = '#f43f5e';
            else if (label.includes('维持')) color = '#f59e0b';
            return {
              value: p,
              itemStyle: { color, borderRadius: [0, 4, 4, 0] },
            };
          }),
          barMaxWidth: 22,
          label: {
            show: true,
            position: 'right',
            formatter: '{c}%',
            color: isDark ? '#e2e8f0' : '#0f172a',
            fontFamily: 'JetBrains Mono, monospace',
            fontSize: 11,
          },
        },
      ],
    };
  }, [activeMeeting, isDark]);

  return (
    <div className="flex flex-col rounded-xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <Landmark className="h-4 w-4 text-cyan-500" />
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              FOMC 议息会议押注 &amp; 2Y 美债抢跑利差
            </h3>
            {isLive && (
              <span className="inline-flex items-center gap-1 rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-600 dark:text-cyan-400">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-400" />
                LIVE
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            数据源: {fomc.source} · 更新于 {fomc.updated_at.slice(0, 10)}
          </p>
        </div>

        {activeMeeting?.url && (
          <a
            href={activeMeeting.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <span>Polymarket</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>

      {/* 2Y vs DFF Spread Strip */}
      <div className="mt-3 grid grid-cols-3 gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-[#0e141f]">
        <div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">
            2Y 美债 (DGS2)
          </div>
          <div className="mt-0.5 font-mono text-sm font-bold text-slate-900 tabular-nums dark:text-white">
            {formatValue(fomc.dgs2, '%')}
          </div>
        </div>
        <div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">
            联邦基金 (DFF)
          </div>
          <div className="mt-0.5 font-mono text-sm font-bold text-slate-900 tabular-nums dark:text-white">
            {formatValue(fomc.dff, '%')}
          </div>
        </div>
        <div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">
            2Y - DFF 利差
          </div>
          <div
            className={`mt-0.5 font-mono text-sm font-bold tabular-nums ${
              (fomc.spread_2y_dff ?? 0) < -0.25
                ? 'text-emerald-600 dark:text-emerald-400'
                : (fomc.spread_2y_dff ?? 0) > 0.1
                ? 'text-rose-600 dark:text-rose-400'
                : 'text-amber-600 dark:text-amber-400'
            }`}
          >
            {fomc.spread_2y_dff !== null
              ? `${fomc.spread_2y_dff > 0 ? '+' : ''}${fomc.spread_2y_dff.toFixed(2)}%`
              : '--'}
          </div>
        </div>
      </div>
      <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
        {fomc.spread_interpretation}
      </p>

      {/* Meeting Switcher */}
      {meetings.length > 0 ? (
        <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800/80">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {meetings.map((m, idx) => (
                <button
                  key={`${m.title}-${idx}`}
                  type="button"
                  onClick={() => setSelectedIdx(idx)}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                    idx === selectedIdx
                      ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-700 dark:text-cyan-300'
                      : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800'
                  }`}
                >
                  {idx === 0 ? '下一场' : `第 ${idx + 1} 场`} ({m.end_date})
                </button>
              ))}
            </div>
            {activeMeeting && (
              <span className="font-mono text-[11px] text-slate-400">
                成交量: {formatUsdCompact(activeMeeting.volume_usd)}
              </span>
            )}
          </div>

          {activeMeeting && (
            <>
              <div className="mb-1 text-xs font-medium text-slate-700 dark:text-slate-300">
                {activeMeeting.title}
              </div>
              <EChartBox
                option={chartOption}
                heightClass="h-44 sm:h-48"
                isDark={isDark}
                hasData={activeMeeting.outcomes.length > 0}
              />
            </>
          )}
        </div>
      ) : (
        <div className="mt-4 rounded-lg border border-dashed border-slate-300 p-4 text-center text-xs text-slate-400 dark:border-slate-700">
          暂无活跃的 Polymarket FOMC 议息市场数据
        </div>
      )}
    </div>
  );
};
