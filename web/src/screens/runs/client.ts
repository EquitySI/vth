import { alphasList } from "../../api/alphas";
import { ApiError as CliApiError } from "../../api/cli";
import { paperStatus } from "../../api/paper";
import type { PaperStatus } from "../../api/paper-types";
import { profilesList } from "../../api/profiles";
import { deleteRun, equityOf, runSeries, runsList, showRun, tradesOf, optimizationSteps } from "../../api/runs";
import type { RunRow } from "../../api/runs-types";
import { apiError, type ApiError } from "../../design/contract/common";
import type {
  Run,
  RunDetailView,
  RunEvent,
  RunKind,
  RunState,
  RunsApi,
  RunsPage,
  RunsQuery,
  SeriesPoint,
  Step,
  StepsPage,
  TradeRow,
  TradesPage,
  RanOn,
} from "../../design/contract/runs";

// The design's `RunsApi` over the calls of `web/src/api/runs.ts`: what the Runs list and the run detail ask, in the
// commands of Spec 16 sections 18.8 and 18.9. The answers are shaped into the design's types and nothing is computed:
// every number shown is one `runs list`, `runs show`, `runs series` or `runs steps` sent. Nothing here is mock data.

/** The points a run's curves are thinned to (`--max-points 600`, Spec 16 section 18.9). */
export const CURVE_POINTS = 600;
/** The trades and the steps of one page. */
export const TRADES_PAGE = 25;
export const STEPS_PAGE = 25;
/** The columns `runs list` can sort by; any other key sorts by `created`. */
export const SERVER_SORTS: readonly string[] = ["created", "alpha", "dataset", "profile", "duration_ms", "total_return", "sharpe_ratio", "max_drawdown", "trades"];

const STATES: readonly string[] = ["running", "succeeded", "failed", "cancelled"];

/** The error of a call as the screens show it: the CLI's own code and words, and `NOT_FOUND` for a run that is gone. */
export function asScreenError(error: unknown, command = "runs"): ApiError | unknown {
  if (error instanceof CliApiError) {
    const gone = error.kind === "STORE_ERROR" && /was not found/.test(error.message);
    return apiError(gone ? "NOT_FOUND" : error.kind, error.message, {
      problems: error.problems.map((message) => ({ field: "", message })),
      command,
    });
  }
  if (error instanceof Error && error.name === "ApiError") {
    return error;
  }
  return apiError("NETWORK", "Cannot reach the PC.", { retryable: true });
}

export async function guard<T>(call: () => Promise<T>, command?: string): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error, command);
  }
}

const kindOf = (kind: string): RunKind => (kind.startsWith("optim") ? "optimization" : "backtest");
const stateOf = (state: string): RunState => (STATES.includes(state) ? (state as RunState) : "failed");

const events = (value: unknown[] | null): RunEvent[] | null =>
  value === null
    ? null
    : value.flatMap((entry): RunEvent[] => {
        const event = entry as Partial<RunEvent> | null;
        return event && typeof event.kind === "string" && typeof event.t === "string"
          ? [{ t: event.t, kind: event.kind, detail: (event.detail ?? {}) as Record<string, unknown> }]
          : [];
      });

/** A row of `runs list` or `runs show` as the screens hold it. */
export function runOf(row: RunRow): Run {
  return {
    id: row.id,
    kind: kindOf(row.kind),
    alpha: row.alpha ?? "",
    source_hash: row.source_hash,
    dataset: row.dataset ?? "",
    profile: row.profile ?? "",
    state: stateOf(row.state),
    created: row.created,
    duration_ms: row.duration_ms,
    error: row.error,
    dataset_fingerprint: row.dataset_fingerprint,
    request: row.request ?? {},
    metrics: (row.metrics ?? null) as Run["metrics"],
    diagnostics: row.diagnostics,
    events: events(row.events),
    progress: typeof row.progress === "number" ? row.progress : null,
    book: row.book ?? null,
    ...(row.ran_on ? { ran_on: ranOnOf(row.ran_on) } : {}),
    ...(row.end_zone ? { end_zone: row.end_zone } : {}),
  };
}

/** Where a worker ran the run: `ran_on` of `runs list` and `runs show`; a worker with no name is named by its id. */
function ranOnOf(ran: NonNullable<RunRow["ran_on"]>): RanOn {
  return { worker_id: ran.worker_id, name: ran.name || ran.worker_id, job_id: ran.job_id };
}

