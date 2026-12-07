import React, { useState } from 'react';
import {
  Bitcoin,
  ChevronLeft,
  ChevronRight,
  Coins,
  FlaskConical,
  Gauge,
  Landmark,
  TrendingUp,
} from 'lucide-react';
import { DashboardData, TabId } from '../../types/dashboard';
import { getLightDotClasses } from '../../utils/format';

interface DesktopSidebarProps {
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  dashboard: DashboardData | null;
}

const NAV_ITEMS: {
  id: TabId;
  label: string;
  sublabel: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  {
    id: 'overview',
    label: '总览指挥台',
    sublabel: '温度计与四格矩阵',
    icon: Gauge,
  },
  {
    id: 'macro',
    label: '宏观流动性',
    sublabel: '净流动性 · FOMC · 利差',
    icon: Landmark,
  },
  {
    id: 'equities',
    label: '美股与产业',
    sublabel: 'SPY/QQQ/SOXX/NVDA',
    icon: TrendingUp,
  },
  {
    id: 'gold',
    label: '黄金定价锚',
    sublabel: 'GLD · TIPS · 铜金比',
    icon: Coins,
  },
  {
    id: 'crypto',
    label: '加密 · MSTZ',
    sublabel: '稳定币 · mNAV · 损耗',
    icon: Bitcoin,
  },
  {
    id: 'lab',
    label: '双轴叠加实验室',
    sublabel: '跨资产自由叠加对比',
    icon: FlaskConical,
  },
];

export const DesktopSidebar: React.FC<DesktopSidebarProps> = ({
  activeTab,
  onSelectTab,
  dashboard,
}) => {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <aside
      className={`sticky top-14 hidden h-[calc(100vh-3.5rem)] shrink-0 flex-col justify-between border-r border-slate-200/80 bg-white/70 transition-all duration-200 dark:border-slate-800/90 dark:bg-[#0d121c] lg:flex ${
        collapsed ? 'w-[68px]' : 'w-60'
      }`}
    >
      <div className="p-2.5">
        <div className="mb-2 flex items-center justify-between px-2">
          {!collapsed && (
            <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
              Modules
            </span>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            className="ml-auto rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            title={collapsed ? '展开侧边栏' : '收起侧边栏'}
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
        </div>

        <nav className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                title={collapsed ? item.label : undefined}
                className={`flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left transition-all ${
                  active
                    ? 'bg-cyan-500/12 text-cyan-700 ring-1 ring-cyan-500/30 dark:bg-cyan-500/15 dark:text-cyan-300'
                    : 'text-slate-600 hover:bg-slate-100/80 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/60 dark:hover:text-slate-100'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!collapsed && (
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold">
                      {item.label}
                    </div>
                    <div className="truncate text-[10px] opacity-75">
                      {item.sublabel}
                    </div>
                  </div>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Bottom Asset Signal Summary */}
      {!collapsed && dashboard && (
        <div className="border-t border-slate-200/80 p-3 dark:border-slate-800/80">
          <div className="mb-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
            资产信号速览
          </div>
          <div className="space-y-1.5">
            {(['equities', 'gold', 'crypto', 'mstz'] as const).map((key) => {
              const card = dashboard.matrix[key];
              if (!card) return null;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() =>
                    onSelectTab(key === 'mstz' ? 'crypto' : key)
                  }
                  className="flex w-full items-center justify-between rounded-lg px-2 py-1 text-left text-xs hover:bg-slate-100 dark:hover:bg-slate-800/60"
                >
                  <span className="truncate text-slate-600 dark:text-slate-300">
                    {card.title}
                  </span>
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${getLightDotClasses(
                      card.light
                    )}`}
                  />
                </button>
              );
            })}
          </div>
        </div>
      )}
    </aside>
  );
};
