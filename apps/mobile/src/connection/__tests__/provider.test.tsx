import React from "react";
import { renderHook, act, waitFor } from "@testing-library/react-native";
import { ConnectionProvider, useConnection } from "../provider";
import { connectionStore, type Pairing } from "../store";
import * as pairingApi from "../../api/pairing";
import { RemoteError } from "../../api/errors";

jest.mock("../store");
jest.mock("../../api/pairing");

describe("ConnectionProvider", () => {
  const mockPairing: Pairing = {
    scheme: "http",
    host: "127.0.0.1",
    port: 8765,
    token: "valid-device-token",
    deviceId: "d_123",
    deviceName: "Phone",
    serverName: "workstation",
    serverVersion: "0.1.0",
    homeLabel: "trading",
    pairedAt: "2026-11-22T04:30:00Z",
  };

  const mockServerInfo = {
    name: "workstation",
    version: "0.1.0",
    home_label: "trading",
  };

  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("starts in unpaired state when no pairing is stored", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(null);

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => {
      expect(result.current.state).toBe("unpaired");
      expect(result.current.pairing).toBeNull();
      expect(result.current.transport).toBeNull();
    });
  });

  it("transitions to connected when valid pairing exists and me succeeds", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(mockPairing);
    (pairingApi.me as jest.Mock).mockResolvedValue({
      device_id: "d_123",
      name: "Phone",
      platform: "ios",
      scope: "mobile",
      created: "2026-11-22T04:30:00Z",
      last_seen: "2026-11-22T04:45:00Z",
      server: mockServerInfo,
    });

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => {
      expect(result.current.state).toBe("connected");
      expect(result.current.server).toEqual(mockServerInfo);
      expect(result.current.pairing).toBeDefined();
      // Verify raw token is omitted from exposed state
      expect((result.current.pairing as any).token).toBeUndefined();
      expect(result.current.transport).not.toBeNull();
    });
  });

  it("clears storage and sets unpaired when initial me returns 401 UNAUTHORIZED", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(mockPairing);
    const unauthErr = new RemoteError("UNAUTHORIZED", "Unauthorized", 401);
    (pairingApi.me as jest.Mock).mockRejectedValue(unauthErr);

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => {
      expect(connectionStore.clear).toHaveBeenCalled();
      expect(result.current.state).toBe("unpaired");
    });
  });

  it("pairs successfully and transitions to connected", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(null);
    (pairingApi.pair as jest.Mock).mockResolvedValue({
      device_id: "d_new",
      token: "new-token",
      scope: "mobile",
      server: mockServerInfo,
    });
    (pairingApi.me as jest.Mock).mockResolvedValue({
      device_id: "d_new",
      name: "Phone",
      platform: "ios",
      scope: "mobile",
      created: "2026-11-22T04:30:00Z",
      last_seen: "2026-11-22T04:45:00Z",
      server: mockServerInfo,
    });

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => expect(result.current.state).toBe("unpaired"));

    await act(async () => {
      await result.current.pair(
        { scheme: "http", host: "127.0.0.1", port: 8765 },
        "ABCD-EFGH",
        "My Device",
        "ios"
      );
    });

    expect(connectionStore.save).toHaveBeenCalled();
    expect(result.current.state).toBe("connected");
  });

  it("unpairs successfully and resets state to unpaired", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(mockPairing);
    (pairingApi.me as jest.Mock).mockResolvedValue({
      device_id: "d_123",
      name: "Phone",
      platform: "ios",
      scope: "mobile",
      created: "2026-11-22T04:30:00Z",
      last_seen: "2026-11-22T04:45:00Z",
      server: mockServerInfo,
    });

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => expect(result.current.state).toBe("connected"));

    await act(async () => {
      await result.current.unpair();
    });

    expect(pairingApi.unpair).toHaveBeenCalledWith(mockPairing, expect.anything());
    expect(connectionStore.clear).toHaveBeenCalled();
    expect(result.current.state).toBe("unpaired");
    expect(result.current.pairing).toBeNull();
  });
});
