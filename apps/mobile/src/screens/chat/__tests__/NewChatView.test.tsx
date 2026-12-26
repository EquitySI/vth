import type { ReactNode } from "react";
import { fireEvent, screen, within } from "@testing-library/react-native";
import { apiError } from "../../../design/contract/common";
import type { NewChatDefaults } from "../../../design/contract/appPrefs";
import type { ScreenState } from "../../../design/contract/common";
import { PROVIDER_INITIALS } from "../../../design/contract/providers";
import { Text } from "../../../design/primitives";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { BesideList, useBeside } from "../../shared/BesideList";
import { Frame, NOW_ISO, PHONE, WORKSTATION, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { errorState, fullState, loadingState } from "../../shared/state";
import { NewChatView, type NewChatViewProps } from "../NewChatView";
import { SEND_LIMIT } from "../chat";
import type { EngineChoice } from "../modelSheet";
import { agentToStart, engineToStart, type NewChatData } from "../newChat";
import { ANTIGRAVITY, CLAUDE, HARNESSES, NEW_CHAT, NO_DEFAULTS, agent } from "./newChatParts";

// One test for each state of a new chat in the design: alone on a phone, beside the list of chats on a tablet, in English
// and in Vietnamese. The three states of its voice sheet are left out with the button: nothing turns speech into text yet.

const QUESTION = "Compare the last two walk-forward runs of mom_demo.";
const failure = apiError("NETWORK", "The computer did not answer.", { retryable: true, command: "bots list" }).view;

interface Draw extends Partial<Omit<NewChatViewProps, "state" | "agent" | "engine">> {
  data?: NewChatData;
  state?: ScreenState<NewChatData>;
  /** The agent of the address; null: a plain chat. */
  asked?: string | null;
  defaults?: Partial<NewChatDefaults>;
  engine?: EngineChoice;
}

function Picture({ data = NEW_CHAT, state, asked, defaults, engine, ...rest }: Draw) {
  const beside = useBeside();
  const wanted = { ...NO_DEFAULTS, ...defaults };
  const who = asked === null ? null : agentToStart(data.agents, asked, wanted.agent);
  return (
    <NewChatView
      state={state ?? fullState(data, NOW_ISO)}
      agent={who}
      engine={engine ?? engineToStart(data.harnesses, who, wanted)}
      draft=""
      handlers={{ onRetry: noop, onBack: beside ? undefined : noop, onAgent: noop, onEngine: noop, onDraft: noop, onSend: noop, onAgents: noop }}
      {...rest}
    />
  );
}

const framed = (children: ReactNode) => (
  <Frame address="/chat?new=1">
    <BesideList list={<Text>workstation</Text>} detail={children} hint={{ icon: "message", title: "Choose a chat", text: "It opens here, beside the list." }} />
  </Frame>
);

const inWays = (draw: Draw, check: (way: Way & { t: (en: string, vi: string) => string }) => void) =>
  inEveryWay(framed(<Picture {...draw} />), (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }), { data: [draw.data ?? NEW_CHAT, draw.draft, WORKSTATION, PROVIDER_INITIALS] });

type Row = ReturnType<typeof screen.getByText>;
const sheet = () => within(screen.getByTestId("bottom-sheet"));
const rowsOf = (label: string) => sheet().getAllByLabelText(label).find((node) => node.props.accessibilityRole === "list")!;
const isChecked = (row: Row | undefined) => (row?.props.accessibilityState as { checked?: boolean } | undefined)?.checked === true;
const rows = (label: string) => within(rowsOf(label)).getAllByRole("button");

