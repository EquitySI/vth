import React from "react";
import { AppState, Dimensions } from "react-native";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react-native";
import { useRouter } from "expo-router";
import { CommandError, RemoteError } from "../../../api/errors";
import type { Alert } from "../../../api/types";
import * as providerModule from "../../../connection/provider";
import { I18nProvider } from "../../../i18n";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { formatTime } from "../../runs/format";
import * as countsModule from "../AlertCountsProvider";
import * as api from "../api";
import { AlertsScreen } from "../AlertsScreen";
import { countsOf, largeAlerts, listOf, newAlert, readyAlerts } from "./fixtures";

jest.mock("expo-router", () => ({ useRouter: jest.fn(), useIsFocused: jest.fn(() => true) }));
jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));
jest.mock("../AlertCountsProvider", () => ({
  ...jest.requireActual("../AlertCountsProvider"),
  useAlertCounts: jest.fn(),
}));
jest.mock("../api", () => ({
  ...jest.requireActual("../api"),
  listAlerts: jest.fn(),
  readAlerts: jest.fn(),
}));

const listAlerts = api.listAlerts as jest.Mock;
const readAlerts = api.readAlerts as jest.Mock;
const transport = { run: jest.fn(), stream: jest.fn() };
const push = jest.fn();
const refreshCounts = jest.fn().mockResolvedValue(undefined);
const retryConnection = jest.fn();

/** The PC: the rows it holds, answering `alerts list` and `alerts read` the way the CLI does. */
let rows: Alert[] = [];
function pcHolds(initial: Alert[]) {
  rows = initial.map((alert) => ({ ...alert }));
  listAlerts.mockImplementation(async (_transport: unknown, query: { unread: boolean; limit: number; before?: string }) =>
    structuredClone(listOf(rows, query))
  );
  readAlerts.mockImplementation(async (_transport: unknown, id: string, through: boolean) => {
    const seq = (value: string) => Number(value.replace("al_", ""));
    if (!rows.some((alert) => alert.id === id)) {
      throw new CommandError("ALERT_NOT_FOUND", `no alert ${id}: it was deleted or replaced by a newer alert`);
    }
    let marked = 0;
    rows = rows.map((alert) => {
      const hit = !alert.read && (through ? seq(alert.id) <= seq(id) : alert.id === id);
      if (hit) marked += 1;
      return hit ? { ...alert, read: true, read_at: "2026-12-06T10:10:00Z" } : alert;
    });
    return { marked, ...countsOf(rows) };
  });
}

function connection(state = "connected") {
  (providerModule.useConnection as jest.Mock).mockReturnValue({ state, transport, retry: retryConnection });
}

function counts(value: Partial<countsModule.AlertCountsValue> = {}) {
  (countsModule.useAlertCounts as jest.Mock).mockReturnValue({
    counts: countsOf(readyAlerts()),
    state: "ready",
    refresh: refreshCounts,
    ...value,
  });
}

function width(points: number) {
  jest.spyOn(Dimensions, "get").mockReturnValue({ width: points, height: 900, scale: 2, fontScale: 1 });
}

const element = (locale: "en" | "vi" = "en") => (
  <I18nProvider initialLocale={locale}>
    <ThemeProvider initialMode="light">
      <AlertsScreen />
    </ThemeProvider>
  </I18nProvider>
);

async function open(locale: "en" | "vi" = "en") {
  const view = await render(element(locale));
  await screen.findByTestId("alerts-screen");
  return view;
}

async function opened() {
  const view = await open();
  await screen.findByTestId("alert-row-al_1047");
  return view;
}

const press = async (testID: string) => {
  await fireEvent.press(screen.getByTestId(testID));
};

