import { useEffect, useRef, useState } from "react";
import { jsDatasets, jsHistory, jsPluginBase, type JsPluginItem } from "../api/plugins";
import { buildDocument } from "./document";
import { useResolvedTheme } from "../lib/theme";
import { createHost, type Host, type Run } from "./host";

const readText = async (url: string): Promise<string> => {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return response.text();
};

const readData = async (url: string): Promise<string> => {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  const blob = await response.blob();
  return new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.onerror = () => fail(new Error("a file could not be read"));
    reader.readAsDataURL(blob);
  });
};

export interface JsPluginFrameProps {
  item: JsPluginItem;
  /** The query of the address: the plugin reads it from its own `location.search`, so a pasted address restores its view. */
  query: string;
  onTitle: (text: string) => void;
  onRun: (run: Run) => void;
  /** The plugin's own view state, for the address (`vth.ui.setQuery`). */
  onQuery: (params: Record<string, string>) => void;
  /** Counts the presses of Retry now: each one tells the plugin to try again at once. */
  retryToken: number;
  /** The plugin read a LIVE broker account (host API 3): the tab shows the banner. */
  onLive?: () => void;
}

/** The sandboxed iframe of one JS plugin (Spec 41 section 8.3). `sandbox="allow-scripts"` and nothing more: no
 *  `allow-same-origin`, so the plugin has an opaque origin and cannot reach this app's `localStorage`, cookies, token
 *  or `/api/v1`. Its one door is `postMessage`, and the host drops a message whose `source` is not this frame. */
export function JsPluginFrame({ item, query, onTitle, onRun, onQuery, retryToken, onLive }: JsPluginFrameProps) {
  const frame = useRef<HTMLIFrameElement>(null);
  const host = useRef<Host | null>(null);
  const theme = useResolvedTheme();
  const themeNow = useRef(theme);
  themeNow.current = theme;
  const title = useRef(onTitle);
  title.current = onTitle;
  const run = useRef(onRun);
  run.current = onRun;
  const setQuery = useRef(onQuery);
  setQuery.current = onQuery;
  const live = useRef(onLive);
  live.current = onLive;
  const { id, version, host_api: hostApi } = item;
  const granted = item.permissions.join(",");

  useEffect(() => {
    const [owner = "", name = ""] = id.split("/");
    const made = createHost({
      owner,
      name,
      version,
      permissions: granted === "" ? [] : granted.split(","),
      hostApi,
      theme: () => themeNow.current,
      reads: { datasets: () => jsDatasets(id), history: (q) => jsHistory(id, q) },
      // The plugin's window has an opaque origin: only "*" can reach it, and the message holds only what it may read.
      reply: (message) => frame.current?.contentWindow?.postMessage(message, "*"),
      setTitle: (text) => title.current(text),
      onRun: (state) => run.current(state),
      setQuery: (params) => setQuery.current(params),
      onLive: () => live.current?.(),
    });
    host.current = made;
    const onMessage = (event: MessageEvent) => {
      if (event.source === null || event.source !== frame.current?.contentWindow) return;
      made.handle(event.data);
    };
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("message", onMessage);
      made.dispose();
      host.current = null;
    };
  }, [id, version, hostApi, granted]);

  useEffect(() => {
    host.current?.setTheme(theme);
  }, [theme]);

  const first = useRef(retryToken);
  useEffect(() => {
    if (retryToken !== first.current) host.current?.retry();
  }, [retryToken]);

  const [page, setPage] = useState<{ html: string } | { error: string } | null>(null);
  const { entry, commit, connect } = item;
  const wanted = connect.join(" ");
  useEffect(() => {
    let current = true;
    setPage(null);
    buildDocument({
      base: jsPluginBase({ id, commit }),
      entry,
      connect: wanted === "" ? [] : wanted.split(" "),
      query,
      text: readText,
      data: readData,
    }).then(
      (html) => current && setPage({ html }),
      (error: unknown) => current && setPage({ error: error instanceof Error ? error.message : "the plugin could not be read" }),
    );
    return () => {
      current = false;
    };
  }, [id, commit, entry, wanted, query]);

  if (page === null) return <p role="status">Loading the plugin</p>;
  if ("error" in page) return <p role="alert">{`The plugin did not load: ${page.error}`}</p>;
  return (
    <iframe
      ref={frame}
      title={`${item.title} (JS plugin)`}
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      srcDoc={page.html}
      style={{ border: 0, width: "100%", height: "100%", minHeight: 480, background: "var(--bg, transparent)" }}
    />
  );
}
