import type { PeriodFilter } from "../research-home/periodLists";
import type { ScreenState } from "../../design/contract/common";
import type { StrategiesView as StrategiesContent, StrategyRow } from "../../design/contract/strategies";
import {
  Badge,
  Button,
  Card,
  Columns,
  EmptyState,
  MetricStrip,
  Notice,
  Screen,
  Select,
  Skeleton,
  Spinner,
  Stack,
  Text,
  ToolbarSearch,
} from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { metricLine } from "../strategy-shared/metrics";
import { versionLine } from "../strategy-shared/words";
import { SORT_CHOICES, shownRows, warningsText, type ListPlace, type RowMark, type StrategySort } from "./model";

// S-39: every strategy with its newest version, how it did out of sample and where its versions run (Spec 16
// section 18.36). A pure view; it is PC only, and the gallery also draws it narrow to check the layout.

/** Rows drawn before "Show more". */
export const PAGE = 20;
/** Accounts and sessions named in a row before the rest are counted. */
export const RUNS_NAMED = 3;

export interface StrategiesViewProps {
  state: ScreenState<StrategiesContent>;
  /** The period of the address: its control in the header, and what an empty period says. */
  periodFilter?: PeriodFilter | undefined;
  place: ListPlace;
  /** Rows a refresh added or changed. */
  fresh?: Readonly<Record<string, RowMark>> | undefined;
  /** How many rows are drawn. */
  limit?: number | undefined;
  onSearch: (q: string) => void;
  onSort: (sort: StrategySort) => void;
  onMore: () => void;
  onRetry: () => void;
  onNavigate: (address: string) => void;
}

