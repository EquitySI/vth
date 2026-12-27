import { screen } from "@testing-library/react-native";
import type { ActivityItem, ActivityList } from "../../../design/contract/activity";
import { ApiError, type ScreenState } from "../../../design/contract/common";
import { translate } from "../../../design/i18n";
import { noop } from "../../../design/primitives/__tests__/harness";
import { useBeside } from "../../shared/BesideList";
import { Frame, NOW_ISO, ago, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { ActivityDetail } from "../ActivityDetail";
import { ActivityView, type ActivityViewProps } from "../ActivityView";
import { needsYou, withRead } from "../activity";
import { ALERTS, EVENTS, HALTED, QUESTION, READY, RUN_FAILED, event, listOf } from "./pictures";

// One test for each state of Activity in the design, on a phone and on a tablet on its side, in English and in Vietnamese.

const full = (list: ActivityList): ScreenState<ActivityList> => fullState(list, NOW_ISO);
const failure = new ApiError({ code: "NETWORK", message: "The computer did not answer.", problems: [], retryable: true, command: null }).view;
type Check = (way: Way & { t: (en: string, vi: string) => string }) => void | Promise<void>;

function ways(state: ScreenState<ActivityList>, props: Partial<ActivityViewProps>, check: Check) {
  return inEveryWay(
    <Frame address="/activity">
      <ActivityView state={state} filter="all" open={null} fresh={new Set()} pages={0} refusal={null} onRetry={noop} onFilter={noop} onOpen={noop} onReadAll={noop} onMore={noop} onDismiss={noop} {...props} />
    </Frame>,
    (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }),
    { data: [state.data] },
  );
}

function Detail({ item }: { item: ActivityItem }) {
  return <ActivityDetail item={item} onBack={useBeside() ? undefined : noop} onOpen={noop} />;
}

/** One is open: opening it made it read. */
const opened = (item: ActivityItem, check: Check) => ways(full(withRead(READY, item.id, true)), { open: item.id, detail: <Detail item={{ ...item, read: true }} /> }, check);

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
const rows = () => screen.getAllByRole("button", { name: /^(Read|Unread|Đã đọc|Chưa đọc)/ }).map(textOf);
const noRows = () => screen.queryAllByRole("button", { name: /^(Read|Unread|Đã đọc|Chưa đọc)/ }).length === 0;
const group = (name: string) => screen.queryByRole("header", { name });

