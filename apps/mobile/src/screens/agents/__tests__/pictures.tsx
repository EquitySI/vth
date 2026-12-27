import { screen, within } from "@testing-library/react-native";
import type { BotSoul, MemoryList, ScheduleInfo } from "../../../api/types";
import type { AgentRow } from "../../../design/contract/agents";
import { ApiError, type ScreenState } from "../../../design/contract/common";
import type { HarnessRow } from "../../../design/contract/providers";
import { noop } from "../../../design/primitives/__tests__/harness";
import { READY_AGENTS, READY_CHATS } from "../../chats/__tests__/entries";
import { BesideList, useBeside } from "../../shared/BesideList";
import { schedule } from "../../shared/__tests__/botsPc";
import { Frame, NOW, NOW_ISO, TABLET, PHONE, WORKSTATION, ago, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { errorState, fullState, loadingState } from "../../shared/state";
import { AgentPageView, initialAgentUi, type AgentPageViewProps } from "../AgentPageView";
import { initialSoulUi } from "../AgentSoulView";
import { AgentsView, type AgentsViewProps } from "../AgentsView";
import { initialAgentsUi } from "../list";
import type { AgentPageData, AgentPlace } from "../page";
import { SKILLS, TEMPLATES } from "./world";

// What the states of the Agents place are drawn with: the list, and an agent's page over it or beside it.

export const failure = new ApiError({ code: "NETWORK", message: "The computer did not answer.", problems: [], retryable: true, command: null }).view;
export const full = <T,>(data: T): ScreenState<T> => fullState(data, NOW_ISO);
export const failed = <T,>(before?: T): ScreenState<T> => (before === undefined ? errorState<T>(failure) : errorState(failure, full(before)));

const later = (minutes: number): string => new Date(NOW.getTime() + minutes * 60_000).toISOString();

export const SCOUT: AgentRow = { ...READY_AGENTS.items.find((agent) => agent.kind !== "father")!, id: "scout", name: "Scout", description: "Finds ideas for new alphas.", status: "idle", enabled: true, is_head: false, reasoning: null, harness: { name: "claude", model: "sonnet" } };

export const PLANS: ScheduleInfo[] = [
  schedule("morning", { bot_id: "scout", name: "Morning note", trigger_text: "Every weekday at 08:00", next_run_at: later(180), last_run: null }),
  schedule("weekly", { bot_id: "scout", name: "Weekly summary", trigger_text: "Every Friday at 17:00", enabled: false, status: "paused", next_run_at: null, last_run: null }),
];

export const PAGE: AgentPageData = {
  agent: SCOUT,
  department: "Research",
  lead: "Chief of staff",
  chats: [
    { id: "s_idea", title: "Ideas for Friday", home: false, updated_at: ago(5), message_count: 12, schedule_id: null, working: false },
    { id: "s_note", title: "Morning note", home: false, updated_at: ago(60), message_count: 2, schedule_id: "morning", working: false },
    { id: "s_home", title: "Home", home: true, updated_at: ago(200), message_count: 40, schedule_id: null, working: false },
  ],
  needs: [{ id: "ev_1", kind: "approval", title: "Archive 14 finished jobs", at: ago(20), session: "s_idea" }],
  schedules: PLANS,
  skills: 4,
};

export const HARNESSES: HarnessRow[] = [
  {
    id: "claude",
    name: "Claude Code",
    state: "ready",
    models: [
      { id: "sonnet", name: "Sonnet", note: "The everyday choice", levels: ["low", "high"], defaultLevel: "high", isDefault: true },
      { id: "opus", name: "Opus", note: "The deepest reasoning", levels: ["low", "high"], defaultLevel: "high", isDefault: false },
    ],
  } as HarnessRow,
];

export const MEMORY: MemoryList = {
  bot_id: "scout",
  items: [
    { file: "momentum-notes.md", bytes: 12_400, sha256: "b", updated_at: ago(300) },
    { file: "MEMORY.md", bytes: 840, sha256: "a", updated_at: ago(90) },
  ],
  total_bytes: 13_240,
  limit_bytes: 1_048_576,
  over_limit: false,
};
export const SOUL: BotSoul = { bot: "scout", file: "SOUL.md", text: "I look at the numbers first.", bytes: 28, sha256: "a", default: false };

export interface PageDraw extends Partial<Omit<AgentPageViewProps, "skills" | "memory" | "soul">> {
  skills?: Partial<AgentPageViewProps["skills"]>;
  memory?: Partial<AgentPageViewProps["memory"]>;
  soul?: Partial<AgentPageViewProps["soul"]>;
}

/** Names in what is drawn that no list above holds: an initial, a note without its ending, a unit, the text of a note. */
const NAMES = ["CL", "momentum-notes", "KiB", "The computer said no."];

const HANDLERS: AgentPageViewProps["handlers"] = {
  onBack: noop,
  onRetry: noop,
  onPlace: noop,
  onNewChat: noop,
  onOpenChat: noop,
  onComputers: noop,
  onActive: noop,
  onUi: noop,
  onEngine: noop,
  onSaveEdit: noop,
  onDelete: noop,
  onAskRenew: noop,
  onRenew: noop,
  onRunNow: noop,
  onOpenSchedule: noop,
  onAllSchedules: noop,
  onNewSchedule: noop,
};

const drawList = (over: Partial<AgentsViewProps>): AgentsViewProps => ({
  state: full(READY_AGENTS),
  chats: READY_CHATS.items,
  ui: initialAgentsUi,
  onUi: noop,
  onRetry: noop,
  onOpen: noop,
  onNew: noop,
  ...over,
});

const HINT = { icon: "bot", title: "Choose an agent", text: "Its page opens here, beside the list." } as const;

function PageOf({ skills, memory, soul, ...over }: PageDraw) {
  const beside = useBeside("tablet");
  return (
    <AgentPageView
      state={full(PAGE)}
      place="chats"
      ui={initialAgentUi}
      engines={{ harnesses: HARNESSES, loading: false }}
      computer="workstation"
      active={null}
      created={false}
      running={[]}
      beside={beside}
      handlers={HANDLERS}
      skills={{ state: full(SKILLS), query: "", flips: {}, open: null, text: loadingState(), onQuery: noop, onRetry: noop, onOpen: noop, onRetryText: noop, onSwitch: noop, ...skills }}
      memory={{ state: full(MEMORY), file: null, text: loadingState(), onRetry: noop, onFile: noop, onRetryFile: noop, ...memory }}
      soul={{ state: full(SOUL), ui: initialSoulUi, locked: false, onRetry: noop, onDraft: noop, onReload: noop, onOverwrite: noop, onSave: noop, onDiscard: noop, ...soul }}
      {...over}
    />
  );
}

export type Check = (way: Way & { t: (english: string, vietnamese: string) => string }) => void | Promise<void>;

const ways = (element: React.ReactNode, check: Check, data: unknown) =>
  inEveryWay(element, (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }), {
    data: [READY_AGENTS, READY_CHATS, PAGE, HARNESSES, TEMPLATES, NAMES, SKILLS, MEMORY, SOUL, WORKSTATION, data],
    widths: [PHONE, TABLET, 1180],
  });

