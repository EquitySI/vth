import type { ScreenState } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import { Badge, Button, Card, Grid, Notice, RowList, Stack, StatBar, Text, type BarStat } from "../../design/primitives";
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

/** What matters now, each opening where it is explained: the accounts that trade, paper, the jobs and the unread alerts
 * (D-128). The alerts figure is hidden while the PC answers `FORBIDDEN_COMMAND` for `alerts list` (Spec 16 section 18.3). */
export function Figures({
  cards,
  liveAddress,
  onOpen,
  onShowJobs,
  onRetry,
}: {
  cards: OverviewCards;
  /** Where the Live accounts figure opens: Live, or the account center while Live is not built. */
  liveAddress: string;
  onOpen: (address: string) => void;
  onShowJobs: () => void;
  onRetry: (card: CardKey) => void;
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
      onPress: () => onOpen("/paper"),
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

// --- Paper and live accounts ------------------------------------------------------------------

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

/** The live accounts with their status and their Sandbox or Live money badge, and Halt on each one not halted yet
 * (it asks first, with the halt sheet of the app); Open goes to the account center. */
export function LiveCard({ state, onRetry, onOpen, onHalt, says }: CardProps<LiveAccount[]> & { onHalt: (key: string) => void; says?: boolean | undefined }) {
  const counts = liveCounts(state.data ?? []);
  return (
    <CardFrame
      title="Live accounts"
      state={state}
      onRetry={onRetry}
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
                      icon={account.status === "halted" ? "halt" : account.status === "needs_auth" ? "key" : undefined}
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

// --- Shortcuts --------------------------------------------------------------------------------

export interface Shortcut {
  label: string;
  icon: Parameters<typeof Button>[0]["icon"];
  address: string;
}

/** The ways into the other views, then the two things most often started from here (Spec 16 section 18.3). */
export const SHORTCUTS: readonly Shortcut[] = [
  { label: "Alphas", icon: "flask", address: "/research/alphas" },
  { label: "Strategies", icon: "merge", address: "/research/strategies" },
  { label: "Runs", icon: "runs", address: "/research/runs" },
  { label: "Data", icon: "database", address: "/research/datasets" },
  { label: "Live trading", icon: "zap", address: "/live" },
  { label: "Orders", icon: "send", address: "/trading/orders" },
  { label: "Positions", icon: "layers", address: "/trading/positions" },
  { label: "Bots", icon: "bot", address: "/agents" },
  { label: "Chat", icon: "message", address: "/chat" },
  { label: "Schedules", icon: "calendar", address: "/agents/schedules" },
  { label: "New alpha", icon: "plus", address: "/research/alphas/new" },
  { label: "Download data", icon: "download", address: "/research/datasets/download" },
];

export function ShortcutsCard({
  onOpen,
  onGenerate,
  generate,
  exists,
}: {
  onOpen: (address: string) => void;
  onGenerate: () => void;
  /** Generate examples: on while idle, off while a run goes, absent once the examples exist. */
  generate: "on" | "off" | "none";
  /** Whether the app has a screen at this address: a view still to be built is not offered. */
  exists: (address: string) => boolean;
}) {
  return (
    <Card title="Go to">
      <Grid min={150} gap={2}>
        {SHORTCUTS.filter((shortcut) => exists(shortcut.address)).map((shortcut) => (
          <Button key={shortcut.address} label={shortcut.label} icon={shortcut.icon} variant="secondary" fill onPress={() => onOpen(shortcut.address)} />
        ))}
        {generate === "none" ? null : <Button label="Generate examples" icon="sparkles" variant="secondary" fill disabled={generate === "off"} onPress={onGenerate} />}
      </Grid>
    </Card>
  );
}
