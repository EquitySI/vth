import { legEquityOf, showRun } from "../../api/runs";
import type { BookEvent, BookLeg, BookResult, BookRunView, RunDetailView, RunsApi, SeriesPoint } from "../../design/contract/runs";
import { guard, pointsOf } from "../runs/client";

// The legs of a book run (Spec 16 section 18.9, Spec 10 section 13.6). `runs show` answers the book's result with
// each leg's metrics, rejections, events and hedge ratio, and `runs series --leg` one curve for each leg. The screen shows
// them as they come: no metric and no hedge ratio is worked out here.

type Obj = Record<string, unknown>;

const isObject = (value: unknown): value is Obj => typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const count = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);
const figure = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

function metricsOf(value: unknown): Record<string, number | null> {
  return isObject(value) ? Object.fromEntries(Object.entries(value).map(([key, entry]) => [key, figure(entry)])) : {};
}

function eventsOf(value: unknown): BookEvent[] {
  return Array.isArray(value)
    ? value.flatMap((entry): BookEvent[] =>
        isObject(entry) && typeof entry.t === "string" && typeof entry.kind === "string"
          ? [{ t: entry.t, kind: entry.kind, detail: isObject(entry.detail) ? entry.detail : {} }]
          : [],
      )
    : [];
}

function legOf(raw: Obj): BookLeg | null {
  if (typeof raw.id !== "string") {
    return null;
  }
  const hedge = isObject(raw.hedge) ? { leg: text(raw.hedge.leg), ratio: count(raw.hedge.ratio), symbol: text(raw.hedge.symbol) } : null;
  const ratio = isObject(raw.hedge_ratio)
    ? { target: figure(raw.hedge_ratio.target), mean: figure(raw.hedge_ratio.mean), min: figure(raw.hedge_ratio.min), max: figure(raw.hedge_ratio.max) }
    : null;
  return {
    id: raw.id,
    profile: text(raw.profile),
    profile_hash: text(raw.profile_hash),
    kind: raw.kind === "stock" || raw.kind === "future" ? raw.kind : "spot",
    currency: text(raw.currency),
    dataset: typeof raw.dataset === "string" ? raw.dataset : null,
    dataset_fingerprint: typeof raw.dataset_fingerprint === "string" ? raw.dataset_fingerprint : null,
    alpha: typeof raw.alpha === "string" ? raw.alpha : null,
    params: isObject(raw.params) ? raw.params : null,
    hedge,
    weight: count(raw.weight),
    days: count(raw.days),
    fills: count(raw.fills),
    metrics: metricsOf(raw.metrics),
    rejections: isObject(raw.rejections) ? Object.fromEntries(Object.entries(raw.rejections).map(([code, orders]) => [code, count(orders)])) : {},
    events: eventsOf(raw.events),
    hedge_ratio: ratio,
  };
}

/** The `book` of `runs show` as the screen's `BookResult`; null for what is no book result (a run of one profile, or an answer
 * with no legs), which then shows like any run. */
export function bookResultOf(raw: unknown): BookResult | null {
  if (!isObject(raw) || !Array.isArray(raw.legs)) {
    return null;
  }
  const legs = raw.legs.flatMap((leg): BookLeg[] => {
    const read = isObject(leg) ? legOf(leg) : null;
    return read ? [read] : [];
  });
  if (legs.length === 0 || legs.length !== raw.legs.length) {
    return null;
  }
  return {
    currency: text(raw.currency),
    common_days: count(raw.common_days),
    days_per_year: count(raw.days_per_year),
    metrics: metricsOf(raw.metrics),
    events: eventsOf(raw.events),
    legs,
    assumptions: Array.isArray(raw.assumptions) ? raw.assumptions.filter((line): line is string => typeof line === "string") : [],
  };
}

/** One leg's curve: the points of `runs series --what equity --leg LEG`. */
export async function legSeriesOf(id: string, leg: string): Promise<SeriesPoint[]> {
  return pointsOf((await legEquityOf(id, leg)) as Record<string, (string | number | null)[]>, "equity");
}

/** The book of a finished book run: its result and one curve for each leg. A leg whose curve cannot be read has its error
 * under its id and the others stay (Spec 16 section 18.33). */
export async function bookRunOf(id: string, result: BookResult, signal?: AbortSignal): Promise<BookRunView> {
  const reads = await Promise.allSettled(result.legs.map((leg) => legSeriesOf(id, leg.id)));
  signal?.throwIfAborted();
  const leg_equity: BookRunView["leg_equity"] = {};
  const leg_errors: BookRunView["leg_errors"] = {};
  reads.forEach((read, at) => {
    const leg = result.legs[at];
    if (leg === undefined) {
      return;
    }
    if (read.status === "fulfilled") {
      leg_equity[leg.id] = read.value;
    } else {
      const error = read.reason as { kind?: unknown; message?: unknown } | null;
      leg_errors[leg.id] = { code: typeof error?.kind === "string" ? error.kind : "ERROR", message: typeof error?.message === "string" ? error.message : "The curve could not be read." };
    }
  });
  return { book: result, leg_equity, leg_errors };
}

/** The runs API with the legs of a book run in its `show`; everything else, a leg's series again included, is the API as it was. */
export function withBook(api: RunsApi): RunsApi {
  return {
    ...api,
    show: async (id, signal): Promise<RunDetailView> => {
      const view = await api.show(id, signal);
      if (view.run.book === null || view.run.state !== "succeeded") {
        return view;
      }
      const shown = await guard(() => showRun(id), "runs show");
      const result = bookResultOf(shown.book);
      if (result === null) {
        return view;
      }
      return { ...view, book: await bookRunOf(id, result, signal) };
    },
  };
}
