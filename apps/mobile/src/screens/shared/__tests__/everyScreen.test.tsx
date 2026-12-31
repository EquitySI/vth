import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import type { ReactElement } from "react";
import { Dimensions, Keyboard, Platform, StyleSheet, View, type KeyboardEvent, type TextStyle, type ViewStyle } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";
import { androidName, iosName } from "../../../design/primitives/__tests__/iosName";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { drawnSize, wordWidth } from "../../../design/primitives/__tests__/letters";
import { SafeTop } from "../../../design/primitives/safetop";
import { app, appTextScale, radius, space, target, themes } from "../../../design/tokens/tokens";
import type { ScreenState } from "../../../design/contract/common";
import { vi } from "../../../design/i18n/vi";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { AboutPage } from "../../app-settings/AboutPage";
import { TroubleshootingPage } from "../../app-settings/TroubleshootingPage";
import { at as settingsAt } from "../../app-settings/__tests__/states";
import { setWidth } from "../../app-shell/__tests__/width";
import { ChatsView } from "../../chats/ChatsView";
import { EMPTY_CHATS, READY_CHATS } from "../../chats/__tests__/entries";
import { chatsReducer, initialChatsUi, type ChatsAction } from "../../chats/chats";
import type { ChatDialog } from "../../chat/chat";
import { ChatDialogs } from "../../chat/ChatDialogs";
import { NewChatView, type NewChatViewProps } from "../../chat/NewChatView";
import { agentToStart, engineToStart } from "../../chat/newChat";
import { NEW_CHAT, NO_DEFAULTS } from "../../chat/__tests__/newChatParts";
import { FeedPicture } from "../../feed/__tests__/feedParts";
import { ActivityDetail } from "../../activity/ActivityDetail";
import { ActivityView, type ActivityViewProps } from "../../activity/ActivityView";
import { READY as READY_ACTIVITY, RUN_FAILED, listOf as activityOf } from "../../activity/__tests__/pictures";
import { initialAgentUi, type AgentUi } from "../../agents/AgentPageView";
import { initialSoulUi } from "../../agents/AgentSoulView";
import { NewAgentSheet } from "../../agents/NewAgentSheet";
import { HARNESSES, listPicture, pagePicture } from "../../agents/__tests__/pictures";
import { TEMPLATES } from "../../agents/__tests__/world";
import { initialAgentsUi } from "../../agents/list";
import { blankAgent, initialNewAgent, type NewAgentUi } from "../../agents/newAgent";
import { TeamView } from "../../agents/TeamView";
import { rolesOf } from "../../agents/team";
import { ComputerPage } from "../../computers/ComputerPage";
import { BRIEF, Detail, FILLED, addingPicture, page as pageOf, listOf as schedulesOf, schedulePicture, schedulesPicture } from "../../schedules/__tests__/pictures";
import { MAIN, accountPicture, haltOf, livePicture } from "../../trading-live/__tests__/pictures";
import { UsageView } from "../../usage/UsageView";
import { usageOf, type Usage } from "../../usage/usage";
import { ANSWERS, answer } from "../../usage/__tests__/answers";
import { BesideList } from "../BesideList";
import { emptyState, fullState } from "../state";
import { COMPUTERS, EDGES, Frame, LANDSCAPE, LAPTOP, NOW_ISO, PHONE, type FrameProps } from "./states";

// The rules that hold on every new screen and sheet of the app: clear of the four edges of the device, above the keyboard, rows
// whose names hold their state and Sandbox or Live, one empty state, and words that fit a small phone in both languages.

const chats = (did: ChatsAction[] = [], list = READY_CHATS) => (
  <ChatsView state={fullState(list, NOW_ISO)} ui={did.reduce(chatsReducer, initialChatsUi)} computers={COMPUTERS} current={undefined} news={undefined} onUi={noop} onRetry={noop} onOpen={noop} onNew={noop} />
);

