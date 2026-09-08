/**
 * Date and number formatting.
 *
 * Every timestamp in this app belongs to the NSE trading day, so it is always
 * rendered in `Asia/Kolkata` and always labelled IST. Nothing here may depend
 * on the browser's local timezone.
 */

export const IST_TIME_ZONE = "Asia/Kolkata";
export const IST_LABEL = "IST";

const DATE_TIME_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const TIME_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const DATE_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  year: "numeric",
  month: "short",
  day: "2-digit",
});

function toDate(value: string | number | Date | null | undefined): Date | null {
  if (value === null || value === undefined || value === "") return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * Format an ISO timestamp as `14 Aug 2026, 16:30 IST`.
 * Returns `fallback` for null/invalid input.
 */
export function formatIst(
  value: string | number | Date | null | undefined,
  fallback = "—",
): string {
  const date = toDate(value);
  if (!date) return fallback;
  return `${DATE_TIME_FORMATTER.format(date).replace(/ /g, " ")} ${IST_LABEL}`;
}

/** Format an ISO timestamp as `16:30 IST`. */
export function formatIstTime(
  value: string | number | Date | null | undefined,
  fallback = "—",
): string {
  const date = toDate(value);
  if (!date) return fallback;
  return `${TIME_FORMATTER.format(date).replace(/ /g, " ")} ${IST_LABEL}`;
}

/**
 * Format a plain session date (`YYYY-MM-DD`) as `14 Aug 2026`.
 *
 * Session dates carry no time component, so they are anchored to midday UTC
 * before formatting. That keeps the calendar day stable in IST (UTC+5:30) and
 * makes the result independent of the machine's timezone.
 */
export function formatSessionDate(
  value: string | null | undefined,
  fallback = "—",
): string {
  if (!value) return fallback;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return fallback;
  const [, year, month, day] = match;
  const date = new Date(`${year}-${month}-${day}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return fallback;
  return DATE_FORMATTER.format(date);
}

/** Join session dates for display, newest first as returned by the backend. */
export function formatSessionDates(
  values: readonly string[] | null | undefined,
  fallback = "—",
): string {
  if (!values || values.length === 0) return fallback;
  return values.map((value) => formatSessionDate(value)).join(", ");
}

/** Fixed-decimal number, `—` for non-finite input. */
export function formatNumber(
  value: number | null | undefined,
  digits = 2,
  fallback = "—",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  return value.toFixed(digits);
}

/**
 * Sign-prefixed value so a positive/negative reading never depends on colour.
 * `+1.23` / `-1.23` / `0.00`.
 */
export function formatSigned(
  value: number | null | undefined,
  digits = 2,
  fallback = "—",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  if (value === 0) return value.toFixed(digits);
  const sign = value > 0 ? "+" : "-";
  return `${sign}${Math.abs(value).toFixed(digits)}`;
}

/**
 * Render a percentage-point value, sign-prefixed: `+18.40%` / `-7.14%`.
 *
 * The engine emits every one of these on ONE consistent scale — already in
 * percentage points, never as a fraction. `stockReturn`, `niftyReturn` and
 * `alpha` come from `((current - past) / past) * 100`, and `distance`,
 * `basis`, `upperBand`, `lowerBand`, `ema200Distance` and `ema800Distance`
 * share that scale. So `18.40` means 18.40% and must NOT be multiplied again.
 */
export function formatSignedPercent(
  value: number | null | undefined,
  digits = 2,
  fallback = "—",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  return `${formatSigned(value, digits)}%`;
}

/**
 * Rupee amounts in the units an Indian market participant reads them in:
 * `₹2.41 Cr`, `₹18.40 L`, `₹4,200`. A daily turnover printed as `24100000`
 * is technically correct and practically unreadable.
 */
export function formatInrCompact(
  value: number | null | undefined,
  fallback = "—",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  const magnitude = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (magnitude >= 10_000_000)
    return `${sign}₹${(magnitude / 10_000_000).toFixed(2)} Cr`;
  if (magnitude >= 100_000)
    return `${sign}₹${(magnitude / 100_000).toFixed(2)} L`;
  return `${sign}₹${Math.round(magnitude).toLocaleString("en-IN")}`;
}

/** Whole-number counts with Indian grouping: `12,45,678`. */
export function formatCount(
  value: number | null | undefined,
  fallback = "—",
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  return Math.round(value).toLocaleString("en-IN");
}

/** Relative duration in whole units, e.g. `2 h 15 m`. */
export function formatDuration(
  seconds: number | null | undefined,
  fallback = "—",
): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
    return fallback;
  }
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (hours > 0) return `${hours} h ${minutes} m`;
  if (minutes > 0) return `${minutes} m`;
  return `${total} s`;
}

/** Pluralise a count: `1 symbol`, `4 symbols`. */
export function pluralize(count: number, singular: string, plural?: string) {
  return `${count} ${count === 1 ? singular : (plural ?? `${singular}s`)}`;
}
