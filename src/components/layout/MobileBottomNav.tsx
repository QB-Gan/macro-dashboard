import React from 'react';
import {
  Bitcoin,
  Coins,
  Gauge,
  Landmark,
  TrendingUp,
} from 'lucide-react';
import { TabId } from '../../types/dashboard';

interface MobileBottomNavProps {
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
}

const MOBILE_TABS: {
  id: TabId;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { id: 'overview', label: '总览', icon: Gauge },
  { id: 'macro', label: '宏观', icon: Landmark },
  { id: 'equities', label: '美股', icon: TrendingUp },
  { id: 'gold', label: '黄金', icon: Coins },
  { id: 'crypto', label: '加密·MSTR', icon: Bitcoin },
];

export const MobileBottomNav: React.FC<MobileBottomNavProps> = ({
  activeTab,
  onSelectTab,
}) => {
  return (
    <nav
      className="pb-safe fixed inset-x-0 bottom-0 z-30 border-t border-slate-200/90 bg-white/95 backdrop-blur-md dark:border-slate-800 dark:bg-[#0b0f17]/95 lg:hidden"
      aria-label="底部主导航"
    >
      <div className="grid grid-cols-5">
        {MOBILE_TABS.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onSelectTab(tab.id)}
              className={`flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-medium transition-colors ${
                active
                  ? 'text-cyan-600 dark:text-cyan-400'
                  : 'text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              <Icon className={`h-4 w-4 ${active ? 'scale-105' : ''}`} />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>
    </nav>
  );
};
