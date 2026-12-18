import type { CompareCandidate, CompareCurve, CompareRun, CompareView } from "../../design/contract/compare";
import type { Device } from "../../design/primitives";

// The state of Compare runs that is not the server's: which runs are in the chart and which line each one
// draws, the runs that were removed (and can be added back), and the Add run dialog. Pure functions, so
// every transition has a test; the container only wires them to the API.

/** Up to 6 runs on the PC and the tablet, 3 on the phone (Spec 16 section 12.2, row 7). */
export const LIMIT_WIDE = 6;
export const LIMIT_PHONE = 3;
export const MIN_RUNS = 2;
/** The lines a chart tells apart: six colours, each with its own dash pattern. */
export const SLOTS = 6;

export function limitFor(device: Pick<Device, "platform" | "widthClass">): number {
  return device.platform === "app" && device.widthClass === "phone" ? LIMIT_PHONE : LIMIT_WIDE;
}

export interface Placed {
  id: string;
  /** Which of the six colours and dash patterns the run's line has; it stays when another run is removed. */
  slot: number;
}

export interface PickDraft {
  picked: string[];
  query: string;
}

export interface CompareLocal {
  /** The runs asked for, in order. Only the first `limit` are drawn. */
  runs: Placed[];
  /** Runs taken out of the chart, newest first: one press adds them back. */
  removed: string[];
  /** The Add run dialog, or null. */
  picking: PickDraft | null;
}

function lowestFree(taken: readonly number[]): number {
  let slot = 0;
  while (taken.includes(slot)) {
    slot += 1;
  }
  return slot;
}

/** Gives every drawn run a slot of its own: the ones that have one keep it, the others take the lowest free. */
function placed(runs: readonly { id: string; slot?: number }[], limit: number): Placed[] {
  const out: Placed[] = [];
  const used: number[] = [];
  runs.forEach((run, index) => {
    const drawn = index < limit;
    const keeps = drawn && run.slot !== undefined && run.slot >= 0 && run.slot < SLOTS && !used.includes(run.slot);
    const slot = keeps ? (run.slot ?? 0) : drawn ? lowestFree(used) : -1;
    if (drawn) {
      used.push(slot);
    }
    out.push({ id: run.id, slot });
  });
  return out;
}

export function initialLocal(ids: readonly string[], limit: number): CompareLocal {
  const unique = [...new Set(ids.map((id) => id.trim()).filter((id) => id !== ""))];
  return { runs: placed(unique.map((id) => ({ id })), limit), removed: [], picking: null };
}

/** The runs the chart draws. */
export function drawn(local: CompareLocal, limit: number): Placed[] {
  return placed(local.runs.slice(0, limit), limit);
}

/** How many runs of the address are not drawn because the device holds fewer lines. */
export function hiddenCount(local: CompareLocal, limit: number): number {
  return Math.max(0, local.runs.length - limit);
}

export function isFull(local: CompareLocal, limit: number): boolean {
  return local.runs.length >= limit;
}

export type CompareAction =
  | { type: "remove"; id: string; limit: number }
  | { type: "addBack"; id: string; limit: number }
  | { type: "openPicker" }
  | { type: "closePicker" }
  | { type: "search"; query: string }
  | { type: "pick"; id: string; limit: number }
  | { type: "confirmPick"; limit: number }
  /** The address changed under the screen (Back, a link): draw the runs it names. */
  | { type: "address"; ids: readonly string[]; limit: number };

/** The runs of a comparison as its address: /runs/compare?ids=a,b,c. */
export function compareAddressOf(ids: readonly string[]): string {
  return `/research/runs/compare?ids=${ids.map(encodeURIComponent).join(",")}`;
}

export function compareReducer(local: CompareLocal, action: CompareAction): CompareLocal {
  switch (action.type) {
    case "address": {
      // A run that stays keeps its colour and pattern; one that left can still be added back.
      const wanted = initialLocal(action.ids, action.limit).runs.map((run) => run.id);
      const runs = placed(wanted.map((id) => local.runs.find((run) => run.id === id) ?? { id }), action.limit);
      const gone = local.runs.map((run) => run.id).filter((id) => !wanted.includes(id));
      return { runs, removed: [...gone, ...local.removed.filter((id) => !wanted.includes(id) && !gone.includes(id))], picking: null };
    }
    case "remove": {
      if (!local.runs.some((run) => run.id === action.id)) {
        return local;
      }
      const runs = placed(local.runs.filter((run) => run.id !== action.id), action.limit);
      return { ...local, runs, removed: [action.id, ...local.removed.filter((id) => id !== action.id)] };
    }
    case "addBack": {
      if (isFull(local, action.limit) || !local.removed.includes(action.id)) {
        return local;
      }
      return {
        ...local,
        runs: placed([...local.runs, { id: action.id }], action.limit),
        removed: local.removed.filter((id) => id !== action.id),
      };
    }
    case "openPicker":
      return { ...local, picking: { picked: [], query: "" } };
    case "closePicker":
      return { ...local, picking: null };
    case "search":
      return local.picking ? { ...local, picking: { ...local.picking, query: action.query } } : local;
    case "pick": {
      if (!local.picking) {
        return local;
      }
      const { picked } = local.picking;
      if (picked.includes(action.id)) {
        return { ...local, picking: { ...local.picking, picked: picked.filter((id) => id !== action.id) } };
      }
      // The run past the limit is refused: the dialog says so, and the checkbox is off.
      if (local.runs.length + picked.length >= action.limit) {
        return local;
      }
      return { ...local, picking: { ...local.picking, picked: [...picked, action.id] } };
    }
    case "confirmPick": {
      if (!local.picking || local.picking.picked.length === 0) {
        return { ...local, picking: null };
      }
      const room = Math.max(0, action.limit - local.runs.length);
      const add = local.picking.picked.filter((id) => !local.runs.some((run) => run.id === id)).slice(0, room);
      return {
        ...local,
        runs: placed([...local.runs, ...add.map((id) => ({ id }))], action.limit),
        removed: local.removed.filter((id) => !add.includes(id)),
        picking: null,
      };
    }
  }
}

