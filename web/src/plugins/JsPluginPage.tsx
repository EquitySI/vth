import { useState } from "react";
import { Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { errorText } from "../api/cli";
import { jsPluginAddress, type JsPluginItem } from "../api/plugins";
import { Notice, PluginFrame } from "../design/primitives";
import type { Run, RunState } from "./host";
import { JsPluginFrame } from "./JsPluginFrame";
import { captionOf, ChromeBroken, ChromeFailed, ChromeLoading, ChromeNotInstalled, RemoveCommand, Status, TabBar, TabScreen } from "./TabChrome";
import { useJsPlugins } from "./useJsPlugins";
import { runtimeOf } from "./worker/runtime";
import { WorkerPluginFrame } from "./worker/WorkerPluginFrame";

const TITLE: Partial<Record<RunState, string>> = {
  disconnected: "Disconnected",
  blocked: "Blocked host",
  crashed: "The plugin crashed",
};
const HELP: Partial<Record<RunState, string>> = {
  disconnected: "The plugin says its connection is down; it tries again by itself. What it drew stays, in grey.",
  blocked: "The plugin tried to reach a place its manifest does not list, and the sandbox stopped it. Nothing was sent.",
  crashed: "The plugin threw an error, sent a message the host dropped, or sent nothing for 30 seconds.",
};

/** The official owner: the old address `/plugins/js/<name>` named its plugins by a bare name. */
const OFFICIAL_OWNER = "equitysi";

/** The plugin the old address `/plugins/js/<name>` means: the official owner's when it is installed, else the one
 *  plugin of that name, else the official owner's id (whose page says it is not installed). */
export function legacyTarget(items: readonly JsPluginItem[], name: string): string {
  const named = items.filter((row) => row.name === name);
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
  return <Navigate to={`${jsPluginAddress(legacyTarget(plugins.data ?? [], name))}${search}`} replace />;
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
  // Set once the plugin has read a LIVE broker account (host API 3); it stays for the life of the tab.
  const [live, setLive] = useState(false);
  // The frame reads the address once per start: a query the plugin wrote itself must not start it again.
  const [frameQuery, setFrameQuery] = useState(search);
  const item = plugins.data?.find((row) => row.id === id);

  if (plugins.isPending) {
    return <ChromeLoading id={id} />;
  }
  if (plugins.isError) {
    return <ChromeFailed id={id} error={errorText(plugins.error)} onRetry={() => void plugins.refetch()} />;
  }
  if (!item) {
    return <ChromeNotInstalled id={id} />;
  }
  if (item.status !== "ok") {
    return <ChromeBroken item={item} error={item.error ?? "Its manifest or files are not valid."} onReload={() => void plugins.refetch()} />;
  }
  const runtime = runtimeOf(item.entry);
  if (runtime === null) {
    return <ChromeBroken item={item} error="Its entry is neither a page (.html) nor a script (.js)." onReload={() => void plugins.refetch()} />;
  }
  const restart = run.state === "crashed" || run.state === "blocked";
  const startAgain = () => {
    setRun({ state: "loading", detail: null });
    setFrameQuery(search);
    setFrameKey((count) => count + 1);
  };
  const retry = () => {
    if (restart) startAgain();
    else setRetryToken((count) => count + 1);
  };
  // A worker's frame says itself why it stopped, with its own Retry.
  const help = runtime === "worker" && run.state === "crashed" ? undefined : HELP[run.state];
  const key = `${item.id}@${item.version}@${item.commit ?? ""}@${frameKey}`;
  const crashed = run.state === "crashed";
  return (
    <TabScreen title={title ?? item.title}>
      <TabBar item={item} status={<Status state={run.state} />} urgent={crashed} busy={run.state === "loading" && frameKey > 0} onReload={startAgain} />
      {live ? (
        <Notice tone="warning" icon="lock" title="LIVE account, read only">
          This plugin shows a LIVE broker account. It can read the account and cannot place, change or cancel an order.
        </Notice>
      ) : null}
      {help ? (
        <Notice tone={run.state === "disconnected" ? "warning" : "danger"} title={TITLE[run.state] ?? ""} action={{ label: "Retry now", onPress: retry }}>
          {run.detail ? `${help} ${run.detail}` : help}
        </Notice>
      ) : null}
      {crashed ? <RemoveCommand id={item.id} /> : null}
      <PluginFrame label="Plugin frame" caption={captionOf(item, runtime === "worker")} dimmed={run.state === "disconnected"} busy={run.state === "loading"}>
        {runtime === "worker" ? (
          <WorkerPluginFrame
            key={key}
            item={item}
            query={frameQuery}
            onTitle={setTitle}
            onRun={setRun}
            onQuery={(params) => setSearchParams(params, { replace: true })}
            retryToken={retryToken}
            onRestart={startAgain}
            onLive={() => setLive(true)}
          />
        ) : (
          <div style={{ height: "calc(100vh - 300px)", minHeight: 480 }}>
            <JsPluginFrame
              key={key}
              item={item}
              query={frameQuery}
              onTitle={setTitle}
              onRun={setRun}
              onQuery={(params) => setSearchParams(params, { replace: true })}
              retryToken={retryToken}
              onLive={() => setLive(true)}
            />
          </div>
        )}
      </PluginFrame>
    </TabScreen>
  );
}
