import type { ScreenState } from "../../design/contract/common";
import type { RecentRun } from "../../design/contract/overview";
import type { Period, ResearchAlphas, ResearchData, ResearchRuns, ResearchStrategies, StrategyPlace } from "../../design/contract/researchHome";
import { Badge, BarChart, Button, CoverageBar, RowList, RowSpark, Stack, Text, dayWords, periodSentence, periodWords, widerPeriod, withPeriod, QUICK_PERIODS, type BarStat } from "../../design/primitives";
import { runState } from "../overview/format";
import { ResultLine } from "../runs/metricColumns";
import { formatAgo, formatCount, formatDate, formatRatio, plural } from "../shared/format";
import { useNow } from "../shared/clock";
import { Frame as CardFrame, OpenLink, Strip, figure, opens } from "./parts";
import { topAlpha, type ProfileUse, type ResearchCards } from "./researchHome";

// The cards and the strip of the Research summary. Each card is its own source: its placeholder while it loads, its own error
// with Try again, its empty text, or its rows. A row opens the view that has the rest of it.

interface CardProps<T> {
  state: ScreenState<T>;
  onRetry: () => void;
  onOpen: (address: string) => void;
  updated?: boolean | undefined;
}

// --- The strip --------------------------------------------------------------------------------

/** The period of the page, and what to do when it holds nothing: widen it to the next range. */
export interface PeriodProps {
  period: Period;
}

/** The runs of the period, counted: runs, failed, running, the alphas that ran and the best Sharpe ratio of their latest runs;
 * then what is not a run: strategies and the data's freshness. A source that failed shows - in its figure; its card says what failed
 * and has the Try again. */
export function ResearchStrip({ cards, period, onOpen }: { cards: ResearchCards; period: Period; onOpen: (address: string) => void }) {
  const best = topAlpha(cards.alphas.data);
  const inside = (address: string) => withPeriod(address, period);
  const items: BarStat[] = [
    opens(
      figure("Runs", cards.runs, (runs) => ({ value: formatCount(runs.week.runs), note: periodWords(period) })),
      onOpen,
      inside("/research/runs"),
      "Open Runs",
    ),
    opens(
      figure("Failed", cards.runs, (runs) => ({
        value: formatCount(runs.week.failed),
        note: `${formatCount(runs.week.succeeded)} done`,
        tone: runs.week.failed > 0 ? "danger" : undefined,
      })),
      onOpen,
      inside("/research/runs?state=failed"),
      "Open the failed runs",
    ),
    opens(
      figure("Running", cards.runs, (runs) => ({ value: formatCount(runs.week.running), note: runs.week.running > 0 ? "now" : "none now" })),
      onOpen,
      inside("/research/runs?state=running"),
      "Open the running runs",
    ),
    opens(
      figure("Alphas that ran", cards.runs, (runs) => ({ value: formatCount(runs.alphas_ran), note: cards.alphas.data ? `of ${formatCount(cards.alphas.data.total)} alphas` : "" })),
      onOpen,
      inside("/research/alphas"),
      "Open Alphas",
    ),
    opens(
      figure("Best Sharpe ratio", cards.alphas, () => (best ? { value: formatRatio(best.sharpe_ratio), note: `${best.name}, ${best.run}` } : { value: "-", note: "no run in the period" })),
      onOpen,
      best ? `/research/runs/${best.run}` : inside("/research/alphas"),
      best ? `Open run ${best.run}` : "Open Alphas",
    ),
    opens(
      figure("Data freshness", cards.data, (data) => ({
        value: data.stale === 0 ? "Up to date" : `${formatCount(data.stale)} stale`,
        note: plural(data.total, "dataset"),
        tone: data.stale > 0 ? "danger" : undefined,
      })),
      onOpen,
      "/research/datasets",
      "Open Data",
    ),
  ];
  return <Strip label="Research now" items={items} />;
}

/** What a card says when the period holds no run: the words, and a button that widens the period to the next range. */
function NoRunsInPeriod({ period, onWiden }: PeriodProps & { onWiden: () => void }) {
  const now = useNow();
  const wider = widerPeriod(period, now);
  const next = wider && wider.kind === "quick" ? QUICK_PERIODS.find((entry) => entry.id === wider.id) : undefined;
  return (
    <Stack gap={2} align="start">
      <Text tone="muted">{`No runs in the ${periodSentence(period)}. Widen the period.`}</Text>
      {next ? <Button label={`Widen to ${next.words}`} variant="secondary" size="sm" onPress={onWiden} /> : null}
    </Stack>
  );
}

/** A name under every nth bar, so the last bar (always named) is a whole step from the one before. */
function labelEvery(count: number): number {
  const least = Math.max(1, Math.ceil(count / 8));
  for (let step = least; step < count; step += 1) {
    if ((count - 1) % step === 0) {
      return step;
    }
  }
  return least;
}

/** "6 Dec": the short name under a bar. */
const dayShort = (day: string) => dayWords(day).split(" ").slice(0, 2).join(" ");