describe("Activity in each of its states", () => {
  test("app-activity ready", () =>
    ways(full(READY), {}, ({ t }) => {
      for (const name of [t("Needs you", "Cần bạn"), t("Today", "Hôm nay"), t("Yesterday", "Hôm qua"), t("Earlier", "Trước đó")]) {
        expect(group(name)).toBeTruthy();
      }
      const waiting = READY.items.filter(needsYou).length;
      expect(screen.getByText(t(`${READY.unread} unread, ${waiting} need you`, `${READY.unread} chưa đọc, ${waiting} cần bạn`))).toBeTruthy();
      expect(rows()).toHaveLength(READY.items.length);
      expect(rows()[0]).toContain(t("Researcher needs your confirmation", "Researcher cần bạn xác nhận"));
      expect(button(t("Mark all read", "Đánh dấu đã đọc hết"))).toBeEnabled();
      expect(rows().join(" ")).not.toMatch(/LIVE_HALTED|BOT_BUSY|connectors order/);
    }));

  test("app-activity loading", () =>
    ways(loadingState<ActivityList>(), {}, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the activity", "Đang tải hoạt động"))).toBeTruthy();
      expect(noButton(t("Mark all read", "Đánh dấu đã đọc hết"))).toBeNull();
    }));

  test("app-activity empty", () =>
    ways(emptyState(listOf([]), NOW_ISO), {}, ({ t }) => {
      expect(screen.getByText(t("Nothing has happened yet", "Chưa có gì xảy ra"))).toBeTruthy();
      expect(screen.queryByRole("radio")).toBeNull();
    }));

  test("app-activity error", () =>
    ways(errorState<ActivityList>(failure), {}, ({ t }) => {
      expect(screen.getByText(t("The activity did not load", "Không tải được hoạt động"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeEnabled();
    }));

  test("app-activity slow", () =>
    ways(loadingState<ActivityList>(true), {}, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    }));

  test("app-activity large", () => {
    const titles = ["a_very_long_alpha_name_without_a_single_space_in_it_that_a_phone_cannot_draw_on_one_line finished", "ألفا الزخم halted", "Researcher of everything that happened over a very long night finished"];
    const items = Array.from({ length: 200 }, (_, at) => event(`ev_${at + 1}`, "finished", titles[at % 3]!, { at: ago(at * 60), read: at > 3 }));
    return ways(full(listOf(items, { total: 246 })), {}, ({ t }) => {
      expect(rows()).toHaveLength(50);
      expect(screen.getByText(t("Showing 50 of 200", "Đang hiện 50/200"))).toBeTruthy();
      expect(button(t("Show 50 more", "Xem thêm 50"))).toBeEnabled();
    });
  });

  test("app-activity realtime", () => {
    const asked = event("ev_40", "confirm", "Risk officer needs your confirmation", { at: NOW_ISO, asks: true, session: "s_risk" });
    const stopped = { ...HALTED, id: "al_1048", title: "okx:main halted", at: ago(1) };
    return ways(full(listOf([asked, stopped, ...READY.items])), { fresh: new Set([asked.id, stopped.id]) }, ({ t }) => {
      expect(rows()[0]).toContain(t("Risk officer needs your confirmation", "Risk officer cần bạn xác nhận"));
      expect(screen.getAllByText(t("New", "Mới"))).toHaveLength(2);
      expect(rows().filter((line) => line.includes(` ${t("New", "Mới")} .`))).toHaveLength(2);
    });
  });

  test("app-activity stale", () =>
    ways(errorState(failure, full(READY)), {}, ({ t }) => {
      expect(screen.getByText(t("Could not refresh. This is the last list.", "Không làm mới được. Đây là danh sách cũ."))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeEnabled();
      expect(rows()).toHaveLength(READY.items.length);
    }));

  test("app-activity unread", () =>
    ways(full(READY), { filter: "unread" }, ({ t }) => {
      expect(screen.getByRole("radio", { name: t("Unread", "Chưa đọc") })).toBeChecked();
      expect(rows()).toHaveLength(READY.unread);
    }));

  // At a large text the three are wider than a phone.
  test("the filters move sideways when they are wider than the page", () =>
    ways(full(READY), {}, ({ t }) => {
      let over = screen.getByLabelText(t("Show", "Hiện")).parent;
      while (over && over.props.horizontal !== true) {
        over = over.parent;
      }
      expect(over).not.toBeNull();
      expect(over!.props.scrollEnabled).not.toBe(false);
    }));

  test("app-activity needs", () =>
    ways(full(READY), { filter: "needs" }, ({ t }) => {
      expect(rows()).toHaveLength(READY.items.filter(needsYou).length);
      expect(group(t("Needs you", "Cần bạn"))).toBeTruthy();
      expect(group(t("Today", "Hôm nay"))).toBeNull();
    }));

  test("app-activity all-read", () =>
    ways(full(listOf(READY.items.map((item) => ({ ...item, read: true })))), { filter: "unread" }, ({ t }) => {
      expect(screen.getByText(t("Everything is read", "Đã đọc hết"))).toBeTruthy();
      expect(noButton(t("Mark all read", "Đánh dấu đã đọc hết"))).toBeNull();
      expect(screen.getByRole("radio", { name: t("All", "Tất cả") })).toBeTruthy();
    }));

  test("app-activity marking", () =>
    ways(full(READY), { marking: true }, ({ t }) => {
      expect(button(new RegExp(`^${t("Mark all read", "Đánh dấu đã đọc hết")}`))).toBeBusy();
    }));

  test("app-activity mark-failed", () =>
    ways(full(READY), { refusal: { title: "It was not marked as read", text: "The computer did not answer." } }, ({ t }) => {
      expect(screen.getByText(t("It was not marked as read", "Chưa đánh dấu là đã đọc"))).toBeTruthy();
      expect(button(t("Dismiss", "Bỏ qua"))).toBeEnabled();
      expect(rows()).toHaveLength(READY.items.length);
    }));

  test("app-activity open-question", () =>
    opened(QUESTION, ({ t, width }) => {
      expect(button(t("Answer in the chat", "Trả lời trong chat"))).toBeEnabled();
      expect(screen.getAllByText(t("Needs you", "Cần bạn")).length).toBeGreaterThan(0);
      expect(screen.getAllByText(t("It asks before it goes on. Its chat says for what.", "Agent hỏi trước khi làm. Xem chat của nó.")).length).toBeGreaterThan(0);
      expect(noRows()).toBe(width < 1100);
    }));

  test("app-activity open-account", () =>
    opened(HALTED, ({ t }) => {
      expect(button(t("Open the account", "Mở tài khoản"))).toBeEnabled();
      expect(screen.getByText(t("Environment", "Môi trường"))).toBeTruthy();
      expect(screen.getAllByText("Live").length).toBeGreaterThan(0);
    }));

  test("app-activity open-pc-only", () =>
    opened(RUN_FAILED, ({ t }) => {
      expect(screen.getByText(t("Open this on the PC", "Mở mục này trên PC"))).toBeTruthy();
      expect(noButton(/^(Open the|Answer|Mở|Trả lời)/)).toBeNull();
      expect(screen.getByText(t("Optimization", "Tối ưu"))).toBeTruthy();
    }));
});

test("an older computer lists its alerts, and the list says where the rest is", () =>
  ways(full(listOf([HALTED], { alertsOnly: true })), {}, ({ t }) => {
    expect(screen.getByText(t("What agents did is in their chats.", "Những gì agent đã làm có trong chat của chúng."))).toBeTruthy();
  }));

test("every kind of an agent's event says in words what it is", () =>
  ways(full(listOf(Object.values(EVENTS))), {}, () => {
    expect(rows()).toHaveLength(6);
  }));

it("the line of a scheduled run that failed for a refused order is Vietnamese with its reason", () => {
  const order = (reason: string) => translate(`'connectors order' of bot scout did not go through in schedule morning. ${reason}`, "vi");
  expect(order("The error is LIVE_HALTED.")).toBe("Yêu cầu giao dịch của bot scout trong lịch morning không thực hiện được. Lỗi: LIVE_HALTED.");
  for (const reason of [
    "It ended in error.",
    "The account is not proved to be a demo account, and an agent trades nothing else.",
    "The account is halted, or demo-only mode refused it.",
    "The account needs a sign-in.",
    "The order breaks a limit of the account or a rule of the venue.",
  ]) {
    expect(order(reason)).toBe(`Yêu cầu giao dịch của bot scout trong lịch morning không thực hiện được. ${translate(reason, "vi")}`);
    expect(translate(reason, "vi")).not.toBe(reason);
  }
});

test("a live session that waits, is back or stopped: only the stop needs the person, and each says its facts", async () => {
  const [waiting, back, stopped] = ["live_session_waiting", "live_session_back", "live_session_stopped"].map((kind) => ALERTS[kind]!);
  expect([waiting, back, stopped].map((item) => needsYou(item!))).toEqual([false, false, true]);
  await ways(full(listOf([waiting!, back!, stopped!])), {}, ({ t }) => {
    expect(screen.getByText(t("3 unread, 1 needs you", "3 chưa đọc, 1 cần bạn"))).toBeTruthy();
    expect(rows().join("\n")).toContain(t("binance-demo:main trades again", "binance-demo:main giao dịch trở lại"));
  });
  await opened(waiting!, ({ t }) => {
    expect(screen.getByText(t("The venue does not answer", "Sàn không trả lời"))).toBeTruthy();
    expect(screen.getByText(t("Newest bar", "Bar mới nhất"))).toBeTruthy();
    expect(screen.queryByText("2026-12-06T09:00:00Z")).toBeNull();
  });
  await opened(stopped!, ({ t }) => {
    expect(screen.getAllByText(t("The account is halted. Resume it on the PC, then start the session again there.", "Tài khoản đang Halt. Mở lại tài khoản trên PC rồi khởi động lại phiên ở đó.")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/LIVE_SESSION|vth/)).toBeNull();
  });
});
