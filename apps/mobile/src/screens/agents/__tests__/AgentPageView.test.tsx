import { screen } from "@testing-library/react-native";
import { PHONE, TABLET, ago } from "../../shared/__tests__/states";
import { initialAgentUi } from "../AgentPageView";
import type { AgentPageData } from "../page";
import { PAGE, SCOUT, button, failed, full, loadingState, noButton, pageWays, rowsIn } from "./pictures";

// One test for each state of an agent's page in the design, on a phone and on a tablet, in English and in Vietnamese.

const withAgent = (part: Partial<typeof SCOUT>): AgentPageData => ({ ...PAGE, agent: { ...SCOUT, ...part } });
const LARGE: AgentPageData = { ...PAGE, chats: Array.from({ length: 50 }, (_, at) => ({ id: `s_${at}`, title: `mom_20 ${at}`, home: false, updated_at: ago(at * 30), message_count: at, schedule_id: null, working: false })) };

describe("agent-page", () => {
  it("agent-page ready", async () => {
    await pageWays({}, ({ t, width }) => {
      expect(screen.getByText("Finds ideas for new alphas.")).toBeTruthy();
      expect(screen.getByText(t("Research · Works for Chief of staff", "Nghiên cứu · Làm việc cho Chief of staff"))).toBeTruthy();
      expect(button(new RegExp(`^${t("New chat", "Chat mới")}`))).toBeTruthy();
      expect(rowsIn(t("Needs you", "Cần bạn"))).toEqual([expect.stringContaining("Archive 14 finished jobs")]);
      expect(rowsIn(t("Chats", "Chat"))).toHaveLength(3);
      expect(rowsIn(t("Chats", "Chat"))[1]).toContain(t("Scheduled", "Theo lịch"));
      // A tablet has the list beside the page, so the page has no way back of its own.
      expect(screen.queryByText(t("Choose an agent", "Chọn một agent"))).toBeNull();
      expect(noButton(t("New agent", "Agent mới")) !== null).toBe(width >= TABLET);
    });
  });
  it("agent-page loading", async () => {
    await pageWays({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the agent", "Đang tải agent"))).toBeTruthy();
    });
  });
  it("agent-page empty", async () => {
    await pageWays({ state: full({ ...PAGE, chats: [], needs: [] }), created: true }, ({ t }) => {
      expect(screen.getByText(t("No chats yet. Start one with New chat.", "Chưa có chat nào. Bắt đầu bằng Chat mới."))).toBeTruthy();
      expect(screen.getByText(t("Scout is ready", "Scout đã sẵn sàng"))).toBeTruthy();
      // No Home, so there is nothing to renew.
      expect(noButton(t("Agent actions", "Thao tác với agent"))).toBeNull();
    });
  });
  it("agent-page error", async () => {
    await pageWays({ state: failed() }, ({ t }) => {
      expect(screen.getByText(t("The agent did not load", "Không tải được agent"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });
  it("agent-page slow", async () => {
    await pageWays({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    });
  });
  it("agent-page large", async () => {
    await pageWays({ state: full(LARGE) }, ({ t }) => {
      expect(rowsIn(t("Chats", "Chat"))).toHaveLength(50);
    });
  });
  it("agent-page realtime", async () => {
    const live = { ...withAgent({ status: "replying" }), chats: PAGE.chats.map((chat) => ({ ...chat, working: chat.id === "s_idea" })) };
    await pageWays({ state: full(live) }, ({ t }) => {
      expect(screen.getAllByText(t("Replying", "Đang trả lời")).length).toBeGreaterThan(0);
      expect(screen.getByRole("button", { name: new RegExp(`Ideas for Friday.*${t("Working", "Đang chạy")}`) })).toBeTruthy();
    });
  });
  it("agent-page off", async () => {
    await pageWays({ state: full(withAgent({ enabled: false, status: "off" })) }, ({ t }) => {
      expect(screen.getByText(t("Scout is off", "Scout đang tắt"))).toBeTruthy();
      expect(button(t("Turn on", "Bật"))).toBeTruthy();
      expect(noButton(new RegExp(`^${t("New chat", "Chat mới")}`))).toBeNull();
    });
  });
  it("agent-page paused", async () => {
    await pageWays({ state: full(withAgent({ status: "paused" })) }, ({ t }) => {
      expect(screen.getAllByText(t("Paused", "Đã tạm dừng")).length).toBeGreaterThan(0);
      expect(button(new RegExp(`^${t("New chat", "Chat mới")}`))).toBeTruthy();
    });
  });

  it("agent-page renew: the question names the agent", async () => {
    const renew = { kind: "renew", home: "s_home", agent: { id: "scout", name: "Scout" }, unconfirmed: false, sending: false, refusal: null } as const;
    await pageWays({ ui: { ...initialAgentUi, renew } }, ({ t, width }) => {
      expect(screen.getByText(t("Renew the Home session of Scout?", "Làm mới Chat chính của Scout?"))).toBeTruthy();
      expect(width).toBeGreaterThanOrEqual(PHONE);
    });
  });
});
