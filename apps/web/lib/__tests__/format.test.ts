import { afterEach, describe, expect, it } from "vitest";

import {
  formatCount,
  formatDuration,
  formatInrCompact,
  formatIst,
  formatIstTime,
  formatNumber,
  formatSessionDate,
  formatSessionDates,
  formatSigned,
  formatSignedPercent,
  pluralize,
} from "@/lib/format";
import { makeSetup } from "@/test/fixtures";

const ORIGINAL_TZ = process.env.TZ;

afterEach(() => {
  process.env.TZ = ORIGINAL_TZ;
});

describe("formatIst", () => {
  it("renders an IST-labelled timestamp", () => {
    // 2026-08-13T05:30:00Z is exactly 11:00 IST.
    expect(formatIst("2026-08-13T05:30:00Z")).toBe("13 Aug 2026, 11:00 IST");
  });

  it("converts a UTC instant into the Indian calendar day", () => {
    // 20:00 UTC is already the next day at 01:30 IST.
    expect(formatIst("2026-08-13T20:00:00Z")).toBe("14 Aug 2026, 01:30 IST");
  });

  it("honours the offset carried by the input string", () => {
    expect(formatIst("2026-08-13T11:00:00+05:30")).toBe(
      "13 Aug 2026, 11:00 IST",
    );
  });

  it("produces IST regardless of the machine timezone", () => {
    const instant = "2026-08-13T05:30:00Z";
    const results: string[] = [];

    for (const zone of [
      "UTC",
      "America/New_York",
      "Asia/Tokyo",
      "Pacific/Kiritimati",
    ]) {
      process.env.TZ = zone;
      results.push(formatIst(instant));
    }

    expect(new Set(results).size).toBe(1);
    expect(results[0]).toBe("13 Aug 2026, 11:00 IST");
  });

  it("never falls back to the browser's local rendering for a session date", () => {
    process.env.TZ = "Pacific/Kiritimati";
    expect(formatSessionDate("2026-08-13")).toBe("13 Aug 2026");
    process.env.TZ = "Pacific/Midway";
    expect(formatSessionDate("2026-08-13")).toBe("13 Aug 2026");
  });

  it("returns the fallback for null, undefined and unparseable input", () => {
    expect(formatIst(null)).toBe("—");
    expect(formatIst(undefined)).toBe("—");
    expect(formatIst("")).toBe("—");
    expect(formatIst("not-a-date")).toBe("—");
    expect(formatIst(null, "never")).toBe("never");
  });
});

describe("formatIstTime", () => {
  it("renders a 24-hour IST clock time", () => {
    expect(formatIstTime("2026-08-13T11:00:00+05:30")).toBe("11:00 IST");
  });

  it("uses 00 rather than 24 at midnight IST", () => {
    expect(formatIstTime("2026-08-13T00:00:00+05:30")).toBe("00:00 IST");
  });
});

describe("formatSessionDate", () => {
  it("formats a plain session date", () => {
    expect(formatSessionDate("2026-08-13")).toBe("13 Aug 2026");
  });

  it("falls back for malformed values", () => {
    expect(formatSessionDate("13/08/2026")).toBe("—");
    expect(formatSessionDate(null)).toBe("—");
  });

  it("joins a session list newest-first as given", () => {
    expect(formatSessionDates(["2026-08-13", "2026-08-12", "2026-08-11"])).toBe(
      "13 Aug 2026, 12 Aug 2026, 11 Aug 2026",
    );
    expect(formatSessionDates([])).toBe("—");
  });
});

describe("numeric formatting", () => {
  it("always sign-prefixes so a reading never depends on colour", () => {
    expect(formatSigned(0.1128)).toBe("+0.11");
    expect(formatSigned(-0.1128)).toBe("-0.11");
    expect(formatSigned(0)).toBe("0.00");
    expect(formatSigned(0.1128, 4)).toBe("+0.1128");
  });

  it("treats its input as percentage points, never as a fraction", () => {
    expect(formatSignedPercent(18.42)).toBe("+18.42%");
    expect(formatSignedPercent(-7.14)).toBe("-7.14%");
    // A genuinely tiny return stays tiny — it is not scaled up to 18.42%.
    expect(formatSignedPercent(0.1842)).toBe("+0.18%");
    expect(formatSignedPercent(0)).toBe("0.00%");
  });

  it("renders the spec's canonical setup without multiplying by 100", () => {
    // services/scanner computes these as ((now - then) / then) * 100, so the
    // payload is already in percentage points. Multiplying again produced
    // "+1840.00%" — this test exists to keep that regression out.
    const setup = makeSetup();

    expect(formatSignedPercent(setup.stockReturn)).toBe("+18.40%");
    expect(formatSignedPercent(setup.niftyReturn)).toBe("+11.20%");
    expect(formatSignedPercent(setup.alpha)).toBe("+7.20%");

    expect(formatSignedPercent(setup.stockReturn)).not.toBe("+1840.00%");
    expect(formatSignedPercent(setup.niftyReturn)).not.toBe("+1120.00%");
    expect(formatSignedPercent(setup.alpha)).not.toBe("+720.00%");
  });

  it("uses the same scale for EMA distances as for returns", () => {
    const setup = makeSetup();
    expect(formatSignedPercent(setup.ema200Distance)).toBe("+4.62%");
    expect(formatSignedPercent(setup.ema800Distance)).toBe("+11.38%");
  });

  it("guards against non-finite numbers", () => {
    expect(formatNumber(Number.NaN)).toBe("—");
    expect(formatSigned(Number.POSITIVE_INFINITY)).toBe("—");
    expect(formatSignedPercent(null)).toBe("—");
  });

  it("formats durations in whole units", () => {
    expect(formatDuration(7200)).toBe("2 h 0 m");
    expect(formatDuration(900)).toBe("15 m");
    expect(formatDuration(45)).toBe("45 s");
    expect(formatDuration(null)).toBe("—");
  });

  it("pluralises counts", () => {
    expect(pluralize(1, "symbol")).toBe("1 symbol");
    expect(pluralize(4, "symbol")).toBe("4 symbols");
    expect(pluralize(2, "match", "matches")).toBe("2 matches");
  });
});

describe("formatInrCompact", () => {
  it("reads turnover in the units an Indian market participant uses", () => {
    expect(formatInrCompact(241_000_000)).toBe("₹24.10 Cr");
    expect(formatInrCompact(10_000_000)).toBe("₹1.00 Cr");
    expect(formatInrCompact(1_840_000)).toBe("₹18.40 L");
    expect(formatInrCompact(100_000)).toBe("₹1.00 L");
    expect(formatInrCompact(4_200)).toBe("₹4,200");
    expect(formatInrCompact(-4_200)).toBe("-₹4,200");
  });

  it("falls back for non-finite input", () => {
    expect(formatInrCompact(null)).toBe("—");
    expect(formatInrCompact(Number.NaN)).toBe("—");
    expect(formatInrCompact(undefined, "n/a")).toBe("n/a");
  });
});

describe("formatCount", () => {
  it("groups whole numbers the Indian way", () => {
    expect(formatCount(1_245_678)).toBe("12,45,678");
    expect(formatCount(999)).toBe("999");
    expect(formatCount(1_180_000.4)).toBe("11,80,000");
  });

  it("falls back for non-finite input", () => {
    expect(formatCount(null)).toBe("—");
    expect(formatCount(Number.POSITIVE_INFINITY)).toBe("—");
  });
});
