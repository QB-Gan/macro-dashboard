import { ToneColor, TrafficLight } from '../types/dashboard';

export function formatValue(
  value: number | null | undefined,
  unit = '',
  decimals?: number
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '--';
  }

  const abs = Math.abs(value);
  let digits = decimals;
  if (digits === undefined) {
    if (unit === 'x' || unit === 'ratio') {
      digits = abs >= 10 ? 2 : 3;
    } else if (unit === '%' || unit === 'pp') {
      digits = 2;
    } else if (unit === 'bps') {
      digits = 1;
    } else if (abs >= 10000) {
      digits = 0;
    } else if (abs >= 1000) {
      digits = 1;
    } else if (abs >= 100) {
      digits = 2;
    } else if (abs >= 1) {
      digits = 2;
    } else {
      digits = 4;
    }
  }

  const formatted = value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

  if (!unit) return formatted;
  if (unit === '$') return `$${formatted}`;
  if (unit === '$B') return `$${formatted}B`;
  if (unit === '%') return `${formatted}%`;
  if (unit === 'x') return `${formatted}x`;
  return `${formatted} ${unit}`;
}

export function formatDelta(
  value: number | null | undefined,
  unit = '%',
  decimals = 2
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '--';
  }
  const sign = value > 0 ? '+' : '';
  const suffix = unit === '$B' ? 'B' : unit === 'x' ? 'x' : unit;
  return `${sign}${value.toFixed(decimals)}${suffix}`;
}

export function formatUsdCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '--';
  }
  if (Math.abs(value) >= 1_000_000_000) {
    return `$${(value / 1_000_000_000).toFixed(2)}B`;
  }
  if (Math.abs(value) >= 1_000_000) {
    return `$${(value / 1_000_000).toFixed(1)}M`;
  }
  if (Math.abs(value) >= 1_000) {
    return `$${(value / 1_000).toFixed(1)}K`;
  }
  return `$${value.toFixed(0)}`;
}

export function formatDateTimeLocal(iso: string | null | undefined): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  const hh = String(date.getHours()).padStart(2, '0');
  const mm = String(date.getMinutes()).padStart(2, '0');
  return `${y}-${m}-${d} ${hh}:${mm}`;
}

export function formatQuarterTag(dateStr: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr);
  if (!match) return dateStr;
  const year = match[1];
  const month = Number(match[2]);
  const quarter = Math.ceil(month / 3);
  return `${year} Q${quarter} (${dateStr})`;
}

export function getLightLabel(light: TrafficLight): string {
  if (light === 'green') return '绿灯顺风';
  if (light === 'yellow') return '黄灯中性';
  return '红灯警戒';
}

export function getToneBadgeClasses(tone: ToneColor): string {
  switch (tone) {
    case 'green':
      return 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30';
    case 'yellow':
      return 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30';
    case 'red':
      return 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30';
    default:
      return 'bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-500/25';
  }
}

export function getLightDotClasses(light: TrafficLight): string {
  switch (light) {
    case 'green':
      return 'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.65)]';
    case 'yellow':
      return 'bg-amber-500 shadow-[0_0_8px_rgba(245,158,11,0.65)]';
    case 'red':
      return 'bg-rose-500 shadow-[0_0_8px_rgba(244,63,94,0.65)]';
  }
}

export function getDeltaTextColor(value: number | null | undefined, inverse = false): string {
  if (value === null || value === undefined || value === 0) {
    return 'text-slate-500 dark:text-slate-400';
  }
  const positive = inverse ? value < 0 : value > 0;
  return positive
    ? 'text-emerald-600 dark:text-emerald-400'
    : 'text-rose-600 dark:text-rose-400';
}
