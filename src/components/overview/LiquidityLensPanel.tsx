import React from 'react';
import { Compass, Layers, Scale, Zap } from 'lucide-react';
import { LiquidityLensData } from '../../types/dashboard';
import { getToneBadgeClasses } from '../../utils/format';

interface LiquidityLensPanelProps {
  lens: LiquidityLensData;
}

const fmtSignedB = (v: number | null | undefined): string => {
  if (v === null || v === undefined) return '--';
  return `${v >= 0 ? '+' : ''}$${v.toFixed(0)}B`;
};

export const LiquidityLensPanel: React.FC<LiquidityLensPanelProps> = ({ lens }) => {
  const { quantity: q, price: p, structure: s, synthesis } = lens;

  const rows: Array<{ key: 'easing' | 'neutral' | 'tightening'; label: string }> = [
    { key: 'easing', label: '结构宽松' },
    { key: 'neutral', label: '结构中性' },
    { key: 'tightening', label: '结构紧缩' },
  ];
  const cols: Array<{ key: 'injecting' | 'neutral' | 'draining'; label: string }> = [
    { key: 'injecting', label: '战术注入' },
    { key: 'neutral', label: '战术持平' },
    { key: 'draining', label: '战术抽走' },
  ];

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-[#131a26] sm:p-5">
      <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Compass className="h-4.5 w-4.5 text-cyan-500" />
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              流动性三维透镜 · 量 (Q) / 价 (P) / 构 (S) &amp; 双引擎矩阵
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              三条独立轴不强行折叠成一个数字，一眼识破“总量走平但缓冲耗尽+融资吃紧”的隐蔽紧缩
            </p>
          </div>
        </div>
        <span
          className={`rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold ${getToneBadgeClasses(
            synthesis.structural_stance === 'tightening'
              ? 'red'
              : synthesis.structural_stance === 'easing'
              ? 'green'
              : 'yellow'
          )}`}
        >
          双引擎：{synthesis.cell_label}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Q · Quantity */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f] lg:col-span-3">
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-900 dark:text-white">
                <Scale className="h-3.5 w-3.5 text-cyan-500" />
                Q · 量 (Quantity)
              </span>
              <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getToneBadgeClasses(q.tone)}`}>
                {q.status_label}
              </span>
            </div>
            <div className="mt-3 space-y-1.5 font-mono text-xs tabular-nums">
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">准备金缓冲</span>
                <span className={`font-bold ${(q.reserve_buffer_pct ?? 99) < 12 ? 'text-rose-500' : 'text-slate-900 dark:text-white'}`}>
                  {q.reserve_buffer_pct !== null ? `${q.reserve_buffer_pct.toFixed(2)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">银行准备金</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {q.bank_reserves_usd_b !== null ? `$${(q.bank_reserves_usd_b / 1000).toFixed(2)}T` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">ON RRP 垫</span>
                <span className={`font-bold ${q.rrp_depleted ? 'text-rose-500' : 'text-emerald-500'}`}>
                  {q.rrp_usd_b !== null ? `$${q.rrp_usd_b.toFixed(2)}B` : '--'}
                  {q.rrp_depleted ? ' (耗尽)' : ''}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">WALCL 6M</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {fmtSignedB(q.walcl_6m_usd_b)}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">SRF 90D非零</span>
                <span className={`font-bold ${q.srf_nonzero_90d_pct >= 6 ? 'text-amber-500' : 'text-slate-800 dark:text-slate-200'}`}>
                  {q.srf_nonzero_90d_pct.toFixed(1)}%
                </span>
              </div>
            </div>
          </div>
          <p className="mt-2.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
            {q.summary}
          </p>
        </div>

        {/* P · Price */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f] lg:col-span-3">
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-900 dark:text-white">
                <Zap className="h-3.5 w-3.5 text-amber-500" />
                P · 价 (Price)
              </span>
              <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getToneBadgeClasses(p.tone)}`}>
                {p.status_label}
              </span>
            </div>
            <div className="mt-3 space-y-1.5 font-mono text-xs tabular-nums">
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">10Y 实际利率</span>
                <span className={`font-bold ${(p.tips_10y_pct ?? 0) >= 2.35 ? 'text-rose-500' : 'text-slate-900 dark:text-white'}`}>
                  {p.tips_10y_pct !== null ? `${p.tips_10y_pct.toFixed(2)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">2Y − EFFR</span>
                <span className={`font-bold ${(p.spread_2y_effr_bps ?? 0) >= 25 ? 'text-rose-500' : 'text-emerald-500'}`}>
                  {p.spread_2y_effr_bps !== null ? `${p.spread_2y_effr_bps >= 0 ? '+' : ''}${p.spread_2y_effr_bps} bps` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">下次加息定价</span>
                <span className={`font-bold ${(p.next_hike_prob_pct ?? 0) >= 50 ? 'text-rose-500' : 'text-slate-800 dark:text-slate-200'}`}>
                  {p.next_hike_prob_pct !== null ? `${p.next_hike_prob_pct.toFixed(1)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">10Y / EFFR</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {p.us10y_pct !== null ? `${p.us10y_pct.toFixed(2)}%` : '--'} / {p.effr_pct !== null ? `${p.effr_pct.toFixed(2)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">10Y−2Y 斜率</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {p.curve_10y2y_bps !== null ? `${p.curve_10y2y_bps >= 0 ? '+' : ''}${p.curve_10y2y_bps} bps` : '--'}
                </span>
              </div>
            </div>
          </div>
          <p className="mt-2.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
            {p.summary}
          </p>
        </div>

        {/* S · Structure */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f] lg:col-span-3">
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-900 dark:text-white">
                <Layers className="h-3.5 w-3.5 text-violet-500" />
                S · 构 (Structure)
              </span>
              <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getToneBadgeClasses(s.tone)}`}>
                {s.status_label}
              </span>
            </div>
            <div className="mt-3 space-y-1.5 font-mono text-xs tabular-nums">
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">SOFR − IORB</span>
                <span className={`font-bold ${(s.sofr_iorb_bps ?? -99) >= 0 ? 'text-rose-500' : 'text-emerald-500'}`}>
                  {s.sofr_iorb_bps !== null ? `${s.sofr_iorb_bps >= 0 ? '+' : ''}${s.sofr_iorb_bps.toFixed(1)} bps` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">银行现金缓冲</span>
                <span className={`font-bold ${(s.bank_cash_buffer_pct ?? 99) < 12.2 ? 'text-rose-500' : 'text-slate-900 dark:text-white'}`}>
                  {s.bank_cash_buffer_pct !== null ? `${s.bank_cash_buffer_pct.toFixed(2)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">Daily TGA</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {s.tga_usd_b !== null ? `$${s.tga_usd_b.toFixed(1)}B` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">国库券短债占比</span>
                <span className={`font-bold ${(s.bills_share_pct ?? 0) >= 22 ? 'text-amber-500' : 'text-slate-800 dark:text-slate-200'}`}>
                  {s.bills_share_pct !== null ? `${s.bills_share_pct.toFixed(2)}%` : '--'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 dark:text-slate-400">CP−Tbill / 大小行</span>
                <span className="font-semibold text-slate-800 dark:text-slate-200">
                  {s.cp_tbill_bps !== null ? `${s.cp_tbill_bps.toFixed(0)}bp` : '--'} / {s.bank_cash_tiering_pp !== null ? `${s.bank_cash_tiering_pp.toFixed(2)}pp` : '--'}
                </span>
              </div>
            </div>
          </div>
          <p className="mt-2.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
            {s.summary}
          </p>
        </div>

        {/* 3×3 Synthesis Matrix */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-[#0e141f] lg:col-span-3">
          <div>
            <div className="mb-2 text-xs font-bold text-slate-900 dark:text-white">
              结构立场 × 战术脉冲 (3×3)
            </div>
            <div className="grid grid-cols-4 gap-1 text-center font-mono text-[10px]">
              <div />
              {cols.map((c) => (
                <div key={c.key} className="py-1 text-slate-500 dark:text-slate-400">
                  {c.label.replace('战术', '')}
                </div>
              ))}
              {rows.map((r) => (
                <React.Fragment key={r.key}>
                  <div className="flex items-center justify-end pr-1 text-slate-500 dark:text-slate-400">
                    {r.label.replace('结构', '')}
                  </div>
                  {cols.map((c) => {
                    const active =
                      synthesis.structural_stance === r.key &&
                      synthesis.tactical_pulse === c.key;
                    const activeColor =
                      r.key === 'tightening'
                        ? 'border-rose-500 bg-rose-500/20 text-rose-600 dark:text-rose-300 ring-1 ring-rose-500/50'
                        : r.key === 'easing'
                        ? 'border-emerald-500 bg-emerald-500/20 text-emerald-600 dark:text-emerald-300 ring-1 ring-emerald-500/50'
                        : 'border-amber-500 bg-amber-500/20 text-amber-600 dark:text-amber-300 ring-1 ring-amber-500/50';
                    return (
                      <div
                        key={c.key}
                        className={`rounded-md border py-2 font-bold transition ${
                          active
                            ? activeColor
                            : 'border-slate-200/70 bg-white/60 text-slate-400 dark:border-slate-800 dark:bg-slate-900/40 dark:text-slate-600'
                        }`}
                      >
                        {active ? '● 当前' : '·'}
                      </div>
                    );
                  })}
                </React.Fragment>
              ))}
            </div>
          </div>
          <p className="mt-2.5 text-[11px] leading-snug text-slate-600 dark:text-slate-300">
            {synthesis.summary}
          </p>
        </div>
      </div>
    </section>
  );
};
