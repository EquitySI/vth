import { screen, within } from "@testing-library/react-native";
import { textOf } from "../../shared/__tests__/states";
import { NOT_CONFIRMED } from "../../shared/tap";
import { initialAgentUi, type AgentUi } from "../AgentPageView";
import { initialSoulUi } from "../AgentSoulView";
import type { AgentPageData } from "../page";
import { MEMORY, PAGE, PLANS, SCOUT, SOUL, button, failed, full, loadingState, noButton, rowsIn, settingsWays, type PageDraw } from "./pictures";
import { SKILLS } from "./world";

// One test for each state of an agent's settings in the design and of the pages they open, on a phone and on a tablet, in
// English and in Vietnamese.

const ui = (part: Partial<AgentUi>): PageDraw => ({ ui: { ...initialAgentUi, ...part } });
const withAgent = (part: Partial<typeof SCOUT>): AgentPageData => ({ ...PAGE, agent: { ...SCOUT, ...part } });
const NOTE = { bot_id: "scout", file: "momentum-notes.md", text: "Twenty days work best.", bytes: 40, sha256: "b", updated_at: MEMORY.items[0]!.updated_at };

describe("agent-settings", () => {
  it("agent-settings ready", async () => {
    await settingsWays({}, ({ t }) => {
      expect(textOf(button(new RegExp(`^${t("Model", "Mô hình")}`)))).toContain("Sonnet");
      expect(textOf(button(new RegExp(`^${t("Reasoning level", "Mức suy luận")}`)))).toContain(t("High", "Cao"));
      expect(textOf(button(new RegExp(`^${t("Computer", "Máy tính")}`)))).toContain("workstation");
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))).toHaveLength(4);
      // Delete is the last of the groups, and looks like them.
      expect(button(new RegExp(`^${t("Delete", "Xóa")}`)).props.accessibilityState?.disabled).toBeFalsy();
    });
  });
  it("agent-settings loading", async () => {
    await settingsWays({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the agent", "Đang tải agent"))).toBeTruthy();
    });
  });
  it("agent-settings empty", async () => {
    await settingsWays({ state: full({ ...withAgent({ harness: { name: null, model: null } }), schedules: [] }), skills: { state: full([]) } }, ({ t }) => {
      expect(textOf(button(new RegExp(`^${t("Model", "Mô hình")}`)))).toContain(t("Chat default", "Mặc định của chat"));
      expect(noButton(new RegExp(`^${t("Reasoning level", "Mức suy luận")}`))).toBeNull();
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[0]).toContain("0");
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[1]).toContain(t("0 of 0 on", "0/0 đang bật"));
    });
  });
  it("agent-settings error", async () => {
    await settingsWays({ state: failed() }, ({ t }) => {
      expect(screen.getByText(t("The agent did not load", "Không tải được agent"))).toBeTruthy();
    });
  });
  it("agent-settings slow", async () => {
    await settingsWays({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    });
  });
  it("agent-settings large", async () => {
    await settingsWays({ state: full({ ...PAGE, schedules: Array.from({ length: 40 }, (_, at) => ({ ...PLANS[0]!, id: `p${at}` })) }), skills: { state: full(Array.from({ length: 140 }, (_, at) => ({ ...SKILLS[0]!, name: `s${at}` }))) } }, ({ t }) => {
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[0]).toContain("40");
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[1]).toContain(t("140 of 140 on", "140/140 đang bật"));
    });
  });
  it("agent-settings realtime", async () => {
    await settingsWays({ state: full(withAgent({ status: "replying" })) }, ({ t }) => {
      expect(button(new RegExp(`^${t("Delete", "Xóa")}`)).props.accessibilityState).toMatchObject({ disabled: true });
      expect(screen.getByText(t("It works now. Wait until it is done.", "Nó đang chạy. Hãy đợi đến khi xong."))).toBeTruthy();
    });
  });
  it("agent-settings off", async () => {
    await settingsWays({ state: full(withAgent({ enabled: false, status: "off" })) }, ({ t }) => {
      expect(screen.getByRole("switch", { name: t("Active", "Đang dùng"), checked: false })).toBeTruthy();
      expect(screen.getByText(t("Turn it on to chat with it again.", "Bật lại để trò chuyện với nó."))).toBeTruthy();
    });
  });
  it("agent-settings not-saved", async () => {
    await settingsWays(ui({ failure: { open: true, text: NOT_CONFIRMED } }), ({ t }) => {
      expect(screen.getByText(t("Not confirmed", "Chưa được xác nhận"))).toBeTruthy();
      expect(button(t("Dismiss", "Bỏ qua"))).toBeTruthy();
    });
  });
  it("agent-settings edit", async () => {
    await settingsWays(ui({ edit: { name: "", description: "Finds ideas for new alphas.", saving: false, failure: null } }), ({ t }) => {
      expect(screen.getByText(t("Edit agent", "Sửa agent"))).toBeTruthy();
      expect(screen.getByText(t("Give the agent a name.", "Hãy đặt tên cho agent."))).toBeTruthy();
      expect(button(t("Save", "Lưu")).props.accessibilityState).toMatchObject({ disabled: true });
    });
  });
  it("agent-settings model", async () => {
    await settingsWays(ui({ model: "main" }), ({ t }) => {
      expect(screen.getByText(t("Model and permissions", "Mô hình và quyền"))).toBeTruthy();
      expect(button(/^Opus/)).toBeTruthy();
    });
  });
  it("agent-settings reasoning-level", async () => {
    await settingsWays(ui({ model: "level" }), ({ t }) => {
      expect(button(new RegExp(t("Thinks longer; for hard problems", "bài toán khó|khó")))).toBeTruthy();
    });
  });
  it("agent-settings permissions", async () => {
    await settingsWays({}, ({ t }) => {
      const group = within(screen.getAllByLabelText(t("How it answers", "Cách nó trả lời")).at(-1)!);
      expect(group.getByText(t("Permissions", "Quyền"))).toBeTruthy();
      expect(group.getByText(t("Not available yet", "Chưa có"))).toBeTruthy();
      expect(noButton(new RegExp(`^${t("Permissions", "Quyền")}`))).toBeNull();
    });
  });
  it("agent-settings schedules", async () => {
    await settingsWays({ running: ["weekly"] }, ({ t }) => {
      expect(button(new RegExp(`Morning note.*${t("Next in 3 h", "Lần tới sau 3 giờ")}`))).toBeTruthy();
      expect(button(new RegExp(`^${t("Run now", "Chạy ngay")}`))).toBeTruthy();
      expect(screen.getByLabelText(t("Weekly summary is running", "Weekly summary đang chạy"))).toBeTruthy();
      expect(button(new RegExp(t("All schedules", "Mọi lịch chạy")))).toBeTruthy();
      expect(button(t("New schedule", "Lịch mới"))).toBeTruthy();
    }, "schedules");
  });
  it("agent-settings schedules-empty", async () => {
    await settingsWays({ state: full({ ...PAGE, schedules: [] }) }, ({ t }) => {
      expect(screen.getByText(t("Scout runs nothing on its own yet.", "Scout chưa tự chạy việc gì."))).toBeTruthy();
    }, "schedules");
  });
  it("agent-settings memory", async () => {
    await settingsWays({}, ({ t }) => {
      const notes = rowsIn(t("Notes", "Ghi chú"));
      expect(notes[0]).toContain(t("Index", "Mục lục"));
      expect(notes[1]).toContain("momentum-notes");
      expect(screen.queryByText(/\.md/)).toBeNull();
    }, "memory");
  });
  it("agent-settings memory-file", async () => {
    await settingsWays({ memory: { file: NOTE.file, text: full(NOTE) } }, () => {
      expect(screen.getByText(/Twenty days work best/)).toBeTruthy();
    }, "memory");
  });
  it("agent-settings memory-empty", async () => {
    await settingsWays({ memory: { state: full({ ...MEMORY, items: [], total_bytes: 0 }) } }, ({ t }) => {
      expect(screen.getByText(t("This agent has no notes yet.", "Agent này chưa có ghi chú nào."))).toBeTruthy();
    }, "memory");
  });
  it("agent-settings memory-full", async () => {
    await settingsWays({ memory: { state: full({ ...MEMORY, total_bytes: 1_200_000, over_limit: true }) } }, ({ t }) => {
      expect(screen.getByText(t("The memory is over its limit", "Bộ nhớ đã vượt giới hạn"))).toBeTruthy();
    }, "memory");
  });
  it("agent-settings memory-error", async () => {
    await settingsWays({ memory: { state: failed() } }, ({ t }) => {
      expect(screen.getByText(t("The memory did not load", "Không tải được bộ nhớ"))).toBeTruthy();
    }, "memory");
  });
  it("agent-settings soul", async () => {
    await settingsWays({}, ({ t }) => {
      expect(screen.getByLabelText(t("Who it is and how it speaks", "Nó là ai và nói thế nào")).props.value).toBe(SOUL.text);
      expect(noButton(t("Save", "Lưu"))).toBeNull();
    }, "soul");
  });
  it("agent-settings soul-edited", async () => {
    await settingsWays({ soul: { ui: { ...initialSoulUi, draft: "Short words." } } }, ({ t }) => {
      expect(button(t("Save", "Lưu"))).toBeTruthy();
      expect(button(t("Discard", "Bỏ thay đổi"))).toBeTruthy();
    }, "soul");
  });
  it("agent-settings soul-saved", async () => {
    await settingsWays({ soul: { ui: { ...initialSoulUi, saved: true } } }, ({ t }) => {
      expect(screen.getByText(t("The agent uses it from its next turn.", "Agent sẽ dùng nó từ lượt tiếp theo."))).toBeTruthy();
    }, "soul");
  });
  it("agent-settings soul-changed", async () => {
    await settingsWays({ soul: { ui: { ...initialSoulUi, draft: "Short words.", changed: true } } }, ({ t }) => {
      expect(screen.getByText(t("Changed on the computer", "Đã bị sửa trên máy tính"))).toBeTruthy();
      expect(button(t("Reload", "Tải lại"))).toBeTruthy();
      expect(button(t("Overwrite", "Ghi đè"))).toBeTruthy();
      expect(noButton(t("Save", "Lưu"))).toBeNull();
    }, "soul");
  });
  it("agent-settings soul-error", async () => {
    await settingsWays({ soul: { state: failed() } }, ({ t }) => {
      expect(screen.getByText(t("The soul did not load", "Không tải được tính cách"))).toBeTruthy();
    }, "soul");
  });

  it("agent-settings skills: where each comes from, and why one is off", async () => {
    await settingsWays({}, ({ t }) => {
      expect(rowsIn(t("Skills", "Kỹ năng"))[0]).toContain("broken-notes");
      expect(screen.getByRole("switch", { name: "broken-notes", disabled: true })).toBeTruthy();
      expect(screen.getByText(t("2 of 4 skills on", "2/4 kỹ năng đang bật"))).toBeTruthy();
    }, "skills");
  });
  it("agent-settings skills: the row counts what the page lists, and says nothing before it is read", async () => {
    await settingsWays({}, ({ t }) => {
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[1]).toContain(t("2 of 4 on", "2/4 đang bật"));
    });
    await settingsWays({ skills: { state: loadingState() } }, ({ t }) => {
      expect(rowsIn(t("What it knows and does", "Những gì nó biết và làm"))[1]).not.toMatch(/\d/);
    });
  });
  it("agent-settings delete: the question says what goes", async () => {
    await settingsWays(ui({ remove: { sending: false, failure: null } }), ({ t }) => {
      expect(screen.getByText(t("Delete Scout?", "Xóa Scout?"))).toBeTruthy();
      expect(
        screen.getByText(t("It goes to the trash of workstation with its 2 schedules, which stop.", "Nó sẽ vào thùng rác của workstation cùng 2 lịch chạy, và các lịch đó dừng lại.")),
      ).toBeTruthy();
      expect(screen.queryByText(/cannot be undone|hoàn tác/)).toBeNull();
    });
  });
});