/** The session `paper status` holds, as a row of the list: the PC keeps one session and stores none as a run. Its own
 * word (`running`, `paused`, `stopped`) and the strategy it runs are in `request`. */
export function paperRunOf(status: PaperStatus): Run | null {
  const { session } = status;
  if (session === null) {
    return null;
  }
  return {
    id: session.id,
    kind: "paper",
    alpha: session.alpha,
    source_hash: null,
    dataset: session.feed.replace(/^dataset:/, "").replace(/:follow$/, ""),
    profile: session.profile,
    state: status.control_state === "stopped" ? "succeeded" : "running",
    created: session.started_at ?? "",
    duration_ms: null,
    error: null,
    dataset_fingerprint: null,
    request: { control_state: status.control_state, strategy: session.strategy?.name ?? null },
    metrics: status.metrics ? { ...status.metrics, trades: status.counts.fills } : null,
    diagnostics: null,
    events: null,
    progress: null,
    book: null,
  };
}

/** The page of the paper kind: the session, when it fits the filters and started inside the period. `store_total` counts
 * it whatever the period, so an empty period is told from a PC with no session. */
export async function paperPage(query: RunsQuery, bounds: { since: string | null; until: string | null } = { since: null, until: null }): Promise<RunsPage & { store_total: number }> {
  const row = await paperStatus().then(paperRunOf, (error: unknown) => {
    // "there is no paper state": no session was ever started here.
    if (error instanceof CliApiError && error.kind === "PAPER_ERROR") {
      return null;
    }
    throw error;
  });
  const { filters } = query;
  const text = filters.query?.trim().toLowerCase() ?? "";
  const fits =
    row !== null &&
    (!filters.alpha || row.alpha === filters.alpha) &&
    (!filters.dataset || row.dataset === filters.dataset) &&
    (!filters.profile || row.profile === filters.profile) &&
    (!filters.state || row.state === filters.state) &&
    (text === "" || `${row.id} ${row.alpha} ${row.dataset} ${row.profile}`.toLowerCase().includes(text));
  // A bound that is a day covers the whole day.
  const started = row?.created ?? "";
  const inside = (bounds.since === null || started >= bounds.since) && (bounds.until === null || started.slice(0, bounds.until.length) <= bounds.until);
  const items = row !== null && fits && inside ? [row] : [];
  return { total: items.length, page: 1, page_size: query.page_size, items, store_total: fits ? 1 : 0 };
}

type Column = (string | number | null)[];

/** The points of one column of a `runs series` table: a row with no value for it is left out, never drawn as 0. */
export function pointsOf(table: Record<string, Column>, key: string): SeriesPoint[] {
  const times = table.datetime ?? [];
  const values = table[key] ?? [];
  const out: SeriesPoint[] = [];
  times.forEach((time, index) => {
    const value = values[index];
    if (typeof time === "string" && typeof value === "number") {
      out.push({ t: time, v: value });
    }
  });
  return out;
}

const TRADE_COLUMNS = ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason", "fill_id"] as const;

/** A page of `runs series --what trades`: its columns by name, as the engine writes them. */
export function tradesPageOf(raw: { total: number; page: number; page_size: number; columns: string[]; rows: unknown[][] }): TradesPage {
  const at = Object.fromEntries(TRADE_COLUMNS.map((name) => [name, raw.columns.indexOf(name)]));
  const text = (row: unknown[], name: (typeof TRADE_COLUMNS)[number]) => String(row[at[name] ?? -1] ?? "");
  const num = (row: unknown[], name: (typeof TRADE_COLUMNS)[number]) => {
    const value = row[at[name] ?? -1];
    return typeof value === "number" ? value : 0;
  };
  const rows = raw.rows.map(
    (row): TradeRow => ({
      datetime: text(row, "datetime"),
      symbol: text(row, "symbol"),
      side: text(row, "side") === "SELL" ? "SELL" : "BUY",
      qty: num(row, "qty"),
      price: num(row, "price"),
      value: num(row, "value"),
      fee: num(row, "fee"),
      pnl: typeof row[at.pnl ?? -1] === "number" ? (row[at.pnl ?? -1] as number) : null,
      reason: text(row, "reason"),
      fill_id: text(row, "fill_id"),
    }),
  );
  return { total: raw.total, page: raw.page, page_size: raw.page_size, rows };
}

