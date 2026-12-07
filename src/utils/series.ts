import { TimeframeKey } from '../types/dashboard';

export function filterSeriesByTimeframe(
  points: [string, number][],
  timeframe: TimeframeKey
): [string, number][] {
  if (!points.length || timeframe === 'MAX') {
    return points;
  }

  const lastDateStr = points[points.length - 1][0];
  const lastDate = new Date(lastDateStr);
  if (Number.isNaN(lastDate.getTime())) {
    return points;
  }

  const cutoff = new Date(lastDate);
  switch (timeframe) {
    case '3M':
      cutoff.setMonth(cutoff.getMonth() - 3);
      break;
    case '1Y':
      cutoff.setFullYear(cutoff.getFullYear() - 1);
      break;
    case '3Y':
      cutoff.setFullYear(cutoff.getFullYear() - 3);
      break;
    case '5Y':
      cutoff.setFullYear(cutoff.getFullYear() - 5);
      break;
  }

  const cutoffIso = cutoff.toISOString().slice(0, 10);
  const filtered = points.filter(([date]) => date >= cutoffIso);
  return filtered.length >= 2 ? filtered : points;
}

export function computeMovingAverage(
  points: [string, number][],
  windowSize: number
): (number | null)[] {
  const result: (number | null)[] = [];
  let rollingSum = 0;

  for (let i = 0; i < points.length; i += 1) {
    rollingSum += points[i][1];
    if (i >= windowSize) {
      rollingSum -= points[i - windowSize][1];
    }
    if (i >= windowSize - 1) {
      result.push(Number((rollingSum / windowSize).toFixed(4)));
    } else {
      result.push(null);
    }
  }
  return result;
}

/**
 * Align two [date, value] series on a unified sorted date axis with forward-fill
 * for differing frequencies (e.g., weekly FRED Net Liquidity vs daily SPY/BTC).
 */
export function alignDualSeries(
  leftPoints: [string, number][],
  rightPoints: [string, number][],
  timeframe: TimeframeKey
): {
  dates: string[];
  leftValues: (number | null)[];
  rightValues: (number | null)[];
} {
  if (!leftPoints.length && !rightPoints.length) {
    return { dates: [], leftValues: [], rightValues: [] };
  }

  const leftFiltered = filterSeriesByTimeframe(leftPoints, timeframe);
  const rightFiltered = filterSeriesByTimeframe(rightPoints, timeframe);

  const leftMap = new Map<string, number>(leftFiltered);
  const rightMap = new Map<string, number>(rightFiltered);

  const dateSet = new Set<string>();
  for (const [d] of leftFiltered) dateSet.add(d);
  for (const [d] of rightFiltered) dateSet.add(d);

  const dates = Array.from(dateSet).sort();
  const minOverlapDate =
    leftFiltered.length && rightFiltered.length
      ? leftFiltered[0][0] > rightFiltered[0][0]
        ? leftFiltered[0][0]
        : rightFiltered[0][0]
      : dates[0] ?? '';

  const trimmedDates = dates.filter((d) => d >= minOverlapDate);
  const finalDates = trimmedDates.length >= 5 ? trimmedDates : dates;

  let lastLeft: number | null = null;
  let lastRight: number | null = null;

  const leftValues: (number | null)[] = [];
  const rightValues: (number | null)[] = [];

  for (const d of finalDates) {
    const lv = leftMap.get(d);
    if (lv !== undefined) lastLeft = lv;
    const rv = rightMap.get(d);
    if (rv !== undefined) lastRight = rv;

    leftValues.push(lastLeft);
    rightValues.push(lastRight);
  }

  return { dates: finalDates, leftValues, rightValues };
}

export function normalizeSeriesTo100(values: (number | null)[]): (number | null)[] {
  const firstValid = values.find((v): v is number => v !== null && v !== 0);
  if (firstValid === undefined) return values;
  return values.map((v) =>
    v === null ? null : Number(((v / firstValid) * 100).toFixed(2))
  );
}

export function computePearsonCorrelation(
  xs: (number | null)[],
  ys: (number | null)[]
): number | null {
  const pairs: [number, number][] = [];
  const len = Math.min(xs.length, ys.length);
  for (let i = 0; i < len; i += 1) {
    const x = xs[i];
    const y = ys[i];
    if (x !== null && y !== null && Number.isFinite(x) && Number.isFinite(y)) {
      pairs.push([x, y]);
    }
  }
  if (pairs.length < 5) return null;

  const n = pairs.length;
  let sumX = 0;
  let sumY = 0;
  for (const [x, y] of pairs) {
    sumX += x;
    sumY += y;
  }
  const meanX = sumX / n;
  const meanY = sumY / n;

  let num = 0;
  let denX = 0;
  let denY = 0;
  for (const [x, y] of pairs) {
    const dx = x - meanX;
    const dy = y - meanY;
    num += dx * dy;
    denX += dx * dx;
    denY += dy * dy;
  }

  const denom = Math.sqrt(denX * denY);
  if (denom === 0) return null;
  return Number((num / denom).toFixed(3));
}
