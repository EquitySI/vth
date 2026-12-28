import { useCallback, useEffect, useRef, useState } from "react";
import { jsDatasets, jsHistory, jsPluginBase, readPluginText, type JsPluginItem } from "../../api/plugins";
import { useResolvedTheme } from "../../lib/theme";
import { SLOW_AFTER_MS } from "../../screens/shared/state";
import { createHost, queryParams, type Host, type HostReads, type Run, type ViewRefusal } from "../host";
import { VIEW_TIMING_MS } from "../viewSchema";
import { PluginViewFrame } from "../view/PluginViewFrame";
import { useViewSession } from "../view/session";
import type { FrameState, ViewEvent } from "../view/types";
import { mountBridge, type Bridge } from "./bridge";
import css from "./frame.module.css";
import { WORKER_SCRIPT_MAX_BYTES } from "./runtime";
import { WORKER_SHIM } from "./shim";
import { startWatchdog, type Watchdog } from "./watchdog";

/** The tab of a worker plugin (Spec 41 section 8.8; the plan of PLG-47, Answers 1, 2 and 4). The host reads the plugin's
 *  one script as text and the bridge (`bridge.ts`) runs it in a dedicated Worker inside a sandboxed frame with an opaque
 *  origin and no connection: `PRELUDE`, then `WORKER_SHIM` (`vth`), then the plugin. The worker speaks `vth.plugin.v1`
 *  through the bridge to the same host as an iframe plugin (`host.ts`: every check, the limits, the closed set of
 *  methods), with host API 4: `view.render` draws a tree the host validated, with its own components, and nothing
 *  else. The host's answers go only to the bridge's window. The runtime is the one this tab started: it is what grants
 *  `system.read` and `usage.read` to a plugin of any owner, never a word of the plugin.
 *
 *  The tab pings the worker every 5 s; 10 s with no answer, a crash report of the bridge, an uncaught error or a
 *  message the host must drop ends it (the bridge frame is removed, which ends the worker) and shows `crashed` or
 *  `stopped answering` with Retry, which starts it again (`onRestart`). */

export interface WorkerPluginFrameProps {
  item: JsPluginItem;
  /** The query of the address when the worker started: `vth.ui.getQuery()` reads it. */
  query: string;
  onTitle: (text: string) => void;
  /** The state for the tab's badge. */
  onRun: (run: Run) => void;
  onQuery: (params: Record<string, string>) => void;
  /** Counts the presses of Retry now in a running tab: the plugin hears `retry`. */
  retryToken: number;
  /** Starts the worker again (a new frame): Retry of a crashed or silent worker. */
  onRestart: () => void;
  onLive?: () => void;
  /** What the tab knows of the worker and its view, for the tab's badge. */
  onFrame?: (frame: FrameState, hidden: boolean) => void;
  /** The plugin's script could not be read: nothing was started. */
  onFailed?: (message: string) => void;
  /** The plugin says its connection is down: what it drew stays, in grey. */
  dimmed?: boolean;
  /** The host's reads; the page's gateway reads when not given. */
  reads?: HostReads;
  /** How the script is read; `fetch` of the plugin's entry when not given. */
  readScript?: (url: string) => Promise<string>;
  /** How the bridge is mounted; `mountBridge` when not given (a test gives a fake one: jsdom runs no worker). */
  mount?: typeof mountBridge;
}

/** The most characters of a worker's own error that the tab shows. */
const CRASH_WORDS = 300;

const pageHidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

interface Stop {
  state: "crashed" | "unresponsive";
  detail: string | null;
}

