import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import {
  applyChange,
  cancelJob,
  confirmSession,
  pairSession,
  prepareChange,
  readCatalogKind,
  readJob,
  readOffers,
  pluginKindOf,
  reasonOf,
  type CatalogItem,
  type CatalogListing,
  type ChangeJobState,
  type ChangeOffers,
  type ChangePrepared,
  type ChangeRequest,
  type ListingKind,
} from "../../api/plugins";
import { shownParts } from "../../design/contract/pluginIds";
import {
  INSTALL_IDLE,
  InstallList,
  InstallRow,
  Notice,
  Skeleton,
  Text,
  installReducer,
  stageOf,
  type IconName,
  type InstallConfirmView,
  type InstallEvent,
  type InstallItemView,
  type InstallProgressView,
  type InstallState,
} from "../../design/primitives";
import { isIconName } from "../../design/primitives/icons";
import { CODE_TRIES } from "../plugins/pairing";
import { KIND_ICON, NO_TERMINAL, cliLine, familyOf, offerOf, type Offer } from "../plugins/model";
import { formatDateTime } from "./format";
import { toErrorView, useResource } from "./resource";

// Install in place (UX11-19): the install section of a place that uses a plugin (Datasets, Profiles, Add account, the
// venues, Optimize). It reads the catalog of its kind (`plugins catalog --kind`, so the desktop app lists it too) and
// what this machine offers, and runs the install of a row in place through the change API: pair the page with the
// code the terminal shows when a package, a profile or a dataset asks for it, `prepare` (the confirm block), `apply`
// on the confirm button only, then the job (stage, percent, log) once a second until it ends. Cancel asks the job to
// stop; once it is installing the server answers `too_late` and the row says so. A row that installed tells the page,
// which reads its own list again. A page that cannot change plugins (not this PC's own, the desktop app, no terminal)
// shows the command to run at the PC instead. No call leaves this server.

/** The kind a place installs, as the catalog lists it. */
export type InstallPlace = Extract<ListingKind, "connector" | "dataset" | "profile">;

/** The calls of the install section, one object so a test gives it fakes. */
export interface PluginInstallApi {
  catalog: (kind: ListingKind, signal?: AbortSignal) => Promise<CatalogListing>;
  offers: (signal?: AbortSignal) => Promise<ChangeOffers>;
  /** `session/pair`: the server prints a code on its terminal. */
  askCode: () => Promise<{ expires_at: string }>;
  /** `session/confirm`: the code the person typed, sent once. */
  confirmCode: (code: string) => Promise<unknown>;
  prepare: (request: ChangeRequest, signal?: AbortSignal) => Promise<ChangePrepared>;
  apply: (confirmId: string) => Promise<{ job_id: string }>;
  job: (jobId: string, signal?: AbortSignal) => Promise<ChangeJobState>;
  cancel: (jobId: string) => Promise<ChangeJobState>;
}

export const pluginInstallApi: PluginInstallApi = {
  catalog: readCatalogKind,
  offers: readOffers,
  askCode: pairSession,
  confirmCode: confirmSession,
  prepare: prepareChange,
  apply: applyChange,
  job: readJob,
  cancel: cancelJob,
};

/** How often a running install is looked at. */
export const INSTALL_POLL_MS = 1_000;

/** How long a press waits for what this machine offers before its row says that no answer came. */
export const OFFERS_WAIT_MS = 30_000;

/** What must restart before an installed package loads: the server gives only that something must, and how this copy of
 * vth runs says what. */
export const RESTART_TEXT = "Restart vth serve to load it.";
export const RESTART_DESKTOP_TEXT = "Restart the desktop app to load it.";

type InstallMode = ChangeOffers["install_mode"] | undefined;
const restartText = (mode: InstallMode): string => (mode === "frozen_sidecar" ? RESTART_DESKTOP_TEXT : RESTART_TEXT);

/** "as of 2026-12-19 08:00, offline" of the server as the notice's title; a time in ISO form is shown as the app shows times. */
export function offlineTitle(reason: string): string {
  const when = /^as of (.+), offline$/i.exec(reason)?.[1];
  return when === undefined ? reason : `As of ${/^\d{4}-\d{2}-\d{2}T/.test(when) ? formatDateTime(when) : when}, offline`;
}

