import { screen, within } from "@testing-library/react-native";
import { apiError } from "../../../design/contract/common";
import type { ChatList } from "../../../design/contract/chatList";
import type { ScreenState } from "../../../design/contract/common";
import { ListDetail, PaneHint, PaneProvider, Text, useDevice } from "../../../design/primitives";
import { noop } from "../../../design/primitives/__tests__/harness";
import { COMPUTERS, Frame, LANDSCAPE, NOW_ISO, PHONE, WORKSTATION, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { ChatsView } from "../ChatsView";
import { chatsReducer, initialChatsUi, type ChatsAction } from "../chats";
import { EMPTY_CHATS, LARGE_CHATS, OLDER_CHATS, ONE_COMPUTER, QUIET_CHATS, READY_CHATS, chat, listOf } from "./entries";

// One test for each state of the Chats list in the design: alone on a phone, beside the open chat on a tablet, in English
// and in Vietnamese.

const failure = apiError("NETWORK", "The computer did not answer.", { retryable: true, command: "chat sessions list" }).view;
const full = (list: ChatList) => fullState(list, NOW_ISO);

interface Draw {
  state: ScreenState<ChatList>;
  /** What the person did. */
  did?: ChatsAction[];
  news?: string;
  current?: string;
  computers?: typeof COMPUTERS;
}

function Picture({ state, did = [], news, current, computers = COMPUTERS }: Draw) {
  const { widthClass } = useDevice();
  return (
    <ListDetail
      widthClass={widthClass}
      list={
        <PaneProvider focused={current === undefined}>
          <ChatsView state={state} ui={did.reduce(chatsReducer, initialChatsUi)} computers={computers} current={current} news={news} onUi={noop} onRetry={noop} onOpen={noop} onNew={noop} />
        </PaneProvider>
      }
      detail={current === undefined ? undefined : <Text>{`The chat ${current}`}</Text>}
      placeholder={<PaneHint icon="message" title="Choose a chat">It opens here, beside the list.</PaneHint>}
    />
  );
}

const inWays = (draw: Draw, check: (way: Way & { t: (en: string, vi: string) => string }) => void) =>
  inEveryWay(
    <Frame address="/chat">
      <Picture {...draw} />
    </Frame>,
    (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }),
    { data: [draw.state.data, WORKSTATION, draw.current ? `The chat ${draw.current}` : ""] },
  );

const rowsOf = (label: string) => within(screen.getByLabelText(label)).getAllByRole("button");
const rowsAll = () => screen.getAllByLabelText(/./).filter((node) => node.props.accessibilityRole === "list").flatMap((list) => within(list).getAllByRole("button"));
const rowOf = (title: string) => textOf(rowsAll().find((row) => textOf(row).includes(title))!);

