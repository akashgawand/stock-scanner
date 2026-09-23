/**
 * Test-only fixtures.
 *
 * These values never reach a production path — they exist so component tests
 * can exercise the real contract shapes from
 * `services/scanner/app/api/v1/schemas.py`.
 */

import type {
  AmcSetupOut,
  AuthStatusResponse,
  BreakoutSetupOut,
  DataStatusResponse,
  DiagnosticOut,
  EmaCrossoverSetupOut,
  EmaClusterCrossSetupOut,
  EmaPullbackSetupOut,
  FundamentalGrowthSetupOut,
  GapUpMomentumSetupOut,
  GoldenCrossSetupOut,
  InstrumentOut,
  LaneOut,
  MatchOut,
  ScanOut,
  ScanSettingsOut,
  SetupOut,
  SwingAnalysisResponse,
  SwingConfluenceSetupOut,
  SwingFactor,
  SwingKeyStats,
  SwingPillar,
  SwingReport,
  SwingTradePlan,
  SymbolResolution,
  WeeklyTrendlineBreakoutSetupOut,
} from "@/lib/api/types";

export function makeFundamentalGrowthSetup(
  overrides: Partial<FundamentalGrowthSetupOut> = {},
): FundamentalGrowthSetupOut {
  return {
    date: "2026-09-18",
    score: 100,
    grade: "A+",
    scoreBreakdown: { growth: 40, quality: 35, valuation: 25 },
    revenueGrowthPct: 24,
    profitGrowthPct: 31,
    revenueAccelerating: true,
    profitAccelerating: true,
    reportingPeriod: "Jun 2026",
    peRatio: 22,
    sectorPeRatio: 28,
    pbRatio: 3,
    sectorPbRatio: 4,
    roaPct: 12,
    sectorRoaPct: 9,
    roePct: 21,
    sectorRoePct: 16,
    rocePct: 24,
    sectorRocePct: 18,
    evEbitda: 14,
    sectorEvEbitda: 17,
    expectation:
      "High current fundamental strength; verify that future filings sustain growth.",
    watchouts: [
      "Current fundamentals are a snapshot, not a future-return forecast.",
    ],
    ...overrides,
  };
}

export function makeGapUpMomentumSetup(
  overrides: Partial<GapUpMomentumSetupOut> = {},
): GapUpMomentumSetupOut {
  return {
    date: "2026-08-12",
    rank: 1,
    open: 510,
    priorClose: 490,
    openingGapPct: 4.08,
    ...overrides,
  };
}

export function makeAmcSetup(
  overrides: Partial<AmcSetupOut> = {},
): AmcSetupOut {
  return {
    date: "2026-08-12",
    setupType: "EARNINGS_BREAKOUT",
    score: 92,
    grade: "A+",
    verdict: "HIGH_QUALITY_CANDIDATE",
    scoreBreakdown: {
      relativeStrength: 20,
      earnings: 20,
      trend: 15,
      volume: 15,
      sector: 10,
      contraction: 5,
      entryRiskReward: 7,
    },
    close: 500,
    entry: 500,
    entrySemantics: "planned_at_latest_completed_close",
    stopLoss: 475,
    riskPct: 5,
    expectedTarget: 575,
    target2R: 550,
    target3R: 575,
    riskReward: 3,
    return1mPct: 8,
    return3mPct: 22,
    return6mPct: 40,
    excess1mPct: 5,
    excess3mPct: 15,
    excess6mPct: 28,
    relativeStrengthPercentile: 98,
    revenueGrowthPct: 24,
    profitGrowthPct: 31,
    revenueAccelerating: true,
    profitAccelerating: true,
    earningsPeriod: "Jun 2026",
    industry: "Industrials",
    industryMembers: 20,
    industryReturn3mPct: 10,
    industryReturn6mPct: 18,
    stockVsIndustry3mPct: 12,
    stockVsIndustry6mPct: 22,
    volumeRatio: 2.1,
    upDownVolumeRatio: 1.4,
    rangeContractionRatio: 0.75,
    volumeContractionRatio: 0.7,
    atr14: 12,
    sma50: 460,
    sma100: 430,
    sma200: 400,
    prior52WeekHigh: 510,
    marketRegime: "GREEN",
    exposureMinPct: 80,
    exposureMaxPct: 100,
    minimumHoldingSessions: 5,
    maximumHoldingSessions: 25,
    reasons: ["Earnings breakout confirmed."],
    ...overrides,
  };
}

