import { useCallback, useEffect, useState } from 'react';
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
    setHistories((prev) => {
      if (prev[module]) return prev;
      void fetchHistoryModule(module)
        .then((file) => {
          setHistories((curr) => ({ ...curr, [module]: file }));
        })
        .catch(() => undefined);
      return prev;
    });
  }, []);

  const ensureAllHistories = useCallback(async () => {
    const all = await fetchAllHistories();
    setHistories(all);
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
