import { fireEvent, screen, within } from "@testing-library/react-native";
import { DEFAULT_FEED_CARDS, type FeedCardId } from "../../../design/contract/appPrefs";
import type { AgentsView } from "../../../design/contract/agents";
import type { Alert, AlertsList } from "../../../design/contract/alerts";
import type { ChatList } from "../../../design/contract/chatList";
import { apiError } from "../../../design/contract/common";
import type { LiveAccount } from "../../../design/contract/overview";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { CHIEF, EMPTY_CHATS, LARGE_CHATS, OLDER_CHATS, ONE_COMPUTER, QUIET_CHATS, READY_AGENTS, agent, chat, listOf } from "../../chats/__tests__/entries";
import { LANDSCAPE, NOW_ISO, PHONE, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { errorState, fullState, loadingState } from "../../shared/state";
import { wordsOf } from "../../activity/activity";
import { ALERTS } from "../../activity/__tests__/pictures";
import type { FeedData } from "../feed";
import { ACCOUNTS, FeedPicture, READY_ALERTS, alert, alertsOf, haltAfter, type FeedPictureProps } from "./feedParts";

// One test for each state of the Feed in the design, on a phone and on a landscape tablet, in English and in Vietnamese.

const failure = apiError("NETWORK", "The computer did not answer.", { retryable: true, command: "chat sessions list" }).view;
const lost = apiError("TIMEOUT", "The connection to the PC was lost.", { retryable: true, command: "connectors halt" }).view;
const full = <T,>(data: T) => fullState(data, NOW_ISO);
const TRADING = "binance:main";

const CARDS: Record<FeedCardId, [string, string]> = {
  waiting: ["Waiting for you", "Đang chờ bạn"],
  alerts: ["Alerts", "Cảnh báo"],
  live: ["Live accounts", "Tài khoản live"],
  agents: ["Agents", "Agent"],
  chats: ["Active chats", "Chat đang chạy"],
  computers: ["Computers", "Máy tính"],
};
const DEFAULT = DEFAULT_FEED_CARDS.map(({ id }) => id);

const inWays = (props: FeedPictureProps, check: (way: Way & { t: (en: string, vi: string) => string; card: (id: FeedCardId) => string }) => void | Promise<void>) =>
  inEveryWay(
    <FeedPicture {...props} />,
    (way) => {
      const t = (en: string, vi: string) => (way.locale === "vi" ? vi : en);
      return check({ ...way, t, card: (id) => t(...CARDS[id]) });
    },
    { data: [props.data, ONE_COMPUTER, READY_AGENTS, READY_ALERTS, ACCOUNTS, props.start?.query] },
  );

/** The cards that are drawn, in the order they are read. */
const cards = (way: { card: (id: FeedCardId) => string }): string[] => {
  const names = DEFAULT.map(way.card);
  return screen.getAllByRole("header").map((node) => String([node.props.children].flat()[0])).filter((name) => names.includes(name));
};
const rowsOf = (label: string) => within(screen.getByLabelText(label));

describe("feed", () => {
  it("feed ready", async () => {
    await inWays({}, (way) => {
      const { t, card } = way;
      expect(screen.getByRole("header", { name: t("Feed", "Bảng tin") })).toBeTruthy();
      expect(cards(way)).toEqual(DEFAULT.map(card));
      const needs = rowsOf(card("waiting")).getAllByRole("button");
      expect(needs).toHaveLength(2);
      expect(textOf(needs[0]!)).toContain(t("Asks for your approval", "Đang xin bạn duyệt"));
      expect(textOf(needs[0]!)).toContain("Morning check");
      expect(rowsOf(card("alerts")).getAllByRole("button")).toHaveLength(3);
      expect(rowsOf(card("agents")).getAllByRole("button")).toHaveLength(3);
      expect(rowsOf(card("chats")).getAllByRole("button")).toHaveLength(2);
      expect(rowsOf(card("computers")).getAllByRole("button")).toHaveLength(3);
      // The one that trades is first, and the halted one offers no Halt.
      expect(rowsOf(card("live")).getAllByRole("button").map((button) => button.props.accessibilityLabel)).toEqual(["Halt binance:main", "Halt fake:main"]);
      expect(screen.getByRole("button", { name: t("Search or start new", "Tìm hoặc tạo mới") })).toBeTruthy();
    });
  });

  it("feed loading", async () => {
    await inWays({ data: { chats: loadingState<ChatList>(), agents: loadingState<AgentsView>(), alerts: loadingState<AlertsList>(), live: loadingState<LiveAccount[]>() } }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading what waits for you", "Đang tải những gì đang chờ bạn"))).toBeTruthy();
      expect(screen.getByLabelText(t("Loading the accounts", "Đang tải danh sách tài khoản"))).toBeTruthy();
      expect(screen.queryByText(t("Nothing waits for you.", "Không có gì đang chờ bạn."))).toBeNull();
    });
  });

  it("feed empty", async () => {
    await inWays({ data: { chats: full(EMPTY_CHATS), agents: full({ items: [CHIEF] }), alerts: full(alertsOf([])), live: full([]) } }, (way) => {
      const { t, card } = way;
      expect(screen.getByText(t("Nothing has happened yet", "Chưa có gì xảy ra"))).toBeTruthy();
      expect(screen.getByText(t("Ask your Chief of staff something. What needs you shows here.", "Hãy hỏi Chief of staff một điều. Việc cần đến bạn sẽ hiện ở đây."))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("New chat", "Chat mới") })).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Build your team", "Xây dựng đội của bạn") })).toBeTruthy();
      expect(cards(way)).toEqual([card("agents"), card("computers")]);
    });
  });

  it("feed error", async () => {
    await inWays({ data: { chats: errorState<ChatList>(failure), agents: errorState<AgentsView>(failure), alerts: errorState<AlertsList>(failure), live: errorState<LiveAccount[]>(failure) } }, (way) => {
      const { t, card } = way;
      expect(screen.getAllByText(t("Try again", "Thử lại"))).toHaveLength(1);
      expect(screen.getByText(t("The Feed did not load", "Không tải được Bảng tin"))).toBeTruthy();
      expect(cards(way)).toEqual([card("computers")]);
    });
  });

  it("feed slow", async () => {
    await inWays({ data: { chats: loadingState<ChatList>(true), agents: loadingState<AgentsView>(true), alerts: loadingState<AlertsList>(true), live: loadingState<LiveAccount[]>(true) } }, ({ t }) => {
      expect(screen.getAllByText(t("Still working...", "Vẫn đang xử lý...")).length).toBeGreaterThan(0);
    });
  });

  it("feed large", async () => {
    const many: Partial<FeedData> = {
      chats: full(LARGE_CHATS),
      agents: full({ items: Array.from({ length: 40 }, (_, at) => agent(`a_${at}`, `Researcher ${at}`)) }),
      alerts: full(alertsOf([alert("al_9", "mom_20", 1), alert("al_8", "mom_21", 2), alert("al_7", "mom_22", 3)], 128)),
      live: full(Array.from({ length: 24 }, (_, at): LiveAccount => ({ key: `binance:sub-${at}`, environment: "LIVE", status: "live" }))),
    };
    await inWays({ data: many }, ({ card }) => {
      for (const id of ["waiting", "alerts", "live", "agents", "chats"] as const) {
        expect(rowsOf(card(id)).getAllByRole("button")).toHaveLength(3);
      }
      for (const count of ["10", "128", "24", "40", "20"]) {
        expect(screen.getAllByText(new RegExp(`(^|\\s)${count}$`)).length).toBeGreaterThan(0);
      }
    });
  });

  it("feed realtime", async () => {
    const asks = listOf([...ONE_COMPUTER.items.filter(({ id }) => id !== "s_home"), chat("s_home", "Home", 0, { state: "waiting", line: "Asks for your approval" })]);
    await inWays({ data: { chats: full(asks), alerts: full(alertsOf([alert("al_4", "rev_6", 0), ...READY_ALERTS.items], 8)) } }, ({ card, t }) => {
      expect(textOf(rowsOf(card("waiting")).getAllByRole("button")[0]!)).toContain(t("Home", "Trang chủ"));
      expect(rowsOf(card("chats")).getAllByRole("button")).toHaveLength(1);
      expect(textOf(rowsOf(card("alerts")).getAllByRole("button")[0]!)).toContain("rev_6");
    });
  });

  it("feed quiet", async () => {
    await inWays({ data: { chats: full(QUIET_CHATS), alerts: full(alertsOf([])) } }, (way) => {
      const { t, card } = way;
      expect(screen.getByText(t("Nothing waits for you.", "Không có gì đang chờ bạn."))).toBeTruthy();
      expect(screen.getByText(t("No new alerts.", "Không có cảnh báo mới."))).toBeTruthy();
      expect(screen.getByText(t("No chat is working now.", "Không có chat nào đang chạy."))).toBeTruthy();
      expect(cards(way)).toEqual(DEFAULT.map(card));
    });
  });

  it("feed card-error", async () => {
    await inWays({ data: { alerts: errorState<AlertsList>(failure) } }, ({ t, card }) => {
      expect(screen.getAllByText(t("Try again", "Thử lại"))).toHaveLength(1);
      expect(screen.getByText(t("The alerts did not load", "Không tải được cảnh báo"))).toBeTruthy();
      expect(rowsOf(card("waiting")).getAllByRole("button")).toHaveLength(2);
    });
  });

  it("feed halt-confirm", async () => {
    await inWays({ halt: haltAfter([{ type: "ask", key: TRADING }]) }, ({ t }) => {
      expect(screen.getByText(t("Halt binance:main?", "Halt binance:main?"))).toBeTruthy();
      expect(screen.getByText(new RegExp(t("real money", "tiền thật")))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Cancel", "Hủy") })).toBeTruthy();
    });
  });

  it("feed halting", async () => {
    await inWays({ halt: haltAfter([{ type: "ask", key: TRADING }, { type: "send" }]) }, ({ t }) => {
      expect(screen.getByRole("button", { name: t("Cancel", "Hủy") })).toBeDisabled();
      expect(screen.getByText(t("Halting...", "Đang Halt..."))).toBeTruthy();
    });
  });

  it("feed halt-failed", async () => {
    await inWays({ halt: haltAfter([{ type: "ask", key: TRADING }, { type: "send" }, { type: "failed", error: lost }]) }, ({ t }) => {
      expect(screen.getByText(t("The halt of binance:main is not confirmed", "Chưa xác nhận được Halt của binance:main"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Try again", "Thử lại") })).toBeTruthy();
    });
  });

  it("feed halted", async () => {
    const live = full(ACCOUNTS.map((account) => (account.key === TRADING ? { ...account, status: "halted" as const } : account)));
    await inWays({ data: { live }, halt: haltAfter([], TRADING) }, ({ t, card }) => {
      expect(screen.getByText(t("binance:main is halted", "binance:main đã Halt"))).toBeTruthy();
      expect(rowsOf(card("live")).getAllByRole("button").map((button) => button.props.accessibilityLabel)).toEqual(["Halt fake:main"]);
      expect(screen.getByRole("button", { name: t("Dismiss", "Bỏ qua") })).toBeTruthy();
    });
  });

  it("feed cards-changed", async () => {
    const feedCards = (["chats", "waiting", "live", "alerts", "agents", "computers"] as const).map((id, at) => ({ id, shown: at < 3 }));
    await inWays({ prefs: { feedCards } }, (way) => {
      expect(cards(way)).toEqual([way.card("chats"), way.card("waiting"), way.card("live")]);
    });
  });

  it("feed cards-hidden", async () => {
    await inWays({ prefs: { feedCards: DEFAULT.map((id) => ({ id, shown: false })) } }, (way) => {
      const { t } = way;
      expect(cards(way)).toEqual([]);
      expect(screen.getByText(t("Every card is hidden", "Mọi thẻ đều đang ẩn"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Choose cards", "Chọn thẻ") })).toBeTruthy();
    });
  });

  it("feed start", async () => {
    await inWays({ start: { query: "", typing: false } }, ({ t }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(within(sheet.getByLabelText(t("Start new", "Tạo mới"))).getAllByRole("button")).toHaveLength(3);
      expect(sheet.getByText(t("New agent", "Agent mới"))).toBeTruthy();
      expect(sheet.getByText(t("Pair a computer", "Ghép nối máy tính"))).toBeTruthy();
      expect(within(sheet.getByLabelText(t("Recent chats", "Chat gần đây"))).getAllByRole("button")).toHaveLength(3);
    });
  });

  it("feed start-search", async () => {
    await inWays({ start: { query: "re", typing: true } }, ({ t }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(sheet.getByText(t('New chat with "re"', 'Chat mới với "re"'))).toBeTruthy();
      expect(within(sheet.getByLabelText(t("Agents", "Agent"))).getByRole("button", { name: /Researcher/ })).toBeTruthy();
      expect(within(sheet.getByLabelText(t("Chats", "Chat"))).getAllByRole("button").length).toBeGreaterThan(0);
    });
  });

  it("feed start-none", async () => {
    await inWays({ start: { query: "Plan the week", typing: true } }, ({ t }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(sheet.getByText(t("No chat or agent matches.", "Không có chat hay agent nào khớp."))).toBeTruthy();
      expect(sheet.getAllByRole("button", { name: /Plan the week/ })).toHaveLength(1);
    });
  });
});

describe("the Feed of a computer with an older vth", () => {
  it("leaves out what waits and what is active, and keeps the rest", async () => {
    await inWays({ data: { chats: full(OLDER_CHATS), agents: full({ items: READY_AGENTS.items.map((one) => ({ ...one, avatar: null, status: "idle" as const })) }) } }, (way) => {
      expect(cards(way)).toEqual((["alerts", "live", "agents", "computers"] as const).map(way.card));
    });
  });

  it("leaves out the alerts when the computer has no such command, and still knows a first day", async () => {
    const forbidden = errorState<AlertsList>(apiError("FORBIDDEN_COMMAND", "Not allowed.", { command: "alerts list" }).view);
    await inWays({ data: { alerts: forbidden } }, (way) => expect(cards(way)).not.toContain(way.card("alerts")));
    await inWays({ data: { chats: full(EMPTY_CHATS), agents: full({ items: [CHIEF] }), alerts: forbidden, live: full([]) } }, ({ t }) => {
      expect(screen.getByText(t("Nothing has happened yet", "Chưa có gì xảy ra"))).toBeTruthy();
    });
  });
});

describe("the rows of the Feed", () => {
  const draw = async (props: FeedPictureProps = {}, width = PHONE) => {
    setWidth(width);
    await renderIn(<FeedPicture {...props} />);
  };
  afterEach(() => setWidth(PHONE));

  it("names an account with its state and whether it is Sandbox or Live", async () => {
    await draw();
    const names = ACCOUNTS.map(({ key }) => {
      let row = screen.getByText(key) as ReturnType<typeof screen.getByText> | null;
      while (row && !row.props.accessible) {
        row = row.parent as typeof row;
      }
      return textOf(row!);
    });
    expect(names[0]).toMatch(/binance-sandbox:main.*Halted.*Sandbox/);
    expect(names[1]).toMatch(/fake:main.*Ready.*Sandbox/);
    expect(names[2]).toMatch(/binance:main.*Trading enabled.*Live/);
  });

  it("leads to all of each part, to Settings, and to what a row is about", async () => {
    const onGo = jest.fn();
    const onChat = jest.fn();
    const onAgent = jest.fn();
    await draw({ handlers: { onGo, onChat, onAgent } });
    for (const name of ["See all that waits for you", "See all alerts", "See all live accounts", "See all agents", "See all chats", "See all computers", "Settings"]) {
      await fireEvent.press(screen.getAllByRole("button", { name }).at(-1)!);
    }
    await fireEvent.press(rowsOf("Alerts").getAllByRole("button")[0]!);
    expect(onGo.mock.calls.flat()).toEqual(["/chat?show=waiting", "/activity", "/live", "/agents", "/chat", "/computers", "/settings", "/activity?alert=al_3"]);
    await fireEvent.press(rowsOf("Waiting for you").getAllByRole("button")[0]!);
    expect(onChat).toHaveBeenCalledWith(expect.objectContaining({ id: "s_archive" }));
    await fireEvent.press(rowsOf("Agents").getByRole("button", { name: /Backtester/ }));
    expect(onAgent).toHaveBeenCalledWith("tester");
  });

  it.each(Object.entries(ALERTS))("says the alert %s as Activity does, and opens it there", async (_name, told) => {
    const onGo = jest.fn();
    const { title: subject, id, kind, message, link, details, severity } = told;
    await draw({ data: { alerts: full(alertsOf([alert(id, subject, 1, { kind, message, link, severity, details: details as Alert["details"] })])) }, handlers: { onGo } });
    expect(rowsOf("Alerts").getByText(wordsOf(told).text!)).toBeTruthy();
    await fireEvent.press(rowsOf("Alerts").getAllByRole("button")[0]!);
    expect(onGo).toHaveBeenCalledWith(`/activity?alert=${id}`);
  });

  it("reads down and then across on a landscape tablet", async () => {
    await draw({}, LANDSCAPE);
    expect(cards({ card: (id) => CARDS[id][0] })).toEqual(DEFAULT.map((id) => CARDS[id][0]));
  });
});