export const scanSettings: ScanSettingsOut = {
  emaLengths: [10, 20, 50, 200, 800],
  bbPeriod: 20,
  bbStdDev: 2,
  minimumFastLanes: 2,
  comparisonBars: 248,
  lookbackSessions: 3,
  requireBearishCandle: true,
  requirePositiveAlpha: true,
  fastEma: 50,
  slowEma: 200,
  averageType: "SMA",
  crossDirection: "above",
  rallyMinimumScore: 65,
  rallyStage: "any",
};

export function makeLane(overrides: Partial<LaneOut> = {}): LaneOut {
  return {
    ema: 10,
    direction: "UPPER",
    distance: 12.5,
    basis: 4.2,
    upperBand: 10.1,
    lowerBand: -1.7,
    outside: true,
    ...overrides,
  };
}

export function makeSetup(overrides: Partial<SetupOut> = {}): SetupOut {
  return {
    date: "2026-08-12",
    open: 1450.5,
    high: 1462,
    low: 1431.25,
    close: 1438.75,
    bearish: true,
    fastCount: 2,
    laneMix: "UPPER",
    lanes: [
      makeLane({ ema: 10 }),
      makeLane({ ema: 20, distance: 9.4, upperBand: 8.8 }),
      makeLane({
        ema: 50,
        distance: 2.1,
        upperBand: 7.9,
        lowerBand: -5.5,
        outside: false,
        direction: null,
      }),
    ],
    outsideLanes: [
      makeLane({ ema: 10 }),
      makeLane({ ema: 20, distance: 9.4, upperBand: 8.8 }),
    ],
    ema200Distance: 4.62,
    ema800Distance: 11.38,
    // Percentage points, matching the canonical example in the API spec.
    stockReturn: 18.4,
    niftyReturn: 11.2,
    alpha: 7.2,
    comparisonAnchorDate: "2025-08-11",
    ...overrides,
  };
}

export function makeMatch(overrides: Partial<MatchOut> = {}): MatchOut {
  return {
    instrumentKey: "NSE_EQ|INE002A01018",
    symbol: "RELIANCE",
    latestDataDate: "2026-08-13",
    setups: [makeSetup()],
    ...overrides,
  };
}

export function makeGoldenCrossSetup(
  overrides: Partial<GoldenCrossSetupOut> = {},
): GoldenCrossSetupOut {
  return {
    date: "2026-08-13",
    close: 312.5,
    fastEmaValue: 201.25,
    slowEmaValue: 200.9,
    previousDate: "2026-08-12",
    previousFastEmaValue: 199.8,
    previousSlowEmaValue: 200.1,
    ...overrides,
  };
}

export function makeEmaCrossoverSetup(
  overrides: Partial<EmaCrossoverSetupOut> = {},
): EmaCrossoverSetupOut {
  return {
    date: "2026-08-12",
    close: 1438.75,
    fastLength: 20,
    slowLength: 50,
    fastValue: 1420.5,
    slowValue: 1410.25,
    previousDate: "2026-08-11",
    previousFastValue: 1405.1,
    previousSlowValue: 1408.4,
    direction: "above",
    separationPct: 0.7268,
    ...overrides,
  };
}