function newChat({ agents = NEW_CHAT.agents, ...over }: Partial<NewChatViewProps> & { agents?: typeof NEW_CHAT.agents } = {}) {
  const who = agentToStart(agents, null, null);
  return (
    <NewChatView
      state={fullState({ ...NEW_CHAT, agents }, NOW_ISO)}
      agent={who}
      engine={engineToStart(NEW_CHAT.harnesses, who, NO_DEFAULTS)}
      draft=""
      handlers={{ onRetry: noop, onBack: noop, onAgent: noop, onEngine: noop, onDraft: noop, onSend: noop, onAgents: noop }}
      {...over}
    />
  );
}

const framed = (address: string, children: ReactElement, over: Partial<FrameProps> = {}) => (
  <Frame address={address} {...over}>
    {children}
  </Frame>
);

const activity = (props: Partial<ActivityViewProps> = {}) =>
  framed(
    "/activity",
    <ActivityView state={fullState(READY_ACTIVITY, NOW_ISO)} filter="all" open={null} fresh={new Set()} pages={0} refusal={null} onRetry={noop} onFilter={noop} onOpen={noop} onReadAll={noop} onMore={noop} onDismiss={noop} {...props} />,
  );
const usage = (state: ScreenState<Usage>) => framed("/usage", <UsageView state={state} period="today" onPeriod={noop} onRetry={noop} />);
const newAgent = (ui: NewAgentUi) =>
  listPicture({
    team: <NewAgentSheet ui={ui} roles={fullState(TEMPLATES, NOW_ISO)} engines={{ harnesses: HARNESSES, loading: false }} taken={[]} onUi={noop} onRole={noop} onCreate={noop} onRetryRoles={noop} onClose={noop} />,
  });
const settings = (ui: Partial<AgentUi>) => pagePicture({ place: "settings", ui: { ...initialAgentUi, ...ui } });

const EDITING: Partial<AgentUi> = { edit: { name: "Scout", description: "Finds ideas.", saving: false, failure: null } };

const SCREENS: [string, () => ReactElement][] = [
  ["the Feed", () => <FeedPicture />],
  ["Chats", () => framed("/chat", chats())],
  ["New chat", () => framed("/chat?new=1", newChat())],
  ["Schedules", () => schedulesPicture()],
  ["Usage", () => usage(fullState(usageOf(ANSWERS), NOW_ISO))],
  ["a schedule", () => schedulePicture()],
  ["Agents", () => listPicture()],
  ["an agent", () => pagePicture()],
  ["an agent's settings", () => settings({})],
  ["an agent's skills", () => pagePicture({ place: "skills" })],
  ["an agent's memory", () => pagePicture({ place: "memory" })],
  ["an agent's soul", () => pagePicture({ place: "soul" })],
  ["an agent's schedules", () => pagePicture({ place: "schedules" })],
  ["Live", () => livePicture()],
  ["an account", () => accountPicture()],
  ["Activity", () => activity()],
  ["one thing of Activity", () => activity({ open: RUN_FAILED.id, detail: <ActivityDetail item={RUN_FAILED} onBack={noop} onOpen={noop} /> })],
];

const SHEETS: [string, () => ReactElement][] = [
  ["More", () => framed("/chat", chats(), { more: true })],
  ["Search or start new", () => <FeedPicture start={{ query: "", typing: false }} />],
  ["the filter of Chats", () => framed("/chat", chats([{ type: "sheet", open: true }]))],
  ["Who answers", () => framed("/chat?new=1", newChat({ open: "agents" }))],
  ["the model sheet", () => framed("/chat?new=1", newChat({ open: "main" }))],
  ["the harnesses", () => framed("/chat?new=1", newChat({ open: "harness" }))],
  ["the reasoning levels", () => framed("/chat?new=1", newChat({ open: "level" }))],
  ["New schedule", () => addingPicture()],
  ["the roles of New agent", () => newAgent(initialNewAgent)],
  ["the form of New agent", () => newAgent(blankAgent)],
  ["Edit agent", () => settings(EDITING)],
  ["the model of an agent", () => settings({ model: "main" })],
];

