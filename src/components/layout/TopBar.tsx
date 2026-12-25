import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  Moon,
  RefreshCw,
  Sun,
  X,
} from 'lucide-react';
import {
  DashboardData,
  LiveRefreshState,
  TabId,
} from '../../types/dashboard';
import {
  formatDateTimeLocal,
  getLightDotClasses,
  getToneBadgeClasses,
} from '../../utils/format';

interface TopBarProps {
  dashboard: DashboardData | null;
  live: LiveRefreshState;
  isDark: boolean;
  onToggleTheme: () => void;
  onLiveRefresh: () => void;
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  dashboard,
  live,
  isDark,
  onToggleTheme,
  onLiveRefresh,
  activeTab,
  onSelectTab,
}) => {
  const [showHealth, setShowHealth] = useState(false);

  const thermo = dashboard?.thermometer;
  const status = dashboard?.data_status;
  const hasWarnings = (status?.warnings?.length ?? 0) > 0;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur-md dark:border-slate-800/90 dark:bg-[#0b0f17]/90">
      <div className="mx-auto flex h-14 max-w-[1600px] items-center justify-between gap-2 px-3 sm:px-5">
        {/* Left: Brand & Update Time */}
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            onClick={() => onSelectTab('overview')}
            className="flex items-center gap-2 text-left"
          >
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-emerald-500 text-white shadow-sm shadow-cyan-500/20">
              <Activity className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="truncate text-sm font-bold tracking-tight text-slate-900 dark:text-slate-100">
                  宏观流动性顺势看板
                </span>
                {status?.is_demo && (
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-600 dark:text-amber-400">
                    DEMO
                  </span>
                )}
              </div>
              <p className="hidden truncate font-mono text-[11px] text-slate-500 dark:text-slate-400 sm:block">
                快照更新: {formatDateTimeLocal(dashboard?.generated_at)}
                {live.lastUpdatedAt && (
                  <span className="ml-2 text-cyan-600 dark:text-cyan-400">
                    · 实时微调 {formatDateTimeLocal(live.lastUpdatedAt).slice(11)}
                  </span>
                )}
              </p>
            </div>
          </button>
        </div>

        {/* Right: Thermometer Pill + Health + Overlay Lab (mobile) + Live Refresh + Theme */}
        <div className="flex items-center gap-1.5 sm:gap-2">
          {thermo && (
            <button
              type="button"
              onClick={() => onSelectTab('overview')}
              title={`宏观总闸温度计: ${thermo.score}/100 (${thermo.regime_label})`}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold tabular-nums transition-opacity hover:opacity-90 ${getToneBadgeClasses(
                thermo.light
              )}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${getLightDotClasses(
                  thermo.light
                )}`}
              />
              <span className="font-mono">{thermo.score}</span>
              <span className="hidden sm:inline">/100</span>
            </button>
          )}

          {/* Mobile quick access to Dual-Axis Overlay Lab */}
          <button
            type="button"
            onClick={() => onSelectTab('lab')}
            title="双轴叠加实验室"
            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1.5 text-xs font-medium transition-colors lg:hidden ${
              activeTab === 'lab'
                ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-600 dark:text-cyan-300'
                : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <FlaskConical className="h-3.5 w-3.5" />
            <span className="hidden xs:inline">叠加</span>
          </button>

          {/* Data Source Health Pill */}
          {status && (
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowHealth((v) => !v)}
                className={`hidden items-center gap-1 rounded-lg border px-2 py-1.5 text-xs font-medium sm:inline-flex ${
                  hasWarnings
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400'
                    : 'border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
                }`}
              >
                {hasWarnings ? (
                  <AlertTriangle className="h-3.5 w-3.5" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                )}
                <span className="font-mono">{status.ok_sources.length}</span>
                <span>源</span>
              </button>

              {showHealth && (
                <div className="absolute right-0 top-11 z-50 w-72 rounded-xl border border-slate-200 bg-white p-3 shadow-xl dark:border-slate-700 dark:bg-[#131a26]">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                      数据源状态 ({formatDateTimeLocal(dashboard?.generated_at)})
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowHealth(false)}
                      className="rounded p-0.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="space-y-2 text-xs">
                    <div>
                      <div className="mb-1 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                        正常数据源 ({status.ok_sources.length})
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {status.ok_sources.map((src) => (
                          <span
                            key={src}
                            className="rounded bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-700 dark:text-emerald-300"
                          >
                            {src}
                          </span>
                        ))}
                      </div>
                    </div>
                    {(status.stale_sources?.length ?? 0) > 0 && (
                      <div>
                        <div className="mb-1 text-[11px] font-medium text-cyan-600 dark:text-cyan-400">
                          快照延续保留 ({status.stale_sources?.length})
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {status.stale_sources?.map((s) => (
                            <span
                              key={s}
                              className="rounded bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[10px] text-cyan-700 dark:text-cyan-300"
                            >
                              {s}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                    {hasWarnings && (
                      <div>
                        <div className="mb-1 text-[11px] font-medium text-amber-600 dark:text-amber-400">
                          告警/降级 ({status.warnings.length})
                        </div>
                        <ul className="max-h-28 space-y-1 overflow-y-auto text-[11px] text-slate-600 dark:text-slate-300">
                          {status.warnings.map((w, idx) => (
                            <li key={idx} className="leading-snug">
                              • {w}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Live Refresh Button */}
          <button
            type="button"
            onClick={onLiveRefresh}
            disabled={live.isRefreshing}
            title="直连拉取最新 Fear & Greed、DefiLlama 稳定币与 Polymarket FOMC 概率"
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1.5 text-xs font-medium text-cyan-700 transition-colors hover:bg-cyan-500/20 disabled:opacity-50 dark:text-cyan-300"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${live.isRefreshing ? 'animate-spin' : ''}`}
            />
            <span className="hidden sm:inline">
              {live.isRefreshing ? '同步中' : '实时微调'}
            </span>
          </button>

          {/* Theme Toggle */}
          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={isDark ? '切换浅色模式' : '切换暗色模式'}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 text-slate-600 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {isDark ? (
              <Sun className="h-4 w-4 text-amber-400" />
            ) : (
              <Moon className="h-4 w-4 text-slate-700" />
            )}
          </button>
        </div>
      </div>
    </header>
  );
};
