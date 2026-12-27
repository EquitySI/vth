import { screen } from "@testing-library/react-native";
import { noop } from "../../../design/primitives/__tests__/harness";
import { CHIEF, READY_AGENTS, READY_CHATS, agent, chat, listOf } from "../../chats/__tests__/entries";
import { PHONE, textOf } from "../../shared/__tests__/states";
import { TeamView, initialTeamUi, type TeamHandlers, type TeamUi } from "../TeamView";
import { NewAgentSheet } from "../NewAgentSheet";
import { agentsReducer, initialAgentsUi, type AgentsAction } from "../list";
import { blankAgent, fromRole, initialNewAgent, type NewAgentUi } from "../newAgent";
import { rolesOf, type Hire } from "../team";
import { button, failed, full, listWays, loadingState, noButton, rowsIn, HARNESSES, type Check } from "./pictures";
import { TEMPLATES } from "./world";

// One test for each state of the Agents list in the design, on a phone and on a tablet held upright and on its side, in
// English and in Vietnamese.

const did = (...actions: AgentsAction[]) => actions.reduce(agentsReducer, initialAgentsUi);
const LARGE = { items: Array.from({ length: 120 }, (_, at) => agent(`a${at}`, `Agent ${String(at).padStart(3, "0")}`)) };

const TEAM: TeamHandlers = { onRetry: noop, onPicking: noop, onPick: noop, onAsk: noop, onHire: noop, onClose: noop, onBlank: noop };
const ROLES = rolesOf(TEMPLATES, []);
const team = (ui: TeamUi = initialTeamUi) => <TeamView state={full(ROLES)} asked={ROLES.open} ui={ui} handlers={TEAM} />;
const teamWays = (ui: TeamUi | undefined, check: Check) => listWays({ state: full({ items: [CHIEF] }), chats: [], team: team(ui) }, check);