const chatAsks = (dialog: ChatDialog) => framed("/chat", <ChatDialogs dialog={dialog} handlers={{ onTitle: noop, onConfirm: noop, onClose: noop }} />);
const RENAME: ChatDialog = { kind: "rename", title: "Ideas for Monday", current: "Ideas", unconfirmed: false, sending: false, refusal: null };

const ROLES = rolesOf(TEMPLATES, []);
const TEAM_ASKS = (
  <TeamView
    state={fullState(ROLES, NOW_ISO)}
    asked={ROLES.open}
    ui={{ picked: null, hire: { plan: ROLES.open.map(({ id, name }) => ({ template: id, name, state: "waiting", text: null, tap: null, before: [], agent: null })), phase: "ask" } }}
    handlers={{ onRetry: noop, onPicking: noop, onPick: noop, onAsk: noop, onHire: noop, onClose: noop, onBlank: noop }}
  />
);
const FORGET = (
  <ComputerPage computer={LAPTOP} current={false} trying={false} last={false} ask={{ what: "forget", busy: false, problem: null }} onUse={noop} onPair={noop} onRename={noop} onName={noop} onSave={noop} onForget={noop} onForgetYes={noop} onClose={noop} onBack={noop} />
);
const VERSION = fullState({ version: "0.3.0", engine: "0.3.0", python: "3.12.3" }, NOW_ISO);
const RESET = <TroubleshootingPage state={VERSION} computer={LAPTOP} trying={false} copied={false} onTry={noop} onCopy={noop} onRetry={noop} onComputers={noop} onBack={noop} />;
const INSTALL = (
  <AboutPage
    state={VERSION}
    appVersion="0.1.0"
    device={null}
    connected
    app={{ busy: null, check: null, outcome: null, onCheck: noop, onInstall: noop, onOta: noop }}
    update={{
      flow: { step: "checked", info: { current_version: "0.3.0", latest_version: "0.4.0", update_available: true, install_mode: "pip_wheel", published_at: null, notes: "" } },
      asking: true,
      onCheck: noop,
      onAskInstall: noop,
      onCloseDialog: noop,
      onInstall: noop,
    }}
    onRetry={noop}
    onBack={noop}
  />
);

/** Every question the app asks before it changes something; the button that asks it, where the page keeps that itself, else "". */
const QUESTIONS: [string, () => ReactElement, string][] = [
  ["the question before Halt", () => accountPicture({ halt: haltOf({ phase: "asking", key: MAIN.key }) }), ""],
  ["the question before Delete", () => settings({ remove: { sending: false, failure: null } }), ""],
  ["the question before Resume all", () => schedulesPicture({ ui: { over: "resume-all" } }), ""],
  ["the question before Run now", () => schedulesPicture({ current: `${BRIEF.bot_id}:${BRIEF.id}`, detail: <Detail state={fullState(pageOf(BRIEF), NOW_ISO)} ui={{ asking: true }} /> }), ""],
  ["the question of a schedule that runs often", () => addingPicture({ ...FILLED, asking: true }), ""],
  ["the question before Hire", () => listPicture({ team: TEAM_ASKS }), ""],
  ["Rename of a chat", () => chatAsks(RENAME), ""],
  ["the question before Delete of a chat", () => chatAsks({ kind: "delete", title: "Ideas", messages: 12, unconfirmed: false, sending: false, refusal: null }), ""],
  ["the question before Renew of Home", () => chatAsks({ kind: "renew", home: "s_home", agent: { id: "scout", name: "Scout" }, unconfirmed: false, sending: false, refusal: null }), ""],
  ["the question before Forget of a computer", () => framed(`/computers/${LAPTOP.id}`, FORGET), ""],
  ["the question before Reset", () => settingsAt({ page: "troubleshooting", detail: RESET }), "Reset everything"],
  ["the question before Install", () => settingsAt({ page: "about", detail: INSTALL }), ""],
];

