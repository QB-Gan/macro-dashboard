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
  available?: boolean;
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

export interface ThermometerDriver {
  id: string;
  name: string;
  pillar: string;
  value_display: string;
  weight_pct: number;
  z_score: number;
  percentile_5y: number | null;
  impact: number;
  direction: 'tightening' | 'easing' | 'neutral';
}

export interface ThermometerData {
  score: number;
  base_score?: number;
  penalty_total?: number;
  capped_by_guardrail?: boolean;
  guardrail_reason?: string | null;
  score_change_5d?: number | null;
  score_change_20d?: number | null;
  momentum_label?: string;
  coverage_active?: number;
  coverage_total?: number;
  light: TrafficLight;
  regime_label: string;
  regime_advice: string;
  components: ThermometerComponent[];
  adjustments?: ThermometerAdjustment[];
  top_drivers?: ThermometerDriver[];
}

export interface LiquidityLensData {
  quantity: {
    status_label: string;
    tone: ToneColor;
    score: number | null;
    walcl_6m_usd_b: number | null;
    reserve_buffer_pct: number | null;
    bank_reserves_usd_b: number | null;
    rrp_usd_b: number | null;
    rrp_depleted: boolean;
    srf_nonzero_90d_pct: number;
    summary: string;
  };
  price: {
    status_label: string;
    tone: ToneColor;
    effr_pct: number | null;
    spread_2y_effr_bps: number | null;
    tips_10y_pct: number | null;
    us10y_pct: number | null;
    next_hike_prob_pct: number | null;
    curve_10y2y_bps: number | null;
    summary: string;
  };
  structure: {
    status_label: string;
    tone: ToneColor;
    sofr_iorb_bps: number | null;
    sofr_tail_bps: number | null;
    bank_cash_buffer_pct: number | null;
    bank_cash_tiering_pp: number | null;
    tga_usd_b: number | null;
    tga_rrp_6m_flow_usd_b: number | null;
    bills_share_pct: number | null;
    cp_tbill_bps: number | null;
    hy_oas_pct: number | null;
    summary: string;
  };
  synthesis: {
    structural_stance: 'easing' | 'neutral' | 'tightening';
    tactical_pulse: 'injecting' | 'neutral' | 'draining';
    structural_label: string;
    tactical_label: string;
    walcl_6m_usd_b: number | null;
    tactical_6m_usd_b: number | null;
    cell_label: string;
    summary: string;
  };
}

export interface RegimeBacktestStat {
  n: number;
  avg_20d_pct: number | null;
  win_20d_pct: number | null;
  avg_60d_pct: number | null;
}

export interface AssetBacktestRow {
  symbol: string;
  label: string;
  corr_90d: number | null;
  corr_270d: number | null;
  regimes: {
    green: RegimeBacktestStat;
    yellow: RegimeBacktestStat;
    red: RegimeBacktestStat;
  };
}

export interface CrossAssetBacktestData {
  window_start: string;
  window_end: string;
  sample_points: number;
  assets: AssetBacktestRow[];
}

export interface SrfSummaryData {
  latest_usd_b: number | null;
  latest_date: string;
  peak_5d_usd_b: number | null;
  peak_10d_usd_b: number | null;
  peak_20d_usd_b: number | null;
  active_days_20d: number;
  nonzero_days_90d?: number;
  nonzero_ratio_90d_pct?: number;
  rrp_latest_usd_b: number | null;
  rrp_depleted: boolean;
  sofr_iorb_bps?: number | null;
  reserve_buffer_pct?: number | null;
  bank_cash_buffer_pct?: number | null;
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
  schema_version?: string;
  generated_at: string;
  data_status: {
    ok_sources: string[];
    warnings: string[];
    stale_sources?: string[];
    is_demo?: boolean;
  };
  thermometer: ThermometerData;
  liquidity_lens?: LiquidityLensData;
  cross_asset_backtest?: CrossAssetBacktestData;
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
