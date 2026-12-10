import { ApiError as CliApiError } from "../../api/cli";
import { paperControl, paperStatus, paperTable } from "../../api/paper";
import type { PaperStatus as CliStatus } from "../../api/paper-types";
import type {
  ControlState,
  PaperApi,
  PaperControl,
  PaperQuery,
  PaperStatus,
  PaperTable,
  PaperView,
  PendingControl,
} from "../../design/contract/paper";
import { guard } from "../runs/client";

// The design's `PaperApi` over the calls of `web/src/api/paper.ts`: `paper status`, `paper table` and the four controls,
// in the argv of Spec 16 section 18.17. The answers are shaped into the design's types and nothing is computed: every
// figure shown is one `paper status` sent. Nothing here is mock data.

/** The points of the equity chart (Spec 30 section 6.10.8: `paper table --limit 300 -- equity`). */
export const EQUITY_POINTS = 300;

/** The state of the session each control brings about: a control is shown by `control_state` once the PC has it. */
const EFFECT: Record<PaperControl, ControlState> = { pause: "paused", resume: "running", stop: "stopped", stop_flatten: "stopped" };

const STATES: readonly string[] = ["running", "paused", "stopped"];
const controlState = (state: string): ControlState => (STATES.includes(state) ? (state as ControlState) : "stopped");

/** A PC with no session answers `paper status` with `PAPER_ERROR` ("there is no paper state"). */
const noSession = (error: unknown): boolean => error instanceof CliApiError && error.kind === "PAPER_ERROR";

const EMPTY_STATUS: PaperStatus = {
  session: null,
  control_state: "stopped",
  flatten_on_stop: false,
  stop_file: false,
  last_bar: null,
  equity: null,
  cash: null,
  drawdown: null,
  metrics: null,
  members: [],
  residual: null,
  positions: [],
  counts: { bars: 0, fills: 0, decisions: 0 },
  events: [],
};

/** `paper status` as the screen holds it. The events come newest first from the PC and are held oldest first, like
 * the tables. The figures a server older than D-126 and D-127 does not send read as none. */
export function statusOf(data: CliStatus): PaperStatus {
  const session = data.session;
  return {
    session:
      session === null
        ? null
        : {
            id: session.id,
            started_at: session.started_at ?? "",
            alpha: session.alpha,
            strategy: session.strategy ?? null,
            profile: session.profile,
            feed: session.feed,
            interval: session.interval ?? "",
            max_order_value: session.max_order_value ?? null,
            max_orders_per_bar: session.max_orders_per_bar ?? null,
          },
    control_state: controlState(data.control_state),
    flatten_on_stop: data.flatten_on_stop ?? false,
    stop_file: data.stop_file,
    last_bar: data.last_bar,
    equity: data.equity,
    cash: data.cash,
    drawdown: data.drawdown,
    metrics: data.metrics ?? null,
    members: data.members ?? [],
    residual: data.residual ?? null,
    positions: data.positions.map((position) => ({ ...position, market_value: position.market_value ?? null })),
    counts: data.counts,
    events: [...data.events].reverse(),
  };
}

const tableOf = (name: PaperTable["name"], data: { columns: PaperTable["columns"] }): PaperTable => ({ name, columns: data.columns });

/** The screen's api. The control the person sent and the PC has not shown yet is kept here, so every read says so:
 * `pending_control` is set until `control_state` shows it. */
export function createPaperApi(): PaperApi {
  let sent: PendingControl | null = null;

  const pendingOf = (status: PaperStatus): PendingControl | null => {
    if (sent !== null && status.control_state === EFFECT[sent]) {
      sent = null;
    }
    return sent;
  };

  const read = async (query: PaperQuery): Promise<PaperView> => {
    let data: CliStatus;
    try {
      data = await paperStatus();
    } catch (error) {
      if (noSession(error)) {
        sent = null;
        return { status: EMPTY_STATUS, table: null, equity: null, pending_control: null };
      }
      throw error;
    }
    const status = statusOf(data);
    if (status.session === null) {
      return { status, table: null, equity: null, pending_control: null };
    }
    const [table, equity] = await Promise.all([paperTable(query.table, query.limit), paperTable("equity", EQUITY_POINTS)]);
    return { status, table: tableOf(query.table, table), equity: tableOf("equity", equity), pending_control: pendingOf(status) };
  };

  return {
    view: (query) => guard(() => read(query), "paper status"),
    control: (control, query) =>
      guard(async () => {
        // The answer of a control has no figures: the status is read again, so the metrics line stays on the screen.
        await paperControl(control === "stop_flatten" ? "stop" : control, control === "stop_flatten");
        sent = control;
        return read(query);
      }, `paper ${control === "stop_flatten" ? "stop --flatten" : control}`),
  };
}
