import type { ScreenState } from "../../design/contract/common";
import type { ResearchPulse } from "../../design/contract/overview";
import { Avatar, Badge, Button, ProgressBar, RowList, Stack, Text } from "../../design/primitives";
import { OpenLink } from "../research-home/parts";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatRatio, plural } from "../shared/format";
import { CardFrame } from "./CardFrame";
import type { HomeAgents, JobLine } from "./more";

// The cards of Home besides the accounts and the latest runs: the agents, the jobs and the week's research. Each one is
// its own source, so one that fails never empties the others.

interface CardProps<T> {
  state: ScreenState<T>;
  onRetry: () => void;
  onOpen: (address: string) => void;
  updated?: boolean | undefined;
}

// --- Agents -----------------------------------------------------------------------------------

/** The line under the card's heading: how many reply now, of how many. */
export function agentsLine(agents: Pick<HomeAgents, "total" | "replying">): string {
  return agents.replying === 0 ? `${plural(agents.total, "agent")}, none replying now` : `${formatCount(agents.replying)} of ${plural(agents.total, "agent")} replying now`;
}

export function AgentsCard({ state, onRetry, onOpen, updated }: CardProps<HomeAgents>) {
  const now = useNow();
  return (
    <CardFrame
      title="Agents"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={<OpenLink context="Agents" address="/agents" onOpen={onOpen} />}
      empty={<Text tone="muted">No agents yet. Make one under Agents.</Text>}
    >
      {(agents) => (
        <Stack gap={2}>
          <Text tone="muted" size="sm">
            {agentsLine(agents)}
          </Text>
          <RowList
            label="Agents"
            items={agents.rows.map((agent) => ({
              id: agent.id,
              primary: (
                <Stack direction="row" gap={2} align="center">
                  <Avatar name={agent.name} size={24} status={agent.replying ? "replying" : agent.enabled ? undefined : "off"} />
                  <Text weight="medium" nowrap>
                    {agent.name}
                  </Text>
                </Stack>
              ),
              secondary: agent.replying ? "Replying now" : !agent.enabled ? "Off" : agent.last_turn ? `Last turn ${formatAgo(agent.last_turn, now)}` : "No turn yet",
              trailing: agent.replying ? <Badge label="Replying" tone="info" dot /> : undefined,
              onPress: () => onOpen(`/agents/${encodeURIComponent(agent.id)}`),
              openLabel: `Open agent ${agent.name}`,
              action: agent.enabled ? (
                <Button size="sm" variant="ghost" icon="message" label="Chat" context={agent.name} onPress={() => onOpen(`/chat?bot=${encodeURIComponent(agent.id)}`)} />
              ) : undefined,
              actionAt: "end" as const,
            }))}
          />
        </Stack>
      )}
    </CardFrame>
  );
}

// --- Jobs -------------------------------------------------------------------------------------

const JOB_KIND: Record<string, string> = {
  backtest: "Backtest",
  optimization: "Optimization",
  download: "Download",
  compare: "Compare",
  check: "Check",
  examples: "Examples",
  paper: "Paper",
  live: "Live feed",
  update: "Update",
  chat: "Chat",
};

/** A job's kind in a word: a strategy's job says Strategy, a kind the app does not know says its own name. */
export function jobKind(kind: string): string {
  return JOB_KIND[kind] ?? (kind.startsWith("strategy_") ? "Strategy" : kind);
}

/** The jobs that run or wait, each with its progress and Cancel. */
export function JobsCard({
  state,
  onRetry,
  onOpen,
  onShowAll,
  onCancel,
  updated,
}: CardProps<JobLine[]> & { onShowAll: () => void; onCancel: (id: string) => unknown }) {
  return (
    <CardFrame
      title="Jobs"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<Button label="Open" context="Jobs" variant="ghost" size="sm" icon="arrowRight" needsMain={false} onPress={onShowAll} />}
      empty={<Text tone="muted">Nothing is running. Backtests, optimizations and downloads show here while they work.</Text>}
    >
      {(jobs) => (
        <RowList
          label="Jobs"
          items={jobs.map((job) => ({
            id: job.id,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Badge label={jobKind(job.kind)} tone="muted" quiet />
                <Text weight="medium" nowrap>
                  {job.label}
                </Text>
              </Stack>
            ),
            trailing: job.state === "queued" ? <Badge label="Queued" tone="muted" /> : <Text variant="mono">{`${job.progress}%`}</Text>,
            onPress: job.link ? () => onOpen(job.link ?? "/") : undefined,
            openLabel: job.link ? `Open ${job.label}` : undefined,
            action: <Button size="sm" variant="ghost" label="Cancel" context={job.label} kind="write" needsMain={false} onPress={() => onCancel(job.id)} />,
            actionAt: "end" as const,
            below: job.state === "running" ? <ProgressBar label={`${job.label}: ${job.progress}%`} value={job.progress / 100} /> : undefined,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- The week's research ----------------------------------------------------------------------

/** The runs of the week in words: done and failed always, running when some run. */
export function weekLine(week: ResearchPulse["week"]): string {
  const running = week.running > 0 ? `, ${formatCount(week.running)} running` : "";
  return `${formatCount(week.succeeded)} done, ${formatCount(week.failed)} failed${running}`;
}

export function PulseCard({ state, onRetry, onOpen, updated }: CardProps<ResearchPulse>) {
  return (
    <CardFrame
      title="Research pulse"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<OpenLink context="Research" address="/research/summary" onOpen={onOpen} />}
      empty={<Text tone="muted">Nothing counted yet. Run a backtest or download data to see the week here.</Text>}
    >
      {(pulse) => (
        <RowList
          label="Research pulse"
          items={[
            {
              id: "best",
              primary: <Text weight="medium">Best alpha this week</Text>,
              secondary: pulse.best ? `${pulse.best.alpha}, Sharpe ${formatRatio(pulse.best.sharpe)}` : "No successful backtest this week",
              trailing: pulse.best ? <Text variant="mono">{pulse.best.run}</Text> : undefined,
              onPress: pulse.best ? () => onOpen(`/research/runs/${encodeURIComponent(pulse.best?.run ?? "")}`) : undefined,
              openLabel: pulse.best ? `Open run ${pulse.best.run}` : undefined,
            },
            {
              id: "runs",
              primary: <Text weight="medium">Runs this week</Text>,
              secondary: weekLine(pulse.week),
              trailing: <Text variant="mono">{formatCount(pulse.week.runs)}</Text>,
              onPress: () => onOpen("/research/runs"),
              openLabel: "Open Runs",
            },
            {
              id: "data",
              primary: <Text weight="medium">Datasets</Text>,
              secondary: pulse.stale.length > 0 ? pulse.stale.map((entry) => entry.id).join(", ") : pulse.datasets === 1 ? "The dataset is up to date" : `All ${plural(pulse.datasets, "dataset")} are up to date`,
              trailing:
                pulse.stale.length === 0 ? (
                  <Badge label="Up to date" tone="success" icon="check" />
                ) : (
                  <Badge label={`${formatCount(pulse.stale.length)} stale`} tone="warning" icon="clock" />
                ),
              onPress: () => onOpen("/research/datasets"),
              openLabel: "Open Data",
            },
          ]}
        />
      )}
    </CardFrame>
  );
}
