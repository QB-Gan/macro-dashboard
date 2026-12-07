import React, { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import type { EChartsOption } from 'echarts';

interface EChartBoxProps {
  option: EChartsOption;
  heightClass?: string;
  isDark: boolean;
  emptyText?: string;
  hasData?: boolean;
}

export const EChartBox: React.FC<EChartBoxProps> = ({
  option,
  heightClass = 'h-56 sm:h-64',
  isDark,
  emptyText = '暂无历史序列数据',
  hasData = true,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !hasData) return;

    const chart = echarts.init(el, isDark ? undefined : undefined, {
      renderer: 'canvas',
    });
    chartRef.current = chart;

    const observer = new ResizeObserver(() => {
      if (chartRef.current && !chartRef.current.isDisposed()) {
        chartRef.current.resize();
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      if (chartRef.current && !chartRef.current.isDisposed()) {
        chartRef.current.dispose();
      }
      chartRef.current = null;
    };
  }, [hasData, isDark]);

  useEffect(() => {
    if (!hasData || !chartRef.current || chartRef.current.isDisposed()) return;
    chartRef.current.setOption(option, { notMerge: true, lazyUpdate: true });
  }, [option, hasData]);

  if (!hasData) {
    return (
      <div
        className={`flex ${heightClass} w-full items-center justify-center rounded-lg border border-dashed border-slate-300/70 bg-slate-50/50 text-xs text-slate-400 dark:border-slate-700/70 dark:bg-slate-900/30 dark:text-slate-500`}
      >
        {emptyText}
      </div>
    );
  }

  return <div ref={containerRef} className={`${heightClass} w-full`} />;
};
