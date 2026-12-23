import type { ReactNode } from "react";
import { periodBounds, runsInPeriod } from "../../api/research";
import type { Period } from "../../design/contract/researchHome";
import type { RunsApi, RunsPage } from "../../design/contract/runs";
import type { StrategyRow } from "../../design/contract/strategies";
import { Button, EmptyState, Stack, Text } from "../../design/primitives";
import { QUICK_PERIODS, inPeriod, periodSentence, widerPeriod } from "../../design/primitives/period";
import { SERVER_SORTS, guard, paperPage, runOf } from "../runs/client";

// The period of the Research lists that have it (Runs, Strategies): the runs list is asked with `--since --until`; the
// strategies list keeps every strategy and says so when none has a version saved inside the period. Both lists get the
// period control for their header and the words for a period that holds nothing.

/** What a list draws for its period: the control for its header, and the empty state when the period holds nothing. */
export interface PeriodFilter {
  period: Period;
  /** To the next wider range; null from all time. */
  onWiden: (() => void) | null;
  control: ReactNode;
  /** The period is not all time: an empty list says so, and offers a wider one. */
  narrowing: boolean;
  empty: ReactNode;
  /** The strategies list keeps every strategy: whether one has a version saved inside the period. */
  holds: (row: Pick<StrategyRow, "created" | "newest">) => boolean;
}

export function periodFilterOf(period: Period, now: number, control: ReactNode, onWiden: (period: Period) => void, noun: string, title?: string): PeriodFilter {
  const wider = widerPeriod(period, now);
  const next = wider && wider.kind === "quick" ? QUICK_PERIODS.find((entry) => entry.id === wider.id) : undefined;
  return {
    period,
    onWiden: wider ? () => onWiden(wider) : null,
    control,
    narrowing: !(period.kind === "quick" && period.id === "all"),
    empty: (
      <EmptyState icon="clock" title={title ?? `No ${noun} in the ${periodSentence(period)}`}>
        <Stack gap={2} align="center">
          <Text tone="muted">{`Widen the period to see the ${noun} made before it.`}</Text>
          {wider && next ? <Button label={`Widen to ${next.words}`} variant="secondary" size="sm" onPress={() => onWiden(wider)} /> : null}
        </Stack>
      </EmptyState>
    ),
    holds: (row) => strategyInPeriod(row, period, now),
  };
}

/** The runs list of `api` narrowed to the runs created inside `period`: `runs list --since --until`. An empty page of a
 * period also says how many runs the store holds (`store_total`). */
export function withRunsPeriod(api: RunsApi, period: Period, now: () => number = Date.now): RunsApi {
  return {
    ...api,
    list: (query, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const { filters, sort } = query;
        const bounds = periodBounds(period, now());
        if (filters.kind === "paper") {
          return paperPage(query, bounds);
        }
        const out = await runsInPeriod(
          {
            ...(filters.alpha ? { alpha: filters.alpha } : {}),
            ...(filters.dataset ? { dataset: filters.dataset } : {}),
            ...(filters.profile ? { profile: filters.profile } : {}),
            ...(filters.state ? { state: filters.state } : {}),
            ...(filters.kind ? { kind: filters.kind } : {}),
            ...(filters.query ? { query: filters.query } : {}),
            sort: SERVER_SORTS.includes(sort.key) ? sort.key : "created",
            desc: !sort.asc,
            page: query.page,
            page_size: query.page_size,
          },
          bounds,
        );
        const page: RunsPage & { store_total?: number } = { total: out.total, page: out.page, page_size: out.page_size, items: out.items.map(runOf) };
        // A list that is empty for its period is not an empty store: the page says which one it is.
        if (out.total === 0 && (bounds.since !== null || bounds.until !== null)) {
          page.store_total = (await runsInPeriod({ page_size: 1 }, { since: null, until: null })).total;
        }
        return page;
      }, "runs list"),
  };
}

/** A strategy is in the period when one of its versions we know of was saved inside it: its newest, or its first. */
export function strategyInPeriod(row: Pick<StrategyRow, "created" | "newest">, period: Period, now: number): boolean {
  return inPeriod(period, row.newest.created, now) || inPeriod(period, row.created, now);
}


/** How many runs the store holds, when a page of a period that came back empty says so; null when it does not. */
export function storeTotalOf(page: RunsPage): number | null {
  const total = (page as RunsPage & { store_total?: unknown }).store_total;
  return typeof total === "number" ? total : null;
}
