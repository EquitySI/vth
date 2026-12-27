import { cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { DEFAULT_FEED_CARDS, DEFAULT_PREFS, DEFAULT_TABS, type AppPrefs, type AppPrefsState, type PlaceId } from "../../../design/contract/appPrefs";
import type { Computer } from "../../../design/contract/computers";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { AppPrefsProvider } from "../../shared/appPrefs";
import { emptyState, errorState, loadingState } from "../../shared/state";
import { COMPUTERS, LANDSCAPE, NOW_ISO, OFFICE, PHONE, WORKSTATION, ago, inEveryWay, textOf } from "../../shared/__tests__/states";
import { AgentViewPage } from "../AgentViewPage";
import { AppearancePage } from "../AppearancePage";
import { FeedPage } from "../FeedPage";
import { ExampleFundPage, NotificationsPage, VoicePage } from "../SoonPages";
import { TabsPage } from "../TabsPage";
import { TroubleshootingPage, type TroubleshootingPageProps } from "../TroubleshootingPage";
import { SETTINGS_PAGES, pageOfTab, settingsPageOf } from "../pages";
import { FAILURE, NO_KEY, at, full, words, type Locale } from "./states";

// Settings in each of its states: the list, and every page that needs nothing or only the versions of a computer.

const VERSIONS = { version: "0.3.0", engine: "0.3.0", python: "3.12.3" };
const button = (locale: Locale, en: string | RegExp, vi: string | RegExp) => screen.getByRole("button", { name: locale === "vi" ? vi : en });
const shows = (locale: Locale, en: string, vi: string) => expect(screen.getAllByText(words(locale, en, vi)).length).toBeGreaterThan(0);

/** Draws a page with preferences that are asked to change, and says what was asked. */
async function draw(page: React.ReactElement, prefs: Partial<AppPrefs> = {}) {
  const asked = { change: jest.fn(), reset: jest.fn() };
  const value: AppPrefsState = { prefs: { ...DEFAULT_PREFS, ...prefs }, ...asked };
  await renderIn(<AppPrefsProvider value={value}>{page}</AppPrefsProvider>);
  return asked;
}

afterEach(async () => {
  await cleanup();
});

/** What Appearance shows as it is in every language: the letters of a text size, and the title of a chat. */
const SAMPLES = ["Aa", "Morning brief"];

describe("app-settings", () => {
  const rowText = (name: RegExp) => textOf(screen.getAllByRole("button", { name })[0]!);

  it("app-settings ready", async () => {
    const onOpen = jest.fn();
    await inEveryWay(at({ onOpen }), async ({ locale }) => {
      shows(locale, "3 paired", "3 máy đã ghép nối");
      expect(rowText(locale === "vi" ? /^Giao diện/ : /^Appearance/)).toMatch(words(locale, "Auto", "Tự động"));
      expect(rowText(locale === "vi" ? /^Thẻ trên Bảng tin/ : /^Feed cards/)).toMatch(words(locale, "All shown", "Hiện tất cả"));
      await fireEvent.press(button(locale, /^Troubleshooting/, /^Khắc phục sự cố/));
    }, { data: SAMPLES });
    expect(onOpen).toHaveBeenCalledTimes(4);
    expect(onOpen).toHaveBeenCalledWith("troubleshooting");
  });

  it.each([
    ["loading", loadingState<Computer[]>()],
    ["slow", loadingState<Computer[]>(true)],
    ["error", errorState<Computer[]>(FAILURE)],
  ])("app-settings %s: the list waits for no computer", async (_name, computers) => {
    await inEveryWay(at({ computers }), ({ locale }) => {
      expect(screen.queryByText("workstation")).toBeNull();
      expect(button(locale, /^Computers/, /^Máy tính/)).toBeEnabled();
      expect(button(locale, /^About/, /^Giới thiệu/)).toBeEnabled();
    }, { data: SAMPLES });
  });

  it("app-settings empty", async () => {
    await inEveryWay(at({ computers: emptyState<Computer[]>([], NOW_ISO) }), ({ locale }) => shows(locale, "No computer is paired", "Chưa ghép nối máy tính nào"), { data: SAMPLES });
  });

  it("app-settings large", async () => {
    const long: Computer = { ...WORKSTATION, name: "the-computer-with-a-very-long-name-in-the-office-on-the-third-floor" };
    await inEveryWay(at({ computers: full([long, ...COMPUTERS]), prefs: { textSize: "largest", accent: "graphite" } }), ({ locale }) => {
      shows(locale, "4 paired", "4 máy đã ghép nối");
      expect(rowText(locale === "vi" ? /^Giao diện/ : /^Appearance/)).toMatch(words(locale, "Largest text", "Chữ lớn nhất"));
    }, { data: [SAMPLES, long] });
  });

  it("app-settings voice", async () => {
    await inEveryWay(at({ page: "voice", detail: <VoicePage onBack={noop} /> }), ({ locale }) => {
      expect(screen.getAllByText(words(locale, "Not available yet", "Chưa có")).length).toBeGreaterThanOrEqual(3);
      expect(screen.queryByRole("button", { name: locale === "vi" ? /Đọc để nhập/ : /Dictate a message/ })).toBeNull();
    });
  });

  it("app-settings notifications", async () => {
    const onActivity = jest.fn();
    await inEveryWay(at({ page: "notifications", detail: <NotificationsPage onBack={noop} onActivity={onActivity} /> }), async ({ locale }) => {
      for (const name of [/closed|đã đóng/, /Which computers|Máy nào/, /Quiet hours|Giờ yên lặng/]) {
        expect(screen.queryByRole("button", { name })).toBeNull();
      }
      await fireEvent.press(screen.getByText(words(locale, "Alerts, questions and finished work", "Cảnh báo, câu hỏi và việc đã xong")));
    });
    expect(onActivity).toHaveBeenCalledTimes(4);
  });

  it("app-settings agent-view", async () => {
    await inEveryWay(at({ page: "agent-view", detail: <AgentViewPage onBack={noop} /> }), ({ locale }) => {
      expect(screen.getByRole("radio", { name: locale === "vi" ? /^Các chat/ : /^Its chats/ })).toBeChecked();
      expect(button(locale, "Reset the agent view", "Đặt lại trang mở trước")).toBeDisabled();
    });
    const { change } = await draw(<AgentViewPage onBack={noop} />);
    await fireEvent.press(screen.getByRole("radio", { name: /^Its settings/ }));
    expect(change).toHaveBeenCalledWith({ agentView: "settings" });
  });

  it("app-settings agent-view-changed", async () => {
    await inEveryWay(at({ page: "agent-view", detail: <AgentViewPage onBack={noop} />, prefs: { agentView: "settings" } }), ({ locale }) => {
      expect(button(locale, "Reset the agent view", "Đặt lại trang mở trước")).toBeEnabled();
    });
    const { reset } = await draw(<AgentViewPage onBack={noop} />, { agentView: "settings" });
    await fireEvent.press(screen.getByRole("button", { name: "Reset the agent view" }));
    expect(reset).toHaveBeenCalledWith("agentView");
  });

  const trouble = (props: Partial<TroubleshootingPageProps> = {}) => (
    <TroubleshootingPage state={full(VERSIONS)} computer={WORKSTATION} trying={false} copied={false} onTry={noop} onCopy={noop} onRetry={noop} onComputers={noop} onBack={noop} {...props} />
  );
  const troubleAt = (props: Partial<TroubleshootingPageProps> = {}) => at({ page: "troubleshooting", detail: trouble(props) });

  it("app-settings troubleshooting", async () => {
    const onTry = jest.fn();
    const onCopy = jest.fn();
    await inEveryWay(troubleAt({ onTry, onCopy }), async ({ locale }) => {
      await fireEvent.press(button(locale, "Check the connection", "Kiểm tra kết nối"));
      await fireEvent.press(button(locale, "Copy diagnostics", "Chép thông tin chẩn đoán"));
      expect(screen.queryByText(words(locale, "Three things to check", "Ba điều cần kiểm tra"))).toBeNull();
    });
    expect([onTry.mock.calls.length, onCopy.mock.calls.length]).toEqual([4, 4]);
  });

  it("app-settings troubleshooting-loading", async () => {
    await inEveryWay(troubleAt({ state: loadingState(true) }), ({ locale }) => {
      expect(screen.getByLabelText(words(locale, "Loading the diagnostics", "Đang tải thông tin chẩn đoán"))).toBeTruthy();
      expect(screen.queryByRole("button", { name: words(locale, "Copy diagnostics", "Chép thông tin chẩn đoán") })).toBeNull();
    });
  });

  it("app-settings troubleshooting-error", async () => {
    const onRetry = jest.fn();
    const onCopy = jest.fn();
    await inEveryWay(troubleAt({ state: errorState(FAILURE), computer: { ...OFFICE, last_seen: ago(180) }, onRetry, onCopy }), async ({ locale }) => {
      shows(locale, "Three things to check", "Ba điều cần kiểm tra");
      shows(locale, "The diagnostics did not load", "Không tải được thông tin chẩn đoán");
      await fireEvent.press(button(locale, "Try again", "Thử lại"));
      await fireEvent.press(button(locale, "Copy diagnostics", "Chép thông tin chẩn đoán"));
    });
    expect([onRetry.mock.calls.length, onCopy.mock.calls.length]).toEqual([4, 4]);
  });

  it("app-settings troubleshooting-error of a computer this device has no key for: the copy, and nothing to try again", async () => {
    const onCopy = jest.fn();
    await inEveryWay(troubleAt({ state: errorState(NO_KEY), computer: { ...OFFICE, state: "revoked", last_seen: ago(180) }, onCopy }), async ({ locale }) => {
      expect(screen.queryByText(words(locale, "The diagnostics did not load", "Không tải được thông tin chẩn đoán"))).toBeNull();
      expect(screen.queryByRole("button", { name: words(locale, "Try again", "Thử lại") })).toBeNull();
      await fireEvent.press(button(locale, "Copy diagnostics", "Chép thông tin chẩn đoán"));
    });
    expect(onCopy).toHaveBeenCalledTimes(4);
  });

  it("app-settings troubleshooting-checking", async () => {
    await inEveryWay(troubleAt({ trying: true }), ({ locale }) => {
      expect(button(locale, "Check the connection", "Kiểm tra kết nối").props.accessibilityState).toMatchObject({ busy: true });
      shows(locale, "Connecting", "Đang kết nối");
    });
  });

  it("app-settings troubleshooting-copied", async () => {
    await inEveryWay(troubleAt({ copied: true }), ({ locale }) => shows(locale, "Copied", "Đã sao chép"));
  });

  it("app-settings reset-confirm", async () => {
    await inEveryWay(troubleAt(), async ({ locale }) => {
      await fireEvent.press(button(locale, "Reset everything", "Đặt lại tất cả"));
      shows(locale, "Reset everything on this device?", "Đặt lại tất cả trên thiết bị này?");
      shows(locale, "The language and the paired computers stay, with their agents, chats, schedules and accounts.", "Ngôn ngữ và các máy tính đã ghép nối vẫn còn, cùng agent, chat, lịch và tài khoản trên đó.");
    });
    const { reset } = await draw(trouble());
    await fireEvent.press(screen.getByRole("button", { name: "Reset everything" }));
    expect(reset).not.toHaveBeenCalled();
    const [, confirm] = screen.getAllByRole("button", { name: "Reset everything" });
    await fireEvent.press(confirm!);
    expect(reset).toHaveBeenCalledWith();
    expect(screen.getByText("Everything on this device is reset")).toBeTruthy();
  });

  it("offers no check of a computer this device has no key for: its page says what to do", async () => {
    await renderIn(trouble({ computer: { ...OFFICE, state: "revoked" } }));
    expect(screen.queryByRole("button", { name: "Check the connection" })).toBeNull();
    expect(screen.getByRole("button", { name: /office-server/ })).toBeEnabled();
  });
});

// The computer refuses every command of the examples from a phone, so the page has nothing to wait for and nothing to fail.
describe("examples", () => {
  it.each(["remote", "loading", "slow", "error"])("app-settings examples-%s: the page says where it is made", async () => {
    await inEveryWay(at({ page: "example-fund", detail: <ExampleFundPage onBack={noop} /> }), ({ locale }) => {
      shows(locale, "Make it or remove it on the computer, in Settings there.", "Tạo hoặc gỡ trên máy tính, trong Cài đặt ở đó.");
      expect(screen.queryByRole("button", { name: locale === "vi" ? /^Thiết lập từ/ : /^Set it up/ })).toBeNull();
      expect(screen.queryByText(words(locale, "Try again", "Thử lại"))).toBeNull();
    });
  });
});

describe("app-appearance", () => {
  const page = <AppearancePage onBack={noop} />;
  const look = (prefs?: Partial<AppPrefs>) => at({ page: "appearance", detail: page, prefs });
  const data = SAMPLES;
  const chosen = () => screen.getAllByRole("radio").filter((radio) => radio.props.accessibilityState?.checked);

  it("app-appearance ready", async () => {
    await inEveryWay(look(), ({ locale }) => {
      expect(chosen()).toHaveLength(4);
      expect(button(locale, "Reset the look", "Đặt lại giao diện")).toBeDisabled();
      expect(textOf(button(locale, /English/, /English/))).toBe("English");
    }, { data });
  });

  it("app-appearance large", async () => {
    await inEveryWay(look({ textSize: "largest" }), ({ locale }) => {
      expect(screen.getByRole("radio", { name: words(locale, "Largest", "Lớn nhất") })).toBeChecked();
    }, { data });
  });

  it("app-appearance changed", async () => {
    await inEveryWay(look({ accent: "teal", textSize: "large", density: "compact" }), ({ locale }) => {
      expect(button(locale, "Reset the look", "Đặt lại giao diện")).toBeEnabled();
    }, { data });
    const { change, reset } = await draw(page, { accent: "teal" });
    await fireEvent.press(screen.getByRole("radio", { name: "Dark" }));
    await fireEvent.press(screen.getByRole("radio", { name: "Pink" }));
    await fireEvent.press(screen.getByRole("radio", { name: "Largest" }));
    await fireEvent.press(screen.getByRole("radio", { name: /^Compact/ }));
    expect(change.mock.calls.map(([part]) => part)).toEqual([{ theme: "dark" }, { accent: "pink" }, { textSize: "largest" }, { density: "compact" }]);
    await fireEvent.press(screen.getByRole("button", { name: "Reset the look" }));
    expect(reset).toHaveBeenCalledWith("theme", "accent", "textSize", "density");
  });
});

describe("app-tabs", () => {
  const page = <TabsPage onBack={noop} />;
  const moved: PlaceId[] = ["feed", "usage", ...DEFAULT_TABS.filter((id) => id !== "feed" && id !== "usage")];

  it("app-tabs ready", async () => {
    await inEveryWay(at({ page: "tabs", detail: page }), ({ locale, width }) => {
      shows(locale, "Always first", "Luôn ở đầu");
      expect(button(locale, "Reset the order", "Đặt lại thứ tự")).toBeDisabled();
      shows(locale, width === PHONE ? "In the bar" : "Over the line", width === PHONE ? "Trên thanh" : "Trên vạch");
    });
  });

  it("app-tabs large", async () => {
    await inEveryWay(at({ page: "tabs", detail: page, prefs: { textSize: "largest" } }), ({ locale }) => shows(locale, "Usage", "Mức dùng"));
  });

  it("app-tabs changed", async () => {
    await inEveryWay(at({ page: "tabs", detail: page, prefs: { tabs: moved } }), ({ locale }) => {
      expect(button(locale, "Reset the order", "Đặt lại thứ tự")).toBeEnabled();
      const nav = within(screen.getByLabelText(words(locale, "Main navigation", "Điều hướng chính")));
      expect(nav.getAllByRole("button").map((item) => textOf(item))[1]).toBe(words(locale, "Usage", "Mức dùng"));
    });
    const { change } = await draw(page);
    await fireEvent.press(screen.getByRole("button", { name: "Move Chats up" }));
    expect(change).toHaveBeenCalledWith({ tabs: ["feed", "chats", "agents", ...DEFAULT_TABS.slice(3)] });
  });
});

describe("app-feed-cards", () => {
  const page = <FeedPage onBack={noop} />;
  const cards = (feedCards: AppPrefs["feedCards"]) => at({ page: "feed", detail: page, prefs: { feedCards } });

  it("app-feed-cards ready", async () => {
    await inEveryWay(at({ page: "feed", detail: page }), ({ locale }) => {
      expect(screen.getAllByRole("switch").every((item) => item.props.accessibilityState?.checked ?? item.props.value)).toBe(true);
      expect(button(locale, "Reset the cards", "Đặt lại các thẻ")).toBeDisabled();
    });
  });

  it("app-feed-cards empty", async () => {
    await inEveryWay(cards(DEFAULT_FEED_CARDS.map((card) => ({ ...card, shown: false }))), ({ locale }) => {
      shows(locale, "Every card is off. The Feed only offers to choose cards.", "Mọi thẻ đều tắt. Bảng tin chỉ còn nút chọn thẻ.");
    });
  });

  it("app-feed-cards large", async () => {
    await inEveryWay(at({ page: "feed", detail: page, prefs: { textSize: "largest" } }), () => expect(screen.getAllByRole("switch")).toHaveLength(6));
  });

  it("app-feed-cards changed", async () => {
    const other = [...DEFAULT_FEED_CARDS.slice(2), ...DEFAULT_FEED_CARDS.slice(0, 2)].map((card) => ({ ...card, shown: card.id !== "computers" }));
    await inEveryWay(cards(other), ({ locale }) => expect(button(locale, "Reset the cards", "Đặt lại các thẻ")).toBeEnabled());
    const { change } = await draw(page);
    await fireEvent.press(screen.getByRole("switch", { name: /Alerts/ }));
    expect(change).toHaveBeenCalledWith({ feedCards: DEFAULT_FEED_CARDS.map((card) => (card.id === "alerts" ? { ...card, shown: false } : card)) });
  });
});

it("shows the list beside Appearance on a landscape tablet, whose page has no way back of its own", async () => {
  await inEveryWay(at(), ({ locale }) => {
    expect(screen.getAllByRole("header", { name: words(locale, "Appearance", "Giao diện") }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: words(locale, "Back to Settings", "Về Cài đặt") })).toBeNull();
  }, { widths: [LANDSCAPE], data: SAMPLES });
});

it("knows its pages by their address, and the tabs of the web", () => {
  expect(Object.keys(SETTINGS_PAGES).map(settingsPageOf)).toEqual(Object.keys(SETTINGS_PAGES));
  expect([undefined, "", "harnesses", "toString"].map(settingsPageOf)).toEqual([null, null, null, null]);
  expect(["general", "theme", "language", "examples", "harnesses", "toString", undefined].map(pageOfTab)).toEqual(["about", "appearance", "appearance", "example-fund", null, null, null]);
});