/** The app's root around it, on a device with an edge to keep clear of on each side. */
const onDevice = (element: ReactElement) => (
  <SafeAreaInsetsContext.Provider value={EDGES}>
    <SafeTop color="white">{element}</SafeTop>
  </SafeAreaInsetsContext.Provider>
);

type Node = ReturnType<typeof screen.getByTestId>;
const styleOf = (node: Node): ViewStyle & TextStyle => StyleSheet.flatten(node.props.style as ViewStyle & TextStyle) ?? {};

/** The space that a node and what is around it keep free on one side of its window: a sheet or a question is one of its own. */
function kept(node: Node, side: "Top" | "Right" | "Bottom" | "Left"): number {
  let sum = 0;
  for (let at: Node | null = node; at && String(at.type) !== "Modal"; at = at.parent as Node | null) {
    const style = styleOf(at);
    const [one, both] = side === "Top" || side === "Bottom" ? [style[`padding${side}`], style.paddingVertical] : [style[`padding${side}`], style.paddingHorizontal];
    sum += Number(one ?? both ?? style.padding ?? 0);
  }
  return sum;
}

/** Draws a question, asked with the button of its page where the page keeps that itself, and gives its last button. */
async function asked(element: ReactElement, press: string) {
  await renderIn(element);
  if (press) {
    await fireEvent.press(screen.getByRole("button", { name: press }));
  }
  return within(screen.getByTestId("dialog"));
}

const SIDES = ["Top", "Right", "Bottom", "Left"] as const;
const edge = { Top: EDGES.top, Right: EDGES.right, Bottom: EDGES.bottom, Left: EDGES.left };

beforeEach(() => setWidth(PHONE));
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

describe.each([PHONE, LANDSCAPE])("the edges of a device %i points wide", (width) => {
  it.each(SHEETS)("are kept clear by %s", async (_name, element) => {
    setWidth(width);
    await renderIn(onDevice(element()));

    const title = screen.getByTestId("bottom-sheet").children.length > 0 ? screen.getAllByRole("header").at(-1)! : null;
    for (const side of SIDES) {
      expect(kept(title!, side)).toBeGreaterThanOrEqual(edge[side]);
    }
  });

  it.each(QUESTIONS)("are kept clear by %s", async (_name, element, press) => {
    setWidth(width);
    const question = await asked(onDevice(element()), press);

    const [title, last] = [question.getByRole("header"), question.getAllByRole("button").at(-1)!];
    for (const side of SIDES) {
      expect(kept(title, side)).toBeGreaterThanOrEqual(edge[side]);
      expect(kept(last, side)).toBeGreaterThanOrEqual(edge[side]);
    }
  });

  it.each(SCREENS)("are kept clear by %s", async (_name, element) => {
    setWidth(width);
    await renderIn(onDevice(element()));

    const page = screen.getByTestId("shell-page");
    const bar = screen.getByLabelText("Main navigation");
    expect(kept(page, "Top")).toBeGreaterThanOrEqual(EDGES.top);
    expect(kept(page, "Right")).toBeGreaterThanOrEqual(EDGES.right);
    // On a phone the bar is under the page, on a tablet the rail is left of it.
    const [under, beside] = width === PHONE ? [bar, page] : [page, bar];
    expect(kept(under, "Bottom")).toBeGreaterThanOrEqual(EDGES.bottom);
    expect(kept(beside, "Left") + (width === PHONE ? 0 : EDGES.left)).toBeGreaterThanOrEqual(EDGES.left);
  });
});