export function StrategiesView(props: StrategiesViewProps) {
  const { state, place, onRetry, onNavigate } = props;
  const now = useNow();
  const data = state.data;
  const create = () => onNavigate("/research/strategies/new");

  if (state.status === "loading") {
    return (
      <Screen title="Strategies">
        <Skeleton label="Loading the strategies" shape="table" rows={5} slow={state.slow} />
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen title="Strategies">
        <Notice tone="danger" title="The strategies did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }
  const period = props.periodFilter;
  // Every strategy is kept; when none has a version saved inside the period, the period says so and offers a wider one.
  if (data.items.length > 0 && period?.narrowing && !data.items.some(period.holds)) {
    return (
      <Screen title="Strategies" aside={period.control}>
        {period.empty}
      </Screen>
    );
  }
  if (data.items.length === 0) {
    return (
      <Screen title="Strategies" aside={period?.control}>
        <EmptyState icon="merge" title="No strategies yet" action={{ label: "New strategy", onPress: create }}>
          <Text tone="muted">Combine alphas into one with New strategy.</Text>
        </EmptyState>
      </Screen>
    );
  }

  const rows = shownRows(data.items, place);
  const limit = props.limit ?? PAGE;
  const left = rows.length - Math.min(limit, rows.length);
  const counted = place.q.trim() ? `${formatCount(rows.length)} of ${plural(data.items.length, "strategy", "strategies")}` : plural(data.items.length, "strategy", "strategies");
  const marks = Object.entries(props.fresh ?? {});
  return (
    <Screen
      title="Strategies"
      subtitle={`${counted}. Updated ${formatAgo(state.fetched_at, now)}.`}
      aside={
        <>
          {state.stale && !state.error ? <Spinner label="Updating the strategies" /> : null}
          <Button label="New strategy" icon="plus" onPress={create} />
          {period?.control}
        </>
      }
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The list could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      <Stack direction="row" gap={2} align="center" wrap>
        <ToolbarSearch label="Search strategies" placeholder="Name, dataset, profile or method" value={place.q} onChange={props.onSearch} />
        <Select
          inline
          label="Sort by"
          value={place.sort}
          options={SORT_CHOICES.map((choice) => ({ value: choice.value, label: choice.label }))}
          onChange={(value) => props.onSort(value as StrategySort)}
        />
      </Stack>
      {marks.length > 0 ? (
        <Notice tone="info" icon="refresh" title="Saved since you opened this list">
          {marks.map(([name, mark]) => (mark === "new" ? `${name} is new` : `${name} has a new version`)).join("; ")}
        </Notice>
      ) : null}
      {rows.length === 0 ? (
        <EmptyState icon="search" title="No strategy matches" action={{ label: "Clear search", onPress: () => props.onSearch(""), variant: "secondary" }}>
          <Text tone="muted">{`Nothing has "${place.q.trim()}" in its name, dataset, profile or method.`}</Text>
        </EmptyState>
      ) : (
        <Stack gap={2}>
          {rows.slice(0, limit).map((row) => (
            <StrategyItem key={row.name} row={row} mark={props.fresh?.[row.name]} onNavigate={onNavigate} />
          ))}
          {left > 0 ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Button label={`Show ${formatCount(Math.min(PAGE, left))} more`} variant="secondary" size="sm" onPress={props.onMore} />
              <Text size="sm" tone="muted">{`${formatCount(limit)} of ${formatCount(rows.length)} shown`}</Text>
            </Stack>
          ) : null}
        </Stack>
      )}
    </Screen>
  );
}

function StrategyItem({ row, mark, onNavigate }: { row: StrategyRow; mark: RowMark | undefined; onNavigate: (address: string) => void }) {
  const { newest } = row;
  const address = `/research/strategies/${encodeURIComponent(row.name)}`;
  return (
    <Card padding={2}>
      <Stack gap={1}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Button label={row.name} context="open the strategy" variant="link" onPress={() => onNavigate(address)} />
          <Text size="sm" tone="muted">{versionLine(newest)}</Text>
          {mark ? <Badge label={mark === "new" ? "New" : "New version"} tone="info" /> : null}
          {newest.warnings > 0 ? (
            <Badge label={warningsText(newest.warnings)} tone="warning" icon="alert" />
          ) : (
            <Text size="sm" tone="muted">{warningsText(0)}</Text>
          )}
          {newest.due ? <Badge label="Refit due" tone="warning" icon="clock" /> : null}
        </Stack>
        <Columns
          main={
            <Stack gap={0}>
              <Text size="xs" tone="muted" weight="medium">Out of sample</Text>
              <MetricStrip label={`Out of sample result of ${row.name}`} items={metricLine(newest.metrics)} plain />
            </Stack>
          }
          side={<RunsOn row={row} onNavigate={onNavigate} />}
        />
      </Stack>
    </Card>
  );
}

/** Where the versions of a strategy run: each account with its mode and version, each paper session. */
function RunsOn({ row, onNavigate }: { row: StrategyRow; onNavigate: (address: string) => void }) {
  const accounts = row.accounts.slice(0, RUNS_NAMED);
  const paper = row.paper.slice(0, Math.max(0, RUNS_NAMED - accounts.length));
  const left = row.accounts.length + row.paper.length - accounts.length - paper.length;
  return (
    <Stack gap={1} align="start">
      <Text size="xs" tone="muted" weight="medium">Runs on</Text>
      {accounts.map((account) => (
        <Stack key={account.account} direction="row" gap={2} align="center" wrap>
          <Text size="sm">{account.account}</Text>
          <ModeBadge environment={account.environment} />
          <Text size="sm" variant="number">{`@${account.version}`}</Text>
        </Stack>
      ))}
      {paper.map((session) => (
        <Text key={session.session} size="sm">{`Paper session ${session.session}, @${session.version}`}</Text>
      ))}
      {left > 0 ? (
        <Button
          label={`${formatCount(left)} more`}
          context={`places ${row.name} runs on`}
          variant="link"
          onPress={() => onNavigate(`/research/strategies/${encodeURIComponent(row.name)}?view=runs`)}
        />
      ) : null}
      {row.accounts.length + row.paper.length === 0 ? <Text size="sm" tone="muted">No account, no paper session</Text> : null}
    </Stack>
  );
}
