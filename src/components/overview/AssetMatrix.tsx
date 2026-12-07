import React from 'react';
import { ArrowUpRight } from 'lucide-react';
import {
  MatrixAssetKey,
  MatrixCardData,
  TabId,
} from '../../types/dashboard';
import { TrafficBadge } from '../common/TrafficBadge';

interface AssetMatrixProps {
  matrix: Record<MatrixAssetKey, MatrixCardData>;
  onNavigate: (tab: TabId) => void;
}

const CARD_ORDER: { key: MatrixAssetKey; targetTab: TabId }[] = [
  { key: 'equities', targetTab: 'equities' },
  { key: 'gold', targetTab: 'gold' },
  { key: 'crypto', targetTab: 'crypto' },
  { key: 'mstz', targetTab: 'crypto' },
];

export const AssetMatrix: React.FC<AssetMatrixProps> = ({
  matrix,
  onNavigate,
}) => {
  return (
    <section>
      <div className="mb-2.5 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          四大资产顺势矩阵（点击直达详情）
        </h3>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {CARD_ORDER.map(({ key, targetTab }) => {
          const card = matrix[key];
          if (!card) return null;

          return (
            <button
              key={key}
              type="button"
              onClick={() => onNavigate(targetTab)}
              className="group flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-4 text-left shadow-sm transition-all hover:-translate-y-0.5 hover:border-cyan-500/40 hover:shadow-md dark:border-slate-800 dark:bg-[#131a26] dark:hover:border-cyan-500/40"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5">
                      <span className="text-sm font-bold text-slate-900 dark:text-white">
                        {card.title}
                      </span>
                      <ArrowUpRight className="h-3.5 w-3.5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-cyan-400" />
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                      {card.tickers}
                    </div>
                  </div>
                  <TrafficBadge light={card.light} label={card.trend_label} />
                </div>

                <div className="mt-3 font-mono text-base font-bold text-slate-900 tabular-nums dark:text-slate-100">
                  {card.primary_metric}
                </div>

                {card.secondary_badges.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {card.secondary_badges.map((badge, idx) => (
                      <span
                        key={idx}
                        className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:bg-slate-800/90 dark:text-slate-300"
                      >
                        {badge}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <p className="mt-3 border-t border-slate-100 pt-2.5 text-xs leading-relaxed text-slate-600 dark:border-slate-800/80 dark:text-slate-400">
                {card.summary}
              </p>
            </button>
          );
        })}
      </div>
    </section>
  );
};