describe("AlertsScreen (Spec 30 sections 14.9 and 14.10)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.restoreAllMocks();
    refreshCounts.mockResolvedValue(undefined);
    (useRouter as jest.Mock).mockReturnValue({ push });
    connection();
    counts();
    width(390);
    pcHolds(readyAlerts());
  });
  afterEach(async () => {
    await cleanup();
  });

  describe("the list", () => {
    it("asks for the first page of 50 and lists the alerts newest first", async () => {
      await opened();
      expect(listAlerts).toHaveBeenCalledWith(transport, { unread: false, limit: 50 });
      const ids = screen.getAllByTestId(/^alert-row-al_/).map((row) => row.props.testID);
      expect(ids).toEqual(readyAlerts().map((alert) => `alert-row-${alert.id}`));
      expect(screen.getByText("5 unread, 8 alerts")).toBeTruthy();
    });

    it("shows the severity as a word with its own icon, never a colour alone", async () => {
      await opened();
      const HIDDEN = { includeHiddenElements: true };
      for (const [id, severity, word] of [
        ["al_1046", "critical", /Critical/],
        ["al_1045", "warning", /Warning/],
        ["al_1047", "info", /Info/],
      ] as const) {
        expect(screen.getByTestId(`alert-severity-${id}`)).toHaveTextContent(word);
        expect(within(screen.getByTestId(`alert-row-${id}`)).getByTestId(`severity-icon-${severity}`, HIDDEN)).toBeTruthy();
      }
    });

    it("shows the subject, up to four lines of the message, the local time, x2 above one event and a dot while unread", async () => {
      await opened();
      const row = within(screen.getByTestId("alert-row-al_1044"));
      expect(row.getByText("3 runs of rev_demo finished")).toBeTruthy();
      expect(row.getByText(readyAlerts()[3].message).props.numberOfLines).toBe(4);
      expect(row.getByText(formatTime(readyAlerts()[3].time))).toBeTruthy();
      expect(screen.getByTestId("alert-count-al_1044")).toHaveTextContent("x3");
      expect(screen.queryByTestId("alert-count-al_1047")).toBeNull();
      expect(screen.getByTestId("alert-unread-al_1047")).toBeTruthy();
      expect(screen.queryByTestId("alert-unread-al_1042")).toBeNull();
    });

    it("says a row is unread in its accessibility label", async () => {
      await opened();
      expect(screen.getByTestId("alert-row-al_1046").props.accessibilityLabel).toContain("Unread");
      expect(screen.getByTestId("alert-row-al_1042").props.accessibilityLabel).not.toContain("Unread");
    });

    it("is a stacked list on a phone: no detail pane", async () => {
      await opened();
      expect(screen.queryByTestId("alert-detail")).toBeNull();
    });
  });

  describe("the states of 14.10", () => {
    it("loading: the first answer has not come", async () => {
      listAlerts.mockImplementation(() => new Promise(() => undefined));
      await render(element());
      expect(await screen.findByText("Loading alerts...")).toBeTruthy();
      expect(screen.queryByTestId("alerts-list")).toBeNull();
    });

    it("empty: the words of the spec, and Unread says No unread alerts.", async () => {
      pcHolds([]);
      await open();
      expect(await screen.findByText("No alerts.")).toBeTruthy();
      expect(
        screen.getByText(
          "The PC lists here when a live account halts, paper trading stops or pauses, an account needs a sign-in, a run ends, or the examples are ready."
        )
      ).toBeTruthy();
      await press("alerts-filter-unread");
      expect(await screen.findByText("No unread alerts.")).toBeTruthy();
      expect(screen.queryByText("No alerts.")).toBeNull();
    });

    it("empty in Vietnamese", async () => {
      pcHolds([]);
      await open("vi");
      expect(await screen.findByText("Không có cảnh báo.")).toBeTruthy();
      await press("alerts-filter-unread");
      expect(await screen.findByText("Không có cảnh báo chưa đọc.")).toBeTruthy();
    });

    it("error: the CLI's message and problems verbatim, and Retry loads again", async () => {
      listAlerts.mockRejectedValueOnce(new CommandError("CONFIG_ERROR", "--limit must be 0 to 200", ["limit: 500 is too big"]));
      await open();
      expect(await screen.findByText("--limit must be 0 to 200")).toBeTruthy();
      expect(screen.getByText(/limit: 500 is too big/)).toBeTruthy();
      await fireEvent.press(screen.getByText("Retry"));
      expect(await screen.findByTestId("alert-row-al_1047")).toBeTruthy();
      expect(listAlerts).toHaveBeenCalledTimes(2);
    });

    it("error with a list on screen: the list stays and a notice says the refresh failed", async () => {
      await opened();
      listAlerts.mockRejectedValueOnce(new RemoteError("SERVER", "The server failed", 500));
      await act(async () => {
        await screen.getByTestId("alerts-list").props.refreshControl.props.onRefresh();
      });
      expect(await screen.findByText(/The alerts could not be refreshed: The server failed/)).toBeTruthy();
      expect(screen.getByTestId("alert-row-al_1047")).toBeTruthy();
    });

    it("forbidden: the PC runs a vth without alerts", async () => {
      listAlerts.mockRejectedValue(new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403, { command: "alerts list" }));
      await open();
      expect(await screen.findByText("Update the PC to see alerts here.")).toBeTruthy();
      expect(screen.queryByTestId("alerts-list")).toBeNull();
    });

    it("forbidden in Vietnamese", async () => {
      listAlerts.mockRejectedValue(new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403));
      await open("vi");
      expect(await screen.findByText("Hãy cập nhật PC để xem cảnh báo tại đây.")).toBeTruthy();
    });

    it("offline with no list yet: asks nothing and says so", async () => {
      connection("unreachable");
      await render(element());
      expect(await screen.findByText("Alerts load when the phone reaches the PC again.")).toBeTruthy();
      expect(listAlerts).not.toHaveBeenCalled();
    });

    it("offline with a list: the last list stays, dimmed", async () => {
      const view = await opened();
      connection("unreachable");
      await view.rerender(element());
      expect(screen.getByTestId("alert-row-al_1047")).toBeTruthy();
      expect(screen.getByTestId("alerts-content").props.style).toEqual(expect.arrayContaining([expect.objectContaining({ opacity: 0.5 })]));
      expect(screen.queryByTestId("alerts-mark-all")).toBeTruthy();
      expect(screen.getByTestId("alerts-mark-all").props.accessibilityState.disabled).toBe(true);
    });
  });

  describe("All and Unread", () => {
    it("asks with --unread for the Unread filter and lists only the unread alerts", async () => {
      await opened();
      await press("alerts-filter-unread");
      await waitFor(() => expect(listAlerts).toHaveBeenLastCalledWith(transport, { unread: true, limit: 50 }));
      await waitFor(() => expect(screen.queryByTestId("alert-row-al_1042")).toBeNull());
      expect(screen.getAllByTestId(/^alert-row-al_/)).toHaveLength(5);
      expect(screen.getByText("5 unread")).toBeTruthy();
      expect(screen.getByTestId("alerts-filter-unread").props.accessibilityState.selected).toBe(true);
      await press("alerts-filter-all");
      await waitFor(() => expect(screen.getAllByTestId(/^alert-row-al_/)).toHaveLength(8));
    });
  });

  describe("a tap marks the alert read and opens its screen (the link table of 14.9)", () => {
    const cases: [string, string, object][] = [
      ["al_1046", "/connectors?account=binance:main", { pathname: "/(tabs)/connectors", params: { account: "binance:main" } }],
      ["al_1047", "/paper", { pathname: "/(tabs)/paper" }],
      ["al_1044", "/runs/r_5a0b9c12", { pathname: "/(tabs)/runs/[id]", params: { id: "r_5a0b9c12" } }],
      ["al_1043", "/paper", { pathname: "/(tabs)/paper" }],
    ];
    it.each(cases)("%s (%s)", async (id, _link, route) => {
      await opened();
      await press(`alert-row-${id}`);
      await waitFor(() => expect(readAlerts).toHaveBeenCalledWith(transport, id, false));
      expect(push).toHaveBeenCalledWith(route);
      await waitFor(() => expect(screen.queryByTestId(`alert-unread-${id}`)).toBeNull());
      await waitFor(() => expect(refreshCounts).toHaveBeenCalled());
    });

    it("opens the home link on the Home tab", async () => {
      pcHolds([{ ...readyAlerts()[4], link: "/" }]);
      await open();
      await press("alert-row-al_1043");
      expect(push).toHaveBeenCalledWith({ pathname: "/(tabs)/index" });
    });

    it("shows the read at once and the PC's counts after", async () => {
      await opened();
      await press("alert-row-al_1046");
      expect(screen.queryByTestId("alert-unread-al_1046")).toBeNull();
      await screen.findByText("4 unread, 8 alerts");
    });

    it("says Open this on the PC for a link without a route, marks it read and opens nothing", async () => {
      pcHolds([{ ...readyAlerts()[0], link: "/files/EXAMPLES.md" }]);
      await open();
      await screen.findByTestId("alert-row-al_1047");
      expect(screen.getByTestId("alert-open-on-pc-al_1047")).toHaveTextContent("Open this on the PC");
      await press("alert-row-al_1047");
      await waitFor(() => expect(readAlerts).toHaveBeenCalledWith(transport, "al_1047", false));
      expect(push).not.toHaveBeenCalled();
    });

    it("does not say it for a link the app can open", async () => {
      await opened();
      expect(screen.queryByTestId("alert-open-on-pc-al_1046")).toBeNull();
    });

    it("sends nothing to read an alert that is already read, and still opens it", async () => {
      await opened();
      await press("alert-row-al_1042");
      expect(readAlerts).not.toHaveBeenCalled();
      expect(push).toHaveBeenCalledWith({ pathname: "/(tabs)/connectors", params: { account: "okx-sandbox:demo" } });
    });

    it("ALERT_NOT_FOUND after a tap still opens the link, loads the list again and says it was replaced", async () => {
      await opened();
      rows = rows.filter((alert) => alert.id !== "al_1046");
      const before = listAlerts.mock.calls.length;
      await press("alert-row-al_1046");
      expect(push).toHaveBeenCalledWith({ pathname: "/(tabs)/connectors", params: { account: "binance:main" } });
      expect(await screen.findByText(/al_1046 was replaced by a newer alert/)).toBeTruthy();
      await waitFor(() => expect(listAlerts.mock.calls.length).toBeGreaterThan(before));
      await waitFor(() => expect(screen.queryByTestId("alert-row-al_1046")).toBeNull());
    });

    it("puts the row back as unread and says why when the PC refuses the read, and still opens the link", async () => {
      await opened();
      readAlerts.mockRejectedValueOnce(new CommandError("CONFIG_ERROR", "bad id"));
      await press("alert-row-al_1046");
      expect(await screen.findByText("Could not mark al_1046 read: bad id")).toBeTruthy();
      expect(screen.getByTestId("alert-unread-al_1046")).toBeTruthy();
      expect(push).toHaveBeenCalledTimes(1);
      await fireEvent.press(screen.getByText("Try again"));
      await waitFor(() => expect(screen.queryByTestId("alert-unread-al_1046")).toBeNull());
    });
  });

  describe("Mark all read", () => {
    it("sends the newest id shown with --through, and leaves nothing unread", async () => {
      await opened();
      await press("alerts-mark-all");
      await waitFor(() => expect(readAlerts).toHaveBeenCalledWith(transport, "al_1047", true));
      expect(readAlerts).toHaveBeenCalledTimes(1);
      expect(await screen.findByText("5 alerts marked read.")).toBeTruthy();
      expect(screen.queryAllByTestId(/^alert-unread-/)).toHaveLength(0);
      expect(screen.queryByTestId("alerts-mark-all")).toBeNull();
      expect(refreshCounts).toHaveBeenCalled();
    });

    it("keeps an alert that came after the list loaded unread: the id sent is the newest shown", async () => {
      await opened();
      rows = [newAlert(1047), ...rows];
      await press("alerts-mark-all");
      await waitFor(() => expect(readAlerts).toHaveBeenCalledWith(transport, "al_1047", true));
      expect(rows.find((alert) => alert.id === "al_1048")?.read).toBe(false);
      expect(rows.filter((alert) => alert.read)).toHaveLength(8);
    });

    it("is not offered when nothing is unread", async () => {
      pcHolds(readyAlerts().map((alert) => ({ ...alert, read: true })));
      counts({ counts: { unread: 0, worst: null, newest: "al_1047" } });
      await opened();
      expect(screen.queryByTestId("alerts-mark-all")).toBeNull();
      expect(screen.getByText("0 unread, 8 alerts")).toBeTruthy();
    });

    it("says why when the PC refuses, and the alerts stay unread", async () => {
      await opened();
      readAlerts.mockRejectedValueOnce(new RemoteError("SERVER", "The server failed", 500));
      await press("alerts-mark-all");
      expect(await screen.findByText("Could not mark the alerts read: The server failed")).toBeTruthy();
      expect(screen.getAllByTestId(/^alert-unread-/)).toHaveLength(5);
    });

    it("reloads the Unread list after it, so the cleared rows go", async () => {
      await opened();
      await press("alerts-filter-unread");
      await waitFor(() => expect(screen.getAllByTestId(/^alert-row-al_/)).toHaveLength(5));
      await press("alerts-mark-all");
      await waitFor(() => expect(screen.queryByTestId("alert-row-al_1047")).toBeNull());
      expect(await screen.findByText("No unread alerts.")).toBeTruthy();
    });

    it("is in Vietnamese in Vietnamese", async () => {
      await open("vi");
      expect(await screen.findByText("Đánh dấu tất cả đã đọc")).toBeTruthy();
    });
  });

  describe("pages of 50 and pull to refresh", () => {
    it("loads the next page with --before at the end of the list and shows how many are shown", async () => {
      pcHolds(largeAlerts());
      counts({ counts: countsOf(largeAlerts()) });
      await open();
      await screen.findByText("Showing 50 of 240");
      expect(screen.getByText("Show 50 more")).toBeTruthy();
      await press("alerts-more");
      await waitFor(() => expect(listAlerts).toHaveBeenLastCalledWith(transport, { unread: false, limit: 50, before: "al_1451" }));
      await screen.findByText("Showing 100 of 240");
    });

    it("loads the next page when the list is scrolled to its end", async () => {
      pcHolds(largeAlerts());
      counts({ counts: countsOf(largeAlerts()) });
      await open();
      await screen.findByText("Showing 50 of 240");
      await act(async () => {
        screen.getByTestId("alerts-list").props.onEndReached?.({ distanceFromEnd: 0 });
      });
      await screen.findByText("Showing 100 of 240");
    });

    it("says so when the next page does not load, and Show more tries again", async () => {
      pcHolds(largeAlerts());
      await open();
      await screen.findByText("Showing 50 of 240");
      const answer = listAlerts.getMockImplementation() as (...args: unknown[]) => Promise<unknown>;
      listAlerts.mockRejectedValueOnce(new RemoteError("NETWORK", "down"));
      await press("alerts-more");
      expect(await screen.findByText("The next alerts did not load. Press the button to try again.")).toBeTruthy();
      listAlerts.mockImplementation(answer);
      await press("alerts-more");
      await screen.findByText("Showing 100 of 240");
    });

    it("has no Show more on the last page", async () => {
      await opened();
      expect(screen.queryByTestId("alerts-more")).toBeNull();
      expect(screen.getByText("Showing 8 of 8")).toBeTruthy();
    });

    it("pull to refresh loads the first page again and the counts", async () => {
      await opened();
      const before = listAlerts.mock.calls.length;
      rows = [newAlert(1047), ...rows];
      await act(async () => {
        await screen.getByTestId("alerts-list").props.refreshControl.props.onRefresh();
      });
      await waitFor(() => expect(listAlerts.mock.calls.length).toBe(before + 1));
      expect(refreshCounts).toHaveBeenCalled();
      expect(await screen.findByTestId("alert-row-al_1048")).toBeTruthy();
      expect(screen.getByText("1 new alert since you opened this list")).toBeTruthy();
      expect(screen.getByTestId("alert-row-al_1047")).toBeTruthy();
    });
  });

  describe("the counts the app shell polls", () => {
    it("loads the list again when they differ from the list's (a new alert, or a read on another device)", async () => {
      const view = await opened();
      const before = listAlerts.mock.calls.length;
      rows = [newAlert(1047), ...rows];
      counts({ counts: countsOf(rows) });
      await view.rerender(element());
      await waitFor(() => expect(listAlerts.mock.calls.length).toBe(before + 1));
      expect(await screen.findByTestId("alert-row-al_1048")).toBeTruthy();
    });

    it("does not load again when they match what the screen shows", async () => {
      const view = await opened();
      const before = listAlerts.mock.calls.length;
      counts({ counts: countsOf(rows) });
      await view.rerender(element());
      await act(async () => {});
      expect(listAlerts.mock.calls.length).toBe(before);
    });
  });

  describe("the tablet (700 points and up)", () => {
    beforeEach(() => width(820));

    it("shows the detail beside the list, on the newest alert first", async () => {
      await opened();
      expect(screen.getByTestId("alerts-list")).toBeTruthy();
      expect(screen.getByTestId("alert-detail")).toBeTruthy();
      expect(screen.getByTestId("alert-detail-message")).toHaveTextContent(readyAlerts()[0].message);
    });

    it("selecting a row marks it read and shows its full message, its time, its details as label and value lines, and Open", async () => {
      await opened();
      await press("alert-row-al_1046");
      await waitFor(() => expect(readAlerts).toHaveBeenCalledWith(transport, "al_1046", false));
      expect(push).not.toHaveBeenCalled();
      expect(screen.getByTestId("alert-detail-message")).toHaveTextContent(readyAlerts()[1].message);
      expect(screen.getByTestId("alert-detail-time")).toHaveTextContent(new RegExp(formatTime(readyAlerts()[1].time)));
      expect(screen.getByTestId("alert-detail-account")).toHaveTextContent(/Account/);
      expect(screen.getByTestId("alert-detail-account")).toHaveTextContent(/binance:main/);
      expect(screen.getByTestId("alert-detail-environment")).toHaveTextContent(/LIVE/);
      expect(screen.getByTestId("alert-detail-reason")).toHaveTextContent(/halted from work phone/);
      await waitFor(() => expect(screen.queryByTestId("alert-unread-al_1046")).toBeNull());
      await press("alert-detail-open");
      expect(push).toHaveBeenCalledWith({ pathname: "/(tabs)/connectors", params: { account: "binance:main" } });
    });

    it("builds the lines from the details: durations, percentages, causes and stop reasons in words", async () => {
      await opened();
      await press("alert-row-al_1044");
      expect(screen.getByTestId("alert-detail-duration_ms")).toHaveTextContent(/2m 41s/);
      expect(screen.getByTestId("alert-detail-total_return")).toHaveTextContent(/\+9\.21%/);
      expect(screen.getByTestId("alert-detail-sharpe_ratio")).toHaveTextContent(/Sharpe ratio-/);
      await press("alert-row-al_1042");
      expect(screen.getByTestId("alert-detail-cause")).toHaveTextContent(/The stored session expired/);
      await press("alert-row-al_1039");
      expect(screen.getByTestId("alert-detail-reason")).toHaveTextContent(/Ended on an error/);
      expect(screen.getByTestId("alert-detail-equity")).toHaveTextContent(/10,112\.40/);
    });

    it("says Open this on the PC in the detail for a link without a route", async () => {
      pcHolds([{ ...readyAlerts()[0], link: "/files/EXAMPLES.md" }]);
      await open();
      await screen.findByTestId("alert-detail");
      expect(screen.getByTestId("alert-detail-open-on-pc")).toHaveTextContent("Open this on the PC");
      expect(screen.queryByTestId("alert-detail-open")).toBeNull();
    });

    it("shows x2 as Events in the detail and keeps the count on the row", async () => {
      await opened();
      await press("alert-row-al_1044");
      expect(screen.getByTestId("alert-count-al_1044")).toHaveTextContent("x3");
      expect(within(screen.getByTestId("alert-detail")).getByText("Events")).toBeTruthy();
    });
  });

  describe("polling the list every 30 s while focused and the app is active", () => {
    let handler: ((status: string) => void) | null = null;

    beforeEach(() => {
      jest.useFakeTimers();
      handler = null;
      jest.spyOn(AppState, "addEventListener").mockImplementation(((_: string, listener: (status: string) => void) => {
        handler = listener;
        return { remove: jest.fn() };
      }) as never);
    });
    afterEach(() => {
      jest.useRealTimers();
    });

    async function advance(ms: number) {
      await act(async () => {
        await jest.advanceTimersByTimeAsync(ms);
      });
    }

    it("loads on open, then every 30 s, and not while the app is in the background", async () => {
      await render(element());
      await advance(0);
      expect(listAlerts).toHaveBeenCalledTimes(1);
      await advance(29_999);
      expect(listAlerts).toHaveBeenCalledTimes(1);
      await advance(1);
      expect(listAlerts).toHaveBeenCalledTimes(2);

      await act(async () => {
        handler?.("background");
      });
      await advance(120_000);
      expect(listAlerts).toHaveBeenCalledTimes(2);

      await act(async () => {
        handler?.("active");
      });
      await advance(0);
      expect(listAlerts).toHaveBeenCalledTimes(3);
    });
  });
});
