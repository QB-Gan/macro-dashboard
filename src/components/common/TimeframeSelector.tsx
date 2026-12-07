import React from 'react';
import { TimeframeKey } from '../../types/dashboard';

const OPTIONS: TimeframeKey[] = ['3M', '1Y', '3Y', '5Y', 'MAX'];

interface TimeframeSelectorProps {
  value: TimeframeKey;
  onChange: (tf: TimeframeKey) => void;
  size?: 'xs' | 'sm';
}

export const TimeframeSelector: React.FC<TimeframeSelectorProps> = ({
  value,
  onChange,
  size = 'xs',
}) => {
  return (
    <div
      className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-100/80 p-0.5 dark:border-slate-700/80 dark:bg-slate-900/80"
      role="group"
      aria-label="时间周期选择"
    >
      {OPTIONS.map((tf) => {
        const active = tf === value;
        return (
          <button
            key={tf}
            type="button"
            onClick={() => onChange(tf)}
            className={`rounded-md font-mono font-medium transition-colors ${
              size === 'xs' ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs'
            } ${
              active
                ? 'bg-white text-slate-900 shadow-sm dark:bg-cyan-500/20 dark:text-cyan-300'
                : 'text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'
            }`}
          >
            {tf}
          </button>
        );
      })}
    </div>
  );
};
