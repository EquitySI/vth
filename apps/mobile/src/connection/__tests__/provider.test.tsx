import React from "react";
import { renderHook, act, waitFor, cleanup } from "@testing-library/react-native";
import { AppState, type AppStateStatus } from "react-native";
import NetInfo, { type NetInfoState, NetInfoStateType } from "@react-native-community/netinfo";
import { ConnectionProvider, useConnection } from "../provider";
import { connectionStore, type Pairing } from "../store";
import * as pairingApi from "../../api/pairing";
import { CERTIFICATE_MESSAGE, RemoteError } from "../../api/errors";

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

  let appStateListener: ((state: AppStateStatus) => void) | null = null;
  let netInfoListener: ((state: NetInfoState) => void) | null = null;

  beforeEach(() => {
    jest.clearAllMocks();

    jest.spyOn(AppState, "addEventListener").mockImplementation((_event, listener) => {
      appStateListener = listener;
      return {
        remove: jest.fn(),
      } as any;
    });

    jest.spyOn(NetInfo, "addEventListener").mockImplementation((listener) => {
      netInfoListener = listener;
      return jest.fn();
    });
  });

  afterEach(() => {
    cleanup();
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
      expect((result.current.pairing as any).token).toBeUndefined();
      expect(result.current.transport).not.toBeNull();
    });
  });

  it("clears storage and sets unpaired with notice when initial me returns 401 UNAUTHORIZED", async () => {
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
      expect(result.current.unauthorizedNotice).toBe(
        "This phone was unpaired on the PC. Pair it again."
      );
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

  it("unpair clears storage and resets to unpaired even when server is unreachable", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(mockPairing);
    (pairingApi.me as jest.Mock).mockRejectedValue(
      new RemoteError("NETWORK", "Connection refused")
    );
    (pairingApi.unpair as jest.Mock).mockRejectedValue(
      new RemoteError("TIMEOUT", "Unpair timed out")
    );

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ConnectionProvider>{children}</ConnectionProvider>
    );

    const { result } = await renderHook(() => useConnection(), { wrapper });

    await waitFor(() => expect(result.current.state).toBe("reconnecting"));

    await act(async () => {
      await result.current.unpair();
    });

    expect(connectionStore.clear).toHaveBeenCalled();
    expect(result.current.state).toBe("unpaired");
    expect(result.current.pairing).toBeNull();
  });

  it("triggers me check when app returns to foreground (active)", async () => {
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
    expect(pairingApi.me).toHaveBeenCalledTimes(1);

    // App goes to background
    await act(async () => {
      appStateListener?.("background");
    });

    // App returns to active
    await act(async () => {
      appStateListener?.("active");
    });

    await waitFor(() => {
      expect(pairingApi.me).toHaveBeenCalledTimes(2);
      expect(result.current.state).toBe("connected");
    });
  });

  it("handles offline and online transitions via NetInfo", async () => {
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

    // Phone goes offline
    await act(async () => {
      netInfoListener?.({
        isConnected: false,
        isInternetReachable: false,
        type: NetInfoStateType.none,
        details: null,
      });
    });

    expect(result.current.state).toBe("offline");

    // Phone comes back online
    await act(async () => {
      netInfoListener?.({
        isConnected: true,
        isInternetReachable: true,
        type: NetInfoStateType.wifi,
        details: { isConnectionExpensive: false } as any,
      });
    });

    await waitFor(() => {
      expect(result.current.state).toBe("connected");
    });
  });

  it("performs periodic health check every 30s while connected and active", async () => {
    jest.useFakeTimers();
    try {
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
      expect(pairingApi.me).toHaveBeenCalledTimes(1);

      // Fast-forward 30 seconds for health ping
      await act(async () => {
        jest.advanceTimersByTime(30000); await Promise.resolve();
      });

      await waitFor(() => {
        expect(pairingApi.me).toHaveBeenCalledTimes(2);
      });
    } finally {
      jest.useRealTimers();
    }
  });

  it("schedules backoff retry on failure, transitions to unreachable after 5 failures, and retry() recovers", async () => {
    jest.useFakeTimers();
    try {
      (connectionStore.load as jest.Mock).mockResolvedValue(mockPairing);
      (pairingApi.me as jest.Mock).mockRejectedValue(
        new RemoteError("NETWORK", "Connection refused")
      );

      const wrapper = ({ children }: { children: React.ReactNode }) => (
        <ConnectionProvider jitterFn={() => 1.0}>{children}</ConnectionProvider>
      );

      const { result } = await renderHook(() => useConnection(), { wrapper });

      // Initial check fails -> failure 1 (delay 1s)
      await waitFor(() => {
        expect(result.current.state).toBe("reconnecting");
      });

      // Advance 1s -> failure 2 (delay 2s)
      await act(async () => {
        jest.advanceTimersByTime(1000); await Promise.resolve();
      });
      await waitFor(() => expect(result.current.state).toBe("reconnecting"));

      // Advance 2s -> failure 3 (delay 4s)
      await act(async () => {
        jest.advanceTimersByTime(2000); await Promise.resolve();
      });
      await waitFor(() => expect(result.current.state).toBe("reconnecting"));

      // Advance 4s -> failure 4 (delay 8s)
      await act(async () => {
        jest.advanceTimersByTime(4000); await Promise.resolve();
      });
      await waitFor(() => expect(result.current.state).toBe("reconnecting"));

      // Advance 8s -> failure 5 -> unreachable!
      await act(async () => {
        jest.advanceTimersByTime(8000); await Promise.resolve();
      });
      await waitFor(() => {
        expect(result.current.state).toBe("unreachable");
      });

      // Verify recentErrors recorded
      expect(result.current.recentErrors.length).toBeGreaterThan(0);
      expect(result.current.recentErrors[0].command).toBe("me");

      // Now server comes back up and user hits retry
      (pairingApi.me as jest.Mock).mockResolvedValue({
        device_id: "d_123",
        name: "Phone",
        platform: "ios",
        scope: "mobile",
        created: "2026-11-22T04:30:00Z",
        last_seen: "2026-11-22T04:45:00Z",
        server: mockServerInfo,
      });

      await act(async () => {
        await result.current.retry();
      });

      await waitFor(() => {
        expect(result.current.state).toBe("connected");
      });
    } finally {
      jest.useRealTimers();
    }
  });
  it("goes to unreachable at once on a CERTIFICATE failure, shows its text, does not retry on its own and Retry tries once", async () => {
    jest.useFakeTimers();
    try {
      const pinned: Pairing = { ...mockPairing, scheme: "https", fp: "ab".repeat(32) };
      (connectionStore.load as jest.Mock).mockResolvedValue(pinned);
      (pairingApi.me as jest.Mock).mockRejectedValue(new RemoteError("CERTIFICATE", CERTIFICATE_MESSAGE));

      const wrapper = ({ children }: { children: React.ReactNode }) => (
        <ConnectionProvider jitterFn={() => 1.0}>{children}</ConnectionProvider>
      );
      const { result } = await renderHook(() => useConnection(), { wrapper });

      await waitFor(() => expect(result.current.state).toBe("unreachable"));
      expect(result.current.error).toBe(CERTIFICATE_MESSAGE);
      expect(result.current.recentErrors[0]).toMatchObject({ kind: "CERTIFICATE", command: "me" });
      expect(pairingApi.me).toHaveBeenCalledTimes(1);

      // Minutes pass: no timer asks the PC again.
      await act(async () => {
        jest.advanceTimersByTime(5 * 60 * 1000);
        await Promise.resolve();
      });
      expect(result.current.state).toBe("unreachable");
      expect(pairingApi.me).toHaveBeenCalledTimes(1);

      // Retry tries once; the PC still presents another certificate.
      await act(async () => {
        await result.current.retry();
      });
      await waitFor(() => expect(result.current.state).toBe("unreachable"));
      expect(pairingApi.me).toHaveBeenCalledTimes(2);
      await act(async () => {
        jest.advanceTimersByTime(5 * 60 * 1000);
        await Promise.resolve();
      });
      expect(pairingApi.me).toHaveBeenCalledTimes(2);

      // The certificate is right again: Retry connects.
      (pairingApi.me as jest.Mock).mockResolvedValue({
        device_id: "d_123",
        name: "Phone",
        platform: "ios",
        scope: "mobile",
        created: "2026-11-22T04:30:00Z",
        last_seen: "2026-11-22T04:45:00Z",
        server: mockServerInfo,
      });
      await act(async () => {
        await result.current.retry();
      });
      await waitFor(() => expect(result.current.state).toBe("connected"));
      expect(result.current.error).toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });

  it("refuses an https pairing's commands in a build without the pinning module, never using the platform trust", async () => {
    const pinned: Pairing = { ...mockPairing, scheme: "https", fp: "ab".repeat(32) };
    (connectionStore.load as jest.Mock).mockResolvedValue(pinned);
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

    // No module in jest: the https transport refuses before any request.
    await act(async () => {
      await expect(result.current.transport!.run(["version"])).rejects.toMatchObject({ kind: "NETWORK" });
    });
  });
});
