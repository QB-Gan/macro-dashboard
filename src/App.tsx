import React, { useEffect, useState } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { DesktopSidebar } from './components/layout/DesktopSidebar';
import { MobileBottomNav } from './components/layout/MobileBottomNav';
import { TopBar } from './components/layout/TopBar';
import { CryptoMstzView } from './components/modules/CryptoMstzView';
import { EquitiesView } from './components/modules/EquitiesView';
import { GoldView } from './components/modules/GoldView';
import { MacroView } from './components/modules/MacroView';
import { OverlayLabView } from './components/modules/OverlayLabView';
import { OverviewView } from './components/overview/OverviewView';
import { useDashboard } from './hooks/useDashboard';
import { useTheme } from './hooks/useTheme';
import { TabId } from './types/dashboard';

export const App: React.FC = () => {
  const { isDark, toggleTheme } = useTheme();
  const {
    dashboard,
    histories,
    loading,
    error,
    live,
    reloadSnapshot,
    ensureModuleHistory,
    ensureAllHistories,
    triggerLiveRefresh,
  } = useDashboard();

  const [activeTab, setActiveTab] = useState<TabId>('overview');

  useEffect(() => {
    if (!dashboard) return;
    if (activeTab === 'overview' || activeTab === 'lab') {
      void ensureAllHistories();
    } else if (activeTab === 'macro') {
      void ensureModuleHistory('macro');
      void ensureModuleHistory('equities');
      void ensureModuleHistory('crypto');
    } else {
      void ensureModuleHistory(activeTab);
    }
  }, [activeTab, dashboard, ensureAllHistories, ensureModuleHistory]);

  const handleSelectTab = (tab: TabId) => {
    setActiveTab(tab);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-[#0b0f17] dark:text-slate-100">
      <TopBar
        dashboard={dashboard}
        live={live}
        isDark={isDark}
        onToggleTheme={toggleTheme}
        onLiveRefresh={() => void triggerLiveRefresh()}
        activeTab={activeTab}
        onSelectTab={handleSelectTab}
      />

      <div className="mx-auto flex max-w-[1600px]">
        <DesktopSidebar
          activeTab={activeTab}
          onSelectTab={handleSelectTab}
          dashboard={dashboard}
        />

        <main className="min-w-0 flex-1 px-3 pb-24 pt-4 sm:px-5 lg:pb-10 lg:pt-5">
          {loading && !dashboard && (
            <div className="space-y-4">
              <div className="h-36 animate-pulse rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-[#131a26]" />
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[1, 2, 3, 4].map((i) => (
                  <div
                    key={i}
                    className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-[#131a26]"
                  />
                ))}
              </div>
            </div>
          )}

          {error && !dashboard && (
            <div className="mx-auto mt-10 max-w-lg rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 text-center">
              <AlertCircle className="mx-auto h-8 w-8 text-rose-500" />
              <h2 className="mt-2 text-base font-bold text-slate-900 dark:text-white">
                快照数据加载失败
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {error}
              </p>
              <button
                type="button"
                onClick={() => void reloadSnapshot()}
                className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>重新加载</span>
              </button>
            </div>
          )}

          {dashboard && (
            <>
              {activeTab === 'overview' && (
                <OverviewView
                  dashboard={dashboard}
                  histories={histories}
                  live={live}
                  isDark={isDark}
                  onNavigate={handleSelectTab}
                />
              )}
              {activeTab === 'macro' && (
                <MacroView
                  dashboard={dashboard}
                  histories={histories}
                  live={live}
                  isDark={isDark}
                />
              )}
              {activeTab === 'equities' && (
                <EquitiesView
                  dashboard={dashboard}
                  histories={histories}
                  isDark={isDark}
                />
              )}
              {activeTab === 'gold' && (
                <GoldView
                  dashboard={dashboard}
                  histories={histories}
                  isDark={isDark}
                />
              )}
              {activeTab === 'crypto' && (
                <CryptoMstzView
                  dashboard={dashboard}
                  histories={histories}
                  live={live}
                  isDark={isDark}
                />
              )}
              {activeTab === 'lab' && (
                <OverlayLabView histories={histories} isDark={isDark} />
              )}
            </>
          )}
        </main>
      </div>

      <MobileBottomNav activeTab={activeTab} onSelectTab={handleSelectTab} />
    </div>
  );
};

export default App;