export function makeEmaClusterCrossSetup(
  overrides: Partial<EmaClusterCrossSetupOut> = {},
): EmaClusterCrossSetupOut {
  return {
    date: "2026-08-12",
    ema20CrossDate: "2026-08-08",
    ema50CrossDate: "2026-08-12",
    crossGapSessions: 4,
    signalAgeSessions: 5,
    close: 240,
    ema20: 232,
    ema50: 225,
    ema200: 220,
    nextResistance: 252,
    distanceToResistancePct: 5,
    ema20VolumeChangePct: 42.5,
    ema20VolumeRisen: true,
    ema50VolumeChangePct: -8.25,
    ema50VolumeRisen: false,
    ...overrides,
  };
}

export function makeEmaPullbackSetup(
  overrides: Partial<EmaPullbackSetupOut> = {},
): EmaPullbackSetupOut {
  return {
    date: "2026-08-13",
    low: 205.0,
    close: 212.0,
    ema50: 208.0,
    ema200: 190.0,
    rsi14: 56.4,
    atr14: 5.0,
    entryDate: "2026-08-14",
    entry: 213.0,
    stopLoss: 208.0,
    takeProfit: 223.0,
    ...overrides,
  };
}

export function makeBreakoutSetup(
  overrides: Partial<BreakoutSetupOut> = {},
): BreakoutSetupOut {
  return {
    date: "2026-08-13",
    high: 506,
    low: 498,
    close: 505,
    volume: 180000,
    averageVolume20: 100000,
    volumeRatio: 1.8,
    resistance20: 500,
    ema50: 470,
    ema200: 420,
    rsi14: 62,
    atr14: 6,
    priorAtr14: 7,
    extensionPct: 7.45,
    entryDate: "2026-08-14",
    entry: 507,
    stopLoss: 492,
    takeProfit: 537,
    ...overrides,
  };
}

export function makeWeeklyTrendlineSetup(
  overrides: Partial<WeeklyTrendlineBreakoutSetupOut> = {},
): WeeklyTrendlineBreakoutSetupOut {
  return {
    date: "2026-08-17",
    open: 112,
    high: 120,
    low: 110,
    close: 118,
    trendlineValue: 115,
    slopePerWeek: -1,
    touchCount: 3,
    touches: [
      { date: "2026-01-05", high: 145, lineValue: 145 },
      { date: "2026-03-16", high: 135, lineValue: 135 },
      { date: "2026-05-25", high: 125, lineValue: 125 },
    ],
    entryDate: null,
    entry: null,
    stopLoss: 110,
    ...overrides,
  };
}

export function makeSwingConfluenceSetup(
  overrides: Partial<SwingConfluenceSetupOut> = {},
): SwingConfluenceSetupOut {
  return {
    date: "2026-08-13",
    verdict: "STRONG_SWING_CANDIDATE",
    score: 82,
    setupType: "BREAKOUT",
    entry: 507,
    entrySemantics: "planned_at_latest_completed_close",
    stopLoss: 492,
    target1: 537,
    target2: 567,
    riskReward: 2,
    riskPct: 2.96,
    volumeRatio: 1.8,
    rsi14: 62,
    atr14: 6,
    ema20: 495,
    ema50: 470,
    ema200: 420,
    weeklyEma20: 450,
    weeklyEma50: 410,
    weeklyTrendlineBreakout: true,
    weeklyStage2: true,
    trendTemplate: true,
    volatilityContraction: true,
    chaikinMoneyFlow: 0.18,
    agreementCount: 5,
    frameworks: [
      "WEINSTEIN_STAGE_2",
      "MINERVINI_TREND_TEMPLATE",
      "VCP_CONTRACTION",
      "CHAIKIN_ACCUMULATION",
      "FRESH_BREAKOUT_OR_PULLBACK",
    ],
    reasons: ["Fresh breakout trigger occurred within two sessions."],
    ...overrides,
  };
}