// ---- what the section makes of the catalog and the job ----

export function itemView(item: CatalogItem, mode?: InstallMode): InstallItemView {
  const icon: IconName = item.icon && isIconName(item.icon) ? item.icon : KIND_ICON[pluginKindOf(item)];
  return {
    id: item.id,
    title: item.title,
    ...shownParts(item.id, item.tier),
    summary: item.summary,
    icon,
    tier: item.tier,
    version: item.current ?? item.latest,
    installed: item.installed,
    restart: item.installed && item.restart_pending ? restartText(mode) : "",
    unavailable: null,
  };
}

export function confirmView(prepared: ChangePrepared, item: CatalogItem): InstallConfirmView {
  const { review } = prepared;
  const manifest = review.manifest ?? {};
  const version = review.to_version ?? item.latest;
  return {
    installs: `${review.distribution ?? review.name ?? item.id} ${version}`.trim(),
    from: (review.source_url ?? item.repo_url).replace(/^[a-z]+:\/\//, ""),
    permissions: manifest.permissions ?? item.permissions,
    hosts: manifest.connect ?? manifest.hosts ?? item.hosts,
    runsCode: review.runs_code,
  };
}

export function progressView(job: ChangeJobState): InstallProgressView {
  const failed = job.state === "failed";
  const lines = (job.log ?? []).map((text) => ({ text }));
  return {
    stage: stageOf(job.stage),
    percent: Math.round(job.percent ?? 0),
    log: failed && job.error ? [...lines, { text: job.error, error: true }] : lines,
  };
}

const restartOf = (job: ChangeJobState, mode: InstallMode): string => {
  const result = job.result as { restart_required?: unknown } | null;
  return result?.restart_required === true ? restartText(mode) : "";
};

/** The event a job's answer is for the row. */
export function jobEvent(job: ChangeJobState, mode?: InstallMode): InstallEvent {
  switch (job.state) {
    case "running":
      return { type: "progress", progress: progressView(job) };
    case "succeeded":
      return { type: "succeeded", progress: progressView(job), restart: restartOf(job, mode) };
    case "cancelled":
      return { type: "cancelled", progress: progressView(job) };
    case "failed":
      return { type: "failed", progress: progressView(job), error: job.error ?? "The install failed" };
  }
}

export type RowStates = Readonly<Record<string, InstallState>>;

export const stateOf = (states: RowStates, id: string): InstallState => states[id] ?? INSTALL_IDLE;

/** The states of every row of a section: one install machine per row. */
export function rowsReducer(states: RowStates, action: { id: string; event: InstallEvent }): RowStates {
  const before = stateOf(states, action.id);
  const after = installReducer(before, action.event);
  return after === before ? states : { ...states, [action.id]: after };
}

/** Installed first, then the rest, each in catalog order. */
export const ordered = (items: readonly CatalogItem[]): CatalogItem[] => [...items.filter((item) => item.installed), ...items.filter((item) => !item.installed)];

/** The pairing answer of a refused code: what the row shows. */
function pairProblem(reason: string | null): "wrong" | "expired" | "locked" | null {
  switch (reason) {
    case "code_wrong":
      return "wrong";
    case "code_void":
      return "locked";
    case "code_expired":
    case "code_unknown":
      return "expired";
    default:
      return null;
  }
}

// ---- the section ----

export interface PluginInstallsProps {
  api?: PluginInstallApi | undefined;
  kind: InstallPlace;
  now: () => string;
  /** "Dataset plugins" */
  title: string;
  /** One line: what these add and where they come from. */
  subtitle: string;
  /** The rows this place lists; all of them when left out. */
  only?: ((item: CatalogItem) => boolean) | undefined;
  /** Where an installed item shows: "VN30 daily is listed with the datasets." */
  doneNote?: ((item: CatalogItem) => string) | undefined;
  /** An install worked: the page reads its own list again. */
  onInstalled?: ((item: CatalogItem) => void) | undefined;
  /** Put a command on the clipboard. */
  onCopy?: ((text: string) => unknown) | undefined;
  /** The address asks to install one (`?install=<venue>`): an item's id, or what it adds. Started once, when the
   * catalog is read; `onStarted` then takes it out of the address. */
  start?: string | null | undefined;
  onStarted?: (() => void) | undefined;
}

export function PluginInstalls({ api = pluginInstallApi, kind, now, title, subtitle, only, doneNote, onInstalled, onCopy, start = null, onStarted }: PluginInstallsProps) {
  const catalog = useResource((signal) => api.catalog(kind, signal), { now });
  const offers = useResource((signal) => api.offers(signal), { now });
  const [states, dispatch] = useReducer(rowsReducer, {});
  const [copied, setCopied] = useState<string | null>(null);
  const latest = useRef(states);
  const plans = useRef(new Map<string, ChangePrepared>());
  const jobs = useRef(new Map<string, string>());
  const timers = useRef(new Map<string, ReturnType<typeof setInterval>>());
  // The presses that came before the offers were read, by item: each goes on once, when they are.
  const heldPresses = useRef(new Map<string, { item: CatalogItem; limit: ReturnType<typeof setTimeout> }>());
  useEffect(() => {
    latest.current = states;
  }, [states]);
  useEffect(() => {
    const running = timers.current;
    const waiting = heldPresses.current;
    return () => {
      for (const timer of running.values()) clearInterval(timer);
      for (const { limit } of waiting.values()) clearTimeout(limit);
    };
  }, []);
  const latestMode = useRef<InstallMode>(undefined);
  useEffect(() => {
    latestMode.current = offers.state.data?.install_mode;
  }, [offers.state.data]);
  const send = (item: CatalogItem, event: InstallEvent) => dispatch({ id: item.id, event });
  const offerFor = (item: CatalogItem): Offer => offerOf(offers.state.data, familyOf(item.kind));
  const mode = offers.state.data?.install_mode;
  const command = (item: CatalogItem) => cliLine(item, item.latest);

  const askCode = (item: CatalogItem) =>
    api.askCode().then(
      () => send(item, { type: "asked" }),
      (error: unknown) => {
        const view = toErrorView(error);
        send(item, reasonOf(view) === "no_terminal" ? { type: "refused", reason: NO_TERMINAL, command: command(item) } : { type: "error", message: view.message });
      },
    );

  const needPair = (item: CatalogItem) => {
    send(item, { type: "needPair" });
    return askCode(item);
  };

  const prepare = (item: CatalogItem) =>
    api.prepare({ kind: familyOf(item.kind), action: "install", name: item.id, version: item.latest }).then(
      (prepared) => {
        plans.current.set(item.id, prepared);
        send(item, { type: "prepared", confirm: confirmView(prepared, item) });
      },
      (error: unknown) => {
        const view = toErrorView(error);
        if (view.code === "FORBIDDEN" && reasonOf(view) === "not_ui_session" && familyOf(item.kind) !== "js") {
          offers.refresh();
          return needPair(item);
        }
        send(item, { type: "error", message: view.message });
        return undefined;
      },
    );

  /** Go on with a press, now that the offers are read. */
  const proceed = (item: CatalogItem) => {
    const offer = offerFor(item);
    if (offer.state === "none" || offer.state === "command") {
      send(item, { type: "refused", reason: offer.reason, command: command(item) });
      return undefined;
    }
    if (offer.state === "pair" && !offers.state.data?.ui_session.paired) {
      return needPair(item);
    }
    return prepare(item);
  };

  /** Keep a press until the offers are read; a read that failed is asked again. */
  const hold = (item: CatalogItem) => {
    const limit = setTimeout(() => {
      heldPresses.current.delete(item.id);
      send(item, { type: "error", message: toErrorView(null).message });
      offers.retry();
    }, OFFERS_WAIT_MS);
    heldPresses.current.set(item.id, { item, limit });
    if (offers.state.error) offers.retry();
  };

  const settle = useEffectEvent(({ data, error }: typeof offers.state) => {
    if (data === null && error === null) return;
    const waiting = [...heldPresses.current.values()];
    heldPresses.current.clear();
    for (const { item, limit } of waiting) {
      clearTimeout(limit);
      if (data === null) send(item, { type: "error", message: error!.message });
      else void proceed(item);
    }
  });
  useEffect(() => settle(offers.state), [offers.state]);

  const install = (item: CatalogItem) => {
    if (heldPresses.current.has(item.id)) return undefined;
    // The row of an install that did not start still has its Install button: it starts over.
    if (stateOf(states, item.id).step === "error") send(item, { type: "close" });
    send(item, { type: "press" });
    return offers.state.data === null ? hold(item) : proceed(item);
  };

  const pair = (item: CatalogItem) => {
    const state = stateOf(latest.current, item.id);
    if (state.step !== "pair") {
      return undefined;
    }
    send(item, { type: "pairing" });
    return api.confirmCode(state.code).then(
      () => {
        send(item, { type: "paired" });
        offers.refresh();
        return prepare(item);
      },
      (error: unknown) => {
        const view = toErrorView(error);
        const reason = reasonOf(view);
        if (reason === "no_terminal") {
          send(item, { type: "refused", reason: NO_TERMINAL, command: command(item) });
          return;
        }
        const problem = pairProblem(reason);
        const left = (state.triesLeft ?? CODE_TRIES) - 1;
        send(
          item,
          problem === null ? { type: "error", message: view.message } : problem === "wrong" && left <= 0 ? { type: "pairFailed", problem: "locked" } : { type: "pairFailed", problem, triesLeft: left },
        );
      },
    );
  };

  const stopWatching = (item: CatalogItem) => {
    const timer = timers.current.get(item.id);
    if (timer !== undefined) clearInterval(timer);
    timers.current.delete(item.id);
  };

  const look = (item: CatalogItem, jobId: string) =>
    api.job(jobId).then(
      (job) => {
        send(item, jobEvent(job, latestMode.current));
        if (job.state === "running") return;
        stopWatching(item);
        jobs.current.delete(item.id);
        if (job.state === "succeeded") {
          catalog.refresh();
          onInstalled?.(item);
        }
      },
      // The next look asks again.
      () => undefined,
    );

  const confirm = (item: CatalogItem) => {
    const plan = plans.current.get(item.id);
    if (!plan) return undefined;
    send(item, { type: "confirm" });
    return api.apply(plan.confirm_id).then(
      ({ job_id }) => {
        plans.current.delete(item.id);
        jobs.current.set(item.id, job_id);
        send(item, { type: "started", progress: { stage: "resolve", percent: 0, log: [] } });
        stopWatching(item);
        timers.current.set(
          item.id,
          setInterval(() => void look(item, job_id), INSTALL_POLL_MS),
        );
        return look(item, job_id);
      },
      (error: unknown) => send(item, { type: "error", message: toErrorView(error).message }),
    );
  };

  const stop = (item: CatalogItem) => {
    const jobId = jobs.current.get(item.id);
    if (jobId === undefined) return undefined;
    send(item, { type: "cancelJob" });
    return api.cancel(jobId).then(
      (job) => send(item, jobEvent(job, latestMode.current)),
      (error: unknown) => {
        const reason = reasonOf(toErrorView(error));
        // `job_done`: it ended meanwhile, and the next look shows how.
        if (reason !== "job_done") send(item, { type: "cancelRefused", tooLate: reason === "too_late" });
      },
    );
  };

  const items = catalog.state.data?.entries;
  const ready = items !== undefined && offers.state.data !== null;
  const started = useRef<string | null>(null);
  const begin = useEffectEvent((found: CatalogItem) => {
    void install(found);
    onStarted?.();
  });
  useEffect(() => {
    if (start === null || !ready || started.current === start) return;
    started.current = start;
    const found = items.find((item) => item.id === start || item.adds === start);
    if (found && !found.installed) begin(found);
  }, [start, ready, items]);

  const reload = () => {
    catalog.retry();
    offers.retry();
  };
  if (catalog.state.data === null) {
    return (
      <InstallList
        title={title}
        subtitle={subtitle}
        empty={
          catalog.state.error ? (
            <Notice tone="danger" title="The plugin catalog could not be read" action={{ label: "Try again", onPress: reload }}>
              {catalog.state.error.message}
            </Notice>
          ) : (
            <Skeleton label="Loading the plugin catalog" shape="rows" rows={3} slow={catalog.state.slow} />
          )
        }
      />
    );
  }
  const listing = catalog.state.data;
  // A row the place does not list stays while its install is open (a connector that just installed shows its Done).
  const shown = ordered(listing.entries.filter((item) => (only ? only(item) : true) || stateOf(states, item.id).step !== "idle"));
  const held = shown.filter((item) => item.installed).length;
  return (
    <InstallList
      title={title}
      subtitle={subtitle}
      aside={shown.length > 0 ? <Text tone="muted">{`${held} installed, ${shown.length - held} to install`}</Text> : undefined}
      notice={
        listing.reason ? (
          <Notice tone="warning" icon="wifiOff" title={offlineTitle(listing.reason)}>
            The catalog could not be read just now. This is the last copy kept on this PC.
          </Notice>
        ) : undefined
      }
      empty={<Text tone="muted">No plugins in the catalog yet.</Text>}
    >
      {shown.map((item) => (
        <InstallRow
          key={item.id}
          item={itemView(item, mode)}
          state={stateOf(states, item.id)}
          doneNote={doneNote?.(item)}
          copied={copied}
          onInstall={() => install(item)}
          onCode={(value) => send(item, { type: "code", value })}
          onPair={() => pair(item)}
          onAskCode={() => {
            send(item, { type: "askAgain" });
            return askCode(item);
          }}
          onConfirm={() => confirm(item)}
          onCancel={() => send(item, { type: "cancel" })}
          onStop={() => stop(item)}
          onClose={() => send(item, { type: "close" })}
          onRetry={() => {
            send(item, { type: "retry" });
            return offers.state.data === null ? hold(item) : prepare(item);
          }}
          onCopy={(text) => {
            setCopied(text);
            onCopy?.(text);
          }}
        />
      ))}
    </InstallList>
  );
}

// ---- Optimize: the built-in methods; an optimizer plugin kind does not exist yet ----

const noop = () => undefined;

/** Why an optimizer plugin cannot be installed yet. */
export const NOT_AVAILABLE_TEXT = "There is no optimizer plugin kind yet: this row is an example of what the catalog will offer.";

const EXAMPLE = { icon: "optimize", tier: "community", installed: false, restart: "", unavailable: NOT_AVAILABLE_TEXT, example: true } as const;

/** What the catalog may offer once there is an optimizer plugin kind: examples, never read from it. */
const EXAMPLE_METHODS: readonly InstallItemView[] = [
  { ...EXAMPLE, id: "ocean-labs.bayes-opt", title: "Bayesian search", owner: "ocean-labs", name: "bayes-opt", summary: "Fewer trials: picks the next values from the earlier ones", version: "0.2.0" },
  { ...EXAMPLE, id: "ocean-labs.genetic-search", title: "Genetic search", owner: "ocean-labs", name: "genetic-search", summary: "Breeds parameter sets over generations", version: "0.1.0" },
];

const BUILT_IN_METHODS: readonly InstallItemView[] = [
  { id: "grid", title: "Grid search", owner: null, name: "grid", summary: "Every combination of the parameter values", icon: "optimize", tier: "built_in", version: "", installed: true, restart: "", unavailable: null },
  {
    id: "walk_forward",
    title: "Walk-forward",
    owner: null,
    name: "walk_forward",
    summary: "Checks the grid's best values on later windows",
    icon: "optimize",
    tier: "built_in",
    version: "",
    installed: true,
    restart: "",
    unavailable: null,
  },
];

export const OPTIMIZER_SUBTITLE = "Grid search is built in, with walk-forward to check its best values. Other search methods will come as plugins.";

/** The methods Optimize runs, and two examples of the plugins that will come: their Install is off. */
export function OptimizerMethods() {
  return (
    <InstallList
      title="Optimizer methods"
      subtitle={OPTIMIZER_SUBTITLE}
    >
      {[...BUILT_IN_METHODS, ...EXAMPLE_METHODS].map((item) => (
        <InstallRow
          key={item.id}
          item={item}
          state={INSTALL_IDLE}
          onInstall={noop}
          onCode={noop}
          onPair={noop}
          onAskCode={noop}
          onConfirm={noop}
          onCancel={noop}
          onStop={noop}
          onClose={noop}
          onRetry={noop}
          onCopy={noop}
        />
      ))}
    </InstallList>
  );
}
