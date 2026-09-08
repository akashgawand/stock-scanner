import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConnectionCard, connectionState } from "@/components/connection-card";
import { makeAuthStatus } from "@/test/fixtures";

const disconnectUpstox = vi.fn();

vi.mock("@/lib/api/endpoints", () => ({
  disconnectUpstox: (...args: unknown[]) => disconnectUpstox(...args),
  upstoxStartUrl: () => "http://localhost:8000/api/v1/auth/upstox/start",
}));

beforeEach(() => {
  disconnectUpstox.mockReset();
  disconnectUpstox.mockResolvedValue(undefined);
});

describe("connectionState", () => {
  it("maps the auth payload onto a single presented state", () => {
    expect(connectionState(makeAuthStatus())).toBe("connected");
    expect(connectionState(makeAuthStatus({ configured: false }))).toBe(
      "not-configured",
    );
    expect(
      connectionState(
        makeAuthStatus({ connected: false, needsReconnect: false }),
      ),
    ).toBe("not-connected");
    expect(connectionState(makeAuthStatus({ needsReconnect: true }))).toBe(
      "needs-reconnect",
    );
  });
});

describe("ConnectionCard", () => {
  it("shows the connected state with the expiry in IST and only Disconnect/Refresh actions", () => {
    render(
      <ConnectionCard
        status={makeAuthStatus({ expiresAt: "2026-08-14T05:30:00Z" })}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("14 Aug 2026, 11:00 IST")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /disconnect/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /connect upstox/i })).toBeNull();
  });

  it("calls for a first connection when not connected", () => {
    render(
      <ConnectionCard
        status={makeAuthStatus({
          connected: false,
          needsReconnect: false,
          expiresAt: null,
          expiresInSeconds: null,
          connectedAt: null,
          upstoxUserId: null,
        })}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /^connect upstox$/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^disconnect$/i }),
    ).not.toBeInTheDocument();
  });

  it("calls for a reconnect when the token has expired", () => {
    render(
      <ConnectionCard
        status={makeAuthStatus({ needsReconnect: true, expiresInSeconds: 0 })}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByText(/expired — reconnect needed/i)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /reconnect upstox/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /^connect upstox$/i }),
    ).not.toBeInTheDocument();
  });

  it("explains the not-configured state and offers no connect link", () => {
    render(
      <ConnectionCard
        status={makeAuthStatus({ configured: false, connected: false })}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText(/UPSTOX_CLIENT_ID/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /connect/i })).toBeNull();
  });

  it("disconnects and refreshes the status", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn();

    render(<ConnectionCard status={makeAuthStatus()} onRefresh={onRefresh} />);
    await user.click(screen.getByRole("button", { name: /^disconnect$/i }));

    await waitFor(() => expect(disconnectUpstox).toHaveBeenCalledOnce());
    expect(onRefresh).toHaveBeenCalled();
  });

  it("surfaces a failed disconnect as a readable message, not a stack", async () => {
    const user = userEvent.setup();
    disconnectUpstox.mockRejectedValue(new Error("Upstox is unavailable."));

    render(<ConnectionCard status={makeAuthStatus()} onRefresh={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /^disconnect$/i }));

    expect(
      await screen.findByText("Upstox is unavailable."),
    ).toBeInTheDocument();
  });

  it("renders a loading skeleton with an accessible status", () => {
    render(<ConnectionCard status={null} loading onRefresh={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    expect(
      screen.getByText("Loading Upstox connection status"),
    ).toBeInTheDocument();
  });

  it("renders a retryable error instead of throwing", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn();

    render(
      <ConnectionCard
        status={null}
        error="Could not reach the scanner service."
        onRefresh={onRefresh}
      />,
    );

    expect(
      screen.getByText("Could not reach the scanner service."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(onRefresh).toHaveBeenCalled();
  });

  it("keeps the primary actions reachable by keyboard with a visible focus ring", async () => {
    const user = userEvent.setup();
    render(<ConnectionCard status={makeAuthStatus()} onRefresh={vi.fn()} />);

    await user.tab();
    const disconnect = screen.getByRole("button", { name: /^disconnect$/i });
    expect(disconnect).toHaveFocus();
    expect(disconnect.className).toMatch(/focus-visible:ring-2/);

    await user.tab();
    const refresh = screen.getByRole("button", { name: /refresh status/i });
    expect(refresh).toHaveFocus();
    expect(refresh.className).toMatch(/focus-visible:ring-2/);
  });
});
