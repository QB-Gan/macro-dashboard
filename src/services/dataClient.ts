import {
  DashboardData,
  FomcMeeting,
  FomcOutcome,
  HistoryFile,
  LiveRefreshState,
  ModuleId,
} from '../types/dashboard';

const historyCache = new Map<ModuleId, HistoryFile>();

async function fetchJsonWithTimeout<T>(
  url: string,
  timeoutMs = 7000,
  noStore = false
): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      signal: controller.signal,
      cache: noStore ? 'no-store' : 'default',
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} for ${url}`);
    }
    return (await res.json()) as T;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function fetchDashboardSnapshot(): Promise<DashboardData> {
  return fetchJsonWithTimeout<DashboardData>('./data/dashboard.json', 10000, true);
}

export async function fetchHistoryModule(
  module: ModuleId,
  force = false
): Promise<HistoryFile> {
  if (!force && historyCache.has(module)) {
    return historyCache.get(module)!;
  }
  const data = await fetchJsonWithTimeout<HistoryFile>(
    `./data/history/${module}.json`,
    12000,
    force
  );
  if (Object.keys(data).length > 0) {
    historyCache.set(module, data);
  }
  return data;
}

export async function fetchAllHistories(
  force = false
): Promise<Record<ModuleId, HistoryFile>> {
  const modules: ModuleId[] = ['macro', 'equities', 'gold', 'crypto'];
  const results = await Promise.all(
    modules.map((mod) =>
      fetchHistoryModule(mod, force).catch(() => ({} as HistoryFile))
    )
  );
  return {
    macro: results[0],
    equities: results[1],
    gold: results[2],
    crypto: results[3],
  };
}

interface FearGreedApiResponse {
  data?: {
    value?: string;
    value_classification?: string;
  }[];
}

interface DefiLlamaStablecoinPoint {
  date: string | number;
  totalCirculating?: { peggedUSD?: number };
  totalCirculatingUSD?: { peggedUSD?: number };
}

interface PolymarketMarket {
  groupItemTitle?: string;
  question?: string;
  outcomePrices?: string | string[];
  outcomes?: string | string[];
  active?: boolean;
  closed?: boolean;
}

interface PolymarketEvent {
  title?: string;
  slug?: string;
  endDate?: string;
  volume?: number | string;
  markets?: PolymarketMarket[];
}

interface CoinGeckoGlobalResponse {
  data?: {
    market_cap_percentage?: {
      btc?: number;
    };
  };
}

interface CoinGeckoPriceResponse {
  bitcoin?: {
    usd?: number;
  };
}

function translateFomcOutcomeLabel(raw: string): string {
  const lower = raw.toLowerCase();
  if (lower.includes('50') && (lower.includes('cut') || lower.includes('decrease'))) {
    return '降息 50+ bp';
  }
  if (lower.includes('25') && (lower.includes('cut') || lower.includes('decrease'))) {
    return '降息 25 bp';
  }
  if (lower.includes('no change') || lower.includes('hold') || lower.includes('unchanged')) {
    return '维持利率不变';
  }
  if (lower.includes('25') && (lower.includes('hike') || lower.includes('increase'))) {
    return '加息 25+ bp';
  }
  if (lower.includes('hike') || lower.includes('increase')) {
    return '加息';
  }
  if (lower.includes('cut') || lower.includes('decrease')) {
    return '降息';
  }
  return raw;
}

function parseYesProbability(market: PolymarketMarket): number | null {
  try {
    const rawPrices =
      typeof market.outcomePrices === 'string'
        ? (JSON.parse(market.outcomePrices) as string[])
        : market.outcomePrices;
    const rawOutcomes =
      typeof market.outcomes === 'string'
        ? (JSON.parse(market.outcomes) as string[])
        : market.outcomes;
    if (!Array.isArray(rawPrices) || rawPrices.length === 0) return null;
    let idx = 0;
    if (Array.isArray(rawOutcomes)) {
      const yesIdx = rawOutcomes.findIndex((o) => String(o).toLowerCase() === 'yes');
      if (yesIdx !== -1 && yesIdx < rawPrices.length) {
        idx = yesIdx;
      }
    }
    const yesProb = Number(rawPrices[idx]);
    if (!Number.isFinite(yesProb)) return null;
    return Number((yesProb * 100).toFixed(1));
  } catch {
    return null;
  }
}

export async function runClientLiveRefresh(): Promise<Partial<LiveRefreshState>> {
  const updatedSources: string[] = [];
  const patch: Partial<LiveRefreshState> = {
    lastUpdatedAt: new Date().toISOString(),
    updatedSources,
  };

  const [fngRes, stableRes, polyRes, cgPriceRes, cgGlobalRes] =
    await Promise.allSettled([
      fetchJsonWithTimeout<FearGreedApiResponse>(
        'https://api.alternative.me/fng/?limit=1',
        6000
      ),
      fetchJsonWithTimeout<DefiLlamaStablecoinPoint[]>(
        'https://stablecoins.llama.fi/stablecoincharts/all',
        8000
      ),
      fetchJsonWithTimeout<PolymarketEvent[]>(
        'https://gamma-api.polymarket.com/events?active=true&closed=false&limit=60',
        6000
      ),
      fetchJsonWithTimeout<CoinGeckoPriceResponse>(
        'https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd',
        6000
      ),
      fetchJsonWithTimeout<CoinGeckoGlobalResponse>(
        'https://api.coingecko.com/api/v3/global',
        6000
      ),
    ]);

  if (fngRes.status === 'fulfilled' && fngRes.value.data?.[0]) {
    const val = Number(fngRes.value.data[0].value);
    if (Number.isFinite(val)) {
      patch.fearGreedValue = val;
      patch.fearGreedLabel = fngRes.value.data[0].value_classification ?? null;
      updatedSources.push('Fear&Greed');
    }
  }

  if (
    stableRes.status === 'fulfilled' &&
    Array.isArray(stableRes.value) &&
    stableRes.value.length >= 31
  ) {
    const arr = stableRes.value;
    const getUsd = (pt: DefiLlamaStablecoinPoint): number | null => {
      const val =
        pt.totalCirculatingUSD?.peggedUSD ?? pt.totalCirculating?.peggedUSD;
      return typeof val === 'number' && Number.isFinite(val) ? val : null;
    };
    const latest = getUsd(arr[arr.length - 1]);
    const prev30 = getUsd(arr[arr.length - 31]);
    if (latest !== null) {
      patch.stablecoinMcapUsdB = Number((latest / 1e9).toFixed(2));
      if (prev30 !== null && prev30 > 0) {
        patch.stablecoin30dChangeUsdB = Number(((latest - prev30) / 1e9).toFixed(2));
        patch.stablecoin30dGrowthPct = Number(
          (((latest - prev30) / prev30) * 100).toFixed(2)
        );
      }
      updatedSources.push('DefiLlama');
    }
  }

  if (polyRes.status === 'fulfilled' && Array.isArray(polyRes.value)) {
    const nowIso = new Date().toISOString();
    const fomcEvents = polyRes.value
      .filter((ev) => {
        const title = `${ev.title ?? ''} ${ev.slug ?? ''}`.toLowerCase();
        const isFed =
          title.includes('fed') &&
          (title.includes('interest rate') ||
            title.includes('fomc') ||
            title.includes('rate decision') ||
            title.includes('decision'));
        const isNoise =
          title.includes('chair') ||
          title.includes('nominate') ||
          title.includes('fired') ||
          title.includes('how many') ||
          title.includes('emergency') ||
          title.includes('decisions');
        const notExpired = !ev.endDate || ev.endDate >= nowIso;
        return isFed && !isNoise && notExpired && Array.isArray(ev.markets) && ev.markets.length > 0;
      })
      .sort((a, b) => (a.endDate ?? '').localeCompare(b.endDate ?? ''))
      .slice(0, 2);

    const parsedMeetings: FomcMeeting[] = fomcEvents
      .map((ev) => {
        const merged = new Map<string, FomcOutcome>();
        for (const m of ev.markets ?? []) {
          if (m.closed) continue;
          const raw = m.groupItemTitle || m.question || '';
          const prob = parseYesProbability(m);
          if (!raw || prob === null) continue;
          const label = translateFomcOutcomeLabel(raw);
          const prev = merged.get(label);
          if (prev) {
            prev.probability = Number((prev.probability + prob).toFixed(1));
            prev.raw_label = `${prev.raw_label} / ${raw}`;
          } else {
            merged.set(label, { label, raw_label: raw, probability: prob });
          }
        }
        const outcomes = Array.from(merged.values()).sort(
          (a, b) => b.probability - a.probability
        );

        return {
          title: ev.title ?? 'FOMC Rate Decision',
          end_date: ev.endDate ? ev.endDate.slice(0, 10) : '',
          volume_usd: Number(ev.volume ?? 0) || 0,
          url: ev.slug
            ? `https://polymarket.com/event/${ev.slug}`
            : 'https://polymarket.com',
          outcomes,
        };
      })
      .filter((m) => m.outcomes.length > 0);

    if (parsedMeetings.length > 0) {
      patch.fomcMeetings = parsedMeetings;
      updatedSources.push('Polymarket');
    }
  }

  if (cgPriceRes.status === 'fulfilled' && cgPriceRes.value.bitcoin?.usd) {
    patch.btcPrice = cgPriceRes.value.bitcoin.usd;
    updatedSources.push('BTC');
  }

  if (
    cgGlobalRes.status === 'fulfilled' &&
    cgGlobalRes.value.data?.market_cap_percentage?.btc
  ) {
    patch.btcDominance = Number(
      cgGlobalRes.value.data.market_cap_percentage.btc.toFixed(2)
    );
    updatedSources.push('BTC.D');
  }

  return patch;
}
