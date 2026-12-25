import { useCallback, useEffect, useRef, useState } from 'react';
import {
  fetchAllHistories,
  fetchDashboardSnapshot,
  fetchHistoryModule,
  runClientLiveRefresh,
} from '../services/dataClient';
import {
  DashboardData,
  HistoryFile,
  LiveRefreshState,
  ModuleId,
} from '../types/dashboard';

const INITIAL_LIVE_STATE: LiveRefreshState = {
  isRefreshing: false,
  lastUpdatedAt: null,
  updatedSources: [],
  fearGreedValue: null,
  fearGreedLabel: null,
  stablecoinMcapUsdB: null,
  stablecoin30dGrowthPct: null,
  stablecoin30dChangeUsdB: null,
  btcPrice: null,
  btcDominance: null,
  fomcMeetings: null,
};

export function useDashboard() {
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [histories, setHistories] = useState<Partial<Record<ModuleId, HistoryFile>>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState<LiveRefreshState>(INITIAL_LIVE_STATE);

  // Track loaded/in-flight modules outside React state updaters (StrictMode-safe!)
  const loadedRef = useRef<Set<ModuleId>>(new Set());
  const inflightRef = useRef<Map<ModuleId, Promise<void>>>(new Map());

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchDashboardSnapshot();
      setDashboard(data);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : '无法加载 ./data/dashboard.json，请先运行 ETL 数据抓取脚本。'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const ensureModuleHistory = useCallback(async (module: ModuleId) => {
    if (loadedRef.current.has(module)) return;
    const existing = inflightRef.current.get(module);
    if (existing) {
      await existing;
      return;
    }
    const task = fetchHistoryModule(module)
      .then((file) => {
        if (Object.keys(file).length > 0) {
          loadedRef.current.add(module);
          setHistories((curr) => ({ ...curr, [module]: file }));
        }
      })
      .catch(() => undefined)
      .finally(() => {
        inflightRef.current.delete(module);
      });
    inflightRef.current.set(module, task);
    await task;
  }, []);

  const ensureAllHistories = useCallback(async () => {
    const allModules: ModuleId[] = ['macro', 'equities', 'gold', 'crypto'];
    if (allModules.every((m) => loadedRef.current.has(m))) return;
    const all = await fetchAllHistories();
    allModules.forEach((m) => {
      if (Object.keys(all[m]).length > 0) {
        loadedRef.current.add(m);
      }
    });
    setHistories((prev) => ({ ...prev, ...all }));
  }, []);

  const triggerLiveRefresh = useCallback(async () => {
    setLive((prev) => ({ ...prev, isRefreshing: true }));
    try {
      const patch = await runClientLiveRefresh();
      setLive((prev) => ({
        ...prev,
        ...patch,
        isRefreshing: false,
      }));
    } catch {
      setLive((prev) => ({ ...prev, isRefreshing: false }));
    }
  }, []);

  return {
    dashboard,
    histories,
    loading,
    error,
    live,
    reloadSnapshot: loadSnapshot,
    ensureModuleHistory,
    ensureAllHistories,
    triggerLiveRefresh,
  };
}
