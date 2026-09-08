import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  EmaCrossoverSettings,
  emaCrossoverSettingsError,
} from "@/components/ema-crossover-settings";
import type { EmaCrossoverSettingsProps } from "@/components/ema-crossover-settings";

function renderSettings(overrides: Partial<EmaCrossoverSettingsProps> = {}) {
  const props: EmaCrossoverSettingsProps = {
    idPrefix: "test",
    fastValue: "20",
    slowValue: "50",
    direction: "above",
    timeframe: "day",
    onFastChange: vi.fn(),
    onSlowChange: vi.fn(),
    onDirectionChange: vi.fn(),
    onTimeframeChange: vi.fn(),
    ...overrides,
  };
  render(<EmaCrossoverSettings {...props} />);
  return props;
}

describe("emaCrossoverSettingsError", () => {
  it("accepts a smaller fast EMA", () => {
    expect(emaCrossoverSettingsError("20", "50")).toBeNull();
  });

  it("rejects two equal lengths", () => {
    expect(emaCrossoverSettingsError("50", "50")).toBe(
      "The smaller EMA must be lower than the bigger EMA.",
    );
  });

  it("rejects a fast EMA above the slow EMA", () => {
    expect(emaCrossoverSettingsError("200", "50")).toBe(
      "The smaller EMA must be lower than the bigger EMA.",
    );
  });

  it("rejects a non-integer length", () => {
    expect(emaCrossoverSettingsError("20.5", "50")).toBe(
      "The smaller EMA must be a whole number from 2 to 999.",
    );
    expect(emaCrossoverSettingsError("20", "50.5")).toBe(
      "The bigger EMA must be a whole number from 3 to 1000.",
    );
  });

  it("rejects lengths outside the backend bounds", () => {
    expect(emaCrossoverSettingsError("1", "50")).toBe(
      "The smaller EMA must be a whole number from 2 to 999.",
    );
    expect(emaCrossoverSettingsError("1000", "1001")).toBe(
      "The smaller EMA must be a whole number from 2 to 999.",
    );
    expect(emaCrossoverSettingsError("20", "1001")).toBe(
      "The bigger EMA must be a whole number from 3 to 1000.",
    );
  });

  it("rejects an empty box rather than reading it as zero", () => {
    expect(emaCrossoverSettingsError("", "50")).toBe(
      "The smaller EMA must be a whole number from 2 to 999.",
    );
    expect(emaCrossoverSettingsError("20", "")).toBe(
      "The bigger EMA must be a whole number from 3 to 1000.",
    );
  });
});

describe("EmaCrossoverSettings", () => {
  it("announces an invalid pair and marks both inputs invalid", () => {
    renderSettings({ fastValue: "200", slowValue: "50" });

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The smaller EMA must be lower than the bigger EMA.",
    );
    expect(screen.getByLabelText(/smaller EMA/i)).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByLabelText(/bigger EMA/i)).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("stays quiet while the pair is valid", () => {
    renderSettings();

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByLabelText(/smaller EMA/i)).toHaveAttribute(
      "aria-invalid",
      "false",
    );
  });

  it("reports a direction change", () => {
    const props = renderSettings();

    fireEvent.keyDown(screen.getByLabelText(/cross direction/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(
      screen.getByRole("option", { name: /smaller crosses below/i }),
      { key: "Enter" },
    );

    expect(props.onDirectionChange).toHaveBeenCalledWith("below");
  });

  it("reports a timeframe change", () => {
    const props = renderSettings();

    fireEvent.keyDown(screen.getByLabelText(/candles/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(screen.getByRole("option", { name: /weekly/i }), {
      key: "Enter",
    });

    expect(props.onTimeframeChange).toHaveBeenCalledWith("week");
  });

  it("describes the candle the scan will match, in the current timeframe", () => {
    renderSettings({ timeframe: "week" });

    expect(
      screen.getByText(/Matches the completed weekly candle/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/completed daily candle/)).toBeNull();
  });
});
