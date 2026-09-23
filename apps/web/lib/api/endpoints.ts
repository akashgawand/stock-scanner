/**
 * One typed function per backend endpoint.
 *
 * Paths mirror `services/scanner/app/api/v1`. Everything except `/health`
 * lives under `/api/v1`.
 */

import { apiUrl, request, requestWithStatus } from "./client";
import type {
  AuthStatusResponse,
  BacktestOut,
  BacktestRequest,
  CsvScanOptions,
  DataStatusResponse,
  DataSyncRequest,
  DataSyncAcceptedResponse,
  DataSyncResult,
  DataSyncRunOut,
  DataSyncResponse,
  HealthResponse,
  InstrumentRefreshResponse,
  InstrumentSearchResponse,
  ScanAcceptedResponse,
  ScanCreateRequest,
  ScanCreateResult,
  ScanListResponse,
  ScanOut,
  ScheduleSettings,
  ScheduleUpdate,
  StrategyListResponse,
  SwingAnalysisRequest,
  SwingAnalysisResponse,
  WatchlistCreate,
  WatchlistOut,
  WatchlistPreset,
  WatchlistPresetListResponse,
  WatchlistSummaryListResponse,
  WatchlistSymbolsUpdate,
} from "./types";

const V1 = "/api/v1";

export interface CallOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
}

// ---------------------------------------------------------------------------
// Health & auth
// ---------------------------------------------------------------------------

export function getHealth(options: CallOptions = {}): Promise<HealthResponse> {
  return request<HealthResponse>("/health", { ...options, timeoutMs: 8_000 });
}

export function getAuthStatus(
  options: CallOptions = {},
): Promise<AuthStatusResponse> {
  return request<AuthStatusResponse>(`${V1}/auth/upstox/status`, options);
}

/**
 * `GET /api/v1/auth/upstox/start` responds with a 302 to Upstox. It cannot be
 * followed by `fetch` (cross-origin, and the user must see the consent page),
 * so the browser is navigated to it directly.
 */
export function upstoxStartUrl(): string {
  return apiUrl(`${V1}/auth/upstox/start`);
}

export function disconnectUpstox(options: CallOptions = {}): Promise<void> {
  return request<void>(`${V1}/auth/upstox/connection`, {
    ...options,
    method: "DELETE",
  });
}

// ---------------------------------------------------------------------------
// Instruments
// ---------------------------------------------------------------------------

export function refreshInstruments(
  options: CallOptions = {},
): Promise<InstrumentRefreshResponse> {
  return request<InstrumentRefreshResponse>(`${V1}/instruments/refresh`, {
    ...options,
    method: "POST",
    timeoutMs: options.timeoutMs ?? 120_000,
  });
}

export function searchInstruments(
  query: string,
  limit = 20,
  options: CallOptions = {},
): Promise<InstrumentSearchResponse> {
  return request<InstrumentSearchResponse>(`${V1}/instruments/search`, {
    ...options,
    query: { q: query, limit },
    timeoutMs: options.timeoutMs ?? 10_000,
  });
}

// ---------------------------------------------------------------------------
// Watchlists
// ---------------------------------------------------------------------------

export function createWatchlist(
  payload: WatchlistCreate,
  options: CallOptions = {},
): Promise<WatchlistOut> {
  return request<WatchlistOut>(`${V1}/watchlists`, {
    ...options,
    method: "POST",
    body: payload,
  });
}

export function listWatchlistSummaries(
  options: CallOptions = {},
): Promise<WatchlistSummaryListResponse> {
  return request<WatchlistSummaryListResponse>(
    `${V1}/watchlists/summaries`,
    options,
  );
}

export function listWatchlistPresets(
  options: CallOptions = {},
): Promise<WatchlistPresetListResponse> {
  return request<WatchlistPresetListResponse>(
    `${V1}/watchlists/presets`,
    options,
  );
}

export function createPresetWatchlist(
  preset: WatchlistPreset["slug"],
  options: CallOptions = {},
): Promise<WatchlistOut> {
  return request<WatchlistOut>(`${V1}/watchlists/presets/${preset}`, {
    ...options,
    method: "POST",
    timeoutMs: options.timeoutMs ?? 60_000,
  });
}

export function getWatchlist(
  id: number,
  options: CallOptions = {},
): Promise<WatchlistOut> {
  return request<WatchlistOut>(`${V1}/watchlists/${id}`, options);
}

export function updateWatchlistSymbols(
  id: number,
  payload: WatchlistSymbolsUpdate,
  options: CallOptions = {},
): Promise<WatchlistOut> {
  return request<WatchlistOut>(`${V1}/watchlists/${id}/symbols`, {
    ...options,
    method: "PUT",
    body: payload,
  });
}

export function deleteWatchlist(
  id: number,
  options: CallOptions = {},
): Promise<void> {
  return request<void>(`${V1}/watchlists/${id}`, {
    ...options,
    method: "DELETE",
  });
}

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------

export function syncData(
  payload: DataSyncRequest,
  options: CallOptions = {},
): Promise<DataSyncResult> {
  return requestWithStatus<DataSyncResponse | DataSyncAcceptedResponse>(
    `${V1}/data/sync`,
    {
      ...options,
      method: "POST",
      body: payload,
      timeoutMs: options.timeoutMs ?? 30_000,
    },
  ).then(({ status, data }) =>
    status === 202
      ? { accepted: true, pending: data as DataSyncAcceptedResponse }
      : { accepted: false, sync: data as DataSyncResponse },
  );
}

