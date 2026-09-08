/**
 * Typed fetch wrapper for the scanner API.
 *
 * Every non-2xx response is turned into an `ApiError` carrying the backend's
 * stable `code`, the human-readable `message`, the `details` object and the
 * HTTP `status`. Callers surface `error.message` — never a raw stack.
 */

import type { ErrorResponse } from "./types";

export const DEFAULT_TIMEOUT_MS = 30_000;

export function apiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
  return raw.replace(/\/+$/, "");
}

/** Absolute URL for a backend path, e.g. `/api/v1/scans`. */
export function apiUrl(path: string): string {
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${apiBaseUrl()}${suffix}`;
}

export class ApiError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly status: number;

  constructor(
    message: string,
    options: {
      code: string;
      status: number;
      details?: Record<string, unknown>;
      cause?: unknown;
    },
  ) {
    super(message, { cause: options.cause });
    this.name = "ApiError";
    this.code = options.code;
    this.status = options.status;
    this.details = options.details ?? {};
  }

  /** Auth problems the user can fix by connecting or reconnecting Upstox. */
  get isAuthProblem(): boolean {
    return (
      this.code === "UPSTOX_AUTH_EXPIRED" ||
      this.code === "UPSTOX_NOT_CONNECTED" ||
      this.code === "UPSTOX_NOT_CONFIGURED"
    );
  }

  /** True when the request never reached the backend. */
  get isNetworkProblem(): boolean {
    return this.status === 0;
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

/** Best-effort human message for anything thrown by the client layer. */
export function errorMessage(error: unknown): string {
  if (isApiError(error)) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  if (typeof value !== "object" || value === null) return false;
  const body = (value as { error?: unknown }).error;
  if (typeof body !== "object" || body === null) return false;
  const { code, message } = body as { code?: unknown; message?: unknown };
  return typeof code === "string" && typeof message === "string";
}

async function toApiError(response: Response): Promise<ApiError> {
  let payload: unknown = null;
  try {
    const text = await response.text();
    payload = text ? (JSON.parse(text) as unknown) : null;
  } catch {
    payload = null;
  }

  if (isErrorResponse(payload)) {
    const details = payload.error.details;
    return new ApiError(payload.error.message, {
      code: payload.error.code,
      status: response.status,
      details:
        typeof details === "object" && details !== null
          ? (details as Record<string, unknown>)
          : {},
    });
  }

  return new ApiError(`Request failed with status ${response.status}.`, {
    code: "INTERNAL_ERROR",
    status: response.status,
  });
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** JSON-serialisable request body. Mutually exclusive with `formData`. */
  body?: unknown;
  formData?: FormData;
  query?: Record<string, string | number | boolean | null | undefined>;
  signal?: AbortSignal;
  timeoutMs?: number;
  headers?: Record<string, string>;
}

function buildUrl(path: string, query: RequestOptions["query"]): string {
  const url = new URL(apiUrl(path));
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === "") continue;
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

/** Result of a successful call, carrying the HTTP status for 200-vs-202 cases. */
export interface ApiResponse<T> {
  status: number;
  data: T;
}

/**
 * Perform a request and decode JSON, returning the status alongside the body.
 * `204 No Content` and empty bodies decode to `undefined`.
 */
export async function requestWithStatus<T>(
  path: string,
  options: RequestOptions = {},
): Promise<ApiResponse<T>> {
  const {
    method = "GET",
    body,
    formData,
    query,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers = {},
  } = options;

  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort(new DOMException("Request timed out", "TimeoutError"));
  }, timeoutMs);

  const onExternalAbort = () => {
    controller.abort(signal?.reason);
  };
  if (signal) {
    if (signal.aborted) controller.abort(signal.reason);
    else signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const requestHeaders: Record<string, string> = {
    Accept: "application/json",
    ...headers,
  };
  let payload: BodyInit | undefined;

  if (formData) {
    // Let the browser set the multipart boundary.
    payload = formData;
  } else if (body !== undefined) {
    payload = JSON.stringify(body);
    requestHeaders["Content-Type"] = "application/json";
  }

  let timedOut = false;
  const markTimeout = () => {
    timedOut = true;
  };
  controller.signal.addEventListener("abort", () => {
    const reason: unknown = controller.signal.reason;
    if (reason instanceof DOMException && reason.name === "TimeoutError") {
      markTimeout();
    }
  });

  try {
    const response = await fetch(buildUrl(path, query), {
      method,
      headers: requestHeaders,
      body: payload,
      signal: controller.signal,
      cache: "no-store",
      credentials: "include",
    });

    if (!response.ok) {
      throw await toApiError(response);
    }

    if (response.status === 204) {
      return { status: response.status, data: undefined as T };
    }

    const text = await response.text();
    if (!text) return { status: response.status, data: undefined as T };
    return { status: response.status, data: JSON.parse(text) as T };
  } catch (error) {
    if (isApiError(error)) throw error;

    if (timedOut) {
      throw new ApiError(
        `The request to the scanner service timed out after ${Math.round(
          timeoutMs / 1000,
        )}s.`,
        { code: "PROVIDER_UNAVAILABLE", status: 0, cause: error },
      );
    }

    if (signal?.aborted) {
      throw new ApiError("The request was cancelled.", {
        code: "REQUEST_CANCELLED",
        status: 0,
        cause: error,
      });
    }

    if (error instanceof SyntaxError) {
      throw new ApiError(
        "The scanner service returned a response the app could not read.",
        { code: "PROVIDER_BAD_RESPONSE", status: 0, cause: error },
      );
    }

    throw new ApiError(
      `Could not reach the scanner service at ${apiBaseUrl()}. Check that it is running.`,
      { code: "PROVIDER_UNAVAILABLE", status: 0, cause: error },
    );
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", onExternalAbort);
  }
}

/** Perform a request and decode JSON, discarding the HTTP status. */
export async function request<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { data } = await requestWithStatus<T>(path, options);
  return data;
}
