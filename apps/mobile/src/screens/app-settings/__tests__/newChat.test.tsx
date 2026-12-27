import { cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { DEFAULT_PREFS, type AppPrefs, type NewChatDefaults } from "../../../design/contract/appPrefs";
import type { ScreenState } from "../../../design/contract/common";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { agentToStart, engineToStart } from "../../chat/newChat";
import { AppPrefsProvider } from "../../shared/appPrefs";
import { errorState, loadingState } from "../../shared/state";
import { inEveryWay } from "../../shared/__tests__/states";
import { NewChatPage, type NewChatPageProps } from "../NewChatPage";
import { newChatStart, type NewChatChoices } from "../newChat";
import { AGENTS, CHIEF, FAILURE, HARNESSES, NO_KEY, RESEARCHER, SLEEPER, at, full, model, words, type Locale } from "./states";

// What a new chat starts with, in each state of its page, and that the page and the new chat decide the same.

const DATA: NewChatChoices = { agents: AGENTS, harnesses: HARNESSES };
const CHOSEN: Partial<AppPrefs> = { newChat: { agent: "researcher", harness: "claude", model: "opus" } };
const page = (state: ScreenState<NewChatChoices>, props: Partial<NewChatPageProps> = {}) => (
  <NewChatPage state={state} listed={{}} sheet={null} onSheet={noop} onModels={noop} onRetry={noop} onBack={noop} {...props} />
);
const draw = (state: ScreenState<NewChatChoices>, prefs?: Partial<AppPrefs>, props?: Partial<NewChatPageProps>) => at({ page: "new-chat", detail: page(state, props), prefs });
const shows = (locale: Locale, en: string, vi: string) => expect(screen.getAllByText(words(locale, en, vi)).length).toBeGreaterThan(0);
const preview = (locale: Locale) => within(screen.getAllByLabelText(words(locale, "Your next new chat", "Chat mới tiếp theo của bạn")).at(-1)!);
const data = DATA;

afterEach(async () => {
  await cleanup();
});

describe("app-new-chat", () => {
  it("app-new-chat ready", async () => {
    const onSheet = jest.fn();
    await inEveryWay(draw(full(DATA), undefined, { onSheet }), async ({ locale }) => {
      expect(preview(locale).getByText("father")).toBeTruthy();
      expect(screen.getByRole("button", { name: words(locale, "Reset new chats", "Đặt lại chat mới") })).toBeDisabled();
      await fireEvent.press(screen.getAllByText(words(locale, "The computer chooses", "Máy tính chọn")).at(-1)!);
    }, { data });
    expect(onSheet).toHaveBeenCalledWith("agent");
  });

  it.each([
    ["loading", false],
    ["slow", true],
  ])("app-new-chat %s", async (_name, slow) => {
    await inEveryWay(draw(loadingState(slow)), ({ locale }) => {
      expect(screen.getByLabelText(words(locale, "Loading the agents and the models", "Đang tải các agent và mô hình"))).toBeTruthy();
    });
  });

  it("app-new-chat empty", async () => {
    await inEveryWay(draw(full({ ...DATA, agents: [] })), ({ locale }) => {
      expect(preview(locale).getByText(words(locale, "A chat with no agent", "Một chat không có agent"))).toBeTruthy();
    }, { data });
  });

  it("app-new-chat error", async () => {
    const onRetry = jest.fn();
    await inEveryWay(draw(errorState(FAILURE), undefined, { onRetry }), async ({ locale }) => {
      shows(locale, "The agents and the models did not load", "Không tải được các agent và mô hình");
      await fireEvent.press(screen.getByRole("button", { name: words(locale, "Try again", "Thử lại") }));
    });
    expect(onRetry).toHaveBeenCalledTimes(4);
  });

  it("app-new-chat error of a computer this device has no key for: what is kept, its reset, and nothing to try again", async () => {
    const without = async (prefs: Partial<AppPrefs> | undefined, check: (locale: Locale) => void) => {
      await inEveryWay(draw(errorState(NO_KEY), prefs), ({ locale }) => {
        expect(screen.queryByText(words(locale, "The agents and the models did not load", "Không tải được các agent và mô hình"))).toBeNull();
        expect(screen.queryByRole("button", { name: words(locale, "Try again", "Thử lại") })).toBeNull();
        check(locale);
      });
      await cleanup();
    };
    const reset = (locale: Locale) => screen.getByRole("button", { name: words(locale, "Reset new chats", "Đặt lại chat mới") });
    await without(undefined, (locale) => {
      shows(locale, "The computer chooses", "Máy tính chọn");
      shows(locale, "The agent's own", "Theo agent");
      expect(reset(locale)).toBeDisabled();
    });
    await without(CHOSEN, (locale) => {
      expect(screen.getAllByText(words(locale, "The one you chose", "Như bạn đã chọn"))).toHaveLength(2);
      expect(screen.queryByText(/researcher|opus/)).toBeNull();
      expect(reset(locale)).toBeEnabled();
    });
  });

  it("app-new-chat large", async () => {
    const agents = Array.from({ length: 60 }, (_, at) => ({ ...RESEARCHER, id: `a_${at}`, name: `analyst-${at}`, description: `Looks at market ${at}` }));
    await inEveryWay(draw(full({ ...DATA, agents }), { textSize: "largest" }, { sheet: "agent" }), async ({ locale }) => {
      const search = screen.getByLabelText(words(locale, "Search agents", "Tìm agent"));
      await fireEvent.changeText(search, "analyst-59");
      expect(screen.getAllByText("analyst-59").length).toBeGreaterThan(0);
      expect(screen.queryByText("analyst-58")).toBeNull();
      await fireEvent.changeText(search, "nobody");
      shows(locale, "No agent has this name", "Không có agent nào tên này");
    }, { data: agents });
  });

  it("app-new-chat realtime", async () => {
    const agents = AGENTS.map((agent) => (agent.id === "researcher" ? { ...agent, enabled: false, status: "off" as const } : agent));
    await inEveryWay(draw(full({ ...DATA, agents }), CHOSEN), ({ locale }) => {
      shows(locale, "The agent you chose is off", "Agent bạn chọn đang tắt");
      expect(preview(locale).getByText("father")).toBeTruthy();
    }, { data });
  });

  it("app-new-chat changed", async () => {
    await inEveryWay(draw(full(DATA), CHOSEN), ({ locale }) => {
      expect(preview(locale).getByText("Minh")).toBeTruthy();
      expect(preview(locale).getByText(/Opus 5\.5/)).toBeTruthy();
      expect(screen.getByRole("button", { name: words(locale, "Reset new chats", "Đặt lại chat mới") })).toBeEnabled();
    }, { data });
  });

  it("app-new-chat agent-gone", async () => {
    await inEveryWay(draw(full(DATA), { newChat: { agent: "gone", harness: null, model: null } }), ({ locale }) => {
      shows(locale, "The agent you chose is not on this computer", "Agent bạn chọn không có trên máy tính này");
      shows(locale, "New chats start with father until you choose another.", "Chat mới bắt đầu với father cho đến khi bạn chọn agent khác.");
    }, { data });
  });

  it("app-new-chat model-not-ready", async () => {
    await inEveryWay(draw(full(DATA), { newChat: { agent: null, harness: "codex", model: "gpt" } }), ({ locale }) => {
      shows(locale, "The model you chose is not ready", "Mô hình bạn chọn chưa sẵn sàng");
    }, { data });
  });

  it("app-new-chat choose-agent", async () => {
    await inEveryWay(draw(full(DATA), CHOSEN, { sheet: "agent" }), ({ locale }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(sheet.getByText(words(locale, "Its chief agent", "Agent trưởng của máy"))).toBeTruthy();
      expect(sheet.getByText(words(locale, "Off: turn it on in Agents first", "Đang tắt: hãy bật trong Agent trước"))).toBeTruthy();
    }, { data });
  });

  it("app-new-chat choose-model", async () => {
    await inEveryWay(draw(full(DATA), CHOSEN, { sheet: "model" }), ({ locale }) => {
      const sheet = within(screen.getByTestId("bottom-sheet"));
      expect(sheet.getByText("Haiku 5.5")).toBeTruthy();
      expect(sheet.getByText(words(locale, "Not ready", "Chưa sẵn sàng"))).toBeTruthy();
    }, { data });
  });
});

describe("what a press keeps", () => {
  const change = jest.fn();
  const onSheet = jest.fn();
  const onModels = jest.fn();
  const open = async (sheet: "agent" | "model", choices: NewChatChoices = DATA, listed: NewChatPageProps["listed"] = {}) => {
    jest.clearAllMocks();
    await renderIn(
      <AppPrefsProvider value={{ prefs: { ...DEFAULT_PREFS, ...CHOSEN }, change, reset: noop }}>{page(full(choices), { sheet, onSheet, onModels, listed })}</AppPrefsProvider>,
    );
    return within(screen.getByTestId("bottom-sheet"));
  };

  it("an agent and a model change only their own part, and close the sheet", async () => {
    await fireEvent.press((await open("agent")).getByText("father"));
    expect(change).toHaveBeenLastCalledWith({ newChat: { agent: "father", harness: "claude", model: "opus" } });
    expect(onSheet).toHaveBeenLastCalledWith(null);
    await cleanup();
    await fireEvent.press((await open("model")).getByText("Haiku 5.5"));
    expect(change).toHaveBeenLastCalledWith({ newChat: { agent: "researcher", harness: "claude", model: "haiku" } });
    await cleanup();
    await fireEvent.press((await open("model")).getByText("The agent's own"));
    expect(change).toHaveBeenLastCalledWith({ newChat: { agent: "researcher", harness: null, model: null } });
  });

  it("an agent that is off cannot be chosen", async () => {
    await fireEvent.press((await open("agent")).getByText("Lan"));
    expect(change).not.toHaveBeenCalled();
  });

  it("models that did not come can be asked for again; none is not a failure", async () => {
    const bare: NewChatChoices = { ...DATA, harnesses: [{ ...HARNESSES[0]!, models: [] }] };
    await fireEvent.press((await open("model", bare, { claude: null })).getByText("Its models did not load"));
    expect(onModels).toHaveBeenCalledWith("claude");
    await cleanup();
    expect((await open("model", bare, { claude: [] })).getByText("It lists no models")).toBeTruthy();
    await cleanup();
    expect((await open("model", bare)).getByLabelText("Loading models")).toBeTruthy();
  });
});

it("says what a new chat really starts with, for every choice", () => {
  const ready = HARNESSES[0]!;
  const harnessSets = [HARNESSES, [], [{ ...ready, models: [] }], [{ ...ready, state: "sign-in" as const }], [{ ...ready, models: [model("other", "Other")] }]];
  const agentSets = [AGENTS, [], [SLEEPER], [SLEEPER, RESEARCHER], [{ ...CHIEF, harness: { name: "codex", model: "gpt" } }]];
  const picks: NewChatDefaults[] = [null, "father", "researcher", "sleeper", "gone"].flatMap((agent) =>
    [null, "claude", "codex", "gone"].flatMap((harness) => (harness === null ? [null] : [null, "opus", "haiku", "gone"]).map((id) => ({ agent, harness, model: id }))),
  );
  let compared = 0;
  for (const harnesses of harnessSets) {
    for (const agents of agentSets) {
      for (const chosen of picks) {
        const said = newChatStart({ agents, harnesses }, chosen);
        const agent = agentToStart(agents, undefined, chosen.agent);
        const engine = engineToStart(harnesses, agent, chosen);
        expect(said.agent).toBe(agent);
        if (said.engine) {
          expect([engine.harness, engine.model]).toEqual([said.engine.harness.id, chosen.model]);
        } else {
          // The agent's own: the same as when nothing was chosen.
          expect(engine).toEqual(engineToStart(harnesses, agent, { harness: null, model: null }));
        }
        // A choice that gives way is told, and only then.
        expect(said.modelProblem !== null).toBe(chosen.harness !== null && said.engine === null);
        expect(said.agentProblem !== null).toBe(chosen.agent !== null && agent?.id !== chosen.agent);
        compared += 1;
      }
    }
  }
  expect(compared).toBe(5 * 5 * 5 * 13);
});