export function getDataSync(
  syncId: string,
  options: CallOptions = {},
): Promise<DataSyncRunOut> {
  return request<DataSyncRunOut>(`${V1}/data/sync/${syncId}`, options);
}

export function stopDataSync(
  syncId: string,
  options: CallOptions = {},
): Promise<DataSyncRunOut> {
  return request<DataSyncRunOut>(`${V1}/data/sync/${syncId}`, {
    ...options,
    method: "DELETE",
  });
}

export function getActiveDataSync(
  watchlistId?: number | null,
  options: CallOptions = {},
): Promise<DataSyncRunOut> {
  return request<DataSyncRunOut>(`${V1}/data/sync/active`, {
    ...options,
    query: { watchlistId: watchlistId ?? undefined },
  });
}

export function getDataStatus(
  watchlistId?: number | null,
  timeframe: "day" | "week" = "day",
  options: CallOptions = {},
): Promise<DataStatusResponse> {
  return request<DataStatusResponse>(`${V1}/data/status`, {
    ...options,
    query: { watchlistId: watchlistId ?? undefined, timeframe },
  });
}

// ---------------------------------------------------------------------------
// Scans
// ---------------------------------------------------------------------------

export function listStrategies(
  options: CallOptions = {},
): Promise<StrategyListResponse> {
  return request<StrategyListResponse>(`${V1}/strategies`, options);
}

export function createBacktest(
  payload: BacktestRequest,
  options: CallOptions = {},
): Promise<BacktestOut> {
  return request<BacktestOut>(`${V1}/backtests`, {
    ...options,
    method: "POST",
    body: payload,
    timeoutMs: options.timeoutMs ?? 120_000,
  });
}

/**
 * Start a scan. The backend answers 200 with a finished `ScanOut`, or 202 with
 * `{id, status, pollUrl}` that the caller must poll.
 */
export async function createScan(
  payload: ScanCreateRequest,
  options: CallOptions = {},
): Promise<ScanCreateResult> {
  const { status, data } = await requestWithStatus<
    ScanOut | ScanAcceptedResponse
  >(`${V1}/scans`, {
    ...options,
    method: "POST",
    body: payload,
    timeoutMs: options.timeoutMs ?? 120_000,
  });

  if (status === 202) {
    return { accepted: true, pending: data as ScanAcceptedResponse };
  }
  return { accepted: false, scan: data as ScanOut };
}

export function listScans(
  options: CallOptions = {},
): Promise<ScanListResponse> {
  return request<ScanListResponse>(`${V1}/scans`, options);
}

export function getLatestScan(options: CallOptions = {}): Promise<ScanOut> {
  return request<ScanOut>(`${V1}/scans/latest`, options);
}

export function getScan(
  scanId: string,
  options: CallOptions = {},
): Promise<ScanOut> {
  return request<ScanOut>(`${V1}/scans/${scanId}`, options);
}

export function createCsvScan(
  file: File,
  csvOptions: CsvScanOptions,
  options: CallOptions = {},
): Promise<ScanOut> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("benchmarkSymbol", csvOptions.benchmarkSymbol);
  formData.append("strategyId", csvOptions.strategyId);

  const optionalFields: Array<[string, number | null | undefined]> = [
    ["lookbackSessions", csvOptions.lookbackSessions],
    ["comparisonBars", csvOptions.comparisonBars],
    ["bbPeriod", csvOptions.bbPeriod],
    ["bbStdDev", csvOptions.bbStdDev],
    ["minimumFastLanes", csvOptions.minimumFastLanes],
    ["fastEma", csvOptions.fastEma],
    ["slowEma", csvOptions.slowEma],
    ["rallyMinimumScore", csvOptions.rallyMinimumScore],
  ];
  for (const [name, value] of optionalFields) {
    if (value !== undefined && value !== null) {
      formData.append(name, String(value));
    }
  }

  const optionalTextFields: Array<[string, string | null | undefined]> = [
    ["crossDirection", csvOptions.crossDirection],
    ["timeframe", csvOptions.timeframe],
    ["rallyStage", csvOptions.rallyStage],
  ];
  for (const [name, value] of optionalTextFields) {
    if (value !== undefined && value !== null) {
      formData.append(name, value);
    }
  }

  return request<ScanOut>(`${V1}/scans/csv`, {
    ...options,
    method: "POST",
    formData,
    timeoutMs: options.timeoutMs ?? 300_000,
  });
}

// ---------------------------------------------------------------------------
// Swing analysis
// ---------------------------------------------------------------------------

/**
 * Score one or more symbols for a swing trade.
 *
 * Always answers inline — the backend caps the request at
 * `MAX_ANALYSIS_SYMBOLS` precisely so there is nothing to poll. The generous
 * timeout covers the on-demand candle sync a never-before-seen symbol needs.
 */
export function analyzeSwing(
  payload: SwingAnalysisRequest,
  options: CallOptions = {},
): Promise<SwingAnalysisResponse> {
  return request<SwingAnalysisResponse>(`${V1}/analysis/swing`, {
    ...options,
    method: "POST",
    body: payload,
    timeoutMs: options.timeoutMs ?? 240_000,
  });
}

// ---------------------------------------------------------------------------
// Schedule
// ---------------------------------------------------------------------------

export function getSchedule(
  options: CallOptions = {},
): Promise<ScheduleSettings> {
  return request<ScheduleSettings>(`${V1}/schedule`, options);
}

export function updateSchedule(
  payload: ScheduleUpdate,
  options: CallOptions = {},
): Promise<ScheduleSettings> {
  return request<ScheduleSettings>(`${V1}/schedule`, {
    ...options,
    method: "PUT",
    body: payload,
  });
}
