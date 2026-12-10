import type { ScreenState } from "../../design/contract/common";
import { Stack, StatBar, type BarStat, type IconName } from "../../design/primitives";
import { formatCount, formatMoney, formatPercent } from "../shared/format";
import { alertsForbidden } from "./alertsModel";
import { ErrorNotice } from "./ErrorNotice";
import { liveSummary } from "./home";
import { CARD_TITLE, liveCounts, type OverviewCards } from "./overview";

// The figures of Home: the accounts that trade, paper and the unread alerts. Each is a view of its own ScreenState.
// The PC has a fourth, the jobs running; the phone cannot read the jobs (Spec 30 section 6.10), so it has none.

type FigureKey = "paper" | "alerts";

/** One figure from its source: a bar where the number will be while it loads, "-" when it failed. */
function figure<T>(label: string, state: ScreenState<T>, read: (data: T) => Pick<BarStat, "value" | "note" | "tone">): BarStat {
  if (state.data !== null) {
    return { label, ...read(state.data) };
  }
  return state.status === "loading" ? { label, value: "...", loading: true } : { label, value: "-", note: "did not load" };
}

/** What matters now, each opening where it is explained: the accounts that trade, paper and the unread alerts. The
 * alerts figure is hidden while the PC answers FORBIDDEN_COMMAND for `alerts list` (Spec 16 section 18.3). */
export function Figures({ cards, onOpen, onRetry }: { cards: OverviewCards; onOpen: (address: string) => void; onRetry: (card: FigureKey) => void }) {
  const alerts = !alertsForbidden(cards.alerts);
  // The accounts have their list under the figures, which says its own failure.
  const failed = (["paper", "alerts"] as const).filter((key) => cards[key].data === null && cards[key].status === "error" && (key !== "alerts" || alerts));
  const items: BarStat[] = [
    {
      ...figure("Live accounts", cards.live, (accounts) => ({
        value: String(accounts.length),
        note: accounts.length === 0 ? undefined : liveSummary(accounts),
        tone: liveCounts(accounts).halted > 0 ? "danger" : undefined,
      })),
      onPress: () => onOpen("/trading"),
      openLabel: "Open Live trading",
    },
    {
      ...figure("Paper", cards.paper, (paper) => ({
        value: PAPER_STATE[paper.state].label,
        note: paper.state === "none" ? undefined : `equity ${formatMoney(paper.equity)}, drawdown ${formatPercent(paper.drawdown)}`,
      })),
      onPress: () => onOpen("/paper"),
      openLabel: "Open Paper",
    },
    ...(alerts
      ? [
          {
            ...figure("Unread alerts", cards.alerts, (counts) => ({
              value: formatCount(counts.unread),
              note: counts.worst ? `worst ${counts.worst}` : undefined,
              tone: counts.worst === "critical" ? ("danger" as const) : undefined,
            })),
            onPress: () => onOpen("/alerts"),
            openLabel: "Open Alerts",
          },
        ]
      : []),
  ];
  return (
    <Stack gap={2}>
      <StatBar label="Now" items={items} tiles />
      {failed.map((key) => (
        <ErrorNotice
          key={key}
          title={`${CARD_TITLE[key]} did not load`}
          error={cards[key].error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={() => onRetry(key)}
        />
      ))}
    </Stack>
  );
}

const PAPER_STATE = {
  running: { label: "Running", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
  stopped: { label: "Stopped", tone: "muted" },
  none: { label: "None", tone: "muted" },
} as const;

export const ACCOUNT_STATUS = {
  live: { label: "Trading", tone: "success", dot: true },
  ready: { label: "Ready", tone: "info", dot: true },
  halted: { label: "Halted", tone: "danger", dot: false },
  needs_auth: { label: "Needs authorization", tone: "warning", dot: false },
} as const;

export interface Shortcut {
  label: string;
  icon: IconName;
  address: string;
}

/** The ways into the other views that the phone has. The runs board of Schedules is not one of them (Spec 30 section
 * 6.10); what the PC alone has (Strategies, Orders, Positions, New alpha, Download data) is left out. */
export const SHORTCUTS: readonly Shortcut[] = [
  { label: "Alphas", icon: "flask", address: "/alphas" },
  { label: "Runs", icon: "runs", address: "/runs" },
  { label: "Data", icon: "database", address: "/datasets" },
  { label: "Live trading", icon: "zap", address: "/trading" },
  { label: "Bots", icon: "bot", address: "/bots" },
  { label: "Chat", icon: "message", address: "/chat" },
];