// A text that is as wide as its words can be measured a hair too narrow, and then its last word falls on a line that is not
// drawn: "No schedule is". So a text of the empty half is as wide as the half lets it be, and stands in its middle.
describe.each(["en", "vi"] as const)("the empty half beside a list (%s)", (locale) => {
  const EMPTY = SCREENS.filter(([name]) => ["Schedules", "Agents", "Live", "Activity"].includes(name));
  it.each([
    ...EMPTY,
    ...(
      [
        ["Choose a chat", "It opens here, beside the list."],
        ["Settings", "Choose a setting to open it here."],
        ["Computers", "The computer you choose opens here."],
      ] as const
    ).map(([title, text]): (typeof SCREENS)[number] => [title, () => framed("/chat", <BesideList list={<View />} hint={{ icon: "message", title, text }} />)]),
  ])("draws its title and its text whole: %s", async (_name, element) => {
    setWidth(LANDSCAPE);
    await renderIn(element(), "light", locale);
    const hint = within(screen.getByTestId("detail-pane")).getByTestId("pane-hint");
    const texts = [within(hint).getByRole("header"), ...hint.queryAll((node) => node.type === "Text" && node.props.accessibilityRole !== "header")];
    expect(texts).toHaveLength(2);
    for (const text of texts) {
      expect(styleOf(text).textAlign).toBe("center");
      expect(text.props.numberOfLines).toBeUndefined();
      for (let node = text; node !== hint; node = node.parent as Node) {
        const own = styleOf(node);
        const wide = own.width === "100%" || (own.alignSelf ?? styleOf(node.parent as Node).alignItems ?? "stretch") === "stretch";
        expect([wide, own.width ?? "100%"]).toEqual([true, "100%"]);
      }
    }
  });
});

describe.each(["en", "vi"] as const)("at the largest text of the app and of the phone (%s)", (locale) => {
  const large = (width: number) => {
    const window = { width, height: 844, scale: 2, fontScale: 3.571 };
    Dimensions.set({ window, screen: window });
  };
  it.each([...SCREENS, ...SHEETS])("no word of the title of %s breaks", async (_name, element) => {
    for (const width of [320, 411]) {
      large(width);
      await renderIn(<TextScaleContext.Provider value={appTextScale.largest}>{element()}</TextScaleContext.Provider>, "light", locale);
      const title = screen.getAllByRole("header")[0]!;
      const words = title.children.filter((child) => typeof child === "string").join("");
      expect(words).not.toBe("");
      expect(wordWidth(words) * drawnSize(title, 3.571)).toBeLessThanOrEqual(width - kept(title, "Left") - kept(title, "Right"));
      await cleanup();
    }
  });
});

/** Whole width, as high and as round as the design has a button at the foot of a sheet. */
const FOOT = { alignSelf: "stretch", borderRadius: radius.xl, minHeight: app.search };

describe("the buttons at the foot", () => {
  it.each(QUESTIONS)("reach over the whole width of %s on a phone, one under the other", async (_name, element, press) => {
    const question = await asked(element(), press);
    const buttons = question.getAllByRole("button").slice(1);
    const own = buttons.filter((button) => FOOT.minHeight === styleOf(button).minHeight);
    expect(own.length).toBeGreaterThan(0);
    // The last ones are the answers; what is in the question itself keeps its shape.
    expect(buttons.slice(-own.length)).toEqual(own);
    for (const button of own) {
      expect(styleOf(button)).toMatchObject(FOOT);
    }
    // Lines that wrap are as wide as their widest button, and not as the question.
    expect(styleOf(own[0]!.parent as Node)).toMatchObject({ flexDirection: "column-reverse", flexWrap: "nowrap" });
  });

  it.each(QUESTIONS)("stand in a row at the end of %s on a tablet", async (_name, element, press) => {
    setWidth(LANDSCAPE);
    const question = await asked(element(), press);
    const last = question.getAllByRole("button").at(-1)!;
    expect(styleOf(last)).toMatchObject({ alignSelf: "flex-start", minHeight: target.touch });
    expect(styleOf(last.parent as Node)).toMatchObject({ flexDirection: "row", justifyContent: "flex-end" });
  });

  it.each([PHONE, LANDSCAPE])("offer the same Cancel, with its edge, before Halt, Delete and Forget (%i points)", async (width) => {
    setWidth(width);
    const looks: unknown[] = [];
    for (const name of ["the question before Halt", "the question before Delete", "the question before Forget of a computer"]) {
      const [, element, press] = QUESTIONS.find((one) => one[0] === name)!;
      looks.push(styleOf((await asked(element(), press)).getByRole("button", { name: "Cancel" })));
      await cleanup();
    }
    expect((looks[0] as ViewStyle).borderColor).not.toBe("transparent");
    expect(looks).toEqual([looks[0], looks[0], looks[0]]);
  });

  it.each([
    ["More", SHEETS[0]![1], ["Reset the order"]],
    ["New schedule", () => addingPicture(), ["Create"]],
    ["the form of New agent", () => newAgent(blankAgent), ["Create"]],
    ["Edit agent", () => settings(EDITING), ["Save"]],
    ["Computers", () => framed("/chat", chats(), { sheet: "computers" }), ["Pair a computer", "Manage computers"]],
  ] as [string, () => ReactElement, string[]][])("reach over the whole width of the sheet %s, at every width", async (_name, element, labels) => {
    for (const width of [PHONE, LANDSCAPE]) {
      setWidth(width);
      await renderIn(element());
      for (const label of labels) {
        expect(styleOf(within(screen.getByTestId("bottom-sheet")).getByRole("button", { name: label }))).toMatchObject(FOOT);
      }
      await cleanup();
    }
  });
});