export function WorkerPluginFrame(props: WorkerPluginFrameProps) {
  const { item } = props;
  const frame = useRef<HTMLIFrameElement>(null);
  const host = useRef<Host | null>(null);
  const theme = useResolvedTheme();
  const themeNow = useRef(theme);
  themeNow.current = theme;
  const latest = useRef(props);
  latest.current = props;
  const [script, setScript] = useState<{ text: string } | null>(null);
  const [tree, setTree] = useState<unknown>(null);
  const [refusal, setRefusal] = useState<ViewRefusal | null>(null);
  const [hello, setHello] = useState(false);
  const [stopped, setStopped] = useState<Stop | null>(null);
  const [hidden, setHidden] = useState(pageHidden);
  const [startedAt] = useState(() => Date.now());
  const [viewAt, setViewAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const { id, version, commit, entry } = item;
  const granted = item.permissions.join(",");

  useEffect(() => {
    let current = true;
    const read = latest.current.readScript ?? readPluginText;
    read(`${jsPluginBase({ id, commit })}${entry}`).then(
      (text) => {
        if (!current) return;
        if (new TextEncoder().encode(text).length > WORKER_SCRIPT_MAX_BYTES) latest.current.onFailed?.("The script is over 1 MB.");
        else setScript({ text });
      },
      (error: unknown) => current && latest.current.onFailed?.(error instanceof Error ? error.message : "The plugin could not be read."),
    );
    return () => {
      current = false;
    };
  }, [id, commit, entry]);

  // One worker per mount: the host, the bridge and the watchdog live and end together.
  useEffect(() => {
    const element = frame.current;
    if (script === null || element === null) return;
    const [owner = "", name = ""] = id.split("/");
    let bridge: Bridge | null = null;
    let watchdog: Watchdog | null = null;
    let ended = false;
    const end = (stop: Stop) => {
      if (ended) return;
      ended = true;
      watchdog?.stop();
      bridge?.close();
      made.dispose();
      // The next render has no bridge frame: removing it ends its worker.
      setStopped(stop);
      latest.current.onRun({ state: "crashed", detail: stop.detail });
    };
    const made = createHost({
      owner,
      name,
      version,
      permissions: granted === "" ? [] : granted.split(","),
      runtime: "worker",
      theme: () => themeNow.current,
      reads: latest.current.reads ?? { datasets: () => jsDatasets(id), history: (q) => jsHistory(id, q) },
      // The bridge's window and nothing else: its origin is opaque, and the bridge relays only to its own worker.
      reply: (message) => bridge?.send(message),
      setTitle: (text) => latest.current.onTitle(text),
      onRun: (run) => {
        if (run.state === "crashed") end({ state: "crashed", detail: run.detail });
        else if (!ended) {
          if (run.state === "running") setHello(true);
          latest.current.onRun(run);
        }
      },
      setQuery: (params) => latest.current.onQuery(params),
      onLive: () => latest.current.onLive?.(),
      query: () => queryParams(latest.current.query),
      onView: (accepted) => {
        setTree(accepted);
        setRefusal(null);
        setViewAt(Date.now());
      },
      onViewRefused: (why) => setRefusal(why),
    });
    host.current = made;
    const onMessage = (message: object) => {
      if (ended) return;
      const { vth, message: said } = message as { vth?: unknown; message?: unknown };
      if (vth === "pong") watchdog?.pong((message as { n?: unknown }).n);
      else if (vth === "crashed") end({ state: "crashed", detail: typeof said === "string" && said.trim() !== "" ? said.slice(0, CRASH_WORDS) : null });
      else made.handle(message);
    };
    bridge = (latest.current.mount ?? mountBridge)(element, `${WORKER_SHIM}${script.text}`, onMessage);
    watchdog = startWatchdog({
      ping: (ping) => bridge?.send(ping),
      onSilent: () => end({ state: "unresponsive", detail: null }),
    });
    return () => {
      ended = true;
      watchdog?.stop();
      bridge?.close();
      made.dispose();
      host.current = null;
    };
  }, [script, id, version, granted]);

  useEffect(() => {
    host.current?.setTheme(theme);
  }, [theme]);

  const first = useRef(props.retryToken);
  useEffect(() => {
    if (props.retryToken !== first.current) host.current?.retry();
  }, [props.retryToken]);

  useEffect(() => {
    const changed = () => setHidden(pageHidden());
    document.addEventListener("visibilitychange", changed);
    return () => document.removeEventListener("visibilitychange", changed);
  }, []);

  // The clock of the frame's states: slow after 6 s without a hello, stale after 40 s without a new view.
  useEffect(() => {
    if (stopped) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [stopped]);

  const deliver = useCallback((event: ViewEvent) => {
    host.current?.viewEvent(event);
  }, []);
  const session = useViewSession(tree, deliver);

  let state: FrameState;
  let seconds = 0;
  if (stopped) {
    state = stopped.state;
    seconds = Math.round(VIEW_TIMING_MS.watchdog / 1000);
  } else if (!hello) {
    seconds = Math.floor((now - startedAt) / 1000);
    state = now - startedAt >= VIEW_TIMING_MS.slowStart ? "slow" : "starting";
  } else if (refusal) {
    state = "rejected";
  } else if (tree === null) {
    state = "waiting";
  } else if (viewAt !== null && now - viewAt >= VIEW_TIMING_MS.stale && !hidden) {
    state = "stale";
    seconds = Math.floor((now - viewAt) / 1000);
  } else {
    state = "ready";
  }
  useEffect(() => latest.current.onFrame?.(state, hidden), [state, hidden]);
  return (
    <>
      {stopped || script === null ? null : (
        <iframe ref={frame} title={`${item.title} (worker bridge)`} className={css.bridge} aria-hidden="true" tabIndex={-1} />
      )}
      <PluginViewFrame
        frame={state}
        tree={tree}
        refusal={refusal}
        error={stopped?.detail ?? null}
        seconds={seconds}
        hidden={hidden}
        slow={!hello && now - startedAt >= SLOW_AFTER_MS}
        dimmed={props.dimmed}
        permissions={item.permissions}
        send={session.send}
        pending={session.pending}
        noAnswer={session.noAnswer}
        onRetry={() => latest.current.onRestart()}
      />
    </>
  );
}
