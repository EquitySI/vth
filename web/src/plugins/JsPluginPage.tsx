import { useState } from "react";
import { Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { jsPluginAddress, type JsPluginItem } from "../api/plugins";
import { Notice, PluginFrame, Text } from "../design/primitives";
import type { Run } from "./host";
import { JsPluginFrame } from "./JsPluginFrame";
import { captionOf, ChromeBroken, ChromeFailed, ChromeLoading, ChromeNotInstalled, RemoveCommand, Starting, Status, TabBar, TabScreen, type WorkerFrame } from "./TabChrome";
import { useJsPlugins } from "./useJsPlugins";
import { runtimeOf } from "./worker/runtime";
import { WorkerPluginFrame } from "./worker/WorkerPluginFrame";

/** What the host says of a frame that is not simply running: the title and one sentence, which names the origin when it is known. */
function noticeOf(run: Run, connect: readonly string[]): { title: string; help: string } | null {
  switch (run.state) {
    case "disconnected": {
      const [only] = connect;
      return {
        title: "Disconnected",
        help:
          connect.length === 1 && only
            ? `The plugin's connection to ${only} is down; it tries again by itself. What it drew stays, in grey.`
            : "The plugin says its connection is down; it tries again by itself. What it drew stays, in grey.",
      };
    }
    case "blocked":
      return {
        title: "Blocked host",
        help: run.origin
          ? `The plugin tried to reach ${run.origin}, which its manifest does not list. The sandbox stopped it. Nothing was sent.`
          : "The plugin tried to reach a place its manifest does not list, and the sandbox stopped it. Nothing was sent.",
      };
    case "crashed":
      return { title: "The plugin crashed", help: "The plugin threw an error, sent a message the host dropped, or sent nothing for 30 seconds." };
    default:
      return null;
  }
}

/** What a real account puts at the top of the tab. */
function LiveBanner() {
  return (
    <Notice tone="warning" icon="shield" title="LIVE account, read only" banner>
      This is a real account. The plugin only reads it: no order can be placed, changed or cancelled from here.
    </Notice>
  );
}

/** The official owner: the old address `/plugins/js/<name>` named its plugins by a bare name. */
const OFFICIAL_OWNER = "equitysi";

/** The plugin the old address `/plugins/js/<name>` means: the official owner's when it is installed, else the one
 *  plugin of that name, else, when several have it, the official owner's id (whose page says it is not installed);
 *  null when none has it. */
export function legacyTarget(items: readonly JsPluginItem[], name: string): string | null {
  const named = items.filter((row) => row.name === name);
  if (named.length === 0) return null;
  const official = named.find((row) => row.id === `${OFFICIAL_OWNER}/${name}`);
  if (official) return official.id;
  const [only] = named;
  return named.length === 1 && only ? only.id : `${OFFICIAL_OWNER}/${name}`;
}

/** `/plugins/js/<name>?<query>`, the address before the owner: it replaces itself with `/plugins/<owner>/<name>?<query>`
 *  looked up from the installed list (Spec 41 section 8.5, CCR-41-6). A replace, never a push: Back does not land on
 *  the old address again. */
export function JsPluginRedirect() {
  const { name = "" } = useParams();
  const { search } = useLocation();
  const plugins = useJsPlugins();
  if (plugins.isPending) {
    return <ChromeLoading id={name} />;
  }
  if (plugins.isError) {
    return <ChromeFailed id={name} error={plugins.error} onRetry={() => void plugins.refetch()} />;
  }
  const target = legacyTarget(plugins.data, name);
  if (target === null) {
    return <ChromeNotInstalled id={name} old />;
  }
  return <Navigate to={`${jsPluginAddress(target)}${search}`} replace />;
}

/** `/plugins/<owner>/<name>?<query>`: one installed JS plugin in its own tab. The URL and its query are the view: the
 *  plugin writes its state into the query with `vth.ui.setQuery` (replacing the address, never adding history). The
 *  entry picks the runtime (`runtimeOf`): a `.js` entry runs in a worker the host draws for (`WorkerPluginFrame`), an
 *  `.html` entry in its sandboxed frame (`JsPluginFrame`), never the other way round. */
export function JsPluginPage() {
  const { owner = "", name = "" } = useParams();
  const id = `${owner}/${name}`;
  const { search } = useLocation();
  const [, setSearchParams] = useSearchParams();
  const plugins = useJsPlugins();
  const [title, setTitle] = useState<string | null>(null);
  const [run, setRun] = useState<Run>({ state: "loading", detail: null });
  const [retryToken, setRetryToken] = useState(0);
  const [frameKey, setFrameKey] = useState(0);
  // The iframe has loaded its page, whether or not the plugin said hello; what a worker's view is at; why nothing started.
  const [shown, setShown] = useState(false);
  const [worker, setWorker] = useState<WorkerFrame | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  // Set once the plugin has read a LIVE broker account (host API 3); it stays for the life of the tab.
  const [live, setLive] = useState(false);
  // The frame reads the address once per start: a query the plugin wrote itself must not start it again.
  const [frameQuery, setFrameQuery] = useState(search);
  const item = plugins.data?.find((row) => row.id === id);

  if (plugins.isPending) {
    return <ChromeLoading id={id} />;
  }
  if (plugins.isError) {
    return <ChromeFailed id={id} error={plugins.error} onRetry={() => void plugins.refetch()} />;
  }
  if (!item) {
    return <ChromeNotInstalled id={id} />;
  }
  if (item.status !== "ok") {
    return <ChromeBroken item={item} error={item.error ?? "Its manifest or files are not valid."} onReload={() => void plugins.refetch()} />;
  }
  const runtime = runtimeOf(item.entry);
  if (runtime === null) {
    return <ChromeBroken item={item} title="This plugin does not load" error="Its entry is neither a page (.html) nor a script (.js)." onReload={() => void plugins.refetch()} />;
  }
  const restart = run.state === "crashed" || run.state === "blocked";
  const startAgain = () => {
    setRun({ state: "loading", detail: null });
    setShown(false);
    setWorker(null);
    setFailed(null);
    setFrameQuery(search);
    setFrameKey((count) => count + 1);
  };
  const retry = () => {
    if (restart) startAgain();
    else setRetryToken((count) => count + 1);
  };
  const isWorker = runtime === "worker";
  // A worker's frame says itself why it stopped, with its own Retry.
  const notice = failed !== null || (isWorker && run.state === "crashed") ? null : noticeOf(run, item.connect);
  const key = `${item.id}@${item.version}@${item.commit ?? ""}@${frameKey}`;
  const crashed = run.state === "crashed";
  const starting = run.state === "loading" && !shown;
  const common = {
    item,
    query: frameQuery,
    onTitle: setTitle,
    onRun: setRun,
    onQuery: (params: Record<string, string>) => setSearchParams(params, { replace: true }),
    retryToken,
    onLive: () => setLive(true),
    onFailed: setFailed,
  };
  return (
    <TabScreen title={title ?? item.title}>
      {live ? <LiveBanner /> : null}
      <TabBar
        item={item}
        status={<Status state={run.state} worker={worker} failed={failed !== null} />}
        urgent={crashed || failed !== null}
        busy={failed === null && run.state === "loading" && frameKey > 0}
        onReload={startAgain}
      />
      {failed === null ? null : (
        <Notice tone="danger" title="The plugin did not open" action={{ label: "Try again", onPress: startAgain }}>
          {failed}
        </Notice>
      )}
      {notice ? (
        <Notice tone={run.state === "disconnected" ? "warning" : "danger"} title={notice.title} action={{ label: "Retry now", onPress: retry }}>
          {run.detail ? `${notice.help} ${run.detail}` : notice.help}
        </Notice>
      ) : null}
      {crashed ? <RemoveCommand id={item.id} /> : null}
      {failed !== null ? (
        <Text tone="muted">The frame was not started.</Text>
      ) : isWorker ? (
        <WorkerPluginFrame key={key} {...common} onRestart={startAgain} onFrame={(state, hidden) => setWorker({ state, hidden })} dimmed={run.state === "disconnected"} />
      ) : (
        <PluginFrame label="Plugin frame" caption={captionOf(item)} dimmed={run.state === "disconnected"} busy={starting}>
          {crashed ? (
            <Text tone="muted">The frame stopped. Nothing is drawn until it is reloaded.</Text>
          ) : (
            // The frame has its full size from the start, under the skeleton, so a chart that measures itself is right.
            <div style={{ position: "relative", height: "calc(100vh - 300px)", minHeight: 480 }}>
              {starting ? <Starting /> : null}
              <div style={{ position: "absolute", inset: 0, visibility: starting ? "hidden" : "visible" }}>
                <JsPluginFrame key={key} {...common} onShown={() => setShown(true)} />
              </div>
            </div>
          )}
        </PluginFrame>
      )}
    </TabScreen>
  );
}