/** What the screen holds once loaded: the comparison and the runs the Add run dialog offers. */
export interface CompareContent {
  view: CompareView;
  candidates: CompareCandidate[];
  /** The asked-for runs that are optimizations: they have no equity curve, so they are named and not drawn. */
  optimizations: string[];
}

/** The optimizations the comparison left out, when the API names them (the app's does; the design's mock does not). */
export function optimizationsOf(view: CompareView): string[] {
  const named = (view as { optimizations?: unknown }).optimizations;
  return Array.isArray(named) ? named.filter((id): id is string => typeof id === "string") : [];
}

/** One run as the chart and the table draw it. */
export interface Line {
  run: CompareRun;
  curve: CompareCurve | null;
  slot: number;
}

export interface Selected {
  lines: Line[];
  /** Asked for and gone: the server could not find them. */
  missing: string[];
  /** Asked for and not loaded yet: a run just added, while the comparison refreshes. */
  pending: string[];
  /** Asked for and an optimization: it has no equity curve, so it is left out of the chart. */
  optimizations: string[];
}

/** The drawn runs that the loaded comparison holds, in the order they were asked for. */
export function select(content: CompareContent, local: CompareLocal, limit: number): Selected {
  const lines: Line[] = [];
  const missing: string[] = [];
  const pending: string[] = [];
  const optimizations: string[] = [];
  for (const { id, slot } of drawn(local, limit)) {
    const run = content.view.runs.find((candidate) => candidate.id === id);
    if (content.optimizations.includes(id)) {
      optimizations.push(id);
    } else if (run) {
      lines.push({ run, curve: content.view.curves.find((curve) => curve.id === id) ?? null, slot });
    } else if (content.view.missing.includes(id)) {
      missing.push(id);
    } else {
      pending.push(id);
    }
  }
  return { lines, missing, pending, optimizations };
}

/** The ids the comparison has to be asked for: the drawn runs. */
export function idsToLoad(local: CompareLocal, limit: number): string[] {
  return drawn(local, limit).map((run) => run.id);
}

/** True when a drawn run is neither loaded nor known to be gone: the container asks the server again. */
export function needsLoad(content: CompareContent | null, local: CompareLocal, limit: number): boolean {
  return content === null || select(content, local, limit).pending.length > 0;
}

/** The runs the Add run dialog lists: not in the chart, matching the search, newest first. */
export function offered(candidates: readonly CompareCandidate[], local: CompareLocal, query: string): CompareCandidate[] {
  const text = query.trim().toLowerCase();
  return candidates.filter(
    (candidate) =>
      !local.runs.some((run) => run.id === candidate.id) &&
      (text === "" || candidate.id.toLowerCase().includes(text) || candidate.alpha.toLowerCase().includes(text)),
  );
}

/** The run with the highest value of a metric (larger is better for every metric the tiles lead with:
 * max_drawdown is negative, so the shallowest is the highest), or null when no run has one. */
export function leader(lines: readonly Line[], key: string): CompareRun | null {
  let best: CompareRun | null = null;
  let bestValue = Number.NEGATIVE_INFINITY;
  for (const { run } of lines) {
    const value = run.metrics[key];
    if (typeof value === "number" && value > bestValue) {
      best = run;
      bestValue = value;
    }
  }
  return best;
}

export interface Period {
  from: string;
  to: string;
  /** The runs do not start and end on the same day: each line starts at 1.00 on its own first bar. */
  differs: boolean;
}

const DAY_MS = 86_400_000;

/** The whole span the lines cover, and whether they cover the same one. */
export function periodOf(lines: readonly Line[]): Period | null {
  const spans = lines.flatMap(({ curve }) => {
    const first = curve?.points[0];
    const last = curve?.points[curve.points.length - 1];
    return first && last ? [{ from: Date.parse(first.t), to: Date.parse(last.t) }] : [];
  });
  if (spans.length === 0) {
    return null;
  }
  const from = Math.min(...spans.map((span) => span.from));
  const to = Math.max(...spans.map((span) => span.to));
  const differs = spans.some((span) => Math.abs(span.from - from) > DAY_MS || Math.abs(span.to - to) > DAY_MS);
  return { from: new Date(from).toISOString(), to: new Date(to).toISOString(), differs };
}