describe("app-agents", () => {
  it("app-agents ready", async () => {
    await listWays({}, ({ t, width }) => {
      const rows = rowsIn(t("Agents", "Agent"));
      expect(rows).toHaveLength(READY_AGENTS.items.length);
      expect(rows.at(-1)).toContain("Risk analyst");
      expect(rows.at(-1)).toContain(t("Off", "Tắt"));
      expect(rows.find((row) => row.includes("Backtester"))).toContain(t("1 working", "1 đang chạy"));
      expect(button(t("New agent", "Agent mới"))).toBeTruthy();
      expect(screen.queryByText(t("Choose an agent", "Chọn một agent")) !== null).toBe(width !== PHONE);
    });
  });

  it("app-agents loading", async () => {
    await listWays({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the agents", "Đang tải agent"))).toBeTruthy();
    });
  });

  it("app-agents empty", async () => {
    await teamWays(undefined, ({ t }) => {
      expect(screen.getByText(t("Build your team", "Xây dựng đội của bạn"))).toBeTruthy();
      expect(button(t("Hire the whole team", "Thuê cả đội"))).toBeTruthy();
      expect(button(t("Start with a blank agent", "Bắt đầu với một agent trống"))).toBeTruthy();
      expect(screen.getByText("Risk manager")).toBeTruthy();
      expect(screen.getByText("An agent cannot place orders yet.")).toBeTruthy();
    });
  });

  it("app-agents error", async () => {
    await listWays({ state: failed() }, ({ t }) => {
      expect(screen.getByText(t("The agents did not load", "Không tải được agent"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });

  it("app-agents slow", async () => {
    await listWays({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    });
  });

  it("app-agents large", async () => {
    await listWays({ state: full(LARGE), chats: [] }, ({ t }) => {
      expect(rowsIn(t("Agents", "Agent"))).toHaveLength(50);
      expect(screen.getByText(t("Showing 50 of 120 agents", "Đang hiện 50 trên 120 agent"))).toBeTruthy();
      expect(button(t("Show 50 more", "Xem thêm 50"))).toBeTruthy();
    });
  });

  it("app-agents realtime", async () => {
    const chats = listOf([...READY_CHATS.items, chat("s_new", "Limits", 0, { state: "waiting", agent: { id: "writer", name: "Writer", avatar: null } })]).items;
    await listWays({ chats }, ({ t }) => {
      const writer = screen.getByRole("button", { name: new RegExp(`Writer.*${t("1 waits for you", "1 đang chờ bạn")}`) });
      expect(rowsIn(t("Agents", "Agent")).slice(0, 4)).toContain(textOf(writer));
    });
  });

  it("app-agents filter-sheet", async () => {
    await listWays({ ui: did({ type: "sheet", open: true }) }, ({ t }) => {
      expect(screen.getAllByText(t("Filter agents", "Lọc agent")).length).toBeGreaterThan(0);
      expect(screen.getByText(t("All agents", "Mọi agent"))).toBeTruthy();
      expect(screen.getByText(t("Working first, then newest", "Đang chạy trước, rồi mới nhất"))).toBeTruthy();
    });
  });

  it("app-agents filtered", async () => {
    await listWays({ ui: did({ type: "show", value: "off" }) }, ({ t }) => {
      expect(rowsIn(t("Agents", "Agent"))).toHaveLength(1);
      expect(screen.getByText(t("1 of 5 agents", "1 trên 5 agent"))).toBeTruthy();
      expect(button(t("Clear filters", "Bỏ lọc"))).toBeTruthy();
    });
  });

  it("app-agents no-match", async () => {
    await listWays({ ui: did({ type: "query", value: "nobody" }) }, ({ t }) => {
      expect(screen.getByText(t("No agent matches", "Không có agent nào khớp"))).toBeTruthy();
      expect(button(t("Clear filters", "Bỏ lọc"))).toBeTruthy();
    });
  });

  it("app-agents open", async () => {
    await listWays({ open: true, state: full({ items: [...READY_AGENTS.items, agent("scout", "Scout")] }) }, ({ t, width }) => {
      expect(screen.getByText("Finds ideas for new alphas.")).toBeTruthy();
      expect(noButton(t("New agent", "Agent mới")) !== null).toBe(width !== PHONE);
      if (width !== PHONE) {
        expect(screen.getByRole("button", { name: /^Scout/, selected: true })).toBeTruthy();
      }
    });
  });

  it("app-agents stale: the last list stays, and says how old it is", async () => {
    await listWays({ state: failed(READY_AGENTS) }, ({ t }) => {
      expect(screen.getByText(t("The agents could not be refreshed", "Không làm mới được danh sách agent"))).toBeTruthy();
      expect(rowsIn(t("Agents", "Agent"))).toHaveLength(5);
    });
  });
});

describe("Build your team", () => {
  const plan = (...states: Hire["state"][]): Hire[] => ROLES.open.map((role, at) => ({ template: role.id, name: role.name, state: states[at] ?? "waiting", text: states[at] === "refused" ? "The computer said no." : null, tap: null, before: [], agent: null }));

  it("asks before it hires", async () => {
    await teamWays({ picked: null, hire: { plan: plan(), phase: "ask" } }, ({ t }) => {
      expect(screen.getByText(t("3 agents will join your team, one after the other. You can change them later.", "3 agent sẽ lần lượt vào đội của bạn. Bạn có thể đổi sau."))).toBeTruthy();
    });
  });
  it("says whose turn it is", async () => {
    await teamWays({ picked: null, hire: { plan: plan("hired", "hiring"), phase: "hiring" } }, ({ t }) => {
      expect(screen.getByText(t("Hiring 2 of 3", "Đang thuê 2/3"))).toBeTruthy();
      expect(screen.getByText(t("Not asked yet", "Chưa gửi yêu cầu"))).toBeTruthy();
    });
  });
  it("names the one that failed", async () => {
    await teamWays({ picked: null, hire: { plan: plan("hired", "refused", "open"), phase: "ended" } }, ({ t }) => {
      expect(screen.getByText(t("Hired 1, 2 failed", "Đã thuê 1, 2 thất bại"))).toBeTruthy();
      expect(screen.getByText("The computer said no.")).toBeTruthy();
      expect(screen.getByText(t("Not confirmed", "Chưa được xác nhận"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });
  it("says that everybody is there", async () => {
    await teamWays({ picked: null, hire: { plan: plan("hired", "hired", "hired"), phase: "ended" } }, ({ t }) => {
      expect(screen.getByText(t("Team hired", "Đã thuê đội"))).toBeTruthy();
      expect(button(t("Open the team", "Mở đội"))).toBeTruthy();
    });
  });
});

describe("New agent", () => {
  const sheet = (ui: NewAgentUi, roles = full(TEMPLATES)) => (
    <NewAgentSheet ui={ui} roles={roles} engines={{ harnesses: HARNESSES, loading: false }} taken={["Scout"]} onUi={noop} onRole={noop} onCreate={noop} onRetryRoles={noop} onClose={noop} />
  );
  const drawn = (element: React.ReactNode, check: Check) => listWays({ state: full({ items: [CHIEF] }), chats: [], team: element }, check);

  it("offers a blank agent and the roles that can be had", async () => {
    await drawn(sheet(initialNewAgent), ({ t }) => {
      expect(rowsIn(t("Start from a role", "Bắt đầu từ một vai"))).toHaveLength(3);
      expect(button(new RegExp(t("Blank agent", "Agent trống")))).toBeTruthy();
    });
  });
  it("still offers a blank agent when the roles did not load", async () => {
    await drawn(sheet(initialNewAgent, failed()), ({ t }) => {
      expect(screen.getByText(t("The roles did not load", "Không tải được các vai"))).toBeTruthy();
      expect(button(new RegExp(t("Blank agent", "Agent trống")))).toBeTruthy();
    });
  });
  it("fills the form from a role", async () => {
    await drawn(sheet(fromRole(TEMPLATES[0]!)), ({ t }) => {
      expect(screen.getByLabelText(t("Name", "Tên")).props.value).toBe("Quant researcher");
      expect(textOf(button(new RegExp(t("Model", "Mô hình"))))).toContain("Sonnet");
    });
  });
  it("says that a create is not confirmed", async () => {
    await drawn(sheet({ ...blankAgent, name: "Macro", failure: { open: true, text: "The computer did not confirm it. The page was read again: look whether it is done before you try once more." } }), ({ t }) => {
      expect(screen.getByText(t("Not confirmed", "Chưa được xác nhận"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });
});