export function makeScan(overrides: Partial<ScanOut> = {}): ScanOut {
  return {
    id: "6f1c8a5e-2b7d-4f3a-9c11-0d5e8a7b3c22",
    strategyId: "purple_setup",
    strategyName: "Purple Setup",
    timeframe: "day",
    status: "COMPLETED",
    source: "UPSTOX",
    startedAt: "2026-08-13T11:00:00+05:30",
    completedAt: "2026-08-13T11:02:31+05:30",
    asOfSession: "2026-08-13",
    sessionsChecked: ["2026-08-13", "2026-08-12", "2026-08-11"],
    settings: scanSettings,
    summary: { requested: 3, scanned: 3, matched: 1, invalid: 0 },
    matches: [makeMatch()],
    diagnostics: [],
    errorSummary: null,
    watchlistId: 1,
    watchlistName: "Nifty 200",
    ...overrides,
  };
}

/** Three matches with distinct dates, fast counts, directions and alphas. */
export function makeMultiMatchScan(): ScanOut {
  return makeScan({
    summary: { requested: 5, scanned: 5, matched: 3, invalid: 0 },
    matches: [
      makeMatch({
        instrumentKey: "NSE_EQ|INE002A01018",
        symbol: "RELIANCE",
        latestDataDate: "2026-08-13",
        setups: [
          makeSetup({
            date: "2026-08-12",
            fastCount: 2,
            laneMix: "UPPER",
            alpha: 7.2,
          }),
        ],
      }),
      makeMatch({
        instrumentKey: "NSE_EQ|INE467B01029",
        symbol: "TCS",
        latestDataDate: "2026-08-13",
        setups: [
          makeSetup({
            date: "2026-08-13",
            fastCount: 3,
            laneMix: "MIXED",
            alpha: 2.12,
            outsideLanes: [
              makeLane({ ema: 10, direction: "UPPER" }),
              makeLane({ ema: 20, direction: "LOWER" }),
              makeLane({ ema: 50, direction: "UPPER" }),
            ],
            lanes: [
              makeLane({ ema: 10, direction: "UPPER" }),
              makeLane({ ema: 20, direction: "LOWER" }),
              makeLane({ ema: 50, direction: "UPPER" }),
            ],
          }),
        ],
      }),
      makeMatch({
        instrumentKey: "NSE_EQ|INE009A01021",
        symbol: "INFY",
        latestDataDate: "2026-08-13",
        setups: [
          makeSetup({
            date: "2026-08-11",
            fastCount: 3,
            laneMix: "LOWER",
            alpha: 34.01,
            outsideLanes: [
              makeLane({ ema: 10, direction: "LOWER" }),
              makeLane({ ema: 20, direction: "LOWER" }),
              makeLane({ ema: 50, direction: "LOWER" }),
            ],
            lanes: [
              makeLane({ ema: 10, direction: "LOWER" }),
              makeLane({ ema: 20, direction: "LOWER" }),
              makeLane({ ema: 50, direction: "LOWER" }),
            ],
          }),
        ],
      }),
    ],
  });
}

export function makeDiagnostic(
  overrides: Partial<DiagnosticOut> = {},
): DiagnosticOut {
  return {
    instrumentKey: "NSE_EQ|INE123A01011",
    symbol: "NEWLISTCO",
    code: "INSUFFICIENT_HISTORY_EMA800",
    message: "Not enough completed daily history for EMA 800.",
    latestDataDate: "2026-08-13",
    ...overrides,
  };
}

export function makeAuthStatus(
  overrides: Partial<AuthStatusResponse> = {},
): AuthStatusResponse {
  return {
    connected: true,
    configured: true,
    expiresAt: "2026-08-14T05:30:00+05:30",
    expiresInSeconds: 7200,
    needsReconnect: false,
    upstoxUserId: "UP1234",
    connectedAt: "2026-08-13T09:15:00+05:30",
    ...overrides,
  };
}

