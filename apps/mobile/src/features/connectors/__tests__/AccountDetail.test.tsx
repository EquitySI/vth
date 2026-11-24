import React from "react";
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as pairingApi from "../../../api/pairing";
import { AccountDetail } from "../AccountDetail";
import {
  ACCOUNT,
  FILLS_BASELINE,
  ORDERS,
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

describe("AccountDetail (Spec 33 D11)", () => {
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

      if (args[0] === "connectors" && args[1] === "account") {
        return Promise.resolve(okResponse(SNAPSHOT));
      }
      if (args[0] === "connectors" && args[1] === "orders") {
        return Promise.resolve(okResponse(ORDERS));
      }
      if (args[0] === "connectors" && args[1] === "fills") {
        return Promise.resolve(okResponse(FILLS_BASELINE));
      }
      return Promise.resolve(okResponse({}));
    });
  });

  const renderDetail = async (onBack = jest.fn()) =>
    render(
      <ThemeProvider>
        <ConnectionProvider fetchFn={mockFetch as unknown as typeof fetch}>
          <AccountDetail account={ACCOUNT} onBack={onBack} />
        </ConnectionProvider>
      </ThemeProvider>
    );

  it("renders the snapshot, positions, open orders and recent fills in sections", async () => {
    const { getAllByText, getByTestId, getByText } = await renderDetail();

    await waitFor(() => {
      expect(getByTestId("account-detail")).toBeTruthy();
    });

    // The snapshot's single currency is shown once; the amounts are formatted by the helper.
    expect(getByTestId("account-snapshot-card")).toBeTruthy();
    expect(getAllByText("USD").length).toBeGreaterThanOrEqual(1);
    expect(getByText("8,578.57")).toBeTruthy();
    expect(getByText("16.96")).toBeTruthy();
    expect(getByText("17,157.14")).toBeTruthy();

    expect(getByTestId("account-positions-card")).toBeTruthy();
    expect(getByTestId("position-ETHUSDT")).toBeTruthy();
    expect(getByText("19.75983 @ 213.21")).toBeTruthy();

    expect(getByTestId("account-orders-card")).toBeTruthy();
    await waitFor(() => {
      expect(getByTestId("order-o1")).toBeTruthy();
    });
    expect(getByText("NEW")).toBeTruthy();

    expect(getByTestId("account-fills-card")).toBeTruthy();
    await waitFor(() => {
      expect(getByTestId("fill-f1")).toBeTruthy();
    });
    expect(getByText(/BUY 0\.5 ETHUSDT/)).toBeTruthy();

    expect(requestsSent).toContainEqual([
      "connectors",
      "account",
      "--json",
      "--",
      "fake:main",
    ]);
    expect(requestsSent).toContainEqual([
      "connectors",
      "orders",
      "--open",
      "--json",
      "--",
      "fake:main",
    ]);
  });

  it("shows the exact code and fix line when the scope refuses the account read", async () => {
    mockFetch.mockImplementation((_url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : {};
      requestsSent.push(body.argv || []);
      if (body.argv?.[1] === "account") {
        return Promise.resolve(forbiddenResponse("connectors account"));
      }
      return Promise.resolve(okResponse(ORDERS));
    });

    const { getByTestId, getByText, queryByTestId } = await renderDetail();

    await waitFor(() => {
      expect(getByTestId("account-detail-error")).toBeTruthy();
    });
    expect(queryByTestId("account-detail-loading")).toBeNull();
    expect(getByText("FORBIDDEN_COMMAND")).toBeTruthy();
    expect(
      getByText(/Fix: add "connectors account" to the PC remote allow-list/)
    ).toBeTruthy();
  });

  it("returns to the list from the back button", async () => {
    const onBack = jest.fn();
    const { getByTestId } = await renderDetail(onBack);

    await waitFor(() => {
      expect(getByTestId("account-back")).toBeTruthy();
    });
    await fireEvent.press(getByTestId("account-back"));

    expect(onBack).toHaveBeenCalledTimes(1);
  });
});