describe("chats", () => {
  it("chats ready", async () => {
    await inWays({ state: full(READY_CHATS) }, ({ width, t }) => {
      expect(rowsOf(t("Active now", "Đang hoạt động"))).toHaveLength(4);
      expect(rowsOf(t("Today", "Hôm nay"))).toHaveLength(1);
      expect(rowsOf(t("Earlier", "Trước đó"))).toHaveLength(3);
      const first = rowOf("Morning check");
      expect(first).toContain(t("Asks for your approval", "Đang xin bạn duyệt"));
      expect(first).toContain("Researcher");
      expect(first).toContain("workstation");
      expect(first).toContain(t("40 min", "40 phút"));
      expect(rowOf("What is slippage")).toContain(t("Plain chat", "Chat thường"));
      expect(screen.getByText(t("office-server did not answer. Its chats are not in this list.", "office-server không trả lời. Chat của máy này không có trong danh sách."))).toBeTruthy();
      // A tablet says what the empty side is for.
      expect(screen.queryByText(t("Choose a chat", "Chọn một chat")) !== null).toBe(width !== PHONE);
    });
  });

  it("chats loading", async () => {
    await inWays({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the chats", "Đang tải chat"))).toBeTruthy();
      expect(screen.queryByText(t("No chats yet", "Chưa có chat nào"))).toBeNull();
      expect(screen.getByRole("button", { name: t("New chat", "Chat mới") })).toBeTruthy();
    });
  });

  it("chats empty", async () => {
    await inWays({ state: emptyState(EMPTY_CHATS, NOW_ISO) }, ({ t }) => {
      expect(screen.getByText(t("No chats yet", "Chưa có chat nào"))).toBeTruthy();
      expect(screen.getAllByRole("button", { name: t("New chat", "Chat mới") })).toHaveLength(2);
    });
  });

  it("chats error", async () => {
    await inWays({ state: errorState<ChatList>(failure) }, ({ t }) => {
      expect(screen.getByText(t("The chats did not load", "Không tải được chat"))).toBeTruthy();
      expect(screen.getByText(t("The computer did not answer.", "Máy tính không trả lời."))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Try again", "Thử lại") })).toBeTruthy();
    });
  });

  it("chats slow", async () => {
    await inWays({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    });
  });

  it("chats large", async () => {
    await inWays({ state: full(LARGE_CHATS) }, ({ t }) => {
      expect(screen.getAllByRole("button", { name: /mom_20 \d{3}/ })).toHaveLength(50);
      expect(screen.getByText(t("Showing 50 of 100 chats", "Đang hiện 50/100 chat"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Show 50 more", "Xem thêm 50") })).toBeTruthy();
    });
  });

  it("chats realtime", async () => {
    const asks = listOf([...READY_CHATS.items.filter(({ id }) => id !== "s_home"), chat("s_home", "Home", 0, { state: "waiting", line: "Asks for your approval" })]);
    await inWays({ state: full(asks), news: "Home waits for you." }, ({ t }) => {
      const news = screen.getByText(t("Home waits for you.", "Trang chủ đang chờ bạn."));
      expect(news.props.accessibilityLiveRegion).toBe("polite");
      expect(textOf(rowsOf(t("Active now", "Đang hoạt động"))[0]!)).toContain(t("Home", "Trang chủ"));
    });
  });

  it("chats quiet", async () => {
    await inWays({ state: full(QUIET_CHATS) }, ({ t }) => {
      expect(screen.queryByLabelText(t("Active now", "Đang hoạt động"))).toBeNull();
      expect(rowOf("Morning brief")).toContain(t("Done", "Xong"));
    });
  });

  it("chats one-computer", async () => {
    await inWays({ state: full(ONE_COMPUTER), computers: [WORKSTATION] }, () => {
      expect(rowOf("Morning check")).not.toContain("workstation");
      expect(rowOf("Morning check")).toContain("Researcher");
    });
  });

  it("chats stale", async () => {
    await inWays({ state: errorState(failure, full(READY_CHATS)) }, ({ t }) => {
      expect(screen.getByText(t("The chats could not be refreshed", "Không làm mới được chat"))).toBeTruthy();
      expect(rowOf("Morning check")).toBeTruthy();
    });
  });

  it("chats filter-sheet", async () => {
    await inWays({ state: full(READY_CHATS), did: [{ type: "sheet", open: true }] }, ({ t }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(sheet.getByRole("header").props.children).toBe(t("Filter chats", "Lọc chat"));
      expect(sheet.getByText(t("All computers", "Mọi máy tính"))).toBeTruthy();
      expect(sheet.getByText(t("All chats", "Tất cả chat"))).toBeTruthy();
    });
  });

  it("chats filtered", async () => {
    await inWays({ state: full(READY_CHATS), did: [{ type: "computer", id: "c_laptop" }] }, ({ t }) => {
      expect(screen.getByText(t("1 of 8 chats", "1 trên 8 chat"))).toBeTruthy();
      expect(screen.getByRole("button", { name: /Sample of five/ })).toBeTruthy();
      expect(screen.queryByRole("button", { name: /Morning check/ })).toBeNull();
      expect(screen.getByRole("button", { name: t("Clear filters", "Bỏ lọc") })).toBeTruthy();
    });
  });

  it("chats waiting-only", async () => {
    await inWays({ state: full(READY_CHATS), did: [{ type: "show", value: "waiting" }] }, ({ t }) => {
      expect(rowsOf(t("Active now", "Đang hoạt động"))).toHaveLength(2);
      expect(screen.getByText(t("2 of 8 chats", "2 trên 8 chat"))).toBeTruthy();
    });
  });

  it("chats no-match", async () => {
    await inWays({ state: full(READY_CHATS), did: [{ type: "query", value: "zzz" }] }, ({ t }) => {
      expect(screen.getByText(t("No chat matches", "Không có chat nào khớp"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Clear filters", "Bỏ lọc") })).toBeTruthy();
    });
  });

  it("chats open", async () => {
    await inWays({ state: full(READY_CHATS), current: "s_home" }, ({ width }) => {
      expect(screen.getByText("The chat s_home")).toBeTruthy();
      // The chat covers the list on a phone and stands beside it on a tablet, with its row marked.
      expect(screen.queryAllByRole("button", { name: /Home|Trang chủ/, selected: true })).toHaveLength(width === LANDSCAPE ? 1 : 0);
    });
  });
});

describe("chats of a computer with an older vth", () => {
  it("shows title, agent and time, and offers no filter on a state it cannot know", async () => {
    await inWays({ state: full(OLDER_CHATS), computers: [WORKSTATION], did: [{ type: "show", value: "waiting" }] }, ({ t }) => {
      expect(screen.queryByLabelText(t("Active now", "Đang hoạt động"))).toBeNull();
      expect(rowOf("Morning check")).toContain("Researcher");
      expect(rowOf("Morning check")).not.toContain(t("Done", "Xong"));
      expect(screen.getAllByRole("button", { name: /Morning|February|Home|Trang chủ|Walk|Dataset|slippage/ })).toHaveLength(7);
      expect(screen.queryByRole("button", { name: t("Filter chats", "Lọc chat") })).toBeNull();
    });
  });
});