export function makeDataStatus(
  overrides: Partial<DataStatusResponse> = {},
): DataStatusResponse {
  return {
    timeframe: "day",
    provider: "upstox",
    instrumentsRefreshedAt: "2026-08-13T08:00:00+05:30",
    instrumentsStale: false,
    benchmarkInstrumentKey: "NSE_INDEX|Nifty 50",
    benchmarkLatestSession: "2026-08-13",
    latestCompletedSession: "2026-08-13",
    currentSessionIncomplete: false,
    marketCloseFinalization: "16:00",
    timezone: "Asia/Kolkata",
    instruments: [],
    ...overrides,
  };
}

export function makeInstrument(
  overrides: Partial<InstrumentOut> = {},
): InstrumentOut {
  return {
    instrumentKey: "NSE_EQ|INE002A01018",
    symbol: "RELIANCE",
    name: "Reliance Industries Limited",
    exchange: "NSE",
    segment: "NSE_EQ",
    instrumentType: "EQ",
    isin: "INE002A01018",
    active: true,
    ...overrides,
  };
}

export function makeResolution(
  overrides: Partial<SymbolResolution> = {},
): SymbolResolution {
  return {
    input: "NOTAREALSYMBOL",
    status: "NOT_FOUND",
    instrument: null,
    candidates: [],
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// Swing analysis
// ---------------------------------------------------------------------------

export function makeSwingFactor(
  overrides: Partial<SwingFactor> = {},
): SwingFactor {
  return {
    key: "daily_ema_stack",
    label: "Daily EMA stack",
    pillar: "TREND",
    value: 8.29,
    display: "+8.29%",
    unit: "%",
    points: 6,
    maxPoints: 6,
    available: true,
    verdict: "STRONG",
    note: "Full stack: close > EMA 20 > EMA 50 > EMA 200.",
    ...overrides,
  };
}

export function makeSwingPillar(
  overrides: Partial<SwingPillar> = {},
): SwingPillar {
  return {
    key: "TREND",
    label: "Trend",
    description: "Is price above its averages?",
    points: 20,
    maxPoints: 22,
    availablePoints: 22,
    score: 90.9,
    available: true,
    factors: [makeSwingFactor()],
    ...overrides,
  };
}

export function makeSwingTradePlan(
  overrides: Partial<SwingTradePlan> = {},
): SwingTradePlan {
  return {
    entry: 225.18,
    entrySemantics: "planned_at_latest_completed_close",
    stopLoss: 219.69,
    risk: 5.49,
    riskPct: 2.44,
    target1: 236.16,
    target2: 241.65,
    riskReward: 2,
    target1Pct: 4.88,
    target2Pct: 7.31,
    atr14: 4.1,
    atrPct: 1.82,
    resistanceCapApplied: false,
    viable: true,
    note: "Stop is a tenth of an ATR under the 10-session low; first target is 2R.",
    ...overrides,
  };
}

export function makeSwingKeyStats(
  overrides: Partial<SwingKeyStats> = {},
): SwingKeyStats {
  return {
    close: 225.18,
    previousClose: 223.4,
    changePct: 0.8,
    open: 224.05,
    high: 226.1,
    low: 222.9,
    volume: 1_180_000,
    averageVolume20: 1_000_000,
    volumeRatio: 1.18,
    averageTurnover20: 241_000_000,
    ema20: 224.4,
    ema50: 218.2,
    ema200: 207.9,
    ema200SlopePct: 1.86,
    weeklyEma20: 219.6,
    weeklyEma50: 203.7,
    weeklySma30: 208.1,
    rsi14: 56.9,
    weeklyRsi14: 64.9,
    atr14: 4.1,
    atrPct: 1.82,
    high52Week: 228.4,
    low52Week: 168.2,
    from52WeekHighPct: -1.41,
    from52WeekLowPct: 33.87,
    resistance20: 226.9,
    distanceToResistancePct: 0.76,
    extensionFromEma20Pct: 0.35,
    return21Pct: 2.19,
    return63Pct: 7.4,
    return248Pct: 34.2,
    benchmarkReturn248Pct: 18.19,
    alpha248Pct: 16.01,
    relativeStrength63Pct: 3.69,
    chaikinMoneyFlow: 0.384,
    upDownVolumeRatio: 1.17,
    bollingerWidthPct: 5.2,
    bollingerWidthPercentile: 32,
    ...overrides,
  };
}

export function makeSwingReport(
  overrides: Partial<SwingReport> = {},
): SwingReport {
  return {
    instrumentKey: "NSE_EQ|ACME",
    symbol: "ACME",
    name: "Acme Industries Limited",
    isin: "INE000A01001",
    asOfDate: "2026-08-12",
    score: 79,
    earnedPoints: 79,
    availablePoints: 100,
    verdict: "CONSTRUCTIVE",
    verdictLabel: "Constructive",
    headline: "ACME scores 79/100 — constructive swing evidence.",
    summary:
      "ACME scores 79/100 — constructive swing evidence. Its strongest pillar is trend at 91/100.",
    pillars: [
      makeSwingPillar(),
      makeSwingPillar({
        key: "MOMENTUM",
        label: "Momentum",
        points: 12,
        maxPoints: 15,
        availablePoints: 15,
        score: 80,
        factors: [
          makeSwingFactor({
            key: "rsi14_daily",
            label: "Daily RSI 14",
            pillar: "MOMENTUM",
            value: 56.9,
            display: "56.9",
            unit: "",
            points: 5,
            maxPoints: 5,
            note: "RSI 14 is 56.9 — inside the healthy 55-68 swing band.",
          }),
        ],
      }),
      makeSwingPillar({
        key: "FUNDAMENTALS",
        label: "Fundamentals",
        points: 0,
        maxPoints: 15,
        availablePoints: 0,
        score: 0,
        available: false,
        factors: [
          makeSwingFactor({
            key: "revenue_growth",
            label: "Revenue growth",
            pillar: "FUNDAMENTALS",
            value: null,
            display: "—",
            points: 0,
            maxPoints: 4,
            available: false,
            verdict: "UNAVAILABLE",
            note: "Upstox published no revenue history for this ISIN.",
          }),
        ],
      }),
    ],
    tradePlan: makeSwingTradePlan(),
    keyStats: makeSwingKeyStats(),
    flags: [
      {
        code: "thin_liquidity",
        label: "Thin liquidity",
        detail: "Average turnover is only ₹4.00 L a session.",
        severity: "high",
      },
      {
        code: "fundamentals_unavailable",
        label: "Fundamentals unavailable",
        detail: "Upstox published no fundamentals for this instrument.",
        severity: "low",
      },
    ],
    strengths: ["Full stack: close > EMA 20 > EMA 50 > EMA 200."],
    weaknesses: [
      "The latest session traded 0.99x its prior 20-session average.",
    ],
    dataQuality: {
      dailyBars: 600,
      weeklyBars: 139,
      dailyRowsDropped: 0,
      weeklyRowsDropped: 0,
      latestDailyDate: "2026-08-12",
      latestWeeklyDate: "2026-08-10",
      benchmarkAligned: true,
      fundamentalsAvailable: false,
      fundamentalsNote: "income: 404",
    },
    config: { comparisonBars: 248 },
    ...overrides,
  };
}

export function makeSwingAnalysis(
  overrides: Partial<SwingAnalysisResponse> = {},
): SwingAnalysisResponse {
  return {
    requested: 1,
    analyzed: 1,
    latestCompletedSession: "2026-08-12",
    benchmarkInstrumentKey: "NSE_INDEX|Nifty 50",
    synced: false,
    reports: [makeSwingReport()],
    unresolved: [],
    failures: [],
    ...overrides,
  };
}
