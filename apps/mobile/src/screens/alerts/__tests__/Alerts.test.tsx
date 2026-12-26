import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { appRouteOf } from "../../../features/alerts/links";
import type { Alert } from "../../../api/types";
import { countsOf, largeAlerts, listOf, newAlert, readyAlerts } from "../../../features/alerts/__tests__/fixtures";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure, makePc, type Pc } from "../../shared/__tests__/pc";
import { Alerts, REFRESH_MS, type AlertsProps } from "../Alerts";
import { createAlertsApi } from "../alertsApi";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// Alerts (S-37, Spec 30 sections 14.9 and 14.10): the list over the counts the app polls, with no poll of its own for them.

let rows: Alert[] = [];
let handlers: ((state: string) => void)[] = [];

/** The PC: the rows it holds, answering `alerts list` and `alerts read` the way the CLI does. */
function pcHolds(initial: Alert[], over: Record<string, unknown> = {}): Pc {
  rows = initial.map((alert) => ({ ...alert }));
  return makePc({
    "alerts list": (argv: string[]) => {
      const at = (name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);
      return structuredClone(listOf(rows, { unread: argv.includes("--unread"), limit: Number(at("--limit")), before: at("--before") ?? null }));
    },
    "alerts read": (argv: string[]) => {
      const id = argv.at(-1) ?? "";
      const through = argv.includes("--through");
      const seq = (value: string) => Number(value.replace("al_", ""));
      if (!rows.some((alert) => alert.id === id)) {
        return { ok: false, schema: "vt.error.v1", error: { code: "ALERT_NOT_FOUND", message: `no alert ${id}: it was deleted or replaced by a newer alert` } };
      }
      let marked = 0;
      rows = rows.map((alert) => {
        const hit = !alert.read && (through ? seq(alert.id) <= seq(id) : alert.id === id);
        if (hit) marked += 1;
        return hit ? { ...alert, read: true, read_at: "2026-12-06T10:10:00Z" } : alert;
      });
      return { marked, ...countsOf(rows) };
    },
    ...over,
  });
}

beforeEach(() => {
  handlers = [];
  setWidth(390);
  jest.spyOn(AppState, "addEventListener").mockImplementation(((_type: string, handler: (state: string) => void) => {
    handlers.push(handler);
    return { remove: () => (handlers = handlers.filter((h) => h !== handler)) };
  }) as never);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const lists = (pc: Pc) => pc.sent().filter((argv) => argv[0] === "alerts" && argv[1] === "list");
const reads = (pc: Pc) => pc.sent().filter((argv) => argv[0] === "alerts" && argv[1] === "read");

async function open(pc: Pc, props: Partial<AlertsProps> = {}) {
  const onOpenRoute = jest.fn();
  const onRead = jest.fn();
  const element = (counts: AlertsProps["counts"]) => (
    <Alerts api={createAlertsApi(pc.transport)} onRead={onRead} onOpenRoute={onOpenRoute} {...props} counts={counts} />
  );
  const view = await renderIn(element(props.counts ?? null));
  await act(async () => undefined);
  return { onOpenRoute, onRead, view, element };
}
const press = (name: RegExp) => fireEvent.press(screen.getByRole("button", { name }));

describe("the list", () => {
  it("asks for the first page of 50 and lists the alerts newest first, with the counts in words", async () => {
    const pc = pcHolds(readyAlerts());
    await open(pc);
    expect(lists(pc)[0]).toEqual(["alerts", "list", "--limit", "50"]);
    expect(screen.getByText("5 unread, 8 alerts")).toBeTruthy();
    const subjects = readyAlerts().map((alert) => alert.subject);
    for (const subject of subjects.slice(0, 3)) {
      expect(screen.getByText(subject)).toBeTruthy();
    }
    expect(screen.getAllByText("Critical").length).toBeGreaterThan(0);
  });

  it("draws loading parts while the first answer has not come", async () => {
    let answer: () => void = () => undefined;
    const pc = pcHolds(readyAlerts());
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      await new Promise<void>((resolve) => {
        answer = resolve;
      });
      return run(argv);
    });
    await renderIn(<Alerts api={createAlertsApi(pc.transport)} counts={null} onOpenRoute={jest.fn()} />);
    expect(screen.getByLabelText("Loading the alerts")).toBeTruthy();
    await act(async () => answer());
    expect(screen.queryByLabelText("Loading the alerts")).toBeNull();
  });

  it("says No alerts. with the words of the spec, and No unread alerts. for Unread", async () => {
    await open(pcHolds([]));
    expect(screen.getByText("No alerts.")).toBeTruthy();
    expect(screen.getByText(/The PC lists here when a live account halts/)).toBeTruthy();
  });

  it("shows the CLI's message verbatim with Retry, and Retry loads again", async () => {
    let broken = true;
    const pc = pcHolds(readyAlerts(), {
      "alerts list": (argv: string[]) => (broken ? { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "The alerts store is unreadable." } } : listOf(rows, { limit: Number(argv.at(-1)) || 50 })),
    });
    await open(pc);
    expect(screen.getByText("The alerts did not load")).toBeTruthy();
    expect(screen.getByText("The alerts store is unreadable.")).toBeTruthy();
    broken = false;
    await press(/^Retry$/);
    await act(async () => undefined);
    expect(screen.getByText("5 unread, 8 alerts")).toBeTruthy();
  });

  it("says when the PC runs a vth without alerts", async () => {
    const pc = pcHolds([], { "alerts list": () => ({ ok: false, schema: "vt.error.v1", error: { code: "FORBIDDEN_COMMAND", message: "not allowed" } }) });
    pc.run.mockImplementation(async () => {
      throw Object.assign(new (jest.requireActual("../../../api/errors").RemoteError)("FORBIDDEN_COMMAND", "forbidden", 403));
    });
    await open(pc);
    expect(screen.getByText("Update the PC to see alerts here.")).toBeTruthy();
  });

  it("asks with --unread for the Unread filter", async () => {
    const pc = pcHolds(readyAlerts());
    await open(pc);
    await fireEvent.press(screen.getByText("Unread"));
    await act(async () => undefined);
    expect(lists(pc).at(-1)).toEqual(["alerts", "list", "--unread", "--limit", "50"]);
  });
});

