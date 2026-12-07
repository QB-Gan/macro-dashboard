import React from 'react';
import { Check, TrendingUp, X } from 'lucide-react';
import { EquitiesTrendRow } from '../../types/dashboard';
import { formatDelta, formatValue, getDeltaTextColor } from '../../utils/format';
import { TrafficBadge } from '../common/TrafficBadge';

interface EquitiesTrendTableProps {
  rows: EquitiesTrendRow[];
}

const MaStatusPill: React.FC<{ label: string; above: boolean; maVal: number }> = ({
  label,
  above,
  maVal,
}) => (
  <span
    title={`${label}: $${maVal.toFixed(2)}`}
    className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
      above
        ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
        : 'bg-rose-500/15 text-rose-600 dark:text-rose-400'
    }`}
  >
    {above ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
    <span>{label}</span>
  </span>
);

export const EquitiesTrendTable: React.FC<EquitiesTrendTableProps> = ({
  rows,
}) => {
  return (
    <section className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-4 w-4 text-cyan-500" />
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            核心标的均线顺势状态（SPY / QQQ / SOXX / NVDA）
          </h3>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          右侧顺势：站上 MA20 / MA50 / MA200 均线排列
        </span>
      </div>

      {/* Desktop Table */}
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 font-mono text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
              <th className="pb-2 font-medium">标的</th>
              <th className="pb-2 font-medium text-right">现价</th>
              <th className="pb-2 font-medium text-right">日涨跌</th>
              <th className="pb-2 font-medium text-right">20日动量</th>
              <th className="pb-2 font-medium text-center">均线位置</th>
              <th className="pb-2 font-medium text-right">52周回撤</th>
              <th className="pb-2 font-medium text-right">顺势状态</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
            {rows.map((row) => (
              <tr
                key={row.symbol}
                className="hover:bg-slate-50/80 dark:hover:bg-slate-800/30"
              >
                <td className="py-2.5 pr-3">
                  <div className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                    {row.symbol}
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    {row.name}
                  </div>
                </td>
                <td className="py-2.5 text-right font-mono text-sm font-semibold text-slate-900 tabular-nums dark:text-slate-100">
                  {formatValue(row.price, '$')}
                </td>
                <td
                  className={`py-2.5 text-right font-mono font-medium tabular-nums ${getDeltaTextColor(
                    row.change_1d_pct
                  )}`}
                >
                  {formatDelta(row.change_1d_pct, '%')}
                </td>
                <td
                  className={`py-2.5 text-right font-mono font-medium tabular-nums ${getDeltaTextColor(
                    row.mom_20d_pct
                  )}`}
                >
                  {formatDelta(row.mom_20d_pct, '%')}
                </td>
                <td className="py-2.5">
                  <div className="flex items-center justify-center gap-1">
                    <MaStatusPill label="MA20" above={row.above_ma20} maVal={row.ma20} />
                    <MaStatusPill label="MA50" above={row.above_ma50} maVal={row.ma50} />
                    <MaStatusPill label="MA200" above={row.above_ma200} maVal={row.ma200} />
                  </div>
                </td>
                <td className="py-2.5 text-right font-mono text-slate-600 tabular-nums dark:text-slate-300">
                  {row.drawdown_52w_pct.toFixed(2)}%
                </td>
                <td className="py-2.5 text-right">
                  <TrafficBadge light={row.light} label={row.trend_state} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Mobile Compact Cards */}
      <div className="grid grid-cols-1 gap-2.5 md:hidden">
        {rows.map((row) => (
          <div
            key={row.symbol}
            className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-[#0e141f]"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                  {row.symbol}
                </span>
                <span className="font-mono text-sm font-semibold text-slate-700 tabular-nums dark:text-slate-200">
                  {formatValue(row.price, '$')}
                </span>
              </div>
              <TrafficBadge light={row.light} label={row.trend_state} />
            </div>

            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums">
              <span className="text-slate-500 dark:text-slate-400">
                1D:{' '}
                <span className={getDeltaTextColor(row.change_1d_pct)}>
                  {formatDelta(row.change_1d_pct, '%')}
                </span>
              </span>
              <span className="text-slate-500 dark:text-slate-400">
                20D:{' '}
                <span className={getDeltaTextColor(row.mom_20d_pct)}>
                  {formatDelta(row.mom_20d_pct, '%')}
                </span>
              </span>
              <span className="text-slate-500 dark:text-slate-400">
                52W回撤: {row.drawdown_52w_pct.toFixed(1)}%
              </span>
            </div>

            <div className="mt-2 flex items-center gap-1.5">
              <MaStatusPill label="MA20" above={row.above_ma20} maVal={row.ma20} />
              <MaStatusPill label="MA50" above={row.above_ma50} maVal={row.ma50} />
              <MaStatusPill label="MA200" above={row.above_ma200} maVal={row.ma200} />
            </div>
          </div>
        ))}
      </div>
    </section>
  );
};
