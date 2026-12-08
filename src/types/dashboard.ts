export type TrafficLight = 'green' | 'yellow' | 'red';
export type ToneColor = TrafficLight | 'neutral';
export type ModuleId = 'macro' | 'equities' | 'gold' | 'crypto';
export type TabId = 'overview' | 'macro' | 'equities' | 'gold' | 'crypto' | 'lab';
export type TimeframeKey = '3M' | '1Y' | '3Y' | '5Y' | 'MAX';

export interface HistoryPointTuple extends Array<string | number> {
  0: string;
  1: number;
}

export interface HistorySeries {
  label: string;
  unit: string;
  frequency: string;
  source: string;
  points: [string, number][];
}

export type HistoryFile = Record<string, HistorySeries>;

export interface ThermometerComponent {
  id: string;
  name: string;
  weight: number;
  score: number;
  value_display: string;
  rule_summary: string;
  signal: TrafficLight;
}

export interface ThermometerAdjustment {
  id: string;
  name: string;
  penalty: number;
  active: boolean;
  value_display: string;
  rule_summary: string;
  signal: TrafficLight;
}

export interface ThermometerData {
  score: number;
  base_score?: number;
  penalty_total?: number;
  light: TrafficLight;
  regime_label: string;
  regime_advice: string;
  components: ThermometerComponent[];
  adjustments?: ThermometerAdjustment[];
}

export interface SrfSummaryData {
  latest_usd_b: number | null;
  latest_date: string;
  peak_5d_usd_b: number | null;
  peak_10d_usd_b: number | null;
  peak_20d_usd_b: number | null;
  active_days_20d: number;
  rrp_latest_usd_b: number | null;
  rrp_depleted: boolean;
  status_label: string;
  status_tone: ToneColor;
}

export interface MacroExtra {
  recessions: [string, string][];
  srf_summary: SrfSummaryData;
}

export type MatrixAssetKey = 'equities' | 'gold' | 'crypto' | 'mstz';

export interface MatrixCardData {
  title: string;
  tickers: string;
  light: TrafficLight;
  trend_label: string;
  primary_metric: string;
  secondary_badges: string[];
  summary: string;
}

export interface MetricSnapshot {
  key: string;
  module: ModuleId;
  title: string;
  subtitle: string;
  latest_value: number | null;
  latest_date: string;
  unit: string;
  change_1d: number | null;
  change_4w: number | null;
  change_13w: number | null;
  percentile: number | null;
  percentile_window: string;
  tag: string;
  tag_tone: ToneColor;
  source: string;
  note: string;
}

export interface FomcOutcome {
  label: string;
  raw_label: string;
  probability: number;
}

export interface FomcMeeting {
  title: string;
  end_date: string;
  volume_usd: number;
  url: string;
  outcomes: FomcOutcome[];
}

export interface FomcData {
  source: string;
  updated_at: string;
  dgs2: number | null;
  dff: number | null;
  spread_2y_dff: number | null;
  spread_interpretation: string;
  meetings: FomcMeeting[];
}

export interface EquitiesTrendRow {
  symbol: string;
  name: string;
  price: number;
  change_1d_pct: number;
  mom_20d_pct: number;
  ma20: number;
  ma50: number;
  ma200: number;
  above_ma20: boolean;
  above_ma50: boolean;
  above_ma200: boolean;
  drawdown_52w_pct: number;
  trend_state: string;
  light: TrafficLight;
}

export interface CryptoExtra {
  btc_dominance: number | null;
  fear_greed_value: number | null;
  fear_greed_label: string;
  stablecoin_30d_change_usd_b: number | null;
}

export interface MstzPanelData {
  mstr_price: number | null;
  btc_price: number | null;
  mstz_price: number | null;
  mnav_basic: number | null;
  mnav_diluted: number | null;
  mnav_percentile: number | null;
  holdings_btc: number;
  basic_shares_m: number;
  diluted_shares_m: number;
  net_debt_pref_usd_b: number;
  holdings_as_of: string;
  holdings_source: string;
  mstr_btc_ratio: number | null;
  mstr_btc_ma10: number | null;
  mstr_btc_ma20: number | null;
  mstr_btc_inflection: string;
  mstr_btc_light: TrafficLight;
  mstz_ma10: number | null;
  mstz_ma20: number | null;
  mstz_ma50: number | null;
  mstz_trend_label: string;
  mstr_rv20_pct: number | null;
  decay_risk_level: 'high' | 'medium' | 'low';
  decay_warning: string;
  short_window_verdict: string;
  short_window_light: TrafficLight;
}

export interface DashboardData {
  generated_at: string;
  data_status: {
    ok_sources: string[];
    warnings: string[];
    is_demo?: boolean;
  };
  thermometer: ThermometerData;
  matrix: Record<MatrixAssetKey, MatrixCardData>;
  metrics: Record<string, MetricSnapshot>;
  fomc: FomcData;
  macro_extra?: MacroExtra;
  equities_trend: EquitiesTrendRow[];
  crypto_extra: CryptoExtra;
  mstz_panel: MstzPanelData;
}

export interface LiveRefreshState {
  isRefreshing: boolean;
  lastUpdatedAt: string | null;
  updatedSources: string[];
  fearGreedValue: number | null;
  fearGreedLabel: string | null;
  stablecoinMcapUsdB: number | null;
  stablecoin30dGrowthPct: number | null;
  stablecoin30dChangeUsdB: number | null;
  btcPrice: number | null;
  btcDominance: number | null;
  fomcMeetings: FomcMeeting[] | null;
}
