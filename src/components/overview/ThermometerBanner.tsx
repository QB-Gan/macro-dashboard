import React, { useState } from 'react';
import { AlertTriangle, ChevronDown, ChevronUp, Info } from 'lucide-react';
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

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Left: Score & Regime */}
        <div className="flex items-start gap-4">
          <div className="flex h-20 w-20 shrink-0 flex-col items-center justify-center rounded-2xl border border-slate-200 bg-slate-50 dark:border-slate-700/80 dark:bg-[#0b0f17]">
            <span className="font-mono text-3xl font-extrabold tracking-tight text-slate-900 tabular-nums dark:text-white">
              {thermometer.score}
            </span>
            <span className="font-mono text-[10px] text-slate-400">
              / 100 分
            </span>
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900 dark:text-white sm:text-lg">
                宏观流动性总闸温度计
              </h2>
              <TrafficBadge
                light={thermometer.light}
                label={thermometer.regime_label}
                size="md"
                pulse
              />
              {penaltyTotal > 0 && thermometer.base_score !== undefined && (
                <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-rose-600 tabular-nums dark:text-rose-400">
                  <AlertTriangle className="h-3 w-3" />
                  基础 {thermometer.base_score} − 压力扣分 {penaltyTotal}
                </span>
              )}
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-300 sm:text-sm">
              {thermometer.regime_advice}
            </p>
          </div>
        </div>

        {/* Right: Segmented 0-100 Gauge + Toggle */}
        <div className="flex flex-col gap-2 lg:w-80 lg:shrink-0">
          <div className="flex items-center justify-between font-mono text-[11px] text-slate-500 dark:text-slate-400">
            <span>0 红灯防守</span>
            <span>35 中性</span>
            <span>65 顺风</span>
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
              style={{ width: `${clampedScore}%` }}
            />
          </div>

          <button
            type="button"
            onClick={() => setShowBreakdown((v) => !v)}
            className="mt-1 inline-flex items-center justify-between rounded-lg border border-slate-200/90 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 dark:border-slate-700/80 dark:bg-slate-900/60 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <span className="inline-flex items-center gap-1.5">
              <Info className="h-3.5 w-3.5 text-cyan-500" />
              透明打分明细（非黑盒加权）
            </span>
            {showBreakdown ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Expandable 4-component breakdown + non-symmetric overlay penalties */}
      {showBreakdown && (
        <div className="mt-4 space-y-2.5 border-t border-slate-100 pt-4 dark:border-slate-800/80">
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
                    权重 {comp.weight <= 1 ? Math.round(comp.weight * 100) : comp.weight}%
                  </span>
                </div>

                <div className="mt-2 flex items-baseline justify-between gap-2">
                  <span className="font-mono text-sm font-bold text-slate-900 tabular-nums dark:text-white">
                    {comp.value_display}
                  </span>
                  <span className="font-mono text-xs font-semibold text-cyan-600 tabular-nums dark:text-cyan-400">
                    子分 {comp.score}/100
                  </span>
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
        </div>
      )}
    </section>
  );
};
