import { StyleSheet, type TextStyle, type ViewStyle } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { DEFAULT_PREFS, type AppPrefs, type PlaceId } from "../../../design/contract/appPrefs";
import type { Computer } from "../../../design/contract/computers";
import { FloatingBar, GroupList, Screen, Section, Skeleton } from "../../../design/primitives";
import { tabLabelSize } from "../../../design/primitives/appshell";
import { noop, renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { accents, appTextScale, layout, space } from "../../../design/tokens/tokens";
import { PrefsStore, prefsStore, useDevicePrefs } from "../../../prefs/store";
import { AppPrefsProvider } from "../../shared/appPrefs";
import { COMPUTERS, EDGES, Frame, LANDSCAPE, NOW_ISO, PHONE, TABLET, WORKSTATION, inEveryWay, textOf, type FrameProps } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { AppShellView } from "../AppShellView";
import { UsagePlace } from "../PlainPlaces";
import { APP_PLACES } from "../places";
import { setWidth } from "./width";

const PAGE = "What is on the page";

const styleOf = (node: ReturnType<typeof screen.getByTestId>): ViewStyle & TextStyle => StyleSheet.flatten(node.props.style as ViewStyle & TextStyle) ?? {};

/** A place with rows, as every place of the app draws itself. */
function Page({ title = "Chats" }: { title?: string }) {
  return (
    <Screen title={title} large host dock={<FloatingBar search={{ label: "Search", value: "", onChange: noop }} />}>
      <Section label={title}>
        <GroupList label={title} rows={[{ id: "a", title: PAGE, onPress: noop }]} />
      </Section>
    </Screen>
  );
}

const draw = (width: number, props: Partial<FrameProps> = {}, locale: "en" | "vi" = "en") => {
  setWidth(width);
  return renderIn(
    <Frame address="/chat" {...props}>
      {props.children ?? <Page />}
    </Frame>,
    "light",
    locale,
  );
};

const nav = () => screen.getByLabelText(/^(Main navigation|Điều hướng chính)$/);
const namesIn = (bar: Parameters<typeof within>[0]) =>
  within(bar)
    .getAllByRole("button")
    .map((button) =>
      within(button)
        .getAllByText(/./)
        .map((node) => String(node.props.children))
        .join(" "),
    );
const openPlaces = () =>
  within(nav())
    .getAllByRole("button")
    .filter((button) => button.props.accessibilityState?.selected)
    .map((button) => within(button).getByText(/./).props.children);

const EIGHT = ["Feed", "Agents", "Chats", "Live", "Activity", "Schedules", "Usage", "Settings"];
const EIGHT_VI = ["Bảng tin", "Agent", "Chat", "Live", "Hoạt động", "Lịch chạy", "Mức dùng", "Cài đặt"];

/** What this device's person picked. */
const prefer = (part: Partial<AppPrefs>) => act(async () => prefsStore.change(part));

afterEach(async () => {
  setWidth(PHONE);
  await prefer(DEFAULT_PREFS);
});

// One test for each state of the shell in the design; "app-shell unpaired-notice" is with the Pair page it draws.
describe("app-shell", () => {
  const frame = (props: Partial<FrameProps> = {}) => (
    <Frame address="/chat" {...props}>
      {props.children ?? <Page />}
    </Frame>
  );

  it("app-shell ready", async () => {
    await inEveryWay(frame({ address: "/" }), ({ width, locale }) => {
      const names = locale === "vi" ? EIGHT_VI : EIGHT;
      expect(namesIn(nav())).toEqual(width === PHONE ? [...names.slice(0, 4), locale === "vi" ? "Thêm" : "More"] : [...names, locale === "vi" ? "Sắp xếp" : "Arrange"]);
      expect(openPlaces()).toEqual([names[0]]);
      expect(screen.getByRole("button", { name: locale === "vi" ? "workstation, Đã kết nối" : "workstation, Connected" })).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell loading", async () => {
    const page = (
      <Screen title="Chats" large host>
        <Skeleton label="Loading the Feed" shape="grouped" rows={5} />
      </Screen>
    );
    await inEveryWay(frame({ computers: loadingState(), children: page }), ({ locale }) => {
      expect(screen.getByRole("button", { name: locale === "vi" ? "Đang kết nối" : "Connecting" })).toBeTruthy();
      expect(screen.queryByRole("alert")).toBeNull();
    });
  });

  it("app-shell empty", async () => {
    await inEveryWay(frame({ computers: emptyState([], NOW_ISO) }), ({ locale }) => {
      expect(screen.getByRole("button", { name: locale === "vi" ? "Chưa ghép nối" : "Not paired" })).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell error", async () => {
    await inEveryWay(frame({ connection: "unreachable" }), ({ locale }) => {
      expect(screen.getByText(locale === "vi" ? /workstation tại 100\.101\.102\.103:8765/ : "Cannot reach workstation at 100.101.102.103:8765")).toBeTruthy();
      expect(screen.getByRole("button", { name: locale === "vi" ? "Thử lại" : "Retry" })).toBeTruthy();
      expect(screen.getByText(PAGE)).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell slow", async () => {
    await inEveryWay(frame({ connection: "reconnecting" }), ({ locale }) => {
      expect(screen.getByText(locale === "vi" ? "Đang kết nối lại workstation..." : "Reconnecting to workstation...")).toBeTruthy();
      expect(screen.getByText(PAGE)).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell large", async () => {
    const name = "workstation-in-the-office-on-the-third-floor-east-wing";
    await inEveryWay(frame({ computers: fullState([{ ...WORKSTATION, name }], NOW_ISO) }), () => {
      expect(screen.getByText(name).props.numberOfLines).toBe(1);
    }, { data: [PAGE, name] });
  });

  it("app-shell more-open", async () => {
    await inEveryWay(frame({ address: "/", more: true }), ({ width, locale }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      const en = locale === "en";
      expect(sheet.getByRole("header").props.children).toBe(width === PHONE ? (en ? "More" : "Thêm") : en ? "Arrange" : "Sắp xếp");
      expect(sheet.getByText(width === PHONE ? (en ? "In the bar" : "Trên thanh") : en ? "Over the line" : "Trên vạch")).toBeTruthy();
      expect(sheet.getByText(en ? "Always first" : "Luôn ở đầu")).toBeTruthy();
      expect(sheet.getAllByRole("button", { name: en ? /^Move .* up$/ : /^Chuyển .* lên$/ })).toHaveLength(7);
      expect(sheet.getByRole("button", { name: en ? "Reset the order" : "Đặt lại thứ tự" })).toBeTruthy();
      expect(sheet.getByRole("button", { name: en ? "Done" : "Xong" })).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell more-reordered", async () => {
    const tabs: PlaceId[] = ["feed", "chats", "usage", "live", "agents", "settings", "activity", "schedules"];
    await inEveryWay(frame({ address: "/usage", more: true, prefs: { tabs } }), ({ width, locale }) => {
      const names = tabs.map((id) => (locale === "vi" ? EIGHT_VI : EIGHT)[Object.keys(APP_PLACES).indexOf(id)]);
      expect(namesIn(nav()).slice(0, width === PHONE ? 4 : 8)).toEqual(names.slice(0, width === PHONE ? 4 : 8));
      expect(openPlaces()).toEqual([locale === "vi" ? "Mức dùng" : "Usage"]);
    }, { data: [PAGE] });
  });

  it("app-shell more-dragging", async () => {
    const tabs: PlaceId[] = ["feed", "agents", "activity", "chats", "live", "schedules", "usage", "settings"];
    await inEveryWay(frame({ address: "/", more: true, prefs: { tabs }, dragged: "activity" }), () => {
      const held = styleOf(screen.getByTestId("row-activity"));
      const other = styleOf(screen.getByTestId("row-chats"));
      expect(held.zIndex).toBe(1);
      expect(held.elevation).toBeGreaterThan(0);
      expect(other.zIndex).toBe(0);
    }, { data: [PAGE] });
  });

  it("app-shell place-in-more", async () => {
    await inEveryWay(frame({ address: "/activity" }), ({ width, locale }) => {
      const [more, activity] = locale === "vi" ? ["Thêm", "Hoạt động"] : ["More", "Activity"];
      expect(openPlaces()).toEqual([width === PHONE ? more : activity]);
    }, { data: [PAGE] });
  });

  /** The sheet of the computers, and the button of a row in it. */
  const computersIn = () => within(screen.getByTestId("bottom-sheet"));
  const all = fullState([...COMPUTERS], NOW_ISO);
  const words = (locale: "en" | "vi", en: string, vi: string) => (locale === "vi" ? vi : en);

  it("app-shell computers", async () => {
    await inEveryWay(frame({ address: "/", computers: all, sheet: "computers" }), ({ locale }) => {
      const sheet = computersIn();
      expect(sheet.getByRole("header").props.children).toBe(words(locale, "Computers", "Máy tính"));
      for (const name of ["workstation", "laptop", "office-server"]) {
        expect(sheet.getByText(name)).toBeTruthy();
      }
      expect(textOf(sheet.getByRole("button", { name: /workstation/ }))).toMatch(words(locale, "2 wait for you", "2"));
      expect(sheet.getByRole("button", { name: /workstation/ }).props.accessibilityState).toMatchObject({ checked: true });
      expect(sheet.getByRole("button", { name: words(locale, "Pair a computer", "Ghép nối máy tính") })).toBeTruthy();
      expect(sheet.getByRole("button", { name: words(locale, "Manage computers", "Quản lý máy tính") })).toBeTruthy();
      // Both reach over the whole width of the sheet, as in every other one.
      for (const name of [words(locale, "Pair a computer", "Ghép nối máy tính"), words(locale, "Manage computers", "Quản lý máy tính")]) {
        expect(sheet.getByRole("button", { name })).toHaveStyle({ alignSelf: "stretch" });
      }
      expect(sheet.queryByText(/Main|Relay/)).toBeNull();
    }, { data: [PAGE] });
  });

  it("app-shell realtime", async () => {
    // The office answers again while the list is open.
    const back = all.data!.map((row) => (row.id === "c_office" ? { ...row, state: "connected" as const, working: 1, waiting: 0 } : row));
    await renderIn(frame({ address: "/", computers: all, sheet: "computers" }));
    expect(textOf(computersIn().getByRole("button", { name: /office-server/ }))).toContain("Not reachable");
    await screen.rerender(wrap(frame({ address: "/", computers: fullState(back, NOW_ISO), sheet: "computers" })));
    expect(textOf(computersIn().getByRole("button", { name: /office-server/ }))).toMatch(/Connected.*1 working/);
    await cleanup();
    await inEveryWay(frame({ address: "/", computers: fullState(back, NOW_ISO), sheet: "computers" }), () => undefined, { data: [PAGE] });
  });

  it("app-shell computers-loading", async () => {
    await inEveryWay(frame({ address: "/", computers: loadingState(), sheet: "computers" }), ({ locale }) => {
      expect(computersIn().getByLabelText(words(locale, "Loading the paired computers", "Đang tải danh sách máy tính"))).toBeTruthy();
      expect(computersIn().queryByRole("button", { name: /Manage|Quản lý/ })).toBeNull();
    }, { data: [PAGE] });
  });

  it("app-shell computers-error", async () => {
    const onRetry = jest.fn();
    const failed = errorState<Computer[]>({ code: "STORAGE", message: "The list of paired computers could not be read.", problems: [], retryable: true, command: null });
    await inEveryWay(frame({ address: "/", computers: failed, sheet: "computers", onRetry }), async ({ locale }) => {
      expect(computersIn().getByText(words(locale, "The computers did not load", "Không tải được danh sách máy tính"))).toBeTruthy();
      await fireEvent.press(computersIn().getByRole("button", { name: words(locale, "Try again", "Thử lại") }));
    }, { data: [PAGE, failed] });
    expect(onRetry).toHaveBeenCalledTimes(4);
  });

  it("app-shell computers-none", async () => {
    await inEveryWay(frame({ address: "/", computers: emptyState([], NOW_ISO), sheet: "computers" }), ({ locale }) => {
      expect(computersIn().getByText(words(locale, "No computer is paired", "Chưa ghép nối máy tính nào"))).toBeTruthy();
      expect(computersIn().getByRole("button", { name: words(locale, "Pair a computer", "Ghép nối máy tính") })).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell computer-revoked", async () => {
    const onOpen = jest.fn();
    const onComputer = jest.fn();
    const rows = all.data!.map((row) => (row.id === "c_office" ? { ...row, state: "revoked" as const } : row));
    await inEveryWay(frame({ address: "/", computers: fullState(rows, NOW_ISO), sheet: "computers", onOpen, onComputer }), async ({ locale }) => {
      const row = computersIn().getByRole("button", { name: /office-server/ });
      expect(textOf(row)).toContain(words(locale, "Unpaired there", "Đã bị hủy ghép nối"));
      await fireEvent.press(row);
    }, { data: [PAGE] });
    // It leads to pairing it again, never to the computer.
    expect(onOpen).toHaveBeenCalledWith("/computers?pair=1");
    expect(onComputer).not.toHaveBeenCalled();
  });

  it("app-shell switching", async () => {
    await inEveryWay(frame({ address: "/", computers: all, current: "c_workstation", opening: "c_laptop" }), ({ locale }) => {
      expect(screen.getByRole("button", { name: words(locale, "laptop, Connecting", "laptop, Đang kết nối") })).toBeTruthy();
      expect(screen.getByText(PAGE)).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("app-shell switched", async () => {
    await inEveryWay(frame({ address: "/", computers: all, current: "c_laptop" }), ({ locale }) => {
      expect(screen.getByRole("button", { name: words(locale, "laptop, Connected", "laptop, Đã kết nối") })).toBeTruthy();
      expect(screen.queryByRole("alert")).toBeNull();
    }, { data: [PAGE] });
  });

  it("app-shell switched-unreachable", async () => {
    await inEveryWay(frame({ address: "/", computers: all, current: "c_office", connection: "unreachable" }), ({ locale }) => {
      expect(screen.getByText(words(locale, "Cannot reach office-server at 100.101.102.140:8765", "Không kết nối được office-server tại 100.101.102.140:8765"))).toBeTruthy();
      expect(screen.getByRole("button", { name: words(locale, "Retry", "Thử lại") })).toBeTruthy();
    }, { data: [PAGE] });
  });

  it("says of a computer that does not answer the same words under the title and in the list", async () => {
    const rows = all.data!.map((row) => (row.id === "c_office" ? { ...row, state: "unreachable" as const } : row));
    await inEveryWay(frame({ address: "/", computers: fullState(rows, NOW_ISO), current: "c_office", connection: "unreachable", sheet: "computers" }), ({ locale }) => {
      const word = words(locale, "Not reachable", "Không tới được");
      expect(screen.getByRole("button", { name: `office-server, ${word}` })).toBeTruthy();
      expect(textOf(computersIn().getByRole("button", { name: /office-server/ }))).toContain(word);
    }, { data: [PAGE] });
  });

  it("turns to the computer that is pressed, and closes the list", async () => {
    const onComputer = jest.fn();
    await renderIn(frame({ address: "/", computers: all, onComputer }));
    await fireEvent.press(screen.getByRole("button", { name: "workstation, Connected" }));
    await fireEvent.press(computersIn().getByRole("button", { name: /laptop/ }));
    expect(onComputer).toHaveBeenCalledWith("c_laptop");
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  });

  it("app-shell offline", async () => {
    await inEveryWay(frame({ connection: "offline" }), ({ locale }) => {
      expect(screen.getByText(locale === "vi" ? "Thiết bị không có mạng" : "No network on this device")).toBeTruthy();
      expect(screen.queryByRole("button", { name: /^(Retry|Thử lại)$/ })).toBeNull();
    }, { data: [PAGE] });
  });

  it.each(["compact", "roomy"] as const)("app-shell density-%s", async (density) => {
    await prefer({ density });
    await inEveryWay(frame(), async () => {
      const row = await screen.findByRole("button", { name: PAGE });
      expect(styleOf(row).minHeight).toBe(density === "compact" ? 44 : 64);
    }, { data: [PAGE] });
  });

  it.each(["small", "largest"] as const)("app-shell text-%s", async (textSize) => {
    await prefer({ textSize });
    await inEveryWay(frame(), async () => {
      const title = screen.getByText(PAGE);
      expect(styleOf(title).fontSize).toBe(Math.round(16 * appTextScale[textSize]));
      // The names in the bar grow no further than the bar has room for.
      const label = within(nav()).getByText("Live");
      expect(styleOf(label).fontSize).toBeLessThanOrEqual(13);
    }, { data: [PAGE] });
  });

  it.each(["violet", "teal", "pink", "graphite"] as const)("app-shell accent-%s", async (accent) => {
    await prefer({ accent });
    const link = (
      <Screen title="Chats" large host>
        <Section label="Chats" link={{ label: "See all", onPress: noop }}>
          {null}
        </Section>
      </Screen>
    );
    await inEveryWay(frame({ children: link }), ({ locale }) => {
      expect(styleOf(screen.getByText(locale === "vi" ? "Xem tất cả" : "See all")).color).toBe(accents[accent].light.text);
    });
  });

  it("app-shell web-only", async () => {
    await inEveryWay(frame({ address: "/runs/r_1" }), () => {
      // A page without a place of its own marks none.
      expect(openPlaces()).toEqual([]);
    }, { data: [PAGE] });
  });
});

describe("the tab bar and the side rail", () => {
  it.each([PHONE, 699])("has the first four places and More at %s pt", async (width) => {
    await draw(width);
    expect(namesIn(nav())).toEqual(["Feed", "Agents", "Chats", "Live", "More"]);
  });

  it.each([700, TABLET, LANDSCAPE])("has every place at %s pt, a line after the fourth, and Arrange at its foot", async (width) => {
    await draw(width);
    expect(namesIn(nav())).toEqual([...EIGHT, "Arrange"]);
    expect(namesIn(screen.getByTestId("rail-more"))).toEqual(EIGHT.slice(4));
  });

  it("opens a place at its address", async () => {
    const onOpen = jest.fn();
    await draw(TABLET, { onOpen });
    for (const name of EIGHT) {
      await fireEvent.press(within(nav()).getByRole("button", { name }));
    }
    expect(onOpen.mock.calls.flat()).toEqual(["/", "/agents", "/chat", "/live", "/activity", "/agents/schedules", "/usage", "/settings"]);
  });

  it("leads from the line under the title to the list of computers, and from there to their page", async () => {
    const onOpen = jest.fn();
    await draw(PHONE, { onOpen });
    await fireEvent.press(screen.getByRole("button", { name: "workstation, Connected" }));
    expect(onOpen).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByRole("button", { name: "Manage computers" }));
    expect(onOpen).toHaveBeenCalledWith("/computers");
  });

  it.each(["en", "vi"] as const)("has names that fit five beside each other at 320 to 411 pt, at every text size (%s)", (locale) => {
    const names = [...(locale === "vi" ? EIGHT_VI : EIGHT), locale === "vi" ? "Thêm" : "More"];
    for (const textScale of Object.values(appTextScale)) {
      for (const fontScale of [1, 1.3, 2, 3.1]) {
        const { fontSize, maxFontSizeMultiplier } = tabLabelSize(textScale, fontScale);
        const drawn = Math.round(fontSize * textScale) * Math.min(fontScale, maxFontSizeMultiplier);
        expect(drawn).toBeLessThanOrEqual(13);
        for (const width of [320, 360, 390, 411]) {
          // A bold letter of the system font is 0.56 of its size wide on average; a name takes two lines before it is cut.
          const longest = Math.max(...names.flatMap((name) => name.split(" ")).map((word) => word.length * 0.56 * drawn));
          expect(longest).toBeLessThanOrEqual(Math.max(width / 5, 0) + 2);
        }
      }
    }
  });
});

describe("More", () => {
  const onOpen = jest.fn();
  function OnThisDevice({ store }: { store: PrefsStore }) {
    return (
      <AppPrefsProvider value={useDevicePrefs(store)}>
        <AppShellView address="/chat" onOpen={onOpen} link={{ connection: "connected", onRetry: noop }} computers={fullState([...COMPUTERS], NOW_ISO)} current={WORKSTATION.id} onComputer={noop} onComputersRetry={noop}>
          <Page />
        </AppShellView>
      </AppPrefsProvider>
    );
  }
  /** The app as it starts: the store reads what the device kept. */
  const start = async () => {
    const store = new PrefsStore();
    await renderIn(<OnThisDevice store={store} />);
    await act(async () => store.load());
  };
  const press = (name: string) => fireEvent.press(screen.getByRole("button", { name }));

  beforeEach(async () => {
    onOpen.mockClear();
    await AsyncStorage.clear();
  });

  it("puts a place in order with its buttons, the bar follows at once, and a restart keeps it", async () => {
    await start();
    await press("More");
    await press("Move Activity up");
    expect(namesIn(nav())).toEqual(["Feed", "Agents", "Chats", "Activity", "More"]);
    await press("Move Chats up");
    await press("Done");
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
    expect(namesIn(nav())).toEqual(["Feed", "Chats", "Agents", "Activity", "More"]);

    await screen.unmount();
    await start();
    expect(namesIn(nav())).toEqual(["Feed", "Chats", "Agents", "Activity", "More"]);
  });

  it("keeps the Feed first: it has no buttons, and nothing goes above it", async () => {
    await start();
    await press("More");
    expect(screen.queryByRole("button", { name: "Move Feed down" })).toBeNull();
    expect(screen.getByRole("button", { name: "Move Agents up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Settings down" })).toBeDisabled();
  });

  it("puts the order back with Reset", async () => {
    await start();
    await press("More");
    await press("Move Live up");
    await press("Reset the order");
    expect(namesIn(nav())).toEqual(["Feed", "Agents", "Chats", "Live", "More"]);
  });

  it("opens a place and closes", async () => {
    await start();
    await press("More");
    await fireEvent.press(within(screen.getByTestId("bottom-sheet")).getByRole("button", { name: "Usage" }));
    expect(onOpen).toHaveBeenCalledWith("/usage");
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  });
});

describe("the edges of the device", () => {
  it("keeps the bar of a phone above the home indicator and the page inside its sides", async () => {
    await draw(PHONE);
    expect(styleOf(nav()).paddingBottom).toBe(EDGES.bottom);
    expect(styleOf(screen.getByTestId("shell-page"))).toMatchObject({ paddingLeft: EDGES.left, paddingRight: EDGES.right });
  });

  it("keeps the rail and the page of a tablet inside every edge", async () => {
    await draw(LANDSCAPE);
    expect(styleOf(nav())).toMatchObject({ paddingBottom: space[3] + EDGES.bottom, width: layout.appRail + EDGES.left });
    expect(styleOf(screen.getByTestId("shell-page"))).toMatchObject({ paddingBottom: EDGES.bottom, paddingRight: EDGES.right });
  });
});

describe("the place without a screen of its own yet", () => {
  it("Usage says it is not available yet", async () => {
    await inEveryWay(
      <Frame address="/usage">
        <UsagePlace />
      </Frame>,
      ({ locale }) => {
        expect(screen.getByRole("header", { name: locale === "vi" ? "Chưa có" : "Not available yet" })).toBeTruthy();
      },
    );
  });
});

// Android sorts what stands in one view by its place, and of two that overlap reads the one more to the left first. The button of
// the computer reaches up over the title, so the line around it has to be a view of its own: that one stands under the title.
it("the title is read before the computer: the button that overlaps it stands in a view of its own", async () => {
  await draw(PHONE);
  const line = screen.getByRole("button", { name: "workstation, Connected" });
  const around = line.parent!;
  expect(styleOf(line).marginVertical).toBeLessThan(0);
  expect(around.props.collapsable).toBe(false);
  expect([styleOf(around).marginTop, styleOf(around).marginVertical, styleOf(around).margin]).toEqual([undefined, undefined, undefined]);
  const all = screen.getAllByText(/^(Chats|workstation)$/).map(textOf);
  expect(all.slice(0, 2)).toEqual(["Chats", "workstation"]);
});
