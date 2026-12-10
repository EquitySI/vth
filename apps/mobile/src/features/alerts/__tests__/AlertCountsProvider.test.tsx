import React from "react";
import { AppState, type AppStateStatus } from "react-native";
import { act, renderHook } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import * as providerModule from "../../../connection/provider";
import { AlertCountsProvider, useAlertCounts } from "../AlertCountsProvider";
import * as api from "../api";
import { countsOf, listOf, readyAlerts } from "./fixtures";

jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));

jest.mock("../api", () => ({
  ...jest.requireActual("../api"),
  listAlerts: jest.fn(),
}));

const listAlerts = api.listAlerts as jest.Mock;
const transport = { run: jest.fn(), stream: jest.fn() };

function connection(state: string, withTransport = true) {
  (providerModule.useConnection as jest.Mock).mockReturnValue({
    state,
    transport: withTransport ? transport : null,
  });
}

const COUNTS_ONLY = listOf(readyAlerts(), { limit: 0 });
let appStateHandler: ((status: AppStateStatus) => void) | null = null;
let removeListener: jest.Mock;

async function setAppState(status: AppStateStatus) {
  await act(async () => {
    appStateHandler?.(status);
  });
}

const wrapper = ({ children }: { children: React.ReactNode }) => <AlertCountsProvider>{children}</AlertCountsProvider>;

async function advance(ms: number) {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
}

describe("AlertCountsProvider: the one poll of the counts (Spec 30 sections 6.8 and 14.9)", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    jest.clearAllMocks();
    listAlerts.mockResolvedValue(COUNTS_ONLY);
    removeListener = jest.fn();
    appStateHandler = null;
    jest.spyOn(AppState, "addEventListener").mockImplementation(((_: string, handler: (s: AppStateStatus) => void) => {
      appStateHandler = handler;
      return { remove: removeListener };
    }) as never);
    connection("connected");
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it("asks for the counts with --limit 0 when the connection is up, and holds them", async () => {
    let answer!: (value: unknown) => void;
    listAlerts.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    expect(result.current.state).toBe("loading");
    expect(result.current.counts).toBeNull();
    await act(async () => {
      answer(COUNTS_ONLY);
    });
    expect(listAlerts).toHaveBeenCalledTimes(1);
    expect(listAlerts).toHaveBeenCalledWith(transport, { unread: false, limit: 0 });
    expect(result.current.state).toBe("ready");
    expect(result.current.counts).toEqual(countsOf(readyAlerts()));
  });

  it("holds only the three counts, never the items", async () => {
    listAlerts.mockResolvedValue(listOf(readyAlerts()));
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    expect(Object.keys(result.current.counts ?? {}).sort()).toEqual(["newest", "unread", "worst"]);
  });

  it("asks once more after 30 s, and not before", async () => {
    await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    await advance(29_999);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(listAlerts).toHaveBeenCalledTimes(2);
    await advance(30_000);
    expect(listAlerts).toHaveBeenCalledTimes(3);
  });

  it("sends nothing while the app is in the background, and asks again at once when it returns", async () => {
    await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    expect(listAlerts).toHaveBeenCalledTimes(1);

    await setAppState("background");
    await advance(120_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);

    await setAppState("active");
    await advance(0);
    expect(listAlerts).toHaveBeenCalledTimes(2);
    await advance(30_000);
    expect(listAlerts).toHaveBeenCalledTimes(3);
  });

  it("treats an inactive app like a background one", async () => {
    await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    await setAppState("inactive");
    await advance(90_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);
  });

  it("does not run while the connection is not connected, and starts when it is", async () => {
    connection("reconnecting");
    const { result, rerender } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(90_000);
    expect(listAlerts).not.toHaveBeenCalled();
    expect(result.current.state).toBe("loading");

    connection("connected");
    await rerender({});
    await advance(0);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    expect(result.current.state).toBe("ready");
  });

  it("stops when the connection drops, and keeps the last counts", async () => {
    const { result, rerender } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    connection("unreachable");
    await rerender({});
    await advance(120_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    expect(result.current.counts).toEqual(countsOf(readyAlerts()));
  });

  it("does not run without a transport (not paired)", async () => {
    connection("unpaired", false);
    await renderHook(() => useAlertCounts(), { wrapper });
    await advance(60_000);
    expect(listAlerts).not.toHaveBeenCalled();
  });

  it("refresh() asks at once, after a read, and shows the new counts", async () => {
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    listAlerts.mockResolvedValue({ ...COUNTS_ONLY, unread: 0, worst: null });
    await act(async () => {
      await result.current.refresh();
    });
    expect(listAlerts).toHaveBeenCalledTimes(2);
    expect(result.current.counts).toEqual({ unread: 0, worst: null, newest: "al_1047" });
  });

  it("keeps the last counts and says error when a poll fails, and recovers on the next answer", async () => {
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    listAlerts.mockRejectedValueOnce(new RemoteError("SERVER", "boom", 500));
    await advance(30_000);
    expect(result.current.state).toBe("error");
    expect(result.current.counts).toEqual(countsOf(readyAlerts()));
    await advance(30_000);
    expect(result.current.state).toBe("ready");
  });

  it("FORBIDDEN_COMMAND sets forbidden, drops the counts and stops for good", async () => {
    listAlerts.mockRejectedValue(new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403, { command: "alerts list" }));
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    expect(result.current.state).toBe("forbidden");
    expect(result.current.counts).toBeNull();
    await advance(120_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    await act(async () => {
      await result.current.refresh();
    });
    expect(listAlerts).toHaveBeenCalledTimes(1);
    await setAppState("background");
    await setAppState("active");
    await advance(60_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);
    expect(result.current.state).toBe("forbidden");
  });

  it("stops asking and drops its listener when it unmounts", async () => {
    const { unmount } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    await unmount();
    expect(removeListener).toHaveBeenCalled();
    await advance(120_000);
    expect(listAlerts).toHaveBeenCalledTimes(1);
  });

  it("an answer that comes after a newer one does not replace it", async () => {
    let slow!: (value: unknown) => void;
    listAlerts.mockImplementationOnce(() => new Promise((resolve) => { slow = resolve; }));
    const { result } = await renderHook(() => useAlertCounts(), { wrapper });
    await advance(0);
    listAlerts.mockResolvedValueOnce({ ...COUNTS_ONLY, unread: 0, worst: null });
    await act(async () => {
      await result.current.refresh();
    });
    expect(result.current.counts?.unread).toBe(0);
    await act(async () => {
      slow(COUNTS_ONLY);
      await Promise.resolve();
    });
    expect(result.current.counts?.unread).toBe(0);
  });

  it("gives a safe default outside the provider: nothing known, nothing to refresh", async () => {
    const { result } = await renderHook(() => useAlertCounts());
    expect(result.current.counts).toBeNull();
    expect(result.current.state).toBe("loading");
    await expect(result.current.refresh()).resolves.toBeUndefined();
  });
});
