import React, { useState } from 'react';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Info,
  Minus,
  ShieldAlert,
} from 'lucide-react';
import { ThermometerData } from '../../types/dashboard';
import { getLightDotClasses, getToneBadgeClasses } from '../../utils/format';
import { TrafficBadge } from '../common/TrafficBadge';

interface ThermometerBannerProps {
  thermometer: ThermometerData;
}

export const ThermometerBanner: React.FC<ThermometerBannerProps> = ({
  thermometer,
}) => {
  const [showBreakdown, setShowBreakdown] = useState(true);
  const clampedScore = Math.max(0, Math.min(100, thermometer.score));
  const penaltyTotal = thermometer.penalty_total ?? 0;
  const adjustments = thermometer.adjustments ?? [];
  const drivers = thermometer.top_drivers ?? [];

  const chg5 = thermometer.score_change_5d;
  const chg20 = thermometer.score_change_20d;

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Left: Score & Regime */}
        <div className="flex items-start gap-4">
          <div
            className={`flex h-22 w-22 shrink-0 flex-col items-center justify-center rounded-2xl border px-3 py-2.5 ${
              thermometer.light === 'red'
                ? 'border-rose-500/40 bg-rose-500/10'
                : thermometer.light === 'yellow'
                ? 'border-amber-500/40 bg-amber-500/10'
                : 'border-emerald-500/40 bg-emerald-500/10'
            }`}
          >
            <span className="font-mono text-3xl font-extrabold tracking-tight text-slate-900 tabular-nums dark:text-white">
              {thermometer.score}
            </span>
            <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
              / 100 分
            </span>
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900 dark:text-white sm:text-lg">
                宏微观美元流动性温度计 v2.0
              </h2>
              <TrafficBadge
                light={thermometer.light}
                label={thermometer.regime_label}
                size="md"
                pulse
              />
              {thermometer.momentum_label && (
                <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-600 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-300">
                  {chg5 !== null && chg5 !== undefined && chg5 > 0 ? (
                    <ArrowUpRight className="h-3 w-3 text-emerald-500" />
                  ) : chg5 !== null && chg5 !== undefined && chg5 < 0 ? (
                    <ArrowDownRight className="h-3 w-3 text-rose-500" />
                  ) : (
                    <Minus className="h-3 w-3 text-slate-400" />
                  )}
                  {thermometer.momentum_label}
                  {chg20 !== null && chg20 !== undefined && (
                    <span className="ml-1 opacity-75">
                      (20D {chg20 >= 0 ? '+' : ''}
                      {chg20})
                    </span>
                  )}
                </span>
              )}
              {thermometer.coverage_active !== undefined && (
                <span className="rounded-md border border-cyan-500/25 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-cyan-700 dark:text-cyan-300">
                  覆盖 {thermometer.coverage_active}/{thermometer.coverage_total ?? 4} 支柱
                </span>
              )}
            </div>

            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              {penaltyTotal > 0 && thermometer.base_score !== undefined && (
                <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-rose-600 tabular-nums dark:text-rose-400">
                  <AlertTriangle className="h-3 w-3" />
                  基础 {thermometer.base_score} − 压力扣分 {penaltyTotal}
                </span>
              )}
              {thermometer.capped_by_guardrail && thermometer.guardrail_reason && (
                <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-700 dark:text-rose-300">
                  <ShieldAlert className="h-3 w-3" />
                  结构紧缩天花板触发：{thermometer.guardrail_reason}
                </span>
              )}
            </div>

            <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300 sm:text-sm">
              {thermometer.regime_advice}
            </p>
          </div>
        </div>

        {/* Right: Segmented 0-100 Gauge + Toggle */}
        <div className="flex flex-col gap-2 lg:w-80 lg:shrink-0">
          <div className="flex items-center justify-between font-mono text-[11px] text-slate-500 dark:text-slate-400">
            <span>0 紧缩红灯</span>
            <span>35 分化</span>
            <span>65 扩张</span>
            <span>100</span>
          </div>
          <div className="relative h-3 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
            <div className="absolute inset-0 flex">
              <div className="h-full w-[35%] bg-rose-500/25" />
              <div className="h-full w-[30%] bg-amber-500/25" />
              <div className="h-full w-[35%] bg-emerald-500/25" />
            </div>
            <div
              className={`relative h-full rounded-full transition-all duration-500 ${
                thermometer.light === 'green'
                  ? 'bg-emerald-500'
                  : thermometer.light === 'yellow'
                  ? 'bg-amber-500'
                  : 'bg-rose-500'
              }`}
              style={{ width: `${Math.max(3, clampedScore)}%` }}
            />
          </div>

          <button
            type="button"
            onClick={() => setShowBreakdown((v) => !v)}
            className="mt-1 inline-flex items-center justify-between rounded-lg border border-slate-200/90 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 dark:border-slate-700/80 dark:bg-slate-900/60 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <span className="inline-flex items-center gap-1.5">
              <Info className="h-3.5 w-3.5 text-cyan-500" />
              透明四支柱明细 &amp; 核心驱动归因
            </span>
            {showBreakdown ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Expandable 4-pillar breakdown + overlays + top drivers */}
      {showBreakdown && (
        <div className="mt-4 space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800/80">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
            {thermometer.components.map((comp) => (
              <div
                key={comp.id}
                className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-[#0e141f]"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                    {comp.name}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${getToneBadgeClasses(
                      comp.signal
                    )}`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${getLightDotClasses(
                        comp.signal
                      )}`}
                    />
                    {comp.available === false
                      ? '已降权'
                      : `权重 ${Math.round(comp.weight * 100)}%`}
                  </span>
                </div>

                <div className="mt-2 flex items-baseline justify-between gap-2">
                  <span className="font-mono text-xs font-bold text-slate-900 tabular-nums dark:text-white">
                    {comp.value_display}
                  </span>
                  <span className="shrink-0 font-mono text-xs font-semibold text-cyan-600 tabular-nums dark:text-cyan-400">
                    {comp.available === false ? 'N/A' : `${comp.score}/100`}
                  </span>
                </div>

                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                  <div
                    className={`h-full rounded-full ${
                      comp.signal === 'green'
                        ? 'bg-emerald-500'
                        : comp.signal === 'yellow'
                        ? 'bg-amber-500'
                        : 'bg-rose-500'
                    }`}
                    style={{ width: `${Math.max(4, Math.min(100, comp.score))}%` }}
                  />
                </div>

                <p className="mt-1.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
                  {comp.rule_summary}
                </p>
              </div>
            ))}
          </div>

          {adjustments.length > 0 && (
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {adjustments.map((adj) => (
                <div
                  key={adj.id}
                  className={`rounded-xl border p-3 ${
                    adj.active
                      ? 'border-rose-500/30 bg-rose-500/5 dark:border-rose-500/30 dark:bg-rose-950/20'
                      : 'border-slate-200/80 bg-slate-50/50 dark:border-slate-800 dark:bg-[#0e141f]/70'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                      非对称风控校正 · {adj.name}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${getToneBadgeClasses(
                        adj.signal
                      )}`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${getLightDotClasses(
                          adj.signal
                        )}`}
                      />
                      {adj.penalty > 0 ? `扣 ${adj.penalty} 分` : '未触发 (0 扣分)'}
                    </span>
                  </div>
                  <div className="mt-1.5 font-mono text-xs font-bold text-slate-900 tabular-nums dark:text-white">
                    {adj.value_display}
                  </div>
                  <p className="mt-1 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
                    {adj.rule_summary}
                  </p>
                </div>
              ))}
            </div>
          )}

          {/* Top Drivers Attribution Strip */}
          {drivers.length > 0 && (
            <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 p-3 dark:border-slate-800 dark:bg-[#0d131d]">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-slate-800 dark:text-slate-100">
                  核心驱动归因 · Top {Math.min(6, drivers.length)}
                </span>
                <span className="font-mono text-[10px] text-slate-400">
                  贡献 = 方向符号 × 1Y z-score × 指标权重（红=推紧 · 绿=推松）
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
                {drivers.slice(0, 6).map((drv) => {
                  const isTight = drv.direction === 'tightening';
                  const isEase = drv.direction === 'easing';
                  const barWidth = Math.min(100, Math.abs(drv.impact) * 35);
                  return (
                    <div
                      key={drv.id}
                      title={`名义权重 ${drv.weight_pct}% · 1Y z-score ${drv.z_score >= 0 ? '+' : ''}${drv.z_score} · 5Y分位 ${drv.percentile_5y ?? '--'}%`}
                      className="rounded-lg border border-slate-200/70 bg-white px-2.5 py-2 dark:border-slate-800 dark:bg-[#131a26]"
                    >
                      <div className="flex items-center justify-between gap-1 text-[11px]">
                        <span className="truncate font-semibold text-slate-800 dark:text-slate-100">
                          {drv.name}
                        </span>
                        <span
                          className={`shrink-0 font-mono font-bold tabular-nums ${
                            isTight
                              ? 'text-rose-600 dark:text-rose-400'
                              : isEase
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : 'text-slate-500'
                          }`}
                        >
                          {drv.impact >= 0 ? '+' : ''}
                          {drv.impact.toFixed(2)}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                        <span>{drv.value_display}</span>
                        <span>
                          z {drv.z_score >= 0 ? '+' : ''}
                          {drv.z_score} · W {drv.weight_pct}%
                          {drv.percentile_5y !== null ? ` · P${Math.round(drv.percentile_5y)}` : ''}
                        </span>
                      </div>
                      <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                        <div
                          className={`h-full rounded-full ${
                            isTight
                              ? 'bg-rose-500'
                              : isEase
                              ? 'bg-emerald-500'
                              : 'bg-slate-400'
                          }`}
                          style={{ width: `${Math.max(8, barWidth)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
