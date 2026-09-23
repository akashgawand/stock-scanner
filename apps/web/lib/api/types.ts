/**
 * TypeScript mirror of `services/scanner/app/api/v1/schemas.py`.
 *
 * The backend serialises every field in camelCase (Pydantic `to_camel` alias
 * generator). Field names here must match that contract exactly — changing one
 * is a breaking API change. `datetime` values arrive as ISO-8601 strings,
 * `date` values as `YYYY-MM-DD` strings, and `UUID` as a string.
 */

/** ISO-8601 timestamp string, e.g. `2026-08-14T10:30:00+05:30`. */
export type IsoDateTime = string;

/** Calendar date string, e.g. `2026-08-14`. */
export type IsoDate = string;

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export interface ErrorBody {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ErrorResponse {
  error: ErrorBody;
}

/** Stable machine codes from `services/scanner/app/core/errors.py`. */
export const ERROR_CODES = [
  "UPSTOX_NOT_CONNECTED",
  "UPSTOX_AUTH_EXPIRED",
  "UPSTOX_OAUTH_STATE_INVALID",
  "UPSTOX_OAUTH_FAILED",
  "UPSTOX_NOT_CONFIGURED",
  "PROVIDER_RATE_LIMITED",
  "PROVIDER_UNAVAILABLE",
  "PROVIDER_BAD_RESPONSE",
  "INSTRUMENT_NOT_FOUND",
  "INSTRUMENT_AMBIGUOUS",
  "INSTRUMENTS_STALE",
  "BENCHMARK_NOT_RESOLVED",
  "NO_DATA",
  "NO_WEEKLY_DATA",
  "INSUFFICIENT_HISTORY_EMA200",
  "INSUFFICIENT_HISTORY_SLOW_EMA",
  "INSUFFICIENT_HISTORY_PULLBACK",
  "INSUFFICIENT_HISTORY_BREAKOUT",
  "INSUFFICIENT_WEEKLY_HISTORY",
  "INSUFFICIENT_HISTORY_EMA800",
  "INSUFFICIENT_HISTORY_BANDS",
  "INSUFFICIENT_HISTORY_COMPARISON",
  "MISSING_BENCHMARK_ALIGNMENT",
  "STALE_LATEST_CANDLE",
  "NO_SESSION_IN_WINDOW",
  "NO_MATCH",
  "DUPLICATE_CANDLES",
  "INVALID_CANDLE_DATA",
  "VALIDATION_ERROR",
  "NOT_FOUND",
  "CONFLICT",
  "SCAN_ALREADY_RUNNING",
  "RATE_LIMITED",
  "CSV_INVALID",
  "CSV_TOO_LARGE",
  "INTERNAL_ERROR",
] as const;

export type ErrorCode = (typeof ERROR_CODES)[number];

// ---------------------------------------------------------------------------
// Health & auth
// ---------------------------------------------------------------------------

export interface HealthResponse {
  status: "ok" | "degraded";
  version: string;
  database: boolean;
  time: IsoDateTime;
}

export interface AuthStatusResponse {
  connected: boolean;
  configured: boolean;
  expiresAt: IsoDateTime | null;
  expiresInSeconds: number | null;
  needsReconnect: boolean;
  upstoxUserId: string | null;
  connectedAt: IsoDateTime | null;
}

export interface AuthStartResponse {
  authorizationUrl: string;
}

// ---------------------------------------------------------------------------
// Instruments
// ---------------------------------------------------------------------------

export interface InstrumentOut {
  instrumentKey: string;
  symbol: string;
  name: string;
  exchange: string;
  segment: string;
  instrumentType: string;
  isin: string | null;
  active: boolean;
}

export interface InstrumentSearchResponse {
  query: string;
  results: InstrumentOut[];
}

export interface InstrumentRefreshResponse {
  provider: string;
  total: number;
  stored: number;
  refreshedAt: IsoDateTime;
  benchmarkInstrumentKey: string | null;
}

export type SymbolResolutionStatus = "RESOLVED" | "NOT_FOUND" | "AMBIGUOUS";

export interface SymbolResolution {
  input: string;
  status: SymbolResolutionStatus;
  instrument: InstrumentOut | null;
  candidates: InstrumentOut[];
}

// ---------------------------------------------------------------------------
// Watchlists
// ---------------------------------------------------------------------------

export interface WatchlistCreate {
  name: string;
  symbols?: string[];
}

export interface WatchlistSymbolsUpdate {
  symbols?: string[];
  instrumentKeys?: string[];
}

export interface WatchlistSummary {
  id: number;
  name: string;
  presetSlug: string | null;
  createdAt: IsoDateTime;
  updatedAt: IsoDateTime;
  instrumentCount: number;
}

export interface WatchlistOut extends WatchlistSummary {
  instruments: InstrumentOut[];
  unresolved: SymbolResolution[];
}

export interface WatchlistSummaryListResponse {
  watchlists: WatchlistSummary[];
}

export type WatchlistPresetGroup = "custom" | "broad" | "sectoral" | "industry";

export type WatchlistPresetProvenance = "screened" | "official" | "derived";

export interface WatchlistPreset {
  slug: string;
  name: string;
  group: WatchlistPresetGroup;
  provenance: WatchlistPresetProvenance;
  description: string;
  priceFiltered: boolean;
}

export interface WatchlistPresetListResponse {
  presets: WatchlistPreset[];
}

// ---------------------------------------------------------------------------
// Data sync
// ---------------------------------------------------------------------------

export interface DataSyncRequest {
  watchlistId?: number | null;
  instrumentKeys?: string[];
  full?: boolean;
  timeframe?: "day" | "week";
}

export interface InstrumentDataStatus {
  instrumentKey: string;
  symbol: string;
  candleCount: number;
  firstSession: IsoDate | null;
  latestSession: IsoDate | null;
  stale: boolean;
}

export interface DataSyncResponse {
  timeframe: "day" | "week";
  requested: number;
  synced: number;
  failed: number;
  candlesUpserted: number;
  benchmarkLatestSession: IsoDate | null;
  latestCompletedSession: IsoDate | null;
  failures: ErrorBody[];
  instruments: InstrumentDataStatus[];
}

export type DataSyncStatus =
  "PENDING" | "RUNNING" | "COMPLETED" | "PARTIAL" | "FAILED" | "CANCELLED";

export interface DataSyncAcceptedResponse {
  id: string;
  status: "PENDING" | "RUNNING";
  pollUrl: string;
}

export interface DataSyncRunOut {
  id: string;
  status: DataSyncStatus;
  timeframe: "day" | "week";
  requested: number;
  synced: number;
  failed: number;
  candlesUpserted: number;
  failures: ErrorBody[];
  errorSummary: string | null;
  createdAt: IsoDateTime;
  startedAt: IsoDateTime | null;
  completedAt: IsoDateTime | null;
  rateLimitedUntil: IsoDateTime | null;
}

export type DataSyncResult =
  | { accepted: false; sync: DataSyncResponse }
  | { accepted: true; pending: DataSyncAcceptedResponse };

export interface DataStatusResponse {
  timeframe: "day" | "week";
  provider: string;
  instrumentsRefreshedAt: IsoDateTime | null;
  instrumentsStale: boolean;
  benchmarkInstrumentKey: string | null;
  benchmarkLatestSession: IsoDate | null;
  latestCompletedSession: IsoDate | null;
  currentSessionIncomplete: boolean;
  marketCloseFinalization: string;
  timezone: string;
  instruments: InstrumentDataStatus[];
}

// ---------------------------------------------------------------------------
// Scans
// ---------------------------------------------------------------------------

export type StrategyId =
  | "purple_setup"
  | "ema_golden_cross"
  | "daily_ema_pullback"
  | "about_to_breakout"
  | "breakout_confirmed"
  | "weekly_trendline_breakout"
  | "swing_confluence"
  | "minervini_vcp"
  | "j_law_confluence"
  | "ema_crossover"
  | "ema_cluster_cross"
  | "weekly_rally_setup"
  | "relative_strength_breakout"
  | "momentum_leaders"
  | "alpha_momentum_compounder"
  | "fundamental_growth"
  | "gap_up_momentum";

export interface StrategyOut {
  id: StrategyId;
  name: string;
  description: string;
  requiredHistoryBars: number;
  timeframe: "day" | "week";
  /** True when the client may run this strategy on either timeframe. */
  timeframeSelectable: boolean;
  requiresFundamentals: boolean;
  supportsCsv: boolean;
}

export interface StrategyListResponse {
  strategies: StrategyOut[];
}

export interface BacktestRequest {
  watchlistId: number;
  strategyId: StrategyId;
  startDate: IsoDate;
  endDate: IsoDate;
  holdingBars: number;
  initialCapital: number;
}

export interface BacktestTrade {
  symbol: string;
  instrumentKey: string;
  signalDate: IsoDate;
  entryDate: IsoDate;
  exitDate: IsoDate;
  entryPrice: number;
  exitPrice: number;
  returnPct: number;
  won: boolean;
}

export interface BacktestPoint {
  date: IsoDate;
  value: number;
}

export interface BacktestSummary {
  initialCapital: number;
  endingCapital: number;
  totalReturnPct: number;
  benchmarkReturnPct: number;
  signals: number;
  wins: number;
  losses: number;
  winRatePct: number;
  averageReturnPct: number;
  medianReturnPct: number;
  bestReturnPct: number;
  worstReturnPct: number;
  profitFactor: number | null;
  maxDrawdownPct: number;
}

export interface BacktestOut {
  strategyId: StrategyId;
  strategyName: string;
  watchlistId: number;
  timeframe: "day" | "week";
  startDate: IsoDate;
  endDate: IsoDate;
  holdingBars: number;
  evaluatedSessions: number;
  evaluatedSymbols: number;
  technicalProxy: boolean;
  summary: BacktestSummary;
  equityCurve: BacktestPoint[];
  drawdownCurve: BacktestPoint[];
  monthlyReturns: { month: string; returnPct: number }[];
  trades: BacktestTrade[];
  limitations: string[];
}

/** Which way the fast average must cut the slow one to count as a crossover. */
export type CrossDirection = "above" | "below";

/** Which rally verdicts a run reports; `any` keeps both. */
export type RallyStage = "any" | "early" | "confirmed";

export interface ScanSettingsOut {
  emaLengths: number[];
  bbPeriod: number;
  bbStdDev: number;
  minimumFastLanes: number;
  comparisonBars: number;
  lookbackSessions: number;
  requireBearishCandle: boolean;
  requirePositiveAlpha: boolean;
  fastEma: number;
  slowEma: number;
  averageType: "EMA" | "SMA";
  crossDirection: CrossDirection;
  rallyMinimumScore: number;
  rallyStage: RallyStage;
}

export interface ScanCreateRequest {
  strategyId?: StrategyId;
  watchlistId?: number | null;
  instrumentKeys?: string[];
  sync?: boolean;
  lookbackSessions?: number | null;
  comparisonBars?: number | null;
  bbPeriod?: number | null;
  bbStdDev?: number | null;
  minimumFastLanes?: number | null;
  fastEma?: number | null;
  slowEma?: number | null;
  crossDirection?: CrossDirection | null;
  rallyMinimumScore?: number | null;
  rallyStage?: RallyStage | null;
  /** Only accepted for a strategy whose definition allows both timeframes. */
  timeframe?: "day" | "week" | null;
}

export interface ScanSummary {
  requested: number;
  scanned: number;
  matched: number;
  invalid: number;
}

export type BandDirection = "UPPER" | "LOWER";
export type LaneMix = "UPPER" | "LOWER" | "MIXED";

export interface LaneOut {
  ema: number;
  direction: BandDirection | null;
  distance: number;
  basis: number;
  upperBand: number;
  lowerBand: number;
  outside: boolean;
}

export interface SetupOut {
  date: IsoDate;
  open: number;
  high: number;
  low: number;
  close: number;
  bearish: boolean;
  fastCount: number;
  laneMix: LaneMix;
  lanes: LaneOut[];
  outsideLanes: LaneOut[];
  ema200Distance: number;
  ema800Distance: number;
  stockReturn: number;
  niftyReturn: number;
  alpha: number;
  comparisonAnchorDate: IsoDate;
}

export interface GoldenCrossSetupOut {
  date: IsoDate;
  close: number;
  fastEmaValue: number;
  slowEmaValue: number;
  previousDate: IsoDate;
  previousFastEmaValue: number;
  previousSlowEmaValue: number;
}

export interface EmaCrossoverSetupOut {
  date: IsoDate;
  close: number;
  fastLength: number;
  slowLength: number;
  fastValue: number;
  slowValue: number;
  previousDate: IsoDate;
  previousFastValue: number;
  previousSlowValue: number;
  direction: CrossDirection;
  /** Fast minus slow at the crossover bar, as a percentage of the slow EMA. */
  separationPct: number;
}

export interface EmaClusterCrossSetupOut {
  date: IsoDate;
  ema20CrossDate: IsoDate;
  ema50CrossDate: IsoDate;
  crossGapSessions: number;
  signalAgeSessions: number;
  close: number;
  ema20: number;
  ema50: number;
  ema200: number;
  nextResistance: number | null;
  distanceToResistancePct: number | null;
  ema20VolumeChangePct: number | null;
  ema20VolumeRisen: boolean | null;
  ema50VolumeChangePct: number | null;
  ema50VolumeRisen: boolean | null;
}

export type RallyVerdict = "RALLY_BREAKOUT_CONFIRMED" | "RALLY_SETUP_EARLY";

export type RallyBand =
  | "EXPLOSIVE_RALLY_CANDIDATE"
  | "STRONG_RALLY_CANDIDATE"
  | "WATCH_BEFORE_BREAKOUT";

export interface RallySetupOut {
  date: IsoDate;
  verdict: RallyVerdict;
  band: RallyBand;
  score: number;
  scoreBreakdown: Record<string, number>;
  close: number;
  emaFast: number;
  emaSlow: number;
  emaTrail: number;
  emaFastSlopePct: number;
  emaSlowSlopePct: number;
  resistance: number;
  resistanceWeeks: number;
  baseWeeks: number;
  distanceToResistancePct: number;
  atr: number;
  atrContractionRatio: number;
  averageVolume: number;
  volumeRatio: number;
  baseVolumeRatio: number;
  stockReturnPct: number;
  benchmarkReturnPct: number;
  relativeStrengthPct: number;
  rsi: number;
  higherLows: boolean;
  extensionAtr: number;
  averageTurnover: number;
  entry: number;
  entrySemantics: "planned_at_latest_completed_close";
  stopLoss: number;
  riskPct: number;
  partialTarget: number;
  partialExitPct: number;
  trailReference: number;
  trailSemantics: "trail_remainder_below_weekly_ema10";
  reasons: string[];
}

export interface EmaPullbackSetupOut {
  date: IsoDate;
  low: number;
  close: number;
  ema50: number;
  ema200: number;
  rsi14: number;
  atr14: number;
  entryDate: IsoDate | null;
  entry: number | null;
  stopLoss: number | null;
  takeProfit: number | null;
}

export interface RelativeStrengthBreakoutSetupOut {
  date: IsoDate;
  close: number;
  breakoutLevel: number;
  maximumEntry: number;
  initialStop: number;
  atr14: number;
  sma50: number;
  sma200: number;
  relativeStrengthPct: number;
  rank: number;
  eligibleCount: number;
  averageDailyTurnover: number;
  volumeRatio: number;
  replay: {
    status:
      "PENDING_OPEN" | "SKIPPED_OPEN" | "OPEN" | "CLOSED" | "TIME_EXIT_PENDING";
    entryDate: IsoDate | null;
    entry: number | null;
    target: number | null;
    activeStop: number;
    holdingSessions: number;
    events: {
      date: IsoDate;
      action: "PARTIAL_2R" | "STOP_EXIT" | "TIME_EXIT";
      price: number;
    }[];
  };
}

export interface MomentumLeaderSetupOut {
  date: IsoDate;
  verdict: "NEW_52_WEEK_HIGH" | "MOMENTUM_RALLY";
  close: number;
  rank: number;
  eligibleCount: number;
  momentumScore: number;
  return1mPct: number;
  return3mPct: number;
  return6mPct: number;
  relativeStrength3mPct: number;
  relativeStrength6mPct: number;
  prior52WeekHigh: number;
  distanceFrom52WeekHighPct: number;
  higherHighs: boolean;
  higherLows: boolean;
  sma20: number;
  sma50: number;
  sma200: number;
  rsi14: number;
  atr14: number;
  extensionAtr: number;
  volumeRatio: number;
  averageDailyTurnover: number;
  entry: number;
  entrySemantics: "latest_completed_close_reference";
  stopLoss: number;
  riskPct: number;
  referenceTarget: number;
  minimumHoldingSessions: number;
  maximumHoldingSessions: number;
}

export interface GapUpMomentumSetupOut {
  date: IsoDate;
  rank: number;
  open: number;
  priorClose: number;
  openingGapPct: number;
}

export interface AmcSetupOut {
  date: IsoDate;
  setupType: "EARNINGS_BREAKOUT" | "MOMENTUM_PULLBACK";
  score: number;
  grade: "A+" | "A" | "B+";
  verdict: "HIGH_QUALITY_CANDIDATE";
  scoreBreakdown: Record<string, number>;
  close: number;
  entry: number;
  entrySemantics: "planned_at_latest_completed_close";
  stopLoss: number;
  riskPct: number;
  expectedTarget: number;
  target2R: number;
  target3R: number;
  riskReward: number;
  return1mPct: number;
  return3mPct: number;
  return6mPct: number;
  excess1mPct: number;
  excess3mPct: number;
  excess6mPct: number;
  relativeStrengthPercentile: number;
  revenueGrowthPct: number | null;
  profitGrowthPct: number | null;
  revenueAccelerating: boolean | null;
  profitAccelerating: boolean | null;
  earningsPeriod: string | null;
  industry: string;
  industryMembers: number;
  industryReturn3mPct: number;
  industryReturn6mPct: number;
  stockVsIndustry3mPct: number;
  stockVsIndustry6mPct: number;
  volumeRatio: number;
  upDownVolumeRatio: number;
  rangeContractionRatio: number;
  volumeContractionRatio: number;
  atr14: number;
  sma50: number;
  sma100: number;
  sma200: number;
  prior52WeekHigh: number;
  marketRegime: "GREEN" | "YELLOW" | "RED";
  exposureMinPct: number;
  exposureMaxPct: number;
  minimumHoldingSessions: number;
  maximumHoldingSessions: number;
  reasons: string[];
}

export interface FundamentalGrowthSetupOut {
  date: IsoDate;
  score: number;
  grade: "A+" | "A" | "B";
  scoreBreakdown: Record<string, number>;
  revenueGrowthPct: number;
  profitGrowthPct: number;
  revenueAccelerating: boolean | null;
  profitAccelerating: boolean | null;
  reportingPeriod: string;
  peRatio: number;
  sectorPeRatio: number;
  pbRatio: number;
  sectorPbRatio: number;
  roaPct: number;
  sectorRoaPct: number;
  roePct: number;
  sectorRoePct: number;
  rocePct: number;
  sectorRocePct: number;
  evEbitda: number;
  sectorEvEbitda: number;
  expectation: string;
  watchouts: string[];
}

export interface BreakoutSetupOut {
  date: IsoDate;
  high: number;
  low: number;
  close: number;
  volume: number;
  averageVolume20: number;
  volumeRatio: number;
  resistance20: number;
  ema50: number;
  ema200: number;
  rsi14: number;
  atr14: number;
  priorAtr14: number;
  extensionPct: number;
  entryDate: IsoDate | null;
  entry: number | null;
  stopLoss: number | null;
  takeProfit: number | null;
}

export interface TrendlineTouchOut {
  date: IsoDate;
  high: number;
  lineValue: number;
}

export interface WeeklyTrendlineBreakoutSetupOut {
  date: IsoDate;
  open: number;
  high: number;
  low: number;
  close: number;
  trendlineValue: number;
  slopePerWeek: number;
  touchCount: number;
  touches: TrendlineTouchOut[];
  entryDate: IsoDate | null;
  entry: number | null;
  stopLoss: number;
}

export interface SwingConfluenceSetupOut {
  date: IsoDate;
  verdict: "STRONG_SWING_CANDIDATE" | "WATCH_FOR_ENTRY";
  score: number;
  setupType: "BREAKOUT" | "EMA50_PULLBACK";
  entry: number;
  entrySemantics: "planned_at_latest_completed_close";
  stopLoss: number;
  target1: number;
  target2: number;
  riskReward: number;
  riskPct: number;
  volumeRatio: number;
  rsi14: number;
  atr14: number;
  ema20: number;
  ema50: number;
  ema200: number;
  weeklyEma20: number;
  weeklyEma50: number;
  weeklyTrendlineBreakout: boolean;
  weeklyStage2: boolean;
  trendTemplate: boolean;
  volatilityContraction: boolean;
  chaikinMoneyFlow: number;
  agreementCount: number;
  frameworks: string[];
  reasons: string[];
}

export type StrategySetupOut =
  | SetupOut
  | GoldenCrossSetupOut
  | EmaCrossoverSetupOut
  | EmaClusterCrossSetupOut
  | EmaPullbackSetupOut
  | BreakoutSetupOut
  | WeeklyTrendlineBreakoutSetupOut
  | SwingConfluenceSetupOut
  | RallySetupOut
  | RelativeStrengthBreakoutSetupOut
  | MomentumLeaderSetupOut
  | GapUpMomentumSetupOut
  | AmcSetupOut
  | FundamentalGrowthSetupOut;

export interface MatchOut {
  instrumentKey: string;
  symbol: string;
  latestDataDate: IsoDate | null;
  setups: StrategySetupOut[];
  fundamentals?: FundamentalEvidenceOut | null;
}

export interface FundamentalCheckOut {
  key: string;
  label: string;
  actual: number;
  benchmark: number;
  comparison: "gt" | "gte";
  period: string;
  unit: "%";
  passed: boolean;
}

export interface FundamentalEvidenceOut {
  provider: "UPSTOX";
  playbookId: "minervini" | "law";
  isin: string;
  fetchedAt: IsoDateTime;
  passed: boolean;
  checks: FundamentalCheckOut[];
}

export interface DiagnosticOut {
  instrumentKey: string | null;
  symbol: string;
  code: string;
  message: string;
  latestDataDate: IsoDate | null;
}

export type ScanStatus =
  "PENDING" | "RUNNING" | "COMPLETED" | "PARTIAL" | "FAILED";

export type ScanSource = "UPSTOX" | "CSV";

export interface ScanOut {
  id: string;
  strategyId: StrategyId;
  strategyName: string;
  timeframe: "day" | "week";
  status: ScanStatus;
  source: ScanSource;
  startedAt: IsoDateTime | null;
  completedAt: IsoDateTime | null;
  asOfSession: IsoDate | null;
  sessionsChecked: IsoDate[];
  settings: ScanSettingsOut;
  summary: ScanSummary;
  matches: MatchOut[];
  diagnostics: DiagnosticOut[];
  errorSummary: string | null;
  watchlistId: number | null;
  watchlistName: string | null;
}

export interface ScanListItem {
  id: string;
  strategyId: StrategyId;
  strategyName: string;
  status: string;
  source: string;
  startedAt: IsoDateTime | null;
  completedAt: IsoDateTime | null;
  asOfSession: IsoDate | null;
  symbolsRequested: number;
  symbolsScanned: number;
  symbolsMatched: number;
  watchlistId: number | null;
  watchlistName: string | null;
}

export interface ScanListResponse {
  scans: ScanListItem[];
}

export interface ScanAcceptedResponse {
  id: string;
  status: string;
  pollUrl: string;
}

/** `POST /api/v1/scans` returns 200 (ScanOut) or 202 (ScanAcceptedResponse). */
export type ScanCreateResult =
  | { accepted: false; scan: ScanOut }
  | { accepted: true; pending: ScanAcceptedResponse };

// ---------------------------------------------------------------------------
// Schedule
// ---------------------------------------------------------------------------

export interface ScheduleSettings {
  enabled: boolean;
  strategyId: StrategyId;
  /** `HH:MM` in `timezone`. */
  timeOfDay: string;
  timezone: string;
  watchlistId: number | null;
  lastRunAt: IsoDateTime | null;
  lastRunSession: IsoDate | null;
  lastRunStatus: string | null;
  lastRunErrorCode: string | null;
  nextRunAt: IsoDateTime | null;
}

export interface ScheduleUpdate {
  enabled?: boolean;
  strategyId?: StrategyId;
  timeOfDay?: string;
  watchlistId?: number | null;
}

// ---------------------------------------------------------------------------
// CSV fallback
// ---------------------------------------------------------------------------

export interface CsvScanOptions {
  benchmarkSymbol: string;
  strategyId: StrategyId;
  lookbackSessions?: number | null;
  comparisonBars?: number | null;
  bbPeriod?: number | null;
  bbStdDev?: number | null;
  minimumFastLanes?: number | null;
  fastEma?: number | null;
  slowEma?: number | null;
  crossDirection?: CrossDirection | null;
  rallyMinimumScore?: number | null;
  rallyStage?: RallyStage | null;
  timeframe?: "day" | "week" | null;
}

/**
 * A scan is terminal once the backend stops working on it. Polling ends here.
 */
export const TERMINAL_SCAN_STATUSES: readonly ScanStatus[] = [
  "COMPLETED",
  "PARTIAL",
  "FAILED",
];

export function isTerminalScanStatus(status: string): boolean {
  return (TERMINAL_SCAN_STATUSES as readonly string[]).includes(status);
}

export function isTerminalDataSyncStatus(status: DataSyncStatus): boolean {
  return (
    status === "COMPLETED" ||
    status === "PARTIAL" ||
    status === "FAILED" ||
    status === "CANCELLED"
  );
}

// ---------------------------------------------------------------------------
// Swing analysis
// ---------------------------------------------------------------------------

export type SwingPillarKey =
  | "TREND"
  | "MOMENTUM"
  | "RELATIVE_STRENGTH"
  | "VOLUME"
  | "VOLATILITY"
  | "FUNDAMENTALS";

export type SwingFactorVerdict = "STRONG" | "OK" | "WEAK" | "UNAVAILABLE";

/**
 * Score bands. These describe the weight of evidence, never an action — the
 * analyser is decision support and has no opinion on whether to trade.
 */
export type SwingVerdict =
  "HIGH_CONVICTION" | "CONSTRUCTIVE" | "NEUTRAL" | "WEAK" | "AVOID";

export type SwingFlagSeverity = "high" | "medium" | "low";

export interface SwingFactor {
  key: string;
  label: string;
  pillar: SwingPillarKey;
  /** Raw number, or `null` when the stored history could not measure it. */
  value: number | null;
  /** Already-formatted for display: a percentage, a multiple or a turnover. */
  display: string;
  unit: string;
  points: number;
  maxPoints: number;
  available: boolean;
  verdict: SwingFactorVerdict;
  note: string;
}

export interface SwingPillar {
  key: SwingPillarKey;
  label: string;
  description: string;
  points: number;
  maxPoints: number;
  /** The weight that was measurable; `0` when the whole pillar is missing. */
  availablePoints: number;
  /** The pillar's own 0-100 reading, independent of its weight. */
  score: number;
  available: boolean;
  factors: SwingFactor[];
}

export interface SwingRiskFlag {
  code: string;
  label: string;
  detail: string;
  severity: SwingFlagSeverity;
}

export interface SwingTradePlan {
  entry: number | null;
  entrySemantics: string;
  stopLoss: number | null;
  risk: number | null;
  riskPct: number | null;
  target1: number | null;
  target2: number | null;
  riskReward: number | null;
  target1Pct: number | null;
  target2Pct: number | null;
  atr14: number | null;
  atrPct: number | null;
  resistanceCapApplied: boolean;
  viable: boolean;
  note: string;
}

export interface SwingKeyStats {
  close: number | null;
  previousClose: number | null;
  changePct: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
  averageVolume20: number | null;
  volumeRatio: number | null;
  averageTurnover20: number | null;
  ema20: number | null;
  ema50: number | null;
  ema200: number | null;
  ema200SlopePct: number | null;
  weeklyEma20: number | null;
  weeklyEma50: number | null;
  weeklySma30: number | null;
  rsi14: number | null;
  weeklyRsi14: number | null;
  atr14: number | null;
  atrPct: number | null;
  high52Week: number | null;
  low52Week: number | null;
  from52WeekHighPct: number | null;
  from52WeekLowPct: number | null;
  resistance20: number | null;
  distanceToResistancePct: number | null;
  extensionFromEma20Pct: number | null;
  return21Pct: number | null;
  return63Pct: number | null;
  return248Pct: number | null;
  benchmarkReturn248Pct: number | null;
  alpha248Pct: number | null;
  relativeStrength63Pct: number | null;
  chaikinMoneyFlow: number | null;
  upDownVolumeRatio: number | null;
  bollingerWidthPct: number | null;
  bollingerWidthPercentile: number | null;
}

export interface SwingDataQuality {
  dailyBars: number;
  weeklyBars: number;
  dailyRowsDropped: number;
  weeklyRowsDropped: number;
  latestDailyDate: IsoDate | null;
  latestWeeklyDate: IsoDate | null;
  benchmarkAligned: boolean;
  fundamentalsAvailable: boolean;
  fundamentalsNote: string;
}

export interface SwingReport {
  instrumentKey: string;
  symbol: string;
  name: string;
  isin: string | null;
  asOfDate: IsoDate | null;
  score: number;
  earnedPoints: number;
  /** What the score was measured out of, before normalising to 0-100. */
  availablePoints: number;
  verdict: SwingVerdict;
  verdictLabel: string;
  headline: string;
  summary: string;
  pillars: SwingPillar[];
  tradePlan: SwingTradePlan;
  keyStats: SwingKeyStats;
  flags: SwingRiskFlag[];
  strengths: string[];
  weaknesses: string[];
  dataQuality: SwingDataQuality;
  config: Record<string, unknown>;
}

export interface SwingAnalysisRequest {
  symbols?: string[];
  instrumentKeys?: string[];
  /** Fetch missing or stale candles from Upstox before scoring. */
  sync?: boolean;
  /** Pull income statement, shareholding and key ratios for the sixth pillar. */
  includeFundamentals?: boolean;
}

export interface SwingAnalysisResponse {
  requested: number;
  analyzed: number;
  latestCompletedSession: IsoDate | null;
  benchmarkInstrumentKey: string | null;
  synced: boolean;
  /** Best evidence first — the order a decision gets made in. */
  reports: SwingReport[];
  unresolved: SymbolResolution[];
  failures: ErrorBody[];
}

/** Upper bound the backend enforces on one analysis request. */
export const MAX_ANALYSIS_SYMBOLS = 25;