/** The period in a card's heading, before its Open link. */
function Meta({ period }: PeriodProps) {
  return <Text size="sm" tone="muted" nowrap>{periodWords(period)}</Text>;
}

// --- Runs per day -----------------------------------------------------------------------------

export function RunsPerDayCard({ state, period, onRetry, onWiden, onOpen, updated }: CardProps<ResearchRuns> & PeriodProps & { onWiden: () => void }) {
  return (
    <CardFrame
      title="Runs per day"
      state={state}
      onRetry={onRetry}
      updated={updated}
      says
      skeleton={{ shape: "rows", rows: 3 }}
      actions={
        <>
          <Meta period={period} />
          <OpenLink context="Runs" address={withPeriod("/research/runs", period)} onOpen={onOpen} />
        </>
      }
      empty={<Text tone="muted">No runs yet. Start a backtest from an alpha.</Text>}
    >
      {(runs) =>
        runs.week.runs === 0 ? (
          <NoRunsInPeriod period={period} onWiden={onWiden} />
        ) : (
          <BarChart
            label={`Runs per day, ${periodWords(period)}: ${formatCount(runs.week.runs)} runs, ${formatCount(runs.week.failed)} failed`}
            bars={runs.days.map((entry) => ({
              key: entry.day,
              label: dayShort(entry.day),
              value: entry.runs,
              text: `${dayWords(entry.day)}: ${plural(entry.runs, "run")}${entry.failed > 0 ? `, ${entry.failed} failed` : ""}`,
            }))}
            max={Math.max(1, ...runs.days.map((entry) => entry.runs))}
            height={96}
            labelEvery={labelEvery(runs.days.length)}
            rest={`Point at a day to read it. Most runs in a day: ${formatCount(Math.max(0, ...runs.days.map((entry) => entry.runs)))}.`}
          />
        )
      }
    </CardFrame>
  );
}

// --- Latest runs in the period ------------------------------------------------------------------

