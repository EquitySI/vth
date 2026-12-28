import type { ScreenState } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import { Badge, Button, FigureStrip, Notice, RowList, Stack, Text, type BarStat } from "../../design/primitives";
import { formatCount, formatMoney, formatPercent, plural } from "../shared/format";
import { alertsForbidden } from "./alertsModel";
import { CardFrame } from "./CardFrame";
import { ErrorNotice } from "./ErrorNotice";
import { canHalt, liveSummary } from "./home";
import { CARD_TITLE, liveCounts, type CardKey, type OverviewCards } from "./overview";

// The figures and cards of Home. Each one is a view of its own ScreenState.

export interface CardProps<T> {
  state: ScreenState<T>;
  onRetry: () => void;
  onOpen: (address: string) => void;
}

// --- The figures ------------------------------------------------------------------------------

/** One figure from its source: a bar where the number will be while it loads, "-" when it failed. */
function figure<T>(label: string, state: ScreenState<T>, read: (data: T) => Pick<BarStat, "value" | "note" | "tone">): BarStat {
  if (state.data !== null) {
    return { label, ...read(state.data) };
  }
  return state.status === "loading" ? { label, value: "...", loading: true } : { label, value: "-", note: "did not load" };
}

/** What matters now, each opening where it is explained: the accounts that trade, paper, the jobs, the unread alerts
 * (D-128) and the agents replying now. The alerts figure is hidden while the PC answers `FORBIDDEN_COMMAND` for
 * `alerts list` (Spec 16 section 18.3). */
export function Figures({
  cards,
  liveAddress,
  onOpen,
  onShowJobs,
  onRetry,
  agents = false,
}: {
  cards: OverviewCards;
  /** Where the Live accounts figure opens: Live, or the account center while Live is not built. */
  liveAddress: string;
  onOpen: (address: string) => void;
  onShowJobs: () => void;
  onRetry: (card: CardKey) => void;
  /** Home reads the agents: their figure ends the line (their card says its own failure). */
  agents?: boolean | undefined;
}) {
  const alerts = !alertsForbidden(cards.alerts);
  // The accounts have their card under the figures, which says its own failure.
  const failed = (["paper", "jobs", "alerts"] as const).filter((key) => cards[key].data === null && cards[key].status === "error" && (key !== "alerts" || alerts));
  const items: BarStat[] = [
    {
      ...figure("Live accounts", cards.live, (accounts) => ({
        value: String(accounts.length),
        note: accounts.length === 0 ? undefined : liveSummary(accounts),
        tone: liveCounts(accounts).halted > 0 ? "danger" : undefined,
      })),
      onPress: () => onOpen(liveAddress),
      openLabel: "Open Live trading",
    },
    {
      ...figure("Paper", cards.paper, (paper) => ({
        value: PAPER_STATE[paper.state].label,
        note: paper.state === "none" ? undefined : `equity ${formatMoney(paper.equity)}, drawdown ${formatPercent(paper.drawdown)}`,
      })),
      onPress: () => onOpen("/research/runs?kind=paper"),
      openLabel: "Open Paper",
    },
    {
      ...figure("Jobs running", cards.jobs, (jobs) => ({ value: String(jobs.running), note: jobs.queued > 0 ? `${jobs.queued} queued` : undefined })),
      onPress: onShowJobs,
      openLabel: "Show jobs",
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
    ...(agents
      ? [
          {
            ...figure("Agents replying now", cards.agents, (list) => ({ value: formatCount(list.replying), note: `of ${plural(list.total, "agent")}` })),
            onPress: () => onOpen("/agents"),
            openLabel: "Open Agents",
          },
        ]
      : []),
  ];
  return (
    <Stack gap={2}>
      <FigureStrip label="Now" items={items} />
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

// --- Paper and live accounts ------------------------------------------------------------------

export const PAPER_STATE = {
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
  unavailable: { label: "Not available", tone: "warning", dot: false },
} as const;

/** The live accounts with their status and their Sandbox or Live money badge, and Halt on each one not halted yet
 * (it asks first, with the halt sheet of the app); Open goes to the account center. */
export function LiveCard({
  state,
  onRetry,
  onOpen,
  onHalt,
  says,
  updated,
}: CardProps<LiveAccount[]> & { onHalt: (key: string) => void; says?: boolean | undefined; updated?: boolean | undefined }) {
  const counts = liveCounts(state.data ?? []);
  return (
    <CardFrame
      title="Live accounts"
      state={state}
      onRetry={onRetry}
      updated={updated}
      says={says}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<Button label="Open" context="Accounts" variant="ghost" size="sm" icon="arrowRight" onPress={() => onOpen("/live/accounts")} />}
      empty={<Text tone="muted">No accounts yet. Add one under Accounts to see it here.</Text>}
    >
      {(accounts) => (
        <Stack gap={2}>
          {counts.halted > 0 ? (
            <Notice tone="danger" icon="halt" title={`${plural(counts.halted, "account")} halted`}>
              Trading is stopped on them. An account stays halted until it is resumed at the PC.
            </Notice>
          ) : null}
          <RowList
            label="Live accounts"
            items={accounts.map((account) => {
              const status = ACCOUNT_STATUS[account.status];
              return {
                id: account.key,
                primary: <Text variant="mono" weight="medium">{account.key}</Text>,
                trailing: (
                  <>
                    {account.environment === "LIVE" ? <Badge label="Live money" tone="warning" icon="wallet" /> : <Badge label="Sandbox" tone="muted" icon="flask" quiet />}
                    <Badge
                      label={status.label}
                      tone={status.tone}
                      dot={status.dot}
                      icon={account.status === "halted" ? "halt" : account.status === "needs_auth" ? "key" : account.status === "unavailable" ? "alert" : undefined}
                    />
                  </>
                ),
                onPress: () => onOpen(`/live/accounts?account=${encodeURIComponent(account.key)}`),
                openLabel: `Open account ${account.key}`,
                // Offered for every account not halted; solid only where orders are going out.
                action: canHalt(account) ? (
                  <Button size="sm" variant={account.status === "live" ? "danger" : "secondary"} icon="halt" label="Halt" context={account.key} popup="dialog" onPress={() => onHalt(account.key)} />
                ) : undefined,
                actionAt: "end" as const,
              };
            })}
          />
        </Stack>
      )}
    </CardFrame>
  );
}