// What a window that the system slides in can leave behind on iOS stands in window.tsx.
describe("no window of the app is moved by the system on iOS", () => {
  const motions = () => [...JSON.stringify(screen.toJSON()).matchAll(/"animationType":"(\w+)"/g)].map((found) => found[1]);

  it.each(SHEETS)("%s", async (_name, element) => {
    await renderIn(element());
    expect(motions()).toEqual(["none"]);
  });

  it.each(QUESTIONS)("%s", async (_name, element, press) => {
    await asked(element(), press);
    expect(motions()).toEqual(["none"]);
  });
});

// Which button waits for the panel and for the time of a double tap goes by its look (HALT-R5): only one that changes nothing is
// without a filled one.
describe("every button of a question that changes something waits", () => {
  const HARMLESS = ["Cancel", "Close", "No"];

  it.each(QUESTIONS)("%s", async (_name, element, press) => {
    const foot = await asked(element(), press);
    const nameOf = (button: Node) => (button.props.accessibilityLabel as string | undefined) ?? iosName(button);
    const { primary, danger } = themes.light.action;
    const early = foot.getAllByRole("button").filter((button) => !new Set<unknown>([primary, danger]).has(styleOf(button).backgroundColor));
    expect(early.map(nameOf).filter((name) => !HARMLESS.includes(name))).toEqual([]);
  });
});

describe("an open keyboard", () => {
  const BOTTOM = 750;
  const TOP = 500;
  const platform = Platform.OS;
  let listeners: [string, (event: KeyboardEvent) => void][] = [];

  beforeEach(() => {
    Platform.OS = "android";
    listeners = [];
    jest.spyOn(Keyboard, "addListener").mockImplementation((name, listener) => {
      listeners.push([name, listener as never]);
      return { remove: noop } as never;
    });
    jest.spyOn(View.prototype as never, "measureInWindow").mockImplementation(((done: (...of: number[]) => void) => done(0, 0, PHONE, BOTTOM)) as never);
  });
  afterEach(() => {
    Platform.OS = platform;
  });

  it.each([
    ["the message box and Send of New chat", SCREENS[2]![1], ["Message", "Send"]],
    ["the search of Chats", SCREENS[1]![1], ["Search chats"]],
    ["the search of Agents", () => listPicture(), ["Find an agent"]],
    ["the search of Schedules", () => schedulesPicture(), ["Search schedules"]],
    ["the boxes of New schedule", () => addingPicture(), ["Name", "Task"]],
    ["the boxes and Create of New agent", () => newAgent(blankAgent), ["Name", "What it does", "Create"]],
    ["the boxes and Save of Edit agent", () => settings(EDITING), ["Name", "What it does", "Save"]],
    ["the soul and Save", () => pagePicture({ place: "soul", soul: { ui: { ...initialSoulUi, draft: "Be brief." } } }), ["Who it is and how it speaks", "Save"]],
    ["the title and Save of Rename", () => chatAsks(RENAME), ["Title", "Save"]],
    ["the search of Search or start new", () => <FeedPicture start={{ query: "re", typing: true }} />, ["Search or start new"]],
  ] as const)("does not cover %s", async (_name, element, labels) => {
    await renderIn(element());
    await act(async () => {
      listeners.filter(([name]) => name === "keyboardDidShow").forEach(([, listener]) => listener({ endCoordinates: { screenX: 0, screenY: TOP, width: PHONE, height: 300 } } as KeyboardEvent));
    });

    for (const label of labels) {
      const node = screen.queryAllByLabelText(label).at(-1) ?? screen.getByRole("button", { name: label });
      expect(kept(node, "Bottom")).toBeGreaterThanOrEqual(BOTTOM - TOP);
    }
  });
});