export function PeriodRunsCard({
  state,
  period,
  onRetry,
  onWiden,
  onOpen,
  updated,
  fresh,
}: CardProps<RecentRun[]> & PeriodProps & { onWiden: () => void; fresh: readonly string[] }) {
  const now = useNow();
  return (
    <CardFrame
      title="Latest runs"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={
        <>
          <Meta period={period} />
          <OpenLink context="Runs" address={withPeriod("/research/runs", period)} onOpen={onOpen} />
        </>
      }
      empty={<NoRunsInPeriod period={period} onWiden={onWiden} />}
    >
      {(runs) => (
        <RowList
          label="Latest runs"
          items={runs.map((run) => ({
            id: run.id,
            primary: (
              <Stack direction="row" gap={2} align="center" wrap>
                <Text variant="mono" weight="medium">{run.id}</Text>
                <Badge label={runState(run.state).label} tone={runState(run.state).tone} dot />
                {fresh.includes(run.id) ? <Badge label="New" tone="info" /> : null}
              </Stack>
            ),
            secondary: `${run.alpha}, ${formatAgo(run.created, now)}`,
            onPress: () => onOpen(`/research/runs/${run.id}`),
            openLabel: `Open run ${run.id}`,
            below: run.total_return === null ? undefined : <ResultLine label={`Result of ${run.id}`} metrics={{ ...run }} />,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- Best alphas ------------------------------------------------------------------------------

export function BestAlphasCard({ state, period, onRetry, onWiden, onOpen, updated }: CardProps<ResearchAlphas> & PeriodProps & { onWiden: () => void }) {
  return (
    <CardFrame
      title="Best alphas"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={
        <>
          <Meta period={period} />
          <OpenLink context="Alphas" address={withPeriod("/research/alphas", period)} onOpen={onOpen} />
        </>
      }
      empty={<Text tone="muted">No alpha has a backtest yet. Create an alpha and run its first backtest.</Text>}
    >
      {(alphas) =>
        alphas.best.length === 0 ? (
          alphas.with_backtest > 0 ? <NoRunsInPeriod period={period} onWiden={onWiden} /> : <Text tone="muted">No alpha has a backtest yet. Run one from its page.</Text>
        ) : (
          <RowList
            label="Best alphas by Sharpe ratio"
            items={alphas.best.map((alpha) => ({
              id: alpha.name,
              primary: (
                <Text weight="medium" nowrap>
                  {alpha.name}
                </Text>
              ),
              secondary: <Text variant="mono">{alpha.run}</Text>,
              // The line is a control of its own (arrow keys read a value): it sits beside the row's button, not inside it.
              action: <RowSpark label={`Equity of ${alpha.run}`} values={alpha.equity} tone={(alpha.equity.at(-1) ?? 0) >= (alpha.equity[0] ?? 0) ? "up" : "down"} format={{ as: "number", decimals: 0 }} />,
              actionAt: "end" as const,
              onPress: () => onOpen(`/research/alphas/${encodeURIComponent(alpha.name)}`),
              openLabel: `Open alpha ${alpha.name}`,
              below: <ResultLine label={`Result of ${alpha.run}`} metrics={{ total_return: alpha.total_return, sharpe_ratio: alpha.sharpe_ratio, max_drawdown: alpha.max_drawdown, fee_rate: alpha.fee_rate, turnover: alpha.turnover, win_rate: alpha.win_rate }} />,
            }))}
          />
        )
      }
    </CardFrame>
  );
}

// --- Strategies -------------------------------------------------------------------------------

const PLACE: Record<StrategyPlace, { label: string; tone: "success" | "info" | "muted" | "warning" }> = {
  live: { label: "Live", tone: "warning" },
  sandbox: { label: "Sandbox", tone: "info" },
  paper: { label: "Paper", tone: "success" },
  draft: { label: "Draft", tone: "muted" },
};

export function StrategiesCard({ state, onRetry, onOpen, updated }: CardProps<ResearchStrategies>) {
  return (
    <CardFrame
      title="Strategies"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<OpenLink context="Strategies" address="/research/strategies" onOpen={onOpen} />}
      empty={<Text tone="muted">No strategy yet. Combine alphas into one under Strategies.</Text>}
    >
      {(strategies) => (
        <RowList
          label="Strategies"
          items={strategies.rows.map((strategy) => ({
            id: strategy.name,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Text weight="medium" nowrap>
                  {strategy.name}
                </Text>
                <Text variant="mono" tone="muted">{`v${strategy.version}`}</Text>
              </Stack>
            ),
            secondary: strategy.where.length === 0 ? "Not running anywhere" : strategy.where.join(", "),
            trailing: (
              <>
                {strategy.due ? <Badge label="Refit due" tone="warning" icon="clock" /> : null}
                <Badge label={PLACE[strategy.place].label} tone={PLACE[strategy.place].tone} dot={strategy.place !== "draft"} />
              </>
            ),
            onPress: () => onOpen(`/research/strategies/${encodeURIComponent(strategy.name)}`),
            openLabel: `Open strategy ${strategy.name}`,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- Data coverage ----------------------------------------------------------------------------

export function DataCard({ state, onRetry, onOpen, updated }: CardProps<ResearchData>) {
  const now = useNow();
  return (
    <CardFrame
      title="Data coverage"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={<OpenLink context="Data" address="/research/datasets" onOpen={onOpen} />}
      empty={<Text tone="muted">No data yet. Download a market, or make the sample data.</Text>}
    >
      {(data) => (
        <RowList
          label="Data coverage"
          items={data.rows.map((row) => ({
            id: row.id,
            primary: (
              <Text variant="mono" weight="medium" nowrap>
                {row.id}
              </Text>
            ),
            secondary:
              row.state === "failed"
                ? "The last download failed"
                : row.state === "downloading"
                  ? "Downloading"
                  : `${plural(row.symbols, "symbol")}, last bar ${formatDate(row.last_bar)} (${formatAgo(row.last_bar, now)})`,
            trailing: row.stale ? <Badge label={row.state === "failed" ? "Failed" : "Stale"} tone={row.state === "failed" ? "danger" : "warning"} icon={row.state === "failed" ? "alert" : "clock"} /> : <Badge label="Fresh" tone="success" icon="check" quiet />,
            onPress: () => onOpen(`/research/datasets/${encodeURIComponent(row.id)}`),
            openLabel: `Open dataset ${row.id}`,
            below: row.last_bar ? <CoverageBar label={`Covers ${formatDate(row.start)} to ${formatDate(row.last_bar)}`} from={row.from} to={row.to} /> : undefined,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- Profiles in use --------------------------------------------------------------------------

/** The profiles the runs of the period used, most runs first, each with what it trades. */
export function ProfilesCard({ state, onRetry, onOpen, updated }: CardProps<ProfileUse[]>) {
  return (
    <CardFrame
      title="Profiles in use"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<OpenLink context="Profiles" address="/research/profiles" onOpen={onOpen} />}
      empty={<Text tone="muted">No profile is used yet. A backtest picks one.</Text>}
    >
      {(profiles) => (
        <RowList
          label="Profiles in use"
          items={profiles.slice(0, PROFILES_SHOWN).map((profile) => ({
            id: profile.id,
            primary: (
              <Text variant="mono" weight="medium" nowrap>
                {profile.id}
              </Text>
            ),
            secondary: `${plural(profile.runs, "run")}, ${plural(profile.strategies, "strategy", "strategies")}`,
            trailing: profile.kind ? <Badge label={KIND[profile.kind]} tone="muted" quiet /> : undefined,
            onPress: () => onOpen("/research/profiles"),
            openLabel: `Open Profiles, ${profile.id}`,
          }))}
        />
      )}
    </CardFrame>
  );
}

const KIND = { spot: "Spot", stock: "Stock", future: "Future" } as const;

/** The profiles the card lists. */
export const PROFILES_SHOWN = 5;