describe("new-chat", () => {
  it("new-chat ready", async () => {
    await inWays({}, ({ width, t }) => {
      expect(screen.getByText(t("How can I help?", "Tôi giúp gì được cho bạn?"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Chief of staff. Change who answers", "Chief of staff. Đổi người trả lời") })).toBeTruthy();
      expect(within(screen.getByLabelText(t("Suggestions", "Gợi ý"))).getAllByRole("button")).toHaveLength(3);
      expect(screen.getByRole("button", { name: t("Sonnet 5.5, Medium. Model and permissions", "Sonnet 5.5, Trung bình. Mô hình và quyền") })).toBeTruthy();
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.placeholder).toBe(t("Ask Chief of staff", "Hỏi Chief of staff"));
      expect(screen.getByRole("button", { name: t("Send", "Gửi") })).toBeDisabled();
      // The way back is the phone's, beside the place of that name: a tablet has the list beside it.
      expect(screen.queryAllByRole("button", { name: t("Chats", "Chat") })).toHaveLength(width === PHONE ? 2 : 1);
      // What cannot be done yet is not offered.
      expect(screen.queryByRole("button", { name: /Voice|Attach|Giọng nói|Đính kèm/ })).toBeNull();
    });
  });

  it("new-chat loading", async () => {
    await inWays({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the agents and models", "Đang tải agent và mô hình"))).toBeTruthy();
      expect(screen.queryByLabelText(t("Message", "Tin nhắn"))).toBeNull();
    });
  });

  it("new-chat empty", async () => {
    await inWays({ data: { ...NEW_CHAT, agents: [] } }, ({ t }) => {
      expect(within(screen.getByTestId("pane-hint")).getByText(t("No agents yet", "Chưa có agent nào"))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Open Agents", "Mở Agent") })).toBeTruthy();
      // The model alone still answers.
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.editable).toBe(true);
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.placeholder).toBe(t("Ask Claude Code", "Hỏi Claude Code"));
    });
  });

  it("new-chat error", async () => {
    await inWays({ state: errorState(failure) }, ({ t }) => {
      expect(screen.getByText(t("The agents and models did not load", "Không tải được agent và mô hình"))).toBeTruthy();
      expect(screen.getByText(t("The computer did not answer.", "Máy tính không trả lời."))).toBeTruthy();
      expect(screen.getByRole("button", { name: t("Try again", "Thử lại") })).toBeTruthy();
    });
  });

  it("new-chat slow", async () => {
    await inWays({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(new RegExp(t("Still working", "Vẫn đang")))).toBeTruthy();
    });
  });

  it("new-chat large", async () => {
    const many = Array.from({ length: 40 }, (_, at) => agent(`a_${at}`, `Desk ${at + 1}`, { description: `Covers sector ${at + 1}` }));
    await inWays({ data: { ...NEW_CHAT, agents: many }, open: "agents" }, ({ t }) => {
      expect(rows(t("Agents", "Agent"))).toHaveLength(40);
      expect(sheet().getByLabelText(t("Search agents", "Tìm agent"))).toBeTruthy();
    });
  });

  it("new-chat defaults", async () => {
    await inWays({ defaults: { agent: "researcher", harness: "codex", model: "gpt-codex-mini" } }, ({ t }) => {
      expect(screen.getByRole("button", { name: t("Researcher. Change who answers", "Researcher. Đổi người trả lời") })).toBeTruthy();
      expect(screen.getByRole("button", { name: t("GPT Codex mini, Medium. Model and permissions", "GPT Codex mini, Trung bình. Mô hình và quyền") })).toBeTruthy();
    });
  });

  it("new-chat written", async () => {
    await inWays({ asked: "researcher", draft: QUESTION }, ({ t }) => {
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.value).toBe(QUESTION);
      expect(screen.getByRole("button", { name: t("Send", "Gửi") })).toBeEnabled();
      expect(screen.queryByLabelText(t("Suggestions", "Gợi ý"))).toBeNull();
    });
  });

  it("new-chat agents", async () => {
    await inWays({ open: "agents" }, ({ t }) => {
      const [chief, researcher, risk] = rows(t("Agents", "Agent"));
      expect(textOf(chief!)).toContain(t("Leads the team", "Dẫn dắt đội"));
      expect(isChecked(chief)).toBe(true);
      expect(textOf(researcher!)).toContain("Finds and tests ideas");
      expect(textOf(risk!)).toContain(t("Off", "Tắt"));
      expect(risk).toBeDisabled();
      expect(textOf(rows(t("Without an agent", "Không dùng agent"))[0]!)).toContain(t("Plain chat", "Chat thường"));
      expect(sheet().queryByLabelText(t("Search agents", "Tìm agent"))).toBeNull();
    });
  });

  it("new-chat model", async () => {
    await inWays({ open: "main" }, ({ t }) => {
      expect(rows(t("Model", "Mô hình")).map((row) => textOf(row))).toEqual([expect.stringContaining("Sonnet 5.5"), expect.stringContaining("Opus 5.5"), expect.stringContaining("Haiku 5.5")]);
      expect(isChecked(rows(t("Model", "Mô hình"))[0])).toBe(true);
      const more = rowsOf(t("How it works", "Cách làm việc"));
      expect(textOf(more)).toContain(t("Reasoning level", "Mức suy luận"));
      expect(textOf(more)).toContain(t("Medium", "Trung bình"));
    });
  });

  it("new-chat model-no-level", async () => {
    const data = { ...NEW_CHAT, harnesses: HARNESSES.map((entry) => ({ ...entry, state: "ready" as const })) };
    await inWays({ data, open: "main", defaults: { harness: "antigravity" } }, ({ t }) => {
      expect(rows(t("Model", "Mô hình"))).toHaveLength(ANTIGRAVITY.models.length);
      expect(sheet().queryByText(t("Reasoning level", "Mức suy luận"))).toBeNull();
      expect(sheet().getByText(t("Permissions", "Quyền"))).toBeTruthy();
    });
  });

  it("new-chat harness", async () => {
    await inWays({ open: "harness" }, ({ t }) => {
      const [claude, codex, antigravity, pi] = rows("Harness");
      expect(isChecked(claude)).toBe(true);
      expect(textOf(codex!)).toContain(t("Ready", "Sẵn sàng"));
      expect(textOf(antigravity!)).toContain(t("Sign in on the PC", "Đăng nhập trên PC"));
      expect(antigravity).toBeDisabled();
      expect(pi).toBeDisabled();
    });
  });

  it("new-chat reasoning-level", async () => {
    await inWays({ open: "level" }, ({ t }) => {
      const levels = rows(t("Reasoning level", "Mức suy luận"));
      expect(levels).toHaveLength(5);
      expect(textOf(levels[1]!)).toContain(t("Balanced; for everyday work", "Cân bằng; cho việc hằng ngày"));
      expect(isChecked(levels[1])).toBe(true);
    });
  });

  it("new-chat permissions", async () => {
    await inWays({ open: "main" }, ({ t }) => {
      const more = rowsOf(t("How it works", "Cách làm việc"));
      expect(textOf(more)).toContain(`${t("Permissions", "Quyền")} ${t("Not available yet", "Chưa có")}`);
      // The computer keeps no level yet: there is nothing to press.
      expect(within(more).queryByRole("button", { name: new RegExp(t("Permissions", "Quyền")) })).toBeNull();
    });
  });

  it("new-chat not-signed-in", async () => {
    const data = { ...NEW_CHAT, harnesses: [{ ...CLAUDE, state: "sign-in" as const }] };
    await inWays({ data }, ({ t }) => {
      expect(screen.getByText(t("Set up on your PC", "Thiết lập trên PC của bạn"))).toBeTruthy();
      expect(screen.getByText(t("The harness Claude Code is not signed in on the PC. Sign in there, or pick another harness.", "Harness Claude Code chưa đăng nhập trên PC. Hãy đăng nhập ở đó, hoặc chọn harness khác."))).toBeTruthy();
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.editable).toBe(false);
      // Another harness can still be picked.
      expect(screen.getByRole("button", { name: new RegExp(t("Model and permissions", "Mô hình và quyền")) })).toBeEnabled();
    });
  });

  it("new-chat starting", async () => {
    await inWays({ starting: true, draft: QUESTION }, ({ t }) => {
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props).toMatchObject({ editable: false, value: QUESTION, placeholder: t("Starting the chat", "Đang mở chat") });
      expect(screen.getByRole("button", { name: t("Send", "Gửi") })).toBeDisabled();
      expect(screen.getByRole("button", { name: new RegExp(t("Change who answers", "Đổi người trả lời")) })).toBeDisabled();
    });
  });

  it("new-chat refused", async () => {
    await inWays({ problem: { open: false, message: "The computer did not answer." }, draft: QUESTION }, ({ t }) => {
      expect(screen.getByText(t("The chat did not start", "Chưa mở được chat"))).toBeTruthy();
      expect(screen.getByLabelText(t("Message", "Tin nhắn")).props.value).toBe(QUESTION);
      expect(screen.getByRole("button", { name: t("Send", "Gửi") })).toBeEnabled();
    });
  });
});