const numberOrNull = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** A page of `runs steps`: each step with the seven keys of the metrics line in its train and test metrics. */
export function stepsPageOf(raw: { total: number; page: number; page_size: number; objective: string; steps: Record<string, unknown>[] }): StepsPage {
  const steps = raw.steps.map(
    (step): Step => ({
      index: Number(step.index),
      params: (step.params ?? {}) as Record<string, unknown>,
      train: numberOrNull(step.train),
      train_metrics: (step.train_metrics ?? {}) as Record<string, number | null>,
      test: numberOrNull(step.test),
      test_metrics: (step.test_metrics ?? null) as Record<string, number | null> | null,
      trades: numberOrNull(step.trades),
      eligible: step.eligible === true,
      rank: numberOrNull(step.rank),
    }),
  );
  return { total: raw.total, page: raw.page, page_size: raw.page_size, objective: raw.objective, steps };
}

export const stepsOf = async (id: string, page: number): Promise<StepsPage> =>
  stepsPageOf((await optimizationSteps(id, "rank", STEPS_PAGE, page)) as unknown as Parameters<typeof stepsPageOf>[0]);

let currencies: Promise<Map<string, string>> | null = null;

/** The currency of a market profile, which a value under the pointer names (Spec 16 section 17.4). */
async function currencyOf(profile: string): Promise<string | null> {
  currencies ??= profilesList().then(
    (rows) => new Map(rows.flatMap((row) => (typeof row.profile?.currency === "string" ? [[row.id, row.profile.currency] as [string, string]] : []))),
    () => new Map<string, string>(),
  );
  return (await currencies).get(profile) ?? null;
}

/** Forget the profiles read: a test that changes them, or a profile that was edited. */
export function forgetCurrencies(): void {
  currencies = null;
}

async function optional<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

export function createRunsApi(): RunsApi {
  return {
    list: (query: RunsQuery, signal?: AbortSignal): Promise<RunsPage> =>
      guard(async () => {
        signal?.throwIfAborted();
        const { filters, sort } = query;
        if (filters.kind === "paper") {
          return paperPage(query);
        }
        const out = await runsList({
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
        });
        return { total: out.total, page: out.page, page_size: out.page_size, items: out.runs.map(runOf) };
      }, "runs list"),

    alphas: (signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return (await alphasList()).map((alpha) => alpha.name);
      }, "alphas list"),

    remove: (ids, signal) =>
      guard(async () => {
        const removed: string[] = [];
        for (const id of ids) {
          signal?.throwIfAborted();
          await deleteRun(id);
          removed.push(id);
        }
        return { removed };
      }, "runs delete"),

    // The PC pushes no run events: the list is read again on a timer and two reads are compared (`freshAfter`).
    subscribe: () => () => undefined,

    show: (id, signal) =>
      guard(async (): Promise<RunDetailView> => {
        signal?.throwIfAborted();
        const shown = await showRun(id);
        const run = runOf(shown.run);
        const finished = run.state === "succeeded";
        const book = shown.book as { assumptions?: unknown } | null;
        const lines = Array.isArray(book?.assumptions) ? book.assumptions.filter((line): line is string => typeof line === "string") : [];
        if (run.kind === "optimization") {
          const steps = finished ? await optional(() => stepsOf(id, 1)) : null;
          return { run, equity: null, drawdown: null, currency: null, bars: null, steps, trades: null, book: null, assumptions: lines };
        }
        if (!finished) {
          return { run, equity: null, drawdown: null, currency: null, bars: null, steps: null, trades: null, book: null, assumptions: lines };
        }
        const [table, trades, currency] = await Promise.all([
          optional(() => equityOf(id, CURVE_POINTS)),
          optional(() => tradesOf(id, 1, TRADES_PAGE)),
          currencyOf(run.profile),
        ]);
        signal?.throwIfAborted();
        const columns = (table ?? {}) as Record<string, Column>;
        const bars = run.diagnostics?.bars;
        return {
          run,
          equity: table ? pointsOf(columns, "equity") : null,
          drawdown: table ? pointsOf(columns, "drawdown") : null,
          currency,
          bars: typeof bars === "number" ? bars : null,
          steps: null,
          trades: trades ? tradesPageOf(trades) : null,
          // A book run shows its book-level metrics and curve like any run; its legs come with their own screen.
          book: null,
          assumptions: lines,
        };
      }, "runs show"),

    trades: (id, page, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return tradesPageOf(await tradesOf(id, page, TRADES_PAGE));
      }, "runs series"),

    legSeries: (id, leg, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const table = (await runSeries(id, "equity", ["--leg", leg, "--max-points", CURVE_POINTS])) as Record<string, Column>;
        return pointsOf(table, "equity");
      }, "runs series"),
  };
}