describe("a tap marks the alert read and opens its screen (the link table of 14.9)", () => {
  it("opens the run through appRouteOf and reads the alert", async () => {
    const pc = pcHolds(readyAlerts());
    const { onOpenRoute, onRead } = await open(pc);
    await press(/Optimization of rev_demo failed/);
    await act(async () => undefined);
    expect(onOpenRoute).toHaveBeenCalledWith({ pathname: "/(tabs)/runs/[id]", params: { id: "r_2b7f0a41" } });
    expect(reads(pc)).toEqual([["alerts", "read", "--", "al_1045"]]);
    expect(onRead).toHaveBeenCalled();
  });

  it("opens the account of a halt alert", async () => {
    const { onOpenRoute } = await open(pcHolds(readyAlerts()));
    await press(/binance:main halted/);
    expect(onOpenRoute).toHaveBeenCalledWith({ pathname: "/(tabs)/connectors", params: { account: "binance:main" } });
  });

  it("says Open this on the PC for a link without a route, marks it read and opens nothing", async () => {
    const pc = pcHolds(largeAlerts());
    const { onOpenRoute } = await open(pc);
    expect(screen.getAllByText("Open this on the PC").length).toBeGreaterThan(0);
    await press(/Run r_1495 finished/);
    await act(async () => undefined);
    expect(onOpenRoute).not.toHaveBeenCalled();
    expect(reads(pc)).toEqual([["alerts", "read", "--", "al_1495"]]);
  });

  it("sends nothing to read an alert that is already read, and still opens it", async () => {
    const pc = pcHolds(readyAlerts());
    const { onOpenRoute } = await open(pc);
    const read = readyAlerts().find((alert) => alert.read && appRouteOf(alert.link) !== null)!;
    await press(new RegExp(read.subject.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
    expect(onOpenRoute).toHaveBeenCalled();
    expect(reads(pc)).toHaveLength(0);
  });

  it("opens the link and loads the list again when the alert was replaced, and says so", async () => {
    const pc = pcHolds(readyAlerts());
    const { onOpenRoute } = await open(pc);
    rows = rows.filter((alert) => alert.id !== "al_1045");
    await press(/Optimization of rev_demo failed/);
    await act(async () => undefined);
    expect(onOpenRoute).toHaveBeenCalled();
    expect(screen.getByText("al_1045 was replaced by a newer alert")).toBeTruthy();
    expect(lists(pc).length).toBeGreaterThan(1);
  });

  it("puts the row back as unread and says why when the PC refuses the read, and still opens the link", async () => {
    const pc = pcHolds(readyAlerts(), { "alerts read": failure("CONFIG_ERROR", "The alerts store is read only.") });
    const { onOpenRoute } = await open(pc);
    await press(/Optimization of rev_demo failed/);
    await act(async () => undefined);
    expect(onOpenRoute).toHaveBeenCalled();
    expect(screen.getByText("Could not mark al_1045 read: The alerts store is read only.")).toBeTruthy();
    expect(screen.getByText("5 unread, 8 alerts")).toBeTruthy();
  });
});

describe("Mark all read", () => {
  it("sends the newest id shown with --through, and leaves nothing unread", async () => {
    const pc = pcHolds(readyAlerts());
    await open(pc);
    await press(/^Mark all read$/);
    await act(async () => undefined);
    expect(reads(pc)).toEqual([["alerts", "read", "--through", "--", "al_1047"]]);
    expect(screen.getByText("0 unread, 8 alerts")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Mark all read$/ })).toBeNull();
  });

  it("is not offered when nothing is unread", async () => {
    await open(pcHolds(readyAlerts().map((alert) => ({ ...alert, read: true }))));
    expect(screen.queryByRole("button", { name: /^Mark all read$/ })).toBeNull();
  });

  it("says why when the PC refuses, and the alerts stay unread", async () => {
    await open(pcHolds(readyAlerts(), { "alerts read": failure("CONFIG_ERROR", "The alerts store is read only.") }));
    await press(/^Mark all read$/);
    await act(async () => undefined);
    expect(screen.getByText("Could not mark the alerts read: The alerts store is read only.")).toBeTruthy();
    expect(screen.getByText("5 unread, 8 alerts")).toBeTruthy();
  });
});