describe("a new chat", () => {
  it("says that nothing confirmed the chat when the message may have arrived", async () => {
    await inWays({ problem: { open: true, message: "It may have started. Look in Chats before you send it again." }, draft: QUESTION }, ({ t }) => {
      expect(screen.getByText(t("The computer did not confirm the chat", "Máy tính chưa xác nhận chat này"))).toBeTruthy();
      expect(screen.queryByText(t("The chat did not start", "Chưa mở được chat"))).toBeNull();
    });
  });

  it("says what to do when the computer has no harness at all, and offers no model", async () => {
    await inWays({ data: { agents: [], harnesses: [] } }, ({ t }) => {
      expect(screen.getByText(t("No harness is set up on the PC. Set one up there to chat.", "PC chưa có harness nào. Hãy thiết lập một harness ở đó để chat."))).toBeTruthy();
      expect(screen.queryByRole("button", { name: /Model|Mô hình/ })).toBeNull();
    });
  });

  it("counts the characters of a very long message and does not send one that is too long", async () => {
    await renderIn(framed(<Picture draft={"a".repeat(SEND_LIMIT + 1)} />));
    expect(screen.getByText(/Shorten the message to send it/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("finds an agent among many by its name or its job", async () => {
    const many = Array.from({ length: 12 }, (_, at) => agent(`a_${at}`, `Desk ${at + 1}`, { description: `Covers sector ${at + 1}` }));
    await renderIn(framed(<Picture data={{ ...NEW_CHAT, agents: many }} open="agents" />));
    await fireEvent.changeText(sheet().getByLabelText("Search agents"), "sector 11");
    expect(rows("Agents")).toHaveLength(1);
    await fireEvent.changeText(sheet().getByLabelText("Search agents"), "nobody");
    expect(sheet().getByText("No agent matches.")).toBeTruthy();
  });

  it("picks in the model sheet at once, and keeps the level where the model has it", async () => {
    const onEngine = jest.fn();
    const handlers = { onRetry: noop, onAgent: noop, onEngine, onDraft: noop, onSend: noop, onAgents: noop };
    await renderIn(framed(<Picture open="main" engine={{ harness: "claude", model: "sonnet", level: "high" }} handlers={handlers} />));
    await fireEvent.press(sheet().getByRole("button", { name: /Opus 5\.5/ }));
    expect(onEngine).toHaveBeenLastCalledWith({ harness: "claude", model: "opus", level: "high" });
    await fireEvent.press(sheet().getByRole("button", { name: /Switch harness/ }));
    await fireEvent.press(sheet().getByRole("button", { name: /Codex/ }));
    expect(onEngine).toHaveBeenLastCalledWith({ harness: "codex", model: "gpt-codex", level: "high" });
    await fireEvent.press(sheet().getByRole("button", { name: /Reasoning level/ }));
    await fireEvent.press(sheet().getByRole("button", { name: /Quick/ }));
    expect(onEngine).toHaveBeenLastCalledWith({ harness: "claude", model: "sonnet", level: "low" });
    expect(sheet().getByText("Model and permissions")).toBeTruthy();
  });
});