export type ListDraw = Partial<AgentsViewProps> & { open?: boolean };

/** The list; `open` is the agent beside it. */
export const listPicture = ({ open = false, ...list }: ListDraw = {}) => (
  <Frame address="/agents">
    <BesideList from="tablet" list={<AgentsView {...drawList({ ...list, current: open ? "scout" : undefined })} />} detail={open ? <PageOf /> : undefined} hint={HINT} />
  </Frame>
);
export const listWays = (over: ListDraw, check: Check) => ways(listPicture(over), check, over.state?.data);

/** An agent's page. */
export const pagePicture = (over: PageDraw = {}) => (
  <Frame address="/agents">
    <BesideList from="tablet" list={<AgentsView {...drawList({ current: "scout" })} />} detail={<PageOf {...over} />} hint={HINT} />
  </Frame>
);
export const pageWays = (over: PageDraw, check: Check) => ways(pagePicture(over), check, [over.state?.data, over.skills, over.memory, over.soul, over.ui]);

export const settingsWays = (over: PageDraw, check: Check, place: AgentPlace = "settings") => pageWays({ place, ...over }, check);

/** The rows of a group, as a person reads them. */
export const rowsIn = (label: string): string[] => within(screen.getAllByLabelText(label).at(-1)!).getAllByRole("button").map(textOf);
export const button = (name: string | RegExp) => screen.getByRole("button", { name });
export const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
export { loadingState };