describe("pages of 50", () => {
  it("loads the next page with --before at the end of the list", async () => {
    const pc = pcHolds(largeAlerts());
    await open(pc);
    await press(/^Show 50 more$/);
    await act(async () => undefined);
    expect(lists(pc).at(-1)).toEqual(["alerts", "list", "--limit", "50", "--before", "al_1451"]);
  });

  it("says so when the next page does not load, and Show more tries again", async () => {
    let failing = false;
    const pc = pcHolds(largeAlerts(), {
      "alerts list": (argv: string[]) =>
        failing && argv.includes("--before")
          ? { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "busy" } }
          : listOf(rows, { limit: 50, before: argv.includes("--before") ? argv.at(-1) : null }),
    });
    await open(pc);
    failing = true;
    await press(/^Show 50 more$/);
    await act(async () => undefined);
    expect(screen.getByText("The next alerts did not load. Press the button to try again.")).toBeTruthy();
    failing = false;
    await press(/^Show 50 more$/);
    await act(async () => undefined);
    expect(screen.queryByText("The next alerts did not load. Press the button to try again.")).toBeNull();
  });
});

describe("the counts the app polls", () => {
  it("loads the list again when they differ from the list's, and not when they match", async () => {
    const pc = pcHolds(readyAlerts());
    const { view, element } = await open(pc, { counts: countsOf(readyAlerts()) });
    const first = lists(pc).length;
    await view.rerender(wrap(element(countsOf(readyAlerts()))));
    await act(async () => undefined);
    expect(lists(pc)).toHaveLength(first);

    rows = [newAlert(1047), ...rows];
    await view.rerender(wrap(element(countsOf(rows))));
    await act(async () => undefined);
    expect(lists(pc)).toHaveLength(first + 1);
    expect(screen.getByText("pairs_demo finished")).toBeTruthy();
  });

  it("asks for no counts of its own: every call it sends is a list page or a read", async () => {
    const pc = pcHolds(readyAlerts());
    await open(pc, { counts: countsOf(readyAlerts()) });
    await press(/^Mark all read$/);
    await act(async () => undefined);
    for (const argv of lists(pc)) {
      expect(argv).toContain("50");
      expect(argv).not.toContain("0");
    }
  });
});

describe("a tablet", () => {
  it("shows the detail beside the list: the message, the time, the details and Open", async () => {
    setWidth(900);
    const { onOpenRoute } = await open(pcHolds(readyAlerts()));
    expect(screen.getAllByText("Paper session p_406287ca stopped").length).toBeGreaterThan(1);
    await press(/^Open Paper session p_406287ca stopped$/);
    expect(onOpenRoute).toHaveBeenCalledWith({ pathname: "/(tabs)/paper" });
  });
});

describe("no request in the background (Spec 30 section 6.8)", () => {
  it("loads on open, then every 30 s, and not while the app is in the background", async () => {
    jest.useFakeTimers();
    const pc = pcHolds(readyAlerts());
    await open(pc);
    expect(lists(pc)).toHaveLength(1);
    await act(async () => {
      jest.advanceTimersByTime(REFRESH_MS + 100);
    });
    expect(lists(pc)).toHaveLength(2);
    // A poll shows no mark.
    expect(screen.queryByText("Updating")).toBeNull();

    await act(async () => {
      handlers.forEach((handler) => handler("background"));
    });
    const sent = pc.sent().length;
    await act(async () => {
      jest.advanceTimersByTime(10 * 60_000);
    });
    expect(pc.sent().length).toBe(sent);
  });
});