describe("the questions of this file", () => {
  it("are all that the app asks", () => {
    const files = readdirSync(join(__dirname, "../../.."), { recursive: true, encoding: "utf8" }).filter((file) => file.endsWith(".tsx") && !file.includes("__tests__") && !file.includes("primitives"));
    const uses = files.flatMap((file) => readFileSync(join(__dirname, "../../..", file), "utf8").match(/<Dialog$|<Dialog\s/gm) ?? []);
    expect(uses).toHaveLength(QUESTIONS.length);
  });
});

describe.each(["en", "vi"] as const)("the name of a row (%s)", (locale) => {
  const ROWS: [string, () => ReactElement, string, { en: string[]; vi: string[] }][] = [
    ["a chat that waits", SCREENS[1]![1], "Morning check", { en: ["Asks for your approval"], vi: ["Đang xin bạn duyệt"] }],
    ["a chat on the Feed", SCREENS[0]![1], "Morning check", { en: ["Asks for your approval"], vi: ["Đang xin bạn duyệt"] }],
    ["an agent that is off", SHEETS[3]![1], "Risk watcher", { en: ["Off"], vi: ["Tắt"] }],
    ["a harness that is signed out", SHEETS[5]![1], "Antigravity", { en: ["Sign in on the PC"], vi: ["Đăng nhập trên PC"] }],
    ["an agent of the list that is off", () => listPicture(), "Risk analyst", { en: ["Off"], vi: ["Tắt"] }],
    ["a schedule that is off", () => schedulesPicture(), "Friday review", { en: ["Off"], vi: ["Tắt"] }],
    ["a schedule whose last run failed", () => schedulesPicture(), "Data check", { en: ["Last run failed"], vi: ["Lần chạy gần nhất bị lỗi"] }],
    ["a live account", () => livePicture(), "binance:main", { en: ["Live"], vi: ["Live"] }],
    ["a sandbox account that was signed out", () => livePicture(), "bybit-sandbox:test", { en: ["Sandbox", "Needs sign-in"], vi: ["Sandbox", "Cần đăng nhập"] }],
    ["a halted account", () => livePicture(), "okx:main", { en: ["Live", "Halted"], vi: ["Live", "Đã Halt"] }],
    ["an unread alert", () => activity(), "binance:main", { en: ["Unread"], vi: ["Chưa đọc"] }],
  ];

  it.each(ROWS)("holds the state of %s", async (_name, element, title, words) => {
    await renderIn(element(), "light", locale);
    const names = screen.getAllByRole("button").map((row) => iosName(row as never)).filter((name) => name.includes(title));
    expect(names.length).toBeGreaterThan(0);
    for (const word of words[locale]) {
      expect(names.join("\n")).toContain(word);
    }
  });
});

