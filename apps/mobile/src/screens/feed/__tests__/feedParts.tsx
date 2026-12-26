import type { AgentsView } from "../../../design/contract/agents";
import type { Alert, AlertsList } from "../../../design/contract/alerts";
import type { AppPrefs } from "../../../design/contract/appPrefs";
import type { LiveAccount } from "../../../design/contract/overview";
import { noop } from "../../../design/primitives/__tests__/harness";
import { ONE_COMPUTER, READY_AGENTS } from "../../chats/__tests__/entries";
import { COMPUTERS, Frame, NOW_ISO, WORKSTATION, ago } from "../../shared/__tests__/states";
import { fullState } from "../../shared/state";
import { HaltSheet } from "../../trading-shared/HaltSheet";
import { IDLE_HALT, haltReducer, isHaltOpen, type HaltAction } from "../../trading-shared/haltModel";
import type { HaltControls } from "../../trading-shared/useHalt";
import { FeedView, type FeedHandlers } from "../FeedView";
import type { FeedData, StartUi } from "../feed";

// The parts the states of the Feed are drawn with.

export const alert = (id: string, subject: string, minutes: number, over: Partial<Alert> = {}): Alert => ({
  id,
  kind: "run_finished",
  severity: "info",
  subject,
  message: `${subject}: sharpe 1.42`,
  time: ago(minutes),
  read: false,
  read_at: null,
  count: 1,
  ref: "r_1",
  link: "/runs/r_1",
  details: {},
  ...over,
});

export const alertsOf = (items: Alert[], unread = items.length): AlertsList => ({ unread, worst: items.length ? "critical" : null, newest: items[0]?.id ?? null, total: unread, next: null, items });

export const READY_ALERTS = alertsOf([alert("al_3", "okx:main", 20, { severity: "critical" }), alert("al_2", "mom_20", 55, { severity: "warning" }), alert("al_1", "rev_5", 70)], 7);

export const ACCOUNTS: LiveAccount[] = [
  { key: "binance-sandbox:main", environment: "SANDBOX", status: "halted" },
  { key: "fake:main", environment: "SANDBOX", status: "ready" },
  { key: "binance:main", environment: "LIVE", status: "live" },
];

export const readyFeed = (over: Partial<FeedData> = {}): FeedData => ({
  chats: fullState(ONE_COMPUTER, NOW_ISO),
  agents: fullState<AgentsView>(READY_AGENTS, NOW_ISO),
  alerts: fullState(READY_ALERTS, NOW_ISO),
  live: fullState(ACCOUNTS, NOW_ISO),
  computers: fullState([...COMPUTERS], NOW_ISO),
  ...over,
});

/** The one halt after what the person did. */
export function haltAfter(actions: readonly HaltAction[] = [], last: string | null = null): HaltControls {
  const model = actions.reduce(haltReducer, IDLE_HALT);
  return {
    model,
    ask: noop,
    cancel: noop,
    confirm: noop,
    halted: new Set(last === null ? [] : [last]),
    last,
    dismiss: noop,
    sheet: (account) => (isHaltOpen(model) ? <HaltSheet model={model} account={account} onCancel={noop} onConfirm={noop} /> : null),
  };
}

const HANDLERS: FeedHandlers = { onGo: noop, onChat: noop, onAgent: noop, onComputer: noop, onRetry: noop, onStart: noop, onNewChat: noop, onPair: noop };

export interface FeedPictureProps {
  data?: Partial<FeedData>;
  halt?: HaltControls;
  start?: StartUi;
  prefs?: Partial<AppPrefs>;
  handlers?: Partial<FeedHandlers>;
}

export function FeedPicture({ data, halt = haltAfter(), start, prefs, handlers }: FeedPictureProps) {
  return (
    <Frame address="/" prefs={prefs}>
      <FeedView data={readyFeed(data)} current={WORKSTATION.id} halt={halt} start={start ?? null} handlers={{ ...HANDLERS, ...handlers }} />
    </Frame>
  );
}
