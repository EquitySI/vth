import React from "react";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as pairingApi from "../../../api/pairing";
import { ConnectorsScreen } from "../ConnectorsScreen";
import {
  ACCOUNT,
  PAIRING,
  SNAPSHOT,
  forbiddenResponse,
  okResponse,
} from "./fixtures";

jest.mock("../../../connection/store");
jest.mock("../../../api/pairing");

let mockIsFocused = true;
jest.mock("expo-router", () => ({
  useRouter: () => ({ push: jest.fn(), back: jest.fn() }),
  useIsFocused: () => mockIsFocused,
}));

describe("ConnectorsScreen (Spec 33 D11, Spec 30 section 6.8)", () => {
  let mockFetch: jest.Mock;
  let requestsSent: string[][];

  beforeEach(() => {
    jest.clearAllMocks();
    mockIsFocused = true;
    requestsSent = [];

    (connectionStore.load as jest.Mock).mockResolvedValue(PAIRING);
    (pairingApi.me as jest.Mock).mockResolvedValue({
      device_id: "d_test",
      name: "Phone",
      platform: "android",
      scope: "mobile",
      created: "2026-11-22T00:00:00Z",
      last_seen: "2026-11-22T00:00:00Z",
      server: { name: "workstation", version: "0.1.0", home_label: "trading" },
    });

    mockFetch = jest.fn().mockImplementation((_url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : {};
      const args: string[] = body.argv || [];
      requestsSent.push(args);

      if (args[0] === "connectors" && args[1] === "accounts") {
        return Promise.resolve(okResponse({ accounts: [ACCOUNT] }));
      }
      if (args[0] === "connectors" && args[1] === "account") {
        return Promise.resolve(okResponse(SNAPSHOT));
      }
      return Promise.resolve(okResponse({}));
    });
  });

  const renderScreen = async (onOpenAccount = jest.fn()) =>
    render(
      <ThemeProvider>
        <ConnectionProvider fetchFn={mockFetch as unknown as typeof fetch}>
          <ConnectorsScreen onOpenAccount={onOpenAccount} />
        </ConnectionProvider>
      </ThemeProvider>
    );

  it("shows a spinner while the first accounts call is running", async () => {
    let release: (() => void) | undefined;
    mockFetch.mockImplementation(
      () =>
        new Promise((resolve) => {
          release = () => resolve(okResponse({ accounts: [] }));
        })
    );

    const { getByTestId, queryByTestId } = await renderScreen();

    expect(getByTestId("connectors-loading")).toBeTruthy();
    expect(queryByTestId("connectors-screen")).toBeNull();

    await act(async () => {
      release?.();
      await Promise.resolve();
    });
  });

  it("renders one card per account with environment, status, equity and cash", async () => {
    const onOpenAccount = jest.fn();
    const { getByTestId, getAllByText, getByText } = await renderScreen(onOpenAccount);

    await waitFor(() => {
      expect(getByTestId("connector-card-fake:main")).toBeTruthy();
    });

    expect(getAllByText("fake").length).toBeGreaterThanOrEqual(1);
    expect(getByText("main")).toBeTruthy();
    expect(getByText("SANDBOX")).toBeTruthy();
    expect(getByText("Authenticated")).toBeTruthy();
    expect(getByTestId("account-equity-fake:main")).toBeTruthy();
    expect(getByText("8,578.57")).toBeTruthy();
    expect(getByText("16.96")).toBeTruthy();
    expect(getByText("Equity (USD)")).toBeTruthy();

    expect(requestsSent).toContainEqual(["connectors", "accounts", "--json"]);
    expect(requestsSent).toContainEqual([
      "connectors",
      "account",
      "--json",
      "--",
      "fake:main",
    ]);

    await fireEvent.press(getByTestId("connector-card-fake:main"));
    expect(onOpenAccount).toHaveBeenCalledWith(
      expect.objectContaining({ key: "fake:main", connector: "fake" })
    );
  });

  it("shows the empty state when the paired server has no accounts", async () => {
    mockFetch.mockImplementation((_url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : {};
      requestsSent.push(body.argv || []);
      return Promise.resolve(okResponse({ accounts: [] }));
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("connectors-empty")).toBeTruthy();
    });
    expect(getByText("No connector accounts on the PC")).toBeTruthy();
  });

  it("shows the unpaired state when a phone has no pairing", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(null);

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("connectors-unpaired")).toBeTruthy();
    });
    expect(getByText("This phone is not paired")).toBeTruthy();
    expect(requestsSent).toHaveLength(0);
  });

  it("marks a snapshot older than the stale window", async () => {
    mockFetch.mockImplementation((_url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : {};
      requestsSent.push(body.argv || []);
      if (body.argv?.[1] === "accounts") {
        return Promise.resolve(okResponse({ accounts: [ACCOUNT] }));
      }
      return Promise.resolve(
        okResponse({ ...SNAPSHOT, at: "2020-01-01T00:00:00Z" })
      );
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("account-stale-fake:main")).toBeTruthy();
    });
    expect(getByText("the PC has not refreshed it recently")).toBeTruthy();
  });

  it("shows the exact code and fix line when the scope refuses accounts", async () => {
    mockFetch.mockImplementation(() =>
      Promise.resolve(forbiddenResponse("connectors accounts"))
    );

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("connectors-error")).toBeTruthy();
    });
    expect(getByText("FORBIDDEN_COMMAND")).toBeTruthy();
    expect(
      getByText(/Fix: add "connectors accounts" to the PC remote allow-list/)
    ).toBeTruthy();
  });

  it("refetches accounts on pull to refresh", async () => {
    const { getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("connector-card-fake:main")).toBeTruthy();
    });

    const refreshControl = (
      getByTestId("connectors-list").props as {
        refreshControl?: { props: { onRefresh?: () => void } };
      }
    ).refreshControl;
    expect(refreshControl?.props.onRefresh).toBeDefined();
    await act(async () => {
      refreshControl?.props.onRefresh?.();
    });

    await waitFor(() => {
      const calls = requestsSent.filter(
        (args) => args[0] === "connectors" && args[1] === "accounts"
      );
      expect(calls.length).toBeGreaterThanOrEqual(2);
    });
  });
});