describe.each(["ios", "android"] as const)("a picture is no part of the name of a button on %s", (os) => {
  const platform = Platform.OS;
  afterEach(() => {
    Platform.OS = platform;
  });

  it.each([...SCREENS, ...SHEETS])("%s", async (_name, element) => {
    Platform.OS = os;
    await renderIn(element());
    const names = screen.queryAllByRole("button").filter((button) => !button.props.accessibilityLabel).map((button) => (os === "ios" ? iosName(button) : androidName(button)));
    expect(names.filter((name) => name.includes("\uFFFC"))).toEqual([]);
  });
});

describe("a screen with nothing in it", () => {
  it.each([
    ["the Feed", () => <FeedPicture data={{ chats: fullState(EMPTY_CHATS, NOW_ISO) }} />, false],
    ["Chats", () => framed("/chat", chats([], EMPTY_CHATS)), true],
    ["a search of Chats", () => framed("/chat", chats([{ type: "query", value: "zzz" }])), true],
    ["New chat without an agent", () => framed("/chat?new=1", newChat({ agents: [] })), true],
    ["Agents", () => listPicture({ state: fullState({ items: [] }, NOW_ISO), chats: [] }), true],
    ["a search of Agents", () => listPicture({ ui: { ...initialAgentsUi, query: "zzz" } }), true],
    ["Schedules", () => schedulesPicture({ state: fullState(schedulesOf([]), NOW_ISO) }), true],
    ["Live", () => livePicture({ state: fullState([], NOW_ISO) }), true],
    ["Activity", () => activity({ state: fullState(activityOf([]), NOW_ISO) }), true],
    ["Usage", () => usage(emptyState(usageOf({ today: answer([]), week: answer([]), month: answer([]) }), NOW_ISO)), true],
  ] as const)("says so in the one way the app has, in the middle: %s", async (_name, element, empty) => {
    await renderIn(element());
    const hints = screen.queryAllByTestId("pane-hint");
    expect(hints).toHaveLength(empty ? 1 : 0);
    for (const hint of hints) {
      expect(styleOf(hint)).toMatchObject({ alignItems: "center", flexGrow: 1, justifyContent: "center" });
    }
  });
});

describe("the words of the app on a small phone", () => {
  // At the largest size of the app. Text that the system enlarges on top of it may end a one-line state in an ellipsis: the
  // mark of the row says the same.
  /** A bold letter of the system font is about 0.56 of its size wide. */
  const LETTER = 0.56;
  /** The sides of a page or of a sheet. */
  const MARGINS = 2 * space[5];
  /** The badge in front of a line that may be cut, with its gap. */
  const LEAD = target.touch + space[3];
  const VIETNAMESE = new Set(Object.values(vi).flat());

  const lines = (): { text: string; size: number; most: number }[] =>
    screen.container.queryAll((node) => node.type === "Text").flatMap((node) => {
      const text = node.children.filter((child): child is string => typeof child === "string").join("");
      const { fontSize = 14 } = styleOf(node as never);
      return text ? [{ text, size: fontSize * appTextScale.largest, most: Number(node.props.numberOfLines ?? 0) }] : [];
    });

  const ALL = [...SCREENS, ...SHEETS].map(([name, element]): (typeof QUESTIONS)[number] => [name, element, ""]);
  it.each([...ALL, ...QUESTIONS])("fit on %s, in Vietnamese at the largest size", async (_name, element, press) => {
    for (const width of [320, 360, 390, 411]) {
      setWidth(width);
      await renderIn(element(), "light", "vi");
      if (press) {
        await fireEvent.press(screen.getByRole("button", { name: String(vi[press]) }));
      }
      const own = lines().filter(({ text }) => VIETNAMESE.has(text));
      expect(own.length).toBeGreaterThan(0);
      const cut = own.filter(({ text, size, most }) => {
        const letters = size * LETTER;
        const longest = Math.max(...text.split(" ").map((word) => word.length)) * letters;
        // A line that wraps needs room for its longest word; one that may be cut needs room for all of it.
        return longest > width - MARGINS || (most > 0 && text.length * letters > most * (width - MARGINS - LEAD));
      });
      expect(cut).toEqual([]);
      await cleanup();
    }
  });
});
