import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ScanProgress } from "@/components/scan-progress";
import type { ScanCreateResult, ScanOut } from "@/lib/api/types";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { makeScan } from "@/test/fixtures";

const createScan = vi.fn<(...args: unknown[]) => Promise<ScanCreateResult>>();
const getScan = vi.fn<(...args: unknown[]) => Promise<ScanOut>>();

vi.mock("@/lib/api/endpoints", () => ({
  createScan: (...args: unknown[]) => createScan(...args),
  getScan: (...args: unknown[]) => getScan(...args),
}));

/** Minimal harness wiring the polling hook to its progress UI. */
function Harness() {
  const runner = useScanRunner({ pollIntervalMs: 5, maxAttempts: 10 });
  return (
    <div>
      <button
        type="button"
        onClick={() => void runner.start({ watchlistId: 1 })}
      >
        Run scan
      </button>
      <ScanProgress state={runner.state} onCancel={runner.cancel} />
    </div>
  );
}

beforeEach(() => {
  createScan.mockReset();
  getScan.mockReset();
});

describe("scan progress: 202 → polling → completed", () => {
  it("polls until the scan reaches a terminal status", async () => {
    const user = userEvent.setup();

    createScan.mockResolvedValue({
      accepted: true,
      pending: {
        id: "6f1c8a5e-2b7d-4f3a-9c11-0d5e8a7b3c22",
        status: "PENDING",
        pollUrl: "/api/v1/scans/6f1c8a5e-2b7d-4f3a-9c11-0d5e8a7b3c22",
      },
    });

    getScan
      .mockResolvedValueOnce(makeScan({ status: "RUNNING" }))
      .mockResolvedValueOnce(makeScan({ status: "RUNNING" }))
      .mockResolvedValue(makeScan({ status: "COMPLETED" }));

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    // Progress is visible while polling, with a real progressbar not a spinner.
    await waitFor(() =>
      expect(screen.getByText(/scan in progress/i)).toBeInTheDocument(),
    );
    expect(screen.getByRole("progressbar")).toHaveAttribute(
      "aria-valuemax",
      "10",
    );

    await waitFor(() =>
      expect(screen.getByText(/scan complete/i)).toBeInTheDocument(),
    );

    expect(getScan).toHaveBeenCalledTimes(3);
    expect(getScan).toHaveBeenCalledWith(
      "6f1c8a5e-2b7d-4f3a-9c11-0d5e8a7b3c22",
      expect.anything(),
    );
    expect(screen.getByText(/3 symbols evaluated/i)).toBeInTheDocument();
  });

  it("skips polling entirely when the backend answers 200", async () => {
    const user = userEvent.setup();
    createScan.mockResolvedValue({
      accepted: false,
      scan: makeScan({ status: "COMPLETED" }),
    });

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    await waitFor(() =>
      expect(screen.getByText(/scan complete/i)).toBeInTheDocument(),
    );
    expect(getScan).not.toHaveBeenCalled();
  });

  it("does not claim success when the scan finishes PARTIAL", async () => {
    const user = userEvent.setup();
    createScan.mockResolvedValue({
      accepted: false,
      scan: makeScan({
        status: "PARTIAL",
        summary: { requested: 10, scanned: 6, matched: 1, invalid: 4 },
      }),
    });

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    await waitFor(() =>
      expect(screen.getByText(/finished with gaps/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/scan complete/i)).toBeNull();
    expect(screen.getByText(/results are incomplete/i)).toBeInTheDocument();
  });

  it("reports a FAILED scan as a failure", async () => {
    const user = userEvent.setup();
    createScan.mockResolvedValue({
      accepted: false,
      scan: makeScan({
        status: "FAILED",
        errorSummary: "Upstox rate-limited the request.",
      }),
    });

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    await waitFor(() =>
      expect(screen.getByText(/scan failed/i)).toBeInTheDocument(),
    );
    expect(
      screen.getByText("Upstox rate-limited the request."),
    ).toBeInTheDocument();
  });

  it("stops after the bounded number of attempts rather than polling forever", async () => {
    const user = userEvent.setup();
    createScan.mockResolvedValue({
      accepted: true,
      pending: { id: "never-finishes", status: "RUNNING", pollUrl: "/x" },
    });
    getScan.mockResolvedValue(makeScan({ status: "RUNNING" }));

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    await waitFor(
      () => expect(screen.getByText(/did not complete/i)).toBeInTheDocument(),
      { timeout: 4000 },
    );
    expect(getScan).toHaveBeenCalledTimes(10);
    expect(screen.getByText(/may still be running/i)).toBeInTheDocument();
  });

  it("surfaces a readable message when starting the scan fails", async () => {
    const user = userEvent.setup();
    createScan.mockRejectedValue(new Error("A scan is already running."));

    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /run scan/i }));

    await waitFor(() =>
      expect(
        screen.getByText("A scan is already running."),
      ).toBeInTheDocument(),
    );
  });

  it("renders nothing at rest", () => {
    render(<Harness />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
