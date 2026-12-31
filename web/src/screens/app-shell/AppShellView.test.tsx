import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Screen } from "../../design/primitives";
import { I18nProvider } from "../../lib/i18n";
import { AppShellView, connectionOf, RECONNECT_MS, type Connection } from "./AppShellView";

// The banner and the host line of the app shell below 1 024 px (SH-15). The places, the order and the addresses are in
// tests/app-shell.test.tsx, on the shell with its routes.

function setWidth(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  window.dispatchEvent(new Event("resize"));
}

afterEach(() => setWidth(1024));

describe("SH-15: the connection banner and the host line", () => {
  function view(connection: Connection, onRetry = vi.fn()) {
    render(
      <I18nProvider>
        <AppShellView address="/chat" onOpen={vi.fn()} connection={connection} serverName="desk" host="10.0.0.2:8765" onRetry={onRetry}>
          <Screen title="Chat" large host>
            <p>body</p>
          </Screen>
        </AppShellView>
      </I18nProvider>,
    );
    return onRetry;
  }

  it("connected shows no banner and the PC's name with Connected under the title", () => {
    setWidth(390);
    view("connected");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByText("desk")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("reconnecting, unreachable with Retry, and no network each have their banner", () => {
    setWidth(390);
    view("reconnecting");
    expect(screen.getByText("Reconnecting to desk...")).toBeInTheDocument();
  });

  it("unreachable names the host and retries", () => {
    setWidth(390);
    const retry = view("unreachable");
    expect(screen.getByText("Cannot reach desk at 10.0.0.2:8765")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("offline says the phone has no network", () => {
    setWidth(390);
    view("offline");
    expect(screen.getByText("No network on this phone")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("tells the state from the network, the first read and how long the server has been silent", () => {
    const now = 1_000_000;
    expect(connectionOf({ online: false, checking: false, downSince: null, now })).toBe("offline");
    expect(connectionOf({ online: true, checking: true, downSince: null, now })).toBe("checking");
    expect(connectionOf({ online: true, checking: false, downSince: null, now })).toBe("connected");
    expect(connectionOf({ online: true, checking: false, downSince: now - 1, now })).toBe("reconnecting");
    expect(connectionOf({ online: true, checking: false, downSince: now - RECONNECT_MS, now })).toBe("unreachable");
  });
});
